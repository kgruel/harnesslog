"""Pi Coding Agent.

:class:`PiDecoder` turns each JSONL
line into canonical records, and the shared assembler
(:mod:`harnesslog.assembly`) decides where they attach.
"""

import json
import re
from collections.abc import Iterator
from pathlib import Path, PurePath

from harnesslog._lift import discover_files, filter_binary_block, json_integer, parse_json_args
from harnesslog.assembly import read_jsonl
from harnesslog.harness import Bundle, Harness, SessionKey
from harnesslog.records import (
    Ignored,
    LineageRec,
    Meta,
    PromptRec,
    Record,
    ResponseRec,
    Session,
    ToolCallRec,
    ToolResultRec,
    Unknown,
    UsageRec,
)
from harnesslog.tree import ContentBlock, HarnessInfo, Usage

__all__ = ["HARNESS"]

NAME = "pi_agent"
DEFAULT_LOCATIONS = ["~/.pi/agent/sessions"]

HARNESS_SOURCE = "multi"
HARNESS_LOG_FORMAT = "jsonl"
HARNESS_DISPLAY_NAME = "Pi Coding Agent"

TOOL_ALIASES: dict[str, str] = {
    "bash": "shell.execute",
    "powershell": "shell.execute",
    "read": "file.read",
    "edit": "file.edit",
    "write": "file.write",
    "grep": "search.grep",
    "find": "file.glob",
    "ls": "file.glob",
}

_PROVIDERS = {"openai-codex": "openai", "google-gemini-cli": "google"}

_IGNORED_TYPES = frozenset({"thinking_level_change", "compaction", "context_edit"})
_IGNORED_ROLES = frozenset({"system", "bashExecution"})


def discover(locations=None) -> Iterator[Path]:
    """Every Pi Agent session file."""
    yield from discover_files(locations, DEFAULT_LOCATIONS, ["**/*.jsonl"])


_SESSION_FILE = re.compile(r".*_([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})")


def key(path: PurePath) -> SessionKey:
    """The session a file is, from its name: the UUID after its timestamp, else its stem."""
    match = _SESSION_FILE.fullmatch(path.stem)
    return SessionKey(NAME, match.group(1) if match else path.stem)


#: How pi names a session's file, in a path written on any system: ``<time>_<session id>.jsonl``.
_NAMED_SESSION = re.compile(
    r"(?:.*[/\\])?\d{4}-\d\d-\d\dT\d\d-\d\d-\d\d-\d{3}Z_([A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?)\.jsonl"
)

#: The tag pi's sub-agent extension puts in the prompt of every session it starts for an agent.
_SUBAGENT_TAG = re.compile(r'<active_agent name="[^"\n]*"/>')


def native(unit: dict) -> str | None:
    """The entry's own ``id`` (pi links entries by it)."""
    value = unit.get("id")
    return value if isinstance(value, str) and value else None


def can_handle(path: Path) -> bool:
    """Any ``.jsonl`` file under ``.pi/agent/sessions``, wherever that folder is. In any other folder, a file that is
    named as pi names them and begins with a session's header: only one with such a name is opened, for its first line.
    """
    parts = path.parent.parts
    if path.suffix == ".jsonl" and any(parts[i:i + 3] == (".pi", "agent", "sessions") for i in range(len(parts))):
        return True
    return _NAMED_SESSION.fullmatch(path.name) is not None and _begins_with_header(path)


_HEADER_BYTES = 1 << 16  # A header is an id, a time and at most two paths.


def _begins_with_header(path: Path) -> bool:
    try:
        with path.open("rb") as log:
            header = json.loads(log.readline(_HEADER_BYTES))
    except (OSError, ValueError, RecursionError):
        return False
    return isinstance(header, dict) and header.get("type") == "session" and isinstance(header.get("id"), str)


