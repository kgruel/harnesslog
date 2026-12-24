"""A credential pattern, for consumers that redact what they keep.

The library does not redact what it decodes; it supplies the pattern, with its
bytes twin for consumers that redact raw lines before decoding them. Only
:func:`~harnesslog.git_address` applies it, to refuse an address. To redact:
``CREDENTIAL.subn("[redacted]", text)``.
"""

import re

CREDENTIAL = re.compile(r"(?:glpat-|ghp_|gho_|github_pat_|xoxb-|xoxp-|AKIA|sk-ant-)[A-Za-z0-9_-]{12,}")
CREDENTIAL_BYTES = re.compile(CREDENTIAL.pattern.encode("ascii"))
