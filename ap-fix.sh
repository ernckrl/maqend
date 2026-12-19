#!/usr/bin/env bash
set -Eeuo pipefail
[[ $EUID -eq 0 ]] || exec sudo bash "$0" "$@"
command -v nmcli >/dev/null
apply=0
if [[ ${1:-} == --apply ]]; then apply=1; shift; fi
[[ $# -eq 0 ]] || exit 2
matches=()
aps=()
while IFS= read -r uuid; do
    [[ -n "$uuid" ]] || continue
    mode="$(nmcli -g 802-11-wireless.mode connection show uuid "$uuid" 2>/dev/null)" || continue
    [[ "$mode" == ap ]] || continue
    aps+=("$uuid")
    ssid="$(nmcli -g 802-11-wireless.ssid connection show uuid "$uuid")"
    name="$(nmcli -g connection.id connection show uuid "$uuid")"
    if [[ "${ssid,,}" == yakalife || "${name,,}" == yakalife ]]; then matches+=("$uuid"); fi
done < <(nmcli -g UUID connection show)
if (( ${#matches[@]} == 1 )); then
    uuid="${matches[0]}"
elif (( ${#matches[@]} == 0 && ${#aps[@]} == 1 )); then
    uuid="${aps[0]}"
else
    echo "Tek bir AP profili belirlenemedi." >&2
    nmcli -f NAME,UUID,TYPE,DEVICE connection show
    exit 1
fi
nmcli connection modify uuid "$uuid" 802-11-wireless.band bg 802-11-wireless.channel 6
if (( apply )); then nmcli connection up uuid "$uuid"; fi
nmcli -f connection.id,802-11-wireless.ssid,802-11-wireless.band,802-11-wireless.channel connection show uuid "$uuid"
