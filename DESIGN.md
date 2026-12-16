# Design

`harnesslog` separates reading bytes from decoding and assembling them. The
pipeline is `read -> decode -> assemble`:

1. **The edge** (`harnesslog.edge`) reads a source's bytes, any declared side
   inputs, and any extracted facts into an immutable `Bundle`.
2. **A harness reader** (`Harness.read(bundle)`) turns the bundle into
   `(Line | None, unit)` pairs, yielding `Malformed` for any unit it cannot
   parse.
3. **A decoder** (`Harness.decoder(bundle)`) maps each unit to zero or more
   canonical records (`harnesslog.records`), plus optional end-of-stream records
   from `finish()`. Empty returns become `Unknown`, making decoding total by
   construction.
4. **The assembler** (`harnesslog.assembly.Assembler`) folds the record stream
   into a session tree (`harnesslog.tree`: `Conversation -> Prompt -> Response
   -> ToolCall`) and a `Ledger` accounting for every line, unit, record
   disposition, and input.

The library has no storage format and writes no file of its own. SQLite is the
one exception: opening a WAL-mode database read-only (OpenCode's `opencode.db`,
Antigravity's stores, any SQLite file `opencode.HARNESS.claims` inspects)
creates its `-wal` and `-shm` files when absent, and leaves them
([ROADMAP.md](ROADMAP.md#now) NOW-2). The store's path is percent-encoded into
the SQLite URI, so `#`, `?` and `%` in it name that path (NOW-1).

## Local invariants

- **Decoding reads only its bundle.** A `Bundle` holds the source's lines, the
  side inputs its harness declares (raw bytes or directory maps), the facts it
  extracts, and a timezone. Everything outside the edge is a pure function of
  its `Bundle`.
- **A line exists when its newline is written.** Lines are numbered from 1, keep
  their byte offset and their raw bytes including the trailing `b"\n"`, and
  concatenate back to the source when none are erased. An erased line is a
  tombstone with `data=None` (`offset` may also be `None`): readers skip it
  while surviving lines keep their original numbers and byte offsets. Bytes
  after the last newline are *held* (`Bundle.held`): never decoded, never
  counted as malformed, and counted once in the ledger. `open_file` and
  `Follower` share `split_lines`, so a snapshot read and a live tail agree on
  which lines exist.
- **Every line and every record is accounted for.** Each line in `Bundle.lines`
  is counted once in `Ledger.lines` under `unit` (starts a unit), `malformed`,
  `erased`, `blank`, `continued` (inside a multi-line unit), or `unread` (no
  unit began at or before it, e.g. a file Aider does not claim as a history
  file). A non-empty `Bundle.held` increments `Ledger.lines["held"]` by 1. Every
  unit yields at least one record (`Unknown` when malformed or unrecognized),
  and each record receives exactly one `Disposition` (`Ledger.dispositions`), so
  `Ledger.records == Ledger.disposed`.
- **Every record has an address.** `At` identifies the unit, its starting line
  and byte offset, the record's index within the unit, and the source's own unit
  id when the format states one. `records()` also yields the raw `Line`, so a
  consumer can inspect fields a decoder does not project.
- **Times are the source's where the source writes ISO 8601.** Records from
  Claude Code, Codex CLI, Pi, Antigravity CLI and Copilot CLI keep the source's
  timestamp digits (`CONVERTED_TIMES` in `tests/test_invariants.py` names the
  exceptions). Converting them to canonical instants is the consumer's job.
  Three formats arrive converted: Aider's local wall time becomes UTC with the
  bundle's zone, and OpenCode's and VS Code's epoch milliseconds become UTC
  ISO 8601. The assembler writes a tool call's `completed_at` attribute in UTC.
  A format that writes local wall time (`Harness.local_time=True`, i.e. Aider)
  needs an explicit timezone (`tz`). Nothing reads the host's zone. A
  conversation's default `started_at` and `ended_at` are the event timestamps
  naming its earliest and latest instants, kept as the source wrote them. A
  timestamp with no readable instant counts only when none has one (NOW-7).
- **The session key comes from the path**, before a byte is read
  (`Harness.key`). Content-stated conversation ids are preserved as each
  conversation's `external_id` (`<harness>::<session>`, or
  `<harness>::<session>::agent::<agent>` for sub-agents).
  `Assembly.key_disagreements` lists conversations whose stated id disagrees
  with the path's key (for example, a forked sub-agent whose opening records
  name another session); the path's key stays `Assembly.key`.

## Purity

`tests/test_purity.py` enforces the purity boundary statically by walking the
AST of every module under `src/harnesslog/`:

- Calls that touch the filesystem, environment, clock, host timezone (including
  `astimezone()` / `astimezone(None)` and `fromtimestamp()` without an explicit
  zone), subprocesses, or process-lifetime caches (`@functools.cache`,
  `@lru_cache`) are forbidden everywhere outside a shrink-only allowlist
  (`EDGE`).
- Any new I/O outside `EDGE` fails tests; any function listed in `EDGE` that no
  longer performs I/O also fails until removed from the list.
- Imports across `src/harnesslog/` are pinned to the Python standard library and
  `harnesslog` itself.
- Two stated format exceptions remain in `EDGE` because their readers open their
  own sources (`Harness.lines` is `False`): OpenCode (`opencode.db`, SQLite WAL
  mode) and VS Code (`chatSessions/*.json` and `*.jsonl`, plus the workspace's
  `workspace.json`). Their decodes are not pure functions of `Bundle` and raise
  `NotCacheable` from `cache_key()`.
- Discovery (`discover`), path claiming (`claims`), and fact extraction
  (`facts`, e.g. reading Antigravity's shared root stores through a caller-owned
  `SideCache`) also live at the edge.

## Addressing

`Line` is a standalone value `(n, offset, data)` with no external dependencies,
so any line-oriented capture store converts to and from it without loss:

- Live line: `n >= 1`, `offset` is the starting byte offset, `data` includes the
  terminating `b"\n"`.
- Erased line: `data is None` (`offset` may also be `None`). Readers skip it;
  `Ledger.lines` counts it under `"erased"`; surviving lines retain their
  original `n` and `offset`.

`At(part, unit, line, offset, i, native)` addresses each yielded record:

- `part` is `"unit"` for records from a unit and `"end"` for records produced by
  `decoder.finish()`.
- `unit` is a 0-based decode-order ordinal (`None` for `"end"`). Because it
  shifts when an earlier line is erased, durable external keys should use
  `(At.line, At.i)` or `(At.offset, At.i)`.
- `line` and `offset` are the unit's first line number and byte offset (`None`
  for `lines=False` harnesses and `"end"` records).
