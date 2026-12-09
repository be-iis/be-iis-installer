"""Regression tests for staging one HAT when another HAT fails."""
import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import t1s_stack_install as modules


T1L = "BE-IIS-HPP-T1L-REVB"
CAN = "BE-IIS-HPP-CAN-FD-SIC-REVB"
MODBUS = "BE-IIS-HPP-MODBUS-REVB"
T1S = "BE-IIS-HPP-T1S-REVB"


class PartialInstall(unittest.TestCase):
    def test_customer_entry_point_finishes_after_tc6_failure(self):
        # Run the real build planner and installer loop without touching the host.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copytree(ROOT / "scripts", root / "scripts")

            def script(relpath, body):
                path = root / relpath
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("#!/bin/sh\n" + body + "\n")
                path.chmod(0o755)

            for product in (T1L, CAN, MODBUS, T1S, "BE-IIS-HPP-T1S-ADI-REVA",
                            "BE-IIS-HPP-T1S-ON-REVA"):
                src = root / "products" / product / "overlays/src/rpi"
                src.mkdir(parents=True)
                (src / "BE-IIS-GOOD.dts").touch()
                (src / "Makefile").write_text(
                    "../../build/rpi/%.dtbo: %.dts\n\t@mkdir -p $(@D)\n\t@touch $@\n"
                    "../../build/rpi/BE-IIS-BAD.dtbo:\n\t@echo bad-overlay >&2; exit 1\n")
            (root / "products" / CAN / "overlays/src/rpi/BE-IIS-BAD.dts").touch()
            script("tools/kernel/sc16is7xx_mod_build.sh", "echo modbus-driver-failure; exit 7")
            script("tools/kernel/adin1110_mod_build.sh", "exit 0")
            script("tools/kernel/mcp251xfd_mod_build.sh", "exit 1")
            script("tools/kernel/t1s_unified_build.sh", "echo 'Missing b4 for S2500'; exit 1")
            script("scripts/bootstrap/prepare-rpi-build-env.sh", "exit 0")
            script("bin/sudo", 'exec "$@"')
            script("bin/apt-get", 'echo "$*" >> "$TRACE.apt"\ntest "$*" != "install -y b4"')
            directory = root / "scripts/install"
            for name in ("01_install_eepdump.sh", "04_install_hatpp_service.sh",
                         "05_install-udev-rules.sh", "06_I2C_VC_ena.sh"):
                script(directory / name, 'echo "$0" >> "$TRACE"')
            script(directory / "02b_install-built-modules.sh", 'cp "$1" "$TRACE.modules"')
            script(directory / "03_install-overlays.sh", 'cp "$2" "$TRACE.overlays"')
            env = dict(os.environ, PATH=f"{root}/bin:{os.environ['PATH']}", TRACE=str(root / "trace"))
            result = subprocess.run(["bash", directory / "install-all.sh"], env=env,
                                    stdin=subprocess.DEVNULL, capture_output=True, text=True)
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            for report in ("trace.modules", "trace.overlays", "build/install-report.json"):
                ready = json.loads((root / report).read_text())["installable"]
                self.assertEqual(ready["module_groups"], [T1L])
                self.assertIn(T1L, ready["overlays"])
            self.assertEqual(ready["overlays"][T1S], ["BE-IIS-GOOD.dtbo"])
            self.assertEqual(ready["overlays"][CAN], ["BE-IIS-GOOD.dtbo"])
            self.assertIn("contact@be-iis.eu", result.stdout)
            error_file, = (root / "build").glob("install-errors.*.txt")
            errors = error_file.read_text()
            for message in (CAN, MODBUS, "bad-overlay", "modbus-driver-failure", "Missing b4 for S2500"):
                self.assertIn(message, errors)
            self.assertIn("Missing b4 for S2500", result.stdout)
            self.assertIn("06_I2C_VC_ena.sh", (root / "trace").read_text())

            # The same entry point can provision just the customer's T1L.
            (root / "trace.apt").unlink()
            result = subprocess.run(["bash", directory / "install-all.sh", "t1l"], env=env,
                                    stdin=subprocess.DEVNULL, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            report = json.loads((root / "build/install-report.json").read_text())
            self.assertEqual(list(report["tasks"]), [T1L])
            self.assertEqual(report["installable"], {"module_groups": [T1L], "overlays": {T1L: ["BE-IIS-GOOD.dtbo"]}})

            self.assertNotIn("contact@be-iis.eu", result.stdout)
            self.assertEqual(list((root / "build").glob("install-errors.*.txt")), [error_file])
            apt_calls = (root / "trace.apt").read_text().splitlines()
            packages = {word for line in apt_calls for word in line.split()}
            self.assertTrue({"sudo", "ca-certificates", "patch", "cpp", "systemd", "udev"} <= packages)
            self.assertNotIn("b4", packages)
            if not shutil.which("dtoverlay", path=env["PATH"]):
                self.assertIn("install -y raspi-utils-dt", apt_calls)

            # One unavailable package must not prevent APT from installing the others.
            script("bin/apt-get", 'echo "$*" >> "$TRACE.apt"\n'
                   'for arg do [ "$arg" != cpp ] || exit 100; done')
            (root / "trace.apt").unlink()
            result = subprocess.run(["bash", directory / "install-all.sh", "t1l"], env=env,
                                    stdin=subprocess.DEVNULL, capture_output=True, text=True)
            self.assertEqual(result.returncode, 1)
            self.assertIn("install -y udev", (root / "trace.apt").read_text().splitlines())
            error_path = Path(result.stdout.split("Error report: ")[1].splitlines()[0])
            self.assertIn("Could not install package cpp", error_path.read_text())
            self.assertIn("06_I2C_VC_ena.sh", result.stdout)
            script("bin/apt-get", 'test "$*" != "install -y b4"')

            # A failed unrelated HAT must also leave a healthy T1S package eligible.
            script("tools/kernel/t1s_unified_build.sh", "exit 0")
            script("tools/kernel/t1s_macphy_build.sh", "exit 0")
            script("tools/kernel/t1s_compatibility_report.sh",
                   "mkdir -p build/t1s-unified && echo OK > build/t1s-unified/compatibility-report.txt")
            result = subprocess.run(["bash", directory / "install-all.sh"], env=env,
                                    stdin=subprocess.DEVNULL, capture_output=True, text=True)
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            report = json.loads((root / "trace.modules").read_text())
            self.assertCountEqual(report["installable"]["module_groups"], [T1L, "t1s-unified"])
            self.assertIn("t1s_compatibility_report", report)

            # A failure before the build and a late systemd error must both
            # reach support, even when the JSON contains no build failures.
            script(directory / "01_install_eepdump.sh", "echo eeprom-error; exit 12")
            script(directory / "04_install_hatpp_service.sh", "echo service-error >&2; exit 9")
            (root / "trace").unlink()
            result = subprocess.run(["bash", directory / "install-all.sh", "t1l"], env=env,
                                    stdin=subprocess.DEVNULL, capture_output=True, text=True)
            self.assertEqual(result.returncode, 1)
            final_report = Path(result.stdout.split("Error report: ")[1].splitlines()[0]).read_text()
            self.assertIn("[01_install_eepdump.sh] exit 12", final_report)
            self.assertIn("service-error", final_report)
            self.assertIn("06_I2C_VC_ena.sh", (root / "trace").read_text())

            # A stale report from a previous run must never feed the install.
            script(directory / "02_install-mods.sh", "echo build-report-unavailable; exit 5")
            result = subprocess.run(["bash", directory / "install-all.sh"], env=env,
                                    stdin=subprocess.DEVNULL, capture_output=True, text=True)
            self.assertEqual(result.returncode, 1)
            final_report = Path(result.stdout.split("Error report: ")[1].splitlines()[0]).read_text()
            self.assertIn("build-report-unavailable", final_report)
            self.assertNotIn('"installable"', final_report)


    def test_partial_t1s_checks_the_drivers_already_installed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("oa_tc6", "lan865x", "microchip_t1s"):
                (root / f"{name}.ko").touch()
            (root / "Module.symvers").write_text("0xab oa_tc6_init oa_tc6 EXPORT_SYMBOL\n")
            retained = root / "installed-adin1140.ko"
            retained.touch()

            def modinfo(args, **kwargs):
                if args[-1] == "adin1140":
                    return subprocess.CompletedProcess(args, 0, str(retained), "")
                return subprocess.CompletedProcess(args, 1, "", "Module not found")

            with patch.object(modules, "verify_kernel"), patch.object(modules.subprocess, "run", modinfo), \
                    patch("check_t1s_stack.symbols", return_value={"oa_tc6_init": "0xab"}), \
                    patch.object(modules, "stage") as stage:
                self.assertTrue(modules.stage_partial_t1s(root, [T1S]))
                self.assertEqual([p.stem for p in stage.call_args.args[1]],
                                 ["oa_tc6", "lan865x", "microchip_t1s"])
                stage.reset_mock()
                with patch("check_t1s_stack.symbols", side_effect=[{"oa_tc6_init": "0xab"},
                                                                    {"oa_tc6_init": "0xcd"}]):
                    with self.assertRaisesRegex(RuntimeError, "CRC mismatch"):
                        modules.stage_partial_t1s(root, [T1S])
                stage.assert_not_called()

    def test_install_only_the_successful_overlay_instances(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dest = root / "boot-overlays"
            dest.mkdir()
            # Redirect the Pi boot destination in a private copy of the real shell stage.
            stage = root / "install.sh"
            stage.write_text((ROOT / "scripts/install/03_install-overlays.sh").read_text()
                             .replace("/boot/firmware/overlays", str(dest)))
            product = root / "products" / CAN / "overlays"
            for part in ("src", "build"):
                (product / part / "rpi").mkdir(parents=True)
            for stem in ("good", "stale"):
                (product / f"src/rpi/{stem}.dts").touch()
                (product / f"build/rpi/{stem}.dtbo").write_text(stem)
            sudo = root / "sudo"
            sudo.write_text('#!/bin/sh\nexec "$@"\n')
            sudo.chmod(0o755)
            report = root / "report.json"
            report.write_text(json.dumps({"installable": {"overlays": {CAN: ["good.dtbo", "missing.dtbo"]}}}))
            proc = subprocess.run(["bash", stage, root, report],
                                  env=dict(os.environ, PATH=f"{root}:{os.environ['PATH']}"),
                                  text=True, capture_output=True)
            self.assertEqual(proc.returncode, 1)
            self.assertIn("missing.dtbo", proc.stderr)
            self.assertEqual([p.name for p in dest.iterdir()], ["good.dtbo"])

    def test_staging_failure_restores_only_that_group(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            updates = root / "updates"
            updates.mkdir()
            backups = root / "backups"
            backups.mkdir()
            for group in (CAN, T1L):
                directory, _, filenames = modules.PRODUCT_MODULES[group]
                build = root / "build" / directory
                build.mkdir(parents=True)
                for name in filenames:
                    (build / name).write_bytes(b"new")
                    (updates / name).write_bytes(b"old")
            report = root / "report.json"
            report.write_text(json.dumps({"kernel": modules.KVER,
                                          "installable": {"module_groups": [CAN, T1L]}}))

            def run(tool, *args):
                if tool == "depmod":
                    return ""
                self.assertEqual(tool, "modinfo")
                if "vermagic" in args:
                    return modules.KVER
                # Force a post-copy check failure after CAN's backup exists.
                if args[-1] == "mcp251xfd":
                    return "/wrong/mcp251xfd.ko"
                return str(updates / (args[-1] + ".ko"))

            with patch.multiple(modules, ROOT=root, TARGET=updates, BACKUPS=backups, run=run), \
                    contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(modules.stage_report(root / "build/t1s-unified", report), 1)
            self.assertEqual((updates / "mcp251xfd.ko").read_bytes(), b"old")
            for name in ("adin1100.ko", "adin1110.ko"):
                self.assertEqual((updates / name).read_bytes(), b"new")


if __name__ == "__main__":
    unittest.main()
