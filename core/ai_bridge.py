"""Thin, failure-isolated bridge between the original service and ``ai``.

Rules honoured here:
* Nothing in ``ai`` is imported until an AI action is used, so a broken or
  missing AI module can never block startup, archiving or exporting.
* Every exception is converted to ``ValueError`` with a short Chinese message;
  tracebacks, keys and chat content never reach the UI.
* AI actions live under the ``ai_`` prefix and are dispatched before the
  original handler table, so original behaviour is untouched.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import threading
import time
import uuid
from pathlib import Path


class AiUnavailable(ValueError):
    pass


class SessionSource:
    """Opens a read-only archive per call so long jobs never hold a lock."""

    def __init__(self, service):
        self.service = service

    def _open(self):
        return self.service.read_archive()

    def catalog(self) -> list[dict]:
        from ai.source import ArchiveSource
        with self._open() as archive:
            return ArchiveSource(archive).catalog()

    def index_stream(self, session: str, watermark_ts: int = 0, watermark_id: int = 0):
        from ai.source import ArchiveSource
        with self._open() as archive:
            yield from ArchiveSource(archive).index_stream(session, watermark_ts, watermark_id)

    def iter_messages(self, session: str, start: int, end: int, *,
                      newest_first: bool = False):
        from ai.source import ArchiveSource
        with self._open() as archive:
            yield from ArchiveSource(archive).iter_messages(
                session, start, end, newest_first=newest_first)

    def span(self, session: str) -> tuple[int, int]:
        from ai.source import ArchiveSource
        with self._open() as archive:
            return ArchiveSource(archive).span(session)

    def spans(self, sessions: list[str]) -> dict:
        from ai.source import ArchiveSource
        with self._open() as archive:
            return ArchiveSource(archive).spans(sessions)

    def locate(self, session: str, key: tuple) -> dict:
        """Find the preview page containing one (time, shard, local_id)."""
        from ai.source import ArchiveSource
        with self._open() as archive:
            return ArchiveSource(archive).locate(session, key)

    def locate_quote(self, session: str, server_id, moment=0) -> dict:
        """Resolve a reply/quote's server id to a page, for in-chat jumps."""
        from ai.source import ArchiveSource
        with self._open() as archive:
            return ArchiveSource(archive).locate_quote(session, server_id, moment)

    def open_batch(self, sessions: list[str], start: int, end: int):
        """Open the archive once for a multi-session read.

        Analysing "all chats" would otherwise reopen the archive once per
        conversation, which is slow for archives with many sessions.
        """
        return _ArchiveBatch(self, sessions, start, end)

    def hold(self):
        """Keep one read-only archive open for a whole indexing job.

        Opening ``Archive`` per conversation re-reads the session/contact
        databases and rebuilds caches each time; on accounts with hundreds of
        chats that dominated the build. Holding it also keeps the reader
        counter stable, so background storage maintenance cannot cut in.
        """
        return _HeldArchive(self)


class _HeldArchive:
    def __init__(self, source: SessionSource):
        self.source = source
        self._context = None
        self._reader = None

    def __enter__(self):
        from ai.source import ArchiveSource
        self._context = self.source._open()
        self._reader = ArchiveSource(self._context.__enter__())
        return self

    def index_stream(self, session: str, watermark_ts: int = 0, watermark_id: int = 0):
        return self._reader.index_stream(session, watermark_ts, watermark_id)

    def __exit__(self, *exc):
        if self._context is not None:
            self._context.__exit__(*exc)
        return False


class _ArchiveBatch:
    def __init__(self, source: SessionSource, sessions: list[str], start: int, end: int):
        self.source = source
        self.sessions = sessions
        self.start = start
        self.end = end
        self._context = None
        self._reader = None

    def __enter__(self):
        from ai.source import ArchiveSource
        self._context = self.source._open()
        self._reader = ArchiveSource(self._context.__enter__())
        return self

    def stream(self, session: str, *, start=None, end=None, newest_first: bool = False):
        """Read one conversation, optionally narrowed to a sub-window.

        A long range is scanned in time slices so a single huge conversation
        cannot exhaust the budget before later slices are reached.
        """
        lower = self.start if start is None else start
        upper = self.end if end is None else end
        yield from self._reader.iter_messages(session, lower, upper,
                                              newest_first=newest_first)

    def __exit__(self, *exc):
        if self._context is not None:
            self._context.__exit__(*exc)
        return False


