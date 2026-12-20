#pragma once

#include <cstddef>
#include <cstdint>
#include <cstring>
#include <string>

namespace wifi_rotation
{
    constexpr uint32_t kDwellMs = 5 * 60 * 1000;
    constexpr uint32_t kSurveyMs = 5 * 60 * 1000;
    constexpr uint32_t kCooldownMs = 15 * 60 * 1000;
    constexpr uint32_t kJoinMs = 15000;
    constexpr int kMinimumRssi = -85;

    enum class Handoff { Switched, Restored, Recovery };

    template <typename Join, typename Check>
    Handoff handoff(int origin, int target, Join join, Check check)
    {
        if (join(target) && check()) return Handoff::Switched;
        if (!join(origin)) return Handoff::Recovery;
        check(); // Refresh reporting after restoring Wi-Fi; normal retries handle API outages.
        return Handoff::Restored;
    }

    struct Network
    {
        const char *ssid;
        bool visible = false;
        bool recovery_only = false;
        bool failed = false;
        uint32_t failed_at = 0;
    };

    inline int next(const Network *networks, size_t count, const char *current, uint32_t now)
    {
        if (!count) return -1;
        size_t start = count - 1;
        for (size_t i = 0; i < count; ++i)
            if (std::strcmp(networks[i].ssid, current) == 0) { start = i; break; }
        for (size_t offset = 1; offset <= count; ++offset)
        {
            const size_t i = (start + offset) % count;
            const auto &network = networks[i];
            if (!*network.ssid || !network.visible || network.recovery_only
                || std::strcmp(network.ssid, current) == 0
                || (network.failed && uint32_t(now - network.failed_at) < kCooldownMs)) continue;
            bool duplicate = false;
            for (size_t j = 0; j < i; ++j)
                if (std::strcmp(network.ssid, networks[j].ssid) == 0) duplicate = true;
            if (!duplicate) return static_cast<int>(i);
        }
        return -1;
    }

    struct State
    {
        std::string ssid;
        bool linked = false;
        bool snapshot_uploaded = false;
        uint32_t connected_at = 0;
        uint32_t surveyed_at = 0;

        void observe(const char *current, uint32_t now)
        {
            if (!linked || ssid != current)
            {
                ssid = current;
                linked = true;
                snapshot_uploaded = false;
                connected_at = surveyed_at = now;
            }
        }
        void uploaded(const char *network, bool complete)
        {
            if (linked && complete && ssid == network) snapshot_uploaded = true;
        }
        void lost() { linked = false; snapshot_uploaded = false; }
        bool due(uint32_t now) const
        {
            return linked && snapshot_uploaded && uint32_t(now - connected_at) >= kDwellMs
                && uint32_t(now - surveyed_at) >= kSurveyMs;
        }
    };
}
