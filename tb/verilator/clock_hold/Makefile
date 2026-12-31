# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
#
# A listener's media clock and presentation while PTP time is uncertain (#1335): README.md.
#   make          - every row for both references, at one place in the servo's window
#   make phases   - the same at four places
#   make mutants  - every planted defect must fail its named row
#   make clean    - remove build artifacts

VERILATOR ?= verilator
VERILATOR_JOBS ?= 4
JOBS ?= 4
PHASES ?= 1
RTL_DIR = ../../../hdl
# traceability-text-input: milan_datapath.sv
DP_SRC ?= $(RTL_DIR)/milan/milan_datapath.sv
HOLD_SRC ?= $(RTL_DIR)/ieee1722/crf/KL_media_clock_hold.sv
QUEUE_SRC ?= $(RTL_DIR)/ieee1722/aaf/KL_render_queue.sv
DEPKT_SRC ?= $(RTL_DIR)/ieee1722/aaf/KL_aaf_rx_depacketizer.sv
SHAPE  ?= ../../../configs/generated/endstation_ax7101_1x1_tdm8
CLK_HZ ?= 3125000
FRAME_DIV ?= 8
AUDIO_TICK_CYC = $(shell expr $(FRAME_DIV) \* 48)
MDIR   ?= obj_dir

SRCS = $(RTL_DIR)/ieee1722/avtp/avtp_subtype_pkg.sv \
       $(RTL_DIR)/common/cdc_pulse.sv $(RTL_DIR)/common/cdc_handshake.sv \
       $(RTL_DIR)/ieee8021as/ptp_timestamp/KL_ptp_clock_validity.sv \
       $(RTL_DIR)/ieee1722/crf/KL_aaf_clock_meter.sv \
       $(RTL_DIR)/ieee1722/crf/KL_crf_rx.sv \
       $(HOLD_SRC) \
       $(RTL_DIR)/ieee1722/crf/KL_mmcm_drp_servo.sv \
       $(RTL_DIR)/ieee1722/crf/KL_media_domain_event.sv \
       $(QUEUE_SRC) $(DEPKT_SRC) \
       clock_hold_wrap.sv

VFLAGS = --cc --exe --build -O3 -j $(VERILATOR_JOBS) --top-module clock_hold_wrap \
         -GCLK_HZ_P=$(CLK_HZ) -GFRAME_DIV_P=$(FRAME_DIV) -GTICK_CYC_P=$(AUDIO_TICK_CYC) \
         +incdir+$(SHAPE) +incdir+$(MDIR) \
         -Wall -Wno-fatal -Werror-UNDRIVEN -Wno-DECLFILENAME -Wno-UNUSEDSIGNAL \
         -Wno-WIDTHEXPAND -Wno-WIDTHTRUNC -Wno-UNUSEDPARAM -Wno-PINCONNECTEMPTY -Wno-EOFNEWLINE \
         -CFLAGS "-std=c++17 -O2 -Wall -Wextra -DCLK_HZ_TB=$(CLK_HZ) -DFRAME_DIV_TB=$(FRAME_DIV)"

# milan_datapath's own text for the wrap's includes: then come the include's name and its pieces
DP_GLUE = python3 ../follow_ring/dp_glue.py $(DP_SRC) $(MDIR)

.PHONY: all run build phases mutants clean
all: run

build:
	mkdir -p $(MDIR)
	$(DP_GLUE)/clock_hold_glue.svh \
	  "servo reference mux (W2)" "clock domain lock" "hold while PTP time is uncertain"
	$(DP_GLUE)/servo_ref.svh "servo's reference inputs"
	$(DP_GLUE)/depkt_out.svh "depacketizer's outputs"
	$(DP_GLUE)/queue_hdr.svh "render queue's header inputs"
	$(DP_GLUE)/queue_pcm.svh "render queue's sample inputs"
	$(VERILATOR) $(VFLAGS) -Mdir $(MDIR) $(SRCS) sim_main.cpp -o Vclock_hold

run: build
	$(abspath $(MDIR))/Vclock_hold --phases $(PHASES) --jobs $(JOBS)

phases:
	+$(MAKE) run PHASES=4

mutants:
	python3 mutants.py --jobs $(JOBS)

clean:
	rm -rf obj_dir obj_dir_*

# CI keeps all rows, partitioned only by reference source.
CI_SOURCES = aaf crf
ci-list:
	@printf '%s\n' $(CI_SOURCES)
ci-receipts:
	@$(foreach source,$(CI_SOURCES),printf '%s\ttally\n' '$(source)';)
ci-prepare:
build-aaf build-crf: build
exec-aaf exec-crf:
	$(abspath $(MDIR))/Vclock_hold --source $(@:exec-%=%) --phases $(PHASES) --jobs $(JOBS)
.PHONY: ci-list ci-receipts ci-prepare build-aaf build-crf exec-aaf exec-crf
