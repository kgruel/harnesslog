"""Records about a session rather than in it: lineage, titles, recaps, goals and bookkeeping.

Each property puts such records anywhere in a log and compares the assembled
conversation with the one the log gives without them. All text is made up.
"""

from __future__ import annotations

import copy
import json

import pytest
from conftest import BY_NAME
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from harnesslog import Bundle, assemble, git_address
from harnesslog.assembly import Assembly
from harnesslog.records import Disposition
from harnesslog.tree import GIT_REMOTE_ATTRIBUTE, Conversation

CLAUDE, CODEX, PI = BY_NAME["claude_code"], BY_NAME["codex_cli"], BY_NAME["pi_agent"]
TS = "2026-12-07T10:00:00.000Z"
OWN = "s1"

_SETTINGS = settings(max_examples=80, deadline=None, suppress_health_check=[HealthCheck.too_slow])


def _assemble(harness, path: str, units: list[dict]) -> Assembly:
    return assemble(Bundle.of(harness, path, b"".join(json.dumps(u).encode() + b"\n" for u in units)))


def _claude(units: list[dict]) -> Assembly:
    return _assemble(CLAUDE, f"projects/-w/{OWN}.jsonl", units)


def _only(assembly: Assembly) -> Conversation:
    (conversation,) = assembly.conversations
    return conversation


def _reasons(assembly: Assembly, disposition: Disposition) -> dict[str, int]:
    return {reason: n for (d, reason), n in assembly.ledger.reasons.items() if d == disposition}


def _without(conversation: Conversation, *, attributes: tuple[str, ...] = (), lineage: bool = False) -> Conversation:
    """``conversation`` less the facts a property adds on purpose, wherever they sit."""
    bare = copy.deepcopy(conversation)
    if lineage:
        bare.lineage = ()
    responses = [*bare.preamble, *(r for p in bare.prompts for r in p.responses)]
    for holder in (bare, *responses):
        for name in attributes:
            holder.attributes.pop(name, None)
    return bare


def _user(n: int, **extra) -> dict:
    return {"type": "user", "sessionId": OWN, "uuid": f"u{n}", "timestamp": TS,
            "message": {"role": "user", "content": f"ask {n}"}, **extra}


def _reply(n: int) -> dict:
    return {"type": "assistant", "sessionId": OWN, "uuid": f"a{n}", "timestamp": TS,
            "message": {"role": "assistant", "id": f"m{n}", "model": "m", "content": [
                {"type": "text", "text": f"answer {n}"},
                {"type": "tool_use", "id": f"t{n}", "name": "Bash", "input": {"command": "ls"}}]}}


_talk = st.lists(st.sampled_from(["user", "meta", "reply"]), min_size=1, max_size=6).map(
    lambda kinds: [_reply(n) if k == "reply" else _user(n, **({"isMeta": True} if k == "meta" else {}))
                   for n, k in enumerate(kinds)]
)


def _mixed(draw, talk: list[dict], extra: list[dict]) -> list[dict]:
    """``talk`` and ``extra``, each in its own order, interleaved."""
    takes = draw(st.permutations([True] * len(talk) + [False] * len(extra)))
    left, right = iter(talk), iter(extra)
    return [next(left) if take else next(right) for take in takes]


# --- Claude Code: lineage


_ids = st.sampled_from([OWN, "p1", "p2", None])
_vias = st.sampled_from(["fork", "resume", "clear", "compact", "launch", "not-seen-yet", ["fork"], {}, 1])
_derivations = st.lists(
    st.tuples(st.sampled_from(["claude_code_session", "unknown"]), _ids, _vias), min_size=1, max_size=4
)


def _derived_from(entries) -> dict:
    return {"type": "derived-from", "v": 1, "sessionId": OWN,
            "sessions": [{"type": t, "id": i, "via": v} for t, i, v in entries]}


def _forked_from(rows) -> str | None:
    """The parent, from the rules alone: the last fork a row names is its own, and the first row to name another counts."""
    for entries in rows:
        named = [i for t, i, v in entries if v == "fork" and t == "claude_code_session" and i]
        if named and named[-1] != OWN:
            return named[-1]
    return None


