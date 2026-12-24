"""Pi Roam.

Pi Roam is a server with web pages in which people and agents work together in
sessions. It is not the Pi CLI, whose logs :mod:`harnesslog.decoders.pi_agent`
reads. Each session has a folder of its own, ``<data>/workers/<session id>``,
and a SQLite database in it, ``store.sqlite``. The database is a store of
Earendil's Chord, in which their agent harness (pi-durable) keeps its records:
conversations, their entries, the tasks that ran, what was submitted, and
documents of state. Each record is one JSON text.

A decode reads a *journal* of the session: its rows as lines
(:mod:`harnesslog._journal`). ``open_file`` makes one of the database as it
stands. A store that keeps sessions adds to the one it has: :func:`journal`
gives the lines to add, and a session's journal then grows as any log does.
Both decode alike. To make a journal, the database file and its write-ahead log
are read as bytes (:mod:`harnesslog._wal`): that takes no lock, creates and
changes no file, and sees committed state only.

Of the harness's records, Pi Roam deletes none (looked up in 1.10.0): a
compaction and a handoff are entries that later requests start from, and
archiving is a mark in the server's store. Only documents of state lose their
older revisions. A session that a person deletes goes with its whole folder. A
row can also go when the file is put back from a backup: the journal then says
that it is gone, and it is not decoded.

Not in a journal, but counted in each of its ``captured`` lines by ``left_out``:
the store's own tables, and the documents that change with every step and say
nothing the entries do not (:data:`LEFT_OUT`). A tool's output, which is most of
a session's bytes, is in the entry of its result and in no task.

What the session's database does not hold: the session's name, the name of the
project it is in, who takes part, and which conversation is the main one now.
Those are in the server's own store, ``<data>/server/store.sqlite`` (its table
``pi.things.workspaces`` has the names), which this decoder does not read. The
project's id alone is here, in the ``where`` section of each ``pi.system``
entry: a unit holds its whole record, so a consumer can read it there.
"""

import json
import os
import re
import sqlite3
from collections import Counter
from collections.abc import Iterable, Iterator
from contextlib import closing
from dataclasses import replace
from pathlib import Path, PurePath
from typing import Any

from harnesslog import _journal
from harnesslog._lift import (
    DATABASE_ERRORS,
    AdapterParseError,
    discover_files,
    epoch_ms_to_iso,
    filter_binary_block,
    hide_from_text_search,
    json_integer,
    parse_json_args,
)
from harnesslog._wal import committed_image, open_image
from harnesslog.harness import Bundle, Harness, SessionKey
from harnesslog.lines import Line
from harnesslog.records import (
    Ignored,
    LineageRec,
    Malformed,
    Meta,
    PromptRec,
    Record,
    ResponseRec,
    Session,
    SessionUsageRec,
    ToolCallRec,
    ToolResultRec,
    Unknown,
)
from harnesslog.tree import ContentBlock, HarnessInfo, SessionModelUsage, Usage

__all__ = ["HARNESS", "LEFT_OUT", "journal"]

NAME = "pi_roam"
DEFAULT_LOCATIONS = [
    "~/.local/share/pi/pis",
    "~/Library/Application Support/Pi/pis",
    "~/AppData/Local/Pi/pis",
]

HARNESS_SOURCE = "multi"
HARNESS_LOG_FORMAT = "sqlite"
HARNESS_DISPLAY_NAME = "Pi Roam"

TOOL_ALIASES: dict[str, str] = {
    "bash": "shell.execute",
    "read": "file.read",
    "write": "file.write",
    "edit": "file.edit",
    "pi__subagents__tools__spawn": "task.spawn",
}

_STORE = "store.sqlite"

#: A Pi's name, as Pi Roam allows it. A folder with another name beside the Pis is a copy, such as ``default.pre-reset-<time>``.
_PI_NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,31}")

#: The newest layout this reader knows: of the store, and of each table it takes records from. Tables not named here
#: have had one layout. Versions before the newest differ in columns this reader leaves alone (the store's ``host``, and
#: ``kind`` and ``request_id``, which were JSON texts once).
_STORE_VERSION = 4
_OWNER = "pi.harness.durable"
_TABLE_VERSIONS = {"conversations": 1, "entries": 1, "tasks": 2, "submissions": 2}

