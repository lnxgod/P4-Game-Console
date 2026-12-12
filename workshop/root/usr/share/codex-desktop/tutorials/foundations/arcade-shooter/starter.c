/* Star Patrol: clear one six-robot sector or fly all three for a medal. */
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
#include "p4/game.h"
#include "p4/draw.h"
#include "p4/presentation.h"
#include "choices.h"
#include "patrol_sprites.h"
#include "patrol_backdrop.h"

/* These are the first remix knobs. Speeds are pixels per second. */
#define ENEMY_COUNT 6U
#define PLAYER_SHOT_COUNT 8U
#define ENEMY_SHOT_COUNT 4U
#define PLAYER_SPEED 440U
#define PLAYER_SHOT_SPEED 620U
#define ENEMY_SHOT_SPEED 135U
#define ENEMY_SPEED 28U
#define FIRE_INTERVAL_MS 240U
#define ENEMY_FIRE_INTERVAL_MS 1100U
#define HIT_GRACE_MS 1100U
#define PLAYER_HEARTS 3U
#define SECTOR_COUNT 3U
#define SCOUT_CYCLE_MS 4900U
#define SCOUT_WARNING_MS 560U
#define SCOUT_DIVE_MS 1800U

enum { PLAYER_Y = 390, ENEMY_Y = 140, ENEMY_HALF_WIDTH = 22, ENEMY_HALF_HEIGHT = 14 };
typedef enum { READY, PLAY, PAUSED, WON, LOST } phase_t;
typedef struct { int32_t x, y, drift; bool active; } shot_t;
typedef struct {
    phase_t phase;
    int32_t player_x, enemy_offset;
    int32_t enemy_direction;
    unsigned score, hearts, enemy_cursor, sector, badges, previous_badges;
    int burst_x, burst_y;
    uint32_t burst_ms, badge_flash;
    uint32_t clock, fire_wait, enemy_fire_wait, hit_grace;
    bool touching, aimed, enemies[ENEMY_COUNT];
    int aim_x;
    shot_t shots[PLAYER_SHOT_COUNT], enemy_shots[ENEMY_SHOT_COUNT];
} shooter_state_t;

