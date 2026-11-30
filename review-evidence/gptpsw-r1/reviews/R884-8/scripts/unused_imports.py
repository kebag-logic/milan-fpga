#!/usr/bin/env python3
"""unused_imports.py - list names a module imports and never reads, at two revisions.

Purpose: a split that moves functions out of a module can leave the imports they needed behind. For each module the
split touched, this lists the imported names the module's own code never reads, at the old and at the new revision,
so an import the split orphaned shows as new. A name re-exported on purpose (read by other modules through this one)
is listed too: the reader decides.

Inputs:  REPO, OLD, NEW  a git checkout and the two revisions
Output:  one line per module: the unread imports that are new at NEW.
Run:     python3 unused_imports.py REPO OLD NEW
"""
import ast
import subprocess
import sys

if len(sys.argv) != 4:
    sys.exit(__doc__)
REPO, OLD, NEW = sys.argv[1:]
MODULES = ('scripts/suite_shards.py', 'scripts/suite_measure.py', 'sw/litex/test_ctrl_memory.py',
           'sw/litex/ctrl_memory_bus.py', 'sw/firmware/ctrl/test/ctrl_mutants.py',
           'sw/firmware/ctrl/test/loop_admission_mutants.py',
           *(f'tb/verilator/ctrl_service_budget/{name}.py' for name in (
               'build', 'grade', 'run', 'scenario', 'selftest', 'join_grade', 'aem_image', 'link_map', 'tx_ring',
               'window_stimulus')))


def unread(revision: str, path: str) -> set[str] | None:
    """The names a module binds by import and never loads; None where the module does not exist."""
    done = subprocess.run(['git', '-C', REPO, 'show', f'{revision}:{path}'], capture_output=True, text=True,
                          check=False)
    if done.returncode != 0:
        return None
    tree = ast.parse(done.stdout)
    bound = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            bound |= {(alias.asname or alias.name).split('.')[0] for alias in node.names}
    read = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
    read |= {node.value.id for node in ast.walk(tree) if isinstance(node, ast.Attribute)
             and isinstance(node.value, ast.Name)}
    return bound - read - {'annotations'}


for module in MODULES:
    before, after = unread(OLD, module), unread(NEW, module)
    new = sorted(after - (before or set()))
    print(f"{module}: unread imports new at the head: {new if new else 'none'}")
