"""Small helpers the decoders call."""
# Lifted from siftd (commit 692be278). Each function keeps its siftd body; the
# comment above it names its siftd module. Only what the decoders call is here:
# siftd's modules hold much more (storage helpers, display helpers).
# Docstring provenance moved here: siftd's adapters yield a Source where
# find_files yields a Path; local_to_utc's tz defaulted to the host zone in siftd;
# load_jsonl_text is siftd _jsonl.load_jsonl over text already read;
# cache_inclusive_input_tokens uses siftd's true_input_sql convention;
# decode_text reproduces the text siftd's Path.read_text gave its decoders.

from __future__ import annotations

import io
import json
import logging
import re
import sqlite3
from collections.abc import Iterable, Iterator, Mapping
from datetime import UTC, datetime, tzinfo
from pathlib import Path
from typing import Any

from harnesslog.tree import ContentBlock

log = logging.getLogger("harnesslog")


class DecodeError(Exception):
    """Base of the errors harnesslog raises."""


# --- siftd adapters/sdk.py ------------------------------------------------------


class AdapterParseError(DecodeError):
    """Raised when a source matches a harness but cannot be parsed safely."""


def json_integer(value: object) -> int | None:
    """Return an integer from a decoded JSON field. Booleans have their own JSON type."""
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def discover_files(
    locations: Iterable[str | Path] | None,
    default_locations: list[str],
    glob_patterns: list[str],
) -> Iterator[Path]:
    """Walk locations and glob for files, yielding each matched file's path.

    One file reached through two locations (one symlinked to the other) is one
    source, yielded under the first path found.
    """
    seen: set[Path] = set()
    for location in locations or default_locations:
        base = Path(location).expanduser()
        if not base.exists():
            continue
        base_resolved = base.resolve()
        for pattern in glob_patterns:
            for match in base.glob(pattern):
                if not match.is_file():
                    continue
                try:
                    resolved = match.resolve(strict=False)
                    if not resolved.is_relative_to(base_resolved):
                        continue
                except (OSError, ValueError):
                    continue
                if resolved in seen:
                    continue
                seen.add(resolved)
                yield match


def open_external_db(path: Path) -> sqlite3.Connection:
    """Open an external SQLite database in read-only mode.

    For adapters that need to read third-party tool databases. ``mode=ro``
    refuses writes to the database, but on a WAL-mode database SQLite itself
    creates the ``-wal`` and ``-shm`` files when they are absent, and leaves
    them; where it cannot, reads raise ``sqlite3.OperationalError``.
    """
    # as_uri percent-encodes the path, so "#", "?" and "%" stay part of it (NOW-1).
    conn = sqlite3.connect(Path(path).absolute().as_uri() + "?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


# --- siftd safecall.py ----------------------------------------------------------

_JSON_ERRORS = (json.JSONDecodeError, TypeError, ValueError)


def parse_json_args(raw: Any) -> dict:
    """Parse tool-call arguments into a dict.

    Handles the three shapes adapters encounter:
    - dict → returned as-is
    - JSON string → parsed, must be a dict
    - anything else → {"raw": str(raw)}
    """
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        try:
            result = json.loads(raw)
            if isinstance(result, dict):
                return result
        except _JSON_ERRORS:
            pass
        return {"raw": raw} if raw else {}
    return {"raw": str(raw)} if raw else {}


def epoch_ms_to_iso(ms: int | float | None, *, context: str = "") -> str | None:
    """Convert epoch milliseconds to ISO 8601, returning None on failure."""
    if ms is None:
        return None
    try:
        return datetime.fromtimestamp(ms / 1000, tz=UTC).isoformat()
    except (ValueError, TypeError, OSError, OverflowError) as e:
        log.debug("epoch_ms_to_iso failed: %r (%s) %s", ms, e, context)
        return None


# --- siftd dateparse.py ---------------------------------------------------------


def to_utc(value: str) -> datetime:
    """Resolve a stored timestamp to the aware UTC instant it names.

    A naive value here is a UTC instant whose designator was never written, not
    a wall clock. Raises ValueError for anything ``_resolve`` cannot read.
    """
    return _resolve(value, naive_tz=UTC)


def local_to_utc(value: str, *, tz: tzinfo) -> str:
    """Render a wall-clock timestamp as an aware UTC ISO 8601 string.

    ``tz`` is the zone the value was written in. It is required, not defaulted to
    the host's zone, so decoding never reads the environment (the caller names
    the zone, and it enters the cache key). A value that already carries an
    offset is converted, never reinterpreted. Ambiguous local times resolve to
    the earlier instant (``fold=0``).
    """
    return _resolve(value, naive_tz=tz).isoformat()


def _resolve(value: str, *, naive_tz: tzinfo) -> datetime:
    """Parse to UTC, resolving a naive value against ``naive_tz``."""
    candidate = f"{value[:-1]}Z" if value.endswith("z") else value
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError as e:
        raise ValueError(f"invalid timestamp: '{value}' is not a valid ISO 8601 timestamp") from e

    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=naive_tz)
    return parsed.astimezone(UTC)


