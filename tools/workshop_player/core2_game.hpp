#pragma once
#include <algorithm>
#include <cstddef>
#include <cstdint>

namespace core2 {
constexpr int width = 320;
constexpr int height = 240;
enum Button : uint8_t {
    Up = 1, Down = 2, Left = 4, Right = 8, A = 16, B = 32, Start = 64, Select = 128
};

// The original ATmega328 FACES panel returns active-low pins. Its Select and
// Start buttons occupy bits 6 and 7 respectively. The same public mask is used everywhere.
constexpr uint8_t decode_faces(uint8_t raw) {
    const uint8_t on = static_cast<uint8_t>(~raw);
    return (on & 0x3f) | ((on & 0x40) << 1) | ((on & 0x80) >> 1);
}
struct Input {
    uint8_t held;
    uint8_t pressed;
    unsigned dt_ms;
};

struct Canvas {
    uint16_t* pixels;
    static constexpr uint16_t rgb(unsigned r, unsigned g, unsigned b) {
        return ((r & 248) << 8) | ((g & 252) << 3) | (b >> 3);
    }
    void clear(uint16_t color) { std::fill_n(pixels, width*height, color); }
    void rect(int x, int y, int w, int h, uint16_t color) {
        const int right = std::min(width, x+w);
        const int bottom = std::min(height, y+h);
        x = std::max(x, 0);
        y = std::max(y, 0);
        if (x >= right || y >= bottom) return;
        for (int row=y; row<bottom; ++row)
            std::fill(pixels+row*width+x, pixels+row*width+right, color);
    }
    // Compact 3×5 uppercase and numeric font, in rows from top to bottom.
    void text(int x, int y, const char* s, uint16_t color, int scale=2) {
        static constexpr uint16_t letters[] = {
            0x2bed,0x6bae,0x3923,0x6b6e,0x79a7,0x79a4,0x396b,0x5bed,0x7497,
            0x126a,0x5bad,0x4927,0x5fed,0x5f6d,0x2b6a,0x6ba4,0x2b7b,0x6bad,
            0x388e,0x7492,0x5b6f,0x5b6a,0x5bfd,0x5aad,0x5a92,0x72a7
        };
        static constexpr uint16_t digits[] = {0x7b6f,0x3497,0x62a7,0x72cf,0x5bc9,0x79cf,0x79ef,0x7249,0x7bef,0x7bcf};
        for (;*s; ++s, x+=4*scale) {
            char c=*s;
            if(c>='a' && c<='z') c-=32;
            uint16_t bits=0;
            if(c>='A' && c<='Z') bits=letters[c-'A'];
            if(c>='0' && c<='9') bits=digits[c-'0'];
            for(int row=0; row<5; ++row)
                for(int col=0; col<3; ++col)
                    if(bits & (1u<<(14-3*row-col))) rect(x+col*scale,y+row*scale,scale,scale,color);
        }
    }
};
}

// The learner owns these functions in main/game.cpp. update returns a short
// cue's tone in Hz, or zero for silence. Host and board share the same rules.
void game_reset();
unsigned game_update(core2::Input input);
void game_draw(core2::Canvas& canvas);
bool game_check();
const char* game_title();
