# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
#
# Integration harness for milan_datapath.sv. Builds the
# whole TSN core (csr + classify/CBS + PTP + rx-filter + ADP + events) and drives
# it over the AXI4-Lite CSR + MAC AXIS ports.
#   make        - build and run the self-checking harness
#   make ax1x1  - run only the eight-channel AX7101 option-OFF baseline
#   make aclk   - run only the true-ratio leg (grid alignment + the #632
#                 presentation law); its mutation arm is render_mutants.py
#   make dac    - that leg with the DAC built in: the delay from the render
#                 stage to the I2S pins, before and after a new grandmaster
#   make crflic - run only the #530 CRF talker licence leg (compressed time)
#   make crflic-mutants - that leg's explicit mutation campaign
#                 (crflic_mutants.py), outside the sweep's deadline, and the
#                 #774 TSpec control on both of its shapes
#   make tspec8 - run only the #774 per-source TSpec leg on the AX 8x8 shape
#   make notify - run only the timed leg: the Milan 5.4.5 notifications and
#                 the #508 GET_STREAM_INFO seam ([GSI]) at compressed time
#   make gsi-mutants - the [GSI] section's explicit mutation campaign
#                 (gsi_mutants.py), outside the sweep's deadline
#   make unb-mutants - the #653 [UNB] section's explicit mutation campaign
#                 (unb_mutants.py), outside the sweep's deadline
#   make dynmap - run only the #658 [DYNMAP] leg: the power-on audio maps,
#                 a format change under Milan 5.4.2.7 and a restored format
#   make dynmap-mutants - that leg's planted controls (dynmap_mutants.py),
#                 and the maprec legs', outside the sweep's deadline
#   make maprec8 / maprec4 - run only a #637 multi-port leg: the map records
#                 across the 8x8's output ports or the 4x4's input ports
#   make drain - run only the [DRAIN] leg: the map writer's abandoned write,
#                 ended by the backend's starved-write bound
#   make gmstep - run only the #387 GM step re-base leg. The sweep runs it,
#                 and its acceptance controls, in ../milan_dp_gm_steps, which
#                 also holds its whole control inventory (gmstep-mutants)
#   make counters - #726 packet/reset/cadence checks at shipping and largest shapes
#   make counters-f5 - the same windows through the firmware mailbox fixture
#   make counters-mutants - named defects plus each check-omission escape
#   make split - #665: the split placement's control path, end to end
#   make split-mutants - that leg's planted defects (split_mutants.py)
#   make split-cdc - every KL_mbx_cdc crossing through an approved primitive
#   make qseam  - the answer windows at their seam, on two shapes: the split
#                 datapath driven clock by clock as the all-fabric processor
#                 drives it (sim_query_seam.cpp)
#   make qseam-plants - that leg's planted defects (query_seam_plants.py)
#   make twin   - #665: the two-placement simulation, one stimulus on the
#                 all-fabric and the split datapath, compared protocol by
#                 protocol (twin_compare.py); exit 1 on any difference
#                 or a failed check of the Applicant grade's own
#                 (twin_mrp.py --selftest, run first)
#   make twin-plants - its sixteen plants, each refused by its own words
#   make twin-maps - #923: the split image's audio maps reach the render
#                 store, the format verdict follows them, a saved map is
#                 restored to it; twin-maps-plants plants the defect
#   make srptx  - #867: the split build's SRP transmit path at the wire, three
#                 scenarios and two off-grid controls graded by srptx_grade.py;
#                 srptx-plants and srptx-mutants plant each check's defect
#   make clean  - remove build artifacts

VERILATOR ?= verilator
VERILATOR_JOBS ?= 0
STACK_DIR ?= ../../../third_party/tsn-c-stack
# Ordinary simulations only; never derived from the make jobserver.
SIM_JOBS ?= 2
RTL_DIR    = ../../../hdl
AXIS_DIR   = ../../../third_party/verilog-axis/rtl
PP_DIR     = ../../../protocol-processor/hdl
TOP        = milan_datapath

# ENTITY SHAPE (2026-07-27). milan_datapath and milan_csr both `include
# gen/adp_shape_defaults.svh - the stream counts the entity advertises AND the
# ACMP context-array sizing - and that file is GENERATED from an end-station
# config by sw/builder/endstation_builder.py. The default 1x1 copy lives in
# hdl/common/gen; the NxN legs elaborate a DIFFERENT shape by putting that
# config's generated directory FIRST on the include path. There is no way to
# build an N=8 datapath against the 1x1 entity definition and not notice: the
# ACMP arrays would be sized 1/2 and the harness reads the mismatch straight
# off 0x618/0x61C.
CFG_DIR    = ../../../configs/generated
# The N=1 legs need this JUST AS MUCH as the NxN ones. Without it they fall
# through to hdl/common/gen/, which is whichever config was last written
# with --write-rtl - so regenerating the tree for the 8x8 ship shape made the
# N_STREAMS=1 legs elaborate a 9-source ACMP array with 7 sources undriven,
# and the ONLY thing that caught it was Verilator's -Werror-UNDRIVEN. Vivado
# would have tied those DMAC/VID bits to zero and built a bitstream whose
# talker sources 2..8 advertise a null destination address. Name the shape.
SHAPE_1x1  = +incdir+$(CFG_DIR)/endstation_arty_current
SHAPE_4x4  = +incdir+$(CFG_DIR)/endstation_arty_4x4
SHAPE_8x8  = +incdir+$(CFG_DIR)/endstation_ax7101_8x8
# THE SHAPE THE AX7101 ACTUALLY FLASHES (sw/litex/build.sh cfg_ax7101):
# one AAF talker + one AAF sink over a TDM8 master at 8 wire channels, plus
# the CRF media clock output/input pair, so ADP_TALKER_SRC_C = 2. Nothing in
# this suite elaborated it until now - SHAPE_1x1 is the ARTY entity and the
# NxN legs are 4x4/8x8 - and every defect that needs "1 stream AND 8 wire
# channels AND the CRF source" at the same time lived in that hole.
SHAPE_AX1x1 = +incdir+$(CFG_DIR)/endstation_ax7101_1x1_tdm8
# ...and as PREREQUISITES: make cannot see through a `include, so a
# regenerated shape must still force a rebuild or the harness keeps testing
# the previous entity definition out of a stale objdir.
GEN_CSR     = $(RTL_DIR)/common/csr/gen/lwsrp_csr_defaults.svh
SHAPE_DEF   = $(RTL_DIR)/common/gen/adp_shape_defaults.svh
SHAPE_4x4_F = $(CFG_DIR)/endstation_arty_4x4/gen/adp_shape_defaults.svh
SHAPE_8x8_F = $(CFG_DIR)/endstation_ax7101_8x8/gen/adp_shape_defaults.svh
SHAPE_AX1_F = $(CFG_DIR)/endstation_ax7101_1x1_tdm8/gen/adp_shape_defaults.svh
GEN_ALL     = $(GEN_CSR) $(SHAPE_DEF) $(SHAPE_4x4_F) $(SHAPE_8x8_F) $(SHAPE_AX1_F)
# #765: STREAM_INPUT 0's DECLARED format, ADP_STRIN0_FMT_C out of the shape
# header a build includes. The receive monitor compares every PDU's channel
# count with the current format, so sim_main.cpp and sim_prune.cpp, which
# feed stream 0 with no controller to set one, build their PDUs from it as
# IN0_FMT_TB: read from the header, never restated here.
SHAPE_1x1_F = $(CFG_DIR)/endstation_arty_current/gen/adp_shape_defaults.svh
in0_fmt = $(shell sed -n "s/.*ADP_STRIN0_FMT_C = 64'h\([0-9A-Fa-f]*\);.*/\1/p" $(1))
in0_fmt_cflags = -CFLAGS "-DIN0_FMT_TB=0x$(call in0_fmt,$(1))ULL -Wall -Wextra"
# the DIVERGENT-shape leg's generated header + bench expectations: every
# tracked config declares the same first format on every row, so only a
# generated divergent header can prove the per-row verdict base and reset
# GET answer are the ADDRESSED row's and not row 0's (review, issue #67)
SHAPE_DV    = +incdir+gen_divergent
SHAPE_DV_F  = gen_divergent/gen/adp_shape_defaults.svh

VFLAGS = --cc --exe --build -j $(VERILATOR_JOBS) \
         --top-module $(TOP) \
         +incdir+$(RTL_DIR)/common +incdir+$(RTL_DIR)/common/csr +incdir+$(RTL_DIR)/common/eth_event_counter \
         +incdir+$(RTL_DIR)/ieee17221/adp +incdir+$(RTL_DIR)/ieee8021q/ts \
         +incdir+$(RTL_DIR)/ieee8021as/ptp_timestamp +incdir+$(AXIS_DIR) \
         -Wall -Wno-fatal -Werror-USERERROR -Werror-UNDRIVEN -Wno-DECLFILENAME -Wno-UNUSEDSIGNAL -Wno-WIDTHEXPAND \
         -Wno-WIDTHTRUNC -Wno-UNUSEDPARAM -Wno-PINCONNECTEMPTY -Wno-IMPORTSTAR \
         -Wno-CASEINCOMPLETE -Wno-EOFNEWLINE -Wno-PINMISSING -Wno-SELRANGE \
         -Wno-TIMESCALEMOD \
         -GCLKV_QTICK_CYC_P=4096 -GLDIAG_IVAL_CYC_P=256 \
         -GDIAG_TICK_CYC_P=256 -GMAC_GATE_P=0 \
         -CFLAGS "-std=c++17 -O2 -Wall -Wextra"
# -GMAC_GATE_P=0: these legs' MAC takes every beat and never flips
# i_ethtxend_tgl, so the lower-frame gate (#1118) would hold each lower frame
# to its timeout. The split and twin legs (tb_split_top.sv) flip it and keep
# the gate; tb/verilator/adp_tx grades it against a MAC with line time

# The broad historical integration legs use the direct option-OFF elaboration:
# it is an ownerless verification boundary, not an alternate runtime owner.
# obj_gptp deliberately omits the override and therefore proves the product
# default rather than a forced -G1.
GPTP_OFF_VFLAGS = $(VFLAGS) -GGPTP_PLANE_EN_P=0
DP_VFLAGS = $(GPTP_OFF_VFLAGS)
# The product-on media-wire test needs its compressed hold to outlive one CRF
# interval while remaining below syncReceiptTimeout. Its processor millisecond
# is also compressed to 100 cycles so the one-second GET_COUNTERS limiter can
# reopen without letting that selected Sync expire. Keep both overrides local
# to obj_gptp; option OFF retains the broad-suite 4096-cycle shortcut.
GPTP_MS_CYC = 100
# The uncertain time after a step is nine of these quarters (KL_ptp_clock_validity), here 262,152 cycles.
GPTP_QTICK_CYC = 29128
GPTP_ON_VFLAGS = $(filter-out -GCLKV_QTICK_CYC_P=4096,$(VFLAGS)) \
                 -GCLKV_QTICK_CYC_P=$(GPTP_QTICK_CYC) \
                 -GPP_TIM_DIV_US_P=1 -GPP_TIM_DIV_MS_P=$(GPTP_MS_CYC) \
                 -CFLAGS "-DPP_MS_CYC_TB=$(GPTP_MS_CYC) -DCLKV_QTICK_CYC_TB=$(GPTP_QTICK_CYC) -Wall -Wextra"

# #632: the render presentation stage and the datapath, overridable so the
# presentation-law mutation arm (render_mutants.py) elaborates a MUTATED COPY of
# either through this same recipe
PB_SRC ?= $(RTL_DIR)/ieee1722/aaf/KL_i2s_playback.sv
RQ_SRC ?= $(RTL_DIR)/ieee1722/aaf/KL_render_queue.sv
DP_SRC  ?= $(RTL_DIR)/milan/milan_datapath.sv
# the datapath's GET_COUNTERS change arbiter, overridable the same way so
# query_seam_plants.py elaborates a planted copy of it through the seam legs
CTRARB_SRC ?= $(RTL_DIR)/milan/query/KL_ctr_change_arb.sv
# its GET_COUNTERS answer face, overridable for the same reason, and the
# package both read (listed first: a package precedes its users)
CTRQ_SRC ?= $(RTL_DIR)/milan/query/KL_counter_query.sv
QUERY_PKG_SRC = $(RTL_DIR)/milan/query/KL_query_pkg.sv
# its Milan-info answer face, overridable so gsi_mutants.py and
# query_seam_plants.py elaborate a planted copy of it
STQ_SRC ?= $(RTL_DIR)/milan/query/KL_stream_query.sv
# its GET_AUDIO_MAP answer face, overridable so dynmap_mutants.py and
# query_seam_plants.py elaborate a planted copy of it
MAPQ_SRC ?= $(RTL_DIR)/milan/query/KL_map_query.sv
# its channel-map records, overridable so dynmap_mutants.py elaborates a
# planted copy of them
MAPR_SRC ?= $(RTL_DIR)/milan/map/KL_map_records.sv
# the channel maps, overridable so dynmap_mutants.py and the render plants
# elaborate a planted copy of them, and the package they share with the datapath
CMAPS_SRC ?= $(RTL_DIR)/milan/map/KL_chan_maps.sv
MAP_PKG_SRC = $(RTL_DIR)/milan/map/KL_map_pkg.sv
# #443: selector controls mutate only a disposable CSR source.
CSR_SRC ?= $(RTL_DIR)/common/csr/milan_csr.sv
# #602: override only a disposable restart-engine copy for source-change mutants.
MCR_SRC ?= $(RTL_DIR)/ieee1722/avtp/KL_media_clock_restart.sv
# #665: the split's frame block, and its crossing below, overridable so
# split_mutants.py builds a MUTATED copy through the split leg's recipe
CTLS_SRC ?= $(RTL_DIR)/milan/KL_ctrl_split.sv
# the control lane's frame FIFO (#1115), overridable for split_mutants.py
CTXF_SRC ?= $(RTL_DIR)/milan/KL_ctl_tx_fifo.sv
# #387: the clock-validity block, overridable the same way so the gmstep
# leg's negative controls elaborate a MUTATED copy through its recipe (their
# runner joins the tree with the #387 datapath edit).
CLKV_SRC ?= $(RTL_DIR)/ieee8021as/ptp_timestamp/KL_ptp_clock_validity.sv
# #447: the TDM master render serializer, overridable the same way so
# tdm8_render_mutants.py elaborates a MUTATED copy through this same recipe.
TDMRM_SRC ?= $(RTL_DIR)/ieee1722/aaf/KL_tdm_render_master.sv
# #927: the dual-clock pair FIFO, overridable the same way so
# tdm8_render_mutants.py elaborates a MUTATED copy of the render's storage.
PAIRFIFO_SRC ?= $(RTL_DIR)/common/cdc_pair_fifo.sv
# #653: the CRF Media Clock Input engine, overridable the same way so
# unb_mutants.py elaborates a MUTATED copy through the notify recipe.
CRFRX_SRC ?= $(RTL_DIR)/ieee1722/crf/KL_crf_rx.sv
# #948: the AVTP stream parser, overridable the same way so twin-fanout-plants
# elaborates the planted parser through the twin's 8x8 recipe.
PARSER_SRC ?= $(RTL_DIR)/ieee1722/avtp/avtp_stream_parser.sv
C  = $(RTL_DIR)/common
Q  = $(RTL_DIR)/ieee8021q/ts
P  = $(RTL_DIR)/ieee8021as/ptp_timestamp

# THE PROTOCOL PROCESSOR IS PART OF THE DATAPATH NOW. milan_datapath
# instantiates KL_pp_shadow unconditionally - it is the control plane, the old
# 1722.1/SRP plane is deleted - so the processor's sources are datapath
# sources. They come FIRST: their packages must be declared before the modules
# that import them. This list is exported by `print-srcs`, so tb/verilator/
# pp_shadow gets it without keeping a second copy that could drift.
# The submodule half is DERIVED from the tree, not listed here. Four build
# inputs used to carry it by hand, each naming another as authoritative, and all
# four went stale together the moment the pin moved. The parent's own two files
# stay explicit: they are this repository's, not the submodule's.
PP_DERIVED := $(shell python3 $(CURDIR)/../../../scripts/pp_srcs.py --prefix $(PP_DIR))
# TAKE THE STATUS. $(shell) discards it, so the generator's refusal to emit an
# empty list does not cross the process boundary on its own: without this the
# submodule half simply vanishes from PP_SRCS and make carries on to build a
# datapath with no control plane in it.
ifneq ($(.SHELLSTATUS),0)
$(error scripts/pp_srcs.py failed; the protocol-processor submodule source list could not be derived)
endif
# SHADOW_SRC is overridable for the same reason DP_SRC is: dynmap_mutants.py
# plants the device-face arbiter's controls in a copy of it (#637)
SHADOW_SRC ?= $(RTL_DIR)/milan/KL_pp_shadow.sv
# BACKEND_SRC likewise: the drain leg's controls are planted in the backend
BACKEND_SRC ?= $(RTL_DIR)/milan/KL_nvm_backend.sv
PP_SRCS := $(PP_DERIVED) \
       $(SHADOW_SRC) $(RTL_DIR)/milan/KL_pp_maap_shim.sv \
       $(BACKEND_SRC)

