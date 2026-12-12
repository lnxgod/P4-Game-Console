#pragma once
#include <cstdint>

namespace event_game::worlds {
constexpr int width = 320;
constexpr int hud_height = 24;
constexpr int coast_horizon = 65;
constexpr int landscape_horizon = 109;
constexpr int controls_y = 208;
constexpr int scene_pixels = width * (controls_y - hud_height);

extern const uint16_t patrol_ocean[scene_pixels];
extern const uint16_t patrol_garden[scene_pixels];
extern const uint16_t rally_space[scene_pixels];
extern const uint16_t rally_garden[scene_pixels];
}
