# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
#
# Verilator verification of the packet-mailbox fabric skeleton (KL_mbx and
# its leaves, #665 lane F0), through BOTH bus adapters.
#   make           - the RTL checks through KL_mbx_wb, then through KL_mbx_axil,
#                    then the same checks through the control host interface
#                    wrapper, once per adapter (run-wrap, #1096), and there
#                    with the entries of four images (run-entries, #1431),
#                    then the firmware co-simulation over the real RTL, then the
#                    same checks on a two-interface variant of the contract
#                    through both adapters and on the host model (run-if2), then
#                    eighteen planted RTL defects (one per leaf, one in the
#                    skeleton, one in the filter's tuple, one in the
#                    publication block, one in the face block, one per
#                    timing cut of #870, the held frame's of #917, the
#                    merge's MRP first of #1109, the registered choice and
#                    occupancy of #1417, the registered room of #1424,
#                    and a missing entry of #1431), each of which must redden the check it names (mutants.py
#                    --quick)
#   make census    - the publication census over milan_datapath as the pinned
#                    sv2v and Yosys elaborate it (both on PATH, or named by
#                    $SV2V and $YOSYS) in every shape the builder builds, its
#                    planted defects and each rule removed; CI runs it in
#                    rtl-fast's publication-census job, so it is not in `make`
#   make mutants   - every planted RTL defect, after both positive controls
#   make run-decode - the emitted register decode against the contract, every
#                    word of the window, on five contracts and five images, and its planted
#                    defects (decode_check.py, #1321); part of `make`
#   make run-dma   - the split placement's record mover (KL_mbx_dma) on its
#                    own bench (dma_main.cpp)
#   make dma-mutants - run-dma, then the mover's planted defects
#                    (dma_mutants.py); part of `make`
#   make clean     - remove build artifacts
#
# The RTL list is the mailbox's own, package first. RTL_DIR is overridable so
# mutants.py builds a planted COPY with this same recipe (print-vflags).

.DEFAULT_GOAL := all

VERILATOR ?= verilator
VBUILD_JOBS ?= 0
# Elaborations the census's self-test runs at once.
CENSUS_JOBS ?= 2
ROOT      := ../../..
RTL_DIR   ?= $(ROOT)/hdl/milan/mailbox
TOP        = tb_mbx_top

# The control host interface wrapper (#1096) is in every build: tb_mbx_top's
# WRAP_P form names its package and the mailbox inside it, which Verilator
# resolves even where that form is not elaborated. The bare forms
# (WRAP_P = 0) elaborate none of it. Always the tree's, never RTL_DIR's.
CHI_DIR := $(ROOT)/hdl/milan/chi
CHI_RTL  = $(CHI_DIR)/KL_chi_pkg.sv $(ROOT)/hdl/milan/mailbox/KL_mbx_dma.sv $(CHI_DIR)/KL_chi_regs.sv \
           $(CHI_DIR)/KL_chi_core.sv $(CHI_DIR)/KL_chi_top.sv $(ROOT)/tb/verilator/chi/tb_chi_mbx_window.sv

RTL = $(RTL_DIR)/KL_mbx_pkg.sv $(RTL_DIR)/KL_mbx_ring.sv $(RTL_DIR)/KL_mbx_rx.sv \
      $(RTL_DIR)/KL_mbx_tx.sv $(RTL_DIR)/KL_mbx_evt.sv $(RTL_DIR)/KL_mbx.sv \
      $(RTL_DIR)/KL_mbx_wb.sv $(RTL_DIR)/KL_mbx_axil.sv $(CHI_RTL) tb_mbx_top.sv

# The directory of the contract header the C++ side includes: the tracked one.
CONTRACT_INC := $(abspath $(ROOT))/sw/firmware/ctrl/mbx

# -Werror-USERERROR: an elaboration $error is a failed build, never a warning.
# -Werror-PINMISSING / -Werror-UNDRIVEN: a dropped binding is refused by name.
# -GBENCH_P=1: tb_mbx_top's noise on the host port between requests and its
# receive-side probes (#870); the out-of-context area recipe builds it without
VFLAGS = --cc --exe --build -j $(VBUILD_JOBS) --top-module $(TOP) -GBENCH_P=1 \
         -Wall -Wno-fatal -Werror-USERERROR -Werror-PINMISSING -Werror-UNDRIVEN \
         -Wno-DECLFILENAME -Wno-UNUSEDPARAM -Wno-UNUSEDSIGNAL \
         -CFLAGS "-std=c++17 -O2 -Wall -Wextra -I$(CONTRACT_INC)"