_BOOKKEEPING = frozenset({
    "chord_store_schema", "chord_meta", "chord_tables", "chord_documents", "chord_outbox", f"{_OWNER}:record_ids",
    f"{_OWNER}:entry_heads",
})

#: The kinds of document a journal leaves out. What goes on at the moment: an answer or a script under way, the calls
#: it has made, what waits in the queue. What is only a mark of how far something got. And what a script put by for
#: the next one. What came of each is in the entries and the tasks.
LEFT_OUT = frozenset({
    "pi.live", "pi.inbox", "pi.provider", "pi.tool.nested-call", "pi.codemode.run", "pi.codemode.journal",
    "pi.codemode.store", "pi.sessions.chat", "pi.sessions.archive-mark", "pi.sessions.stops", "pi.sessions.returns",
    "pi.subagents.delivered",
})

_KNOWN_TASKS = frozenset({
    "pi.tool", "pi.generation", "pi.compaction", "pi.codemode.deadline", "pi.harness.reply-given",
    "pi.sessions.archive-own", "pi.subagents.anchor", "pi.subagents.reporter",
})
_KNOWN_SUBMISSIONS = frozenset(
    f"{kind}:{status}" for kind in ("input", "write", "continue") for status in ("queued", "placed", "done", "unanswered")
)
_SILENT_ENTRIES = frozenset({"pi.sessions.chat", "pi.things.request", "pi.reset"})

_CALL_STATUS = {"ok": "success", "error": "error", "cancelled": "error"}


def discover(locations=None) -> Iterator[Path]:
    """Every session database of every Pi under the folders that hold Pis, or of a Pi whose own folder is given."""
    roots = locations or DEFAULT_LOCATIONS
    xdg = os.environ.get("XDG_DATA_HOME")
    if not locations and xdg and Path(xdg).is_absolute():
        roots = [str(Path(xdg) / "pi" / "pis"), *roots]
    for path in discover_files(roots, [], [f"*/workers/*/{_STORE}", f"workers/*/{_STORE}"]):
        pi = path.parents[2]
        if pi in {Path(root).expanduser() for root in roots} or _PI_NAME.fullmatch(pi.name):
            yield path


def can_handle(path: Path) -> bool:
    """``workers/<session>/store.sqlite``, wherever the Pi's folder is. The server's own store is not a session."""
    return path.name == _STORE and path.parent.parent.name == "workers"


def key(path: PurePath) -> SessionKey | None:
    """The session, from the folder its database is in."""
    return SessionKey(NAME, path.parent.name) if path.parent.name else None


def journal(path: Path, so_far: Iterable[Line] = ()) -> bytes:
    """The lines to add to the journal ``so_far`` of the session at ``path``, so that it says what the database does.

    Without ``so_far``, a whole journal. Empty when there is nothing new. The
    lines of ``so_far`` may be erased ones: what they said is not written again
    until its row changes. Raises AdapterParseError for a file that is not a
    session's store, is of a later layout, or changes faster than it can be read.
    """
    path = Path(path)
    image = committed_image(path)
    if not image:  # made, and nothing committed yet
        return _journal.additions((), so_far)
    try:
        with closing(open_image(image)) as conn:
            del image
            tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_schema WHERE type = 'table'")
                      if not row[0].startswith("sqlite_")}
            _check_versions(conn, path, tables)
            return _journal.additions(_rows(conn, tables), so_far, left_out=_left_out(conn, tables))
    except DATABASE_ERRORS as e:
        raise AdapterParseError(f"Pi Roam source {path} could not be read as SQLite: {e}") from e


