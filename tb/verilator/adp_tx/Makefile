# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
#
# Verilator verification of adp_tx_arbiter.sv (2-input AXIS packet arbiter,
# strict priority at frame boundaries, #1106). Pure RTL, no Xilinx tools needed.
#   make         - build and run the three harnesses, then the mutation campaign
#   make run     - the three harnesses only
#   make mutants - every planted defect must fail its named check (mutants.py)
#   make clean   - remove build artifacts
#
# The two builds rank opposite inputs first, so the strict-priority cases
# (strict_priority_cases.hpp) run at both values of HI_SRC_P. ONE variable
# per build feeds the RTL parameter AND the harness's ADP_TX_HI_SRC. The third,
# sim_trunk.cpp, grades the lower classes' bound on the last two merges of
# milan_datapath's trunk as it ranks them, behind the control lane's frame FIFO
# and gasket (trunk_wrap.sv), at 1 Gb/s and 100 Mb/s.
MAIN_HI  ?= 0
SUPER_HI ?= 1

VERILATOR ?= verilator
RTL_DIR    = ../../../hdl
AXIS_DIR   = ../../../third_party/verilog-axis/rtl
TOP        = adp_tx_arbiter

VFLAGS_ALL = --cc --exe --build -j 0 \
         -Wall -Wno-fatal -Wno-DECLFILENAME -Wno-UNUSEDSIGNAL -Wno-WIDTHEXPAND \
         -Wno-WIDTHTRUNC -Wno-UNUSEDPARAM
VFLAGS = $(VFLAGS_ALL) --top-module $(TOP)

# overridable so mutants.py can build a planted copy into its own directories
ARB_RTL    ?= $(RTL_DIR)/ieee17221/adp/adp_tx_arbiter.sv
MAIN_MDIR  ?= obj_dir
SUPER_MDIR ?= obj_super
TRUNK_MDIR ?= obj_trunk
TRUNK_WRAP ?= trunk_wrap.sv

.PHONY: all run main main-build super super-build trunk trunk-build mutants clean
all: run mutants

run: main super trunk

main: main-build
	@echo "======================================================================"
	./$(MAIN_MDIR)/Vadp_tx_sim

main-build:
	$(VERILATOR) $(VFLAGS) -GHI_SRC_P=$(MAIN_HI) -Mdir $(MAIN_MDIR) \
	    -CFLAGS "-std=c++17 -O2 -I$(CURDIR) -DADP_TX_HI_SRC=$(MAIN_HI) -Wall -Wextra" \
	    $(ARB_RTL) sim_main.cpp -o Vadp_tx_sim

super: super-build
	@echo "======================================================================"
	./$(SUPER_MDIR)/Vadp_tx_super

super-build:
	$(VERILATOR) $(VFLAGS) -GTO_LOG2_P=7 -GHI_SRC_P=$(SUPER_HI) -Mdir $(SUPER_MDIR) \
	    -CFLAGS "-std=c++17 -O2 -I$(CURDIR) -DADP_TX_HI_SRC=$(SUPER_HI) -Wall -Wextra" \
	    $(ARB_RTL) sim_super.cpp -o Vadp_tx_super

trunk: trunk-build
	@echo "======================================================================"
	./$(TRUNK_MDIR)/Vadp_tx_trunk

trunk-build:
	$(VERILATOR) $(VFLAGS_ALL) --top-module adp_tx_trunk -Mdir $(TRUNK_MDIR) \
	    -CFLAGS "-std=c++17 -O2 -I$(CURDIR) -Wall -Wextra" \
	    $(ARB_RTL) $(RTL_DIR)/common/tx_ifg_gasket.sv $(AXIS_DIR)/axis_fifo.v $(TRUNK_WRAP) \
	    sim_trunk.cpp -o Vadp_tx_trunk

mutants:
	python3 mutants.py

clean:
	rm -rf obj_dir obj_super obj_trunk
