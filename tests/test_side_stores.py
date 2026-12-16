"""Stores a decoder opens itself: SQLite databases and side files read outside the bundle's lines.

Each property draws the shape a real store can take on disk and asserts that
the library reads it, or raises inside ``DecodeError``, and touches nothing else.
"""

from __future__ import annotations

import os
import sqlite3
import tempfile
from pathlib import Path

import pytest
from conftest import BY_NAME
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from harnesslog import assemble, open_file

OPENCODE = BY_NAME["opencode"]

_SETTINGS = settings(max_examples=40, deadline=None, suppress_health_check=[HealthCheck.too_slow])

#: Directory names that SQLite's URI syntax gives meaning to (``#``, ``?``, ``%xx``), and plain ones.
_dir_names = st.lists(st.sampled_from(["#", "?", "%", "%41", " ", "a", "b", "=", "&"]), min_size=1, max_size=6).map(
    "".join
).filter(lambda name: name not in {".", ".."})


def _files(root: Path) -> set[Path]:
    return {p.relative_to(root) for p in root.rglob("*")}


def _opencode_db(path: Path, *, wal: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    if wal:
        conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("CREATE TABLE session (id, directory, parent_id, time_created, time_updated)")
    conn.execute("CREATE TABLE message (id, session_id, data, time_created, time_updated)")
    conn.execute("CREATE TABLE part (id, message_id, session_id, data, time_created, time_updated)")
    conn.commit()
    conn.close()


@pytest.mark.xfail(strict=True, reason="NOW-1: the path enters the SQLite URI unescaped")
@_SETTINGS
@given(_dir_names)
def test_an_opencode_store_reads_under_any_directory_name_and_creates_no_file(name):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        db = root / name / "opencode.db"
        _opencode_db(db)
        before = _files(root)
        assert assemble(open_file(OPENCODE, db)).conversations == []
        renamed = db.with_name("store.sqlite")
        os.replace(db, renamed)
        assert OPENCODE.claims(renamed)
        assert _files(root) == (before - {db.relative_to(root)}) | {renamed.relative_to(root)}
