#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include "p4/input.h"
#include "../src/@SLUG@.c"
#include "rally_audio_test.h"

static void step(p4_game_context_t *ctx, unsigned held, unsigned pressed) {
    p4_game_input_t input = {.held = held, .pressed = pressed};
    assert(game_update(ctx, &input, 16U) == P4_GAME_CONTINUE);
}

static void frame_timing_rules(p4_game_context_t *ctx) {
    racer_state_t *s = ctx->state;
    const p4_game_input_t gas = {.held = P4_BUTTON_A};
    const unsigned frame_ms[] = {16U, 64U, 100U};
    int distance = 0;
    for (unsigned i = 0; i < sizeof(frame_ms)/sizeof(frame_ms[0]); i++) {
        reset(s, RACING, false);
        for (unsigned t = 0; t < 1600U; t += frame_ms[i])
            assert(game_update(ctx, &gas, frame_ms[i]) == P4_GAME_CONTINUE);
        assert(s->elapsed_ms == 1600U && s->accumulator == 0U);
        if (i == 0) distance = s->distance_milli;
        assert(s->distance_milli == distance);
    }
    reset(s, RACING, false);
    for (int frame = 0; frame < 6; frame++) step(ctx, P4_BUTTON_RIGHT, 0);
    assert(s->steer_rate > 150);
    for (int frame = 0; frame < 8; frame++) step(ctx, P4_BUTTON_LEFT, 0);
    assert(s->steer_rate < -150);
    for (int frame = 0; frame < 3; frame++) step(ctx, 0, 0);
    assert(s->steer_rate == 0);
}

static p4_game_input_t mapped_touch(p4_game_input_mapper_t *mapper,
                                    const p4_game_point_t *points, size_t count) {
    p4_physical_touch_t physical[P4_INPUT_MAX_TOUCHES];
    assert(count <= P4_INPUT_MAX_TOUCHES);
    for (size_t i = 0U; i < count; i++) {
        physical[i].x = (uint16_t)(P4_INPUT_VIEWPORT_LEFT +
            ((unsigned)points[i].x * P4_INPUT_VIEWPORT_WIDTH + 319U) / 320U);
        physical[i].y = (uint16_t)(P4_INPUT_VIEWPORT_TOP +
            ((unsigned)points[i].y * P4_INPUT_VIEWPORT_HEIGHT + 199U) / 200U);
    }
    p4_game_input_t input;
    p4_game_input_mapper_update(mapper, true, physical, count, 0U, &input);
    assert(input.touch_count == count);
    return input;
}


