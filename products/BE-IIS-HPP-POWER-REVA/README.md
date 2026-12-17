# BE-IIS-HPP-POWER Rev A

The regular Raspberry Pi installation builds and copies both overlays to
`/boot/firmware/overlays/` or, on older systems, `/boot/overlays/`.
The EEPROM selects the profile on the next boot. Do not enable both overlays
in config.txt. The installer does not program the board.

| D401 | ID bus address | File | Function |
|---|---|---|---|
| On | 0x50 | BE-IIS-HPP-POWER-I.dtbo | HAT++ I, stack EEPROMs, INA226, TMP102 and PCF2131 |
| Off | 0x53 | BE-IIS-HAT-POWER-I.dtbo | Power HAT+ MODE1 power declaration only |

Both profiles declare 5000 mA. The declaration is not a load test.
Rev A retains physical connections to GPIO2–27 in both profiles.
The HAT++ GPIO26 poweroff option is disabled by default.

## Install only the POWER overlays

Run from the repository root with dtc installed.

```sh
python3 scripts/install_tasks.py power --for-install --report build/power-report.json &&
bash scripts/install/03_install-overlays.sh "$PWD" build/power-report.json
```

The build report limits the copy step to the two POWER files.
