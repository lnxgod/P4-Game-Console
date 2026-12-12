/* Hop Home native rooftop art. All coordinates are pixels on the 768x480 surface.
 * Sprite arguments use a center/feet pivot. Physics and input live in the game. */
#pragma once
#include <stdbool.h>
#include <stdint.h>
#include "p4/draw.h"
#include "p4/presentation.h"
#include "hop_pixels.h"

enum { HOP_IDLE, HOP_RUN, HOP_RISE, HOP_FALL, HOP_LAND, HOP_HURT };
enum { HOP_SPARK, HOP_DUST, HOP_BUMP };

static inline void hop_line(p4_game_surface_t *s, int x, int y, int ex, int ey, uint16_t c) {
    int dx = ex > x ? ex - x : x - ex, sx = x < ex ? 1 : -1;
    int dy = ey > y ? y - ey : ey - y, sy = y < ey ? 1 : -1;
    int err = dx + dy;
    for (;;) {
        if ((unsigned)x < s->width && (unsigned)y < s->height)
            s->pixels[(size_t)y * s->stride_pixels + (size_t)x] = c;
        if (x == ex && y == ey) break;
        int twice = 2 * err;
        if (twice >= dy) { err += dy; x += sx; }
        if (twice <= dx) { err += dx; y += sy; }
    }
}

static inline void hop_blit(p4_game_surface_t *s, const hop_sprite_t *sprite,
                            int cx, int feet, bool mirror) {
    int left = cx - sprite->w/2, top = feet - sprite->h;
    int x0 = left < 0 ? -left : 0, x1 = (int)s->width-left;
    int y0 = top < 0 ? -top : 0, y1 = (int)s->height-top;
    if (x1 > sprite->w) x1 = sprite->w;
    if (y1 > sprite->h) y1 = sprite->h;
    if (x0 >= x1 || y0 >= y1) return;
    for (int y = y0; y < y1; ++y) {
        const uint16_t *src = sprite->pixels + y*sprite->w;
        uint16_t *dest = s->pixels + (size_t)(top+y)*s->stride_pixels + (left+x0);
        for (int x = x0; x < x1; ++x, ++dest) {
            uint16_t p = src[mirror ? sprite->w-1-x : x];
            if (p != 0xf81fU) *dest = p;
        }
    }
}

static inline void hop_glint(p4_game_surface_t *s, int x, int y, int r, uint16_t color) {
    for (int k = -r; k <= r; ++k) {
        int d = k < 0 ? -k : k;
        int half = (r-d)/3;
        p4_draw_fill_rect(s,x-half,y+k,2*half+1,1,color);
    }
    p4_draw_fill_rect(s,x-r,y,r*2+1,1,color);
}

/* A compact letter keeps its folded flap and bright seal against any sky color. */
static inline void hop_envelope(p4_game_surface_t *s, int x, int y, int w, int h,
                                uint16_t paper, uint16_t fold) {
    p4_draw_fill_rect(s,x-1,y-1,w+2,h+2,0x2988);
    p4_draw_fill_rect(s,x,y,w,h,paper);
    hop_line(s,x,y+h-1,x+w/2,y+h/3,fold);
    hop_line(s,x+w-1,y+h-1,x+w/2,y+h/3,fold);
    hop_line(s,x,y,x+w/2,y+h*3/5,fold);
    hop_line(s,x+w-1,y,x+w/2,y+h*3/5,fold);
    p4_draw_fill_rect(s,x+w/2-1,y+h/2,3,3,0xe28b);
}

