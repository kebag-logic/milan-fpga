#!/usr/bin/env bash
# Scan a commit's tracked tree for bench-device identities and bench-name shapes.
# Usage: scan_identities.sh <repo> <base> <rev>
# Tokens removed by the base..rev delta are derived at run time and are never
# printed: each is shown as <removed-N>. Other hits are printed with the
# matched token masked to its first 6 characters plus '*'.
set -euo pipefail
repo=$1 base=$2 rev=$3
cd "$repo"
mask() { sed -E -e 's/\b([0-9A-Fa-f]{2}:){2,5}[0-9A-Fa-f]{2}\b/<oui-or-mac>/g' -e 's/([0-9A-Fa-f]{2})[0-9A-Fa-f]{4}[0-9A-Fa-f:]{4,}/\1*/g'; }
mapfile -t removed < <(git diff "$base" "$rev" | grep -E '^-[^-]' | grep -oE '[0-9A-Fa-f]{6,}|([0-9A-Fa-f]{2}:){2,}[0-9A-Fa-f]{2}' | sort -u |
  while read -r t; do git diff "$base" "$rev" | grep -E '^\+[^+]' | grep -qF -- "$t" || echo "$t"; done)
echo "rev $(git rev-parse "$rev") tree $(git rev-parse "$rev^{tree}")"
echo "== tokens removed by $base..$rev that are absent from added lines: ${#removed[@]}"
i=0
for t in "${removed[@]}"; do
  i=$((i+1))
  n=$(git grep -n -i -F -- "$t" "$rev" -- . | wc -l || true)
  echo "<removed-$i> (len ${#t}) hits-in-tree=$n"
done
sec() { echo "== $1"; shift; git grep -n -I -E "$@" "$rev" -- . | sed "s/^$rev://" | mask || echo "(none)"; }
sec "EUI-64 shaped identities (xxxxxxFFFExxxxxx)" -i '[0-9a-fx]{6}fffe[0-9a-fx]{6}'
sec "colon MAC / OUI shapes" -i '\b([0-9a-f]{2}:){2,5}[0-9a-f]{2}\b'
sec "dash MAC shapes" -i '\b([0-9a-f]{2}-){5}[0-9a-f]{2}\b'
sec "RFC1918 / link-local / ULA addresses" '\b(10\.[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}|192\.168\.[0-9]{1,3}\.[0-9]{1,3}|172\.(1[6-9]|2[0-9]|3[01])\.[0-9]{1,3}\.[0-9]{1,3}|169\.254\.[0-9]{1,3}\.[0-9]{1,3})\b|\bf[cd][0-9a-f]{2}:'
sec "serial options and serial-shaped tokens" -i 'ftdi-serial|--serial|serial[ =:]+[0-9A-F]{8,}'
sec "tap / switch / host product-name shapes" -i -w '<tap-product>|<tap-product>|garland|dualcomm|throwing star|netgear|motu|presonus|luminex|extreme networks|cisco|biamp|l-acoustics|meyer sound|[a-z0-9-]+\.(local|lan|lab|home)|hostname'
sec "RFC1918 hits that are not 802.1AS clause numbers (10.x.y[.z] outside a clause context)" '\b(192\.168|172\.(1[6-9]|2[0-9]|3[01])|169\.254)\.[0-9]{1,3}\.[0-9]{1,3}\b|\b10\.[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}/[0-9]{1,2}\b'
