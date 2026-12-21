"""Build both POWER profiles and exercise the installer's report-based copy."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
PRODUCT = "BE-IIS-HPP-POWER-REVA"
FILES = {"BE-IIS-HPP-POWER-I.dtbo", "BE-IIS-HAT-POWER-I.dtbo"}


@unittest.skipUnless(shutil.which("dtc"), "device-tree-compiler required")
class PowerOverlays(unittest.TestCase):
    def test_install(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            shutil.copytree(ROOT / "scripts", root / "scripts")
            src = Path("products") / PRODUCT / "overlays/src/rpi"
            shutil.copytree(ROOT / src, root / src)
            report = root / "power.json"
            subprocess.run([sys.executable, "scripts/install_tasks.py", "--for-install",
                            "--report", report], cwd=root, check=True, capture_output=True)
            self.assertEqual(set(json.loads(report.read_text())["installable"]["overlays"][PRODUCT]), FILES)
            build = root / "products" / PRODUCT / "overlays/build/rpi"
            (build / "obsolete.dtbo").touch()
            # Redirect the copied shell script's absolute boot paths into the fixture.
            script = root / "scripts/install/03_install-overlays.sh"
            local = script.read_text().replace("/boot/", "./boot/").replace("sudo ", "")
            for path in ("boot/overlays", "boot/firmware/overlays"):
                destination = root / path
                destination.mkdir(parents=True)
                subprocess.run(["bash", "-s", "--", root, report], cwd=root,
                               input=local, text=True, check=True, capture_output=True)
                self.assertEqual({p.name for p in destination.iterdir()}, FILES | {
                    "BE-IIS-HPP.dtbo", "BE-IIS-HPP-RELEASE.dtbo",
                    "BE-IIS-HPP-POWER-BASE.dtbo", "BE-IIS-HPP-POWER-I-device.dtbo"})
                self.assertEqual((destination / "BE-IIS-HPP-POWER-I.dtbo").read_bytes(),
                                 (destination / "BE-IIS-HPP-POWER-BASE.dtbo").read_bytes())
                for name in FILES:
                    runtime = name.replace("HPP-POWER-I.", "HPP-POWER-I-device.")
                    blob = (destination / runtime).read_bytes()
                    self.assertEqual(blob[:4], bytes.fromhex("d00dfeed"))
                    self.assertEqual(blob, (build / name).read_bytes())
