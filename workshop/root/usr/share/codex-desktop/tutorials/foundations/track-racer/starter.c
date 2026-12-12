/* Pocket Rally — a seaside time trial. Move a star or reshape a bend and race it again. */
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
#include "p4/game.h"
#include "p4/draw.h"
#include "p4/presentation.h"
#include "choices.h"
#include "rally_art.h"
#include "rally_audio.h"

#define CRUISE_SPEED 200
#define FAST_SPEED 264
#define BRAKE_SPEED 95
#define BOOST_SPEED 350
#define BOOST_MS 1600U
#define FIXED_STEP_MS 8U
enum { LAP = 7200, SECTION = 480, HORIZON = 149, DEPTH = 39000, CAMERA = 155 };

/* Distance along the road and lane across it. Lane zero is the center. */
typedef struct { int distance, lane; } pickup_t;
static const pickup_t stars[] = {{240,0}, {1320,-47}, {2480,43}, {3610,-52}, {4850,14}, {6180,44}};
/* Each chest shows its item. Move a chest or change its item to remix the race. */
typedef enum { ITEM_NONE, ITEM_BUBBLE, ITEM_JELLY } item_kind_t;
typedef struct { int distance, lane; item_kind_t kind; } item_box_t;
static const item_box_t item_boxes[] = {
    {95, -4, ITEM_BUBBLE}, {980, 24, ITEM_JELLY}, {1820, 30, ITEM_BUBBLE},
    {2740, -32, ITEM_JELLY}, {3850, -22, ITEM_BUBBLE}, {4750, 12, ITEM_JELLY},
    {5610, 8, ITEM_BUBBLE}, {6440, 32, ITEM_JELLY}
};
enum { ITEM_BOX_COUNT = sizeof(item_boxes)/sizeof(item_boxes[0]) };
typedef struct {
    item_kind_t kind;
    int distance_milli, lane, target;
    uint32_t remaining_ms;
} attack_t;
static const int gates[] = {1800, 3600, 5400, LAP};
/* Move one of these landmarks sideways to change the road's actual curvature. */
static const int road_offset[] = {0, 220, 450, 325, 40,-210,-355,-160, 170, 425, 375, 75,-260,-395,-130};
enum { STAR_COUNT = sizeof(stars)/sizeof(stars[0]), GATE_COUNT = sizeof(gates)/sizeof(gates[0]),
       SECTIONS = sizeof(road_offset)/sizeof(road_offset[0]), PACERS = 3, GRID_SIZE = PACERS+1 };
typedef enum { READY, RACING, PAUSED, FINISHED } phase_t;
typedef struct {
    phase_t phase;
    int distance_milli, lane_milli, steer_rate, speed_milli, input_axis;
    unsigned gate, stars_taken, star_mask;
    uint32_t elapsed_ms, accumulator, boost_ms, bump_ms, banner_ms, pass_ms, best_ms;
    bool touching, fire_held;
    item_kind_t held_item, last_fired;
    attack_t attack, previous_attack;
    unsigned box_mask, last_hit;
    uint32_t hit_ms, item_notice_ms, fire_notice_ms, rival_slow_ms[PACERS];
    int rival_loss_milli[PACERS];
    rally_audio_t audio;
} racer_state_t;
typedef struct { int x, y, w, h; unsigned button; const char *label; } control_t;
static const control_t home = {8,8,84,50,P4_BUTTON_BACK,"Home"};
static const control_t retry = {586,8,82,50,0U,"Retry"};
static const control_t pause = {676,8,84,50,P4_BUTTON_START,"Pause"};
static const control_t fire_control = {458,409,100,61,P4_BUTTON_UP,"Fire"};
static const control_t drive_controls[] = {
    {10,409,88,61,P4_BUTTON_LEFT,"<"}, {105,409,88,61,P4_BUTTON_RIGHT,">"},
    {564,409,91,61,P4_BUTTON_B,"Brake"}, {662,409,96,61,P4_BUTTON_A,"Gas"}
};
static int clamp(int n, int low, int high) { return n < low ? low : n > high ? high : n; }
static int absolute(int n) { return n < 0 ? -n : n; }
static int approach(int x, int target, int step) {
    return x < target ? clamp(x + step,x,target) : clamp(x - step,target,x);
}
static int triangle(int x, int period) {
    int n = x % period;
    if (n < 0) n += period;
    return n < period/2 ? n : period-n;
}
static int road_x(int distance) {
    int wrapped = distance % (SECTION * SECTIONS);
    if (wrapped < 0) wrapped += SECTION * SECTIONS;
    int i = wrapped / SECTION;
    int t = (wrapped % SECTION) * 256 / SECTION;
    int a = road_offset[i], b = road_offset[(i+1) % SECTIONS];
    int m = (b-road_offset[(i+SECTIONS-1) % SECTIONS])/2;
    int n = (road_offset[(i+2) % SECTIONS]-a)/2;
    /* Cubic Hermite segments share their tangents at the join. */
    int c = 3*(b-a)-2*m-n, d = 2*(a-b)+m+n;
    return a + t * (m + t * (c + t*d/256)/256)/256;
}
static int racer_distance(const racer_state_t *s) { return s->distance_milli/1000; }
/* The grid, cruising pace and preferred racing line belong to each opponent. */
typedef struct { int grid, pace, lane, weave; } rival_t;
static const rival_t rivals[PACERS] = {
    {114,202,-50,32}, {228,217,46,42}, {350,230,-18,23}
};
static int pacer_progress(const racer_state_t *s,unsigned i) {
    return rivals[i].grid*1000 + (int)s->elapsed_ms*rivals[i].pace - s->rival_loss_milli[i];
}
static int pacer_distance(const racer_state_t *s,unsigned i) { return pacer_progress(s,i)/1000; }
static int pacer_lane(unsigned i,uint32_t ms) {
    return rivals[i].lane + (triangle((int)ms/rivals[i].weave+(int)i*32,100)-25)/2;
}
static unsigned race_position(const racer_state_t *s) {
    unsigned place=1;
    for (unsigned i=0;i<PACERS;i++) {
        if (pacer_progress(s,i)>s->distance_milli) place++;
    }
    return place;
}
static void reset(racer_state_t *s, phase_t phase, bool touching) {
    uint32_t best = phase==READY ? 0U : s->best_ms;
    memset(s, 0, sizeof(*s));
    s->best_ms = best;
    s->phase = phase;
    s->speed_milli = CRUISE_SPEED * 1000;
    s->touching = touching;
}
static uint32_t decay(uint32_t t) { return t > FIXED_STEP_MS ? t-FIXED_STEP_MS : 0U; }

