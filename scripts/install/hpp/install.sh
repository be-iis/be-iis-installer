#!/usr/bin/env bash
# Install built HPP products. The firmware and Linux use different files for I.
set -euo pipefail
dst=$1
shift
source_dir=$(cd "$(dirname "$0")" && pwd)
build=$(mktemp -d)
trap 'rm -rf -- "$build"' EXIT
for product in "$@"; do
    stem=$(basename "$product" .dtbo)
    if [[ "$stem" != BE-IIS-HPP-*-I ]]; then
        install -D -m 0644 "$product" "$dst/$stem.dtbo"
        continue
    fi
    if ! fdtget "$product" / compatible >/dev/null ||
       fdtget "$product" /__fixups__ i2c0 >/dev/null 2>&1; then
        echo "Rebuild stale slot I product $product before installing" >&2
        exit 1
    fi
    base=BE-IIS-HPP
    if [[ "$stem" == BE-IIS-HPP-POWER-I ]]; then
        base=BE-IIS-HPP-POWER-BASE
    fi
    for name in BE-IIS-HPP BE-IIS-HPP-RELEASE "$base"; do
        [[ ! -f "$build/$name.dtbo" ]] || continue
        dtc -@ -I dts -O dtb -o "$build/$name.dtbo" "$source_dir/$name.dts"
        install -D -m 0644 "$build/$name.dtbo" "$dst/$name.dtbo"
    done
    install -D -m 0644 "$product" "$dst/$stem-device.dtbo"
    # Publish the boot alias last. Existing EEPROMs keep their dt_blob names.
    install -D -m 0644 "$build/$base.dtbo" "$dst/$stem.dtbo"
done
