"""Shared test helpers: the golden cases, and bundles over them."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from _golden import GOLDEN_TZ, collapse

from harnesslog import Bundle, Harness, open_file
from harnesslog.decoders import HARNESSES

ROOT = Path(__file__).resolve().parent.parent
GOLDEN_DIR_FROM_ROOT = Path("tests/fixtures/adapters")
GOLDEN_ROOT = ROOT / GOLDEN_DIR_FROM_ROOT
BY_NAME: dict[str, Harness] = {h.name: h for h in HARNESSES}


def golden_cases() -> list[tuple[str, str]]:
    """Every (harness, case) pair with an expected.json."""
    return sorted(
        (case_dir.parent.name, case_dir.name)
        for case_dir in GOLDEN_ROOT.glob("*/*")
        if case_dir.is_dir() and (case_dir / "expected.json").exists()
    )


def golden_input(name: str, case: str) -> Path:
    """The case's input file, as a path relative to ROOT: the spelling the goldens embed."""
    case_dir = GOLDEN_DIR_FROM_ROOT / name / case
    candidates = [f for f in (ROOT / case_dir).iterdir() if f.is_file() and f.name != "expected.json"]
    assert candidates, f"no input fixture for {name}/{case}"
    return case_dir / candidates[0].name


@pytest.fixture
def at_root(monkeypatch):
    """Run with the working directory at the repository root (golden paths are relative to it)."""
    monkeypatch.chdir(ROOT)
    return ROOT


@pytest.fixture
def golden_bundle(at_root, tmp_path) -> Callable[[str, str], Bundle]:
    """Build the bundle a golden case was recorded from, with the working directory at ROOT."""

    def build(name: str, case: str) -> Bundle:
        h = BY_NAME[name]
        setup_sql = GOLDEN_ROOT / name / case / "setup.sql"
        if setup_sql.exists():
            # Pi Roam's session is the folder its database is in; OpenCode's sessions are named in the database.
            db = tmp_path / ("workers" if name == "pi_roam" else name) / case / "store.sqlite"
            db.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(str(db))
            conn.executescript(setup_sql.read_text())
            conn.close()
            return open_file(h, db)
        path = golden_input(name, case)
        return open_file(h, path, tz=ZoneInfo(GOLDEN_TZ), identity_path=str(path))

    return build


def golden_expected(name: str, case: str) -> list[dict]:
    return json.loads((GOLDEN_ROOT / name / case / "expected.json").read_text())


def canonical(conversations) -> object:
    return json.loads(json.dumps([collapse(c) for c in conversations], sort_keys=True))
