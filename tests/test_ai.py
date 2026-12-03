"""Independent tests for the AI package: no model server, no archive writes."""
import json
import os
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ai import analysis, builder, index, reports, retrieval, timeframe
from ai.config import Config, protect, unprotect
from ai.history import History
from ai.service import AiService


def messages(count=40, session='g1@chatroom', base=None):
    base = base or int(time.time()) - 86400 * 3
    rows = []
    for position in range(count):
        sender = '张三' if position % 3 else '李四'
        text = (f'第{position}条：周三之前需要确认发布会物料，麻烦发我最终稿'
                if position % 7 == 0 else f'第{position}条讨论产品排期与预算')
        rows.append({'local_id': position + 1, 'shard': 0,
                     'create_time': base + position * 600,
                     'time_str': time.strftime('%Y-%m-%d %H:%M:%S',
                                               time.localtime(base + position * 600)),
                     'sender': sender, 'text': text, 'kind': 'text',
                     'session': session})
    return rows


class Source:
    def __init__(self, rows, catalog=None):
        self.rows = rows
        self._catalog = catalog
        self.batch_opens = 0

    def index_stream(self, session, watermark_ts=0, watermark_id=0):
        for row in self.rows:
            if row['session'] != session:
                continue
            if watermark_ts and (row['create_time'], row['local_id']) <= (watermark_ts, watermark_id):
                continue
            yield row

    def iter_messages(self, session, start, end):
        for row in self.rows:
            if row['session'] == session and start <= row['create_time'] <= end:
                yield row

    def catalog(self):
        if self._catalog is not None:
            return self._catalog
        return [{'session': 'g1@chatroom', 'display': '产品群', 'is_group': True}]

    def open_batch(self, sessions, start, end):
        source = self

        class Batch:
            def __enter__(self):
                source.batch_opens += 1
                return self

            def stream(self, session):
                return source.iter_messages(session, start, end)

            def __exit__(self, *exc):
                return False

        return Batch()


def two_sessions(count=60):
    """Two conversations interleaved in time, with a known per-session name."""
    base = int(time.time()) - 86400 * 3
    rows = messages(count, session='g1@chatroom', base=base)
    other = messages(count, session='wxid_friend', base=base + 300)
    for row in other:
        row['local_id'] += 1000
        row['text'] = f'好友消息 {row["local_id"]}：明天一起看发布会物料'
    catalog = [{'session': 'g1@chatroom', 'display': '产品群', 'is_group': True},
               {'session': 'wxid_friend', 'display': '王小明', 'is_group': False}]
    return rows + other, catalog


class ConfigTests(unittest.TestCase):
    def test_defaults_offer_cloud_presets_while_cloud_stays_off(self):
        with tempfile.TemporaryDirectory() as folder:
            config = Config(folder)
            self.assertFalse(config.data['cloud_enabled'])
            self.assertFalse(config.data['cloud_consent'])
            models = config.data['models']
            vendors = {row['vendor'] for row in models}
            self.assertIn('deepseek', vendors)
            self.assertIn('mimo', vendors)
            self.assertIn('openrouter', vendors)
            self.assertIn('ollama', vendors)
            # Local Ollama stays available as the offline fallback.
            self.assertTrue(any(row['local'] for row in models))
            self.assertFalse(next(row for row in models if row['id'] == 'deepseek-default')['local'])
            self.assertNotIn('api_key', config.public_state()['models'][0])
            self.assertTrue(config.public_state()['vendors'])

    def test_vendor_preset_drives_auth_and_token_parameter(self):
        with tempfile.TemporaryDirectory() as folder:
            config = Config(folder)
            mimo = next(row for row in config.data['models'] if row['vendor'] == 'mimo')
            self.assertEqual(mimo['auth'], 'api-key')
            self.assertEqual(mimo['token_param'], 'max_completion_tokens')
            self.assertEqual(mimo['base_url'], 'https://api.xiaomimimo.com/v1')
            deepseek = next(row for row in config.data['models'] if row['vendor'] == 'deepseek')
            self.assertEqual(deepseek['auth'], 'bearer')
            self.assertEqual(deepseek['token_param'], 'max_tokens')
            saved = config.upsert_model({'vendor': 'mimo', 'name': '小米',
                                         'base_url': 'https://api.xiaomimimo.com/v1',
                                         'model': 'mimo-v2-flash', 'api_key': 'sk-mimo'})
            self.assertEqual(saved['auth'], 'api-key')
            self.assertNotIn('api_key', saved)

    def test_catalogue_lists_current_vendor_models(self):
        from ai import catalog
        mimo = catalog.chat_models('mimo')
        for name in ('mimo-v2.6-flash', 'mimo-v2.6-pro', 'mimo-v2.6-pro-ultraspeed'):
            self.assertIn(name, mimo)
        self.assertNotIn('mimo-v2-flash', mimo, 'v2.5 generation is retired')
        sensenova = catalog.chat_models('sensenova')
        self.assertIn('sensenova-6.8-flash-lite', sensenova)
        self.assertIn('SenseChat-5', sensenova)
        # Media and embedding models must never be offered as chat targets.
        self.assertNotIn('qwen3.7-text-embedding', sensenova)
        self.assertNotIn('sensenova-u1-pro', sensenova)
        self.assertNotIn('mimo-v2.5-tts', mimo)

    def test_catalogue_documents_endpoints_and_parameters(self):
        from ai import catalog
        for key, spec in catalog.AI_CATALOG.items():
            self.assertTrue(spec['endpoints'], key)
            self.assertIn('messages', spec['required'], key)
            self.assertTrue(spec['parameters'], key)
            for endpoint in spec['endpoints']:
                self.assertTrue(endpoint['base_url'].startswith('http'), key)
        self.assertEqual(catalog.token_param_for('mimo', 'https://api.xiaomimimo.com/v1'),
                         'max_completion_tokens')
        self.assertEqual(catalog.token_param_for('sensenova', 'https://token.sensenova.cn/v1'),
                         'max_tokens')
        self.assertEqual(
            catalog.token_param_for('sensenova', 'https://api.sensenova.cn/compatible-mode/v2'),
            'max_completion_tokens')

    def test_preset_offers_new_vendors_and_their_models(self):
        with tempfile.TemporaryDirectory() as folder:
            config = Config(folder)
            vendors = {row['id']: row for row in config.public_state()['vendors']}
            self.assertIn('sensenova', vendors)
            self.assertIn('mimo-v2.6-pro', vendors['mimo']['models'])
            self.assertGreater(len(vendors['sensenova']['models']), 1)
            for row in vendors.values():
                self.assertTrue(row['endpoints'])
                self.assertTrue(row['notes'] or row['id'] == 'openai')

    def test_saved_sensenova_endpoint_picks_its_own_token_parameter(self):
        with tempfile.TemporaryDirectory() as folder:
            config = Config(folder)
            compat = config.upsert_model({
                'vendor': 'sensenova', 'name': '商汤兼容模式',
                'base_url': 'https://api.sensenova.cn/compatible-mode/v2',
                'model': 'SenseChat-5'})
            self.assertEqual(compat['token_param'], 'max_completion_tokens')
            opened = config.upsert_model({
                'vendor': 'sensenova', 'name': '日日新',
                'base_url': 'https://token.sensenova.cn/v1',
                'model': 'sensenova-6.8-flash-lite'})
            self.assertEqual(opened['token_param'], 'max_tokens')

    def test_retired_model_names_are_upgraded_on_load(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder)/'config.json').write_text(json.dumps({'models': [
                {'id': 'm', 'vendor': 'mimo', 'kind': 'openai',
                 'base_url': 'https://api.xiaomimimo.com/v1', 'model': 'mimo-v2-flash'},
                {'id': 's', 'vendor': 'sensenova', 'kind': 'openai',
                 'base_url': 'https://token.sensenova.cn/v1',
                 'model': 'sensenova-6.7-flash'}], 'active_model': 'm'}), encoding='utf-8')
            config = Config(folder)
            self.assertEqual(config.model('m')['model'], 'mimo-v2.6-flash')
            self.assertEqual(config.model('s')['model'], 'sensenova-6.8-flash-lite')

    def test_key_family_repairs_saved_endpoint(self):
        """A tp- key saved next to the pay-as-you-go URL is moved, not rejected."""
        with tempfile.TemporaryDirectory() as folder:
            config = Config(folder)
            saved = config.upsert_model({
                'vendor': 'mimo', 'name': 'MiMo',
                'base_url': 'https://api.xiaomimimo.com/v1',
                'model': 'mimo-v2.6-pro', 'api_key': 'tp-subscription'})
            self.assertEqual(saved['base_url'], 'https://token-plan-cn.xiaomimimo.com/v1')
            self.assertIn('token-plan-cn', saved['notice'])
            again = config.upsert_model({
                'vendor': 'mimo', 'name': 'MiMo', 'id': saved['id'],
                'base_url': 'https://api.xiaomimimo.com/v1',
                'model': 'mimo-v2.6-pro', 'api_key': 'sk-payg'})
            self.assertEqual(again['base_url'], 'https://api.xiaomimimo.com/v1')

    def test_switching_active_model_validates_identity(self):
        with tempfile.TemporaryDirectory() as folder:
            config = Config(folder)
            config.update({'active_model': 'local-default'})
            self.assertEqual(config.model()['vendor'], 'ollama')
            with self.assertRaises(ValueError):
                config.update({'active_model': 'missing'})

    def test_cloud_requires_explicit_consent(self):
        with tempfile.TemporaryDirectory() as folder:
            config = Config(folder)
            config.update({'cloud_enabled': True})
            self.assertFalse(config.data['cloud_enabled'])
            config.update({'grant_cloud_consent': True, 'cloud_enabled': True})
            self.assertTrue(config.data['cloud_enabled'])
            config.update({'revoke_cloud_consent': True})
            self.assertFalse(config.data['cloud_enabled'])
            self.assertFalse(config.data['cloud_consent'])

    def test_plain_http_cloud_endpoint_is_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            config = Config(folder)
            with self.assertRaises(ValueError):
                config.upsert_model({'kind': 'openai', 'name': 'x',
                                     'base_url': 'http://api.example.com/v1', 'model': 'm'})

    def test_secret_never_saved_in_plaintext(self):
        with tempfile.TemporaryDirectory() as folder:
            config = Config(folder)
            config.upsert_model({'kind': 'openai', 'name': 'x', 'model': 'm',
                                 'base_url': 'https://api.example.com/v1',
                                 'api_key': 'sk-test-123456'})
            raw = (Path(folder)/'config.json').read_text(encoding='utf-8')
            self.assertNotIn('sk-test-123456', raw)
            model = next(row for row in config.data['models'] if row.get('api_key'))
            self.assertTrue(model['api_key'])
            if os.name == 'nt':
                self.assertEqual(unprotect(model['api_key']), 'sk-test-123456')