@_SETTINGS
@given(st.data(), _talk, st.lists(_derivations, max_size=3), st.lists(_ids, max_size=2))
def test_a_session_is_linked_to_its_fork_parent_and_never_to_itself(data, talk, rows, targets):
    extra = [_derived_from(entries) for entries in rows]
    extra += [{"type": "continued-in", "sessionId": OWN, "timestamp": TS, "continuedInSessionId": t} for t in targets]
    assembly = _claude(_mixed(data.draw, talk, extra))
    conversation = _only(assembly)

    parent = _forked_from(rows)
    assert [(link.kind, link.parent) for link in conversation.lineage] == (
        [("fork", f"claude_code::{parent}")] if parent else []
    )
    others = [t for t in targets if t not in (OWN, None)]
    assert conversation.attributes.get("continued_in") == (f"claude_code::{others[-1]}" if others else None)
    assert _without(conversation, attributes=("continued_in",), lineage=True) == _only(_claude(talk))
    named = sum(n for (kind, d), n in assembly.ledger.dispositions.items()
                if kind in ("LineageRec", "Ignored", "Unknown", "Meta"))
    assert named == sum(map(len, rows)) + len(targets)  # one record for each session a row names


def test_a_fork_starts_from_its_parents_list_and_its_own_fork_is_the_last():
    inherited = [("claude_code_session", "grandparent", "clear"), ("claude_code_session", "older", "fork")]
    own = [("claude_code_session", "parent", "fork"), ("claude_code_session", "parent", "resume")]
    again = [*inherited, *own, ("claude_code_session", OWN, "compact")]
    assembly = _claude([_derived_from([*inherited, *own]), _user(0), _reply(1), _derived_from(again)])
    (link,) = _only(assembly).lineage
    assert (link.kind, link.parent) == ("fork", "claude_code::parent")
    assert _reasons(assembly, Disposition.UNKNOWN) == {}


@pytest.mark.parametrize("entry", [
    ("claude_code_session", "elsewhere", "resume"),
    ("claude_code_session", "elsewhere", "launch"),
    ("claude_code_session", "elsewhere", "not-seen-yet"),
    ("unknown", "elsewhere", "fork"),
    ("claude_code_session", "elsewhere", None),
])
def test_a_derivation_nothing_explains_stays_unknown(entry):
    assembly = _claude([_derived_from([entry]), _user(0)])
    assert _only(assembly).lineage == ()
    assert _reasons(assembly, Disposition.UNKNOWN) == {f"derived-from:{entry[2]}": 1}


def test_a_copied_continued_in_names_no_successor():
    """A fork copies its parent's records. Copied with the parent's id, the record names the log it is now in."""
    copied = {"type": "continued-in", "sessionId": "parent", "timestamp": TS, "continuedInSessionId": OWN}
    assembly = _claude([copied, _user(0)])
    assert "continued_in" not in _only(assembly).attributes
    assert _reasons(assembly, Disposition.IGNORED) == {"continued-in:self": 1}


# --- Claude Code: recaps


@_SETTINGS
@given(st.data(), _talk, st.integers(0, 3))
def test_a_recap_is_kept_on_the_response_it_follows(data, talk, count):
    extra = [{"type": "system", "subtype": "away_summary", "sessionId": OWN, "timestamp": TS, "content": f"recap {i}"}
             for i in range(count)]
    units = _mixed(data.draw, talk, extra)
    expected: dict[str, str] = {}
    early = 0
    latest = None
    for unit in units:
        if unit["type"] == "assistant":
            latest = f"claude_code::{unit['uuid']}"
        elif unit["type"] == "system":
            if latest is None:
                early += 1
            else:
                expected[latest] = unit["content"]
    assembly = _claude(units)
    conversation = _only(assembly)
    responses = [*conversation.preamble, *(r for p in conversation.prompts for r in p.responses)]
    assert {r.external_id: r.attributes["away_summary"] for r in responses if "away_summary" in r.attributes} == expected
    assert _reasons(assembly, Disposition.IGNORED).get("system:away_summary:no-response", 0) == early
    assert assembly.ledger.count(Disposition.ORPHAN) == 0
    assert _without(conversation, attributes=("away_summary",)) == _only(_claude(talk))


