"""Dialect, WAL, SideCache, discovery, and architecture edge tests not subsumed by stateful oracles."""

from __future__ import annotations

import ast
import dataclasses
import json
import sqlite3
from datetime import UTC
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from conftest import BY_NAME, GOLDEN_ROOT, ROOT, golden_cases

import harnesslog as hl
from harnesslog.decoders import HARNESSES

CLAUDE = BY_NAME["claude_code"]
AIDER = BY_NAME["aider"]
OPENCODE = BY_NAME["opencode"]
ANTIGRAVITY = BY_NAME["antigravity_cli"]
PI = BY_NAME["pi_agent"]

AIDER_LOG = b"# aider chat started at 2026-12-07 10:00:00\n\n#### hi\n\nhello\n"
DISPLAY_SYMBOLS = {
    "UsageMeter", "summary", "Summary", "peek_scan", "peek_exchanges", "peek_tail", "peek_read",
    "peek_enrich", "make_peek_hooks", "PeekExchange", "PeekScanResult", "TOOL_HINT_KEYS", "tool_hint",
    "SessionInfo", "FollowEvent", "clean_user_text", "PEEK_GLOB_PATTERNS",
}
STATED_ID = {
    "claude_code": lambda u: u.get("uuid"),
    "codex_cli": lambda u: u["payload"].get("id") if u.get("type") == "response_item" else None,
    "pi_agent": lambda u: u.get("id"),
    "antigravity_cli": lambda u: str(u["step_index"]) if "step_index" in u else None,
    "copilot_cli": lambda u: u.get("id"),
}


def _jsonl(*units: dict) -> bytes:
    return b"".join(json.dumps(u, ensure_ascii=False).encode() + b"\n" for u in units)


def _claude_user(text: str, **extra) -> dict:
    return {"type": "user", "sessionId": "s1", "cwd": str(ROOT), "timestamp": "2026-12-07T10:00:00.000Z",
            "uuid": f"u-{text}", "message": {"role": "user", "content": text}, **extra}


def _ag_step(index: int, step_type: str, **fields) -> dict:
    return {"step_index": index, "source": "MODEL", "type": step_type, "status": "DONE",
            "created_at": f"2026-12-07T10:00:0{index}Z", **fields}


def _ag_transcript(tmp_path: Path) -> tuple[Path, Path]:
    root = tmp_path / "antigravity-cli"
    logs = root / "brain" / "conv-1" / ".system_generated" / "logs"
    logs.mkdir(parents=True)
    path = logs / "transcript_full.jsonl"
    path.write_bytes(_jsonl(_ag_step(0, "USER_INPUT", source="USER_EXPLICIT", content="go")))
    return root, path


def _summaries_wal(root: Path) -> sqlite3.Connection:
    writer = sqlite3.connect(root / "conversation_summaries.db")
    writer.execute("PRAGMA journal_mode=WAL")
    writer.execute("PRAGMA wal_autocheckpoint=0")
    writer.execute("CREATE TABLE conversation_summaries (conversation_id TEXT, workspace_uris TEXT)")
    writer.commit()
    writer.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    return writer


def _commit_wal_workspace(writer: sqlite3.Connection, root: Path) -> None:
    db = root / "conversation_summaries.db"
    before = (db.stat().st_size, db.stat().st_mtime_ns)
    writer.execute("INSERT INTO conversation_summaries VALUES ('conv-1', '[\"file:///repo/from-wal\"]')")
    writer.commit()
    assert (db.stat().st_size, db.stat().st_mtime_ns) == before and Path(f"{db}-wal").stat().st_size > 0


