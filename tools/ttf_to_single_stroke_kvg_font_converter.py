#!/usr/bin/env python3
"""
ttf_to_single_stroke_kvg.py
===========================
Converts a monospace TrueType font (default: SpaceMono-Regular.ttf) into a
single-stroke (centerline / morphological skeleton) vector font C header for
the KVG embedded vector engine (target: 128x64 1-bit OLED on STM32).

Pipeline:
  1. Rasterize ASCII 32..95 at high resolution with shared baseline metrics.
  2. Extract 1-px morphological skeleton via scikit-image (Zhang-Suen thinning).
  3. Build an 8-connected graph, prune redundant diagonals & short serif spurs.
  4. Trace ordered polylines (handling junctions, closed loops, and dots) and
     merge collinear strokes across junctions to save MOVE_TO opcodes.
  5. Simplify polylines with Ramer-Douglas-Peucker (RDP) in KVG units.
  6. Encode to KVG little-endian Q12.4 binary format and emit C header.
  7. Decode the encoded KVG binary back into a PNG contact sheet for visual
     verification before flashing.

Dependencies (Windows / Linux / macOS):
  pip install pillow numpy scikit-image
"""

from __future__ import annotations

import argparse
import math
import struct
import sys
from pathlib import Path
from typing import Dict, List, Sequence, Set, Tuple

try:
    import numpy as np
    from PIL import Image, ImageDraw, ImageFont
    from skimage.morphology import skeletonize
except ImportError as exc:
    sys.stderr.write(
        f"Missing required dependency: {exc}\n"
        "Install the required packages with:\n"
        "    pip install pillow numpy scikit-image\n"
    )
    sys.exit(1)

# ---------------------------------------------------------------------------
# KVG Format & Font Constants
# ---------------------------------------------------------------------------
FIRST_CHAR = 32
CHAR_COUNT = 64  # ASCII 32..95 inclusive
GLYPH_W = 16
GLYPH_H = 20
GLYPH_ADVANCE = 16
LINE_HEIGHT = 22

KVG_MAGIC = b"KV"
OP_MOVE_TO = 0x01
OP_LINE_TO = 0x02
OP_END = 0xFF

Q12_4_SCALE = 16.0  # Fixed-point Q12.4 multiplier (value * 16)

Point = Tuple[float, float]
Pixel = Tuple[int, int]  # (row, col)


# ---------------------------------------------------------------------------
# Step 1: High-Resolution Rasterization & Global Metric Alignment
# ---------------------------------------------------------------------------
def rasterize_all_glyphs(
    ttf_path: Path,
    render_size: int = 128,
) -> Tuple[Dict[int, np.ndarray], Tuple[int, int, int, int]]:
    """
    Rasterizes ASCII 32..95 onto identically aligned canvases using a shared
    left-baseline anchor ('ls') so baseline and monospace proportions are
    preserved across all glyphs.

    Returns:
      bitmaps: dict mapping ASCII code -> 2D boolean numpy array
      union_bbox: (min_x, min_y, max_x, max_y) across all non-empty glyphs
    """
    try:
        font = ImageFont.truetype(str(ttf_path), size=render_size)
    except OSError as exc:
        raise FileNotFoundError(
            f"Could not open font file '{ttf_path}': {exc}"
        ) from exc

    canvas_w = render_size * 2
    canvas_h = render_size * 2
    origin_x = render_size // 2
    baseline_y = int(render_size * 1.35)

    bitmaps: Dict[int, np.ndarray] = {}
    min_x, min_y = canvas_w, canvas_h
    max_x, max_y = 0, 0

    for code in range(FIRST_CHAR, FIRST_CHAR + CHAR_COUNT):
        ch = chr(code)
        img = Image.new("L", (canvas_w, canvas_h), 0)
        draw = ImageDraw.Draw(img)
        draw.text((origin_x, baseline_y), ch, font=font, fill=255, anchor="ls")

        arr = np.asarray(img) > 127
        bitmaps[code] = arr

        ys, xs = np.nonzero(arr)
        if xs.size > 0:
            min_x = min(min_x, int(xs.min()))
            max_x = max(max_x, int(xs.max()))
            min_y = min(min_y, int(ys.min()))
            max_y = max(max_y, int(ys.max()))

    if max_x <= min_x or max_y <= min_y:
        raise RuntimeError("No visible glyphs were rasterized from the font.")

    return bitmaps, (min_x, min_y, max_x, max_y)


