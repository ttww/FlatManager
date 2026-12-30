#pragma once

#include <Update.h>
#include <string>
#include <mbedtls/base64.h>
#include <mbedtls/md.h>
#include <mbedtls/pk.h>
#include <esp_app_desc.h>
#include <esp_ota_ops.h>
#include "ota_build.h"
#include "ota_public_key.h"

namespace firmware_ota
{
    static uint32_t last_check = 0;
    static bool checked = false;

    bool verify_signature(const unsigned char *digest, const String &signature)
    {
        unsigned char decoded[384];
        size_t length = 0;
        if (mbedtls_base64_decode(decoded, sizeof(decoded), &length,
                                 reinterpret_cast<const unsigned char *>(signature.c_str()),
                                 signature.length()) != 0 || length != sizeof(decoded))
            return false;
        mbedtls_pk_context key;
        mbedtls_pk_init(&key);
        int result = mbedtls_pk_parse_public_key(&key,
            reinterpret_cast<const unsigned char *>(kOtaPublicKey), sizeof(kOtaPublicKey));
        if (result == 0)
            result = mbedtls_pk_verify(&key, MBEDTLS_MD_SHA256, digest, 32, decoded, length);
        mbedtls_pk_free(&key);
        return result == 0;
    }

    // Firmware transport always validates the CA; no insecure fallback or redirects.
    bool report(const char *state, int release_id, const char *error, JsonDocument &response)
    {
        WiFiClientSecure client;
        client.setCACert(kRootCa);
        client.setHandshakeTimeout(15);
        HTTPClient http;
        const String url = build_url("/api/device/firmware");
        if (!url.startsWith("https://") || !http.begin(client, url))
            return false;
        http.setTimeout(15000);
        http.addHeader("Authorization", make_authorization_header());
        http.addHeader("Content-Type", "application/json");
        JsonDocument payload;
        payload["version"] = FM_OTA_VERSION;
        payload["build_id"] = FM_OTA_BUILD_ID;
        payload["target"] = FM_OTA_TARGET;
        payload["config_id"] = FM_OTA_CONFIG_ID;
        payload["application_type"] = FM_OTA_APPLICATION_TYPE;
        payload["wifi_ip"] = WiFi.localIP().toString();
        const String ssid = WiFi.SSID();
        if (ssid.length()) payload["wifi_ssid"] = ssid;
        health::report(payload["diagnostics"].to<JsonObject>());
        payload["status"] = state;
        if (release_id) payload["release_id"] = release_id;
        if (error) payload["error"] = error;
        String body;
        serializeJson(payload, body);
        const int status = http.POST(body);
        bool ok = false;
        if (status == 200)
        {
            StreamString reply;
            ok = controller_http::readBody(http, reply) && !deserializeJson(response, reply.c_str());
        }
        http.end();
        health::progress();
        return ok;
    }

