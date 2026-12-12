#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include "p4/input.h"
#include "../src/@SLUG@.c"

static void update(p4_game_context_t *ctx,p4_game_input_t *input,unsigned dt){assert(game_update(ctx,input,dt)==P4_GAME_CONTINUE);}
static void start_play(p4_game_context_t *ctx,p4_game_input_t *input){*input=(p4_game_input_t){.pressed=P4_BUTTON_A};update(ctx,input,16U);*input=(p4_game_input_t){0};}
static void miss(paddle_state_t *s){s->ball_x=40*FIXED;s->ball_y=(ARENA_BOTTOM+BALL_RADIUS+2)*FIXED;s->vy=BALL_SPEED*FIXED;s->vx=0;}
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
    paddle_state_t *s = ctx->state;
    const p4_game_point_t positions[] = {{20U,170U}, {70U,170U}, {286U,158U}, {240U,187U}};
    for (size_t i = 0U; i < sizeof(positions) / sizeof(positions[0]); i++) {
        assert(game_start(ctx));
        p4_game_input_t input;
        start_play(ctx, &input);
        p4_game_input_mapper_t mapper = {0};
        input = mapped(&mapper, &positions[i], 1U, 0U);
        assert(input.pressed != 0U);
        update(ctx, &input, 16U);
        int target = (int)((unsigned)positions[i].x * 12U / 5U);
        if (target < ARENA_LEFT + PADDLE_WIDTH / 2) target = ARENA_LEFT + PADDLE_WIDTH / 2;
        if (target > ARENA_RIGHT - PADDLE_WIDTH / 2) target = ARENA_RIGHT - PADDLE_WIDTH / 2;
        assert(s->phase == PLAY && s->paddle_x == target * FIXED && s->balls == START_BALLS);
        input = mapped(&mapper, NULL, 0U, 0U);
        update(ctx, &input, 16U);
        assert(s->paddle_x == target * FIXED);
        input = mapped(&mapper, NULL, 0U, P4_BUTTON_RIGHT);
        update(ctx, &input, 16U);
        assert(s->paddle_x >= target * FIXED); /* Real controller resumes after release. */
    }
    assert(game_start(ctx));
    p4_game_input_t input;
    start_play(ctx, &input);
    p4_game_input_mapper_t mapper = {0};
    p4_game_point_t point = {268U,10U};
    input = mapped(&mapper, &point, 1U, 0U);
    assert((input.pressed & P4_BUTTON_START) != 0U);
    update(ctx, &input, 16U); assert(s->phase == PLAY);
    input = mapped(&mapper, NULL, 0U, 0U); update(ctx, &input, 16U);
    p4_game_point_t fingers[] = {{160U,180U}, {290U,10U}};
    input = mapped(&mapper, fingers, 2U, 0U);
    assert((input.pressed & P4_BUTTON_START) != 0U);
    update(ctx, &input, 16U); assert(s->phase == PLAY && s->paddle_x == 384 * FIXED);
    input = mapped(&mapper, NULL, 0U, 0U); update(ctx, &input, 16U);
    point = (p4_game_point_t){290U,10U};
    input = mapped(&mapper, &point, 1U, 0U); update(ctx, &input, 16U); assert(s->phase == PAUSED);
    input = mapped(&mapper, &point, 1U, 0U); update(ctx, &input, 16U); assert(s->phase == PAUSED);
    input = mapped(&mapper, NULL, 0U, 0U); update(ctx, &input, 16U); assert(s->phase == PAUSED);
    input = mapped(&mapper, NULL, 0U, P4_BUTTON_START); update(ctx, &input, 16U); assert(s->phase == PLAY);
    puts("Mapped touch: drag over old buttons, release, pause edges, second-finger isolation and real Start passed.");
}
int main(void) {
    /* Runtime rejects overlong descriptor text before the game can start. */
    assert(p4_game_descriptor_valid(&p4_@SLUG@_game));
    paddle_state_t state;
    p4_game_context_t ctx={.state=&state,.state_bytes=sizeof(state)};
    p4_game_input_t input={0};
    mapped_touch_rules(&ctx);
    assert(!game_start(NULL));assert(game_start(&ctx));assert(state.phase==READY);
    start_play(&ctx,&input);assert(state.phase==PLAY&&state.balls==START_BALLS&&state.vy<0);
    /* Drive the real paddle input and verify both boundaries. */
    int32_t old_x=state.paddle_x;input.held=P4_BUTTON_RIGHT;update(&ctx,&input,50U);assert(state.paddle_x>old_x);
    input=(p4_game_input_t){.touch_valid=true,.touch_count=1U};input.touches[0]=(p4_game_point_t){0U,150U};
    update(&ctx,&input,1U);assert(state.paddle_x==(ARENA_LEFT+PADDLE_WIDTH/2)*FIXED);
    input.touches[0].x=319U;update(&ctx,&input,1U);assert(state.paddle_x==(ARENA_RIGHT-PADDLE_WIDTH/2)*FIXED);
    /* A descending ball catches the paddle from above, including a long frame. */
    input=(p4_game_input_t){0};state.paddle_x=384*FIXED;state.ball_x=state.paddle_x;
    state.ball_y=(PADDLE_Y-BALL_RADIUS-1)*FIXED;state.vx=0;state.vy=BALL_SPEED*FIXED;
    update(&ctx,&input,50000U);assert(state.vy<0&&state.ball_y<(PADDLE_Y-BALL_RADIUS)*FIXED);
    /* A ball below the paddle cannot be rescued by moving it underneath. */
    state.ball_x=state.paddle_x;state.ball_y=(PADDLE_Y+PADDLE_HEIGHT+BALL_RADIUS)*FIXED;
    state.vy=BALL_SPEED*FIXED;update(&ctx,&input,1U);assert(state.vy>0);
    /* Walls reflect once and clamp the ball back inside. */
    state.ball_x=(ARENA_LEFT+BALL_RADIUS)*FIXED;state.ball_y=280*FIXED;state.vx=-BALL_SPEED*FIXED;state.vy=0;
    update(&ctx,&input,8U);assert(state.vx>0&&state.ball_x>=(ARENA_LEFT+BALL_RADIUS)*FIXED);
    state.ball_x=(ARENA_RIGHT-BALL_RADIUS)*FIXED;state.vx=BALL_SPEED*FIXED;
    update(&ctx,&input,8U);assert(state.vx<0&&state.ball_x<=(ARENA_RIGHT-BALL_RADIUS)*FIXED);
    state.ball_x=384*FIXED;state.ball_y=(ARENA_TOP+BALL_RADIUS)*FIXED;state.vy=-BALL_SPEED*FIXED;state.vx=0;
    update(&ctx,&input,8U);assert(state.vy>0);
    /* Actual update → collision → brick removal → score → win. */
    for(unsigned i=0;i<(unsigned)BRICK_COUNT;i++) {
        state.ball_x=(brick_x(i)+BRICK_WIDTH/2)*FIXED;
        state.ball_y=(brick_y(i)+BRICK_HEIGHT+BALL_RADIUS+1)*FIXED;
        state.vx=0;state.vy=-BALL_SPEED*FIXED;
        update(&ctx,&input,16U);assert(!state.bricks[i]&&state.score==i+1U&&state.vy>0);
    }
    assert(state.phase==WON);
    start_play(&ctx,&input);assert(state.phase==PLAY&&state.score==0U&&state.balls==START_BALLS);
    for(unsigned i=0;i<(unsigned)BRICK_COUNT;i++)assert(state.bricks[i]);
    /* Side hits bounce horizontally instead of sticking in a brick. */
    state.ball_x=(brick_x(0U)-BALL_RADIUS-1)*FIXED;state.ball_y=(brick_y(0U)+BRICK_HEIGHT/2)*FIXED;
    state.vx=BALL_SPEED*FIXED;state.vy=0;update(&ctx,&input,16U);assert(!state.bricks[0]&&state.vx<0);
    /* Pause freezes ball and paddle; resume keeps the original direction. */
    input.pressed=P4_BUTTON_START;update(&ctx,&input,16U);assert(state.phase==PAUSED);
    paddle_state_t paused=state;input=(p4_game_input_t){.held=P4_BUTTON_LEFT};update(&ctx,&input,50000U);
    assert(state.ball_x==paused.ball_x&&state.ball_y==paused.ball_y&&state.paddle_x==paused.paddle_x);
    input=(p4_game_input_t){.pressed=P4_BUTTON_A};update(&ctx,&input,16U);assert(state.phase==PLAY&&state.vx==paused.vx);
    input=(p4_game_input_t){0};
    for(unsigned i=1U;i<=START_BALLS;i++) {
        miss(&state);update(&ctx,&input,8U);assert(state.balls==START_BALLS-i);
        if(i<START_BALLS) {
            assert(state.phase==SERVE&&state.ball_x==state.paddle_x);
            input=(p4_game_input_t){.held=P4_BUTTON_LEFT};update(&ctx,&input,50U);assert(state.ball_x==state.paddle_x);
            input.pressed=P4_BUTTON_START;update(&ctx,&input,16U);assert(state.phase==PAUSED);
            input=(p4_game_input_t){.pressed=P4_BUTTON_A};update(&ctx,&input,16U);assert(state.phase==SERVE);
            start_play(&ctx,&input);assert(state.phase==PLAY);
        }
    }
    assert(state.phase==LOST);start_play(&ctx,&input);assert(state.balls==START_BALLS&&state.score==0U);
    /* Every phase renders safely at native resolution, even with padded rows. */
    size_t count=776U*480U;uint16_t *memory=calloc(count+2U,sizeof(uint16_t));assert(memory!=NULL);
    memory[0]=0x1234U;memory[count+1U]=0x5678U;
    p4_game_surface_t surface={.pixels=memory+1,.stride_pixels=776U,.width=768U,.height=480U};
    for(size_t y=0;y<480U;y++)for(size_t x=768U;x<776U;x++)memory[1U+y*776U+x]=0x2222U;
    for(int phase=READY;phase<=LOST;phase++) {
        state.phase=(phase_t)phase;assert(game_render(&ctx,&surface));
        assert(memory[0]==0x1234U&&memory[count+1U]==0x5678U);
        for(size_t y=0;y<480U;y++)for(size_t x=768U;x<776U;x++)assert(memory[1U+y*776U+x]==0x2222U);
    }
    surface.width=320U;assert(!game_render(&ctx,&surface));free(memory);
    input=(p4_game_input_t){.pressed=P4_BUTTON_BACK};assert(game_update(&ctx,&input,16U)==P4_GAME_EXIT_TO_LAUNCHER);
    input=(p4_game_input_t){.touch_valid=true,.touch_count=1U};input.touches[0]=(p4_game_point_t){20U,10U};state.touching=false;
    assert(game_update(&ctx,&input,16U)==P4_GAME_EXIT_TO_LAUNCHER);
    puts("Bounce Lab rules passed: input, touch, clamps, serve, substeps, paddle and wall collision, brick hits, win, pause, missed balls, retry and render bounds.");
    return 0;
}
