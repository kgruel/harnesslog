"""Codex CLI.

:class:`CodexDecoder` turns each JSONL line into
canonical records, and the shared assembler (:mod:`harnesslog.assembly`)
decides where they attach. The session key comes from the path (:func:`key`).
"""

import re
from collections.abc import Iterator
from pathlib import Path, PurePath

from harnesslog._git import git_address
from harnesslog._lift import discover_files, hide_from_text_search, json_integer, parse_block, parse_json_args
from harnesslog.assembly import read_jsonl
from harnesslog.harness import Bundle, Harness, SessionKey
from harnesslog.records import (
    Ignored,
    LineageRec,
    Meta,
    PatchRec,
    PromptRec,
    Record,
    ResponseRec,
    Session,
    ToolCallRec,
    ToolResultRec,
    Unknown,
    UsageRec,
)
from harnesslog.tree import GIT_REMOTE_ATTRIBUTE, ContentBlock, HarnessInfo, Usage

__all__ = ["HARNESS"]

NAME = "codex_cli"
DEFAULT_LOCATIONS = ["~/.codex/sessions"]

HARNESS_SOURCE = "openai"
HARNESS_LOG_FORMAT = "jsonl"
HARNESS_DISPLAY_NAME = "Codex CLI"

TOOL_ALIASES: dict[str, str] = {
    "shell": "shell.execute",
    "container.exec": "shell.execute",
    "shell_command": "shell.execute",
    "exec_command": "shell.execute",
    "exec": "shell.execute",
    "wait": "shell.wait",
    "apply_patch": "file.edit",
    "update_plan": "ui.todo",
    "view_image": "file.read",
    "write_stdin": "shell.stdin",
}

#: Openings that make a user message the harness's, with the name each is marked by.
_INJECTED_MARKERS: dict[str, str] = {
    "# AGENTS.md instructions": "AGENTS.md",
    "<environment_context>": "environment_context",
    "<recommended_plugins>": "recommended_plugins",
    "<user_action>": "user_action",
    "<subagent_notification>": "subagent_notification",
    "<turn_aborted>": "turn_aborted",
}

#: Tags that make a user message the harness's when it opens with one and closes with the same one.
#: ``<external_KEY>``, for any key, is another. With the markers above and the warnings below these are the
#: ones Codex itself reads as context and not as a person's message (``CONTEXTUAL_USER_FRAGMENT_MATCHERS``
#: in its source).
_INJECTED_TAGS = frozenset({
    "agent_message_board_notification",
    "codex_internal_context",
    "goal_context",
    "hook_prompt",
    "skill",
    "user_shell_command",
})
_OPENING_TAG = re.compile(r"<([a-z_][A-Za-z0-9_.-]*)[ >]")

#: Warnings older versions of Codex wrote as user messages, each one line.
_WARNING = re.compile(
    r"Warning: (?:The maximum number of unified exec processes you can keep open is"
    r"|apply_patch was requested via "
    r"|Your account was flagged for potentially high-risk cyber activity)[^\n]*"
)

#: Codex's wrapper for a goal the person set themselves.
_PERSONS_GOAL = '<codex_internal_context source="user_goal">'

#: Kinds Codex states for a content item, outside ``user.*``, that do not make it the harness's: it does
#: not say, a file the person sent could not be passed on, or the text is what was said aloud.
_UNDECIDED_KINDS = frozenset({
    "",
    "unknown",
    "images.preparation_error",
    "images.unsupported",
    "audio.unsupported",
    "realtime_conversation.delegation",
})

_CACHE_ATTRIBUTE_KEYS = ("cached_input_tokens", "cache_read_input_tokens")

_TASK_DURATION_KEYS = ("duration_ms", "time_to_first_token_ms")

_IGNORED_TOP_TYPES = frozenset({
    "token_usage_record",
    "inter_agent_communication_metadata",
    "world_state",
    "compacted",
})
_IGNORED_ITEM_TYPES = frozenset({
    "web_search_call",
    "agent_message",
    "ghost_snapshot",
    "tool_search_call",
    "tool_search_output",
    "additional_tools",
    "configuration_update",
})
_IGNORED_EVENT_TYPES = frozenset({
    "item_completed",
    "agent_reasoning",
    "agent_message",
    "user_message",
    "task_started",
    "exec_command_end",
    "patch_apply_end",
    "web_search_end",
    "thread_settings_applied",
    "entered_review_mode",
    "exited_review_mode",
    "sub_agent_activity",
    "turn_aborted",
    "context_compacted",
    "mcp_tool_call_end",
    "thread_rolled_back",
})