    bool download(JsonObject update, String &error)
    {
        const size_t expected_size = update["byte_size"] | 0;
        const String expected_hash = update["sha256"] | "";
        const String signature = update["signature"] | "";
        const String path = update["path"] | "";
        if (!path.startsWith("/api/device/firmware/") || expected_hash.length() != 64 || !expected_size)
        {
            error = "Invalid update manifest";
            return false;
        }
        WiFiClientSecure client;
        client.setCACert(kRootCa);
        client.setHandshakeTimeout(15);
        client.setTimeout(15000);
        HTTPClient http;
        const String url = build_url(path.c_str());
        if (!url.startsWith("https://") || !http.begin(client, url))
        {
            error = "Cannot initialize HTTPS download";
            return false;
        }
        http.setTimeout(15000);
        http.addHeader("Authorization", make_authorization_header());
        if (http.GET() != 200 || http.getSize() != static_cast<int>(expected_size))
        {
            error = "Firmware download failed or size differs";
            http.end();
            return false;
        }
        WiFiClient *stream = http.getStreamPtr();
        if (!stream)
        {
            error = "Firmware connection lost before download";
            http.end();
            return false;
        }
        if (!Update.begin(expected_size, U_FLASH))
        {
            error = Update.errorString();
            http.end();
            return false;
        }
        mbedtls_md_context_t hash;
        mbedtls_md_init(&hash);
        mbedtls_md_setup(&hash, mbedtls_md_info_from_type(MBEDTLS_MD_SHA256), 0);
        mbedtls_md_starts(&hash);
        unsigned char buffer[2048];
        size_t received = 0;
        std::string metadata_window;
        bool metadata_matches = false;
        uint32_t last_data = millis();
        health::progress();
        while (received < expected_size && millis() - last_data < recovery::kDownloadMs)
        {
            const int available = stream->available();
            if (available < 0) break;
            if (available > 0)
            {
                const size_t count = stream->readBytes(buffer,
                    std::min(sizeof(buffer), std::min(static_cast<size_t>(available), expected_size - received)));
                if (!count) break;
                if (!metadata_matches)
                {
                    metadata_window.append(reinterpret_cast<const char *>(buffer), count);
                    size_t start = metadata_window.find("FMOTA_META_BEGIN{");
                    while (start != std::string::npos)
                    {
                        const size_t end = metadata_window.find("FMOTA_META_END", start + 16);
                        if (end == std::string::npos) break;
                        JsonDocument metadata;
                        const std::string json = metadata_window.substr(start + 16, end - start - 16);
                        if (!deserializeJson(metadata, json.c_str()))
                            metadata_matches = String(metadata["target"] | "") == FM_OTA_TARGET
                                && String(metadata["config_id"] | "") == FM_OTA_CONFIG_ID
                                && String(metadata["build_id"] | "") == String(update["build_id"] | "");
                        if (metadata_matches) break;
                        start = metadata_window.find("FMOTA_META_BEGIN{", start + 16);
                    }
                    if (metadata_window.size() > 4096)
                        metadata_window.erase(0, metadata_window.size() - 1024);
                }
                mbedtls_md_update(&hash, buffer, count);
                if (Update.write(buffer, count) != count) break;
                received += count;
                last_data = millis();
                health::progress();
            }
            else if (!http.connected()) break;
            delay(1);
        }
        update_led::show(update_led::Animation::kVerifying);
        unsigned char digest[32];
        mbedtls_md_finish(&hash, digest);
        mbedtls_md_free(&hash);
        http.end();
        char actual_hash[65];
        for (size_t i = 0; i < 32; ++i) snprintf(actual_hash + 2 * i, 3, "%02x", digest[i]);
        if (received != expected_size || !metadata_matches || expected_hash != actual_hash || !verify_signature(digest, signature))
        {
            Update.abort();
            error = "Incomplete image, incompatible metadata, SHA-256 mismatch or invalid signature";
            return false;
        }
        if (!Update.end())
        {
            error = Update.errorString();
            return false;
        }
        return true;
    }

    void check()
    {
        // Retain the signed metadata marker in the linked application image.
        asm volatile("" : : "r"(kFirmwareMetadata) : "memory");
        const esp_partition_t *running = esp_ota_get_running_partition();
        esp_ota_img_states_t state;
        if (millis() > 180000 && esp_ota_get_state_partition(running, &state) == ESP_OK
            && state == ESP_OTA_IMG_PENDING_VERIFY)
        {
            Serial.println("Updated firmware could not confirm API connectivity; rolling back");
            esp_ota_mark_app_invalid_rollback_and_reboot();
        }
        if (checked && millis() - last_check < 60000) return;
        checked = true;
        last_check = millis();
        JsonDocument response;
        if (!report("idle", 0, nullptr, response)) return;
        remember_working_wifi();
        if (esp_ota_get_state_partition(running, &state) == ESP_OK && state == ESP_OTA_IMG_PENDING_VERIFY)
        {
            const esp_err_t result = esp_ota_mark_app_valid_cancel_rollback();
            Serial.printf("OTA boot confirmation result=%d\n", static_cast<int>(result));
            update_led::show(result == ESP_OK ? update_led::Animation::kSuccess
                                             : update_led::Animation::kFailure);
        }
        JsonObject update = response["update"].as<JsonObject>();
        if (update.isNull()) return;
        const int release_id = update["release_id"] | 0;
        JsonDocument ack;
        update_led::show(update_led::Animation::kDownloading);
        if (!report("downloading", release_id, nullptr, ack))
        {
            update_led::show(update_led::Animation::kFailure);
            return;
        }
        String error;
        Serial.printf("Firmware update: release=%d\n", release_id);
        health::setDownloading(true);
        const bool installed = download(update, error);
        health::setDownloading(false);
        if (!installed)
        {
            update_led::show(update_led::Animation::kFailure);
            Serial.printf("Firmware update failed: %s\n", error.c_str());
            report("failed", release_id, error.c_str(), ack);
            return;
        }
        report("rebooting", release_id, nullptr, ack);
        Serial.println("Firmware verified and installed; restarting");
        Serial.flush();
        ESP.restart();
    }
}
