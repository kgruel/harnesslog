"""Each harness's own sources are claimed by that harness alone (NOW-4).

A consumer that routes a bare path to the first claimant in ``HARNESSES``
decodes it with whichever harness comes first, so two claimants of one
harness's source is a misroute. The population is enumerable: every default
root of every decoder module, times the layouts its ``discover`` globs; and a
source of each harness in a folder that a person chose, which has no name that
says whose it is. No overlap is kept: a second claimant of any source fails.
"""

from __future__ import annotations

import importlib
import json
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path, PurePosixPath
from unittest.mock import patch

import pytest
from conftest import BY_NAME, GOLDEN_ROOT, ROOT, golden_cases, golden_input
from hypothesis import given, settings
from hypothesis import strategies as st

from harnesslog import discover
from harnesslog.decoders import HARNESSES

_UUID = "01a0ddd6-2102-74fb-ad28-24e2c496fd7b"

LAYOUTS: dict[str, tuple[str, ...]] = {
    "aider": ("proj/.aider.chat.history.md",),
    "antigravity_cli": (
        "brain/c1/.system_generated/logs/transcript_full.jsonl",
        "brain/c1/.system_generated/logs/transcript.jsonl",
    ),
    "claude_code": ("-work-proj/s1.jsonl", "-work-proj/s1/subagents/agent-a1.jsonl"),
    "codex_cli": ("2026/12/07/rollout-2026-12-07T10-00-00-x.jsonl", f"rollout-2026-12-07T10-00-00-{_UUID}.jsonl"),
    "copilot_cli": ("abc/events.jsonl",),
    "opencode": ("opencode.db",),
    "pi_agent": ("--work-proj--/2026-12-07T10-00-00-000Z_x.jsonl", "--work-proj--/named-by-hand.jsonl"),
    "pi_roam": ("default/workers/s1/store.sqlite",),
    "vscode": (
        "abc/chatSessions/s.json",
        "abc/chatSessions/s.jsonl",
        "emptyWindowChatSessions/s.json",
        "emptyWindowChatSessions/s.jsonl",
    ),
}

#: Roots an environment variable selects in place of the defaults: ``$COPILOT_HOME/session-state``.
ENV_ROOTS = {"copilot_cli": ("/srv/copilot-home/session-state",)}


def _roots(name: str) -> list[str]:
    return [*importlib.import_module(f"harnesslog.decoders.{name}").DEFAULT_LOCATIONS, *ENV_ROOTS.get(name, ())]


def _claimants(path: Path) -> list[str]:
    return [h.name for h in HARNESSES if h.claims(path)]


def _misclaimed(name: str, root: Path) -> dict[str, list[str]]:
    claimed = {str(path): _claimants(path) for path in (root / layout for layout in LAYOUTS[name])}
    return {path: by for path, by in claimed.items() if by != [name]}


def test_every_harness_has_layouts():
    assert set(LAYOUTS) == set(BY_NAME)


def test_each_default_layout_is_claimed_by_its_harness_alone():
    misclaimed = {}
    for name in sorted(LAYOUTS):
        for root in _roots(name):
            misclaimed |= _misclaimed(name, Path(root).expanduser())
    assert misclaimed == {}


_segment = st.sampled_from(["data", "mnt", "backup", "u", "Kyle Home", "x#y", "-proj"])


@given(st.lists(_segment, min_size=1, max_size=3), st.sampled_from(sorted(LAYOUTS)), st.data())
def test_a_layout_under_a_relocated_root_is_claimed_by_its_harness_alone(prefix, name, data):
    """A copy of a default root elsewhere (a backup, another mount) keeps its one claimant."""
    root = data.draw(st.sampled_from(_roots(name)))
    relocated = Path("/", *prefix, PurePosixPath(root.removeprefix("~/").lstrip("/")))
    assert _misclaimed(name, relocated) == {}


#: How a source lies in a folder that is not its harness's own, where that is less than in its own: Codex and Pi know
#: a source by the whole of the name they give it, Copilot CLI by ``session-state/<id>``.
ELSEWHERE = LAYOUTS | {
    "codex_cli": LAYOUTS["codex_cli"][1:],
    "pi_agent": LAYOUTS["pi_agent"][:1],
    "copilot_cli": ("session-state/abc/events.jsonl",),
}
_CASES = {name: [case for harness, case in golden_cases() if harness == name] for name in BY_NAME}
_folder = st.sampled_from(
    ["data", "Kyle Home", "x#y", "sessions", "projects", "agent", "session-state", "brain", "logs", "workers"]
)


