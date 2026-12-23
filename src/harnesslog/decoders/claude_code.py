"""Claude Code.

The decoder only decodes: :class:`ClaudeDecoder` turns each JSONL line into
canonical records, and the shared assembler (:mod:`harnesslog.assembly`)
decides where they attach.

The sub-agent sidecar ``agent-<id>.meta.json`` is a declared side input (role
``meta``), read by the edge, not opened by the decoder. Decoding never runs git,
so there is no live-git branch fallback. The session key comes from the path
(:func:`key`).
"""

import json
import re
from collections.abc import Iterator, Mapping
from pathlib import Path, PurePath

from harnesslog._lift import decode_text, discover_files, hide_from_text_search, parse_block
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
)
from harnesslog.tree import BACKGROUND_TASK_ID_ATTRIBUTE, ContentBlock, HarnessInfo, Usage

__all__ = ["HARNESS"]

NAME = "claude_code"
DEFAULT_LOCATIONS = ["~/.config/claude/projects", "~/.claude/projects"]

HARNESS_SOURCE = "anthropic"
HARNESS_LOG_FORMAT = "jsonl"
HARNESS_DISPLAY_NAME = "Claude Code"

TOOL_ALIASES: dict[str, str] = {
    "Read": "file.read",
    "Write": "file.write",
    "Edit": "file.edit",
    "Glob": "file.glob",
    "Bash": "shell.execute",
    "Grep": "search.grep",
    "WebSearch": "search.web",
    "WebFetch": "web.fetch",
    "Task": "task.spawn",
    "Agent": "task.spawn",
    "TaskOutput": "task.output",
    "KillShell": "task.kill",
    "AskUserQuestion": "ui.ask",
    "TodoWrite": "ui.todo",
    "TaskCreate": "ui.todo",
    "TaskUpdate": "ui.todo",
    "NotebookEdit": "notebook.edit",
    "Skill": "skill.invoke",
    "BashOutput": "shell.output",
    "ToolSearch": "tool.search",
    "SendMessage": "task.message",
    "Workflow": "workflow.run",
    "EnterPlanMode": "ui.plan",
    "ExitPlanMode": "ui.plan",
}

_BASH_BG_ID_RE = re.compile(r"\ACommand running in background with ID:\s*(\S+?)\.")

_USER_PROMPT_SOURCES = frozenset({"typed", "queued"})


def _read_subagent_meta(data: object) -> dict | None:
    """Parse the sidecar agent-<name>-<hash>.meta.json beside a subagent JSONL.

    The sidecar carries identity the child transcript itself lacks
    (name/agentType/description/spawnDepth/model). Returns None when it's
    absent (top-level sessions, rotated-off history) or unparseable. The edge
    reads it (side role ``meta``); this only parses the bytes.
    """
    if not isinstance(data, bytes):
        return None
    try:
        meta = json.loads(decode_text(data))
    except ValueError:
        return None
    return meta if isinstance(meta, dict) else None


def side_inputs(path: PurePath) -> Mapping[str, PurePath]:
    """The sidecar a sub-agent's log may have beside it."""
    return {"meta": path.with_name(path.stem + ".meta.json")}


_AGENT_LOG = re.compile(r"agent-(.+)\.jsonl")


def key(path: PurePath) -> SessionKey:
    """The session a log is, from its path alone.

    A top-level log is ``<project>/<session>.jsonl``. A sub-agent's is
    ``<project>/<session>/subagents/**/agent-<id>.jsonl``: its sid is
    ``<session>.<id>`` and its parent ``<session>``. The
    ``subagents`` directory is the nearest one above the log, so a directory of
    that name further up names no session; nor does the root.
    """
    match = _AGENT_LOG.fullmatch(path.name)
    if match:
        parts = path.parts[:-1]
        for i in range(len(parts) - 1, 0, -1):
            if parts[i] == "subagents":
                session = parts[i - 1]
                if session and session != path.anchor:
                    return SessionKey(NAME, f"{session}.{match.group(1)}", session)
                break
    return SessionKey(NAME, path.stem)


def native(unit: dict) -> str | None:
    """The record's own ``uuid``."""
    uuid = unit.get("uuid")
    return uuid if isinstance(uuid, str) and uuid else None


