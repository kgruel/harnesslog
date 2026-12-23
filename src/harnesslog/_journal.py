"""A journal: the rows of a database as lines that only grow at the end.

A database is one file that changes in its middle, so a copy of it an hour
later is another whole copy. A journal holds the same rows as a log does: each
time it is brought up to date, one line is added for every row that is new or
says something else than its last line does, and after them a line that names
them all (the ``captured`` line). The last line of a row is what it says now.

Two forms of line, each a JSON object:

- ``{"row":"entries/7","conversation":1,…,"record":{…}}``: a row, by a name that
  is its own as long as it lives, and which conversation it belongs to.
- ``{"captured":[["entries/7","5f0c…"],["documents/3.9",null]],…}``: the rows of the
  lines right before it, in order, each with the start of its line's sha256; and
  with null the rows that are gone, which have no line.

The ``captured`` lines are what lets a journal lose lines and still know what it
has said. A store that erases a conversation leaves them, and a row that has not
changed since is not written again. They hold no text, only names and sums.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from harnesslog.lines import Line

_ROW = re.compile(rb'\{"row":("(?:[^"\\]|\\.)*"),"conversation":(null|-?[0-9]{1,19}|"(?:[^"\\]|\\.)*")[,}]')
_CAPTURED = b'{"captured":'


@dataclass(frozen=True)
class Stated:
    """The last line that states a row. ``said`` is its sum, or the line itself where no ``captured`` line gives one."""

    n: int
    said: str | bytes


@dataclass(frozen=True)
class Read:
    """A journal's lines, by what each is. An erased line is none of them."""

    rows: dict[str, Line]  # the last line of each row there is, by the row's name
    superseded: list[Line]  # lines of rows that have a later one, or are gone
    captured: list[Line]
    others: list[Line]  # lines no journal has


def row_line(name: str, conversation: int | str | None, about: Mapping[str, object], record: str | None) -> bytes:
    """The line that states a row. ``record`` is JSON text, or null, and goes in as it is."""
    head = json.dumps({"row": name, "conversation": conversation, **about}, separators=(",", ":"), ensure_ascii=False)
    return f'{head[:-1]},"record":{record or "null"}}}\n'.encode()


def additions(rows: Iterable[tuple[str, bytes]], so_far: Iterable[Line], **also: object) -> bytes:
    """The lines to add to the journal ``so_far``, so that it says what ``rows`` do. Empty when it does already.

    ``rows`` are all there are now, each by its name with its :func:`row_line`.
    ``also`` goes into the ``captured`` line, and is no reason to write one.
    """
    known = _stated(so_far)
    new: list[bytes] = []
    captured: list[tuple[str, str | None]] = []
    for name, line in rows:
        last, sum_ = known.pop(name, None), _sum(line)
        if last is None or (last.said if isinstance(last.said, str) else _sum(last.said)) != sum_:
            new.append(line)
            captured.append((name, sum_))
    captured += [(name, None) for name in sorted(known)]
    if not captured:
        return b""
    end = json.dumps({"captured": captured, **also}, separators=(",", ":"), ensure_ascii=False)
    return b"".join(new) + end.encode() + b"\n"


def read(lines: Iterable[Line]) -> Read:
    """Sort a journal's lines. A row whose last line is erased is not among ``rows``, whatever an older line says."""
    lines = [line for line in lines if line.data is not None]
    last = {stated.n: name for name, stated in _stated(lines).items()}
    found = Read({}, [], [], [])
    for line in lines:
        assert line.data is not None
        if (name := _name(line.data)) is not None:
            if last.get(line.n) == name:
                found.rows[name] = line
            else:
                found.superseded.append(line)
        else:
            (found.captured if _captured(line.data) is not None else found.others).append(line)
    return found


def said_again(journal: Iterable[Line], copy: Iterable[Line]) -> list[int]:
    """The lines of ``copy`` that say of a row what an erased line of ``journal`` said of it, by number.

    Two journals of one session, captured on two machines or begun anew, have
    the same rows in other lines. ``journal`` still names what was erased from
    it, with a sum, so a store can erase it in ``copy`` too.
    """
    there: set[int] = set()
    named: list[tuple[int, str, str]] = []
    for line in journal:
        if line.data is None:
            continue
        there.add(line.n)
        captured = [(name, said) for name, said in _captured(line.data) or () if said is not None]
        named += [(line.n - len(captured) + i, name, said) for i, (name, said) in enumerate(captured)]
    erased = {(name, said) for n, name, said in named if n not in there}
    names = {name for name, _ in erased}
    return [line.n for line in copy if line.data is not None and (name := _name(line.data)) in names
            and (name, _sum(line.data)) in erased]


def conversation_of(line: bytes) -> int | str | None:
    """The conversation a row's line names."""
    match = _ROW.match(line)
    return json.loads(match[2]) if match else None


def _stated(lines: Iterable[Line]) -> dict[str, Stated]:
    """Where each row is last stated. A ``captured`` line goes by the numbers of the lines before it, so it also knows
    of those that are erased."""
    rows: dict[str, Stated] = {}
    for line in lines:
        if line.data is None:
            continue
        if (name := _name(line.data)) is not None:
            rows[name] = Stated(line.n, line.data)
        elif (captured := _captured(line.data)) is not None:
            n = line.n - sum(said is not None for _, said in captured)
            for name, said in captured:
                if said is None:
                    rows.pop(name, None)
                else:
                    rows[name] = Stated(n, said)
                    n += 1
    return rows


def _name(line: bytes) -> str | None:
    match = _ROW.match(line)
    try:
        return json.loads(match[1]) if match else None
    except ValueError:  # an escape or a byte that JSON does not have
        return None


def _captured(line: bytes) -> list[tuple[str, str | None]] | None:
    if not line.startswith(_CAPTURED):
        return None
    try:
        named = json.loads(line)["captured"]
        return [(name, said) for name, said in named if isinstance(name, str) and isinstance(said, str | None)]
    except (ValueError, TypeError, RecursionError):
        return None


def _sum(line: bytes) -> str:
    return hashlib.sha256(line).hexdigest()[:16]