def _write_source(name: str, case: str, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    setup_sql = GOLDEN_ROOT / name / case / "setup.sql"
    if setup_sql.exists():
        with closing(sqlite3.connect(path)) as db:
            db.execute("PRAGMA synchronous=OFF")
            db.executescript(setup_sql.read_text())
    else:
        path.write_bytes((ROOT / golden_input(name, case)).read_bytes())


@settings(max_examples=40, deadline=None)
@given(st.lists(_folder | st.just("chatSessions"), max_size=2), _folder, st.data())
def test_of_the_sources_in_any_folder_each_is_claimed_by_its_harness_alone(above, named, data):
    """A source of each harness in one folder, whatever that and those above it are called: each has one claimant, and
    each harness that is told to look there finds its own. (What lies in a ``chatSessions`` itself is VS Code's.) Of the
    files that are no database, only the one named as Pi names them is opened."""
    opened: list[Path] = []
    really_open = Path.open

    def open_noted(path: Path, *args, **kwargs):
        opened.append(path)
        return really_open(path, *args, **kwargs)

    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp, *above, named)
        sources = {name: folder / data.draw(st.sampled_from(ELSEWHERE[name]), label=name) for name in BY_NAME}
        for name, path in sources.items():
            _write_source(name, data.draw(st.sampled_from(_CASES[name])), path)
        with patch.object(Path, "open", open_noted):
            assert {name: _claimants(path) for name, path in sources.items()} == {name: [name] for name in BY_NAME}
            assert {h.name: [*discover(h, [folder])] for h in HARNESSES} == {n: [path] for n, path in sources.items()}
        assert set(opened) == {sources["pi_agent"]}


_HEADER = {"type": "session", "version": 3, "id": _UUID, "timestamp": "2026-12-07T10:00:00.000Z", "cwd": "/w"}


@pytest.mark.parametrize(("first", "claimant"), [
    (json.dumps(_HEADER), "pi_agent"),
    (json.dumps({"type": "session", "id": "by-hand"}), "pi_agent"),
    (json.dumps(_HEADER | {"cwd": "/w" * 40_000}), "claude_code"),
    (json.dumps(_HEADER | {"type": "user"}), "claude_code"),
    (json.dumps(_HEADER | {"id": 7}), "claude_code"),
    (json.dumps([_HEADER]), "claude_code"),
    (json.dumps(_HEADER)[:-1], "claude_code"),
    ("[" * 60_000, "claude_code"),
    ("\n" + json.dumps(_HEADER), "claude_code"),
    ("\udcff", "claude_code"),
    ("", "claude_code"),
])
def test_a_file_named_as_pi_names_them_is_pis_by_its_header(first, claimant, tmp_path):
    """The first line alone says so, and no more of it than a header takes. Whatever else is there, nothing raises."""
    path = tmp_path / LAYOUTS["pi_agent"][0]
    assert _claimants(path) == ["claude_code"], "not there yet"
    path.parent.mkdir()
    path.write_bytes(first.encode("utf-8", "surrogateescape") + b"\n{}\n")
    assert _claimants(path) == [claimant]


def test_codex_claims_its_rollout_files_not_every_sessions_folder():
    """Codex CLI names each session ``rollout-<time>-<uuid>.jsonl``, under ``sessions`` or, once it is put away,
    ``archived_sessions``. Another format's ``.jsonl`` in a folder named ``sessions`` (Pi's, in a root without
    ``.pi``) is not Codex's."""
    codex = BY_NAME["codex_cli"]
    assert codex.claims(Path("/srv/codex/sessions/2026/12/07/rollout-2026-12-07T10-00-00-x.jsonl"))
    assert codex.claims(Path(f"/srv/codex/archived_sessions/rollout-2026-12-07T10-00-00-{_UUID}.jsonl"))
    assert not codex.claims(Path("/data/sessions/notes.jsonl"))
    assert not codex.claims(Path("/data/exports/rollout-plan.jsonl"))
    assert not codex.claims(Path("/data/pi/sessions/--work-proj--/2026-12-07T10-00-00_x.jsonl"))


def test_copilot_claims_its_session_state_layout_wherever_the_root_is():
    """``session-state/<id>/events.jsonl`` is Copilot CLI's in any root, so a ``$COPILOT_HOME`` without
    ``.copilot`` needs no environment to be claimed."""
    copilot = BY_NAME["copilot_cli"]
    assert copilot.claims(Path("/srv/copilot-home/session-state/abc/events.jsonl"))
    assert not copilot.claims(Path("/srv/copilot-home/session-state/abc/nested/events.jsonl"))
    assert not copilot.claims(Path("/srv/copilot-home/abc/events.jsonl"))
