# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
#
# The gPTP egress timestamp closed loop (issue #360): the real donor engine,
# the real plane and ledger, the real PHC, the real launch observer, the real
# link guard, the real merge arbiter and the SHIPPING MAC TRANSMIT CHAIN
# converted from the product's own migen source.
#
# The generated chain is REGENERATED AND COMPARED before the build, so a
# stale artifact is a red rather than a wrong answer. That needs the pinned
# LiteX interpreter; $MILAN_LITEX_PYTHON names it, as in every other consumer
# of that stack in this tree.
VERILATOR ?= verilator
#: The interpreter that carries the pinned LiteX stack, named the way every
#: other consumer of that stack in this tree names it. Plain `python3` still
#: CHECKS the artifact - against the product source region it was converted
#: from, its pins and its own bytes - and says which level it ran.
MILAN_LITEX_PYTHON ?= python3
RTL_DIR    = ../../../hdl
GPTP_DIR   = ../../../gptp-processor
AXIS_DIR   = ../../../third_party/verilog-axis/rtl
GEN_DIR    = generated
TOP        = gptp_txts_wrap

#: The engine's own timers are generated for a faster second so a protocol
#: run fits in a simulation. The TIMESTAMP arithmetic is unaffected: the
#: plane is told the product's 20 ns PHC tick and 8 ns observation tick, and
#: the correction this bench grades is therefore the product's own 426 ns.
#: Two megahertz is the floor the donor's own microsecond divider sets
#: (US_DIV_C = clk/1e6 must be at least two), and it is what the plane-slice
#: suite already generates, so both suites drive one engine image shape.
ENGINE_CLK_HZ = 2000000

#: migen writes combinational blocks with `<=`, compares a last_be field
#: against a constant that its own generate-time choice made constant, and
#: leaves the RX half of the chain undriven here. None of those is a finding
#: about the converted chain; every warning class that could be one is left
#: on.
VERILATOR_JOBS ?= 8
VFLAGS = --cc --exe --build -j $(VERILATOR_JOBS) \
         --top-module $(TOP) \
         -Wall -Wno-fatal -Wno-DECLFILENAME -Wno-UNUSEDSIGNAL \
         -Wno-WIDTHEXPAND -Wno-WIDTHTRUNC -Wno-UNUSEDPARAM \
         -Wno-TIMESCALEMOD -Wno-GENUNNAMED -Wno-PROCASSINIT -Wno-SELRANGE \
         -Wno-PINCONNECTEMPTY -Wno-COMBDLY -Wno-CMPCONST -Wno-UNDRIVEN \
         -Wno-SYNCASYNCNET \
         -GUCODE_HEX_P='"gptp_ucode.hex"' -GCLK_HZ_P=$(ENGINE_CLK_HZ) \
         -CFLAGS "-std=c++17 -O2 -I$(CURDIR) -Wall -Wextra"

#: The 10/100 shape (issue #829): the MII stages of the same converted chain at
#: their 25 MHz wire clock. One build runs twice: the run's argument is the MAC
#: system clock's half-period in quarter nanoseconds, 25 for 80 MHz and 20 for
#: 100 MHz, because the fault report left open whether that clock plays a part.
MII_ETH_TICK_NS = 40

SRCS_COMMON = gptp_txts_wrap.sv \
       $(RTL_DIR)/ieee8021as/ptp_timestamp/timestamp_counter.sv \
       $(RTL_DIR)/ieee8021as/gptp_plane/KL_gptp_txticket.sv \
       $(RTL_DIR)/ieee8021as/gptp_plane/KL_gptp_txret.sv \
       $(RTL_DIR)/ieee8021as/gptp_plane/KL_gptp_gmii_launch.sv \
       $(RTL_DIR)/ieee8021as/gptp_plane/KL_gptp_shadow.sv \
       $(RTL_DIR)/ieee17221/adp/adp_tx_arbiter.sv \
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
SRCS = $(SRCS_COMMON) $(GEN_DIR)/mac_tx_chain.v
SRCS_MII = $(SRCS_COMMON) $(GEN_DIR)/mac_tx_chain_mii.v
SRCS_SWITCH = $(SRCS_COMMON) $(GEN_DIR)/mac_tx_chain_gmii_mii.v
CPP  = sim_main.cpp

.PHONY: all run model clean

all: mutants

.PHONY: build-1g
build-1g: gptp_ucode.hex model
	$(VERILATOR) $(VFLAGS) $(SRCS) $(CPP) -o Vgptp_txts_sim

