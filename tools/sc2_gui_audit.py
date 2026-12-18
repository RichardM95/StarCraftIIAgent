"""Read-only GUI policy for editable SC2 Triggers and in-memory candidates."""
from collections import defaultdict
from pathlib import Path
import json
import re
from xml.etree import ElementTree as ET

from sc2_triggers import ref_key
from sc2_i18n import UIArgumentParser, run_cli

MODES = ('report', 'prefer', 'pure')
NAMED = {'Trigger', 'Category', 'Variable', 'FunctionDef', 'ParamDef', 'Preset', 'PresetValue', 'Structure'}
OWNERS = {'Trigger', 'FunctionDef', 'CustomScript'}


def script_signature(kind, node):
    if kind == 'Comment':
        return None
    markers = []
    if kind == 'CustomScript':
        markers.append('CustomScript')
    if kind == 'FunctionCall' and node.find("FunctionDef[@Library='Ntve'][@Id='00000123']") is not None:
        markers.append('CustomAction')
    if kind == 'Param' and node.find('CustomType') is not None:
        markers.append('CustomParam')
    if node.find('FlagCustomScript') is not None:
        markers.append('FlagCustomScript')
    # ExpressionCode is a GUI expression slot name, not a Galaxy body.
    code = tuple((child.text or '', child.get('Value', '')) for child in node.iter('ScriptCode'))
    if code:
        markers.append('ScriptCode')
    if markers:
        return tuple(markers), code


def inventory(root, names=None, check_layout=True):
    scripts, labels, parents = {}, {}, defaultdict(set)
    issues = []
    seen, linked, members = set(), set(), defaultdict(list)
    containers = [(root, root.find('Standard').get('Id', '') if root.find('Standard') is not None else '')]
    containers.extend((lib, lib.get('Id', '')) for lib in root.findall('Library'))
    libraries = {lib for _, lib in containers}
    for container, lib in containers:
        for node in container.findall('Element'):
            kind, ident = node.get('Type', ''), node.get('Id', '')
            key = lib, kind, ident
            if key in seen:
                raise ValueError('Duplicate GUI element: ' + '/'.join(key))
            seen.add(key)
            signature = script_signature(kind, node)
            if signature:
                scripts[key] = signature
            if kind in NAMED | OWNERS:
                anchor = kind + '/Name/' + (f'lib_{lib}_' if lib else '') + ident
                label = (names or {}).get(anchor, '').strip()
                labels[key] = label or node.findtext('Identifier') or ident
                if check_layout and names is not None and not label and kind in NAMED:
                    issues.append(('missing_name', anchor))
            for child in node.iter():
                if child is node or not child.get('Type') or not child.get('Id'):
                    continue
                target = ref_key(child, key)
                if target[0] not in libraries:
                    continue
                if check_layout:
                    linked.add(target)
                if target[1] in ('FunctionCall', 'Param'):
                    parents[target].add(key)
                elif child.tag in ('Variable', 'Parameter', 'Member') and kind in ('Trigger','FunctionDef','Structure'):
                    parents[target].add(key)
                elif child.tag == 'Item' and kind in ('Category','Preset'):
                    members[target].append(key)
        for item in container.findall('Root/Item'):
            key = ref_key(item, (lib, '', ''))
            members[key].append((lib, 'Root', ''))
            if check_layout and key[0] in libraries:
                linked.add(key)
    if check_layout:
        for key in sorted(linked - seen):
            issues.append(('missing_reference', '/'.join(key)))
        for key in sorted(seen):
            count = len(members.get(key, ()))
            if key[1] in NAMED | OWNERS and not parents.get(key) and not count:
                issues.append(('ungrouped', '/'.join(key)))
            if count > 1:
                issues.append(('multiple_groups', '/'.join(key)))
    result = {}
    for key, signature in scripts.items():
        todo, visited, owners = [key], set(), set()
        while todo:
            current = todo.pop()
            if current in visited:
                continue
            visited.add(current)
            if current[1] in OWNERS:
                owners.add(current)
            else:
                todo.extend(parents.get(current, ()))
        result[key] = signature, sorted(owners)
    return result, labels, issues


def audit(root, baseline=None, *, names=None, mode='prefer', reason=None, scope=None):
    if mode not in MODES or (reason is not None and not isinstance(reason, str)):
        raise ValueError('Expected GUI mode report/prefer/pure and an optional reason string')
    reason = (reason or '').strip()
    current, labels, issues = inventory(root, names)
    old, previous, _ = inventory(baseline, check_layout=False) if baseline is not None else ({}, {}, [])
    rows = []
    if scope and scope not in {'/'.join(k) for k in labels.keys() | previous.keys() if k[1] in OWNERS}:
        raise ValueError('Unknown GUI owner: ' + scope)
    for key in sorted(current.keys() | old.keys()):
        before, after = old.get(key), current.get(key)
        if scope and not any(scope == '/'.join(o) for item in (before, after) if item for o in item[1]):
            continue
        if not after:
            status = 'removed'
        elif baseline is None:
            status = 'existing'
        elif not before:
            status = 'added'
        elif before != after:
            status = 'modified'
        else:
            status = 'unchanged'
        signature, owners = after or before
        rows.append(dict(element='/'.join(key), kinds=list(signature[0]), status=status,
                         owners=[dict(id='/'.join(o), name=labels.get(o) or previous.get(o)) for o in owners]))
    blocked = [r['element'] for r in rows if
               (mode == 'pure' and r['status'] != 'removed') or
               (mode == 'prefer' and not reason and r['status'] in ('added', 'modified'))]
    return dict(mode=mode, baseline=baseline is not None, reason=reason, scope=scope,
                count=sum(r['status'] != 'removed' for r in rows), scripts=rows, blocked=blocked,
                layout_issue_count=len(issues), layout_examples=issues[:30])


def localized_names(folder, locale, changes):
    if not re.fullmatch('[a-z]{2}[A-Z]{2}', locale):
        raise ValueError('Invalid locale')
    path = f'{locale}.SC2Data/LocalizedData/TriggerStrings.txt'
    data = changes.get(path)
    if data is None:
        data = (folder/path).read_bytes() if (folder/path).is_file() else b''
    return dict(line.split('=', 1) for line in data.decode('utf-8-sig').splitlines() if '=' in line)


def main():
    parser = UIArgumentParser(description='Audit editable GUI scripts and ownership')
    parser.add_argument('--target', required=True, type=Path)
    parser.add_argument('--baseline', type=Path)
    parser.add_argument('--gui-mode', choices=MODES, default='prefer')
    parser.add_argument('--gui-reason')
    parser.add_argument('--gui-owner', help='Library/Type/Id, e.g. /Trigger/01234567')
    parser.add_argument('--locale', default='zhCN')
    args = parser.parse_args()
    def load(path, optional=False):
        if path.is_dir():
            path = path/'Triggers'
            if optional and not path.exists() and (path.parent/'ComponentList.SC2Components').is_file():
                return ET.Element('TriggerData')
        node = ET.parse(path).getroot()
        if node.tag != 'TriggerData':
            raise ValueError('Expected Triggers XML')
        return node
    try:
        folder = args.target if args.target.is_dir() else args.target.parent
        result = audit(load(args.target, True), load(args.baseline) if args.baseline else None,
                       names=localized_names(folder, args.locale, {}), mode=args.gui_mode,
                       reason=args.gui_reason, scope=args.gui_owner)
    except (ValueError, OSError, ET.ParseError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False))
    return int(bool(result['blocked']))


if __name__ == '__main__':
    raise SystemExit(run_cli(main))
