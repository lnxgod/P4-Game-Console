#include "library.hpp"

#include <cstdio>
#include <cstring>

#include "driver/uart.h"
#include "esp_image_format.h"
#include "esp_ota_ops.h"
#include "esp_system.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
#include "mbedtls/sha256.h"
#include "nvs.h"
#include "nvs_flash.h"

namespace core2_library {
namespace {
constexpr size_t slot_count = capacity + 1;
constexpr uart_port_t port = UART_NUM_0;
constexpr char partition_name[] = "c2library";
constexpr char catalog_key[] = "catalog_v1";
constexpr int64_t timeout_us = 30 * 1000 * 1000;

struct Entry {
    Game game;
    uint8_t slot;
};
struct Catalog {
    uint32_t count;
    Entry entries[capacity];
};
Catalog catalog{};
const esp_partition_t* slots[slot_count]{};
nvs_handle_t metadata;
SemaphoreHandle_t mutex;
bool uploading, starting_game, usb_ready;
uint32_t upload_received, upload_total;
bool metadata_fault;

// Only the UART task touches this staging state. The destination slot stays
// outside the saved catalog until the full app has passed verification.
struct Transfer {
    esp_ota_handle_t writer;
    Entry entry;
    uint32_t index;
    uint32_t offset;
    int64_t last_data;
    bool active;
} transfer{};

struct Lock {
    Lock() { xSemaphoreTake(mutex, portMAX_DELAY); }
    ~Lock() { xSemaphoreGive(mutex); }
};

bool valid_id(const char* s) {
    const size_t n = strnlen(s, sizeof(Game::id));
    if (!n || n >= sizeof(Game::id)) return false;
    for (size_t i = 0; i < n; ++i) {
        const char c = s[i];
        if (!((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') ||
              (c >= '0' && c <= '9') || c == '-' || c == '_' || c == '.')) return false;
    }
    return true;
}

bool valid_title(const char* title, size_t n) {
    if (!n || n > 31) return false;
    bool readable = false;
    for (size_t i = 0; i < n; ++i) {
        const char c = title[i];
        if ((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9')) readable = true;
        else if (c != ' ' && c != '.' && c != '_' && c != '-') return false;
    }
    return readable;
}

bool valid_catalog() {
    if (catalog.count > capacity) return false;
    for (unsigned i = 0; i < catalog.count; ++i) {
        const Entry& item = catalog.entries[i];
        const Game& game = item.game;
        if (item.slot >= slot_count || !game.size || game.size > slot_bytes ||
            !valid_id(game.id) || !valid_title(game.title, strnlen(game.title, sizeof(game.title)))) return false;
        for (unsigned j = 0; j < i; ++j) {
            const Entry& previous = catalog.entries[j];
            if (previous.slot == item.slot || !strcmp(previous.game.id, game.id)) return false;
        }
    }
    return true;
}

unsigned find_id(const char* id) {
    for (unsigned i = 0; i < catalog.count; ++i)
        if (!strcmp(catalog.entries[i].game.id, id)) return i;
    return catalog.count;
}

bool parse_number(const char* s, uint32_t& out) {
    out = 0;
    if (!*s) return false;
    for (; *s; ++s) {
        if (*s < '0' || *s > '9') return false;
        const unsigned digit = *s - '0';
        if (out > (UINT32_MAX - digit) / 10) return false;
        out = out * 10 + digit;
    }
    return true;
}

int nibble(char c) {
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}

size_t unhex(const char* s, uint8_t* out, size_t limit) {
    const size_t n = strlen(s);
    if ((n & 1) || n / 2 > limit) return 0;
    for (size_t i = 0; i < n / 2; ++i) {
        const int high = nibble(s[2*i]), low = nibble(s[2*i+1]);
        if (high < 0 || low < 0) return 0;
        out[i] = static_cast<uint8_t>((high << 4) | low);
    }
    return n / 2;
}

void hex(const uint8_t* bytes, size_t n, char* out) {
    constexpr char digits[] = "0123456789abcdef";
    for (size_t i = 0; i < n; ++i) {
        *out++ = digits[bytes[i] >> 4];
        *out++ = digits[bytes[i] & 15];
    }
    *out = 0;
}

void reply(const char* message) {
    char line[288];
    const int n = snprintf(line, sizeof(line), "C2SW %s\n", message);
    if (n > 0 && static_cast<size_t>(n) < sizeof(line)) uart_write_bytes(port, line, n);
}

// Hash the bytes read back from the SPI flash, including any bytes outside the
// ELF segments. The IDF OTA validator separately checks the ESP32 image.
bool matches_flash(const Entry& entry) {
    mbedtls_sha256_context ctx;
    mbedtls_sha256_init(&ctx);
    int result = mbedtls_sha256_starts(&ctx, 0);
    uint8_t buffer[1024], digest[32];
    for (uint32_t offset = 0; !result && offset < entry.game.size;) {
        size_t n = entry.game.size - offset;
        if (n > sizeof(buffer)) n = sizeof(buffer);
        if (esp_partition_read(slots[entry.slot], offset, buffer, n) != ESP_OK) { result = -1; break; }
        result = mbedtls_sha256_update(&ctx, buffer, n);
        offset += n;
    }
    if (!result) result = mbedtls_sha256_finish(&ctx, digest);
    mbedtls_sha256_free(&ctx);
    return !result && memcmp(digest, entry.game.sha256, sizeof(digest)) == 0;
}

bool compatible(const esp_partition_t* part) {
    esp_app_desc_t desc{};
    return esp_ota_get_partition_description(part, &desc) == ESP_OK &&
           !strncmp(desc.project_name, "core2_switcher_game", sizeof(desc.project_name)) &&
           !strncmp(desc.version, "c2sw-v1", sizeof(desc.version));
}

void stop_transfer() {
    if (transfer.writer) esp_ota_abort(transfer.writer);
    transfer = {};
    Lock guard;
    uploading = false;
    upload_received = upload_total = 0;
}

void begin_upload(char* const args[]) {
    stop_transfer();
    Game game{};
    const size_t title_len = unhex(args[5], reinterpret_cast<uint8_t*>(game.title), sizeof(game.title)-1);
    if (!valid_id(args[2]) || !parse_number(args[3], game.size) || !game.size || game.size > slot_bytes ||
        unhex(args[4], game.sha256, sizeof(game.sha256)) != sizeof(game.sha256) ||
        !valid_title(game.title, title_len)) { reply("ERROR manifest"); return; }
    strcpy(game.id, args[2]);
    {
        Lock guard;
        if (starting_game) { reply("ERROR busy"); return; }
        if (metadata_fault) { reply("ERROR metadata"); return; }
        transfer.index = find_id(game.id);
        if (transfer.index == capacity) { reply("ERROR library-full"); return; }
        // The existing index is authoritative, even during replacement. After a
        // power failure the abandoned slot will be reused by the next upload.
        bool occupied[slot_count]{};
        for (unsigned i = 0; i < catalog.count; ++i) occupied[catalog.entries[i].slot] = true;
        uint8_t slot = 0;
        while (occupied[slot]) ++slot;
        transfer.entry = {game, slot};
        uploading = true;
        upload_total = game.size;
    }
    if (transfer.index < catalog.count) {
        const Entry& previous = catalog.entries[transfer.index];
        if (previous.game.size == game.size && !strcmp(previous.game.title, game.title) &&
            !memcmp(previous.game.sha256, game.sha256, sizeof(game.sha256)) && matches_flash(previous)) {
            stop_transfer(); reply("OK EXISTS"); return;
        }
    }
    if (esp_ota_begin(slots[transfer.entry.slot], OTA_WITH_SEQUENTIAL_WRITES, &transfer.writer) != ESP_OK) {
        stop_transfer(); reply("ERROR ota-begin"); return;
    }
    transfer.active = true;
    transfer.last_data = esp_timer_get_time();
    reply("OK BEGIN");
}

void data(const char* offset_str, const char* block) {
    uint32_t offset = 0;
    uint8_t bytes[512];
    size_t n = unhex(block, bytes, sizeof(bytes));
    if (!transfer.active) { reply("ERROR no-transfer"); return; }
    if (!n || !parse_number(offset_str, offset) || offset != transfer.offset ||
        n > transfer.entry.game.size - transfer.offset) { reply("ERROR chunk"); return; }
    if (esp_ota_write(transfer.writer, bytes, n) != ESP_OK) {
        stop_transfer(); reply("ERROR ota-write"); return;
    }
    transfer.offset += n;
    transfer.last_data = esp_timer_get_time();
    {
        Lock guard;
        upload_received = transfer.offset;
    }
    char ack[32];
    snprintf(ack, sizeof(ack), "OK DATA %lu", static_cast<unsigned long>(transfer.offset));
    reply(ack);
}

// Call under the library lock. If NVS reports an uncertain outcome, only a
// reboot and re-read may decide which slots are available for later writes.
bool save_catalog(const Catalog& next) {
    if (metadata_fault) return false;
    if (nvs_set_blob(metadata, catalog_key, &next, sizeof(next)) != ESP_OK || nvs_commit(metadata) != ESP_OK) {
        metadata_fault = true;
        return false;
    }
    catalog = next;
    return true;
}

void finish() {
    if (!transfer.active) { reply("ERROR no-transfer"); return; }
    if (transfer.offset != transfer.entry.game.size) { reply("ERROR incomplete"); return; }
    const esp_err_t verified = esp_ota_end(transfer.writer);
    transfer.writer = 0;  // esp_ota_end consumes the handle on every path.
    const auto* slot = slots[transfer.entry.slot];
    const esp_partition_pos_t image_region{slot->address, transfer.entry.game.size};
    esp_image_metadata_t image{};
    if (verified != ESP_OK || esp_image_get_metadata(&image_region, &image) != ESP_OK ||
        image.image_len != transfer.entry.game.size || !matches_flash(transfer.entry)) {
        stop_transfer(); reply("ERROR integrity"); return;
    }
    if (!compatible(slot)) { stop_transfer(); reply("ERROR incompatible"); return; }
    bool saved = false;
    {
        Lock guard;
        Catalog next = catalog;
        next.entries[transfer.index] = transfer.entry;
        if (transfer.index == next.count) ++next.count;
        saved = save_catalog(next);
    }
    stop_transfer();
    reply(saved ? "OK SAVED" : "ERROR metadata");
}

void remove_game(const char* id) {
    switch (remove(id)) {
    case Removal::removed: reply("OK REMOVED"); break;
    case Removal::busy: reply("ERROR busy"); break;
    case Removal::invalid: reply("ERROR manifest"); break;
    case Removal::failed: reply("ERROR metadata"); break;
    }
}

void send_list() {
    Game games[capacity];
    const size_t count = list(games);
    for (size_t i = 0; i < count; ++i) {
        char digest[65], title[127], message[256];
        hex(games[i].sha256, 32, digest);
        hex(reinterpret_cast<const uint8_t*>(games[i].title), strlen(games[i].title), title);
        snprintf(message, sizeof(message), "GAME %s %s %s", games[i].id, digest, title);
        reply(message);
    }
    reply("OK LIST");
}

void command(char* line) {
    char* args[7], *context = nullptr;
    size_t n = 0;
    for (char* token = strtok_r(line, " ", &context); token && n < 7; token = strtok_r(nullptr, " ", &context))
        args[n++] = token;
    if (n < 2 || strcmp(args[0], "C2SW")) return;
    if (n == 2 && !strcmp(args[1], "HELLO")) {
        char message[48];
        snprintf(message, sizeof(message), "READY 1 %zu %zu", capacity, slot_bytes);
        reply(message);
    }
    else if (n == 2 && !strcmp(args[1], "LIST")) send_list();
    else if (n == 6 && !strcmp(args[1], "BEGIN")) begin_upload(args);
    else if (n == 4 && !strcmp(args[1], "DATA")) data(args[2], args[3]);
    else if (n == 2 && !strcmp(args[1], "END")) finish();
    else if (n == 3 && !strcmp(args[1], "REMOVE")) remove_game(args[2]);
    else if (n == 2 && !strcmp(args[1], "ABORT")) { stop_transfer(); reply("OK ABORT"); }
    else reply("ERROR command");
}

void receiver(void*) {
    char line[1100];
    size_t used = 0;
    bool discard = false;
    for (;;) {
        uint8_t chunk[128];
        int count = uart_read_bytes(port, chunk, 1, pdMS_TO_TICKS(20));
        if (count == 1) {
            // Drain queued bytes immediately; waiting for a full read here adds
            // an entire timeout before acknowledging every short final block.
            const int more = uart_read_bytes(port, chunk + 1, sizeof(chunk) - 1, 0);
            if (more > 0) count += more;
        }
        for (int i = 0; i < count; ++i) {
            const uint8_t c = chunk[i];
            if (c == '\n') {
                if (discard) reply("ERROR line");
                else { line[used] = 0; command(line); }
                used = 0; discard = false;
            } else if (c != '\r') {
                if (used + 1 >= sizeof(line) || c < 32 || c > 126) discard = true;
                else if (!discard) line[used++] = static_cast<char>(c);
            }
        }
        if (transfer.active && esp_timer_get_time() - transfer.last_data >= timeout_us) {
            stop_transfer();
            used = 0; discard = false;
            reply("ERROR timeout");
        }
    }
}
}

bool begin() {
    const auto* running = esp_ota_get_running_partition();
    if (!running || running->subtype != ESP_PARTITION_SUBTYPE_APP_FACTORY || mutex) return false;
    for (size_t i = 0; i < slot_count; ++i) {
        auto subtype = static_cast<esp_partition_subtype_t>(ESP_PARTITION_SUBTYPE_APP_OTA_MIN + i);
        slots[i] = esp_partition_find_first(ESP_PARTITION_TYPE_APP, subtype, nullptr);
        if (!slots[i] || slots[i]->size != slot_bytes) return false;
    }
    if (nvs_flash_init_partition(partition_name) != ESP_OK ||
        nvs_open_from_partition(partition_name, "library", NVS_READWRITE, &metadata) != ESP_OK) return false;
    size_t size = sizeof(catalog);
    esp_err_t loaded = nvs_get_blob(metadata, catalog_key, &catalog, &size);
    if (loaded != ESP_ERR_NVS_NOT_FOUND && (loaded != ESP_OK || size != sizeof(catalog) || !valid_catalog())) return false;
    // Installed games also work when the UART cannot be initialized.
    mutex = xSemaphoreCreateMutex();
    if (!mutex) return false;
    uart_config_t config{};
    config.baud_rate = 460800;
    config.data_bits = UART_DATA_8_BITS;
    config.parity = UART_PARITY_DISABLE;
    config.stop_bits = UART_STOP_BITS_1;
    config.flow_ctrl = UART_HW_FLOWCTRL_DISABLE;
    config.source_clk = UART_SCLK_DEFAULT;
    if (uart_param_config(port, &config) != ESP_OK || uart_set_pin(port, 1, 3, UART_PIN_NO_CHANGE, UART_PIN_NO_CHANGE) != ESP_OK ||
        (!uart_is_driver_installed(port) && uart_driver_install(port, 4096, 0, 0, nullptr, 0) != ESP_OK)) return false;
    usb_ready = xTaskCreate(receiver, "c2_usb", 10240, nullptr, 4, nullptr) == pdPASS;
    return usb_ready;
}

size_t list(Game (&out)[capacity]) {
    if (!mutex) return 0;
    Lock guard;
    for (unsigned i = 0; i < catalog.count; ++i) out[i] = catalog.entries[i].game;
    return catalog.count;
}

bool busy() {
    if (!mutex) return false;
    Lock guard;
    return uploading || starting_game;
}

Status status() {
    if (!mutex) return {};
    Lock guard;
    return {usb_ready && !metadata_fault, uploading, upload_received, upload_total};
}

Removal remove(const char* id) {
    if (!id || !valid_id(id)) return Removal::invalid;
    if (!mutex) return Removal::failed;
    Lock guard;
    if (uploading || starting_game) return Removal::busy;
    if (metadata_fault) return Removal::failed;
    const unsigned index = find_id(id);
    if (index == catalog.count) return Removal::removed; // Idempotent USB retry.
    Catalog next = catalog;
    for (unsigned i = index + 1; i < next.count; ++i) next.entries[i-1] = next.entries[i];
    next.entries[--next.count] = {};
    return save_catalog(next) ? Removal::removed : Removal::failed;
}

bool launch(const char* id) {
    if (!mutex || !id) return false;
    Entry entry{};
    {
        Lock guard;
        const unsigned i = find_id(id);
        if (uploading || starting_game || i == catalog.count) return false;
        starting_game = true;
        entry = catalog.entries[i];
    }
    if (matches_flash(entry) && compatible(slots[entry.slot]) &&
        esp_ota_set_boot_partition(slots[entry.slot]) == ESP_OK) esp_restart();
    Lock guard;
    starting_game = false;
    return false;
}
}
