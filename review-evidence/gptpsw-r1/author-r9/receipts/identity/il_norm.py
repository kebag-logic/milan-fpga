#!/usr/bin/env python3
"""il_norm.py IL > MODULES: each module of an RTLIL dump with its automatic names (a `$`-name ending in `$<n>`,
which Yosys forms from the source file, its line and a global counter) renamed by first appearance within the module,
then hashed: two elaborations agree on a module exactly when their logic and user names agree."""
import hashlib, re, sys
text = open(sys.argv[1]).read()
PRIO = re.compile(r'parameter \\PRIORITY (\d+)')
AUTO = re.compile(r'\$[a-z_0-9]+(?:\$[^\s$]+)*\$[0-9]+')  # `$`-separated segments ending in the counter
for m in re.finditer(r'^module (\S+)\n(.*?)^end\n', text, re.S | re.M):
    seen = {}
    body = AUTO.sub(lambda a: seen.setdefault(a.group(0), f'$n{len(seen)}'), m.group(2))
    # $memwr's PRIORITY is a global counter too; only its order within the module is logic, so it becomes its rank
    ranks = {v: i for i, v in enumerate(sorted({int(p) for p in PRIO.findall(body)}))}
    body = PRIO.sub(lambda p: f'parameter \\PRIORITY {ranks[int(p.group(1))]}', body)
    print(hashlib.sha256(body.encode()).hexdigest()[:16], m.group(1))