# --- Bookkeeping


_CLAUDE_BOOKKEEPING = [
    {"type": "session-owner", "accountUuid": "x", "organizationUuid": "y"},
    {"type": "api-request-route", "provider": "x", "credential": "y"},
    {"type": "data-flow-records", "v": 1, "records": [{"response_id": "x", "listed": ["y"]}]},
    {"type": "data-flow-incomplete", "v": 1, "codes": [9]},
    {"type": "tools-used", "tools": ["Bash"]},
    {"type": "system", "subtype": "scheduled_task_fire", "content": "x", "prompt": "y", "timestamp": TS},
]


@_SETTINGS
@given(st.data(), _talk, st.lists(st.sampled_from(_CLAUDE_BOOKKEEPING), max_size=6))
def test_claude_bookkeeping_changes_only_the_ledger(data, talk, extra):
    assembly = _claude(_mixed(data.draw, talk, extra))
    assert assembly.conversations == _claude(talk).conversations
    assert assembly.ledger.count(Disposition.UNKNOWN) == 0
    assert sum(_reasons(assembly, Disposition.IGNORED).values()) == len(extra)


@_SETTINGS
@given(st.data(), _talk, st.sets(st.integers(0, 7)))
def test_a_started_call_adds_no_call_and_is_counted_when_its_block_is_missing(data, talk, started):
    extra = [{"type": "call-started", "sessionId": OWN, "timestamp": TS, "toolUseId": f"t{n}", "name": "Bash",
              "input": {"command": "ls"}} for n in sorted(started)]
    assembly = _claude(_mixed(data.draw, talk, extra))
    assert assembly.conversations == _claude(talk).conversations
    written = {n for n, unit in enumerate(talk) if unit["type"] == "assistant"}
    reasons = _reasons(assembly, Disposition.IGNORED)
    assert reasons.get("call-started", 0) == len(started)
    assert reasons.get("call-started:no-tool_use", 0) == len(started - written)


def _item(**payload) -> dict:
    return {"type": "response_item", "timestamp": TS, "payload": payload}


def _codex(units: list[dict]) -> Assembly:
    return _assemble(CODEX, "sessions/rollout-s1.jsonl", units)


_CODEX_META = {"type": "session_meta", "timestamp": TS, "payload": {"id": "s1", "cwd": "/w"}}
_codex_talk = st.lists(st.sampled_from(["user", "assistant"]), min_size=1, max_size=5).map(
    lambda roles: [_CODEX_META, *(_item(type="message", role=r, content=[{"type": "input_text", "text": f"{r} {n}"}])
                                  for n, r in enumerate(roles))]
)


@_SETTINGS
@given(st.data(), _codex_talk, st.lists(st.sampled_from([
    _item(type="additional_tools", role="developer", tools=[{"type": "namespace", "name": "x"}]),
    _item(type="configuration_update", reasoning={"effort": "high"}),
]), max_size=4))
def test_codex_bookkeeping_changes_only_the_ledger(data, talk, extra):
    assembly = _codex(_mixed(data.draw, talk, extra))
    assert assembly.conversations == _codex(talk).conversations
    assert assembly.ledger.count(Disposition.UNKNOWN) == 0


# --- Codex: who wrote a user message


_HARNESS_TEXT = {
    "# AGENTS.md instructions for /w\n\nrules": "AGENTS.md",
    "<environment_context>\n<cwd>/w</cwd>\n</environment_context>": "environment_context",
    "<skill>\n<name>demo</name>\n</skill>": "skill",
    '<codex_internal_context source="goal">\nkeep going\n</codex_internal_context>': "codex_internal_context",
    "<goal_context>\nkeep going\n</goal_context>": "goal_context",
    "<user_shell_command>\n<command>ls</command>\n</user_shell_command>": "user_shell_command",
    '<hook_prompt hook_run_id="h1">check it</hook_prompt>': "hook_prompt",
    "<external_ci_status>green</external_ci_status>": "external_ci_status",
    "<agent_message_board_notification>x</agent_message_board_notification>": "agent_message_board_notification",
    "Warning: apply_patch was requested via exec_command. Use the apply_patch tool instead of exec_command.": "warning",
}
_PERSONS_TEXT = [
    "fix the test",
    "<skill> is a tag I do not know",
    "<skill>demo</skill> what does this do?",
    "<div>\n</div>",
    "look at <skill>demo</skill>",
    '<codex_internal_context source="user_goal">\nUser set the goal: "ship"\n</codex_internal_context>',
    "<send_user_message_question_reply>yes</send_user_message_question_reply>",
    "Warning: apply_patch was requested via exec_command.\nWhy do I see this?",
]


