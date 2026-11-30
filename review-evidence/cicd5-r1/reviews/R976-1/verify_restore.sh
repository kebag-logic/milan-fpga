#!/usr/bin/env bash
# Verify that a checkout holds exactly the reviewed head: commit, tree, index,
# tracked file bytes and modes, and the submodule gitlinks.
#
#   verify_restore.sh CHECKOUT HEAD_SHA TREE_SHA
#
# Input: the checkout and the expected commit and tree object ids.
# Output: one line per check on stdout. Exit 0 when every check holds, 1 otherwise,
# 2 on a usage error. Nothing in the checkout is written: file bytes are hashed
# with `git hash-object` and compared with the index, so the index is not refreshed.
set -euo pipefail
if [ "$#" -ne 3 ]; then
  echo "usage: verify_restore.sh CHECKOUT HEAD_SHA TREE_SHA" >&2
  exit 2
fi
checkout="$1" head="$2" tree="$3"
cd "$checkout"
failed=0

# check WHAT ACTUAL EXPECTED: print the comparison and count a difference.
check() {
  if [ "$2" = "$3" ]; then
    echo "OK   $1: $2"
  else
    echo "FAIL $1: $2, expected $3"
    failed=$((failed + 1))
  fi
}

check "HEAD commit" "$(git rev-parse HEAD)" "$head"
check "HEAD tree" "$(git rev-parse 'HEAD^{tree}')" "$tree"
check "index tree" "$(git write-tree)" "$tree"
check "status entries, ignored included" "$(git status --porcelain --ignored | wc -l)" "0"

# Every tracked regular file and symlink: bytes and mode against the index.
mismatches=0
files=0
while IFS= read -r -d '' entry; do
  meta="${entry%%$'\t'*}"
  path="${entry#*$'\t'}"
  mode="${meta%% *}"
  rest="${meta#* }"
  object="${rest%% *}"
  case "$mode" in
    160000) continue ;;
    120000) actual="$(printf '%s' "$(readlink "$path")" | git hash-object --stdin)"
            [ -L "$path" ] || actual="not-a-symlink" ;;
    *) actual="$(git hash-object --no-filters -- "$path")"
       if [ -x "$path" ]; then on_disk=100755; else on_disk=100644; fi
       [ "$on_disk" = "$mode" ] || actual="mode-$on_disk" ;;
  esac
  files=$((files + 1))
  if [ "$actual" != "$object" ]; then
    echo "FAIL $path: $actual, index $object ($mode)"
    mismatches=$((mismatches + 1))
  fi
done < <(git ls-files -s -z)
check "tracked files whose bytes or mode differ, of $files" "$mismatches" "0"

# Every gitlink: the initialised submodule's checkout against the recorded commit.
while read -r mode _type object path; do
  [ "$mode" = "160000" ] || continue
  if [ -e "$path/.git" ]; then
    check "gitlink $path" "$(git -C "$path" rev-parse HEAD)" "$object"
    check "gitlink $path status entries" "$(git -C "$path" status --porcelain | wc -l)" "0"
  else
    echo "OK   gitlink $path: $object (not initialised, as cloned)"
  fi
done < <(git ls-tree -r HEAD | awk '$1 == "160000"')

if [ "$failed" -ne 0 ]; then
  echo "verify_restore: $failed check(s) FAILED"
  exit 1
fi
echo "verify_restore: PASS"
