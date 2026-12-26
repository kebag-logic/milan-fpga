# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
#
# KL_map_records module harness: the saved channel maps of milan_datapath,
# written and restored, at the module's own ports against a reference.
#   make              - build and run every leg, the refused shapes, then
#                       every planted mutant
#   make run          - the default leg alone
#   make run-arty4x4  - 4 input ports of 4 clusters, 4 output ports, all
#                       static: the Arty 4x4 shape, which saves inputs alone
#   make run-ax1x1    - 1 input port of 8 clusters, 1 output port of 17: the
#                       AX7101 1x1 TDM8 shape, where an owner needs no bits
#   make run-uneven   - 3 ports each way of unequal size, the middle one
#                       static, 2 streams. No shipped shape has it; it is the
#                       one where a port's own geometry and a static port show.
#   make refusals     - the shapes the module's guard must refuse
#   make mutants      - the planted mutants alone (mutants.py), MUTANT_JOBS
#                       of them built and run at once (4 by default)
#   make clean        - remove build artifacts
#
# The default leg is the AX7101 8x8 shape. KEYS_N is the input ports'
# clusters together, which the harness checks at compile time. No -Wno-*:
# warnings are fatal but the two lint_waivers.vlt names, which the moved text
# carries.

VERILATOR ?= verilator
VERILATOR_JOBS ?= 0
RTL_DIR    = ../../../hdl
TOP        = tb_map_records

# MAPR_SRC and MDIR are overridable so mutants.py builds a mutated copy of the
# module at the same shape, into its own directory.
MAPR_SRC   ?= $(RTL_DIR)/milan/map/KL_map_records.sv
MDIR       ?= obj_dir
MUTANT_JOBS ?= 4
STREAMS_N   ?= 8
SOURCES_N   ?= 9
KEYS_N      ?= 8
IN_PORTS_N  ?= 8
IN_CL_N     ?= 1
IN_STEP_N   ?= 0
IN_MASK_N   ?= 255
OUT_PORTS_N ?= 8
OUT_CL_N    ?= 9
OUT_STEP_N  ?= 0
OUT_MASK_N  ?= 255

SHAPE_G = -GN_STREAMS=$(STREAMS_N) -GADP_TALKER_SRC_C=$(SOURCES_N) \
          -GAMR_NI_C=$(IN_PORTS_N) -GAMR_NO_C=$(OUT_PORTS_N) -GAMAP_IN_KEYS_C=$(KEYS_N) \
          -GIN_MASK_P=$(IN_MASK_N) -GOUT_MASK_P=$(OUT_MASK_N) \
          -GIN_CL_P=$(IN_CL_N) -GIN_STEP_P=$(IN_STEP_N) \
          -GOUT_CL_P=$(OUT_CL_N) -GOUT_STEP_P=$(OUT_STEP_N)
SHAPE_D = -DSTREAMS=$(STREAMS_N) -DTALKER_SOURCES=$(SOURCES_N) -DMAP_KEYS=$(KEYS_N) \
          -DIN_PORTS=$(IN_PORTS_N) -DIN_CLUSTERS=$(IN_CL_N) -DIN_STEP=$(IN_STEP_N) \
          -DIN_MASK=$(IN_MASK_N) -DOUT_PORTS=$(OUT_PORTS_N) \
          -DOUT_CLUSTERS=$(OUT_CL_N) -DOUT_STEP=$(OUT_STEP_N) -DOUT_MASK=$(OUT_MASK_N)

VFLAGS = --cc --exe --build -j $(VERILATOR_JOBS) \
         --top-module $(TOP) -Wall \
         -CFLAGS "-std=c++17 -O2 -Wall -Wextra $(SHAPE_D)"

CPP     = sim_main.cpp
HEADERS = shape.hpp record_codec.hpp models.hpp world.hpp

include ../../common/refusal.mk

GUARD = a channel-map set this shape allows would not fit its record