@pytest.mark.parametrize(("stated", "decides"), [
    (None, None),
    (["unknown"], None),
    (["realtime_conversation.delegation"], None),
    (["user.text", "user.text"], None),  # not one kind for each content item
    ("user.text", None),
    (["user.text"], "person"),
    (["user.goal"], "person"),
    (["skills.selected_skill_instructions"], "harness"),
    (["a_kind.not_seen_yet"], "harness"),
])
@pytest.mark.parametrize("text", [*_HARNESS_TEXT, *_PERSONS_TEXT])
def test_the_stated_kind_says_who_wrote_a_message_and_the_text_only_where_it_does_not(text, stated, decides):
    metadata = {} if stated is None else {"internal_chat_message_metadata_passthrough": {"content_item_kinds": stated}}
    message = _item(type="message", role="user", content=[{"type": "input_text", "text": text}], **metadata)
    (prompt,) = _only(_codex([_CODEX_META, message])).prompts
    (block,) = prompt.content
    marker = _HARNESS_TEXT.get(text)
    if decides == "person" or (decides is None and marker is None):
        assert (block.block_type, block.content) == ("text", {"text": text})
    else:
        assert block.block_type == "meta_text"
        assert block.content == {"meta_text": text, "meta_source": marker or stated[0]}


# --- Codex: the repository a session ran in


_CLEAN_ADDRESSES = [
    "https://git.example/team/repo.git",
    "https://git.example:8443/team/repo",
    "ssh://git@git.example:2222/team/repo.git",
    "git@git.example:team/repo.git",
    "git@[2001:db8::1]:team/repo.git",
    "git.example:team/repo.git",
    "git://git.example/repo",
    "file:///srv/git/repo.git",
    "/srv/git/a repo@home",
    "../repo",
    "C:\\git\\repo",
]


@pytest.mark.parametrize("address", _CLEAN_ADDRESSES)
def test_an_address_without_credentials_is_kept_as_it_is(address):
    assert git_address(address) == address


@pytest.mark.parametrize(("address", "shown"), [
    ("https://user:token@git.example/team/repo.git", "https://git.example/team/repo.git"),
    ("https://token@git.example/team/repo.git", "https://git.example/team/repo.git"),
    ("https://git.example/repo?access_token=token#token", "https://git.example/repo"),
    ("ssh://git:token@git.example/repo", "ssh://git@git.example/repo"),
    ("HTTPS://git.example/repo?access_token=token", "HTTPS://git.example/repo"),
    ("https://user:token/repo", None),
    ("https://git.example/" + "a" * 3000, None),
    ("somebody@git.example:repo", "git.example:repo"),
    ("https://user:to/ken@git.example/repo", None),
    ("https://token/@git.example/repo", None),
    ("//user:token@git.example/repo", None),
    ("https://git.example/ghp_abcdefghijklmnop/repo", None),
    ("ext::ssh -i key git.example", None),
    ("not an address", None),
    ("a@" * 5000, None),
])
def test_an_address_loses_its_credentials_or_is_not_given(address, shown):
    assert git_address(address) == shown


@settings(max_examples=600, deadline=None)
@given(
    st.sampled_from(["https://", "http://", "ssh://", "HTTPS://", "git+ssh://", "file://", "ext::https://", "//", ""]),
    st.sampled_from(["", "u", "git", "USER"]),
    st.lists(st.sampled_from([*"/@:?#%[]\\ ~.\n", "LEFT", "RIGHT", "7"]), max_size=6).map("".join),
    st.sampled_from(["/team/repo.git", ":team/repo.git", ":22/repo", "/repo?x=1", ""]),
)
def test_no_part_of_a_password_is_left(scheme, user, middle, rest):
    shown = git_address(f"{scheme}{user}:LEFT{middle}RIGHT@git.example{rest}")
    assert shown is None or not any(part in shown for part in ("LEFT", "RIGHT", "USER"))
    assert shown is None or git_address(shown) == shown


