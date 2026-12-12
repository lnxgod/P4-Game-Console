#pragma once
#include "sprite.h"
#include <stddef.h>
#include <stdint.h>

namespace froze {

// Keep one instance per persistent backing store. On Core2 allocate the backing
// store in PSRAM once. Capacity is in RGB565 pixels. The arrays are immutable,
// with byte pairs {repeat count, palette index} packed across row boundaries.
class Panorama {
public:
    static constexpr int width = 640, height = 240, pixels = width * height;

    void invalidate() { cache_ = nullptr; }

    template<size_t N, size_t P>
    bool load(uint16_t* dest, size_t capacity, const uint8_t (&runs)[N],
              const uint16_t (&palette)[P]) {
        return load(dest, capacity, runs, N, palette, P);
    }

    // Call invalidate() before reusing or freeing the store or source arrays.
    // The store and both sources must be disjoint. Validate before writing so a
    // broken asset cannot overwrite an existing panorama or overflow the store.
    bool load(uint16_t* dest, size_t capacity, const uint8_t* runs, size_t bytes,
              const uint16_t* palette, size_t colors) {
        if (!dest || capacity < pixels || !runs || !palette || !colors ||
            colors > 256 || (bytes & 1) || bytes > pixels * 2) return false;
        if (dest == cache_ && runs == runs_ && bytes == bytes_ &&
            palette == palette_ && colors == colors_) return true;

        unsigned total = 0;
        for (size_t i = 0; i < bytes; i += 2) {
            if (!runs[i] || runs[i + 1] >= colors) return false;
            total += runs[i];
        }
        if (total != pixels) return false;

        auto* out = dest;
        for (size_t i = 0; i < bytes; i += 2) {
            const uint16_t color = palette[runs[i + 1]];
            for (unsigned count = runs[i]; count; --count) *out++ = color;
        }
        cache_ = dest;
        runs_ = runs;
        palette_ = palette;
        colors_ = colors;
        bytes_ = bytes;
        return true;
    }

private:
    friend class Surface;
    const uint16_t* cache_ = nullptr;
    const uint8_t* runs_ = nullptr;
    const uint16_t* palette_ = nullptr;
    size_t bytes_ = 0, colors_ = 0;
};

// A non-owning strip or full frame. All positions are screen coordinates.
// Supply 320 * rows native-endian uint16_t pixels aligned to at least 2 bytes.
// Keep the strip separate from assets and the panorama. Invalid strips do nothing.
class Surface {
public:
    using Color = uint16_t;
    static constexpr int width = 320, height = 240;

    Surface(Color* pixels, int top, int rows) : pixels_(pixels) {
        if (pixels && unsigned(top) < height && rows > 0 && rows <= height - top) {
            top_ = top;
            bottom_ = top + rows;
        }
    }

    static constexpr Color rgb(uint32_t rgb888) {
        return Color(((rgb888 >> 8) & 0xf800) | ((rgb888 >> 5) & 0x07e0) |
                     ((rgb888 >> 3) & 0x001f));
    }

    void pixel(int x, int y, Color color) {
        if (unsigned(x) < width && y >= top_ && y < bottom_) row(y)[x] = color;
    }

    void fill(int x, int y, int w, int h, Color color) {
        if (w <= 0 || h <= 0) return;
        const int right = clippedEnd(x, w, width);
        const int bottom = clippedEnd(y, h, bottom_);
        x = maxOf(0, x);
        if (x >= right) return;
        for (int j = maxOf(y, top_); j < bottom; ++j) {
            Color* dst = row(j);
            for (int i = x; i < right; ++i) dst[i] = color;
        }
    }

    void roundBox(int x, int y, int w, int h, int radius, Color color) {
        if (x >= width || w <= 0 || h <= 0) return;
        radius = minOf(radius, minOf(w, h) / 2);
        const int bottom = clippedEnd(y, h, bottom_);
        for (int j = maxOf(y, top_); j < bottom; ++j) {
            const int edge = minOf(j - y, h - 1 - (j - y));
            const int cut = edge >= radius ? 0 : edge ? maxOf(1, radius - edge - 1) : radius;
            fill(x + cut, j, w - 2 * cut, 1, color);
        }
    }