static inline void hop_landmark(p4_game_surface_t *s, int x, int base, int style) {
    /* Mid-distance silhouettes use muted violets to sit behind playable mint edges. */
    const uint16_t wall=0x212b, shade=0x192a, steel=0x394e, rim=0x6a14, light=0xb34e;
    int y=base;
    if (style == 0) { /* The ferry terminal's lattice water tank. */
        for (int i=0;i<2;++i) {
            hop_line(s,x+12+i,y-64,x+4+i,y,steel);
            hop_line(s,x+43+i,y-64,x+52+i,y,steel);
        }
        hop_line(s,x+11,y-47,x+47,y-14,steel);
        hop_line(s,x+45,y-47,x+8,y-14,steel);
        p4_draw_fill_rect(s,x+8,y-86,40,31,wall);
        for (int k=0;k<11;k++) p4_draw_fill_rect(s,x+9+k*3,y-84,1,28,k%3==0?rim:steel);
        for (int k=0;k<8;k++) p4_draw_fill_rect(s,x+5+k*2,y-87-k,46-k*4,1,k==0?rim:steel);
        for (int k=0;k<3;k++) p4_draw_fill_rect(s,x+5,y-80+k*12,46,2,steel);
        hop_line(s,x+29,y-94,x+29,y-103,steel);
    } else if (style == 1) { /* Suspended lanterns, sagging between market chimneys. */
        p4_draw_fill_rect(s,x+5,y-64,12,64,shade);
        p4_draw_fill_rect(s,x+3,y-67,16,5,steel);
        p4_draw_fill_rect(s,x+117,y-77,7,77,wall);
        hop_line(s,x+11,y-65,x+56,y-51,steel);
        hop_line(s,x+56,y-51,x+119,y-75,steel);
        for (int i=0;i<4;i++) {
            int lx=x+25+i*24, ly=y-(i==0?60:i==1?54:i==2?57:66);
            p4_draw_fill_rect(s,lx,ly,1,5,steel);
            p4_draw_fill_circle(s,lx,ly+8,4,0x894c);
            p4_draw_fill_rect(s,lx-1,ly+6,2,5,light);
        }
    } else if (style == 2) { /* Glasshouse with symmetric pitched glazing. */
        p4_draw_fill_rect(s,x,y-39,81,39,wall);
        for (int k=0;k<24;k++) p4_draw_fill_rect(s,x+2*k,y-39-k,81-3*k,1,shade);
        hop_line(s,x,y-39,x+46,y-63,rim); hop_line(s,x+46,y-63,x+81,y-39,rim);
        for (int i=0;i<5;i++) {
            int px=x+4+i*15;
            p4_draw_fill_rect(s,px,y-35,10,19,i%2?0x414f:0x31af);
            hop_line(s,px,y-40,px+(i<3?21:-15),y-52,steel);
        }
        p4_draw_fill_rect(s,x-3,y-41,87,3,steel);
        for(int k=0;k<9;k++) {
            uint16_t cloth=(k%2)?0x984e:0xac12;
            p4_draw_fill_rect(s,x+1+8*k,y-20,8,4,cloth);
            p4_draw_fill_rect(s,x+2+8*k,y-16,6,2,cloth);
        }
        p4_draw_fill_rect(s,x+3,y-4,69,2,steel);
        /* Kite stall, with a diamond and ribbon tethered above its glass roof. */
        hop_line(s,x+51,y-58,x+69,y-79,steel);
        hop_line(s,x+69,y-79,x+63,y-85,steel);
        for(int j=-7;j<=7;++j) {
            int half=7-(j<0?-j:j);
            p4_draw_fill_rect(s,x+64-half,y-91+j,half+1,1,0x9a8e);
            p4_draw_fill_rect(s,x+65,y-91+j,half,1,0x7352);
        }
    } else { /* Municipal clock with tile cap and an illuminated pair of hands. */
        p4_draw_fill_rect(s,x+17,y-74,35,74,wall);
        for(int k=0;k<17;k++) p4_draw_fill_rect(s,x+11+k,y-75-k,47-2*k,1,steel);
        p4_draw_fill_rect(s,x+10,y-75,48,3,rim);
        p4_draw_fill_circle(s,x+34,y-56,11,steel);
        p4_draw_fill_circle(s,x+34,y-56,8,0x632e);
        hop_line(s,x+34,y-56,x+34,y-62,0xe555); hop_line(s,x+34,y-56,x+39,y-54,0xe555);
        p4_draw_fill_rect(s,x+14,y-39,42,3,steel);
        for(int i=0;i<3;i++) {
            p4_draw_fill_rect(s,x+21+i*9,y-29,5,11,0x4a95);
            p4_draw_fill_rect(s,x+21+i*9,y-30,5,1,0x6af4);
            p4_draw_fill_rect(s,x+23+i*9,y-27,1,9,0x318e);
        }
        for(int i=0;i<3;i++) p4_draw_fill_rect(s,x+17,y-12+i*4,35,1,0x31ae);
        p4_draw_fill_rect(s,x+25,y-56,2,1,0xa473);
        p4_draw_fill_rect(s,x+41,y-56,2,1,0xa473);
    }
}

