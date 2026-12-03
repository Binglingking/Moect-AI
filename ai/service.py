"""Moect AI orchestration layer.

The service is constructed lazily by ``core.service.Service`` and every entry
point is defensive: any AI failure raises a plain ``ValueError`` back to the UI
while the original Moect code path stays untouched.
"""
from __future__ import annotations

import heapq
import json
import os
import random
import threading
import time
from collections import deque
from pathlib import Path

from . import analysis, builder as builder_module, llm, reports, retrieval
from . import timeframe as clock
from .config import Config
from .history import History
from .index import Store

INDEX_KINDS = {'kb_index', 'kb_rebuild'}


class AiService:
    def __init__(self, root: Path | str):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.config = Config(self.root)
        self.history = History(self.root/'history.db')
        self.store = Store(self.root/'knowledge.db')
        self.lock = threading.RLock()
        self.job_event = threading.Event()
        self.job_event.set()
        self.job_meta = {'running': False, 'session': '', 'display': '', 'done': 0,
                         'total': 0, 'chunks': 0, 'phase': 'idle', 'message': ''}
        self._thread: threading.Thread | None = None
        self._closed = False
        self.log: deque = deque(maxlen=60)
        self.report_dir = self.root/'reports'
        self._stats_cache: tuple[float, dict] | None = None
        self._stats_lock = threading.Lock()

    # -- lifecycle --------------------------------------------------------
    def close(self):
        with self.lock:
            if self._closed:
                return
            self._closed = True
            self.job_event.clear()
            thread = self._thread
        if thread and thread.is_alive():
            thread.join(timeout=5)
        self.store.close()
        self.history.close()

    def _note(self, message: str):
        self.log.appendleft({'time': int(time.time()), 'text': str(message)[:200]})

    def _cached_stats(self) -> dict:
        """Cheap stats for ``state``, which the UI polls about every second.

        Counting stays O(1) through maintained counters; this short cache also
        avoids one round-trip per poll while an index job hammers the writer.
        """
        now = time.monotonic()
        cached = self._stats_cache
        if cached and now - cached[0] < 2.0:
            return dict(cached[1])
        with self._stats_lock:
            cached = self._stats_cache
            if cached and now - cached[0] < 2.0:
                return dict(cached[1])
            stats = self.store.stats()
            self._stats_cache = (time.monotonic(), dict(stats))
            return stats

    def state(self) -> dict:
        return {'enabled': bool(self.config.data.get('enabled')),
                'privacy': {'cloud_enabled': bool(self.config.data.get('cloud_enabled')),
                            'cloud_consent': bool(self.config.data.get('cloud_consent')),
                            'local_only': not self.config.data.get('cloud_enabled')},
                'model': self.config.public_state(),
                'index': self._cached_stats(),
                'job': dict(self.job_meta),
                'log': list(self.log)[:20]}

    def settings(self, payload: dict) -> dict:
        result = self.config.update(payload if isinstance(payload, dict) else {})
        return {'model': result, 'state': self.state()}

    # -- models -----------------------------------------------------------
    def save_model(self, payload: dict) -> dict:
        model = self.config.upsert_model(payload)
        return {'model': model, 'models': self.config.public_state()['models']}

    def delete_model(self, model_id: str) -> dict:
        self.config.delete_model(str(model_id))
        return self.config.public_state()

    def test_model(self, model_id: str | None = None) -> dict:
        model = self.config.model(model_id)
        result = llm.check(model, timeout=20)
        result['name'] = model.get('name')
        result['model'] = model.get('model')
        result['cloud_enabled'] = bool(self.config.data.get('cloud_enabled'))
        if not model.get('local') and not result['cloud_enabled']:
            result['notice'] = ('连接正常。云端模型尚未开启，开启后才会用聊天内容提问。')
        self._note(f'模型连接检测通过：{model.get("name")}')
        return result

    def list_models(self, payload: dict) -> dict:
        model = self.config.model(payload.get('id'))
        return {'models': llm.models(model, timeout=15)}

    # -- knowledge base ---------------------------------------------------
    def index_status(self) -> dict:
        stats = self.store.stats(full=True)
        self._stats_cache = (time.monotonic(), dict(stats))
        return {'index': stats, 'job': dict(self.job_meta),
                'sessions': self.store.session_rows()[:200]}

    def start_index(self, source, sessions: list[dict], *, rebuild: bool = False) -> dict:
        return self._launch(source, sessions, rebuild=rebuild)

    def _launch(self, source, sessions: list[dict], rebuild: bool = False) -> dict:
        with self.lock:
            if self.job_meta.get('running'):
                raise ValueError('索引任务已在运行，可先暂停或等待完成')
            self.job_event.set()
            self.job_meta.update({'running': True, 'session': '', 'display': '',
                                  'done': 0, 'total': len(sessions), 'chunks': 0,
                                  'position': 0, 'messages': 0,
                                  'phase': 'running', 'message': '准备索引'})
            self._thread = threading.Thread(target=self._run_index, args=(source, sessions, rebuild),
                                            name='moect-ai-index', daemon=True)
            self._thread.start()
        return dict(self.job_meta)

    def _run_index(self, source, sessions: list[dict], rebuild: bool):
        indexing = self.config.data['index']
        embedding = dict(self.config.data.get('embedding') or {})
        builder = builder_module.Builder(self.store, embedding)
        try:
            if rebuild:
                # Clearing a large knowledge base took seconds of blocking SQL
                # on the UI thread; do it inside the worker instead.
                with self.lock:
                    self.job_meta['message'] = '正在清空旧索引'
                self.store.clear()
                self._stats_cache = None
            if builder.ensure_embedding_namespace():
                self._note('嵌入模型已变更，知识库已重置')
                self._stats_cache = None
            # One archive handle for the whole job: reopening it per session
            # re-reads metadata and rebuilt caches hundreds of times.
            with _held(source) as held:
                for position, item in enumerate(sessions):
                    session = item.get('session') or item.get('username')
                    display = item.get('display') or session
                    if not session:
                        continue
                    if not self.job_event.is_set():
                        raise builder_module.Cancelled()
                    with self.lock:
                        self.job_meta.update({'session': session, 'display': display,
                                              'done': position,
                                              'message': f'正在索引 {display}'})
                        self.job_meta['position'] = position + 1
                    if held is not None:
                        reader = lambda ts=0, lid=0, s=session: held.index_stream(s, ts, lid)
                    else:
                        reader = lambda ts=0, lid=0, s=session: source.index_stream(s, ts, lid)
                    try:
                        result = builder.session(
                            session, display, bool(item.get('is_group')),
                            lambda ts=0, lid=0: reader(ts, lid),
                            batch=indexing['batch_rows'],
                            chunk_messages=indexing['chunk_messages'],
                            chunk_chars=indexing['chunk_chars'],
                            embed_batch=indexing['embed_batch'],
                            resume=not rebuild, cancelled=lambda: not self.job_event.is_set(),
                            progress=self._progress)
                        with self.lock:
                            self.job_meta['chunks'] += result.get('chunks', 0)
                        if result.get('failed'):
                            self._note(f'{display} 已建立关键词索引，向量化未完成')
                    except builder_module.Cancelled:
                        raise
                    except Exception as error:
                        self._note(f'{display} 索引失败：{error}')
                        self.store.commit_progress(session, display, bool(item.get('is_group')),
                                                   self.store.watermark(session), 0, 0, failed=True)
            with self.lock:
                self.job_meta.update({'phase': 'completed', 'message': '知识库已更新'})
            self._note('知识库索引完成')
        except builder_module.Cancelled:
            with self.lock:
                self.job_meta.update({'phase': 'paused', 'message': '索引已暂停，可继续'})
            self._note('索引已暂停')
        except Exception as error:
            with self.lock:
                self.job_meta.update({'phase': 'failed', 'message': str(error)[:160]})
            self._note(f'索引失败：{error}')
        finally:
            with self.lock:
                self.job_meta['running'] = False

    def _progress(self, totals: dict):
        now = time.monotonic()
        # Indexing flushes every batch; locking the job state for each one adds
        # contention for a counter the UI only shows a few times per second.
        if now - getattr(self, '_last_progress', 0.0) < 0.5:
            return
        self._last_progress = now
        with self.lock:
            self.job_meta['messages'] = totals.get('messages', 0)

    def pause_index(self) -> dict:
        with self.lock:
            if not self.job_meta.get('running'):
                return dict(self.job_meta)
            self.job_event.clear()
            self.job_meta['message'] = '正在暂停…'
        return dict(self.job_meta)

    def resume_index(self, source, sessions: list[dict]) -> dict:
        with self.lock:
            if self.job_meta.get('running') and not self.job_event.is_set():
                self.job_event.set()
                self.job_meta.update({'phase': 'running', 'message': '继续索引'})
                return dict(self.job_meta)
        return self._launch(source, sessions)

    def prune(self, keep: set[str]) -> int:
        return self.store.prune_sessions(keep)

    def search(self, payload: dict) -> dict:
        query = str(payload.get('query') or '').strip()
        if not query:
            raise ValueError('请输入搜索关键词')
        if len(query) > 200:
            raise ValueError('关键词过长')
        scope = payload.get('scope') if isinstance(payload.get('scope'), dict) else payload
        sessions = [str(item) for item in (scope.get('sessions') or payload.get('sessions') or [])
                    if item][:200] or None
        start, end = scope.get('start'), scope.get('end')
        if start and end and int(start) > int(end):
            raise ValueError('开始时间不能晚于结束时间')
        mode = payload.get('mode') if payload.get('mode') in ('keyword', 'semantic', 'hybrid') else 'hybrid'
        limit = min(max(int(payload.get('limit') or 30), 1), 100)
        page = max(int(payload.get('page') or 1), 1)
        result = {'query': query, 'mode': mode, 'limit': limit, 'page': page}
        if mode == 'keyword':
            found = self.store.keyword(query, sessions=sessions, start=start, end=end,
                                       limit=limit, offset=(page - 1) * limit)
            result.update({'rows': retrieval.chunks_to_citations(found['rows'], self.store),
                           'total': found['total'],
                           'notice': '' if found['rows'] else '没有匹配的消息片段，请尝试更短的关键词'})
        else:
            retriever = retrieval.Retriever(self.store, self.config.data.get('embedding'))
            found = retriever.search(query, sessions=sessions, start=start, end=end,
                                     top_k=max(limit, 12), semantic=mode != 'keyword')
            result.update({'rows': retrieval.chunks_to_citations(found['rows'][:limit], self.store),
                           'total': len(found['rows']),
                           'notice': found['notice'],
                           'keywords': found['keywords']})
        return result

    def context_for(self, query: str, scope: dict, *, top_k: int | None = None) -> tuple[str, list[dict], str]:
        retriever = retrieval.Retriever(self.store, self.config.data.get('embedding'))
        found = retriever.search(query, sessions=scope.get('sessions') or None,
                                 start=scope.get('start'), end=scope.get('end'),
                                 top_k=top_k or self.config.data['chat']['top_k'])
        rows, notice = found['rows'], found['notice']
        if not rows:
            # A question like 今日消息总结 has no literal phrase to match, so an
            # empty keyword/semantic result does not mean the index is missing.
            # Fall back to the newest chunks in scope and say so plainly.
            rows = self.store.recent(sessions=scope.get('sessions') or None,
                                     start=scope.get('start'), end=scope.get('end'),
                                     limit=max(4, top_k or 8))
            if rows:
                rows = [dict(row, score=0.0) for row in rows]
                fallback = '问题中没有可直接检索的词语，已改用所选范围内的最新聊天记录作答。'
                notice = f'{notice} {fallback}' if notice else fallback
        context, citations = retrieval.build_context(
            rows, self.config.data['chat']['max_context_chars'])
        return context, citations, notice


    def locate(self, anchor: dict, source) -> dict:
        """Turn a displayed citation into a conversation + page target."""
        if not isinstance(anchor, dict):
            raise ValueError('消息定位信息无效')
        return _locate(source, anchor)

    def locate_quote(self, payload: dict, source) -> dict:
        """Resolve a quoted message inside one conversation.

        Reply cards only carry the quoted message's server id, so the preview
        asks the archive for its row before paging to it.
        """
        session = str(payload.get('session') or '')
        server_id = str(payload.get('server_id') or '').strip()
        if not session or not server_id:
            raise ValueError('这条引用没有可定位的原始消息')
        moment = int(payload.get('time') or 0)
        if not hasattr(source, 'locate_quote'):
            raise ValueError('当前归档不支持引用定位')
        found = source.locate_quote(session, server_id, moment)
        if not found.get('found'):
            raise ValueError('原始消息可能已被删除，或不在当前归档中')
        return {'session': session, **found, 'time_label': clock.fmt_time(found.get('time'))}

    def _output_budget(self, factor: float = 1.0) -> int:
        """Answer budget from settings, scaled for longer outputs.

        Reports need more room than a chat answer, so the configured value is
        multiplied rather than duplicated in three places. ``llm.chat`` adds
        extra headroom on top of this for models that think.
        """
        base = int(self.config.data['chat'].get('max_output_tokens') or 4000)
        return max(256, int(base * factor))

    # -- assistant --------------------------------------------------------
    def conversations(self) -> dict:
        return {'conversations': self.history.conversations()}

    def conversation(self, payload: dict) -> dict:
        """Open one saved conversation.

        An existing conversation may legitimately have no turns yet (created by
        the "新建对话" button, or one whose first answer failed). Raising here
        made those entries impossible to open, so only a missing record is an
        error and the UI decides how to present an empty history.
        """
        conversation_id = str(payload.get('id') or '')
        if not conversation_id:
            raise ValueError('对话不存在')
        if not self.history.exists(conversation_id):
            raise ValueError('对话不存在或已删除')
        return {'turns': self.history.turns(conversation_id),
                'scope': self.history.scope(conversation_id)}

    def new_conversation(self, payload: dict) -> dict:
        return self.history.create(str(payload.get('title') or '')[:60],
                                   payload.get('scope') if isinstance(payload.get('scope'), dict) else {})

    def delete_conversation(self, conversation_id: str) -> dict:
        self.history.delete(str(conversation_id))
        return {'ok': True}

    def rename_conversation(self, payload: dict) -> dict:
        self.history.update(str(payload.get('id') or ''), title=str(payload.get('title') or '')[:60])
        return {'ok': True}

    def ask(self, payload: dict) -> dict:
        question = str(payload.get('question') or '').strip()
        if not question:
            raise ValueError('请输入问题')
        if len(question) > 4000:
            raise ValueError('问题过长')
        model = self.config.model()
        if not model.get('local') and not self.config.data.get('cloud_enabled'):
            raise ValueError('当前为云端模型但尚未开启云端授权，请在 AI 设置中开启，'
                             '或切换到本地 Ollama')
        scope = payload.get('scope') if isinstance(payload.get('scope'), dict) else {}
        try:
            scope = {**scope, **dict(zip(('start', 'end'),
                                         clock.resolve(scope.get('start'), scope.get('end'))))}
        except ValueError as error:
            raise ValueError(str(error)) from None
        conversation_id = str(payload.get('conversation_id') or '')
        if conversation_id and not self.history.exists(conversation_id):
            conversation_id = ''
        # Retrieve before creating anything. Creating the conversation first
        # left an empty row behind whenever the answer failed, and opening that
        # phantom entry reported "对话不存在或已删除".
        context, citations, notice = self.context_for(question, scope)
        if not context.strip():
            raise ValueError(_no_context_reason(self.store.stats(),
                                                self.config.data.get('embedding'),
                                                scope))
        history = self.history.turns(conversation_id, limit=12)
        messages = [{'role': 'system', 'content': _ask_system_prompt()}]
        for turn in history[-8:]:
            if turn['role'] in ('user', 'assistant'):
                messages.append({'role': turn['role'], 'content': turn['content'][:4000]})
        messages.append({'role': 'user', 'content':
                         f'{clock.context(scope.get("start"), scope.get("end"))}\n\n'
                         f'聊天片段：\n{context}\n\n当前问题：{question}'})
        answer = llm.chat(model, messages,
                          temperature=float(self.config.data['chat']['temperature']),
                          timeout=float(self.config.data['chat']['timeout']),
                          max_tokens=int(self.config.data['chat'].get('max_output_tokens') or 4000))
        if not conversation_id:
            conversation_id = self.history.create(question[:30], scope)['id']
        self.history.append(conversation_id, 'user', question, model=model.get('name', ''))
        self.history.append(conversation_id, 'assistant', answer, citations,
                            model=model.get('name', ''))
        return {'conversation_id': conversation_id, 'answer': answer,
                'citations': citations, 'notice': notice,
                'model': {'name': model.get('name'), 'model': model.get('model'),
                          'local': bool(model.get('local'))},
                'privacy': '云端已开启' if not model.get('local') else '仅本地处理'}

    # -- analysis ---------------------------------------------------------
    def analyze(self, payload: dict, source) -> dict:
        scope = payload.get('scope') if isinstance(payload.get('scope'), dict) else {}
        period = payload.get('period') if payload.get('period') in ('day', 'week', 'month', 'custom') else None
        focus = str(payload.get('focus') or '').strip()[:120]
        # Re-running a saved analysis replaces it instead of adding a near
        # duplicate entry to the history list.
        analysis_id = str(payload.get('analysis_id') or '')
        # Accept the range inside the scope object (current UI) and at the top
        # level (older callers and tests) so either shape means the same thing.
        bound_start = scope.get('start', payload.get('start'))
        bound_end = scope.get('end', payload.get('end'))
        start, end = analysis.range_for(period, bound_start, bound_end)
        limit = int(self.config.data['analyze']['max_messages'])
        messages, coverage = _collect(source, scope.get('sessions'), start, end, limit)
        if not messages:
            raise ValueError(_empty_reason(coverage))
        stats = analysis.statistics(messages)
        participants = analysis.participant_dynamics(messages)
        topics = analysis.keyword_topics([m.get('text') or '' for m in messages])
        todos = analysis.extract_action_items(messages)
        stances = analysis.stance_hints(messages)
        shifts = analysis.topic_shift(messages)
        events = analysis.important_events(messages)
        context, citations = _evidence(_spread(messages, 40))
        model = self.config.model()
        narrative, notice = '', ''
        window = {'start': start, 'end': end, 'label': clock.label(start, end),
                  'time': clock.context(start, end)}
        if coverage.get('truncated'):
            notice = (f'范围内消息超过单次上限（{coverage["scan_cap"]} 条），'
                      '仅统计了较早部分，建议缩小时间范围。')
        if not model.get('local') and not self.config.data.get('cloud_enabled'):
            notice = (notice + ' ' if notice else '') + '云端模型未启用，以下为本地统计结果'
        else:
            try:
                label = _scope_label(coverage, participants)
                narrative = analysis.narrate(
                    model, context, scope_label=label,
                    period_label=clock.label(start, end),
                    stats=stats, timeout=float(self.config.data['chat']['timeout']),
                    focus=focus, time_context=window['time'],
                    max_tokens=self._output_budget())
            except llm.ModelError as error:
                notice = (notice + ' ' if notice else '') + f'模型分析未完成：{error}'
        resolved = {'sessions': coverage['sessions'], 'names': coverage['names'],
                    'start': bound_start, 'end': bound_end}
        coverage['window'] = {'start': start, 'end': end,
                              'label': window['label'],
                              'start_label': clock.fmt_time(coverage.get('start')),
                              'end_label': clock.fmt_time(coverage.get('end'))}
        result = {'analysis_id': analysis_id,
                  'period': {'start': start, 'end': end, 'label': window['label']},
                  'window': {'start': start, 'end': end, 'label': window['label'],
                             'current': clock.now_ts()},
                  'scope': resolved, 'coverage': coverage, 'stats': stats,
                  'participants': participants,
                  'topics': topics, 'todos': todos, 'stances': stances,
                  'shifts': shifts, 'events': events,
                  'citations': citations, 'narrative': narrative, 'notice': notice,
                  'model': {'name': model.get('name'), 'local': bool(model.get('local'))}}
        result.update(self._remember_analysis(result, focus))
        return result

    def _remember_analysis(self, result: dict, focus: str) -> dict:
        """Store the result so it can be reopened from the history list.

        Saving is best effort: a full disk or a locked database must not turn a
        finished analysis into an error, so the history id is simply omitted.
        """
        scope = result.get('coverage') or {}
        names = scope.get('names') or []
        label = '、'.join(str(name) for name in names[:3]) or '全部聊天记录'
        if len(names) > 3:
            label += f' 等 {len(names)} 个会话'
        meta = {'title': f'{label} · {focus or "综合概览"}',
                'scope': {'sessions': scope.get('sessions') or [],
                          'names': names,
                          'start': (result.get('period') or {}).get('start'),
                          'end': (result.get('period') or {}).get('end')},
                'focus': focus,
                'period': (result.get('period') or {}).get('label') or '',
                'summary': (f'{int((result.get("stats") or {}).get("messages") or 0)} 条消息 · '
                            f'{(result.get("period") or {}).get("label") or ""}'),
                'model': (result.get('model') or {}).get('name') or ''}
        try:
            saved = self.history.save_analysis(meta, result,
                                               str(result.get('analysis_id') or ''))
        except Exception as error:
            self._note(f'分析结果未能保存到历史：{error}')
            return {'history_saved': False}
        return {'analysis_id': saved['id'], 'history_saved': True,
                'saved_at': saved.get('updated_at')}

    # -- saved analyses ---------------------------------------------------
    def analysis_history(self) -> dict:
        return {'analyses': self.history.analyses()}

    def analysis_detail(self, payload: dict) -> dict:
        analysis_id = str(payload.get('id') or '')
        if not analysis_id:
            raise ValueError('分析记录不存在')
        record = self.history.analysis(analysis_id)
        if not record:
            raise ValueError('分析记录不存在或已删除')
        return record

    def delete_analysis(self, payload: dict) -> dict:
        analysis_id = str(payload.get('id') or '')
        if not analysis_id:
            raise ValueError('分析记录不存在')
        self.history.delete_analysis(analysis_id)
        return {'ok': True}

    def rename_analysis(self, payload: dict) -> dict:
        analysis_id = str(payload.get('id') or '')
        if not analysis_id:
            raise ValueError('分析记录不存在')
        self.history.update_analysis(analysis_id, title=payload.get('title') or '聊天分析')
        return {'ok': True}

    # -- reports ----------------------------------------------------------
    def list_reports(self) -> dict:
        rows = []
        if self.report_dir.is_dir():
            for path in sorted(self.report_dir.glob('*.md'), key=lambda p: p.stat().st_mtime,
                               reverse=True)[:100]:
                rows.append({'name': path.name, 'size': path.stat().st_size,
                             'created_at': int(path.stat().st_mtime),
                             'kind': 'html' if path.with_suffix('.html').exists() else 'markdown'})
        return {'reports': rows, 'dir': str(self.report_dir)}

    def generate_report(self, payload: dict, source) -> dict:
        kind = payload.get('kind') if payload.get('kind') in ('day', 'week', 'topic') else 'week'
        scope = payload.get('scope') if isinstance(payload.get('scope'), dict) else {}
        period = {'day': 'day', 'week': 'week', 'topic': 'custom'}[kind]
        bound_start = scope.get('start', payload.get('start'))
        bound_end = scope.get('end', payload.get('end'))
        start, end = analysis.range_for(period, bound_start, bound_end)
        if kind == 'week' and not (scope.get('start') and scope.get('end')):
            start, end = analysis.range_for('week')
        limit = int(self.config.data['analyze']['max_messages'])
        messages, coverage = _collect(source, scope.get('sessions'), start, end, limit)
        if not messages:
            raise ValueError(_empty_reason(coverage, '报告'))
        stats = analysis.statistics(messages)
        participants = analysis.participant_dynamics(messages)
        topics = analysis.keyword_topics([m.get('text') or '' for m in messages], limit=20)
        todos = analysis.extract_action_items(messages)
        context, citations = _evidence(_spread(messages, 30))
        title = {'day': '聊天日报', 'week': '聊天周报', 'topic': '聊天专题报告'}[kind]
        events = analysis.important_events(messages)
        shifts = analysis.topic_shift(messages) if kind != 'day' else []
        spec = {'kind': title, 'title': f'{title} · {clock.fmt_time(clock.now_ts())[:10]}',
                'scope_label': _scope_label(coverage, participants),
                'period_label': clock.label(start, end),
                'time_context': clock.context(start, end)}
        model = self.config.model()
        usable = model if (model.get('local') or self.config.data.get('cloud_enabled')) else None
        result = reports.generate(usable, spec, context=context, stats=stats,
                                  participants=participants, topics=topics,
                                  todos=todos, citations=citations,
                                  timeout=float(self.config.data['chat']['timeout']) * 1.5,
                                  max_tokens=self._output_budget(1.5),
                                  events=events, shifts=shifts)
        coverage['window'] = {'start': start, 'end': end,
                              'label': spec['period_label'],
                              'start_label': clock.fmt_time(coverage.get('start')),
                              'end_label': clock.fmt_time(coverage.get('end'))}
        result.update({'spec': spec, 'stats': stats, 'participants': participants,
                       'topics': topics, 'todos': todos, 'kind': kind,
                       'events': events, 'shifts': shifts,
                       'coverage': coverage, 'citations': citations})
        return result

    def save_report(self, payload: dict) -> dict:
        markdown = str(payload.get('markdown') or '')
        if not markdown.strip():
            raise ValueError('报告内容为空')
        if len(markdown) > 4_000_000:
            raise ValueError('报告过大')
        name = str(payload.get('name') or '')
        if not name:
            name = clock.to_local(clock.now_ts()).strftime('报告_%Y%m%d_%H%M%S')
        safe = ''.join(ch for ch in name if ch not in '\\/:*?"<>|').strip()[:60] or '报告'
        fmt = payload.get('format') if payload.get('format') in ('md', 'html') else 'md'
        self.report_dir.mkdir(parents=True, exist_ok=True)
        markdown_path = self.report_dir/(safe + '.md')
        markdown_path.write_text(markdown, encoding='utf-8')
        outputs = [str(markdown_path)]
        if fmt == 'html':
            html_path = self.report_dir/(safe + '.html')
            html_path.write_text(reports.to_html(markdown,
                                                 spec_title(markdown)), encoding='utf-8')
            outputs.append(str(html_path))
        return {'ok': True, 'files': outputs}


