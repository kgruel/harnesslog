"""Stores a decoder opens itself: SQLite databases and side files read outside the bundle's lines.

Each property draws the shape a real store can take on disk and asserts that
the library reads it, or raises inside ``DecodeError``, and touches nothing else.
"""

from __future__ import annotations

import json
import os
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

import pytest
from conftest import BY_NAME
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from harnesslog import DecodeError, Follower, assemble, open_file
from harnesslog._lift import open_external_db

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


@_SETTINGS
@given(_dir_names)
def test_an_opencode_store_reads_under_any_directory_name_and_creates_no_file(name):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        db = root / name / "opencode.db"
        _opencode_db(db)
        before = _files(root)
        assert assemble(open_file(OPENCODE, db)).conversations == []
        with closing(open_external_db(db)) as conn, pytest.raises(sqlite3.OperationalError, match="readonly"):
            conn.execute("CREATE TABLE t (x)")
        renamed = db.with_name("store.sqlite")
        os.replace(db, renamed)
        assert OPENCODE.claims(renamed)
        assert not OPENCODE.claims(db.with_name("missing.sqlite"))  # read-only: opening it creates nothing
        assert _files(root) == (before - {db.relative_to(root)}) | {renamed.relative_to(root)}


_SQLITE_HEADER = b"SQLite format 3\x00"
_not_quite_sqlite = st.one_of(st.binary(max_size=200), st.binary(max_size=200).map(_SQLITE_HEADER.__add__))


@_SETTINGS
@given(_not_quite_sqlite)
def test_an_opencode_store_that_is_not_a_database_raises_a_decode_error(data):
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "opencode.db"
        db.write_bytes(data)
        # Too short for a page of a database with OpenCode's tables, so it is never one.
        with pytest.raises(DecodeError, match="opencode.db"):
            assemble(open_file(OPENCODE, db))


@pytest.mark.skipif(os.name != "posix" or os.geteuid() == 0, reason="needs a directory this user cannot write")
def test_a_wal_store_in_a_read_only_directory_raises_a_decode_error(tmp_path):
    db = tmp_path / "ro" / "opencode.db"
    _opencode_db(db, wal=True)
    db.parent.chmod(0o555)
    try:
        with pytest.raises(DecodeError, match="opencode.db"):
            assemble(open_file(OPENCODE, db))
    finally:
        db.parent.chmod(0o755)


VSCODE = BY_NAME["vscode"]
ANTIGRAVITY = BY_NAME["antigravity_cli"]

_json = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats(allow_nan=False) | st.text(max_size=10),
    lambda inner: st.lists(inner, max_size=3) | st.dictionaries(st.text(max_size=8), inner, max_size=3),
    max_leaves=6,
)
_VSCODE_SESSION = {
    "version": 3, "sessionId": "x", "creationDate": 1765100000000,
    "requests": [{"requestId": "r1", "timestamp": 1765100000000, "message": {"text": "hi", "parts": []}, "response": []}],
}
_workspace_json = st.one_of(
    st.binary(max_size=40),
    _json.map(json.dumps).map(str.encode),
    st.fixed_dictionaries({"folder": _json}).map(json.dumps).map(str.encode),
)


@_SETTINGS
@given(_workspace_json)
def test_any_vscode_workspace_json_decodes_with_a_string_or_no_workspace(data):
    with tempfile.TemporaryDirectory() as tmp:
        chat = Path(tmp) / "ws" / "abc" / "chatSessions" / "x.json"
        chat.parent.mkdir(parents=True)
        chat.write_text(json.dumps(_VSCODE_SESSION))
        (chat.parent.parent / "workspace.json").write_bytes(data)
        (conversation,) = assemble(open_file(VSCODE, chat)).conversations
        assert conversation.workspace_path is None or isinstance(conversation.workspace_path, str)


#: (line, the record it encodes or None). 30 bytes cannot spell a record, so a binary line is never one.
_history_line = st.one_of(
    st.binary(max_size=30).map(lambda raw: (raw, None)),
    st.fixed_dictionaries({"conversationId": _json | st.just("c1"), "workspace": _json}).map(
        lambda record: (json.dumps(record).encode(), record)
    ),
)


@_SETTINGS
@given(st.lists(_history_line, max_size=5))
def test_any_antigravity_history_costs_only_its_bad_lines(lines):
    """history.jsonl is shared by the root: c1's first good line names its workspace, whatever precedes it (NOW-3)."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "agroot"
        step = root / "brain" / "c1" / ".system_generated" / "logs" / "transcript_full.jsonl"
        step.parent.mkdir(parents=True)
        step.write_bytes(b'{"step_index": 0}\n')
        last = {"conversationId": "c1", "workspace": "/w"}
        raw = [line for line, _ in lines] + [json.dumps(last).encode()]
        (root / "history.jsonl").write_bytes(b"\n".join(raw))
        good = [
            record["workspace"] for _, record in lines
            if record and record["conversationId"] == "c1" and isinstance(record["workspace"], str) and record["workspace"]
        ]
        workspace = open_file(ANTIGRAVITY, step).facts["workspace"]
        assert workspace == [*good, "/w"][0]
        assert Follower(ANTIGRAVITY, step).bundle.facts["workspace"] == workspace


_sqlite_int = st.integers(-(2**63), 2**63 - 1)
_uri = st.sampled_from(["file:///w", "file://[x/y", "file://", "http://h/p", "", "file:///a%20b"])
_workspace_uris = st.one_of(
    st.none(),
    _sqlite_int,
    st.floats(allow_nan=False),
    st.binary(max_size=20),
    st.text(max_size=20),
    _json.map(json.dumps),
    st.lists(_uri | _json, max_size=3).map(json.dumps),
)
_conversation_id = st.one_of(st.none(), _sqlite_int, st.binary(max_size=4), st.sampled_from(["c2", "c3"]))


@_SETTINGS
@given(st.lists(st.tuples(_conversation_id | st.just("c1"), _workspace_uris), max_size=5))
def test_any_antigravity_summaries_give_a_string_or_no_workspace(rows):
    """conversation_summaries.db is shared by the root: a bad row costs that row, not the store (NOW-3)."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "agroot"
        step = root / "brain" / "c1" / ".system_generated" / "logs" / "transcript_full.jsonl"
        step.parent.mkdir(parents=True)
        step.write_bytes(b'{"step_index": 0}\n')
        conn = sqlite3.connect(root / "conversation_summaries.db")
        conn.execute("CREATE TABLE conversation_summaries (conversation_id, workspace_uris)")
        conn.executemany("INSERT INTO conversation_summaries VALUES (?, ?)", [*rows, ("c1", '["file:///w"]')])
        conn.commit()
        conn.close()
        workspace = open_file(ANTIGRAVITY, step).facts["workspace"]
        if all(cid != "c1" for cid, _ in rows):
            assert workspace == "/w"  # the rows before it, for other conversations, cost nothing
        assert workspace is None or isinstance(workspace, str)
        assert Follower(ANTIGRAVITY, step).bundle.facts["workspace"] == workspace
