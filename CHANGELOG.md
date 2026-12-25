# Changelog

## [Unreleased]

## [0.4.0] - 2026-12-24

No decoded output changes, so every `Harness.version` stays.

### Changed

- A source of each harness has one claimant, whatever folder it lies in. `claims`,
  and `discover` with a folder of your own, answer otherwise than before for these:
  - Pi's logs are claimed in any folder, and not only under `.pi/agent/sessions`: a
    file that is named as Pi names them and begins with a session's header. For
    this, `claims` reads the first line of a file with such a name. `discover` with
    the folder a person keeps them in found none before.
  - Codex CLI claims a `rollout-<time>-<uuid>.jsonl` in any folder, so also in
    `archived_sessions`, and not only under `sessions`.
  - Claude Code leaves to Codex CLI and to Pi what they claim. It claimed a rollout
    too, unless it was under `.codex/sessions`, and stands first in `HARNESSES`, so
    whoever asked in that order read it as Claude Code's.
  - VS Code claims the files that are in a `chatSessions` folder, as `discover`
    does, and not those of any folder further down.

### Fixed

- A log that repeats one call id, or gives one message in very many chunks, is
  decoded in a time that grows with its length and not with its square: 100,000
  repeats take seconds, where they took many minutes. What comes out is the same,
  the ids of repeated calls included.
- A damaged OpenCode database whose tables have a name that is no UTF-8 is an
  `AdapterParseError`, and `claims` says no to it. Such a database beside an
  Antigravity transcript costs the workspace or the model, and not the transcript.
  Both raised a `UnicodeDecodeError`.
- Codex CLI: `shell` and `container.exec`, the names of the shell tool in early
  logs, are `shell.execute` in `tool_aliases`.

## [0.3.0] - 2026-12-24

- `Harness.version` is 3 for Claude Code, Codex CLI and Pi, whose decoded
  output changes (below). Caches keyed on `cache_key` re-decode those logs once.

### Added

- `Harness.journal`: for a harness whose source is a database, the function that
  makes the lines a store keeps of it. `None` for the others.
- `pi_roam`, a decoder for the sessions of Pi Roam (Earendil's server for
  people and agents, not the Pi CLI that `pi_agent` reads). It gives the main
  agent, each subagent and each fork as a conversation of its own, linked by
  lineage. A person's words are told apart from what another agent, a subagent, a
  plugin or the harness wrote, by the harness's own record of the sender. A
  running session is read without a lock and without creating a file.
  `decoders.pi_roam.journal` gives the lines to add to a journal of a session, so
  a store can keep the database as a log that grows by what changed. A journal
  decodes as the database does, and has a cache key.
  What a session's file does not hold (its name, its project's name) is in
  `docs/api.md`.
- Claude Code:
  - `system/away_summary`, the recap written for a person who had been away, is
    the attribute `away_summary` of the response it follows.
  - `derived-from` names the parent of a forked session as `fork` lineage. The
    other sessions it lists (`clear`, `compact`, a `launch` that names none) are
    `Ignored` as `derived-from:<via>`, because none of their conversation is
    carried over. A `resume` of a session that is not the fork's parent stays
    `Unknown`.
  - `continued-in` is the conversation attribute `continued_in`: the id of the
    session a fork carried this one into.
- Codex CLI:
  - A `function_call_output` that has a name and no `call_id` is a prompt with
    `meta_text` blocks. Codex gives the model text from outside the thread in
    that shape, and it answers no call. With no name it stays `Unknown`.
    The new prompt takes its place in the log's order and its own record's time.
    The responses that follow it, up to the next prompt, are now its own, and
    every later prompt, response and call has a `sequence` one higher. Nothing
    else about them changes. Codex prompts have no `external_id`, so for a caller
    that names a prompt by its position, each later prompt `n` is now `n + 1`.
  - `session_meta` gives the conversation's `branch`, and the address of its
    repository as the conversation attribute `git_remote`. Both are the log's
    own, never those of a session it was forked from. The address is given
    without a name, password or token before the host and without a query. One
    that cannot be cleared for certain is not given, and is counted as
    `session_meta/git:unsafe-address`.
  - `event_msg/thread_goal_updated` is the conversation attribute `goal`.
  - A user message is marked as injected when Codex states a kind for its
    content and none is `user.*`. Where the log states no kind, the text
    decides, and more openings are known: `<skill>`,
    `<codex_internal_context>`, `<goal_context>`, `<user_shell_command>`,
    `<hook_prompt>`, `<agent_message_board_notification>`, `<external_...>`
    and three old warnings. These were decoded as if a person had typed them. A
    goal the person set stays theirs.
- Pi: `session_info` is the conversation attribute `title`. The last name wins,
  and an empty one clears it.
