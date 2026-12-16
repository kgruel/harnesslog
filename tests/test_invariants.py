"""Golden-fixture invariants: chunking independence, append stability, version pinning, and timestamp digits."""

from __future__ import annotations

import dataclasses
import hashlib
import random
from collections import Counter

import pytest
from conftest import BY_NAME, GOLDEN_DIR, ROOT, golden_bundle, golden_cases
from hypothesis import given
from hypothesis import strategies as st

from harnesslog import Bundle, decode_units, records
from harnesslog.lines import split_lines

LINE_CASES = [(n, c) for n, c in golden_cases() if BY_NAME[n].lines]
TAIL_CASES = [(n, c) for n, c in LINE_CASES if BY_NAME[n].unit_per_line]


def _data(bundle: Bundle) -> bytes:
    return b"".join(line.data for line in bundle.lines if line.data is not None) + bundle.held


def _prefix(bundle: Bundle, size: int) -> Bundle:
    lines, held = split_lines(_data(bundle)[:size])
    return dataclasses.replace(bundle, lines=tuple(lines), held=held)


def _boundaries(bundle: Bundle) -> list[int]:
    return [line.offset + len(line.data) for line in bundle.lines if line.offset is not None and line.data is not None]


def _chunked(bundle: Bundle, cuts: list[int]) -> list:
    h = bundle.harness
    decoder = h.decoder(dataclasses.replace(bundle, lines=()))
    out, start, lines = [], 0, list(bundle.lines)
    for lo, hi in zip([0, *cuts], [*cuts, len(lines)], strict=True):
        piece = dataclasses.replace(bundle, lines=tuple(lines[lo:hi]), held=b"")
        for at, rec, line in decode_units(h.read(piece), decoder, native=h.native, start=start):
            out.append((at, rec, line))
            if at.unit is not None:
                start = at.unit + 1
    finish = getattr(decoder, "finish", None)
    ends = [item for item in records(bundle) if item[0].part == "end"]
    assert len(ends) == len(finish() if finish else [])
    return out + ends


OUT_OF_STEP_ORDER = {
    ("antigravity_cli", "background_task"),
    ("antigravity_cli", "file_order"),
    ("antigravity_cli", "reminders"),
}


@pytest.mark.parametrize("name,case", TAIL_CASES)
def test_chunking_independence(name, case, tmp_path, at_root):
    full = golden_bundle(name, case, tmp_path)
    whole = list(records(full))
    n = len(full.lines)
    splits = [[], list(range(1, n))]
    rng = random.Random(f"{name}/{case}")
    splits += [sorted(rng.sample(range(1, n), rng.randint(1, n - 1))) for _ in range(10) if n > 1]
    for cuts in splits:
        same = _chunked(full, cuts) == whole
        if (name, case) in OUT_OF_STEP_ORDER and cuts:
            continue
        assert same, f"split at {cuts}"


def test_the_out_of_step_order_allowlist_is_still_needed(tmp_path, at_root):
    for name, case in OUT_OF_STEP_ORDER:
        full = golden_bundle(name, case, tmp_path)
        assert _chunked(full, list(range(1, len(full.lines)))) != list(records(full))


NOT_APPEND_STABLE = {"aider", "antigravity_cli"}


@pytest.mark.parametrize("name,case", LINE_CASES)
def test_append_stability(name, case, tmp_path, at_root):
    full = golden_bundle(name, case, tmp_path)
    whole = [item for item in records(full) if item[0].part == "unit"]
    unstable = [size for size in _boundaries(full)
                if [i for i in records(_prefix(full, size)) if i[0].part == "unit"] != whole[: len([i for i in records(_prefix(full, size)) if i[0].part == "unit"])]]
    if name not in NOT_APPEND_STABLE:
        assert not unstable


def test_the_append_stability_allowlist_is_still_needed(tmp_path, at_root):
    for name in NOT_APPEND_STABLE:
        found = False
        for n, case in LINE_CASES:
            if n != name:
                continue
            full = golden_bundle(n, case, tmp_path)
            whole = [item for item in records(full) if item[0].part == "unit"]
            for size in _boundaries(full):
                prefix = [item for item in records(_prefix(full, size)) if item[0].part == "unit"]
                found |= prefix != whole[: len(prefix)]
        assert found, f"{name} is append-stable over its goldens; remove it from NOT_APPEND_STABLE"


