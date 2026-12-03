# -*- coding: utf-8 -*-
"""把微信 4.x 的加密数据库快照解密成普通 SQLite 文件。

要点：
  * 微信正在运行时会独占 `.db`，所以先复制快照（含 `-wal` / `-shm`）再解密。
  * 主库之后追加解密 `-wal` 里的增量页（SQLCipher 只加密 WAL 的数据页，
    帧头 24 字节是明文的），这样才拿得到最近的消息。
  * 解密完用 `PRAGMA quick_check` 抽检，失败自动重试（微信可能正在写页）。
"""
from __future__ import annotations

import os
import shutil
import sqlite3
import struct
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from Cryptodome.Cipher import AES
from Cryptodome.Util.strxor import strxor

from .common import (IV_SZ, PAGE_SZ, RESERVE_SZ, SALT_SZ, SQLITE_HDR,
                     verify_enc_key)

WAL_MAGIC = {0x377f0682, 0x377f0683}
WAL_HDR_SZ = 32
WAL_FRAME_HDR_SZ = 24


class DecryptError(RuntimeError):
    pass


# ---------------------------------------------------------------------------
# 单页 / 单库
# ---------------------------------------------------------------------------
def decrypt_page(enc_key: bytes, page: bytes, pgno: int) -> bytes:
    """解密一页。第 1 页去掉 16 字节 salt，其余页从 0 开始。"""
    if len(page) < PAGE_SZ:
        page = page + b"\x00" * (PAGE_SZ - len(page))
    iv = page[PAGE_SZ - RESERVE_SZ:PAGE_SZ - RESERVE_SZ + IV_SZ]
    if pgno == 1:
        body = page[SALT_SZ:PAGE_SZ - RESERVE_SZ]
        dec = AES.new(enc_key, AES.MODE_CBC, iv).decrypt(body)
        return SQLITE_HDR + dec + b"\x00" * RESERVE_SZ
    body = page[:PAGE_SZ - RESERVE_SZ]
    dec = AES.new(enc_key, AES.MODE_CBC, iv).decrypt(body)
    return dec + b"\x00" * RESERVE_SZ


class PageDecryptor:
    """CBC page decryptor that reuses one AES key schedule.

    ``AES.new`` per page re-runs the key schedule ~130k times for a large
    message database, which measured about 2x slower than reusing an ECB
    cipher and XOR-ing the previous ciphertext block by hand. The result is
    identical CBC decryption; only the setup cost disappears.
    """

    def __init__(self, enc_key: bytes):
        self._ecb = AES.new(enc_key, AES.MODE_ECB)

    def page(self, page: bytes, pgno: int) -> bytes:
        if len(page) < PAGE_SZ:
            page = page + b"\x00" * (PAGE_SZ - len(page))
        iv = page[PAGE_SZ - RESERVE_SZ:PAGE_SZ - RESERVE_SZ + IV_SZ]
        if pgno == 1:
            body = page[SALT_SZ:PAGE_SZ - RESERVE_SZ]
            plain = strxor(self._ecb.decrypt(body), iv + body[:-IV_SZ])
            return SQLITE_HDR + plain + b"\x00" * RESERVE_SZ
        body = page[:PAGE_SZ - RESERVE_SZ]
        plain = strxor(self._ecb.decrypt(body), iv + body[:-IV_SZ])
        return plain + b"\x00" * RESERVE_SZ


def decrypt_file(src: str, dst: str, enc_key: bytes, apply_wal: bool = True, cancel=None,
                 progress=None) -> dict:
    """解密单个库；返回统计信息。

    ``progress`` receives ``(done_bytes, total_bytes)`` per block, so a slow
    700 MB database reports movement instead of freezing at one number until
    it finishes.
    """
    size = os.path.getsize(src)
    total = (size + PAGE_SZ - 1) // PAGE_SZ
    with open(src, "rb") as f:
        page1 = f.read(PAGE_SZ)
    if len(page1) < PAGE_SZ:
        raise DecryptError("文件过小：%s" % src)
    if not verify_enc_key(enc_key, page1):
        raise DecryptError("密钥校验失败（HMAC 不匹配）：%s" % src)

    os.makedirs(os.path.dirname(os.path.abspath(dst)), exist_ok=True)
    engine = PageDecryptor(enc_key)
    # Read/write in multi-page blocks: one syscall per 4 MB instead of per
    # 4 KB page is a measurable win on spinning disks and network drives.
    block = PAGE_SZ * 1024
    with open(src, "rb") as fi, open(dst, "wb") as fo:
        pgno = 1
        done = 0
        while True:
            buf = fi.read(block)
            if not buf:
                break
            if cancel:
                cancel()
            out = []
            for offset in range(0, len(buf), PAGE_SZ):
                page = buf[offset:offset + PAGE_SZ]
                out.append(engine.page(page, pgno))
                pgno += 1
            fo.write(b"".join(out))
            done += len(buf)
            if progress:
                progress(min(done, size), size)

    info = {"src": src, "dst": dst, "pages": total, "wal_frames": 0}
    if apply_wal:
        wal = src + "-wal"
        if os.path.exists(wal) and os.path.getsize(wal) > WAL_HDR_SZ:
            info["wal_frames"] = merge_wal(dst, wal, enc_key,cancel=cancel)
    return info


