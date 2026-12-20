#!/usr/bin/env python3
"""Capture BE-IIS-HPP-ADC measurements using CSV profiles."""
import argparse
import csv
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from itertools import zip_longest
from math import isfinite, sin
from pathlib import Path
import re
import signal
from threading import Event
import time
from uuid import uuid4

from adc_gpio import request_adc_gpio

SLOTS = {
    "I": {"addresses": (0x50,), "cs": 0, "busy": 6},
    "II": {"addresses": (0x60, 0x74), "cs": 1, "busy": 5},
    "III": {"addresses": (0x70, 0x76), "cs": 2, "busy": 12},
}
PRODUCT_PATTERN = re.compile(rb"BE-IIS-HPP-[A-Za-z0-9_-]+_v[0-9]+")

FIELDS = ("slot", "channel", "name", "enabled", "range_v")
RESULT_FIELDS = ("timestamp_utc", "elapsed_s", "scan", "slot", "channel",
                 "name", "range_v", "raw", "volts")
RANGES = {2.5: 1, 5.0: 2, 10.0: 3}
DEVICE_ID_REGISTER = 0x10
ADS8686S_DEVICE_ID = 0x02


@dataclass(frozen=True)
class Channel:
    slot: str
    channel: str
    name: str
    enabled: bool
    range_v: float

    @property
    def index(self):
        return int(self.channel[1])


def read_profile(source):
    reader = csv.DictReader(source, strict=True)
    if reader.fieldnames is None or sorted(reader.fieldnames) != sorted(FIELDS):
        raise ValueError("Expected CSV columns: " + ", ".join(FIELDS))
    channels = {}
    for row in reader:
        line = reader.line_num
        if None in row or None in row.values():
            raise ValueError(f"CSV line {line}: wrong number of columns")
        slot, channel, name, enabled, voltage = (row[key].strip() for key in FIELDS)
        if slot not in SLOTS or channel not in {f"{bank}{i}" for bank in "AB" for i in range(8)}:
            raise ValueError(f"CSV line {line}: expected slot I/II/III and channel A0–A7/B0–B7")
        if not name or len(name) > 100 or not name.isprintable():
            raise ValueError(f"CSV line {line}: name must contain 1–100 printable characters")
        if enabled not in {"0", "1"}:
            raise ValueError(f"CSV line {line}: enabled must be 0 or 1")
        try:
            range_v = float(voltage)
        except ValueError:
            range_v = None
        if range_v not in RANGES:
            raise ValueError(f"CSV line {line}: range_v must be 2.5, 5 or 10")
        key = (slot, channel)
        if key in channels:
            raise ValueError(f"CSV line {line}: duplicate {slot}/{channel}")
        channels[key] = Channel(slot, channel, name, enabled == "1", range_v)
    if not any(channel.enabled for channel in channels.values()):
        raise ValueError("Enable at least one channel")
    return list(channels.values())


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


def discover():
    return {
        slot: dict(zip(("product", "source"), read_product(slot, spec["addresses"])))
        for slot, spec in SLOTS.items()
    }


def adc_slots(boards):
    return {slot for slot, info in boards.items()
            if (info["product"] or "").startswith("BE-IIS-HPP-ADC-")}


def nominal_volts(code, range_v):
    signed = code - 65536 if code >= 32768 else code
    return signed * range_v / 32768


def plan_scan(channels):
    pairs = {}
    for slot in SLOTS:
        active = sorted((c for c in channels if c.enabled and c.slot == slot),
                        key=lambda c: c.channel)
        if active:
            pairs[slot] = list(zip_longest(
                (c for c in active if c.channel.startswith("A")),
                (c for c in active if c.channel.startswith("B")),
            ))
    # Schedule one A/B pair per board for each shared conversion trigger.
    return [dict(zip(pairs, column)) for column in zip_longest(*pairs.values())]


def register_transfer(spi, word):
    return int.from_bytes(bytes(spi.xfer2(list(word.to_bytes(2, "big")))), "big")


def write_register(spi, address, value):
    register_transfer(spi, 0x8000 | (address << 9) | value)


