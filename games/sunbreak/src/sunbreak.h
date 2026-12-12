#ifndef SUNBREAK_H
#define SUNBREAK_H
#include <stdint.h>
#ifdef __cplusplus
extern "C" {
#endif
enum {
    LEFT = 1,
    RIGHT = 2,
    UP = 4,
    DOWN = 8,
    JUMP = 16,
    FIRE = 32,
    WAVE = 64,
    START = 128,
    BACK = 256,
    ASSIST = 512
};
enum { TITLE, PLAY, PAUSE, LOST, WON };
enum {
    S_NONE,
    S_JUMP,
    S_SHOT,
    S_HIT,
    S_CATCH,
    S_HURT,
    S_WAVE,
    S_GATE,
    S_WIN,
    S_LOST,
    S_ALARM,
    S_CLICK
};
void sb_init(void);
void sb_step(unsigned held);
int sb_mode(void);
int sb_sound(void);
#ifdef __cplusplus
}
#endif
#endif
