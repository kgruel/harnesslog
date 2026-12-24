"""siftd's 48 non-web adapter goldens and Pi Roam's own four, decoded by the library.

siftd's fixtures and expected.json files are copied from siftd
``tests/fixtures/adapters`` (siftd commit 692be278), unchanged but for the
branch and the git remote in Codex CLI's expected.json files, which siftd's
adapter does not read. Each must decode to exactly its expected conversations,
compared as siftd compares them. siftd has
no adapter for Pi Roam: ``tests/fixtures/pi_roam/make.sh`` records its inputs.
"""

import pytest
from conftest import canonical, golden_cases, golden_expected

from harnesslog import assemble


def test_every_case_is_present():
    ours = [case for name, case in golden_cases() if name == "pi_roam"]
    assert ours == ["contexts", "cut_off", "subagents", "turns"]
    assert len(golden_cases()) == 48 + len(ours)


@pytest.mark.parametrize("name,case", golden_cases())
def test_golden(name, case, golden_bundle):
    assembly = assemble(golden_bundle(name, case))
    assert canonical(assembly.conversations) == golden_expected(name, case)
