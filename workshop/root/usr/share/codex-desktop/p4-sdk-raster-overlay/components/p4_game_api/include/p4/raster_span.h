// SPDX-License-Identifier: MIT
#ifndef P4_RASTER_SPAN_H
#define P4_RASTER_SPAN_H
#include <stddef.h>
#include <stdint.h>
/* Internal raster primitive: callers already validated/clipped this contiguous
 * RGB565 span. No surface pointer survives this call or its current lease. */
static inline void p4_raster_fill_span(uint16_t *pixel, size_t count, uint16_t color)
{
    if (count == 0U) return;
#if defined(__GNUC__) || defined(__clang__)
    if (((uintptr_t)pixel & 3U) != 0U) {
        *pixel++ = color;
        --count;
    }
    typedef uint32_t pixel_pair_t __attribute__((__may_alias__));
    pixel_pair_t *pairs = (pixel_pair_t *)(void *)pixel;
    const uint32_t pair = (uint32_t)color | ((uint32_t)color << 16U);
    const size_t pair_count = count / 2U;
    pixel_pair_t *const end = pairs + pair_count;
    if (pair_count != 0U) {
        do { *pairs++ = pair; } while (pairs != end);
    }
    if ((count & 1U) != 0U) *(uint16_t *)(void *)pairs = color;
#else
    do { *pixel++ = color; } while (--count != 0U);
#endif
}
#endif
