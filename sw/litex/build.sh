#!/bin/bash
# build.sh - named-config bitstream launcher for the Milan SoC (two-board lab).
#
# usage:
#   ./build.sh <config> [<config> ...] [--sweep] [--dry-run] [-- <extra milan_soc.py args>]
#
#   ./build.sh ax7101                  # ship shape (cbsf lineage) -> work/build_ax7101_<tag>
#   ./build.sh arty                    # Arty A7-100 bring-up shape
#   ./build.sh ax7a200t                # the ax7101 ship shape on the XC7A200T die (#911)
#   ./build.sh ax7101 arty             # BOTH boards, parallel, 90 s stagger
#   ./build.sh --sweep ax7101          # 3-directive place sweep (epo/spr/etm), per the
#                                      # saturate-the-box rule (3 x 32 threads)
#   TAG=myrun ./build.sh arty          # output dir suffix (default: date +%m%d%H%M)
#   ./build.sh arty -- --sys-clk-freq 90e6   # append/override milan_soc.py args
#   ./build.sh ax8x8 --dry-run           # print the launch line, start nothing.
#                                      # The entity-definition and platform-image
#                                      # refusals are PREVIEWED, not enforced, and
#                                      # Vivado is not looked for; every other is
#                                      # enforced in a dry run exactly as in a launch.
#                                      # A dry run still RUNS THE BUILDER (design_argv):
#                                      # it rewrites this config's artefacts under
#                                      # sw/builder/out/, and leaves every tracked
#                                      # generated file as it found it - an absent
#                                      # one included - or refuses; a refusal also
#                                      # takes back an include directory that run
#                                      # created.
#   BUILD_CFG=configs/endstation_ax7101_8x8.yaml ./build.sh ax7101
#                                      # a named recipe's flow flags on another config
#                                      # under configs/ (sweep.sh: SWEEP_CFG)
#   BUILD_PLACEMENT=all-fabric ./build.sh ax7101
#                                      # the config at another control placement: the
#                                      # builder's --placement recipe, every other key
#                                      # the config's (#665). The AX7101 configs
#                                      # ship the split placement, whose launch reads
#                                      # the platform image the builder's argv names
#                                      # (sw/builder/out/<config>/ctrl_app.elf,
#                                      # built by platform_image.py build); the
#                                      # all-fabric build stays built and gated here.
#
# Discipline encoded here (docs/integration/BUILDING.md):
#   * every build: setsid nohup (harness task-kills must never reap Vivado),
#     --vivado-max-threads 32 (Vivado hard cap), launch log next to the outdir;
#   * parallel launches staggered 90 s (shared pythondata git checkout: two
#     concurrent LiteX elaborations race on index.lock and crash);
#   * at most 3 concurrent builds (3 x 32 = the 96-core box saturated).
#
# A named config is ONE end-station YAML (recipe_config) plus the flow flags
# its cfg_<name> function appends; the DESIGN argv is read from the builder's
# artefact of that config, never spelled here (#402, design_argv below).
# Everything else is functions too: the body is called from main() at the
# bottom, in the order board_serials -> (do_flash) -> parse_args
# -> check_entity_shapes -> expand_jobs -> launch_jobs. The state they hand
# each other (CONFIGS, EXTRA, SWEEP, DRY, JOBS) is deliberately global and
# MUST NOT be made `local`: each stage reads what the previous one set.
# MAINTAINER DOC: docs/integration/BUILDING.md (configs, discipline rationale, per-board
# load/console facts, gates). Update it when adding a config or a rule here.

set -euo pipefail
WORK=$HOME/litex-milan/work
VIVADO_SETTINGS=$HOME/Xilinx2/2026.1/Vivado/settings64.sh
SOC_DIR="$(cd "$(dirname "$0")" && pwd)"
TAG=${TAG:-$(date +%m%d%H%M)}
STAGGER=90
REPO_ROOT="$(cd "$SOC_DIR/../.." && pwd)"

