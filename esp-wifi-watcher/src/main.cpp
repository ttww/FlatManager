#include <Arduino.h>

#include <ArduinoJson.h>
#include <ArduinoOTA.h>
#include <HTTPClient.h>
#include <time.h>
#include <memory>

#if defined(ESP8266)
#include <ESP8266WiFi.h>
#include <ESP8266mDNS.h>
#include <WiFiClientSecureBearSSL.h>
#elif defined(ESP32)
#include <WiFi.h>
#include <ESPmDNS.h>
#include <WiFiClientSecure.h>
#include <driver/gpio.h>
#include <esp_wifi.h>
#else
#error "Unsupported platform"
#endif

#include "firmware_config.h"
#include "update_led.h"
#include "network_scanner.h"
#include "wifi_rotation_policy.h"

#if defined(ESP32)
#include "root_ca.h"
#endif

// Defer Arduino's default early OTA confirmation until our authenticated API check.
extern "C" bool verifyRollbackLater()
{
    return true;
}

namespace
{

    enum class PollResult
    {
        kNoCommand,
        kProcessed,
        kTransientError,
        kAuthError,
    };

    bool g_ota_initialized = false;
    bool g_time_synced = false;
    uint8_t g_backoff_index = 0;
    uint8_t g_wifi_index = 0;
    uint32_t g_last_wifi_ok_ms = 0;
    wifi_rotation::State g_rotation;
    wifi_rotation::Network g_rotation_networks[cfg::kWifiNetworkCount] = {};
    // Restart the device if Wi-Fi could not be (re)established for this long.
    constexpr uint32_t kWifiDownRestartMs = 5UL * 60UL * 1000UL;

#ifndef FM_ALLOW_INSECURE_TLS_AFTER_CA_EXPIRE
#define FM_ALLOW_INSECURE_TLS_AFTER_CA_EXPIRE 0
#endif

#ifndef FM_ROOT_CA_WARN_BEFORE_DAYS
#define FM_ROOT_CA_WARN_BEFORE_DAYS 90
#endif

#ifndef FM_SERIAL_ANSI_COLORS
#define FM_SERIAL_ANSI_COLORS 1
#endif

#ifndef FM_TLS_CONNECTION_SETTLE_MS
#define FM_TLS_CONNECTION_SETTLE_MS 250
#endif

#ifndef FM_DEBUG_HEAP_LOGS
#define FM_DEBUG_HEAP_LOGS 0
#endif

#if FM_SERIAL_ANSI_COLORS
    constexpr const char *kAnsiReset = "\033[0m";
    constexpr const char *kAnsiBold = "\033[1m";
    constexpr const char *kAnsiDim = "\033[2m";
    constexpr const char *kAnsiGreen = "\033[32m";
    constexpr const char *kAnsiYellow = "\033[33m";
    constexpr const char *kAnsiBlue = "\033[34m";
    constexpr const char *kAnsiCyan = "\033[36m";
    constexpr const char *kAnsiRed = "\033[31m";
#else
    constexpr const char *kAnsiReset = "";
    constexpr const char *kAnsiBold = "";
    constexpr const char *kAnsiDim = "";
    constexpr const char *kAnsiGreen = "";
    constexpr const char *kAnsiYellow = "";
    constexpr const char *kAnsiBlue = "";
    constexpr const char *kAnsiCyan = "";
    constexpr const char *kAnsiRed = "";
#endif

    void log_section(const char *title)
    {
        Serial.printf("\n%s%s== %s ==%s\n", kAnsiBold, kAnsiCyan, title, kAnsiReset);
    }

    void log_kv(const char *key, const char *value)
    {
        Serial.printf("  %s%-22s%s %s\n", kAnsiDim, key, kAnsiReset, value);
    }

    void log_kv_u32(const char *key, uint32_t value)
    {
        Serial.printf("  %s%-22s%s %lu\n", kAnsiDim, key, kAnsiReset, static_cast<unsigned long>(value));
    }

    void log_kv_bool(const char *key, bool value)
    {
        Serial.printf("  %s%-22s%s %s\n", kAnsiDim, key, kAnsiReset, value ? "true" : "false");
    }

