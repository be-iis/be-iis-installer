BUILD_ROOT := ../../build/rpi
DTC ?= dtc
DTBOS := $(patsubst %.dts,$(BUILD_ROOT)/%.dtbo,$(wildcard *.dts))

.PHONY: all clean
all: $(DTBOS)

$(BUILD_ROOT)/%.dtbo: %.dts Makefile
	mkdir -p $(@D)
	$(DTC) -@ -H epapr -Wno-unit_address_vs_reg -I dts -O dtb -o $@ $<

clean:
	rm -f $(DTBOS)