def test_discover_filters_walk_through_claims(tmp_path: Path) -> None:
    mine, other = tmp_path / "mine.jsonl", tmp_path / "other.jsonl"
    h = dataclasses.replace(CLAUDE, discover=lambda _r: iter([mine, other]), claims=lambda p: p == mine)
    assert list(hl.discover(h, [tmp_path])) == [mine]

    sessions = tmp_path / "home" / ".pi" / "agent" / "sessions" / "--proj--"
    sessions.mkdir(parents=True)
    owned = sessions / "2026-12-07T10-00-00-000Z_0a1b.jsonl"
    owned.write_text("{}\n")
    stray = tmp_path / "elsewhere" / "notes.jsonl"
    stray.parent.mkdir()
    stray.write_text("{}\n")
    assert stray in set(PI.discover([tmp_path]))
    assert set(hl.discover(PI, [tmp_path])) == {owned}


def test_public_error_hierarchy_and_follower_constructor_guards(tmp_path: Path) -> None:
    assert issubclass(hl.AdapterParseError, hl.DecodeError)
    assert issubclass(hl.AssemblyError, hl.DecodeError)
    assert issubclass(hl.NotCacheable, hl.DecodeError)
    with pytest.raises(hl.AdapterParseError, match="does not exist"):
        hl.assemble(hl.Bundle(OPENCODE, tmp_path / "opencode.db"))
    with pytest.raises(ValueError, match="zone"):
        hl.Follower(dataclasses.replace(CLAUDE, local_time=True), tmp_path / "s1.jsonl")
    for name in ("aider", "opencode", "pi_roam", "vscode"):
        with pytest.raises(ValueError, match="cannot be followed"):
            hl.Follower(BY_NAME[name], tmp_path / "x")
    with pytest.raises(ValueError, match="since"):
        hl.Follower(CLAUDE, tmp_path / "s1.jsonl", since=0)
    with pytest.raises(ValueError, match="from_end"):
        hl.Follower(CLAUDE, tmp_path / "s1.jsonl", since=2, from_end=True)
    with pytest.raises(ValueError, match="cursor"):
        hl.Follower(CLAUDE, tmp_path / "s1.jsonl", since=2, cursor=hl.Cursor())
    with pytest.raises(ValueError, match="from_end"):
        hl.Follower(CLAUDE, tmp_path / "s1.jsonl", from_end=True, cursor=hl.Cursor())
    with pytest.raises(ValueError, match="device and inode"):
        hl.Follower(CLAUDE, tmp_path / "s1.jsonl", cursor=hl.Cursor(device=1, inode=None))
    with pytest.raises(ValueError, match="invalid cursor"):
        hl.Follower(CLAUDE, tmp_path / "s1.jsonl", cursor=hl.Cursor(offset=-1))
    aider_file = tmp_path / ".aider.chat.history.md"
    aider_file.write_bytes(AIDER_LOG)
    with pytest.raises(ValueError, match="zone"):
        hl.open_file(AIDER, aider_file)


def _session_file(tmp_path: Path, *texts: str) -> Path:
    path = tmp_path / "p" / "s1.jsonl"
    path.parent.mkdir()
    path.write_bytes(_jsonl(*(_claude_user(text) for text in texts)))
    return path


def _caught_up_cursor(path: Path) -> hl.Cursor:
    tail = hl.Follower(CLAUDE, path)
    tail.poll()
    return tail.cursor


def test_from_end_skips_complete_lines_and_holds_a_partial_one(tmp_path: Path) -> None:
    path = _session_file(tmp_path, "one", "two")
    complete = path.stat().st_size
    partial_head = b'{"type":"user","sessionId":"s1","uuid":"u-three","timestamp":"2026-12-07T10:00:02Z","message":'
    partial_tail = b'{"role":"user","content":"three"}}\n'
    with path.open("ab") as f:
        f.write(partial_head)

    tail = hl.Follower(CLAUDE, path, from_end=True)
    st = path.stat()
    assert not tail.deleted
    assert tail.cursor == hl.Cursor(device=st.st_dev, inode=st.st_ino, offset=complete, next_line=3, next_unit=2)
    assert tail.poll() == ([], False)

    with path.open("ab") as f:
        f.write(partial_tail)
    recs, reset = tail.poll()
    assert not reset and [(at.line, at.unit, at.native) for at, _, _ in recs] == [(3, 2, "u-three")]
    cursor = tail.cursor
    assert cursor.next_line == 4 and cursor.next_unit == 3 and cursor.offset == path.stat().st_size