board_serials() {
    # ---- per-board flash/JTAG facts (docs/integration/BUILDING.md section 4) --------------------
    # serial = FTDI serial (TWO cables on the bus: NEVER omit, a flash op picking the
    # wrong board is destructive). Serials are BENCH-LOCAL: set AX_FTDI/ARTY_FTDI in
    # the environment or in sw/litex/boards.local.sh (gitignored; template =
    # boards.local.sh.example). policy = what this board's QSPI holds:
    #   both boards "boot" (USER 2026-07-20: "to flash use qspi"): bitstream at
    #   offset 0 in the die's slot (4 MiB on the XC7A100T, 10 MiB on the
    #   XC7A200T, #911), followed by the raw AEM image where that slot ends,
    #   per flashboot_layout.json. Every named config is bare-metal (#259).
    [ -f "$SOC_DIR/boards.local.sh" ] && . "$SOC_DIR/boards.local.sh"
    AX_FTDI="${AX_FTDI:-SET_AX_FTDI}"       # sentinel fails loudly in openFPGALoader
    ARTY_FTDI="${ARTY_FTDI:-SET_ARTY_FTDI}"
}
board_facts() {  # -> "serial cable fpga_part flash_policy bit_name"
    case "$1" in
        ax7101|ax8x8) echo "$AX_FTDI ft232    xc7a100tfgg484 boot      alinx_ax7101.bit";;
        ax7a200t)     echo "$AX_FTDI ft232    xc7a200tfbg484 boot      alinx_ax7101.bit";;
        arty)          echo "$ARTY_FTDI digilent xc7a100tcsg324 boot      digilent_arty.bit";;
        *)      return 1;;
    esac
}
gptp_owner_for_config() {
    # #259: the fabric plane is the one gPTP owner, so every named product
    # configuration must select it.
    case "$1" in
        ax7101|ax8x8|ax7a200t|arty) echo fabric;;
        *)          return 1;;
    esac
}

