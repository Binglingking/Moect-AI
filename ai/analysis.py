"""Deterministic chat analytics plus LLM narration.

Statistics are computed locally from real messages so numbers never depend on
the model. The model only summarises topics, viewpoints, events and todos, and
is told to stay within supplied excerpts.
"""
from __future__ import annotations

import re
import time
from collections import Counter, defaultdict

from . import llm
from . import timeframe as clock
from .retrieval import fmt_time, normalize

URL_RE = re.compile(r'https?://\S+')
ACTION_RE = re.compile(r'(帮我|麻烦|请|记得|需要|安排|确认|同步|跟进|明天|下周|截止|'
                       r'待办|TODO|todo|deadline|完成一下|发我|给我)')
AGREEMENT_RE = re.compile(r'(同意|赞成|支持|可以|没问题|好的|行|OK|ok|对|确实)')
DISAGREEMENT_RE = re.compile(r'(不同意|反对|不行|但是|不过|有问题|担心|风险|不可能)')


def day_start(ts: float) -> int:
    """Midnight of the Beijing calendar day containing `ts`."""
    return clock.day_start(ts)


def range_for(period: str | None = None, start=None, end=None) -> tuple[int, int]:
    """Resolve a range. An explicit range always wins; no range means all time.

    The UI no longer offers separate day/week/month buttons, so `period` is
    only kept for older payloads.  When neither bound is set the analysis must
    cover every message instead of silently using the last seven days.
    """
    if start in (None, '', 0, '0') and end in (None, '', 0, '0'):
        if period in ('day', 'week', 'month'):
            now = clock.now_ts()
            if period == 'day':
                return clock.day_start(now), now
            if period == 'week':
                return clock.week_start(now), now
            return clock.month_start(now), now
        return 0, 0
    return clock.resolve(start, end)


def statistics(messages: list[dict], *, me: str = '') -> dict:
    total = len(messages)
    by_day, by_hour, by_sender = Counter(), Counter(), Counter()
    per_day_sender = defaultdict(Counter)
    kinds = Counter()
    links = 0
    chars = 0
    first = last = 0
    for msg in messages:
        created = int(msg.get('create_time') or 0)
        if not first or created < first:
            first = created
        if created > last:
            last = created
        moment = clock.to_local(created)
        if moment is not None:
            day = moment.strftime('%Y-%m-%d')
            by_day[day] += 1
            by_hour[moment.hour] += 1
            per_day_sender[day][msg.get('sender') or '未知'] += 1
        sender = msg.get('sender') or '未知'
        by_sender[sender] += 1
        kinds[msg.get('kind') or 'other'] += 1
        text = msg.get('text') or ''
        chars += len(text)
        if URL_RE.search(text):
            links += 1
    days = len(by_day) or 1
    top_members = [{'name': name, 'count': count,
                    'share': round(count / total, 4) if total else 0}
                   for name, count in by_sender.most_common(20)]
    busiest = [{'day': day, 'count': count} for day, count in by_day.most_common(7)]
    quietest = [{'day': day, 'count': count} for day, count in by_day.most_common()[-3:]]
    return {'messages': total, 'days': len(by_day), 'per_day': round(total / days, 1),
            'first_ts': first, 'last_ts': last,
            'first_time': fmt_time(first), 'last_time': fmt_time(last),
            'by_day': sorted(({'day': d, 'count': c} for d, c in by_day.items()),
                             key=lambda item: item['day']),
            'by_hour': [{'hour': hour, 'count': by_hour.get(hour, 0)} for hour in range(24)],
            'members': top_members, 'busiest': busiest, 'quietest': quietest,
            'kinds': dict(kinds), 'links': links,
            'avg_chars': round(chars / total, 1) if total else 0,
            'peak_hour': max(range(24), key=lambda hour: by_hour.get(hour, 0)) if total else 0}


def participant_dynamics(messages: list[dict]) -> list[dict]:
    """Per-member activity, first/last speaking time and reply tendency."""
    stats = {}
    previous = None
    for msg in messages:
        sender = msg.get('sender') or '未知'
        entry = stats.setdefault(sender, {'name': sender, 'count': 0, 'chars': 0,
                                          'first_ts': 0, 'last_ts': 0, 'replies': 0,
                                          'questions': 0, 'links': 0})
        entry['count'] += 1
        text = msg.get('text') or ''
        entry['chars'] += len(text)
        created = int(msg.get('create_time') or 0)
        entry['first_ts'] = entry['first_ts'] or created
        entry['last_ts'] = max(entry['last_ts'], created)
        if text.rstrip().endswith(('？', '?')):
            entry['questions'] += 1
        if URL_RE.search(text):
            entry['links'] += 1
        if previous and previous != sender:
            entry['replies'] += 1
        previous = sender
    total = len(messages) or 1
    rows = list(stats.values())
    for row in rows:
        row['share'] = round(row['count'] / total, 4)
        row['avg_chars'] = round(row['chars'] / row['count'], 1) if row['count'] else 0
        row['first_time'] = fmt_time(row['first_ts'])
        row['last_time'] = fmt_time(row['last_ts'])
    rows.sort(key=lambda row: row['count'], reverse=True)
    return rows


