"""Ported from siftd ``tests/adapters/test_claude_code_edges.py`` (siftd commit 692be278).

Imports go through ``siftd_shim``, which reads a siftd ``Source`` as a library
bundle. Tests of what stays in siftd (peek, storage, git, ingest bookkeeping) are
not ported: none.
"""

from siftd_shim import SiftdModule

from harnesslog.decoders import claude_code as _claude_code

claude_code = SiftdModule(_claude_code)


def test_normalize_content_unknown_type_returns_empty_list():
    assert claude_code._normalize_content(123) == []
