"""siftd's adapter-facing test vocabulary, over the library.

siftd's decoder tests call ``adapt(module).parse(Source(...))``,
``module.can_handle(source)`` and ``module.SomeDecoder(source)``. This module
gives those names the library's meaning, so the ported tests keep their bodies:
a ``Source`` becomes a :class:`~harnesslog.harness.Bundle` read by the edge.
The session builders and ``write_jsonl`` are copied from siftd
``tests/conftest.py`` (siftd commit 692be278).
"""

from __future__ import annotations

import inspect
import json
import os
import random
import string
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path, PurePath
from types import ModuleType
from zoneinfo import ZoneInfo

from harnesslog import Bundle, assemble, open_file

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "fixtures"


@dataclass(frozen=True)
class Source:
    """siftd's ``Source``: where a source is, and what kind of thing it is."""

    kind: str
    location: Path | str
    metadata: dict = field(default_factory=dict)

    @property
    def as_path(self) -> Path:
        return Path(self.location)


def _tz() -> ZoneInfo:
    """The zone a test pinned with ``pinned_tz`` (siftd's aider read the host zone); UTC otherwise."""
    return ZoneInfo(os.environ.get("TZ") or "UTC")


def bundle(module: ModuleType, source: Source | Path | str | None) -> Bundle:
    """The bundle the edge reads for ``source``.

    siftd's tests make a decoder from a ``Source`` whose file need not exist (the
    decoder reads only its name); such a source is a bundle of the path alone.
    """
    h = module.HARNESS
    if source is None:
        return Bundle(h, PurePath("session.jsonl"), tz=_tz())
    if not isinstance(source, Source):
        source = Source("file", source)
    if not h.lines or not source.as_path.is_file():
        return Bundle(h, source.as_path, tz=_tz() if h.local_time else None)
    return open_file(h, source.as_path, tz=_tz(), identity_path=source.metadata.get("identity_path"))


class _Adapted:
    def __init__(self, module: ModuleType) -> None:
        self._module = module

    def assemble(self, source: Source):
        return assemble(bundle(self._module, source))

    def parse(self, source: Source):
        return self.assemble(source).conversations

    @property
    def HARNESS(self):
        return self._module.HARNESS.info


def adapt(module) -> _Adapted:
    return _Adapted(getattr(module, "_module", module))


class SiftdModule:
    """A decoder module as siftd's tests see it: functions of a ``Source``."""

    def __init__(self, module: ModuleType) -> None:
        object.__setattr__(self, "_module", module)

    def __setattr__(self, name, value) -> None:  # monkeypatch.setattr reaches the module
        setattr(self._module, name, value)

    def __delattr__(self, name) -> None:
        delattr(self._module, name)

    def __getattr__(self, name):
        value = getattr(self._module, name)
        if isinstance(value, type) and name.endswith("Decoder"):
            params = list(inspect.signature(value).parameters)
            if params and params[0] == "bundle":

                def make(source=None):
                    return value(bundle(self._module, source))

                make.__doc__ = value.__doc__
                return make
        return value

    @property
    def _kind(self) -> str:
        return "sqlite" if self._module.HARNESS.name == "opencode" else "file"

    def can_handle(self, source: Source) -> bool:
        return source.kind == self._kind and self._module.can_handle(source.as_path)

    def discover(self, locations=None):
        for path in self._module.discover(locations):
            yield Source(self._kind, path)

    def read(self, source: Source):
        return [unit for _line, unit in self._module.read(bundle(self._module, source))]

    def change_paths(self, source: Source):
        return list(self._module.change_paths(source.as_path))

    def _resolve_workspace(self, path):
        from harnesslog import SideCache

        return self._module._resolve_workspace(path, SideCache())

    def read_strict(self, source: Source):
        return self._module.read_strict(bundle(self._module, source))

    def read_lenient(self, source: Source):
        return [unit for _line, unit in self._module.read_lenient(bundle(self._module, source))]


def default_location_source(adapter_module, filename="test.jsonl"):
    """Create a Source with a path under the adapter's DEFAULT_LOCATIONS."""
    loc = str(Path(adapter_module.DEFAULT_LOCATIONS[0]).expanduser())
    return Source(kind="file", location=Path(f"{loc}/{filename}"))


def fixture_source(tmp_path, fixture, subdir, dest_name=None):
    """Copy a fixture into a subdirectory and return a Source."""
    d = tmp_path / subdir
    d.mkdir(parents=True, exist_ok=True)
    dest = d / (dest_name or Path(fixture).name)
    dest.write_text((FIXTURES_DIR / fixture).read_text())
    return Source(kind="file", location=dest)


def write_jsonl(tmp_path, records, name="session.jsonl"):
    """Low-level: write raw dicts as JSONL file, return path."""
    f = tmp_path / name
    f.write_text("\n".join(json.dumps(r) for r in records) + "\n")
    return f


def _rand_word(n=8):
    return "".join(random.choices(string.ascii_lowercase, k=n))


