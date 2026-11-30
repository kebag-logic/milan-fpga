#!/usr/bin/env bash
# vbuild2if.sh <directive>: the gating recipe's Vivado build (as lane gptpsw's rbuild.sh) at 8x8/2if: the argv in
# viv/argv.txt (one token a line), its flow flags with <directive> as the placement directive, into viv/build_<d>.
# Run inside vivado-slot.sh.
set -u
D=$1; T=$VALIDATION_STORAGE/mac2; L=$T/vwt; O=$T/viv/build_$D   # L: a clean worktree at the evidence head, so the lane may move
mkdir -p "$O"; date -Iseconds > "$O.start"
V=$VALIDATION_TOOLS/pinned-verilator-5.050
export PATH=$WORKSPACE_HOME/litex-milan/venv/bin:$WORKSPACE_HOME/br-milan-rv32/host/bin:$V:$VALIDATION_TOOLS/sv2v-v0.0.12:/usr/local/bin:/usr/bin:/bin
export PYTHONHASHSEED=0 PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 HOME=$WORKSPACE_HOME TMPDIR=$T/tmp
export XILINXD_LICENSE_FILE=$WORKSPACE_HOME/.Xilinx/Xilinx.lic
source $WORKSPACE_HOME/Xilinx2/2026.1/Vivado/settings64.sh
cd "$L/sw/litex" || { echo 3 > "$O.rc"; exit 3; }
mapfile -t ARGV < "$T/viv/argv-m.txt"
echo "head $(git -C "$L" rev-parse HEAD); status $(git -C "$L" status --porcelain | tr '\n' ' ')"
FLOW=(--synth-directive AreaOptimized_high --opt-directive ExploreArea --place-directive "$D")
python3 milan_soc.py "${ARGV[@]}" "${FLOW[@]}" --no-compile-software --vivado-max-threads 8 --build --output-dir "$O"
rc=$?
echo "$rc" > "$O.rc"; date -Iseconds > "$O.end"
echo "== END-OF-BUILD rc=$rc $(date -Iseconds)"
exit $rc
