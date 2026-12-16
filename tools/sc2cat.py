#!/usr/bin/env python3
"""StarCraft II devkit CLI: inspect, edit and package .SC2Map / .SC2Mod trees.

Pure standard library port of the `sc2cat` tool: catalog scanning, dependency
closure and conflicts, localized text, MPQ pack/unpack, deliverable self-check.
Machine-readable data (ids, counts, paths) is never translated; only the wording
around it is.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import shutil
import sys
import tempfile
import zipfile

from devkit import DevkitError, write_utf8
from devkit import catalog, closure, deps, doctor, drift, edit, galaxy, locale, map as sc2map
from devkit import mpq, rename, renamemap, triggers
from sc2_i18n import UIArgumentParser, run_cli, tr

#: Locale directories searched for `TriggerStrings.txt`, in priority order.
TRIGGER_NAME_LOCALES = ('enUS', 'zhCN', 'zhTW')

#: Top-level entries of a package, in the order they were archived.
PACKAGE_ENTRIES = ('Maps', 'Mods', 'metadata.json')

#: `sc2cat --version`, matching the Rust crate version.
VERSION = '0.1.0'


def rel(path, root):
    """`path` relative to `root`, or the path itself when it is not under `root`."""
    try:
        return str(Path(path).relative_to(Path(root)))
    except ValueError:
        return str(path)


def read_text(path):
    """Rust `read_to_string`: UTF-8 text without newline translation, one diagnostic."""
    try:
        return Path(path).read_bytes().decode('utf-8')
    except OSError as exc:
        raise DevkitError(tr('Cannot read {p0}', p0=path)) from exc
    except UnicodeDecodeError as exc:
        raise DevkitError(tr('{p0} is not valid UTF-8', p0=path)) from exc


def load_trigger_names(map_dir):
    """Find TriggerStrings inside the map (enUS first) and parse trigger display names."""
    for locale_name in TRIGGER_NAME_LOCALES:
        # The directory is `enUS.SC2Data` (one directory), not `enUS/SC2Data`.
        path = (Path(map_dir) / f'{locale_name}.SC2Data' / 'LocalizedData'
                / 'TriggerStrings.txt')
        try:
            text = path.read_bytes().decode('utf-8-sig')
        except (OSError, UnicodeDecodeError):
            continue
        names = triggers.trigger_names(text)
        if names:
            return names
    return {}


def _pair(text, message):
    """Split `old_id=new_id`; `message` is the diagnostic used when the `=` is missing."""
    if '=' not in text:
        raise DevkitError(message)
    old, _, new = text.partition('=')
    return old, new


def _command_find(args):
    query = args.query.lower()
    everything = catalog.scan(args.root)
    hits = [entry for entry in everything
            # Both spellings are accepted (Unit and CUnit): a typo would silently yield
            # zero hits, so the match has to be lenient.
            if query in entry.id.lower()
            and (args.type is None
                 or entry.kind.lstrip('C') == args.type.lstrip('C'))]
    hits.sort(key=lambda entry: (entry.kind, entry.id))
    print(tr('Scanned {p0} catalog rows, {p1} hit', p0=len(everything), p1=len(hits)))
    for entry in hits[:args.limit]:
        print(f'  {entry.kind:<24} {entry.id:<38} {rel(entry.file, args.root)}')
    if len(hits) > args.limit:
        print(tr('  ... {p0} more', p0=len(hits) - args.limit))
    return 0


def _command_types(args):
    everything = catalog.scan(args.root)
    counts = []
    for entry in everything:
        for item in counts:
            if item[0] == entry.kind:
                item[1] += 1
                break
        else:
            counts.append([entry.kind, 1])
    counts.sort(key=lambda item: (-item[1], item[0]))
    print(tr('{p0} rows in total, {p1} types', p0=len(everything), p1=len(counts)))
    for kind, number in counts[:args.limit]:
        print(f'  {kind:<28} {number}')
    return 0


def _command_set_placed_unit(args):
    count, path = sc2map.replace_placed_unit(args.map, args.from_unit, args.to_unit)
    print(tr('wrote {p0}: {p1} x UnitType="{p2}" -> "{p3}"', p0=path, p1=count,
             p2=args.from_unit, p3=args.to_unit))
    return 0


def _command_diff_dep(args):
    difference = drift.compare(args.original, args.ours)
    print(tr('lost {p0} / added {p1} / changed {p2}', p0=len(difference.lost),
             p1=len(difference.added), p2=len(difference.changed)))
    for key in difference.lost:
        print(tr('  FAIL lost {p0}', p0=key))
    for key in difference.added:
        print(tr('  +    added {p0}', p0=key))
    for key, before, after in difference.changed:
        print(tr('  ~    changed {p0}  ({p1} -> {p2} bytes)', p0=key, p1=before, p2=after))
    if difference.clean():
        print(tr('The two copies are identical'))
    elif not difference.lost:
        print(tr('Nothing was lost; every "added/changed" line above must be explainable before '
                 'shipping'))
    else:
        # A lost file is not a warning: it is a migration accident.
        print(tr('lost {p0} files - this is a migration accident, not shippable',
                 p0=len(difference.lost)), file=sys.stderr)
        return 1
    return 0


def _command_rename_map(args):
    path = args.map if args.map is not None else Path(renamemap.MAP_FILE)
    mapping = renamemap.Map.load(path)
    if args.add is not None:
        old, new = _pair(args.add, tr('--add must read old_id=new_id'))
        is_new = mapping.upsert(renamemap.Row(old_id=old, new_id=new, table=args.table or '',
                                              dependency=args.why or '', status='todo'))
        mapping.save()
        print(tr('{p0} {p1} -> {p2} ({p3})', p0=tr('added') if is_new else tr('updated'),
                 p1=old, p2=new, p3=path))
    else:
        print(tr('{p0}: {p1} rows (done {p2} / todo {p3})', p0=path, p1=len(mapping.rows),
                 p2=len(mapping.done()), p3=len(mapping.todo())))
        for row in mapping.rows:
            print(f'  {row.old_id:<34} → {row.new_id:<34} {row.table:<18} '
                  f'{tr("dodges:")}{row.dependency:<22} {row.status}')
    return 0


def _command_ref_check(args):
    path = args.map if args.map is not None else Path(renamemap.MAP_FILE)
    mapping = renamemap.Map.load(path)
    verdicts = renamemap.check(mapping, args.baseline, args.current)
    print(f'{"id":<36} {tr("before"):>7} {tr("old id left"):>9} {tr("new id"):>9}  '
          f'{tr("verdict")}')
    bad = 0
    for verdict in verdicts:
        verdict_text = 'OK'
        if not verdict.ok():
            bad += 1
            verdict_text = 'BROKEN'
        print(f'{verdict.old_id:<36} {verdict.before:>7} {verdict.after_old:>9} '
              f'{verdict.after_new:>9}  {verdict_text}')
    print()
    if bad == 0:
        print(tr('Conservation: PASS ({p0} ids)', p0=len(verdicts)))
        return 0
    print(tr('Conservation: FAIL - {p0} ids still have leftovers or too few new references',
             p0=bad), file=sys.stderr)
    return 1


def _command_rename_id(args):
    pairs = [rename.Pair(from_id=old, to_id=new)
             for old, new in (_pair(item, tr('A pair must read old_id=new_id'))
                              for item in args.pair)]
    # Longest first, so a short id never eats the prefix of a long one (the boundary rule
    # already guards this).
    pairs.sort(key=lambda item: -len(item.from_id))
    files, hits = rename.rename(args.roots, pairs)
    print(tr('Changed {p0} files, {p1} occurrences', p0=files, p1=hits))
    for pair in pairs:
        print(f'  {pair.from_id} -> {pair.to_id}')
    return 0


def _own_node(nodes, within):
    """Index of the closure node whose dependency path matches `within`."""
    for index, node in enumerate(nodes):
        path = deps.path_of(node.dep)
        if path is not None and path.lower() == within.lower():
            return index
    raise DevkitError(tr('The closure has no {p0}', p0=within))


def _command_unit_closure(args):
    nodes, _missing = deps.closure(args.map, args.search)
    mine_index = _own_node(nodes, args.within)
    mine = closure.scan(nodes[mine_index].root)
    print(tr('Learned reference attributes ({p0}): {p1}',
             p0=len(mine.ref_attrs), p1=' '.join(sorted(mine.ref_attrs))))
    reach = closure.reachable(mine, args.unit)
    print(tr('Reachable from {p0}: {p1} ids (inside {p2})',
             p0='[' + ', '.join(f'"{unit}"' for unit in args.unit) + ']',
             p1=len(reach), p2=args.within))
    # The id sets of the other dependencies are **computed once**: rescanning every file
    # per id is quadratic and was measured to run forever.
    others = []
    for index, node in enumerate(nodes):
        if index == mine_index:
            others.append(set())
            continue
        found = set()
        for file in catalog.xml_files(node.root):
            try:
                entries = catalog.entries_in(file)
            except DevkitError:
                entries = []
            for entry in entries:
                found.add((entry.kind, entry.id))
        others.append(found)
    stolen = 0
    for ident in reach:
        node = mine.by_id.get(ident)
        if node is None:
            continue
        kind = node[0]
        who = [f'#{index + 1}' for index, found in enumerate(others)
               if index != mine_index and (kind, ident) in found]
        if not who:
            continue
        stolen += 1
        print(tr('  {p0} {p1}  <- also defined by {p2}', p0=kind, p1=ident, p2='/'.join(who)))
    print()
    if stolen == 0:
        print(tr('No id on this chain collides with another dependency - the conflict is not the '
                 'chain itself'))
    else:
        print(tr('{p0} ids on the chain are defined by others too. Keeping the order as it is '
                 'means they win; to win yourself you can only rename them', p0=stolen))
    return 0


def _command_dep_conflicts(args):
    nodes, missing = deps.closure(args.map, args.search)
    print(tr('Dependency closure of {p0} (lowest priority first):', p0=len(nodes)))
    for index, node in enumerate(nodes, 1):
        print(f'  {index:>3}  {node.dep}')
    for dep in missing:
        print(tr('   ??  not found: {p0}', p0=dep))
    owned = deps.owners(nodes)
    hits = 0
    print()
    for key in sorted(owned):
        kind, ident = key
        who = owned[key]
        if len(who) < 2:
            continue
        if args.kind is not None and not kind.startswith(args.kind):
            continue
        hits += 1
        winner = who[-1]
        print(tr('  {p0} {p1}  defined by {p2} dependencies -> winner is #{p3} {p4}',
                 p0=kind, p1=ident, p2=len(who), p3=winner + 1, p4=nodes[winner].dep))
    print()
    if hits == 0:
        print(tr('No duplicate id conflicts found'))
    else:
        print(tr('{p0} conflicts. To make our own mod win put it last; to coexist, rename our ids',
                 p0=hits))
    return 0


def _command_set_deps(args):
    directory = Path(args.map)
    header = next((directory / name for name in ('DocumentHeader', 'documentheader')
                   if (directory / name).is_file()), None)
    if header is None:
        raise DevkitError(tr('This directory has no DocumentHeader'))
    before = header.read_bytes()
    if not args.dep:
        for index, dep in enumerate(sc2map.read_dependencies(before), 1):
            print(f'{index:>3}  {dep}')
        return 0
    after = sc2map.set_dependencies(before, args.dep)
    header.write_bytes(after)
    print(tr('wrote {p0}: {p1} dependencies', p0=header, p1=len(args.dep)))
    for index, dep in enumerate(args.dep, 1):
        print(f'{index:>3}  {dep}')
    return 0


def _extract_for_review(package):
    """A zip package is self-checked too: extract it to a temp directory first."""
    # The Rust original shelled out to bsdtar (it treated `D:` as a remote host and had to
    # cd to the parent); the stdlib reads the zip directly instead.
    directory = Path(tempfile.gettempdir()) / 'sc2cat-doctor'
    shutil.rmtree(directory, ignore_errors=True)
    directory.mkdir(parents=True, exist_ok=True)
    try:
        with zipfile.ZipFile(package) as archive:
            archive.extractall(directory)
    except (zipfile.BadZipFile, OSError, ValueError) as exc:
        raise DevkitError(tr('Cannot extract {p0} (not a tar/zip?)', p0=package)) from exc
    return directory


def _command_doctor(args):
    package = Path(args.pkg)
    if package.is_file():
        package = _extract_for_review(package)
    findings = doctor.check(package)
    bad = 0
    for finding in findings:
        if finding.level is doctor.Level.OK:
            mark = '  ok  '
        elif finding.level is doctor.Level.WARN:
            mark = ' warn '
        else:
            mark = ' FAIL '
            bad += 1
        print(f'{mark}{finding.item}: {finding.detail}')
    if bad > 0:
        print(tr('{p0} checks failed - this package is not shippable yet', p0=bad),
              file=sys.stderr)
        return 1
    print(tr('All checks passed'))
    return 0


def _command_package(args):
    package = Path(args.pkg)
    # The metadata.json field types were measured: `mods` must be an **array**; written as a
    # string the whole file fails to parse and campaign is lost with it.
    mods_json = ', '.join(f'"{name}"' for name in args.mod)
    identifier = args.name.replace(' ', '-').lower()
    meta = (f'{{\n  "name": "{args.name}",\n  "author": "devkit",\n  "version": "1.0",\n'
            f'  "campaign": "{args.campaign}",\n  "miyin": {{\n    "format": 2,\n'
            f'    "id": "devkit.{identifier}",\n    "mods": [{mods_json}]\n  }}\n}}\n')
    (package / 'metadata.json').write_bytes(meta.encode('utf-8'))
    print(f'wrote {package}/metadata.json')

    # The archive lists its top level entries explicitly: using `.` gives every entry a
    # `./` prefix and the launcher no longer recognises `Maps/` at the root.
    archive_path = args.out if args.out is not None else package.with_suffix('.zip')
    entries = [top for top in PACKAGE_ENTRIES if (package / top).exists()]
    with zipfile.ZipFile(archive_path, 'w', zipfile.ZIP_DEFLATED) as archive:
        for top in entries:
            source = package / top
            if source.is_file():
                archive.write(source, top)
                continue
            for child in sorted(source.rglob('*')):
                name = f'{top}/{child.relative_to(source)}'.replace('\\', '/')
                if child.is_dir():
                    archive.writestr(name + '/', b'')
                else:
                    archive.write(child, name)
    print(tr('wrote {p0}: {p1} bytes', p0=archive_path, p1=archive_path.stat().st_size))
    print(tr('Next run sc2cat doctor {p0} to confirm', p0=package))
    return 0


def _command_layout(args):
    found = sc2map.layout(args.root)
    print(args.root)

    def show(label, path):
        if path is None:
            print(f'  {label:<16} {tr("(none)")}')
        else:
            print(f'  {label:<16} {rel(path, args.root)}')

    show('Triggers', found.triggers)
    show('MapScript', found.mapscript)
    show('ComponentList', found.component_list)
    print(f'  {"GameData":<16} {len(found.gamedata)}')
    for file in found.gamedata:
        print(f'      {Path(file).name}')
    return 0


def _command_spawns(args):
    found = sc2map.layout(args.map)
    if found.mapscript is None:
        raise DevkitError(tr('This directory has no MapScript.galaxy'))
    found_list = galaxy.spawns(found.mapscript)
    print(tr('{p0} UnitCreate calls', p0=len(found_list)))
    for spawn in found_list:
        print(f'  :{spawn.line:<6} {spawn.unit:<22} {spawn.player:<26} {spawn.count}')
    return 0


def _command_find_unit(args):
    found = sc2map.layout(args.map)
    if found.triggers is None:
        raise DevkitError(tr('This directory has no Triggers'))
    xml = read_text(found.triggers)
    names = load_trigger_names(args.map)
    everything = triggers.unit_values_named(xml, names)
    hits = [value for value in everything if value.value == args.unit]
    print(tr('{p0} Unit references, {p1} of them are {p2}',
             p0=len(everything), p1=len(hits), p2=args.unit))
    for value in hits[:60]:
        owner = value.trigger_name
        if owner is None:
            owner = value.trigger_id if value.trigger_id is not None else '?'
        print(f'  :{value.line:<6} {owner:<28} {value.start}..{value.end}')
    # Group by trigger, to make it easy to tell which set needs editing.
    by_trigger = []
    for value in hits:
        key = value.trigger_name
        if key is None:
            key = value.trigger_id if value.trigger_id is not None else tr('(no owner)')
        for item in by_trigger:
            if item[0] == key:
                item[1] += 1
                break
        else:
            by_trigger.append([key, 1])
    print(tr('  By trigger:'))
    for name, count in by_trigger:
        print(f'    {name:<32} {count}')
    return 0


def _command_pack(args):
    body = mpq.pack_dir(args.dir)
    output = args.out
    if output is None:
        # The Rust original trimmed trailing separators before appending the extension.
        stem = str(args.dir).rstrip('/\\')
        output = Path(f'{stem}.SC2Map')
    output.write_bytes(body)
    print(tr('wrote {p0}: {p1} bytes', p0=output, p1=len(body)))
    return 0


def _galaxy_file(map_dir):
    """MapScript.galaxy, accepting the all-lowercase spelling some tools write."""
    directory = Path(map_dir)
    for name in ('MapScript.galaxy', 'mapscript.galaxy'):
        candidate = directory / name
        if candidate.is_file():
            return candidate
    return None


def _command_inject(args):
    galaxy_file = _galaxy_file(args.map)
    if galaxy_file is None:
        raise DevkitError(tr('This directory has no MapScript.galaxy'))
    src = read_text(galaxy_file)
    if args.fn is not None and args.after is None:
        out, ok = galaxy.inject_into_fn(src, args.fn, args.code)
        where = tr('after the action section of {p0}', p0=args.fn)
    elif args.fn is None and args.after is not None:
        out, ok = galaxy.inject_after_line(src, args.after, args.code)
        where = tr('after the line containing "{p0}"', p0=args.after)
    else:
        raise DevkitError(tr('--fn and --after are mutually exclusive and one is required'))
    if not ok:
        raise DevkitError(tr('{p0} has no {p1}, the file was not changed',
                             p0=galaxy_file, p1=where))
    write_utf8(galaxy_file, out)
    print(tr('wrote {p0}: {p1} lines inserted {p2}',
             p0=galaxy_file, p1=len(args.code), p2=where))
    return 0


def _command_unpack(args):
    entries = mpq.read_entries(args.file)
    for name, body in entries:
        path = Path(args.out) / name.replace('\\', '/')
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
    print(tr('Extracted {p0} files to {p1}', p0=len(entries), p1=args.out))
    return 0


def _command_add_dep(args):
    path = Path(args.root) / 'DocumentHeader'
    try:
        before = path.read_bytes()
    except OSError as exc:
        raise DevkitError(tr('Cannot read {p0}', p0=path)) from exc
    after = sc2map.add_dependency(before, args.dep)
    print(tr('Dependency table {p0} -> {p1} bytes', p0=len(before), p1=len(after)))
    path.write_bytes(after)
    print(f'wrote {path}: +{args.dep}')
    return 0


def _command_set_unit(args):
    found = sc2map.layout(args.map)
    if found.triggers is None:
        raise DevkitError(tr('This directory has no Triggers'))
    triggers_file = found.triggers
    xml = read_text(triggers_file)
    names = load_trigger_names(args.map)
    hits = [value for value in triggers.unit_values_named(xml, names)
            if value.value == args.from_unit
            and (args.in_trigger is None
                 or value.trigger_name == args.in_trigger
                 or value.trigger_id == args.in_trigger)]
    if not hits:
        if args.in_trigger is not None:
            raise DevkitError(tr('Trigger "{p0}" has no <Value>{p1}</Value>, the file was not '
                                 'changed', p0=args.in_trigger, p1=args.from_unit))
        raise DevkitError(tr('Triggers has no <Value>{p0}</Value>, the file was not changed',
                             p0=args.from_unit))
    edits = [(value.start, value.end, args.to_unit) for value in hits]
    out = edit.splice(xml, edits)
    if args.dry_run:
        print(tr('Would replace {p0} occurrences of {p1} -> {p2}, not written:',
                 p0=len(hits), p1=args.from_unit, p2=args.to_unit))
        for value in hits:
            # Offsets are character indices here (the Rust original counted bytes).
            print(tr('  :{p0:<6} characters {p1}..{p2}', p0=value.line, p1=value.start,
                     p2=value.end))
        return 0
    write_utf8(triggers_file, out)
    print(tr('wrote {p0}: {p1} x {p2} -> {p3}', p0=triggers_file, p1=len(hits),
             p2=args.from_unit, p3=args.to_unit))

    # What the game runs is MapScript.galaxy: editing Triggers alone changes nothing.
    galaxy_file = _galaxy_file(args.map)
    if galaxy_file is None:
        return 0
    # A trigger's display name without spaces is its function name:
    # `Intro Cinematic` -> `gt_IntroCinematic_Func`
    function_name = args.galaxy_fn
    if function_name is None and args.in_trigger is not None:
        display = names.get(args.in_trigger, args.in_trigger)
        function_name = f'gt_{display.replace(" ", "")}_Func'
    if function_name is None:
        raise DevkitError(tr(
            '--in-trigger was given but no galaxy function name can be derived (this map has no '
            'TriggerStrings) - pass --galaxy-fn gt_Xxx_Func, otherwise the source is changed but '
            'the product is not and nothing changes in game'))
    src = read_text(galaxy_file)
    after, count = galaxy.replace_created_unit(src, args.from_unit, args.to_unit, function_name)
    if count == 0:
        print(tr('  {p0} has no create call to replace - nothing changes in game',
                 p0=galaxy_file.name))
    else:
        write_utf8(galaxy_file, after)
        print(tr('wrote {p0}: {p1} x create call {p2} -> {p3}', p0=galaxy_file, p1=count,
                 p2=args.from_unit, p3=args.to_unit))
    return 0


def _command_normalize(args):
    print(locale.normalize(args.root))
    return 0


def _command_prune_locale(args):
    print(locale.prune(args.root, args.drop_prefix))
    return 0


def _command_prune_shadowing(args):
    print(locale.prune_shadowing(args.root, args.reference))
    return 0


def _command_localize(args):
    pairs = []
    for item in args.set:
        if '=' not in item:
            raise DevkitError(tr('--set must read key=value, got {p0}', p0=item))
        key, _, value = item.partition('=')
        pairs.append((key, value))
    print(locale.set_keys(args.root, args.locale, pairs))
    return 0


#: Subcommand name -> its handler. Order matches the Rust help output.
HANDLERS = {
    'find': _command_find,
    'types': _command_types,
    'set-placed-unit': _command_set_placed_unit,
    'diff-dep': _command_diff_dep,
    'rename-map': _command_rename_map,
    'ref-check': _command_ref_check,
    'rename-id': _command_rename_id,
    'unit-closure': _command_unit_closure,
    'dep-conflicts': _command_dep_conflicts,
    'set-deps': _command_set_deps,
    'doctor': _command_doctor,
    'package': _command_package,
    'layout': _command_layout,
    'spawns': _command_spawns,
    'find-unit': _command_find_unit,
    'pack': _command_pack,
    'unpack': _command_unpack,
    'inject': _command_inject,
    'add-dep': _command_add_dep,
    'set-unit': _command_set_unit,
    'normalize': _command_normalize,
    'prune-locale': _command_prune_locale,
    'prune-shadowing': _command_prune_shadowing,
    'localize': _command_localize,
}


def build_parser():
    parser = UIArgumentParser(description='StarCraft II devkit CLI',
                              epilog='Run "sc2cat <subcommand> --help" for the flags of one '
                                     'subcommand.')
    parser.add_argument('--version', action='version', version=f'sc2cat {VERSION}')
    sub = parser.add_subparsers(dest='command', required=True, metavar='<subcommand>')

    def command(name, summary):
        # clap showed each subcommand's doc comment both in the listing and in its own
        # `--help`, so the summary doubles as the description.
        child = sub.add_parser(name, help=summary, description=summary)
        child.set_defaults(handler=HANDLERS[name])
        return child

    find = command('find', 'Find a catalog row by id anywhere in a tree (no file name assumed)')
    find.add_argument('root', type=Path, help='Tree to scan')
    find.add_argument('query', help='Substring of the row id')
    find.add_argument('--type', dest='type', help='Only rows of this catalog type (Unit or CUnit)')
    find.add_argument('--limit', type=int, default=40, help='Maximum rows to list')

    types = command('types', 'List the catalog types a tree contains and their counts')
    types.add_argument('root', type=Path, help='Tree to scan')
    types.add_argument('--limit', type=int, default=40, help='Maximum types to list')

    placed = command('set-placed-unit',
                     'Retype the units placed on a map (the UnitType attribute)')
    placed.add_argument('map', type=Path, help='Map directory')
    placed.add_argument('--from', dest='from_unit', required=True, help='Unit type to replace')
    placed.add_argument('--to', dest='to_unit', required=True, help='Unit type to write')

    diff = command('diff-dep', 'Dependency drift report: what our copy changed relative to the '
                               'original; run before shipping')
    diff.add_argument('original', type=Path, help='The original dependency directory')
    diff.add_argument('ours', type=Path, help='The copy we ship')

    mapping = command('rename-map',
                      'Rename map: a TSV in the working directory; --add appends a row')
    mapping.add_argument('--map', type=Path, help='Map file, default ./sc2cat-rename-map.tsv')
    mapping.add_argument('--add', help='Append a row, old_id=new_id')
    mapping.add_argument('--table', help='Table of the row (for example CUnit+CActorUnit)')
    mapping.add_argument('--why', help='Which dependency this rename dodges (audit trail)')

    ref = command('ref-check', 'Reference conservation check: no old id left, no fewer new ids')
    ref.add_argument('--baseline', type=Path, nargs='+', action='extend', default=[],
                     required=True, help='Tree(s) before the change')
    ref.add_argument('--current', type=Path, nargs='+', action='extend', default=[],
                     required=True, help='Tree(s) after the change')
    ref.add_argument('--map', type=Path, help='Rename map file')

    rename_id = command('rename-id',
                        'Rename a catalog id (with every reference) so two data sets coexist')
    rename_id.add_argument('roots', type=Path, nargs='+', help='Directories to change')
    rename_id.add_argument('--pair', nargs='+', action='extend', default=[], required=True,
                           help='Pair, old_id=new_id; longer ids are replaced first')

    chain = command('unit-closure', 'Follow one unit: which ids it references and which are taken')
    chain.add_argument('map', type=Path, help='Map directory')
    chain.add_argument('--search', type=Path, nargs='+', action='extend', default=[],
                       required=True, help='Dependency search roots')
    chain.add_argument('--unit', nargs='+', action='extend', default=[], required=True,
                       help='Starting id(s)')
    chain.add_argument('--within', required=True,
                       help='Dependency to start the closure from (a relative path under '
                            '--search)')

    conflicts = command('dep-conflicts',
                        'Dependency conflicts: expand the closure and list who wins')
    conflicts.add_argument('map', type=Path, help='Map directory (the one with a DocumentHeader)')
    conflicts.add_argument('--search', type=Path, nargs='+', action='extend', default=[],
                           required=True, help='Dependency search roots')
    conflicts.add_argument('--kind', help='Only tables with this prefix (for example C)')

    set_deps = command('set-deps', 'Rewrite the map dependency table in the given order')
    set_deps.add_argument('map', type=Path, help='Map directory')
    set_deps.add_argument('--dep', nargs='+', action='extend', default=[],
                          help='Dependencies in the wanted order, e.g. file:Mods\\X.SC2Mod')

    doctor_parser = command('doctor', 'Deliverable self-check: is this package half finished')
    doctor_parser.add_argument('pkg', type=Path, help='Package directory or zip')

    package = command('package',
                      'Pack Maps/ and Mods/ into a launcher-importable zip with metadata')
    package.add_argument('pkg', type=Path, help='Directory holding Maps/ and Mods/')
    package.add_argument('--out', type=Path,
                         help='Output zip; defaults to the same name beside it')
    package.add_argument('--name', required=True,
                         help='Package name (written into metadata.json)')
    package.add_argument('--campaign', default='wol',
                         help='Expansion it belongs to, e.g. wol / hots / lotv')
    package.add_argument('--mod', nargs='+', action='extend', default=[],
                         help='Dependency module, counted from the first segment after Mods/')

    layout = command('layout', 'Show what a .SC2Map / .SC2Mod directory contains')
    layout.add_argument('root', type=Path, help='Module directory')

    spawns = command('spawns',
                     'List the unit spawns of a map (from the generated MapScript.galaxy)')
    spawns.add_argument('map', type=Path, help='Map directory')

    find_unit = command('find-unit', 'Find references to one unit in Triggers (read-only)')
    find_unit.add_argument('map', type=Path, help='Map directory')
    find_unit.add_argument('unit', help='Unit id')

    pack = command('pack', 'Pack an exploded map directory into a single-file MPQ')
    pack.add_argument('dir', type=Path, help='Directory to pack (for example x.SC2Map)')
    pack.add_argument('--out', type=Path,
                      help='Output file; defaults to the same name plus .SC2Map')

    unpack = command('unpack', 'Unpack a single-file MPQ back into a directory')
    unpack.add_argument('file', type=Path, help='Single-file .SC2Map / .SC2Mod')
    unpack.add_argument('--out', type=Path, required=True, help='Where to unpack')

    inject = command('inject',
                     'Insert Galaxy code into a trigger function (the product must change too)')
    inject.add_argument('map', type=Path, help='Map directory')
    inject.add_argument('--fn', help='Function name, e.g. gt_Init01Technology_Func '
                                     '(inserted after the runActions guard)')
    inject.add_argument('--after', help='Line anchor: insert after the first line containing it '
                                        '(indent follows the anchor). One of --fn or --after')
    inject.add_argument('--code', nargs='+', action='extend', default=[], required=True,
                        help='Code line to insert; repeat in order')

    add_dep = command('add-dep', 'Append one dependency to a DocumentHeader')
    add_dep.add_argument('root', type=Path,
                         help='Module directory (the one with a DocumentHeader)')
    add_dep.add_argument('dep', help='Dependency string, e.g. file:Mods\\kit_lotv_zeratul.SC2Mod')

    set_unit = command('set-unit',
                       'Replace unit references in Triggers exactly (the Value text only)')
    set_unit.add_argument('map', type=Path, help='Map directory')
    set_unit.add_argument('--from', dest='from_unit', required=True, help='Unit id to replace')
    set_unit.add_argument('--to', dest='to_unit', required=True, help='Unit id to write')
    set_unit.add_argument('--dry-run', action='store_true',
                          help='Only show what would change, do not write')
    set_unit.add_argument('--in-trigger',
                          help='Only references of this trigger (its display name or Element Id)')
    set_unit.add_argument('--galaxy-fn',
                          help='Galaxy function name (e.g. gt_IntroCinematic_Func); requires '
                               '--in-trigger')

    normalize = command('normalize',
                        'Turn an extracted CASC directory into the shippable shape')
    normalize.add_argument('root', type=Path, help='Module directory')

    prune = command('prune-locale', 'Drop localization keys by prefix (in every locale)')
    prune.add_argument('root', type=Path, help='Module directory')
    prune.add_argument('--drop-prefix', nargs='+', action='extend', default=[], required=True,
                       help='Prefix to drop, e.g. Conversation/')

    shadowing = command('prune-shadowing',
                        'Prune by shadow: drop only the keys the reference has too')
    shadowing.add_argument('root', type=Path, help='Module directory')
    shadowing.add_argument('--reference', type=Path, required=True,
                           help='Reference file, e.g. the campaign GameStrings.txt')

    localize = command('localize', 'Set a localization string in place (replace, else append)')
    localize.add_argument('root', type=Path, help='Module directory')
    localize.add_argument('--locale', default='zhCN', help='Locale directory to write')
    localize.add_argument('--set', nargs='+', action='extend', default=[], required=True,
                          help='Entry, e.g. Unit/Name/Zealot=狂热者')

    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    # clap declared `--galaxy-fn` as `requires = "in_trigger"`: a usage error, exit status 2.
    if getattr(args, 'galaxy_fn', None) is not None and args.in_trigger is None:
        parser.error(tr('--galaxy-fn requires --in-trigger'))
    try:
        return args.handler(args)
    except (DevkitError, OSError) as exc:
        # Rust returned an anyhow error here, which printed `Error: <message>` and exited 1.
        print(f'Error: {exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(run_cli(main))
