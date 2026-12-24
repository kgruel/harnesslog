"""The edge: the only code that reads a filesystem.

Everything else in the library is a function of a :class:`~harnesslog.harness.Bundle`.
Here a bundle is built from files: :func:`open_file` reads a source's bytes,
the side inputs its harness declares (:func:`read_side`) and the facts it
extracts, and names the timezone a local-time format needs. :class:`Follower`
tails a growing source for live readers. :class:`SideCache` is the caller's
memo for stores many sources share.

A line is complete when its newline has been written. Bytes after the last
newline are held, in :func:`open_file` and in :class:`Follower` alike, so the
two always agree on which lines exist.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass
from datetime import tzinfo
from pathlib import Path, PurePath
from typing import Any, TypeVar

from harnesslog.assembly import decode_units
from harnesslog.harness import Bundle, Harness
from harnesslog.lines import At, Line, split_lines
from harnesslog.records import Record

T = TypeVar("T")

Side = Mapping[str, bytes | Mapping[str, bytes] | None]


def _signature(path: Path) -> tuple[int, int, int] | None:
    """What changes when a file is replaced or written: (inode, size, mtime_ns). None when absent."""
    try:
        st = path.stat()
    except OSError:
        return None
    return st.st_ino, st.st_size, st.st_mtime_ns


class SideCache:
    """A caller-owned memo for side stores that many sources share.

    Antigravity's ``history.jsonl`` and ``conversation_summaries.db`` hold every
    conversation of a root. Reading them once per source is wasteful, and
    caching them for the life of the process (``functools.cache``) goes
    stale while they grow. An entry here is reused while the file's inode, size
    and mtime are unchanged, and those of every file named in ``also``; the
    caller decides how long the cache lives.
    """

    def __init__(self) -> None:
        self._entries: dict[tuple[str, Path], tuple[tuple[object, ...], Any]] = {}

    def get(self, kind: str, path: Path, load: Callable[[Path], T], *, also: Iterable[PurePath] = ()) -> T:
        """``load(path)``, reused while ``path`` and the files in ``also`` are unchanged.

        ``kind`` names the parse, so one file may be read two ways. ``also``
        names the files a store keeps beside its own that a reader sees: a
        SQLite database in WAL mode holds its recent commits in ``<path>-wal``
        until a checkpoint, and the main file does not change when they land.
        """
        sig = (_signature(path), *(_signature(Path(p)) for p in also))
        hit = self._entries.get((kind, path))
        if hit is not None and hit[0] == sig:
            return hit[1]
        value = load(path)
        self._entries[(kind, path)] = (sig, value)
        return value


def discover(harness: Harness, roots: Iterable[str | Path] | None = None) -> Iterator[Path]:
    """Every source of ``harness`` under ``roots`` (its default roots when None), that it claims."""
    for path in harness.discover(roots):
        if harness.claims(path):
            yield path


def _read_role(path: Path) -> bytes | dict[str, bytes] | None:
    """A file's bytes, a directory's files (name to bytes, not recursive), or None when absent."""
    if path.is_dir():
        files: dict[str, bytes] = {}
        try:
            entries = sorted(path.iterdir())
        except OSError:
            return None
        for entry in entries:
            if entry.is_file():
                try:
                    files[entry.name] = entry.read_bytes()
                except OSError:
                    continue
        return files
    try:
        return path.read_bytes()
    except OSError:
        return None


def read_side(harness: Harness, path: Path) -> dict[str, bytes | dict[str, bytes] | None]:
    """The raw side inputs ``harness`` declares for the source at ``path``, by role."""
    return {role: _read_role(Path(side)) for role, side in harness.side_inputs(PurePath(path)).items()}


def read_facts(harness: Harness, path: Path, cache: SideCache | None = None) -> dict[str, object]:
    """The facts ``harness`` extracts for the source at ``path`` (empty when it extracts none)."""
    if harness.facts is None:
        return {}
    return dict(harness.facts(path, cache if cache is not None else SideCache()))


def open_file(
    harness: Harness,
    path: Path,
    *,
    tz: tzinfo | None = None,
    cache: SideCache | None = None,
    identity_path: str | None = None,
) -> Bundle:
    """A bundle of the source at ``path``: its lines and held tail, side inputs, facts and timezone.

    ``tz`` is required for a harness that writes local wall time (Aider) and
    ignored otherwise; nothing here reads the host's zone. ``identity_path`` is
    the path such a format digests into its ids; it defaults to the resolved
    absolute path. A harness whose reader opens its own source (OpenCode,
    VS Code) gets a bundle of the path alone. One with a ``journal`` (Pi Roam)
    gets the lines that makes of the source.
    """
    path = Path(path)
    if harness.local_time and tz is None:
        raise ValueError(f"{harness.name} writes local wall time: name the zone it was written in (tz=...)")
    if not harness.lines:
        return Bundle(harness, path)
    data = path.read_bytes() if harness.journal is None else harness.journal(path, ())
    lines, held = split_lines(data)
    return Bundle(
        harness,
        path,
        tuple(lines),
        held,
        side=read_side(harness, path),
        facts=read_facts(harness, path, cache),
        tz=tz if harness.local_time else None,
        identity_path=(identity_path or str(path.resolve())) if harness.local_time else identity_path,
    )


@dataclass(frozen=True)
class Cursor:
    """Position of a :class:`Follower` through the last complete line read.

    Pass a saved cursor to ``Follower(..., cursor=cursor)`` to resume tailing
    from the same file incarnation: the new follower seeds decoder state through
    ``next_line - 1`` without re-emitting those records, emits from
    ``next_line`` on, and resets to line 1 if the file was truncated, replaced,
    or removed in the meantime.
    """

    device: int | None = None
    inode: int | None = None
    offset: int = 0
    next_line: int = 1
    next_unit: int = 0


class Follower:
    """Tail one growing source: each :meth:`poll` returns the records of the lines completed since the last.

    Non-blocking; the caller owns the loop and its interval. The first poll
    decodes from the start and returns the records of lines numbered ``since``
    or later (an earlier line's records are decoded but not returned, because
    the decoder's state depends on them).

    Pass ``from_end=True`` to attach at the current end of complete lines: the
    constructor seeds the decoder through existing complete lines, advances
    :attr:`cursor`, and sets ``since`` to ``cursor.next_line`` so subsequent
    polls return only newly completed lines (or line 1 onward if the file is
    later replaced or truncated). Pass ``cursor=...`` to hand off from an
    earlier :class:`Cursor`.

    ``poll`` returns ``(records, reset)``. ``reset`` is True when what was
    returned before no longer stands: the file was replaced or truncated, a side
    input changed (Claude's sub-agent ``meta.json`` written after the log began,
    an Antigravity task log completed after the line that names it), or an
    extracted fact changed. On a reset the source is decoded again from the
    start and every record from line ``since`` on is returned again. ``since``
    numbers the lines of the file the follower first read: once that file is
    replaced or truncated, its numbers name none of the new file's lines, so
    ``since`` becomes 1 and every record of the new file is returned. Nothing
    is retracted before a line has been read, so a change found then is no reset.

    When a previously seen file disappears on :meth:`poll`, ``poll`` returns
    ``([], False)`` and :attr:`deleted` becomes True until a file reappears at
    ``path`` (which triggers a replacement reset).

    Lines decode as they complete, so the records equal those of decoding the
    whole file, with two stated exceptions: no ``finish()`` records (the end of
    a live stream has not happened), and Antigravity units out of step order
    across two polls keep file order.

    Only a harness whose reader yields one unit per line can be followed
    (``Harness.unit_per_line``). Aider's units span lines, a later line
    of Pi Roam's can replace an earlier one, and the OpenCode and VS Code readers
    open their own sources.
    """

    def __init__(
        self,
        harness: Harness,
        path: Path,
        *,
        since: int = 1,
        from_end: bool = False,
        cursor: Cursor | None = None,
        tz: tzinfo | None = None,
        cache: SideCache | None = None,
    ) -> None:
        if not (harness.lines and harness.unit_per_line):
            raise ValueError(f"{harness.name} cannot be followed line by line; decode it whole with open_file")
        if harness.local_time and tz is None:
            raise ValueError(f"{harness.name} writes local wall time: name the zone it was written in (tz=...)")
        if since < 1:
            raise ValueError(f"since must be >= 1, got {since}")
        if from_end and cursor is not None:
            raise ValueError("cannot pass both from_end and cursor")
        if from_end and since != 1:
            raise ValueError("cannot pass both since and from_end")
        if cursor is not None:
            if since != 1:
                raise ValueError("cannot pass both since and cursor")
            if (cursor.device is None) != (cursor.inode is None):
                raise ValueError("cursor device and inode must either both be set or both be None")
            if cursor.offset < 0 or cursor.next_line < 1 or cursor.next_unit < 0:
                raise ValueError(f"invalid cursor position: {cursor!r}")
        self.harness = harness
        self.path = Path(path)
        self.since = since
        self._tz = tz
        self._cache = cache if cache is not None else SideCache()
        self._start()
        if cursor is not None:
            self.since = cursor.next_line
            self._identity = (cursor.device, cursor.inode) if cursor.device is not None and cursor.inode is not None else None
            self._prior_cursor = cursor
        elif from_end:
            self.poll()
            self.since = self._next_line

    def _start(self) -> None:
        self._identity: tuple[int, int] | None = None
        self._complete_lines_end = 0
        self._next_line = 1
        self._next_unit = 0
        self._prior_cursor: Cursor | None = None
        self._deleted = False
        self._side_paths = {role: Path(p) for role, p in self.harness.side_inputs(PurePath(self.path)).items()}
        self._side_sigs = self._side_signatures()
        self._fact_sigs = self._fact_signatures()
        self._bundle = Bundle(
            self.harness,
            self.path,
            side=read_side(self.harness, self.path),
            facts=read_facts(self.harness, self.path, self._cache),
            tz=self._tz,
        )
        self._decoder = self.harness.decoder(self._bundle)

    @property
    def bundle(self) -> Bundle:
        """What the current decode reads besides the lines: the path, side inputs, facts and zone."""
        return self._bundle

    @property
    def cursor(self) -> Cursor:
        """Current file identity and position through the last complete line read."""
        if self._prior_cursor is not None:
            return self._prior_cursor
        dev, ino = self._identity if self._identity is not None else (None, None)
        return Cursor(
            device=dev,
            inode=ino,
            offset=self._complete_lines_end,
            next_line=self._next_line,
            next_unit=self._next_unit,
        )

    @property
    def deleted(self) -> bool:
        """True when a previously seen file was absent on the most recent poll."""
        return self._deleted

    def _side_signatures(self) -> dict[str, object]:
        sigs: dict[str, object] = {}
        for role, path in self._side_paths.items():
            if path.is_dir():
                try:
                    sigs[role] = tuple((e.name, _signature(e)) for e in sorted(path.iterdir()) if e.is_file())
                except OSError:
                    sigs[role] = None
            else:
                sigs[role] = _signature(path)
        return sigs

    def _fact_signatures(self) -> tuple[object, ...]:
        return tuple(_signature(Path(p)) for p in self.harness.fact_sources(PurePath(self.path)))

    def _changed_beside(self) -> bool:
        """Whether a side input or an extracted fact changed since the decode began."""
        if self._side_signatures() != self._side_sigs:
            return True
        fact_sigs = self._fact_signatures()
        if fact_sigs != self._fact_sigs:
            self._fact_sigs = fact_sigs
            return read_facts(self.harness, self.path, self._cache) != dict(self._bundle.facts)
        return False

    def poll(self) -> tuple[list[tuple[At, Record, Line | None]], bool]:
        """The records of newly completed lines, and whether earlier output was retracted."""
        reset = False
        seen_offset = self._prior_cursor.offset if self._prior_cursor is not None else self._complete_lines_end
        try:
            with open(self.path, "rb") as f:
                st = os.fstat(f.fileno())
                identity = (st.st_dev, st.st_ino)
                replaced = (
                    self._deleted
                    or (self._identity is not None and identity != self._identity)
                    or st.st_size < seen_offset
                )
                if replaced or self._changed_beside():
                    reset = seen_offset > 0
                    if replaced:
                        self.since = 1
                    self._start()
                self._prior_cursor = None
                f.seek(self._complete_lines_end)
                data = f.read()
        except (FileNotFoundError, NotADirectoryError):
            if self._identity is not None:
                self._deleted = True
            return [], reset
        except OSError:
            return [], reset
        self._identity = identity
        lines, _held = split_lines(data, first=self._next_line, offset=self._complete_lines_end)
        if not lines:
            return [], reset
        self._complete_lines_end += len(data) - len(_held)
        self._next_line = lines[-1].n + 1
        chunk = Bundle(
            self.harness,
            self.path,
            tuple(lines),
            side=self._bundle.side,
            facts=self._bundle.facts,
            tz=self._tz,
        )
        out = []
        for at, rec, line in decode_units(self.harness.read(chunk), self._decoder, native=self.harness.native,
                                          start=self._next_unit):
            if at.unit is not None:
                self._next_unit = at.unit + 1
            if at.line is None or at.line >= self.since:
                out.append((at, rec, line))
        return out, reset
