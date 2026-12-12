#pragma once
#include "choices.h"
#include "p4/game.h"

/* Old cartridges and recipes use the world's house band. An explicit kit
 * changes articulation and harmony independently of the course and power. */
enum { EVENT_BELLS = 1, EVENT_PULSE = 2, EVENT_PLUCK = 3 };

static inline unsigned event_kit(void) {
    unsigned kit = (weekend_profile.power >> 1U) & 3U;
    if (kit != 0U) return kit;
#if defined(WEEKEND_WORLD_SPACE)
    return EVENT_PULSE;
#elif defined(WEEKEND_WORLD_OCEAN)
    return EVENT_BELLS;
#else
    return EVENT_PLUCK;
#endif
}

static inline void event_note(p4_game_context_t *ctx, uint16_t hz, unsigned length,
                              unsigned late, unsigned level, p4_waveform_t wave) {
    unsigned kit = event_kit();
    if (kit == EVENT_PLUCK) {
        length = length * 3U / 5U;
        hz = (uint16_t)(hz * 3U / 4U);
        wave = P4_WAVE_TRIANGLE;
    } else if (kit == EVENT_PULSE) {
        length = length * 4U / 5U;
        wave = P4_WAVE_SQUARE;
        level = (level + 1U) / 2U;
    } else {
        wave = P4_WAVE_TRIANGLE;
        /* A quiet fifth above the attack leaves the main cue recognizable. */
        if (late < 20U && level >= 4U)
            (void)p4_game_play_tone(ctx, (uint16_t)(hz * 3U / 2U), (uint16_t)(20U-late), 1, wave);
    }
    if (late < length)
        (void)p4_game_play_tone(ctx, hz, (uint16_t)(length-late), (uint8_t)level, wave);
}