class PiDecoder:
    """Turns each Pi Agent JSONL line into canonical records.

    Every record `type` in the corpus is classified here; a type this table
    does not name is ``Unknown``. A decoder holds only decoding state: what the
    file's last header states of the session and its parent, the last entry
    older than that header, and whether the first system prompt is a sub-agent's.

    | Record | Becomes | Why |
    |---|---|---|
    | `session` | Meta (workspace), and Ignored (`session:parent-without-id`, or `session:parent-is-self` from `finish()`) for a parent that names no other session | The header. Its id names the conversation (`finish()` states it, the last header's id, as the file's one name). `finish()` states its parent too: see Lineage, below. |
    | `model_change` | Meta (model, provider) | Model context for later responses. |
    | `session_info` | Meta (`title`) | The name shown for the session, set by the person or an extension. The last one wins, and an empty or absent name clears it. |
    | `message`, role `user` | PromptRec | A human turn. String content is one text block, not one per character. |
    | `message`, role `assistant` | ResponseRec, then one ToolCallRec per `toolCall` block | The usage and cost of the message. Thinking is kept as text; a `toolCall` block is the call. |
    | `message`, role `toolResult` | ToolResultRec | Pairs to its call by `toolCallId`. Images are kept as binary-filtered placeholders in the result's `content`. |
    | `message`, role `system` | Ignored (`message:system`) | The harness system prompt, sent as sections; not conversation content. |
    | `message`, role `bashExecution` | Ignored (`message:bashExecution`) | A shell command the user ran from pi; not stored today. |
    | `usage`, kind `cache_warm` | UsageRec when the latest message has the same provider and model the record names (24 of 25 locally); else Ignored (`usage:cache_warm:unattributed`) | Billed tokens with no message behind them. They sum onto the latest response only when that response is the model they were spent on: pi names no response to attach them to, and after a model switch they would be billed to the wrong model. |
    | `usage`, any other kind | Unknown (`usage:<kind>`) | A kind not yet seen; its tokens are counted, not guessed at. |
    | `custom_message` | Ignored (`custom_message:<customType>`) | Harness notices (`workflow-result`, `workflows-progress`, `optmem-wake`, `effort`); not stored today. |
    | `custom` | Ignored (`custom:<customType>`) | Harness state (`advisor-usage` carries model and tokens); not stored today. |
    | `thinking_level_change` | Ignored | A thinking-level setting; not stored today. |
    | `compaction` | Ignored | The summary of compacted context, and the usage of the summarizing call; not stored today. |
    | `context_edit` | Ignored | Marks content removed from the model's context; the content stays stored. |

    Time. Every record with a timestamp states it, so conversation bounds span
    every record as they always have. An ``Ignored`` record carries no time of
    its own, so an ignored record with one is also a ``Meta`` that states only
    that time: the content is Ignored, the time is evidence.

    Usage. pi's ``input`` excludes cache reads on every record: ``totalTokens``
    is ``input + output + cacheRead + cacheWrite`` in all of them, for every
    provider. Input tokens are stored inclusive of cache reads (the uncached
    count is what remains after subtracting them), so the decoder adds the cache
    reads back. ``cacheRead`` and ``cacheWrite`` travel as usage details.

    Identity. The file's conversation is ``pi_agent::<header id>``, and a file
    with no header id is named for its stem. pi's ``parentId`` links entries
    within one file, and every local file is one linear chain. A file with
    branches would be linearized in file order (no local instance).

    Lineage. A header's ``parentSession`` is the path of another session's file.
    pi names a file for its session's id, so the parent's id is read from the
    path, and the file need not exist. pi writes the field for a fork, for a new
    session opened from an old one, and for whatever an extension starts, and
    does not say which. The log's own content does, in two cases:

    - ``subagent``: the preamble of the first system prompt holds the
      ``<active_agent name="..."/>`` tag, which the sub-agent extension puts in
      every session it starts for an agent (67 of 68 locally).
    - ``fork``: an entry is older than the header, because a fork copies its
      parent's entries (1 of 68). The last one copied is the anchor.

    With neither, or with both (a sub-agent's log that was itself copied, by a
    person or by another parent that resumed the agent), the relation is not
    known. The parent is then the conversation attribute ``parent_session``.
    """

    def __init__(self, bundle: Bundle):
        self._session_id: str | None = None
        self._parent_id: str | None = None
        self._header_at: str | None = None
        self._copied: str | None = None  # the last copied entry's id, "" for one that states none
        self._is_subagent: bool | None = None
        self._cache_warm_target: tuple[str | None, str | None] | None = None

    def decode(self, unit: dict) -> list[Record]:
        kind = unit.get("type")
        if not isinstance(kind, str):
            return [Unknown(reason="no type")]
        raw_at = unit.get("timestamp")
        at = raw_at if isinstance(raw_at, str) and raw_at else None
        if kind == "session":
            return self._header(unit, at)
        if at is not None and self._header_at is not None and at < self._header_at and kind != "label":
            self._copied = native(unit) or ""
        if kind == "model_change":
            return [Meta(at=at, model=unit.get("modelId") or None, provider=_provider(unit.get("provider")))]
        if kind == "session_info":
            name = unit.get("name")
            return [Meta(at=at, attributes={"title": name.strip() if isinstance(name, str) else ""})]
        if kind == "message":
            return self._message(unit, at)
        if kind == "usage":
            return self._usage_record(unit, at)
        if kind in ("custom_message", "custom"):
            return [*_time(at), Ignored(reason=f"{kind}:{unit.get('customType') or 'unnamed'}")]
        if kind in _IGNORED_TYPES:
            return [*_time(at), Ignored(reason=kind)]
        return [*_time(at), Unknown(reason=f"type:{kind}")]

    def finish(self) -> list[Record]:
        """The file's conversation name and its parent, both the last header's, stated once, here."""
        out: list[Record] = [Session(external_id=f"{NAME}::{self._session_id}")] if self._session_id else []
        if self._parent_id is not None:
            parent = f"{NAME}::{self._parent_id}"
            if self._parent_id == self._session_id:
                out.append(Ignored(reason="session:parent-is-self"))
            elif self._is_subagent and self._copied is None:
                out.append(LineageRec(at=None, kind="subagent", parent=parent))
            elif self._copied is not None and not self._is_subagent:
                out.append(LineageRec(at=None, kind="fork", parent=parent, anchor=self._copied or None))
            else:
                out.append(Meta(attributes={"parent_session": parent}))
        return out

    def _header(self, unit: dict, at: str | None) -> list[Record]:
        self._session_id = unit.get("id") or None
        self._header_at, self._copied, self._is_subagent = at, None, None
        path = unit.get("parentSession")
        named = _NAMED_SESSION.fullmatch(path) if isinstance(path, str) else None
        self._parent_id = named.group(1) if named else None
        out: list[Record] = [Meta(at=at, workspace_path=unit.get("cwd") or None)]
        if path and named is None:
            out.append(Ignored(reason="session:parent-without-id"))
        return out

    def _message(self, unit: dict, at: str | None) -> list[Record]:
        msg = unit.get("message")
        if not isinstance(msg, dict):
            return [*_time(at), Unknown(reason="message:no-object")]
        role = msg.get("role")
        if role == "system" and self._is_subagent is None:
            sections = msg.get("sections")
            preamble = sections.get("preamble") if isinstance(sections, dict) else None
            self._is_subagent = isinstance(preamble, str) and _SUBAGENT_TAG.search(preamble) is not None
        if role == "user":
            return [PromptRec(at=at, content=[_block(b) for b in _blocks(msg.get("content"))])]
        if role == "assistant":
            self._cache_warm_target = (msg.get("provider"), msg.get("model"))
            return _assistant(msg, at)
        if role == "toolResult":
            return _tool_result(msg, at)
        if role in _IGNORED_ROLES:
            return [*_time(at), Ignored(reason=f"message:{role}")]
        return [*_time(at), Unknown(reason=f"message:role:{role}")]

    def _usage_record(self, unit: dict, at: str | None) -> list[Record]:
        kind = unit.get("kind")
        if kind != "cache_warm":
            return [*_time(at), Unknown(reason=f"usage:{kind}")]
        usage, details = _usage(unit.get("usage"))
        if usage is None:
            return [*_time(at), Unknown(reason="usage:no-usage")]
        named = (unit.get("provider"), unit.get("model"))
        if None in named or named != self._cache_warm_target:
            return [*_time(at), Ignored(reason="usage:cache_warm:unattributed")]
        return [UsageRec(at=at, usage=usage, usage_details=details)]


