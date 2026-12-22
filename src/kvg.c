#include "kvg.h"
#include <math.h>
#include <string.h>

static int16_t _kvg_read_i16(const uint8_t *p) {
    return (int16_t)((uint16_t)p[0] | ((uint16_t)p[1] << 8));
}

static void _kvg_xform(float px, float py, float src_cx, float src_cy,
                       float dst_cx, float dst_cy,
                       float scale_x, float scale_y,
                       float cos_a, float sin_a,
                       int16_t *ox, int16_t *oy) {
    float dx = (px - src_cx) * scale_x;
    float dy = (py - src_cy) * scale_y;
    float rx = dx * cos_a - dy * sin_a + dst_cx;
    float ry = dx * sin_a + dy * cos_a + dst_cy;
    *ox = (int16_t)lroundf(rx);
    *oy = (int16_t)lroundf(ry);
}

static uint32_t _kvg_count_segments(const uint8_t *kvg, uint32_t len) {
    uint32_t segs = 0;
    uint32_t i = 4;
    while (i < len) {
        uint8_t op = kvg[i++];
        if (op == KVG_OP_END) break;
        if (op == KVG_OP_MOVE)       { i += 4; }
        else if (op == KVG_OP_LINE)  { i += 4; segs += 1; }
        else if (op == KVG_OP_QUAD)  { i += 8; segs += KVG_BEZIER_STEPS; }
        else if (op == KVG_OP_CUBIC) { i += 12; segs += KVG_BEZIER_STEPS; }
        else if (op == KVG_OP_CLOSE) { segs += 1; }
        else break;
    }
    return segs;
}

void kvg_draw_ex(const uint8_t *kvg, uint32_t len,
                 float cx, float cy,
                 float scale_x, float scale_y,
                 float angle_rad, float reveal,
                 kvg_line_fn draw_line, void *ctx) {
    if (!kvg || !draw_line || len < 5 || kvg[0] != 'K' || kvg[1] != 'V') return;

    float src_cx = (float)kvg[2] * 0.5f;
    float src_cy = (float)kvg[3] * 0.5f;
    float cos_a = cosf(angle_rad);
    float sin_a = sinf(angle_rad);

    uint32_t total_segs = _kvg_count_segments(kvg, len);
    if (reveal < 0.0f) reveal = 0.0f;
    if (reveal > 1.0f) reveal = 1.0f;
    uint32_t max_segs = (uint32_t)lroundf((float)total_segs * reveal);
    uint32_t drawn = 0;

    float cur_x = 0.0f, cur_y = 0.0f;
    float sub_x = 0.0f, sub_y = 0.0f;
    uint32_t i = 4;

    while (i < len && drawn < max_segs) {
        uint8_t op = kvg[i++];
        if (op == KVG_OP_END) break;

        if (op == KVG_OP_MOVE && i + 4 <= len) {
            cur_x = (float)_kvg_read_i16(&kvg[i]) / 16.0f;
            cur_y = (float)_kvg_read_i16(&kvg[i + 2]) / 16.0f;
            sub_x = cur_x;
            sub_y = cur_y;
            i += 4;
        } else if (op == KVG_OP_LINE && i + 4 <= len) {
            float nx = (float)_kvg_read_i16(&kvg[i]) / 16.0f;
            float ny = (float)_kvg_read_i16(&kvg[i + 2]) / 16.0f;
            i += 4;
            int16_t x0, y0, x1, y1;
            _kvg_xform(cur_x, cur_y, src_cx, src_cy, cx, cy, scale_x, scale_y, cos_a, sin_a, &x0, &y0);
            _kvg_xform(nx, ny, src_cx, src_cy, cx, cy, scale_x, scale_y, cos_a, sin_a, &x1, &y1);
            draw_line(x0, y0, x1, y1, ctx);
            cur_x = nx;
            cur_y = ny;
            drawn++;
        } else if (op == KVG_OP_QUAD && i + 8 <= len) {
            float qx = (float)_kvg_read_i16(&kvg[i]) / 16.0f;
            float qy = (float)_kvg_read_i16(&kvg[i + 2]) / 16.0f;
            float nx = (float)_kvg_read_i16(&kvg[i + 4]) / 16.0f;
            float ny = (float)_kvg_read_i16(&kvg[i + 6]) / 16.0f;
            i += 8;
            float px = cur_x, py = cur_y;
            for (int s = 1; s <= KVG_BEZIER_STEPS && drawn < max_segs; s++) {
                float t = (float)s / (float)KVG_BEZIER_STEPS;
                float u = 1.0f - t;
                float bx = u * u * cur_x + 2.0f * u * t * qx + t * t * nx;
                float by = u * u * cur_y + 2.0f * u * t * qy + t * t * ny;
                int16_t x0, y0, x1, y1;
                _kvg_xform(px, py, src_cx, src_cy, cx, cy, scale_x, scale_y, cos_a, sin_a, &x0, &y0);
                _kvg_xform(bx, by, src_cx, src_cy, cx, cy, scale_x, scale_y, cos_a, sin_a, &x1, &y1);
                draw_line(x0, y0, x1, y1, ctx);
                px = bx;
                py = by;
                drawn++;
            }
            cur_x = nx;
            cur_y = ny;
        } else if (op == KVG_OP_CUBIC && i + 12 <= len) {
            float c1x = (float)_kvg_read_i16(&kvg[i]) / 16.0f;
            float c1y = (float)_kvg_read_i16(&kvg[i + 2]) / 16.0f;
            float c2x = (float)_kvg_read_i16(&kvg[i + 4]) / 16.0f;
            float c2y = (float)_kvg_read_i16(&kvg[i + 6]) / 16.0f;
            float nx  = (float)_kvg_read_i16(&kvg[i + 8]) / 16.0f;
            float ny  = (float)_kvg_read_i16(&kvg[i + 10]) / 16.0f;
            i += 12;
            float px = cur_x, py = cur_y;
            for (int s = 1; s <= KVG_BEZIER_STEPS && drawn < max_segs; s++) {
                float t = (float)s / (float)KVG_BEZIER_STEPS;
                float u = 1.0f - t;
                float bx = u * u * u * cur_x + 3.0f * u * u * t * c1x + 3.0f * u * t * t * c2x + t * t * t * nx;
                float by = u * u * u * cur_y + 3.0f * u * u * t * c1y + 3.0f * u * t * t * c2y + t * t * t * ny;
                int16_t x0, y0, x1, y1;
                _kvg_xform(px, py, src_cx, src_cy, cx, cy, scale_x, scale_y, cos_a, sin_a, &x0, &y0);
                _kvg_xform(bx, by, src_cx, src_cy, cx, cy, scale_x, scale_y, cos_a, sin_a, &x1, &y1);
                draw_line(x0, y0, x1, y1, ctx);
                px = bx;
                py = by;
                drawn++;
            }
            cur_x = nx;
            cur_y = ny;
        } else if (op == KVG_OP_CLOSE) {
            int16_t x0, y0, x1, y1;
            _kvg_xform(cur_x, cur_y, src_cx, src_cy, cx, cy, scale_x, scale_y, cos_a, sin_a, &x0, &y0);
            _kvg_xform(sub_x, sub_y, src_cx, src_cy, cx, cy, scale_x, scale_y, cos_a, sin_a, &x1, &y1);
            draw_line(x0, y0, x1, y1, ctx);
            cur_x = sub_x;
            cur_y = sub_y;
            drawn++;
        } else {
            break;
        }
    }
}

