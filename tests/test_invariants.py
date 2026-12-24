"""Golden-fixture invariants: chunking independence, append stability, version pinning, and timestamp digits."""

from __future__ import annotations

import ast
import dataclasses
import hashlib
import random
import subprocess
from collections import Counter
from pathlib import Path
from typing import NamedTuple

import pytest
from conftest import BY_NAME, GOLDEN_ROOT, ROOT, golden_cases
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
def test_chunking_independence(name, case, golden_bundle):
    full = golden_bundle(name, case)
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


def test_the_out_of_step_order_allowlist_is_still_needed(golden_bundle):
    for name, case in OUT_OF_STEP_ORDER:
        full = golden_bundle(name, case)
        assert _chunked(full, list(range(1, len(full.lines)))) != list(records(full))


NOT_APPEND_STABLE = {"aider", "antigravity_cli", "pi_roam"}


@pytest.mark.parametrize("name,case", LINE_CASES)
def test_append_stability(name, case, golden_bundle):
    full = golden_bundle(name, case)
    whole = [item for item in records(full) if item[0].part == "unit"]
    unstable = [size for size in _boundaries(full)
                if [i for i in records(_prefix(full, size)) if i[0].part == "unit"] != whole[: len([i for i in records(_prefix(full, size)) if i[0].part == "unit"])]]
    if name not in NOT_APPEND_STABLE:
        assert not unstable


def test_the_append_stability_allowlist_is_still_needed(golden_bundle):
    for name in NOT_APPEND_STABLE:
        found = False
        for n, case in LINE_CASES:
            if n != name:
                continue
            full = golden_bundle(n, case)
            whole = [item for item in records(full) if item[0].part == "unit"]
            for size in _boundaries(full):
                prefix = [item for item in records(_prefix(full, size)) if item[0].part == "unit"]
                found |= prefix != whole[: len(prefix)]
        assert found, f"{name} is append-stable over its goldens; remove it from NOT_APPEND_STABLE"


class Pin(NamedTuple):
    version: int
    goldens_sha256: str


PINS = {
    "aider": Pin(version=2, goldens_sha256="1a469af1354230c881822011f4f2b14974c7aa61422dff5efb3211c79c1e0789"),
    "antigravity_cli": Pin(version=2, goldens_sha256="374ebdccbd1d269f4f9361e4e5dce92779804c941da37aa726233feed4afb026"),
    "claude_code": Pin(version=3, goldens_sha256="7bfec14fc31b191ec12a4f48d64ebac339e7af0c185e42c5c82878dd67e571c3"),
    "codex_cli": Pin(version=3, goldens_sha256="a0dd11bbc843f73fd5358edd9c7edea7a8b2242a3d71195616d1ce4526726d67"),
    "copilot_cli": Pin(version=2, goldens_sha256="ff6271745b05ae823d0bb426e8d09d7c2ab6fb6d9e72c44dd81fb444d5116b29"),
    "opencode": Pin(version=2, goldens_sha256="7b5b2a598bb3d1b2171df90f1e363b5debc4ba2a5d0fb1cd69dbb6b44f09ec4d"),
    "pi_agent": Pin(version=3, goldens_sha256="d97f5482122c8a55ed54c2d98d0a9a7bee20d26f8793ebdaa808cb84817a1a8a"),
    "pi_roam": Pin(version=1, goldens_sha256="5eb57dfd21c37fa0d96caafd11f4f410d9a4a528b7571405b1ff6c3fb057c8e2"),
    "vscode": Pin(version=2, goldens_sha256="b4b59271cda3bade158f0424bf0da0298dc098750733c2d7d4cc40d737385206"),
}


def golden_digest(name: str) -> str:
    digest = hashlib.sha256()
    for case_dir in sorted((GOLDEN_ROOT / name).iterdir()):
        expected = case_dir / "expected.json"
        if expected.exists():
            digest.update(case_dir.name.encode() + b"\0" + expected.read_bytes() + b"\0")
    return digest.hexdigest()


@pytest.mark.parametrize("name", sorted(BY_NAME))
def test_version_pinning(name):
    assert Pin(BY_NAME[name].version, golden_digest(name)) == PINS[name]


def test_the_package_version_is_the_project_version():
    """publish.yml checks pyproject.toml's version against the tag; this keeps ``__version__`` equal to it."""
    import tomllib

    import harnesslog

    assert harnesslog.__version__ == tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]


Pins = dict[str, Pin]


def stale_pins(released: Pins, current: Pins) -> list[str]:
    """The formats whose pin moved since ``released`` without a version bump.

    Per format in both: the version may not go down, and a changed digest needs
    a greater version. A format new since ``released`` has nothing to compare.
    """
    stale = []
    for name in sorted(released.keys() & current.keys()):
        was, now = released[name], current[name]
        if now.version < was.version or (now.goldens_sha256 != was.goldens_sha256 and now.version == was.version):
            stale.append(name)
    return stale


def _git(*args: str, cwd: Path = ROOT) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)