def merge_wal(db_path: str, wal_path: str, enc_key: bytes, cancel=None) -> int:
    """把加密 WAL 里的增量页解密后写回已解密的库。

    WAL 布局：32 字节文件头（明文）+ N × [24 字节帧头(明文) + 4096 字节加密页]。
    只应用「帧里的 salt 与文件头当前 salt 相同」的帧，避免 checkpoint 后的
    旧世代帧把新页覆盖掉。
    """
    # Locate the last committed frame without retaining the WAL or page copies.
    with open(wal_path, "rb") as wal:
        header = wal.read(WAL_HDR_SZ)
        if len(header) < WAL_HDR_SZ:
            return 0
        magic, _version, page_size = struct.unpack_from(">III", header, 0)
        if magic not in WAL_MAGIC:
            raise DecryptError("WAL 文件头无效，请重试")
        if page_size not in (0, PAGE_SZ):
            raise DecryptError("WAL 页大小不受支持")
        salts = struct.unpack_from(">II", header, 16)
        size = os.fstat(wal.fileno()).st_size
        last_commit = committed_pages = 0
        while wal.tell() + WAL_FRAME_HDR_SZ + PAGE_SZ <= size:
            if cancel:
                cancel()
            frame = wal.read(WAL_FRAME_HDR_SZ)
            pgno, commit = struct.unpack_from(">II", frame, 0)
            wal.seek(PAGE_SZ, os.SEEK_CUR)
            if not pgno:
                break
            if struct.unpack_from(">II", frame, 8) == salts and commit:
                last_commit, committed_pages = wal.tell(), commit
        if not last_commit:
            return 0

        wal.seek(WAL_HDR_SZ)
        applied = 0
        with open(db_path, "r+b") as database:
            while wal.tell() < last_commit:
                if cancel:
                    cancel()
                frame = wal.read(WAL_FRAME_HDR_SZ)
                page = wal.read(PAGE_SZ)
                if len(frame) != WAL_FRAME_HDR_SZ or len(page) != PAGE_SZ:
                    raise DecryptError("WAL 快照不完整，请重试")
                pgno = struct.unpack_from(">I", frame, 0)[0]
                if struct.unpack_from(">II", frame, 8) != salts or pgno > committed_pages:
                    continue
                database.seek((pgno - 1) * PAGE_SZ)
                database.write(decrypt_page(enc_key, page, pgno))
                applied += 1
            database.truncate(committed_pages * PAGE_SZ)
        return applied


# ---------------------------------------------------------------------------
# 批量
# ---------------------------------------------------------------------------
def _snapshot(src: str, tmpdir: str, want_wal: bool = True) -> str:
    """复制一份库快照（含 -wal/-shm）到临时目录，返回新路径。"""
    dst = os.path.join(tmpdir, os.path.basename(src))
    for suf in ("-wal", "-shm"):
        stale = dst + suf
        if os.path.exists(stale):
            os.remove(stale)
    shutil.copy2(src, dst)
    if want_wal:
        for suf in ("-wal", "-shm"):
            s = src + suf
            if os.path.exists(s):
                shutil.copy2(s, dst + suf)
    return dst


def list_encrypted(db_storage: str) -> list[dict]:
    """列出待解密的库（供 UI/CLI 显示进度用）。"""
    out = []
    for root, _dirs, files in os.walk(db_storage):
        for f in files:
            if not f.endswith(".db"):
                continue
            p = os.path.join(root, f)
            try:
                if os.path.getsize(p) >= PAGE_SZ:
                    out.append({"rel": os.path.relpath(p, db_storage), "path": p})
            except OSError:
                continue
    return out


def quick_check(db_path: str) -> bool:
    """判断解密结果是否是一个可用的 SQLite 库。

    注意：FTS5 库（*_fts.db）里含虚拟表，`PRAGMA quick_check` 会直接报
    "SQL logic error"（缺 tokenizer 模块），这是**误报**而不是解密失败。
    这类库退化为「能读出 sqlite_master 即算通过」。
    """
    try:
        con = sqlite3.connect(Path(db_path).resolve().as_uri() + '?mode=ro', uri=True)
    except sqlite3.Error:
        return False
    try:
        try:
            rows = con.execute("PRAGMA quick_check(1)").fetchall()
            return bool(rows) and rows[0][0] == "ok"
        except sqlite3.Error:
            if not os.path.basename(db_path).lower().endswith("_fts.db"):
                return False
            try:
                con.execute("select count(*) from sqlite_master").fetchone()
                return True
            except sqlite3.Error:
                return False
    finally:
        con.close()


