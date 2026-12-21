#!/usr/bin/env bash
# Limited hardware trial: replace the slot-I ADC alias and boot service only.
set -euo pipefail
cd "$(dirname "$0")/.."
dst=/boot/firmware/overlays
unit=/etc/systemd/system/be-iis-hatpp.service
loader=/usr/local/bin/apply-hat-overlays.sh
save=/var/backups/be-iis-hpp-adc-i
alias=BE-IIS-HPP-ADC-I.dtbo
extra=(BE-IIS-HPP.dtbo BE-IIS-HPP-RELEASE.dtbo BE-IIS-HPP-ADC-I-device.dtbo)
platform=platform/raspberry-pi-os

restore() {
    test -f "$save/ready"
    install -m644 "$save/$alias" "$dst/$alias"
    install -m755 "$save/apply-hat-overlays.sh" "$loader"
    install -m644 "$save/be-iis-hatpp.service" "$unit"
    for name in "${extra[@]}"; do
        if [[ -f "$dst/$name" ]] && cmp -s "$save/new/$name" "$dst/$name"; then
            unlink "$dst/$name"
        fi
    done
    systemctl daemon-reload
    sync
    sha256sum -c "$save/original.sha256"
    mv -T "$save" "$save.restored.$(date +%s)"
}

case "${1:-}" in
    check) ;;
    install|restore)
        if (( EUID != 0 )); then echo "Run $1 with sudo" >&2; exit 1; fi
        if [[ "$1" == restore ]]; then restore; exit 0; fi ;;
    *) echo "Usage: $0 check|install|restore" >&2; exit 2 ;;
esac

for cmd in pinctrl dtoverlay eepdump cpp dtc fdtoverlay fdtget; do command -v "$cmd"; done
systemctl is-enabled be-iis-hatpp.service
[[ $(tr -d '\0' </proc/device-tree/hat/product) =~ ^BE-IIS-HPP-ADC-I(_.*)?$ ]] ||
    { echo "ADC in slot I required" >&2; exit 1; }
[[ ! -e "$save" ]] || { echo "Existing backup at $save. Restore first." >&2; exit 1; }
for name in "${extra[@]}"; do
    [[ ! -e "$dst/$name" ]] || { echo "Already installed: $name" >&2; exit 1; }
done
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
make -B -C products/BE-IIS-HPP-ADC-REVB/overlays/src/rpi BUILD_DIR="$work" "$work/$alias"
bash scripts/install/hpp/install.sh "$work/new" "$work/$alias"
fdtoverlay -i "${BOARD_DTB:-/boot/firmware/bcm2711-rpi-4-b.dtb}" -o "$work/check.dtb" "$work/new/$alias" \
    "$work/new/BE-IIS-HPP-RELEASE.dtbo" "$work/new/BE-IIS-HPP-ADC-I-device.dtbo"
if [[ "$1" == check ]]; then echo "Offline check passed. No changes."; exit 0; fi
eepdump /sys/bus/i2c/devices/0-0050/eeprom |
    awk -F'"' '/^dt_blob / {if ($2=="BE-IIS-HPP-ADC-I") ok=1} END{exit !ok}'
mkdir -m700 "$save"
cp "$dst/$alias" "$unit" "$loader" "$save/"
cp -r "$work/new" "$save/"
sha256sum "$dst/$alias" "$unit" "$loader" > "$save/original.sha256"
touch "$save/ready"
trap 'trap - ERR; restore' ERR
install -m755 "$platform/bin/apply-hat-overlays.sh" "$loader"
install -m644 "$platform/systemd/be-iis-hatpp.service" "$unit"
systemctl daemon-reload
for name in "${extra[@]}" "$alias"; do
    install -m644 "$save/new/$name" "$dst/$name"
done
sync
trap - ERR
echo "Ready for reboot. Backup $save"
