"""Exercise the async RX callback ABI without a kernel build tree."""
from pathlib import Path
import subprocess
import tempfile
import unittest

COMMON = Path(__file__).resolve().parents[1] / "tools/kernel/t1s_source_common.sh"


def run_helper(command, *args):
    return subprocess.run(["bash", "-ec", 'source "$1"; shift; ' + command, "test",
                           COMMON, *args], check=True, text=True, capture_output=True).stdout.strip()


class RxMode(unittest.TestCase):
    def test_api_ignores_comments(self):
        with tempfile.TemporaryDirectory() as tmp:
            header = Path(tmp) / "netdevice.h"
            for api in ("legacy", "void", "int"):
                with self.subTest(api=api):
                    decl = "" if api == "legacy" else f"{api}\n (*ndo_set_rx_mode_async)(\nvoid);"
                    header.write_text("/* int (*ndo_set_rx_mode_async)(void); */\n" + decl)
                    self.assertEqual(run_helper('t1s_rx_mode_api "$1"', header), api)

    def test_void_callback_forwards_arguments_and_logs_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "rx.c"
            exe = Path(tmp) / "rx"
            for name in ("adin1140_rx_mode", "s2500_set_rx_mode"):
                with self.subTest(callback=name):
                    src.write_text("""
struct net_device { int err; };
struct netdev_hw_addr_list { int id; };
static int calls;
#define netdev_warn_once(dev, msg, code) ((dev)->err = (code))
struct net_device_ops {
    void (*ndo_set_rx_mode_async)(struct net_device *, struct netdev_hw_addr_list *,
                                  struct netdev_hw_addr_list *);
};
static int DRIVER(struct net_device *dev, struct netdev_hw_addr_list *uc,
                  struct netdev_hw_addr_list *mc)
{
    calls++;
    return dev && uc->id == 1 && mc->id == 2 ? -5 : -1;
}
static const struct net_device_ops ops = {
    .ndo_set_rx_mode_async = DRIVER,
};
int main(void)
{
    struct net_device dev = {0};
    struct netdev_hw_addr_list uc = {1}, mc = {2};
    ops.ndo_set_rx_mode_async(&dev, &uc, &mc);
    return calls != 1 || dev.err != -5;
}
""".replace("DRIVER", name))
                    run_helper('t1s_wrap_void_rx_mode "$1" "$2"', src, name)
                    subprocess.run(["gcc", "-std=gnu11", "-Wall", "-Werror", src, "-o", exe],
                                   check=True)
                    subprocess.run([exe], check=True)
