"""Aider.

:func:`read_aider` yields the file's markdown constructs as units,
:class:`AiderDecoder` turns each unit into canonical records, and the shared assembler (:mod:`harnesslog.assembly`)
decides where they attach. Each session (delimited by ``# aider chat started
at``) becomes a separate Conversation.

The timezone is the bundle's, never the host's (a bundle for this harness must
name one). The identity path is the bundle's (the edge states the resolved
absolute path). The decoder derives no superseded ids, because those need a
database and the filesystem. :func:`read_aider` keeps each header's match
rather than matching it twice, so a type checker sees that the match exists.

Aider appends every session for a project to one history file, so this is a
session-strategy adapter: the source is a growing container of conversations,
not a single transcript. The last session in the file is the live one.

Discovery is opt-in via ``--path``. DEFAULT_LOCATIONS covers ``~/.aider``.
Chat history files are scattered across project directories; the user
supplies scan roots explicitly.

Aider is the one supported log format that timestamps in local wall time
with no offset, so this is the one adapter that has to resolve a zone
rather than pass a timestamp through.
"""
# Lifted from siftd adapters/aider.py (siftd commit 692be278). Changed: the timezone and
# identity path come from the bundle; the superseded ids siftd derives from the spellings
# its database recorded stay in siftd; read_aider keeps each header's match instead of
# matching twice (a typing change: siftd's second match could not fail).

import hashlib
import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path, PurePath

from harnesslog._lift import decode_text, local_to_utc, to_utc
from harnesslog.harness import Bundle, Harness
from harnesslog.lines import Line
from harnesslog.records import Ignored, PatchRec, PromptRec, Record, ResponseRec, Session, Unknown, UsageRec
from harnesslog.tree import ContentBlock, HarnessInfo, Usage

NAME = "aider"
DEFAULT_LOCATIONS = ["~/.aider"]

# Harness metadata
HARNESS_SOURCE = "multi"  # aider supports multiple LLM providers
HARNESS_LOG_FORMAT = "markdown"
HARNESS_DISPLAY_NAME = "Aider"

# No structured tool names in aider's markdown format
TOOL_ALIASES: dict[str, str] = {}

# Regex for session headers: # aider chat started at 2025-07-15 14:32:01
_SESSION_RE = re.compile(r"^# aider chat started at (\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})")

# Regex for token lines: > Tokens: 4.5k sent, 1.2k received. Cost: $0.02
_COST_RE = re.compile(
    r"Tokens:\s*([\d.,]+[kKmM]?)\s*sent,\s*([\d.,]+[kKmM]?)\s*received\."
    r"(?:\s*Cost:\s*\$([\d.,]+))?"
)


@dataclass(frozen=True)
class _Unit:
    """One markdown construct of a history file.

    ``kind`` is one of the kinds the decoder table names. ``text`` is the
    construct's own content (prefixes removed, outer blank lines stripped).
    ``stamp`` and ``next_stamp`` belong to a session unit: its header's local
    time, and the next header's, which is where the session ended.
    """

    kind: str
    text: str = ""
    line: int = 0
    stamp: str | None = None
    next_stamp: str | None = None


def discover(locations=None) -> Iterator[Path]:
    """Every aider chat history file.

    Args:
        locations: Directories to scan. Falls back to DEFAULT_LOCATIONS.
                   When provided via ``--path``, scans for chat history files.
    """
    for location in (locations or DEFAULT_LOCATIONS):
        base = Path(location).expanduser()
        if not base.exists():
            continue
        # analytics.jsonl skipped — ingestion deferred until schema is documented upstream
        yield from base.glob("**/.aider.chat.history.md")


def can_handle(path: Path) -> bool:
    """Return True if this harness can decode the file at ``path``."""
    return path.name == ".aider.chat.history.md"


def read(bundle: Bundle) -> Iterator[tuple[Line | None, _Unit]]:
    """Each unit with the line it starts on (see :func:`read_aider`).

    :func:`read_aider` numbers the lines of the file's text, which reads a lone
    ``\r`` as a line break; this maps each text line back to the line of bytes it
    is in.
    """
    in_line: list[Line] = []
    for line in bundle.lines:
        if line.data is None:
            continue
        in_line.extend([line] * decode_text(line.data, errors="replace").count("\n"))
    for unit in read_aider(bundle):
        yield (in_line[unit.line - 1] if 0 < unit.line <= len(in_line) else None), unit