def _assistant(msg: dict, at: str | None) -> list[Record]:
    usage, details = _usage(msg.get("usage"))
    attributes: dict[str, str] = {}
    usage_data = msg.get("usage")
    cost = usage_data.get("cost") if isinstance(usage_data, dict) else None
    if isinstance(cost, dict) and cost.get("total") is not None:
        attributes["cost"] = str(cost["total"])

    content: list[ContentBlock] = []
    calls: list[Record] = []
    for block in _blocks(msg.get("content")):
        if isinstance(block, dict) and block.get("type") == "toolCall":
            name = block.get("name", "unknown")
            arguments = parse_json_args(block.get("arguments", {}))
            content.append(ContentBlock(block_type="tool_use", content={"id": block.get("id"), "name": name, "input": arguments}))
            calls.append(ToolCallRec(at=at, name=name, input=arguments, call_id=block.get("id") or None))
        elif isinstance(block, dict) and block.get("type") == "thinking":
            content.append(ContentBlock(block_type="thinking", content={"text": block.get("thinking", "")}))
        else:
            content.append(_block(block))
    response = ResponseRec(
        at=at,
        content=content,
        model=msg.get("model") or None,
        provider=_provider(msg.get("provider")),
        usage=usage,
        usage_details=details,
        attributes=attributes,
    )
    return [response, *calls]


