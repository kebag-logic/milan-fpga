#!/usr/bin/env python3
"""fullgrade.py RESULTS POINT: RULING-1707's STOP figures from one full leg's results directory (run.py's part0).

Reads every group grade (<group>.json; results.json is the run's) and prints:
- the passes over THE SHARE (2.000 ms, 200,000 CPU cycles) and the worst pass, with its group;
- the gPTP record service, the largest gptp *.last probe, and the Pdelay turnaround, the largest pdelay_resp probe;
- the run's refusals and every budget miss by row.
Exit 0 always: the verdict is the reader's, against the ruling's thresholds, printed beside each figure.
"""
import json
import sys
from pathlib import Path

d, point = Path(sys.argv[1]), sys.argv[2]
over = passes = 0
worst = (0, '')
record = (0.0, '')
turn = (0.0, '')
misses = []
groups = 0
for f in sorted(d.glob('*.json')):
    if f.name == 'results.json':
        continue
    g = json.loads(f.read_text())
    if 'probes' not in g:
        continue
    groups += 1
    p = g.get('passes') or {}
    if p:
        over += p['share']['over']
        passes += p['share'].get('passes', 0)
        worst = max(worst, (p['worst']['cycles'], g['group']))
    for q in g['probes']:
        ms = q.get('ms') or 0.0
        if 'gptp' in q['probe'] and 'last' in q['probe']:
            record = max(record, (ms, f"{g['group']} {q['probe']}"))
        if 'pdelay_resp' in q['probe']:
            turn = max(turn, (ms, f"{g['group']} {q['probe']}"))
        if not q.get('within_budget', True) or q.get('status') != 'measured':
            misses.append(f"{g['group']} {q['probe']} {q.get('status')} {ms:.5f} ms budget {q.get('budget_ms')}")
res = json.loads((d / 'results.json').read_text()) if (d / 'results.json').is_file() else None
refusals = (res or {}).get('refusals') or []
one_if = point == '8x8-1if'
print(f'# {point}: {groups} group grades read from {d.name}; results.json {"present" if res is not None else "ABSENT"}')
print(f'passes over THE SHARE: {over} (STOP if > 0)')
print(f'worst pass: {worst[0]:,} cycles = {worst[0] / 1e5:.3f} ms in {worst[1]}'
      + (' (STOP if > 1.96 ms)' if one_if else ' (STOP if > 2.000 ms)'))
print(f'gPTP record service, max: {record[0]:.5f} ms ({record[1]})' + (' (STOP if > 10 ms)' if one_if else
                                                                      ' (reported, owed to #872; STOP if > 12 ms)'))
print(f'Pdelay turnaround, max: {turn[0]:.5f} ms ({turn[1]})' + (' (STOP if > 10 ms)' if one_if else ''))
print(f'refusals: {len(refusals)}' + ''.join(f'\n- {r}' for r in refusals))
print(f'budget misses and unmeasured instances: {len(misses)}' + ''.join(f'\n- {m}' for m in misses))