# The firmware the co-simulation links: the mailbox driver, the event loop,
# the port layer, the ADP slice, the ACMP module and the app, compiled as C11 exactly as the
# target builds them, plus the host model the same scenario also runs on.
# mbx_hal.h is answered by cosim_main.cpp, never by the host platform file.
# The ADP, ACMP and MAAP cores and the wire layer are the TSN stack's, from the
# pinned tsn-c-stack submodule (#697), included through its public headers. The
# shared pin check (stack-pin) is a prerequisite of every target whose recipe
# compiles against the stack (the firmware library, the co-simulation and
# run-if2's host model), so whichever target runs alone, a stack off its gitlink
# or differing from it is refused and never built. ctrl_pin.py finds those
# targets in make's own dry run and refuses one without it.
FW_DIR := $(abspath $(ROOT)/sw/firmware/ctrl)
STACK_DIR := $(abspath $(ROOT)/third_party/tsn-c-stack)
FW_SRC  = $(addprefix $(FW_DIR)/,mbx/mbx.c loop/ctrl_loop.c port/ctrl_pool.c port/ctrl_debug.c \
            port/shlan_port.c adp/adp_mbx.c maap/maap_mbx.c maap/maap_csr.c \
            acmp/acmp_mbx.c acmp/acmp_nvm.c app/ctrl_app.c host/mbx_model.c) \
          $(addprefix $(STACK_DIR)/src/,adp.c maap.c acmp.c)
FW_INC  = $(addprefix -I$(FW_DIR)/,mbx host port loop adp maap acmp app) -I$(STACK_DIR)/include \
          -I$(abspath $(ROOT))/sw/firmware/ctrl_nvm
