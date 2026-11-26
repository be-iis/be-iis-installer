# BE-IIS-HPP-ADC-REVB device-tree overlays

The Raspberry Pi overlays configure SPI access for HAT++ positions I, II
and III. The [product setup guide](../README.md#raspberry-pi-setup) lists
the overlay, SPI device and BUSY pin for each position.

## Build

From this directory, run the following command on a Raspberry Pi with
matching kernel headers and the device-tree compiler installed:

```sh
make -C src/rpi
```

The build writes the compiled overlays to `build/rpi/`. The [BE-IIS
installer](../../../README.md) builds and copies these files to the
Raspberry Pi boot overlay directory. The filenames match the HAT EEPROM
entries. See the [overlay source guide](src/rpi/README.md) for the exact
basenames.
