"""Pi Roam.

Pi Roam is a server with web pages in which people and agents work together in
sessions. It is not the Pi CLI, whose logs :mod:`harnesslog.decoders.pi_agent`
reads. Each session has a folder of its own, ``<data>/workers/<session id>``,
and a SQLite database in it, ``store.sqlite``. The database is a store of
Earendil's Chord, in which their agent harness (pi-durable) keeps its records:
conversations, their entries, the tasks that ran, what was submitted, and
documents of state. Each record is one JSON text.

This reader opens its own source (``Harness.lines`` is False), so its decode is
not a function of the bundle and has no cache key. It reads the database file
and its write-ahead log as bytes (:mod:`harnesslog._wal`): it takes no lock, it
creates and changes no file, and it sees committed state only.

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
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path, PurePath
from typing import Any

from harnesslog._lift import (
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

__all__ = ["HARNESS", "snapshot"]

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
    "chord_store_schema", "chord_meta", "chord_tables", "chord_outbox", f"{_OWNER}:record_ids", f"{_OWNER}:entry_heads",
})

_KNOWN_TASKS = frozenset({
    "pi.tool", "pi.generation", "pi.compaction", "pi.codemode.deadline", "pi.harness.reply-given",
    "pi.sessions.archive-own", "pi.subagents.anchor", "pi.subagents.reporter",
})
_KNOWN_DOCUMENTS = frozenset({
    "pi.agent", "pi.live", "pi.usage", "pi.provider", "pi.inbox", "pi.tool.nested-call", "pi.codemode.run",
    "pi.codemode.journal", "pi.codemode.store", "pi.sessions.chat", "pi.sessions.archive-mark", "pi.sessions.stops",
    "pi.sessions.returns", "pi.subagents.delivered",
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


def snapshot(path: Path) -> bytes:
    """The session's database as one file: its committed state, with the write-ahead log laid in.

    For a store that keeps copies. Two reads of the database and its ``-wal``
    can fall on either side of a checkpoint and then do not belong together;
    this is one state, and a database that needs no log beside it.
    """
    return bytes(committed_image(Path(path)))


def read(bundle: Bundle) -> Iterator[tuple[Line | None, dict]]:
    """The rows of a session's database as units, conversation by conversation.

    A conversation's own row comes first. Its entries and tasks follow in the
    order of their ids, which one counter gives out as they are made, then its
    submissions and documents. Last come the rows that belong to no conversation.
    """
    path = Path(bundle.path)
    image = committed_image(path)
    if not image:  # made, and nothing committed yet
        return
    try:
        with closing(open_image(image)) as conn:
            del image
            for unit in _units(conn, path):
                yield None, unit
    except (sqlite3.Error, UnicodeDecodeError) as e:
        raise AdapterParseError(f"Pi Roam source {path} could not be read as SQLite: {e}") from e


def _units(conn: sqlite3.Connection, path: Path) -> Iterator[dict]:
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_schema WHERE type = 'table'")
              if not row[0].startswith("sqlite_")}
    _check_versions(conn, path, tables)
    if f"{_OWNER}:conversations" in tables:
        tables -= {"chord_documents", "chord_revisions", *(f"{_OWNER}:{name}" for name in _TABLE_VERSIONS)}
        rows = conn.execute(f'SELECT id, record FROM "{_OWNER}:conversations" ORDER BY id').fetchall()
        about: dict[str, int | None] = {"session": None}
        about |= {f"conversation:{row['id']}": row["id"] for row in rows}
        about |= {f"task:{row['id']}": row["conversation_id"]
                  for row in conn.execute(f'SELECT id, conversation_id FROM "{_OWNER}:tasks"')}
        documents: dict[int | str | None, list[sqlite3.Row]] = {}
        for row in conn.execute("SELECT id, owner, namespace, kind FROM chord_documents ORDER BY id"):
            conversation = about.get(row["namespace"], row["namespace"]) if row["owner"] == _OWNER else None
            documents.setdefault(conversation, []).append(row)
        for row in rows:
            yield {"table": "conversation", "id": row["id"], "record": _object(row["record"])}
            yield from _records(conn, "conversation_id = ?", row["id"])
            yield from _documents(conn, row["id"], documents.pop(row["id"], []))
        yield from _records(conn, f'conversation_id NOT IN (SELECT id FROM "{_OWNER}:conversations")')
        for conversation, rest in documents.items():
            yield from _documents(conn, conversation, rest)
    for table in sorted(tables):
        for _ in conn.execute(f"SELECT 1 FROM {_quoted(table)}"):
            yield {"table": table}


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


def _records(conn: sqlite3.Connection, where: str, *args: int) -> Iterator[dict]:
    for tables in (("entries", "tasks"), ("submissions",)):
        parts = [f'SELECT id, \'{name}\' AS "table", conversation_id, record FROM "{_OWNER}:{name}" WHERE {where}'
                 for name in tables]
        for row in conn.execute(" UNION ALL ".join(parts) + " ORDER BY id", args * len(tables)):
            yield {"table": row["table"], "id": row["id"], "conversation": row["conversation_id"],
                   "record": _object(row["record"])}


def _documents(conn: sqlite3.Connection, conversation: int | str | None, documents: list[sqlite3.Row]) -> Iterator[dict]:
    """Documents and their revisions. ``conversation`` is None for one of the whole session, and for another owner's."""
    for document in documents:
        about = {"conversation": conversation, "kind": document["kind"], "own": document["owner"] == _OWNER}
        yield {"table": "document", "id": document["id"], **about}
        for row in conn.execute(
            "SELECT kind, CASE WHEN ? = 'pi.usage' THEN content END AS content FROM chord_revisions "
            "WHERE document_id = ? ORDER BY seq", (document["kind"], document["id"]),
        ):
            yield {"table": "revision", **about, "whole": row["kind"] == "base", "record": _object(row["content"])}


