#!/usr/bin/env python3
"""Discover BE-IIS ADC HAT++ boards and read raw ADS8686S samples."""
import argparse
from pathlib import Path
import re
import time

SLOTS = {
    "I": {"addresses": (0x50,), "cs": 0, "busy": 6},
    "II": {"addresses": (0x60, 0x74), "cs": 1, "busy": 5},
    "III": {"addresses": (0x70, 0x76), "cs": 2, "busy": 12},
}
PRODUCT_PATTERN = re.compile(rb"BE-IIS-HPP-[A-Za-z0-9_-]+_v[0-9]+")


def product_from_eeprom(data):
    match = PRODUCT_PATTERN.search(data)
    return match.group().decode("ascii") if match else None


def read_product(slot, addresses):
    if slot == "I":
        path = Path("/proc/device-tree/hat/product")
        if path.exists():
            product = path.read_bytes().rstrip(b"\x00").decode("ascii", "replace")
            return product, str(path)

    errors = []
    for addr in addresses:
        for bus in (0, 1):
            path = Path(f"/sys/bus/i2c/devices/{bus}-{addr:04x}/eeprom")
            if not path.exists():
                continue
            try:
                product = product_from_eeprom(path.read_bytes())
                if product:
                    return product, str(path)
                errors.append(f"{path}: product string not found")
            except PermissionError:
                errors.append(f"{path}: permission denied (run with sudo)")
            except OSError as exc:
                errors.append(f"{path}: {exc}")
    return None, "; ".join(errors) or "EEPROM not found"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chip", default="/dev/gpiochip0")
    parser.add_argument("--mode", type=int, default=2, choices=range(4))
    parser.add_argument("--speed", type=int, default=100000)
    parser.add_argument("--samples", type=int, default=10)
    parser.add_argument("--shared-miso-safe", action="store_true",
                        help="Allow multiple ADC HATs when all release MISO while deselected")
    args = parser.parse_args()

    detected = {}
    print("HAT++ discovery:")
    for slot, spec in SLOTS.items():
        product, source = read_product(slot, spec["addresses"])
        print(f"  {slot}: {product or 'Not detected'} ({source})")
        if product and product.startswith("BE-IIS-HPP-ADC-"):
            detected[slot] = spec

    if not detected:
        raise SystemExit("No BE-IIS ADC HAT detected.")
    if len(detected) > 1 and not args.shared_miso_safe:
        raise SystemExit(
            "Multiple ADC HATs detected. Test with one ADC HAT or use "
            "--shared-miso-safe after verifying that all ADC HATs release MISO "
            "when deselected."
        )

    import gpiod
    from gpiod.line import Direction, Value
    import spidev

    devices = {}
    try:
        for slot, spec in detected.items():
            dev = Path(f"/dev/spidev0.{spec['cs']}")
            if not dev.exists():
                raise RuntimeError(f"{slot}: missing {dev}; check the ADC overlay")
            spi = spidev.SpiDev()
            spi.open(0, spec["cs"])
            devices[slot] = spi
            spi.mode = args.mode
            spi.max_speed_hz = args.speed
            spi.bits_per_word = 8

        lines = {23: gpiod.LineSettings(
            direction=Direction.OUTPUT, output_value=Value.INACTIVE)}
        for spec in detected.values():
            lines[spec["busy"]] = gpiod.LineSettings(direction=Direction.INPUT)

        with gpiod.request_lines(args.chip, consumer="beiis-ads8686s-test",
                                 config=lines) as gpio:
            print(f"Reading {len(detected)} ADC HAT(s); shared CONVST=GPIO23")
            for index in range(args.samples):
                gpio.set_value(23, Value.ACTIVE)
                time.sleep(0.001)
                gpio.set_value(23, Value.INACTIVE)
                time.sleep(0.002)
                parts = []
                for slot, spec in detected.items():
                    rx = devices[slot].xfer2([0, 0, 0, 0])
                    a = (rx[0] << 8) | rx[1]
                    b = (rx[2] << 8) | rx[3]
                    busy = int(gpio.get_value(spec["busy"]) == Value.ACTIVE)
                    parts.append(f"{slot}: A=0x{a:04X} B=0x{b:04X} BUSY={busy}")
                print(f"{index:02d} | " + " | ".join(parts))
                time.sleep(0.05)
    finally:
        for spi in devices.values():
            spi.close()


if __name__ == "__main__":
    main()
