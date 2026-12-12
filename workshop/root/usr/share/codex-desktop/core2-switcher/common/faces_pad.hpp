#pragma once

#include "core2_game.hpp"
#include <M5Unified.h>

namespace core2_switcher {
// The A004 FACES bottom is on the Core2's internal M-Bus I2C pins.
inline bool read_faces(uint8_t& buttons) {
    auto& bus = M5.In_I2C;
    if (!bus.start(0x08, true, 100000)) return false;
    uint8_t raw = 0xff;
    const bool received = bus.read(&raw, 1, true);
    const bool stopped = bus.stop();
    if (received && stopped) buttons = core2::decode_faces(raw);
    return received && stopped;
}
}