#: Per harness: (Harness.version, sha256 of its goldens' expected outputs).
PINS = {
    "aider": (1, "1a469af1354230c881822011f4f2b14974c7aa61422dff5efb3211c79c1e0789"),
    "antigravity_cli": (1, "374ebdccbd1d269f4f9361e4e5dce92779804c941da37aa726233feed4afb026"),
    "claude_code": (1, "7bfec14fc31b191ec12a4f48d64ebac339e7af0c185e42c5c82878dd67e571c3"),
    "codex_cli": (1, "f50721a441569c78693415ebd055b266796ded93c7138b2a2960a94eff42518c"),
    "copilot_cli": (1, "ff6271745b05ae823d0bb426e8d09d7c2ab6fb6d9e72c44dd81fb444d5116b29"),
    "opencode": (1, "7b5b2a598bb3d1b2171df90f1e363b5debc4ba2a5d0fb1cd69dbb6b44f09ec4d"),
    "pi_agent": (1, "d97f5482122c8a55ed54c2d98d0a9a7bee20d26f8793ebdaa808cb84817a1a8a"),
    "vscode": (1, "b4b59271cda3bade158f0424bf0da0298dc098750733c2d7d4cc40d737385206"),
}


def golden_digest(name: str) -> str:
    digest = hashlib.sha256()
    for case_dir in sorted((ROOT / GOLDEN_DIR / name).iterdir()):
        expected = case_dir / "expected.json"
        if expected.exists():
            digest.update(case_dir.name.encode() + b"\0" + expected.read_bytes() + b"\0")
    return digest.hexdigest()


@pytest.mark.parametrize("name", sorted(BY_NAME))
def test_version_pinning(name):
    assert (BY_NAME[name].version, golden_digest(name)) == PINS[name]


Pins = dict[str, tuple[int, str]]


def stale_pins(released: Pins, current: Pins) -> list[str]:
    """The formats whose pin moved since ``released`` without a version bump.

    Today the pin compares within one checkout only, so nothing is ever stale.
    """
    return []


_digests = st.text("0123456789abcdef", min_size=4, max_size=4)
_pins = st.dictionaries(st.sampled_from(sorted(PINS)), st.tuples(st.integers(1, 5), _digests), min_size=1)


@pytest.mark.xfail(strict=True, reason="NOW-5: a digest can change without a version bump")
@given(_pins, st.data())
def test_a_golden_change_without_a_version_bump_is_stale(released, data):
    name = data.draw(st.sampled_from(sorted(released)))
    version, digest = released[name]
    moved = data.draw(_digests.filter(lambda d: d != digest))
    assert stale_pins(released, {**released, name: (version, moved)}) == [name]


@pytest.mark.xfail(strict=True, reason="NOW-5: a version can go down")
@given(_pins, st.data())
def test_a_version_that_goes_down_is_stale(released, data):
    name = data.draw(st.sampled_from(sorted(released)))
    version, digest = released[name]
    lower = data.draw(st.integers(0, version - 1))
    assert stale_pins(released, {**released, name: (lower, digest)}) == [name]


@given(_pins, st.data())
def test_an_unchanged_digest_or_a_higher_version_is_not_stale(released, data):
    current = {
        name: (version + data.draw(st.integers(0, 2)), digest)
        if data.draw(st.booleans()) else (version + data.draw(st.integers(1, 2)), data.draw(_digests))
        for name, (version, digest) in released.items()
    }
    assert stale_pins(released, current) == []


TIME_FIELDS = ("at", "started_at", "ended_at", "completed_at", "timestamp")
CONVERTED_TIMES = {"aider", "opencode", "vscode"}


@pytest.mark.parametrize("name,case", [(n, c) for n, c in LINE_CASES if n not in CONVERTED_TIMES])
def test_a_record_keeps_the_sources_timestamp_digits(name, case, tmp_path, at_root):
    full = golden_bundle(name, case, tmp_path)
    seen: Counter[str] = Counter()
    for at, rec, line in records(full):
        for field in TIME_FIELDS:
            value = getattr(rec, field, None)
            if isinstance(value, str) and line is not None and line.data is not None:
                seen[field] += 1
                assert value.encode() in line.data, (at, field, value)
    assert sum(seen.values()) > 0 or name == "copilot_cli"
