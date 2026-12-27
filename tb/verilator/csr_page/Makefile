# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
#
# The register page docs/reference/REGISTER_MAP.md, held to the compiled CSR block.
#   make          - the read tables, then the reset values with every planted defect
#   make reset    - the reset values of the page alone, in both placements
#   make tables   - the page's read tables alone
#   make plants   - the clean copies and the planted defects of the reset sweep
#   make clean    - nothing to remove: every build stands in a temporary directory
#
# PLANT_JOBS controls are built at once.

export VERILATOR ?= verilator
export VERILATOR_JOBS ?= 2
PLANT_JOBS ?= 2

.PHONY: all reset tables plants clean
all: tables plants

reset:
	python3 reset_sweep.py --jobs $(PLANT_JOBS)

tables:
	python3 ../../../scripts/register_read_sweep.py

plants:
	python3 plants.py --jobs $(PLANT_JOBS)

clean:
