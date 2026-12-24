"""The outside judge: the library decodes exactly as siftd's adapters do.

Opt-in. Skipped unless both are set:

- ``SIFTD_SRC``: a siftd checkout (read only: its fixtures are read in place);
- ``FROZEN``: a frozen snapshot with ``sources/{claude,codex,pi,antigravity}``.

and a Python with siftd installed is named by ``SIFTD_PYTHON`` (``./dev parity``
builds one). Every source under the snapshot for Claude Code, Codex, Pi and
Antigravity, and every siftd fixture for the eight formats siftd has (not Pi Roam), is decoded on both
sides. The complete record stream (each record with its unit), the complete
conversations and the ledger must be equal in canonical serialization.

Approved differences, each stated and counted in the report:

- A source whose last line is unterminated: the library holds that line; siftd
  decoded it. siftd is judged on the same complete lines (``truncate``), and its
  decode of the whole file is reported beside.
- siftd's live-git branch fallback is pinned to None on its side (the library
  never runs git); the report counts how often siftd would have asked git.
- A background-task log named under the live Antigravity root is read from the
  frozen copy on the siftd side; the library reads the conversation's captured
  ``tasks/`` directory.
- Each field in ``siftd_side.APPROVED_DIVERGENCES`` (Aider's superseded ids)
  stays in siftd; the siftd side clears and counts it. A field the run never
  clears fails.

The report (counts of sources, records, conversations and events, each
differing source with its first difference, and the snapshot's symlinks to
paths outside it, which neither side decodes) is written to ``PARITY_REPORT``
(default: ``parity-report.json`` in the scratch dir).

The siftd process runs with HOME and XDG_DATA_HOME, XDG_CONFIG_HOME,
XDG_STATE_HOME and XDG_CACHE_HOME pointed at fresh directories in a scratch
directory under ``$TMPDIR``; it never sees the user's own.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from collections import Counter
from datetime import UTC
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import canon  # noqa: E402

from harnesslog import Bundle, SideCache, assemble, discover, open_file, records  # noqa: E402
from harnesslog.decoders import HARNESSES  # noqa: E402

SIFTD_SRC = os.environ.get("SIFTD_SRC")
FROZEN = os.environ.get("FROZEN")
SIFTD_PYTHON = os.environ.get("SIFTD_PYTHON")

pytestmark = pytest.mark.skipif(
    not (SIFTD_SRC and FROZEN), reason="parity lane: set SIFTD_SRC and FROZEN (see ./dev parity)"
)

BY_NAME = {h.name: h for h in HARNESSES if h.name != "pi_roam"}
ROOT = Path(__file__).resolve().parents[2]
SIDE = Path(__file__).resolve().parent / "siftd_side.py"
FROZEN_ROOTS = {
    "claude_code": "sources/claude/projects",
    "codex_cli": "sources/codex/sessions",
    "pi_agent": "sources/pi/sessions",
    "antigravity_cli": "sources/antigravity/antigravity-cli",
}
LIVE_ANTIGRAVITY = "/home/kaygee/.gemini/antigravity-cli"
TOP_LEVEL_FIXTURES = {
    "claude_code_minimal.jsonl": "claude_code",
    "codex_cli_minimal.jsonl": "codex_cli",
    "pi_agent_minimal.jsonl": "pi_agent",
    "copilot_cli_minimal.jsonl": "copilot_cli",
    "copilot_cli_receipts.jsonl": "copilot_cli",
    "copilot_cli_delegated_receipts.jsonl": "copilot_cli",
    "copilot_cli_resumed_accounting.jsonl": "copilot_cli",
    "vscode_turn_patches.jsonl": "vscode",
    ".aider.chat.history.md": "aider",
}


@pytest.fixture(scope="module")
def scratch():
    with tempfile.TemporaryDirectory(prefix="harnesslog-parity-") as d:
        path = Path(d)
        for name in ("data", "config", "state", "cache"):
            (path / name).mkdir()
        yield path


def _siftd(job: dict, scratch: Path) -> list[dict]:
    if not SIFTD_PYTHON:
        pytest.skip("SIFTD_PYTHON names no Python with siftd installed (./dev parity builds one)")
    job_path = scratch / "job.json"
    out_path = scratch / "out.jsonl"
    job_path.write_text(json.dumps(job))
    env = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": str(scratch),
        "TZ": "UTC",
        "XDG_DATA_HOME": str(scratch / "data"),
        "XDG_CONFIG_HOME": str(scratch / "config"),
        "XDG_STATE_HOME": str(scratch / "state"),
        "XDG_CACHE_HOME": str(scratch / "cache"),
    }
    subprocess.run([SIFTD_PYTHON, "-I", str(SIDE), str(job_path), str(out_path)], env=env, check=True)
    return [json.loads(line) for line in out_path.read_text().splitlines()]


def _fixture_sources(scratch: Path) -> list[dict]:
    """siftd's own fixtures for its eight formats, read in place (SQL cases become a database in scratch)."""
    import sqlite3

    base = Path(SIFTD_SRC) / "tests" / "fixtures"
    out = []
    for name in sorted(BY_NAME):
        for case_dir in sorted((base / "adapters" / name).iterdir()):
            if not (case_dir / "expected.json").exists():
                continue
            setup = case_dir / "setup.sql"
            if setup.exists():
                db = scratch / "fixtures" / name / case_dir.name / "opencode.db"
                db.parent.mkdir(parents=True, exist_ok=True)
                if not db.exists():
                    conn = sqlite3.connect(db)
                    conn.executescript(setup.read_text())
                    conn.close()
                out.append({"harness": name, "kind": "sqlite", "path": str(db), "origin": "fixture"})
                continue
            (path,) = [f for f in case_dir.iterdir() if f.is_file() and f.name != "expected.json"]
            out.append({"harness": name, "kind": "file", "path": str(path), "origin": "fixture",
                        "identity_path": f"tests/fixtures/adapters/{name}/{case_dir.name}/{path.name}"})
    for file_name, name in TOP_LEVEL_FIXTURES.items():
        out.append({"harness": name, "kind": "file", "path": str(base / file_name), "origin": "fixture",
                    "identity_path": f"tests/fixtures/{file_name}"})
    return out


