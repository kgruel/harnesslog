"""Hypothesis stateful differential oracles for Assembler and Follower."""

from __future__ import annotations

import importlib
import json
import os
import sys
import tempfile
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, initialize, precondition, rule

import harnesslog as hl
import harnesslog.tree as T
from harnesslog import assembly, edge
from harnesslog._lift import to_utc
from harnesslog.decoders.claude_code import HARNESS as CLAUDE
from harnesslog.records import Disposition as D

R = importlib.import_module("harnesslog.records")

@dataclass
class _UsageParts:
    snapshot: T.Usage | None = None
    snapshot_details: dict[str, int] = field(default_factory=dict)
    increments: T.Usage | None = None
    increment_details: dict[str, int] = field(default_factory=dict)


H = T.HarnessInfo(name="t", source="test", log_format="jsonl")
TS0 = "2026-01-01T00:00:00Z"
DEFAULT_SESSION = R.Session(external_id="t::default", started_at=TS0, workspace_path="/def", branch="main", attributes={"d": "1"})
KEYS = st.sampled_from([None, "k1", "k2", "k3"])
CALL_IDS = st.sampled_from([None, "c1", "c2", "c1:2"])
UTC_TIMES = ["2026-01-01T00:00:01Z", "2026-01-01T00:00:02Z", "2026-01-01T00:00:05Z", "2026-01-01T00:00:09Z"]
EARLIEST_INSTANT_LATEST_STRING = "2026-01-01T02:00:00+02:00"
SAME_INSTANT_AS_05Z = "2026-01-01T00:00:05.000Z"
NAIVE_READ_AS_UTC = "2026-01-01T00:00:07"
TIMES = st.sampled_from([None, *UTC_TIMES, EARLIEST_INSTANT_LATEST_STRING, SAME_INSTANT_AS_05Z, NAIVE_READ_AS_UTC])
ATTRS = st.dictionaries(st.sampled_from(["a", "b"]), st.sampled_from(["1", "2"]), max_size=2)
USAGES = st.one_of(
    st.none(),
    st.builds(T.Usage, input_tokens=st.one_of(st.none(), st.integers(0, 50)), output_tokens=st.one_of(st.none(), st.integers(0, 50))),
)
DETAILS = st.dictionaries(st.sampled_from(["cache_read_input_tokens", "reasoning_output_tokens"]), st.integers(0, 20), max_size=2)


def _sum_u(a: T.Usage | None, b: T.Usage | None) -> T.Usage | None:
    if a is None or b is None:
        u = b if a is None else a
        return T.Usage(u.input_tokens, u.output_tokens) if u is not None else None
    inp = None if a.input_tokens is None and b.input_tokens is None else (a.input_tokens or 0) + (b.input_tokens or 0)
    out = None if a.output_tokens is None and b.output_tokens is None else (a.output_tokens or 0) + (b.output_tokens or 0)
    return T.Usage(inp, out)


def _split_segments(stream: list[R.Record]) -> list[list[R.Record]]:
    segs, cur, sid = [], [], None
    for rec in stream:
        if isinstance(rec, R.Session):
            if cur and sid is not None and sid != rec.external_id:
                segs.append(cur)
                cur, sid = [], None
            sid = sid or rec.external_id
        cur.append(rec)
    return [*segs, cur] if cur else segs


