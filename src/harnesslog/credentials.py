"""A credential pattern, for consumers that redact what they keep.

The library never decides when to redact; it supplies the pattern. Lifted
verbatim from rex-desk ``rexdesk/tap.py`` (lines 49 and 52), with its bytes
twin for consumers that redact raw lines before decoding them. To redact:
``CREDENTIAL.subn("[redacted]", text)``.
"""

import re

CREDENTIAL = re.compile(r"(?:glpat-|ghp_|gho_|github_pat_|xoxb-|xoxp-|AKIA|sk-ant-)[A-Za-z0-9_-]{12,}")
CREDENTIAL_BYTES = re.compile(CREDENTIAL.pattern.encode("ascii"))
