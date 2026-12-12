#include "p4/draw.h"
#include "p4/input.h"
#include "state.h"

typedef struct {
    Run run;
    uint32_t held, pending;
    unsigned phase;
} Session;

static bool valid(const p4_game_context_t *ctx) {
    return ctx && ctx->state && ctx->state_bytes == sizeof(Session);
}
static bool start(p4_game_context_t *ctx) {
    if (!valid(ctx)) return false;
    Session *s = ctx->state;
    *s = (Session){0};
    sunbreak_active_run = &s->run;
    sb_init();
    sunbreak_active_run = NULL;
    return true;
}
static unsigned buttons(uint32_t b) {
    unsigned out = 0;
    if (b & P4_BUTTON_LEFT) out |= LEFT;
    if (b & P4_BUTTON_RIGHT) out |= RIGHT;
    if (b & P4_BUTTON_UP) out |= UP;
    if (b & P4_BUTTON_DOWN) out |= DOWN;
    if (b & P4_BUTTON_A) out |= JUMP;
    if (b & P4_BUTTON_B) out |= FIRE;
    if ((b & (P4_BUTTON_DOWN|P4_BUTTON_B)) == (P4_BUTTON_DOWN|P4_BUTTON_B))
        out |= WAVE;
    if (b & P4_BUTTON_START) out |= START;
    return out;
}
static p4_game_result_t update(p4_game_context_t *ctx,
                               const p4_game_input_t *in, uint32_t dt) {
    if (!valid(ctx) || !in) return P4_GAME_ERROR;
    if (in->pressed & P4_BUTTON_BACK) return P4_GAME_EXIT_TO_LAUNCHER;
    Session *s = ctx->state;
    s->held = in->held;
    s->pending |= in->pressed;
    s->phase += (dt > 33U ? 33U : dt) * 60U;
    sunbreak_active_run = &s->run;
    /* At most two ticks per callback. Keep edges between short frames. */
    while (s->phase >= 1000U) {
        sb_step(buttons(s->held | s->pending));
        s->pending = 0;
        unsigned short hz = 0;
        int sound = sb_sound();
        if (sound == S_JUMP) hz=660U;
        if (sound == S_GATE) hz=880U;
        if (sound == S_HURT) hz=180U;
        if (hz) (void)p4_game_play_tone(ctx,hz,45U,2U,P4_WAVE_TRIANGLE);
        s->phase -= 1000U;
    }
    sunbreak_active_run = NULL;
    return P4_GAME_CONTINUE;
}

enum {
    SKY=0x08a5, DARK=0x10c9, STEEL=0x238d, EDGE=0x4df6,
    ORANGE=0xfd0a, WHITE=0xf7ff, RED=0xe24a, RUST=0x7927,
    CYAN=0x6efb, GOLD=0xff24, SOFT=0xa69a, VIOLET=0xa436
};
static int sx(int x) { return x*12/5; }
static int sy(int y) { return 39+y*8/5; }
/* The original logical geometry is drawn directly into the borrowed frame.
   A separate lower band keeps the standard touch controls off the playfield. */
