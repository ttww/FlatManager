#pragma once

#include <stdint.h>
#include <string.h>

namespace wifi_preference
{
    // Keep the slot to distinguish duplicate SSIDs. Never store a password here.
    struct Preference
    {
        uint8_t slot;
        char ssid[33];
    };

    template <class Networks>
    uint8_t first(const Networks &networks, const Preference &saved)
    {
        if (!saved.ssid[0] || saved.ssid[32] != '\0') return 0;
        constexpr size_t count = sizeof(networks) / sizeof(networks[0]);
        if (saved.slot < count && strcmp(networks[saved.slot].ssid, saved.ssid) == 0)
            return saved.slot;
        // A later firmware release may have reordered the configured networks.
        for (uint8_t i = 0; i < count; ++i)
            if (strcmp(networks[i].ssid, saved.ssid) == 0) return i;
        return 0;
    }

    template <class Storage, class Networks>
    void remember(Storage &storage, Preference &saved, const Networks &networks,
                  uint8_t slot, const char *connected)
    {
        if (slot >= sizeof(networks) / sizeof(networks[0]) || !connected || !connected[0]
            || strlen(connected) >= sizeof(saved.ssid)
            || strcmp(networks[slot].ssid, connected) != 0) return;
        if (slot == saved.slot && strncmp(connected, saved.ssid, sizeof(saved.ssid)) == 0) return;
        Preference next{slot, {}};
        memcpy(next.ssid, connected, strlen(connected));
        if (storage.putBytes("last-wifi", &next, sizeof(next)) == sizeof(next)) saved = next;
    }
}
