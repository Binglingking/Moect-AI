"""Chat reports: daily/weekly/topic Markdown with message evidence.

Reports are plain Markdown so they render in-app and export without a new
dependency. ``atoms`` keeps the numeric part deterministic and citation-aware.
"""
from __future__ import annotations

import html
import json
import re
import time
from pathlib import Path

from . import analysis, llm
from . import timeframe as clock
from .retrieval import fmt_time, normalize

REPORT_PROMPT = """你是聊天记录报告撰写助手，只能使用给定片段与统计数字。
输出中文 Markdown，标题层级使用 ##，不要输出 HTML，不要编造。
每个事实句末用「依据：片段 N」标注出处；没有依据就删掉该句。
所有时间都是北京时间（UTC+8），引用时保持原值，不要换算时区，也不要把
“本周/今天”等相对说法改写成片段中没有的日期。只可使用给定时间范围内的消息。
"""


def _table(rows: list[list[str]], header: list[str]) -> str:
    lines = ['| ' + ' | '.join(header) + ' |',
             '| ' + ' | '.join('---' for _ in header) + ' |']
    for row in rows:
        lines.append('| ' + ' | '.join(str(cell).replace('|', '\\|') for cell in row) + ' |')
    return '\n'.join(lines)


def template(spec: dict, *, stats: dict, participants: list[dict],
             topics: list[dict], todos: list[dict], citations: list[dict],
             body: str = '', note: str = '', events: list[dict] | None = None,
             shifts: list[dict] | None = None) -> str:
    title = spec.get('title') or '聊天报告'
    scope = spec.get('scope_label') or '全部会话'
    period = spec.get('period_label') or ''
    generated = clock.fmt_time(clock.now_ts())
    parts = [f'# {title}', '',
             f'- 范围：{scope}',
             f'- 时间：{period}',
             f'- 生成：{generated}（本地生成，未上传聊天内容）',
             f'- 样本：{stats.get("messages", 0)} 条消息 / {stats.get("days", 0)} 个活跃日',
             '']
    if body.strip():
        parts += [body.strip(), '']
    parts += ['## 活跃度', '',
              _table([[m['name'], m['count'], f'{m["share"]*100:.1f}%']
                      for m in participants[:10]], ['成员', '消息数', '占比']),
              '',
              f'- 日均消息 {stats.get("per_day", 0)} 条，高峰时段 '
              f'{stats.get("peak_hour", 0)}:00，含链接消息 {stats.get("links", 0)} 条。']
    if topics:
        parts += ['', '## 高频词', '',
                  '、'.join(f'{row["term"]}（{row["count"]}）' for row in topics[:15])]
    if shifts:
        parts += ['', '## 话题变化', '',
                  '对比 ' + ' 与 '.join(shifts[0].get('periods') or ['前期', '后期']) + '：', '']
        for row in shifts[:10]:
            arrow = '↑' if row['direction'] == 'up' else '↓'
            parts.append(f'- {row["term"]}：{row["before"]} → {row["after"]}（{arrow}{abs(row["delta"])}）')
    if events:
        parts += ['', '## 重要事件', '']
        for item in events[:15]:
            parts.append(f'- {item["time_str"][:16]} {item["sender"]}：{item["text"][:120]}')
    if todos:
        parts += ['', '## 待办线索', '']
        for item in todos[:15]:
            parts.append(f'- [ ] {item["text"][:120]} —— {item["sender"]}，{item["time_str"]}')
    if citations:
        parts += ['', '## 原始消息依据', '']
        for row in citations[:20]:
            parts.append(f'**片段 {row["index"]}**｜{row["name"]}｜'
                         f'{fmt_time(row["start_time"])}｜{row["senders"]}')
            parts.append('')
            parts.append('> ' + row['excerpt'].replace('\n', ' '))
            parts.append('')
    if note:
        parts += ['', '---', f'> {note}']
    return '\n'.join(parts).strip() + '\n'


