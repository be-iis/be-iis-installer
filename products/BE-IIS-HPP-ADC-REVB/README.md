# BE-IIS-HPP-ADC-REVB

## Isolated 16-Channel ADC HAT++ for Raspberry Pi

The BE-IIS ADC HAT++ uses the TI ADS8686S to sample one input from each
of two eight-channel banks simultaneously. The Python examples access the
board through Linux `spidev` and `libgpiod`. A product-specific kernel
driver is unnecessary.

[BE-IIS-HPP-ADC Rev. B product page](https://www.be-iis.eu/products/BE-IIS-HPP-ADC_B/)

## Key features

- 16 single-ended analog inputs with 16-bit resolution
- Software-selectable bipolar ranges of ±2.5 V, ±5 V, and ±10 V
- Isolated SPI and analog power supply
- HAT++ chip-select and BUSY routing for positions I, II, and III

## Documentation and examples

- [Design resources](docs/README.md)
- [Software integration guide for AI coding assistants](README_AI.md)
- [Device-tree overlays](overlays/README.md)
- [Python capture and local web interface](examples/README.md)
- [Hardware check for SPI communication and grounded inputs](test/README.md)

## Raspberry Pi setup

1. Power off the Raspberry Pi before fitting or moving a HAT. Start with one
   ADC HAT in the stack.
2. Run the [BE-IIS installer](../../README.md) with
   `bash scripts/install/install-all.sh` from the repository root. It builds
   and installs the device-tree overlays for all three positions. Reboot
   and verify that the SPI device for the installed position is present.

   | HAT++ position | Overlay | SPI device | BUSY (BCM GPIO) |
   |---|---|---|---|
   | I | `BE-IIS-HPP-ADC-I` | `/dev/spidev0.0` | 6 |
   | II | `BE-IIS-HPP-ADC-II` | `/dev/spidev0.1` | 5 |
   | III | `BE-IIS-HPP-ADC-III` | `/dev/spidev0.2` | 12 |

   All positions share CONVST on BCM GPIO23 (header pin 16). If the SPI
   device is missing, check the matching overlay file in the boot overlay
   directory and review the overlay service log with
   `journalctl -b -u be-iis-hatpp.service`.

3. Install the dependencies for hardware capture. The examples support libgpiod
   Python v1 and v2.

   ```sh
   sudo apt install python3-spidev python3-libgpiod
   ```

4. Connect a known signal within ±10 V relative to `GND_ISO`. From
   `products/BE-IIS-HPP-ADC-REVB/examples/`, scan all 16 inputs:

   ```sh
   sudo python3 test_ads8686s.py
   ```

   The diagnostic lists the detected HATs and prints one row per channel
   pair from A0/B0 to A7/B7, with signed voltages and raw 16-bit words.
   Use `--scans 5` to repeat the full scan five times. For both diagnostic
   and profile capture, specify `--chip` if the header GPIO controller
   differs from `/dev/gpiochip0`.

## ADC does not respond after boot

If SPI is present but the ADS8686S returns an ID of zero, check reset timing.
On a Pi 4B with ADC I and LAN8651 III, holding BCM GPIO13 low early in boot
and releasing it during kernel startup restored ADC communication.

**Check the primary overlay first.** Use this workaround only on a fixed
stack whose position-I overlay drives BCM GPIO13 high at kernel startup
(an active GPIO hog with `output-high`, as in ADC I). Otherwise the whole
stack may stay in reset. Check existing GPIO directives and included files
for conflicts. Never pulse this shared line after drivers have started.
Doing so interrupted LAN8651 communication even though the link appeared up.

Back up `/boot/firmware/config.txt` and append the following block once at
the end of the file. The firmware sets the initial low level. The existing
kernel overlay releases reset. The duration depends on boot timing.

```ini
[all]
# BE-IIS ADC early GPIO13 reset
gpio=13=op,dl
```

Power-cycle the Pi. Confirm `pinctrl get 13` shows high and run the ADC
diagnostic above. With T1S, check the kernel journal for `Config unsync`
and verify traffic with a peer. Remove the added block and reboot to undo
the change. Remove it before changing the primary board or overlay.

The ADC-I retest passed 6/6 ID reads (0x002) and 100/100 pattern checks
(0xAAAA/0x5555). ADC II/III, the exact supply/reset timing and T1S reception
were not verified in this test.

## Run the examples without sudo

Check the device groups for your slot and GPIO controller. For position I
with the default GPIO controller, run:

```sh
ls -l /dev/spidev0.0 /dev/gpiochip0
id -nG
```

On Raspberry Pi OS, when the devices are writable by the `spi` and `gpio`
groups respectively, an administrator can add your login to both groups:

```sh
sudo usermod -aG spi,gpio "$USER"
```

Log out and back in before running `python3 test_ads8686s.py`. Discovery at
positions II and III also requires read access to the HAT EEPROM in sysfs.
