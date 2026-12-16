# API reference

Source at `bea96c3` (v0.1.0). References are `path:line` under `src/harnesslog/`.
The contract is the package's `__all__` and the submodule entries below.
`tests/test_docs.py` fails when `__all__` and this page disagree and when a
submodule entry stops resolving. It does not check that every public submodule
name is listed. Semantics: [DESIGN.md](../DESIGN.md). Task order:
[guide.md](guide.md). `NOW-n`, `NEXT-n` and `LATER-n` are
[ROADMAP.md](../ROADMAP.md) headings.

The library's own exceptions derive from `DecodeError`. A bad caller argument (a
missing or unnameable zone, a bad `Follower` argument) raises `ValueError`.
Reading the primary file raises `OSError`. A malformed side store names no
workspace instead of raising (NOW-3).

| Stage | Names |
|---|---|
| Describe a format | `Harness`, `Decoder`, `SessionKey` |
| Hold the input | `Bundle`, `Line`, `At`, `split_lines` |
| Read from disk (the edge) | `discover`, `open_file`, `read_side`, `read_facts`, `SideCache`, `Follower`, `Cursor` |
| Decode and assemble | `records`, `decode`, `decode_units`, `assemble`, `Assembler`, `Assembly`, `Ledger` |
| Cache | `cache_key`, `inputs`, `IR_VERSION`, `zone`, `parse_zone` |
| Errors | `DecodeError`, `AdapterParseError`, `AssemblyError`, `NotCacheable` |
| Redaction | `CREDENTIAL`, `CREDENTIAL_BYTES` |

`harnesslog.__version__` is `"0.1.0"`. It is not in `__all__`.

## Package `harnesslog`

### `Harness`

`@dataclass(frozen=True) Harness(name, info, version, roots, read, decoder, key, discover, claims, default_session=None, side_inputs=<none>, facts=None, fact_sources=<none>, native=None, tool_aliases={}, lines=True, unit_per_line=True, local_time=False, container=False)` (`harness.py:64-113`).

One log format as a value; built-in ones are `harnesslog.decoders.<format>.HARNESS`.

| Field | Meaning |
|---|---|
| `name` | The id prefix of its conversations' `external_id` (`claude_code`) |
| `info` | `tree.HarnessInfo`, copied onto every `Conversation.harness` |
| `version` | Bump when decoded output changes; enters `cache_key`. Enforced for golden output against the last release (NOW-5) |
| `roots` | Descriptive only: `discover` reads the decoder module's `DEFAULT_LOCATIONS`, never this field (NOW-6) |
| `read(bundle)` | Yields `(Line or None, unit or Malformed)` |
| `decoder(bundle)` | One stateful `Decoder` per bundle |
| `key(path)` | `SessionKey` from the path alone, or `None` |
| `discover(roots or None)` | Candidate paths; touches the filesystem |
| `claims(path)` | Whether the harness would read `path`; exclusive on each harness's own layouts, not elsewhere (NOW-4); may open the file (OpenCode opens SQLite, `decoders/opencode.py:107-118`; NOW-2) |
| `default_session(bundle)` | The `Session` used when the stream states none |
| `side_inputs(path)` | Role to file or directory, from the path alone |
| `facts(path, cache)` / `fact_sources(path)` | Values extracted from shared stores, and the files they come from |
| `native(unit)` | The source's own id for a unit, put on `At.native` |
| `tool_aliases` | Tool name to canonical name, for consumers; the library does not apply it |
| `lines` | False: the reader opens its own source (OpenCode, VS Code); no follow, no cache key |
| `unit_per_line` | False: a unit spans lines (Aider); no follow |
| `local_time` | True: a bundle must carry `tz` (Aider) |
| `container` | siftd's session-dedup strategy; the library does not read it |

Compares by field. Not hashable, because `info` is a mutable `HarnessInfo`. Construction validates nothing.

### `Decoder`

`Protocol` with `decode(unit) -> list[Record]` and, optionally, `finish() -> list[Record]` (`harness.py:32-39`). May keep state between units. `finish()` runs only in `records`/`decode`/`assemble`, never under a `Follower`.

### `SessionKey`

`@dataclass(frozen=True, order=True) SessionKey(harness: str, sid: str, parent: str | None = None)` (`harness.py:42-53`). A session's identity read from its path. For a Claude Code sub-agent `sid` is `<session>.<agent>` and `parent` is `<session>` (`decoders/claude_code.py:116-134`).

