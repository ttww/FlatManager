#pragma once

#include <Arduino.h>
#include <ArduinoJson.h>
#include <WiFi.h>
#include <WiFiUdp.h>
#include <atomic>
#include <new>
#include <vector>
#include <esp_netif.h>
#include <esp_netif_net_stack.h>
#include <esp_system.h>
#include <lwip/etharp.h>
#include <lwip/sockets.h>
#include <lwip/tcpip.h>
#include "scan_protocol.h"

namespace network_scanner
{
    constexpr uint32_t kIntervalMs = 120000;
    constexpr uint32_t kProbeMs = 150;
    constexpr uint32_t kMaxHosts = 1022;
    constexpr uint32_t kNameBudgetMs = 8000;
    static std::atomic<bool> paused{false};
    // 0 = idle, 1 = host scan, 2 = held for a controlled WLAN transition.
    static std::atomic<uint8_t> activity{0};
    static std::atomic<bool> immediate_scan{false};
    static TaskHandle_t task_handle = nullptr;
    static QueueHandle_t report_queue = nullptr;
    static char boot_id[33] = {};

    inline bool try_hold()
    {
        uint8_t expected = 0;
        return activity.compare_exchange_strong(expected, 2);
    }
    inline void release_hold()
    {
        uint8_t expected = 2;
        activity.compare_exchange_strong(expected, 0);
    }
    inline void request_scan() { immediate_scan.store(true); }
    inline bool has_pending_report() { return report_queue && uxQueueMessagesWaiting(report_queue); }

    inline String *take_report()
    {
        String *report = nullptr;
        if (report_queue) xQueueReceive(report_queue, &report, 0);
        return report;
    }

    inline void retry_report(String *report)
    {
        // A more recent queued snapshot takes precedence over a failed old report.
        if (!report_queue || xQueueSend(report_queue, &report, 0) != pdTRUE) delete report;
    }

    inline void queue_report(JsonDocument &report)
    {
        if (report.overflowed()) return;
        const size_t size = measureJson(report);
        auto *payload = new (std::nothrow) String;
        if (!payload || !payload->reserve(size)) { delete payload; return; }
        serializeJson(report, *payload);
        if (payload->length() != size) { delete payload; return; }
        delete take_report();
        retry_report(payload);
    }

    inline void set_paused(bool value) { paused.store(value); }
    inline uint32_t number(IPAddress ip)
    {
        return uint32_t(ip[0]) << 24 | uint32_t(ip[1]) << 16 | uint32_t(ip[2]) << 8 | ip[3];
    }
    inline IPAddress address(uint32_t ip)
    {
        return IPAddress(ip >> 24, ip >> 16, ip >> 8, ip);
    }
    inline bool connected(uint32_t ip, uint32_t mask, uint32_t gateway, const String &ssid)
    {
        return !paused.load() && WiFi.status() == WL_CONNECTED
            && number(WiFi.localIP()) == ip && number(WiFi.subnetMask()) == mask
            && number(WiFi.gatewayIP()) == gateway && WiFi.SSID() == ssid;
    }
    inline void emit(JsonDocument &report)
    {
        String line;
        serializeJson(report, line);
        Serial.printf("WATCHER %s\n", line.c_str());
    }

    struct ArpLookup
    {
        uint32_t address;
        bool probe;
        bool found = false;
        bool sent = false;
        uint8_t mac[6] = {};
    };

    // All ARP cache and netif operations run on lwIP's own TCP/IP thread.
    inline void arp_callback(void *context)
    {
        auto &lookup = *static_cast<ArpLookup *>(context);
        esp_netif_t *interface = esp_netif_get_handle_from_ifkey("WIFI_STA_DEF");
        if (!interface) return;
        auto *net = static_cast<netif *>(esp_netif_get_netif_impl(interface));
        if (!net || !netif_is_up(net)) return;
        ip4_addr_t ip;
        ip4_addr_set_u32(&ip, htonl(lookup.address));
        eth_addr *mac = nullptr;
        const ip4_addr_t *cached = nullptr;
        if (etharp_find_addr(net, &ip, &mac, &cached) >= 0)
        {
            lookup.found = true;
            memcpy(lookup.mac, mac->addr, 6);
        }
        if (lookup.probe) lookup.sent = etharp_request(net, &ip) == ERR_OK;
    }

    struct Host
    {
        bool icmp = false;
        bool arp = false;
        bool fresh_arp = false;
        uint8_t mac[6] = {};
    };

