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
from conftest import BY_NAME, GOLDEN_DIR, ROOT, golden_bundle, golden_cases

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


# --- Public API, discovery, errors, Follower constructor guards --------------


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
    for name in ("aider", "opencode", "vscode"):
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


def test_follower_cursor_from_end_and_delete_signal(tmp_path: Path) -> None:
    """Public Cursor handoff, from_end EOF attach (with partial tail), and delete detection."""
    path = tmp_path / "p" / "s1.jsonl"
    path.parent.mkdir()
    line1 = _jsonl(_claude_user("one"))
    line2 = _jsonl(_claude_user("two"))
    partial_head = b'{"type":"user","sessionId":"s1","uuid":"u-three","timestamp":"2026-12-07T10:00:02Z","message":'
    partial_tail = b'{"role":"user","content":"three"}}\n'
    path.write_bytes(line1 + line2 + partial_head)

    # 1. Attach at EOF: consumes lines 1..2 silently, holds partial line 3, exposes public Cursor
    tail = hl.Follower(CLAUDE, path, from_end=True)
    st = path.stat()
    assert not tail.deleted
    assert tail.cursor == hl.Cursor(
        device=st.st_dev, inode=st.st_ino, offset=len(line1) + len(line2), next_line=3, next_unit=2,
    )
    assert tail.poll() == ([], False)

    # Complete line 3 -> emitted cleanly with original line number 3 and unit 2
    with path.open("ab") as f:
        f.write(partial_tail)
    recs, reset = tail.poll()
    assert not reset and [(at.line, at.unit, at.native) for at, _, _ in recs] == [(3, 2, "u-three")]
    saved = tail.cursor
    assert saved.next_line == 4 and saved.next_unit == 3 and saved.offset == path.stat().st_size

    # 2. Cursor handoff into a fresh Follower: resumes seamlessly on append, resets on truncation
    resumed = hl.Follower(CLAUDE, path, cursor=saved)
    assert resumed.cursor == saved and not resumed.deleted
    line4 = _jsonl(_claude_user("four"))
    with path.open("ab") as f:
        f.write(line4)
    recs4, reset4 = resumed.poll()
    assert not reset4 and [(at.line, at.unit, at.native) for at, _, _ in recs4] == [(4, 3, "u-four")]

    # Truncating to a shorter file after cursor handoff triggers reset and re-emits from line 1
    resumed2 = hl.Follower(CLAUDE, path, cursor=resumed.cursor)
    path.write_bytes(_jsonl(_claude_user("fresh")))
    recs_trunc, reset_trunc = resumed2.poll()
    assert reset_trunc and [(at.line, at.native) for at, rec, _ in recs_trunc if type(rec).__name__ == "PromptRec"] == [(1, "u-fresh")]

    # 3. Delete signal: absent file never seen -> deleted=False; seen file unlinked -> deleted=True
    missing = tmp_path / "p" / "never.jsonl"
    f_missing = hl.Follower(CLAUDE, missing, from_end=True)
    assert f_missing.poll() == ([], False) and not f_missing.deleted and f_missing.cursor == hl.Cursor()

    path.unlink()
    assert resumed2.poll() == ([], False) and resumed2.deleted
    # Recreating path after observed deletion resets cleanly and clears deleted
    path.write_bytes(_jsonl(_claude_user("reborn")))
    recs_reborn, reset_reborn = resumed2.poll()
    assert reset_reborn and not resumed2.deleted
    assert [at.native for at, rec, _ in recs_reborn if type(rec).__name__ == "PromptRec"] == ["u-reborn"]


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


# --- Golden native ids, Claude disagreements/git, Aider quirks ---------------


@pytest.mark.parametrize("name", sorted(STATED_ID))
def test_every_unit_record_carries_the_id_its_line_states(name: str, tmp_path: Path, at_root) -> None:
    stated = 0
    for harness, case in golden_cases():
        if harness != name:
            continue
        for at, _rec, line in hl.records(golden_bundle(name, case, tmp_path)):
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