# ---------------------------------------------------------------------------
# Step 2: Morphological Skeletonization & Graph Cleanup
# ---------------------------------------------------------------------------
def build_skeleton_graph(binary: np.ndarray) -> Dict[Pixel, Set[Pixel]]:
    """
    Computes the 1-px morphological skeleton and converts it into a clean
    undirected pixel graph. Redundant diagonal edges that form 3-cliques with
    4-connected neighbors are omitted so corners and junctions stay clean.
    """
    if not np.any(binary):
        return {}

    skel = skeletonize(binary)
    ys, xs = np.nonzero(skel)
    pixels: Set[Pixel] = set(zip(ys.tolist(), xs.tolist()))
    adj: Dict[Pixel, Set[Pixel]] = {p: set() for p in pixels}

    # 1. Add all 4-connected (orthogonal) edges first.
    ortho_dirs = [(-1, 0), (1, 0), (0, -1), (0, 1)]
    for r, c in pixels:
        for dr, dc in ortho_dirs:
            nb = (r + dr, c + dc)
            if nb in pixels:
                adj[(r, c)].add(nb)

    # 2. Add diagonal edges only when neither orthogonal bridge pixel exists.
    diag_dirs = [(-1, -1), (-1, 1), (1, -1), (1, 1)]
    for r, c in pixels:
        for dr, dc in diag_dirs:
            nb = (r + dr, c + dc)
            if nb in pixels:
                if (r + dr, c) not in pixels and (r, c + dc) not in pixels:
                    adj[(r, c)].add(nb)

    return adj


def prune_short_spurs(adj: Dict[Pixel, Set[Pixel]], max_spur_len: int) -> None:
    """
    Iteratively removes tiny skeleton spurs (degree-1 branches that terminate
    at a junction within `max_spur_len` pixels). Preserves standalone strokes
    and small isolated dots.
    """
    if max_spur_len <= 0 or not adj:
        return

    changed = True
    while changed:
        changed = False
        endpoints = [n for n, nbs in adj.items() if len(nbs) == 1]

        for start in endpoints:
            if start not in adj or len(adj[start]) != 1:
                continue

            branch = [start]
            prev = start
            curr = next(iter(adj[start]))

            while len(adj[curr]) == 2 and len(branch) <= max_spur_len:
                branch.append(curr)
                n0, n1 = adj[curr]
                nxt = n1 if n0 == prev else n0
                prev, curr = curr, nxt

            # Only prune if the branch actually meets a junction (degree >= 3)
            if len(adj[curr]) >= 3 and len(branch) <= max_spur_len:
                # Disconnect the branch from the junction node
                adj[curr].discard(branch[-1])
                for node in branch:
                    for nb in list(adj[node]):
                        adj[nb].discard(node)
                    del adj[node]
                changed = True


# ---------------------------------------------------------------------------
# Step 3: Polyline Tracing & Collinear Junction Merging
# ---------------------------------------------------------------------------
def _edge_key(a: Pixel, b: Pixel) -> Tuple[Pixel, Pixel]:
    return (a, b) if a < b else (b, a)