    void log_heap(const char *label)
    {
#if defined(ESP32) && FM_DEBUG_HEAP_LOGS
        Serial.printf("  %s%-22s%s %lu bytes\n", kAnsiDim, label, kAnsiReset, static_cast<unsigned long>(ESP.getFreeHeap()));
#else
        (void)label;
#endif
    }

    void feed_watchdog()
    {
#if defined(ESP8266)
        ESP.wdtFeed();
#else
        yield();
#endif
    }

    void enable_watchdog()
    {
#if defined(ESP8266)
        ESP.wdtEnable(8000);
#endif
    }

    void set_wifi_hostname(const char *hostname)
    {
#if defined(ESP8266)
        WiFi.hostname(hostname);
#elif defined(ESP32)
        WiFi.setHostname(hostname);
#endif
    }

    // constexpr uint32_t kBackoffScheduleMs[] = {1000, 2000, 5000, 10000, 30000};
    constexpr uint32_t kBackoffScheduleMs[] = {1000, 1000, 1000, 1000, 1000};

    uint32_t next_backoff_delay_ms()
    {
        const uint32_t delay_ms = kBackoffScheduleMs[g_backoff_index];
        constexpr size_t kBackoffScheduleSize = sizeof(kBackoffScheduleMs) / sizeof(kBackoffScheduleMs[0]);
        if (static_cast<size_t>(g_backoff_index + 1) < kBackoffScheduleSize)
        {
            g_backoff_index++;
        }
        return delay_ms;
    }

    void reset_backoff() { g_backoff_index = 0; }

    const char *wifi_status_name(wl_status_t status)
    {
        switch (status)
        {
        case WL_NO_SHIELD:
            return "WL_NO_SHIELD";
        case WL_IDLE_STATUS:
            return "WL_IDLE_STATUS";
        case WL_NO_SSID_AVAIL:
            return "WL_NO_SSID_AVAIL";
        case WL_SCAN_COMPLETED:
            return "WL_SCAN_COMPLETED";
        case WL_CONNECTED:
            return "WL_CONNECTED";
        case WL_CONNECT_FAILED:
            return "WL_CONNECT_FAILED";
        case WL_CONNECTION_LOST:
            return "WL_CONNECTION_LOST";
        case WL_DISCONNECTED:
            return "WL_DISCONNECTED";
        default:
            return "WL_UNKNOWN";
        }
    }

    const char *poll_result_name(PollResult result)
    {
        switch (result)
        {
        case PollResult::kNoCommand:
            return "no_command";
        case PollResult::kProcessed:
            return "processed";
        case PollResult::kTransientError:
            return "transient_error";
        case PollResult::kAuthError:
            return "auth_error";
        default:
            return "unknown";
        }
    }

    void log_wifi_status()
    {
        const String ssid = WiFi.SSID();
        const String ip = WiFi.localIP().toString();
        const String gateway = WiFi.gatewayIP().toString();

        log_section("Wi-Fi connected");
        log_kv("Status", wifi_status_name(WiFi.status()));
        log_kv("SSID", ssid.c_str());
        Serial.printf("  %s%-22s%s %d dBm\n", kAnsiDim, "RSSI", kAnsiReset, WiFi.RSSI());
        log_kv("IP", ip.c_str());
        log_kv("Gateway", gateway.c_str());
    }

    void service_background()
    {
        if (g_ota_initialized)
        {
            ArduinoOTA.handle();
        }
        feed_watchdog();
        yield();
    }

    void safe_delay_ms(uint32_t delay_ms)
    {
        const uint32_t start = millis();
        while (millis() - start < delay_ms)
        {
            service_background();
            delay(10);
        }
    }

    // Optional status LED (addressable RGB). Active only if FM_RGB_LED_PIN is defined.
    enum class Led
    {
        kOff,
        kBoot,         // white
        kWifiTry,      // blue
        kWifiUp,       // cyan: Wi-Fi connected, backend not reached yet
        kBackendOk,    // green: connected to FlatManager, waiting for commands
        kRepoll,       // yellow: poll cycle ended, reconnecting
        kError,        // orange: network/HTTP error
        kAuthError,    // red
    };