    // Each row has (start << 8 | length) followed by length opaque pixels
    // for each run, then a zero word. Generated sprites have no byte count.
    // For data from other sources, validate once before drawing.
    static bool validSprite(const Sprite& s, size_t words) {
        if (!s.data || unsigned(s.w) > 65535 || unsigned(s.h) > 65535 ||
            !s.w || !s.h) return false;
        size_t i = 0;
        for (int y = 0; y < s.h; ++y) {
            int end = 0;
            while (true) {
                if (i >= words) return false;
                const int header = s.data[i++];
                if (!header) break;
                const int start = header >> 8, count = header & 255;
                if (!count || start < end || start + count > s.w || size_t(count) > words - i)
                    return false;
                end = start + count;
                i += count;
            }
        }
        return i == words;
    }

    // size is the requested width. Zero preserves native dimensions.
    // Native-size runs go straight to the panel, flipped runs copy in reverse.
    // Scaled runs use the demo's 16.16 boundaries with no per-pixel division.
    void image(const Sprite& s, int x, int y, bool flip = false, int size = 0) {
        const int w = size ? size : s.w;
        if (!pixels_ || top_ == bottom_ || x >= width || y >= bottom_ || !s.data ||
            s.w < 1 || s.w > 65535 || s.h < 1 || s.h > 65535 ||
            w < 1 || w > 65535 || x <= -w) return;
        const auto* data = s.data;
        if (w == s.w) {
            if (y <= top_ - s.h) return;
            const int bottom = minOf(bottom_, y + s.h);
            for (int j = y; j < bottom; ++j) {
                while (*data) {
                    const unsigned tag = *data++;
                    const int u = tag >> 8, n = tag & 255;
                    if (j >= top_) {
                        const int left = x + (flip ? w - u - n : u);
                        const int first = maxOf(0, -left), end = minOf(n, width - left);
                        if (end > first) {
                            auto* dst = row(j) + (left + first);
                            if (flip) {
                                for (int i = first; i < end; ++i) *dst++ = data[n - 1 - i];
                            } else {
                                __builtin_memcpy(dst, data + first, (end - first) * sizeof(Color));
                            }
                        }
                    }
                    data += n;
                }
                ++data;
            }
            return;
        }

        const uint32_t step = ((uint32_t(w) << 16) + s.w - 1) / s.w;
        if (uint64_t(step) * s.h > UINT32_MAX || y <= top_ - scaled(s.h, step)) return;
        for (int j = 0; j < s.h; ++j) {
            const int y0 = maxOf(top_, y + scaled(j, step));
            const int y1 = minOf(bottom_, y + scaled(j + 1, step));
            if (y0 >= bottom_) return;
            while (*data) {
                const unsigned tag = *data++;
                const int u = tag >> 8, n = tag & 255;
                if (y1 > y0) {
                    for (int i = 0; i < n; ++i) {
                        const int a = flip ? s.w - 1 - u - i : u + i;
                        const int x0 = maxOf(0, x + scaled(a, step));
                        const int x1 = minOf(width, x + scaled(a + 1, step));
                        for (int line = y0; line < y1; ++line) {
                            Color* dst = row(line);
                            for (int k = x0; k < x1; ++k) dst[k] = data[i];
                        }
                    }
                }
                data += n;
            }
            ++data;
        }
    }

    // Wrap in both directions. Each scanline needs at most two contiguous copies.
    bool panorama(const Panorama& background, int scrollX) {
        if (!background.cache_ || top_ == bottom_) return false;
        int x = scrollX % Panorama::width;
        if (x < 0) x += Panorama::width;
        const int n = minOf(width, Panorama::width - x);
        for (int j = top_; j < bottom_; ++j) {
            Color* dst = row(j);
            const Color* src = background.cache_ + j * Panorama::width;
            __builtin_memcpy(dst, src + x, n * sizeof(Color));
            if (n < width) __builtin_memcpy(dst + n, src, (width - n) * sizeof(Color));
        }
        return true;
    }

private:
    static int maxOf(int a, int b) { return a > b ? a : b; }
    static int minOf(int a, int b) { return a < b ? a : b; }
    static int clippedEnd(int x, int length, int limit) {
        return x > limit - length ? limit : x + length;
    }
    static int scaled(int i, uint32_t step) { return int((i * step) >> 16); }
    Color* row(int y) { return pixels_ + (y - top_) * width; }

    Color* pixels_;
    int top_ = 0, bottom_ = 0;
};

} // namespace froze