### `Bundle`

`@dataclass(frozen=True) Bundle(harness, path: PurePath, lines: tuple[Line, ...] = (), held: bytes = b"", side: Mapping = {}, facts: Mapping = {}, tz: tzinfo | None = None, identity_path: str | None = None)` (`harness.py:116-147`).

Everything one decode may read. `path` is parsed, never opened, for a lines harness. `held` is the unterminated tail, which is not decoded and not in `cache_key`. `side` holds the declared roles (`None` for an absent file). Construction validates nothing: a local-time bundle without `tz` fails later, in `records`, `assemble` or `cache_key`.

- `Bundle.of(harness, path, data=b"", **kw) -> Bundle`: split `data` with `split_lines`; `kw` passes the other fields (`harness.py:138-142`). No filesystem access.
- `bundle.key -> SessionKey | None`: `harness.key(path)` (`harness.py:144-147`).

### `Line`

`@dataclass(frozen=True, slots=True) Line(n: int, offset: int | None, data: bytes | None)` (`lines.py:32-46`). `n` counts from 1; `data` includes its `b"\n"`. A line is erased iff `data is None`; survivors keep `n` and `offset`.

### `At`

`@dataclass(frozen=True, slots=True) At(part: "unit" | "end", unit: int | None, line: int | None, offset: int | None, i: int, native: str | None = None)` (`lines.py:49-70`).

A record's address. `unit` is a decode-order ordinal and shifts when an earlier line is erased; key stored data on `(offset, i)` or `(line, i)`. `line` and `offset` are `None` for OpenCode and VS Code units and for `"end"` records.

### `split_lines`

`split_lines(data: bytes, *, first: int = 1, offset: int = 0) -> tuple[list[Line], bytes]` (`lines.py:73-86`). Splits on `b"\n"` only; returns the complete lines and the held tail. Never raises for bytes.

### `discover`

`discover(harness, roots: Iterable[str | Path] | None = None) -> Iterator[Path]` (`edge.py:74-78`). `harness.discover(roots)` filtered by `harness.claims`. `roots=None` uses the decoder module's defaults (table under `harnesslog.decoders`). OpenCode's `claims` opens any file not named `opencode.db`, and creates `-wal`/`-shm` beside a WAL-mode SQLite file (NOW-2).

### `open_file`

`open_file(harness, path, *, tz=None, cache=None, identity_path=None) -> Bundle` (`edge.py:114-146`).

Reads the source's bytes, its declared side inputs and its facts. `tz` is kept only for a local-time harness; `identity_path` defaults to `str(path.resolve())` for one. For a `lines=False` harness it reads nothing and returns `Bundle(harness, path)`.

Raises `ValueError` for a local-time harness without `tz`; `OSError` from reading the primary file. Missing side files become `None`. Antigravity's fact readers return an empty value on `sqlite3.Error` (`decoders/antigravity_cli.py:570-571,721-722`), which includes a WAL-mode store in a directory it cannot write (NOW-2). They propagate `OSError` from a `history.jsonl` that exists but cannot be read (`:602-605`). Invalid bytes and non-string fields in it cost their line, and a `conversation_summaries.db` row whose `workspace_uris` is not a list led by a readable `file://` URI costs its row (NOW-3).

### `read_side`

`read_side(harness, path) -> dict[str, bytes | dict[str, bytes] | None]` (`edge.py:102-104`). One entry per declared role: a file's bytes, a directory's files (not recursive), or `None` when absent or unreadable.

### `read_facts`

`read_facts(harness, path, cache=None) -> dict[str, object]` (`edge.py:107-111`). `harness.facts(path, cache)`, or `{}` for a harness with none. A fresh `SideCache` per call when `cache` is `None`.

### `SideCache`

`SideCache()`; `get(kind: str, path: Path, load: Callable[[Path], T], *, also: Iterable[PurePath] = ()) -> T` (`edge.py:43-71`).

Returns the memoized `load(path)` while the `(st_ino, st_size, st_mtime_ns)` of `path` and of every `also` file are unchanged; a missing file's signature is `None`. Caller-owned lifetime; no locking; entries are never evicted.

### `Follower`

`Follower(harness, path, *, since=1, from_end=False, cursor=None, tz=None, cache=None)` (`edge.py:167-365`).

