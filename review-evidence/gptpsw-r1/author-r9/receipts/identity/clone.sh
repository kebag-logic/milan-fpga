#!/bin/bash
# clone.sh REV DIR: a clean --shared clone of the lane at REV, submodules (all but external) from the lane's checkouts,
# each submodule's origin set to its .gitmodules URL (the census and the pin checks compare origins; nothing is fetched).
set -euo pipefail
L=$LANES/gptp-sw-int; rev=$1; d=$2
[ -e "$d" ] && { echo "$d exists" >&2; exit 2; }
git clone -q --shared --no-checkout $L $d
git -C $d -c advice.detachedHead=false checkout -q --detach $rev
deps=$(git -C $d config -f .gitmodules --get-regexp '^submodule\..*\.path$' | awk '{print $2}' | grep -v '^external$')
for dep in $deps; do git -C $d config submodule.$dep.url $L/$dep; done
git -C $d -c protocol.file.allow=always submodule update -q --init --force $deps
for dep in $deps; do git -C $d/$dep remote set-url origin "$(git -C $d config -f .gitmodules submodule.$dep.url)"; done
echo "$d head $(git -C $d rev-parse --short=8 HEAD) porcelain $(git -C $d status --porcelain --untracked-files=all | wc -l)"