static inline void hop_scene(p4_game_surface_t *s, int camera, int floor_y, uint32_t clock) {
    (void)clock;
    const int top = floor_y-HOP_SKY_H;
    p4_draw_fill_rect(s,0,0,s->width,top,0x1088);
    /* One flash index read and one cached 512-byte palette lookup per background pixel.
       The atlas is already drawn at screen scale; no compositing buffer or runtime resize. */
    unsigned grade=camera>0 ? (unsigned)camera/684U : 0U;
    const uint16_t *palette=hop_sky_tones[grade>15U ? 15U : grade];
    int offset = camera/76;
    if (offset < 0) offset=0;
    if (offset > HOP_SKY_W-768) offset=HOP_SKY_W-768;
    for (int y=0;y<HOP_SKY_H;++y) {
        int screen_y=top+y;
        if ((unsigned)screen_y>=s->height) continue;
        const uint8_t *src=hop_sky + y*HOP_SKY_W + offset;
        uint16_t *dst=s->pixels+(size_t)screen_y*s->stride_pixels;
        for (int x=0;x<768;++x) dst[x]=palette[src[x]];
    }
    int mid = camera/3;
    for (int n=mid/366; n <= (mid+768)/366+1; ++n) {
        int x=n*366+77-mid;
        if (x >= -130 && x<768) {
            const int districts[4]={1,0,2,3};
            int district=(n*366*3)/2800;
            if (n%3==1 || (n%3==0 && district==0)) {
                hop_landmark(s,x,floor_y-5,districts[district>3?3:district]);
            } else {
                /* Low chimney stacks and thin TV antennas between the large landmarks. */
                int y=floor_y-5;
                p4_draw_fill_rect(s,x+13,y-21,51,21,0x196b);
                p4_draw_fill_rect(s,x+9,y-23,59,3,0x49ae);
                for(int k=0;k<5;k++) p4_draw_fill_rect(s,x+17+8*k,y-17,5,1,0x428f);
                p4_draw_fill_rect(s,x+53,y-39,7,16,0x31ad);
                p4_draw_fill_rect(s,x+51,y-40,11,3,0x59ef);
                hop_line(s,x+27,y-23,x+27,y-61,0x39cd);
                hop_line(s,x+18,y-54,x+36,y-57,0x59ef);
                hop_line(s,x+21,y-51,x+33,y-53,0x59ef);
            }
        }
    }
    /* A continuous copper coping and dark running deck distinguish the safe street. */
    p4_draw_fill_rect(s,0,floor_y,768,480-floor_y,0x10a8);
    p4_draw_fill_rect(s,0,floor_y,768,2,0xff18);
    p4_draw_fill_rect(s,0,floor_y+2,768,3,0xc42f);
    p4_draw_fill_rect(s,0,floor_y+5,768,4,0x59ea);
    p4_draw_fill_rect(s,0,floor_y+9,768,3,0x30e8);
    p4_draw_fill_rect(s,0,floor_y+12,768,1,0x73d2);
    for(int i=-(camera%96);i<768;i+=96) {
        hop_line(s,i+2,floor_y+1,i-4,floor_y+8,0x5149);
        p4_draw_fill_rect(s,i+2,floor_y+16,90,23,0x194a);
        p4_draw_fill_rect(s,i+4,floor_y+16,86,1,0x39cc);
        for(int k=0;k<4;k++) {
            p4_draw_fill_rect(s,i+29+k*9,floor_y+23,6,3,0x08a7);
            p4_draw_fill_rect(s,i+29+k*9,floor_y+26,6,1,0x31ac);
        }
        p4_draw_fill_rect(s,i+8,floor_y+20,2,2,0x7310);
        p4_draw_fill_rect(s,i+83,floor_y+33,2,2,0x7310);
    }
}

/* Portrait crop of the verified launcher painting, drawn at its packed size. */
static inline void hop_title_art(p4_game_surface_t *s,int left,int top) {
    for (int y=0;y<192;++y) {
        int py=top+y;
        if ((unsigned)py>=s->height) continue;
        int x0=left<0 ? -left : 0, x1=(int)s->width-left;
        if(x1>192) x1=192;
        if(x0>=x1) continue;
        uint16_t *dst=s->pixels+(size_t)py*s->stride_pixels+(size_t)(left+x0);
        for(int x=x0;x<x1;++x) *dst++=hop_poster_palette[hop_poster_pixels[y*192+x]];
    }
}