- `i` is the record's 0-based index within its unit (or within `finish()`).
- `native` is the format's own id for the unit (`Harness.native`), if any.

In any format with one unit per line (`Harness.unit_per_line=True`),
`(At.offset, At.i)` uniquely names every unit record. One built-in format can
start two units on the same byte line: Aider parses markdown as text, where a
lone `\r` acts as a text line break inside one `b"\n"`-delimited `Line`. Both
units carry that line's `At.line` and `At.offset` and differ in `At.unit`.

## Assembly placement rules

Decoders emit flat canonical records (`Session`, `Meta`, `PromptRec`,
`ResponseRec`, `ToolCallRec`, `ToolResultRec`, `UsageRec`, `PatchRec`,
`LineageRec`, `SessionUsageRec`, `Ignored`, `Unknown`) and never construct tree
structure directly. `Assembler` applies one uniform set of placement rules:

- **Orphans:** a response (or tool call without a response) arriving before any
  prompt goes to `Conversation.preamble` rather than being dropped or attached
  to a synthetic prompt.
- **Containers:** a tool call with no response since the latest prompt gets an
  empty response container, counted in `Ledger.synthesized`.
- **Merge:** prompts or responses sharing a `key` within the same turn merge
  (content appended, usage snapshot replaced, first id and timestamp kept,
  absorbed ids recorded in `merged_external_ids`). A response key seen in an
  earlier turn opens a new response after an intervening prompt.
- **Pairing:** a `ToolResultRec` patches the earliest open `ToolCall` matching
  `call_id`; results arriving before their call wait until the call appears or
  become `ORPHAN` at stream end. Duplicate `call_id` calls receive distinct
  `<id>:<rank>` ids with `call_occurrence` attributes. A call keeps its start
  timestamp; the result timestamp is stored as `completed_at`.
- **Usage:** `ResponseRec.usage` is a snapshot (replaces on merge); `UsageRec`
  is an increment (sums). Explicit `parent_key` / `target_key` references never
  redirect to another response and become `ORPHAN` if their target never
  appears.
- **Timestamps:** every record's timestamp is timeline evidence. Undated prompts
  and responses inherit the nearest earlier timestamp (or nearest later one if
  none precedes them); undated tool calls stay `None`.
- **Identity and lineage:** `Session` records open or name conversations (with
  `Harness.default_session` as fallback). A conversation keeps at most one
  parent per lineage relation (`subagent`, `fork`, `resume`, `branch`); a second
  link for the same relation is `IGNORED`. Every event is numbered from 0 in
  arrival order (`sequence`).

## Caching and versioning

Because re-decoding scales with bytes rather than session count (individual
agent logs can reach tens of megabytes), consumers may cache assembled output
against three values:

- `IR_VERSION` (currently `1`): bumped when the record or tree types change in
  shape or meaning.
