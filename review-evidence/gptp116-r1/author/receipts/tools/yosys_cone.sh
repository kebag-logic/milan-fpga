#!/usr/bin/env bash
# yosys_cone.sh <repo> <out-dir>: synthesize the engine of <repo> with sv2v + yosys synth_xilinx
# (an open, vendor-free stand-in: no Vivado on this lane) and report the cell totals and the longest
# combinational path in cells (ltp -noff), before and after a change.
set -euo pipefail
repo=$(readlink -f "$1") out=$2
mkdir -p "$out"; cd "$out"
cp "$repo/tb/verilator/engine/gptp_ucode.hex" .
h=$repo/hdl
sv2v -w engine.v "$h/ucpu/gptp_ucpu_pkg.sv" "$h/ucpu/KL_gptp_ucpu.sv" "$h/wire/KL_gptp_rx_parser.sv" \
  "$h/wire/KL_gptp_tx_slot.sv" "$h/common/KL_gptp_timer.sv" "$h/top/KL_gptp_engine.sv"
# sv2v keeps the engine's simulation-only $error checks as $display("%0t", $time); yosys refuses
# that pair, and synthesis drops $display anyway, so printing a constant changes no cell.
sed -i 's/\$time/0/g; s/%0t/%0d/g' engine.v
yosys -q -l yosys.log -p "
  read_verilog engine.v
  synth_xilinx -top KL_gptp_engine -flatten -noiopad
  tee -o stat.txt stat
  tee -o ltp.txt ltp -noff
"