def _rand_sentence():
    return " ".join(_rand_word(random.randint(3, 10)) for _ in range(random.randint(4, 12)))


def _rand_ts(i):
    return f"2024-01-{1 + i // 24:02d}T{i % 24:02d}:{random.randint(0, 59):02d}:00Z"


class _BaseJSONLSession:
    """Base for JSONL session builders."""

    def __init__(self, tmp_path, *, exchanges=1, name="session.jsonl"):
        self._tmp = tmp_path
        self._exchanges = exchanges
        self._name = name
        self._records = []

    def _write(self):
        f = self._tmp / self._name
        f.write_text("\n".join(json.dumps(r) for r in self._records) + "\n")
        return f


class CodexSession(_BaseJSONLSession):
    """Build a Codex CLI session JSONL file.

    Usage:
        f = CodexSession(tmp_path).build()
        f = CodexSession(tmp_path, exchanges=2).with_tools(["shell"]).with_usage().build()
    """

    def __init__(self, tmp_path, *, exchanges=1, name="session.jsonl",
                 session_id=None, cwd=None, model=None):
        super().__init__(tmp_path, exchanges=exchanges, name=name)
        self._sid = session_id or f"sess-{_rand_word(6)}"
        self._cwd = cwd or f"/project/{_rand_word(6)}"
        self._model = model or "codex-1"
        self._tools = []
        self._custom_tools = []
        self._usage = False

    def with_tools(self, tool_names):
        self._tools = tool_names
        return self

    def with_custom_tools(self, tool_names):
        """Add custom_tool_call / custom_tool_call_output records."""
        self._custom_tools = tool_names
        return self

    def with_usage(self):
        self._usage = True
        return self

    def build(self):
        seq = 0
        self._records.append({"type": "session_meta", "timestamp": _rand_ts(seq),
                               "payload": {"id": self._sid, "cwd": self._cwd}})
        self._records.append({"type": "turn_context", "timestamp": _rand_ts(seq + 1),
                               "payload": {"model": self._model}})
        seq += 2
        for i in range(self._exchanges):
            self._records.append({"type": "response_item", "timestamp": _rand_ts(seq),
                "payload": {"type": "message", "role": "user",
                             "content": [{"type": "input_text", "text": _rand_sentence()}]}})
            self._records.append({"type": "response_item", "timestamp": _rand_ts(seq + 1),
                "payload": {"type": "message", "role": "assistant",
                             "content": [{"type": "output_text", "text": _rand_sentence()}]}})
            if self._usage:
                self._records.append({"type": "event_msg", "timestamp": _rand_ts(seq + 2),
                    "payload": {"type": "token_count", "info": {"last_token_usage": {
                        "input_tokens": random.randint(50, 500),
                        "output_tokens": random.randint(10, 200)}}}})
            for tn in self._tools:
                cid = f"call-{i}-{tn}"
                self._records.append({"type": "response_item", "timestamp": _rand_ts(seq + 3),
                    "payload": {"type": "function_call", "name": tn, "call_id": cid, "arguments": "{}"}})
                self._records.append({"type": "response_item", "timestamp": _rand_ts(seq + 4),
                    "payload": {"type": "function_call_output", "call_id": cid, "output": _rand_sentence()}})
            for tn in self._custom_tools:
                cid = f"custom-{i}-{tn}"
                self._records.append({"type": "response_item", "timestamp": _rand_ts(seq + 5),
                    "payload": {"type": "custom_tool_call", "name": tn, "call_id": cid,
                                 "input": {"arg": _rand_word()}}})
                self._records.append({"type": "response_item", "timestamp": _rand_ts(seq + 6),
                    "payload": {"type": "custom_tool_call_output", "call_id": cid,
                                 "output": _rand_sentence()}})
            seq += 7
        return self._write()


@contextmanager
def pinned_tz(zone: str):
    """Name the zone the bundle is read in (siftd pinned the host zone; the library never reads it)."""
    previous = os.environ.get("TZ")
    os.environ["TZ"] = zone
    try:
        yield
    finally:
        if previous is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = previous


GOLDEN_DIR = FIXTURES_DIR / "adapters"


def load_golden_input(adapter: str, case: str, tmp_path=None) -> Source:
    """siftd's ``load_golden_input``: a temporary SQLite database for a setup.sql case, else the input file."""
    import sqlite3

    case_dir = GOLDEN_DIR / adapter / case
    setup_sql = case_dir / "setup.sql"
    if setup_sql.exists():
        if tmp_path is None:
            raise ValueError(f"tmp_path is required to materialize SQL fixture for {adapter}/{case}")
        tmp_db = tmp_path / f"{adapter}_{case}.db"
        conn = sqlite3.connect(str(tmp_db))
        conn.executescript(setup_sql.read_text())
        conn.close()
        return Source(kind="sqlite", location=tmp_db)
    candidates = [f for f in case_dir.iterdir() if f.is_file() and f.name != "expected.json"]
    return Source(kind="file", location=candidates[0], metadata={"identity_path": str(candidates[0])})
