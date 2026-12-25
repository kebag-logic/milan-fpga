# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
#
# The tools stage of both proofs (sourced by scripts/move_proof.sh and scripts/comment_proof.sh):
# the tools must be the versions the rtl-fast workflow installs, because a proof must agree with CI, and the
# reader must be the sv-elab build sv_elab.pin names. The caller defines fail <status> <message> and TOOL_ROOT,
# the checkout that holds the tool. stage_tools sets SV_ELAB, the plugin both proofs load.
set -Eeuo pipefail  # as both callers already run; sourcing must not loosen it

read_ci_pin() {  # <tool>: set CI_PIN to the one version .github/workflows/rtl-fast.yml installs, no leading v
  local workflow="$TOOL_ROOT/.github/workflows/rtl-fast.yml" pattern
  case "$1" in
    yosys) pattern='s/^  YOSYS_VERSION: v//p' ;;
    verilator) pattern='s/^  VERILATOR_VERSION: v//p' ;;
  esac
  [ -f "$workflow" ] || fail 3 "tools: no .github/workflows/rtl-fast.yml beside the tool"
  CI_PIN="$(sed -n "$pattern" "$workflow" | sort -u)"
  [ -n "$CI_PIN" ] && [ "$(printf '%s\n' "$CI_PIN" | wc -l)" = 1 ] \
    || fail 3 "tools: the workflow does not pin one $1 version: ${CI_PIN:-none}"
}

require_pin() {  # <tool> <the version the tool prints>
  read_ci_pin "$1"
  [ "${2#v}" = "$CI_PIN" ] || fail 2 "tools: $1 is '$2', CI pins '$CI_PIN'"
}

require_tool() {  # <tool> <option that prints its version>: set VERSION to the second word it prints
  local printed name
  command -v "$1" > /dev/null || fail 3 "tools: no $1 on PATH"
  printed="$("$1" "$2" 2>&1)" || fail 3 "tools: $1 $2 failed"
  read -r name VERSION _ <<< "${printed%%$'\n'*}"
  [ -n "${VERSION:-}" ] || fail 3 "tools: $1 $2 printed no version after '$name'"
}

pinned() {  # <name>: the revision sv_elab.pin gives for sv-elab or slang
  sed -n "s/^$1 //p" "$TOOL_ROOT/scripts/move_proof/sv_elab.pin"
}

slang_is_pinned() {  # <printed revision, VERSION+COMMIT>: the version, and a commit of 7 or more that begins the pin's
  local version commit
  read -r version commit <<< "$(pinned slang)"
  [[ $1 =~ ^([0-9.]+)\+([0-9a-f]{7,40})$ ]] && [ "${BASH_REMATCH[1]}" = "$version" ] \
    && [[ $commit == "${BASH_REMATCH[2]}"* ]]
}

# The plugin is $SV_ELAB_PLUGIN, else the build build_sv_elab.sh writes for the pinned commit.
require_sv_elab() {  # set SV_ELAB; the loaded plugin must report both pinned revisions
  local commit printed
  commit="$(pinned sv-elab)"
  SV_ELAB="${SV_ELAB_PLUGIN:-${XDG_CACHE_HOME:-$HOME/.cache}/milan-fpga/sv-elab-$commit/slang.so}"
  [ -f "$SV_ELAB" ] || fail 3 "tools: no sv-elab plugin at $SV_ELAB (scripts/move_proof/build_sv_elab.sh builds it)"
  printed="$(yosys -q -m "$SV_ELAB" -p 'tee -q -o /dev/stdout slang_version' 2>&1)" \
    || fail 3 "tools: Yosys cannot load the plugin $SV_ELAB"
  [ "$(sed -n 's/^sv-elab revision //p' <<< "$printed")" = "$commit" ] \
    || fail 2 "tools: the plugin is not sv-elab $commit: $printed"
  slang_is_pinned "$(sed -n 's/^slang revision //p' <<< "$printed")" \
    || fail 2 "tools: the plugin's slang is not $(pinned slang): $printed"
}

stage_tools() {  # not in a command substitution: fail must stop the run, not become the version text
  require_tool yosys -V
  require_pin yosys "$VERSION"
  require_tool verilator --version
  require_pin verilator "$VERSION"
  require_sv_elab
}