_GIT = st.sampled_from([
    None, "text", {}, {"commit_hash": "c"}, {"branch": "topic"}, {"branch": ""}, {"branch": 1, "repository_url": 1},
    {"branch": "main", "repository_url": "https://user:token@git.example/repo.git"},
    {"repository_url": "git@git.example:other.git"}, {"repository_url": "https://user:to/ken@git.example/repo"},
])


@_SETTINGS
@given(_codex_talk, _GIT, st.lists(_GIT, max_size=2))
def test_a_codex_session_has_its_own_branch_and_remote_and_not_its_parents(talk, own, restated):
    meta, *rest = talk
    parents = [{**meta, "payload": {**meta["payload"], "id": f"parent{i}", "git": git}} for i, git in enumerate(restated)]
    assembly = _codex([{**meta, "payload": {**meta["payload"], "git": own}}, *parents, *rest])
    conversation = _only(assembly)
    stated = own if isinstance(own, dict) else {}
    branch, remote = stated.get("branch"), stated.get("repository_url")
    assert conversation.branch == (branch if branch in ("topic", "main") else None)
    shown = {"https://user:token@git.example/repo.git": "https://git.example/repo.git",
             "git@git.example:other.git": "git@git.example:other.git"}.get(remote)
    assert conversation.attributes == ({GIT_REMOTE_ATTRIBUTE: shown} if shown else {})
    unsafe = _reasons(assembly, Disposition.IGNORED).get("session_meta/git:unsafe-address", 0)
    assert unsafe == (1 if remote and not shown else 0)
    without = _only(_codex([meta, *({**p, "payload": {**p["payload"], "git": None}} for p in parents), *rest]))
    conversation.branch = None
    assert _without(conversation, attributes=(GIT_REMOTE_ATTRIBUTE,)) == without


# --- Codex: input shaped as a tool result, and the thread's goal


@pytest.mark.parametrize("output", ["the goal", [{"type": "input_text", "text": "the goal"}]])
@pytest.mark.parametrize(("source", "named"), [
    ({"name": "goal_objective", "namespace": "agent"}, "agent.goal_objective"),
    ({"name": "goal_objective"}, "goal_objective"),
])
def test_an_output_that_answers_no_call_is_an_injected_prompt(output, source, named):
    assembly = _codex([_CODEX_META, _item(type="function_call_output", output=output, **source),
                       _item(type="message", role="assistant", content=[{"type": "output_text", "text": "on it"}])])
    (prompt,) = _only(assembly).prompts
    (block,) = prompt.content
    assert (block.block_type, block.content["meta_text"], block.content["meta_source"]) == ("meta_text", "the goal", named)
    assert "text" not in block.content and len(prompt.responses) == 1


@pytest.mark.parametrize("payload", [
    {"type": "function_call_output", "output": "x"},
    {"type": "custom_tool_call_output", "output": "x", "name": "n"},
])
def test_an_output_with_no_call_id_that_names_no_source_stays_unknown(payload):
    assembly = _codex([_CODEX_META, _item(type="message", role="user", content="go"), _item(**payload)])
    assert _reasons(assembly, Disposition.UNKNOWN) == {f"response_item/{payload['type']}:no-call_id": 1}


@_SETTINGS
@given(st.data(), _codex_talk, st.lists(st.sampled_from(["", "first goal", "second goal"]), max_size=3))
def test_the_last_goal_is_the_conversations(data, talk, goals):
    extra = [{"type": "event_msg", "timestamp": TS, "payload": {
        "type": "thread_goal_updated", "threadId": "s1", "goal": {"objective": g, "status": "active"}}} for g in goals]
    conversation = _only(_codex(_mixed(data.draw, talk, extra)))
    stated = [g for g in goals if g]
    assert conversation.attributes.get("goal") == (stated[-1] if stated else None)
    assert _without(conversation, attributes=("goal",)) == _only(_codex(talk))


