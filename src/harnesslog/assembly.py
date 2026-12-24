"""The shared assembler: canonical records in, conversations and a ledger out.

In the driving section at the end, a decode reads a
:class:`~harnesslog.harness.Bundle` rather than opening a path. Every record
carries its :class:`~harnesslog.lines.At` address and the line it came from,
and the ledger accounts for every line and names every input (see
:class:`Ledger`). The inputs and the cache key over them live in
:mod:`harnesslog.cachekey`.

Every adapter used to carry four jobs in one stateful ``parse()``: decoding its
format, deciding conversation identity, building the Prompt -> Response tree,
and deciding what to keep. Only the first is tool-specific. This module owns
the other three, once, for every adapter that decodes to
:mod:`harnesslog.records`.

The pipeline is ``read -> decode -> assemble``:

- ``harness.read(bundle)`` yields raw units, each with its first line. A unit it
  cannot parse is yielded as :class:`~harnesslog.records.Malformed`, never skipped.
- ``decoder.decode(unit)`` returns the records that unit means. An empty
  return becomes :class:`~harnesslog.records.Unknown`, so decoding is total
  by construction: no unit can vanish between the reader and the ledger.
  ``decoder.finish()``, if defined, returns records only the end of the stream
  can produce.
- :class:`Assembler` places each record and gives it one
  :class:`~harnesslog.records.Disposition`.

Placement rules, which are the decisions the adapters each used to make alone:

- **Orphans.** A response (or a tool call with no response to hold it) that
  arrives before any prompt goes to ``Conversation.preamble`` and is stored
  with no parent. It is never dropped, and no prompt is invented for it.
- **Containers.** A tool call with no response since the last prompt gets an
  empty response to hold it; the ledger counts each one as ``synthesized``.
- **Merge.** A prompt or response whose ``key`` was already seen in this
  conversation merges into that event (content appended, usage snapshot
  replaced, first id and timestamp kept; a response lists the ids it absorbed
  in ``merged_external_ids``). A response key last seen in an earlier turn
  opens a new event instead, because a prompt ends the turn: Claude Code
  continues one message across a harness-injected record, which is a prompt.
  The message's snapshot stays on the event that opened it, so one message is
  counted once.
- **Pairing.** A tool result patches the earliest open call with its
  ``call_id``, wherever that call is; a result that arrives first waits for
  its call. A non-final result updates the call and leaves it open. A result
  still waiting at the end is an ``ORPHAN``. A call keeps the time it was
  made; the result's time is its ``completed_at`` attribute. Calls sharing a
  ``call_id`` are distinct events: the second and later take ``<id>:<rank>``
  as their ``external_id`` (the form the v4 migration gave duplicates) and
  state their rank as ``call_occurrence``, which tells them from a legacy alias.
- **Usage.** Snapshots (on a response) replace; increments (``UsageRec``) sum.
  An unkeyed increment or patch waits for the next response when none has
  arrived since the latest prompt.
- **Explicit keys are never redirected.** A tool call, increment or patch
  naming a key not yet seen waits for that response; if it never appears the
  record is an ``ORPHAN``, not attached to some other response.
- **Time.** Every record's timestamp is evidence, including records that
  create no event. An undated event takes the nearest earlier time, or
  failing that the nearest later one, and the bounds span all of them.
  Parsing never reads the wall clock, so it is a pure function of the source.
- **Identity.** ``Session`` records open conversations; a restated
  ``Session`` fills only what is still unknown, and the keys it names as
  superseded or inherited accumulate onto the conversation's fields of those
  names, so ingest can adopt the row stored under an id the adapter no longer
  uses. A source with no ``Session``
  uses the caller's ``default_session``, whose fields sit beneath anything
  the stream stated; with neither, assembly fails loudly. ``ended_at`` is
  inferred from event times unless a Session says the source cannot know it
  (``infer_end=False``).
- **Lineage.** A conversation has at most one parent per relation: where it
  ran (``subagent``) and what it continues (``fork``, ``resume``, ``branch``),
  so a forked subagent keeps both. Each becomes a ``Conversation.lineage`` link
  (one ``conversation_links`` row); a second of the same relation is
  ``IGNORED``, and so is a link that names the conversation itself. The name is
  settled only at the end, so links are placed there. The parent stays the
  source's identity string: resolving it to a stored conversation is a read-time
  join, not something assembly can know.
- **Arrival order.** A tool call takes its pairing slot and lends its time
  when it arrives, even if its parent response appears later; waiting
  records apply in the order they arrived. Model and provider inherited
  from ``Meta`` context yield to a later chunk that states them.
- **Recorded order.** Every event is numbered, from 0, in the order it first
  arrived (``sequence``); storage persists that number. Parent links decide
  which events belong together, never the order between them: interleaved
  responses keep the order their calls were made in.
"""

from __future__ import annotations

import json
from collections import Counter, deque
from collections.abc import Callable, Hashable, Iterable, Iterator
from dataclasses import dataclass, field
from typing import Any, NamedTuple

