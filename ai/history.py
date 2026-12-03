"""Local history for the assistant and for chat analysis, in SQLite.

Both features store their work so it can be reopened later.  Analyses are much
larger than a chat turn, so they live in their own table with the whole result
as one JSON payload instead of being split into rows.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS conversations(
  id TEXT PRIMARY KEY, title TEXT, scope TEXT, created_at INTEGER, updated_at INTEGER,
  pinned INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS turns(
  id INTEGER PRIMARY KEY, conversation_id TEXT, role TEXT, content TEXT,
  citations TEXT, model TEXT, created_at INTEGER);
CREATE INDEX IF NOT EXISTS turns_conversation ON turns(conversation_id, id);
CREATE TABLE IF NOT EXISTS analyses(
  id TEXT PRIMARY KEY, title TEXT, scope TEXT, focus TEXT, period TEXT,
  summary TEXT, model TEXT, payload TEXT, created_at INTEGER, updated_at INTEGER);
CREATE INDEX IF NOT EXISTS analyses_updated ON analyses(updated_at DESC);
"""


class History:
    def __init__(self, path: Path | str):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self._local = threading.local()
        self._all: list[sqlite3.Connection] = []
        with self.conn() as con:
            con.executescript(SCHEMA)

    def conn(self) -> sqlite3.Connection:
        con = getattr(self._local, 'con', None)
        if con is None:
            con = sqlite3.connect(self.path, timeout=20, check_same_thread=False)
            con.execute('PRAGMA journal_mode=WAL')
            self._local.con = con
            with self.lock:
                self._all.append(con)
        return con

    def close(self):
        with self.lock:
            connections, self._all = self._all, []
        for con in connections:
            try:
                con.close()
            except sqlite3.Error:
                pass
        self._local.con = None

    def conversations(self, limit: int = 100) -> list[dict]:
        rows = self.conn().execute(
            'SELECT id,title,scope,created_at,updated_at,pinned FROM conversations '
            'ORDER BY pinned DESC, updated_at DESC LIMIT ?', (limit,)).fetchall()
        return [{'id': row[0], 'title': row[1] or '新对话', 'scope': json.loads(row[2] or '{}'),
                 'created_at': row[3], 'updated_at': row[4], 'pinned': bool(row[5])}
                for row in rows]

    def create(self, title: str = '', scope: dict | None = None) -> dict:
        now = int(time.time())
        conversation = {'id': uuid.uuid4().hex, 'title': (title or '新对话')[:60],
                        'scope': scope or {}, 'created_at': now, 'updated_at': now}
        with self.lock, self.conn() as con:
            con.execute('INSERT INTO conversations(id,title,scope,created_at,updated_at,pinned) '
                        'VALUES(?,?,?,?,?,0)',
                        (conversation['id'], conversation['title'],
                         json.dumps(conversation['scope'], ensure_ascii=False), now, now))
        conversation['pinned'] = False
        return conversation

    def scope(self, conversation_id: str) -> dict:
        row = self.conn().execute('SELECT scope FROM conversations WHERE id=?',
                                  (conversation_id,)).fetchone()
        return json.loads(row[0] or '{}') if row else {}

    def exists(self, conversation_id: str) -> bool:
        return self.conn().execute('SELECT 1 FROM conversations WHERE id=?',
                                   (conversation_id,)).fetchone() is not None

    def update(self, conversation_id: str, **fields):
        allowed = {key: value for key, value in fields.items()
                   if key in ('title', 'scope', 'pinned')}
        if not allowed:
            return
        sets, args = [], []
        for key, value in allowed.items():
            sets.append(f'{key}=?')
            args.append(json.dumps(value, ensure_ascii=False) if key == 'scope'
                        else (int(value) if key == 'pinned' else str(value)[:60]))
        sets.append('updated_at=?')
        args.append(int(time.time()))
        args.append(conversation_id)
        with self.lock, self.conn() as con:
            con.execute(f'UPDATE conversations SET {", ".join(sets)} WHERE id=?', args)

    def delete(self, conversation_id: str):
        with self.lock, self.conn() as con:
            con.execute('DELETE FROM turns WHERE conversation_id=?', (conversation_id,))
            con.execute('DELETE FROM conversations WHERE id=?', (conversation_id,))

    def turns(self, conversation_id: str, limit: int = 200) -> list[dict]:
        rows = self.conn().execute(
            'SELECT id,role,content,citations,model,created_at FROM turns '
            'WHERE conversation_id=? ORDER BY id DESC LIMIT ?',
            (conversation_id, limit)).fetchall()
        return [{'id': row[0], 'role': row[1], 'content': row[2],
                 'citations': json.loads(row[3] or '[]'), 'model': row[4],
                 'created_at': row[5]} for row in reversed(rows)]

    def append(self, conversation_id: str, role: str, content: str,
               citations: list | None = None, model: str = '') -> int:
        now = int(time.time())
        with self.lock, self.conn() as con:
            cursor = con.execute(
                'INSERT INTO turns(conversation_id,role,content,citations,model,created_at) '
                'VALUES(?,?,?,?,?,?)',
                (conversation_id, role, content, json.dumps(citations or [], ensure_ascii=False),
                 model[:120], now))
            con.execute('UPDATE conversations SET updated_at=? WHERE id=?',
                        (now, conversation_id))
            return cursor.lastrowid

    # -- saved analyses ---------------------------------------------------
    def analyses(self, limit: int = 100) -> list[dict]:
        """Lightweight list: never loads the full result payload."""
        rows = self.conn().execute(
            'SELECT id,title,scope,focus,period,summary,model,created_at,updated_at '
            'FROM analyses ORDER BY updated_at DESC LIMIT ?', (limit,)).fetchall()
        return [{'id': row[0], 'title': row[1] or '聊天分析',
                 'scope': json.loads(row[2] or '{}'), 'focus': row[3] or '',
                 'period': row[4] or '', 'summary': row[5] or '', 'model': row[6] or '',
                 'created_at': row[7], 'updated_at': row[8]} for row in rows]

    def analysis(self, analysis_id: str) -> dict | None:
        row = self.conn().execute(
            'SELECT id,title,scope,focus,period,summary,model,payload,created_at,updated_at '
            'FROM analyses WHERE id=?', (analysis_id,)).fetchone()
        if not row:
            return None
        try:
            payload = json.loads(row[7] or '{}')
        except ValueError:
            payload = {}
        return {'id': row[0], 'title': row[1] or '聊天分析',
                'scope': json.loads(row[2] or '{}'), 'focus': row[3] or '',
                'period': row[4] or '', 'summary': row[5] or '', 'model': row[6] or '',
                'payload': payload, 'created_at': row[8], 'updated_at': row[9]}

    def save_analysis(self, meta: dict, payload: dict,
                      analysis_id: str = '') -> dict:
        """Insert a new analysis or replace an existing one in place.

        Re-running the same scope replaces the previous entry instead of piling
        up near-identical records, which is what happens when a user tweaks a
        focus and analyses again.
        """
        now = int(time.time())
        record = {
            'title': str(meta.get('title') or '聊天分析')[:80],
            'scope': json.dumps(meta.get('scope') or {}, ensure_ascii=False),
            'focus': str(meta.get('focus') or '')[:120],
            'period': str(meta.get('period') or '')[:120],
            'summary': str(meta.get('summary') or '')[:300],
            'model': str(meta.get('model') or '')[:120],
            'payload': json.dumps(payload, ensure_ascii=False),
        }
        with self.lock, self.conn() as con:
            if analysis_id and con.execute(
                    'SELECT 1 FROM analyses WHERE id=?', (analysis_id,)).fetchone():
                con.execute(
                    'UPDATE analyses SET title=?,scope=?,focus=?,period=?,summary=?,'
                    'model=?,payload=?,updated_at=? WHERE id=?',
                    (record['title'], record['scope'], record['focus'], record['period'],
                     record['summary'], record['model'], record['payload'], now, analysis_id))
                return {'id': analysis_id, 'updated_at': now}
            analysis_id = uuid.uuid4().hex
            con.execute(
                'INSERT INTO analyses(id,title,scope,focus,period,summary,model,payload,'
                'created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)',
                (analysis_id, record['title'], record['scope'], record['focus'],
                 record['period'], record['summary'], record['model'], record['payload'],
                 now, now))
        return {'id': analysis_id, 'created_at': now, 'updated_at': now}

    def update_analysis(self, analysis_id: str, **fields):
        allowed = {key: value for key, value in fields.items() if key in ('title',)}
        if not allowed:
            return
        sets, args = [], []
        for key, value in allowed.items():
            sets.append(f'{key}=?')
            args.append(str(value)[:80])
        sets.append('updated_at=?')
        args.extend([int(time.time()), analysis_id])
        with self.lock, self.conn() as con:
            con.execute(f'UPDATE analyses SET {", ".join(sets)} WHERE id=?', args)

    def delete_analysis(self, analysis_id: str):
        with self.lock, self.conn() as con:
            con.execute('DELETE FROM analyses WHERE id=?', (analysis_id,))
