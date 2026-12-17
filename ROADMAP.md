# Roadmap

Open work for `harnesslog`. Finished work lives in [CHANGELOG.md](CHANGELOG.md).
`tests/test_docs.py` fails when a doc cites an ID that has no row here. The
first consumer, siftd, drives the Next order. The second consumer takes no
runtime dependency, so no item here is its.

## Now

| ID | Item | Status |
|---|---|---|
| NOW-2 | Reading a WAL-mode SQLite store writes `-wal` and `-shm` beside it, and Antigravity drops its `workspace` fact when the directory is not writable | Open for Antigravity. See notes. |
| NOW-6 | `Harness.roots` is never read | Open. See notes. |

Fixed since 0.1.0 and listed under `[Unreleased]` in the CHANGELOG, kept so its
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
  `change_paths` exists to watch, so lean no. Size S.
- **NOW-6.** `discover(h)` reads each decoder's `DEFAULT_LOCATIONS`. OpenCode's
  defaults depend on environment per call and Copilot's at import, so one static
  field cannot hold them. Undecided. Lean remove, which touches the eight decoders, the
  custom-harness example in DESIGN.md, and `docs/api.md`. Size S.

## Next

What siftd needs, in this order. Bump `IR_VERSION` or `Harness.version` with any item that changes
decoded output or tree shape, because siftd rebuilds only when one of them changes.

| ID | Item | Size | Gated by |
|---|---|---|---|
| NEXT-4 | Export `stated_key` | XS | none |
| NEXT-1 | VS Code decodes from bundle bytes | M | none |
| NEXT-5 | A workspace readable before decoding | S | NEXT-1 |
| NEXT-3 | Tree nodes carry `At` | M | none |
| NEXT-2 | OpenCode decodes from bundle bytes | L | NEXT-1, NOW-2 |
| NEXT-6 | `harnesslog.testing` line builders | M | none |

### Notes

- **NEXT-1.** siftd stages a temporary directory per VS Code and OpenCode source.
  Make the session file and `workspace.json` declared side roles
  (`session`, `workspace`) so `inputs()` covers them and `cache_key` stops
  raising. A `.json` session has no final newline, so as `lines` it would be one
  held tail. This changes the meaning of `Harness.lines` and the Purity section
  of DESIGN.md.
- **NEXT-2.** Same shape as NEXT-1, with roles `db` and `wal`.
  `sqlite3.Connection.deserialize` loads the main image only and loses
  un-checkpointed WAL frames. Staging files inside `read` is I/O outside `EDGE`.
  Undecided: apply WAL frames in the reader, or keep the path-reading exception.
- **NEXT-3.** Add `at: At | None = None` to `Prompt`, `Response`, and `ToolCall`:
  the record that created the node. A field, not a side map. Bumps `IR_VERSION`
  to 2 and changes every key once. Sweep the "fields are unchanged" claim in
  `tree.py`.
- **NEXT-4.** Add `stated_key` to `__all__` and `docs/api.md`. siftd re-implements
  the parse today.
- **NEXT-5.** Put `facts["workspace"]` on VS Code (from NEXT-1's role) and Aider,
  as Antigravity does. Undecided: `Harness.facts` is meant for large or shared
  stores, and Aider's value derives from the path alone.
- **NEXT-6.** Stdlib-only builders for the six line formats, such as
  `testing.claude_code.user(...) -> bytes`, with no Hypothesis import at runtime.
  siftd can use it once it pins a release that ships it.

## Later

Each item names the event that revives it.

| ID | Item | Revive when |
|---|---|---|
| LATER-1 | Export `jsonl_units` and accept JSON arrays | A consumer imports `harnesslog.assembly.jsonl_units`, or the non-agent consumer reads its day files itself |
| LATER-2 | A decoder-free `tail_lines` | The non-agent consumer tails growing files itself and its capture store does not cover them |
| LATER-3 | Extract a generic line core (`Line`, `At`, `split_lines`, `Follower`) | A second non-agent consumer imports them |
| LATER-4 | A shared growing-file Hypothesis rule set | A third implementation of the rules appears. Ship it dev-only |
| LATER-5 | Incremental assembly from a `Follower` | siftd's partial live assembler disagrees with `assemble` on a golden, or listing latency is measured as a problem |
| LATER-6 | Resume a `Cursor` without replaying the file | A measured resume of the largest followed log is too slow. Needs a decoder-state snapshot per format |
| LATER-7 | The `records` function shadows the `harnesslog.records` module | The next breaking release, or a consumer reports it |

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

## Release hygiene

- CI and `./dev check` differ. CI runs Python 3.12 to 3.14, `ruff check .` without
  `--fix`, and `ty check`. `./dev check` runs 3.12, `ruff check --fix`, and
  `ty check --error-on-warning`. Only `./dev check` runs `spock` specs. Undecided:
  whether CI runs specs. Dropping `--fix` locally and adding `--error-on-warning`
  to CI closes the other gaps.
- siftd resolves harnesslog from a local checkout. Pinning `harnesslog>=0.1,<0.2`
  is siftd's change.
