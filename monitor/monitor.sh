#!/usr/bin/env bash
# Single-instance FlatManager monitor for servi64. Configuration comes from systemd.
set -euo pipefail
umask 077
: "${MONITOR_TOKEN:?Missing MONITOR_TOKEN}" "${STATE_DIRECTORY:?Missing state directory}"
: "${ORIGIN:=https://experiments.thomaswelsch.de}" "${MQTT_HOST:=mqtt}"
: "${GUEST_URL:=https://www.apartment-luna.cz/guest/}"
: "${APARTMENT:=Luna}" "${DOOR_ID:=1}" "${WATCHER_ID:=2}"
: "${SMS_ENABLED:=0}" "${SMS_LIMIT:=10}"
export -n MONITOR_TOKEN SEVEN_API_KEY SMS_TO
cd "$STATE_DIRECTORY"
exec 9>monitor.lock
flock -n 9 || exit 1
recipients=()
sms_dirs=()
if [[ $SMS_ENABLED == 1 ]]; then
    : "${SEVEN_API_KEY:?Missing seven.io key}" "${SMS_TO:?Missing recipient}"
    [[ $SMS_LIMIT =~ ^[1-9][0-9]*$ && $SMS_TO =~ ^[+]?[1-9][0-9]{6,14}(,[+]?[1-9][0-9]{6,14})*$ ]] || exit 2
    IFS=, read -ra recipients <<< "$SMS_TO"
    # Preserve each recipient's limits and incident history if the list is reordered.
    for number in "${recipients[@]}"; do
        digest=$(printf '%s' "${number#+}" | sha256sum)
        directory="sms-${digest%% *}"
        [[ " ${sms_dirs[*]} " != *" $directory "* ]] || exit 2
        mkdir -p "$directory"
        sms_dirs+=("$directory")
    done
fi

for_each_recipient() {
    local i
    for i in "${!recipients[@]}"; do
        (
            cd "${sms_dirs[i]}"
            recipient=${recipients[i]}
            "$@"
        )
    done
}

revision=""
mqtt_ok=1
next_probe=0
declare -A public_ui
previous_api_down=""

publish() {
    local retain=(-r)
    [[ $1 != luna/event ]] || retain=()
    if (( mqtt_ok )) && ! timeout 4 mosquitto_pub -h "$MQTT_HOST" -q 1 "${retain[@]}" \
        -t "flatmanager/$1" -m "$2"; then
        echo "MQTT unavailable. Retrying on next snapshot." >&2
        mqtt_ok=0
    fi
}

save_state() {
    printf '%s\n' "$2" > "$1.tmp"
    mv "$1.tmp" "$1"
}

send_sms() {
    local day count=0 previous=""
    day=$(date -u +%F)
    if [[ -s sms-count ]]; then
        read -r previous count < sms-count
        [[ $day == "$previous" ]] || count=0
    fi
    if (( count >= SMS_LIMIT )); then
        echo "Daily SMS limit reached" >&2
        return 1
    fi
    save_state sms-count "$day $((count+1))"
    printf 'X-Api-Key: %s\n' "$SEVEN_API_KEY" |
        curl -fsS --connect-timeout 5 --max-time 12 -H @- -H 'Accept: application/json' \
        --data-urlencode "to=$recipient" --data-urlencode "from=FlatManager" \
        --data-urlencode "text=FlatManager Luna - $1" https://gateway.seven.io/api/sms |
        jq -e '(.success | tostring) == "100" and .messages[0].success == true' >/dev/null
}

# One initial alert followed by at most four daily reminders per recipient.
readonly reminder_interval=86400 max_reminders=4
alarm() {
    for_each_recipient recipient_alarm "$@"
}

