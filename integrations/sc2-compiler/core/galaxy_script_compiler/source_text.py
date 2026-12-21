"""Preserve the bytes read and fingerprint the text actually sent to the lexer."""
from __future__ import annotations

import hashlib
import re


HOST_SOURCE_LIMIT = 64 * 1024 * 1024


def source_size(source: str) -> int:
    """Byte count at the host boundary, before BOM and newline processing."""
    if isinstance(source, DecodedSource):
        return source.raw_size
    return len(source) if source.isascii() else len(source.encode("utf-8", "surrogatepass"))


class DecodedSource(str):
    """Text with a single UTF-8 BOM removed, retaining evidence across resolvers."""

    __slots__ = ("raw_sha256", "utf8_valid", "raw_size")
    raw_size: int
    raw_sha256: str
    utf8_valid: bool


class _NormalizedSource(str):
    """Keep physical scanner spacing separate from normalized source lines."""
    __slots__ = ("scanner_text",)
    scanner_text: str


def scanner_text(text: str) -> str:
    return text.scanner_text if isinstance(text, _NormalizedSource) else text


def decode_source(raw: bytes) -> DecodedSource:
    """Decode just once on valid input. A literal U+FFFD is valid UTF-8."""
    try:
        text = DecodedSource(raw.decode("utf-8-sig"))
        text.utf8_valid = True
    except UnicodeDecodeError:
        text = DecodedSource(raw.decode("utf-8-sig", errors="replace"))
        text.utf8_valid = False
    text.raw_sha256 = hashlib.sha256(raw).hexdigest()
    text.raw_size = len(raw)
    return text


def prepare_source(source: str) -> tuple[str, dict]:
    """Normalize a translation-unit member, reporting every lossy operation.

    For direct Python strings, the raw identity is UTF-8 with surrogatepass.
    A real NUL cannot be passed to the scanner as token zero (EOF). A space
    keeps its column and separates tokens. Galaxy escapes remain untouched.
    """
    issues = []
    if isinstance(source, DecodedSource):
        raw_digest = source.raw_sha256
        if not source.utf8_valid:
            issues.append("invalid_utf8")
        text = str(source)
    else:
        raw_digest = hashlib.sha256(source.encode("utf-8", "surrogatepass")).hexdigest()
        text = source.removeprefix("\ufeff")
        if not text.isascii():
            text, count = re.subn(r"[\ud800-\udfff]", "\ufffd", text)
            if count:
                issues.append("unpaired_surrogate")
    if "\0" in text:
        issues.append("embedded_nul")
        text = text.replace("\0", " ")
    if "\r" in text:
        # A97540 keeps the CRLF width and leaves a final CR alone.
        # Keep the established normalized hash and physical source lines.
        normalized = _NormalizedSource(text.replace("\r\n", "\n").replace("\r", "\n"))
        scanned = text.replace("\r\n", " \n")
        if "\r" in scanned:
            scanned = scanned[:-1].replace("\r", "\n") + scanned[-1]
        normalized.scanner_text = scanned
        text = normalized
    digest = raw_digest if text is source else hashlib.sha256(text.encode("utf-8")).hexdigest()
    return text, {"raw_sha256": raw_digest, "sha256": digest, "issues": issues}
