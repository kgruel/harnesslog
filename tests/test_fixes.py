"""One test per fix the review (libreview-harness) and note 05 require.

Each test names the fix and fails without it.
"""

from __future__ import annotations

import ast
import json
import sqlite3
from datetime import UTC, timedelta, timezone, tzinfo
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from conftest import BY_NAME, GOLDEN_DIR, ROOT, golden_bundle, golden_cases

from harnesslog import (
    At,
    Bundle,
    Follower,
    Line,
    NotCacheable,
    SessionKey,
    SideCache,
    assemble,
    cache_key,
    inputs,
    open_file,
    parse_zone,
    records,
    zone,
)
from harnesslog.records import Ignored, PromptRec

CLAUDE = BY_NAME["claude_code"]
AIDER = BY_NAME["aider"]
OPENCODE = BY_NAME["opencode"]
ANTIGRAVITY = BY_NAME["antigravity_cli"]


def jsonl(*units: dict) -> bytes:
    return b"".join(json.dumps(u, ensure_ascii=False).encode() + b"\n" for u in units)


def user(text: str, ts: str = "2026-12-07T10:00:00.000Z", **extra) -> dict:
    return {"type": "user", "sessionId": "s1", "cwd": str(ROOT), "timestamp": ts, "uuid": f"u-{text}",
            "message": {"role": "user", "content": text}, **extra}


# --- Note 05: addresses keep the byte offset ----------------------------------------


def test_an_address_keeps_the_byte_offset_of_its_line(tmp_path):
    """rex-desk joins an event to its raw line on the byte offset; multi-byte text makes it differ from characters."""
    path = tmp_path / "p" / "s1.jsonl"
    path.parent.mkdir()
    data = jsonl(user("héllo wörld ✓"), user("second"))
    path.write_bytes(data)
    out = [(at, line) for at, _rec, line in records(open_file(CLAUDE, path)) if line is not None]
    second = [at for at, line in out if b"second" in line.data][0]
    first_len = len(jsonl(user("héllo wörld ✓")))
    assert first_len != len(jsonl(user("héllo wörld ✓")).decode())  # bytes, not characters
    assert second.offset == first_len and second.line == 2
    assert data[second.offset :].startswith(b'{"type": "user"')


# --- Note 05: records carry the raw line ----------------------------------------------


def test_a_record_carries_the_raw_line_even_when_the_decoder_ignores_the_unit():
    """Consumers handle units the decoder ignores (titles, PR links) from the raw line, without re-reading."""
    pr = {"type": "pr-link", "sessionId": "s1", "url": "https://example.invalid/pr/7", "timestamp": "2026-12-07T10:00:01Z"}
    bundle = Bundle.of(CLAUDE, "p/s1.jsonl", jsonl(user("hi"), pr))
    ignored = [(at, rec, line) for at, rec, line in records(bundle) if isinstance(rec, Ignored)]
    assert len(ignored) == 1
    at, _rec, line = ignored[0]
    assert isinstance(line, Line) and json.loads(line.data)["url"] == "https://example.invalid/pr/7"
    assert (at.line, at.offset) == (line.n, line.offset) == (2, len(jsonl(user("hi"))))


def test_a_record_carries_the_sources_own_id_for_its_unit():
    """Note 05: all four local harnesses state ids in their logs; the address keeps them."""
    bundle = Bundle.of(CLAUDE, "p/s1.jsonl", jsonl(user("hi")))
    (at, rec, _line) = next((a, r, ln) for a, r, ln in records(bundle) if isinstance(r, PromptRec))
    assert at.native == "u-hi"


#: Where each line format states a unit's own id, read here from the raw line.
STATED_ID = {
    "claude_code": lambda unit: unit.get("uuid"),
    "codex_cli": lambda unit: unit["payload"].get("id") if unit.get("type") == "response_item" else None,
    "pi_agent": lambda unit: unit.get("id"),
    "antigravity_cli": lambda unit: str(unit["step_index"]) if "step_index" in unit else None,
    "copilot_cli": lambda unit: unit.get("id"),
}


@pytest.mark.parametrize("name", sorted(STATED_ID))
def test_every_unit_record_carries_the_id_its_line_states(name, tmp_path, at_root):
    """Over every golden of the format: the address's native id is the one the raw line states."""
    stated = 0
    for harness, case in golden_cases():
        if harness != name:
            continue
        for at, _rec, line in records(golden_bundle(name, case, tmp_path)):
            if at.part != "unit" or line is None:
                continue
            unit = json.loads(line.data)
            assert at.native == STATED_ID[name](unit), (case, at)
            stated += at.native is not None
    assert stated > 0


# --- Note 05: the cache key includes the path-derived session key and the timezone name ---


