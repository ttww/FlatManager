#!/usr/bin/env bash
# End-to-end test with no network calls or live credentials.
set -eu
dir=$(cd "$(dirname "$0")" && pwd)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
export PATH="$tmp:$PATH" STATE_DIRECTORY="$tmp" MONITOR_TOKEN=test-token
export SMS_ENABLED=1 SMS_TO=490000000000 SEVEN_API_KEY=fake SMS_LIMIT=5
export EXAMPLE_TIME=1800000000
cat > "$tmp/curl" <<'STUB'
#!/usr/bin/env bash
case "$*" in
  *api/monitor/status*)
    read -r auth
    [[ $auth == 'Authorization: Bearer test-token' ]] || exit 1
    [[ $* == *timeout=60* ]] || exit 1
    if [[ -f outage ]]; then exit 7; fi
    cat snapshot ;;
  *gateway.seven.io*)
    read -r auth
    [[ $auth == 'X-Api-Key: fake' ]] || exit 1
    echo "$*" >>"$STATE_DIRECTORY/sms"
    if [[ -f $STATE_DIRECTORY/reject-second && $* == *"to=+420999999999"* ]]; then
        echo '{"success":"100","messages":[{"success":false}]}'
        exit 0
    fi
    echo '{"success":"100","messages":[{"success":true}]}' ;;
  *)
    for ui in guest manager admin; do
        if [[ $* == *"/$ui/"* && -f "$ui-down" ]]; then exit 7; fi
    done
    echo '<html>UI</html>' ;;
