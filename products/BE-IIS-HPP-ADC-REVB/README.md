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

## Shared reset at boot

The full installer adds an early reset only when the corresponding ADC
overlay built successfully, an ADC is detected in position I, II or III,
and the running device tree contains the BE-IIS GPIO13 active-high
output-high hog. Position I can be identified via the HAT product string.
Additional positions require accessible bus 0 EEPROMs and `eepdump`.
A stack without the release hog (including the standalone POWER HAT
profile) is skipped. On a first installation, reboot to load the
position-I overlay and run the check again if detection was skipped.

From the repository root, use these commands to inspect or install only
the reset setting without replacing any kernel modules or overlays.

```sh
sudo python3 scripts/install/adc_boot_reset.py check
sudo python3 scripts/install/adc_boot_reset.py install
```

The installer saves a backup beside the boot configuration and appends
`gpio=13=op,dl` under `[all]` in `/boot/firmware/config.txt` (legacy
`/boot/config.txt`). Includes, conflicting GPIO13 assignments and edited
reset blocks require manual review. On the next boot the firmware drives
GPIO13 low and the position-I overlay releases it during kernel startup.
The duration depends on boot timing. This affects the entire stack.
Never pulse GPIO13 on a running LAN865x stack as this can interrupt traffic.

Before changing to a stack without the release hog, remove the managed
block with `sudo python3 scripts/install/adc_boot_reset.py remove`.
Removal also works without a connected ADC. Neither operation toggles
the live GPIO or reboots the Pi.
