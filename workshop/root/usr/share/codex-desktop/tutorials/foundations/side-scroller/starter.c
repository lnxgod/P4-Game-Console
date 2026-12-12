/* Hop Home. The workshop supplies each child's GAME_TITLE, GAME_ID and theme. */
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
#include "p4/game.h"
#include "p4/draw.h"
#include "p4/presentation.h"
#include "choices.h"
#include "mail_level.h"

/* First remix: change a speed or move a stamp onto a different route. */
#define RUN_SPEED 260
#define JUMP_STRENGTH 620
#define GRAVITY 1700
#define PLAYER_WIDTH 28
#define PLAYER_HEIGHT 36
#define FIXED_STEP_MS 8U
#define FIXED_ONE 256
#define ELEMENTS(a) (sizeof(a) / sizeof((a)[0]))

typedef enum { READY, PLAY, PAUSED, WON, LOST } phase_t;
typedef enum { FX_NONE, FX_LAND, FX_STAMP, FX_FLUTTER, FX_BUMP } event_t;
typedef enum { SOUND_GO, SOUND_JUMP, SOUND_LAND, SOUND_STAMP, SOUND_FLUTTER,
               SOUND_CHECKPOINT, SOUND_BUMP, SOUND_DELIVER } sound_t;
typedef struct {
    phase_t phase;
    int32_t x, y, vy;
    uint32_t clock, accumulator, jump_buffer, coyote, fx_at, checkpoint_clock;
    unsigned stamp_mask, saved_stamps;
    bool grounded, touching, jump_touch, moving, checkpoint, air_mail, saved_air, tailwind;
    int facing, fx_x, fx_y;
    event_t fx;
} scroller_state_t;

