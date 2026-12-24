# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
#
# Stage 0 of both proofs (sourced by scripts/move_proof.sh and scripts/comment_proof.sh):
# the tools must be the versions the rtl-fast workflow installs, because a proof must agree with CI.
# The caller defines fail <status> <message> and TOOL_ROOT, the checkout that holds the tool.
set -Eeuo pipefail  # as both callers already run; sourcing must not loosen it

read_ci_pin() {  # <tool>: set CI_PIN to the one version .github/workflows/rtl-fast.yml installs, no leading v
  local workflow="$TOOL_ROOT/.github/workflows/rtl-fast.yml" pattern
  case "$1" in
    yosys) pattern='s/^  YOSYS_VERSION: v//p' ;;
    verilator) pattern='s/^  VERILATOR_VERSION: v//p' ;;
    sv2v) pattern='s/^ *ver=v//p' ;;
  esac
  [ -f "$workflow" ] || fail 3 "stage 0: no .github/workflows/rtl-fast.yml beside the tool"
  CI_PIN="$(sed -n "$pattern" "$workflow" | sort -u)"
  [ -n "$CI_PIN" ] && [ "$(printf '%s\n' "$CI_PIN" | wc -l)" = 1 ] \
    || fail 3 "stage 0: the workflow does not pin one $1 version: ${CI_PIN:-none}"
}

require_pin() {  # <tool> <the version the tool prints>
  read_ci_pin "$1"
  [ "${2#v}" = "$CI_PIN" ] || fail 2 "stage 0: $1 is '$2', CI pins '$CI_PIN'"
}

require_tool() {  # <tool> <option that prints its version>: set VERSION to the second word it prints
  local printed name
  command -v "$1" > /dev/null || fail 3 "stage 0: no $1 on PATH"
  printed="$("$1" "$2" 2>&1)" || fail 3 "stage 0: $1 $2 failed"
  read -r name VERSION _ <<< "${printed%%$'\n'*}"
  [ -n "${VERSION:-}" ] || fail 3 "stage 0: $1 $2 printed no version after '$name'"
}

stage_tools() {  # not in a command substitution: fail must stop the run, not become the version text
  require_tool yosys -V
  require_pin yosys "$VERSION"
  require_tool sv2v --version
  require_pin sv2v "$VERSION"
  require_tool verilator --version
  require_pin verilator "$VERSION"
}