def verify_register(spi, address, value):
    register_transfer(spi, address << 9)
    actual = register_transfer(spi, 0)
    # The serial readback carries the register payload without the address.
    if (actual & 0x01FF) != value:
        raise RuntimeError(f"Register 0x{address:02X}: received 0x{actual:04X}, "
                           f"expected payload 0x{value:03X}")


@contextmanager
def hardware(channels, chip, mode, speed, shared_miso, *, boards=None):
    detected = adc_slots(discover() if boards is None else boards)
    wanted = {c.slot for c in channels if c.enabled}
    if missing := wanted - detected:
        raise RuntimeError("ADC HAT missing in slot(s) " + ", ".join(sorted(missing)))
    if len(detected) > 1 and not shared_miso:
        raise RuntimeError("Multiple ADC HATs detected. Confirm MISO tri-state on every "
                           "board before using --shared-miso-safe.")

    import spidev

    busy_offsets = [SLOTS[slot]["busy"] for slot in wanted]
    with ExitStack() as stack:
        # Acquire CONVST before any SPI writes to exclude another capture process.
        trigger, busy = stack.enter_context(request_adc_gpio(chip, busy_offsets, "beiis-adc"))
        devices = {}
        for slot in sorted(wanted):
            spi = spidev.SpiDev()
            stack.callback(spi.close)
            cs = SLOTS[slot]["cs"]
            try:
                spi.open(0, cs)
            except FileNotFoundError as exc:
                raise RuntimeError(f"Slot {slot}: missing /dev/spidev0.{cs}, check the ADC overlay") from exc
            spi.mode = mode
            spi.max_speed_hz = speed
            spi.bits_per_word = 8
            devices[slot] = spi
            registers = {address: 0xFF for address in range(4, 8)}
            for channel in channels:
                if channel.slot == slot and channel.enabled:
                    address = 4 + 2 * (channel.channel[0] == "B") + channel.index // 4
                    shift = 2 * (channel.index % 4)
                    registers[address] &= ~(3 << shift)
                    registers[address] |= RANGES[channel.range_v] << shift
            try:
                verify_register(spi, DEVICE_ID_REGISTER, ADS8686S_DEVICE_ID)
                write_register(spi, 2, 0)
                for address, value in registers.items():
                    write_register(spi, address, value)
                    verify_register(spi, address, value)
                verify_register(spi, 2, 0)
                # The built-in patterns verify both conversion-word positions.
                write_register(spi, 3, 0xBB)
                verify_register(spi, 3, 0xBB)
            except RuntimeError as exc:
                raise RuntimeError(f"Slot {slot}: {exc}") from exc

        def convert(selection):
            # Timestamp the trigger after all channel-selection transfers.
            timestamp = datetime.now(timezone.utc)
            triggered = time.monotonic()
            trigger(True)
            time.sleep(0.001)
            trigger(False)
            time.sleep(0.002)
            results = {}
            for slot in selection:
                if busy(SLOTS[slot]["busy"]):
                    raise RuntimeError(f"Slot {slot}: BUSY stayed active")
                data = bytes(devices[slot].xfer2([0, 0, 0, 0]))
                results[slot] = (int.from_bytes(data[:2], "big"),
                                 int.from_bytes(data[2:], "big"))
            return timestamp, triggered, results

        # The first conversion after changing CHANNEL_SEL still uses the old pair.
        convert(devices)
        _, _, test_words = convert(devices)
        for slot, words in test_words.items():
            if words != (0xAAAA, 0x5555):
                raise RuntimeError(f"Slot {slot}: ADC test patterns expected AAAA/5555, "
                                   f"received {words[0]:04X}/{words[1]:04X}")

        selected = dict.fromkeys(devices, 0xBB)

        def sample(step, _start):
            active = {slot: pair for slot, pair in step.items() if pair is not None}
            changed = {}
            for slot, (a, b) in active.items():
                value = ((b.index if b else 0) << 4) | (a.index if a else 0)
                if value != selected[slot]:
                    write_register(devices[slot], 3, value)
                    selected[slot] = value
                    changed[slot] = devices[slot]
            if changed:
                convert(changed)
            return convert(active)

        yield sample