/* A bubble gently follows a nearby racer in front. Jelly stays in the lane
 * where it was dropped. The same adjusted rival positions drive collisions,
 * overtakes, standings and drawing. */
static void use_item(p4_game_context_t *ctx, racer_state_t *s) {
    if (s->held_item == ITEM_NONE) return;
    item_kind_t kind = s->held_item;
    int lane = s->lane_milli/1000;
    attack_t attack = {.kind=kind, .lane=lane, .target=-1};
    if (kind == ITEM_BUBBLE) {
        attack.distance_milli = s->distance_milli + 9000;
        attack.remaining_ms = 1000U;
        int nearest = 350000;
        for (unsigned i=0; i<PACERS; i++) {
            int gap = pacer_progress(s,i)-s->distance_milli;
            if (gap>0 && gap<nearest && absolute(lane-pacer_lane(i,s->elapsed_ms))<=65) {
                nearest=gap;
                attack.target=(int)i;
            }
        }
        rally_audio_play(ctx,&s->audio,SFX_BUBBLE);
    } else {
        attack.distance_milli = s->distance_milli - 20000;
        attack.remaining_ms = 3000U;
        rally_audio_play(ctx,&s->audio,SFX_JELLY);
    }
    if (s->attack.kind!=ITEM_NONE) s->previous_attack=s->attack;
    s->attack=attack;
    s->last_fired=kind;
    s->fire_notice_ms=750U;
    s->held_item=ITEM_NONE;
    s->item_notice_ms=0;
}
static void advance_attack(p4_game_context_t *ctx, racer_state_t *s, attack_t *attack,
                           const int previous[PACERS]) {
    if (attack->kind==ITEM_NONE) return;
    const int from=attack->distance_milli;
    if (attack->kind==ITEM_BUBBLE) {
        attack->distance_milli += 680*(int)FIXED_STEP_MS;
        if (attack->target>=0)
            attack->lane=approach(attack->lane,pacer_lane((unsigned)attack->target,s->elapsed_ms),2);
    }
    for (unsigned i=0; i<PACERS; i++) {
        int rival=pacer_progress(s,i);
        bool bubble=attack->kind==ITEM_BUBBLE;
        bool crossed=bubble ? (from<=previous[i]+10000 && attack->distance_milli>=rival-10000)
                            : (previous[i]<=from && rival>=from);
        if (crossed && absolute(attack->lane-pacer_lane(i,s->elapsed_ms))<=(bubble?22:34)) {
            s->rival_slow_ms[i]=bubble?1000U:1300U;
            s->last_hit=i;
            s->hit_ms=900U;
            attack->kind=ITEM_NONE;
            attack->remaining_ms=0;
            rally_audio_play(ctx,&s->audio,SFX_HIT);
            return;
        }
    }
    attack->remaining_ms=decay(attack->remaining_ms);
    if (attack->remaining_ms==0) attack->kind=ITEM_NONE;
}

