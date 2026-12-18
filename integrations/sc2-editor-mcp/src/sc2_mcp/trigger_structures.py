"""Bounded GUI records backed by native Crucible patrol-record output.

Global scalar/one-dimensional records, scalar fields and literal field arrays.
Nested records, reference parameters and executable initializers fail closed.
"""
import copy
import re


def prepare(gen):
    gen.structure_declarations = []
    gen.structure_members = {}
    for identity, (d, key, node) in gen.structures.items():
        if set(c.tag for c in node) - {'Identifier', 'Variable', 'Comment'}:
            gen.error('unsupported structure metadata', d, key)
        fields = []
        names = set()
        for ref in node.findall('Variable'):
            md, mk, member = gen.resolve(ref, d, key)
            vt = member.find('VariableType')
            kind = vt.find('Type').get('Value') if vt is not None and vt.find('Type') is not None else None
            if kind == 'preset' and vt.find('TypeElement') is not None:
                _, pk, preset = gen.resolve(vt.find('TypeElement'), md, mk)
                if (pk[1] == 'Preset' and preset.find('PresetInteger') is not None
                        and preset.find('BaseType') is not None and preset.find('BaseType').get('Value') == 'int'
                        and gen.typ(member, md, mk, 'VariableType') == 'int'):
                    kind = 'int_preset'
            if (mk[1] != 'Variable' or kind not in {'int', 'fixed', 'bool', 'unit', 'point', 'unitgroup', 'int_preset'}
                    or set(c.tag for c in member) - {'Identifier', 'VariableType', 'Value', 'Comment'}
                    or set(c.tag for c in vt) - ({'Type', 'TypeElement'} if kind == 'int_preset' else {'Type', 'ArraySize'})
                    or (str(md.path), mk) in gen.global_variables
                    or (str(md.path), mk) in gen.structure_members):
                gen.error('unsupported structure member', md, mk)
            symbol = 'lv_' + gen.symbol(md, mk).rsplit('gv_', 1)[-1]
            if symbol in names: gen.error('duplicate structure member name', md, mk)
            names.add(symbol)
            typ = gen.typ(member, md, mk, 'VariableType')
            values = member.findall('Value')
            if len(values) > 1: gen.error('duplicate structure member default', md, mk)
            value = gen.param(values[0], md, mk) if values else None
            pattern = {'int_preset': r'ge_[A-Za-z0-9_]+|-?\d+', 'int': r'-?\d+', 'fixed': r'-?\d+(?:\.\d+)?',
                       'bool': r'true|false', 'unit': r'null', 'point': r'null',
                       'unitgroup': r'null|UnitGroupEmpty\(\)'}[kind]
            if value is not None and not re.fullmatch(pattern, value):
                gen.error('unsupported structure member initializer', md, mk)
            gen.structure_members[(str(md.path), mk)] = {'owner': identity, 'symbol': symbol}
            fields.append({'type': typ, 'symbol': symbol, 'value': value})
        if not fields: gen.error('empty structure', d, key)
        gen.structure_declarations.append((d, key, fields))


def record_type(gen, d, key, node, tag):
    vt = node.find(tag)
    if (tag != 'VariableType' or (str(d.path), key) not in gen.global_variables
            or set(c.tag for c in vt) - {'Type', 'TypeElement', 'ArraySize'}
            or len(vt.findall('Type')) != 1 or len(vt.findall('TypeElement')) != 1):
        gen.error('unsupported structure type', d, key)
    sd, sk, _ = gen.resolve(vt.find('TypeElement'), d, key)
    if (str(sd.path), sk) not in gen.structures: gen.error('unregistered structure type', d, key)
    return gen.symbol(sd, sk)


def register_global(gen, d, key, node):
    record_type(gen, d, key, node, 'VariableType')
    if node.find('Value') is not None: gen.error('unsupported whole structure initializer', d, key)
    arrays = node.findall('VariableType/ArraySize')
    if len(arrays) > 1: gen.error('unsupported structure array rank', d, key)
    if arrays:
        array = arrays[0]
        if set(array.attrib) != {'Dim', 'Value'} or len(array):
            gen.error('unsupported structure array bound', d, key)
        gen.global_variables[(str(d.path), key)]['array'] = (gen.int_array_length(array, d, key),)


