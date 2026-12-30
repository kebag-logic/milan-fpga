# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
#
# The gPTP timestamp unit (hdl/ieee8021as/gptp_tsu/KL_gptp_tsu.sv, #884) beside the plane's own transmit-time module.
#   make            the run, then every planted defect
#   make run        the run alone
#   make mutants    the planted defects alone (mutants.py), MUTANT_JOBS at once
VERILATOR ?= verilator
VERILATOR_JOBS ?= 8
HDL  = ../../../hdl
TSU ?= $(HDL)/ieee8021as/gptp_tsu/KL_gptp_tsu.sv
MDIR ?= obj_dir
MUTANT_JOBS ?= 4
SRCS = $(HDL)/ieee8021as/gptp_tsu/KL_gptp_tsu_pkg.sv $(TSU) \
       $(HDL)/ieee8021as/gptp_plane/KL_gptp_txret.sv \
       $(HDL)/ieee8021as/gptp_plane/KL_gptp_gmii_launch.sv \
       $(HDL)/common/cdc_pulse.sv $(HDL)/common/cdc_handshake.sv tb_gptp_tsu.sv
VFLAGS = --cc --exe --build -j $(VERILATOR_JOBS) -Wall -Wno-fatal -Werror-USERERROR -Werror-PINMISSING -Werror-UNDRIVEN \
         -Wno-DECLFILENAME -Wno-UNUSEDSIGNAL -Wno-UNUSEDPARAM -Wno-PINCONNECTEMPTY -Wno-WIDTHEXPAND -Wno-WIDTHTRUNC \
         -Wno-GENUNNAMED -Wno-PROCASSINIT -CFLAGS "-std=c++17 -O2 -Wall -Wextra"

.PHONY: all build run refused run-planted mutants clean

all: run mutants

build:
	$(VERILATOR) $(VFLAGS) --top-module tb_gptp_tsu --Mdir $(MDIR) $(SRCS) sim_main.cpp -o Vtb_gptp_tsu

run: build refused
	$(abspath $(MDIR))/Vtb_gptp_tsu

# What the unit refuses: a reset of the observer's bus side alone or of the unit alone, a reset that leaves the MAC
# side running or resets it for too short a time, and parameters that give no time.
# Each must be refused in the unit's own words.
REFUSED = ETH_TICK_NS_P=0 DP_TICK_NS_P=0 PHC_CLK_HZ_P=0 FIFO_DEPTH_P=24 TDATA_WIDTH_P=32
refused: build
	@for r in two-resets unit-alone; do \
	  ! $(abspath $(MDIR))/Vtb_gptp_tsu $$r > $(MDIR)/refused.log 2>&1 && \
	    grep -q "KL_gptp_tsu: rst_n and the observer's dp_rst_n differ" $(MDIR)/refused.log || \
	    { cat $(MDIR)/refused.log; echo "FAIL: $$r was not refused"; exit 1; }; done
	@for r in mac-side-runs-on mac-side-too-short; do \
	  ! $(abspath $(MDIR))/Vtb_gptp_tsu $$r > $(MDIR)/refused.log 2>&1 && \
	    grep -q "KL_gptp_tsu: a reset by rst_n must reset the observer's MAC side too" $(MDIR)/refused.log || \
	    { cat $(MDIR)/refused.log; echo "FAIL: $$r was not refused"; exit 1; }; done
	@for p in $(REFUSED); do \
	  ! $(VERILATOR) --lint-only -Wno-lint -G$$p $(firstword $(SRCS)) $(TSU) > $(MDIR)/refused.log 2>&1 && \
	    grep -q "KL_gptp_tsu: .*$${p%%=*}" $(MDIR)/refused.log || \
	    { cat $(MDIR)/refused.log; echo "FAIL: $$p was not refused"; exit 1; }; done
	@echo "refused as they should be: a reset of one of the two alone, a reset without the MAC side's, $(REFUSED)"

# A planted copy of the module (mutants.py) under the harness and the runtime that the golden build compiled into
# SHARED. Only the module differs, so only the model is compiled; its header must be the same file.
run-planted:
	$(VERILATOR) $(filter-out --exe --build,$(VFLAGS)) --top-module tb_gptp_tsu --Mdir $(MDIR) $(SRCS)
	cmp $(SHARED)/Vtb_gptp_tsu.h $(MDIR)/Vtb_gptp_tsu.h
	$(MAKE) -C $(MDIR) -f Vtb_gptp_tsu.mk Vtb_gptp_tsu__ALL.a
	$(CXX) -o $(MDIR)/Vtb_gptp_tsu $(addprefix $(SHARED)/,sim_main.o verilated.o verilated_threads.o) \
	  $(MDIR)/Vtb_gptp_tsu__ALL.a -pthread -latomic
	$(abspath $(MDIR))/Vtb_gptp_tsu

mutants:
	python3 mutants.py --jobs $(MUTANT_JOBS)

clean:
	rm -rf obj_dir
