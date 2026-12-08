"""The non-siftd consumer example runs, and does rex-desk's job with the library reading."""

from __future__ import annotations

import json
import subprocess
import sys

from conftest import ROOT

sys.path.insert(0, str(ROOT / "examples"))

from rexdesk_claude_transcript import Transcript  # noqa: E402

SECRET = "ghp_" + "a1B2c3D4e5F6g7H8i9J0"


def _log(tmp_path):
    path = tmp_path / "-home-me-proj" / "0a1b2c3d" / "subagents" / "agent-a77.jsonl"
    path.parent.mkdir(parents=True)
    units = [
        {"type": "user", "sessionId": "0a1b2c3d", "agentId": "a77", "cwd": "/home/me/proj", "uuid": "u1",
         "timestamp": "2026-12-07T10:00:00Z", "isSidechain": True,
         "message": {"role": "user", "content": f"push with token {SECRET} please"}},
        {"type": "assistant", "sessionId": "0a1b2c3d", "agentId": "a77", "uuid": "a1",
         "timestamp": "2026-12-07T10:00:01Z", "isSidechain": True,
         "message": {"role": "assistant", "model": "claude-x", "id": "m1", "content": [
             {"type": "text", "text": "Running it."},
             {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "git push"}}]}},
        {"type": "user", "sessionId": "0a1b2c3d", "agentId": "a77", "uuid": "u2",
         "timestamp": "2026-12-07T10:00:02Z", "isSidechain": True,
         "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": "done"}]}},
        {"type": "custom-title", "customTitle": "Push the branch", "sessionId": "0a1b2c3d"},
    ]
    data = "".join(json.dumps(u, ensure_ascii=False) + "\n" for u in units).encode()
    path.write_bytes(data)
    return path, data


def test_the_example_builds_rexdesk_items_named_by_byte_offset(tmp_path):
    path, data = _log(tmp_path)
    t = Transcript(path)
    assert t.refresh()
    assert (t.sid, t.parent) == ("0a1b2c3d.a77", "0a1b2c3d")
    kinds = [item["kind"] for item in t.items]
    assert kinds == ["user", "assistant", "tool"]
    for item in t.items:  # the name's offset is where the item's source line starts
        offset = int(item["name"].rsplit("/", 1)[1].split(".")[0])
        assert offset == 0 or data[offset - 1 : offset] == b"\n"
    assert SECRET not in json.dumps(t.items) and "[redacted]" in t.items[0]["text"]
    assert t.items[2]["tool"] == "Bash" and t.items[2]["status"] == "success"  # the log's own name, as rex-desk shows
    assert t.title == "Push the branch"


def test_the_example_drops_sidechain_turns_and_compact_summaries_from_a_parent_log(tmp_path):
    """Neither flag is on the decoder's records; the example reads both from the raw line."""
    path = tmp_path / "-home-me-proj" / "0a1b2c3d.jsonl"
    path.parent.mkdir(parents=True)

    def user(uuid, text, **flags):
        return {"type": "user", "sessionId": "0a1b2c3d", "uuid": uuid, "timestamp": "2026-12-07T10:00:00Z",
                "message": {"role": "user", "content": text}, **flags}

    units = [user("u1", "the person typed this"), user("u2", "a sub-agent's prompt", isSidechain=True),
             user("u3", "This session is being continued...", isCompactSummary=True), user("u4", "and this")]
    path.write_text("".join(json.dumps(u) + "\n" for u in units))
    t = Transcript(path)
    t.refresh()
    assert t.parent is None
    assert [item["text"] for item in t.items] == ["the person typed this", "and this"]


def test_the_example_rereads_when_the_subagent_meta_arrives(tmp_path):
    path, _data = _log(tmp_path)
    t = Transcript(path)
    t.refresh()
    assert "meta" not in t.session()
    path.with_name("agent-a77.meta.json").write_text(json.dumps({"agentType": "Explore", "description": "look"}))
    assert t.refresh()
    assert t.session()["meta"]["agentType"] == "Explore"
    assert [item["kind"] for item in t.items] == ["user", "assistant", "tool"]


def test_the_example_runs_as_a_script(tmp_path):
    path, _data = _log(tmp_path)
    out = subprocess.run(
        [sys.executable, str(ROOT / "examples" / "rexdesk_claude_transcript.py"), str(path)],
        capture_output=True, text=True, check=True,
    )
    shown = json.loads(out.stdout)
    assert shown["session"]["sid"] == "0a1b2c3d.a77" and len(shown["items"]) == 3
