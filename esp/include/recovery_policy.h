#pragma once

#include <stdint.h>

namespace recovery
{
    constexpr uint32_t kTaskMs = 120000;
    constexpr uint32_t kDownloadMs = 600000;
    constexpr uint32_t kReconnectMs = 180000;
    constexpr uint32_t kRestartMs = 300000;

    enum class Action { None, Reconnect, Restart };

    // Use the 64-bit monotonic clock so a long outage cannot wrap the deadline.
    struct Policy
    {
        int64_t lastPoll = 0;
        int64_t lastWifi = 0;
        int64_t healthySince = -1;
        bool reconnected = false;
        bool restartLimited = false;

        bool pollSucceeded(int64_t now)
        {
            lastPoll = lastWifi = now;
            reconnected = false;
            if (healthySince < 0) healthySince = now;
            if (restartLimited && now - healthySince >= kRestartMs)
            {
                restartLimited = false;
                return true;
            }
            return false;
        }

        Action failed(int64_t now, bool connected)
        {
            healthySince = -1;
            if (connected) lastWifi = now;
            if (!restartLimited && now - (connected ? lastPoll : lastWifi) >= kRestartMs)
                return Action::Restart;
            if (connected && !reconnected && now - lastPoll >= kReconnectMs)
            {
                reconnected = true;
                return Action::Reconnect;
            }
            return Action::None;
        }

        void resumeAfterDownload(int64_t now)
        {
            // Give command polling a fresh recovery window after either OTA outcome.
            lastPoll = lastWifi = now;
            healthySince = -1;
            reconnected = false;
        }
    };
}