def _check_segment(seg: list[R.Record], convs_it, disp: Counter, reasons: Counter) -> tuple[int, int]:
    """Independent invariant oracle for one conversation segment."""
    has_build = any(not isinstance(r, (R.Ignored, R.Unknown)) for r in seg)
    sid = started = ended = ws = br = ctx_m = ctx_p = None
    infer_end: bool | None = None
    sup: list[str] = []
    inh_ids: list[str] = []
    s_usage: list[T.SessionModelUsage] = []
    p_keys: set[str] = set()
    p_count = synth = next_cidx = seq = 0
    r_turn, r_slot, snap_slot = {}, {}, {}
    merged_ids: dict[int, list[str]] = {}
    owner_ext: dict[int, str | None] = {}
    r_model: dict[int, tuple[str | None, bool]] = {}
    r_provider: dict[int, tuple[str | None, bool]] = {}
    r_attrs: dict[int, dict[str, str]] = {}
    resp_slots: list[tuple[int, str | None]] = []
    r_since_p, latest = False, None
    u_parts: dict[int, _UsageParts] = {}
    wait_any: list[tuple[int, R.Record]] = []
    wait_key: dict[str, list[tuple[int, R.Record]]] = {}
    used_cids: set[str] = set()
    call_ranks: list[tuple[str | None, int]] = []
    open_calls: dict[str, list[int]] = {}
    early_res: dict[str, list[R.ToolResultRec]] = {}
    wait_calls: dict[str, list[tuple[R.ToolCallRec, int]]] = {}
    unplaced_res: dict[int, list[R.ToolResultRec]] = {}
    placed: set[int] = set()
    call_slot: dict[int, int] = {}
    r_content: dict[int, list[T.ContentBlock]] = {}
    call_res: dict[int, R.ToolResultRec] = {}
    lineage: list[T.Lineage] = []
    own_id = next((r.external_id for r in seg if isinstance(r, R.Session)), DEFAULT_SESSION.external_id)
    timeline: list[tuple[str | None, int | None, str | None]] = []

    def mark(r: R.Record, d: D, why: str | None = None) -> None:
        disp[(type(r).__name__, d)] += 1
        if why is not None:
            reasons[(d, why)] += 1

    def apply_pending(slot: int, r: R.Record) -> None:
        if isinstance(r, R.UsageRec):
            p = u_parts.setdefault(slot, _UsageParts())
            p.increments = _sum_u(p.increments, r.usage)
            for k, v in r.usage_details.items():
                p.increment_details[k] = p.increment_details.get(k, 0) + v
        elif isinstance(r, R.PatchRec):
            r_attrs.setdefault(slot, {}).update(r.attributes)
        mark(r, D.PATCH)

    def place(call_id: str | None, cidx: int, slot: int) -> None:
        """The marker a repeated call takes: the first that names its ``call_id`` after those of the calls here that bear it."""
        ident = call_ranks[cidx][0]
        if ident != call_id:
            before = sum(call_ranks[c][0] == call_id for c in placed if call_slot[c] == slot)
            naming = [i for i, b in enumerate(r_content[slot]) if b.block_type == "tool_use" and b.content["id"] == call_id]
            for i in naming[before : before + 1]:
                r_content[slot][i] = T.ContentBlock("tool_use", {**r_content[slot][i].content, "id": ident})
        placed.add(cidx)
        call_slot[cidx] = slot

    def open_resp(at: str | None, key: str | None, ext: str | None, model: str | None, provider: str | None,
                  attrs: dict[str, str], content: list[T.ContentBlock]) -> int:
        nonlocal latest, r_since_p
        slot = len(resp_slots)
        resp_slots.append((p_count, key))
        r_content[slot] = list(content)
        owner_ext[slot], r_attrs[slot] = ext, dict(attrs)
        r_model[slot] = (model or ctx_m, model is None and ctx_m is not None)
        r_provider[slot] = (provider or ctx_p, provider is None and ctx_p is not None)
        timeline.append(("R", slot, at))
        latest, r_since_p = slot, True
        pending = wait_any[:]
        wait_any.clear()
        if key is not None:
            r_turn[key], r_slot[key] = p_count, slot
            snap_slot.setdefault(key, slot)
            pending.extend(wait_key.pop(key, []))
        for _, pr in sorted(pending, key=lambda x: x[0]):
            apply_pending(slot, pr)
        if key is not None:
            for cr, cidx in wait_calls.pop(key, []):
                place(cr.call_id, cidx, slot)
                mark(cr, D.EVENT)
                for res in unplaced_res.pop(cidx, []):
                    mark(res, D.PATCH)
        return slot

    for rec in seg:
        if isinstance(rec, R.Session):
            sid, started, ended = sid or rec.external_id, started or rec.started_at, ended or rec.ended_at
            infer_end = rec.infer_end if (infer_end is None or not rec.infer_end) else infer_end
            ws, br = ws or rec.workspace_path, br or rec.branch
            sup.extend(s for s in rec.superseded_external_ids if s not in sup)
            inh_ids.extend(s for s in rec.inherited_external_ids if s not in inh_ids)
            mark(rec, D.META)
        elif isinstance(rec, R.Meta):
            if rec.at is not None:
                timeline.append((None, None, rec.at))
            ws, br = ws or rec.workspace_path, br or rec.branch
            ctx_m = rec.model if rec.model is not None else ctx_m
            ctx_p = rec.provider if rec.provider is not None else ctx_p
            mark(rec, D.META)
        elif isinstance(rec, R.SessionUsageRec):
            s_usage = list(rec.totals)
            mark(rec, D.META)
        elif isinstance(rec, R.PromptRec):
            if rec.key and rec.key in p_keys:
                if rec.at is not None:
                    timeline.append((None, None, rec.at))
                mark(rec, D.MERGE)
            else:
                timeline.append(("P", p_count, rec.at))
                p_count += 1
                if rec.key:
                    p_keys.add(rec.key)
                r_since_p = False
                mark(rec, D.EVENT)
        elif isinstance(rec, R.ResponseRec):
            key = rec.key or None
            if key and key in r_slot and r_turn[key] == p_count:
                slot = r_slot[key]
                if rec.external_id not in (None, owner_ext[slot]):
                    ml = merged_ids.setdefault(slot, [])
                    if rec.external_id not in ml:
                        ml.append(rec.external_id)
                cur_m, was_inh = r_model[slot]
                if rec.model is not None and (cur_m is None or was_inh):
                    r_model[slot] = (rec.model, False)
                cur_p, was_inh = r_provider[slot]
                if rec.provider is not None and (cur_p is None or was_inh):
                    r_provider[slot] = (rec.provider, False)
                r_attrs[slot].update(rec.attributes)
                r_content[slot].extend(rec.content)
                if rec.usage is not None or rec.usage_details:
                    p = u_parts.setdefault(snap_slot[key], _UsageParts())
                    p.snapshot, p.snapshot_details = rec.usage, dict(rec.usage_details)
                if rec.at is not None:
                    timeline.append((None, None, rec.at))
                mark(rec, D.MERGE)
            else:
                mark(rec, D.EVENT)
                slot = open_resp(rec.at, key, rec.external_id, rec.model, rec.provider, rec.attributes, rec.content)
                if rec.usage is not None or rec.usage_details:
                    p = u_parts.setdefault(snap_slot[key] if key else slot, _UsageParts())
                    p.snapshot, p.snapshot_details = rec.usage, dict(rec.usage_details)
        elif isinstance(rec, R.ToolCallRec):
            cidx, next_cidx, ident, rank = next_cidx, next_cidx + 1, None, 1
            if rec.call_id is not None:
                ident = rec.call_id
                while ident in used_cids:
                    rank += 1
                    ident = f"{rec.call_id}:{rank}"
                used_cids.add(ident)
            call_ranks.append((ident, rank))
            timeline.append((None, None, rec.at))
            if rec.call_id is not None:
                early, done = early_res.get(rec.call_id, []), False
                while early and not done:
                    res = early.pop(0)
                    call_res[cidx], done = res, res.final
                    unplaced_res.setdefault(cidx, []).append(res)
                if not early:
                    early_res.pop(rec.call_id, None)
                if not done:
                    open_calls.setdefault(rec.call_id, []).append(cidx)
            if rec.parent_key is not None:
                pslot = r_slot.get(rec.parent_key)
                if pslot is None:
                    wait_calls.setdefault(rec.parent_key, []).append((rec, cidx))
                    continue
            elif r_since_p and latest is not None:
                pslot = latest
            else:
                synth += 1
                pslot = open_resp(rec.at, None, None, None, None, {}, [])
            place(rec.call_id, cidx, pslot)
            mark(rec, D.EVENT)
            for res in unplaced_res.pop(cidx, []):
                mark(res, D.PATCH)
        elif isinstance(rec, R.ToolResultRec):
            if rec.at is not None:
                timeline.append((None, None, rec.at))
            oc = open_calls.get(rec.call_id)
            if not oc:
                early_res.setdefault(rec.call_id, []).append(rec)
                continue
            cidx = oc[0]
            call_res[cidx] = rec
            if rec.final:
                oc.pop(0)
                if not oc:
                    del open_calls[rec.call_id]
            if cidx in placed:
                mark(rec, D.PATCH)
            else:
                unplaced_res.setdefault(cidx, []).append(rec)
        elif isinstance(rec, (R.UsageRec, R.PatchRec)):
            if rec.at is not None:
                timeline.append((None, None, rec.at))
            if rec.target_key is not None:
                tgt = r_slot.get(rec.target_key)
                if tgt is None:
                    seq += 1
                    wait_key.setdefault(rec.target_key, []).append((seq, rec))
                else:
                    apply_pending(tgt, rec)
            elif r_since_p and latest is not None:
                apply_pending(latest, rec)
            else:
                seq += 1
                wait_any.append((seq, rec))
        elif isinstance(rec, R.LineageRec):
            if rec.at is not None:
                timeline.append((None, None, rec.at))
            cont = rec.kind in T.CONTAINMENT_KINDS
            if rec.parent == own_id:
                mark(rec, D.IGNORED, "names the conversation itself")
            elif any((lk.kind in T.CONTAINMENT_KINDS) == cont for lk in lineage):
                mark(rec, D.IGNORED, "conversation already has a parent")
            else:
                lineage.append(T.Lineage(rec.kind, rec.parent, rec.anchor))
                mark(rec, D.LINEAGE)
        elif isinstance(rec, R.Ignored):
            mark(rec, D.IGNORED, rec.reason)
        elif isinstance(rec, R.Unknown):
            mark(rec, D.UNKNOWN, rec.reason)

    for _, pr in wait_any:
        mark(pr, D.ORPHAN, "nothing to attach to")
    for pl in wait_key.values():
        for _, pr in pl:
            mark(pr, D.ORPHAN, "target key never appeared")
    for cl in wait_calls.values():
        for cr, cidx in cl:
            mark(cr, D.ORPHAN, "parent key never appeared")
            for res in unplaced_res.pop(cidx, []):
                mark(res, D.ORPHAN, "its call was never placed")
    for rl in early_res.values():
        for res in rl:
            mark(res, D.ORPHAN, "tool result with no call")

    if p_count == 0 and not resp_slots and not s_usage:
        return synth, (1 if has_build else 0)

    conv: T.Conversation = next(convs_it)
    final_sid = sid or DEFAULT_SESSION.external_id
    assert (conv.external_id, conv.workspace_path, conv.branch) == (final_sid, ws or DEFAULT_SESSION.workspace_path, br or DEFAULT_SESSION.branch)
    assert conv.session_usage == s_usage and conv.lineage == tuple(lineage)
    assert conv.superseded_external_ids == tuple(s for s in sup if s != final_sid)
    assert conv.inherited_external_ids == tuple(s for s in inh_ids if s != final_sid)
    assert len(conv.prompts) == p_count and len(conv.preamble) == sum(t == 0 for t, _ in resp_slots)
    assert all(len(p.responses) == sum(t == i for t, _ in resp_slots) for i, p in enumerate(conv.prompts, 1))

    resps: list[T.Response] = [*conv.preamble, *(r for p in conv.prompts for r in p.responses)]
    by_slot: dict[int, list[int]] = {}
    for cidx in sorted(placed):
        by_slot.setdefault(call_slot[cidx], []).append(cidx)
    for slot, r in enumerate(resps):
        assert r.model == r_model[slot][0] and r.provider == r_provider[slot][0] and all(r.attributes[ak] == av for ak, av in r_attrs[slot].items())
        assert (json.loads(r.attributes[T.MERGED_EXTERNAL_IDS_ATTRIBUTE]) if slot in merged_ids else None) == merged_ids.get(slot)
        assert (T.MERGED_EXTERNAL_IDS_ATTRIBUTE in r.attributes) == (slot in merged_ids)
        parts = u_parts.get(slot, _UsageParts())
        sd, id_ = parts.snapshot_details, parts.increment_details
        assert r.usage == _sum_u(parts.snapshot, parts.increments)
        for dk in ("cache_read_input_tokens", "reasoning_output_tokens"):
            assert r.attributes.get(dk) == (str(sd.get(dk, 0) + id_.get(dk, 0)) if (dk in sd or dk in id_) else None)
        exp_cidxs = by_slot.get(slot, [])
        assert len(r.tool_calls) == len(exp_cidxs)
        for tc, cidx in zip(r.tool_calls, exp_cidxs, strict=True):
            ident, rank = call_ranks[cidx]
            assert tc.external_id == ident and tc.attributes.get(T.CALL_OCCURRENCE_ATTRIBUTE) == (str(rank) if rank > 1 else None)
            if cidx in call_res:
                res = call_res[cidx]
                assert tc.result == res.result and tc.status == res.status
                if res.at is not None:
                    try:
                        exp_c = to_utc(res.at).isoformat()
                    except (ValueError, OverflowError):
                        exp_c = res.at
                    assert tc.attributes["completed_at"] == exp_c
            else:
                assert tc.result is None and tc.status == "pending"
        assert r.content == r_content[slot]

    seqs = [e.sequence for e in [*conv.prompts, *resps, *(c for r in resps for c in r.tool_calls)]]
    assert all(s is not None for s in seqs) and len(seqs) == len(set(seqs))
    given_ts = [at for _, _, at in timeline if at is not None]
    f_start, f_end = started or DEFAULT_SESSION.started_at, ended or DEFAULT_SESSION.ended_at
    f_infer = infer_end if infer_end is not None else DEFAULT_SESSION.infer_end
    if given_ts:
        exp_ts, last_ts, unfilled = {}, None, []
        for kind, idx, at in timeline:
            if at is not None:
                last_ts = at
                for k_i in unfilled:
                    exp_ts[k_i] = last_ts
                unfilled.clear()
                if kind is not None and idx is not None:
                    exp_ts[(kind, idx)] = at
            elif kind is not None and idx is not None:
                if last_ts is not None:
                    exp_ts[(kind, idx)] = last_ts
                else:
                    unfilled.append((kind, idx))
        assert all(p.timestamp == exp_ts[("P", i)] for i, p in enumerate(conv.prompts))
        assert all(r.timestamp == exp_ts[("R", i)] for i, r in enumerate(resps))
        bounds = given_ts
    else:
        fb = f_start or f_end
        assert fb is not None and all(e.timestamp == fb for e in [*conv.prompts, *resps])
        bounds = [fb]
    earliest, latest = _model_bounds(bounds)
    assert conv.started_at == (f_start or earliest)
    assert conv.ended_at == (f_end or (latest if f_infer else None))
    return synth, 0


