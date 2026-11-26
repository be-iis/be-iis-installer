#!/usr/bin/env python3
"""Convert BE-IIS ADC result CSV to a real-valued VCD waveform."""
import argparse
import csv
from itertools import chain, groupby
from math import isfinite
from pathlib import Path
import re


def waveform(source):
    rows = csv.DictReader(source)
    fields = {"scan", "slot", "channel", "name", "elapsed_s", "volts"}
    if not fields.issubset(rows.fieldnames or []):
        raise ValueError("Expected a BE-IIS ADC results CSV")
    scans = groupby(rows, key=lambda row: row["scan"])
    first = next(scans, None)
    if first is None:
        raise ValueError("The capture contains no samples")
    first_rows = list(first[1])
    signals = {}
    for row in first_rows:
        key = (row["slot"], row["channel"])
        if key[0] not in ("I", "II", "III") or not re.fullmatch(r"[AB][0-7]", key[1]):
            raise ValueError("Invalid slot or channel in results CSV")
        name = re.sub(r"[^A-Za-z0-9_]+", "_", row["name"]).strip("_")
        signal_id = "_".join(key)
        reference = f"{signal_id}_{name}_V" if name else f"{signal_id}_V"
        signals[key] = (signal_id, reference)

    def render():
        yield "$timescale 1 us $end\n$scope module adc $end\n"
        for signal_id, reference in signals.values():
            yield f"$var real 1 {signal_id} {reference} $end\n"
        yield "$upscope $end\n$enddefinitions $end\n"
        last = -1
        for row in chain(first_rows, chain.from_iterable(group for _, group in scans)):
            timestamp = round(float(row["elapsed_s"]) * 1_000_000)
            volts = float(row["volts"])
            if timestamp < max(last, 0) or not isfinite(volts):
                raise ValueError("Invalid timestamp or voltage in results CSV")
            if timestamp != last:
                yield f"#{timestamp}\n"
                last = timestamp
            signal_id, _ = signals[row["slot"], row["channel"]]
            yield f"r{volts:.9g} {signal_id}\n"

    return render()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        with args.source.open(encoding="utf-8-sig", newline="") as source:
            lines = waveform(source)
            with args.output.open("x", encoding="ascii", newline="\n") as output:
                output.writelines(lines)
    except (OSError, ValueError, csv.Error, KeyError, TypeError, OverflowError) as exc:
        parser.exit(1, f"Waveform export failed: {exc}\n")


if __name__ == "__main__":
    main()
