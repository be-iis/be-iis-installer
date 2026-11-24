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

if [[ ! "$KVER" =~ ^([0-9]+)\.([0-9]+)\. ]] ||
   (( BASH_REMATCH[1] < 6 || (BASH_REMATCH[1] == 6 && BASH_REMATCH[2] < 12) )); then
    die "Unsupported kernel version: $KVER (requires >= 6.12)"
fi
KSERIES="${BASH_REMATCH[1]}.${BASH_REMATCH[2]}"

[ -d "$KDIR" ] || die "Kernel build directory not found: $KDIR"
[ -f "$KDIR/include/generated/autoconf.h" ] || die "Missing autoconf.h in $KDIR"
[ -f "$KDIR/Makefile" ] || die "Missing kernel Makefile in $KDIR"

STEP="STEP2"
say "$STEP" "Preparing build directory"

BUILD_DIR="${REPO_ROOT}/build/adin1110"
rm -rf "$BUILD_DIR"
mkdir -p "$BUILD_DIR"

STEP="STEP3"
say "$STEP" "Resolving ADIN1110 source for $KVER"

DRIVER_PATH="drivers/net/ethernet/adi/adin1110.c"
SOURCE_FILE="$BUILD_DIR/adin1110.c"
for tree in "/lib/modules/$KVER/source" "$KDIR"; do
    if [[ -s "$tree/$DRIVER_PATH" ]]; then
        say "$STEP" "Using kernel source from $tree"
        cp "$tree/$DRIVER_PATH" "$SOURCE_FILE"
        break
    fi
done

if [[ ! -s "$SOURCE_FILE" ]]; then
    for tool in dpkg-query dpkg-deb apt-get tar; do require_command "$tool"; done
    SOURCE_VERSION=""
    for package in "linux-headers-$KVER" "linux-image-$KVER"; do
        metadata="$(dpkg-query -W -f='${db:Status-Status} ${source:Package} ${source:Version}' "$package" 2>/dev/null)" || continue
        read -r status source_name version <<< "$metadata"
        if [[ "$status" == installed && "$source_name" == linux && -n "$version" ]]; then
            SOURCE_VERSION="$version"
            break
        fi
    done
    [[ -n "$SOURCE_VERSION" ]] || die "Cannot identify the installed kernel source package for $KVER"

    SOURCE_PACKAGE="linux-source-$KSERIES"
    SOURCE_DEB="${SOURCE_PACKAGE}_${SOURCE_VERSION#*:}_all.deb"
    mkdir "$BUILD_DIR/source-package"
    say "$STEP" "Using $SOURCE_PACKAGE version $SOURCE_VERSION"
    if ! (cd "$BUILD_DIR/source-package" && apt-get download "$SOURCE_PACKAGE=$SOURCE_VERSION"); then
        [[ "$SOURCE_VERSION" == *+rpt* ]] ||
            die "Exact source package unavailable: $SOURCE_PACKAGE=$SOURCE_VERSION"
        say "$STEP" "Fetching the same version from the Raspberry Pi package archive"
        wget -nv -O "$BUILD_DIR/source-package/$SOURCE_DEB" \
            "https://archive.raspberrypi.com/debian/pool/main/l/linux/$SOURCE_DEB" ||
            die "Exact source package unavailable: $SOURCE_PACKAGE=$SOURCE_VERSION"
    fi

    deb="$BUILD_DIR/source-package/$SOURCE_DEB"
    # APT escapes an epoch colon in its download filenames.
    if [[ ! -f "$deb" && "$SOURCE_VERSION" == *:* ]]; then
        deb="$BUILD_DIR/source-package/${SOURCE_PACKAGE}_${SOURCE_VERSION/:/%3a}_all.deb"
    fi
    [[ "$(dpkg-deb -f "$deb" Package)" == "$SOURCE_PACKAGE" &&
       "$(dpkg-deb -f "$deb" Version)" == "$SOURCE_VERSION" ]] ||
        die "Downloaded source package does not match $KVER"

    dpkg-deb -x "$deb" "$BUILD_DIR/source-package/extracted"
    tar -xJOf "$BUILD_DIR/source-package/extracted/usr/src/$SOURCE_PACKAGE.tar.xz" \
        --wildcards "*/$DRIVER_PATH" > "$SOURCE_FILE"
    [[ -s "$SOURCE_FILE" ]] || die "Missing $DRIVER_PATH in $SOURCE_PACKAGE=$SOURCE_VERSION"
    rm -rf "$BUILD_DIR/source-package"
fi

STEP="STEP3b"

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

printf 'obj-m := adin1110.o\n\nall:\n\t$(MAKE) -C /lib/modules/$(shell uname -r)/build M=$(PWD) modules\n\nclean:\n\t$(MAKE) -C /lib/modules/$(shell uname -r)/build M=$(PWD) clean\n' > "$BUILD_DIR/Makefile"

STEP="STEP5"
say "$STEP" "Building module"

make -C "$KDIR" M="$BUILD_DIR" modules

[ -f "$BUILD_DIR/adin1110.ko" ] || die "adin1110.ko was not created"

if [[ "${BEIIS_BUILD_ONLY:-0}" == "1" ]]; then
    say "STEP6" "Build-only mode: skipping module installation and depmod"
    exit 0
fi

STEP="STEP6"
say "$STEP" "Installing module"

sudo install -D -m 644 "$BUILD_DIR/adin1110.ko" "/lib/modules/$KVER/updates/adin1110.ko"
sudo depmod "$KVER"

STEP="STEP7"
say "$STEP" "Done"
say "$STEP" "Try loading with:"
say "$STEP" "sudo modprobe adin1110"