def _frozen_sources() -> list[dict]:
    """Every source each harness discovers under the snapshot. Not filtered by ``claims``: Pi's claim
    wants ``.pi/agent/sessions`` in the path, which a relocated snapshot does not have."""
    out = []
    for name, root in FROZEN_ROOTS.items():
        for path in sorted(BY_NAME[name].discover([Path(FROZEN) / root])):
            out.append({"harness": name, "kind": "file", "path": str(path), "origin": "frozen"})
    return out


def _links_outside_snapshot() -> dict[str, list[str]]:
    """Logs and sidecars in the snapshot that are symlinks to a path outside it, judged by the link's text
    alone (the target is never opened). Discovery on both sides skips them, as it skips any file that
    resolves outside its root. Claude Code links a forked session's sub-agent logs to the original's."""
    out: dict[str, list[str]] = {}
    for name, root in FROZEN_ROOTS.items():
        base = Path(FROZEN) / root
        for dirpath, _dirs, files in os.walk(base / "brain" if name == "antigravity_cli" else base):
            for file_name in files:
                path = Path(dirpath) / file_name
                if not file_name.endswith((".jsonl", ".json")) or not path.is_symlink():
                    continue
                target = os.readlink(path)
                if os.path.isabs(target) and not Path(target).is_relative_to(FROZEN):
                    out.setdefault(name, []).append(str(path))
    return {name: sorted(paths) for name, paths in out.items()}


def _held(spec: dict) -> int | None:
    """Where the last complete line ends, for a source whose final line is unterminated."""
    if spec["kind"] != "file" or not BY_NAME[spec["harness"]].lines:
        return None
    data = Path(spec["path"]).read_bytes()
    if not data or data.endswith(b"\n"):
        return None
    return data.rfind(b"\n") + 1


CACHE = SideCache()

EVENTS = ("prompts", "responses", "tool_calls")


def _events(conversations: list[dict]) -> dict[str, int]:
    """The events of canonical conversations: prompts, responses (preamble included) and tool calls."""
    out = dict.fromkeys(EVENTS, 0)
    for conv in conversations:
        responses = [r for p in conv["prompts"] for r in p["responses"]] + conv["preamble"]
        out["prompts"] += len(conv["prompts"])
        out["responses"] += len(responses)
        out["tool_calls"] += sum(len(r["tool_calls"]) for r in responses)
    return out


