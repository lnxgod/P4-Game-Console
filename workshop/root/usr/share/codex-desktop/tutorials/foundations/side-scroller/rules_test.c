#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include "p4/input.h"
#include "../src/@SLUG@.c"

static void step(p4_game_context_t *ctx, uint32_t held, uint32_t pressed) {
    p4_game_input_t input = {0};
    input.held = held;
    input.pressed = pressed;
    assert(game_update(ctx, &input, 16U) == P4_GAME_CONTINUE);
}
static void start_play(p4_game_context_t *ctx) {
    assert(game_start(ctx));
    assert(((scroller_state_t *)ctx->state)->phase == READY);
    step(ctx, 0U, P4_BUTTON_A);
    assert(((scroller_state_t *)ctx->state)->phase == PLAY);
}
/* Use the same physical-touch mapper as SDL and the device, not hand-written
   touch-only input (which omits the synthesized controller bits). */
static p4_game_input_t mapped(p4_game_input_mapper_t *mapper,
        const p4_game_point_t *points, size_t count, uint32_t digital) {
    p4_physical_touch_t physical[P4_INPUT_MAX_TOUCHES];
    assert(count <= P4_INPUT_MAX_TOUCHES);
    for (size_t i = 0U; i < count; i++) {
        physical[i].x = (uint16_t)(P4_INPUT_VIEWPORT_LEFT +
            ((unsigned)points[i].x * P4_INPUT_VIEWPORT_WIDTH + 319U) / 320U);
        physical[i].y = (uint16_t)(P4_INPUT_VIEWPORT_TOP +
            ((unsigned)points[i].y * P4_INPUT_VIEWPORT_HEIGHT + 199U) / 200U);
    }
    p4_game_input_t input;
    p4_game_input_mapper_update(mapper, true, physical, count, digital, &input);
    assert(input.touch_count == count);
    for (size_t i = 0U; i < count; i++) {
        assert(input.touches[i].x == points[i].x && input.touches[i].y == points[i].y);
    }
    return input;
}
static void mapped_touch_rules(p4_game_context_t *ctx) {
    scroller_state_t *s = ctx->state;
    const p4_game_point_t jumps[] = {{229U,178U}, {240U,187U}, {270U,180U}, {316U,196U}};
    for (size_t i = 0U; i < sizeof(jumps) / sizeof(jumps[0]); i++) {
        start_play(ctx);
        for (unsigned frame = 0U; frame < 20U; frame++) step(ctx, P4_BUTTON_RIGHT, 0U);
        int32_t before_x = s->x;
        uint32_t before_clock = s->clock;
        p4_game_input_mapper_t mapper = {0};
        p4_game_input_t input = mapped(&mapper, &jumps[i], 1U, 0U);
        if (i == 1U) assert((input.pressed & P4_BUTTON_B) != 0U);
        assert(game_update(ctx, &input, 16U) == P4_GAME_CONTINUE);
        assert(s->phase == PLAY && s->x == before_x && s->clock > before_clock);
        assert(!s->grounded && s->vy < 0);
        for (unsigned frame = 0U; frame < 90U; frame++) {
            input = mapped(&mapper, &jumps[i], 1U, 0U);
            assert(game_update(ctx, &input, 16U) == P4_GAME_CONTINUE);
        }
        assert(s->grounded && s->x == before_x); /* Holding does not re-jump. */
        input = mapped(&mapper, NULL, 0U, 0U);
        assert(game_update(ctx, &input, 16U) == P4_GAME_CONTINUE);
        input = mapped(&mapper, NULL, 0U, P4_BUTTON_B);
        assert(game_update(ctx, &input, 16U) == P4_GAME_CONTINUE);
        assert(s->x == 40 * FIXED_ONE && s->clock == 0U); /* Real B still retries. */
    }
    /* Inside/outside the semantic controls and two fingers move+jump. */
    const p4_game_point_t outside[] = {{223U,187U}, {240U,173U}, {46U,145U}};
    for (size_t i = 0U; i < sizeof(outside) / sizeof(outside[0]); i++) {
        start_play(ctx);
        p4_game_input_mapper_t mapper = {0};
        p4_game_input_t input = mapped(&mapper, &outside[i], 1U, 0U);
        assert(game_update(ctx, &input, 16U) == P4_GAME_CONTINUE);
        assert(s->grounded && s->x == 40 * FIXED_ONE);
    }
    start_play(ctx);
    p4_game_input_mapper_t mapper = {0};
    p4_game_point_t fingers[] = {{70U,180U}, {240U,187U}};
    p4_game_input_t input = mapped(&mapper, fingers, 2U, 0U);
    assert((input.held & P4_BUTTON_RIGHT) != 0U && (input.pressed & P4_BUTTON_B) != 0U);
    assert(game_update(ctx, &input, 16U) == P4_GAME_CONTINUE);
    assert(s->x > 40 * FIXED_ONE && s->vy < 0 && s->phase == PLAY);
    input = mapped(&mapper, NULL, 0U, 0U);
    assert((input.released & P4_BUTTON_B) != 0U);
    int32_t before_x = s->x;
    assert(game_update(ctx, &input, 16U) == P4_GAME_CONTINUE);
    assert(s->x == before_x && s->vy < 0);
    /* A secondary synthesized Start does not cancel a primary movement touch. */
    start_play(ctx); mapper = (p4_game_input_mapper_t){0};
    fingers[1] = (p4_game_point_t){290U,10U};
    input = mapped(&mapper, fingers, 2U, 0U);
    assert((input.pressed & P4_BUTTON_START) != 0U);
    assert(game_update(ctx, &input, 16U) == P4_GAME_CONTINUE && s->phase == PLAY);
    puts("Mapped touch: jump interiors/edges, held/released gesture, two-finger move+jump, menu isolation and real B retry passed.");
}
/* A replay is a line of real jump presses while moving right. These reference
   routes describe one solution; the game never reads their coordinates. */
