#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"

die() {
    echo "Error: $1" >&2
    exit 1
}

say() {
    step="$1"
    msg="$2"
    printf "%s: %s\n" "$step" "$msg"
}

require_command() {
    cmd="$1"
    command -v "$cmd" >/dev/null 2>&1 || die "Required command not found: $cmd"
}

STEP="STEP0"
say "$STEP" "Checking required tools"

require_command uname
require_command wget
require_command make
require_command gcc
require_command sudo

KVER="$(uname -r)"
KDIR="/lib/modules/$KVER/build"

say "$STEP" "Running kernel: $KVER"
say "$STEP" "Kernel build directory: $KDIR"

STEP="STEP1"
say "$STEP" "Checking kernel compatibility"

[[ "$KVER" =~ ^([0-9]+)\.([0-9]+)\.([0-9]+) ]] || die "Unrecognized kernel release: $KVER"
KBASE="${BASH_REMATCH[0]}"
KBRANCH="rpi-${BASH_REMATCH[1]}.${BASH_REMATCH[2]}.y"

[ -d "$KDIR" ] || die "Kernel build directory not found: $KDIR"
[ -f "$KDIR/include/generated/autoconf.h" ] || die "Missing autoconf.h in $KDIR"
[ -f "$KDIR/Makefile" ] || die "Missing kernel Makefile in $KDIR"

STEP="STEP2"
say "$STEP" "Preparing build directory"

BUILD_DIR="${REPO_ROOT}/build/adin1110"
rm -rf "$BUILD_DIR"
mkdir -p "$BUILD_DIR"

STEP="STEP3"
say "$STEP" "Downloading sources"

MDIO_SRC="drivers/net/ethernet/adi/adin1110.c"
PHY_SRC="drivers/net/phy/adin1100.c"
SOURCE_DIR="/lib/modules/$KVER/source"

fetch_sources() {
    local url="https://raw.githubusercontent.com/raspberrypi/linux/$1"
    wget -nv -O "$BUILD_DIR/adin1110.c" "$url/$MDIO_SRC" &&
        wget -nv -O "$BUILD_DIR/adin1100.c" "$url/$PHY_SRC"
}

if [[ -f "$SOURCE_DIR/$MDIO_SRC" && -f "$SOURCE_DIR/$PHY_SRC" ]]; then
    say "$STEP" "Using kernel sources in $SOURCE_DIR"
    cp "$SOURCE_DIR/$MDIO_SRC" "$SOURCE_DIR/$PHY_SRC" "$BUILD_DIR/"
else
    # Raspberry Pi OS records the exact source commit in the header package.
    # Inspect only the installed release's entry, never an older changelog entry.
    changelog="/usr/share/doc/linux-headers-$KVER/changelog.Debian.gz"
    revision=""
    if [[ -r "$changelog" ]]; then
        revision="$(gzip -cd "$changelog" | awk -v version="$KBASE" '
            /^linux \(/ { entry++; pkg=$2; sub(/^\(([0-9]+:)?/, "", pkg) }
            entry == 1 && index(pkg, version "-") == 1 && /Linux commit:/ &&
                length($NF) == 40 && $NF ~ /^[[:xdigit:]]+$/ { print $NF }
        ')" || revision=""
    fi
    if [[ -n "$revision" ]] && fetch_sources "$revision"; then
        say "$STEP" "Using Raspberry Pi kernel commit $revision for $KVER"
    else
        say "$STEP" "Using Raspberry Pi branch $KBRANCH against the installed headers"
        fetch_sources "$KBRANCH" || die "Cannot obtain both driver sources from $KBRANCH"
    fi
fi
patch -d "$BUILD_DIR" -p0 --batch --forward --fuzz=0 < "$REPO_ROOT/products/BE-IIS-HPP-2T1L-REVA/files/adin2111-mdio-dt.patch"

STEP="STEP3b"

# Stable branches can backport field renames after the target kernel shipped.
# Preserve the network-namespace restriction using the target API spelling.
for header_dir in "$KDIR/include/linux" "$SOURCE_DIR/include/linux" \
        "/usr/src/linux-headers-${KVER%%-rpi-*}-common-rpi/include/linux"; do
    [[ -r "$header_dir/netdevice.h" ]] || continue
    for field in netns_immutable netns_local; do
        if grep -Eq "[[:space:]]${field}[[:space:]]*:[[:space:]]*1" "$header_dir/netdevice.h"; then
            sed -i -E "s/netdev->netns_(immutable|local)[[:space:]]*=[[:space:]]*true;/netdev->${field} = true;/" \
                "$BUILD_DIR/adin1110.c"
            say "$STEP" "Target network namespace field: $field"
            break
        fi
    done
    break
done

if grep -q '^CONFIG_NET_SWITCHDEV=y' "$KDIR/.config"; then
    say "$STEP" "CONFIG_NET_SWITCHDEV enabled, no compatibility patch needed"
else
    say "$STEP" "Applying compatibility patch for kernels without CONFIG_NET_SWITCHDEV"

    sed -i '/offload_fwd_mark = port_priv->priv->forwarding;/c\
#ifdef CONFIG_NET_SWITCHDEV\
\t\t\trxb->offload_fwd_mark = port_priv->priv->forwarding;\
#endif' "$BUILD_DIR/adin1110.c"
fi

STEP="STEP3c"
say "$STEP" "Applying BE-IIS random MAC fallback patch"

PATCH_FILE="${REPO_ROOT}/products/BE-IIS-HPP-T1L-REVB/files/adin1110-random-mac-fallback.patch"

if [ -f "$PATCH_FILE" ]; then
    if patch -d "$BUILD_DIR" -p0 --forward --dry-run < "$PATCH_FILE" >/dev/null 2>&1; then
        patch -d "$BUILD_DIR" -p0 --forward < "$PATCH_FILE"
        say "$STEP" "Patch applied: $PATCH_FILE"
    else
        say "$STEP" "WARNING: Patch could not be applied, continuing without random MAC fallback"
    fi
else
    say "$STEP" "WARNING: Patch file not found: $PATCH_FILE"
fi

STEP="STEP4"
say "$STEP" "Creating Makefile"

printf 'obj-m := adin1110.o adin1100.o\n\nall:\n\t$(MAKE) -C /lib/modules/$(shell uname -r)/build M=$(PWD) modules\n\nclean:\n\t$(MAKE) -C /lib/modules/$(shell uname -r)/build M=$(PWD) clean\n' > "$BUILD_DIR/Makefile"

STEP="STEP5"
say "$STEP" "Building module"

make -C "$KDIR" M="$BUILD_DIR" modules

[ -f "$BUILD_DIR/adin1100.ko" ] || die "adin1100.ko was not created"
[ -f "$BUILD_DIR/adin1110.ko" ] || die "adin1110.ko was not created"

if [[ "${BEIIS_BUILD_ONLY:-0}" == "1" ]]; then
    say "STEP6" "Build-only mode: skipping module installation and depmod"
    exit 0
fi

STEP="STEP6"
say "$STEP" "Installing module"

sudo install -D -m 644 "$BUILD_DIR/adin1110.ko" "/lib/modules/$KVER/updates/adin1110.ko"
sudo install -D -m 644 "$BUILD_DIR/adin1100.ko" "/lib/modules/$KVER/updates/adin1100.ko"
sudo depmod "$KVER"

STEP="STEP7"
say "$STEP" "Done"
say "$STEP" "Try loading with:"
say "$STEP" "sudo modprobe adin1110"
