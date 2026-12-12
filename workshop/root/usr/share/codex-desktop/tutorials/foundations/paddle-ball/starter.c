/* Bounce Lab: a short paddle-and-brick game with small, bounded physics steps. */
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
#include "p4/game.h"
#include "p4/draw.h"
#include "p4/presentation.h"
#include "choices.h"

/* First remix: change the paddle width or ball speed and play one round. */
#define PADDLE_WIDTH 132
#define PADDLE_SPEED 460
#define BALL_SPEED 230
#define START_BALLS 3U
#define BRICK_COLUMNS 4
#define BRICK_ROWS 2
#define BRICK_COUNT (BRICK_COLUMNS*BRICK_ROWS)
#define BRICK_WIDTH 148
#define BRICK_HEIGHT 24
#define BALL_RADIUS 7
#define PADDLE_Y 402
#define PADDLE_HEIGHT 14
#define ARENA_LEFT 24
#define ARENA_RIGHT 744
#define ARENA_TOP 80
#define ARENA_BOTTOM 436
#define PHYSICS_STEP_MS 8U
#define FIXED 256

typedef enum { READY, SERVE, PLAY, PAUSED, WON, LOST } phase_t;
typedef struct {
    phase_t phase, resume_phase;
    int32_t paddle_x, ball_x, ball_y, vx, vy;
    bool bricks[BRICK_COUNT], touching;
    unsigned score, balls, flash_ms;
} paddle_state_t;

