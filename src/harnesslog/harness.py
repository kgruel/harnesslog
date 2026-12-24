"""What a harness is to the library: one static value per log format, and the bundle a decode reads.

A :class:`Harness` names everything the library knows about one coding agent's
logs: how to find them, how to read a source into units, the decoder, the side
inputs it declares, and the session key its paths carry. A consumer that needs
another format constructs its own ``Harness``; there is no registry to join and
no plugin discovery.

A :class:`Bundle` is everything one decode may read: the source's lines, the
side inputs the harness declared (raw bytes) and the facts it extracts, and a
timezone for a format that writes local time. The decoders read nothing else,
with one stated exception: the readers of OpenCode and VS Code open their own
source (``Harness.lines`` is False for them). Pi Roam's source is a database
too, but is read as lines, which :attr:`Harness.journal` makes of it.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import tzinfo
from pathlib import Path, PurePath
from typing import TYPE_CHECKING, Any, Protocol

from harnesslog.lines import Line, split_lines
from harnesslog.records import Record, Session
from harnesslog.tree import HarnessInfo

if TYPE_CHECKING:
    from harnesslog.edge import SideCache


class Decoder(Protocol):
    """Turns one raw unit into the records it means. May keep state between units.

    A decoder may also define ``finish() -> list[Record]`` for what only the end
    of the stream can produce.
    """

    def decode(self, unit: Any) -> list[Record]: ...


@dataclass(frozen=True, order=True)
class SessionKey:
    """A session's identity, read from its source's path before any byte is read.

    ``harness`` is the harness name. ``sid`` is the session id the path carries;
    for a Claude Code subagent it is ``<session>.<agent>``. ``parent`` is the
    session a subagent ran in, when the path says so.
    """

    harness: str
    sid: str
    parent: str | None = None


def _no_side(path: PurePath) -> Mapping[str, PurePath]:
    return {}


def _no_sources(path: PurePath) -> tuple[PurePath, ...]:
    return ()


@dataclass(frozen=True)
class Harness:
    """One log format: how its sources are found, read and decoded.

    ``name`` is the format's id (``claude_code``); its conversations'
    ``external_id`` starts with it. ``version`` is bumped whenever this harness's
    decoded output changes, so a cache keyed on it stays honest.

    ``read`` yields ``(line, unit)`` pairs from a bundle: the unit's first line
    (None when the source is not read as lines) and the unit, or a
    :class:`~harnesslog.records.Malformed`. ``decoder`` makes one stateful
    decoder per bundle. ``key`` gives a source's session key from its path
    alone, or None when the path names no one session (a file that holds many,
    or a path too short to name one). ``native`` gives the source's own id for a
    unit, when the format states one.

    ``side_inputs`` declares, from the path alone, the raw side inputs a decode
    reads: a role name to a file (read as bytes) or a directory (read as a map
    of file name to bytes). ``facts`` extracts values from stores too large or
    too shared to carry raw (Antigravity's model and workspace);
    ``fact_sources`` names the files those facts are read from, so a follower
    can tell when they change. ``discover``, ``claims`` and ``facts`` touch the
    filesystem; nothing else here does.
    """

    name: str
    info: HarnessInfo
    version: int
    roots: tuple[str, ...]
    read: Callable[[Bundle], Iterable[tuple[Line | None, Any]]]
    decoder: Callable[[Bundle], Decoder]
    key: Callable[[PurePath], SessionKey | None]
    discover: Callable[[Iterable[str | Path] | None], Iterator[Path]]
    claims: Callable[[Path], bool]
    default_session: Callable[[Bundle], Session | None] | None = None
    side_inputs: Callable[[PurePath], Mapping[str, PurePath]] = _no_side
    facts: Callable[[Path, SideCache], Mapping[str, object]] | None = None
    fact_sources: Callable[[PurePath], tuple[PurePath, ...]] = _no_sources
    native: Callable[[Any], str | None] | None = None
    tool_aliases: Mapping[str, str] = field(default_factory=dict)
    #: False for a harness whose reader opens its own source (OpenCode, VS Code).
    lines: bool = True
    #: False when a unit can span lines (Aider's markdown) or a later line can replace one (a journal), so new lines
    #: cannot be decoded on their own.
    unit_per_line: bool = True
    #: True for a format that writes local wall time (Aider): a bundle must name its timezone.
    local_time: bool = False
    #: The session-dedup strategy: a store identifies what it keeps by session id, not by file.
    #: True where one file holds many sessions (Aider, OpenCode) or many conversations of one (Pi Roam), and for
    #: Antigravity, whose path still names its one conversation. ``key`` gives one for the last two.
    container: bool = False
    #: For a harness whose source is a database: ``journal(path, so_far)`` gives the lines to add to the lines ``so_far``
    #: made of it before, so that together they say what it says now; without any, all of them. ``open_file`` reads
    #: such a source through it, and a store that keeps the lines has a log that grows at its end.
    journal: Callable[[Path, Iterable[Line]], bytes] | None = None


@dataclass(frozen=True)
class Bundle:
    """Everything one decode may read.

    ``path`` is parsed (for names the format derives from it), never opened by a
    lines harness. ``lines`` are the source's complete lines; ``held`` is the
    unterminated tail after the last newline, which is not decoded. ``side`` holds
    exactly the roles the harness declared (None for an absent file), ``facts``
    what its extractor found. ``tz`` is required by a local-time harness.
    ``identity_path`` is the path a format digests into its ids (Aider): the
    edge sets the resolved absolute path; a caller may state a spelling.
    """

    harness: Harness
    path: PurePath
    lines: tuple[Line, ...] = ()
    held: bytes = b""
    side: Mapping[str, bytes | Mapping[str, bytes] | None] = field(default_factory=dict)
    facts: Mapping[str, object] = field(default_factory=dict)
    tz: tzinfo | None = None
    identity_path: str | None = None

    @classmethod
    def of(cls, harness: Harness, path: PurePath | str, data: bytes = b"", **kw: Any) -> Bundle:
        """A bundle of ``data``'s lines, as if read from ``path``."""
        lines, held = split_lines(data)
        return cls(harness, PurePath(path), tuple(lines), held, **kw)

    @property
    def key(self) -> SessionKey | None:
        """The session key the path carries."""
        return self.harness.key(self.path)
