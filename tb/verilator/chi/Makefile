# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
#
# Verilator verification of the control host interface (#1096): the CHI
# block (KL_chi_regs) on its own, and the wrapper (KL_chi_top) through each
# bus adapter in the forms a shell builds.
#   make          - every leg below, then every planted defect (mutants.py)
#   make run-<leg> - one leg (the names are LEGS)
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
#   wrap_soft   KL_chi_top as the soft-core SoC builds it (#1097): Wishbone,
#               the record mover on the mailbox port with its registers in
#               the SoC's CSR bank (DMA_P, not MOVER_P), no PHY pins, no
#               reload (wrap_main.cpp)
#   wrap_hard   KL_chi_top as a hard-core shell builds it: AXI4-Lite from a
#               Zynq processing system, no mover, PHY pins on two
#               interfaces, reload
#   wrap_wb_all  every block on Wishbone: the mover's registers in the
#               window (MOVER_P), PHY pins, reload
#   wrap_axi_all every block on AXI4-Lite, eight interfaces: the AXI probe
#               then covers every block of the window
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

# The contract headers the benches include: the tracked ones.
INC := -I$(abspath $(ROOT))/sw/firmware/ctrl/chi -I$(abspath $(ROOT))/sw/firmware/ctrl/mbx

REGS_RTL = $(CHI_DIR)/KL_chi_pkg.sv $(CHI_DIR)/KL_chi_regs.sv
WRAP_RTL = $(MBX_DIR)/KL_mbx_pkg.sv $(CHI_DIR)/KL_chi_pkg.sv $(MBX_DIR)/KL_mbx_ring.sv $(MBX_DIR)/KL_mbx_rx.sv \
           $(MBX_DIR)/KL_mbx_tx.sv $(MBX_DIR)/KL_mbx_evt.sv $(MBX_DIR)/KL_mbx.sv $(MBX_DIR)/KL_mbx_wb.sv \
           $(MBX_DIR)/KL_mbx_axil.sv $(MBX_DIR)/KL_mbx_dma.sv $(CHI_DIR)/KL_chi_regs.sv $(CHI_DIR)/KL_chi_core.sv \
           $(CHI_DIR)/KL_chi_top.sv

# -Werror-USERERROR: an elaboration $error is a failed build, never a warning.
# -Werror-PINMISSING / -Werror-UNDRIVEN: a dropped binding is refused by name.
# The mailbox's own -Wno set (tb/verilator/mbx), since the wrapper legs build it.
VFLAGS = --cc --exe --build -j $(VBUILD_JOBS) -Wall -Wno-fatal -Werror-USERERROR -Werror-PINMISSING \
         -Werror-UNDRIVEN -Wno-DECLFILENAME -Wno-UNUSEDPARAM -Wno-UNUSEDSIGNAL \
         -CFLAGS "-std=c++17 $(OPT) -Wall -Wextra $(INC)"

# The image identity every wrapper leg is built with, as the parameter and as the bench's expectation.
BUILD_G := -GBUILD_P=64\'h0123456789ABCDEF
BUILD_D := -DCHI_TB_BUILD=0x0123456789ABCDEFull

LEGS = regs_min regs_full wrap_soft wrap_hard wrap_wb_all wrap_axi_all

TOP_regs_min  = KL_chi_regs
SRC_regs_min  = $(REGS_RTL) regs_main.cpp
G_regs_min    =
D_regs_min    = -DCHI_TB_PHY_PINS=0 -DCHI_TB_INTERFACES=1 -DCHI_TB_RELOAD=0 -DCHI_TB_MOVER=0

TOP_regs_full = KL_chi_regs
SRC_regs_full = $(REGS_RTL) regs_main.cpp
G_regs_full   = -GPHY_PINS_P=1 -GINTERFACES_P=2 -GRELOAD_P=1 -GMOVER_P=1
D_regs_full   = -DCHI_TB_PHY_PINS=1 -DCHI_TB_INTERFACES=2 -DCHI_TB_RELOAD=1 -DCHI_TB_MOVER=1