def _rows(conn: sqlite3.Connection, tables: set[str]) -> Iterator[tuple[str, bytes]]:
    """Every row a journal has, by its name in it."""
    about: dict[str | None, int | None] = {"session": None}
    if f"{_OWNER}:conversations" in tables:
        for table in _TABLE_VERSIONS:
            owner = "NULL" if table == "conversations" else "conversation_id"
            for number, conversation, record in conn.execute(
                f'SELECT id, {owner}, record FROM "{_OWNER}:{table}" ORDER BY id'
            ):
                if table in ("conversations", "tasks"):
                    about[f"{table[:-1]}:{number}"] = number if table == "conversations" else conversation
                name = f"{table}/{number}"
                yield name, _journal.row_line(name, conversation, {}, _as_json(record))
    for number, seq, form, content, owner, space, kind in conn.execute(
        "SELECT r.document_id, r.seq, r.kind, r.content, d.owner, d.namespace, d.kind FROM chord_revisions r "
        "LEFT JOIN chord_documents d ON d.id = r.document_id ORDER BY r.document_id, r.seq"
    ):
        if owner == _OWNER and kind in LEFT_OUT:
            continue
        what = {"kind": kind, "whole": form == "base", **({} if owner == _OWNER else {"owner": owner})}
        name = f"documents/{number}.{seq}"
        yield name, _journal.row_line(name, about.get(space, space), what, _as_json(content))
    known = {*_BOOKKEEPING, "chord_revisions", *(f"{_OWNER}:{table}" for table in _TABLE_VERSIONS)}
    for table in sorted(tables - known):
        columns = [row[0] for row in conn.execute("SELECT name FROM pragma_table_info(?)", (table,))]
        yield f"tables/{table}", _journal.row_line(f"tables/{table}", None, {"columns": columns}, None)


def _left_out(conn: sqlite3.Connection, tables: set[str]) -> dict[str, int]:
    """How many rows of what a journal of this store does not have."""
    counts = Counter({f"table:{table}": conn.execute(f'SELECT count(*) FROM "{table}"').fetchone()[0]
                      for table in sorted(tables & _BOOKKEEPING)})
    for kind, count in conn.execute(
        "SELECT d.kind, count(*) FROM chord_revisions r JOIN chord_documents d ON d.id = r.document_id "
        "WHERE d.owner = ? GROUP BY d.kind ORDER BY d.kind", (_OWNER,)
    ):
        if kind in LEFT_OUT:
            counts[f"document:{kind}"] = count
    return {what: count for what, count in counts.items() if count}


def _as_json(raw: object) -> str | None:
    """A record as JSON text for one line: as it is, or, where it is no JSON object on one line, as a string of it."""
    if not isinstance(raw, str):
        return None
    return raw if "\n" not in raw and _object(raw) is not None else json.dumps(raw, ensure_ascii=False)


#: How the rows of one conversation follow each other. Entries and tasks take their ids from one counter, as they are made.
_ORDER = {"conversations": 0, "entries": 2, "tasks": 2, "submissions": 3, "documents": 4}
_SUPERSEDED = 1
_NAME = re.compile(r"([a-z]+)/([0-9]{1,18})(?:\.([0-9]{1,18}))?")


def read(bundle: Bundle) -> Iterator[tuple[Line, dict | Malformed]]:
    """The rows of a session's journal as units, conversation by conversation.

    First comes what belongs to no conversation, the journal's own lines among
    it. Then each conversation: its own row, lines that a later one of the same
    row replaces, its entries and tasks as they were made, its submissions and
    documents. So all lines of a conversation lie between its Session and the next.
    """
    found = _journal.read(bundle.lines)
    names = {name: match for name in found.rows if (match := _NAME.fullmatch(name)) and match[1] in _ORDER}
    conversations = {int(match[2]) for match in names.values() if match[1] == "conversations"}
    placed: list[tuple[tuple[int, ...], tuple[int, ...], int, Line, dict]] = []

    def place(line: Line, conversation: int | str | None, at: tuple[int, ...], unit: dict) -> None:
        whose = conversation if isinstance(conversation, int) and conversation in conversations else None
        placed.append(((0,) if whose is None else (1, whose), at, line.n, line, unit))

    for name, line in found.rows.items():
        assert line.data is not None
        if (match := names.get(name)) is None:
            place(line, None, (0,), {"table": "tables" if name.startswith("tables/") else "", "id": name})
            continue
        number, seq = int(match[2]), int(match[3] or 0)
        whose = number if match[1] == "conversations" else _journal.conversation_of(line.data)
        place(line, whose, (_ORDER[match[1]], number, seq), {"table": match[1], "id": number})
    for line in found.superseded:
        assert line.data is not None
        place(line, _journal.conversation_of(line.data), (_SUPERSEDED,), {"table": "superseded"})
    for line in found.captured:
        place(line, None, (0,), {"table": "captured"})
    for line in found.others:
        place(line, None, (0,), {"table": ""})
    placed.sort(key=lambda item: item[:3])
    for *_, line, unit in placed:
        assert line.data is not None
        if line.data.strip():
            yield line, _unit(line, line.data, unit)