static int32_t step_q8(unsigned speed, uint32_t dt) {
    return (int32_t)((speed * dt * 256U) / 1000U);
}
/* The two marked scouts dip into a readable arc. Tag one on its dive for a medal. */
static bool scout(unsigned i) { return i == 1U || i == 4U; }
static uint32_t scout_time(const shooter_state_t *s, unsigned i) {
    return (s->clock % SCOUT_CYCLE_MS + (i == 1U ? 0U : SCOUT_CYCLE_MS / 2U)) % SCOUT_CYCLE_MS;
}
static unsigned dive_depth(const shooter_state_t *s, unsigned i) {
    if (!scout(i)) return 0U;
    uint32_t t = scout_time(s, i);
    if (t <= SCOUT_WARNING_MS || t >= SCOUT_WARNING_MS + SCOUT_DIVE_MS) return 0U;
    t -= SCOUT_WARNING_MS;
    uint32_t leg = t <= SCOUT_DIVE_MS / 2U ? t : SCOUT_DIVE_MS - t;
    return (unsigned)(leg * (86U + 18U * s->sector) / (SCOUT_DIVE_MS / 2U));
}
static int enemy_x(const shooter_state_t *s, unsigned i) {
    int bend = (int)dive_depth(s, i) / 3;
    return 114 + (int)i * 108 + (int)(s->enemy_offset / 256) + (i == 1U ? bend : -bend);
}
/* Three pairs arrive through separate gates. The white gate announces the next pair. */
static uint32_t arrival(const shooter_state_t *s, unsigned i) {
    return (i / 2U) * (3100U - 240U * s->sector);
}
static bool in_play(const shooter_state_t *s, unsigned i) {
    return s->enemies[i] && s->clock >= arrival(s, i);
}
static int enemy_y(const shooter_state_t *s, unsigned i) {
    int stagger = s->sector == 1U ? (i % 2U == 0U ? -24 : 22) :
                  s->sector == 2U ? (i == 2U || i == 3U ? 30 : -8) : 0;
    uint32_t enters = arrival(s, i);
    int entry_rise = enters && s->clock >= enters && s->clock - enters < 480U ?
                     (int)((480U - (s->clock - enters)) * 78U / 480U) : 0;
    return ENEMY_Y + stagger + (int)dive_depth(s, i) - entry_rise;
}
static unsigned next_firer(const shooter_state_t *s) {
    for (unsigned step = 0U; step < ENEMY_COUNT; ++step) {
        unsigned i = (s->enemy_cursor + step) % ENEMY_COUNT;
        if (in_play(s, i)) return i;
    }
    return ENEMY_COUNT;
}
static bool close_x(int32_t a, int32_t b, int32_t reach) {
    int32_t difference = a - b;
    return difference >= -reach && difference <= reach;
}
static uint32_t countdown(uint32_t value, uint32_t dt) {
    return value > dt ? value - dt : 0U;
}
static void reset(shooter_state_t *s) {
    memset(s, 0, sizeof(*s));
    s->phase = READY;
    s->player_x = 384 * 256;
    s->enemy_direction = 1;
    s->hearts = PLAYER_HEARTS;
    s->enemy_fire_wait = ENEMY_FIRE_INTERVAL_MS;
    for (unsigned i = 0U; i < ENEMY_COUNT; i++) s->enemies[i] = true;
}
static void tone(p4_game_context_t *ctx, uint16_t note) {
    (void)p4_game_play_tone(ctx, note, 70U, 3U, P4_WAVE_TRIANGLE);
}
static bool game_start(p4_game_context_t *ctx) {
    if (ctx == NULL || ctx->state == NULL || ctx->state_bytes < sizeof(shooter_state_t)) return false;
    reset(ctx->state);
    return true;
}
static void fire(shooter_state_t *s) {
    for (unsigned i = 0U; i < PLAYER_SHOT_COUNT; i++) {
        if (!s->shots[i].active) {
            s->shots[i] = (shot_t){ .x = s->player_x, .y = (PLAYER_Y - 22) * 256, .active = true };
            s->fire_wait = FIRE_INTERVAL_MS;
            return;
        }
    }
}
static void enemy_fire(shooter_state_t *s) {
    unsigned enemy = next_firer(s);
    if (enemy == ENEMY_COUNT) return;
    s->enemy_cursor = (enemy + 1U) % ENEMY_COUNT;
    for (unsigned i = 0U; i < ENEMY_SHOT_COUNT; ++i) {
        if (!s->enemy_shots[i].active) {
            int x = enemy_x(s, enemy), y = enemy_y(s, enemy) + ENEMY_HALF_HEIGHT;
            int speed = (int)ENEMY_SHOT_SPEED + (int)s->sector * 16;
            int32_t drift = s->aimed ? (int32_t)(s->aim_x - x) * speed * 256 / (PLAYER_Y - y) : 0;
            s->enemy_shots[i] = (shot_t){ .x = (int32_t)x * 256, .y = (int32_t)y * 256,
                                          .drift = drift, .active = true };
            return;
        }
    }
}
static p4_game_result_t game_update(p4_game_context_t *ctx, const p4_game_input_t *in, uint32_t elapsed) {
    if (ctx == NULL || ctx->state == NULL || in == NULL) return P4_GAME_ERROR;
    shooter_state_t *s = ctx->state;
    bool touching = in->touch_valid && in->touch_count > 0U;
    /* Direct aiming owns each touch gesture through release, including the
       SDK's synthesized controller buttons from every simultaneous touch. */
    p4_game_input_t semantic_input = *in;
    if (touching || s->touching) {
        semantic_input.held = semantic_input.pressed = semantic_input.released = 0U;
    }
    in = &semantic_input;
    bool tapped = touching && !s->touching;
    s->touching = touching;
    if ((in->pressed & P4_BUTTON_BACK) != 0U ||
        (tapped && in->touches[0].x < 52U && in->touches[0].y < 25U)) return P4_GAME_EXIT_TO_LAUNCHER;
    if (s->phase != PLAY && s->phase != PAUSED) {
        bool next = s->phase == WON && s->sector + 1U < SECTOR_COUNT &&
                    ((in->pressed & P4_BUTTON_B) != 0U ||
                     (tapped && in->touches[0].x >= 163U && in->touches[0].x <= 268U &&
                      in->touches[0].y >= 122U && in->touches[0].y <= 151U));
        if (next || (in->pressed & (P4_BUTTON_A | P4_BUTTON_START)) != 0U || tapped) {
            unsigned sector = s->sector, banked = s->previous_badges;
            if (next) { sector++; banked += s->badges; }
            else if (s->phase == WON && sector + 1U == SECTOR_COUNT) { sector = 0U; banked = 0U; }
            reset(s);
            s->sector = sector; s->previous_badges = banked;
            s->phase = PLAY; s->touching = touching;
            tone(ctx, next ? 784U : 523U);
        }
        return P4_GAME_CONTINUE;
    }
    if ((in->pressed & P4_BUTTON_START) != 0U ||
        (tapped && in->touches[0].x >= 272U && in->touches[0].y < 25U)) {
        s->phase = s->phase == PLAY ? PAUSED : PLAY;
        return P4_GAME_CONTINUE;
    }
    if (s->phase == PAUSED) {
        if ((in->pressed & P4_BUTTON_A) != 0U || tapped) s->phase = PLAY;
        return P4_GAME_CONTINUE;
    }
    uint32_t dt = elapsed > 50U ? 50U : elapsed;
    s->clock += dt;
    s->burst_ms = countdown(s->burst_ms, dt);
    s->badge_flash = countdown(s->badge_flash, dt);
    s->fire_wait = countdown(s->fire_wait, dt);
    s->enemy_fire_wait = countdown(s->enemy_fire_wait, dt);
    s->hit_grace = countdown(s->hit_grace, dt);
    bool touch_move = touching && in->touches[0].y >= 25U;
    if (touch_move) {
        unsigned touch_x = in->touches[0].x > 319U ? 319U : in->touches[0].x;
        s->player_x = (int32_t)(touch_x * 768U * 256U / 320U);
    }
    else {
        if ((in->held & P4_BUTTON_LEFT) != 0U) s->player_x -= step_q8(PLAYER_SPEED, dt);
        if ((in->held & P4_BUTTON_RIGHT) != 0U) s->player_x += step_q8(PLAYER_SPEED, dt);
    }
    if (s->player_x < 40 * 256) s->player_x = 40 * 256;
    if (s->player_x > 728 * 256) s->player_x = 728 * 256;
    s->enemy_offset += s->enemy_direction * step_q8(ENEMY_SPEED + 9U * s->sector, dt);
    if (s->enemy_offset >= 42 * 256) { s->enemy_offset = 42 * 256; s->enemy_direction = -1; }
    if (s->enemy_offset <= -42 * 256) { s->enemy_offset = -42 * 256; s->enemy_direction = 1; }
    if (s->fire_wait == 0U && (((in->held | in->pressed) & P4_BUTTON_A) != 0U || touch_move)) fire(s);
    for (unsigned i = 0U; i < PLAYER_SHOT_COUNT; i++) {
        shot_t *shot = &s->shots[i];
        if (!shot->active) continue;
        int32_t old_y = shot->y;
        shot->y -= step_q8(PLAYER_SHOT_SPEED, dt);
        for (unsigned j = 0U; j < ENEMY_COUNT; j++) {
            int y = enemy_y(s, j);
            if (in_play(s, j) && close_x(shot->x, (int32_t)enemy_x(s, j) * 256, (ENEMY_HALF_WIDTH + 3) * 256) &&
                old_y >= (y - ENEMY_HALF_HEIGHT) * 256 && shot->y <= (y + ENEMY_HALF_HEIGHT) * 256) {
                bool tagged_dive = dive_depth(s, j) >= 30U;
                s->enemies[j] = false; shot->active = false; s->score++;
                s->burst_x = enemy_x(s, j); s->burst_y = y; s->burst_ms = 240U;
                if (tagged_dive) { s->badges++; s->badge_flash = 900U; }
                tone(ctx, tagged_dive ? 1175U : (uint16_t)(600U + s->score * 40U));
                if (s->score == ENEMY_COUNT) s->phase = WON;
                break;
            }
        }
        if (shot->y < 65 * 256) shot->active = false;
    }
    if (s->phase != PLAY) return P4_GAME_CONTINUE;
    /* Lock the player's lane when the warning appears. Moving afterwards dodges it. */
    if (next_firer(s) == ENEMY_COUNT) {
        s->aimed = false;
        s->enemy_fire_wait = ENEMY_FIRE_INTERVAL_MS;
    }
    if (!s->aimed && s->enemy_fire_wait <= 520U) {
        s->aim_x = (int)(s->player_x / 256);
        s->aimed = true;
    }
    if (s->enemy_fire_wait == 0U) {
        enemy_fire(s);
        s->aimed = false;
        s->enemy_fire_wait = ENEMY_FIRE_INTERVAL_MS - s->sector * 145U;
    }
    for (unsigned i = 0U; i < ENEMY_SHOT_COUNT; i++) {
        shot_t *shot = &s->enemy_shots[i];
        if (!shot->active) continue;
        int32_t old_y = shot->y;
        shot->y += step_q8(ENEMY_SHOT_SPEED + s->sector * 16U, dt);
        shot->x += shot->drift * (int32_t)dt / 1000;
        if (close_x(shot->x, s->player_x, 25 * 256) && old_y <= (PLAYER_Y + 15) * 256 && shot->y >= (PLAYER_Y - 15) * 256) {
            shot->active = false;
            if (s->hit_grace == 0U) {
                if (s->hearts > 0U) s->hearts--;
                s->hit_grace = HIT_GRACE_MS; tone(ctx, 165U);
                if (s->hearts == 0U) { s->phase = LOST; break; }
            }
        }
        if (shot->y > 425 * 256) shot->active = false;
    }
    return P4_GAME_CONTINUE;
}

