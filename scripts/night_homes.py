# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""What starts each simulation and self-test that no suite runner finds by itself (#1230).

Two kinds of file need a start that somebody wrote down:

- The run.py of a directory of tb/verilator without a Makefile. With a Makefile, scripts/run_all_suites.sh finds it.
  A start is a workflow, a member of the LiteX legs (sw/litex/ctrl_sim_member.py) or the night list (night_list.py).
  A command counts when it surely runs: first in its line, or after a semicolon or a `cd`, in a step without branches,
  loops, functions or an early exit. The condition of its step and job may name a context (`github.`, `needs.`) or a
  status. A line that names the script in any other way is a finding.
  A self-test is no start of the simulation, since it can pass while the simulation does not build; the night list
  marks the one whose self-test runs the simulation too.
- A self-test in a file of its own, scripts/*selftest*. A start is a workflow, the night list or another script that
  imports it. Whether anything starts that other script is not seen here. An import of a class alone is no start: the
  proof kit's tools take their counter from proof_selftest.py.

`night_list.py check` prints the findings, and `table` the table that docs/testing/TESTING.md must hold."""
import ast
import re
import shlex
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import yaml

BENCHES = 'tb/verilator'
PAGE = 'docs/testing/TESTING.md'
SELF_TESTS = ('--self-test', '--selftest')
CI_IMAGE = '[by hand](CI_IMAGE.md): it needs the pinned shell parser of the CI image'
#: What nothing starts, and why. An entry that has a start, or whose file is gone, is refused.
UNSTARTED = {
    f'{BENCHES}/ctrl_service_budget/run.py': 'by hand: its time at 1x1 is not measured (#1230)',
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


def switched_off(part: dict) -> bool:
    """Whether a job or a step never runs."""
    return str(part.get('if', '')).replace(' ', '').lower() in ('false', '${{false}}')


def can_change(part: dict) -> bool:
    """Whether the condition of a job or a step is absent, or names something that differs between two runs."""
    return 'if' not in part or bool(re.search(r'\b(github|needs|steps|inputs|matrix|vars|env)\.|\b(success|always)\(\)',
                                              str(part['if'])))


def commands(text: str) -> list[tuple[bool, list[str]]]:
    """The words of each command of a step, comments left out and continued lines joined, and whether it surely runs:
    first in its line or after a semicolon or a `cd`, in a step without branches, loops, functions or an early exit."""
    found, plain = [], not re.search(r'^\s*(if|for|while|until|case|function|exit|exec|\w+\s*\(\))(\s|$|\{)', text,
                                     re.MULTILINE)
    for line in text.replace('\\\n', ' ').splitlines():
        words = shlex.shlex(line, posix=True, punctuation_chars=True)
        words.whitespace_split = True
        command: list[str] = []
        sure = plain
        try:
            for word in [*words, ';']:
                if set(word) <= set('();<>|&'):
                    found.append((sure, command))
                    sure = plain and (word == ';' or word == '&&' and sure and command[:1] == ['cd'])
                    command = []
                elif command or not re.match(r'\w+=', word):
                    command.append(word)
        except ValueError:  # a quotation over several lines
            found.append((False, line.split()))
    return found


def workflow_starts(root: Path) -> tuple[set[Start], list[str]]:
    """The commands of the workflows that surely start such a script, and the lines that name one in another way."""
    wanted = re.compile(rf'(?:\./)?({BENCHES}/\w+/run\.py|scripts/\w*selftest\w*\.(?:py|sh))')
    found, unread = set(), []
    for path in sorted((root / '.github/workflows').glob('*.yml')):
        jobs = [job for job in yaml.safe_load(path.read_text())['jobs'].values() if not switched_off(job)]
        steps = [(can_change(job) and can_change(step), step) for job in jobs for step in job.get('steps', ())
                 if 'run' in step and not switched_off(step)]
        for clear, (sure, command) in ((clear, command) for clear, step in steps for command in commands(step['run'])):
            words = [word for word in command if word not in ('-B', '-u')]
            at = 1 if words and re.fullmatch(r'python3?|bash|sh', words[0]) else 0
            started = wanted.fullmatch(words[at]) if len(words) > at else None
            if started and clear and sure:
                found.add(Start(started[1], any(option in words for option in SELF_TESTS), f'`{path.name}`',
                                'each run of that workflow that selects it'))
            elif wanted.search(' '.join(words)):
                unread.append(f'{path.name}: `{" ".join(words)}` names a simulation or a self-test, and it is not '
                              'clear that it starts it')
    return found, unread


def constants(call: ast.Call) -> list[str]:
    """The words that a call is given."""
    return [word.value for word in call.args if isinstance(word, ast.Constant) and isinstance(word.value, str)]


def calls(tree: ast.AST, name: str) -> list[ast.Call]:
    """The calls of a function, by the end of its name."""
    return [node for node in ast.walk(tree) if isinstance(node, ast.Call) and ast.unparse(node.func).endswith(name)]


def member_starts(root: Path) -> set[Start]:
    """The simulations that a member of the LiteX legs hands to ctrl_sim_member.member when it is started."""
    legs = ast.parse((root / 'scripts/ci_litex_legs.py').read_text())
    members = {word.value for word in ast.walk(legs) if isinstance(word, ast.Constant)}
    found = set()
    for path in sorted((root / 'sw/litex').glob('test_*.py')):
        body = ast.parse(path.read_text()).body
        own = ast.Module([node for node in body if not isinstance(node, (ast.FunctionDef, ast.ClassDef))], [])
        for words in map(constants, calls(own, 'member') if path.stem in members else ()):
            found.add(Start(f'{BENCHES}/{words[0]}/run.py', any(option in words for option in SELF_TESTS),
                            f'the LiteX legs of `elaborate.yml`, `{path.stem}`', 'each full run'))
    return found


def night_starts(entries: Iterable[Listed]) -> set[Start]:
    """The entries of the night list."""
    found = set()
    for entry in entries:
        often = 'every night' if entry.every_days == 1 else f'every {entry.every_days} days'
        found.add(Start(entry.script, not entry.whole and any(option in entry.options for option in SELF_TESTS),
                        f'the night list, `{entry.name}`, about {entry.minutes:g} minutes', often))
    return found


def imported(root: Path) -> set[str]:
    """The self-tests that another script imports, a class alone not counted, or loads as a module by its name."""
    found = set()
    for path in sorted((root / 'scripts').glob('*.py')):
        tree, names = ast.parse(path.read_text()), set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names |= {name.name for name in node.names}
            elif isinstance(node, ast.ImportFrom) and any(not name.name[0].isupper() for name in node.names):
                names.add(node.module)
        names |= {word for call in calls(tree, '_module') for word in constants(call)}
        found |= {f'scripts/{name}.py' for name in names if name != path.stem}
    return found


def starts(root: Path, entries: Iterable[Listed]) -> list[Start]:
    """Every start of a simulation or a self-test that needs one."""
    known = {*simulations(root), *self_tests(root)}
    found = workflow_starts(root)[0] | member_starts(root) | night_starts(entries)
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
        options = [option for option in entry.options if option.startswith('--')]
        known = {word for call in calls(ast.parse(script.read_text()), '.add_argument')
                 for word in constants(call)} if options else set()
        wrong += [f'{entry.name}: {entry.script} has no option {option}' for option in options if option not in known]
    return wrong


def findings(root: Path, entries: Iterable[Listed]) -> list[str]:
    """What is wrong, one line each."""
    entries = list(entries)
    found = starts(root, entries)
    benches, tests = simulations(root), self_tests(root)
    started = {start.script for start in found if start.script in tests or not start.self_test}
    started |= imported(root) & set(tests)
    wrong = list_findings(root, entries) + workflow_starts(root)[1]
    wrong += [f'{script}: nothing starts it. Give it a workflow step, an entry of the night list '
              '(scripts/night_list.py) or, for a simulation, a member of the LiteX legs'
              for script in benches + tests if script not in started and script not in UNSTARTED]
    wrong += [f'{script}: UNSTARTED names it, but something starts it, or it is gone' for script in UNSTARTED
              if script in started or script not in benches + tests]
    if table(found) not in (root / PAGE).read_text():
        wrong.append(f'{PAGE}: its table is not the one that `scripts/night_list.py table` prints')
    return wrong
