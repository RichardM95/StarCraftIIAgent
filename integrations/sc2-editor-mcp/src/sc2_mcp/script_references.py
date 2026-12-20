"""Bounded static evidence for dynamic Catalog use, not an execution trace."""
from collections import Counter
import hashlib
import json
from pathlib import Path
import re

from .errors import SC2Error


_STRING = r'"(?:\\.|[^"\\])*"'
_LEX = re.compile(_STRING + r'|//[^\n]*|/\*.*?\*/', re.S)
_CALL = re.compile(r'\b(Catalog(?:FieldValue\w+|Entry\w+|Reference\w+|LinkReplace|FieldExists)|'
                   r'\w*Validator\w*)\s*\(')
_PART = re.compile(_STRING + r'|[(),]')
_CONST = re.compile(r'\bconst\s+(?:string|int|gamelink)\s+(\w+)\s*=\s*([^;]+);')
_ID = re.compile(r'[A-Za-z_]\w*')
_GUI = re.compile(rb'<(?:Value|GameLink|ScriptCode)\b[^>]*>([^<]+)<')
_KIND = re.compile(r'c_gameCatalog(\w+)')


def _arguments(code, start):
    level, args = 0, []
    for part in _PART.finditer(code, start, start + 16384):
        char = part[0]
        if char == "(":
            level += 1
        elif char == ")" and level:
            level -= 1
        elif not level and char in (",", ")"):
            args.append(code[start:part.start()].strip())
            if char == ")":
                return args
            start = part.end()
    return []


def _resolve(expr, constants, depth=0, budget=None):
    if budget is None:
        budget = [128]
    budget[0] -= 1
    if budget[0] < 0:
        return None
    if depth >= 8 or len(expr) > 1024:
        return None
    expr = expr.strip()
    while expr.startswith("(") and expr.endswith(")"):
        expr = expr[1:-1].strip()
    if re.fullmatch(_STRING, expr):
        try:
            return json.loads(expr)
        except ValueError:
            return None
    if expr in constants:
        return _resolve(constants[expr], constants, depth + 1, budget)
    if "+" in expr:
        parts = expr.split("+")
        if len(parts) > 32:
            return None
        pieces = [_resolve(x, constants, depth + 1, budget) for x in parts]
        if None not in pieces and sum(map(len, pieces)) <= 1024:
            return "".join(pieces)
    return None



_HEADER = re.compile(r"(?m)^\s*\w+\s+(\w+)\s*\(([^(){};]*)\)\s*\{")
_PREFIX = re.compile(r'^\s*\(*\s*"([A-Za-z_]\w*)\[')


def _field_root(expr, prefix):
    """Recognize a literal array prefix, including single-assignment local construction."""
    direct = _PREFIX.match(expr)
    if direct:
        return direct[1]
    name = expr.strip("() ")
    if not _ID.fullmatch(name):
        return None
    values = re.findall(r"\b" + re.escape(name) + r"\s*=(?!=)\s*([^;]+);", prefix)
    if not values:
        return None
    roots = set()
    for value in values:
        if value.strip() == '""':
            continue
        match = _PREFIX.match(value)
        if not match:
            return None
        roots.add(match[1])
    return roots.pop() if len(roots) == 1 else None


def _binding(text, position, args):
    headers = [h for h in _HEADER.finditer(text, max(position-65536, 0), position)
               if h[1] not in {"if", "while", "switch", "for"}]
    if not headers:
        return {}, None
    header = headers[-1]
    prefix = text[header.end():position]
    params = [p.split()[-1] for p in header[2].split(",") if p.strip()]
    mapping = {}
    for i, expr in enumerate(args[:3]):
        name = expr.strip("() ")
        if name in params and not re.search(r"\b"+re.escape(name)+r"\s*=(?!=)", prefix):
            mapping[i] = params.index(name)
    binding = dict(function=header[1], arguments=mapping) if mapping else {}
    return binding, _field_root(args[2], prefix) if len(args) >= 3 else None


def _callers(sources, function):
    pattern = re.compile(r'\b' + re.escape(function) + r'\s*\(')
    for path, (text, masked, constants) in sources.items():
        if function not in masked:
            continue
        line, last = 1, 0
        for m in pattern.finditer(masked):
            line += text.count("\n", last, m.start())
            last = m.start()
            args = _arguments(text, m.end())
            if args and re.match(r"^(?:\w+\s+)+\w+$",args[0]):
                continue
            yield path, text, m, args, constants, line


