#include "state.h"
// Positions and velocities are Q8. The simulation is always 60 ticks/s.
Run *sunbreak_active_run;
const int gates[] = {42, 1450, 2910, 4160};
const Gap gaps[] = {{558, 52},  {959, 63},  {1290, 61}, {1664, 69}, {2010, 68}, {2290, 79},
                    {2630, 57}, {3112, 88}, {3440, 72}, {3700, 58}, {3944, 81}, {0, 0}};
// Solid bulkheads, then hot floor vents. Heights and landing surfaces are
// shared with the renderer, including the two-step climb in Relay.
const Ledge walls[] = {{326, 137, 36}, {843, 120, 44}, {1600, 96, 39},  {2474, 136, 48},
                       {2522, 94, 45}, {3346, 98, 38}, {3837, 116, 42}, {0, 0, 0}};
const Gap vents[] = {{710, 48},  {1138, 48}, {1838, 54}, {2210, 54},
                     {2760, 60}, {3012, 48}, {3550, 60}, {0, 0}};
const Ledge ledges[] = {// The two outer decks alternate as the live shelter.
                        [LEFT_PAD] = {4119, 126, 66},
                        [RIGHT_PAD] = {4254, 88, 64},
                        {4193, 79, 51},
                        {4200, 132, 60},
                        {135, 129, 89},
                        {264, 96, 83},
                        {385, 128, 90},
                        {536, 121, 87},
                        {623, 77, 58},
                        {695, 118, 85},
                        {832, 87, 78},
                        {941, 126, 92},
                        {1105, 125, 104},
                        {1256, 90, 97},
                        {1510, 126, 80},
                        {1640, 91, 98},
                        {1768, 81, 51},
                        {1830, 128, 78},
                        {1948, 94, 78},
                        {2050, 126, 79},
                        {2210, 120, 74},
                        {2345, 99, 85},
                        {2410, 116, 52},
                        {2620, 116, 66},
                        {2745, 83, 94},
                        {2995, 121, 98},
                        {3105, 87, 86},
                        {3258, 120, 84},
                        {3382, 107, 89},
                        {3510, 135, 96},
                        {3608, 88, 57},
                        {3675, 113, 73},
                        {3800, 75, 85},
                        {3930, 121, 113},
                        {0, 0, 0}};
typedef struct {
    int x, y, type;
} Spawn;
static const Spawn wave[] = {
    // Array: introduce one movement pattern per encounter before mixing them.
    {196, 155, DRIFT},
    {299, 81, BUD},
    {413, 162, HOPPER},
    {467, 88, DIVER},
    {529, 162, ROLLER},
    {680, 115, SPLITTER},
    {746, 104, BUD},
    {826, 162, ROLLER},
    {930, 82, DIVER},
    {1044, 103, DRIFT},
    {1164, 111, BUD},
    {1225, 162, HOPPER},
    {1370, 97, SPLITTER},
    // Relay: stagger the high and low approaches.
    {1554, 112, BUD},
    {1620, 142, DRIFT},
    {1747, 84, DIVER},
    {1805, 162, HOPPER},
    {1890, 114, BUD},
    {1945, 124, SPLITTER},
    {2099, 112, BUD},
    {2195, 106, DRIFT},
    {2255, 162, ROLLER},
    {2398, 85, BUD},
    {2436, 142, SPLITTER},
    {2540, 80, BUD},
    {2621, 76, DIVER},
    {2746, 162, HOPPER},
    {2795, 69, BUD},
    // Spire: leave the exit clear of new attackers during the boss fight.
    {3002, 162, ROLLER},
    {3050, 107, BUD},
    {3135, 130, SPLITTER},
    {3244, 84, DIVER},
    {3317, 106, BUD},
    {3417, 162, HOPPER},
    {3470, 81, DRIFT},
    {3571, 121, BUD},
    {3661, 162, ROLLER},
    {3746, 89, DIVER},
    {3863, 61, BUD},
    {3908, 131, SPLITTER},
    {4062, 81, DRIFT},
    {4105, 162, HOPPER},
    {99999, 0, 0}};
