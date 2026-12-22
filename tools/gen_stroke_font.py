"""
Compile a clean single-stroke vector font (Hershey-inspired, 10x14 grid)
into a C header (`kvg_font_stroke.h`) for the KVG vector engine.
"""
import struct
from pathlib import Path

OP_MOVE = 0x01
OP_LINE = 0x02
OP_END  = 0xFF

# Coordinates on a 10x14 box
GLYPHS = {
    "A": [[(0, 14), (5, 0), (10, 14)], [(2, 9), (8, 9)]],
    "B": [[(0, 14), (0, 0), (7, 0), (9, 2), (9, 5), (7, 7), (0, 7)], [(7, 7), (9, 9), (9, 12), (7, 14), (0, 14)]],
    "C": [[(9, 2), (7, 0), (3, 0), (0, 3), (0, 11), (3, 14), (7, 14), (9, 12)]],
    "D": [[(0, 14), (0, 0), (6, 0), (9, 3), (9, 11), (6, 14), (0, 14)]],
    "E": [[(9, 0), (0, 0), (0, 14), (9, 14)], [(0, 7), (7, 7)]],
    "F": [[(9, 0), (0, 0), (0, 14)], [(0, 7), (7, 7)]],
    "G": [[(9, 2), (7, 0), (3, 0), (0, 3), (0, 11), (3, 14), (7, 14), (9, 11), (9, 8), (5, 8)]],
    "H": [[(0, 0), (0, 14)], [(9, 0), (9, 14)], [(0, 7), (9, 7)]],
    "I": [[(2, 0), (8, 0)], [(5, 0), (5, 14)], [(2, 14), (8, 14)]],
    "J": [[(8, 0), (8, 11), (6, 14), (2, 14), (0, 11)]],
    "K": [[(0, 0), (0, 14)], [(9, 0), (0, 8)], [(3, 6), (9, 14)]],
    "L": [[(0, 0), (0, 14), (9, 14)]],
    "M": [[(0, 14), (0, 0), (5, 8), (10, 0), (10, 14)]],
    "N": [[(0, 14), (0, 0), (9, 14), (9, 0)]],
    "O": [[(3, 0), (7, 0), (10, 3), (10, 11), (7, 14), (3, 14), (0, 11), (0, 3), (3, 0)]],
    "P": [[(0, 14), (0, 0), (7, 0), (9, 2), (9, 5), (7, 7), (0, 7)]],
    "Q": [[(3, 0), (7, 0), (10, 3), (10, 11), (7, 14), (3, 14), (0, 11), (0, 3), (3, 0)], [(6, 10), (10, 14)]],
    "R": [[(0, 14), (0, 0), (7, 0), (9, 2), (9, 5), (7, 7), (0, 7)], [(5, 7), (9, 14)]],
    "S": [[(9, 2), (7, 0), (2, 0), (0, 2), (0, 5), (2, 7), (7, 7), (9, 9), (9, 12), (7, 14), (2, 14), (0, 12)]],
    "T": [[(0, 0), (10, 0)], [(5, 0), (5, 14)]],
    "U": [[(0, 0), (0, 11), (3, 14), (7, 14), (10, 11), (10, 0)]],
    "V": [[(0, 0), (5, 14), (10, 0)]],
    "W": [[(0, 0), (2, 14), (5, 6), (8, 14), (10, 0)]],
    "X": [[(0, 0), (10, 14)], [(10, 0), (0, 14)]],
    "Y": [[(0, 0), (5, 7), (10, 0)], [(5, 7), (5, 14)]],
    "Z": [[(0, 0), (10, 0), (0, 14), (10, 14)]],
    "0": [[(3, 0), (7, 0), (9, 3), (9, 11), (7, 14), (3, 14), (1, 11), (1, 3), (3, 0)], [(2, 11), (8, 3)]],
    "1": [[(2, 3), (5, 0), (5, 14)], [(2, 14), (8, 14)]],
    "2": [[(1, 3), (3, 0), (7, 0), (9, 3), (9, 6), (1, 14), (9, 14)]],
    "3": [[(1, 2), (3, 0), (7, 0), (9, 2), (9, 5), (6, 7), (9, 9), (9, 12), (7, 14), (3, 14), (1, 12)]],
    "4": [[(7, 14), (7, 0), (1, 9), (9, 9)]],
    "5": [[(9, 0), (1, 0), (1, 6), (7, 6), (9, 8), (9, 12), (7, 14), (2, 14), (1, 12)]],
    "6": [[(8, 1), (6, 0), (3, 0), (1, 3), (1, 11), (3, 14), (7, 14), (9, 11), (9, 8), (7, 6), (1, 6)]],
    "7": [[(1, 0), (9, 0), (3, 14)]],
    "8": [[(3, 0), (7, 0), (9, 2), (9, 5), (7, 7), (3, 7), (1, 5), (1, 2), (3, 0)], [(3, 7), (1, 9), (1, 12), (3, 14), (7, 14), (9, 12), (9, 9), (7, 7)]],
    "9": [[(9, 8), (3, 8), (1, 6), (1, 2), (3, 0), (7, 0), (9, 2), (9, 11), (7, 14), (3, 14), (1, 12)]],
    "!": [[(5, 0), (5, 10)], [(5, 13), (5, 14)]],
    "-": [[(2, 7), (8, 7)]],
    ":": [[(5, 4), (5, 5)], [(5, 10), (5, 11)]],
    ".": [[(5, 13), (5, 14)]],
    "<": [[(8, 2), (2, 7), (8, 12)]],
    ">": [[(2, 2), (8, 7), (2, 12)]],
    " ": [],
}


