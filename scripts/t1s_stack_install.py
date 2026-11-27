#!/usr/bin/env python3
"""Stage, verify and restore T1S or all installer-built kernel modules.

Does not load/unload modules or reboot the machine.
"""
import argparse
import datetime
import fcntl
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from module_builds import PRODUCT_MODULES, T1S_OUTPUTS

ROOT = Path(__file__).resolve().parents[1]
KVER = os.uname().release
TARGET = Path("/lib/modules") / KVER / "updates"
BACKUPS = Path("/var/lib/be-iis/t1s-backups")
MANIFEST = "manifest.json"


def run(*args):
    proc = subprocess.run(args, text=True, capture_output=True, check=False)
    if proc.returncode:
        raise RuntimeError(f"{' '.join(map(str, args))}: {proc.stderr.strip()}")
    return proc.stdout.strip()


def require_root():
    if os.geteuid():
        raise RuntimeError("Use sudo for stage or rollback")


def module_paths(build, include_products):
    paths = [build / filename for filename in T1S_OUTPUTS]
    if include_products:
        for directory, _, filenames in PRODUCT_MODULES.values():
            paths.extend(ROOT / "build" / directory / name for name in filenames)
    return paths


def verify_build(build, paths):
    run(sys.executable, str(ROOT / "scripts/check_t1s_stack.py"), str(build))
    for path in paths:
        if not path.is_file():
            raise RuntimeError(f"Missing {path}")
        ver = run("modinfo", "-F", "vermagic", str(path)).split()
        if not ver or ver[0] != KVER:
            raise RuntimeError(f"Kernel vermagic mismatch: {path}")


def verify_installed(paths):
    for source in paths:
        dest = TARGET / source.name
        if not dest.is_file() or source.read_bytes() != dest.read_bytes():
            raise RuntimeError(f"Installed file verification failed: {dest}")


def backup_current(paths):
    import uuid
    label = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    dest = BACKUPS / (label + "-" + uuid.uuid4().hex[:8])
    dest.mkdir(mode=0o700)
    manifest = {"kernel": KVER, "files": {}, "status": "backup-created"}
    for source in paths:
        name = source.name
        target = TARGET / name
        file_entry = {"target": str(target), "existed": target.exists()}
        if target.exists():
            backup = dest / name
            shutil.copy2(target, backup)
            file_entry["backup"] = name
        manifest["files"][source.stem] = file_entry
    (dest / MANIFEST).write_text(json.dumps(manifest, indent=2) + "\n")
    return dest, manifest


def restore_files(folder, manifest):
    if manifest["kernel"] != KVER:
        raise RuntimeError("Backup kernel does not match running kernel")
    known_modules = {path.stem for path in module_paths(ROOT / "build/t1s-unified", True)}
    # Older full-install backups also contain the former SPE-NOISE modules.
    known_modules.update(("fpga-mgr", "fpga-bridge", "fpga-region", "of-fpga-region", "machxo2-spi"))
    if not manifest["files"].keys() <= known_modules:
        raise RuntimeError("Unknown module in backup manifest")
    for module, entry in manifest["files"].items():
        dest = Path(entry["target"])
        if dest != TARGET / (module + ".ko"):
            raise RuntimeError("Unsafe backup destination")
        if entry["existed"]:
            src = folder / dest.name
            if not src.is_file():
                raise RuntimeError(f"Backup file missing: {src}")
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest)
        else:
            dest.unlink(missing_ok=True)
    run("depmod", "-a", KVER)


def stage(build, paths):
    verify_build(build, paths)
    backup, manifest = backup_current(paths)
    try:
        TARGET.mkdir(parents=True, exist_ok=True)
        for src in paths:
            dest = TARGET / src.name
            temp = TARGET / (src.name + ".beiis-new")
            try:
                shutil.copy2(src, temp)
                temp.chmod(0o644)
                os.replace(temp, dest)
            finally:
                temp.unlink(missing_ok=True)
        run("depmod", "-a", KVER)
        verify_installed(paths)
        # Verify resolution points to our package, not another competing path.
        for src in paths:
            resolved = run("modinfo", "-k", KVER, "-F", "filename", src.stem)
            if Path(resolved).resolve() != (TARGET / src.name).resolve():
                raise RuntimeError(f"{src.stem} resolves to {resolved}, not staged module")
        manifest["status"] = "staged"
        (backup / MANIFEST).write_text(json.dumps(manifest, indent=2) + "\n")
    except Exception:
        restore_files(backup, manifest)
        raise
    print(f"STAGED: {len(paths)} modules; backup: {backup}")
    print("NOTICE: Loaded kernel modules are unchanged. Reboot manually after arranging recovery access.")
    print(f"Rollback (same running kernel): sudo python3 scripts/t1s_stack_install.py rollback {backup}")


def rollback(folder):
    folder = folder.resolve()
    if BACKUPS.resolve() not in folder.parents:
        raise RuntimeError("Rollback path must be inside the managed backup directory")
    manifest = json.loads((folder / MANIFEST).read_text())
    restore_files(folder, manifest)
    print("RESTORED: previous module files. Reboot required for previously loaded modules.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("check", "stage", "rollback"))
    parser.add_argument("backup", nargs="?", type=Path)
    parser.add_argument("--build", type=Path, default=ROOT / "build/t1s-unified")
    parser.add_argument("--all-modules", action="store_true",
                        help="Include the product modules from the normal installer build")
    args = parser.parse_args()
    if (args.action == "rollback") != (args.backup is not None):
        parser.error("a backup directory is required only for rollback")
    build = args.build.resolve()
    paths = module_paths(build, args.all_modules)
    try:
        if args.action == "check":
            verify_build(build, paths)
            print("PASS: build can be staged; no files changed")
        else:
            require_root()
            BACKUPS.mkdir(parents=True, exist_ok=True)
            with (BACKUPS / ".install.lock").open("a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                if args.action == "stage":
                    stage(build, paths)
                else:
                    rollback(args.backup)
    except (RuntimeError, OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
