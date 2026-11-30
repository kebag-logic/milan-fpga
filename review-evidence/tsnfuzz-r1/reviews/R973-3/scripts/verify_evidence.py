"""Check a published evidence directory against its MANIFEST.json: every
listed file exists with its published_sha256, and no file is unlisted.
Usage: python3 -I verify_evidence.py EVIDENCE_DIR
Prints the counts; exits 1 on any missing, mismatched or unlisted file."""
import hashlib, json, os, sys

root = sys.argv[1]
entries = json.load(open(os.path.join(root, "MANIFEST.json")))
listed, missing, bad = set(), [], []
for entry in entries:
    listed.add(entry["file"])
    path = os.path.join(root, entry["file"])
    if not os.path.isfile(path):
        missing.append(entry["file"])
    elif hashlib.sha256(open(path, "rb").read()).hexdigest() != entry["published_sha256"]:
        bad.append(entry["file"])
present = {os.path.relpath(os.path.join(d, f), root) for d, _, fs in os.walk(root) for f in fs} - {"MANIFEST.json"}
unlisted = sorted(present - listed)
print(f"entries {len(entries)} missing {len(missing)} mismatched {len(bad)} unlisted {len(unlisted)}")
sys.exit(1 if missing or bad or unlisted else 0)
