# Roadmap

Four horizons. Code references are `path:line` at `bea96c3` (v0.1.0), under
`src/harnesslog/`. "Verified here" means the failing scenario ran against
`bea96c3`. `tests/test_docs.py` fails when the guide, the API reference or
DESIGN.md cites an id that has no heading below.

Two consumers drive the order. siftd decodes every captured source through the
library (seams: [guide](docs/guide.md#siftd)). The second archives non-agent
JSONL feeds, takes no runtime dependency, and copies patterns
([guide](docs/guide.md#a-consumer-without-agent-logs)). The one item in its plan
that touches harnesslog, the tag-ledger split, is a fix in its own code. Every
Next item is therefore siftd's.

## Now

Defects in the library, most severe first. Each has a failing scenario. An item
marked **Fixed, unreleased** is fixed since 0.1.0 and listed in the CHANGELOG
under `[Unreleased]`; its text describes 0.1.0.

### NOW-1. A store path is put into a SQLite URI unescaped

**Fixed, unreleased.** `open_external_db` opens `Path(path).absolute().as_uri()`
plus `?mode=ro`. `tests/test_side_stores.py` reads an OpenCode database under
directory names drawn from `#`, `?`, `%`, `%41`, space, `=` and `&`, by name and
through `claims`, and asserts no file appears.

`_lift.open_external_db` opens `f"file:{path}?mode=ro"` (`_lift.py:79`). A `#` or
`?` in the path ends it there and drops `mode=ro`, so SQLite opens the path before
that character read-write, creating it. `%xx` is decoded. Every SQLite read goes
through it: OpenCode's reader and `claims` (`decoders/opencode.py:107-118,131-153`),
and Antigravity's summaries and per-conversation stores
(`decoders/antigravity_cli.py:548-573,686-717`).

Failing scenario (verified here; guide pitfall 6 runs the `#` case): a valid
OpenCode database at `<dir>/with#hash/opencode.db`. `assemble(open_file(opencode.HARNESS, db))`
raises `AdapterParseError: ... is missing the session table` and leaves a new
empty file `<dir>/with`. `<dir>/q?x/opencode.db` creates `<dir>/q`.
`<dir>/with%41pct/opencode.db` raises "could not be opened as SQLite".

Fix: open `Path(path).absolute().as_uri() + "?mode=ro"` (`as_uri` percent-encodes),
with a regression test over `#`, `?`, `%` and a space. Size XS.

### NOW-2. Reading a WAL-mode SQLite store writes beside it, and fails or drops facts where it cannot

**Partly fixed, unreleased.** The `_lift.py` docstring now says SQLite creates
the companions. OpenCode's reader wraps every `sqlite3.Error` as
`AdapterParseError` naming the path (`tests/test_side_stores.py`: arbitrary
bytes as `opencode.db`, and a WAL-mode database in a mode-0555 directory). Open:
the Antigravity case, which waits on the undecided choice below.

`mode=ro` on a WAL-mode database makes SQLite create the `-wal` and `-shm` files
when they are absent, and they stay after the connection closes. The docstring at
`_lift.py:76-78` says the opposite ("ensure no WAL/SHM files are created").

Failing scenarios (all verified here):

- A WAL-mode `opencode.db` with no companions: after
  `assemble(open_file(opencode.HARNESS, db))`, `opencode.db-wal` and
  `opencode.db-shm` exist. `opencode.HARNESS.claims(p)` does the same to any
  WAL-mode SQLite file `p` not named `opencode.db` (guide pitfall 6 runs this).
  `open_file(antigravity_cli.HARNESS, transcript)` does it beside the root's
  `conversation_summaries.db`.
- The same OpenCode database in a directory without write permission: `assemble`
  raises `sqlite3.OperationalError: attempt to write a readonly database` from
  `decoders/opencode.py:159`, outside `DecodeError`.
- The same Antigravity root without write permission: the `workspace` fact is
  `None` instead of the stored folder, silently (`decoders/antigravity_cli.py:563-564`
  catches `sqlite3.Error`). Facts enter `inputs()`, so a read-only copy of the
  same bytes gets a different `cache_key` and a conversation with no workspace.

Fix: correct the docstring. Wrap `sqlite3.Error` in OpenCode's reader as
`AdapterParseError` naming the path. For Antigravity, distinguish "no store" from
"store unreadable". Undecided: a raised `AdapterParseError` or a distinct fact
value. `immutable=1` reads without writing but ignores un-checkpointed WAL frames,
the data `change_paths` exists to watch. Leaning no. DESIGN.md states the write as
SQLite's. Size S.

### NOW-3. A malformed side store escapes the error hierarchy

**Fixed, unreleased.** VS Code's workspace is `None` unless `workspace.json` is
an object with a string `folder`. Antigravity decodes `history.jsonl` with
`errors="replace"` and skips a record whose `conversationId` or `workspace` is
not a string, which also closed a `TypeError` from a list-valued id that
Hypothesis found. A `conversation_summaries.db` row is skipped unless its
`workspace_uris` is a list led by a `file://` URI `urlparse` can read; a JSON
object there raised `KeyError` and an unclosed `[` raised `ValueError`.
`tests/test_side_stores.py` draws any bytes or JSON for the files and any column
values for the rows.

Two side stores are parsed without guarding their content.

- `decoders/vscode.py:702-719` catches unreadable and invalid JSON in
  `workspace.json`, then calls `data.get("folder", "")` and `folder.startswith(...)`
  unguarded.
- `decoders/antigravity_cli.py:540` decodes the root's whole `history.jsonl` with
  `decode_text(history)`, strict UTF-8. Every conversation under the root shares
  the file.

Failing scenarios (guide pitfall 7 runs the first shape of each): `workspace.json`
containing `[]`, `"x"` or `{"folder": 1}` makes
`assemble(open_file(vscode.HARNESS, chat))` raise `AttributeError`. A
`history.jsonl` with one `\xff` byte makes `open_file` and `Follower(...)` raise
`UnicodeDecodeError` for every transcript under that root. siftd's own
`workspace.json` reader guards both shapes. Its live peek catches
`OSError, ValueError, DecodeError, AssemblyError`, which covers
`UnicodeDecodeError` (a `ValueError`) but not `AttributeError`.

Fix: the two `isinstance` guards siftd uses, so the workspace is `None`. Decode
`history.jsonl` with `errors="replace"`, as the task-log lookup does
(`decoders/antigravity_cli.py:370`). `load_jsonl_text` skips a line that then
fails to parse, so one bad line costs one line. Size XS. NEXT-1 later moves
`workspace.json` into a declared side input.

### NOW-4. Claude Code claims Antigravity and VS Code JSONL files

**Fixed, unreleased.** Claude Code rejects `chatSessions`,
`emptyWindowChatSessions` and `brain/.../.system_generated` paths. The ratchet
(`tests/test_claims.py`) found a third overlap: Codex CLI claimed Pi sessions,
because `sessions` is a component of `.pi/agent/sessions`, and Codex precedes Pi
in `HARNESSES`. Codex now rejects that layout. Claude Code also claimed Copilot
CLI's `$COPILOT_HOME/session-state/<id>/events.jsonl` when `$COPILOT_HOME` holds
no `.copilot` component; it now rejects that layout too. The ratchet covers every
default root times each harness's layouts, with `$COPILOT_HOME` set and unset,
plus the same roots relocated under other prefixes; `OVERLAPS` is empty and
shrink-only.

`decoders/claude_code.py:270-286` rejects other harnesses' locations by path
marker, and names three: Codex CLI, Pi and Copilot CLI. Antigravity transcripts
and VS Code `chatSessions/*.jsonl` fall through.

Failing scenario (verified here; guide pitfall 1 runs it): the claimants in
`HARNESSES` of `brain/c1/.system_generated/logs/transcript_full.jsonl` are
`[claude_code, antigravity_cli]`, and of `chatSessions/s.jsonl`
`[claude_code, vscode]`. siftd routes a path given without a harness to the first
claimant, so it decodes as Claude Code.

Fix: add the two markers, and a ratchet. For one canonical path per harness (its
default root plus the layout its `discover` globs), the set of claimants in
`HARNESSES` is exactly that harness. A shrink-only allowlist covers overlaps kept
on purpose (none known). The golden inputs cannot serve: they sit at
`tests/fixtures/adapters/<name>/<case>/input.jsonl` without their harness's
layout, so Claude Code is the only claimant of 30 of the 39 that are not its own.
Size S.

### NOW-5. The version pin does not force a version bump

**Fixed, unreleased.** `tests/test_invariants.py` reads `PINS` at the last
`v*` tag reachable from HEAD, skipping the tags on HEAD itself (publish.yml
runs CI on the commit the new tag names), and requires, per format, an
unchanged digest or a greater version; a version never goes down. CI checks out with
`fetch-depth: 0`. Outside a git checkout (an sdist) the comparison skips.

`tests/test_invariants.py:104-128` compares each format's `(Harness.version,
golden digest)` pair in `PINS` for equality. Editing the digest without bumping
the version passes. Output the goldens do not reach is not pinned.

Failing scenario: change a decoder so its golden output changes, and update only
the digest in `PINS`. The suite passes, `Harness.version` is unchanged, and
`cache_key` is unchanged for every bundle of that format. siftd rebuilds its
index in full only when its build stamp changes, and the stamp carries
`IR_VERSION` and every `Harness.version`. Otherwise it re-decodes only sources
whose raw fingerprint changed, so sessions decoded by the old code stay in its
index.

Fix: compare the current pins against the pins at the last release tag or the
merge-base. Require, per format, an unchanged digest or a greater version. A
second list in the same checkout does not do it, because it can be edited as
easily as `PINS`. CI then needs history: `actions/checkout@v4` fetches one commit
and no tags, so set `fetch-depth: 0` in `ci.yml`. Output the goldens do not reach
stays unpinned, so the claim is "golden output cannot change silently". Size S.
Gates NEXT-3, and NEXT-1 and NEXT-2 wherever their output differs from today's.

### NOW-6. `Harness.roots` is never read

Every decoder sets `roots=tuple(DEFAULT_LOCATIONS)`. `discover(h)` with no roots
calls `h.discover(None)`, which reads the module's own defaults (for example
`decoders/vscode.py:142`). Nothing in `src/` reads `.roots`.

Failing scenario (guide pitfall 2 runs it):
`discover(dataclasses.replace(claude_code.HARNESS, roots=("projects",)))` with
`$HOME` holding `.claude/projects/p/s9.jsonl` yields that file and nothing under
`projects`.

Fix: remove the field, or make it load-bearing. OpenCode's defaults read
`$XDG_DATA_HOME` and `$OPENCODE_DB` per call (`decoders/opencode.py:86-104`).
Copilot's read `$COPILOT_HOME` at import (`decoders/copilot_cli.py:46-50`). A
static field cannot hold every default. Leaning remove, which sweeps the eight
decoders, the DESIGN custom-harness example and `docs/api.md`. Undecided. Size S.

### NOW-7. Conversation bounds are ordered as strings

**Fixed, unreleased.** `assembly._bounds` chooses by instant (`_lift.to_utc`)
and keeps the chosen string; equal instants go to the smaller and larger string,
and a string with no readable instant counts only when none has one. Every
`Harness.version` is now 2. A property in `tests/test_properties.py` and the
assembler state machine, which now mixes a `+02:00` time into its `Z` times,
check it.

`started_at` and `ended_at` default to `min(times)` and `max(times)` of the
source's timestamp strings (`assembly.py:441-442`).

Failing scenario (verified here; guide pitfall 10 runs it): two Claude Code lines
stamped `2026-12-07T10:00:00+02:00` (08:00Z) and `2026-12-07T09:00:00Z` give
`started_at == "2026-12-07T09:00:00Z"`. Whether real logs mix offsets or
precision within one conversation is unmeasured.

Fix: choose the bound by instant (`_lift.to_utc`) and keep the chosen source
string. This changes output for every format, so bump each `Harness.version`
(NOW-5). Size XS.

### NOW-8. Source comments contradict the code

**Fixed, unreleased.** The three comments below now say what the code does. No
test pins comment text.

DESIGN.md and README.md are corrected in place. These comments are in `src/`,
which a documentation change does not touch. All verified here.

- `cachekey.py:4-5` and `:85` say "equal keys mean equal output". Two bundles that
  differ only in an unterminated tail share a key, and their ledgers differ in
  `lines["held"]` (`{"unit": 1}` against `{"unit": 1, "held": 1}`; guide sample 2).
  Fix: "equal conversations, and an equal ledger except `lines["held"]`", as
  DESIGN.md says.
- `assembly.py:195` says `Assembly.key` is "None for a container". Antigravity is
  a container (`container=True`) whose key names its conversation
  (`decoders/antigravity_cli.py:482-484`, `harness.py:110-112`), and `assemble`
  returns `SessionKey('antigravity_cli', 'c1')`. Fix: "None when the path names no
  one session (Aider, OpenCode)".
- `_lift.py:76-78` is NOW-2.

Size XS.

## Next

What siftd needs, in the order the gates allow. NOW-5 lands before every item that
changes decoded output or the tree's shape, because siftd rebuilds only when
`IR_VERSION` or a `Harness.version` changes.

| Order | Item | Consumers | Size | Gated by |
|---|---|---|---|---|
| 1 | NEXT-4 export `stated_key` | siftd | XS | nothing |
| 2 | NEXT-1 VS Code from bytes | siftd | M | NOW-3, NOW-5 |
| 3 | NEXT-5 workspace before decoding | siftd | S | NEXT-1 |
| 4 | NEXT-3 tree nodes carry `At` | siftd | M | NOW-5 |
| 5 | NEXT-2 OpenCode from bytes | siftd | L | NEXT-1, NOW-2 |
| 6 | NEXT-6 `harnesslog.testing` | siftd | M | nothing |

### NEXT-1. VS Code decodes from bundle bytes

siftd stages a temporary directory per VS Code and OpenCode source to give the
lifted readers a path. It adds `workspace.json` as a side file the library does
not declare, and suppresses the `NotCacheable` that `cache_key` raises for them.

Sketch: the session file and `workspace.json` become declared side roles, so
`inputs()` covers them and `cache_key` stops raising.

```text
vscode.HARNESS.side_inputs(path) == {"session": path, "workspace": path.parent.parent / "workspace.json"}
vscode.read(bundle) parses bundle.side["session"]; the workspace comes from bundle.side["workspace"]
no Follower, as today
```

Today `lines=False` means "reads its own source". For such a harness `open_file`
reads no side inputs (`edge.py:133-134`), `inputs()` returns `()` and `cache_key`
raises (`cachekey.py:45-46,96-97`). Those three, the meaning of `Harness.lines`
(`harness.py:104`) and DESIGN's Purity section change with it. A `.json` session
has no final newline, so carrying it as `lines` would hold the whole file. Size M.

### NEXT-2. OpenCode decodes from bundle bytes

The same shape as NEXT-1, with roles `db` and `wal`. `sqlite3.Connection.deserialize`
loads the main image only, so un-checkpointed WAL frames, the reason
`change_paths` exists, would be lost. Staging both files to a temporary directory
inside `read` is file I/O outside the edge, which the shrink-only `EDGE` list in
`tests/test_purity.py` forbids. Undecided: apply WAL frames in the reader, or
keep the path-reading exception. Removes siftd's per-source staging directory for
OpenCode. Size L.

### NEXT-3. Tree nodes carry their `At`

siftd's fold accepts a capture reference per node, keyed
`("prompt"|"response"|"tool_call", ordinal)`. No production caller can supply one,
because tree nodes carry no address. Each stored event's link back to its captured
line stays empty.

```python
@dataclass
class Prompt:  # likewise Response and ToolCall
    ...
    at: At | None = None  # the record that created the node; the first chunk for a merged response
```

A field, not a side map, so nothing parallel to the tree can drift. This is a
shape change: `IR_VERSION` 2, which changes every key once. Sweep `tree.py:4-6`
("Its fields are unchanged") with it. Size M.

### NEXT-4. Export `stated_key`

`stated_key` (`assembly.py:212-219`) parses `<harness>::<sid>` and the sub-agent
form. It backs `Assembly.key_disagreements` but is not in `__all__`. siftd
re-implements the parse in its own session-id canonicalization, with a strict
xfail test recording where the two differ.

Sketch: add `stated_key` to `__all__` and `docs/api.md`. siftd keeps its own Aider
and whitespace spelling on top. Size XS.

### NEXT-5. A workspace siftd can read before decoding

At capture time siftd derives a workspace per harness by name, to run `git` there:
Aider's parent directory, VS Code's `workspace.json` parsed by hand, Antigravity's
`workspace` fact. The decoded conversations already carry one. Aider's is the
bundle path's directory (`decoders/aider.py:224,261`). VS Code's is read from
`workspace.json` inside the decoder (`decoders/vscode.py:449,702-719`). What is
missing is a value available before decoding, read one way for every harness.

Sketch: `facts["workspace"]` for VS Code (from NEXT-1's declared role) and Aider,
as Antigravity does (`decoders/antigravity_cli.py:523-529`). siftd's special cases
go. Undecided: `Harness.facts` is documented for stores too large or shared to
carry raw (`harness.py:82-84`), and Aider's value derives from the path alone.
Size S.

### NEXT-6. `harnesslog.testing`

siftd's tests hand-write log lines per format, and harnesslog ships no builders to
import instead.

Sketch: stdlib-only line builders for the six line formats
(`testing.claude_code.user(...) -> bytes`), with no Hypothesis import at runtime.
Scope is the builders siftd's suite already duplicates (count unmeasured). siftd
can use it once it pins a release that ships it ([Release hygiene](#release-hygiene)).
Size M.

## Later

Deferred. Each item names the event that revives it.

### LATER-1. Export `jsonl_units` and accept JSON arrays

Speculative. `jsonl_units` makes a JSON array `Malformed` (`assembly.py:840-843`),
and no consumer imports it (siftd imports the package, `decoders`, `records` and
`tree`). The non-agent consumer has feeds whose units are JSON arrays, but it
copies the reader. Revive when a consumer imports `harnesslog.assembly.jsonl_units`,
or when the non-agent consumer reads its JSONL day files itself, not through a
capture store, and wants the library's reader.

### LATER-2. A decoder-free `tail_lines`

A `Follower` without decoding, for plain growing files. It would re-implement the
fork detection a capture store already does, and siftd's live peek gains about
nothing. Revive when the non-agent consumer tails growing day files itself and its
capture store does not cover them.

### LATER-3. Extract a generic line core

`Line`, `At`, `split_lines` and `Follower` as a separate package. The non-agent
consumer does not justify it. The capture store siftd reads from has its own
`Line(address, offset, data, sealed)`, unlike this `Line(n, offset, data)`, and
siftd converts between the two by hand. Revive when a second non-agent consumer
imports `Line`, `At` or `Follower`.

### LATER-4. A shared growing-file rule set

A shared Hypothesis mixin for growing-file rules (append, truncate, replace) failed
the dissolution test. This repo's `FollowerStateMachine` and the capture store's
state machine are near-copies, but the replace and truncate rules are cheaper as a
rule local to the non-agent consumer. Neither harnesslog nor the capture store is
its home, and the capture store refuses it too. Revive when a third implementation
of those rules appears, and then as a dev-only package, not a module of either
library.

### LATER-5. Incremental assembly from a `Follower`

siftd's live peek projects turns from live records with a second, partial
assembler, and its listing decodes each candidate in full. Revive when that
projection disagrees with `assemble` on a golden, or when listing latency is
measured as a problem (unmeasured).

### LATER-6. Resume a `Cursor` without replaying the file

Resume decodes lines `1..next_line-1` silently to rebuild decoder state
(`edge.py:240-244,363`), so it reads the whole file. Avoiding that needs a
decoder-state snapshot per format. Revive when a measured resume of the largest
log a consumer follows is too slow (unmeasured).

### LATER-7. The `records` function shadows the `harnesslog.records` module

`import harnesslog.records as m` binds the function (`__init__.py:9-18`; guide
pitfall 8). `from harnesslog.records import Session` works, and siftd uses it.
Either rename breaks the API. Revive at the next breaking release, or when a
consumer reports it.

## Non-goals reaffirmed

Requests the library refuses, and where each need lives.

| Id | Request | Where it lives | Why |
|---|---|---|---|
| NON-1 | Record types for posts, messages and media | The application's own projection | Records and trees are coding-agent shaped. The one non-agent consumer takes no runtime dependency and needs its own projection |
| NON-2 | `Follower` over files a sync tool renames into place each run | A capture store that re-captures the file and addresses its lines, with a long idle period before it seals a tail still being appended. Otherwise a torn tail is sealed and re-sealed under new addresses | `Follower` treats every inode change as a replacement and resets, even when the new file keeps the old prefix (guide pitfall 5) |
| NON-3 | Capture, durable storage, fsync, erasure | A capture store, or the application's capture layer | The library writes no file of its own ([Scope](DESIGN.md#scope-and-redaction)) |
| NON-4 | `cache_key` as a general "did this raw file change" key | The capture store's generation key, or a derived-data cache's per-function digests | `cache_key` names a decode's inputs and versions. It omits the held tail and raises `NotCacheable` for OpenCode and VS Code |
| NON-5 | Secret patterns beyond the eight prefixes | The application's redaction ratchet | The patterns are a floor the library never applies (`credentials.py:11`). Policy is the application's |
| NON-6 | A protocol so a capture store's line type is accepted as this `Line` | The consumer's conversion | The other type has no `n`, so no protocol covers both. siftd's conversion also peels the held tail and applies its erasure policy, which a protocol would not carry |
| NON-7 | Version-history helpers for a consumer's own extractors | The version check of the cache that stores the extractors' output | The extractors are the consumer's, not decoders. Their versions belong with their output, as `Harness.version` belongs with a decoder's |
| NON-8 | Paged or remote sources, async I/O | The caller's capture layer. `assemble` is pure per bundle | [Scope](DESIGN.md#scope-and-redaction) |
| NON-9 | Titles, summaries, meters, pricing | The application | [Scope](DESIGN.md#scope-and-redaction) |
| NON-10 | `tests/test_purity.py` as an architecture or purity ratchet for a consumer's code | A general architecture-ratchet tool | The test pins this package's own `EDGE` list. Generalizing it is that tool's job |

A request to export a held-tail reader and `Ledger` needs nothing. Both are
exported (`split_lines`, `Ledger` in `__all__`).

## Release hygiene

- **CHANGELOG.** `### 0.1.0` sat under `## [Unreleased]` although `v0.1.0` is
  tagged (tag object `c08b4a5` on `bea96c3`, 2026-12-09). It is now
  `## [0.1.0] - 2026-12-09`. The entry also lists `Cursor`, `from_end` and
  `deleted`, which the tagged code has (`edge.py:149-164,245-247,338-341`).
- **CI and `./dev check` differ.**

  | Step | CI (`.github/workflows/ci.yml`) | `./dev check` |
  |---|---|---|
  | Python | 3.12, 3.13, 3.14 | 3.12 (`./dev setup`) |
  | Ruff | `ruff check .`, no fix (`:32`) | `ruff check src tests examples --fix`: fixes locally what CI fails on |
  | Types | `ty check` (`:35`) | `ty check --error-on-warning src/`: warnings fail only locally |
  | Tests | `pytest`, serial (`:38`) | `pytest tests/ -q -n 4` |
  | Specs | never | `spock test specs/` when `spock` is installed; `specs/follower.spock` holds the bug mutants |
  | Parity | never | never; `./dev parity` with `SIFTD_SRC` and `FROZEN` |
  | Format | never | never |

  Undecided: whether CI should run specs. Dropping `--fix` from `check` and adding
  `--error-on-warning` to CI closes the other gaps.
- **Release guard.** Fixed, unreleased: `publish.yml` fails before building
  unless the ref is the tag `refs/tags/v` plus `project.version` (a branch of
  that name fails) and `__version__` equals it, and `tests/test_invariants.py`
  keeps `__version__` equal to `project.version`. `tests/test_release_guard.py`
  runs the workflow's guard script per ref.
  `ci.yml` checks out with `fetch-depth: 0` for NOW-5.
- **Python floor.** `requires-python >=3.12`. The non-agent consumer declares
  `>=3.11`, which matters only if it takes a runtime dependency. It does not.
- **Publish state.** Verified: the `v0.1.0` tag is on the remote
  (`git ls-remote --tags origin`), and publish run 48448482195 uploaded the
  `harnesslog-0.1.0` wheel and sdist to PyPI on 2026-12-10 01:27 UTC (upload
  response 200). README's `uv add harnesslog` resolves.
- **siftd does not pin the release.** It resolves harnesslog and several other
  dependencies from local editable checkouts, which a CI runner cannot resolve.
  The harnesslog share is a siftd change, `harnesslog>=0.1,<0.2`. Nothing is left
  to do here.