static void tile(p4_game_surface_t *s,int x,int y,int w,int h,uint16_t c) {
    if (x+w<=0 || x>=320) return;
    p4_draw_fill_rect(s,sx(x),sy(y),sx(x+w)-sx(x),sy(y+h)-sy(y),c);
}
static void label(p4_game_surface_t *s,int x,int y,const char *txt,
                  uint16_t c,unsigned scale) {
    p4_draw_text(s,x,y,txt,c,scale,26U);
}
static void score(p4_game_surface_t *s,unsigned v) {
    char text[8]="0000000";
    for (int i=6;i>=0;--i) { text[i]=(char)('0'+v%10U); v/=10U; }
    label(s,575,9,text,WHITE,2U);
}
static void ledge_list(p4_game_surface_t *s,const Ledge *l,int cam,bool solid) {
    for (;l->w;++l) {
        tile(s,l->x-cam,l->y,l->w,solid?FLOOR-l->y:4,STEEL);
        tile(s,l->x-cam,l->y,l->w,2,EDGE);
    }
}
static void playfield(p4_game_surface_t *s,const Run *r) {
    const int cam=r->cam;
    for (int x=0;x<320;++x) {
        if (!pit(cam+x)) tile(s,x,FLOOR,1,19,((cam+x)/20)%2==0?STEEL:DARK);
    }
    ledge_list(s,ledges,cam,false);
    ledge_list(s,walls,cam,true);
    for (const Gap *v=vents;v->w;++v)
        tile(s,v->x-cam,FLOOR-VENT_HEIGHT,v->w,VENT_HEIGHT,RUST);
    for (unsigned k=1;k<4U;++k) tile(s,gates[k]-cam,91,5,FLOOR-91,CYAN);
    for (unsigned k=0;k<ENEMIES;++k) {
        const Enemy *e=&r->e[k];
        if (!e->hp) continue;
        const int x=px(e->x)-cam,y=px(e->y),w=(k==0U && r->boss)?34:12;
        tile(s,x-w/2,y-w/2,w,w,e->flash?WHITE:VIOLET);
        tile(s,x-w/5,y-w/5,2*w/5,2*w/5,GOLD);
    }
    for (unsigned k=0;k<BOLTS;++k) {
        const Bolt *b=&r->b[k];
        if (b->t) tile(s,px(b->x)-cam,px(b->y),6,2,b->foe?RED:CYAN);
    }
    for (unsigned k=0;k<DROPS;++k) {
        const Drop *d=&r->d[k];
        if (d->t) tile(s,px(d->x)-cam-2,px(d->y)-2,5,5,d->kind==HEART?RED:CYAN);
    }
    if (r->boss && r->beam) {
        const Ledge *pad=&ledges[(r->salvos&1)?LEFT_PAD:RIGHT_PAD];
        tile(s,pad->x-cam,pad->y-4,pad->w,3,GOLD);
        if (r->beam<=(1+r->returning)*SWEEP_TICKS) tile(s,0,r->beamy-2,320,5,RED);
    }
    if (r->strike) tile(s,r->targetX-cam-2,0,5,FLOOR,r->strike<=STRIKE_FIRE?RED:ORANGE);
    /* Original geometric EVA suit drawn from five blocks. */
    const int x=px(r->x)-cam,y=px(r->y);
    if (!(r->inv && (r->age&2))) {
        tile(s,x-5,y-17,10,8,WHITE);
        tile(s,x+(r->dir>0?1:-4),y-15,4,4,CYAN);
        tile(s,x-6,y-9,12,6,ORANGE);
        tile(s,x-5,y-3,3,3,WHITE);
        tile(s,x+2,y-3,3,3,WHITE);
    }
    p4_draw_fill_rect(s,0,0,768,36,DARK);
    for (int k=0;k<MAX_HP;++k) p4_draw_fill_rect(s,13+k*24,9,18,17,k<r->hp?RED:SOFT);
    for (int k=0;k<ENERGY;++k) p4_draw_fill_rect(s,109+k*18,13,13,8,k<r->charge?CYAN:STEEL);
    label(s,254,9,r->sector==0?"ARRAY":r->sector==1?"RELAY":"SPIRE",GOLD,2U);
    score(s,(unsigned)(r->score<0?0:r->score));
}
static bool render(p4_game_context_t *ctx,p4_game_surface_t *s) {
    if (!valid(ctx) || !s || s->width!=768U || s->height!=480U || !p4_surface_valid(s))
        return false;
    const Session *state=ctx->state;
    const Run *r=&state->run;
    p4_draw_clear(s,SKY);
    for (int i=0;i<45;++i)
        p4_draw_fill_rect(s,(i*293+768-r->cam/7)%768,48+(i*47)%234,2+(i%3==0),2,SOFT);
    p4_draw_fill_circle(s,600,148,70,ORANGE);
    p4_draw_fill_circle(s,581,135,66,DARK);
    if (r->mode==TITLE) {
        label(s,247,105,"SUNBREAK",WHITE,4U);
        label(s,182,184,"STATION ARRAY PREVIEW",CYAN,2U);
        label(s,196,226,"A OR START TO BEGIN",GOLD,2U);
    } else {
        playfield(s,r);
        if (r->mode!=PLAY) {
            p4_draw_fill_rect(s,164,118,440,122,DARK);
            label(s,240,146,r->mode==PAUSE?"PAUSED":r->mode==LOST?"GAME OVER":"RUN CLEAR",WHITE,3U);
            label(s,211,190,r->mode==PAUSE?"START TO RESUME":"A OR START TO RETRY",CYAN,2U);
        }
    }
    p4_game_draw_standard_controls(s,SOFT,ORANGE,state->held);
    return true;
}
static void stop(p4_game_context_t *ctx) { if (valid(ctx)) p4_game_stop_audio(ctx); }

const p4_game_descriptor_t p4_sunbreak_game={
    .api_version=P4_GAME_API_VERSION, .launcher_id=121U,
    .id="org.p4console.sunbreak", .title="Sunbreak",
    .subtitle="Arcade platformer preview", .accent_rgb565=0x5fea,
    .required_capabilities=P4_GAME_CAP_VIDEO|P4_GAME_CAP_CONTROLS|P4_GAME_CAP_VIDEO_HIGH_RES,
    .optional_capabilities=P4_GAME_CAP_AUDIO_TONE,
    .state_bytes=sizeof(Session), .start=start,.update=update,.render=render,.stop=stop,
};