recipient_alarm() {
    local key=$1 problem=$2 delay=$3 message=$4 first=${5:-$now} sent=0 retry=0 due=""
    local recovery=${6:-"$message behoben"}
    if [[ -s $key.alarm ]]; then
        read -r first sent retry due < "$key.alarm"
    fi
    if [[ -z $due ]]; then
        due=$((first + delay))
        if (( sent > 0 )); then
            # Older records lack a due time. Use the last SMS attempt as a
            # conservative baseline so an upgrade cannot repeat an active alert.
            local last_attempt
            last_attempt=$(stat -c %Y sms-count 2>/dev/null || echo "$now")
            due=$((last_attempt + reminder_interval))
        fi
    fi
    if [[ $problem == 0 ]]; then
        if (( sent > 0 )) || [[ $key == server && $retry -gt 0 ]]; then
            if (( now < retry )); then return; fi
            if ! send_sms "Entwarnung - $recovery"; then
                save_state "$key.alarm" "$first $sent $((now+300)) $due"
                return
            fi
        fi
        rm -f "$key.alarm"
        return
    fi
    if (( sent <= max_reminders && now >= due && now >= retry )); then
        if send_sms "Alarm - $message"; then
            sent=$((sent+1))
            due=$((now + reminder_interval))
            retry=0
        else
            echo "SMS delivery request failed for $key" >&2
            retry=$((now+300))
        fi
    fi
    save_state "$key.alarm" "$first $sent $retry $due"
}

probe() {
    local state=offline
    if curl -fsS --connect-timeout 3 --max-time 6 "$2" | grep -i '<html' >/dev/null; then
        state=online
    fi
    public_ui[$1]=$state
    publish "$1/state" "$state"
}

# Make one decision per recipient before sending any API or UI alerts.
service_alarms() {
    local api=$1 guest=$2 manager=$3 admin=$4
    local since=$now sent=0 retry_at=0 rest message recovery
    if [[ -s server.alarm ]]; then
        read -r since sent retry_at rest < server.alarm
    fi
    if (( api && guest && manager && admin )); then
        recipient_alarm server 1 180 "Server nicht erreichbar"
        return
    fi
    if (( sent > 0 || retry_at > 0 )); then
        # Keep a shared incident together even if seven.io was unreachable.
        rm -f api.alarm guest.alarm manager.alarm admin.alarm
        message="Weiterhin nicht erreichbar:"
        if (( api )); then message+=" API"; fi
        if (( guest )); then message+=" Guest-UI"; fi
        if (( manager )); then message+=" Manager-UI"; fi
        if (( admin )); then message+=" Admin-UI"; fi
        recovery="Server und alle Weboberflaechen wieder erreichbar"
        if (( sent == 0 )); then
            recovery="Server war nicht erreichbar. API und Weboberflaechen wieder erreichbar"
        fi
        recipient_alarm server "$((api || guest || manager || admin))" 180 "$message" "$since" "$recovery"
        return
    fi
    # A short shared outage may leave one service down. Keep its elapsed time.
    rm -f server.alarm
    recipient_alarm api "$api" 180 "API-Ausfall" "$since"
    recipient_alarm guest "$guest" 180 "Ausfall der Guest-UI" "$since"
    recipient_alarm manager "$manager" 300 "Ausfall der Manager-UI" "$since"
    recipient_alarm admin "$admin" 300 "Ausfall der Admin-UI" "$since"
}

