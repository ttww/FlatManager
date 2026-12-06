# FlatManager

**Secure, QR-based guest access for smart doors**

FlatManager is a complete door access solution for short-term guests. Guests scan a QR code, enter a time-limited access code, and instantly open the door via a secure HTTPS connection to an ESP32-S2 device connected to a relay that triggers the door opener contact.
Check the [full documentation](docs/USER_DOCUMENTATION.md).


## Key Features

- 🔐 **Secure**: HTTPS-only, hashed access codes, device tokens, rate limiting, complete audit logs
- 📱 **Guest-Friendly**: QR codes link directly to multilingual code-entry page (17+ languages)
- 🚪 **Reliable**: Long-poll connection ensures device is always reachable; manual override for emergencies
- 📊 **Observable**: Admin dashboard shows real-time device status, command tracking, access logs
- 🏗️ **Simple**: SQLite database, single Docker Compose setup, no external dependencies

## Architecture

```
Guest → QR Code → Web Form (HTTPS)
                 ↓
         Backend API (FastAPI)
         ├─ Validates code
         ├─ Creates command
         └─ Logs access
                 ↓
         ESP32-S2 Device (Long Poll)
         ├─ Waits for command
         └─ Triggers relay
```

The ESP32-S2 is **never publicly reachable** — it only initiates outbound HTTPS connections to the server.

---

## Quick Start