def read_aider(bundle: Bundle) -> Iterator[_Unit]:
    """Yield the file's markdown constructs as units, in file order.

    Blank text is no unit: a run of blank lines separates blocks and is not
    content. Text before the first header is one ``outside`` unit, so it is
    counted rather than discarded. A session's end is the next header's start,
    which only the whole file states, so the reader looks it up and hands it on.
    A file not named like a history file has no units.
    """
    if bundle.path.name != ".aider.chat.history.md":
        return
    text = decode_text(b"".join(line.data for line in bundle.lines if line.data is not None), errors="replace")
    lines = text.split("\n")
    stamps = {
        index: match.group(1)
        for index, line in enumerate(lines)
        if (match := _SESSION_RE.match(line)) and _valid_stamp(match.group(1))
    }
    headers = list(stamps)
    if not headers:
        if text.strip():
            yield _Unit("outside", text=text.strip(), line=1)
        return
    before = "\n".join(lines[: headers[0]]).strip()
    if before:
        yield _Unit("outside", text=before, line=1)
    for number, first in enumerate(headers):
        stamp = stamps[first]
        following = headers[number + 1] if number + 1 < len(headers) else None
        next_stamp = stamps[following] if following is not None else None
        yield _Unit("session", line=first + 1, stamp=stamp, next_stamp=next_stamp)
        end = following if following is not None else len(lines)
        yield from _body_units(lines[first + 1 : end], first + 2)


def _body_units(lines: list[str], first: int) -> list[_Unit]:
    """The units of one session's body, classified by line prefix.

    ``#### `` lines are user text, ``> `` lines are aider's own output, and any
    other line is the model's reply. A run of one kind is one unit. A ``> ``
    line that is a token line is a unit of its own, so its counts are never
    mixed into the output text around it.
    """
    units: list[_Unit] = []
    kind: str | None = None
    buffer: list[str] = []
    start = first

    def close() -> None:
        if kind is None:
            return
        body = "\n".join(buffer).strip()
        if body:
            units.append(_Unit(kind, text=body, line=start))

    for offset, line in enumerate(lines):
        number = first + offset
        if line.startswith("#### "):
            role, piece = "user", line[5:]
        elif line.startswith("> "):
            piece = line[2:]
            if _token_counts(piece) is not None:
                close()
                kind, buffer = None, []
                units.append(_Unit("tokens", text=piece, line=number))
                continue
            role = "tool"
        else:
            role, piece = "assistant", line
        if role != kind:
            close()
            kind, buffer, start = role, [], number
        buffer.append(piece)
    close()
    return units


