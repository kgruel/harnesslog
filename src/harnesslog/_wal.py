"""The committed state of a WAL-mode SQLite database, read as bytes.

SQLite can only read such a database by taking part in it: a read-only
connection creates the ``-wal`` and ``-shm`` files where they are absent, and
holds a read lock that keeps a checkpoint waiting. Here the files are only
read. :func:`committed_image` lays the committed frames of the log over the
database file, which is what SQLite does when it reads a page, and gives the
result as one image that needs no log. :func:`open_image` opens it in memory.

The file format is SQLite's own and frozen: https://sqlite.org/walformat.html.
"""

from __future__ import annotations

import sqlite3
import struct
from pathlib import Path

from harnesslog._lift import AdapterParseError

_WAL_HEADER = 32
_FRAME_HEADER = 24
_MAGIC = {0x377F0682: "<", 0x377F0683: ">"}
_PAGE_SIZES = frozenset(1 << n for n in range(9, 17))
_ATTEMPTS = 20


def committed_image(path: Path) -> bytearray:
    """The database at ``path`` as its last commit left it, as one image in rollback mode.

    A writer may be at work. A checkpoint copies pages of the log into the
    database file, so a page may be torn there; it is then in the log, which is
    read after the database and laid over it. That holds while the log is the
    same log throughout, which its header says: a writer that starts the log
    over writes new salts. Without a log the database changes only when one came
    and went, which leaves no trace but the change itself, not even a later
    modification time when all was over within a tick of the clock. So the file
    is read twice then: a checkpoint writes pages in order, so a torn first
    reading cannot come out the same again. Whatever does not hold is read anew.
    """
    log = path.with_name(path.name + "-wal")
    try:
        for _ in range(_ATTEMPTS):
            header = _read(log, _WAL_HEADER)
            image = bytearray(path.read_bytes())
            frames = _read(log)
            if header == frames[:_WAL_HEADER] == _read(log, _WAL_HEADER) and (header or image == path.read_bytes()):
                return _overlay(image, frames)
    except OSError as e:
        raise AdapterParseError(f"SQLite source {path} could not be read: {e}") from e
    raise AdapterParseError(f"SQLite source {path} was written faster than it could be read")


def open_image(image: bytearray) -> sqlite3.Connection:
    """A connection in memory to ``image``. Raises ``sqlite3.Error`` for one that is no database."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    try:
        conn.deserialize(image)
    except BaseException:
        conn.close()
        raise
    return conn


def _read(log: Path, size: int = -1) -> bytes:
    """The log's first ``size`` bytes, or all. A log that is not there is empty."""
    try:
        with open(log, "rb") as f:
            return f.read(size)
    except FileNotFoundError:
        return b""


def _overlay(image: bytearray, frames: bytes) -> bytearray:
    pages, size, page_size = _committed_pages(frames)
    if size:
        length = size * page_size
        del image[length:]
        image.extend(bytes(length - len(image)))
        for number, start in pages.items():
            if number <= size:
                image[(number - 1) * page_size:number * page_size] = frames[start:start + page_size]
    if image[18:20] == b"\x02\x02":  # a database in memory has no log, and SQLite refuses to open one that says it has
        image[18:20] = b"\x01\x01"
    return image


def _committed_pages(frames: bytes) -> tuple[dict[int, int], int, int]:
    """Each page's newest committed frame (page number to the offset of its content), and the pages of the database then.

    A frame counts when its salts are the header's and its running checksum
    holds, and only up to the last frame that ends a transaction. What follows
    is a commit in flight, or left from before the log was started over.
    """
    if len(frames) < _WAL_HEADER:
        return {}, 0, 0
    magic, _format, page_size, _sequence = struct.unpack_from(">4I", frames)
    order = _MAGIC.get(magic)
    if order is None or page_size not in _PAGE_SIZES or _checksum(order, frames[:24], (0, 0)) != struct.unpack_from(">2I", frames, 24):
        return {}, 0, 0
    salts, running = frames[16:24], struct.unpack_from(">2I", frames, 24)
    committed: dict[int, int] = {}
    pending: dict[int, int] = {}
    size = 0
    for at in range(_WAL_HEADER, len(frames) - _FRAME_HEADER - page_size + 1, _FRAME_HEADER + page_size):
        start = at + _FRAME_HEADER
        number, ends_with = struct.unpack_from(">2I", frames, at)
        running = _checksum(order, frames[at:at + 8] + frames[start:start + page_size], running)
        if number == 0 or frames[at + 8:at + 16] != salts or running != struct.unpack_from(">2I", frames, at + 16):
            break
        pending[number] = start
        if ends_with:
            committed.update(pending)
            pending.clear()
            size = ends_with
    return committed, size, page_size


def _checksum(order: str, data: bytes, seed: tuple[int, ...]) -> tuple[int, int]:
    a, b = seed
    words = struct.unpack(f"{order}{len(data) // 4}I", data)
    for x, y in zip(words[::2], words[1::2], strict=True):
        a = (a + x + b) & 0xFFFFFFFF
        b = (b + y + a) & 0xFFFFFFFF
    return a, b
