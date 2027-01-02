# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Have the vendor tool prove that a domain's reset is on a global line (#1435)."""

from pathlib import Path
from typing import Any

CHECK_TCL = Path(__file__).resolve().with_name("reset_line_check.tcl")


def add_reset_line_check(platform: Any, domain: Any) -> None:
    """End a build whose reset of `domain` is not on a global line, or whose chip has too few of these lines.

    The net's name comes from the namespace of the build, as the clocks' names do (clock_constraints.py)."""
    if not CHECK_TCL.is_file():     # here, and not inside the tool after placement
        raise RuntimeError(f"missing {CHECK_TCL}: no build may run without the check of the reset's line (#1435)")
    toolchain = platform.toolchain
    # LiteX formats the commands before placement once more, so the braces that Tcl needs around the path are doubled
    toolchain.pre_placement_commands += ["source {{%s}}" % CHECK_TCL, "kl_global_lines_left"]
    toolchain.pre_routing_commands.add("kl_reset_on_global_line {reset}", reset=domain.rst)
