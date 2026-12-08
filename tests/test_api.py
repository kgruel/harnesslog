"""Public functions no fix test reaches: discovery, merging ledgers, the errors, the lenient VS Code reader."""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path

import pytest
from conftest import BY_NAME, golden_bundle

from harnesslog import AdapterParseError, Bundle, Ledger, assemble, decode, discover, records
from harnesslog.decoders import HARNESSES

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


def test_the_errors_a_decode_raises_are_public(tmp_path):
    """siftd catches AdapterParseError around every parse; it must not reach into a private module."""
    import harnesslog

    assert issubclass(harnesslog.AdapterParseError, harnesslog.DecodeError)
    assert issubclass(harnesslog.AssemblyError, harnesslog.DecodeError)
    assert issubclass(harnesslog.NotCacheable, harnesslog.DecodeError)
    with pytest.raises(harnesslog.AdapterParseError, match="does not exist"):
        assemble(Bundle(BY_NAME["opencode"], tmp_path / "opencode.db"))


@pytest.mark.parametrize("case", ["json_format", "jsonl_tool_calls"])
def test_the_lenient_vscode_reader_feeds_decode_as_the_strict_one_does(case, tmp_path, at_root):
    """siftd's peek reads a live VS Code session leniently; its units decode as ingest's do."""
    from harnesslog.decoders import vscode

    bundle = golden_bundle("vscode", case, tmp_path)
    lenient = list(decode(vscode.read_lenient(bundle), vscode.HARNESS.decoder(bundle)))
    assert lenient == list(records(bundle))


def test_lenient_vscode_reading_yields_a_torn_patch_as_malformed(tmp_path, at_root):
    from harnesslog.decoders import vscode

    bundle = golden_bundle("vscode", "jsonl_tool_calls", tmp_path)
    torn = tmp_path / "chatSessions" / "torn.jsonl"
    torn.parent.mkdir()
    torn.write_bytes(Path(bundle.path).read_bytes() + b'{"kind": 1, "k": ["requ')
    live = Bundle(vscode.HARNESS, torn)
    with pytest.raises(AdapterParseError):
        list(records(live))
    out = list(decode(vscode.read_lenient(live), vscode.HARNESS.decoder(live)))
    assert out and any(type(rec).__name__ == "Unknown" for _at, rec, _line in out)


def test_fact_sources_name_only_the_files_facts_are_read_from(tmp_path):
    """OpenCode extracts no facts; the files its change detection watches are change_paths, not fact sources."""
    from harnesslog.decoders import opencode

    db = tmp_path / "opencode.db"
    assert opencode.HARNESS.facts is None and opencode.HARNESS.fact_sources(db) == ()
    assert opencode.change_paths(db) == (db, tmp_path / "opencode.db-wal")
    assert all(h.fact_sources(db) == () for h in HARNESSES if h.facts is None)
