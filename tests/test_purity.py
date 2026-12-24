"""Purity: decoding reads only its bundle.

An AST walk over every module of the library finds each function that makes
a call which reads the filesystem, the environment, the clock or the host's
timezone, or runs a process. Those functions are the edge, and they are listed
here by name. A new function that does I/O fails, and a listed function that
no longer does I/O fails until it is removed from the list.

The banned calls extend the design's list with what the review found it missed:
``Path.resolve``, ``exists``, ``stat`` and friends, ``date.today``, and
``astimezone()`` with no zone (which reads the host's zone). And with what the
verifiers found this detector missed: ``astimezone(None)``, ``fromtimestamp``
without a zone, names imported from an I/O module (``from os import environ``),
and the ``Path`` methods that change the filesystem.

Matching is by name, without types, so two ``Path`` methods are not banned:
``replace`` and ``group`` are also ``str.replace`` and ``re.Match.group``, which
decoders call everywhere. Nor is ``datetime.timestamp()``, which reads the
host's zone only for a naive datetime.
"""

from __future__ import annotations

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src" / "harnesslog"

_IO_METHODS = frozenset({
    "read_text", "read_bytes", "write_text", "write_bytes", "open", "exists", "is_file", "is_dir",
    "stat", "lstat", "resolve", "glob", "rglob", "iterdir", "expanduser", "samefile", "absolute", "cwd", "home",
    "connect", "now", "utcnow", "today", "tzset",
    "unlink", "mkdir", "rmdir", "rename", "touch", "chmod", "lchmod", "symlink_to", "hardlink_to", "readlink",
    "is_symlink", "is_mount", "is_socket", "is_fifo", "is_block_device", "is_char_device", "owner", "walk",
})
_ZONE_ARGUMENT_INDEX = {"astimezone": 0, "fromtimestamp": 1}
_IO_MODULES = frozenset({"os", "subprocess", "time", "socket", "shutil", "tempfile"})
_PROCESS_CACHES = frozenset({"cache", "lru_cache"})
_IO_FUNCTIONS = frozenset({"open"})

#: The edge: every function allowed to read outside its arguments, directly or
#: through another library function, with the reason.
EDGE: dict[str, str] = {
    **dict.fromkeys([
        "edge._signature",
        "edge.SideCache.get",
        "edge._read_role",
        "edge.read_side",
        "edge.open_file",
        "edge.Follower.__init__",
        "edge.Follower._start",
        "edge.Follower._side_signatures",
        "edge.Follower._fact_signatures",
        "edge.Follower._changed_beside",
        "edge.Follower.poll",
    ], "the edge module: files in, bundles out, and the live tail"),
    **dict.fromkeys([
        "_lift.discover_files",
        "decoders.aider.discover",
        "decoders.antigravity_cli.discover",
        "decoders.claude_code.discover",
        "decoders.codex_cli.discover",
        "decoders.copilot_cli.discover",
        "decoders.opencode.discover",
        "decoders.pi_agent.discover",
        "decoders.pi_roam.discover",
        "decoders.vscode.discover",
    ], "discovery walks the roots"),
    "decoders.opencode.can_handle": "reads the schema of a database not named opencode.db",
    **dict.fromkeys([
        "decoders.pi_agent._begins_with_header",
        "decoders.pi_agent.can_handle",
        "decoders.claude_code.can_handle",
    ], "reads the first line of a file named as pi names its logs, outside pi's own folder"),
    **dict.fromkeys([
        "_lift.open_external_db",
        "decoders.antigravity_cli.facts",
        "decoders.antigravity_cli._resolve_model",
        "decoders.antigravity_cli._load_summary_workspaces",
        "decoders.antigravity_cli._history_workspaces",
    ], "Antigravity's facts extractor reads the root's stores, with the caller's SideCache"),
    **dict.fromkeys([
        "_wal.committed_image",
        "_wal._read",
        "_wal.open_image",
        "decoders.pi_roam.journal",
        "decoders.opencode.read",
        "decoders.opencode.read_rows",
        "decoders.vscode.read",
        "decoders.vscode.read_strict",
        "decoders.vscode.read_lenient",
        "decoders.vscode._read",
        "decoders.vscode._load_whole",
        "decoders.vscode._replay",
    ], "the reader opens its own source"),
    **dict.fromkeys([
        "decoders.vscode._resolve_workspace",
        "decoders.vscode.VSCodeDecoder.decode",
        "decoders.vscode.VSCodeDecoder._session",
    ], "VS Code's decoder reads the workspace's workspace.json"),
}


