"""Local chat knowledge base: chunked SQLite store, FTS5 keyword search and
bounded vector search.

Design notes:
* One chunk holds a run of consecutive messages from a single session, so a
  citation always points at real message ids.
* Keyword search uses FTS5 ``trigram`` so Chinese works without a tokenizer.
* Each session has its own watermark, so an interrupted build simply resumes.
"""
from __future__ import annotations

import array
import hashlib
import json
import math
import sqlite3
import threading
import time
from pathlib import Path

SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;
PRAGMA temp_store=MEMORY;
PRAGMA cache_size=-24000;
PRAGMA wal_autocheckpoint=2000;
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS sessions(
  session TEXT PRIMARY KEY, display TEXT, is_group INTEGER,
  watermark_ts INTEGER, watermark_id INTEGER, msg_count INTEGER,
  chunk_count INTEGER, indexed_at INTEGER, failed INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS chunks(
  id INTEGER PRIMARY KEY, session TEXT, display TEXT, is_group INTEGER,
  start_ts INTEGER, end_ts INTEGER, senders TEXT, text TEXT, msg_ids TEXT,
  msg_count INTEGER);
CREATE INDEX IF NOT EXISTS chunks_session ON chunks(session, start_ts);
-- Short Chinese queries cannot use the trigram index and fall back to LIKE;
-- this index lets that scan stop early instead of reading every chunk.
CREATE INDEX IF NOT EXISTS chunks_end ON chunks(end_ts);
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
  text, content='chunks', content_rowid='id', tokenize='trigram');
CREATE TABLE IF NOT EXISTS vectors(
  chunk_id INTEGER PRIMARY KEY, dim INTEGER, scale REAL, data BLOB);
