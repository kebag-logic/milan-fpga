#!/bin/sh
# Open-synthesis cone comparison for the two #116 registers.
# Usage: cone_probe.sh <exported-tree> <work-dir> <out.txt>
# sv2v, then yosys generic gates without ABC (the structure the RTL states),
# flattened; cone_probe.py then prints the cones of the release countdown
# and of the reservation register. Not a vendor timing run.
set -eu
tree=$(cd "$1" && pwd); work=$2
out=$(cd "$(dirname "$3")" && pwd)/$(basename "$3")
here=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$work"; cd "$work"
cp "$tree/tb/verilator/engine/gptp_ucode.hex" .
h=$tree/hdl
sv2v -w engine.v "$h/ucpu/gptp_ucpu_pkg.sv" "$h/ucpu/KL_gptp_ucpu.sv" \
  "$h/wire/KL_gptp_rx_parser.sv" "$h/wire/KL_gptp_tx_slot.sv" \
  "$h/common/KL_gptp_timer.sv" "$h/top/KL_gptp_engine.sv"
# yosys refuses $time inside the simulation-only $display checks; synthesis
# drops $display, so a constant there changes no cell.
sed -i 's/\$time/0/g; s/%0t/%0d/g' engine.v
yosys -q -l yosys.log -p "read_verilog engine.v; synth -top KL_gptp_engine -flatten -noabc; write_json gates.json"
python3 -I "$here/cone_probe.py" gates.json ann_fin_wait_r ann_ctx_busy_r > "$out"