def test_a_handed_off_cursor_resumes_on_append_and_resets_on_truncation(tmp_path: Path) -> None:
    path = _session_file(tmp_path, "one", "two", "three")
    saved = _caught_up_cursor(path)
    resumed = hl.Follower(CLAUDE, path, cursor=saved)
    assert resumed.cursor == saved and not resumed.deleted
    with path.open("ab") as f:
        f.write(_jsonl(_claude_user("four")))
    recs, reset = resumed.poll()
    assert not reset and [(at.line, at.unit, at.native) for at, _, _ in recs] == [(4, 3, "u-four")]

    handed_on = hl.Follower(CLAUDE, path, cursor=resumed.cursor)
    path.write_bytes(_jsonl(_claude_user("fresh")))
    recs, reset = handed_on.poll()
    assert reset and [(at.line, at.native) for at, rec, _ in recs if type(rec).__name__ == "PromptRec"] == [(1, "u-fresh")]


def test_deletion_is_signalled_only_for_a_seen_file_and_recreation_resets(tmp_path: Path) -> None:
    path = _session_file(tmp_path, "one")
    never = hl.Follower(CLAUDE, path.with_name("never.jsonl"), from_end=True)
    assert never.poll() == ([], False) and not never.deleted and never.cursor == hl.Cursor()

    tail = hl.Follower(CLAUDE, path, cursor=_caught_up_cursor(path))
    path.unlink()
    assert tail.poll() == ([], False) and tail.deleted
    path.write_bytes(_jsonl(_claude_user("reborn")))
    recs, reset = tail.poll()
    assert reset and not tail.deleted
    assert [at.native for at, rec, _ in recs if type(rec).__name__ == "PromptRec"] == ["u-reborn"]


def test_display_code_is_not_in_the_library() -> None:
    """AST ratchet: siftd display helpers never enter harnesslog."""
    names: set[str] = set()
    for path in (ROOT / "src" / "harnesslog").rglob("*.py"):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
                names.add(node.name)
        for node in tree.body:
            if isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                names.update(t.id for t in targets if isinstance(t, ast.Name))
    assert not names & DISPLAY_SYMBOLS


@pytest.mark.parametrize("name", sorted(STATED_ID))
def test_every_unit_record_carries_the_id_its_line_states(name: str, golden_bundle) -> None:
    stated = 0
    for harness, case in golden_cases():
        if harness != name:
            continue
        for at, _rec, line in hl.records(golden_bundle(name, case)):
            if at.part != "unit" or line is None or line.data is None:
                continue
            assert at.native == STATED_ID[name](json.loads(line.data)), (case, at)
            stated += at.native is not None
    assert stated > 0


def test_claude_key_disagreements_and_no_live_git_branch() -> None:
    forked = _jsonl(_claude_user("hi", sessionId="s2", agentId="a1"), _claude_user("ok", sessionId="s1", agentId="a1"))
    asm = hl.assemble(hl.Bundle.of(CLAUDE, "p/s1/subagents/agent-a1.jsonl", forked))
    assert asm.key == hl.SessionKey("claude_code", "s1.a1", "s1")
    assert asm.key_disagreements == ["claude_code::s2::agent::a1"]
    assert hl.assemble(hl.Bundle.of(CLAUDE, "p/s1/subagents/agent-a1.jsonl", _jsonl(_claude_user("hi", sessionId="s1", agentId="a1")))).key_disagreements == []
    assert (ROOT / ".git").exists() and hl.assemble(hl.Bundle.of(CLAUDE, "p/s1.jsonl", _jsonl(_claude_user("hi")))).conversations[0].branch is None


