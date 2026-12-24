"""Pi Roam's sessions: what the decoder promises of any store, starting from the four recorded ones."""

from __future__ import annotations

import copy
import json
import re
import sqlite3
import tempfile
from collections import Counter
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path

import pytest
from conftest import BY_NAME, GOLDEN_ROOT, canonical, golden_expected
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

import harnesslog as hl
from harnesslog._lift import epoch_ms_to_iso
from harnesslog.decoders import pi_roam
from harnesslog.records import Record

PI_ROAM = BY_NAME["pi_roam"]
CASES = ["contexts", "cut_off", "subagents", "turns"]
RECORDS = ["conversations", "entries", "tasks", "submissions"]
_SETTINGS = settings(max_examples=60, deadline=None, suppress_health_check=[HealthCheck.too_slow])


def _table(name: str) -> str:
    return f'"pi.harness.durable:{name}"'


@contextmanager
def _session(case: str) -> Iterator[tuple[Path, sqlite3.Connection]]:
    """A recorded session's store in a folder of its own, open for a test to change."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "workers" / case / "store.sqlite"
        path.parent.mkdir(parents=True)
        with closing(sqlite3.connect(path, isolation_level=None)) as conn:
            conn.execute("PRAGMA synchronous=OFF")
            conn.executescript((GOLDEN_ROOT / "pi_roam" / case / "setup.sql").read_text())
            yield path, conn


def _assemble(path: Path) -> hl.Assembly:
    return hl.assemble(hl.open_file(PI_ROAM, path))


def _accounted(path: Path, conn: sqlite3.Connection) -> hl.Assembly:
    """Decode, having checked that every row has a line or is counted as left out, and every line gives a record.
    Of a table nobody knows, one line has the name."""
    bundle = hl.open_file(PI_ROAM, path)
    said = [json.loads(line.data) for line in bundle.lines]
    tables = {row[0]: conn.execute(f'SELECT count(*) FROM "{row[0]}"').fetchone()[0]
              for row in conn.execute("SELECT name FROM sqlite_schema WHERE type = 'table'").fetchall()}
    strange = {f"tables/{table}" for table in tables if not table.startswith(("chord_", "pi.harness.durable:"))}
    names = [line["row"] for line in said if "row" in line]
    assert strange <= set(names) and len(set(names)) == len(names)
    left_out = sum(said[-1]["left_out"].values()) if said else 0
    known = sum(n for table, n in tables.items() if f"tables/{table}" not in strange)
    assert known == len(names) - len(strange) + left_out
    assert {line.n for _, _, line in hl.records(bundle) if line} == {line.n for line in bundle.lines}
    assembly = hl.assemble(bundle)
    assert assembly.ledger.units == len(bundle.lines) == sum(assembly.ledger.lines.values())
    return assembly


def _unknown(assembly: hl.Assembly) -> dict[str, int]:
    return {reason: n for (kind, reason), n in assembly.ledger.reasons.items() if kind == "unknown"}


# --- the rows ------------------------------------------------------------------------------------


@pytest.mark.parametrize("case", CASES)
def test_every_row_of_a_recorded_session_is_taken_up_or_named(case):
    with _session(case) as (path, conn):
        assert _unknown(_accounted(path, conn)) == {}


_scalar = st.one_of(st.none(), st.booleans(), st.integers(), st.integers(-9, 99), st.floats(allow_nan=False), st.text(max_size=8))
_json = st.recursive(_scalar, lambda inner: st.lists(inner, max_size=3) | st.dictionaries(st.text(max_size=5), inner, max_size=3), max_leaves=6)


def _paths(value: object, at: tuple = ()) -> Iterator[tuple]:
    yield at
    if isinstance(value, dict | list):
        for name, inner in value.items() if isinstance(value, dict) else enumerate(value):
            yield from _paths(inner, (*at, name))


def _put(value: object, at: tuple, new: object) -> object:
    if not at:
        return new
    changed = copy.copy(value)
    changed[at[0]] = _put(value[at[0]], at[1:], new)  # type: ignore[index]
    return changed


@_SETTINGS
@given(st.data())
def test_a_record_with_any_part_replaced_is_still_accounted_for(data):
    case, table = data.draw(st.sampled_from(CASES)), data.draw(st.sampled_from(RECORDS))
    with _session(case) as (path, conn):
        for number, raw in data.draw(st.lists(st.sampled_from(
            conn.execute(f"SELECT id, record FROM {_table(table)}").fetchall()), min_size=1, max_size=3, unique=True)):
            record = json.loads(raw)
            changed = _put(record, data.draw(st.sampled_from(list(_paths(record)))), data.draw(_json))
            conn.execute(f"UPDATE {_table(table)} SET record = ? WHERE id = ?", (json.dumps(changed), number))
        _accounted(path, conn)


def test_a_record_written_on_several_lines_is_read_the_same():
    with _session("turns") as (path, conn):
        whole = _assemble(path)
        for table in RECORDS:
            for number, raw in conn.execute(f"SELECT id, record FROM {_table(table)}").fetchall():
                conn.execute(f"UPDATE {_table(table)} SET record = ? WHERE id = ?", (json.dumps(json.loads(raw), indent=1), number))
        assert _accounted(path, conn).conversations == whole.conversations


@_SETTINGS
@given(st.sampled_from(RECORDS), st.one_of(st.text(max_size=20), st.just("[" * 100_000), _json.map(json.dumps)))
def test_a_record_that_is_no_json_object_is_named_and_the_others_are_read(table, raw):
    try:
        valid = isinstance(json.loads(raw), dict)
    except (ValueError, RecursionError):
        valid = False
    with _session("turns") as (path, conn):
        whole = _assemble(path)
        conn.execute(f"UPDATE {_table(table)} SET record = ? WHERE id = (SELECT max(id) FROM {_table(table)})", (raw,))
        assembly = _accounted(path, conn)
        assert valid or sum(_unknown(assembly).values()) == 1
        assert len(assembly.conversations) == len(whole.conversations)


_kind = st.from_regex(r"acme\.[a-z]{1,8}", fullmatch=True)


@_SETTINGS
@given(_kind, st.sampled_from(["entries", "tasks", "documents"]))
def test_a_kind_nobody_knows_is_named_in_the_ledger(kind, what):
    with _session("turns") as (path, conn):
        if what == "documents":
            conn.execute("UPDATE chord_documents SET kind = ? WHERE kind = 'pi.inbox'", (kind,))
            reasons = {f"document:{kind}": 1}
        else:
            old = {"entries": "pi.things.request", "tasks": "pi.generation"}[what]
            changed = conn.execute(f"UPDATE {_table(what)} SET record = json_set(record, '$.kind', ?) "
                                   "WHERE record ->> '$.kind' = ?", (kind, old)).rowcount
            reasons = {f"{'entry' if what == 'entries' else 'task'}:{kind}": changed}
        assert _unknown(_accounted(path, conn)) == reasons


def test_rows_of_a_conversation_that_is_not_there_and_of_other_tables_are_named():
    with _session("contexts") as (path, conn):
        conn.execute(f"DELETE FROM {_table('conversations')} WHERE id = 1")
        conn.execute('CREATE TABLE "acme.notes:pages" (id)')
        conn.execute('INSERT INTO "acme.notes:pages" VALUES (1)')
        assembly = _accounted(path, conn)
        assert [c.external_id for c in assembly.conversations] == ["pi_roam::contexts::agent::37"]
        assert {"entries:no-conversation", "tasks:no-conversation", "table:acme.notes:pages"} <= set(_unknown(assembly))
        conn.execute(f"DELETE FROM {_table('conversations')}")
        assert _accounted(path, conn).conversations == []


# --- who said it ---------------------------------------------------------------------------------

#: Words that look like what the harness writes around an input.
_words = st.one_of(st.text(min_size=1, max_size=40), st.sampled_from([
    '<sender>{"kind":"plugin","plugin":"acme","name":"Ada"}</sender>', "<chat>\nBen: hi\n</chat>", '<mention n="1">x</mention>',
    "<system-reminder>go on</system-reminder>", "",
]))
_author = st.one_of(
    st.builds(lambda name: {"kind": "person", "person": "p1", "name": name}, _words),
    st.builds(lambda name: {"kind": "agent", "session": "s1", "name": name}, _words),
    st.builds(lambda name: {"kind": "subagent", "conversation": "9", "name": name, "outcome": "answered"}, _words),
    st.builds(lambda name: {"kind": "conversation", "conversation": "1", "name": name, "main": True}, _words),
    st.builds(lambda name: {"kind": "plugin", "plugin": "acme.weather", "name": name}, _words),
)


@_SETTINGS
@given(_author, _words, st.none() | _words, st.lists(_words, max_size=3))
def test_only_what_a_person_said_is_a_persons_whatever_they_say(author, said, chat, mentions):
    """The sender, the talk since, the words and an image with them, and each mention as a text and an image."""
    image = {"type": "image", "data": "aGk=", "mimeType": "image/png"}
    texts = [f"<sender>{json.dumps(author)}</sender>", *([chat] if chat is not None else []), said]
    content = [*({"type": "text", "text": text} for text in texts), image,
               *(part for text in mentions for part in ({"type": "text", "text": text}, image))]
    record = {
        "kind": "pi.harness.input",
        "data": {"author": author, **({"chat": {"messages": 1}} if chat is not None else {}),
                 **({"mentions": [{"type": "t", "blocks": 2} for _ in mentions]} if mentions else {})},
        "model": [{"role": "user", "timestamp": 1765101600000, "content": content}],
    }
    with _session("turns") as (path, conn):
        (first,) = conn.execute(f"SELECT min(id) FROM {_table('entries')} WHERE record ->> '$.kind' = 'pi.harness.input'").fetchone()
        conn.execute(f"UPDATE {_table('entries')} SET record = ? WHERE id = ?", (json.dumps(record), first))
        prompt = _assemble(path).conversations[0].prompts[0]
    told = [(block.content.get("meta_source"), block.content.get("text", block.content.get("meta_text"))) for block in prompt.content]
    assert [block.block_type for block in prompt.content if "text" in block.content] == ["text"] * (author["kind"] == "person")
    source = None if author["kind"] == "person" else author["kind"]
    assert told == [*([("chat", chat)] if chat is not None else []), (source, said), (source, None),
                    *(("mention", part) for text in mentions for part in (text, None))]
    assert [block.content["sender"] for block in prompt.content if "sender" in block.content] == [author, author]


def test_a_turn_nobody_typed_names_what_wrote_it():
    sources = Counter()
    for case in CASES:
        with _session(case) as (path, _):
            for conversation in _assemble(path).conversations:
                for prompt in conversation.prompts:
                    sources |= Counter({block.content.get("meta_source"): 1 for block in prompt.content})
    assert set(sources) == {None, "agent", "conversation", "subagent", "plugin", "chat", "mention", "pi.canvas.send",
                            "pi.compaction", "pi.reset", "pi.things.reply", "pi.user"}


# --- the conversations ---------------------------------------------------------------------------


@pytest.mark.parametrize("case", CASES)
def test_conversations_link_to_ones_of_the_session_and_share_no_event(case):
    with _session(case) as (path, _):
        assembly = _assemble(path)
    ids = [c.external_id for c in assembly.conversations]
    events: list[str] = []
    for conversation in assembly.conversations:
        own = [p.external_id for p in conversation.prompts] + [r.external_id for p in conversation.prompts for r in p.responses]
        for link in conversation.lineage:
            assert link.parent in ids and link.parent != conversation.external_id
            assert link.anchor is None or link.anchor in events
        events += own
    assert ids[0] == f"pi_roam::{case}"
    assert assembly.key == hl.SessionKey("pi_roam", case)
    assert assembly.key_disagreements == []
    assert len(set(events)) == len(events)


@pytest.mark.parametrize("case", CASES)
def test_a_conversations_responses_add_up_to_what_the_harness_says_it_spent(case):
    """Two records of the same spending. A compaction's own request is in the harness's total only."""
    with _session(case) as (path, _):
        for conversation in _assemble(path).conversations:
            responses = [r for p in conversation.prompts for r in p.responses]
            compacted = any(b.content.get("meta_source") == "pi.compaction" for p in conversation.prompts for b in p.content)
            given = sum(r.usage.input_tokens + int(r.attributes["cache_creation_input_tokens"]) for r in responses)
            output = sum(r.usage.output_tokens for r in responses)
            (total,) = conversation.session_usage
            assert (total.input_tokens > given and total.output_tokens > output) if compacted else (
                (total.input_tokens, total.output_tokens) == (given, output))


def test_a_call_a_script_made_stands_beside_the_script_in_its_response():
    for case in CASES:
        with _session(case) as (path, _):
            for response in (r for c in _assemble(path).conversations for p in c.prompts for r in p.responses):
                ids = {call.external_id for call in response.tool_calls}
                assert {call.attributes.get("parent_tool_call_id") for call in response.tool_calls} <= {None, *ids}


@_SETTINGS
@given(st.sampled_from(["faulted", "orphaned", "aborted"]), st.sampled_from(["model", "nested"]))
def test_a_call_the_harness_gave_up_on_ends_in_an_error(status, whose):
    with _session("cut_off") as (path, conn):
        for number, raw in conn.execute(f"SELECT id, record FROM {_table('tasks')}").fetchall():
            record = json.loads(raw)
            if record["kind"] == "pi.tool" and record["input"].get("kind") == whose:
                record |= {"endedAt": 1796637900000, "state": {**record.get("state", {}), "outcome": {"status": status, "reason": "worker gone"}}}
                conn.execute(f"UPDATE {_table('tasks')} SET record = ? WHERE id = ?", (json.dumps(record), number))
        calls = _assemble(path).conversations[0].prompts[-1].responses[-1].tool_calls
    ended = {("nested" if "parent_tool_call_id" in call.attributes else "model"): (call.status, call.result) for call in calls}
    assert ended.pop(whose) == ("error", {"error": "worker gone"})
    assert [status for status, _ in ended.values()] == ["pending"]


_error = st.none() | st.sampled_from(["no such file", "Tool read was aborted"])


@_SETTINGS
@given(st.lists(st.tuples(
    st.sampled_from([None, "completed", "failed", "aborted", "faulted"]),  # how its task ended, if it ever began
    st.sampled_from([None, "ok", "error", "cancelled", "acme"]),  # how the script lists it, if it does
    _error), min_size=1, max_size=4))
def test_a_call_a_script_made_ends_as_the_script_says_or_else_as_its_task_does(made):
    """A call that failed is told of twice: by its task, and with more of why by the script that lists it."""
    with _session("turns") as (path, conn):
        entry, conversation, raw = conn.execute(
            f"SELECT id, conversation_id, record FROM {_table('entries')} WHERE record ->> '$.model[0].toolName' = 'codemode'").fetchone()
        result = json.loads(raw)
        message = result["model"][0]
        listed = [{"id": n, "name": "read", "status": status, **({"error": error} if error else {})}
                  for n, (_, status, error) in enumerate(made) if status]
        message["details"] = {"calls": listed}
        script = message["toolCallId"]
        conn.execute(f"DELETE FROM {_table('tasks')} WHERE record ->> '$.input.parentCallId' = ?", (script,))
        conn.execute(f"UPDATE {_table('entries')} SET record = ?, id = 2000 WHERE id = ?", (json.dumps(result), entry))
        for n, (ended, _, _) in enumerate(made):
            call = {"kind": "nested", "parent": 0, "parentCallId": script, "call": {"id": f"{script}/c{n}", "name": "read", "arguments": {}}}
            error = {"error": {"message": "Tool read threw"}} if ended != "completed" else {}
            task = {"kind": "pi.tool", "input": call, "startedAt": 1796637600000, "state": {"outcome": {"status": ended, **error}}}
            if ended:
                conn.execute(f"INSERT INTO {_table('tasks')} VALUES (?, ?, 'pi.tool', 'terminal', 0, 0, ?, 1, 2)",
                             (1000 + n, conversation, json.dumps(task)))
        assembly = _accounted(path, conn)
    calls = {call.external_id: (call.status, call.result) for c in assembly.conversations for p in c.prompts for r in p.responses
             for call in r.tool_calls if call.attributes.get("parent_tool_call_id") == script}
    said = {}
    for n, (ended, status, error) in enumerate(made):
        own = {} if ended == "completed" else {"error": "Tool read threw"}
        if ended and status in ("ok", "error", "cancelled"):
            said[f"{script}/c{n}"] = ("success" if status == "ok" else "error", {"error": error} if error else own)
        elif ended:
            said[f"{script}/c{n}"] = ("pending", None) if ended == "completed" else ("error", own)
    assert calls == said
    strange = sum(status == "acme" or (status in ("ok", "error") and not ended) for ended, status, _ in made)
    assert _unknown(assembly) == ({"toolResult:codemode-call": strange} if strange else {})


_folder = st.one_of(
    st.builds(lambda parts: "/" + "/".join(parts), st.lists(st.sampled_from(["a", "b.c", "Kyle Home", "x, in y", ".hidden", "é"]), max_size=4)),
    st.sampled_from(["C:\\work\\beds", "C:/work", "\\\\shed\\share"]),
)


@_SETTINGS
@given(st.sampled_from(["workbench", "Kyle's Mac", "shed 2.0"]), _folder)
def test_the_folder_is_the_one_the_prompt_names_on_the_machine_it_names(machine, folder):
    with _session("cut_off") as (path, conn):
        conn.execute(f"UPDATE {_table('entries')} SET record = json_set(record, '$.model[0].sections.machine', ?) "
                     "WHERE record ->> '$.kind' = 'pi.system'", (f"<machine>\nTools run on {machine}, in {folder}.\n</machine>",))
        conversation = _assemble(path).conversations[0]
        assert (conversation.workspace_path, conversation.attributes["machine"]) == (folder, machine)


def test_a_fork_starts_in_the_folder_its_parent_had_then():
    """The harness tells a fork where its tools run only when that differs from what the parent was told."""
    with _session("contexts") as (path, conn):
        conn.execute(f"DELETE FROM {_table('entries')} WHERE conversation_id = 37 AND record ->> '$.kind' = 'pi.system'")
        conn.execute(f"UPDATE {_table('entries')} SET record = json_set(record, '$.model[0].sections.machine', ?) "
                     f"WHERE record ->> '$.kind' = 'pi.system' AND id > 15", ("<machine>\nTools run on a boat, in /sea.\n</machine>",))
        main, fork = _assemble(path).conversations
        assert (main.workspace_path, fork.workspace_path) == ("/work/greenhouse", "/work/greenhouse")


@_SETTINGS
@given(st.integers(1, 10**7))
def test_a_conversation_lasts_until_its_last_answer_was_given(took):
    with _session("contexts") as (path, conn):
        (started,) = conn.execute(f"SELECT max(record ->> '$.model[0].timestamp') FROM {_table('entries')} WHERE conversation_id = 37").fetchone()
        conn.execute(f"UPDATE {_table('entries')} SET record = json_set(record, '$.model[0].durationMs', ?) "
                     "WHERE conversation_id = 37 AND record ->> '$.kind' = 'pi.assistant'", (took,))
        assert _assemble(path).conversations[1].ended_at == epoch_ms_to_iso(started + took)


def test_no_machine_is_no_folder_and_a_sentence_nobody_knows_is_named():
    for text, unknown in [("No machine is available here: commands cannot run.", {}), ("Somewhere.", {"entry:pi.system:machine": 1})]:
        with _session("cut_off") as (path, conn):
            conn.execute(f"UPDATE {_table('entries')} SET record = json_set(record, '$.model[0].sections.machine', ?) "
                         "WHERE record ->> '$.kind' = 'pi.system'", (f"<machine>\n{text}\n</machine>",))
            assembly = _accounted(path, conn)
            assert (assembly.conversations[0].workspace_path, _unknown(assembly)) == (None, unknown)


# --- the file ------------------------------------------------------------------------------------


@pytest.mark.parametrize("case", CASES)
@pytest.mark.parametrize("version", [1, 2, 3, 4])
def test_every_layout_there_has_been_reads_the_same(case, version):
    """Before version 3 the store's documents had no ``host``, and the harness's first tables kept two columns as JSON."""
    with _session(case) as (path, conn):
        conn.execute("UPDATE chord_store_schema SET version = ?", (version,))
        if version < 3:
            conn.execute("DROP INDEX IF EXISTS chord_documents_host")
            conn.execute("ALTER TABLE chord_documents DROP COLUMN host")
            for table, column in (("tasks", "kind"), ("submissions", "request_id")):
                conn.execute(f"UPDATE {_table(table)} SET {column} = json_quote({column})")
                conn.execute("UPDATE chord_tables SET definition = json_set(definition, '$.version', 1) WHERE name = ?",
                             (f"pi.harness.durable:{table}",))
        assembly = _accounted(path, conn)
        assert canonical(assembly.conversations) == golden_expected("pi_roam", case)
        assert _unknown(assembly) == {}


@pytest.mark.parametrize("table", ["store", *RECORDS])
def test_a_layout_from_a_later_pi_is_refused_by_its_version(table):
    with _session("turns") as (path, conn):
        if table == "store":
            conn.execute("UPDATE chord_store_schema SET version = 5")
        else:
            conn.execute("UPDATE chord_tables SET definition = json_set(definition, '$.version', 3) WHERE name = ?",
                         (f"pi.harness.durable:{table}",))
        with pytest.raises(hl.AdapterParseError, match=r"version [35], and \d is the newest known"):
            _assemble(path)


@_SETTINGS
@given(st.data())
def test_a_damaged_store_is_a_decode_error_or_is_read(data):
    with _session("contexts") as (path, _):
        whole = path.read_bytes()
        damaged = bytearray(whole)
        if data.draw(st.booleans()):
            del damaged[data.draw(st.integers(0, len(whole) - 1)):]
        for at, junk in data.draw(st.lists(st.tuples(st.integers(0, len(whole)), st.binary(min_size=1, max_size=64)), max_size=4)):
            damaged[at:at + len(junk)] = junk
        path.write_bytes(damaged)
        try:
            _assemble(path)
        except hl.DecodeError as e:
            assert str(path) in str(e)
        assert path.read_bytes() == damaged


@_SETTINGS
@given(st.one_of(st.binary(min_size=1, max_size=200), st.binary(max_size=200).map(b"SQLite format 3\x00".__add__)))
def test_a_file_that_is_no_session_is_a_decode_error(data):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "workers" / "s1" / "store.sqlite"
        path.parent.mkdir(parents=True)
        with pytest.raises(hl.AdapterParseError, match=re.escape(str(path))):
            _assemble(path)
        path.write_bytes(data)
        with pytest.raises(hl.AdapterParseError, match=re.escape(str(path))):
            _assemble(path)
        path.unlink()
        with closing(sqlite3.connect(path)) as conn:
            conn.execute("CREATE TABLE durable_schema (version)")
        with pytest.raises(hl.AdapterParseError, match="no chord_store_schema"):
            _assemble(path)


def test_a_store_with_nothing_committed_holds_no_conversation(tmp_path):
    path = tmp_path / "workers" / "s1" / "store.sqlite"
    path.parent.mkdir(parents=True)
    path.touch()
    assert _assemble(path).conversations == []
    with _session("turns") as (path, conn):
        for name in ["record_ids", "entry_heads", *RECORDS]:
            conn.execute(f"DROP TABLE {_table(name)}")
        assert _accounted(path, conn).conversations == []


@pytest.mark.parametrize("case", CASES)
def test_a_running_session_is_read_beside_its_writer(case):
    with _session(case) as (path, conn):
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA wal_autocheckpoint=0")
        conn.execute(f"UPDATE {_table('entries')} SET record = json_set(record, '$.model[0].content[1].text', 'Later.') "
                     "WHERE record ->> '$.kind' = 'pi.harness.input'")
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(f"DELETE FROM {_table('entries')}")
        before = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in path.parent.iterdir()}
        live = _assemble(path)
        assert {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in path.parent.iterdir()} == before
    assert "store.sqlite-wal" in before
    assert "Later." in json.dumps(canonical(live.conversations))
    assert len(live.conversations) == len(golden_expected("pi_roam", case))


# --- the journal ---------------------------------------------------------------------------------

#: A journal's own lines, which a decode names and a database does not have.
_ITS_OWN = {"captured", "superseded"}


def _said(bundle: hl.Bundle) -> list[Record]:
    return [record for _, record, _ in hl.records(bundle) if getattr(record, "reason", None) not in _ITS_OWN]


def _add(journal: list[hl.Line], path: Path) -> list[hl.Line]:
    """The lines a capture of the session adds, checked to be whole ones."""
    offset = sum(len(line.data or b"") for line in journal)
    added, held = hl.split_lines(pi_roam.journal(path, journal), first=len(journal) + 1, offset=offset)
    assert held == b""
    return added


_HARNESS_TABLES = [_table(name) for name in RECORDS]
_step = st.one_of(
    st.tuples(st.just("come"), st.integers(1, 25)),
    st.tuples(st.just("change"), st.integers(0, 10**6)),
    st.tuples(st.just("go"), st.integers(0, 10**6)),
    st.tuples(st.just("settle"), st.just(0)),
    st.tuples(st.just("capture"), st.just(0)),
)


@settings(_SETTINGS, max_examples=100)
@given(st.sampled_from(CASES), st.lists(_step, max_size=14))
def test_a_journal_kept_up_with_a_session_decodes_as_its_database_does(case, steps):
    """The session's rows come in as they were made, change, settle and go, with a capture at any points between."""
    with _session(case) as (path, conn):
        coming: list[tuple[int, str, tuple]] = []
        for table in [*_HARNESS_TABLES, "chord_documents", "chord_revisions"]:
            coming += [(row[0], table, tuple(row)) for row in conn.execute(f"SELECT * FROM {table}")]
            conn.execute(f"DELETE FROM {table}")
        coming.sort(key=lambda row: row[0])
        whole = {(table, row[0]): row[-3 if table in _HARNESS_TABLES else -1] for _, table, row in coming}
        journal: list[hl.Line] = []

        def capture() -> None:
            journal.extend(_add(journal, path))
            assert _add(journal, path) == []
            kept, live = hl.Bundle(PI_ROAM, path, tuple(journal)), hl.open_file(PI_ROAM, path)
            assert _said(kept) == _said(live)
            assert hl.assemble(kept).conversations == hl.assemble(live).conversations
            assert hl.cache_key(kept) == hl.cache_key(hl.Bundle.of(PI_ROAM, path, b"".join(line.data for line in journal)))
            of: dict[int, set[int]] = {}
            for line in journal:
                said = json.loads(line.data)
                if "row" in said and not said["row"].startswith("conversations/"):
                    of.setdefault(said["conversation"], set()).add(line.n)
            for name, lines in hl.conversation_lines(kept).items():
                assert set(lines) >= of.get(int(name.partition("::agent::")[2] or 1), set())

        for what, n in [*steps, ("settle", 0), ("come", len(coming)), ("capture", 0)]:
            there = [(table, row[0]) for table in _HARNESS_TABLES for row in conn.execute(f"SELECT id FROM {table}")]
            if what == "come":
                for _, table, row in coming[:n]:
                    conn.execute(f"INSERT INTO {table} VALUES ({', '.join('?' * len(row))})", row)
                del coming[:n]
            elif what == "change" and there:
                table, number = there[n % len(there)]
                conn.execute(f"UPDATE {table} SET record = json_set(record, '$.changed', ?) WHERE id = ?", (n, number))
            elif what == "go" and there:
                table, number = there[n % len(there)]
                conn.execute(f"DELETE FROM {table} WHERE id = ?", (number,))
                conn.execute("DELETE FROM chord_revisions WHERE document_id = (SELECT max(document_id) FROM chord_revisions)")
            elif what == "settle":
                for table, number in there:
                    conn.execute(f"UPDATE {table} SET record = ? WHERE id = ?", (whole[table, number], number))
            elif what == "capture":
                capture()


