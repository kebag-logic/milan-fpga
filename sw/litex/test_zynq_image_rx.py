#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""What the Zynq-7020 image receives without the receive filter.

Runs tb/verilator/zynq_image_rx, whose README.md says what it checks."""
import sys

from ctrl_sim_member import member

if __name__ == '__main__':
    sys.exit(member('zynq_image_rx', r'zynq_image_rx: PASS', '--build-dir', '{out}'))