def test_aider_timezone_unread_lone_cr_and_erased_lines() -> None:
    ny = hl.Bundle.of(AIDER, "p/.aider.chat.history.md", AIDER_LOG, tz=ZoneInfo("America/New_York"), identity_path="/x")
    assert hl.assemble(ny).conversations[0].started_at == "2026-12-07T15:00:00+00:00"

    unread = hl.assemble(hl.Bundle.of(AIDER, "p/other.md", b"line 1\n\nline 2\n", tz=UTC, identity_path="/x")).ledger
    assert unread.units == 0 and unread.lines == {"unread": 2, "blank": 1}

    cr_data = b"# aider chat started at 2026-12-07 10:00:00\r#### hi\n\nhello\n"
    cr_bundle = hl.Bundle.of(AIDER, "p/.aider.chat.history.md", cr_data, tz=UTC, identity_path="/x")
    firsts = [(at.unit, at.line, at.offset) for at, _, _ in hl.records(cr_bundle) if at.part == "unit" and at.i == 0]
    assert firsts == [(0, 1, 0), (1, 1, 0), (2, 2, len(cr_data.split(b"\n")[0]) + 1)]
    assert hl.assemble(cr_bundle).ledger.lines == {"unit": 2, "continued": 1}

    raw = (b"# aider chat started at 2026-12-07 10:00:00\n\n#### Fix bug\n\nFirst line.\n"
           b"API_KEY=secret\nSecond line.\n\n> Tokens: 1.2k sent, 0.3k received. Cost: $0.01 message, $0.01 session.\n")
    full = hl.Bundle.of(AIDER, "p/.aider.chat.history.md", raw, tz=UTC, identity_path="/p/.aider.chat.history.md")
    erased = hl.Bundle(AIDER, full.path, (*full.lines[:5], hl.Line(6, None, None), *full.lines[6:]),
                       tz=UTC, identity_path="/p/.aider.chat.history.md")
    asm = hl.assemble(erased)
    assert asm.ledger.lines["erased"] == 1 and sum(asm.ledger.lines.values()) == len(erased.lines)
    assert asm.conversations[0].prompts[0].responses[0].content[0].content["text"] == "First line.\nSecond line."
    tok_at = next(at for at, rec, _ in hl.records(erased) if type(rec).__name__ == "UsageRec")
    assert (tok_at.line, tok_at.offset) == (full.lines[8].n, full.lines[8].offset)


def test_side_cache_keyed_by_kind_and_invalidates_on_change(tmp_path: Path) -> None:
    store = tmp_path / "history.jsonl"
    store.write_text("a\n")
    cache, reads = hl.SideCache(), []
    load = lambda p: (reads.append(p), p.read_text())[1]  # noqa: E731
    assert cache.get("t", store, load) == cache.get("t", store, load) == "a\n" and len(reads) == 1
    assert cache.get("size", store, lambda p: p.stat().st_size) == 2
    store.write_text("a\nbb\n")
    assert cache.get("t", store, load) == "a\nbb\n" and len(reads) == 2
    assert hl.SideCache().get("t", store, load) == "a\nbb\n" and len(reads) == 3


