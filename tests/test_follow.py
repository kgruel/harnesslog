"""The live tail: a file written in pieces and polled decodes as the whole file does."""

from __future__ import annotations

import json
import random

import pytest
from conftest import BY_NAME, golden_bundle, golden_cases
from test_invariants import OUT_OF_STEP_ORDER

from harnesslog import Follower, open_file, records

CLAUDE = BY_NAME["claude_code"]
TAIL_CASES = [
    (n, c) for n, c in golden_cases()
    if BY_NAME[n].lines and BY_NAME[n].unit_per_line and (n, c) not in OUT_OF_STEP_ORDER
]


def _unit_records(bundle):
    return [item for item in records(bundle) if item[0].part == "unit"]


@pytest.mark.parametrize("name,case", TAIL_CASES)
def test_a_file_written_in_pieces_follows_to_the_records_of_the_whole(name, case, tmp_path, at_root):
    source = golden_bundle(name, case, tmp_path)
    data = b"".join(line.data for line in source.lines)
    path = tmp_path / "live" / source.path.name
    path.parent.mkdir()
    path.write_bytes(b"")
    follower = Follower(source.harness, path)
    got = []
    rng = random.Random(case)
    cuts = sorted(rng.sample(range(1, len(data)), min(8, len(data) - 1)))  # mid-line cuts included
    for lo, hi in zip([0, *cuts], [*cuts, len(data)], strict=True):
        with path.open("ab") as f:
            f.write(data[lo:hi])
        new, reset = follower.poll()
        assert not reset
        got.extend(new)
    assert got == _unit_records(open_file(source.harness, path))


def test_since_returns_only_records_from_that_line_on(tmp_path):
    path = tmp_path / "p" / "s1.jsonl"
    path.parent.mkdir()
    units = [{"type": "user", "sessionId": "s1", "timestamp": f"2026-12-07T10:00:0{i}Z", "uuid": f"u{i}",
              "message": {"role": "user", "content": f"m{i}"}} for i in range(4)]
    path.write_text("".join(json.dumps(u) + "\n" for u in units))
    got, _ = Follower(CLAUDE, path, since=3).poll()
    assert {at.line for at, _rec, _line in got} == {3, 4}


def test_a_truncated_or_replaced_file_resets(tmp_path):
    path = tmp_path / "p" / "s1.jsonl"
    path.parent.mkdir()
    one = json.dumps({"type": "user", "sessionId": "s1", "timestamp": "2026-12-07T10:00:00Z", "uuid": "u1",
                      "message": {"role": "user", "content": "first"}}) + "\n"
    path.write_text(one * 3)
    follower = Follower(CLAUDE, path)
    assert len(follower.poll()[0]) == 3
    path.write_text(one)  # truncated
    again, reset = follower.poll()
    assert reset and [at.line for at, _r, _l in again] == [1]
    replacement = tmp_path / "other.jsonl"
    replacement.write_text(one * 2)
    replacement.replace(path)  # a new inode at the same path
    again, reset = follower.poll()
    assert reset and [at.line for at, _r, _l in again] == [1, 2]


def test_a_missing_file_yields_nothing_until_it_appears(tmp_path):
    path = tmp_path / "p" / "s1.jsonl"
    follower = Follower(CLAUDE, path)
    assert follower.poll() == ([], False)
    path.parent.mkdir()
    path.write_text(json.dumps({"type": "user", "sessionId": "s1", "timestamp": "2026-12-07T10:00:00Z",
                                "message": {"role": "user", "content": "hi"}}) + "\n")
    assert len(follower.poll()[0]) == 1


@pytest.mark.parametrize("name", ["aider", "opencode", "vscode"])
def test_a_format_whose_units_span_lines_cannot_be_followed(name, tmp_path):
    with pytest.raises(ValueError, match="cannot be followed"):
        Follower(BY_NAME[name], tmp_path / "x")