def test_identical_bytes_at_two_paths_have_two_cache_keys(tmp_path):
    """A backup of the projects directory has the same bytes and the same session key, at another path;
    it must not share the live file's cached decode."""
    data = jsonl(user("hi"))
    live, backup = tmp_path / "live" / "p" / "s1.jsonl", tmp_path / "backup" / "p" / "s1.jsonl"
    for path in (live, backup):
        path.parent.mkdir(parents=True)
        path.write_bytes(data)
    a, b = open_file(CLAUDE, live), open_file(CLAUDE, backup)
    assert a.key == b.key and a.lines == b.lines
    assert cache_key(a) != cache_key(b)
    assert cache_key(a) == cache_key(open_file(CLAUDE, live))


def test_the_session_key_enters_the_cache_key():
    """Not only the path: a key rule that changes (a sub-agent's parent, say) must not reuse a cached decode."""
    import dataclasses

    data = jsonl(user("hi"))
    other = dataclasses.replace(CLAUDE, key=lambda p: SessionKey("claude_code", "s1.a1", "s1"))
    a, b = Bundle.of(CLAUDE, "p/s1.jsonl", data), Bundle.of(other, "p/s1.jsonl", data)
    assert a.key != b.key
    assert cache_key(a) != cache_key(b)


AIDER_LOG = b"# aider chat started at 2026-12-07 10:00:00\n\n#### hi\n\nhello\n"


def test_the_timezone_enters_the_cache_key():
    utc = Bundle.of(AIDER, "p/.aider.chat.history.md", AIDER_LOG, tz=UTC, identity_path="/p/.aider.chat.history.md")
    ny = Bundle.of(AIDER, "p/.aider.chat.history.md", AIDER_LOG, tz=ZoneInfo("America/New_York"),
                   identity_path="/p/.aider.chat.history.md")
    assert assemble(utc).conversations[0].started_at != assemble(ny).conversations[0].started_at
    assert cache_key(utc) != cache_key(ny)


def test_the_identity_path_enters_the_cache_key():
    """Aider digests the resolved path into its ids, so two spellings decode differently."""
    one = Bundle.of(AIDER, "p/.aider.chat.history.md", AIDER_LOG, tz=UTC, identity_path="/a/.aider.chat.history.md")
    two = Bundle.of(AIDER, "p/.aider.chat.history.md", AIDER_LOG, tz=UTC, identity_path="/b/.aider.chat.history.md")
    assert assemble(one).conversations[0].external_id != assemble(two).conversations[0].external_id
    assert cache_key(one) != cache_key(two)


def test_a_timezone_without_a_name_is_refused():
    class Anonymous(tzinfo):  # a zone that cannot name itself
        def utcoffset(self, dt):
            return timedelta(0)

        def tzname(self, dt):
            return None

    bundle = Bundle.of(AIDER, "p/.aider.chat.history.md", AIDER_LOG, tz=Anonymous(), identity_path="/p/x")
    with pytest.raises(ValueError, match="cannot name timezone"):
        cache_key(bundle)


@pytest.mark.parametrize("one,two", [
    (timezone(timedelta(hours=5), "CUSTOM"), timezone(timedelta(hours=-5), "CUSTOM")),
    (UTC, timezone(timedelta(hours=3), "UTC")),
])
def test_fixed_offsets_that_share_a_name_have_two_cache_keys(one, two):
    """A datetime.timezone's name is a label; its offset is what converts Aider's local times."""
    a = Bundle.of(AIDER, "p/.aider.chat.history.md", AIDER_LOG, tz=one, identity_path="/p/x")
    b = Bundle.of(AIDER, "p/.aider.chat.history.md", AIDER_LOG, tz=two, identity_path="/p/x")
    assert one.tzname(None) == two.tzname(None)
    assert assemble(a).conversations[0].started_at != assemble(b).conversations[0].started_at
    assert cache_key(a) != cache_key(b)


def test_a_zone_that_only_names_itself_is_refused():
    """A tzinfo other than ZoneInfo or datetime.timezone: its name does not say what it converts to."""
    class Named(tzinfo):
        def utcoffset(self, dt):
            return timedelta(hours=2)

        def tzname(self, dt):
            return "UTC"

    bundle = Bundle.of(AIDER, "p/.aider.chat.history.md", AIDER_LOG, tz=Named(), identity_path="/p/x")
    with pytest.raises(ValueError, match="cannot name timezone"):
        cache_key(bundle)


def test_a_local_time_bundle_without_a_zone_has_no_cache_key():
    """assemble() refuses it, so no key may claim to name its output."""
    with pytest.raises(ValueError, match="timezone"):
        cache_key(Bundle.of(AIDER, "p/.aider.chat.history.md", AIDER_LOG))


def test_a_side_role_and_a_fact_never_share_an_input_name():
    side = Bundle.of(CLAUDE, "p/s1.jsonl", b"", side={"fact:model": b'"gpt-4"'})
    fact = Bundle.of(CLAUDE, "p/s1.jsonl", b"", facts={"model": "gpt-4"})
    assert inputs(side) != inputs(fact)
    assert cache_key(side) != cache_key(fact)