def generate(model: dict, spec: dict, *, context: str, stats: dict,
             participants: list[dict], topics: list[dict], todos: list[dict],
             citations: list[dict], timeout: float = 240, max_tokens: int = 3000,
             events: list[dict] | None = None, shifts: list[dict] | None = None) -> dict:
    body, note = '', ''
    if model and context.strip():
        roster = ', '.join('{}({})'.format(m['name'], m['count']) for m in participants[:12])
        vocab = ', '.join(row['term'] for row in topics[:15])
        key_stats = json.dumps({k: stats.get(k) for k in
                                ('messages', 'days', 'per_day', 'peak_hour', 'links')},
                               ensure_ascii=False)
        prompt = (f'报告类型：{spec.get("kind")}；范围：{spec.get("scope_label")}；'
                  f'时间：{spec.get("period_label")}。\n'
                  f'{spec.get("time_context") or ""}\n'
                  f'统计：{key_stats}\n'
                  f'参与者：{roster}\n'
                  f'高频词：{vocab}\n\n'
                  f'报告要求：包含概览、热门话题、成员观点、用户需求、潜在合作机会、'
                  f'重要事件、待办事项。仅使用下方片段。\n\n聊天片段：\n{context}')
        try:
            body = llm.chat(model, [{'role': 'system', 'content': REPORT_PROMPT},
                                    {'role': 'user', 'content': prompt}],
                            temperature=0.2, timeout=timeout, max_tokens=max_tokens)
        except llm.ModelError as error:
            note = f'模型未参与生成（{error}），以下为本地统计与原始依据。'
    else:
        note = '未配置可用模型，报告仅包含本地统计与原始依据。'
    markdown = template(spec, stats=stats, participants=participants, topics=topics,
                        todos=todos, citations=citations, body=body, note=note,
                        events=events, shifts=shifts)
    return {'markdown': markdown, 'generated_at': int(time.time()),
            'citations': citations, 'stats': stats, 'note': note}


def to_html(markdown: str, title: str) -> str:
    body = _minimal_markdown(markdown)
    return ('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
            f'<title>{html.escape(title)}</title><style>'
            'body{max-width:860px;margin:40px auto;padding:0 24px;font:15px/1.7 '
            '"HarmonyOS Sans SC","Microsoft YaHei",system-ui,sans-serif;color:#222}'
            'h1{font-size:26px}h2{font-size:19px;margin-top:28px;border-bottom:1px solid #eee;padding-bottom:6px}'
            'table{border-collapse:collapse;width:100%;margin:12px 0}'
            'th,td{border:1px solid #e5e5e5;padding:6px 10px;text-align:left}'
            'blockquote{margin:8px 0;padding:6px 12px;border-left:3px solid #ccc;color:#555;background:#fafafa}'
            'code{background:#f3f3f3;padding:1px 4px;border-radius:3px}'
            '</style></head><body>' + body + '</body></html>')


def _inline(text: str) -> str:
    text = html.escape(text)
    text = re.sub(r'`([^`]+)`', r'<code>\1</code>', text)
    text = re.sub(r'\*\*([^*]+)\*\*', r'<strong>\1</strong>', text)
    return text


def _minimal_markdown(markdown: str) -> str:
    """Small renderer covering the subset our prompts produce."""
    out, lines, index = [], markdown.splitlines(), 0
    while index < len(lines):
        line = lines[index]
        stripped = line.strip()
        if stripped.startswith('|') and index + 1 < len(lines) and set(
                lines[index + 1].replace('|', '').replace(' ', '')) <= {'-'}:
            header = [cell.strip() for cell in stripped.strip('|').split('|')]
            index += 2
            rows = []
            while index < len(lines) and lines[index].strip().startswith('|'):
                rows.append([cell.strip() for cell in lines[index].strip().strip('|').split('|')])
                index += 1
            out.append('<table><thead><tr>' +
                       ''.join(f'<th>{_inline(cell)}</th>' for cell in header) +
                       '</tr></thead><tbody>' +
                       ''.join('<tr>' + ''.join(f'<td>{_inline(cell)}</td>' for cell in row) + '</tr>'
                               for row in rows) + '</tbody></table>')
            continue
        if stripped.startswith('#'):
            level = min(len(stripped) - len(stripped.lstrip('#')), 6)
            out.append(f'<h{level}>{_inline(stripped[level:].strip())}</h{level}>')
        elif stripped.startswith('> '):
            out.append(f'<blockquote>{_inline(stripped[2:])}</blockquote>')
        elif stripped.startswith(('- ', '* ')):
            item = stripped[2:]
            if item.startswith('[ ] '):
                item = '☐ ' + item[4:]
            out.append(f'<li>{_inline(item)}</li>')
        elif stripped == '---':
            out.append('<hr>')
        elif stripped:
            out.append(f'<p>{_inline(stripped)}</p>')
        index += 1
    merged, buffer = [], []
    for piece in out:
        if piece.startswith('<li>'):
            buffer.append(piece)
        else:
            if buffer:
                merged.append('<ul>' + ''.join(buffer) + '</ul>')
                buffer = []
            merged.append(piece)
    if buffer:
        merged.append('<ul>' + ''.join(buffer) + '</ul>')
    return '\n'.join(merged)


def save(markdown: str, path: Path | str, *, as_html: bool = False) -> str:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if as_html or path.suffix.lower() in ('.html', '.htm'):
        title = next((line.lstrip('# ').strip() for line in markdown.splitlines()
                      if line.startswith('# ')), 'Moect AI 报告')
        path.write_text(to_html(markdown, title), encoding='utf-8')
    else:
        path.write_text(markdown, encoding='utf-8')
    return str(path)
