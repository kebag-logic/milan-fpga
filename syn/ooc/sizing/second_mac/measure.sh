#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
#
# measure.sh - the LUT and FF of #962 round 1's two designs (docs/design/SECOND_MAC.md), by syn/yosys/ooc.sh's
# own program: sv2v, the elaboration guard, then `synth_xilinx -family xc7 -flatten` and `stat`, parsed into the
# same columns. Each top also runs hierarchy-preserving (`stat -top`), the README's second instrument.
#
#   syn/ooc/sizing/second_mac/measure.sh [OUT_DIR]
#
# Requires yosys 0.66 and sv2v v0.0.12 on PATH (syn/yosys/README.md, Tooling); the header records both and the
# sha256 of each binary. Exit 0 = every top measured; 1 = a top failed.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
R="$(cd "$HERE/../../../.." && pwd)"
OUT="${1:-$(mktemp -d)}"
mkdir -p "$OUT"
P="$R/hdl/ieee8021as/ptp_timestamp"
C="$R/hdl/common"
T="$R/hdl/ieee8021as/gptp_tsu/KL_gptp_tsu.sv"
STAGE="$R/tb/verilator/gptp_sw/KL_ptp_rate_stage.sv"

tops=(
  "timestamp_counter|$P/timestamp_counter.sv"
  "ptp_csr_sync|$P/ptp_csr_sync.sv"
  "KL_gptp_tsu|$T"
  "sz_tsu_lc|$T $HERE/sz_tsu_lc.sv"
  "KL_ptp_rate_stage|$STAGE"
  "KL_gptp_gmii_launch|$C/cdc_pulse.sv $C/cdc_handshake.sv $R/hdl/ieee8021as/gptp_plane/KL_gptp_gmii_launch.sv"
  "sz_a_if|$P/ptp_csr_sync.sv $P/timestamp_counter.sv $T $HERE/sz_a_if.sv"
  "sz_b_if|$P/ptp_csr_sync.sv $C/cdc_handshake.sv $T $STAGE $HERE/sz_b_if.sv"
  "sz_b_lc|$P/ptp_csr_sync.sv $P/timestamp_counter.sv $HERE/sz_b_lc.sv"
)

yv="$(yosys -V)"
sv="$(sv2v --version)"
printf '# yosys: %s\n# yosys sha256: %s\n' "$yv" "$(sha256sum "$(command -v yosys)" | cut -d' ' -f1)"
printf '# sv2v: %s\n# sv2v sha256: %s\n' "$sv" "$(sha256sum "$(command -v sv2v)" | cut -d' ' -f1)"
dirty=""
git -C "$R" diff --quiet HEAD -- || dirty=" with uncommitted changes"
printf '# tree: %s%s\n' "$(git -C "$R" rev-parse HEAD)" "$dirty"
printf '%-20s %-5s %6s %6s %6s %6s %6s %6s %6s\n' top mode LUT LUTRAM LUT_TOT FF CARRY4 DSP BRAM
status=0
for spec in "${tops[@]}"; do
  top="${spec%%|*}"
  read -r -a srcs <<< "${spec#*|}"
  if ! sv2v --top="$top" -I"$C" "${srcs[@]}" > "$OUT/$top.v" 2> "$OUT/$top.sv2v.err"; then
    reason=$(head -1 "$OUT/$top.sv2v.err")
    printf '%-20s sv2v FAIL: %s\n' "$top" "$reason"; status=1; continue
  fi
  if ! python3 -I "$R/syn/yosys/enforce_elaboration.py" "$OUT/$top.v"; then
    printf '%-20s elaboration guard FAIL\n' "$top"; status=1; continue
  fi
  for mode in flat hier; do
    json="$OUT/$top.$mode.json"
    if [ "$mode" = flat ]; then
      prog="read_verilog $OUT/$top.v; synth_xilinx -family xc7 -top $top -flatten; stat; tee -q -o $json stat -json"
    else
      prog="read_verilog $OUT/$top.v; synth_xilinx -family xc7 -top $top; tee -q -o $json stat -json -top $top"
    fi
    if ! yosys -q -l "$OUT/$top.$mode.log" -p "$prog" > /dev/null 2>&1; then
      printf '%-20s %-5s yosys FAIL (see %s)\n' "$top" "$mode" "$OUT/$top.$mode.log"; status=1; continue
    fi
    if ! python3 -I "$HERE/row.py" "$top" "$mode" "$json"; then
      status=1
    fi
  done
done
exit "$status"