def keyword_topics(texts: list[str], limit: int = 15) -> list[dict]:
    """Lightweight topic hints: repeated CJK 2–3 grams and latin words.

    Purely local, no dictionary. N-grams are noisy on their own ("的日"), so
    fragments containing a function character are dropped, and a fragment that
    only ever occurs inside a more frequent wider fragment is treated as a seam
    between two words and dropped too.
    """
    counter: Counter = Counter()
    # Kept only for containment tests: a 3-gram seam like "布会物" appears
    # inside the 4-gram "发布会物", while the real words stay separate.
    wider_counter: Counter = Counter()
    for text in texts:
        text = normalize(URL_RE.sub(' ', text))
        for word in re.findall(r'[A-Za-z][A-Za-z0-9_+-]{2,}', text):
            counter[word.lower()] += 1
        for run in re.findall(r'[\u4e00-\u9fff]{2,}', text):
            for size in (2, 3):
                for index in range(len(run) - size + 1):
                    counter[run[index:index + size]] += 1
            for index in range(len(run) - 3):
                wider_counter[run[index:index + 4]] += 1
    generic = {'我们', '你们', '他们', '这个', '那个', '什么', '可以', '就是', '不是',
               '没有', '现在', '今天', '明天', '昨天', '已经', '还是', '这样', '那样',
               '一句', '一个', '一样', '有点', '感觉', '知道', '应该', '可能', '然后'}
    particles = set('的了吗呢吧啊是我你他她它们这那有在和与就不都也很还个上下来去说要把被让给'
                    '已经然所但并且如果那么就还再很')
    candidates = {}
    for word, count in counter.items():
        if count < 2 or word in generic or len(word) < 2:
            continue
        if not word.isascii():
            if any(char in particles for char in word) or len(set(word)) == 1:
                continue
            wider = [other for other, times in wider_counter.items()
                     if word in other and times >= count]
            if wider:
                continue
        candidates[word] = count
    # Greedy pick: strongest first, dropping fragments nested in a chosen topic.
    def weight(word: str, count: int) -> float:
        return count if word.isascii() else count * (1 + 0.15 * (len(word) - 2))

    chosen: dict[str, int] = {}
    for word, count in sorted(candidates.items(), key=lambda item: weight(*item), reverse=True):
        if any(word in kept or kept in word for kept in chosen):
            continue
        chosen[word] = count
    scored = sorted(((weight(word, count), word, count) for word, count in chosen.items()),
                    reverse=True)
    return [{'term': word, 'count': count} for _, word, count in scored[:limit]]


def _locatable(msg: dict, text: str) -> dict:
    """One highlighted message plus everything needed to jump to it.

    Events, todos and stances are shown as single lines; without the session
    and (shard, local_id) the UI could only display the text, not open the
    conversation at that exact message.
    """
    created = int(msg.get('create_time') or 0)
    return {'text': text, 'sender': msg.get('sender') or '未知',
            'time': created, 'time_str': fmt_time(created),
            'session': msg.get('session', ''),
            'display': msg.get('session_name') or msg.get('session', ''),
            'is_group': bool(msg.get('is_group')),
            'local_id': msg.get('local_id'), 'shard': int(msg.get('shard') or 0),
            'anchor': {'session': msg.get('session', ''),
                       'display': msg.get('session_name') or msg.get('session', ''),
                       'local_id': msg.get('local_id'),
                       'shard': int(msg.get('shard') or 0),
                       'time': created, 'sender': msg.get('sender') or ''}}


def extract_action_items(messages: list[dict], limit: int = 30) -> list[dict]:
    items, seen = [], set()
    for msg in messages:
        text = normalize(msg.get('text') or '')
        if len(text) < 6 or len(text) > 300:
            continue
        if not ACTION_RE.search(text):
            continue
        key = text[:60]
        if key in seen:
            continue
        seen.add(key)
        items.append(_locatable(msg, text[:200]))
    items.sort(key=lambda item: item['time'])
    return items[:limit]


def stance_hints(messages: list[dict], limit: int = 20) -> list[dict]:
    rows = []
    for msg in messages:
        text = normalize(msg.get('text') or '')
        if len(text) < 8 or len(text) > 240:
            continue
        agree = bool(AGREEMENT_RE.search(text))
        disagree = bool(DISAGREEMENT_RE.search(text))
        if agree == disagree:
            continue
        row = _locatable(msg, text[:200])
        row['stance'] = 'reserve' if disagree else 'support'
        rows.append(row)
    return rows[:limit]