class AiBridge:
    def __init__(self, service):
        self.service = service
        self.lock = threading.RLock()
        self._ai = None
        self._error = ''
        self._identity_used = ''
        self._relocated = False
        self._catalog_cache = (0.0, '', [])

    # -- lifecycle --------------------------------------------------------
    @property
    def root(self) -> Path:
        # Scope the knowledge base to the archive identity so signing into a
        # different WeChat account (or opening another backup) never mixes
        # message content between libraries.
        base = self.base_root()/'ai'
        identity = self._identity()
        current = base/identity
        if not current.is_dir():
            self._adopt_legacy(base, current)
        return current

    def base_root(self) -> Path:
        """Where AI data lives: the configured cache disk, not always C:.

        The index, chat history and model settings used to sit under the
        program's own data folder on C:, so moving the cache to another drive
        with 存储管理 left about a gigabyte behind -- and a 600 MB index is the
        single largest thing this program writes.
        """
        target = Path(getattr(self.service, 'storage_root', None) or self.service.root)
        source = Path(self.service.root)
        if os.path.normcase(str(target)) == os.path.normcase(str(source)):
            return target
        if (target/'ai').is_dir():
            return target
        # Nothing has been moved yet. Keep reading the old location until the
        # migration in ``instance`` succeeds, so a missing or full cache disk
        # never makes an existing knowledge base look deleted.
        if (source/'ai').is_dir():
            return source
        return target if target.is_dir() else source

    def _migrate_ai(self) -> None:
        """Move an existing ``ai`` folder to the cache disk, before opening it.

        Whole-folder rather than per-identity because it also carries each
        account's model settings and chat history. The copy is size-verified
        first and only then does the original disappear, so an interrupted or
        failed move leaves the knowledge base readable at the old path.
        """
        source = Path(self.service.root)
        target = Path(getattr(self.service, 'storage_root', None) or self.service.root)
        old, new = source/'ai', target/'ai'
        if os.path.normcase(str(target)) == os.path.normcase(str(source)):
            return
        if not old.is_dir() or new.exists() or not target.is_dir():
            return
        try:
            staging = target/('.ai-move-' + uuid.uuid4().hex)
            shutil.copytree(old, staging)
            for path in staging.rglob('*'):
                if path.is_file():
                    if (old/path.relative_to(staging)).stat().st_size != path.stat().st_size:
                        raise OSError('AI 目录迁移校验失败')
            staging.rename(new)
        except (OSError, shutil.Error):
            try:
                shutil.rmtree(staging, ignore_errors=True)
            except (OSError, UnboundLocalError):
                pass
            return
        shutil.rmtree(old, ignore_errors=True)

    def _legacy_identities(self) -> list:
        """Identities earlier builds would have used for *this* account.

        Two schemes existed: the account directory (``account|<dir>``) and,
        before that, ``library['root']`` - a random ``snapshot_<id>`` folder.
        Only snapshots inside this account's archive slot are accepted, so
        another account's index can never be adopted.
        """
        with self.service.lock:
            library = dict(self.service.library or {})
        account = str(library.get('account_dir') or '')
        found = []
        if account:
            found.append(hashlib.sha256(
                ('account|' + account.lower()).encode('utf-8')).hexdigest()[:16])
        if not account:
            return found
        # The archive slot is keyed on '<account>\db_storage' (see
        # Service.connect), not on the bare account directory.
        slot_key = account + os.sep + 'db_storage'
        token = hashlib.sha256(slot_key.encode('utf-8')).hexdigest()[:16]
        slot = Path(self.service.storage_root)/'archives'/token
        try:
            for folder in slot.glob('snapshot_*'):
                if folder.is_dir():
                    found.append(hashlib.sha256(str(folder).encode('utf-8')).hexdigest()[:16])
        except OSError:
            return found
        return found

    def _adopt_legacy(self, base: Path, current: Path):
        """Take over an index built before identities became account-based.

        A 600 MB index built yesterday vanished after reconnecting because the
        folder name came from a snapshot path, and the snapshot is recreated on
        every connect. Move this account's largest previous index into place so
        the work is not lost; anything from another account is ignored.
        """
        if current.exists():
            return
        best = None
        for identity in self._legacy_identities():
            folder = base/identity
            try:
                size = (folder/'knowledge.db').stat().st_size
            except OSError:
                continue
            if size > 64 * 1024 and (best is None or size > best[0]):
                best = (size, folder)
        if best is None:
            return
        try:
            current.parent.mkdir(parents=True, exist_ok=True)
            best[1].rename(current)
        except OSError:
            return

    def instance(self):
        # Resolve the identity before taking our own lock. ``_identity`` needs
        # the service lock while the service calls into us from ``state`` and
        # ``shutdown``; nesting the two locks in opposite order deadlocked the
        # whole window whenever an index job was running.
        identity = self._identity()
        with self.lock:
            # Only migrate before any store is open: copying and then deleting
            # the folder out from under an open SQLite handle would break a
            # running index job.
            if not self._relocated and self._ai is None:
                self._relocated = True
                self._migrate_ai()
            if self._ai is not None and self._identity_used != identity:
                # Another account or backup is now open: drop the previous
                # session so its knowledge base can never answer for this one.
                try:
                    self._ai.close()
                except Exception:
                    pass
                self._ai = None
            if self._ai is not None:
                return self._ai
            try:
                from ai.service import AiService
                self._ai = AiService(self.root)
                self._identity_used = identity
                self._error = ''
            except Exception as error:
                self._error = _describe(error)
                raise AiUnavailable('AI 模块不可用：' + self._error) from error
            return self._ai

    def _identity(self) -> str:
        """Stable knowledge-base key for the current account.

        This used to hash ``library['root']`` first, which is a fresh
        ``snapshot_<id>`` directory on every connect. Each reconnect therefore
        produced a new identity and opened an empty knowledge base, making a
        previously built index look like it had been wiped.

        Prefer the identifiers that survive reconnects: wxid is stable for the
        life of the account, while the account directory can move (different
        drive, renamed folder) and the snapshot path changes every connect.
        """
        with self.service.lock:
            library = dict(self.service.library or {})
        if library.get('demo'):
            return hashlib.sha256(b'demo').hexdigest()[:16]
        wxid = str(library.get('wxid') or '').strip()
        account = str(library.get('account_dir') or '').strip()
        if wxid:
            key = 'wxid|' + wxid
        elif account:
            key = 'account|' + account.lower()
        else:
            key = str(library.get('root') or 'none')
        return hashlib.sha256(key.encode('utf-8')).hexdigest()[:16]

    def close(self):
        with self.lock:
            ai, self._ai = self._ai, None
        if ai is not None:
            try:
                ai.close()
            except Exception:
                pass

    def library_changed(self):
        """Called when the archive changes: reopen AI under the new identity."""
        with self.lock:
            ai, self._ai = self._ai, None
        if ai is not None:
            try:
                ai.close()
            except Exception:
                pass

    # -- state ------------------------------------------------------------
    def summary(self) -> dict:
        """Status for the main state payload.

        This must stay side-effect free: it never instantiates the AI service,
        never imports ``ai`` and never opens a database, so the original UI
        payload keeps working even when AI is broken or absent.
        """
        with self.lock:
            ai = self._ai
        if ai is not None:
            try:
                state = ai.state()
                return {'available': True, 'initialized': True, 'enabled': state['enabled'],
                        'local_only': state['privacy']['local_only'],
                        'chunks': state['index']['chunks'],
                        'messages': state['index']['messages'],
                        'indexing': bool(state['job'].get('running')),
                        'model': next((m for m in state['model']['models']
                                       if m['id'] == state['model']['active_model']), None)}
            except Exception as error:
                return {'available': False, 'initialized': True, 'enabled': False,
                        'local_only': True, 'chunks': 0, 'messages': 0,
                        'indexing': False, 'error': _describe(error)}
        return _passive_summary(self.root)

    # -- dispatch ---------------------------------------------------------
    def call(self, action: str, payload: dict):
        if payload.get('ai_disabled') is True:
            raise ValueError('AI 功能已关闭，可在设置中重新启用')
        handler = getattr(self, '_' + action, None)
        if handler is None:
            raise ValueError('不支持的 AI 操作')
        try:
            return handler(payload)
        except AiUnavailable:
            raise
        except ValueError:
            raise
        except Exception as error:
            # Never leak tracebacks or chat text into the UI layer.
            raise ValueError(_describe(error)) from None

    def source(self) -> SessionSource:
        return SessionSource(self.service)

    def _sessions(self) -> list[dict]:
        """Cached catalog: listing every session touches per-session queries.

        The AI page asks for the catalog on open and ``state`` polls often, so
        a short cache keeps the page responsive on large accounts.
        """
        identity = self._identity()
        with self.lock:
            stamp, cached_identity, rows = self._catalog_cache
            if cached_identity == identity and time.monotonic() - stamp < 120:
                return list(rows)
        rows = self.source().catalog()
        with self.lock:
            self._catalog_cache = (time.monotonic(), identity, list(rows))
        return rows

    # -- handlers ---------------------------------------------------------
    def _ai_state(self, payload):
        ai = self.instance()
        state = ai.state()
        state['available'] = True
        return state

    def _ai_catalog(self, payload):
        """Conversation list for scope pickers, loaded separately from state.

        Enumerating the archive is the slow part of opening the AI page on
        large accounts, and the first state render does not need it.
        """
        return {'catalog': _catalog_light(self._safe_catalog())}

    def _safe_catalog(self) -> list[dict]:
        try:
            return self._sessions()
        except Exception:
            return []

    def _ai_settings(self, payload):
        return self.instance().settings(payload.get('values') or payload)

    def _ai_model_save(self, payload):
        return self.instance().save_model(payload.get('model') or payload)

    def _ai_model_delete(self, payload):
        return self.instance().delete_model(payload.get('id'))

    def _ai_model_test(self, payload):
        return self.instance().test_model(payload.get('id'))

    def _ai_models_list(self, payload):
        return self.instance().list_models(payload)

    def _ai_index_status(self, payload):
        ai = self.instance()
        status = ai.index_status()
        status['catalog'] = _catalog_light(self._safe_catalog())
        return status

    def _ai_index_start(self, payload):
        return self._index(payload, rebuild=False)

    def _ai_index_rebuild(self, payload):
        return self._index(payload, rebuild=True)

    def _index(self, payload, rebuild: bool):
        ai = self.instance()
        catalog = self._sessions()
        wanted = payload.get('sessions')
        if isinstance(wanted, list) and wanted:
            keep = {str(item) for item in wanted}
            selected = [row for row in catalog if row['session'] in keep]
        else:
            selected = catalog
        if not selected:
            raise ValueError('没有可索引的会话，请先连接微信或打开备份')
        if not rebuild:
            ai.prune({row['session'] for row in catalog})
        return ai.start_index(self.source(), selected, rebuild=rebuild)

    def _ai_index_pause(self, payload):
        return self.instance().pause_index()

    def _ai_index_resume(self, payload):
        ai = self.instance()
        catalog = self._sessions()
        wanted = payload.get('sessions')
        selected = catalog
        if isinstance(wanted, list) and wanted:
            keep = {str(item) for item in wanted}
            selected = [row for row in catalog if row['session'] in keep]
        return ai.resume_index(self.source(), selected)

    def _ai_search(self, payload):
        return self.instance().search(payload)

    def _ai_conversations(self, payload):
        return self.instance().conversations()

    def _ai_conversation(self, payload):
        return self.instance().conversation(payload)

    def _ai_conversation_new(self, payload):
        return self.instance().new_conversation(payload)

    def _ai_conversation_delete(self, payload):
        return self.instance().delete_conversation(payload.get('id'))

    def _ai_conversation_rename(self, payload):
        return self.instance().rename_conversation(payload)

    def _ai_ask(self, payload):
        return self.instance().ask(payload)

    def _ai_analyze(self, payload):
        return self.instance().analyze(payload, self.source())

    def _ai_locate(self, payload):
        """Return the conversation and page for a clicked citation.

        The UI cannot query the archive itself; this keeps all archive access
        in the original read-only adapter and returns plain numbers.
        """
        anchor = payload.get('anchor')
        if not isinstance(anchor, dict):
            anchor = {key: payload.get(key) for key in
                      ('session', 'display', 'local_id', 'shard', 'time')}
        return self.instance().locate(anchor, self.source())

    def _ai_locate_quote(self, payload):
        return self.instance().locate_quote(payload, self.source())

    def _ai_analysis_history(self, payload):
        return self.instance().analysis_history()

    def _ai_analysis_detail(self, payload):
        return self.instance().analysis_detail(payload)

    def _ai_analysis_delete(self, payload):
        return self.instance().delete_analysis(payload)

    def _ai_analysis_rename(self, payload):
        return self.instance().rename_analysis(payload)

    def _ai_report_list(self, payload):
        return self.instance().list_reports()

    def _ai_report_generate(self, payload):
        return self.instance().generate_report(payload, self.source())

    def _ai_report_save(self, payload):
        return self.instance().save_report(payload)

    def _ai_report_open(self, payload):
        name = str(payload.get('name') or '')
        ai = self.instance()
        base = (ai.report_dir/name).resolve()
        if base.parent != ai.report_dir.resolve() or not base.is_file():
            raise ValueError('报告文件不存在')
        if os.name == 'nt':
            os.startfile(str(base))
        return {'ok': True}


