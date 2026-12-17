# API reference

The contract is the package's `__all__` plus the submodule entries below.
`tests/test_docs.py` fails when `__all__` and this page disagree, and when a
submodule entry stops resolving. [DESIGN.md](../DESIGN.md) explains the rules
behind these names, and the [guide](guide.md) shows them in use.

The library's own exceptions derive from `DecodeError`. A bad caller argument
raises `ValueError`. Reading a primary file raises `OSError`.

| Stage | Names |
|---|---|
| Describe a format | `Harness`, `Decoder`, `SessionKey` |
| Hold the input | `Bundle`, `Line`, `At`, `split_lines` |
| Read from disk | `discover`, `open_file`, `read_side`, `read_facts`, `SideCache`, `Follower`, `Cursor` |
| Decode and assemble | `records`, `decode`, `decode_units`, `assemble`, `Assembler`, `Assembly`, `Ledger` |
| Cache | `cache_key`, `inputs`, `IR_VERSION`, `zone`, `parse_zone` |
| Errors | `DecodeError`, `AdapterParseError`, `AssemblyError`, `NotCacheable` |
| Redaction | `CREDENTIAL`, `CREDENTIAL_BYTES` |

`harnesslog.__version__` is `"0.1.0"`. It is not in `__all__`.

## Package `harnesslog`

### `Harness`

`@dataclass(frozen=True) Harness(name, info, version, roots, read, decoder, key, discover, claims, default_session=None, side_inputs=<none>, facts=None, fact_sources=<none>, native=None, tool_aliases={}, lines=True, unit_per_line=True, local_time=False, container=False)`.

One log format as a value. Built-in ones are `harnesslog.decoders.<format>.HARNESS`.

| Field | Meaning |
|---|---|
| `name` | The id prefix of its conversations' `external_id` (`claude_code`) |
| `info` | `tree.HarnessInfo`, copied onto every `Conversation.harness` |
| `version` | Bump when decoded output changes. Enters `cache_key` |
| `roots` | Not read by `discover` (NOW-6) |
| `read(bundle)` | Yields `(Line or None, unit or Malformed)` |
| `decoder(bundle)` | One stateful `Decoder` per bundle |
| `key(path)` | `SessionKey` from the path alone, or `None` |
| `discover(roots or None)` | Candidate paths. Touches the filesystem |
| `claims(path)` | Whether the harness would read `path`. May open the file (OpenCode opens SQLite) |
| `default_session(bundle)` | The `Session` used when the stream states none |
| `side_inputs(path)` | Role to file or directory, from the path alone |
| `facts(path, cache)` / `fact_sources(path)` | Values extracted from shared stores, and the files they come from |
| `native(unit)` | The source's own id for a unit, put on `At.native` |
| `tool_aliases` | Tool name to canonical name, for consumers. The library does not apply it |
| `lines` | False: the reader opens its own source (OpenCode, VS Code). No `Follower`, no cache key |
| `unit_per_line` | False: a unit spans lines (Aider). No `Follower` |
| `local_time` | True: a bundle must carry `tz` (Aider) |
| `container` | The session-dedup strategy of the caller's store. The library does not read it |

Compares by field. Not hashable. Construction validates nothing.

### `Decoder`

`Protocol` with `decode(unit) -> list[Record]` and, optionally, `finish() -> list[Record]`. May keep state between units. `finish()` runs only in `records`/`decode`/`assemble`, never under a `Follower`.

### `SessionKey`

`@dataclass(frozen=True, order=True) SessionKey(harness: str, sid: str, parent: str | None = None)`. A session's identity read from its path. For a Claude Code sub-agent `sid` is `<session>.<agent>` and `parent` is `<session>`.

### `Bundle`

`@dataclass(frozen=True) Bundle(harness, path: PurePath, lines: tuple[Line, ...] = (), held: bytes = b"", side: Mapping = {}, facts: Mapping = {}, tz: tzinfo | None = None, identity_path: str | None = None)`.

Everything one decode may read. `held` is the unterminated tail. `side` maps declared roles to contents, `None` for an absent file. Construction validates nothing: a local-time bundle without `tz` fails later, in `records`, `assemble`, or `cache_key`.

- `Bundle.of(harness, path, data=b"", **kw) -> Bundle`: splits `data` with `split_lines`. `kw` passes the other fields. No filesystem access.
- `bundle.key -> SessionKey | None`: `harness.key(path)`.