def test_a_task_log_appearing_resets_the_follower_with_the_full_output(tmp_path: Path) -> None:
    _, path = _ag_transcript(tmp_path)
    tasks = path.parent.parent / "tasks"
    notice = ('<SYSTEM_MESSAGE>\n[Message] content=Task id "conv-1/task-1" finished with result:\n\n'
              "inline\n\nLog: file:///x/.gemini/antigravity-cli/brain/conv-1/.system_generated/tasks/task-1.log\n</SYSTEM_MESSAGE>")
    path.write_bytes(_jsonl(
        _ag_step(0, "USER_INPUT", source="USER_EXPLICIT", content="<USER_REQUEST>\ngo\n</USER_REQUEST>"),
        _ag_step(1, "PLANNER_RESPONSE", tool_calls=[{"name": "run_command", "args": {}}]),
        _ag_step(2, "RUN_COMMAND", status="RUNNING", content="Tool is running as a background task with task id: conv-1/task-1\n"),
        _ag_step(3, "SYSTEM_MESSAGE", content=notice),
    ))
    follower = hl.Follower(ANTIGRAVITY, path)
    first, _ = follower.poll()
    assert [r.result["output"] for _, r, _ in first if type(r).__name__ == "ToolResultRec"][-1].startswith("inline")
    tasks.mkdir()
    (tasks / "task-1.log").write_text("the full output\n")
    again, reset = follower.poll()
    assert reset and [r.result["output"] for _, r, _ in again if type(r).__name__ == "ToolResultRec"][-1] == "the full output\n"


def test_a_side_dir_removed_mid_listing_reads_as_absent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _, path = _ag_transcript(tmp_path)
    tasks = path.parent.parent / "tasks"
    tasks.mkdir()
    (tasks / "task-1.log").write_text("output\n")
    orig_iterdir = Path.iterdir
    monkeypatch.setattr(Path, "iterdir", lambda self: (_ for _ in ()).throw(FileNotFoundError(self)) if self == tasks else orig_iterdir(self))
    assert hl.read_side(ANTIGRAVITY, path) == {"tasks": None}


def test_a_wal_commit_changes_the_workspace_fact_and_resets_the_follower(tmp_path: Path) -> None:
    root, path = _ag_transcript(tmp_path)
    writer = _summaries_wal(root)
    try:
        cache = hl.SideCache()
        follower = hl.Follower(ANTIGRAVITY, path, cache=cache)
        first, reset = follower.poll()
        assert first and not reset and follower.bundle.facts["workspace"] is None
        _commit_wal_workspace(writer, root)
        assert hl.open_file(ANTIGRAVITY, path, cache=cache).facts["workspace"] == "/repo/from-wal"
        again, reset = follower.poll()
        assert reset and again == first and follower.bundle.facts["workspace"] == "/repo/from-wal"
    finally:
        writer.close()


def test_an_antigravity_ledger_names_its_side_and_fact_inputs(tmp_path: Path) -> None:
    root, path = _ag_transcript(tmp_path)
    (root / "history.jsonl").write_text(json.dumps({"workspace": "/from-history", "conversationId": "conv-1"}) + "\n")
    assert [r for r, _, _ in hl.assemble(hl.open_file(ANTIGRAVITY, path)).ledger.inputs] == ["primary", "side:tasks", "fact:model", "fact:workspace"]


def test_opencode_wal_change_paths_and_vscode_lenient_reader(tmp_path: Path, golden_bundle) -> None:
    from harnesslog.decoders import opencode, vscode

    db = tmp_path / "opencode.db"
    assert opencode.HARNESS.facts is None and opencode.HARNESS.fact_sources(db) == ()
    assert opencode.change_paths(db) == (db, tmp_path / "opencode.db-wal")
    assert all(h.fact_sources(db) == () for h in HARNESSES if h.facts is None)

    writer = sqlite3.connect(db)
    writer.execute("PRAGMA journal_mode=WAL")
    writer.execute("PRAGMA wal_autocheckpoint=0")
    writer.executescript((GOLDEN_ROOT / "opencode" / "multi_session" / "setup.sql").read_text())
    try:
        assert Path(f"{db}-wal").stat().st_size > 0
        expected = json.loads((GOLDEN_ROOT / "opencode" / "multi_session" / "expected.json").read_text())
        assert len(hl.assemble(hl.Bundle(OPENCODE, db)).conversations) == len(expected) > 1
    finally:
        writer.close()

    for case in ("json_format", "jsonl_tool_calls"):
        bundle = golden_bundle("vscode", case)
        assert list(hl.decode(vscode.read_lenient(bundle), vscode.HARNESS.decoder(bundle))) == list(hl.records(bundle))

    torn = tmp_path / "chatSessions" / "torn.jsonl"
    torn.parent.mkdir()
    torn.write_bytes(Path(golden_bundle("vscode", "jsonl_tool_calls").path).read_bytes() + b'{"kind": 1, "k": ["requ')
    live = hl.Bundle(vscode.HARNESS, torn)
    with pytest.raises(hl.AdapterParseError):
        list(hl.records(live))
    out = list(hl.decode(vscode.read_lenient(live), vscode.HARNESS.decoder(live)))
    assert out and any(type(rec).__name__ == "Unknown" for _, rec, _ in out)


