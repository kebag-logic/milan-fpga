#!/usr/bin/env bash
# SPDX-License-Identifier: CERN-OHL-W-2.0
# verify_clone.sh <clone> <head> <tree>
#
# What: proves a review clone still holds the exact reviewed bytes after the
# review's probes: HEAD and its tree are the reviewed ones, the index matches
# HEAD entry for entry (blob ids and modes), every tracked file's bytes hash
# to its blob, nothing is untracked or ignored, and it lists every gitlink
# (submodule pin) so a required pin can be compared.
# Why: probes ran in copies, but the review rules require restoring and
# verifying the clone's exact head bytes before the report is published.
# Exit status: 0 when every check holds, 1 otherwise.
set -euo pipefail
clone=$1 head=$2 tree=$3
cd "$clone"
ok=1
say() { printf '%s\n' "$*"; }
[ "$(git rev-parse HEAD)" = "$head" ] && say "HEAD $head: ok" || { say "HEAD differs"; ok=0; }
[ "$(git rev-parse 'HEAD^{tree}')" = "$tree" ] && say "tree $tree: ok" || { say "tree differs"; ok=0; }
# index entries (mode, blob, path) against HEAD's
if diff <(git ls-files -s | awk '{print $1, $2, $4}') \
        <(git ls-tree -r HEAD | awk '{print $1, $3, $4}') >/dev/null; then
  say "index = HEAD (modes and blob ids): ok"
else
  say "index differs from HEAD"; ok=0
fi
# worktree bytes: hash every tracked file and compare to its blob
bad=0
while IFS= read -r -d '' line; do
  meta=${line%%$'\t'*} path=${line#*$'\t'}
  mode=${meta%% *} rest=${meta#* } blob=${rest%% *}
  [ "$mode" = 160000 ] && continue
  if [ "$mode" = 120000 ]; then
    [ "$(printf '%s' "$(readlink "$path")" | git hash-object --stdin)" = "$blob" ] || { say "symlink differs: $path"; bad=1; }
  else
    [ "$(git hash-object -- "$path")" = "$blob" ] || { say "bytes differ: $path"; bad=1; }
    want_x=0; [ "$mode" = 100755 ] && want_x=1
    have_x=0; [ -x "$path" ] && have_x=1
    [ "$want_x" = "$have_x" ] || { say "mode differs: $path"; bad=1; }
  fi
done < <(git ls-files -s -z)
[ $bad = 0 ] && say "worktree bytes and modes = blobs: ok" || ok=0
st=$(git status --porcelain --ignored)
[ -z "$st" ] && say "status (untracked and ignored too): clean" || { say "status not clean:"; say "$st"; ok=0; }
links=$(git ls-files -s | awk '$1 == "160000" {print $2, $4}')
say "gitlinks: ${links:-none}"
[ $ok = 1 ] && say "VERIFIED" || say "NOT VERIFIED"
[ $ok = 1 ]
