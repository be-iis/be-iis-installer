# Independent installer tasks (preview)

To install all HATs, run `bash scripts/install/install-all.sh` from the repository
root. To install just a T1L, use `bash scripts/install/install-all.sh t1l`.
The full installer stages successful driver groups, copies successful overlays,
and completes the common system setup after individual build failures. A partial
installation exits nonzero after the summary and leaves reboot to the operator.
After any failure the installer prints a summary and the path of a single
`install-errors.*.txt` attachment, normally under `build/`. Please send that
file to contact@be-iis.eu so we can investigate. Successful runs do not show
this request. Each failed run has its own file.

T1S products share OA-TC6. When only some MAC-PHY pairs build, the installer
checks those pairs and any retained consumers against the provider before
staging the compatible set. Other HATs and device-tree overlays are independent.

On Raspberry Pi OS, the installer requests `device-tree-compiler` and `cpp`
to compile overlays, `raspi-utils-dt` when `dtoverlay` is missing, and `kmod`,
`udev` and `systemd` to activate the installed hardware. HTTPS downloads use
`ca-certificates`. T1L uses `patch`. T1S requests `b4` separately to fetch
the onsemi patch series when necessary. If a batch of common APT packages
fails, the installer retries them individually and records outstanding failures.

Fresh installations obtain `eepdump`, `eepmake` and `eepflash.sh` from
`raspi-utils-eeprom`. When that package is unavailable or an earlier installer
put these tools in `/usr/local/bin`, the installer builds the EEPROM tools
with CMake. Missing kernel headers are looked up by the full running kernel
release before trying the Raspberry Pi flavour package. Raspberry Pi OS
supplies Bash, APT, dpkg, coreutils, findutils, grep, sed, gzip and an awk
implementation as part of the base system.

To build without installing, run from the repository root:

```sh
python3 scripts/install_tasks.py
python3 scripts/install_tasks.py adi onsemi
python3 scripts/install_tasks.py --report build/my-install-report.json
```

The terminal view shows one main item per product and only remaining substeps. A
successful step disappears from the sub-list. Failed steps remain marked as
failed and are logged. Each step and each product is attempted independently;
the process exits nonzero **only after** all requested tasks were attempted.
The report includes commands, exit codes, full output, timestamp, and kernel
release. This entry point builds modules and overlays, but it does **not** yet
install modules into /lib/modules, modify config.txt, or reboot.

Source selection policy (in progress):
* Prefer exact running kernel sources from /lib/modules/$(uname -r)/source.
* Use backports only when required functionality is absent.
* Microchip B1 needs a >=6.13 feature baseline; older kernels need a compatible
  backport. Merely downloading a >=6.13 source does not make it compatible with
  a 6.12 kernel. This must be verified by compiling against the target headers.
* Never treat kernel-branch HEAD as an exact match to the running kernel.

Limitations: existing legacy build scripts still use a branch-head/upstream
fallback, and the kernel source resolution has not yet been validated on the
target Raspberry Pi. Docker packaging is not wired into this preview. Kernel
module builds inside Docker require explicit host kernel-header/source mounts
and architecture-matched build dependencies.
