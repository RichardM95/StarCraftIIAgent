"""Lexer for the editor's template language, separate from Galaxy expressions.

Macro arguments may contain nested macros and quoted delimiters. Never expand
inside Galaxy strings or comments, and never evaluate source as Python.
"""
import re
import json

from .errors import SC2Error

_LITERAL = re.compile(r'"(?:\\.|[^"\\])*"|/\*[\s\S]*?\*/|//[^\r\n]*')


def _arguments(source, start):
    args = []
    depth = 1
    begin = position = start
    while position < len(source):
        literal = _LITERAL.match(source, position)
        if literal:
            position = literal.end()
            continue
        char = source[position]
        if char == '(':
            depth += 1
        elif char == ')':
            depth -= 1
            if not depth:
                args.append(source[begin:position])
                return args, position + 1
        elif char == ',' and depth == 1:
            args.append(source[begin:position])
            begin = position + 1
        position += 1
    raise SC2Error('trigger_template_invalid', 'unterminated template macro', offset=start)


_MACRO = re.compile(r'#([A-Z]+)\b')
_SPECIAL = re.compile(r'["/#]')


def expand(source, render):
    if '#' not in source:
        return source
    result = []
    position = 0
    while position < len(source):
        literal = _LITERAL.match(source, position)
        if literal:
            result.append(literal.group())
            position = literal.end()
            continue
        macro = _MACRO.match(source, position)
        if macro:
            position = macro.end()
            args = []
            if position < len(source) and source[position] == '(':
                args, position = _arguments(source, position + 1)
            result.append(render(macro[1], args))
        else:
            special = _SPECIAL.search(source, position + 1)
            end = special.start() if special else len(source)
            result.append(source[position:end])
            position = end
    return ''.join(result)


def expression(source, values):
    """Substitute GUI ExpressionCode names as parenthesized expressions."""
    def substitute(match):
        key = match[1]
        if key not in values:
            raise SC2Error('trigger_expression_invalid', 'unknown expression placeholder', placeholder=key)
        return '(' + values[key] + ')'
    masked = _LITERAL.sub('', source)
    if any(c in masked for c in ';{}#'):
        raise SC2Error('trigger_expression_invalid', 'statement in GUI expression')
    result = []
    position = 0
    while position < len(source):
        literal = _LITERAL.match(source, position)
        if literal:
            result.append(literal.group())
            position = literal.end()
            continue
        token = re.match(r'~([^~]+)~', source[position:])
        if token:
            result.append(substitute(token))
            position += token.end()
        else:
            result.append(source[position])
            position += 1
    return '(' + ''.join(result) + ')'


def string_expression(source, values):
    """GUI string expressions contain literal text, unlike numeric expressions."""
    parts = []
    position = 0
    for token in re.finditer(r'~([^~]+)~', source):
        if token[1] not in values:
            raise SC2Error('trigger_expression_invalid', 'unknown expression placeholder', placeholder=token[1])
        if token.start() > position:
            parts.append(json.dumps(source[position:token.start()], ensure_ascii=False))
        parts.append('(' + values[token[1]] + ')')
        position = token.end()
    if position < len(source) or not parts:
        parts.append(json.dumps(source[position:], ensure_ascii=False))
    return '(' + ' + '.join(parts) + ')' if len(parts) > 1 else parts[0]


def value_type(g, document, key, node):
    """Resolve GUI value types without inferring them from emitted source text."""
    from sc2_triggers import ref_key
    for tag in ('ValueType', 'ExpressionType'):
        child = node.find(tag)
        if child is not None:
            typ = child.get('Type')
            if typ and typ != 'preset':
                return g.mapping().aliases.get(typ, typ)
    for tag, container in [('Variable', 'VariableType'), ('Parameter', 'ParameterType'),
                           ('FunctionCall', 'ReturnType')]:
        ref = node.find(tag)
        if ref is None:
            continue
        dd, kk, ee = g.resolve(ref, document, key)
        if tag == 'FunctionCall':
            dd, kk, ee = g.resolve(ee.find('FunctionDef'), dd, kk)
        return g.mapping().type(ee, dd, kk, container)
    for tag in ('Preset', 'ValuePreset', 'ValueElement'):
        ref = node.find(tag)
        if ref is None:
            continue
        dd, kk, ee = g.resolve(ref, document, key)
        groups = [v for pk, v in dd.elements.items() if pk[1] == 'Preset'
                  and (pk == kk or any(ref_key(r, pk) == kk for r in v.findall('Item')))]
        if len(groups) == 1 and groups[0].find('BaseType') is not None:
            typ = groups[0].find('BaseType').get('Value')
            return g.mapping().aliases.get(typ, typ)
    g.error('template parameter type cannot be resolved', document, key)


