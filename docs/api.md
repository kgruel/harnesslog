# API reference

The contract is the package's `__all__` plus the submodule entries below. Each
public name, method and property has its own heading, and a submodule's names
are qualified with the module path. `tests/test_docs.py` fails when a public
name has no heading, or a heading names nothing public.
[DESIGN.md](../DESIGN.md) explains the rules behind these names, and the
[guide](guide.md) shows them in use.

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
| Redaction | `CREDENTIAL`, `CREDENTIAL_BYTES`, `git_address` |

`harnesslog.__version__` is `"0.3.0"`. It is not in `__all__`.

## Package `harnesslog`

### `Harness`

`@dataclass(frozen=True) Harness(name, info, version, roots, read, decoder, key, discover, claims, default_session=None, side_inputs=<none>, facts=None, fact_sources=<none>, native=None, tool_aliases={}, lines=True, unit_per_line=True, local_time=False, container=False, journal=None)`.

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
| `claims(path)` | Whether the harness would read `path`, by its layout wherever the root is. OpenCode's opens the file (SQLite). Pi's reads the first line of a file named `<time>_<id>.jsonl` outside `.pi/agent/sessions`, and Claude Code's asks Pi's. The others read only the path |
| `default_session(bundle)` | The `Session` used when the stream states none |
| `side_inputs(path)` | Role to file or directory, from the path alone |
| `facts(path, cache)` / `fact_sources(path)` | Values extracted from shared stores, and the files they come from |
| `native(unit)` | The source's own id for a unit, put on `At.native` |
| `tool_aliases` | Tool name to canonical name, for consumers. The library does not apply it |
| `lines` | False: the reader opens its own source (OpenCode, VS Code). No `Follower`, no cache key |
| `unit_per_line` | False: a unit spans lines (Aider), or a later line can replace one (Pi Roam). No `Follower` |
| `local_time` | True: a bundle must carry `tz` (Aider) |
| `container` | The session-dedup strategy of the caller's store. The library does not read it |
| `journal(path, so_far)` | For a harness whose source is a database (Pi Roam), else `None`: the lines to add to the `Line`s `so_far` made of it before, all of them for none. `open_file` reads the source through it ([Journals](../DESIGN.md#journals)) |

Compares by field. Not hashable. Construction validates nothing.

### `Decoder`

`Protocol`. Turns one raw unit into the records it means. May keep state between units.

#### `Decoder.decode`

`decode(unit) -> list[Record]`. The records of one unit, in order.

A decoder may also define `finish() -> list[Record]`, for what only the end of the stream can produce. It runs only in `records`/`decode`/`assemble`, never under a `Follower`.

### `SessionKey`

`@dataclass(frozen=True, order=True) SessionKey(harness: str, sid: str, parent: str | None = None)`. A session's identity read from its path. For a Claude Code sub-agent `sid` is `<session>.<agent>` and `parent` is `<session>`.

### `Bundle`

`@dataclass(frozen=True) Bundle(harness, path: PurePath, lines: tuple[Line, ...] = (), held: bytes = b"", side: Mapping = {}, facts: Mapping = {}, tz: tzinfo | None = None, identity_path: str | None = None)`.

Everything one decode may read. `held` is the unterminated tail. `side` maps declared roles to contents, `None` for an absent file. Construction validates nothing: a local-time bundle without `tz` fails later, in `records`, `assemble`, or `cache_key`.

#### `Bundle.of`

`Bundle.of(harness, path, data=b"", **kw) -> Bundle`. Splits `data` with `split_lines`. `kw` passes the other fields. No filesystem access.

#### `Bundle.key`

`bundle.key -> SessionKey | None`. `harness.key(path)`.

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

`SideCache()`. No locking. Entries are never evicted.

#### `SideCache.get`

`get(kind: str, path: Path, load: Callable[[Path], T], *, also: Iterable[PurePath] = ()) -> T`.

Returns the memoized `load(path)` while `(st_ino, st_size, st_mtime_ns)` of `path` and every `also` file is unchanged.

### `Follower`

`Follower(harness, path, *, since=1, from_end=False, cursor=None, tz=None, cache=None)`.

Raises `ValueError` in the constructor when the harness is not `lines and unit_per_line`, a local-time harness has no `tz`, `since < 1`, two of `since`, `from_end`, and `cursor` are given, or the cursor is inconsistent. The constructor and `poll` raise what `read_facts` raises, and `poll` raises decoder errors. [Live tailing](../DESIGN.md#live-tailing) gives the reset, resume, and identity rules.

#### `Follower.poll`

`poll() -> tuple[list[tuple[At, Record, Line | None]], bool]`. Records of lines completed since the last poll, and `reset`. Returns `([], reset)` when the file is absent or unreadable.

#### `Follower.cursor`

`cursor -> Cursor`. Position through the last complete line.

#### `Follower.bundle`

`bundle -> Bundle`. Path, side inputs, facts, and zone of the current decode, with no lines.

#### `Follower.deleted`

`deleted -> bool`. A previously seen file was absent on the last poll.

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

### `conversation_lines`

`conversation_lines(bundle) -> dict[str, list[int]]`. Which lines of a journal hold each conversation, by its external id. A store erases these to erase the conversation. The line that names it is left out: it has ids and no text. For a harness with a `journal` ([Journals](../DESIGN.md#journals)).

### `said_again`

`said_again(journal, copy) -> list[int]`. Takes the `Line`s of two journals of one session. The numbers of the lines of `copy` that say of a row what an erased line of `journal` said of it, so that a store can erase them too.

### `Assembler`

`Assembler(harness: HarnessInfo, *, default_session: Session | None = None)`, with attributes `ledger` and `conversations`. One per source, for records you filtered or produced.

#### `Assembler.feed`

`feed(rec)`. Places one record.

#### `Assembler.finish`

`finish() -> Assembly`. Raises `AssemblyError` as `assemble` does, and leaves `Assembly.key` as `None`.

### `Assembly`

`@dataclass Assembly(conversations: list[Conversation], ledger: Ledger, key: SessionKey | None = None)`. `key` is the path's session key, `None` for Aider and OpenCode.

#### `Assembly.key_disagreements`

`key_disagreements -> list[str]`. Ids of conversations that name a session other than `key`, and not an agent of that session.

### `Ledger`

`@dataclass Ledger(units=0, records=0, dispositions=Counter(), reasons=Counter(), synthesized=0, empty_conversations=0, lines=Counter(), inputs=())`.

`dispositions` counts `(record type name, Disposition)`. `reasons` counts `(Disposition, reason)` for `IGNORED`, `UNKNOWN`, and `ORPHAN`. `lines` kinds: `unit`, `malformed`, `erased`, `blank`, `continued`, `unread`, `held`. `inputs` is `inputs(bundle)`.

#### `Ledger.record`

`record(rec, disposition, reason=None)`. Counts one record under `(type name, disposition)`, and `reason` when given.

#### `Ledger.count`

`count(disposition) -> int`. Records with that disposition.

#### `Ledger.disposed`

`disposed -> int`. Records with any disposition.

#### `Ledger.merge`

`merge(other)`. Adds `other`'s counts and keeps `inputs` unchanged.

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

`class AdapterParseError(DecodeError)`. A source matches a harness but cannot be parsed. Raised by the OpenCode and VS Code readers, and by `open_file` for Pi Roam. The six line formats never raise it, because a bad line is `Malformed`.

### `AssemblyError`

`class AssemblyError(DecodeError)`. Raised by `Assembler.finish` and `assemble`. See `assemble` for the causes.

### `NotCacheable`

`class NotCacheable(DecodeError)`. Raised by `cache_key` for OpenCode and VS Code.

### `CREDENTIAL`

`re.Pattern[str]`: `glpat-`, `ghp_`, `gho_`, `github_pat_`, `xoxb-`, `xoxp-`, `AKIA`, `sk-ant-` followed by 12 or more of `[A-Za-z0-9_-]`. The library applies it only in `git_address`, to refuse an address.

### `CREDENTIAL_BYTES`

`re.Pattern[bytes]`: the same pattern for raw lines.

### `git_address`

`git_address(text: str) -> str | None`. The address of a git remote, as `git remote get-url` prints it or a log states it, without its credentials. Runs no git and raises nothing for a `str`.

- Everything before the host is left out, except the user `git` of ssh. So are the query and fragment of an `http` address, and white space around it. The rest is kept as written.
- A path on the machine is given as it is.
- `None` for an address that cannot be cleared for certain: an `@` after the host, a token `CREDENTIAL` knows, a shape it does not know (a remote helper such as `ext::`), or more than 2,048 characters. Treat `None` as "do not store it", not as "there is no remote".

A secret in the path that looks like a folder's name is not seen. The result names the repository and may not be enough to fetch it.

## Module `harnesslog.records`

What a decoder emits. Import names from the module (`from harnesslog.records import Session`): `harnesslog.records` as a package attribute is the function `records` (LATER-7). Record classes are `@dataclass(frozen=True, kw_only=True)`. [Assembly placement rules](../DESIGN.md#assembly-placement-rules) says where each record goes.

### `harnesslog.records.Record`

The union of the twelve record types below, excluding `Malformed`.

### `harnesslog.records.Disposition`

`StrEnum`: `EVENT`, `MERGE`, `PATCH`, `LINEAGE`, `META`, `IGNORED`, `ORPHAN`, `UNKNOWN`.

### `harnesslog.records.Session`

`Session(external_id, started_at=None, ended_at=None, infer_end=True, workspace_path=None, branch=None, attributes={}, superseded_external_ids=(), inherited_external_ids=())`. Opens or names a conversation. A different `external_id` closes the current one. `infer_end=False` stops `ended_at` being inferred from event times, so it stays `None` unless a `Session` states it. `superseded_external_ids` and `inherited_external_ids` accumulate onto the conversation's fields of the same names.

### `harnesslog.records.Meta`

`Meta(at=None, workspace_path=None, branch=None, model=None, provider=None, attributes={})`. Workspace and branch: first wins. Model and provider: context for later responses.

### `harnesslog.records.PromptRec`

`PromptRec(at, content=[], external_id=None, key=None)`.

### `harnesslog.records.ResponseRec`

`ResponseRec(at, content=[], external_id=None, key=None, model=None, provider=None, usage=None, usage_details={}, attributes={})`. `usage` is a snapshot. Chunks sharing `key` merge.

### `harnesslog.records.ToolCallRec`

`ToolCallRec(at, name, input, call_id=None, parent_key=None, attributes={})`.

### `harnesslog.records.ToolResultRec`

`ToolResultRec(at, call_id, result, status="success", attributes={}, final=True)`. Paired by `call_id` wherever the call appears.

### `harnesslog.records.UsageRec`

`UsageRec(at, usage, usage_details={}, target_key=None)`. An increment. Increments sum.

### `harnesslog.records.SessionUsageRec`

`SessionUsageRec(totals: list[SessionModelUsage])`. The latest replaces earlier ones.

### `harnesslog.records.PatchRec`

`PatchRec(at, attributes, target_key=None)`. Late response attributes. The later value wins.

### `harnesslog.records.LineageRec`

`LineageRec(at, kind, parent, anchor=None)`. `kind`: `subagent`, `fork`, `resume`, `branch`. One that names its own conversation is `IGNORED`.

### `harnesslog.records.Ignored`

`Ignored(reason)`. Not stored, and counted by reason.

### `harnesslog.records.Unknown`

`Unknown(reason="unrecognized")`. Not recognized, and counted.

### `harnesslog.records.Malformed`

`@dataclass(frozen=True) Malformed(line: int, error: str)`. A reader's unit for an unparseable line. It becomes `Unknown(reason="malformed")` without reaching the decoder.

### `harnesslog.records.CONTENT_REVISION_ATTRIBUTE`

`"content.revision"`. A conversation attribute a caller's ingest reads.

### `harnesslog.records.CONTENT_SOURCE_ATTRIBUTE`

`"content.source"`. Set by the consumer's ingest, not by a decoder.

## Module `harnesslog.tree`

The assembled tree. Mutable dataclasses except `SessionModelUsage` and `Lineage`. Nodes carry no `At` (NEXT-3).

### `harnesslog.tree.Conversation`

`Conversation(external_id, harness: HarnessInfo, started_at: str, prompts=[], workspace_path=None, branch=None, ended_at=None, attributes={}, superseded_external_ids=(), inherited_external_ids=(), lineage=(), *, preamble=[], session_usage=[])`. `preamble` and `session_usage` are keyword-only and declared last, so `dataclasses.fields`, `astuple` and `repr` follow the signature's order. `preamble` holds responses that arrived before any prompt.

`superseded_external_ids` are ids the conversation was stored under before its decoder re-keyed it. Adopt a stored row under one only when the row holds this conversation's transcript; the id alone claims nothing.

`inherited_external_ids` are ids it was stored under that are another conversation's own id too, such as a forked Codex file an earlier version named by the parent id it restates. A fork holds its parent's prompts, so containment cannot tell the two rows apart: adopt a row under one only when it begins when this conversation begins.

#### `harnesslog.tree.Conversation.turn_count`

Property: `len(prompts)`, plus 1 when there is a preamble.

#### `harnesslog.tree.Conversation.parent`

`parent(kind: str) -> Lineage | None`.

### `harnesslog.tree.Prompt`

`Prompt(timestamp, content=[], responses=[], external_id=None, sequence=None)`.

### `harnesslog.tree.Response`

`Response(timestamp, content=[], tool_calls=[], usage=None, model=None, provider=None, external_id=None, attributes={}, sequence=None)`.

### `harnesslog.tree.ToolCall`

`ToolCall(tool_name, input, result=None, status="pending", external_id=None, timestamp=None, attributes={}, sequence=None)`. The assembler adds `attributes["completed_at"]` when the result is dated: UTC ISO 8601, or the source's string when it does not parse. A call that starts work whose result arrives through later calls carries [`BACKGROUND_TASK_ID_ATTRIBUTE`](#harnesslogtreebackground_task_id_attribute).

### `harnesslog.tree.ContentBlock`

`ContentBlock(block_type: str, content: dict)`.

### `harnesslog.tree.Usage`

`Usage(input_tokens=None, output_tokens=None)`.

### `harnesslog.tree.SessionModelUsage`

`@dataclass(frozen=True) SessionModelUsage(model, input_tokens=None, output_tokens=None, cache_read_tokens=None, cache_creation_tokens=None)`. Raises `ValueError` for a blank model or a negative or non-int count.

### `harnesslog.tree.HarnessInfo`

`HarnessInfo(name, source=None, log_format=None, display_name=None)`.

### `harnesslog.tree.Lineage`

`@dataclass(frozen=True) Lineage(kind, parent, anchor=None)`.

### `harnesslog.tree.CONTAINMENT_KINDS`

`frozenset({"subagent"})`: lineage kinds that say where a conversation ran.

### `harnesslog.tree.BILLED_MODEL_ATTRIBUTE`

`"usage.billed_model"`.

### `harnesslog.tree.UNALLOCATED_MODEL_USAGE_ATTRIBUTE`

`"usage.unallocated_model_totals"`.

### `harnesslog.tree.SESSION_COVERED_RESPONSE_ATTRIBUTE`

`"usage.covered_by_session"`.

### `harnesslog.tree.UNALLOCATED_SESSION_USAGE_ATTRIBUTE`

`"usage.unallocated_session_usage"`.

### `harnesslog.tree.MERGED_EXTERNAL_IDS_ATTRIBUTE`

`"merged_external_ids"`: JSON list of later chunks' ids merged into a response.

### `harnesslog.tree.CALL_OCCURRENCE_ATTRIBUTE`

`"call_occurrence"`: rank of a call that reuses an earlier `call_id`. Its `external_id` is `<id>:<rank>`.

### `harnesslog.tree.GIT_REMOTE_ATTRIBUTE`

`"git_remote"`: a conversation attribute, the address of the repository the session ran in, from the harness's own record. Codex CLI sets it.

It is given as [`git_address`](#git_address) clears it of credentials. An address that cannot be cleared for certain is not given, and is counted as `Ignored` (`session_meta/git:unsafe-address`). The raw line keeps what the log says.

### `harnesslog.tree.BACKGROUND_TASK_ID_ATTRIBUTE`

`"background_task_id"`: the task a tool call starts or reads, the same value on every call of one backgrounded operation. Claude Code sets it on a backgrounded Bash call and its output reads, Antigravity on a backgrounded command.

## Module `harnesslog.assembly`

Importable, not in `__all__`. No compatibility promise.

### `harnesslog.assembly.stated_key`

`stated_key(external_id: str) -> SessionKey`. Parses `<harness>::<sid>`, or `<harness>::<session>::agent::<agent>` to sid `<session>.<agent>` with parent `<session>` (NEXT-4).

### `harnesslog.assembly.read_jsonl`

`read_jsonl(bundle) -> Iterator[tuple[Line, dict | Malformed]]`. `jsonl_units(bundle.lines)`.

### `harnesslog.assembly.jsonl_units`

`jsonl_units(lines) -> Iterator[tuple[Line, dict | Malformed]]`. Skips erased and blank lines. A line that is not UTF-8, not JSON, or not an object is `Malformed`.

## Module `harnesslog.decoders`

Nine modules, each defining `HARNESS`. A module's `__all__` names its public
entries below. Everything else in them is internal.

### `harnesslog.decoders.HARNESSES`

Tuple in this order: `claude_code`, `codex_cli`, `pi_agent`, `antigravity_cli`, `aider`, `opencode`, `vscode`, `copilot_cli`, `pi_roam`. Not a registry, and not a classifier order, because a file in another harness's folder can have two claimants ([Local invariants](../DESIGN.md#local-invariants)).

### `harnesslog.decoders.claude_code.HARNESS`

Side input `meta`: `<stem>.meta.json`, which only a sub-agent's log has.

Conversation attribute `title` is the last `ai-title`, which Claude Code generates. `custom_title` is the last `custom-title`, the name the person gave the session. Each keeps its own key, so a later `ai-title` does not replace a custom title.

Conversation attribute `continued_in` is the id of the session a fork carried this one into, spelled as an `external_id`. That session's own log may be absent. When it is present, it states the link back as `fork` lineage.

Response attribute `away_summary` is a recap written for a person who had been away, on the response it follows. It is not a turn: no request the logs record holds it.

### `harnesslog.decoders.codex_cli.HARNESS`

A user message Codex wrote itself, such as a skill's text, is a prompt with `meta_text` blocks. `meta_source` names the marker it opens with, or the kind Codex states for it.

`branch` and conversation attribute [`git_remote`](#harnesslogtreegit_remote_attribute) are those of the log's own `session_meta`. One it restates from the session it was forked from does not count.

Conversation attribute `goal` is the last objective the thread was set to work toward.

A `function_call_output` with a name and no `call_id` is a prompt, not a tool result: text from outside the thread, in `meta_text` blocks whose `meta_source` is `<namespace>.<name>`.

### `harnesslog.decoders.pi_agent.HARNESS`

Conversation attribute `title` is the last name the session was given, by a person or an extension. It is `""` after the name was cleared.

A session's parent is `subagent` lineage when the log's first prompt carries the sub-agent extension's tag, and `fork` lineage when the log holds entries older than its header. When it shows neither, or both, conversation attribute `parent_session` is the parent's id, spelled as an `external_id`, and says nothing about the relation.

### `harnesslog.decoders.antigravity_cli.HARNESS`

Side input `tasks` (a directory). Facts `model` and `workspace`, from the root's SQLite stores and `history.jsonl`. The fact readers return an empty value on `sqlite3.Error`, propagate `OSError` from an unreadable `history.jsonl`, and skip a bad line or row.

### `harnesslog.decoders.aider.HARNESS`

`local_time`, not `unit_per_line`, and `key` is `None`.

### `harnesslog.decoders.opencode.HARNESS`

`lines=False`: the decoder opens the database.

### `harnesslog.decoders.opencode.change_paths`

`change_paths(path) -> tuple[PurePath, ...]`: the database and its `-wal`, whose change means the database may have changed.

### `harnesslog.decoders.vscode.HARNESS`

`lines=False`. Reads `workspace.json` two directories up.

### `harnesslog.decoders.vscode.read_lenient`

`read_lenient(bundle) -> Iterator[tuple[Line | None, object]]`. Yields `(None, unit)` pairs for `decode`. An unparseable line or file becomes `Malformed`. For a session still being written.

### `harnesslog.decoders.copilot_cli.HARNESS`

### `harnesslog.decoders.pi_roam.HARNESS`

The source is a database, and is read as a journal of it: its rows as lines ([Journals](../DESIGN.md#journals)). `open_file(HARNESS, path)` makes the journal of the session at `path` as it stands. `Bundle.of(HARNESS, path, data)` reads one you kept, where `path` is the session's (its folder names the session). Both decode alike, and both have a cache key. `unit_per_line` is False, because a later line can replace an earlier one, so there is no `Follower`.

One file is one session. Its first conversation is `pi_roam::<session>`. Every subagent and every fork in it is a conversation `pi_roam::<session>::agent::<id>`, linked by lineage records. A fork holds only what was said in it, and its lineage names the last entry it shares with its parent (`anchor`).

What to know when you read the tree:

- A person's words are `text` blocks. All other text is a `meta_text` block. Whatever a person did not put there, an image too, has a `meta_source` that says who or what did: `agent` (another session's agent), `conversation` (an agent of this session), `subagent` (a subagent's report), `plugin`, `chat`, `mention`, or the kind of the entry, such as `pi.compaction` (a summary), `pi.reset` (a handoff's note), or `pi.canvas.send`. A block said by someone has `sender`, the harness's own record of who.
- `workspace_path` is the folder the agent's tools ran in, on the machine they ran on, as the conversation's first request said it. That machine may not be the one the file is on. The conversation attribute `machine` is the name people gave it.
- The conversation attribute `agent_name` is a subagent's name. The names of the session, its project, and its provider are not in the file. A response's `provider` is the provider's id. The system prompt (a `pi.system` entry, `IGNORED`) names the session's and the project's ids, in its section `where`.
- Not shown, and counted as `IGNORED` in the ledger: people's chat with each other (an agent gets it with the next prompt, and it is shown there). Not in the journal at all: inputs still in the queue, and an answer still being written.

### `harnesslog.decoders.pi_roam.journal`

`journal(path, so_far=()) -> bytes`. The lines to add to the journal `so_far`, an iterable of `Line`, so that it says what the session's database says now. All of them without `so_far`, and none when there is nothing new. A row whose line was erased from `so_far` is not written again until it changes. It reads the database and its `-wal` as bytes: it takes no lock, creates no file, and sees committed state only. Raises `AdapterParseError` for a file that is not a session's store, for a layout later than the ones it knows (store versions 1 to 4), and for a store that changes faster than it can be read.

### `harnesslog.decoders.pi_roam.LEFT_OUT`

The kinds of document a journal does not have, because they change with every step and say nothing the entries and tasks do not: what is under way, what waits in the queue, and marks of how far something got. The last line of each capture counts them (`left_out`), and the rows of the store's own tables.

### Formats and default roots

`discover(h)` with no roots reads each module's `DEFAULT_LOCATIONS`.

| Harness | Default roots (environment) | Unit | Session key from the path |
|---|---|---|---|
| `claude_code` | `~/.config/claude/projects`, `~/.claude/projects` | JSON line | `<session>`, or `<session>.<agent>` with parent `<session>` for `<session>/subagents/**/agent-<id>.jsonl` |
| `codex_cli` | `~/.codex/sessions`. Reads `rollout-*.jsonl`, and in a root that is not under a `sessions` folder `rollout-<time>-<uuid>.jsonl` | JSON line | UUID ending `rollout-<time>-<uuid>.jsonl` |
| `pi_agent` | `~/.pi/agent/sessions`. In a root not under `.pi/agent/sessions`, reads `<time>_<id>.jsonl` that begins with a `session` header | JSON line | UUID after `<time>_` |
| `antigravity_cli` | `~/.gemini/antigravity-cli`. Reads `brain/<id>/.system_generated/logs/transcript_full.jsonl` or `transcript.jsonl` | step line, in step order | `<id>` |
| `copilot_cli` | `~/.copilot/session-state` and `~/.local/state/.copilot/session-state` (`~/AppData/Local/.copilot/session-state` on Windows). `$COPILOT_HOME/session-state` replaces both, read per call. Reads `session-state/<id>/events.jsonl` in any root | JSON line | `<id>` |
| `aider` | `~/.aider`. Reads `.aider.chat.history.md` | markdown construct, spans lines | none |
| `opencode` | `~/.local/share/opencode` (`$XDG_DATA_HOME/opencode` prepended, `$OPENCODE_DB` overrides, read per call). Reads `opencode.db` | row | none |
| `pi_roam` | `~/.local/share/pi/pis`, `~/Library/Application Support/Pi/pis`, `~/AppData/Local/Pi/pis` (`$XDG_DATA_HOME/pi/pis` prepended when absolute, read per call). Reads `<pi>/workers/<id>/store.sqlite`. A root may also be one Pi's own folder | journal line | `<id>` |
| `vscode` | `workspaceStorage` and `globalStorage` of Code, Code - Insiders, Cursor, and Windsurf on macOS, Linux, and Windows. Reads `chatSessions/*.json` and `*.jsonl` | session header, then one request | file stem |
