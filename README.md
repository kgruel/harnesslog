# harnesslog

Decoders for the session logs that coding agents write. Bytes go in. Addressed
records, a session tree, and a ledger that accounts for every line come out.
Pure standard library, Python 3.12+, no runtime dependencies.

- Decodes Claude Code, Codex CLI, Pi Agent, Antigravity CLI, Copilot CLI, Aider,
  OpenCode, VS Code chat, and Pi Roam logs into one record stream and one
  `Conversation -> Prompt -> Response -> ToolCall` tree.
- Gives every record an address (`At`: line, byte offset, index) and holds a
  half-written last line instead of misreading it.
- Counts every line and record in a `Ledger`. Nothing drops silently.
- Tails a growing log with `Follower` and resumes from a saved `Cursor`.

## Install

```bash
uv add harnesslog    # or: pip install harnesslog
```

## Example

```python runnable
import json
from pathlib import Path

from harnesslog import Follower, assemble, open_file, records
from harnesslog.decoders.claude_code import HARNESS

# Claude Code writes ~/.claude/projects/<project>/<session>.jsonl. Write a one-line log to read.
path = Path("projects/-work-proj/0a1b.jsonl")
path.parent.mkdir(parents=True)
unit = {"type": "user", "sessionId": "0a1b", "uuid": "u1", "timestamp": "2026-12-07T10:00:00Z",
        "message": {"role": "user", "content": "list the files"}}
path.write_text(json.dumps(unit) + "\n")

bundle = open_file(HARNESS, path)
for at, record, line in records(bundle):
    print(at.line, at.offset, type(record).__name__)

assembly = assemble(bundle)
print(assembly.ledger.lines, assembly.ledger.dispositions)

tail = Follower(HARNESS, path)  # you own the polling loop
new_records, reset = tail.poll()
```

## Documentation

- [Guide](https://github.com/kgruel/harnesslog/blob/v0.4.0/docs/guide.md): how to decode, tail, key, and cache.
- [API reference](https://github.com/kgruel/harnesslog/blob/v0.4.0/docs/api.md): every public name, with the supported formats.
- [DESIGN.md](https://github.com/kgruel/harnesslog/blob/v0.4.0/DESIGN.md): invariants, addressing, cache keys, and why.
- [ROADMAP.md](https://github.com/kgruel/harnesslog/blob/v0.4.0/ROADMAP.md): open items and non-goals.
- [CHANGELOG.md](https://github.com/kgruel/harnesslog/blob/v0.4.0/CHANGELOG.md): release history.

MIT. See [LICENSE](https://github.com/kgruel/harnesslog/blob/v0.4.0/LICENSE).
