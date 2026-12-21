#!/usr/bin/env bash
# Offline check on a Pi with matching headers. No live overlays or GPIO writes.
set -euo pipefail
cd "$(dirname "$0")/.."
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
include=${DT_INCLUDE:-/usr/src/linux-headers-$(uname -r | sed 's/-rpi-.*//')-common-rpi/include}
for source in products/*/overlays/src/rpi/BE-IIS-HPP-*-I*.dts; do
    cpp -nostdinc -I"$include" -I"$(dirname "$source")" -undef -x assembler-with-cpp "$source" |
        dtc -q -@ -I dts -O dtb -o "$work/$(basename "$source" .dts).dtbo"
done
bash scripts/install/hpp/install.sh "$work/boot" "$work"/*.dtbo
if (( ! $# )); then
    set -- /boot/firmware/{bcm2711-rpi-4-b,bcm2712-rpi-5-b}.dtb
fi
cd "$work/boot"
for tree in "$@"; do
    gpio=$(fdtget "$tree" /__symbols__ gpio)
    spi=$(fdtget "$tree" /__symbols__ spi0)
    for alias in *-I.dtbo; do
        fdtoverlay -i "$tree" -o base.dtb "$alias"
        test "$(fdtget base.dtb "$gpio/be-iis-reset-hold" status)" = okay
        test "$(fdtget base.dtb "$gpio/be-iis-porst" status)" = disabled
        test "$(fdtget base.dtb "$spi" num-cs)" = 3
        fdtoverlay -i base.dtb -o after.dtb BE-IIS-HPP-RELEASE.dtbo "${alias%.dtbo}-device.dtbo"
        test "$(fdtget after.dtb "$gpio/be-iis-reset-hold" status)" = disabled
        test "$(fdtget after.dtb "$gpio/be-iis-porst" status)" = okay
    done
    fdtoverlay -i "$tree" -o stack.dtb BE-IIS-HPP{,-RELEASE,-T1S-I-device,-ADC-II,-CAN-SIC-III}.dtbo
    fdtget stack.dtb "$spi/ethernet@0" compatible
    fdtget stack.dtb "$spi/adc@1" compatible
    fdtoverlay -i "$tree" -o stack.dtb BE-IIS-HPP{,-RELEASE,-ADC-I-device,-T1S-III}.dtbo
    fdtget stack.dtb "$spi/adc@0" compatible
    fdtget stack.dtb "$spi/ethernet@2" compatible
    echo "$tree passed"
done