def _unit(line: Line, data: bytes, unit: dict) -> dict | Malformed:
    try:
        stated = json.loads(data)
    except (ValueError, RecursionError) as e:
        return Malformed(line=line.n, error=str(e))
    if not isinstance(stated, dict):
        return Malformed(line=line.n, error=f"not an object: {type(stated).__name__}")
    record = stated.get("record")
    return {**stated, **unit, "record": _object(record) if isinstance(record, str) else record}


def _check_versions(conn: sqlite3.Connection, path: Path, tables: set[str]) -> None:
    if "chord_store_schema" not in tables:
        raise AdapterParseError(f"Pi Roam source {path} is not a session's store (no chord_store_schema)")
    found = {"the store": (conn.execute("SELECT max(version) FROM chord_store_schema").fetchone()[0], _STORE_VERSION)}
    for name, definition in conn.execute("SELECT name, definition FROM chord_tables"):
        table = name.removeprefix(f"{_OWNER}:")
        if name != table and table in _TABLE_VERSIONS:
            found[f"its table {table}"] = ((_object(definition) or {}).get("version"), _TABLE_VERSIONS[table])
    for what, (version, newest) in found.items():
        if json_integer(version) is None:
            raise AdapterParseError(f"Pi Roam source {path}: {what} states no version")
        if version > newest:
            raise AdapterParseError(f"Pi Roam source {path}: {what} is version {version}, and {newest} is the newest known")