static int brick_x(unsigned index){return 64+(int)(index%(unsigned)BRICK_COLUMNS)*164;}
static int brick_y(unsigned index){return 104+(int)(index/(unsigned)BRICK_COLUMNS)*45;}
static void place_ball(paddle_state_t *s) {
    s->ball_x=s->paddle_x;s->ball_y=(PADDLE_Y-BALL_RADIUS-2)*FIXED;s->vx=0;s->vy=0;
}
static void reset(paddle_state_t *s) {
    memset(s,0,sizeof(*s));s->phase=READY;s->paddle_x=384*FIXED;s->balls=START_BALLS;
    for(unsigned i=0;i<(unsigned)BRICK_COUNT;i++)s->bricks[i]=true;
    place_ball(s);
}
static void tone(p4_game_context_t *ctx,uint16_t note) {
    (void)p4_game_play_tone(ctx,note,65U,3U,P4_WAVE_TRIANGLE);
}
static void serve(paddle_state_t *s) {
    place_ball(s);s->vx=BALL_SPEED*3*FIXED/5;s->vy=-BALL_SPEED*FIXED;s->phase=PLAY;
}
static void clamp_paddle(paddle_state_t *s) {
    int32_t minimum=(ARENA_LEFT+PADDLE_WIDTH/2)*FIXED;
    int32_t maximum=(ARENA_RIGHT-PADDLE_WIDTH/2)*FIXED;
    if(s->paddle_x<minimum)s->paddle_x=minimum;
    if(s->paddle_x>maximum)s->paddle_x=maximum;
}
static void ball_step(p4_game_context_t *ctx,paddle_state_t *s,unsigned dt) {
    int32_t old_x=s->ball_x,old_y=s->ball_y;
    s->ball_x+=s->vx*(int32_t)dt/1000;s->ball_y+=s->vy*(int32_t)dt/1000;
    int32_t left=(ARENA_LEFT+BALL_RADIUS)*FIXED,right=(ARENA_RIGHT-BALL_RADIUS)*FIXED;
    if(s->ball_x<left){s->ball_x=left;if(s->vx<0)s->vx=-s->vx;}
    if(s->ball_x>right){s->ball_x=right;if(s->vx>0)s->vx=-s->vx;}
    if(s->ball_y<(ARENA_TOP+BALL_RADIUS)*FIXED) {
        s->ball_y=(ARENA_TOP+BALL_RADIUS)*FIXED;if(s->vy<0)s->vy=-s->vy;
    }
    int32_t radius=BALL_RADIUS*FIXED;
    int32_t paddle_top=PADDLE_Y*FIXED;
    if(s->vy>0&&old_y+radius<=paddle_top&&s->ball_y+radius>=paddle_top&&
       s->ball_x+radius>=s->paddle_x-(PADDLE_WIDTH/2)*FIXED&&
       s->ball_x-radius<=s->paddle_x+(PADDLE_WIDTH/2)*FIXED) {
        s->ball_y=paddle_top-radius;
        int32_t offset=(s->ball_x-s->paddle_x)/FIXED;
        s->vx=BALL_SPEED*offset*FIXED/(PADDLE_WIDTH/2);
        int32_t maximum=BALL_SPEED*4*FIXED/5,minimum=BALL_SPEED*FIXED/5;
        if(s->vx>maximum)s->vx=maximum;
        if(s->vx< -maximum)s->vx=-maximum;
        if(s->vx>=0&&s->vx<minimum)s->vx=minimum;
        else if(s->vx<0&&s->vx> -minimum)s->vx=-minimum;
        s->vy=-BALL_SPEED*FIXED;tone(ctx,440U);
    }
    for(unsigned i=0;i<(unsigned)BRICK_COUNT;i++)if(s->bricks[i]) {
        int32_t bx=brick_x(i)*FIXED,by=brick_y(i)*FIXED;
        int32_t bx2=bx+BRICK_WIDTH*FIXED,by2=by+BRICK_HEIGHT*FIXED;
        if(s->ball_x+radius<bx||s->ball_x-radius>bx2||s->ball_y+radius<by||s->ball_y-radius>by2)continue;
        s->bricks[i]=false;s->score++;s->flash_ms=140U;tone(ctx,660U);
        if(old_x+radius<=bx&&s->vx>0){s->ball_x=bx-radius;s->vx=-s->vx;}
        else if(old_x-radius>=bx2&&s->vx<0){s->ball_x=bx2+radius;s->vx=-s->vx;}
        else if(old_y+radius<=by&&s->vy>0){s->ball_y=by-radius;s->vy=-s->vy;}
        else {s->ball_y=by2+radius;if(s->vy<0)s->vy=-s->vy;}
        if(s->score>=(unsigned)BRICK_COUNT)s->phase=WON;
        break;
    }
    if(s->phase==PLAY&&s->ball_y-radius>ARENA_BOTTOM*FIXED) {
        if(s->balls>0U)s->balls--;
        s->phase=s->balls==0U?LOST:SERVE;place_ball(s);tone(ctx,165U);
    }
}
static bool game_start(p4_game_context_t *ctx) {
    if(ctx==NULL||ctx->state==NULL||ctx->state_bytes<sizeof(paddle_state_t))return false;
    reset(ctx->state);return true;
}
static p4_game_result_t game_update(p4_game_context_t *ctx,const p4_game_input_t *in,uint32_t elapsed) {
    if(ctx==NULL||ctx->state==NULL||in==NULL)return P4_GAME_ERROR;
    paddle_state_t *s=ctx->state;
    bool touching=in->touch_valid&&in->touch_count>0U&&in->touches[0].x<320U&&in->touches[0].y<200U;
    /* Dragging owns each touch gesture through release. A second touch must
       not activate the SDK's invisible controller or menu buttons. */
    p4_game_input_t semantic_input=*in;
    if(touching||s->touching) {
        semantic_input.held=semantic_input.pressed=semantic_input.released=0U;
    }
    in=&semantic_input;
    bool tapped=touching&&!s->touching;s->touching=touching;
    unsigned tx=touching?(unsigned)in->touches[0].x*12U/5U:0U;
    unsigned ty=touching?(unsigned)in->touches[0].y*12U/5U:0U;
    if((in->pressed&P4_BUTTON_BACK)!=0U||(tapped&&tx<122U&&ty<60U))return P4_GAME_EXIT_TO_LAUNCHER;
    if(s->phase==READY||s->phase==WON||s->phase==LOST) {
        if((in->pressed&(P4_BUTTON_A|P4_BUTTON_START))!=0U||tapped) {
            reset(s);s->touching=touching;serve(s);tone(ctx,523U);
        }
        return P4_GAME_CONTINUE;
    }
    if((in->pressed&P4_BUTTON_START)!=0U||(tapped&&tx>=646U&&ty<60U)) {
        if(s->phase==PAUSED)s->phase=s->resume_phase;
        else{s->resume_phase=s->phase;s->phase=PAUSED;}
        return P4_GAME_CONTINUE;
    }
    if(s->phase==PAUSED) {
        if((in->pressed&P4_BUTTON_A)!=0U||tapped)s->phase=s->resume_phase;
        return P4_GAME_CONTINUE;
    }
    unsigned dt=elapsed>50U?50U:(unsigned)elapsed;
    s->flash_ms=s->flash_ms>dt?s->flash_ms-dt:0U;
    if(touching&&ty>=70U){s->paddle_x=(int32_t)tx*FIXED;clamp_paddle(s);}
    int direction=0;
    if(((in->held|in->pressed)&P4_BUTTON_LEFT)!=0U)direction--;
    if(((in->held|in->pressed)&P4_BUTTON_RIGHT)!=0U)direction++;
    if(s->phase==SERVE) {
        if(!touching){s->paddle_x+=direction*PADDLE_SPEED*(int32_t)dt*FIXED/1000;clamp_paddle(s);}
        place_ball(s);
        if((in->pressed&P4_BUTTON_A)!=0U||(tapped&&ty>=70U)){serve(s);tone(ctx,523U);}
        return P4_GAME_CONTINUE;
    }
    /* No step travels farther than a few pixels at the default speed. A delayed
       frame is capped at 50 ms, so it cannot tunnel through a paddle or brick. */
    while(dt>0U&&s->phase==PLAY) {
        unsigned step=dt>PHYSICS_STEP_MS?PHYSICS_STEP_MS:dt;dt-=step;
        if(!touching){s->paddle_x+=direction*PADDLE_SPEED*(int32_t)step*FIXED/1000;clamp_paddle(s);}
        ball_step(ctx,s,step);
    }
    return P4_GAME_CONTINUE;
}
static void text(p4_game_surface_t *surface,int x,int y,const char *str,unsigned size,uint16_t color) {
    p4_ui_text(surface,x,y,str,color,size,48U);
}
static void centered(p4_game_surface_t *surface,int y,const char *str,unsigned size,uint16_t color) {
    text(surface,(768-p4_ui_text_width(str,size,48U))/2,y,str,size,color);
}
/* Bounded HUD formatting without an unsupported cartridge snprintf import. */
static char *append_number(char *output,unsigned value) {
    char digits[10];unsigned count=0U;
    do{digits[count++]=(char)('0'+value%10U);value/=10U;}while(value!=0U);
    while(count>0U)*output++=digits[--count];
    *output='\0';return output;
}
static bool game_render(p4_game_context_t *ctx,p4_game_surface_t *surface) {
    if(ctx==NULL||ctx->state==NULL||!p4_surface_valid(surface)||surface->width!=768U||surface->height!=480U)return false;
    paddle_state_t *s=ctx->state;
    p4_draw_clear(surface,0x0824U);
    p4_draw_fill_rect(surface,ARENA_LEFT,ARENA_TOP,ARENA_RIGHT-ARENA_LEFT,ARENA_BOTTOM-ARENA_TOP,0x1086U);
    p4_draw_rect(surface,ARENA_LEFT,ARENA_TOP,ARENA_RIGHT-ARENA_LEFT,ARENA_BOTTOM-ARENA_TOP,s->flash_ms>0U?0xffe0U:0x296bU);
    p4_ui_round_rect(surface,8,9,112,46,12,0x2949U);text(surface,28,18,"Home",23U,0xffffU);
    unsigned title_size=26U;while(title_size>18U&&p4_ui_text_width(GAME_TITLE,title_size,48U)>300)title_size--;
    text(surface,136,18,GAME_TITLE,title_size,0xffffU);
    char progress[48];char *end=append_number(progress,s->score);
    memcpy(end," / ",3U);end=append_number(end+3U,(unsigned)BRICK_COUNT);
    memcpy(end,"   Balls ",9U);(void)append_number(end+9U,s->balls);
    text(surface,445,21,progress,19U,0xffcfU);
    p4_ui_round_rect(surface,650,9,106,46,12,0x2949U);text(surface,663,18,"Pause",23U,0xffffU);
    for(unsigned i=0;i<(unsigned)BRICK_COUNT;i++)if(s->bricks[i]) {
        p4_ui_round_rect(surface,brick_x(i),brick_y(i),BRICK_WIDTH,BRICK_HEIGHT,6,i<(unsigned)BRICK_COLUMNS?0xfcaaU:0x36baU);
        p4_draw_fill_rect(surface,brick_x(i)+8,brick_y(i)+5,BRICK_WIDTH-16,3,0xffffU);
    }
    p4_ui_round_rect(surface,(int)(s->paddle_x/FIXED)-PADDLE_WIDTH/2,PADDLE_Y,PADDLE_WIDTH,PADDLE_HEIGHT,7,0xffcfU);
    p4_draw_fill_circle(surface,(int)(s->ball_x/FIXED),(int)(s->ball_y/FIXED),BALL_RADIUS,0xffffU);
    centered(surface,451,"Drag/arrows: move | Space: serve | Esc: home",18U,0xc618U);
    if(s->phase==SERVE) {
        centered(surface,270,"Another ball!",30U,0xffcfU);
        centered(surface,317,"Tap or Space to serve",24U,0xffffU);
    } else if(s->phase!=PLAY) {
        p4_ui_round_rect(surface,104,155,560,210,24,0x1086U);
        const char *headline=s->phase==READY?GAME_TITLE:s->phase==PAUSED?"Take a breather":s->phase==WON?"You cleared the wall!":"Ready for a rematch?";
        centered(surface,177,headline,32U,0xffcfU);
        centered(surface,231,s->phase==PAUSED?"Your ball will wait.":"Bounce the ball. Break every brick.",23U,0xffffU);
        p4_ui_round_rect(surface,228,278,312,64,18,0x0597U);
        centered(surface,296,s->phase==PAUSED?"Tap / Space: resume":s->phase==READY?"Tap / Space: serve":"Tap / Space: retry",24U,0xffffU);
    }
    return true;
}
static void game_stop(p4_game_context_t *ctx){p4_game_stop_audio(ctx);}
const p4_game_descriptor_t p4_@SLUG@_game={
    .api_version=P4_GAME_API_VERSION,.launcher_id=LAUNCHER_ID,.id=GAME_ID,.title=GAME_TITLE,
    .subtitle="BOUNCE - CLEAR THE BRICK WALL",.accent_rgb565=0xffcfU,
    .required_capabilities=P4_GAME_CAP_VIDEO|P4_GAME_CAP_CONTROLS|P4_GAME_CAP_VIDEO_HIGH_RES,
    .optional_capabilities=P4_GAME_CAP_AUDIO_TONE,.state_bytes=sizeof(paddle_state_t),
    .start=game_start,.update=game_update,.render=game_render,.stop=game_stop,
};
