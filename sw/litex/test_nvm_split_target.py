#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The graders and the planted defects of the saved-state store's simulation on the split CPU (#665, #1230).

Runs the self-test of tb/verilator/nvm_split_target, whose README.md says what it holds. The simulation itself takes
hours and is not run here."""
import sys

from ctrl_sim_member import member

if __name__ == '__main__':
    sys.exit(member('nvm_split_target', r'checks: [1-9]\d*   failures: 0', '--self-test'))