# the gPTP plane (issue #114): parsed by every leg (the instantiation
# must resolve), elaborated only where -GGPTP_PLANE_EN_P=1
GPTP_DIR = ../../../gptp-processor/hdl
GPTP_SRCS = $(GPTP_DIR)/ucpu/gptp_ucpu_pkg.sv $(GPTP_DIR)/ucpu/KL_gptp_ucpu.sv \
       $(GPTP_DIR)/wire/KL_gptp_rx_parser.sv $(GPTP_DIR)/wire/KL_gptp_tx_slot.sv \
       $(GPTP_DIR)/common/KL_gptp_timer.sv $(GPTP_DIR)/top/KL_gptp_engine.sv \
       $(RTL_DIR)/ieee8021as/gptp_plane/KL_gptp_txticket.sv \
       $(RTL_DIR)/ieee8021as/gptp_plane/KL_gptp_txret.sv \
       $(RTL_DIR)/ieee8021as/gptp_plane/KL_gptp_shadow.sv

# KL_mbx_pkg.sv holds the types of the datapath's control ports, so every datapath build reads it.
MBX_DIR = $(RTL_DIR)/milan/mailbox
SRCS = $(PP_SRCS) $(GPTP_SRCS) $(MBX_DIR)/KL_mbx_pkg.sv $(C)/ethernet_packet_pkg.sv $(C)/axi_stream_if.sv \
       $(AXIS_DIR)/axis_fifo.v $(AXIS_DIR)/axis_arb_mux.v \
       $(AXIS_DIR)/arbiter.v $(AXIS_DIR)/priority_encoder.v \
       $(P)/timestamp_counter.sv $(P)/ptp_csr_sync.sv \
       $(C)/cdc_pulse.sv $(C)/cdc_handshake.sv \
       $(CLKV_SRC) \
       $(RTL_DIR)/ieee8021q/filtering/tcam.sv $(RTL_DIR)/ieee8021q/filtering/rx_mac_filter.sv $(C)/tx_ifg_gasket.sv $(RTL_DIR)/ieee1722/aaf/KL_pcm_lpf.sv $(RTL_DIR)/ieee1722/aaf/KL_pcm_route.sv \
       $(C)/KL_link_guard.sv $(RTL_DIR)/milan/KL_reboot_ctrl.sv $(CTXF_SRC) $(RTL_DIR)/milan/KL_mac_tx_gate.sv \
       $(CTLS_SRC) \
       $(RTL_DIR)/ieee17221/adp/adp_tx_arbiter.sv \
       $(RTL_DIR)/ieee1722/aaf/aaf_talker_i2s.sv \
       $(RTL_DIR)/ieee1722/aaf/KL_aaf_capture_i2s.sv \
       $(RTL_DIR)/ieee1722/aaf/KL_tdm_capture.sv \
       $(RTL_DIR)/ieee1722/aaf/KL_tdm_capture_master.sv \
       $(RTL_DIR)/ieee1722/aaf/KL_pair_blend.sv \
       $(RTL_DIR)/ieee1722/aaf/KL_pair_zero_fill.sv \
       $(RTL_DIR)/ieee1722/aaf/KL_tdm_render.sv \
       $(TDMRM_SRC) \
       $(RQ_SRC) \
       $(RTL_DIR)/ieee1722/aaf/KL_chan_map_render.sv \
       $(RTL_DIR)/ieee1722/aaf/KL_chan_map_capture.sv \
       $(RTL_DIR)/ieee1722/aaf/KL_aaf_packetizer.sv \
       $(RTL_DIR)/ieee1722/aaf/KL_aaf_rx_depacketizer.sv \
       $(RTL_DIR)/ieee1722/avtp/avtp_subtype_pkg.sv \
       $(RTL_DIR)/ieee1722/crf/KL_media_if_latency_pkg.sv \
       $(PARSER_SRC) \
       $(RTL_DIR)/ieee1722/avtp/KL_stream_table.sv \
       $(RTL_DIR)/ieee1722/avtp/KL_avtp_rx_monitor.sv \
       $(RTL_DIR)/ieee1722/avtp/KL_avtp_rx_monitor_ctx.sv \
       $(MCR_SRC) \
       $(RTL_DIR)/ieee1722/avtp/KL_talker_diag_ctx.sv \
	$(CRFRX_SRC) \
	$(RTL_DIR)/ieee1722/crf/KL_aaf_clock_meter.sv \
	$(RTL_DIR)/ieee1722/crf/KL_crf_tx.sv \
	$(RTL_DIR)/ieee1722/crf/KL_media_clock_hold.sv \
	$(RTL_DIR)/ieee1722/crf/KL_mmcm_drp_servo.sv \
	$(RTL_DIR)/ieee1722/crf/KL_media_nco.sv \
	$(RTL_DIR)/ieee1722/crf/KL_media_grid_align.sv \
	$(RTL_DIR)/ieee1722/crf/KL_media_domain_event.sv \
	$(RTL_DIR)/ieee1722/crf/KL_mtt_round.sv \
       $(RTL_DIR)/ieee1722/maap/KL_maap.sv \
       $(PB_SRC) \
       $(RTL_DIR)/ieee1722/aaf/KL_i2s_feed_mux.sv \
       $(RTL_DIR)/ieee1722/aaf/KL_tone_gen.sv \
       $(RTL_DIR)/ieee1722/aaf/KL_aaf_latency_taps.sv \
       $(RTL_DIR)/ieee1722/aaf/KL_aaf_latency_tap_bank.sv \
       $(RTL_DIR)/ieee1722/aaf/KL_media_adv.sv \
       $(PAIRFIFO_SRC) \
       $(RTL_DIR)/common/eth_event_counter/ethernet_events.sv \
       $(RTL_DIR)/common/eth_event_counter/event_counter.sv \
       $(CSR_SRC) \
       $(QUERY_PKG_SRC) \
       $(MAP_PKG_SRC) \
       $(CTRQ_SRC) \
       $(STQ_SRC) \
       $(MAPQ_SRC) \
       $(CTRARB_SRC) \
       $(MAPR_SRC) \
       $(CMAPS_SRC) \
       $(DP_SRC)
CPP  = sim_main.cpp

.PHONY: all run gptp gmstep gmstep-build option-off ax1x1 aclk aclk-build dac dac-build crflic crflic-build crflic-mutants tspec8 tspec8-build sidmove sidmove-build sidmove8 sidmove8-build notify notify-build gsi-mutants unb-mutants dynmap dynmap-build dynmap-mutants maprec8 maprec8-build maprec4 maprec4-build drain drain-build ax1x1gptp ax1x1gptp-build ax1x1gptp-extended ax1x1gptp-aemi bootsa bootsa-build bootsa-mutants clean option-off-build
all: run

# tier-1 optional blocks, ALL pruned at once (docs/design/AREA_BUDGET.md).
# Every one defaults to 1 = PRESENT, so the two builds above are untouched;
# this third build is the only place the 0 side is elaborated - and a prune
# that was never elaborated is not a prune.
PRUNE_G = -GMCSERVO_P=0 -GLTAP_P=0 -GMAAP_P=0 -GI2SPB_P=0 -GRXFILT_P=0 -GLPF_P=0

# THE SHIPPING ALINX SHAPE, stated ONCE. sim_main.cpp runs three different
# elaborations now, so the geometry it asserts against can no longer be a
# literal in the C++ - and it must not be a SECOND literal in the recipe
# either. Each value below feeds BOTH the -G that builds the gateware and the
# -D that tells the harness what it is driving, so the two cannot drift: a
# copied number is a number that diverges in silence. Anything not named here
# keeps milan_datapath's own default, which is also what the harness assumes.
AX_CHANS = 8
AX_I2SPB = 0
AX_SLOTS = 8

# One compile recipe serves both the focused target and the broad sweep.
# The geometry matches AX7101; gPTP remains OFF for this verification leg.
# Keep its parameters and sim_main assertions unchanged when selecting it alone.
define AX1X1_BUILD
$(VERILATOR) $(SHAPE_AX1x1) $(GPTP_OFF_VFLAGS) --Mdir obj_ax1x1 \
  -GTALKER_WIRE_CHANS_P=$(AX_CHANS) -GAUDIO_IF_SLOTS_P=$(AX_SLOTS) \
  -GAUDIO_IF_MASTER_P=1 \
  -GLOOPBACK_P=1 -GI2SPB_P=$(AX_I2SPB) -GLPF_P=0 \
  -CFLAGS "-DWIRE_CHANS_TB=$(AX_CHANS) -DI2SPB_TB=$(AX_I2SPB) -DAIF_SLOTS_TB=$(AX_SLOTS) -Wall -Wextra" \
  $(call in0_fmt_cflags,$(SHAPE_AX1_F)) \
  $(SRCS) $(CPP) -o Vmilan_dp_ax1x1
endef

# The true-ratio leg's recipe, stated ONCE: the sweep builds obj_aclk with
# it, and render_mutants.py (#632) builds a MUTATED copy of the presentation
# stage or of the datapath through the same recipe (RQ_SRC or DP_SRC, and
# ACLK_MDIR, overridden) so the negative controls elaborate exactly the
# gateware the positive leg does.
ACLK_MDIR ?= obj_aclk
define ACLK_BUILD
$(VERILATOR) aclk_probes.vlt $(SHAPE_AX1x1) $(GPTP_OFF_VFLAGS) --Mdir $(ACLK_MDIR) \
  -GTALKER_WIRE_CHANS_P=$(AX_CHANS) -GAUDIO_IF_SLOTS_P=$(AX_SLOTS) \
  -GAUDIO_IF_MASTER_P=1 \
  -GLOOPBACK_P=1 -GI2SPB_P=$(AX_I2SPB) -GLPF_P=0 \
  $(SRCS) sim_aclk.cpp -o Vmilan_dp_aclk
endef

# #530: the shipping AX 1x1 TDM8 geometry (the CRF Media Clock Output is
# source uid 1) at COMPRESSED time. The processor millisecond and KL_maap's
# millisecond are put on ONE grid of CRFLIC_MS_CYC fabric cycles, the
# tb/verilator/pp_shadow recipe, so a MAAP claim, a 15 s PROBE_TX window and
# a minute of 10-15 s LeaveAll cycles all fit in about ten million cycles. The
# Milan Table 5.4 observation interval is CRFLIC_DIAG_MS compressed ms, long
# enough to hold several CRF PDUs (the CRF grid is NOT compressed: it runs
# off clk_audio), so FRAMES_TX and the PDU total can be told apart. Each
# number feeds both the -G that builds the gateware and the -D the harness
# grades against. crflic_mutants.py builds a MUTATED datapath through the same
# recipe (DP_SRC and CRFLIC_MDIR overridden), or a MUTATED processor copy
# (PP_DIR too), so its negative controls elaborate exactly the gateware the
# positive leg does.
CRFLIC_MS_CYC  = 100
CRFLIC_DIAG_MS = 2000
CRFLIC_MDIR   ?= obj_crflic
CRFLIC_FLAGS = $(filter-out -GDIAG_TICK_CYC_P=256,$(GPTP_OFF_VFLAGS)) \
  -GPP_TIM_DIV_US_P=1 -GPP_TIM_DIV_MS_P=$(CRFLIC_MS_CYC) \
  -GMAAP_CLK_HZ_P=$(CRFLIC_MS_CYC)000 \
  -GDIAG_TICK_CYC_P=$(shell echo $$(($(CRFLIC_MS_CYC) * $(CRFLIC_DIAG_MS))))
define CRFLIC_BUILD
$(VERILATOR) crflic_probes.vlt $(SHAPE_AX1x1) $(CRFLIC_FLAGS) --Mdir $(CRFLIC_MDIR) \
  -GTALKER_WIRE_CHANS_P=$(AX_CHANS) -GAUDIO_IF_SLOTS_P=$(AX_SLOTS) \
  -GAUDIO_IF_MASTER_P=1 \
  -GLOOPBACK_P=1 -GI2SPB_P=$(AX_I2SPB) -GLPF_P=0 \
  -CFLAGS "-DMS_CYC_TB=$(CRFLIC_MS_CYC) -DDIAG_TICK_MS_TB=$(CRFLIC_DIAG_MS) -DWIRE_CHANS_TB=$(AX_CHANS) -Wall -Wextra" \
  $(SRCS) sim_crf_licence.cpp -o Vmilan_dp_crflic
endef

# #774: sim_crf_licence.cpp's [TSPEC] grading alone (TSPEC_ONLY_TB) on the AX
# 8x8 shape, TSPEC8_STREAMS AAF talkers of AX_CHANS wire channels plus the CRF
# Media Clock Output, on the crflic grid: every source probed, MAAP grants,
# and each Talker Advertise must carry its own format's Milan v1.2 Table 4.4
# TSpec. The source count the harness grades is the same make variable the
# -G builds, plus the CRF output, and its boot checks it against ADP_TALKER.
# crflic_mutants.py builds a MUTATED datapath through this recipe too
# (DP_SRC and TSPEC8_MDIR overridden).
TSPEC8_MDIR ?= obj_tspec8
TSPEC8_STREAMS = 8
define TSPEC8_BUILD
$(VERILATOR) crflic_probes.vlt $(SHAPE_8x8) $(CRFLIC_FLAGS) --Mdir $(TSPEC8_MDIR) \
  -GN_STREAMS=$(TSPEC8_STREAMS) \
  -GTALKER_WIRE_CHANS_P=$(AX_CHANS) -GAUDIO_IF_SLOTS_P=$(AX_SLOTS) \
  -GAUDIO_IF_MASTER_P=1 \
  -GLOOPBACK_P=1 -GI2SPB_P=$(AX_I2SPB) -GLPF_P=0 \
  -CFLAGS "-DMS_CYC_TB=$(CRFLIC_MS_CYC) -DDIAG_TICK_MS_TB=$(CRFLIC_DIAG_MS) -DWIRE_CHANS_TB=$(AX_CHANS) -DSOURCES_TB=$(shell echo $$(($(TSPEC8_STREAMS) + 1))) -DTSPEC_ONLY_TB=1 -Wall -Wextra" \
  $(SRCS) sim_crf_licence.cpp -o Vmilan_dp_tspec8
endef

# processor #202: after a MAAP conflict the processor moves each declaring
# source to a new Stream ID at its grant and publishes it on src_stream_id_o.
# sim_sid_move.cpp lets a peer take the MAAP block while sources stream, and
# requires the AVTP stream_id on the wire, the PROBE_TX answer, GET_STREAM_INFO
# selector 2 and the Talker Advertise to name each source's published ID
# before the move and after it, on the shared compressed millisecond grid.
# The 1x1 shipping shape streams its AAF talker and CRF Media Clock Output
# (uid 1); the 8x8 shape streams AAF talkers 0 and 1, talker 1's TCTX uid
# named.
SIDMOVE_MDIR ?= obj_sidmove
define SIDMOVE_BUILD
$(VERILATOR) sidmove_probes.vlt $(SHAPE_AX1x1) $(CRFLIC_FLAGS) --Mdir $(SIDMOVE_MDIR) \
  -GTALKER_WIRE_CHANS_P=$(AX_CHANS) -GAUDIO_IF_SLOTS_P=$(AX_SLOTS) \
  -GAUDIO_IF_MASTER_P=1 \
  -GLOOPBACK_P=1 -GI2SPB_P=$(AX_I2SPB) -GLPF_P=0 \
  -CFLAGS "-DMS_CYC_TB=$(CRFLIC_MS_CYC) -DSOURCES_TB=2 -DGRADED_MASK_TB=0x3 -DNAMED_UID_TALKER_TB=-1 -DSHAPE8_TB=0 -Wall -Wextra" \
  $(SRCS) sim_sid_move.cpp -o Vmilan_dp_sidmove
endef
SIDMOVE8_MDIR ?= obj_sidmove8
define SIDMOVE8_BUILD
$(VERILATOR) sidmove_probes.vlt $(SHAPE_8x8) $(CRFLIC_FLAGS) --Mdir $(SIDMOVE8_MDIR) \
  -GN_STREAMS=$(TSPEC8_STREAMS) \
  -GTALKER_WIRE_CHANS_P=$(AX_CHANS) -GAUDIO_IF_SLOTS_P=$(AX_SLOTS) \
  -GAUDIO_IF_MASTER_P=1 \
  -GLOOPBACK_P=1 -GI2SPB_P=$(AX_I2SPB) -GLPF_P=0 \
  -CFLAGS "-DMS_CYC_TB=$(CRFLIC_MS_CYC) -DSOURCES_TB=$(shell echo $$(($(TSPEC8_STREAMS) + 1))) -DGRADED_MASK_TB=0x3 -DNAMED_UID_TALKER_TB=1 -DSHAPE8_TB=1 -Wall -Wextra" \
  $(SRCS) sim_sid_move.cpp -o Vmilan_dp_sidmove8
