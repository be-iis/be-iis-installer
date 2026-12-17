#!/usr/bin/env python3
"""Run independent BE-IIS product installers concurrently with progress and JSON reports."""
import argparse
import datetime as dt
import json
import os
import shutil
from pathlib import Path
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from collections import deque

from module_builds import PRODUCT_MODULES, T1S_PRODUCTS

ROOT = Path(__file__).resolve().parents[1]
KERNEL = os.uname().release
# Do not execute arbitrary product install.sh scripts: many are placeholders,
# and some may alter /boot or /lib/modules. Build targets are safe to discover.
# T1S compatibility is delegated once, after ordinary product tasks.
DRIVER_BUILDS = {
    "BE-IIS-HPP-T1L-REVB": ("adin1110", ["adin1110"]),
}
SHARED_DRIVER_OWNER = {
    "BE-IIS-HPP-MODBUS-REVB": "BE-IIS-HPP-UART-REVB",
    "BE-IIS-HPP-2T1L-REVA": "BE-IIS-HPP-T1L-REVB",
}
TC6_STACK = "OA-TC6 shared driver stack"

def have_outputs(directory, filenames):
    if not shutil.which("modinfo"):
        return False
    for name in filenames:
        module = ROOT / "build" / directory / name
        if not module.is_file():
            return False
        info = subprocess.run(["modinfo", "-F", "vermagic", str(module)],
                              capture_output=True, text=True)
        if info.returncode or info.stdout.split()[:1] != [KERNEL]:
            return False
    return True

def product_build_command(key, rebuild):
    if key not in PRODUCT_MODULES:
        return None
    directory, script, outputs = PRODUCT_MODULES[key]
    if not rebuild and have_outputs(directory, outputs):
        return None
    return ["bash", script]


ALIASES = {
    "power": "BE-IIS-HPP-POWER-REVA",
    "adi": "BE-IIS-HPP-T1S-ADI-REVA",
    "onsemi": "BE-IIS-HPP-T1S-ON-REVA",
    "microchip": "BE-IIS-HPP-T1S-REVB",
    "t1l": "BE-IIS-HPP-T1L-REVB",
    "can": "BE-IIS-HPP-CAN-FD-SIC-REVB",
    "can-revc": "BE-IIS-HPP-CAN-FD-SIC-REVB",
    "BE-IIS-HPP-CAN-FD-SIC-REVC": "BE-IIS-HPP-CAN-FD-SIC-REVB",
    "modbus": "BE-IIS-HPP-MODBUS-REVB",
    "uart": "BE-IIS-HPP-UART-REVB",
}

def discover_tasks():
    """Find every product; run only explicit build scripts and overlay Makefiles."""
    tasks = {}
    for product in sorted((ROOT / "products").iterdir()):
        if not product.is_dir() or not product.name.startswith("BE-IIS-"):
            continue
        key = product.name
        # Revision-specific documentation can share another product’s entire build.
        if key in ALIASES:
            continue
        # A directory left behind by a Git rename can contain ignored build
        # artifacts even after git pull. Never rediscover the retired product.
        if key == "BE-IIS-HPP-T1S-ONSEMI-REVA":
            continue
        if key == "BE-IIS-HPP-SPE-NOISE":
            tasks[key] = (key, [])
            continue
        steps = []
        if key in DRIVER_BUILDS:
            name, modules = DRIVER_BUILDS[key]
            steps.append((f"{name} native kernel driver check", [
                sys.executable, "scripts/check_kernel_modules.py", *modules
            ]))
        overlay = product / "overlays" / "src" / "rpi" / "Makefile"
        if overlay.is_file():
            for source in sorted(overlay.parent.glob("*.dts")):
                if source.name.endswith((".pp.dts", ".tmp.dts")):
                    continue
                target = source.with_suffix(".dtbo").name
                steps.append((f"Overlay {target}", [
                    "make", "-C", str(overlay.parent.relative_to(ROOT)), "--eval=.DELETE_ON_ERROR:",
                    f"../../build/rpi/{target}",
                ]))
        tasks[key] = (product.name, steps)
    return tasks

TASKS = discover_tasks()

SPINNER = "/-\\|"

