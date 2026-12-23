# Guide

How to decode, tail, key, and cache coding-agent logs with `harnesslog`. Every
`python runnable` sample runs in order, in one namespace, in an empty directory
(`tests/test_docs.py`). [DESIGN.md](../DESIGN.md) states the rules, and
[api.md](api.md) lists every name and what it raises.

## Decode bytes you already hold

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

`records()` yields `(At, Record, Line | None)` in decode order. `assemble()` places
them into a tree ([placement rules](../DESIGN.md#assembly-placement-rules)) and
returns the ledger and the path's session key.

## Read sources from disk

`discover` walks a harness's roots and keeps what the harness claims. `open_file`
reads one source, its declared side inputs and its facts.

```python runnable
from pathlib import Path

from harnesslog import cache_key, discover, inputs, open_file

path = Path("projects/-work-proj/s1.jsonl")
path.parent.mkdir(parents=True)
path.write_bytes(log)
assert list(discover(CLAUDE, ["projects"])) == [path]  # pass roots explicitly

snap = open_file(CLAUDE, path)
assert snap.lines == bundle.lines and snap.held == b""
assert [role for role, _sha, _size in inputs(snap)] == ["primary", "side:meta"]  # meta.json absent: None

# The held tail is outside the key, but inside the ledger.
assert cache_key(snap) == cache_key(bundle)
assert assemble(snap).ledger.lines != assemble(bundle).ledger.lines
```

Key stored output on `cache_key(bundle)` plus your own fold's version. The held
tail is outside the key ([DESIGN.md](../DESIGN.md#caching-and-versioning)).

## Key what you store by address

In a format with one unit per line, name a stored record by `(At.offset, At.i)`
or `(At.line, At.i)`. `At.unit` shifts when an earlier line is erased. Aider can
start two units on one line, so its keys also need `At.unit`
([Addressing](../DESIGN.md#addressing)). The raw `Line` comes with each record,
so a field the decoder does not project is one `json.loads` away.

```python runnable
keys = [(at.offset, at.i) for at, _rec, _raw in records(snap) if at.part == "unit"]
assert len(keys) == len(set(keys))
cwd = {json.loads(raw.data).get("cwd") for _at, _rec, raw in records(snap) if raw is not None}
assert "/work/proj" in cwd
```

OpenCode, VS Code, and Pi Roam units have no line. Key them on the event's `external_id`.

## Account for every line and record

```python runnable
from harnesslog.records import Disposition

ledger = assemble(snap).ledger
assert ledger.records == ledger.disposed == 6
assert sum(n for kind, n in ledger.lines.items() if kind != "held") == len(snap.lines)
assert ledger.count(Disposition.EVENT) == 3 and not ledger.reasons  # prompt, response, tool call; nothing unplaced
```

Surface `lines["malformed"]`, `lines["unread"]`, and `reasons` for `UNKNOWN`,
`ORPHAN`, and `IGNORED`.

## Tail a live log and persist its position

You own the polling loop. Persist the `Cursor` in the same transaction as
whatever you derived from the records.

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
assert not any(type(rec).__name__ == "Session" for _, rec, _ in new)  # no finish() while live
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
batch. Resuming from a `Cursor` re-reads the whole file
([live tailing](../DESIGN.md#live-tailing)).

## Name the zone of a local-time format

Aider writes local wall time, and nothing reads the host's zone. Pass `tz`, store
`zone(tz)` beside the raw bytes, and rebuild it with `parse_zone`.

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

## Feed erased lines from your store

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

An erased call leaves its result as an `ORPHAN` with a reason.

## Redact before you store

```python runnable
from harnesslog import CREDENTIAL_BYTES

secret = "ghp_" + "a1B2c3D4e5F6g7H8i9J0"
raw = line(type="user", sessionId="s1", uuid="u9", timestamp="2026-12-07T10:00:03.000Z",
           message={"role": "user", "content": f"use {secret}"})
clean, count = CREDENTIAL_BYTES.subn(b"[redacted]", raw)
assert count == 1 and secret.encode() not in clean
```

Redacting before capture changes byte offsets ([DESIGN.md](../DESIGN.md#scope-and-redaction)).

## Handle errors

`DecodeError` is the base of the library's errors. OpenCode, VS Code, and Pi
Roam have no cache key and raise on `cache_key`. [api.md](api.md) lists what each call raises.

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

## Pass roots explicitly

`discover(h)` without roots reads the decoder module's own defaults, and
replacing `Harness.roots` changes nothing (NOW-6).

```python runnable
from harnesslog.decoders import HARNESSES

home = os.environ.get("HOME")
os.environ["HOME"] = str(Path("home").absolute())
try:
    Path("home/.claude/projects/p").mkdir(parents=True)
    Path("home/.claude/projects/p/s9.jsonl").write_bytes(log)
    moved = dataclasses.replace(CLAUDE, roots=("projects",))
    assert [p.name for p in discover(moved)] == ["s9.jsonl"]  # the module default under $HOME
finally:
    if home is None:
        del os.environ["HOME"]
    else:
        os.environ["HOME"] = home
```

## Expect a SQLite read to create files

Opening a WAL-mode database read-only creates its `-wal` and `-shm` files when
they are absent. `OPENCODE.claims` opens every file not named `opencode.db`, so
it does the same to any WAL-mode SQLite file it checks. Read a copy in a
writable directory ([DESIGN.md](../DESIGN.md#local-invariants)). Pi Roam's
sessions are WAL-mode databases too, but its reader creates no file and takes no
lock, so you can read a session while it runs.

```python runnable
import sqlite3

store = Path("notes.sqlite")
db = sqlite3.connect(store)
db.execute("PRAGMA journal_mode=WAL")
db.execute("CREATE TABLE t (x)")
db.commit()
db.close()
assert not OPENCODE.claims(store)
assert sorted(p.name for p in Path().glob("notes.sqlite*")) == ["notes.sqlite", "notes.sqlite-shm", "notes.sqlite-wal"]
```

## Pin `identity_path` for Aider

Aider conversation ids digest `identity_path`. Pin it, or a moved project gets
new ids ([DESIGN.md](../DESIGN.md#local-invariants)).

```python runnable
elsewhere = Bundle.of(AIDER, history, history.read_bytes(), tz=ny,
                      identity_path="/mnt/backup/proj/.aider.chat.history.md")
assert assemble(elsewhere).conversations[0].external_id != aider_conv.external_id
```

## Import record types from the submodule

The package exports the function `records`, which shadows the submodule
attribute (LATER-7).

```python runnable
import harnesslog.records as records_attr

assert callable(records_attr) and not hasattr(records_attr, "Session")
from harnesslog.records import Session  # noqa: E402

assert Session.__module__ == "harnesslog.records"
```

## Test an integration

- Build bundles with `Bundle.of(HARNESS, path, data)`, so tests need no filesystem.
- Fuzz `split_lines` of arbitrary bytes, with random tombstones, through your
  pipeline. Expect `AssemblyError` for wholly undated input.
- Compare state driven through a `Follower` with state built from
  `records(open_file(...))`, minus `At.part == "end"` records. The library's
  version is `FollowerStateMachine`.

```python runnable
def unit_records(items):
    return [(at, rec) for at, rec, _raw in items if at.part == "unit"]


assert unit_records(Follower(CLAUDE, live).poll()[0]) == unit_records(records(open_file(CLAUDE, live)))
```

- Pass roots to `discover`, or set or clear `$COPILOT_HOME`, `$XDG_DATA_HOME`
  and `$OPENCODE_DB`. Name zones explicitly.
- Key cached output on `(cache_key, your fold version)`.

## Add a format

Construct a `Harness` and pass it where a built-in one goes. See [Custom harnesses](../DESIGN.md#custom-harnesses).
