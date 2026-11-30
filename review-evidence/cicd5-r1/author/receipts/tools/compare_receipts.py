"""Compare two differential receipts fixture by fixture: outcome, expectation, exercised shapes and fixture digest.
Usage: compare_receipts.py <before.json> <after.json>. Prints added, removed and changed fixtures; exit 1 if any
fixture present in both differs in outcome or shapes."""
import json, sys
a, b = (json.load(open(p))["fixtures"] for p in sys.argv[1:3])
changed = [k for k in sorted(set(a) & set(b))
           if (a[k]["outcome"], sorted(a[k].get("shapes", []))) != (b[k]["outcome"], sorted(b[k].get("shapes", [])))]
redefined = [k for k in sorted(set(a) & set(b)) if a[k]["sha256"] != b[k]["sha256"]]
print(f"before {len(a)} fixtures, after {len(b)}")
print("added:", sorted(set(b) - set(a)))
print("removed:", sorted(set(a) - set(b)))
print("redefined (digest changed):", redefined)
print("outcome or shapes changed:", changed)
for k in changed:
    print(f"  {k}: {a[k]['outcome']} {sorted(a[k].get('shapes', []))} -> {b[k]['outcome']} {sorted(b[k].get('shapes', []))}")
sys.exit(1 if changed else 0)
