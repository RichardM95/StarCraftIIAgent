"""Search local references, decode originals and compare icons at UI scale."""
import argparse
import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def search(group=None, category=None, query=""):
    index = ROOT / "references/icon-library/inventory.json"
    for row in json.loads(index.read_text(encoding="utf-8"))["records"]:
        if group and row["source_group"].casefold() != group.casefold():
            continue
        if category and row["category"].casefold() != category.casefold():
            continue
        if query.casefold() in (row["id"] + " " + row["filename"]).casefold():
            yield row


def resolve(items):
    records = {r["id"].casefold(): r for r in search()}
    for item in items:
        row = records.get(item.casefold())
        if row:
            path = ROOT / row["relative_path"]
            if hashlib.sha256(path.read_bytes()).hexdigest() != row["sha256"]:
                raise ValueError(f"inventory hash mismatch: {item}")
            yield row["id"], path
        else:
            yield Path(item).stem, Path(item)


def read_icon(path):
    from PIL import Image
    with Image.open(path) as source:
        return source.convert("RGBA")


def compare(items, size, blind):
    from PIL import Image, ImageDraw, ImageFont
    icons = [(label, read_icon(path)) for label, path in resolve(items)]
    native = max(max(im.size) for _, im in icons)
    if not 1 <= size <= 512 or native > 512:
        raise ValueError("Use decoded target-sized icons (up to 512 px), not masters")
    col = max(196, native + 24, size + 24)
    zoom = max(1, (col - 20) // native)
    rows = [("1:1", native, None), (f"{size} px", size, "#171b23"),
            (f"{size} px", size, "#d1d4da"), (f"{zoom}x", native * zoom, None)]
    board = Image.new("RGB", (82 + col * len(icons), 50 + sum(h + 20 for _, h, _ in rows)), "#252932")
    draw = ImageDraw.Draw(board)
    font = ImageFont.load_default(size=15)
    for i, (label, _) in enumerate(icons):
        title = str(i + 1) if blind else label
        draw.text((82 + col * (i + 0.5), 24), title, font=font, anchor="mm")
    y = 50
    for name, height, bg in rows:
        if bg:
            draw.rectangle((82, y, board.width, y + height + 19), fill=bg)
        draw.text((41, y + height // 2 + 10), name, font=font, anchor="mm")
        for i, (_, im) in enumerate(icons):
            if bg:
                tile = im.copy()
                tile.thumbnail((size, size), Image.Resampling.LANCZOS)
                if max(im.size) < size:
                    tile = im.resize(tuple(round(v * size / max(im.size)) for v in im.size), Image.Resampling.LANCZOS)
            else:
                factor = height // native
                tile = im.resize((im.width * factor, im.height * factor), Image.Resampling.NEAREST)
            board.paste(tile, (82 + i * col + (col - tile.width) // 2, y + 10 + (height - tile.height) // 2), tile)
        y += height + 20
    return board


def fingerprint(image):
    """Compare decoded RGBA, including dimensions, across file formats."""
    digest = hashlib.sha256(str(image.size).encode("ascii"))
    digest.update(image.tobytes())
    return digest.hexdigest()


def shortlist(output, groups=(), categories=(), races=(), queries=(), items=(),
              limit=12, history=None):
    """One row per pool. Explicit project files are curated, not filename-filtered."""
    from PIL import Image, ImageDraw, ImageFont, ImageOps

    if not 1 <= limit <= 48:
        raise ValueError("limit must be 1..48")
    decisions = {}
    notes = []
    if history:
        for entry in json.loads(history.read_text(encoding="utf-8-sig")):
            if entry["status"] not in ("approved", "rejected"):
                continue
            for sig in entry["fingerprints"]:
                decisions[sig] = entry["status"]
            notes.append({k: entry[k] for k in ("id", "status", "reason")})

    pools = []
    if items:
        pools.append(("Local", list(items)))
    cats = {c.casefold() for c in categories}
    for group in dict.fromkeys(g.casefold() for g in groups or (() if items else ["all"])):
        matches = []
        for row in search(None if group == "all" else group):
            name = row["filename"].casefold()
            if cats and row["category"].casefold() not in cats:
                continue
            if races and not any(race.casefold() in re.split(r"[^a-z]+", name) for race in races):
                continue
            if queries and not any(q.casefold() in (row["id"].casefold() + " " + name) for q in queries):
                continue
            matches.append(row["id"])
        pools.append((group, matches))

    seen, selected = set(), []
    for group, candidates in pools:
        batch = []
        for label, path in resolve(candidates):
            image = read_icon(path)
            sig = fingerprint(image)
            if sig in seen or decisions.get(sig) == "rejected":
                continue
            seen.add(sig)
            batch.append(dict(group=group, label=label, path=str(path.resolve()),
                              fingerprint=sig, approved=decisions.get(sig) == "approved"))
            if not history and len(batch) == limit:
                break
        batch.sort(key=lambda entry: not entry["approved"])
        selected.append((group, batch[:limit]))
    if not any(batch for _, batch in selected):
        raise ValueError("no candidates; broaden the filters or check decisions")
    cols = min(12, max(len(batch) for _, batch in selected))
    lines = sum(max(1, (len(batch)+cols-1)//cols) for _, batch in selected)
    board = Image.new("RGB", (105+cols*102, lines*114), "#161c28")
    draw = ImageDraw.Draw(board)
    font = ImageFont.load_default(size=13)
    entries = []
    y = 0
    for group, batch in selected:
        draw.text((6, y+42), group, font=font)
        if not batch:
            draw.text((108, y+42), "0", font=font)
        for i, entry in enumerate(batch):
            x = 105 + (i % cols)*102
            top = y + (i // cols)*114
            tile = ImageOps.contain(read_icon(entry["path"]), (76, 76), Image.Resampling.LANCZOS)
            board.paste(tile, (x+(102-tile.width)//2, top+6+(76-tile.height)//2), tile)
            entry["number"] = len(entries)+1
            entries.append(entry)
            label = str(entry["number"]) if group == "Local" else entry["label"]
            draw.text((x+51, top+96), label, anchor="mm", font=font,
                      fill="#79f9c4" if entry["approved"] else "#dde4f7")
        y += max(1, (len(batch)+cols-1)//cols)*114
    output.mkdir()
    board.save(output / "shortlist.png")
    (output / "sources.json").write_text(json.dumps(
        dict(items=entries, decisions=notes), ensure_ascii=False, indent=2), encoding="utf8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    find = commands.add_parser("search")
    find.add_argument("--group")
    find.add_argument("--category")
    find.add_argument("--query", default="")
    find.add_argument("--limit", type=int, default=12)
    sheet = commands.add_parser("shortlist", help="screen local images and inventory groups")
    for option in ("group", "category", "race", "query", "item"):
        sheet.add_argument("--" + option, action="append", default=[])
    sheet.add_argument("--history", type=Path, help="project decisions.json for this subject")
    sheet.add_argument("--output", type=Path, required=True)
    sheet.add_argument("--limit", type=int, default=12, help="per pool, after deduplication")
    for mode in ("prepare", "compare"):
        cmd = commands.add_parser(mode)
        cmd.add_argument("items", nargs="+", help="inventory IDs or local paths in display order")
        cmd.add_argument("--output", type=Path, required=True, help="new directory for prepare, new PNG for compare")
        if mode == "compare":
            cmd.add_argument("--size", type=int, default=48)
            cmd.add_argument("--blind", action="store_true")
    args = parser.parse_args()
    try:
        if args.command == "search":
            from itertools import islice
            for r in islice(search(args.group, args.category, args.query), args.limit):
                print(r["id"], r["category"], r["filename"], r["source_status"], sep="\t")
        elif args.command == "shortlist":
            shortlist(args.output, args.group, args.category, args.race, args.query,
                      args.item, args.limit, args.history)
        elif args.command == "prepare":
            args.output.mkdir()
            for i, (label, path) in enumerate(resolve(args.items), 1):
                target = args.output / f"{i:02d}-{label}.png"
                read_icon(path).save(target)
                print(target, path, hashlib.sha256(path.read_bytes()).hexdigest(), sep="\t")
        else:
            board = compare(args.items, args.size, args.blind)
            with args.output.open("xb") as stream:
                board.save(stream, format="PNG")
    except (OSError, ValueError, ImportError, KeyError, TypeError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
