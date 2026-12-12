/* Host-only observation. The cartridge build never includes this header. */
#ifndef P4_MAKER_LAYOUT_H
#define P4_MAKER_LAYOUT_H
#define p4_ui_text p4_maker_original_ui_text
#include "p4/presentation.h"
#undef p4_ui_text

void p4_maker_layout_begin(const p4_game_surface_t *surface, const char *title);
unsigned p4_maker_layout_end(void);
void p4_maker_layout_counts(uint32_t counts[3]);
int p4_maker_layout_text_before(const p4_game_surface_t *surface,
                               const char *text, size_t max_chars);
void p4_maker_layout_text_after(const p4_game_surface_t *surface);

static inline void p4_ui_text(p4_game_surface_t *surface, int x, int y,
                               const char *text, uint16_t color,
                               unsigned height, size_t max_chars)
{
    const int observe = p4_maker_layout_text_before(surface, text, max_chars);
    p4_maker_original_ui_text(surface, x, y, text, color, height, max_chars);
    if (observe) p4_maker_layout_text_after(surface);
}
#endif
