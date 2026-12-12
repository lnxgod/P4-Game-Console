/* Mission 1 native Game API v1 starter. No platform drivers or dynamic state. */
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
#include "p4/game.h"
#include "p4/draw.h"
#include "p4/presentation.h"
#include "choices.h"
#include "sprites.h"

typedef enum { READY, PLAY, PAUSED, WON, LOST } phase_t;
typedef struct { int32_t x, y; bool active, rock; } drop_t;
typedef struct {
    phase_t phase;
    int32_t player;
    unsigned score, hearts, spawned, clock, cooldown, flash;
    uint32_t seed;
    bool touching;
    drop_t drops[8];
} catch_state_t;

static uint32_t random_next(catch_state_t *s) { s->seed=s->seed*1664525U+1013904223U; return s->seed; }
static void reset(catch_state_t *s) {
    memset(s,0,sizeof(*s));s->phase=READY;s->player=160*256;s->hearts=START_HEARTS;s->seed=451U;
}
static void tone(p4_game_context_t *ctx, uint16_t note) { (void)p4_game_play_tone(ctx,note,90U,3U,P4_WAVE_TRIANGLE); }
static bool game_start(p4_game_context_t *ctx) {
    if(ctx==NULL||ctx->state==NULL||ctx->state_bytes<sizeof(catch_state_t))return false;
    reset(ctx->state);return true;
}
static p4_game_result_t game_update(p4_game_context_t *ctx,const p4_game_input_t *in,uint32_t elapsed) {
    if(ctx==NULL||ctx->state==NULL||in==NULL)return P4_GAME_ERROR;
    catch_state_t *s=ctx->state;
    if((in->pressed&P4_BUTTON_BACK)!=0U)return P4_GAME_EXIT_TO_LAUNCHER;
    bool touching=in->touch_valid&&in->touch_count>0U;
    bool tapped=touching&&!s->touching;
    s->touching=touching;
    if(s->phase!=PLAY&&s->phase!=PAUSED) {
        if((in->pressed&(P4_BUTTON_A|P4_BUTTON_START))!=0U||tapped) {
            reset(s);s->phase=PLAY;s->touching=touching;tone(ctx,523U);
        }
        return P4_GAME_CONTINUE;
    }
    if((in->pressed&P4_BUTTON_START)!=0U || (tapped&&in->touches[0].x>=268U&&in->touches[0].y<25U)) {
        s->phase=s->phase==PAUSED?PLAY:PAUSED;return P4_GAME_CONTINUE;
    }
    if(s->phase==PAUSED) {
        if((in->pressed&P4_BUTTON_A)!=0U||tapped)s->phase=PLAY;
        return P4_GAME_CONTINUE;
    }
    uint32_t dt=elapsed>50U?50U:elapsed;
    s->clock+=dt;
    if(touching&&in->touches[0].y>=25U)s->player=(int32_t)in->touches[0].x*256;
    else {
        int32_t delta=(int32_t)dt*48;
        if((in->held&P4_BUTTON_LEFT)!=0U)s->player-=delta;
        if((in->held&P4_BUTTON_RIGHT)!=0U)s->player+=delta;
    }
    if(s->player<24*256)s->player=24*256;
    if(s->player>296*256)s->player=296*256;
    s->flash=s->flash>dt?s->flash-dt:0U;
    if(s->cooldown>dt)s->cooldown-=dt;
    else {
        s->cooldown=CHALLENGE?650U:900U;
        for(unsigned i=0;i<8U;i++)if(!s->drops[i].active) {
            s->drops[i]=(drop_t){.x=(int32_t)(30U+random_next(s)%260U)*256,.y=44*256,.active=true,.rock=(s->spawned%4U)==3U};
            s->spawned++;break;
        }
    }
    for(unsigned i=0;i<8U;i++) {
        drop_t *d=&s->drops[i];if(!d->active)continue;
        int32_t old=d->y;
        d->y+=(int32_t)dt*(CHALLENGE?17:13);
        if(old<155*256&&d->y>=155*256) {
            int32_t distance=d->x-s->player;if(distance<0)distance=-distance;
            int32_t reach=((MAGNET&&!d->rock)?45:29)*256;
            if(distance<=reach) {
                d->active=false;s->flash=160U;
                if(d->rock) { if(s->hearts>0U)s->hearts--;tone(ctx,165U);if(s->hearts==0U)s->phase=LOST; }
                else {s->score++;tone(ctx,(uint16_t)(600U+s->score*30U));if(s->score>=10U)s->phase=WON;}
            }
        }
        if(d->y>170*256)d->active=false;
        if(s->phase!=PLAY)break;
    }
    return P4_GAME_CONTINUE;
}
static void text(p4_game_surface_t *surface,int x,int y,const char *str,unsigned size,uint16_t color) {
    p4_ui_text(surface,x,y,str,color,size,48U);
}
static void centered(p4_game_surface_t *surface,int y,const char *str,unsigned size,uint16_t color) {
    text(surface,(768-p4_ui_text_width(str,size,48U))/2,y,str,size,color);
}
static void sprite(p4_game_surface_t *surface,int x,int y,const uint16_t *data,unsigned side) {
    p4_draw_sprite_rgb565(surface,x-(int)side/2,y-(int)side/2,data,side,side,side,true,0xf81fU);
}
static bool game_render(p4_game_context_t *ctx,p4_game_surface_t *surface) {
    if(ctx==NULL||ctx->state==NULL||!p4_surface_valid(surface)||surface->width!=768U||surface->height!=480U)return false;
    catch_state_t *s=ctx->state;
    p4_draw_clear(surface,0x0824U);
    p4_draw_fill_rect(surface,12,64,744,355,THEME_COLOR);
    for(unsigned i=0;i<32U;i++) {
        int x=26+(int)((i*107U)%708U),y=80+(int)((i*73U+s->clock/60U)%314U);
        p4_draw_fill_circle(surface,x,y,(i%3U==0U)?2:1,0x8cf5U);
    }
    char score[]=" 0 / 10   3 hearts";score[0]=s->score>=10U?'1':' ';score[1]=(char)('0'+s->score%10U);score[10]=(char)('0'+s->hearts);
    p4_ui_round_rect(surface,8,9,112,46,12,0x2949U);text(surface,28,18,"Home",23U,0xffffU);
    unsigned title_size=26U;while(title_size>18U&&p4_ui_text_width(GAME_TITLE,title_size,15U)>270)title_size--;
    text(surface,136,18,GAME_TITLE,title_size,0xffffU);text(surface,420,20,score,22U,0xffcfU);
    p4_ui_round_rect(surface,650,9,106,46,12,0x2949U);text(surface,663,18,"Pause",23U,0xffffU);
    for(unsigned i=0;i<8U;i++)if(s->drops[i].active) {
        drop_t *d=&s->drops[i];
        sprite(surface,(int)(d->x*3/320),(int)(d->y*3/320),d->rock?sprite_rock:(TREASURE_GEM?sprite_gem:sprite_star),64U);
    }
    int player=(int)(s->player*3/320);
    if(MAGNET)p4_draw_rect(surface,player-104,340,208,68,0x6fffU);
    sprite(surface,player,391,sprite_cart,112U);
    if(s->flash>0U)p4_draw_rect(surface,player-57,334,114,113,0xffffU);
    centered(surface,448,"Drag to move  |  Left / Right  |  Back: home",20U,0xc618U);
    if(s->phase!=PLAY) {
        p4_ui_round_rect(surface,110,118,548,238,24,0x1086U);
        const char *headline=s->phase==READY?GAME_TITLE:s->phase==PAUSED?"Take a breather":s->phase==WON?"You caught 10!":"Ready for a rematch?";
        centered(surface,145,headline,36U,0xffcfU);
        centered(surface,204,s->phase==PAUSED?"Your game is waiting for you.":s->phase==WON?"You made this game. Nice catching!":"Catch treasures. Dodge the rocks.",24U,0xffffU);
        p4_ui_round_rect(surface,228,263,312,64,18,0x0597U);
        centered(surface,280,s->phase==PAUSED?"Tap to continue":s->phase==READY?"Tap or A to play":"Tap or A to retry",25U,0xffffU);
    }
    return true;
}
static void game_stop(p4_game_context_t *ctx) {p4_game_stop_audio(ctx);}
const p4_game_descriptor_t p4_@SLUG@_game={
    .api_version=P4_GAME_API_VERSION,.launcher_id=LAUNCHER_ID,.id=GAME_ID,.title=GAME_TITLE,
    .subtitle="CATCH TREASURES - DODGE ROCKS",.accent_rgb565=0x05ffU,
    .required_capabilities=P4_GAME_CAP_VIDEO|P4_GAME_CAP_CONTROLS|P4_GAME_CAP_VIDEO_HIGH_RES,
    .optional_capabilities=P4_GAME_CAP_AUDIO_TONE,.state_bytes=sizeof(catch_state_t),
    .start=game_start,.update=game_update,.render=game_render,.stop=game_stop,
};