static void reset(scroller_state_t *s) {
    memset(s, 0, sizeof(*s));
    s->phase = READY;
    s->x = 40 * FIXED_ONE;
    s->y = (GROUND_Y - PLAYER_HEIGHT) * FIXED_ONE;
    s->grounded = true;
    s->facing = 1;
}
static void begin_run(scroller_state_t *s, bool resume_post) {
    unsigned saved = s->saved_stamps;
    bool saved_air = s->saved_air;
    uint32_t saved_time = s->checkpoint_clock;
    reset(s);
    s->phase = PLAY;
    if (!resume_post) return;
    s->checkpoint = true;
    s->x = CHECKPOINT_X * FIXED_ONE;
    s->stamp_mask = s->saved_stamps = saved;
    s->air_mail = s->saved_air = saved_air;
    s->clock = s->checkpoint_clock = saved_time;
}
static void sound(p4_game_context_t *ctx, sound_t which) {
    static const p4_tone_t cues[] = {
        {523U,90U,3U,P4_WAVE_TRIANGLE}, {660U,65U,3U,P4_WAVE_TRIANGLE},
        {196U,32U,2U,P4_WAVE_TRIANGLE}, {1320U,100U,3U,P4_WAVE_TRIANGLE},
        {988U,88U,3U,P4_WAVE_SQUARE}, {784U,190U,3U,P4_WAVE_TRIANGLE},
        {147U,150U,3U,P4_WAVE_SQUARE}, {1047U,300U,3U,P4_WAVE_TRIANGLE}
    };
    const p4_tone_t *cue = &cues[which];
    (void)p4_game_play_tone(ctx, cue->frequency_hz, cue->duration_ms, cue->volume_step, cue->waveform);
}
static void effect(scroller_state_t *s, event_t fx, int x, int y) {
    s->fx = fx; s->fx_at = s->clock; s->fx_x = x; s->fx_y = y;
}
static uint32_t countdown(uint32_t value) {
    return value > FIXED_STEP_MS ? value - FIXED_STEP_MS : 0U;
}
static bool overlap(int32_t a, int length, int b, int width) {
    return a < (b + width) * FIXED_ONE && a + length * FIXED_ONE > b * FIXED_ONE;
}
static unsigned stamp_count(unsigned mask) {
    unsigned count = 0U;
    while (mask != 0U) { count += mask & 1U; mask >>= 1U; }
    return count;
}
static bool in_tailwind(int x, int feet) {
    for (size_t i = 0U; i < ELEMENTS(express_roofs); i++) {
        const rect_t *roof = &platforms[express_roofs[i]];
        if (x >= roof->x && x < roof->x + roof->w && feet <= roof->y + 1) return true;
    }
    return false;
}
static void tick(p4_game_context_t *ctx, scroller_state_t *s, int direction) {
    s->clock += FIXED_STEP_MS;
    s->coyote = s->grounded ? 80U : countdown(s->coyote);
    if (s->jump_buffer > 0U && (s->coyote > 0U || s->air_mail)) {
        bool flutter = s->coyote == 0U;
        if (flutter) {
            s->air_mail = false;
            effect(s, FX_FLUTTER, s->x / FIXED_ONE + PLAYER_WIDTH / 2, s->y / FIXED_ONE + PLAYER_HEIGHT);
        }
        s->vy = -JUMP_STRENGTH * FIXED_ONE;
        s->grounded = false;
        s->jump_buffer = 0U;
        s->coyote = 0U;
        sound(ctx, flutter ? SOUND_FLUTTER : SOUND_JUMP);
    }
    s->jump_buffer = countdown(s->jump_buffer);
    s->moving = direction != 0;
    s->tailwind = direction > 0 && in_tailwind(s->x / FIXED_ONE + PLAYER_WIDTH / 2,
                                               s->y / FIXED_ONE + PLAYER_HEIGHT);
    int speed = s->tailwind ? RUN_SPEED + 115 : RUN_SPEED;
    s->x += direction * speed * FIXED_ONE * (int32_t)FIXED_STEP_MS / 1000;
    if (direction != 0) s->facing = direction;
    if (s->x < 0) s->x = 0;
    if (s->x > (WORLD_WIDTH - PLAYER_WIDTH) * FIXED_ONE) s->x = (WORLD_WIDTH - PLAYER_WIDTH) * FIXED_ONE;
    int32_t old_feet = s->y + PLAYER_HEIGHT * FIXED_ONE;
    s->vy += GRAVITY * FIXED_ONE * (int32_t)FIXED_STEP_MS / 1000;
    s->y += s->vy * (int32_t)FIXED_STEP_MS / 1000;
    bool was_grounded = s->grounded;
    s->grounded = false;
    int floor = GROUND_Y;
    for (size_t i = 0U; i < ELEMENTS(platforms); i++) {
        const rect_t *p = &platforms[i];
        if (p->x > s->x / FIXED_ONE + PLAYER_WIDTH) break;
        if (p->y < floor && old_feet <= p->y * FIXED_ONE && overlap(s->x, PLAYER_WIDTH, p->x, p->w))
            floor = p->y;
    }
    if (s->vy >= 0 && s->y + PLAYER_HEIGHT * FIXED_ONE >= floor * FIXED_ONE) {
        s->y = (floor - PLAYER_HEIGHT) * FIXED_ONE;
        s->vy = 0;
        s->grounded = true;
        if (!was_grounded) {
            effect(s, FX_LAND, s->x / FIXED_ONE + PLAYER_WIDTH / 2, floor);
            sound(ctx, SOUND_LAND);
        }
    }
    for (size_t i = 0U; i < ELEMENTS(hazards); i++) {
        const rect_t *h = &hazards[i];
        if (h->x > s->x / FIXED_ONE + PLAYER_WIDTH) break;
        if (overlap(s->x, PLAYER_WIDTH, h->x, h->w) && overlap(s->y, PLAYER_HEIGHT, h->y, h->h)) {
            s->phase = LOST;
            effect(s, FX_BUMP, s->x / FIXED_ONE + PLAYER_WIDTH / 2, h->y);
            sound(ctx, SOUND_BUMP);
            return;
        }
    }
    for (size_t i = 0U; i < ELEMENTS(stamps); i++) {
        unsigned bit = 1U << i;
        if ((s->stamp_mask & bit) == 0U && overlap(s->x, PLAYER_WIDTH, stamps[i].x - 13, 26)
                && overlap(s->y, PLAYER_HEIGHT, stamps[i].y - 12, 24)) {
            s->stamp_mask |= bit;
            s->air_mail = true;
            effect(s, FX_STAMP, stamps[i].x, stamps[i].y);
            sound(ctx, SOUND_STAMP);
        }
    }
    if (!s->checkpoint && s->x >= CHECKPOINT_X * FIXED_ONE) {
        s->checkpoint = true;
        s->saved_stamps = s->stamp_mask;
        s->saved_air = s->air_mail;
        s->checkpoint_clock = s->clock;
        sound(ctx, SOUND_CHECKPOINT);
    }
    if (s->x >= GOAL_X * FIXED_ONE) {
        s->phase = WON;
        sound(ctx, SOUND_DELIVER);
    }
}
static bool game_start(p4_game_context_t *ctx) {
    if (ctx == NULL || ctx->state == NULL || ctx->state_bytes < sizeof(scroller_state_t)) return false;
    reset(ctx->state);
    return true;
}
static p4_game_result_t game_update(p4_game_context_t *ctx, const p4_game_input_t *in, uint32_t elapsed) {
    if (ctx == NULL || ctx->state == NULL || ctx->state_bytes < sizeof(scroller_state_t) || in == NULL)
        return P4_GAME_ERROR;
    scroller_state_t *s = ctx->state;
    bool touching = in->touch_valid && in->touch_count > 0U;
    /* The SDK also maps touches to its standard controller buttons. Our own
       touch regions own the gesture through release; do not execute both. */
    p4_game_input_t semantic_input = *in;
    if (touching || s->touching) {
        semantic_input.held = semantic_input.pressed = semantic_input.released = 0U;
    }
    in = &semantic_input;
    bool tapped = touching && !s->touching;
    s->touching = touching;
    bool home = tapped && in->touches[0].y < 24U && in->touches[0].x < 48U;
    bool retry = tapped && in->touches[0].y < 24U && in->touches[0].x >= 228U && in->touches[0].x < 268U;
    bool pause = tapped && in->touches[0].y < 24U && in->touches[0].x >= 268U;
    if ((in->pressed & P4_BUTTON_BACK) != 0U || home) return P4_GAME_EXIT_TO_LAUNCHER;
    if (s->phase == READY || s->phase == WON || s->phase == LOST || retry || (in->pressed & P4_BUTTON_B) != 0U) {
        if ((in->pressed & (P4_BUTTON_A | P4_BUTTON_B | P4_BUTTON_START)) != 0U || tapped) {
            begin_run(s, s->checkpoint && s->phase != WON && s->phase != READY);
            s->touching = touching;
            s->jump_touch = touching && in->touches[0].y >= 174U && in->touches[0].x >= 224U;
            sound(ctx, SOUND_GO);
        }
        return P4_GAME_CONTINUE;
    }
    if ((in->pressed & P4_BUTTON_START) != 0U || pause) {
        s->phase = s->phase == PAUSED ? PLAY : PAUSED;
        return P4_GAME_CONTINUE;
    }
    if (s->phase == PAUSED) {
        if ((in->pressed & P4_BUTTON_A) != 0U || tapped) s->phase = PLAY;
        return P4_GAME_CONTINUE;
    }
    int direction = ((in->held & P4_BUTTON_RIGHT) != 0U ? 1 : 0) -
                    ((in->held & P4_BUTTON_LEFT) != 0U ? 1 : 0);
    bool jump_touch = false;
    if (touching) {
        size_t count = in->touch_count;
        if (count > sizeof(in->touches) / sizeof(in->touches[0])) count = sizeof(in->touches) / sizeof(in->touches[0]);
        for (size_t i = 0U; i < count; i++) {
            if (in->touches[i].y < 174U || in->touches[i].y >= 200U || in->touches[i].x >= 320U) continue;
            if (in->touches[i].x < 58U) direction--;
            else if (in->touches[i].x < 116U) direction++;
            else if (in->touches[i].x >= 224U) jump_touch = true;
        }
    }
    if (direction < -1) direction = -1;
    if (direction > 1) direction = 1;
    if ((in->pressed & (P4_BUTTON_A | P4_BUTTON_UP)) != 0U || (jump_touch && !s->jump_touch)) s->jump_buffer = 120U;
    s->jump_touch = jump_touch;
    s->accumulator += elapsed > P4_GAME_MAX_FRAME_DELTA_MS ? P4_GAME_MAX_FRAME_DELTA_MS : elapsed;
    while (s->accumulator >= FIXED_STEP_MS && s->phase == PLAY) {
        s->accumulator -= FIXED_STEP_MS;
        tick(ctx, s, direction);
    }
    return P4_GAME_CONTINUE;
}
#include "hop_art.h"