def _follow(row, callers, targets, depth=0):
    """Specialize simple parameter-forwarding wrappers; retain unresolved cases."""
    binding = row.pop("_binding", {})
    if not binding or depth >= 3:
        yield row
        return
    function = binding["function"]
    seen = False
    for path, text, match, args, constants, line in callers(function):
        seen = True
        mapped = {i:args[index] for i,index in binding["arguments"].items() if index < len(args)}
        evidence = dict(row, via=[*row.get("via", []), dict(function=function, file=path,
                                                         line=line)])
        if row["api"].startswith("CatalogReference"):
            literal = _resolve(mapped.get(0,""), constants)
            if literal and literal.count(",") >= 2:
                evidence["catalog"], evidence["object_id"], evidence["field"] = literal.split(",",2)
        else:
            kind = mapped.get(0,"").strip("() ")
            cat = _KIND.fullmatch(constants.get(kind,kind))
            if cat:
                evidence["catalog"] = cat[1]
            for i, key in ((1,"object_id"),(2,"field")):
                if i in mapped:
                    evidence[key] = _resolve(mapped[i], constants)
        kind, entry = evidence["catalog"], evidence["object_id"]
        if kind and kind not in targets:
            continue
        if entry is not None:
            if any(entry in ids for k,ids in targets.items() if not kind or k==kind):
                yield dict(evidence, status="resolved")
            continue
        if mapped:
            params = [mapped.get(i,"") for i in range(3)]
            next_binding, prefix = _binding(text,match.start(),params)
            evidence["_binding"] = next_binding
            if prefix:
                evidence["field_root"] = prefix
        yield from _follow(evidence, callers, targets, depth+1)
    if not seen:
        yield dict(row, wrapper=function, status="no_static_caller")


def galaxy(code, targets, sources=None, path=None):
    """Yield typed and literal evidence with original line positions."""
    def clean(match):
        if match[0].startswith('"'):
            return match[0]
        return ' ' + '\n' * match[0].count('\n')
    text = _LEX.sub(clean, code)
    constants = {}
    for m in _CONST.finditer(text):
        constants[m[1]] = m[2] if m[1] not in constants else ""
    # Mask quoted function names, preserving offsets used for argument extraction.
    masked = re.sub(_STRING, lambda m: " " * len(m[0]), text)
    if sources is not None:
        sources[path] = text, masked, constants
    previous, line = 0, 1
    for m in _CALL.finditer(masked):
        line += text.count("\n", previous, m.start())
        previous = m.start()
        args = _arguments(text, m.end())
        api = m[1]
        if not args:
            yield dict(line=line, api=api, status="unparsed")
            continue
        if re.match(r"^(?:int|string|gamelink|unit|bool|fixed)\s+\w+$", args[0]):
            continue
        write = api.endswith(("Set","Modify","Replace"))
        kind, field, entry = None, None, None
        if api.startswith("CatalogReference"):
            ref = _resolve(args[0], constants)
            prefix = re.match(r'^\s*\(*\s*"(\w+),', args[0])
            if prefix:
                kind = prefix[1]
            if ref and ref.count(",") >= 2:
                kind, entry, field = ref.split(",", 2)
        elif api.startswith("Catalog"):
            if api in ("CatalogEntryCount", "CatalogEntryGet"):
                continue
            offset = int(api == "CatalogLinkReplace")
            if len(args) < 2 + offset:
                yield dict(line=line, api=api, status="unparsed")
                continue
            arg = args[offset].strip("() ")
            tag = _KIND.fullmatch(constants.get(arg, arg).strip())
            kind = tag[1] if tag else None
            entry = _resolve(args[offset+1], constants)
            if api == "CatalogLinkReplace" and len(args) > 3 and (not kind or kind in targets):
                replacement = _resolve(args[3], constants)
                if replacement is None or any(replacement in ids for k, ids in targets.items()
                                              if not kind or k == kind):
                    yield dict(line=line, api=api, catalog=kind, object_id=replacement,
                               access="write", status="resolved" if replacement else "dynamic")
            if len(args) > 2 and api.startswith("CatalogField"):
                field = _resolve(args[2], constants)
        else:
            kind = "Validator"
            entry = next((val for val in (_resolve(x, constants) for x in args)
                          if val in targets["Validator"]), None)
        if kind and kind not in targets:
            continue
        if entry is not None and not any(entry in ids for k, ids in targets.items() if not kind or k == kind):
            continue
        details = {}
        if write and entry is None and api != "CatalogLinkReplace":
            binding, prefix = _binding(text, m.start(), args)
            if prefix:
                details["field_root"] = prefix
            if binding and sources is not None:
                details["_binding"] = binding
        yield dict(line=line, api=api, catalog=kind, object_id=entry, field=field, **details,
                   access="write" if write else "read", status="resolved" if entry else "dynamic")
    for match in re.finditer(_STRING, text):
        literal = match[0][1:-1]
        for kind, ids in targets.items():
            if literal in ids:
                yield dict(line=text.count("\n",0,match.start())+1, status="literal",
                           catalog=kind, object_id=literal)


