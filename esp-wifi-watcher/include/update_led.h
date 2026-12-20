#pragma once

#include <atomic>

namespace update_led
{
    enum class Animation : uint8_t
    {
        kNone,
        kDownloading,
        kVerifying,
        kSuccess,
        kFailure,
    };

#ifdef FM_RGB_LED_PIN
    // Only the renderer task writes the RGB LED. Normal status changes remain
    // recorded underneath an update animation, including during blocking HTTPS.
    static std::atomic<uint32_t> normal_color{0};
    static std::atomic<uint32_t> command{0};
    static uint32_t sequence = 0;

    void render(void *)
    {
        uint32_t previous_command = 0;
        uint32_t started_at = 0;
        uint32_t previous_color = UINT32_MAX;
        for (;;)
        {
            uint32_t current_command = command.load();
            if (current_command != previous_command)
            {
                previous_command = current_command;
                started_at = millis();
            }
            const Animation animation = static_cast<Animation>(current_command & 0xff);
            const uint32_t elapsed = millis() - started_at;
            uint32_t color = normal_color.load();
            if (animation == Animation::kDownloading || animation == Animation::kVerifying)
            {
                const uint32_t phase = elapsed % 1200;
                const uint32_t ramp = phase < 600 ? phase : 1200 - phase;
                const uint8_t brightness = 4 + ramp * 24 / 600;
                color = animation == Animation::kDownloading
                    ? brightness : (static_cast<uint32_t>(brightness) << 16) | brightness;
            }
            else if (animation == Animation::kSuccess || animation == Animation::kFailure)
            {
                if (elapsed < 1200)
                {
                    const uint8_t brightness = elapsed % 400 < 200 ? 28 : 0;
                    color = static_cast<uint32_t>(brightness)
                        << (animation == Animation::kSuccess ? 8 : 16);
                }
                else
                {
                    // Do not clear an animation that was replaced concurrently.
                    command.compare_exchange_strong(current_command, 0);
                }
            }
            if (color != previous_color)
            {
                neopixelWrite(FM_RGB_LED_PIN, (color >> 16) & 0xff,
                              (color >> 8) & 0xff, color & 0xff);
                previous_color = color;
            }
            vTaskDelay(pdMS_TO_TICKS(20));
        }
    }
#endif

    void begin()
    {
#ifdef FM_RGB_LED_PIN
        if (xTaskCreate(render, "update-led", 3072, nullptr, 1, nullptr) != pdPASS)
            Serial.println("Could not start RGB status LED renderer");
#endif
    }

    void set_normal(uint8_t r, uint8_t g, uint8_t b)
    {
#ifdef FM_RGB_LED_PIN
        normal_color.store((static_cast<uint32_t>(r) << 16)
                           | (static_cast<uint32_t>(g) << 8) | b);
#else
        (void)r;
        (void)g;
        (void)b;
#endif
    }

    void show(Animation animation)
    {
#ifdef FM_RGB_LED_PIN
        command.store((++sequence << 8) | static_cast<uint8_t>(animation));
        const char *names[] = {"normal", "downloading", "verifying", "success", "failure"};
        Serial.printf("OTA LED: %s\n", names[static_cast<uint8_t>(animation)]);
#else
        (void)animation;
#endif
    }
}
