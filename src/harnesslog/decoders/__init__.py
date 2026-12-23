"""The nine decoders, one module per log format.

Each module defines ``HARNESS``, a :class:`~harnesslog.harness.Harness` value.
:data:`HARNESSES` lists them; it is a tuple, not a registry: a consumer that
needs another format constructs its own ``Harness``.
"""

from harnesslog.decoders import (
    aider,
    antigravity_cli,
    claude_code,
    codex_cli,
    copilot_cli,
    opencode,
    pi_agent,
    pi_roam,
    vscode,
)

HARNESSES = (
    claude_code.HARNESS,
    codex_cli.HARNESS,
    pi_agent.HARNESS,
    antigravity_cli.HARNESS,
    aider.HARNESS,
    opencode.HARNESS,
    vscode.HARNESS,
    copilot_cli.HARNESS,
    pi_roam.HARNESS,
)