def _catalog_light(rows: list[dict]) -> list[dict]:
    return [{'session': row['session'], 'display': row.get('display') or row['session'],
             'is_group': bool(row.get('is_group')), 'category': row.get('category', '')}
            for row in rows[:5000]]


def _passive_summary(root: Path) -> dict:
    """Read AI counters straight from SQLite without opening the AI service."""
    summary = {'available': True, 'initialized': False, 'enabled': True,
               'local_only': True, 'chunks': 0, 'messages': 0,
               'indexing': False, 'model': None}
    try:
        config = root/'config.json'
        if config.is_file():
            import json
            saved = json.loads(config.read_text(encoding='utf-8'))
            summary['enabled'] = saved.get('enabled', True) is not False
            summary['local_only'] = not bool(saved.get('cloud_enabled'))
            models = saved.get('models') if isinstance(saved.get('models'), list) else []
            active = next((m for m in models if isinstance(m, dict)
                           and m.get('id') == saved.get('active_model')), None)
            if active:
                summary['model'] = {key: value for key, value in active.items()
                                    if key != 'api_key'}
        database = root/'knowledge.db'
        if database.is_file():
            import sqlite3
            con = sqlite3.connect(database.as_uri() + '?mode=ro', uri=True, timeout=2)
            try:
                # Prefer the maintained counters: counting a large chunk table
                # on every ~1s state poll stalled the UI thread.
                counters = {}
                for key, value in con.execute(
                        "SELECT key,value FROM meta WHERE key IN "
                        "('count_chunks','count_messages')"):
                    try:
                        counters[key] = max(int(value), 0)
                    except (TypeError, ValueError):
                        pass
                summary['chunks'] = counters.get('count_chunks', 0)
                summary['messages'] = counters.get('count_messages', 0)
            finally:
                con.close()
    except Exception:
        pass
    return summary


def _describe(error: BaseException) -> str:
    text = ' '.join(str(error).split())
    if not text:
        text = type(error).__name__
    return text[:200]
