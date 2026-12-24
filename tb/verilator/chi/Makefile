# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
#
# Verilator verification of the control host interface (#1096): the CHI
# block (KL_chi_regs) on its own, and the wrapper (KL_chi_top) through each
# bus adapter in the forms a shell builds.
#   make          - every leg below, the elaboration refusals, then every
#                   planted defect (mutants.py)
#   make run-<leg> - one leg (the names are LEGS)
#   make refusals - the wrapper elaboration must refuse (below)
#   make mutants  - the planted defects alone, after the legs they plant into
#   make clean    - remove build artifacts
#
# The mailbox suite itself runs unchanged through the wrapper, once per
# adapter, in tb/verilator/mbx (its run-wrap target).
#
# THE LEGS. Each is one build of one bench with the parameters of one form,
# and the same values as -D defines, so the bench knows what to expect:
#   regs_min    KL_chi_regs as the soft core builds it: no PHY pins, no
#               reload, no mover, one interface (regs_main.cpp)
#   regs_full   KL_chi_regs with PHY pins on two interfaces, reload, mover
#   regs_eight  the same at every PHY slot (CHI_PHY_SLOTS, 8): the widest
#               SHAPE.INTERFACES, and the value a contract 1.0 host would read
#               as 0 from its 3-bit field (chi_v1_reader.hpp)
#   wrap_soft   KL_chi_top as the soft-core SoC builds it (#1097): Wishbone,
#               the record mover on the mailbox port with its registers in
#               the SoC's CSR bank (DMA_P, not MOVER_P), no PHY pins, no
#               reload (wrap_main.cpp)
#   wrap_hard   KL_chi_top as a hard-core shell builds it: AXI4-Lite from a
#               Zynq processing system, no mover, PHY pins on two
#               interfaces, reload
#   wrap_wb_all  every block on Wishbone: the mover's registers in the
#               window (MOVER_P), PHY pins, reload
#   wrap_axi_all every block on AXI4-Lite, at the most interfaces the mailbox's
#               register map holds (2: gen_mailbox.py refuses a third's GM
#               registers): the AXI probe then covers every block of the window
#
# A wrapper leg's mailbox has the leg's interface count (IF_<leg>), as KL_chi_core
# requires: the tracked mailbox at one, else the generator's variant written
# into $(OBJ)/obj_mbx_if<N> (gen_mailbox.py --variant-interfaces), its header
# first on the bench's include path.
#
# THE REFUSAL. A wrapper whose INTERFACES_P is not its mailbox's count must not
# elaborate (KL_chi_core g_bad_if): one is elaborated and must fail with that
# message. wrap_soft is its positive control: the same sources at the
# mailbox's count elaborate and pass.
#
# CHI_DIR is overridable so mutants.py builds a planted COPY of the chi RTL
# with this same recipe, into its own OBJ directory. OPT is the C++
# optimisation: the legs build at -O2 as every suite does; mutants.py builds
# its copies at -O0, since a planted copy only has to fail and its compile,
# not its few thousand cycles, is what it costs.

VERILATOR ?= verilator
VBUILD_JOBS ?= 0
ROOT    := ../../..
CHI_DIR ?= $(ROOT)/hdl/milan/chi
MBX_DIR := $(ROOT)/hdl/milan/mailbox
OBJ     ?= .
OPT     ?= -O2

# The contract headers the benches include: the tracked ones, after a leg's own mailbox variant (mbx_inc).
INC := -I$(abspath $(ROOT))/sw/firmware/ctrl/chi -I$(abspath $(ROOT))/sw/firmware/ctrl/mbx
GEN_MBX := python3 -B $(ROOT)/sw/mailbox/gen_mailbox.py

# mbx_src,N: the directory of the package and top of a mailbox of N interfaces; mbx_inc,N: its header's include.
mbx_src = $(if $(filter 1,$(1)),$(MBX_DIR),$(OBJ)/obj_mbx_if$(1))
mbx_inc = $(if $(filter 1,$(1)),,-I$(abspath $(OBJ)/obj_mbx_if$(1)))

