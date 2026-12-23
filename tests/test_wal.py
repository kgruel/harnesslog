"""``harnesslog._wal`` reads what SQLite would, without SQLite's part in it. SQLite is the judge throughout."""

from __future__ import annotations

import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from contextlib import closing
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from harnesslog import DecodeError, _wal

_SETTINGS = settings(max_examples=40, deadline=None, suppress_health_check=[HealthCheck.too_slow])

_page_sizes = st.sampled_from([512, 1024, 4096, 65536])
_insert = st.tuples(st.just("insert"), st.integers(1, 40), st.integers(0, 3000))
_checkpoint = st.tuples(st.sampled_from(["PASSIVE", "FULL", "RESTART", "TRUNCATE"]), st.just(0), st.just(0))
_touch = st.tuples(st.just("touch"), st.integers(1, 9), st.just(0))
_step = st.one_of(
    _insert,
    _touch,
    _checkpoint,
    st.tuples(st.just("rollback"), st.integers(1, 40), st.integers(0, 3000)),
    st.tuples(st.just("shrink"), st.integers(0, 5), st.just(0)),
)


def _writer(path: Path, page_size: int = 4096) -> sqlite3.Connection:
    conn = sqlite3.connect(path, isolation_level=None)
    conn.execute(f"PRAGMA page_size={page_size}")
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA wal_autocheckpoint=0")
    conn.execute("PRAGMA synchronous=OFF")
    conn.execute("PRAGMA cache_size=5")  # so that a transaction's pages reach the log before it commits
    conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, n INTEGER, body TEXT)")
    return conn


def _apply(conn: sqlite3.Connection, step: tuple[str, int, int]) -> None:
    what, count, size = step
    if what in ("insert", "rollback"):
        conn.execute("BEGIN")
        conn.executemany("INSERT INTO t (n, body) VALUES (?, ?)", [(n, "x" * size) for n in range(count)])
        conn.execute("COMMIT" if what == "insert" else "ROLLBACK")
    elif what == "touch":
        conn.execute("UPDATE t SET n = n + ?", (count,))
    elif what == "shrink":
        conn.execute("DELETE FROM t WHERE id > ?", (count,))
        conn.execute("VACUUM")
    else:
        conn.execute(f"PRAGMA wal_checkpoint({what})")


def _rows(conn: sqlite3.Connection) -> list[tuple]:
    assert [tuple(row) for row in conn.execute("PRAGMA integrity_check")] == [("ok",)]
    if not conn.execute("SELECT 1 FROM sqlite_schema").fetchall():
        return []
    return [tuple(row) for row in conn.execute("SELECT id, n, body FROM t ORDER BY id")]


def _ours(path: Path) -> list[tuple]:
    with closing(_wal.open_image(_wal.committed_image(path))) as conn:
        return _rows(conn)


def _sqlites(path: Path) -> list[tuple]:
    with tempfile.TemporaryDirectory() as tmp:
        for end in ("", "-wal"):
            if (source := path.with_name(path.name + end)).exists():
                shutil.copyfile(source, Path(tmp) / f"copy.db{end}")
        with closing(sqlite3.connect(Path(tmp) / "copy.db")) as conn:
            return _rows(conn)


def _on_disk(folder: Path) -> dict[str, tuple[bytes, int]]:
    return {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in folder.iterdir()}


@_SETTINGS
@given(_page_sizes, st.lists(_step, max_size=8), st.booleans())
def test_the_image_holds_what_sqlite_reads_and_no_file_changes(page_size, steps, mid_transaction):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "s.db"
        with closing(_writer(path, page_size)) as conn:
            for step in steps:
                _apply(conn, step)
                assert _ours(path) == _rows(conn)
            committed = _rows(conn)
            if mid_transaction:
                conn.execute("BEGIN IMMEDIATE")
                conn.executemany("INSERT INTO t (body) VALUES (?)", [("y" * 2000,)] * 60)
            before = _on_disk(Path(tmp))
            assert _ours(path) == committed == _sqlites(path)
            assert _on_disk(Path(tmp)) == before


@_SETTINGS
@given(st.lists(_step, min_size=1, max_size=5), st.data())
def test_a_log_cut_short_or_damaged_counts_as_far_as_sqlite_counts_it(steps, data):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "s.db"
        with closing(_writer(path)) as conn:
            for step in [("insert", 3, 10), *steps, ("insert", 2, 10)]:
                _apply(conn, step)
            copy = Path(tmp) / "copy" / "s.db"
            copy.parent.mkdir()
            shutil.copyfile(path, copy)
            log = bytearray(path.with_name("s.db-wal").read_bytes())
        at = data.draw(st.integers(0, len(log) - 1))
        if data.draw(st.booleans()):
            del log[at:]
        else:
            log[at] ^= data.draw(st.integers(1, 255))
        copy.with_name("s.db-wal").write_bytes(log)
        try:
            theirs = _sqlites(copy)
        except sqlite3.DatabaseError:
            return
        assert _ours(copy) == theirs


