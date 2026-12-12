// Exercise a generated game with just its local headers and the stock Core2 SDK.
#include "game.cpp"
#include <algorithm>
#include <cassert>
#include <cstring>

#ifdef FROZE_NATIVE
int main() {
    // Dedicated Games firmware receives raw samples and derives its own edges.
    assert(froze::selftest());
}
#else
namespace {
using namespace core2;

void check_input() {
    game_reset();
    // The Games launcher suppresses the initial edge on a held button.
    assert(!game_update({A, 0, 40}) && froze::game.phase == froze::Ready);
    game_update({0, A, 3});
    game_reset();
    assert(!game_update({0, 0, 8}) && froze::game.phase == froze::Ready);
    // The preview may see a press and release within a single frame.
    assert(!game_update({0, A, 3}));
    assert(game_update({0, 0, 5}) && froze::game.phase == froze::Flying);
    assert(game_update({0, Start, 48}) && froze::game.phase == froze::Paused);
    assert(game_update({0, Start, 48}) && froze::game.phase == froze::Flying);
    assert(game_update({Start, Start, 8}) && froze::game.phase == froze::Paused);
    const int clock = froze::game.clock;
    assert(!game_update({Start | Right, Right, 100}) && froze::game.clock == clock);
    assert(!game_update({0, Select, 8}) && froze::game.muted);
    assert(froze::game.phase == froze::Paused);
    assert(!game_update({0, Select, 8}) && !froze::game.muted);
}

int jump_height(uint8_t held) {
    game_reset();
    game_update({0, A, 8});
    assert(game_update({held, A, 80}) == 590);
    return 200 - froze::game.hero.py();
}

void check_frame() {
    // Fill the two independent buffers differently to catch partial redraws.
    constexpr int count = width * height;
    static uint16_t a[count + 2], b[count + 2];
    std::fill_n(a, count + 2, 0xabcd);
    std::fill_n(b, count + 2, 0x1234);
    Canvas front{a + 1}, back{b + 1};
    game_draw(front);
    game_draw(back);
    assert(a[0] == 0xabcd && a[count + 1] == 0xabcd);
    assert(b[0] == 0x1234 && b[count + 1] == 0x1234);
    assert(!std::memcmp(front.pixels, back.pixels, count * sizeof(uint16_t)));
}

void check_route() {
    // Same pad timeline on each run. Split updates at button changes.
    constexpr uint8_t run = Right | B, jump = run | A;
    constexpr struct { uint8_t held; unsigned ticks; } route[] = {
        {A, 1}, {0, 1}, {run, 123}, {jump, 66}, {run, 176}, {jump, 62},
        {run, 50}, {jump, 61}, {run, 147}
    };
    constexpr unsigned timings[][4] = {{8,8,8,8}, {16,16,16,16}, {33,33,33,33},
                                       {1,40,19,100}, {20,17,50,9}};
    froze::Run reference[sizeof(route) / sizeof(route[0])]{};
    for (const auto& intervals : timings) {
        game_reset();
        uint8_t previous = 0;
        unsigned frame = 0, i = 0;
        for (auto [held, ticks] : route) {
            unsigned remaining = ticks * 8;
            while (remaining) {
                const unsigned dt = std::min(remaining, intervals[frame++ % 4]);
                game_update({held, uint8_t(held & ~previous), dt});
                previous = held;
                remaining -= dt;
                check_frame();
            }
            const auto& now = froze::game;
            if (&intervals == &timings[0]) reference[i] = now;
            const auto& expected = reference[i++];
            assert(now.clock == expected.clock && now.camera == expected.camera);
            assert(now.hero.x == expected.hero.x && now.hero.y == expected.hero.y);
            assert(now.hero.vx == expected.hero.vx && now.hero.vy == expected.hero.vy);
        }
        assert(froze::game.phase == froze::Delivered && froze::game.saved && !froze::game.retries);
        game_update({A, A, 16});
        assert(froze::game.phase == froze::Flying && !froze::game.saved && !froze::game.camera);
    }
}
}

int main() {
    assert(!std::strcmp(game_title(), "Ridge Run"));
    assert(game_check());  // Fall, checkpoint, finish, replay.
    check_frame();
    check_input();
    assert(jump_height(0) < jump_height(A));
    check_route();
}
#endif
