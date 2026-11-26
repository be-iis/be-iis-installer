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

4. Connect a known input within the configured range. From
   `products/BE-IIS-HPP-ADC-REVB/examples/`, run the raw diagnostic:

   ```sh
   sudo python3 test_ads8686s.py --mode 2 --speed 100000
   ```

   The diagnostic reports detected HATs, raw 16-bit A/B words and BUSY levels
   sampled after the conversion. For both diagnostic and profile capture,
   specify `--chip` if the header GPIO controller differs from
   `/dev/gpiochip0`.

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
