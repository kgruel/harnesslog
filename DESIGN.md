# Design

`harnesslog` separates reading bytes from decoding and assembling them:
`read -> decode -> assemble`.

1. The edge (`harnesslog.edge`) reads a source's bytes, its declared side inputs,
   and its extracted facts into an immutable `Bundle`.
2. A harness reader (`Harness.read(bundle)`) turns the bundle into
   `(Line | None, unit)` pairs. It yields `Malformed` for a unit it cannot parse.
3. A decoder (`Harness.decoder(bundle)`) maps each unit to canonical records
   (`harnesslog.records`), plus end-of-stream records from `finish()`. A
   `Malformed` unit and an empty result both become `Unknown`, so decoding is
   total.
4. The assembler (`Assembler`) folds the records into a tree
   (`Conversation -> Prompt -> Response -> ToolCall`) and a `Ledger`.

## Local invariants

- **The library writes no file of its own** and has no storage format. SQLite is
  the one exception. When you open a WAL-mode database read-only and its `-wal`
  and `-shm` files are absent, SQLite creates them and leaves them. This affects
  OpenCode, the Antigravity stores, and any SQLite file passed to
  `opencode.HARNESS.claims`, which opens every path not named `opencode.db`. The
  store's path is percent-encoded into the SQLite URI, so `#`, `?`, and `%` in it
  are literal. In a directory that is not writable, OpenCode's reader raises
  `AdapterParseError`, and Antigravity's `workspace` fact becomes `None` without
  an error (NOW-2). Pi Roam's journal does without SQLite's part in it: it reads
  the database file and its `-wal` as bytes, lays the committed frames over the
  database, and opens the result in memory. It takes no lock, so it never holds
  back the session's writer, and it needs memory for about twice the file.
- **Decoding reads only its bundle.** A `Bundle` holds the source's lines, the
  side inputs its harness declares, the facts it extracts, and a timezone.
  Everything outside the edge is a pure function of the `Bundle`.
- **A line exists when its newline is written.** Lines count from 1, keep their
  byte offset and raw bytes including the trailing `b"\n"`, and concatenate back
  to the source when none are erased. Bytes after the last newline are held
  (`Bundle.held`): never decoded, never counted malformed, counted once in the
  ledger. `open_file` and `Follower` share `split_lines`, so a snapshot and a
  live tail agree on which lines exist.
- **Every line and every record is accounted for.** Each line in `Bundle.lines`
  is counted once in `Ledger.lines` as `unit` (starts a unit), `malformed`,
  `erased`, `blank`, `continued` (inside a multi-line unit), or `unread` (no unit
  began at or before it, such as a file Aider does not claim). A non-empty
  `Bundle.held` adds 1 to `Ledger.lines["held"]`. Every unit yields at least one
  record, and each record gets one `Disposition`, so
  `Ledger.records == Ledger.disposed`.
- **Every record has an address.** `At` names the unit, its starting line and
  byte offset, the record's index within the unit, and the source's own unit id
  when the format states one. `records()` also yields the raw `Line`, so a
  consumer can read a field the decoder does not project.
- **Times stay as the source wrote them where it writes ISO 8601.** Claude Code,
  Codex CLI, Pi, Antigravity CLI, and Copilot CLI keep the source's digits
  (`CONVERTED_TIMES` in `tests/test_invariants.py` names the exceptions).
  Converting to instants is the consumer's job. Four formats arrive converted:
  Aider's local wall time becomes UTC using the bundle's zone, and the epoch
  milliseconds of OpenCode, VS Code, and Pi Roam become UTC ISO 8601. The assembler writes a tool
  call's `completed_at` in UTC. A format that writes local wall time
  (`Harness.local_time=True`, which is Aider) needs an explicit `tz`. Nothing
  reads the host's zone.
- **Conversation bounds are chosen by instant and keep the source's spelling.**
  `started_at` and `ended_at` default to the earliest and latest instants among
  event timestamps, each as written, offset included. A timestamp with no
  readable instant counts only when none has one. Convert before you compare
  bounds across conversations.
- **The session key comes from the path**, before a byte is read
  (`Harness.key`). A conversation's own stated id is kept as `external_id`:
  `<harness>::<session>`, or `<harness>::<session>::agent::<agent>` for a
  sub-agent. `Assembly.key_disagreements` lists conversations whose stated id
  differs from the path's key, such as a forked sub-agent whose opening records
  name another session. An agent of the key's own session agrees with it: a Pi
  Roam session holds its agents' conversations too. The path's key stays
  `Assembly.key`.
