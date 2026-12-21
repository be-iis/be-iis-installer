"""Exercise the actual HPP loader with fake GPIO, EEPROMs and dtoverlay."""
import os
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
