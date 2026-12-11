#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
source "$SCRIPT_DIR/t1s_source_common.sh"

KVER="$(uname -r)"
KDIR="/lib/modules/$KVER/build"
[[ -d "$KDIR" ]] || t1s_die "Kernel headers not found: $KDIR"

if [[ "${BEIIS_FORCE_BUILD:-0}" != "1" ]] && modinfo s2500 >/dev/null 2>&1 && modinfo ncn26000 >/dev/null 2>&1 && modinfo oa_tc6 >/dev/null 2>&1; then
    t1s_note "Running kernel already provides s2500, ncn26000 and oa_tc6."
    exit 0
fi

t1s_warn "S2500 missing; fetching the upstream S2500 v8 source set."
SRC="$(t1s_prepare_source "$REPO_ROOT" s2500 "$KVER")"
OUT="$REPO_ROOT/build/s2500"
rm -rf "$OUT"; mkdir -p "$OUT/include/linux"

cp "$SRC/include/linux/oa_tc6.h" "$OUT/include/linux/"
cp "$SRC/drivers/net/ethernet/oa_tc6/oa_tc6.c" "$OUT/oa_tc6_core.c"
cp "$SRC/drivers/net/ethernet/oa_tc6/oa_tc6_ptp.c" "$OUT/"
cp "$SRC/drivers/net/ethernet/oa_tc6/oa_tc6_tstamp.c" "$OUT/"
cp "$SRC/drivers/net/ethernet/oa_tc6/oa_tc6_std_def.h" "$OUT/"
cp "$SRC/drivers/net/ethernet/onsemi/s2500/s2500_main.c" "$OUT/"
cp "$SRC/drivers/net/ethernet/onsemi/s2500/s2500_ethtool.c" "$OUT/"
cp "$SRC/drivers/net/ethernet/onsemi/s2500/s2500_ptp.c" "$OUT/"
cp "$SRC/drivers/net/ethernet/onsemi/s2500/s2500_hw_def.h" "$OUT/"
cp "$SRC/drivers/net/phy/ncn26000.c" "$OUT/"
# The PHY driver includes this header from the matching upstream baseline.
# Reuse the header from the exact pinned backport source snapshot.
# Do not fetch an unrelated Linux revision just to make compilation pass.
HEADER_REL="drivers/net/phy/mdio-open-alliance.h"
HEADER_CACHE="$REPO_ROOT/build/t1s-source/pinned-base/$S2500_BASE_COMMIT/$HEADER_REL"
if [[ -s "$SRC/$HEADER_REL" ]]; then
    cp "$SRC/$HEADER_REL" "$OUT/mdio-open-alliance.h"
elif [[ -s "$HEADER_CACHE" ]]; then
    cp "$HEADER_CACHE" "$OUT/mdio-open-alliance.h"
else
    mkdir -p "$(dirname "$HEADER_CACHE")"
    BASE_URL="https://kernel.googlesource.com/pub/scm/linux/kernel/git/netdev/net-next/+/$S2500_BASE_COMMIT/$HEADER_REL?format=TEXT"
    if wget -q --timeout=20 --tries=3 -O "$HEADER_CACHE.b64" "$BASE_URL" &&
       base64 -d "$HEADER_CACHE.b64" > "$HEADER_CACHE.tmp" &&
       [[ -s "$HEADER_CACHE.tmp" ]]; then
        mv "$HEADER_CACHE.tmp" "$HEADER_CACHE"
    else
        rm -f "$HEADER_CACHE.b64" "$HEADER_CACHE.tmp"
        t1s_die "Pinned mdio-open-alliance.h unavailable at net-next commit $S2500_BASE_COMMIT. Refusing to mix versions."
    fi
    rm -f "$HEADER_CACHE.b64"
    cp "$HEADER_CACHE" "$OUT/mdio-open-alliance.h"
fi
grep -Eq '(^#|struct |enum |MDIO|OATC)' "$OUT/mdio-open-alliance.h" ||
    t1s_die "Invalid pinned mdio-open-alliance.h: missing expected C header content"

