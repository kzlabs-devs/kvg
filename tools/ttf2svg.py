"""
Convert any TrueType/OpenType (.ttf/.otf) font string into an SVG <path>
using fontTools and stream it to the STM32 OLED as KVG!
"""
from pathlib import Path
from typing import Optional

from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont

from send_svg import send_svg_to_stm32

DEFAULT_FONT = Path(
    r"H:\_IA_Generated\_Proyecto_agente\Kazehara_Core\vault\shared\fonts\mono\ShareTechMono\ShureTechMonoNerdFont-Regular.ttf"
)


def ttf_text_to_svg(text: str, font_path: Path = DEFAULT_FONT) -> str:
    font = TTFont(str(font_path))
    cmap = font.getBestCmap()
    glyph_set = font.getGlyphSet()
    upm = font["head"].unitsPerEm
    ascent = font["OS/2"].sTypoAscender

    cursor_x = 0.0
    paths = []

    for ch in text:
        code = ord(ch)
        gname = cmap.get(code)
        if not gname or gname not in glyph_set:
            cursor_x += upm * 0.5
            continue
        glyph = glyph_set[gname]
        pen = SVGPathPen(glyph_set)
        # Flip Y axis (font Y goes up, SVG Y goes down) and translate by cursor_x
        tpen = TransformPen(pen, (1, 0, 0, -1, cursor_x, ascent))
        glyph.draw(tpen)
        d = pen.getCommands()
        if d.strip():
            paths.append(f'<path d="{d}"/>')
        cursor_x += glyph.width

    vb_w = max(100.0, cursor_x)
    vb_h = float(upm)
    return f'<svg viewBox="0 0 {vb_w:.1f} {vb_h:.1f}" xmlns="http://www.w3.org/2000/svg">' + "".join(paths) + "</svg>"


if __name__ == "__main__":
    svg = ttf_text_to_svg("00:25")
    res = send_svg_to_stm32(svg, anim_mode=1, port="COM5")
    print(res)
