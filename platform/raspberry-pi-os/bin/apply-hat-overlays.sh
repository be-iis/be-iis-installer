#!/bin/bash
set -eo pipefail
failed=0

echo "BE-IIS ========================================"
echo "BE-IIS HAT++ System Integration"
echo "BE-IIS ========================================"
echo ""

echo "BE-IIS [1/2] Scanning BE-IIS HAT++ EEPROMs..."

# Instance mapping
declare -A INSTANCE_MAP=(
    ["0-0050"]="I"
    ["0-0060"]="II"
    ["0-0070"]="III"
    ["0-0074"]="IV"
    ["0-0076"]="V"
)

for eep in \
    /sys/bus/i2c/devices/0-0050/eeprom \
    /sys/bus/i2c/devices/0-0060/eeprom \
    /sys/bus/i2c/devices/0-0070/eeprom \
    /sys/bus/i2c/devices/0-0074/eeprom \
    /sys/bus/i2c/devices/0-0076/eeprom
do
    if [ -e "$eep" ]; then

        addr="$(basename "$(dirname "$eep")")"
        inst="${INSTANCE_MAP[$addr]}"

        if ! overlay="$(eepdump "$eep" | awk -F'"' '/^dt_blob /{print $2}')"; then
            echo "BE-IIS Instance $inst ($addr): EEPROM read failed" >&2
            failed=1
            continue
        fi

        if [ -n "$overlay" ]; then
            if [ "$inst" = "I" ]; then
                echo "BE-IIS Instance $inst ($addr): HAT detected → $overlay"
                echo "BE-IIS Instance $inst ($addr): Base instance (overlay handled by HAT+ autodetect)"
            else
                echo "BE-IIS Instance $inst ($addr): HAT detected → $overlay"
                echo "BE-IIS Instance $inst ($addr): Applying overlay..."
                if ! dtoverlay "$overlay"; then
                    echo "BE-IIS Instance $inst ($addr): Failed to apply $overlay" >&2
                    failed=1
                    continue
                fi
                echo "BE-IIS Instance $inst ($addr): Overlay applied"
            fi

        else
            echo "BE-IIS Instance $inst ($addr): EEPROM present, no overlay"
        fi
    fi
done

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