@pytest.mark.parametrize("case", ["contexts", "subagents"])
def test_a_conversation_erased_from_a_journal_is_gone_and_stays_away(case):
    """The others read as they did, but for the name an agent has only in the words of the one that sent it."""
    with _session(case) as (path, conn):
        whole = hl.open_file(PI_ROAM, path)
        before = {c.external_id: c for c in hl.assemble(whole).conversations}
        for name, lines in hl.conversation_lines(whole).items():
            left = [hl.Line(line.n, line.offset, None) if line.n in lines else line for line in whole.lines]
            after = {c.external_id: c for c in hl.assemble(hl.Bundle(PI_ROAM, path, tuple(left))).conversations}
            assert set(after) == set(before) - {name}
            for other, conversation in after.items():
                assert conversation.prompts == before[other].prompts
                assert conversation.lineage == before[other].lineage
            assert _add(left, path) == []

        main = [hl.Line(line.n, line.offset, None) if line.n in hl.conversation_lines(whole)[f"pi_roam::{case}"] else line
                for line in whole.lines]
        conn.execute(f"UPDATE {_table('entries')} SET record = json_set(record, '$.model[0].content[1].text', 'Said later.') "
                     "WHERE id = 7")
        added = _add(main, path)
        assert [json.loads(line.data).get("row") for line in added] == ["entries/7", None]
        again = hl.assemble(hl.Bundle(PI_ROAM, path, (*main, *added))).conversations[0]
        assert [p.content[0].content["text"] for p in again.prompts] == ["Said later."] and again.preamble == []