static void tick(p4_game_context_t *ctx, racer_state_t *s, unsigned held) {
    const int before_milli = s->distance_milli;
    const int before = racer_distance(s);
    int previous_rivals[PACERS];
    for (unsigned i=0; i<PACERS; i++) {
        previous_rivals[i]=pacer_progress(s,i);
        if (s->rival_slow_ms[i]!=0) {
            uint32_t duration=s->rival_slow_ms[i]<FIXED_STEP_MS?s->rival_slow_ms[i]:FIXED_STEP_MS;
            s->rival_loss_milli[i]+=(rivals[i].pace-72)*(int)duration;
            s->rival_slow_ms[i]-=duration;
        }
    }
    s->elapsed_ms += FIXED_STEP_MS;
    s->hit_ms=decay(s->hit_ms);
    s->fire_notice_ms=decay(s->fire_notice_ms);
    s->item_notice_ms=decay(s->item_notice_ms);
    advance_attack(ctx,s,&s->previous_attack,previous_rivals);
    advance_attack(ctx,s,&s->attack,previous_rivals);
    s->boost_ms = decay(s->boost_ms);
    s->pass_ms = decay(s->pass_ms);
    s->bump_ms = decay(s->bump_ms);
    s->banner_ms = decay(s->banner_ms);
    int axis = ((held & P4_BUTTON_RIGHT) != 0U) - ((held & P4_BUTTON_LEFT) != 0U);
    s->input_axis = axis;
    /* Release the previous turn quickly while keeping light taps easy to aim. */
    int steer_step = s->steer_rate * axis <= 0 ? 32 : 16;
    s->steer_rate = approach(s->steer_rate,axis*166,steer_step);
    int bend = road_x(before+120) - 2*road_x(before) + road_x(before-120);
    int pull = clamp(bend, -86,86) * s->speed_milli / (4 * FAST_SPEED * 1000);
    s->lane_milli = clamp(s->lane_milli + (s->steer_rate-pull)*(int)FIXED_STEP_MS,-123000,123000);
    bool brake = (held & (P4_BUTTON_B | P4_BUTTON_DOWN)) != 0U;
    int target = (held & P4_BUTTON_A) != 0U ? FAST_SPEED : CRUISE_SPEED;
    if (s->boost_ms != 0U) target = BOOST_SPEED;
    if (absolute(s->lane_milli) > 94500 || s->bump_ms != 0U) target = 114;
    if (brake) target = BRAKE_SPEED;
    int acceleration = target == BOOST_SPEED ? 400 : 260;
    if (target*1000 < s->speed_milli) acceleration = 280;
    s->speed_milli = approach(s->speed_milli,target*1000,acceleration*(int)FIXED_STEP_MS);
    s->distance_milli += s->speed_milli*(int)FIXED_STEP_MS/1000;
    int now = racer_distance(s);
    for (unsigned i = 0; i < STAR_COUNT; i++) {
        if (before < stars[i].distance && now >= stars[i].distance &&
            absolute(s->lane_milli/1000-stars[i].lane) < 23 && (s->star_mask & (1U<<i)) == 0U) {
            s->star_mask |= 1U<<i;
            s->stars_taken++;
            s->boost_ms = BOOST_MS;
            rally_audio_play(ctx,&s->audio,SFX_BOOST);
        }
    }
    if (s->held_item==ITEM_NONE) {
        for (unsigned i=0; i<ITEM_BOX_COUNT; i++) {
            const item_box_t *box=&item_boxes[i];
            if (before<box->distance && now>=box->distance &&
                absolute(s->lane_milli/1000-box->lane)<25 && !(s->box_mask&(1U<<i))) {
                s->held_item=box->kind;
                s->box_mask|=1U<<i;
                s->item_notice_ms=1050U;
                rally_audio_play(ctx,&s->audio,SFX_PICKUP);
                break;
            }
        }
    }
    for (unsigned i = 0; i < PACERS; i++) {
        if (before_milli < previous_rivals[i] && s->distance_milli >= pacer_progress(s,i)) {
            if (s->rival_slow_ms[i]==0U && absolute(s->lane_milli/1000-pacer_lane(i,s->elapsed_ms)) < 22) {
                s->bump_ms = 650U;
                s->speed_milli = 118000;
                rally_audio_play(ctx,&s->audio,SFX_BUMP);
            } else {
                s->pass_ms = 850U;
                rally_audio_play(ctx,&s->audio,SFX_PASS);
            }
        }
    }
    if (s->gate < GATE_COUNT && now >= gates[s->gate]) {
        s->gate++;
        s->banner_ms = 900U;
        rally_audio_play(ctx,&s->audio,s->gate==GATE_COUNT ? SFX_FINISH : SFX_GATE);
        if (s->gate == GATE_COUNT) {
            s->phase = FINISHED;
            if (s->best_ms==0 || s->elapsed_ms < s->best_ms) s->best_ms=s->elapsed_ms;
            s->distance_milli = LAP*1000;
        }
    }
}
static bool game_start(p4_game_context_t *ctx) {
    if (ctx == NULL || ctx->state == NULL || ctx->state_bytes < sizeof(racer_state_t)) return false;
    reset(ctx->state, READY, false);
    return true;
}

static bool hit(const control_t *control, p4_game_point_t point) {
    int x = (int)point.x * 768 / 320;
    int y = (int)point.y * 480 / 200;
    return x >= control->x && x < control->x + control->w &&
           y >= control->y && y < control->y + control->h;
}

static p4_game_result_t game_update(p4_game_context_t *ctx, const p4_game_input_t *in, uint32_t elapsed) {
    if (ctx == NULL || ctx->state == NULL || ctx->state_bytes < sizeof(racer_state_t) || in == NULL)
        return P4_GAME_ERROR;
    racer_state_t *s = ctx->state;
    rally_audio_frame(ctx,&s->audio,elapsed,s->phase==RACING ? s->speed_milli/1000 : 0);
    bool touching = in->touch_valid && in->touch_count > 0U;
    bool tapped = touching && !s->touching;
    /* Explicit touch controls own their gesture through release, including synthesized buttons. */
    unsigned held = touching || s->touching ? 0U : in->held;
    unsigned pressed = touching || s->touching ? 0U : in->pressed;
    s->touching = touching;
    bool tapped_retry = false;
    if (tapped) {
        p4_game_point_t point = in->touches[0];
        if (hit(&home, point)) pressed |= home.button;
        if (hit(&pause, point)) pressed |= pause.button;
        tapped_retry = hit(&retry, point);
    }
    if ((pressed & P4_BUTTON_BACK) != 0U) return P4_GAME_EXIT_TO_LAUNCHER;
    if (s->phase == READY || s->phase == FINISHED || tapped_retry) {
        if ((pressed & (P4_BUTTON_A | P4_BUTTON_START)) != 0U || tapped) {
            rally_audio_quiet(ctx,&s->audio);
            reset(s, RACING, touching);
            rally_audio_play(ctx,&s->audio,SFX_START);
        }
        return P4_GAME_CONTINUE;
    }
    if ((pressed & P4_BUTTON_START) != 0U) {
        s->phase = s->phase == PAUSED ? RACING : PAUSED;
        if (s->phase==PAUSED) rally_audio_quiet(ctx,&s->audio);
        return P4_GAME_CONTINUE;
    }
    if (s->phase == PAUSED) {
        if ((pressed & P4_BUTTON_A) != 0U || tapped) s->phase = RACING;
        return P4_GAME_CONTINUE;
    }
    if (touching) {
        size_t count = in->touch_count;
        if (count > sizeof(in->touches) / sizeof(in->touches[0]))
            count = sizeof(in->touches) / sizeof(in->touches[0]);
        for (size_t i = 0U; i < count; i++) {
            if (hit(&fire_control,in->touches[i])) held|=fire_control.button;
            for (size_t j = 0U; j < sizeof(drive_controls) / sizeof(drive_controls[0]); j++) {
                if (hit(&drive_controls[j], in->touches[i])) held |= drive_controls[j].button;
            }
        }
    }
    bool fire=(held&fire_control.button)!=0U;
    if ((pressed&fire_control.button)!=0U || (fire && !s->fire_held)) use_item(ctx,s);
    s->fire_held=fire;
    /* Use the full frame delta accepted by the runtime, including missed frames. */
    s->accumulator += elapsed > P4_GAME_MAX_FRAME_DELTA_MS ? P4_GAME_MAX_FRAME_DELTA_MS : elapsed;
    while (s->accumulator >= FIXED_STEP_MS && s->phase == RACING) {
        s->accumulator -= FIXED_STEP_MS;
        tick(ctx, s, held);
    }
    return P4_GAME_CONTINUE;
}


