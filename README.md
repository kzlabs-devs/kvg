<p align="center">
  <img src="./assets/kzlabs_logo.png" alt="Kaze Labs — KVG" width="64" height="64" />
</p>

<h1 align="center">KVG — Kazehara Vector Graphics</h1>

<p align="center">
  <b>Compact binary vector engine in pure C99 for STM32.</b><br/>
  SVG compiler · 11 curated single-stroke fonts · Live UART / MCP streaming (zero-flash updates).
</p>

<p align="center">
  <img src="https://img.shields.io/badge/version-1.0.0-D4A034?style=flat-square&labelColor=09090B" alt="Version 1.0.0" />
  <img src="https://img.shields.io/badge/core-C99%20%C2%B7%20zero%20heap-F4F4F5?style=flat-square&labelColor=09090B" alt="Pure C99" />
  <img src="https://img.shields.io/badge/fonts-11%20single--stroke-D4A034?style=flat-square&labelColor=09090B" alt="11 Single-Stroke Fonts" />
  <img src="https://img.shields.io/badge/stream-UART%20%2F%20MCP-D4A034?style=flat-square&labelColor=09090B" alt="UART / MCP" />
  <img src="https://img.shields.io/badge/license-MIT-A1A1AA?style=flat-square&labelColor=09090B" alt="MIT License" />
</p>

<p align="center">
  <a href="https://kzlabs-devs.github.io/kvg-oled-sim/"><b>▶ Try the KVG OLED Browser Simulator</b></a>
</p>

---

## Why KVG?

Instead of storing static `1,024-byte` `PROGMEM` bitmaps (one array per icon, one font file per pixel size), **KVG** stores a compact **binary stroke recipe** (`Q12.4` fixed-point coordinates, `1/16 px` resolution) and rasterizes it on the MCU in real time.

| Metric (`128×64` 1-bit OLED) | Static Bitmap (`PROGMEM`) | **KVG Binary Vector** |
| :--- | :---: | :---: |
| **Single icon (e.g. Kaze Labs logo)** | `1,024 B` | **`357 B`** |
| **Compact vector icon** | `1,024 B` | **`89 B`** (~91% smaller) |
| **Single-stroke font (`ASCII 32..126`, 95 glyphs)** | 1 array *per pixel size* | **`~2.8–7.8 KB`** (any size & angle) |
| **Minimal built-in font (`ASCII 32..95`, 64 glyphs)** | 1 array *per pixel size* | **`1,580 B`** (any size & angle) |
| **Arbitrary rotation / scaling** | Slow / pixelated | Native math (`scale_x`, `scale_y`, `angle`) |
| **Progressive stroke reveal (`0 → 100%`)** | Multiple frames | Single `reveal` float |
| **UART transfer (`115200` baud)** | `~89 ms` / frame (~11 FPS max) | **`~7.7 ms` once**, MCU animates autonomously |

> **Zero dependencies, zero heap:** `src/kvg.h` and `src/kvg.c` depend only on `<stdint.h>`, `<math.h>`, and `<string.h>`. Any display driver (SSD1306 DMA, ST7789, E-Paper, `Adafruit_GFX`, or a PC simulator) plugs in via a single `kvg_line_fn` callback.

---

## Hardware Benchmarks (`SSD1306 128×64`, `I2C1 400 kHz + DMA`)

Measured live via `USART1` (`115200 8N1`) running the real-time **KVG Split-Flap Flip Clock** (`-O0` Debug build, `1,024 B` DMA framebuffer + `6 B` window command per frame, physical I2C ceiling ~`35–38 FPS`):

| MCU | Core | FPU | `HCLK` | Path | **Measured FPS** |
| :--- | :---: | :---: | :---: | :--- | :---: |
| **`STM32G474CEU6`** (WeAct) | Cortex-M4F | Yes | `170 MHz` | `float` (`-O0`) + DMA | **`34.0 – 35.0 FPS`** |
| **`STM32F411CEU6`** (Black Pill) | Cortex-M4F | Yes | `100 MHz` | `float` (`-O0`) + DMA | **`31.5 – 33.0 FPS`** |
| **`CH32V003F4P6`** (WCH EVT)** | **RISC-V2A** | **No** | **`48 MHz`** | **Integer `Q12.4` (no DMA)** | **`30.0 – 30.7 FPS`** |
| **`STM32WB55CGU6`** (WeAct) | Cortex-M4F | Yes | `64 MHz` | `float` (`-O0`) + DMA | **`27.5 – 28.9 FPS`** |
| **`STM32F103C8T6`** (WeAct BluePill+) | Cortex-M3 | No (soft-float) | `72 MHz` | `float` (`-O0`) + DMA | **`19.8 – 20.4 FPS`** |
| **`ATmega328PB`** (Arduino Nano, AVR)* | AVR 8-bit | No | `16 MHz` | Integer `Q12.4` + `PROGMEM` | **`16.0 – 16.6 FPS`** |