def _dotted(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return f"{_dotted(node.value)}.{node.attr}"
    return "?"


def impure_calls(tree: ast.AST) -> dict[str, list[str]]:
    """Map each function's qualified name (``<module>`` for top-level code) to the I/O calls it makes directly."""
    return _walk(tree)[0]


def _walk(tree: ast.AST) -> tuple[dict[str, list[str]], dict[str, set[tuple[str, str]]], set[str]]:
    """Direct I/O calls per scope, the library calls each scope makes, and the scopes defined.

    A library call is a bare name (``discover_files(...)``), a method of the
    same class (``self._start()``) or a function of a module that is named
    (``pi_agent.can_handle(...)``); calls on other objects (``d.get``) are not
    followed, so a common method name never spreads impurity it does not carry.
    """
    io_modules = {
        alias.asname or alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
        if alias.name.split(".")[0] in _IO_MODULES
    } | {
        alias.asname or alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module
        and node.module.split(".")[0] in _IO_MODULES
        for alias in node.names
    }
    found: dict[str, list[str]] = {}
    calls: dict[str, set[tuple[str, str]]] = {}
    defined: set[str] = set()

    def visit(node: ast.AST, scope: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                name = child.name if scope == "<module>" else f"{scope}.{child.name}"
                defined.add(name)
                for deco in getattr(child, "decorator_list", []):
                    target = deco.func if isinstance(deco, ast.Call) else deco
                    if _dotted(target).split(".")[-1] in _PROCESS_CACHES:
                        found.setdefault(name, []).append(f"@{_dotted(target)}")
                visit(child, name)
                continue
            if isinstance(child, ast.Call):
                why = _why(child, io_modules)
                if why:
                    found.setdefault(scope, []).append(why)
                func = child.func
                if isinstance(func, ast.Name):
                    calls.setdefault(scope, set()).add(("name", func.id))
                elif isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
                    kind = "self" if func.value.id == "self" else f"{func.value.id}."
                    calls.setdefault(scope, set()).add((kind, func.attr))
            visit(child, scope)

    visit(tree, "<module>")
    return found, calls, defined


def _why(call: ast.Call, io_modules: set[str] = frozenset(_IO_MODULES)) -> str | None:
    func = call.func
    name = _dotted(func)
    if isinstance(func, ast.Name) and func.id in _IO_FUNCTIONS:
        return name
    if name.split(".")[0] in io_modules:
        return name
    if isinstance(func, ast.Attribute):
        if func.attr in _IO_METHODS:
            return name
        if func.attr in _ZONE_ARGUMENT_INDEX and _no_zone(call, _ZONE_ARGUMENT_INDEX[func.attr]):
            return f"{name}() with no zone (the host's)"
    return None


def _no_zone(call: ast.Call, index: int) -> bool:
    """Whether ``call`` passes no zone, or None, at position ``index`` or as ``tz=``."""
    given = [kw.value for kw in call.keywords if kw.arg == "tz"]
    if not given and len(call.args) > index:
        given = [call.args[index]]
    return not given or (isinstance(given[0], ast.Constant) and given[0].value is None)


def _module_name(path: Path) -> str:
    return ".".join(path.relative_to(SRC).with_suffix("").parts)


def _scan() -> dict[str, list[str]]:
    """Every scope that reads outside its arguments, directly or through a library function that does."""
    direct: dict[str, list[str]] = {}
    calls: dict[str, set[str]] = {}
    top_level: dict[str, list[str]] = {}
    parsed = []
    for path in sorted(SRC.rglob("*.py")):
        module = _module_name(path)
        found, called, defined = _walk(ast.parse(path.read_text()))
        parsed.append((module, called, defined))
        direct.update({f"{module}.{scope}": why for scope, why in found.items()})
        for name in defined:
            if "." not in name:
                top_level.setdefault(name, []).append(f"{module}.{name}")
    for module, called, defined in parsed:
        for scope, names in called.items():
            targets = set()
            for kind, name in names:
                if kind == "self":
                    target = f"{scope.split('.')[0]}.{name}"
                    if target in defined:
                        targets.add(f"{module}.{target}")
                elif kind != "name":
                    targets.update(full for full in top_level.get(name, ()) if full.endswith(f".{kind}{name}"))
                elif name in defined:
                    targets.add(f"{module}.{name}")
                elif len(top_level.get(name, ())) == 1:
                    targets.add(top_level[name][0])
            calls[f"{module}.{scope}"] = targets
    impure = dict(direct)
    changed = True
    while changed:
        changed = False
        for scope, targets in calls.items():
            via = sorted(t for t in targets if t in impure)
            if via and scope not in impure:
                impure[scope] = [f"via {t}" for t in via]
                changed = True
    return impure


def _imports() -> set[str]:
    roots: set[str] = set()
    for path in SRC.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Import):
                roots.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                roots.add(node.module.split(".")[0])
    return roots


def test_only_the_edge_reads_outside_its_arguments():
    impure = _scan()
    new = {name: calls for name, calls in impure.items() if name not in EDGE}
    assert not new, f"I/O outside the edge (move it to the edge, or list it in EDGE with a reason): {new}"


def test_the_edge_list_only_shrinks():
    impure = _scan()
    stale = sorted(name for name in EDGE if name not in impure)
    assert not stale, f"listed in EDGE but no longer does I/O; remove: {stale}"
    assert len(EDGE) <= 45


def test_imports_are_stdlib_and_the_library_itself():
    """No dependency: not siftd, painted, loops or any other library. The set is exact, so it only grows on purpose."""
    assert _imports() == {
        "__future__", "collections", "contextlib", "dataclasses", "datetime", "enum", "harnesslog", "hashlib",
        "io", "json", "logging", "os", "pathlib", "re", "sqlite3", "struct", "sys", "typing", "urllib", "zoneinfo",
    }


def test_the_detector_sees_what_the_verifiers_said_it_missed():
    snippet = '''
from os import environ
from subprocess import run as sh
from os.path import exists as there
def a(dt): return dt.astimezone(None)
def b(dt): return dt.astimezone(tz=None)
def c(ts): return datetime.fromtimestamp(ts)
def d(ts): return date.fromtimestamp(ts)
def e(ts): return datetime.fromtimestamp(ts, None)
def f(): return environ.get("HOME")
def g(): return sh(["git", "status"])
def h(p): return there(p)
def i(p): return p.unlink()
def j(p): return p.mkdir(parents=True)
def k(p, q): return p.rename(q)
def l(p): return p.readlink()
def m(p): return p.is_symlink()
def ok1(ts): return datetime.fromtimestamp(ts, tz=UTC)
def ok2(ts): return datetime.fromtimestamp(ts, UTC)
def ok3(dt): return dt.astimezone(UTC)
def ok4(s): return s.replace("a", "b")
'''
    found = impure_calls(ast.parse(snippet))
    assert sorted(found) == list("abcdefghijklm")


def test_the_detector_sees_what_the_review_said_the_design_missed():
    """The banned list includes Path.resolve/exists/stat, date.today and a bare astimezone()."""
    snippet = '''
def a(p): return p.resolve()
def b(p): return p.exists()
def c(p): return p.stat().st_size
def d(): return date.today()
def e(dt): return dt.astimezone()
def f(dt, tz): return dt.astimezone(tz)
@functools.cache
def g(): return 1
'''
    found = impure_calls(ast.parse(snippet))
    assert sorted(found) == ["a", "b", "c", "d", "e", "g"]
