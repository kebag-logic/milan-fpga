#!/bin/bash
# split_synth.sh ELAB_V TOP_PARAMS OUT: KL_ctrl_split as milan_datapath instantiates it in the plain build (the
# sv2v output ELAB_V of dp_elab.sh, KL_ctrl_split's own parameters), synthesized flat (synth -flatten), its private
# names removed (opt_clean -purge; rename -hide), written as RTLIL and stat.
set -u
V=$1 P=$2 O=$3
yosys -q -l "$O.log" -p "read_verilog -defer -D SYNTHESIS $V; hierarchy -check -top KL_ctrl_split $P; synth -flatten -top KL_ctrl_split; opt_clean -purge; attrmap -remove src; tee -o $O.stat stat; write_rtlil $O.il" || { echo "yosys failed"; exit 6; }
echo done
