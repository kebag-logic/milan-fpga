#!/bin/bash
# dp_elab.sh TREE SHAPE PARAMS OUT: milan_datapath of TREE elaborated as syn/yosys/run.sh --mode elaborate does
# (sv2v over run.sh --emit's inventory, then read_verilog; hierarchy -check; proc; opt_clean), at SHAPE's generated
# shape header and with PARAMS (the SoC export's instance parameters, one -chparam each; the hex paths TREE's own),
# source-line attributes removed, written as RTLIL to OUT.il; OUT.modules lists each module with its sha256.
set -u
T=$1 SH=$2 P=$3 O=$4
cd "$T" || exit 3
emit=$(bash syn/yosys/run.sh --emit milan_datapath) || exit 4
inc=$(echo "$emit" | sed -n 's/^incdir=//p' | sed "s#configs/generated/endstation_arty_current#configs/generated/$SH#" | sed 's/^/-I/' | tr '\n' ' ')
def=$(echo "$emit" | sed -n 's/^define=//p' | sed 's/^/-D/' | tr '\n' ' ')
srcs=$(echo "$emit" | sed -n 's/^\(derived\|src\)=//p' | awk '!seen[$0]++' | tr '\n' ' ')
sv2v --top=milan_datapath $def $inc $srcs > "$O.v" 2> "$O.sv2v.err" || { echo "sv2v failed"; exit 5; }
chp=$(python3 - "$P" "$T" <<'PY'
import re,sys
line=open(sys.argv[1]).read().splitlines()[0]
tree=sys.argv[2]
out=[]
for name,val in re.findall(r'\.(\w+) \(([^)]*)\)', line):
    if val.startswith('"'):
        continue  # a ROM file's name: the default names the copy of TREE's own generated ROM in the work directory
    out.append(f'-chparam {name} {val}')
print(' '.join(out))
PY
)
W=$O.work; mkdir -p $W; cp configs/generated/ltn_rom.hex configs/generated/ucode.hex $W/
cp sw/builder/out/$SH/gptp_ucode.hex $W/ 2>/dev/null || true
cd $W || exit 7
yosys -q -l "$O.yosys.log" -p "read_verilog -defer -D SYNTHESIS $O.v; hierarchy -check -top milan_datapath $chp; proc; opt_clean; attrmap -remove src; write_rtlil $O.il" || { echo "yosys failed"; exit 6; }
python3 - "$O.il" > "$O.modules" <<'PY'
import hashlib,re,sys
text=open(sys.argv[1]).read()
for m in re.finditer(r'^module (\S+)\n(.*?)^end\n', text, re.S|re.M):
    print(hashlib.sha256(m.group(2).encode()).hexdigest()[:16], m.group(1))
PY
echo "modules $(wc -l < $O.modules)"