endef

# Milan 5.4.5 TIMED (issue #69) and the #508 GET_STREAM_INFO seam: the
# processor's timebase compressed 1000x through its own override parameters
# (PP_TIM_DIV_US_P = 1 clock per microsecond tick, PP_TIM_DIV_MS_P = 100
# ticks per millisecond), so one processor millisecond is 100 fabric cycles
# and the GET_COUNTERS one-second limit, the 30-60 s departing-controller
# monitor and the ACMP probe, retry and settle timers are all runnable in a
# few million cycles. The fabric clock itself stays at its shipping value.
# -DMS_CYC_TB hands the same number to the harness so the two cannot drift.
# sim_nxn's [NOTIFY] and [GSI] sections on the shipping 1x1 shape, exiting
# right after them (NOTIFY_TIMED_TB). gsi_mutants.py builds a MUTATED
# datapath or a MUTATED processor copy through this same recipe (DP_SRC,
# PP_DIR and NOTIFY_MDIR overridden), so its negative controls elaborate
# exactly the gateware the positive leg does.
NOTIFY_MDIR ?= obj_notify
define NOTIFY_BUILD
$(VERILATOR) $(SHAPE_AX1x1) $(GPTP_OFF_VFLAGS) --Mdir $(NOTIFY_MDIR) \
  -GPP_TIM_DIV_US_P=1 -GPP_TIM_DIV_MS_P=100 \
  -CFLAGS "-DNSTREAMS_TB=1 -DNOTIFY_TIMED_TB=1 -DMS_CYC_TB=100 -Wall -Wextra" \
  $(SRCS) sim_nxn.cpp -o Vmilan_dp_notify
endef

# #658: the power-on audio maps on both stream ports, a SET_STREAM_FORMAT
# under Milan 5.4.2.7 (refused while it would orphan a mapping) and the maps a
# restored 4-channel input format leaves, graded by sim_nxn's [DYNMAP] section
# on the shipping AX 1x1 TDM8 geometry (the AX1X1_BUILD argv), exiting right
# after it (DYNMAP_DEFAULT_TB). Its restore serves a saved-state window that
# gen_nvm_window.py frames; dynmap_probes.vlt opens the one processor row
# its output-clip arm stages. dynmap_mutants.py builds a MUTATED datapath
# through this same recipe (DP_SRC and DYNMAP_MDIR overridden), so its planted
# controls elaborate exactly the gateware the positive leg does.
DYNMAP_MDIR ?= obj_dynmap
# #637: the map writer's millisecond in this leg, so its 500 ms debounce and
# retry backoff are 50,000 clocks; the processor's timebase is not compressed.
# DYNMAP_AGG_MS is a TEST value of the map restore's aggregate (the product's
# is DR3a's 1,000 ms): short enough for a slow-memory case to reach it
DYNMAP_MS_CYC = 100
DYNMAP_AGG_MS = 300
define DYNMAP_BUILD
$(VERILATOR) dynmap_probes.vlt $(SHAPE_AX1x1) $(GPTP_OFF_VFLAGS) --Mdir $(DYNMAP_MDIR) \
  -GTALKER_WIRE_CHANS_P=$(AX_CHANS) -GAUDIO_IF_SLOTS_P=$(AX_SLOTS) \
  -GAUDIO_IF_MASTER_P=1 \
  -GLOOPBACK_P=1 -GI2SPB_P=$(AX_I2SPB) -GLPF_P=0 \
  -GAMR_MS_CYC_P=$(DYNMAP_MS_CYC) -GAMR_RS_AGG_MS_P=$(DYNMAP_AGG_MS) \
  -CFLAGS "-DNSTREAMS_TB=1 -DDYNMAP_DEFAULT_TB=1 -DAMR_MS_CYC_TB=$(DYNMAP_MS_CYC) -DAMR_AGG_MS_TB=$(DYNMAP_AGG_MS) -Wall -Wextra" \
  $(SRCS) sim_nxn.cpp -o Vmilan_dp_dynmap
endef

# #1154: the [DRAIN] section, the map writer's write abandoned before its
# last byte and ended by the backend's starved-write bound, on its own boot,
# exiting right after it. The fabric clock is 2 MHz and no millisecond is
# compressed, so the map writer's, the processor's and the backend's are all
# 2,000 clocks and the bound meets the writer's waits at their shipped
# ratio; the dynmap leg compresses the writer's alone. The bound is read from
# the backend's source, so the harness cannot drift from it.
# drain_probes.vlt opens the arbiter's drain, the backend's terminals and
# its open vector.
DRAIN_MDIR ?= obj_drain
DRAIN_CLK_HZ = 2000000
DRAIN_MS_CYC = $(shell echo $$(( $(DRAIN_CLK_HZ) / 1000 )))
DRAIN_WSTARVE_MS := $(shell cd '$(CURDIR)' && sed -n 's/.*parameter int unsigned T_WSTARVE_MS_P = \([0-9]*\),.*/\1/p' $(BACKEND_SRC))
ifeq (,$(DRAIN_WSTARVE_MS))
$(error T_WSTARVE_MS_P was not read from KL_nvm_backend.sv)
endif
define DRAIN_BUILD
$(VERILATOR) dynmap_probes.vlt drain_probes.vlt $(SHAPE_AX1x1) $(GPTP_OFF_VFLAGS) --Mdir $(DRAIN_MDIR) \
  -GTALKER_WIRE_CHANS_P=$(AX_CHANS) -GAUDIO_IF_SLOTS_P=$(AX_SLOTS) \
  -GAUDIO_IF_MASTER_P=1 \
  -GLOOPBACK_P=1 -GI2SPB_P=$(AX_I2SPB) -GLPF_P=0 \
  -GMILAN_CLK_FREQ_HZ=$(DRAIN_CLK_HZ) -GGPTP_PHC_TICK_NS_P=8 \
  -GAMR_MS_CYC_P=$(DRAIN_MS_CYC) -GAMR_RS_AGG_MS_P=$(DYNMAP_AGG_MS) \
  -CFLAGS "-DNSTREAMS_TB=1 -DMAPREC_DRAIN_TB=1 -DAMR_MS_CYC_TB=$(DRAIN_MS_CYC) -DAMR_AGG_MS_TB=$(DYNMAP_AGG_MS) -DT_WSTARVE_MS_TB=$(DRAIN_WSTARVE_MS) -Wall -Wextra" \
  $(SRCS) sim_nxn.cpp -o Vmilan_dp_drain
endef

# #637: the [MAPREC] section's multi-port half (MAPREC_MP_TB) on the shapes
# whose dynamic ports are several: the 8x8's eight output ports (a stream
# channel moved between ports, in both port orders and around a cycle) and
# the 4x4's four input ports (the first and last ports' records). Same
# compressed map-writer millisecond as the dynmap leg; each exits right after
# its section. dynmap_mutants.py builds a MUTATED datapath through these
# recipes too (DP_SRC and the objdir overridden).
MAPREC8_MDIR ?= obj_maprec8
MAPREC4_MDIR ?= obj_maprec4
define MAPREC_MP_BUILD
$(VERILATOR) dynmap_probes.vlt $(1) $(GPTP_OFF_VFLAGS) --Mdir $(2) -GN_STREAMS=$(3) \
  -GAMR_MS_CYC_P=$(DYNMAP_MS_CYC) -GAMR_RS_AGG_MS_P=$(DYNMAP_AGG_MS) \
  -CFLAGS "-DNSTREAMS_TB=$(3) -DMAPREC_MP_TB=1 -DAMR_MS_CYC_TB=$(DYNMAP_MS_CYC) -DAMR_AGG_MS_TB=$(DYNMAP_AGG_MS) -Wall -Wextra" \
  $(SRCS) sim_nxn.cpp -o $(4)
endef

# #447: the shipping TDM8 render lane's two elaborations, its leg source and
# its mutation campaign live in tb/verilator/milan_dp_render, their own suite
# directory. They are still built from THIS suite's datapath source list and
# elaboration flag set (print-srcs and print-dp-vflags below), so there is one
# statement of how this datapath is built; what moved is the schedule. The
# reason is wall clock and is recorded in that suite's Makefile header and in
# docs/testing/TESTING.md, not a reduction in what is checked.

# The ACMP listener transition ROM is GENERATED, and protocol_processor_top
# $$readmemh's it by the relative name below - so it must exist in the RUN
# directory, not just the build one.
ltn_rom.hex: $(PP_DIR)/acmp/rom/gen_ltn_rom.py
	python3 $< -o $@

# ...and the AECP uCPU microcode image, same relative-$readmemh contract.
ucode.hex: $(PP_DIR)/aecp/ucode/gen_ucode.py
	python3 $< -o $@

# ...and the gPTP plane's, generated for the leg's 2 MHz sim clock so the
# boot cadence fires within a runnable window (same relative-$readmemh).
# #843: each image takes priority1 and clockAccuracy from a config, through
# the builder's own generator options (gen_gptp_leg_ucode.py), and each leg
# grades the clockAccuracy of the DUT's own Announce against the value its
# board decided (802.1AS-2011 8.6.2.3). The `gptp` leg runs the shipping
# AX7101 config (0x22); `gptp-lat` runs the Arty's (0xFE), so one leg sees
# each value on the wire.
GPTP_LEG_CONFIG = ../../../configs/endstation_ax7101_1x1_tdm8.yaml
GPTP_LEG_ACCURACY = 0x22
GPTP_LAT_CONFIG = ../../../configs/endstation_arty_current.yaml
GPTP_LAT_ACCURACY = 0xFE
GPTP_LEG_GEN = gen_gptp_leg_ucode.py $(GPTP_DIR)/ucode/gen_gptp_ucode.py \
               ../../../sw/builder/endstation_builder.py
gptp_ucode.hex: $(GPTP_LEG_GEN) $(GPTP_LEG_CONFIG)
	python3 gen_gptp_leg_ucode.py $(GPTP_LEG_CONFIG) -o $@

gptp_lat_ucode.hex: $(GPTP_LEG_GEN) $(GPTP_LAT_CONFIG)
	python3 gen_gptp_leg_ucode.py $(GPTP_LAT_CONFIG) -o $@

$(SHAPE_DV_F): gen_divergent_shape.py $(SHAPE_4x4_F) ../../../sw/builder/endstation_builder.py
	python3 gen_divergent_shape.py

# This leg compresses the fabric clock to 2 MHz so the plane's boot cadence
# fits a runnable window, and then programs the PHC at its real 8 ns tick
# (sim_gptp.cpp writes PTP_INCR itself, to match its own cycle model). The
# egress reconstruction subtracts whole PHC ticks, so the plane is told the
# tick the counter really advances by; without it KL_gptp_txret refuses the
# 500 ns the compressed clock implies, at elaboration, rather than
# reconstructing every timestamp from a period nothing runs at.
gptp: build-gptp
	$(MAKE) --no-print-directory exec-gptp

# GPTP_MDIR is overridable so trunk_rank_mutants.py builds this leg on a
# planted datapath (DP_SRC) beside the clean one.
GPTP_MDIR ?= obj_gptp
build-gptp: ltn_rom.hex ucode.hex gptp_ucode.hex $(GEN_ALL)
	$(VERILATOR) $(SHAPE_AX1x1) $(GPTP_ON_VFLAGS) --Mdir $(GPTP_MDIR) \
	  -GMILAN_CLK_FREQ_HZ=2000000 -GGPTP_PHC_TICK_NS_P=8 \
	  -CFLAGS "-DGPTP_CLOCK_ACCURACY_TB=$(GPTP_LEG_ACCURACY) -Wall -Wextra" \
	  gptp_arbiter_probes.vlt $(SRCS) sim_gptp.cpp -o Vmilan_dp_gptp

exec-gptp:
	./$(GPTP_MDIR)/Vmilan_dp_gptp

# issue #387 acceptance 3: the `gptp` leg's elaboration, driven through a
# grandmaster change that steps the PHC by 1.5 s while the AAF listener is
# bound and locked under CRF selection (sim_gmstep.cpp's banner has the
# model). The ../milan_dp_gm_steps suite runs it and then its negative
# controls, ../milan_dp_gm_steps/gmstep_mutants.py, which build mutated copies
# through this same recipe (GMSTEP_MDIR and DP_SRC, CLKV_SRC, RQ_SRC or
# MCR_SRC overridden); the sweep plants the five controls the #387/#602
# acceptances name, and that suite's gmstep-mutants target the whole
# inventory. `run` here no longer runs the leg (#621): its #621 phase made it
# the costliest leg on this suite's worker. The AEM image is the shipping
# config's. GMSTEP_FEED_DELAY idles that many fabric cycles before the peer's
# media feed starts, which moves the accept phase against the media tick; the
# leg must pass at every delay. gmstep_probes.vlt opens the GM-change
# detector's pulse and register to the harness, read only.
GMSTEP_MDIR ?= obj_gmstep
GMSTEP_FEED_DELAY ?= 0
gmstep-build: ltn_rom.hex ucode.hex gptp_ucode.hex $(GEN_ALL)
	python3 ../../../sw/builder/endstation_builder.py ../../../configs/endstation_ax7101_1x1_tdm8.yaml -o $(GMSTEP_MDIR)/aem-build
	python3 ../../../avdecc/gen_aemi_image.py --overlay $(GMSTEP_MDIR)/aem-build/endstation_ax7101_1x1_tdm8/aem_overlay.json --line-bytes 576 -o $(GMSTEP_MDIR)/aemi.bin
	$(VERILATOR) $(SHAPE_AX1x1) $(GPTP_ON_VFLAGS) --Mdir $(GMSTEP_MDIR) \
	  -GMILAN_CLK_FREQ_HZ=2000000 -GGPTP_PHC_TICK_NS_P=8 \
	  gmstep_probes.vlt $(SRCS) sim_gmstep.cpp -o Vmilan_dp_gmstep

gmstep: gmstep-build
	./$(GMSTEP_MDIR)/Vmilan_dp_gmstep $(GMSTEP_MDIR)/aemi.bin $(GMSTEP_FEED_DELAY)

# issue #839: EVERY FRAME FROM RESET CARRIES THE STATION MAC. The gmstep
# elaboration (the shipping 1x1 entity, gPTP on, the 2 MHz compressed clock),
# booted through milan_init()'s own stage order with the firmware's own
# configure_fabric() and entity_advertise() compiled in: gen_boot_fw.py copies
# them out of milan_baremetal.c against the generated words of the same
# config, and generates this leg's gPTP program for the same station MAC.
# sim_boot_sa.cpp's banner has the model. bootsa_mutants.py builds mutated
# copies through this recipe (BOOTSA_MDIR with DP_SRC overridden).
BOOTSA_MDIR ?= obj_bootsa
BOOTSA_CFG = endstation_ax7101_1x1_tdm8
BOOTSA_FW = ../../../sw/firmware/milan_baremetal/milan_baremetal.c
CC ?= cc
bootsa-build: ltn_rom.hex ucode.hex $(GEN_ALL)
	python3 ../../../sw/builder/endstation_builder.py ../../../configs/$(BOOTSA_CFG).yaml -o $(BOOTSA_MDIR)/aem-build
	python3 ../../../avdecc/gen_aemi_image.py --overlay $(BOOTSA_MDIR)/aem-build/$(BOOTSA_CFG)/aem_overlay.json --line-bytes 576 -o $(BOOTSA_MDIR)/aemi.bin
	python3 gen_boot_fw.py --firmware $(BOOTSA_FW) --build $(BOOTSA_MDIR)/aem-build/$(BOOTSA_CFG) \
	  --clk-hz 2000000 --out $(BOOTSA_MDIR)/boot
	$(CC) -std=gnu11 -O1 -Wall -Wextra -Werror -c $(BOOTSA_MDIR)/boot/boot_fw.c -o $(BOOTSA_MDIR)/boot/boot_fw.o
	$(VERILATOR) $(SHAPE_AX1x1) $(GPTP_ON_VFLAGS) --Mdir $(BOOTSA_MDIR) \
	  -GMILAN_CLK_FREQ_HZ=2000000 -GGPTP_PHC_TICK_NS_P=8 \
	  -GGPTP_UCODE_HEX_P='"$(BOOTSA_MDIR)/boot/gptp_ucode.hex"' \
	  -CFLAGS "-I$(abspath $(BOOTSA_MDIR))/boot -Wall -Wextra" -LDFLAGS "$(abspath $(BOOTSA_MDIR))/boot/boot_fw.o" \
	  bootsa_probes.vlt $(SRCS) sim_boot_sa.cpp -o Vmilan_dp_bootsa