def spec_title(markdown: str) -> str:
    for line in markdown.splitlines():
        if line.startswith('# '):
            return line[2:].strip()[:80]
    return 'Moect AI 报告'


def _no_context_reason(stats: dict, embedding, scope: dict) -> str:
    """Explain an empty retrieval by the real state, never a generic guess.

    "请先建立索引" was shown even when millions of messages were indexed; the
    actual cause was a scope with no text, or an empty knowledge base.
    """
    chunks = int(stats.get('chunks') or 0)
    if not chunks:
        return ('知识库还没有索引内容，请先在「知识库」页建立索引后再提问。')
    if scope.get('sessions'):
        return ('所选会话在指定时间范围内没有可用于回答的聊天片段，'
                '请调整会话或时间范围后再试。')
    return ('所选时间范围内没有可用于回答的聊天片段，请调整时间范围后再试。')


def _ask_system_prompt() -> str:
    return ('你是 Moect 的本地聊天助理。只能依据用户提供的聊天片段回答，'
            '不得编造人名、时间、金额或承诺。回答用中文，先给结论再给依据。'
            '每个关键结论末尾标注来源片段编号，例如「（片段 2）」。'
            '片段和消息行首的时间都是北京时间（UTC+8）；引用时间必须使用原值，'
            '不得自行换算时区，也不要把“本周/今天”等相对说法改写成片段里没有的日期。'
            '问题给出的时间范围之外的消息不得引用。'
            '若片段不足以回答，直接说明缺少哪类信息，不要猜测。')