_soup = st.sampled_from([
    b'{"row":"entries/7","conversation":"\\x","record":{}}', b'{"row":"entries/7","conversation":1}', b'{"row":"entries/7","conversation":true,"record":1}',
    b'{"row":"conversations/1","conversation":null,"record":{"owner":{"conversationId":1}}}', b'{"row":"\xff/1","conversation":null}',
    b'{"row":"conversations/99999999999999999999","conversation":null,"record":{}}', b'{"captured":[["entries/7","0"],["entries/7",null],[]]}',
    b'{"captured":3}', b'{"row":"entries/007","conversation":1,"record":' + b"[" * 5000 + b"}", b"null", b"", b'{"row":"documents/1.1","conversation":1,"kind":[]}',
    b'{"row":"entries/7","conversation":1,"record":{"kind":"pi.system"},"row":"tasks/1","conversation":37}',
])


@_SETTINGS
@given(st.data(), st.sampled_from(CASES))
def test_a_journal_from_a_stranger_is_read_whatever_is_in_it(data, case):
    """A store takes journals from other machines, so no line of one may keep the others from being read."""
    with _session(case) as (path, _):
        lines = pi_roam.journal(path).splitlines()
    for at in data.draw(st.lists(st.integers(0, len(lines) - 1), min_size=1, max_size=6, unique=True)):
        if data.draw(st.booleans()):
            lines[at] = data.draw(_soup | st.sampled_from(lines))
        else:
            line = json.loads(lines[at])
            changed = _put(line, data.draw(st.sampled_from(list(_paths(line)))), data.draw(_json | st.sampled_from(["entries/1", 1, 37])))
            lines[at] = json.dumps(changed, separators=(",", ":")).encode()
    bundle = hl.Bundle.of(PI_ROAM, path, b"".join(line + b"\n" for line in lines))
    assembly = hl.assemble(bundle)
    assert sum(assembly.ledger.lines.values()) == len(lines)
    owned = [n for lines in hl.conversation_lines(bundle).values() for n in lines]
    assert len(set(owned)) == len(owned)


