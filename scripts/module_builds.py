"""Kernel module builders and their outputs, shared by build and installation."""

# A single independent worker owns each driver build directory.
PRODUCT_MODULES = {
    "BE-IIS-HPP-T1L-REVB": ("adin1110", "tools/kernel/adin1110_mod_build.sh", ("adin1110.ko",)),
    "BE-IIS-HPP-UART-REVB": ("sc16is752", "tools/kernel/sc16is7xx_mod_build.sh", ("sc16is7xx.ko", "sc16is7xx_spi.ko")),
    "BE-IIS-HPP-CAN-FD-SIC-REVB": ("mcp251xfd", "tools/kernel/mcp251xfd_mod_build.sh", ("mcp251xfd.ko",)),
    "BE-IIS-HPP-LAN-REVB": ("ksz8851", "tools/kernel/ksz8851_mod_build.sh", ("ks8851.ko",)),
    "BE-IIS-HPP-SPE-NOISE": ("machxo2-fpga-manager", "tools/kernel/machxo2_fpga_mgr_build.sh",
                               ("fpga-mgr.ko", "fpga-bridge.ko", "fpga-region.ko", "of-fpga-region.ko", "machxo2-spi.ko")),
}
T1S_OUTPUTS = ("oa_tc6.ko", "lan865x.ko", "microchip_t1s.ko",
               "adin1140.ko", "adin1140-phy.ko", "s2500.ko", "ncn26000.ko")
