"""
Kazehara Vector Graphics (KVG) — SVG to compact binary & C header compiler
for 128x64 monochrome OLED displays on STM32.

Binary KVG format (little-endian):
  Header (4 bytes):
    magic:      2 bytes  b"KV"
    width:      1 byte   (default 128)
    height:     1 byte   (default 64)
  Opcodes stream:
    0x01 MOVE_TO:   x (int16), y (int16)           [fixed-point 8.8 or Q4? -> int16 in 1/16 px (Q12.4)]
    0x02 LINE_TO:   x (int16), y (int16)
    0x03 QUAD_TO:   cx (int16), cy (int16), x (int16), y (int16)
    0x04 CUBIC_TO:  c1x, c1y, c2x, c2y, x, y (all int16, Q12.4)
    0x05 CLOSE:     (no args)
    0xFF END:       (end of stream)
"""

import re
import struct
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import List, Tuple

OP_MOVE = 0x01
OP_LINE = 0x02
OP_QUAD = 0x03
OP_CUBIC = 0x04
OP_CLOSE = 0x05
OP_END = 0xFF

TOKEN_RE = re.compile(r"[MmLlHhVvCcSsQqTtZz]|[-+]?(?:\d*\.\d+|\d+)(?:[eE][-+]?\d+)?")


def _to_q4(val: float) -> int:
    """Convert pixel coordinate to signed Q12.4 fixed-point (1/16th pixel)."""
    iv = int(round(val * 16.0))
    return max(-32768, min(32767, iv))


def _parse_viewbox(root: ET.Element) -> Tuple[float, float, float, float]:
    vb = root.attrib.get("viewBox")
    if vb:
        parts = [float(p) for p in re.split(r"[\s,]+", vb.strip()) if p]
        if len(parts) == 4:
            return parts[0], parts[1], parts[2], parts[3]
    w = float(re.sub(r"[^\d.]", "", root.attrib.get("width", "128")) or 128)
    h = float(re.sub(r"[^\d.]", "", root.attrib.get("height", "64")) or 64)
    return 0.0, 0.0, w, h


def _parse_path_d(d: str) -> List[Tuple[int, Tuple[float, ...]]]:
    tokens = TOKEN_RE.findall(d)
    cmds: List[Tuple[int, Tuple[float, ...]]] = []
    i = 0
    cmd = ""
    cx, cy = 0.0, 0.0
    sx, sy = 0.0, 0.0
    last_c2x, last_c2y = 0.0, 0.0
    last_qcx, last_qcy = 0.0, 0.0

    def next_float() -> float:
        nonlocal i
        v = float(tokens[i])
        i += 1
        return v

    while i < len(tokens):
        t = tokens[i]
        if t.isalpha():
            cmd = t
            i += 1
            if cmd in ("Z", "z"):
                cmds.append((OP_CLOSE, ()))
                cx, cy = sx, sy
            continue

        rel = cmd.islower()
        ucmd = cmd.upper()

        if ucmd == "M":
            x, y = next_float(), next_float()
            if rel:
                x += cx
                y += cy
            cx, cy = x, y
            sx, sy = x, y
            cmds.append((OP_MOVE, (x, y)))
            cmd = "l" if rel else "L"
        elif ucmd == "L":
            x, y = next_float(), next_float()
            if rel:
                x += cx
                y += cy
            cx, cy = x, y
            cmds.append((OP_LINE, (x, y)))
        elif ucmd == "H":
            x = next_float()
            if rel:
                x += cx
            cx = x
            cmds.append((OP_LINE, (cx, cy)))
        elif ucmd == "V":
            y = next_float()
            if rel:
                y += cy
            cy = y
            cmds.append((OP_LINE, (cx, cy)))
        elif ucmd == "C":
            x1, y1 = next_float(), next_float()
            x2, y2 = next_float(), next_float()
            x, y = next_float(), next_float()
            if rel:
                x1 += cx; y1 += cy
                x2 += cx; y2 += cy
                x += cx; y += cy
            last_c2x, last_c2y = x2, y2
            cx, cy = x, y
            cmds.append((OP_CUBIC, (x1, y1, x2, y2, x, y)))
        elif ucmd == "S":
            x1 = 2 * cx - last_c2x if cmds and cmds[-1][0] == OP_CUBIC else cx
            y1 = 2 * cy - last_c2y if cmds and cmds[-1][0] == OP_CUBIC else cy
            x2, y2 = next_float(), next_float()
            x, y = next_float(), next_float()
            if rel:
                x2 += cx; y2 += cy
                x += cx; y += cy
            last_c2x, last_c2y = x2, y2
            cx, cy = x, y
            cmds.append((OP_CUBIC, (x1, y1, x2, y2, x, y)))
        elif ucmd == "Q":
            qx, qy = next_float(), next_float()
            x, y = next_float(), next_float()
            if rel:
                qx += cx; qy += cy
                x += cx; y += cy
            last_qcx, last_qcy = qx, qy
            cx, cy = x, y
            cmds.append((OP_QUAD, (qx, qy, x, y)))
        elif ucmd == "T":
            qx = 2 * cx - last_qcx if cmds and cmds[-1][0] == OP_QUAD else cx
            qy = 2 * cy - last_qcy if cmds and cmds[-1][0] == OP_QUAD else cy
            x, y = next_float(), next_float()
            if rel:
                x += cx; y += cy
            last_qcx, last_qcy = qx, qy
            cx, cy = x, y
            cmds.append((OP_QUAD, (qx, qy, x, y)))
        else:
            i += 1

    return cmds


