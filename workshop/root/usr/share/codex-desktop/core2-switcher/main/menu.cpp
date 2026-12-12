#include "menu.hpp"
#include <algorithm>
#include <cstdio>
#include <cstring>

namespace core2_switcher {
namespace {

using core2::Canvas;
using namespace event_game;

constexpr Card presets[] = {
    {Kind::Patrol, Theme::Space, Power::Shield, 117, "Finch Patrol"},
    {Kind::Rally, Theme::Ocean, Power::Boost, 55, "Otter Rally"}
};
constexpr const char* goals[] = {"Tag 9 scouts", "Race through 12 gates"};
constexpr std::size_t builtins = sizeof(presets) / sizeof(presets[0]);
constexpr std::size_t per_page = 3;
constexpr unsigned return_hold_ms = 800;
constexpr auto navy = Canvas::rgb(14, 27, 40);
constexpr auto paper = Canvas::rgb(247, 247, 231);
constexpr auto muted = Canvas::rgb(171, 197, 200);
constexpr auto rule = Canvas::rgb(54, 76, 83);
constexpr auto yellow = Canvas::rgb(255, 210, 83);

void draw_title(Canvas& c, int x, int y, const char* text, uint16_t color) {
    // The shared font supplies letters and numbers. These three extra glyphs
    // cover the punctuation in Workshop game titles at the same 2x scale.
    for (; *text; ++text, x += 8) {
        switch (*text) {
        case '.': c.rect(x + 2, y + 8, 2, 2, color); break;
        case '_': c.rect(x, y + 8, 6, 2, color); break;
        case '-': c.rect(x, y + 4, 6, 2, color); break;
        default:
            const char glyph[]{*text, 0};
            c.text(x, y, glyph, color, 2);
        }
    }
}

void draw_row(Canvas& c, int y, const char* title, const char* goal, bool selected) {
    constexpr std::size_t line_chars = 34;
    const auto ink = selected ? navy : paper;
    if (selected) {
        c.rect(8, y, 304, 45, yellow);
        c.rect(15, y + 18, 3, 9, ink);
        c.rect(18, y + 21, 3, 3, ink);
    } else {
        c.rect(10, y + 45, 300, 1, rule);
    }

    // Installed games can have longer names than the two built-ins. Keep the
    // whole 63-byte title visible on two lines, splitting at a space if it fits.
    char name[65]{};
    std::memcpy(name, title, strnlen(title, 64));
    const std::size_t length = std::strlen(name);
    const char* second = goal;
    char first[line_chars + 1]{};
    if (length > line_chars) {
        std::size_t split = line_chars;
        while (split > length - line_chars && name[split] != ' ') --split;
        if (name[split] != ' ') split = line_chars;
        std::memcpy(first, name, split);
        second = name + split;
        if (*second == ' ') ++second;
    } else {
        std::memcpy(first, name, length);
    }
    draw_title(c, 28, y + (second ? 9 : 17), *first ? first : "Workshop game", ink);
    if (second) draw_title(c, 28, y + 26, second, selected ? navy : muted);
}

void draw_controls(Canvas& c, const Game& game, unsigned held_ms) {
    const bool patrol = game.card.kind == Kind::Patrol;
    const bool active = game.phase == Phase::Playing;
    c.rect(0, 208, 320, 32, navy);
    c.text(10, 211, active ? (patrol ? "A  FIRE" : "A  GAS") : "A  REPLAY", paper, 2);
    if (active) c.text(155, 211, patrol ? "B  SHIELD" : "B  BOOST", game.charge ? yellow : muted, 2);
    c.text(10, 227, "HOLD SELECT FOR GAMES", muted, 2);
    c.rect(195, 229, 113, 5, rule);
    c.rect(195, 229, int(113 * held_ms / return_hold_ms), 5, yellow);
    if (!active) {
        // The shared game artwork also runs on a touchscreen. Show the FACES
        // replay action in its results panel when this build is driving it.
        c.rect(25, 132, 270, 15, 0x0864);
        c.text(97, 134, "PRESS A TO REPLAY", yellow, 2);
    }
}

} // namespace

void Menu::set_entries(const SlotEntry* entries, std::size_t count) {
    if (count != count_ || entries != entries_) confirm_remove_ = false;
    entries_ = entries;
    count_ = entries ? count : 0;
    selected_ = std::min(selected_, builtins + count_ - 1);
}

void Menu::reset() {
    selected_ = 0;
    playing_ = false;
    release_inputs();
}

void Menu::release_inputs() {
    confirm_remove_ = false;
    blocked_ = 0xff;
    pending_ = 0;
    tick_credit_ = 0;
    hold_ms_ = 0;
}

MenuAction Menu::update(core2::Input in) {
    const bool neutral = in.held == 0;
    const uint8_t blocked = blocked_;
    blocked_ &= in.held;
    in.held &= ~blocked;
    in.pressed &= ~blocked;
    if (playing_) {
        if (in.held & core2::Select) {
            if (in.dt_ms >= return_hold_ms - hold_ms_) {
                playing_ = false;
                hold_ms_ = 0;
                blocked_ = in.held;
                return {-1, 330};
            }
            hold_ms_ += in.dt_ms;
        } else {
            hold_ms_ = 0;
        }
        // The event games advance in 30 Hz ticks. Preserve short press edges
        // between ticks. Limit catch-up after a slow frame or a detached pad.
        tick_credit_ += 30 * std::min(in.dt_ms, 100u);
        pending_ |= in.pressed;
        MenuAction action;
        while (tick_credit_ >= 1000) {
            tick_credit_ -= 1000;
            const unsigned tone = game_.update(in.held, pending_);
            if (tone) action.tone = tone;
            pending_ = 0;
        }
        return action;
    }

    const std::size_t total = builtins + count_;
    const std::size_t pages = (total + per_page - 1) / per_page;
    const std::size_t page = selected_ / per_page;
    const std::size_t before = selected_;
    if (confirm_remove_) {
        if (!confirm_armed_) {
            confirm_armed_ = neutral;
            return {};
        }
        if (in.pressed & (core2::B | core2::Select)) {
            confirm_remove_ = false;
            blocked_ = in.held;
        } else if (in.pressed == core2::A && in.held == core2::A) {
            confirm_remove_ = false;
            blocked_ = in.held;
            return {-1, 0, entries_[selected_ - builtins].slot};
        }
        return {};
    }
    if (in.pressed & core2::Up) selected_ = selected_ ? selected_ - 1 : total - 1;
    else if (in.pressed & core2::Down) selected_ = (selected_ + 1) % total;
    else if (in.pressed & (core2::Left | core2::Right)) {
        const auto next = in.pressed & core2::Left ? (page + pages - 1) % pages : (page + 1) % pages;
        selected_ = std::min(next * per_page + selected_ % per_page, total - 1);
    } else if (in.pressed == core2::B && selected_ >= builtins) {
        confirm_remove_ = true;
        confirm_armed_ = false;
        blocked_ = in.held;
    } else if (in.pressed & (core2::A | core2::Start)) {
        blocked_ = in.held;
        if (selected_ >= builtins) return {entries_[selected_ - builtins].slot, 0};
        game_.select(presets[selected_]);
        playing_ = true;
        tick_credit_ = 0;
        pending_ = 0;
        hold_ms_ = 0;
        return {-1, game_.update(core2::A, core2::A)};
    }
    return {-1, before == selected_ ? 0u : 420u};
}

void Menu::draw(Canvas& c) const {
    if (playing_) {
        game_.draw(c);
        draw_controls(c, game_, hold_ms_);
        return;
    }
    c.clear(navy);
    if (confirm_remove_) {
        c.text(12, 16, "Remove game?", paper, 4);
        draw_row(c, 76, entries_[selected_ - builtins].title, nullptr, true);
        c.text(12, 143, "Remove from this Core2?", paper, 2);
        c.text(12, 194, "B  KEEP GAME", muted, 2);
        c.text(169, 194, "A  REMOVE", yellow, 2);
        return;
    }
    c.text(12, 11, "Games", paper, 5);
    const std::size_t total = builtins + count_;
    const std::size_t page = selected_ / per_page;
    const std::size_t pages = (total + per_page - 1) / per_page;
    if (pages > 1) {
        char label[64];
        std::snprintf(label, sizeof(label), "PAGE %zu OF %zu", page + 1, pages);
        c.text(309 - int(std::strlen(label)) * 8, 22, label, muted, 2);
    }
    const std::size_t start = page * per_page;
    for (std::size_t i = start; i < std::min(total, start + per_page); ++i) {
        const bool builtin = i < builtins;
        draw_row(c, 46 + int(i - start) * 49,
                 builtin ? presets[i].title : entries_[i - builtins].title,
                 builtin ? goals[i] : nullptr, i == selected_);
    }
    c.rect(10, 200, 300, 1, rule);
    c.text(12, 208, "UP DOWN  CHOOSE", muted, 2);
    c.text(218, 208, "A  PLAY", yellow, 2);
    if (pages > 1) c.text(12, 225, "LEFT RIGHT  PAGE", muted, 2);
    if (selected_ >= builtins) c.text(218, 225, "B  REMOVE", muted, 2);
}

}