check_services() {
    local api_down=$1 snapshot=$2 ui
    local -A down=()
    # Refresh the public view immediately when the API fails or returns.
    if (( now >= next_probe )) || [[ $api_down != "$previous_api_down" ]]; then
        probe admin "$ORIGIN/admin/"
        probe manager "$ORIGIN/manager/"
        probe guest "$GUEST_URL"
        next_probe=$((now+60))
        previous_api_down=$api_down
    fi
    [[ $SMS_ENABLED == 1 ]] || return 0
    for ui in guest manager admin; do
        down[$ui]=0
        if [[ ${public_ui[$ui]} == offline ]]; then down[$ui]=1; fi
    done
    if (( ! api_down )); then
        # During API startup an internal check can still be unknown.
        while read -r ui; do
            down[$ui]=1
        done < <(jq -r '.services as $s | ("guest","manager","admin") |
            select($s[. + "_ui"] == "offline")' <<<"$snapshot")
    fi
    for_each_recipient service_alarms "$api_down" "${down[guest]}" "${down[manager]}" "${down[admin]}"
}

fetch_status() {
    printf 'Authorization: Bearer %s\n' "$MONITOR_TOKEN" |
        curl -fsS --connect-timeout 5 --max-time 70 -H @- --get \
        --data-urlencode "since=$revision" --data 'timeout=60' "$ORIGIN/api/monitor/status" |
        jq -ce --arg apt "$APARTMENT" --argjson door "$DOOR_ID" --argjson wifi "$WATCHER_ID" '
          select(.services.api == "online" and (.revision | type) == "string")
          | {revision, services, status,
             door: (.devices | map(select(.id == $door)) | first),
             wifi: (.devices | map(select(.id == $wifi)) | first),
             access: (.apartments | map(select(.apartment == $apt)) | first)}'
}

timeout_alert() {
    local last_alert=0
    if [[ -s timeout-alert ]]; then read -r last_alert < timeout-alert; fi
    if (( now-last_alert >= 1800 )); then
        if send_sms "Oeffnungsauftrag abgelaufen. Keine Bestaetigung vom Tueroeffner."; then
            save_state timeout-alert "$now"
        else
            echo "Timeout notification failed" >&2
        fi
    fi
}

process_status() {
    local state=$1 topic value door_offline=0 exhausted=0 previous="" current expired
    revision=$(jq -r '.revision' <<<"$state")
    publish api/state online
    publish status "$(jq -r .status <<<"$state")"
    publish monitor/last_update "$now"
    while IFS=$'\t' read -r topic value; do
        publish "$topic" "$value"
    done < <(jq -r '
        (.services | to_entries[] | ["internal/"+.key+"/state", .value]),
        (. as $s | ("door","wifi") as $d | ("state","last_seen","firmware") as $k |
          ["luna/"+$d+"/"+$k, $s[$d][$k] // "unknown"]),
        (.access as $a | ("last_requested","last_command_state","last_timeout","last_opened","last_result",
          "last_event","denied_today","remaining_uses") as $k | ["luna/access/"+$k, $a[$k] // "unknown"])
        | @tsv' <<<"$state")

    if [[ $(jq -r '.services.database' <<<"$state") != online ]]; then
        alarm database 1 180 "Datenbankausfall"
        return
    fi
    alarm database 0 180 "Datenbankausfall"
    [[ $(jq -r '.door.state' <<<"$state") == online ]] || door_offline=1
    [[ $(jq -r '.access.remaining_uses' <<<"$state") != 0 ]] || exhausted=1
    alarm door "$door_offline" 90 "Ausfall des Tueroeffners"
    alarm code "$exhausted" 0 "Nutzungslimit erreicht"
    if (( door_offline || exhausted )); then
        publish luna/alarm/state active
    else
        publish luna/alarm/state clear
    fi
    # Ignore historical timeouts on first start. Limit bursts to one alert per 30 minutes.
    expired=$(jq -r '.access.last_timeout // "none"' <<<"$state")
    if [[ $SMS_ENABLED == 1 && -s last-timeout && $expired != none && $expired != "$(cat last-timeout)" ]]; then
        for_each_recipient timeout_alert
    fi
    if [[ ! -s last-timeout || $expired != "$(cat last-timeout)" ]]; then save_state last-timeout "$expired"; fi
    current=$(jq -c '.access | {last_event,last_result,last_requested,last_command_state,last_timeout,last_opened}' <<<"$state")
    if [[ -s last-event ]]; then
        read -r previous < last-event
        if [[ $current != "$previous" ]]; then
            publish luna/event "$current"
        fi
    fi
    if (( mqtt_ok )) && [[ $current != "$previous" ]]; then save_state last-event "$current"; fi
}

while true; do
    mqtt_ok=1
    retry=0
    if status=$(fetch_status) && [[ -n $status ]]; then
        now=$(date +%s)
        process_status "$status"
    else
        now=$(date +%s)
        publish api/state offline
        publish status offline
        revision=""
        retry=1
    fi
    check_services "$retry" "$status"
    publish monitor/state online
    publish monitor/heartbeat "$now"
    [[ ${1:-} != --once ]] || break
    if (( retry )); then sleep 15; fi
done