def _library(spec: dict, *, full: bool = False) -> dict:
    h = BY_NAME[spec["harness"]]
    path = Path(spec["path"])
    try:
        if not h.lines:
            bundle = Bundle(h, path)
        else:
            bundle = open_file(h, path, tz=UTC if h.local_time else None, cache=CACHE,
                               identity_path=spec.get("identity_path"))
        stream = [canon.record(at.unit, rec) for at, rec, _line in records(bundle)]
        assembly = assemble(bundle)
        conversations = canon.canon(assembly.conversations)
        ledger = canon.ledger(assembly.ledger)
    except Exception as e:
        return {"error": f"{type(e).__name__}: {e}"}
    if full:
        return {"records": stream, "conversations": conversations, "ledger": ledger}
    return {
        "records": canon.digest(stream),
        "n_records": len(stream),
        "conversations": canon.digest(conversations),
        "n_conversations": len(conversations),
        "n_events": _events(conversations),
        "ledger": canon.digest(ledger),
        "key": None if assembly.key is None else [assembly.key.sid, assembly.key.parent],
        "external_ids": [c["external_id"] for c in conversations],
        "key_disagreements": assembly.key_disagreements,
    }


PARTS = ("records", "conversations", "ledger")



def test_the_copied_goldens_are_siftds(scratch):
    """The goldens of siftd's formats under tests/fixtures/adapters are byte-identical to siftd's (so test_golden judges
    siftd's), but for what Codex CLI's are expected to give: they have a branch and a git remote that siftd's lack."""
    mine = ROOT / "tests" / "fixtures" / "adapters"
    theirs = Path(SIFTD_SRC) / "tests" / "fixtures" / "adapters"
    files = sorted(p.relative_to(mine) for name in BY_NAME for p in (mine / name).rglob("*") if p.is_file())
    assert len(files) == 96
    changed = {f for f in files if (mine / f).read_bytes() != (theirs / f).read_bytes()}
    assert all(f.parts[0] == "codex_cli" and f.name == "expected.json" for f in changed)


def test_discovery_finds_what_siftd_finds(scratch):
    roots = {name: [str(Path(FROZEN) / root)] for name, root in FROZEN_ROOTS.items()}
    theirs = {row["harness"]: row for row in _siftd({"mode": "discover", "roots": roots}, scratch)}
    for name, (root,) in roots.items():
        h = BY_NAME[name]
        assert sorted(str(p) for p in h.discover([Path(root)])) == theirs[name]["paths"], name
        assert sorted(str(p) for p in discover(h, [Path(root)])) == theirs[name]["claimed"], name


def test_tool_aliases_are_siftds_and_target_its_canonical_tools(scratch):
    """The alias tables are lifted unchanged, and every target is a tool siftd's storage seeds
    (siftd's test_tool_aliases property 1, which needs its taxonomy)."""
    rows = _siftd({"mode": "aliases", "harnesses": sorted(BY_NAME)}, scratch)
    canonical = set(rows[0]["canonical"])
    theirs = {row["harness"]: row["aliases"] for row in rows[1:]}
    for name, h in sorted(BY_NAME.items()):
        assert dict(h.tool_aliases) == theirs[name], name
        assert not {t for t in h.tool_aliases.values() if t not in canonical}, name


