"""Incremental knowledge-base builder.

The builder is driven by the AI service and only ever receives a callable that
yields messages in ascending time order for one session. It never touches the
archive directly, which keeps AI failures away from the original features.
"""
from __future__ import annotations

import re
import time

from . import llm
from .index import Store, signature

MAX_TEXT = 4000


def clean(text: str) -> str:
    text = str(text or '')
    text = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f]', ' ', text)
    text = re.sub(r'\n{3,}', '\n\n', text)
    return text.strip()[:MAX_TEXT]


def chunker(messages: list[dict], *, size: int = 12, chars: int = 1200) -> list[dict]:
    chunks, current, length = [], [], 0

    def flush():
        nonlocal current, length
        if current:
            chunks.append(current)
        current, length = [], 0

    for msg in messages:
        text = clean(msg.get('text') or msg.get('content') or '')
        if not text:
            continue
        line = f'{msg.get("time_str", "")[:16]} {msg.get("sender") or "未知"}：{text}'
        if current and (len(current) >= size or length + len(line) > chars):
            flush()
        current.append(msg)
        length += len(line)
    flush()
    result = []
    for group in chunks:
        lines = [f'{m.get("time_str", "")[:16]} {m.get("sender") or "未知"}：'
                 f'{clean(m.get("text") or m.get("content") or "")}' for m in group]
        senders = []
        for msg in group:
            name = msg.get('sender') or '未知'
            if name not in senders:
                senders.append(name)
        ids = [{'local_id': msg.get('local_id'), 'shard': msg.get('shard'),
                'time': msg.get('create_time'), 'sender': msg.get('sender')} for msg in group]
        result.append({'start_ts': group[0].get('create_time') or 0,
                       'end_ts': group[-1].get('create_time') or 0,
                       'senders': '、'.join(senders[:12]),
                       'text': '\n'.join(lines), 'msg_ids': ids})
    return result


class Builder:
    def __init__(self, store: Store, embedding: dict | None = None):
        self.store = store
        self.embedding = embedding or {}
        self._embedding_failed = False

    def has_vectors(self) -> bool:
        return bool(self.store.meta('embedding_signature'))

    def ensure_embedding_namespace(self) -> bool:
        """Return True when existing vectors must be rebuilt for a new model."""
        if not self.embedding or not self.embedding.get('model'):
            return False
        current = signature(self.embedding.get('base_url', ''), self.embedding.get('model', ''))
        if self.store.embedding_signature() == current:
            return False
        self.store.clear()
        self.store.set_meta('embedding_signature', current)
        return True

    def session(self, session: str, display: str, is_group: bool, source, *,
                batch: int = 2000, chunk_messages: int = 12, chunk_chars: int = 1200,
                embed_batch: int = 16, progress=lambda *a, **k: None,
                cancelled=lambda: False, resume: bool = True) -> dict:
        watermark = self.store.watermark(session) if resume else (0, 0)
        if not resume:
            self.store.delete_session(session)
        totals = {'messages': 0, 'chunks': 0, 'vectors': 0, 'failed': False}
        last = watermark
        messages: list[dict] = []

        def flush():
            nonlocal last, messages
            if not messages:
                return
            got_chunks, got_vectors, failed = self._flush(
                session, display, is_group, messages, chunk_messages, chunk_chars, embed_batch)
            last = (int(messages[-1].get('create_time') or 0),
                    int(messages[-1].get('local_id') or 0))
            self.store.commit_progress(session, display, is_group, last, len(messages),
                                       got_chunks, failed=failed)
            totals['messages'] += len(messages)
            totals['chunks'] += got_chunks
            totals['vectors'] += got_vectors
            totals['failed'] = totals['failed'] or failed
            messages = []

        for msg in source(*watermark):
            if cancelled():
                raise Cancelled()
            messages.append(msg)
            if len(messages) >= batch:
                flush()
                progress(totals)
                # The archive read and chunking are pure Python, so a long run
                # saturates the GIL and the window feels frozen even though the
                # work happens off the UI thread. Yield between batches.
                time.sleep(0)
        flush()
        return {**totals, 'watermark': last}

    def _flush(self, session, display, is_group, messages, chunk_messages, chunk_chars,
               embed_batch) -> tuple[int, int, bool]:
        chunks = chunker(messages, size=chunk_messages, chars=chunk_chars)
        ids = self.store.add_chunks(session, display, is_group, chunks)
        vectors = 0
        failed = False
        if self.embedding.get('model') and not self._embedding_failed:
            for start in range(0, len(chunks), embed_batch):
                batch_chunks = chunks[start:start + embed_batch]
                batch_ids = ids[start:start + embed_batch]
                try:
                    matrix = llm.embed(self.embedding, [c['text'] for c in batch_chunks])
                except llm.ModelError:
                    failed = True
                    # Stop probing a broken endpoint for every remaining batch.
                    self._embedding_failed = True
                    break
                self.store.add_vectors(list(zip(batch_ids, matrix)))
                vectors += len(matrix)
        return len(chunks), vectors, failed


class Cancelled(Exception):
    pass
