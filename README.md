# harnesslog

Decoders for the session logs that coding agents write. Lines go in; addressed
records come out, then an assembled session tree and a ledger that accounts for
every line.

## Why `harnesslog`

- **Pure stdlib decoders for eight coding-agent formats.** Decodes Claude Code,
  Codex CLI, Pi Agent, Antigravity CLI, Copilot CLI, Aider, OpenCode, and VS
  Code chat logs into one canonical record stream and `Conversation -> Prompt ->
  Response -> ToolCall` tree, with zero runtime dependencies.
- **Exact line and byte-offset addressing with held-tail discipline.** Every
  decoded record carries its `At` address (unit ordinal, line number, byte
  offset, record index, native id) alongside its raw `Line`. Bytes after the
  last newline are held rather than decoded or miscounted as malformed, so
  snapshot reads and live tails agree on line boundaries. Erased lines remain
  first-class tombstones (`data=None`) while surviving lines keep their original
  numbers and offsets.
- **Complete line and record accounting (`Ledger`).** Every line is counted once
  (`unit`, `malformed`, `erased`, `blank`, `continued`, `unread`, plus `held`),
  every unit produces at least one record (`Unknown` if unrecognized or
  malformed), and every record receives exactly one `Disposition`. Nothing is
  dropped silently.
- **Incremental live `Follower` with persistent `Cursor`.** Non-blocking,
  caller-owned polling emits newly completed lines as they land, detects
  truncation, file replacement, deletion, and side-input or fact changes, and
  hands off position cleanly across restarts via `Cursor`.

## Install

Requires Python 3.12+. Zero runtime dependencies.

```bash
uv add harnesslog
```

```bash
pip install harnesslog
```

## Quickstart

```python
from pathlib import Path

from harnesslog import Cursor, Follower, assemble, open_file, records
from harnesslog.decoders.claude_code import HARNESS

path = Path("~/.claude/projects/-home-me-proj/0a1b.jsonl").expanduser()

# Snapshot decode: addressed records + raw lines, then session tree + ledger
bundle = open_file(HARNESS, path)
for at, record, line in records(bundle):
    print(at.line, at.offset, type(record).__name__)

assembly = assemble(bundle)
for conv in assembly.conversations:
    print(conv.external_id, len(conv.prompts))
print(assembly.ledger.lines, assembly.ledger.dispositions)

# Live tail: caller owns the polling loop; persist Cursor across restarts
tail = Follower(HARNESS, path)
new_records, reset = tail.poll()
cursor: Cursor = tail.cursor
```

For pure in-memory decoding with no filesystem access, construct a bundle
directly with `Bundle.of(HARNESS, "0a1b.jsonl", raw_bytes)`.

## Supported formats

Eight built-in formats live under `harnesslog.decoders`, each exposing a
`HARNESS` value. `harnesslog.decoders.HARNESSES` is a tuple of all eight, not a
registry; to support another format, construct a `Harness` directly.

| Harness | Reads | Unit | Session key from the path |
|---|---|---|---|
| `claude_code` | `~/.config/claude/projects/**/*.jsonl` and `~/.claude/projects/**/*.jsonl`, and a sub-agent's `agent-<id>.meta.json` beside its log | one JSON line | `<session>`, or `<session>.<agent>` with parent `<session>` for `<session>/subagents/**/agent-<id>.jsonl` |
| `codex_cli` | `~/.codex/sessions/**/*.jsonl` | one JSON line | the UUID ending `rollout-<time>-<uuid>.jsonl` |
| `pi_agent` | `~/.pi/agent/sessions/**/*.jsonl` | one JSON line | the UUID after `<time>_` |
| `antigravity_cli` | `brain/<id>/.system_generated/logs/transcript_full.jsonl` (or `transcript.jsonl`); its `tasks/` logs; the root's `history.jsonl`, `conversation_summaries.db`, and `conversations/<id>.db` | one step line, read in step order | `<id>` |
| `copilot_cli` | `~/.copilot/session-state/<id>/events.jsonl` | one JSON line | `<id>` |
| `aider` | `.aider.chat.history.md` | a markdown construct (spans lines) | none: one file holds many sessions |
| `opencode` | `opencode.db` (SQLite, WAL mode) | one row | none: one database holds many sessions |
| `vscode` | `chatSessions/*.json` and `*.jsonl` (a replay of patches), and the workspace's `workspace.json` | the session header, then one request | the file's stem |

## Public API

| Area | Exports | Purpose |
|---|---|---|
| Reading & bundles | `open_file`, `Bundle`, `Bundle.of`, `discover`, `read_side`, `read_facts`, `SideCache` | Load a source, its declared side inputs, and extracted facts into a `Bundle`, or construct one from raw bytes |
| Decoding & assembly | `records`, `assemble`, `decode`, `decode_units`, `Assembler`, `Assembly`, `Ledger` | Stream `(At, Record, Line \| None)` tuples or assemble `Conversation` trees with line/record/input accounting |
| Live tailing | `Follower`, `Cursor` | Non-blocking incremental tail (`.poll()`, `.bundle`, `.cursor`, `.deleted`) with `since`, `from_end`, and cursor resume |
| Lines & identity | `Line`, `At`, `split_lines`, `SessionKey` | Byte-addressed complete lines, erased-line tombstones, record addresses, and path-derived session keys |
| Caching & zones | `cache_key`, `inputs`, `IR_VERSION`, `zone`, `parse_zone` | Content-addressed decode cache keys and lossless IANA/offset timezone serialization |
| Formats & schema | `Harness`, `Decoder`, `harnesslog.decoders`, `harnesslog.records`, `harnesslog.tree` | Built-in format descriptors (`HARNESSES`), custom harness protocol, canonical records, and assembled tree models |
| Errors & redaction | `DecodeError`, `AdapterParseError`, `AssemblyError`, `NotCacheable`, `CREDENTIAL`, `CREDENTIAL_BYTES` | Decode/assembly/cacheability exceptions and compiled token-prefix patterns for consumer-side redaction |

Format-specific helpers live on their decoder modules:
`decoders.vscode.read_lenient` tolerates torn in-progress JSONL patches as
`Malformed` rather than raising, and `decoders.opencode.change_paths` names the
database and its `-wal` file, whose changes signal new writes.

## Documentation

- [Adopting harnesslog in an application](https://github.com/kgruel/harnesslog/blob/main/docs/guide.md):
  a walkthrough with runnable samples, guarantees, and pitfalls.
- [API reference](https://github.com/kgruel/harnesslog/blob/main/docs/api.md):
  every name in `harnesslog.__all__` and the public submodules.
- [Roadmap](https://github.com/kgruel/harnesslog/blob/main/ROADMAP.md): known
  defects, next steps, deferred items and non-goals.

## Design

See [DESIGN.md](https://github.com/kgruel/harnesslog/blob/main/DESIGN.md) for
local invariants, purity boundaries, bundle and addressing semantics, assembly
placement rules, cache-key specification, live tail guarantees, and writing
custom harnesses.

## License

MIT. See [LICENSE](https://github.com/kgruel/harnesslog/blob/main/LICENSE).
