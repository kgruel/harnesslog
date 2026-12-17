"""The consumer docs cannot drift from the code.

Every ```python fence in docs/guide.md is runnable: the samples run in order, in
one namespace, in an empty directory, so a sample that pins a defect fails once
the defect is fixed. A fence that cannot run is listed in NOT_RUNNABLE with a
reason, and the list only shrinks. docs/api.md has one heading per name in
``harnesslog.__all__``, and every module entry it lists resolves. Every ROADMAP
id the docs and the unreleased CHANGELOG cite (``NOW-3``) is a heading or table
row of ROADMAP.md. No tracked or new Markdown file names an absolute
home-directory or scratchpad path. No file name, Markdown file, ``src/`` or ``examples/`` docstring or ``#`` comment names
another project or a sibling library.
"""

import ast
import importlib
import io
import re
import subprocess
import sys
import tokenize

import pytest
from conftest import ROOT

import harnesslog

GUIDE = ROOT / "docs" / "guide.md"
API = ROOT / "docs" / "api.md"
FENCE = re.compile(r"^```python( runnable)?\n(.*?)^```$", re.S | re.M)
ROADMAP_ID = r"\b(?:NOW|NEXT|LATER|NON)-\d+\b"

#: Index of a guide fence that is not run, with the reason. Shrink-only.
NOT_RUNNABLE: dict[int, str] = {}


def _fences() -> list[tuple[int, bool, str]]:
    """(line the code starts on, marked runnable, code) per python fence, in order."""
    text = GUIDE.read_text(encoding="utf-8")
    return [(text.count("\n", 0, m.start(2)), bool(m.group(1)), m.group(2)) for m in FENCE.finditer(text)]


def test_every_python_fence_in_the_guide_is_runnable_or_listed():
    fences = _fences()
    openers = [line for line in GUIDE.read_text(encoding="utf-8").splitlines() if line.startswith("```py")]
    assert len(openers) == len(fences), f"a fence FENCE does not match would never run: {openers}"
    unmarked = {i for i, (_, runnable, _) in enumerate(fences) if not runnable}
    assert unmarked == set(NOT_RUNNABLE), "mark the fence `python runnable`, or list it in NOT_RUNNABLE"
    assert len(fences) >= 10


def test_the_guide_samples_run_in_order(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    namespace: dict[str, object] = {"__name__": "guide"}
    for start, runnable, code in _fences():
        if runnable:
            exec(compile("\n" * start + code, str(GUIDE), "exec"), namespace)  # noqa: S102


def _sections() -> dict[str, set[str]]:
    """Names under each ``## Package|Module `x` `` section of api.md, from its ``### `name` `` headings."""
    sections: dict[str, set[str]] = {}
    current = None
    for line in API.read_text(encoding="utf-8").splitlines():
        if m := re.fullmatch(r"## (?:Package|Module) `([\w.]+)`", line):
            current = sections.setdefault(m.group(1), set())
        elif line.startswith("## "):
            current = None
        elif current is not None and (m := re.match(r"### `([\w.]+)`", line)):
            current.add(m.group(1))
    return sections


def test_api_reference_names_exactly_the_package_exports():
    assert _sections()["harnesslog"] == set(harnesslog.__all__)


@pytest.mark.parametrize("module", sorted(set(_sections()) - {"harnesslog"}))
def test_every_module_entry_in_the_api_reference_resolves(module):
    mod = importlib.import_module(module)
    for dotted in sorted(_sections()[module]):
        obj = mod
        for part in dotted.split("."):
            obj = getattr(obj, part)


def _unreleased() -> str:
    """CHANGELOG.md's ``## [Unreleased]`` section: released entries may cite ids the ROADMAP has since dropped."""
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    section = re.search(r"^## \[Unreleased\]\n(.*?)(?=^## )", text, re.S | re.M)
    assert section, "CHANGELOG.md has no ## [Unreleased] section followed by a release"
    return section.group(1)


def test_every_roadmap_id_the_docs_cite_exists():
    defined = set(re.findall(rf"^(?:### |\| )({ROADMAP_ID})", (ROOT / "ROADMAP.md").read_text(encoding="utf-8"), re.M))
    for doc in (GUIDE, API, ROOT / "DESIGN.md", ROOT / "ROADMAP.md"):
        assert set(re.findall(ROADMAP_ID, doc.read_text(encoding="utf-8"))) <= defined, doc.name
    assert set(re.findall(ROADMAP_ID, _unreleased())) <= defined, "CHANGELOG.md [Unreleased]"


LOCAL_PATH = re.compile(r"/(?:home|Users)/|/scratchpad\b|\bscratchpad/")


def test_no_markdown_file_names_a_local_path():
    if subprocess.run(["git", "rev-parse", "--is-inside-work-tree"], cwd=ROOT, capture_output=True).returncode != 0:
        pytest.skip("not a git checkout (an sdist): no tracked files to enumerate")
    git = ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "*.md"]
    out = subprocess.run(git, cwd=ROOT, capture_output=True, text=True, check=True).stdout
    listed = [p for p in out.split("\0") if p]
    assert "README.md" in listed  # the enumeration found the repo's Markdown, so an empty pass means something
    texts = {p: (ROOT / p).read_text(encoding="utf-8") for p in listed if (ROOT / p).is_file()}
    found = {p: m.group() for p, text in texts.items() if (m := LOCAL_PATH.search(text))}
    assert not found, f"absolute home-directory or scratchpad path in Markdown: {found}"