class PiRoamDecoder:
    """Turns each row of a session's journal into canonical records.

    | Unit | Becomes | Why |
    |---|---|---|
    | `conversation` | Session, plus LineageRec (subagent) for its `owner` and LineageRec (fork) for its `parent` | The first conversation is the session's; every other is an agent's own or a fork. A subagent started from a fork has both. |
    | entry with a `user` message | PromptRec | See "Who said it". |
    | entry with an `assistant` message | ResponseRec, then one ToolCallRec per `toolCall` block | One request to a model. A request that failed or was stopped is one too, with its `stop_reason` and `error`. |
    | entry with a `toolResult` message | ToolResultRec, and one for each call a script made (`details.calls`) | Pairs by call id. The result ends with the harness's own remarks, as the model got them. |
    | entry with a `system` message (`pi.system`) | Ignored, plus Meta (workspace, `machine`) | The prompt and the tools on offer. One section says where tools run. |
    | entry without a message: `pi.sessions.chat`, `pi.things.request`, a plain `pi.reset` | Ignored | People talking to each other (the agent gets it with the next prompt, below), a question's card, a context emptied. |
    | any other entry without a message | Unknown (`entry:<kind>`) | |
    | task `pi.tool` of a call a script made | ToolCallRec under the response that ran the script | Scripts call tools too (Pi's code mode). The call names the script's call as `parent_tool_call_id`. |
    | task `pi.tool` that ended with no result entry | ToolResultRec (error) | The harness could not go on with it. |
    | other tasks and submissions | Ignored | How the work was scheduled. What came of it is in the entries. |
    | document `pi.usage` | SessionUsageRec | What the conversation spent by model, with the summaries of compactions, which no response states. |
    | document `pi.agent` | Ignored | The model and settings chosen. A response says which model gave it. |
    | a line that a later one replaces, and one that names what was captured | Ignored | The journal's own. |
    | a kind or a table not listed | Unknown, by its name | Of a table nobody knows, the journal has only the name and the columns. |

    Who said it. The harness records the sender of each input beside the
    message, and that record is what is read, never the text. A person's words
    are a `text` block. All other text is a `meta_text` block. What a person did
    not put there, an image too, has a `meta_source` that says what did: `agent` (another session's),
    `conversation` (an agent of this session), `subagent` (its report),
    `plugin`, `chat` (what people said to each other), `mention` (what a mention
    was expanded to), or the entry's own kind: `pi.compaction` (a summary),
    `pi.reset` (a handoff's note), `pi.user` (a plugin's hook asks the agent to
    go on), or a plugin's kind for what a person sent through its page. A block
    that was said by someone carries `sender`, the record as it stands.

    Identity. `pi_roam::<session>` is the session's first conversation, and
    `pi_roam::<session>::agent::<id>` any other. An event is
    `pi_roam::<session>::entry::<id>`. A fork holds only what was said in it:
    the history it began with is its parent's, up to the entry its lineage names.

    Usage. pi's `input` leaves out cache reads and writes. Reads are added back,
    as for `pi_agent`; both travel as usage details. A response's provider is
    the id of the model provider in Pi Roam, not a company's name.

    Workspace. A session's tools may run on another machine than its server.
    `workspace_path` is the folder on that machine, as the first request said
    it, and the attribute `machine` is the name people gave the machine.

    A nested call's result is not kept by Pi Roam, only how it ended: its task
    says whether the harness could go on with it, and the script's result lists
    each with its error. One that ran, but whose script was cut off before it
    could list it, stays `pending`. One that is listed and has no task never began.
    """

    def __init__(self, bundle: Bundle):
        self._session = bundle.path.parent.name
        self._names: dict[int, str] = {}
        self._places: dict[int, list[tuple[int, Meta]]] = {}
        self._open(None)

    def _open(self, conversation: int | None) -> None:
        self._conversation = conversation
        self._place_stated = self._dated = False
        self._issued: dict[int, str | None] = {}
        self._nested: dict[str, ToolResultRec] = {}

    def decode(self, unit: dict) -> list[Record]:
        table = unit["table"]
        if table in ("captured", "superseded"):
            return [Ignored(reason=table)]
        if table not in _ORDER:
            return [Unknown(reason=f"table:{unit['id'].removeprefix('tables/')}" if table else "line")]
        record = unit["record"] if isinstance(unit["record"], dict) else None
        if table == "conversations":
            return self._start(unit["id"], record)
        whose = unit.get("conversation")
        if whose != self._conversation if whose is not None else table != "documents":
            return [Unknown(reason=f"{table}:no-conversation")]
        if table == "documents":
            kind = f"document:{unit.get('kind')}"
            if "owner" in unit:
                return [Unknown(reason=kind)]
            if unit.get("kind") == "pi.usage" and whose is not None:
                return self._spent(unit, record)
            return [_ledger(unit.get("kind") == "pi.agent", kind)]
        if record is None:
            return [Unknown(reason=f"{table}:record")]
        if table == "submissions":
            what = f"{record.get('type')}:{record.get('status')}"
            return [Ignored(reason=f"submission:{what}") if what in _KNOWN_SUBMISSIONS else Unknown(reason="submission")]
        records = self._entry(unit["id"], record) if table == "entries" else self._task(unit["id"], record)
        self._dated = self._dated or any(getattr(said, "at", None) for said in records)
        return records

    def _id(self, conversation: int) -> str:
        whole = f"{NAME}::{self._session}"
        return whole if conversation == _ROOT else f"{whole}::agent::{conversation}"

    def _event(self, entry: int) -> str:
        return f"{NAME}::{self._session}::entry::{entry}"

    def _start(self, number: int, record: dict | None) -> list[Record]:
        self._open(number)
        name = self._names.get(number)
        records: list[Record] = [
            Session(external_id=self._id(number), attributes={"agent_name": name} if name else {})
        ]
        places = self._places[number] = []
        if record is None:
            return [*records, Unknown(reason="conversations:record")]
        owner, parent = _dict(record.get("owner")), _dict(record.get("parent"))
        if (spawner := json_integer(owner.get("conversationId"))) is not None:
            records.append(LineageRec(at=None, kind="subagent", parent=self._id(spawner)))
        if (source := json_integer(parent.get("conversationId"))) is not None:
            at = json_integer(parent.get("at"))
            anchor = None if at is None else self._event(at)
            records.append(LineageRec(at=None, kind="fork", parent=self._id(source), anchor=anchor))
            # The requests of a fork say where tools run only when that changes, so it starts from what its parent said.
            places += [(0, place) for entry, place in self._places.get(source, []) if at is None or entry <= at][-1:]
        return records

    def _entry(self, number: int, record: dict) -> list[Record]:
        kind, messages = _text(record.get("kind")), record.get("model")
        if kind is None:
            return [Unknown(reason="entries:kind")]
        if not messages:
            sent = _iso(_dict(record.get("data")).get("sentAt"))
            return [*([Meta(at=sent)] if sent else []), _ledger(kind in _SILENT_ENTRIES, f"entry:{kind}")]
        if not isinstance(messages, list):
            return [Unknown(reason="entries:model")]
        out: list[Record] = []
        for n, message in enumerate(messages):
            name = self._event(number) if n == 0 else f"{self._event(number)}:{n}"
            message = _dict(message)
            role, at = message.get("role"), _iso(message.get("timestamp"))
            if role == "user":
                content = _said(kind, _dict(record.get("data")), message.get("content"))
                out.append(PromptRec(at=at, key=name, external_id=name, content=content))
            elif role == "assistant":
                out += self._place(None) if not self._place_stated else []
                out += _response(message, at, name)
                self._issued[number] = name
            elif role == "toolResult":
                out += self._result(message, at)
            elif role == "system":
                out += [*self._system(number, message), *([Meta(at=at)] if at else []), Ignored(reason=f"entry:{kind}")]
            else:
                out.append(Unknown(reason=f"message:role:{role}"))
        return out

    def _system(self, number: int, message: dict) -> list[Record]:
        section = _dict(message.get("sections")).get("machine")
        if not isinstance(section, str) or section == _NO_MACHINE:
            return []
        if (match := _MACHINE.fullmatch(section)) is None:
            return [Unknown(reason="entry:pi.system:machine")]
        place = Meta(workspace_path=match["folder"], attributes={"machine": match["machine"]})
        return self._place((number, place))

    def _place(self, said: tuple[int, Meta] | None) -> list[Record]:
        """Where the tools of this conversation run, stated once: at its first request."""
        places = self._places.setdefault(self._conversation or 0, [])
        if said is not None:
            places.append(said)
        if self._place_stated or not places:
            return []
        self._place_stated = True
        return [places[-1][1]]

    def _result(self, message: dict, at: str | None) -> list[Record]:
        call_id = message.get("toolCallId")
        if not isinstance(call_id, str) or not call_id:
            return [Unknown(reason="toolResult:no-toolCallId")]
        texts, others = [], []
        for block in _blocks(message.get("content")):
            if isinstance(block, dict) and block.get("type") == "text":
                texts.append(str(block.get("text") or ""))
            else:
                others.append(_image(block))
        result: dict[str, Any] = {"output": "\n".join(texts)}
        if others:
            result["content"] = others
        status = "error" if message.get("isError") else "success"
        out: list[Record] = [ToolResultRec(at=at, call_id=call_id, result=result, status=status)]
        calls = _dict(message.get("details")).get("calls") if message.get("toolName") == "codemode" else None
        for call in calls if isinstance(calls, list) else []:
            nested = f"{call_id}/c{_dict(call).get('id')}"
            how = str(_dict(call).get("status"))
            if nested not in self._nested and how == "cancelled":  # the script ended before the call began
                out.append(Ignored(reason="toolResult:codemode-call:not-begun"))
            elif nested not in self._nested or how not in _CALL_STATUS:
                out.append(Unknown(reason="toolResult:codemode-call"))
            else:
                ended, error = self._nested.pop(nested), call.get("error")
                result = {"error": error} if error else ended.result
                out.append(replace(ended, status=_CALL_STATUS[how], result=result, final=True))
        return out

    def _task(self, number: int, record: dict) -> list[Record]:
        kind, given = _text(record.get("kind")), _dict(record.get("input"))
        if kind is None:
            return [Unknown(reason="tasks:kind")]
        if kind == "pi.subagents.reporter":
            to, name = json_integer(given.get("to")), given.get("name")
            if to is not None and isinstance(name, str):
                self._names[to] = name
        if kind != "pi.tool":
            return [_ledger(kind in _KNOWN_TASKS, f"task:{kind}")]
        outcome = _dict(_dict(record.get("state")).get("outcome"))
        ended = _iso(record.get("endedAt"))
        if given.get("kind") != "nested":  # the model's. Before calls could nest, an input named no kind
            self._issued[number] = self._issued.get(json_integer(given.get("assistant")) or 0)
            call_id = given.get("callId")
            if not outcome or not isinstance(call_id, str) or "entryId" in _dict(outcome.get("result")):
                return [Ignored(reason="task:pi.tool")]
            return [_unfinished(call_id, outcome, ended)]
        call, parent = _dict(given.get("call")), json_integer(given.get("parent"))
        call_id, name = call.get("id"), call.get("name")
        if not isinstance(call_id, str) or not call_id or not isinstance(name, str):
            return [Unknown(reason="task:pi.tool:call")]
        self._issued[number] = response = self._issued.get(parent or 0)
        out: list[Record] = [ToolCallRec(
            at=_iso(record.get("startedAt")), name=name, input=parse_json_args(call.get("arguments")), call_id=call_id,
            parent_key=response, attributes={"parent_tool_call_id": str(given.get("parentCallId"))},
        )]
        if not outcome or outcome.get("status") == "completed":
            self._nested[call_id] = ToolResultRec(at=ended, call_id=call_id, result={})
            return out
        # Said now, for a script that is cut off lists nothing. One that is not says more of why.
        self._nested[call_id] = result = replace(_unfinished(call_id, outcome, ended), final=False)
        return [*out, result]

    def _spent(self, unit: dict, record: dict | None) -> list[Record]:
        totals = _totals(record) if unit.get("whole") is True else None
        if totals is None:
            return [Unknown(reason="document:pi.usage")]
        if totals and not self._dated:  # all that a conversation still has: it says neither what of nor when
            return [Ignored(reason="document:pi.usage:undated")]
        return [SessionUsageRec(totals=totals)] if totals else [Ignored(reason="document:pi.usage:empty")]


