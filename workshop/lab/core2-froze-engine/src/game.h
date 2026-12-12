#pragma once
#include <stdint.h>
namespace froze {
enum Button : uint8_t { Up=1, Down=2, Left=4, Right=8, A=16, B=32, Select=64, Start=128 };
enum class Song : uint8_t { Title, Valley, Cavern, Sky, Castle, Boss, Giant, Star, Clear, Win, Pause };
enum class Cue : uint8_t { None, Move, Go, Jump, Stomp, Coin, Bump, Smash, Sprout, Grow, Fire, Star, Life, Giant, Shoot, Hurt, Fall, Retry, Checkpoint, Warp, HitBoss, Defeat, Clear, Win, Pause, Resume };
struct Sound { Song song; bool mute; uint8_t n; Cue cues[12]; };
constexpr int CachePixels=320*240*2;
void reset(uint16_t* cache);  // keep cache alive, may pass nullptr if no rendering
Sound update(uint8_t held, unsigned dt_ms); // takes care of edges, mute on Select
void draw(uint16_t* pixels, int top, int rows); // tightly packed native-endian RGB565, width 320
const char* scene();
bool selftest();  // call before reset
}
