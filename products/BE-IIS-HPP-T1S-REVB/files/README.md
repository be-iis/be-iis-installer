# LAN8651 MDIO deadlock test

If `lan865x` stays in `coming` and the kernel stack shows
`beiis_microchip_write_mmd_c45` waiting in `mdiobus_c45_write`, the
Microchip fallback tries to take the MDIO lock twice. The
[patch](LAN8651-MDIO-Deadlock.patch) uses the read and write helpers that
expect phylib to hold the lock. Apply it once before building.

## Raspberry Pi

Use the existing Pi build environment with matching kernel headers, `dtc`
and `b4` for the upstream fallback. Keep Wi-Fi or console access available.
The commands use a separate worktree and stage three modules for the next
boot (`oa_tc6`, `lan865x`, `microchip_t1s`). The installed overlays and
ADI/onsemi modules stay in place.

```bash
cd ~/be-iis-installer &&
git fetch origin test/lan8651-mdio-deadlock &&
git worktree add --detach ~/lan8651-test FETCH_HEAD &&
cd ~/lan8651-test &&
patchfile=products/BE-IIS-HPP-T1S-REVB/files/LAN8651-MDIO-Deadlock.patch &&
git apply --check "$patchfile" &&
git apply "$patchfile" &&
python3 scripts/install_tasks.py --rebuild microchip &&
sudo python3 scripts/t1s_stack_install.py stage --report build/install-report.json
```

After `STAGED: 3 modules`, save the printed rollback command and run
`sudo reboot`. Avoid unloading a driver stuck in probe.

## Verify after reboot

With the LAN8651 in slot I and the ADC in slot II, expect `live` and a
network interface under `spi0.0/net/`. Check the ADC separately for all
eight A/B pairs. A grounded B2 should read close to 0 V.

```bash
cd ~/lan8651-test
cat /sys/module/lan865x/initstate
ls /sys/bus/spi/devices/spi0.0/net/
ip -br link
sudo python3 products/BE-IIS-HPP-ADC-REVB/examples/test_ads8686s.py
```

To roll back, run the saved rollback command from `~/lan8651-test`
on the same kernel and reboot again.