    inline void receive_echoes(int socket, uint16_t id, const scan_protocol::Range &range,
                               std::vector<Host> &hosts)
    {
        uint8_t packet[256];
        sockaddr_in from{};
        socklen_t from_size = sizeof(from);
        for (unsigned n = 0; n < 32; ++n)
        {
            const int size = recvfrom(socket, packet, sizeof(packet), MSG_DONTWAIT,
                                      reinterpret_cast<sockaddr *>(&from), &from_size);
            if (size < 0) break;
            if (size < 28 || (packet[0] >> 4) != 4) continue;
            const size_t header = (packet[0] & 15) * 4;
            if (header < 20 || header + 12 > static_cast<size_t>(size) || packet[9] != IPPROTO_ICMP)
                continue;
            const uint8_t *echo = packet + header;
            const uint16_t sequence = scan_protocol::read16(echo + 6);
            if (echo[0] != 0 || echo[1] != 0 || scan_protocol::read16(echo + 4) != id
                || !sequence || sequence > range.hosts
                || ntohl(from.sin_addr.s_addr) != range.network + sequence
                || memcmp(echo + 8, "FMW1", 4) != 0
                || scan_protocol::checksum(echo, size - header) != 0) continue;
            hosts[sequence - 1].icmp = true;
        }
    }

    inline std::string hostname(uint32_t ip, IPAddress gateway, uint32_t started)
    {
        std::string result;
        if (!number(gateway) || millis() - started >= kNameBudgetMs || paused.load()) return result;
        WiFiUDP udp;
        if (!udp.begin(0)) return result;
        const uint16_t id = esp_random();
        const std::string question = scan_protocol::reverse_name(ip);
        const auto packet = scan_protocol::ptr_question(id, question);
        if (!udp.beginPacket(gateway, 53)) return result;
        udp.write(packet.data(), packet.size());
        if (!udp.endPacket()) return result;
        const uint32_t sent = millis();
        while (millis() - sent < 250 && millis() - started < kNameBudgetMs && !paused.load())
        {
            const int size = udp.parsePacket();
            if (size)
            {
                uint8_t response[512];
                if (udp.remoteIP() == gateway && udp.remotePort() == 53 && size <= 512)
                {
                    const int bytes = udp.read(response, sizeof(response));
                    if (bytes > 0 && scan_protocol::ptr_answer(response, bytes, id, question, result))
                        break;
                }
                else while (udp.available()) udp.read();
            }
            vTaskDelay(pdMS_TO_TICKS(10));
        }
        return result;
    }