void kvg_draw(const uint8_t *kvg, uint32_t len,
              float cx, float cy,
              float scale, float angle_rad, float reveal,
              kvg_line_fn draw_line, void *ctx) {
    kvg_draw_ex(kvg, len, cx, cy, scale, scale, angle_rad, reveal, draw_line, ctx);
}

void kvg_draw_text(const kvg_font_t *font, const char *text,
                   float x, float y,
                   float scale, float angle_rad, float reveal,
                   kvg_line_fn draw_line, void *ctx) {
    if (!font || !font->glyphs || !text || !draw_line) return;

    size_t n = strlen(text);
    if (n == 0) return;

    if (reveal < 0.0f) reveal = 0.0f;
    if (reveal > 1.0f) reveal = 1.0f;

    float cos_a = cosf(angle_rad);
    float sin_a = sinf(angle_rad);
    float cursor = 0.0f;
    float total_chars = (float)n;

    for (size_t idx = 0; idx < n; idx++) {
        uint8_t ch = (uint8_t)text[idx];
        if (ch < font->first_char || ch >= (uint8_t)(font->first_char + font->char_count)) {
            continue;
        }
        const kvg_glyph_t *g = &font->glyphs[ch - font->first_char];

        float start_t = (float)idx / total_chars;
        float end_t = (float)(idx + 1) / total_chars;
        float g_reveal = 0.0f;
        if (reveal >= end_t) g_reveal = 1.0f;
        else if (reveal > start_t) g_reveal = (reveal - start_t) / (end_t - start_t);

        if (g->data && g->len > 0 && g_reveal > 0.0f) {
            float g_cx = x + (cursor + (float)g->advance * 0.5f) * scale * cos_a;
            float g_cy = y + (cursor + (float)g->advance * 0.5f) * scale * sin_a;
            kvg_draw_ex(g->data, g->len, g_cx, g_cy, scale, scale, angle_rad, g_reveal, draw_line, ctx);
        }
        cursor += (float)g->advance;
    }
}
