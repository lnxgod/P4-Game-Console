// A reproducible playthrough. Send controls only, with no modifications to Run.
typedef struct {
    int jump, twice, open;
} Pilot;
static unsigned pilot_key(Pilot *p, int i) {
    int x = px(g.x), y = px(g.y);
    unsigned k = FIRE;
    if (!g.boss) {
        k |= RIGHT;
        int jump = pit(x + 25), twice = 0;
        for (int j = 0; walls[j].w; j++) {
            int d = walls[j].x - x, h = y - walls[j].y;
            if (d >= 0 && d <= 33 && h > 0) {
                jump = 1;
                twice = h > 60;
            }
        }
        for (int j = 0; vents[j].w; j++)
            if (vents[j].x - x <= 25 && vents[j].x > x && y > FLOOR - VENT_HEIGHT)
                jump = 1;
        if (g.ground && jump && i - p->jump > 22) {
            p->jump = i;
            p->twice = twice;
        }
    } else {
        if (g.beam || !g.salvos)
            p->open = 0;
        else
            ++p->open;
        // Once the column locks, leave it and take the next deck early.
        int moving = g.boss == 2 && !g.morph && !g.beam && g.rest <= 110;
        Ledge pad = moving ? ledges[g.salvos & 1 ? RIGHT_PAD : LEFT_PAD] : refuge();
        int dest = g.salvos ? pad.x + pad.w / 2 : 4200;
        int d = dest - x;
        if (d > 5 || (mag(d) <= 5 && g.dir < 0))
            k |= RIGHT;
        if (d < -5)
            k |= LEFT;
        if (g.boss == 1 && g.ground && (g.salvos & 1) && p->open == 96) {
            p->jump = i;
            p->twice = 0;
        }
        if ((g.beam || moving) && g.ground && y > pad.y && mag(d) < 79 && i - p->jump > 22) {
            p->jump = i;
            p->twice = y - pad.y > 60;
        }
    }
    int age = i - p->jump;
    if (age < 22 || (p->twice && age >= 23 && age < 46))
        k |= JUMP;
    if (g.charge == 6 && ((g.boss && !g.beam) || (!g.boss && i % 97 == 0)))
        k |= WAVE;
    return k;
}
