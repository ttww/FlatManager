#pragma once

#include <Preferences.h>
#include <esp_task_wdt.h>
#include <esp_timer.h>
#include "recovery_policy.h"

namespace health
{
    recovery::Policy policy;
    Preferences storage;
    bool persistent = false;
    bool watching = false;
    bool downloading = false;
    uint32_t boots = 0;
    const char *reason = "Unknown";

    int64_t nowMs() { return esp_timer_get_time() / 1000; }

    const char *resetReason()
    {
        switch (esp_reset_reason())
        {
        case ESP_RST_POWERON: return "Power on";
        case ESP_RST_EXT: return "External reset";
        case ESP_RST_SW: return "Software restart";
        case ESP_RST_PANIC: return "Panic";
        case ESP_RST_INT_WDT: return "Interrupt watchdog";
        case ESP_RST_TASK_WDT: return "Task watchdog";
        case ESP_RST_WDT: return "Watchdog";
        case ESP_RST_DEEPSLEEP: return "Deep sleep";
        case ESP_RST_BROWNOUT: return "Brownout";
        case ESP_RST_USB: return "USB reset";
        default: return "Unknown";
        }
    }

    bool configure(uint32_t timeout)
    {
        esp_task_wdt_config_t config{};
        config.timeout_ms = timeout;
        config.trigger_panic = true;
#if CONFIG_ESP_TASK_WDT_CHECK_IDLE_TASK_CPU0
        config.idle_core_mask = 1;
#endif
        const auto status = esp_task_wdt_status(nullptr);
        const auto result = status == ESP_ERR_INVALID_STATE
            ? esp_task_wdt_init(&config) : esp_task_wdt_reconfigure(&config);
        if (result != ESP_OK) return false;
        return status == ESP_OK || esp_task_wdt_add(nullptr) == ESP_OK;
    }

    void progress()
    {
        if (watching && esp_task_wdt_reset() != ESP_OK)
        {
            watching = false;
            Serial.println("Task watchdog reset failed");
        }
    }

    void begin()
    {
        watching = configure(recovery::kTaskMs);
        reason = resetReason();
        persistent = storage.begin("fm-health", false);
        if (!persistent) return;
        boots = storage.getUInt("boots", 0) + 1;
        storage.putUInt("boots", boots);
        policy.restartLimited = storage.getBool("limited", false);
        const uint8_t cause = storage.getUChar("cause", 0);
        if (cause && esp_reset_reason() == ESP_RST_SW)
            reason = cause == 1 ? "API watchdog" : "Wi-Fi watchdog";
        if (cause) storage.remove("cause");
    }

    void setDownloading(bool active)
    {
        if (active == downloading) return;
        downloading = active;
        watching = configure(active ? recovery::kDownloadMs : recovery::kTaskMs);
        progress();
        if (!active) policy.resumeAfterDownload(nowMs());
    }

    void pollSucceeded()
    {
        if (policy.pollSucceeded(nowMs()) && persistent)
            storage.putBool("limited", false);
    }

    void failed(bool connected)
    {
        if (downloading) return;
        const auto action = policy.failed(nowMs(), connected);
        if (action == recovery::Action::Reconnect)
        {
            Serial.println("No successful command poll for 3 minutes, reconnecting Wi-Fi");
            WiFi.disconnect(false);
        }
        if (action == recovery::Action::Restart)
        {
            // Never enter a restart loop if NVS is unavailable.
            policy.restartLimited = true;
            if (!persistent || !storage.putBool("limited", true)) return;
            storage.putUChar("cause", connected ? 1 : 2);
            Serial.println("Connectivity watchdog restarting controller");
            ESP.restart();
        }
    }

    void report(JsonObject out)
    {
        out["uptime_s"] = nowMs() / 1000;
        out["reset_reason"] = reason;
        if (boots) out["restart_count"] = boots - 1;
        out["free_heap"] = ESP.getFreeHeap();
        out["min_free_heap"] = ESP.getMinFreeHeap();
        out["rssi_dbm"] = WiFi.RSSI();
        out["watchdog_active"] = watching;
    }
}
