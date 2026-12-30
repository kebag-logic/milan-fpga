# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
#
# THE SHIPPING TDM8 MASTER RENDER LANE (issue #447), from a dynamic
# AUDIO_MAP command to the decoded serial pins, on the elaborated
# milan_datapath. Two elaborations: the shipping AX7101 1x1 TDM8 shape, and a
# generated TWO-STREAM shape where the epoch's stream-qualified bind-fall mask
# and the nonphysical in-range cluster key are observable at all.
#
#   make          - build and run both legs, then the leg's own defect arms
#   make tdm8render        - the shipping-shape leg alone
#   make tdm8render-multi  - the two-stream leg alone
#   make ship8    - #584's 8x8/1if leg alone: the generated 8x8 shape at the
#                   shipping render parameters, eight listeners, TDM32 pins
#   make ship8-mutants
#                 - its planted faults at the projection, the adapter and the
#                   bus binding, each one elaboration; explicit, like the
#                   campaign below
#   make tdm8render-mutants
#                 - THE FULL MUTATION CAMPAIGN. Explicit, not part of the
#                   default target: it rebuilds the elaborated leg once per
#                   mutant and costs tens of minutes, which does not fit a PR
#                   shard's per-suite wall clock. #367/PR #385 settled the
#                   rule - nothing is shortened and no check is dropped, the
#                   long campaign becomes an opt-in target - and
#                   docs/testing/TESTING.md records who runs it.
#   make tdm8render-pullin
#                 - #647's PULL-IN CAMPAIGN, explicit for the same reason: a
#                   running stream through T14's serial-clock hold at every
#                   [LAW] feed phase, plus the standing phase after the full
#                   serial/CRF/LAW history (--with-pullin). Graded after one
#                   queue depth, every event at the frame nearest its
#                   presentation time (#632), PULLIN_JOBS legs at a time.
#   make clean    - remove build artifacts
#
# WHY THIS IS ITS OWN SUITE DIRECTORY. These legs lived in tb/verilator/
# milan_dp, whose default target already carries the whole integration bank
# and measured 1037.7 s uncontended on a 16-CPU set - a 1.73x headroom under
# scripts/run_all_suites.sh's 1800 s per-suite guard, against a hosted
# slowdown that docs/testing/TESTING.md measures at up to 1.58x. The two legs
# added 108.7 s to that target, measured, which takes the headroom to 1.57x
# and puts the suite over the hosted bar at the measured factor. Splitting
# them out is the milan_dp_gptp move of #367: every check stays, nothing is
# shortened, and the sweep discovers and shards this directory on its own with
# the default 1800 s budget.
#
# DEFAULT WALL CLOCK (#645, 2026-10-09): measured at 8e4b1e53 on the
# hosted ubuntu-latest runner, run 37892515345, shard 0/5 job 113696564335.
# Sequential make -C, successive verdict timestamps including build time:
# 1218.7 s PASS, leaving 221.3 s to 1440 s and 581.3 s to the 1800 s guard.
# Cold replica: env -u MAKEFLAGS taskset -c 36-39 make -C
# tb/verilator/milan_dp_render; serial outer make, 793.308 s. Historical
# ratio: 1093.9 / 826.7 rounded up to 1.324, from 1e79ebdc (run 37882435947,
# job 113665137864). The 1050.3 s projection underestimated the measured
# hosted 1218.7 s; projected margins were 389.7 s to 1440 s and 749.7 s
# to 1800 s. Unchanged render code took 1093.9 s in that previous hosted run,
# making the later window about 11% longer. TESTING.md links all receipts.
# Later heads still require
# hosted acceptance. Both legs, all eighteen [LAW] phases and the five
# leg-side controls remain in the default.
# The long [PULLIN] history and eighteen boot phases run in the explicit
# tdm8render-pullin campaign owned by the manager merge bank (TESTING.md).

VERILATOR ?= verilator
VERILATOR_JOBS ?= 0
RTL_DIR    = ../../../hdl
PP_DIR     = ../../../protocol-processor/hdl
CFG_DIR    = ../../../configs/generated
DP         = ../milan_dp

