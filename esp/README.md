# ESP Firmware (PlatformIO)

This module contains the firmware project for ESP32-S2 (LOLIN S2 Mini) using PlatformIO.

## Security warning

ESP8266 targets are intentionally removed from the active build configuration.
Do not deploy ESP8266 for FlatManager in production.

Reason: ESP8266 TLS handling in this project relies on certificate fingerprint pinning,
which is operationally weaker and more error-prone than the ESP32-S2 Root CA validation path.
Use ESP32-S2 only.

## Implemented scope

- Project structure (`src`, `include`, `test`)
- PlatformIO build target and toolchain settings for ESP32-S2
- Safe relay GPIO initialization (OFF at boot)
- Wi-Fi reconnect manager
- HTTPS long polling with Root CA validation
- Device bearer authentication headers
- Command parsing (`none` and `open`) with expiration checks
- Relay pulse execution with hard local clamp
- Command-result reporting (`done`, `failed`, `expired`, `ignored`)
- Exponential retry backoff and watchdog servicing
- OTA flashing support with hostname and password

## Supported PlatformIO environments

- `lolin_s2_mini`: ESP32-S2 LOLIN S2 Mini USB/serial upload
- `lolin_s2_mini_ota`: ESP32-S2 LOLIN S2 Mini OTA upload

## RGB status LED

The optional addressable RGB status LED is enabled when `FM_RGB_LED_PIN` is
defined. The `esp32_c6_test` environment uses GPIO 8; the default S2
environments do not enable it.

| Color | State |
| --- | --- |
| 🤍 White | Booting |
| 💙 Blue | Trying to connect to Wi-Fi |
| 🩵 Cyan | Wi-Fi connected; no successful FlatManager response yet |
| 💚 Green | Polling after a successful FlatManager response |
| 💛 Yellow | No command received; briefly waiting before the next poll |
| 🧡 Orange | Poll request failed |
| ❤️ Red | FlatManager authentication failed |
| 🩷 Magenta | Executing the door-opening relay pulses |
| 💙 Pulsing blue | Downloading and writing a firmware update |
| 💜 Pulsing violet | Verifying the downloaded update, then preparing to restart |
| 💚 Three green flashes | New firmware started and confirmed through the API |
| ❤️ Three red flashes | Firmware update failed; the running firmware remains active |

Update pulses vary between low and high brightness without turning fully off.
A separate renderer task keeps the animation running during blocking network and
verification work. Update animations temporarily override normal status colors;
after the three result flashes, the latest normal status is restored. The green
success signal requires a pending OTA boot confirmed through the API; a normal
USB installation does not flash success. Verification can be brief for small images.

## Build and upload

```bash
cd esp
pio run
pio run -e lolin_s2_mini -t upload --upload-port /dev/cu.usbmodem01
pio device monitor -e lolin_s2_mini --port /dev/cu.usbmodem01 --baud 115200
```

## OTA upload

```bash
ESP_OTA_PASSWORD=YOUR_OTA_PASSWORD ESP_HOST_IP=$(ipconfig getifaddr en0) pio run -e lolin_s2_mini_ota -t upload
```

If mDNS does not resolve, override upload host with device IP:

```bash
ESP_OTA_PASSWORD=YOUR_OTA_PASSWORD ESP_HOST_IP=$(ipconfig getifaddr en0) pio run -e lolin_s2_mini_ota -t upload --upload-port 192.168.0.123
```

## Secrets setup

`include/secrets.h` is excluded from git. Create it from the template:

```bash
cp include/secrets.h.example include/secrets.h
```

Fill in at least:

- `FM_DEVICE_NAME`
- `FM_WIFI_SSID_1` / `FM_WIFI_PASSWORD_1`
- `FM_API_BASE_URL`
- `FM_DEVICE_TOKEN`
- `FM_OTA_PASSWORD`

Up to five Wi-Fi networks can be configured. Firmware reports the connected SSID
alongside its version, application type, and local Wi-Fi IP. The admin Devices
page shows these last reported values, which
may be outdated while a device is offline. Older firmware reports no SSID.

## TLS and CA handling

ESP32-S2 uses `include/root_ca.h` with CA validation (`setCACert`).
Renew the Root CA include before expiry using:

```bash
./scripts/update_root_ca.sh
```

The firmware will warn before CA expiry (`FM_ROOT_CA_WARN_BEFORE_DAYS`).

## Managed server OTA

### Release a new version

After changing the firmware, set the central version in `platformio.ini`:

```ini
[common]
firmware_version = 0.2.2
```

Then build for the intended device. Run these commands from the repository root:

```bash
cd esp
# Luna test device (ESP32-C6):
pio run -e esp32_c6_test
# Luna on-site device (LOLIN S2 Mini):
pio run -e lolin_s2_mini
```