def _check(asm: hl.Assembly, stream: list[R.Record]) -> None:
    assert asm.ledger.records == len(stream) == asm.ledger.disposed
    disp, reasons = Counter(), Counter()
    convs_it = iter(asm.conversations)
    synth = empty = 0
    for seg in _split_segments(stream):
        s, e = _check_segment(seg, convs_it, disp, reasons)
        synth += s
        empty += e
    assert next(convs_it, None) is None
    assert asm.ledger.dispositions == disp and asm.ledger.reasons == reasons
    assert asm.ledger.synthesized == synth and asm.ledger.empty_conversations == empty


def _model_bounds(times: list[str]) -> tuple[str, str]:
    """Earliest and latest by instant, as written; strings with no readable instant only when none has one.

    A naive time is UTC with no designator, as ``to_utc`` reads it, not the host's wall clock.
    """
    readable = []
    for text in times:
        try:
            parsed = datetime.fromisoformat(text)
            readable.append((parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC), text))
        except (ValueError, OverflowError):
            pass
    return (min(readable)[1], max(readable)[1]) if readable else (min(times), max(times))


class AssemblerStateMachine(RuleBasedStateMachine):
    """Drives random valid/adversarial canonical Record streams through Assembler."""

    def __init__(self) -> None:
        super().__init__()
        self.asm = hl.Assembler(H, default_session=DEFAULT_SESSION)
        self.stream: list[R.Record] = []

    def _feed(self, rec: R.Record) -> None:
        self.stream.append(rec)
        self.asm.feed(rec)

    @rule(sid=st.sampled_from(["t::s1", "t::s2"]), started=st.sampled_from([None, TS0]),
          ended=st.sampled_from([None, "2026-01-01T00:00:59Z"]), infer_end=st.booleans(),
          ws=st.sampled_from([None, "/w1", "/w2"]), br=st.sampled_from([None, "dev"]), attrs=ATTRS,
          sup=st.sampled_from([(), ("t::old1",), ("t::old1", "t::s1")]), inh=st.sampled_from([(), ("t::inh1",)]))
    def session(self, sid, started, ended, infer_end, ws, br, attrs, sup, inh) -> None:
        self._feed(R.Session(external_id=sid, started_at=started, ended_at=ended, infer_end=infer_end, workspace_path=ws,
                             branch=br, attributes=attrs, superseded_external_ids=sup, inherited_external_ids=inh))

    @rule(at=TIMES, ws=st.sampled_from([None, "/mw"]), br=st.sampled_from([None, "mb"]),
          model=st.sampled_from([None, "m1", "m2"]), provider=st.sampled_from([None, "p1", "p2"]), attrs=ATTRS)
    def meta(self, at, ws, br, model, provider, attrs) -> None:
        self._feed(R.Meta(at=at, workspace_path=ws, branch=br, model=model, provider=provider, attributes=attrs))

    @rule(at=TIMES, text=st.sampled_from(["hi", "go"]), ext_id=st.sampled_from([None, "p1", "p2"]), key=KEYS)
    def prompt(self, at, text, ext_id, key) -> None:
        self._feed(R.PromptRec(at=at, content=[T.ContentBlock("text", {"text": text})], external_id=ext_id, key=key))

    @rule(at=TIMES, text=st.sampled_from(["ok", "more"]), markers=st.lists(st.sampled_from(["c1", "c2", "c1:2"]), max_size=3),
          ext_id=st.sampled_from([None, "r1", "r2", "r3"]), key=KEYS, model=st.sampled_from([None, "m1", "m2"]),
          provider=st.sampled_from([None, "p1", "p2"]), usage=USAGES, details=DETAILS, attrs=ATTRS)
    def response(self, at, text, markers, ext_id, key, model, provider, usage, details, attrs) -> None:
        blocks = [T.ContentBlock("text", {"text": text})] + [T.ContentBlock("tool_use", {"id": marker, "name": "T"}) for marker in markers]
        self._feed(R.ResponseRec(at=at, content=blocks, external_id=ext_id, key=key, model=model, provider=provider,
                                 usage=usage, usage_details=details, attributes=attrs))

    @rule(at=TIMES, name=st.sampled_from(["Read", "Bash"]), call_id=CALL_IDS, parent_key=KEYS, attrs=ATTRS)
    def tool_call(self, at, name, call_id, parent_key, attrs) -> None:
        self._feed(R.ToolCallRec(at=at, name=name, input={"x": 1}, call_id=call_id, parent_key=parent_key, attributes=attrs))

    @rule(at=st.sampled_from([None, "2026-01-01T00:00:03Z", "9999-12-31T23:59:59-01:00"]),
          call_id=st.sampled_from(["c1", "c2", "c1:2", "ghost"]), status=st.sampled_from(["success", "error", "pending"]),
          final=st.booleans(), attrs=ATTRS)
    def tool_result(self, at, call_id, status, final, attrs) -> None:
        self._feed(R.ToolResultRec(at=at, call_id=call_id, result={"ok": status}, status=status, final=final, attributes=attrs))

    @rule(at=TIMES, inp=st.one_of(st.none(), st.integers(1, 20)), out=st.one_of(st.none(), st.integers(1, 20)),
          details=DETAILS, target_key=KEYS)
    def usage_inc(self, at, inp, out, details, target_key) -> None:
        self._feed(R.UsageRec(at=at, usage=T.Usage(inp, out), usage_details=details, target_key=target_key))

    @rule(at=TIMES, attrs=ATTRS, target_key=KEYS)
    def patch(self, at, attrs, target_key) -> None:
        self._feed(R.PatchRec(at=at, attributes=attrs, target_key=target_key))

    @rule(models=st.lists(st.sampled_from(["m1", "m2"]), unique=True, max_size=2))
    def session_usage(self, models) -> None:
        self._feed(R.SessionUsageRec(totals=[T.SessionModelUsage(m, input_tokens=5, output_tokens=2) for m in models]))

    @rule(at=TIMES, kind=st.sampled_from(["subagent", "fork", "resume", "branch"]), parent=st.sampled_from(["pA", "pB", "t::s1", "t::s2", DEFAULT_SESSION.external_id]),
          anchor=st.sampled_from([None, "a1"]))
    def lineage(self, at, kind, parent, anchor) -> None:
        self._feed(R.LineageRec(at=at, kind=kind, parent=parent, anchor=anchor))

    @rule(rec=st.one_of(st.builds(R.Ignored, reason=st.sampled_from(["echo", "skip"])),
                        st.builds(R.Unknown, reason=st.sampled_from(["unrecognized", "malformed"]))))
    def ignored_or_unknown(self, rec) -> None:
        self._feed(rec)

    def teardown(self) -> None:
        _check(self.asm.finish(), self.stream)


