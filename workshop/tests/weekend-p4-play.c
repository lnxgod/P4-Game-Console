/* Observe weekend games through their normal input, update, render and exit paths. */
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include "starter.c"

static uint16_t pixels[768 * 480];
static p4_game_surface_t screen = {
    .pixels=pixels, .width=768, .height=480, .stride_pixels=768
};

static void frame(p4_game_context_t *ctx, const char *name)
{
    assert(game_render(ctx, &screen));
    FILE *file = fopen(name, "wb");
    assert(file);
    assert(fwrite(pixels, sizeof(*pixels), 768 * 480, file) == 768 * 480);
    assert(fclose(file) == 0);
}

static void input(p4_game_context_t *ctx, uint32_t held, uint32_t pressed)
{
    p4_game_input_t action = {.held=held, .pressed=pressed};
    assert(game_update(ctx, &action, 16U) == P4_GAME_CONTINUE);
}

/* Capture the actual startup phrase through the SDK's audio callback. */
static unsigned opening_notes;
static FILE *notes;
static bool capture_tone(void *context, const p4_tone_t *tone)
{
    (void)context;
    if (notes) {
        fprintf(notes, "%u,%u,%u,%u\n", tone->frequency_hz, tone->duration_ms,
                tone->volume_step, (unsigned)tone->waveform);
        ++opening_notes;
    }
    return true;
}

int main(void)
{
#ifdef WEEKEND_PATROL
    shooter_state_t state = {0};
#else
    racer_state_t state = {0};
#endif
    p4_game_services_t services = {.available_capabilities=P4_GAME_CAP_AUDIO_TONE, .play_tone=capture_tone};
    p4_game_context_t ctx = {.state=&state, .state_bytes=sizeof(state), .services=&services};
    assert(game_start(&ctx) && state.phase == READY);
    notes = fopen("opening-tones.csv", "w");
    assert(notes);
    frame(&ctx, "opening.rgb565");
    input(&ctx, 0, P4_BUTTON_A);
    for (unsigned i=0; i<12; ++i) input(&ctx, 0, 0);
    assert(opening_notes >= 3 && fclose(notes) == 0);
    notes = NULL;
#ifdef WEEKEND_PATROL
    assert(state.phase == PLAY && state.shield == !WEEKEND_BOOST);
    int initial_x = state.player_x;
    input(&ctx, P4_BUTTON_RIGHT | P4_BUTTON_A, P4_BUTTON_RIGHT | P4_BUTTON_A);
    assert((unsigned)(state.player_x-initial_x) == (unsigned)step_q8(PLAYER_SPEED,16U));
    assert(state.fire_wait == FIRE_INTERVAL_MS);
    unsigned ticks=0, losses=0;
    for (unsigned sector=0; sector<SECTOR_COUNT; ++sector) {
        for (unsigned i=0; state.phase==PLAY && i<3000; ++i) {
            unsigned target=0;
            while (target<ENEMY_COUNT && !in_play(&state,target)) ++target;
            unsigned x=target<ENEMY_COUNT ? (unsigned)enemy_x(&state,target) : 385U;
            p4_game_input_t drag = {.touch_valid=true, .touch_count=1};
            drag.touches[0]=(p4_game_point_t){(uint16_t)(x*320U/768U),170U};
            assert(game_update(&ctx,&drag,16U) == P4_GAME_CONTINUE);
            if (++ticks==50) frame(&ctx,"playing.rgb565");
        }
        assert(state.phase==WON);
        if (sector+1<SECTOR_COUNT) {
            input(&ctx,0,0);
            input(&ctx,0,P4_BUTTON_B);
            assert(state.phase==PLAY);
        }
    }
    frame(&ctx, "outcome.rgb565");
    input(&ctx,0,0);
    input(&ctx,0,P4_BUTTON_A);
    assert(state.phase==PLAY && state.sector==0 && state.hearts==PLAYER_HEARTS);
    bool shield_spent=false;
    for (unsigned i=0; state.phase==PLAY && i<5000; ++i) {
        unsigned hearts=state.hearts;
        bool shield=state.shield;
        input(&ctx,0,0);
        if (shield && !state.shield) {
            assert(hearts==state.hearts);
            shield_spent=true;
        }
        if (state.hearts<hearts) ++losses;
    }
    assert(state.phase==LOST && losses==PLAYER_HEARTS && shield_spent==!WEEKEND_BOOST);
    input(&ctx,0,P4_BUTTON_A);
    assert(state.phase==PLAY);
    printf("Three sectors won in %u ticks. Loss, shield grant/spend, boost movement/fire, retry passed.\n",ticks);
#else
    assert(state.phase==RACING && GRID_SIZE==4 && state.shield==!WEEKEND_BOOST);
    unsigned ticks=0, boosts=0;
    uint32_t highest_boost=0;
    while (state.phase==RACING && ticks<8000) {
        int next_lane=0;
        for (unsigned i=0; i<STAR_COUNT; ++i) {
            if (stars[i].distance>racer_distance(&state)) { next_lane=stars[i].lane; break; }
        }
        int err=next_lane-state.lane_milli/1000;
        uint32_t drive=P4_BUTTON_A | (err>5 ? P4_BUTTON_RIGHT : err< -5 ? P4_BUTTON_LEFT : 0U);
        if (!(ticks%30)) drive|=P4_BUTTON_UP;
        input(&ctx,drive,0);
        if (state.boost_ms>highest_boost) highest_boost=state.boost_ms;
        boosts=state.stars_taken;
        if (++ticks==90) frame(&ctx,"playing.rgb565");
    }
    assert(state.phase==FINISHED && boosts>0 && highest_boost>BOOST_MS-20U);
    frame(&ctx,"outcome.rgb565");
    input(&ctx,0,P4_BUTTON_A);
    assert(state.phase==RACING && state.distance_milli==0 && state.stars_taken==0);
    printf("Four-kart lap in %u ticks, %u collected boosts, boost duration %u ms, finish and retry passed.\n",
           ticks,boosts,highest_boost);
#endif
    p4_game_input_t back = {.pressed=P4_BUTTON_BACK};
    assert(game_update(&ctx,&back,16)==P4_GAME_EXIT_TO_LAUNCHER);
    game_stop(&ctx);
}
