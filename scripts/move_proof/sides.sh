# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
#
# sides.sh - what both proofs do on each side, sourced by scripts/move_proof.sh and scripts/comment_proof.sh:
# the two commits and what changed between them, the gate's record of a top, the images the gate binds on it,
# and the netlist sv-elab elaborates from them. The caller defines fail <status> <message>, BASE_ROOT,
# HEAD_ROOT, WORK and GATE, and has run stage_tools (tool_pins.sh), which sets SV_ELAB.
set -Eeuo pipefail  # as both callers already run; sourcing must not loosen it

SIDES_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
MODULE_NAME_RE='^[A-Za-z_][A-Za-z0-9_]*$'
# A path the tools hand a reader: anything else (a space, a quote) is refused, never split.
INPUT_NAME_RE='^[A-Za-z0-9_./+-]+$'
# Bytes a vendor tool may read otherwise than sv-elab and Verilator: its pragmas, which sit in comments,
# and the backslash of an escaped name or a line continuation.
VENDOR_STRINGS=('translate_' 'full_case' 'parallel_case' '\')

first_error() {  # <log>: the first error line of a tool's log and what a failed select names, for a message only
  { grep -m1 -E 'ERROR|[Ee]rror|Assertion failed' "$1"; sed -n '/^Selection contains/,+4p' "$1" | tail -n +2; } \
    2> /dev/null | tr '\n' ' ' | cut -c1-320 || true
}

need_file() {  # <path> <stage>: a stage must create its outputs
  [ -s "$1" ] || fail 3 "$2 did not write $1"
}

yosys_in() {  # <dir> <status on failure> <stage> <yosys arguments...>: one stage, one Yosys process
  local dir="$1" status="$2" stage="$3" log="$1/$3.log"
  shift 3
  (cd "$dir" && yosys -q -l "$log" "$@") > "$dir/$stage.out" 2>&1 \
    || fail "$status" "$stage, ${dir#"$WORK"/}: $(first_error "$log")"
}

# ---- commits: two clean checkouts and what changed between them ------------------------------------

require_clean() {  # <root>: the proofs read the working tree, so it must be the commit
  [ -z "$(git -C "$1" status --porcelain --untracked-files=all --ignore-submodules=none)" ] \
    || fail 2 "commits: $1 has changes or untracked files that are not committed"
}

read_commits() {  # BASE_COMMIT and HEAD_COMMIT; the head's repository must hold the base's commit
  require_clean "$BASE_ROOT"
  require_clean "$HEAD_ROOT"
  BASE_COMMIT="$(git -C "$BASE_ROOT" rev-parse HEAD)"
  HEAD_COMMIT="$(git -C "$HEAD_ROOT" rev-parse HEAD)"
  git -C "$HEAD_ROOT" cat-file -e "$BASE_COMMIT^{commit}" 2> /dev/null \
    || fail 2 "commits: the head's repository does not hold the base's commit $BASE_COMMIT"
  echo "base commit $BASE_COMMIT, head commit $HEAD_COMMIT"
}

# changed.lst: "<A or M> <path>" for every path git says changed; each must be a regular file that the
# change added or modified, of a kind in <kinds> ("AM" or "M"). A rename is a deletion and an addition.
list_changes() {  # <kinds>
  local line path new_mode kind
  git -C "$HEAD_ROOT" diff --raw --no-renames --no-abbrev "$BASE_COMMIT" "$HEAD_COMMIT" > "$WORK/changes.raw"
  : > "$WORK/changed.lst"
  while IFS=$'\t' read -r line path; do  # ":<old mode> <new mode> <old blob> <new blob> <kind>" TAB path
    read -r _ new_mode _ _ kind <<< "$line"
    [[ $kind == [$1] ]] \
      || fail 2 "commits: $path: the change may only $([ "$1" = M ] || echo "add or ")modify files, not this ($kind)"
    [[ $new_mode == 100644 || $new_mode == 100755 ]] \
      || fail 2 "commits: $path is not a regular file in the head ($new_mode)"
    printf '%s %s\n' "$kind" "$path" >> "$WORK/changed.lst"
  done < "$WORK/changes.raw"
  [ -s "$WORK/changed.lst" ] || fail 2 "commits: nothing changed between the two commits"
}

# The one text rule: a fixed-string search over the raw bytes, with no notion of comment, string or line.
# It only refuses; nothing it finds or misses can make a proof pass.
refuse_vendor_strings() {  # [path to skip]: every changed file, on each side that has it
  local kind path root text
  while read -r kind path; do
    [ "$path" != "${1:-}" ] || continue
    for root in "$BASE_ROOT" "$HEAD_ROOT"; do
      [ "$kind" = M ] || [ "$root" = "$HEAD_ROOT" ] || continue
      for text in "${VENDOR_STRINGS[@]}"; do
        ! grep -qF -- "$text" "$root/$path" \
          || fail 2 "commits: $path holds '$text', which a vendor tool may read otherwise than the proof's readers"
      done
    done
  done < "$WORK/changed.lst"
}

# ---- record: what the gate reads for one top --------------------------------------------------------

relative_to() {  # <root> <path>: RELATIVE, the path relative to the root; refused when it lies outside
  case "$2" in
    "$1"/*) RELATIVE="${2#"$1"/}" ;;
    *) fail 2 "record: $2 is outside the checkout $1" ;;
  esac
  [[ $RELATIVE =~ $INPUT_NAME_RE ]] || fail 2 "record: '$2' is not a path the tools hand a reader"
}

record_top() {  # <dir> <root> <top>: the gate's record, as defines.lst, incdirs.lst and sources.lst
  local dir="$1" root="$2" top="$3" line
  mkdir -p "$dir"
  echo "$root" > "$dir/root"
  (cd "$root" && "./$GATE" --emit "$top") > "$dir/record.txt" 2> "$dir/record.err" \
    || fail 3 "record: $GATE --emit $top failed in $root: $(head -n 1 "$dir/record.err")"
  : > "$dir/defines.lst"
  : > "$dir/incdirs.lst"
  : > "$dir/sources.lst"
  while IFS= read -r line; do
    case "${line%%=*}" in
      define) printf '%s\n' "${line#*=}" >> "$dir/defines.lst" ;;
      incdir) relative_to "$root" "${line#*=}" && printf '%s\n' "$RELATIVE" >> "$dir/incdirs.lst" ;;
      src) relative_to "$root" "${line#*=}" && printf '%s\n' "$RELATIVE" >> "$dir/sources.lst" ;;
    esac
  done < "$dir/record.txt"
  [ -s "$dir/sources.lst" ] || fail 3 "record: the record of $top in $root names no source"
}

source_path() {  # <dir> <entry of a list>: its absolute path (an absolute entry, such as a mutant, already is one)
  case "$2" in
    /*) echo "$2" ;;
    *) echo "$(cat "$1/root")/$2" ;;
  esac
}

# ---- images: the ROM images, bound as the SoC build binds them ------------------------------------

make_images() {  # <images dir> <root> [configuration]: the gate writes the images and images.bind
  mkdir -p "$1"
  (cd "$2" && "./$GATE" --roms "$1" ${3:+--config "$3"}) > "$1.log" 2>&1 \
    || fail 3 "images: $GATE --roms failed in $2: $(first_error "$1.log")"
}

# images.f and images.lint: for each image the gate binds on the top, the reader's and the simulator's -G
# line, with the absolute path. Images of one top must differ, or a swap of two of them could not be seen.
bind_images() {  # <dir> <images dir> <top>
  local dir="$1" images="$2" top param file shas=()
  : > "$dir/images.f"
  : > "$dir/images.lint"
  [ -f "$images/images.bind" ] || return 0
  while read -r top param file; do
    [ "$top" = "$3" ] || continue
    [[ $param =~ $MODULE_NAME_RE && $file =~ $INPUT_NAME_RE && $file != */* ]] \
      || fail 3 "images: not a binding: $top $param $file"
    [ -f "$images/$file" ] && [ ! -L "$images/$file" ] && [ -s "$images/$file" ] \
      || fail 2 "images: the image $file of $param is missing, empty or a link"
    printf -- '-G %s=\\"%s\\"\n' "$param" "$images/$file" >> "$dir/images.f"
    printf -- '-G%s="%s"\n' "$param" "$images/$file" >> "$dir/images.lint"
    shas+=("$(sha256sum "$images/$file" | cut -d' ' -f1)")
    echo "images: ${dir#"$WORK"/}: $param = $file, sha256 ${shas[-1]}"
  done < "$images/images.bind"
  [ "${#shas[@]}" = 0 ] || [ "$(printf '%s\n' "${shas[@]}" | sort -u | wc -l)" = "${#shas[@]}" ] \
    || fail 2 "images: ${dir#"$WORK"/}: two image parameters of $3 read the same contents"
}