TestAssemblerStateful = AssemblerStateMachine.TestCase
TestAssemblerStateful.settings = settings(
    max_examples=70, stateful_step_count=18, deadline=None, suppress_health_check=[HealthCheck.too_slow]
)


_MARKERS = st.lists(st.sampled_from(["c1", "c1", "c1:2", "c1:3"]), max_size=4)


@settings(max_examples=600, deadline=None)
@given(stream=st.lists(st.one_of(
    st.builds(lambda key, ids: R.ResponseRec(at=TS0, key=key, content=[T.ContentBlock("tool_use", {"id": i}) for i in ids]),
              st.sampled_from([None, "k1", "k1"]), _MARKERS),
    st.builds(lambda call_id, key: R.ToolCallRec(at=TS0, name="T", input={}, call_id=call_id, parent_key=key),
              st.sampled_from(["c1", "c1", "c1", "c1:2", "c1:3"]), st.sampled_from([None, "k1", "k1"])),
    st.builds(R.ToolResultRec, at=st.just(TS0), call_id=st.sampled_from(["c1", "c1:2"]), result=st.just({}), final=st.booleans()),
), min_size=2, max_size=16))
def test_repeated_calls_take_the_identities_and_the_markers_that_reading_all_before_them_gives(stream: list[R.Record]) -> None:
    """A call id may name another call's identity (``c1:2``), and content may come after the calls it marks."""
    a = hl.Assembler(H, default_session=DEFAULT_SESSION)
    for rec in stream:
        a.feed(rec)
    _check(a.finish(), stream)


