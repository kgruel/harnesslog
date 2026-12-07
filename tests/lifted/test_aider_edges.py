"""Ported from siftd ``tests/adapters/test_aider_edges.py`` (siftd commit 692be278).

Imports go through ``siftd_shim``, which reads a siftd ``Source`` as a library
bundle. Tests of what stays in siftd (peek, storage, git, ingest bookkeeping) are
not ported: none.
"""

from siftd_shim import SiftdModule, Source

from harnesslog.decoders import aider as _aider

aider = SiftdModule(_aider)


def test_can_handle_analytics_jsonl_not_handled(monkeypatch, tmp_path):
    """analytics.jsonl is no longer handled — discovery deferred until schema documented."""
    p = tmp_path / "aider-home/analytics.jsonl"
    p.parent.mkdir(parents=True)
    p.write_text('{"event":"x"}\n')
    monkeypatch.setattr(aider._module, "DEFAULT_LOCATIONS", [str(p.parent).lower()])
    assert not aider.can_handle(Source(kind="file", location=p))
