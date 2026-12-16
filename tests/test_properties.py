"""Hypothesis property and totality fuzzing across lines, decoders, cache_key, keys, and credentials."""

from __future__ import annotations

import dataclasses
import json
import re
from datetime import UTC, datetime, timedelta, timezone, tzinfo
from pathlib import PurePath
from zoneinfo import ZoneInfo, available_timezones

import pytest
from conftest import BY_NAME, ROOT, golden_cases, golden_input
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

import harnesslog as hl
from harnesslog._lift import load_jsonl_text, parse_block, to_utc
from harnesslog.assembly import jsonl_units
from harnesslog.decoders import HARNESSES
from harnesslog.records import Disposition, Ignored, Malformed, PromptRec, Session, Unknown
from harnesslog.tree import HarnessInfo

CLAUDE, AIDER = BY_NAME["claude_code"], BY_NAME["aider"]
LINE_HARNESSES = [h for h in HARNESSES if h.lines]
JSONL_HARNESSES = [h for h in LINE_HARNESSES if h.unit_per_line]

_GOLDEN_BYTES: dict[str, list[bytes]] = {}
for _h_name, _case in golden_cases():
    if BY_NAME[_h_name].lines:
        _raw = (ROOT / golden_input(_h_name, _case)).read_bytes()
        if len(_raw) <= 65_536:
            _GOLDEN_BYTES.setdefault(_h_name, []).append(_raw)

