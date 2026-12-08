"""Lines and addresses: the in-memory contract between whoever supplies bytes and the decoders.

A supplier (a file, a capture vault, a live tail) hands the decoders *lines*. A
line is one newline-terminated run of a source's bytes, or a tombstone for an
erased line. Lines are numbered from 1 in the order they were written, and each
live line keeps the byte offset it starts at and its own bytes, newline
included. When no lines are erased, a source's lines concatenate back to its
bytes, and line ``n + 1`` starts at ``offset + len(data)`` of line ``n``. An
erased line carries ``data=None`` (and ``offset`` may be ``None``); readers skip
it while surviving lines keep their original numbers and byte offsets.

Bytes after the last newline are not a line yet. They are *held*: never decoded,
never counted as malformed, and counted in the ledger as one held tail. A file
and a live tail of that file therefore always agree on which lines exist, and
on their numbers and offsets: a line exists when its newline has been written.

An :class:`At` is the address of one record: the unit it was decoded from, that
unit's first line and byte offset, its index among the unit's records, and the
source's own id for the unit when the format states one. A consumer that names
things by byte offset (rex-desk names an event ``<offset>.<i>`` and the raw line
``<offset>``) can join an event to its raw line on ``At.offset``.

Not a storage format: nothing here is written to disk by this library.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True, slots=True)
class Line:
    """One newline-terminated line of a source, or a tombstone for an erased line.

    ``n`` is its ordinal, from 1, in this generation of the source. For a live
    line, ``offset`` is the byte offset it starts at and ``data`` is its bytes
    with the ``b"\\n"`` that ends it. A line is erased iff ``data is None``
    (``offset`` may also be ``None`` when erased): line readers skip it,
    ``Ledger.lines`` counts it under ``"erased"``, and surviving lines keep
    their original ``n`` and ``offset``.
    """

    n: int
    offset: int | None
    data: bytes | None


@dataclass(frozen=True, slots=True)
class At:
    """Where a record came from.

    ``part`` is ``"unit"`` for a record decoded from a unit and ``"end"`` for one
    the decoder's ``finish()`` produced (the end of the stream decided it).
    ``unit`` is the unit's ordinal, from 0, in the order the units were decoded
    (siftd calls it the origin); because it is a decode-order ordinal, it shifts
    across erasure of earlier lines, so durable keys should use ``(At.line, At.i)``
    or ``(At.offset, At.i)`` instead. ``line`` and ``offset`` are the unit's
    first line and its byte offset; both are None for a source not read as lines
    (OpenCode rows, a VS Code session) and for ``"end"`` records. ``i`` is the
    record's index among its unit's records (or among ``finish()``'s).
    ``native`` is the source's own id for the unit, when its format states one.
    """

    part: Literal["unit", "end"]
    unit: int | None
    line: int | None
    offset: int | None
    i: int
    native: str | None = None


def split_lines(data: bytes, *, first: int = 1, offset: int = 0) -> tuple[list[Line], bytes]:
    """The complete lines in ``data``, numbered from ``first`` starting at byte ``offset``, and the held tail.

    The held tail is whatever follows the last newline (empty when ``data`` ends
    with one).
    """
    lines: list[Line] = []
    pos = 0
    n = first
    while (end := data.find(b"\n", pos)) >= 0:
        lines.append(Line(n, offset + pos, data[pos : end + 1]))
        n += 1
        pos = end + 1
    return lines, data[pos:]