# Kernel 6.12 already ships an older linux/oa_tc6.h. The new OA-TC6
# source set MUST consistently include its matching local header.
cp "$OUT/include/linux/oa_tc6.h" "$OUT/oa_tc6_local.h"
for src in "$OUT"/*.c "$OUT"/*.h; do
    [[ -f "$src" ]] || continue
    sed -i 's@#include <linux/oa_tc6.h>@#include "oa_tc6_local.h"@g' "$src"
done

HEADER_BASE="/usr/src/linux-headers-${KVER%%-rpi-*}-common-rpi/include/linux"
NETDEV_H="$KDIR/include/linux/netdevice.h"
PHY_H="$KDIR/include/linux/phy.h"
[[ -f "$NETDEV_H" ]] || NETDEV_H="$HEADER_BASE/netdevice.h"
[[ -f "$PHY_H" ]] || PHY_H="$HEADER_BASE/phy.h"
[[ -f "$NETDEV_H" ]] || t1s_die "Could not locate target netdevice.h"
[[ -f "$PHY_H" ]] || t1s_die "Could not locate target phy.h"

rx_mode_api="$(t1s_rx_mode_api "$NETDEV_H")"
if [[ "$rx_mode_api" == legacy ]]; then
    t1s_warn "Target kernel has no ndo_set_rx_mode_async; adding legacy workqueue compatibility."
    python3 - "$OUT/s2500_main.c" "$OUT/s2500_hw_def.h" <<'PY'
from pathlib import Path
import sys

main = Path(sys.argv[1])
hdr = Path(sys.argv[2])
s = main.read_text()
h = hdr.read_text()

# Store a bounded multicast snapshot in private state. The legacy NDO runs
# under the netdev address lock and cannot perform sleeping SPI transfers.
member_marker = "	struct oa_tc6 *tc6;\n"
member_patch = """	struct oa_tc6 *tc6;
	struct work_struct rx_mode_work;
	spinlock_t rx_mode_lock;
	unsigned int rx_mode_flags;
	u8 rx_mode_mc_count;
	bool rx_mode_mc_overflow;
	u8 rx_mode_mc[S2500_N_MCAST_FILTERS][ETH_ALEN];
"""
if member_marker not in h:
    raise SystemExit("Could not locate S2500 private-state insertion point")
h = h.replace(member_marker, member_patch, 1)

func_start = s.index("static int s2500_set_rx_mode(struct net_device *ndev,")
func_end = s.index("\nstatic int s2500_set_mac_address", func_start)

compat = r'''
static int s2500_set_multicast_snapshot(struct s2500_info *priv,
                                        unsigned int rx_flags,
                                        const u8 mc[][ETH_ALEN],
                                        u8 mc_count, bool mc_overflow)
{
	u8 mms = OA_TC6_MAC_MMS1;
	int i, ret = 0;
	u16 addr;
	u32 val;

	if ((rx_flags & IFF_ALLMULTI) || mc_overflow ||
	    mc_count > S2500_N_MCAST_FILTERS) {
		ret = s2500_mac_ctrl_modify_bits(priv, S2500_MAC_CTRL_MCSF, true);
		if (ret)
			return ret;

		addr = S2500_REG_MAC_ADDRMASKL(1);
		ret = oa_tc6_write_register_mms(priv->tc6, mms, addr, 0);
		if (ret)
			return ret;

		addr = S2500_REG_MAC_ADDRMASKH(1);
		ret = oa_tc6_write_register_mms(priv->tc6, mms, addr, 0x100);
		if (ret)
			return ret;

		addr = S2500_REG_MAC_ADDRFILTL(1);
		ret = oa_tc6_write_register_mms(priv->tc6, mms, addr, 0);
		if (ret)
			return ret;

		val = S2500_MAC_ADDRFILT_ENABLE | 0x00000100;
		addr = S2500_REG_MAC_ADDRFILTH(1);
		return oa_tc6_write_register_mms(priv->tc6, mms, addr, val);
	}

	if (mc_count == 0) {
		ret = s2500_mac_ctrl_modify_bits(priv, S2500_MAC_CTRL_MCSF, false);
		if (ret)
			return ret;

		for (i = 1; i <= S2500_N_MCAST_FILTERS; i++) {
			addr = S2500_REG_MAC_ADDRFILTH(i);
			ret = oa_tc6_write_register_mms(priv->tc6, mms, addr, 0);
			if (ret)
				return ret;
		}
		return 0;
	}

	ret = s2500_mac_ctrl_modify_bits(priv, S2500_MAC_CTRL_MCSF, true);
	if (ret)
		return ret;

	for (i = 1; i <= S2500_N_MCAST_FILTERS; i++) {
		addr = S2500_REG_MAC_ADDRFILTH(i);
		ret = oa_tc6_write_register_mms(priv->tc6, mms, addr, 0);
		if (ret)
			return ret;
	}

	for (i = 0; i < mc_count; i++) {
		int slot = i + 1;
		u32 addrh = S2500_MAC_ADDRFILT_ENABLE |
			    get_unaligned_be16(mc[i]);
		u32 addrl = get_unaligned_be32(&mc[i][2]);

		addr = S2500_REG_MAC_ADDRFILTH(slot);
		ret = oa_tc6_write_register_mms(priv->tc6, mms, addr, addrh);
		if (ret)
			return ret;

		addr = S2500_REG_MAC_ADDRFILTL(slot);
		ret = oa_tc6_write_register_mms(priv->tc6, mms, addr, addrl);
		if (ret)
			return ret;

		addr = S2500_REG_MAC_ADDRMASKL(slot);
		ret = oa_tc6_write_register_mms(priv->tc6, mms, addr, 0xffffffff);
		if (ret)
			return ret;

		addr = S2500_REG_MAC_ADDRMASKH(slot);
		ret = oa_tc6_write_register_mms(priv->tc6, mms, addr, 0xffff);
		if (ret)
			return ret;
	}

	return 0;
}

static void s2500_rx_mode_work(struct work_struct *work)
{
	struct s2500_info *priv =
		container_of(work, struct s2500_info, rx_mode_work);
	u8 mc[S2500_N_MCAST_FILTERS][ETH_ALEN];
	unsigned long irq_flags;
	unsigned int rx_flags;
	bool overflow;
	u8 count;

	spin_lock_irqsave(&priv->rx_mode_lock, irq_flags);
	rx_flags = priv->rx_mode_flags;
	count = priv->rx_mode_mc_count;
	overflow = priv->rx_mode_mc_overflow;
	memcpy(mc, priv->rx_mode_mc, sizeof(mc));
	spin_unlock_irqrestore(&priv->rx_mode_lock, irq_flags);

	if (s2500_set_promiscuous_mode(priv, rx_flags))
		return;

	s2500_set_multicast_snapshot(priv, rx_flags, mc, count, overflow);
}

static void s2500_set_rx_mode_legacy(struct net_device *ndev)
{
	struct s2500_info *priv = netdev_priv(ndev);
	struct netdev_hw_addr *ha;
	unsigned long irq_flags;
	u8 count = 0;
	bool overflow = false;

	/*
	 * ndo_set_rx_mode() on legacy kernels may run in atomic context.
	 * Snapshot the address list while it is protected and defer all OA-TC6
	 * register accesses to the workqueue.
	 */
	spin_lock_irqsave(&priv->rx_mode_lock, irq_flags);
	priv->rx_mode_flags = ndev->flags;

	netdev_for_each_mc_addr(ha, ndev) {
		if (count < S2500_N_MCAST_FILTERS)
			ether_addr_copy(priv->rx_mode_mc[count++], ha->addr);
		else
			overflow = true;
	}

	priv->rx_mode_mc_count = count;
	priv->rx_mode_mc_overflow = overflow;
	spin_unlock_irqrestore(&priv->rx_mode_lock, irq_flags);

	schedule_work(&priv->rx_mode_work);
}
'''

# Keep the upstream async implementation in the source, but mark it unused on
# legacy kernels and add the compatibility implementation directly after it.
original = s[func_start:func_end]
original = original.replace("static int s2500_set_rx_mode(",
                            "static __maybe_unused int s2500_set_rx_mode(", 1)
s = s[:func_start] + original + compat + s[func_end:]

old_op = "	.ndo_set_rx_mode_async = s2500_set_rx_mode,\n"
new_op = "	.ndo_set_rx_mode       = s2500_set_rx_mode_legacy,\n"
if old_op not in s:
    raise SystemExit("Could not locate S2500 async RX-mode callback")
s = s.replace(old_op, new_op, 1)

init_marker = "	mutex_init(&priv->ptp_adj_lock);\n"
init_patch = """	mutex_init(&priv->ptp_adj_lock);
	spin_lock_init(&priv->rx_mode_lock);
	INIT_WORK(&priv->rx_mode_work, s2500_rx_mode_work);
"""
if init_marker not in s:
    raise SystemExit("Could not locate S2500 work initialization point")
s = s.replace(init_marker, init_patch, 1)

# Cancel compatibility work before the device-private state can disappear.
remove_marker = "	unregister_netdev(ndev);\n"
if remove_marker in s:
    s = s.replace(remove_marker,
                  "	cancel_work_sync(&priv->rx_mode_work);\n" + remove_marker,
                  1)

main.write_text(s)
hdr.write_text(h)
PY
elif [[ "$rx_mode_api" == void ]]; then
    t1s_wrap_void_rx_mode "$OUT/s2500_main.c" s2500_set_rx_mode
fi

# Backport only the NCN26000 PHY helpers that are absent from the target
# kernel. Newer kernels keep the original onsemi-v8 PHY implementation.
if ! grep -q 'phy_id_compare_model' "$PHY_H"; then
    t1s_warn "Target kernel lacks phy_id_compare_model; using legacy model-mask comparison."
    sed -i 's/phy_id_compare_model(phydev->drv->phy_id, PHY_ID_NCN26000)/phy_id_compare(phydev->drv->phy_id, PHY_ID_NCN26000, GENMASK(31, 4))/' "$OUT/ncn26000.c"
fi

if ! grep -q 'genphy_loopback_fixed_speed' "$PHY_H"; then
    t1s_warn "Target kernel lacks genphy_loopback_fixed_speed; using legacy genphy_loopback."
    sed -i 's/\.set_loopback[[:space:]]*=[[:space:]]*genphy_loopback_fixed_speed,/\.set_loopback          = genphy_loopback,/' "$OUT/ncn26000.c"
fi

if ! grep -q 'genphy_read_mmd_c45' "$PHY_H"; then
    t1s_warn "Target kernel lacks genphy_*_mmd_c45 helpers; using local NCN26000 direct-C45 wrappers."
    python3 - "$OUT/ncn26000.c" <<'PY'
from pathlib import Path
import sys

p = Path(sys.argv[1])
s = p.read_text()
include_line = '#include <linux/phy.h>'
wrapper = r'''

