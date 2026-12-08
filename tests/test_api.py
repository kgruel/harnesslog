"""Public functions that no fix test reaches: discovery, and merging ledgers."""

from __future__ import annotations

import dataclasses
import json

from conftest import BY_NAME

from harnesslog import Bundle, Ledger, assemble, discover

CLAUDE = BY_NAME["claude_code"]
PI = BY_NAME["pi_agent"]


def test_discover_yields_only_the_paths_the_harness_claims(tmp_path):
    mine, other = tmp_path / "mine.jsonl", tmp_path / "other.jsonl"
    asked = []

    def walk(roots):
        asked.append(roots)
        return iter([mine, other])

    h = dataclasses.replace(CLAUDE, discover=walk, claims=lambda path: path == mine)
    assert list(discover(h, [tmp_path])) == [mine]
    assert asked == [[tmp_path]]


def test_discover_filters_a_real_harness_walk_through_its_claim(tmp_path):
    """Pi's walk yields every .jsonl under a root; only those under a .pi/agent/sessions tree are its own."""
    sessions = tmp_path / "home" / ".pi" / "agent" / "sessions" / "--proj--"
    sessions.mkdir(parents=True)
    (sessions / "2026-12-07T10-00-00-000Z_0a1b.jsonl").write_text("{}\n")
    stray = tmp_path / "elsewhere" / "notes.jsonl"
    stray.parent.mkdir()
    stray.write_text("{}\n")
    walked = set(PI.discover([tmp_path]))
    assert stray in walked
    assert set(discover(PI, [tmp_path])) == walked - {stray} == {sessions / "2026-12-07T10-00-00-000Z_0a1b.jsonl"}


def _log(*texts: str) -> bytes:
    return b"".join(
        json.dumps({"type": "user", "sessionId": "s1", "timestamp": "2026-12-07T10:00:00Z", "uuid": f"u-{t}",
                    "message": {"role": "user", "content": t}}).encode() + b"\n"
        for t in texts
    )


def test_merging_ledgers_adds_every_count_including_lines():
    one = assemble(Bundle.of(CLAUDE, "p/s1.jsonl", _log("hi") + b"\n")).ledger
    two = assemble(Bundle.of(CLAUDE, "p/s2.jsonl", _log("a", "b") + b'{"held')).ledger
    merged = Ledger()
    merged.merge(one)
    merged.merge(two)
    assert merged.lines == one.lines + two.lines == {"unit": 3, "blank": 1, "held": 1}
    assert (merged.units, merged.records) == (one.units + two.units, one.records + two.records)
    assert merged.dispositions == one.dispositions + two.dispositions