- **A malformed side store names no workspace.** VS Code's `workspace.json`, and
  Antigravity's `history.jsonl` and `conversation_summaries.db`, can hold invalid
  bytes or another JSON shape. The bad line or row costs itself, and the
  workspace is `None` or comes from the lines that still parse. Check for a
  missing workspace yourself if it matters.
- **`claims` is not a classifier.** A harness claims a path by its layout,
  wherever the root is, and Pi, whose layout says little outside its own folder,
  by the name of the file and the header in its first line. A source of each
  harness has one claimant in any folder, pinned by `tests/test_claims.py`.
  Claude Code claims every other `.jsonl`: its files have no name in common, and
  to know one by its content would take opening them all on each scan. So a claim
  of its own may be of a file that is no log. And a file that lies in the folder
  of another harness (a Codex rollout under `.pi/agent/sessions`) can have two
  claimants. Route by the root you discovered from, not by the first match in
  `HARNESSES`.
- **A live stream never names its conversation.** Claude Code, Codex CLI, Pi, and
  Copilot CLI state their `Session` in `finish()`, and a `Follower` never runs
  `finish()`. Copilot's usage receipts, Pi's lineage, and Claude's sub-agent
  sidecar and lineage records arrive there too. Name the session from
  `Follower.bundle.key` and read the sidecar from `Follower.bundle.side`.
- **Aider ids follow `identity_path`.** The id is
  `aider::<digest of identity_path>::<header time>`. Moving the project or
  reading it through another mount renames every conversation unless you pin
  `identity_path`. `open_file` defaults it to the resolved absolute path.
  `Bundle.of` has no default and digests `str(path)` as given, so a relative path
  names other conversations than `open_file` of the same file.

## Purity

`tests/test_purity.py` walks the AST of every module under `src/harnesslog/`:

- Calls that touch the filesystem, environment, clock, host timezone (including
  `astimezone()` and `fromtimestamp()` without a zone), subprocesses, or
  process-lifetime caches are forbidden outside the allowlist `EDGE`. New I/O
  outside `EDGE` fails, so does an `EDGE` function that no longer performs I/O,
  and so does an `EDGE` longer than its ceiling.