def trace_polylines(adj: Dict[Pixel, Set[Pixel]]) -> List[List[Pixel]]:
    """
    Traces all edges in the skeleton graph into ordered pixel polylines:
      - Open chains starting/ending at endpoints (deg 1) or junctions (deg >= 3)
      - Closed loops consisting purely of degree-2 pixels (e.g., 'O', '0')
      - Isolated single-pixel dots (deg 0)
    """
    polylines: List[List[Pixel]] = []
    visited_edges: Set[Tuple[Pixel, Pixel]] = set()

    # Handle isolated 1-pixel components (e.g., period or dot skeleton)
    for node, nbs in adj.items():
        if len(nbs) == 0:
            polylines.append([node])

    # Trace chains starting from all non-degree-2 vertices
    special_nodes = sorted(n for n, nbs in adj.items() if len(nbs) != 2)
    for start in special_nodes:
        for nb in sorted(adj[start]):
            ek = _edge_key(start, nb)
            if ek in visited_edges:
                continue

            chain = [start, nb]
            visited_edges.add(ek)
            prev, curr = start, nb

            while len(adj[curr]) == 2:
                n0, n1 = adj[curr]
                nxt = n1 if n0 == prev else n0
                ek_next = _edge_key(curr, nxt)
                if ek_next in visited_edges:
                    break
                visited_edges.add(ek_next)
                chain.append(nxt)
                prev, curr = curr, nxt

            polylines.append(chain)

    # Trace remaining pure closed loops (all nodes have degree 2)
    for node in sorted(adj.keys()):
        for nb in sorted(adj[node]):
            ek = _edge_key(node, nb)
            if ek in visited_edges:
                continue

            loop = [node, nb]
            visited_edges.add(ek)
            prev, curr = node, nb

            while True:
                nbs = adj[curr]
                if len(nbs) != 2:
                    break
                n0, n1 = nbs
                nxt = n1 if n0 == prev else n0
                ek_next = _edge_key(curr, nxt)
                if ek_next in visited_edges:
                    break
                visited_edges.add(ek_next)
                loop.append(nxt)
                prev, curr = curr, nxt
                if curr == node:
                    break

            polylines.append(loop)

    return polylines


def _end_tangent(poly: List[Pixel], at_start: bool, lookahead: int = 6) -> Tuple[float, float]:
    """
    Computes a unit direction vector pointing OUTWARD from the specified end
    of `poly` into the interior of the polyline.
    """
    idx = min(lookahead, len(poly) - 1)
    if at_start:
        r0, c0 = poly[0]
        r1, c1 = poly[idx]
    else:
        r0, c0 = poly[-1]
        r1, c1 = poly[-1 - idx]
    dr, dc = float(r1 - r0), float(c1 - c0)
    norm = math.hypot(dr, dc)
    if norm < 1e-6:
        return (0.0, 0.0)
    return (dr / norm, dc / norm)


def merge_collinear_polylines(
    polylines: List[List[Pixel]],
    max_bend_deg: float = 32.0,
) -> List[List[Pixel]]:
    """
    Merges pairs of open polylines that meet at a junction nearly collinearly
    (bend angle <= `max_bend_deg`). Reduces MOVE_TO opcodes and produces
    cleaner continuous strokes for letters like E, F, H, T, +.
    """
    polys = [list(p) for p in polylines]
    cos_threshold = math.cos(math.radians(180.0 - max_bend_deg))

    merged = True
    while merged:
        merged = False
        best_pair = None
        best_dot = 1.0  # Closer to -1.0 means straighter continuation

        for i in range(len(polys)):
            pi = polys[i]
            if len(pi) < 2 or pi[0] == pi[-1]:
                continue
            for j in range(i + 1, len(polys)):
                pj = polys[j]
                if len(pj) < 2 or pj[0] == pj[-1]:
                    continue

                for end_i in (False, True):  # False = end, True = start
                    pt_i = pi[0] if end_i else pi[-1]
                    for end_j in (False, True):
                        pt_j = pj[0] if end_j else pj[-1]
                        if pt_i != pt_j:
                            continue

                        ti = _end_tangent(pi, at_start=end_i)
                        tj = _end_tangent(pj, at_start=end_j)
                        dot = ti[0] * tj[0] + ti[1] * tj[1]
                        if dot <= cos_threshold and dot < best_dot:
                            best_dot = dot
                            best_pair = (i, end_i, j, end_j)

        if best_pair is not None:
            i, end_i, j, end_j = best_pair
            pi = polys[i]
            pj = polys[j]

            # Orient pi so the shared vertex is at pi[-1], and pj so it is at pj[0]
            if end_i:
                pi = list(reversed(pi))
            if not end_j:
                pj = list(reversed(pj))

            polys[i] = pi + pj[1:]
            polys.pop(j)
            merged = True

    return polys


def order_polylines_nearest(polylines: List[List[Point]]) -> List[List[Point]]:
    """
    Orders polylines greedily by nearest endpoint to keep stroke travel tidy.
    """
    if len(polylines) <= 1:
        return polylines

    remaining = [list(p) for p in polylines]
    ordered = [remaining.pop(0)]

    while remaining:
        cur_x, cur_y = ordered[-1][-1]
        best_idx = 0
        best_rev = False
        best_dist = float("inf")

        for idx, poly in enumerate(remaining):
            d_start = math.hypot(poly[0][0] - cur_x, poly[0][1] - cur_y)
            if d_start < best_dist:
                best_dist = d_start
                best_idx = idx
                best_rev = False

            d_end = math.hypot(poly[-1][0] - cur_x, poly[-1][1] - cur_y)
            if d_end < best_dist:
                best_dist = d_end
                best_idx = idx
                best_rev = True

        nxt = remaining.pop(best_idx)
        if best_rev:
            nxt.reverse()
        ordered.append(nxt)

    return ordered