### Prerequisites
- Docker & Docker Compose
- Domain with HTTPS (Let's Encrypt recommended)
- ESP32-S2 (LOLIN S2 Mini) with WiFi connectivity

### Build & Run

```bash
# Build and start all services
make prod-upd

# Or manually:
VITE_API_BASE_URL=https://your-domain.com make build upd
```

Services run on:
- Admin UI: `https://your-domain.com/admin/`
- Guest UI: `https://your-domain.com/guest/`
- API: `https://your-domain.com/api/`
- API Docs: `https://your-domain.com/api/docs`

---

## Guest Experience

The typical flow for a short-term guest (Airbnb, holiday flat, etc.):

1. **Before check-in** the host generates a QR code in the admin dashboard and shares it — printed on a welcome card, sent by message, or included in the booking confirmation.
2. **On arrival** the guest scans the code with their phone camera. No app required.
3. The browser opens directly to the door-open form, apartment ID already filled in.
4. The guest enters their time-limited access code and taps **Open Door**.
5. The backend validates the code, sends a command to the ESP device over a persistent HTTPS connection, and the relay triggers the door opener immediately.

<p align="center">
        <img src="docs/screenshots/guest-00-qr.png" width="250" alt="Admin QR code modal — scanning opens the guest form pre-filled with the apartment ID">
        <br><em>The admin generates a per-apartment QR code. Scanning it opens the guest form with the apartment pre-filled.</em>
</p>

![Guest Entry Form](docs/screenshots/guest-01-open-form.png)

They enter their code, press "Open Door", and see:
- ✅ **Success** → door opens, confirmation message shown.
- ❌ **Denied** → code invalid, expired, or not yet valid.
- ⏱️ **Timeout** → device unreachable; retry or contact host.

---

## Admin Dashboard

Admins manage **access codes**, **devices**, and monitor **commands & logs**:

![Admin Access Codes](docs/screenshots/admin-02-codes.png)

Features:
- Create time-limited access codes with optional booking info
- Provision and rotate device tokens
- View real-time device online/offline status
- Track all access attempts and manual opens
- Generate **QR codes** per apartment for sharing

---

## Built Device Example

FlatManager includes complete hardware design and 3D models for building your own door opener device:

**Circuit Diagram (ESP32 relay configuration):**

<p align="center">
  <img src="docs/images/circuit_esp32.png" width="500" alt="ESP32 relay wiring diagram for door opener">
</p>

**Assembled Device (internal view):**

<p align="center">
  <img src="docs/images/opener_device_inside.jpg" width="500" alt="Interior of assembled door opener device">
</p>

**3D-Printable Housing:**



The device enclosure is available as a 3D model:
- **STL format**: [docs/models/DoorOpener v3.stl](docs/models/DoorOpener%20v3.stl) — Ready for any 3D printer
- **3MF format**: [docs/models/DoorOpener v3.3mf](docs/models/DoorOpener%20v3.3mf) — With material and color metadata

Designed for compact wall mounting on standard door frames with integrated relay and ESP32 device housing.

---

## Full Documentation

For detailed setup, configuration, troubleshooting, deployment guides, and hardware documentation, see:

📖 **[User Documentation](docs/USER_DOCUMENTATION.md)** — Complete step-by-step guide with screenshots, hardware info, and 3D models

---

## Project Structure

```
.
├── api/                 # FastAPI backend (Python)
│   ├── src/             # Application code
│   └── migrations/      # Database migrations (Alembic)
├── admin-ui/            # Admin dashboard (React + TypeScript)
├── guest-ui/            # Guest code-entry pages (React + TypeScript)
├── esp/                 # Device firmware (PlatformIO)
├── docker-compose.yml   # Full stack orchestration
└── docs/                # User documentation & screenshots
```

---

## Security Principles

- ✅ HTTPS end-to-end (no plaintext over network)
- ✅ Access codes hashed with PEPPER + SHA256
- ✅ Device tokens are strong random values
- ✅ ESP device never publicly exposed (outbound only)
- ✅ Rate limiting per IP + per apartment
- ✅ Neutral error messages (no apartment enumeration)
- ✅ Complete access audit logs
- ✅ Short-lived commands (10 seconds default)
- ✅ Bounded relay pulse (server-side + device-side limits)

## Database Choice

FlatManager intentionally uses SQLite for this deployment profile.

- Expected request volume is low to moderate and does not justify PostgreSQL operational overhead.
- PostgreSQL is considered overkill for this application unless usage patterns change significantly.

---

## Deployment

### Local Development
```bash
make up
```

### Production (with HTTPS domain)
```bash
VITE_API_BASE_URL=https://your-domain.com make build upd
```

Requires:
1. Nginx vhost configured (see `docs/USER_DOCUMENTATION.md`)
2. Let's Encrypt certificates in place
3. `.env` file with secrets (not committed to git)

### Clean Docker Build
```bash
./build-clean.sh
```
Removes old images and build cache to ensure no secrets are baked in.

---

## Configuration

Key environment variables (`api/.env`):

Generate strong random values with `openssl rand -hex 32`.

```env
ADMIN_TOKEN=your-secure-token
SECURITY_PEPPER=random-32-char-string
DOCS_URL=/api/docs
DEFAULT_OPEN_DURATION_MS=1500
LOCKOUT_FAILED_ATTEMPTS_THRESHOLD=5
```

See `api/.env.example` for all options.

### Separate domains for Admin and Guest

Admin UI and Guest UI can run on different hostnames, e.g. `https://admin.example.com/admin/` and `https://guest.example.com/guest/`.

- The `VITE_*` variables are build-time arguments baked into the UIs, not runtime variables. Rebuild after changing them.
- Leave `VITE_API_BASE_URL` empty so each UI calls the API on its own origin (no CORS needed). `make prod-upd` does this.
- Set `VITE_GUEST_BASE_URL` (default in the `Makefile`) to the guest host; it is used for the QR codes in the admin dashboard:

```bash
VITE_GUEST_BASE_URL=https://guest.example.com make prod-upd
```

The guest host's Nginx must proxy the guest UI and **only** the guest API (keeps `/api/admin/` unreachable there):

```nginx
location /guest/ {
    proxy_pass http://127.0.0.1:8081;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
}

location /api/guest/ {
    proxy_pass http://127.0.0.1:8000;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
}
```

Notes:
- `docker-compose.yml` binds the container ports to `127.0.0.1`, so they are only reachable through the host Nginx.
- The API trusts `X-Forwarded-*` headers only from `FORWARDED_ALLOW_IPS` (default `127.0.0.1`). If Nginx reaches the container via the Docker bridge, set it in `api/.env` to that gateway address (e.g. `172.18.0.1`); otherwise signed background-image URLs are generated with `http://`. Avoid `*` unless the API port is not reachable from outside.
- If you set `VITE_API_BASE_URL` to a different host instead, add the UI origins to `CORS_ALLOWED_ORIGINS` in `api/.env`.

### Manager portal

The separate `manager-ui` container listens on `127.0.0.1:7980`. It lets a manager
manage the door codes for one flat and request a manual opener pulse. It does not
provide a close/lock action or detect the physical door position. The portal shows
the selected door (the flat's lowest-ID device) and disables opening if no device
is assigned. If the selection changes, refresh the portal before opening.

Set `MANAGER_UI_ORIGIN=https://manager.example.com` in `api/.env` to the exact
HTTPS origin (no trailing slash), then rebuild and restart the services. On that
origin, configure the HTTPS reverse proxy to forward `/manager/` to
`http://127.0.0.1:7980` and `/api/manager/` to `http://127.0.0.1:8000`. Both
paths must use the same origin; do not expose `/api/admin/` on the manager host.
For example:

```nginx
location = /manager { return 308 /manager/; }
location /manager/ {
    proxy_pass http://127.0.0.1:7980;
    proxy_set_header Host $host;
}
location /api/manager/ {
    proxy_pass http://127.0.0.1:8000;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
}
```

In the admin UI, create a manager under **Managers**, select a flat and expiry,
then securely share the one-time displayed key. **Open Manager UI** links to the
configured manager origin. Each manager needs a separate key.
Renewing extends its expiry; disabling or recreating a key invalidates existing
sessions. Recreating a key also invalidates the old key. Removed managers remain
visible for audit purposes. Browser sessions last at most eight hours and never
longer than the manager's access. Manager keys can also be sent as bearer tokens
to `/api/manager/` for integrations. Keep them out of URLs, logs and source code.
Changing `SECURITY_PEPPER` invalidates existing manager keys and sessions; recreate
the keys after changing it.

The **Activity** view records logins, API access, code operations and open requests.
Command status confirms only the device's report, not physical door movement.
Authentication failures are rate-limited by client IP; configure trusted proxy IPs
as described in [API deployment notes](api/DEPLOYMENT_NOTES.md).

---

## Device Setup (ESP32-S2 in esp/)

Security warning: ESP8266 targets are removed from active setup guidance and should not be used for new deployments due to weaker TLS handling in this project.

Currently configured boards in `esp/platformio.ini`:

| Environment | Board | Upload |
|---|---|---|
| `lolin_s2_mini` | ESP32-S2 LOLIN S2 Mini | USB/serial |
| `lolin_s2_mini_ota` | ESP32-S2 LOLIN S2 Mini | OTA |

Configure your secrets in `esp/include/secrets.h`:

```cpp
#define FM_DEVICE_NAME "front-door"
#define FM_WIFI_SSID_1 "YourPrimaryNetwork"
#define FM_WIFI_PASSWORD_1 "YourPassword"
#define FM_WIFI_SSID_2 "YourFallbackNetwork"   // optional, leave "" to skip
#define FM_WIFI_PASSWORD_2 "YourPassword"
#define FM_WIFI_SSID_3 ""                       // optional, leave "" to skip
#define FM_WIFI_PASSWORD_3 ""
#define FM_API_BASE_URL "https://your-domain.com"
#define FM_DEVICE_TOKEN "token-from-admin-ui"
#define FM_OTA_PASSWORD "your-ota-password"
```

Board-specific parameters (relay GPIO, active level, LED pin) are set in
`esp/platformio.ini` under `[relay_lolin_s2_mini]`.

Then build and upload via PlatformIO:

```bash
cd esp
pio run -t upload
```

---

## Support & Contributing

- For issues or feature requests, open an issue or PR
- For operational support, see the troubleshooting section in [User Documentation](docs/USER_DOCUMENTATION.md)

---

## License

FlatManager is licensed under the Apache License, Version 2.0.
See [LICENSE](LICENSE) and [NOTICE](NOTICE).
---

## TODO
- reformat the code page: "from" and "to" page should be on the same line
- If we have a guest name: The open ui should display a welcome message
