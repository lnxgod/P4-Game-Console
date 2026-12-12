#include "game.hpp"
#include <algorithm>

namespace {
// The laptop fills only this record inside the released executable. Volatile
// reads prevent the compiler from folding the starter's choices into code.
struct Profile {
    char tag[16];
    uint8_t card[event_game::card_bytes];
};
alignas(4) const Profile profile = {"CORE2-GUEST-V1", {
    0x57,0x46,0x53,0x31,0,0,0,10,0x40,0xec,0xbc,0x17,
    'A','r','c','a','d','e',' ','K','i','t',0,0,0,0,0,0,0xb4,0xb1,0x3b,0xed
}};
event_game::Game game;
unsigned credit;
uint8_t pending;
}

void game_reset() {
    const volatile uint8_t* flash = profile.card;
    uint8_t bytes[event_game::card_bytes];
    for (size_t i = 0; i < sizeof(bytes); ++i) bytes[i] = flash[i];
    event_game::Card card{};
    if (event_game::read_card(bytes, sizeof(bytes), card)) game.select(card);
    credit = 0;
    pending = 0;
}

unsigned game_update(core2::Input input) {
    credit += 30 * std::min(input.dt_ms, 100u);
    pending |= input.pressed;
    unsigned tone = 0;
    while (credit >= 1000) {
        credit -= 1000;
        const unsigned cue = game.update(input.held, pending);
        pending = 0;
        if (cue) tone = cue;
    }
    return tone;
}

void game_draw(core2::Canvas& canvas) {
    game.draw(canvas);
}
