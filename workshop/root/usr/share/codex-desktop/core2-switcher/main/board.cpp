#include "faces_pad.hpp"
#include "library.hpp"
#include "menu.hpp"
#include "esp_heap_caps.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include <cstdio>
#include <cstring>

namespace {
using namespace core2_switcher;
using core2::Canvas;
constexpr auto background = Canvas::rgb(14, 27, 40);
constexpr auto foreground = Canvas::rgb(247, 247, 231);
constexpr auto accent = Canvas::rgb(255, 210, 83);

void notice(Canvas& c, const char* title, const char* detail) {
    c.clear(background);
    c.text(12, 85, title, foreground, 3);
    c.text(12, 119, detail, accent, 2);
}

void present(Canvas& canvas) {
    M5.Display.pushImage(0, 0, core2::width, core2::height,
                         reinterpret_cast<lgfx::rgb565_t*>(canvas.pixels));
}
}

extern "C" void app_main() {
    auto config = M5.config();
    config.internal_mic = false;
    config.internal_imu = false;
    config.output_power = true;
    M5.begin(config);
    if (M5.getBoard() != m5::board_t::board_M5StackCore2) {
        M5.Display.println("This arcade needs an original M5Stack Core2.");
        return;
    }
    M5.Display.setRotation(1);
    M5.Display.setBrightness(125);
    auto* pixels = static_cast<uint16_t*>(heap_caps_malloc(
        core2::width * core2::height * sizeof(uint16_t), MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT));
    if (!pixels) {
        M5.Display.println("Game screen memory unavailable. Restart the Core2.");
        return;
    }
    Canvas canvas{pixels};
    core2_library::begin();
    Menu menu;
    menu.reset();
    static core2_library::Game games[core2_library::capacity]{};
    static SlotEntry entries[core2_library::capacity]{};
    size_t count = 0;
    int64_t last = esp_timer_get_time(), next_list = 0, error_until = 0;
    uint8_t previous = 0;
    bool resume = true;
    const char* feedback = "Game could not open";
    while (true) {
        const int64_t now = esp_timer_get_time();
        const auto elapsed = static_cast<unsigned>(std::clamp<int64_t>((now - last) / 1000, 1, 100));
        last = now;
        const auto usb = core2_library::status();
        uint8_t held = 0;
        if (usb.uploading) {
            notice(canvas, "Adding game", "Keep the USB cable connected");
            canvas.rect(12, 154, 296, 9, Canvas::rgb(54, 76, 83));
            if (usb.total) canvas.rect(12, 154, (296ULL * usb.received) / usb.total, 9, accent);
            // Leave the operator at the refreshed library when the transfer finishes.
            menu.reset();
            resume = true;
            next_list = 0;
        } else if (!read_faces(held)) {
            notice(canvas, "Connect the gamepad", "Seat the FACES base to play");
            menu.release_inputs();
            resume = true;
        } else if (now < error_until) {
            notice(canvas, feedback, "Returning to Games");
            resume = true;
        } else {
            if (now >= next_list) {
                static core2_library::Game current[core2_library::capacity]{};
                const size_t size = core2_library::list(current);
                bool changed = size != count;
                for (size_t i = 0; i < size; ++i) {
                    changed |= std::strcmp(current[i].id, games[i].id) != 0 ||
                               std::strcmp(current[i].title, games[i].title) != 0;
                    games[i] = current[i];
                    entries[i].slot = static_cast<int>(i);
                    std::snprintf(entries[i].title, sizeof(entries[i].title), "%s", games[i].title);
                }
                count = size;
                menu.set_entries(entries, count);
                // Show the new order before accepting A on a title that moved.
                if (changed && menu.at_home()) menu.release_inputs();
                next_list = now + 250000;
            }
            const uint8_t pressed = resume ? 0 : static_cast<uint8_t>(held & ~previous);
            resume = false;
            const MenuAction action = menu.update({held, pressed, elapsed});
            if (action.tone) M5.Speaker.tone(action.tone, 55);
            menu.draw(canvas);
            if (!usb.available && menu.at_home())
                canvas.text(12, 225, "USB LIBRARY UNAVAILABLE", accent, 2);
            if (action.remove_slot >= 0 && static_cast<size_t>(action.remove_slot) < count) {
                const auto result = core2_library::remove(games[action.remove_slot].id);
                feedback = result == core2_library::Removal::removed ? "Game removed" :
                           result == core2_library::Removal::busy ? "Core2 is busy" : "Could not remove game";
                error_until = now + 1200000;
                next_list = 0;
                menu.release_inputs();
            }
            if (action.slot >= 0 && static_cast<size_t>(action.slot) < count) {
                notice(canvas, "Opening game", games[action.slot].title);
                present(canvas);
                if (!core2_library::launch(games[action.slot].id)) {
                    menu.reset();
                    feedback = "Game could not open";
                    error_until = esp_timer_get_time() + 1700000;
                }
            }
        }
        previous = held;
        present(canvas);
        vTaskDelay(pdMS_TO_TICKS(10));
    }
}
