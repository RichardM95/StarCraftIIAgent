"""Pack an approved square painted area into a transparent single-level DXT5 button."""
import argparse
import io
import struct
from pathlib import Path

from PIL import Image

from check_dxt5_icon import check_icon


def pack(image, size, margin, crop=None, white_rgb=False):
    if size <= 0 or not 0 < margin < size / 2:
        raise ValueError("invalid size or transparent margin")
    if crop:
        x, y, side = crop
        if min(x, y) < 0 or side <= 0 or x + side > image.width or y + side > image.height:
            raise ValueError("crop outside input")
        image = image.crop((x, y, x + side, y + side))
    elif image.width != image.height:
        raise ValueError("specify a square --crop X Y SIDE")
    inner = size - 2 * margin
    tile = image.convert("RGBA").resize((inner, inner), Image.Resampling.LANCZOS)
    canvas = Image.new("RGBA", (size, size))
    canvas.paste(tile, (margin, margin))
    if white_rgb:
        alpha = canvas.getchannel("A")
        canvas = Image.new("RGBA", canvas.size, "white")
        canvas.putalpha(alpha)
    stream = io.BytesIO()
    canvas.save(stream, format="DDS", pixel_format="DXT5")
    data = bytearray(stream.getvalue())
    payload = ((size + 3) // 4) ** 2 * 16
    if data[84:88] != b"DXT5" or len(data) != 128 + payload:
        raise ValueError("unexpected encoder output")
    # Some Pillow versions write row pitch here even for a compressed surface.
    struct.pack_into("<I", data, 20, payload)
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--size", type=int, required=True)
    parser.add_argument("--margin", type=int)
    area = parser.add_mutually_exclusive_group(required=True)
    area.add_argument("--crop", nargs=3, type=int, metavar=("X", "Y", "SIDE"))
    area.add_argument("--full-art", action="store_true", help="input has no existing margins")
    parser.add_argument("--white-rgb", action="store_true", help="use the supplied alpha mask for racial tint")
    args = parser.parse_args()
    margin = round(args.size * 0.08) if args.margin is None else args.margin
    try:
        with Image.open(args.source) as image:
            data = pack(image, args.size, margin, args.crop, args.white_rgb)
        with args.output.open("xb") as stream:
            stream.write(data)
        edges = check_icon(args.output, size=args.size, margin=margin, white_rgb=args.white_rgb)
        print(f"PASS {args.output} clear L,T,R,B={edges}")
    except (OSError, ValueError, NotImplementedError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