def test_a_file_and_a_bundle_of_its_bytes_share_a_cache_key(tmp_path):
    """An absent side role is absent whether the edge looked for it or the caller left it out."""
    path = tmp_path / "p" / "s1.jsonl"
    path.parent.mkdir()
    path.write_bytes(jsonl(user("hi")))
    read = open_file(CLAUDE, path)
    assert read.side == {"meta": None}
    assert inputs(read) == inputs(Bundle.of(CLAUDE, path, path.read_bytes()))
    assert cache_key(read) == cache_key(Bundle.of(CLAUDE, path, path.read_bytes()))


def test_the_held_tail_enters_neither_the_inputs_nor_the_cache_key():
    """The unterminated last line is not decoded, so it is not an input; once its newline lands, it is."""
    data = jsonl(user("hi"))
    whole = Bundle.of(CLAUDE, "p/s1.jsonl", data)
    held = Bundle.of(CLAUDE, "p/s1.jsonl", data + b'{"type": "user", "mess')
    assert held.held and inputs(held) == inputs(whole) and cache_key(held) == cache_key(whole)
    completed = Bundle.of(CLAUDE, "p/s1.jsonl", data + jsonl(user("more")))
    assert cache_key(completed) != cache_key(whole)


def test_the_versions_and_the_facts_enter_the_cache_key(monkeypatch):
    import dataclasses

    import harnesslog.cachekey

    bundle = Bundle.of(ANTIGRAVITY, "r/brain/c1/.system_generated/logs/transcript_full.jsonl",
                       jsonl(_antigravity_step(0, "USER_INPUT", source="USER_EXPLICIT", content="go")),
                       facts={"model": "m-1", "workspace": "/repo"})
    base = cache_key(bundle)
    assert cache_key(dataclasses.replace(bundle, harness=dataclasses.replace(ANTIGRAVITY, version=2))) != base
    assert cache_key(dataclasses.replace(bundle, facts={"model": "m-2", "workspace": "/repo"})) != base
    monkeypatch.setattr(harnesslog.cachekey, "IR_VERSION", harnesslog.cachekey.IR_VERSION + 1)
    assert cache_key(bundle) != base


def test_a_side_input_enters_the_cache_key(tmp_path):
    path = tmp_path / "p" / "s1" / "subagents" / "agent-a1.jsonl"
    path.parent.mkdir(parents=True)
    path.write_bytes(jsonl(user("hi")))
    before = cache_key(open_file(CLAUDE, path))
    path.with_name("agent-a1.meta.json").write_text(json.dumps({"agentType": "Explore"}))
    assert cache_key(open_file(CLAUDE, path)) != before


def test_a_reader_that_opens_its_own_source_has_no_cache_key(tmp_path):
    with pytest.raises(NotCacheable):
        cache_key(Bundle(OPENCODE, tmp_path / "opencode.db"))


# --- Note 05: keep the source's timestamp digits ---------------------------------------


def test_the_sources_timestamp_digits_are_kept():
    """Not normalized to a UTC instant: an offset and nanosecond digits survive into records and the tree."""
    stamp = "2026-12-07T12:00:00.123456789+02:00"
    bundle = Bundle.of(CLAUDE, "p/s1.jsonl", jsonl(user("hi", ts=stamp)))
    prompt = next(rec for _at, rec, _line in records(bundle) if isinstance(rec, PromptRec))
    assert prompt.at == stamp
    assert assemble(bundle).conversations[0].prompts[0].timestamp == stamp


# --- Note 05: OpenCode and VS Code lift verbatim; WAL-mode files read through a live connection ---


def test_opencode_reads_rows_still_in_the_write_ahead_log(tmp_path):
    """An in-memory snapshot of the main file misses committed rows that are not yet checkpointed."""
    db = tmp_path / "opencode.db"
    writer = sqlite3.connect(db)
    writer.execute("PRAGMA journal_mode=WAL")
    writer.execute("PRAGMA wal_autocheckpoint=0")
    writer.executescript((ROOT / GOLDEN_DIR / "opencode" / "multi_session" / "setup.sql").read_text())
    try:
        assert Path(f"{db}-wal").stat().st_size > 0
        # The design's in-memory snapshot of the main file fails on a WAL-mode file (header bytes 18-19 are 2)...
        main = db.read_bytes()
        snapshot = sqlite3.connect(":memory:")
        snapshot.deserialize(main)
        with pytest.raises(sqlite3.OperationalError):
            snapshot.execute("SELECT name FROM sqlite_schema").fetchall()
        # ...and with the header patched it opens, but every committed row is still in the log.
        patched = sqlite3.connect(":memory:")
        patched.deserialize(main[:18] + b"\x01\x01" + main[20:])
        assert patched.execute("SELECT name FROM sqlite_schema").fetchall() == []
        # The verbatim reader sees every committed row.
        expected = json.loads((ROOT / GOLDEN_DIR / "opencode" / "multi_session" / "expected.json").read_text())
        assert len(assemble(Bundle(OPENCODE, db)).conversations) == len(expected) > 1
    finally:
        writer.close()