def _tool_use_result_attributes(tool_use_result) -> dict[str, str]:
    """Distill a record-level structured `toolUseResult` into attributes.

    Claude Code duplicates tool results in two channels: the in-message
    tool_result block (prose, already stored as the ToolCall result) and a
    top-level structured `toolUseResult` object. The structured form carries
    data the prose lacks — real parent->child agent-spawn linkage
    (agentId/agent_type/model/name/spawnDepth) and the stdout/stderr split
    for Bash. Capture-only: linkage joins are left to downstream consumers.
    String-form toolUseResult (error prose) carries nothing structured.
    """
    attrs: dict[str, str] = {}
    if not isinstance(tool_use_result, dict):
        return attrs

    agent_id = tool_use_result.get("agentId") or tool_use_result.get("agent_id")
    if agent_id is not None:
        attrs["agent_id"] = str(agent_id)
        if agent_type := tool_use_result.get("agent_type"):
            attrs["agent_type"] = str(agent_type)
        if name := tool_use_result.get("name"):
            attrs["agent_name"] = str(name)
        if model := (tool_use_result.get("model") or tool_use_result.get("resolvedModel")):
            attrs["agent_model"] = str(model)
        if (depth := tool_use_result.get("spawnDepth")) is not None:
            attrs["spawn_depth"] = str(depth)
        if status := tool_use_result.get("status"):
            attrs["spawn_status"] = str(status)

    if "stdout" in tool_use_result or "stderr" in tool_use_result:
        if stdout := tool_use_result.get("stdout"):
            attrs["stdout"] = str(stdout)
        if stderr := tool_use_result.get("stderr"):
            attrs["stderr"] = str(stderr)
        if tool_use_result.get("interrupted"):
            attrs["interrupted"] = "true"

    return attrs


def _is_injected_user_record(record: dict) -> bool:
    """True when a user-role record carries injected (non-human) content.

    Claude Code marks injected content two ways: `isMeta: true` (caveats,
    skill injections) and `promptSource` values other than typed/queued
    (e.g. "system"). Absent both fields, the record is a real user prompt.
    """
    if record.get("isMeta"):
        return True
    prompt_source = record.get("promptSource")
    return prompt_source is not None and prompt_source not in _USER_PROMPT_SOURCES


def _is_human_prompt(attachment: dict) -> bool:
    """True for a `queued_command` attachment carrying a message the user typed mid-turn."""
    origin = attachment.get("origin")
    return attachment.get("commandMode") == "prompt" and isinstance(origin, dict) and origin.get("kind") == "human"


def effective_role(record: dict) -> str | None:
    """How every reader of a record classifies it: "user", "assistant", or None.

    The record type gates which records are read (only "user" and "assistant" records
    are messages), and message.role, defaulting to the type, decides prompt versus
    response. The decoder and follow mode both call this one function, so they cannot
    disagree about what a record is. Returns the role verbatim otherwise, so a role
    that is neither user nor assistant is skipped by every caller.
    """
    record_type = record.get("type")
    if record_type not in ("user", "assistant"):
        return None
    message = record.get("message")
    role = message.get("role") if isinstance(message, dict) else None
    return role or record_type


def message_id_of(record: dict) -> str | None:
    """The API message.id a record belongs to, or None when absent."""
    message = record.get("message")
    message_id = message.get("id") if isinstance(message, dict) else None
    return message_id if isinstance(message_id, str) and message_id else None


def _usage_snapshot(usage_data) -> tuple[Usage | None, dict[str, int]]:
    """Domain Usage plus the usage-detail counters for one message.usage.

    A snapshot of the message's total so far: every streamed record of a
    message repeats it, and the assembler keeps the last one. Counters at zero
    or absent are left out, as they always were.
    """
    if not isinstance(usage_data, dict) or not usage_data:
        return None, {}
    usage = Usage(
        input_tokens=usage_data.get("input_tokens"),
        output_tokens=usage_data.get("output_tokens"),
    )

    details: dict[str, int] = {}

    def keep(name: str, value) -> None:
        if value:
            details[name] = int(value)

    keep("cache_creation_input_tokens", usage_data.get("cache_creation_input_tokens"))
    keep("cache_read_input_tokens", usage_data.get("cache_read_input_tokens"))
    cache_creation = usage_data.get("cache_creation") or {}
    keep("cache_creation_ephemeral_5m_input_tokens", cache_creation.get("ephemeral_5m_input_tokens"))
    keep("cache_creation_ephemeral_1h_input_tokens", cache_creation.get("ephemeral_1h_input_tokens"))
    server_tool_use = usage_data.get("server_tool_use") or {}
    keep("server_tool_use_web_search_requests", server_tool_use.get("web_search_requests"))
    keep("server_tool_use_web_fetch_requests", server_tool_use.get("web_fetch_requests"))
    return usage, details


