// Host-only checks of the shipped game loop. No IDF, USB or real screen required.
#include <atomic>
#include <cassert>
#include <condition_variable>
#include <cstdlib>
#include <mutex>
#include <string>
#include <thread>
#include "core2_game.hpp"

constexpr int ESP_OK = 0, ESP_PARTITION_TYPE_APP = 0, ESP_PARTITION_SUBTYPE_APP_FACTORY = 0;
constexpr int MALLOC_CAP_SPIRAM = 1, MALLOC_CAP_8BIT = 2, CONFIG_ESP_MAIN_TASK_STACK_SIZE = 8192;
constexpr int configTICK_RATE_HZ = 1000, tskIDLE_PRIORITY = 0, portMAX_DELAY = -1, pdPASS = 1;
using TickType_t = unsigned;
constexpr unsigned pdMS_TO_TICKS(unsigned n) { return n; }
const auto main_id = std::this_thread::get_id();
bool on_main() { return std::this_thread::get_id() == main_id; }
std::atomic<int64_t> now_us{1000};
int64_t esp_timer_get_time() { return now_us.load(); }
std::string mode;
int allocations, semaphores, writes, hints, taps, armed, reads;
std::atomic<int> updated{0}, drawing{0};
bool parallel;
struct Partition { int subtype; } running{1}, factory{0};
const Partition* esp_ota_get_running_partition() { return &running; }
const Partition* esp_partition_find_first(int, int, const char*) { return &factory; }
int esp_ota_set_boot_partition(const Partition* p) { assert(p == &factory); ++armed; return ESP_OK; }
void* heap_caps_calloc(size_t count, size_t size, unsigned caps) {
    assert(count == 320 * 240 && size == 2 && (caps & MALLOC_CAP_SPIRAM));
    if (allocations && mode == "low-memory") return nullptr;
    ++allocations;
    return std::calloc(count, size);
}
void heap_caps_free(void* p) { assert(p); --allocations; std::free(p); }

struct Semaphore {
    std::mutex mutex;
    std::condition_variable ready;
    bool set = false;
};
using SemaphoreHandle_t = Semaphore*;
[[maybe_unused]] Semaphore* xSemaphoreCreateBinary() {
    if (semaphores && mode == "semaphore-failure") return nullptr;
    ++semaphores;
    return new Semaphore();
}
void vSemaphoreDelete(Semaphore* sem) { --semaphores; delete sem; }
void xSemaphoreGive(Semaphore* sem) {
    std::lock_guard<std::mutex> lock(sem->mutex);
    assert(!sem->set);
    sem->set = true;
    sem->ready.notify_one();
}
void xSemaphoreTake(Semaphore* sem, int) {
    std::unique_lock<std::mutex> lock(sem->mutex);
    sem->ready.wait(lock, [sem]() { return sem->set; });
    sem->set = false;
}
int xPortGetCoreID() { return on_main() ? 0 : 1; }
int xTaskCreatePinnedToCore(void (*fn)(void*), const char*, int stack, void* arg, int priority, void*, int cpu) {
    assert(cpu == 1 && priority == tskIDLE_PRIORITY + 1 && stack == CONFIG_ESP_MAIN_TASK_STACK_SIZE);
    if (mode == "task-failure") return 0;
    std::thread(fn, arg).detach();
    return pdPASS;
}
void vTaskDelay(unsigned ticks) {
    if (!on_main()) return;
    if (mode == "overrun") assert(ticks == 1);
    else assert(ticks == 23);  // 33 ms budget minus 10 ms of simulated transfer
    now_us += ticks * 1000;
}

[[noreturn]] void finish(bool restart) {
    assert(on_main() && restart == (mode != "factory"));
    assert(armed == int(restart) && taps == (restart ? 1 : 2));
    assert(restart ? (hints && now_us >= 800000 + 1000 + 6 * 33000) : !hints);
    assert(writes >= 24 && updated == writes);
    assert(allocations == (parallel ? 2 : 1) && semaphores == (parallel ? 2 : 0));
    std::_Exit(0); // A real device would restart here. The worker is blocked on its next request.
}
void esp_restart() { finish(true); }

namespace m5 { enum class board_t { board_M5StackCore2 }; }
namespace lgfx { using rgb565_t = uint16_t; }
constexpr int TFT_WHITE = 1, TFT_BLACK = 0;
struct Device {
    struct Config { bool internal_mic, internal_imu, output_power; };
    Config config() { return {}; }
    void begin(Config) {}
    void update() { assert(on_main()); if (mode == "factory" && writes == 40) finish(false); }
    m5::board_t getBoard() { return m5::board_t::board_M5StackCore2; }
    struct {
        bool start(int, bool, int) { assert(on_main()); return true; }
        bool read(uint8_t* raw, int, bool) {
            ++reads;
            *raw = 0xff;
            if (reads == 3 || reads >= 7) *raw &= ~0x40; // physical Select
            return true;
        }
        bool stop() { return true; }
    } In_I2C;
    struct {
        void setRotation(int) {}
        void setBrightness(int) {}
        void setTextSize(int) {}
        void setTextColor(int,int) {}
        void setCursor(int,int) {}
        void fillScreen(int) {}
        void println(const char*) { assert(false); }
        void print(const char*) { ++hints; }
        void pushImage(int x, int y, int w, int h, uint16_t* pixels) {
            assert(on_main() && x == 0 && y == 0 && w == 320 && h == 240);
            // Force real overlap and inspect both ends of the front buffer after the back was filled.
            if (parallel) while (drawing <= writes) std::this_thread::yield();
            const int frame = parallel ? writes : writes + 1;
            assert(pixels[0] == frame && pixels[w*h-1] == frame);
            ++writes;
            now_us += mode == "overrun" ? 45000 : 10000;
        }
    } Display;
    struct { void tone(unsigned, int) { assert(on_main()); } } Speaker;
    struct TouchStub {
        TouchStub& getDetail() { return *this; }
        bool wasPressed() { return false; }
    } Touch;
} M5;
void game_reset() { assert(on_main()); }
unsigned game_update(core2::Input input) {
    assert(on_main() != parallel && input.dt_ms <= 100);
    ++updated;
    if (input.pressed & core2::Select) {
        assert(updated == (mode == "factory" ? (taps ? 7 : 3) : 4));
        ++taps;
    }
    return 440;
}
void game_draw(core2::Canvas& canvas) {
    canvas.clear(updated);
    drawing = updated.load();
}

#define app_main core2_slot_main
#include "board.cpp"
#undef app_main
extern "C" void app_main();
int main(int argc, char** argv) {
    assert(argc == 2);
    mode = argv[1];
    if (mode == "factory") running.subtype = 0;
    parallel = configNUMBER_OF_CORES == 2 && (mode == "factory" || mode == "slot" || mode == "overrun");
    app_main();
    return 1;
}