/* All painter coordinates are native 768 x 480. The world scrolls toward the kart
 * using reciprocal depth. Distant scenery turns at a fraction of the road speed. */
#define RGB(r,g,b) (uint16_t)((((r)&248)<<8) | (((g)&252)<<3) | ((b)>>3))
#define ARRAY_LEN(a) (sizeof(a)/sizeof((a)[0]))
#define INK RGB(21,31,53)
#define WHITE RGB(255,248,223)
#define GOLD RGB(255,206,86)
#define MINT RGB(118,244,212)
typedef p4_game_surface_t canvas_t;
typedef struct { int distance, origin, slope, lane, sky_shift; } camera_t;
static void box(canvas_t *v, int x, int y, int w, int h, uint16_t c) {
    p4_draw_fill_rect(v,x,y,w,h,c);
}
static void words(canvas_t *v,int x,int y,const char *str,unsigned size,uint16_t color) {
    p4_ui_text(v,x,y,str,color,size,64U);
}
static void centered(canvas_t *v,int x,int y,const char *str,unsigned size,uint16_t color) {
    words(v,x-p4_ui_text_width(str,size,64U)/2,y,str,size,color);
}
static camera_t follow(const racer_state_t *s) {
    int d = racer_distance(s);
    int slope = road_x(d+54)-road_x(d-54);
    return (camera_t){d,road_x(d),slope,s->lane_milli/1000,clamp(-slope/2,-75,75)};
}
static int road_center(const camera_t *cam, int depth, int ahead) {
    int z = clamp(ahead, -50, 1600);
    int displacement = road_x(cam->distance+z) - cam->origin - cam->slope*z/108;
    return 384 + displacement * depth/220 - cam->lane*depth/145;
}
static int road_half(int depth) { return depth*145/100; }
static int project_depth(int ahead) { return DEPTH/(CAMERA+ahead); }

typedef struct { int x,y; } point_t;
static void fill_span(uint16_t *row,int left,int right,uint16_t color) {
    left=clamp(left,0,768);
    right=clamp(right,0,768);
    for (int x=left;x<right;x++) row[x]=color;
}
/* Scanline intersections use the original vertex order for integer rounding. */
static void polygon(canvas_t *v, const point_t *pts,int count,uint16_t color) {
    int top=480, bottom=0, min_x=768, max_x=-1;
    for (int i=0;i<count;i++) {
        if (pts[i].y<top) top=pts[i].y;
        if (pts[i].y>bottom) bottom=pts[i].y;
        if (pts[i].x<min_x) min_x=pts[i].x;
        if (pts[i].x>max_x) max_x=pts[i].x;
    }
    if (max_x<0 || min_x>=768) return;
    for (int y=clamp(top,0,480);y<clamp(bottom,0,480);y++) {
        int left=768, right=-1;
        point_t a=pts[count-1];
        for (int i=0;i<count;i++) {
            point_t b=pts[i];
            if ((a.y<=y && y<b.y) || (b.y<=y && y<a.y)) {
                int x=a.x+(b.x-a.x)*(y-a.y)/(b.y-a.y);
                if (x<left) left=x;
                if (x>right) right=x;
            }
            a=b;
        }
        uint16_t *row=v->pixels+(size_t)y*v->stride_pixels;
        fill_span(row,left,right+1,color);
    }
}
static void tri(canvas_t *v,int ax,int ay,int bx,int by,int cx,int cy,uint16_t color) {
    const point_t p[]={{ax,ay},{bx,by},{cx,cy}};
    polygon(v,p,3,color);
}
/* Paint each band once in local memory. Both external framebuffer rows then
 * receive a sequential copy, including the painted bay on either side. */
