#include "game.hpp"
#include "patrol_sprites.h"
#include "patrol_backdrop.h"
#include "rally_pixels.h"
#include "rally_harbor.h"
#include "worlds.hpp"
#include <cstdio>
#include <cstring>

namespace event_game {
using core2::Canvas;
using core2::A;
using core2::B;
using core2::Start;

uint32_t crc32(const uint8_t* data, size_t length) {
    uint32_t crc = 0xffffffffu;
    for (size_t n=0;n<length;++n) {
        crc ^= data[n];
        for (unsigned bit=0;bit<8;++bit)
            crc = (crc>>1) ^ ((crc&1) ? 0xedb88320u : 0);
    }
    return ~crc;
}
static uint32_t le32(const uint8_t* b) {
    return uint32_t(b[0]) | uint32_t(b[1])<<8 | uint32_t(b[2])<<16 | uint32_t(b[3])<<24;
}
bool read_card(const uint8_t* bytes,size_t count,Card& card) {
    if (count!=card_bytes || memcmp(bytes,"WFS1",4) || bytes[4]>1 || bytes[5]>2 ||
        bytes[6]>1 || !bytes[7] || bytes[7]>15 || le32(bytes+28)!=crc32(bytes,28)) return false;
    Card next{};
    next.kind=static_cast<Kind>(bytes[4]); next.theme=static_cast<Theme>(bytes[5]);
    next.power=static_cast<Power>(bytes[6]); next.seed=le32(bytes+8);
    for (int i=0;i<16;++i) {
        uint8_t c=bytes[12+i];
        if ((i<bytes[7] && (c<32 || c>126)) || (i>=bytes[7] && c!=0)) return false;
        next.title[i]=static_cast<char>(c);
    }
    card=next;
    return true;
}
static int hex_digit(char c) {
    if (c>='0' && c<='9') return c-'0';
    if (c>='a' && c<='f') return c-'a'+10;
    if (c>='A' && c<='F') return c-'A'+10;
    return -1;
}
bool decode_command(const char* line,uint8_t (&bytes)[card_bytes]) {
    if (strlen(line)!=8+2*card_bytes || strncmp(line,"GCPLAY1 ",8)) return false;
    for (unsigned i=0;i<card_bytes;++i) {
        const int hi=hex_digit(line[8+2*i]), lo=hex_digit(line[9+2*i]);
        if (hi<0 || lo<0) return false;
        bytes[i]=uint8_t(hi*16+lo);
    }
    Card check;
    return read_card(bytes,sizeof(bytes),check);
}
uint8_t touch_buttons(int x,int y) {
    if (x<0 || x>=320 || y<208 || y>=240) return 0;
    constexpr uint8_t buttons[]={core2::Left,core2::Right,B,A};
    return buttons[x/80];
}
static uint32_t mix(uint32_t value) {
    value ^= value>>16; value*=0x7feb352dU; value^=value>>15; value*=0x846ca68bU;
    return value^(value>>16);
}
static int triangle(unsigned n,int half) {
    const int phase=int(n%(half*4));
    return phase<half*2 ? phase-half : half*3-phase;
}
void Game::select(const Card& next) {
    *this=Game{}; card=next;
}
void Game::start() {
    Card selected=card;
    select(selected); phase=Phase::Playing; robots.fill(true);
}
int Game::robot_x(unsigned i) const {
    const unsigned offset=mix(card.seed+stage)%63;
    return 55+int(i)*104+triangle(tick/(stage==2?2:3)+offset,23);
}
int Game::robot_y(unsigned i) const {
    return 61+int((i+stage)%2)*22+triangle(tick/3+i*9,7);
}
int Game::hazard_lane() const { return static_cast<int>(mix(card.seed+stage*31u)%3); }
int Game::star_lane() const {
    return (hazard_lane()+1+int((mix(card.seed+stage*31u)>>9)&1))%3;
}
unsigned Game::hit() {
    if (grace) return 0;
    grace=26; flash=9;
    if (shield) { shield=0; return 660; }
    if (--hearts==0) phase=Phase::Lost;
    return 160;
}
unsigned Game::patrol(uint8_t held) {
    unsigned sound=0;
    if (cooldown) --cooldown;
    if ((held&A) && !cooldown) {
        for (auto& shot:shots) if (!shot.live) {
            shot={x,169,true}; cooldown=boost?4:7; sound=620; break;
        }
    }
    for (auto& shot:shots) if (shot.live) {
        shot.y-=8;
        if (shot.y<28) shot.live=false;
        for (unsigned j=0;j<robots.size() && shot.live;++j) {
            if (robots[j] && std::abs(shot.x-robot_x(j))<=20 && std::abs(shot.y-robot_y(j))<=12) {
                shot.live=false; robots[j]=false; ++score; sound=850+score*25;
            }
        }
    }
    if (std::none_of(robots.begin(),robots.end(),[](bool alive){return alive;})) {
        if (++stage==3) { phase=Phase::Won; return 1250; }
        robots.fill(true); charge=1; warning=0; spark_y=-1; return 990;
    }
    if (warning>0 && --warning==0) spark_y=92;
    else if (spark_y>=0) {
        spark_y+=5+int(stage);
        if (spark_y>=170 && spark_y<=189 && std::abs(spark_x-x)<16) {
            spark_y=-1; sound=hit();
        } else if (spark_y>198) spark_y=-1;
    } else if (tick%(92-12*stage)==24) { spark_x=x; warning=26-int(stage)*3; sound=360; }
    return sound;
}
static int lane_x(int lane) { return 62+lane*98; }
unsigned Game::rally(uint8_t held) {
    road_progress+=2+int(boost>0)+int((held&A)!=0);
    if (road_progress<104) return 0;
    road_progress=0;
    const bool bumped=std::abs(x-lane_x(hazard_lane()))<32;
    const bool star=std::abs(x-lane_x(star_lane()))<33;
    unsigned sound=bumped?hit():0;
    if (star) {++score; sound=850+score*18;}
    if (++stage%3==0) charge=1;
    if (stage==12 && phase==Phase::Playing) {phase=Phase::Won; sound=1250;}
    return sound;
}
unsigned Game::update(uint8_t held,uint8_t pressed) {
    if (phase!=Phase::Playing) {
        if (pressed&(A|Start)) {start(); return 520;}
        return 0;
    }
    ++tick;
    if (boost>0) --boost;
    if (grace>0) --grace;
    if (flash>0) --flash;
    unsigned sound=0;
    if ((pressed&B) && charge) {
        --charge;
        if (card.power==Power::Shield) shield=1; else boost=72;
        sound=1050;
    }
    int dir=int(bool(held&core2::Right))-int(bool(held&core2::Left));
    x=std::clamp(x+dir*(boost?8:5),21,299);
    const unsigned action=card.kind==Kind::Patrol ? patrol(held) : rally(held);
    return action ? action : sound;
}

static void sprite(Canvas& c,const uint16_t* art,int sw,int sh,int xc,int bottom,
                   int w,int h,uint16_t transparent) {
    int left=xc-w/2, top=bottom-h;
    for (int y=std::max(0,top);y<std::min(208,top+h);++y) {
        const auto* src=&art[((y-top)*sh/h)*sw];
        auto* row=c.pixels+y*core2::width;
        for (int x=std::max(0,left);x<std::min(320,left+w);++x) {
            auto color=src[(x-left)*sw/w];
            if (color!=transparent) row[x]=color;
        }
    }
}
static void center(Canvas& c,int y,const char* text,uint16_t color,int scale) {
    c.text((320-(int(strlen(text))*4-1)*scale)/2,y,text,color,scale);
}
static void patrol_backdrop(Canvas& c, const Card& card) {
    auto* row = c.pixels + worlds::width * worlds::hud_height;
    if (card.theme != Theme::Space) {
        const auto* art = card.theme == Theme::Ocean ? worlds::patrol_ocean : worlds::patrol_garden;
        std::memcpy(row, art, worlds::scene_pixels * sizeof(*row));
        return;
    }
    const int offset = card.seed % 63;
    for (int y = worlds::hud_height; y < worlds::controls_y; ++y, row += worlds::width) {
        const auto* stars = &space_backdrop[(y * 192 / worlds::controls_y) * 384 + offset];
        std::memcpy(row, stars, worlds::width * sizeof(*row));
    }
}
static const uint16_t* rally_backdrop(Canvas& c, Theme theme) {
    auto* row = c.pixels + worlds::width * worlds::hud_height;
    if (theme != Theme::Ocean) {
        const auto* art = theme == Theme::Space ? worlds::rally_space : worlds::rally_garden;
        std::memcpy(row, art, (worlds::landscape_horizon-worlds::hud_height)*worlds::width*sizeof(*row));
        return art;
    }
    for (int y = worlds::hud_height; y < worlds::coast_horizon; ++y, row += worlds::width) {
        const auto* bay = rally_harbor[y * 150 / worlds::coast_horizon];
        for (int x = 0; x < worlds::width; ++x) row[x] = bay[56 + 2*x];
    }
    return nullptr;
}
static void rival(Canvas& c,unsigned id,int x,int bottom,int w,int h) {
    if (id%3==0) sprite(c,rally_hare,RALLY_HARE_W,RALLY_HARE_H,x,bottom,w,h,0xf81f);
    else if (id%3==1) sprite(c,rally_frog,RALLY_FROG_W,RALLY_FROG_H,x,bottom,w,h,0xf81f);
    else sprite(c,rally_raccoon,RALLY_RACCOON_W,RALLY_RACCOON_H,x,bottom,w,h,0xf81f);
}
void Game::draw(Canvas& c) const {
    constexpr uint16_t ink=0x0864, white=0xffff, gold=0xff46, water=0x5f3f;
    const bool is_patrol=card.kind==Kind::Patrol;
    if (is_patrol) {
        patrol_backdrop(c,card);
        for (unsigned i=0;i<robots.size();++i) if (robots[i] || phase==Phase::Title) {
            const unsigned frame=(i+stage)%2*4+(tick/4+i)%4;
            sprite(c,hi_art[frame],80,44,robot_x(i),robot_y(i)+11,45,26,0);
        }
        if (warning) {
            for(int y=99+(tick%6);y<183;y+=10) c.rect(spark_x-1,y,3,5,gold);
            c.rect(spark_x-11,191,22,3,gold);
        }
        if (spark_y>=0) {
            c.rect(spark_x-4,spark_y-12,8,15,0xfa02); c.rect(spark_x-1,spark_y-10,3,10,white);
        }
        for (auto s:shots) if(s.live) {c.rect(s.x-2,s.y-7,5,12,0x25bf); c.rect(s.x,s.y-5,2,7,white);}
        if (!(grace && tick%4==0))
            sprite(c,hi_art[8+tick/4%4],80,44,x,196,61,33,0);
    } else {
        const auto* landscape = rally_backdrop(c,card.theme);
        const int horizon = landscape ? worlds::landscape_horizon : worlds::coast_horizon;
        const int bend=triangle(stage*17+road_progress/3+(card.seed%31),25);
        for (int y=horizon;y<208;++y) {
            int d=(y-horizon)*142/(207-horizon);
            int middle=160+bend*(142-d)/142, half=15+d*5/4;
            const bool stripe=bool(((d*d/480+road_progress/3)%16)<8);
            if (landscape) {
                const auto* art = landscape+(y-worlds::hud_height)*worlds::width;
                auto* row = c.pixels+y*worlds::width;
                const int left = std::clamp(middle-half,0,worlds::width);
                const int right = std::clamp(middle+half,0,worlds::width);
                std::memcpy(row, art, left*sizeof(*row));
                std::memcpy(row+right, art+right, (worlds::width-right)*sizeof(*row));
            } else c.rect(0,y,320,1,stripe?0x0b92:0x1c36);
            c.rect(middle-half,y,2*half,1,stripe?0x420c:0x39eb);
            const int edge=2+d/16;
            c.rect(middle-half,y,edge,1,stripe?white:0xfac8);
            c.rect(middle+half-edge,y,edge,1,stripe?white:0xfac8);
            if(stripe) for (int side:{-1,1}) c.rect(middle+side*half/3,y,1+d/60,1,0xdedb);
        }
        int depth=road_progress;
        auto objx=[&](int lane) {return 160+(lane-1)*(13+85*depth/104)+bend*(104-depth)/104;};
        int bottom=horizon+7+depth*(178-horizon)/104;
        rival(c,stage+1,167+bend,horizon+10,11,12);
        rival(c,stage+2,141+bend,horizon+21,17,17);
        rival(c,stage,objx(hazard_lane()),bottom,14+depth/2,15+depth/2);
        sprite(c,rally_star,RALLY_STAR_W,RALLY_STAR_H,objx(star_lane()),bottom,
               11+depth/5,10+depth/5,0xf81f);
        if (!(grace && tick%4==0))
            sprite(c,rally_driver,RALLY_DRIVER_W,RALLY_DRIVER_H,x,205,78,62,0xf81f);
    }
    if (shield) {
        c.rect(x-33,188,3,12,water); c.rect(x+31,188,3,12,water);
        c.rect(x-27,199,57,2,water);
    }
    if(boost) for(int j=0;j<3;++j) c.rect(x-10+j*10,199,3,3+int((tick+j)%6),gold);
    if (flash) { c.rect(0,24,4,184,white); c.rect(316,24,4,184,white); }
    c.rect(0,0,320,24,ink);
    c.text(7,7,card.title,white,2);
    char status[32];
    if (is_patrol) snprintf(status,sizeof(status),"WAVE %u OF 3",std::min(stage+1,3U));
    else snprintf(status,sizeof(status),"GATE %u OF 12",std::min(stage+1,12U));
    c.text(145,7,status,gold,2);
    for (unsigned i=0;i<3;++i) c.rect(258+int(i)*18,8,12,7,i<hearts?0xfd29:0x3969);
    c.rect(0,208,320,32,ink);
    const char* action=phase==Phase::Title?"START":phase!=Phase::Playing?"REPLAY":is_patrol?"FIRE":"GAS";
    const char* controls[]={"LEFT","RIGHT","POWER",action};
    for(int i=0;i<4;++i){
        c.rect(i*80+2,209,76,2,i==2 && charge?gold:0x4ad1);
        c.text(i*80+40-int(strlen(controls[i]))*4,221,controls[i],i==2 && !charge ? 0x8410:white,2);
    }
    if (phase!=Phase::Playing) {
        c.rect(20,68,280,87,ink); c.rect(20,68,280,3,gold);
        if (phase==Phase::Title) {
            center(c,80,card.title,white,3);
            center(c,105,is_patrol?"DODGE SPARKS AND TAG 9 SCOUTS":"PASS 12 GATES AND CHASE STARS",white,2);
            center(c,121,card.power==Power::Shield?"POWER BLOCKS A BUMP":"POWER GIVES A SPEED BURST",water,2);
            center(c,139,"PRESS A OR TAP START",gold,2);
        } else {
            center(c,80,phase==Phase::Won?"FINISH!":"TRY AGAIN",white,3);
            snprintf(status,sizeof(status),is_patrol?"SCOUTS %u OF 9":"STARS %u OF 12",score);
            center(c,106,status,water,2); center(c,134,"PRESS A OR TAP REPLAY",gold,2);
        }
    }
}
}