#: Durable's root conversation has this id in every store.
_ROOT = 1

_NO_MACHINE = "<machine>\nNo machine is available here: commands cannot run.\n</machine>"
_MACHINE = re.compile(
    r"<machine>\nTools run on (?P<machine>.*?), in (?P<folder>(?:/|[A-Za-z]:[\\/]|\\\\).*)\.\n</machine>", re.DOTALL
)


def _said(kind: str, data: dict, content: object) -> list[ContentBlock]:
    """An input's blocks, told apart by who put each there.

    The harness lays an input out by position: a text that names the sender,
    what people said to each other meanwhile (when ``chat`` is recorded), what
    the sender said, and the expansions of its mentions, whose number of blocks
    is recorded. The first only repeats the record and is left out.
    """
    parts = _blocks(content)
    drawn = data.get("harness") == "drawn"
    if not drawn and kind != "pi.harness.input":
        return [_block(part, kind) for part in parts]
    sender = _dict(data.get("author"))
    source = kind if drawn else None if sender.get("kind") == "person" else str(sender.get("kind"))
    mentions = data.get("mentions")
    expanded = sum(json_integer(_dict(m).get("blocks")) or 0 for m in (mentions if isinstance(mentions, list) else []))
    said_from = 2 if data.get("chat") else 1
    said_to = max(said_from, len(parts) - expanded)
    return [
        *(_block(part, "chat") for part in parts[1:said_from]),
        *(_block(part, source, sender) for part in parts[said_from:said_to]),
        *(_block(part, "mention") for part in parts[said_to:]),
    ]


