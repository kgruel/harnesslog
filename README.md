# harnesslog

Decoders for the session logs that coding agents write. Bytes go in. Addressed
records, a session tree, and a ledger that accounts for every line come out.
Pure standard library, Python 3.12+, no runtime dependencies.

- Decodes Claude Code, Codex CLI, Pi Agent, Antigravity CLI, Copilot CLI, Aider,
  OpenCode, and VS Code chat logs into one record stream and one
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

```python
from pathlib import Path

from harnesslog import Follower, assemble, open_file, records
from harnesslog.decoders.claude_code import HARNESS

path = Path("~/.claude/projects/-home-me-proj/0a1b.jsonl").expanduser()

bundle = open_file(HARNESS, path)
for at, record, line in records(bundle):
    print(at.line, at.offset, type(record).__name__)

assembly = assemble(bundle)
print(assembly.ledger.lines, assembly.ledger.dispositions)

tail = Follower(HARNESS, path)  # you own the polling loop
new_records, reset = tail.poll()
```

## Documentation

- [Guide](https://github.com/kgruel/harnesslog/blob/main/docs/guide.md): how to decode, tail, key, and cache.
- [API reference](https://github.com/kgruel/harnesslog/blob/main/docs/api.md): every public name, with the supported formats.
- [DESIGN.md](https://github.com/kgruel/harnesslog/blob/main/DESIGN.md): invariants, addressing, cache keys, and why.
- [ROADMAP.md](https://github.com/kgruel/harnesslog/blob/main/ROADMAP.md): open items and non-goals.
- [CHANGELOG.md](https://github.com/kgruel/harnesslog/blob/main/CHANGELOG.md): release history.

MIT. See [LICENSE](https://github.com/kgruel/harnesslog/blob/main/LICENSE).
