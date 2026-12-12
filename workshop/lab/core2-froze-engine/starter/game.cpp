// Sky Courier is an engine exercise. Build a new game around the child's brief.
// This file and its sibling headers are the complete Workshop-side source.
#include "game.h"
#include "graphics.h"
#include "scroller.h"
#include "course.h"
#include "art.h"

namespace froze {
constexpr const char* cartTitle="Sky Courier";
enum Phase { Ready, Flying, Paused, Delivered };
struct Run {
    Runner hero;
    Phase phase;
    int camera, clock, retries;
    bool saved, muted, collected[count];
};
static Run game;
static Stepper timer;

static void restart(){
    bool muted=game.muted;
    game={};
    game.muted=muted;
    game.hero.spawn(38,200);
}
void reset(uint16_t*){timer={};restart();}
const char* scene(){
    const char* names[]={"Title","Run","Pause","Finish"};
    return names[game.phase];
}
static void tick(uint8_t held,uint8_t pressed,Sound& packet){
    auto cue=[&](Cue c){ if(packet.n<12) packet.cues[packet.n++]=c; };
    if(pressed&Select)game.muted=!game.muted;
    if(game.phase==Ready || game.phase==Delivered){
        if(pressed&(Start|A)){restart();game.phase=Flying;cue(Cue::Go);}
        return;
    }
    if(pressed&Start){
        game.phase=game.phase==Paused?Flying:Paused;
        cue(game.phase==Paused?Cue::Pause:Cue::Resume);
        return;
    }
    if(game.phase==Paused)return;
    ++game.clock;
    auto& p=game.hero;
    if(p.move(held,pressed,width,solid))cue(Cue::Jump);
    if(p.py()>248){
        p.spawn(game.saved?checkpoint:38,200);
        game.camera=game.saved?checkpoint-96:0;
        ++game.retries;cue(Cue::Fall);
    }
    if(!game.saved && p.grounded && p.px()>=checkpoint){
        game.saved=true;cue(Cue::Checkpoint);
    }
    for(int i=0;i<count;i++){
        int dx=p.px()-pickups[i],dy=p.py()-10-pickupY(i);
        if(!game.collected[i] && dx*dx+dy*dy<19*19){game.collected[i]=true;cue(Cue::Coin);}
    }
    game.camera=p.camera(game.camera,width);
    if(p.px()>=finish && p.grounded){game.phase=Delivered;cue(Cue::Win);}
}
Sound update(uint8_t held,unsigned ms){
    Sound s{};
    timer.advance(held,ms,[&](uint8_t mask,uint8_t edge){tick(mask,edge,s);});
    s.mute=game.muted;
    s.song=game.phase==Paused?Song::Pause:game.phase==Ready?Song::Title:
           game.phase==Delivered?Song::Win:Song::Sky;
    return s;
}
void draw(uint16_t* pixels,int top,int rows){
    Surface band(pixels,top,rows);
    scenery(band,game.camera,top,rows);
    for(int col=game.camera/20;col<=(game.camera+319)/20;++col){
        for(int row=0;row<12;row++)if(solid(col,row)){
            int x=col*20-game.camera,y=row*20;
            band.fill(x,y,20,20,0x31f0); band.fill(x+1,y+1,18,18,0x5274);
            if(!solid(col,row-1)){
                band.fill(x,y,20,6,0x35b2);
                band.fill(x,y,20,3,0xa7ef);
            }
        }
    }
    const int flag=checkpoint-game.camera,box=finish-game.camera;
    band.fill(flag,156,3,44,0x1930);
    band.fill(flag+3,156,17,12,game.saved?0x47f1:0xf9ec);
    band.fill(box,160,5,40,0x1930);
    band.roundBox(box-12,151,30,23,5,0x1930);
    envelope(band,box+3,162);
    for(int i=0;i<count;i++){
        if(!game.collected[i])envelope(band,pickups[i]-game.camera,pickupY(i));
        band.roundBox(9+i*14,10,10,10,2,game.collected[i]?0xff46:0x1930);
    }
    auto& p=game.hero;
    drone(band,p.px()-game.camera,p.py(),p.face,game.clock,p.grounded && p.vx);
    if(game.phase!=Flying){
        label(band,game.phase==Ready?cartTitle:game.phase==Paused?"PAUSED":"DELIVERED",
              game.phase==Paused?"START RESUME":game.phase==Ready?"A JUMP  B RUN":"A REPLAY");
    }
}
// A pad-only regression route. Edit it with the course.
bool selftest(){
    reset(nullptr); update(A,4);update(0,4);
    if(game.phase!=Flying)return false;
    update(Start,8);update(Right,80);
    if(game.phase!=Paused || game.hero.px()!=38)return false;
    update(Start,8);update(0,8);
    for(int i=0;i<400 && !game.retries;i++)update(Right|B,8);
    if(game.retries!=1 || game.hero.px()!=38)return false;
    bool jumped=false;
    for(int i=0;i<1000 && game.phase==Flying;i++){
        int x=game.hero.px();
        bool jump=(x>=238 && x<352)||(x>=657 && x<764)||(x>=851 && x<957);
        update(Right|B|(jump?A:0),8);
        jumped|=game.hero.py()<146;
    }
    bool success=game.phase==Delivered && game.saved && jumped && game.retries==1;
    update(A,8);
    success=success && game.phase==Flying && !game.saved && !game.retries;
    reset(nullptr);
    return success;
}
}
#ifndef FROZE_NATIVE
#include "workshop.h"
#endif