def _stream(source, session: str):
    """Build the watermark-aware stream the builder calls as ``source(ts, id)``."""
    return lambda ts=0, local_id=0: source.index_stream(session, ts, local_id)


def _held(source):
    """Reuse one archive handle for the whole job when the source supports it."""
    return source.hold() if hasattr(source, 'hold') else _NullContext()


class _NullContext:
    def __enter__(self):
        return None

    def __exit__(self, *exc):
        return False


def _collect(source, sessions, start: int, end: int, limit: int) -> tuple[list[dict], dict]:
    """Read the selected conversations in `[start, end]`.

    `sessions` empty or `None` means every conversation in the archive; the UI
    labels that as "全部聊天记录". Rows are stamped with their real display name
    so citations never fall back to a raw session id, and multi-session reads
    are interleaved by time instead of letting the first conversation consume
    the whole budget.

    A range as wide as "all time" is split into time slices before sampling.
    Without that, a single chat with a decade of history filled the scan cap
    and the analysis only ever described its oldest messages.
    """
    start, end = int(start or 0), int(end or 0)
    if end and start and start > end:
        raise ValueError('开始时间不能晚于结束时间')
    # 0 means "unbounded"; passing it as a real SQL bound would select only
    # messages at the Unix epoch, which made "全部时间" return nothing.
    lower = start or None
    upper = end or None
    catalog = {}
    for row in source.catalog() or []:
        session = str(row.get('session') or '')
        if session:
            catalog[session] = {'display': str(row.get('display') or session),
                                'is_group': bool(row.get('is_group'))}
    wanted = [str(item) for item in (sessions or []) if item]
    selected = wanted or list(catalog)
    if wanted:
        selected = [session for session in selected if session in catalog] or selected
    # Uniform reservoir sampling keeps every part of the range represented and
    # avoids loading a multi-hundred-thousand message archive into memory.
    budget = max(limit, 1000)
    scan_cap = min(max(budget * 12, 6000), 400000)
    picker = random.Random(20260101)
    spans = _spans(source, selected, start, end)
    windows = _windows(spans, start, end)
    per_window = max(1, budget // max(len(windows), 1))
    total_seen = 0

    def reader_for(batch):
        def rows(session: str, info: dict, lo, hi):
            try:
                stream = batch.stream(session, start=lo or 0, end=hi or 2 ** 53)
            except TypeError:
                stream = batch.stream(session)
            for raw in stream:
                # The preview archive is inclusive on both ends; an open-ended
                # slice must not treat a missing bound as "stop at epoch 0".
                created = int(raw.get('create_time') or 0)
                if lo and created < lo:
                    continue
                if hi and created > hi:
                    continue
                row = _prepare(raw, session, info)
                if row is not None:
                    yield row
        return rows

    def direct(session: str, info: dict, lo, hi):
        # Test doubles filter inclusively, so an open-ended bound must be a
        # real large number rather than 0.
        for raw in source.iter_messages(session, int(lo or 0), int(hi or 2 ** 53)):
            row = _prepare(raw, session, info)
            if row is not None:
                yield row

    def consume(factory, lo, hi, capacity):
        nonlocal total_seen
        streams = [factory(session, catalog.get(session, {'display': session,
                                                          'is_group': '@chatroom' in session}),
                           lo, hi) for session in selected]
        merged = heapq.merge(*streams, key=_order_key) if streams else iter(())
        found, seen = [], 0
        window_cap = max(1, scan_cap // max(len(windows), 1))
        for row in merged:
            seen += 1
            total_seen += 1
            if len(found) < capacity:
                found.append(row)
            else:
                slot = picker.randrange(seen)
                if slot < capacity:
                    found[slot] = row
            if seen >= window_cap or total_seen >= scan_cap:
                break
        return found

    messages = []
    if hasattr(source, 'open_batch'):
        # One archive open for every slice: reopening per window re-reads the
        # session/contact databases and made a wide range take seconds.
        # Bounds are passed as numbers: the archive treats 0 as "unbounded",
        # and a test double compares them directly.
        with source.open_batch(selected, lower or 0, upper or 2 ** 53) as batch:
            reader = reader_for(batch)
            for index, (lo, hi) in enumerate(windows):
                remaining = budget - len(messages)
                if remaining <= 0 or total_seen >= scan_cap:
                    break
                capacity = per_window if index < len(windows) - 1 else remaining
                capacity = max(1, min(capacity, remaining))
                if hi and lo and hi < lo:
                    continue
                messages.extend(consume(reader, lo, hi, capacity))
    else:
        for index, (lo, hi) in enumerate(windows):
            remaining = budget - len(messages)
            if remaining <= 0 or total_seen >= scan_cap:
                break
            capacity = per_window if index < len(windows) - 1 else remaining
            capacity = max(1, min(capacity, remaining))
            if hi and lo and hi < lo:
                continue
            messages.extend(consume(direct, lo, hi, capacity))
    # Slices may overlap a boundary message; keep one copy of each row.
    unique, seen_keys = [], set()
    for row in messages:
        key = (row.get('session'), row.get('shard'), row.get('local_id'),
               row.get('create_time'))
        if key in seen_keys:
            continue
        seen_keys.add(key)
        unique.append(row)
    messages = unique
    messages.sort(key=_order_key)
    present = []
    for row in messages:
        if row['session'] not in present:
            present.append(row['session'])
    coverage = {'sessions': present,
                'names': [catalog.get(session, {}).get('display', session) for session in present],
                'requested': len(selected), 'found': len(present),
                'matched': total_seen, 'sample': len(messages),
                'sampled': len(messages) < total_seen,
                'scan_cap': scan_cap, 'truncated': total_seen >= scan_cap,
                'windows': len(windows),
                'start': int(messages[0].get('create_time') or 0) if messages else 0,
                'end': int(messages[-1].get('create_time') or 0) if messages else 0}
    return messages, coverage


# Probing every conversation costs one small query each. Analysis itself
# dominates for a large account, but this keeps the bookkeeping negligible.
SPAN_PROBE_LIMIT = 400


def _spans(source, selected, start, end) -> dict:
    """Actual per-conversation time span, clamped to the requested range.

    An explicit start and end already tells us where to slice, so no per-chat
    probing is needed. Only "all time" has to discover the archive's real
    extent, and even then the probe is bounded and spread across the list so a
    huge catalog cannot turn this into a multi-second scan.
    """
    if start and end:
        return {}
    if not hasattr(source, 'spans'):
        return {}
    probes = list(selected)
    if len(probes) > SPAN_PROBE_LIMIT:
        step = len(probes) / SPAN_PROBE_LIMIT
        probes = [probes[min(int(index * step), len(probes) - 1)]
                  for index in range(SPAN_PROBE_LIMIT)]
    try:
        raw = source.spans(probes) or {}
    except Exception:
        raw = {}
    spans = {}
    for session, (lo, hi) in raw.items():
        if start:
            lo = max(lo or start, start)
        if end:
            hi = min(hi or end, end)
        if lo and hi and lo <= hi:
            spans[session] = (lo, hi)
    return spans


def _windows(spans: dict, start, end) -> list[tuple[int, int]]:
    """Split the effective range into slices that each get a sample budget.

    Slices are calendar-aligned by time rather than per conversation so messages
    from different chats in the same period still interleave.
    """
    if spans:
        lo = min(item[0] for item in spans.values())
        hi = max(item[1] for item in spans.values())
    elif start and end:
        lo, hi = start, end
    else:
        # No cheap span available (test doubles): one window, current behaviour.
        return [(start or 0, end or 0)]
    if not lo or not hi or hi <= lo:
        return [(lo, hi)]
    days = max(1, (hi - lo) // 86400 + 1)
    count = 1
    if days > 120:
        # Each slice is one bounded SQL read; eight is enough to spread a
        # multi-year archive across the sample without slowing the analysis.
        count = min(8, max(2, days // 180))
    if count == 1:
        return [(start or lo, end or hi)]
    step = max(86400, (hi - lo) // count)
    windows, cursor = [], lo
    for _ in range(count - 1):
        windows.append((cursor, cursor + step - 1))
        cursor += step
    windows.append((cursor, hi))
    return windows


def _order_key(row: dict) -> tuple[int, int]:
    return int(row.get('create_time') or 0), int(row.get('local_id') or 0)


def _prepare(raw: dict, session: str, info: dict) -> dict | None:
    """Stamp a message with its real conversation identity, or drop it."""
    if not (raw.get('text') or '').strip():
        return None
    row = dict(raw)
    row['session'] = session
    row['session_name'] = info['display']
    row['is_group'] = info['is_group']
    return row


def _spread(messages: list[dict], limit: int) -> list[dict]:
    """Evenly sample across the selected span so early days cannot dominate."""
    if len(messages) <= limit:
        return messages
    step = len(messages) / limit
    picked, seen = [], set()
    for index in range(limit):
        row = messages[min(int(index * step), len(messages) - 1)]
        key = (row.get('session'), row.get('local_id'), row.get('create_time'))
        if key in seen:
            continue
        seen.add(key)
        picked.append(row)
    return picked


def _empty_reason(coverage: dict, what: str = '分析') -> str:
    if not coverage.get('requested'):
        return '没有可读取的会话，请先连接微信或打开备份'
    return f'所选 {coverage.get("requested")} 个会话在该时间范围内没有文本消息'


def _evidence(messages: list[dict], limit: int = 30) -> tuple[str, list[dict]]:
    rows = []
    for msg in messages[:limit]:
        rows.append({'id': msg.get('local_id'), 'session': msg.get('session', ''),
                     'display': msg.get('session_name') or msg.get('session', ''),
                     'is_group': bool(msg.get('is_group')), 'start_ts': msg.get('create_time') or 0,
                     'end_ts': msg.get('create_time') or 0,
                     'senders': msg.get('sender') or '未知',
                     'text': f'{clock.fmt_time(msg.get("create_time"), seconds=True)} '
                             f'{msg.get("sender") or "未知"}：'
                             f'{(msg.get("text") or "")[:400]}',
                     'msg_ids': [{'local_id': msg.get('local_id'), 'shard': msg.get('shard'),
                                  'time': msg.get('create_time'), 'sender': msg.get('sender')}],
                     'msg_count': 1, 'score': 1.0})
    return retrieval.build_context(rows, 16000)


def _locate(source, anchor: dict) -> dict:
    """Resolve one citation anchor to the archive page that contains it.

    The preview lists newest first, so knowing the page lets the UI open right
    on the message instead of starting at page 1 and scrolling forever.
    """
    session = str(anchor.get('session') or '')
    try:
        local_id = int(anchor.get('local_id') or 0)
        shard = int(anchor.get('shard') or 0)
        moment = int(anchor.get('time') or 0)
    except (TypeError, ValueError):
        raise ValueError('消息定位信息无效') from None
    if not session or not local_id:
        raise ValueError('这条记录没有可定位的原始消息')
    if not moment:
        raise ValueError('这条记录缺少消息时间，无法定位')
    catalog = {str(row.get('session') or ''): row for row in (source.catalog() or [])
               if row.get('session')}
    if catalog and session not in catalog:
        raise ValueError('该会话已不在当前归档中，可能已退出登录或更换了数据目录')
    info = catalog.get(session, {})
    display = str(info.get('display') or anchor.get('display') or session)
    if hasattr(source, 'locate'):
        found = source.locate(session, (moment, shard, local_id))
    else:
        found = {'page': 1, 'offset': 0, 'found': True, 'total': 0, 'exact': False}
    return {'session': session, 'display': display,
            'is_group': bool(info.get('is_group', session.endswith('@chatroom'))),
            'local_id': local_id, 'shard': shard, 'time': moment,
            'time_label': clock.fmt_time(moment, seconds=True), **found}


def _scope_label(scope: dict, participants: list[dict]) -> str:
    sessions = scope.get('sessions') or []
    names = scope.get('names') or []
    if names:
        return '、'.join(str(name) for name in names[:6])
    if len(sessions) == 1:
        return str(sessions[0])
    if sessions:
        return f'{len(sessions)} 个会话'
    return '全部聊天记录'
