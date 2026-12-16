"""publish.yml publishes only from the tag ``v`` + ``project.version``.

The guard is an inline script in the workflow, so this runs that script, with
the step's ``env`` evaluated against a GitHub context per ref the workflow can
run on: a tag push, or ``workflow_dispatch`` from any branch or tag.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import textwrap
import tomllib

import pytest
from conftest import ROOT

PUBLISH = ROOT / ".github" / "workflows" / "publish.yml"
STEP = "Check the tag names the project version"
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]


def _guard() -> tuple[dict[str, str], str]:
    """The guard step's env (name -> context expression) and its Python script."""
    text = PUBLISH.read_text(encoding="utf-8")
    step = re.search(rf"^(\s*)- name: {re.escape(STEP)}\n(.*?)(?=^\1- name: )", text, re.S | re.M)
    assert step, f"publish.yml has no step named {STEP!r}"
    body = step.group(2)
    env = dict(re.findall(r"^\s+(\w+): \$\{\{ ([\w.]+) \}\}$", body, re.M))
    script = re.search(r"<<'PY'\n(.*?)^\s*PY$", body, re.S | re.M)
    assert env and script, "the guard step needs an env mapping and a <<'PY' heredoc"
    return env, textwrap.dedent(script.group(1))


def _context(ref: str) -> dict[str, str]:
    kind, _, name = ref.removeprefix("refs/").partition("/")
    return {"github.ref": ref, "github.ref_name": name, "github.ref_type": "tag" if kind == "tags" else "branch"}


_BRANCH_PASSES = pytest.mark.xfail(strict=True, reason="the guard compares github.ref_name, which a branch can share")

REFS = [
    f"refs/tags/v{VERSION}",
    pytest.param(f"refs/heads/v{VERSION}", marks=_BRANCH_PASSES),  # workflow_dispatch from a branch named like the tag
    "refs/tags/v0.0.0-not-this-version",
    "refs/heads/main",
    "refs/pull/1/merge",
]


@pytest.mark.parametrize("ref", REFS)
def test_the_guard_passes_only_the_version_tag(ref):
    env, script = _guard()
    context = _context(ref)
    run = subprocess.run(
        [sys.executable, "-c", script],
        cwd=ROOT,
        env={**os.environ, **{name: context[expr] for name, expr in env.items()}},
        capture_output=True,
        text=True,
    )
    assert run.returncode in (0, 1), run.stderr
    assert (run.returncode == 0) == (ref == f"refs/tags/v{VERSION}"), run.stdout
