"""Read-only analysis of local SC2 Components. No project initialization."""
from collections import deque
import hashlib
from pathlib import Path
import xml.etree.ElementTree as ET

from sc2_paths import (load_project_config, project_identity_path, project_data_dir,
                       resolve_configured_path)


def location(root):
    config = load_project_config(root)
    project = config.get("project", {})
    mode = project.get("source_mode", "in_place")
    identity = project_identity_path(root, config)
    source = None
    if mode == "workspace_copy":
        if project.get("source_mod"):
            source = resolve_configured_path(root, project["source_mod"])
    elif mode == "in_place":
        source = identity
    return dict(mode=mode, installed=identity, source=source,
                ready=bool(identity and source and source.is_dir()),
                data=project_data_dir(root, config) if identity else None)


def directory(path):
    if not path or not Path(path).is_dir():
        raise ValueError(f"Components directory unavailable: {path}")
    return Path(path).resolve()


def inventory(root):
    result = {}
    for path in sorted(directory(root).rglob("*")):
        if path.is_file() and not path.is_symlink():
            with path.open("rb") as stream:
                result[path.relative_to(root).as_posix()] = hashlib.file_digest(stream, "sha256").hexdigest()
    return result


def difference(before, after):
    a, b = inventory(directory(before)), inventory(directory(after))
    return [dict(path=k, change="added" if k not in a else "removed" if k not in b else "modified",
                 before=a.get(k), after=b.get(k))
            for k in sorted(a.keys() | b.keys()) if a.get(k) != b.get(k)]


def context(path, mods=None):
    from sc2_migrate import Context
    return Context(directory(path), mods_dir=mods)


def evidence(ctx):
    issues = [*ctx.state["problems"], *ctx.component_issues, *ctx.catalog.diagnostics]
    if ctx.state["loading_order"]["status"] != "confirmed":
        issues.append("component precedence unconfirmed")
    return issues


def origins(defs):
    return [dict(component=d["source_id"], file=d["file"], ordinal=d["ordinal"],
                 parent=d["parent"]) for d in defs]


def conflicts(ctx, limit=20):
    from sc2_migrate_catalog import flatten, semantic_node
    for key, defs in sorted(ctx.catalog.objects.items()):
        if len(defs) < 2:
            continue
        parents = {d["parent"] for d in defs if d["parent"]}

        def declaration(d):
            node = d["node"]
            return node["attributes"], semantic_node(node)

        same = all(declaration(d) == declaration(defs[0]) for d in defs[1:])
        kind = "redirected" if len(parents) > 1 else "same" if same else "changed"
        seen, changed, attributes = {}, set(), {}
        for definition in defs:
            fields = flatten(definition["node"])
            for attr, value in definition["node"]["attributes"].items():
                if attr != "id":
                    path = "@" + attr
                    fields[path] = value
                    attributes[path] = dict(value=value, source=origins([definition])[0])
            for path, value in fields.items():
                if path in seen and seen[path] != value:
                    changed.add(path)
                seen[path] = value
        confirmed = ctx.state["loading_order"]["status"] == "confirmed"
        effective = ctx.catalog.explain_fields(*key) if confirmed else {}
        if confirmed:
            effective.update(attributes)
        paths = sorted(effective, key=lambda k: (k not in changed, k))
        yield dict(id=":".join(key), kind=kind, layers=origins(defs), confirmed=confirmed,
                   assessment="unknown" if not confirmed else "identical" if same else
                   "potential-conflict" if changed or len(parents) > 1 else "incremental",
                   changed_fields=sorted(changed)[:limit], effective={k: effective[k] for k in paths[:limit]},
                   truncated=max(len(paths), len(changed)) > limit)


def closure(ctx, unit, limit):
    from sc2_migrate_links import links
    pending = deque([("Unit", unit)])
    seen = set()
    rows, issues = [], evidence(ctx)
    diagnostics_start = len(ctx.catalog.diagnostics)
    while pending and len(rows) < limit:
        key = pending.popleft()
        if key in seen:
            continue
        seen.add(key)
        defs = ctx.catalog.objects.get(key, [])
        row = dict(id=":".join(key), layers=origins(defs),
                   multiple_layers=len({d["source_id"] for d in defs}) > 1,
                   confirmed=ctx.state["loading_order"]["status"] == "confirmed")
        rows.append(row)
        if not defs:
            issues.append("unresolved: " + row["id"])
            continue
        node = ctx.catalog.effective(*key)
        edges, unknown = links(node, *key)
        issues.extend(unknown)
        fields = ctx.catalog.explain_fields(*key)
        row["edges"] = [dict(edge, provenance=fields.get(edge.get("lookup"), {}).get("source") if row["confirmed"] else None)
                        for edge in edges[:limit]]
        if len(edges) > limit:
            issues.append("edge limit: " + row["id"])
        for edge in row["edges"]:
            family, _, oid = edge["target"].partition(":")
            if family[:1].isupper() and oid:
                pending.append((family, oid))
    issues.extend(ctx.catalog.diagnostics[diagnostics_start:])
    if set(pending) - seen:
        issues.append("node limit")
    return rows, issues