@contextmanager
def simulation(*_):
    def sample(step, start):
        timestamp = datetime.now(timezone.utc)
        triggered = time.monotonic()
        elapsed = triggered - start
        results = {
            slot: tuple(int(24000 * sin(elapsed * (2 + c.index) + c.index
                                       + (c.channel[0] == "B"))) & 0xFFFF if c else 0
                        for c in pair)
            for slot, pair in step.items() if pair is not None
        }
        return timestamp, triggered, results

    yield sample


def capture(channels, out, stop, scans, interval, *, simulate=False,
            chip="/dev/gpiochip0", mode=2, speed=100000, shared_miso=False, on_row=None):
    if scans < 0 or not isfinite(interval) or interval < 0:
        raise ValueError("Scans and interval must be non-negative and finite")
    if speed < 1:
        raise ValueError("SPI speed must be positive")
    plan = plan_scan(channels)
    start_device = simulation if simulate else hardware
    with start_device(channels, chip, mode, speed, shared_miso) as sample:
        writer = csv.DictWriter(out, RESULT_FIELDS)
        writer.writeheader()
        out.flush()
        start = time.monotonic()
        scan = 0
        while not stop.is_set() and (not scans or scan < scans):
            scan_start = time.monotonic()
            for step in plan:
                if stop.is_set():
                    return
                timestamp, triggered, results = sample(step, start)
                elapsed = triggered - start
                for slot, words in results.items():
                    for channel, code in zip(step[slot], words):
                        if channel is None:
                            continue
                        row = dict(timestamp_utc=timestamp.isoformat(timespec="microseconds"),
                                   elapsed_s=round(elapsed, 6),
                                   scan=scan, slot=slot, channel=channel.channel,
                                   name=channel.name, range_v=channel.range_v,
                                   raw=code, volts=round(nominal_volts(code, channel.range_v), 8))
                        writer.writerow(row)
                        if on_row:
                            on_row(row)
                out.flush()
            scan += 1
            if not scans or scan < scans:
                stop.wait(max(0, interval - (time.monotonic() - scan_start)))


def output_path(directory, label, simulate):
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    prefix = "sim-" if simulate else ""
    return directory / f"{prefix}{stamp}-{label}-{uuid4().hex[:8]}.csv"


def add_hardware_options(parser):
    parser.add_argument("--chip", default="/dev/gpiochip0")
    parser.add_argument("--mode", type=int, choices=range(4), default=2)
    parser.add_argument("--speed", type=int, default=100000)
    parser.add_argument("--shared-miso-safe", dest="shared_miso", action="store_true",
                        help="Allow multiple ADC HATs when all release MISO while deselected")


def add_device_options(parser):
    parser.add_argument("--simulate", action="store_true")
    add_hardware_options(parser)


def device_options(args):
    return {key: getattr(args, key) for key in ("simulate", "chip", "mode", "speed", "shared_miso")}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profiles", type=Path, nargs="*")
    parser.add_argument("--discover", action="store_true")
    parser.add_argument("--scans", type=int, default=10, help="0 runs until stopped")
    parser.add_argument("--interval", type=float, default=0.25, help="Seconds between scan starts")
    parser.add_argument("--output-dir", type=Path, default=Path("results"))
    add_device_options(parser)
    args = parser.parse_args()
    if args.discover:
        for slot, info in discover().items():
            print(f"{slot}: {info['product'] or 'Not detected'} ({info['source']})")
        if not args.profiles:
            return
    if not args.profiles or (args.scans == 0 and len(args.profiles) != 1):
        parser.error("Supply one or more CSV profiles, or exactly one for continuous capture")
    stop = Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    try:
        profiles = []
        for profile in args.profiles:
            with profile.open(encoding="utf-8-sig", newline="") as source:
                profiles.append((profile.stem, read_profile(source)))
        args.output_dir.mkdir(parents=True, exist_ok=True)
        for label, channels in profiles:
            if stop.is_set():
                break
            path = output_path(args.output_dir, label, args.simulate)
            with path.open("x", encoding="utf-8", newline="") as out:
                capture(channels, out, stop, args.scans, args.interval, **device_options(args))
            print(path, flush=True)
    except (OSError, ValueError, csv.Error, RuntimeError, ImportError) as exc:
        parser.exit(1, f"Capture failed: {exc}\n")


if __name__ == "__main__":
    main()