def discover(locations=None) -> Iterator[Path]:
    """Every Claude Code session file."""
    yield from discover_files(locations, DEFAULT_LOCATIONS, ["**/*.jsonl"])


_OTHER_HARNESS_MARKERS = (
    ".codex/sessions", ".codex\\sessions",
    ".pi/agent/sessions", ".pi\\agent\\sessions",
    ".copilot/session-state", ".copilot\\session-state",
)


def can_handle(path: Path) -> bool:
    """Return True if this harness can decode the file at ``path``.

    Any ``.jsonl`` file except those under another jsonl harness's folders:
    Codex, Pi and Copilot CLI's roots, VS Code's chat sessions, Antigravity's
    ``brain/.system_generated``, and a ``session-state/<id>/events.jsonl``
    (Copilot CLI's, also under ``$COPILOT_HOME``, which need not hold ``.copilot``).
    """
    if path.suffix != ".jsonl":
        return False
    path_str = str(path)
    if any(marker in path_str for marker in _OTHER_HARNESS_MARKERS):
        return False
    parts = path.parts
    if "chatSessions" in parts or "emptyWindowChatSessions" in parts:
        return False
    if "brain" in parts and ".system_generated" in parts:
        return False
    return not (path.name == "events.jsonl" and path.parent.parent.name == "session-state")


_IGNORED_TYPES = frozenset({
    "attachment",
    "last-prompt",
    "mode",
    "permission-mode",
    "queue-operation",
    "file-history-snapshot",
    "file-history-delta",
    "atis-latch",
    "bridge-session",
    "api-request",
    "api-request-blob",
    "api-request-shape",
    "cost-state",
    "frame-link",
    "artifact-autoreact-ledger",
    "artifact-comment-monitor",
    "pr-link",
    "agent-name",
    "started",
    "launched",
    "failed",
    "result",
    "session-owner",
    "api-request-route",
    "data-flow-records",
    "data-flow-incomplete",
    "tools-used",
    "call-started",
})
_IGNORED_SYSTEM_SUBTYPES = frozenset({
    "stop_hook_summary",
    "local_command",
    "informational",
    "compact_boundary",
    "bridge_status",
    "scheduled_task_fire",
})
#: Ways to derive from a session that carry none of its conversation over: a
#: ``/clear`` starts empty, and a compaction's summary is its own record.
_DERIVED_NOT_CONTINUED = frozenset({"clear", "compact"})