# Every header those sources can include, so a header-only change rebuilds them.
FW_HDR  = $(wildcard $(FW_DIR)/*/*.h) $(wildcard $(STACK_DIR)/include/*.h) \
          $(wildcard $(abspath $(ROOT))/sw/firmware/ctrl_nvm/*.h)
CC     ?= cc
AR     ?= ar

.PHONY: all census run-wb run-axil run-wrap run-entries run-cosim run-if2 if2-gen mutants-quick mutants print-vflags stack-pin clean \
        run-dma dma-mutants print-dma-vflags run-decode print-decode-vflags
.PHONY: firmware-build build-cosim build-if2 build-if2-model

# The boundary gate records compiles; simulation verdicts belong to the RTL worker.
firmware-build: check-firmware-build build-cosim build-if2-model

.PHONY: check-firmware-build
# Preserve the pin refusal before the ownership checker inspects a build.
check-firmware-build: | stack-pin
	python3 -B ci_ownership.py

all:
	python3 -B ci_run.py

.PHONY: run-all
run-all: run-wb run-axil run-wrap run-entries run-cosim run-if2 run-decode mutants-quick dma-mutants

# The publication census (#665, comments 6092086337, 6094461419, 6097292237
# and 6100024293): the block must carry every value the split datapath
# consumes, so the datapath's reads are counted from the netlist the pinned
# sv2v and Yosys elaborate in every shape the builder builds, never from a
# list, and a value the census cannot place fails. It elaborates the
# datapath, every other module (the processor wrapper among them) a blackbox,
# reads the section headings of the wrapper's port list, and simulates
# nothing.
# traceability-text-input: milan_datapath.sv
# traceability-text-input: KL_pp_shadow.sv
census:
	python3 -B $(ROOT)/sw/mailbox/publication_census.py --check --selftest --jobs $(CENSUS_JOBS)

run-wb:
	$(VERILATOR) $(VFLAGS) -GHOST_P=0 --Mdir obj_wb $(RTL) sim_main.cpp -o Vmbx_wb
	@echo "======================================================================"
	./obj_wb/Vmbx_wb 0

run-axil:
	$(VERILATOR) $(VFLAGS) -GHOST_P=1 --Mdir obj_axil $(RTL) sim_main.cpp -o Vmbx_axil
	@echo "======================================================================"
	./obj_axil/Vmbx_axil 1

# The same suite with the mailbox inside the control host interface wrapper
# (KL_chi_top, #1096), once per adapter, each in the form a control CPU on
# that bus has: the soft core's Wishbone with the record mover on the mailbox
# port, a hard core's AXI4-Lite without it. MBX_TB_WRAPPED names the form in
# the tally's label.
run-wrap:
	$(VERILATOR) $(VFLAGS) -GHOST_P=0 -GWRAP_P=1 -GWRAP_DMA_P=1 -CFLAGS "-Wall -Wextra -DMBX_TB_WRAPPED=1" --Mdir obj_wrap_wb \
	  $(RTL) sim_main.cpp -o Vmbx_wrap_wb
	$(VERILATOR) $(VFLAGS) -GHOST_P=1 -GWRAP_P=1 -CFLAGS "-Wall -Wextra -DMBX_TB_WRAPPED=1" --Mdir obj_wrap_axil \
	  $(RTL) sim_main.cpp -o Vmbx_wrap_axil
	@echo "======================================================================"
	./obj_wrap_wb/Vmbx_wrap_wb 0
	./obj_wrap_axil/Vmbx_wrap_axil 1

# The mailbox with the entries of four images (#1431), inside the wrapper as an
# image has it: nine sources and nine sinks, two and two, one source with two
# sinks, which also shows the two numbers exchanged, and one and one, the
# smallest that can be built. The bench gets them from here. sw/litex/test_ctrl_crossing.py holds each config to its own.
ENTRIES_VFLAGS = $(VFLAGS) -GWRAP_P=1 -GSOURCES_P=$(1) -GSINKS_P=$(2) \
  -CFLAGS "-Wall -Wextra -DMBX_TB_WRAPPED=1 -DMBX_TB_SOURCES=$(1) -DMBX_TB_SINKS=$(2)" --Mdir obj_entries_$(1)x$(2)
run-entries:
	$(VERILATOR) $(call ENTRIES_VFLAGS,9,9) -GHOST_P=0 -GWRAP_DMA_P=1 $(RTL) sim_main.cpp -o Vmbx_entries
	$(VERILATOR) $(call ENTRIES_VFLAGS,2,2) -GHOST_P=1 $(RTL) sim_main.cpp -o Vmbx_entries
	$(VERILATOR) $(call ENTRIES_VFLAGS,1,2) -GHOST_P=0 -GWRAP_DMA_P=1 $(RTL) sim_main.cpp -o Vmbx_entries
	$(VERILATOR) $(call ENTRIES_VFLAGS,1,1) -GHOST_P=1 $(RTL) sim_main.cpp -o Vmbx_entries
	@echo "======================================================================"
	./obj_entries_9x9/Vmbx_entries 0
	./obj_entries_2x2/Vmbx_entries 1
	./obj_entries_1x2/Vmbx_entries 0
	./obj_entries_1x1/Vmbx_entries 1

# Phony, so it runs even when the library is current: a stack changed in a file
# the library does not depend on is refused all the same.
stack-pin:
	python3 -B $(FW_DIR)/test/ctrl_build.py --stack-pin $(STACK_DIR)

obj_fw/libctrlfw.a: $(FW_SRC) $(FW_HDR) | stack-pin
	@mkdir -p obj_fw
	rm -f obj_fw/*.o obj_fw/libctrlfw.a
	cd obj_fw && $(CC) -std=c11 -O2 -Wall -Wextra -Werror -pedantic $(FW_INC) -c $(FW_SRC)
	cd obj_fw && $(AR) crs libctrlfw.a *.o

# Verilator's own build relinks Vmbx_cosim only when one of its objects
# changed, and the firmware library is not one of them: the binary goes
# whenever the library is newer, so a firmware-only change is never run stale.
build-cosim: obj_fw/libctrlfw.a | stack-pin
	if [ -e obj_cosim/Vmbx_cosim ] && [ obj_cosim/Vmbx_cosim -ot obj_fw/libctrlfw.a ]; then \
	  rm -f obj_cosim/Vmbx_cosim; fi
	$(VERILATOR) $(VFLAGS) -GHOST_P=0 --Mdir obj_cosim $(RTL) cosim_main.cpp \
	  -CFLAGS "-Wall -Wextra $(FW_INC)" -LDFLAGS "$(abspath obj_fw/libctrlfw.a)" -o Vmbx_cosim
	@echo "======================================================================"

run-cosim: build-cosim
	./obj_cosim/Vmbx_cosim

# The per-interface own MAC on two real interfaces (lane FC): the contract
# elaborated for two by its generator into the build directory (never the
# tree), then the same suite on that RTL through both adapters, and on the host
# model compiled against that header (model_main.cpp). The variant's header
# directory comes first, so every include of mbx_contract.h finds it.
IF2      := obj_if2
IF2_GEN  := $(abspath $(IF2))/gen
IF2_RTL   = $(IF2_GEN)/KL_mbx_pkg.sv $(RTL_DIR)/KL_mbx_ring.sv $(RTL_DIR)/KL_mbx_rx.sv \
            $(RTL_DIR)/KL_mbx_tx.sv $(RTL_DIR)/KL_mbx_evt.sv $(IF2_GEN)/KL_mbx.sv \
            $(RTL_DIR)/KL_mbx_wb.sv $(RTL_DIR)/KL_mbx_axil.sv $(CHI_RTL) tb_mbx_top.sv
IF2_VFLAGS = $(subst -I$(CONTRACT_INC),-I$(IF2_GEN),$(VFLAGS))
CXX ?= c++

if2-gen:
	python3 -B $(ROOT)/sw/mailbox/gen_mailbox.py --variant-interfaces 2 --out $(IF2_GEN)

build-if2: build-if2-model | stack-pin
	$(VERILATOR) $(IF2_VFLAGS) -GHOST_P=0 --Mdir $(IF2)/obj_wb $(IF2_RTL) sim_main.cpp -o Vmbx_wb
	$(VERILATOR) $(IF2_VFLAGS) -GHOST_P=1 --Mdir $(IF2)/obj_axil $(IF2_RTL) sim_main.cpp -o Vmbx_axil

# Only this binary in the two-interface target compiles firmware sources.
build-if2-model: if2-gen | stack-pin
	$(CC) -std=c11 -O2 -Wall -Wextra -Werror -pedantic -I$(IF2_GEN) $(FW_INC) \
	  -c $(FW_DIR)/host/mbx_model.c -o $(IF2)/mbx_model.o
	$(CXX) -std=c++17 -O2 -Wall -Wextra -Werror -I$(IF2_GEN) -I. -I$(FW_DIR)/test $(FW_INC) \
	  model_main.cpp $(IF2)/mbx_model.o -o $(IF2)/Vmbx_model
	@echo "======================================================================"

run-if2: build-if2
	./$(IF2)/obj_wb/Vmbx_wb 0
	./$(IF2)/obj_axil/Vmbx_axil 1
	./$(IF2)/Vmbx_model

# The record mover (#665, owner decision 2026-10-29) is its own top: the bench
# answers its host port and its DMA port with models, so no mailbox is built,
# and tb_mbx_top's BENCH_P is no parameter of its.
DMA_RTL    = $(RTL_DIR)/KL_mbx_pkg.sv $(RTL_DIR)/KL_mbx_dma.sv
DMA_VFLAGS = $(subst -GBENCH_P=1,,$(subst --top-module $(TOP),--top-module KL_mbx_dma,$(VFLAGS)))

# The emitted register decode against the contract, on five contracts and four
# images of them (#1431), and its planted defects (#1321). KL_mbx is its own top here: no adapter, no BENCH_P.
# The bench reads the decode's own signals, so they stay visible.
DECODE_VFLAGS = $(subst -GBENCH_P=1,,$(subst --top-module $(TOP),--top-module KL_mbx,$(VFLAGS))) --public-flat-rw
DECODE_JOBS ?= 2
# INDEX/TOTAL: every TOTAL-th of its runs, for a CI worker (ci_run.py)
DECODE_PART ?= 0/1

run-decode:
	python3 -B decode_check.py --out obj_decode --selftest --jobs $(DECODE_JOBS) --part $(DECODE_PART)

print-decode-vflags:
	@printf '%s\n' $(VERILATOR) $(DECODE_VFLAGS)

run-dma:
	$(VERILATOR) $(DMA_VFLAGS) --Mdir obj_dma $(DMA_RTL) dma_main.cpp -o Vmbx_dma
	@echo "======================================================================"
	./obj_dma/Vmbx_dma

# run-dma is the positive control of the mover's planted defects
dma-mutants: run-dma
	python3 -B dma_mutants.py

print-dma-vflags:
	@printf '%s\n' $(VERILATOR) $(DMA_VFLAGS)

# run-wb and run-axil are this arm's positive controls, hence the prerequisites
mutants-quick: run-wb run-axil
	python3 -B mutants.py --quick

mutants:
	python3 -B mutants.py

# mutants.py builds its copies with this recipe, read through this target.
print-vflags:
	@printf '%s\n' $(VERILATOR) $(VFLAGS)

clean:
	rm -rf obj_wb obj_axil obj_wrap_wb obj_wrap_axil obj_entries_* obj_cosim obj_fw obj_if2 obj_dma obj_decode