def initializer(gen, d, key, node):
    sd, sk, _ = gen.resolve(node.find('VariableType/TypeElement'), d, key)
    fields = next(fields for dd, kk, fields in gen.structure_declarations if (str(dd.path), kk) == (str(sd.path), sk))
    symbol = gen.symbol(d, key)
    bounds = gen.global_variables[(str(d.path), key)].get('array', ())
    assignments = []
    member_loop = False
    for field in fields:
        value = field['value']
        if value is None or value in {'0', '0.0', 'null', 'false'}: continue
        path = symbol + ('[initIndex]' if bounds else '') + '.' + field['symbol']
        sizes = re.findall(r'\[(\d+)\]', field['type'])
        if sizes:
            member_loop = True
            assignments.extend(['initMember = 0;', f'while (initMember < {sizes[0]}) {{',
                                path + '[initMember] = ' + value + ';', 'initMember = initMember + 1;', '}'])
        else: assignments.append(path + ' = ' + value + ';')
    if not assignments: return None
    helper = symbol + '_InitRecord'
    lines = ['void ' + helper + '() {']
    if bounds: lines.append('int initIndex;')
    if member_loop: lines.append('int initMember;')
    if bounds: lines.extend(['initIndex = 0;', f'while (initIndex <= {bounds[0]}) {{'])
    lines.extend(assignments)
    if bounds: lines.extend(['initIndex = initIndex + 1;', '}'])
    gen.emit('\n'.join(lines + ['}']), d, key)
    return helper + '();'


def member_target(gen, d, key, node):
    if (len(node.findall('Variable')) != 1 or len(node.findall('StructMember')) != 1
            or set(c.tag for c in node) - {'ParameterDef', 'Variable', 'StructMember', 'Array', 'Comment', 'ExpressionCode'}):
        gen.error('unsupported structure member reference', d, key)
    vd, vk, variable = gen.resolve(node.find('Variable'), d, key)
    record_type(gen, vd, vk, variable, 'VariableType')
    sd, sk, _ = gen.resolve(variable.find('VariableType/TypeElement'), vd, vk)
    pd, pk, param = gen.resolve(node.find('StructMember'), d, key)
    if len(param.findall('Variable')) != 1 or param.find('StructMember') is not None:
        gen.error('unsupported nested structure reference', pd, pk)
    md, mk, member = gen.resolve(param.find('Variable'), pd, pk)
    field = gen.structure_members.get((str(md.path), mk))
    if not field or field['owner'] != (str(sd.path), sk):
        gen.error('member does not belong to structure', pd, pk)
    return md, mk, member, (pd, pk, param)


def member_expression(gen, d, key, node):
    _, _, _, (pd, pk, param) = member_target(gen, d, key, node)
    base = copy.deepcopy(node)
    base.remove(base.find('StructMember'))
    return gen.expr(d, key, base) + '.' + gen.expr(pd, pk, param)


def valid_labels(gen, d, key, node):
    labels = node.findall('Label')
    if len(labels) > 1: return False
    for label in labels:
        if (label.get('Type') != 'Label' or set(label.attrib) - {'Type', 'Library', 'Id'}
                or not label.get('Id') or len(label) or (label.text or '').strip()): return False
        _, resolved, _ = gen.resolve(label, d, key)
        if resolved[1] != 'Label': return False
    return True


def prelude(gen):
    lines = []
    mappings = []
    for d, key, fields in gen.structure_declarations:
        start = len(lines) + 1
        lines.extend(['struct ' + gen.symbol(d, key) + ' {',
                      *(field['type'] + ' ' + field['symbol'] + ';' for field in fields), '};'])
        mappings.append({'start': start, 'end': len(lines), 'path': str(d.path), 'node': list(key)})
    return lines, mappings
