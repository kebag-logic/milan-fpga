# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""What starts each simulation and self-test that no suite runner finds by itself (#1230).

Two kinds of file need a start that somebody wrote down:

- The run.py of a directory of tb/verilator without a Makefile. With a Makefile, scripts/run_all_suites.sh finds it.
  A start is a workflow, a member of the LiteX legs (sw/litex/ctrl_sim_member.py) or the night list (night_list.py).
  A self-test is no start of the simulation, since it can pass while the simulation does not build; the night list
  marks the one whose self-test runs the simulation too.
- A self-test in a file of its own, scripts/*selftest*. A start is a workflow, the night list or another script that
  imports it. Whether anything starts that other script is not seen here. An import of a class alone is no start: the
  proof kit's tools take their counter from proof_selftest.py.

`night_list.py check` prints the findings, and `table` the table that docs/testing/TESTING.md must hold."""
import ast
import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

BENCHES = 'tb/verilator'
PAGE = 'docs/testing/TESTING.md'
SELF_TESTS = ('--self-test', '--selftest')
CI_IMAGE = '[by hand](CI_IMAGE.md): it needs the pinned shell parser of the CI image'
#: What nothing starts, and why. An entry that has a start, or whose file is gone, is refused.
UNSTARTED = {
    f'{BENCHES}/ctrl_service_budget/run.py': 'by hand: its time at 1x1 is not measured (#1315)',
    'scripts/proof_selftest.py': 'by hand: two of its eight self-tests fail with the pinned Verilator (#1248)',
    'scripts/ci_differential_selftest.py': CI_IMAGE,
    'scripts/ci_inventory_exact_selftest.py': CI_IMAGE,
    'scripts/ci_inventory_nodes_selftest.py': CI_IMAGE,
    'scripts/ci_inventory_patterns_selftest.py': CI_IMAGE,
    'scripts/ci_tool_inventory_selftest.py': CI_IMAGE,
}


class Listed(Protocol):
    """What this module reads of an entry of the night list."""
    name: str
    script: str
    options: tuple[str, ...]
    minutes: float
    every_days: int
    group: str
    whole: bool


@dataclass(frozen=True, order=True)
class Start:
    """One place that starts a script."""
    script: str
    self_test: bool
    by: str
    often: str


def simulations(root: Path) -> list[str]:
    """The run.py of each directory of tb/verilator that holds a script and no Makefile."""
    return sorted(f'{BENCHES}/{folder.name}/run.py' for folder in (root / BENCHES).iterdir()
                  if folder.is_dir() and not (folder / 'Makefile').exists() and any(folder.glob('*.py')))


def self_tests(root: Path) -> list[str]:
    """The self-tests that are a file of their own."""
    return sorted(f'scripts/{path.name}' for path in (root / 'scripts').glob('*selftest*')
                  if path.suffix in ('.py', '.sh'))


def workflow_starts(root: Path) -> set[Start]:
    """The commands of the workflows that start such a script, comments left out."""
    wanted = rf'({BENCHES}/\w+/run\.py|scripts/\w*selftest\w*\.(?:py|sh))(.*)'
    found = set()
    for path in sorted((root / '.github/workflows').glob('*.yml')):
        for line in path.read_text().splitlines():
            for script, options in re.findall(wanted, '' if line.lstrip().startswith('#') else line):
                found.add(Start(script, any(option in options.split() for option in SELF_TESTS), f'`{path.name}`',
                                'each run of that workflow that selects it'))
    return found


def member_starts(root: Path) -> set[Start]:
    """The simulations that a test_*.py of sw/litex hands to ctrl_sim_member.member."""
    found = set()
    for path in sorted((root / 'sw/litex').glob('test_*.py')):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == 'member':
                words = [word.value for word in node.args if isinstance(word, ast.Constant)]
                found.add(Start(f'{BENCHES}/{words[0]}/run.py', any(option in words for option in SELF_TESTS),
                                f'the LiteX legs of `elaborate.yml`, `{path.stem}`', 'each full run'))
    return found


def night_starts(entries: Iterable[Listed]) -> set[Start]:
    """The entries of the night list."""
    entries = list(entries)
    found = set()
    for entry in entries:
        often = 'every night' if entry.every_days == 1 else f'every {entry.every_days} days'
        if entry.group:
            often = f'one of {sum(other.group == entry.group for other in entries)} each night'
        found.add(Start(entry.script, not entry.whole and any(option in entry.options for option in SELF_TESTS),
                        f'the night list, `{entry.name}`, about {entry.minutes:g} minutes', often))
    return found


def imported(root: Path) -> set[str]:
    """The self-tests that another script imports, a class alone not counted, or names as a module to load."""
    found = set()
    for path in sorted((root / 'scripts').glob('*.py')):
        text = path.read_text()
        names = set(re.findall(r"""['"](\w*selftest\w*)['"]""", text))
        names |= set(re.findall(r'(?m)^\s*import (\w*selftest\w*)', text))
        names |= {module for module, first in re.findall(r'(?m)^\s*from (\w*selftest\w*) import \(?\s*(\w)', text)
                  if not first.isupper()}
        found |= {f'scripts/{name}.py' for name in names if name != path.stem}
    return found


def starts(root: Path, entries: Iterable[Listed]) -> list[Start]:
    """Every start of a simulation or a self-test that needs one."""
    known = {*simulations(root), *self_tests(root)}
    found = workflow_starts(root) | member_starts(root) | night_starts(entries)
    return sorted(start for start in found if start.script in known)


def table(found: Iterable[Start]) -> str:
    """The table of TESTING.md: the simulations, the night list, and what nothing starts. The self-tests that a
    workflow starts are left out: they are many, and the workflow names each."""
    rows = [(f'`{start.script}`' + (', its self-test' if start.self_test else ''), start.by, start.often)
            for start in found if start.script.startswith(BENCHES) or 'night list' in start.by]
    rows += [(f'`{script}`', 'nothing', why) for script, why in UNSTARTED.items()]
    lines = ['| Script | Started by | How often |', '|---|---|---|']
    return '\n'.join(lines + [f'| {" | ".join(row)} |' for row in sorted(rows)])


def list_findings(root: Path, entries: Iterable[Listed]) -> list[str]:
    """Entries of the night list that name a script or an option that is gone."""
    wrong = []
    for entry in entries:
        script = root / entry.script
        if not script.is_file():
            wrong.append(f'{entry.name}: the night list starts {entry.script}, which is not there')
            continue
        text = script.read_text()
        wrong += [f'{entry.name}: {entry.script} has no option {option}' for option in entry.options
                  if option.startswith('--') and f"'{option}'" not in text]
    return wrong


def findings(root: Path, entries: Iterable[Listed]) -> list[str]:
    """What is wrong, one line each."""
    entries = list(entries)
    found = starts(root, entries)
    benches, tests = simulations(root), self_tests(root)
    started = {start.script for start in found if start.script in tests or not start.self_test}
    started |= imported(root) & set(tests)
    wrong = list_findings(root, entries)
    wrong += [f'{script}: nothing starts it. Give it a workflow step, an entry of the night list '
              '(scripts/night_list.py) or, for a simulation, a member of the LiteX legs'
              for script in benches + tests if script not in started and script not in UNSTARTED]
    wrong += [f'{script}: UNSTARTED names it, but something starts it, or it is gone' for script in UNSTARTED
              if script in started or script not in benches + tests]
    if table(found) not in (root / PAGE).read_text():
        wrong.append(f'{PAGE}: its table is not the one that `scripts/night_list.py table` prints')
    return wrong