- `poll() -> tuple[list[tuple[At, Record, Line | None]], bool]`: records of lines completed since the last poll, and `reset`. On `reset`, drop everything returned before for this path. Non-blocking. Returns `([], reset)` when the file is absent or unreadable.
- `cursor -> Cursor`: position through the last complete line.
- `bundle -> Bundle`: path, side inputs, facts and zone of the current decode (no lines).
- `deleted -> bool`: a previously seen file was absent on the last poll.

Raises `ValueError` in the constructor when the harness is not `lines and unit_per_line`, a local-time harness has no `tz`, `since < 1`, two of `since`/`from_end`/`cursor` are given, or the cursor is inconsistent (`edge.py:218-234`). The constructor and `poll` read facts, so they raise what `read_facts` raises (see `open_file`); `poll` also propagates decoder errors.

Guarantees: identity is `(st_dev, st_ino)` of the opened descriptor (`edge.py:321-324`); a changed identity, a shrink below the consumed offset, a changed side input, or a changed fact resets and re-decodes from line 1, and a replacement sets `since = 1` (`edge.py:325-334`). Records equal a whole-file decode except for `finish()` records and Antigravity's cross-poll step order (`edge.py:197-200`). `from_end=True` decodes the existing file once in the constructor. A `cursor` resume decodes from byte 0 on the first poll and returns lines from `cursor.next_line` on (`edge.py:240-244,363`).

### `Cursor`

`@dataclass(frozen=True) Cursor(device: int | None = None, inode: int | None = None, offset: int = 0, next_line: int = 1, next_unit: int = 0)` (`edge.py:149-164`). Plain ints: persist with `dataclasses.asdict`, restore with `Cursor(**d)`. A cursor whose identity no longer matches resets to line 1 on the first poll.

### `records`

`records(bundle) -> Iterator[tuple[At, Record, Line | None]]` (`assembly.py:888-890`). Every record in decode order, `finish()` records last with `At.part == "end"`. Raises `ValueError` at call time for a local-time bundle without `tz` (`assembly.py:893-897`); otherwise decoder and reader errors while iterating.

Guarantee: every unit yields at least one record; a `Malformed` unit, and a unit the decoder returns nothing for, become `Unknown` (`assembly.py:866-885`).

### `decode`

`decode(units, decoder, *, native=None) -> Iterator[tuple[At, Record, Line | None]]` (`assembly.py:846-863`). `decode_units` followed by `decoder.finish()` if defined. For a caller that produces its own `(line, unit)` pairs, such as `decoders.vscode.read_lenient`.

### `decode_units`

`decode_units(units, decoder, *, native=None, start=0) -> Iterator[...]` (`assembly.py:866-885`). As `decode` without `finish()`, numbering units from `start`; the `Follower` uses it.

### `assemble`

`assemble(bundle) -> Assembly` (`assembly.py:900-927`). Reads, decodes and places every record, then fills `ledger.units`, `ledger.lines`, `ledger.inputs` and `Assembly.key`.

Raises `ValueError` (missing zone); `AssemblyError` for a decoder that returns a non-record, events without any `Session` or default, a conversation with no timestamp, a duplicate model in a session-usage snapshot, or an unbalanced ledger (`assembly.py:378,384,422,432,497`); `AdapterParseError` from the OpenCode and VS Code readers, including any `sqlite3.Error` OpenCode's reader meets (NOW-2).

Guarantees: `ledger.records == ledger.disposed`; the line kinds other than `held` sum to `len(bundle.lines)` (`tests/test_properties.py:187-188`). `started_at`/`ended_at` default to the event times naming the earliest and latest instants, as written; a time with no readable instant counts only when none has one (NOW-7).

### `Assembler`

`Assembler(harness: HarnessInfo, *, default_session: Session | None = None)`; `feed(rec)`; `finish() -> Assembly`; attributes `ledger`, `conversations` (`assembly.py:362-387`). One per source. Use it for records you filtered or produced yourself. `finish()` raises `AssemblyError` as `assemble` does. It returns `Assembly.key` as `None`; `assemble` sets it.

### `Assembly`

`@dataclass Assembly(conversations: list[Conversation], ledger: Ledger, key: SessionKey | None = None)` (`assembly.py:191-209`). `key` is the path's session key: `None` for Aider and OpenCode, set for Antigravity although it is a container (NOW-8 corrected the comment that said otherwise). `key_disagreements -> list[str]`: ids of conversations whose stated key differs from `key`.

### `Ledger`