# ---------------------------------------------------------------------------
# Step 4: Ramer-Douglas-Peucker (RDP) Polyline Simplification
# ---------------------------------------------------------------------------
def _point_segment_distance(pt: Point, a: Point, b: Point) -> float:
    px, py = pt
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    seg_len_sq = dx * dx + dy * dy
    if seg_len_sq < 1e-12:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / seg_len_sq))
    proj_x = ax + t * dx
    proj_y = ay + t * dy
    return math.hypot(px - proj_x, py - proj_y)


def _rdp_open(points: Sequence[Point], epsilon: float) -> List[Point]:
    if len(points) <= 2:
        return list(points)

    start, end = points[0], points[-1]
    max_dist = -1.0
    max_idx = 0
    for i in range(1, len(points) - 1):
        d = _point_segment_distance(points[i], start, end)
        if d > max_dist:
            max_dist = d
            max_idx = i

    if max_dist > epsilon:
        left = _rdp_open(points[: max_idx + 1], epsilon)
        right = _rdp_open(points[max_idx:], epsilon)
        return left[:-1] + right

    return [start, end]


def simplify_rdp(points: Sequence[Point], epsilon: float) -> List[Point]:
    """
    Applies Ramer-Douglas-Peucker simplification. Properly handles closed loops
    by splitting at the vertex farthest from the loop origin so circles/ovals
    do not collapse.
    """
    if len(points) <= 2:
        return list(points)

    is_closed = (
        math.hypot(points[0][0] - points[-1][0], points[0][1] - points[-1][1]) < 1e-6
    )
    if is_closed and len(points) >= 4:
        p0 = points[0]
        split_idx = max(
            range(1, len(points) - 1),
            key=lambda i: math.hypot(points[i][0] - p0[0], points[i][1] - p0[1]),
        )
        first_half = _rdp_open(points[: split_idx + 1], epsilon)
        second_half = _rdp_open(points[split_idx:], epsilon)
        return first_half[:-1] + second_half

    return _rdp_open(points, epsilon)


# ---------------------------------------------------------------------------
# Step 5: Coordinate Mapping & KVG Binary Encoding / Decoding
# ---------------------------------------------------------------------------
def map_pixel_to_kvg(
    r: int,
    c: int,
    union_bbox: Tuple[int, int, int, int],
    margin: float = 0.75,
) -> Point:
    """
    Maps a raster pixel (row, col) into KVG glyph coordinates [0..16] x [0..20]
    using uniform scaling derived from the global font union bounding box.
    """
    min_x, min_y, max_x, max_y = union_bbox
    union_w = max(1.0, float(max_x - min_x))
    union_h = max(1.0, float(max_y - min_y))

    avail_w = GLYPH_W - 2.0 * margin
    avail_h = GLYPH_H - 2.0 * margin
    scale = min(avail_w / union_w, avail_h / union_h)

    scaled_w = union_w * scale
    scaled_h = union_h * scale
    off_x = (GLYPH_W - scaled_w) * 0.5
    off_y = (GLYPH_H - scaled_h) * 0.5

    x = (c - min_x) * scale + off_x
    y = (r - min_y) * scale + off_y
    return (x, y)


def _to_q12_4(val: float) -> int:
    q = int(round(val * Q12_4_SCALE))
    return max(-32768, min(32767, q))


