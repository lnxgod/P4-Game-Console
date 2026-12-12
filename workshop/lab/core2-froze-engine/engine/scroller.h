#pragma once
#include "game.h"

// Original Froze movement in units of 1/128 px per 8 ms tick. No clock reads,
// dynamic storage or device dependencies. Pass a level's solid(col,row)
// predicate, with false for empty cells and pits. Cells are 20 px square.
namespace froze {
struct Stepper {
    unsigned pending=0, carry=0, previous=0;
    // The Workshop SDK supplies real edges, including taps released before
    // the update. Seed previous so advance() won't synthesize an extra press
    // from a key held across launcher selection or gamepad reconnection.
    void latch(uint8_t held,uint8_t pressed){
        pending |= pressed;
        previous=held;
    }
    template<class Tick>
    void advance(uint8_t held,unsigned ms,Tick tick){
        latch(held,held & ~previous);
        carry+=ms>125?125:ms;
        while(carry>=8){
            carry-=8;
            tick(uint8_t(held|pending),uint8_t(pending));
            pending=0;
        }
    }
};

struct Runner {
    static constexpr int unit=128, tile=20;
    int x=0,y=0,vx=0,vy=0,face=1;
    int grace=0,queued=0;
    bool grounded=false;
    int px() const {return x/unit;}
    int py() const {return y/unit;}
    void spawn(int centerX,int feetY) {
        *this=Runner{};
        x=centerX*unit; y=feetY*unit; grounded=true;
    }
    static int clamp(int v,int low,int high) {
        return v<low?low:v>high?high:v;
    }
    // Keep the camera steady inside the 80..119 dead zone.
    int camera(int previous,int worldWidth) const {
        int focus=px()-previous;
        int target=previous+clamp(focus-clamp(focus,80,119),-4,4);
        return worldWidth>320?clamp(target,0,worldWidth-320):0;
    }

    // Return true on takeoff. The level owns triggers, enemies and recovery.
    template<class Solid>
    bool move(uint8_t held,uint8_t pressed,int worldWidth,Solid solid,
              int half=8,int height=20) {
        if(grounded) grace=13; else if(grace) --grace;
        if(pressed&A) queued=16; else if(queued) --queued;
        const int dir=int(bool(held&Right))-int(bool(held&Left));
        if(dir) face=dir;
        int accel=grounded?(dir?14:19):(dir?9:2);
        vx+=clamp(dir*((held&B)?222:161)-vx,-accel,accel);
        bool takeoff=queued && grace;
        if(takeoff){queued=grace=0;grounded=false;vy=-448;}
        x=clamp(x+vx,half*unit,(worldWidth-half)*unit);
        if(vx){
            int side=(px()+(vx>0?half-1:-half))/tile;
            for(int row=(py()-height)/tile;row<=(py()-1)/tile;row++){
                if(!solid(side,row)) continue;
                x=(vx>0?side*tile-half:(side+1)*tile+half)*unit;
                vx=0;
                break;
            }
        }
        if(!(held&A) && vy< -211) vy=-211;
        vy=clamp(vy+9,-448,539);
        y+=vy;
        grounded=false;
        if(py()<height){y=height*unit;vy=0;return takeoff;}
        int row=(py()-(vy<0?height:0))/tile;
        for(int col=(px()-half+1)/tile;col<=(px()+half-2)/tile;col++){
            if(!solid(col,row)) continue;
            if(vy>=0 && y-vy<=row*tile*unit){
                grounded=true; y=row*tile*unit; vy=0; break;
            }
            if(vy<0){y=((row+1)*tile+height)*unit;vy=0;break;}
        }
        return takeoff;
    }
};
}