static const int street_jumps[] = {
    312,1188,2038,2638,3128,3718,3988,4598,5128,5908,6148,
    6798,7188,7718,8248,8768,9058,9638,10118,10408,10788
};
static const int rooftop_jumps[] = {
    312,630,906,1150,2038,2638,3128,3320,3500,3735,4598,5128,5908,
    6148,6350,6534,6747,7098,7718,8248,8768,9058,9270,9470,9738,10065,10444
};
static void play_route(p4_game_context_t *ctx, const int *jumps, size_t count,
                       int miss, bool use_touch) {
    scroller_state_t *s = ctx->state;
    size_t next = 0U;
    while (next < count && jumps[next] < s->x / FIXED_ONE) next++;
    p4_game_input_mapper_t mapper = {0};
    for (unsigned f = 0U; f < 3800U && s->phase == PLAY; f++) {
        bool jump = false;
        if (next < count && s->x / FIXED_ONE >= jumps[next]) {
            jump = jumps[next] != miss; next++;
        }
        if (use_touch) {
            const p4_game_point_t fingers[] = {{70U,180U},{240U,187U}};
            p4_game_input_t in = mapped(&mapper, fingers, jump ? 2U : 1U, 0U);
            assert(game_update(ctx, &in, 16U) == P4_GAME_CONTINUE);
        } else step(ctx, P4_BUTTON_RIGHT, jump ? P4_BUTTON_A : 0U);
    }
    assert(s->phase == WON || s->phase == LOST);
}
static unsigned sounds;
static bool listen(void *unused, const p4_tone_t *note) {
    (void)unused;
    static const uint16_t notes[] = {523U,660U,196U,1320U,988U,784U,147U,1047U};
    assert(note != NULL && note->duration_ms && note->volume_step);
    for (unsigned i = 0U; i < ELEMENTS(notes); i++) {
        if (note->frequency_hz == notes[i]) { sounds |= 1U << i; return true; }
    }
    return false;
}
static void delivery_rules(p4_game_context_t *ctx) {
    scroller_state_t *s = ctx->state;
    start_play(ctx);
    play_route(ctx, street_jumps, ELEMENTS(street_jumps), -1, false);
    assert(s->phase == WON && s->checkpoint && s->stamp_mask == 41U);
    assert(s->clock >= 40000U && s->clock <= 50000U);
    uint32_t street_ms = s->clock;
    printf("Street delivery: %u ms, %u stamps, %zu jumps.\n",
           (unsigned)s->clock, stamp_count(s->stamp_mask), ELEMENTS(street_jumps));
    /* Two fingers traverse the whole upper route on the physical input mapper. */
    start_play(ctx);
    play_route(ctx, rooftop_jumps, ELEMENTS(rooftop_jumps), -1, true);
    assert(s->phase == WON && s->stamp_mask == (1U << ELEMENTS(stamps)) - 1U);
    assert(s->clock >= 40000U && s->clock <= 50000U);
    assert(s->clock + 500U < street_ms);
    printf("Rooftop delivery: %u ms, %u stamps, %zu jumps (mapped touch).\n",
           (unsigned)s->clock, stamp_count(s->stamp_mask), ELEMENTS(rooftop_jumps));
    step(ctx, 0U, 0U); /* release before switching from virtual to physical buttons */
    step(ctx, 0U, P4_BUTTON_A);
    assert(s->phase == PLAY && !s->checkpoint && !s->stamp_mask && !s->clock);
    /* Collect a late stamp, miss the next barrier, and finish from the saved post. */
    play_route(ctx, street_jumps, ELEMENTS(street_jumps), 8768, false);
    assert(s->phase == LOST && s->checkpoint && s->stamp_mask == 41U && s->saved_stamps == 9U);
    uint32_t saved_time = s->checkpoint_clock;
    step(ctx, 0U, P4_BUTTON_A);
    assert(s->phase == PLAY && s->x == CHECKPOINT_X * FIXED_ONE && s->clock == saved_time);
    assert(s->stamp_mask == 9U && s->air_mail && s->grounded);
    play_route(ctx, street_jumps, ELEMENTS(street_jumps), -1, false);
    assert(s->phase == WON && s->stamp_mask == 41U);
    start_play(ctx);
    while (s->x / FIXED_ONE < street_jumps[0]) step(ctx, P4_BUTTON_RIGHT, 0U);
    step(ctx, P4_BUTTON_RIGHT, P4_BUTTON_A);
    while (!s->air_mail) { assert(s->phase == PLAY && s->x / FIXED_ONE < 440); step(ctx, P4_BUTTON_RIGHT, 0U); }
    while (s->vy < 0) step(ctx, P4_BUTTON_RIGHT, 0U);
    assert(!s->grounded && s->stamp_mask == 1U);
    step(ctx, P4_BUTTON_RIGHT, P4_BUTTON_A);
    assert(!s->air_mail && s->vy < 0 && s->fx == FX_FLUTTER);
    assert(sounds == 255U);
    puts("Missed jump, immediate checkpoint retry, stamp rollback, air-mail double jump and eight distinct tone callbacks passed.");
}
int main(void) {
    scroller_state_t state;
    static const p4_game_services_t services = {.available_capabilities = P4_GAME_CAP_AUDIO_TONE, .play_tone = listen};
    p4_game_context_t ctx = {.state = &state, .state_bytes = sizeof(state), .services = &services};
    assert(!game_start(NULL));
    mapped_touch_rules(&ctx);
    start_play(&ctx);
    int32_t floor = state.y;
    step(&ctx, 0U, P4_BUTTON_A);
    assert(state.y < floor && !state.grounded && state.vy < 0);
    for (unsigned frame = 0U; frame < 90U && !state.grounded; frame++) step(&ctx, 0U, 0U);
    assert(state.grounded && state.y == floor && state.phase == PLAY);
    /* Holding A without another press does not silently cause a second jump. */
    for (unsigned frame = 0U; frame < 20U; frame++) step(&ctx, P4_BUTTON_A, 0U);
    assert(state.grounded && state.y == floor);

    step(&ctx, P4_BUTTON_RIGHT, P4_BUTTON_START);
    assert(state.phase == PAUSED);
    int32_t paused_x = state.x, paused_y = state.y;
    uint32_t paused_clock = state.clock;
    for (unsigned frame = 0U; frame < 20U; frame++) step(&ctx, P4_BUTTON_RIGHT, 0U);
    assert(state.x == paused_x && state.y == paused_y && state.clock == paused_clock);
    step(&ctx, 0U, P4_BUTTON_A);
    assert(state.phase == PLAY);
    step(&ctx, P4_BUTTON_LEFT, 0U);
    assert(state.x < paused_x);
    step(&ctx, 0U, P4_BUTTON_B);
    assert(state.phase == PLAY && state.x == 40 * FIXED_ONE && state.y == floor && state.clock == 0U);

    /* Real movement into a hazard loses; retry restores the complete level. */
    for (unsigned frame = 0U; frame < 150U && state.phase == PLAY; frame++) step(&ctx, P4_BUTTON_RIGHT, 0U);
    assert(state.phase == LOST);
    step(&ctx, 0U, P4_BUTTON_A);
    assert(state.phase == PLAY && state.x == 40 * FIXED_ONE && state.grounded);

    delivery_rules(&ctx);

    start_play(&ctx);
    p4_game_input_t input = {0};
    input.touch_valid = true;
    input.touch_count = 1U;
    input.touches[0] = (p4_game_point_t){90U, 185U};
    assert(game_update(&ctx, &input, 16U) == P4_GAME_CONTINUE);
    assert(state.x > 40 * FIXED_ONE);
    input.touches[0] = (p4_game_point_t){260U, 185U};
    assert(game_update(&ctx, &input, 16U) == P4_GAME_CONTINUE);
    assert(!state.grounded && state.vy < 0);
    /* Malformed touch coordinates cannot move the player outside the world. */
    input.touches[0] = (p4_game_point_t){65535U, 65535U};
    assert(game_update(&ctx, &input, UINT32_MAX) == P4_GAME_CONTINUE);
    assert(state.x >= 0 && state.x <= (WORLD_WIDTH - PLAYER_WIDTH) * FIXED_ONE);
    input.touch_valid = false;
    input.touch_count = 0U;
    assert(game_update(&ctx, &input, 16U) == P4_GAME_CONTINUE);
    input.touch_valid = true;
    input.touch_count = 1U;
    input.touches[0] = (p4_game_point_t){290U, 10U};
    assert(game_update(&ctx, &input, 16U) == P4_GAME_CONTINUE && state.phase == PAUSED);
    input.touch_valid = false;
    assert(game_update(&ctx, &input, 16U) == P4_GAME_CONTINUE);
    input.touch_valid = true;
    input.touches[0] = (p4_game_point_t){248U, 10U};
    assert(game_update(&ctx, &input, 16U) == P4_GAME_CONTINUE);
    assert(state.phase == PLAY && state.x == 40 * FIXED_ONE);

    /* Fixed steps give the same result for equivalent normal frame timings. */
    scroller_state_t alternate;
    p4_game_context_t other = {.state = &alternate, .state_bytes = sizeof(alternate)};
    start_play(&ctx);
    start_play(&other);
    input = (p4_game_input_t){0};
    input.held = P4_BUTTON_RIGHT;
    for (unsigned frame = 0U; frame < 20U; frame++) assert(game_update(&ctx, &input, 16U) == P4_GAME_CONTINUE);
    for (unsigned frame = 0U; frame < 40U; frame++) assert(game_update(&other, &input, 8U) == P4_GAME_CONTINUE);
    assert(state.x == alternate.x && state.y == alternate.y && state.clock == alternate.clock);

    size_t count = 776U * 480U;
    uint16_t *memory = calloc(count + 2U, sizeof(uint16_t));
    assert(memory != NULL);
    memory[0] = 0x1234U;
    memory[count + 1U] = 0x5678U;
    for (size_t y = 0U; y < 480U; y++) for (size_t x = 768U; x < 776U; x++) memory[1U + y * 776U + x] = 0x2222U;
    p4_game_surface_t surface = {.pixels = memory + 1, .stride_pixels = 776U, .width = 768U, .height = 480U};
    for (int phase = READY; phase <= LOST; phase++) {
        state.phase = (phase_t)phase;
        for (int position = 0; position < WORLD_WIDTH; position += 220) {
            state.x = position * FIXED_ONE;
            assert(game_render(&ctx, &surface));
            assert(memory[0] == 0x1234U && memory[count + 1U] == 0x5678U);
        }
    }
    for (size_t y = 0U; y < 480U; y++) for (size_t x = 768U; x < 776U; x++) assert(memory[1U + y * 776U + x] == 0x2222U);
    surface.width = 320U;
    assert(!game_render(&ctx, &surface));
    free(memory);
    input = (p4_game_input_t){0};
    input.pressed = P4_BUTTON_BACK;
    assert(game_update(&ctx, &input, 16U) == P4_GAME_EXIT_TO_LAUNCHER);
    game_stop(&ctx);
    puts("Side-scroller rules passed: street and rooftop deliveries, jump/landing, power-up, post retry, pause, touch, fixed timing and padded render bounds.");
    return 0;
}
