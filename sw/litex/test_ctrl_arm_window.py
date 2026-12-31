#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The control host interface window as an ARM reaches it, alone and in the whole image.

Runs tb/verilator/ctrl_arm_window, whose README.md says what it checks."""
import sys

from ctrl_sim_member import member

if __name__ == '__main__':
    sys.exit(member('ctrl_arm_window', r'ctrl_arm_window: PASS', '--build-dir', '{out}'))