def discover(locations=None) -> Iterator[Path]:
    """Every Codex CLI session file."""
    yield from discover_files(locations, DEFAULT_LOCATIONS, ["**/*.jsonl"])


_ROLLOUT = re.compile(r"rollout-.*-([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})")


def key(path: PurePath) -> SessionKey:
    """The session a rollout is, from its file name: the UUID it ends with, else its stem."""
    match = _ROLLOUT.fullmatch(path.stem)
    return SessionKey(NAME, match.group(1) if match else path.stem)


def can_handle(path: Path) -> bool:
    """A ``rollout-<time>-<uuid>.jsonl`` file anywhere, and any ``rollout-*.jsonl`` in a ``sessions`` folder."""
    if path.suffix != ".jsonl" or not path.name.startswith("rollout-"):
        return False
    return "sessions" in path.parent.parts or _ROLLOUT.fullmatch(path.stem) is not None


class CodexDecoder:
    """Turns each Codex CLI JSONL line into canonical records.

    Every top-level type, response item type and event type in the corpus (about
    430k lines across 1,340 files) is classified here; one this table does not
    name is ``Unknown``. A decoder holds only decoding state: the first session
    meta, the time bounds, whether a response has opened, and the last cumulative
    token total.

    | Record | Becomes | Why |
    |---|---|---|
    | `session_meta` | Meta (workspace, branch, `git_remote`), Ignored (`session_meta/git:unsafe-address`) for a repository's address that cannot be cleared of credentials, and LineageRec for a subagent and/or a fork | The file's own session: the first one names it. A later one is Ignored (`session_meta/restated`), because a forked file restates its parent's meta. |
    | `turn_context` | Meta (model), or Ignored (`turn_context/no-model`) | The model in effect for a turn. A later Meta replaces it, so each response carries the model of its own turn. |
    | `token_usage_record` | Ignored | A per-file usage summary; the per-call `token_count` events are the usage. |
    | `inter_agent_communication_metadata` | Ignored | Routing metadata for messages between agents; the messages are `response_item/agent_message`. |
    | `world_state` | Ignored | An environment snapshot (sandbox, agents instructions), not conversation content. |
    | `compacted` | Ignored | A compaction record carrying the replaced history. |
    | `response_item/message:user` | PromptRec | A human turn. Injected harness context (see Injected context, below) stays a prompt with `meta_text` blocks, so it never reaches user-text search. |
    | `response_item/message:assistant` | ResponseRec, keyed by the item id when stated | A response of its own. Text before any user message is the preamble, not a synthesized prompt. |
    | `response_item/message:developer` | Ignored (`response_item/message:developer`) | Permissions, skill and multi-agent instructions the harness gives the model. |
    | `response_item/reasoning` | ResponseRec (thinking blocks, keyed by the item id when stated), or Ignored (`response_item/reasoning:no-summary`) | Only the summary is renderable; the encrypted content is opaque. Most items have an empty summary. |
    | `response_item/function_call` | ResponseRec (tool_use block) and ToolCallRec, both keyed by the item id when stated | A response of its own, holding the call. Arguments are JSON; a non-object is kept as `{"raw": ...}`. |
    | `response_item/function_call_output` | ToolResultRec, or PromptRec when it has a name and no `call_id` | Pairs with its call by `call_id`, in either order. See Standalone outputs, below. |
    | `response_item/custom_tool_call` | ResponseRec (tool_use block) and ToolCallRec, both keyed by the item id when stated | As `function_call`; its input is a raw string, kept as `{"raw": ...}`. |
    | `response_item/custom_tool_call_output` | ToolResultRec | As `function_call_output`. |
    | `response_item/web_search_call` | Ignored | A web search without a result record; not stored today. |
    | `response_item/agent_message` | Ignored | An inter-agent message (author, recipient, content); not stored today. |
    | `response_item/ghost_snapshot` | Ignored | A workspace snapshot for undo. |
    | `response_item/tool_search_call` | Ignored | A tool lookup; not stored today. |
    | `response_item/tool_search_output` | Ignored | The result of a tool lookup; not stored today. |
    | `response_item/additional_tools` | Ignored | Definitions of the tools the model may call, as a developer message states them for others. |
    | `response_item/configuration_update` | Ignored | A reasoning-effort setting. It names no model; `turn_context` does. |
    | `event_msg/token_count` | UsageRec, or Ignored (`event_msg/token_count:no-info`, `:no-last-usage`, `:re-emitted`) | One API call's `last_token_usage`. Codex re-logs the previous event with the same cumulative total; a total that did not move is not a new call. |
    | `event_msg/task_complete` | PatchRec on the latest response, or Ignored (`event_msg/task_complete:no-response`, `:no-duration`) | The turn's durations. One per turn, so the later one wins. |
    | `event_msg/thread_goal_updated` | Meta (`goal`), or Ignored (`event_msg/thread_goal_updated:no-objective`) | The objective the thread was set to work toward; the last one wins. |
    | `event_msg/user_message` | Ignored | The same text as the `response_item/message:user` it echoes. |
    | `event_msg/agent_message` | Ignored | An echo of an assistant `response_item`. |
    | `event_msg/agent_reasoning` | Ignored | An echo of reasoning summaries; some texts appear nowhere else and are not stored today. |
    | `event_msg/item_completed` | Ignored | An echo of the items in item-era files. |
    | `event_msg/task_started` | Ignored | The start of a turn. |
    | `event_msg/exec_command_end` | Ignored | The end of a command; its output is the `function_call_output`. |
    | `event_msg/patch_apply_end` | Ignored | The end of a patch application. |
    | `event_msg/web_search_end` | Ignored | The end of a web search. |
    | `event_msg/thread_settings_applied` | Ignored | A settings change; not conversation content. |
    | `event_msg/entered_review_mode` | Ignored | A UI mode change. |
    | `event_msg/exited_review_mode` | Ignored | A UI mode change. |
    | `event_msg/sub_agent_activity` | Ignored | A sub-agent's status; the sub-agent is its own file. |
    | `event_msg/turn_aborted` | Ignored | A turn the person stopped. |
    | `event_msg/context_compacted` | Ignored | A compaction marker. |
    | `event_msg/mcp_tool_call_end` | Ignored | The end of an MCP tool call, whose call is a `function_call`. |
    | `event_msg/thread_rolled_back` | Ignored | A rollback marker. |

    Identity. The first ``session_meta.id`` names the conversation:
    ``codex_cli::<id>``. A forked file restates its parent's meta after its own,
    so the last id is not the file's own (the earlier last-wins rule gave 35 child
    files their parent's name). A file with no id is named for its stem. When a
    file restated a different id, that id is stated as inherited: a previous
    release may have stored this file under it, but it is the parent's own id
    too, so ingest adopts a row under it only when the row is a read of this file.
    A subagent's lineage names the
    parent it ran in (``thread_spawn.parent_thread_id``, or the top-level
    ``parent_thread_id``); a fork's lineage names ``forked_from_id``. Both are kept:
    they are different relations.

    Responses. A response item (a message, a reasoning summary, a call) is one
    response, keyed by the item's own ``id`` where the file states one. Not every
    item states one, in either era of the files: the items that state none are
    unkeyed. The decoder never groups items:
    no field says which model call an item belongs to, so a grouping would be a
    guess. A call attaches to the response its item opened.

    Injected context. A user message is the harness's when Codex states a kind
    for its content (``content_item_kinds``) and no kind is ``user.*``. Where the
    log states no kind, or one that does not decide, the text does: its first
    block opens with one of ``_INJECTED_MARKERS``, or is wrapped in one of
    ``_INJECTED_TAGS``, or it is one of three old warnings. So text a person typed stays theirs, whatever it opens
    with, in every log that states kinds. A goal the person set is theirs too.

    Standalone outputs. A ``function_call_output`` with a name and no
    ``call_id`` answers no call. Codex gives the model text from outside the
    thread in that shape: a goal's objective, a message from another thread. It
    can start a turn, and for other models Codex writes the same text as a user
    message. So it is a prompt with ``meta_text`` blocks, as injected context
    is, named ``<namespace>.<name>``. With no name either, nothing says what it
    is, and it stays Unknown.

    Usage. Each counted ``token_count`` is one increment that attaches to the
    latest response, or waits for the next one. The assembler sums the increments.
    A ``token_count`` follows the items of its model call, so the increment lands on
    the last item of that call.

    Time. The bounds are the first and last timestamps of every line, as they have
    always been, including lines that create no event.
    """

    def __init__(self, bundle: Bundle):
        self._path = bundle.path
        self._units = 0
        self._first_at: str | None = None
        self._last_at: str | None = None
        self._session_id: str | None = None
        self._latest_restated_session_id: str | None = None
        self._saw_session_meta = False
        self._cwd: str | None = None
        self._saw_response_item = False
        self._last_cumulative_total: object = None

    def decode(self, unit: dict) -> list[Record]:
        self._units += 1
        raw_at = unit.get("timestamp")
        at = raw_at if isinstance(raw_at, str) and raw_at else None
        if at is not None:
            self._first_at = at if self._first_at is None or at < self._first_at else self._first_at
            self._last_at = at if self._last_at is None or at > self._last_at else self._last_at
        kind = unit.get("type")
        if not isinstance(kind, str):
            return [Unknown(reason="no type")]
        if kind == "session_meta":
            return self._session_meta(unit, at)
        if kind == "turn_context":
            return self._turn_context(unit, at)
        if kind in _IGNORED_TOP_TYPES:
            return [Ignored(reason=kind)]
        payload = unit.get("payload")
        if not isinstance(payload, dict):
            return [Unknown(reason=f"{kind}:no-payload")]
        if kind == "response_item":
            return self._response_item(payload, at)
        if kind == "event_msg":
            return self._event(payload, at)
        return [Unknown(reason=f"type:{kind}")]

    def finish(self) -> list[Record]:
        """The conversation's name and bounds, which only the whole file settles.

        Stated once, here: the name is the first session_meta's id, and the bounds
        span every line, so they are known only at the end.
        """
        if not self._units:
            return []
        inherited = ()
        if self._latest_restated_session_id is not None and self._latest_restated_session_id != self._session_id:
            inherited = (f"{NAME}::{self._latest_restated_session_id}",)
        return [
            Session(
                external_id=self._external_id(),
                started_at=self._first_at,
                ended_at=self._last_at,
                inherited_external_ids=inherited,
            )
        ]

    def _external_id(self) -> str:
        return f"{NAME}::{self._session_id or self._path.stem}"

    def _session_meta(self, unit: dict, at: str | None) -> list[Record]:
        payload = unit.get("payload")
        payload = payload if isinstance(payload, dict) else {}
        session_id = payload.get("id") or None
        if self._saw_session_meta:
            self._latest_restated_session_id = session_id
            return [Ignored(reason="session_meta/restated")]
        self._saw_session_meta = True
        self._session_id = session_id
        self._cwd = payload.get("cwd") or None
        git = payload.get("git")
        git = git if isinstance(git, dict) else {}
        branch, remote = git.get("branch"), git.get("repository_url")
        address = git_address(remote) if isinstance(remote, str) else None
        out: list[Record] = [
            Meta(
                at=at,
                workspace_path=self._cwd,
                branch=branch if isinstance(branch, str) and branch else None,
                attributes={GIT_REMOTE_ATTRIBUTE: address} if address else {},
            )
        ]
        if remote and address is None:
            out.append(Ignored(reason="session_meta/git:unsafe-address"))
        source = payload.get("source")
        subagent = source.get("subagent") if isinstance(source, dict) else None
        if subagent is not None:
            spawn = subagent.get("thread_spawn") if isinstance(subagent, dict) else None
            parent = (spawn.get("parent_thread_id") if isinstance(spawn, dict) else None) or payload.get(
                "parent_thread_id"
            )
            if parent:
                out.append(LineageRec(at=None, kind="subagent", parent=f"{NAME}::{parent}"))
        forked = payload.get("forked_from_id")
        if forked:
            out.append(LineageRec(at=None, kind="fork", parent=f"{NAME}::{forked}"))
        return out

    def _turn_context(self, unit: dict, at: str | None) -> list[Record]:
        payload = unit.get("payload")
        model = payload.get("model") if isinstance(payload, dict) else None
        if not model:
            return [Ignored(reason="turn_context/no-model")]
        return [Meta(at=at, model=str(model))]

    def _response_item(self, payload: dict, at: str | None) -> list[Record]:
        item = payload.get("type")
        if item == "message":
            return self._message(payload, at)
        if item == "reasoning":
            texts = _reasoning_summary_texts(payload)
            if not texts:
                return [Ignored(reason="response_item/reasoning:no-summary")]
            blocks = [ContentBlock(block_type="thinking", content={"thinking": text}) for text in texts]
            return [self._response(at, _item_key(payload), blocks)]
        if item in ("function_call", "custom_tool_call"):
            return self._tool_call(payload, at, item == "custom_tool_call")
        if item in ("function_call_output", "custom_tool_call_output"):
            call_id = payload.get("call_id")
            if not isinstance(call_id, str) or not call_id:
                source = _standalone_source(payload) if item == "function_call_output" else None
                if source is None:
                    return [Unknown(reason=f"response_item/{item}:no-call_id")]
                return [PromptRec(at=at, content=_hidden(_content(payload.get("output")), source))]
            return [ToolResultRec(at=at, call_id=call_id, result={"output": payload.get("output", "")})]
        if isinstance(item, str) and item in _IGNORED_ITEM_TYPES:
            return [Ignored(reason=f"response_item/{item}")]
        return [Unknown(reason=f"response_item:{item}")]

    def _message(self, payload: dict, at: str | None) -> list[Record]:
        role = payload.get("role")
        if role == "user":
            content = _content(payload.get("content"))
            injected = _injected_marker(content, _stated_kinds(payload, len(content)))
            if injected is not None:
                content = _hidden(content, injected)
            return [PromptRec(at=at, content=content)]
        if role == "assistant":
            return [self._response(at, _item_key(payload), _content(payload.get("content")))]
        if role == "developer":
            return [Ignored(reason="response_item/message:developer")]
        return [Unknown(reason=f"response_item/message:role:{role}")]

    def _tool_call(self, payload: dict, at: str | None, custom: bool) -> list[Record]:
        raw_name = payload.get("name", "unknown")
        name = raw_name if isinstance(raw_name, str) else str(raw_name)
        raw_call_id = payload.get("call_id")
        call_id = raw_call_id if isinstance(raw_call_id, str) and raw_call_id else None
        if custom:
            raw = payload.get("input", "")
            tool_input = raw if isinstance(raw, dict) else {"raw": raw}
            block_input = raw
        else:
            tool_input = parse_json_args(payload.get("arguments", "{}"))
            block_input = tool_input
        key = _item_key(payload)
        block = ContentBlock(block_type="tool_use", content={"id": call_id, "name": name, "input": block_input})
        return [
            self._response(at, key, [block]),
            ToolCallRec(at=at, name=name, input=tool_input, call_id=call_id, parent_key=key),
        ]

    def _response(self, at: str | None, key: str | None, content: list[ContentBlock]) -> ResponseRec:
        """One response item. Unkeyed when the file states no id: the assembler opens it as its own."""
        self._saw_response_item = True
        return ResponseRec(at=at, key=key, content=content)

    def _event(self, payload: dict, at: str | None) -> list[Record]:
        event = payload.get("type")
        if event == "token_count":
            return self._token_count(payload, at)
        if event == "task_complete":
            if not self._saw_response_item:
                return [Ignored(reason="event_msg/task_complete:no-response")]
            attributes = {key: str(payload[key]) for key in _TASK_DURATION_KEYS if payload.get(key) is not None}
            if not attributes:
                return [Ignored(reason="event_msg/task_complete:no-duration")]
            return [PatchRec(at=at, attributes=attributes)]
        if event == "thread_goal_updated":
            goal = payload.get("goal")
            objective = goal.get("objective") if isinstance(goal, dict) else None
            if not isinstance(objective, str) or not objective:
                return [Ignored(reason="event_msg/thread_goal_updated:no-objective")]
            return [Meta(at=at, attributes={"goal": objective})]
        if isinstance(event, str) and event in _IGNORED_EVENT_TYPES:
            return [Ignored(reason=f"event_msg/{event}")]
        return [Unknown(reason=f"event_msg:{event}")]

    def _token_count(self, payload: dict, at: str | None) -> list[Record]:
        info = payload.get("info")
        if not isinstance(info, dict) or not info:
            return [Ignored(reason="event_msg/token_count:no-info")]
        last = info.get("last_token_usage")
        if not isinstance(last, dict) or not last:
            return [Ignored(reason="event_msg/token_count:no-last-usage")]
        total = info.get("total_token_usage")
        if total is not None:
            if total == self._last_cumulative_total:
                return [Ignored(reason="event_msg/token_count:re-emitted")]
            self._last_cumulative_total = total
        input_tokens = json_integer(last.get("input_tokens"))
        output_tokens = json_integer(last.get("output_tokens"))
        if input_tokens is None and output_tokens is None:
            return [Ignored(reason="event_msg/token_count:no-token-counts")]
        details: dict[str, int] = {}
        cached = json_integer(last.get("cached_input_tokens"))
        if cached is not None:
            for key in _CACHE_ATTRIBUTE_KEYS:
                details[key] = cached
        reasoning = json_integer(last.get("reasoning_output_tokens"))
        if reasoning is not None:
            details["reasoning_output_tokens"] = reasoning
        return [
            UsageRec(
                at=at,
                usage=Usage(input_tokens=input_tokens, output_tokens=output_tokens),
                usage_details=details,
            )
        ]