### `Line`

`@dataclass(frozen=True, slots=True) Line(n: int, offset: int | None, data: bytes | None)`. `n` counts from 1, and `data` includes its `b"\n"`. A line is erased when `data is None`.

### `At`

`@dataclass(frozen=True, slots=True) At(part: "unit" | "end", unit: int | None, line: int | None, offset: int | None, i: int, native: str | None = None)`.

A record's address ([Addressing](../DESIGN.md#addressing)).

### `split_lines`

`split_lines(data: bytes, *, first: int = 1, offset: int = 0) -> tuple[list[Line], bytes]`. Splits on `b"\n"` only. Returns the complete lines and the held tail. Never raises for bytes.

### `discover`

`discover(harness, roots: Iterable[str | Path] | None = None) -> Iterator[Path]`. `harness.discover(roots)` filtered by `harness.claims`. `roots=None` uses the decoder module's defaults ([Formats and default roots](#formats-and-default-roots)).

### `open_file`

`open_file(harness, path, *, tz=None, cache=None, identity_path=None) -> Bundle`.

Reads the source's bytes, side inputs, and facts. `tz` is kept only for a local-time harness, and for one `identity_path` defaults to `str(path.resolve())`. A `lines=False` harness reads nothing and returns `Bundle(harness, path)`.

