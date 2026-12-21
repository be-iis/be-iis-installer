# Raspberry Pi OS Platform Support

## Purpose
Provides platform-specific configuration, scripts, udev rules, and service files for deploying BE-IIS hardware interfaces on Raspberry Pi OS.

## Files
- `bin/apply-hat-overlays.sh`: Script to apply HAT device tree overlays.
- `systemd/be-iis-hatpp.service`: Systemd unit for managing the HAT peripheral processor service.
- `udev/rules.d/70-macphy-names.rules`: Udev rule for consistent network interface naming based on MACPHY devices.

## Usage
- Run `bin/apply-hat-overlays.sh` to enable hardware overlays for supported HATs.
- Install `systemd/be-iis-hatpp.service` into the systemd unit directory and enable as needed.
- Place `udev/rules.d/70-macphy-names.rules` into `/etc/udev/rules.d/` to activate persistent device names.

## Notes
- Scripts must be run with appropriate permissions.
- Refer to parent documentation for supported hardware and overlay details.

## HAT++ boot sequence

The [base overlay](../../scripts/install/hpp/BE-IIS-HPP.dts) reserves
SPI0 chip selects 8, 7 and 16, disables the default spidev children,
enables the descriptor and user I2C buses, and holds GPIO13 low. The
installer places a copy at each installed HPP slot-I EEPROM basename.
Existing EEPROMs need no update. The HPP POWER variant also publishes
the boot-time current declaration. The non-stacking HAT POWER profile
does not participate in this sequence.

The systemd oneshot checks the low level with `pinctrl`, waits 100 ms,
and applies `BE-IIS-HPP-RELEASE` once. The overlay disables the low
GPIO hog before enabling the high one. This requires Linux dynamic
GPIO hog support. After 20 ms the service checks the level and both
node states. A failed release blocks product loading. It reads the
EEPROM dt_blob names and applies I, II and III in order. For example,
the boot alias `BE-IIS-HPP-T1S-I.dtbo` selects the base and the service
loads `BE-IIS-HPP-T1S-I-device.dtbo` followed by `BE-IIS-HPP-ADC-II.dtbo`.
On older stacks without the hold node, firmware still handles I.

Install the service and overlays together. Install the service first
when updating in stages. Do not copy slot-I product files directly to
the firmware path. No GPIO13 config.txt entry is needed. Leave the ID
bus enabled. Avoid manually loading products before the service or
removing the release overlay while the stack is live. Reasserting the
shared reset can invalidate the LAN865x driver state.

After reboot, inspect `journalctl -b -u be-iis-hatpp`, `dtoverlay -l`,
and `pinctrl get 13`. Verify the ADC test pattern and T1S traffic on
hardware. Device-tree merges alone do not prove electrical timing.

For an offline check on Raspberry Pi OS, run `bash tests/check_hpp_stack.sh`
from the repository root with kernel headers installed. Optionally pass
absolute paths to the board DTBs and set `DT_INCLUDE` to the directory
containing `dt-bindings/`. The check builds products in a temporary
directory and merges them into copies of the board trees.

### Limited hardware trial with ADC in slot I

From the repository root on an existing Pi 4 installation with the legacy
HAT++ service enabled, run `bash tests/pi-hpp-adc-i.sh check`. Set
`BOARD_DTB` to the appropriate stock board DTB on other models.
Use `sudo bash tests/pi-hpp-adc-i.sh install` and reboot to test.
Use `sudo bash tests/pi-hpp-adc-i.sh restore` and reboot to roll back.
This trial replaces only the ADC-I boot alias, shared overlays, slot-I
product file, loader and unit. It leaves config.txt, all kernel modules
and other product overlays untouched. Keep the ADC in position I during
the trial. The full installer handles other slot-I products.