def _item_key(payload: dict) -> str | None:
    """The response item's own id, the source's identity for it; None when the file states none."""
    value = payload.get("id")
    return value if isinstance(value, str) and value else None


def _content(blocks) -> list[ContentBlock]:
    """Content blocks of a message: text (either direction) and everything else as parsed."""
    if isinstance(blocks, str):
        return [ContentBlock(block_type="text", content={"text": blocks})]
    if not isinstance(blocks, list):
        return []
    out: list[ContentBlock] = []
    for block in blocks:
        if isinstance(block, str):
            out.append(ContentBlock(block_type="text", content={"text": block}))
        elif isinstance(block, dict) and block.get("type") in ("input_text", "output_text"):
            out.append(ContentBlock(block_type="text", content={"text": block.get("text", "")}))
        elif isinstance(block, dict):
            out.append(parse_block(block))
        else:
            out.append(ContentBlock(block_type="unknown", content={"value": block}))
    return out


def _hidden(content: list[ContentBlock], source: str) -> list[ContentBlock]:
    """``content`` with each text block kept from user-text search, ``source`` naming who injected it."""
    return [hide_from_text_search(block, source) if block.block_type == "text" else block for block in content]


def _standalone_source(payload: dict) -> str | None:
    """What a ``function_call_output`` that answers no call says it came from; None when it does not say."""
    name, namespace = payload.get("name"), payload.get("namespace")
    if not isinstance(name, str) or not name:
        return None
    return f"{namespace}.{name}" if isinstance(namespace, str) and namespace else name