def decrypt_all(keys: dict[str, dict], db_storage: str, out_dir: str,
                progress=None, check_retries: int = 3, cancel=None,
                on_bytes=None) -> dict:
    """按 keys.json 的结构批量解密。

    keys: {相对路径: {"enc_key": hex, "salt": hex}}

    大号账号的消息库动辄上百 GB，串行解密要接近一分钟。各库互不依赖，
    因此按库并行；每个库用独立临时子目录，避免同名数据库互相覆盖。
    """
    progress = progress or (lambda m: None)
    # Byte-level channel: the string ``progress`` only reports finished
    # databases, so a single 700 MB database left the UI sitting on one number
    # for seconds while it decrypted.
    on_bytes = on_bytes or (lambda done, total: None)
    results = {"ok": [], "failed": [], "skipped": []}
    os.makedirs(out_dir, exist_ok=True)
    tmpdir = tempfile.mkdtemp(prefix="wx4snap_")
    ordered = sorted(keys.items())
    lock = threading.Lock()
    sizes = {}
    for rel, _info in ordered:
        try:
            sizes[rel] = os.path.getsize(os.path.join(db_storage, rel))
        except OSError:
            sizes[rel] = 0
    total_bytes = sum(sizes.values()) or 1
    written = {}

    def bump(rel, done):
        with lock:
            written[rel] = done
            overall = sum(written.values())
        on_bytes(overall, total_bytes)

    def watcher(rel):
        # Called per 4 MB block from the worker thread doing that database.
        return lambda done, total: bump(rel, done)

    def one(item):
        position, (rel, info) = item
        src = os.path.join(db_storage, rel)
        dst = os.path.join(out_dir, rel)
        if not os.path.exists(src):
            with lock:
                results["skipped"].append((rel, "源文件不存在"))
            progress("[%d/%d] 跳过 %s（源文件不存在）" % (position, len(ordered), rel))
            return
        enc_key = bytes.fromhex(info["enc_key"])
        last_err = None
        # Unique per-database scratch space: two databases can share a basename
        # in different folders, and parallel copies must not collide.
        scratch = os.path.join(tmpdir, "w%03d" % position)
        os.makedirs(scratch, exist_ok=True)
        for attempt in range(1, check_retries + 1):
            try:
                os.makedirs(os.path.dirname(os.path.abspath(dst)), exist_ok=True)
                # Read the original in place first. Copying every database to
                # a temp folder before decrypting doubled the I/O (2.9 GB read
                # + 2.9 GB write, often across drives) and was the dominant
                # cost of connecting. A snapshot is only needed when WeChat is
                # writing pages mid-read, which quick_check catches below.
                source = src if attempt == 1 else _snapshot(src, scratch)
                info2 = decrypt_file(source, dst, enc_key, cancel=cancel,
                                     progress=watcher(rel))
                if quick_check(dst):
                    with lock:
                        results["ok"].append(rel)
                    progress("[%d/%d] %s  完成（%d 页, WAL %d 帧）"
                             % (position, len(ordered), rel, info2["pages"],
                                info2["wal_frames"]))
                    bump(rel, sizes.get(rel, 0))
                    last_err = None
                    break
                last_err = "quick_check 未通过"
            except DecryptError as e:
                last_err = str(e)
                # A live read can catch a half-written WAL frame. That is
                # transient, so fall through to the snapshot retry; a real key
                # mismatch will simply fail again there.
                if attempt == 1:
                    continue
                break
            except OSError as e:
                last_err = "IO 错误：%s" % e
            if attempt < check_retries:
                time.sleep(0.3)      # 微信可能在写页，等一拍再快照
        # Drop this database's snapshot as soon as it is done: holding every
        # snapshot until the job ends would cost gigabytes of temp space.
        shutil.rmtree(scratch, ignore_errors=True)
        if last_err:
            with lock:
                results["failed"].append((rel, last_err))
            progress("[%d/%d] %s 失败：%s" % (position, len(ordered), rel, last_err))

    try:
        if ordered:
            workers = max(1, min(4, len(ordered)))
            with ThreadPoolExecutor(max_workers=workers, thread_name_prefix='wx4-decrypt') as pool:
                list(pool.map(one, list(enumerate(ordered, 1))))
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
    return results