do_flash() {
    # ---- flash subcommand: ./build.sh flash <config>[:<builddir>] ... ---------------
    # Every persistent named-config write delegates to deploy.sh flash-pair. Supply
    # INSTALLED_LAYOUT + INSTALLED_BIT for the exact build currently in the board's
    # QSPI (or INSTALLED_BUILD=<dir> to derive both). The transaction proves that
    # bitstream by live readback, prepares the whole target set, then selects the
    # direction-safe verified write order.
    [ $# -gt 0 ] || { echo "usage: $0 flash <config>[:<builddir>] ..." >&2; exit 2; }
    for spec in "$@"; do
        c=${spec%%:*}; dir=${spec#*:}; [ "$dir" = "$spec" ] && dir=""
        facts=$(board_facts "$c") || { echo "unknown board config '$c'" >&2; exit 2; }
        read -r serial cable part policy bitname <<<"$facts"
        expected_owner=$(gptp_owner_for_config "$c") || {
            echo "[$c] no gPTP owner contract for this named config" >&2; exit 2; }
        if [ -z "$dir" ]; then
            # newest build dir containing the artifact this policy flashes
            # (|| true: an empty glob must reach the friendly error, not set -e)
            # boot/bitstream discover by the bit (json is reconstructed below if absent)
            want="flashboot_layout.json"; case "$policy" in bitstream|boot) want="gateware/$bitname";; esac
            dir=$( { ls -td "$WORK"/build_${c}*/ 2>/dev/null || true; } | while read -r d; do
                      [ -f "$d/$want" ] && { echo "$d"; break; }; done || true)
            [ -n "$dir" ] || { echo "[$c] no build containing $want under $WORK/build_${c}* (pass ${c}:<builddir>)" >&2; exit 2; }
        else
            case "$dir" in /*) ;; *) dir="$WORK/$dir";; esac
        fi
        dir=${dir%/}
        # sweep builds skip main()'s json export; reconstruct from the compiled
        # BIOS constants and bind them to the exact parsed bit payload.
        if [ ! -f "$dir/flashboot_layout.json" ] && [ -f "$dir/software/include/generated/soc.h" ]; then
            "${PYTHON:-python3}" "$SOC_DIR/layout_from_soch.py" "$dir" \
                --bit "$dir/gateware/$bitname"
        fi
        case "$policy" in
            boot)
                bit="$dir/gateware/$bitname"
                [ -f "$bit" ] || { echo "[$c] missing $bit" >&2; exit 2; }
                installed_layout="${INSTALLED_LAYOUT:-}"
                installed_bit="${INSTALLED_BIT:-}"
                if [ -z "$installed_layout" ] || [ -z "$installed_bit" ]; then
                    installed_build="${INSTALLED_BUILD:-}"
                    [ -n "$installed_build" ] || {
                        echo "[$c] flash REFUSED: set both INSTALLED_LAYOUT + INSTALLED_BIT, or INSTALLED_BUILD=<exact current build>." >&2
                        exit 2; }
                    case "$installed_build" in
                        /*) ;;
                        *) installed_build="$WORK/$installed_build" ;;
                    esac
                    installed_build=${installed_build%/}
                    installed_layout="$installed_build/flashboot_layout.json"
                    installed_bit="$installed_build/gateware/$bitname"
                fi
                [ -f "$installed_layout" ] || {
                    echo "[$c] missing installed layout $installed_layout" >&2; exit 2; }
                [ -f "$installed_bit" ] || {
                    echo "[$c] missing installed bitstream $installed_bit" >&2; exit 2; }
                echo "== flash-pair [$c] LIVE OWNER-STATE PROOF + ORDERED VERIFIED SET =="
                SERIAL="$serial" CABLE="$cable" FPGA_PART="$part" \
                    LAYOUT="$dir/flashboot_layout.json" \
                    BIT="$bit" \
                    INSTALLED_LAYOUT="$installed_layout" \
                    INSTALLED_BIT="$installed_bit" \
                    EXPECTED_GPTP_OWNER="$expected_owner" \
                    "$SOC_DIR/deploy.sh" flash-pair
                ;;
            images)
                echo "[$c] flash REFUSED: named persistent profiles must carry a complete bitstream+image set for flash-pair." >&2
                exit 2
                ;;
            bitstream)
                echo "[$c] flash REFUSED: named bitstream-only persistent writes cannot preserve an installed owner set." >&2
                exit 2
                ;;
        esac
    done
}

# ---- named configurations -----------------------------------------------------
# recipe_config binds a name to the end-station config it builds; cfg_<name>
# holds the FLOW flags only (Vivado directives here; the thread cap, --build
# and the output directory are launch_jobs'). Every DESIGN flag - board, CPU
# width and hart count, streams, audio interface, wire channels, the tier-1
# prunes, clocks, flash - comes from the config through design_argv, so a new
# builder flag reaches a launch with no edit here. Until #402 the three
# recipes restated that argv as shell literals kept equal to emit_soc_argv by
# scripts/check_sweep_shape.py: #155 repaired ten divergences at once and
# #157/#362 two more, which is what a copy costs.
recipe_config() {  # -> the end-station config named recipe "$1" builds
    # BUILD_CFG rebinds it for ONE call, the way SWEEP_CFG does in sweep.sh: a
    # config under configs/, named relative to the repository root, so that
    # its generated/ include dir is where design_argv points --entity-gen-dir.
    if [ -n "${BUILD_CFG:-}" ]; then
        # The STEM of this path picks two different things: the artefact
        # design_argv reads (sw/builder/out/<stem>/soc_params.json) and the
        # include dir it points --entity-gen-dir at (configs/generated/<stem>,
        # which the builder writes only for a config under configs/). A
        # same-stem config anywhere else therefore pairs ONE config's design
        # argv with ANOTHER config's shape include - #155's "another config's
        # artefacts" class - so the rule is checked here, by name, before the
        # entity gate and before any builder run.
        case "$BUILD_CFG" in
            *..*|configs/*/*|*/)  scoped=0;;
            configs/*.yaml)       scoped=1;;
            *)                    scoped=0;;
        esac
        if [ "$scoped" != 1 ]; then
            echo "BUILD_CFG=$BUILD_CFG: a recipe rebinds only to a config DIRECTLY under configs/, named relative to the repository root as configs/<name>.yaml - its stem picks both sw/builder/out/<name>/soc_params.json and the configs/generated/<name> include this launch would compile" >&2
            return 1
        fi
        [ -f "$REPO_ROOT/$BUILD_CFG" ] || { echo "BUILD_CFG=$BUILD_CFG: no such config under the repository root" >&2; return 1; }
        echo "$BUILD_CFG"; return
    fi
    case "$1" in
        ax7101|ax7a200t) echo "configs/endstation_ax7101_1x1_tdm8.yaml";;
        ax8x8)  echo "configs/endstation_ax7101_8x8.yaml";;
        arty)   echo "configs/endstation_arty_current.yaml";;
        *)      echo "no end-station config is bound to '$1'" >&2; return 1;;
    esac
}
soc_params_for() {  # -> the builder artefact design_argv reads for config "$1"
    echo "$REPO_ROOT/sw/builder/out/$(basename "$1" .yaml)/soc_params.json"
}
tracked_generated_for() {
    # ---- TRACKED_GEN: the tracked files a builder run of config "$1" writes --------
    # On its way to the artefact the builder also rewrites generated files
    # that are IN the tree: the lwSRP CSR reset words, which are TREE-WIDE
    # (one config carries srp.rtl_table and owns them, and every recipe's
    # gateware compiles them), and this config's own shape include under
    # GEN_DIR. A launcher must not move any of them behind the operator,
    # so regenerate() puts back whatever its run changed and refuses - the
    # way the entity definition already moves only on a deliberate
    # --write-rtl.
    # BOTH are NAMED here, because a file that is NOT there is exactly
    # what the missing-file refusal in snapshot_tracked_generated exists
    # for and a glob can only offer files that already exist: until #402
    # round 4 the per-config half was globbed alone, so DELETING
    # gen/adp_shape_defaults.svh escaped the protected set entirely and
    # the next dry run recreated it and reported success. The glob stays
    # BESIDE the name, for the day the builder starts writing a second
    # file in there.
    # The per-config half applies only once that include directory is in
    # the tree. A config whose configs/generated/<stem>/gen this run
    # CREATES has nothing in it to preserve - that is a new config's first
    # build, and the directory is regenerate()'s CREATED_GEN instead.
    GEN_DIR="$REPO_ROOT/configs/generated/$(basename "$1" .yaml)"
    TRACKED_GEN=("$REPO_ROOT/hdl/common/csr/gen/lwsrp_csr_defaults.svh")
    [ -d "$GEN_DIR/gen" ] || return 0
    GEN_SHAPE="$GEN_DIR/gen/adp_shape_defaults.svh"
    TRACKED_GEN+=("$GEN_SHAPE")
    for tracked in "$GEN_DIR/gen/"*; do
        if [ -f "$tracked" ] && [ "$tracked" != "$GEN_SHAPE" ]; then
            TRACKED_GEN+=("$tracked")
        fi
    done
}
snapshot_tracked_generated() {
    # ---- put a COMPLETE copy of each protected file in "$SNAP", or REFUSE ----------
    # Before the builder is allowed to write one of them, and judged: a
    # snapshot that is not complete is worse than no snapshot at all,
    # because it is what the put-back would copy over the operator's file.
    # So each copy is taken from a file that is there, its own status is
    # read, and the copy is then COMPARED with what it was taken from - an
    # interrupted or out-of-space `cp` leaves a short file behind and
    # either half catches it, with the builder not yet run. A protected
    # file that is MISSING refuses here too: the builder would recreate it,
    # and putting an absence back is not a launcher's to do.
    slot=0
    for tracked in "${TRACKED_GEN[@]}"; do
        slot=$((slot + 1))
        rel=${tracked#"$REPO_ROOT/"}
        if [ ! -f "$tracked" ]; then
            echo "refusing to build: the tracked generated file $rel that a builder run of this config writes is MISSING from the tree, and regenerating would recreate it - silently undoing its removal. Put it back (git checkout -- $rel), or drop it from tracked_generated_for in this script if it is meant to be gone. Nothing was regenerated." >&2
            return 1
        fi
        if ! cp -p "$tracked" "$SNAP/$slot" || ! cmp -s "$tracked" "$SNAP/$slot"; then
            echo "refusing to build: could not put a COMPLETE copy of the tracked generated file $rel aside in $SNAP before regenerating (the copy failed or came out short), so a refusal could not put it back. Nothing was regenerated." >&2
            return 1
        fi
    done
}
restore_tracked_generated() {
    # ---- put back whatever the run moved, and PROVE each put-back ------------------
    # MOVED is what is the operator's again, byte for byte: the put-back is
    # compared with the snapshot it came from, so a copy that fails or comes
    # out short is never reported as a restoration. STUCK is the rest - the
    # file is still the run's output, and the bytes this launcher found stay
    # in "$SNAP" for the operator rather than being deleted under them.
    MOVED=""; STUCK=""
    slot=0
    for tracked in "${TRACKED_GEN[@]}"; do
        slot=$((slot + 1))
        rel=${tracked#"$REPO_ROOT/"}
        if cmp -s "$SNAP/$slot" "$tracked"; then continue; fi
        if cp -p "$SNAP/$slot" "$tracked" && cmp -s "$SNAP/$slot" "$tracked"; then
            MOVED="$MOVED $rel"
        else
            STUCK="$STUCK $rel <- $SNAP/$slot"
        fi
    done
}
drop_created_gen_dir() {
    # ---- take back the include directory THIS run created, on a refusal ------------
    # configs/generated/<stem>/gen/ is un-ignored ON PURPOSE (.gitignore),
    # so a refused run of a config that had no include directory would
    # otherwise leave a new one in the tree - the generated output of a
    # launch that did not happen. Only a directory this run created is
    # removed, and only on the refusal path: an accepted run needs it,
    # because --entity-gen-dir points the launch at it.
    [ -n "$CREATED_GEN" ] && [ -d "$CREATED_GEN" ] || return 0
    rm -rf "$CREATED_GEN" || echo "note: the include directory $CREATED_GEN this refused run created could not be removed; nothing compiles it" >&2
}
regenerate() {
    # ---- run the builder for config "$1" in THIS shell, or REFUSE ------------------
    # design_argv is called from a command substitution, and bash drops
    # `set -e` inside one (no inherit_errexit), so NOTHING here propagates by
    # itself: every failure is turned into an explicit non-zero return and
    # expand_jobs makes that exit 2. Without it a failed regeneration leaves
    # the PREVIOUS artefact on the launch line while the provenance line says
    # it was regenerated - #157's RV64-under-an-RV32-config divergence, back
    # on the failure path (CODE_QUALITY rule 13: a first-party shell script
    # MUST fail when the thing it runs fails). The preservation AROUND the
    # run is held to the same rule, in the order that makes it mean
    # something: a complete snapshot first, the builder only then, the
    # put-back proved, and the snapshot dropped only once it is no longer
    # the only copy of the operator's bytes.
    cfg=$1
    tracked_generated_for "$cfg"
    CREATED_GEN=""
    if [ ! -d "$GEN_DIR" ]; then CREATED_GEN="$GEN_DIR"
    elif [ ! -d "$GEN_DIR/gen" ]; then CREATED_GEN="$GEN_DIR/gen"; fi
    SNAP=$(mktemp -d) || { echo "refusing to build: could not create the temporary directory that holds the tracked generated files while the builder runs (mktemp -d failed). Nothing was regenerated." >&2; return 1; }
    snapshot_tracked_generated || { rm -rf "$SNAP"; return 1; }
    rc=0
    # BUILD_PLACEMENT, when set, is the builder's placement recipe (#665): the config
    # at that control placement, its shape unchanged; the builder refuses a name it lacks
    placement=()
    [ -n "${BUILD_PLACEMENT:-}" ] && placement=(--placement "$BUILD_PLACEMENT")
    python3 "$REPO_ROOT/sw/builder/endstation_builder.py" "$REPO_ROOT/$cfg" "${placement[@]}" > /dev/null || rc=$?
    restore_tracked_generated
    if [ -n "$STUCK" ]; then
        echo "refusing to build: regenerating $cfg rewrote tracked generated file(s) and PUTTING THEM BACK FAILED (endstation_builder.py exited $rc). Put each one back by hand with a cp of the second path over the first, then remove $SNAP yourself - it is deliberately NOT deleted, because it holds the only copy of your bytes. STILL THIS RUN'S OUTPUT, not yours:$STUCK" >&2
        drop_created_gen_dir
        return 1
    fi
    rm -rf "$SNAP" || echo "note: $SNAP could not be removed; every tracked generated file is as this run found it" >&2
    if [ "$rc" != 0 ]; then
        echo "refusing to build: regenerating $(soc_params_for "$cfg") from $cfg FAILED (endstation_builder.py exited $rc, its error is above). Nothing launched; the design argv already on file was NOT used." >&2
        drop_created_gen_dir
        return 1
    fi
    if [ -n "$MOVED" ]; then
        echo "refusing to build: regenerating $cfg would rewrite tracked generated file(s):$MOVED - put back unchanged. Moving one is a deliberate act: run python3 sw/builder/endstation_builder.py $cfg yourself, commit the result, then relaunch." >&2
        drop_created_gen_dir
        return 1
    fi
}
read_design_argv() {
    # ---- the design argv IN the artefact of config "$1", or REFUSE -----------------
    # An unreadable artefact, one another config wrote, or one with no argv
    # in it must stop the run: a partial line reaches argparse as a set of
    # milan_soc.py DEFAULTS, which is how a launch silently becomes a shape
    # nobody chose. The identity check is the same `_source_config` the
    # shape gate reads. What is NOT checked here, stated so the next change
    # to the builder cannot remove it by accident: that THIS run wrote the
    # argv being read. It is inferred from regenerate() having succeeded,
    # which holds only while every builder path writes the artefact of the
    # config it was given - the same inference sweep.sh's entity_defs makes,
    # and the one check_sweep_shape.py's freshness arm proves for the
    # shipped recipes.
    python3 -c 'import json, pathlib, sys
artefact, want = pathlib.Path(sys.argv[1]), sys.argv[2]
try:
    params = json.loads(artefact.read_text())
except (OSError, ValueError) as exc:
    sys.exit(f"refusing to build: {artefact} cannot be read ({exc})")
source = params.get("_source_config")
if source != want:
    sys.exit(f"refusing to build: {artefact} was generated from {source!r}, "
             f"not {want!r}, so it belongs to another config")
argv = params.get("argv")
if not argv:
    sys.exit(f"refusing to build: {artefact} carries no design argv")
print(" ".join(argv))' "$(soc_params_for "$1")" "$1"
}
design_argv() {
    # ---- the design argv of config "$1", read from the builder's artefact ----------
    # Regenerated HERE, the way sweep.sh's entity_defs does, and the
    # regeneration is JUDGED: regenerate() and read_design_argv() each end
    # this call non-zero rather than fall through, so the artefact can never
    # be stale AND used, and expand_jobs prints the provenance line only
    # after a regeneration that actually happened. The artefact is
    # soc_params.json, the per-config emission every builder run writes.
    # (The per-board sweep fragment is written only under --write-fragment,
    # and the two AX recipes would fight over it.) --entity-gen-dir is a flow
    # flag: where THIS launch reads its generated entity definition from.
    cfg=$1
    regenerate "$cfg" || return 1
    argv=$(read_design_argv "$cfg") || return 1
    echo "$argv --entity-gen-dir $REPO_ROOT/configs/generated/$(basename "$cfg" .yaml)"
}
cfg_ax7101() {   # shipping bare-metal shape (endstation_ax7101_1x1_tdm8): flow flags
    echo "--synth-directive AreaOptimized_high --opt-directive ExploreArea \
          --place-directive ExtraPostPlacementOpt"
}
cfg_ax7a200t() { # the ax7101 shipping shape on the board's XC7A200T die (#911)
    # The same end-station config, so the same design argv, and the AX7101's
    # flow flags read from cfg_ax7101 rather than restated. --fpga-part is the
    # one difference: the die, not the design (the board's pins, banks and
    # constraints are alinx_ax7101.py's for both).
    echo "$(cfg_ax7101) --fpga-part xc7a200t-fbg484-2"
}
cfg_ax8x8() {    # 8-stream (64ch) bare-metal shape (endstation_ax7101_8x8): flow flags
    # The deployed 0x00010022 gateware came from the x32f1_eto sweep; this
    # recipe has never produced a bitstream. Its design facts are the
    # config's: RV32 single hart (#157), the cacheless bare-metal product
    # (#259), the SPENT render-filter area lever (docs/design/AREA_BUDGET.md).
    # So is the Ethernet port (e1, the bench default). If the AX cable is on
    # e2, append `-- --eth-port e2`; AX42's guard reset scope covers either
    # PHY's tx/gtx path.
    echo "--synth-directive AreaOptimized_high --opt-directive ExploreArea \
          --place-directive AltSpreadLogic_high"
}
cfg_arty() {     # Arty A7-100 bare-metal (endstation_arty_current): Vivado defaults
    # -1 die: 100 MHz datapath does NOT close (measured -1.0 WNS); the config
    # runs the datapath at 50 MHz with sys 83.333 (VCO 1000; 90e6 has NO
    # solution with the 25 MHz eth ref). Proven to reach the Instance
    # (test_builder gate 23g), not built: the board is a retired DUT.
    echo ""
}

SWEEP_DIRECTIVES="ExtraPostPlacementOpt AltSpreadLogic_high ExtraTimingOpt"

parse_args() {
    # ---- arg parsing ----------------------------------------------------------------
    CONFIGS=(); SWEEP=0; DRY=0; EXTRA=()
    while [ $# -gt 0 ]; do
        case "$1" in
            --sweep)   SWEEP=1;;
            --dry-run) DRY=1;;
            --)        shift; EXTRA=("$@"); break;;
            *)         type "cfg_$1" >/dev/null 2>&1 || { echo "unknown config '$1' (have: $(declare -F | sed -n 's/.* cfg_/ /p' | tr -d '\n'))" >&2; exit 2; }
                       CONFIGS+=("$1");;
        esac
        shift
    done
    [ ${#CONFIGS[@]} -gt 0 ] || { echo "usage: $0 <config> [<config> ...] [--sweep] [--dry-run] [-- extra args]" >&2; exit 2; }
    [ -z "${BUILD_CFG:-}" ] || [ ${#CONFIGS[@]} -eq 1 ] || { echo "BUILD_CFG rebinds ONE named recipe: name one config" >&2; exit 2; }
    # The recipe binds the config, and with it the platform image: a second
    # definition would launch one board's SoC with the other's firmware.
    # argparse takes a flag's start for the flag, from --en on.
    read -ra words <<< "${EXTRA[*]:-}"
    for word in "${words[@]}"; do
        word=${word%%=*}
        if [ ${#word} -gt 3 ] && [[ --entity-gen-dir == "$word"* ]]; then
            echo "refusing $word after --: name the config with BUILD_CFG=configs/<config>.yaml" >&2; exit 2
        fi
    done
}

check_entity_shapes() {
    # ---- entity-definition gate (HARD, not advisory) --------------------------------
    # The gateware `include-s a GENERATED entity definition: the ADPDU stream counts
    # in hdl/common/gen/adp_shape_defaults.svh, served read-only at 0x618/0x61C
    # and ALSO sizing the protocol processor's ACMP source/sink context arrays. It
    # comes from ONE end-station config via endstation_builder.py --write-rtl.
    # Until 2026-07-27 nothing checked WHICH config: the tree carried the 1x1 shape
    # and every build, 8x8 included, compiled it in - so the 8x8 board advertised 1
    # talker source. Refuse to launch if the tree is another shape's.
    # (The AEM descriptor ROM used to be the second half of this gate, and briefly
    #  had no successor: the deleted AECP/AEM engine took the in-gateware ROM with
    #  it. The descriptors are back, in DRAM - milan_soc.py builds the image for
    #  THIS config from the same out/ directory and writes it beside the bitstream,
    #  refusing to launch Vivado if the model is missing or unbuildable. So the
    #  shape check below still covers only the `svh`; the descriptors now police
    #  themselves, per build, and cannot be another config's.)
    for c in "${CONFIGS[@]}"; do
        ecfg=$(recipe_config "$c") || exit 2
        rc=0
        python3 "$REPO_ROOT/scripts/check_entity_shape.py" --built-config "$REPO_ROOT/$ecfg" || rc=$?
        # The message names the CHECK, not just one of its verdicts: the same
        # non-zero status is how check_entity_shape.py reports a tree that is
        # another shape's AND how it reports a config it could not load at
        # all, and calling the second one a shape mismatch sent readers to
        # --write-rtl for a broken config.
        if [ "$rc" != 0 ]; then
            why="check_entity_shape.py --built-config $ecfg exited $rc - the tracked entity definition is not $ecfg's (clear it with: python3 sw/builder/endstation_builder.py $ecfg --write-rtl), or the check could not run on that config; its output is above"
            # A dry run launches nothing, so it previews this refusal beside
            # the launch line instead of stopping: the shape gate reads every
            # recipe's argv out of its dry run, whichever config owns the
            # tree (#402). So does the platform image's; every OTHER refusal
            # of the shape is enforced in a dry run exactly as in a launch.
            if [ "$DRY" = 1 ]; then
                echo "DRY [$c] a launch would be REFUSED: $why"
            else
                echo "refusing to build '$c': $why" >&2
                exit 2
            fi
        fi
    done
}

expand_jobs() {
    # ---- expand configs (x directives when sweeping) --------------------------------
    JOBS=()   # "name|args"
    for c in "${CONFIGS[@]}"; do
        cfg=$(recipe_config "$c") || exit 2
        design=$(design_argv "$cfg") || exit 2
        base_args="$design $("cfg_$c")"
        echo "[$c] design argv from $(soc_params_for "$cfg") (regenerated from $cfg); flow flags from cfg_$c"
        if [ "$SWEEP" = 1 ]; then
            # SWEEP_DIRECTIVES is a LIST of Vivado directives: the split is the
            # point, one loop iteration per directive.
            for d in $SWEEP_DIRECTIVES; do  # shellcheck disable=SC2086
                short=$(echo "$d" | tr -dc 'A-Z' | tr 'A-Z' 'a-z')
                # strip any config-default place directive, then pin the sweep's
                args=$(echo "$base_args" | sed 's/--place-directive [A-Za-z_]*//')
                JOBS+=("${c}_${short}|$args --place-directive $d")
            done
        else
            JOBS+=("${c}|$base_args")
        fi
    done
    [ ${#JOBS[@]} -le 3 ] || { echo "refusing ${#JOBS[@]} parallel builds (box saturates at 3 x 32 threads); split the call" >&2; exit 2; }
}

check_platform_images() {
    # ---- a split launch reads a platform image: is it this config's? (#1178) -------
    # Asked for every job before the first one starts, because milan_soc.py's
    # own error would land in a background log under a LAUNCHED line. A dry run
    # launches nothing, so it previews the refusal, as the shape gate does.
    for job in "${JOBS[@]}"; do
        # shellcheck disable=SC2086
        why=$(python3 "$SOC_DIR/platform_image.py" check ${job#*|} ${EXTRA[*]:-} 2>&1) && continue
        if [ "$DRY" = 1 ]; then
            echo "DRY [${job%%|*}] a launch would be REFUSED: $why"
        else
            echo "refusing to build '${job%%|*}': $why" >&2
            exit 2
        fi
    done
}

launch_log() {   # -> the launch log of job "$1"
    echo "$WORK/build_$1_${TAG}.launch.log"
}

prepare_launch() {
    # ---- what a detached job needs, looked for while its error is still seen (#1178)
    [ "$DRY" = 1 ] && return 0
    [ -f "$VIVADO_SETTINGS" ] && [ -r "$VIVADO_SETTINGS" ] || { echo "refusing to build: cannot read $VIVADO_SETTINGS; link the Vivado 2026.1 install there" >&2; exit 2; }
    [ -x "$HOME/litex-milan/venv/bin/python3" ] || { echo "refusing to build: no LiteX environment at $HOME/litex-milan/venv" >&2; exit 2; }
    mkdir -p "$WORK" || { echo "refusing to build: cannot make the work directory $WORK" >&2; exit 2; }
    for job in "${JOBS[@]}"; do
        log=$(launch_log "${job%%|*}")
        : > "$log" || { echo "refusing to build '${job%%|*}': cannot write $log" >&2; exit 2; }
    done
}

launch_jobs() {
    # ---- launch ---------------------------------------------------------------------
    first=1
    for job in "${JOBS[@]}"; do
        name=${job%%|*}; args=${job#*|}
        out="$WORK/build_${name}_${TAG}"
        cmd="cd $SOC_DIR && source $VIVADO_SETTINGS && "
        cmd+="export PATH=$HOME/litex-milan/venv/bin:\$PATH && "
        # Same seed as sweep.sh: LiteX spells the CPU ISA argument from a
        # Python set, the netlist cache hashes that spelling, and an unpinned
        # seed regenerates the core per process (#362; measured spread in
        # sweep.sh). The shape gate refuses a launch line without it.
        cmd+="export PYTHONHASHSEED=0 && "
        cmd+="exec python3 milan_soc.py $args ${EXTRA[*]:-} --vivado-max-threads 32 --build --output-dir $out"
        if [ "$DRY" = 1 ]; then
            echo "DRY [$name] -> $out"; echo "  $cmd" | tr -s ' '; continue
        fi
        [ "$first" = 1 ] || { echo "stagger ${STAGGER}s (shared pythondata checkout)"; sleep "$STAGGER"; }
        first=0
        log=$(launch_log "$name")
        setsid nohup bash -c "$cmd" > "$log" 2>&1 &
        echo "LAUNCHED [$name] pid=$! out=$out log=$log"
    done
}

main() {
    board_serials
    if [ "${1:-}" = "flash" ]; then
        shift
        do_flash "$@"
        exit 0
    fi
    parse_args "$@"
    check_entity_shapes
    expand_jobs
    check_platform_images
    prepare_launch
    launch_jobs
}
main "$@"
