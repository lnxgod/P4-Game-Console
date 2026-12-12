#include "core2_game.hpp"
#include <cstdio>

using namespace core2;

// Star Scout. Collect three stars and use the A button to pick each one up.
namespace {
enum class Scene { title, play, pause, win };
struct Game { Scene scene; int x,y,stars; } state;
constexpr int goals[][2]={{90,115},{150,158},{253,76}};
constexpr uint16_t ink=Canvas::rgb(10,20,46);
constexpr uint16_t light=Canvas::rgb(220,242,248);
constexpr uint16_t gold=Canvas::rgb(255,206,76);
constexpr uint16_t teal=Canvas::rgb(78,224,190);
}
const char* game_title() { return "Star Scout"; }
void game_reset() { state={Scene::title,40,115,0}; }

unsigned game_update(Input in) {
    if (state.scene==Scene::title || state.scene==Scene::win) {
        if (in.pressed & (A|Start)) {game_reset(); state.scene=Scene::play; return 480;}
        return 0;
    }
    if(in.pressed & (Start|B)) {
        state.scene=state.scene==Scene::play ? Scene::pause : Scene::play;
        return 320;
    }
    if(state.scene!=Scene::play) return 0;
    const int step=std::max(1,static_cast<int>(in.dt_ms)/9);
    state.x=std::clamp(state.x+step*(!!(in.held&Right)-!!(in.held&Left)),7,312);
    state.y=std::clamp(state.y+step*(!!(in.held&Down)-!!(in.held&Up)),38,214);
    if ((in.pressed&A) && std::abs(state.x-goals[state.stars][0])<=13 &&
        std::abs(state.y-goals[state.stars][1])<=13) {
        if(++state.stars==3) state.scene=Scene::win;
        return 640+100*state.stars;
    }
    return 0;
}

void game_draw(Canvas& c) {
    c.clear(ink);
    for (int i=0;i<41;++i) c.rect((17+53*i)%320,31+(29*i)%181,2,2,Canvas::rgb(68,100,146));
    c.text(12,10,game_title(),light,3);
    if (state.scene==Scene::title) {
        c.text(38,99,"FIND THREE STARS",gold,3);
        c.text(57,137,"PRESS A TO PLAY",teal,2);
        return;
    }
    if (state.scene==Scene::win) {
        c.text(59,100,"YOU GOT THEM",gold,3); c.text(57,139,"PRESS A TO REPLAY",teal); return;
    }
    if (state.scene==Scene::pause) {
        c.text(92,100,"PAUSED",gold,4); c.text(79,140,"B TO RESUME",teal); return;
    }
    char score[16]; std::snprintf(score,sizeof(score),"STARS %d",state.stars);
    c.text(244,12,score,gold);
    const auto& g=goals[state.stars];
    c.rect(g[0]-2,g[1]-7,5,15,gold); c.rect(g[0]-7,g[1]-2,15,5,gold);
    c.rect(state.x-6,state.y-6,13,13,teal); c.rect(state.x+1,state.y-3,3,3,ink);
    c.text(10,224,"PAD MOVE   A COLLECT   B PAUSE",light);
}

bool game_check() {
    game_reset();
    game_update({A,A,16});
    int x=state.x;
    game_update({Right,Right,20});
    if(state.x<=x) return false;
    game_update({B,B,16});
    x=state.x; game_update({Right,Right,20});
    if(state.scene!=Scene::pause || state.x!=x) return false;
    game_update({Start,Start,16});
    for (const auto& goal:goals) {
        while(state.x!=goal[0]) game_update({static_cast<uint8_t>(state.x<goal[0]?Right:Left),0,9});
        while(state.y!=goal[1]) game_update({static_cast<uint8_t>(state.y<goal[1]?Down:Up),0,9});
        if(!game_update({A,A,16})) return false;
    }
    if(state.scene!=Scene::win) return false;
    game_update({A,A,16});
    return state.scene==Scene::play && state.stars==0;
}