@pytest.mark.parametrize("at", range(32 + 24))
def test_each_byte_of_the_logs_and_of_a_frames_header_counts_as_it_does_for_sqlite(at, tmp_path):
    path, copy = tmp_path / "s.db", tmp_path / "copy" / "s.db"
    copy.parent.mkdir()
    with closing(_writer(path)) as conn:
        for step in [("insert", 3, 10), ("TRUNCATE", 0, 0), ("insert", 2, 10), ("touch", 1, 0)]:
            _apply(conn, step)
        shutil.copyfile(path, copy)
        log = bytearray(path.with_name("s.db-wal").read_bytes())
    log[at] ^= 1
    copy.with_name("s.db-wal").write_bytes(log)
    assert _ours(copy) == _sqlites(copy)


_commit = st.one_of(_insert, _touch)
_moves = st.one_of(
    st.lists(_step, min_size=1, max_size=3),
    st.tuples(_commit, _checkpoint),
    st.tuples(_checkpoint, _commit),
    st.tuples(_checkpoint, _commit, _checkpoint),
)
#: More seams than a read that is not tried again has.
_SEAMS = 10


_emptied = ("TRUNCATE", 0, 0)
#: The log at the start of a read: of every commit so far, of the last one, or empty.
_history = st.one_of(
    st.lists(_step, max_size=3),
    st.tuples(_step, st.just(_emptied), _commit),
    st.tuples(_step, _commit, st.just(_emptied)),
)


@settings(_SETTINGS, max_examples=80)
@given(_history, _moves, st.floats(0, 1))
def test_whatever_a_writer_does_during_a_read_the_image_is_one_commit(steps, moves, cut):
    """The writer moves at each seam of the read in turn: before each file is read, and part of the way through it."""
    for seam in range(_SEAMS):
        with tempfile.TemporaryDirectory() as tmp, pytest.MonkeyPatch.context() as patch:
            path = Path(tmp) / "s.db"
            with closing(_writer(path)) as conn:
                for step in [("insert", 9, 900), *steps]:
                    _apply(conn, step)
                states, passed = [_rows(conn)], 0

                def at_a_seam():
                    nonlocal passed
                    for step in moves if passed == seam else ():
                        _apply(conn, step)
                        states.append(_rows(conn))
                    passed += 1

                def in_two_parts(file: Path, size: int = -1) -> bytes:
                    at_a_seam()
                    if not file.exists():
                        return b""
                    with open(file, "rb", buffering=0) as f:
                        first = f.read(size if size >= 0 else int(cut * file.stat().st_size))
                        if size >= 0:
                            return first
                        at_a_seam()
                        return first + f.read()

                patch.setattr(_wal, "_read", in_two_parts)
                patch.setattr(Path, "read_bytes", in_two_parts)
                image = _wal.committed_image(path)
                patch.undo()
                with closing(_wal.open_image(image)) as ours:
                    assert _rows(ours) in states


_BUSY = """
import sqlite3, sys
conn = sqlite3.connect(sys.argv[1], isolation_level=None)
conn.execute("PRAGMA wal_autocheckpoint=20")
print("ready", flush=True)
n = 0
while True:
    n += 1
    conn.execute("BEGIN")
    conn.executemany("INSERT INTO t (n, body) VALUES (?, ?)", [(n, "x" * 900)] * 10)
    conn.execute("DELETE FROM t WHERE n < ?", (n - 20,))
    conn.execute("COMMIT")
"""


def test_a_store_another_process_writes_all_the_while_reads_whole(tmp_path):
    path = tmp_path / "s.db"
    _writer(path).close()
    busy = subprocess.Popen([sys.executable, "-c", _BUSY, str(path)], stdout=subprocess.PIPE)
    try:
        assert busy.stdout is not None and busy.stdout.readline() == b"ready\n"
        seen, until = set(), time.monotonic() + 1.5
        while time.monotonic() < until:
            groups: dict[int, int] = {}
            try:
                rows = _ours(path)
            except DecodeError as e:
                assert "faster than" in str(e)
                continue
            for _, n, _ in rows:
                groups[n] = groups.get(n, 0) + 1
            assert set(groups.values()) <= {10} and len(groups) <= 21
            seen.add(max(groups, default=0))
        assert len(seen) > 3
    finally:
        busy.kill()
        busy.wait()
        busy.stdout.close()
