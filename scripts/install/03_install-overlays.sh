#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="${1:-$(cd "$SCRIPT_DIR/../.." && pwd)}"
PRODUCTS_DIR="$REPO_ROOT/products"

log() {
    printf '[INFO] %s\n' "$*"
}

warn() {
    printf '[WARN] %s\n' "$*" >&2
}

die() {
    printf '[ERROR] %s\n' "$*" >&2
    exit 1
}

# -----------------------------------------------------------------------------
# Detect overlay target directory
# -----------------------------------------------------------------------------

if [[ -d /boot/firmware/overlays ]]; then
    OVERLAY_DST="/boot/firmware/overlays"
elif [[ -d /boot/overlays ]]; then
    OVERLAY_DST="/boot/overlays"
else
    die "No overlay directory found (expected /boot/firmware/overlays or /boot/overlays)"
fi

log "Using overlay destination: $OVERLAY_DST"

[[ -d "$PRODUCTS_DIR" ]] || die "Products directory not found: $PRODUCTS_DIR"

# -----------------------------------------------------------------------------
# Copy product overlays
# -----------------------------------------------------------------------------

# The full installer supplies the overlay products built in this invocation.
# Without a report, keep the standalone directory-scanning behavior.
declare -A eligible=()
if [[ -n "${2:-}" ]]; then
    overlays="$(python3 -c 'import json, sys
with open(sys.argv[1]) as f:
    for product, files in json.load(f)["installable"]["overlays"].items():
        for filename in files:
            print(f"{product}/{filename}")' "$2")"
    while IFS= read -r name; do
        [[ -z "$name" ]] || eligible["$name"]=1
    done <<< "$overlays"
fi

failed=0
count=0
products_seen=0

for product_dir in "$PRODUCTS_DIR"/BE-IIS*; do
    [[ -d "$product_dir" ]] || continue

    product_name="$(basename "$product_dir")"
    case "$product_name" in
        BE-IIS-HPP-SPE-NOISE|BE-IIS-HPP-T1S-ONSEMI-REVA) continue ;;
    esac

    overlay_build_dir="$product_dir/overlays/build/rpi"

    [[ -d "$overlay_build_dir" ]] || continue

    log "Processing $product_name"

    products_seen=$((products_seen + 1))

    found_dtbo=0

    for dtbo in "$overlay_build_dir"/*.dtbo; do
        [[ -e "$dtbo" ]] || continue
        key="$product_name/${dtbo##*/}"
        if [[ -n "${2:-}" && -z "${eligible[$key]:-}" ]]; then continue; fi

        # Only install overlays backed by a CURRENT .dts. Renamed overlays
        # may leave stale .dtbo outputs behind in build/rpi.
        stem="$(basename "$dtbo" .dtbo)"
        if [[ ! -f "$product_dir/overlays/src/rpi/$stem.dts" ]]; then
            warn "Skipping stale overlay $(basename "$dtbo"): no matching source .dts"
            continue
        fi
        unset 'eligible[$key]'
        found_dtbo=1

        if [[ "$stem" == BE-IIS-HPP-*-I ]]; then
            # The EEPROM basename is consumed by firmware. Keep the product
            # driver under a different name for the post-reset systemd stage.
            if ! sudo bash "$REPO_ROOT/scripts/install/hpp/install.sh" "$OVERLAY_DST" "$dtbo"; then
                warn "Failed to install HPP stack for $stem"
                failed=1
                continue
            fi
        elif ! sudo install -D -m 0644 "$dtbo" "$OVERLAY_DST/$stem.dtbo"; then
            warn "Failed to install $stem"
            failed=1
            continue
        fi

        count=$((count + 1))
    done

    if [[ "$found_dtbo" -eq 0 && -z "${2:-}" ]]; then
        warn "No .dtbo files found in: $overlay_build_dir"
    fi
done

for missing in "${!eligible[@]}"; do
    warn "Expected overlay unavailable: $missing"
    failed=1
done

log "Done"
log "Products with overlay build dir : $products_seen"
log "Overlays copied                 : $count"
exit "$failed"