def encode_kvg_glyph(polylines: Sequence[Sequence[Point]]) -> Tuple[bytes, int]:
    """
    Encodes a list of polylines into KVG binary format:
      - Header (4 bytes): b'K', b'V', width(u8=16), height(u8=20)
      - 0x01 MOVE_TO (int16_le x, int16_le y)
      - 0x02 LINE_TO (int16_le x, int16_le y)
      - 0xFF END

    Returns:
      (encoded_bytes, total_point_count)
    """
    buf = bytearray()
    buf.extend(KVG_MAGIC)
    buf.append(GLYPH_W)
    buf.append(GLYPH_H)

    total_points = 0

    for poly in polylines:
        if not poly:
            continue

        q_pts: List[Tuple[int, int]] = []
        for x, y in poly:
            qp = (_to_q12_4(x), _to_q12_4(y))
            if not q_pts or q_pts[-1] != qp:
                q_pts.append(qp)

        if len(q_pts) == 1:
            # Ensure isolated dots (e.g., '.', ':', '!') render at least 1 pixel
            x0, y0 = q_pts[0]
            q_pts.append((min(32767, x0 + 6), y0))

        x0, y0 = q_pts[0]
        buf.append(OP_MOVE_TO)
        buf.extend(struct.pack("<hh", x0, y0))
        total_points += 1

        for x, y in q_pts[1:]:
            buf.append(OP_LINE_TO)
            buf.extend(struct.pack("<hh", x, y))
            total_points += 1

    buf.append(OP_END)
    return bytes(buf), total_points


def decode_kvg_glyph(data: bytes) -> List[List[Point]]:
    """
    Decodes KVG binary bytecode back into float polylines for faithful preview
    verification.
    """
    if len(data) < 5 or data[0:2] != KVG_MAGIC:
        raise ValueError("Invalid KVG glyph header.")

    idx = 4
    polylines: List[List[Point]] = []
    current: List[Point] = []

    while idx < len(data):
        op = data[idx]
        idx += 1

        if op == OP_END:
            break
        elif op == OP_MOVE_TO:
            if current:
                polylines.append(current)
            qx, qy = struct.unpack_from("<hh", data, idx)
            idx += 4
            current = [(qx / Q12_4_SCALE, qy / Q12_4_SCALE)]
        elif op == OP_LINE_TO:
            qx, qy = struct.unpack_from("<hh", data, idx)
            idx += 4
            current.append((qx / Q12_4_SCALE, qy / Q12_4_SCALE))
        else:
            raise ValueError(f"Unknown KVG opcode: 0x{op:02X}")

    if current:
        polylines.append(current)

    return polylines


# ---------------------------------------------------------------------------
# Step 6: C Header Generation
# ---------------------------------------------------------------------------
def _c_char_label(code: int) -> str:
    ch = chr(code)
    if ch == "\\":
        return "backslash"
    if ch == " ":
        return "SPACE"
    return f"'{ch}'"


