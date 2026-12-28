# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
#
# KL_ctr_change_arb module harness: the GET_COUNTERS change arbiter of
# milan_datapath, at its own ports against a reference model.
#   make             - build and run every leg, then every planted mutant
#   make run         - the default leg alone
#   make run-no-crf  - 1 STREAM_INPUT and 1 STREAM_OUTPUT, no CRF rows: 4
#                      sources. No shipped shape has it; it is the smallest.
#   make run-crf1x1  - 2 and 2, the AX7101 1x1 shape with its CRF rows: 6 sources
#   make run-arty    - 2 and 1, the Arty shape (a CRF input, no CRF output):
#                      the two counts differ, so a mix-up of them shows
#   make run-pow2    - 3 and 3: 8 sources, a power of two, so the pointer
#                      takes every value of its 3 bits
#   make mutants     - the planted mutants alone (mutants.py)
#   make clean       - remove build artifacts
#
# The default leg is the 8x8 shape with its CRF rows: 9 STREAM_INPUT and 9
# STREAM_OUTPUT rows, 20 sources. The module's six parameters have no
# default, so every build names all six; the descriptor types are those of
# IEEE 1722.1-2021 Table 7-4. No -Wno-*: warnings are fatal.

VERILATOR ?= verilator
VERILATOR_JOBS ?= 0
RTL_DIR    = ../../../hdl
TOP        = KL_ctr_change_arb

# ARB_SRC and MDIR are overridable so mutants.py builds a mutated copy of the
# module through this exact recipe, into its own directory.
ARB_SRC ?= $(RTL_DIR)/milan/query/KL_ctr_change_arb.sv
MDIR    ?= obj_dir
SIN_N   ?= 9
SRC_N   ?= 9

SHAPE_G = -GPP_CTR_SIN_N_C=$(SIN_N) -GACMP_SRC_C=$(SRC_N) \
          -GDESC_STREAM_INPUT_C="16'h0005" -GDESC_STREAM_OUTPUT_C="16'h0006" \
          -GDESC_AVB_INTERFACE_C="16'h0009" -GDESC_CLOCK_DOMAIN_C="16'h0024"

VFLAGS = --cc --exe --build -j $(VERILATOR_JOBS) \
         --top-module $(TOP) -Wall \
         -CFLAGS "-std=c++17 -O2 -Wall -Wextra -DSIN_N=$(SIN_N) -DSRC_N=$(SRC_N)"

CPP = sim_main.cpp

.PHONY: all build run run-no-crf run-crf1x1 run-arty run-pow2 mutants clean
all: run run-no-crf run-crf1x1 run-arty run-pow2 mutants

build:
	$(VERILATOR) $(VFLAGS) $(SHAPE_G) --Mdir $(MDIR) $(ARB_SRC) $(CPP) -o Vctr_change_arb_sim

run: build
	$(abspath $(MDIR))/Vctr_change_arb_sim

run-no-crf:
	$(MAKE) --no-print-directory run MDIR=obj_no_crf SIN_N=1 SRC_N=1

run-crf1x1:
	$(MAKE) --no-print-directory run MDIR=obj_crf1x1 SIN_N=2 SRC_N=2

run-arty:
	$(MAKE) --no-print-directory run MDIR=obj_arty SIN_N=2 SRC_N=1

run-pow2:
	$(MAKE) --no-print-directory run MDIR=obj_pow2 SIN_N=3 SRC_N=3

mutants:
	python3 mutants.py

clean:
	rm -rf obj_dir obj_no_crf obj_crf1x1 obj_arty obj_pow2
