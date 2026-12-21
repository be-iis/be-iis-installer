#!/usr/bin/env bash
# BE-IIS installer: stable, customer-facing entry point.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
STAGES=(
    01_install_eepdump.sh
    02_install-mods.sh
    02b_install-built-modules.sh
    04_install_hatpp_service.sh
    03_install-overlays.sh
    05_install-udev-rules.sh
    06_I2C_VC_ena.sh
)
FAILED_STAGES=()
GREEN='' RED='' YELLOW='' RESET=''
if [[ -t 1 && -z "${NO_COLOR:-}" ]]; then
    GREEN=$'\033[32m'; RED=$'\033[31m'
    YELLOW=$'\033[33m'; RESET=$'\033[0m'
fi
log() { printf '[INFO] %s\n' "$*"; }

# Keep stage diagnostics even when Python or its build report is unavailable.
RUN_DIR="$(mkdir -p "$ROOT/build" && mktemp -d "$ROOT/build/install-run.XXXXXXXX")" || RUN_DIR="$(mktemp -d)"
RUN_REPORT="$RUN_DIR/build.json"
trap 'rm -rf -- "$RUN_DIR"' EXIT

run_stage() {
    local name="$1" code output="$RUN_DIR/$1.log"
    shift
    log "Running $name"
    # Preserve the build dashboard on a terminal. The worker commands' full
    # output is already recorded in the JSON report.
    if [[ "$name" == 02_install-mods.sh && -t 1 ]]; then
        { "$@" 2>&1 >&3 | tee "$output" >&2; } 3>&1 && code=0 || code=$?
    else
        "$@" 2>&1 | tee "$output" && code=0 || code=$?
    fi
    if (( code )); then
        FAILED_STAGES+=("$name")
        printf '%s[ERROR] %s exited with status %d. Continuing.%s\n' "$RED" "$name" "$code" "$RESET" >&2
        printf '\n[%s] exit %d\n' "$name" "$code" >> "$RUN_DIR/errors"
        cat "$output" >> "$RUN_DIR/errors"
    else
        printf '%s[INFO] OK: %s%s\n' "$GREEN" "$name" "$RESET"
    fi
}

print_build_summary() {
    local report="$RUN_REPORT"
    [[ -s "$report" ]] || { printf '%s[WARN] No build report found%s\n' "$YELLOW" "$RESET"; return; }
    python3 - "$report" "$([[ -t 1 && -z "${NO_COLOR:-}" ]] && echo yes || echo no)" <<'PY'
import json
import sys

palette = {"PASS": "\033[32m", "SKIP": "\033[33m", "FAIL": "\033[31m"}
color = sys.argv[2] == "yes"
try:
    with open(sys.argv[1], encoding="utf-8") as fp:
        report = json.load(fp)
        tasks = report["tasks"]
except (OSError, KeyError, ValueError) as exc:
    print("[WARN] Cannot display build report:", exc)
else:
    counts = {"PASS": 0, "SKIP": 0, "FAIL": 0}
    print("\n[INFO] Product build summary:")
    for name, steps in tasks.items():
        state = ("SKIP" if not steps else
                 "FAIL" if any(step.get("status") == "failed" for step in steps) else
                 "PASS" if all(step.get("status") == "ok" for step in steps) else "SKIP")
        counts[state] += 1
        line = f"  [{state}] {name}"
        if color:
            line = palette[state] + line + "\033[0m"
        print(line)
        for step in steps:
            if step.get("status") == "failed":
                print(f"    {step['step']} (exit {step['returncode']})")
                for detail in step["output"].splitlines()[-8:]:
                    print(f"    {detail}")
    if report.get("t1s_compatibility_report_error"):
        print("[ERROR]", report["t1s_compatibility_report_error"])
    print(f"[INFO] Builds passed: {counts['PASS']} | skipped: {counts['SKIP']} | failed: {counts['FAIL']}")
    print("[INFO] Note: build success does not by itself confirm kernel-module installation.")
PY
}

apt_get=(apt-get)
if (( EUID != 0 )); then apt_get=(sudo apt-get); fi

