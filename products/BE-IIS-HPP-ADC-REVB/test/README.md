# BE-IIS-HPP-ADC-REVB hardware check

Complete the [Raspberry Pi setup](../README.md#raspberry-pi-setup) first.

Disconnect external signals and connect all 16 analog inputs to analog
ground. Use one ADC HAT and stop any running capture. From the [examples directory](../examples/), run the check with the installed HAT++ position (`I`, `II` or `III`):

```sh
sudo python3 adc_hw_check.py I
```

The check reads the ADS8686S `Device_ID` register (`0x10`, expected payload
`0x02`) and verifies both internal conversion test patterns. This ID
identifies the ADC type. The HAT identity comes from its EEPROM.

The check then takes five readings per channel in the ±2.5 V range and
reports the reading with the largest absolute deviation from zero. Every
reading must be within ±50 mV by default. Use `--tolerance-mv` to set a
different limit. The command exits with status 1 if a check fails.

[TI ADS8686S datasheet, section 7.6.1.11](https://www.ti.com/lit/ds/symlink/ads8686s.pdf#page=76)