class AiderDecoder:
    """Turns each markdown construct of a history file into canonical records.

    Every unit kind the reader yields is classified here; a kind this table does
    not name is ``Unknown``. A decoder holds only decoding state: the session's
    turn (the reply that output and usage join), and how many times each start
    time has been seen, which numbers repeated sessions.

    | Unit | Becomes | Why |
    |---|---|---|
    | `session` | Session | A `# aider chat started at` header. Starts at the header's time, read as local and stored as UTC. Ends at the next header's time, and is open (`ended_at` None) for the last session, which aider is still appending to. `infer_end` is False: aider states no end, so ingest re-checks the session whenever the file grows. |
    | `user` | PromptRec | A run of `#### ` lines: what the human typed. Starts a new prompt, and ends the turn before it. |
    | `assistant` | ResponseRec | A run of lines that are neither `####` nor `>`: the model's reply. Starts a new turn. |
    | `tool` | ResponseRec, merged into the turn | A run of `> ` lines that are not a token line: aider's own output (applied edits, commits, prompts). It joins the turn it follows. Only with no reply before it in the prompt does it hold a response of its own. |
    | `tokens` | UsageRec on the turn, and PatchRec `approx_cost` when stated | `> Tokens: X sent, Y received. Cost: $Z`: one API call's usage. Usage sums across the lines of a turn; the stated cost is the last line's, as it always was. With no reply before it, the line holds an empty response for its usage. |
    | `outside` | Ignored (`outside:before-first-session`) | Text before the first header. No session holds it, so it is named, not stored. |

    Identity. The conversation is ``aider::<digest>::<header time>``. The digest
    is of the bundle's identity path (the edge states the resolved absolute
    path), so one file reached by a relative and an absolute scan root gets one
    id. Superseded candidate ids, the ids a file had under earlier spellings, are not
    named here. They need a database, which decoding does not read.
    A repeated header time takes ``#2``, ``#3``, ... in file order, as before.
    """

    def __init__(self, bundle: Bundle):
        if bundle.tz is None:
            raise ValueError("aider writes local wall time: the bundle must name its timezone")
        self._tz = bundle.tz
        self._digest = _digest(bundle.identity_path or str(bundle.path))
        self._workspace = str(bundle.path.parent)
        self._stamps: Counter[str] = Counter()
        self._turns = 0
        self._turn: str | None = None

    def decode(self, unit: _Unit) -> list[Record]:
        kind = unit.kind
        if kind == "session":
            return [self._session(unit)]
        if kind == "user":
            self._turn = None
            return [PromptRec(at=None, content=[ContentBlock(block_type="text", content={"text": unit.text})])]
        if kind == "assistant":
            return self._new_turn([ContentBlock(block_type="text", content={"text": unit.text})])
        if kind == "tool":
            block = ContentBlock(block_type="tool_output", content={"text": unit.text})
            if self._turn is None:
                return self._new_turn([block])
            return [ResponseRec(at=None, key=self._turn, content=[block])]
        if kind == "tokens":
            return self._tokens(unit.text)
        if kind == "outside":
            return [Ignored(reason="outside:before-first-session")]
        return [Unknown(reason=f"unit:{kind}")]

    # -- decoding state --

    def _session(self, unit: _Unit) -> Session:
        stamp = unit.stamp or ""
        self._stamps[stamp] += 1
        ordinal = self._stamps[stamp]
        self._turn = None  # a turn never continues into the next session
        return Session(
            external_id=_external_id(self._digest, stamp, ordinal),
            started_at=local_to_utc(stamp, tz=self._tz),
            ended_at=local_to_utc(unit.next_stamp, tz=self._tz) if unit.next_stamp else None,
            infer_end=False,
            workspace_path=self._workspace,
        )

    def _new_turn(self, content: list[ContentBlock]) -> list[Record]:
        self._turns += 1
        self._turn = f"turn:{self._turns}"
        return [ResponseRec(at=None, key=self._turn, content=content)]

    def _tokens(self, text: str) -> list[Record]:
        counts = _token_counts(text)
        if counts is None:  # the reader only yields token units it has counted
            return [Unknown(reason="tokens:unparsed")]
        sent, received, cost = counts
        out: list[Record] = []
        if self._turn is None:
            out.extend(self._new_turn([]))
        out.append(UsageRec(at=None, usage=Usage(input_tokens=sent, output_tokens=received), target_key=self._turn))
        if cost is not None:
            out.append(PatchRec(at=None, attributes={"approx_cost": cost}, target_key=self._turn))
        return out


def _digest(path: str) -> str:
    return hashlib.sha256(path.encode()).hexdigest()[:12]


def _external_id(digest: str, stamp: str, ordinal: int) -> str:
    """Aider's header resolves to the second, so the second and later sessions opened in one second get ``#n``."""
    base = f"{NAME}::{digest}::{stamp}"
    return base if ordinal == 1 else f"{base}#{ordinal}"


def _valid_stamp(value: str) -> bool:
    try:
        to_utc(value)
    except ValueError:
        return False
    return True


def _token_counts(text: str) -> tuple[int, int, str | None] | None:
    """(sent, received, stated message cost) for a token line, or None when the text is not one."""
    match = _COST_RE.search(text)
    if match is None:
        return None
    sent = _parse_token_count(match.group(1))
    received = _parse_token_count(match.group(2))
    if sent is None or received is None:
        return None
    return sent, received, match.group(3)


def _parse_token_count(s: str) -> int | None:
    """Parse a token count string like '4.5k', '1.2k', '500' into an int."""
    s = s.strip().replace(",", "")
    multiplier = 1
    if s.lower().endswith("k"):
        multiplier = 1000
        s = s[:-1]
    elif s.lower().endswith("m"):
        multiplier = 1_000_000
        s = s[:-1]
    try:
        return int(float(s) * multiplier)
    except ValueError:
        return None


decoder = AiderDecoder


def key(path: PurePath) -> None:
    """A history file holds every session of a project: a container, so its path names no one session."""
    return None


HARNESS = Harness(
    name=NAME,
    info=HarnessInfo(name=NAME, source=HARNESS_SOURCE, log_format=HARNESS_LOG_FORMAT, display_name=HARNESS_DISPLAY_NAME),
    version=2,
    roots=tuple(DEFAULT_LOCATIONS),
    read=read,
    decoder=decoder,
    key=key,
    discover=discover,
    claims=can_handle,
    tool_aliases=TOOL_ALIASES,
    local_time=True,
    unit_per_line=False,
    container=True,
)