class ChunkerTests(unittest.TestCase):
    def test_chunks_keep_message_ids_and_skip_empty(self):
        rows = messages(30)
        rows.append({'local_id': 99, 'create_time': rows[-1]['create_time'],
                     'sender': 'x', 'text': '   ', 'session': 'g1@chatroom'})
        chunks = builder.chunker(rows, size=10, chars=400)
        self.assertTrue(chunks)
        total = sum(len(chunk['msg_ids']) for chunk in chunks)
        self.assertEqual(total, 30)
        self.assertTrue(all(chunk['text'].strip() for chunk in chunks))


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.store = index.Store(Path(self.folder.name)/'kb.db')

    def tearDown(self):
        self.store.close()
        self.folder.cleanup()

    def add(self):
        chunks = builder.chunker(messages(24), size=6, chars=600)
        ids = self.store.add_chunks('g1@chatroom', '产品群', True, chunks)
        self.store.commit_progress('g1@chatroom', '产品群', True,
                                   (chunks[-1]['end_ts'], 24), 24, len(chunks))
        return ids

    def test_keyword_search_and_filters(self):
        self.add()
        result = self.store.keyword('发布会物料')
        self.assertGreater(result['total'], 0)
        self.assertEqual(result['mode'], 'fts')
        self.assertTrue(result['rows'][0]['msg_ids'])
        self.assertEqual(self.store.keyword('发布会物料', sessions=['other'])['total'], 0)

    def test_short_query_falls_back_to_like(self):
        self.add()
        self.assertEqual(self.store.keyword('产品')['mode'], 'like')
    def test_short_query_still_returns_matches(self):
        """Two-character Chinese words cannot use trigram FTS, only LIKE."""
        self.add()
        result = self.store.keyword('产品')
        self.assertEqual(result['mode'], 'like')
        self.assertTrue(result['rows'], 'short query must still find chunks')
        self.assertGreaterEqual(result['total'], len(result['rows']))

    def test_short_query_has_sort_index_for_large_stores(self):
        """LIKE '%词%' scans in end_ts order; without the index that full scan
        took 3.4 s on a 633 MB store and made search feel broken."""
        names = {row[0] for row in self.store.reader().execute(
            "SELECT name FROM sqlite_master WHERE type='index'")}
        self.assertIn('chunks_end', names)
        plan = [row[-1] for row in self.store.reader().execute(
            "EXPLAIN QUERY PLAN SELECT id FROM chunks WHERE text LIKE '%产品%' "
            "ORDER BY end_ts DESC LIMIT 8")]
        self.assertTrue(any('chunks_end' in str(step) for step in plan), plan)

    def test_truncated_count_never_undercounts_the_page(self):
        self.add()
        result = self.store.keyword('产品', limit=3)
        self.assertGreaterEqual(result['total'], len(result['rows']))
        self.assertIn('total_partial', result)

    def test_watermark_resume_skips_indexed_messages(self):
        self.add()
        watermark = self.store.watermark('g1@chatroom')
        self.assertEqual(watermark[0], messages(24)[-1]['create_time'])
        fresh = list(Source(messages(30)).index_stream('g1@chatroom', *watermark))
        self.assertEqual(len(fresh), 6)

    def test_rebuild_clears_previous_rows(self):
        self.add()
        self.store.clear()
        self.assertEqual(self.store.stats()['chunks'], 0)
        self.assertEqual(self.store.stats()['sessions'], 0)

    def test_prune_removes_unlisted_sessions(self):
        self.add()
        self.assertEqual(self.store.prune_sessions({'other'}), 1)
        self.assertEqual(self.store.stats()['chunks'], 0)


class TimeframeTests(unittest.TestCase):
    """Time is the one thing that silently breaks every AI answer if wrong."""

    def test_beijing_boundaries_are_not_utc(self):
        # 2026-11-18 00:30 Beijing == 2026-11-17 16:30 UTC.
        value = timeframe.parse_bound('2026-11-18T00:30')
        self.assertEqual(timeframe.fmt_time(value), '2026-11-18 00:30')
        self.assertEqual(timeframe.day_start(value), timeframe.parse_bound('2026-11-18'))

    def test_missing_range_means_all_time(self):
        self.assertEqual(timeframe.resolve(None, None), (0, 0))
        self.assertEqual(analysis.range_for(None, None, None), (0, 0))
        self.assertEqual(analysis.range_for('custom', None, None), (0, 0))

    def test_bare_date_expands_to_a_whole_beijing_day(self):
        start = timeframe.parse_bound('2026-11-18', edge='start')
        end = timeframe.parse_bound('2026-11-18', edge='end')
        self.assertEqual(timeframe.fmt_time(start), '2026-11-18 00:00')
        self.assertEqual(end - start, timeframe.DAY - 1)

    def test_reversed_range_is_rejected_when_parsed(self):
        with self.assertRaises(ValueError):
            timeframe.resolve('2026-11-19', '2026-11-18')

    def test_prompt_context_names_current_time_and_range(self):
        text = timeframe.context(0, 0, now=timeframe.parse_bound('2026-11-18T09:00'))
        self.assertIn('2026-11-18 09:00', text)
        self.assertIn('全部时间', text)
        text = timeframe.context(timeframe.parse_bound('2026-11-01'),
                                 timeframe.parse_bound('2026-11-18'), now=timeframe.parse_bound('2026-11-18T09:00'))
        self.assertIn('2026-11-01 00:00 至 2026-11-18 00:00', text)
        self.assertIn('UTC+8', text)