# ONE SOURCE LIST AND ONE FLAG SET, BOTH TAKEN FROM THE SUITE THAT OWNS THEM.
# tb/verilator/milan_dp exports the datapath source list (`print-srcs`, which
# tb/verilator/pp_shadow already consumes) and the elaboration flag set
# (`print-dp-vflags`). Copying either here would be a second hand-maintained
# statement of how this datapath is built, and the whole point of this leg is
# that it elaborates the SAME gateware the shipping shape's other legs do. The
# relative paths inside both are relative to a tb/verilator/<suite>/
# directory, which this is.
#
# TDMRM_SRC, DP_SRC, CMAPS_SRC and PAIRFIFO_SRC are passed through EXPLICITLY rather than left to
# MAKEFLAGS: tdm8_render_mutants.py overrides them on the command line to
# elaborate a mutated copy through this same recipe, and a mutant that
# silently fell back to the tracked source would be a control that controls
# nothing.
TDMRM_SRC ?= $(RTL_DIR)/ieee1722/aaf/KL_tdm_render_master.sv
DP_SRC    ?= $(RTL_DIR)/milan/milan_datapath.sv
CMAPS_SRC ?= $(RTL_DIR)/milan/map/KL_chan_maps.sv
PAIRFIFO_SRC ?= $(RTL_DIR)/common/cdc_pair_fifo.sv
SRCS := $(shell MAKEFLAGS= $(MAKE) -s --no-print-directory -C $(DP) print-srcs \
                TDMRM_SRC='$(TDMRM_SRC)' DP_SRC='$(DP_SRC)' \
                CMAPS_SRC='$(CMAPS_SRC)' PAIRFIFO_SRC='$(PAIRFIFO_SRC)')
ifneq ($(.SHELLSTATUS),0)
$(error $(DP) print-srcs failed; the datapath source list could not be derived)
endif
DP_VFLAGS := $(shell MAKEFLAGS= $(MAKE) -s --no-print-directory -C $(DP) print-dp-vflags)
ifneq ($(.SHELLSTATUS),0)
$(error $(DP) print-dp-vflags failed; the elaboration flag set could not be derived)
endif

# THE SHAPE THE AX7101 ACTUALLY FLASHES, named rather than inherited: an
# unnamed shape falls through to whichever config last ran --write-rtl (the
# milan_dp banner explains the cost at length).
SHAPE_AX1x1 = +incdir+$(CFG_DIR)/endstation_ax7101_1x1_tdm8
SHAPE_AX1_F = $(CFG_DIR)/endstation_ax7101_1x1_tdm8/gen/adp_shape_defaults.svh
GEN_CSR     = $(RTL_DIR)/common/csr/gen/lwsrp_csr_defaults.svh

# the shipping argv's own numbers (sw/litex/build.sh cfg_ax7101), and the
# render width that turns the parked lane into a live one - the shipping
# config's audio_interface.physical_channels.render.
AX_CHANS  = 8
AX_SLOTS  = 8
AX_I2SPB  = 0
AX_RENDER = 8

TDM8R_MDIR  ?= obj_tdm8r
TDM8R_SHAPE ?= $(SHAPE_AX1x1)
define TDM8R_BUILD
$(VERILATOR) $(TDM8R_SHAPE) $(DP_VFLAGS) --Mdir $(TDM8R_MDIR) \
  -GN_STREAMS=1 -GTALKER_WIRE_CHANS_P=$(AX_CHANS) \
  -GAUDIO_IF_SLOTS_P=$(AX_SLOTS) -GAUDIO_IF_MASTER_P=1 \
  -GAUDIO_IF_RENDER_SLOTS_P=$(AX_RENDER) \
  -GLOOPBACK_P=1 -GI2SPB_P=$(AX_I2SPB) -GLPF_P=0 \
  $(SRCS) sim_tdm8_render.cpp -o Vmilan_dp_tdm8r
endef