static void text(p4_game_surface_t *surface, int x, int y, const char *str, unsigned size, uint16_t color) {
    p4_ui_text(surface, x, y, str, color, size, 64U);
}
static void centered(p4_game_surface_t *surface, int y, const char *str, unsigned size, uint16_t color) {
    text(surface, (768 - p4_ui_text_width(str, size, 64U)) / 2, y, str, size, color);
}
static void button(p4_game_surface_t *surface, int x, int y, int width, const char *label, bool primary) {
    uint16_t color = primary ? 0x2569U : 0x10e6U;
    p4_ui_round_rect(surface, x, y, width, 44, 9, color);
    p4_draw_fill_rect(surface, x + 8, y + 40, width - 16, 2, primary ? 0x8ff3U : 0x32cbU);
    text(surface, x + (width - p4_ui_text_width(label, 20U, 64U)) / 2, y + 10, label, 20U, 0xffffU);
}
static char *append_number(char *output, unsigned value) {
    char digits[10]; unsigned count = 0U;
    do { digits[count++] = (char)('0' + value % 10U); value /= 10U; } while (value != 0U);
    while (count > 0U) *output++ = digits[--count];
    *output = '\0'; return output;
}
/* At most 1 + 12 + 10 + 4 bytes (including the terminator). */
static void stamp_receipt(char line[64], unsigned stamps_found, uint32_t clock, bool tenths) {
    char *end = append_number(line, stamps_found);
    const char label[] = "/7 stamps   ";
    memcpy(end, label, sizeof(label) - 1U);
    end = append_number(end + sizeof(label) - 1U, (unsigned)(clock / 1000U));
    if (tenths) { *end++ = '.'; end = append_number(end, (unsigned)((clock / 100U) % 10U)); }
    *end++ = 's'; *end = '\0';
}
static void draw_hud(p4_game_surface_t *surface, const scroller_state_t *s) {
    int x = s->x / FIXED_ONE;
    unsigned count = stamp_count(s->stamp_mask);
    char line[64];
    button(surface, 8, 7, 100, "Home", false);
    p4_ui_round_rect(surface, 117, 7, 422, 45, 8, 0x10c5U);
    text(surface, 129, 13, neighborhoods[district(x)], 22U, 0xff73U);
    stamp_receipt(line, count, s->clock, false);
    text(surface, 325, 15, line, 18U, 0xd71cU);
    p4_draw_fill_rect(surface, 130, 44, 394, 3, 0x424bU);
    p4_draw_fill_rect(surface, 130, 44, (x * 394) / GOAL_X, 3, 0x8ff3U);
    button(surface, 548, 7, 96, "Retry", false);
    button(surface, 652, 7, 108, "Pause", false);
    button(surface, 8, 426, 128, "LEFT", false);
    button(surface, 144, 426, 128, "RIGHT", false);
    button(surface, 548, 426, 212, "JUMP", true);
    if (s->air_mail) {
        p4_ui_round_rect(surface, 281, 431, 258, 32, 7, 0x10c5U);
        text(surface, 292, 437, "Air mail: jump again in air!", 15U, 0xa7f7U);
    }
    if (s->phase != PLAY) return;
    const char *notice = NULL;
    if (s->checkpoint && s->clock - s->checkpoint_clock < 2000U) notice = "Post saved!";
    else if (s->fx == FX_STAMP && s->clock - s->fx_at < 550U) notice = "Stamp collected!";
    else if (x < 260) notice = "Jump the striped barrier";
    if (notice != NULL) {
        int width = p4_ui_text_width(notice, 16U, 64U) + 24;
        p4_ui_round_rect(surface, (768 - width) / 2, 59, width, 31, 6, 0x10c5U);
        centered(surface, 65, notice, 16U, 0xffd1U);
    }
}
static void draw_overlay(p4_game_surface_t *surface, const scroller_state_t *s) {
    const char *headline = GAME_TITLE;
    const char *eyebrow = "NIGHT MAIL  /  ROUTE 04";
    const char *first = "Carry the last letter to the lighthouse.";
    const char *second = "Take the street or hunt all 7 stamps.";
    const char *action = "Tap or Space to deliver";
    char result[64];
    if (s->phase == READY) {
        p4_ui_round_rect(surface, 39, 100, 690, 251, 14, 0x0863U);
        p4_ui_round_rect(surface, 44, 105, 680, 241, 11, 0x1929U);
        hop_title_art(surface, 59, 129);
        text(surface, 273, 126, eyebrow, 16U, 0x8ff3U);
        unsigned size = 39U;
        while (size > 13U && p4_ui_text_width(headline, size, 64U) > 432) size--;
        text(surface, 271, 157, headline, size, 0xff92U);
        text(surface, 273, 209, first, 18U, 0xffffU);
        text(surface, 273, 237, second, 17U, 0xbefaU);
        text(surface, 273, 263, "Find the tailwind on the high roofs.", 16U, 0xa7f7U);
        p4_ui_round_rect(surface, 268, 291, 418, 39, 8, 0x2569U);
        text(surface, 287, 299, action, 19U, 0xffffU);
        return;
    }
    if (s->phase == PAUSED) {
        eyebrow = "ON A BREAK"; headline = neighborhoods[district(s->x / FIXED_ONE)];
        first = "Arrows to move. Space or Up to jump.";
        second = "A stamp gives one extra jump in the air.";
        action = "Tap or Space to keep going";
    } else if (s->phase == WON) {
        unsigned count = stamp_count(s->stamp_mask);
        eyebrow = count == ELEMENTS(stamps) ? "PERFECT POSTMARK" : "DELIVERY RECEIPT";
        headline = "Letter delivered!";
        stamp_receipt(result, count, s->clock, true);
        first = result;
        second = count == ELEMENTS(stamps) ? "You filled the whole night-shift stamp book!" : "Try the awnings to fill your stamp book.";
        action = "Tap or Space for another delivery";
    } else if (s->phase == LOST) {
        eyebrow = "SPECIAL DELIVERY"; headline = "Parcel bounced!";
        first = "Jump just before the striped barrier.";
        second = s->checkpoint ? "Your stamps are safe at the blue post." : "The first barrier gives you room to practice.";
        action = s->checkpoint ? "Tap or Space to retry from the post" : "Tap or Space to try again";
    }
    p4_ui_round_rect(surface, 108, 98, 552, 254, 14, 0x0863U);
    p4_ui_round_rect(surface, 113, 103, 542, 244, 11, 0x1929U);
    p4_draw_fill_rect(surface, 138, 119, 45, 4, THEME_COLOR);
    p4_draw_fill_rect(surface, 585, 119, 45, 4, THEME_COLOR);
    bool perfect = s->phase == WON && stamp_count(s->stamp_mask) == ELEMENTS(stamps);
    centered(surface, 119, eyebrow, 16U, perfect ? 0xff52U : 0x8ff3U);
    unsigned title_size = 39U;
    while (title_size > 14U && p4_ui_text_width(headline, title_size, 64U) > 505) title_size--;
    centered(surface, 151, headline, title_size, 0xff92U);
    centered(surface, 211, first, 21U, 0xffffU);
    centered(surface, 244, second, 18U, 0xbefaU);
    if (s->phase == WON) {
        for (unsigned i = 0U; i < ELEMENTS(stamps); i++) {
            int x = 311 + (int)i * 22;
            bool earned = (s->stamp_mask & (1U << i)) != 0U;
            p4_draw_fill_rect(surface, x, 267, 15, 11, earned ? 0xff50U : 0x5aabU);
            p4_draw_fill_rect(surface, x + 2, 269, 11, 7, earned ? 0xb485U : 0x1929U);
            if (earned) p4_draw_fill_rect(surface, x + 6, 271, 3, 3, 0xffd7U);
        }
    }
    p4_ui_round_rect(surface, 156, 285, 456, 43, 8, 0x2569U);
    centered(surface, 295, action, 19U, 0xffffU);
}
static bool game_render(p4_game_context_t *ctx, p4_game_surface_t *surface) {
    if (ctx == NULL || ctx->state == NULL || ctx->state_bytes < sizeof(scroller_state_t) ||
        !p4_surface_valid(surface) || surface->width != 768U || surface->height != 480U) return false;
    const scroller_state_t *s = ctx->state;
    int x = s->x / FIXED_ONE, feet = s->y / FIXED_ONE + PLAYER_HEIGHT;
    int camera = x - 250;
    if (camera < 0) camera = 0;
    if (camera > WORLD_WIDTH - 768) camera = WORLD_WIDTH - 768;
    hop_scene(surface, camera, GROUND_Y, s->clock);
    for (size_t i = 0U; i < ELEMENTS(platforms); i++) {
        const rect_t *p = &platforms[i];
        if (p->x > camera + 768) break;
        if (p->x + p->w >= camera) hop_platform(surface, p->x - camera, p->y, p->w, p->h);
    }
    /* The forward chevrons mark the exact ledges that grant the tailwind. */
    for (size_t i = 0U; i < ELEMENTS(express_roofs); i++) {
        const rect_t *p = &platforms[express_roofs[i]];
        int sx = p->x - camera;
        if (sx + p->w < 0 || sx > 768) continue;
        for (int pos = 12; pos + 24 < p->w; pos += 62) {
            for (int k = 0; k < 2; k++) {
                int x0 = sx + pos + 7 * k;
                for (int j = 0; j < 4; j++) {
                    p4_draw_fill_rect(surface, x0 + j, p->y + 5 + j, 3, 1, 0xff92U);
                    p4_draw_fill_rect(surface, x0 + j, p->y + 11 - j, 3, 1, 0xff92U);
                }
            }
        }
    }
    for (size_t i = 0U; i < ELEMENTS(hazards); i++) {
        const rect_t *h = &hazards[i];
        if (h->x > camera + 768) break;
        if (h->x + h->w >= camera) hop_hazard(surface, h->x - camera, GROUND_Y, h->w, h->h, s->clock);
    }
    for (size_t i = 0U; i < ELEMENTS(stamps); i++) {
        int sx = stamps[i].x - camera;
        if ((s->stamp_mask & (1U << i)) == 0U && sx > -24 && sx < 792) hop_mail(surface, sx, stamps[i].y, s->clock);
    }
    if (CHECKPOINT_X - camera > -96 && CHECKPOINT_X - camera < 864)
        hop_checkpoint(surface, CHECKPOINT_X - camera, GROUND_Y, s->checkpoint);
    if (GOAL_X - camera < 880) hop_door(surface, GOAL_X + 14 - camera, GROUND_Y);
    unsigned age = (unsigned)(s->clock - s->fx_at);
    if (s->tailwind && s->phase == PLAY) {
        int shift = (int)((s->clock / 40U) % 9U);
        for (int i = 0; i < 3; i++)
            p4_draw_fill_rect(surface, x - camera - 11 - i * 8 - shift,
                              feet - 12 - i * 7, 9 + 4 * i, 2, 0xa7f7U);
    }
    hop_courier(surface, x - camera + PLAYER_WIDTH / 2, feet, s->facing,
                s->phase == LOST ? HOP_HURT : !s->grounded ? (s->vy < 0 ? HOP_RISE : HOP_FALL) :
                s->fx == FX_LAND && age < 88U ? HOP_LAND : s->moving && s->phase == PLAY ? HOP_RUN : HOP_IDLE, s->clock);
    if (s->fx != FX_NONE && age < 275U)
        hop_effect(surface, s->fx_x - camera, s->fx_y, s->fx == FX_LAND ? HOP_DUST :
                   s->fx == FX_BUMP ? HOP_BUMP : HOP_SPARK, age);
    draw_hud(surface, s);
    if (s->phase != PLAY) draw_overlay(surface, s);
    return true;
}
static void game_stop(p4_game_context_t *ctx) { p4_game_stop_audio(ctx); }
const p4_game_descriptor_t p4_@SLUG@_game = {
    .api_version = P4_GAME_API_VERSION, .launcher_id = LAUNCHER_ID, .id = GAME_ID, .title = GAME_TITLE,
    .subtitle = "NIGHT MAIL - A ROOFTOP DELIVERY", .accent_rgb565 = 0x05ffU,
    .required_capabilities = P4_GAME_CAP_VIDEO | P4_GAME_CAP_CONTROLS | P4_GAME_CAP_VIDEO_HIGH_RES,
    .optional_capabilities = P4_GAME_CAP_AUDIO_TONE, .state_bytes = sizeof(scroller_state_t),
    .start = game_start, .update = game_update, .render = game_render, .stop = game_stop,
};
