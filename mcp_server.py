import sys
from pathlib import Path
from typing import Optional

import serial.tools.list_ports
from mcp.server.fastmcp import FastMCP

TOOLS_DIR = Path(__file__).resolve().parent / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from send_svg import find_stlink_port, send_svg_to_stm32  # noqa: E402
from text2svg import send_vector_text  # noqa: E402

mcp = FastMCP("kazehara-vector-oled")


@mcp.tool()
def oled_list_ports() -> dict:
    """Lista los puertos COM disponibles y detecta el ST-Link Virtual COM de la NUCLEO."""
    ports = [
        {"device": p.device, "description": p.description, "manufacturer": p.manufacturer}
        for p in serial.tools.list_ports.comports()
    ]
    return {"stlink_auto": find_stlink_port(), "ports": ports}


@mcp.tool()
def oled_send_svg(svg_source: str, anim_mode: int = 1, port: Optional[str] = None) -> dict:
    """
    Compila un SVG (ruta a archivo .svg o código XML <svg>...</svg>) a formato vectorial KVG
    y lo transmite en vivo a la pantalla OLED del STM32 sin reflashear.
    anim_mode: 0=estático, 1=trazado progresivo + respira, 2=respira + inclina, 3=latido.
    """
    try:
        return send_svg_to_stm32(svg_source, anim_mode=anim_mode, port=port)
    except Exception as e:
        return {"ok": False, "error": str(e)}


@mcp.tool()
def oled_send_text(lineas: list[str], con_corazon: bool = True, anim_mode: int = 1, port: Optional[str] = None) -> dict:
    """Convierte un mensaje corto en texto vectorial de un solo trazo y lo escribe en vivo en la OLED del STM32."""
    try:
        return send_vector_text(lineas, add_heart=con_corazon, anim_mode=anim_mode, port=port)
    except Exception as e:
        return {"ok": False, "error": str(e)}


if __name__ == "__main__":
    mcp.run()