    void set_status_led(Led state)
    {
#ifdef FM_RGB_LED_PIN
        uint8_t r = 0, g = 0, b = 0;
        switch (state)
        {
        case Led::kBoot: r = g = b = 12; break;
        case Led::kWifiTry: b = 25; break;
        case Led::kWifiUp: g = 15; b = 15; break;
        case Led::kBackendOk: g = 20; break;
        case Led::kRepoll: r = 20; g = 15; break;
        case Led::kError: r = 25; g = 6; break;
        case Led::kAuthError: r = 30; break;
        case Led::kOff: break;
        }
        update_led::set_normal(r, g, b);
#else
        (void)state;
#endif
    }

    bool g_backend_ok = false;

    void init_status_gpio()
    {
#ifndef FM_RGB_LED_PIN
        pinMode(cfg::kLedPin, OUTPUT);
        digitalWrite(cfg::kLedPin, LOW);
#endif
    }

    String make_authorization_header()
    {
        String header = "Bearer ";
        header += cfg::kDeviceToken;
        return header;
    }

    String build_url(const char *path)
    {
        String url = cfg::kApiBaseUrl;
        url += path;
        return url;
    }

    bool url_is_https(const String &url)
    {
        return url.startsWith("https://");
    }

    bool has_tls_fingerprint() { return strlen(cfg::kTlsCertFingerprint) > 0; }

#if defined(ESP32)
    bool root_ca_is_expired()
    {
        if (!g_time_synced)
        {
            return false;
        }

        const time_t now = time(nullptr);
        if (now <= 0)
        {
            return false;
        }

        return now >= kRootCaNotAfterUnix;
    }

    void log_root_ca_expiry_warning_if_needed()
    {
        if (!g_time_synced)
        {
            return;
        }

        const time_t now = time(nullptr);
        if (now <= 0 || now >= kRootCaNotAfterUnix)
        {
            return;
        }

        constexpr time_t kWarnBeforeSeconds = static_cast<time_t>(FM_ROOT_CA_WARN_BEFORE_DAYS) * 24 * 60 * 60;
        if (kRootCaNotAfterUnix - now <= kWarnBeforeSeconds)
        {
            Serial.printf(
                "Root CA expires soon: %s. Update include/root_ca.h.\n",
                kRootCaNotAfterIso8601);
        }
    }
#endif

    std::unique_ptr<WiFiClient> make_http_client(const String &url)
    {
        if (url_is_https(url))
        {
#if defined(ESP8266)
            if (!has_tls_fingerprint())
            {
                Serial.println("TLS fingerprint missing. Refusing HTTPS connection.");
                return nullptr;
            }

            auto client = std::make_unique<BearSSL::WiFiClientSecure>();
            client->setTimeout(cfg::kHttpTimeoutMs / 1000);
            client->setFingerprint(cfg::kTlsCertFingerprint);
            return client;
#elif defined(ESP32)
            auto client = std::make_unique<WiFiClientSecure>();
            client->setTimeout(cfg::kHttpTimeoutMs / 1000);

            if (root_ca_is_expired())
            {
#if FM_ALLOW_INSECURE_TLS_AFTER_CA_EXPIRE
                client->setInsecure();
                Serial.printf(
                    "Root CA expired at %s. Falling back to insecure TLS because FM_ALLOW_INSECURE_TLS_AFTER_CA_EXPIRE=1.\n",
                    kRootCaNotAfterIso8601);
#else
                Serial.printf(
                    "Root CA expired at %s. Refusing HTTPS connection. Update include/root_ca.h.\n",
                    kRootCaNotAfterIso8601);
                return nullptr;
#endif
            }
            else
            {
                log_root_ca_expiry_warning_if_needed();
                client->setCACert(kRootCa);
            }

            return client;
#endif
        }

        if (!url.startsWith("http://"))
        {
            Serial.printf("Unsupported API base URL scheme: %s\n", url.c_str());
            return nullptr;
        }

        auto client = std::make_unique<WiFiClient>();
        client->setTimeout(cfg::kHttpTimeoutMs / 1000);
        return client;
    }

    String format_connected_endpoint(HTTPClient &http)
    {
        WiFiClient *stream = http.getStreamPtr();
        if (stream == nullptr)
        {
            return String("unknown");
        }

        const IPAddress remote_ip = stream->remoteIP();
        const uint16_t remote_port = stream->remotePort();
        if (remote_port == 0)
        {
            return String("unknown");
        }

        String endpoint = remote_ip.toString();
        endpoint += ':';
        endpoint += remote_port;
        return endpoint;
    }

