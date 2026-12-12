#pragma once
#include <stdint.h>
#include "event_theme.h"

/* This data-only record is read from the cartridge at play time. The game and
 * its loading metadata remain in their ordinary Console OS format. */
typedef struct {
    char tag[12];
    char package_id[48];
    char title[16];
    uint32_t seed;
    uint32_t power;       /* bit 0: boost; bits 1–2: sound kit */
} weekend_profile_t;
extern const weekend_profile_t weekend_profile;
#define GAME_ID weekend_profile.package_id
#define GAME_TITLE weekend_profile.title
#define LAUNCHER_ID UINT32_C(0x5aed4d31)
#define WEEKEND_BOOST ((weekend_profile.power & 1U) != 0U)

#include "p4/draw.h"
static inline void weekend_shield(p4_game_surface_t *v, int x, int y, int radius)
{
    for (int side = -1; side <= 1; side += 2) {
        p4_draw_fill_rect(v, x + side * radius, y - 8, 3, 15, WEEKEND_INK);
        p4_draw_fill_rect(v, x + side * (radius - 3), y - 14, 3, 7, WEEKEND_INK);
        p4_draw_fill_rect(v, x + side * (radius - 3), y + 7, 3, 7, WEEKEND_INK);
        p4_draw_fill_rect(v, x + side * (radius - 6), y + 14, 3, 5, WEEKEND_INK);
    }
}
