# BE-IIS-HPP-ADC-REVB examples

Complete the [Raspberry Pi setup](../README.md#raspberry-pi-setup) before
capturing on hardware. The [hardware check](../test/README.md) verifies ADC
communication and all grounded inputs.

| File | Purpose |
|---|---|
| [`adc_capture.py`](adc_capture.py) | Run CSV capture profiles from the command line |
| [`adc_web.py`](adc_web.py) | Run the local web interface and Prometheus endpoint |
| [`adc_wave.py`](adc_wave.py) | Convert recorded CSV data to VCD |
| [`test_ads8686s.py`](test_ads8686s.py) | Scan all 16 inputs and display voltages and raw words |
| [`adc_hw_check.py`](adc_hw_check.py) | Check ADC identification and all 16 inputs |
| [`profiles/example.csv`](profiles/example.csv) | Example capture profile |
| [`config/`](config/) | Optional systemd, Prometheus and Grafana configuration |

## Quick channel scan

Run the diagnostic from this directory with one ADC HAT installed.

```sh
sudo python3 test_ads8686s.py
```

The script checks the device ID, register readback and both ADC test patterns.
It sets all inputs to ±10 V and samples A0/B0 through A7/B7 in order, discarding
the first conversion after each switch. Each row shows the HAT slot and the
two inputs sampled together. A BUSY signal that stays high stops the scan.

For a quick check, connect an undriven B2 to the HAT's isolated analog ground
(`GND_ISO`). Look for a reading near 0 V on the A2/B2 row. Floating inputs can
show nonzero voltages. Use `adc_hw_check.py` for a pass/fail test with all
inputs grounded.

The default is one full scan. Both `--scans N` and the existing `--samples N`
now request N complete scans. For multiple ADC HATs, use `--shared-miso-safe`
only after verifying that all devices release MISO when deselected.

## Profile-based example application

The capture runner and a local web UI use the same CSV profile format. Run
the following commands from this product's `examples/` directory. Use Python
3.9 or newer. Simulation uses the Python standard library.

```sh
sudo python3 adc_capture.py --discover
python3 adc_capture.py --simulate --scans 5 profiles/example.csv
# Set the slot and channels in the profile before hardware capture.
sudo python3 adc_capture.py --scans 100 --interval 0.25 profiles/example.csv
```

Each CSV is a reusable profile. Use one row per configured input:

```csv
slot,channel,name,enabled,range_v
I,A0,Supply voltage,1,10
I,A3,Spare,0,2.5
I,B2,Sensor output,1,5
```

- Slots are `I`, `II`, and `III`. Channels are `A0`–`A7` and
  `B0`–`B7`. Omitted inputs and rows with `enabled=0` produce no samples.
- `range_v` is bipolar full scale on the selected ADC input. Use `2.5`,
  `5`, or `10` for ±2.5 V, ±5 V, or ±10 V.
- Pass several CSV paths to run profiles in order, with a separate result
  file per profile. Use `--scans 0` with a single profile to run until stopped.
- Each scan visits all enabled inputs. One A/B pair per board shares each
  CONVST pulse. Channels requiring different pulses get different timestamps.
  `--interval` is the target time between scans in seconds. Linux userspace
  scheduling and the number of channels limit the achieved scan rate.
- Results go to `results/` by default. Each row contains UTC time, elapsed
  seconds, scan index, slot, channel, name, range, unsigned raw word, and
  nominal volts based on the ADC's signed transfer function. Calibrate against
  known inputs before using the example for absolute measurement.
- The runner checks register readback and both internal ADC test patterns.
  It expects serial 1-wire software mode. It refuses a stack with multiple
  detected ADCs by default, even when the profile selects only one of them.
  Use `--shared-miso-safe` only after confirming that every ADC on the shared
  bus releases MISO when deselected.

### Local web interface

```sh
python3 adc_web.py --simulate
# On the Pi, omit --simulate for hardware capture.
```

Open [the local web interface](http://127.0.0.1:8765). Load and edit named
profiles, save new profiles under another name, start or stop a capture, see
the current trace and most recent values, and download the recorded CSVs.
The recent trace shows a rolling window. The CSV holds the full run.

For remote access to the Pi, tunnel the loopback-only interface over SSH. Replace the username and hostname with those of your Pi:

```sh
ssh -N -L 8765:127.0.0.1:8765 user@raspberrypi.local
```

### Prometheus and Grafana

The web process serves `/metrics` on port 8765. Add the scrape job from
`config/prometheus.yml` to a Prometheus instance that can reach the same
loopback interface. Add that Prometheus instance as a Grafana data source,
then import `config/grafana-dashboard.json` and select the data source.
Prometheus samples the latest value per channel at its scrape interval.
Use the result CSV for every acquired sample.

### Waveform export for GTKWave

Use the **VCD** link beside a completed capture or convert a result CSV from
the command line:

```sh
python3 adc_wave.py results/my-capture.csv capture.vcd
gtkwave capture.vcd
```

The VCD stores voltage as real-valued signals with elapsed timestamps at
microsecond resolution. Add the signals to the GTKWave trace view and choose
**Data Format → Analog Step**.

### Start continuous capture at boot

After verifying manual capture, install the example files:

```sh
sudo install -d /opt/beiis-adc /etc/beiis-adc/profiles
sudo install -m 644 adc_capture.py adc_gpio.py adc_wave.py adc_web.py adc_web.html test_ads8686s.py /opt/beiis-adc/
sudo install -m 644 profiles/example.csv /etc/beiis-adc/profiles/
sudo install -m 644 config/beiis-adc.service /etc/systemd/system/
```

Adjust `/etc/beiis-adc/profiles/example.csv` for the installed slot and
channels, then enable the service:

```sh
sudo systemctl daemon-reload
sudo systemctl enable --now beiis-adc.service
systemctl status beiis-adc.service
```

The service starts the web interface and runs
that profile continuously at a one-second target interval. Stop or switch
profiles from the web UI. A service restart loads the example profile again.
Set `ADC_OPTIONS` in `/etc/default/beiis-adc` to pass options such as
`--interval 0.25`, `--chip /dev/gpiochip0`, or `--simulate`.
The service runs as root for EEPROM and device access and listens only on
loopback. Result files accumulate under `/var/lib/beiis-adc`; keep enough
free space for the intended run.