from harnesslog._lift import DecodeError, to_utc
from harnesslog.cachekey import inputs
from harnesslog.harness import Bundle, Decoder, SessionKey
from harnesslog.lines import At, Line
from harnesslog.records import (
    Disposition,
    Ignored,
    LineageRec,
    Malformed,
    Meta,
    PatchRec,
    PromptRec,
    Record,
    ResponseRec,
    Session,
    SessionUsageRec,
    ToolCallRec,
    ToolResultRec,
    Unknown,
    UsageRec,
)
from harnesslog.tree import (
    CALL_OCCURRENCE_ATTRIBUTE,
    CONTAINMENT_KINDS,
    MERGED_EXTERNAL_IDS_ATTRIBUTE,
    ContentBlock,
    Conversation,
    HarnessInfo,
    Lineage,
    Prompt,
    Response,
    SessionModelUsage,
    ToolCall,
    Usage,
)


class AssemblyError(DecodeError):
    """A decoder produced records the assembler cannot interpret (a decoder bug)."""


@dataclass
class Ledger:
    """What became of every unit and record from one source.

    ``units`` counts what the reader yielded. ``dispositions`` counts records by
    ``(record type, disposition)``; ``reasons`` counts the named reasons behind
    IGNORED, UNKNOWN and ORPHAN. Every record has exactly one disposition, and
    every unit produced at least one record, so ``records == sum(dispositions)``
    and nothing the source held is unaccounted for.

    Two fields are harnesslog's own. ``lines`` accounts for every line of a
    source read as lines: ``unit`` (it starts a unit), ``malformed`` (it could
    not be parsed, and became an Unknown), ``erased`` (``Line.data is None``),
    ``blank``, ``continued`` (inside a unit that spans lines: Aider's markdown),
    ``unread`` (not blank, and no unit began at or before it: Aider reads
    nothing from a file not named as a history file) and ``held`` (the
    unterminated tail, not decoded). All but ``held`` sum to the lines read.
    ``inputs`` names every input the decode read, as ``(role, sha256, size)``:
    ``primary`` for the source's live lines, ``erased`` (when any line is
    erased) for the erased line numbers, then ``side:<role>`` for each side role
    and ``fact:<name>`` for each extracted fact.
    """

    units: int = 0
    records: int = 0
    dispositions: Counter[tuple[str, Disposition]] = field(default_factory=Counter)
    reasons: Counter[tuple[Disposition, str]] = field(default_factory=Counter)
    synthesized: int = 0
    empty_conversations: int = 0
    lines: Counter[str] = field(default_factory=Counter)
    inputs: tuple[tuple[str, str | None, int], ...] = ()

    def record(self, rec: Record, disposition: Disposition, reason: str | None = None) -> None:
        self.dispositions[(type(rec).__name__, disposition)] += 1
        if reason is not None:
            self.reasons[(disposition, reason)] += 1

    def count(self, disposition: Disposition) -> int:
        return sum(n for (_, d), n in self.dispositions.items() if d == disposition)

    @property
    def disposed(self) -> int:
        return sum(self.dispositions.values())

    def merge(self, other: Ledger) -> None:
        self.units += other.units
        self.records += other.records
        self.dispositions.update(other.dispositions)
        self.reasons.update(other.reasons)
        self.synthesized += other.synthesized
        self.empty_conversations += other.empty_conversations
        self.lines.update(other.lines)


@dataclass
class Assembly:
    conversations: list[Conversation]
    ledger: Ledger
    #: The session key the source's path carries: None when the path names no one session (Aider, OpenCode),
    #: or when assembled without a bundle.
    key: SessionKey | None = None

    @property
    def key_disagreements(self) -> list[str]:
        """The ids of conversations that name a session other than :attr:`key`, and not an agent of that session.

        The path's key stays the source's identity; what the content states is
        each conversation's ``external_id``, kept as the log spells it. A Claude
        Code sub-agent whose records first state another session (a fork) is
        the known case. Empty when there is no key or every conversation agrees.
        """
        if self.key is None:
            return []
        own = (self.key.harness, self.key.sid)
        return [
            c.external_id
            for c in self.conversations
            if (stated := stated_key(c.external_id)) != self.key and (stated.harness, stated.parent) != own
        ]


def stated_key(external_id: str) -> SessionKey:
    """The session key a conversation id states: ``<harness>::<sid>``, or
    ``<harness>::<session>::agent::<agent>`` for a sub-agent (sid ``<session>.<agent>``, parent ``<session>``)."""
    harness, _, rest = external_id.partition("::")
    session, agent_sep, agent = rest.partition("::agent::")
    if agent_sep:
        return SessionKey(harness, f"{session}.{agent}", session)
    return SessionKey(harness, rest)