Raises `ValueError` for a local-time harness without `tz`, and `OSError` from the primary file. A missing side file is `None`. A malformed side store names no workspace instead of raising ([Local invariants](../DESIGN.md#local-invariants)).

### `read_side`

`read_side(harness, path) -> dict[str, bytes | dict[str, bytes] | None]`. One entry per declared role: a file's bytes, a directory's files (not recursive), or `None` when absent or unreadable.

### `read_facts`

`read_facts(harness, path, cache=None) -> dict[str, object]`. `harness.facts(path, cache)`, or `{}` for a harness with none. A fresh `SideCache` per call when `cache` is `None`.

### `SideCache`

`SideCache()`; `get(kind: str, path: Path, load: Callable[[Path], T], *, also: Iterable[PurePath] = ()) -> T`.

Returns the memoized `load(path)` while `(st_ino, st_size, st_mtime_ns)` of `path` and every `also` file is unchanged. No locking. Entries are never evicted.

### `Follower`

`Follower(harness, path, *, since=1, from_end=False, cursor=None, tz=None, cache=None)`.

- `poll() -> tuple[list[tuple[At, Record, Line | None]], bool]`: records of lines completed since the last poll, and `reset`. Returns `([], reset)` when the file is absent or unreadable.
- `cursor -> Cursor`: position through the last complete line.
- `bundle -> Bundle`: path, side inputs, facts, and zone of the current decode, with no lines.
- `deleted -> bool`: a previously seen file was absent on the last poll.

Raises `ValueError` in the constructor when the harness is not `lines and unit_per_line`, a local-time harness has no `tz`, `since < 1`, two of `since`, `from_end`, and `cursor` are given, or the cursor is inconsistent. The constructor and `poll` raise what `read_facts` raises, and `poll` raises decoder errors. [Live tailing](../DESIGN.md#live-tailing) gives the reset, resume, and identity rules.

### `Cursor`

`@dataclass(frozen=True) Cursor(device: int | None = None, inode: int | None = None, offset: int = 0, next_line: int = 1, next_unit: int = 0)`. Plain ints. Persist with `dataclasses.asdict`, restore with `Cursor(**d)`.

### `records`

`records(bundle) -> Iterator[tuple[At, Record, Line | None]]`. Every record in decode order, `finish()` records last with `At.part == "end"`. Raises `ValueError` at call time for a local-time bundle without `tz`, and decoder and reader errors while iterating.

### `decode`

`decode(units, decoder, *, native=None) -> Iterator[tuple[At, Record, Line | None]]`. `decode_units` followed by `decoder.finish()` if defined. For a caller that produces its own `(line, unit)` pairs, such as `decoders.vscode.read_lenient`.

### `decode_units`

`decode_units(units, decoder, *, native=None, start=0) -> Iterator[...]`. As `decode` without `finish()`, numbering units from `start`. The `Follower` uses it.

### `assemble`

`assemble(bundle) -> Assembly`. Reads, decodes, and places every record, then fills the ledger and `Assembly.key`.

Raises `ValueError` for a missing zone. `AssemblyError` for a decoder that returns a non-record, events without any `Session` or default, a conversation with no timestamp, a duplicate model in a session-usage snapshot, or an unbalanced ledger. `AdapterParseError` from the OpenCode and VS Code readers, including any `sqlite3.Error` OpenCode's reader meets.

### `Assembler`

`Assembler(harness: HarnessInfo, *, default_session: Session | None = None)`; `feed(rec)`; `finish() -> Assembly`; attributes `ledger`, `conversations`. One per source, for records you filtered or produced. `finish()` raises `AssemblyError` as `assemble` does, and leaves `Assembly.key` as `None`.

### `Assembly`

`@dataclass Assembly(conversations: list[Conversation], ledger: Ledger, key: SessionKey | None = None)`. `key` is the path's session key, `None` for Aider and OpenCode. `key_disagreements -> list[str]`: ids of conversations whose stated key differs from `key`.

### `Ledger`

`@dataclass Ledger(units=0, records=0, dispositions=Counter(), reasons=Counter(), synthesized=0, empty_conversations=0, lines=Counter(), inputs=())`.

`dispositions` counts `(record type name, Disposition)`. `reasons` counts `(Disposition, reason)` for `IGNORED`, `UNKNOWN`, and `ORPHAN`. `lines` kinds: `unit`, `malformed`, `erased`, `blank`, `continued`, `unread`, `held`. `inputs` is `inputs(bundle)`. Methods: `record(rec, disposition, reason=None)`, `count(disposition) -> int`, `disposed -> int`, `merge(other)`. `merge` adds counts and keeps `inputs` unchanged.

### `cache_key`

`cache_key(bundle) -> str`. SHA-256 hex over a canonical preimage ([Caching and versioning](../DESIGN.md#caching-and-versioning)).

Raises `NotCacheable` for a `lines=False` harness, and `ValueError` for a local-time bundle without `tz`, or a zone `zone()` cannot name.

[Caching and versioning](../DESIGN.md#caching-and-versioning) states what equal keys promise and what the tests check.

### `inputs`

`inputs(bundle) -> tuple[tuple[str, str | None, int], ...]`. `(role, sha256, size)` per input, as listed in [Caching and versioning](../DESIGN.md#caching-and-versioning). `()` for a `lines=False` harness.

### `IR_VERSION`

`IR_VERSION = 1`. Version of the record and tree shapes. Enters every cache key.

### `zone`

`zone(tz) -> list[str | int] | None`. `["iana", key]` for a keyed `ZoneInfo`, `["offset", microseconds]` for `datetime.timezone`, `None` for `None`. Raises `ValueError` for any other `tzinfo`.

### `parse_zone`

`parse_zone(value) -> tzinfo | None`. Inverse of `zone`. Raises `ValueError` for another shape, a boolean offset, an unknown IANA key, or an out-of-range offset.

### `DecodeError`

`class DecodeError(Exception)`. Base of the library's own errors.

### `AdapterParseError`

`class AdapterParseError(DecodeError)`. A source matches a harness but cannot be parsed. Raised by the OpenCode and VS Code readers. The six line formats never raise it, because a bad line is `Malformed`.

### `AssemblyError`

`class AssemblyError(DecodeError)`. Raised by `Assembler.finish` and `assemble`. See `assemble` for the causes.

### `NotCacheable`

`class NotCacheable(DecodeError)`. Raised by `cache_key` for OpenCode and VS Code.

### `CREDENTIAL`

`re.Pattern[str]`: `glpat-`, `ghp_`, `gho_`, `github_pat_`, `xoxb-`, `xoxp-`, `AKIA`, `sk-ant-` followed by 12 or more of `[A-Za-z0-9_-]`. The library never applies it.

### `CREDENTIAL_BYTES`

`re.Pattern[bytes]`: the same pattern for raw lines.

## Module `harnesslog.records`

What a decoder emits. Import names from the module (`from harnesslog.records import Session`): `harnesslog.records` as a package attribute is the function `records` (LATER-7). Record classes are `@dataclass(frozen=True, kw_only=True)`. [Assembly placement rules](../DESIGN.md#assembly-placement-rules) says where each record goes.

### `Record`

The union of the twelve record types below, excluding `Malformed`.

### `Disposition`

`StrEnum`: `EVENT`, `MERGE`, `PATCH`, `LINEAGE`, `META`, `IGNORED`, `ORPHAN`, `UNKNOWN`.

### `Session`

`Session(external_id, started_at=None, ended_at=None, infer_end=True, workspace_path=None, branch=None, attributes={}, superseded_external_ids=(), inherited_external_ids=())`. Opens or names a conversation. A different `external_id` closes the current one. `infer_end=False` stops `ended_at` being inferred from event times, so it stays `None` unless a `Session` states it. `superseded_external_ids` and `inherited_external_ids` accumulate onto the conversation's fields of the same names.

### `Meta`

`Meta(at=None, workspace_path=None, branch=None, model=None, provider=None, attributes={})`. Workspace and branch: first wins. Model and provider: context for later responses.

### `PromptRec`

`PromptRec(at, content=[], external_id=None, key=None)`.

### `ResponseRec`

`ResponseRec(at, content=[], external_id=None, key=None, model=None, provider=None, usage=None, usage_details={}, attributes={})`. `usage` is a snapshot. Chunks sharing `key` merge.

### `ToolCallRec`

`ToolCallRec(at, name, input, call_id=None, parent_key=None, attributes={})`.

### `ToolResultRec`

`ToolResultRec(at, call_id, result, status="success", attributes={}, final=True)`. Paired by `call_id` wherever the call appears.

### `UsageRec`

`UsageRec(at, usage, usage_details={}, target_key=None)`. An increment. Increments sum.

### `SessionUsageRec`

`SessionUsageRec(totals: list[SessionModelUsage])`. The latest replaces earlier ones.

### `PatchRec`

`PatchRec(at, attributes, target_key=None)`. Late response attributes. The later value wins.

### `LineageRec`

`LineageRec(at, kind, parent, anchor=None)`. `kind`: `subagent`, `fork`, `resume`, `branch`.

### `Ignored`

`Ignored(reason)`. Not stored, and counted by reason.

### `Unknown`

`Unknown(reason="unrecognized")`. Not recognized, and counted.

### `Malformed`

`@dataclass(frozen=True) Malformed(line: int, error: str)`. A reader's unit for an unparseable line. It becomes `Unknown(reason="malformed")` without reaching the decoder.

### `CONTENT_REVISION_ATTRIBUTE`

`"content.revision"`. A conversation attribute a caller's ingest reads.

### `CONTENT_SOURCE_ATTRIBUTE`

`"content.source"`. Set by the consumer's ingest, not by a decoder.

## Module `harnesslog.tree`

The assembled tree. Mutable dataclasses except `SessionModelUsage` and `Lineage`. Nodes carry no `At` (NEXT-3).

### `Conversation`

`Conversation(external_id, harness: HarnessInfo, started_at: str, prompts=[], workspace_path=None, branch=None, ended_at=None, attributes={}, superseded_external_ids=(), inherited_external_ids=(), lineage=(), *, preamble=[], session_usage=[])`. `preamble` and `session_usage` are keyword-only fields, so they come last. `preamble` holds responses that arrived before any prompt.

`superseded_external_ids` are ids the conversation was stored under before its decoder re-keyed it. Adopt a stored row under one only when the row holds this conversation's transcript; the id alone claims nothing.

`inherited_external_ids` are ids it was stored under that are another conversation's own id too, such as a forked Codex file an earlier version named by the parent id it restates. A fork holds its parent's prompts, so containment cannot tell the two rows apart: adopt a row under one only when it begins when this conversation begins.

### `Conversation.turn_count`

Property: `len(prompts)`, plus 1 when there is a preamble.

### `Conversation.parent`

`parent(kind: str) -> Lineage | None`.

### `Prompt`

`Prompt(timestamp, content=[], responses=[], external_id=None, sequence=None)`.

### `Response`

`Response(timestamp, content=[], tool_calls=[], usage=None, model=None, provider=None, external_id=None, attributes={}, sequence=None)`.

### `ToolCall`

`ToolCall(tool_name, input, result=None, status="pending", external_id=None, timestamp=None, attributes={}, sequence=None)`. The assembler adds `attributes["completed_at"]` when the result is dated: UTC ISO 8601, or the source's string when it does not parse. A call that starts work whose result arrives through later calls carries `attributes["background_task_id"]`, the same value on every call of that operation: Claude Code's backgrounded Bash and its output reads, Antigravity's backgrounded command.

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

`"call_occurrence"`: rank of a call that reuses an earlier `call_id`. Its `external_id` is `<id>:<rank>`.

## Module `harnesslog.assembly`

Importable, not in `__all__`. No compatibility promise.

### `stated_key`

`stated_key(external_id: str) -> SessionKey`. Parses `<harness>::<sid>`, or `<harness>::<session>::agent::<agent>` to sid `<session>.<agent>` with parent `<session>` (NEXT-4).

### `read_jsonl`

`read_jsonl(bundle) -> Iterator[tuple[Line, dict | Malformed]]`. `jsonl_units(bundle.lines)`.

### `jsonl_units`

`jsonl_units(lines) -> Iterator[tuple[Line, dict | Malformed]]`. Skips erased and blank lines. A line that is not UTF-8, not JSON, or not an object is `Malformed`.

## Module `harnesslog.decoders`

Eight modules, each defining `HARNESS`. Everything else in them is internal.

### `HARNESSES`

Tuple in this order: `claude_code`, `codex_cli`, `pi_agent`, `antigravity_cli`, `aider`, `opencode`, `vscode`, `copilot_cli`. Not a registry, and not a classifier order, because claims overlap ([Local invariants](../DESIGN.md#local-invariants)).

### `claude_code.HARNESS`

Side input `meta`: `<stem>.meta.json`, which only a sub-agent's log has.

### `codex_cli.HARNESS`

### `pi_agent.HARNESS`

### `antigravity_cli.HARNESS`

Side input `tasks` (a directory). Facts `model` and `workspace`, from the root's SQLite stores and `history.jsonl`. The fact readers return an empty value on `sqlite3.Error`, propagate `OSError` from an unreadable `history.jsonl`, and skip a bad line or row.

### `aider.HARNESS`

`local_time`, not `unit_per_line`, and `key` is `None`.

### `opencode.HARNESS`

`lines=False`: the decoder opens the database.

### `opencode.change_paths`

`change_paths(path) -> tuple[PurePath, ...]`: the database and its `-wal`, whose change means the database may have changed.

### `vscode.HARNESS`

`lines=False`. Reads `workspace.json` two directories up.

### `vscode.read_lenient`

`read_lenient(bundle) -> Iterator[tuple[Line | None, object]]`. Yields `(None, unit)` pairs for `decode`. An unparseable line or file becomes `Malformed`. For a session still being written.

### `copilot_cli.HARNESS`

### Formats and default roots

`discover(h)` with no roots reads each module's `DEFAULT_LOCATIONS`.

| Harness | Default roots (environment) | Unit | Session key from the path |
|---|---|---|---|
| `claude_code` | `~/.config/claude/projects`, `~/.claude/projects` | JSON line | `<session>`, or `<session>.<agent>` with parent `<session>` for `<session>/subagents/**/agent-<id>.jsonl` |
| `codex_cli` | `~/.codex/sessions` | JSON line | UUID ending `rollout-<time>-<uuid>.jsonl` |
| `pi_agent` | `~/.pi/agent/sessions` | JSON line | UUID after `<time>_` |
| `antigravity_cli` | `~/.gemini/antigravity-cli`. Reads `brain/<id>/.system_generated/logs/transcript_full.jsonl` or `transcript.jsonl` | step line, in step order | `<id>` |
| `copilot_cli` | `~/.copilot/session-state` and `~/.local/state/.copilot/session-state` (`~/AppData/Local/.copilot/session-state` on Windows). `$COPILOT_HOME/session-state` replaces both, read once at import. Reads `<id>/events.jsonl` | JSON line | `<id>` |
| `aider` | `~/.aider`. Reads `.aider.chat.history.md` | markdown construct, spans lines | none |
| `opencode` | `~/.local/share/opencode` (`$XDG_DATA_HOME/opencode` prepended, `$OPENCODE_DB` overrides, read per call). Reads `opencode.db` | row | none |
| `vscode` | `workspaceStorage` and `globalStorage` of Code, Code - Insiders, Cursor, and Windsurf on macOS, Linux, and Windows. Reads `chatSessions/*.json` and `*.jsonl` | session header, then one request | file stem |
