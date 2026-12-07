"""Ported from siftd ``tests/adapters/test_pi_agent_edges.py`` (siftd commit 692be278).

Imports go through ``siftd_shim``, which reads a siftd ``Source`` as a library
bundle. Tests of what stays in siftd (peek, storage, git, ingest bookkeeping) are
not ported: none.
"""

from pathlib import Path

from siftd_shim import SiftdModule, Source, adapt

from harnesslog.decoders import pi_agent as _pi_agent

pi_agent = SiftdModule(_pi_agent)


def test_can_handle_rejects_non_jsonl_suffix():
    assert not pi_agent.can_handle(Source(kind="file", location=Path("/tmp/.pi/agent/sessions/s.log")))


def test_parse_sets_started_at_from_non_session_timestamp(tmp_path):
    # harnesslog: the units are written to a file rather than patched into ``read`` (a harness is a value).
    import json

    path = tmp_path / "s.jsonl"
    path.write_text("".join(json.dumps(u) + "\n" for u in [
        {"type": "model_change", "timestamp": "2026-01-02T03:04:05", "modelId": "m"},
        {"type": "message", "timestamp": "2026-01-02T03:04:06", "message": {"role": "user", "content": [{"type": "text", "text": "hi"}]}},
        {"type": "message", "timestamp": "2026-01-02T03:04:07", "message": {"role": "assistant", "model": "m", "content": [{"type": "text", "text": "yo"}]}},
    ]))
    conv = list(adapt(pi_agent).parse(Source(kind="file", location=path)))[0]
    assert conv.started_at == "2026-01-02T03:04:05"
