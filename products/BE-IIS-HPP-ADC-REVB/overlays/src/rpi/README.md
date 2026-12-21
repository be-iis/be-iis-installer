# Raspberry Pi device-tree overlays

The overlay names match the `dt_blob` values stored in the HAT EEPROM. Keep
these names when building and installing the overlays.

| HAT++ position | Overlay basename |
|---|---|
| I | `BE-IIS-HPP-ADC-I` |
| II | `BE-IIS-HPP-ADC-II` |
| III | `BE-IIS-HPP-ADC-III` |

The Makefile compiles the overlays into `overlays/build/rpi/` within the
product directory. Use the [installer](../../README.md) to install the firmware
alias and the separate slot-I product file together.