    uint16_t http_timeout_ms()
    {
        return cfg::kHttpTimeoutMs > 65000 ? 65000 : static_cast<uint16_t>(cfg::kHttpTimeoutMs);
    }

    void initialize_ota_once()
    {
        if (g_ota_initialized || WiFi.status() != WL_CONNECTED)
        {
            return;
        }

        ArduinoOTA.setHostname(cfg::kOtaHostname);
        if (strlen(cfg::kOtaPassword) > 0)
        {
            ArduinoOTA.setPassword(cfg::kOtaPassword);
        }

        ArduinoOTA.onStart([]()
                           { update_led::show(update_led::Animation::kDownloading);
                             network_scanner::set_paused(true);
                             Serial.println("OTA start"); });
        ArduinoOTA.onEnd([]()
                         { update_led::show(update_led::Animation::kVerifying);
                           Serial.println("OTA done"); });
        ArduinoOTA.onError([](ota_error_t error)
                           { update_led::show(update_led::Animation::kFailure);
                             network_scanner::set_paused(false);
                             Serial.printf("OTA error: %u\n", static_cast<unsigned>(error)); });

        ArduinoOTA.begin();
        g_ota_initialized = true;
        Serial.println("OTA initialized");
    }

    bool connect_wifi()
    {
        if (WiFi.status() == WL_CONNECTED)
        {
            return true;
        }

        g_rotation.lost();
        WiFi.persistent(false);
        WiFi.mode(WIFI_STA);
        set_wifi_hostname(cfg::kDeviceName);
        WiFi.setAutoReconnect(true);

        // Skip unconfigured (empty SSID) network slots.
        {
            const uint8_t start_index = g_wifi_index;
            while (strlen(cfg::kWifiNetworks[g_wifi_index].ssid) == 0)
            {
                g_wifi_index = (g_wifi_index + 1) % cfg::kWifiNetworkCount;
                if (g_wifi_index == start_index)
                {
                    Serial.println("No configured Wi-Fi networks found.");
                    return false;
                }
            }
        }

        const cfg::WifiNetwork &net = cfg::kWifiNetworks[g_wifi_index];
        log_section("Wi-Fi target");
        Serial.printf("  %s%-22s%s %u/%u: %s\n", kAnsiDim, "Network", kAnsiReset,
                      g_wifi_index + 1, (unsigned)cfg::kWifiNetworkCount, net.ssid);
        log_kv("Device hostname", cfg::kDeviceName);
        log_kv("Mode", "station");

        g_backend_ok = false;
        set_status_led(Led::kWifiTry);
        WiFi.begin(net.ssid, net.password);
        Serial.printf("%sConnecting to Wi-Fi...%s\n", kAnsiBlue, kAnsiReset);

        const uint32_t start = millis();
        uint32_t last_log_at = 0;
        while (WiFi.status() != WL_CONNECTED)
        {
            service_background();
            delay(200);

            const uint32_t elapsed = millis() - start;
            if (elapsed - last_log_at >= 2000)
            {
                last_log_at = elapsed;
                Serial.printf(
                    "Waiting for Wi-Fi... status=%s elapsed=%lu ms\n",
                    wifi_status_name(WiFi.status()),
                    static_cast<unsigned long>(elapsed));
            }

            if (elapsed > cfg::kWifiConnectTimeoutMs)
            {
                WiFi.disconnect(false);
                g_wifi_index = (g_wifi_index + 1) % cfg::kWifiNetworkCount;
                Serial.printf(
                    "Wi-Fi connect timeout after %lu ms (status=%s), trying network %u/%u\n",
                    static_cast<unsigned long>(elapsed),
                    wifi_status_name(WiFi.status()),
                    g_wifi_index + 1,
                    (unsigned)cfg::kWifiNetworkCount);
                return false;
            }
        }

        set_status_led(Led::kWifiUp);
        log_wifi_status();
        initialize_ota_once();
        return true;
    }

