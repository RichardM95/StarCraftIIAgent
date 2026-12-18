"""Read-only, page-scoped hotkey evidence for SC2 component directories."""
import argparse
from collections import defaultdict
from itertools import combinations
import json
from functools import lru_cache
from pathlib import Path


def hotkey_path(face, fields):
    return fields.get("Hotkey", {}).get("value", "Button/Hotkey/##id##").replace("##id##", face)


def review(unit, key_for, pages=None):
    """Compare different commands only on the same visible page.

    An unresolved submenu may be flattened into its source by an export.
    A project can identify the commands on that page. Never infer ownership
    from the order of XML elements, grid size, key, or button coordinates.
    """
    buttons = unit["buttons"]
    defined = {b["card_id"] for b in buttons if b["card_id"]}
    missing = {b["submenu"] for b in buttons
               if b["type"] == "Submenu" and b["submenu"]} - defined
    owners = {}
    for page, abilities in (pages or {}).items():
        if page not in missing:
            continue  # Explicit layouts take precedence over a recorded override.
        for ability in abilities:
            if ability in owners:
                raise ValueError(f"Ambiguous menu assignment for {ability}")
            owners[ability] = page
    groups = defaultdict(list)
    ambiguous = set()
    for b in buttons:
        if not b["face"] or b["type"] not in ("AbilCmd", "Submenu", "CancelSubmenu"):
            continue
        source = (b["card_index"], b["card_id"])
        if b["type"] == "Submenu" and b["submenu"] in missing and b["submenu"] not in owners.values():
            ambiguous.add(source)
        page = source
        if not b["card_id"] and b.get("ability") in owners:
            page = (None, owners[b["ability"]])
        key = key_for(b["face"])
        if key:
            groups[page, key.casefold()].append(b)
    pairs, unknown = [], []
    for (page, key), entries in groups.items():
        for left, right in combinations(entries, 2):
            if (left["row"], left["column"]) == (right["row"], right["column"]):
                continue  # Same-cell alternatives belong to the slot audit.
            if (left.get("command") or left["face"]) == (right.get("command") or right["face"]):
                continue
            result = dict(page_index=page[0], page_id=page[1], key=key.upper(),
                          faces=[left["face"], right["face"]])
            if page in ambiguous:
                unknown.append(result)
            else:
                pairs.append(result)
    return dict(unit=unit["unit"], missing_layouts=sorted(missing),
                mapped_pages=sorted(set(owners.values())), page_unknown=unknown,
                same_page_candidates=pairs)


def audit(target, units, mods_dir, locale):
    from sc2_command_cards import CatalogSession, audit_component
    report = audit_component(target, units, mods_dir)
    roots = list(map(Path, report["layers"]))
    buttons = CatalogSession(roots, catalogs=("Button",))
    ids = set(buttons.object_ids("Button"))
    keys = {}
    for root in roots:
        file = root / (locale + ".SC2Data") / "LocalizedData" / "GameHotkeys.txt"
        if file.is_file():
            for line in file.read_text(encoding="utf-8-sig").splitlines():
                name, _, value = line.partition("=")
                if name.startswith("Button/Hotkey/"):
                    keys[name] = value.split("///", 1)[0].strip()

    @lru_cache(maxsize=None)
    def lookup(face):
        fields = buttons.inspect("Button", face)["fields"] if face in ids else {}
        return keys.get(hotkey_path(face, fields))

    config = target.with_suffix(".agent") / "docs/design/command-pages.json"
    pages = json.loads(config.read_text(encoding="utf-8-sig")) if config.is_file() else {}
    results = []
    for unit in report["units"]:
        if not unit.get("found") or unit.get("error"):
            results.append(dict(unit=unit["unit"], error=unit.get("error") or "unit_missing"))
        else:
            result = review(unit, lookup, pages.get(unit["unit"]))
            if units or result["same_page_candidates"] or result["missing_layouts"]:
                results.append(result)
    return dict(scope="declared_hotkeys", locale=locale,
                dependencies_complete=report["dependencies_complete"], units=results)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", type=Path)
    parser.add_argument("--mods-dir", type=Path)
    parser.add_argument("--locale", default="zhCN", choices=["zhCN", "enUS"])
    parser.add_argument("--unit", action="append")
    parser.add_argument("--ui-language", choices=["zh-CN", "en", "auto"], default="auto")
    args = parser.parse_args()
    print(json.dumps(audit(args.target.resolve(), args.unit, args.mods_dir, args.locale),
                     ensure_ascii=False, indent=2))
