# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
#
# The gPTP timestamp unit (hdl/ieee8021as/gptp_tsu/KL_gptp_tsu.sv, #884) beside the plane's own transmit-time module.
#   make            the run, then every planted defect
#   make run        the run alone
#   make mutants    the planted defects alone (mutants.py), MUTANT_JOBS at once
VERILATOR ?= verilator
VERILATOR_JOBS ?= 8
HDL  = ../../../hdl
TSU ?= $(HDL)/ieee8021as/gptp_tsu/KL_gptp_tsu.sv
MDIR ?= obj_dir
MUTANT_JOBS ?= 4
SRCS = $(HDL)/ieee8021as/gptp_tsu/KL_gptp_tsu_pkg.sv $(TSU) \
       $(HDL)/ieee8021as/gptp_plane/KL_gptp_txret.sv \
       $(HDL)/ieee8021as/gptp_plane/KL_gptp_gmii_launch.sv \
       $(HDL)/common/cdc_pulse.sv $(HDL)/common/cdc_handshake.sv tb_gptp_tsu.sv
VFLAGS = --cc --exe --build -j $(VERILATOR_JOBS) -Wall -Wno-fatal -Werror-USERERROR -Werror-PINMISSING -Werror-UNDRIVEN \
         -Wno-DECLFILENAME -Wno-UNUSEDSIGNAL -Wno-UNUSEDPARAM -Wno-PINCONNECTEMPTY -Wno-WIDTHEXPAND -Wno-WIDTHTRUNC \
         -Wno-GENUNNAMED -Wno-PROCASSINIT -CFLAGS "-std=c++17 -O2 -Wall -Wextra"

.PHONY: all build run run-planted mutants clean

all: run mutants

build:
	$(VERILATOR) $(VFLAGS) --top-module tb_gptp_tsu --Mdir $(MDIR) $(SRCS) sim_main.cpp -o Vtb_gptp_tsu

run: build
	$(abspath $(MDIR))/Vtb_gptp_tsu

# A planted copy of the module (mutants.py) under the harness and the runtime that the golden build compiled into
# SHARED. Only the module differs, so only the model is compiled; its header must be the same file.
run-planted:
	$(VERILATOR) $(filter-out --exe --build,$(VFLAGS)) --top-module tb_gptp_tsu --Mdir $(MDIR) $(SRCS)
	cmp $(SHARED)/Vtb_gptp_tsu.h $(MDIR)/Vtb_gptp_tsu.h
	$(MAKE) -C $(MDIR) -f Vtb_gptp_tsu.mk Vtb_gptp_tsu__ALL.a
	$(CXX) -o $(MDIR)/Vtb_gptp_tsu $(addprefix $(SHARED)/,sim_main.o verilated.o verilated_threads.o) \
	  $(MDIR)/Vtb_gptp_tsu__ALL.a -pthread -latomic
	$(abspath $(MDIR))/Vtb_gptp_tsu

mutants:
	python3 mutants.py --jobs $(MUTANT_JOBS)

clean:
	rm -rf obj_dir