# --- Pi: the session it came from


_PI_ID = "0a1b2c3d-0000-7000-8000-000000000001"
_PI_PARENTS = {
    None: None,
    f"/home/a/.pi/agent/sessions/--w--/2026-12-06T09-00-00-000Z_{_PI_ID}.jsonl": _PI_ID,
    f"C:\\Users\\a\\.pi\\agent\\sessions\\--w--\\2026-12-06T09-00-00-000Z_{_PI_ID}.jsonl": _PI_ID,
    "/w/2026-12-06T09-00-00-000Z_my_own-id.2.jsonl": "my_own-id.2",
    "/w/2026-12-06T09-00-00-000Z_s1.jsonl": "s1",
    "/w/notes.jsonl": None,
    "/w/2026-12-06T09-00-00-000Z_.jsonl": None,
}
_TAG = 'You are an agent.\n\n<active_agent name="demo"/>\n'


@_SETTINGS
@given(st.sampled_from(list(_PI_PARENTS)), st.booleans(),
       st.sampled_from([None, "preamble", "project_context", "later prompt", "user"]))
def test_pi_states_only_the_relation_the_log_shows(path, copied, tag):
    """A sub-agent is folded under its parent and erased with it, so nothing less than the tag its extension writes counts."""
    def units(parent):
        header = {"type": "session", "version": 3, "id": "s1", "timestamp": TS, "cwd": "/w"}
        system = {"role": "system", "sections": {"preamble": "p", **({tag: _TAG} if tag in ("preamble", "project_context") else {})}}
        entries = [
            {"type": "model_change", "id": "e1", "timestamp": "2026-12-06T08:00:00.000Z" if copied else TS},
            {"type": "message", "id": "e2", "timestamp": "2026-12-06T08:00:01.000Z" if copied else TS, "message": system},
            {"type": "label", "id": "e3", "timestamp": "2026-12-06T08:00:02.000Z" if copied else TS, "targetId": "e2"},
            {"type": "message", "id": "e4", "timestamp": TS,
             "message": {"role": "user", "content": _TAG if tag == "user" else "hi"}},
        ]
        if tag == "later prompt":
            entries.append({"type": "message", "id": "e5", "timestamp": TS,
                            "message": {"role": "system", "sections": {"preamble": _TAG}}})
        return [{**header, **({} if parent is None else {"parentSession": parent})}, *entries]

    log = ".pi/agent/sessions/--w--/s1.jsonl"
    conversation = _only(_assemble(PI, log, units(path)))
    parent = _PI_PARENTS[path]
    linked = parent is not None and parent != "s1"
    relation = {(True, False): "subagent", (False, True): "fork"}.get((tag == "preamble", copied)) if linked else None
    assert [(k.kind, k.parent, k.anchor) for k in conversation.lineage] == (
        [(relation, f"pi_agent::{parent}", "e2" if relation == "fork" else None)] if relation else []
    )
    assert conversation.attributes.get("parent_session") == (f"pi_agent::{parent}" if linked and not relation else None)
    assert _without(conversation, attributes=("parent_session",), lineage=True) == _only(_assemble(PI, log, units(None)))


# --- Pi: the session's name


@_SETTINGS
@given(st.data(), st.lists(st.sampled_from([" first ", "second", "", None]), max_size=4))
def test_pi_keeps_the_last_name_and_an_empty_one_clears_it(data, names):
    talk = [{"type": "session", "id": "s1", "timestamp": TS, "cwd": "/w"},
            {"type": "message", "id": "e1", "timestamp": TS, "message": {"role": "user", "content": "hi"}}]
    extra = [{"type": "session_info", "id": f"n{i}", "timestamp": TS, **({} if name is None else {"name": name})}
             for i, name in enumerate(names)]
    path = ".pi/agent/sessions/--w--/s1.jsonl"
    assembly = _assemble(PI, path, _mixed(data.draw, talk, extra))
    conversation = _only(assembly)
    assert conversation.attributes.get("title") == ((names[-1] or "").strip() if names else None)
    assert _without(conversation, attributes=("title",)) == _only(_assemble(PI, path, talk))
    assert assembly.ledger.count(Disposition.UNKNOWN) == 0