class ClaudeDecoder:
    """Turns each Claude Code JSONL line into canonical records.

    Every record `type` in the corpus (about 200k lines across 1,175 files) is
    classified here; a type this table does not name is ``Unknown``. A decoder
    holds only decoding state: the first session id, agent id, cwd and branch
    seen, the calls started and the calls written, whether a response has
    appeared (a turn-duration or recap with none to describe is ignored, not
    carried to the next response), and the latest response's key.

    | Record | Becomes | Why |
    |---|---|---|
    | `user`, a prompt | PromptRec | A human turn. Injected content (`isMeta`, or a `promptSource` other than typed/queued) stays a prompt with `meta_text` blocks, so it never reaches user-text search. |
    | `user`, with `tool_result` blocks | one ToolResultRec per block | Results pair to their call in either order. A text block beside a result is Ignored (`user:block-beside-tool_result`): four records, the fork directive. |
    | `assistant` | ResponseRec, then one ToolCallRec per `tool_use` block | Chunks of one API message share `message.id` and merge, so a message's usage is counted once. |
    | `system/turn_duration` | PatchRec on the latest response | Wall-clock duration of the turn. |
    | `system/stop_hook_summary` | Ignored | Telemetry of hooks that ran. |
    | `system/local_command` | Ignored | Output of a local slash command, not a model turn. |
    | `system/informational` | Ignored | A notice shown in the UI. |
    | `system/compact_boundary` | Ignored | Marks where compaction happened; the summary that follows is its own user record. |
    | `system/bridge_status` | Ignored | Remote-control banner. |
    | `system/away_summary` | PatchRec on the latest response (`away_summary`) | A recap a model wrote for a person who had been away. It is no turn: no request the logs record holds it. It names the response it follows, so a prompt between the two does not move it. |
    | `system/scheduled_task_fire` | Ignored | A scheduled task fired; its prompt is the user record that follows. |
    | `ai-title` | Meta (`title`) | Re-emitted per turn; the last one wins. |
    | `custom-title` | Meta (`custom_title`) | The name the person gave the session; the last one wins. Its own attribute, so a later `ai-title` does not replace it. |
    | `fork-context-ref` | LineageRec (fork) | The only explicit pointer from a fork to its parent session and the record it forked at. |
    | `derived-from` | One record per session named: LineageRec (fork) for the fork that made this log; else Ignored (`derived-from:<via>`) or Unknown (`derived-from:<via>`) | See Lineage, below. |
    | `continued-in` | Meta (`continued_in`), or Ignored (`continued-in:self`) | The session a fork carried this conversation into. That session's own log states the link back; this log may be the only one present. |
    | `attachment` | Ignored (`attachment:<subtype>`) | Context the harness showed the model (reminders, listings, hook output, file snapshots), not a turn. 45 subtypes. One is a known omission, below. |
    | `attachment`, a human `queued_command` | Ignored (`attachment:queued_command:human-prompt`) | A message the user typed while a turn ran: delivered to the model inside the turn, and recorded only here (29 in the corpus, none repeated as a user record). Not stored today, as before the port; named apart so the ledger counts it rather than hiding it among the harness's own context. Storing it would add a prompt in mid-turn, which is its own change. |
    | `last-prompt` | Ignored | Restates the latest prompt, which is its own user record. |
    | `mode` | Ignored | UI mode toggle. |
    | `permission-mode` | Ignored | Permission mode toggle. |
    | `queue-operation` | Ignored | Input-queue bookkeeping; a delivered prompt arrives as its own user record or a `queued_command` attachment. |
    | `file-history-snapshot` | Ignored | File backups for rewind. |
    | `file-history-delta` | Ignored | File backups for rewind. |
    | `atis-latch` | Ignored | Client feature latch; no conversation content. |
    | `bridge-session` | Ignored | Remote-control bookkeeping. |
    | `api-request` | Ignored | Request debugging: parameters of an API call. |
    | `api-request-blob` | Ignored | Request debugging: content-addressed pieces of an API call. |
    | `api-request-shape` | Ignored | Request debugging: the shape behind a request hash. |
    | `cost-state` | Ignored | Client-computed running cost; the cost model prices from tokens. |
    | `frame-link` | Ignored | Link to a published artifact frame. |
    | `artifact-autoreact-ledger` | Ignored | Artifact comment-monitor state. |
    | `artifact-comment-monitor` | Ignored | Artifact comment-monitor state. |
    | `pr-link` | Ignored | The pull request a session is linked to; not stored today. |
    | `agent-name` | Ignored | The session's agent name; not stored today. |
    | `started` | Ignored | Workflow run journal; the child's transcript is its own file. |
    | `launched` | Ignored | Workflow run journal; the child's transcript is its own file. |
    | `failed` | Ignored | Workflow run journal; the child's transcript is its own file. |
    | `result` | Ignored | Workflow run journal; the child's transcript is its own file. |
    | `session-owner` | Ignored | The account and organization ids the session ran under. |
    | `api-request-route` | Ignored | Request debugging: which provider and kind of credential requests went to. |
    | `data-flow-records` | Ignored | Which tools, servers and sessions each response's data came from, by id. |
    | `data-flow-incomplete` | Ignored | Number codes about `data-flow-records`; no text. |
    | `tools-used` | Ignored | A list of tool names, with no input, result or time; each call is its own record. |
    | `call-started` | Ignored | Written when a call starts, before the `tool_use` block that states the same call. A call whose block the log never gets is not stored today (LATER-8): `finish()` counts it as Ignored (`call-started:no-tool_use`). |

    Identity. The first ``sessionId`` and the first ``agentId`` on any user or
    assistant record name the conversation: ``claude_code::<sessionId>``, plus
    ``::agent::<agentId>`` for a sub-agent file. Claude Code writes both on every
    record, but a file that states them on different records still gets one
    name, so it is stated once, by ``finish()``, from all of them. A file with no
    ``sessionId`` anywhere is named for its stem. A sub-agent's lineage names
    the session it ran in; a fork's lineage names the parent and the record it
    forked at. The assembler keeps both, as they are different relations (a
    forked sub-agent is both), and peek's sub-agent identity reads the first.

    Lineage. ``derived-from`` lists every session whose data reached this one,
    oldest first, and is written again, longer, as the list grows. Only a
    ``fork`` copies the other session's records, so only a fork is lineage. A
    fork starts from its parent's list, so the last one named is this log's own
    and an earlier one is the parent's. A ``clear`` starts empty, a ``compact``
    names the session itself or the one cleared, a ``launch`` that names no
    session has nothing to link, and a ``resume`` of the fork's parent is that
    fork. A ``resume`` of any other session stays Unknown: the one log that has
    it holds no record of the session named.

    Time. Only user and assistant records state a time, so conversation bounds
    are the first and last of those. Every other record is given none: a hook
    summary or queue entry is not part of the conversation's span.
    """

    def __init__(self, bundle: Bundle):
        self._path = bundle.path
        self._meta = bundle.side.get("meta")
        self._seen_message = False
        self._session_id: str | None = None
        self._agent_id: str | None = None
        self._cwd: str | None = None
        self._branch: str | None = None
        self._responded = False
        self._response_key: str | None = None
        self._started: set[str] = set()
        self._written: set[str] = set()

    def decode(self, unit: dict) -> list[Record]:
        kind = unit.get("type")
        if not isinstance(kind, str):
            return [Unknown(reason="no type")]
        if kind in ("user", "assistant"):
            return self._message(unit)
        if kind == "system":
            return [self._system(unit)]
        if kind == "ai-title":
            title = unit.get("aiTitle")
            if not title:
                return [Ignored(reason="ai-title:empty")]
            return [Meta(attributes={"title": str(title)})]
        if kind == "custom-title":
            title = unit.get("customTitle")
            if not title:
                return [Ignored(reason="custom-title:empty")]
            return [Meta(attributes={"custom_title": str(title)})]
        if kind == "fork-context-ref":
            parent = unit.get("parentSessionId")
            if not parent:
                return [Unknown(reason="fork-context-ref:no-parent")]
            anchor = unit.get("parentLastUuid")
            return [LineageRec(at=None, kind="fork", parent=f"{NAME}::{parent}", anchor=anchor or None)]
        if kind == "derived-from":
            return _derived_from(unit)
        if kind == "continued-in":
            return [self._continued_in(unit)]
        if kind == "attachment":
            attachment = unit.get("attachment")
            subtype = attachment.get("type") if isinstance(attachment, dict) else None
            if isinstance(attachment, dict) and subtype == "queued_command" and _is_human_prompt(attachment):
                return [Ignored(reason="attachment:queued_command:human-prompt")]
            return [Ignored(reason=f"attachment:{subtype}" if subtype else "attachment")]
        if kind == "call-started" and isinstance(call_id := unit.get("toolUseId"), str):
            self._started.add(call_id)
        if kind in _IGNORED_TYPES:
            return [Ignored(reason=kind)]
        return [Unknown(reason=f"type:{kind}")]

    def finish(self) -> list[Record]:
        """What only the end of the file settles: the conversation's name, and which started calls it never wrote.

        The name is the whole file's decision (the first sessionId and the first
        agentId, wherever each appears), so it is stated once, here. Content
        that arrived earlier belongs to the conversation this names.

        An old log whose records carry no ``gitBranch`` states no branch.
        Reading one from the cwd's live git state is the caller's to do after
        assembly, because decoding never runs git.
        """
        out: list[Record] = []
        if self._seen_message:
            out.append(Session(external_id=self._external_id()))
            if self._agent_id:
                out.extend(self._sidecar())
                if self._session_id:
                    out.append(LineageRec(at=None, kind="subagent", parent=f"{NAME}::{self._session_id}"))
        out.extend(Ignored(reason="call-started:no-tool_use") for _ in self._started - self._written)
        return out

    def _continued_in(self, unit: dict) -> Record:
        """The session this one goes on in. A copy of the record in that session's own log names itself, and is no link."""
        target = unit.get("continuedInSessionId")
        if not isinstance(target, str) or not target:
            return Unknown(reason="continued-in:no-session")
        if target in (unit.get("sessionId"), self._path.stem):
            return Ignored(reason="continued-in:self")
        return Meta(attributes={"continued_in": f"{NAME}::{target}"})

    def _system(self, unit: dict) -> Record:
        subtype = unit.get("subtype")
        if subtype == "turn_duration":
            duration = unit.get("durationMs")
            if duration is None:
                return Ignored(reason="system:turn_duration:no-duration")
            if not self._responded:
                return Ignored(reason="system:turn_duration:no-response")
            return PatchRec(at=None, attributes={"turn_duration_ms": str(duration)})
        if subtype == "away_summary":
            recap = unit.get("content")
            if not isinstance(recap, str) or not recap:
                return Ignored(reason="system:away_summary:empty")
            if not self._responded:
                return Ignored(reason="system:away_summary:no-response")
            return PatchRec(at=None, attributes={"away_summary": recap}, target_key=self._response_key)
        if subtype in _IGNORED_SYSTEM_SUBTYPES:
            return Ignored(reason=f"system:{subtype}")
        return Unknown(reason=f"system:{subtype}")

    def _message(self, unit: dict) -> list[Record]:
        out = self._context(unit)
        role = effective_role(unit)
        message = unit.get("message")
        message = message if isinstance(message, dict) else {}
        raw_at = unit.get("timestamp")
        at = raw_at if isinstance(raw_at, str) and raw_at else None
        blocks = _normalize_content(message.get("content"))
        if role == "user":
            out.extend(self._user(unit, at, blocks))
        elif role == "assistant":
            out.extend(self._assistant(unit, message, at, blocks))
        else:
            out.append(Ignored(reason=f"role:{role}"))
        return out

    def _context(self, unit: dict) -> list[Record]:
        """The workspace and branch this record states, the first time each is stated.

        The session's name is not stated here: ``sessionId`` and ``agentId`` may
        each first appear on a different record, and a name stated early cannot
        be corrected, so ``finish()`` states it from all of them.
        """
        self._seen_message = True
        self._session_id = self._session_id or unit.get("sessionId") or None
        self._agent_id = self._agent_id or unit.get("agentId") or None
        cwd = None if self._cwd else unit.get("cwd") or None
        branch = None if self._branch else unit.get("gitBranch") or None
        self._cwd = self._cwd or cwd
        self._branch = self._branch or branch
        return [Meta(workspace_path=cwd, branch=branch)] if cwd or branch else []

    def _external_id(self) -> str:
        external_id = f"{NAME}::{self._session_id or self._path.stem}"
        return f"{external_id}::agent::{self._agent_id}" if self._agent_id else external_id

    def _sidecar(self) -> list[Record]:
        """Sub-agent type and description from the `agent-<id>.meta.json` beside the transcript.

        The sidecar authoritatively binds this agentId to {agentType, description};
        the child JSONL itself carries no type, and reconstructing it from the
        spawning parent's tool_call (which has no agentId key) is a lossy join.
        Absent for top-level sessions and for historical sub-agents whose sidecar
        rotated off disk before ingest: both degrade silently to no attribute.
        """
        meta = _read_subagent_meta(self._meta)
        if meta is None:
            return []
        attributes: dict[str, str] = {}
        if agent_type := meta.get("agentType"):
            attributes["subagent_type"] = str(agent_type)
        if description := meta.get("description"):
            attributes["agent_description"] = str(description)
        return [Meta(attributes=attributes)] if attributes else []

    def _user(self, unit: dict, at: str | None, blocks: list) -> list[Record]:
        results = [b for b in blocks if isinstance(b, dict) and b.get("type") == "tool_result"]
        if results:
            return self._tool_results(unit, at, blocks, results)
        injected = _is_injected_user_record(unit)
        content: list[ContentBlock] = []
        for block in blocks:
            content_block = parse_block(block)
            if injected and "text" in content_block.content:
                content_block = hide_from_text_search(content_block, unit.get("promptSource") or "isMeta")
            content.append(content_block)
        uuid = unit.get("uuid")
        return [PromptRec(at=at, content=content, external_id=f"{NAME}::{uuid}" if uuid else None)]

    def _tool_results(self, unit: dict, at: str | None, blocks: list, results: list[dict]) -> list[Record]:
        structured = _tool_use_result_attributes(unit.get("toolUseResult")) if len(results) == 1 else {}
        out: list[Record] = []
        for block in results:
            call_id = block.get("tool_use_id")
            if not call_id:
                out.append(Unknown(reason="tool_result:no-tool_use_id"))
                continue
            content = block.get("content")
            attributes = dict(structured)
            if isinstance(content, str) and (match := _BASH_BG_ID_RE.match(content)):
                attributes[BACKGROUND_TASK_ID_ATTRIBUTE] = match.group(1)
            out.append(
                ToolResultRec(
                    at=at,
                    call_id=call_id,
                    result={"content": content},
                    status="error" if block.get("is_error") else "success",
                    attributes=attributes,
                )
            )
        if len(results) != len(blocks):
            out.append(Ignored(reason="user:block-beside-tool_result"))
        return out

    def _assistant(self, unit: dict, message: dict, at: str | None, blocks: list) -> list[Record]:
        usage, usage_details = _usage_snapshot(message.get("usage"))
        message_id = message_id_of(unit)
        uuid = unit.get("uuid")
        self._responded = True
        self._response_key = message_id
        out: list[Record] = [
            ResponseRec(
                at=at,
                content=[parse_block(b) for b in blocks],
                external_id=f"{NAME}::{uuid}" if uuid else None,
                key=message_id,
                model=message.get("model"),
                usage=usage,
                usage_details=usage_details,
            )
        ]
        for block in blocks:
            if not (isinstance(block, dict) and block.get("type") == "tool_use"):
                continue
            call_id = block.get("id")
            if isinstance(call_id, str):
                self._written.add(call_id)
            name = block.get("name", "unknown")
            raw_input = block.get("input")
            tool_input = raw_input if isinstance(raw_input, dict) else {}
            attributes: dict[str, str] = {}
            if name == "BashOutput" and tool_input.get("bash_id"):
                attributes[BACKGROUND_TASK_ID_ATTRIBUTE] = str(tool_input["bash_id"])
            out.append(
                ToolCallRec(
                    at=at,
                    name=name,
                    input=tool_input,
                    call_id=call_id or None,
                    parent_key=message_id,
                    attributes=attributes,
                )
            )
        return out


