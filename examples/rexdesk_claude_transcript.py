"""A consumer that is not siftd: rex-desk's Claude Code transcript, over harnesslog.

rex-desk tails each Claude Code log and builds display items: what the person
typed, what the assistant said, and each tool call with its result. It names
every item ``ev:<agent>/<sid>/<offset>.<i>``, the i-th event read from the
source line at byte ``offset``, and redacts credentials from what it shows.
Today it reads and classifies the JSONL itself (``rexdesk/adapters/claude.py``).
This example does the same job with the library doing the reading:

- :class:`~harnesslog.Follower` tails the log and hands over ``(At, Record, Line)``;
- the session key (``sid``, and ``parent`` for a sub-agent) comes from the path;
- the sub-agent's ``meta.json`` is a side input the follower reads and watches;
- a title the decoder does not decode (``custom-title``) is read from the raw line;
- tool names go through the harness's own aliases; text through ``CREDENTIAL``.

It is not rex-desk's adapter and does not change rex-desk. Run it on a log:
``python examples/rexdesk_claude_transcript.py <path-to-session.jsonl>``.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from harnesslog import CREDENTIAL, At, Follower, Line
from harnesslog.decoders.claude_code import HARNESS
from harnesslog.records import Meta, PromptRec, Record, ResponseRec, ToolCallRec, ToolResultRec
from harnesslog.tree import ContentBlock

AGENT = "claude-code"


def redact(text: str) -> str:
    return CREDENTIAL.sub("[redacted]", text)


def text_of(blocks: list[ContentBlock]) -> str:
    return "\n\n".join(
        b.content["text"] for b in blocks if b.block_type == "text" and isinstance(b.content.get("text"), str)
    )


class Transcript:
    """One session's display items, kept current by :meth:`refresh`."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        key = HARNESS.key(self.path)
        self.sid = key.sid
        self.parent = key.parent
        self.follower = Follower(HARNESS, self.path)
        self._clear()

    def _clear(self) -> None:
        self.items: list[dict] = []
        self.title: str | None = None
        self._calls: dict[str, dict] = {}
        self._events: dict[int | None, int] = {}

    def refresh(self) -> bool:
        """Read what was written since the last refresh. True when anything changed."""
        records, reset = self.follower.poll()
        if reset:  # the log was replaced, or its meta.json changed: what was shown no longer stands
            self._clear()
        for at, rec, line in records:
            self._ingest(at, rec, line)
        return bool(records) or reset

    def session(self) -> dict:
        out: dict[str, Any] = {"agent": AGENT, "sid": self.sid, "title": self.title}
        if self.parent:
            out["parent"] = self.parent
            meta = self.follower.bundle.side.get("meta")
            if isinstance(meta, bytes):
                try:
                    out["meta"] = json.loads(meta)
                except ValueError:
                    pass
        return out

    def _name(self, at: At) -> str:
        i = self._events.get(at.offset, 0)
        self._events[at.offset] = i + 1
        return f"ev:{AGENT}/{self.sid}/{at.offset}.{i}"

    def _ingest(self, at: At, rec: Record, line: Line | None) -> None:
        if isinstance(rec, PromptRec):
            text = text_of(rec.content)
            if text:
                self.items.append({"name": self._name(at), "kind": "user", "text": redact(text), "ts": rec.at})
        elif isinstance(rec, ResponseRec):
            text = text_of(rec.content)
            if text:
                self.items.append({"name": self._name(at), "kind": "assistant", "text": redact(text), "ts": rec.at})
        elif isinstance(rec, ToolCallRec):
            item = {
                "name": self._name(at),
                "kind": "tool",
                "tool": HARNESS.tool_aliases.get(rec.name, rec.name),
                "input": json.loads(redact(json.dumps(rec.input))),
                "status": "running",
                "ts": rec.at,
            }
            self.items.append(item)
            if rec.call_id:
                self._calls[rec.call_id] = item
        elif isinstance(rec, ToolResultRec):
            item = self._calls.get(rec.call_id)
            if item is not None:
                item["status"] = rec.status
                item["result"] = redact(json.dumps(rec.result, ensure_ascii=False))
        elif isinstance(rec, Meta) and rec.attributes.get("title"):
            self.title = rec.attributes["title"]  # ai-title, which the decoder decodes
        elif line is not None:
            # A unit the decoder does not decode is still here, raw: rex-desk reads custom titles from it.
            try:
                raw = json.loads(line.data)
            except ValueError:
                return
            if isinstance(raw, dict) and raw.get("type") == "custom-title" and raw.get("customTitle"):
                self.title = str(raw["customTitle"])


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__.strip().splitlines()[0], file=sys.stderr)
        print("usage: rexdesk_claude_transcript.py <session.jsonl>", file=sys.stderr)
        return 2
    transcript = Transcript(Path(argv[1]))
    transcript.refresh()
    print(json.dumps({"session": transcript.session(), "items": transcript.items}, indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