- Imports are pinned to the standard library and `harnesslog`.
- OpenCode (`opencode.db`) and VS Code (`chatSessions/*.json`, `*.jsonl`, and the
  workspace's `workspace.json`) stay in `EDGE` because their readers open their
  own sources (`Harness.lines` is `False`). Their decodes are not pure functions
  of `Bundle`, and `cache_key` raises `NotCacheable` for them. Their bundles hold
  only a path, and a `Follower` cannot follow them.
- A database may come from somebody else, and its schema is a program that runs
  when it is read. OpenCode's reader takes rows of stored tables only, and ends
  when it has taken more steps or bytes than the size of the files accounts for.
- Discovery (`discover`) and fact extraction (`facts`) also live at the edge.
  So do two `claims`: OpenCode's opens a file not named `opencode.db`, and Pi's
  reads the first line, 64 KiB of it at most, of a file that is named
  `<time>_<id>.jsonl` and is not under `.pi/agent/sessions`. Claude Code's asks
  Pi's. Every other `claims` reads only the path.
- `discover(h)` with no roots reads each decoder module's own
  `DEFAULT_LOCATIONS`. Nothing in `src/` reads `Harness.roots` (NOW-6). Copilot
  CLI's `discover` reads `$COPILOT_HOME`, OpenCode's reads `$XDG_DATA_HOME`
  and `$OPENCODE_DB`, and Pi Roam's reads `$XDG_DATA_HOME`, on each call.

## Addressing

`Line(n, offset, data)` has no external dependencies, so any line-oriented
capture store converts to and from it without loss. A live line has `n >= 1`, a
starting `offset`, and `data` that includes its `b"\n"`. An erased line has
`data is None` and may have `offset is None`. Readers skip it, `Ledger.lines`
counts it as `"erased"`, and surviving lines keep their `n` and `offset`.

`At(part, unit, line, offset, i, native)` addresses each record:

- `part` is `"unit"` for unit records and `"end"` for `finish()` records.
- `unit` is a 0-based decode-order ordinal, `None` for `"end"`. It shifts when an
  earlier line is erased, so durable keys use `(At.line, At.i)` or
  `(At.offset, At.i)`.
- `line` and `offset` are the unit's first line and byte offset. They are `None`
  for `lines=False` harnesses and `"end"` records.
- `i` is the record's 0-based index within its unit, or within `finish()`.
- `native` is the format's own id for the unit (`Harness.native`), if any.

With one unit per line (`Harness.unit_per_line=True`), `(At.offset, At.i)`
uniquely names every unit record. Aider is the exception. It parses markdown as
text, where a lone `\r` is a line break inside one `b"\n"`-delimited `Line`, so
two units can share `At.line` and `At.offset` and differ in `At.unit`.

## Assembly placement rules

Decoders emit flat records (`Session`, `Meta`, `PromptRec`, `ResponseRec`,
`ToolCallRec`, `ToolResultRec`, `UsageRec`, `PatchRec`, `LineageRec`,
`SessionUsageRec`, `Ignored`, `Unknown`) and never build tree structure.
`Assembler` applies one set of rules:

- **Orphans.** A response, or a tool call without a response, that arrives before
  any prompt goes to `Conversation.preamble`.
- **Containers.** A tool call with no response since the latest prompt gets an
  empty response container, counted in `Ledger.synthesized`.
- **Merge.** Prompts or responses that share a `key` within one turn merge:
  content appends, the usage snapshot is replaced, the first id and timestamp
  stay, and absorbed ids go to `merged_external_ids`. A response key seen in an
  earlier turn opens a new response after an intervening prompt.
- **Pairing.** A `ToolResultRec` patches the earliest open `ToolCall` with the
  same `call_id`. A result that arrives first waits for its call, and becomes
  `ORPHAN` at stream end if none appears. Duplicate `call_id` calls get distinct
  `<id>:<rank>` ids and `call_occurrence` attributes. A call keeps its start
  timestamp, and the result's timestamp is stored as `completed_at`.
- **Usage.** `ResponseRec.usage` is a snapshot and replaces on merge. `UsageRec`
  is an increment and sums. A `parent_key` or `target_key` never redirects to
  another response, and becomes `ORPHAN` if its target never appears.
- **Timestamps.** Undated prompts and responses inherit the nearest earlier
  timestamp, or the nearest later one if none precedes them. Undated tool calls
  stay `None`.
- **Identity and lineage.** `Session` records open or name conversations, with
  `Harness.default_session` as the fallback. A conversation keeps at most one
  parent per lineage relation (`subagent`, `fork`, `resume`, `branch`). A second
  link for the same relation is `IGNORED`, and so is one that names the
  conversation itself. The parent is an id as the source spells it. Nothing looks
  it up, so it may name a session whose log is absent. Events are numbered from 0 in arrival
  order (`sequence`). Tree nodes carry no `At` (NEXT-3).

## Caching and versioning

Re-decoding scales with bytes, and agent logs can reach tens of megabytes, so a
consumer may cache assembled output against three values:

- `IR_VERSION` (currently `1`): bumped when the record or tree types change in
  shape or meaning.
- `Harness.version` (per format): bumped when a format's decoded
  output changes. `tests/test_invariants.py` pins each format's
  `(version, golden digest)` pair and compares the pins with those at the last
  release tag before HEAD. A changed digest needs a greater version, and a
  version never goes down. Output the goldens do not exercise is not pinned, so
  the claim is only that golden output cannot change between releases without a
  bump.
- `cache_key(bundle)`: a SHA-256 hex digest. Equal keys give equal
  `assemble(bundle).conversations` and an equal ledger except
  `Ledger.lines["held"]`, because the held tail is not an input. No test checks
  that implication. Tests pin only that the key changes with each input it names
  and ignores the held tail. Across library versions the claim rests on the
  version bump.

The preimage is compact, sorted-key UTF-8 JSON:

```json
{
  "label": "decode-cache-key",
  "v": 1,
  "ir": 1,
  "harness": "claude_code",
  "harness_version": 1,
  "inputs": [["primary", "<sha256>", 1234]],
  "path": "...",
  "identity_path": null,
  "key": ["claude_code", "<sid>", null],
  "tz": null
}
```

- `inputs` is the list `inputs(bundle)` returns, as `(role, sha256, size)`:
  - `primary`: the live decoded lines, excluding `Bundle.held` and erased lines.
  - `erased`: present when any line has `data is None`. It hashes the canonical
    JSON list of erased line numbers, and its size is their count. An erased
    bundle never collides with a shorter file or with blank lines.
  - `side:<role>`: each role the harness declares and any other role the bundle
    holds, with a `None` hash when absent. A directory hashes its sorted
    `[name, sha256, size]` listing.
  - `fact:<name>`: the canonical JSON of each extracted fact.
- `tz` is `zone(bundle.tz)`, inverted by `parse_zone`: `["iana", key]` for
  `ZoneInfo`, or `["offset", microseconds]` for `datetime.timezone`. A bare zone
  name is ambiguous and never used. Other `tzinfo` classes, and a local-time
  bundle without a zone, raise `ValueError`. IANA zones are keyed by name, not by
  the host's tzdata version.
- `lines=False` harnesses raise `NotCacheable`. A change to the preimage bumps
  `v`.

## Journals

A database changes in its middle, so a copy of it an hour later is a whole copy
more. `Harness.journal` turns such a source into lines that only grow at the end,
and Pi Roam's is the first. `journal(path, so_far)` compares the rows with the
lines so far and gives one line for each row that is new or says something else,
then one line that names them:

```
{"row":"entries/7","conversation":1,"record":{…}}
{"captured":[["entries/7","5f0c9a…"],["documents/3.9",null]],"left_out":{…}}
```

- **The last line of a row is what it says now.** The reader puts the rows in the
  order of their conversations. Lines that a later one replaces, and the
  `captured` lines, are `IGNORED` as `superseded` and `captured`.
- **It decodes as the database does**, after any commits and captures between
  them: the same records, but for those two kinds (`tests/test_pi_roam.py`).
- **Nothing new adds nothing.** `left_out` counts what a journal does not have. It
  goes with other news and is none itself.
- **A row that is gone is said to be**, by its name with `null`. Its lines stay, and
  are no longer decoded. Pi Roam deletes no record itself, but a file can be put
  back from a backup.
- **Erasure keeps the names.** `conversation_lines` gives the lines to blank for a
  conversation: those between its `Session` and the next, but for the `Session`'s
  own. That one and the `captured` lines hold ids and sums, no text. What was
  erased is then known, and is written again only when its row changes.
  `said_again` finds it in another journal of the session. If the last line of
  a row is erased, an older line of it does not come back in its place.
- **A record is kept as its own text**, so a later version can read more of it.

A capture reads the whole source and the whole journal. Only what is kept, and
what is sent elsewhere, grows with what changed.

## Live tailing

`Follower` tails any format with `Harness.lines` and `Harness.unit_per_line`.
That excludes Aider, OpenCode, VS Code, and Pi Roam. To follow a Pi Roam
session, `open_file` it again when its files change.

- **Caller-owned polling.** `poll() -> (records, reset)` is non-blocking. It opens
  the file before `os.fstat`, so `(st_dev, st_ino)` and size describe the opened
  file without a race.
- **Resets.** A replaced file, a file truncated below the consumed offset, or a
  changed side input or fact restarts decoding from the start. `reset` is `True`
  only if a line was read before, since nothing was emitted to retract
  otherwise. Replacement or truncation also resets `since` to `1`, because old
  line numbers do not name lines of the new file. On `reset`, drop
  everything earlier returned for that path, then apply the new batch.
- **Disappearance.** When a seen file disappears, `poll()` returns `([], False)`
  and `Follower.deleted` is `True` until a file reappears. The reappearance is a
  replacement reset.
- **Resume.** `since`, `from_end=True`, and `cursor=` are mutually exclusive.
  `from_end=True` decodes the existing complete lines once, in the constructor,
  and sets `since` to the next line. A saved
  `Cursor(device, inode, offset, next_line, next_unit)` replays lines
  `1..next_line - 1` silently to seed decoder state, emits from `next_line`, and
  resets to line 1 if the file changed incarnation or shrank. The replay reads
  the whole file (LATER-6).
- **Stream versus snapshot.** A live `Follower` agrees with
  `records(open_file(...))` except that `finish()` records are omitted while the
  stream is open, and Antigravity steps written out of order across polls keep
  arrival order.
- **Inode identity.** Any inode change is a replacement. A sync tool that renames
  a copy over the file on every run resets every time, even with an unchanged
  prefix (NON-2). Agent harnesses append in place.
- **`SideCache`.** A caller-owned memo for shared side stores, such as
  Antigravity's root `history.jsonl` and `conversation_summaries.db`. An entry
  stays valid while `(inode, size, mtime_ns)` of the main file and of every
  companion file in `also` is unchanged. The caller decides its lifetime and
  uses one per thread.

For formats that cannot be tailed by line, `decoders.vscode.read_lenient` reads an
in-progress VS Code patch log without failing on a torn trailing patch, and
`decoders.opencode.change_paths` names the database and its `-wal` file to watch.
A Pi Roam session has the same two files.

## Custom harnesses

`harnesslog.decoders.HARNESSES` is a plain tuple, not a registry. To add a format,
construct a `Harness` and pass it to `open_file`, `records`, `assemble`, or
`Follower`. Bump its `version` whenever decoded output changes, because cache
keys trust it.

```python
from collections.abc import Iterable, Iterator
from pathlib import Path, PurePath

from harnesslog import Bundle, Harness, SessionKey, assemble
from harnesslog.assembly import read_jsonl
from harnesslog.records import PromptRec, Record, ResponseRec, Session, Unknown
from harnesslog.tree import ContentBlock, HarnessInfo


class MyDecoder:
    def decode(self, unit: dict) -> list[Record]:
        role = unit.get("role")
        text = unit.get("text")
        if role == "user" and isinstance(text, str):
            return [PromptRec(at=unit.get("ts"), content=[ContentBlock("text", {"text": text})])]
        if role == "assistant" and isinstance(text, str):
            return [ResponseRec(at=unit.get("ts"), content=[ContentBlock("text", {"text": text})])]
        return [Unknown(reason=f"role:{role}")]


def _key(path: PurePath) -> SessionKey | None:
    return SessionKey("my_agent", path.stem) if path.suffix == ".jsonl" else None


def _discover(roots: Iterable[str | Path] | None) -> Iterator[Path]:
    for root in roots or ("~/.my_agent/sessions",):
        base = Path(root).expanduser()
        if base.is_dir():
            yield from sorted(base.rglob("*.jsonl"))


MY_HARNESS = Harness(
    name="my_agent",
    info=HarnessInfo(name="my_agent", source="my_agent", log_format="jsonl"),
    version=1,
    roots=("~/.my_agent/sessions",),
    read=read_jsonl,
    decoder=lambda _bundle: MyDecoder(),
    key=_key,
    discover=_discover,
    claims=lambda p: p.suffix == ".jsonl",
    default_session=lambda b: Session(external_id=f"my_agent::{b.path.stem}"),
)

bundle = Bundle.of(MY_HARNESS, "demo.jsonl", b'{"role":"user","text":"hi","ts":"2026-01-01T00:00:00Z"}\n')
assembly = assemble(bundle)
```

Optional `Harness` fields:

- `side_inputs(path)`: companion files or directories, by role name.
- `facts(path, cache)` and `fact_sources(path)`: values from shared external
  stores through `SideCache`, and the paths a `Follower` watches for invalidation.
- `native(unit)`: the source's own unit id, for `At.native`.
- `tool_aliases`: format-specific tool names to canonical names. The library does
  not apply it.
- Flags: `lines=True`, `unit_per_line=True`, `local_time=False`,
  `container=False`, `journal=None`.

## Scope and redaction

Out of scope: on-disk storage, OTel and OTLP export, web and HTML exports,
display projections (summaries, titles, meters), cost tables, PID-to-log
discovery, and async I/O.

The library never decides when to redact, with one exception. The `git_remote`
attribute is an address made to be shown, so a name, password or query in it is
left out, and an address that cannot be cleared that way is not given. The raw
line still holds what the log says. `git_address` is that rule, for a caller that
asks git itself. The library exports `CREDENTIAL` and
`CREDENTIAL_BYTES`, compiled patterns for eight token prefixes. Redacting before
capture changes byte offsets, so addresses name the redacted bytes. A wider
policy belongs to the application (NON-5).

## Development

```bash
./dev setup     # uv sync
./dev lint      # ty + ruff --fix
./dev test      # pytest, including Hypothesis suites
./dev spec      # Follower protocol specs in specs/ (needs spock)
./dev check     # lint without edits + test + specs; CI runs it on each Python
./dev parity    # against the adapters the decoders were lifted from
```

`./dev parity` needs two environment variables, which `scripts/parity.sh`
names. Neither CI nor `./dev check` runs it: its tests skip unless those
variables are set. 48 of the golden cases under `tests/fixtures/adapters/` are copied from
the adapters the decoders were lifted from, unchanged but for the branch and the git remote that
Codex CLI's cases are now expected to give. Pi Roam's four are recorded by
`tests/fixtures/pi_roam/make.sh`, with an installed Pi Roam's own code. They are in the repository, not in
the wheel, which builds `src/harnesslog` only.