@dataclass
class _Usage:
    """A response's usage, kept as its two parts so neither clobbers the other.

    The stored total is ``snapshot + increments``: merging a chunk replaces the
    snapshot, an increment adds to the increments, and the response's
    ``usage`` and usage-detail attributes are rewritten from both each time.
    A detail key a replaced snapshot no longer carries is removed.
    """

    snapshot: Usage | None = None
    snapshot_details: dict[str, int] = field(default_factory=dict)
    increments: Usage | None = None
    increment_details: dict[str, int] = field(default_factory=dict)
    written: set[str] = field(default_factory=set)

    def write(self, response: Response) -> None:
        total: Usage | None = None
        for u in (self.snapshot, self.increments):
            if u is not None:
                total = _add_usage(total, u)
        response.usage = total
        keys = self.snapshot_details.keys() | self.increment_details.keys()
        for k in self.written - keys:
            response.attributes.pop(k, None)
        for k in keys:
            response.attributes[k] = str(self.snapshot_details.get(k, 0) + self.increment_details.get(k, 0))
        self.written = set(keys)


class _Markers:
    """The ``tool_use`` markers of a response, by the call id each names, in the order of its content.

    A log can repeat one call id a hundred thousand times, so no repeat may
    read them all again: content is only ever added at the end, and is read
    once, on from where the last look stopped.
    """

    def __init__(self) -> None:
        self._read = 0
        self._at: dict[Any, deque[int]] = {}

    def relabel(self, content: list[ContentBlock], call_id: str, rank: int, identity: str) -> None:
        """Name ``identity`` in the marker that ``rank`` others before it name ``call_id``, if there is one."""
        for i in range(self._read, len(content)):
            block = content[i]
            if block.block_type == "tool_use" and isinstance(block.content, dict):
                named = block.content.get("id")
                if isinstance(named, Hashable) and named == named:  # a list and NaN are no call's id
                    self._at.setdefault(named, deque()).append(i)
        self._read = len(content)
        found = self._at.get(call_id)
        if found is None or rank >= len(found):
            return
        at = found[rank]
        del found[rank]
        content[at] = ContentBlock(content[at].block_type, {**content[at].content, "id": identity})
        self._at[identity] = deque(sorted((at, *self._at.get(identity, ()))))


@dataclass
class _ResponseState:
    """A response under construction.

    ``from_context`` names the fields (model, provider) taken from ``Meta``
    rather than stated by the response, which a later chunk may still state.
    """

    response: Response
    usage: _Usage = field(default_factory=_Usage)
    from_context: set[str] = field(default_factory=set)
    merged_ids: dict[str, None] = field(default_factory=dict)
    markers: _Markers = field(default_factory=_Markers)

    def replace_snapshot(self, rec: ResponseRec) -> None:
        if rec.usage is not None or rec.usage_details:
            self.usage.snapshot, self.usage.snapshot_details = rec.usage, dict(rec.usage_details)
            self.usage.write(self.response)

    def add_increment(self, rec: UsageRec) -> None:
        self.usage.increments = _add_usage(self.usage.increments, rec.usage)
        for k, v in rec.usage_details.items():
            self.usage.increment_details[k] = self.usage.increment_details.get(k, 0) + v
        self.usage.write(self.response)


@dataclass
class _CallState:
    """A tool call and the results applied to it before it was placed under a response."""

    rec: ToolCallRec
    call: ToolCall
    placed: bool = False
    held_results: list[ToolResultRec] = field(default_factory=list)


@dataclass
class _Pending:
    """A record waiting for a response, and what it does to that response.

    ``seq`` is its arrival order: waiting records from different queues are
    applied in the order they arrived, so later-wins holds across them.
    """

    seq: int
    rec: Record
    apply: Callable[[_ResponseState], None]


class _Time(NamedTuple):
    """A record's own timestamp, evidence of when things happened."""

    at: str


class _Undated(NamedTuple):
    """An event that stated no time and takes one from its neighbours."""

    event: Prompt | Response