def write_c_header(
    output_path: Path,
    glyph_blobs: Dict[int, bytes],
    glyph_point_counts: Dict[int, int],
    source_font_name: str,
) -> Tuple[int, int]:
    """
    Writes `kvg_font_spacemono_stroke.h` matching the exact KVG font structs.

    Returns:
      (bytecode_bytes, estimated_total_flash_bytes)
    """
    lines: List[str] = []
    total_bytecode = sum(len(b) for b in glyph_blobs.values())

    lines.append("/*")
    lines.append(f" * {output_path.name}")
    lines.append(" * Auto-generated single-stroke KVG vector font header.")
    lines.append(f" * Source font : {source_font_name}")
    lines.append(f" * ASCII range : {FIRST_CHAR}..{FIRST_CHAR + CHAR_COUNT - 1} ({CHAR_COUNT} glyphs)")
    lines.append(f" * Glyph box   : {GLYPH_W}x{GLYPH_H} (Q12.4 fixed-point, line_height={LINE_HEIGHT})")
    lines.append(f" * Bytecode    : {total_bytecode} bytes")
    lines.append(" */")
    lines.append("")
    lines.append("#ifndef KVG_FONT_SPACEMONO_STROKE_H")
    lines.append("#define KVG_FONT_SPACEMONO_STROKE_H")
    lines.append("")
    lines.append("#include <stdint.h>")
    lines.append("")
    lines.append("#ifndef KVG_FONT_TYPES_DEFINED")
    lines.append("#define KVG_FONT_TYPES_DEFINED")
    lines.append("typedef struct {")
    lines.append("    const uint8_t *data;")
    lines.append("    uint16_t       len;")
    lines.append("    uint8_t        advance;")
    lines.append("} kvg_glyph_t;")
    lines.append("")
    lines.append("typedef struct {")
    lines.append("    const char        *name;")
    lines.append("    uint8_t            first_char; // 32")
    lines.append("    uint8_t            char_count; // 64")
    lines.append("    uint8_t            line_height; // 22")
    lines.append("    const kvg_glyph_t *glyphs;")
    lines.append("} kvg_font_t;")
    lines.append("#endif /* KVG_FONT_TYPES_DEFINED */")
    lines.append("")

    # Emit individual glyph bytecode arrays
    for code in range(FIRST_CHAR, FIRST_CHAR + CHAR_COUNT):
        blob = glyph_blobs[code]
        pts = glyph_point_counts[code]
        label = _c_char_label(code)
        lines.append(
            f"/* ASCII {code:02d} ({label}) - {len(blob)} bytes, {pts} pts */"
        )
        lines.append(f"static const uint8_t kvg_sm_glyph_{code:02d}[{len(blob)}] = {{")
        for i in range(0, len(blob), 12):
            chunk = ", ".join(f"0x{b:02X}" for b in blob[i : i + 12])
            comma = "," if i + 12 < len(blob) else ""
            lines.append(f"    {chunk}{comma}")
        lines.append("};")
        lines.append("")

    # Emit glyph lookup table
    lines.append(
        f"static const kvg_glyph_t kvg_font_spacemono_stroke_glyphs[{CHAR_COUNT}] = {{"
    )
    for code in range(FIRST_CHAR, FIRST_CHAR + CHAR_COUNT):
        blob = glyph_blobs[code]
        label = _c_char_label(code)
        comma = "," if code < FIRST_CHAR + CHAR_COUNT - 1 else ""
        lines.append(
            f"    {{ kvg_sm_glyph_{code:02d}, {len(blob):3d}u, {GLYPH_ADVANCE:2d}u }}{comma} /* {code:02d} {label} */"
        )
    lines.append("};")
    lines.append("")

    # Emit top-level font descriptor
    lines.append("static const kvg_font_t kvg_font_spacemono_stroke = {")
    lines.append('    "SpaceMono-Stroke",')
    lines.append(f"    {FIRST_CHAR}u,")
    lines.append(f"    {CHAR_COUNT}u,")
    lines.append(f"    {LINE_HEIGHT}u,")
    lines.append("    kvg_font_spacemono_stroke_glyphs")
    lines.append("};")
    lines.append("")
    lines.append("#endif /* KVG_FONT_SPACEMONO_STROKE_H */")
    lines.append("")

    output_path.write_text("\n".join(lines), encoding="utf-8")

    # STM32 (32-bit ARM Cortex-M) Flash estimate:
    #   - kvg_glyph_t: 4-byte ptr + 2-byte len + 1-byte advance + 1-byte pad = 8 bytes * 64
    #   - kvg_font_t : 4-byte name ptr + 3 bytes + 1 pad + 4-byte glyphs ptr = 12 bytes
    #   - name string: len("SpaceMono-Stroke") + 1 = 17 bytes
    table_overhead = CHAR_COUNT * 8 + 12 + len("SpaceMono-Stroke") + 1
    return total_bytecode, total_bytecode + table_overhead