class AnalysisTests(unittest.TestCase):
    def test_statistics_and_participants(self):
        rows = messages(30)
        stats = analysis.statistics(rows)
        self.assertEqual(stats['messages'], 30)
        self.assertEqual(len(stats['by_hour']), 24)
        participants = analysis.participant_dynamics(rows)
        self.assertEqual({row['name'] for row in participants}, {'张三', '李四'})
        self.assertAlmostEqual(sum(row['share'] for row in participants), 1.0, places=3)

    def test_action_items_only_from_real_messages(self):
        todos = analysis.extract_action_items(messages(30))
        self.assertTrue(todos)
        self.assertTrue(all(item['local_id'] for item in todos))
        self.assertTrue(all('发布会物料' in item['text'] for item in todos))

    def test_topics_ignore_single_occurrence(self):
        topics = analysis.keyword_topics(['预算很紧张', '预算需要确认', '预算再核对'])
        self.assertEqual(topics[0]['term'], '预算')

    def test_topics_drop_function_chars_and_seams(self):
        texts = ['这周的预算需要重新核对', '预算压缩会影响发布会物料',
                 '发布会物料我周三给最终稿', '尺寸改动不大，今天能出图',
                 '尺寸和物料都要再确认']
        terms = {row['term'] for row in analysis.keyword_topics(texts, 20)}
        self.assertIn('物料', terms)
        self.assertIn('预算', terms)
        self.assertNotIn('布会物', terms)
        self.assertFalse([term for term in terms if '的' in term or '了' in term])

    def test_topic_shift_compares_real_periods(self):
        rows = messages(20)
        base = rows[-1]['create_time']
        for index in range(10):
            rows.append({'local_id': 500 + index, 'create_time': base + 86400 * 7 + index * 60,
                         'sender': '张三', 'text': '签约合同需要今天处理，签约后付款',
                         'kind': 'text', 'session': 'g1@chatroom'})
        shifts = analysis.topic_shift(rows)
        self.assertTrue(shifts)
        self.assertTrue(all('periods' in row for row in shifts))
        self.assertIn('签约', {row['term'] for row in shifts})

    def test_important_events_have_message_ids(self):
        events = analysis.important_events(messages(30))
        self.assertTrue(events)
        self.assertTrue(all(item['local_id'] for item in events))
        self.assertTrue(all(item['session'] == 'g1@chatroom' for item in events))