# The tables OpenCode's reader reads, by its two layouts: each with the columns and the one row of a session that says
# what it was given to say.
_OC_ROWS = {
    "v1": {
        "session": {"id": "'s'", "directory": "'/{said}'", "parent_id": "NULL", "time_created": "1", "time_updated": "2"},
        "message": {"id": "'m'", "session_id": "'s'", "data": """'{{"role":"assistant","modelID":"{said}"}}'""",
                    "time_created": "1", "time_updated": "2"},
        "part": {"id": "'p'", "message_id": "'m'", "session_id": "'s'", "data": """'{{"type":"text","text":"{said}"}}'""",
                 "time_created": "1", "time_updated": "2"},
    },
    "v2": {
        "session_v2": {"id": "'s'", "directory": "'/{said}'", "parent_id": "NULL", "fork_session_id": "NULL",
                       "time_created": "1", "time_updated": "2"},
        "session_message": {"id": "'m'", "session_id": "'s'", "type": "'assistant'", "seq": "1", "time_created": "1",
                            "time_updated": "2", "data": """'{{"model":{{"id":"{said}"}}}}'"""},
        "session_part": {"message_id": "'m'", "session_id": "'s'", "ordinal": "1", "type": "'text'", "call_id": "NULL",
                         "time_created": "1", "time_updated": "2", "data": """'{{"type":"text","text":"{said}"}}'"""},
    },
}
_COUNTED = "(WITH RECURSIVE r(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM r WHERE x < 1000000) SELECT count(*) FROM r)"


def _oc_program(kind: str, table: str, row: dict[str, str]) -> str:
    """``table`` with its row as something SQLite works out when it is read."""
    first, *others = row
    if kind == "virtual":
        return f"CREATE VIRTUAL TABLE {table} USING fts5({', '.join(row)}); INSERT INTO {table} VALUES ({', '.join(row.values())})"
    if kind == "computed":
        long = {column: f"iif(length(printf('%.*c', 2000000, 'x')) > 1, {value}, 0)" for column, value in row.items()}
        computed = [f"{column} GENERATED ALWAYS AS ({long[column]})" for column in others]
        return f"CREATE TABLE {table} ({', '.join([first, *computed])}); INSERT INTO {table} VALUES ({row[first]})"
    row = {**row, "time_created": _COUNTED} if kind == "counting view" else row
    view = f"CREATE VIEW {table} AS SELECT {', '.join(f'{value} AS {column}' for column, value in row.items())}"
    if kind == "view called a table":  # SQLite goes by the statement alone
        view += "; CREATE TABLE at (x); PRAGMA writable_schema = ON; UPDATE sqlite_schema SET type = 'table', rootpage = "
        view += f"(SELECT rootpage FROM sqlite_schema WHERE name = 'at') WHERE name = '{table}'"
    return view