REGS_RTL = $(CHI_DIR)/KL_chi_pkg.sv $(CHI_DIR)/KL_chi_regs.sv
# wrap_rtl,N: the wrapper's sources around a mailbox of N interfaces.
wrap_rtl = $(call mbx_src,$(1))/KL_mbx_pkg.sv $(CHI_DIR)/KL_chi_pkg.sv $(MBX_DIR)/KL_mbx_ring.sv \
           $(MBX_DIR)/KL_mbx_rx.sv $(MBX_DIR)/KL_mbx_tx.sv $(MBX_DIR)/KL_mbx_evt.sv $(call mbx_src,$(1))/KL_mbx.sv \
           $(MBX_DIR)/KL_mbx_wb.sv $(MBX_DIR)/KL_mbx_axil.sv $(MBX_DIR)/KL_mbx_dma.sv $(CHI_DIR)/KL_chi_regs.sv \
           $(CHI_DIR)/KL_chi_core.sv $(CHI_DIR)/KL_chi_top.sv

# -Werror-USERERROR: an elaboration $error is a failed build, never a warning.
# -Werror-PINMISSING / -Werror-UNDRIVEN: a dropped binding is refused by name.
# The mailbox's own -Wno set (tb/verilator/mbx), since the wrapper legs build it.
VFLAGS = --cc --exe --build -j $(VBUILD_JOBS) -Wall -Wno-fatal -Werror-USERERROR -Werror-PINMISSING \
         -Werror-UNDRIVEN -Wno-DECLFILENAME -Wno-UNUSEDPARAM -Wno-UNUSEDSIGNAL \
         -CFLAGS "-std=c++17 $(OPT) -Wall -Wextra"

# The image identity every wrapper leg is built with, as the parameter and as the bench's expectation.
BUILD_G := -GBUILD_P=64\'h0123456789ABCDEF
BUILD_D := -DCHI_TB_BUILD=0x0123456789ABCDEFull

LEGS = regs_min regs_full regs_eight wrap_soft wrap_hard wrap_wb_all wrap_axi_all

# The register legs build no mailbox; the contract 1.0 host they check against is its own unit.
REGS_SRC = $(REGS_RTL) regs_main.cpp chi_v1_reader.cpp

TOP_regs_min  = KL_chi_regs
SRC_regs_min  = $(REGS_SRC)
IF_regs_min   = 1
G_regs_min    =
D_regs_min    = -DCHI_TB_PHY_PINS=0 -DCHI_TB_INTERFACES=1 -DCHI_TB_RELOAD=0 -DCHI_TB_MOVER=0

TOP_regs_full = KL_chi_regs
SRC_regs_full = $(REGS_SRC)
IF_regs_full  = 1
G_regs_full   = -GPHY_PINS_P=1 -GINTERFACES_P=2 -GRELOAD_P=1 -GMOVER_P=1
D_regs_full   = -DCHI_TB_PHY_PINS=1 -DCHI_TB_INTERFACES=2 -DCHI_TB_RELOAD=1 -DCHI_TB_MOVER=1

TOP_regs_eight = KL_chi_regs
SRC_regs_eight = $(REGS_SRC)
IF_regs_eight  = 1
G_regs_eight   = -GPHY_PINS_P=1 -GINTERFACES_P=8 -GRELOAD_P=1 -GMOVER_P=1
D_regs_eight   = -DCHI_TB_PHY_PINS=1 -DCHI_TB_INTERFACES=8 -DCHI_TB_RELOAD=1 -DCHI_TB_MOVER=1

TOP_wrap_soft = KL_chi_top
IF_wrap_soft  = 1
SRC_wrap_soft = $(call wrap_rtl,$(IF_wrap_soft)) wrap_main.cpp
G_wrap_soft   = -GBUS_P=0 -GCPU_P=0 -GCTRL_MHZ_P=100 -GDMA_P=1 $(BUILD_G)
D_wrap_soft   = -DCHI_TB_BUS=0 -DCHI_TB_CPU=0 -DCHI_TB_MHZ=100 -DCHI_TB_DMA=1 -DCHI_TB_MOVER=0 -DCHI_TB_PHY_PINS=0 \
                -DCHI_TB_INTERFACES=1 -DCHI_TB_RELOAD=0 $(BUILD_D)