class _Id(str):
    """An id that runs a line each time it is compared."""

    __hash__ = str.__hash__

    def __eq__(self, other: object) -> bool:
        return str.__eq__(self, other)


def _marker(call_id: str) -> T.ContentBlock:
    return T.ContentBlock("tool_use", {"id": call_id})


@pytest.mark.parametrize("stream", [
    lambda n: [R.ToolCallRec(at=TS0, name="T", input={}, call_id="c", parent_key=None) for _ in range(n)],
    lambda n: [rec for _ in range(n) for rec in (R.ResponseRec(at=TS0, key="k", content=[_marker("c")]),
                                                 R.ToolCallRec(at=TS0, name="T", input={}, call_id="c", parent_key="k"))],
    lambda n: [R.ResponseRec(at=TS0, content=[_marker("c")] * n),
               *(R.ToolCallRec(at=TS0, name="T", input={}, call_id="c", parent_key=None) for _ in range(n))],
    lambda n: [R.ToolCallRec(at=TS0, name="T", input={}, call_id="c" if i % 2 else f"c:{i}", parent_key=None) for i in range(n)],
    lambda n: [R.ResponseRec(at=TS0, key="k", external_id=_Id(f"r{i}")) for i in range(n)],
], ids=["calls", "marker and call", "all markers first", "ids that name others", "chunks of a message"])
def test_a_repeat_costs_what_the_first_cost(stream: Callable[[int], list[R.Record]]) -> None:
    """Twice the repeats run twice the lines, not four times: a log with a hundred thousand is read in seconds."""
    def lines_run(n: int) -> int:
        a, ran = hl.Assembler(H, default_session=DEFAULT_SESSION), 0

        def trace(frame: Any, event: str, _arg: object) -> Any:
            nonlocal ran
            ran += event == "line"
            return trace if frame.f_code.co_filename in (assembly.__file__, __file__) else None

        before = sys.gettrace()
        sys.settrace(trace)
        try:
            for rec in stream(n):
                a.feed(rec)
            a.finish()
        finally:
            sys.settrace(before)
        return ran

    assert lines_run(400) < 2.2 * lines_run(200)


