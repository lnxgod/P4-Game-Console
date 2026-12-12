#ifdef NDEBUG
#undef NDEBUG
#endif
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include "p4/game.h"
#include "../src/state.h"
#include "pilot.h"

extern const p4_game_descriptor_t p4_sunbreak_game;
static _Alignas(max_align_t) unsigned char state[P4_GAME_MAX_STATE_BYTES];
enum { WIDTH=768, HEIGHT=480, STRIDE=776 };
static uint16_t pixels[STRIDE*HEIGHT+2];

static void replay_simulation(void) {
    Run run;
    sunbreak_active_run=&run;
    sb_init();
    sb_step(START);
    sb_step(0);
    Pilot pilot={.jump=-100};
    unsigned stages=0;
    for(int i=0;i<7000 && g.mode==PLAY;++i) {
        sb_step(pilot_key(&pilot,i));
        if(g.boss==1) stages|=1U;
        if(g.boss==2) stages|=2U;
    }
    assert(g.mode==WON && stages==3U);
    const int best=g.high;
    for(int i=0;i<25;++i) sb_step(0);
    sb_step(START);
    assert(g.mode==PLAY && g.hp==MAX_HP && g.score==0 && g.high==best);
    sunbreak_active_run=NULL;
}
static void sdk_smoke(void) {
    const p4_game_descriptor_t *d=&p4_sunbreak_game;
    p4_game_context_t ctx={.state=state,.state_bytes=d->state_bytes};
    assert(d->state_bytes<=sizeof state);
    assert(p4_game_descriptor_valid(d));
    assert(d->start(&ctx));
    for(unsigned i=0;i<sizeof pixels/sizeof pixels[0];++i) pixels[i]=0x552a;
    p4_game_surface_t s={.pixels=pixels+1,.stride_pixels=STRIDE,.width=WIDTH,.height=HEIGHT};
    assert(d->render(&ctx,&s));
    uint16_t title_pixel=s.pixels[190*STRIDE+198];
    assert(d->update(&ctx,&(p4_game_input_t){.pressed=P4_BUTTON_START},1U)==P4_GAME_CONTINUE);
    assert(d->update(&ctx,&(p4_game_input_t){0},16U)==P4_GAME_CONTINUE);
    assert(d->render(&ctx,&s));
    assert(s.pixels[190*STRIDE+198]!=title_pixel);
    for(unsigned i=0;i<120U;++i) {
        const uint32_t press=i==0 ? P4_BUTTON_A : 0;
        assert(d->update(&ctx,&(p4_game_input_t){.held=P4_BUTTON_RIGHT|P4_BUTTON_B|press,.pressed=press},17U)==P4_GAME_CONTINUE);
    }
    assert(d->update(&ctx,&(p4_game_input_t){.pressed=P4_BUTTON_START},17U)==P4_GAME_CONTINUE);
    assert(d->render(&ctx,&s));
    assert(pixels[0]==0x552a && pixels[STRIDE*HEIGHT+1]==0x552a);
    for(unsigned y=0;y<HEIGHT;++y)
        for(unsigned x=WIDTH;x<STRIDE;++x) assert(s.pixels[y*STRIDE+x]==0x552a);
    s.width=320;s.height=200;
    assert(!d->render(&ctx,&s));
    assert(d->update(&ctx,&(p4_game_input_t){.pressed=P4_BUTTON_BACK},17U)==P4_GAME_EXIT_TO_LAUNCHER);
    d->stop(&ctx);
}
int main(void) {
    replay_simulation();
    sdk_smoke();
    puts("Sunbreak: both simulation bosses, restart, SDK controls, native RGB565 padding, and launcher return passed.");
    return 0;
}
