"""Isolated tests for early reset. Never write the real boot configuration."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/install"))
import adc_boot_reset as reset


class BootReset(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.config = self.root / "config.txt"
        self.original = b"[cm5]\ndtparam=spi=on"
        self.config.write_bytes(self.original)
        self.node = self.root / "gpio/be-iis-porst"
        self.node.mkdir(parents=True)
        for key, value in {"gpio-hog": b"", "output-high": b"",
                           "line-name": b"BE-IIS-Power-on-reset\0",
                           "gpios": bytes.fromhex("0000000d00000000")}.items():
            (self.node / key).write_bytes(value)
        self.product = self.root / "hat/product"
        self.product.parent.mkdir()
        self.product.write_bytes(b"BE-IIS-HPP-ADC-I_v0\0")

    def apply(self, action="install", overlays=None):
        with patch.object(reset.os, "sync"):
            reset.run(action, self.config, self.root, self.root, overlays)

    def test_roundtrip(self):
        self.apply("check")
        self.assertEqual(self.config.read_bytes(), self.original)
        for _ in range(2):
            self.apply(overlays=["BE-IIS-HPP-ADC-I.dtbo"])
        self.assertEqual(self.config.read_bytes(), self.original + reset.BLOCK)
        backups = list(self.root.glob("adc-backup-*"))
        self.assertEqual([b.read_bytes() for b in backups], [self.original])
        (self.node / "output-high").unlink()
        self.apply("remove")
        self.apply("remove")
        self.assertEqual(self.config.read_bytes(), self.original)

    def test_no_release(self):
        for key, value in (("status", b"disabled\0"), ("gpios", bytes(8))):
            (self.node / key).write_bytes(value)
            self.apply()
            self.assertEqual(self.config.read_bytes(), self.original)
            (self.node / key).unlink()
        (self.node / "output-high").unlink()
        self.apply()
        self.assertEqual(self.config.read_bytes(), self.original)

    def test_unrelated(self):
        self.apply(overlays=[])
        self.apply(overlays=["BE-IIS-HPP-ADC-II.dtbo"])
        self.product.write_bytes(b"BE-IIS-HPP-T1S-I_v0\0")
        self.apply()
        self.assertEqual(self.config.read_bytes(), self.original)

    @patch.object(reset.subprocess, "run")
    def test_secondary(self, dump):
        self.product.write_bytes(b"BE-IIS-HPP-T1S-I_v0\0")
        for slot, addresses in (("II", ("60", "74")), ("III", ("70", "76"))):
            for address in addresses:
                eeprom = self.root / ("0-00" + address) / "eeprom"
                eeprom.parent.mkdir()
                eeprom.touch()
                name = "BE-IIS-HPP-ADC-" + slot
                dump.return_value.stdout = f'dt_blob "{name}"\n'.encode()
                self.apply(overlays=[name + ".dtbo"])
                self.assertEqual(self.config.read_bytes(), self.original + reset.BLOCK)
                self.apply("remove")
                eeprom.unlink()

    def test_preserve_other_pins(self):
        data = b"gpio=2-12,14=ip\n"
        self.assertEqual(reset.change(data), data + reset.BLOCK)

    def test_conflicts(self):
        for data in (b"gpio=13=op,dh", b"gpio=2,10-17=op,dh", b"include custom.txt", reset.MARK, reset.BLOCK * 2):
            self.config.write_bytes(data)
            with self.assertRaises(ValueError):
                self.apply()
            self.assertEqual(self.config.read_bytes(), data)