The version in `[common]` applies to all boards. Optionally, override it for one
build with `FM_FIRMWARE_VERSION=0.2.3 pio run -e esp32_c6_test`.
Each build also receives a unique build ID. The signing key must be available at
`esp/keys/ota-signing.pem` (relative to the repository root), or selected through
`FM_OTA_SIGNING_KEY`.

1. Open [Admin > Devices](https://experiments.thomaswelsch.de/admin/devices).
2. Under **Publish signed firmware**, select both files from the same build:
   - Test device: `.pio/build/esp32_c6_test/firmware.bin` and `firmware.bin.sig`.
   - On-site device: `.pio/build/lolin_s2_mini/firmware.bin` and `firmware.bin.sig`.
   These paths are relative to the `esp` directory.
3. Click **Upload firmware**. This publishes the release without installing it.
4. In the intended device row, select the uploaded release and click **Install update**.
5. Wait for the device to report the new version and **succeeded**. The device checks
   approximately once a minute; downloading and restarting take additional time.

Images are device-specific because configuration and credentials are still compiled
in. Keep the intended device's secrets configured when building. Upload the application
`firmware.bin`, not a factory/merged image. SSH is not needed for this release flow.

The on-site device first needs the new firmware installed manually, preferably over
USB to include the matching bootloader and partition layout. It can then receive
managed server updates. Door control is temporarily unavailable during an update.

See [OTA.md](OTA.md) for signing-key backup, recovery, security and bootloader rollback
requirements.

## Local Wi-Fi watcher project

The local D1 Mini ESP32 (device `esp_wroom`, apartment `ESP-WROOM-Local`)
has moved to [`../esp-wifi-watcher/`](../esp-wifi-watcher/README.md).
Build its firmware there. This project retains only the S2 and C6 door-opener targets.

The door-opener application type is `door-opener`. Firmware reports its type
and local address as `application_type` and `wifi_ip`. Older firmware may omit
these fields and is displayed as unknown. OTA compatibility checks are unchanged.

The optional priority slot `FM_WIFI_SSID_0` / `FM_WIFI_PASSWORD_0` is tried before
slots 1–4. Local deployment configuration uses `Luna-Intern` in slot 0. Existing
slots retain their previous order. Changing these files affects future builds;
it does not update installed devices automatically. WLAN source files (`*.wifi.txt`)
and populated secret headers are excluded from Git.

## Controller health and relay timing (0.3.0)

The ESP32 loop task subscribes to the task watchdog with panic and reboot enabled.
It resets the timer at progress checkpoints, with 120 seconds allowed between
checkpoints. Managed OTA and ArduinoOTA use 600 seconds while downloading.
Successful writes refresh that window. A broken connection can fail earlier.
Normal deadlines resume after a failed transfer. An installed update restarts
the controller. The previous firmware controls the download of 0.3.0 itself.

The controller reconnects Wi-Fi after three minutes without successful command
polls and requests a reboot after five minutes of failed polling or lost Wi-Fi.
Thresholds are evaluated after attempts finish. The controller persists a restart
limit in NVS and rearms it after five minutes of successful polling. Hard hangs
remain covered by the task watchdog. There is no scheduled reboot.

GPIO 16 on the S2 uses the RMT peripheral for each of the two active-high pulses.
Each waveform fits in hardware memory, ends LOW and lasts at most 3000 ms HIGH.
A one-second pause separates pulses. Startup tests only the OFF level. Failure
of the timer prevents relay activation. The limit applies to the GPIO output.
A welded relay or a failed controller still requires independent hardware protection.

The authenticated firmware report includes uptime, reset cause, restarts since
the initial health-enabled boot, heap statistics, RSSI and task watchdog status.
The API keeps the latest full snapshot and a limited history of earlier boots.
Admin > Devices > Uptime & restarts estimates boot times from server receipt
times and uptime. Only the most recent reset reason survives multiple restarts
between reports. Deploy the API migration and admin UI to display the history.
Earlier servers ignore the optional diagnostics.

Run the hardware-independent tests from the repository root with

```bash
c++ -std=c++17 -Wall -Wextra -Werror -Iesp/include esp/test/controller_test.cpp -o /tmp/fm-controller-test
/tmp/fm-controller-test
```

## Connection recovery (0.3.1)

Command polls and result reports own the network client until the HTTP object
has been destroyed, including failed setup, non-200 responses and disconnects.
A failed or incomplete command transfer is discarded before command processing.
A failed result report never triggers another relay pulse.

After a successful authenticated firmware check or command poll, the controller
remembers the configured Wi-Fi slot and SSID in NVS. No password is added to
this record. An unchanged preference does not trigger a write. The next boot
tries that network first. With no valid record, including the first boot after
upgrading from 0.3.0, the configured order applies. Connection failures still
advance through the configured slots with the existing 30-second timeout.

Run the additional host tests from the repository root with

```bash
c++ -std=c++17 -Wall -Wextra -Werror -Iesp/include esp/test/connection_test.cpp -o /tmp/fm-connection-test
/tmp/fm-connection-test
```
