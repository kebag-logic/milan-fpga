#!/bin/sh
# Scan a git revision's tracked text for bench-specific identifiers.
# Usage: scan_bench_names.sh <repo> <rev>
# Each section prints "path:line:text" hits (truncated to 220 columns).
set -u
R=${1:?repo}; REV=${2:?rev}
cd "$R" || exit 2
# g <label> <grep-flags> <pattern> [pathspec...]
g() {
  label=$1; flags=$2; pat=$3; shift 3
  [ $# -eq 0 ] && set -- . ':!*.png' ':!*.svg' ':!*.hex'
  echo "### $label"
  git grep -nI $flags -e "$pat" "$REV" -- "$@" | sed "s/^$REV://" | cut -c1-220
  echo
}
# The removed serial is supplied at run time (OLD_SERIAL) so it is never published.
[ -n "${OLD_SERIAL:-}" ] && g "previous probe serial (OLD_SERIAL)" -F "$OLD_SERIAL"
g "ftdi-serial arguments" -F '--ftdi-serial'
g "RFC1918/link-local IPv4" -E '(^|[^0-9.])(192\.168\.[0-9]{1,3}\.[0-9]{1,3}|172\.(1[6-9]|2[0-9]|3[01])\.[0-9]{1,3}\.[0-9]{1,3}|169\.254\.[0-9]{1,3}\.[0-9]{1,3})([^0-9.]|$)'
g "10.x.y.z in non-Markdown, non-source files" -E '(^|[^0-9.])10\.[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}([^0-9.]|$)' . ':!*.md' ':!*.png' ':!*.svg' ':!*.hex' ':!*.sv' ':!*.py' ':!*.cpp' ':!*.h'
g "IPv6 ULA/link-local" -iE '(^|[^0-9a-z])(fe80|fd[0-9a-f]{2})::?[0-9a-f]'
g "tap/switch/probe product names" -iE '<tap-product>|<tap-product>|dualcomm|throwing ?star|sharktap|garland|net ?optics|gigamon|\bmotu\b|luminex|<bench-switch-vendor-name>|<bench-switch-vendor-name>|\bdn-1\b|extreme networks|netgear|cisco|ubiquiti|presonus|l-acoustics|\bbiamp\b|segger|j-?link|tp-?link|mikrotik|zyxel|hirschmann|\bmoxa\b'
g "bench host names and private paths" -iE '\bpw[0-9]\b|/home/|/srv/|/data/|\b[a-z0-9-]+\.(local|lan|internal)\b|ssh [a-z0-9_-]+@'
g "colon/dash MAC addresses and OUIs" -iE '\b([0-9a-f]{2}[:-]){2,5}[0-9a-f]{2}\b'
g "EUI-64 clock identities (xxxxxxFFFExxxxxx)" -iE '\b[0-9a-f]{6}fffe[0-9a-f]{6}\b'
