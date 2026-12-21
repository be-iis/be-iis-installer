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

The build writes the compiled overlays to `build/rpi/`.

Use the [HPP installer](../../../platform/raspberry-pi-os/README.md) to
install these files. The position-I EEPROM name selects the common boot
overlay. The service loads the ADC driver overlay as `BE-IIS-HPP-ADC-I-device`.
Do not copy the position-I product binary over the boot alias.