# THE SAME RENDER LANE ON A MULTI-STREAM SHAPE. gen_tdm8r_multi_shape.py
# writes a second end-station config (a second listener, the wire-truth
# cluster policy) and the REAL builder derives the shape header and the served
# entity image from it, exactly as for the shipping one. Same leg source, its
# multi-stream phase selected by -DTDM8R_MULTI_TB.
TDM8RM_GEN   = obj_tdm8rm_aem/endstation_tdm8r_multi
TDM8RM_MDIR  ?= obj_tdm8rm
TDM8RM_SHAPE ?= +incdir+$(TDM8RM_GEN)
define TDM8RM_BUILD
$(VERILATOR) $(TDM8RM_SHAPE) $(DP_VFLAGS) --Mdir $(TDM8RM_MDIR) \
  -GN_STREAMS=2 -GTALKER_WIRE_CHANS_P=$(AX_CHANS) \
  -GAUDIO_IF_SLOTS_P=$(AX_SLOTS) -GAUDIO_IF_MASTER_P=1 \
  -GAUDIO_IF_RENDER_SLOTS_P=$(AX_RENDER) \
  -GLOOPBACK_P=1 -GI2SPB_P=$(AX_I2SPB) -GLPF_P=0 \
  -CFLAGS "-DTDM8R_MULTI_TB=1 -Wall -Wextra" \
  $(SRCS) sim_tdm8_render.cpp -o Vmilan_dp_tdm8rm
endef

# #584: THE 8x8/1if RENDER LANE AS IT SHIPS. configs/endstation_ax7101_8x8.yaml
# backs STREAM_PORT_INPUT 0's one cluster with the first TDM render channel,
# slot 0 of a 32-slot master bus, and leaves ports 1-7 unrouted. The REAL
# builder writes that config's entity image and its soc_params.json, and
# ship8_params.py turns the argv there into the render-path -G flags and the
# geometry header sim_ship8_render.cpp asserts against, so no shipping number
# is restated here. The shape header is the tracked one, refused when the
# builder's differs. SHIP8_SHAPE, SHIP8_MDIR, DP_SRC and TDMRM_SRC are
# overridden by ship8_mutants.py, like the campaign's.
SHIP8_CFG     = ../../../configs/endstation_ax7101_8x8.yaml
SHIP8_GEN     = obj_ship8_aem/endstation_ax7101_8x8
SHIP8_MDIR   ?= obj_ship8
SHIP8_SHAPE  ?= +incdir+$(CFG_DIR)/endstation_ax7101_8x8
SHIP8_SHAPE_F = $(CFG_DIR)/endstation_ax7101_8x8/gen/adp_shape_defaults.svh
define SHIP8_BUILD
$(VERILATOR) $(SHIP8_SHAPE) $(DP_VFLAGS) --Mdir $(SHIP8_MDIR) \
  $$(cat $(SHIP8_GEN)/ship8.gflags) \
  -CFLAGS "-I$(CURDIR)/$(SHIP8_GEN) -Wall -Wextra" \
  $(SRCS) sim_ship8_render.cpp -o Vmilan_dp_ship8
endef

.PHONY: all run tdm8render tdm8render-build tdm8render-multi \
        tdm8render-multi-build tdm8render-mutants tdm8render-pullin \
        ship8 ship8-build ship8-mutants clean
.DEFAULT_GOAL := all
all: run

# The ACMP listener transition ROM and the AECP uCPU microcode are GENERATED,
# and the processor $$readmemh's them by the relative names below - so they
# must exist in the RUN directory, not just the build one.
ltn_rom.hex: $(PP_DIR)/acmp/rom/gen_ltn_rom.py
	python3 $< -o $@

ucode.hex: $(PP_DIR)/aecp/ucode/gen_ucode.py
	python3 $< -o $@

# ...and the entity image the leg's AECP face serves. The AECP uCPU validates
# this image before it enables the entity, so the leg cannot answer a map
# command without it. Built by the SAME two tools sw/litex loads at
# PP_DESC_BASE_P, from the tracked shipping config, so the map face under test
# is the one a board would serve. It sits in the RUN directory, shared by the
# clean leg and every mutant run.
tdm8r_aemi.bin: ../../../configs/endstation_ax7101_1x1_tdm8.yaml \
                ../../../sw/builder/endstation_builder.py \
                ../../../avdecc/gen_aemi_image.py
	python3 ../../../sw/builder/endstation_builder.py ../../../configs/endstation_ax7101_1x1_tdm8.yaml -o obj_tdm8r_aem
	python3 ../../../avdecc/gen_aemi_image.py --overlay obj_tdm8r_aem/endstation_ax7101_1x1_tdm8/aem_overlay.json --line-bytes 576 -o $@

