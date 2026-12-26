# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
#
# A shape a module's elaboration guard must refuse, for the module benches.
# A guard no build ever trips proves nothing, so each guard has a leg here.
#
# $(call refuse,NAME,TOP,FLAGS AND SOURCES,MESSAGE) elaborates TOP and requires
# that it fails, and that MESSAGE, the guard's own words, is why. -Wno-fatal
# leaves the guard as the only thing that can stop it: another warning on a
# shape nothing is built for must not pass for the refusal.
define refuse
	mkdir -p obj_refusals
	! $(VERILATOR) --lint-only -Wno-fatal -Werror-USERERROR --top-module $(2) $(3) > obj_refusals/$(1).log 2>&1
	grep -qF "$(4)" obj_refusals/$(1).log
	@echo "[PASS] $(1): refused at elaboration by its own guard"
endef