def draw(states, active, active_output, selected, frame, plans, started, final=False):
    """Show completed-step percentage; never guess compiler substep progress."""
    interactive = sys.stdout.isatty() and not os.getenv("NO_COLOR")

    def tag(symbol):
        """Colour only state markers; preserve clean output in logs/pipes."""
        if not interactive:
            return f"[{symbol}]"
        colour = {
            "RUN": "34", "WAIT": "34",       # blue: pending or active
            "PASS": "32",                       # green: completed successfully
            "FAIL": "31",                       # red: failed
            "-": "33",                          # yellow: no build target
        }.get(symbol)
        return f"\033[{colour}m[{symbol}]\033[0m" if colour else f"[{symbol}]"

    def terminal_line(line):
        return f"\033[36m    {line}\033[0m" if interactive else f"    {line}"
    total = sum(len(plans[k]) for k in selected)
    completed = sum(len(states[k]) for k in selected)
    percent = round(100 * completed / total) if total else 100
    elapsed = int(time.monotonic() - started)
    lines = [
        f"BE-IIS build | Kernel {KERNEL} | {percent}% ({completed}/{total} tasks) | {elapsed}s elapsed",
        "",
    ]
    for key in selected:
        step_labels = [label for label, _command in plans[key]]
        finished = {task["step"]: task for task in states[key]}
        if not step_labels:
            lines.append(f"{tag('-')} {key}: No build target")
            continue

        product_failed = any(task["status"] == "failed" for task in finished.values())
        product_active = key in active
        product_done = len(finished) >= len(step_labels)
        product_symbol = "FAIL" if product_failed else ("RUN" if product_active else
                         ("PASS" if product_done else "WAIT"))
        lines.append(f"{tag(product_symbol)} {key}")

        # A product that has not started yet stays compact.  Its individual
        # steps are revealed only once work on that product actually begins.
        if (not finished and not product_active) or (product_done and not product_failed):
            continue

        active_label, _phase = active.get(key, (None, None))
        for label in step_labels:
            task = finished.get(label)
            if task:
                step_symbol = "PASS" if task["status"] == "ok" else "FAIL"
            elif label == active_label:
                step_symbol = "RUN"
            else:
                step_symbol = "WAIT"
            lines.append(f"  {tag(step_symbol)} {label}")
            # Show only the current line of the currently running command,
            # directly below that RUN step.  It is removed on completion.
            if step_symbol == "RUN":
                current = active_output.get(key, ())
                if current:
                    lines.append(terminal_line(current[-1]))
    lines.append("")
    if not final:
        lines.append("Progress counts completed tasks, not internal compiler work.")
    if interactive:
        sys.stdout.write("\x1b[2J\x1b[H")
    else:
        # Periodic snapshots also work in pipes and captured logs.
        lines.append("")
    print("\n".join(lines), flush=True)

