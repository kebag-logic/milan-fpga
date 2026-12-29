
VERILATOR ?= verilator
VERILATOR_JOBS ?= 8
PB_SRC ?= ../../../hdl/ieee1722/aaf/KL_i2s_playback.sv
MDIR ?= obj_dir
SRCS = ../../../hdl/common/cdc_pair_fifo.sv ../../../hdl/common/cdc_pulse.sv $(PB_SRC)
BUILD = $(VERILATOR) --cc --exe --build -j $(VERILATOR_JOBS) --top-module KL_i2s_playback \
	  -Wall -Wno-fatal -Wno-DECLFILENAME -Wno-UNUSEDSIGNAL -Wno-WIDTHEXPAND \
	  -Wno-WIDTHTRUNC -Wno-UNUSEDPARAM -Wno-EOFNEWLINE \
	  -CFLAGS "-std=c++17 -O2 -Wall -Wextra"

.PHONY: run formats setpoint mutants clean
run: formats setpoint mutants

# the channel counts, the rails and the pins, with the FIFO's midpoint as the target
formats:
	$(BUILD) --Mdir $(MDIR) $(SRCS) sim_main.cpp -o Vi2spb_sim
	$(abspath $(MDIR))/Vi2spb_sim

# the delay from the input to the pins, with the datapath's target of 16 pairs (#1245)
setpoint:
	$(BUILD) --Mdir $(MDIR)_setpoint -GSETPOINT_P=16 -GCLK_FREQ_HZ=50000000 $(SRCS) sim_setpoint.cpp -o Vi2spb_setpoint
	$(abspath $(MDIR)_setpoint)/Vi2spb_setpoint

# planted defects of the delay, each in a copy of the module
OUT ?= $(MDIR)_mutants
mutants:
	python3 mutants.py --output $(OUT)

clean:
	rm -rf $(MDIR) $(MDIR)_setpoint $(OUT)
