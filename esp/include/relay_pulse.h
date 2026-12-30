#pragma once

#include <stdint.h>
#include <stddef.h>

namespace relay
{
    constexpr uint32_t kClockHz = 400000;
    constexpr uint32_t kMaxMs = 3000;
    // Two equal 15-bit durations per symbol, followed by an explicit OFF symbol.
    constexpr uint32_t kSymbolMs = 150;
    constexpr uint32_t kHalfTicksPerMs = kClockHz / 2000;
    constexpr size_t kCapacity = (kMaxMs + kSymbolMs - 1) / kSymbolMs + 1;
    static_assert(kSymbolMs * kHalfTicksPerMs <= 32767);

    template <class Symbol>
    size_t encode(Symbol (&out)[kCapacity], uint32_t ms, bool activeHigh)
    {
        if (ms > kMaxMs) ms = kMaxMs;
        size_t count = 0;
        while (ms)
        {
            const uint32_t chunk = ms > kSymbolMs ? kSymbolMs : ms;
            auto &symbol = out[count++];
            symbol.duration0 = symbol.duration1 = chunk * kHalfTicksPerMs;
            symbol.level0 = symbol.level1 = activeHigh;
            ms -= chunk;
        }
        auto &off = out[count++];
        off.duration0 = off.duration1 = 1;
        off.level0 = off.level1 = !activeHigh;
        return count;
    }
}