@pytest.mark.parametrize("kind", ["stored", "view", "counting view", "view called a table", "computed", "virtual"])
@pytest.mark.parametrize(("layout", "table"), [(layout, table) for layout, tables in _OC_ROWS.items() for table in tables])
def test_opencode_reads_rows_that_are_stored_and_runs_no_schema(tmp_path: Path, layout: str, table: str, kind: str) -> None:
    db = tmp_path / "opencode.db"
    writer = sqlite3.connect(db)
    for name, row in _OC_ROWS[layout].items():
        row = {column: value.format(said="planted" if name == table else "stored") for column, value in row.items()}
        if name == table and kind != "stored":
            writer.executescript(_oc_program(kind, name, row))
        else:
            writer.execute(f"CREATE TABLE {name} ({', '.join(row)})")
            writer.execute(f"INSERT INTO {name} VALUES ({', '.join(row.values())})")
    writer.commit()
    writer.close()
    try:
        read = repr(hl.assemble(hl.Bundle(OPENCODE, db)).conversations)
    except hl.AdapterParseError:
        assert kind != "stored"
    else:
        assert ("planted" in read) == (kind == "stored") and ("stored" in read)


@pytest.mark.parametrize("kind", ["view", "virtual"])
def test_opencode_goes_past_what_is_no_table(tmp_path: Path, kind: str) -> None:
    """A view under the name of the newer layout's table does not hide the sessions that are there."""
    db = tmp_path / "opencode.db"
    with sqlite3.connect(db) as writer:
        for name, row in _OC_ROWS["v1"].items():
            writer.execute(f"CREATE TABLE {name} ({', '.join(row)})")
            writer.execute(f"INSERT INTO {name} VALUES ({', '.join(v.format(said='stored') for v in row.values())})")
        said = {column: value.format(said="planted") for column, value in _OC_ROWS["v2"]["session_v2"].items()}
        writer.executescript(_oc_program(kind, "session_v2", said))
    writer.close()
    (conversation,) = hl.assemble(hl.Bundle(OPENCODE, db)).conversations
    assert "stored" in repr(conversation) and "planted" not in repr(conversation)


def _oc_sessions(db: Path, sessions: int, *, index: bool) -> None:
    writer = sqlite3.connect(db)
    for name, row in _OC_ROWS["v1"].items():
        writer.execute(f"CREATE TABLE {name} ({', '.join(row)})")
        whose = "id" if name == "session" else "session_id"
        if index and name != "session":
            writer.execute(f"CREATE INDEX of_{name} ON {name} (session_id)")
        columns = ", ".join(f"'s' || n AS {c}" if c == whose else f"{v.format(said='x' * 80)} AS {c}" for c, v in row.items())
        count = f"WITH RECURSIVE r(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM r WHERE n < {sessions})"
        writer.execute(f"{count} INSERT INTO {name} SELECT {columns} FROM r")
    writer.commit()
    writer.close()


