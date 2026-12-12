#pragma once
#include "core2_game.hpp"
#include <array>
#include <cstdint>

namespace event_game {
enum class Kind : uint8_t { Patrol, Rally };
enum class Theme : uint8_t { Space, Ocean, Garden };
enum class Power : uint8_t { Shield, Boost };
enum class Phase { Title, Playing, Won, Lost };

struct Card {
    Kind kind{};
    Theme theme{};
    Power power{};
    uint32_t seed{};
    char title[16]{};
};
constexpr unsigned card_bytes = 32;
uint32_t crc32(const uint8_t* data, size_t length);
bool read_card(const uint8_t* bytes, size_t count, Card& card);
bool decode_command(const char* line, uint8_t (&bytes)[card_bytes]);
uint8_t touch_buttons(int x, int y);

struct Shot { int x=0, y=0; bool live=false; };
struct Game {
    Card card{};
    Phase phase=Phase::Title;
    unsigned tick=0, stage=0, score=0, hearts=3;
    int x=160, charge=1, boost=0, shield=0, grace=0, flash=0;
    int cooldown=0, warning=0, spark_x=0, spark_y=-1;
    int road_progress=0;
    std::array<bool,3> robots{};
    std::array<Shot,5> shots{};
    void select(const Card& next);
    unsigned update(uint8_t held, uint8_t pressed);
    void draw(core2::Canvas& canvas) const;
    int robot_x(unsigned index) const;
    int robot_y(unsigned index) const;
    int hazard_lane() const;
    int star_lane() const;
private:
    void start();
    unsigned hit();
    unsigned patrol(uint8_t held);
    unsigned rally(uint8_t held);
};
}
