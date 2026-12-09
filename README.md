# harnesslog

Decoders for the session logs that coding agents write. Lines go in; addressed
records come out, then an assembled session tree and a ledger that accounts for
every line.

`harnesslog` is a **working name**. It appears in no on-disk format: the library
writes nothing, and the one value it defines for consumers to keep (the cache
key, below) does not contain it. Renaming the package changes imports only.

It is a lift of siftd's eight decoders, its assembler and its ledger, plus a
generic live tail, taken from siftd at commit `692be278` (see [Origin](#origin)).
Stdlib only, Python 3.12+, version 0.1.0, unpublished.

```python
from pathlib import Path
from harnesslog import Follower, assemble, open_file, records
from harnesslog.decoders.claude_code import HARNESS

path = Path("~/.claude/projects/-home-me-proj/0a1b.jsonl").expanduser()
bundle = open_file(HARNESS, path)
for at, record, line in records(bundle):      # every record, its address, and its raw line
    ...
assembly = assemble(bundle)                    # conversations, and a ledger of every line and record

tail = Follower(HARNESS, path)                 # a live tail; the caller owns the loop
new, reset = tail.poll()
```

## Formats

Eight formats, one module each under `harnesslog.decoders`, each defining a
`HARNESS` value. `harnesslog.decoders.HARNESSES` lists them. It is a tuple, not
a registry: to read another format, construct a `Harness`.

| Harness | Reads | Unit | Session key from the path |
|---|---|---|---|
| `claude_code` | `~/.claude/projects/**/*.jsonl`, and a sub-agent's `agent-<id>.meta.json` beside its log | one JSON line | `<session>`, or `<session>.<agent>` with parent `<session>` for `<session>/subagents/**/agent-<id>.jsonl` |
| `codex_cli` | `~/.codex/sessions/**/*.jsonl` | one JSON line | the UUID ending `rollout-<time>-<uuid>.jsonl` |
| `pi_agent` | `~/.pi/agent/sessions/**/*.jsonl` | one JSON line | the UUID after `<time>_` |
| `antigravity_cli` | `brain/<id>/.system_generated/logs/transcript_full.jsonl` (or `transcript.jsonl`); its `tasks/` logs; the root's `history.jsonl`, `conversation_summaries.db` and `conversations/<id>.db` | one step line, read in step order | `<id>` |
| `copilot_cli` | `~/.copilot/session-state/<id>/events.jsonl` | one JSON line | `<id>` |
| `aider` | `.aider.chat.history.md` | a markdown construct (spans lines) | none: one file holds many sessions |
| `opencode` | `opencode.db` (SQLite, WAL mode) | one row | none: one database holds many sessions |
| `vscode` | `chatSessions/*.json` and `*.jsonl` (a replay of patches), and the workspace's `workspace.json` | the session header, then one request | the file's stem |

The decoded shapes are siftd's: the record types in `harnesslog.records`, the
tree in `harnesslog.tree`, and the conversation ids (`claude_code::<session>`
and so on) are exactly what siftd stores today.

## Local invariants

- **Decoding reads only its bundle.** A `Bundle` holds the source's lines, the
  side inputs its harness declares (raw bytes), the facts it extracts, and a
  timezone. Only `harnesslog.edge` and the functions listed in
  `tests/test_purity.py` read a file, the environment or the clock; the list
  only shrinks. Two stated exceptions, lifted verbatim as note 05 requires:
  OpenCode's and VS Code's readers open their own source (`Harness.lines` is
  False for them), so their decode has no cache key.
- **A line exists when its newline is written.** Lines are numbered from 1, keep
  their byte offset and their bytes including the newline, and concatenate back
  to the source when none are erased. An erased line is a tombstone with
  `data=None` (`offset` may also be `None`): readers skip it while surviving
  lines keep their original numbers and byte offsets. Bytes after the last
  newline are *held*: not decoded, not malformed, counted once in the ledger.
  `open_file` and `Follower` agree on this, so a file and a live tail of it see
  the same lines.
- **Every line and every record is accounted for.** Each line is a unit's first
  line, malformed, erased, blank, inside a unit, or unread (no unit began at or
  before it: Aider reads nothing from a file not named as a history file), once
  each (`Ledger.lines`). Each unit yields at least one record (one it cannot
  decode is `Unknown`), and each record has exactly one disposition
  (`Ledger.dispositions`).
- **Every record has an address.** `At` names the unit (its ordinal), the line
  the unit starts in and that line's byte offset, the record's index within the
  unit, and the source's own id for the unit when the format states one.
  Because `At.unit` is a decode-order ordinal, it shifts when an earlier line is
  erased; durable keys should use `(At.line, At.i)` or `(At.offset, At.i)`.
  `records()` also yields the raw `Line`, so a consumer can read what the
  decoder ignores. In a format of one unit per line, `(offset, i)` names a
  record uniquely. A line starts two units in one case only: Aider's history is
  read as text, as siftd reads it, so a lone CR ends a line inside a line of
  bytes; both units carry that line's address and differ in `At.unit`.
- **Times are the source's.** A record keeps the source's timestamp digits;
  turning them into a canonical instant is the consumer's job. A format that
  writes local wall time (Aider) must be given its zone; nothing reads the host's.
- **The session key comes from the path**, before a byte is read
  (`Harness.key`). The ids the content states are kept as siftd keeps them
  (each conversation's `external_id`); `Assembly.key_disagreements` lists the
  ones that name another session, and the key stays the path's.

## On-disk formats

The library has no storage format and writes nothing. What it reads is listed
under [Formats](#formats). A consumer may keep three values:

- `IR_VERSION` (now 1): the record and tree types. Bumped when their shape or
  meaning changes.
- `Harness.version` (now 1 for each format): bumped when that format's decoded
  output changes. `tests/test_invariants.py` pins each format's golden outputs
  next to its version, so one cannot change without the other.
- `cache_key(bundle)`: a sha256 hex string. Equal keys mean equal output of
  `assemble(bundle)`. Its preimage is compact, sorted-key JSON of
  `{"label": "decode-cache-key", "v": 1, "ir", "harness", "harness_version",
  "inputs", "path", "identity_path", "key", "tz"}`, where `inputs` is the
  ledger's `(role, sha256, size)` list (`primary` for the live decoded lines,
  not the held tail; `erased` when any line is erased, carrying the sha256 of
  the canonical JSON list of erased line numbers and their count; `side:<role>`
  for each side role the harness declares or the bundle holds, with a null hash
  when absent; `fact:<name>` for each fact), `key` is the path's session key,
  and `tz` is `zone(bundle.tz)`: `["iana", key]` for a `zoneinfo.ZoneInfo` or
  `["offset", microseconds]` for a `datetime.timezone` (its name is only a
  label), inverted by `parse_zone(value)`. Any other zone is refused, and so is
  a local-time bundle with no zone. OpenCode and VS Code raise `NotCacheable`. A
  change to the preimage's rule changes `v`. The key names a zone by its IANA
  key, not by the tzdata version that resolved it.

A bump of `Harness.version` or `IR_VERSION` invalidates every cached decode of
that harness, and the cost of re-decoding is bytes, not sessions: single Claude
Code and Codex logs reach tens of megabytes.

`Line` is this library's type: `(n, offset, data)`, numbered from 1, `data`
with its newline, `offset` in bytes, or `(n, None, None)` for an erased line.
It depends on no other library; a capture store whose lines have the same three
facts converts with no loss.

## Public API

```
records(bundle) -> Iterator[(At, Record, Line | None)]
assemble(bundle) -> Assembly(conversations, ledger, key); Assembly.key_disagreements
cache_key(bundle) -> str          inputs(bundle)          IR_VERSION
zone(tz) -> list | None           parse_zone(value) -> tzinfo | None
decode(units, decoder)            decode_units(units, decoder, *, start)
Bundle(harness, path, lines, held, side, facts, tz, identity_path);  Bundle.of(harness, path, data, ...)
Harness(name, info, version, roots, read, decoder, key, discover, claims, ...)
SessionKey(harness, sid, parent)  Line(n, offset, data)  At(part, unit, line, offset, i, native)  split_lines(data)
open_file(harness, path, *, tz, cache, identity_path)    read_side(harness, path)    read_facts(harness, path, cache)
discover(harness, roots)          SideCache               Cursor(device, inode, offset, next_line, next_unit)
Follower(harness, path, *, since, from_end, cursor, tz, cache)  # .poll(), .bundle, .cursor, .deleted
CREDENTIAL, CREDENTIAL_BYTES      Ledger, Assembler       harnesslog.records, harnesslog.tree
DecodeError, the base of AdapterParseError (a source that cannot be read), AssemblyError, NotCacheable
```

`HARNESS.read` yields `(line, unit)` pairs for `decode`. VS Code also has
`decoders.vscode.read_lenient`, the same pairs for a session still being
written (a torn patch is `Malformed`, not an error). OpenCode's
`decoders.opencode.change_paths` names the files whose change means its
database may have changed; `Harness.fact_sources` names only the files a
harness's facts are read from.

## Not in v0.1

From the design's list, still binding: an OTel/OTLP projection; web adapters;
decoder-state snapshots; a second Antigravity decoder over `steps`; pid-to-log
resolution; display (peek projection, summaries, tool hints, titles, the usage
meter); cost, pricing, model family; the old `siftd.db` decoder; loops name
builders or emit; lone-surrogate scrubbing; `git_remote` capture; an async API.
Also cut by the review: the snapshot shape for OpenCode and VS Code,
`FACTS_VERSION` and a frozen facts byte format, `REDACT_VERSION`,
`Harness.parent`. Not built: byte-prefix ignore rules (a decode-speed change,
not in note 05's list).

Kept although the design listed it as out: binary filtering (siftd's decoders
filter inline images; a verbatim lift keeps it) and `_fill_timestamps` (the
goldens depend on it).

## Origin

Lifted from siftd at commit `692be278`. "Verbatim" means copied, with imports
and the source type changed; each module's docstring says what else changed.

| harnesslog | siftd |
|---|---|
| `tree.py` | `domain/models.py` (its `Harness` is `HarnessInfo` here) |
| `records.py` | `adapters/records.py` |
| `assembly.py` | `adapters/assembly.py`; its driving section is rewritten (bundles, addresses, line accounting) |
| `decoders/claude_code.py` | `adapters/claude_code.py`, without the live-git branch fallback and peek enrichment; the sub-agent sidecar is a side input |
| `decoders/codex_cli.py` | `adapters/codex_cli.py` |
| `decoders/pi_agent.py` | `adapters/pi_agent.py`, without `_parse_records` |
| `decoders/antigravity_cli.py` | `adapters/antigravity_cli.py`; model and workspace are facts with a caller-owned cache; task logs are a side input |
| `decoders/aider.py` | `adapters/aider.py`; the zone and identity path come from the bundle; superseded ids and `peek_tail` stay in siftd |
| `decoders/opencode.py` | `adapters/opencode.py` |
| `decoders/vscode.py` | `adapters/vscode.py` |
| `decoders/copilot_cli.py`, `decoders/_copilot_accounting.py` | `adapters/copilot_cli.py`, `adapters/_copilot_accounting.py` |
| `_lift.py` | helpers from `adapters/sdk.py`, `adapters/_jsonl.py`, `safecall.py`, `dateparse.py`, `content/filters.py`, `domain/peek.py` (each marked) |
| `credentials.py` | rex-desk `rexdesk/tap.py` lines 49 and 52 |
| `lines.py`, `harness.py`, `edge.py`, `cachekey.py` | new |
| `tests/fixtures/adapters/` | siftd's 48 non-web goldens, unchanged |
| `tests/lifted/` | siftd's adapter tests, bodies unchanged, through `siftd_shim.py` |
| `tests/test_tool_aliases.py` | siftd `tests/architecture/test_tool_aliases.py`, properties 2 and 3 (property 1 needs siftd's `CANONICAL_TOOLS` and runs in the parity lane) |

## Development

```bash
./dev setup     # uv sync, Python 3.12
./dev lint      # ty + ruff (autofix)
./dev test      # the default suite (needs neither siftd nor any log)
./dev spec      # formal protocol checks in specs/ (optional; requires spock)
./dev check     # lint + test (+ specs when spock is installed)
SIFTD_SRC=<siftd checkout> FROZEN=<snapshot> ./dev parity   # the library against siftd's adapters
```

The parity lane installs siftd (offline, not editable) into its own
environment, decodes every source on both sides, and requires the complete
records, conversations and ledgers to be equal, and the tool alias tables to be
siftd's. Its approved differences are stated in `tests/parity/test_parity.py`.
Point `TMPDIR` at a scratch directory: the siftd process gets a fresh `HOME` and
XDG directories there.

MIT licensed.