# ---- elaboration: the netlist sv-elab reads ---------------------------------------------------------

write_reader_args() {  # <dir> [NAME=VALUE...]: row.f, the defines, headers, parameters and sources
  local dir="$1" item
  shift
  {
    while IFS= read -r item; do printf -- '-D %s\n' "$item"; done < "$dir/defines.lst"
    while IFS= read -r item; do printf -- '-I %s\n' "$(source_path "$dir" "$item")"; done < "$dir/incdirs.lst"
    for item in "$@"; do printf -- '-G %s\n' "$item"; done
    while IFS= read -r item; do source_path "$dir" "$item"; done < "$dir/sources.lst"
  } > "$dir/row.f"
}

# netlist.il, written after [commands]. sv-elab runs in the images directory, as the gate's Yosys runs in
# its own: an image the gate does not bind keeps its default name, which resolves there. An elaboration
# error refuses: the reader rejects what the proof would claim.
elaborate() {  # <dir> <images dir> <top> [commands]
  local dir="$1"
  (cd "$2" && yosys -q -l "$dir/elaboration.log" -p "plugin -i $SV_ELAB; \
read_slang -f $SIDES_DIR/reader.f -f $dir/images.f -f $dir/row.f --top $3; \
hierarchy -check -top $3; ${4:+$4;} write_rtlil -sort $dir/netlist.il") > "$dir/elaboration.out" 2>&1 \
    || fail 2 "elaboration: ${dir#"$WORK"/}: $(first_error "$dir/elaboration.log")"
  need_file "$dir/netlist.il" "elaboration (${dir#"$WORK"/})"
}
