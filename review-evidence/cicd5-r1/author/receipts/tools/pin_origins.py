"""For each stale command-table row: the newest commit whose blob hashes to the pinned digest, and the lines added
since then that match an installation or network construct. Usage (from the lane): python3 pin_origins.py <list>
where <list> is ci_command_table_pins.py --list output. Read-only."""
import hashlib, json, re, subprocess, sys
from pathlib import Path
PAT = re.compile(r"pip3? install|apt(-get)? install|\burllib\b|\brequests\b|\bcurl\b|\bwget\b|urlopen|socket\.|ensurepip")
table = json.loads(Path("ci/image/command-table.json").read_text())["scripts"]
def git(*args, cwd="."):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True).stdout
for line in Path(sys.argv[1]).read_text().splitlines():
    if not line.startswith("STALE: "):
        continue
    name = line.split(": ", 1)[1]
    repo, rel = (".", name)
    if name.startswith("gptp-processor/"):
        repo, rel = ("gptp-processor", name.split("/", 1)[1])
    pinned, origin = table[name]["sha256"], None
    for commit in git("log", "--format=%H", "--", rel, cwd=repo).decode().split():
        if hashlib.sha256(git("show", f"{commit}:{rel}", cwd=repo)).hexdigest() == pinned:
            origin = commit
            break
    if origin is None:
        print(f"NO ORIGIN\t{name}")
        continue
    added = [l[1:] for l in git("diff", origin, "--", rel, cwd=repo).decode(errors="replace").splitlines()
             if l.startswith("+") and not l.startswith("+++")]
    hits = [l.strip()[:110] for l in added if PAT.search(l)]
    print(f"{origin[:10]}\t{len(added):5d} added\t{len(hits)} hit(s)\t{name}")
    for h in hits:
        print(f"\t\t+ {h}")