class _Build:
    """One conversation under construction."""

    def __init__(self) -> None:
        self.external_id: str | None = None
        self.started_at: str | None = None
        self.ended_at: str | None = None
        self.infer_end: bool | None = None
        self.workspace_path: str | None = None
        self.branch: str | None = None
        self.attributes: dict[str, str] = {}
        self.session_usage: list[SessionModelUsage] = []
        self.model: str | None = None
        self.provider: str | None = None

        self.prompts: list[Prompt] = []
        self.preamble: list[Response] = []
        self.prompts_by_key: dict[str, Prompt] = {}
        self.responses_by_key: dict[str, _ResponseState] = {}
        self.key_turn: dict[str, int] = {}
        self.snapshot_owner: dict[str, _ResponseState] = {}
        self.merged: list[_ResponseState] = []
        self.latest_response: _ResponseState | None = None
        self.response_since_prompt = False
        self.seq = 0
        self.ordinal = 0
        # Each call's identity, and the response it is placed under.
        self.call_ids: dict[str, Response | None] = {}
        self.ranks: dict[str, int] = {}  # the last rank given for a call id that came more than once

        self.unresulted: dict[str, deque[_CallState]] = {}
        self.early_results: dict[str, deque[ToolResultRec]] = {}
        self.waiting: list[_Pending] = []
        self.waiting_for_key: dict[str, list[_Pending]] = {}
        self.calls_for_key: dict[str, list[_CallState]] = {}
        self.lineage: list[LineageRec] = []
        self.superseded_external_ids: list[str] = []
        self.inherited_external_ids: list[str] = []

        self.timeline: list[_Time | _Undated] = []

    @property
    def empty(self) -> bool:
        return not self.prompts and not self.preamble and not self.session_usage

    def next_seq(self) -> int:
        self.seq += 1
        return self.seq

    def next_ordinal(self) -> int:
        """The position of the next event in arrival order."""
        self.ordinal += 1
        return self.ordinal - 1

    def call_identity(self, call_id: str) -> tuple[str, int]:
        """The event identity of a call and its rank: the ``call_id``, suffixed from the second occurrence on."""
        rank, identity = self.ranks.get(call_id, 1), call_id
        while identity in self.call_ids:  # as another call may bear it by its own id, ``x:2``
            rank += 1
            identity = f"{call_id}:{rank}"
        if rank > 1:
            self.ranks[call_id] = rank
        self.call_ids[identity] = None
        return identity, rank

    def note_time(self, at: str | None) -> None:
        if at is not None:
            self.timeline.append(_Time(at))

    def date(self, event: Prompt | Response, at: str | None) -> None:
        self.timeline.append(_Time(at) if at is not None else _Undated(event))

    def snapshot_holder(self, key: str | None, state: _ResponseState) -> _ResponseState:
        """The response a message's usage snapshot lives on: the first that opened its key."""
        return state if key is None else self.snapshot_owner.setdefault(key, state)


