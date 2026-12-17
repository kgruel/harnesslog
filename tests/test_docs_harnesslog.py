"""Doc checks only harnesslog needs. The family's shared checks are in tests/test_docs.py.

Every ROADMAP id the docs and the unreleased CHANGELOG cite (``NOW-3``) is a heading or table row of
ROADMAP.md, and the guide keeps its runnable samples.
"""

import re

from conftest import ROOT
from test_docs import _python_fences

ROADMAP_ID = r"\b(?:NOW|NEXT|LATER|NON)-\d+\b"


def _unreleased() -> str:
    """CHANGELOG.md's ``## [Unreleased]`` section: released entries may cite ids the ROADMAP has since dropped."""
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    section = re.search(r"^## \[Unreleased\]\n(.*?)(?=^## )", text, re.S | re.M)
    assert section, "CHANGELOG.md has no ## [Unreleased] section followed by a release"
    return section.group(1)


def test_every_roadmap_id_the_docs_cite_exists():
    defined = set(re.findall(rf"^(?:### |\| )({ROADMAP_ID})", (ROOT / "ROADMAP.md").read_text(encoding="utf-8"), re.M))
    for doc in ("docs/guide.md", "docs/api.md", "DESIGN.md", "ROADMAP.md"):
        assert set(re.findall(ROADMAP_ID, (ROOT / doc).read_text(encoding="utf-8"))) <= defined, doc
    assert set(re.findall(ROADMAP_ID, _unreleased())) <= defined, "CHANGELOG.md [Unreleased]"


def test_the_guide_keeps_its_runnable_samples():
    """The guide is the worked tour: losing most of its runnable fences loses the check that it holds."""
    fences = _python_fences((ROOT / "docs" / "guide.md").read_text(encoding="utf-8"))
    assert sum(mark == "runnable" for _, mark, _ in fences) >= 10
