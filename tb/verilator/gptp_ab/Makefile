# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
#
# The fabric gPTP plane against modelled peers (#884).
#   make            build, and one short run against its limits
#   make check      the same with one short run of each kind, and one with the flood
#   make figures    the whole table; takes hours of CPU time
#   make list       the runs of the table
#   make mutants    planted defects that the short runs must catch, and forged records that the table must refuse
VERILATOR ?= verilator
VERILATOR_JOBS ?= 0
JOBS     ?= 2
PHASES   ?= 1
RTL_DIR  = ../../../hdl
GPTP_DIR ?= ../../../gptp-processor
AXIS_DIR ?= ../../../third_party/verilog-axis/rtl
UCODE_GEN = $(GPTP_DIR)/hdl/ucode/gen_gptp_ucode.py
CLK_HZ   = 50000000
TOP      = tb_gptp_ab
SIM      = obj_dir/V$(TOP)_sim
VFLAGS = --cc --exe --build -j $(VERILATOR_JOBS) -O3 --x-assign fast --x-initial fast \
         --top-module $(TOP) \
         -Wall -Wno-fatal -Wno-DECLFILENAME -Wno-UNUSEDSIGNAL \
         -Wno-WIDTHEXPAND -Wno-WIDTHTRUNC -Wno-UNUSEDPARAM \
         -Wno-TIMESCALEMOD -Wno-GENUNNAMED -Wno-PROCASSINIT -Wno-SELRANGE \
         -Wno-PINCONNECTEMPTY \
         -GUCODE_HEX_P='"gptp_ucode.hex"' -GCLK_HZ_P=$(CLK_HZ) \
         -CFLAGS "-std=c++17 -O2 -I$(CURDIR) -Wall -Wextra"
SRCS = tb_gptp_ab.sv \
       $(RTL_DIR)/ieee8021as/ptp_timestamp/ptp_csr_sync.sv \
       $(RTL_DIR)/ieee8021as/ptp_timestamp/timestamp_counter.sv \
       $(RTL_DIR)/ieee8021as/ptp_timestamp/KL_ptp_clock_validity.sv \
       $(RTL_DIR)/ieee8021as/gptp_plane/KL_gptp_txticket.sv \
       $(RTL_DIR)/ieee8021as/gptp_plane/KL_gptp_txret.sv \
       $(RTL_DIR)/ieee8021as/gptp_plane/KL_gptp_gmii_launch.sv \
       $(RTL_DIR)/ieee8021as/gptp_plane/KL_gptp_shadow.sv \
       $(RTL_DIR)/common/KL_link_guard.sv \
       $(RTL_DIR)/common/cdc_pulse.sv \
       $(RTL_DIR)/common/cdc_handshake.sv \
       $(AXIS_DIR)/axis_fifo.v \
       $(GPTP_DIR)/hdl/ucpu/gptp_ucpu_pkg.sv \
       $(GPTP_DIR)/hdl/ucpu/KL_gptp_ucpu.sv \
       $(GPTP_DIR)/hdl/wire/KL_gptp_rx_parser.sv \
       $(GPTP_DIR)/hdl/wire/KL_gptp_tx_slot.sv \
       $(GPTP_DIR)/hdl/common/KL_gptp_timer.sv \
       $(GPTP_DIR)/hdl/top/KL_gptp_engine.sv
CPP  = sim_main.cpp
HDRS = station.h judge.h plane.h bench.h peer.h

.PHONY: all short check figures list mutants print-inputs clean

all: short

short: $(SIM)
	python3 figures.py check --short

check: $(SIM)
	python3 figures.py check --jobs $(JOBS) --phases $(PHASES)

figures: $(SIM)
	python3 figures.py table --jobs $(JOBS)

list:
	@python3 figures.py list

mutants: check
	python3 mutants.py --jobs $(JOBS)

$(SIM): $(SRCS) $(CPP) $(HDRS) gptp_ucode.hex Makefile
	$(VERILATOR) $(VFLAGS) $(SRCS) $(CPP) -o V$(TOP)_sim

gptp_ucode.hex: $(UCODE_GEN)
	python3 $< --clk-hz $(CLK_HZ) -o $@

#: the tracked files that a build reads, for mutants.py's copies
print-inputs:
	@echo Makefile $(SRCS) $(CPP) $(HDRS) $(UCODE_GEN)

clean:
	rm -rf obj_dir gptp_ucode.hex
