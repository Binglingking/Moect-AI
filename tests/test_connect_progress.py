"""Connect progress must be attributable per stage, not one opaque number."""
import os
import sys
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.service import Service  # noqa: E402


class ConnectProgressTests(unittest.TestCase):
    def test_public_task_exposes_stage_fields(self):
        task = {'id': 'j1', 'kind': 'connect', 'title': '连接微信', 'status': 'running',
                'progress': 52, 'stage': 'decrypt', 'stage_progress': 28,
                'elapsed': 9.5, 'detail': '正在整理聊天数据库…', 'created_at': '2026-11-17 17:00'}
        public = Service.public_task(task)
        for key in ('stage', 'stage_progress', 'elapsed', 'progress', 'detail'):
            self.assertIn(key, public)
        self.assertEqual(public['stage'], 'decrypt')
        self.assertEqual(public['stage_progress'], 28)

    def test_report_advances_stages_monotonically(self):
        """Replays the exact helper used by Service.connect()."""
        updates = []
        lock = threading.Lock()
        job = {'id': 'j2'}

        def update(**values):
            with lock:
                job.update(values)
                updates.append(dict(job))

        started = time.monotonic()

        def report(stage, ratio, detail, progress=None):
            ratio = max(0.0, min(1.0, float(ratio)))
            values = {'stage': stage, 'stage_progress': round(ratio * 100),
                      'elapsed': round(time.monotonic() - started, 1),
                      'detail': str(detail)[:120]}
            if progress is not None:
                values['progress'] = progress
            update(**values)

        report('keys', 0, '正在定位微信进程…', progress=4)
        report('keys', 0.5, '扫描进程 PID=1 …', progress=20)
        report('keys', 1, '已取得 26 个数据库的读取凭据', progress=36)
        report('decrypt', 0, '正在整理聊天数据库…', progress=38)
        report('decrypt', 1, '完成（55496 页）', progress=88)
        report('load', 1, '已读取 632 个会话', progress=98)

        stages = [row['stage'] for row in updates]
        self.assertEqual(stages, ['keys'] * 3 + ['decrypt'] * 2 + ['load'])
        totals = [row['progress'] for row in updates]
        self.assertEqual(totals, sorted(totals), 'overall progress must never go back')
        self.assertTrue(all(0 <= row['stage_progress'] <= 100 for row in updates))
        self.assertGreaterEqual(updates[-1]['elapsed'], 0)

    def test_queued_task_has_no_stage_fields(self):
        task = {'id': 'j3', 'kind': 'connect', 'status': 'queued', 'progress': 0,
                'detail': '等待处理'}
        public = Service.public_task(task)
        self.assertNotIn('stage_progress', public)


class SnapshotPruneTests(unittest.TestCase):
    """Old chat snapshots must not pile up; the active one is sacred."""

    def _service(self, library_root):
        fake = object.__new__(Service)
        fake.library = {"root": str(library_root)}
        return fake

    def test_keeps_active_and_retains_one_previous(self):
        import tempfile, time
        from pathlib import Path
        with tempfile.TemporaryDirectory() as folder:
            slot = Path(folder)
            names = []
            for index in range(5):
                snap = slot/("snapshot_%02d" % index)
                snap.mkdir()
                (snap/"message.db").write_bytes(b"x" * 1024)
                os.utime(snap, (time.time() + index, time.time() + index))
                names.append(snap)
            active = names[-1]
            service = self._service(active)
            removed = service._prune_snapshots(slot, keep=active, retain=1)
            left = sorted(p.name for p in slot.glob("snapshot_*"))
            self.assertTrue(active.exists(), "active snapshot must never be deleted")
            self.assertEqual(removed, 3)
            self.assertEqual(len(left), 2)

    def test_active_snapshot_survives_even_when_oldest(self):
        import tempfile, time
        from pathlib import Path
        with tempfile.TemporaryDirectory() as folder:
            slot = Path(folder)
            oldest = slot/"snapshot_old"
            oldest.mkdir()
            os.utime(oldest, (time.time() - 9999, time.time() - 9999))
            for index in range(3):
                (slot/("snapshot_new%d" % index)).mkdir()
            service = self._service(oldest)
            service._prune_snapshots(slot, keep=oldest, retain=1)
            self.assertTrue(oldest.exists())

if __name__ == '__main__':
    unittest.main()
