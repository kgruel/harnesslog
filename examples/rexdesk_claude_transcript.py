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
- what the decoder does not keep is read from the raw line: a ``custom-title``,
  and the ``isSidechain`` and ``isCompactSummary`` flags rex-desk filters on;
- tool names stay the log's own, as rex-desk shows them; text goes through ``CREDENTIAL``.

It is the design's sketch (lib-harness section 7) made runnable, not a port of
rex-desk's adapter, and it does not change rex-desk. What the port would still
carry, because the library leaves it to the consumer:

- rex-desk's display folds: ``clean_user_text``, the "Context compacted" note,
  interrupted-request notes, AskUserQuestion answers, the ExitPlanMode label,
  consecutive tool grouping, tool-result events, and the session's cwd, model
  (without ``<synthetic>``) and start;
- a second parse of each user and assistant line, for the flags above, which
  the decoder's records do not carry;
- the sub-agent's ``meta.json`` read from ``follower.bundle``: a follower runs no
  ``finish()``, so the decoder's sidecar records never arrive;
- every line parsed: rex-desk skips ``api-request``, ``data-flow`` and
  ``file-history`` lines by byte prefix, and the library has no such rule.

Run it on a log: ``python examples/rexdesk_claude_transcript.py <path-to-session.jsonl>``.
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
        self._flags: tuple[int, set[str]] = (-1, set())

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

    def _raw_flags(self, line: Line) -> set[str]:
        """The ``is*`` flags a user or assistant line states, which its records do not carry (parsed once a line)."""
        if self._flags[0] != line.offset:
            try:
                raw = json.loads(line.data)
            except ValueError:
                raw = None
            flags = {k for k in ("isSidechain", "isCompactSummary") if isinstance(raw, dict) and raw.get(k)}
            self._flags = (line.offset, flags)
        return self._flags[1]

    def _ingest(self, at: At, rec: Record, line: Line | None) -> None:
        if isinstance(rec, (PromptRec, ResponseRec, ToolCallRec, ToolResultRec)) and line is not None:
            flags = self._raw_flags(line)
            if "isSidechain" in flags and not self.parent:
                return  # a sub-agent's turn inside the session's own log; a sub-agent's log is all sidechain
            if "isCompactSummary" in flags:
                return  # the summary compaction wrote, not something the person typed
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
                "tool": rec.name,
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
