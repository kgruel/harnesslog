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
    caching them for the life of the process (siftd's ``functools.cache``) goes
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
        except OSError:  # removed since is_dir()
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
    VS Code) gets a bundle of the path alone.
    """
    path = Path(path)
    if harness.local_time and tz is None:
        raise ValueError(f"{harness.name} writes local wall time: name the zone it was written in (tz=...)")
    if not harness.lines:
        return Bundle(harness, path)
    data = path.read_bytes()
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


class Follower:
    """Tail one growing source: each :meth:`poll` returns the records of the lines completed since the last.

    Non-blocking; the caller owns the loop and its interval. The first poll
    decodes from the start and returns the records of lines numbered ``since``
    or later (an earlier line's records are decoded but not returned, because
    the decoder's state depends on them).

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

    Lines decode as they complete, so the records equal those of decoding the
    whole file, with two stated exceptions: no ``finish()`` records (the end of
    a live stream has not happened), and Antigravity units out of step order
    across two polls keep file order.

    Only a harness whose reader yields one unit per line can be followed
    (``Harness.unit_per_line``). Aider's units span lines; OpenCode and VS Code
    readers open their own sources.
    """

    def __init__(
        self,
        harness: Harness,
        path: Path,
        *,
        since: int = 1,
        tz: tzinfo | None = None,
        cache: SideCache | None = None,
    ) -> None:
        if not (harness.lines and harness.unit_per_line):
            raise ValueError(f"{harness.name} cannot be followed line by line; decode it whole with open_file")
        if harness.local_time and tz is None:
            raise ValueError(f"{harness.name} writes local wall time: name the zone it was written in (tz=...)")
        self.harness = harness
        self.path = Path(path)
        self.since = since
        self._tz = tz
        self._cache = cache if cache is not None else SideCache()
        self._start()

    def _start(self) -> None:
        self._identity: tuple[int, int] | None = None
        self._offset = 0  # bytes consumed through the last complete line
        self._next_line = 1
        self._next_unit = 0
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

    def _side_signatures(self) -> dict[str, object]:
        sigs: dict[str, object] = {}
        for role, path in self._side_paths.items():
            if path.is_dir():
                try:
                    sigs[role] = tuple((e.name, _signature(e)) for e in sorted(path.iterdir()) if e.is_file())
                except OSError:  # removed since is_dir()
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
        try:
            st = os.stat(self.path)
        except OSError:
            return [], False
        identity = (st.st_dev, st.st_ino)
        replaced = (self._identity is not None and identity != self._identity) or st.st_size < self._offset
        if replaced or self._changed_beside():
            reset = self._offset > 0  # before any line was read there is nothing to retract
            if replaced:
                self.since = 1  # the new file's line numbers are not the old file's
            self._start()
        try:
            with open(self.path, "rb") as f:
                f.seek(self._offset)
                data = f.read()
        except OSError:  # removed or replaced since the stat: read it at the next poll
            return [], reset
        self._identity = identity
        lines, _held = split_lines(data, first=self._next_line, offset=self._offset)
        if not lines:
            return [], reset
        self._offset = lines[-1].offset + len(lines[-1].data)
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
