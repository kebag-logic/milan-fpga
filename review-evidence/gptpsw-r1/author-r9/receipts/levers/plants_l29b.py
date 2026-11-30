#!/usr/bin/env python3
"""plants_l29b.py SCRATCH: the port arm (ctrl_arms.arm_port) on the lane's firmware tree, then on five copies of it,
each with one admission defect planted in loop/ctrl_loop.c; prints each run's L29b failures. Run from
sw/firmware/ctrl/test."""
import shutil, sys
from pathlib import Path
sys.path.insert(0, '.'); sys.path.insert(0, '../../gtest')
import fw_gtest
from ctrl_build import Tree, CTRL
import ctrl_arms
S = Path(sys.argv[1])
PLANTS = {
    'bound': ('\tif (ch < MBX_N_CH) {\n\t\tl->rx[ch].cost_us = cost_us;', '\tif (ch <= MBX_N_CH) {\n\t\tl->rx[ch].cost_us = cost_us;'),
    'no-clock-waits': ('\t\tif (l->rx[ch].cost_us != 0u && l->clock != NULL) {\n',
                       '\t\tif (l->rx[ch].cost_us != 0u && l->clock == NULL) {\n\t\t\tbreak;\n\t\t}\n\t\tif (l->rx[ch].cost_us != 0u && l->clock != NULL) {\n'),
    'stale-clock': ('now = k >= l->rx_cap ? now : l->clock(l->clock_ctx);', 'now = k >= l->rx_cap ? 0u : l->clock(l->clock_ctx);'),
    'drain-again': ('l->rx[ch].cost_us != 0u && ch + 1u != l->drain_ch &&', 'l->rx[ch].cost_us != 0u &&'),
    'first-again': ('ch + 1u != l->drain_ch &&\n\t\t\t    ch + 1u != l->first_ch) {', 'ch + 1u != l->drain_ch) {'),
}
def run(tree, tag):
    o = ctrl_arms.arm_port(Tree(tree, S / f'gt/l29b-{tag}', S / f'gt/l29b-{tag}-r', fw_gtest.Build(jobs=8)))
    fails = sorted({l.strip() for l in o.log.splitlines() if 'L29b' in l and ('Failure' in l or 'L29b ' in l) and 'OK' not in l})
    return o.rc, [l for l in o.log.splitlines() if 'PASSED' in l or 'FAILED  ]' in l][:3], fails[:4]
print('unplanted', *run(CTRL, 'base'))
for name, (a, b) in PLANTS.items():
    d = S / f'plant/l29b-{name}'
    if d.exists():
        shutil.rmtree(d)
    shutil.copytree(CTRL, d)
    p = d / 'loop/ctrl_loop.c'
    s = p.read_text()
    assert s.count(a) == 1, name
    p.write_text(s.replace(a, b))
    print(name, *run(d, name))