    bool sync_time_if_needed()
    {
        if (g_time_synced)
        {
            return true;
        }

        configTime(0, 0, cfg::kNtpServer1, cfg::kNtpServer2, cfg::kNtpServer3);
        Serial.printf(
            "Waiting for NTP time sync via %s, %s, %s\n",
            cfg::kNtpServer1,
            cfg::kNtpServer2,
            cfg::kNtpServer3);

        const uint32_t start = millis();
        while (true)
        {
            const time_t now = time(nullptr);
            if (now > 1700000000)
            {
                g_time_synced = true;
                Serial.println("Time synchronized");
                return true;
            }

            service_background();
            delay(200);

            if (millis() - start > 15000)
            {
                Serial.println("NTP sync timeout");
                return false;
            }
        }
    }

    bool post_command_result(int command_id, const char *status_value, const String &message)
    {
        const String target_url = build_url(cfg::kCommandResultPath);
        auto client = make_http_client(target_url);
        if (!client)
        {
            return false;
        }

        log_heap("Heap before POST");

        int code = -1;

        {
            HTTPClient https;
            if (!https.begin(*client, target_url))
            {
                Serial.printf("Command-result begin failed target=%s\n", target_url.c_str());
                https.end();
                client.reset();
                safe_delay_ms(FM_TLS_CONNECTION_SETTLE_MS);
                return false;
            }

            https.setTimeout(http_timeout_ms());
            https.addHeader("Content-Type", "application/json");
            https.addHeader("Authorization", make_authorization_header());

            StaticJsonDocument<256> payload;
            payload["command_id"] = command_id;
            payload["status"] = status_value;
            payload["message"] = message;

            String body;
            serializeJson(payload, body);
            code = https.POST(body);
            https.end();
        }

        client.reset();

        if (code < 200 || code >= 300)
        {
            Serial.printf("Command-result POST failed: %d\n", code);
            log_heap("Heap after POST fail");
            safe_delay_ms(FM_TLS_CONNECTION_SETTLE_MS);
            return false;
        }

        log_heap("Heap after POST");
        safe_delay_ms(FM_TLS_CONNECTION_SETTLE_MS);
        return true;
    }

    PollResult process_wait_command_response(const String &body)
    {
        StaticJsonDocument<512> doc;
        const DeserializationError err = deserializeJson(doc, body);
        if (err)
        {
            Serial.printf("JSON parse error: %s\n", err.c_str());
            return PollResult::kTransientError;
        }

        const char *command = doc["command"] | "none";
        if (strcmp(command, "none") == 0)
        {
            Serial.println("No command available");
            set_status_led(Led::kRepoll);
            const uint32_t jitter = random(cfg::kReconnectJitterMinMs, cfg::kReconnectJitterMaxMs + 1);
            safe_delay_ms(jitter);
            return PollResult::kNoCommand;
        }

        const int command_id = doc["command_id"] | -1;
        Serial.printf("Received command=%s command_id=%d\n", command, command_id);
        if (command_id < 0)
        {
            return PollResult::kProcessed;
        }

        post_command_result(command_id, "ignored", "wifi-watcher does not support door commands");
        return PollResult::kProcessed;
    }

    PollResult wait_for_command_once()
    {
        const String target_url = build_url(cfg::kWaitCommandPath);
        auto client = make_http_client(target_url);
        if (!client)
        {
            return PollResult::kAuthError;
        }

        log_heap("Heap before GET");
        set_status_led(g_backend_ok ? Led::kBackendOk : Led::kWifiUp);

        String body;

        {
            HTTPClient https;
            if (!https.begin(*client, target_url))
            {
                Serial.printf("Failed to begin wait-command request target=%s\n", target_url.c_str());
                https.end();
                client.reset();
                safe_delay_ms(FM_TLS_CONNECTION_SETTLE_MS);
                return PollResult::kTransientError;
            }

            https.setTimeout(http_timeout_ms());
            https.addHeader("Authorization", make_authorization_header());

            const int code = https.GET();
            const String endpoint = format_connected_endpoint(https);
            if (code == HTTP_CODE_UNAUTHORIZED || code == HTTP_CODE_FORBIDDEN)
            {
                Serial.printf(
                    "Auth error on wait-command: %d target=%s remote=%s\n",
                    code,
                    target_url.c_str(),
                    endpoint.c_str());
                https.end();
                client.reset();
                g_backend_ok = false;
                set_status_led(Led::kAuthError);
                log_heap("Heap after GET auth");
                safe_delay_ms(FM_TLS_CONNECTION_SETTLE_MS);
                return PollResult::kAuthError;
            }

            if (code != HTTP_CODE_OK)
            {
                Serial.printf(
                    "wait-command HTTP status: %d target=%s remote=%s\n",
                    code,
                    target_url.c_str(),
                    endpoint.c_str());
                https.end();
                client.reset();
                g_backend_ok = false;
                set_status_led(Led::kError);
                log_heap("Heap after GET fail");
                safe_delay_ms(FM_TLS_CONNECTION_SETTLE_MS);
                return PollResult::kTransientError;
            }

            g_backend_ok = true;
            body = https.getString();
            Serial.printf(
                "wait-command HTTP status: %d target=%s remote=%s response_bytes=%u\n",
                code,
                target_url.c_str(),
                endpoint.c_str(),
                static_cast<unsigned>(body.length()));
            https.end();
        }

        client.reset();
        log_heap("Heap after GET");
        safe_delay_ms(FM_TLS_CONNECTION_SETTLE_MS);

        return process_wait_command_response(body);
    }

