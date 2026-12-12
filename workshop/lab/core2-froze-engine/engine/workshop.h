#pragma once
// Included by a generated game's single translation unit. Hardware ownership
// stays in the existing SDK. The dedicated Games build uses board.cpp instead.
#include "core2_game.hpp"
#include "game.h"

namespace froze {
constexpr uint8_t fromWorkshop(uint8_t mask) {
    static_assert(Up==int(core2::Up) && Down==int(core2::Down) &&
                  Left==int(core2::Left) && Right==int(core2::Right) &&
                  A==int(core2::A) && B==int(core2::B));
    return uint8_t((mask & 63) | ((mask&core2::Start)?int(Start):0) |
                   ((mask&core2::Select)?int(Select):0));
}
inline unsigned tone(Sound packet){
    if(packet.mute || !packet.n) return 0;
    switch(packet.cues[packet.n-1]){
        case Cue::Jump:return 590;
        case Cue::Coin:return 990;
        case Cue::Fall:return 155;
        case Cue::Checkpoint:return 745;
        case Cue::Win:return 1175;
        case Cue::Pause:return 330;
        case Cue::None:return 0;
        default:return 440;
    }
}
}

const char* game_title(){return froze::cartTitle;}
void game_reset(){froze::reset(nullptr);}
unsigned game_update(core2::Input in){
    const auto held=froze::fromWorkshop(in.held);
    froze::timer.latch(held,froze::fromWorkshop(in.pressed));
    return froze::tone(froze::update(held,in.dt_ms));
}
void game_draw(core2::Canvas& output){froze::draw(output.pixels,0,240);}
bool game_check(){return froze::selftest();}
