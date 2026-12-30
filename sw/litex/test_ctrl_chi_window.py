#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Every part of the control host interface window, as the split CPU reaches it (#1097, #1230).

Runs tb/verilator/ctrl_chi_window, whose README.md says what it grades."""
import sys

from ctrl_sim_member import member

if __name__ == '__main__':
    sys.exit(member('ctrl_chi_window', r'ctrl_chi_window: PASS \(0 finding\(s\)\)', '--build-dir', '{out}'))