bootsa: bootsa-build
	./$(BOOTSA_MDIR)/Vmilan_dp_bootsa

# #839's negative controls: bootsa_mutants.py's banner lists them. An explicit
# campaign outside the sweep, like crflic-mutants.
bootsa-mutants: bootsa
	python3 bootsa_mutants.py

# issue #358: THE SAME LEG WITH THE BOARD LATENCY CORRECTIONS ON. The `gptp`
# target above leaves both constants at their zero defaults and therefore
# grades the UNCORRECTED stamps bit for bit; this one elaborates non-zero,
# UNEQUAL values and requires each stamp to move by exactly its own one. The
# pair being unequal is the point: a summed measurement cannot tell a swap
# from a correct split, and the initiator's published mean delay - which is
# all the bench instrument can see - is exactly such a sum.
#
# Each -D is set from the SAME variable as its -G, the discipline the AX
# geometry above already uses, so the expectation the harness grades against
# and the constant the gateware applies are one number and not two.
# Deliberately NOT the product values: 656/219 differ by a factor near three
# and a defect that scaled both by the same ratio would still land inside a
# window sized for them, while 296/104 are small, coprime and unrelated to
# any figure in the RTL.
#
# This leg also runs the Arty config's image (gptp_lat_ucode.hex, #843), so
# it grades clockAccuracy 0xFE on the wire where `gptp` grades 0x22. No
# check of this leg depends on our clockAccuracy otherwise: every peer
# Announce is decided on priority1 first.
GPTP_LAT_ING = 296
GPTP_LAT_EGR = 104
gptp-lat: build-gptp-lat
	$(MAKE) --no-print-directory exec-gptp-lat

build-gptp-lat: ltn_rom.hex ucode.hex gptp_lat_ucode.hex $(GEN_ALL)
	$(VERILATOR) $(SHAPE_AX1x1) $(GPTP_ON_VFLAGS) --Mdir obj_gptplat \
	  -GMILAN_CLK_FREQ_HZ=2000000 -GGPTP_PHC_TICK_NS_P=8 \
	  -GGPTP_INGRESS_LAT_NS_P=$(GPTP_LAT_ING) \
	  -GGPTP_EGRESS_LAT_NS_P=$(GPTP_LAT_EGR) \
	  -GGPTP_UCODE_HEX_P='"gptp_lat_ucode.hex"' \
	  -CFLAGS "-DGPTP_LAT_ING_TB=$(GPTP_LAT_ING) -DGPTP_LAT_EGR_TB=$(GPTP_LAT_EGR) -DGPTP_CLOCK_ACCURACY_TB=$(GPTP_LAT_ACCURACY) -Wall -Wextra" \
	  gptp_arbiter_probes.vlt $(SRCS) sim_gptp.cpp -o Vmilan_dp_gptplat

exec-gptp-lat:
	./obj_gptplat/Vmilan_dp_gptplat

# Focused ownerless boundary: the same 1x1 harness used by the broad suite,
# with the gPTP product plane structurally absent and every legacy write inert.
# Its build alone, into OPTOFF_MDIR, is what ../milan_dp_gm_steps/
# gmstep_mutants.py rebuilds with a MUTATED datapath (DP_SRC) for its
# option-off controls (#602: a PHC-only re-base leaves mr and MEDIA_RESET
# unchanged).
OPTOFF_MDIR ?= obj_dir
option-off-build: ltn_rom.hex ucode.hex gptp_ucode.hex $(GEN_ALL)
	$(VERILATOR) $(SHAPE_1x1) $(DP_VFLAGS) $(call in0_fmt_cflags,$(SHAPE_1x1_F)) --Mdir $(OPTOFF_MDIR) $(SRCS) $(CPP) -o Vmilan_dp_sim

option-off: option-off-build
	./$(OPTOFF_MDIR)/Vmilan_dp_sim

# First eight-channel datapath baseline, without the ten unrelated elaborations.
# VERILATOR_JOBS bounds compilation without changing model parameters.
ax1x1: ltn_rom.hex ucode.hex $(GEN_CSR) $(SHAPE_AX1_F)
	$(AX1X1_BUILD)
	./obj_ax1x1/Vmilan_dp_ax1x1

# Physical-rate integration: no compressed diagnostics, holdover or PP timers.
# A distinct image keeps the historical 2 MHz gptp leg byte-for-byte intact.
# Its rate is the contract clock, CPU_HZ in the recipe below, stated ONCE: it
# feeds the ROM generator, the -G that builds the gateware and the -D that
# tells the harness what it is driving. The recipe is run by its path, so no
# package on PYTHONPATH can stand in for it.
CLOCK_RECIPE = $(CURDIR)/../nvm_capture_cpu/recipe.py
AX_GPTP_HZ := $(shell python3 -I -c 'import runpy, sys; print(runpy.run_path(sys.argv[1])["CPU_HZ"])' $(CLOCK_RECIPE))
# TAKE THE STATUS, as for pp_srcs.py above: without it an unreadable recipe
# elaborates MILAN_CLK_FREQ_HZ from an empty string.
ifneq ($(.SHELLSTATUS),0)
$(error $(CLOCK_RECIPE) did not yield CPU_HZ; the AX 1x1 simulation clock could not be derived)
endif
AX_GPTP_ARGS =
AX_GPTP_JOBS = $(if $(filter 1 2 3,$(VERILATOR_JOBS)),$(VERILATOR_JOBS),4)
AX_GPTP_FLAGS = $(subst --build -j $(VERILATOR_JOBS),--build -j $(AX_GPTP_JOBS),$(filter-out -GCLKV_QTICK_CYC_P=4096 -GLDIAG_IVAL_CYC_P=256 -GDIAG_TICK_CYC_P=256,$(VFLAGS)))
# Model-preserving compiler optimization; physical clocks and timers stay above.
# Three-thread measurements did not establish a safe PR-shard budget.
AX_GPTP_FLAGS += -O3 --threads 1 -CFLAGS "-O3 -Wall -Wextra"
gptp_ax1x1_ucode.hex: $(GPTP_DIR)/ucode/gen_gptp_ucode.py Makefile $(CLOCK_RECIPE)
	python3 $< --clk-hz $(AX_GPTP_HZ) --mac 0x024b4c4b4c01 --p1 248 -o $@

ax1x1gptp-aemi:
	python3 ../../../sw/builder/endstation_builder.py ../../../configs/endstation_ax7101_1x1_tdm8.yaml -o obj_ax1x1gptp/aem-build
	python3 ../../../avdecc/gen_aemi_image.py --overlay obj_ax1x1gptp/aem-build/endstation_ax7101_1x1_tdm8/aem_overlay.json --line-bytes 576 -o obj_ax1x1gptp/aemi.bin

# the true-ratio leg alone (the presentation-law phases ride it), and its build
# alone for the mutation arm
aclk: ltn_rom.hex ucode.hex $(GEN_CSR) $(SHAPE_AX1_F)
	$(ACLK_BUILD)
	./obj_aclk/Vmilan_dp_aclk

aclk-build: ltn_rom.hex ucode.hex $(GEN_CSR) $(SHAPE_AX1_F)
	$(ACLK_BUILD)

# #1245: the same program on the Arty 1x1 shape, which has the I2S DAC and a channel map that reaches it
DAC_MDIR ?= obj_dac
dac-build: ltn_rom.hex ucode.hex $(GEN_CSR) $(SHAPE_1x1_F)
	$(VERILATOR) aclk_probes.vlt $(SHAPE_1x1) $(GPTP_OFF_VFLAGS) $(call in0_fmt_cflags,$(SHAPE_1x1_F)) \
	  --Mdir $(DAC_MDIR) $(SRCS) sim_aclk.cpp -o Vmilan_dp_dac

dac: dac-build
	./$(DAC_MDIR)/Vmilan_dp_dac --dac-only

.PHONY: render-csr-controls
render-csr-controls: aclk-build
	python3 render_csr_controls.py

crflic: ltn_rom.hex ucode.hex $(GEN_CSR) $(SHAPE_AX1_F)
	$(CRFLIC_BUILD)
	./$(CRFLIC_MDIR)/Vmilan_dp_crflic

crflic-build: ltn_rom.hex ucode.hex $(GEN_CSR) $(SHAPE_AX1_F)
	$(CRFLIC_BUILD)

tspec8: tspec8-build
	./$(TSPEC8_MDIR)/Vmilan_dp_tspec8

tspec8-build: ltn_rom.hex ucode.hex $(GEN_CSR) $(SHAPE_8x8_F)
	$(TSPEC8_BUILD)

sidmove: sidmove-build
	./$(SIDMOVE_MDIR)/Vmilan_dp_sidmove

sidmove-build: ltn_rom.hex ucode.hex $(GEN_CSR) $(SHAPE_AX1_F)
	$(SIDMOVE_BUILD)

sidmove8: sidmove8-build
	./$(SIDMOVE8_MDIR)/Vmilan_dp_sidmove8

sidmove8-build: ltn_rom.hex ucode.hex $(GEN_CSR) $(SHAPE_8x8_F)
	$(SIDMOVE8_BUILD)

# An EXPLICIT campaign, never a raised deadline (docs/testing/TESTING.md):
# Six additional elaborations remove ACTIVE or the real grant at each
# consumer, and two more (#774) give every source talker 0's TSpec, one per
# shape. One more (#851, processor #214) builds a copy of the processor whose
# SRP intake takes every push twice and whose encoder never merges, and five
# more (#883, processor #216) build copies with its MRP Applicant and LeaveAll
# defects. Their cost is outside the default sweep's stated margin.
crflic-mutants: crflic tspec8
	python3 crflic_mutants.py

notify-build: ltn_rom.hex ucode.hex $(GEN_CSR) $(SHAPE_AX1_F)
	$(NOTIFY_BUILD)

notify: notify-build
	./$(NOTIFY_MDIR)/Vmilan_dp_notify

# An EXPLICIT campaign like crflic-mutants: sixteen more elaborations and
# nineteen runs of the timed leg, outside the sweep's deadline.
gsi-mutants: notify
	python3 gsi_mutants.py

# ...and the #653 [UNB] section's: five more elaborations and six runs of
# the timed leg, outside the sweep's deadline.
unb-mutants: notify
	python3 unb_mutants.py

# #658 (see DYNMAP_BUILD); `run` builds and runs the same leg.
dynmap-build: ltn_rom.hex ucode.hex $(GEN_CSR) $(SHAPE_AX1_F)
	$(DYNMAP_BUILD)

dynmap: dynmap-build
	$(abspath $(DYNMAP_MDIR))/Vmilan_dp_dynmap

# #1154 (see DRAIN_BUILD); `run` builds and runs the same leg.
drain-build: ltn_rom.hex ucode.hex $(GEN_CSR) $(SHAPE_AX1_F)
	$(DRAIN_BUILD)

drain: drain-build
	$(abspath $(DRAIN_MDIR))/Vmilan_dp_drain

# #637 (see MAPREC_MP_BUILD); `run` builds and runs the same legs.
maprec8-build: ltn_rom.hex ucode.hex $(GEN_CSR) $(SHAPE_8x8_F)
	$(call MAPREC_MP_BUILD,$(SHAPE_8x8),$(MAPREC8_MDIR),8,Vmilan_dp_maprec8)

maprec8: maprec8-build
	$(abspath $(MAPREC8_MDIR))/Vmilan_dp_maprec8

maprec4-build: ltn_rom.hex ucode.hex $(GEN_CSR) $(SHAPE_4x4_F)
	$(call MAPREC_MP_BUILD,$(SHAPE_4x4),$(MAPREC4_MDIR),4,Vmilan_dp_maprec4)

maprec4: maprec4-build
	$(abspath $(MAPREC4_MDIR))/Vmilan_dp_maprec4

# An EXPLICIT campaign like gsi-mutants, outside the sweep's deadline: 125
# mutated elaborations, 99 of the dynmap leg (three against a processor copy,
# PP_DIR), 5 of maprec8, 2 of maprec4, 17 of the drain leg (nine against a
# backend copy, BACKEND_SRC, and three against a shadow copy, SHADOW_SRC) and
# one each of the two end-to-end legs it names (milan_dp_render's and
# capture_coherence's datapath leg), each leg with its clean control run.
# DYNMAP_MUTANT_JOBS mutants run at once (at most two of them building).
DYNMAP_MUTANT_JOBS ?= 1
dynmap-mutants: dynmap maprec8 maprec4 drain
	python3 dynmap_mutants.py --jobs $(DYNMAP_MUTANT_JOBS)

# Build once for the independent positive and failure-control runs.
ax1x1gptp ax1x1gptp-build: VERILATOR_JOBS = 4
ax1x1gptp-build: ax1x1gptp-aemi ltn_rom.hex ucode.hex gptp_ax1x1_ucode.hex $(GEN_CSR) $(SHAPE_AX1_F)
	$(VERILATOR) $(SHAPE_AX1x1) $(AX_GPTP_FLAGS) --Mdir obj_ax1x1gptp \
	  -GMILAN_CLK_FREQ_HZ=$(AX_GPTP_HZ) -GGPTP_PLANE_EN_P=1 \
	  -CFLAGS "-DMILAN_CLK_HZ_TB=$(AX_GPTP_HZ) -Wall -Wextra" \
	  -GGPTP_UCODE_HEX_P='"gptp_ax1x1_ucode.hex"' \
	  -GN_STREAMS=1 -GTALKER_WIRE_CHANS_P=$(AX_CHANS) \
	  -GAUDIO_IF_SLOTS_P=$(AX_SLOTS) -GAUDIO_IF_MASTER_P=1 \
	  -GLOOPBACK_P=1 -GI2SPB_P=$(AX_I2SPB) -GLPF_P=0 \
	  ax1x1gptp_probes.vlt $(SRCS) sim_ax1x1gptp.cpp -o Vmilan_dp_ax1x1gptp
	sha256sum obj_ax1x1gptp/Vmilan_dp_ax1x1gptp gptp_ax1x1_ucode.hex obj_ax1x1gptp/aemi.bin

ax1x1gptp: ax1x1gptp-build
	/usr/bin/time -f "wall_clock_seconds=%e process_exit_status=%x" ./obj_ax1x1gptp/Vmilan_dp_ax1x1gptp $(AX_GPTP_ARGS)

# Preserve the original long windows outside the default sweep.
ax1x1gptp-extended: AX_GPTP_ARGS = --extended
ax1x1gptp-extended: ax1x1gptp

