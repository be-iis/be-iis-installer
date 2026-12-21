#!/bin/bash
set -eo pipefail
failed=0

echo "BE-IIS ========================================"
echo "BE-IIS HAT++ System Integration"
echo "BE-IIS ========================================"
echo ""

echo "BE-IIS [1/2] Scanning BE-IIS HAT++ EEPROMs..."

# Only the new firmware overlay owns the reset hold node. Legacy boot
# overlays already registered slot I and must never be reset in service.
tree=/proc/device-tree
hpp=0
if [[ -f "$tree/__symbols__/gpio" ]]; then
    gpio="$tree$(tr -d '\0' < "$tree/__symbols__/gpio")"
    if [[ -d "$gpio/be-iis-reset-hold" ]]; then
        hpp=1
        state="$(tr -d '\0' < "$gpio/be-iis-reset-hold/status")"
        if [[ "$state" == okay ]]; then
            # A second service invocation must never pulse a live stack.
            if ! pinctrl get 13 | grep -Eq '\| lo([[:space:]]|$)'; then
                echo "GPIO13 is not held low, refusing to start HPP devices" >&2
                exit 1
            fi
            sleep 0.1
            dtoverlay BE-IIS-HPP-RELEASE
        fi
        sleep 0.02
        if [[ "$(tr -d '\0' < "$gpio/be-iis-reset-hold/status")" != disabled ||
              "$(tr -d '\0' < "$gpio/be-iis-porst/status")" != okay ]] ||
           ! pinctrl get 13 | grep -Eq '\| hi([[:space:]]|$)'; then
            echo "GPIO13 reset release failed, refusing to start HPP devices" >&2
            exit 1
        fi
    fi
fi

# Address selects the global node. II and III are local product variants
# which can also occupy IV and V. Never key ownership by the suffix.
declare -A nodes=([50]=I [60]=II [70]=III [74]=IV [76]=V)
profiles=/boot/firmware/overlays/hatpp-profiles
[[ -d /boot/firmware/overlays ]] || profiles=/boot/overlays/hatpp-profiles
declare -A loaded=()
declare -A owners=()
for addr in 50 60 70 74 76; do
    inst="${nodes[$addr]}"
    eep="/sys/bus/i2c/devices/0-00$addr/eeprom"
    if [[ "$inst" == I && "$hpp" == 0 ]]; then
        continue
    fi
    if [[ "$inst" == I ]]; then
        for attempt in {1..50}; do
            [[ ! -e "$eep" ]] || break
            sleep 0.1
        done
    fi
    if [[ ! -e "$eep" ]]; then
        continue
    fi
    if ! overlay="$(eepdump "$eep" | awk -F'"' '/^dt_blob /{print $2}')"; then
        echo "BE-IIS $inst ($addr): EEPROM read failed" >&2
        failed=1
        continue
    fi
    [[ -n "$overlay" ]] || continue
    # Never pass a path, option, parameter or unregistered third-party
    # name from an EEPROM to the privileged overlay loader.
    if [[ ! "$overlay" =~ ^[A-Za-z0-9][A-Za-z0-9_-]{0,83}$ ]]; then
        echo "BE-IIS $inst ($addr): invalid overlay name" >&2
        failed=1
        continue
    fi
    if [[ "$overlay" == BE-IIS-HPP-* ]]; then
        case "$inst" in
            I) variant=I ;;
            II|IV) variant=II ;;
            III|V) variant=III ;;
        esac
        if [[ "$overlay" != BE-IIS-HPP-?*-"$variant" ]]; then
            echo "BE-IIS $inst ($addr): unexpected local variant" >&2
            failed=1
            continue
        fi
    elif [[ ! -f "$profiles/$overlay" || "$(<"$profiles/$overlay")" != "$inst" ]]; then
        echo "HPP $inst ($addr): no matching installed profile for $overlay" >&2
        failed=1
        continue
    fi
    if [[ -n "${owners[$overlay]:-}" ]]; then
        echo "HPP $inst ($addr): $overlay already assigned to ${owners[$overlay]}" >&2
        failed=1
        continue
    fi
    owners[$overlay]="$inst"
    if [[ "$inst" == I ]]; then
        overlay+="-device"
    fi
    echo "BE-IIS $inst ($addr): $overlay"
    if dtoverlay -l | awk -v needle="$overlay" '$2 == needle {seen=1} END {exit !seen}'; then
        echo "Already applied"
    elif ! dtoverlay "$overlay"; then
        echo "Failed to apply $overlay" >&2
        failed=1
        continue
    fi
    loaded[$inst]="$overlay"
done
if [[ "$hpp" == 1 && -z "${loaded[I]:-}" ]]; then
    echo "BE-IIS HPP: missing slot I product" >&2
    failed=1
fi

echo ""
echo "BE-IIS [2/2] Loading BE-IIS kernel modules..."

modules=(
    lan865x
    microchip_t1s
    oa_tc6
    adin1110
    ks8851
    mcp251xfd
    sc16is7xx
    sc16is7xx_i2c
)

for mod in "${modules[@]}"; do
    if modinfo "$mod" >/dev/null 2>&1; then
        echo "BE-IIS Loading module: $mod"
        if ! modprobe "$mod"; then
            echo "BE-IIS Failed to load $mod" >&2
            failed=1
        fi
    else
        echo "BE-IIS Module not available: $mod"
    fi
done

echo ""
echo "BE-IIS Applying BE-IIS serial udev integration..."
if [ -x /usr/local/sbin/apply-beiis-serial-udev.sh ]; then
    /usr/local/sbin/apply-beiis-serial-udev.sh || failed=1
else
    echo "BE-IIS Serial udev integration script not found or not executable"
fi

echo ""
echo "BE-IIS HAT++ system integration complete."
exit "$failed"
