#pragma once

#include "core2_game.hpp"
#include "game.hpp"
#include <cstddef>

namespace core2_switcher {

struct SlotEntry {
    int slot;
    char title[64];
};

struct MenuAction {
    int slot = -1;       // Nonnegative only on the press that requests an external game.
    unsigned tone = 0;   // Short cue, in Hz.
    int remove_slot = -1;
};

class Menu {
public:
    // Keep this array alive until the next call. Entries use nonnegative slot IDs.
    void set_entries(const SlotEntry* entries, std::size_t count);
    void reset();  // Return home and wait for any held buttons to be released.
    bool at_home() const { return !playing_; }
    void release_inputs();  // Drop pending gestures when the controller disconnects.
    MenuAction update(core2::Input input);
    void draw(core2::Canvas& canvas) const;

private:
    const SlotEntry* entries_ = nullptr;
    std::size_t count_ = 0;
    std::size_t selected_ = 0;
    event_game::Game game_{};
    bool playing_ = false;
    bool confirm_remove_ = false;
    bool confirm_armed_ = false;
    uint8_t blocked_ = 0;
    uint8_t pending_ = 0;
    unsigned hold_ms_ = 0;
    unsigned tick_credit_ = 0;
};

}