def test_the_local_path_check_skips_outside_a_git_checkout(tmp_path, monkeypatch):
    """An unpacked sdist ships this file and the Markdown but no .git."""
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    monkeypatch.setattr(sys.modules[__name__], "ROOT", tmp_path)
    with pytest.raises(pytest.skip.Exception):
        test_no_markdown_file_names_a_local_path()


OTHER_PROJECT = re.compile(
    r"siftd|stream[-_ ]?archiver|strange[-_ ]?loops|\bloops\b|\bpainted\b|rex[-_ ]?desk|millwork|\batlas\b"
    r"|archpin|faceplate|ftsvec|platmap|rawcask|derived[-_ ]?cache|jarlift",
    re.I,
)
STANDALONE_EXEMPT = ("tests/", "scripts/")

#: ``path: reason`` of a file whose name or text must name another project. Shrink-only: an entry
#: that no longer names one fails the test.
NAMES_A_PROJECT: dict[str, str] = {}


def _tracked(*patterns: str) -> list[str]:
    git = ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", *patterns]
    out = subprocess.run(git, cwd=ROOT, capture_output=True, text=True, check=True).stdout
    return [p for p in out.split("\0") if p and not p.startswith(STANDALONE_EXEMPT) and (ROOT / p).is_file()]


def _python_prose(source: str) -> str:
    """Every docstring and every ``#`` comment of a Python source."""
    docs = [
        doc
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef)
        and (doc := ast.get_docstring(node, clean=False))
    ]
    tokens = tokenize.generate_tokens(io.StringIO(source).readline)
    return "\n".join(docs + [t.string for t in tokens if t.type == tokenize.COMMENT])


def _doc_texts() -> dict[str, str]:
    """Text to check, by label: each file name outside the exempt folders, each Markdown file, and the docstrings and comments of each ``src/`` and ``examples/`` module."""
    paths = _tracked()
    assert "README.md" in paths
    texts = {f"{p} (file name)": p for p in paths}
    for p in paths:
        if p.endswith(".md"):
            texts[p] = (ROOT / p).read_text(encoding="utf-8")
        elif p.endswith(".py") and p.startswith(("src/", "examples/")):
            texts[p] = _python_prose((ROOT / p).read_text(encoding="utf-8"))
    return texts


def _names(texts: dict[str, str]) -> dict[str, list[str]]:
    return {
        label: sorted({m.group().lower() for m in OTHER_PROJECT.finditer(text)})
        for label, text in texts.items()
        if OTHER_PROJECT.search(text)
    }


def test_no_doc_names_another_project():
    if subprocess.run(["git", "rev-parse", "--is-inside-work-tree"], cwd=ROOT, capture_output=True).returncode != 0:
        pytest.skip("not a git checkout (an sdist): no tracked files to enumerate")
    found = _names(_doc_texts())
    unlisted = {label: names for label, names in found.items() if label not in NAMES_A_PROJECT}
    assert not unlisted, f"a file name, doc, docstring or comment names another project; a library stands alone: {unlisted}"
    stale = [label for label in NAMES_A_PROJECT if label not in found]
    assert not stale, f"stale NAMES_A_PROJECT entries, remove them: {stale}"


def test_the_project_name_check_sees_comments_and_file_names():
    assert "siftd" in _names({"x": _python_prose("x = 1  # from siftd\n")})["x"]
    assert "stream_archiver" in _names({"examples/stream_archiver/a.py (file name)": "examples/stream_archiver/a.py"})[
        "examples/stream_archiver/a.py (file name)"
    ]
