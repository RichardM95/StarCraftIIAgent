"""Check declared UI resources in a packaged map and its active dependencies."""
from __future__ import annotations

from pathlib import Path
import re

from .assets import _relative
from .catalog import CatalogSession, _case_path
from .errors import SC2Error
from .source_context import _hash_file, _read_casc_batch, assert_source_context_current
from .storage import digest


def validate_requirements(requirements):
    if requirements is None:
        return None
    if not isinstance(requirements, dict) or requirements.keys() - {"buttons", "icons", "layouts"}:
        raise SC2Error("invalid_ui_requirements", "Expected UI requirements with buttons, icons and layouts.")
    buttons = requirements.get("buttons", {})
    if not isinstance(buttons, dict) or len(buttons) > 100:
        raise SC2Error("invalid_ui_requirements", "buttons must map up to 100 Catalog IDs to expected icon paths.")
    normalized = {"buttons": {}}
    for identifier, path in buttons.items():
        if not isinstance(identifier, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", identifier):
            raise SC2Error("invalid_ui_requirements", "Invalid button Catalog ID.", button=identifier)
        normalized["buttons"][identifier] = _relative(path)
    for group in ("icons", "layouts"):
        paths = requirements.get(group, [])
        if not isinstance(paths, list) or len(paths) > 100:
            raise SC2Error("invalid_ui_requirements", f"{group} must be a list of up to 100 resource paths.")
        normalized[group] = list(dict.fromkeys(_relative(path) for path in paths))
    if any(Path(path).suffix.casefold() != ".sc2layout" for path in normalized["layouts"]):
        raise SC2Error("invalid_ui_requirements", "layouts must name .SC2Layout members.")
    return normalized


def _candidates(path, locale):
    first = path.split("/", 1)[0].casefold()
    if first.endswith((".sc2data", ".sc2assets")):
        return [path]
    scopes = (f"{locale}.SC2Data", f"{locale}.SC2Assets", "Base.SC2Data", "Base.SC2Assets")
    return [path, *(f"{prefix}/{path}" for prefix in scopes)]


def _resolve_assets(paths, layers, context, component_path):
    resolved = {}
    for layer in reversed(layers):
        pending = {key: _candidates(path, context["locale"]) for key, path in paths.items()
                   if key not in resolved}
        if not pending:
            break
        component = layer["path"]
        if layer["source_kind"] in {"casc", "official_cache"}:
            build = context.get("build")
            if not build:
                raise SC2Error("offline_ui_dependency_unresolved", "No verified CASC build for UI dependency.",
                               component=component)
            names = {name.casefold(): name for candidates in pending.values() for name in candidates}
            matches = _read_casc_batch(Path(build["installation"]), layer["name"], list(names.values()),
                                       Path(context["cache_root"]), build)
            members = {key: (name, digest(data)) for key, (name, data) in matches.items()}
        else:
            root = component_path(Path(component))
            members = {}
            for candidates in pending.values():
                for name in candidates:
                    key = name.casefold()
                    if key in members:
                        continue
                    found = _case_path(root, name)
                    if found and found.is_file():
                        members[key] = (found.relative_to(root).as_posix(), digest(found.read_bytes()))
        for key, candidates in pending.items():
            found = [members[name.casefold()] for name in candidates if name.casefold() in members]
            if len(found) == 1:
                name, sha256 = found[0]
                resolved[key] = {"status": "found", "component": component, "member": name, "sha256": sha256}
            elif found:
                resolved[key] = {"status": "ambiguous", "component": component,
                                 "members": [name for name, _ in found]}
    return resolved


def check_package(package, context, requirements):
    from . import agent_bridge  # Exposes the workspace's shared MPQ member reader.
    from sc2_components import component_path, component_session, verify_archives

    @component_session
    def check():
        graph = context.get("dependency_report", {})
        if not context.get("complete") or not graph.get("complete"):
            raise SC2Error("offline_ui_dependency_unresolved", "UI preflight requires verified active dependencies.",
                           missing=graph.get("missing", []), incomplete=graph.get("incomplete", []),
                           warnings=graph.get("warnings", []))
        assert_source_context_current(context)
        archive = Path(package["archive"])
        nodes = {node["path"]: node for node in graph["nodes"]}
        layers = [nodes[key] for key in graph["load_order"] if key != context["root"]]
        roots = [Path(layer["materialized_root"]) for layer in layers]
        roots.append(component_path(archive))
        paths = {path.casefold(): path for path in [*requirements["icons"], *requirements["layouts"],
                                                    *requirements["buttons"].values()]}
        layers.append({"path": str(archive), "source_kind": "mpq"})
        buttons = []
        if requirements["buttons"]:
            catalog = CatalogSession(roots, catalogs=("Button",))
            ids = set(catalog.object_ids("Button"))
            for identifier, expected in requirements["buttons"].items():
                row = {"button": identifier, "expected_icon": expected}
                if identifier not in ids:
                    buttons.append({**row, "status": "missing_button"})
                    continue
                obj = catalog.inspect("Button", identifier)
                icon = obj["fields"].get("Icon", {})
                actual = icon.get("value", "").replace("##id##", identifier).replace("\\", "/")
                inherited_unknown = any(item["code"] == "missing_catalog_parent" for item in obj["warnings"])
                status = "matched" if actual.casefold() == expected.casefold() else "icon_mismatch"
                if not actual and inherited_unknown:
                    status = "unresolved_button_icon"
                source = icon.get("source")
                if source:
                    layer = layers[source["layer"]]
                    row["source"] = {"component": layer["path"], "catalog": source["file"],
                                     "object_id": source["object_id"]}
                buttons.append({**row, "actual_icon": actual or None, "status": status})

        found = _resolve_assets(paths, layers, context, component_path)
        resources = [{"path": path, **found.get(key, {"status": "missing"})} for key, path in paths.items()]
        verify_archives()
        if _hash_file(archive) != package["archive_sha256"]:
            raise SC2Error("offline_ui_archive_changed", "Packaged map changed during UI preflight.")
        passed = (all(row["status"] == "matched" for row in buttons)
                  and all(row["status"] == "found" for row in resources))
        report = {"verdict": "passed" if passed else "failed", "archive": str(archive),
                  "archive_sha256": package["archive_sha256"], "buttons": buttons, "resources": resources}
        if not passed:
            raise SC2Error("offline_ui_resources_failed", "Packaged UI resource checks failed.", report=report)
        return report

    try:
        return check()
    except (OSError, ValueError) as exc:
        raise SC2Error("offline_ui_resource_read_failed", "Could not read packaged UI resources.", reason=str(exc)) from exc
