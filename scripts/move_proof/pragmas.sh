# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
#
# The vendor pragmas scripts/move_proof.sh and scripts/comment_proof.sh refuse, sourced by both. A synthesis
# tool that reads the SystemVerilog itself obeys them (Vivado: syn/ooc/milan_datapath_ooc.tcl), while sv2v
# drops every comment, so neither the solver nor a netlist compare can see one.
set -Eeuo pipefail  # as both callers already run; sourcing must not loosen it

# Pragma words wherever they stand, as whole words in any case.
PRAGMA_WORDS='pragma|synopsys|translate_off|translate_on|full_case|parallel_case'
# A comment whose first word is synthesis, the prefix of Vivado's pragmas (// synthesis translate_off).
PRAGMA_COMMENT_RE='(//|/\*)[[:space:]!*/]*synthesis([^A-Za-z0-9_]|$)'
# The pragmas that switch the lines after them off for the vendor tool, until the next one, which may sit
# in another file: refused in every file a record reads, not only in the files that changed.
TRANSLATE_WORDS='translate_off|translate_on'

pragma_line() {  # <file>: the first line of the file that holds a pragma, as NUMBER:TEXT; nothing when none does
  grep -m1 -n -i -w -E -- "$PRAGMA_WORDS" "$1" || grep -m1 -n -i -E -- "$PRAGMA_COMMENT_RE" "$1" || true
}

translate_line() {  # <file>: the first line of the file that holds a translate pragma; nothing when none does
  grep -m1 -n -i -w -E -- "$TRANSLATE_WORDS" "$1" || true
}
