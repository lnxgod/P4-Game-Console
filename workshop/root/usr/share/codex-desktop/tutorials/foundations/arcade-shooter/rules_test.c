#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include "p4/input.h"
#include "../src/@SLUG@.c"

static void start_play(p4_game_context_t *ctx, p4_game_input_t *input) {
    assert(game_start(ctx));
    memset(input, 0, sizeof(*input));
    input->pressed = P4_BUTTON_A;
    assert(game_update(ctx, input, 16U) == P4_GAME_CONTINUE);
    input->pressed = 0U;
    assert(((shooter_state_t *)ctx->state)->phase == PLAY);
}
static unsigned shot_count(const shooter_state_t *s) {
    unsigned count = 0U;
    for (unsigned i = 0U; i < PLAYER_SHOT_COUNT; i++) if (s->shots[i].active) count++;
    return count;
}
static void incoming(shooter_state_t *s) {
    s->enemy_shots[0] = (shot_t){ .x = s->player_x, .y = (PLAYER_Y - 20) * 256, .active = true };
}
/* Exercise the real SDL/device mapper, including synthesized button edges. */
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
    shooter_state_t *s = ctx->state;
    const p4_game_point_t aims[] = {{20U,170U}, {70U,170U}, {286U,158U}, {240U,187U}};
    for (size_t i = 0U; i < sizeof(aims) / sizeof(aims[0]); i++) {
        p4_game_input_t input;
        start_play(ctx, &input);
        p4_game_input_mapper_t mapper = {0};
        input = mapped(&mapper, &aims[i], 1U, 0U);
        assert(input.pressed != 0U);
        assert(game_update(ctx, &input, 16U) == P4_GAME_CONTINUE);
        assert(s->phase == PLAY && s->hearts == PLAYER_HEARTS && shot_count(s) == 1U);
        assert(s->player_x == (int32_t)((unsigned)aims[i].x * 768U * 256U / 320U));
        input = mapped(&mapper, &aims[i], 1U, 0U);
        assert(game_update(ctx, &input, 16U) == P4_GAME_CONTINUE && shot_count(s) == 1U);
        input = mapped(&mapper, NULL, 0U, 0U);
        int32_t before = s->player_x;
        assert(game_update(ctx, &input, 16U) == P4_GAME_CONTINUE && s->player_x == before);
        input = mapped(&mapper, NULL, 0U, P4_BUTTON_LEFT);
        assert(game_update(ctx, &input, 16U) == P4_GAME_CONTINUE && s->player_x < before);
    }
    p4_game_input_t input;
    start_play(ctx, &input);
    p4_game_input_mapper_t mapper = {0};
    p4_game_point_t point = {268U,10U}; /* Old Start is outside the visible Pause region. */
    input = mapped(&mapper, &point, 1U, 0U);
    assert((input.pressed & P4_BUTTON_START) != 0U);
    assert(game_update(ctx, &input, 16U) == P4_GAME_CONTINUE && s->phase == PLAY);
    input = mapped(&mapper, NULL, 0U, 0U);
    assert(game_update(ctx, &input, 16U) == P4_GAME_CONTINUE);
    p4_game_point_t fingers[] = {{160U,180U}, {290U,10U}};
    input = mapped(&mapper, fingers, 2U, 0U);
    assert((input.pressed & P4_BUTTON_START) != 0U);
    assert(game_update(ctx, &input, 16U) == P4_GAME_CONTINUE && s->phase == PLAY);
    input = mapped(&mapper, NULL, 0U, 0U);
    assert(game_update(ctx, &input, 16U) == P4_GAME_CONTINUE);
    point = (p4_game_point_t){290U,10U};
    input = mapped(&mapper, &point, 1U, 0U);
    assert(game_update(ctx, &input, 16U) == P4_GAME_CONTINUE && s->phase == PAUSED);
    input = mapped(&mapper, &point, 1U, 0U);
    assert(game_update(ctx, &input, 16U) == P4_GAME_CONTINUE && s->phase == PAUSED);
    input = mapped(&mapper, NULL, 0U, 0U);
    assert(game_update(ctx, &input, 16U) == P4_GAME_CONTINUE && s->phase == PAUSED);
    input = mapped(&mapper, NULL, 0U, P4_BUTTON_START);
    assert(game_update(ctx, &input, 16U) == P4_GAME_CONTINUE && s->phase == PLAY);
    puts("Mapped touch: aim over old buttons, held/released fire, pause edge, second-finger isolation and real controls passed.");
}
int main(void) {
    shooter_state_t state;
    p4_game_context_t ctx = { .state = &state, .state_bytes = sizeof(state) };
    p4_game_input_t input = {0};
    assert(!game_start(NULL));
    mapped_touch_rules(&ctx);
    assert(game_start(&ctx)); assert(state.phase == READY);
    assert(game_update(NULL, &input, 16U) == P4_GAME_ERROR);
    start_play(&ctx, &input);

    /* Hold-to-fire is rate limited; all projectiles use fixed capacity arrays. */
    input.held = P4_BUTTON_A;
    game_update(&ctx, &input, 16U); assert(shot_count(&state) == 1U);
    for (unsigned i = 0U; i < 4U; i++) game_update(&ctx, &input, 50U);
    assert(shot_count(&state) == 1U);
    game_update(&ctx, &input, 50U); assert(shot_count(&state) == 2U);
    for (unsigned i = 0U; i < PLAYER_SHOT_COUNT; i++)
        state.shots[i] = (shot_t){ .x = state.player_x, .y = 300 * 256, .active = true };
    state.fire_wait = 0U;
    game_update(&ctx, &input, 1U); assert(shot_count(&state) == PLAYER_SHOT_COUNT);

    /* Pause freezes the simulation and cooldowns, even if fire stays held. */
    input.pressed = P4_BUTTON_START;
    game_update(&ctx, &input, 16U); assert(state.phase == PAUSED);
    shooter_state_t before = state;
    input.pressed = 0U;
    game_update(&ctx, &input, 50000U);
    assert(memcmp(&state, &before, sizeof(state)) == 0);
    input.pressed = P4_BUTTON_A;
    game_update(&ctx, &input, 16U); assert(state.phase == PLAY);

    /* Real controls cover boundaries; a delayed update never makes a huge leap. */
    start_play(&ctx, &input); input.held = P4_BUTTON_LEFT;
    game_update(&ctx, &input, 50000U);
    assert(state.player_x == 384 * 256 - step_q8(PLAYER_SPEED, 50U));
    for (unsigned i = 0U; i < 40U; i++) game_update(&ctx, &input, 50U);
    assert(state.player_x == 40 * 256);
    input.held = P4_BUTTON_RIGHT;
    for (unsigned i = 0U; i < 40U; i++) game_update(&ctx, &input, 50U);
    assert(state.player_x == 728 * 256);
    input.held = 0U; input.touch_valid = true; input.touch_count = 1U;
    input.touches[0] = (p4_game_point_t){0U, 180U};
    game_update(&ctx, &input, 16U); assert(state.player_x == 40 * 256);
    input.touches[0].x = 319U;
    game_update(&ctx, &input, 16U); assert(state.player_x == 728 * 256);
    input.touches[0].x = UINT16_MAX;
    game_update(&ctx, &input, 16U); assert(state.player_x == 728 * 256);

    /* Two shots crossing the same robot can only award one point. */
    start_play(&ctx, &input);
    for (unsigned i = 0U; i < 2U; i++)
        state.shots[i] = (shot_t){ .x = (int32_t)enemy_x(&state, 0U) * 256,
            .y = (ENEMY_Y + ENEMY_HALF_HEIGHT + 1) * 256, .active = true };
    game_update(&ctx, &input, 50U);
    assert(state.score == 1U && !state.enemies[0]);
    state.shots[0] = (shot_t){ .x = state.player_x, .y = 66 * 256, .active = true };
    state.enemy_shots[0] = (shot_t){ .x = 40 * 256, .y = 424 * 256, .active = true };
    game_update(&ctx, &input, 50U);
    assert(!state.shots[0].active && !state.enemy_shots[0].active);

    /* Complete the actual wave using only touch aim/fire and update calls. */
    start_play(&ctx, &input);
    input.touch_valid = true; input.touch_count = 1U;
    for (unsigned frame = 0U; frame < 4000U && state.phase == PLAY; frame++) {
        unsigned target = 0U;
        while (target < ENEMY_COUNT && !state.enemies[target]) target++;
        assert(target < ENEMY_COUNT);
        input.touches[0] = (p4_game_point_t){ (uint16_t)((unsigned)enemy_x(&state, target) * 320U / 768U), 180U };
        assert(game_update(&ctx, &input, 16U) == P4_GAME_CONTINUE);
        assert(shot_count(&state) <= PLAYER_SHOT_COUNT);
        assert(state.enemy_offset >= -42 * 256 && state.enemy_offset <= 42 * 256);
    }
    assert(state.phase == WON && state.score == ENEMY_COUNT);
    for (unsigned i = 0U; i < ENEMY_COUNT; i++) assert(!state.enemies[i]);
    input.touch_valid = false; input.touch_count = 0U; input.pressed = 0U;
    game_update(&ctx, &input, 16U); /* Release the completed touch gesture first. */
    input.pressed = P4_BUTTON_A;
    game_update(&ctx, &input, 16U);
    assert(state.phase == PLAY && state.score == 0U && state.hearts == PLAYER_HEARTS && shot_count(&state) == 0U);
    input.pressed = 0U;

    /* Swept collisions catch fast sparks; grace prevents stacked damage. */
    incoming(&state); game_update(&ctx, &input, 50U);
    assert(state.hearts == PLAYER_HEARTS - 1U && state.hit_grace == HIT_GRACE_MS);
    incoming(&state); game_update(&ctx, &input, 50U);
    assert(state.hearts == PLAYER_HEARTS - 1U && !state.enemy_shots[0].active);
    for (unsigned hit = 1U; hit < PLAYER_HEARTS; hit++) {
        while (state.hit_grace > 0U) game_update(&ctx, &input, 50U);
        incoming(&state); game_update(&ctx, &input, 50U);
    }
    assert(state.phase == LOST && state.hearts == 0U);
    input.pressed = P4_BUTTON_A; game_update(&ctx, &input, 16U);
    assert(state.phase == PLAY && state.hearts == PLAYER_HEARTS && state.score == 0U);
    assert(state.enemy_fire_wait == ENEMY_FIRE_INTERVAL_MS);

    /* Render every phase into padded native RGB565 memory, checking row guards. */
    const size_t count = 776U * 480U;
    uint16_t *memory = calloc(count + 2U, sizeof(*memory)); assert(memory != NULL);
    memory[0] = 0x1234U; memory[count + 1U] = 0x5678U;
    p4_game_surface_t surface = { .pixels = memory + 1, .stride_pixels = 776U, .width = 768U, .height = 480U };
    for (size_t y = 0U; y < 480U; y++) for (size_t x = 768U; x < 776U; x++) memory[1U + y * 776U + x] = 0x2222U;
    state.shots[0] = (shot_t){ .x = 40 * 256, .y = 66 * 256, .active = true };
    state.enemy_shots[0] = (shot_t){ .x = 728 * 256, .y = 424 * 256, .active = true };
    for (int phase = READY; phase <= LOST; phase++) {
        state.phase = (phase_t)phase;
        assert(game_render(&ctx, &surface));
        assert(memory[0] == 0x1234U && memory[count + 1U] == 0x5678U);
        for (size_t y = 0U; y < 480U; y++) for (size_t x = 768U; x < 776U; x++) assert(memory[1U + y * 776U + x] == 0x2222U);
    }
    surface.width = 320U; surface.height = 200U; assert(!game_render(&ctx, &surface));
    free(memory);
    input.pressed = P4_BUTTON_BACK;
    assert(game_update(&ctx, &input, 16U) == P4_GAME_EXIT_TO_LAUNCHER);
    start_play(&ctx, &input); input.touch_valid = true; input.touch_count = 1U;
    input.touches[0] = (p4_game_point_t){290U, 10U};
    game_update(&ctx, &input, 16U); assert(state.phase == PAUSED);
    input.touch_valid = false; game_update(&ctx, &input, 16U);
    input.touch_valid = true; input.touches[0] = (p4_game_point_t){160U, 140U};
    game_update(&ctx, &input, 16U); assert(state.phase == PLAY);
    start_play(&ctx, &input); input.touch_valid = true; input.touch_count = 1U;
    input.touches[0] = (p4_game_point_t){10U, 10U};
    assert(game_update(&ctx, &input, 16U) == P4_GAME_EXIT_TO_LAUNCHER);
    puts("Arcade shooter: input-to-wave win, bounded fire, cooldown, pause, movement, grace, loss/retry and render guards passed.");
    return 0;
}