class Assembler:
    """Places records into conversations; one instance per source."""

    def __init__(self, harness: HarnessInfo, *, default_session: Session | None = None):
        self.harness = harness
        self.default_session = default_session
        self.ledger = Ledger()
        self.conversations: list[Conversation] = []
        self._build: _Build | None = None

    def feed(self, rec: Record) -> None:
        self.ledger.records += 1
        handler = self._HANDLERS.get(type(rec))
        if handler is None:
            raise AssemblyError(f"decoder returned a non-record: {rec!r}")
        handler(self, rec)

    def finish(self) -> Assembly:
        self._close()
        if self.ledger.disposed != self.ledger.records:
            raise AssemblyError(
                f"ledger out of balance: {self.ledger.records} records, {self.ledger.disposed} dispositions"
            )
        return Assembly(self.conversations, self.ledger)

    def _current(self) -> _Build:
        if self._build is None:
            self._build = _Build()
        return self._build

    def _close(self) -> None:
        build = self._build
        self._build = None
        if build is None:
            return
        for pending in build.waiting:
            self.ledger.record(pending.rec, Disposition.ORPHAN, "nothing to attach to")
        for pendings in build.waiting_for_key.values():
            for pending in pendings:
                self.ledger.record(pending.rec, Disposition.ORPHAN, "target key never appeared")
        for calls in build.calls_for_key.values():
            for state in calls:
                self.ledger.record(state.rec, Disposition.ORPHAN, "parent key never appeared")
                for res in state.held_results:
                    self.ledger.record(res, Disposition.ORPHAN, "its call was never placed")
        for results in build.early_results.values():
            for res in results:
                self.ledger.record(res, Disposition.ORPHAN, "tool result with no call")
        for state in build.merged:
            state.response.attributes[MERGED_EXTERNAL_IDS_ATTRIBUTE] = json.dumps(list(state.merged_ids))
        default = self.default_session
        external_id = build.external_id or (default.external_id if default else None)
        lineage = self._place_lineage(build.lineage, external_id)
        if build.empty:
            self.ledger.empty_conversations += 1
            return

        if external_id is None:
            raise AssemblyError("the decoder produced events but no Session, and no default_session was given")
        started_at = build.started_at or (default.started_at if default else None)
        ended_at = build.ended_at or (default.ended_at if default else None)
        infer_end = build.infer_end if build.infer_end is not None else (default.infer_end if default else True)

        times = _fill_timestamps(build.timeline)
        if not times:
            fallback = started_at or ended_at
            if fallback is None:
                raise AssemblyError(f"no timestamp anywhere in conversation {external_id}")
            for entry in build.timeline:
                if isinstance(entry, _Undated):
                    entry.event.timestamp = fallback
            times = [fallback]
        earliest, latest = _bounds(times)
        self.conversations.append(
            Conversation(
                external_id=external_id,
                harness=self.harness,
                started_at=started_at or earliest,
                ended_at=ended_at or (latest if infer_end else None),
                prompts=build.prompts,
                preamble=build.preamble,
                session_usage=build.session_usage,
                workspace_path=build.workspace_path or (default.workspace_path if default else None),
                branch=build.branch or (default.branch if default else None),
                attributes={**(default.attributes if default else {}), **build.attributes},
                lineage=lineage,
                superseded_external_ids=tuple(old for old in build.superseded_external_ids if old != external_id),
                inherited_external_ids=tuple(old for old in build.inherited_external_ids if old != external_id),
            )
        )

    def _on_session(self, rec: Session) -> None:
        build = self._build
        if build is not None and build.external_id is not None and build.external_id != rec.external_id:
            self._close()
            build = None
        build = build or self._current()
        if build.external_id is None:
            build.external_id = rec.external_id
        build.started_at = build.started_at or rec.started_at
        build.ended_at = build.ended_at or rec.ended_at
        if build.infer_end is None or not rec.infer_end:
            build.infer_end = rec.infer_end
        build.workspace_path = build.workspace_path or rec.workspace_path
        build.branch = build.branch or rec.branch
        for k, v in rec.attributes.items():
            build.attributes.setdefault(k, v)
        for olds, accumulated in (
            (rec.superseded_external_ids, build.superseded_external_ids),
            (rec.inherited_external_ids, build.inherited_external_ids),
        ):
            accumulated.extend(old for old in olds if old not in accumulated)
        self.ledger.record(rec, Disposition.META)

    def _on_meta(self, rec: Meta) -> None:
        build = self._current()
        build.note_time(rec.at)
        build.workspace_path = build.workspace_path or rec.workspace_path
        build.branch = build.branch or rec.branch
        if rec.model is not None:
            build.model = rec.model
        if rec.provider is not None:
            build.provider = rec.provider
        build.attributes.update(rec.attributes)
        self.ledger.record(rec, Disposition.META)

    def _on_session_usage(self, rec: SessionUsageRec) -> None:
        models: set[str] = set()
        for usage in rec.totals:
            if usage.model in models:
                raise AssemblyError(f"SessionUsageRec contains duplicate model {usage.model!r}")
            models.add(usage.model)
        self._current().session_usage = list(rec.totals)
        self.ledger.record(rec, Disposition.META)

    def _on_prompt(self, rec: PromptRec) -> None:
        build = self._current()
        existing = build.prompts_by_key.get(rec.key) if rec.key else None
        if existing is not None:
            existing.content.extend(rec.content)
            build.note_time(rec.at)
            self.ledger.record(rec, Disposition.MERGE)
            return
        prompt = Prompt(
            timestamp=rec.at or "",
            content=list(rec.content),
            external_id=rec.external_id,
            sequence=build.next_ordinal(),
        )
        build.prompts.append(prompt)
        build.date(prompt, rec.at)
        if rec.key:
            build.prompts_by_key[rec.key] = prompt
        build.response_since_prompt = False
        self.ledger.record(rec, Disposition.EVENT)

    def _attach_response(
        self, build: _Build, state: _ResponseState, at: str | None, key: str | None, opened_by: ResponseRec | None
    ) -> None:
        if opened_by is not None:
            self.ledger.record(opened_by, Disposition.EVENT)
        else:
            self.ledger.synthesized += 1
        response = state.response
        if build.prompts:
            build.prompts[-1].responses.append(response)
        else:
            build.preamble.append(response)
        build.date(response, at)
        build.latest_response = state
        build.response_since_prompt = True
        waiting, build.waiting = build.waiting, []
        if key is not None:
            build.responses_by_key[key] = state
            build.key_turn[key] = len(build.prompts)
            waiting += build.waiting_for_key.pop(key, [])
        for pending in sorted(waiting, key=lambda p: p.seq):
            pending.apply(state)
            self.ledger.record(pending.rec, Disposition.PATCH)
        if key is not None:
            for call in build.calls_for_key.pop(key, []):
                self._place_call(build, call, state)

    def _on_response(self, rec: ResponseRec) -> None:
        build = self._current()
        key = rec.key or None
        existing = build.responses_by_key.get(key) if key else None
        if key and existing is not None and build.key_turn[key] == len(build.prompts):
            response = existing.response
            response.content.extend(rec.content)
            if rec.external_id not in (None, response.external_id):
                if not existing.merged_ids:
                    build.merged.append(existing)
                    response.attributes[MERGED_EXTERNAL_IDS_ATTRIBUTE] = ""  # stated once all are known
                existing.merged_ids[rec.external_id] = None
            if rec.model is not None and (response.model is None or "model" in existing.from_context):
                response.model = rec.model
                existing.from_context.discard("model")
            if rec.provider is not None and (response.provider is None or "provider" in existing.from_context):
                response.provider = rec.provider
                existing.from_context.discard("provider")
            response.attributes.update(rec.attributes)
            build.snapshot_holder(key, existing).replace_snapshot(rec)
            build.note_time(rec.at)
            self.ledger.record(rec, Disposition.MERGE)
            return
        state = _ResponseState(
            Response(
                timestamp=rec.at or "",
                content=list(rec.content),
                model=rec.model or build.model,
                provider=rec.provider or build.provider,
                external_id=rec.external_id,
                attributes=dict(rec.attributes),
                sequence=build.next_ordinal(),
            ),
            from_context={
                f
                for f, own, ctx in (("model", rec.model, build.model), ("provider", rec.provider, build.provider))
                if own is None and ctx is not None
            },
        )
        build.snapshot_holder(key, state).replace_snapshot(rec)
        self._attach_response(build, state, rec.at, key, rec)

    def _on_tool_call(self, rec: ToolCallRec) -> None:
        build = self._current()
        call = ToolCall(
            tool_name=rec.name,
            input=rec.input,
            timestamp=rec.at,
            attributes=dict(rec.attributes),
        )
        state = _CallState(rec, call)
        if rec.call_id is not None:
            call.external_id, rank = build.call_identity(rec.call_id)
            if rank > 1:
                call.attributes[CALL_OCCURRENCE_ATTRIBUTE] = str(rank)
        build.note_time(rec.at)
        if rec.call_id is not None:
            early = build.early_results.get(rec.call_id)
            completed = False
            while early and not completed:
                res = early.popleft()
                _apply_result(call, res)
                state.held_results.append(res)
                completed = res.final
            if not early:
                build.early_results.pop(rec.call_id, None)
            if not completed:
                build.unresulted.setdefault(rec.call_id, deque()).append(state)

        if rec.parent_key is not None:
            keyed = build.responses_by_key.get(rec.parent_key)
            if keyed is None:
                call.sequence = build.next_ordinal()
                build.calls_for_key.setdefault(rec.parent_key, []).append(state)
                return
            parent = keyed
        elif build.response_since_prompt and build.latest_response is not None:
            parent = build.latest_response
        else:
            parent = _ResponseState(
                Response(
                    timestamp=rec.at or "", model=build.model, provider=build.provider, sequence=build.next_ordinal()
                )
            )
            self._attach_response(build, parent, rec.at, None, None)
        call.sequence = build.next_ordinal()
        self._place_call(build, state, parent)

    def _place_call(self, build: _Build, state: _CallState, parent: _ResponseState) -> None:
        """Put a call under its response, and give a repeated call's ``tool_use`` marker the call's identity.

        The markers still naming a ``call_id`` stand, in order, for the call
        here that bears that id itself and then for this one (a relabelled call
        took its marker with it), so the marker after that is this call's. A
        marker that has not arrived yet is left alone: the call then follows
        the content, as any call without a marker does.
        """
        rec, call, response = state.rec, state.call, parent.response
        if call.external_id is not None and rec.call_id is not None:
            if call.external_id != rec.call_id:
                rank = 1 if build.call_ids[rec.call_id] is response else 0
                parent.markers.relabel(response.content, rec.call_id, rank, call.external_id)
            build.call_ids[call.external_id] = response
        response.tool_calls.append(call)
        state.placed = True
        self.ledger.record(rec, Disposition.EVENT)
        for res in state.held_results:
            self.ledger.record(res, Disposition.PATCH)

    def _on_tool_result(self, rec: ToolResultRec) -> None:
        build = self._current()
        build.note_time(rec.at)
        calls = build.unresulted.get(rec.call_id)
        if not calls:
            build.early_results.setdefault(rec.call_id, deque()).append(rec)
            return
        state = calls[0]
        _apply_result(state.call, rec)
        if rec.final:
            calls.popleft()
            if not calls:
                del build.unresulted[rec.call_id]
        if state.placed:
            self.ledger.record(rec, Disposition.PATCH)
        else:
            state.held_results.append(rec)

    def _on_usage(self, rec: UsageRec) -> None:
        build = self._current()
        build.note_time(rec.at)
        self._patch_or_wait(build, rec, rec.target_key, lambda state: state.add_increment(rec))

    def _on_patch(self, rec: PatchRec) -> None:
        build = self._current()
        build.note_time(rec.at)
        self._patch_or_wait(
            build, rec, rec.target_key, lambda state: state.response.attributes.update(rec.attributes)
        )

    def _patch_or_wait(self, build: _Build, rec: Record, key: str | None, apply: Callable[[_ResponseState], None]) -> None:
        if key is not None:
            target = build.responses_by_key.get(key)
            if target is None:
                build.waiting_for_key.setdefault(key, []).append(_Pending(build.next_seq(), rec, apply))
                return
        else:
            target = build.latest_response if build.response_since_prompt else None
            if target is None:
                build.waiting.append(_Pending(build.next_seq(), rec, apply))
                return
        apply(target)
        self.ledger.record(rec, Disposition.PATCH)

    def _on_lineage(self, rec: LineageRec) -> None:
        build = self._current()
        build.note_time(rec.at)
        build.lineage.append(rec)

    def _place_lineage(self, recs: list[LineageRec], external_id: str | None) -> tuple[Lineage, ...]:
        """The first link of each relation that names another conversation; the rest are ``IGNORED``."""
        links: dict[bool, Lineage] = {}
        for rec in recs:
            containment = rec.kind in CONTAINMENT_KINDS
            if rec.parent == external_id:
                self.ledger.record(rec, Disposition.IGNORED, "names the conversation itself")
            elif containment in links:
                self.ledger.record(rec, Disposition.IGNORED, "conversation already has a parent")
            else:
                links[containment] = Lineage(kind=rec.kind, parent=rec.parent, anchor=rec.anchor)
                self.ledger.record(rec, Disposition.LINEAGE)
        return tuple(links.values())

    def _on_ignored(self, rec: Ignored) -> None:
        self.ledger.record(rec, Disposition.IGNORED, rec.reason)

    def _on_unknown(self, rec: Unknown) -> None:
        self.ledger.record(rec, Disposition.UNKNOWN, rec.reason)

    _HANDLERS: dict[type, Callable[[Assembler, Any], None]] = {
        Session: _on_session,
        Meta: _on_meta,
        PromptRec: _on_prompt,
        ResponseRec: _on_response,
        ToolCallRec: _on_tool_call,
        ToolResultRec: _on_tool_result,
        UsageRec: _on_usage,
        SessionUsageRec: _on_session_usage,
        PatchRec: _on_patch,
        LineageRec: _on_lineage,
        Ignored: _on_ignored,
        Unknown: _on_unknown,
    }