- `Harness.version` (currently `2` per format): bumped when a format's decoded
  output changes. `tests/test_invariants.py` pins each format's
  `(version, golden digest)` pair, so a change to golden output fails until the
  pin is edited. It also compares the pins with those at the last release tag
  before HEAD (at a release commit, the tag before HEAD's own): a changed digest
  needs a greater version, and a version never goes down.
  Output the goldens do not exercise is not pinned, so the claim is that golden
  output cannot change between releases without a bump
  ([ROADMAP.md](ROADMAP.md#now) NOW-5).
- `cache_key(bundle)`: a SHA-256 hex digest. Equal keys give equal
  `assemble(bundle).conversations` and an equal ledger except
  `Ledger.lines["held"]`. The held tail is not an input, so a bundle with and
  without an unterminated tail share a key. Across library versions this rests
  on the version bump above.

The `cache_key` preimage is compact, sorted-key UTF-8 JSON:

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

- `inputs` is the list returned by `inputs(bundle)` as `(role, sha256, size)`:
  - `primary`: SHA-256 and byte length of live decoded lines (excluding
    `Bundle.held` and erased lines).
  - `erased`: present when any line has `data is None`; carries the SHA-256 of
    the canonical JSON list of erased line numbers and their count, preventing
    collisions with shorter files or genuine blank lines.
  - `side:<role>`: each declared or present side input (`None` hash when absent;
    for a directory, SHA-256 of its sorted `[name, sha256, size]` listing).
  - `fact:<name>`: SHA-256 and byte length of each extracted fact's canonical
    JSON.
- `tz` is encoded by `zone(bundle.tz)` and inverted by `parse_zone(value)`:
  `["iana", key]` for `zoneinfo.ZoneInfo`, or `["offset", microseconds]` for
  `datetime.timezone` (never a bare timezone name, which is ambiguous). Other
  `tzinfo` subclasses and local-time bundles without a zone raise `ValueError`.
  Note that IANA zones are keyed by zone name, not by the host's tzdata version.
- `lines=False` harnesses (OpenCode, VS Code) raise `NotCacheable`. A rule
  change to the preimage bumps `v`.

## Live tailing (`Follower`, `Cursor`, `SideCache`)

`Follower` tails any format with `Harness.lines=True` and
`Harness.unit_per_line=True` (excluding Aider, OpenCode, and VS Code):

- **Caller-owned polling:** `poll() -> (records, reset)` is non-blocking and
  opens the file before `os.fstat` to inspect `(st_dev, st_ino)` and byte size
  without TOCTOU races.
- **Resets and disappearance:** if the file is replaced, truncated below the
  consumed offset, or any declared side input or extracted fact changes, the
  follower restarts decoding from the beginning. `reset` is `True` only if at
  least one line was previously read (nothing is retracted before output has
  been emitted). On replacement or truncation, `since` resets to `1` because
  line numbers from the old file do not name lines of the new one. If a
  previously seen file disappears, `poll()` returns `([], False)` and
  `Follower.deleted` becomes `True` until a file reappears (triggering a
  replacement reset).
- **Resuming with `Cursor`:** `since`, `from_end=True`, and `cursor=...` are
  mutually exclusive attach modes. Passing a saved
  `Cursor(device, inode, offset, next_line, next_unit)` replays lines
  `1..next_line - 1` silently to seed decoder state, emits from `next_line`
  onward, and resets to line 1 if the file changed incarnation or shrank.
- **Stream vs snapshot differences:** a live `Follower` agrees with
  `records(open_file(...))` on every line except two stated cases: `finish()`
  records are omitted while the stream is still open, and Antigravity steps
  written out of step order across separate polls keep arrival order.
- **`SideCache`:** a caller-owned memo for shared side stores (such as
  Antigravity's root `history.jsonl` and `conversation_summaries.db`). Entries
  stay valid while `(inode, size, mtime_ns)` of the main file and every
  companion file in `also` (e.g. SQLite `-wal`) remain unchanged.

For formats that cannot be tailed line by line, `decoders.vscode.read_lenient`
reads an in-progress VS Code patch log without failing on a torn trailing patch,
and `decoders.opencode.change_paths` returns the database and its `-wal` path to
watch for changes.

## Custom harnesses

`harnesslog.decoders.HARNESSES` is a plain tuple, not a plugin registry. To add
a format, construct a `Harness` value and pass it to `open_file`, `records`,
`assemble`, or `Follower`:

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

Key optional fields on `Harness`:

- `side_inputs(path)`: declare companion files or directories by role name.
- `facts(path, cache)` and `fact_sources(path)`: extract values from shared
  external stores using `SideCache`, and list the paths `Follower` should watch
  for invalidation.
- `native(unit)`: return the source's own unit identifier for `At.native`.
- `tool_aliases`: map format-specific tool names to canonical tool names.
- Capability flags: `lines=True`, `unit_per_line=True`, `local_time=False`,
  `container=False`.

## Scope and redaction

Out of scope for `harnesslog`: on-disk storage, OTel/OTLP export, web/HTML
exports, display projections (summaries, titles, meters), cost or pricing tables,
PID-to-log discovery, and async I/O.

The library never decides when to redact log content, but exports `CREDENTIAL`
and `CREDENTIAL_BYTES` (compiled regular expressions matching common token
prefixes such as GitHub, GitLab, Slack, AWS, and Anthropic keys) for consumers
that redact before or after decoding:

```python
from harnesslog import CREDENTIAL

redacted, count = CREDENTIAL.subn("[redacted]", text)
```

## Development

```bash
./dev setup     # uv sync (Python 3.12+)
./dev lint      # ty + ruff
./dev test      # pytest (including Hypothesis property and stateful suites)
./dev spec      # formal Follower protocol checks in specs/ (optional; requires spock)
./dev check     # lint + test (+ specs when spock is installed)
```
