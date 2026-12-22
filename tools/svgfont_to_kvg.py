"""
Convert an SVG 1.1 single-stroke font (e.g. Evil Mad Scientist `oskay/svg-fonts`)
into a compact KVG C header (`kvg_font_<name>.h`).

Usage:
  python svgfont_to_kvg.py path/to/EMSReadability.svg --name ems_readability --out ../fonts/kvg_font_ems_readability.h
"""
import argparse
import re
import struct
import xml.etree.ElementTree as ET
from pathlib import Path

from svg2kvg import _parse_path_d, _to_q4, OP_MOVE, OP_LINE, OP_QUAD, OP_CUBIC, OP_CLOSE, OP_END


def compile_svgfont(svg_path: Path, symbol: str, display_name: str, box_h: int = 20, first_char: int = 32, last_char: int = 126):
    tree = ET.parse(svg_path)
    root = tree.getroot()

    font_face = None
    font_elem = None
    for elem in root.iter():
        tag = elem.tag.split("}")[-1]
        if tag == "font":
            font_elem = elem
        elif tag == "font-face":
            font_face = elem

    default_adv = float(font_elem.attrib.get("horiz-adv-x", 500)) if font_elem is not None else 500.0
    upm = float(font_face.attrib.get("units-per-em", 1000)) if font_face is not None else 1000.0
    ascent = float(font_face.attrib.get("ascent", upm * 0.8)) if font_face is not None else upm * 0.8

    # Map unicode char -> (d, adv)
    glyph_map = {}
    for elem in root.iter():
        if elem.tag.split("}")[-1] != "glyph":
            continue
        uni = elem.attrib.get("unicode", "")
        if len(uni) != 1:
            continue
        code = ord(uni)
        if first_char <= code <= last_char:
            d = elem.attrib.get("d", "").strip()
            adv = float(elem.attrib.get("horiz-adv-x", default_adv))
            glyph_map[code] = (d, adv)

    scale = box_h / max(upm, 1.0)
    lines = [
        "#pragma once",
        '#include "kvg.h"',
        "",
        f"// Auto-generated native single-stroke vector font from {svg_path.name}",
        f"// ASCII {first_char}..{last_char} ({last_char - first_char + 1} glyphs), native box height={box_h}",
        "",
    ]
    entries = []
    total_bytes = 0

    for code in range(first_char, last_char + 1):
        info = glyph_map.get(code)
        if not info or code == 32 or not info[0]:
            adv_px = max(4, int(round((info[1] if info else default_adv) * scale)))
            entries.append(f"    {{ NULL, 0, {adv_px} }}, // ASCII {code}")
            continue

        d, adv = info
        adv_px = max(4, int(round(adv * scale)))
        box_w = max(4, min(255, adv_px))

        # Flip Y axis (SVG 1.1 font Y goes up) and normalize into (box_w, box_h)
        buf = bytearray([ord("K"), ord("V"), box_w, box_h])
        for op, args in _parse_path_d(d):
            if op in (OP_MOVE, OP_LINE):
                x = _to_q4(args[0] * scale)
                y = _to_q4((ascent - args[1]) * scale)
                buf.append(op)
                buf.extend(struct.pack("<hh", x, y))
            elif op == OP_QUAD:
                qx, qy = _to_q4(args[0] * scale), _to_q4((ascent - args[1]) * scale)
                nx, ny = _to_q4(args[2] * scale), _to_q4((ascent - args[3]) * scale)
                buf.append(op)
                buf.extend(struct.pack("<hhhh", qx, qy, nx, ny))
            elif op == OP_CUBIC:
                c1x, c1y = _to_q4(args[0] * scale), _to_q4((ascent - args[1]) * scale)
                c2x, c2y = _to_q4(args[2] * scale), _to_q4((ascent - args[3]) * scale)
                nx, ny = _to_q4(args[4] * scale), _to_q4((ascent - args[5]) * scale)
                buf.append(op)
                buf.extend(struct.pack("<hhhhhh", c1x, c1y, c2x, c2y, nx, ny))
            elif op == OP_CLOSE:
                buf.append(OP_CLOSE)
        buf.append(OP_END)

        sym_g = f"_kvg_{symbol}_{code}"
        hex_str = ", ".join(f"0x{b:02X}" for b in buf)
        lines.append(f"static const uint8_t {sym_g}[{len(buf)}] = {{ {hex_str} }};")
        entries.append(f"    {{ {sym_g}, {len(buf)}, {adv_px} }}, // ASCII {code}")
        total_bytes += len(buf)

    count = last_char - first_char + 1
    lines.append("")
    lines.append(f"// Total glyph stream bytes in Flash: {total_bytes} bytes")
    lines.append(f"static const kvg_glyph_t _kvg_font_{symbol}_glyphs[{count}] = {{")
    lines.extend(entries)
    lines.append("};")
    lines.append("")
    lines.append(f"static const kvg_font_t kvg_font_{symbol} = {{")
    lines.append(f'    .name = "{display_name}",')
    lines.append(f"    .first_char = {first_char},")
    lines.append(f"    .char_count = {count},")
    lines.append(f"    .line_height = {box_h + 2},")
    lines.append(f"    .glyphs = _kvg_font_{symbol}_glyphs,")
    lines.append("};")
    lines.append("")
    return "\n".join(lines), total_bytes


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("svgfont", type=Path)
    ap.add_argument("--name", default="ems_readability")
    ap.add_argument("--display-name", default=None)
    ap.add_argument("--box-h", type=int, default=20)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()

    text, total = compile_svgfont(args.svgfont, args.name, args.display_name or args.name, box_h=args.box_h)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(text, encoding="utf-8")
    print(f"Generated {args.out} ({total:,} bytes)")
