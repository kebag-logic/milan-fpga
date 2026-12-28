# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
#
# Verilator verification of adp_tx_arbiter.sv (2-input AXIS packet arbiter,
# strict priority at frame boundaries, #1106). Pure RTL, no Xilinx tools needed.
#   make         - build and run the harnesses, then the mutation campaign
#   make run     - the harnesses only
#   make mutants - every planted defect must fail its named check (mutants.py)
#   make clean   - remove build artifacts
#
# The two builds rank opposite inputs first, so the strict-priority cases
# (strict_priority_cases.hpp) run at both values of HI_SRC_P. ONE variable
# per build feeds the RTL parameter AND the harness's ADP_TX_HI_SRC. The third,
# sim_trunk.cpp, grades the lower classes' bound on the last two merges of
# milan_datapath's trunk as it ranks them, behind the control lane's frame FIFO
# and gasket (trunk_wrap.sv), built once for each shipping image's MAC: the
# AX7101's at 1 Gb/s and the Arty's at 100 Mb/s, each with the figures its
# export states (gate_export.py), so the gate's timeout is that image's. The
# fourth, sim_fifo.cpp,
# grades that frame FIFO, KL_ctl_tx_fifo, alone, and fifo-depth its depth check.
# The fifth, sim_gate.cpp, runs the MAC's lower-frame gate (KL_mac_tx_gate.sv,
# #1118) alone: its count, its timer, which never opens it, its
# recovery inputs and its quarantine. The sixth, sim_torn.cpp, tears a gPTP frame as the link
# guard's reset starts, on the last two merges and the gate wired as
# milan_datapath wires them (torn_wrap.sv), against the fixed-rate crossing
# and the gmii_mii boundary (#1137).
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
FIFO_MDIR  ?= obj_fifo
FIFO_RTL   ?= $(RTL_DIR)/milan/KL_ctl_tx_fifo.sv
GATE_RTL   ?= $(RTL_DIR)/milan/KL_mac_tx_gate.sv
GATE_MDIR  ?= obj_gate
TORN_WRAP  ?= torn_wrap.sv
TORN_MDIR  ?= obj_torn

.PHONY: all run main main-build super super-build trunk trunk-build fifo fifo-build fifo-depth gate gate-build \
	torn torn-build mutants clean
all: run
	python3 mutants.py --after-run

run: main super trunk fifo fifo-depth gate torn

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

# each image's gate figures, or an error: no trunk is built without the
# export's flags. Each build is named by its image's MAC.
GATE_EXPORT = $(call GATE_CHECKED,$(shell python3 -B gate_export.py ../../../configs/$(1).yaml || echo EXPORT-REFUSED),$(1))
GATE_CHECKED = $(if $(filter EXPORT-REFUSED,$(1))$(if $(strip $(1)),,empty),$(error trunk: \
  gate_export.py $(2) refused or stated nothing; no trunk is built without the export's flags),$(1))

trunk: trunk-build
	@echo "======================================================================"
	./$(TRUNK_MDIR)_ax7101/Vadp_tx_trunk
	@echo "======================================================================"
	./$(TRUNK_MDIR)_arty/Vadp_tx_trunk

trunk-build:
	$(call TRUNK_BUILD,ax7101,endstation_ax7101_1x1_tdm8)
	$(call TRUNK_BUILD,arty,endstation_arty_current)

define TRUNK_BUILD
$(VERILATOR) $(VFLAGS_ALL) --top-module adp_tx_trunk $(call GATE_EXPORT,$(2)) -Mdir $(TRUNK_MDIR)_$(1) \
	    -CFLAGS "-std=c++17 -O2 -I$(CURDIR) -Wall -Wextra" \
	    $(ARB_RTL) $(RTL_DIR)/common/tx_ifg_gasket.sv $(FIFO_RTL) $(AXIS_DIR)/axis_fifo.v $(GATE_RTL) \
	    $(TRUNK_WRAP) sim_trunk.cpp -o Vadp_tx_trunk
endef

fifo: fifo-build
	@echo "======================================================================"
	./$(FIFO_MDIR)/Vadp_tx_fifo

fifo-build:
	$(VERILATOR) $(VFLAGS_ALL) --top-module KL_ctl_tx_fifo -Mdir $(FIFO_MDIR) \
	    -CFLAGS "-std=c++17 -O2 -I$(CURDIR) -Wall -Wextra" \
	    $(FIFO_RTL) $(AXIS_DIR)/axis_fifo.v sim_fifo.cpp -o Vadp_tx_fifo

# the depth refusal: 190 beats cannot hold a maximum control frame and its
# closing beat, so the module refuses to elaborate, by its own message; 191 can
FIFO_DEPTH_REFUSAL := 190 beats hold 1520 octets, short of a 1514-octet frame and its closing beat.
fifo-depth:
	@echo "======================================================================"
	out=$$($(VERILATOR) --lint-only -Wno-fatal -Werror-USERERROR --top-module KL_ctl_tx_fifo -GBEATS_P=190 \
	    $(FIFO_RTL) $(AXIS_DIR)/axis_fifo.v 2>&1); rc=$$?; printf '%s\n' "$$out"; \
	    test $$rc -ne 0 && printf '%s\n' "$$out" | grep -qF "$(FIFO_DEPTH_REFUSAL)"
	$(VERILATOR) --lint-only -Wno-fatal -Werror-USERERROR --top-module KL_ctl_tx_fifo -GBEATS_P=191 \
	    $(FIFO_RTL) $(AXIS_DIR)/axis_fifo.v
	@echo "fifo-depth: 190 beats refused, 191 accepted"

gate: gate-build
	@echo "======================================================================"
	./$(GATE_MDIR)/Vadp_tx_gate

gate-build:
	$(VERILATOR) $(VFLAGS_ALL) --top-module KL_mac_tx_gate -GTO_CYC_P=64 -GCNT_MAX_P=3 -Mdir $(GATE_MDIR) \
	    -CFLAGS "-std=c++17 -O2 -I$(CURDIR) -Wall -Wextra" \
	    $(GATE_RTL) sim_gate.cpp -o Vadp_tx_gate

torn: torn-build
	@echo "======================================================================"
	./$(TORN_MDIR)_fixed/Vadp_tx_torn
	@echo "======================================================================"
	./$(TORN_MDIR)_switch/Vadp_tx_torn

torn-build:
	$(call TORN_BUILD,fixed,0,)
	$(call TORN_BUILD,switch,1,-DTORN_SWITCH)

define TORN_BUILD
$(VERILATOR) $(VFLAGS_ALL) --top-module adp_tx_torn -GSWITCH_P=$(2) -Mdir $(TORN_MDIR)_$(1) \
	    -CFLAGS "-std=c++17 -O2 -I$(CURDIR) -Wall -Wextra $(3)" \
	    $(ARB_RTL) $(GATE_RTL) $(TORN_WRAP) sim_torn.cpp -o Vadp_tx_torn
endef

mutants:
	python3 mutants.py

clean:
	rm -rf obj_dir obj_super obj_trunk_* obj_fifo obj_gate obj_torn_*
