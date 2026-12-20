# ESP Wi-Fi watcher firmware

Independent PlatformIO project for the local D1 Mini ESP32 with ESP32-WROOM-32.
The backend device remains `esp_wroom` in apartment `ESP-WROOM-Local`.
Version `0.2.10` reports application type `wifi-watcher`.

## Local network discovery

The scanner derives its IPv4 subnet, subnet mask, and gateway from the current
Wi-Fi connection. It scans wired and wireless peers reachable in that subnet.
There are no router-model-specific logins, configured gateway addresses, external
subnet scans, device-specific integrations, or absence alarms yet.

A low-priority worker starts a scan when Wi-Fi connects, then every 120 seconds
measured from the previous scan start. A sweep sends an ARP request and an ICMP
echo to each usable address except the ESP itself, allowing 150 ms per address.
Only one sweep runs at a time. A /24 sweep normally takes about 40–50 seconds;
larger subnets can take longer than the interval. Up to 1022 usable addresses
(/22) are supported. Larger or invalid subnets are explicitly skipped rather
than silently truncated. Network/broadcast addresses are excluded.

The scanner does not promise to enumerate every device: sleeping devices,
client isolation, routed networks, and devices that do not answer probes can
limit discovery. A missing reply does not imply failure or theft. Multiple IP
addresses can belong to one physical device, so the address count is not a
physical-device count. MAC addresses are optional when no usable ARP cache entry
is available at the time of collection.

ARP cache entries are not proof that a device is still present. Output separates:

- `icmp`: a matching, checksummed echo reply in this scan.
- `new_arp_entry`: a usable ARP entry appeared during this address's probe window.
- `arp_cache_only`: a cached MAC was observed without fresh confirmation.

`fresh_evidence` is false for cache-only observations. No last-seen history or
absence decisions are inferred from those entries. Optional DNS names are
resolved using PTR questions to the current gateway on UDP port 53. Responses
must match the sender, transaction ID, and question. A missing name is normal.
Names have a 250 ms timeout per address and an eight-second total budget per scan.

## USB output

```bash
cd esp-wifi-watcher
pio device monitor -e esp_wroom
```

The serial port is `/dev/cu.usbserial-59150067121` at 115200 baud. Opening or
closing the monitor can reset this board. Lines starting with `WATCHER ` contain
one JSON object each. Other lines are firmware/network diagnostics.

Events are `scan_start`, `scan_progress`, `host`, `scan_end`, `scan_skipped`,
and `scanner_error`. Correlate records by `scan_id` within one boot; IDs restart
at boot. `scan_start` includes the ESP's own IP, mask, gateway, and resolver.
Host records contain IP, optional MAC and `dns_name`, evidence type, freshness,
and the uptime when the observation was reported. `scan_end` provides completion,
probe errors, counts, duration, and free heap. Incomplete scans must not be used
to infer missing devices. The raw local test capture is Git-ignored under `logs/`.

Scan observations remain visible over USB and are also sent to the authenticated
HTTPS endpoint `/api/device/wifi-scans`. Firmware/application/Wi-Fi/IP reporting
remains active separately. Admin > Wi-Fi Watcher displays snapshot history,
IP addresses, names, MACs, evidence, and last confirmed report times.

## Command handling and OTA

Relay control and the old two-pulse door command have been removed. GPIO 25 is
not configured or driven. GPIO 2 is initialized as the onboard LED output.
The existing authenticated long poll remains solely for the current backend's
heartbeat/status transport. Incoming commands are acknowledged as `ignored`;
this firmware cannot open a door.

WLAN fallback (five slots), reconnect behavior, TLS, ArduinoOTA, and managed
HTTPS OTA remain available. Discovery pauses during firmware downloads and
restarts on a later scheduled scan if an update fails. A separate worker keeps
scanning independent of the existing long-poll timeout.

## Local configuration and build

`include/secrets.h` contains this device's own name, token, endpoint, OTA credentials,
and five Wi-Fi slots. The priority slot `FM_WIFI_SSID_0` /
`FM_WIFI_PASSWORD_0` is tried first (`Luna-Intern` in this deployment); slots 1–4
retain their previous fallback order. It is excluded from Git. Use
`include/secrets.h.example` as the template for a fresh checkout. Never copy a
production door-opener token. Preserve the existing local token when migrating.

`keys/ota-signing.pem` is excluded from Git and uses the existing signing identity.
The public key in `include/ota_public_key.h` must continue to match the server.
Back up the private key and secrets securely; they are required on a fresh checkout.

```bash
pio run -e esp_wroom
pio run -e esp_wroom -t upload
```

The hardware target deliberately remains `esp_wroom` for managed OTA compatibility.
Application type is embedded in the signed metadata separately from hardware.
OTA matching still uses hardware and device configuration identity. Artifacts are
`.pio/build/esp_wroom/firmware.bin`, `firmware.bin.sig`, and `firmware.json`.
Images contain credentials and must not be published as static assets.

This project owns all its sources, configuration, generated metadata, and build
outputs. It does not include sources or configuration from `../esp/`.