def test_every_source_decodes_as_siftd_decodes_it(scratch):
    sources = _fixture_sources(scratch) + _frozen_sources()
    for i, spec in enumerate(sources):
        spec["id"] = i
        held = _held(spec)
        if held is not None:
            spec["truncate"] = held
    whole = [{**s, "id": f"{s['id']}:whole", "truncate": None} for s in sources if s.get("truncate") is not None]
    job = {"mode": "digest", "sources": sources + whole, "task_log_remap": [
        LIVE_ANTIGRAVITY, str(Path(FROZEN) / FROZEN_ROOTS["antigravity_cli"])]}
    theirs = {row["id"]: row for row in _siftd(job, scratch)}

    report: dict = {"by_harness": {}, "differences": [], "approved": {}, "path_identity": {}}
    links = _links_outside_snapshot()
    report["links_outside_snapshot"] = links
    decoded = {spec["path"] for spec in sources}
    assert not decoded & {p for paths in links.values() for p in paths}, "a link out of the snapshot was decoded"
    counts: Counter = Counter()
    cleared: Counter = Counter()
    differing = []
    for spec in sources:
        mine, siftd = _library(spec), theirs[spec["id"]]
        group = f"{spec['origin']}:{spec['harness']}"
        counts[(group, "sources")] += 1
        counts[(group, "records")] += mine.get("n_records", 0)
        counts[(group, "conversations")] += mine.get("n_conversations", 0)
        for kind, n in mine.get("n_events", {}).items():
            counts[(group, kind)] += n
        counts[(group, "git_calls")] += siftd.get("git_calls", 0)
        for name, n in siftd.get("approved_divergences", {}).items():
            counts[(group, name)] += n
            cleared[name] += n
        for k in ("task_logs_named", "task_logs_read", "task_logs_outside"):
            counts[(group, k)] += siftd.get(k, 0)
        if spec.get("truncate") is not None:
            counts[(group, "held_final_line")] += 1
            w = theirs[f"{spec['id']}:whole"]
            report["approved"].setdefault("held_final_line", []).append({
                "path": spec["path"],
                "siftd_whole_file_records": w.get("n_records"),
                "siftd_complete_lines_records": siftd.get("n_records"),
                "library_records": mine.get("n_records"),
            })
        same = ("error" in mine) == ("error" in siftd) and (
            mine.get("error") == siftd.get("error") if "error" in mine else all(mine[p] == siftd[p] for p in PARTS)
        )
        if not same:
            differing.append(spec)
        if spec["origin"] == "frozen" and not BY_NAME[spec["harness"]].container and "key" in mine:
            entry = report["path_identity"].setdefault(
                spec["harness"], {"agree": 0, "no_conversation": 0, "disagree": []})
            if not mine["external_ids"]:
                entry["no_conversation"] += 1
            elif not mine["key_disagreements"]:
                entry["agree"] += 1
            else:
                entry["disagree"].append({"path": spec["path"], "key": mine["key"], "external_ids": mine["external_ids"]})

    if differing:
        full = {row["id"]: row for row in _siftd({**job, "mode": "full", "sources": differing}, scratch)}
        for spec in differing:
            mine, siftd = _library(spec, full=True), full[spec["id"]]
            where = (canon.first_difference(mine.get("error"), siftd.get("error"))
                     if "error" in mine or "error" in siftd else
                     next((f"{p}{d}" for p in PARTS if (d := canon.first_difference(mine[p], siftd[p]))), None))
            report["differences"].append({"harness": spec["harness"], "path": spec["path"], "first": where})

    report["approved"]["divergences"] = dict(cleared)
    for (group, what), n in sorted(counts.items()):
        report["by_harness"].setdefault(group, {})[what] = n
    report["totals"] = {
        "sources": sum(n for (g, w), n in counts.items() if w == "sources"),
        "records": sum(n for (g, w), n in counts.items() if w == "records"),
        "conversations": sum(n for (g, w), n in counts.items() if w == "conversations"),
        **{kind: sum(n for (g, w), n in counts.items() if w == kind) for kind in EVENTS},
        "differing_sources": len(report["differences"]),
    }
    out = Path(os.environ.get("PARITY_REPORT") or scratch / "parity-report.json")
    out.write_text(json.dumps(report, indent=1, ensure_ascii=False))
    print(f"\nparity report: {out}\n{json.dumps(report['totals'])}")
    for group, row in sorted(report["by_harness"].items()):
        print(f"  {group}: {row}")
    for diff in report["differences"][:20]:
        print(f"  DIFF {diff['harness']} {diff['path']}\n       {diff['first']}")
    assert not report["differences"], f"{len(report['differences'])} sources decode differently; see {out}"
    never = sorted(name for name, n in cleared.items() if n == 0)
    assert never == [], f"no source needed these; remove them from siftd_side.APPROVED_DIVERGENCES: {never}"
    assert len(cleared) <= 1