    inline void scan(uint32_t scan_id)
    {
        const uint32_t local = number(WiFi.localIP()), mask = number(WiFi.subnetMask());
        const IPAddress gateway = WiFi.gatewayIP();
        const String ssid = WiFi.SSID();
        scan_protocol::Range range;
        JsonDocument report;
        report["event"] = "scan_start";
        report["scan_id"] = scan_id;
        report["local_ip"] = address(local).toString();
        report["subnet_mask"] = address(mask).toString();
        report["gateway"] = gateway.toString();
        report["name_resolver"] = gateway.toString();
        if (!scan_protocol::subnet(local, mask, kMaxHosts, range))
        {
            report["event"] = "scan_skipped";
            report["reason"] = "unsupported_subnet_or_more_than_1022_hosts";
            emit(report);
            return;
        }
        report["candidate_addresses"] = range.hosts;
        emit(report);
        JsonDocument upload;
        upload["boot_id"] = boot_id;
        upload["scan_id"] = scan_id;
        upload["local_ip"] = address(local).toString();
        upload["subnet_mask"] = address(mask).toString();
        upload["gateway"] = gateway.toString();
        upload["wifi_ssid"] = ssid;
        JsonArray observations = upload["hosts"].to<JsonArray>();
        bool truncated = false;
        std::vector<Host> hosts(range.hosts);
        const uint32_t started = millis();
        const int socket = lwip_socket(AF_INET, SOCK_RAW, IPPROTO_ICMP);
        if (socket < 0)
        {
            report.clear(); report["event"] = "scan_end"; report["scan_id"] = scan_id;
            report["complete"] = false; report["reason"] = "icmp_socket_failed";
            emit(report);
            return;
        }
        sockaddr_in source{};
        source.sin_family = AF_INET;
        source.sin_addr.s_addr = htonl(local);
        bool complete = bind(socket, reinterpret_cast<sockaddr *>(&source), sizeof(source)) == 0;
        const uint16_t id = esp_random();
        uint32_t probed = 0, errors = 0;
        for (uint32_t i = 1; complete && i <= range.hosts; ++i)
        {
            if (!connected(local, mask, number(gateway), ssid)) { complete = false; break; }
            const uint32_t target = range.network + i;
            if (target == local) continue;
            ArpLookup before{target, true};
            if (tcpip_callback_wait(arp_callback, &before) != ERR_OK || !before.sent) ++errors;
            uint8_t echo[12] = {8, 0, 0, 0, 0, 0, 0, 0, 'F', 'M', 'W', '1'};
            scan_protocol::write16(echo + 4, id);
            scan_protocol::write16(echo + 6, i);
            scan_protocol::write16(echo + 2, scan_protocol::checksum(echo, sizeof(echo)));
            sockaddr_in destination{};
            destination.sin_family = AF_INET;
            destination.sin_addr.s_addr = htonl(target);
            if (sendto(socket, echo, sizeof(echo), 0,
                       reinterpret_cast<sockaddr *>(&destination), sizeof(destination)) != sizeof(echo))
                ++errors;
            const uint32_t sent = millis();
            do
            {
                receive_echoes(socket, id, range, hosts);
                vTaskDelay(pdMS_TO_TICKS(10));
            } while (millis() - sent < kProbeMs && connected(local, mask, number(gateway), ssid));
            ArpLookup after{target, false};
            if (tcpip_callback_wait(arp_callback, &after) != ERR_OK) ++errors;
            Host &host = hosts[i - 1];
            host.arp = after.found;
            host.fresh_arp = after.found && !before.found;
            if (after.found) memcpy(host.mac, after.mac, 6);
            ++probed;
            if (probed % 64 == 0)
            {
                report.clear(); report["event"] = "scan_progress"; report["scan_id"] = scan_id;
                report["probed"] = probed; report["candidate_addresses"] = range.hosts;
                emit(report);
            }
        }
        receive_echoes(socket, id, range, hosts);
        lwip_close(socket);
        const uint32_t names_started = millis();
        unsigned found = 0, confirmed = 0;
        for (uint32_t i = 1; i <= range.hosts; ++i)
        {
            const Host &host = hosts[i - 1];
            if (range.network + i == local || (!host.arp && !host.icmp)) continue;
            const bool fresh = host.icmp || host.fresh_arp;
            std::string name;
            if (connected(local, mask, number(gateway), ssid))
                name = hostname(range.network + i, gateway, names_started);
            report.clear(); report["event"] = "host"; report["scan_id"] = scan_id;
            report["ip"] = address(range.network + i).toString();
            report["observed_at_uptime_ms"] = millis();
            report["icmp_reply"] = host.icmp;
            report["fresh_evidence"] = fresh;
            report["evidence"] = host.icmp ? "icmp" : host.fresh_arp ? "new_arp_entry" : "arp_cache_only";
            if (host.arp)
            {
                char mac[18];
                snprintf(mac, sizeof(mac), "%02x:%02x:%02x:%02x:%02x:%02x", host.mac[0],
                         host.mac[1], host.mac[2], host.mac[3], host.mac[4], host.mac[5]);
                report["mac"] = mac;
            }
            else report["mac"] = nullptr;
            if (!name.empty()) report["dns_name"] = name;
            else report["dns_name"] = nullptr;
            emit(report);
            if (observations.size() < 256 && !truncated)
            {
                JsonObject item = observations.add<JsonObject>();
                for (const char *key : {"ip", "mac", "dns_name", "evidence"})
                    item[key] = report[key];
                if (measureJson(upload) > 47 * 1024)
                {
                    observations.remove(observations.size() - 1);
                    truncated = true;
                }
            }
            else truncated = true;
            ++found;
            if (fresh) ++confirmed;
        }
        report.clear(); report["event"] = "scan_end"; report["scan_id"] = scan_id;
        report["complete"] = complete && !errors && connected(local, mask, number(gateway), ssid);
        report["probed"] = probed; report["probe_errors"] = errors;
        report["found"] = found; report["fresh"] = confirmed;
        report["duration_ms"] = millis() - started;
        report["free_heap"] = ESP.getFreeHeap();
        emit(report);
        upload["complete"] = report["complete"].as<bool>() && !truncated;
        upload["truncated"] = truncated;
        upload["probed"] = probed;
        upload["probe_errors"] = errors;
        upload["duration_ms"] = millis() - started;
        queue_report(upload);
    }

    inline void worker(void *)
    {
        uint32_t scan_id = 0, last_scan = 0;
        bool first = true;
        while (true)
        {
            if (!paused.load() && WiFi.status() == WL_CONNECTED
                && (first || immediate_scan.load() || millis() - last_scan >= kIntervalMs))
            {
                uint8_t expected = 0;
                if (!activity.compare_exchange_strong(expected, 1))
                {
                    vTaskDelay(pdMS_TO_TICKS(100));
                    continue;
                }
                first = false;
                immediate_scan.store(false);
                last_scan = millis();
                scan(++scan_id);
                activity.store(0);
            }
            vTaskDelay(pdMS_TO_TICKS(1000));
        }
    }

    inline void begin()
    {
        if (!report_queue) report_queue = xQueueCreate(1, sizeof(String *));
        if (!report_queue)
        {
            Serial.println("WATCHER {\"event\":\"scanner_error\",\"reason\":\"report_queue_failed\"}");
            return;
        }
        uint8_t random[16];
        esp_fill_random(random, sizeof(random));
        for (size_t i = 0; i < sizeof(random); ++i) snprintf(boot_id + i * 2, 3, "%02x", random[i]);
        if (!task_handle && xTaskCreate(worker, "wifi-scanner", 6144, nullptr, 1, &task_handle) != pdPASS)
            Serial.println("WATCHER {\"event\":\"scanner_error\",\"reason\":\"task_allocation_failed\"}");
    }
}