# --- Note 05: display code stays in siftd ----------------------------------------------


DISPLAY = {"UsageMeter", "summary", "Summary", "peek_scan", "peek_exchanges", "peek_tail", "peek_read",
           "peek_enrich", "make_peek_hooks", "PeekExchange", "PeekScanResult", "TOOL_HINT_KEYS", "tool_hint",
           "SessionInfo", "FollowEvent", "clean_user_text", "PEEK_GLOB_PATTERNS"}


def test_display_code_is_not_in_the_library():
    """Peek projection, summaries and the usage meter are folds over records; they stay in siftd."""
    src = ROOT / "src" / "harnesslog"
    names = set()
    for path in src.rglob("*.py"):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
                names.add(node.name)
        for node in tree.body:  # module-level constants
            if isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                names.update(t.id for t in targets if isinstance(t, ast.Name))
    assert not names & DISPLAY


# --- Review 4.2: a local-time format needs a named zone; nothing reads the host's ---------


def test_a_local_time_format_refuses_to_decode_without_a_zone(tmp_path):
    with pytest.raises(ValueError, match="timezone"):
        list(records(Bundle.of(AIDER, "p/.aider.chat.history.md", AIDER_LOG)))
    path = tmp_path / ".aider.chat.history.md"
    path.write_bytes(AIDER_LOG)
    with pytest.raises(ValueError, match="zone"):
        open_file(AIDER, path)


def test_the_named_zone_is_the_one_used():
    ny = Bundle.of(AIDER, "p/.aider.chat.history.md", AIDER_LOG, tz=ZoneInfo("America/New_York"), identity_path="/x")
    assert assemble(ny).conversations[0].started_at == "2026-12-07T15:00:00+00:00"


# --- Review 4.4: an unterminated final line is held, not malformed; file and tail agree ---


def test_an_unterminated_final_line_is_held(tmp_path):
    path = tmp_path / "p" / "s1.jsonl"
    path.parent.mkdir()
    path.write_bytes(jsonl(user("hi")) + b'{"type": "user", "sessionId": "s1", "mess')
    assembly = assemble(open_file(CLAUDE, path))
    assert assembly.ledger.lines == {"unit": 1, "held": 1}
    assert not assembly.ledger.reasons  # no Unknown("malformed")
    follower = Follower(CLAUDE, path)
    tail, _reset = follower.poll()
    assert [at.line for at, _rec, _line in tail] == [at.line for at, _rec, _line in records(open_file(CLAUDE, path))
                                                      if at.part == "unit"]
    with path.open("ab") as f:
        f.write(b'age": {"role": "user", "content": "more"}, "timestamp": "2026-12-07T10:00:02Z"}\n')
    more, reset = follower.poll()
    assert not reset and {at.line for at, _rec, _line in more} == {2}


# --- Review 7: conservation per address --------------------------------------------------


def test_lines_no_unit_holds_are_unread_not_continued():
    """Aider reads nothing from a file not named as a history file: its lines are inside no unit."""
    ledger = assemble(Bundle.of(AIDER, "p/other.md", b"line 1\n\nline 2\n", tz=UTC, identity_path="/x")).ledger
    assert ledger.units == 0
    assert ledger.lines == {"unread": 2, "blank": 1}
    named = assemble(Bundle.of(AIDER, "p/.aider.chat.history.md", AIDER_LOG, tz=UTC, identity_path="/x")).ledger
    assert "unread" not in named.lines and named.lines["continued"] == 1


def test_a_lone_carriage_return_in_an_aider_line_starts_a_unit_inside_it():
    """siftd reads Aider's history as text, where a lone CR ends a line; the lift keeps that reading.

    So one line of bytes can start two units. Both carry that line's address (the
    line they start in) and their own unit ordinal, and every line is still
    accounted for once. This is the one way a line starts two units.
    """
    data = b"# aider chat started at 2026-12-07 10:00:00\r#### hi\n\nhello\n"
    bundle = Bundle.of(AIDER, "p/.aider.chat.history.md", data, tz=UTC, identity_path="/x")
    firsts = [(at.unit, at.line, at.offset) for at, _rec, _line in records(bundle) if at.part == "unit" and at.i == 0]
    assert firsts == [(0, 1, 0), (1, 1, 0), (2, 2, len(data.split(b"\n")[0]) + 1)]
    ledger = assemble(bundle).ledger
    assert ledger.units == 3 and ledger.lines == {"unit": 2, "continued": 1}
    assert sum(ledger.lines.values()) == len(bundle.lines)


# --- Review 4.7: side inputs that change while live reset the follower ----------------------