def contains_continue(g, document, key, call, seen=None):
    """Find lexical continue calls without following function definitions."""
    seen = set() if seen is None else seen
    identity = (str(document.path), key)
    if identity in seen or call.find('Disabled') is not None:
        return False
    seen.add(identity)
    _, target, _ = g.resolve(call.find('FunctionDef'), document, key)
    if target == ('Ntve', 'FunctionDef', '268BBACB'):
        return True
    return any(contains_continue(g, *g.resolve(ref, document, key), seen)
               for ref in call.findall('FunctionCall') if ref.get('Type') != 'Comment')


def render_call(g, document, key, call, definition_doc, definition_key, definition, statement):
    """Expand source-bound templates with lexical automatic-variable scopes."""
    from sc2_triggers import ref_key
    allowed = {'Identifier', 'Label', 'Parameter', 'ReturnType', 'SubFunctionType', 'ScriptCode',
               'FlagAction', 'FlagCall', 'FlagCondition', 'FlagOperator', 'FlagSubFunctions',
               'FlagHidden', 'FlagAllowBreak', 'Comment', 'Deprecated', 'Internal', 'FlagInternal'}
    if {c.tag for c in definition} - allowed:
        g.error('unsupported template fields', definition_doc, definition_key)
    if not statement and definition.find('FlagSubFunctions') is not None and definition.find('FlagAction') is not None:
        g.error('control-flow template used as expression', document, key)
    source = definition.findtext('ScriptCode') or ''
    if not source and definition_key == ('Ntve', 'FunctionDef', 'C0083258'):
        roles = definition.findall('SubFunctionType')
        if len(roles) != 1:
            g.error('ambiguous multiple-branch role', definition_doc, definition_key)
        dd, kk, node = g.resolve(roles[0], definition_doc, definition_key)
        source = '#SUBFUNCS(' + (node.findtext('Identifier') or '') + ')'
    if not source.strip() or '#' not in source:
        g.error('unsupported expression template', definition_doc, definition_key)
    params = {}
    declared = {}
    for ref in definition.findall('Parameter'):
        if ref.get('Type') == 'Comment':
            continue
        dd, kk, node = g.resolve(ref, definition_doc, definition_key)
        name = node.findtext('Identifier')
        if not name or name in params:
            g.error('ambiguous template parameter', definition_doc, definition_key)
        params[name] = []
        declared[kk] = (name, dd, node)
    for ref in call.findall('Parameter'):
        dd, kk, node = g.resolve(ref, document, key)
        pd = node.find('ParameterDef')
        pk = ref_key(pd, kk) if pd is not None else None
        if pk not in declared:
            g.error('foreign template argument', document, key)
        name, _, param = declared[pk]
        if params[name] and param.find('ParamFlagMultiple') is None:
            g.error('duplicate argument', document, key)
        params[name].append((dd, kk, node))
    for pk, (name, dd, param) in declared.items():
        if not params[name] and param.find('ParamFlagMultiple') is None:
            g.error('missing explicit template argument', document, key)
    groups = {}
    role_keys = {}
    for ref in definition.findall('SubFunctionType'):
        dd, kk, node = g.resolve(ref, definition_doc, definition_key)
        name = node.findtext('Identifier')
        groups[name] = []
        role_keys[kk] = (name, node.find('Condition') is None)
    for ref in call.findall('FunctionCall'):
        dd, kk, node = g.resolve(ref, document, key)
        if kk[1] == 'Comment' or node.find('Disabled') is not None:
            continue
        role = node.find('SubFunctionType')
        rk = ref_key(role, kk) if role is not None else None
        if rk not in role_keys:
            g.error('unknown template subfunction role', document, key)
        name, action = role_keys[rk]
        groups[name].append((dd, kk, node, action))
    frame = {'name': definition.findtext('Identifier'), 'autos': {},
             'position': getattr(g, 'template_child_position', 0)}
    frames = g.template_frames
    parent = frames[-1] if frames else None
    frames.append(frame)
    old_depth = getattr(g, 'loop_depth', 0)
    is_loop = bool(re.search(r'\b(?:for|while)\s*\(', _LITERAL.sub('', source)))
    if is_loop:
        g.loop_depth = old_depth + 1
    values = {}

    def arguments(name):
        if name not in params:
            g.error('unknown template parameter', definition_doc, definition_key)
        if name not in values:
            values[name] = [g.expr(dd, kk, node) for dd, kk, node in params[name]]
        return values[name]

    def automatic(name, typ=None, scope=None):
        owner = frame
        if scope == 'parent':
            owner = parent
        elif scope and scope.startswith('ancestor:'):
            owner = next((f for f in reversed(frames[:-1]) if f['name'] == scope[9:]), None)
        if owner is None or (scope and name not in owner['autos']):
            g.error('automatic variable scope is unavailable', document, key)
        if name not in owner['autos']:
            if not g.template_locals:
                g.error('template automatic variable requires a function scope', document, key)
            typ = typ or 'int'
            if not re.fullmatch(r'[a-z]+', typ) or typ in {'any', 'anycompare', 'anynumeric', 'sameasparent'}:
                g.error('automatic variable type is unresolved', document, key)
            name_symbol = 'autoTemplate_' + key[2] + '_' + name
            g.template_locals[-1][name_symbol] = typ
            owner['autos'][name] = (name_symbol, typ)
        elif typ and owner['autos'][name][1] != typ:
            g.error('automatic variable type conflict', document, key)
        return owner['autos'][name][0]

    def separator(raw):
        text = expand(raw, render)
        return ''.join(json.loads(m[0]) if m[0].startswith('"') else m[0].strip()
                       for m in re.finditer(r'"(?:\\.|[^"\\])*"|[^\"]+', text))

    def render(macro, args):
        first = args[0].strip() if args else ''
        if macro == 'PARAM' and len(args) in {1, 2}:
            result = arguments(first)
            if len(args) == 1 and len(result) != 1:
                g.error('multiple argument requires template separator', document, key)
            return (separator(args[1]) if len(args) == 2 else '').join(result)
        if macro == 'AUTOVAR' and len(args) in {1, 2}:
            other = args[1].strip() if len(args) == 2 else None
            scoped = other == 'parent' or bool(other and other.startswith('ancestor:'))
            return automatic(first, None if scoped else other, other if scoped else None)
        if macro == 'INITAUTOVAR' and len(args) == 2:
            name = args[1].strip()
            vals = arguments(name)
            if len(vals) != 1:
                g.error('automatic initializer requires one value', document, key)
            typ = value_type(g, *params[name][0])
            return automatic(first, typ) + ' = ' + vals[0] + ';'
        if macro == 'SUBFUNCS' and len(args) in {1, 2}:
            if first not in groups:
                g.error('unknown template subfunction', definition_doc, definition_key)
            result = []
            previous = getattr(g, 'template_child_position', 0)
            try:
                for index, (dd, kk, node, action) in enumerate(groups[first]):
                    g.template_child_position = index
                    result.append(g.call(dd, kk, node, action))
            finally:
                g.template_child_position = previous
            if len(args) == 1:
                return '\n'.join(result)
            sep = separator(args[1])
            return sep.join(result) if result else ('false' if '||' in sep else 'true')
        if macro == 'IFHAVESUBFUNCS' and len(args) == 2:
            if first not in groups:
                g.error('unknown template subfunction', definition_doc, definition_key)
            return expand(args[1], render) if groups[first] else ''
        if macro == 'IFSUBFUNC' and len(args) == 2 and first == 'notfirst':
            if parent is None:
                g.error('subfunction template requires a parent', document, key)
            return expand(args[1], render) if frame['position'] else ''
        if macro == 'DEFRETURN' and not args:
            return 'true' if getattr(g, 'trigger_callback_scope', False) else ''
        if macro == 'PRESETIDENT' and len(args) == 1:
            if first not in params or len(params[first]) != 1:
                g.error('preset identifier requires one value', document, key)
            dd, kk, node = params[first][0]
            ref = node.find('Preset')
            if ref is None:
                ref = node.find('ValuePreset')
            if ref is None:
                g.error('preset identifier requires a preset', document, key)
            _, _, preset = g.resolve(ref, dd, kk)
            ident = preset.findtext('Identifier')
            if not ident:
                g.error('preset identifier is absent', document, key)
            return json.dumps(ident)
        if macro in {'SMARTBREAK', 'SMARTCONTINUE'} and not args:
            if not g.loop_depth:
                g.error('loop control requires an enclosing loop', document, key)
            if macro == 'SMARTCONTINUE' and not any(f.get('loop') for f in frames):
                g.error('continue requires a template loop', document, key)
            return 'break;' if macro == 'SMARTBREAK' else 'continue;'
        g.error('unsupported template macro: ' + macro, definition_doc, definition_key)

    frame['loop'] = is_loop
    try:
        output = expand(source, render).strip()
        if statement and definition.find('FlagSubFunctions') is None and not output.endswith((';', '}')):
            output += ';'
        return output
    finally:
        g.loop_depth = old_depth
        frames.pop()
