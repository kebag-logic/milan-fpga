#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The instruction cache's own read port on the program memory (#1409).

Runs tb/verilator/ctrl_fetch_port, whose README.md says what it grades."""
import sys

from ctrl_sim_member import member

if __name__ == '__main__':
    sys.exit(member('ctrl_fetch_port', 'ctrl_fetch_port: PASS', '--build-dir', '{out}'))
