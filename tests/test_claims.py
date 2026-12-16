"""Each harness's own layout is claimed by that harness alone (NOW-4).

A consumer that routes a bare path to the first claimant in ``HARNESSES``
decodes it with whichever harness comes first, so two claimants of one
harness's layout is a misroute. The population is enumerable: every default
root of every decoder module, times the layouts its ``discover`` globs. An
overlap kept on purpose goes in ``OVERLAPS`` with its reason; the list only
shrinks.
"""

from __future__ import annotations

import importlib
import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path, PurePosixPath

import pytest
from conftest import BY_NAME
from hypothesis import given
from hypothesis import strategies as st

from harnesslog.decoders import HARNESSES, copilot_cli

#: Per harness: paths relative to each of its default roots, one per layout its ``discover`` finds.
LAYOUTS: dict[str, tuple[str, ...]] = {
    "aider": ("proj/.aider.chat.history.md",),
    "antigravity_cli": (
        "brain/c1/.system_generated/logs/transcript_full.jsonl",
        "brain/c1/.system_generated/logs/transcript.jsonl",
    ),
    "claude_code": ("-work-proj/s1.jsonl", "-work-proj/s1/subagents/agent-a1.jsonl"),
    "codex_cli": ("2026/12/07/rollout-2026-12-07T10-00-00-x.jsonl",),
    "copilot_cli": ("abc/events.jsonl",),
    "opencode": ("opencode.db",),
    "pi_agent": ("--work-proj--/2026-12-07T10-00-00_x.jsonl",),
    "vscode": (
        "abc/chatSessions/s.json",
        "abc/chatSessions/s.jsonl",
        "emptyWindowChatSessions/s.json",
        "emptyWindowChatSessions/s.jsonl",
    ),
}

#: (owner, other claimant) -> why both claim the owner's layout. Shrink-only; none is kept today.
OVERLAPS: dict[tuple[str, str], str] = {}


#: Copilot CLI's roots move to ``$COPILOT_HOME/session-state`` when it is set; each state is checked.
COPILOT_HOMES = (None, "/srv/copilot-home")


@contextmanager
def _copilot_home(value: str | None) -> Iterator[None]:
    """Reload Copilot CLI with ``$COPILOT_HOME`` set to ``value``, whatever the host has; restore it after."""
    saved = os.environ.get("COPILOT_HOME")

    def put(home: str | None) -> None:
        if home is None:
            os.environ.pop("COPILOT_HOME", None)
        else:
            os.environ["COPILOT_HOME"] = home
        importlib.reload(copilot_cli)  # its can_handle reads the reloaded DEFAULT_LOCATIONS

    put(value)
    try:
        yield
    finally:
        put(saved)


def _roots(name: str) -> list[str]:
    return list(importlib.import_module(f"harnesslog.decoders.{name}").DEFAULT_LOCATIONS)


def _misclaimed(name: str, root: Path) -> dict[str, list[str]]:
    found = {}
    for layout in LAYOUTS[name]:
        path = root / layout
        others = [h.name for h in HARNESSES if h.claims(path) and h.name != name]
        unexplained = [other for other in others if (name, other) not in OVERLAPS]
        if unexplained or not BY_NAME[name].claims(path):
            found[str(path)] = [h.name for h in HARNESSES if h.claims(path)]
    return found


def test_every_harness_has_layouts():
    assert set(LAYOUTS) == set(BY_NAME)


_CLAUDE_CLAIMS_COPILOT_HOME = pytest.mark.xfail(strict=True, reason="Claude Code claims $COPILOT_HOME/session-state")


@pytest.mark.parametrize("copilot_home", [None, pytest.param(COPILOT_HOMES[1], marks=_CLAUDE_CLAIMS_COPILOT_HOME)])
def test_each_default_layout_is_claimed_by_its_harness_alone(copilot_home):
    misclaimed = {}
    with _copilot_home(copilot_home):
        for name in sorted(LAYOUTS):
            for root in _roots(name):
                misclaimed |= _misclaimed(name, Path(root).expanduser())
    assert misclaimed == {}


_segment = st.sampled_from(["data", "mnt", "backup", "u", "Kyle Home", "x#y", "-proj"])


@_CLAUDE_CLAIMS_COPILOT_HOME
@given(st.lists(_segment, min_size=1, max_size=3), st.sampled_from(sorted(LAYOUTS)), st.sampled_from(COPILOT_HOMES), st.data())
def test_a_layout_under_a_relocated_root_is_claimed_by_its_harness_alone(prefix, name, copilot_home, data):
    """A copy of a default root elsewhere (a backup, another mount) keeps its one claimant."""
    with _copilot_home(copilot_home):
        root = data.draw(st.sampled_from(_roots(name)))
        relocated = Path("/", *prefix, PurePosixPath(root.removeprefix("~/").lstrip("/")))
        assert _misclaimed(name, relocated) == {}


def test_the_host_copilot_home_is_restored():
    before = (os.environ.get("COPILOT_HOME"), list(copilot_cli.DEFAULT_LOCATIONS))
    with _copilot_home(COPILOT_HOMES[-1]):
        pass
    assert (os.environ.get("COPILOT_HOME"), copilot_cli.DEFAULT_LOCATIONS) == before


def test_every_kept_overlap_still_occurs():
    for owner, other in OVERLAPS:
        claimed = {
            other in [h.name for h in HARNESSES if h.claims(Path(root).expanduser() / layout)]
            for root in _roots(owner)
            for layout in LAYOUTS[owner]
        }
        assert True in claimed, f"{other} no longer claims {owner}'s layout; remove it from OVERLAPS"
