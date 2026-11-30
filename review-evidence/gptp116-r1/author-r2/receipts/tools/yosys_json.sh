#!/usr/bin/env bash
# yosys_json.sh <out-dir>: from <out-dir>/engine.v (left by yosys_cone.sh), write two flattened
# netlists: gates.json (yosys's generic gates, no ABC: the structure the RTL states) and luts.json
# (synth_xilinx, LUT-mapped), then print the #116 registers' cones in each with cone.py.
set -euo pipefail
here=$(dirname "$(readlink -f "$0")")
cd "$1"
yosys -q -l json.log -p "read_verilog engine.v; synth -top KL_gptp_engine -flatten -noabc; write_json gates.json"
yosys -q -l json.log -p "read_verilog engine.v; synth_xilinx -top KL_gptp_engine -flatten -noiopad; write_json luts.json"
for n in gates luts; do
  echo "== $n"
  python3 -I "$here/cone.py" "$n.json" ann_fin_wait_r ann_ctx_busy_r
done