# --- siftd content/filters.py (the part the decoders call) ----------------------

# A base64 data URI: the media type, then the payload after the comma
_DATA_URI = re.compile(r"^data:([^;,]+);base64,")


def is_base64_image_block(block: dict) -> bool:
    """Check if block is an Anthropic API image/document with base64 data."""
    if not isinstance(block, dict):
        return False
    block_type = block.get("type")
    if block_type not in ("image", "document"):
        return False
    source = block.get("source")
    if not isinstance(source, dict):
        return False
    return source.get("type") == "base64"


def inline_image_media_type(block: dict) -> str | None:
    """The media type of an image whose base64 data is inline in an ``image_url`` data URI.

    Codex CLI writes images as ``{"type": "input_image", "image_url": "data:image/png;base64,..."}``.
    Returns None for any other block, including an ``image_url`` that is a plain URL.
    """
    if not isinstance(block, dict) or block.get("type") != "input_image":
        return None
    url = block.get("image_url")
    if not isinstance(url, str):
        return None
    match = _DATA_URI.match(url)
    return match.group(1) if match else None


def filter_binary_block(block: dict) -> dict:
    """Replace binary content in block with metadata placeholder.

    For image/document blocks with base64 data, replaces the data field with
    metadata preserving the media type and original size. An ``input_image`` whose
    data is a base64 data URI is replaced the same way, its ``image_url`` dropped.
    Preserves all other fields from the original block (e.g., cache_control).

    Returns the original block unchanged if not binary.
    """
    media_type = inline_image_media_type(block)
    if media_type is not None:
        url = block["image_url"]
        result = {k: v for k, v in block.items() if k != "image_url"}
        result["source"] = {
            "type": "filtered",
            "original_type": "base64",
            "media_type": media_type,
            "original_size": len(url.split(",", 1)[1]),
            "filtered_reason": "binary_content",
        }
        return result

    if not is_base64_image_block(block):
        return block

    source = block.get("source", {})
    original_data = source.get("data", "")

    result = {k: v for k, v in block.items() if k != "source"}
    result["source"] = {
        "type": "filtered",
        "original_type": source.get("type", "base64"),
        "media_type": source.get("media_type"),
        "original_size": len(original_data),
        "filtered_reason": "binary_content",
    }
    return result


# --- siftd adapters/_jsonl.py ---------------------------------------------------


def parse_block(block, *, filter_binary: bool = True) -> ContentBlock:
    """Parse content block into a ContentBlock domain object.

    If ``filter_binary`` (the default), binary content like images and base64
    data is replaced with metadata placeholders.
    """
    if isinstance(block, str):
        return ContentBlock(block_type="text", content={"text": block})
    if not isinstance(block, dict):
        return ContentBlock(block_type="unknown", content={"raw": block})

    if filter_binary:
        block = filter_binary_block(block)

    block_type = block.get("type", "unknown")
    return ContentBlock(block_type=block_type, content=block)


def load_jsonl_text(text: str) -> list[dict]:
    """The dict records of JSONL text, read from text already in memory.

    Skips malformed lines (truncated writes, non-JSON) and non-dict records.
    """
    records = []
    for line in io.StringIO(text):
        stripped = line.strip()
        if not stripped:
            continue
        try:
            obj = json.loads(stripped)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            records.append(obj)
    return records


# --- siftd domain/peek.py (the one non-display helper a decoder calls) ----------


def cache_inclusive_input_tokens(
    source: str | None, native: int | None, attributes: Mapping[str, str | int],
) -> int | None:
    """Known input for a response: the native count plus cache writes, or None when none is known.

    Cache reads are added too when the native count excludes them: for an
    ``anthropic`` source, or when the native count is below the reads.
    """

    def cache_count(key: str) -> int:
        try:
            return int(attributes.get(key) or 0)
        except (ValueError, TypeError):
            return 0

    reads = cache_count("cache_read_input_tokens")
    writes = cache_count("cache_creation_input_tokens")
    if native is None and not (reads or writes):
        return None
    inputs = native or 0
    if source == "anthropic" or inputs < reads:
        inputs += reads
    return inputs + writes


# --- new: bytes in, the text siftd's Path.read_text would have given ------------


def decode_text(data: bytes, *, errors: str = "strict") -> str:
    """``data`` decoded as ``Path.read_text(encoding="utf-8", errors=...)`` decodes a file.

    ``read_text`` opens in text mode, which translates ``\\r\\n`` and a lone ``\\r``
    to ``\\n``. The decoders were written for a file's text and are fed bytes, so
    this reproduces that text exactly. Raises UnicodeDecodeError as ``read_text`` does.
    """
    return io.TextIOWrapper(io.BytesIO(data), encoding="utf-8", errors=errors).read()
