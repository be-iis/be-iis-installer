#!/usr/bin/env bash
# Install built HPP products. The firmware and Linux use different files for I.
set -euo pipefail
dst=$1
shift
source_dir=$(cd "$(dirname "$0")" && pwd)
build=$(mktemp -d)
trap 'rm -rf -- "$build"' EXIT
# Third-party registration uses three explicitly ordered files. Map their
# basenames to global nodes without inferring routing from the vendor name.
primary=""
if [[ ${1:-} == --nodes ]]; then
    if [[ $# != 6 || ! $2 =~ ^(II|III|IV|V)$ || ! $3 =~ ^(II|III|IV|V)$ || $2 == "$3" ]]; then
        echo "Usage: $0 DEST --nodes SECOND THIRD PRIMARY.dtbo SECOND.dtbo THIRD.dtbo" >&2
        exit 2
    fi
    nodes=(I "$2" "$3")
    shift 3
    declare -A seen=()
    for product in "$@"; do
        name=$(basename "$product" .dtbo)
        if [[ "$product" != *.dtbo || ! "$name" =~ ^[A-Za-z0-9][A-Za-z0-9_-]{0,83}$ ||
              "$name" == BE-IIS-* || "$name" == *-device || -n "${seen[$name]:-}" ]]; then
            echo "Invalid, duplicate or reserved overlay name: $name" >&2
            exit 1
        fi
        if [[ -e "$dst/$name.dtbo" && ! -f "$dst/hatpp-profiles/$name" ]]; then
            echo "Refusing to overwrite an unrelated overlay: $name" >&2
            exit 1
        fi
        fdtget -l "$product" / >/dev/null
        seen[$name]=1
    done
    primary=$(basename "$1" .dtbo)
    if [[ -e "$dst/$primary-device.dtbo" && ! -f "$dst/hatpp-profiles/$primary" ]]; then
        echo "Existing slot-I device file for $primary" >&2
        exit 1
    fi
    # Publish both secondary products before the slot-I firmware alias.
    set -- "$2" "$3" "$1"
    nodes=("${nodes[1]}" "${nodes[2]}" I)
    index=0
fi
for product in "$@"; do
    stem=$(basename "$product" .dtbo)
    if [[ -n "$primary" ]]; then
        printf '%s\n' "${nodes[index++]}" > "$build/node"
        install -D -m 0644 "$build/node" "$dst/hatpp-profiles/$stem"
    fi
    if [[ "$stem" != BE-IIS-HPP-*-I && "$stem" != "$primary" ]]; then
        install -D -m 0644 "$product" "$dst/$stem.dtbo"
        continue
    fi
    if ! fdtget -l "$product" / >/dev/null ||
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