# One inventory owns default execution and CI selection.
COUNTER_CASES = counters-1 counters-8 counters-1-frames counters-8-frames
PREFIX_CASES = gptp gptp-lat $(COUNTER_CASES)
ORDINARY_CASES = base notify crflic tspec8 sidmove sidmove8 dynmap nxn nxndv nxn8 nxn4c nolpf prune ax1x1 aclk maprec8 maprec4 drain split bootsa qseam qseam8 qseamgm
SUFFIX_CASES = refusals render-mutants
CASE_COMMAND_render-mutants = python3 -c 'import sys; import render_mutants as r; sys.exit(r.main(r.PhaseLog(stream=sys.stderr)))'
$(foreach case,$(COUNTER_CASES),$(eval RECEIPT_$(case) = result-stdout))
RECEIPT_render-mutants = tally-stdout
RUN_CASES = $(PREFIX_CASES) $(ORDINARY_CASES) $(SUFFIX_CASES)
CASE_OPTIONS_base = ./obj_dir/Vmilan_dp_sim
CASE_OPTIONS_notify = --banner "---- Milan 5.4.5 notifications and the \#508 GET_STREAM_INFO seam, TIMED on the compressed processor timebase ----" ./$(NOTIFY_MDIR)/Vmilan_dp_notify
CASE_OPTIONS_crflic = --banner "---- \#530 CRF talker licence and per-type LeaveAll, TIMED on one compressed grid ----" ./$(CRFLIC_MDIR)/Vmilan_dp_crflic
CASE_OPTIONS_sidmove = --banner "---- processor \#202: the Stream ID move after a MAAP conflict on the wire, the shipping shape, TIMED on the crflic grid ----" ./$(SIDMOVE_MDIR)/Vmilan_dp_sidmove
CASE_OPTIONS_sidmove8 = --banner "---- processor \#202: the Stream ID move on the wire, two AAF talkers of the 8x8 shape, a TCTX uid named ----" ./$(SIDMOVE8_MDIR)/Vmilan_dp_sidmove8
CASE_OPTIONS_tspec8 = --banner "---- \#774 per-source TSpec MaxFrameSize on the AX 8x8 shape, TIMED on the crflic grid ----" ./$(TSPEC8_MDIR)/Vmilan_dp_tspec8
CASE_OPTIONS_dynmap = --banner "---- \#658 the power-on audio maps, Milan 5.4.2.7 and a restored format ----" ./$(DYNMAP_MDIR)/Vmilan_dp_dynmap
CASE_OPTIONS_maprec8 = --banner "---- \#637 the map records across the 8x8 shape's eight output ports ----" ./$(MAPREC8_MDIR)/Vmilan_dp_maprec8
CASE_OPTIONS_maprec4 = --banner "---- \#637 the map records across the 4x4 shape's four input ports ----" ./$(MAPREC4_MDIR)/Vmilan_dp_maprec4
CASE_OPTIONS_drain = --banner "---- the map writer's abandoned write, ended by the backend's starved-write bound ----" ./$(DRAIN_MDIR)/Vmilan_dp_drain
CASE_OPTIONS_nxn = ./obj_nxn/Vmilan_dp_nxn
CASE_OPTIONS_nxndv = --banner "---- the DIVERGENT shape: input row 1 declares the 96 kHz base ----" ./obj_nxndv/Vmilan_dp_nxndv
CASE_OPTIONS_nxn8 = ./obj_nxn8/Vmilan_dp_nxn8
CASE_OPTIONS_nxn4c = --banner "---- the shipping Arty shape: 4 streams x 4 wire channels ----" ./obj_nxn4c/Vmilan_dp_nxn4c
CASE_OPTIONS_nolpf = --banner "---- LPF_P=0 (pruned render tap, the ax7101 shipping shape) ----" ./obj_nolpf/Vmilan_dp_nolpf
CASE_OPTIONS_prune = --banner "---- all six tier-1 blocks pruned ----" ./obj_prune/Vmilan_dp_prune
CASE_OPTIONS_ax1x1 = --banner "---- THE SHIPPING ALINX SHAPE: 1 stream x 8 wire channels, TDM8 master ----" ./obj_ax1x1/Vmilan_dp_ax1x1
CASE_OPTIONS_aclk = --banner "---- the same shape at the TRUE clk_audio ratio (391/1591) ----" ./obj_aclk/Vmilan_dp_aclk
CASE_OPTIONS_split = --banner "---- \#665: the split placement's control path, KL_mbx through KL_mbx_cdc to the CTRL_SPLIT_P = 1 datapath ----" ./$(SPLIT_MDIR)/Vmilan_dp_split
CASE_OPTIONS_bootsa = --banner "---- \#839 every frame from reset carries the station MAC, through milan_init()'s own boot order ----" ./$(BOOTSA_MDIR)/Vmilan_dp_bootsa
CASE_OPTIONS_qseam = --banner "---- the answer windows at their seam, clock by clock, on the shipping AX7101 shape ----" ./$(QSEAM_MDIR)/Vmilan_dp_qseam
CASE_OPTIONS_qseam8 = --banner "---- the answer windows at their seam, clock by clock, on the 8x8 shape ----" ./$(QSEAM8_MDIR)/Vmilan_dp_qseam8
CASE_OPTIONS_qseamgm = --banner "---- the answer windows at their seam across a grandmaster change, the gPTP plane on ----" ./$(QSEAMGM_MDIR)/Vmilan_dp_qseamgm

# Keep the original ordered build and bounded simulation phases.
# Each selected CI invocation prepares shared inputs before building cases.
run: ci-prepare
	$(MAKE) --no-print-directory $(addprefix run-,$(PREFIX_CASES))
	$(foreach case,$(ORDINARY_CASES),$(MAKE) --no-print-directory build-$(case) &&) true
	@exec python3 sim_pool.py --jobs="$(SIM_JOBS)" $(foreach case,$(ORDINARY_CASES),$(or $(CASE_OPTIONS_$(case)),$(error ordinary case $(case) has no CASE_OPTIONS_$(case))))
	$(MAKE) --no-print-directory run-refusals
	python3 render_mutants.py

ci-prepare: stack-pin ltn_rom.hex ucode.hex gptp_ucode.hex gptp_lat_ucode.hex $(GEN_ALL) $(SHAPE_DV_F)

ci-receipts:
	@$(foreach case,$(RUN_CASES),printf '%s\t%s\n' '$(case)' '$(or $(RECEIPT_$(case)),tally)';)

.PHONY: $(addprefix run-,$(RUN_CASES))
$(addprefix run-,$(RUN_CASES)): run-%: build-%
	$(MAKE) --no-print-directory exec-$*

.PHONY: ci-list ci-receipts ci-prepare $(addprefix build-,$(RUN_CASES)) $(addprefix exec-,$(RUN_CASES))
ci-list:
	@printf '%s\n' $(RUN_CASES)

build-base: stack-pin ltn_rom.hex ucode.hex gptp_ucode.hex $(GEN_ALL) $(SHAPE_DV_F)
	$(VERILATOR) $(SHAPE_1x1) $(DP_VFLAGS) $(call in0_fmt_cflags,$(SHAPE_1x1_F)) $(SRCS) $(CPP) -o Vmilan_dp_sim

exec-base:
	./obj_dir/Vmilan_dp_sim

build-nxn: stack-pin ltn_rom.hex ucode.hex gptp_ucode.hex $(GEN_ALL) $(SHAPE_DV_F)
	$(VERILATOR) $(SHAPE_4x4) $(DP_VFLAGS) --Mdir obj_nxn -GN_STREAMS=4 $(SRCS) sim_nxn.cpp -o Vmilan_dp_nxn

exec-nxn:
	./obj_nxn/Vmilan_dp_nxn

# the divergent-shape leg: arty_4x4's entity with input row 1 declaring the
# 96 kHz base - same channel count as row 0, so the ONLY discriminator is
# the base, which is precisely what a row-0 lookup regression would miss
build-nxndv: stack-pin ltn_rom.hex ucode.hex gptp_ucode.hex $(GEN_ALL) $(SHAPE_DV_F)
	$(VERILATOR) $(SHAPE_DV) $(DP_VFLAGS) --Mdir obj_nxndv -GN_STREAMS=4 -CFLAGS "-DNSTREAMS_TB=4 -DDIVERGENT_TB=1 -I$(CURDIR)/gen_divergent -Wall -Wextra" $(SRCS) sim_nxn.cpp -o Vmilan_dp_nxndv

exec-nxndv:
	./obj_nxndv/Vmilan_dp_nxndv

# obj_nxn8 is the ONLY leg that elaborates the task #65 loopback lane
# (-GLOOPBACK_P=1, paired with -DLOOPBACK_TB so the C++ side knows which
# gateware it is driving). The other two sim_nxn legs run with the lane OFF
# and pin the other half of the contract - a mapped loopback slot is silent
# by construction when the parameter did not build the bucket, which is why
# the builder may not point a power-on mapping at one.
# -DLB_SEQ_FIXED: the 0x0036 loop-source paced-replay law is IN - [T68]
# asserts zero dup / zero skip / whole-ramp / clean tail instead of the
# pre-fix stair signature.
# NXN8_MDIR is overridable so fan-stop-plants builds this leg on a planted
# datapath (DP_SRC) beside the clean one.
NXN8_MDIR ?= obj_nxn8
build-nxn8: stack-pin ltn_rom.hex ucode.hex gptp_ucode.hex $(GEN_ALL) $(SHAPE_DV_F)
	$(VERILATOR) $(SHAPE_8x8) $(DP_VFLAGS) --Mdir $(NXN8_MDIR) -GN_STREAMS=8 -GLOOPBACK_P=1 -CFLAGS "-DNSTREAMS_TB=8 -DAX8X8_TB=1 -DLOOPBACK_TB=1 -DLB_SEQ_FIXED=1 -Wall -Wextra" $(SRCS) sim_nxn.cpp -o Vmilan_dp_nxn8

exec-nxn8:
	./obj_nxn8/Vmilan_dp_nxn8

# THE SHIPPING ARTY SHAPE, and until 2026-07-30 nothing in the suite
# elaborated it. obj_nxn above builds endstation_arty_4x4's ENTITY (4 streams)
# but leaves TALKER_WIRE_CHANS_P at its default 2, so every leg ran with the
# framer width equal to the TSpec shadow's reset value - and a disagreement
# between those two is invisible when they are the same number. The board
# builds --talker-wire-chans 4 over the TDM8+I2S blend (AUDIO_IF_SLOTS_P=8,
# master, I2S pair at slot 0), which is what these -G flags name. The
# from-reset TSpec bite in sim_nxn.cpp only has teeth here: it compares the
# declared MaxFrameSize against the emitted MSDU, and at width 2 both sides
# agree even with the defect present.
build-nxn4c: stack-pin ltn_rom.hex ucode.hex gptp_ucode.hex $(GEN_ALL) $(SHAPE_DV_F)
	$(VERILATOR) $(SHAPE_4x4) $(DP_VFLAGS) --Mdir obj_nxn4c -GN_STREAMS=4 \
	  -GTALKER_WIRE_CHANS_P=4 -GAUDIO_IF_SLOTS_P=8 -GAUDIO_IF_MASTER_P=1 \
	  -GAUDIO_IF_I2S_PAIR_P=1 $(SRCS) sim_nxn.cpp -o Vmilan_dp_nxn4c

exec-nxn4c:
	./obj_nxn4c/Vmilan_dp_nxn4c

# LPF_P=0 is the SPENT area lever (docs/design/AREA_BUDGET.md): the
# ax7101 shipping argv carries --no-render-lpf, so the pruned shape is a
# SHIPPING shape and has to be in the suite. The claim being proved is
# "no digital acceptance surface moves" - so this leg runs the SAME
# self-checking harness, unchanged, and every check must give the same
# answer. It does not merely elaborate: it re-runs the whole legacy leg.
build-nolpf: stack-pin ltn_rom.hex ucode.hex gptp_ucode.hex $(GEN_ALL) $(SHAPE_DV_F)
	$(VERILATOR) $(SHAPE_1x1) $(DP_VFLAGS) $(call in0_fmt_cflags,$(SHAPE_1x1_F)) --Mdir obj_nolpf -GLPF_P=0 $(SRCS) $(CPP) -o Vmilan_dp_nolpf

exec-nolpf:
	./obj_nolpf/Vmilan_dp_nolpf

# obj_prune is the OTHER direction: all six tier-1 blocks pruned at once, on a
# dedicated harness that proves the inert values are STRUCTURAL zeros rather
# than not-armed-yet zeros. The two legs answer different questions and both
# stay.
build-prune: stack-pin ltn_rom.hex ucode.hex gptp_ucode.hex $(GEN_ALL) $(SHAPE_DV_F)
	$(VERILATOR) $(SHAPE_1x1) $(DP_VFLAGS) $(call in0_fmt_cflags,$(SHAPE_1x1_F)) --Mdir obj_prune $(PRUNE_G) $(SRCS) sim_prune.cpp -o Vmilan_dp_prune

exec-prune:
	./obj_prune/Vmilan_dp_prune

# THE SHIPPING ALINX SHAPE, byte for byte the cfg_ax7101 argv in
# sw/litex/build.sh: 1 stream, 8 wire channels off a TDM8 MASTER front end,
# the loopback lane backed, I2S playback and the render LPF both PRUNED.
# Every one of those had desk coverage on its
# own; the combination - which is the only combination that ever reaches a
# board - had none, and three defects were living in it.
build-ax1x1: stack-pin ltn_rom.hex ucode.hex gptp_ucode.hex $(GEN_ALL) $(SHAPE_DV_F)
	$(AX1X1_BUILD)

exec-ax1x1:
	./obj_ax1x1/Vmilan_dp_ax1x1

# THE SAME SHIPPING SHAPE, CLOCKED HONESTLY. Every other leg toggles
# clk_audio_i/clk_tdm_i 1:1 with axis_clk, so the 391/1591 divider plan that
# puts the TDM word clock -10.6393 ppm from the AAF packet grid does not exist
# anywhere in the tree and the ALIGNMENT requirement cannot be observed. This
# leg drives the true ratio and measures the drift RATE (waiting for a whole
# sample of slip would be 195,815,385 axis cycles). Kept a SEPARATE binary
# rather than an #ifdef through sim_nxn's 380-odd checks: none of those care
# about the audio clock's rate, and re-clocking them to find out would be a
# large blast radius for no gain.
build-aclk: stack-pin ltn_rom.hex ucode.hex gptp_ucode.hex $(GEN_ALL) $(SHAPE_DV_F)
	$(ACLK_BUILD)