def _block(part: Any, source: str | None, sender: dict | None = None) -> ContentBlock:
    kind = _text(_dict(part).get("type"))
    said_by = {"sender": sender} if sender else {}
    if kind == "text":
        block = ContentBlock(kind, {"text": part.get("text", ""), **said_by})
        return block if source is None else hide_from_text_search(block, source)
    content = {"value": part} if kind is None else _image(part)
    put_by = {} if source is None else {"meta_source": source}
    return ContentBlock(kind or "unknown", {**content, **said_by, **put_by})


def _response(message: dict, at: str | None, name: str) -> list[Record]:
    content: list[ContentBlock] = []
    calls: list[Record] = []
    for block in _blocks(message.get("content")):
        kind = block.get("type") if isinstance(block, dict) else None
        if kind == "toolCall":
            tool, call_id = str(block.get("name") or "unknown"), block.get("id")
            call_id = call_id if isinstance(call_id, str) and call_id else None
            arguments = parse_json_args(block.get("arguments"))
            content.append(ContentBlock("tool_use", {"id": call_id, "name": tool, "input": arguments}))
            calls.append(ToolCallRec(at=at, name=tool, input=arguments, call_id=call_id, parent_key=name))
        elif kind == "thinking":
            content.append(ContentBlock("thinking", {"text": block.get("thinking", "")}))
        else:
            content.append(_block(block, None))
    usage, details = _usage(message.get("usage"))
    attributes: dict[str, str] = {}
    if (cost := _dict(_dict(message.get("usage")).get("cost")).get("total")) is not None:
        attributes["cost"] = str(cost)
    if (stopped := _text(message.get("stopReason"))) not in (None, "stop", "toolUse"):
        attributes["stop_reason"] = stopped
    if error := message.get("errorMessage"):
        attributes["error"] = str(error)
    records: list[Record] = [ResponseRec(
        at=at, key=name, external_id=name, content=content, model=_text(message.get("model")),
        provider=_text(message.get("provider")), usage=usage, usage_details=details, attributes=attributes,
    )]
    began, took = json_integer(message.get("timestamp")), json_integer(message.get("durationMs"))
    if began is not None and took is not None and (ended := _iso(began + took)):
        records.append(Meta(at=ended))
    return [*records, *calls]


