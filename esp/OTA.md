# Managed HTTPS firmware updates

FlatManager supports device-initiated OTA downloads from its existing HTTPS API.
No inbound port forwarding to the device is needed. The local ArduinoOTA upload
path remains available for initial installation and recovery.

## Build and publish

Keep `include/secrets.h` and, for the C6 test board,
`include/secrets_test_device.h` configured for the intended device. Configuration
is still compiled into each image. Builds are bound to a SHA-256 identifier of
the device bearer token, so images cannot be assigned across devices or boards.
A token rotation requires a new matching build and initial provisioning.

Set the central version under `[common]` in `platformio.ini`:

```ini
[common]
firmware_version = 0.2.2
```

```bash
cd esp
pio run -e esp32_c6_test
# Production board:
pio run -e lolin_s2_mini
```

`FM_FIRMWARE_VERSION` optionally overrides the configured version for one build,
for example `FM_FIRMWARE_VERSION=0.2.3 pio run -e esp32_c6_test`.

Both hardware environments pin pioarduino 55.03.37 (Arduino 3.3.7) so they use the
same framework and bootloader tooling.

Each build embeds its version, random build UUID, hardware target and device
configuration identifier. The build creates these files in `.pio/build/<environment>/`:

- `firmware.bin`: application image, containing device secrets.
- `firmware.bin.sig`: detached RSA-3072 / PKCS#1 v1.5 SHA-256 signature.
- `firmware.json`: build identity for reference.

In Admin > Devices, upload the binary and signature together. The server verifies
the signature and reads identity from the signed binary itself. Uploading does not
start an installation. Select a matching release in the device row and click
**Install update**. Available releases include older builds, allowing an explicit
operator-controlled downgrade. Version strings are display labels; build UUIDs
identify images unambiguously.

The device checks approximately once a minute, between long polls. Network errors
can delay checks. A queued update can be cancelled in the UI. During a queued or
active update, new door opening requests are refused without consuming a guest
access-code use. An update cannot be queued while a live door command is pending.

The update downloads to the inactive OTA application slot. Before activation, the
device verifies image size, SHA-256, RSA signature, embedded hardware/configuration
identity and build UUID. TLS certificate validation is mandatory on this path;
there is no insecure TLS fallback and redirects are not followed. Update failures
are reported and not retried automatically. An administrator may explicitly retry.
The UI only changes the installed build after the device reports that build.

## Signing key

The initial private key is stored locally at `keys/ota-signing.pem` (Git ignored,
mode 0600). **Back this key up securely.** It is not uploaded to the server.
`FM_OTA_SIGNING_KEY` can select an alternative private key path. A build without a
key is allowed for local USB use, but cannot be published without a valid signature.

The corresponding public key is stored in `include/ota_public_key.h` and
`api/src/flatmanager_api/ota-public.pem`. Keep these public keys in sync. Generating
a replacement private key alone makes future updates incompatible with already
installed devices; key rotation needs an explicit migration release.

Firmware images contain secrets and must not be put in a public static directory.
The API stores them under `FIRMWARE_DIR` (default `./data/firmware`, inside the
existing persistent Docker data volume). Only the assigned, authenticated device
can download its selected image. Reverse proxies must allow multipart uploads
slightly larger than the binary; the API accepts application images up to 4 MiB.

## Initial installation and recovery

```bash
cd esp
pio run -e esp32_c6_test -t upload --upload-port /dev/cu.usbmodem101
# Use the production board's actual USB port when installing on site:
pio run -e lolin_s2_mini -t upload --upload-port /dev/cu.usbmodem01
```

The initial installation must include a partition layout with two sufficiently
large OTA app slots and `otadata`. Managed OTA changes only the application image;
it does not replace the partition table, bootloader or configuration storage.
Existing devices need an initial USB or local ArduinoOTA installation before they
can report versions and accept managed updates. If their partition layout or
bootloader needs changing, use USB.

Automatic crash rollback depends on the bootloader being built with
`CONFIG_BOOTLOADER_APP_ROLLBACK_ENABLE`. The application confirms a pending image
after a successful authenticated firmware report. If the API remains unreachable
for three minutes while the main loop can run, it requests rollback; the existing
five-minute Wi-Fi restart also causes unconfirmed images to roll back. Validate
bootloader support on the actual installed device, especially when updating an
older unit through ArduinoOTA. Application signing here does not enable hardware
Secure Boot or change eFuses.

## API

- `GET /api/admin/firmware`: list releases (admin).
- `POST /api/admin/firmware`: multipart `file` and `signature` (admin).
- `POST /api/admin/devices/{device_id}/firmware/{release_id}`: queue update (admin).
- `DELETE /api/admin/devices/{device_id}/firmware`: cancel queued update (admin).
- `POST /api/device/firmware`: report identity and update state (device bearer).
- `GET /api/device/firmware/{release_id}/binary`: authorized image download.

The existing device summary endpoint exposes the last reported version, build,
hardware/configuration identity, report timestamp, selected release and update
status/error. Firmware reporting extends the protocol without changing the door
command response, so older firmware can continue polling unchanged.