`@dataclass Ledger(units=0, records=0, dispositions=Counter(), reasons=Counter(), synthesized=0, empty_conversations=0, lines=Counter(), inputs=())` (`assembly.py:137-188`).

`dispositions` counts `(record type name, Disposition)`; `reasons` counts `(Disposition, reason)` for IGNORED, UNKNOWN and ORPHAN. `lines` kinds: `unit`, `malformed`, `erased`, `blank`, `continued`, `unread`, `held`. `inputs` is `cache.inputs(bundle)`. Methods: `record(rec, disposition, reason=None)`, `count(disposition) -> int`, `disposed -> int`, `merge(other)`; `merge` adds counts and leaves `inputs` as they were (`assembly.py:181-188`).

### `cache_key`

`cache_key(bundle) -> str` (`cachekey.py:84-113`). SHA-256 hex over a canonical preimage ([Caching and versioning](../DESIGN.md#caching-and-versioning)).

Raises `NotCacheable` for a `lines=False` harness; `ValueError` for a local-time bundle without `tz`, or a zone `zone()` cannot name.

DESIGN.md claims that equal keys give equal `conversations` and an equal ledger except `lines["held"]`. The tests pin that the key changes with each input it names and ignores the held tail (`tests/test_properties.py:242-274`). No test checks the implication. Across releases it rests on `Harness.version` bumps, which the tests force for golden output only (NOW-5). The docstrings say the same since NOW-8.

### `inputs`

`inputs(bundle) -> tuple[tuple[str, str | None, int], ...]` (`cachekey.py:29-64`). `(role, sha256, size)`: `primary` (live lines), `erased` (erased line numbers, when any), `side:<role>` (sorted; directories hashed as a name-sorted map), `fact:<name>` (canonical JSON). `()` for a `lines=False` harness. Pure.

### `IR_VERSION`

`IR_VERSION = 1` (`cachekey.py:24`). Version of the record and tree shapes; enters every cache key.

### `zone`

`zone(tz) -> list[str | int] | None` (`cachekey.py:116-131`). `["iana", key]` for a keyed `ZoneInfo`, `["offset", microseconds]` for `datetime.timezone`, `None` for `None`. Raises `ValueError` for any other `tzinfo`.

### `parse_zone`

`parse_zone(value) -> tzinfo | None` (`cachekey.py:134-158`). Inverse of `zone`. Raises `ValueError` for another shape, a boolean offset, an unknown IANA key, or an out-of-range offset.

### `DecodeError`

`class DecodeError(Exception)` (`_lift.py:25-26`). Base of the library's own errors.

### `AdapterParseError`

`class AdapterParseError(DecodeError)` (`_lift.py:32-33`). A source matches a harness but cannot be parsed: OpenCode (`decoders/opencode.py:142-325`) and VS Code (`decoders/vscode.py:203-301`). The six line formats never raise it; a bad line is `Malformed`.

### `AssemblyError`

`class AssemblyError(DecodeError)` (`assembly.py:133-134`). Raised by `Assembler.finish` and `assemble`; see `assemble`.

### `NotCacheable`

`class NotCacheable(DecodeError)` (`cachekey.py:80-81`). Raised by `cache_key` for OpenCode and VS Code.

### `CREDENTIAL`

`re.Pattern[str]` (`credentials.py:11`): `glpat-`, `ghp_`, `gho_`, `github_pat_`, `xoxb-`, `xoxp-`, `AKIA`, `sk-ant-` followed by 12 or more of `[A-Za-z0-9_-]`. The library never applies it.

### `CREDENTIAL_BYTES`

`re.Pattern[bytes]` (`credentials.py:12`): the same pattern for raw lines.

## Module `harnesslog.records`

What a decoder emits. Import names from the module (`from harnesslog.records import Session`): `harnesslog.records` as an attribute of the package is the function `records` (LATER-7). All record classes are `@dataclass(frozen=True, kw_only=True)`; placement is in [Assembly placement rules](../DESIGN.md#assembly-placement-rules).

### `Record`

The union of the twelve record types below, excluding `Malformed`.

### `Disposition`

`StrEnum`: `EVENT`, `MERGE`, `PATCH`, `LINEAGE`, `META`, `IGNORED`, `ORPHAN`, `UNKNOWN`. Every record gets exactly one.

### `Session`

`Session(external_id, started_at=None, ended_at=None, infer_end=True, workspace_path=None, branch=None, attributes={}, superseded_external_ids=(), inherited_external_ids=())`. Opens or names a conversation; a different `external_id` closes the current one. `infer_end=False` stops `ended_at` being inferred from event times, so it stays `None` unless a `Session` states it.

### `Meta`

`Meta(at=None, workspace_path=None, branch=None, model=None, provider=None, attributes={})`. Workspace and branch: first wins. Model and provider: context for later responses.

### `PromptRec`

`PromptRec(at, content=[], external_id=None, key=None)`.

### `ResponseRec`

`ResponseRec(at, content=[], external_id=None, key=None, model=None, provider=None, usage=None, usage_details={}, attributes={})`. `usage` is a snapshot; chunks sharing `key` merge.

### `ToolCallRec`

`ToolCallRec(at, name, input, call_id=None, parent_key=None, attributes={})`.

### `ToolResultRec`

`ToolResultRec(at, call_id, result, status="success", attributes={}, final=True)`. Paired by `call_id` wherever the call appears.

### `UsageRec`

`UsageRec(at, usage, usage_details={}, target_key=None)`. An increment; sums.

### `SessionUsageRec`

`SessionUsageRec(totals: list[SessionModelUsage])`. The latest replaces earlier ones.

### `PatchRec`

`PatchRec(at, attributes, target_key=None)`. Late response attributes; later wins.

### `LineageRec`

`LineageRec(at, kind, parent, anchor=None)`. `kind`: `subagent`, `fork`, `resume`, `branch`.

### `Ignored`

`Ignored(reason)`. Deliberately not stored; counted by reason.

### `Unknown`

`Unknown(reason="unrecognized")`. Not recognized; counted.

### `Malformed`

`@dataclass(frozen=True) Malformed(line: int, error: str)`. A reader's unit for an unparseable line; becomes `Unknown(reason="malformed")` without reaching the decoder.

### `CONTENT_REVISION_ATTRIBUTE`

`"content.revision"`. A conversation attribute siftd's ingest reads.

### `CONTENT_SOURCE_ATTRIBUTE`

`"content.source"`. Set by the consumer's ingest, not by a decoder.

## Module `harnesslog.tree`

The assembled tree, lifted from siftd `domain/models.py`. Mutable dataclasses except `SessionModelUsage` and `Lineage`. Nodes carry no `At` (NEXT-3).

### `Conversation`

`Conversation(external_id, harness: HarnessInfo, started_at: str, prompts=[], workspace_path=None, branch=None, ended_at=None, attributes={}, superseded_external_ids=(), inherited_external_ids=(), lineage=(), *, preamble=[], session_usage=[])`. `preamble` and `session_usage` are keyword-only fields, so they come last. `preamble` holds responses that arrived before any prompt.

### `Conversation.turn_count`

Property: `len(prompts)`, plus 1 when there is a preamble.

### `Conversation.parent`

`parent(kind: str) -> Lineage | None`.

### `Prompt`

`Prompt(timestamp, content=[], responses=[], external_id=None, sequence=None)`.

### `Response`

`Response(timestamp, content=[], tool_calls=[], usage=None, model=None, provider=None, external_id=None, attributes={}, sequence=None)`.

### `ToolCall`

`ToolCall(tool_name, input, result=None, status="pending", external_id=None, timestamp=None, attributes={}, sequence=None)`. The assembler adds `attributes["completed_at"]` when the result is dated: UTC ISO 8601, or the source's string when it does not parse.

### `ContentBlock`

`ContentBlock(block_type: str, content: dict)`.

### `Usage`

`Usage(input_tokens=None, output_tokens=None)`.

### `SessionModelUsage`

`@dataclass(frozen=True) SessionModelUsage(model, input_tokens=None, output_tokens=None, cache_read_tokens=None, cache_creation_tokens=None)`. Raises `ValueError` for a blank model or a negative or non-int count.

### `HarnessInfo`

`HarnessInfo(name, source=None, log_format=None, display_name=None)`.

### `Lineage`

`@dataclass(frozen=True) Lineage(kind, parent, anchor=None)`.

### `CONTAINMENT_KINDS`

`frozenset({"subagent"})`: lineage kinds that say where a conversation ran.

### `BILLED_MODEL_ATTRIBUTE`

`"usage.billed_model"`.

### `UNALLOCATED_MODEL_USAGE_ATTRIBUTE`

`"usage.unallocated_model_totals"`.

### `SESSION_COVERED_RESPONSE_ATTRIBUTE`

`"usage.covered_by_session"`.

### `UNALLOCATED_SESSION_USAGE_ATTRIBUTE`

`"usage.unallocated_session_usage"`.

### `MERGED_EXTERNAL_IDS_ATTRIBUTE`

`"merged_external_ids"`: JSON list of later chunks' ids merged into a response.

### `CALL_OCCURRENCE_ATTRIBUTE`

`"call_occurrence"`: rank of a call that reuses an earlier `call_id`; its `external_id` is `<id>:<rank>`.

## Module `harnesslog.assembly`

Importable, not in `__all__`. No compatibility promise.

### `stated_key`

`stated_key(external_id: str) -> SessionKey`. `<harness>::<sid>`, or `<harness>::<session>::agent::<agent>` to sid `<session>.<agent>` with parent `<session>`. siftd reimplements it (NEXT-4).

### `read_jsonl`

`read_jsonl(bundle) -> Iterator[tuple[Line, dict | Malformed]]`. `jsonl_units(bundle.lines)`.

### `jsonl_units`

`jsonl_units(lines) -> Iterator[tuple[Line, dict | Malformed]]`. Skips erased and blank lines; a line that is not UTF-8, not JSON, or not an object is `Malformed`.

## Module `harnesslog.decoders`

Eight modules lifted from siftd, each defining `HARNESS`. Everything else in them is internal.

### `HARNESSES`

Tuple in this order: `claude_code`, `codex_cli`, `pi_agent`, `antigravity_cli`, `aider`, `opencode`, `vscode`, `copilot_cli` (`decoders/__init__.py:19-28`). Not a registry, and not a classifier order: `claims` overlap (guide pitfall 1).

### `claude_code.HARNESS`

`decoders/claude_code.py:635`. Side input `meta`: `<stem>.meta.json` beside every log, which only a sub-agent's has (`:108-110`).

### `codex_cli.HARNESS`

`decoders/codex_cli.py:515`.

### `pi_agent.HARNESS`

`decoders/pi_agent.py:342`.

### `antigravity_cli.HARNESS`

`decoders/antigravity_cli.py:720`. Side input `tasks` (a directory); facts `model` and `workspace` from the root's SQLite stores and `history.jsonl` (`:493-531`).

### `aider.HARNESS`

`decoders/aider.py:337`. `local_time`, not `unit_per_line`, `key` is `None`.

### `opencode.HARNESS`

`decoders/opencode.py:739`. `lines=False`: the decoder opens the database (`read_rows`, `:131-153`).

### `opencode.change_paths`

`change_paths(path) -> tuple[PurePath, ...]` (`decoders/opencode.py:121-128`): the database and its `-wal`, the files whose change means the database may have changed.

### `vscode.HARNESS`

`decoders/vscode.py:741`. `lines=False`; reads `workspace.json` two directories up itself (`:702-719`).

### `vscode.read_lenient`

`read_lenient(bundle) -> Iterator[tuple[Line | None, object]]` (`decoders/vscode.py:182-192`). Every pair is `(None, unit)`; unparseable lines or files become `Malformed`; feed the pairs to `decode`. For a session still being written.

### `copilot_cli.HARNESS`

`decoders/copilot_cli.py:367`.

### Default roots

From each module's `DEFAULT_LOCATIONS`, which `discover(h)` uses when `roots` is `None`.

| Harness | Default roots | Environment |
|---|---|---|
| `claude_code` | `~/.config/claude/projects`, `~/.claude/projects` | none |
| `codex_cli` | `~/.codex/sessions` | none |
| `pi_agent` | `~/.pi/agent/sessions` | none |
| `antigravity_cli` | `~/.gemini/antigravity-cli` | none |
| `aider` | `~/.aider` | none |
| `opencode` | `~/.local/share/opencode` | `$XDG_DATA_HOME/opencode` prepended, `$OPENCODE_DB` overrides; read per call (`opencode.py:86-104`) |
| `vscode` | `workspaceStorage` and `globalStorage` of Code, Code - Insiders, Cursor and Windsurf on macOS, Linux and Windows (24 paths, `vscode.py:64`) | none |
| `copilot_cli` | `~/.copilot/session-state`, `~/.local/state/.copilot/session-state` (`~/AppData/Local/...` on Windows) | `$COPILOT_HOME/session-state` replaces both; read once at import (`copilot_cli.py:46-50`) |
