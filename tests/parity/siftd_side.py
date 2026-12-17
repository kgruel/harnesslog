"""The siftd side of the parity lane. Runs in an environment where siftd is importable.

Usage: python siftd_side.py <job.json> <out.jsonl>

The job names the sources; for each, this decodes it with siftd's own adapter
(``siftd.adapters.<harness>``: its ``read`` and ``decoder`` through siftd's
``decode``, and its ``assemble``) and writes one JSON line: digests of the
canonical record stream, conversations and ledger (``"mode": "digest"``), or the
canonical values themselves (``"mode": "full"``). With ``"mode": "discover"`` it
lists what siftd's ``discover`` and ``can_handle`` find under each root; with
``"mode": "aliases"``, each adapter's ``TOOL_ALIASES`` and the canonical tools
siftd's storage seeds.

Two things siftd would read that the library does not are pinned, and counted,
so both sides see the same inputs:

- the live-git branch fallback (``siftd.git.get_worktree_branch``) returns None;
- a background-task log named by an absolute path under ``task_log_remap[0]``
  is read from the same place under ``task_log_remap[1]`` (the frozen copy); a
  log named anywhere else is not read at all (counted as ``outside``).

Each field in ``APPROVED_DIVERGENCES`` stays in siftd: it is cleared here, and
what was cleared is counted.

A source with ``"truncate": n`` is read as its first ``n`` bytes: the library
holds an unterminated final line, and this states siftd's decode of the same
complete lines.

The caller points XDG_DATA_HOME, XDG_CONFIG_HOME, XDG_STATE_HOME and
XDG_CACHE_HOME at fresh temporary directories; this never touches a database.
"""

from __future__ import annotations

import importlib
import io
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import canon  # noqa: E402
import siftd.git  # noqa: E402
from siftd.adapters import assembly as siftd_assembly  # noqa: E402
from siftd.adapters.contract import adapt  # noqa: E402
from siftd.domain.source import Source  # noqa: E402

GIT_CALLS = {"n": 0}
TASK_LOGS = {"named": 0, "read": 0, "outside": 0}
TRUNCATE: dict[str, int | None] = {"n": None}

#: Fields siftd's records and conversations carry that the library leaves to siftd, with why.
#: test_parity fails when the run clears none of a field, so a stale entry is removed.
APPROVED_DIVERGENCES: dict[str, str] = {
    "superseded_external_ids": "Aider's superseded ids: the spellings siftd's database recorded",
}


def _no_git(cwd):
    GIT_CALLS["n"] += 1
    return None


siftd.git.get_worktree_branch = _no_git


def _patch_truncation(module) -> None:
    original = getattr(module, "read_jsonl", None)
    if original is None:
        return

    def read_jsonl(source):
        if TRUNCATE["n"] is None:
            return original(source)
        data = source.as_path.read_bytes()[: TRUNCATE["n"]]
        return siftd_assembly.jsonl_units(io.BytesIO(data))

    module.read_jsonl = read_jsonl
    if getattr(module, "read", None) is original:
        module.read = read_jsonl


def _patch_task_log(module, remap) -> None:
    original = module._task_log

    def task_log(log_path: str):
        TASK_LOGS["named"] += 1
        if not (remap and log_path.startswith(remap[0])):
            TASK_LOGS["outside"] += 1
            return None
        out = original(remap[1] + log_path[len(remap[0]) :])
        TASK_LOGS["read"] += out is not None
        return out

    module._task_log = task_log


def _source(spec: dict) -> Source:
    metadata = {"identity_path": spec["identity_path"]} if spec.get("identity_path") else {}
    return Source(kind=spec["kind"], location=Path(spec["path"]), metadata=metadata)


def _decode(module, spec: dict) -> dict:
    source = _source(spec)
    TRUNCATE["n"] = spec.get("truncate")
    git_before, logs_before = GIT_CALLS["n"], dict(TASK_LOGS)
    try:
        records = [canon.record(None if origin == siftd_assembly.END_OF_STREAM else origin, rec)
                   for origin, rec in siftd_assembly.decode(module.read(source), module.decoder(source))]
        assembly = adapt(module).assemble(source)
        conversations = canon.canon(assembly.conversations)
        ledger = canon.ledger(assembly.ledger)
    except Exception as e:
        return {"error": f"{type(e).__name__}: {e}"}
    finally:
        TRUNCATE["n"] = None
    cleared = dict.fromkeys(APPROVED_DIVERGENCES, 0)
    for value in [rec for _origin, rec in records if rec["type"] == "Session"] + conversations:
        for name in APPROVED_DIVERGENCES:
            cleared[name] += len(value.get(name) or ())
            if name in value:
                value[name] = []
    return {
        "records": records,
        "conversations": conversations,
        "ledger": ledger,
        "approved_divergences": cleared,
        "git_calls": GIT_CALLS["n"] - git_before,
        "task_logs_named": TASK_LOGS["named"] - logs_before["named"],
        "task_logs_read": TASK_LOGS["read"] - logs_before["read"],
        "task_logs_outside": TASK_LOGS["outside"] - logs_before["outside"],
    }


def main(job_path: str, out_path: str) -> int:
    job = json.loads(Path(job_path).read_text())
    modules = {}
    names = {spec["harness"] for spec in job.get("sources", [])} | set(job.get("roots", {})) | set(job.get("harnesses", []))
    for name in names:
        module = importlib.import_module(f"siftd.adapters.{name}")
        _patch_truncation(module)
        if name == "antigravity_cli":
            _patch_task_log(module, job.get("task_log_remap"))
        modules[name] = module
    with open(out_path, "w", encoding="utf-8") as out:
        if job["mode"] == "aliases":
            from siftd.storage.sqlite import CANONICAL_TOOLS

            out.write(json.dumps({"canonical": sorted(t["name"] for t in CANONICAL_TOOLS)}) + "\n")
            for name in sorted(job["harnesses"]):
                out.write(json.dumps({"harness": name, "aliases": dict(modules[name].TOOL_ALIASES)}) + "\n")
            return 0
        if job["mode"] == "discover":
            for name, roots in job["roots"].items():
                found = list(modules[name].discover(roots))
                claimed = [str(s.location) for s in found if modules[name].can_handle(s)]
                out.write(json.dumps({"harness": name, "paths": sorted(str(s.location) for s in found),
                                      "claimed": sorted(claimed)}) + "\n")
            return 0
        for spec in job["sources"]:
            result = _decode(modules[spec["harness"]], spec)
            if job["mode"] == "digest" and "error" not in result:
                result = {
                    "records": canon.digest(result["records"]),
                    "n_records": len(result["records"]),
                    "conversations": canon.digest(result["conversations"]),
                    "n_conversations": len(result["conversations"]),
                    "ledger": canon.digest(result["ledger"]),
                    **{k: result[k] for k in ("approved_divergences", "git_calls", "task_logs_named",
                                              "task_logs_read", "task_logs_outside")},
                }
            out.write(json.dumps({"id": spec["id"], **result}, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1], sys.argv[2]))
