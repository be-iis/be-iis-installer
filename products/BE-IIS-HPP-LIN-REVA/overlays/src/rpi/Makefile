BUILD_ROOT := ../../build/rpi
DTC := dtc
DTS_FILES := $(wildcard *.dts)
DTBOS := $(addprefix $(BUILD_ROOT)/,$(DTS_FILES:.dts=.dtbo))

.PHONY: all clean

all: $(DTBOS)

$(BUILD_ROOT)/%.dtbo: %.dts
	mkdir -p $(BUILD_ROOT)
	$(DTC) -@ -I dts -O dtb -o $@ $<

clean:
	rm -f $(DTBOS)