.PHONY: all build run run-arty4x4 run-ax1x1 run-uneven run-planted refusals mutants clean
all: run run-arty4x4 run-ax1x1 run-uneven refusals mutants

build: $(HEADERS)
	$(VERILATOR) $(VFLAGS) $(SHAPE_G) --Mdir $(MDIR) lint_waivers.vlt $(MAPR_SRC) tb_map_records.sv $(CPP) \
	  -o Vmap_records_sim

run: build
	$(abspath $(MDIR))/Vmap_records_sim

# A planted copy of the module (mutants.py) under the harness and the runtime
# that a finished build of the same leg compiled into SHARED. Only the module
# differs, so only the module is compiled. The model's header must then be the
# same file: it is all the harness knows of the module. -Wno-fatal: a planted
# defect often leaves a signal unread, and that warning must not stop its build.
run-planted:
	$(VERILATOR) --cc --top-module $(TOP) -Wall -Wno-fatal $(SHAPE_G) --Mdir $(MDIR) \
	  lint_waivers.vlt $(MAPR_SRC) tb_map_records.sv
	cmp $(SHARED)/V$(TOP).h $(MDIR)/V$(TOP).h
	$(MAKE) -C $(MDIR) -f V$(TOP).mk V$(TOP)__ALL.a
	$(CXX) -o $(MDIR)/Vmap_records_sim $(addprefix $(SHARED)/,sim_main.o verilated.o verilated_threads.o) \
	  $(MDIR)/V$(TOP)__ALL.a -pthread -latomic
	$(abspath $(MDIR))/Vmap_records_sim

run-arty4x4:
	$(MAKE) --no-print-directory run MDIR=obj_arty4x4 STREAMS_N=4 SOURCES_N=5 KEYS_N=16 \
	  IN_PORTS_N=4 IN_CL_N=4 IN_MASK_N=15 OUT_PORTS_N=4 OUT_CL_N=4 OUT_MASK_N=0

run-ax1x1:
	$(MAKE) --no-print-directory run MDIR=obj_ax1x1 STREAMS_N=1 SOURCES_N=2 KEYS_N=8 \
	  IN_PORTS_N=1 IN_CL_N=8 IN_MASK_N=1 OUT_PORTS_N=1 OUT_CL_N=17 OUT_MASK_N=1

run-uneven:
	$(MAKE) --no-print-directory run MDIR=obj_uneven STREAMS_N=2 SOURCES_N=2 KEYS_N=24 \
	  IN_PORTS_N=3 IN_CL_N=11 IN_STEP_N=3 IN_MASK_N=5 OUT_PORTS_N=3 OUT_CL_N=5 OUT_STEP_N=7 OUT_MASK_N=5

# The shapes the guard refuses: more stream channels than the cursors count, a
# record too short for them, and each deadline past its millisecond counter.
refusals:
	$(call refuse,stream-channels,$(TOP),-GN_STREAMS=16 -GADP_TALKER_SRC_C=16 $(MAPR_SRC) tb_map_records.sv,$(GUARD))
	$(call refuse,short-record,$(TOP),-GADP_TALKER_SRC_C=7 $(MAPR_SRC) tb_map_records.sv,$(GUARD))
	$(call refuse,restore-wait,$(TOP),-GAMR_RS_TMO_MS_P=2001 $(MAPR_SRC) tb_map_records.sv,$(GUARD))
	$(call refuse,restore-whole,$(TOP),-GAMR_RS_AGG_MS_P=2001 $(MAPR_SRC) tb_map_records.sv,$(GUARD))
	$(call refuse,write-wait,$(TOP),-GAMR_MEM_TMO_MS_P=2001 $(MAPR_SRC) tb_map_records.sv,$(GUARD))
	@echo "== map_records elaboration refusals: checks: 5   failures: 0 =="

mutants:
	python3 mutants.py --jobs $(MUTANT_JOBS)

clean:
	rm -rf obj_dir obj_arty4x4 obj_ax1x1 obj_uneven obj_refusals
