// Original Workshop Core2 FACES host ABI, with the same packet format as Tab5.
#include "core2_game.hpp"
#include <cstdio>

int main() {
    static uint16_t pixels[320*240];
    core2::Canvas canvas{pixels};
    struct { uint8_t held, touch; uint16_t x, y, ms; } sample{};
    uint8_t previous = 0;
    game_reset();
    unsigned hz = 0;
    for (;;) {
        game_draw(canvas);
        uint16_t sound[] = {uint16_t(hz != 0),0,uint16_t(hz),50,5,2};
        if (!std::fwrite(sound,hz ? 12 : 4,1,stdout) ||
            !std::fwrite(pixels,sizeof pixels,1,stdout) || std::fflush(stdout)) return 1;
        if (!std::fread(&sample,sizeof sample,1,stdin)) return 0;
        hz = game_update({sample.held, uint8_t(sample.held & ~previous), sample.ms});
        previous = sample.held;
    }
}