# --- SideCache, Antigravity tasks/facts/WAL, OpenCode WAL, VSCode lenient ----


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


def test_antigravity_side_dir_tasks_facts_and_wal_reset_follower(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root, path = _ag_transcript(tmp_path)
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

    # Racing iterdir on removed side directory reads as absent
    orig_iterdir = Path.iterdir
    monkeypatch.setattr(Path, "iterdir", lambda self: (_ for _ in ()).throw(FileNotFoundError(self)) if self == tasks else orig_iterdir(self))
    assert hl.read_side(ANTIGRAVITY, path) == {"tasks": None}
    monkeypatch.undo()

    # Live fact change (history.jsonl) + WAL commit in conversation_summaries.db
    root2, path2 = _ag_transcript(tmp_path / "wal")
    writer = _summaries_wal(root2)
    try:
        cache = hl.SideCache()
        f2 = hl.Follower(ANTIGRAVITY, path2, cache=cache)
        f2_first, f2_reset = f2.poll()
        assert f2_first and not f2_reset and f2.bundle.facts["workspace"] is None
        _commit_wal_workspace(writer, root2)
        assert hl.open_file(ANTIGRAVITY, path2, cache=cache).facts["workspace"] == "/repo/from-wal"
        f2_again, f2_reset2 = f2.poll()
        assert f2_reset2 and f2_again == f2_first and f2.bundle.facts["workspace"] == "/repo/from-wal"
        (root2 / "history.jsonl").write_text(json.dumps({"workspace": "/from-history", "conversationId": "conv-1"}) + "\n")
        assert [r for r, _, _ in hl.assemble(hl.open_file(ANTIGRAVITY, path2)).ledger.inputs] == ["primary", "side:tasks", "fact:model", "fact:workspace"]
    finally:
        writer.close()


def test_opencode_wal_change_paths_and_vscode_lenient_reader(tmp_path: Path, at_root) -> None:
    from harnesslog.decoders import opencode, vscode

    db = tmp_path / "opencode.db"
    assert opencode.HARNESS.facts is None and opencode.HARNESS.fact_sources(db) == ()
    assert opencode.change_paths(db) == (db, tmp_path / "opencode.db-wal")
    assert all(h.fact_sources(db) == () for h in HARNESSES if h.facts is None)

    writer = sqlite3.connect(db)
    writer.execute("PRAGMA journal_mode=WAL")
    writer.execute("PRAGMA wal_autocheckpoint=0")
    writer.executescript((ROOT / GOLDEN_DIR / "opencode" / "multi_session" / "setup.sql").read_text())
    try:
        assert Path(f"{db}-wal").stat().st_size > 0
        expected = json.loads((ROOT / GOLDEN_DIR / "opencode" / "multi_session" / "expected.json").read_text())
        assert len(hl.assemble(hl.Bundle(OPENCODE, db)).conversations) == len(expected) > 1
    finally:
        writer.close()

    for case in ("json_format", "jsonl_tool_calls"):
        bundle = golden_bundle("vscode", case, tmp_path)
        assert list(hl.decode(vscode.read_lenient(bundle), vscode.HARNESS.decoder(bundle))) == list(hl.records(bundle))

    torn = tmp_path / "chatSessions" / "torn.jsonl"
    torn.parent.mkdir()
    torn.write_bytes(Path(golden_bundle("vscode", "jsonl_tool_calls", tmp_path).path).read_bytes() + b'{"kind": 1, "k": ["requ')
    live = hl.Bundle(vscode.HARNESS, torn)
    with pytest.raises(hl.AdapterParseError):
        list(hl.records(live))
    out = list(hl.decode(vscode.read_lenient(live), vscode.HARNESS.decoder(live)))
    assert out and any(type(rec).__name__ == "Unknown" for _, rec, _ in out)