@given(st.sampled_from(["no_session", "no_timestamp", "dup_model", "non_record"]))
def test_assembler_error_contracts(kind: str) -> None:
    a = hl.Assembler(H)
    if kind == "no_session":
        a.feed(R.PromptRec(at=TS0))
        with pytest.raises(hl.AssemblyError, match="no Session"):
            a.finish()
    elif kind == "no_timestamp":
        a.feed(R.Session(external_id="t::u"))
        a.feed(R.PromptRec(at=None))
        with pytest.raises(hl.AssemblyError, match="no timestamp"):
            a.finish()
    elif kind == "dup_model":
        a.feed(R.Session(external_id="t::u", started_at=TS0))
        with pytest.raises(hl.AssemblyError, match="duplicate model"):
            a.feed(R.SessionUsageRec(totals=[T.SessionModelUsage("m", input_tokens=1), T.SessionModelUsage("m", output_tokens=2)]))
    else:
        with pytest.raises(hl.AssemblyError, match="non-record"):
            a.feed(cast(Any, {"not": "a record"}))


@pytest.mark.parametrize("stated", ["model", "provider"])
def test_a_merged_chunk_replaces_an_inherited_field_once_and_a_stated_one_never(stated: str) -> None:
    a = hl.Assembler(H)
    a.feed(R.Session(external_id="t::u", started_at=TS0))
    a.feed(R.Meta(at=TS0, model="ctx-m", provider="ctx-p"))
    a.feed(R.PromptRec(at=TS0))
    a.feed(R.ResponseRec(at=TS0, key="k"))
    a.feed(R.ResponseRec(at=TS0, key="k", **{stated: "first"}))
    a.feed(R.ResponseRec(at=TS0, key="k", **{stated: "second"}))
    (conv,) = a.finish().conversations
    (response,) = conv.prompts[0].responses
    other = "provider" if stated == "model" else "model"
    assert (getattr(response, stated), getattr(response, other)) == ("first", f"ctx-{other[0]}")


