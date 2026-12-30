# FlatManager monitor

## Status endpoint

Set `MONITOR_TOKEN` in the API environment to a separate random secret of at
least 32 characters. For example, generate one with `openssl rand -hex 32`.
An empty token disables the external endpoint. Keep the token out of URLs,
shell history and Git. The monitoring client needs no admin token.

Send `GET /api/monitor/status` with an `Authorization: Bearer <token>` header.
The first request returns immediately. Supply the returned opaque revision
in `?since=<revision>&timeout=60` on the next request. The allowed timeout is
0 to 60 seconds. A timeout returns a fresh snapshot with HTTP 200. A stale
revision, including one issued before an API restart, returns immediately.
The client uses a 70 second request timeout behind the 75 second reverse proxy.

Run the API with one worker, as for the ESP command queue. Each waiting client
has its own bounded asynchronous queue. No database connection is held while
waiting. Successful commits from API sessions wake subscribers. Heartbeats
rearm the offline timer without waking subscribers until device state changes.
Timers also cover command expiry, code validity and local midnight. Direct
database edits bypass notifications and become visible on the next snapshot.
Multiple changes can coalesce. Use the access log for a complete event history.

The API tests the three UI services over HTTP on the Compose network every
30 seconds, independently of long polls. The initial result can be `unknown`
until the first check finishes. These checks cover the HTML entry point only.
The API reads the database when building each response. The aggregate status
includes devices with monitoring enabled. In Admin > Devices, clear **Monitor**
to exclude an offline test unit from dashboard warnings and aggregate health.
Monitoring defaults to enabled. The external snapshot still reports each device's
actual state and `monitoring_enabled` flag for dedicated alarm clients.
The door alarm on servi64 remains independent of the dashboard preference.
Device authentication, command delivery and firmware updates are unchanged.

## Admin dashboard

The Admin UI opens at `/admin/dashboard`. It uses `GET /api/admin/dashboard`
with `X-Admin-Token` and the same revision and timeout parameters as the
external client. The dashboard works without `MONITOR_TOKEN`. One long poll
per open admin tab also updates the navigation warning on detail pages.

Daily counts start at midnight in the apartment's time zone. Unconfirmed
commands include failed, ignored and expired commands, including pending or
delivered commands past their deadline. Only a device acknowledgement of
`done` counts as a confirmed opening. The remaining allowance is the lowest
among current non-test codes. The device list and the eight most recent
access events cover all apartments.

## Client on servi64

The Linux client uses Bash, curl, jq, flock, timeout and mosquitto_pub. The
example maps device 1 to Luna's door and device 2 to its Wi-Fi watcher,
which is registered under a different apartment ID. Check both IDs before use.

1. Install `monitor.sh` as `/opt/flatmanager/monitor.sh` with mode 0755.
2. Copy `monitor.env.example` to `/etc/flatmanager-monitor.env` with owner
   root and mode 0600. Set the same monitor token as in the API.
3. Install `flatmanager-monitor.service` in `/etc/systemd/system/`.
   Run `systemctl daemon-reload` and `systemctl enable --now flatmanager-monitor`.
   Inspect logs with `journalctl -u flatmanager-monitor`.
4. SMS is disabled by default. Install `configure-sms.sh` as
   `/opt/flatmanager/configure-sms.sh` with owner root and mode 0755.
   Run `ssh -t servi64 'sudo /opt/flatmanager/configure-sms.sh'`.
   Enter a dedicated seven.io key and one or more comma-separated international
   numbers starting with `+`. The key stays hidden. Press Enter to keep a
   stored key. Review the numbers and type `YES` to save the configuration
   and restart the monitor. Any other input cancels setup. Existing outages can trigger
   billable messages. Set `SMS_ENABLED=0` in the environment file and restart
   the service to disable SMS.

Systemd manages private state in `/var/lib/flatmanager-monitor`. An exclusive
lock prevents concurrent processes. Failed status requests retry after 15
seconds. The client checks the public UI pages on startup, whenever API
reachability changes and on the first cycle at least 60 seconds after the
last check.

To add one recipient to an active configuration, run
`ssh -t servi64 'sudo /opt/flatmanager/configure-sms.sh --add'`.
Enter only the new number. Check the combined list and type `YES` to confirm.
This preserves the existing API key and all previous recipients. Running
the tool without `--add` replaces the recipient list after confirmation.

### MQTT

The topic prefix is `flatmanager/`. Values use QoS 1 and retain except for
`luna/event`. The client only publishes operational data. Treat MQTT as an
output channel. The client bases alerts on authenticated API data and its
own HTTPS checks.

| Topic under the prefix | Meaning |
| --- | --- |
| `monitor/heartbeat`, `monitor/last_update` | Unix seconds of last client cycle and last successful API response |
| `monitor/state` | Client reported online. Mark stale if the heartbeat is over 180 seconds old |
| `status`, `api/state` | Aggregate API status and reachability from servi64 |
| `internal/<service>/state` | API, database, admin_ui, manager_ui or guest_ui |
| `admin/state`, `manager/state`, `guest/state` | Public HTTPS checks |
| `luna/{door,wifi}/{state,last_seen,firmware}` | Selected devices |
| `luna/access/<field>` | Last request, command state, timeout, confirmed opening, last result, event time, denied count today and minimum remaining uses across active codes in their validity window |
| `luna/alarm/state` | Door offline or a code exhausted |
| `luna/event` | Non-retained JSON when the latest access or command state changes |

Missing values appear as `unknown`. Device and access timestamps use UTC.
`last_opened` requires a successful ESP acknowledgement. A queued command
alone does not establish that the door opened. When the API is unreachable,
retained device values are historical. Check `api/state` and heartbeat age first.

### SMS

The monitor evaluates these conditions on each client cycle. Delays start
when the client first observes the issue.

| Condition | Delay |
| --- | --- |
| Guest UI unavailable | 3 minutes |
| Manager UI or Admin UI unavailable | 5 minutes per UI |
| API or database unavailable | 3 minutes per service |
| API and all three public UIs unreachable | 3 minutes for one shared alert |
| Door offline | 90 seconds after the API reports it offline |
| Access code exhausted | Immediate |

A failed public HTML check or an explicit internal `offline` status marks a UI
unavailable. The checks cannot establish whether every UI action works.
When the API and all three public pages fail together, the client suppresses
their individual alerts. Once the group alert has been attempted, partial
recovery keeps the incident open. Reminders list the remaining failures.
One recovery message follows when all four checks pass. If the outage
also prevents seven.io from accepting the alert, the client retries after
five minutes. If connectivity has already returned, it reports the missed
outage and recovery together. Each recipient has independent delivery state.

While an incident persists, each recipient gets
up to four reminders, one every 24 hours after the previous accepted alert.
The first cycle after the deadline sends the reminder. A delayed cycle never
sends a burst of missed reminders. Recovery stops reminders and triggers a
recovery SMS even after the fourth reminder. New command timeouts are
reported at most once per 30 minutes. Historical timeouts are ignored on
initial startup. The limit counts
send attempts per recipient per UTC day. Each number has separate incident
state and receives a separate request. Duplicate numbers are rejected. Provider acceptance does not guarantee delivery.

### Tests

Run `bash monitor/test.sh` from the repository root to test with stubbed HTTP,
MQTT and SMS commands. Run `.venv/bin/pytest -q tests/test_monitor.py` from
`api/` to exercise the asynchronous queue and database integration.