def _apply_result(call: ToolCall, rec: ToolResultRec) -> None:
    call.result = rec.result
    call.status = rec.status
    call.attributes.update(rec.attributes)
    if rec.at is not None:
        try:
            call.attributes["completed_at"] = to_utc(rec.at).isoformat()
        except (ValueError, OverflowError):
            call.attributes["completed_at"] = rec.at


def _add_usage(a: Usage | None, b: Usage) -> Usage:
    if a is None:
        return Usage(input_tokens=b.input_tokens, output_tokens=b.output_tokens)

    def add(x: int | None, y: int | None) -> int | None:
        return None if x is None and y is None else (x or 0) + (y or 0)

    return Usage(input_tokens=add(a.input_tokens, b.input_tokens), output_tokens=add(a.output_tokens, b.output_tokens))


def _bounds(times: list[str]) -> tuple[str, str]:
    """The earliest and latest of ``times`` by instant, each as the source wrote it (NOW-7).

    Equal instants go to the smaller and the larger string, so the choice does not
    depend on arrival order. A string no instant can be read from counts only
    when none can, and then the order is the strings'.
    """
    keyed = []
    for text in times:
        try:
            keyed.append((to_utc(text), text))
        except (TypeError, ValueError, OverflowError):  # OverflowError: year 9999 west of UTC
            continue
    if not keyed:
        return min(times), max(times)
    return min(keyed)[1], max(keyed)[1]


