BUILD_ROOT := ../../build/rpi
DTS_FILES := $(wildcard *.dts)
OVERLAYS := $(DTS_FILES:.dts=)
DTBOS := $(addprefix $(BUILD_ROOT)/,$(addsuffix .dtbo,$(OVERLAYS)))
DTC ?= dtc
.PHONY: all clean install
all: $(DTBOS)
$(BUILD_ROOT)/%.dtbo: %.dts
	mkdir -p $(BUILD_ROOT)
	$(DTC) -@ -I dts -O dtb -o $@ $<
install: all
	sudo bash ../../../../../scripts/install/hpp/install.sh /boot/firmware/overlays $(DTBOS)
clean:
	rm -rf $(BUILD_ROOT)