static inline void hop_platform(p4_game_surface_t *s,int x,int y,int w,int h) {
    if(x+w<0 || x>=768 || w<10 || h<4) return;
    /* An open truss reads as a landing lip with empty air underneath. */
    p4_draw_fill_rect(s,x,y,w,2,0xc7fc);
    p4_draw_fill_rect(s,x,y+2,w,4,0x43f6);
    p4_draw_fill_rect(s,x+1,y+6,w-2,3,0x21cb);
    p4_draw_fill_rect(s,x+2,y+9,w-4,2,0xa36e);
    int depth=h<12?12:h;
    if(depth>18) depth=18;
    for(int k=3;k<w-11;k+=22) {
        int dx=k+20<w?k+20:w-2;
        hop_line(s,x+k,y+10,x+(k+dx)/2,y+depth,0x83b1);
        hop_line(s,x+(k+dx)/2,y+depth,x+dx,y+10,0x626e);
    }
    p4_draw_fill_rect(s,x+4,y+depth,w-8,2,0x414c);
    p4_draw_fill_rect(s,x+2,y+2,6,3,0xeffe);
    p4_draw_fill_rect(s,x+w-8,y+2,6,3,0xeffe);
}

static inline void hop_mail(p4_game_surface_t *s,int cx,int cy,uint32_t clock) {
    if(cx < -24 || cx>792) return;
    const int bob[8]={0,-1,-2,-2,-1,0,1,1};
    cy+=bob[(clock/95U+(unsigned)(cx+1024)/64U)%8U];
    /* The gold postage seal is scalloped; its paper face remains nearly still. */
    p4_draw_fill_circle(s,cx,cy,16,0x410a);
    p4_draw_fill_circle(s,cx,cy-1,15,0xbaae);
    p4_draw_fill_circle(s,cx,cy-2,13,0xfcd1);
    p4_draw_fill_circle(s,cx,cy-2,11,0x8a2a);
    hop_envelope(s,cx-9,cy-7,19,12,0xff76,0xb36c);
    if ((clock/170U)%4U==0U) hop_glint(s,cx+12,cy-12,4,0xffff);
}

static inline void hop_hazard(p4_game_surface_t *s,int x,int base,int w,int height,uint32_t clock) {
    if(x+w<0 || x>=768 || w<8) return;
    /* The street crew's striped barricade has two feet, a chevron board and blinking lamps. */
    if(height<10) height=10;
    int top=base-height;
    for(int side=0;side<2;side++) {
        int foot=x+(side?w-8:4);
        p4_draw_fill_rect(s,foot+1,top+4,3,height-4,0xc42c);
        p4_draw_fill_rect(s,foot-2,base-3,9,3,0x62ad);
    }
    int board=height-7;
    p4_draw_fill_rect(s,x,top+3,w,board,0x30a7);
    for(int y=1;y<board-2;y++) {
        int screen_y=top+3+y;
        for(int k=-10;k<w;k+=12) {
            int from=k+8-y%10, to=from+5;
            if(from<1) from=1;
            if(to>w-2) to=w-2;
            if(to>from) p4_draw_fill_rect(s,x+from,screen_y,to-from,1,0xfcb0);
        }
    }
    p4_draw_fill_rect(s,x+1,top+3,w-2,1,0xfcf2);
    p4_draw_fill_rect(s,x+2,top+3+board-1,w-4,1,0xaa4e);
    uint16_t lamp=(clock/180U)%2U?0xffb7:0xf2ed;
    p4_draw_fill_circle(s,x+4,top+2,3,0x718a);
    p4_draw_fill_circle(s,x+w-5,top+2,3,0x718a);
    p4_draw_fill_rect(s,x+3,top,3,3,lamp);
    p4_draw_fill_rect(s,x+w-6,top,3,3,lamp);
}

static inline void hop_checkpoint(p4_game_surface_t *s,int cx,int base,bool lit) {
    if (cx < -48 || cx>816) return;
    uint16_t lamp=lit?0x97fa:0xfdf0;
    p4_draw_fill_rect(s,cx-16,base-43,29,43,0x11cd);
    p4_draw_fill_rect(s,cx-18,base-46,33,6,0x65d7);
    p4_draw_fill_rect(s,cx-13,base-35,23,14,0x298a);
    hop_envelope(s,cx-9,base-33,15,9,lamp,0x334c);
    p4_draw_fill_rect(s,cx-9,base-17,15,3,0x0887);
    p4_draw_fill_rect(s,cx-18,base-4,32,4,0x4231);
    hop_blit(s,lit?&hop_bot1:&hop_bot0,cx+24,base,false);
}

