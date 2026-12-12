/* World coordinates are pixels. The street stays open underneath every ledge.
   The window at the end lights up for every delivery; stamps are optional. */
#ifndef HOP_HOME_LEVEL_H
#define HOP_HOME_LEVEL_H
#define WORLD_WIDTH 11260
#define GOAL_X 11180
#define CHECKPOINT_X 5520
#define GROUND_Y 394

typedef struct { int x, y, w, h; } rect_t;
typedef struct { int x, y; } stamp_t;
static const rect_t platforms[] = {
    /* Lantern Lane: low awning, first rooftop, long forgiving landing. */
    {700,326,220,16}, {975,264,200,16}, {1235,242,230,16}, {1530,288,240,16},
    /* Signal Yard: step up beside the lamps and bridge the double barricade. */
    {3320,322,220,16}, {3590,254,180,16}, {3815,232,332,16}, {4210,300,245,16},
    /* Kite Market: climb three canopies to find the highest stamp. */
    {6370,324,180,16}, {6620,248,185,16}, {6880,212,260,16},
    {7200,268,272,16}, {7520,324,210,16},
    /* Moon Pier: short approach, long roof, two broad steps down to the door. */
    {9340,322,170,16}, {9560,251,205,16}, {9825,220,285,16},
    {10190,272,280,16}, {10540,316,430,16},
};
/* Four rooftops carry a marked downwind lane. */
static const unsigned express_roofs[] = {2U,6U,10U,15U};
#define BARRIER(x, width, height) {x, GROUND_Y - (height), width, height}
static const rect_t hazards[] = {
    BARRIER(384,42,16), BARRIER(1260,52,22), BARRIER(2110,48,20),
    BARRIER(2710,62,24), BARRIER(3200,48,26), BARRIER(3790,52,22),
    BARRIER(4060,56,24), BARRIER(4670,64,26), BARRIER(5200,46,22),
    BARRIER(5980,62,24), BARRIER(6220,56,26), BARRIER(6870,60,26),
    BARRIER(7260,66,26), BARRIER(7790,56,26), BARRIER(8320,66,26),
    BARRIER(8840,70,28), BARRIER(9130,52,24), BARRIER(9710,60,28),
    BARRIER(10190,68,28), BARRIER(10480,56,26), BARRIER(10860,64,26),
};
#undef BARRIER
static const stamp_t stamps[] = {
    {412,292}, {1080,232}, {3680,224}, {4704,287},
    {7010,183}, {8355,284}, {9940,189}
};
static unsigned district(int x) {
    if (x >= 8160) return 3U;
    if (x >= CHECKPOINT_X) return 2U;
    if (x >= 2560) return 1U;
    return 0U;
}
static const char *const neighborhoods[] = {"Lantern Lane", "Signal Yard", "Kite Market", "Moon Pier"};
#endif
