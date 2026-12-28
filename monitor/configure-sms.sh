#!/bin/bash
# Keep credentials out of command history, process arguments and terminal output.
set -euo pipefail
umask 077
config=/etc/flatmanager-monitor.env
if [[ ! -t 0 || ! -t 2 || ! -w $config ]]; then
    echo "Run this script with sudo in an interactive terminal on servi64." >&2
    exit 1
fi

exec 9>/run/flatmanager-configure-sms.lock
flock -n 9 || { echo "Another SMS setup session is already running." >&2; exit 1; }
key=$(sed -n 's/^SEVEN_API_KEY=//p' "$config")
existing=""
if [[ $# == 1 && $1 == --add ]]; then
    existing=$(sed -n 's/^SMS_TO=//p' "$config")
    if [[ -z $key || -z $existing ]] || ! grep -qx 'SMS_ENABLED=1' "$config"; then
        echo "Run this script without --add first to set up SMS alerts." >&2
        exit 1
    fi
    prompt="New phone number (include + and country code): "
elif [[ $# == 0 ]]; then
    hint=""
    if [[ -n $key ]]; then hint=", press Enter to keep the current key"; fi
    IFS= read -rs -p "seven.io API key (hidden$hint): " new_key
    echo >&2
    key=${new_key:-$key}
    unset new_key
    prompt="All recipient numbers (include + and country code, separate with commas): "
else
    echo "Usage: $0 [--add]" >&2
    exit 2
fi
if [[ ! $key =~ ^[a-zA-Z0-9._~+/=-]+$ ]]; then
    echo "Invalid API key format." >&2
    exit 1
fi

while true; do
    IFS= read -r -p "$prompt" numbers
    numbers=${numbers//[[:space:]]/}
    if [[ -n $existing ]]; then
        if [[ ! $numbers =~ ^[+][1-9][0-9]{6,14}$ ]]; then
            echo "Enter one new number starting with + and the country code." >&2
            continue
        fi
        numbers="$existing,$numbers"
    fi
    if [[ ! $numbers =~ ^[+][1-9][0-9]{6,14}(,[+][1-9][0-9]{6,14})*$ ]]; then
        echo "Start each number with + and the country code." >&2
        continue
    fi
    IFS=, read -ra recipients <<< "$numbers"
    if [[ $(printf '%s\n' "${recipients[@]}" | sort -u | wc -l) -ne ${#recipients[@]} ]]; then
        echo "This number is already on the list." >&2
        continue
    fi
    break
done
limit=$(sed -n 's/^SMS_LIMIT=//p' "$config")
[[ $limit =~ ^[1-9][0-9]*$ ]] || exit 1
echo "The following numbers will receive alerts, reminders and recovery messages."
printf '  %s\n' "${recipients[@]}"
echo "Daily limit (UTC): $limit SMS attempts per number, $((limit * ${#recipients[@]})) in total."
echo "SMS charges apply. Existing outages can also trigger alerts."
IFS= read -r -p "Type YES to save and enable SMS alerts, or press Enter to cancel: " answer
if [[ $answer != YES ]]; then
    echo "Cancelled. No changes were made."
    exit 0
fi
tmp=$(mktemp "$config.XXXXXX")
trap 'rm -f -- "$tmp"' EXIT
{
    sed -E '/^(SEVEN_API_KEY|SMS_TO|SMS_ENABLED)=/d' "$config"
    printf 'SEVEN_API_KEY=%s\nSMS_TO=%s\nSMS_ENABLED=1\n' "$key" "$numbers"
} > "$tmp"
unset key numbers recipients
mv -f -- "$tmp" "$config"
systemctl restart flatmanager-monitor.service
systemctl is-active --quiet flatmanager-monitor.service
echo "SMS alerts enabled. No separate test SMS was requested."
