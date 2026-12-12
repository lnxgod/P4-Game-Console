#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include "p4/input.h"
#include "../src/@SLUG@.c"

static void update(p4_game_context_t *ctx,p4_game_input_t *input,unsigned dt){assert(game_update(ctx,input,dt)==P4_GAME_CONTINUE);}
static void start_play(p4_game_context_t *ctx,p4_game_input_t *input){*input=(p4_game_input_t){.pressed=P4_BUTTON_A};update(ctx,input,16U);*input=(p4_game_input_t){0};}
static void ready_row(blocks_state_t *s) {
    memset(s->board,0,sizeof(s->board));
    for(int x=0;x<BOARD_COLUMNS;x++)if(x!=2&&x!=3)s->board[BOARD_ROWS-1][x]=1U;
    s->x=2;s->y=BOARD_ROWS-2;s->vertical=false;s->fall_ms=SOFT_DROP_MS;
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
    blocks_state_t *s = ctx->state;
    /* The old controller lies over blank parts of this game's screen. */
    const p4_game_point_t blank[] = {{286U,158U}, {46U,145U}, {20U,170U},
                                    {70U,170U}, {46U,185U}, {240U,176U}};
    for (size_t i = 0U; i < sizeof(blank) / sizeof(blank[0]); i++) {
        assert(game_start(ctx));
        p4_game_input_t input;
        start_play(ctx, &input);
        int before_x = s->x;
        p4_game_input_mapper_t mapper = {0};
        input = mapped(&mapper, &blank[i], 1U, 0U);
        assert(input.pressed != 0U); /* Actually hit an old controller region. */
        update(ctx, &input, 16U);
        assert(s->phase == PLAY && s->x == before_x && s->y == 0 && !s->vertical);
        input = mapped(&mapper, NULL, 0U, 0U);
        assert(input.released != 0U);
        update(ctx, &input, 16U);
        assert(s->x == before_x && !s->vertical && s->y == 0);
        input = mapped(&mapper, NULL, 0U, P4_BUTTON_A);
        update(ctx, &input, 16U);
        assert(s->vertical); /* A real keyboard/controller press still turns. */
    }
    const p4_game_point_t turns[] = {{227U,78U}, {260U,90U}, {306U,104U}};
    for (size_t i = 0U; i < sizeof(turns) / sizeof(turns[0]); i++) {
        assert(game_start(ctx));
        p4_game_input_t input;
        start_play(ctx, &input);
        p4_game_input_mapper_t mapper = {0};
        input = mapped(&mapper, &turns[i], 1U, 0U);
        update(ctx, &input, 16U);
        assert(s->vertical);
        input = mapped(&mapper, &turns[i], 1U, 0U);
        update(ctx, &input, 16U);
        assert(s->vertical); /* Held touch turns once. */
        input = mapped(&mapper, NULL, 0U, 0U);
        update(ctx, &input, 16U);
        assert(s->vertical);
        input = mapped(&mapper, &turns[i], 1U, 0U);
        update(ctx, &input, 16U);
        assert(!s->vertical);
    }
    assert(game_start(ctx));
    p4_game_input_t input;
    start_play(ctx, &input);
    p4_game_input_mapper_t mapper = {0};
    p4_game_point_t point = {14U,97U}; /* Visible left control, near its edge. */
    input = mapped(&mapper, &point, 1U, 0U); update(ctx, &input, 16U);
    assert(s->x == 1);
    point = (p4_game_point_t){94U,122U}; /* Right control, opposite edge. */
    input = mapped(&mapper, &point, 1U, 0U); update(ctx, &input, 16U);
    assert(s->x == 2);
    point = (p4_game_point_t){227U,116U};
    for (unsigned i = 0U; i < 5U; i++) {
        input = mapped(&mapper, &point, 1U, 0U); update(ctx, &input, 16U);
    }
    assert(s->y == 1 && !s->vertical); /* Real Drop without an extra Turn. */
    input = mapped(&mapper, NULL, 0U, 0U); update(ctx, &input, 16U);
    p4_game_point_t fingers[] = {{160U,170U}, {286U,158U}};
    input = mapped(&mapper, fingers, 2U, 0U);
    assert((input.pressed & P4_BUTTON_A) != 0U);
    update(ctx, &input, 16U);
    assert(!s->vertical && s->x == 2);
    puts("Mapped touch: blank controller regions, semantic turn/move/drop edges, release, two-finger isolation and real A passed.");
}
int main(void) {
    blocks_state_t state;
    p4_game_context_t ctx={.state=&state,.state_bytes=sizeof(state)};
    p4_game_input_t input={0};
    mapped_touch_rules(&ctx);
    assert(!game_start(NULL));assert(game_start(&ctx));assert(state.phase==READY);
    start_play(&ctx,&input);assert(state.phase==PLAY&&state.rows==0U);
    /* Actual button edges move and turn the active piece; held movement repeats. */
    input.pressed=P4_BUTTON_LEFT;update(&ctx,&input,16U);assert(state.x==1);
    input=(p4_game_input_t){.held=P4_BUTTON_LEFT};
    for(unsigned i=0;i<5U;i++)update(&ctx,&input,50U);
    assert(state.x==0);input=(p4_game_input_t){.pressed=P4_BUTTON_A};update(&ctx,&input,16U);assert(state.vertical);
    state.x=BOARD_COLUMNS-1;input.pressed=P4_BUTTON_A;update(&ctx,&input,16U);assert(!state.vertical&&state.x==BOARD_COLUMNS-2);
    /* Turning into a floor or occupied square cannot overlap it. */
    state.y=BOARD_ROWS-1;assert(!rotate_pair(&state));assert(!state.vertical);
    state.y=3;state.x=2;state.board[4][2]=2U;assert(!rotate_pair(&state));assert(!state.vertical);
    state.board[4][2]=0U;assert(rotate_pair(&state));assert(state.vertical);
    assert(!fits(&state,-1,0,false)&&!fits(&state,0,-1,false));
    assert(!fits(&state,BOARD_COLUMNS-1,0,false)&&!fits(&state,0,BOARD_ROWS-1,true));
    /* Soft-drop input moves, locks, clears a full row, spawns, then reaches the goal. */
    input=(p4_game_input_t){.held=P4_BUTTON_DOWN};
    for(unsigned row=0;row<ROW_GOAL;row++) {
        ready_row(&state);update(&ctx,&input,1U);assert(state.y==BOARD_ROWS-1);
        update(&ctx,&input,50U);update(&ctx,&input,50U);
        assert(state.rows==row+1U&&state.flash_ms>0U);
        for(int x=0;x<BOARD_COLUMNS;x++)assert(state.board[BOARD_ROWS-1][x]==0U);
        if(row+1U<ROW_GOAL)assert(state.phase==PLAY&&state.y==0);
    }
    assert(state.phase==WON&&state.pieces==ROW_GOAL);
    start_play(&ctx,&input);assert(state.phase==PLAY&&state.rows==0U&&state.pieces==0U);
    /* Multiple rows collapse together and preserve the exact remaining row. */
    memset(state.board,0,sizeof(state.board));
    for(int x=0;x<BOARD_COLUMNS;x++){state.board[9][x]=1U;state.board[8][x]=2U;}
    state.board[7][0]=3U;state.board[7][5]=1U;
    assert(clear_rows(&state)==2U&&state.rows==2U);
    assert(state.board[9][0]==3U&&state.board[9][5]==1U&&state.board[8][0]==0U);
    /* A blocked spawn loses after a valid pair locks; retry empties everything. */
    memset(state.board,0,sizeof(state.board));state.rows=0U;state.board[0][2]=1U;
    state.x=0;state.y=9;state.vertical=false;state.fall_ms=FALL_MS;
    input=(p4_game_input_t){0};update(&ctx,&input,1U);assert(state.phase==LOST);
    start_play(&ctx,&input);assert(state.phase==PLAY&&state.rows==0U);
    for(int y=0;y<BOARD_ROWS;y++)for(int x=0;x<BOARD_COLUMNS;x++)assert(state.board[y][x]==0U);
    /* Pause freezes all simulation timers; resume does not secretly rotate. */
    input.pressed=P4_BUTTON_START;update(&ctx,&input,16U);assert(state.phase==PAUSED);
    blocks_state_t paused=state;input=(p4_game_input_t){.held=P4_BUTTON_DOWN};update(&ctx,&input,50000U);
    assert(state.y==paused.y&&state.fall_ms==paused.fall_ms&&state.rows==paused.rows);
    input=(p4_game_input_t){.pressed=P4_BUTTON_A};update(&ctx,&input,16U);assert(state.phase==PLAY&&!state.vertical);
    /* The touchscreen has equivalent movement, turn and soft-drop actions. */
    input=(p4_game_input_t){.touch_valid=true,.touch_count=1U};input.touches[0]=(p4_game_point_t){30U,108U};
    int old_x=state.x;update(&ctx,&input,16U);assert(state.x==old_x-1);
    input=(p4_game_input_t){0};update(&ctx,&input,1U);
    input=(p4_game_input_t){.touch_valid=true,.touch_count=1U};input.touches[0]=(p4_game_point_t){260U,90U};
    update(&ctx,&input,16U);assert(state.vertical);
    input.touches[0]=(p4_game_point_t){260U,130U};state.fall_ms=SOFT_DROP_MS;int old_y=state.y;
    update(&ctx,&input,1U);assert(state.y==old_y+1);
    input.touches[0]=(p4_game_point_t){319U,199U};update(&ctx,&input,1U);
    /* Render each phase into a padded surface; canaries catch every edge write. */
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
    input=(p4_game_input_t){0};update(&ctx,&input,16U);
    input=(p4_game_input_t){.pressed=P4_BUTTON_BACK};assert(game_update(&ctx,&input,16U)==P4_GAME_EXIT_TO_LAUNCHER);
    input=(p4_game_input_t){.touch_valid=true,.touch_count=1U};input.touches[0]=(p4_game_point_t){20U,10U};state.touching=false;
    assert(game_update(&ctx,&input,16U)==P4_GAME_EXIT_TO_LAUNCHER);
    puts("Block Stack rules passed: input, repeat, rotation, collision, soft drop, lock, clear, collapse, win, overflow, retry, pause, touch and render bounds.");
    return 0;
}
