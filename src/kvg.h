/**
 * KVG — Kazehara Vector Graphics Engine (v1.0)
 * Minimal, dependency-free C99 vector rasterizer for embedded displays.
 *
 * Binary format (little-endian):
 *   Header (4 bytes): 'K', 'V', width (u8), height (u8)
 *   Opcodes (Q12.4 signed int16 coordinates, 1/16 px resolution):
 *     0x01 MOVE_TO  (x, y)
 *     0x02 LINE_TO  (x, y)
 *     0x03 QUAD_TO  (cx, cy, x, y)
 *     0x04 CUBIC_TO (c1x, c1y, c2x, c2y, x, y)
 *     0x05 CLOSE
 *     0xFF END
 */
#pragma once

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define KVG_OP_MOVE  0x01
#define KVG_OP_LINE  0x02
#define KVG_OP_QUAD  0x03
#define KVG_OP_CUBIC 0x04
#define KVG_OP_CLOSE 0x05
#define KVG_OP_END   0xFF

#ifndef KVG_BEZIER_STEPS
#define KVG_BEZIER_STEPS 8
#endif

/** Platform line-drawing callback (implemented by SSD1306, ST7789, Adafruit_GFX, PC, etc.). */
typedef void (*kvg_line_fn)(int16_t x0, int16_t y0, int16_t x1, int16_t y1, void *ctx);

/** Vector glyph descriptor inside a KVG font. */
typedef struct {
    const uint8_t *data;    /**< Pointer to KVG byte stream (NULL for whitespace). */
    uint16_t       len;     /**< Length of KVG byte stream in bytes. */
    uint8_t        advance; /**< Horizontal advance in native glyph units. */
} kvg_glyph_t;

/** Vector font family descriptor (1 header per family, scalable to any size & angle). */
typedef struct {
    const char        *name;
    uint8_t            first_char; /**< Usually 32 (' '). */
    uint8_t            char_count; /**< Usually 95 (ASCII 32..126). */
    uint8_t            line_height;
    const kvg_glyph_t *glyphs;
} kvg_font_t;

/**
 * Draw a KVG vector stream with separate X/Y scaling (supports mirroring and 3D flip).
 */
void kvg_draw_ex(const uint8_t *kvg, uint32_t len,
                 float cx, float cy,
                 float scale_x, float scale_y,
                 float angle_rad, float reveal,
                 kvg_line_fn draw_line, void *ctx);

/** Convenience wrapper for uniform scaling. */
void kvg_draw(const uint8_t *kvg, uint32_t len,
              float cx, float cy,
              float scale, float angle_rad, float reveal,
              kvg_line_fn draw_line, void *ctx);

/**
 * Draw a null-terminated ASCII string using a compiled KVG vector font.
 */
void kvg_draw_text(const kvg_font_t *font, const char *text,
                   float x, float y,
                   float scale, float angle_rad, float reveal,
                   kvg_line_fn draw_line, void *ctx);

#ifdef __cplusplus
}
#endif
