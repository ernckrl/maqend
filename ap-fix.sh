#!/usr/bin/env bash
set -Eeuo pipefail
# MAQEND: mevcut AP profilini 2.4 GHz'e sabitle.
# Varsayilan yalnizca kayitli profili degistirir.
# --apply ile AP yeniden baslatilir; Wi-Fi baglantisi kesilebilir.
[[ $EUID -eq 0 ]] || { echo "sudo bash $0 $*" >&2; exit 1; }
apply=0
if [[ ${1:-} == --apply ]]; then apply=1; shift; fi
[[ $# -eq 0 ]] || { echo "Kullanim: sudo bash $0 [--apply]" >&2; exit 2; }
config="${MAKET_CONFIG_FILE:-/home/hisarbey/yangorev/data/maket_config.json}"
command -v nmcli >/dev/null
profile="$(python3 - "$config" <<'PY'
import json, sys
with open(sys.argv[1], encoding="utf-8") as f:
    print(json.load(f).get("network", {}).get("ap_connection", "gokdemir"))
PY
)"
[[ -n "$profile" ]]
uuid="$(nmcli -g connection.uuid connection show id "$profile")"
[[ "$uuid" =~ ^[0-9a-fA-F-]{36}$ ]] || { echo "AP profili belirsiz." >&2; exit 1; }
[[ "$(nmcli -g 802-11-wireless.mode connection show uuid "$uuid")" == ap ]] || { echo "Profil AP modunda degil." >&2; exit 1; }
old_band="$(nmcli -g 802-11-wireless.band connection show uuid "$uuid")"
old_channel="$(nmcli -g 802-11-wireless.channel connection show uuid "$uuid")"
[[ "$old_band" != "--" ]] || old_band=""
[[ "$old_channel" =~ ^[0-9]+$ ]] || old_channel=0
nmcli connection modify uuid "$uuid" 802-11-wireless.band bg 802-11-wireless.channel 0
if (( apply )); then
    if ! nmcli connection up uuid "$uuid"; then
        nmcli connection modify uuid "$uuid" 802-11-wireless.band "$old_band" 802-11-wireless.channel "$old_channel"
        nmcli connection up uuid "$uuid" || true
        exit 1
    fi
fi
nmcli -f 802-11-wireless.mode,802-11-wireless.band,802-11-wireless.channel connection show uuid "$uuid"
echo "2.4 GHz profili kaydedildi. --apply verilmediyse sonraki aktivasyonda uygulanir."
