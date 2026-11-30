#!/usr/bin/env python3
"""Check downloaded author-r6 receipts against the evidence MANIFEST.json and
sum the campaign's lwSRP rows. Usage: verify_evidence.py EVIDENCE_DIR
(EVIDENCE_DIR holds MANIFEST.json and author-r6's receipts/ tree)."""
import hashlib, json, os, re, sys
ev = sys.argv[1]
idx = {e["file"]: e for e in json.load(open(os.path.join(ev, "MANIFEST.json")))}
for root, _, files in sorted(os.walk(os.path.join(ev, "receipts"))):
    for f in sorted(files):
        p = os.path.join(root, f); key = "author-r6/" + os.path.relpath(p, ev)
        h = hashlib.sha256(open(p, "rb").read()).hexdigest()
        e = idx.get(key)
        print(("MISSING" if e is None else "OK" if e["published_sha256"] == h else "MISMATCH"), key, h[:16])
status = open(os.path.join(ev, "receipts/campaign/status.txt")).read().splitlines()
lw = [l for l in status if re.search(r" (default|milan-scale|end-station)-\w+ seed", l)]
print(f"campaign status lines: {len(status)}; lwSRP: {len(lw)}; lwSRP rc=0: {sum(l.endswith('rc=0') for l in lw)}")
tot = sum(int(l.split()[2]) for l in open(os.path.join(ev, "receipts/campaign/totals.txt")) if l.startswith("lwsrp:"))
print(f"lwSRP executions summed from totals.txt rows: {tot}")
print("campaign heads:", " ".join(open(os.path.join(ev, "receipts/campaign/heads.txt")).read().split()))
