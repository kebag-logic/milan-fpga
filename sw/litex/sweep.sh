#!/bin/bash
# 3-seed Vivado place-directive sweep (bench rule: saturate the box, max 3
# parallel instances at 32 threads). Usage: sweep.sh <arty|ax7101> <tag>
# Bits land in $WORK/build_<board>_{asl,eto,eppo}_<tag>. Exclude refused seeds:
# require a successful launch log, flashboot_layout.json and an unquarantined
# .bit before comparing WNS. Rejected constraints leave only .bit.rejected.
# Inspect timing only among accepted seeds (BUILDING.md section 5):
#   grep -A6 "Design Timing Summary" build_*_<tag>/gateware/vivado.log
#
# Shape override (a non-default end-station config for this board):
#   SWEEP_CFG=configs/endstation_arty_4x4.yaml sweep.sh arty 4x4
#
# The body is in functions called from main() at the bottom; the shape
# variables they hand each other (OPTS, L2, NS, CFG, CFG_GEN, BASE, W, R) are
# deliberately global, because the generated fragment sourced by board_shape()
# sets three of them itself and a `local` would hide its overrides.
set -euo pipefail
setup_env() {
    # The CPU netlist must be the SAME netlist for every seed, or the sweep is not
    # measuring the place directive. LiteX builds the VexiiRiscv argument string
    # from a python SET (litex/soc/cores/cpu/vexiiriscv/core.py: `",".join(isa_map)`),
    # so without a fixed hash seed the --with-isa order is different in every
    # process, the netlist-cache key is different, and SpinalHDL regenerates the
    # core. MEASURED 2026-08-02 across six otherwise-identical ax7101 builds: the
    # regenerated cores placed at 12122, 12130, 12150, 12178, 12179 and 12661 LUTs
    # - a 539-LUT spread, on a design that fills 89% of the part, attached to
    # nothing anyone changed. That is larger than most RTL levers this campaign
    # spends a build on, and it lands as unexplained WNS noise between seeds.
    export PYTHONHASHSEED=0
    export PATH="$HOME/litex-milan/venv/bin:$PATH"
    source "$HOME/Xilinx/2026.1/Vivado/settings64.sh"
    W=$HOME/litex-milan/work
    R="$(cd "$(dirname "$(realpath "$0")")/../.." && pwd)"
}
board_shape() {
    # ======================= PER-BOARD DESIGN SHAPE =========================
    # SINGLE SOURCE = the end-station configs. These tables are the DEFAULTS;
    # sw/builder/endstation_builder.py emits configs/generated/sweep_opts_<board>.sh
    # from configs/endstation_*.yaml and it is sourced AFTER them, so anything the
    # fragment defines wins and anything it does not define keeps the default (that
    # ordering is why a fragment that predates a new knob can never silently drop
    # it). Regenerate the fragments with
    #   python3 sw/builder/endstation_builder.py configs/endstation_arty_current.yaml
    #   python3 sw/builder/endstation_builder.py configs/endstation_ax7101_8x8.yaml
    # The builder test gate (test_builder.py gate 9) asserts fragment OPTS/L2 ==
    # these tables byte-for-byte; check_sweep_shape.py asserts the EFFECTIVE
    # OPTS/L2/NS == the end-station config named in CFG below.
    # ========================================================================
    case "$BOARD" in
      arty)   OPTS="--board arty --sys-clk-freq 83.333e6 --milan-clk-freq 50e6 --num-streams 4 --audio-interface tdm8 --audio-interface-master --talker-wire-chans 4 --fabric-gptp --cpu vexiiriscv --software-profile baremetal --xlen 32 --full --with-spiflash --flashboot baremetal --timing-opt --l2-bytes 0 --uart-baudrate 115200 --cpu-count 1"; L2=0;;  # Arty bare-metal shape (#259), fabric time-sync owner.
      ax7101) OPTS="--board ax7101 --milan-clk-freq 50e6 --gtx-tx-invert --floorplan --eth-port e1 --no-i2s-playback --no-render-lpf --num-streams 1 --audio-interface tdm8 --audio-interface-master --audio-interface-render 8 --talker-wire-chans 8 --loopback-lane --fabric-gptp --gptp-ingress-lat-ns 656 --gptp-egress-lat-ns 219 --cpu vexiiriscv --software-profile baremetal --xlen 32 --full --with-spiflash --flashboot baremetal --timing-opt --l2-bytes 0 --uart-baudrate 115200 --cpu-count 1 --ctrl-mailbox --ctrl-firmware sw/builder/out/endstation_ax7101_1x1_tdm8/ctrl_app.elf"; L2=0;;  # Shipping AX shape, the split since #665: the control firmware's platform image behind the mailbox, fabric time-sync, AAF/TDM/crossbar and loopback.
      *) echo "unknown board $BOARD" >&2; exit 2;;
    esac
    # NS = NxN dataplane width (--num-streams / milan_datapath N_STREAMS). It is a
    # SHAPE property, not a board property (arty has both a 1x1 and a 4x4 config),
    # which is why it sits on its own line beside the board defaults and beside the
    # config it comes from. UNTIL 2026-07-26 sweep.sh passed NO --num-streams AT
    # ALL, so `sweep.sh ax7101` built the DEFAULT 1x1 datapath while every config,
    # doc and build dir called it 8x8 - the same silent-divergence class as the
    # historic stream-count divergence (5ce9a13), one shape wider.
    case "$BOARD" in
      arty)   NS=4; CFG=${SWEEP_CFG:-configs/endstation_arty_4x4.yaml};;
      ax7101) NS=1; CFG=${SWEEP_CFG:-configs/endstation_ax7101_1x1_tdm8.yaml};;  # USER 2026-08-05: 1x1x8 TDM8 is the shipping AX shape for now; the fragment's NS=1 overrides the inline 8 (SWEEP_CFG=configs/endstation_ax7101_8x8.yaml returns to the NxN shape)
    esac
    GEN_OPTS="$R/configs/generated/sweep_opts_${BOARD}.sh"
    if [ -f "$GEN_OPTS" ]; then
      . "$GEN_OPTS"
    fi
}
check_shape() {
    # Generated fragments publish NS beside the complete OPTS string. Keeping the
    # values explicit makes the shape gate below compare one canonical pair.
    # HARD GATE (not advisory): the effective shape must equal the end-station
    # config this sweep claims to build. set -e turns any disagreement into a
    # refusal to launch, so "the config says 8x8, the bitstream is 1x1" cannot
    # happen again.
    python3 "$R/scripts/check_sweep_shape.py" --board "$BOARD" \
            --config "$CFG" --num-streams "$NS" --l2-bytes "$L2" \
            --opts "$OPTS"
}
entity_defs() {
    # SAME GATE, ONE LAYER UP: the gateware `include-s a GENERATED entity
    # definition - hdl/common/gen/adp_shape_defaults.svh, the ADPDU stream
    # counts served RO at 0x618/0x61C and the sizing of the protocol processor's
    # ACMP source/sink context arrays. It is written by the builder FROM A CONFIG,
    # and until 2026-07-27 nothing checked that it was THIS config: the tracked
    # shape was 1x1 and every build - including the 8x8 - compiled it in. Refuse
    # to launch unless the tree carries the definition of the config being built.
    # (The AEM descriptor ROM was the other half of this gate until 2026-08-13;
    #  the AECP/AEM engine that served it is deleted, so there is no ROM left.)
    # PER-CONFIG entity definition (USER 2026-07-28: both boards concurrently):
    # regenerate THIS config's generated/ copy right here and point the build at
    # it with --entity-gen-dir. The tracked hdl/ svh stops being a sweep concern
    # entirely - no ownership handoff, no serialization between boards - and the
    # freshness "gate" is construction: the builder ran in THIS shell one line
    # above, on the same CFG the sweep builds. check_entity_shape still proves
    # the per-config copy agrees with the config end to end.
    python3 "$R/sw/builder/endstation_builder.py" "$R/$CFG" > /dev/null
    CFG_GEN="$R/configs/generated/$(basename "$CFG" .yaml)"
    [ -f "$CFG_GEN/gen/adp_shape_defaults.svh" ] || { echo "sweep: $CFG_GEN missing the generated entity definition"; exit 1; }
    # The old tracked-svh ownership gate is retired FOR SWEEPS: the build no
    # longer reads the tracked copy at all (--entity-gen-dir above), so checking
    # it would re-serialize the boards for a file the build ignores. What must
    # hold instead: the per-config copy the build DOES read names this config.
    grep -q "$(basename "$CFG")" "$CFG_GEN/gen/adp_shape_defaults.svh" || {
      echo "sweep: $CFG_GEN/gen/adp_shape_defaults.svh does not name $(basename "$CFG") as its source"; exit 1; }
}
build_base() {
    # Flow directives are part of the REFERENCE recipe since 2026-07-28: the
    # 0x0019 fabric only packs the xc7a100t with opt_design ExploreArea (measured
    # -530/-621 slices of packing demand per board) on top of AreaOptimized_high
    # synthesis; the 07-24 note that rejected AreaOptimized was about timing at
    # the old margin (pre multicycle-reset, pre CBS-mask). The 3-seed WNS pick
    # stays the timing guard.
    # OPTS is the builder-emitted COMPLETE SoC shape, including the CPU software
    # profile. Both boards are cacheless bare-metal (#259); keeping the CPU/flash
    # words in OPTS is what lets one BASE serve
    # every board without a second hand-maintained recipe.
    BASE="python3 $R/sw/litex/milan_soc.py $OPTS --entity-gen-dir $CFG_GEN \
 --synth-directive AreaOptimized_high --opt-directive ExploreArea \
 --vivado-max-threads 32 --build"
}
launch() {
  local dir="$W/build_${BOARD}_${1}_${TAG}"
  # $BASE is a command LINE, not a path: the word split is what turns it back
  # into argv, so it stays unquoted - quoting it would hand milan_soc.py one
  # 400-character argument. The directive rides on the command's own line
  # (check_sh_idiom reads it per line), which is why the redirections fold up.
  setsid nohup $BASE --place-directive "$2" --output-dir "$dir" > "$dir.launch.log" 2>&1 < /dev/null &  # shellcheck disable=SC2086
  echo "LAUNCHED [${BOARD}_${1}_${TAG}] pid=$!"
}
main() {
  BOARD=${1:?board}; TAG=${2:?tag}
  setup_env
  board_shape
  check_shape
  entity_defs
  build_base
  # A split launch reads a platform image; without it all three seeds would stop
  # in their background logs (#1178). Asked before the old results are removed.
  python3 "$R/sw/litex/platform_image.py" check $BASE || exit 2  # shellcheck disable=SC2086
  cd "$W"
  rm -rf build_${BOARD}_{asl,eto,eppo}_${TAG}
  launch asl AltSpreadLogic_high;  sleep 90
  launch eto ExtraTimingOpt;       sleep 90
  launch eppo ExtraPostPlacementOpt
}
main "$@"