def _fill_timestamps(timeline: list[_Time | _Undated]) -> list[str]:
    """Give every undated event a timestamp from its neighbours; return every given time.

    The timeline holds each record's own timestamp in arrival order, including
    records that created no event (merged chunks, results, usage, metadata):
    they are evidence of when things happened. An undated prompt or response
    takes the nearest earlier given time, or failing that the nearest later
    one. An undated tool call is not on the timeline and keeps ``None``:
    storage falls back to its response's time.
    """
    given = [entry.at for entry in timeline if isinstance(entry, _Time)]
    if not given:
        return []
    last: str | None = None
    unfilled: list[Prompt | Response] = []
    for entry in timeline:
        if isinstance(entry, _Time):
            last = entry.at
            for e in unfilled:
                e.timestamp = last
            unfilled = []
        elif last is not None:
            entry.event.timestamp = last
        else:
            unfilled.append(entry.event)
    return given


def read_jsonl(bundle: Bundle) -> Iterator[tuple[Line, dict | Malformed]]:
    """Each JSONL line of ``bundle`` with its unit: a dict, or :class:`Malformed`.

    Blank lines are not units. A line that is not JSON, or is JSON but not an
    object, is yielded as ``Malformed`` so the ledger counts it.
    """
    return jsonl_units(bundle.lines)


def jsonl_units(lines: Iterable[Line]) -> Iterator[tuple[Line, dict | Malformed]]:
    """Decode lines from a bundle or a live tail. Each line is decoded on its own:
    a write truncated mid-character spoils only its own line, not the rest.
    Erased lines (``data is None``) are skipped."""
    for line in lines:
        if line.data is None:
            continue
        try:
            stripped = line.data.decode("utf-8").strip()
        except UnicodeDecodeError as e:
            yield line, Malformed(line=line.n, error=str(e))
            continue
        if not stripped:
            continue
        try:
            obj = json.loads(stripped)
        except json.JSONDecodeError as e:
            yield line, Malformed(line=line.n, error=str(e))
            continue
        if isinstance(obj, dict):
            yield line, obj
        else:
            yield line, Malformed(line=line.n, error=f"not an object: {type(obj).__name__}")


