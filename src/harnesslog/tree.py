"""The assembled session tree: Conversation -> Prompt -> Response -> ToolCall.

Pure data objects, decoupled from any storage. The harness metadata record is
``HarnessInfo``, because ``harnesslog.Harness`` names the decoder descriptor.
"""

from dataclasses import KW_ONLY, dataclass, field


@dataclass
class ContentBlock:
    """A content block within a prompt or response."""
    block_type: str
    content: dict


@dataclass
class Usage:
    """Token usage statistics."""
    input_tokens: int | None = None
    output_tokens: int | None = None


@dataclass(frozen=True)
class SessionModelUsage:
    """An authoritative whole-session snapshot for one model, with cache-inclusive input."""

    model: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    cache_read_tokens: int | None = None
    cache_creation_tokens: int | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.model, str) or not self.model.strip():
            raise ValueError("Session accounting requires a model name")
        for value in (self.input_tokens, self.output_tokens, self.cache_read_tokens, self.cache_creation_tokens):
            if value is not None and (type(value) is not int or value < 0):
                raise ValueError("Session token counts must be nonnegative integers or None")


#: The sole billed model's raw name when it differs from the selected response model.
BILLED_MODEL_ATTRIBUTE = "usage.billed_model"

#: Source-reported per-model usage for a response whose selected model cannot
#: own its whole token total. Keep that total unallocated in billing reports.
UNALLOCATED_MODEL_USAGE_ATTRIBUTE = "usage.unallocated_model_totals"

#: A response whose usage is included in a session snapshot but has no identifiable
#: billed model. Keep its turn observations; reconcile billing at session scope.
SESSION_COVERED_RESPONSE_ATTRIBUTE = "usage.covered_by_session"

#: Unallocated tokens that cannot already be included in named session totals.
UNALLOCATED_SESSION_USAGE_ATTRIBUTE = "usage.unallocated_session_usage"

#: Response attribute listing the external ids of the later chunks merged into
#: it (a JSON list). A merged response keeps its first chunk's id, so a tag a
#: person put on a later chunk finds its event again through this.
MERGED_EXTERNAL_IDS_ATTRIBUTE = "merged_external_ids"

#: Tool-call attribute stating the rank of a call that shares its ``call_id``
#: with an earlier one (2 and up), whose ``external_id`` is ``<id>:<rank>``. It
#: marks that suffix as a distinct call's identity, not a legacy alias of the
#: bare id, so a tag on it follows only an exact match.
CALL_OCCURRENCE_ATTRIBUTE = "call_occurrence"

#: Conversation attribute naming the address of the git remote the session's
#: folder was cloned from, as the harness wrote it down. Names, passwords and
#: tokens in it are taken out, so it may not be enough to fetch with.
GIT_REMOTE_ATTRIBUTE = "git_remote"

#: Tool-call attribute naming the background task a call starts or reads. Every
#: call of one backgrounded operation carries the same value.
BACKGROUND_TASK_ID_ATTRIBUTE = "background_task_id"


@dataclass
class ToolCall:
    """A tool invocation within a response."""
    tool_name: str
    input: dict
    result: dict | None = None
    status: str = "pending"
    external_id: str | None = None
    timestamp: str | None = None
    attributes: dict[str, str] = field(default_factory=dict)
    sequence: int | None = None


@dataclass
class Response:
    """A model response to a prompt."""
    timestamp: str
    content: list[ContentBlock] = field(default_factory=list)
    tool_calls: list[ToolCall] = field(default_factory=list)
    usage: Usage | None = None
    model: str | None = None
    provider: str | None = None
    external_id: str | None = None
    attributes: dict[str, str] = field(default_factory=dict)
    sequence: int | None = None


@dataclass
class Prompt:
    """A user prompt within a conversation."""
    timestamp: str
    content: list[ContentBlock] = field(default_factory=list)
    responses: list[Response] = field(default_factory=list)
    external_id: str | None = None
    sequence: int | None = None


@dataclass
class HarnessInfo:
    """Metadata about the CLI harness that produced the conversation."""
    name: str
    source: str | None = None
    log_format: str | None = None
    display_name: str | None = None


#: Lineage kinds that say where a conversation ran (a subagent runs inside its
#: parent session). Every other kind says what it continues. A conversation has
#: at most one parent of each relation, so a forked subagent keeps both.
CONTAINMENT_KINDS = frozenset({"subagent"})


@dataclass(frozen=True)
class Lineage:
    """A conversation this one belongs to or continues.

    ``kind`` is ``subagent``, ``fork``, ``resume`` or ``branch``. ``parent`` is
    the parent's ``external_id`` as the source spells it (not a stored id: the
    parent may be re-ingested under a new one, or never ingested at all).
    ``anchor`` is the parent record the child continues from, when known.
    """
    kind: str
    parent: str
    anchor: str | None = None


@dataclass
class Conversation:
    """A complete conversation from a harness.

    Top-level domain object representing an interaction session.
    """
    external_id: str
    harness: HarnessInfo
    started_at: str
    prompts: list[Prompt] = field(default_factory=list)
    workspace_path: str | None = None
    branch: str | None = None
    ended_at: str | None = None
    attributes: dict[str, str] = field(default_factory=dict)
    superseded_external_ids: tuple[str, ...] = ()
    inherited_external_ids: tuple[str, ...] = ()
    lineage: tuple[Lineage, ...] = ()
    _: KW_ONLY
    preamble: list[Response] = field(default_factory=list)
    session_usage: list[SessionModelUsage] = field(default_factory=list)

    @property
    def turn_count(self) -> int:
        """Turns: one per prompt, plus the preamble turn when there is a preamble."""
        return len(self.prompts) + (1 if self.preamble else 0)

    def parent(self, kind: str) -> Lineage | None:
        """The lineage link of ``kind``, if this conversation has one."""
        return next((link for link in self.lineage if link.kind == kind), None)
