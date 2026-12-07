"""Shared test helpers: the golden cases, and bundles over them."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from _golden import GOLDEN_TZ, collapse

from harnesslog import Bundle, Harness, assemble, open_file
from harnesslog.decoders import HARNESSES

ROOT = Path(__file__).resolve().parent.parent
GOLDEN_DIR = Path("tests/fixtures/adapters")  # relative to ROOT, as siftd's goldens were generated
BY_NAME: dict[str, Harness] = {h.name: h for h in HARNESSES}


def golden_cases() -> list[tuple[str, str]]:
    """Every (harness, case) pair with an expected.json."""
    return sorted(
        (case_dir.parent.name, case_dir.name)
        for case_dir in (ROOT / GOLDEN_DIR).glob("*/*")
        if case_dir.is_dir() and (case_dir / "expected.json").exists()
    )


def golden_input(name: str, case: str) -> Path:
    """The case's input file, as a path relative to ROOT (siftd's spelling)."""
    case_dir = GOLDEN_DIR / name / case
    candidates = [f for f in (ROOT / case_dir).iterdir() if f.is_file() and f.name != "expected.json"]
    assert candidates, f"no input fixture for {name}/{case}"
    return case_dir / candidates[0].name


def golden_bundle(name: str, case: str, tmp_path: Path) -> Bundle:
    """The bundle siftd's golden test would have parsed. Call with the working directory at ROOT."""
    h = BY_NAME[name]
    setup_sql = ROOT / GOLDEN_DIR / name / case / "setup.sql"
    if setup_sql.exists():
        db = tmp_path / f"{name}_{case}.db"
        conn = sqlite3.connect(str(db))
        conn.executescript(setup_sql.read_text())
        conn.close()
        return open_file(h, db)
    path = golden_input(name, case)
    return open_file(h, path, tz=ZoneInfo(GOLDEN_TZ), identity_path=str(path))


def golden_expected(name: str, case: str) -> list[dict]:
    return json.loads((ROOT / GOLDEN_DIR / name / case / "expected.json").read_text())


def canonical(conversations) -> object:
    return json.loads(json.dumps([collapse(c) for c in conversations], sort_keys=True))


@pytest.fixture
def at_root(monkeypatch):
    """Run with the working directory at the repository root (golden paths are relative to it)."""
    monkeypatch.chdir(ROOT)
    return ROOT


def assemble_golden(name: str, case: str, tmp_path: Path):
    return assemble(golden_bundle(name, case, tmp_path))
