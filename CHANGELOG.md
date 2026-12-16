# Changelog

## [Unreleased]

- Added `docs/guide.md` (adoption walkthrough, guarantees, integration seams,
  pitfalls), `docs/api.md` (`__all__` and the public submodule names) and
  `ROADMAP.md`. `tests/test_docs.py` runs every guide sample in order and fails
  when `docs/api.md` and `harnesslog.__all__` disagree, when a doc cites a
  ROADMAP id that has no heading, or when a Markdown file names an absolute
  home-directory or scratchpad path.
- Corrected DESIGN.md and README.md where they overclaimed. `cache_key` leaves
  the held tail out, so equal keys may differ in `Ledger.lines["held"]`. The
  version pin does not force a version bump. Three formats arrive with converted
  times, and default conversation bounds compare timestamps as strings. Reading
  a WAL-mode SQLite store can create its `-wal` and `-shm` files.
  `opencode.change_paths` returns the database and its `-wal` only. Claude Code
  also reads `~/.config/claude/projects`.
- Moved the 0.1.0 entry to its own section, dated by its tag, and added `Cursor`,
  `from_end` and `deleted` to it.

## [0.1.0] - 2026-12-09

- The eight decoders, the assembler, the record and tree types and the ledger,
  lifted from siftd at commit `692be278`. siftd's 48 non-web goldens pass
  unchanged, and its adapter tests run through a shim.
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
- `CREDENTIAL` and `CREDENTIAL_BYTES`, from rex-desk.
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