- Pi: the header's `parentSession` is read. A session the sub-agent extension
  started has `subagent` lineage, and one that copies its parent's entries has
  `fork` lineage. Pi writes the same field for a new session opened from an old
  one. Where the log does not show the relation, the parent is the conversation
  attribute `parent_session`. The parent's id comes from the name of its file,
  which need not exist.
- Nine kinds that were `Unknown` are bookkeeping, and are `Ignored` by name.
  Claude Code: `api-request-route`, `call-started`, `data-flow-incomplete`,
  `data-flow-records`, `session-owner`, `tools-used` and
  `system/scheduled_task_fire`. Codex CLI: `response_item/additional_tools` and
  `response_item/configuration_update`. A started call whose `tool_use` block
  the log never got is counted as `call-started:no-tool_use` (ROADMAP LATER-8).
- `git_address(text)` gives the address of a git remote without its credentials,
  or `None` when they cannot be told apart from the rest. It is the rule
  `git_remote` goes by, for a caller that asks git itself.
- `harnesslog.tree.GIT_REMOTE_ATTRIBUTE`, the `"git_remote"` conversation
  attribute Codex CLI sets.

### Changed

- `Assembly.key_disagreements` leaves out an agent of the key's own session, when
  the session's file holds the agent's conversation too.
- A conversation is never its own parent: the assembler counts a lineage link
  that names the conversation itself as `Ignored`, for every format.
- OpenCode's reader takes only rows that are stored. A `session` table that is a
  view, a virtual table or has computed columns could count for days, or make a
  value of a gigabyte, on whoever reads a database that somebody else sent. A
  view or a virtual table counts as absent, and computed columns raise
  `AdapterParseError`. So does a database that takes far more steps or bytes to
  read than files of its size can hold, as one whose pages name each other over
  and over does. No database that OpenCode writes is read differently.

## [0.2.0] - 2026-12-21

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
  the README and guide samples in order, and fails when `docs/api.md` lacks a
  heading for a public name, method or property or has one for a name that is
  not public, when Markdown cites code by line number or a DESIGN.md heading
  that does not exist, when a CHANGELOG heading is not `[Unreleased]` or a
  version dated by its tag, when a README link is relative or not pinned to
  the release tag, or when a Markdown file names an absolute home-directory or
  scratchpad path. `tests/test_docs_harnesslog.py` fails when a doc cites a
  ROADMAP id that has no heading or table row.
- Each `harnesslog.decoders.<format>` module has an `__all__`: `HARNESS`, plus
  `change_paths` in `opencode` and `read_lenient` in `vscode`. The rest of
  each module stays internal, as `docs/api.md` already said.
- README.md links name the release tag, `v` plus `project.version`, rather
  than `main`, so the copy on PyPI links to the files of the version it
  describes.
- Corrected DESIGN.md and README.md where they overclaimed. `cache_key` leaves
  the held tail out, so equal keys may differ in `Ledger.lines["held"]`. Three
  formats arrive with converted times. Reading a WAL-mode SQLite store can
  create its `-wal` and `-shm` files. `opencode.change_paths` returns the
  database and its `-wal` only. Claude Code also reads
  `~/.config/claude/projects`.
- Moved the 0.1.0 entry to its own section, dated by its tag, and added `Cursor`,
  `from_end` and `deleted` to it.

### Changed

- **Breaking:** `Conversation` declares `preamble` and `session_usage` last,
  after `lineage`, so `dataclasses.fields`, `astuple`, `asdict` and `repr`
  follow the constructor's order. Migration: code that reads `Conversation`
  fields by position finds the two keyword-only fields at the end.
- **Breaking:** Codex CLI, Copilot CLI and Pi claim a path by its layout
  alone, wherever the root is, and no longer read the home directory to
  decide. Codex CLI claims only `rollout-*.jsonl` under a `sessions` folder,
  not every `.jsonl` there. Copilot CLI claims any
  `session-state/<id>/events.jsonl`, with or without `.copilot` in the path.
  Migration: open a Codex log with another name through `open_file`, which
  does not check claims.
- **Breaking:** Copilot CLI's `discover` reads `$COPILOT_HOME` on each call,
  as OpenCode's reads its variables, not once at import. `HARNESS.roots` and
  the module's `DEFAULT_LOCATIONS` keep the two home-directory defaults.
  Migration: set or clear `$COPILOT_HOME` before you call `discover`, with no
  module reload.

### Added

- Claude Code decodes a `custom-title` line to the conversation attribute
  `custom_title`, apart from the `ai-title` in `title`. The line was counted
  as `Unknown`. An empty one is `Ignored` (`custom-title:empty`).
- `harnesslog.tree.BACKGROUND_TASK_ID_ATTRIBUTE`, the `"background_task_id"`
  tool-call attribute Claude Code and Antigravity set. A test keeps each
  `*_ATTRIBUTE` key spelled only in the module that defines it.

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