def released_pins(root: Path = ROOT) -> tuple[str, Pins]:
    """The last release tag reachable from HEAD, other than HEAD's own, and the PINS this file held there.

    publish.yml runs CI on the commit a new tag names; that tag is the release
    being checked, not the one to compare with.
    """
    if _git("rev-parse", "--is-inside-work-tree", cwd=root).returncode != 0:
        pytest.skip("not a git checkout (an sdist): no release to compare the pins with")
    own = _git("tag", "--points-at", "HEAD", "--list", "v[0-9]*", cwd=root).stdout.split()
    exclude = [arg for tag in own for arg in ("--exclude", tag)]
    described = _git("describe", "--tags", "--abbrev=0", "--match", "v[0-9]*", *exclude, "HEAD", cwd=root)
    assert described.returncode == 0, (
        f"no release tag reachable from HEAD ({described.stderr.strip()}). "
        "CI must check out history and tags: actions/checkout with fetch-depth: 0"
    )
    tag = described.stdout.strip()
    source = _git("show", f"{tag}:tests/test_invariants.py", cwd=root)
    assert source.returncode == 0, source.stderr
    for node in ast.parse(source.stdout).body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "PINS" for t in node.targets):
            assert isinstance(node.value, ast.Dict)
            return tag, {ast.literal_eval(k): _pin(v) for k, v in zip(node.value.keys, node.value.values, strict=True)
                         if k is not None}
    raise AssertionError(f"{tag}:tests/test_invariants.py has no PINS")


def _pin(node: ast.expr) -> Pin:
    """A released pin: a ``Pin(...)`` call, or the plain tuple an older release wrote."""
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "Pin":
        return Pin(*map(ast.literal_eval, node.args),
                   **{k.arg: ast.literal_eval(k.value) for k in node.keywords if k.arg is not None})
    return Pin(*ast.literal_eval(node))


def test_golden_output_changes_only_with_a_version_bump_since_the_last_release():
    """NOW-5: PINS can be edited as easily as a decoder, so compare it with the released PINS."""
    tag, released = released_pins()
    assert stale_pins(released, PINS) == [], f"bump Harness.version: golden output changed since {tag}"


def _release(repo: Path, pins: Pins, tag: str) -> None:
    (repo / "tests").mkdir(exist_ok=True)
    (repo / "tests" / "test_invariants.py").write_text(f"PINS = {pins!r}\n")
    for args in (("add", "-A"), ("commit", "-q", "-m", tag), ("tag", tag)):
        run = _git("-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", *args, cwd=repo)
        assert run.returncode == 0, run.stderr


def test_a_release_commit_compares_its_pins_with_the_release_before_it(tmp_path):
    """publish.yml runs CI on the commit it tags: HEAD's own tag would compare PINS with itself."""
    assert _git("init", "-q", cwd=tmp_path).returncode == 0
    _release(tmp_path, {"aider": Pin(version=1, goldens_sha256="aaaa")}, "v0.1.0")
    _release(tmp_path, {"aider": Pin(version=1, goldens_sha256="bbbb")}, "v0.2.0")
    assert released_pins(tmp_path) == ("v0.1.0", {"aider": Pin(version=1, goldens_sha256="aaaa")})


_digests = st.text("0123456789abcdef", min_size=4, max_size=4)
_pins = st.dictionaries(st.sampled_from(sorted(PINS)), st.builds(Pin, st.integers(1, 5), _digests), min_size=1)


@given(_pins, st.data())
def test_a_golden_change_without_a_version_bump_is_stale(released, data):
    name = data.draw(st.sampled_from(sorted(released)))
    version, digest = released[name]
    moved = data.draw(_digests.filter(lambda d: d != digest))
    assert stale_pins(released, {**released, name: Pin(version, moved)}) == [name]


@given(_pins, st.data())
def test_a_version_that_goes_down_is_stale(released, data):
    name = data.draw(st.sampled_from(sorted(released)))
    version, digest = released[name]
    lower = data.draw(st.integers(0, version - 1))
    assert stale_pins(released, {**released, name: Pin(lower, digest)}) == [name]


@given(_pins, st.data())
def test_an_unchanged_digest_or_a_higher_version_is_not_stale(released, data):
    current = {
        name: Pin(version + data.draw(st.integers(0, 2)), digest)
        if data.draw(st.booleans()) else Pin(version + data.draw(st.integers(1, 2)), data.draw(_digests))
        for name, (version, digest) in released.items()
    }
    assert stale_pins(released, current) == []


TIME_FIELDS = ("at", "started_at", "ended_at", "completed_at", "timestamp")
CONVERTED_TIMES = {"aider", "opencode", "pi_roam", "vscode"}


@pytest.mark.parametrize("name,case", [(n, c) for n, c in LINE_CASES if n not in CONVERTED_TIMES])
def test_a_record_keeps_the_sources_timestamp_digits(name, case, golden_bundle):
    full = golden_bundle(name, case)
    seen: Counter[str] = Counter()
    for at, rec, line in records(full):
        for field in TIME_FIELDS:
            value = getattr(rec, field, None)
            if isinstance(value, str) and line is not None and line.data is not None:
                seen[field] += 1
                assert value.encode() in line.data, (at, field, value)
    assert sum(seen.values()) > 0 or name == "copilot_cli"