static void item_rules(p4_game_context_t *ctx) {
    racer_state_t *s=ctx->state, comparison={0};
    p4_game_context_t other={.state=&comparison,.state_bytes=sizeof(comparison)};
    assert(game_start(ctx) && game_start(&other));
    step(ctx,P4_BUTTON_A,P4_BUTTON_A);
    step(&other,P4_BUTTON_A,P4_BUTTON_A);
    bool passed_earlier=false;
    int after_bubble=0, after_jelly=0;
    for (int frame=1;frame<=300;frame++) {
        unsigned driving=P4_BUTTON_A;
        if (frame>=40 && frame<=43) driving|=P4_BUTTON_RIGHT;
        unsigned fire=(frame==31 || frame==202) ? P4_BUTTON_UP : 0U;
        step(ctx,driving|fire,fire);
        step(&other,driving,0);
        if (race_position(s)<race_position(&comparison)) passed_earlier=true;
        if (frame==25) assert(s->held_item==ITEM_BUBBLE && s->box_mask==1U);
        if (frame==31) assert(s->held_item==ITEM_NONE && s->attack.kind==ITEM_BUBBLE);
        if (frame==40) assert(s->hit_ms && s->last_hit==0U && s->rival_slow_ms[0]>0U);
        if (frame==103) {
            assert(s->rival_slow_ms[0]==0U);
            after_bubble=s->rival_loss_milli[0];
            assert(after_bubble==130000); /* 202 → 72 road units/s for one second. */
        }
        if (frame==201) assert(s->held_item==ITEM_JELLY && s->box_mask==3U);
        if (frame==202) assert(s->attack.kind==ITEM_JELLY && s->attack.distance_milli<s->distance_milli);
        if (frame==212) assert(s->last_hit==1U && s->rival_slow_ms[1]>0U);
        if (frame==293) {
            assert(s->rival_slow_ms[1]==0U);
            after_jelly=s->rival_loss_milli[1];
            assert(after_jelly==188500); /* 217 → 72 for 1.3 seconds. */
        }
    }
    assert(passed_earlier && s->rival_loss_milli[0]==after_bubble && s->rival_loss_milli[1]==after_jelly);
    assert(pacer_progress(&comparison,0)-pacer_progress(s,0)==after_bubble);
    assert(pacer_progress(&comparison,1)-pacer_progress(s,1)==after_jelly);
    assert(pacer_progress(&comparison,2)==pacer_progress(s,2));
    assert(comparison.held_item==ITEM_BUBBLE && comparison.box_mask==1U);

    reset(s,RACING,false);
    s->held_item=ITEM_BUBBLE;
    s->lane_milli=123000;
    step(ctx,P4_BUTTON_UP,P4_BUTTON_UP);
    assert(s->attack.kind==ITEM_BUBBLE && s->attack.target<0);
    step(ctx,0,P4_BUTTON_START);
    const int position=s->attack.distance_milli;
    const uint32_t left=s->attack.remaining_ms;
    step(ctx,P4_BUTTON_UP,P4_BUTTON_UP);
    assert(s->attack.distance_milli==position && s->attack.remaining_ms==left);
    step(ctx,0,P4_BUTTON_START);
    for (int f=0;f<70;f++) step(ctx,0,0);
    assert(s->attack.kind==ITEM_NONE && !s->hit_ms);
    for (unsigned i=0;i<PACERS;i++) assert(s->rival_loss_milli[i]==0);

    reset(s,RACING,false);
    s->held_item=ITEM_JELLY;
    step(ctx,P4_BUTTON_UP,P4_BUTTON_UP);
    s->held_item=ITEM_BUBBLE;
    step(ctx,P4_BUTTON_UP,0);
    assert(s->attack.kind==ITEM_JELLY && s->held_item==ITEM_BUBBLE);
    step(ctx,0,0); step(ctx,P4_BUTTON_UP,P4_BUTTON_UP);
    assert(s->attack.kind==ITEM_BUBBLE && s->previous_attack.kind==ITEM_JELLY);
    assert(s->held_item==ITEM_NONE && s->speed_milli==CRUISE_SPEED*1000);
    reset(s,RACING,false);
    assert(!s->box_mask && !s->hit_ms && s->held_item==ITEM_NONE && s->attack.kind==ITEM_NONE);
}

static void touch_items(p4_game_context_t *ctx) {
    racer_state_t *s=ctx->state;
    p4_game_input_mapper_t mapper={0};
    const p4_game_point_t gas_and_fire[]={{296,181},{212,181}};
    for (unsigned frame=0;frame<27;frame++) {
        p4_game_input_t in=mapped_touch(&mapper,gas_and_fire,1);
        assert(game_update(ctx,&in,16U)==P4_GAME_CONTINUE);
    }
    assert(s->held_item==ITEM_BUBBLE && s->speed_milli==FAST_SPEED*1000);
    p4_game_input_t in=mapped_touch(&mapper,gas_and_fire,2);
    assert(game_update(ctx,&in,16U)==P4_GAME_CONTINUE);
    assert(s->held_item==ITEM_NONE && s->attack.kind==ITEM_BUBBLE && s->fire_held);
    assert(s->speed_milli==FAST_SPEED*1000);
    /* Holding the second finger through a new pickup cannot spend it. */
    for (int f=0;f<220 && s->held_item==ITEM_NONE;f++) {
        in=mapped_touch(&mapper,gas_and_fire,2);
        assert(game_update(ctx,&in,16U)==P4_GAME_CONTINUE);
    }
    assert(s->held_item==ITEM_JELLY);
    in=mapped_touch(&mapper,gas_and_fire,1);
    assert(game_update(ctx,&in,16U)==P4_GAME_CONTINUE);
    in=mapped_touch(&mapper,gas_and_fire,2);
    assert(game_update(ctx,&in,16U)==P4_GAME_CONTINUE);
    assert(s->held_item==ITEM_NONE && s->attack.kind==ITEM_JELLY);
}