def _claude_line(uid: int, text: str = "hi") -> bytes:
    rec = {"type": "user", "sessionId": "s1", "agentId": "a1", "timestamp": f"2026-12-07T10:00:{uid % 60:02d}Z",
           "uuid": f"u-{uid}", "message": {"role": "user", "content": text}}
    return json.dumps(rec, ensure_ascii=False).encode("utf-8") + b"\n"


class FollowerStateMachine(RuleBasedStateMachine):
    """Drives live filesystem mutations against Follower and verifies against open_file()."""

    def __init__(self) -> None:
        super().__init__()
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.path = self.root / "p" / "s1" / "subagents" / "agent-a1.jsonl"
        self.meta_path = self.path.with_name("agent-a1.meta.json")
        self.path.parent.mkdir(parents=True)
        self.follower: hl.Follower | None = None
        self.emitted: list[tuple[hl.At, R.Record, hl.Line | None]] = []
        self.uid = self.side_rev = self.last_polled_offset = 0
        self.effective_since = 1
        self.last_polled_side: object = None
        self.partial_open = self.unpolled_truncate = self.ever_saw_file = self.expect_file_reset = False

    def _next_line(self, text: str = "msg") -> bytes:
        self.uid += 1
        return _claude_line(self.uid, text)

    @initialize(
        since=st.integers(1, 3),
        from_end=st.booleans(),
        start_present=st.booleans(),
        init_lines=st.integers(0, 3),
    )
    def setup(self, since: int, from_end: bool, start_present: bool, init_lines: int) -> None:
        if start_present:
            self.path.write_bytes(b"".join(self._next_line() for _ in range(init_lines)))
        if from_end:
            self.follower = hl.Follower(CLAUDE, self.path, from_end=True)
            if start_present:
                self.ever_saw_file = True
                full = hl.open_file(CLAUDE, self.path)
                self.last_polled_offset = sum(len(ln.data) for ln in full.lines if ln.data is not None)
                self.last_polled_side = full.side
                self.effective_since = init_lines + 1
                st_res = self.path.stat()
                assert self.follower.cursor == hl.Cursor(
                    device=st_res.st_dev,
                    inode=st_res.st_ino,
                    offset=self.last_polled_offset,
                    next_line=init_lines + 1,
                    next_unit=init_lines,
                )
            else:
                self.effective_since = 1
                assert self.follower.cursor == hl.Cursor()
            assert not self.follower.deleted
        else:
            self.effective_since = since
            self.follower = hl.Follower(CLAUDE, self.path, since=since)
            assert self.follower.cursor == hl.Cursor() and not self.follower.deleted

    @precondition(lambda self: self.follower is not None and not self.follower.deleted)
    @rule()
    def handoff_cursor(self) -> None:
        """Rebuild Follower from the public Cursor; subsequent emissions start at cursor.next_line."""
        assert self.follower is not None
        cur = self.follower.cursor
        self.follower = hl.Follower(CLAUDE, self.path, cursor=cur)
        assert self.follower.cursor == cur and not self.follower.deleted
        self.emitted.clear()
        self.effective_since = 1 if self.expect_file_reset else cur.next_line
        if self.path.exists():
            self.last_polled_side = hl.open_file(CLAUDE, self.path).side

    @precondition(lambda self: not self.partial_open and not self.unpolled_truncate)
    @rule(kind=st.sampled_from(["user", "utf8", "blank", "malformed"]))
    def append_complete(self, kind: str) -> None:
        chunk = {"user": self._next_line("ok"), "utf8": self._next_line("héllo ✓"), "blank": b"\n", "malformed": b"{bad\n"}[kind]
        if not self.path.exists():
            if self.ever_saw_file:
                self.effective_since, self.expect_file_reset = 1, self.last_polled_offset > 0
            self.path.write_bytes(chunk)
        else:
            with self.path.open("ab") as f:
                f.write(chunk)

    @precondition(lambda self: self.path.exists() and not self.partial_open and not self.unpolled_truncate)
    @rule()
    def append_partial(self) -> None:
        with self.path.open("ab") as f:
            f.write(b'{"type": "user", "sessionId": "s1", "mess')
        self.partial_open = True

    @precondition(lambda self: self.path.exists() and self.partial_open and not self.unpolled_truncate)
    @rule()
    def complete_partial(self) -> None:
        self.uid += 1
        with self.path.open("ab") as f:
            f.write(f'age": {{"role": "user", "content": "done-{self.uid}"}}, "timestamp": "2026-12-07T10:00:00Z", "uuid": "u-{self.uid}"}}\n'.encode())
        self.partial_open = False

    @precondition(lambda self: self.path.exists() and self.last_polled_offset > 0 and not self.unpolled_truncate)
    @rule()
    def truncate_file(self) -> None:
        self.path.write_bytes(b"")
        self.partial_open, self.unpolled_truncate, self.effective_since, self.expect_file_reset = False, True, 1, True

    def _hold_inode_from_reuse(self) -> None:
        (self.root / f"pin-{self.uid}").hardlink_to(self.path)

    @rule(n_lines=st.integers(0, 4), with_partial=st.booleans())
    def atomic_replace(self, n_lines: int, with_partial: bool) -> None:
        self.uid += 1
        if self.path.exists():
            self._hold_inode_from_reuse()
        tmp = self.root / f"tmp-{self.uid}-{n_lines}.jsonl"
        tmp.write_bytes(b"".join(self._next_line("rep-" + "x" * 10) for _ in range(n_lines)) + (b'{"partial": true' if with_partial else b""))
        tmp.replace(self.path)
        self.partial_open, self.unpolled_truncate = with_partial, False
        if self.ever_saw_file:
            self.effective_since = 1
            if self.last_polled_offset > 0:
                self.expect_file_reset = True

    @precondition(lambda self: self.path.exists())
    @rule()
    def unlink_file(self) -> None:
        self.uid += 1
        self.path.replace(self.root / f"gone-{self.uid}.jsonl")  # keep inode live so kernel does not recycle it
        self.partial_open = self.unpolled_truncate = False

    @rule(remove=st.booleans())
    def update_sidecar(self, remove: bool) -> None:
        if remove:
            if not self.meta_path.exists():
                return
            self.meta_path.unlink()
        else:
            self.side_rev += 1
            tmp = self.root / f"meta-{self.side_rev}.json"
            tmp.write_text(json.dumps({"agentType": f"Explore-{self.side_rev}", "pad": "x" * self.side_rev}))
            tmp.replace(self.meta_path)

    @rule()
    def poll(self) -> None:
        assert self.follower is not None
        new, reset = self.follower.poll()
        if not self.path.exists():
            assert new == [] and not reset
            assert self.follower.deleted is self.ever_saw_file
            return
        full = hl.open_file(CLAUDE, self.path)
        side_changed = self.last_polled_offset > 0 and full.side != self.last_polled_side
        self.ever_saw_file, self.unpolled_truncate = True, False
        if self.expect_file_reset or side_changed:
            assert reset, "expected reset after replace/truncate/side-change with prior read"
        self.expect_file_reset = False
        if reset:
            self.emitted.clear()
        self.emitted.extend(new)
        self.last_polled_offset = sum(len(ln.data) for ln in full.lines if ln.data is not None)
        self.last_polled_side = full.side
        expected = [item for item in hl.records(full) if item[0].part == "unit" and (item[0].line is None or item[0].line >= self.effective_since)]
        assert self.emitted == expected and self.follower.bundle.side == full.side
        assert all(ln is not None and ln.data is not None and ln.data.endswith(b"\n") for _, _, ln in self.emitted)
        assert not self.follower.deleted
        st_res = self.path.stat()
        cur = self.follower.cursor
        assert cur.device == st_res.st_dev and cur.inode == st_res.st_ino
        assert cur.offset == self.last_polled_offset and cur.next_line == len(full.lines) + 1

    def teardown(self) -> None:
        self._tmp.cleanup()


