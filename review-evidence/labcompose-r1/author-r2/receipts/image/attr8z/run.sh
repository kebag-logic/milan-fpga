#!/usr/bin/env bash
# run.sh: the 8x8 image's synthesis alone, its sources and options as built, with the 100 Mb/s pair set back to 0
# (attribution of the routed-LUT growth against round 1's image). Scratch tool of the A877 lane.
set -u
cd $VALIDATION_STORAGE/labcompose/work/attr8z || exit 2
export HOME=$WORKSPACE_HOME; source $WORKSPACE_HOME/Xilinx2/2026.1/Vivado/settings64.sh >/dev/null
vivado -mode batch -nojournal -nolog -source synth_only.tcl > synth.log 2>&1; echo "rc=$?"