TOP_wrap_hard = KL_chi_top
IF_wrap_hard  = 2
SRC_wrap_hard = $(call wrap_rtl,$(IF_wrap_hard)) wrap_main.cpp
G_wrap_hard   = -GBUS_P=1 -GCPU_P=1 -GCTRL_MHZ_P=125 -GPHY_PINS_P=1 -GINTERFACES_P=2 -GRELOAD_P=1 $(BUILD_G)
D_wrap_hard   = -DCHI_TB_BUS=1 -DCHI_TB_CPU=1 -DCHI_TB_MHZ=125 -DCHI_TB_DMA=0 -DCHI_TB_MOVER=0 -DCHI_TB_PHY_PINS=1 \
                -DCHI_TB_INTERFACES=2 -DCHI_TB_RELOAD=1 $(BUILD_D)

TOP_wrap_wb_all = KL_chi_top
IF_wrap_wb_all  = 2
SRC_wrap_wb_all = $(call wrap_rtl,$(IF_wrap_wb_all)) wrap_main.cpp
G_wrap_wb_all   = -GBUS_P=0 -GCPU_P=0 -GCTRL_MHZ_P=100 -GDMA_P=1 -GMOVER_P=1 -GPHY_PINS_P=1 -GINTERFACES_P=2 \
                  -GRELOAD_P=1 $(BUILD_G)
D_wrap_wb_all   = -DCHI_TB_BUS=0 -DCHI_TB_CPU=0 -DCHI_TB_MHZ=100 -DCHI_TB_DMA=1 -DCHI_TB_MOVER=1 \
                  -DCHI_TB_PHY_PINS=1 -DCHI_TB_INTERFACES=2 -DCHI_TB_RELOAD=1 $(BUILD_D)

TOP_wrap_axi_all = KL_chi_top
IF_wrap_axi_all  = 2
SRC_wrap_axi_all = $(call wrap_rtl,$(IF_wrap_axi_all)) wrap_main.cpp
G_wrap_axi_all   = -GBUS_P=1 -GCPU_P=1 -GCTRL_MHZ_P=125 -GDMA_P=1 -GMOVER_P=1 -GPHY_PINS_P=1 -GINTERFACES_P=2 \
                   -GRELOAD_P=1 $(BUILD_G)
D_wrap_axi_all   = -DCHI_TB_BUS=1 -DCHI_TB_CPU=1 -DCHI_TB_MHZ=125 -DCHI_TB_DMA=1 -DCHI_TB_MOVER=1 \
                   -DCHI_TB_PHY_PINS=1 -DCHI_TB_INTERFACES=2 -DCHI_TB_RELOAD=1 $(BUILD_D)

.PHONY: all refusals mutants clean $(addprefix run-,$(LEGS))
all: $(addprefix run-,$(LEGS)) refusals mutants

# One recipe for every leg; its top, sources, parameters and defines are the leg's variables above. A leg whose
# mailbox has more than one interface first writes that mailbox's variant.
$(addprefix run-,$(LEGS)): run-%:
	$(if $(filter 1,$(IF_$*)),,$(GEN_MBX) --variant-interfaces $(IF_$*) --out $(OBJ)/obj_mbx_if$(IF_$*))
	$(VERILATOR) $(VFLAGS) --top-module $(TOP_$*) $(G_$*) -CFLAGS "$(call mbx_inc,$(IF_$*)) $(INC) -Wall -Wextra $(D_$*)" \
	  --Mdir $(OBJ)/obj_$* $(SRC_$*) -o V$*
	@echo "======================================================================"
	$(OBJ)/obj_$*/V$*

# refuse,NAME,PARAMETERS,MESSAGE: elaborate KL_chi_top around the one-interface mailbox with PARAMETERS, and
# require that elaboration fails with MESSAGE (a check each: refused, and refused for that reason).
define refuse
	mkdir -p $(OBJ)/obj_refusals
	! $(VERILATOR) --lint-only -Wno-fatal -Werror-USERERROR --top-module KL_chi_top $(2) $(call wrap_rtl,1) \
	  > $(OBJ)/obj_refusals/$(1).log 2>&1
	grep -qF "$(3)" $(OBJ)/obj_refusals/$(1).log
endef

refusals:
	$(call refuse,interfaces,-GDMA_P=1 -GINTERFACES_P=2,INTERFACES_P is not the mailbox's interface count)
	@echo "== chi elaboration refusal: checks: 2   failures: 0 =="

# The legs are the planted defects' positive controls, hence the prerequisites.
mutants: $(addprefix run-,$(LEGS))
	python3 -B mutants.py

clean:
	rm -rf $(addprefix obj_,$(LEGS)) obj_mut obj_mbx_if2 obj_refusals
