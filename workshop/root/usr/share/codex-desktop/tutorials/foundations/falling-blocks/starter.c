/* Block Stack: a small, original falling-pair foundation. Change one rule, play again. */
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
#include "p4/game.h"
#include "p4/draw.h"
#include "p4/presentation.h"
#include "choices.h"

/* Try changing ROW_GOAL or FALL_MS first. Keep the board within the screen. */
#define BOARD_COLUMNS 6
#define BOARD_ROWS 10
#define ROW_GOAL 4U
#define FALL_MS 700U
#define SOFT_DROP_MS 65U
#define MOVE_REPEAT_MS 160U
#define CELL_SIZE 34
#define BOARD_LEFT 282
#define BOARD_TOP 80

typedef enum { READY, PLAY, PAUSED, WON, LOST } phase_t;
typedef struct {
    phase_t phase;
    uint8_t board[BOARD_ROWS][BOARD_COLUMNS];
    int x, y;
    bool vertical, touching;
    unsigned rows, pieces, fall_ms, repeat_ms, flash_ms;
    int previous_direction;
} blocks_state_t;

/* The second square is right of the pivot, or below it after a turn. */
static bool fits(const blocks_state_t *s, int x, int y, bool vertical) {
    int other_x=x+(vertical?0:1), other_y=y+(vertical?1:0);
    if(x<0||x>=BOARD_COLUMNS||y<0||y>=BOARD_ROWS||
       other_x<0||other_x>=BOARD_COLUMNS||other_y<0||other_y>=BOARD_ROWS)return false;
    return s->board[y][x]==0U&&s->board[other_y][other_x]==0U;
}
static bool spawn_pair(blocks_state_t *s) {
    s->x=BOARD_COLUMNS/2-1;s->y=0;s->vertical=false;s->fall_ms=0U;
    s->repeat_ms=0U;s->previous_direction=0;
    if(!fits(s,s->x,s->y,s->vertical)){s->phase=LOST;return false;}
    return true;
}
static void reset(blocks_state_t *s) {
    memset(s,0,sizeof(*s));s->phase=READY;(void)spawn_pair(s);
}
static bool move_pair(blocks_state_t *s, int direction) {
    if(!fits(s,s->x+direction,s->y,s->vertical))return false;
    s->x+=direction;return true;
}
static bool rotate_pair(blocks_state_t *s) {
    bool next=!s->vertical;
    if(fits(s,s->x,s->y,next)){s->vertical=next;return true;}
    /* A one-cell wall kick makes turning next to the right edge forgiving. */
    if(s->vertical&&fits(s,s->x-1,s->y,next)){s->x--;s->vertical=next;return true;}
    return false;
}
static unsigned clear_rows(blocks_state_t *s) {
    unsigned cleared=0U;
    int destination=BOARD_ROWS-1;
    for(int source=BOARD_ROWS-1;source>=0;source--) {
        bool full=true;
        for(int x=0;x<BOARD_COLUMNS;x++)if(s->board[source][x]==0U)full=false;
        if(full){cleared++;continue;}
        if(destination!=source)memcpy(s->board[destination],s->board[source],sizeof(s->board[source]));
        destination--;
    }
    while(destination>=0){memset(s->board[destination],0,sizeof(s->board[destination]));destination--;}
    s->rows+=cleared;
    if(cleared>0U)s->flash_ms=240U;
    return cleared;
}
static void tone(p4_game_context_t *ctx,uint16_t note) {
    (void)p4_game_play_tone(ctx,note,85U,3U,P4_WAVE_TRIANGLE);
}
static void lock_pair(p4_game_context_t *ctx, blocks_state_t *s) {
    /* A collision must never turn into an out-of-bounds write. */
    if(!fits(s,s->x,s->y,s->vertical)){s->phase=LOST;return;}
    uint8_t color=(uint8_t)(1U+s->pieces%3U);
    s->board[s->y][s->x]=color;
    s->board[s->y+(s->vertical?1:0)][s->x+(s->vertical?0:1)]=color;
    s->pieces++;
    unsigned cleared=clear_rows(s);
    tone(ctx,cleared>0U?784U:330U);
    if(s->rows>=ROW_GOAL){s->phase=WON;return;}
    if(!spawn_pair(s))tone(ctx,165U);
}
static bool game_start(p4_game_context_t *ctx) {
    if(ctx==NULL||ctx->state==NULL||ctx->state_bytes<sizeof(blocks_state_t))return false;
    reset(ctx->state);return true;
}
static p4_game_result_t game_update(p4_game_context_t *ctx,const p4_game_input_t *in,uint32_t elapsed) {
    if(ctx==NULL||ctx->state==NULL||in==NULL)return P4_GAME_ERROR;
    blocks_state_t *s=ctx->state;
    bool touching=in->touch_valid&&in->touch_count>0U&&in->touches[0].x<320U&&in->touches[0].y<200U;
    /* Semantic touch controls own the full gesture, including release. The
       SDK's invisible standard D-pad/A/B regions must not act as well. */
    p4_game_input_t semantic_input=*in;
    if(touching||s->touching) {
        semantic_input.held=semantic_input.pressed=semantic_input.released=0U;
    }
    in=&semantic_input;
    bool tapped=touching&&!s->touching;s->touching=touching;
    unsigned tx=touching?(unsigned)in->touches[0].x*12U/5U:0U;
    unsigned ty=touching?(unsigned)in->touches[0].y*12U/5U:0U;
    if((in->pressed&P4_BUTTON_BACK)!=0U||(tapped&&tx<122U&&ty<60U))return P4_GAME_EXIT_TO_LAUNCHER;
    if(s->phase!=PLAY&&s->phase!=PAUSED) {
        if((in->pressed&(P4_BUTTON_A|P4_BUTTON_START))!=0U||tapped) {
            reset(s);s->phase=PLAY;s->touching=touching;tone(ctx,523U);
        }
        return P4_GAME_CONTINUE;
    }
    if((in->pressed&P4_BUTTON_START)!=0U||(tapped&&tx>=646U&&ty<60U)) {
        s->phase=s->phase==PAUSED?PLAY:PAUSED;return P4_GAME_CONTINUE;
    }
    if(s->phase==PAUSED) {
        if((in->pressed&P4_BUTTON_A)!=0U||tapped)s->phase=PLAY;
        return P4_GAME_CONTINUE;
    }
    unsigned dt=elapsed>50U?50U:(unsigned)elapsed;
    s->flash_ms=s->flash_ms>dt?s->flash_ms-dt:0U;
    bool touch_left=touching&&tx>=32U&&tx<124U&&ty>=230U&&ty<294U;
    bool touch_right=touching&&tx>=136U&&tx<228U&&ty>=230U&&ty<294U;
    bool touch_turn=tapped&&tx>=544U&&tx<736U&&ty>=185U&&ty<251U;
    bool touch_drop=touching&&tx>=544U&&tx<736U&&ty>=278U&&ty<344U;
    int direction=0;
    if(((in->held|in->pressed)&P4_BUTTON_LEFT)!=0U||touch_left)direction--;
    if(((in->held|in->pressed)&P4_BUTTON_RIGHT)!=0U||touch_right)direction++;
    s->repeat_ms=s->repeat_ms>dt?s->repeat_ms-dt:0U;
    if(direction!=0&&(direction!=s->previous_direction||s->repeat_ms==0U)) {
        (void)move_pair(s,direction);s->repeat_ms=MOVE_REPEAT_MS;
    }
    s->previous_direction=direction;
    if((in->pressed&(P4_BUTTON_A|P4_BUTTON_UP))!=0U||touch_turn) {
        if(rotate_pair(s))tone(ctx,440U);
    }
    bool drop=((in->held|in->pressed)&P4_BUTTON_DOWN)!=0U||touch_drop;
    unsigned interval=drop?SOFT_DROP_MS:FALL_MS;
    s->fall_ms+=dt;
    if(s->fall_ms>=interval) {
        s->fall_ms=0U;
        if(fits(s,s->x,s->y+1,s->vertical))s->y++;
        else lock_pair(ctx,s);
    }
    return P4_GAME_CONTINUE;
}
static void text(p4_game_surface_t *surface,int x,int y,const char *str,unsigned size,uint16_t color) {
    p4_ui_text(surface,x,y,str,color,size,48U);
}
static void centered(p4_game_surface_t *surface,int y,const char *str,unsigned size,uint16_t color) {
    text(surface,(768-p4_ui_text_width(str,size,48U))/2,y,str,size,color);
}
/* Two unsigned counters and their labels fit progress[40], without stdio. */
static char *append_number(char *output,unsigned value) {
    char digits[10];unsigned count=0U;
    do{digits[count++]=(char)('0'+value%10U);value/=10U;}while(value!=0U);
    while(count>0U)*output++=digits[--count];
    *output='\0';return output;
}
static void block(p4_game_surface_t *surface,int x,int y,unsigned color) {
    const uint16_t palette[3]={0x36baU,0xfca9U,0xcafaU};
    p4_ui_round_rect(surface,BOARD_LEFT+x*CELL_SIZE+2,BOARD_TOP+y*CELL_SIZE+2,
                      CELL_SIZE-4,CELL_SIZE-4,5,palette[(color-1U)%3U]);
    p4_draw_fill_rect(surface,BOARD_LEFT+x*CELL_SIZE+7,BOARD_TOP+y*CELL_SIZE+6,16,3,0xffffU);
}
static void button(p4_game_surface_t *surface,int x,int y,int width,const char *label) {
    p4_ui_round_rect(surface,x,y,width,64,12,0x296bU);
    text(surface,x+(width-p4_ui_text_width(label,24U,48U))/2,y+18,label,24U,0xffffU);
}
static bool game_render(p4_game_context_t *ctx,p4_game_surface_t *surface) {
    if(ctx==NULL||ctx->state==NULL||!p4_surface_valid(surface)||surface->width!=768U||surface->height!=480U)return false;
    blocks_state_t *s=ctx->state;
    p4_draw_clear(surface,0x0824U);
    p4_ui_round_rect(surface,8,9,112,46,12,0x2949U);text(surface,28,18,"Home",23U,0xffffU);
    unsigned title_size=26U;while(title_size>18U&&p4_ui_text_width(GAME_TITLE,title_size,48U)>480)title_size--;
    text(surface,136,18,GAME_TITLE,title_size,0xffffU);
    p4_ui_round_rect(surface,650,9,106,46,12,0x2949U);text(surface,663,18,"Pause",23U,0xffffU);
    p4_ui_round_rect(surface,BOARD_LEFT-5,BOARD_TOP-5,BOARD_COLUMNS*CELL_SIZE+10,BOARD_ROWS*CELL_SIZE+10,8,s->flash_ms>0U?0xffe0U:0x296bU);
    p4_draw_fill_rect(surface,BOARD_LEFT,BOARD_TOP,BOARD_COLUMNS*CELL_SIZE,BOARD_ROWS*CELL_SIZE,0x1086U);
    for(int y=0;y<BOARD_ROWS;y++)for(int x=0;x<BOARD_COLUMNS;x++) {
        p4_draw_rect(surface,BOARD_LEFT+x*CELL_SIZE,BOARD_TOP+y*CELL_SIZE,CELL_SIZE,CELL_SIZE,0x18e7U);
        if(s->board[y][x]!=0U)block(surface,x,y,s->board[y][x]);
    }
    if(s->phase==PLAY||s->phase==PAUSED) {
        unsigned color=1U+s->pieces%3U;
        block(surface,s->x,s->y,color);
        block(surface,s->x+(s->vertical?0:1),s->y+(s->vertical?1:0),color);
    }
    char progress[40]="Rows: ";char *end=append_number(progress+6U,s->rows);
    memcpy(end," / ",3U);(void)append_number(end+3U,ROW_GOAL);
    text(surface,40,105,progress,25U,0xffcfU);
    text(surface,40,150,"Fill a whole row.",21U,0xffffU);
    text(surface,40,180,"Keep room above!",21U,0xc618U);
    button(surface,32,230,92,"<");button(surface,136,230,92,">");
    button(surface,544,185,192,"Turn");button(surface,544,278,192,"Drop");
    text(surface,562,110,"Pairs fall",24U,0xffffU);
    text(surface,553,143,"one at a time.",21U,0xc618U);
    centered(surface,447,"Arrows: move/drop | Space: turn | Esc: home",19U,0xc618U);
    if(s->phase!=PLAY) {
        p4_ui_round_rect(surface,104,121,560,238,24,0x1086U);
        char goal_text[48]="Fill whole rows. Clear ";
        char *goal_end=append_number(goal_text+23U,ROW_GOAL);
        memcpy(goal_end," to win.",9U);
        const char *headline=s->phase==READY?GAME_TITLE:s->phase==PAUSED?"Take a breather":s->phase==WON?"You cleared the challenge!":"The stack reached the top!";
        centered(surface,146,headline,30U,0xffcfU);
        centered(surface,204,s->phase==PAUSED?"Your blocks will wait.":goal_text,24U,0xffffU);
        p4_ui_round_rect(surface,228,263,312,64,18,0x0597U);
        centered(surface,281,s->phase==PAUSED?"Tap / Space: resume":s->phase==READY?"Tap / Space: play":"Tap / Space: retry",24U,0xffffU);
    }
    return true;
}
static void game_stop(p4_game_context_t *ctx){p4_game_stop_audio(ctx);}
const p4_game_descriptor_t p4_@SLUG@_game={
    .api_version=P4_GAME_API_VERSION,.launcher_id=LAUNCHER_ID,.id=GAME_ID,.title=GAME_TITLE,
    .subtitle="FILL ROWS - KEEP THE STACK LOW",.accent_rgb565=0x36baU,
    .required_capabilities=P4_GAME_CAP_VIDEO|P4_GAME_CAP_CONTROLS|P4_GAME_CAP_VIDEO_HIGH_RES,
    .optional_capabilities=P4_GAME_CAP_AUDIO_TONE,.state_bytes=sizeof(blocks_state_t),
    .start=game_start,.update=game_update,.render=game_render,.stop=game_stop,
};
