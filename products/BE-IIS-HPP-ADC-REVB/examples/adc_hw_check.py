#!/usr/bin/env python3
"""Check ADS8686S communication and zero readings on all grounded inputs."""
import argparse
import io
from math import isfinite
from threading import Event

from adc_capture import ADS8686S_DEVICE_ID, Channel, SLOTS, capture


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("slot", choices=SLOTS, help="HAT++ position")
    parser.add_argument("--chip", default="/dev/gpiochip0", help="Header GPIO controller")
    parser.add_argument("--tolerance-mv", type=float, default=50.0,
                        help="Maximum absolute reading in mV (default: 50)")
    args = parser.parse_args()
    if not isfinite(args.tolerance_mv) or args.tolerance_mv <= 0:
        parser.error("--tolerance-mv must be positive and finite")

    channels = [Channel(args.slot, f"{bank}{index}", f"{bank}{index}", True, 2.5)
                for bank in "AB" for index in range(8)]
    peaks = {}

    def record(row):
        name = row["channel"]
        value = row["volts"] * 1000
        if name not in peaks or abs(value) > abs(peaks[name]):
            peaks[name] = value

    try:
        capture(channels, io.StringIO(), Event(), scans=5, interval=0,
                chip=args.chip, on_row=record)
    except (ImportError, OSError, RuntimeError) as exc:
        parser.exit(1, f"FAIL: {exc}\n")

    print(f"PASS ADS8686S Device_ID=0x{ADS8686S_DEVICE_ID:02X} and SPI test patterns")
    passed = True
    for channel in channels:
        value = peaks[channel.channel]
        within_limit = abs(value) <= args.tolerance_mv
        passed &= within_limit
        print(f"{'PASS' if within_limit else 'FAIL'} {channel.channel}: {value:+8.2f} mV peak")
    print(f"{'PASS' if passed else 'FAIL'} Grounded inputs (limit ±{args.tolerance_mv:g} mV)")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
