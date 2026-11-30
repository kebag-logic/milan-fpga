# SPDX-License-Identifier: CERN-OHL-W-2.0
# vflags_jobs.mk - review probe: read after a suite Makefile (make -f Makefile -f vflags_jobs.mk), it caps
# Verilator's build parallelism at VJOBS (default 4) instead of the suite's -j 0 (every CPU), changing nothing else.
VJOBS ?= 4
VFLAGS := $(subst --build -j 0,--build -j $(VJOBS),$(VFLAGS))