def test_a_sidecar_written_after_the_log_began_resets_the_follower(tmp_path):
    path = tmp_path / "p" / "s1" / "subagents" / "agent-a1.jsonl"
    path.parent.mkdir(parents=True)
    path.write_bytes(jsonl(user("hi", agentId="a1")))
    follower = Follower(CLAUDE, path)
    first, reset = follower.poll()
    assert first and not reset
    assert follower.poll() == ([], False)
    path.with_name("agent-a1.meta.json").write_text(json.dumps({"agentType": "Explore"}))
    again, reset = follower.poll()
    assert reset and again == first
    assert follower.bundle.side["meta"] == b'{"agentType": "Explore"}'


def _antigravity_step(index: int, step_type: str, **fields) -> dict:
    return {"step_index": index, "source": "MODEL", "type": step_type, "status": "DONE",
            "created_at": f"2026-12-07T10:00:0{index}Z", **fields}


def test_a_task_log_completed_after_its_notice_resets_the_follower(tmp_path):
    root = tmp_path / "antigravity-cli"
    logs = root / "brain" / "conv-1" / ".system_generated" / "logs"
    logs.mkdir(parents=True)
    path = logs / "transcript_full.jsonl"
    tasks = logs.parent / "tasks"
    notice = ('<SYSTEM_MESSAGE>\n[Message] content=Task id "conv-1/task-1" finished with result:\n\n'
              "inline\n\nLog: file:///home/someone/.gemini/antigravity-cli/brain/conv-1/.system_generated/tasks/"
              "task-1.log\n</SYSTEM_MESSAGE>")
    path.write_bytes(jsonl(
        _antigravity_step(0, "USER_INPUT", source="USER_EXPLICIT", content="<USER_REQUEST>\ngo\n</USER_REQUEST>"),
        _antigravity_step(1, "PLANNER_RESPONSE", tool_calls=[{"name": "run_command", "args": {}}]),
        _antigravity_step(2, "RUN_COMMAND", status="RUNNING",
                          content="Tool is running as a background task with task id: conv-1/task-1\n"),
        _antigravity_step(3, "SYSTEM_MESSAGE", content=notice),
    ))

    def output(recs):
        return [r.result["output"] for _a, r, _l in recs if type(r).__name__ == "ToolResultRec"]

    follower = Follower(ANTIGRAVITY, path)
    first, _ = follower.poll()
    assert output(first)[-1].startswith("inline")
    tasks.mkdir()
    (tasks / "task-1.log").write_text("the full output\n")
    again, reset = follower.poll()
    assert reset and output(again)[-1] == "the full output\n"


def _antigravity_transcript(tmp_path: Path) -> tuple[Path, Path]:
    """An Antigravity root holding one conversation's transcript: (root, transcript)."""
    root = tmp_path / "antigravity-cli"
    logs = root / "brain" / "conv-1" / ".system_generated" / "logs"
    logs.mkdir(parents=True)
    path = logs / "transcript_full.jsonl"
    path.write_bytes(jsonl(_antigravity_step(0, "USER_INPUT", source="USER_EXPLICIT", content="go")))
    return root, path


def test_a_fact_that_changes_while_live_resets_the_follower(tmp_path):
    """The workspace is a fact read from the root's history.jsonl, which is written after the transcript."""
    root, path = _antigravity_transcript(tmp_path)
    follower = Follower(ANTIGRAVITY, path)
    first, reset = follower.poll()
    assert first and not reset and follower.bundle.facts["workspace"] is None
    assert follower.poll() == ([], False)
    (root / "history.jsonl").write_text(json.dumps({"workspace": "/repo", "conversationId": "conv-1"}) + "\n")
    again, reset = follower.poll()
    assert reset and again == first
    assert follower.bundle.facts["workspace"] == "/repo"


def _summaries_in_wal_mode(root: Path) -> sqlite3.Connection:
    """conversation_summaries.db in WAL mode with checkpoints off, its (empty) table in the main file."""
    writer = sqlite3.connect(root / "conversation_summaries.db")
    writer.execute("PRAGMA journal_mode=WAL")
    writer.execute("PRAGMA wal_autocheckpoint=0")
    writer.execute("CREATE TABLE conversation_summaries (conversation_id TEXT, workspace_uris TEXT)")
    writer.commit()
    writer.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    return writer


def _commit_workspace(writer: sqlite3.Connection, root: Path) -> None:
    """Commit conv-1's workspace; the row stays in the write-ahead log and the main file does not change."""
    db = root / "conversation_summaries.db"
    before = (db.stat().st_size, db.stat().st_mtime_ns)
    writer.execute("INSERT INTO conversation_summaries VALUES ('conv-1', '[\"file:///repo/from-wal\"]')")
    writer.commit()
    assert (db.stat().st_size, db.stat().st_mtime_ns) == before
    assert Path(f"{db}-wal").stat().st_size > 0