install_packages() {
    local package failed=0
    "${apt_get[@]}" install -y "$@" && return 0
    log 'APT could not install the package set. Retrying each package individually.'
    for package in "$@"; do
        if ! "${apt_get[@]}" install -y "$package"; then
            printf '[ERROR] Could not install package %s\n' "$package" >&2
            failed=1
        fi
    done
    return "$failed"
}

run_stage apt-update "${apt_get[@]}" update
run_stage system-packages install_packages \
    sudo python3 git ca-certificates make gcc cpp build-essential patch \
    device-tree-compiler pkg-config wget curl bc kmod automake autoconf libtool \
    i2c-tools systemd udev
# Older Pi images may already supply dtoverlay through a different package.
if ! command -v pinctrl >/dev/null; then
    run_stage pinctrl "${apt_get[@]}" install -y raspi-utils-core
fi
if ! command -v dtoverlay >/dev/null; then
    run_stage dtoverlay "${apt_get[@]}" install -y raspi-utils-dt
fi
run_stage kernel-build-environment bash "$ROOT/scripts/bootstrap/prepare-rpi-build-env.sh"

for name in "${STAGES[@]}"; do
    # Do not publish a reset-holding firmware alias without its boot service.
    if [[ "$name" == 03_install-overlays.sh && " ${FAILED_STAGES[*]} " == *" 04_install_hatpp_service.sh "* ]]; then
        log "Skipping overlays because the HPP loader was not installed."
        continue
    fi
    args=()
    case "$name" in
        02_install-mods.sh) args=(--for-install --report "$RUN_REPORT" -- "$@") ;;
        02b_install-built-modules.sh) args=("$RUN_REPORT") ;;
        03_install-overlays.sh) args=("$ROOT" "$RUN_REPORT") ;;
    esac
    run_stage "$name" bash "$SCRIPT_DIR/$name" "${args[@]}"
done

if [[ -s "$RUN_REPORT" ]]; then
    run_stage save-build-report cp -- "$RUN_REPORT" "$ROOT/build/install-report.json"
fi
print_build_summary || log 'Could not display the product build summary.'

if (( ${#FAILED_STAGES[@]} )); then
    # Keep one self-contained attachment per failed run, including failures
    # after compilation, even when a later retry succeeds.
    report_dir="$(dirname "$RUN_DIR")"
    ERROR_REPORT="$(mktemp "$report_dir/install-errors.XXXXXXXX.txt")"
    {
        printf 'BE-IIS installation error report\nDate (UTC): %s\nKernel: %s\n' "$(date -u +%FT%TZ)" "$(uname -r)"
        printf 'Installer revision: %s\n' "$(git -C "$ROOT" rev-parse --short HEAD 2>/dev/null || echo unknown)"
        printf 'Requested products: %s\n' "${*:-all}"
        cat "$RUN_DIR/errors"
        if [[ -s "$RUN_REPORT" ]]; then
            printf '\nProduct build report\n'
            cat "$RUN_REPORT"
        fi
    } > "$ERROR_REPORT"
    printf '\n%s[ERROR] Installation finished with errors in the following steps:%s\n' "$RED" "$RESET"
    for stage in "${FAILED_STAGES[@]}"; do
        printf '  - %s\n' "$stage"
        if [[ "$stage" != 02_install-mods.sh ]]; then
            tail -n 3 "$RUN_DIR/$stage.log"
        fi
    done
    if [[ $EUID -eq 0 && ${SUDO_UID:-} =~ ^[0-9]+$ ]]; then
        chown -- "$SUDO_UID" "$ERROR_REPORT" || log 'Use sudo to read the error report.'
    fi
    printf 'Error report: %s\n' "$ERROR_REPORT"
    printf 'Please send this report to contact@be-iis.eu so we can help. Thank you!\n'
    log 'Reboot manually to activate the installed components.'
    exit 1
fi

printf '%s[INFO] Installation complete.%s\n' "$GREEN" "$RESET"
if [[ -t 0 ]]; then
    read -r -p 'Press ENTER to reboot now or CTRL+C to cancel ...'
    sudo systemctl reboot
else
    log 'Non-interactive run: reboot not requested.'
fi
