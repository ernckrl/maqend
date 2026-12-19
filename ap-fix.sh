#!/usr/bin/env bash
set -Eeuo pipefail
[[ $EUID -eq 0 ]] || { echo "sudo bash $0 --apply" >&2; exit 1; }
command -v nmcli >/dev/null || { echo "NetworkManager (nmcli) bulunamadi." >&2; exit 1; }
profile=yakalife
apply=0
if [[ ${1:-} == --apply ]]; then apply=1; shift; fi
[[ $# -eq 0 ]] || { echo "Kullanim: sudo bash $0 [--apply]" >&2; exit 2; }
uuid="$(nmcli -g connection.uuid connection show id "$profile")" || { echo "yakalife profili bulunamadi." >&2; nmcli connection show; exit 1; }
[[ "$uuid" =~ ^[0-9a-fA-F-]{36}$ ]] || { echo "AP profili belirsiz." >&2; exit 1; }
[[ "$(nmcli -g 802-11-wireless.mode connection show uuid "$uuid")" == ap ]] || { echo "yakalife AP modunda degil." >&2; exit 1; }
nmcli connection modify uuid "$uuid" 802-11-wireless.band bg 802-11-wireless.channel 6
if (( apply )); then
    nmcli connection up uuid "$uuid" || { echo "AP aktivasyonu basarisiz; 2.4 GHz ayari korundu." >&2; exit 1; }
fi
nmcli -f 802-11-wireless.mode,802-11-wireless.band,802-11-wireless.channel connection show uuid "$uuid"
echo "yakalife: 2.4 GHz zorunlu, kanal 6."
