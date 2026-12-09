#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"

REPO_URL="https://github.com/raspberrypi/utils.git"

SRC_DIR="${REPO_ROOT}/build/src/raspberrypi-utils"
BUILD_DIR="${REPO_ROOT}/build/cmake/raspberrypi-utils"
STAGE_DIR="${REPO_ROOT}/build/stage/raspberrypi-utils"

INSTALL_PREFIX="/usr/local"
INSTALL_BIN_DIR="${INSTALL_PREFIX}/bin"

log() {
    printf '[INFO] %s\n' "$*"
}

die() {
    printf '[ERROR] %s\n' "$*" >&2
    exit 1
}

require_command() {
    command -v "$1" >/dev/null 2>&1 || die "Missing required command: $1"
}

sudo apt-get update || log "Trying the existing APT indexes."
# On upgrades, refresh tools installed by earlier releases in /usr/local/bin.
# They take precedence over a packaged copy in /usr/bin.
if [[ ! -e "$INSTALL_BIN_DIR/eepdump" && ! -e "$INSTALL_BIN_DIR/eepmake" && ! -e "$INSTALL_BIN_DIR/eepflash.sh" ]]; then
    if sudo apt-get install -y raspi-utils-eeprom &&
        command -v eepdump >/dev/null && command -v eepmake >/dev/null && command -v eepflash.sh >/dev/null; then
        log "EEPROM tools installed from raspi-utils-eeprom."
        exit 0
    fi
    log "Packaged EEPROM tools unavailable. Building them from source."
fi

log "STEP1: Installing EEPROM build prerequisites"
sudo apt-get install -y ca-certificates git cmake make gcc build-essential

require_command git
require_command cmake
require_command make
require_command gcc
require_command sudo

log "STEP2: Preparing directories"
mkdir -p "${REPO_ROOT}/build/src"
mkdir -p "${REPO_ROOT}/build/cmake"
mkdir -p "${REPO_ROOT}/build/stage"

log "STEP3: Fetching sources"
if [[ ! -d "${SRC_DIR}/.git" ]]; then
    git clone --depth 1 "${REPO_URL}" "${SRC_DIR}"
else
    git -C "${SRC_DIR}" fetch --depth 1 origin
    git -C "${SRC_DIR}" reset --hard origin/HEAD
fi

[[ -f "${SRC_DIR}/eeptools/CMakeLists.txt" ]] || die "EEPROM sources not found in ${SRC_DIR}"

log "STEP4: Cleaning old build/stage directories"
rm -rf "${BUILD_DIR}" "${STAGE_DIR}"
mkdir -p "${BUILD_DIR}" "${STAGE_DIR}"

log "STEP5: Configuring build"
cmake \
    -S "${SRC_DIR}/eeptools" \
    -B "${BUILD_DIR}" \
    -DCMAKE_BUILD_TYPE=Release \
    -DCMAKE_INSTALL_PREFIX="${INSTALL_PREFIX}" \
    -DCMAKE_C_FLAGS="-Wno-error -Wno-alloc-size-larger-than"

log "STEP6: Building utils"
cmake --build "${BUILD_DIR}" -j"$(nproc)"

log "STEP7: Installing into staging directory"
DESTDIR="${STAGE_DIR}" cmake --install "${BUILD_DIR}"

log "STEP8: Installing selected tools to target"
failed=0
for tool in eepdump eepmake eepflash.sh; do
    src="$STAGE_DIR$INSTALL_BIN_DIR/$tool"
    if [[ ! -f "$src" ]]; then
        printf '[ERROR] Missing built tool: %s\n' "$src" >&2
        failed=1
        continue
    fi
    sudo install -m 755 "$src" "$INSTALL_BIN_DIR/$tool" || failed=1
done
if (( failed )); then exit 1; fi

log "STEP9: Verifying installation"
require_command eepdump
require_command eepmake
require_command eepflash.sh

log "Installed tools:"
log "  $(command -v eepdump)"
log "  $(command -v eepmake)"
log "  $(command -v eepflash.sh)"

log "Done."
