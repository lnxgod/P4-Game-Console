#include <stdio.h>
#include <assert.h>
#include <stdlib.h>
#include "../src/@SLUG@.c"
static void crossing(catch_state_t *s,bool rock) { s->drops[0]=(drop_t){s->player,155*256-1,true,rock};s->cooldown=999U; }
int main(void) {
    catch_state_t state;
    p4_game_context_t ctx={.state=&state,.state_bytes=sizeof(state)};
    p4_game_input_t input={0};
    assert(game_start(&ctx));assert(state.phase==READY);
    input.pressed=P4_BUTTON_A;assert(game_update(&ctx,&input,16U)==P4_GAME_CONTINUE);assert(state.phase==PLAY);input.pressed=0;
    crossing(&state,false);game_update(&ctx,&input,16U);assert(state.score==1U);
    crossing(&state,true);game_update(&ctx,&input,16U);assert(state.hearts==START_HEARTS-1U);
    unsigned clock=state.clock;input.pressed=P4_BUTTON_START;game_update(&ctx,&input,16U);assert(state.phase==PAUSED);
    input.pressed=0;game_update(&ctx,&input,50U);assert(state.clock==clock);
    input.pressed=P4_BUTTON_A;game_update(&ctx,&input,16U);assert(state.phase==PLAY);input.pressed=0;
    input.touch_valid=true;input.touch_count=1;input.touches[0]=(p4_game_point_t){319U,160U};game_update(&ctx,&input,16U);assert(state.player==296*256);
    input.touches[0].x=0U;game_update(&ctx,&input,16U);assert(state.player==24*256);input.touch_valid=false;
    state.player=160*256;
    for(unsigned i=1U;i<10U;i++){crossing(&state,false);game_update(&ctx,&input,16U);}assert(state.phase==WON&&state.score==10U);
    input.pressed=P4_BUTTON_A;game_update(&ctx,&input,16U);assert(state.phase==PLAY&&state.score==0U&&state.hearts==START_HEARTS);input.pressed=0;
    for(unsigned i=0U;i<START_HEARTS;i++){crossing(&state,true);game_update(&ctx,&input,16U);}assert(state.phase==LOST);
    /* Guard canaries and sanitizers detect framebuffer writes beyond native bounds. */
    size_t count=776U*480U;uint16_t *memory=calloc(count+2U,sizeof(uint16_t));assert(memory);memory[0]=0x1234U;memory[count+1U]=0x5678U;
    p4_game_surface_t surface={.pixels=memory+1,.stride_pixels=776U,.width=768U,.height=480U};
    for(size_t y=0;y<480U;y++)for(size_t x=768U;x<776U;x++)memory[1U+y*776U+x]=0x2222U;
    for(int phase=READY;phase<=LOST;phase++){state.phase=(phase_t)phase;assert(game_render(&ctx,&surface));assert(memory[0]==0x1234U&&memory[count+1U]==0x5678U);}
    for(size_t y=0;y<480U;y++)for(size_t x=768U;x<776U;x++)assert(memory[1U+y*776U+x]==0x2222U);
    surface.width=320U;surface.height=200U;assert(!game_render(&ctx,&surface));free(memory);
    input.pressed=P4_BUTTON_BACK;assert(game_update(&ctx,&input,16U)==P4_GAME_EXIT_TO_LAUNCHER);
    puts("Mission rules passed: catch, score, hazards, lives, pause, touch bounds, win, retry and native render bounds.");return 0;
}