read = read_jsonl
decoder = ClaudeDecoder


def default_session(bundle: Bundle) -> Session:
    """The conversation of a file that names no session of its own."""
    return Session(external_id=f"{NAME}::{bundle.path.stem}")


def _derived_from(unit: dict) -> list[Record]:
    """One record per session a ``derived-from`` names (see Lineage in :class:`ClaudeDecoder`)."""
    sessions = unit.get("sessions")
    if not isinstance(sessions, list) or not sessions:
        return [Unknown(reason="derived-from:no-sessions")]
    links = [_derivation(session) for session in sessions]
    forks = [i for i, (via, parent) in enumerate(links) if via == "fork" and parent]
    own = forks[-1] if forks else None
    out: list[Record] = []
    for i, (via, parent) in enumerate(links):
        if i == own:
            out.append(LineageRec(at=None, kind="fork", parent=f"{NAME}::{parent}"))
        elif (
            via in _DERIVED_NOT_CONTINUED
            or i in forks
            or (via == "launch" and parent is None)
            or (via == "resume" and own is not None and parent == links[own][1])
        ):
            out.append(Ignored(reason=f"derived-from:{via}"))
        else:
            out.append(Unknown(reason=f"derived-from:{via}"))
    return out


def _derivation(session) -> tuple[str | None, str | None]:
    """How a ``derived-from`` entry derives, and the Claude Code session it names, if it names one."""
    if not isinstance(session, dict):
        return None, None
    named = session.get("id") if session.get("type") == "claude_code_session" else None
    via = session.get("via")
    return via if isinstance(via, str) else None, named if isinstance(named, str) and named else None


def _normalize_content(content) -> list:
    """Normalize content to a list of blocks.

    Content can be:
    - None -> []
    - A string -> [{"type": "text", "text": string}]
    - A list of blocks -> as-is
    """
    if content is None:
        return []
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    if isinstance(content, list):
        return content
    return []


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
    side_inputs=side_inputs,
    native=native,
    tool_aliases=TOOL_ALIASES,
)