def test_the_side_cache_sees_a_commit_still_in_the_write_ahead_log(tmp_path):
    root, path = _antigravity_transcript(tmp_path)
    writer = _summaries_in_wal_mode(root)
    try:
        cache = SideCache()
        assert open_file(ANTIGRAVITY, path, cache=cache).facts["workspace"] is None
        _commit_workspace(writer, root)
        assert open_file(ANTIGRAVITY, path).facts["workspace"] == "/repo/from-wal"  # a fresh read sees it
        assert open_file(ANTIGRAVITY, path, cache=cache).facts["workspace"] == "/repo/from-wal"
    finally:
        writer.close()


def test_a_commit_still_in_the_write_ahead_log_resets_the_follower(tmp_path):
    root, path = _antigravity_transcript(tmp_path)
    writer = _summaries_in_wal_mode(root)
    try:
        follower = Follower(ANTIGRAVITY, path, cache=SideCache())
        first, _ = follower.poll()
        assert follower.bundle.facts["workspace"] is None
        _commit_workspace(writer, root)
        again, reset = follower.poll()
        assert reset and again == first
        assert follower.bundle.facts["workspace"] == "/repo/from-wal"
    finally:
        writer.close()


# --- Review 4.8: shared side stores are cached by the caller, and re-read when they change ---


def test_the_side_cache_is_the_callers_and_sees_changes(tmp_path):
    store = tmp_path / "history.jsonl"
    store.write_text("a\n")
    cache, reads = SideCache(), []

    def load(p):
        reads.append(p)
        return p.read_text()

    assert cache.get("t", store, load) == cache.get("t", store, load) == "a\n"
    assert len(reads) == 1
    store.write_text("a\nbb\n")
    assert cache.get("t", store, load) == "a\nbb\n" and len(reads) == 2
    assert SideCache().get("t", store, load) and len(reads) == 3  # another cache, another read


def test_one_store_read_two_ways_is_cached_twice(tmp_path):
    """The kind names the parse: a second parse of the same file is not handed the first's value."""
    store = tmp_path / "history.jsonl"
    store.write_text("a\nbb\n")
    cache = SideCache()
    assert cache.get("lines", store, lambda p: p.read_text().splitlines()) == ["a", "bb"]
    assert cache.get("size", store, lambda p: p.stat().st_size) == 5
    assert cache.get("lines", store, lambda p: []) == ["a", "bb"]  # still cached under its own kind


# --- Review 4.9: raw side roles are declared by path; facts by an extractor ---------------


def test_raw_roles_and_facts_are_both_named_in_the_ledger(tmp_path):
    root = tmp_path / "antigravity-cli"
    logs = root / "brain" / "conv-1" / ".system_generated" / "logs"
    logs.mkdir(parents=True)
    path = logs / "transcript_full.jsonl"
    path.write_bytes(jsonl(_antigravity_step(0, "USER_INPUT", source="USER_EXPLICIT", content="go")))
    (root / "history.jsonl").write_text(json.dumps({"workspace": "/repo", "conversationId": "conv-1"}) + "\n")
    assert ANTIGRAVITY.side_inputs(path) == {"tasks": logs.parent / "tasks"}
    bundle = open_file(ANTIGRAVITY, path)
    assert bundle.facts == {"model": None, "workspace": "/repo"}
    roles = [role for role, _sha, _size in assemble(bundle).ledger.inputs]
    assert roles == ["primary", "side:tasks", "fact:model", "fact:workspace"]


# --- Review 4.12: one Line type: 1-based, newline included, offsets in bytes ---------------


def test_lines_are_one_based_and_keep_their_newline():
    bundle = Bundle.of(CLAUDE, "s.jsonl", b"a\r\nbb\n\nc")
    assert bundle.lines == (Line(1, 0, b"a\r\n"), Line(2, 3, b"bb\n"), Line(3, 6, b"\n"))
    assert bundle.held == b"c"
    assert b"".join(line.data for line in bundle.lines) + bundle.held == b"a\r\nbb\n\nc"


# --- Review 3: Harness.parent dissolves into SessionKey.parent ------------------------------


@pytest.mark.parametrize("path,key", [
    ("proj/0a1b.jsonl", SessionKey("claude_code", "0a1b")),
    ("proj/0a1b/subagents/agent-a77.jsonl", SessionKey("claude_code", "0a1b.a77", "0a1b")),
    ("proj/0a1b/subagents/nested/agent-a77.jsonl", SessionKey("claude_code", "0a1b.a77", "0a1b")),
    # a directory named subagents further up is not the session's
    ("/home/me/subagents/proj/sess-1/subagents/agent-a99.jsonl", SessionKey("claude_code", "sess-1.a99", "sess-1")),
    ("/home/me/subagents/proj/sess-1/subagents/workflows/wf_1/agent-a9.jsonl",
     SessionKey("claude_code", "sess-1.a9", "sess-1")),
    # the root names no session: the log is keyed by its own name
    ("/subagents/agent-a1.jsonl", SessionKey("claude_code", "agent-a1")),
    ("subagents/agent-a1.jsonl", SessionKey("claude_code", "agent-a1")),
])
def test_the_session_key_comes_from_the_path(path, key):
    assert CLAUDE.key(Path(path)) == key


