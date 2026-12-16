# Adopting harnesslog in an application

For an application that reads coding-agent logs through `harnesslog`.
[DESIGN.md](../DESIGN.md) states the invariants, placement rules and cache-key
preimage. [api.md](api.md) is the reference. [ROADMAP.md](../ROADMAP.md) holds
every defect named below.

- Code references are `path:line` at `bea96c3` (v0.1.0), under `src/harnesslog/`.
- `NOW-n`, `NEXT-n`, `LATER-n` and `NON-n` are [ROADMAP.md](../ROADMAP.md)
  headings. `tests/test_docs.py` fails when a cited id has none.
- Every `python runnable` sample runs in order, in one namespace, in an empty
  directory (`tests/test_docs.py`). A sample that asserts a defect fails when the
  defect is fixed. Correct the guide in the same change.

## The model

A `Harness` is one static value per log format. The eight built-in ones are
`harnesslog.decoders.<format>.HARNESS`. A `Bundle` is what one decode reads.
Only `edge.py` and each harness's `discover`, `claims` and `facts` touch the disk. `records()` and `assemble()` are functions of the bundle
(`tests/test_purity.py`). The library keeps no state between calls. Your
application owns the bytes, persistence, identity policy, time conversion and
display.

OpenCode and VS Code differ: their readers open their own files, so their
bundles hold only a path, cannot be followed, and have no cache key.

## Walkthrough

### 1. Decode bytes you already hold

`Bundle.of` builds a bundle from bytes with no filesystem access. Use it for a
capture store, a test, or a network payload.

```python runnable
import json

from harnesslog import Bundle, assemble, records
from harnesslog.decoders.claude_code import HARNESS as CLAUDE


def line(**unit) -> bytes:
    return json.dumps(unit).encode() + b"\n"


log = (
    line(type="user", sessionId="s1", uuid="u1", timestamp="2026-12-07T10:00:00.000Z",
         cwd="/work/proj", message={"role": "user", "content": "list the files"})
    + line(type="assistant", sessionId="s1", uuid="a1", timestamp="2026-12-07T10:00:01.000Z",
           message={"role": "assistant", "id": "m1", "model": "claude-x", "content": [
               {"type": "text", "text": "Running ls."},
               {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "ls"}}]})
    + line(type="user", sessionId="s1", uuid="u2", timestamp="2026-12-07T10:00:02.000Z",
           message={"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": "README.md"}]})
)
bundle = Bundle.of(CLAUDE, "projects/-work-proj/s1.jsonl", log + b'{"type":"us')  # a write in flight

addressed = [(at.part, at.line, at.offset, at.i, type(rec).__name__) for at, rec, _raw in records(bundle)]
assert addressed[0] == ("unit", 1, 0, 0, "Meta")
assert addressed[-1] == ("end", None, None, 0, "Session")  # the conversation is named at the end

assembly = assemble(bundle)
conversation = assembly.conversations[0]
assert conversation.external_id == "claude_code::s1" and assembly.key.sid == "s1"
call = conversation.prompts[0].responses[0].tool_calls[0]
assert (call.tool_name, call.status, call.result) == ("Bash", "success", {"content": "README.md"})
assert assembly.ledger.lines == {"unit": 3, "held": 1}  # the partial line is held, not malformed
```