static void text(p4_game_surface_t *surface, int x, int y, const char *str, unsigned size, uint16_t color) {
    p4_ui_text(surface, x, y, str, color, size, 48U);
}
static void centered(p4_game_surface_t *surface, int y, const char *str, unsigned size, uint16_t color) {
    text(surface, (768 - p4_ui_text_width(str, size, 48U)) / 2, y, str, size, color);
}
/* Game API v1 cartridges do not import printf/snprintf. Ten decimal digits
   cover each unsigned counter; the three numbers and labels fit hud[48]. */
static char *append_number(char *output, unsigned value) {
    char digits[10]; unsigned count = 0U;
    do { digits[count++] = (char)('0' + value % 10U); value /= 10U; } while (value != 0U);
    while (count > 0U) *output++ = digits[--count];
    *output = '\0'; return output;
}
static const char *sector_name(unsigned sector) {
    static const char *const names[SECTOR_COUNT] = {"EMBER REEF", "TWIN MOONS", "VIOLET GATE"};
    return names[sector];
}
static void art(p4_game_surface_t *surface, int x, int y, unsigned frame) {
    p4_ui_sprite(surface, x - HI_ART_W / 2, y - HI_ART_H / 2,
                 HI_ART_W, HI_ART_H, hi_art[frame], HI_ART_W, HI_ART_H, true, 0U);
}
static void star(p4_game_surface_t *surface, int x, int y, uint16_t color) {
    p4_draw_fill_rect(surface, x - 2, y - 8, 4, 16, color);
    p4_draw_fill_rect(surface, x - 7, y - 3, 14, 6, color);
    p4_draw_fill_rect(surface, x - 3, y - 4, 6, 8, color);
}
static void backdrop(p4_game_surface_t *surface, uint32_t clock) {
    p4_draw_fill_rect(surface, 0, 0, 768, 60, 0x0826U);
    p4_draw_fill_rect(surface, 0, 444, 768, 36, 0x0826U);
    for (unsigned y = 0; y < 192U; ++y) {
        uint16_t *row = surface->pixels + (size_t)(60U + 2U * y) * surface->stride_pixels;
        const uint16_t *src = space_backdrop + 384U * y;
        for (unsigned x = 0; x < 384U; ++x) {
            row[2U * x] = src[x];
            row[2U * x + 1U] = src[x];
        }
        memcpy(row + surface->stride_pixels, row, 768U * sizeof(*row));
    }
    for (unsigned i = 0; i < 20U; ++i) {
        int y = 64 + (int)((i * 71U + clock / (25U + 8U * (i % 3U))) % 374U);
        int x = 14 + (int)((i * 137U) % 738U);
        p4_draw_fill_rect(surface, x, y, 2, i % 3U == 0U ? 4 : 2, 0x6bb1U);
    }
}
static void cockpit(p4_game_surface_t *surface, const shooter_state_t *s) {
    p4_ui_round_rect(surface, 8, 8, 112, 45, 10, 0x214bU);
    text(surface, 28, 17, "Home", 23U, 0xffffU);
    p4_ui_round_rect(surface, 650, 8, 110, 45, 10, 0x214bU);
    text(surface, 668, 17, "Pause", 23U, 0xffffU);
    text(surface, 141, 6, sector_name(s->sector), 23U, 0xffffU);
    text(surface, 141, 33, "SIGNAL PATROL", 14U, 0x86fbU);
    char count[32] = "ROBOTS ";
    char *end = append_number(count + (sizeof("ROBOTS ") - 1U), s->score);
    *end++ = '/'; (void)append_number(end, ENEMY_COUNT);
    text(surface, 333, 17, count, 21U, 0xcfffU);
    for (unsigned i = 0; i < PLAYER_HEARTS; ++i) {
        int x = 485 + (int)i * 19;
        uint16_t color = i < s->hearts ? 0x77beU : 0x326bU;
        p4_draw_fill_circle(surface, x, 27, 6, color);
        p4_draw_fill_rect(surface, x - 2, 24, 4, 6, 0x0826U);
    }
    for (unsigned i = 0; i < 2U; ++i)
        star(surface, 579 + (int)i * 25, 28, i < s->badges ? 0xff69U : 0x4a6cU);
    p4_draw_fill_rect(surface, 0, 58, 768, 2, 0x35b7U);
}
static void draw_wave(p4_game_surface_t *surface, const shooter_state_t *s) {
    unsigned firing = next_firer(s);
    for (unsigned i = 0U; i < ENEMY_COUNT; ++i) if (s->enemies[i]) {
        int x = enemy_x(s, i), y = enemy_y(s, i);
        if (!in_play(s, i)) {
            if (arrival(s, i) - s->clock < 850U) {
                int width = 8 + (int)((850U - (arrival(s, i) - s->clock)) / 24U);
                p4_draw_fill_rect(surface, x - width, 65, width * 2, 3, 0x9e9fU);
                p4_draw_fill_rect(surface, x - width, 68, 3, 7, 0x35f9U);
                p4_draw_fill_rect(surface, x + width - 3, 68, 3, 7, 0x35f9U);
            }
            continue;
        }
        bool dive = dive_depth(s, i) >= 30U;
        unsigned animation = (s->clock / 120U + i) % 4U;
        art(surface, x, y, (scout(i) ? 0U : 4U) + animation);
        if (scout(i)) {
            star(surface, x, y - 28, dive ? 0xffffU : 0xff69U);
            if (scout_time(s, i) < SCOUT_WARNING_MS)
                p4_draw_fill_rect(surface, x - 12, y + 22, 24, 2, 0xff89U);
        }
        if (i == firing && s->aimed) {
            /* The reticle and lane marks stay visible with sound turned off. */
            p4_draw_rect(surface, x - 8, y + 17, 16, 12, 0xfce6U);
            for (int mark = y + 38; mark < PLAYER_Y - 12; mark += 23) {
                int lane = x + (s->aim_x - x) * (mark - y - ENEMY_HALF_HEIGHT) /
                               (PLAYER_Y - y - ENEMY_HALF_HEIGHT);
                p4_draw_fill_rect(surface, lane - 1, mark, 3, 5, 0xd4a8U);
            }
            p4_draw_rect(surface, s->aim_x - 16, PLAYER_Y + 17, 32, 5, 0xff27U);
        }
    }
    for (unsigned i = 0U; i < PLAYER_SHOT_COUNT; ++i) if (s->shots[i].active) {
        int x = (int)(s->shots[i].x / 256), y = (int)(s->shots[i].y / 256);
        p4_draw_fill_rect(surface, x - 3, y - 10, 6, 18, 0x24bfU);
        p4_draw_fill_rect(surface, x - 1, y - 10, 2, 15, 0xffffU);
    }
    for (unsigned i = 0U; i < ENEMY_SHOT_COUNT; ++i) if (s->enemy_shots[i].active) {
        int x = (int)(s->enemy_shots[i].x / 256), y = (int)(s->enemy_shots[i].y / 256);
        p4_draw_fill_rect(surface, x - 2, y - 11, 4, 11, 0xed45U);
        p4_draw_fill_circle(surface, x, y, 6, 0xfbc4U);
        p4_draw_fill_circle(surface, x, y, 3, 0xffedU);
    }
    if (s->burst_ms)
        art(surface, s->burst_x, s->burst_y, s->burst_ms > 120U ? 14U : 15U);
    int x = (int)(s->player_x / 256);
    if (!s->hit_grace || (s->clock / 90U) % 3U != 0U)
        art(surface, x, PLAYER_Y, 8U + (s->clock / 100U) % 4U);
    if (s->hit_grace) {
        p4_draw_fill_rect(surface, x - 30, PLAYER_Y + 23, 60, 2, 0xffcfU);
        p4_draw_fill_rect(surface, x - 30, PLAYER_Y + 19, 2, 4, 0xffcfU);
        p4_draw_fill_rect(surface, x + 28, PLAYER_Y + 19, 2, 4, 0xffcfU);
    }
}
static void panel(p4_game_surface_t *surface, const shooter_state_t *s) {
    p4_ui_round_rect(surface, 95, 101, 578, 278, 18, 0x2cb2U);
    p4_ui_round_rect(surface, 97, 103, 574, 274, 16, 0x1089U);
    bool next = s->phase == WON && s->sector + 1U < SECTOR_COUNT;
    const char *headline = s->phase == READY ? GAME_TITLE : s->phase == PAUSED ? "Flight paused" :
        s->phase == LOST ? "Home for repairs" : next ? "Sector clear!" : "Patrol complete!";
    centered(surface, 120, sector_name(s->sector), 15U, 0x86fbU);
    centered(surface, 145, headline, 35U, 0xffffU);
    if (s->phase == WON) {
        char total[24] = "Dive medals: ";
        char *end = append_number(total + (sizeof("Dive medals: ") - 1U), s->previous_badges + s->badges);
        *end++ = '/'; (void)append_number(end, 2U * (s->sector + 1U));
        centered(surface, 206, total, 24U, 0xff8aU);
        centered(surface, 249, next ? "Try this sector again or fly on." : "Earn two medals in each sector for a perfect patrol.", 18U, 0xb6bbU);
    } else {
        centered(surface, 205, s->phase == READY ? "Six robots. Dodge the orange sparks." :
            s->phase == PAUSED ? "Your flight is waiting." : "The glowing lane shows where the next spark goes.", 21U, 0xe71dU);
        centered(surface, 245, s->phase == READY ? "Tag a gold scout on its dive for a medal." :
            s->phase == PAUSED ? "Slide into the gap before the next spark." : "Try a clear lane, then move back to fire.", 19U, 0xff8aU);
    }
    if (next) {
        p4_ui_round_rect(surface, 144, 291, 230, 73, 12, 0x222dU);
        text(surface, 183, 313, "A / Tap: retry", 22U, 0xffffU);
        p4_ui_round_rect(surface, 390, 291, 256, 73, 12, 0x056eU);
        text(surface, 419, 313, "B / Tap: fly on", 22U, 0xffffU);
    } else {
        p4_ui_round_rect(surface, 226, 294, 316, 60, 12, 0x056eU);
        centered(surface, 312, s->phase == READY ? "Tap / A: launch" : s->phase == PAUSED ? "Tap / A: resume" : "Tap / A: retry", 22U, 0xffffU);
    }
}
static bool game_render(p4_game_context_t *ctx, p4_game_surface_t *surface) {
    if (ctx == NULL || ctx->state == NULL || !p4_surface_valid(surface) ||
        surface->width != 768U || surface->height != 480U) return false;
    shooter_state_t *s = ctx->state;
    backdrop(surface, s->clock);
    draw_wave(surface, s);
    cockpit(surface, s);
    centered(surface, 451, s->badge_flash ? "DIVE MEDAL!" : "Arrows + Space: fire     Drag: steer + fire", 19U,
             s->badge_flash ? 0xffebU : 0xcbddU);
    if (s->phase != PLAY) panel(surface, s);
    return true;
}
static void game_stop(p4_game_context_t *ctx) { p4_game_stop_audio(ctx); }
const p4_game_descriptor_t p4_@SLUG@_game = {
    .api_version = P4_GAME_API_VERSION, .launcher_id = LAUNCHER_ID, .id = GAME_ID, .title = GAME_TITLE,
    .subtitle = "NEBULA SIGNAL PATROL", .accent_rgb565 = 0x07ffU,
    .required_capabilities = P4_GAME_CAP_VIDEO | P4_GAME_CAP_CONTROLS | P4_GAME_CAP_VIDEO_HIGH_RES,
    .optional_capabilities = P4_GAME_CAP_AUDIO_TONE, .state_bytes = sizeof(shooter_state_t),
    .start = game_start, .update = game_update, .render = game_render, .stop = game_stop,
};
