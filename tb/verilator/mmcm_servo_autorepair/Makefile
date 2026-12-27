# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
#
# KL_mmcm_drp_servo auto_repair REPAIR-path harness (roadmap 6 tail):
#   sim_autorepair.cpp -> VKL_mmcm_drp_servo : plants a WRONG CLKOUT0 divider
#     in the DRP-slave model (drp_model.h) and proves the exact XAPP888
#     read-modify-write repair sequence when auto_repair_i=1, and ZERO DRP
#     writes when auto_repair_i=0 (the default).
#     Built once per clock plan of sw/litex/milan_soc.py: the audio clock's
#     division from the VCO is 43 or 44 (#1192).
#   sim_gain.cpp       -> the gain each division gives at the silicon tick,
#     as the parameter and as the phase steps that leave the servo in a tick
#   refusals.py        -> the divisions and ticks that elaboration refuses
#   division_plants.py -> defects in the servo that these checks must name
#   make        - build and run, then the planted defects
#   make clean  - remove build artifacts
#
# This dir is standalone: it does NOT touch tb/verilator/mmcm_servo (the
# shared PS-lock / rails harnesses).

VERILATOR ?= verilator
RTL_DIR    = ../../../hdl

VFLAGS = --cc --exe --build -j 0 \
         -Wall -Wno-fatal -Werror-UNDRIVEN -Wno-DECLFILENAME -Wno-UNUSEDSIGNAL \
         -Wno-WIDTHEXPAND -Wno-WIDTHTRUNC -Wno-UNUSEDPARAM -Wno-EOFNEWLINE \
         -CFLAGS "-std=c++17 -O2 -Wall -Wextra"

SERVO_RTL ?= $(RTL_DIR)/ieee1722/crf/KL_mmcm_drp_servo.sv
COMMON = $(RTL_DIR)/common/cdc_pulse.sv $(RTL_DIR)/common/cdc_handshake.sv \
         $(SERVO_RTL)
DIVISIONS = 43 44
OBJ ?= ./obj_dir

# sim-compressed unit params (same scale as tb/verilator/mmcm_servo): 125 us
# tick, 4 ms window renormalized to the fixed ns/512ms CSR scale. The DRP
# repair sequence is timing-independent of these; they only keep activation
# fast. RELOCK_TOUT_P(20000) > the model relock_lat(500) so relock completes.
UNIT_G = -GTICK_CYC_P=3072 -GWIN_LOG2_P=5 "-GNOM_WIN_NS_P=64'd4000000" \
         -GNORM_SHIFT_P=7 -GRELOCK_TOUT_P=20000 \
         -GLOCK_THR_P=8192

.PHONY: all run refusals plants clean
all: run plants

# the silicon tick in windows of 4 ticks, on the same ns/512ms scale
GAIN_G = -GWIN_LOG2_P=2 "-GNOM_WIN_NS_P=64'd4000000" -GNORM_SHIFT_P=7

run: $(DIVISIONS:%=repair-%) $(DIVISIONS:%=gain-%) refusals

# DIVISION_TB selects the registers and the gain written down in the harnesses
repair-%:
	@mkdir -p $(OBJ)
	$(VERILATOR) $(VFLAGS) --top-module KL_mmcm_drp_servo $(UNIT_G) -GCLKOUT0_DIV_P=$* \
	  -CFLAGS "-DDIVISION_TB=$* -Wall -Wextra" -Mdir $(OBJ)/repair_$* $(COMMON) sim_autorepair.cpp -o Vautorepair_sim
	@echo "======================================================================"
	$(OBJ)/repair_$*/Vautorepair_sim

gain-%:
	@mkdir -p $(OBJ)
	$(VERILATOR) $(VFLAGS) --top-module KL_mmcm_drp_servo $(GAIN_G) -GCLKOUT0_DIV_P=$* \
	  -CFLAGS "-DDIVISION_TB=$* -Wall -Wextra" -Mdir $(OBJ)/gain_$* gain_probe.vlt $(COMMON) sim_gain.cpp -o Vgain_sim
	@echo "======================================================================"
	$(OBJ)/gain_$*/Vgain_sim

refusals:
	VERILATOR=$(VERILATOR) python3 refusals.py $(COMMON)

plants: run
	python3 division_plants.py

clean:
	rm -rf obj_dir
