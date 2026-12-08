"""The design's invariants (lib-harness section 9), held over siftd's goldens.

1. Conservation, per address: every line of every prefix is accounted for once,
   every unit yields at least one record, and every record has one disposition.
2. Purity: see test_purity.py.
3. Chunking independence: decoding lines all at once, one at a time, or in
   seeded random splits gives the same addressed records.
4. Path identity: see test_fixes.py (the session key) and the parity lane
   (measured over real sources).
5. Append stability: a prefix's unit records appear unchanged in the full decode.
6. Version pinning: each harness's goldens are pinned next to its version.

Plus the timestamp rule that replaced the design's UTC-instant regex (note 05):
a record keeps the source's timestamp digits.
"""

from __future__ import annotations

import dataclasses
import hashlib
import random
from collections import Counter

import pytest
from conftest import BY_NAME, GOLDEN_DIR, ROOT, golden_bundle, golden_cases

from harnesslog import Bundle, assemble, decode_units, records
from harnesslog.lines import split_lines

LINE_CASES = [(n, c) for n, c in golden_cases() if BY_NAME[n].lines]
TAIL_CASES = [(n, c) for n, c in LINE_CASES if BY_NAME[n].unit_per_line]


def _data(bundle: Bundle) -> bytes:
    return b"".join(line.data for line in bundle.lines) + bundle.held


def _prefix(bundle: Bundle, size: int) -> Bundle:
    lines, held = split_lines(_data(bundle)[:size])
    return dataclasses.replace(bundle, lines=tuple(lines), held=held)


def _boundaries(bundle: Bundle) -> list[int]:
    return [line.offset + len(line.data) for line in bundle.lines]


def _assert_conserved(bundle: Bundle) -> None:
    assembly = assemble(bundle)
    ledger = assembly.ledger
    out = list(records(bundle))
    # every record has exactly one disposition
    assert ledger.records == len(out) == sum(ledger.dispositions.values())
    # every unit yields at least one record, with contiguous indices
    per_unit: dict[int, list[int]] = {}
    for at, _rec, _line in out:
        if at.part == "unit":
            per_unit.setdefault(at.unit, []).append(at.i)
    assert sorted(per_unit) == list(range(ledger.units))
    assert all(sorted(i) == list(range(len(i))) for i in per_unit.values())
    # every line is accounted for once: a unit's first line, malformed, blank, or inside a unit
    read = {k: v for k, v in ledger.lines.items() if k != "held"}
    assert sum(read.values()) == len(bundle.lines)
    assert ledger.lines.get("held", 0) == (1 if bundle.held else 0)
    starts = {line.n for at, _rec, line in out if at.part == "unit" and line is not None}
    assert len(starts) == read.get("unit", 0) + read.get("malformed", 0)
    # per address, not per count (review §7): no line starts two units, and in a format of one unit
    # per line every line is a unit's or blank, so a reader that feeds line 5 twice and drops line 6 fails.
    # (No golden has the one exception, a lone CR in an Aider line: see test_fixes.)
    unit_lines = [line.n for at, _rec, line in out if at.part == "unit" and at.i == 0 and line is not None]
    assert len(unit_lines) == len(set(unit_lines)) == ledger.units
    if bundle.harness.unit_per_line:
        blank = {line.n for line in bundle.lines if not line.data.strip()}
        assert set(unit_lines) | blank == {line.n for line in bundle.lines}
        assert not set(unit_lines) & blank
    # a record's address is its line's
    for at, _rec, line in out:
        if line is not None:
            assert (at.line, at.offset) == (line.n, line.offset)


@pytest.mark.parametrize("name,case", LINE_CASES)
def test_conservation_over_every_prefix(name, case, tmp_path, at_root):
    full = golden_bundle(name, case, tmp_path)
    data = _data(full)
    sizes = sorted({0, *_boundaries(full), *(b - 1 for b in _boundaries(full) if b > 1), len(data)})
    for size in sizes:  # every line boundary, and one byte short of each (an unterminated line)
        _assert_conserved(_prefix(full, size))


def _chunked(bundle: Bundle, cuts: list[int]) -> list:
    """Decode ``bundle``'s lines in pieces through one decoder, as a live tail does, then finish."""
    h = bundle.harness
    decoder = h.decoder(dataclasses.replace(bundle, lines=()))
    out = []
    start = 0
    lines = list(bundle.lines)
    for lo, hi in zip([0, *cuts], [*cuts, len(lines)], strict=True):
        piece = dataclasses.replace(bundle, lines=tuple(lines[lo:hi]), held=b"")
        for at, rec, line in decode_units(h.read(piece), decoder, native=h.native, start=start):
            out.append((at, rec, line))
            start = at.unit + 1
    finish = getattr(decoder, "finish", None)
    full = list(records(bundle))
    ends = [item for item in full if item[0].part == "end"]
    assert len(ends) == len(finish() if finish else [])
    return out + ends


#: Antigravity reads a transcript in step order, so steps written out of order sort
#: only within a piece. These goldens have out-of-order steps.
OUT_OF_STEP_ORDER = {
    ("antigravity_cli", "background_task"),  # steps 949, 948
    ("antigravity_cli", "file_order"),  # steps 2, 1
    ("antigravity_cli", "reminders"),  # steps 6, 5
}


@pytest.mark.parametrize("name,case", TAIL_CASES)
def test_chunking_independence(name, case, tmp_path, at_root):
    full = golden_bundle(name, case, tmp_path)
    whole = list(records(full))
    n = len(full.lines)
    splits = [[], list(range(1, n))]  # all at once; one line at a time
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


#: Harnesses whose units are not fixed when their first line is: Aider's units span lines
#: and a session's end is the next header; Antigravity sorts steps by index.
NOT_APPEND_STABLE = {"aider", "antigravity_cli"}


@pytest.mark.parametrize("name,case", LINE_CASES)
def test_append_stability(name, case, tmp_path, at_root):
    full = golden_bundle(name, case, tmp_path)
    whole = [item for item in records(full) if item[0].part == "unit"]
    unstable = []
    for size in _boundaries(full):
        prefix = [item for item in records(_prefix(full, size)) if item[0].part == "unit"]
        if prefix != whole[: len(prefix)]:
            unstable.append(size)
    if name in NOT_APPEND_STABLE:
        return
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


#: Per harness: (Harness.version, sha256 of its goldens' expected outputs). A decoder
#: change that changes a golden must bump the version, or a cache keyed on it lies.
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


#: Record fields that hold a time read from the source.
TIME_FIELDS = ("at", "started_at", "ended_at", "completed_at", "timestamp")
#: Formats whose source writes no ISO digits: Aider writes local wall time, which
#: becomes a UTC instant; OpenCode and VS Code write epoch milliseconds.
CONVERTED_TIMES = {"aider", "opencode", "vscode"}


@pytest.mark.parametrize("name,case", [(n, c) for n, c in LINE_CASES if n not in CONVERTED_TIMES])
def test_a_record_keeps_the_sources_timestamp_digits(name, case, tmp_path, at_root):
    """Note 05: keep the source's digits; sln's canonical instant form is the emitter's job."""
    full = golden_bundle(name, case, tmp_path)
    seen: Counter[str] = Counter()
    for at, rec, line in records(full):
        for field in TIME_FIELDS:
            value = getattr(rec, field, None)
            if isinstance(value, str) and line is not None:
                seen[field] += 1
                assert value.encode() in line.data, (at, field, value)
    assert sum(seen.values()) > 0 or name == "copilot_cli"
