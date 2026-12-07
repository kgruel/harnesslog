"""Canonical serialization shared by both sides of the parity lane.

Imports neither siftd nor harnesslog: the siftd side runs it in siftd's
environment, the library side in this one, and both must spell a value the
same way. A dataclass is its fields by name (a record also names its type);
an enum is its value; a mapping with non-string keys is a sorted list of
``[key, value]`` pairs; bytes are hex. The digest is sha256 of sorted-key,
compact JSON.
"""

from __future__ import annotations

import dataclasses
import enum
import hashlib
import json

#: The Ledger fields siftd has. harnesslog adds ``lines`` and ``inputs``, which siftd cannot state.
LEDGER_FIELDS = ("units", "records", "dispositions", "reasons", "synthesized", "empty_conversations")


def canon(value):
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {f.name: canon(getattr(value, f.name)) for f in dataclasses.fields(value)}
    if isinstance(value, enum.Enum):
        return value.value
    if isinstance(value, dict):
        if all(isinstance(k, str) for k in value):
            return {k: canon(v) for k, v in value.items()}
        return sorted(([canon(k), canon(v)] for k, v in value.items()), key=_dump)
    if isinstance(value, (list, tuple)):
        return [canon(v) for v in value]
    if isinstance(value, bytes):
        return {"hex": value.hex()}
    return value


def record(origin: int | None, rec) -> list:
    return [origin, {"type": type(rec).__name__, **canon(rec)}]


def ledger(value) -> dict:
    return {name: canon(getattr(value, name)) for name in LEDGER_FIELDS}


def _dump(value) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def digest(value) -> str:
    return hashlib.sha256(_dump(value).encode("utf-8")).hexdigest()


def first_difference(a, b, path: str = "") -> str | None:
    """Where two canonical values first differ, as a path, with both sides abbreviated."""
    if type(a) is not type(b):
        return f"{path or '/'}: {_short(a)} != {_short(b)}"
    if isinstance(a, dict):
        for key in sorted(a.keys() | b.keys()):
            if key not in a or key not in b:
                return f"{path}/{key}: {'missing' if key not in a else _short(a[key])} != " \
                       f"{'missing' if key not in b else _short(b[key])}"
            found = first_difference(a[key], b[key], f"{path}/{key}")
            if found:
                return found
        return None
    if isinstance(a, list):
        for i, (x, y) in enumerate(zip(a, b, strict=False)):
            found = first_difference(x, y, f"{path}[{i}]")
            if found:
                return found
        if len(a) != len(b):
            return f"{path}: length {len(a)} != {len(b)}"
        return None
    return None if a == b else f"{path or '/'}: {_short(a)} != {_short(b)}"


def _short(value, width: int = 160) -> str:
    text = _dump(value)
    return text if len(text) <= width else text[: width - 3] + "..."
