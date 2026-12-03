"""Read-only adapter from the original archive to AI-facing message streams.

It reuses ``core.data.Archive`` but never writes to the snapshot, and it is
the only place where the AI module touches original code.
"""
from __future__ import annotations


class ArchiveSource:
    def __init__(self, archive, sessions: dict[str, dict] | None = None):
        self.archive = archive
        self.sessions = sessions or {}

    def catalog(self) -> list[dict]:
        """Conversation list for the AI scope picker.

        ``Archive.sessions()`` resolves avatars and probes every message shard
        for every conversation, which is slow on large accounts and is only
        needed by the original session list. The picker needs names and group
        flags, so read those directly from the session table instead.
        """
        data = getattr(self.archive, 'data', None)
        if data is None:
            return self._catalog_from_archive()
        try:
            rel = data._db_rel('session')
            con = data._open(rel) if rel else None
            if con is None or 'SessionTable' not in data.tables_of(con):
                return self._catalog_from_archive()
            rows = []
            # One pass over shard schemas replaces a per-conversation probe.
            available = set()
            for shard in getattr(data, 'msg_dbs', []) or []:
                available |= {name for name in data.tables_of(shard) if name.startswith('Msg_')}
            for raw in con.execute('SELECT username,last_timestamp FROM SessionTable'):
                username = raw[0] or ''
                if not username:
                    continue
                if available and data.msg_table_for(username) not in available:
                    continue
                rows.append({'session': username,
                             'display': data.session_display(username) or username,
                             'is_group': username.endswith('@chatroom'),
                             'category': '', 'last_time': raw[1] or 0})
            rows.sort(key=lambda row: row['last_time'], reverse=True)
            return rows
        except Exception:
            return self._catalog_from_archive()

    def _catalog_from_archive(self) -> list[dict]:
        rows = []
        for row in self.archive.sessions():
            username = row.get('username') or ''
            if not username:
                continue
            rows.append({'session': username, 'display': row.get('display') or username,
                         'is_group': bool(row.get('is_group')),
                         'category': row.get('category', ''),
                         'last_time': row.get('last_time') or 0})
        return rows

    def index_stream(self, session: str, watermark_ts: int = 0, watermark_id: int = 0):
        """Yield messages strictly after the watermark, ascending."""
        options = {'start': int(watermark_ts) if watermark_ts else None}
        for msg in self.archive.messages(session, options):
            created = int(msg.get('create_time') or 0)
            local_id = int(msg.get('local_id') or 0)
            if watermark_ts and created < watermark_ts:
                continue
            if watermark_ts and created == watermark_ts and local_id <= watermark_id:
                continue
            yield msg

    def span(self, session: str) -> tuple[int, int]:
        return self.spans([session]).get(session, (0, 0))

    def spans(self, sessions: list[str]) -> dict[str, tuple[int, int]]:
        """MIN/MAX timestamp per conversation in one archive open.

        Slicing "all time" needs only a global bound, so querying every table
        in one pass keeps the extra work to a few milliseconds per chat.
        """
        data = getattr(self.archive, 'data', None)
        result = {}
        if data is None:
            return result
        tables = getattr(data, 'msg_dbs', []) or []
        for session in sessions:
            try:
                table = data.msg_table_for(session)
            except Exception:
                continue
            lo, hi = 0, 0
            for con in tables:
                try:
                    if table not in data.tables_of(con):
                        continue
                    row = con.execute(f'SELECT MIN(create_time),MAX(create_time) '
                                      f'FROM "{table}"').fetchone()
                except Exception:
                    continue
                if not row or not row[1]:
                    continue
                low, high = int(row[0] or 0), int(row[1] or 0)
                lo = min(lo, low) if lo else low
                hi = max(hi, high)
            if lo and hi:
                result[session] = (lo, hi)
        return result

    def locate_quote(self, session: str, server_id, moment=0) -> dict:
        archive = getattr(self, 'archive', None)
        if archive is None or not hasattr(archive, 'locate_quote'):
            return {'page': 0, 'found': False, 'local_id': 0, 'shard': 0,
                    'time': int(moment or 0), 'exact': False}
        return dict(archive.locate_quote(session, server_id, moment), exact=True)

    def locate(self, session: str, key: tuple) -> dict:
        """Page number for a message anchor, using the archive's own paging.

        Going through `anchor_page` keeps "page N contains this message"
        consistent with what the preview dialog actually renders, including
        messages that arrive while the dialog is open.
        """
        archive = getattr(self, 'archive', None)
        if archive is None or not hasattr(archive, 'anchor_page'):
            return {'page': 1, 'offset': 0, 'found': True, 'total': 0, 'exact': False}
        return dict(archive.anchor_page(session, key), exact=True)

    def iter_messages(self, session: str, start: int, end: int, *, newest_first: bool = False):
        """Yield one conversation in `[start, end]`, optionally newest first.

        Reading backwards matters for "全部时间" on a huge archive: the scan
        budget then covers the most recent history instead of stopping after
        the first few years, which used to make the analysis look outdated.
        """
        options = {'start': int(start or 0) or None, 'end': int(end or 0) or None}
        for msg in self.archive.messages(session, options, descending=newest_first):
            yield msg


class ArchiveSourceFactory:
    """Opens/closes a fresh archive per use so long jobs never hold a lock."""

    def __init__(self, service):
        self.service = service

    def open(self):
        return self.service.read_archive()
