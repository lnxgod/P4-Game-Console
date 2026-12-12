#include <M5Unified.h>
#include "core2_game.hpp"
#include "faces_pad.hpp"
#include "esp_heap_caps.h"
#include "esp_ota_ops.h"
#include "esp_system.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
#ifdef CORE2_RUNTIME_PROFILE
#include "esp_log.h"
#endif

namespace {
constexpr int64_t menu_hold_us = 800000;
constexpr int64_t frame_budget_us = 1000000 / 30;

void message(const char* first, const char* second) {
    M5.Display.fillScreen(TFT_BLACK);
    M5.Display.setCursor(8, 72);
    M5.Display.println(first);
    M5.Display.setCursor(8, 104);
    M5.Display.println(second);
}

// Both IDF idle tasks feed the watchdog. Even sustained overruns must let
// them run. During normal pacing the main task already sleeps each frame.
void pace(int64_t deadline, int64_t& last_sleep) {
    const int64_t now = esp_timer_get_time();
    const int64_t ticks = (deadline - now) * configTICK_RATE_HZ / 1000000;
    if (ticks > 0 || now - last_sleep >= 250000) {
        vTaskDelay(ticks > 0 ? static_cast<TickType_t>(ticks) : 1);
        last_sleep = now;
    }
}

uint16_t* framebuffer() {
    return static_cast<uint16_t*>(heap_caps_calloc(
        core2::width * core2::height, sizeof(uint16_t), MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT));
}

struct Frame {
    uint16_t* pixels;
    unsigned tone = 0;

    void render(core2::Input input) {
        tone = game_update(input);
        core2::Canvas canvas{pixels};
        game_draw(canvas);
    }

    void show() const {
        if (tone) M5.Speaker.tone(tone, 65);
        // Synchronous RGB565 transfer. All 320 x 240 pixels are game pixels.
        M5.Display.pushImage(0, 0, core2::width, core2::height,
                             reinterpret_cast<lgfx::rgb565_t*>(pixels));
    }
};

// One outstanding frame at most. Only the worker touches game state after
// startup. The main task alone owns M5, the display, the speaker and the pad.
struct Renderer {
    Frame back{};
    core2::Input input{};
    SemaphoreHandle_t requested = nullptr;
    SemaphoreHandle_t finished = nullptr;

    static void worker(void* data) {
        auto& self = *static_cast<Renderer*>(data);
        int64_t last_sleep = esp_timer_get_time();
        for (;;) {
            xSemaphoreTake(self.requested, portMAX_DELAY);
            self.back.render(self.input);
            xSemaphoreGive(self.finished);
            pace(0, last_sleep);
        }
    }

    bool start() {
#if configNUMBER_OF_CORES > 1
        back.pixels = framebuffer();
        if (!back.pixels) return false;
        requested = xSemaphoreCreateBinary();
        finished = xSemaphoreCreateBinary();
        if (requested && finished && xTaskCreatePinnedToCore(
                worker, "game-render", CONFIG_ESP_MAIN_TASK_STACK_SIZE, this,
                tskIDLE_PRIORITY + 1, nullptr, 1 - xPortGetCoreID()) == pdPASS) {
            return true;
        }
        if (requested) vSemaphoreDelete(requested);
        if (finished) vSemaphoreDelete(finished);
        heap_caps_free(back.pixels);
#endif
        return false;
    }

    void step(Frame& front, core2::Input next) {
        input = next;
        xSemaphoreGive(requested);
        front.show();
        // Either slow side applies backpressure. Never give a buffer to the
        // worker while the display is still reading it.
        xSemaphoreTake(finished, portMAX_DELAY);
        std::swap(front, back);
    }
};
} // namespace