def run_command(command, progress):
    try:
        env = os.environ.copy()
        env["BEIIS_BUILD_ONLY"] = "1"
        env["BEIIS_FORCE_BUILD"] = "1"
        proc = subprocess.Popen(command, cwd=ROOT, env=env, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, bufsize=1)
    except OSError as exc:
        return 127, str(exc)
    output = []
    try:
        for line in proc.stdout:
            output.append(line)
            low = line.lower()
            if any(word in low for word in ("downloading", "fetching", "grabbing thread", "source", "patch")):
                progress("Downloading / preparing kernel sources", line.rstrip())
            elif any(word in low for word in ("cc [m]", "ld [m]", "building", "  cc ", "  ld ")):
                progress("Compiling kernel modules", line.rstrip())
            elif "entering directory" in low:
                progress("Running make", line.rstrip())
            elif "nothing to be done" in low:
                progress("Up to date", line.rstrip())
            else:
                progress("Running", line.rstrip())
    except Exception as exc:
        output.append(f"Installer stream error: {exc}\n")
    return proc.wait(), "".join(output)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tasks", nargs="*", help="Product directory names or legacy aliases (default: all)")
    parser.add_argument("--for-install", action="store_true",
                        help="Include the complete shared module package when installing a T1S product")
    parser.add_argument("--list", action="store_true", help="List discovered products and build targets")
    parser.add_argument("--report", default="build/install-report.json")
    parser.add_argument("--jobs", type=int, default=3, help="Maximum parallel build workers (default 3)")
    parser.add_argument("--rebuild", action="store_true", help="Rebuild all selected kernel modules and overlays even if already built")
    args = parser.parse_args()
    if args.list:
        for alias, owner in ALIASES.items():
            if alias.startswith("BE-IIS-") and owner in TASKS:
                print(f"{alias}: shared build with {owner}")
        for key, (name, steps) in TASKS.items():
            extra = ["Kernel module build"] if SHARED_DRIVER_OWNER.get(key, key) in PRODUCT_MODULES else []
            extra += ["Shared T1S build/check"] if key in T1S_PRODUCTS else []
            labels = extra + [x[0] for x in steps if not x[0].endswith("native kernel driver check")]
            print(f"{key}: " + (", ".join(labels) if labels else "no build target (skipped)"))
        return 0
    if args.jobs < 1:
        parser.error("--jobs must be at least 1")
    product_selected = list(dict.fromkeys(ALIASES.get(k, k) for k in (args.tasks or list(TASKS))))
    for key in product_selected:
        if key not in TASKS:
            parser.error(f"unknown product: {key}")
    requested = product_selected.copy()
    if args.for_install and any(key in T1S_PRODUCTS for key in requested):
        for key in T1S_PRODUCTS:
            if key not in product_selected:
                print(f"Including {key} modules for the shared T1S package")
                product_selected.append(key)
    t1s_keys = [key for key in product_selected if key in T1S_PRODUCTS]
    if args.for_install and t1s_keys and not shutil.which("b4"):
        # Only the onsemi patch-series download needs b4. Local sources and
        # cached mailboxes still work when the distribution lacks the package.
        if not shutil.which("sudo") or subprocess.run(["sudo", "apt-get", "install", "-y", "b4"]).returncode:
            print("Warning: b4 unavailable. Continuing with available T1S sources and other HATs.",
                  file=sys.stderr)
    selected = list(product_selected)
    if t1s_keys:
        first_t1s = min(selected.index(key) for key in t1s_keys)
        selected.insert(first_t1s, TC6_STACK)
    # Prepare execution plans before starting any parallel workers.
    plans = {}
    if t1s_keys:
        plans[TC6_STACK] = [("Independent OA-TC6 provider", [
            "bash", "tools/kernel/t1s_unified_build.sh", "--core-only"
        ])]
    module_owners = {}
    for key in product_selected:
        plans[key] = []
        owner = SHARED_DRIVER_OWNER.get(key, key)
        if owner == key or owner not in product_selected:
            if owner in PRODUCT_MODULES:
                module_owners[key] = owner
            command = product_build_command(owner, args.rebuild)
            if command:
                plans[key].append(("Kernel module build", command))
        overlay_clean_added = False
        for label, command in TASKS[key][1]:
            # Native module availability is not a build target. The module
            # builder above is authoritative for T1L; keep overlays.
            if key not in requested or label.endswith("native kernel driver check"):
                continue
            if args.rebuild and label.startswith("Overlay ") and not overlay_clean_added:
                plans[key].append(("Device-tree clean", ["make", "-C", command[2], "clean"]))
                overlay_clean_added = True
            plans[key].append((label, command))
    for key in t1s_keys:
        plans[key].insert(0, ("T1S MAC-PHY modules", ["bash", "tools/kernel/t1s_macphy_build.sh", T1S_PRODUCTS[key]]))
    states = {key: [] for key in selected}
    active = {}
    active_output = {}
    lock = threading.Lock()
    report_path = ROOT / args.report
    report_path.parent.mkdir(parents=True, exist_ok=True)
    # Never retain compatibility claims from a previous build.
    compatibility_report = ROOT / "build/t1s-unified/compatibility-report.txt"
    if t1s_keys:
        compatibility_report.unlink(missing_ok=True)

    def worker(key, core_failed=False):
        for label, command in plans[key]:
            if core_failed and label == "T1S MAC-PHY modules":
                with lock:
                    states[key].append({"step": label, "command": command, "status": "failed",
                                        "returncode": 1, "output": "Requires the failed OA-TC6 provider build."})
                continue
            with lock:
                active[key] = (label, "Starting")
            def progress(status, line=""):
                with lock:
                    active[key] = (label, status)
                    if line:
                        active_output.setdefault(key, deque(maxlen=1)).append(line)
            try:
                code, output = run_command(command, progress)
            except Exception as exc:
                code, output = 127, str(exc)
            with lock:
                states[key].append({"step": label, "command": command,
                                    "status": "ok" if code == 0 else "failed",
                                    "returncode": code, "output": output})
                active.pop(key, None)
                active_output.pop(key, None)

    frame = 0
    started = time.monotonic()
    draw(states, active, active_output, selected, frame, plans, started)
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        futures = []
        tc6_future = None
        if t1s_keys:
            tc6_future = pool.submit(worker, TC6_STACK)
            futures.append(tc6_future)
        futures.extend(pool.submit(worker, key) for key in product_selected if key not in t1s_keys)
        t1s_workers_started = not t1s_keys
        while True:
            if tc6_future is not None and tc6_future.done() and not t1s_workers_started:
                tc6_future.result()
                t1s_workers_started = True
                core_failed = states[TC6_STACK][-1]["status"] != "ok"
                futures.extend(pool.submit(worker, key, core_failed) for key in t1s_keys)
            if t1s_workers_started and all(f.done() for f in futures):
                break
            with lock:
                if frame % 5 == 0 or sys.stdout.isatty():
                    draw(states, active, active_output, selected, frame, plans, started)
            frame += 1
            time.sleep(1.0)
        for future in futures:
            future.result()
    def step_passed(key, label):
        return any(step["step"] == label and step["status"] == "ok" for step in states[key])

    for key in requested:
        owner = SHARED_DRIVER_OWNER.get(key)
        if owner in module_owners and any(step["step"] == "Kernel module build" and step["status"] == "failed"
                                          for step in states[owner]):
            plans[key].append(("Shared kernel driver", []))
            states[key].append({"step": "Shared kernel driver", "command": [],
                                "status": "failed", "returncode": 1,
                                "output": f"See the kernel module build for {owner}."})

    compatibility_report_error = None
    t1s_complete = (set(t1s_keys) == set(T1S_PRODUCTS)
                    and step_passed(TC6_STACK, "Independent OA-TC6 provider")
                    and all(step_passed(key, "T1S MAC-PHY modules") for key in t1s_keys))
    if t1s_complete:
        # The core and MAC-PHY modules are now separate processes.  Produce
        # their common compatibility report only after all groups succeeded.
        report_proc = subprocess.run(
            ["bash", "tools/kernel/t1s_compatibility_report.sh"], cwd=ROOT,
            text=True, capture_output=True, check=False,
        )
        if report_proc.returncode:
            compatibility_report_error = (report_proc.stdout + report_proc.stderr).strip() or f"exit {report_proc.returncode}"
        elif not compatibility_report.is_file():
            compatibility_report_error = "T1S compatibility report was not written"
    draw(states, active, active_output, selected, frame, plans, started, final=True)
    report = {"timestamp": dt.datetime.now(dt.timezone.utc).isoformat(),
              "kernel": KERNEL, "tasks": states}
    # Cached modules were already checked for this kernel during planning.
    # A failed rebuild must never make artifacts from an earlier run eligible.
    ready_modules = [owner for key, owner in module_owners.items()
                     if all(step["status"] == "ok" for step in states[key]
                            if step["step"] == "Kernel module build")]
    ready_overlays = {
        key: [step["step"].removeprefix("Overlay ") for step in states[key]
              if step["step"].startswith("Overlay ") and step["status"] == "ok"]
        for key in requested
    }
    if t1s_complete and compatibility_report_error is None:
        ready_modules.append("t1s-unified")
        report["t1s_compatibility_report"] = {
            "path": str(compatibility_report),
            "content": compatibility_report.read_text(encoding="utf-8"),
        }
    elif t1s_keys and step_passed(TC6_STACK, "Independent OA-TC6 provider"):
        # Stage independently validated consumers with their shared provider.
        ready_modules.extend(key for key in t1s_keys if step_passed(key, "T1S MAC-PHY modules"))
    report["installable"] = {"module_groups": ready_modules, "overlays": ready_overlays}
    if compatibility_report_error:
        report["t1s_compatibility_report_error"] = compatibility_report_error
    report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    failed = sum(x["status"] == "failed" and not x.get("recovered") for group in states.values() for x in group)
    total_failed = failed + bool(compatibility_report_error)
    print(f"Report: {report_path} | Failed steps: {total_failed}")
    green = sum(bool(states[key]) and all(step["status"] == "ok" for step in states[key]) for key in selected)
    red = sum(any(step["status"] == "failed" for step in states[key]) for key in selected)
    yellow = len(selected) - green - red
    print(f"BUILD TRAFFIC LIGHT: GREEN={green} | YELLOW (skipped/not run)={yellow} | RED={red}")
    if compatibility_report_error:
        print("Compatibility report failed:\n" + compatibility_report_error, file=sys.stderr)
    if "t1s_compatibility_report" in report:
        print("\n" + report["t1s_compatibility_report"]["content"].rstrip())
    return 1 if total_failed else 0

if __name__ == "__main__":
    sys.exit(main())
