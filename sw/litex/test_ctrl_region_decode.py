#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The split CPU's fetch and load decode at the edges of its control regions (#791, #1230).

Runs tb/verilator/ctrl_region_decode, whose README.md says what it grades."""
import sys

from ctrl_sim_member import member

if __name__ == '__main__':
    sys.exit(member('ctrl_region_decode', r'ctrl_region_decode: PASS \(0 finding\(s\)\)', '--build-dir', '{out}'))