TOP_wrap_soft = KL_chi_top
SRC_wrap_soft = $(WRAP_RTL) wrap_main.cpp
G_wrap_soft   = -GBUS_P=0 -GCPU_P=0 -GCTRL_MHZ_P=100 -GDMA_P=1 $(BUILD_G)
D_wrap_soft   = -DCHI_TB_BUS=0 -DCHI_TB_CPU=0 -DCHI_TB_MHZ=100 -DCHI_TB_DMA=1 -DCHI_TB_MOVER=0 -DCHI_TB_PHY_PINS=0 \
                -DCHI_TB_INTERFACES=1 -DCHI_TB_RELOAD=0 $(BUILD_D)

TOP_wrap_hard = KL_chi_top
SRC_wrap_hard = $(WRAP_RTL) wrap_main.cpp
G_wrap_hard   = -GBUS_P=1 -GCPU_P=1 -GCTRL_MHZ_P=125 -GPHY_PINS_P=1 -GINTERFACES_P=2 -GRELOAD_P=1 $(BUILD_G)
D_wrap_hard   = -DCHI_TB_BUS=1 -DCHI_TB_CPU=1 -DCHI_TB_MHZ=125 -DCHI_TB_DMA=0 -DCHI_TB_MOVER=0 -DCHI_TB_PHY_PINS=1 \
                -DCHI_TB_INTERFACES=2 -DCHI_TB_RELOAD=1 $(BUILD_D)

TOP_wrap_wb_all = KL_chi_top
SRC_wrap_wb_all = $(WRAP_RTL) wrap_main.cpp
G_wrap_wb_all   = -GBUS_P=0 -GCPU_P=0 -GCTRL_MHZ_P=100 -GDMA_P=1 -GMOVER_P=1 -GPHY_PINS_P=1 -GINTERFACES_P=2 \
                  -GRELOAD_P=1 $(BUILD_G)
D_wrap_wb_all   = -DCHI_TB_BUS=0 -DCHI_TB_CPU=0 -DCHI_TB_MHZ=100 -DCHI_TB_DMA=1 -DCHI_TB_MOVER=1 \
                  -DCHI_TB_PHY_PINS=1 -DCHI_TB_INTERFACES=2 -DCHI_TB_RELOAD=1 $(BUILD_D)

TOP_wrap_axi_all = KL_chi_top
SRC_wrap_axi_all = $(WRAP_RTL) wrap_main.cpp
G_wrap_axi_all   = -GBUS_P=1 -GCPU_P=1 -GCTRL_MHZ_P=125 -GDMA_P=1 -GMOVER_P=1 -GPHY_PINS_P=1 -GINTERFACES_P=8 \
                   -GRELOAD_P=1 $(BUILD_G)
D_wrap_axi_all   = -DCHI_TB_BUS=1 -DCHI_TB_CPU=1 -DCHI_TB_MHZ=125 -DCHI_TB_DMA=1 -DCHI_TB_MOVER=1 \
                   -DCHI_TB_PHY_PINS=1 -DCHI_TB_INTERFACES=8 -DCHI_TB_RELOAD=1 $(BUILD_D)

.PHONY: all mutants clean $(addprefix run-,$(LEGS))
all: $(addprefix run-,$(LEGS)) mutants

# One recipe for every leg; its top, sources, parameters and defines are the leg's variables above.
$(addprefix run-,$(LEGS)): run-%:
	$(VERILATOR) $(VFLAGS) --top-module $(TOP_$*) $(G_$*) -CFLAGS "-Wall -Wextra $(D_$*)" --Mdir $(OBJ)/obj_$* $(SRC_$*) -o V$*
	@echo "======================================================================"
	$(OBJ)/obj_$*/V$*

# The legs are the planted defects' positive controls, hence the prerequisites.
mutants: $(addprefix run-,$(LEGS))
	python3 -B mutants.py

clean:
	rm -rf $(addprefix obj_,$(LEGS)) obj_mut
