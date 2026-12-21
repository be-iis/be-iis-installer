#!/usr/bin/env python3
"""Configure early GPIO13 reset for ADC stacks without touching live GPIOs."""
import argparse
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import tempfile

TREE = Path("/proc/device-tree")
EEPROM = Path("/sys/bus/i2c/devices")
MARK = b"# BE-IIS ADC early GPIO13 reset"
BLOCK = b"\n[all]\n" + MARK + b"\ngpio=13=op,dl\n"
ADC = "BE-IIS-HPP-ADC-REVB"
SLOTS = {"I": ("50",), "II": ("60", "74"), "III": ("70", "76")}


def releases_reset(tree):
    for name in tree.rglob("line-name"):
        if name.read_bytes().rstrip(b"\0") != b"BE-IIS-Power-on-reset":
            continue
        node = name.parent
        if (all((node / p).exists() for p in ("gpio-hog", "output-high"))
                and (node / "gpios").read_bytes() == struct.pack(">II", 13, 0)
                and all(not (d / "status").exists() or
                        (d / "status").read_bytes().rstrip(b"\0") in (b"ok", b"okay")
                        for d in (node, node.parent))):
            return True
    return False


def detect(tree, devices, overlays):
    product = tree / "hat/product"
    for slot, addresses in SLOTS.items():
        overlay = "BE-IIS-HPP-ADC-" + slot
        if overlays is not None and overlay + ".dtbo" not in overlays:
            continue
        if slot == "I" and product.exists():
            if product.read_bytes().rstrip(b"\0").split(b"_")[0] == overlay.encode():
                return slot
        for address in addresses:
            eeprom = devices / ("0-00" + address) / "eeprom"
            if not eeprom.exists():
                continue
            try:
                dump = subprocess.run(["eepdump", str(eeprom)], capture_output=True,
                                      timeout=5, check=True).stdout
            except (OSError, subprocess.SubprocessError):
                print(f"[WARN] Cannot identify {eeprom}")
                continue
            if re.search(rb'^dt_blob\s+"' + overlay.encode() + rb'"', dump, re.M):
                return slot
    return None


def might_set_reset(line):
    directive = line.split(b"#", 1)[0].strip().lower()
    if re.match(rb"include\s+", directive):
        return True
    if not re.match(rb"gpio\s*=", directive):
        return False
    fields = directive.split(b"=", 2)
    if len(fields) != 3:
        return True
    for group in fields[1].split(b","):
        bounds = group.split(b"-")
        if len(bounds) > 2 or not all(n.strip().isdigit() for n in bounds):
            return True
        if int(bounds[0]) <= 13 <= int(bounds[-1]):
            return True
    return False


def change(data, remove=False):
    if MARK in data and (data.count(MARK) != 1 or BLOCK not in data):
        raise ValueError("Edited or duplicate reset block. Inspect config.txt.")
    if remove:
        return data.replace(BLOCK, b"")
    for line in data.replace(BLOCK, b"").splitlines():
        # Includes can override pin selection in a different section.
        if might_set_reset(line):
            raise ValueError("Review existing gpio/include directives before installation.")
    return data if BLOCK in data else data + BLOCK


def replace(path, old, new):
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix="adc-backup-", delete=False) as b:
        b.write(old)
        b.flush()
        os.fsync(b.fileno())
        print("Backup:", b.name)
    f = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    tmp = Path(f.name)
    try:
        with f:
            f.write(new)
            f.flush()
            os.fsync(f.fileno())
        if tmp.stat().st_mode != path.stat().st_mode:
            tmp.chmod(path.stat().st_mode & 0o777)
        if path.read_bytes() != old:
            raise ValueError("Concurrent config.txt change. Aborting.")
        tmp.replace(path)
        os.sync()
        if path.read_bytes() != new:
            raise ValueError("Readback failed. Restore backup before reboot.")
    finally:
        tmp.unlink(missing_ok=True)


def run(action, path, tree=TREE, devices=EEPROM, overlays=None):
    if action != "remove":
        slot = detect(tree, devices, overlays)
        if not slot:
            print("[INFO] No eligible ADC detected. Skipping early reset.")
            return
        if not releases_reset(tree):
            print("[WARN] No active GPIO13 release for ADC", slot,
                  "- skipping. Recheck after boot with the slot-I overlay.")
            return
        print("[INFO] ADC", slot, "and GPIO13 release detected.")
    old = path.read_bytes()
    new = change(old, remove=action == "remove")
    if old == new:
        print("[INFO] No config change needed.")
    elif action == "check":
        print("[INFO] Ready to install. No changes.")
    else:
        replace(path, old, new)
        print("[INFO] Updated", path, "for the next boot.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("check", "install", "remove"))
    parser.add_argument("--report", type=Path, help="Restrict detection to built ADC overlays")
    args = parser.parse_args()
    config = Path("/boot/firmware/config.txt")
    if not config.is_file():
        config = Path("/boot/config.txt")
    try:
        built = None
        if args.report:
            built = json.loads(args.report.read_bytes())["installable"]["overlays"].get(ADC, [])
        run(args.action, config, overlays=built)
    except (OSError, ValueError, KeyError) as exc:
        parser.error(str(exc))