def test_a_stated_id_that_disagrees_with_the_path_is_surfaced_and_the_key_stays_the_paths():
    """Design §9.4 as the review keeps it: a forked sub-agent's records first state another session."""
    forked = jsonl(user("hi", sessionId="s2", agentId="a1"), user("there", sessionId="s1", agentId="a1"))
    assembly = assemble(Bundle.of(CLAUDE, "p/s1/subagents/agent-a1.jsonl", forked))
    assert assembly.key == SessionKey("claude_code", "s1.a1", "s1")
    assert assembly.key_disagreements == ["claude_code::s2::agent::a1"]
    agrees = jsonl(user("hi", sessionId="s1", agentId="a1"))
    assert assemble(Bundle.of(CLAUDE, "p/s1/subagents/agent-a1.jsonl", agrees)).key_disagreements == []


def test_a_copilot_path_with_no_session_directory_has_no_key():
    copilot = BY_NAME["copilot_cli"]
    assert copilot.key(Path("session-state/0a1b/events.jsonl")) == SessionKey("copilot_cli", "0a1b")
    assert copilot.key(Path("events.jsonl")) is None


def test_codex_and_pi_keys_are_the_session_uuid_in_the_file_name():
    sid = "01a1cbc9-f673-7230-9560-a382b5562a00"
    assert BY_NAME["codex_cli"].key(Path(f"2026/11/11/rollout-2026-11-11T12-06-13-{sid}.jsonl")).sid == sid
    assert BY_NAME["pi_agent"].key(Path(f"--home--/2026-11-09T20-44-48-927Z_{sid}.jsonl")).sid == sid


# --- Decoding never runs git (siftd's live branch fallback stays in siftd) -------------------


def test_decoding_never_asks_git_for_a_branch():
    """The cwd is this repository, a git worktree: siftd's fallback would have named its branch."""
    assert (ROOT / ".git").exists()
    bundle = Bundle.of(CLAUDE, "p/s1.jsonl", jsonl(user("hi")))
    assert assemble(bundle).conversations[0].branch is None


def test_an_address_is_a_value():
    at = At("unit", 0, 1, 0, 0, "u1")
    assert {at: 1}[At("unit", 0, 1, 0, 0, "u1")] == 1


# --- First-class erased lines and public zone / parse_zone ----------------------------------


def test_erased_jsonl_lines_are_skipped_accounted_and_never_collide_in_cache_key():
    """Line(n, None, None) is skipped by jsonl_units, counted under Ledger.lines['erased'],
    keeps surviving lines' original n and offset, and never collides in cache_key with
    shorter files, genuine blank lines, or other erased positions."""
    u1, u2, u3 = user("first"), user("secret"), user("third")
    raw = [jsonl(u1), jsonl(u2), jsonl(u3)]
    full = Bundle.of(CLAUDE, "p/s1.jsonl", b"".join(raw))

    erased_line2 = Bundle(
        CLAUDE,
        full.path,
        (full.lines[0], Line(2, None, None), full.lines[2]),
    )
    shorter = Bundle.of(CLAUDE, "p/s1.jsonl", raw[0] + raw[2])
    blank = Bundle.of(CLAUDE, "p/s1.jsonl", raw[0] + b"\n" + raw[2])
    erased_line3 = Bundle(
        CLAUDE,
        full.path,
        (full.lines[0], Line(2, full.lines[1].offset, raw[2]), Line(3, None, None)),
    )

    asm = assemble(erased_line2)
    assert asm.ledger.lines == {"unit": 2, "erased": 1}
    assert sum(asm.ledger.lines.values()) == len(erased_line2.lines)
    assert [p.content[0].content["text"] for p in asm.conversations[0].prompts] == ["first", "third"]

    # Surviving line 3 keeps its original line number and byte offset even though At.unit shifted.
    recs = [(at.unit, at.line, at.offset, line) for at, rec, line in records(erased_line2) if isinstance(rec, PromptRec)]
    assert [(u, ln, off) for u, ln, off, _ in recs] == [(0, 1, 0), (1, 3, len(raw[0]) + len(raw[1]))]
    assert recs[1][3] == full.lines[2]

    # inputs() records erased line numbers only when lines are erased.
    assert [r for r, _, _ in inputs(full)] == ["primary", "side:meta"]
    erased_inputs = dict((r, (sha, sz)) for r, sha, sz in inputs(erased_line2))
    assert erased_inputs["erased"][1] == 1
    assert erased_inputs["primary"] == dict((r, (sha, sz)) for r, sha, sz in inputs(shorter))["primary"]

    # Erased iff data is None (offset may still be present on an erased tombstone).
    erased_with_offset = Bundle(
        CLAUDE,
        full.path,
        (full.lines[0], Line(2, full.lines[1].offset, None), full.lines[2]),
    )
    assert assemble(erased_with_offset).ledger.lines == {"unit": 2, "erased": 1}
    assert cache_key(erased_with_offset) == cache_key(erased_line2)

    # cache_key never collides with original, shorter file, blank-line file, or different erased position.
    keys = {
        "full": cache_key(full),
        "erased_line2": cache_key(erased_line2),
        "shorter": cache_key(shorter),
        "blank": cache_key(blank),
        "erased_line3": cache_key(erased_line3),
    }
    assert len(set(keys.values())) == len(keys), keys