EVENT_RE = re.compile(r'(上线|发布|签约|合作|合同|付款|退款|会议|评审|延期|故障|'
                      r'确定|决定|定稿|截止|截止日期|交付|报名|活动|涨价|降价)')


def topic_shift(messages: list[dict], *, bucket_days: int = 7, limit: int = 12) -> list[dict]:
    """Compare frequent terms between consecutive periods.

    Purely local: counts terms per bucket and reports the largest absolute
    changes, so "topic drift" does not depend on the model's imagination.
    """
    buckets: dict[str, list[str]] = defaultdict(list)
    for msg in messages:
        created = int(msg.get('create_time') or 0)
        if not created:
            continue
        stamp = clock.to_local(created - bucket_days * clock.DAY)
        if stamp is None:
            continue
        buckets[stamp.strftime('%Y-%m-%d')].append(msg.get('text') or '')
    keys = sorted(buckets)
    if len(keys) < 2:
        return []
    previous, current = keys[-2], keys[-1]
    old = {row['term']: row['count'] for row in keyword_topics(buckets[previous], limit=40)}
    new = {row['term']: row['count'] for row in keyword_topics(buckets[current], limit=40)}
    changes = []
    for term in set(old) | set(new):
        delta = new.get(term, 0) - old.get(term, 0)
        if not delta:
            continue
        changes.append({'term': term, 'before': old.get(term, 0), 'after': new.get(term, 0),
                        'delta': delta, 'direction': 'up' if delta > 0 else 'down'})
    changes.sort(key=lambda row: abs(row['delta']), reverse=True)
    return [dict(row, periods=(previous, current)) for row in changes[:limit]]


def important_events(messages: list[dict], limit: int = 20) -> list[dict]:
    """Messages that mention concrete, checkable events, with real ids."""
    rows, seen = [], set()
    for msg in messages:
        text = normalize(msg.get('text') or '')
        if not (8 <= len(text) <= 260) or not EVENT_RE.search(text):
            continue
        key = text[:50]
        if key in seen:
            continue
        seen.add(key)
        rows.append(_locatable(msg, text[:200]))
    rows.sort(key=lambda row: row['time'])
    return rows[:limit]


ANALYSIS_PROMPT = """你是本地聊天记录分析助手。只能依据下方「聊天片段」回答，禁止编造。
用中文输出 Markdown，结构固定为：
## 概览
（2-3 句总体判断）
## 热门话题
- 话题名｜简要说明｜依据：片段编号
## 讨论热点与观点
- 观点｜支持者/反对者｜依据：片段编号
## 重要事件
- 事件（时间）｜依据：片段编号
## 待办事项
- [ ] 事项｜负责人（若明确）｜依据：片段编号
## 风险与提示
- 需要人工确认的点；若无写“无”

规则：
1. 每个结论句末必须标注依据片段编号，例如「依据：片段 3、片段 5」。
2. 无法从片段确认的内容，直接省略，不要猜测人名、金额和日期。
3. 待办只写聊天中明确出现的请求、承诺和时间点。
4. 时间一律使用片段中标注的北京时间原值；不要自行换算时区，也不要把
   “今天/明天/本周”等相对说法改写成具体日期，除非片段里出现了该日期。
5. 若用户目标涉及某个时间点，先引用该时间点附近片段，再下结论。
"""


def narrate(model: dict, context: str, *, scope_label: str, period_label: str,
            stats: dict, timeout: float = 180, temperature: float = 0.2,
            focus: str = '', time_context: str = '', max_tokens: int = 2400) -> str:
    if not context.strip():
        raise llm.ModelError('选定范围内没有可分析的文本消息')
    summary = (f'会话范围：{scope_label}；统计时间跨度：{period_label}；'
               f'消息数：{stats["messages"]}；活跃天数：{stats["days"]}；'
               f'参与者：{len(stats["members"])}')
    if stats.get('first_time') and stats.get('last_time'):
        summary += f'；实际首末消息时间：{stats["first_time"]} — {stats["last_time"]}'
    if time_context.strip():
        summary += '\n' + time_context.strip()
    if focus.strip():
        summary += f'\n本次分析目标：{focus.strip()[:120]}（请围绕该目标取舍内容）'
    messages = [{'role': 'system', 'content': ANALYSIS_PROMPT},
                {'role': 'user', 'content': f'{summary}\n\n聊天片段：\n{context}'}]
    return llm.chat(model, messages, temperature=temperature, timeout=timeout,
                    max_tokens=max_tokens)
