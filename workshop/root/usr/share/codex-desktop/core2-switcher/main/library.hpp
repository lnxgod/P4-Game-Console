#pragma once

#include <cstddef>
#include <cstdint>

namespace core2_library {
constexpr size_t capacity = 12;
constexpr size_t slot_bytes = 0x110000;

struct Game {
    char id[49];
    char title[64];
    uint32_t size;
    uint8_t sha256[32];
};

struct Status {
    bool available;
    bool uploading;
    uint32_t received;
    uint32_t total;
};

// Call once from the factory launcher. USB uploads run on a separate task.
bool begin();
size_t list(Game (&out)[capacity]);
bool busy();
Status status();
// On success the board restarts. A busy receiver or invalid image returns false.
bool launch(const char* id);
enum class Removal { removed, busy, invalid, failed };
Removal remove(const char* id);
}
