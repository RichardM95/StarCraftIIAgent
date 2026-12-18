"""Offline layer, series and explicit consumer checks for a local JSON review list."""
import argparse
import hashlib
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageOps, ImageStat

from icon_references import fingerprint, read_icon


def fidelity(subject, composite, mask=None, *, all_pixels=False):
    if subject.size != composite.size or (mask is not None and mask.size != subject.size):
        raise ValueError("layers and mask must have identical dimensions")
    area = (Image.new("L", subject.size, 255) if all_pixels else
            subject.getchannel("A").point(lambda x: 255 if x == 255 else 0))
    total = area.histogram()[255]
    if mask is not None:
        if mask.mode not in ("1", "L") or any(mask.convert("L").histogram()[1:255]):
            raise ValueError("mask must be binary grayscale (white excludes)")
        area = ImageChops.subtract(area, mask.convert("L"))
    checked = area.histogram()[255]
    if not checked:
        raise ValueError("no unmasked pixels to check")
    diff = ImageChops.difference(subject, composite)
    changed = Image.new("L", area.size)
    for band in diff.split():
        changed = ImageChops.lighter(changed, band)
    changed = ImageChops.darker(changed, area)
    return dict(checked=checked, excluded=total - checked,
                changed=sum(changed.histogram()[1:]), bbox=changed.getbbox())


def usage(base, spec, catalogs):
    """Check explicit XML declarations only. Never infer inheritance from a file."""
    path = (base / spec["xml"]).resolve()
    if path not in catalogs:
        catalogs[path] = ET.parse(path).getroot()
    nodes = catalogs[path].findall(spec["xpath"])
    actual = [node.get(spec["attr"]) for node in nodes]
    expected = spec["expected"]
    ok = bool(expected and actual) and all(v == expected for v in actual)
    return dict(role=spec["role"], expected=expected, values=actual, matched=ok)


