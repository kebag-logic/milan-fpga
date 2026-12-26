# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
#
# KL_counter_query module harness: the GET_COUNTERS answer face of
# milan_datapath, at its own ports against a reference model.
#   make              - build and run every leg, then every planted mutant
#   make run          - the default leg alone
#   make run-arty4x4  - 4 AAF inputs with a CRF input, 5 outputs: the Arty
#                       4x4 shape
#   make run-arty     - 1 AAF input with a CRF input, 1 output: the Arty
#                       shape, with more inputs than outputs
#   make run-ax1x1    - 1 AAF input with a CRF input, 2 outputs: the AX7101
#                       1x1 shape
#   make run-no-crf   - 2 AAF inputs, no CRF input, 2 outputs. No shipped
#                       shape has it; it is the one where the CRF row is absent.
#   make refusals     - the shapes the elaboration guards must refuse
#   make mutants      - the planted mutants alone (mutants.py)
#   make clean        - remove build artifacts
#
# The default leg is the 8x8 shape: 8 AAF inputs, the CRF input at index 8,
# 9 outputs. The module's four parameters have no default, so every build
# names all four; CRF_N is the CRF input's index, which the builder sets to
# N_STREAMS when the shape has one and to 0 when it has none. No -Wno-*:
# warnings are fatal. LINT_FLAGS is for mutants.py alone: a planted defect
# often leaves a signal unread, and that warning must not stop its build.

VERILATOR ?= verilator
VERILATOR_JOBS ?= 0
RTL_DIR    = ../../../hdl
TOP        = KL_counter_query

# CTRQ_SRC and MDIR are overridable so mutants.py builds a mutated copy of the
# module through this exact recipe, into its own directory.
CTRQ_SRC ?= $(RTL_DIR)/milan/query/KL_counter_query.sv
PKG_SRC   = $(RTL_DIR)/milan/query/KL_query_pkg.sv
MDIR     ?= obj_dir
LINT_FLAGS ?=
STREAMS_N ?= 8
SINKS_N   ?= 9
CRF_N     ?= 8
SRC_N     ?= 9

SHAPE_G = -GN_STREAMS=$(STREAMS_N) -GACMP_SINKS_C=$(SINKS_N) \
          -GCRF_SNK_IDX_C=$(CRF_N) -GACMP_SRC_C=$(SRC_N)
SHAPE_D = -DN_STREAMS=$(STREAMS_N) -DACMP_SINKS=$(SINKS_N) \
          -DCRF_SNK_IDX=$(CRF_N) -DACMP_SRC=$(SRC_N)

VFLAGS = --cc --exe --build -j $(VERILATOR_JOBS) \
         --top-module $(TOP) -Wall $(LINT_FLAGS) \
         -CFLAGS "-std=c++17 -O2 -Wall -Wextra $(SHAPE_D)"

CPP = sim_main.cpp

include ../../common/refusal.mk

.PHONY: all build run run-arty4x4 run-arty run-ax1x1 run-no-crf refusals mutants clean
all: run run-arty4x4 run-arty run-ax1x1 run-no-crf refusals mutants

build:
	$(VERILATOR) $(VFLAGS) $(SHAPE_G) --Mdir $(MDIR) $(PKG_SRC) $(CTRQ_SRC) $(CPP) -o Vcounter_query_sim

run: build
	$(abspath $(MDIR))/Vcounter_query_sim

run-arty4x4:
	$(MAKE) --no-print-directory run MDIR=obj_arty4x4 STREAMS_N=4 SINKS_N=5 CRF_N=4 SRC_N=5

run-arty:
	$(MAKE) --no-print-directory run MDIR=obj_arty STREAMS_N=1 SINKS_N=2 CRF_N=1 SRC_N=1

run-ax1x1:
	$(MAKE) --no-print-directory run MDIR=obj_ax1x1 STREAMS_N=1 SINKS_N=2 CRF_N=1 SRC_N=2

run-no-crf:
	$(MAKE) --no-print-directory run MDIR=obj_no_crf STREAMS_N=2 SINKS_N=2 CRF_N=0 SRC_N=2

# The two shapes the guards refuse. Each breaks one relation and keeps the
# other: 2 AAF inputs and a CRF input beside 4 talkers, which make N_STREAMS
# 4; and a CRF input whose index is not the row after the AAF inputs.
refusals: STREAMS_N = 4
refusals: SRC_N = 5
refusals:
	$(call refuse,sink-rows,$(TOP),-GN_STREAMS=$(STREAMS_N) -GACMP_SRC_C=$(SRC_N) -GACMP_SINKS_C=3 -GCRF_SNK_IDX_C=0 $(PKG_SRC) $(CTRQ_SRC),ACMP_SINKS_C=3 is neither N_STREAMS (4) nor N_STREAMS+1)
	$(call refuse,crf-index,$(TOP),-GN_STREAMS=$(STREAMS_N) -GACMP_SRC_C=$(SRC_N) -GACMP_SINKS_C=5 -GCRF_SNK_IDX_C=0 $(PKG_SRC) $(CTRQ_SRC),CRF_SNK_IDX_C=0 is not the CRF input's row)
	@echo "== counter_query elaboration refusals: checks: 2   failures: 0 =="

mutants:
	python3 mutants.py

clean:
	rm -rf obj_dir obj_arty4x4 obj_arty obj_ax1x1 obj_no_crf obj_refusals
