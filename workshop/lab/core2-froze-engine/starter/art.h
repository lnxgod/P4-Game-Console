#pragma once
#include "graphics.h"
#include "font.h"
namespace froze {
inline void scenery(Surface& s,int cam,int top,int rows){
    s.fill(0,0,320,109,0x46df);
    s.fill(0,109,320,131,0xaf7e);
    for(int i=0;i<5;i++){
        int x=(i*103+530-(cam/6)%515)%515-55,y=30+i*33%62;
        s.roundBox(x,y,62,11,5,0xf7ff);s.roundBox(x+14,y-8,26,13,6,0xf7ff);
    }
    if(top+rows<98)return;
    for(int i=0;i<11;i++){
        int x=(i*49+1100-(cam/2)%539)%539-76, y=110+(i*19)%54;
        s.roundBox(x,y,70,150,18,0x5597);
        s.roundBox(x+4,y+3,54,120,16,0x66b8);
    }
}
inline void envelope(Surface& s,int x,int y){
    s.roundBox(x-9,y-7,18,14,3,0x1930);
    s.fill(x-7,y-5,14,10,0xff46);
    for(int i=0;i<6;i++){
        s.pixel(x-6+i,y-4+i,0xd224);s.pixel(x+5-i,y-4+i,0xd224);
    }
}
inline void drone(Surface& s,int x,int feet,int face,int clock,bool running){
    int y=feet-21-(running && clock%24<12?2:0);
    s.roundBox(x-10,y,20,18,5,0x1930);
    s.roundBox(x-8,y+2,16,13,3,0xfb24);
    s.roundBox(x-6+face,y+4,12,6,2,0x1930);
    s.fill(x-3+face,y+5,2,3,0xffff);s.fill(x+2+face,y+5,2,3,0xffff);
    s.fill(x-7,y+17,5,4,0x1930);s.fill(x+2,y+17,5,4,0x1930);
    s.fill(x-1,y-4,2,5,0x1930);s.fill(x-2,y-5,4,3,0xff46);
}
inline void label(Surface& s,const char* headline,const char* hint){
    s.roundBox(42,62,236,76,8,0x1930);
    s.roundBox(44,64,232,72,6,0x2233);
    for(int i=0;i<2;i++){
        const char* str=i?hint:headline;
        int n=0;while(str[n])n++;
        for(int j=0;j<n;j++){
            const unsigned glyph=uint8_t(str[j]);
            const int k=(glyph>='a' && glyph<='z')?glyph-32:glyph;
            if(k<32 || k>95)continue;
            for(int row=0;row<7;row++)
                for(int col=0;col<5;col++)
                    if(letters[(k-32)*7+row]&(16>>col))
                        s.fill(161-6*n+12*j+2*col,80+26*i+2*row,2,2,i?0xffff:0xff46);
        }
    }
}
}