def _stated_kinds(payload: dict, count: int) -> list[str]:
    """The kind Codex states for each of a message's ``count`` content items, or none when it states no such list."""
    metadata = payload.get("internal_chat_message_metadata_passthrough")
    kinds = metadata.get("content_item_kinds") if isinstance(metadata, dict) else None
    if not isinstance(kinds, list) or len(kinds) != count or not all(isinstance(kind, str) for kind in kinds):
        return []
    return kinds


def _injected_marker(content: list[ContentBlock], kinds: list[str]) -> str | None:
    """What injected a user message, or None when a person wrote it (see Injected context in :class:`CodexDecoder`).

    ``kinds`` decides where it can. Otherwise the first text block does: a
    message whose text does not open with a marker is the person's, whatever
    else it carries.
    """
    if any(kind.startswith("user.") for kind in kinds):
        return None
    marker = next((_text_marker(str(b.content.get("text", ""))) for b in content if b.block_type == "text"), None)
    if marker is None and kinds and _UNDECIDED_KINDS.isdisjoint(kinds):
        return kinds[0]
    return marker


def _text_marker(text: str) -> str | None:
    """The harness marker ``text`` opens with, or the harness tag that wraps it."""
    text = text.strip()
    for prefix, marker in _INJECTED_MARKERS.items():
        if text.startswith(prefix):
            return marker
    if _WARNING.fullmatch(text):
        return "warning"
    opening = _OPENING_TAG.match(text)
    if opening is None or text.startswith(_PERSONS_GOAL):
        return None
    tag = opening.group(1)
    known = tag in _INJECTED_TAGS or tag.startswith("external_")
    return tag if known and text.endswith(f"</{tag}>") else None


def _reasoning_summary_texts(payload: dict) -> list[str]:
    """Extract non-empty summary texts from a reasoning response_item.

    Codex reasoning items carry encrypted_content (opaque) plus a summary
    list of {"type": "summary_text", "text": ...}. Most summaries are empty;
    the non-empty ones are kept as thinking blocks.
    """
    texts = []
    for entry in payload.get("summary") or []:
        if isinstance(entry, dict):
            text = entry.get("text", "")
        elif isinstance(entry, str):
            text = entry
        else:
            continue
        if text:
            texts.append(text)
    return texts


read = read_jsonl
decoder = CodexDecoder


def default_session(bundle: Bundle) -> Session:
    """The conversation of a file that names no session of its own."""
    return Session(external_id=f"{NAME}::{bundle.path.stem}")


def native(unit: dict) -> str | None:
    """A response item's own ``id``, when the line is one that states it."""
    payload = unit.get("payload")
    value = payload.get("id") if unit.get("type") == "response_item" and isinstance(payload, dict) else None
    return value if isinstance(value, str) and value else None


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
