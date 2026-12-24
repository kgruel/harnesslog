"""harnesslog: decoders for coding-agent session logs.

Lines in, addressed records out (:func:`records`), an assembled session tree
and a ledger that accounts for every line (:func:`assemble`). The edge
(:mod:`harnesslog.edge`) is the only code that reads files.
"""

from harnesslog._git import git_address
from harnesslog._journal import said_again
from harnesslog._lift import AdapterParseError, DecodeError
from harnesslog.assembly import (
    Assembler,
    Assembly,
    AssemblyError,
    Ledger,
    assemble,
    conversation_lines,
    decode,
    decode_units,
    records,
)
from harnesslog.cachekey import IR_VERSION, NotCacheable, cache_key, inputs, parse_zone, zone
from harnesslog.credentials import CREDENTIAL, CREDENTIAL_BYTES
from harnesslog.edge import Cursor, Follower, SideCache, discover, open_file, read_facts, read_side
from harnesslog.harness import Bundle, Decoder, Harness, SessionKey
from harnesslog.lines import At, Line, split_lines

__version__ = "0.3.0"

__all__ = [
    "CREDENTIAL",
    "CREDENTIAL_BYTES",
    "IR_VERSION",
    "AdapterParseError",
    "Assembler",
    "Assembly",
    "AssemblyError",
    "At",
    "Bundle",
    "Cursor",
    "DecodeError",
    "Decoder",
    "Follower",
    "Harness",
    "Ledger",
    "Line",
    "NotCacheable",
    "SessionKey",
    "SideCache",
    "assemble",
    "cache_key",
    "conversation_lines",
    "decode",
    "decode_units",
    "discover",
    "git_address",
    "inputs",
    "open_file",
    "parse_zone",
    "read_facts",
    "read_side",
    "records",
    "said_again",
    "split_lines",
    "zone",
]