    void print_boot_configuration()
    {
        Serial.println();
#if defined(ESP8266)
        Serial.printf("%s%sFlatManager ESP8266%s\n", kAnsiBold, kAnsiGreen, kAnsiReset);
#elif defined(ESP32)
        Serial.printf("%s%sFlatManager ESP32%s\n", kAnsiBold, kAnsiGreen, kAnsiReset);
#endif

        log_section("Device");
        log_kv("Name", cfg::kDeviceName);
        log_kv("API base", cfg::kApiBaseUrl);

        log_section("Wi-Fi networks");
        for (uint8_t i = 0; i < cfg::kWifiNetworkCount; ++i)
        {
            const char *ssid = cfg::kWifiNetworks[i].ssid;
            Serial.printf("  %s%-22s%s %u: %s\n", kAnsiDim, "Network", kAnsiReset,
                          i + 1, strlen(ssid) > 0 ? ssid : "(not configured)");
        }

        log_section("GPIO");
#ifdef FM_RGB_LED_PIN
        log_kv_u32("RGB LED pin", FM_RGB_LED_PIN);
#else
        log_kv_u32("LED pin", cfg::kLedPin);
#endif

        log_section("Timing");
        log_kv_u32("Poll timeout ms", cfg::kPollTimeoutMs);
        log_kv_u32("HTTP timeout ms", cfg::kHttpTimeoutMs);
        log_kv_u32("Wi-Fi timeout ms", cfg::kWifiConnectTimeoutMs);
        log_kv_u32("TLS settle ms", FM_TLS_CONNECTION_SETTLE_MS);
    }

    void print_reset_info()
    {
#if defined(ESP8266)
        Serial.printf("Reset reason: %s\n", ESP.getResetReason().c_str());
        Serial.printf("Reset info: %s\n", ESP.getResetInfo().c_str());
#elif defined(ESP32)
        Serial.printf("Reset reason: %d\n", static_cast<int>(esp_reset_reason()));
#endif
    }

} // namespace

#include "ota_updater.h"

void upload_scan_report()
{
    static bool attempted = false;
    static uint32_t last_attempt = 0;
    if (attempted && millis() - last_attempt < 30000) return;
    String *payload = network_scanner::take_report();
    if (!payload) return;
    attempted = true;
    last_attempt = millis();
    int status = -1;
    {
        WiFiClientSecure client;
        client.setCACert(kRootCa);
        client.setHandshakeTimeout(10);
        HTTPClient http;
        const String url = build_url("/api/device/wifi-scans");
        if (url.startsWith("https://") && http.begin(client, url))
        {
            http.setTimeout(10000);
            http.addHeader("Authorization", make_authorization_header());
            http.addHeader("Content-Type", "application/json");
            status = http.POST(reinterpret_cast<uint8_t *>(const_cast<char *>(payload->c_str())), payload->length());
            http.end();
        }
    }
    Serial.printf("WATCHER {\"event\":\"report_result\",\"http_status\":%d,\"bytes\":%u}\n",
                  status, static_cast<unsigned>(payload->length()));
    if (status < 0 || status >= 500 || status == 408 || status == 429)
        network_scanner::retry_report(payload);
    else
    {
        if (status == 200)
        {
            JsonDocument filter, receipt;
            filter["wifi_ssid"] = true;
            filter["complete"] = true;
            if (!deserializeJson(receipt, *payload, DeserializationOption::Filter(filter)))
                g_rotation.uploaded(receipt["wifi_ssid"] | "", receipt["complete"] | false);
        }
        delete payload;
    }
}

