"""Include closure and binding evidence over the pinned compiler's own tokens."""
from galaxy_script_compiler.lexer import GalaxyLexer, TOK_EOF, TOK_NEW_IDENT, TOK_STRING_LIT


def scan(name, text, *, includes_only=False):
    lexer = GalaxyLexer(lambda word, *_: (TOK_NEW_IDENT, word), lambda *_: None)
    lexer.push_source(name, text)
    # Keep the exact lexer for comments, escapes and line/column semantics.
    # Only the include pass can stop after the final possible directive and
    # its argument. Use scanner offsets, not positions in the original text.
    if includes_only:
        buffer = lexer.current
        last = buffer.text.rfind("include")
        if last < 0:
            return
    while True:
        token = lexer.next_token()
        if token.kind == TOK_EOF:
            return
        yield token
        if includes_only and token.text != "include" and buffer.pos > last:
            return


def _includes(tokens):
    previous = None
    for token in tokens:
        if previous is not None and token.kind == TOK_STRING_LIT:
            yield previous, token
        previous = token if token.text == "include" else None


def index(files, entry, symbols):
    names = {p.lower(): p for p in files}
    visited, active, issues, documents = set(), [], [], {}

    def visit(path):
        visited.add(path)
        active.append(path)
        if symbols:
            tokens = documents[path] = list(scan(path, files[path]))
        else:
            tokens = scan(path, files[path], includes_only=True) if "include" in files[path] else ()
        for t, arg in _includes(tokens):
            key = arg.value.replace("\\", "/").lower().removesuffix(".galaxy") + ".galaxy"
            child = names.get(key)
            if child in active:
                chain = active[active.index(child):] + [child]
                issues.append(dict(file=path, line=t.line, column=t.col, code="include_cycle",
                                   severity="error", message="include cycle: " + " -> ".join(chain)))
            elif child and child not in visited:
                visit(child)
        active.pop()

    visit(entry)
    return issues, bind(documents) if symbols else [], visited


def bind(documents):
    """Resolve after collecting declarations so forward prototypes share the body key."""
    public, private, fields, pending = {}, {}, {}, []
    for path, tokens in documents.items():
        local = {}
        owner = struct = None
        depth = 0
        start = 0
        words = [t.text for t in tokens] + ["", ""]
        pairs, stack = {}, []
        for i, word in enumerate(words):
            if word in ("(", "[", "{"):
                stack.append(i)
            elif word in (")", "]", "}") and stack:
                j = stack.pop()
                pairs[j] = i
                pairs[i] = j
        for i, t in enumerate(tokens):
            name, after = words[i:i+2]
            prev = words[i-1]
            if name == "include" and i+1 < len(tokens) and tokens[i+1].kind == TOK_STRING_LIT:
                pending.append((t, "include", None, None, tokens[i+1].value))
                start = i+2
            if name == "{":
                depth += 1
                start = i+1
            elif name == "}":
                depth -= 1
                start = i+1
                if depth == 0:
                    owner = struct = None
                    local = {}
            elif name == ";":
                start = i+1
                if not depth:
                    owner = None
                    local = {}
            if t.kind != TOK_NEW_IDENT:
                continue
            # Types can be arrays, references, user types or primitive keywords.
            type_index = i-1
            while type_index > 0 and words[type_index] == "]":
                type_index = pairs.get(type_index, type_index)-1
            typ = words[type_index]
            decl = (prev == "struct" or
                    ((typ.isidentifier() and typ not in ("return","break","continue","else","include"))
                     or typ == ">" and "<" in words[start:i]) and
                    after in ("(", "=", ";", ",", ")", "[", "{"))
            target = None
            if decl:
                role = "definition"
                function = after == "("
                kind = 2 if function else 3 if owner and not depth else 1
                target = (path+"#"+str(t.line)+":"+str(t.col), path, t.line, t.col, kind, typ, name)
                if prev == "struct":
                    struct = name
                    public[name] = target
                elif struct:
                    fields[struct, name] = target
                elif owner and not function:
                    local[name] = target
                else:
                    table, key = (private, (path, name)) if "static" in words[start:i] else (public, name)
                    if function:
                        owner = target
                        if words[pairs.get(i+1, i)+1] == "{":
                            table[key] = target
                    table.setdefault(key, target)
            else:
                role = ("call" if after == "(" else "write" if after == "=" else
                        "read_write" if after in ("+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=", "<<=", ">>=")
                        else "read")
                if prev == ".":
                    base = words[i-2]
                    obj = local.get(base) or private.get((path, base)) or public.get(base)
                    target = fields.get((obj[5], name)) if obj else None
                    if not target:
                        role = "member_" + role
                else:
                    target = local.get(name)
            pending.append((t, role, owner, target, name))
    rows = []
    for t, role, owner, target, name in pending:
        if role.startswith("member_"):
            role = role[7:]
        elif role != "include" and not target:
            target = private.get((t.file, name)) or public.get(name)
        rows.append([name, role, owner[0] if owner else None, target[0] if target else None,
                     t.file, t.line, t.col, owner[6] if owner else None,
                     *(target[1:5] if target else (None,)*4)])
    return rows
