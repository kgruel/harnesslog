"""Raw tool names reach canonical ``category.action`` forms, or are listed as not doing so.

Ported from siftd ``tests/architecture/test_tool_aliases.py`` (siftd commit
692be278), which the design asks for (lib-harness section 9). Two of its three
properties hold here, over the library's harnesses and the goldens it carries:

2. Every raw tool name a harness's golden fixtures produce is aliased, or listed
   in RAW_BY_DECISION with why.
3. Aliases are keyed by the raw name exactly as the decoder writes it (the
   first test below matches raw names exactly, as siftd's does).

The first (every alias targets a tool siftd's storage seeds in
``CANONICAL_TOOLS``) needs siftd's taxonomy, which stays in siftd; the parity
lane checks it against SIFTD_SRC. The web adapters' entry is gone with them.
"""

from __future__ import annotations

import importlib
import json

import pytest
from conftest import BY_NAME, GOLDEN_ROOT

# harness -> {raw tool name: why it stays raw}.
RAW_BY_DECISION: dict[str, dict[str, str]] = {
    "antigravity_cli": {
        "schedule": "no canonical scheduling tool yet",
        "send_message": "agent messaging; task.message fits Claude's SendMessage, unconfirmed here",
    },
    "codex_cli": {
        "send_message": "agent messaging; task.message fits Claude's SendMessage, unconfirmed here",
    },
    "copilot_cli": {
        "report_intent": "status narration, no canonical form",
    },
    "pi_agent": {
        "Read": "a capitalised name from a proxied Claude tool; not pi's own read",
    },
    "pi_roam": {
        "codemode": "runs a script that calls other tools; the calls it makes are calls of their own",
        "handoff": "ends the agent's context, no canonical form",
    },
    "vscode": {
        "configure_python_environment": "environment setup, no canonical form",
    },
}


def _aliases() -> dict[str, dict[str, str]]:
    return {name: dict(h.tool_aliases) for name, h in BY_NAME.items()}


def _fixture_tool_names() -> dict[str, set[str]]:
    names: dict[str, set[str]] = {}

    def walk(x, harness: str) -> None:
        if isinstance(x, dict):
            if isinstance(x.get("tool_name"), str):
                names.setdefault(harness, set()).add(x["tool_name"])
            for v in x.values():
                walk(v, harness)
        elif isinstance(x, list):
            for v in x:
                walk(v, harness)

    for path in GOLDEN_ROOT.glob("*/*/expected.json"):
        walk(json.loads(path.read_text()), path.parent.parent.name)
    return names


def test_every_fixture_tool_name_is_aliased_or_listed():
    aliases, seen = _aliases(), _fixture_tool_names()
    problems = []
    for harness, raw_names in sorted(seen.items()):
        listed = RAW_BY_DECISION.get(harness, {})
        for raw in sorted(raw_names):
            if raw not in aliases.get(harness, {}) and raw not in listed:
                problems.append(f"{harness}: {raw!r} is neither aliased nor in RAW_BY_DECISION")
    assert not problems, "\n".join(problems)


def test_raw_by_decision_is_shrink_only():
    aliases, seen = _aliases(), _fixture_tool_names()
    stale = []
    for harness, listed in sorted(RAW_BY_DECISION.items()):
        for raw in sorted(listed):
            if raw in aliases.get(harness, {}):
                stale.append(f"{harness}: {raw!r} is aliased now; remove it from RAW_BY_DECISION")
            elif raw not in seen.get(harness, set()):
                stale.append(f"{harness}: {raw!r} isn't in any fixture; remove it from RAW_BY_DECISION")
    assert not stale, "\n".join(stale)
    assert sum(map(len, RAW_BY_DECISION.values())) <= 8


@pytest.mark.parametrize("name", sorted(BY_NAME))
def test_aliases_are_the_decoder_modules_own(name):
    """The harness carries its module's ``TOOL_ALIASES`` table, keyed by raw name as written."""
    module = importlib.import_module(f"harnesslog.decoders.{name}")
    assert dict(BY_NAME[name].tool_aliases) == dict(module.TOOL_ALIASES)
    assert all(isinstance(raw, str) and raw == raw.strip() and raw for raw in module.TOOL_ALIASES)
