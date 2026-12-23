# Roadmap

Open work for `harnesslog`. Finished work lives in [CHANGELOG.md](CHANGELOG.md).
`tests/test_docs_harnesslog.py` fails when a doc cites an ID that has no row here.

## Now

| ID | Item | Status |
|---|---|---|
| NOW-2 | Reading a WAL-mode SQLite store writes `-wal` and `-shm` beside it, and Antigravity drops its `workspace` fact when the directory is not writable | Open for Antigravity. See notes. |
| NOW-6 | `Harness.roots` is never read | Open. See notes. |

Fixed in 0.2.0 and listed under that version in the CHANGELOG, kept so its
citations resolve:

| ID | Item |
|---|---|
| NOW-1 | A store path is percent-encoded into the SQLite URI |
| NOW-3 | A malformed side store no longer escapes the error hierarchy |
| NOW-4 | Claims overlaps between harnesses, pinned by `tests/test_claims.py` |
| NOW-5 | A changed golden digest needs a greater `Harness.version` |
| NOW-7 | Conversation bounds are chosen by instant |
| NOW-8 | Source comments match the code |

### Notes

- **NOW-2.** SQLite creates the companion files on a `mode=ro` open of a WAL-mode
  database. Antigravity's fact readers catch `sqlite3.Error`, so in a directory
  that is not writable the `workspace` fact is `None`. A read-only copy of the
  same bytes then gets a different `cache_key`. Fix: separate
  "no store" from "store unreadable", by a raised `AdapterParseError` or a
  distinct fact value. `immutable=1` ignores un-checkpointed WAL frames, which
  `change_paths` exists to watch, so lean no. `harnesslog._wal`, which Pi Roam's
  reader uses, reads a store and its log as bytes and creates no file. OpenCode
  and Antigravity could read through it. Size S.
- **NOW-6.** `discover(h)` reads each decoder's `DEFAULT_LOCATIONS`. OpenCode's
  and Copilot's defaults depend on the environment per call, so one static
  field cannot hold them. Undecided. Lean remove, which touches the nine decoders, the
  custom-harness example in DESIGN.md, and `docs/api.md`. Size S.

## Next

Items in the order to build them. Bump `IR_VERSION` or `Harness.version` with any item that changes
decoded output or tree shape, because a caller that caches decoded trees rebuilds only when one of them changes.

| ID | Item | Size | Gated by |
|---|---|---|---|
| NEXT-4 | Export `stated_key` | XS | none |
| NEXT-1 | VS Code decodes from bundle bytes | M | none |
| NEXT-5 | A workspace readable before decoding | S | NEXT-1 |
| NEXT-3 | Tree nodes carry `At` | M | none |
| NEXT-2 | OpenCode decodes from bundle bytes | L | NEXT-1, NOW-2 |
| NEXT-6 | `harnesslog.testing` line builders | M | none |

### Notes

- **NEXT-1.** The VS Code and OpenCode readers open their own source, so a caller
  that holds a source's bytes, not its files, stages a temporary directory per source.
  Make the session file and `workspace.json` declared side roles
  (`session`, `workspace`) so `inputs()` covers them and `cache_key` stops
  raising. A `.json` session has no final newline, so as `lines` it would be one
  held tail. This changes the meaning of `Harness.lines` and the Purity section
  of DESIGN.md.
- **NEXT-2.** Same shape as NEXT-1, with roles `db` and `wal`.
  `sqlite3.Connection.deserialize` loads the main image only and loses
  un-checkpointed WAL frames. Staging files inside `read` is I/O outside `EDGE`.
  `harnesslog._wal` now applies WAL frames in Python, for Pi Roam. Lean: a
  `Harness.journal` for OpenCode, as Pi Roam has ([Journals](DESIGN.md#journals)),
  in place of the roles.
- **NEXT-3.** Add `at: At | None = None` to `Prompt`, `Response`, and `ToolCall`:
  the record that created the node. A field, not a side map. Bumps `IR_VERSION`
  to 2 and changes every key once.
- **NEXT-4.** Add `stated_key` to `__all__` and `docs/api.md`. A caller that needs
  the key today re-implements the parse.
- **NEXT-5.** Put `facts["workspace"]` on VS Code (from NEXT-1's role) and Aider,
  as Antigravity does. Undecided: `Harness.facts` is meant for large or shared
  stores, and Aider's value derives from the path alone.
- **NEXT-6.** Stdlib-only builders for the six line formats, such as
  `testing.claude_code.user(...) -> bytes`, with no Hypothesis import at runtime.

## Later

Each item names the event that revives it.

| ID | Item | Revive when |
|---|---|---|
| LATER-1 | Export `jsonl_units` and accept JSON arrays | A caller imports `harnesslog.assembly.jsonl_units`, or a caller reads JSONL that is not an agent log and wants this reader |
| LATER-2 | A decoder-free `tail_lines` | A caller tails growing files that are not agent logs, and nothing it already uses tails them |
| LATER-3 | Extract a generic line core (`Line`, `At`, `split_lines`, `Follower`) | A caller that reads logs other than agent logs imports `Line`, `At`, or `Follower` |
| LATER-4 | A shared growing-file Hypothesis rule set | Three test suites implement the append, truncate, and replace rules of `FollowerStateMachine`. Ship it dev-only |
| LATER-5 | Incremental assembly from a `Follower` | A caller's partial live assembler disagrees with `assemble` on a golden, or listing latency is measured as a problem |
| LATER-6 | Resume a `Cursor` without replaying the file | A measured resume of the largest followed log is too slow. Needs a decoder-state snapshot per format |
| LATER-7 | The `records` function shadows the `harnesslog.records` module | The next breaking release, or a consumer reports it |
| LATER-8 | Store a Claude Code call that has a `call-started` line and no `tool_use` block. Nothing in the log says which response made it | A ledger counts `call-started:no-tool_use` for a log that is no longer written |
| LATER-9 | Decode the kinds Codex CLI and Pi can write that no log here holds. Codex CLI: `response_item` `local_shell_call`, `image_generation_call`, `compaction` and `context_compaction`; `event_msg` `agent_reasoning_raw_content`, `image_generation_end` and `raw_response_completed`; and the lines for dynamic tools, retained context, security scores, realtime items and messages between agents. Pi: `branch_summary` and `label` | A ledger counts one of them as `UNKNOWN` |

## Non-goals

| ID | Request | Where it lives |
|---|---|---|
| NON-1 | Record types for posts, messages, and media | The application's own projection |
| NON-2 | `Follower` over files a sync tool renames into place each run | A capture store that addresses lines. `Follower` treats every inode change as a replacement |
| NON-3 | Capture, durable storage, fsync, erasure | A capture store or the application |
| NON-4 | `cache_key` as a "did this raw file change" key | The capture store's generation key |
| NON-5 | Secret patterns beyond the eight prefixes | The application's redaction policy |
| NON-6 | A protocol so a capture store's line type is accepted as `Line` | The consumer's conversion. The other type has no `n` |
| NON-7 | Version-history helpers for a consumer's extractors | The cache that stores their output |
| NON-8 | Paged or remote sources, async I/O | The caller's capture layer |
| NON-9 | Titles, summaries, meters, pricing | The application |
| NON-10 | `tests/test_purity.py` as a purity ratchet for a consumer's code | A general architecture-ratchet tool |