static inline void hop_door(p4_game_surface_t *s,int cx,int base) {
    if(cx < -96 || cx>864) return;
    /* White-and-coral lighthouse, glazed lantern room, postal marquee and teal hatch. */
    for(int k=0;k<72;k++) {
        int half=15+k/7;
        uint16_t bands=(k/17)%2 ? 0xbaef : 0xeeb5;
        p4_draw_fill_rect(s,cx-half,base-146+k,half*2,1,bands);
        p4_draw_fill_rect(s,cx+half-7,base-146+k,7,1,(k/17)%2 ? 0x8a2e : 0x9c95);
    }
    for(int i=0;i<2;i++) {
        int wy=base-132+i*28, wx=cx+(i?5:-6);
        p4_draw_fill_rect(s,wx-2,wy,5,9,0x426c);
        p4_draw_fill_rect(s,wx-1,wy+1,3,5,0xfdf1);
        p4_draw_fill_rect(s,wx-4,wy+8,9,2,0x73ce);
    }
    p4_draw_fill_rect(s,cx-13,base-168,26,21,0x42ce);
    p4_draw_fill_rect(s,cx-9,base-165,18,15,0xfe91);
    p4_draw_fill_rect(s,cx-3,base-164,6,13,0xfffb);
    p4_draw_fill_rect(s,cx+5,base-167,2,19,0x62ea);
    p4_draw_fill_rect(s,cx-22,base-148,44,4,0x334d);
    for(int k=0;k<12;k++) p4_draw_fill_rect(s,cx-18+k,base-168-k,36-2*k,1,k<3?0x412d:0xb26e);
    p4_draw_fill_rect(s,cx-1,base-186,2,8,0xc517);
    hop_glint(s,cx-4,base-157,6,0xffff);
    p4_draw_fill_rect(s,cx-38,base-83,76,83,0x196c);
    p4_draw_fill_rect(s,cx-35,base-79,70,79,0x322d);
    hop_blit(s,&hop_hatch,cx,base,false);
    p4_draw_fill_rect(s,cx-40,base-92,80,20,0x116d);
    p4_draw_rect(s,cx-40,base-92,80,20,0x871a);
    hop_envelope(s,cx-33,base-87,14,9,0xff58,0xb36d);
    p4_ui_text(s,cx-13,base-91,"POST",0xffbd,17U,4);
    p4_draw_fill_rect(s,cx-32,base-1,64,1,0xc7fd);
}

static inline void hop_courier(p4_game_surface_t *s,int cx,int feet,int facing,int pose,uint32_t clock) {
    const hop_sprite_t *frame=&hop_rest;
    if(pose==HOP_RUN) {
        static const hop_sprite_t *const run[4]={&hop_stride0,&hop_stride1,&hop_stride2,&hop_stride3};
        frame=run[(clock/85U)%4U];
    } else if(pose==HOP_RISE) frame=&hop_leap;
    else if(pose==HOP_FALL) frame=&hop_stride2;
    else if(pose==HOP_LAND) frame=&hop_crouch;
    else if(pose==HOP_HURT) frame=&hop_recoil;
    else if((clock/650U)%2U) feet--;
    if(pose!=HOP_RISE && pose!=HOP_FALL) {
        p4_draw_fill_rect(s,cx-13,feet-1,27,2,0x2109);
        p4_draw_fill_rect(s,cx-8,feet-2,17,1,0x316a);
    }
    hop_blit(s,frame,cx,feet,facing<0);
}

static inline void hop_effect(p4_game_surface_t *s,int x,int y,int kind,uint32_t age_ms) {
    if(age_ms>=400U) return;
    int distance=3+(int)age_ms/19;
    if(kind==HOP_SPARK || kind==HOP_BUMP) {
        uint16_t color=kind==HOP_SPARK?0xff78:0xfe2d;
        int r=age_ms<150U?4:age_ms<260U?3:2;
        for(int i=0;i<6;i++) {
            const int dx[6]={-2,-1,1,2,1,-1};
            const int dy[6]={0,-2,-2,0,2,2};
            hop_glint(s,x+dx[i]*distance/2,y+dy[i]*distance/2-(int)age_ms/40,r,color);
        }
    } else {
        for(int side=-1;side<=1;side+=2) {
            p4_draw_fill_rect(s,x+side*distance-3,y-(int)age_ms/65,7,2,0xadd7);
            p4_draw_fill_rect(s,x+side*(distance+6)-2,y-2-(int)age_ms/52,4,2,0x8c96);
        }
    }
}
