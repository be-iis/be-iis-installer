#!/usr/bin/env python3
"""Discover BE-IIS ADC HAT++ boards and read raw ADS8686S samples."""
import argparse
from pathlib import Path
import re
import time

from adc_gpio import request_adc_gpio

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

    devices = {}
    device = args.chip
    try:
        import spidev

        for slot, spec in detected.items():
            device = f"/dev/spidev0.{spec['cs']}"
            if not Path(device).exists():
                raise RuntimeError(f"{slot}: missing {device}; check the ADC overlay")
            spi = spidev.SpiDev()
            devices[slot] = spi
            spi.open(0, spec["cs"])
            spi.mode = args.mode
            spi.max_speed_hz = args.speed
            spi.bits_per_word = 8

        device = args.chip
        busy_offsets = [spec["busy"] for spec in detected.values()]
        with request_adc_gpio(args.chip, busy_offsets, "beiis-ads8686s-test") as (trigger, busy):
            print(f"Reading {len(detected)} ADC HAT(s); shared CONVST=GPIO23")
            for index in range(args.samples):
                trigger(True)
                time.sleep(0.001)
                trigger(False)
                time.sleep(0.002)
                parts = []
                for slot, spec in detected.items():
                    device = f"/dev/spidev0.{spec['cs']}"
                    rx = devices[slot].xfer2([0, 0, 0, 0])
                    a = (rx[0] << 8) | rx[1]
                    b = (rx[2] << 8) | rx[3]
                    device = args.chip
                    busy_level = int(busy(spec["busy"]))
                    parts.append(f"{slot}: A=0x{a:04X} B=0x{b:04X} BUSY={busy_level}")
                print(f"{index:02d} | " + " | ".join(parts))
                time.sleep(0.05)
    except PermissionError as exc:
        denied = exc.filename or device
        group = "spi" if device.startswith("/dev/spidev") else "gpio"
        parser.exit(1, f"Cannot access {denied}: permission denied. "
                    f"Run with sudo or ask an administrator for access via the {group} group.\n")
    except ImportError as exc:
        parser.exit(1, f"ADC test failed: {exc}. Install python3-spidev and python3-libgpiod.\n")
    except (OSError, RuntimeError) as exc:
        parser.exit(1, f"ADC test failed: {exc}\n")
    finally:
        for spi in devices.values():
            spi.close()


if __name__ == "__main__":
    main()
