"""
Send any SVG file or raw SVG string live to the STM32 NUCLEO-F401RE OLED via ST-Link Virtual COM Port.
"""
import argparse
import json
import struct
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

import serial
import serial.tools.list_ports

from svg2kvg import compile_svg_to_kvg

HISTORY_DIR = Path(__file__).resolve().parent.parent / "history"
HISTORY_DIR.mkdir(parents=True, exist_ok=True)


def find_stlink_port() -> Optional[str]:
    ports = list(serial.tools.list_ports.comports())
    for p in ports:
        desc = f"{p.description} {p.manufacturer}".lower()
        if "stlink" in desc or "stmicro" in desc or "virtual com" in desc:
            return p.device
    return ports[0].device if ports else None


def send_svg_to_stm32(svg_source: str, anim_mode: int = 1, port: Optional[str] = None, baud: int = 115200) -> dict:
    p = Path(svg_source)
    if p.exists() and p.is_file():
        svg_text = p.read_text(encoding="utf-8")
    else:
        svg_text = svg_source

    kvg = compile_svg_to_kvg(svg_text)
    if len(kvg) > 2048:
        raise ValueError(f"KVG demasiado grande ({len(kvg)} bytes > 2048).")

    target_port = port or find_stlink_port()
    if not target_port:
        raise RuntimeError("No se encontró ningún puerto COM activo.")

    packet = bytes([0xAA, 0x55, anim_mode & 0xFF]) + struct.pack("<H", len(kvg)) + kvg

    with serial.Serial(target_port, baudrate=baud, timeout=1.0) as ser:
        ser.reset_input_buffer()
        ser.write(packet)
        ser.flush()
        time.sleep(0.08)
        reply = ser.read(32).decode(errors="ignore").strip()

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    svg_out = HISTORY_DIR / f"{ts}_anim{anim_mode}.svg"
    kvg_out = HISTORY_DIR / f"{ts}_anim{anim_mode}.kvg"
    svg_out.write_text(svg_text, encoding="utf-8")
    kvg_out.write_bytes(kvg)
    with (HISTORY_DIR / "index.jsonl").open("a", encoding="utf-8") as f:
        f.write(
            json.dumps(
                {
                    "timestamp": ts,
                    "anim_mode": anim_mode,
                    "kvg_bytes": len(kvg),
                    "svg_file": svg_out.name,
                    "kvg_file": kvg_out.name,
                    "reply": reply,
                },
                ensure_ascii=False,
            )
            + "\n"
        )

    return {
        "ok": "KVG_OK" in reply,
        "port": target_port,
        "kvg_bytes": len(kvg),
        "anim_mode": anim_mode,
        "reply": reply or "(sin respuesta)",
        "archived_svg": str(svg_out),
        "archived_kvg": str(kvg_out),
    }


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("svg", help="Ruta a archivo .svg o texto SVG")
    ap.add_argument("--anim", type=int, default=1, help="0=estático, 1=reveal+respira, 2=respira+inclina, 3=latido")
    ap.add_argument("--port", default=None, help="Puerto COM (auto si se omite)")
    args = ap.parse_args()
    print(send_svg_to_stm32(args.svg, anim_mode=args.anim, port=args.port))