## Host protocol tests

```bash
clang++ -std=c++17 -Wall -Wextra -Werror -fsanitize=address,undefined \
  -I include tests/test_scan_protocol.cpp -o /tmp/test-scan-protocol
/tmp/test-scan-protocol
```

Tests cover subnet limits, PTR response fixtures, truncated and malformed DNS
packets, compression loops, and ICMP checksums. Hardware validation additionally
checks complete repeated scans, observed peers, optional names, and backend status.

## Scan uploads and history

Each boot gets a random 128-bit `boot_id`. Reports contain this ID, `scan_id`,
the local IP, subnet mask, gateway, SSID, completion/probe statistics, and host
observations. The device token determines the owner; device IDs are not supplied
in the payload. A full snapshot is uploaded between long polls using strict CA
validation. Only the latest unsent snapshot is held in RAM. Transient failures
are retried, with newer snapshots replacing old ones. Reports are capped at 256
observations and about 48 KiB. Truncation sets `complete=false`; it never means
that omitted devices disappeared. Four-hundred-level validation failures are
logged over USB and dropped rather than retried indefinitely.

The API validates subnet scope and sizes, stores snapshots atomically, treats
identical boot/scan retries as idempotent, and retains the latest 100 snapshots
per controller. `GET /api/admin/devices/{device_id}/wifi-scans?limit=100` requires
admin authentication. Received times are assigned by the server, not trusted
from the device. Scan snapshots are grouped by their network metadata; the local
test inventory must not be used as the Karlsbad watchlist. Missing-device alerts
and target configuration remain future work.

In the UI, select a controller and scan, search by IP/MAC/name, and distinguish
fresh ping/ARP evidence from cache-only observations. The view polls the latest
scan every 15 seconds and reloads history only when new data arrives. Old or
partial snapshots are visibly marked. No snapshot omission triggers an alarm.

## Managed OTA validation checkpoint

The successful update path was tested without USB from `0.2.8` to `0.2.9`
(release 11). The image signature and device binding were verified before
assignment. The device confirmed the new build and subsequently uploaded a
complete scan with a new boot identity. Production door-opener builds and update
assignments remained unchanged. This checkpoint does not test failure rollback.
The local test result is stored in the Git-ignored `logs/ota-test-result.json`.

## WLAN rotation

The watcher surveys configured visible WLANs after at least five minutes on the
current network, with a completed uploaded snapshot required before departure.
A survey stays associated with the current AP. Only configured SSIDs above
-85 dBm are eligible; duplicate SSIDs count as one network. With M64 as the only
available normal WLAN, the controller stays connected instead of cycling through
missing SSIDs. Surveys are retried about every five minutes; normal long polls
can add up to about one minute of scheduling delay.

`Luna-intern` and `Luna` can be visited in round-robin order. `Zyxel_D1A1` is
recovery-only and remains in the normal connection fallback list, but is never
a planned rotation destination while a normal WLAN works. A controller already
on Zyxel can return to a visible normal WLAN through the rotation policy.

The scanner is held only after its current scan finishes, and pending snapshots
must be uploaded. An authenticated OTA check immediately precedes a planned
switch. No rotation runs during OTA or an unconfirmed boot. A new WLAN must
provide DHCP and API connectivity; failed joins or API checks restore the
previous WLAN and suppress that target for fifteen minutes. If restoration also
fails, the configured fallback connection loop takes over. A new host scan is
requested immediately after a successful transition. WLAN changes briefly
interrupt connectivity; discovery of an alternative alone never forces a switch.

Policy and handoff tests:

```bash
clang++ -std=c++17 -Wall -Wextra -Werror -fsanitize=address,undefined \
  -I include tests/test_wifi_rotation.cpp -o /tmp/test-wifi-rotation
/tmp/test-wifi-rotation
```

Tests cover single-WLAN operation, duplicate SSIDs, Luna round-robin, recovery-only
selection, join/API failure restoration, cooldowns, minimum dwell, upload gating,
and timer rollover. Actual rotation between Luna WLANs still needs a field test.

## Luna-Test-C6-Opener watcher migration

This project also has an `esp32_c6_test` environment for the remote C6 device.
Its hardware target is deliberately unchanged so the currently installed door
firmware can accept the watcher image through managed OTA. The application type
changes to `wifi-watcher` only once the new image reports itself.

The C6 uses its own Git-ignored `include/secrets_c6_device.h`, with the existing
C6 token/name and independently populated WLAN/OTA settings. Build-time selection
is checked against the environment; missing credentials never fall back to WROOM
credentials. The existing public signing key is retained. The C6 uses its RGB LED
on GPIO 8; the old relay GPIO is not configured or driven by watcher firmware.

```bash
pio run -e esp32_c6_test
```

Upload `.pio/build/esp32_c6_test/firmware.bin` and `firmware.bin.sig` together.
Uploading does not install firmware; installation on this remote device is manual.
The default build remains `esp_wroom`. No production S2 target is present here.
