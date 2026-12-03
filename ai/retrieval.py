"""Hybrid retrieval: FTS5 keywords plus optional vectors, then real message
hydration so every claim can cite concrete messages.
"""
from __future__ import annotations

import math
import re
import time

from . import llm
from .index import Store, cosine, dequantize
from .timeframe import fmt_time

STOPWORDS = set('的了吗呢吧啊是我你他她它们这那有在和与就不都也很还个上下来去说要把被让给'
                '什么怎么为什么如何哪些多少请问一下帮我看看能不能可以'.replace(' ', ''))


def normalize(text: str) -> str:
    return re.sub(r'\s+', ' ', str(text or '')).strip()


def terms(text: str, limit: int = 12) -> list[str]:
    """Split a query into searchable terms.

    Chinese questions arrive without spaces, so a whole sentence must not be
    treated as one term: long runs are cut at stopword characters and, when
    still long, reduced to overlapping 4-character windows.
    """
    text = normalize(text)
    seen, result = set(), []

    def push(word: str):
        if len(word) < 2 or word in STOPWORDS or word in seen:
            return
        seen.add(word)
        result.append(word)

    for word in re.findall(r'[A-Za-z][A-Za-z0-9_+#.-]{2,}', text):
        push(word.lower())
    for run in re.findall(r'[\u4e00-\u9fff]{2,}', text):
        for segment in re.split('[' + re.escape(''.join(sorted(STOPWORDS))) + ']+', run):
            if len(segment) < 2:
                continue
            if len(segment) <= 6:
                push(segment)
                continue
            for index in range(0, len(segment) - 3):
                push(segment[index:index + 4])
    return result[:limit]


def day_bounds(days: int) -> tuple[int, int]:
    from . import timeframe
    now = timeframe.now_ts()
    return now - days * timeframe.DAY, now


def _merge(rows: list[dict], limit: int) -> list[dict]:
    seen, result = set(), []
    for row in rows:
        key = row.get('id')
        if key in seen:
            continue
        seen.add(key)
        result.append(row)
    return result[:limit]


def anchors(row: dict) -> list[dict]:
    """Locatable message references for one chunk or excerpt.

    The UI jumps to a real message by session plus the (shard, local_id) pair
    the archive pages by, so every citation carries those instead of only text.
    """
    session, display = row.get('session', ''), row.get('display') or row.get('session', '')
    result = []
    for item in (row.get('msg_ids') or [])[:50]:
        if not isinstance(item, dict):
            continue
        try:
            local_id = int(item.get('local_id') or 0)
        except (TypeError, ValueError):
            continue
        if not local_id:
            continue
        result.append({'session': session, 'display': display,
                       'local_id': local_id, 'shard': int(item.get('shard') or 0),
                       'time': int(item.get('time') or 0),
                       'sender': item.get('sender') or ''})
    return result


def chunks_to_citations(rows: list[dict], store: Store) -> list[dict]:
    citations = []
    for row in rows:
        found = anchors(row)
        citations.append({'chunk_id': row.get('id'), 'session': row['session'],
                          'name': row['display'], 'display': row['display'],
                          'is_group': row['is_group'],
                          'start_time': row['start_ts'], 'end_time': row['end_ts'],
                          'start_label': fmt_time(row['start_ts']),
                          'end_label': fmt_time(row['end_ts']),
                          'senders': row['senders'], 'excerpt': _excerpt(row['text']),
                          'msg_ids': row['msg_ids'][:50], 'msg_count': row['msg_count'],
                          'anchors': found, 'anchor': found[0] if found else None,
                          'score': round(float(row.get('score', 0)), 4)})
    return citations


def _excerpt(text: str, limit: int = 240) -> str:
    text = normalize(text)
    return text if len(text) <= limit else text[:limit] + '…'


