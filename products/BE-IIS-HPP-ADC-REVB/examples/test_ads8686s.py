#!/usr/bin/env python3
"""Scan all 16 inputs on each detected BE-IIS ADC HAT++."""
import argparse
import time

from adc_capture import (Channel, adc_slots, add_hardware_options, discover,
                         hardware, nominal_volts, plan_scan)
from adc_gpio import CONVST

RANGE_V = 10.0


def format_reading(channel, code):
    volts = nominal_volts(code, channel.range_v)
    return f"{channel.channel} {volts:+8.4f} V (0x{code:04X})"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    add_hardware_options(parser)
    parser.add_argument("--scans", "--samples", type=int, default=1,
                        help="Number of complete 16-channel scans (default: 1)")
    args = parser.parse_args()
    if args.scans < 1 or args.speed < 1:
        parser.error("Scan count and SPI speed must be positive")

    print("HAT++ discovery:")
    boards = discover()
    for slot, info in boards.items():
        print(f"  {slot}: {info['product'] or 'Not detected'} ({info['source']})")

    slots = adc_slots(boards)
    if not slots:
        raise SystemExit("No BE-IIS ADC HAT detected.")

    channels = [Channel(slot, f"{bank}{i}", f"{bank}{i}", True, RANGE_V)
                for slot in sorted(slots) for bank in "AB" for i in range(8)]
    plan = plan_scan(channels)
    try:
        with hardware(channels, args.chip, args.mode, args.speed, args.shared_miso,
                      boards=boards) as sample:
            start = time.monotonic()
            for scan in range(1, args.scans + 1):
                print(f"\nScan {scan}/{args.scans} | Range ±{RANGE_V:g} V | shared CONVST=GPIO{CONVST}")
                for step in plan:
                    _, _, results = sample(step, start)
                    for slot, (a, b) in results.items():
                        ch_a, ch_b = step[slot]
                        print(f"{slot:>3} | {format_reading(ch_a, a)} | {format_reading(ch_b, b)}")
    except PermissionError as exc:
        parser.exit(1, f"ADC test failed: {exc}. Run with sudo or check SPI and GPIO permissions.\n")
    except ImportError as exc:
        parser.exit(1, f"ADC test failed: {exc}. Install python3-spidev and python3-libgpiod.\n")
    except (OSError, RuntimeError) as exc:
        parser.exit(1, f"ADC test failed: {exc}\n")


if __name__ == "__main__":
    main()