`records()` yields `(At, Record, Line | None)` in decode order. Records from a decoder's `finish()` come last with
`At.part == "end"` and no line. `assemble()` places them
into `Conversation -> Prompt -> Response -> ToolCall`
([placement rules](../DESIGN.md#assembly-placement-rules)) and returns the ledger
and the path's session key.

### 2. Read sources from disk

`discover` walks a harness's roots and keeps what the harness claims. `open_file`
reads one source, its declared side inputs and its facts.

```python runnable
from pathlib import Path

from harnesslog import cache_key, discover, inputs, open_file

path = Path("projects/-work-proj/s1.jsonl")
path.parent.mkdir(parents=True)
path.write_bytes(log)
assert list(discover(CLAUDE, ["projects"])) == [path]  # pass roots explicitly (pitfall 2)

snap = open_file(CLAUDE, path)
assert snap.lines == bundle.lines and snap.held == b""
assert [role for role, _sha, _size in inputs(snap)] == ["primary", "side:meta"]  # meta.json absent: None

# The held tail is outside the key, but inside the ledger (pitfall 3).
assert cache_key(snap) == cache_key(bundle)
assert assemble(snap).ledger.lines != assemble(bundle).ledger.lines
```

Key kept output on `cache_key(bundle)` plus your own fold's version. The key
covers `IR_VERSION`, `Harness.version`, every input, the path, its session key,
`identity_path` and the zone.

### 3. Key what you store by address

In a format with one unit per line (`Harness.unit_per_line`), `(At.offset, At.i)`
or `(At.line, At.i)` names a record across re-reads. `At.unit` is a decode-order
ordinal and shifts when an earlier line is erased. The raw
`Line` rides along, so a field the decoder does not project is one `json.loads`
away. rex-desk's flags are the worked case.

```python runnable
keys = [(at.offset, at.i) for at, _rec, _raw in records(snap) if at.part == "unit"]
assert len(keys) == len(set(keys))
cwd = {json.loads(raw.data).get("cwd") for _at, _rec, raw in records(snap) if raw is not None}
assert "/work/proj" in cwd
```

Aider can start two units on one byte line, so its records also need `At.unit`
([Addressing](../DESIGN.md#addressing)). OpenCode and VS Code units have no line:
`At.line` and `At.offset` are `None`. Key those on the events'
`external_id`.

### 4. Account for every line and record

```python runnable
from harnesslog.records import Disposition

ledger = assemble(snap).ledger
assert ledger.records == ledger.disposed == 6
assert sum(n for kind, n in ledger.lines.items() if kind != "held") == len(snap.lines)
assert ledger.count(Disposition.EVENT) == 3 and not ledger.reasons  # prompt, response, tool call; nothing unplaced
```

`Assembler.finish` raises `AssemblyError` if any record lacks a disposition. Surface `lines["malformed"]`, `lines["unread"]`, and
`reasons` for `UNKNOWN`, `ORPHAN` and `IGNORED`.
`Ledger.merge` sums counts and does not combine `inputs`.

### 5. Tail a live log and persist its position

`Follower` is non-blocking. You own the loop and its interval. Persist its
`Cursor` with whatever you derived, in the same transaction.

```python runnable
import dataclasses
import os

from harnesslog import Cursor, Follower

live = Path("live/-work-proj/s1.jsonl")  # a second copy, written as it grows
first = log.index(b"\n") + 1
live.parent.mkdir(parents=True)
live.write_bytes(log[:first])
tail = Follower(CLAUDE, live)
new, reset = tail.poll()
assert not reset and {at.line for at, _, _ in new} == {1}

with live.open("ab") as f:
    f.write(log[first:] + b'{"type":"us')  # two complete lines and a write in flight
new, reset = tail.poll()
assert {at.line for at, _, _ in new} == {2, 3}
assert not any(type(rec).__name__ == "Session" for _, rec, _ in new)  # no finish() while live (pitfall 4)
assert tail.bundle.key.sid == "s1"  # name the conversation from the path instead

saved = json.dumps(dataclasses.asdict(tail.cursor))
resumed = Follower(CLAUDE, live, cursor=Cursor(**json.loads(saved)))
assert resumed.poll() == ([], False)

replacement = live.with_name("s1.tmp")
replacement.write_bytes(log)
os.replace(replacement, live)  # a new inode
new, reset = resumed.poll()
assert reset and min(at.line for at, _, _ in new) == 1  # drop what this path produced, then apply `new`
```

On `reset`, drop everything previously returned for this path, then apply the new
batch. siftd's live peek discards the flag today. Do not copy
that. When a seen file disappears, `poll()` returns `([], False)` and `deleted`
is `True` until a file reappears. Resuming from a `Cursor`
replays lines `1..next_line-1` silently to rebuild decoder state, so it reads the
whole file again (LATER-6).

### 6. Name the zone of a local-time format

Aider writes local wall time. Name the zone the bundle was written in, because
nothing reads the host's zone. Store
`zone(tz)` beside the raw bytes and rebuild it with `parse_zone`.

```python runnable
from zoneinfo import ZoneInfo

from harnesslog import parse_zone, zone
from harnesslog.decoders.aider import HARNESS as AIDER

history = Path("proj/.aider.chat.history.md")
history.parent.mkdir()
history.write_bytes(b"# aider chat started at 2026-12-07 10:00:00\n\n#### hi\n\nhello\n")
ny = ZoneInfo("America/New_York")
aider_bundle = open_file(AIDER, history, tz=ny, identity_path="/work/proj/.aider.chat.history.md")
aider_conv = assemble(aider_bundle).conversations[0]
assert aider_conv.started_at == "2026-12-07T15:00:00+00:00" and aider_conv.ended_at is None

stored = json.dumps(zone(ny))
assert stored == '["iana", "America/New_York"]' and parse_zone(json.loads(stored)) == ny
```

Aider ids digest `identity_path` (pitfall 9). `open_file` defaults it to the
resolved absolute path. Pass the spelling you want ids keyed on.

### 7. Feed erased lines from your store

A store that lets a person erase a line hands the library a tombstone,
`Line(n, offset, None)`. Survivors keep their numbers and offsets.

```python runnable
from harnesslog import Line

kept = list(snap.lines)
kept[1] = Line(kept[1].n, kept[1].offset, None)  # the assistant line was erased
erased = dataclasses.replace(snap, lines=tuple(kept))
erased_asm = assemble(erased)
assert erased_asm.ledger.lines == {"unit": 2, "erased": 1}
assert erased_asm.ledger.reasons == {(Disposition.ORPHAN, "tool result with no call"): 1}
assert [at.line for at, _, _ in records(erased) if at.part == "unit"] == [1, 1, 3]
assert cache_key(erased) != cache_key(snap)
```

A tool result whose call was erased is an `ORPHAN` with a reason, not a silent
drop. `inputs()` records erased line numbers, so an erased bundle never shares a
key with a shorter file.

### 8. Redact before you store

```python runnable
from harnesslog import CREDENTIAL_BYTES

secret = "ghp_" + "a1B2c3D4e5F6g7H8i9J0"
raw = line(type="user", sessionId="s1", uuid="u9", timestamp="2026-12-07T10:00:03.000Z",
           message={"role": "user", "content": f"use {secret}"})
clean, count = CREDENTIAL_BYTES.subn(b"[redacted]", raw)
assert count == 1 and secret.encode() not in clean
```

Redacting before capture changes byte offsets. Addresses then name the redacted
bytes, which is what you stored. The patterns cover eight token prefixes. A wider policy is yours.

### 9. Catch what can be raised

| Call | Raises |
|---|---|
| `open_file` | `ValueError` for a local-time harness without `tz`; `OSError` reading a line source |
| `records`, `assemble` | `ValueError` without a required zone; `AssemblyError`, including "no timestamp anywhere" for wholly undated input; `AdapterParseError` from the OpenCode and VS Code readers, including a `sqlite3.Error` (NOW-2) |
| `cache_key` | `NotCacheable` for OpenCode and VS Code; `ValueError` for a missing or unnameable zone |
| `zone`, `parse_zone` | `ValueError` |
| `Follower(...)` | `ValueError` for an unfollowable harness, a missing zone, or conflicting attach modes; fact errors as for `open_file` |
| `Follower.poll` | Nothing for an absent or unreadable file: `([], reset)`; decode errors as for `records`, fact errors as for `open_file` |

```python runnable
from harnesslog import DecodeError, NotCacheable
from harnesslog.decoders.opencode import HARNESS as OPENCODE

opencode_bundle = open_file(OPENCODE, Path("opencode.db"))  # a path, read later by the decoder
for attempt in (cache_key, assemble):
    try:
        attempt(opencode_bundle)
        raise AssertionError("expected a DecodeError")
    except (NotCacheable, DecodeError):
        pass
```

### 10. A format of your own

Construct a `Harness` and pass it anywhere a built-in one goes. See
[Custom harnesses](../DESIGN.md#custom-harnesses). Bump `version` whenever its
decoded output changes, because cache keys trust it.

## What you may rely on, and what remains your job

| Concern | harnesslog guarantees | Your job |
|---|---|---|
| Line boundaries | A line exists when its newline is written. The tail after the last newline is held, never decoded or counted malformed, by `open_file` and `Follower` alike | Capture the bytes. The library writes no file of its own |
| Totality | Every unit yields at least one record (`Malformed` and empty decodes become `Unknown`). Every record gets one `Disposition`, checked at `finish` | Surface `malformed`, `unread`, `UNKNOWN` and `ORPHAN` counts |
| Purity | `records` and `assemble` read only the bundle for the six line formats | Parallelize per bundle. The library has no executor |
| Session identity | The key comes from the path alone. Stated ids that disagree are listed | Map `external_id` and `SessionKey` to your ids. `stated_key` is not exported yet (NEXT-4) |
| Addresses | `(At.offset, At.i)` is unique per unit record in one-unit-per-line formats (the totality fuzz checks `At` against the raw line) | Map tree events back to lines. Assembled nodes carry no `At` (NEXT-3) |
| Cache keys | The key changes with every input it names and ignores the held tail. That equal keys mean equal conversations is DESIGN's claim, untested as an implication | Store the key with your output. Re-decode on mismatch. Do not serve a cached `lines["held"]` (pitfall 3) |
| Versions | `Harness.version` and `IR_VERSION` enter the key. Golden digests are pinned per format, and a golden change since the last release needs a version bump (NOW-5) | Do not assume a bump for output the goldens do not reach |
| Live tail | Open-then-`fstat` identity. Reset on replace, truncate, side-input or fact change. Live equals snapshot except `finish()` records and Antigravity steps out of order across polls | Own the loop, act on `reset`, persist the `Cursor`, handle `deleted` |
| Time | Records keep the source's timestamp strings for the five ISO formats. Aider's local times arrive as UTC with the bundle's zone, OpenCode and VS Code epoch milliseconds as UTC ISO 8601, and the assembler writes a tool call's `completed_at` as UTC | Convert to instants. Conversation bounds are chosen by instant but keep the source's offset (pitfall 10) |
| Shared stores | `SideCache` revalidates on `(inode, size, mtime_ns)` of a file and its companions | Decide its lifetime. One per thread |

## Integration seams in two consumers

### siftd

siftd decodes every captured source through harnesslog and folds the trees into
a disposable index, which it rebuilds from the captured bytes.

| Seam | harnesslog side | siftd keeps |
|---|---|---|
| Capture | `discover`, `Harness.key`, `side_inputs`, `read_facts`, `SideCache` | Source naming and collision suffixes; host facts from `git` subprocesses and the host zone; side files the library does not declare (OpenCode `-wal`, VS Code `workspace.json`); workspace hints per harness |
| Rebuild decode | `Bundle`, `Line`, `assemble`, `cache_key`, `NotCacheable` | Conversion from its capture store's lines to `Line`, held-tail peel, erased policy; blob staging into a temp directory for OpenCode and VS Code; whole-erasure classification |
| Change detection | `cache_key` is stored with each session. `IR_VERSION` and every `Harness.version` enter siftd's build stamp, and a changed stamp forces a full rebuild | Per-source fingerprints from its capture store's metadata, not `cache_key` |
| Identity | `Conversation.external_id`, `SessionKey` | Its own session-id canonicalization: path key precedence, `::agent::` to `.`, Aider `" "` to `"T"`, whitespace encoding |
| Fold | Tree types, attribute constants, `CONTAINMENT_KINDS` | A pure fold into the index. Each stored event's link back to its captured line stays empty because tree nodes carry no `At` (NEXT-3) |
| Live peek | `discover`, `open_file`, `assemble`, `Follower`, `Cursor` | Turn projection from records; its own host zone; it ignores `reset` |
| Path routing | `Harness.claims` | First claimant wins: right for each harness's own layout, a guess elsewhere (pitfall 1) |

siftd depends on a local checkout of harnesslog, not the 0.1.0 release on PyPI
(see [Release hygiene](../ROADMAP.md#release-hygiene)).

### A consumer without agent logs

The second consumer archives other JSONL feeds. It takes no runtime dependency
and copies the patterns below into its own code. Importing harnesslog would
remove at most about 20 of its lines.

| Consumer site | harnesslog pattern | Kept on the consumer side |
|---|---|---|
| An append-only tag ledger split with `str.splitlines()`, so a note containing U+2028 makes the whole ledger unreadable | Split on `b"\n"` only, hold the tail, count one bad line as one unit. Surface the count loudly: a skipped `remove` event brings a tag back | The fix, in its own ledger reader |
| A JSONL reader in text mode: a JSON error skips the line, but an invalid UTF-8 byte raises `UnicodeDecodeError` and aborts the feed's whole run. JSON arrays are valid units there | Decode bytes per line; `jsonl_units` accounting. It rejects arrays, so the consumer does not import it | A ~25-line reader over its stored lines or bytes |
| Ad-hoc per-feed counters | `Ledger` lines and dispositions | Its own ~40-line ledger |
| A byte-offset tail over a chat export | The `Follower` protocol, with the `specs/follower.spock` mutants as a checklist. A content check on the last consumed line is the fix that matters there. A shrink should force a full re-read | A capture store that addresses lines. `Follower` would reset on every rename its sync tool makes (pitfall 5) |
| Hand-bumped extractor versions | Golden-digest pins, one digest per case, so adding a case forces no bump | The version check of the cache that stores extractor output |
| Tests | Incremental-equals-snapshot machine, prefix and chunk properties, totality fuzz | Its own machines over its own projections. The chat export's machine needs more than one file, because a name-resolution regression also occurs across day files |

## Pitfalls

Each has a runnable sample or cites where it was confirmed.

**1. `claims` is not a classifier.** Claude Code claims every `.jsonl` outside
the other harnesses' layouts (`decoders/claude_code.py:270-295`), and Codex CLI
any `.jsonl` with a `sessions` path component outside Pi's. Each harness's own
layout has one claimant, which `tests/test_claims.py` pins over every default
root, with `$COPILOT_HOME` set and unset; 0.1.0 also let Claude Code claim
Antigravity, VS Code and relocated Copilot CLI sessions, and Codex claim Pi's
(NOW-4). A `.jsonl` in no known layout still has claimants. Route by
the root you discovered from, not by the first in `HARNESSES`.

```python runnable
from harnesslog.decoders import HARNESSES

transcript = Path("gemini/brain/c1/.system_generated/logs/transcript_full.jsonl")
session_file = Path("Code/User/workspaceStorage/abc/chatSessions/s.jsonl")
assert [h.name for h in HARNESSES if h.claims(transcript)] == ["antigravity_cli"]
assert [h.name for h in HARNESSES if h.claims(session_file)] == ["vscode"]
assert [h.name for h in HARNESSES if h.claims(Path("export/sessions/x.jsonl"))] == ["claude_code", "codex_cli"]
```

**2. Default roots are not `Harness.roots`.** `discover(h)` with no roots reads
each decoder module's own `DEFAULT_LOCATIONS`. Nothing in `src/` reads
`Harness.roots`, so replacing it changes nothing (NOW-6). Copilot CLI's defaults
read `$COPILOT_HOME` once, at import.
OpenCode's read `$XDG_DATA_HOME` and `$OPENCODE_DB` on each call. Pass roots explicitly.

```python runnable
home = os.environ.get("HOME")
os.environ["HOME"] = str(Path("home").absolute())
try:
    Path("home/.claude/projects/p").mkdir(parents=True)
    Path("home/.claude/projects/p/s9.jsonl").write_bytes(log)
    moved = dataclasses.replace(CLAUDE, roots=("projects",))
    assert [p.name for p in discover(moved)] == ["s9.jsonl"]  # the module default under $HOME, not "projects"
finally:
    if home is None:
        del os.environ["HOME"]
    else:
        os.environ["HOME"] = home
```

**3. The held tail is outside the cache key.** Two bundles that differ only in
an unterminated tail share a key and differ in `ledger.lines["held"]` (sample 2). Do not serve a cached
ledger's `held` count as current.

**4. A live stream never names its conversation.** Claude Code, Codex CLI, Pi
and Copilot CLI state their `Session` in `finish()` (`decoders/claude_code.py:425-443`,
`codex_cli.py:258`, `pi_agent.py:175`, `copilot_cli.py:218`), and a `Follower`
runs no `finish()` (sample 5 asserts it). Copilot's usage receipts and Claude's
sub-agent sidecar and lineage records arrive there too. Name the session from
`follower.bundle.key`. Read the sidecar from `follower.bundle.side`.

**5. Any inode change is a replacement.** `Follower` compares `(st_dev, st_ino)`
and resets on a change. A sync tool that renames a copy over
the file on every run resets every time, even when the prefix is unchanged
(NON-2). Agent harnesses append in place.

**6. Opening a SQLite store can write.** OpenCode's database and Antigravity's
stores are opened with SQLite's read-only URI mode (`_lift.py:73-81`). On a
WAL-mode database SQLite creates the `-wal` and `-shm` files if they are absent,
and leaves them. `OPENCODE.claims` does the same to any WAL-mode SQLite file not
named `opencode.db`. The sample runs it, and reads a database whose directory
name has a `#`, which 0.1.0 cut short and created (NOW-1).

In a directory that is not writable, OpenCode's read raises `AdapterParseError`
naming the path ("attempt to write a readonly database"). Antigravity's
`workspace` fact becomes `None` without an error (NOW-2). A mode-0555 directory
reproduced both. It is not a runnable sample, because root can write one. Read a
copy in a writable directory, as siftd's rebuild does for OpenCode.

```python runnable
import sqlite3

store = Path("notes.sqlite")
db = sqlite3.connect(store)
db.execute("PRAGMA journal_mode=WAL")
db.execute("CREATE TABLE t (x)")
db.commit()
db.close()
assert sorted(p.name for p in Path().glob("notes.sqlite*")) == ["notes.sqlite"]
assert not OPENCODE.claims(store)
assert sorted(p.name for p in Path().glob("notes.sqlite*")) == ["notes.sqlite", "notes.sqlite-shm", "notes.sqlite-wal"]

odd = Path("c#/opencode.db")  # a SQLite database, in a directory whose name has a "#"
odd.parent.mkdir()
db = sqlite3.connect(odd)
db.execute("CREATE TABLE session (id, directory, parent_id, time_created, time_updated)")
db.execute("CREATE TABLE message (id, session_id, data, time_created, time_updated)")
db.execute("CREATE TABLE part (id, message_id, session_id, data, time_created, time_updated)")
db.commit()
db.close()
assert assemble(open_file(OPENCODE, odd)).conversations == []  # it read this file
assert not Path("c").exists()  # and created nothing before the "#"
```

**7. A malformed side store names no workspace.** VS Code's decoder reads the
workspace's `workspace.json` itself (`decoders/vscode.py:702-719`), and
Antigravity's facts read the root's shared `history.jsonl` and
`conversation_summaries.db`. In 0.1.0 valid JSON of another shape raised
`AttributeError` from `assemble`, and one invalid byte in `history.jsonl`, or
one summaries row whose `workspace_uris` was a JSON object, made `open_file` and
`Follower(...)` raise for every transcript under the root (NOW-3). Now the
workspace is `None`, or comes from the lines and rows that still parse. Surface a missing
workspace yourself if it matters.

```python runnable
from harnesslog.decoders.antigravity_cli import HARNESS as ANTIGRAVITY
from harnesslog.decoders.vscode import HARNESS as VSCODE

chat = Path("ws/abc/chatSessions/x.json")
chat.parent.mkdir(parents=True)
request = {"requestId": "r1", "timestamp": 1765100000000, "message": {"text": "hi", "parts": []}, "response": []}
chat.write_text(json.dumps({"version": 3, "sessionId": "x", "creationDate": 1765100000000, "requests": [request]}))
Path("ws/abc/workspace.json").write_text("[]")
assert assemble(open_file(VSCODE, chat)).conversations[0].workspace_path is None

step = Path("agroot/brain/c1/.system_generated/logs/transcript_full.jsonl")
step.parent.mkdir(parents=True)
step.write_bytes(b'{"step_index": 0}\n')
Path("agroot/history.jsonl").write_bytes(b'{"conversationId": "c1", "workspace": "/w"}\n\xff\n')
assert open_file(ANTIGRAVITY, step).facts["workspace"] == "/w"  # the bad line costs one line
```

**8. `import harnesslog.records as m` binds the function.** The package exports
the function `records`, which shadows the submodule attribute. `from harnesslog.records import Session` works. Attribute
access through the package does not (LATER-7).

```python runnable
import harnesslog.records as records_attr

assert callable(records_attr) and not hasattr(records_attr, "Session")
from harnesslog.records import Session  # noqa: E402

assert Session.__module__ == "harnesslog.records"
```

**9. Aider ids move with the file.** The conversation id is
`aider::<digest of identity_path>::<header time>`.
Moving the project, or reading it through another mount, renames every Aider
conversation unless you pin `identity_path`. `Bundle.of` has no default for it.
The digest is then of `str(path)` as given, so a relative path names other
conversations than `open_file` of the same file.

```python runnable
elsewhere = Bundle.of(AIDER, history, history.read_bytes(), tz=ny,
                      identity_path="/mnt/backup/proj/.aider.chat.history.md")
assert assemble(elsewhere).conversations[0].external_id != aider_conv.external_id

as_given = Bundle.of(AIDER, history, history.read_bytes(), tz=ny)  # "proj/.aider.chat.history.md"
resolved = open_file(AIDER, history, tz=ny)  # identity_path is the resolved absolute path
assert assemble(as_given).conversations[0].external_id != assemble(resolved).conversations[0].external_id
```

**10. Conversation bounds keep the source's spelling.** `started_at` and
`ended_at` default to the event timestamps naming the earliest and latest
instants, each as the source wrote it, offset included. 0.1.0 took the string
`min` and `max`, which differ when a source mixes offsets or precision (NOW-7;
whether real logs do is unmeasured). Convert before you compare bounds across
conversations.

```python runnable
mixed = Bundle.of(CLAUDE, "projects/p/s2.jsonl",
                  line(type="user", sessionId="s2", uuid="m1", timestamp="2026-12-07T10:00:00+02:00",
                       message={"role": "user", "content": "first, at 08:00Z"})
                  + line(type="user", sessionId="s2", uuid="m2", timestamp="2026-12-07T09:00:00Z",
                         message={"role": "user", "content": "second"}))
bounds = assemble(mixed).conversations[0]
assert (bounds.started_at, bounds.ended_at) == ("2026-12-07T10:00:00+02:00", "2026-12-07T09:00:00Z")
```

## Testing an integration

- **Build bundles from bytes.** `Bundle.of(HARNESS, path, data)` needs no
  filesystem, so you can property-test your fold over it. Pass `tz` and
  `identity_path` for Aider.
- **Fuzz for totality.** Feed `split_lines` of arbitrary bytes, with random
  tombstones, through your pipeline. Expect `AssemblyError` for wholly undated
  input. The library's own fuzz allows exactly that.
- **Live equals snapshot.** Drive your derived state through a `Follower` while
  you append complete lines and partial lines, truncate, and atomically replace
  the file. Compare it with state built from `records(open_file(...))`, minus
  `At.part == "end"` records. `FollowerStateMachine` is the library's version. Assert that a reset retracts.

```python runnable
def unit_records(items):
    return [(at, rec) for at, rec, _raw in items if at.part == "unit"]


assert unit_records(Follower(CLAUDE, live).poll()[0]) == unit_records(records(open_file(CLAUDE, live)))
```

- **Stay hermetic.** Pass roots to `discover`. Set `$COPILOT_HOME` before
  importing the Copilot decoder. Set or clear `$XDG_DATA_HOME` and
  `$OPENCODE_DB` (pitfall 2). Name zones explicitly.
- **Pin versions.** Key cached output on `(cache_key, your fold version)`.
  `cache_key` changes when `Harness.version` or `IR_VERSION` does.
- **Goldens.** The 48 cases under `tests/fixtures/adapters/` are siftd's, copied
  unchanged. They are in the repository, not in the
  wheel (`pyproject.toml` builds `src/harnesslog` only).

## Not here

Capture, change detection, tailing renamed files, non-agent records, wider
secret patterns, extractor versions, display and async I/O belong to other tools.
See the [non-goals](../ROADMAP.md#non-goals-reaffirmed).
