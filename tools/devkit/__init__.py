"""Pure-stdlib port of the `sc2cat` devkit library (originally a Rust crate).

Each submodule mirrors one module of the Rust `src/` tree, so the port can be
diffed module by module. Shared helpers live here instead of in a separate file
to keep the module list identical to the original crate.

Rust `String` is a sequence of bytes, Python `str` a sequence of characters.
The Rust code that computes **byte** offsets inside a document (trigger values,
Galaxy call arguments) therefore works on **character** offsets here; every
validation rule (ordering, overlap, bounds) is kept.
"""
from __future__ import annotations

from pathlib import Path
import sys

# `sc2_i18n` lives one level up in tools/, and every module here imports it for its
# diagnostics; keep it importable when a module is imported directly (tests) instead of
# through the CLI entry point.
_TOOLS = str(Path(__file__).resolve().parents[1])
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)


class DevkitError(Exception):
    """User-facing failure. Printed as one diagnostic line, exit status 1."""


def rust_lines(text):
    """`str::lines()`: split on '\\n', dropping one '\\r' before each '\\n'."""
    if not text:
        return []
    lines = text.split('\n')
    tail = lines.pop()  # empty when the text ends with a newline
    out = [line[:-1] if line.endswith('\r') else line for line in lines]
    if tail:
        out.append(tail)
    return out


def split_inclusive_newline(text):
    """`str::split_inclusive('\\n')`: split after every '\\n', keeping it."""
    out = []
    start = 0
    while True:
        at = text.find('\n', start)
        if at < 0:
            if start < len(text):
                out.append(text[start:])
            return out
        out.append(text[start:at + 1])
        start = at + 1


def path_sort_key(path):
    """Rust `Path` ordering compares components, case-sensitively."""
    return Path(path).parts


def write_utf8(path, text):
    """Rust `fs::write`: exact UTF-8 bytes, no newline translation."""
    Path(path).write_bytes(text.encode('utf-8'))