static unsigned rnd(void) {
    g.rng = g.rng * 1664525u + 1013904223u;
    return g.rng >> 16;
}
int pit(int x) {
    for (int i = 0; gaps[i].w; i++) {
        if (x < gaps[i].x)
            return 0;
        if (x < gaps[i].x + gaps[i].w)
            return 1;
    }
    return 0;
}
// Floor respawns never place the pilot in a wall, in a vent or on a pit lip.
static int hot_floor(int x, int margin) {
    for (int i = 0; vents[i].w; i++)
        if (x >= vents[i].x - margin && x < vents[i].x + vents[i].w + margin)
            return 1;
    return 0;
}
static int safe_floor(int x) {
    if (pit(x - 12) || pit(x + 12) || hot_floor(x, 12))
        return 0;
    for (int i = 0; walls[i].w; i++)
        if (x >= walls[i].x - 9 && x < walls[i].x + walls[i].w + 9)
            return 0;
    return 1;
}
static int in_wall(int x, int y) {
    for (int i = 0; walls[i].w; i++) {
        Ledge p = walls[i];
        if (x >= p.x && x < p.x + p.w && y >= p.y && y < FLOOR)
            return 1;
    }
    return 0;
}
static void cue(int s) {
    if (s > g.sound)
        g.sound = s;
}
// Subtitles share the lower status strip with warnings. Warnings take priority.
static void mode(int state) {
    g.mode = state;
    g.age = 0;
}
void sb_init(void) {
    g = (Run){0};
    g.dir = 1;
}
int sb_mode(void) { return g.mode; }
int sb_sound(void) {
    int k = g.sound;
    g.sound = 0;
    return k;
}
// Every credit starts at Array 01. Keep the session best and the held
// buttons so the input that starts a run cannot also trigger a jump.
static void begin(void) {
    g = (Run){.keys = g.keys, .high = g.high, .clock = g.clock, .dir = 1,
              .x = gates[0] * 256, .safe = gates[0], .y = FLOOR * 256,
              .ground = 1, .hp = MAX_HP, .notice = 100, .rng = 71, .charge = 2};
    mode(PLAY);
    cue(S_GATE);
}
static void particles(int x, int y, int n, int col) {
    for (int i = 0; i < n; i++) {
        Spark *s = &g.s[g.spark++ % FX];
        *s = (Spark){x * 256,
                     y * 256,
                     (int)(rnd() % 1230) - 615,
                     (int)(rnd() % 1150) - 790,
                     10 + (int)(rnd() % 17),
                     col};
    }
}
static void bolt(int x, int y, int vx, int vy, int hostile) {
    for (int i = 0; i < BOLTS; i++)
        if (!g.b[i].t) {
            g.b[i] = (Bolt){x * 256, y * 256, vx, vy, hostile ? 190 : 62, hostile};
            return;
        }
}
static void aim(int dx, int dy, int speed, int *vx, int *vy) {
    int n = imax(mag(dx), mag(dy)) + imin(mag(dx), mag(dy)) * 3 / 8;
    *vx = dx * speed / imax(1, n);
    *vy = dy * speed / imax(1, n);
}
static void shoot(unsigned k) {
    int x = px(g.x), y = px(g.y) - (g.duck ? 7 : 13), dx = g.dir, dy = 0;
    if ((k & UP) || ((k & DOWN) && !g.ground)) {
        dy = k & UP ? -1 : 1;
        if (!(k & (LEFT | RIGHT)))
            dx = 0;
    }
    g.aim = dy * (dx ? 1 : 2);
    int vx, vy;
    aim(dx, dy, 1620, &vx, &vy);
    if (!dy) {
        int best = 999;
        for (int i = 0; i < ENEMIES; i++) {
            Enemy *e = g.e + i;
            if (!e->hp)
                continue;
            int ex = px(e->x) - x, ey = px(e->y) - y, cost = mag(ex) + mag(ey);
            if (ex * g.dir >= 0 && cost < best &&
                mag(ey) < ((k & ASSIST) || e->kind == HEART ? 120 : 22 + mag(ex) / 4)) {
                best = cost;
                aim(ex, ey, 1620, &vx, &vy);
            }
        }
    }
    x += dx * 10;
    y += dy * 9;
    bolt(x, y, vx, vy, 0);
    if (g.spread) {
        bolt(x, y, vx - vy / 4, vy + vx / 4, 0);
        bolt(x, y, vx + vy / 4, vy - vx / 4, 0);
    }
    g.shot = 8;
    g.fired = 4;
    cue(S_SHOT);
}
static void hurt(int fall) {
    if (!fall && (g.inv || g.clear))
        return;
    g.hp--;
    g.inv = 95;
    g.shake = 7;
    g.combo = 0;
    g.spread = 0;
    cue(S_HURT);
    particles(px(g.x), px(g.y) - 10, 12, 2);
    if (!g.hp) {
        mode(LOST);
        cue(S_LOST);
        return;
    }
    if (fall) {
        g.cam = imin(g.cam, imax(0, g.safe - 42));
        g.x = g.safe * 256;
        g.y = FLOOR * 256;
        g.vy = g.vx = 0;
        g.ground = 1;
        g.jumps = 0;
        g.fall = 32;
    } else {
        g.vy = -640;
        g.vx = -g.dir * 480;
    }
}
static Enemy *add_enemy(int x, int y, int kind) {
    static const int vitality[] = {2, 3, 4, 2, 2, 3, 1, BOSS_HP};
    for (int i = 0; i < ENEMIES; i++) {
        if (g.e[i].hp)
            continue;
        int wait = kind == HOPPER ? HOP_REST : kind == DIVER ? 0 : 50 + (int)(rnd() % 35);
        g.e[i] = (Enemy){x * 256, y * 256, 0, 0, kind, vitality[kind], wait, 0, 0, y, x};
        return &g.e[i];
    }
    return 0;
}
// Both forms use one enemy slot. A phase break discards all shots, so a
// triple hit or a burst cannot also damage the unformed second core.
static void start_boss(void) {
    for (int i = 0; i < ENEMIES; i++)
        g.e[i].hp = 0;
    for (int i = 0; i < BOLTS; i++)
        if (g.b[i].foe)
            g.b[i].t = 0;
    Enemy *e = add_enemy(BOSS_X, 108, HEART);
    g.boss = 1;
    e->cd = 15;
    g.rest = 70;
    g.cam = 4100;
    g.notice = 68;
    cue(S_ALARM);
}
static void break_shell(Enemy *e) {
    for (int i = 0; i < BOLTS; i++)
        g.b[i].t = 0;
    g.beam = g.strike = g.notice = g.wave = g.fired = 0;
    g.boss = 2;
    g.morph = MORPH_TICKS;
    g.rest = UMBRA_REST;
    g.shake = 10;
    e->hp = UMBRA_HP;
    e->age = e->flash = 0;
    e->cd = 46;
    g.hp = imin(MAX_HP, g.hp + 1);
    g.charge = imin(ENERGY, g.charge + 2);
    g.score += 1000;
    particles(px(e->x), px(e->y), 32, 2);
    cue(S_GATE);
}
static void damage(Enemy *e, int value) {
    int x = px(e->x), y = px(e->y);
    // Firing and transformation close the core. During windup and in
    // stage two, simultaneous triple shots register as one impact.
    if (e->kind == HEART &&
        (g.morph || firing() || ((g.beam || g.boss == 2) && e->flash && value == 1)))
        return;
    e->flash = 4;
    e->hp = imax(0, e->hp - value);
    particles(x, y, 3, 1);
    if (e->hp)
        return;
    if (e->kind == HEART && g.boss == 1) {
        break_shell(e);
        return;
    }
    // Fragments are part of the parent's score. No extra drops or recursive splits.
    if (e->kind == FRAGMENT) {
        particles(x, y, 4, 2);
        return;
    }
    g.kills++;
    g.combo = imin(g.combo + 1, 8);
    g.chain = 115;
    g.score += (e->kind == HEART ? 2000 : 100 * g.combo);
    particles(x, y, 15, 2);
    cue(S_HIT);
    if (e->kind == HEART) {
        g.clear = 1;
        g.strike = 0;
        for (int i = 0; i < BOLTS; i++)
            g.b[i].t = 0;
        g.shake = 12;
        g.beam = 0;
        g.inv = 150;
        cue(S_WIN);
        return;
    }
    // A charged burst neutralizes a Splitter in one go. Normal fire releases
    // two small, divergent cells. The dead parent's slot can be reused here.
    if (e->kind == SPLITTER && value == 1) {
        for (int dir = -1; dir <= 1; dir += 2) {
            Enemy *part = add_enemy(x, y + dir * 5, FRAGMENT);
            if (part) {
                part->vx = -462;
                part->vy = dir * 350;
            }
        }
    }
    for (int i = 0; i < DROPS; i++)
        if (!g.d[i].t) {
            g.d[i] = (Drop){x * 256, y * 256, !(g.kills % 7) ? 2 : !(g.kills % 4) ? 1 : 0, 360};
            break;
        }
}
static void pulse(void) {
    if (g.charge < ENERGY)
        return;
    g.charge = 0;
    g.wave = 28;
    g.shake = 5;
    g.inv = imax(40, g.inv);
    cue(S_WAVE);
    for (int i = 0; i < BOLTS; i++)
        if (g.b[i].foe)
            g.b[i].t = 0;
    for (int i = 0; i < ENEMIES; i++) {
        Enemy *e = g.e + i;
        if (e->hp && mag(px(e->x - g.x)) < 250)
            damage(e, 9);
    }
}
int sheltered(void) {
    if (!g.beam)
        return 0;
    Ledge p = refuge();
    int x = px(g.x), y = px(g.y) - (g.duck ? 7 : 13);
    return x >= p.x - 3 && x <= p.x + p.w + 3 && y >= p.y - SHIELD_H && y < p.y;
}

