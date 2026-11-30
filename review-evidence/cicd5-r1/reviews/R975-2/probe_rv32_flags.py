#!/usr/bin/env python3
"""Reviewer probe: plant builders the RV32 flag gate's stated rules should refuse, and print its findings.

Usage: python3 probe_rv32_flags.py <checkout>
Each plant is a new module beside the gate's inputs (in memory; nothing is written to the checkout).
"""
import sys
from pathlib import Path

checkout = Path(sys.argv[1])
sys.path.insert(0, str(checkout / 'sw/firmware/ctrl/test'))
import check_rv32_flags as g  # noqa: E402

tree = g.checkout()
HEAD = 'import subprocess\nfrom ctrl_build import RV32_CODE_FLAGS\n\n'
PLANTS = {
    # FLAGS rule: "-O..." is documented as a code-generation flag; -Ofast is one GCC accepts.
    'ofast-optimisation': HEAD + 'def build(cc, src):\n    subprocess.run([cc, *RV32_CODE_FLAGS, "-Ofast", "-c", src])\n',
    'o3-control': HEAD + 'def build(cc, src):\n    subprocess.run([cc, *RV32_CODE_FLAGS, "-O3", "-c", src])\n',
    # COMPILE rule: the starred name must be ctrl_build's tuple; a later import rebinds it.
    'second-import-shadows': HEAD + 'from plant_flags import RV32_CODE_FLAGS\n\n'
                             'def build(cc, src):\n    subprocess.run([cc, *RV32_CODE_FLAGS, "-c", src])\n',
    # REBOUND rule: rebinding ctrl_build's tuple through the module attribute.
    'attribute-rebind': 'import subprocess\nimport ctrl_build\nfrom ctrl_build import RV32_CODE_FLAGS\n'
                        'ctrl_build.RV32_CODE_FLAGS = ctrl_build.RV32_CODE_FLAGS[:3]\n\n'
                        'def build(cc, src):\n    subprocess.run([cc, *RV32_CODE_FLAGS, "-c", src])\n',
    # A compile spelled through a flag tuple from a module outside this directory.
    'foreign-extra-tuple': HEAD + 'from fw_rv32 import EXTRA\n\n'
                           'def build(cc, src):\n    subprocess.run([cc, *RV32_CODE_FLAGS, *EXTRA, "-c", src])\n',
}
clean = g.findings(tree, g.COMPILES, g.STATED)
print(f'checkout findings: {clean}')
for name, text in PLANTS.items():
    got = [line for line in g.findings({**tree, 'plant.py': text}, g.COMPILES, g.STATED) if 'plant.py' in line]
    print(f'{name}: {"REFUSED " + repr(got) if got else "PASSES THE GATE (no finding)"}')
