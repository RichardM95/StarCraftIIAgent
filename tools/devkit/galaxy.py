"""Find unit spawns in the generated `MapScript.galaxy` and rewrite create calls.

**While developing** never edit it by hand (the Editor regenerates it on save); but
**when producing a deliverable** it **must** be edited: the game only runs this file,
`Triggers` is the Editor's source. Editing the source only changes nothing in game.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from devkit import DevkitError, split_inclusive_newline
from sc2_i18n import tr

# `char::is_ascii_whitespace`: tab, line feed, form feed, carriage return, space
# (note: vertical tab is *not* included, matching Rust).
_ASCII_WHITESPACE = ' \t\n\x0c\r'


@dataclass
class Spawn:
    """One `UnitCreate(count, unit, 0, player, point, facing)` call."""

    #: First argument, verbatim (a literal or a variable name).
    count: str
    #: Second argument: the unit id. A parameterised call has a variable here.
    unit: str
    #: Fourth argument: the player expression.
    player: str
    #: 1-based line number.
    line: int
    #: The source line (trimmed).
    text: str


def _ident_char(ch):
    return (ch.isascii() and ch.isalnum()) or ch == '_'


def replace_created_unit(src, from_unit, to_unit, scope_fn=None):
    """Swap the unit literal `"from"` for `"to"` in **create** calls.

    Only create calls are touched (`CreateUnits*` / `UnitCreate(` / `UnitCargoCreate`);
    filter/count uses such as `UnitGroup("Marine", ...)` are left alone - changing
    those breaks other things.

    `scope_fn` restricts the edit to one function body: a trigger display name
    without spaces is the function name (`Intro Cinematic` -> `gt_IntroCinematic_Func`).
    Returns the new text and the number of edits.
    """
    old = f'"{from_unit}"'
    new = f'"{to_unit}"'
    signature = f'bool {scope_fn} (' if scope_fn is not None else None
    out = []
    count = 0
    inside = scope_fn is None
    depth = 0
    for line in split_inclusive_newline(src):
        if signature is not None and signature in line:
            inside = True
            depth = 0
        creates = 'CreateUnits' in line or 'UnitCreate(' in line or 'UnitCargoCreate' in line
        if inside and creates and old in line:
            out.append(line.replace(old, new))
            count += 1
        else:
            out.append(line)
        if signature is not None and inside:
            depth += line.count('{') - line.count('}')
            if depth <= 0 and '}' in line:
                inside = False
    return ''.join(out), count


def inject_into_fn(src, fn_name, code):
    """Insert Galaxy lines at the **start of the action section** of a trigger function.

    Inserted right after `if (!runActions) { return true; }` - the action section
    entry the Editor generates. The product must be patched this way: the game runs
    this file, `Triggers` is only the Editor's source.

    Returns (new text, whether the insertion point was found).
    """
    signature = f'bool {fn_name} ('
    lines = split_inclusive_newline(src)
    start = next((index for index, line in enumerate(lines) if signature in line), None)
    if start is None:
        return src, False
    # The guard looks like `if (!runActions) {` / `return true;` / `}` - insert after
    # the closing `}`.
    at = None
    guard = next((index for index, line in enumerate(lines)
                  if index > start and '(!runActions)' in line), None)
    if guard is not None:
        at = next((index for index, line in enumerate(lines)
                   if index >= guard and line.strip() == '}'), None)
    if at is None:
        return src, False
    out = []
    for index, line in enumerate(lines):
        out.append(line)
        if index == at:
            for snippet in code:
                out.append('    ' + snippet + '\n')
    return ''.join(out), True


def inject_after_line(src, anchor, code):
    """Insert lines **after the first line containing `anchor`**, following its indent.

    For "insert a snippet into an ordinary function" - e.g. reset a Planet field
    after `libCamp_gf_AddPlanet`. More precise than matching a function name:
    ordinary functions have no `runActions` guard to lean on.
    """
    lines = split_inclusive_newline(src)
    at = next((index for index, line in enumerate(lines) if anchor in line), None)
    if at is None:
        return src, False
    indent = ''
    for ch in lines[at]:
        if not ch.isspace():
            break
        indent += ch
    out = []
    for index, line in enumerate(lines):
        out.append(line)
        if index == at:
            for snippet in code:
                out.append(indent + snippet + '\n')
    return ''.join(out), True


def _rest_open_paren(src, start):
    """Index of the `(` after whitespace, or None. Only whitespace may intervene."""
    at = start
    length = len(src)
    while at < length and src[at] in _ASCII_WHITESPACE:
        at += 1
    return at if at < length and src[at] == '(' else None


def _scan_call(src, open_at):
    """From `(` find the matching `)`. Parentheses in strings and comments do not count."""
    depth = 0
    at = open_at
    length = len(src)
    while at < length:
        skipped = _skip_comment(src, at)
        if skipped is not None:
            at = skipped
            continue
        char = src[at]
        if char == '"':
            at = _skip_string(src, at)
        elif char == '(':
            depth += 1
            at += 1
        elif char == ')':
            depth -= 1
            at += 1
            if depth == 0:
                return at
        else:
            at += 1
    return None


def _skip_comment(src, at):
    """Index after a comment starting at `at`, or None when there is none."""
    if src.startswith('//', at):
        end = src.find('\n', at)
        return len(src) if end < 0 else end
    if src.startswith('/*', at):
        index = at + 2
        # Galaxy block comments nest; skip to the matching `*/`.
        depth = 1
        length = len(src)
        while index < length and depth > 0:
            if src.startswith('/*', index):
                depth += 1
                index += 2
            elif src.startswith('*/', index):
                depth -= 1
                index += 2
            else:
                index += 1
        return index
    return None


def _skip_string(src, at):
    """Index after the string literal starting at `at`. Galaxy escapes with `\\`."""
    index = at + 1
    length = len(src)
    while index < length:
        char = src[index]
        if char == '\\':
            index += 2
        elif char == '"':
            return index + 1
        else:
            index += 1
    return length


def split_args(src):
    """Split arguments on commas - only commas at depth 0 count.

    A comma inside parentheses (the `RegionFromId(29)` layer) is not a separator.
    """
    out = []
    start = 0
    depth = 0
    at = 0
    length = len(src)
    while at < length:
        skipped = _skip_comment(src, at)
        if skipped is not None:
            at = skipped
            continue
        char = src[at]
        if char == '"':
            at = _skip_string(src, at)
        elif char in '([':
            depth += 1
            at += 1
        elif char in ')]':
            depth = max(0, depth - 1)
            at += 1
        elif char == ',' and depth == 0:
            out.append(src[start:at].strip())
            start = at + 1
            at += 1
        else:
            at += 1
    out.append(src[start:].strip())
    return out


def _spawn_at(src, call_start, open_at, call_end):
    """Build one result from the call start, its `(` and the index after its `)`."""
    args = split_args(src[open_at + 1:call_end - 1])
    # Fewer arguments than this signature expects: not our call, skip it.
    if len(args) < 4:
        return None
    count, unit, player = args[0], args[1], args[3]
    line = src.count('\n', 0, call_start) + 1
    line_start = src.rfind('\n', 0, call_start)
    line_start = 0 if line_start < 0 else line_start + 1
    line_end = src.find('\n', call_start)
    line_end = len(src) if line_end < 0 else line_end
    return Spawn(count=count, unit=unit, player=player, line=line,
                 text=src[line_start:line_end].strip())


def spawns(galaxy):
    """Scan one .galaxy file for UnitCreate calls."""
    path = Path(galaxy)
    try:
        src = path.read_bytes().decode('utf-8')
    except OSError as exc:
        raise DevkitError(tr('Cannot read {p0}', p0=path)) from exc
    except UnicodeDecodeError as exc:
        raise DevkitError(tr('{p0} is not valid UTF-8', p0=path)) from exc

    out = []
    length = len(src)
    at = 0
    while at < length:
        # A UnitCreate inside a comment or a string literal is not a call: skip it whole.
        skipped = _skip_comment(src, at)
        if skipped is not None:
            at = skipped
            continue
        if src[at] == '"':
            at = _skip_string(src, at)
            continue
        # An identifier boundary in front, otherwise libNtve_gf_UnitCreateFacingPoint
        # would match.
        boundary = at == 0 or not _ident_char(src[at - 1])
        if boundary and src.startswith('UnitCreate', at):
            after = at + len('UnitCreate')
            # Nor may an identifier character follow (`UnitCreated` and friends).
            ends = after < length and not _ident_char(src[after])
            if ends:
                open_at = _rest_open_paren(src, after)
                if open_at is not None:
                    call_end = _scan_call(src, open_at)
                    if call_end is not None:
                        spawn = _spawn_at(src, at, open_at, call_end)
                        if spawn is not None:
                            out.append(spawn)
                        at = call_end
                        continue
        at += 1
    return out