def test_a_journal_has_each_record_as_it_was_written_and_says_what_it_leaves_out():
    with _session("turns") as (path, conn):
        data = pi_roam.journal(path)
        kinds = {kind for (kind,) in conn.execute("SELECT kind FROM chord_documents WHERE id IN (SELECT document_id FROM chord_revisions)")}
        for table in RECORDS:
            for number, raw in conn.execute(f"SELECT id, record FROM {_table(table)}"):
                assert f'{{"row":"{table}/{number}",'.encode() in data and f'"record":{raw}}}\n'.encode() in data
        left_out = json.loads(data.splitlines()[-1])["left_out"]
        assert {what for what in left_out if what.startswith("document:")} == {f"document:{k}" for k in kinds & pi_roam.LEFT_OUT}
        assert kinds - pi_roam.LEFT_OUT == {"pi.agent", "pi.usage"}


# --- where sessions are --------------------------------------------------------------------------


def test_discovery_finds_each_pis_sessions_and_no_copy_of_a_pi(tmp_path, monkeypatch):
    pis = tmp_path / "pi" / "pis"
    found = {pis / pi / "workers" / session / "store.sqlite" for pi in ("default", "work-2") for session in ("s1", "s2")}
    others = {pis / "default" / "server" / "store.sqlite", pis / "default.pre-reset-2026" / "workers" / "s1" / "store.sqlite",
              pis / "default" / "workers" / "s1" / "blobs" / "store.sqlite"}
    for path in found | others:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    assert set(hl.discover(PI_ROAM, [pis])) == found
    assert set(hl.discover(PI_ROAM, [pis / "default"])) == {p for p in found if "default" in p.parts}
    assert set(hl.discover(PI_ROAM, [pis / "default.pre-reset-2026"])) == {p for p in others if "s1" in p.parent.name and "workers" in p.parts}
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    assert set(hl.discover(PI_ROAM)) == found
    assert not any(PI_ROAM.claims(path) for path in others if "server" in path.parts)
    monkeypatch.setenv("XDG_DATA_HOME", ".")
    monkeypatch.chdir(tmp_path)
    assert set(hl.discover(PI_ROAM)) == set()
