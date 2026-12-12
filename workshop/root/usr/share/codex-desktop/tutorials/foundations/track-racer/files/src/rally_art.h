/* Draw packed sprites with signed, clipped destination coordinates. */
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include "p4/game.h"
#include <string.h>
#include "rally_pixels.h"
#include "rally_harbor.h"

static void rally_blit(p4_game_surface_t *surface, int cx, int bottom_y,
                       int width, int height, const uint16_t *texels,
                       int tex_w, int tex_h, bool mirror) {
    if (width <= 0 || height <= 0) return;
    const int left = cx - width / 2;
    const int top = bottom_y - height;
    const int first_x = left < 0 ? -left : 0;
    const int first_y = top < 0 ? -top : 0;
    const int last_x = left + width > surface->width ? (int)surface->width - left : width;
    const int last_y = top + height > surface->height ? (int)surface->height - top : height;
    if (first_x >= last_x || first_y >= last_y) return;

    /* Every row of a billboard samples the same columns. Build the clipped
       mapping once, including mirror direction, before walking any texels. */
    uint16_t source_x[P4_GAME_SURFACE_HIGH_RES_WIDTH];
    const int step = tex_w / width;
    const int fraction = tex_w % width;
    int u = first_x * tex_w / width;
    int remainder = first_x * tex_w % width;
    const int visible = last_x - first_x;
    for (int x = 0; x < visible; ++x) {
        source_x[x] = (uint16_t)(mirror ? tex_w - 1 - u : u);
        u += step;
        remainder += fraction;
        if (remainder >= width) {
            remainder -= width;
            ++u;
        }
    }
    for (int y = first_y; y < last_y; ++y) {
        const uint16_t *row = texels + (y * tex_h / height) * tex_w;
        uint16_t *out = surface->pixels + (size_t)(top + y) * surface->stride_pixels + (left + first_x);
        for (int x = 0; x < visible; ++x) {
            const uint16_t color = row[source_x[x]];
            if (color != 0xf81fU) out[x] = color;
        }
    }
}

static inline void rally_sprite(p4_game_surface_t *surface, int cx, int bottom_y,
                                int width, int height, bool is_star, bool mirror) {
    if (is_star)
        rally_blit(surface, cx, bottom_y, width, height, rally_star, RALLY_STAR_W, RALLY_STAR_H, mirror);
    else
        rally_blit(surface, cx, bottom_y, width, height, rally_driver, RALLY_DRIVER_W, RALLY_DRIVER_H, mirror);
}

static inline void rally_pacer(p4_game_surface_t *surface, int cx, int bottom_y,
                               int width, int height, bool blue) {
    if (blue)
        rally_blit(surface, cx, bottom_y, width, height, rally_hare, RALLY_HARE_W, RALLY_HARE_H, false);
    else
        rally_blit(surface, cx, bottom_y, width, height, rally_frog, RALLY_FROG_W, RALLY_FROG_H, false);
}

static inline void rally_third_racer(p4_game_surface_t *surface, int cx, int bottom_y,
                                     int width, int height) {
    rally_blit(surface, cx, bottom_y, width, height, rally_raccoon, RALLY_RACCOON_W, RALLY_RACCOON_H, false);
}

/* Called on the native 768x480 RGB565 race surface. Overscan lets the distant
   harbor drift through bends without wrapping the lighthouse across the sky. */
static inline void rally_panorama(p4_game_surface_t *surface, int x_shift) {
    const int shift = x_shift < -56 ? -56 : x_shift > 56 ? 56 : x_shift;
    const int width = surface->width < 768 ? surface->width : 768;
    for (int y = 0; y < 150 && y < surface->height; ++y) {
        memcpy(surface->pixels + (size_t)y * surface->stride_pixels,
               &rally_harbor[y][56 - shift], (size_t)width * sizeof(uint16_t));
    }
}
