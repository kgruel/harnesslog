"""A git remote's address, without the name and password it can hold."""

import re

from harnesslog.credentials import CREDENTIAL

_URL = re.compile(r"([A-Za-z][A-Za-z0-9+.-]*)://([^/?#]*)(.*)")
_SCP = re.compile(r"(?:([^/]*)@)?([^/@:\[\]]+|\[[^\]/@]*\]):([^:].*)")
_HOST = re.compile(r"(?:[\w.~-]+|\[[0-9A-Fa-f:.%]+\])(?::[0-9]*)?")
_LOCAL = re.compile(r"(?:/(?!/)|\.{1,2}/|~/).*|[A-Za-z]:[/\\][^@]*")
_SSH = frozenset({"ssh", "git+ssh", "ssh+git"})
_LONGEST = 2048


def git_address(text: str) -> str | None:
    """The address of a git remote without its credentials, or None when they cannot be told apart from the rest.

    What stands before the host is taken out, but for the ``git`` of ssh, which
    everybody uses. An ``http`` address loses its query and fragment, which can
    hold a token too. A path on the machine is an address, and is given as it is.

    None for a kind of token :data:`~harnesslog.credentials.CREDENTIAL` knows
    anywhere else, for a shape not known here, and for an ``@`` after the host:
    a password with a ``/`` in it ends the host early for whoever reads the
    address, and half of it would be left. A secret in the path that looks like
    a folder's name is not seen.
    """
    given = text.strip()
    if not given or len(given) > _LONGEST or not given.isprintable() or CREDENTIAL.search(given.rpartition("@")[2]):
        return None
    if _LOCAL.fullmatch(given):
        return given
    if " " in given:
        return None
    if url := _URL.fullmatch(given):
        scheme, authority, rest = url.groups()
        user, _, host = authority.rpartition("@")
        if "@" in rest or not (_HOST.fullmatch(host) or (not host and scheme.lower() == "file")):
            return None
        if scheme.lower() in ("http", "https"):
            rest = re.split(r"[?#]", rest, maxsplit=1)[0]
        return f"{scheme}://{_everybodys(user) if scheme.lower() in _SSH else ''}{host}{rest}"
    if scp := _SCP.fullmatch(given):
        user, host, path = scp.groups()
        return None if "@" in path or not _HOST.fullmatch(host) else f"{_everybodys(user or '')}{host}:{path}"
    return None


def _everybodys(user: str) -> str:
    return "git@" if user.partition(":")[0] == "git" else ""