// Umbra marks one fixed column during the open interval. This ends before
// the next shelter lights up. Neither the target nor the shelter tracks the pilot.
static void column_attack(int x) {
    if (g.rest == 110) {
        g.targetX = x;
        g.strike = STRIKE_WAIT + STRIKE_FIRE;
        cue(S_ALARM);
    } else if (g.strike)
        g.strike--;
    if (g.strike == STRIKE_FIRE) {
        cue(S_WAVE);
        particles(g.targetX, FLOOR - 2, 16, 1);
        g.shake = 4;
    }
    if (striking() && mag(x - g.targetX) <= STRIKE_RADIUS)
        hurt(0);
}
static void nexus(Enemy *e, int y) {
    g.bosstime++;
    int second = g.boss == 2;
    e->x = 256 * (4365 + cycle(g.bosstime / 2) / 3);
    if (g.beam && !--g.beam) {
        g.rest = second ? UMBRA_REST : 132;
        e->cd = second ? 46 : 18;
    }
    if (!g.beam && --g.rest <= 0) {
        ++g.salvos;
        g.returning = second;
        g.beam = warning_ticks() + firing_ticks();
        g.notice = 0;
        // Never force the player through a lingering crossfire to reach cover.
        for (int j = 0; j < BOLTS; j++)
            if (g.b[j].foe)
                g.b[j].t = 0;
        cue(S_ALARM);
    }
    if (second && !g.beam)
        column_attack(px(g.x));
    if (firing()) {
        int step = firing_ticks() - g.beam;
        if (step == 0 || step == SWEEP_TICKS)
            cue(S_ALARM);
        if (step >= SWEEP_TICKS)
            step = SWEEP_TICKS * 2 - 1 - step;
        g.beamy = LASER_LOW - step * (LASER_LOW - LASER_HIGH) / (SWEEP_TICKS - 1);
        e->y = g.beamy * 256;
        if (!sheltered() && mag(y - g.beamy) <= LASER_RADIUS + (g.duck ? 4 : 7))
            hurt(0);
    } else {
        int goal = g.beam ? LASER_LOW : 104 + cycle(g.bosstime * (1 + second));
        e->y += clamp(goal * 256 - e->y, -512, 512);
        g.beamy = px(e->y);
    }
    g.beamx = px(e->x);
}
static void enemies(void) {
    while (wave[g.spawn].x <= g.cam + 333) {
        Spawn s = wave[g.spawn++];
        add_enemy(s.x, s.y, s.type);
    }
    int x = px(g.x), y = px(g.y) - (g.duck ? 7 : 13);
    if (!g.boss && x >= 4160)
        start_boss();
    for (int i = 0; i < ENEMIES; i++) {
        Enemy *e = g.e + i;
        if (!e->hp)
            continue;
        int kind = e->kind, age = ++e->age;
        if (e->flash)
            e->flash--;
        if (px(e->x) < g.cam - 36) {
            e->hp = 0;
            continue;
        }
        if (kind == DRIFT) {
            e->x -= 180 + g.sector * 24;
            e->y += (clamp(g.y - 11 * 256 - e->y, -110, 110) + cycle(age * 3) * 6);
            e->y = clamp(e->y, 48 * 256, 159 * 256);
        }
        if (kind == ROLLER) {
            e->x -= 330 + g.sector * 28;
            e->y = (FLOOR - 9) * 256;
            if (pit(px(e->x))) {
                particles(px(e->x), 165, 4, 2);
                e->hp = 0;
                continue;
            }
        }
        if (kind == HOPPER) {
            // A brief compressed stance gives way to a fixed ballistic hop.
            if (e->cd > 0) {
                if (!--e->cd)
                    e->vy = -1010;
            } else {
                e->x -= 335 + g.sector * 19;
                e->vy += 39;
                e->y += e->vy;
                if (px(e->y) >= FLOOR - 9 && !pit(px(e->x))) {
                    e->y = (FLOOR - 9) * 256;
                    e->vy = 0;
                    e->cd = HOP_REST;
                }
                if (px(e->y) > 205) {
                    e->hp = 0;
                    continue;
                }
            }
        }
        if (kind == DIVER) {
            // Lock a trajectory once, then fly straight even if the pilot dodges.
            if (!e->vx) {
                e->x -= 166;
                e->y = e->base * 256 + cycle(age * 2) * 54;
                if (px(e->x) - x < 165) {
                    aim(imin(-24, x - px(e->x)), y - px(e->y), 870, &e->vx, &e->vy);
                    e->cd = DIVE_WARNING;
                }
            } else if (e->cd > 0)
                e->cd--;
            else {
                e->x += e->vx;
                e->y += e->vy;
                if (px(e->y) > 182 || px(e->y) < 15) {
                    particles(px(e->x), px(e->y), 4, 2);
                    e->hp = 0;
                    continue;
                }
            }
        }
        if (kind == SPLITTER) {
            e->x -= 140;
            e->y = e->base * 256 + cycle(age * 2) * 130;
        }
        if (kind == FRAGMENT) {
            e->x += e->vx;
            if (age > 18)
                e->vy += clamp((g.y - 14 * 256 - e->y) / 20 - e->vy, -16, 16);
            e->vy = clamp(e->vy, -350, 350);
            e->y = clamp(e->y + e->vy, 38 * 256, 163 * 256);
        }
        if ((kind == ROLLER || kind == HOPPER || kind == DIVER) && in_wall(px(e->x), px(e->y))) {
            particles(px(e->x), px(e->y), 5, 2);
            e->hp = 0;
            continue;
        }
        if (kind == HEART) {
            nexus(e, y);
            if (g.mode != PLAY)
                return;
            if (g.beam)
                continue;
        }
        int ex = px(e->x), ey = px(e->y),
            d = kind == HEART      ? 24
                : kind == FRAGMENT ? 7
                : kind == DIVER    ? 9
                                   : 11;
        if (mag(x - ex) < d && mag(y - ey) < d + 1)
            hurt(0);
        if (g.mode != PLAY)
            return;
        if (kind != BUD && kind != DRIFT && kind != HEART)
            continue;
        if (--e->cd <= 0 && ex > g.cam + 3 && ex < g.cam + 313 && mag(x - ex) > 23) {
            int vx, vy;
            aim(x - ex, y - ey, kind == HEART ? 600 : 420 + g.sector * 30, &vx, &vy);
            bolt(ex, ey, vx, vy, 1);
            if (kind == HEART) {
                bolt(ex, ey, vx - vy / 3, vy + vx / 3, 1);
                bolt(ex, ey, vx + vy / 3, vy - vx / 3, 1);
                if (g.boss == 2) {
                    bolt(ex, ey, vx - vy * 2 / 3, vy + vx * 2 / 3, 1);
                    bolt(ex, ey, vx + vy * 2 / 3, vy - vx * 2 / 3, 1);
                }
                e->cd = g.boss == 2 ? UMBRA_REST : 76;
            } else
                e->cd = kind == BUD ? 94 : 143;
        }
    }
}
static void objects(void) {
    int x = px(g.x), y = px(g.y) - (g.duck ? 7 : 13);
    for (int i = 0; i < BOLTS; i++) {
        Bolt *b = g.b + i;
        if (!b->t)
            continue;
        b->x += b->vx;
        b->y += b->vy;
        b->t--;
        int u = px(b->x), v = px(b->y);
        if (u < g.cam - 8 || u > g.cam + 329 || v < 16 || v > 200 || in_wall(u, v)) {
            b->t = 0;
            continue;
        }
        if (b->foe) {
            if (mag(u - x) < 8 && mag(v - y) < (g.duck ? 6 : 10)) {
                b->t = 0;
                hurt(0);
                if (g.mode != PLAY)
                    return;
            }
            continue;
        }
        for (int j = 0; j < ENEMIES; j++) {
            Enemy *e = g.e + j;
            if (!e->hp)
                continue;
            int r = e->kind == HEART ? 24 : e->kind == FRAGMENT ? 7 : 11;
            if (mag(px(e->x) - u) < r && mag(px(e->y) - v) < r) {
                b->t = 0;
                damage(e, 1);
                break;
            }
        }
    }
    for (int i = 0; i < DROPS; i++) {
        Drop *d = g.d + i;
        if (!d->t)
            continue;
        d->t--;
        int dx = x - px(d->x), dy = y - px(d->y);
        if (mag(dx) < 70 && mag(dy) < 86) {
            d->x += clamp(dx * 45, -990, 990);
            d->y += clamp(dy * 45, -990, 990);
        } else
            d->y = imin(d->y + 80, 154 * 256);
        if (mag(dx) < 12 && mag(dy) < 14) {
            d->t = 0;
            g.score += 25;
            g.charge = imin(ENERGY, g.charge + 1);
            if (d->kind == 1)
                g.spread = 370;
            if (d->kind == 2)
                g.hp = imin(MAX_HP, g.hp + 1);
            particles(x, y, 6, 0);
            cue(S_CATCH);
        }
    }
}
static void travel(unsigned k, unsigned press) {
    int run = ((k & RIGHT) != 0) - ((k & LEFT) != 0);
    if (run)
        g.dir = run;
    g.duck = (k & DOWN) && g.ground && !run;
    int target = run * 493;
    g.vx += clamp(target - g.vx, -(run ? 98 : 140), run ? 98 : 140);
    if (g.ground) {
        g.coyote = 6;
        g.jumps = 0;
    } else if (g.coyote)
        g.coyote--;
    if (press & JUMP)
        g.buffer = 6;
    else if (g.buffer)
        g.buffer--;
    if (g.buffer && (g.coyote || g.jumps < 2)) {
        g.jumps = g.coyote ? 1 : 2;
        g.coyote = 0;
        g.buffer = 0;
        g.ground = 0;
        g.vy = g.jumps == 1 ? -1370 : -1170;
        particles(px(g.x), px(g.y), 7, 0);
        cue(S_JUMP);
    }
    if (!(k & JUMP) && g.vy < -770)
        g.vy = -770;
    int previousFeet = g.y, prev = px(previousFeet);
    g.x += g.vx;
    g.x = clamp(g.x, (g.cam + 10) * 256, (g.boss ? 4324 : 4402) * 256);
    // Resolve sides before vertical movement. Tops stay solid even with Down.
    for (int i = 0; walls[i].w; i++) {
        Ledge p = walls[i];
        int l = p.x - WALL_MARGIN, r = p.x + p.w + WALL_MARGIN;
        if (prev > p.y && px(g.x) > l && px(g.x) < r) {
            g.x = (px(g.x) < (l + r) / 2 ? l : r) * 256;
            g.vx = 0;
        }
    }
    g.vy = imin(1536, g.vy + 55);
    g.y += g.vy;
    if (g.y < 42 * 256) {
        g.y = 42 * 256;
        g.vy = 0;
    }
    int x = px(g.x), y = px(g.y), hit = 300;
    if (!pit(x))
        hit = FLOOR;
    for (int i = 0; walls[i].w; i++) {
        Ledge p = walls[i];
        if (x > p.x - WALL_MARGIN && x < p.x + p.w + WALL_MARGIN && prev <= p.y)
            hit = imin(hit, p.y);
    }
    if (!(k & DOWN))
        for (int i = 0; ledges[i].w; i++) {
            Ledge p = ledges[i];
            // A quick Down tap moves the feet a fraction of a pixel past the ledge.
            // Keep that precision so releasing Down cannot catch the same ledge.
            if (x >= p.x - 3 && x <= p.x + p.w + 3 && previousFeet <= p.y * 256)
                hit = imin(hit, p.y);
        }
    if (prev <= hit && y >= hit && g.vy >= 0 && hit <= FLOOR) {
        g.y = hit * 256;
        g.vy = 0;
        g.ground = 1;
        g.jumps = 0;

    } else
        g.ground = 0;
    if (px(g.y) > FLOOR - VENT_HEIGHT && hot_floor(x, 3)) {
        hurt(0);
        if (g.mode != PLAY)
            return;
    }
    if (g.ground && run)
        g.walk = (g.walk + 1) % 24;
    if (y > 214) {
        hurt(1);
        return;
    }
    if (g.sector < 3 && x >= gates[g.sector + 1]) {
        g.sector++;
        g.notice = 104;
        g.hp = MAX_HP;
        g.charge = imin(ENERGY, g.charge + 2);
        cue(S_GATE);
    }
    if (!g.boss)
        g.cam = imin(4100, imax(g.cam, x - 105));
    // Keep the last clear strip behind the jump, even if the camera has
    // scrolled past it. A failed jump must never skip the pit automatically.
    if (px(g.y) <= FLOOR && safe_floor(x))
        g.safe = x;
}
void sb_step(unsigned k) {
    unsigned press = k & ~g.keys;
    g.keys = k;
    g.clock = (g.clock + 1) % 864000;
    g.age = imin(10000, g.age + 1);
    if (g.mode == TITLE) {
        if (press & (START | FIRE | JUMP))
            begin();
        return;
    }
    if (press & BACK) {
        mode(TITLE);
        cue(S_CLICK);
        return;
    }
    if (g.mode == LOST || g.mode == WON) {
        if (g.age > 22 && (press & (START | FIRE | JUMP)))
            begin();
        return;
    }
    if (press & START) {
        mode(g.mode == PAUSE ? PLAY : PAUSE);
        cue(S_CLICK);
        return;
    }
    if (g.mode != PLAY)
        return;
    g.t = (g.t + 1) % 864000;
    if (g.shake)
        g.shake--;
    for (int i = 0; i < FX; i++) {
        Spark *s = g.s + i;
        if (s->t) {
            s->t--;
            s->x += s->vx;
            s->y += s->vy;
            s->vy += 42;
        }
    }
    if (g.clear) {
        if (g.clear % 5 == 0)
            particles(4260 + rnd() % 140, 60 + rnd() % 90, 12, rnd() % 3);
        if (++g.clear > 90) {
            mode(WON);
            cue(S_WIN);
        }
        return;
    }
    if (g.inv)
        g.inv--;
    if (g.notice)
        g.notice--;
    if (g.wave)
        g.wave--;
    if (g.shot)
        g.shot--;
    if (g.fall)
        g.fall--;
    if (g.spread && !g.morph)
        g.spread--;
    if (g.fired)
        g.fired--;
    if (g.chain && !--g.chain)
        g.combo = 0;
    travel(k, press);
    if (g.mode != PLAY)
        return;
    if (g.morph) {
        Enemy *e = &g.e[0];
        e->x += clamp(4365 * 256 - e->x, -256, 256);
        e->y += clamp(100 * 256 - e->y, -512, 512);
        e->age++;
        if (g.morph == 90 || g.morph == 45) {
            particles(px(e->x), px(e->y), 14, 0);
            cue(S_WAVE);
        }
        g.morph--;
        return;
    }
    if (press & WAVE)
        pulse();
    if (g.morph || g.clear) {
        g.high = imax(g.score, g.high);
        return;
    }
    if ((k & (FIRE | ASSIST)) && !g.shot)
        shoot(k);
    if (!g.clear)
        enemies();
    if (g.mode == PLAY)
        objects();
    g.high = imax(g.score, g.high);
}