static void sea_and_road(canvas_t *v,const camera_t *cam) {
    uint16_t line[768];
    for (int y=HORIZON+1; y<480; y+=2) {
        int depth=y-HORIZON;
        int ahead=DEPTH/depth-CAMERA;
        int along=cam->distance+ahead;
        int cx=road_center(cam,depth,ahead);
        int hw=road_half(depth), edge=2+depth/16;
        bool stripe=((along/42)&1)!=0;
        int ripple=triangle(depth*37/(14+depth/4)+cam->distance/19,18);
        int source_y=149-triangle((depth*23/(10+depth/7)+cam->distance/46)%24,24);
        if (depth<5) source_y=149;
        int wobble=(ripple-4)*clamp(depth,0,95)/48;
        int source_x=clamp(56-clamp(cam->sky_shift,-56,56)+wobble,0,112);
        const uint16_t *water=&rally_harbor[source_y][source_x];
        int left=cx-hw, right=cx+hw;
        int shore_left=clamp(left-3*edge,0,768), shore_right=clamp(right+3*edge,0,768);
        memcpy(line,water,(size_t)shore_left*sizeof(*line));
        memcpy(line+shore_right,water+shore_right,(size_t)(768-shore_right)*sizeof(*line));

        uint16_t wall=stripe?RGB(239,176,119):RGB(212,149,107);
        uint16_t verge=stripe?RGB(114,153,104):RGB(129,167,111);
        uint16_t curb=stripe?RGB(248,214,164):RGB(219,93,77);
        int sunlit=clamp(52-depth/3,0,40)+(stripe?0:3);
        uint16_t asphalt=RGB(59+sunlit,71+sunlit,84+sunlit);
        /* With an odd curb width its right half takes the extra pixel. */
        int half=edge/2, rest=edge-half;
        fill_span(line,shore_left,left-2*edge,wall);
        fill_span(line,left-2*edge,left-half,verge);
        fill_span(line,left-half,left+half,curb);
        fill_span(line,left+half,right-rest,asphalt);
        fill_span(line,right-rest,right+rest,curb);
        fill_span(line,right+rest,right+2*edge,verge);
        fill_span(line,right+2*edge,shore_right,wall);
        if ((along%112+112)%112<46 && depth>8) {
            for (int side=-1;side<=1;side+=2) {
                int x=cx+side*hw/3;
                fill_span(line,x,x+1+depth/37,RGB(210,210,189));
            }
        }
        if (((along%63+63)%63)<8 && depth>40) {
            int x=cx+hw*2/5+(along/63%7)*hw/20;
            fill_span(line,x,x+clamp(depth/18,1,19),RGB(75,86,97));
        }
        uint16_t *out=v->pixels+(size_t)y*v->stride_pixels;
        memcpy(out,line,sizeof(line));
        memcpy(out+v->stride_pixels,line,sizeof(line));
    }
}
#include "rally_items.h"
enum { PALM, FLAG, PACER, STAR, ARCH, CRATE, SPELL };

static void item_icon(canvas_t *v,int x,int bottom,int w,item_kind_t kind) {
    if (kind==ITEM_BUBBLE) {
        rally_blit(v,x,bottom,w,w*RALLY_BUBBLE_H/RALLY_BUBBLE_W,rally_bubble,
                   RALLY_BUBBLE_W,RALLY_BUBBLE_H,false);
    } else if (kind==ITEM_JELLY) {
        rally_blit(v,x,bottom,w,w*RALLY_JELLY_H/RALLY_JELLY_W,rally_jelly,
                   RALLY_JELLY_W,RALLY_JELLY_H,false);
    } else {
        rally_blit(v,x,bottom,w,w*RALLY_CRATE_H/RALLY_CRATE_W,rally_crate,
                   RALLY_CRATE_W,RALLY_CRATE_H,false);
    }
}