def references(before, after, mapping):
    from sc2_rename import references as verify
    return verify(directory(before), directory(after), mapping)


def doctor(root, scope, target, mods, commands):
    issues = [f"missing tool: {name}" for name in commands if not (root / "tools" / name).is_file()]
    rows = [dict(workspace=root, tools=len(commands))]
    if scope == "workspace":
        return rows, issues
    if not target:
        if scope == "deliverable":
            raise ValueError("deliverable requires --target")
        info = location(root)
        rows.append(info)
        if not info["ready"]:
            return rows, issues + ["source unavailable"]
        target = info["source"]
        mods = mods or info["installed"].parent
    path = directory(target)
    from sc2_dependencies import build_dependency_graph, dependency_state
    graph = build_dependency_graph(path, mods or path.parent)
    issues.extend(dependency_state(graph)["problems"])
    rows.append(dict(target=path, components=len(graph["nodes"]),
                     order=graph["loading_order"]["status"]))
    manifest = path / "ComponentList.SC2Components"
    if not manifest.is_file():
        issues.append("missing ComponentList.SC2Components")
    else:
        declarations = list(ET.parse(manifest).iter("DataComponent"))
        if any(node.get("Type") == "trig" for node in declarations) and not (path / "Triggers").is_file():
            issues.append("missing declared Triggers")
        for node in declarations:
            locale = node.get("Locale")
            if node.get("Type") != "text":
                continue
            if locale and locale.casefold() == "base":
                rows.append(dict(locale=locale, scope="shared", localized_data=(path / "Base.SC2Data/LocalizedData").is_dir()))
                continue
            if locale:
                folder = path / f"{locale}.SC2Data" / "LocalizedData"
                rows.append(dict(locale=locale, localized_data=folder.is_dir()))
                if not folder.is_dir():
                    issues.append(f"missing locale: {locale}")
    triggers = path / "Triggers"
    if triggers.is_file():
        scripts = list(path.rglob("Lib*.galaxy")) + list(path.glob("MapScript.galaxy"))
        if not scripts:
            issues.append("generated script evidence unavailable")
        for script in scripts:
            if script.stat().st_mtime_ns < triggers.stat().st_mtime_ns:
                issues.append(f"possibly stale: {script}")
    return rows, issues


def find_id(target, mods, object_ids, table=None):
    """Scan declarations, including custom GameData registrations, one XML at a time."""
    from sc2_dependencies import build_dependency_graph, dependency_state
    from sc2_migrate import locate
    from sc2_migrate_catalog import family
    from sc2_official import catalog_paths, cache_manifest

    wanted = set(object_ids)
    target = directory(target)
    mods = mods or next((p for p in target.parents if p.name.lower() == "mods"), target.parent)
    graph = build_dependency_graph(target, mods)
    problems = list(dependency_state(graph)["problems"])
    if graph["loading_order"]["status"] != "confirmed":
        problems.append("component precedence unconfirmed")
    rows = []
    for layer, key in enumerate(graph["traversal_order"]):
        root = Path(graph["nodes"][key]["path"])
        try:
            paths = list(catalog_paths(root))
            if cache_manifest(root) is None:
                includes = locate(root, "Base.SC2Data/GameData.xml")
                if includes.is_file():
                    paths.append(includes)
        except (OSError, ValueError) as exc:
            problems.append(f"{root}: {exc}")
            continue
        seen = set()
        for path in paths:
            if path in seen:
                continue
            seen.add(path)
            try:
                if not Path(path).resolve().is_relative_to(root.resolve()):
                    raise ValueError("outside component")
                with path.open("rb") as stream:
                    xml = ET.parse(stream).getroot()
                if xml.tag == "Includes":
                    for entry in xml:
                        if entry.tag != "Catalog" or not entry.get("path"):
                            problems.append(f"unsupported include: {path}")
                        else:
                            paths.append(locate(path.parent, entry.get("path")))
                    continue
                if xml.tag != "Catalog":
                    problems.append(f"unexpected XML root: {path}")
                    continue
                for ordinal, obj in enumerate(xml):
                    object_id = obj.get("id")
                    if object_id not in wanted or not obj.tag.startswith("C"):
                        continue
                    kind = family(obj.tag)
                    if table and kind != table:
                        continue
                    rows.append(dict(id=object_id, family=kind, tag=obj.tag,
                                     parent=obj.get("parent"), layer=layer, component=root,
                                     local=root.resolve() == target, file=str(path.relative_to(root)),
                                     ordinal=ordinal, removed=obj.get("removed") == "1"))
            except (OSError, ValueError, ET.ParseError) as exc:
                problems.append(f"{path}: {exc}")
    return rows, problems