void rotation_event(const char *result, const char *target = nullptr, int visible = -1)
{
    JsonDocument message;
    message["event"] = "wifi_rotation";
    message["result"] = result;
    message["wifi_ssid"] = WiFi.SSID();
    if (target) message["target"] = target;
    if (visible >= 0) message["visible_configured_networks"] = visible;
    network_scanner::emit(message);
}

bool join_rotation_network(uint8_t index)
{
    // Managed HTTPS updates remain in the main loop; rebind local ArduinoOTA after joining.
    if (g_ota_initialized) { ArduinoOTA.end(); g_ota_initialized = false; }
    WiFi.setAutoReconnect(false);
    WiFi.disconnect(false, false);
    g_backend_ok = false;
    g_wifi_index = index;
    const auto &network = cfg::kWifiNetworks[index];
    WiFi.begin(network.ssid, network.password);
    const uint32_t started = millis();
    safe_delay_ms(100);
    while (millis() - started < wifi_rotation::kJoinMs)
    {
        if (WiFi.status() == WL_CONNECTED && WiFi.SSID() == network.ssid
            && network_scanner::number(WiFi.localIP()) != 0)
        {
            WiFi.setAutoReconnect(true);
            g_last_wifi_ok_ms = millis();
            initialize_ota_once();
            log_wifi_status();
            return true;
        }
        safe_delay_ms(20);
    }
    WiFi.disconnect(false, false);
    return false;
}

bool maybe_rotate_wifi()
{
    if (!g_rotation.due(millis()) || network_scanner::paused.load()
        || firmware_ota::boot_pending() || !network_scanner::try_hold()) return false;
    struct ReleaseHold { ~ReleaseHold() { network_scanner::release_hold(); } } release;
    // Never cut a host scan or leave its last snapshot waiting for upload.
    upload_scan_report();
    if (network_scanner::has_pending_report()) return false;
    g_rotation.surveyed_at = millis();
    if (!firmware_ota::check(true) || firmware_ota::boot_pending())
    {
        rotation_event("deferred_for_ota_or_backend");
        return false;
    }

    const String origin = WiFi.SSID();
    int origin_index = -1;
    for (uint8_t i = 0; i < cfg::kWifiNetworkCount; ++i)
    {
        auto &network = g_rotation_networks[i];
        network.ssid = cfg::kWifiNetworks[i].ssid;
        network.visible = false;
        network.recovery_only = strcmp(network.ssid, "Zyxel_D1A1") == 0;
        if (origin_index < 0 && origin == network.ssid) origin_index = i;
    }
    if (origin_index < 0) return false;

    // An associated background survey does not deliberately disconnect the current AP.
    int count = WiFi.scanNetworks(true, true, false, 120);
    const uint32_t survey_started = millis();
    while (count == WIFI_SCAN_RUNNING && millis() - survey_started < 8000
           && WiFi.status() == WL_CONNECTED && !network_scanner::paused.load())
    {
        service_background();
        delay(10);
        count = WiFi.scanComplete();
    }
    if (count < 0 || network_scanner::paused.load() || WiFi.status() != WL_CONNECTED)
    {
        esp_wifi_scan_stop();
        WiFi.scanDelete();
        rotation_event("survey_aborted");
        return false;
    }
    for (int ap = 0; ap < count && ap < 255; ++ap)
    {
        if (WiFi.RSSI(ap) < wifi_rotation::kMinimumRssi) continue;
        const String ssid = WiFi.SSID(ap);
        for (auto &network : g_rotation_networks)
            if (ssid == network.ssid) network.visible = true;
    }
    WiFi.scanDelete();
    int visible = 0;
    for (uint8_t i = 0; i < cfg::kWifiNetworkCount; ++i)
    {
        if (!g_rotation_networks[i].visible) continue;
        bool duplicate = false;
        for (uint8_t j = 0; j < i; ++j)
            if (strcmp(g_rotation_networks[i].ssid, g_rotation_networks[j].ssid) == 0) duplicate = true;
        if (!duplicate) ++visible;
    }
    const int next = wifi_rotation::next(g_rotation_networks, cfg::kWifiNetworkCount,
                                         origin.c_str(), millis());
    if (next < 0)
    {
        rotation_event("stay_no_alternative", nullptr, visible);
        return false;
    }
    // Catch an update queued during the AP survey before intentionally leaving this WLAN.
    if (!firmware_ota::check(true) || firmware_ota::boot_pending()
        || network_scanner::paused.load()) return false;
    rotation_event("switching", cfg::kWifiNetworks[next].ssid, visible);
    g_rotation.lost();
    const auto result = wifi_rotation::handoff(origin_index, next,
        [&](int index)
        {
            if (index == origin_index) rotation_event("restoring_previous", origin.c_str());
            return join_rotation_network(index);
        },
        []() { return firmware_ota::check(true) && !firmware_ota::boot_pending(); });
    if (result == wifi_rotation::Handoff::Switched)
    {
        g_rotation.observe(WiFi.SSID().c_str(), millis());
        network_scanner::request_scan();
        rotation_event("switched");
        return true;
    }
    // Authentication, DHCP or API failure: back off this SSID and restore the known connection.
    for (auto &network : g_rotation_networks)
        if (strcmp(network.ssid, cfg::kWifiNetworks[next].ssid) == 0)
        {
            network.failed = true;
            network.failed_at = millis();
        }
    if (result == wifi_rotation::Handoff::Restored)
    {
        g_rotation.observe(WiFi.SSID().c_str(), millis());
        network_scanner::request_scan();
        rotation_event("restored");
    }
    else
    {
        g_wifi_index = 0;
        WiFi.setAutoReconnect(true);
        rotation_event("recovery_fallback");
    }
    return true;
}

