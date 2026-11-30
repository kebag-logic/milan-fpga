#!/usr/bin/env bash
# soc2if.sh OUT_DIR - the 8x8/2if split SoC built --sw-gptp --ctrl-interfaces 2 at the lane's head, in two passes
# (scratch tooling, not in the repository), as plat_ledger.py builds a platform image:
#   1. the stand-in export, its firmware the ledger's 8x8-if2-gptp image (LEDGER below), for its csr.csv;
#   2. the flash port map from that export (gen_flash_port.py);
#   3. the platform image, two interfaces, gPTP in firmware, at the ledgered point, against that csr.csv;
#   4. the final export on that image, and its --eth-port e2 twin, the Vivado drive's argv (viv/argv.txt).
# Each step's log is OUT_DIR/<step>.log; the head and status are OUT_DIR/tree.txt. Exit 0 when every step does.
set -euo pipefail
[ $# -eq 1 ] || { echo "usage: soc2if.sh OUT_DIR" >&2; exit 2; }
O=$1
L=$LANES/962-mac2
T=$VALIDATION_STORAGE/mac2
LEDGER=$T/ledm
PY=$WORKSPACE_HOME/litex-milan/venv/bin/python3
CFG=$L/configs/endstation_ax7101_8x8.yaml
export PYTHONHASHSEED=0
[ ! -e "$O" ] || { echo "soc2if: $O exists; refusing" >&2; exit 2; }
mkdir -p "$O"
cd "$L"
echo "head $(git rev-parse HEAD) status $(git status --porcelain | tr '\n' ' ')" > "$O/tree.txt"
# the shape's flags, as the Vivado drive passes them, less the eth port and the firmware (set per pass below)
COMMON=(--board ax7101 --milan-clk-freq 50e6 --gtx-tx-invert --floorplan --no-latency-taps --no-i2s-playback
        --no-render-lpf --no-datapath-probes --num-streams 8 --audio-interface tdm32 --audio-interface-master
        --audio-interface-render 1 --talker-wire-chans 8 --gptp-ingress-lat-ns 656 --gptp-egress-lat-ns 219
        --cpu vexiiriscv --software-profile baremetal --xlen 32 --full --with-spiflash --flashboot baremetal
        --timing-opt --l2-bytes 0 --uart-baudrate 115200 --cpu-count 1 --ctrl-mailbox --sw-gptp --ctrl-interfaces 2
        --entity-gen-dir "$L/configs/generated/endstation_ax7101_8x8" --no-compile-software)
soc() {   # step name, eth port, firmware
  "$PY" -B sw/litex/milan_soc.py "${COMMON[@]}" --eth-port "$2" --ctrl-firmware "$3" --output-dir "$O/$1" \
    > "$O/$1.log" 2>&1
}
soc standin e1 "$LEDGER/8x8-if2-gptp/ctrl_app.elf"
"$PY" -B sw/firmware/ctrl_nvm/plat/gen_flash_port.py --csr-csv "$O/standin/csr.csv" \
  --csr-h "$O/standin/software/include/generated/csr.h" --out "$O/flash-map" > "$O/flashmap.log" 2>&1
"$PY" -B sw/firmware/ctrl/test/ctrl_plat_image.py --config "$CFG" --interfaces 2 --csr-csv "$O/standin/csr.csv" \
  --flash-map "$O/flash-map" --output "$O/image" --libc "$LEDGER/runtime/libc.a" \
  --compiler-runtime "$LEDGER/runtime/libcompiler_rt.a" --ledgered-point platform-8x8-two-interfaces-gptp \
  --with-gptp > "$O/image.log" 2>&1
soc final e1 "$O/image/ctrl_app.elf"
soc e2 e2 "$O/image/ctrl_app.elf"
# the final export's flash port map must be the stand-in's, or the image was linked against the wrong one
# (plat_ledger.py's flash-map-again check)
"$PY" -B sw/firmware/ctrl_nvm/plat/gen_flash_port.py --csr-csv "$O/final/csr.csv" \
  --csr-h "$O/final/software/include/generated/csr.h" --out "$O/flash-map-again" > "$O/flashmap-again.log" 2>&1
# compared without "source", the digests of the files each read (ctrl_service_budget/build.py, port_map)
python3 -I -c 'import json, sys; m = [{k: v for k, v in json.load(open(f)).items() if k != "source"}
for f in sys.argv[1:]]; sys.exit(m[0] != m[1])' "$O/flash-map/flash_port.json" "$O/flash-map-again/flash_port.json"
echo "soc2if done $(date -Iseconds)" >> "$O/tree.txt"