static void touch_rules(p4_game_context_t *ctx) {
    racer_state_t *s=ctx->state;
    p4_game_input_mapper_t mapper={0};
    const p4_game_point_t fingers[]={{60,183},{296,181}};
    p4_game_input_t in=mapped_touch(&mapper,fingers,2);
    assert(game_update(ctx,&in,16)==P4_GAME_CONTINUE && s->phase==RACING);
    for (int i=0;i<15;i++) {
        in=mapped_touch(&mapper,fingers,2);
        assert(game_update(ctx,&in,16)==P4_GAME_CONTINUE);
    }
    assert(s->lane_milli>10000 && s->speed_milli>CRUISE_SPEED*1000);
    in=mapped_touch(&mapper,NULL,0);
    assert(game_update(ctx,&in,16)==P4_GAME_CONTINUE);
    const p4_game_point_t retry_point={259,12};
    in=mapped_touch(&mapper,&retry_point,1);
    assert(game_update(ctx,&in,16)==P4_GAME_CONTINUE && s->elapsed_ms==0U);
    in=mapped_touch(&mapper,&retry_point,1);
    assert(game_update(ctx,&in,16)==P4_GAME_CONTINUE && s->elapsed_ms>0U);
    in=mapped_touch(&mapper,NULL,0);
    assert(game_update(ctx,&in,16)==P4_GAME_CONTINUE);
    const p4_game_point_t home_point={21,12};
    in=mapped_touch(&mapper,&home_point,1);
    assert(game_update(ctx,&in,16)==P4_GAME_EXIT_TO_LAUNCHER);
}
int main(void) {
    racer_state_t state;
    p4_game_context_t ctx={.state=&state,.state_bytes=sizeof(state)};
    assert(game_start(&ctx));
    audio_rules(&ctx);
    item_rules(&ctx);
    assert(game_start(&ctx));
    touch_items(&ctx);
    frame_timing_rules(&ctx);
    assert(game_start(&ctx) && state.phase==READY);
    step(&ctx,0,P4_BUTTON_A);
    assert(state.phase==RACING && GRID_SIZE==4 && race_position(&state)==4);
    for (unsigned i=0;i<PACERS;i++) {
        assert(pacer_distance(&state,i)>0 && pacer_distance(&state,i)<500);
        if (i>0) assert(pacer_distance(&state,i)>pacer_distance(&state,i-1));
    }
    for (unsigned frame=0;frame<170 && state.boost_ms==0;frame++) step(&ctx,P4_BUTTON_A,0);
    assert(state.star_mask==1U && state.stars_taken==1U && state.boost_ms>0U);
    for (unsigned frame=0;frame<20;frame++) step(&ctx,P4_BUTTON_A,0);
    assert(state.speed_milli>FAST_SPEED*1000);
    step(&ctx,0,P4_BUTTON_START);
    int pos=state.distance_milli;
    uint32_t clock=state.elapsed_ms;
    for (unsigned frame=0;frame<20;frame++) step(&ctx,P4_BUTTON_RIGHT,0);
    assert(state.phase==PAUSED && state.elapsed_ms==clock && state.distance_milli==pos);
    step(&ctx,0,P4_BUTTON_START);
    for (unsigned frame=0;frame<120;frame++) step(&ctx,P4_BUTTON_RIGHT|P4_BUTTON_A,0);
    assert(state.lane_milli==123000 && state.speed_milli<CRUISE_SPEED*1000);
    for (unsigned frame=0;frame<40;frame++) step(&ctx,P4_BUTTON_B|P4_BUTTON_A,0);
    assert(state.speed_milli==BRAKE_SPEED*1000 && state.boost_ms==0);
    /* Drive by input from the shoulder and deliberately aim for the remaining stars. */
    for (unsigned frame=0;frame<3600 && state.phase==RACING;frame++) {
        int lane=0;
        for (unsigned i=0;i<STAR_COUNT;i++) {
            if (stars[i].distance>racer_distance(&state)) {lane=stars[i].lane;break;}
        }
        unsigned held=P4_BUTTON_A;
        int predicted=state.lane_milli+state.steer_rate*85;
        if (predicted<(lane-3)*1000) held|=P4_BUTTON_RIGHT;
        if (predicted>(lane+3)*1000) held|=P4_BUTTON_LEFT;
        unsigned gate=state.gate;
        step(&ctx,held,0);
        assert(state.gate==gate || (state.gate==gate+1 && racer_distance(&state)>=gates[gate]));
    }
    assert(state.phase==FINISHED && state.gate==GATE_COUNT && state.stars_taken==STAR_COUNT);
    assert(race_position(&state)==1); /* Every opponent can be overtaken through normal input. */
    assert(state.elapsed_ms>24000 && state.elapsed_ms<44000);
    uint32_t first_time=state.elapsed_ms;
    step(&ctx,0,P4_BUTTON_A);
    assert(state.phase==RACING && state.star_mask==0 && state.elapsed_ms==0 && state.best_ms==first_time);
    assert(race_position(&state)==4);
    unsigned clean_passes=0;
    for (unsigned frame=0;frame<3000 && state.phase==RACING;frame++) {
        uint32_t old_pass=state.pass_ms;
        step(&ctx,P4_BUTTON_A,0);
        if (state.pass_ms>old_pass) clean_passes++;
    }
    assert(state.phase==FINISHED && race_position(&state)==1 && clean_passes==PACERS);
    assert(state.best_ms<=first_time && state.best_ms<=state.elapsed_ms);
    uint32_t retry_best=state.best_ms;
    step(&ctx,0,P4_BUTTON_A);
    /* Stay in the first opponent's lane and observe an actual overtake contact. */
    for (unsigned frame=0;frame<700 && state.bump_ms==0;frame++) {
        int target=pacer_lane(0,state.elapsed_ms)*1000;
        int predicted=state.lane_milli+state.steer_rate*85;
        unsigned held=P4_BUTTON_A;
        if (predicted<target-2500) held|=P4_BUTTON_RIGHT;
        if (predicted>target+2500) held|=P4_BUTTON_LEFT;
        step(&ctx,held,0);
    }
    assert(state.bump_ms>0 && state.speed_milli<CRUISE_SPEED*1000);
    assert(state.best_ms==retry_best);
    assert(game_start(&ctx));
    touch_rules(&ctx);
    size_t pixels = 776U * 480U;
    uint16_t *memory = calloc(pixels + 2U, sizeof(uint16_t));
    assert(memory != NULL);
    memory[0] = 0x1234U;
    memory[pixels + 1U] = 0x5678U;
    p4_game_surface_t surface = {.pixels = memory + 1, .stride_pixels = 776U, .width = 768U, .height = 480U};
    for (size_t y = 0U; y < 480U; y++) {
        for (size_t x_pad = 768U; x_pad < 776U; x_pad++) memory[1U + y * 776U + x_pad] = 0x2222U;
    }
    for (int phase = READY; phase <= FINISHED; phase++) {
        state.phase = (phase_t)phase;
        assert(game_render(&ctx, &surface));
        assert(memory[0] == 0x1234U && memory[pixels + 1U] == 0x5678U);
        for (size_t y = 0U; y < 480U; y++) {
            for (size_t x_pad = 768U; x_pad < 776U; x_pad++)
                assert(memory[1U + y * 776U + x_pad] == 0x2222U);
        }
    }
    surface.width = 320U;
    assert(!game_render(&ctx, &surface));
    free(memory);
    state.touching = false;
    p4_game_input_t input = {.pressed = P4_BUTTON_BACK};
    assert(game_update(&ctx, &input, 16U) == P4_GAME_EXIT_TO_LAUNCHER);

    puts("Pocket Rally passed arcade audio, two item pickups, bubble and jelly hits, race standings, recovery, touch Fire, steering, boosts, braking, sectors, pause, finish, retry and stride bounds.");
    return 0;
}
