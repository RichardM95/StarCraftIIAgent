"""Check square, single-level legacy DXT5 icons. Default: 128 px."""

import argparse
import struct
import sys
from pathlib import Path

def check_icon(path, opaque=False, *, size=128, margin=None, white_rgb=False):
    if size <= 0 or (margin is not None and (margin < 1 or 2 * margin >= size)):
        raise ValueError("invalid size or transparent margin")
    if opaque and margin is not None:
        raise ValueError("opaque and transparent margin are incompatible")
    try:
        from PIL import Image
    except ModuleNotFoundError as error:
        if error.name != "PIL":
            raise
        raise ValueError("Pillow is required. Run python -m pip install Pillow.") from error
    with path.open("rb") as stream:
        header = stream.read(128)
        if len(header) != 128 or header[:4] != b"DDS ":
            raise ValueError("missing legacy DDS header")
        header_size, flags, height, width, linear_size, depth, mip_count = struct.unpack_from(
            "<7I", header, 4
        )
        pixel_size, pixel_flags, fourcc = struct.unpack_from("<II4s", header, 76)
        caps2 = struct.unpack_from("<I", header, 112)[0]
        if header_size != 124 or pixel_size != 32 or not pixel_flags & 4 or fourcc != b"DXT5":
            raise ValueError("expected legacy DXT5 pixel format")
        if (width, height) != (size, size) or depth or caps2 or mip_count not in (0, 1):
            raise ValueError(f"expected one {size}x{size} 2D texture with a single level")
        payload = ((size + 3) // 4) ** 2 * 16
        if not flags & 0x80000 or linear_size != payload:
            raise ValueError(f"invalid DDS linear size declaration ({linear_size})")
        if stream.seek(0, 2) != 128 + payload:
            raise ValueError(f"expected exactly {payload} payload bytes")
        stream.seek(0)
        with Image.open(stream) as image:
            image.load()
            rgba = image.convert("RGBA")
            alpha = rgba.getchannel("A")
            alpha_range = alpha.getextrema()
            if opaque and alpha_range != (255, 255):
                raise ValueError(f"expected opaque alpha, got {alpha_range}")
            if white_rgb and rgba.convert("RGB").getextrema() != ((255, 255),) * 3:
                raise ValueError("expected pure white RGB including transparent pixels")
            if margin is not None:
                bounds = alpha.getbbox()
                if not bounds:
                    raise ValueError("empty icon")
                left, top, right, bottom = bounds
                edges = (left, top, size - right, size - bottom)
                if min(edges) < margin:
                    raise ValueError(f"expected >= {margin}px transparent; L,T,R,B={edges}")
                return edges


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("icons", nargs="+", type=Path)
    parser.add_argument("--size", type=int, default=128)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--opaque", action="store_true")
    mode.add_argument("--margin", type=int, help="minimum transparent pixels per side")
    mode.add_argument("--command-card", action="store_true", help="require 8%% clear on each side")
    parser.add_argument("--white-rgb", action="store_true", help="check racial tint mask")
    args = parser.parse_args()
    margin = max(1, round(args.size * 0.08)) if args.command_card else args.margin
    failed = False
    for path in args.icons:
        try:
            edges = check_icon(path, args.opaque, size=args.size, margin=margin, white_rgb=args.white_rgb)
        except (OSError, ValueError) as error:
            print(f"FAIL {path}: {error}", file=sys.stderr)
            failed = True
        else:
            suffix = f" clear L,T,R,B={edges}" if edges else ""
            print(f"PASS {path}{suffix}")
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
