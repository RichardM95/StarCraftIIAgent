"""Deliverable self-check: one command that answers "is this package half finished".

Every check corresponds to a real defect, not to an imagined one:
- `Triggers` edited but `MapScript.galaxy` not  -> nothing changes in game (the most
  expensive one)
- locale directories not 12 camel-case ones      -> every text shows as a raw key
- dependencies neither packaged nor installed    -> "modules or map dependencies are
  no longer available"
- no `metadata.json`                             -> the launcher cannot import the package
- `mods` written as a string in `metadata.json`  -> the whole file fails to parse
"""
from __future__ import annotations

from dataclasses import dataclass
import enum
import os
from pathlib import Path

from devkit import DevkitError, rust_lines
from devkit import mpq, triggers
from sc2_i18n import tr

#: Where the game keeps its own modules, used to explain a dependency.
GAME_DIR = 'D:/Game/BLZ/StarCraft II'


class Level(enum.Enum):
    OK = 'ok'
    WARN = 'warn'
    BAD = 'bad'


@dataclass
class Finding:
    """One check result."""

    level: Level
    item: str
    detail: str

    @staticmethod
    def ok(item, detail):
        return Finding(Level.OK, item, detail)

    @staticmethod
    def warn(item, detail):
        return Finding(Level.WARN, item, detail)

    @staticmethod
    def bad(item, detail):
        return Finding(Level.BAD, item, detail)


def value_kind(json, key):
    """First non-blank character of the value, to tell an array from a string.

    `json` is the document text; the Rust original worked in the same
    trim-blanks / drop-colons / trim-blanks sequence.
    """
    at = json.find(f'"{key}"')
    if at < 0:
        return None
    at += len(key) + 2
    rest = json[at:].lstrip().lstrip(':').lstrip()
    return rest[0] if rest else None


def _trim_prefix(text, prefix):
    """`str::trim_start_matches(prefix)`: strips repeated leading occurrences."""
    while prefix and text.startswith(prefix):
        text = text[len(prefix):]
    return text


def find_map(pkg):
    """Find the map inside the package: a single file under `Maps/` first, then a directory."""
    pkg = Path(pkg)
    maps = pkg / 'Maps'
    root = maps if maps.is_dir() else pkg
    for path in _walk(root):
        if path.is_file() and path.suffix.lower() == '.sc2map':
            return path.name, path
        if path.is_dir() and path.suffix.lower() == '.sc2map':
            return path.name, path
    return None


def _walk(directory):
    """Every path under `directory`, parent before children."""
    out = []
    if not Path(directory).is_dir():
        return out
    try:
        entries = list(os.scandir(directory))
    except OSError as exc:
        raise DevkitError(tr('Cannot read {p0}', p0=directory)) from exc
    for entry in entries:
        path = Path(entry.path)
        out.append(path)
        if path.is_dir():
            out.extend(_walk(path))
    return out


def _entries_of(map_path):
    """(name, bytes) for a single-file MPQ, or the walked directory contents."""
    if map_path.is_file():
        return mpq.read_entries(map_path)
    out = []
    for name, path in mpq.collect(map_path):
        try:
            out.append((name, path.read_bytes()))
        except OSError as exc:
            raise DevkitError(tr('Cannot read {p0}', p0=path)) from exc
    return out