> The **hardware FPU** on Cortex-M4F makes a massive difference on the generic `float` path: `STM32WB55 @ 64 MHz` renders **~40% faster** than `STM32F103 @ 72 MHz` despite running `8 MHz` slower, while `G474 @ 170 MHz` saturates the `400 kHz` I2C bus.  
> \* *Arduino Nano (`Wire.h`, `31 B` chunks, no DMA, zero external libs): `16,690 B` Flash (51%) / `1,457 B` SRAM (71%).*  
> \*\* *`CH32V003F4P6` (`ch32-hardware-labs`, single-pass integer `Q12.4` + `cos_q8_lut`, zero `printf`, single continuous I2C transfer): `11,940 B` Flash (72.9%) / `1,332 B` SRAM (65.0%).*

---

## Binary Format (`Q12.4`, Little-Endian)

- **Header (4 bytes):** `'K'`, `'V'`, `width (u8)`, `height (u8)`
- **Opcodes:**
  - `0x01 MOVE_TO (x, y)` — `5 bytes`
  - `0x02 LINE_TO (x, y)` — `5 bytes`
  - `0x03 QUAD_TO (cx, cy, x, y)` — `9 bytes` (subdivided into `KVG_BEZIER_STEPS`, default `8`)
  - `0x04 CUBIC_TO (c1x, c1y, c2x, c2y, x, y)` — `13 bytes`
  - `0x05 CLOSE` — `1 byte`
  - `0xFF END` — `1 byte`

**Recommended complexity budget (`128×64`):** `15–40` instructions (`80–250 B`) for crisp icons, `40–100` (`250–700 B`) for detailed logos/phrases, `2,048 B` default RAM receive buffer.

---

## Repository Layout

```text
kvg/
├── src/
│   ├── kvg.h                 # Public C99 API (callback, transform, font structs)
│   └── kvg.c                 # Dependency-free rasterizer
├── assets/
│   └── kvg_logo.h            # Compiled Kaze Labs logo (357 B default demo)
├── fonts/
│   ├── kvg_font_ems_readability.h        # Clean UI default (min 0.60×)
│   ├── kvg_font_ems_readability_italic.h # Italic UI variant
│   ├── kvg_font_ems_osmotron.h           # Sci-fi / HUD (min 0.65×)
│   ├── kvg_font_ems_delight.h            # Friendly rounded sans
│   ├── kvg_font_ems_nixish.h             # Nixie-inspired technical
│   ├── kvg_font_ems_nixish_italic.h      # Italic Nixie variant
│   ├── kvg_font_ems_pancakes.h           # Casual rounded
│   ├── kvg_font_ems_spacerocks.h         # Geometric retro arcade
│   ├── kvg_font_ems_tech.h               # Technical architectural
│   ├── kvg_font_twin_sans.h              # Compact Hershey-derived sans
│   ├── kvg_font_hershey_sans1.h          # Classic oscilloscope / CAD sans
│   └── kvg_font_stroke.h                 # Minimal fallback (ASCII 32..95, 1,580 B)
├── tools/
│   ├── svg2kvg.py            # SVG -> .kvg binary / C header compiler
│   ├── svgfont_to_kvg.py     # SVG 1.1 single-stroke <font> -> kvg_font_t header
│   ├── gen_stroke_font.py    # Generates kvg_font_stroke.h
│   ├── ttf2svg.py            # TrueType/OpenType (.ttf/.otf) -> SVG paths
│   └── send_svg.py           # Live UART streamer (115200 baud)
└── mcp_server.py             # FastMCP bridge (LLM -> UART -> STM32)
```

---

## Quickstart (C99)