extern "C" void app_main() {
    const auto* running = esp_ota_get_running_partition();
    const bool in_menu_slot = running && running->subtype != ESP_PARTITION_SUBTYPE_APP_FACTORY;
    // On a standalone factory image Select belongs to the game. Only a
    // library game needs to arm the return to the factory launcher.
    bool boot_ready = running != nullptr;
    if (in_menu_slot) {
        const auto* factory = esp_partition_find_first(ESP_PARTITION_TYPE_APP,
                                                        ESP_PARTITION_SUBTYPE_APP_FACTORY, nullptr);
        boot_ready = factory && esp_ota_set_boot_partition(factory) == ESP_OK;
    }
    auto config = M5.config();
    config.internal_mic = false;
    config.internal_imu = false;
    config.output_power = true;
    M5.begin(config);
    M5.Display.setRotation(1);
    M5.Display.setBrightness(125);
    M5.Display.setTextColor(TFT_WHITE, TFT_BLACK);
    M5.Display.setTextSize(2);
    if (!boot_ready) {
        message("Menu unavailable", "Check launcher install");
        return;
    }
    if (M5.getBoard() != m5::board_t::board_M5StackCore2) {
        message("Core2 required", "Reset for menu");
        return;
    }
    Frame front{framebuffer()};
    if (!front.pixels) {
        message("Game memory unavailable", "Reset for menu");
        return;
    }
    game_reset();
    Renderer renderer;
    const bool parallel = renderer.start();
    if (parallel) {
        // Prime the first display while the worker is blocked on requested.
        core2::Canvas canvas{front.pixels};
        game_draw(canvas);
    }
    bool missing = false;
    bool fresh_input = in_menu_slot;
    uint8_t previous = 0;
    int64_t last = esp_timer_get_time();
    int64_t last_sleep = last;
    int64_t select_down = 0;
#ifdef CORE2_RUNTIME_PROFILE
    int64_t window = last;
    unsigned frames = 0, slowest_ms = 0;
#endif
    for (;;) {
        const int64_t now = esp_timer_get_time();
        M5.update();
        uint8_t held = 0;
        if (!core2_switcher::read_faces(held)) {
            if (!missing) message("Attach FACES gamepad", in_menu_slot ? "Tap screen for menu" : "");
            missing = true;
            fresh_input = true;
            select_down = 0;
            if (in_menu_slot && M5.Touch.getDetail().wasPressed()) esp_restart();
            vTaskDelay(pdMS_TO_TICKS(25));
            last = esp_timer_get_time();
            continue;
        }
        missing = false;
        if (in_menu_slot) {
            // Deliver a short Select on release. A long press goes to Games.
            if (held & core2::Select) {
                if (select_down == 0) select_down = now;
                if (now - select_down >= menu_hold_us) esp_restart();
                held &= ~core2::Select;
            } else if (select_down != 0) {
                held |= core2::Select;
                select_down = 0;
            }
        }
        const uint8_t pressed = fresh_input ? 0 : held & ~previous;
        fresh_input = false;
        previous = held;
        const unsigned elapsed = std::clamp<int64_t>((now - last) / 1000, 1, 100);
        last = now;
        const core2::Input next{held, pressed, elapsed};
        if (parallel) renderer.step(front, next);
        else {
            front.render(next);
            front.show();
        }
        if (select_down && now - select_down >= 250000) {
            M5.Display.setCursor(40, 224);
            M5.Display.print("Hold SELECT for menu");
        }
#ifdef CORE2_RUNTIME_PROFILE
        const int64_t end = esp_timer_get_time();
        ++frames;
        slowest_ms = std::max(slowest_ms, static_cast<unsigned>((end - now) / 1000));
        if (end - window >= 5000000) {
            ESP_LOGI("core2", "parallel=%d fps_x10=%u max_work_ms=%u", parallel,
                     static_cast<unsigned>(frames * 10000000LL / (end - window)), slowest_ms);
            window = end;
            frames = slowest_ms = 0;
        }
#endif
        pace(now + frame_budget_us, last_sleep);
    }
}