def check(pkg):
    """Check a delivery directory (`pkg/Maps/Campaign/x.SC2Map` + `pkg/Mods/...`)."""
    pkg = Path(pkg)
    out = []

    found_map = find_map(pkg)
    if found_map is None:
        out.append(Finding.bad(tr('map'), tr('No .SC2Map found in the package')))
        return out
    map_name, map_path = found_map
    entries = _entries_of(map_path)

    def get(wanted):
        for name, body in entries:
            if name.lower() == wanted.lower():
                return body
        return None

    # 1) Are Triggers and the generated galaxy in sync - the most valuable check.
    trig = get('triggers') or b''
    gal = get('mapscript.galaxy') or b''
    xml = trig.decode('utf-8', errors='replace')
    gx = gal.decode('utf-8', errors='replace')
    vals = triggers.unit_values_named(xml, {})
    in_trig = {}
    for value in vals:
        in_trig[value.value] = in_trig.get(value.value, 0) + 1

    def creates(unit):
        literal = f'"{unit}"'
        return sum(1 for line in rust_lines(gx)
                   if ('CreateUnits' in line or 'UnitCreate(' in line or 'UnitCargoCreate' in line)
                   and literal in line)

    desync = []
    for unit in sorted(in_trig):
        count = in_trig[unit]
        # Not a single literal in galaxy - most likely only the source was edited
        if creates(unit) == 0 and f'"{unit}"' not in gx:
            desync.append(f'{unit}(Triggers {count})')
    if not desync:
        out.append(Finding.ok(tr('trigger sync'),
                              tr('{p0} units present on both sides', p0=len(in_trig))))
    else:
        out.append(Finding.bad(
            tr('trigger sync'),
            tr('these units appear only in Triggers, not in galaxy -> nothing changes in '
               'game: {p0}',
               p0=', '.join(desync))))

    # 2) Locale structure
    locales_ = set()
    for name, _body in entries:
        top = name.replace('\\', '/').split('/')[0]
        if not top:
            continue
        if top.lower().endswith('.sc2data') and top.lower() != 'base.sc2data':
            locales_.add(top)
    locales_sorted = sorted(locales_)
    camel = all(name != name.lower() for name in locales_sorted)
    if len(locales_sorted) >= 12 and camel:
        out.append(Finding.ok(tr('locales'),
                              tr('{p0} camel-case directories', p0=len(locales_sorted))))
    else:
        out.append(Finding.bad(
            tr('locales'),
            tr('only {p0} locale directories{p1}, while shipped maps carry 12 camel-case ones - '
               'missing text shows up as raw keys (fix with normalize)',
               p0=len(locales_sorted), p1='' if camel else tr(', and not camel case'))))

    # 3) Dependencies
    header = get('documentheader') or b''
    deps = []
    for chunk in header.split(b'\0'):
        if not chunk.startswith(b'file:'):
            continue
        text = chunk.decode('utf-8', errors='replace')
        deps.append(_trim_prefix(text, 'file:').replace('/', '\\'))
    missing = []
    for dep in deps:
        in_pkg = pkg / dep
        in_game = Path(GAME_DIR) / dep
        if not in_pkg.exists() and not in_game.exists():
            missing.append(dep)
    if not missing:
        out.append(Finding.ok(tr('dependencies'), tr('all {p0} resolve', p0=len(deps))))
    else:
        # Downgraded to a warning: modules that ship with the game (such as
        # `Mods\StarCoop\...`) live in CASC and are invisible on disk, yet resolve at
        # run time. If one is truly missing the game reports a dependency error.
        out.append(Finding.warn(
            tr('dependencies'),
            tr('not found on disk (may be a module that ships with the game; if truly '
               'missing the game reports that modules or map dependencies are unavailable): '
               '{p0}', p0=', '.join(missing))))

    # 4) metadata.json
    meta = pkg / 'metadata.json'
    if not meta.is_file():
        out.append(Finding.bad(tr('metadata'),
                               tr('no metadata.json -> the launcher cannot import this package')))
    else:
        try:
            text = meta.read_bytes().decode('utf-8')
        except (OSError, UnicodeDecodeError) as exc:
            raise DevkitError(tr('Cannot read {p0}', p0=meta)) from exc
        # Only the shape is checked, not full JSON validity (no JSON parser needed).
        # What is checked is the defect actually hit: `mods` as a string makes the
        # **whole file** unparseable.
        kind = value_kind(text, 'mods')
        if kind == '[':
            out.append(Finding.ok(tr('metadata'), tr('mods is an array')))
        elif kind is not None:
            out.append(Finding.bad(
                tr('metadata'),
                tr('miyin.mods must be an **array** - written as a string it makes the whole '
                   'metadata.json fail to parse and campaign is lost with it')))
        else:
            out.append(Finding.ok(tr('metadata'), tr('mods is not declared')))
        if value_kind(text, 'campaign') != '"':
            out.append(Finding.warn(
                tr('metadata'),
                tr('no campaign -> the launcher cannot tell which expansion this belongs to')))

    out.append(Finding.ok(tr('map'), tr('{p0} ({p1} files)', p0=map_name, p1=len(entries))))
    return out