"""

CHUNK_INSERT = ('INSERT INTO chunks(session,display,is_group,start_ts,end_ts,'
                'senders,text,msg_ids,msg_count) VALUES (?,?,?,?,?,?,?,?,?)')

CHUNK_FIELDS = ('id,session,display,is_group,start_ts,end_ts,senders,text,msg_ids,msg_count')

COUNTERS = ('chunks', 'messages', 'vectors')
SPAN = 'span'


def _fts_quote(query: str) -> str:
    return '"' + query.replace('"', '""') + '"'


# A two-character Chinese word cannot use the trigram FTS index, so it falls
# back to ``LIKE '%词%'``. Without an index on the sort column that scanned all
# 164k chunks and took 3.4 s on a 633 MB store; with one, SQLite walks the index
# and stops as soon as ``limit`` rows match. Exact COUNT(*) is capped for the
# same reason.
COUNT_CAP = 2000
# Counting a common word must never stall the UI. Past this budget the reported
# total is a lower bound; the result rows are already exact.
_COUNT_BUDGET = 0.12


def _count_capped(con, table: str, query: str, extra: str, args: list, cap: int,
                  like: bool = False, budget: float = 0) -> tuple[int, bool]:
    """Count matches, stopping at ``cap`` rows or ``budget`` seconds.

    A common two-character word matches hundreds of thousands of chunks, and
    an exact COUNT(*) over them took 1.5 s on a 633 MB store -- long enough to
    make search feel broken. Chunks are scanned newest-first, so a truncated
    count is a meaningful lower bound the UI can show as "at least N".
    """
    if like:
        sql = ('SELECT COUNT(*) FROM (SELECT 1 FROM chunks c WHERE c.text LIKE ?'
               + extra + ' LIMIT ?)')
        params = ['%' + query + '%', *args, cap]
    else:
        sql = ('SELECT COUNT(*) FROM (SELECT 1 FROM chunks_fts f JOIN chunks c '
               'ON c.id=f.rowid WHERE chunks_fts MATCH ?' + extra + ' LIMIT ?)')
        params = [_fts_quote(query), *args, cap]
    started = time.monotonic()
    if budget:
        def stop():
            return 1 if time.monotonic() - started > budget else 0
        try:
            con.set_progress_handler(stop, 2000)
        except sqlite3.Error:
            pass
    try:
        row = con.execute(sql, params).fetchone()
        return int(row[0] if row else 0), False
    except sqlite3.Error:
        # Interrupted by the progress handler: one match is already known from
        # the result page, so report a lower bound instead of a wrong zero.
        return 1, True
    finally:
        if budget:
            try:
                con.set_progress_handler(None, 0)
            except sqlite3.Error:
                pass


class Store:
    def __init__(self, path: Path | str):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self._local = threading.local()
        self._all: list[sqlite3.Connection] = []
        # Only create the schema when it is actually missing. Re-running the
        # script opens a write transaction, which blocks behind a running
        # index job (and made opening the AI page wait for the whole batch).
        if not self._schema_ready():
            with self.conn() as con:
                con.executescript(SCHEMA)
                con.commit()
        else:
            self._ensure_indexes()

    def _ensure_indexes(self):
        """Add indexes introduced after a store was first built.

        Existing knowledge bases predate ``chunks_end``. Building it takes
        ~0.4 s on a 633 MB store but would still block the first page open, so
        it is done in the background; short-word search simply stays slow for
        the moment it takes.
        """
        try:
            row = self.reader().execute(
                "SELECT 1 FROM sqlite_master WHERE type='index' AND name='chunks_end'"
            ).fetchone()
        except sqlite3.Error:
            return
        if row:
            return

        def build():
            try:
                with self.conn() as con:
                    con.execute('CREATE INDEX IF NOT EXISTS chunks_end ON chunks(end_ts)')
                    con.commit()
            except sqlite3.Error:
                pass  # a running index job holds the writer; retried next start

        threading.Thread(target=build, name='kb-index-migrate', daemon=True).start()

    def _schema_ready(self) -> bool:
        if not self.path.is_file():
            return False
        try:
            con = self.reader()
            names = {row[0] for row in con.execute(
                "SELECT name FROM sqlite_master WHERE type IN ('table','view')")}
        except sqlite3.Error:
            return False
        return {'meta', 'sessions', 'chunks', 'chunks_fts', 'vectors'} <= names

    def conn(self) -> sqlite3.Connection:
        con = getattr(self._local, 'con', None)
        if con is None:
            con = sqlite3.connect(self.path, timeout=30, check_same_thread=False)
            con.execute('PRAGMA busy_timeout=30000')
            if str(con.execute('PRAGMA journal_mode').fetchone()[0]).lower() != 'wal':
                con.execute('PRAGMA journal_mode=WAL')
            con.execute('PRAGMA synchronous=NORMAL')
            self._local.con = con
            with self.lock:
                self._all.append(con)
        return con

    def reader(self) -> sqlite3.Connection:
        """Read-only connection for status queries.

        WAL lets readers work while the index job holds a write transaction.
        Sharing the writer's connection (and lock) made every status poll wait
        for a whole batch, which is what froze the window during indexing.
        """
        con = getattr(self._local, 'reader', None)
        if con is None:
            con = sqlite3.connect(self.path.as_uri() + '?mode=ro', uri=True,
                                  timeout=5, check_same_thread=False)
            con.execute('PRAGMA query_only=ON')
            con.execute('PRAGMA busy_timeout=5000')
            self._local.reader = con
            with self.lock:
                self._all.append(con)
        return con

    def close(self):
        # Connections are thread-local (index jobs run on a worker thread), so
        # close every one registered for this store, not just the caller's.
        with self.lock:
            connections, self._all = self._all, []
        for con in connections:
            try:
                con.close()
            except sqlite3.Error:
                pass
        self._local.con = None
        self._local.reader = None

    def meta(self, key: str, default: str = '') -> str:
        row = self.reader().execute('SELECT value FROM meta WHERE key=?', (key,)).fetchone()
        return row[0] if row else default

    def set_meta(self, key: str, value: str):
        with self.lock, self.conn() as con:
            con.execute('INSERT INTO meta(key,value) VALUES(?,?) '
                        'ON CONFLICT(key) DO UPDATE SET value=excluded.value', (key, str(value)))

    def embedding_signature(self) -> str:
        return self.meta('embedding_signature')

    def _counter(self, con, name: str) -> int | None:
        row = con.execute('SELECT value FROM meta WHERE key=?', ('count_' + name,)).fetchone()
        if not row:
            return None
        try:
            return max(int(row[0]), 0)
        except (TypeError, ValueError):
            return None

    def _write_counter(self, con, name: str, value: int):
        con.execute('INSERT INTO meta(key,value) VALUES(?,?) '
                    'ON CONFLICT(key) DO UPDATE SET value=excluded.value',
                    ('count_' + name, str(max(int(value), 0))))

    def _true_count(self, con, name: str) -> int:
        if name == 'chunks':
            return con.execute('SELECT COUNT(*) FROM chunks').fetchone()[0]
        if name == 'messages':
            return con.execute('SELECT COALESCE(SUM(msg_count),0) FROM chunks').fetchone()[0]
        if name == 'vectors':
            return con.execute('SELECT COUNT(*) FROM vectors').fetchone()[0]
        return 0

    def _true_span(self, con) -> tuple[int, int]:
        row = con.execute('SELECT MIN(start_ts),MAX(end_ts) FROM chunks').fetchone()
        return (int(row[0] or 0), int(row[1] or 0)) if row else (0, 0)

    def _bump(self, con, name: str, delta: int):
        """Adjust an incrementally maintained counter inside the caller's tx."""
        current = self._counter(con, name)
        if current is None:
            current = self._true_count(con, name)
        self._write_counter(con, name, current + delta)

    def _seed_counters(self, con):
        """Fill missing counters before a mutation, so deltas stay exact."""
        for name in COUNTERS:
            if self._counter(con, name) is None:
                self._write_counter(con, name, self._true_count(con, name))

    def _span(self, con) -> tuple[int, int] | None:
        row = con.execute("SELECT value FROM meta WHERE key='span'").fetchone()
        if not row:
            return None
        try:
            start, end = (int(part) for part in str(row[0]).split(':', 1))
            # (0, 0) is what an empty knowledge base reports; treat it as
            # missing so a later append does not keep a zero start bound.
            return (start, end) if start and end else None
        except (TypeError, ValueError):
            return None

    def _write_span(self, con, start: int, end: int):
        con.execute("INSERT INTO meta(key,value) VALUES('span',?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (f'{int(start)}:{int(end)}',))

    def stats(self, *, full: bool = False) -> dict:
        """Counters are O(1): ``state`` is polled every ~1s by the UI.

        A legacy database without counters is measured once and then kept in
        sync by every write. ``full`` additionally reports the covered span,
        which needs a scan and is therefore only used on the knowledge page.
        """
        con = self.reader()
        values = {}
        for name in COUNTERS:
            value = self._counter(con, name)
            # Never write from a status read: seeding happens on the next
            # mutation, which keeps this path lock-free during indexing.
            values[name] = self._true_count(con, name) if value is None else value
        chunks, messages, vectors = values['chunks'], values['messages'], values['vectors']
        sessions = con.execute('SELECT COUNT(*) FROM sessions').fetchone()[0]
        span = (0, 0)
        if full:
            cached = self._span(con)
            if cached is None and chunks:
                cached = self._true_span(con)
            span = cached or (0, 0)
        # An empty database still occupies a few schema pages; report 0 so an
        # unbuilt knowledge base never looks like it holds data.
        size = self.path.stat().st_size if self.path.exists() else 0
        return {'chunks': chunks, 'vectors': vectors, 'sessions': sessions,
                'messages': messages, 'embedding': self.embedding_signature(),
                'start_ts': span[0] or 0, 'end_ts': span[1] or 0,
                'size': size if chunks else 0}

    def session_rows(self) -> list[dict]:
        rows = self.reader().execute(
            'SELECT session,display,is_group,watermark_ts,watermark_id,msg_count,'
            'chunk_count,indexed_at,failed FROM sessions ORDER BY indexed_at DESC').fetchall()
        return [{'session': row[0], 'display': row[1], 'is_group': bool(row[2]),
                 'watermark_ts': row[3] or 0, 'watermark_id': row[4] or 0,
                 'msg_count': row[5] or 0, 'chunk_count': row[6] or 0,
                 'indexed_at': row[7] or 0, 'failed': row[8] or 0} for row in rows]

    def watermark(self, session: str) -> tuple[int, int]:
        row = self.reader().execute(
            'SELECT watermark_ts,watermark_id FROM sessions WHERE session=?', (session,)).fetchone()
        return (row[0] or 0, row[1] or 0) if row else (0, 0)

    def add_chunks(self, session: str, display: str, is_group: bool,
                   chunks: list[dict]) -> list[int]:
        if not chunks:
            return []
        with self.lock:
            con = self.conn()
            # One transaction per batch: a commit per chunk makes the build
            # fsync thousands of times and dominates indexing time.
            con.execute('BEGIN IMMEDIATE')
            try:
                self._seed_counters(con)
                before = con.execute('SELECT COALESCE(MAX(id),0) FROM chunks').fetchone()[0]
                con.executemany(CHUNK_INSERT, [(
                    session, display, 1 if is_group else 0, chunk['start_ts'],
                    chunk['end_ts'], chunk['senders'], chunk['text'],
                    json.dumps(chunk['msg_ids']), len(chunk['msg_ids']))
                    for chunk in chunks])
                ids = [row[0] for row in con.execute(
                    'SELECT id FROM chunks WHERE id>? ORDER BY id', (before,))]
                con.executemany('INSERT INTO chunks_fts(rowid,text) VALUES(?,?)',
                                [(chunk_id, chunk['text'])
                                 for chunk_id, chunk in zip(ids, chunks)])
                self._bump(con, 'chunks', len(ids))
                self._bump(con, 'messages',
                           sum(len(chunk['msg_ids']) for chunk in chunks))
                span = self._span(con)
                low = min(chunk['start_ts'] for chunk in chunks)
                high = max(chunk['end_ts'] for chunk in chunks)
                self._write_span(con, min(span[0], low) if span else low,
                                 max(span[1], high) if span else high)
                con.commit()
            except BaseException:
                con.rollback()
                raise
        return ids

    def add_vectors(self, pairs: list[tuple[int, list[float]]]):
        if not pairs:
            return
        with self.lock:
            con = self.conn()
            con.execute('BEGIN IMMEDIATE')
            try:
                rows = []
                for chunk_id, vector in pairs:
                    scale = max((abs(value) for value in vector), default=0) or 1.0
                    quantized = array.array('b', (
                        max(-127, min(127, int(round(value / scale * 127)))) for value in vector))
                    rows.append((chunk_id, len(vector), scale, quantized.tobytes()))
                replaced = con.execute(
                    'SELECT COUNT(*) FROM vectors WHERE chunk_id IN (%s)'
                    % ','.join('?' * len(rows)),
                    [row[0] for row in rows]).fetchone()[0]
                con.executemany('INSERT OR REPLACE INTO vectors(chunk_id,dim,scale,data) '
                                'VALUES(?,?,?,?)', rows)
                self._bump(con, 'vectors', len(rows) - replaced)
                con.commit()
            except BaseException:
                con.rollback()
                raise

    def commit_progress(self, session: str, display: str, is_group: bool,
                        watermark: tuple[int, int], added_msgs: int, added_chunks: int,
                        failed: bool = False):
        with self.lock:
            self.conn().execute(
                'INSERT INTO sessions(session,display,is_group,watermark_ts,watermark_id,'
                'msg_count,chunk_count,indexed_at,failed) VALUES(?,?,?,?,?,?,?,?,?) '
                'ON CONFLICT(session) DO UPDATE SET display=excluded.display,'
                'is_group=excluded.is_group,watermark_ts=excluded.watermark_ts,'
                'watermark_id=excluded.watermark_id,msg_count=sessions.msg_count+excluded.msg_count,'
                'chunk_count=sessions.chunk_count+excluded.chunk_count,'
                'indexed_at=excluded.indexed_at,failed=excluded.failed',
                (session, display, 1 if is_group else 0, watermark[0], watermark[1],
                 added_msgs, added_chunks, int(time.time()), 1 if failed else 0))
            self.conn().commit()

    def delete_session(self, session: str):
        with self.lock, self.conn() as con:
            self._seed_counters(con)
            rows = con.execute('SELECT id,msg_count FROM chunks WHERE session=?',
                               (session,)).fetchall()
            if rows:
                con.execute('DELETE FROM chunks_fts WHERE rowid IN (SELECT id FROM chunks '
                            'WHERE session=?)', (session,))
                removed_vectors = con.execute(
                    'SELECT COUNT(*) FROM vectors WHERE chunk_id IN '
                    '(SELECT id FROM chunks WHERE session=?)', (session,)).fetchone()[0]
                con.execute('DELETE FROM vectors WHERE chunk_id IN '
                            '(SELECT id FROM chunks WHERE session=?)', (session,))
                con.execute('DELETE FROM chunks WHERE session=?', (session,))
                self._bump(con, 'chunks', -len(rows))
                self._bump(con, 'messages', -sum(row[1] or 0 for row in rows))
                self._bump(con, 'vectors', -removed_vectors)
                self._write_span(con, *self._true_span(con))
            con.execute('DELETE FROM sessions WHERE session=?', (session,))

    def clear(self):
        with self.lock, self.conn() as con:
            con.execute('DELETE FROM chunks_fts')
            con.execute('DELETE FROM vectors')
            con.execute('DELETE FROM chunks')
            con.execute('DELETE FROM sessions')
            for name in COUNTERS:
                self._write_counter(con, name, 0)
            con.execute("DELETE FROM meta WHERE key='span'")
            con.execute("DELETE FROM meta WHERE key='embedding_signature'")

    def prune_sessions(self, keep: set[str]) -> int:
        removed = 0
        for row in self.session_rows():
            if row['session'] not in keep:
                self.delete_session(row['session'])
                removed += 1
        return removed

    def keyword(self, query: str, *, sessions: list[str] | None = None,
                start: int | None = None, end: int | None = None,
                limit: int = 30, offset: int = 0) -> dict:
        query = (query or '').strip()
        if not query:
            return {'rows': [], 'total': 0, 'mode': 'empty'}
        clauses, args = [], []
        if sessions:
            clauses.append('c.session IN (%s)' % ','.join('?' * len(sessions)))
            args.extend(sessions)
        if start:
            clauses.append('c.end_ts >= ?')
            args.append(int(start))
        if end:
            clauses.append('c.start_ts <= ?')
            args.append(int(end))
        extra = (' AND ' + ' AND '.join(clauses)) if clauses else ''
        con = self.reader()
        if len(query) >= 3:
            sql = ('SELECT c.id,c.session,c.display,c.is_group,c.start_ts,c.end_ts,c.senders,'
                   'c.text,c.msg_ids,c.msg_count FROM chunks_fts f JOIN chunks c ON c.id=f.rowid '
                   'WHERE chunks_fts MATCH ?' + extra + ' ORDER BY rank LIMIT ? OFFSET ?')
            match_args = [_fts_quote(query), *args]
            rows = con.execute(sql, [*match_args, limit, offset]).fetchall()
            # Exact COUNT(*) re-scans every match. For a common word that is
            # hundreds of thousands of chunks, so the count is capped: past the
            # cap only "at least this many" can be shown, which is what the UI
            # displays anyway, and the query stays interactive.
            total, partial = _count_capped(con, 'chunks_fts', query, extra, args,
                                           COUNT_CAP, budget=_COUNT_BUDGET)
            mode = 'fts'
        else:
            sql = ('SELECT c.id,c.session,c.display,c.is_group,c.start_ts,c.end_ts,c.senders,'
                   'c.text,c.msg_ids,c.msg_count FROM chunks c WHERE c.text LIKE ?' + extra +
                   ' ORDER BY c.end_ts DESC LIMIT ? OFFSET ?')
            rows = con.execute(sql, ['%' + query + '%', *args, limit, offset]).fetchall()
            total, partial = _count_capped(con, 'chunks', query, extra, args,
                                           COUNT_CAP, like=True, budget=_COUNT_BUDGET)
            mode = 'like'
        # A truncated count must never claim fewer matches than it is showing.
        if partial:
            total = max(total, len(rows))
        return {'rows': [self._row_to_dict(row) for row in rows], 'total': total,
                'total_partial': partial, 'mode': mode}

    def vector_rows(self, *, sessions: list[str] | None = None,
                    start: int | None = None, end: int | None = None,
                    cap: int = 60000) -> list[tuple]:
        clauses, args = [], []
        if sessions:
            clauses.append('c.session IN (%s)' % ','.join('?' * len(sessions)))
            args.extend(sessions)
        if start:
            clauses.append('c.end_ts >= ?')
            args.append(int(start))
        if end:
            clauses.append('c.start_ts <= ?')
            args.append(int(end))
        where = (' WHERE ' + ' AND '.join(clauses)) if clauses else ''
        sql = ('SELECT v.chunk_id,v.dim,v.scale,v.data,c.session,c.display,c.is_group,'
               'c.start_ts,c.end_ts,c.senders,c.text,c.msg_ids,c.msg_count '
               'FROM vectors v JOIN chunks c ON c.id=v.chunk_id' + where +
               ' ORDER BY c.end_ts DESC LIMIT ?')
        return self.reader().execute(sql, [*args, cap]).fetchall()

    def recent(self, *, sessions: list[str] | None = None,
               start: int | None = None, end: int | None = None,
               limit: int = 20) -> list[dict]:
        """Newest chunks inside the scope, regardless of keywords.

        Used as a retrieval fallback: a natural-language question such as
        "今日消息总结" has no literal phrase to match, and returning nothing
        made the assistant claim the (already built) index was missing.
        """
        clauses, args = [], []
        if sessions:
            clauses.append('c.session IN (%s)' % ','.join('?' * len(sessions)))
            args.extend(sessions)
        if start:
            clauses.append('c.end_ts >= ?')
            args.append(int(start))
        if end:
            clauses.append('c.start_ts <= ?')
            args.append(int(end))
        where = (' WHERE ' + ' AND '.join(clauses)) if clauses else ''
        sql = ('SELECT ' + CHUNK_FIELDS + ' FROM chunks c' + where +
               ' ORDER BY c.end_ts DESC LIMIT ?')
        rows = self.reader().execute(sql, [*args, max(1, int(limit))]).fetchall()
        return [self._row_to_dict(row) for row in rows]

    def chunk(self, chunk_id: int) -> dict | None:
        row = self.reader().execute('SELECT ' + CHUNK_FIELDS + ' FROM chunks WHERE id=?',
                                  (chunk_id,)).fetchone()
        return self._row_to_dict(row) if row else None

    @staticmethod
    def _row_to_dict(row) -> dict:
        return {'id': row[0], 'session': row[1], 'display': row[2],
                'is_group': bool(row[3]), 'start_ts': row[4], 'end_ts': row[5],
                'senders': row[6], 'text': row[7],
                'msg_ids': json.loads(row[8] or '[]'), 'msg_count': row[9]}


def cosine(a: list[float], b: list[float]) -> float:
    if len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def dequantize(dim: int, scale: float, blob: bytes) -> list[float]:
    values = array.array('b')
    values.frombytes(blob[:dim])
    return [value / 127.0 * scale for value in values]


def signature(url: str, model: str) -> str:
    return hashlib.sha256(f'{url}|{model}'.encode('utf-8')).hexdigest()[:16]