# ...and the MULTI-STREAM shape's config, header and entity image. One builder
# invocation writes both the include directory the leg elaborates and the
# overlay its AECP face serves, so the two cannot describe different entities.
gen_tdm8r_multi/endstation_tdm8r_multi.yaml: gen_tdm8r_multi_shape.py \
                ../../../configs/endstation_ax7101_1x1_tdm8.yaml \
                ../../../sw/builder/endstation_builder.py
	python3 gen_tdm8r_multi_shape.py

tdm8rm_aemi.bin: gen_tdm8r_multi/endstation_tdm8r_multi.yaml \
                ../../../avdecc/gen_aemi_image.py
	python3 ../../../sw/builder/endstation_builder.py gen_tdm8r_multi/endstation_tdm8r_multi.yaml -o obj_tdm8rm_aem
	python3 ../../../avdecc/gen_aemi_image.py --overlay $(TDM8RM_GEN)/aem_overlay.json --line-bytes 576 -o $@

# ...and the 8x8's: one builder run writes the image, the argv and the shape
# header compared against the tracked one, in one recipe so a parallel make
# never runs it twice
ship8_aemi.bin: $(SHIP8_CFG) ship8_params.py $(SHIP8_SHAPE_F) \
                ../../../sw/builder/endstation_builder.py \
                ../../../avdecc/gen_aemi_image.py
	cd ../../.. && python3 sw/builder/endstation_builder.py configs/endstation_ax7101_8x8.yaml \
	  -o $(CURDIR)/obj_ship8_aem
	cmp $(SHIP8_GEN)/adp_shape_defaults.svh $(SHIP8_SHAPE_F)
	python3 ship8_params.py $(SHIP8_GEN)/soc_params.json --overlay $(SHIP8_GEN)/aem_overlay.json \
	  --header $(SHIP8_GEN)/ship8_geometry.hpp > $(SHIP8_GEN)/ship8.gflags
	python3 ../../../avdecc/gen_aemi_image.py --overlay $(SHIP8_GEN)/aem_overlay.json --line-bytes 576 -o $@

ship8: ltn_rom.hex ucode.hex ship8_aemi.bin $(GEN_CSR)
	$(SHIP8_BUILD)
	./$(SHIP8_MDIR)/Vmilan_dp_ship8

ship8-build: ltn_rom.hex ucode.hex ship8_aemi.bin $(GEN_CSR)
	$(SHIP8_BUILD)

ship8-mutants: ship8-build
	@echo "======================================================================"
	@echo "---- #584 8x8 render lane: planted projection, adapter and bus-binding faults ----"
	python3 ship8_mutants.py

tdm8render: ltn_rom.hex ucode.hex tdm8r_aemi.bin $(GEN_CSR) $(SHAPE_AX1_F)
	$(TDM8R_BUILD)
	./$(TDM8R_MDIR)/Vmilan_dp_tdm8r

tdm8render-build: ltn_rom.hex ucode.hex tdm8r_aemi.bin $(GEN_CSR) $(SHAPE_AX1_F)
	$(TDM8R_BUILD)

tdm8render-multi: ltn_rom.hex ucode.hex tdm8rm_aemi.bin $(GEN_CSR)
	$(TDM8RM_BUILD)
	./$(TDM8RM_MDIR)/Vmilan_dp_tdm8rm

tdm8render-multi-build: ltn_rom.hex ucode.hex tdm8rm_aemi.bin $(GEN_CSR)
	$(TDM8RM_BUILD)

