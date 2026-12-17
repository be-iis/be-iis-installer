# BE-IIS CAN FD SIC HAT++ Rev C

The MCP2518FD uses the [shared driver and overlays](../BE-IIS-HPP-CAN-FD-SIC-REVB/overlays/src/rpi/). Run the normal installer for system integration. To build just the CAN targets from the repository root, run `python3 scripts/install_tasks.py can-revc`. The full Rev C product name also works. Build reports use the shared REVB directory name. Selecting both revisions builds each overlay once.

## Check a Pi 5 stack with instances I and III

Run these checks before enabling bus traffic.

```sh
journalctl -b -u be-iis-hatpp
ip -details link show type can
```

| Instance | Overlay | SPI device | Interface with BE-IIS naming |
| --- | --- | --- | --- |
| I | BE-IIS-HPP-CAN-SIC-I | spi0.0 | beiis-can0 |
| III | BE-IIS-HPP-CAN-SIC-III | spi0.2 | beiis-can2 |

Check the parent SPI device if the names differ. A successful service exit alone does not establish EEPROM detection. Check the firmware log for the base overlay and the service journal for instance III. Manually loading both overlays bypasses this test.

Use the Rev C connector markings. The [Rev B wiring erratum](https://be-iis.eu/products/BE-IIS-HPP-CAN_B/) applies to Rev B only.