/* A four-point pop reads as a hit even with the sound turned down. */
static void glint(canvas_t *v,int x,int y,int r,uint16_t c) {
    const point_t shine[]={{x,y-r},{x+1,y-1},{x+r,y},{x+1,y+1},
                           {x,y+r},{x-1,y+1},{x-r,y},{x-1,y-1}};
    polygon(v,shine,8,c);
}
typedef struct { int z,lane,kind,index; } prop_t;
/* Scenery, opponents, and pickups share the same depth ordering and projection. */
static void put_prop(prop_t *props,int *count,int z,int lane,int kind,int index) {
    if (z < (kind==SPELL?-39:-30) || z > 1480 || *count>=48) return;
    int i=*count;
    while (i>0 && props[i-1].z<z) {
        props[i]=props[i-1];
        i--;
    }
    props[i]=(prop_t){z,lane,kind,index};
    (*count)++;
}
static void palm(canvas_t *v,int x,int y,int h,int side) {
    int tip=x+side*h/10, crown=y-h*3/4;
    const point_t trunk[]={{x-h/21,y},{tip-h/37,crown},{tip+h/35,crown-1},{x+h/19,y}};
    polygon(v,trunk,4,RGB(109,82,78));
    tri(v,x-h/23,y,tip,crown,x,y,RGB(191,137,94));
    for (int i=1;i<6;i++) {
        int yy=y-h*i/9;
        box(v,x+(tip-x)*i/7-h/38,yy,clamp(h/19,1,10),clamp(h/60,1,5),RGB(206,159,103));
    }
    static const int fronds[][4]={{-48,-15,-69,6},{-25,-34,-48,-26},{-17,-28,-7,-40},
                                   {23,-33,42,-37},{43,-22,68,-4},{31,-3,45,20},
                                   {-29,-1,-46,23},{8,-17,23,1}};
    for (unsigned i=0;i<ARRAY_LEN(fronds);i++) {
        const int *f=fronds[i];
        int bx=tip+side*f[0]*h/130, by=crown+f[1]*h/130;
        int ex=tip+side*f[2]*h/130, ey=crown+f[3]*h/130;
        const point_t leaf[]={{tip,crown},{bx,by},{ex,ey},{bx,by+h/15}};
        polygon(v,leaf,4,i%2==0?RGB(43,103,90):RGB(60,133,101));
        tri(v,tip,crown,bx,by,ex,ey,i%2==0?RGB(81,148,104):RGB(126,169,101));
    }
}
static void flag(canvas_t *v,int x,int y,int h,int side) {
    int w=clamp(h/19,1,10);
    box(v,x-w/2,y-h,w,h,RGB(250,215,153));
    box(v,x+w/2,y-h,clamp(w/2,1,5),h,RGB(100,98,97));
    tri(v,x,y-h,x+side*h/3,y-h+h/9,x,y-h+h/4,RGB(255,132,75));
    tri(v,x,y-h+h/5,x+side*h/7,y-h+h/7,x,y-h+h/4,WHITE);
}
static void draw_arch(canvas_t *v,int x,int y,int depth,bool finish) {
    int half=road_half(depth)+depth/10;
    int height=depth*4/5;
    int bar=clamp(depth/11,2,28), top=y-height;
    box(v,x-half,top,bar,height,RGB(49,83,90));
    box(v,x+half-bar,top,bar,height,RGB(49,83,90));
    box(v,x-half,top,bar/3+1,height,GOLD);
    box(v,x+half-bar,top,bar/3+1,height,GOLD);
    box(v,x-half,top,half*2,bar,finish?INK:RGB(38,118,116));
    int tile=clamp(bar/2,1,18);
    for (int px=x-half;px<x+half;px+=tile*2) {
        box(v,px,top,tile,tile,finish?WHITE:GOLD);
        box(v,px+tile,top+tile,tile,tile,finish?WHITE:MINT);
    }
}
static void draw_objects(canvas_t *v,const racer_state_t *s,const camera_t *cam) {
    prop_t props[48];
    int count=0;
    int first=cam->distance/105;
    for (int i=first-1;i<=first+15;i++) {
        int side=(i%2==0)?-1:1;
        int z=i*105+74-cam->distance;
        put_prop(props,&count,z,side*(i%3==0?143:106),i%3==0?PALM:FLAG,i);
        if (i%5==0) put_prop(props,&count,z+34,-side*141,PALM,i+1);
    }
    for (unsigned i=0;i<STAR_COUNT;i++)
        if ((s->star_mask&(1U<<i))==0U)
            put_prop(props,&count,stars[i].distance-cam->distance,stars[i].lane,STAR,(int)i);
    for (unsigned i=0;i<ITEM_BOX_COUNT;i++)
        if ((s->box_mask&(1U<<i))==0U)
            put_prop(props,&count,item_boxes[i].distance-cam->distance,item_boxes[i].lane,CRATE,(int)i);
    const attack_t *shots[]={&s->attack,&s->previous_attack};
    for (unsigned i=0;i<ARRAY_LEN(shots);i++)
        if (shots[i]->kind!=ITEM_NONE)
            put_prop(props,&count,shots[i]->distance_milli/1000-cam->distance,shots[i]->lane,SPELL,(int)i);
    for (unsigned i=0;i<PACERS;i++)
        put_prop(props,&count,pacer_distance(s,i)-cam->distance,pacer_lane(i,s->elapsed_ms),PACER,(int)i);
    for (unsigned i=0;i<GATE_COUNT;i++)
        put_prop(props,&count,gates[i]-cam->distance,0,ARCH,(int)i);
    for (int n=0;n<count;n++) {
        const prop_t *p=&props[n];
        int d=project_depth(p->z), y=HORIZON+d;
        int x=road_center(cam,d,p->z)+road_half(d)*p->lane/100;
        if (p->kind!=ARCH && (x < -d || x > 768+d)) continue;
        if (p->kind==PALM) {
            int w=clamp(d/3,4,90), h=clamp(d/13,2,26);
            const point_t island[]={{x-w,y},{x-w/2,y-h},{x+w/3,y-h-1},{x+w,y},
                                    {x+w/2,y+h/2},{x-w/3,y+h}};
            polygon(v,island,6,RGB(184,137,104));
            tri(v,x-w,y,x-w/2,y-h,x+w,y,RGB(242,200,134));
            tri(v,x-w/2,y-h,x+w/3,y-h-1,x+w,y,RGB(130,161,101));
            box(v,x-w/3,y+h+1,w/2,1+d/100,RGB(161,209,187));
            palm(v,x,y-1,d*9/10,(p->index&2)?1:-1);
        }
        if (p->kind==FLAG) flag(v,x,y,d*2/5,p->lane<0?-1:1);
        if (p->kind==ARCH) draw_arch(v,x,y,d,p->index==GATE_COUNT-1);
        if (p->kind==PACER) {
            int w=clamp(d*61/100,4,180);
            p4_ui_round_rect(v,x-w/2,y-4,w,clamp(d/20,2,12),4,RGB(46,54,65));
            if (s->rival_slow_ms[p->index]) {
                int wobble=triangle((int)s->elapsed_ms/20,12)-3;
                x+=w*wobble/48;
                int radius=clamp(w/12,2,8);
                glint(v,x-w/2,y-w/2+wobble,radius,GOLD);
                glint(v,x+w/2,y-w*2/3-wobble,radius,WHITE);
            }
            if (p->index==2) rally_third_racer(v,x,y,w,w*RALLY_RACCOON_H/RALLY_RACCOON_W);
            else rally_pacer(v,x,y,w,p->index==1 ? w*122/100 : w*96/100,p->index==1);
        }
        if (p->kind==CRATE) {
            int w=clamp(d*31/100,9,76);
            int bob=(triangle((int)s->elapsed_ms/42+p->index*7,16)-4)*d/180;
            int base=y-d/15+bob;
            p4_ui_round_rect(v,x-w/3,y-1,w*2/3,clamp(w/10,2,7),2,RGB(42,54,65));
            item_icon(v,x,base,w,ITEM_NONE);
            /* The front badge previews which item this crate carries. */
            if (w>=22) {
                int badge=w*2/5;
                item_icon(v,x-w/10,base-w/5,badge,item_boxes[p->index].kind);
            }
        }
        if (p->kind==SPELL) {
            bool bubble=shots[p->index]->kind==ITEM_BUBBLE;
            int w=bubble?clamp(d/4,8,58):clamp(d*36/100,12,102);
            if (bubble) {
                int base=y-d/7;
                int twinkle=triangle((int)s->elapsed_ms/20,12)-3;
                item_icon(v,x-w/4,base+w/5,w/3,ITEM_BUBBLE);
                item_icon(v,x+w/5,base+w/3,w/5,ITEM_BUBBLE);
                item_icon(v,x,base,w,ITEM_BUBBLE);
                glint(v,x+w/3,base-w*3/4+twinkle,clamp(w/9,2,5),WHITE);
            } else {
                item_icon(v,x,y,w,ITEM_JELLY);
            }
        }
        if (p->kind==STAR) {
            int w=clamp(d/3,7,84);
            int bob=(triangle((int)s->elapsed_ms/32+p->index*11,24)-6)*d/175;
            p4_ui_round_rect(v,x-w/3,y-2,w*2/3,clamp(w/10,2,6),2,RGB(44,53,69));
            rally_sprite(v,x,y-d/12+bob,w,w,true,false);
            if ((s->elapsed_ms/160U+(unsigned)p->index)%3U==0U) {
                int spark=clamp(w/14,1,4);
                box(v,x+w/2,y-d/12+bob-w*4/5,spark,spark,GOLD);
                box(v,x-w/2-2,y-d/12+bob-w/3,spark,spark,WHITE);
            }
        }
    }
}
static void exhaust(canvas_t *v,int x,int y,int len) {
    tri(v,x-8,y,x+8,y,x-2,y+len,RGB(64,199,235));
    tri(v,x-4,y,x+5,y,x-1,y+len*2/3,RGB(203,251,230));
}
static void draw_player(canvas_t *v,const racer_state_t *s,const camera_t *cam) {
    int depth=project_depth(0);
    int x=road_center(cam,depth,0)+road_half(depth)*cam->lane/100;
    int y=HORIZON+depth;
    bool rough=absolute(cam->lane)>94 || s->bump_ms>0U;
    int pulse=triangle((int)s->elapsed_ms/23,12);
    int bounce=rough?pulse/2:s->boost_ms!=0U?pulse/3:0;
    p4_ui_round_rect(v,x-67,y-9,134,16,8,RGB(38,49,63));
    p4_ui_round_rect(v,x-53,y-6,106,10,5,RGB(30,39,54));
    if (s->boost_ms!=0U) {
        exhaust(v,x-37,y-12,20+pulse*2);
        exhaust(v,x+37,y-12,24+pulse);
    }
    if (rough || absolute(s->steer_rate)>130) {
        uint16_t smoke=rough?RGB(228,188,142):RGB(157,167,172);
        for (int i=0;i<6;i++) {
            int side=(i&1)?1:-1, drift=((int)s->elapsed_ms/20+i*4)%16;
            int size=2+drift/3;
            box(v,x+side*(57+drift*2),y-9+drift,size,size,smoke);
        }
    }
    rally_sprite(v,x+s->steer_rate/25,y-bounce,156,122,false,s->steer_rate< -20);
}
static void keycap(canvas_t *v,const control_t *c,bool active,bool small) {
    int inset=small?7:5;
    int y=c->y+inset, h=c->h-2*inset;
    p4_ui_round_rect(v,c->x+inset,y,c->w-2*inset,h,9,active?RGB(43,125,123):RGB(32,52,67));
    box(v,c->x+inset+9,y+h-3,c->w-2*inset-18,2,active?GOLD:RGB(83,129,136));
    centered(v,c->x+c->w/2,y+(h-(small?17:21))/2,c->label,small?17U:21U,WHITE);
}
static void item_button(canvas_t *v,const racer_state_t *s) {
    const control_t *c=&fire_control;
    bool loaded=s->held_item!=ITEM_NONE;
    int left=c->x+4,top=c->y+4,w=c->w-8,h=c->h-8;
    uint16_t rim=loaded?(s->held_item==ITEM_BUBBLE?MINT:RGB(255,169,217)):RGB(83,129,136);
    p4_ui_round_rect(v,left,top,w,h,9,rim);
    p4_ui_round_rect(v,left+2,top+2,w-4,h-4,7,INK);
    int icon_w=loaded?30:24;
    int icon_h=s->held_item==ITEM_JELLY?icon_w*RALLY_JELLY_H/RALLY_JELLY_W:
               s->held_item==ITEM_BUBBLE?icon_w*RALLY_BUBBLE_H/RALLY_BUBBLE_W:
               icon_w*RALLY_CRATE_H/RALLY_CRATE_W;
    item_icon(v,left+21,top+(h+icon_h)/2,icon_w,s->held_item);
    if (loaded) {
        words(v,left+39,top+7,s->held_item==ITEM_BUBBLE?"Bubble":"Jelly",15U,WHITE);
        words(v,left+39,top+26,s->held_item==ITEM_BUBBLE?"Fire":"Drop",17U,rim);
    } else {
        words(v,left+39,top+17,"Empty",15U,RGB(172,196,202));
    }
}
static void number(char *out,int value,int digits) {
    for (int i=digits-1;i>=0;i--) { out[i]=(char)('0'+value%10); value/=10; }
}
static void race_time(char *out,uint32_t ms) {
    number(out,(int)(ms/60000)%100,2);
    out[2]=':';
    number(out+3,(int)(ms/1000)%60,2);
    out[5]='.';
    out[6]=(char)('0'+ms/100%10);
    out[7]=0;
}
static void dashboard(canvas_t *v,const racer_state_t *s) {
    keycap(v,&home,false,true); keycap(v,&retry,false,true); keycap(v,&pause,false,true);
    p4_ui_round_rect(v,104,15,280,36,9,INK);
    words(v,115,23,"CITRINE COAST",16U,WHITE);
    char place[]="P4/4";
    place[1]=(char)('0'+race_position(s));
    place[3]=(char)('0'+GRID_SIZE);
    words(v,228,23,place,16U,MINT);
    char timer[8];
    race_time(timer,s->elapsed_ms);
    words(v,279,22,timer,18U,GOLD);
    /* Course progress with visible sector splits. */
    box(v,119,46,247,2,RGB(65,85,101));
    box(v,119,46,247*racer_distance(s)/LAP,2,MINT);
    for (unsigned i=0;i<3;i++) box(v,119+247*gates[i]/LAP,45,2,4,WHITE);
    p4_ui_round_rect(v,397,15,174,36,9,INK);
    char speed[]="000 km/h";
    number(speed,(s->speed_milli/1000)*6/10,3);
    words(v,407,22,speed,18U,WHITE);
    rally_sprite(v,512,42,20,20,true,false);
    char total[]="0/6";
    total[0]=(char)('0'+s->stars_taken);
    words(v,531,23,total,16U,GOLD);
    for (unsigned i=0;i<ARRAY_LEN(drive_controls);i++)
        keycap(v,&drive_controls[i],(i==0&&s->input_axis<0)||(i==1&&s->input_axis>0)||
               (i==3&&s->speed_milli>CRUISE_SPEED*1000),false);
    item_button(v,s);
    if (s->phase==RACING) {
        const char *feedback=NULL;
        uint16_t color=MINT;
        if (s->hit_ms) { feedback="Rival tagged!"; color=GOLD; }
        else if (s->fire_notice_ms)
            feedback=s->last_fired==ITEM_BUBBLE?"Bubble away!":"Jelly trail!";
        else if (s->item_notice_ms && s->held_item)
            feedback=s->held_item==ITEM_BUBBLE?"Bubble ready!":"Jelly ready!";
        else if (s->bump_ms) feedback="Keep steering!";
        else if (s->boost_ms) { feedback="STAR BOOST"; color=GOLD; }
        else if (s->pass_ms) feedback="Clean pass!";
        else if (s->banner_ms) feedback="Checkpoint!";
        if (feedback) {
            p4_ui_round_rect(v,302,61,164,31,8,INK);
            centered(v,384,66,feedback,18U,color);
        }
    }
}
static void overlay(canvas_t *v,const racer_state_t *s) {
    if (s->phase==RACING) return;
    int y=97;
    int panel_h=s->phase==FINISHED?139:161;
    p4_ui_round_rect(v,172,y+5,424,panel_h,12,RGB(38,55,70));
    p4_ui_round_rect(v,172,y,424,panel_h,12,INK);
    box(v,196,y+14,49,4,GOLD);
    const char *const placings[GRID_SIZE]={"1st place!","2nd place!","3rd place!","4th place!"};
    const char *name=s->phase==READY ? GAME_TITLE : s->phase==PAUSED ? "Pit stop" :
                     placings[race_position(s)-1U];
    unsigned size=34U;
    while (size>13U && p4_ui_text_width(name,size,64U)>382) size--;
    words(v,196,y+22,name,size,WHITE);
    const char *hint="Gold stars boost. Crates give you items.";
    char result[]="Lap 00:00.0    Best 00:00.0";
    if (s->phase==FINISHED) {
        char clock[8]; race_time(clock,s->elapsed_ms);
        memcpy(result+4,clock,7);
        race_time(clock,s->best_ms);
        memcpy(result+20,clock,7);
        hint=result;
    }
    if (s->phase==PAUSED) hint="Bubbles fly ahead. Jelly drops behind.";
    words(v,196,y+68,hint,s->phase==FINISHED?20U:17U,WHITE);
    if (s->phase!=FINISHED)
        words(v,196,y+93,"Tap Fire or Drop, or press Up to use an item.",16U,WHITE);
    words(v,196,y+panel_h-35,s->phase==READY?"Tap or press A to race":
          s->phase==PAUSED?"Tap or press Start to drive":"Tap or press A to race again",18U,MINT);
}
static bool game_render(p4_game_context_t *ctx,p4_game_surface_t *v) {
    if (ctx==NULL || ctx->state==NULL || ctx->state_bytes<sizeof(racer_state_t) ||
        !p4_surface_valid(v) || v->width!=768U || v->height!=480U) return false;
    const racer_state_t *s=ctx->state;
    camera_t cam=follow(s);
    rally_panorama(v,cam.sky_shift);
    sea_and_road(v,&cam);
    draw_objects(v,s,&cam);
    draw_player(v,s,&cam);
    dashboard(v,s);
    overlay(v,s);
    return true;
}
static void game_stop(p4_game_context_t *ctx) { p4_game_stop_audio(ctx); }
const p4_game_descriptor_t p4_@SLUG@_game = {
    .api_version=P4_GAME_API_VERSION, .launcher_id=LAUNCHER_ID, .id=GAME_ID, .title=GAME_TITLE,
    .subtitle="CITRINE COAST", .accent_rgb565=0x3dfaU,
    .required_capabilities=P4_GAME_CAP_VIDEO | P4_GAME_CAP_CONTROLS | P4_GAME_CAP_VIDEO_HIGH_RES,
    .optional_capabilities=P4_GAME_CAP_AUDIO_TONE, .state_bytes=sizeof(racer_state_t),
    .start=game_start, .update=game_update, .render=game_render, .stop=game_stop,
};