def test_all_erased_lines_differ_from_empty_and_blank_bundles():
    empty = Bundle.of(CLAUDE, "p/s1.jsonl", b"")
    blanks = Bundle.of(CLAUDE, "p/s1.jsonl", b"\n\n")
    all_erased = Bundle(CLAUDE, empty.path, (Line(1, None, None), Line(2, None, None)))

    asm = assemble(all_erased)
    assert asm.conversations == []
    assert asm.ledger.lines == {"erased": 2}
    assert len({cache_key(empty), cache_key(blanks), cache_key(all_erased)}) == 3


def test_erased_lines_in_aider_keep_surviving_addresses_and_ledger_balance():
    raw = (
        b"# aider chat started at 2026-12-07 10:00:00\n"
        b"\n"
        b"#### Fix bug\n"
        b"\n"
        b"First line.\n"
        b"API_KEY=secret\n"
        b"Second line.\n"
        b"\n"
        b"> Tokens: 1.2k sent, 0.3k received. Cost: $0.01 message, $0.01 session.\n"
    )
    full = Bundle.of(AIDER, "p/.aider.chat.history.md", raw, tz=UTC, identity_path="/p/.aider.chat.history.md")
    assert full.lines[5].data == b"API_KEY=secret\n"
    erased = Bundle(
        AIDER,
        full.path,
        (*full.lines[:5], Line(6, None, None), *full.lines[6:]),
        tz=UTC,
        identity_path="/p/.aider.chat.history.md",
    )

    asm = assemble(erased)
    assert asm.ledger.lines["erased"] == 1
    assert sum(asm.ledger.lines.values()) == len(erased.lines)
    reply = asm.conversations[0].prompts[0].responses[0].content[0].content["text"]
    assert reply == "First line.\nSecond line."

    # The tokens line (line 9) keeps its true original line number and byte offset.
    token_at = next(at for at, rec, _ in records(erased) if type(rec).__name__ == "UsageRec")
    assert (token_at.line, token_at.offset) == (full.lines[8].n, full.lines[8].offset)

    # Does not collide with shorter or blank-line Aider logs.
    shorter = Bundle.of(
        AIDER,
        full.path,
        raw.replace(b"API_KEY=secret\n", b""),
        tz=UTC,
        identity_path="/p/.aider.chat.history.md",
    )
    blank = Bundle.of(
        AIDER,
        full.path,
        raw.replace(b"API_KEY=secret\n", b"\n"),
        tz=UTC,
        identity_path="/p/.aider.chat.history.md",
    )
    assert len({cache_key(full), cache_key(erased), cache_key(shorter), cache_key(blank)}) == 4


@pytest.mark.parametrize("tz", [
    None,
    UTC,
    ZoneInfo("UTC"),
    ZoneInfo("America/Chicago"),
    ZoneInfo("Asia/Kolkata"),
    timezone(timedelta(0)),
    timezone(timedelta(hours=-5, minutes=-30)),
    timezone(timedelta(hours=14)),
    timezone(timedelta(microseconds=123456)),
    timezone(-timedelta(hours=23, minutes=59, seconds=59, microseconds=999999)),
])
def test_zone_and_parse_zone_round_trip(tz):
    encoded = zone(tz)
    decoded = parse_zone(encoded)
    assert zone(decoded) == encoded
    if isinstance(tz, ZoneInfo):
        assert isinstance(decoded, ZoneInfo) and decoded.key == tz.key
    elif isinstance(tz, timezone):
        assert isinstance(decoded, timezone) and decoded.utcoffset(None) == tz.utcoffset(None)
    else:
        assert decoded is None


@pytest.mark.parametrize("bad", [
    "",
    "UTC",
    0,
    {},
    [],
    ["iana"],
    ["iana", "UTC", "extra"],
    ("iana", "UTC"),
    ["unknown", "UTC"],
    ["iana", 123],
    ["iana", ""],
    ["iana", "Not/A_Real_Zone"],
    ["iana", "../etc/passwd"],
    ["offset", True],
    ["offset", False],
    ["offset", 0.0],
    ["offset", "0"],
    ["offset", None],
    ["offset", 86_400 * 1_000_000],
    ["offset", -86_400 * 1_000_000],
    ["offset", 10**30],
])
def test_parse_zone_rejects_invalid_values(bad):
    with pytest.raises(ValueError):
        parse_zone(bad)
