"""Localization: turn the **source shape** extracted from CASC into the **shipped shape**,
and set strings in place.

Two lessons paid for in blood:
1. CASC spells directories lowercase (`zhcn.sc2data`), while every playable map ships
   camel-case directories covering all 12 locales - a map declaring one locale has an
   inactive text component and shows raw keys everywhere.
2. Blizzard's localization files carry a UTF-8 BOM; hand-written ones do not, and the
   game will not read them.
"""
from __future__ import annotations

import os
from pathlib import Path

from devkit import DevkitError, rust_lines, write_utf8
from sc2_i18n import tr

#: The locale set shipped maps use (same order as the originals).
LOCALES = ('enUS', 'koKR', 'esES', 'deDE', 'frFR', 'ruRU', 'zhCN', 'zhTW', 'ptBR', 'plPL', 'esMX',
           'itIT')

BOM = b'\xef\xbb\xbf'

_LOCALE_SUFFIX = '.SC2Data'


def _decode(raw):
    """Lossy UTF-8 decode that also reports whether the file had a UTF-8 BOM."""
    has_bom = raw.startswith(BOM)
    body = raw[len(BOM):] if has_bom else raw
    return has_bom, body.decode('utf-8', errors='replace')


def _locale_dirs(root):
    """(name, path) of every `<locale>.SC2Data` directory, plus `base.sc2data` skipped."""
    out = []
    for entry in os.scandir(root):
        path = Path(entry.path)
        if not path.is_dir():
            continue
        name = path.name
        if not name.lower().endswith('.sc2data'):
            continue
        locale = name[:-len(_LOCALE_SUFFIX)]
        # `base.sc2data` holds the map's local GameData, it is not a locale
        if locale.lower() == 'base':
            continue
        out.append((locale, path))
    return out


def normalize(root):
    """Turn an extracted map/module directory into a shippable shape:

    - locale directories become camel-case (`zhcn.sc2data` -> `zhCN.SC2Data`)
    - all 12 locales are filled (missing ones get the first content available)
    - `ComponentList` gets its `text` entries rewritten to match

    shortcut: the filled locales are **copies**, not real translations; shipping more
    languages means replacing each of them.
    """
    root = Path(root)
    found = _locale_dirs(root)
    if not found:
        raise DevkitError(tr('No <locale>.SC2Data directory found'))

    # Pick a template: zhCN first, then enUS, then whatever came first
    def pick(wanted):
        for locale, path in found:
            if locale.lower() == wanted.lower():
                return path
        return None

    template = pick('zhCN') or pick('enUS') or found[0][1]
    files = []

    def collect_files(base, directory):
        for entry in os.scandir(directory):
            path = Path(entry.path)
            if path.is_dir():
                collect_files(base, path)
            else:
                files.append((path.relative_to(base), path.read_bytes()))

    collect_files(template, template)

    # Rebuild as camel-case with all 12 locales
    for _locale, path in found:
        _remove_tree(path)
    for locale in LOCALES:
        destination = root / f'{locale}.SC2Data'
        for relative, body in files:
            out = destination / relative
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(body)

    # Rewrite the `text` entries of ComponentList
    component_list = root / 'componentlist.sc2components'
    if not component_list.is_file():
        component_list = root / 'ComponentList.SC2Components'
    try:
        xml = component_list.read_bytes().decode('utf-8')
    except (OSError, UnicodeDecodeError) as exc:
        raise DevkitError(tr('Cannot read ComponentList')) from exc
    out = []
    done = False
    for line in rust_lines(xml):
        if 'Type="text"' in line:
            if not done:
                for locale in LOCALES:
                    out.append(f'    <DataComponent Type="text" Locale="{locale}">GameText'
                               '</DataComponent>\n')
                done = True
            continue
        out.append(line)
        out.append('\n')
    text = ''.join(out)
    if not done:
        # Not a single text entry existed: insert before the closing tag
        block = '\n'.join(
            f'    <DataComponent Type="text" Locale="{locale}">GameText</DataComponent>'
            for locale in LOCALES)
        text = text.replace('</Components>', f'{block}\n</Components>')
    write_utf8(component_list, text)

    return tr('Normalized {p0} locale directories into 12 camel-case ones, ComponentList rewritten '
              '(template from {p1})',
              p0=len(found), p1=template.name)


def _remove_tree(path):
    """`remove_dir_all`: best effort, missing directories are not an error."""
    try:
        for entry in os.scandir(path):
            child = Path(entry.path)
            if child.is_dir() and not entry.is_symlink():
                _remove_tree(child)
            else:
                child.unlink()
        path.rmdir()
    except OSError:
        pass


