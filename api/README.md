# FlatManager API

Backend implementation using uv, FastAPI, SQLModel, and Alembic.

## Prerequisites

- Python 3.12+
- uv

## Setup

1. Install dependencies:
   uv sync
2. Copy environment template:
   cp .env.example .env

Key timezone settings:
- `LOGGING_TIMEZONE` controls log timestamp timezone (IANA name, default `UTC`).
- Stored API data timestamps remain UTC regardless of logging timezone.

Gallery settings:
- `APARTMENT_GALLERY_DIR` controls where apartment gallery files are stored.
- `APARTMENT_GALLERY_MAX_IMAGES` limits images per apartment (default `20`).

## Door command deadlines

- `COMMAND_EXPIRATION_SECONDS` sets the pickup window (10 seconds by default).
  The device always receives this original `expires_at` as its cutoff to start opening.
- On delivery the server stores `ack_deadline` using `COMMAND_ACK_TIMEOUT_SECONDS`
  (15 seconds by default). A successful result must arrive before this deadline.
  The admin command list shows the applicable deadline in `expires_at`.
- Monitoring, guest status, manager status and firmware installation checks use the
  same deadline. Existing records keep their original deadline until first delivery.

## Run (development)

- Start API with auto-reload:
  uv run flatmanager-api

Example with non-UTC log timestamps:

```bash
LOGGING_TIMEZONE=Europe/Berlin uv run flatmanager-api
```

## Checks

- Run lint:
  uv run ruff check .
- Run tests:
  uv run pytest

## Database rationale

The API intentionally uses SQLite for the current FlatManager workload.

- The expected number of requests does not require PostgreSQL.
- PostgreSQL would add avoidable operational complexity for this deployment size.
- Revisit this decision only if sustained traffic or scaling requirements increase.

## Implemented endpoints

- `/api/admin/managers`: create and list flat managers; update, recreate keys,
  remove, and inspect manager activity under `/api/admin/managers/{id}`.
- `/api/manager/`: browser login/logout, current manager, scoped access-code
  management, manual open and command status. Integrations may authenticate with
  a manager key as `Authorization: Bearer <key>`.
