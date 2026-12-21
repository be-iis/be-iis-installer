"""Exercise the actual HPP loader with fake GPIO, EEPROMs and dtoverlay."""
import os
import shutil
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "platform/raspberry-pi-os/bin/apply-hat-overlays.sh"


class StackTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.put("dt/__symbols__/gpio", "/gpio\0")
        self.put("dt/gpio/be-iis-reset-hold/status", "okay\0")
        self.put("dt/gpio/be-iis-porst/status", "disabled\0")
        self.put("bus/0-0050/eeprom", 'dt_blob "BE-IIS-HPP-T1S-I"')
        self.put("bus/0-0060/eeprom", 'dt_blob "BE-IIS-HPP-ADC-II"')
        self.put("bus/0-0070/eeprom", 'dt_blob "BE-IIS-HPP-CAN-SIC-III"')
        self.put("trace", "")
        self.tool("eepdump", 'cat "$1"')
        self.tool("modinfo", "exit 1")
        self.tool("modprobe", "exit 1")
        self.tool("pinctrl", """
if grep -q disabled dt/gpio/be-iis-reset-hold/status; then
    echo '13: op -- pd | hi // GPIO13 = output'
else
    echo '13: op -- pd | lo // GPIO13 = output'
fi""")
        self.tool("dtoverlay", """
if [ "$1" = -l ]; then awk '{print NR":", $1}' trace; exit 0; fi
echo "$1" >>trace
if [ "$1" = BE-IIS-HPP-RELEASE ]; then
    echo disabled >dt/gpio/be-iis-reset-hold/status
    echo okay >dt/gpio/be-iis-porst/status
fi""")
        self.put("loader", SCRIPT.read_text().replace("/proc/device-tree", "./dt")
                 .replace("/sys/bus/i2c/devices", "./bus")
                 .replace("/boot/", "./boot/")
                 .replace("/usr/local/sbin/", "./missing/"))

    def put(self, name, data):
        file = self.root / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(data)
        return file

    def tool(self, name, body):
        self.put(name, "#!/bin/sh\n" + body + "\n").chmod(0o755)

    def invoke(self, ok=True):
        proc = subprocess.run(["bash", "loader"], cwd=self.root, capture_output=True,
                              text=True, env=dict(os.environ, PATH=f"{self.root}:/usr/bin:/bin"))
        self.assertEqual(proc.returncode == 0, ok, proc.stdout + proc.stderr)
        return (self.root / "trace").read_text().splitlines()

    def test_once_before_all_devices(self):
        for _ in range(2):
            self.assertEqual(self.invoke(), ["BE-IIS-HPP-RELEASE", "BE-IIS-HPP-T1S-I-device",
                                             "BE-IIS-HPP-ADC-II", "BE-IIS-HPP-CAN-SIC-III"])

    def test_alternate_addresses(self):
        for a, b in (("60", "74"), ("70", "76")):
            (self.root / f"bus/0-00{a}").rename(self.root / f"bus/0-00{b}")
        self.assertEqual(self.invoke()[-2:], ["BE-IIS-HPP-ADC-II", "BE-IIS-HPP-CAN-SIC-III"])

    def test_all_five_nodes(self):
        self.put("bus/0-0074/eeprom", 'dt_blob "BE-IIS-HPP-UART-II"')
        self.put("bus/0-0076/eeprom", 'dt_blob "BE-IIS-HPP-MODBUS-III"')
        for _ in range(2):
            self.assertEqual(self.invoke(), [
                "BE-IIS-HPP-RELEASE", "BE-IIS-HPP-T1S-I-device",
                "BE-IIS-HPP-ADC-II", "BE-IIS-HPP-CAN-SIC-III",
                "BE-IIS-HPP-UART-II", "BE-IIS-HPP-MODBUS-III"])

    def test_duplicate_product(self):
        self.put("bus/0-0074/eeprom", 'dt_blob "BE-IIS-HPP-ADC-II"')
        self.assertEqual(self.invoke(False).count("BE-IIS-HPP-ADC-II"), 1)

    def test_reject_unregistered_or_invalid(self):
        for name in ["other-II", "../../other-II", "-r", "BE-IIS-HPP-T1S-I"]:
            self.put("bus/0-0074/eeprom", f'dt_blob "{name}"')
            self.assertNotIn(name, self.invoke(False))

    @unittest.skipUnless(shutil.which("dtc"), "device-tree-compiler required")
    def test_vendor_registration(self):
        dest = self.root / "boot/firmware/overlays"
        names = ["example-hat-I", "example-hat-II", "example-hat-III"]
        paths = []
        for name in names:
            paths.append(self.root / (name + ".dtbo"))
            subprocess.run(["dtc", "-@", "-I", "dts", "-O", "dtb", "-o", paths[-1]],
                           input='/dts-v1/; /plugin/; / { fragment@0 { target = <&i2c1>; '
                                 '__overlay__ { status = "okay"; }; }; };', text=True, check=True)
        register = ["bash", ROOT / "scripts/install/hpp/install.sh", dest, "--nodes", "IV", "V", *paths]
        for _ in range(2):
            subprocess.run(register, check=True)
        self.assertEqual((dest / "example-hat-I.dtbo").read_bytes(),
                         (dest / "BE-IIS-HPP.dtbo").read_bytes())
        self.assertEqual((dest / "example-hat-I-device.dtbo").read_bytes(), paths[0].read_bytes())
        for address, name in zip(["50", "74", "76"], names):
            self.put(f"bus/0-00{address}/eeprom", f'dt_blob "{name}"')
        self.assertEqual(self.invoke(), ["BE-IIS-HPP-RELEASE", "example-hat-I-device",
                                        "BE-IIS-HPP-ADC-II", "BE-IIS-HPP-CAN-SIC-III",
                                        "example-hat-II", "example-hat-III"])
        self.put("bus/0-0060/eeprom", 'dt_blob "example-hat-II"')
        self.invoke(False)

    def test_failed_release_blocks_all_devices(self):
        self.tool("dtoverlay", 'echo "$1" >>trace')
        self.assertEqual(self.invoke(False), ["BE-IIS-HPP-RELEASE"])

    def test_legacy_boot(self):
        (self.root / "dt/gpio/be-iis-reset-hold").rename(self.root / "unused")
        self.assertEqual(self.invoke(), ["BE-IIS-HPP-ADC-II", "BE-IIS-HPP-CAN-SIC-III"])

    def test_all_slot_one_sources(self):
        sources = list(ROOT.glob("products/*/overlays/src/rpi/BE-IIS-HPP-*-I.dts"))
        self.assertGreaterEqual(len(sources), 13)
        for path in sources:
            self.assertNotRegex(path.read_text(), "gpio-hog|eeprom@|cs-gpios|&spidev[01]", path.name)