/* Compatibility helpers for kernels without genphy_*_mmd_c45(). */
static int ncn26000_read_mmd_c45(struct phy_device *phydev, int devnum,
                                 u16 regnum)
{
    return mdiobus_c45_read(phydev->mdio.bus, phydev->mdio.addr,
                            devnum, regnum);
}

static int ncn26000_write_mmd_c45(struct phy_device *phydev, int devnum,
                                  u16 regnum, u16 val)
{
    return mdiobus_c45_write(phydev->mdio.bus, phydev->mdio.addr,
                             devnum, regnum, val);
}
'''
if include_line not in s:
    raise SystemExit('Could not locate linux/phy.h include in NCN26000 source')
s = s.replace(include_line, include_line + wrapper, 1)
s = s.replace('= genphy_read_mmd_c45,', '= ncn26000_read_mmd_c45,')
s = s.replace('= genphy_write_mmd_c45,', '= ncn26000_write_mmd_c45,')
if 'ncn26000_read_mmd_c45,' not in s:
    raise SystemExit('Could not patch NCN26000 read_mmd callback')
if 'ncn26000_write_mmd_c45,' not in s:
    raise SystemExit('Could not patch NCN26000 write_mmd callback')
p.write_text(s)
PY
fi

if ! grep -q 'genphy_c45_oatc14_get_sqi' "$PHY_H"; then
    t1s_warn "Target kernel lacks OATC14 cable-test/SQI helpers; disabling those optional NCN26000 callbacks."
    sed -i '/^[[:space:]]*\.get_sqi[[:space:]]*=[[:space:]]*genphy_c45_oatc14_get_sqi,/d' "$OUT/ncn26000.c"
    sed -i '/^[[:space:]]*\.get_sqi_max[[:space:]]*=[[:space:]]*genphy_c45_oatc14_get_sqi_max,/d' "$OUT/ncn26000.c"
    sed -i '/^[[:space:]]*\.cable_test_get_status[[:space:]]*=[[:space:]]*genphy_c45_oatc14_cable_test_get_status,/d' "$OUT/ncn26000.c"
    sed -i '/^[[:space:]]*\.cable_test_start[[:space:]]*=[[:space:]]*genphy_c45_oatc14_cable_test_start,/d' "$OUT/ncn26000.c"
fi

cat > "$OUT/Makefile" <<'EOF'
obj-m := oa_tc6.o s2500.o ncn26000.o
oa_tc6-y := oa_tc6_core.o oa_tc6_ptp.o oa_tc6_tstamp.o
s2500-y := s2500_main.o s2500_ethtool.o s2500_ptp.o
ccflags-y += -I$(M)/include
EOF

if [[ "${BEIIS_PREPARE_ONLY:-0}" == "1" ]]; then
    t1s_note "Prepared S2500 sources in $OUT"
    exit 0
fi

make -C "$KDIR" M="$OUT" modules || t1s_die "Build failed; update the Raspberry Pi kernel rather than mixing an older OA-TC6 API."
t1s_note "Built modules in $OUT"
