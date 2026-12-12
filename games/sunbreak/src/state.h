#ifndef SB_STATE
#define SB_STATE
#include "sunbreak.h"
enum {
    FLOOR = 171,
    ENERGY = 6,
    MAX_HP = 3,
    ENEMIES = 11,
    BOLTS = 28,
    DROPS = 18,
    FX = 52,
    BOSS_X = 4380,
    LIMIT = 4510
};
enum { DRIFT, ROLLER, BUD, HOPPER, DIVER, SPLITTER, FRAGMENT, HEART };
enum { DIVE_WARNING = 26, HOP_REST = 12, BOSS_HP = 50, UMBRA_HP = 56 };
enum {
    MORPH_TICKS = 135,
    STRIKE_WAIT = 60,
    STRIKE_FIRE = 20,
    STRIKE_RADIUS = 21,
    UMBRA_REST = 136,
    SHIELD_H = 36,
    LASER_RADIUS = 11,
    SWEEP_TICKS = 55,
    LASER_LOW = 149,
    LASER_HIGH = 49,
    LEFT_PAD = 0,
    RIGHT_PAD = 1,
    WALL_MARGIN = 6,
    VENT_HEIGHT = 12
};
typedef struct {
    int x, y, w;
} Ledge;
typedef struct {
    int x, w;
} Gap;
typedef struct {
    int x, y, vx, vy, kind, hp, cd, flash, age, base, source;
} Enemy;
typedef struct {
    int x, y, vx, vy, t, foe;
} Bolt;
typedef struct {
    int x, y, kind, t;
} Drop;
typedef struct {
    int x, y, vx, vy, t, color;
} Spark;
typedef struct {
    int mode, clock, t, age, score, high, cam, x, y, vx, vy, dir, ground, jumps, coyote, buffer,
        walk, aim, duck;
    int inv, hp, charge, shot, wave, spread, shake, sector, notice, combo, chain, fired,
        kills;
    int spawn, boss, bosstime, beam, beamy, clear, sound, safe, fall;
    int rest, salvos, returning, beamx;
    int morph, strike, targetX;
    unsigned keys, rng;
    Enemy e[ENEMIES];
    Bolt b[BOLTS];
    Drop d[DROPS];
    Spark s[FX];
    int spark;
} Run;
extern Run *sunbreak_active_run;
#define g (*sunbreak_active_run)
extern const Gap gaps[];
extern const Ledge ledges[], walls[];
extern const Gap vents[];
static inline Ledge refuge(void) { return ledges[g.salvos & 1 ? LEFT_PAD : RIGHT_PAD]; }
static inline int warning_ticks(void) { return g.returning ? 108 : 120; }
static inline int firing_ticks(void) { return (1 + g.returning) * SWEEP_TICKS; }
static inline int firing(void) { return g.beam > 0 && g.beam <= firing_ticks(); }
int sheltered(void);
static inline int striking(void) { return g.strike > 0 && g.strike <= STRIKE_FIRE; }
static inline int boss_health(void) { return g.boss == 2 ? UMBRA_HP : BOSS_HP; }
extern const int gates[];
static inline int imin(int a, int b) { return a < b ? a : b; }
static inline int imax(int a, int b) { return a > b ? a : b; }
static inline int clamp(int a, int lo, int hi) { return a < lo ? lo : (a > hi ? hi : a); }
static inline int mag(int a) { return a < 0 ? -a : a; }
static inline int px(int a) { return a >> 8; }
static inline int cycle(int t) {
    int r = t & 127;
    return (r < 64 ? r : 127 - r) - 32;
}
int pit(int x);
#endif