def scan(ctx, targets):
    counts, links, sources = Counter(), [], {}
    for file, digest in ctx["fingerprints"].items():
        path = Path(file)
        galaxy_file = path.suffix.lower() == ".galaxy"
        if not galaxy_file and path.name.lower() != "triggers" and path.suffix.lower() != ".sc2lib":
            continue
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != digest:
            raise SC2Error("source_context_stale", "脚本来源已变化", path=file)
        counts["galaxy" if galaxy_file else "gui"] += 1
        if galaxy_file:
            rows = galaxy(raw.decode("utf-8-sig"), targets, sources, file)
        else:
            rows = gui(raw, targets)
        for row in rows:
            links.append(dict(file=file, sha256=digest, **row))
    # A wrapper may appear in many branches. Scan its callers once per snapshot.
    from functools import lru_cache

    @lru_cache(maxsize=128)
    def callers(function):
        return tuple(_callers(sources, function))

    links = [hit for row in links for hit in _follow(row, callers, targets)]
    return dict(files=dict(counts), references=links, runtime_verified=False,
                status_counts=dict(Counter(r["status"] for r in links)),
                limitations=["runtime-generated IDs and indirect dispatch are not proven",
                             "parameter forwarding bounded to three call levels"],
                scope="bound Galaxy and GUI literals, Catalog calls and constant expressions")


def gui(raw, targets):
    import html
    ids = set().union(*targets.values())
    for m in _GUI.finditer(raw):
        value = html.unescape(m[1].decode("utf-8")).strip()
        if value in ids:
            for kind, names in targets.items():
                if value in names:
                    yield dict(line=raw.count(b"\n",0,m.start())+1, status="gui_literal",
                               catalog=kind, object_id=value)
        elif raw.startswith(b"<ScriptCode", m.start()) and ("Catalog" in value or "Validator" in value):
            for hit in galaxy(value, targets):
                hit["line"] += raw.count(b"\n",0,m.start())
                yield hit


def mechanism_inputs(state, ctx, root, ability, proposed):
    """Cache parsed inputs only. Recompute references and verify sources on every call."""
    from .graph_reuse import _load, _save
    import sc2_mechanism
    import sc2_scenarios
    import sc2_numeric
    version = hashlib.sha256()
    for path in (__file__, sc2_mechanism.__file__, sc2_scenarios.__file__, sc2_numeric.__file__):
        version.update(Path(path).read_bytes())
    identity = [version.hexdigest(), ctx["source_context_id"], str(root), ability, str(proposed)]
    key = hashlib.sha256(json.dumps([str(root), ability]).encode()).hexdigest()
    path = state / "sc2graph" / "mechanisms" / (key + ".cache")
    cached = _load(path)
    if cached.get("identity") == identity and isinstance(cached.get("result"), dict):
        return cached["result"]
    result = sc2_mechanism.inspect_range(root, ability, proposed)
    names = {key for row in result["change_plan"]["validator_review"] for key in row["upstream"]}
    targets = {"Validator": names, "Abil": {ability}, "Effect": {result["search"]}}
    # Changing only the proposed value cannot change the set of script targets.
    target_ids = {kind: sorted(ids) for kind, ids in targets.items()}
    if (cached.get("identity", [])[:-1] == identity[:-1] and cached.get("targets") == target_ids
            and "script_evidence" in cached.get("result", {})):
        result["script_evidence"] = cached["result"]["script_evidence"]
    else:
        result["script_evidence"] = scan(ctx, targets)
    if all(ctx["fingerprints"].get(str(root / name)) == digest
           for name, digest in result["source_hashes"].items()):
        _save(path, dict(identity=identity, result=result, targets=target_ids))
    return result