def decode(
    units: Iterable[tuple[Line | None, Any]],
    decoder: Decoder,
    *,
    native: Callable[[Any], str | None] | None = None,
) -> Iterator[tuple[At, Record, Line | None]]:
    """Yield ``(at, record, line)`` for every unit, then the decoder's ``finish()``; total by construction.

    A :class:`Malformed` unit becomes ``Unknown`` without reaching the decoder,
    and a unit that decodes to nothing becomes ``Unknown``. ``line`` is the line
    the unit starts on, the raw bytes behind the record. Records from the
    decoder's ``finish()`` are addressed ``At(part="end")`` and carry no line.
    """
    yield from decode_units(units, decoder, native=native)
    finish = getattr(decoder, "finish", None)
    if finish is not None:
        for i, rec in enumerate(finish()):
            yield At("end", None, None, None, i), rec, None


def decode_units(
    units: Iterable[tuple[Line | None, Any]],
    decoder: Decoder,
    *,
    native: Callable[[Any], str | None] | None = None,
    start: int = 0,
) -> Iterator[tuple[At, Record, Line | None]]:
    """:func:`decode` without the end of the stream: units numbered from ``start``, for a live tail."""
    for origin, (line, unit) in enumerate(units, start):
        n, offset = (line.n, line.offset) if line is not None else (None, None)
        if isinstance(unit, Malformed):
            yield At("unit", origin, n, offset, 0), Unknown(reason="malformed"), line
            continue
        own = native(unit) if native is not None else None
        records = decoder.decode(unit)
        if not records:
            yield At("unit", origin, n, offset, 0, own), Unknown(), line
            continue
        for i, rec in enumerate(records):
            yield At("unit", origin, n, offset, i, own), rec, line


def records(bundle: Bundle) -> Iterator[tuple[At, Record, Line | None]]:
    """Every record ``bundle`` decodes to, with its address and raw line, in decode order."""
    return _decode(bundle, bundle.harness.read(bundle))


def conversation_lines(bundle: Bundle) -> dict[str, list[int]]:
    """Which lines of a journal (:attr:`Harness.journal`) hold each conversation, by its external id and in order.

    To erase the conversation is to erase these, all of them. The line that
    names it is not among them: it holds ids and no text, and with it what the
    conversation says later still has its place.
    """
    found: dict[str, list[int]] = {}
    lines: list[int] = []
    names: int | None = None
    for _, rec, line in records(bundle):
        if line is None:
            continue
        if isinstance(rec, Session):
            lines, names = found.setdefault(rec.external_id, []), line.n
        elif line.n != names and lines[-1:] != [line.n]:
            lines.append(line.n)
    return {of: sorted(held) for of, held in found.items()}


def _decode(bundle: Bundle, units: Iterable[tuple[Line | None, Any]]) -> Iterator[tuple[At, Record, Line | None]]:
    h = bundle.harness
    if h.local_time and bundle.tz is None:
        raise ValueError(f"{h.name} writes local wall time: the bundle must name its timezone (tz=...)")
    return decode(units, h.decoder(bundle), native=h.native)


def assemble(bundle: Bundle) -> Assembly:
    """Read, decode and assemble one bundle: its conversations, and a ledger of every line, record and input."""
    h = bundle.harness
    assembler = Assembler(h.info, default_session=h.default_session(bundle) if h.default_session else None)
    malformed: set[int] = set()

    def watch(units: Iterable[tuple[Line | None, Any]]) -> Iterator[tuple[Line | None, Any]]:
        for line, unit in units:
            if line is not None and isinstance(unit, Malformed):
                malformed.add(line.n)
            yield line, unit

    units = 0
    last_origin: int | None = None
    starts: set[int] = set()
    for at, rec, line in _decode(bundle, watch(h.read(bundle))):
        if at.part == "unit" and at.unit != last_origin:
            units += 1
            last_origin = at.unit
            if line is not None and line.n not in malformed:
                starts.add(line.n)
        assembler.feed(rec)
    assembler.ledger.units = units
    assembler.ledger.lines = _line_accounting(bundle, starts, malformed)
    assembler.ledger.inputs = inputs(bundle)
    assembly = assembler.finish()
    assembly.key = bundle.key
    return assembly


def _line_accounting(bundle: Bundle, starts: set[int], malformed: set[int]) -> Counter[str]:
    if not bundle.harness.lines:
        return Counter()
    lines: Counter[str] = Counter({"unit": len(starts), "malformed": len(malformed)})
    first = min(starts, default=None)
    for line in bundle.lines:
        if line.n in starts or line.n in malformed:
            continue
        if line.data is None:
            lines["erased"] += 1
        elif not line.data.strip():
            lines["blank"] += 1
        elif first is not None and line.n > first:
            lines["continued"] += 1
        else:
            lines["unread"] += 1
    if bundle.held:
        lines["held"] += 1
    return +lines