run: build-1g
	./obj_dir/Vgptp_txts_sim
	./obj_dir/Vgptp_txts_sim 20 --torn-reinit

#: #1337: the PHC steps at every clock of our answer to a peer. The clocks are
#: dealt to eight parts, which run side by side, as many as VERILATOR_JOBS
#: allows. Each part writes its own log; one that fails or breaks off fails here.
SWEEP_PARTS = 0 1 2 3 4 5 6 7
.PHONY: step-sweep
step-sweep: build-1g
	@rm -f obj_dir/step-sweep-*.log; \
	printf '%s\n' $(SWEEP_PARTS) | xargs -P $(VERILATOR_JOBS) -I{} sh -c \
	  './obj_dir/Vgptp_txts_sim 20 --step-sweep {} $(words $(SWEEP_PARTS)) > obj_dir/step-sweep-{}.log 2>&1'; r=$$?; \
	  for i in $(SWEEP_PARTS); do cat obj_dir/step-sweep-$$i.log || r=1; done; exit $$r

#: #1058: --torn-reinit on a switch build is an EXPECTED FAILURE until the live
#: switch's transmit wiring closes a torn gPTP frame: the next exchange is lost,
#: and nothing else may fail. A pass is refused too, so the fix updates this.
TORN_XFAIL = if $(1) 20 --torn-reinit > $(2) 2>&1; then \
	  echo "XPASS (\#1058): --torn-reinit passed on the switch build; make it a required pass"; exit 1; fi; \
	grep -q '\[FAIL\] torn reinit: the next exchange reaches the pads' $(2) && \
	  ! grep '\[FAIL\]' $(2) | grep -qv 'the next exchange reaches the pads' || \
	  { echo "--torn-reinit failed otherwise on the switch build:"; grep '\[FAIL\]' $(2); exit 1; }; \
	echo "XFAIL (\#1058): a torn gPTP frame loses the next exchange under the live switch's wiring"

#: The same harness over the MII stages, in its own object directory so the
#: two shapes never share a build.
.PHONY: run-mii
run-mii: gptp_ucode.hex model
	$(VERILATOR) $(VFLAGS) --Mdir obj_mii -DGPTP_TXTS_MII \
	  -GETH_TICK_NS_P=$(MII_ETH_TICK_NS) -GETH_CYC_PER_OCTET_P=2 \
	  -CFLAGS "-DGPTP_TXTS_MII -Wall -Wextra" \
	  $(SRCS_MII) $(CPP) -o Vgptp_txts_sim
	./obj_mii/Vgptp_txts_sim 25
	./obj_mii/Vgptp_txts_sim 20

#: The AX7101's one bus at both speeds (#1032): the GMII/MII chain, its
#: observer and plane armed to switch, once with the bus at GMII on the 8 ns
#: clock and once at MII on the 40 ns clock (the second built as the MII
#: harness grades a nibble bus), each in its own object directory.
#: The egress latency each switching run's plane adds, the AX7101's pair at
#: each shape (configs/endstation_ax7101_*.yaml): nonzero and distinct, so the
#: bias oracle, which subtracts the shape's, fails on the other shape's.
SWITCH_EGRESS_NS = 219
SWITCH_EGRESS_MII_NS = 568
SWITCH_EGRESS_G = -GEGRESS_LAT_NS_P=$(SWITCH_EGRESS_NS) -GEGRESS_LAT_MII_NS_P=$(SWITCH_EGRESS_MII_NS)
.PHONY: run-switch run-switch-1g run-switch-100
run-switch: run-switch-1g run-switch-100 switch-pads

run-switch-1g: gptp_ucode.hex model
	$(VERILATOR) $(VFLAGS) --Mdir obj_sw1g -DGPTP_TXTS_SWITCH -GSWITCH_P=1 -GMII_P=0 $(SWITCH_EGRESS_G) \
	  -CFLAGS "-DGPTP_TXTS_SWITCH -DGPTP_TXTS_EGRESS_NS=$(SWITCH_EGRESS_NS)u -Wall -Wextra" \
	  $(SRCS_SWITCH) $(CPP) -o Vgptp_txts_sim
	./obj_sw1g/Vgptp_txts_sim
	./obj_sw1g/Vgptp_txts_sim 20 --speed-changes
	./obj_sw1g/Vgptp_txts_sim 20 --old-answer
	@$(call TORN_XFAIL,./obj_sw1g/Vgptp_txts_sim,obj_sw1g/torn-reinit.log)

