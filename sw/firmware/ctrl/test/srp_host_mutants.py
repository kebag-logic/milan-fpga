# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""THE DRAIN's registration figures as the firmware takes them at the host shape (1, 1, 2) alone (#983), whose host
header states them as budgets: a record's charge (CTRL_LOOP_SRP_REG_US), THE SETTLE (CTRL_LOOP_SETTLE_ALONE) and THE
TRANSMIT's re-declarations in a call of their own (CTRL_LOOP_DECLARE_ALONE). Each defect departs from its figure at the
host shape and nowhere else, so every FPGA campaign passes it; test_ctrl_firmware.py plants them in the host shape's
campaign alone, at the host profile's entity, which srp_arms.arm_srp builds as the host platform's program."""
from __future__ import annotations

from collections.abc import Callable
from typing import TypeVar

from srp_drain_mutants import CHARGE, REDECLARE, SETTLE

T = TypeVar("T")
#: The name every defect here starts with.
PREFIX = "srp-983-host-"
#: The host profile's entity, under configs/, that the campaign plants them at.
ENTITY = "host/endstation_host_example"
HOST = "CTRL_LOOP_SHAPE(1u, 1u, 2u)"


def defects(kind: Callable[..., T]) -> tuple[T, ...]:
    """Every defect, built with srp_mutants.Defect."""
    return (
        kind(PREFIX + "charge-over-the-budget", CHARGE,
             "return CTRL_LOOP_SRP_UNIT_US + CTRL_LOOP_SRP_REG_US * values;",
             f"return CTRL_LOOP_SRP_UNIT_US + (CTRL_LOOP_SRP_REG_US + ({HOST} ? 1u : 0u)) * values;",
             "a Talker Advertise's two values"),
        kind(PREFIX + "settle-in-the-records-pass", SETTLE,
             "const bool settles = CTRL_LOOP_SETTLE_ALONE && app->loop.drain_taken != 0u;",
             f"const bool settles = CTRL_LOOP_SETTLE_ALONE && !{HOST} && app->loop.drain_taken != 0u;",
             "the record's pass leaves ACMP's completion owed", path="app/ctrl_app_srp.c", suite="test_acmp_mbx.cpp"),
        kind(PREFIX + "redeclaration-built-at-once", REDECLARE,
             "if (k == MBX_N_IF && CTRL_LOOP_DECLARE_ALONE && !declared_alone && m->declarations != 0u) {",
             f"if (k == MBX_N_IF && CTRL_LOOP_DECLARE_ALONE && !{HOST} && !declared_alone && m->declarations != 0u) {{",
             "the call that re-declared builds nothing"),
    )