def tile(board, image, x, y, size):
    scaled = image.copy()
    scaled.thumbnail((size, size), Image.Resampling.LANCZOS)
    board.paste(scaled, (x + (size - scaled.width)//2, y + (size - scaled.height)//2), scaled)


STYLE = ("original", "score", "official", "previous", "composite", "dds")


def appearance(image):
    """Descriptive samples on a common 64px dark tile, never a pass threshold."""
    bg = Image.new("RGB", (64, 64), "#171b24")
    im = ImageOps.contain(image, bg.size, Image.Resampling.LANCZOS)
    bg.paste(im, ((64-im.width)//2, (64-im.height)//2), im)
    gray = bg.convert("L")
    edges = sum(sum(ImageChops.difference(gray.crop(a), gray.crop(b)).histogram()[32:])
                for a, b in [((0, 0, 63, 64), (1, 0, 64, 64)),
                             ((0, 0, 64, 63), (0, 1, 64, 64))])
    return dict(luma=round(ImageStat.Stat(gray).mean[0], 2),
                saturation=round(ImageStat.Stat(bg.convert("HSV")).mean[1], 2),
                edge_fraction=round(edges / (2*63*64), 4))


def preview(board, image, center, size):
    im = ImageOps.contain(image, (size, size), Image.Resampling.LANCZOS)
    board.paste(im, (center[0]-im.width//2, center[1]-im.height//2), im)


def style_row(board, number, images, font):
    draw = ImageDraw.Draw(board)
    y = 38 + (number % 6)*150
    if number % 6 == 0:
        for i, header in enumerate(("Original", "SCORE", "Official", "Previous", "New", "DDS 128", "64", "48")):
            draw.text((112+i*142, 19), header, anchor="mm", font=font)
    draw.text((20, y+72), str(number+1), anchor="mm", font=font)
    for i, key in enumerate((*STYLE, "dds", "dds")):
        center = (112+i*142, y+72)
        if key not in images:
            draw.text(center, "-", font=font, anchor="mm")
            continue
        size = (64, 48)[i-6] if i >= 6 else 128
        preview(board, images[key], center, size)


def blind_column(board, number, image, font):
    x = 109 + number % 6 * 142
    draw = ImageDraw.Draw(board)
    for y, size in ((34, 48), (105, 64), (210, 128)):
        if number % 6 == 0:
            draw.text((20, y), str(size), anchor="mm", font=font)
        preview(board, image, (x, y), size)
    draw.text((x, 292), str(number+1), anchor="mm", font=font)


def production(row, images, base):
    record = row.get("production", {})
    if not isinstance(record, dict):
        raise ValueError("production must be an object")
    method = record.get("method")
    if record and method not in ("reuse", "adapt", "enhance", "restore", "original"):
        raise ValueError("invalid production method")
    if method == "adapt" and not row.get("original"):
        raise ValueError("adapt requires original")
    status = record.get("status", "pending")
    if status not in ("pending", "approved", "rejected"):
        raise ValueError("invalid production status")
    reason = record.get("reason", "")
    if status == "rejected" and not reason.strip():
        raise ValueError("rejected candidates require a reason")
    for key in STYLE[:4]:
        if row.get(key):
            images[key] = read_icon(base / row[key])
    decision = dict(id=row["id"], status=status, reason=reason,
                    fingerprints=[fingerprint(images[k]) for k in ("composite", "dds")],
                    paths=[str((base / row[k]).resolve()) for k in ("composite", "dds")])
    details = dict(production=record, sources={k: row[k] for k in STYLE if k in images},
                   appearance={k: appearance(images[k]) for k in STYLE if k in images})
    if row.get("edit_mask"):
        if "original" not in images:
            raise ValueError("edit_mask requires original")
        with Image.open(base / row["edit_mask"]) as mask:
            details["locked"] = fidelity(images["original"], images["composite"],
                                         mask, all_pixels=True)
        details["sources"]["edit_mask"] = row["edit_mask"]
    return decision, details


def review(manifest, output):
    base = manifest.parent
    rows = json.loads(manifest.read_text(encoding="utf-8-sig"))
    if not isinstance(rows, list) or not rows:
        raise ValueError("expected a non-empty array")
    catalogs, seen, results = {}, {}, []
    decisions = []
    extended = any(any(k in row for k in (*STYLE[:4], "production", "edit_mask")) for row in rows)
    failed = False
    font = ImageFont.load_default(size=15)
    headers = ["Identity", "Subject", "Effects", "Composite", "DDS 48", "DDS 64"]
    if len({row["id"] for row in rows}) != len(rows):
        raise ValueError("duplicate row ID")
    output.mkdir()
    for i, row in enumerate(rows):
        if i % 30 == 0:
            series = Image.new("RGB", (720, 98*((min(30, len(rows)-i)+5)//6)), "#191b26")
        if i % 6 == 0:
            if extended:
                styles = Image.new("RGB", (1180, 38+min(6, len(rows)-i)*150), "#171b24")
                blind = Image.new("RGB", (38+min(6, len(rows)-i)*142, 312), "#171b24")
            board = Image.new("RGB", (900, 42 + min(6, len(rows)-i)*132), "#171b24")
            draw = ImageDraw.Draw(board)
            for j, name in enumerate(headers):
                draw.text((185+j*128, 22), name, anchor="mm", font=font)
        y = 42 + (i % 6)*132
        draw.text((10, y+52), f"{i+1:02} {row['id'][:12]}", font=font)
        result = {"id": row["id"], "duplicates": {}, "fidelity": None}
        layers = {}
        if not row.get("composite") or not row.get("dds"):
            raise ValueError("composite and dds are required")
        for j, key in enumerate(("identity", "subject", "effects", "composite", "dds")):
            if not row.get(key):
                draw.text((185+j*128, y+60), "-", anchor="mm", font=font)
                continue
            path = base / row[key]
            if key == "dds":
                with Image.open(path) as src:
                    if src.format != "DDS":
                        raise ValueError(f"expected DDS: {path}")
            im = layers[key] = read_icon(path)
            if key == "dds":
                tile(board, im, 673, y+38, 48)
                tile(board, im, 793, y+30, 64)
                x0, y0 = (i % 6)*120, ((i % 30)//6)*98
                tile(series, im, x0+28, y0+4, 64)
                ImageDraw.Draw(series).text((x0+60, y0+81), str(i+1), font=font, anchor="mm")
            else:
                tile(board, im, 125+j*128, y, 120)
            signature = (key, im.size, hashlib.sha256(im.tobytes()).digest())
            if signature in seen:
                result["duplicates"][key] = seen[signature]
            else:
                seen[signature] = row["id"]
        if row.get("mask") and "subject" not in layers:
            raise ValueError("mask requires subject")
        if "subject" in layers:
            mask = None
            if row.get("mask"):
                with Image.open(base / row["mask"]) as src:
                    mask = src.copy()
            result["fidelity"] = fidelity(layers["subject"], layers["composite"], mask)
            failed |= bool(result["fidelity"]["changed"])
        if extended:
            decision, details = production(row, layers, base)
            decisions.append(decision)
            result.update(details)
            failed |= bool(details.get("locked", {}).get("changed"))
            style_row(styles, i, layers, font)
            blind_column(blind, i, layers["dds"], font)
        result["uses"] = [usage(base, spec, catalogs) for spec in row.get("uses", [])]
        failed |= any(not use["matched"] for use in result["uses"])
        results.append(result)
        if i % 30 == 29 or i == len(rows)-1:
            series.save(output / f"series-{i//30+1}.png")
        if i % 6 == 5 or i == len(rows)-1:
            board.save(output / f"layers-{i//6+1}.png")
            if extended:
                styles.save(output / f"style-{i//6+1}.png")
                blind.save(output / f"blind-{i//6+1}.png")
    if extended:
        (output / "decisions.json").write_text(json.dumps(decisions, ensure_ascii=False, indent=2),
                                               encoding="utf8")
    (output / "report.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf8")
    return int(failed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        sys.exit(review(args.manifest, args.output))
    except (OSError, ValueError, KeyError, ET.ParseError, SyntaxError, TypeError, AttributeError) as exc:
        parser.error(str(exc))