def _tool_result(msg: dict, at: str | None) -> list[Record]:
    call_id = msg.get("toolCallId")
    if not isinstance(call_id, str) or not call_id:
        return [*_time(at), Unknown(reason="toolResult:no-toolCallId")]
    texts: list[str] = []
    extra: list = []
    for block in _blocks(msg.get("content")):
        if isinstance(block, dict) and block.get("type") == "text":
            if text := block.get("text"):
                texts.append(text)
        elif isinstance(block, dict) and block.get("type") == "image":
            extra.append(filter_binary_block(_image(block)))
        else:
            extra.append(block)
    result: dict = {"output": "\n".join(texts)}
    if extra:
        result["content"] = extra
    return [
        ToolResultRec(
            at=at,
            call_id=call_id,
            result=result,
            status="error" if msg.get("isError", False) else "success",
        )
    ]


def _usage(data) -> tuple[Usage | None, dict[str, int]]:
    """A message's usage as the store keeps it, and its cache counters as usage details.

    ``input_tokens`` is inclusive of cache reads: pi reports it exclusive (see
    :class:`PiDecoder`), so the cache reads are added back.
    """
    if not isinstance(data, dict) or not data:
        return None, {}
    raw_input = json_integer(data.get("input"))
    cache_read = json_integer(data.get("cacheRead"))
    cache_write = json_integer(data.get("cacheWrite"))
    input_tokens = None if raw_input is None else raw_input + (cache_read or 0)
    details: dict[str, int] = {}
    if cache_read is not None:
        details["cache_read_input_tokens"] = cache_read
    if cache_write is not None:
        details["cache_creation_input_tokens"] = cache_write
    return Usage(input_tokens=input_tokens, output_tokens=json_integer(data.get("output"))), details


def _provider(raw) -> str | None:
    if not isinstance(raw, str) or not raw:
        return None
    return _PROVIDERS.get(raw, raw)


def _time(at: str | None) -> list[Record]:
    """The time of a record that states nothing else: evidence for the conversation's bounds."""
    return [Meta(at=at)] if at else []


def _blocks(content) -> list:
    """Content as a list of blocks. A string is one text block; a list's strings are text blocks too."""
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    if isinstance(content, list):
        return [{"type": "text", "text": c} if isinstance(c, str) else c for c in content]
    return []


def _block(block) -> ContentBlock:
    """One content block. Images go through the binary filter; everything else keeps its fields."""
    if not isinstance(block, dict):
        return ContentBlock(block_type="unknown", content={"value": block})
    kind = block.get("type", "unknown")
    if kind == "text":
        return ContentBlock(block_type="text", content={"text": block.get("text", "")})
    if kind == "image":
        return ContentBlock(block_type="image", content=filter_binary_block(_image(block)))
    return ContentBlock(block_type=kind, content=block)


def _image(block: dict) -> dict:
    """pi's image block (``data`` and ``mimeType``) in the Anthropic base64 shape the binary filter reads."""
    data = block.get("data")
    return {
        "type": "image",
        "source": {"type": "base64", "media_type": block.get("mimeType"), "data": data if isinstance(data, str) else ""},
    }


read = read_jsonl
decoder = PiDecoder


def default_session(bundle: Bundle) -> Session:
    """The conversation of a file that names no session of its own."""
    return Session(external_id=f"{NAME}::{bundle.path.stem}")


HARNESS = Harness(
    name=NAME,
    info=HarnessInfo(name=NAME, source=HARNESS_SOURCE, log_format=HARNESS_LOG_FORMAT, display_name=HARNESS_DISPLAY_NAME),
    version=3,
    roots=tuple(DEFAULT_LOCATIONS),
    read=read,
    decoder=decoder,
    key=key,
    discover=discover,
    claims=can_handle,
    default_session=default_session,
    native=native,
    tool_aliases=TOOL_ALIASES,
)