class Retriever:
    def __init__(self, store: Store, embedding: dict | None = None):
        self.store = store
        self.embedding = embedding or {}

    def search(self, query: str, *, sessions=None, start=None, end=None,
               top_k: int = 8, semantic: bool = True) -> dict:
        query = normalize(query)
        keywords = terms(query)
        lexical: list[dict] = []
        if keywords:
            for word in keywords[:6]:
                result = self.store.keyword(word, sessions=sessions, start=start,
                                            end=end, limit=max(top_k, 10))
                for row in result['rows']:
                    row.setdefault('score', 0)
                    row['score'] += 1.0
                lexical.extend(result['rows'])
        if query:
            direct = self.store.keyword(query, sessions=sessions, start=start, end=end,
                                        limit=max(top_k, 10))
            for row in direct['rows']:
                row['score'] = row.get('score', 0) + 2.0
            lexical = direct['rows'] + lexical

        semantic_rows, notice = [], ''
        if semantic and query:
            semantic_rows, notice = self.vectors(query, sessions=sessions, start=start,
                                                end=end, top_k=top_k * 3)
        ordered = _merge(lexical + semantic_rows, max(top_k * 4, 20))
        ordered.sort(key=lambda row: row.get('score', 0), reverse=True)
        return {'rows': ordered[:max(top_k * 2, top_k)], 'notice': notice,
                'keywords': keywords}

    def vectors(self, query: str, *, sessions=None, start=None, end=None,
                top_k: int = 20) -> tuple[list[dict], str]:
        model = self.embedding
        if not model or not model.get('model'):
            return [], '未配置嵌入模型，当前仅使用关键词检索'
        try:
            vector = _cache.get(query)
            if vector is None:
                vector = llm.embed(model, [query])[0]
                remember_query(query, vector)
        except llm.ModelError as error:
            return [], f'语义检索不可用：{error}'
        except Exception:
            return [], '语义检索暂不可用，已降级为关键词检索'
        if not vector:
            return [], '嵌入模型没有返回向量'
        target = vector
        rows = self.store.vector_rows(sessions=sessions, start=start, end=end)
        scored = []
        for row in rows:
            chunk_id, dim, scale, blob = row[0], row[1], row[2], row[3]
            vector = dequantize(dim, scale, blob)
            score = cosine(target, vector)
            if score <= 0:
                continue
            scored.append((score, {'id': chunk_id, 'session': row[4], 'display': row[5],
                                   'is_group': bool(row[6]), 'start_ts': row[7], 'end_ts': row[8],
                                   'senders': row[9], 'text': row[10],
                                   'msg_ids': _json_ids(row[11]), 'msg_count': row[12],
                                   'score': score * 3.0}))
        scored.sort(key=lambda item: item[0], reverse=True)
        return [item[1] for item in scored[:top_k]], ''


def _json_ids(raw: str) -> list:
    import json
    try:
        value = json.loads(raw or '[]')
    except ValueError:
        return []
    return value if isinstance(value, list) else []


_cache: dict[str, list[float]] = {}


def remember_query(query: str, vector: list[float]):
    if len(_cache) > 32:
        _cache.clear()
    _cache[query] = vector


def build_context(results: list[dict], max_chars: int = 12000) -> tuple[str, list[dict]]:
    blocks, citations, used = [], [], 0
    for index, row in enumerate(results, 1):
        block = (f'[片段 {index}] 会话「{row["display"]}」'
                 f'{fmt_time(row["start_ts"])} — {fmt_time(row["end_ts"])}'
                 f'（{row.get("msg_count") or 0} 条）\n{row["text"]}')
        if used + len(block) > max_chars:
            break
        used += len(block)
        blocks.append(block)
        found = anchors(row)
        citations.append({'index': index, 'session': row['session'], 'name': row['display'],
                          'display': row['display'],
                          'is_group': row['is_group'], 'start_time': row['start_ts'],
                          'end_time': row['end_ts'],
                          'start_label': fmt_time(row['start_ts']),
                          'end_label': fmt_time(row['end_ts']),
                          'senders': row['senders'],
                          'excerpt': _excerpt(row['text']), 'msg_ids': row['msg_ids'][:50],
                          'anchors': found, 'anchor': found[0] if found else None,
                          'msg_count': row['msg_count'], 'score': round(float(row.get('score', 0)), 4)})
    return '\n\n'.join(blocks), citations


def estimate_tokens(text: str) -> int:
    '''Rough local estimate: CJK ~1 char/token, latin ~4 chars/token.'''
    cjk = sum(1 for ch in text if '\u4e00' <= ch <= '\u9fff')
    return cjk + max(0, (len(text) - cjk)) // 4
