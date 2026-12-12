/* Observe actual SDK title pixels and actually painted standard controls.
 * All drawing is delegated unchanged to the pinned SDK. Host simulator only. */
#include <stdint.h>
#include <string.h>
#include "p4/input.h"
#include "p4_maker_layout.h"

enum { WIDTH = 768, HEIGHT = 480, BOX_W = 52 * WIDTH / 320,
       BOX_H = 24 * HEIGHT / 200, RIGHT_X = 268 * WIDTH / 320,
       BOX_PIXELS = BOX_W * BOX_H };
static p4_game_surface_t watched;
static int active;
static const char *expected_title;
static unsigned control_depth, title_ink, controls_painted;
static uint16_t text_before[2][BOX_PIXELS], controls_before[2][BOX_PIXELS];
static uint32_t totals[3]; /* frames, matching title calls, frames with controls */

void __real_p4_draw_clear(p4_game_surface_t *, uint16_t);
void __real_p4_draw_text(p4_game_surface_t *, int, int, const char *,
                        uint16_t, unsigned, size_t);
void __real_p4_game_draw_standard_controls(p4_game_surface_t *,
                                          uint16_t, uint16_t, uint32_t);

static int on_surface(const p4_game_surface_t *surface)
{
    return active && surface && surface->pixels == watched.pixels &&
           surface->width == WIDTH && surface->height == HEIGHT &&
           surface->stride_pixels == watched.stride_pixels;
}

static unsigned char lower(unsigned char c)
{ return c >= 'A' && c <= 'Z' ? (unsigned char)(c + ('a' - 'A')) : c; }

static int is_title(const char *text, size_t max_chars)
{
    if (!text || !expected_title) return 0;
    /* A complete displayed descriptor title, ignoring ASCII case only.
     * Do not classify arbitrary captions, control labels, or partial strings. */
    for (size_t i = 0; i <= 15; ++i) {
        const unsigned char want = (unsigned char)expected_title[i];
        const unsigned char got = i < max_chars ? (unsigned char)text[i] : 0;
        if (lower(want) != lower(got)) return 0;
        if (!want) return i != 0;
    }
    return 0;
}

static void snapshot(uint16_t saved[2][BOX_PIXELS])
{
    for (unsigned side = 0; side < 2; ++side) {
        const unsigned x = side ? RIGHT_X : 0;
        for (unsigned y = 0; y < BOX_H; ++y)
            memcpy(saved[side] + y * BOX_W,
                   watched.pixels + y * watched.stride_pixels + x,
                   BOX_W * sizeof(uint16_t));
    }
}

static unsigned changed(uint16_t saved[2][BOX_PIXELS])
{
    unsigned result = 0;
    for (unsigned side = 0; side < 2; ++side) {
        const unsigned x = side ? RIGHT_X : 0;
        for (unsigned y = 0; y < BOX_H; ++y)
            if (memcmp(saved[side] + y * BOX_W,
                       watched.pixels + y * watched.stride_pixels + x,
                       BOX_W * sizeof(uint16_t)) != 0) {
                result |= 1U << side;
                break;
            }
    }
    return result;
}

void p4_maker_layout_begin(const p4_game_surface_t *surface, const char *title)
{
    active = surface && p4_surface_valid(surface) &&
             surface->width == WIDTH && surface->height == HEIGHT;
    if (active) watched = *surface;
    expected_title = title;
    title_ink = controls_painted = control_depth = 0;
    ++totals[0];
}

unsigned p4_maker_layout_end(void)
{
    const unsigned result = title_ink & controls_painted;
    if (controls_painted) ++totals[2];
    active = 0;
    expected_title = NULL;
    return result;
}

void p4_maker_layout_counts(uint32_t counts[3])
{ memcpy(counts, totals, sizeof(totals)); }

int p4_maker_layout_text_before(const p4_game_surface_t *surface,
                               const char *text, size_t max_chars)
{
    if (!on_surface(surface) || control_depth || !is_title(text, max_chars))
        return 0;
    ++totals[1];
    snapshot(text_before);
    return 1;
}

void p4_maker_layout_text_after(const p4_game_surface_t *surface)
{
    if (on_surface(surface)) title_ink |= changed(text_before);
}

void __wrap_p4_draw_text(p4_game_surface_t *surface, int x, int y,
                         const char *text, uint16_t color,
                         unsigned scale, size_t max_chars)
{
    const int observe = p4_maker_layout_text_before(surface, text, max_chars);
    __real_p4_draw_text(surface, x, y, text, color, scale, max_chars);
    if (observe) p4_maker_layout_text_after(surface);
}

void __wrap_p4_draw_clear(p4_game_surface_t *surface, uint16_t color)
{
    __real_p4_draw_clear(surface, color);
    if (on_surface(surface)) title_ink = controls_painted = 0;
}

void __wrap_p4_game_draw_standard_controls(p4_game_surface_t *surface,
                                           uint16_t color, uint16_t active_color,
                                           uint32_t held_buttons)
{
    const int observe = on_surface(surface);
    if (observe) snapshot(controls_before);
    ++control_depth;
    __real_p4_game_draw_standard_controls(surface, color, active_color, held_buttons);
    --control_depth;
    if (observe) controls_painted |= changed(controls_before);
}