# THE DEFAULT TARGET. Both legs clean - which is the campaign's own positive
# control, taken here and immediately before it - and then the LEG-SIDE defect
# arms, which are the part of the campaign that needs no rebuild: each runs
# the clean binary in a mode that plants a defect in the STIMULUS rather than
# the gateware (a stopped render clock, one changed sample, a clock-source
# selection that names INTERNAL) and requires the leg to fail by a named
# check. That is an executable negative arm inside the sweep's wall clock; the
# gateware and generated-shape mutants, which each need their own
# elaboration, are the explicit tdm8render-mutants target below. #584's 8x8
# leg is a fourth case, after the three, so their CI pieces keep their
# indices; its planted faults are the explicit ship8-mutants target.
CLEAN_CASES = ship multi
RUN_CASES = $(CLEAN_CASES) leg-defects ship8
run: $(addprefix run-,$(CLEAN_CASES)) run-ship8
	@echo "======================================================================"
	python3 tdm8_render_mutants.py --leg-defects

run-ship: tdm8render
run-multi: tdm8render-multi
run-ship8: ship8

ci-list:
	@printf '%s\n' $(RUN_CASES)

ci-receipts:
	@$(foreach case,$(RUN_CASES),printf '%s\ttally\n' '$(case)';)

ci-prepare: ltn_rom.hex ucode.hex tdm8r_aemi.bin tdm8rm_aemi.bin ship8_aemi.bin $(GEN_CSR) $(SHAPE_AX1_F)

build-ship: tdm8render-build
build-multi: tdm8render-multi-build
build-leg-defects: tdm8render-build tdm8render-multi-build
build-ship8: ship8-build

exec-ship:
	./$(TDM8R_MDIR)/Vmilan_dp_tdm8r

exec-multi:
	./$(TDM8RM_MDIR)/Vmilan_dp_tdm8rm

exec-leg-defects:
	python3 tdm8_render_mutants.py --leg-defects

exec-ship8:
	./$(SHIP8_MDIR)/Vmilan_dp_ship8

.PHONY: ci-list ci-receipts ci-prepare $(addprefix run-,$(CLEAN_CASES)) run-ship8 \
        $(addprefix build-,$(RUN_CASES)) $(addprefix exec-,$(RUN_CASES))

# THE FULL CAMPAIGN, explicit. The two build prerequisites put the clean
# positive controls on disk first, where the runner's LEGS table looks for
# them, so an explicit invocation grades against the same binaries this suite
# built rather than rebuilding them a second time.
tdm8render-mutants: tdm8render-build tdm8render-multi-build
	@echo "======================================================================"
	@echo "---- #447 render lane: the same legs against mutated gateware and shape ----"
	python3 tdm8_render_mutants.py

# #647's PULL-IN CAMPAIGN, explicit: [PULLIN] at every [LAW] feed phase,
# each phase its own leg (boot, the settled report, one running stream
# through T14's serial-clock hold, graded one queue depth after it, #632),
# PULLIN_JOBS legs at a time; every leg must pass. Each leg's log is
# PULLIN_OUT/pullin_<phase>.log. The history leg preserves the former
# default's standing phase after serial/CRF/LAW, in pullin_history.log.
PULLIN_PHASES ?= 0 130 260 391 521 651 781 911 927 1042 1156 1172 1302 1432 1562 1693 1823 1953
PULLIN_JOBS   ?= 6
PULLIN_OUT    ?= obj_pullin
tdm8render-pullin: tdm8render-build
	mkdir -p $(PULLIN_OUT)
	printf '%s\n' history $(PULLIN_PHASES) | xargs -P $(PULLIN_JOBS) -I{} \
	  sh -c 'case "$$1" in history) mode=--with-pullin;; *) mode=--pullin=$$1;; esac; \
	    ./$(TDM8R_MDIR)/Vmilan_dp_tdm8r "$$mode" > $(PULLIN_OUT)/pullin_$$1.log 2>&1' sh {}
	grep -h -e "settle recentre came" -e "FAIL" $(PULLIN_OUT)/pullin_*.log

clean:
	rm -rf ltn_rom.hex ucode.hex tdm8r_aemi.bin obj_tdm8r_aem tdm8rm_aemi.bin \
	       obj_tdm8rm_aem gen_tdm8r_multi obj_tdm8r obj_tdm8rm ship8_aemi.bin \
	       obj_ship8_aem obj_ship8 obj_ship8_mut __pycache__