def prune_shadowing(root, reference):
    """Prune by **shadow**: delete only keys the reference file also defines.

    Third-party mods are often derived from a campaign and copy the **whole campaign
    text** into their own package; those keys then collide with the campaign's. Only
    keys the campaign also defines are removed - the mod's own keys (subtitles,
    `StringExternal` parameters) stay. Pruning by prefix does delete those, which was
    measured the hard way.

    shortcut: the reference file is read as `Kind/Field/id=value` lines.
    """
    root = Path(root)
    reference = Path(reference)
    try:
        raw = reference.read_bytes()
    except OSError as exc:
        raise DevkitError(tr('Cannot read {p0}', p0=reference)) from exc
    _bom, body = _decode(raw)
    keys = {line.split('=')[0] for line in rust_lines(body) if '=' in line}

    dropped_total = 0
    files = 0
    for entry in os.scandir(root):
        locale_dir = Path(entry.path)
        name = locale_dir.name.lower()
        if not locale_dir.is_dir() or not name.endswith('.sc2data') or name == 'base.sc2data':
            continue
        data = locale_dir / 'LocalizedData'
        if not data.is_dir():
            continue
        for txt in os.scandir(data):
            path = Path(txt.path)
            if not path.is_file():
                continue
            raw = path.read_bytes()
            has_bom, body = _decode(raw)
            kept = []
            dropped = 0
            for line in rust_lines(body):
                key = line.split('=')[0]
                if '=' in line and key in keys:
                    dropped += 1
                else:
                    kept.append(line)
            if dropped > 0:
                out = (BOM if has_bom else b'') + '\n'.join(kept).encode('utf-8') + b'\n'
                path.write_bytes(out)
                dropped_total += dropped
                files += 1
    return tr('Pruned {p0} keys (in {p1} files) by the shadow of {p2}',
              p0=dropped_total, p1=files, p2=reference)


def prune(root, drop_prefixes):
    """Prune by prefix (the blunt version). Use `prune_shadowing` for precision."""
    root = Path(root)
    dropped = 0
    files = 0
    touched = []
    for entry in os.scandir(root):
        locale_dir = Path(entry.path)
        if not locale_dir.is_dir() or '.sc2data' not in str(locale_dir).lower():
            continue
        for sub in os.scandir(locale_dir):
            directory = Path(sub.path)
            if not directory.is_dir():
                continue
            for txt in os.scandir(directory):
                path = Path(txt.path)
                if not path.is_file():
                    continue
                raw = path.read_bytes()
                has_bom, body = _decode(raw)
                kept = []
                removed = 0
                for line in rust_lines(body):
                    key = line.split('=')[0]
                    # Only key lines carry `=`; comments and blank lines are kept
                    if '=' in line and any(key.startswith(prefix) for prefix in drop_prefixes):
                        removed += 1
                    else:
                        kept.append(line)
                if removed > 0:
                    out = (BOM if has_bom else b'') + '\n'.join(kept).encode('utf-8') + b'\n'
                    path.write_bytes(out)
                    dropped += removed
                    files += 1
                    touched.append(f'{locale_dir.name}/{path.name}: -{removed}')
    return tr('Dropped {p0} keys (in {p1} files): {p2}',
              p0=dropped, p1=files, p2=', '.join(touched))


def set_keys(root, locale, pairs):
    """Set localization keys in place: an existing key is **replaced**, a missing one appended.

    The file's BOM is preserved. **Both tables are written**: `Unit/Name/*` and
    `Button/Tooltip/*` live in `GameStrings`, while object names exported by the Editor
    often sit in `ObjectStrings` - when it is unclear which table gets the key, putting
    it in both is simplest (a duplicate is harmless).
    """
    directory = Path(root) / f'{locale}.SC2Data' / 'LocalizedData'
    directory.mkdir(parents=True, exist_ok=True)
    notes = []
    for name in ('ObjectStrings.txt', 'GameStrings.txt'):
        replaced, added = _set_keys_in(directory / name, pairs)
        notes.append(tr('{p0}: replaced {p1}, added {p2}', p0=name, p1=replaced, p2=added))
    return tr('{p0} -> {p1}', p0=locale, p1=' | '.join(notes))


def _set_keys_in(file, pairs):
    try:
        raw = file.read_bytes()
    except OSError:
        raw = b''
    has_bom, text = _decode(raw)
    lines = rust_lines(text)
    replaced = 0
    added = 0
    for key, value in pairs:
        for index, line in enumerate(lines):
            if line.split('=')[0] == key:
                lines[index] = f'{key}={value}'
                replaced += 1
                break
        else:
            lines.append(f'{key}={value}')
            added += 1
    out = (BOM if has_bom else b'') + '\n'.join(lines).encode('utf-8') + b'\n'
    file.write_bytes(out)
    return replaced, added