class ReportTests(unittest.TestCase):
    def test_markdown_template_carries_citations(self):
        rows = messages(20)
        stats = analysis.statistics(rows)
        participants = analysis.participant_dynamics(rows)
        context, citations = retrieval.build_context([
            {'session': 'g1@chatroom', 'display': '产品群', 'is_group': True,
             'start_ts': rows[0]['create_time'], 'end_ts': rows[-1]['create_time'],
             'senders': '张三', 'text': '周三前确认物料',
             'msg_ids': [{'local_id': 1}], 'msg_count': 1}])
        result = reports.generate(None, {'kind': '聊天周报', 'title': '测试周报',
                                         'scope_label': '产品群', 'period_label': '本周'},
                                  context=context, stats=stats, participants=participants,
                                  topics=[{'term': '预算', 'count': 3}],
                                  todos=analysis.extract_action_items(rows),
                                  citations=citations)
        self.assertIn('原始消息依据', result['markdown'])
        self.assertIn('本地统计', result['note'])
        html = reports.to_html(result['markdown'], '测试')
        self.assertIn('<table>', html)


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.service = AiService(Path(self.folder.name))
        self.rows = messages(30)
        self.source = Source(self.rows)

    def tearDown(self):
        self.service.close()
        self.folder.cleanup()

    def wait(self):
        for _ in range(200):
            if not self.service.job_meta.get('running'):
                return
            time.sleep(0.02)
        self.fail('index job did not finish')

    def test_index_search_and_resume(self):
        self.service.start_index(self.source, self.source.catalog(), rebuild=True)
        self.wait()
        self.assertEqual(self.service.job_meta['phase'], 'completed')
        found = self.service.search({'query': '发布会物料', 'mode': 'keyword'})
        self.assertGreater(found['total'], 0)
        self.assertIn('excerpt', found['rows'][0])
        status = self.service.index_status()
        self.assertEqual(status['index']['messages'], 30)

    def test_analysis_and_report_without_model(self):
        self.service.start_index(self.source, self.source.catalog(), rebuild=True)
        self.wait()
        now = int(time.time())
        result = self.service.analyze({'scope': {'sessions': ['g1@chatroom']}, 'period': 'custom',
                                       'start': now - 86400 * 30, 'end': now}, self.source)
        self.assertEqual(result['stats']['messages'], 30)
        self.assertTrue(result['citations'])
        report = self.service.generate_report({'kind': 'week',
                                               'scope': {'sessions': ['g1@chatroom'],
                                                         'start': now - 86400 * 30, 'end': now}},
                                              self.source)
        self.assertIn('# 聊天周报', report['markdown'])

    def test_empty_sessions_means_all_chats(self):
        rows, catalog = two_sessions(30)
        source = Source(rows, catalog)
        now = int(time.time())
        result = self.service.analyze({'scope': {'sessions': []}, 'period': 'custom',
                                       'start': now - 86400 * 30, 'end': now}, source)
        self.assertEqual(result['coverage']['requested'], 2)
        self.assertEqual(set(result['coverage']['names']), {'产品群', '王小明'})
        self.assertEqual(result['stats']['messages'], 60)
        names = {row['name'] for row in result['citations']}
        self.assertIn('产品群', names)
        self.assertIn('王小明', names)
        self.assertNotIn('wxid_friend', names)
        # All-chat analysis must open the archive once, not once per session.
        self.assertEqual(source.batch_opens, 1)

    def test_time_range_filters_every_session(self):
        rows, catalog = two_sessions(20)
        source = Source(rows, catalog)
        middle = rows[len(rows) // 2]['create_time']
        result = self.service.analyze({'scope': {'sessions': [], 'start': middle,
                                                 'end': middle + 3600},
                                       'period': 'custom'}, source)
        self.assertTrue(result['stats']['messages'] > 0)
        expected = sum(1 for row in rows if middle <= row['create_time'] <= middle + 3600)
        self.assertEqual(result['stats']['messages'], expected)
        self.assertGreaterEqual(result['stats']['first_ts'], middle)
        self.assertLessEqual(result['stats']['last_ts'], middle + 3600)

    def test_no_range_analyses_everything_not_a_default_week(self):
        """Old rows must not disappear just because no range was picked."""
        old = int(time.time()) - 86400 * 400
        rows = messages(20, base=old)
        source = Source(rows)
        result = self.service.analyze({'scope': {'sessions': ['g1@chatroom']}}, source)
        self.assertEqual(result['stats']['messages'], 20)
        self.assertEqual(result['period']['label'], '全部时间')
        self.assertEqual(result['period']['start'], 0)
        self.assertEqual(result['coverage']['window']['label'], '全部时间')

    def test_all_time_spans_years_instead_of_only_the_oldest_scan(self):
        """A decade-long archive must not be summarised from its first year.

        Before, one chronological scan hit the cap early; all-time analysis now
        samples every slice of the real span.
        """
        base = int(time.time()) - 86400 * 900
        rows = messages(240, base=base)
        for index, row in enumerate(rows):
            row['create_time'] = base + index * 86400 * 3
            row['time_str'] = time.strftime('%Y-%m-%d %H:%M:%S',
                                            time.localtime(row['create_time']))

        class Spanning(Source):
            def spans(self, sessions):
                return {'g1@chatroom': (rows[0]['create_time'], rows[-1]['create_time'])}

        result = self.service.analyze({'scope': {'sessions': ['g1@chatroom']}},
                                       Spanning(rows))
        self.assertEqual(result['stats']['messages'], 240)
        self.assertGreater(result['coverage']['windows'], 1)
        self.assertEqual(result['coverage']['start'], rows[0]['create_time'])
        self.assertEqual(result['coverage']['end'], rows[-1]['create_time'])

    def test_every_quoted_row_carries_a_locatable_message(self):
        rows = [row for row in self.rows if row['create_time']]
        rows[0]['text'] = '周三之前需要确认发布会物料，麻烦发我最终稿'
        source = Source(rows)
        result = self.service.analyze({'scope': {'sessions': ['g1@chatroom']}}, source)
        self.assertTrue(result['citations'])
        for citation in result['citations']:
            self.assertTrue(citation['anchors'])
            anchor = citation['anchor']
            self.assertEqual(anchor['session'], 'g1@chatroom')
            self.assertTrue(anchor['local_id'])
            self.assertEqual(anchor['display'], '产品群')
        todo = next(item for item in result['todos'] if item['local_id'] == rows[0]['local_id'])
        self.assertEqual(todo['anchor']['local_id'], rows[0]['local_id'])
        self.assertEqual(todo['anchor']['session'], 'g1@chatroom')
        # Human labels are Beijing time and never "unknown" for real messages.
        self.assertRegex(todo['time_str'], r'^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$')

    def test_reversed_range_is_rejected(self):
        now = int(time.time())
        with self.assertRaises(ValueError):
            self.service.analyze({'scope': {'sessions': [], 'start': now, 'end': now - 60},
                                  'period': 'custom'}, self.source)

    def test_selected_session_limits_citations_to_that_session(self):
        rows, catalog = two_sessions(20)
        source = Source(rows, catalog)
        now = int(time.time())
        result = self.service.analyze({'scope': {'sessions': ['wxid_friend']},
                                       'period': 'custom', 'start': now - 86400 * 30,
                                       'end': now}, source)
        self.assertEqual(result['coverage']['sessions'], ['wxid_friend'])
        sessions = {row['session'] for row in result['citations']}
        self.assertEqual(sessions, {'wxid_friend'})

    def test_empty_conversation_can_be_opened_and_keeps_its_scope(self):
        created = self.service.new_conversation(
            {'title': '空对话', 'scope': {'sessions': ['g1@chatroom'], 'names': ['产品群']}})
        opened = self.service.conversation({'id': created['id']})
        self.assertEqual(opened['turns'], [])
        self.assertEqual(opened['scope']['sessions'], ['g1@chatroom'])

    def test_missing_conversation_still_reports_clearly(self):
        with self.assertRaises(ValueError):
            self.service.conversation({'id': 'does-not-exist'})

    def test_failed_answer_leaves_no_phantom_conversation(self):
        from ai import llm as llm_module
        self.service.start_index(self.source, self.source.catalog(), rebuild=True)
        self.wait()
        self.service.config.data['models'] = [{
            'id': 'stub', 'name': '本地桩', 'kind': 'ollama',
            'base_url': 'http://127.0.0.1:9', 'model': 'qwen2.5:7b',
            'local': True, 'api_key': ''}]
        self.service.config.data['active_model'] = 'stub'
        original = llm_module.chat
        llm_module.chat = lambda *a, **k: (_ for _ in ()).throw(
            llm_module.ModelError('synthetic failure'))
        try:
            with self.assertRaises(llm_module.ModelError):
                self.service.ask({'question': '今日消息总结', 'scope': {'sessions': []}})
        finally:
            llm_module.chat = original
        self.assertEqual(self.service.history.conversations(), [])

    def test_natural_language_question_falls_back_to_recent_messages(self):
        """An indexed library must answer even without a literal keyword match."""
        self.service.start_index(self.source, self.source.catalog(), rebuild=True)
        self.wait()
        context, citations, notice = self.service.context_for('今日消息总结', {})
        self.assertTrue(context.strip())
        self.assertTrue(citations)
        self.assertIn('最新聊天记录', notice)

    def test_scope_with_no_messages_explains_the_range_not_the_index(self):
        self.service.start_index(self.source, self.source.catalog(), rebuild=True)
        self.wait()
        context, citations, notice = self.service.context_for(
            '今日消息总结', {'start': 1, 'end': 2})
        self.assertEqual(context, '')
        self.assertEqual(citations, [])

    def test_analysis_is_saved_and_listed_without_payload(self):
        result = self.service.analyze({'scope': {'sessions': ['g1@chatroom']},
                                       'focus': '风险与分歧'}, self.source)
        self.assertTrue(result['history_saved'])
        rows = self.service.analysis_history()['analyses']
        self.assertEqual(len(rows), 1)
        self.assertIn('风险与分歧', rows[0]['title'])
        # The list must stay light: the heavy result only loads on demand.
        self.assertNotIn('payload', rows[0])
        self.assertIn('条消息', rows[0]['summary'])
        detail = self.service.analysis_detail({'id': rows[0]['id']})
        self.assertEqual(detail['payload']['stats']['messages'],
                         result['stats']['messages'])
        self.assertTrue(detail['payload']['citations'])

    def test_rerun_replaces_the_same_history_entry(self):
        first = self.service.analyze({'scope': {'sessions': ['g1@chatroom']}},
                                     self.source)
        second = self.service.analyze({'scope': {'sessions': ['g1@chatroom']},
                                       'analysis_id': first['analysis_id']},
                                      self.source)
        self.assertEqual(second['analysis_id'], first['analysis_id'])
        self.assertEqual(len(self.service.analysis_history()['analyses']), 1)

    def test_analysis_history_delete_and_missing_detail(self):
        result = self.service.analyze({'scope': {'sessions': ['g1@chatroom']}},
                                      self.source)
        with self.assertRaises(ValueError):
            self.service.analysis_detail({'id': 'nope'})
        self.service.delete_analysis({'id': result['analysis_id']})
        self.assertEqual(self.service.analysis_history()['analyses'], [])
        with self.assertRaises(ValueError):
            self.service.analysis_detail({'id': result['analysis_id']})

    def test_history_save_failure_does_not_break_analysis(self):
        with patch.object(self.service.history, 'save_analysis',
                          side_effect=OSError('synthetic disk failure')):
            result = self.service.analyze({'scope': {'sessions': ['g1@chatroom']}},
                                          self.source)
        self.assertFalse(result['history_saved'])
        self.assertEqual(result['stats']['messages'], 30)

    def test_ask_without_model_reports_retrieval_first(self):
        self.service.start_index(self.source, self.source.catalog(), rebuild=True)
        self.wait()
        self.service.config.data['models'] = [{
            'id': 'stub', 'name': '本地桩', 'vendor': 'ollama', 'kind': 'ollama',
            'base_url': 'http://127.0.0.1:9', 'model': 'qwen2.5:7b',
            'local': True, 'api_key': ''}]
        self.service.config.data['active_model'] = 'stub'
        from ai import llm
        with self.assertRaises(llm.ModelError):
            self.service.ask({'question': '发布会物料确认了吗',
                              'scope': {'sessions': ['g1@chatroom']}})

    def test_save_report_blocks_path_traversal(self):
        saved = self.service.save_report({'markdown': '# 标题', 'name': '../../evil',
                                          'format': 'html'})
        for path in saved['files']:
            self.assertTrue(Path(path).resolve().is_relative_to(self.service.report_dir.resolve()))


    def test_locate_returns_the_page_of_the_cited_message(self):
        captured = {}

        class Locating(Source):
            def locate(self, session, key):
                captured['key'] = key
                return {'page': 3, 'offset': 7, 'found': True, 'total': 130, 'exact': True}

        result = self.service.locate({'session': 'g1@chatroom', 'local_id': 5,
                                      'shard': 0, 'time': self.rows[4]['create_time']},
                                     Locating(self.rows))
        self.assertEqual(result['page'], 3)
        self.assertEqual(result['offset'], 7)
        self.assertEqual(result['display'], '产品群')
        self.assertEqual(captured['key'], (self.rows[4]['create_time'], 0, 5))
        self.assertTrue(result['time_label'])

    def test_locate_rejects_missing_anchor_with_a_readable_error(self):
        with self.assertRaises(ValueError):
            self.service.locate({'session': 'g1@chatroom'}, self.source)

    def test_prompt_receives_real_message_time_and_current_time(self):
        from ai import llm as llm_module
        seen = {}

        def fake_chat(model, messages, **kwargs):
            seen['prompt'] = messages[-1]['content']
            return '## 概览\n依据：片段 1'

        original = llm_module.chat
        llm_module.chat = fake_chat
        try:
            self.service.config.data['models'] = [{
                'id': 'stub', 'name': '本地桩', 'vendor': 'ollama', 'kind': 'ollama',
                'base_url': 'http://127.0.0.1:9', 'model': 'qwen2.5:7b',
                'local': True, 'api_key': ''}]
            self.service.config.data['active_model'] = 'stub'
            self.service.analyze({'scope': {'sessions': ['g1@chatroom']}}, self.source)
        finally:
            llm_module.chat = original
        prompt = seen['prompt']
        self.assertIn('当前北京时间', prompt)
        self.assertIn('全部时间', prompt)
        self.assertIn('UTC+8', prompt)
        self.assertIn(timeframe.fmt_time(self.rows[0]['create_time'], seconds=True), prompt)


class HistoryTests(unittest.TestCase):
    def test_conversation_roundtrip(self):
        with tempfile.TemporaryDirectory() as folder:
            history = History(Path(folder)/'h.db')
            created = history.create('测试', {'sessions': ['a']})
            history.append(created['id'], 'user', '问题')
            history.append(created['id'], 'assistant', '回答', [{'index': 1}], '本地')
            turns = history.turns(created['id'])
            self.assertEqual([turn['role'] for turn in turns], ['user', 'assistant'])
            self.assertEqual(turns[1]['citations'], [{'index': 1}])
            self.assertEqual(history.conversations()[0]['title'], '测试')
            history.delete(created['id'])
            self.assertEqual(history.turns(created['id']), [])
            history.close()


class IdentityTests(unittest.TestCase):
    """The knowledge base must survive reconnecting the same account.

    It used to be keyed on the snapshot path, which is recreated on every
    connect - so a 600 MB index looked wiped right after reconnecting.
    """

    def _bridge(self, folder, library, storage_root=None):
        from core.ai_bridge import AiBridge

        root_dir = Path(folder)
        storage_dir = Path(storage_root or folder)
        lib = dict(library)

        class FakeService:
            root = root_dir
            storage_root = storage_dir
            library = lib
            lock = __import__("threading").RLock()

        return AiBridge(FakeService())

    def test_identity_follows_account_not_snapshot(self):
        with tempfile.TemporaryDirectory() as folder:
            first = self._bridge(folder, {"root": str(Path(folder)/"snapshot_aaa"),
                                          "account_dir": r"D:\wx\acct",
                                          "wxid": "wxid_1"})
            second = self._bridge(folder, {"root": str(Path(folder)/"snapshot_bbb"),
                                           "account_dir": r"D:\wx\acct",
                                           "wxid": "wxid_1"})
            self.assertEqual(first._identity(), second._identity())

    def test_identity_survives_moving_the_account_directory(self):
        """Moving WeChat to another drive must not orphan the index."""
        with tempfile.TemporaryDirectory() as folder:
            before = self._bridge(folder, {"root": str(Path(folder)/"s1"),
                                           "account_dir": r"D:\wx\acct",
                                           "wxid": "wxid_1"})
            after = self._bridge(folder, {"root": str(Path(folder)/"s2"),
                                          "account_dir": r"E:\other\renamed",
                                          "wxid": "wxid_1"})
            self.assertEqual(before._identity(), after._identity())

    def test_identity_falls_back_to_account_without_wxid(self):
        import hashlib
        with tempfile.TemporaryDirectory() as folder:
            bridge = self._bridge(folder, {"root": str(Path(folder)/"s1"),
                                           "account_dir": r"D:\wx\acct",
                                           "wxid": ""})
            self.assertEqual(bridge._identity(),
                             hashlib.sha256(b"account|d:\\wx\\acct").hexdigest()[:16])

    def test_snapshot_identity_is_never_used_when_wxid_exists(self):
        import hashlib
        with tempfile.TemporaryDirectory() as folder:
            bridge = self._bridge(folder, {"root": str(Path(folder)/"snapshot_aaa"),
                                           "account_dir": r"D:\wx\acct",
                                           "wxid": "wxid_1"})
            self.assertNotEqual(
                bridge._identity(),
                hashlib.sha256(str(Path(folder)/"snapshot_aaa").encode()).hexdigest()[:16])

    def test_different_accounts_get_different_libraries(self):
        with tempfile.TemporaryDirectory() as folder:
            one = self._bridge(folder, {"root": str(Path(folder)/"s1"),
                                        "account_dir": r"D:\wx\a", "wxid": "w1"})
            two = self._bridge(folder, {"root": str(Path(folder)/"s2"),
                                        "account_dir": r"D:\wx\b", "wxid": "w2"})
            self.assertNotEqual(one._identity(), two._identity())

    def test_legacy_index_is_adopted_after_reconnect(self):
        import hashlib
        with tempfile.TemporaryDirectory() as folder:
            storage = Path(folder)/"data"
            account = r"D:\wx\acct"
            token = hashlib.sha256((account + os.sep + "db_storage").encode()).hexdigest()[:16]
            snapshot = storage/"archives"/token/"snapshot_old"
            snapshot.mkdir(parents=True)
            legacy_id = hashlib.sha256(str(snapshot).encode()).hexdigest()[:16]
            legacy = Path(folder)/"ai"/legacy_id
            legacy.mkdir(parents=True)
            (legacy/"knowledge.db").write_bytes(b"x" * (128 * 1024))

            bridge = self._bridge(folder, {"root": str(snapshot), "account_dir": account,
                                           "wxid": "w1"}, storage)
            adopted = bridge.root
            self.assertTrue((adopted/"knowledge.db").is_file())
            self.assertFalse(legacy.exists(), "legacy folder should be moved, not copied")

    def test_ai_folder_follows_cache_disk(self):
        """A cache moved to another drive must take the index with it.

        The index is the largest thing this program writes (~840 MB here) and
        it used to stay on C: no matter where 存储管理 moved the cache.
        """
        with tempfile.TemporaryDirectory() as folder:
            storage = Path(folder)/"cache"
            storage.mkdir(parents=True)
            legacy = Path(folder)/"ai"
            (legacy/"abc123").mkdir(parents=True)
            (legacy/"abc123"/"knowledge.db").write_bytes(b"x" * (128 * 1024))
            (legacy/"config-note.txt").write_text("settings", encoding="utf-8")

            bridge = self._bridge(folder, {}, storage)
            with bridge.lock:
                bridge._migrate_ai()

            moved = storage/"ai"/"abc123"/"knowledge.db"
            self.assertTrue(moved.is_file(), "index should live on the cache disk")
            self.assertEqual(moved.stat().st_size, 128 * 1024)
            self.assertTrue((storage/"ai"/"config-note.txt").is_file())
            self.assertFalse(legacy.exists(), "the old copy must not linger on C:")

    def test_failed_relocation_keeps_the_old_index_readable(self):
        """A move onto a full/unwritable disk must not look like a wipe."""
        with tempfile.TemporaryDirectory() as folder:
            legacy = Path(folder)/"ai"/"abc123"
            legacy.mkdir(parents=True)
            (legacy/"knowledge.db").write_bytes(b"x" * (128 * 1024))

            missing = Path(folder)/"no-such-disk"
            bridge = self._bridge(folder, {}, missing)
            self.assertEqual(bridge.base_root(), Path(folder), "must keep reading C:")
            with bridge.lock:
                bridge._migrate_ai()
            self.assertTrue((legacy/"knowledge.db").is_file())

    def test_ai_path_is_stable_without_a_moved_cache(self):
        with tempfile.TemporaryDirectory() as folder:
            bridge = self._bridge(folder, {})
            self.assertEqual(bridge.base_root(), Path(folder))

    def test_other_accounts_index_is_never_adopted(self):
        import hashlib
        with tempfile.TemporaryDirectory() as folder:
            storage = Path(folder)/"data"
            other = storage/"archives"/"deadbeef"/"snapshot_x"
            other.mkdir(parents=True)
            legacy_id = hashlib.sha256(str(other).encode()).hexdigest()[:16]
            legacy = Path(folder)/"ai"/legacy_id
            legacy.mkdir(parents=True)
            (legacy/"knowledge.db").write_bytes(b"x" * (128 * 1024))

            bridge = self._bridge(folder, {"root": str(other), "account_dir": r"D:\wx\mine",
                                           "wxid": "w1"}, storage)
            adopted = bridge.root
            self.assertFalse((adopted/"knowledge.db").exists())
            self.assertTrue(legacy.exists())


class ConcurrencyTests(unittest.TestCase):
    """The UI polls ``state`` while AI work runs; the two must not deadlock."""

    def test_state_polling_does_not_block_ai_work(self):
        import threading
        with tempfile.TemporaryDirectory() as folder:
            service = AiService(Path(folder))
            errors, stop = [], threading.Event()

            def poll():
                try:
                    while not stop.is_set():
                        service.state()
                except Exception as error:  # pragma: no cover - regression guard
                    errors.append(error)

            def work():
                try:
                    for _ in range(30):
                        service.store.stats()
                        service.list_reports()
                except Exception as error:  # pragma: no cover
                    errors.append(error)

            threads = [threading.Thread(target=poll, daemon=True),
                       threading.Thread(target=work, daemon=True)]
            for thread in threads:
                thread.start()
            threads[1].join(timeout=30)
            stop.set()
            threads[0].join(timeout=10)
            self.assertFalse(threads[0].is_alive(), 'state polling did not stop')
            self.assertFalse(threads[1].is_alive(), 'ai work did not finish')
            self.assertEqual(errors, [])
            service.close()

    def test_counters_stay_exact_after_rewrites(self):
        with tempfile.TemporaryDirectory() as folder:
            store = index.Store(Path(folder)/'kb.db')
            chunks = builder.chunker(messages(24), size=6, chars=600)
            store.add_chunks('g1@chatroom', '产品群', True, chunks)
            first = store.stats()
            self.assertEqual(first['chunks'], len(chunks))
            self.assertEqual(first['messages'], 24)
            store.delete_session('g1@chatroom')
            cleared = store.stats()
            self.assertEqual((cleared['chunks'], cleared['messages']), (0, 0))
            store.add_chunks('g1@chatroom', '产品群', True, chunks)
            self.assertEqual(store.stats()['chunks'], len(chunks))
            span = store.stats(full=True)
            self.assertEqual(span['start_ts'], min(row['start_ts'] for row in chunks))
            self.assertEqual(span['end_ts'], max(row['end_ts'] for row in chunks))
            store.clear()
            empty = store.stats()
            self.assertEqual((empty['chunks'], empty['messages'], empty['vectors']), (0, 0, 0))
            store.close()


class LlmProtocolTests(unittest.TestCase):
    """Exercise both wire protocols against a local stub server."""

    budgets = []
    bodies = []

    @classmethod
    def setUpClass(cls):
        import http.server
        import threading

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _send(self, payload, code=200):
                body = json.dumps(payload).encode('utf-8')
                self.send_response(code)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if self.path == '/api/tags':
                    return self._send({'models': [{'name': 'qwen2.5:7b'},
                                                  {'name': 'llama3:8b'}]})
                if self.path == '/v1/models':
                    return self._send({'data': [{'id': 'gpt-4o-mini'}]})
                if self.path == '/mimo/models':
                    return self._send({'data': [{'id': 'mimo-v2-flash'}]})
                if self.path == '/sn/models':
                    return self._send({'data': [{'id': 'sensenova-6.8-flash-lite'}]})
                self._send({'error': 'not found'}, 404)

            def do_POST(self):
                length = int(self.headers.get('Content-Length') or 0)
                body = json.loads(self.rfile.read(length) or b'{}')
                if self.path == '/api/chat':
                    assert body['stream'] is False
                    return self._send({'message': {'role': 'assistant',
                                                   'content': '就绪（本地）'}})
                if self.path == '/api/embeddings':
                    return self._send({'embedding': [0.1, 0.2, 0.3]})
                if self.path == '/v1/chat/completions':
                    assert self.headers.get('Authorization') == 'Bearer sk-ok'
                    return self._send({'choices': [{'message': {'content': '就绪（云端）'}}]})
                if self.path == '/mimo/chat/completions':
                    assert self.headers.get('api-key') == 'sk-mimo'
                    assert 'Authorization' not in self.headers
                    # Vendor token parameter must be used; the probe budget is
                    # asserted separately by test_reasoning_model_check_succeeds.
                    assert body.get('max_completion_tokens', 0) >= 1
                    assert 'max_tokens' not in body
                    LlmProtocolTests.budgets.append(body.get('max_completion_tokens'))
                    LlmProtocolTests.bodies.append(dict(body))
                    return self._send({'choices': [{'message': {
                        'content': [{'type': 'text', 'text': '就绪（MiMo）'}]}}]})
                if self.path == '/reason/chat/completions':
                    # Reasoning model that spends the whole budget thinking.
                    budget = body.get('max_completion_tokens') or 0
                    if budget < 100:
                        return self._send({'choices': [{'message': {
                            'content': '', 'reasoning_content': '（思考中）' * 20},
                            'finish_reason': 'length'}]})
                    return self._send({'choices': [{'message': {
                        'content': '就绪（推理）', 'reasoning_content': '想了想'},
                        'finish_reason': 'stop'}]})
                if self.path == '/nothink/chat/completions':
                    # Thinking always eats everything; only a request that
                    # disables it can produce a visible answer.
                    thinking = body.get('thinking')
                    mode = thinking.get('type') if isinstance(thinking, dict) else None
                    LlmProtocolTests.budgets.append(mode)
                    if mode == 'disabled':
                        return self._send({'choices': [{'message': {
                            'content': '关闭思考后拿到了正文'}, 'finish_reason': 'stop'}]})
                    return self._send({'choices': [{'message': {
                        'content': '', 'reasoning_content': '（思考中）' * 60},
                        'finish_reason': 'length'}]})
                if self.path == '/escalate/chat/completions':
                    # Thinking swallows the whole budget until it is generous
                    # enough; this proves chat() retries instead of failing.
                    budget = body.get('max_completion_tokens') or 0
                    LlmProtocolTests.budgets.append(budget)
                    if budget < 400:
                        return self._send({'choices': [{'message': {
                            'content': '', 'reasoning_content': '（长篇思考）' * 40},
                            'finish_reason': 'length'}]})
                    return self._send({'choices': [{'message': {
                        'content': '重试后拿到了正文', 'reasoning_content': '想了想'},
                        'finish_reason': 'stop'}]})
                if self.path == '/sn/chat/completions':
                    assert self.headers.get('Authorization') == 'Bearer sn-key'
                    # SenseNova's open platform takes max_tokens, never
                    # max_completion_tokens; mixing them is a 400 in production.
                    assert 'max_tokens' in body and 'max_completion_tokens' not in body
                    LlmProtocolTests.bodies.append(dict(body))
                    return self._send({'choices': [{'message': {
                        'content': '就绪（商汤）', 'reasoning': '想了想'},
                        'finish_reason': 'stop'}]})
                if self.path == '/compat/chat/completions':
                    assert 'max_completion_tokens' in body and 'max_tokens' not in body
                    LlmProtocolTests.bodies.append(dict(body))
                    return self._send({'choices': [{'message': {
                        'content': '就绪（兼容模式）'}, 'finish_reason': 'stop'}]})
                if self.path == '/v1/embeddings':
                    return self._send({'data': [{'index': 0, 'embedding': [0.4, 0.5]},
                                                {'index': 1, 'embedding': [0.6, 0.7]}]})
                self._send({'error': 'not found'}, 404)

        cls.server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def test_ollama_chat_and_embeddings(self):
        from ai import llm
        model = {'kind': 'ollama', 'base_url': f'http://127.0.0.1:{self.port}',
                 'model': 'qwen2.5:7b', 'local': True}
        self.assertEqual(llm.chat(model, [{'role': 'user', 'content': 'hi'}]), '就绪（本地）')
        self.assertEqual(llm.embed(model, ['文本']), [[0.1, 0.2, 0.3]])
        self.assertIn('llama3:8b', llm.models(model))
        result = llm.check(model, timeout=10)
        self.assertTrue(result['ok'])
        self.assertTrue(result['model_present'])

    def test_openai_compatible_with_key(self):
        from ai import llm
        model = {'kind': 'openai', 'base_url': f'http://127.0.0.1:{self.port}/v1',
                 'model': 'gpt-4o-mini', 'local': False,
                 'api_key': protect('sk-ok')}
        self.assertEqual(llm.chat(model, [{'role': 'user', 'content': 'hi'}]), '就绪（云端）')
        vectors = llm.embed(model, ['a', 'b'])
        self.assertEqual(vectors, [[0.4, 0.5], [0.6, 0.7]])

    def test_mimo_uses_api_key_header_and_max_completion_tokens(self):
        from ai import llm
        model = {'kind': 'openai', 'vendor': 'mimo', 'auth': 'api-key',
                 'token_param': 'max_completion_tokens',
                 'base_url': f'http://127.0.0.1:{self.port}/mimo',
                 'model': 'mimo-v2-flash', 'local': False,
                 'api_key': protect('sk-mimo')}
        type(self).budgets.clear()
        self.assertEqual(llm.chat(model, [{'role': 'user', 'content': 'hi'}], max_tokens=16),
                         '就绪（MiMo）')
        result = llm.check(model, timeout=10)
        # The probe must give a reasoning model room to think AND answer:
        # 16 tokens were consumed entirely by reasoning on the real API.
        self.assertIn(256, type(self).budgets)
        self.assertTrue(result['ok'])
        self.assertTrue(result['model_present'])
        self.assertEqual(result['vendor'], 'mimo')
        self.assertIn('latency_ms', result)

    def test_sensenova_uses_bearer_and_max_tokens(self):
        """SenseNova open platform: Bearer auth, max_tokens, reasoning field."""
        from ai import llm
        model = {'kind': 'openai', 'vendor': 'sensenova', 'auth': 'bearer',
                 'base_url': f'http://127.0.0.1:{self.port}/sn',
                 'model': 'sensenova-6.8-flash-lite', 'local': False,
                 'api_key': protect('sn-key')}
        type(self).bodies.clear()
        piece = llm.complete(model, [{'role': 'user', 'content': 'hi'}], max_tokens=64)
        self.assertEqual(piece['text'], '就绪（商汤）')
        # message.reasoning is SenseNova's key, not reasoning_content.
        self.assertEqual(piece['reasoning'], '想了想')
        self.assertEqual(piece['token_param'], 'max_tokens')
        self.assertTrue(type(self).bodies)
        self.assertEqual(llm.chat(model, [{'role': 'user', 'content': 'hi'}]), '就绪（商汤）')
        # The connectivity probe disables thinking so the budget is not eaten.
        result = llm.check(model, timeout=10)
        self.assertTrue(result['ok'])
        self.assertTrue(any(body.get('thinking') == {'type': 'disabled'}
                            for body in type(self).bodies))

    def test_compat_endpoint_switches_to_max_completion_tokens(self):
        """The SenseCore compatible mode needs a different length field."""
        from ai import llm
        model = {'kind': 'openai', 'vendor': 'sensenova', 'auth': 'bearer',
                 'token_param': 'max_completion_tokens',
                 'base_url': f'http://127.0.0.1:{self.port}/compat',
                 'model': 'SenseChat-5', 'local': False,
                 'api_key': protect('sn-key')}
        self.assertEqual(llm.chat(model, [{'role': 'user', 'content': 'hi'}],
                                  max_tokens=64), '就绪（兼容模式）')
        self.assertEqual(llm._token_param(model), 'max_completion_tokens')

    def test_mimo_thinking_mode_omits_sampling_parameters(self):
        """MiMo forces temperature to 1.0 while thinking, so we omit it."""
        from ai import llm
        model = {'kind': 'openai', 'vendor': 'mimo', 'auth': 'api-key',
                 'token_param': 'max_completion_tokens',
                 'base_url': f'http://127.0.0.1:{self.port}/mimo',
                 'model': 'mimo-v2.6-pro', 'local': False,
                 'api_key': protect('sk-mimo')}
        type(self).bodies.clear()
        llm.chat(model, [{'role': 'user', 'content': 'hi'}],
                 temperature=0.2, max_tokens=64, thinking=True)
        body = type(self).bodies[-1]
        self.assertNotIn('temperature', body)
        self.assertEqual(body['thinking'], {'type': 'enabled'})
        # With thinking off the temperature is honoured again.
        llm.chat(model, [{'role': 'user', 'content': 'hi'}],
                 temperature=0.2, max_tokens=64, thinking=False)
        body = type(self).bodies[-1]
        self.assertEqual(body['temperature'], 0.2)
        self.assertEqual(body['thinking'], {'type': 'disabled'})

    def test_key_family_mismatch_is_explained_before_request(self):
        """A tp- key on the pay-as-you-go host would only be a bare 401."""
        from ai import llm
        model = {'kind': 'openai', 'vendor': 'mimo', 'auth': 'api-key',
                 'base_url': 'https://api.xiaomimimo.com/v1',
                 'model': 'mimo-v2.6-pro', 'local': False,
                 'api_key': protect('tp-token-plan-key')}
        with self.assertRaises(llm.ModelError) as caught:
            llm.check(model, timeout=5)
        message = str(caught.exception)
        self.assertIn('token-plan', message)
        self.assertIn('不匹配', message)
        # The matching pair passes validation and reaches the network layer.
        fixed = dict(model, api_key=protect('sk-payg'),
                     base_url='https://api.xiaomimimo.com/v1')
        llm.validate(fixed)

    def test_non_chat_model_is_rejected_with_reason(self):
        from ai import llm
        model = {'kind': 'openai', 'vendor': 'mimo', 'auth': 'api-key',
                 'base_url': 'https://api.xiaomimimo.com/v1',
                 'model': 'mimo-v2.5-asr', 'local': False,
                 'api_key': protect('sk-payg')}
        with self.assertRaises(llm.ModelError) as caught:
            llm.validate(model)
        self.assertIn('不是对话模型', str(caught.exception))

    def test_local_gateway_keeps_its_own_key_format(self):
        """Self-hosted endpoints are not held to vendor key prefixes."""
        from ai import llm
        llm.validate({'kind': 'openai', 'vendor': 'openai',
                      'base_url': 'http://127.0.0.1:8080/v1',
                      'model': 'internal-model', 'local': True,
                      'api_key': protect('whatever-the-gateway-wants')})

    def test_missing_cloud_key_is_reported_clearly(self):
        from ai import llm
        model = {'kind': 'openai', 'vendor': 'deepseek', 'auth': 'bearer',
                 'base_url': f'http://127.0.0.1:{self.port}/v1',
                 'model': 'deepseek-chat', 'local': False, 'api_key': ''}
        with self.assertRaises(llm.ModelError) as caught:
            llm.check(model, timeout=5)
        self.assertIn('密钥', str(caught.exception))

    def test_reasoning_model_with_starved_budget_reports_clearly(self):
        """A thinking-only reply is a budget problem, not a wrong model name."""
        from ai import llm
        model = {'kind': 'openai', 'vendor': 'mimo', 'auth': 'api-key',
                 'token_param': 'max_completion_tokens',
                 'base_url': f'http://127.0.0.1:{self.port}/reason',
                 'model': 'mimo-v2.6-pro', 'local': False,
                 'api_key': protect('sk-mimo')}
        with self.assertRaises(llm.ModelError) as caught:
            llm.chat(model, [{'role': 'user', 'content': 'hi'}], max_tokens=16)
        message = str(caught.exception)
        self.assertIn('推理', message)
        # 16 asked -> 32 with thinking headroom -> 64 on the single retry,
        # which is still under this stub's threshold, so it must report that.
        self.assertIn('64', message)
        self.assertIn('AI 设置', message)
        # A normal budget must succeed and ignore the thinking block.
        self.assertEqual(llm.chat(model, [{'role': 'user', 'content': 'hi'}],
                                  max_tokens=256), '就绪（推理）')

    def test_output_budget_setting_is_clamped(self):
        with tempfile.TemporaryDirectory() as folder:
            config = Config(folder)
            self.assertEqual(config.data['chat']['max_output_tokens'], 4000)
            config.update({'chat': {'max_output_tokens': 999999}})
            self.assertEqual(config.data['chat']['max_output_tokens'], 131072)
            config.update({'chat': {'max_output_tokens': 1}})
            self.assertEqual(config.data['chat']['max_output_tokens'], 256)

    def test_reasoning_budget_is_raised_and_retried_once(self):
        """Thinking should not starve the answer on every single request."""
        from ai import llm
        model = {'kind': 'openai', 'vendor': 'mimo', 'auth': 'api-key',
                 'token_param': 'max_completion_tokens',
                 'base_url': f'http://127.0.0.1:{self.port}/escalate',
                 'model': 'mimo-v2.6-pro', 'local': False,
                 'api_key': protect('sk-mimo')}
        LlmProtocolTests.budgets.clear()
        answer = llm.chat(model, [{'role': 'user', 'content': '总结一下'}], max_tokens=100)
        self.assertEqual(answer, '重试后拿到了正文')
        budgets = list(LlmProtocolTests.budgets)
        # 100 asked, doubled for thinking, then doubled again on retry.
        self.assertEqual(budgets, [200, 400])

    def test_reasoning_falls_back_to_disabled_thinking(self):
        """When growth cannot win, turning the thinking block off is reliable."""
        from ai import llm
        model = {'kind': 'openai', 'vendor': 'mimo', 'auth': 'api-key',
                 'token_param': 'max_completion_tokens',
                 'base_url': f'http://127.0.0.1:{self.port}/nothink',
                 'model': 'mimo-v2.6-pro', 'local': False,
                 'api_key': protect('sk-mimo')}
        LlmProtocolTests.budgets.clear()
        answer = llm.chat(model, [{'role': 'user', 'content': '总结一下'}], max_tokens=64)
        self.assertEqual(answer, '关闭思考后拿到了正文')
        self.assertEqual(LlmProtocolTests.budgets[-1], 'disabled')

    def test_plain_model_budget_is_not_inflated(self):
        from ai import llm
        plain = {'kind': 'openai', 'vendor': 'deepseek', 'model': 'deepseek-chat'}
        reasoning = {'kind': 'openai', 'vendor': 'mimo', 'model': 'mimo-v2.6-pro'}
        self.assertEqual(llm._reasoning_budget(plain, 1000), 1000)
        self.assertEqual(llm._reasoning_budget(reasoning, 1000), 2000)

    def test_reasoning_model_check_succeeds(self):
        from ai import llm
        model = {'kind': 'openai', 'vendor': 'mimo', 'auth': 'api-key',
                 'token_param': 'max_completion_tokens',
                 'base_url': f'http://127.0.0.1:{self.port}/reason',
                 'model': 'mimo-v2.6-pro', 'local': False,
                 'api_key': protect('sk-mimo')}
        result = llm.check(model, timeout=10)
        self.assertTrue(result['ok'])
        self.assertFalse(result['reasoning_only'])

    def test_http_error_is_reported_without_payload(self):
        from ai import llm
        model = {'kind': 'openai', 'base_url': f'http://127.0.0.1:{self.port}/v1/none',
                 'model': 'x', 'local': False}
        with self.assertRaises(llm.ModelError) as caught:
            llm.chat(model, [{'role': 'user', 'content': 'secret chat'}])
        self.assertIn('404', str(caught.exception))
        self.assertNotIn('secret chat', str(caught.exception))

    def test_unreachable_endpoint_raises_model_error(self):
        from ai import llm
        model = {'kind': 'ollama', 'base_url': 'http://127.0.0.1:9',
                 'model': 'x', 'local': True}
        with self.assertRaises(llm.ModelError):
            llm.chat(model, [{'role': 'user', 'content': 'hi'}], timeout=3)

    def test_ask_end_to_end_cites_messages_and_keeps_history(self):
        with tempfile.TemporaryDirectory() as folder:
            service = AiService(Path(folder))
            service.config.data['models'] = [{'id': 'stub', 'name': '本地桩', 'kind': 'ollama',
                                              'base_url': f'http://127.0.0.1:{self.port}',
                                              'model': 'qwen2.5:7b', 'local': True,
                                              'api_key': ''}]
            service.config.data['active_model'] = 'stub'
            rows = messages(24)
            source = Source(rows)
            service.start_index(source, source.catalog(), rebuild=True)
            for _ in range(300):
                if not service.job_meta.get('running'):
                    break
                time.sleep(0.02)
            result = service.ask({'question': '发布会物料谁负责确认',
                                  'scope': {'sessions': ['g1@chatroom']}})
            self.assertTrue(result['answer'])
            self.assertTrue(result['citations'])
            self.assertTrue(all(row['msg_ids'] for row in result['citations']))
            self.assertEqual(result['privacy'], '仅本地处理')
            turns = service.history.turns(result['conversation_id'])
            self.assertEqual([turn['role'] for turn in turns], ['user', 'assistant'])
            follow = service.ask({'question': '那最终稿呢',
                                  'conversation_id': result['conversation_id'],
                                  'scope': {'sessions': ['g1@chatroom']}})
            self.assertEqual(follow['conversation_id'], result['conversation_id'])
            self.assertEqual(len(service.history.turns(result['conversation_id'])), 4)
            service.close()