TestFollowerStateful = FollowerStateMachine.TestCase
TestFollowerStateful.settings = settings(
    max_examples=45, stateful_step_count=16, deadline=None, suppress_health_check=[HealthCheck.too_slow]
)


def test_follower_atomic_replace_during_poll_never_splices(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Real regression for Spock bug_stat_open_toctou: swapping the path after open() never splices B onto A."""
    path = tmp_path / "p" / "s1.jsonl"
    path.parent.mkdir()
    path.write_bytes(_claude_line(1, "from-A-1"))
    follower = hl.Follower(CLAUDE, path)
    first, reset = follower.poll()
    assert not reset and [at.native for at, _, _ in first] == ["u-1"]
    real_fstat, swapped = os.fstat, False

    def swap_after_open(fd: int):
        nonlocal swapped
        st_res = real_fstat(fd)
        if not swapped:
            swapped = True
            rep = tmp_path / "replacement.jsonl"
            rep.write_bytes(_claude_line(10, "from-B-1") + _claude_line(11, "from-B-2"))
            rep.replace(path)
        return st_res

    monkeypatch.setattr(edge.os, "fstat", swap_after_open)
    assert follower.poll() == ([], False)
    after, reset_after = follower.poll()
    assert reset_after and [at.native for at, _, _ in after] == ["u-10", "u-11"]