def _unfinished(call_id: str, outcome: dict, at: str | None) -> ToolResultRec:
    why = _dict(outcome.get("error")).get("message") or outcome.get("reason") or outcome.get("status")
    return ToolResultRec(at=at, call_id=call_id, status="error", result={"error": str(why)})


def _usage(raw: object) -> tuple[Usage | None, dict[str, int]]:
    counts = {name: json_integer(value) for name, value in _dict(raw).items()}
    given, reads, writes = counts.get("input"), counts.get("cacheRead"), counts.get("cacheWrite")
    details = {"cache_read_input_tokens": reads, "cache_creation_input_tokens": writes,
               "reasoning_output_tokens": counts.get("reasoning")}
    usage = Usage(None if given is None else given + (reads or 0), counts.get("output")) if counts else None
    return usage, {name: count for name, count in details.items() if count is not None}


def _totals(record: dict | None) -> list[SessionModelUsage] | None:
    """What a conversation spent by model, summed over the providers that offer it. None when a count is none."""
    models = _dict(record).get("models")
    if not isinstance(models, dict):
        return None
    sums: dict[str, list[int]] = {}
    for name, usage in models.items():
        counts = [json_integer(_dict(usage).get(part)) for part in ("input", "output", "cacheRead", "cacheWrite")]
        model = name.partition("/")[2].strip()
        if not model or any(count is None or count < 0 for count in counts):
            return None
        sums[model] = [a + (b or 0) for a, b in zip(sums.get(model, [0] * 4), counts, strict=True)]
    return [SessionModelUsage(model, given + reads + writes, output, reads, writes)
            for model, (given, output, reads, writes) in sums.items()]


def _ledger(known: bool, reason: str) -> Record:
    return Ignored(reason=reason) if known else Unknown(reason=reason)


def _iso(value: object) -> str | None:
    return epoch_ms_to_iso(json_integer(value))


def _dict(value: object) -> dict:
    return value if isinstance(value, dict) else {}


def _text(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def _object(raw: object) -> dict | None:
    if not isinstance(raw, str):
        return None
    try:
        value = json.loads(raw)
    except (ValueError, RecursionError):
        return None
    return value if isinstance(value, dict) else None


def _blocks(content: object) -> list:
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    return content if isinstance(content, list) else []


def _image(block: Any) -> Any:
    """An image block without its bytes, in the shape the library's other placeholders have. Any other block as it is."""
    if not isinstance(block, dict) or block.get("type") != "image":
        return block
    data = block.get("data")
    source = {"type": "base64", "media_type": block.get("mimeType"), "data": data if isinstance(data, str) else ""}
    return filter_binary_block({"type": "image", "source": source})


def native(unit: dict) -> str | None:
    """The row's name in the journal, such as ``entries/7``: unique in its session, and its own for good."""
    row = unit.get("row")
    return row if isinstance(row, str) else None


HARNESS = Harness(
    name=NAME,
    info=HarnessInfo(name=NAME, source=HARNESS_SOURCE, log_format=HARNESS_LOG_FORMAT, display_name=HARNESS_DISPLAY_NAME),
    version=1,
    roots=tuple(DEFAULT_LOCATIONS),
    read=read,
    decoder=PiRoamDecoder,
    key=key,
    discover=discover,
    claims=can_handle,
    native=native,
    tool_aliases=TOOL_ALIASES,
    journal=journal,
    unit_per_line=False,
    container=True,
)