# ---------------------------------------------------------------------------
# Step 7: Contact-Sheet PNG Preview (Decoded from KVG Bytecode)
# ---------------------------------------------------------------------------
def render_preview_png(
    output_path: Path,
    glyph_blobs: Dict[int, bytes],
    glyph_point_counts: Dict[int, int],
) -> None:
    """
    Renders `preview_single_stroke.png` by decoding the actual KVG binary
    buffers. Includes an 8x8 magnified contact sheet plus native OLED-scale
    text samples at the bottom.
    """
    cols = 8
    rows = 8
    zoom = 5
    glyph_px_w = GLYPH_W * zoom  # 80
    glyph_px_h = GLYPH_H * zoom  # 100
    cell_pad_x = 14
    cell_pad_top = 22
    cell_pad_bot = 20
    cell_w = glyph_px_w + 2 * cell_pad_x
    cell_h = glyph_px_h + cell_pad_top + cell_pad_bot

    header_h = 44
    sample_strip_h = 120
    img_w = cols * cell_w
    img_h = header_h + rows * cell_h + sample_strip_h

    bg_color = (12, 16, 22)
    cell_bg = (18, 24, 34)
    grid_color = (34, 46, 62)
    box_color = (44, 58, 76)
    stroke_color = (72, 235, 255)
    vertex_color = (255, 180, 64)
    text_color = (180, 196, 214)
    dim_color = (110, 130, 150)

    img = Image.new("RGB", (img_w, img_h), bg_color)
    draw = ImageDraw.Draw(img)
    ui_font = ImageFont.load_default()

    total_bytes = sum(len(b) for b in glyph_blobs.values())
    avg_pts = sum(glyph_point_counts.values()) / max(1, CHAR_COUNT)
    draw.text(
        (14, 14),
        (
            f"KVG Single-Stroke Font Preview (SpaceMono) | "
            f"ASCII 32..95 | Box {GLYPH_W}x{GLYPH_H} Q12.4 | "
            f"Bytecode: {total_bytes} B | Avg: {avg_pts:.1f} pts/glyph"
        ),
        fill=text_color,
        font=ui_font,
    )

    # 8x8 Contact Sheet
    for idx in range(CHAR_COUNT):
        code = FIRST_CHAR + idx
        r = idx // cols
        c = idx % cols
        x0 = c * cell_w
        y0 = header_h + r * cell_h

        draw.rectangle([x0 + 2, y0 + 2, x0 + cell_w - 3, y0 + cell_h - 3], fill=cell_bg, outline=grid_color)

        gx = x0 + cell_pad_x
        gy = y0 + cell_pad_top
        draw.rectangle([gx, gy, gx + glyph_px_w, gy + glyph_px_h], outline=box_color)

        # Top cell label: ASCII code & character
        ch_disp = "SP" if code == 32 else chr(code)
        draw.text((x0 + 8, y0 + 6), f"{code:02d} [{ch_disp}]", fill=text_color, font=ui_font)

        # Decode KVG bytecode and draw vectors
        polylines = decode_kvg_glyph(glyph_blobs[code])
        for poly in polylines:
            pts = [(gx + px * zoom, gy + py * zoom) for px, py in poly]
            if len(pts) >= 2:
                draw.line(pts, fill=stroke_color, width=2)
            for vx, vy in pts:
                draw.ellipse([vx - 1.5, vy - 1.5, vx + 1.5, vy + 1.5], fill=vertex_color)

        # Bottom cell metadata: bytes & points
        b_len = len(glyph_blobs[code])
        p_cnt = glyph_point_counts[code]
        draw.text((x0 + 8, y0 + cell_h - 15), f"{b_len}B / {p_cnt}pt", fill=dim_color, font=ui_font)

    # Bottom Strip: Native 1x (16x20) & Compact 0.5x (8x10) OLED Legibility Test
    strip_y = header_h + rows * cell_h
    draw.line([(0, strip_y), (img_w, strip_y)], fill=grid_color, width=2)
    draw.text(
        (14, strip_y + 8),
        "OLED Scale Verification (top: 1.0x = 16x20 px, bottom: 0.5x = 8x10 px):",
        fill=dim_color,
        font=ui_font,
    )

    def draw_kvg_string(text: str, start_x: float, start_y: float, scale: float, width: int) -> None:
        cursor_x = start_x
        for ch in text.upper():
            code = ord(ch)
            if FIRST_CHAR <= code < FIRST_CHAR + CHAR_COUNT:
                polys = decode_kvg_glyph(glyph_blobs[code])
                for poly in polys:
                    pts = [
                        (cursor_x + px * scale, start_y + py * scale)
                        for px, py in poly
                    ]
                    if len(pts) >= 2:
                        draw.line(pts, fill=(240, 250, 255), width=width)
            cursor_x += GLYPH_ADVANCE * scale

    draw_kvg_string("STM32 KVG VECTOR FONT 0123456789 !@#$%&*()", 16, strip_y + 28, 1.0, 1)
    draw_kvg_string("ABCDEFGHIJKLMNOPQRSTUVWXYZ []/\\+-=_<>?:;.,", 16, strip_y + 56, 1.0, 1)
    draw_kvg_string("COMPACT 0.5X OLED 128X64: HELLO STM32! 123.45V [OK] 60FPS", 16, strip_y + 90, 0.5, 1)

    img.save(output_path)