def _shape_to_path_d(elem: ET.Element) -> str:
    tag = elem.tag.split("}")[-1]
    if tag == "path":
        return elem.attrib.get("d", "")
    if tag == "rect":
        x = float(elem.attrib.get("x", 0))
        y = float(elem.attrib.get("y", 0))
        w = float(elem.attrib.get("width", 0))
        h = float(elem.attrib.get("height", 0))
        return f"M{x},{y} L{x+w},{y} L{x+w},{y+h} L{x},{y+h} Z"
    if tag == "line":
        x1 = float(elem.attrib.get("x1", 0))
        y1 = float(elem.attrib.get("y1", 0))
        x2 = float(elem.attrib.get("x2", 0))
        y2 = float(elem.attrib.get("y2", 0))
        return f"M{x1},{y1} L{x2},{y2}"
    if tag in ("polyline", "polygon"):
        pts = [float(p) for p in re.split(r"[\s,]+", elem.attrib.get("points", "").strip()) if p]
        if len(pts) < 4:
            return ""
        d = f"M{pts[0]},{pts[1]}"
        for j in range(2, len(pts) - 1, 2):
            d += f" L{pts[j]},{pts[j+1]}"
        if tag == "polygon":
            d += " Z"
        return d
    if tag == "circle":
        cx = float(elem.attrib.get("cx", 0))
        cy = float(elem.attrib.get("cy", 0))
        r = float(elem.attrib.get("r", 0))
        k = 0.5522847498 * r
        return (
            f"M{cx+r},{cy} "
            f"C{cx+r},{cy+k} {cx+k},{cy+r} {cx},{cy+r} "
            f"C{cx-k},{cy+r} {cx-r},{cy+k} {cx-r},{cy} "
            f"C{cx-r},{cy-k} {cx-k},{cy-r} {cx},{cy-r} "
            f"C{cx+k},{cy-r} {cx+r},{cy-k} {cx+r},{cy} Z"
        )
    return ""


def compile_svg_to_kvg(svg_text: str, target_w: int = 128, target_h: int = 64, margin: float = 4.0) -> bytes:
    root = ET.fromstring(svg_text)
    vx, vy, vw, vh = _parse_viewbox(root)
    usable_w = target_w - 2 * margin
    usable_h = target_h - 2 * margin
    scale = min(usable_w / max(vw, 1e-6), usable_h / max(vh, 1e-6))
    off_x = (target_w - vw * scale) / 2.0 - vx * scale
    off_y = (target_h - vh * scale) / 2.0 - vy * scale

    def tx(x: float) -> int:
        return _to_q4(x * scale + off_x)

    def ty(y: float) -> int:
        return _to_q4(y * scale + off_y)

    buf = bytearray(b"KV" + bytes([target_w, target_h]))
    for elem in root.iter():
        d = _shape_to_path_d(elem)
        if not d:
            continue
        for op, args in _parse_path_d(d):
            buf.append(op)
            if op in (OP_MOVE, OP_LINE):
                buf.extend(struct.pack("<hh", tx(args[0]), ty(args[1])))
            elif op == OP_QUAD:
                buf.extend(struct.pack("<hhhh", tx(args[0]), ty(args[1]), tx(args[2]), ty(args[3])))
            elif op == OP_CUBIC:
                buf.extend(
                    struct.pack(
                        "<hhhhhh",
                        tx(args[0]), ty(args[1]),
                        tx(args[2]), ty(args[3]),
                        tx(args[4]), ty(args[5]),
                    )
                )
    buf.append(OP_END)
    return bytes(buf)


def kvg_to_c_header(kvg: bytes, symbol_name: str = "kvg_icon") -> str:
    hex_bytes = ", ".join(f"0x{b:02X}" for b in kvg)
    return (
        f"#pragma once\n#include <stdint.h>\n\n"
        f"// KVG vector asset ({len(kvg)} bytes)\n"
        f"static const uint8_t {symbol_name}[{len(kvg)}] = {{ {hex_bytes} }};\n"
    )


if __name__ == "__main__":
    sample_svg = """<svg viewBox="0 0 128 64" xmlns="http://www.w3.org/2000/svg">
      <!-- Natsuki's glasses -->
      <rect x="20" y="20" width="34" height="22" />
      <rect x="74" y="20" width="34" height="22" />
      <line x1="54" y1="28" x2="74" y2="28" />
      <line x1="8" y1="24" x2="20" y2="24" />
      <line x1="108" y1="24" x2="120" y2="24" />
    </svg>"""
    kvg = compile_svg_to_kvg(sample_svg)
    print(f"Compiled sample glasses SVG -> {len(kvg)} bytes")
    Path(__file__).with_name("sample_glasses.kvg").write_bytes(kvg)
    Path(__file__).with_name("sample_glasses.h").write_text(kvg_to_c_header(kvg, "kvg_glasses"), encoding="utf-8")