class PiRoamDecoder:
    """Turns each row of a session's database into canonical records.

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
    | document revision `pi.usage` | SessionUsageRec | What the conversation spent by model, with the summaries of compactions, which no response states. |
    | other documents and revisions | Ignored | State: settings, the queue, an answer or output still under way. |
    | rows of the store's and the harness's own index tables | Ignored | |
    | a kind or a table not listed | Unknown, by its name | |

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

    A nested call's result is not kept by Pi Roam, only how it ended. One whose
    script was cut off before it could list it stays `pending`.
    """

    def __init__(self, bundle: Bundle):
        self._session = bundle.path.parent.name
        self._names: dict[int, str] = {}
        self._places: dict[int, list[tuple[int, Meta]]] = {}
        self._open(None)

    def _open(self, conversation: int | None) -> None:
        self._conversation = conversation
        self._place_stated = False
        self._issued: dict[int, str | None] = {}
        self._nested: dict[str, str | None] = {}

    def decode(self, unit: dict) -> list[Record]:
        table, record = unit["table"], unit.get("record")
        if table == "conversation":
            return self._start(unit["id"], record)
        if "conversation" not in unit:
            return [_ledger(table in _BOOKKEEPING, f"table:{table}")]
        if unit["conversation"] not in (None, self._conversation):
            return [Unknown(reason=f"{table}:no-conversation")]
        if table in ("document", "revision"):
            if unit["own"] and table == "revision" and unit["kind"] == "pi.usage" and unit["conversation"] is not None:
                return self._spent(unit, record)
            return [_ledger(unit["own"] and unit["kind"] in _KNOWN_DOCUMENTS, f"{table}:{unit['kind']}")]
        if record is None:
            return [Unknown(reason=f"{table}:record")]
        if table == "submissions":
            what = f"{record.get('type')}:{record.get('status')}"
            return [Ignored(reason=f"submission:{what}") if what in _KNOWN_SUBMISSIONS else Unknown(reason="submission")]
        return self._entry(unit["id"], record) if table == "entries" else self._task(unit["id"], record)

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
            return [*records, Unknown(reason="conversation:record")]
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
            how = _CALL_STATUS.get(str(_dict(call).get("status")))
            if nested not in self._nested or how is None:
                out.append(Unknown(reason="toolResult:codemode-call"))
                continue
            error = call.get("error")
            out.append(ToolResultRec(at=self._nested.pop(nested), call_id=nested, status=how,
                                     result={"error": error} if error else {}))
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
        if outcome and outcome.get("status") != "completed":
            return [*out, _unfinished(call_id, outcome, ended)]
        self._nested[call_id] = ended
        return out

    def _spent(self, unit: dict, record: dict | None) -> list[Record]:
        totals = _totals(record) if unit["whole"] else None
        if totals is None:
            return [Unknown(reason="revision:pi.usage")]
        return [SessionUsageRec(totals=totals)] if totals else [Ignored(reason="revision:pi.usage:empty")]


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


def _quoted(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def native(unit: dict) -> str | None:
    """The row's own id, which is unique in its session."""
    return str(unit["id"]) if "id" in unit else None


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
    lines=False,
    container=True,
)