# ---------------------------------------------------------------------------
# Main Conversion Pipeline
# ---------------------------------------------------------------------------
def convert_font(
    ttf_path: Path,
    header_out: Path,
    preview_out: Path,
    render_size: int = 128,
    rdp_epsilon: float = 0.32,
    spur_len: int = 5,
    merge_angle: float = 32.0,
) -> None:
    print(f"Loading font: {ttf_path}")
    bitmaps, union_bbox = rasterize_all_glyphs(ttf_path, render_size=render_size)

    glyph_blobs: Dict[int, bytes] = {}
    glyph_point_counts: Dict[int, int] = {}

    for code in range(FIRST_CHAR, FIRST_CHAR + CHAR_COUNT):
        binary = bitmaps[code]
        adj = build_skeleton_graph(binary)
        prune_short_spurs(adj, max_spur_len=spur_len)

        raw_polys = trace_polylines(adj)
        merged_polys = merge_collinear_polylines(raw_polys, max_bend_deg=merge_angle)

        # Map from raster pixel coordinates to KVG float space [0..16] x [0..20]
        kvg_polys: List[List[Point]] = []
        for poly in merged_polys:
            mapped = [map_pixel_to_kvg(r, c, union_bbox) for r, c in poly]
            simplified = simplify_rdp(mapped, epsilon=rdp_epsilon)
            kvg_polys.append(simplified)

        ordered_polys = order_polylines_nearest(kvg_polys)
        blob, pt_count = encode_kvg_glyph(ordered_polys)

        glyph_blobs[code] = blob
        glyph_point_counts[code] = pt_count

    bytecode_bytes, total_flash_bytes = write_c_header(
        output_path=header_out,
        glyph_blobs=glyph_blobs,
        glyph_point_counts=glyph_point_counts,
        source_font_name=ttf_path.name,
    )
    render_preview_png(
        output_path=preview_out,
        glyph_blobs=glyph_blobs,
        glyph_point_counts=glyph_point_counts,
    )

    non_empty_pts = [glyph_point_counts[c] for c in range(FIRST_CHAR + 1, FIRST_CHAR + CHAR_COUNT)]
    print("-" * 56)
    print(f"Generated C header : {header_out.resolve()}")
    print(f"Generated preview  : {preview_out.resolve()}")
    print(f"Glyphs encoded     : {CHAR_COUNT} (ASCII {FIRST_CHAR}..{FIRST_CHAR + CHAR_COUNT - 1})")
    print(
        f"Points per glyph   : min={min(non_empty_pts)}, "
        f"avg={sum(non_empty_pts)/len(non_empty_pts):.1f}, "
        f"max={max(non_empty_pts)}"
    )
    print(f"KVG bytecode size  : {bytecode_bytes} bytes")
    print(f"Total Flash size   : {total_flash_bytes} bytes (bytecode + tables/struct)")
    print("-" * 56)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Convert a monospace .ttf font into a single-stroke KVG C header."
    )
    parser.add_argument(
        "ttf",
        nargs="?",
        default="SpaceMono-Regular.ttf",
        type=Path,
        help="Path to the input .ttf font (default: SpaceMono-Regular.ttf)",
    )
    parser.add_argument(
        "-o",
        "--output",
        default="kvg_font_spacemono_stroke.h",
        type=Path,
        help="Output C header file path (default: kvg_font_spacemono_stroke.h)",
    )
    parser.add_argument(
        "-p",
        "--preview",
        default="preview_single_stroke.png",
        type=Path,
        help="Output PNG preview path (default: preview_single_stroke.png)",
    )
    parser.add_argument(
        "--render-size",
        type=int,
        default=128,
        help="Rasterization height in pixels before thinning (default: 128)",
    )
    parser.add_argument(
        "--epsilon",
        type=float,
        default=0.32,
        help="RDP simplification tolerance in KVG units (default: 0.32)",
    )
    parser.add_argument(
        "--spur-len",
        type=int,
        default=5,
        help="Max skeleton spur length in px to prune at junctions (default: 5)",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    try:
        convert_font(
            ttf_path=args.ttf,
            header_out=args.output,
            preview_out=args.preview,
            render_size=args.render_size,
            rdp_epsilon=args.epsilon,
            spur_len=args.spur_len,
        )
    except Exception as exc:
        sys.stderr.write(f"Error: {exc}\n")
        sys.exit(1)


if __name__ == "__main__":
    main()