# #972: THE LINK FROM RESET (sim_link_reset.cpp). milan_datapath at
# CTRL_SPLIT_P = 1 with the gPTP plane at its product default, at both shipping
# shapes, its link input the SoC's link-status word at the reset
# sw/litex/mac_link_status.py gives the split with an MDIO pair (LINKRESET_PY,
# overridable so linkreset_plants.py runs a planted copy), the PHY's link
# retained. Each shape runs published (the firmware's publication at 200 ms)
# and refused (none, a boot refused before the PHY poll arms); linkreset-plants
# plants a premature qualification, the word's reset at link up, and requires
# the check to fail on each shape. Outside the hosted case inventory: run it by
# name. Each shape takes the parameters the split SoC's export hands its
# milan_datapath instance (milan_soc.py from the config's soc_params.json),
# but the clock: the fabric clock is compressed to LINKRESET_CLK_HZ, the
# gPTP plane's image generated for it (2 MHz, the gptp leg's, is too short a
# period for the 8x8 talker's fixed delay, Milan v1.2 5.3.7.6). The #1032
# parameters are the builder's own statement of the export under the deferred
# GMII/MII live switch (#1058; linkreset_export.py): both latency pairs, the plane's switch and the REBOOT
# drain's bounds at the MAC's slowest rate.
LINKRESET_PY ?= ../../../sw/litex/mac_link_status.py
LINKRESET_CONFIG_1X1 = ../../../configs/endstation_ax7101_1x1_tdm8.yaml
LINKRESET_CONFIG_8X8 = ../../../configs/endstation_ax7101_8x8.yaml
# A refused or empty export stops the build with its refusal: $(shell) drops the exit status, and a model built
# without these flags would run on milan_datapath's defaults, not the image's (linkreset_export.py's contract).
LINKRESET_EXPORT = $(call LINKRESET_CHECKED,$(shell python3 -B linkreset_export.py $(1) $(2) || echo EXPORT-REFUSED),$(1) $(2))
LINKRESET_CHECKED = $(if $(filter EXPORT-REFUSED,$(1))$(if $(strip $(1)),,empty),$(error linkreset: \
  linkreset_export.py $(2) refused or stated nothing; no model is built without the export's flags),$(1))
LINKRESET_COMMON_G = -GAUDIO_IF_MASTER_P=1 -GI2SPB_P=0 -GLPF_P=0 -GTALKER_WIRE_CHANS_P=8
LINKRESET_1X1_G = $(LINKRESET_COMMON_G) -GN_STREAMS=1 -GAUDIO_IF_SLOTS_P=8 -GAUDIO_IF_RENDER_SLOTS_P=8 \
  -GLOOPBACK_P=1 -GAUDIO_IF_CLK_HZ_P=24576000 $(call LINKRESET_EXPORT,$(LINKRESET_CONFIG_1X1),--params)
LINKRESET_8X8_G = $(LINKRESET_COMMON_G) -GN_STREAMS=8 -GAUDIO_IF_SLOTS_P=32 -GDPROBES_P=0 -GLTAP_P=0 \
  -GAUDIO_IF_CLK_HZ_P=98304000 -GAUDIO_MMCM_DIV_P=44 $(call LINKRESET_EXPORT,$(LINKRESET_CONFIG_8X8),--params)
LINKRESET_CLK_HZ = 10000000
LINKRESET_WORD = $(shell python3 -B $(LINKRESET_PY) gmii 1 | cut -d' ' -f2)
LINKRESET_MDIR ?= obj_linkreset
# the publication after the plane's boot cadence (1200 ms), whose Pdelay_Req a
# link qualified from reset sends, and the window past the publication's own
LINKRESET_PUBLISH_MS = 1500
LINKRESET_WINDOW_MS = 1600
LINKRESET_PLAT = $(abspath ../../../sw/firmware/ctrl/plat)
define LINKRESET_BUILD
mkdir -p $(LINKRESET_MDIR)_$(2)/policy
python3 -B $(LINKRESET_PLAT)/ctrl_plat_gen.py policy $(5) -o $(LINKRESET_MDIR)_$(2)/policy/ctrl_plat_policy_gen.h
python3 -B gen_gptp_leg_ucode.py $(5) -o $(LINKRESET_MDIR)_$(2)/gptp_ucode.hex --clk-hz $(LINKRESET_CLK_HZ)
$(VERILATOR) linkreset_probes.vlt $(1) $(GPTP_ON_VFLAGS) --Mdir $(LINKRESET_MDIR)_$(2) \
  -GCTRL_SPLIT_P=1 -GMILAN_CLK_FREQ_HZ=$(LINKRESET_CLK_HZ) -GGPTP_PHC_TICK_NS_P=8 $(4) \
  -GGPTP_UCODE_HEX_P=\"$(abspath $(LINKRESET_MDIR)_$(2)/gptp_ucode.hex)\" \
  -CFLAGS "-DLINKRESET_POINT=$(3) -DLINKRESET_CLK_HZ=$(LINKRESET_CLK_HZ)u -I$(LINKRESET_PLAT) \
  -I$(abspath $(LINKRESET_PLAT)/../hal) -I$(LINKRESET_PLAT)/litex_vexii \
  -I$(abspath $(LINKRESET_MDIR)_$(2)/policy) -Wall -Wextra $(6)" \
  $(SRCS) sim_link_reset.cpp $(LINKRESET_PLAT)/ctrl_plat_csr.c -o Vmilan_dp_linkreset
endef
.PHONY: linkreset build-linkreset-1x1 build-linkreset-8x8 exec-linkreset linkreset-plants
build-linkreset-1x1: ltn_rom.hex ucode.hex $(GPTP_LEG_GEN) $(GEN_ALL)
	$(call LINKRESET_BUILD,$(SHAPE_AX1x1),1x1,1,$(LINKRESET_1X1_G),$(LINKRESET_CONFIG_1X1),$(call LINKRESET_EXPORT,$(LINKRESET_CONFIG_1X1),--defines))
build-linkreset-8x8: ltn_rom.hex ucode.hex $(GPTP_LEG_GEN) $(GEN_ALL)
	$(call LINKRESET_BUILD,$(SHAPE_8x8),8x8,8,$(LINKRESET_8X8_G),$(LINKRESET_CONFIG_8X8),$(call LINKRESET_EXPORT,$(LINKRESET_CONFIG_8X8),--defines))
exec-linkreset:
	@test -n "$(LINKRESET_WORD)" || { echo "linkreset: no reset from $(LINKRESET_PY)"; exit 2; }
	set -e; for s in 1x1 8x8; do \
	  ./$(LINKRESET_MDIR)_$$s/Vmilan_dp_linkreset --word-reset $(LINKRESET_WORD) --publish-ms $(LINKRESET_PUBLISH_MS) \
	    --window-ms $(LINKRESET_WINDOW_MS); \
	  ./$(LINKRESET_MDIR)_$$s/Vmilan_dp_linkreset --word-reset $(LINKRESET_WORD) --publish-ms 0 \
	    --window-ms $(LINKRESET_WINDOW_MS); done
linkreset: build-linkreset-1x1 build-linkreset-8x8
	$(MAKE) --no-print-directory exec-linkreset
linkreset-plants: build-linkreset-1x1 build-linkreset-8x8
	python3 -B linkreset_plants.py --publish-ms $(LINKRESET_PUBLISH_MS) --window-ms $(LINKRESET_WINDOW_MS)

# #1032: THE SPEED SWITCH (sim_link_reset.cpp --speed-switch), on the linkreset
# models of both shapes: the export's pairs, GMII's and the 100 Mb/s one,
# distinct, so a pair read from the wrong shape fails by name. GPTP_LAT and the
# shadow's ingress correction after each publication of 1000 Mb/s up, down,
# 100 Mb/s up, down, then 1000 Mb/s up and down twice, one down with its speed
# field a cycle before its link bit and one a cycle after; the shape held
# across each down.
# speedswitch-plants plants the switch's defects in place (the datapath's shape
# and pair select, the shadow's ingress select and its shape input) and
# requires each to fail its check on the 1x1 model.
.PHONY: speedswitch speedswitch-plants
speedswitch: build-linkreset-1x1 build-linkreset-8x8
	@test -n "$(LINKRESET_WORD)" || { echo "speedswitch: no reset from $(LINKRESET_PY)"; exit 2; }
	set -e; for s in 1x1 8x8; do \
	  ./$(LINKRESET_MDIR)_$$s/Vmilan_dp_linkreset --word-reset $(LINKRESET_WORD) --speed-switch 1; done
speedswitch-plants:
	python3 -B speedswitch_plants.py

# #1137: THE GATE THROUGH A RECOVERY (sim_link_reset.cpp --gate-reinit), on
# its own 1x1 model of the shipping AX7101 export (no live switch): its MAC's
# figures from the builder's statement (../adp_tx/gate_export.py, the clock
# the leg's), the lower-frame gate at its product default (MAC_GATE_P = 1),
# and a MAC that sends each frame for its line time at 1000 Mb/s, flips
# i_ethtxend_tgl on its last octet and loses what the link guard's reset
# holds. A manual reinit runs twice, a firmware frame offered as its eth_rst
# phase starts and one whole at the boundary late in the phase after it: no
# lower frame enters the MAC inside the reset, and each frame leaves promptly
# after it with no lost frame reported. A third offers more control frames
# than the frame FIFO holds: every one leaves after the reset, and no merge
# behind the gate reports the reset's hold as a stall.
GATEREINIT_PUBLISH_MS = 20
GATEREINIT_EXPORT = $(shell python3 -B ../adp_tx/gate_export.py $(LINKRESET_CONFIG_1X1) || echo EXPORT-REFUSED)
GATEREINIT_MAC_G = $(filter-out -GMILAN_CLK_FREQ_HZ=%,$(call LINKRESET_CHECKED,$(GATEREINIT_EXPORT),gate_export.py))
GATEREINIT_G = $(LINKRESET_COMMON_G) -GN_STREAMS=1 -GAUDIO_IF_SLOTS_P=8 -GAUDIO_IF_RENDER_SLOTS_P=8 \
  -GLOOPBACK_P=1 -GAUDIO_IF_CLK_HZ_P=24576000 $(GATEREINIT_MAC_G) -GMAC_GATE_P=1
.PHONY: gatereinit build-gatereinit gatereinit-plants
build-gatereinit: ltn_rom.hex ucode.hex $(GPTP_LEG_GEN) $(GEN_ALL)
	$(call LINKRESET_BUILD,$(SHAPE_AX1x1),gate1x1,1,$(GATEREINIT_G),$(LINKRESET_CONFIG_1X1),)
gatereinit: build-gatereinit
	@test -n "$(LINKRESET_WORD)" || { echo "gatereinit: no reset from $(LINKRESET_PY)"; exit 2; }
	./$(LINKRESET_MDIR)_gate1x1/Vmilan_dp_linkreset --word-reset $(LINKRESET_WORD) --gate-reinit 1 \
	  --publish-ms $(GATEREINIT_PUBLISH_MS)
# plants the datapath's wiring of the gate and of the watchdogs behind it in
# place, in a clean checkout, and requires each to fail its check
gatereinit-plants:
	python3 -B gatereinit_plants.py

# #665: THE SPLIT PLACEMENT'S CONTROL PATH. tb_split_top composes
# KL_mbx on its own clock, KL_mbx_cdc, two byte FIFOs and the datapath with
# CTRL_SPLIT_P = 1 at the shipping AX7101 shape, as milan_soc.py's split SoC
# does; sim_split.cpp reaches the datapath only through the contract's
# registers. Its own top, so the datapath's -G flags are not handed to it.
#
# #868: the same top at another shape and interface count, for the wire-timing
# harness (tb/verilator/ctrl_wire_timing). SPLIT_SHAPE names a generated config
# directory, SPLIT_STREAMS the datapath's streams at that shape, and SPLIT_IF
# KL_mbx's interfaces: past one, its package, top and header are the contract
# generator's variant (gen_mailbox.py --variant-interfaces), written into
# SPLIT_MDIR, and tb_split_top gives every interface past the first to the
# bench. The defaults are the shipping shape with one interface, the split
# leg's and the twin's own build, its command line unchanged. SPLIT_DP_DIR
# names a directory with a generated split_dp_params.svh, the datapath's whole
# parameter list, which then replaces the parameters below.
SPLIT_MDIR ?= obj_split
SPLIT_SHAPE ?= endstation_ax7101_1x1_tdm8
SPLIT_STREAMS ?= 1
SPLIT_IF ?= 1
SPLIT_DP_DIR ?=
SPLIT_VARIANT = $(SPLIT_MDIR)/mbx-if$(SPLIT_IF)
SPLIT_MBX = $(if $(filter 1,$(SPLIT_IF)),$(MBX_DIR),$(SPLIT_VARIANT))
# the datapath's sources with the variant's package in the place of the shipped one
SPLIT_DP_SRCS = $(SRCS:$(MBX_DIR)/KL_mbx_pkg.sv=$(SPLIT_MBX)/KL_mbx_pkg.sv)
CDC_SRC ?= $(MBX_DIR)/KL_mbx_cdc.sv
CDCW_SRC ?= $(MBX_DIR)/KL_mbx_cdc_window.sv
SPLIT_SRCS = $(MBX_DIR)/KL_mbx_ring.sv $(MBX_DIR)/KL_mbx_rx.sv \
       $(MBX_DIR)/KL_mbx_tx.sv $(MBX_DIR)/KL_mbx_evt.sv $(SPLIT_MBX)/KL_mbx.sv \
       $(CDCW_SRC) $(CDC_SRC) $(AXIS_DIR)/axis_async_fifo.v tb_split_top.sv
define SPLIT_BUILD
$(VERILATOR) +incdir+$(CFG_DIR)/$(SPLIT_SHAPE) $(filter-out -G% --top-module $(TOP),$(VFLAGS)) --top-module tb_split_top $(if $(SPLIT_DP_DIR),+define+SPLIT_DP_PARAMS +incdir+$(SPLIT_DP_DIR),-GREBOOT_HOLD_MS_P=2 \
  -GREBOOT_HOLD_MAX_MS_P=8) \
  $(if $(filter-out 1,$(SPLIT_STREAMS)),-GN_STREAMS_P=$(SPLIT_STREAMS) )--Mdir $(SPLIT_MDIR) \
  -CFLAGS "$(if $(filter-out 1,$(SPLIT_IF)),-I$(abspath $(SPLIT_VARIANT)) )-I$(CURDIR)/../../../sw/firmware/ctrl/mbx -I$(CURDIR)/../mbx -Wall -Wextra" \
  $(SPLIT_DP_SRCS) $(SPLIT_SRCS) sim_split.cpp -o Vmilan_dp_split
endef

# the variant's package, top and header, generated together (never into the tree)
$(SPLIT_VARIANT)/KL_mbx_pkg.sv: ../../../sw/mailbox/mailbox.yaml ../../../sw/mailbox/gen_mailbox.py
	python3 -B ../../../sw/mailbox/gen_mailbox.py --variant-interfaces $(SPLIT_IF) --out $(SPLIT_VARIANT)

build-split: stack-pin ltn_rom.hex ucode.hex gptp_ucode.hex $(GEN_ALL) $(SHAPE_DV_F) \
  $(if $(filter-out 1,$(SPLIT_IF)),$(SPLIT_VARIANT)/KL_mbx_pkg.sv)
	$(SPLIT_BUILD)

exec-split:
	./$(SPLIT_MDIR)/Vmilan_dp_split

# the leg runs once its binary has linked, in a make of its own, so a parallel
# make never starts it before the link or runs an old one mid-link (#665;
# split_parallel.py runs make -j8 split from a clean tree)
split: build-split
	$(MAKE) --no-print-directory exec-split

# the split leg's planted defects, each caught by the check it names
split-mutants: stack-pin ltn_rom.hex ucode.hex gptp_ucode.hex $(GEN_ALL) $(SHAPE_DV_F)
	python3 split_mutants.py

# the split crossing's structure: every KL_mbx_cdc crossing through a primitive
# (split_cdc_check.py), and every plant refused. It needs the pinned sv2v
# and Yosys, which not every hosted suite shard installs, so it is not a case.
split-cdc:
	python3 split_cdc_check.py --selftest

# THE ANSWER WINDOWS AT THEIR SEAM (sim_query_seam.cpp). The split datapath is
# the top, so the bench drives the four windows' ports clock by clock, with req
# held and the selector moved on the accepting edge as the all-fabric processor
# drives the same nets. The mailbox crossing never does that, so the split leg
# cannot reach the stale-beat window. Two shapes: the shipping AX7101 one and
# the 8x8, whose page walks differ. The page length comes from the shape's
# generated header, as IN0_FMT_TB does. QSEAM_MDIR and QSEAM8_MDIR are
# overridable so query_seam_plants.py builds a planted copy (DP_SRC) through
# this same recipe.
QSEAM_MDIR ?= obj_qseam
QSEAM8_MDIR ?= obj_qseam8
in_page = $(shell sed -n "s/.*ADP_DMAP_IN_PAGE_C *= *\([0-9]*\);.*/\1/p" $(1))
# $(1) shape include, $(2) its generated header, $(3) N_STREAMS, $(4) object dir, $(5) binary,
# $(6) the elaboration flags, $(7) further bench defines
define QSEAM_BUILD
$(VERILATOR) $(1) $(6) --Mdir $(4) -GCTRL_SPLIT_P=1 -GRXFILT_P=0 -GN_STREAMS=$(3) \
  -CFLAGS "-DQSEAM_N_STREAMS=$(3) -DQSEAM_IN_PAGE=$(call in_page,$(2)) $(7) -Wall -Wextra" \
  $(SRCS) sim_query_seam.cpp -o $(5)
endef

# The field helpers that bench drives the ports by (tb/common/packed_field.hpp), alone and first: their checks,
# then the same file with a constant entry the mask has, and two that must not compile: with an entry it has not, and
# with a port of the model one word short.
PACKED_CXX = $(CXX) -std=c++17 -Wall -Wextra packed_field_test.cpp
.PHONY: packed-field
packed-field:
	mkdir -p $(QSEAM_MDIR)
	$(PACKED_CXX) -o $(QSEAM_MDIR)/packed_field_test && $(abspath $(QSEAM_MDIR))/packed_field_test
	$(PACKED_CXX) -DPLANT_ENTRY=0 -o $(QSEAM_MDIR)/packed_field_test && $(abspath $(QSEAM_MDIR))/packed_field_test
	$(PACKED_CXX) -DPLANT_ENTRY=1 -fsyntax-only 2>&1 | grep -q "static assertion failed.*no such entry"
	$(PACKED_CXX) -DPLANT_SHORT=1 -fsyntax-only 2>&1 | grep -q "static assertion failed.*another size"

build-qseam: packed-field stack-pin ltn_rom.hex ucode.hex gptp_ucode.hex $(GEN_ALL) $(SHAPE_DV_F)
	$(call QSEAM_BUILD,$(SHAPE_AX1x1),$(SHAPE_AX1_F),1,$(QSEAM_MDIR),Vmilan_dp_qseam,$(DP_VFLAGS))

exec-qseam:
	./$(QSEAM_MDIR)/Vmilan_dp_qseam

build-qseam8: stack-pin ltn_rom.hex ucode.hex gptp_ucode.hex $(GEN_ALL) $(SHAPE_DV_F)
	$(call QSEAM_BUILD,$(SHAPE_8x8),$(SHAPE_8x8_F),8,$(QSEAM8_MDIR),Vmilan_dp_qseam8,$(DP_VFLAGS))

exec-qseam8:
	./$(QSEAM8_MDIR)/Vmilan_dp_qseam8

# The plane-on leg: the shipping shape elaborated as the gptp leg is (the plane
# on, the fabric clock compressed to 2 MHz so the plane's boot fits, the PHC at
# 8 ns), for what needs a grandmaster that changes. The station's own one from
# boot is an acquisition, which the datapath does not count. So a peer on the
# link (qseam_gptp_peer.hpp) wins once the port is asCapable, and its
# grandmaster is the change GET_AS_PATH, the two GSI change pulses and the
# AVB_INTERFACE event's grandmaster term are graded across.
QSEAMGM_MDIR ?= obj_qseamgm
build-qseamgm: stack-pin ltn_rom.hex ucode.hex gptp_ucode.hex $(GEN_ALL) $(SHAPE_DV_F)
	$(call QSEAM_BUILD,$(SHAPE_AX1x1),$(SHAPE_AX1_F),1,$(QSEAMGM_MDIR),Vmilan_dp_qseamgm,$(GPTP_ON_VFLAGS) \
	  -GMILAN_CLK_FREQ_HZ=2000000 -GGPTP_PHC_TICK_NS_P=8,-DQSEAM_GPTP_PLANE=1)

exec-qseamgm:
	./$(QSEAMGM_MDIR)/Vmilan_dp_qseamgm

.PHONY: qseam qseam-plants
qseam: build-qseam build-qseam8 build-qseamgm
	$(MAKE) --no-print-directory exec-qseam exec-qseam8 exec-qseamgm

# the seam bench's planted defects, each refused by exactly the checks it names
qseam-plants: stack-pin ltn_rom.hex ucode.hex gptp_ucode.hex $(GEN_ALL) $(SHAPE_DV_F)
	python3 -B query_seam_plants.py

# #665: THE TWO-PLACEMENT SIMULATION, the host-compiled firmware on the RTL
# mailbox. One stimulus (twin.hpp) runs on two halves at the
# shipping shape, and twin_compare.py compares what each MAC sent, protocol by
# protocol. The all-fabric half (twin_fabric.cpp) is milan_datapath at
# CTRL_SPLIT_P = 0, provisioned as milan_baremetal.c provisions it, its
# processor and KL_maap on a millisecond of TWIN_MS_CYC cycles (simulation
# only). The split half (twin_split.cpp) is tb_split_top with the platform
# firmware, built for the host by twin_fw.py, on KL_mbx's host port and the
# datapath's CSR window. Both datapaths elaborate alike apart from the
# placement: the receive filter pruned (the promiscuous posture
# configure_fabric() sets) and the gPTP plane off, as tb_split_top has them;
# neither takes the broad legs' -G compressions. MAAP's first range is pinned
# in both at TWIN_MAAP_PREFERRED (simulation only).
TWIN_MS_CYC ?= 1000
TWIN_MAAP_PREFERRED = 0x91e0f0000100
TWIN_CFG = ../../../configs/endstation_ax7101_1x1_tdm8.yaml
TWIN_FW ?= obj_twin_fw
TWIN_AF_MDIR ?= obj_twin_af
TWIN_SP_MDIR ?= obj_twin_sp
TWIN_OUT ?= obj_twin
TWIN_GFLAGS = -GRXFILT_P=0 -GGPTP_PLANE_EN_P=0
.PHONY: twin-fw build-twin-af exec-twin-af build-twin-sp exec-twin-sp build-twin twin twin-plants
TWIN_FW_CFLAGS = -DTWIN_IN0_FMT=0x$(call in0_fmt,$(SHAPE_AX1_F))ULL $$(cat $(TWIN_FW)/cflags)

TWIN_FW_ARGS ?=
twin-fw: stack-pin
	python3 -B twin_fw.py --config $(TWIN_CFG) --out $(TWIN_FW) --maap-preferred $(TWIN_MAAP_PREFERRED) $(TWIN_FW_ARGS)

$(TWIN_AF_MDIR)/aemi.bin: $(TWIN_CFG)
	python3 ../../../sw/builder/endstation_builder.py $(TWIN_CFG) -o $(TWIN_AF_MDIR)/aem-build
	python3 ../../../avdecc/gen_aemi_image.py --overlay $(TWIN_AF_MDIR)/aem-build/endstation_ax7101_1x1_tdm8/aem_overlay.json --line-bytes 576 -o $@

build-twin-af: twin-fw $(TWIN_AF_MDIR)/aemi.bin ltn_rom.hex ucode.hex gptp_ucode.hex $(GEN_ALL)
	$(VERILATOR) $(SHAPE_AX1x1) $(filter-out -G%,$(VFLAGS)) $(TWIN_GFLAGS) --Mdir $(TWIN_AF_MDIR) \
	  -GPP_TIM_DIV_US_P=1 -GPP_TIM_DIV_MS_P=$(TWIN_MS_CYC) -GMAAP_CLK_HZ_P=$(TWIN_MS_CYC)000 \
	  -CFLAGS "-DTWIN_MS_CYC=$(TWIN_MS_CYC) $(TWIN_FW_CFLAGS) -Wall -Wextra" -LDFLAGS "$(abspath $(TWIN_FW))/libtwinfw.a" \
	  $(SRCS) twin_fabric.cpp -o Vmilan_dp_twin_af

exec-twin-af:
	@mkdir -p $(TWIN_OUT)
	./$(TWIN_AF_MDIR)/Vmilan_dp_twin_af $(TWIN_AF_MDIR)/aemi.bin $(TWIN_OUT)/fabric.json

# #867: the split half's binary also runs the SRP transmit path (srptx.hpp,
# --srptx). The linker wraps lwSRP's boundary calls and the adapter's init, so
# the bench sees lwSRP's own output, its timers and its participants without an
# edit to the adapter; each wrapper passes straight through outside --srptx.
SRPTX_WRAPS = -Wl,--wrap=mrp_transmit,--wrap=mrp_rx,--wrap=mrp_port_configure,--wrap=shlan_timer_arm,--wrap=shlan_timer_tick,--wrap=srp_mbx_init
build-twin-sp: twin-fw ltn_rom.hex ucode.hex gptp_ucode.hex $(GEN_ALL)
	$(VERILATOR) twin_probes.vlt $(SHAPE_AX1x1) $(filter-out -G% --top-module $(TOP),$(VFLAGS)) --top-module tb_split_top \
	  --Mdir $(TWIN_SP_MDIR) -CFLAGS "$(TWIN_FW_CFLAGS) -Wall -Wextra" \
	  -LDFLAGS "$(SRPTX_WRAPS) $(abspath $(TWIN_FW))/libtwinfw.a" \
	  $(SRCS) $(SPLIT_SRCS) twin_split.cpp -o Vmilan_dp_twin_sp

exec-twin-sp:
	@mkdir -p $(TWIN_OUT)
	./$(TWIN_SP_MDIR)/Vmilan_dp_twin_sp $(TWIN_OUT)/split.json

build-twin: build-twin-af build-twin-sp

# the comparison: both halves' captures, then twin_compare.py, exit 1 on any
# difference or any bound one half misses. The halves run once both are built,
# in a make of their own, so a parallel make never runs a binary mid-link.
twin: build-twin
	python3 -B twin_mrp.py --selftest
	$(MAKE) --no-print-directory exec-twin-sp exec-twin-af
	python3 -B twin_compare.py $(TWIN_OUT)/fabric.json $(TWIN_OUT)/split.json --report $(TWIN_OUT)/report.json

# the plants, each refused by its own words (twin_compare.py PLANT_WORDS):
# against the unplanted capture of the half it plants, every finding about the
# planted protocol, and between the placements, as a finding the unplanted
# comparison does not make. The first three plant the split half as it runs
# (twin_split.cpp --plant); the rest plant a copy of one half's capture
# (twin_plants.py, through twin_compare.py --make-plant): the split's for a
# difference no row covers, #943's zero stream_dest_mac back and #936's dropped
# notices, the entity's commands and
# their sequence_id, the CONTROLLER_AVAILABLE tail rule (repeats its own
# history refuses, after a success or a refusal, a retry with a fresh
# sequence_id, and a changed destination), the MSRP and MVRP Applicant grade, a LeaveAll that leaves
# out a declared attribute, the LeaveAll declarations and the Talker declared as
# Talker Failed again (#929); the fabric's for an owed fabric defect gone, of
# which none is left (TWIN_FABRIC_PLANTS)
TWIN_PLANTS = byte-flip srp-plus-k missing-notification
TWIN_CAPTURE_PLANTS = uncovered-field output-dest-mac-zero output-notice-dropped command-byte command-sequence \
  response-sequence controller-available-repeats controller-available-refused-repeats \
  controller-available-fresh-retry controller-available-destination controller-available-type table-10-3 received-join leave-all-declaration leave-all-omission mvrp-join-in mvrp-received-join \
  talker-failed-back
# none at this head: processor 801ef228 (#893) fixed the owed fabric defects (#857, #858, #860) they planted
TWIN_FABRIC_PLANTS =
twin-plants: build-twin
	python3 -B twin_mrp.py --selftest
	$(MAKE) --no-print-directory exec-twin-sp exec-twin-af
	python3 -B twin_compare.py $(TWIN_OUT)/fabric.json $(TWIN_OUT)/split.json --report $(TWIN_OUT)/report.json \
	  --report-only > $(TWIN_OUT)/unplanted.txt
	set -e; for p in $(TWIN_PLANTS); do \
	  ./$(TWIN_SP_MDIR)/Vmilan_dp_twin_sp $(TWIN_OUT)/split-$$p.json --plant $$p; \
	  python3 -B twin_compare.py $(TWIN_OUT)/split.json $(TWIN_OUT)/split-$$p.json --plant $$p --self; \
	  python3 -B twin_compare.py $(TWIN_OUT)/fabric.json $(TWIN_OUT)/split-$$p.json --plant $$p \
	    --baseline $(TWIN_OUT)/report.json; \
	done
	set -e; for p in $(TWIN_CAPTURE_PLANTS); do \
	  python3 -B twin_compare.py $(TWIN_OUT)/fabric.json $(TWIN_OUT)/split.json --make-plant $$p \
	    --out $(TWIN_OUT)/split-$$p.json; \
	  python3 -B twin_compare.py $(TWIN_OUT)/split.json $(TWIN_OUT)/split-$$p.json --plant $$p --self; \
	  python3 -B twin_compare.py $(TWIN_OUT)/fabric.json $(TWIN_OUT)/split-$$p.json --plant $$p \
	    --baseline $(TWIN_OUT)/report.json; \
	done
	set -e; for p in $(TWIN_FABRIC_PLANTS); do \
	  python3 -B twin_compare.py $(TWIN_OUT)/fabric.json $(TWIN_OUT)/split.json --make-plant $$p \
	    --out $(TWIN_OUT)/fabric-$$p.json; \
	  python3 -B twin_compare.py $(TWIN_OUT)/fabric.json $(TWIN_OUT)/fabric-$$p.json --plant $$p --self; \
	  python3 -B twin_compare.py $(TWIN_OUT)/fabric-$$p.json $(TWIN_OUT)/split.json --plant $$p \
	    --baseline $(TWIN_OUT)/report.json; \
	done

# #923: THE SPLIT IMAGE'S AUDIO MAPS ON THE RENDER STORE, on the split half's
# binary (twin_split.cpp --maps): the platform firmware's ADD and
# REMOVE_AUDIO_MAPPINGS reach the datapath's render map store
# (amap_in_store_r, twin_probes.vlt) through the EDIT window, GET_AUDIO_MAP and
# the store agree after every command, a narrowing SET_STREAM_FORMAT answers
# BAD_ARGUMENTS with the mappings in place and SUCCESS once they are removed
# (Milan v1.2 5.4.2.7, 5.4.2.27, 5.4.2.28), and the saved map, restored at the
# boot after a power cycle, reaches the store. twin-maps-plants plants the
# defect #923 found, no edit reaching the store (--plant no-edit), and requires
# each of its checks to fail on its own words.
TWIN_MAPS_OUT ?= obj_twin_maps
TWIN_MAPS_PLANT_WORDS = "FAIL [MAPS-STORE] the removal reached the render store" \
  "FAIL [MAPS-FORMAT] once the mappings are removed, a narrowing SET_STREAM_FORMAT to 4 channels answers SUCCESS" \
  "FAIL [MAPS-EDIT] an edited map reached the render store"
.PHONY: twin-maps twin-maps-plants
twin-maps: build-twin-sp
	@mkdir -p $(TWIN_MAPS_OUT)
	./$(TWIN_SP_MDIR)/Vmilan_dp_twin_sp --maps > $(TWIN_MAPS_OUT)/maps.log; rc=$$?; cat $(TWIN_MAPS_OUT)/maps.log; exit $$rc

twin-maps-plants: build-twin-sp
	@mkdir -p $(TWIN_MAPS_OUT)
	if ./$(TWIN_SP_MDIR)/Vmilan_dp_twin_sp --maps --plant no-edit > $(TWIN_MAPS_OUT)/no-edit.log; then \
	  echo "FAIL the no-edit plant passed"; exit 1; fi
	set -e; for w in $(TWIN_MAPS_PLANT_WORDS); do \
	  grep -qF -- "$$w" $(TWIN_MAPS_OUT)/no-edit.log || { echo "FAIL the no-edit plant escaped: $$w"; exit 1; }; \
	  echo "caught: $$w"; done

# #948: ONE TALKER STREAM BOUND TO SEVERAL STREAM INPUTS, on the split half at
# the 8x8 shape with one interface (twin_split.cpp --fanout): the 8x8 split
# image's platform firmware, built for the host by twin_fw.py, on
# tb_split_top's datapath at N_STREAMS_P = 8. A controller binds STREAM_INPUT 0
# and 1 to one peer talker's stream over ACMP, then 2 as well, then unbinds 1;
# the talker answers each probe. Each bound input counts every PDU in
# GET_COUNTERS (TIMESTAMP_VALID, counted on receipt) and receives it (its DEPKT
# tally in the 0x800 window), and the unbound input neither. The twin's own
# shape, 1x1, has one AAF input, and the two placements share the datapath
# this lives in, so the comparison itself could not see it. twin-fanout-plants
# builds the same binary on a parser planted with the defect #948 found, each
# PDU to the highest matching entry alone, and requires each word to fail.
TWIN8_CFG = ../../../configs/endstation_ax7101_8x8.yaml
TWIN8_FW ?= obj_twin8_fw
TWIN8_SP_MDIR ?= obj_twin8_sp
TWIN8_PLANT_MDIR ?= obj_twin8_plant
TWIN8_OUT ?= obj_twin8
TWIN8_FW_CFLAGS = -DTWIN_IN0_FMT=0x$(call in0_fmt,$(SHAPE_8x8_F))ULL $$(cat $(TWIN8_FW)/cflags)
TWIN8_PLANT_WORDS = "FAIL [FAN-TWO] STREAM_INPUT 0 counts every PDU in GET_COUNTERS" \
  "FAIL [FAN-TWO] the depacketizer emits one PDU per receiving input" \
  "FAIL [FAN-THREE] STREAM_INPUT 1 receives every PDU" \
  "FAIL [FAN-UNBIND] STREAM_INPUT 0 counts every PDU in GET_COUNTERS"
.PHONY: twin8-fw build-twin8-sp twin-fanout twin-fanout-plants
twin8-fw: stack-pin
	python3 -B twin_fw.py --config $(TWIN8_CFG) --out $(TWIN8_FW) --maap-preferred $(TWIN_MAAP_PREFERRED)

build-twin8-sp: twin8-fw ltn_rom.hex ucode.hex gptp_ucode.hex $(GEN_ALL)
	$(VERILATOR) twin_probes.vlt $(SHAPE_8x8) $(filter-out -G% --top-module $(TOP),$(VFLAGS)) --top-module tb_split_top \
	  -GN_STREAMS_P=8 --Mdir $(TWIN8_SP_MDIR) -CFLAGS "$(TWIN8_FW_CFLAGS) -Wall -Wextra" \
	  -LDFLAGS "$(SRPTX_WRAPS) $(abspath $(TWIN8_FW))/libtwinfw.a" \
	  $(SRCS) $(SPLIT_SRCS) twin_split.cpp -o Vmilan_dp_twin8_sp

twin-fanout: build-twin8-sp
	@mkdir -p $(TWIN8_OUT)
	./$(TWIN8_SP_MDIR)/Vmilan_dp_twin8_sp --fanout > $(TWIN8_OUT)/fanout.log; rc=$$?; cat $(TWIN8_OUT)/fanout.log; exit $$rc

twin-fanout-plants: twin8-fw
	@mkdir -p $(TWIN8_OUT) $(TWIN8_PLANT_MDIR)
	python3 -B twin_fanout_plant.py $(RTL_DIR)/ieee1722/avtp/avtp_stream_parser.sv $(TWIN8_PLANT_MDIR)/avtp_stream_parser.sv
	$(MAKE) --no-print-directory build-twin8-sp TWIN8_SP_MDIR=$(TWIN8_PLANT_MDIR) \
	  PARSER_SRC=$(abspath $(TWIN8_PLANT_MDIR))/avtp_stream_parser.sv
	if ./$(TWIN8_PLANT_MDIR)/Vmilan_dp_twin8_sp --fanout > $(TWIN8_OUT)/one-entry.log; then \
	  echo "FAIL the one-entry plant passed"; exit 1; fi
	set -e; for w in $(TWIN8_PLANT_WORDS); do \
	  grep -qF -- "$$w" $(TWIN8_OUT)/one-entry.log || { echo "FAIL the one-entry plant escaped: $$w"; exit 1; }; \
	  echo "caught: $$w"; done

# #948, Milan v1.2 5.3.8.7 input by input: sim_nxn.cpp's [FAN] STOPs input 4,
# then 6, of the two bound to one talker stream, and the other goes on
# receiving every PDU. fan-stop-plants builds obj_nxn8 on a datapath whose stop
# gate is not per input (fan_stop_plant.py: shared, a stopped input among a
# PDU's accepting inputs discards it for all; one-index, the accept pulse's
# one-index stop gates every input's share) and requires each named check to
# fail.
FAN_STOP_PLANTS = shared one-index
FAN_STOP_WORDS_shared = "[FAIL] [FAN] input 4 stopped: input 6 receives every PDU (its DEPKT tally)" \
  "[FAIL] [FAN] input 6 stopped: input 4 receives every PDU (its DEPKT tally)"
FAN_STOP_WORDS_one-index = "[FAIL] [FAN] input 4 stopped: the stopped input 4 receives nothing (its DEPKT tally)" \
  "[FAIL] [FAN] input 6 stopped: input 4 receives every PDU (its DEPKT tally)"
.PHONY: fan-stop-plants $(addprefix fan-stop-plant-,$(FAN_STOP_PLANTS))
fan-stop-plants: $(addprefix fan-stop-plant-,$(FAN_STOP_PLANTS))
$(addprefix fan-stop-plant-,$(FAN_STOP_PLANTS)): fan-stop-plant-%:
	@mkdir -p obj_nxn8_plant_$*
	python3 -B fan_stop_plant.py $(RTL_DIR)/milan/milan_datapath.sv obj_nxn8_plant_$*/milan_datapath.sv $*
	$(MAKE) --no-print-directory build-nxn8 NXN8_MDIR=obj_nxn8_plant_$* \
	  DP_SRC=$(abspath obj_nxn8_plant_$*)/milan_datapath.sv
	if ./obj_nxn8_plant_$*/Vmilan_dp_nxn8 > obj_nxn8_plant_$*/run.log; then \
	  echo "FAIL the $* stop-gate plant passed"; exit 1; fi
	set -e; for w in $(FAN_STOP_WORDS_$*); do \
	  grep -qF -- "$$w" obj_nxn8_plant_$*/run.log || { echo "FAIL the $* stop-gate plant escaped: $$w"; exit 1; }; \
	  echo "caught ($*): $$w"; done

# #867: THE SPLIT BUILD'S SRP TRANSMIT PATH, on the split half's binary
# (srptx.hpp): lwSRP's MRPDU, the adapter's record in the SRP transmit ring, KL_mbx_tx,
# the crossing, ctl_tx_mux and the MAC. Three scenarios, each graded by
# srptx_grade.py, exit 1 on any finding: wire (the twin's stimulus to 600 s),
# hold (the MAC refusing every beat until the SRP ring is full) and licence (the
# #608 case, under the fixture srptx.hpp names). srptx-plants plants each check's
# defect into a copy of a capture; srptx-mutants plants it in the code.
# The off-grid controls run the licence scenario with the peer's LeaveAll at each
# ms of SRPTX_OFF_GRID, off lwSRP's 100 ms periodic grid. lwSRP answers it after a
# Join expiry that found nothing to send: a requested transmit opportunity, not
# the Join timer's, and each must grade clean.
SRPTX_OUT ?= obj_srptx
SRPTX_SCENARIOS = wire hold licence
SRPTX_OFF_GRID = 16280 16240
.PHONY: srptx srptx-plants srptx-mutants $(addprefix exec-srptx-,$(SRPTX_SCENARIOS)) \
	$(addprefix exec-srptx-off-grid-,$(SRPTX_OFF_GRID))
srptx: build-twin-sp
	$(MAKE) --no-print-directory $(addprefix exec-srptx-,$(SRPTX_SCENARIOS)) \
	  $(addprefix exec-srptx-off-grid-,$(SRPTX_OFF_GRID))

$(addprefix exec-srptx-,$(SRPTX_SCENARIOS)): exec-srptx-%:
	@mkdir -p $(SRPTX_OUT)
	./$(TWIN_SP_MDIR)/Vmilan_dp_twin_sp --srptx $* $(SRPTX_OUT)/$*.json
	python3 -B srptx_grade.py $(SRPTX_OUT)/$*.json --report $(SRPTX_OUT)/$*-report.json

$(addprefix exec-srptx-off-grid-,$(SRPTX_OFF_GRID)): exec-srptx-off-grid-%:
	@mkdir -p $(SRPTX_OUT)
	./$(TWIN_SP_MDIR)/Vmilan_dp_twin_sp --srptx licence $(SRPTX_OUT)/licence-$*.json --peer-leave-all-ms $*
	python3 -B srptx_grade.py $(SRPTX_OUT)/licence-$*.json --report $(SRPTX_OUT)/licence-$*-report.json

srptx-plants: srptx
	python3 -B srptx_plants.py $(SRPTX_OUT)

srptx-mutants:
	python3 -B srptx_mutants.py

exec-aclk:
	./obj_aclk/Vmilan_dp_aclk

# Milan 5.4.5 TIMED (issue #69) and the #508 [GSI] section: NOTIFY_BUILD
# above states the recipe; the real-time legs run [NOTIFY] untimed.
build-notify: stack-pin ltn_rom.hex ucode.hex gptp_ucode.hex $(GEN_ALL) $(SHAPE_DV_F)
	$(NOTIFY_BUILD)

exec-notify:
	./$(NOTIFY_MDIR)/Vmilan_dp_notify

build-crflic: stack-pin ltn_rom.hex ucode.hex gptp_ucode.hex $(GEN_ALL) $(SHAPE_DV_F)
	$(CRFLIC_BUILD)

exec-crflic:
	./$(CRFLIC_MDIR)/Vmilan_dp_crflic

build-tspec8: stack-pin ltn_rom.hex ucode.hex gptp_ucode.hex $(GEN_ALL) $(SHAPE_DV_F)
	$(TSPEC8_BUILD)

exec-tspec8:
	./$(TSPEC8_MDIR)/Vmilan_dp_tspec8

build-sidmove: stack-pin ltn_rom.hex ucode.hex gptp_ucode.hex $(GEN_ALL) $(SHAPE_DV_F)
	$(SIDMOVE_BUILD)

exec-sidmove:
	./$(SIDMOVE_MDIR)/Vmilan_dp_sidmove

build-sidmove8: stack-pin ltn_rom.hex ucode.hex gptp_ucode.hex $(GEN_ALL) $(SHAPE_DV_F)
	$(SIDMOVE8_BUILD)

exec-sidmove8:
	./$(SIDMOVE8_MDIR)/Vmilan_dp_sidmove8

build-dynmap: stack-pin ltn_rom.hex ucode.hex gptp_ucode.hex $(GEN_ALL) $(SHAPE_DV_F)
	$(DYNMAP_BUILD)

exec-dynmap:
	./$(DYNMAP_MDIR)/Vmilan_dp_dynmap

build-drain: stack-pin ltn_rom.hex ucode.hex gptp_ucode.hex $(GEN_ALL) $(SHAPE_DV_F)
	$(DRAIN_BUILD)

exec-drain:
	./$(DRAIN_MDIR)/Vmilan_dp_drain

build-bootsa: bootsa-build

exec-bootsa:
	./$(BOOTSA_MDIR)/Vmilan_dp_bootsa

build-maprec8: stack-pin ltn_rom.hex ucode.hex gptp_ucode.hex $(GEN_ALL) $(SHAPE_DV_F)
	$(call MAPREC_MP_BUILD,$(SHAPE_8x8),$(MAPREC8_MDIR),8,Vmilan_dp_maprec8)

exec-maprec8:
	./$(MAPREC8_MDIR)/Vmilan_dp_maprec8

build-maprec4: stack-pin ltn_rom.hex ucode.hex gptp_ucode.hex $(GEN_ALL) $(SHAPE_DV_F)
	$(call MAPREC_MP_BUILD,$(SHAPE_4x4),$(MAPREC4_MDIR),4,Vmilan_dp_maprec4)

exec-maprec4:
	./$(MAPREC4_MDIR)/Vmilan_dp_maprec4

# The shapes the datapath's row guards refuse, both on four streams: 3
# listeners beside 4 talkers, and 4 listeners beside 3 talkers
# (gen_uneven_shapes.py). Then a map record deadline past its counter: the
# writer's in each placement, the restore's two in the split one. The split
# placement builds no KL_map_records, so only KL_chan_maps's own guard can
# refuse there. Then two divisions of the audio MMCM (#1192): 43 on a TDM32
# master, whose bit clock needs a VCO that 44 gives, and 127, which the servo
# itself refuses: so the datapath hands its value on. Last, two copies of
# KL_chan_maps that store one bit too few of an output map's owner or cluster
# (gen_short_widths.py, #1316). The same flags as the legs, so what refuses
# here refuses in every build of this suite. A third argument is the copy.
REFUSED_TDM32_G = -GAUDIO_IF_MASTER_P=1 -GAUDIO_IF_SLOTS_P=32 -GAUDIO_IF_CLK_HZ_P=98304000
define REFUSED_BUILD
! $(VERILATOR) $(2) $(DP_VFLAGS) --Mdir obj_refusals/obj_$(1) -GN_STREAMS=4 \
  $(if $(3),$(subst $(CMAPS_SRC),$(3),$(SRCS)),$(SRCS)) sim_nxn.cpp \
  -o Vmilan_dp_refused > obj_refusals/$(1).log 2>&1
endef
MAP_GUARD = KL_chan_maps: a channel-map set this shape allows would not fit its record
build-refusals: stack-pin $(GEN_ALL)
	mkdir -p obj_refusals
	python3 gen_uneven_shapes.py
	python3 gen_short_widths.py
	$(call REFUSED_BUILD,aaf-sink-rows,+incdir+obj_refusals/short_inputs)
	$(call REFUSED_BUILD,aaf-source-rows,+incdir+obj_refusals/short_outputs)
	$(call REFUSED_BUILD,map-deadline-fabric,$(SHAPE_4x4) -GCTRL_SPLIT_P=0 -GAMR_MEM_TMO_MS_P=2001)
	$(call REFUSED_BUILD,map-deadline-split,$(SHAPE_4x4) -GCTRL_SPLIT_P=1 -GAMR_MEM_TMO_MS_P=2001)
	$(call REFUSED_BUILD,map-restore-wait-split,$(SHAPE_4x4) -GCTRL_SPLIT_P=1 -GAMR_RS_TMO_MS_P=2001)
	$(call REFUSED_BUILD,map-restore-whole-split,$(SHAPE_4x4) -GCTRL_SPLIT_P=1 -GAMR_RS_AGG_MS_P=2001)
	$(call REFUSED_BUILD,audio-division-tdm32,$(REFUSED_TDM32_G) -GAUDIO_MMCM_DIV_P=43)
	$(call REFUSED_BUILD,audio-division-servo,-GAUDIO_MMCM_DIV_P=127)
	$(call REFUSED_BUILD,map-owner-width,$(SHAPE_4x4),obj_refusals/short_owner/KL_chan_maps.sv)
	$(call REFUSED_BUILD,map-cluster-width,$(SHAPE_4x4),obj_refusals/short_cluster/KL_chan_maps.sv)

exec-refusals:
	grep -qF "declares 3 AAF listeners (ADP_STRIN_NFMT_C) for N_STREAMS=4" obj_refusals/aaf-sink-rows.log
	@echo "[PASS] aaf-sink-rows: refused at elaboration by its own guard"
	grep -qF "declares 3 AAF talkers (ADP_STROUT_NFMT_C) for N_STREAMS=4" obj_refusals/aaf-source-rows.log
	@echo "[PASS] aaf-source-rows: refused at elaboration by its own guard"
	grep -qF "$(MAP_GUARD)" obj_refusals/map-deadline-fabric.log
	@echo "[PASS] map-deadline-fabric: refused at elaboration by KL_chan_maps's guard"
	grep -qF "$(MAP_GUARD)" obj_refusals/map-deadline-split.log
	@echo "[PASS] map-deadline-split: refused at elaboration by KL_chan_maps's guard"
	grep -qF "$(MAP_GUARD)" obj_refusals/map-restore-wait-split.log
	@echo "[PASS] map-restore-wait-split: refused at elaboration by KL_chan_maps's guard"
	grep -qF "$(MAP_GUARD)" obj_refusals/map-restore-whole-split.log
	@echo "[PASS] map-restore-whole-split: refused at elaboration by KL_chan_maps's guard"
	grep -qF "AUDIO_MMCM_DIV_P=43 cannot be the audio MMCM's division" obj_refusals/audio-division-tdm32.log
	@echo "[PASS] audio-division-tdm32: refused at elaboration by the datapath's guard"
	grep -qF "CLKOUT0_DIV_P=127 is outside 2..126" obj_refusals/audio-division-servo.log
	@echo "[PASS] audio-division-servo: refused at elaboration by the servo's guard"
	grep -qF "1 bits do not hold every owner of an output map's place" obj_refusals/map-owner-width.log
	@echo "[PASS] map-owner-width: refused at elaboration by KL_chan_maps's guard"
	grep -qF "bits do not hold every cluster of output port 0" obj_refusals/map-cluster-width.log
	@echo "[PASS] map-cluster-width: refused at elaboration by KL_chan_maps's guard"
	@echo "== milan_dp elaboration refusals: checks: 10   failures: 0 =="

build-render-mutants: build-aclk

exec-render-mutants:
	$(CASE_COMMAND_render-mutants)

build-counters-1: stack-pin

exec-counters-1:
	VERILATOR=$(VERILATOR) python3 stream_counters.py --shape 1

build-counters-1-frames: stack-pin

exec-counters-1-frames:
	VERILATOR=$(VERILATOR) python3 stream_counters.py --shape 1 --output-condition frames-only

build-counters-8: stack-pin

exec-counters-8:
	VERILATOR=$(VERILATOR) python3 stream_counters.py --shape 8

build-counters-8-frames: stack-pin

exec-counters-8-frames:
	VERILATOR=$(VERILATOR) python3 stream_counters.py --shape 8 --output-condition frames-only

# The physical-rate leg has its own milan_dp_gptp suite deadline. Its focused
# target stays here so there is only one source/parameter/build recipe.

# The datapath source list, for suites that must elaborate the SAME gateware
# under a different parameter set (tb/verilator/pp_shadow). Exporting it beats
# copying it: a second hand-maintained list is a list that drifts, and the one
# thing every leg here depends on is that SRCS is the list that elaborates.
# Paths are relative to a tb/verilator/<suite>/ directory, which every consumer
# of this target also is.
.PHONY: print-srcs print-pp-srcs print-dp-vflags print-split-srcs
print-srcs:
	@echo $(SRCS)

# ...and the split recipe's whole list at its SPLIT_* variables (#868): the
# datapath's, KL_mbx's (the variant's past one interface) and the split top's,
# which the wire-timing harness records so a reused build of it is refused
# once any of them changes.
print-split-srcs:
	@echo $(SPLIT_DP_SRCS) $(SPLIT_SRCS)

# ...and the protocol-processor half on its own, for a suite that keeps its
# own datapath list but must still build the plane inside it.
print-pp-srcs:
	@echo $(PP_SRCS)

# ...and the ELABORATION FLAG SET, for the same reason and for the suite that
# needs the same one: tb/verilator/milan_dp_render elaborates this datapath at
# the shipping TDM8 parameters, and a second copy of these flags would be a
# second statement of how it is built. The quotes around -CFLAGS survive the
# round trip - the recipe that consumes this hands the line to one shell, which
# groups them again - and every path in it is relative to a
# tb/verilator/<suite>/ directory, which the consumer also is.
print-dp-vflags:
	@echo '$(GPTP_OFF_VFLAGS)'

.PHONY: counters counters-f5 counters-mutants stack-pin
stack-pin:
	python3 -B ../../../sw/firmware/ctrl/test/ctrl_build.py --stack-pin $(STACK_DIR)

counters: | stack-pin
	VERILATOR=$(VERILATOR) python3 stream_counters.py --shape 1
	VERILATOR=$(VERILATOR) python3 stream_counters.py --shape 8
	VERILATOR=$(VERILATOR) python3 stream_counters.py --shape 1 --output-condition frames-only
	VERILATOR=$(VERILATOR) python3 stream_counters.py --shape 8 --output-condition frames-only

counters-f5: | stack-pin
	python3 stream_counter_f5.py --stack $(STACK_DIR) --shape 1
	python3 stream_counter_f5.py --stack $(STACK_DIR) --shape 8

counters-mutants: | stack-pin
	python3 stream_counters.py --selftest
	@set -e; for variant in tx-interval rx-interval tx-reset aaf-reset crf-reset rx-saturation late rate tx-nodirty fixed-grid egress-stall; do \
	  VERILATOR=$(VERILATOR) python3 stream_counters.py --variant $$variant; \
	done
	VERILATOR=$(VERILATOR) python3 stream_counters.py --variant egress-stall --shape 8
	python3 stream_counter_f5.py --stack $(STACK_DIR) --variant late
	python3 stream_counter_f5.py --stack $(STACK_DIR) --variant rate
	python3 stream_counter_f5.py --stack $(STACK_DIR) --variant fixed-grid

clean:
	rm -rf ltn_rom.hex ucode.hex gptp_ucode.hex gptp_lat_ucode.hex obj_dir obj_nxn obj_nxn8 obj_nxn4c obj_nolpf obj_prune obj_ax1x1 obj_aclk obj_dac obj_nxndv obj_gptp obj_gptplat obj_notify obj_dynmap obj_maprec8 obj_maprec4 obj_drain obj_crflic gen_divergent obj_ax1x1gptp gptp_ax1x1_ucode.hex obj_gmstep obj_bootsa obj_qseam obj_qseam8 obj_qseamgm obj_nxn8_plant_* $(TWIN_FW) $(TWIN_AF_MDIR) $(TWIN_SP_MDIR) $(TWIN_OUT) $(SRPTX_OUT) obj_refusals
