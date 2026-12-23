"""Each harness's own layout is claimed by that harness alone (NOW-4).

A consumer that routes a bare path to the first claimant in ``HARNESSES``
decodes it with whichever harness comes first, so two claimants of one
harness's layout is a misroute. The population is enumerable: every default
root of every decoder module, times the layouts its ``discover`` globs. No
overlap is kept: a second claimant of any layout fails.
"""

from __future__ import annotations

import importlib
from pathlib import Path, PurePosixPath

from conftest import BY_NAME
from hypothesis import given
from hypothesis import strategies as st

from harnesslog.decoders import HARNESSES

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


def _misclaimed(name: str, root: Path) -> dict[str, list[str]]:
    found = {}
    for layout in LAYOUTS[name]:
        path = root / layout
        others = [h.name for h in HARNESSES if h.claims(path) and h.name != name]
        if others or not BY_NAME[name].claims(path):
            found[str(path)] = [h.name for h in HARNESSES if h.claims(path)]
    return found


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



def test_codex_claims_its_rollout_files_not_every_sessions_folder():
    """Codex CLI names each session ``rollout-<time>-<uuid>.jsonl`` under ``sessions``. Another format's
    ``.jsonl`` in a folder named ``sessions`` (Pi's, in a root without ``.pi``) is not Codex's."""
    codex = BY_NAME["codex_cli"]
    assert codex.claims(Path("/srv/codex/sessions/2026/12/07/rollout-2026-12-07T10-00-00-x.jsonl"))
    assert not codex.claims(Path("/data/sessions/notes.jsonl"))
    assert not codex.claims(Path("/data/pi/sessions/--work-proj--/2026-12-07T10-00-00_x.jsonl"))


def test_copilot_claims_its_session_state_layout_wherever_the_root_is():
    """``session-state/<id>/events.jsonl`` is Copilot CLI's in any root, so a ``$COPILOT_HOME`` without
    ``.copilot`` needs no environment to be claimed."""
    copilot = BY_NAME["copilot_cli"]
    assert copilot.claims(Path("/srv/copilot-home/session-state/abc/events.jsonl"))
    assert not copilot.claims(Path("/srv/copilot-home/session-state/abc/nested/events.jsonl"))
    assert not copilot.claims(Path("/srv/copilot-home/abc/events.jsonl"))