```c
#include "kvg.h"
#include "assets/kvg_logo.h"
#include "fonts/kvg_font_ems_osmotron.h"
#include "fonts/kvg_font_ems_readability.h"

static void my_draw_line(int16_t x0, int16_t y0, int16_t x1, int16_t y1, void *ctx) {
    (void)ctx;
    ssd1306_draw_line(x0, y0, x1, y1, 1);
}

// Draw Kaze Labs logo + scalable single-stroke vector text
// Signature: (buf, len, x, y, scale, angle_rad, reveal_0_to_1, line_cb, ctx)
kvg_draw(
    kvg_logo, sizeof(kvg_logo),
    24.0f, 32.0f, 0.90f, 0.0f, 1.0f,
    my_draw_line, NULL
);

// Signature: (font, text, x, y, scale, angle_rad, reveal_0_to_1, line_cb, ctx)
kvg_draw_text(
    &kvg_font_ems_osmotron, "KAZE LABS",
    50.0f, 24.0f, 0.70f, 0.0f, 1.0f,
    my_draw_line, NULL
);
kvg_draw_text(
    &kvg_font_ems_readability, "KVG Engine v1",
    50.0f, 44.0f, 0.60f, 0.0f, 1.0f,
    my_draw_line, NULL
);
```

## Curated Single-Stroke Font Library

On 1-bit `128×64` OLED displays, outline `.ttf` fonts produce double-wall clumps at small sizes (`≤14 px`), and un-hinted 1-bit bitmaps snap stems unevenly. **KVG** ships with **11 hardware-tested native single-stroke fonts** (full `ASCII 32..126`, 95 glyphs) converted directly from SVG 1.1 `<font>` definitions:

| Header | Style | Notes |
| :--- | :--- | :--- |
| `kvg_font_ems_readability.h` | Clean sans UI | Tested min scale `0.60×` (`12 px` em-box) |
| `kvg_font_ems_osmotron.h` | Sci-fi / HUD | Tested min scale `0.65×` (`13 px` em-box) |
| `kvg_font_ems_readability_italic.h` | Italic sans UI | Companion to `EMS Readability` |
| `kvg_font_ems_delight.h` | Friendly rounded | Crisp lowercase on small OLEDs |
| `kvg_font_ems_nixish.h` | Nixie-inspired | Technical numeric/display style |
| `kvg_font_ems_nixish_italic.h` | Italic Nixie | Companion to `EMS Nixish` |
| `kvg_font_ems_pancakes.h` | Casual rounded | Playful display labels |
| `kvg_font_ems_spacerocks.h` | Geometric retro | Ultra-compact arcade aesthetic |
| `kvg_font_ems_tech.h` | Architectural | Technical blueprint feel |
| `kvg_font_twin_sans.h` | Compact sans | Lightweight Hershey derivative |
| `kvg_font_hershey_sans1.h` | Oscilloscope CAD | Classic single-stroke engineering font |

Only `#include` the font(s) your firmware uses — the remaining headers cost zero Flash.

> **Attribution:** The 11 native single-stroke font headers are converted from the [oskay/svg-fonts](https://gitlab.com/oskay/svg-fonts) collection (**SIL Open Font License** / public domain Hershey derivatives).

## Live Streaming & MCP Quickstart (UART `115200`)

Send any SVG directly to the STM32 over ST-Link Virtual COM Port without reflashing:

```bash
python tools/send_svg.py logo.svg --port COM5 --anim 1
```

**Packet format:**

```text
[0xAA, 0x55, anim_mode, len_lo, len_hi, ...kvg_bytes]  -->  MCU replies "KVG_OK\r\n"
```

| `anim_mode` | Effect on STM32 |
| :---: | :--- |
| `0x00` | Static frame |
| `0x01` | Progressive stroke reveal (`0 → 100%`) + breathe |
| `0x02` | Breathe + subtle tilt |
| `0x03` | Heartbeat / pulse |
| `0x04` | Matrix glitch band shift |
| `0x05` | 3D horizontal flip (`scale_x = cos(θ)`) |

**FastMCP Bridge (`mcp_server.py`):** Exposes three tools so AI agents can drive the OLED live over serial:
- `oled_list_ports()` — Lists active COM ports and auto-detects the ST-Link Virtual COM port.
- `oled_send_svg(svg_source, anim_mode, port)` — Compiles a `.svg` file or raw `<svg>` XML to KVG and streams it to the MCU.
- `oled_send_text(lineas, con_corazon, anim_mode, port)` — Renders short single-stroke vector messages live on the OLED.

## Roadmap

- Fixed-point (`Q16.16`) math path for Cortex-M0/M3 MCUs without FPU
- Hardware cycle benchmarks (`DWT->CYCCNT`) comparing `STM32F401RE` vs `STM32F103`
- Keyframe animation packet over UART (custom easing/scale/angle curves without reflashing)
- Optional polygon fill & viewport clipping
- Additional compiled monospace vector font headers

## License

MIT — © 2026 **Kaze Labs**

---

<p align="center">
  <sub><i>Stealth Black &amp; ENIG Gold — Forged at Kaze Labs.</i></sub>
</p>