esac
STUB
cat > "$tmp/mosquitto_pub" <<'STUB'
#!/usr/bin/env bash
echo "$*" >>mqtt
[[ ! -f mqtt-down ]]
STUB
cat > "$tmp/date" <<'STUB'
#!/usr/bin/env bash
if [[ $1 == +%s ]]; then echo "$EXAMPLE_TIME"; else echo "${EXAMPLE_DAY:-2026-12-28}"; fi
STUB
if ! command -v flock >/dev/null; then printf '#!/usr/bin/env bash\nexit 0\n' > "$tmp/flock"; fi
chmod +x "$tmp"/*
cd "$tmp"
cat > snapshot <<'JSON'
{"revision":"rev1","services":{"api":"online","database":"online","admin_ui":"online"},
 "devices":[{"id":1,"state":"offline"},{"id":2,"state":"online"}],
 "apartments":[{"apartment":"Luna","last_result":"denied","remaining_uses":2}]}
JSON
run_monitor() { bash "$dir/monitor.sh" --once; }
run_monitor
grep -q ' -r -t flatmanager/luna/door/state -m offline' mqtt
grep -q 'flatmanager/luna/wifi/state -m online' mqtt
grep -q 'flatmanager/luna/access/remaining_uses -m 2' mqtt
grep -q 'flatmanager/guest/state -m online' mqtt
test ! -e sms
EXAMPLE_TIME=$((EXAMPLE_TIME+100))
touch mqtt-down
run_monitor
rm mqtt-down
run_monitor
test "$(wc -l < sms)" -eq 1
first_alert=$EXAMPLE_TIME
EXAMPLE_TIME=$((first_alert+1810))
run_monitor
test "$(wc -l < sms)" -eq 1
EXAMPLE_TIME=$((first_alert+86399))
run_monitor
test "$(wc -l < sms)" -eq 1
EXAMPLE_TIME=$((first_alert+86400))
run_monitor
test "$(wc -l < sms)" -eq 2
jq '.devices[0].state="online" | .apartments[0].last_result="success"' snapshot > next
mv next snapshot
run_monitor
test "$(wc -l < sms)" -eq 3
grep -q 'flatmanager/luna/event' mqtt
if grep -q ' -r -t flatmanager/luna/event' mqtt; then exit 1; fi
jq '.apartments[0].last_timeout="2026-12-28T15:22:05Z"' snapshot > next
mv next snapshot
run_monitor
run_monitor
test "$(wc -l < sms)" -eq 4
touch outage
run_monitor
grep -q 'flatmanager/api/state -m offline' mqtt
EXAMPLE_TIME=$((EXAMPLE_TIME+200))
run_monitor
test "$(wc -l < sms)" -eq 5
# The first recipient has reached the daily limit. Adding and reordering
# numbers must not reset that limit or duplicate successful alerts.
export SMS_TO=+490000000000,+420999999999,+491234567890
touch reject-second
run_monitor
EXAMPLE_TIME=$((EXAMPLE_TIME+181))
run_monitor
test "$(wc -l < sms)" -eq 7
rm reject-second
export SMS_TO=+491234567890,+420999999999,+490000000000
EXAMPLE_TIME=$((EXAMPLE_TIME+301))
run_monitor
test "$(grep -c 'to=+420999999999' sms)" -eq 2
test "$(grep -c 'to=+491234567890' sms)" -eq 1
test "$(wc -l < sms)" -eq 8
export SMS_TO=+491234567890,+491234567890
if run_monitor; then exit 1; fi
test "$(wc -l < sms)" -eq 8

# Simulate a continuous outage over six days with independent process starts.
rm outage
export SMS_TO=+491234567891
jq '.apartments[0].remaining_uses=0' snapshot > next
mv next snapshot
for day in 1 2 3 4 5 6; do
    export EXAMPLE_DAY="2027-01-0$day"
    EXAMPLE_TIME=$((EXAMPLE_TIME+86400))
    run_monitor
    expected=$((day > 5 ? 5 : day))
    test "$(grep -c 'Alarm - Nutzungslimit erreicht' sms)" -eq "$expected"
done
jq '.apartments[0].remaining_uses=2' snapshot > next
mv next snapshot
run_monitor
run_monitor
test "$(grep -c 'Entwarnung - Nutzungslimit erreicht' sms)" -eq 1

# Public and internal failures share one timer per UI. Each run also simulates
# a restart, so incident state must survive between observations.
export SMS_TO=+491234567892 SMS_LIMIT=10
: > sms
advance() { EXAMPLE_TIME=$((EXAMPLE_TIME+$1)); run_monitor; }
touch guest-down
run_monitor
advance 179
test ! -s sms
advance 1
grep -q 'Alarm - Ausfall der Guest-UI' sms
rm guest-down
jq '.services.guest_ui="offline"' snapshot > next
mv next snapshot
advance 60
test "$(wc -l < sms)" -eq 1
jq '.services.guest_ui="online" | .services.manager_ui="offline"' snapshot > next
mv next snapshot
touch admin-down
advance 60
grep -q 'Entwarnung - Ausfall der Guest-UI behoben' sms
advance 299
test "$(wc -l < sms)" -eq 2
advance 1
grep -q 'Alarm - Ausfall der Manager-UI' sms
grep -q 'Alarm - Ausfall der Admin-UI' sms
rm admin-down
jq '.services.manager_ui="online"' snapshot > next
mv next snapshot
advance 60
test "$(wc -l < sms)" -eq 6

# A shared outage generates only one alert and one recovery per recipient.
export SMS_TO=+491234567893,+491234567894
: > sms
touch outage guest-down manager-down admin-down
run_monitor
advance 179
test ! -s sms
advance 1
advance 180
test "$(grep -c 'Alarm - Server nicht erreichbar' sms)" -eq 2
test "$(wc -l < sms)" -eq 2
rm outage manager-down admin-down
advance 360
test "$(wc -l < sms)" -eq 2
rm guest-down
advance 60
advance 60
test "$(grep -c 'Entwarnung - Server und alle Weboberflaechen wieder erreichbar' sms)" -eq 2
test "$(wc -l < sms)" -eq 4

# If the shared outage ends before notification, retain the guest outage age.
: > sms
touch outage guest-down manager-down admin-down
run_monitor
advance 120
rm outage manager-down admin-down
advance 60
test "$(grep -c 'Alarm - Ausfall der Guest-UI' sms)" -eq 2
test "$(wc -l < sms)" -eq 2

# If seven.io was unreachable during the incident, report the missed outage
# once after recovery. Keep the delivery status independent for each number.
export SMS_TO=+491234567895,+420999999999
export EXAMPLE_DAY=2027-01-07
: > sms
touch outage manager-down admin-down reject-second
run_monitor
advance 180
test "$(wc -l < sms)" -eq 2
rm outage guest-down manager-down admin-down reject-second
advance 300
advance 60
test "$(grep -c 'Entwarnung - Server war nicht erreichbar' sms)" -eq 1
test "$(grep -c 'Entwarnung - Server und alle Weboberflaechen wieder erreichbar' sms)" -eq 1
test "$(wc -l < sms)" -eq 4
echo "Monitor client test passed"