def _to_q4(v: float) -> int:
    return int(round(v * 16.0))


def encode_glyph(strokes) -> bytes:
    if not strokes:
        return b""
    buf = bytearray([ord("K"), ord("V"), 10, 14])
    for st in strokes:
        if len(st) < 2:
            continue
        buf.append(OP_MOVE)
        buf.extend(struct.pack("<hh", _to_q4(st[0][0]), _to_q4(st[0][1])))
        for pt in st[1:]:
            buf.append(OP_LINE)
            buf.extend(struct.pack("<hh", _to_q4(pt[0]), _to_q4(pt[1])))
    buf.append(OP_END)
    return bytes(buf)


def main():
    out_path = Path(__file__).resolve().parent.parent / "fonts" / "kvg_font_stroke.h"
    out_path.parent.mkdir(parents=True, exist_ok=True)

    lines = [
        "#pragma once",
        '#include "kvg.h"',
        "",
        "// Auto-generated single-stroke vector font (ASCII 32..95, 10x14 grid)",
        "",
    ]
    total_bytes = 0
    table_entries = []

    for code in range(32, 96):
        ch = chr(code)
        strokes = GLYPHS.get(ch, [])
        blob = encode_glyph(strokes)
        if blob:
            sym = f"_kvg_stroke_{code}"
            hex_str = ", ".join(f"0x{b:02X}" for b in blob)
            lines.append(f"static const uint8_t {sym}[{len(blob)}] = {{ {hex_str} }};")
            table_entries.append(f"    {{ {sym}, {len(blob)}, 13 }}, // '{ch}'")
            total_bytes += len(blob)
        else:
            table_entries.append(f"    {{ NULL, 0, 13 }}, // '{ch}'")

    lines.append("")
    lines.append(f"// Total glyph stream bytes in Flash: {total_bytes} bytes")
    lines.append("static const kvg_glyph_t _kvg_font_stroke_glyphs[64] = {")
    lines.extend(table_entries)
    lines.append("};")
    lines.append("")
    lines.append("static const kvg_font_t kvg_font_stroke = {")
    lines.append('    .name = "kvg-stroke-mono",')
    lines.append("    .first_char = 32,")
    lines.append("    .char_count = 64,")
    lines.append("    .line_height = 18,")
    lines.append("    .glyphs = _kvg_font_stroke_glyphs,")
    lines.append("};")
    lines.append("")

    out_path.write_text("\n".join(lines), encoding="utf-8")
    print(f"Generated {out_path} ({total_bytes} bytes across 64 glyphs)")


if __name__ == "__main__":
    main()