run-switch-100: gptp_ucode.hex model
	$(VERILATOR) $(VFLAGS) --Mdir obj_sw100 -DGPTP_TXTS_SWITCH -DGPTP_TXTS_MII -GSWITCH_P=1 -GMII_P=1 $(SWITCH_EGRESS_G) \
	  -CFLAGS "-DGPTP_TXTS_SWITCH -DGPTP_TXTS_MII -DGPTP_TXTS_EGRESS_NS=$(SWITCH_EGRESS_MII_NS)u -Wall -Wextra" \
	  $(SRCS_SWITCH) $(CPP) -o Vgptp_txts_sim
	./obj_sw100/Vgptp_txts_sim 25
	./obj_sw100/Vgptp_txts_sim 20

.PHONY: switch-pads
switch-pads: model
	$(VERILATOR) --cc --exe --build -j $(VERILATOR_JOBS) --top-module switch_pads \
	  -I$(RTL_DIR)/common/eth_event_counter $(RTL_DIR)/common/eth_event_counter/event_counter.sv \
	  $(RTL_DIR)/common/eth_event_counter/ethernet_events.sv \
	  --Mdir obj_switch_pads -Wno-fatal -CFLAGS "-Wall -Wextra" \
	  $(GEN_DIR)/mac_tx_chain_gmii_mii.v $(RTL_DIR)/common/KL_link_guard.sv \
	  $(RTL_DIR)/ieee17221/adp/adp_tx_arbiter.sv $(RTL_DIR)/milan/KL_reboot_ctrl.sv switch_pads.sv switch_pads.cpp
	./obj_switch_pads/Vswitch_pads

#: A green suite and a suite that cannot go red look the same from outside.
#: `mutants.py` plants one defect at a time - the observation point, each
#: register-stage term of the correction, the measured cycle distance - and
#: requires this suite to notice, restoring the exact source afterwards.
#: It is part of the default target, so the evidence is produced by the
#: same command the sweep runs.
.PHONY: mutants
mutants: run step-sweep run-mii run-switch
	python3 mutants.py

#: A STALE CONVERTED CHAIN IS A RED. The loop is only causal while this
#: artifact is the chain the product builds, so the generator regenerates it
#: and refuses a mismatch before anything is compiled.
model:
	PYTHONPATH=../../../sw/litex python3 test_mac_model_freshness.py
	$(MILAN_LITEX_PYTHON) ../../../sw/litex/gen_mac_tx_model.py --check

#: The converted chain ALONE, with one fixed stimulus and no grading, so
#: `sw/litex/test_gptp_tx_timestamp.py` can drive the same stimulus through
#: the migen objects it was converted from and require the two pad traces to
#: agree. That equivalence gate builds this target itself; it is not part of
#: `all`, because it proves nothing on its own.
.PHONY: padtrace
padtrace: obj_pad/Vmac_tx_chain_pads

obj_pad/Vmac_tx_chain_pads: $(GEN_DIR)/mac_tx_chain.v pad_trace_main.cpp
	$(VERILATOR) --cc --exe --build -j 0 --top-module mac_tx_chain \
	  --Mdir obj_pad -Wno-fatal \
	  -CFLAGS "-std=c++17 -O2 -I$(CURDIR) -Wall -Wextra" \
	  $(GEN_DIR)/mac_tx_chain.v pad_trace_main.cpp -o Vmac_tx_chain_pads

.PHONY: padtrace-mii
padtrace-mii: obj_pad_mii/Vmac_tx_chain_pads

obj_pad_mii/Vmac_tx_chain_pads: $(GEN_DIR)/mac_tx_chain_mii.v pad_trace_main.cpp
	$(VERILATOR) --cc --exe --build -j 0 --top-module mac_tx_chain_mii \
	  --Mdir obj_pad_mii -Wno-fatal \
	  -CFLAGS "-std=c++17 -O2 -I$(CURDIR) -Wall -Wextra -DGPTP_TXTS_MII" \
	  $(GEN_DIR)/mac_tx_chain_mii.v pad_trace_main.cpp -o Vmac_tx_chain_pads

gptp_ucode.hex: $(GPTP_DIR)/hdl/ucode/gen_gptp_ucode.py
	python3 $< --clk-hz $(ENGINE_CLK_HZ) --cease-ms 3000 -o $@

clean:
	rm -rf obj_dir obj_mii obj_sw1g obj_sw100 obj_pad obj_pad_mii obj_switch_pads gptp_ucode.hex