- GET /health
- GET /api/admin/dashboard (see [monitoring](../monitor/README.md#admin-dashboard))
- GET /api/admin/apartments
- GET /api/admin/apartments/{apartment_id}
- POST /api/admin/apartments
- PUT /api/admin/apartments/{apartment_id}/timezone
- PATCH /api/admin/apartments/{apartment_id}
- DELETE /api/admin/apartments/{apartment_id}
- POST /api/admin/apartments/{apartment_id}/guest-background
- DELETE /api/admin/apartments/{apartment_id}/guest-background
- GET /api/admin/apartments/{apartment_id}/images
- POST /api/admin/apartments/{apartment_id}/images
- GET /api/admin/apartments/{apartment_id}/images/{image_id}/file
- PATCH /api/admin/apartments/{apartment_id}/images/reorder
- POST /api/admin/apartments/{apartment_id}/images/{image_id}/set-guest-background
- DELETE /api/admin/apartments/{apartment_id}/images/{image_id}
- POST /api/guest/open
- GET /api/guest/background-url
- GET /api/guest/background/{apartment_id}
- GET /api/guest/command-status/{command_id}
- GET /api/device/wait-command
- POST /api/device/command-result
- POST /api/admin/devices
- GET /api/admin/devices
- POST /api/admin/devices/{device_id}/rotate-token
- PATCH /api/admin/devices/{device_id}
- DELETE /api/admin/devices/{device_id}
- GET /api/admin/devices/status
- GET /api/admin/commands/recent
- DELETE /api/admin/commands
- POST /api/admin/commands/manual-open
- GET /api/admin/access-logs/recent
- DELETE /api/admin/access-logs
- GET /api/admin/access-codes
- POST /api/admin/access-codes
- PATCH /api/admin/access-codes/{code_id}
- POST /api/admin/access-codes/{code_id}/deactivate
- DELETE /api/admin/access-codes/{code_id}

Manager keys are shown only on creation or recreation. The server stores hashes,
and manager access is checked against the assigned flat, enabled state and expiry
on each request. Set `MANAGER_UI_ORIGIN` to the exact HTTPS manager portal origin
for browser login. Manager sessions use secure HttpOnly cookies and are invalidated
when access is disabled, removed or the key is recreated. See the
[manager portal setup](../README.md#manager-portal).

## Apartment metadata and gallery notes

- Apartment resources now support address and geo-location fields:
  - `address_line1`, `address_line2`, `postal_code`, `city`, `country_code`
  - `latitude`, `longitude`
- Guest background can be selected from apartment gallery images.
- Admin gallery image files require the `X-Admin-Token` header; query-string
  tokens are not accepted. Image responses use `Cache-Control: no-store`.
- Gallery images are validated as JPG/PNG/WEBP and limited by:
  - `GUEST_BACKGROUND_MAX_BYTES`
  - `APARTMENT_GALLERY_MAX_IMAGES`

Example: update apartment metadata

```bash
curl -s -X PATCH "http://127.0.0.1:8000/api/admin/apartments/apartment-01" \
  -H "X-Admin-Token: flatmanager-admin-dev-token" \
  -H "Content-Type: application/json" \
  -d '{
    "address_line1": "Main Street 1",
    "postal_code": "10115",
    "city": "Berlin",
    "country_code": "DE",
    "latitude": 52.53,
    "longitude": 13.38
  }'
```

Example: upload apartment gallery image and set it as guest background

```bash
# upload
curl -s -X POST "http://127.0.0.1:8000/api/admin/apartments/apartment-01/images" \
  -H "X-Admin-Token: flatmanager-admin-dev-token" \
  -F "file=@./example.jpg"

# set uploaded image id as guest background
curl -s -X POST "http://127.0.0.1:8000/api/admin/apartments/apartment-01/images/1/set-guest-background" \
  -H "X-Admin-Token: flatmanager-admin-dev-token"
```

## Example: Device provisioning flow

Create a new device and receive a one-time raw bearer token:

```bash
curl -s -X POST "http://127.0.0.1:8000/api/admin/devices" \
  -H "X-Admin-Token: flatmanager-admin-dev-token" \
  -H "Content-Type: application/json" \
  -d '{"apartment_id":"apartment-01","device_name":"Front Door ESP"}'
```

Use returned `raw_token` on ESP in the Authorization header:

```bash
curl -s "http://127.0.0.1:8000/api/device/wait-command" \
  -H "Authorization: Bearer <raw_token_from_create_response>"
```

Rotate token if needed (invalidates previous token immediately):

```bash
curl -s -X POST "http://127.0.0.1:8000/api/admin/devices/1/rotate-token" \
  -H "X-Admin-Token: flatmanager-admin-dev-token"
```

## Device uptime history

`GET /api/admin/devices/{device_id}/uptime` requires `X-Admin-Token`. The response
includes the server time (`as_of`), runs and heartbeat outages in chronological
order. Times are UTC. The existing diagnostic snapshot supplies the latest run.
The API retains the final report of up to 1,000 previous runs and up to 1,000
completed outages per device. Deleting a device also removes its history.

The restart counter or a drop in uptime identifies a new boot. Without a counter,
the API also checks whether the estimated boot time moved beyond the previous
report, allowing ten seconds for timing jitter. Counter jumps cannot reveal
intermediate causes. A run ends on the chart at its last reported uptime.

An outage starts at the last heartbeat plus `DEVICE_ONLINE_THRESHOLD_SECONDS`
and ends on the next heartbeat. An ongoing outage has a null `recovered_at`.
The controller can keep running while the API is unreachable. The history
starts with the snapshot available at deployment. Earlier outages cannot be
reconstructed from it.

## Migrations

- Create migration: uv run alembic revision --autogenerate -m "message"
- Apply migration: uv run alembic upgrade head

## Deployment notes

See [DEPLOYMENT_NOTES.md](DEPLOYMENT_NOTES.md) for NGINX long-poll and HTTPS guidance.

## Next implementation focus

- Replace startup event with FastAPI lifespan hook
- Add stronger admin authentication strategy
- Add persistence-backed rate-limit counters if horizontal scaling is needed