def test_opencode_gives_up_on_a_file_that_costs_more_than_its_size(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """OpenCode's own database takes a small part of what its size allows, with nothing besides. Without its indexes a
    larger one is gone through once a session, and is given up; and so is one whose pages say the same rows for ever."""
    from harnesslog.decoders import opencode

    monkeypatch.setattr(opencode, "_BYTES", 0)
    monkeypatch.setattr(opencode, "_STEPS", 0)
    for index in (True, False):
        db = tmp_path / f"{index}" / "opencode.db"
        db.parent.mkdir()
        _oc_sessions(db, 2000, index=index)
        if index:
            monkeypatch.setattr(opencode, "_STEPS_A_BYTE", 1)
            monkeypatch.setattr(opencode, "_BYTES_A_BYTE", 2)
            assert len(hl.assemble(hl.Bundle(OPENCODE, db)).conversations) == 2000
            monkeypatch.undo()
            monkeypatch.setattr(opencode, "_STEPS", 0)
        else:
            with pytest.raises(hl.AdapterParseError, match="more to read than a file of its size"):
                hl.assemble(hl.Bundle(OPENCODE, db))
    monkeypatch.undo()

    # A page with rows of one session, and above it a page that names it 500 times
    db = tmp_path / "opencode.db"
    _oc_sessions(db, 20, index=False)
    with sqlite3.connect(db) as writer:
        writer.execute("UPDATE message SET session_id = 's1', data = printf('%.*c', 150, 'x')")
        root = writer.execute("SELECT rootpage FROM sqlite_schema WHERE name = 'message'").fetchone()[0]
    writer.close()
    pages = bytearray(db.read_bytes())
    size, count = int.from_bytes(pages[16:18]), int.from_bytes(pages[28:32])
    page = pages[(root - 1) * size : root * size]
    assert page[0] == 13  # all of its rows on one page
    cells = b"".join((count + 1).to_bytes(4) + b"\x01" for _ in range(500))
    start = size - len(cells)
    above = b"\x05\0\0" + (500).to_bytes(2) + start.to_bytes(2) + b"\0" + (count + 1).to_bytes(4)
    above += b"".join((start + 5 * n).to_bytes(2) for n in range(500))
    pages[(root - 1) * size : root * size] = above + bytes(start - len(above)) + cells
    pages[28:32] = (count + 1).to_bytes(4)
    db.write_bytes(pages + page)
    with pytest.raises(hl.AdapterParseError, match="more to read than a file of its size"):
        hl.assemble(hl.Bundle(OPENCODE, db))


def test_a_new_conversation_field_takes_no_positional_slot() -> None:
    """Callers construct ``Conversation`` positionally through ``prompts``; a field added later is keyword-only,
    and declared after the positional ones, so field order is signature order."""
    from harnesslog.tree import Conversation

    fields = dataclasses.fields(Conversation)
    assert [f.name for f in fields if not f.kw_only] == [
        "external_id", "harness", "started_at", "prompts", "workspace_path", "branch", "ended_at", "attributes",
        "superseded_external_ids", "inherited_external_ids", "lineage",
    ]
    assert [f.kw_only for f in fields] == sorted(f.kw_only for f in fields)


def test_a_named_attribute_is_spelled_only_where_it_is_defined() -> None:
    """Each ``*_ATTRIBUTE`` constant of ``tree`` and ``records`` is the one spelling of its key: no other source
    file writes the string, so a decoder that sets the attribute imports the name."""
    import harnesslog.records as records_module
    import harnesslog.tree as tree_module

    names = {
        value: module.__name__
        for module in (tree_module, records_module)
        for name, value in vars(module).items()
        if name.endswith("_ATTRIBUTE")
    }
    assert tree_module.BACKGROUND_TASK_ID_ATTRIBUTE == "background_task_id"
    spelled = {}
    for path in sorted((ROOT / "src" / "harnesslog").rglob("*.py")):
        module = ".".join(path.relative_to(ROOT / "src").with_suffix("").parts)
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Constant) and node.value in names and names[node.value] != module:
                spelled.setdefault(node.value, []).append(f"{module}:{node.lineno}")
    assert spelled == {}


def test_copilot_discovery_reads_copilot_home_when_it_runs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """``$COPILOT_HOME`` set after the decoder is imported still moves the roots, as OpenCode's variables do.
    Its ``session-state`` replaces the home-directory defaults, and roots given to discover replace it."""
    at_home = tmp_path / "home" / ".copilot" / "session-state" / "old" / "events.jsonl"
    moved = tmp_path / "copilot-home" / "session-state" / "abc" / "events.jsonl"
    given = tmp_path / "given" / "session-state" / "xyz" / "events.jsonl"
    for log in (at_home, moved, given):
        log.parent.mkdir(parents=True)
        log.write_bytes(b"")
    copilot = BY_NAME["copilot_cli"]
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("COPILOT_HOME", str(tmp_path / "copilot-home"))
    assert list(hl.discover(copilot)) == [moved]
    assert list(hl.discover(copilot, [tmp_path / "given"])) == [given]
    monkeypatch.delenv("COPILOT_HOME")
    assert list(hl.discover(copilot)) == [at_home]
