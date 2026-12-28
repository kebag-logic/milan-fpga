# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
#
# KL_map_query module harness: the GET_AUDIO_MAP answer face of
# milan_datapath, at its own ports against a reference model.
#   make              - build and run every leg, then every planted mutant
#   make run          - the default leg alone
#   make run-arty4x4  - 4 input ports of 4 clusters on one page each, 4
#                       output ports, all static: the Arty 4x4 shape
#   make run-ax1x1    - 1 input port of 8 clusters, 1 output port of 17: the
#                       AX7101 1x1 TDM8 shape
#   make run-pages    - 3 ports each way of unequal size, the middle one
#                       static, input ports of 2 or 3 pages. No shipped shape
#                       has it; it is the one where a page, a port's own
#                       geometry and a static port each show.
#   make mutants      - the planted mutants alone (mutants.py), MUTANT_JOBS
#                       of them built and run at once (4 by default)
#   make clean        - remove build artifacts
#
# The default leg is the AX7101 8x8 shape: 8 input ports of 1 cluster, a
# page of 1, 8 output ports of 9 clusters, 64 capture keys. The module's
# parameters have no default, so the wrapper (tb_map_query.sv) names every
# one. KEYS_N is the input ports' clusters together, which the harness checks
# at compile time. No -Wno-*: warnings are fatal but the two lint_waivers.vlt
# names, which the moved text carries. LINT_FLAGS is for mutants.py alone: a
# planted defect often leaves a signal unread, and that warning must not stop
# its build.

VERILATOR ?= verilator
VERILATOR_JOBS ?= 0
RTL_DIR    = ../../../hdl
TOP        = tb_map_query

# MAPQ_SRC and MDIR are overridable so mutants.py builds a mutated copy of the
# module through this exact recipe, into its own directory.
MAPQ_SRC   ?= $(RTL_DIR)/milan/query/KL_map_query.sv
MDIR       ?= obj_dir
LINT_FLAGS ?=
MUTANT_JOBS ?= 4
STREAMS_N   ?= 8
PAGE_N      ?= 1
KEYS_N      ?= 8
IN_PORTS_N  ?= 8
IN_CL_N     ?= 1
IN_STEP_N   ?= 0
IN_MASK_N   ?= 255
OUT_PORTS_N ?= 8
OUT_CL_N    ?= 9
OUT_STEP_N  ?= 0
OUT_MASK_N  ?= 255

OUT_KEYS_N = $(shell echo $$(( $(STREAMS_N) * 8 )))
SHAPE_G = -GAMAP_IN_PORTS_C=$(IN_PORTS_N) -GAMAP_IN_KEYS_C=$(KEYS_N) \
          -GAMAP_OUT_PORTS_C=$(OUT_PORTS_N) -GAMAP_OUT_KEYS_C=$(OUT_KEYS_N) \
          -GADP_DMAP_IN_PAGE_C=$(PAGE_N) -GIN_MASK_P=$(IN_MASK_N) \
          -GOUT_MASK_P=$(OUT_MASK_N) \
          -GIN_CL_P=$(IN_CL_N) -GIN_STEP_P=$(IN_STEP_N) \
          -GOUT_CL_P=$(OUT_CL_N) -GOUT_STEP_P=$(OUT_STEP_N)
SHAPE_D = -DN_STREAMS=$(STREAMS_N) -DPAGE_LEN=$(PAGE_N) -DMAP_KEYS=$(KEYS_N) \
          -DIN_PORTS=$(IN_PORTS_N) -DIN_CLUSTERS=$(IN_CL_N) -DIN_STEP=$(IN_STEP_N) \
          -DIN_MASK=$(IN_MASK_N) -DOUT_PORTS=$(OUT_PORTS_N) \
          -DOUT_CLUSTERS=$(OUT_CL_N) -DOUT_STEP=$(OUT_STEP_N) -DOUT_MASK=$(OUT_MASK_N)

VFLAGS = --cc --exe --build -j $(VERILATOR_JOBS) \
         --top-module $(TOP) -Wall $(LINT_FLAGS) \
         -CFLAGS "-std=c++17 -O2 -Wall -Wextra $(SHAPE_D)"

CPP = sim_main.cpp

include ../../common/refusal.mk

.PHONY: all build run run-arty4x4 run-ax1x1 run-pages refusals refuse-page mutants clean
all: run run-arty4x4 run-ax1x1 run-pages refusals mutants

build:
	$(VERILATOR) $(VFLAGS) $(SHAPE_G) --Mdir $(MDIR) lint_waivers.vlt $(MAPQ_SRC) tb_map_query.sv $(CPP) \
	  -o Vmap_query_sim

run: build
	$(abspath $(MDIR))/Vmap_query_sim

run-arty4x4:
	$(MAKE) --no-print-directory run MDIR=obj_arty4x4 STREAMS_N=4 PAGE_N=4 KEYS_N=16 \
	  IN_PORTS_N=4 IN_CL_N=4 IN_MASK_N=15 OUT_PORTS_N=4 OUT_CL_N=4 OUT_MASK_N=0

run-ax1x1:
	$(MAKE) --no-print-directory run MDIR=obj_ax1x1 STREAMS_N=1 PAGE_N=8 KEYS_N=8 \
	  IN_PORTS_N=1 IN_CL_N=8 IN_MASK_N=1 OUT_PORTS_N=1 OUT_CL_N=17 OUT_MASK_N=1

run-pages:
	$(MAKE) --no-print-directory run MDIR=obj_pages STREAMS_N=2 PAGE_N=4 KEYS_N=24 \
	  IN_PORTS_N=3 IN_CL_N=11 IN_STEP_N=3 IN_MASK_N=5 OUT_PORTS_N=3 OUT_CL_N=5 OUT_STEP_N=3 OUT_MASK_N=5

# The shapes the guards refuse. One stream has 8 capture keys, which size the
# walk's cursors, and an input page of 9 clusters would wrap them. And 64 keys
# need 6 bits, of which the wrapper leaves one off.
refusals:
	$(MAKE) --no-print-directory refuse-page STREAMS_N=1 PAGE_N=9 KEYS_N=9
	$(call refuse,key-width,$(TOP),$(SHAPE_G) -GKEY_W_SHORT_P=1 lint_waivers.vlt $(MAPQ_SRC) tb_map_query.sv,AMAP_OUT_KEY_W_C=5 bits cannot name each of the 64 capture keys)
	@echo "== map_query elaboration refusals: checks: 2   failures: 0 =="

refuse-page:
	$(call refuse,page-walk,$(TOP),$(SHAPE_G) lint_waivers.vlt $(MAPQ_SRC) tb_map_query.sv,ADP_DMAP_IN_PAGE_C=9 is longer than AMAP_OUT_KEYS_C (8))

mutants:
	python3 mutants.py --jobs $(MUTANT_JOBS)

clean:
	rm -rf obj_dir obj_arty4x4 obj_ax1x1 obj_pages obj_refusals
