"""siftd's 48 non-web adapter goldens, decoded by the library.

The fixtures and expected.json files are copied unchanged from siftd
``tests/fixtures/adapters`` (siftd commit 692be278). Each must decode to
exactly its expected conversations, compared as siftd compares them.
"""

import pytest
from conftest import assemble_golden, canonical, golden_cases, golden_expected


def test_all_48_cases_are_present():
    assert len(golden_cases()) == 48


@pytest.mark.parametrize("name,case", golden_cases())
def test_golden(name, case, tmp_path, at_root):
    assembly = assemble_golden(name, case, tmp_path)
    assert canonical(assembly.conversations) == golden_expected(name, case)
