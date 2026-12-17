# Changelog

## [Unreleased]

- Every `Harness.version` is 2: conversation bounds changed for every format
  (below), so caches keyed on `cache_key` re-decode once.
- Fixed: `started_at` and `ended_at` default to the event timestamps naming the
  earliest and latest instants, kept as written. They were the string `min` and
  `max`, wrong when a source mixes offsets or precision (ROADMAP NOW-7).
- Fixed: a SQLite store path containing `#`, `?` or `%` is percent-encoded into
  the read-only URI. SQLite opened, and created, the path before a `#` or `?`
  (NOW-1).
- Fixed: OpenCode's reader raises `AdapterParseError` naming the path for any
  `sqlite3.Error`, including a file that is not a database and a WAL-mode
  database in a directory SQLite cannot write. Both escaped `DecodeError`. The
  `open_external_db` docstring no longer claims no `-wal`/`-shm` files are
  created (NOW-2, in part; Antigravity's unreadable store is still open).
- Fixed: a VS Code `workspace.json` that is not an object with a string
  `folder`, an Antigravity `history.jsonl` with invalid UTF-8 or non-string
  `conversationId`/`workspace` fields, and a `conversation_summaries.db` row
  whose `workspace_uris` is not a list led by a readable `file://` URI give no
  workspace from that line or row instead of raising `AttributeError`,
  `UnicodeDecodeError`, `TypeError`, `KeyError` or `ValueError` (NOW-3).
- Fixed: Claude Code no longer claims Antigravity transcripts, VS Code JSONL
  sessions or Copilot CLI sessions under a `$COPILOT_HOME` without `.copilot`,
  and Codex CLI no longer claims Pi sessions. `tests/test_claims.py`
  pins one claimant per harness layout over every default root (NOW-4).
- `tests/test_invariants.py` compares the version pins with those at the last
  release tag other than HEAD's own, so the publish run on a new tag compares
  with the release before it: a changed golden digest needs a greater
  `Harness.version`, and a version never goes down. CI fetches full history for
  it (NOW-5).
- `publish.yml` fails unless the ref is the tag `v` plus `project.version` (not
  a branch of that name), before anything is tested, built or uploaded; with
  `skip-existing` a mismatched tag used to report success without uploading.
  `tests/test_invariants.py` keeps `__version__` equal to `project.version`.
- CI runs `./dev check` on Python 3.12, 3.13 and 3.14, and nothing else, so CI
  and a local check agree. `./dev check` no longer runs `ruff --fix`, and runs
  the `specs/` models with `spock`, which CI installs. Without `spock` locally
  it prints `specs: skipped, spock not installed`.
- Corrected source comments: `cache_key` equality leaves `lines["held"]` out,
  and `Assembly.key` is None when the path names no one session (NOW-8).
- Added `docs/guide.md` (runnable how-to samples), `docs/api.md` (`__all__`
  and the public submodule names) and `ROADMAP.md`. `tests/test_docs.py` runs
  every guide sample in order and fails when `docs/api.md` and
  `harnesslog.__all__` disagree, when a doc cites a ROADMAP id that has no
  heading or table row, or when a Markdown file names an absolute
  home-directory or scratchpad path.
- Corrected DESIGN.md and README.md where they overclaimed. `cache_key` leaves
  the held tail out, so equal keys may differ in `Ledger.lines["held"]`. Three
  formats arrive with converted times. Reading a WAL-mode SQLite store can
  create its `-wal` and `-shm` files. `opencode.change_paths` returns the
  database and its `-wal` only. Claude Code also reads
  `~/.config/claude/projects`.
- Moved the 0.1.0 entry to its own section, dated by its tag, and added `Cursor`,
  `from_end` and `deleted` to it.

## [0.1.0] - 2026-12-09

- The eight decoders, the assembler, the record and tree types and the ledger,
  lifted from an earlier set of adapters. Their 48 non-web goldens pass
  unchanged, and their adapter tests run through a shim.
- A decode reads a `Bundle` (lines, declared side inputs, extracted facts, a
  named zone), not a path. OpenCode and VS Code are lifted verbatim and still
  open their own sources.
- Every record carries its address (`At`: unit, line, byte offset, index, the
  source's own id) and its raw line.
- `Ledger.lines` accounts for every line; an unterminated final line is held,
  not malformed, and a line no unit holds is unread, not continued. `Ledger.inputs` names every input a decode read.
- `cache_key(bundle)` covers the inputs, the path and its session key, the
  identity path, the zone (an IANA key, or a fixed offset: never a bare name),
  the harness version and `IR_VERSION`. Side roles and facts have separate
  input names (`side:<role>`, `fact:<name>`).
- Session keys come from the path (`SessionKey`, with `parent` for a Claude
  Code sub-agent). `Assembly.key_disagreements` names the conversations whose
  own ids state another session.
- `Follower`: a live tail that resets when the file is replaced or truncated,
  or when a side input or fact changes. `since` numbers the first file's lines:
  after a replacement or truncation every line of the new file is returned.
  `poll` opens the file before it `fstat`s the descriptor, so identity and size
  describe the bytes it reads. `Cursor` persists the position (resume re-decodes
  from the start without re-emitting). `from_end=True` attaches at the current
  end. `deleted` reports a file that has disappeared. `SideCache`: the caller's memo for
  shared side stores; an entry also watches the files a store keeps beside it
  (a SQLite database's write-ahead log), so a commit not yet checkpointed is seen.
- `CREDENTIAL` and `CREDENTIAL_BYTES`.
- `DecodeError` and `AdapterParseError` are public. VS Code's `read_lenient`
  yields `(line, unit)` pairs, as `read` does.
- First-class erased lines: `Line.offset` and `Line.data` may be `None` (a line
  is erased iff `data is None`). Line readers (`jsonl_units`, Aider) skip erased
  lines while surviving lines keep their original `n` and `offset`,
  `Ledger.lines` counts them under `"erased"`, and `inputs()` / `cache_key()`
  record erased line numbers under `"erased"` so bundles with erased lines never
  collide with shorter files or genuine blank lines.
- `zone` and `parse_zone` are exported from `harnesslog` for lossless timezone
  serialization round-trips.
