"""Exercise the ADC diagnostic with a one-conversion delay after channel changes."""
from contextlib import nullcontext, redirect_stderr, redirect_stdout
import io
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

EXAMPLES = Path(__file__).resolve().parents[1] / "products/BE-IIS-HPP-ADC-REVB/examples"
sys.path.insert(0, str(EXAMPLES))
import adc_capture
import test_ads8686s as diagnostic


class AdcScanTest(unittest.TestCase):
    def setUp(self):
        self.boards = {
            "I": dict(product="BE-IIS-HPP-T1S-ADI-I_v0", source="device tree"),
            "II": dict(product="BE-IIS-HPP-ADC-II_v0", source="EEPROM"),
            "III": dict(product=None, source="EEPROM not found"),
        }
        self.registers = {0x10: 2, 3: 0}
        self.reply = self.selected = 0
        self.selections = []
        self.spi = Mock()
        self.spi.xfer2.side_effect = self.transfer

    def trigger(self, active):
        if active:
            self.result = self.selected
            self.selected = self.registers[3]

    def transfer(self, data):
        if len(data) == 4:
            if self.result == 0xBB:
                return [0xAA, 0xAA, 0x55, 0x55]
            a, b = self.result & 15, self.result >> 4
            # A0 = +5 V, B0 = -5 V and B2 is grounded.
            return [0x40, a, 0, 0] if b == 2 else [0x40, a, 0xC0, b]
        word = int.from_bytes(data, "big")
        address = (word >> 9) & 63
        reply = self.reply
        if word & 0x8000:
            self.registers[address] = word & 0x1FF
            if address == 3:
                self.selections.append(self.registers[3])
        else:
            self.reply = self.registers.get(address, 0)
        return list(reply.to_bytes(2, "big"))

    def run_scan(self, *args):
        gpio = nullcontext((self.trigger, lambda offset: False))
        out = io.StringIO()
        with patch.object(diagnostic, "discover", return_value=self.boards), \
                patch.object(adc_capture, "request_adc_gpio", return_value=gpio), \
                patch.dict(sys.modules, spidev=Mock(SpiDev=Mock(return_value=self.spi))), \
                patch.object(sys, "argv", ["test_ads8686s.py", *args]), \
                redirect_stdout(out), redirect_stderr(out):
            diagnostic.main()
        return out.getvalue()

    def test_scans_every_pair_in_the_adc_slot(self):
        output = self.run_scan()
        self.spi.open.assert_called_once_with(0, 1)
        self.spi.close.assert_called_once_with()
        self.assertEqual(self.selections, [0xBB, 0, 0x11, 0x22, 0x33, 0x44, 0x55, 0x66, 0x77])
        self.assertEqual(output.count("II |"), 8)
        for i in range(8):
            b = 0 if i == 2 else 0xC000 + i
            self.assertRegex(output, rf"II \| A{i} .*0x400{i}.*\| B{i} .*0x{b:04X}")
        self.assertRegex(output, r"A0 +\+5\.0000 V .*B0 +-5\.0000 V")
        self.assertRegex(output, r"B2 +\+0\.0000 V")

    def test_samples_repeats_complete_scans(self):
        self.assertEqual(self.run_scan("--samples", "2").count("II |"), 16)
        self.assertEqual(self.selections, [0xBB] + list(range(0, 0x78, 0x11)) * 2)

    def test_multiple_adc_boards_require_miso_confirmation(self):
        self.boards["I"]["product"] = "BE-IIS-HPP-ADC-I_v0"
        with self.assertRaises(SystemExit):
            self.run_scan()
        self.spi.open.assert_not_called()
