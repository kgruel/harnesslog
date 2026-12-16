"""The inputs a decode reads, and a cache key over them.

New in harnesslog (siftd has no cache key). A consumer that keeps decoded
output keys it on :func:`cache_key`: equal keys mean equal conversations from
:func:`harnesslog.assemble`, and an equal ledger except ``lines["held"]`` (the
held tail is not an input). The key's preimage carries :data:`IR_VERSION`, each
harness's ``version``, every input :func:`inputs` names, the path and the
session key it carries, the identity path and the zone (:func:`zone`), under its
own label and rule version.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from datetime import timedelta, timezone, tzinfo
from pathlib import PurePath
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from harnesslog._lift import DecodeError
from harnesslog.harness import Bundle

#: The version of the record and tree types. Bumped whenever their shape or meaning changes.
IR_VERSION = 1




def inputs(bundle: Bundle) -> tuple[tuple[str, str | None, int], ...]:
    """``(role, sha256, size)`` for every input a decode of ``bundle`` reads.

    ``primary`` is the source's live decoded lines (the held tail is not read;
    erased lines carry no bytes). When any line is erased (``line.data is None``),
    ``erased`` follows with the sha256 of the canonical JSON list of erased line
    numbers and the count of erased lines, so a bundle with erased lines never
    collides with a shorter file or a file with genuine blank lines. Each side
    role follows as ``side:<role>``: every role the harness declares for the
    path, and any other the bundle holds. A file's sha256 (None when absent or
    not given), or for a directory the sha256 of its sorted
    ``(name, sha256, size)`` listing. Each extracted fact is ``fact:<name>``, the
    sha256 of its canonical JSON. The prefixes keep the names apart. A harness
    whose reader opens its own source has no inputs to name.
    """
    h = bundle.harness
    if not h.lines:
        return ()
    primary = hashlib.sha256()
    size = 0
    erased: list[int] = []
    for line in bundle.lines:
        if line.data is None:
            erased.append(line.n)
        else:
            primary.update(line.data)
            size += len(line.data)
    out: list[tuple[str, str | None, int]] = [("primary", primary.hexdigest(), size)]
    if erased:
        out.append(("erased", hashlib.sha256(_canonical(erased)).hexdigest(), len(erased)))
    for role in sorted(set(h.side_inputs(PurePath(bundle.path))) | set(bundle.side)):
        out.append((f"side:{role}", *_digest_side(bundle.side.get(role))))
    for name in sorted(bundle.facts):
        data = _canonical(bundle.facts[name])
        out.append((f"fact:{name}", hashlib.sha256(data).hexdigest(), len(data)))
    return tuple(out)


def _digest_side(value: bytes | Mapping[str, bytes] | None) -> tuple[str | None, int]:
    if value is None:
        return None, 0
    if isinstance(value, bytes):
        return hashlib.sha256(value).hexdigest(), len(value)
    listing = [[name, hashlib.sha256(data).hexdigest(), len(data)] for name, data in sorted(value.items())]
    return hashlib.sha256(_canonical(listing)).hexdigest(), sum(len(data) for data in value.values())


def _canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


class NotCacheable(DecodeError):
    """The bundle's decode reads inputs the bundle does not hold, so no key can cover them."""


def cache_key(bundle: Bundle) -> str:
    """A key for a cache of ``assemble(bundle)``: equal keys mean equal conversations.

    The ledgers of two bundles with one key may differ in ``lines["held"]``:
    an unterminated tail is held, and is not an input.

    The preimage names everything a decode reads: the inputs (see
    :func:`inputs`), the path it parses (with the session key the path
    carries, and the identity path a format digests into its ids), the
    timezone (see :func:`zone`), the harness and its version, and
    :data:`IR_VERSION`. It carries its own label and version, so a change of
    rule is a change of key. A bundle that cannot be decoded has no key: a
    local-time harness's bundle must name its zone.
    """
    h = bundle.harness
    if not h.lines:
        raise NotCacheable(f"{h.name} reads its own source; its decode is not a function of the bundle")
    if h.local_time and bundle.tz is None:
        raise ValueError(f"{h.name} writes local wall time: the bundle must name its timezone (tz=...)")
    key = bundle.key
    preimage = {
        "label": "decode-cache-key",
        "v": 1,
        "ir": IR_VERSION,
        "harness": h.name,
        "harness_version": h.version,
        "inputs": [list(i) for i in inputs(bundle)],
        "path": str(bundle.path),
        "identity_path": bundle.identity_path,
        "key": None if key is None else [key.harness, key.sid, key.parent],
        "tz": zone(bundle.tz),
    }
    return hashlib.sha256(_canonical(preimage)).hexdigest()


def zone(tz: tzinfo | None) -> list[str | int] | None:
    """What a timezone means to a decode, as a value: equal values convert local times alike.

    ``["iana", key]`` for a ``zoneinfo.ZoneInfo`` loaded by key, and
    ``["offset", microseconds]`` for a ``datetime.timezone``, whose name is only
    a label (two offsets may share one). None for no zone. Any other zone is
    refused: its name does not say what it does.
    """
    if tz is None:
        return None
    if isinstance(tz, ZoneInfo) and tz.key:
        return ["iana", tz.key]
    if isinstance(tz, timezone):
        offset = tz.utcoffset(None)
        return ["offset", offset // timedelta(microseconds=1)]
    raise ValueError(f"cannot name timezone {tz!r}; use zoneinfo.ZoneInfo or datetime.timezone")


def parse_zone(value: object) -> tzinfo | None:
    """Inverse of :func:`zone`: reconstruct a timezone from its serialized value.

    Accepts ``None``, ``["iana", key]`` (returning ``zoneinfo.ZoneInfo(key)``),
    and ``["offset", microseconds]`` (returning
    ``datetime.timezone(datetime.timedelta(microseconds=...))``). Rejects any
    other shape, type, boolean offset, unknown IANA key, or out-of-range offset
    with :class:`ValueError`.
    """
    if value is None:
        return None
    if not isinstance(value, list) or len(value) != 2:
        raise ValueError(f"cannot parse timezone {value!r}")
    kind, arg = value
    if kind == "iana" and isinstance(arg, str):
        try:
            return ZoneInfo(arg)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError(f"unknown IANA timezone {arg!r}") from exc
    if kind == "offset" and isinstance(arg, int) and not isinstance(arg, bool):
        try:
            return timezone(timedelta(microseconds=arg))
        except (OverflowError, ValueError) as exc:
            raise ValueError(f"timezone offset out of range: {arg!r}") from exc
    raise ValueError(f"cannot parse timezone {value!r}")
