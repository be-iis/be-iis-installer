# BE-IIS-HPP-ADC-REVB software integration for AI coding assistants

Use this guide when writing software for the BE-IIS ADC HAT++ Rev. B on
Raspberry Pi OS. Start from [adc_capture.py](examples/adc_capture.py) for
HAT discovery, register access and acquisition. See
[test_ads8686s.py](examples/test_ads8686s.py) for a full 16-channel scan.
The software uses standard Linux `spidev` and
libgpiod v1 or v2 via [adc_gpio.py](examples/adc_gpio.py). Keep the installer-provided overlays and their basenames.

## HAT++ position and Linux device mapping

All GPIO numbers in the table are BCM numbers. SPI0 clock, MOSI and MISO are
shared. Linux asserts the active-low chip select for the opened SPI device.

| HAT++ position | Overlay basename | SPI device | CS (BCM) | BUSY (BCM) | EEPROM address candidates |
|---|---|---|---:|---:|---|
| I | `BE-IIS-HPP-ADC-I` | `/dev/spidev0.0` | 8 | 6 | `0x50` |
| II | `BE-IIS-HPP-ADC-II` | `/dev/spidev0.1` | 7 | 5 | `0x60`, `0x74` |
| III | `BE-IIS-HPP-ADC-III` | `/dev/spidev0.2` | 16 | 12 | `0x70`, `0x76` |

For position I, the discovery example checks
`/proc/device-tree/hat/product` first. It also checks the EEPROMs exposed
under `/sys/bus/i2c/devices/` on buses 0 and 1. Check the product string
and the expected SPI node before opening a device. The EEPROM describes
the HAT and supplies its overlay name. The ADS8686S `Device_ID` register
identifies the ADC type. For stack detection, verify that every populated
HAT is visible before using discovery results to make bus-sharing decisions.

## CONVST is shared by all ADC HATs

**Use one active-high CONVST output on BCM GPIO23 (physical header pin 16).**
The signal is also called CON or CONVERT. A rising edge starts acquisition
on every connected ADC, regardless of which SPI chip select is active.
BUSY is an active-high input and is separate for each position.

- Request GPIO23 once, with an initial low output, before writing to the ADC.
  A single acquisition process owns CONVST and coordinates all SPI access.
  Locate the GPIO controller for the header or expose a `--chip` option.
  The examples default to `/dev/gpiochip0`.
- Program the channel pair on each participating HAT before issuing the shared
  pulse. After conversion, read only the participating HATs via their own CS
  lines. Timestamp the sampled pairs against the shared trigger.
- Start with one ADC HAT. Enable multi-ADC capture only after verifying that
  each device sharing SPI0 releases MISO when deselected. The capture example
  requires `--shared-miso-safe` for a detected multi-ADC stack.
- Release GPIO and SPI handles on exit. Prevent acquisition and diagnostics
  from accessing the same stack concurrently.

## ADS8686S serial transactions

The reference implementation uses software mode with one serial data output,
8-bit SPI words, SPI mode 2 and a 100 kHz starting clock. Mode 2 is the
Raspberry Pi example setting. The TI datasheet describes mode 0 at the ADC
pins. Validate the setting on your board using register readback and both test
patterns before accepting measurements. The overlays specify a 1 MHz ceiling.

- **Register write.** Send one 16-bit, big-endian frame containing
  `0x8000 | (address << 9) | value`. One chip-select assertion spans both bytes.
- **Register read.** Send `address << 9` as a 16-bit frame, then clock out the
  response in a separate 16-bit frame by sending zero. The example compares
  `response & 0x01FF` with the expected payload. For `Device_ID`, address
  `0x10`, expect payload `0x02`.
- **Configuration.** The example writes zero to register `0x02` and programs
  ranges through `0x04`–`0x07`, with two bits per channel. Use codes 1, 2
  and 3 for ±2.5 V, ±5 V and ±10 V respectively. Verify register readback.
- **Channel selection.** Write `(b_index << 4) | a_index` to `0x03` to
  select one channel from each bank. Inputs A0–A7 and B0–B7 use indices 0–7.
  The example discards the first result after changing the selection and
  takes a second conversion for the new pair.
- **Conversion read.** Pulse CONVST high then low. Allow the conversion to
  finish before reading. The Python example holds the line high for about
  1 ms, waits about 2 ms after returning it low, then checks that BUSY is low.
  That check catches BUSY stuck high. For tighter timing, use the datasheet
  and validate the timing at the hardware. Send four zero bytes in a single
  SPI transfer. Decode bytes 0–1 as bank A and 2–3 as bank B, both big-endian.
- **Startup self-test.** Select `0xBB` at address `0x03`, discard the first
  conversion and expect `0xAAAA` for A and `0x5555` for B on the second.
  Resume normal sampling by selecting the desired channel pair.

For ordinary bipolar input ranges, convert each 16-bit raw word from two's
complement to a signed integer. The nominal voltage is
`signed_code * range_v / 32768`, where `range_v` is the positive full-scale
voltage for that channel. Preserve slot, channel, raw word, range and
trigger timestamp in the result. Each trigger captures only one pair per HAT.
All analog inputs are referenced to the HAT's isolated ground `GND_ISO`.

## Implementation and validation

1. Reuse the discovery, register helpers and scan planning in the Python
   examples. Keep conversion scheduling separate from the UI and exports.
2. Handle a missing overlay, failed identity or test-pattern readback, BUSY
   stuck high, and inaccessible GPIO or SPI with clear errors.
3. Test profiles and output formatting with the
   [simulation mode](examples/README.md#profile-based-example-application).
4. On the Pi, run the [grounded-input hardware check](test/README.md) first.
   Then apply known voltages to individual inputs to verify channel routing,
   polarity and scale. Run the same checks at each position your software
   supports. Before enabling stacked acquisition, verify shared-trigger and
   MISO behavior with the intended stack.

## References

- [Raspberry Pi setup](README.md#raspberry-pi-setup)
- [Overlay source and EEPROM names](overlays/src/rpi/README.md)
- [BE-IIS-HPP-ADC Rev. B product page](https://www.be-iis.eu/products/BE-IIS-HPP-ADC_B/)
- [TI ADS8686S datasheet, serial interface and register map](https://www.ti.com/lit/ds/symlink/ads8686s.pdf)