void setup()
{
    Serial.begin(115200);
    Serial.setDebugOutput(true);
    update_led::begin();
    set_status_led(Led::kBoot);
    delay(2000);
    Serial.println();
#if defined(ESP8266)
    Serial.printf("%sFlatManager ESP8266 starting up...%s\n", kAnsiGreen, kAnsiReset);
#elif defined(ESP32)
    Serial.printf("%sFlatManager ESP32 starting up...%s\n", kAnsiGreen, kAnsiReset);
#endif
    print_reset_info();
    delay(300);

    randomSeed(micros());

    Serial.println("Boot stage: random seed done");

    enable_watchdog();
    Serial.println("Boot stage: watchdog enabled");
    init_status_gpio();
    Serial.println("Boot stage: status LED initialized");
    print_boot_configuration();
    Serial.printf("Firmware: %s build=%s target=%s\n", FM_OTA_VERSION, FM_OTA_BUILD_ID, FM_OTA_TARGET);
    network_scanner::begin();
}

void loop()
{
    service_background();

    if (!connect_wifi())
    {
        g_rotation.lost();
        if (millis() - g_last_wifi_ok_ms > kWifiDownRestartMs)
        {
            Serial.println("Wi-Fi down for more than 5 minutes, restarting device");
            Serial.flush();
            ESP.restart();
        }
        const uint32_t delay_ms = next_backoff_delay_ms();
        Serial.printf("Wi-Fi reconnect backoff: %lu ms\n", static_cast<unsigned long>(delay_ms));
        safe_delay_ms(delay_ms);
        return;
    }

    g_last_wifi_ok_ms = millis();
    g_rotation.observe(WiFi.SSID().c_str(), millis());
    sync_time_if_needed();

    firmware_ota::check();
    upload_scan_report();
    if (maybe_rotate_wifi()) return;
    const PollResult result = wait_for_command_once();
    Serial.printf("Poll result: %s\n", poll_result_name(result));
    if (result == PollResult::kNoCommand || result == PollResult::kProcessed)
    {
        reset_backoff();
        return;
    }

    const uint32_t delay_ms = result == PollResult::kAuthError ? 30000 : next_backoff_delay_ms();
    Serial.printf("Network/auth retry backoff: %lu ms\n", static_cast<unsigned long>(delay_ms));
    safe_delay_ms(delay_ms);
}
