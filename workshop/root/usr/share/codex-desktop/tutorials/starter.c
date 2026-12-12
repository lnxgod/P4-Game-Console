/* Native tutorial examples 2–4. Reuse the child's assets; adapt rules to their idea. */
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
#include "p4/game.h"
#include "p4/draw.h"
#include "p4/presentation.h"
#include "choices.h"
#include "sprites.h"
#ifndef TUTORIAL_LEVEL
#define TUTORIAL_LEVEL 2
#endif
#if TUTORIAL_LEVEL < 2 || TUTORIAL_LEVEL > 4
#error Tutorial starter supports levels 2 through 4 only
#endif

typedef enum { READY, PLAY, PAUSED, BETWEEN, WON, LOST } phase_t;
typedef struct { int32_t x,y,vx,vy; bool active,rock; } drop_t;
typedef struct {
    phase_t phase;
    int32_t player,py;
    unsigned score,hearts,spawned,clock,cooldown,flash;
    unsigned power,charge,level,keys,wave,wave_clock,invulnerable;
    uint32_t seed;
    bool touching;
    drop_t drops[12];
} tutorial_state_t;
typedef struct { int x,y,w,h; } wall_t;
static uint32_t random_next(tutorial_state_t *s) {s->seed=s->seed*1664525U+1013904223U;return s->seed;}
static unsigned decrease(unsigned value,unsigned dt) {return value>dt?value-dt:0U;}
static int32_t absolute(int32_t value) {return value<0?-value:value;}
static void tone(p4_game_context_t *ctx,uint16_t note) {(void)p4_game_play_tone(ctx,note,90U,3U,P4_WAVE_TRIANGLE);}
static void reset(tutorial_state_t *s) {
    memset(s,0,sizeof(*s));s->phase=READY;s->player=160*256;s->py=156*256;
    s->hearts=START_HEARTS;s->seed=451U;s->level=1U;s->wave=1U;
}
static void room_start(tutorial_state_t *s) {
    s->player=34*256;s->py=154*256;s->keys=0U;s->clock=0U;
    memset(s->drops,0,sizeof(s->drops));
    const int positions[2][3][2]={{{50,55},{258,144},{0,0}},{{58,52},{260,142},{270,48}}};
    unsigned count=s->level==1U?2U:3U;
    for(unsigned i=0U;i<count;i++)s->drops[i]=(drop_t){.x=positions[s->level-1U][i][0]*256,.y=positions[s->level-1U][i][1]*256,.active=true};
}
static void wave_start(tutorial_state_t *s) {
    s->player=160*256;s->py=145*256;s->wave_clock=0U;s->cooldown=450U;s->spawned=0U;s->invulnerable=700U;
    memset(s->drops,0,sizeof(s->drops));
}
static bool game_start(p4_game_context_t *ctx) {
    if(ctx==NULL||ctx->state==NULL||ctx->state_bytes<sizeof(tutorial_state_t))return false;
    reset(ctx->state);return true;
}
static unsigned room_walls(unsigned level,wall_t out[3]) {
    if(level==1U){out[0]=(wall_t){105,42,12,86};out[1]=(wall_t){203,93,12,75};return 2U;}
    out[0]=(wall_t){96,78,116,12};out[1]=(wall_t){140,118,126,12};out[2]=(wall_t){222,38,12,54};return 3U;
}
static bool blocked(unsigned level,int32_t x,int32_t y) {
    wall_t walls[3];unsigned count=room_walls(level,walls);
    for(unsigned i=0U;i<count;i++) {
        wall_t w=walls[i];
        if(x+8*256>w.x*256&&x-8*256<(w.x+w.w)*256&&y+8*256>w.y*256&&y-8*256<(w.y+w.h)*256)return true;
    }
    return false;
}
static void move_player(tutorial_state_t *s,const p4_game_input_t *in,unsigned dt,bool two_dimensional,bool maze) {
    int32_t amount=(int32_t)dt*(s->power>0U?24:48),dx=0,dy=0;
    if(in->touch_valid&&in->touch_count>0U&&in->touches[0].y>=25U) {
        dx=(int32_t)in->touches[0].x*256-s->player;
        if(two_dimensional)dy=(int32_t)in->touches[0].y*256-s->py;
        if(dx>amount)dx=amount;if(dx<-amount)dx=-amount;
        if(dy>amount)dy=amount;if(dy<-amount)dy=-amount;
    }else {
        if((in->held&P4_BUTTON_LEFT)!=0U)dx-=amount;
        if((in->held&P4_BUTTON_RIGHT)!=0U)dx+=amount;
        if(two_dimensional&&(in->held&P4_BUTTON_UP)!=0U)dy-=amount;
        if(two_dimensional&&(in->held&P4_BUTTON_DOWN)!=0U)dy+=amount;
    }
    int32_t x=s->player+dx,y=s->py+dy;
    if(x<20*256)x=20*256;if(x>300*256)x=300*256;
    if(y<52*256)y=52*256;if(y>166*256)y=166*256;
    if(!maze||!blocked(s->level,x,s->py))s->player=x;
    if(!maze||!blocked(s->level,s->player,y))s->py=y;
}
static void hurt(p4_game_context_t *ctx,tutorial_state_t *s) {
    if(s->invulnerable>0U)return;
    if(s->hearts>0U)s->hearts--;s->flash=250U;s->invulnerable=900U;tone(ctx,165U);
    if(s->hearts==0U)s->phase=LOST;
}
static void update_power(p4_game_context_t *ctx,tutorial_state_t *s,const p4_game_input_t *in,unsigned dt,bool tapped) {
    s->power=decrease(s->power,dt);s->charge=decrease(s->charge,dt);
    bool power_tap=tapped&&in->touches[0].y<25U&&in->touches[0].x>=208U&&in->touches[0].x<268U;
    if(((in->pressed&P4_BUTTON_A)!=0U||power_tap)&&s->charge==0U) {s->power=2500U;s->charge=6500U;tone(ctx,880U);}
    move_player(s,in,dt,false,false);
    if(s->cooldown>dt)s->cooldown-=dt;
    else {
        s->cooldown=700U;
        for(unsigned i=0U;i<12U;i++)if(!s->drops[i].active) {
            s->drops[i]=(drop_t){.x=(int32_t)(30U+random_next(s)%260U)*256,.y=58*256,.active=true,.rock=(s->spawned%4U)==3U};s->spawned++;break;
        }
    }
    for(unsigned i=0U;i<12U;i++) {
        drop_t *d=&s->drops[i];if(!d->active)continue;
        int32_t old=d->y;d->y+=(int32_t)dt*16;
        if(old<155*256&&d->y>=155*256) {
            int32_t reach=(s->power>0U&&!d->rock?48:28)*256;
            if(absolute(d->x-s->player)<=reach) {
                d->active=false;
                if(d->rock)hurt(ctx,s);
                else {s->score++;s->flash=100U;tone(ctx,660U);if(s->score>=12U)s->phase=WON;}
            }
        }
        if(d->y>176*256)d->active=false;
        if(s->phase!=PLAY)break;
    }
}
static void update_world(p4_game_context_t *ctx,tutorial_state_t *s,const p4_game_input_t *in,unsigned dt) {
    move_player(s,in,dt,true,true);
    for(unsigned i=0U;i<3U;i++)if(s->drops[i].active&&absolute(s->drops[i].x-s->player)<13*256&&absolute(s->drops[i].y-s->py)<13*256) {
        s->drops[i].active=false;s->keys++;s->score++;tone(ctx,660U);
    }
    unsigned needed=s->level==1U?2U:3U;
    if(s->keys>=needed&&absolute(s->player-286*256)<14*256&&absolute(s->py-52*256)<14*256) {
        s->phase=s->level==1U?BETWEEN:WON;tone(ctx,880U);
    }
}
static void spawn_enemy(tutorial_state_t *s) {
    for(unsigned i=0U;i<12U;i++)if(!s->drops[i].active) {
        drop_t d={.active=true,.rock=true};
        if(s->wave==1U){d.x=(int32_t)(35U+(s->spawned%5U)*62U)*256;d.y=60*256;d.vy=22;}
        else if(s->wave==2U){bool left=(s->spawned%2U)==0U;d.x=(left?12:308)*256;d.y=(int32_t)(60U+(s->spawned%4U)*27U)*256;d.vx=left?30:-30;}
        else {d.x=(int32_t)(35U+random_next(s)%250U)*256;d.y=60*256;int32_t dx=s->player-d.x,dy=s->py-d.y;int32_t divisor=absolute(dx)>absolute(dy)?absolute(dx):absolute(dy);if(divisor<256)divisor=256;d.vx=dx*30/divisor;d.vy=dy*30/divisor;}
        s->drops[i]=d;s->spawned++;break;
    }
}
static void update_challenge(p4_game_context_t *ctx,tutorial_state_t *s,const p4_game_input_t *in,unsigned dt) {
    move_player(s,in,dt,true,false);s->wave_clock+=dt;
    if(s->cooldown>dt)s->cooldown-=dt;else {s->cooldown=s->wave==3U?550U:700U;spawn_enemy(s);}
    for(unsigned i=0U;i<12U;i++)if(s->drops[i].active) {
        drop_t *d=&s->drops[i];d->x+=d->vx*(int32_t)dt;d->y+=d->vy*(int32_t)dt;
        if(absolute(d->x-s->player)<15*256&&absolute(d->y-s->py)<15*256){d->active=false;hurt(ctx,s);}
        if(d->x<0||d->x>320*256||d->y<25*256||d->y>185*256)d->active=false;
        if(s->phase!=PLAY)break;
    }
    if(s->phase==PLAY&&s->wave_clock>=12000U){s->score++;s->phase=s->wave==3U?WON:BETWEEN;tone(ctx,880U);}
}
static p4_game_result_t game_update(p4_game_context_t *ctx,const p4_game_input_t *in,uint32_t elapsed) {
    if(ctx==NULL||ctx->state==NULL||in==NULL)return P4_GAME_ERROR;
    tutorial_state_t *s=ctx->state;
    bool touching=in->touch_valid&&in->touch_count>0U,tapped=touching&&!s->touching;s->touching=touching;
    if((in->pressed&P4_BUTTON_BACK)!=0U||(tapped&&in->touches[0].x<50U&&in->touches[0].y<25U))return P4_GAME_EXIT_TO_LAUNCHER;
    if(s->phase==READY||s->phase==WON||s->phase==LOST||s->phase==BETWEEN) {
        if((in->pressed&(P4_BUTTON_A|P4_BUTTON_START))!=0U||tapped) {
            if(s->phase==BETWEEN){if(TUTORIAL_LEVEL==3){s->level++;room_start(s);}else{s->wave++;wave_start(s);}}
            else {reset(s);if(TUTORIAL_LEVEL==3)room_start(s);if(TUTORIAL_LEVEL==4)wave_start(s);}
            s->phase=PLAY;s->touching=touching;tone(ctx,523U);
        }
        return P4_GAME_CONTINUE;
    }
    if((in->pressed&P4_BUTTON_START)!=0U||(tapped&&in->touches[0].x>=268U&&in->touches[0].y<25U)){s->phase=s->phase==PAUSED?PLAY:PAUSED;return P4_GAME_CONTINUE;}
    if(s->phase==PAUSED){if((in->pressed&P4_BUTTON_A)!=0U||tapped)s->phase=PLAY;return P4_GAME_CONTINUE;}
    unsigned dt=elapsed>50U?50U:elapsed;s->clock+=dt;s->flash=decrease(s->flash,dt);s->invulnerable=decrease(s->invulnerable,dt);
    if(TUTORIAL_LEVEL==2)update_power(ctx,s,in,dt,tapped);
    else if(TUTORIAL_LEVEL==3)update_world(ctx,s,in,dt);
    else update_challenge(ctx,s,in,dt);
    return P4_GAME_CONTINUE;
}
static void text(p4_game_surface_t *surface,int x,int y,const char *str,unsigned size,uint16_t color){p4_ui_text(surface,x,y,str,color,size,96U);}
static void centered(p4_game_surface_t *surface,int y,const char *str,unsigned size,uint16_t color){text(surface,(768-p4_ui_text_width(str,size,96U))/2,y,str,size,color);}
static int screen(int32_t position){return (int)(position*3/320);}
static void sprite(p4_game_surface_t *surface,int x,int y,const uint16_t *data,unsigned side){p4_draw_sprite_rgb565(surface,x-(int)side/2,y-(int)side/2,data,side,side,side,true,0xf81fU);}
static void small_cart(p4_game_surface_t *surface,int x,int y) {
    for(unsigned py=0U;py<44U;py++)for(unsigned px=0U;px<44U;px++) {
        uint16_t color=sprite_cart[(py*112U/44U)*112U+px*112U/44U];
        if(color!=0xf81fU)p4_draw_pixel(surface,x+(int)px-22,y+(int)py-22,color);
    }
}
static void key_sprite(p4_game_surface_t *surface,int x,int y) {
    p4_draw_fill_circle(surface,x-6,y-5,11,0xffcfU);p4_draw_fill_circle(surface,x-6,y-5,5,0x0824U);
    p4_draw_fill_rect(surface,x,y,18,7,0xffcfU);p4_draw_fill_rect(surface,x+12,y+4,6,10,0xffcfU);
}
static bool game_render(p4_game_context_t *ctx,p4_game_surface_t *surface) {
    if(ctx==NULL||ctx->state==NULL||!p4_surface_valid(surface)||surface->width!=768U||surface->height!=480U)return false;
    tutorial_state_t *s=ctx->state;p4_draw_clear(surface,0x0824U);
    uint16_t world=THEME_COLOR;if(TUTORIAL_LEVEL==3&&s->level==2U)world=0x194aU;
    p4_draw_fill_rect(surface,12,66,744,357,world);
    p4_ui_round_rect(surface,8,9,112,46,12,0x2949U);text(surface,28,18,"Home",23U,0xffffU);
    unsigned title_size=24U;while(title_size>18U&&p4_ui_text_width(GAME_TITLE,title_size,15U)>290)title_size--;
    text(surface,133,18,GAME_TITLE,title_size,0xffffU);
    p4_ui_round_rect(surface,650,9,106,46,12,0x2949U);text(surface,663,18,"Pause",23U,0xffffU);
    if(TUTORIAL_LEVEL==2) {
        p4_ui_round_rect(surface,501,9,137,46,12,s->charge==0U?0x0597U:0x2949U);text(surface,511,20,s->power>0U?"Power ON":s->charge==0U?"Power / A":"Charging",20U,0xffffU);
        char counter[]="Catch: 00 / 12   Hearts: 3";counter[7]=(char)('0'+s->score/10U);counter[8]=(char)('0'+s->score%10U);counter[25]=(char)('0'+s->hearts);
        text(surface,28,78,counter,23U,0xffcfU);
        if(s->power>0U)p4_draw_rect(surface,screen(s->player)-114,345,228,62,0x6fffU);
    }else if(TUTORIAL_LEVEL==3) {
        char counter[]="World 1 / 2   Keys 0 / 2";counter[6]=(char)('0'+s->level);counter[19]=(char)('0'+s->keys);counter[23]=(char)('0'+(s->level==1U?2U:3U));
        text(surface,28,78,counter,23U,0xffcfU);
        wall_t walls[3];unsigned count=room_walls(s->level,walls);
        for(unsigned i=0U;i<count;i++)p4_draw_fill_rect(surface,walls[i].x*12/5,walls[i].y*12/5,walls[i].w*12/5,walls[i].h*12/5,0x632cU);
        bool unlocked=s->keys>=(s->level==1U?2U:3U);p4_ui_round_rect(surface,657,92,59,58,9,unlocked?0x0597U:0x3186U);text(surface,661,111,unlocked?"GO":"?",21U,0xffffU);
    }else {
        char counter[]="Wave 1 / 3   Hearts: 3";counter[5]=(char)('0'+s->wave);counter[21]=(char)('0'+s->hearts);text(surface,28,78,counter,23U,0xffcfU);
        unsigned remaining=s->wave_clock>=12000U?0U:12000U-s->wave_clock;
        p4_draw_fill_rect(surface,495,83,240,10,0x3186U);p4_draw_fill_rect(surface,495,83,(int)(remaining*240U/12000U),10,0x6fffU);
    }
    for(unsigned i=0U;i<12U;i++)if(s->drops[i].active){drop_t *d=&s->drops[i];if(TUTORIAL_LEVEL==3)key_sprite(surface,screen(d->x),screen(d->y));else sprite(surface,screen(d->x),screen(d->y),d->rock?sprite_rock:(TREASURE_GEM?sprite_gem:sprite_star),64U);}
    if(TUTORIAL_LEVEL==2)sprite(surface,screen(s->player),391,sprite_cart,112U);
    else {if(s->invulnerable>0U)p4_draw_rect(surface,screen(s->player)-25,screen(s->py)-25,50,50,0xffcfU);small_cart(surface,screen(s->player),screen(s->py));}
    const char *instruction=TUTORIAL_LEVEL==2?"Drag / arrows: move    A / Power: attract, but move slower":TUTORIAL_LEVEL==3?"Drag / arrows: explore    Find every key, then the glowing door":"Drag / arrows: dodge    Watch the pattern    Survive three waves";
    centered(surface,448,instruction,18U,0xc618U);
    if(s->phase!=PLAY) {
        p4_ui_round_rect(surface,95,128,578,248,24,0x1086U);
        const char *headline=s->phase==READY?GAME_TITLE:s->phase==PAUSED?"Take a breather":s->phase==BETWEEN?(TUTORIAL_LEVEL==3?"A new place awaits!":"You spotted the pattern!"):s->phase==WON?"You did it!":"Try a new strategy?";
        unsigned size=34U;while(size>22U&&p4_ui_text_width(headline,size,48U)>536)size--;
        centered(surface,148,headline,size,0xffcfU);
        const char *detail=s->phase==PAUSED?"Your game is waiting for you.":s->phase==BETWEEN?(TUTORIAL_LEVEL==3?"Find three keys in the next world.":s->wave==1U?"Next: rocks sweep from the sides.":"Next: rocks aim where you were."):s->phase==WON?"What would you change next?":TUTORIAL_LEVEL==2?"Time your power. Catch 12. Dodge rocks.":TUTORIAL_LEVEL==3?"Find keys. Unlock doors. Explore two worlds.":"Read three patterns. Dodge until each wave ends.";
        centered(surface,213,detail,21U,0xffffU);
        p4_ui_round_rect(surface,222,280,324,64,18,0x0597U);centered(surface,297,s->phase==PAUSED||s->phase==BETWEEN?"Tap or A to continue":s->phase==READY?"Tap or A to play":"Tap or A to retry",24U,0xffffU);
    }
    return true;
}
static void game_stop(p4_game_context_t *ctx){p4_game_stop_audio(ctx);}
const p4_game_descriptor_t p4_@SLUG@_game={
 .api_version=P4_GAME_API_VERSION,.launcher_id=LAUNCHER_ID,.id=GAME_ID,.title=GAME_TITLE,
 .subtitle=TUTORIAL_LEVEL==2?"TIME YOUR POWER":TUTORIAL_LEVEL==3?"EXPLORE TWO WORLDS":"MASTER THREE PATTERNS",.accent_rgb565=0x05ffU,
 .required_capabilities=P4_GAME_CAP_VIDEO|P4_GAME_CAP_CONTROLS|P4_GAME_CAP_VIDEO_HIGH_RES,.optional_capabilities=P4_GAME_CAP_AUDIO_TONE,
 .state_bytes=sizeof(tutorial_state_t),.start=game_start,.update=game_update,.render=game_render,.stop=game_stop,
};