_ALL_IANA = sorted(available_timezones())
_SEG = st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789_-.", min_size=1, max_size=10).filter(lambda s: s not in {".", ".."})
_UUID = st.from_regex(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", fullmatch=True)
_FAST = settings(max_examples=50, deadline=None, suppress_health_check=[HealthCheck.too_slow])
_FUZZ = settings(max_examples=30, deadline=None, suppress_health_check=[HealthCheck.too_slow])

_REC_TYPES = [
    "user", "assistant", "system", "session_meta", "turn_context", "event_msg", "response_item",
    "message", "session", "model_change", "USER_INPUT", "PLANNER_RESPONSE", "RUN_COMMAND",
    "SYSTEM_MESSAGE", "ERROR_MESSAGE", "session.start", "user.message", "assistant.message",
    "tool.execution_complete", "session.usage_record", "session.shutdown", "token_count",
]
_LEAF = st.one_of(
    st.none(), st.booleans(), st.integers(-10, 100), st.floats(allow_nan=False, allow_infinity=False),
    st.sampled_from(["", "user", "assistant", "DONE", "RUNNING", "2026-01-01T00:00:00Z", "m1", "id1"]),
)
_JVAL = st.recursive(
    _LEAF,
    lambda c: st.one_of(
        st.lists(c, max_size=3),
        st.dictionaries(
            st.sampled_from([
                "type", "subtype", "role", "message", "content", "payload", "data", "timestamp",
                "created_at", "uuid", "id", "sessionId", "step_index", "source", "status", "tool_calls",
                "usage", "model", "name", "input", "arguments", "call_id", "info", "last_token_usage",
                "output", "toolRequests", "toolUsage",
            ]),
            c, max_size=4,
        ),
    ),
    max_leaves=8,
)
_ADV_JSON = st.one_of(
    _JVAL,
    st.fixed_dictionaries({"type": st.sampled_from(_REC_TYPES)}, optional={
        "timestamp": _LEAF, "created_at": _LEAF, "step_index": _LEAF, "status": _LEAF,
        "message": _JVAL, "payload": _JVAL, "data": _JVAL, "content": _JVAL, "tool_calls": _JVAL,
    }),
)


# --- 1. split_lines, jsonl_units, decode_units, Ledger.lines conservation ----


@given(data=st.binary(max_size=256), first=st.integers(1, 100), offset=st.integers(0, 10_000))
@_FAST
def test_split_lines_round_trip_and_offsets(data: bytes, first: int, offset: int) -> None:
    lines, held = hl.split_lines(data, first=first, offset=offset)
    assert b"\n" not in held
    assert b"".join(ln.data for ln in lines if ln.data is not None) + held == data
    pos = offset
    for idx, ln in enumerate(lines):
        assert ln.n == first + idx and ln.offset == pos
        assert ln.data is not None and ln.data.endswith(b"\n") and b"\n" not in ln.data[:-1]
        pos += len(ln.data)


@given(
    kinds=st.lists(st.sampled_from(["dict", "array", "int", "str", "null", "bad_json", "bad_utf8", "blank", "erased"]), max_size=25),
    held=st.binary(max_size=20).filter(lambda b: b"\n" not in b),
)
@_FAST
def test_jsonl_units_and_line_accounting_with_erased_lines(kinds: list[str], held: bytes) -> None:
    payloads: dict[str, bytes | None] = {
        "dict": b'{"k": 1}\n', "array": b"[1, 2]\n", "int": b"42\n", "str": b'"s"\n', "null": b"null\n",
        "bad_json": b'{"trunc\n', "bad_utf8": b'{"t":"\xc3\n', "blank": b"  \t\n", "erased": None,
    }
    lines, pos = [], 0
    for i, kind in enumerate(kinds, 1):
        raw = payloads[kind]
        if raw is None:
            lines.append(hl.Line(i, None, None))
        else:
            lines.append(hl.Line(i, pos, raw))
            pos += len(raw)

    units = list(jsonl_units(lines))
    exp_dict = sum(k == "dict" for k in kinds)
    exp_mal = sum(k in {"array", "int", "str", "null", "bad_json", "bad_utf8"} for k in kinds)
    assert sum(isinstance(u, dict) for _, u in units) == exp_dict
    assert sum(isinstance(u, Malformed) for _, u in units) == exp_mal

    class _Dec:
        def decode(self, unit):
            return [PromptRec(at="2026-01-01T00:00:00Z")] if unit.get("k") == 1 else []

    h = hl.Harness("p", HarnessInfo("p"), 1, (), lambda b: jsonl_units(b.lines), lambda _b: _Dec(),
                   lambda p: hl.SessionKey("p", p.stem), lambda _r: iter(()), lambda _p: True,
                   default_session=lambda _b: Session(external_id="p::s"))
    asm = hl.assemble(hl.Bundle(h, PurePath("p/s.jsonl"), tuple(lines), held=held))
    assert asm.ledger.records == asm.ledger.disposed and asm.ledger.units == exp_dict + exp_mal
    assert asm.ledger.lines.get("unit", 0) == exp_dict and asm.ledger.lines.get("malformed", 0) == exp_mal
    assert asm.ledger.lines.get("blank", 0) == sum(k == "blank" for k in kinds)
    assert asm.ledger.lines.get("erased", 0) == sum(k == "erased" for k in kinds)
    assert asm.ledger.lines.get("held", 0) == (1 if held else 0)
    assert sum(v for k, v in asm.ledger.lines.items() if k != "held") == len(lines)

    class _Empty:
        def decode(self, _unit):
            return []

        def finish(self):
            return [Ignored(reason="end")]

    decoded = list(hl.decode(units, _Empty()))
    assert len(decoded) == len(units) + 1
    assert decoded[-1][0] == hl.At("end", None, None, None, 0) and decoded[-1][1] == Ignored(reason="end")
    for (_, u), (at, rec, ln) in zip(units, decoded[:-1], strict=True):
        assert isinstance(rec, Unknown) and rec.reason == ("malformed" if isinstance(u, Malformed) else "unrecognized")
        assert ln is not None and (at.line, at.offset) == (ln.n, ln.offset)
        assert {at: 1}[at] == 1  # At is hashable value


@given(
    a_lines=st.dictionaries(st.sampled_from(["unit", "blank", "malformed", "erased", "held"]), st.integers(0, 10)),
    b_lines=st.dictionaries(st.sampled_from(["unit", "blank", "malformed", "erased", "held"]), st.integers(0, 10)),
    a_u=st.integers(0, 10), b_u=st.integers(0, 10),
)
@_FAST
def test_ledger_merge_is_additive(a_lines: dict[str, int], b_lines: dict[str, int], a_u: int, b_u: int) -> None:
    la, lb = hl.Ledger(units=a_u, records=a_u), hl.Ledger(units=b_u, records=b_u)
    la.lines.update(a_lines)
    lb.lines.update(b_lines)
    la.record(Ignored(reason="x"), Disposition.IGNORED, "x")
    lb.record(Unknown(), Disposition.UNKNOWN, "unrecognized")
    merged = hl.Ledger()
    merged.merge(la)
    merged.merge(lb)
    assert (merged.units, merged.records) == (a_u + b_u, a_u + b_u)
    assert merged.lines == la.lines + lb.lines and merged.dispositions == la.dispositions + lb.dispositions


# --- 2. Totality fuzzing across all 6 line-based harnesses -------------------


def _fuzz_path(h: hl.Harness) -> PurePath:
    return {
        "aider": PurePath("p/.aider.chat.history.md"),
        "antigravity_cli": PurePath("r/brain/c1/.system_generated/logs/transcript_full.jsonl"),
        "copilot_cli": PurePath("session-state/s1/events.jsonl"),
    }.get(h.name, PurePath("p/s1.jsonl"))


def _assert_total(bundle: hl.Bundle, *, allow_no_timestamp: bool = False) -> None:
    out = list(hl.records(bundle))
    try:
        asm = hl.assemble(bundle)
    except hl.AssemblyError as exc:
        if allow_no_timestamp and "no timestamp anywhere" in str(exc):
            return
        raise
    ledger = asm.ledger
    assert ledger.records == ledger.disposed == len(out)
    assert sum(v for k, v in ledger.lines.items() if k != "held") == len(bundle.lines)
    assert ledger.lines.get("held", 0) == (1 if bundle.held else 0)
    assert ledger.lines.get("erased", 0) == sum(ln.data is None for ln in bundle.lines)
    per_unit: dict[int, list[int]] = {}
    for at, _rec, ln in out:
        if at.part == "unit":
            assert at.unit is not None
            per_unit.setdefault(at.unit, []).append(at.i)
        if ln is not None:
            assert (at.line, at.offset) == (ln.n, ln.offset)
    assert sorted(per_unit) == list(range(ledger.units))
    assert all(sorted(ixs) == list(range(len(ixs))) for ixs in per_unit.values())


@pytest.mark.parametrize("harness", LINE_HARNESSES, ids=lambda h: h.name)
@given(raw=st.binary(max_size=300), erase_mask=st.lists(st.booleans(), max_size=20))
@_FUZZ
def test_totality_random_bytes_and_erased_lines(harness: hl.Harness, raw: bytes, erase_mask: list[bool]) -> None:
    lines, held = hl.split_lines(raw)
    masked = tuple(hl.Line(ln.n, None, None) if i < len(erase_mask) and erase_mask[i] else ln for i, ln in enumerate(lines))
    kw = {"tz": UTC, "identity_path": "/fuzz/.aider.chat.history.md"} if harness.local_time else {}
    _assert_total(hl.Bundle(harness, _fuzz_path(harness), masked, held=held, **kw))


@pytest.mark.parametrize("harness", JSONL_HARNESSES, ids=lambda h: h.name)
@given(values=st.lists(_ADV_JSON, min_size=1, max_size=8))
@_FUZZ
def test_totality_adversarial_json_values(harness: hl.Harness, values: list[object]) -> None:
    raw = b"".join(json.dumps(v).encode("utf-8") + b"\n" for v in values)
    _assert_total(hl.Bundle.of(harness, _fuzz_path(harness), raw), allow_no_timestamp=True)


@pytest.mark.parametrize("harness", LINE_HARNESSES, ids=lambda h: h.name)
@given(data=st.data())
@_FUZZ
def test_totality_truncated_golden_prefixes(harness: hl.Harness, data: st.DataObject) -> None:
    raw = data.draw(st.sampled_from(_GOLDEN_BYTES[harness.name]))
    lines, held = hl.split_lines(raw[: data.draw(st.integers(0, len(raw)))])
    if lines and data.draw(st.booleans()):
        idx = data.draw(st.integers(0, len(lines) - 1))
        lines[idx] = hl.Line(lines[idx].n, None, None)
    kw = {"tz": UTC, "identity_path": "/golden/.aider.chat.history.md"} if harness.local_time else {}
    _assert_total(hl.Bundle(harness, _fuzz_path(harness), tuple(lines), held=held, **kw), allow_no_timestamp=True)


# --- 3. cache_key(), inputs(), zone(), parse_zone() --------------------------


@given(
    lines_bytes=st.lists(st.binary(min_size=1, max_size=24).filter(lambda b: b"\n" not in b), min_size=1, max_size=6),
    erase_idx=st.integers(0, 5), held=st.binary(max_size=16).filter(lambda b: b"\n" not in b),
    fact_val=st.text(max_size=12), side_bytes=st.binary(max_size=16),
)
@_FAST
def test_cache_key_determinism_and_non_collision(
    lines_bytes: list[bytes], erase_idx: int, held: bytes, fact_val: str, side_bytes: bytes
) -> None:
    raw_lines = [b + b"\n" for b in lines_bytes]
    raw = b"".join(raw_lines)
    base = hl.Bundle.of(CLAUDE, "p/s1.jsonl", raw)
    assert hl.cache_key(base) == hl.cache_key(hl.Bundle.of(CLAUDE, "p/s1.jsonl", raw))
    with_held = hl.Bundle.of(CLAUDE, "p/s1.jsonl", raw + held)
    assert hl.inputs(with_held) == hl.inputs(base) and hl.cache_key(with_held) == hl.cache_key(base)

    idx = erase_idx % len(base.lines)
    erased = hl.Bundle(CLAUDE, base.path, (*base.lines[:idx], hl.Line(base.lines[idx].n, None, None), *base.lines[idx + 1 :]))
    erased_off = hl.Bundle(CLAUDE, base.path, (*base.lines[:idx], hl.Line(base.lines[idx].n, base.lines[idx].offset, None), *base.lines[idx + 1 :]))
    shorter = hl.Bundle.of(CLAUDE, "p/s1.jsonl", b"".join(raw_lines[:idx] + raw_lines[idx + 1 :]))
    blank = hl.Bundle.of(CLAUDE, "p/s1.jsonl", b"".join(raw_lines[:idx] + [b"\n"] + raw_lines[idx + 1 :]))
    assert hl.cache_key(erased) == hl.cache_key(erased_off)
    assert any(r == "erased" for r, _, _ in hl.inputs(erased)) and not any(r == "erased" for r, _, _ in hl.inputs(base))
    assert hl.cache_key(erased) != hl.cache_key(shorter) and hl.cache_key(erased) != hl.cache_key(blank)
    if raw_lines[idx] != b"\n":
        assert hl.cache_key(erased) != hl.cache_key(base)

    s_none = hl.Bundle.of(CLAUDE, "p/s1.jsonl", raw, side={"meta": None})
    s_dir = hl.Bundle.of(CLAUDE, "p/s1.jsonl", raw, side={"meta": {}})
    s_file = hl.Bundle.of(CLAUDE, "p/s1.jsonl", raw, side={"meta": side_bytes})
    assert hl.cache_key(s_none) == hl.cache_key(base)
    assert len({hl.cache_key(s_none), hl.cache_key(s_dir), hl.cache_key(s_file)}) == 3
    assert hl.cache_key(hl.Bundle.of(CLAUDE, "p/s1.jsonl", raw, side={"fact:m": json.dumps(fact_val).encode()})) != hl.cache_key(
        hl.Bundle.of(CLAUDE, "p/s1.jsonl", raw, facts={"m": fact_val})
    )
    assert hl.cache_key(hl.Bundle.of(CLAUDE, "other/s1.jsonl", raw)) != hl.cache_key(base)
    assert hl.cache_key(hl.Bundle.of(CLAUDE, "p/s1.jsonl", raw, identity_path="/a")) != hl.cache_key(hl.Bundle.of(CLAUDE, "p/s1.jsonl", raw, identity_path="/b"))
    assert hl.cache_key(hl.Bundle.of(dataclasses.replace(CLAUDE, key=lambda _p: hl.SessionKey("claude_code", "s1.a1", "s1")), "p/s1.jsonl", raw)) != hl.cache_key(base)
    assert hl.cache_key(hl.Bundle.of(dataclasses.replace(CLAUDE, version=CLAUDE.version + 1), "p/s1.jsonl", raw)) != hl.cache_key(base)


@given(tz=st.one_of(
    st.none(),
    st.sampled_from(_ALL_IANA).map(ZoneInfo),
    st.integers(-86_400_000_000 + 1, 86_400_000_000 - 1).map(lambda us: timezone(timedelta(microseconds=us))),
))
@_FAST
def test_zone_and_parse_zone_round_trip(tz: tzinfo | None) -> None:
    encoded = hl.zone(tz)
    decoded = hl.parse_zone(encoded)
    assert hl.zone(decoded) == encoded
    if isinstance(tz, ZoneInfo):
        assert isinstance(decoded, ZoneInfo) and decoded.key == tz.key
    elif isinstance(tz, timezone):
        assert isinstance(decoded, timezone) and decoded.utcoffset(None) == tz.utcoffset(None)
    else:
        assert decoded is None


@given(bad=st.one_of(
    st.integers(), st.text(), st.dictionaries(st.text(max_size=4), st.integers(), max_size=2),
    st.tuples(st.just("iana"), st.just("UTC")), st.lists(st.text(max_size=4), max_size=1),
    st.lists(st.text(max_size=4), min_size=3, max_size=4),
    st.sampled_from([
        ["unknown", "UTC"], ["iana", 123], ["iana", ""], ["iana", "Not/A_Real_Zone"], ["iana", "../etc/passwd"],
        ["offset", True], ["offset", False], ["offset", 0.0], ["offset", "0"], ["offset", None],
        ["offset", 86_400 * 1_000_000], ["offset", -86_400 * 1_000_000], ["offset", 10**30],
    ]),
))
@_FAST
def test_parse_zone_rejects_invalid_values(bad: object) -> None:
    with pytest.raises(ValueError):
        hl.parse_zone(bad)


def test_cache_key_tz_and_non_cacheable_contracts(monkeypatch: pytest.MonkeyPatch) -> None:
    import harnesslog.cachekey

    class _CustomTz(tzinfo):
        def utcoffset(self, dt):
            return timedelta(hours=1)

        def tzname(self, dt):
            return "UTC"

    log = b"# aider chat started at 2026-12-07 10:00:00\n"
    with pytest.raises(ValueError, match="timezone"):
        hl.cache_key(hl.Bundle.of(AIDER, "p/.aider.chat.history.md", log))
    with pytest.raises(ValueError, match="timezone"):
        list(hl.records(hl.Bundle.of(AIDER, "p/.aider.chat.history.md", log)))
    with pytest.raises(ValueError, match="cannot name timezone"):
        hl.cache_key(hl.Bundle.of(AIDER, "p/.aider.chat.history.md", log, tz=_CustomTz(), identity_path="/x"))
    with pytest.raises(hl.NotCacheable):
        hl.cache_key(hl.Bundle(BY_NAME["opencode"], PurePath("opencode.db")))
    a = hl.Bundle.of(AIDER, "p/.aider.chat.history.md", log, tz=timezone(timedelta(hours=5), "LBL"), identity_path="/x")
    b = hl.Bundle.of(AIDER, "p/.aider.chat.history.md", log, tz=timezone(timedelta(hours=-5), "LBL"), identity_path="/x")
    base = hl.cache_key(a)
    assert base != hl.cache_key(b)
    monkeypatch.setattr(harnesslog.cachekey, "IR_VERSION", harnesslog.cachekey.IR_VERSION + 1)
    assert hl.cache_key(a) != base


# --- 4. Harness.key() path parsing -------------------------------------------


@given(abs_path=st.booleans(), prefix=st.lists(st.one_of(_SEG, st.just("subagents")), max_size=4),
       session=_SEG, middle=st.lists(_SEG, max_size=2), agent=_SEG, uid=_UUID)
@_FAST
def test_harness_key_laws_across_path_shapes(
    abs_path: bool, prefix: list[str], session: str, middle: list[str], agent: str, uid: str
) -> None:
    root = PurePath("/") if abs_path else PurePath()
    sub = root.joinpath(*prefix, session, "subagents", *middle, f"agent-{agent}.jsonl")
    assert CLAUDE.key(sub) == hl.SessionKey("claude_code", f"{session}.{agent}", session)
    assert CLAUDE.key(root.joinpath("subagents", f"agent-{agent}.jsonl")) == hl.SessionKey("claude_code", f"agent-{agent}")
    assert CLAUDE.key(root.joinpath(*prefix, f"{session}.jsonl")) == hl.SessionKey("claude_code", session)
    assert BY_NAME["codex_cli"].key(root.joinpath(*prefix, f"rollout-2026-11-11T12-06-13-{uid}.jsonl")) == hl.SessionKey("codex_cli", uid)
    assert BY_NAME["pi_agent"].key(root.joinpath(*prefix, f"2026-11-09T20-44-48-927Z_{uid}.jsonl")) == hl.SessionKey("pi_agent", uid)
    assert BY_NAME["copilot_cli"].key(root.joinpath(*prefix, session, "events.jsonl")) == hl.SessionKey("copilot_cli", session)
    assert BY_NAME["copilot_cli"].key(PurePath("events.jsonl")) is None
    assert AIDER.key(sub) is None
    assert BY_NAME["antigravity_cli"].key(root.joinpath(*prefix, "brain", session, ".system_generated", "logs", "transcript_full.jsonl")) == hl.SessionKey("antigravity_cli", session)
    for h in LINE_HARNESSES:
        k = h.key(sub)
        assert k is None or (isinstance(k, hl.SessionKey) and k.harness == h.name)


# --- 5. CREDENTIAL redaction and Bundle purity -------------------------------


@given(
    prefix=st.sampled_from(["glpat-", "ghp_", "gho_", "github_pat_", "xoxb-", "xoxp-", "AKIA", "sk-ant-"]),
    body=st.text(alphabet="ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-", min_size=12, max_size=28),
    short_body=st.text(alphabet="ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-", min_size=1, max_size=11),
    around=st.text(alphabet=" \t:,./\n", min_size=1, max_size=4),
)
@_FAST
def test_credential_patterns_match_identically_and_respect_length(prefix: str, body: str, short_body: str, around: str) -> None:
    secret = prefix + body
    text = f"tok={secret}{around}short={prefix}{short_body}{around}"
    red_s, n_s = hl.CREDENTIAL.subn("[redacted]", text)
    red_b, n_b = hl.CREDENTIAL_BYTES.subn(b"[redacted]", text.encode("ascii"))
    assert n_s == n_b == 1 and secret not in red_s and (prefix + short_body) in red_s
    assert red_s.encode("ascii") == red_b and re.compile(hl.CREDENTIAL.pattern).findall(text) == [secret]


@given(raw=st.binary(max_size=128))
@_FAST
def test_bundle_is_frozen_and_assemble_is_deterministic(raw: bytes) -> None:
    bundle = hl.Bundle.of(CLAUDE, "p/s1.jsonl", raw)
    with pytest.raises(dataclasses.FrozenInstanceError):
        bundle.held = b"mutated"  # type: ignore[misc]
    assert hl.assemble(bundle) == hl.assemble(bundle)


@given(s=st.text(max_size=24), lines=st.lists(st.sampled_from(['{"a":1}', "[1,2]", "42", '"s"', "{bad", ""]), max_size=12))
@_FAST
def test_lift_parse_block_and_load_jsonl_text(s: str, lines: list[str]) -> None:
    blk = parse_block(s)
    assert blk.block_type == "text" and blk.content == {"text": s}
    assert parse_block(None).block_type == "unknown"
    parsed = load_jsonl_text("\n".join(lines))
    assert parsed == [{"a": 1}] * sum(ln == '{"a":1}' for ln in lines)


_INSTANT = st.datetimes(min_value=datetime(2026, 1, 1), max_value=datetime(2027, 1, 1), timezones=st.just(UTC))
_OFFSET = st.sampled_from([0, 60, -300, 330, 840, -720])  # minutes east of UTC
_SPELLING = st.sampled_from(["seconds", "milliseconds", "microseconds"])
# Within one conversation; zero often, so one instant is spelled several ways.
_NEAR = st.just(timedelta(0)) | st.timedeltas(min_value=timedelta(0), max_value=timedelta(hours=16))


def _stamp(instant, offset: int, spelling: str, z: bool) -> str:
    text = instant.astimezone(timezone(timedelta(minutes=offset))).isoformat(timespec=spelling)
    return text.replace("+00:00", "Z") if z and offset == 0 else text


@_FAST
@given(_INSTANT, st.lists(st.tuples(_NEAR, _OFFSET, _SPELLING, st.booleans()), min_size=1, max_size=5))
def test_conversation_bounds_are_the_earliest_and_latest_instants(base, stamps):
    """started_at and ended_at are the source strings naming the earliest and latest instants (NOW-7)."""
    texts = [_stamp(base + near, offset, spelling, z) for near, offset, spelling, z in stamps]

    def bounds(order: list[str]) -> tuple[str | None, str | None]:
        data = b"".join(
            (json.dumps({"type": "user", "sessionId": "s1", "uuid": f"u{i}", "timestamp": text,
                         "message": {"role": "user", "content": f"m{i}"}}) + "\n").encode()
            for i, text in enumerate(order)
        )
        (conversation,) = hl.assemble(hl.Bundle.of(CLAUDE, "projects/p/s1.jsonl", data)).conversations
        return conversation.started_at, conversation.ended_at

    started_at, ended_at = bounds(texts)
    assert started_at in texts and ended_at in texts
    instants = [to_utc(text) for text in texts]  # as written: a coarser spelling truncates
    assert to_utc(started_at) == min(instants)
    assert to_utc(ended_at) == max(instants)
    # Equal instants go to the smaller and the larger string, whatever the arrival order.
    assert (started_at, ended_at) == (min(zip(instants, texts))[1], max(zip(instants, texts))[1])
    assert bounds(texts[::-1]) == (started_at, ended_at)
