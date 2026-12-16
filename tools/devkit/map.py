"""Read `.SC2Mod` / `.SC2Map` directories: what is inside, where the key files are.

Content parsing is the job of `catalog` / `triggers` / `galaxy`.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import os
from pathlib import Path

from devkit import DevkitError, path_sort_key, write_utf8
from sc2_i18n import tr

# The dependency block sits at a fixed offset: u32 count, then N NUL-terminated
# UTF-8 strings.
#
# **Cannot be located by "the first `file:`"** - dependency strings come in two
# shapes:
#   file:Mods\X.SC2Mod
#   bnet:Liberty (Mod)/0.0/999,file:Mods/Liberty.SC2Mod
# In the second one the `file:` is preceded by a bnet name, so the four bytes in
# front of it are not a count.
DEPENDENCY_COUNT_OFFSET = 44
DEPENDENCY_STRINGS_OFFSET = 48
MAX_DEPENDENCIES = 256


def _dependency_block_end(header):
    """Return `(count, end)` for a DocumentHeader dependency block.

    `end` is the offset right after the last NUL-terminated dependency string,
    i.e. where the untouched tail of the header starts.
    """
    if len(header) < 48:
        raise DevkitError(tr('DocumentHeader is too short'))
    count = int.from_bytes(header[DEPENDENCY_COUNT_OFFSET:DEPENDENCY_STRINGS_OFFSET], 'little')
    if count > MAX_DEPENDENCIES:
        raise DevkitError(tr('Dependency count looks wrong: {p0}', p0=count))
    at = DEPENDENCY_STRINGS_OFFSET
    for _ in range(count):
        end = header.find(b'\0', at)
        if end < 0:
            raise DevkitError(tr('Dependency string is not NUL-terminated'))
        at = end + 1
    return count, at


def add_dependency(header, dep):
    """Append one dependency: bump the count and insert the string last.

    Observed format (from offset 44):

       04 00 00 00                             u32 dependency count
       "file:Mods\\kit_liberty_story.SC2Mod\\0"  NUL-terminated UTF-8
       "file:Mods\\3疯批帝国之翼.SC2Mod\\0"
    """
    count, at = _dependency_block_end(header)
    out = bytearray(header[:DEPENDENCY_COUNT_OFFSET])
    out += (count + 1).to_bytes(4, 'little')
    out += header[DEPENDENCY_STRINGS_OFFSET:at]
    out += dep.encode('utf-8')
    out.append(0)
    out += header[at:]
    return bytes(out)


def set_dependencies(header, deps):
    """Rebuild the dependency table in the given order (add, remove and reorder).

    **Order matters**: the table is ordered and **later entries override earlier
    ones**. Measured the hard way: appending a co-op commander mod *after* our own
    mod made its base data override our mod's actor definitions and the unit model
    silently changed.
    """
    if len(deps) > MAX_DEPENDENCIES:
        raise DevkitError(tr('Too many dependencies: {p0}', p0=len(deps)))
    _count, at = _dependency_block_end(header)
    out = bytearray(header[:DEPENDENCY_COUNT_OFFSET])
    out += len(deps).to_bytes(4, 'little')
    for dep in deps:
        out += dep.encode('utf-8')
        out.append(0)
    out += header[at:]
    return bytes(out)


def read_dependencies(header):
    """Read the existing dependency list, in order."""
    count, _at = _dependency_block_end(header)
    out = []
    at = DEPENDENCY_STRINGS_OFFSET
    for _ in range(count):
        end = header.find(b'\0', at)
        out.append(header[at:end].decode('utf-8', errors='replace'))
        at = end + 1
    return out


@dataclass
class Layout:
    """The interesting parts of one module directory (.SC2Mod or .SC2Map)."""

    root: Path
    # The trigger graph (XML). Its product is MapScript.galaxy, which must not be edited.
    triggers: Path | None = None
    # The generated Galaxy, **read only**: used to find spawns; the Editor overwrites it.
    mapscript: Path | None = None
    # Local GameData overrides (`Base.SC2Data/GameData/*.xml`).
    gamedata: list = field(default_factory=list)
    # `ComponentList.SC2Components` - it declares the dependencies.
    component_list: Path | None = None
    # Units/doodads **placed** on the map (plain XML, not binary).
    objects: Path | None = None


def layout(root):
    """Describe a module directory. Raises when `root` is not a directory."""
    root = Path(root)
    if not root.is_dir():
        raise DevkitError(tr('Not a directory: {p0}', p0=root))

    def at(relative):
        candidate = root / relative
        return candidate if candidate.is_file() else None

    gamedata = []
    game_data_dir = root / 'Base.SC2Data' / 'GameData'
    if game_data_dir.is_dir():
        try:
            entries = list(os.scandir(game_data_dir))
        except OSError as exc:
            raise DevkitError(tr('Cannot read {p0}', p0=game_data_dir)) from exc
        for entry in entries:
            path = Path(entry.path)
            if path.suffix.lower() == '.xml':
                gamedata.append(path)
        gamedata.sort(key=path_sort_key)

    return Layout(root=root, triggers=at('Triggers'), mapscript=at('MapScript.galaxy'),
                  gamedata=gamedata, component_list=at('ComponentList.SC2Components'),
                  objects=at('Objects') or at('objects'))


def replace_placed_unit(root, from_unit, to_unit):
    """Retype the map's **placed** units: rewrite `UnitType="..."` in `Objects`.

    Placed units have no code behind them - they are one attribute in XML. All 103
    campaign maps measured carry `Objects` as plain XML (UTF-8 without BOM, CRLF).

    **The quotes must be part of the match**: the file also contains ids such as
    `SMMarine03` / `SMRaynorMarine`, and a bare `Marine` replacement breaks them.

    `Objects.version` needs no update: it is write metadata, not a content digest.
    """
    found = layout(root)
    if found.objects is None:
        raise DevkitError(tr('This directory has no Objects file'))
    objects = found.objects
    try:
        body = objects.read_bytes().decode('utf-8')
    except UnicodeDecodeError as exc:
        raise DevkitError(tr('Objects is not UTF-8 text')) from exc
    needle = f'UnitType="{from_unit}"'
    replacement = f'UnitType="{to_unit}"'
    count = body.count(needle)
    if count == 0:
        raise DevkitError(tr('Objects has no {p0}', p0=needle))
    write_utf8(objects, body.replace(needle, replacement))
    return count, objects
