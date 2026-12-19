#!/usr/bin/env bash
set -Eeuo pipefail
[[ $EUID -eq 0 ]] || exec sudo bash "$0" "$@"
command -v nmcli >/dev/null || { echo "NetworkManager gerekli." >&2; exit 1; }
apply=1
case "${1:-}" in ""|--apply) ;; --no-apply) apply=0;; *) exit 2;; esac
iface="${AP_INTERFACE:-wlan0}"
config="${MAKET_CONFIG_FILE:-/home/hisarbey/yangorev/data/maket_config.json}"
password="$(python3 - "$config" <<'PY'
import json, sys
try:
    with open(sys.argv[1], encoding="utf-8") as f:
        print(json.load(f).get("network", {}).get("ap_password", ""))
except (OSError, ValueError):
    pass
PY
)"
if (( ${#password} < 8 || ${#password} > 63 )); then
    read -rsp "Wi-Fi parolasi (8-63 karakter): " password
    echo
fi
(( ${#password} >= 8 && ${#password} <= 63 )) || { echo "Gecersiz parola." >&2; exit 1; }
nmcli -g GENERAL.TYPE device show "$iface" | grep -qx wifi || { echo "Wi-Fi arayuzu bulunamadi: $iface" >&2; exit 1; }
uuid="$(nmcli -g connection.uuid connection show id yakalife 2>/dev/null || true)"
if [[ -z "$uuid" ]]; then
    nmcli connection add type wifi ifname "$iface" con-name yakalife ssid yakalife connection.autoconnect no
    uuid="$(nmcli -g connection.uuid connection show id yakalife)"
fi
[[ "$uuid" =~ ^[0-9a-fA-F-]{36}$ ]] || { echo "yakalife profili belirsiz." >&2; exit 1; }
nmcli connection modify uuid "$uuid" connection.interface-name "$iface" connection.autoconnect yes connection.autoconnect-priority 100 802-11-wireless.mode ap 802-11-wireless.ssid yakalife 802-11-wireless.band bg 802-11-wireless.channel 6 802-11-wireless-security.key-mgmt wpa-psk 802-11-wireless-security.psk "$password" 802-11-wireless-security.proto rsn 802-11-wireless-security.pairwise ccmp 802-11-wireless-security.group ccmp 802-11-wireless-security.pmf 1 ipv4.method shared ipv4.addresses 192.168.50.1/24 ipv6.method disabled
unset password
if (( apply )); then
    nmcli radio wifi on
    nmcli connection up uuid "$uuid" ifname "$iface"
fi
nmcli -f connection.id,802-11-wireless.ssid,802-11-wireless.band,802-11-wireless.channel,ipv4.addresses connection show uuid "$uuid"
echo "Panel: http://192.168.50.1:8080"
