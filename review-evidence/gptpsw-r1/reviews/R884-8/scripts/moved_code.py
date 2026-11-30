#!/usr/bin/env python3
"""moved_code.py - check that a module split moved its functions unchanged.

Purpose: a split that claims no behaviour change must carry each moved definition as it was. For every top-level
function, class and assignment that left an old module, this compares its syntax tree at the old revision with the
same name's in the new modules at the new revision, comments and layout aside.

Inputs:  REPO  a git checkout holding both revisions
         OLD   the revision before the split
         NEW   the revision after it
Output:  one line per definition that left a module: IDENTICAL, CHANGED (with the new home) or GONE.
Run:     python3 moved_code.py REPO OLD NEW
"""
import ast
import subprocess
import sys

if len(sys.argv) != 4:
    sys.exit(__doc__)
REPO, OLD, NEW = sys.argv[1:]
#: Each module that shrank, and the modules its parts may have moved to.
SPLITS = {
    'scripts/suite_shards.py': ('scripts/suite_measure.py',),
    'sw/litex/test_ctrl_memory.py': ('sw/litex/ctrl_memory_bus.py',),
    'tb/verilator/ctrl_service_budget/build.py': ('tb/verilator/ctrl_service_budget/link_map.py',),
    'tb/verilator/ctrl_service_budget/grade.py': ('tb/verilator/ctrl_service_budget/tx_ring.py',),
    'tb/verilator/ctrl_service_budget/run.py': ('tb/verilator/ctrl_service_budget/join_grade.py',),
    'tb/verilator/ctrl_service_budget/scenario.py': ('tb/verilator/ctrl_service_budget/aem_image.py',),
    'tb/verilator/ctrl_service_budget/selftest.py': ('tb/verilator/ctrl_service_budget/window_stimulus.py',),
    'sw/firmware/ctrl/test/ctrl_mutants.py': ('sw/firmware/ctrl/test/loop_admission_mutants.py',),
}


def definitions(revision: str, path: str) -> dict[str, str]:
    """Each top-level definition of a module at a revision, by name, as a dump of its syntax tree."""
    done = subprocess.run(['git', '-C', REPO, 'show', f'{revision}:{path}'], capture_output=True, text=True,
                          check=False)
    if done.returncode != 0:
        return {}
    found = {}
    for node in ast.parse(done.stdout).body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            found[node.name] = ast.dump(node)
        elif isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            found[node.targets[0].id] = ast.dump(node)
    return found


for old_path, homes in SPLITS.items():
    before, after = definitions(OLD, old_path), definitions(NEW, old_path)
    for name in sorted(set(before) - set(after)):
        verdict = 'GONE'
        for home in homes:
            moved = definitions(NEW, home)
            if name in moved:
                verdict = ('IDENTICAL' if moved[name] == before[name] else 'CHANGED') + f' in {home}'
        print(f'{old_path}: {name}: {verdict}')
    for name in sorted(set(before) & set(after)):
        if before[name] != after[name]:
            print(f'{old_path}: {name}: EDITED IN PLACE')
