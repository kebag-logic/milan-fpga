# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The night list (#1230): what night_list.py runs, most of it the control CPU's simulations.

A row holds the exact command. Another selection of a script's cases or another shape is another row. `verdict` is the
end of the log, which only a finished, passing run of that command prints. `named` finds each result that has a name.
A whole run must report every name that night_names.json holds for the row, each once. The boot row also pins each
name to its expected verdict; its four expected failures include their exact reasons."""
import json
import re
from dataclasses import dataclass
from pathlib import Path

#: Of the checkout; the copy that a run gets has all of them.
SUBMODULES = ('external', 'gptp-processor', 'protocol-processor', 'third_party/lwSRP', 'third_party/tsn-c-stack',
              'third_party/verilog-axis')
NAMES: dict[str, list[str] | dict[str, str]] = json.loads(Path(__file__).with_name('night_names.json').read_text())
SHAPE_1X1 = 'endstation_ax7101_1x1_tdm8'


@dataclass(frozen=True)
class Sim:
    """One run of a script. `{out}` in an option stands for its build directory."""
    name: str
    #: Its path from the root of the checkout: Python, or a shell script that ends with .sh.
    script: str
    options: tuple[str, ...]
    #: A regular expression.
    verdict: str
    #: What it takes as measured.
    minutes: float
    every_days: int = 1
    #: A regular expression with one group.
    named: str = ''
    #: Its self-test also runs and grades the simulation as the checkout has it.
    whole: bool = False


def bench(name: str) -> str:
    """The run.py of a directory of tb/verilator."""
    return f'tb/verilator/{name}/run.py'


def hooks(point: str, arm: str) -> Sim:
    """One of the four runs of the control timing hooks harness."""
    return Sim(f'hooks_{point}' + ('_answering' if arm == 'answering' else ''), bench('ctrl_service_hooks'),
               ('--build-dir', '{out}', '--point', point, '--record-findings', '--jobs', '3', '--arm', arm),
               rf'{point}, .*, face arm {arm}: [1-9]\d* groups, [1-9]\d* paths, 0 refusals, \d+ findings'
               r'(?:\nORDERING not applied for .*)?', 540, every_days=4, named=r'^GROUP (\S+)$')


SIMS = (
    Sim('chi_window_selftest', bench('ctrl_chi_window'), ('--build-dir', '{out}', '--self-test'),
        'ctrl_chi_window self-test: PASS', 11, named='^SELF-TEST PASS (.+?): '),
    Sim('region_decode_selftest', bench('ctrl_region_decode'), ('--build-dir', '{out}', '--self-test'),
        'ctrl_region_decode self-test: PASS', 6, named='^SELF-TEST PASS (.+?): '),
    Sim('fetch_port_selftest', bench('ctrl_fetch_port'), ('--build-dir', '{out}', '--self-test'),
        'ctrl_fetch_port self-test: PASS', 2,
        named=r'^\[PASS\] (planted: \S+(?=: )|short records(?=: )|the generator .+?(?=: |$))'),
    Sim('zynq_image_rx_selftest', bench('zynq_image_rx'), ('--build-dir', '{out}', '--self-test'),
        'zynq_image_rx self-test: PASS', 2, named=r'^\[PASS\] ([FT]\d|planted: .+?)(?=: |$)'),
    Sim('split_boot_1x1', bench('ctrl_split_boot'), ('--build-dir', '{out}'),
        rf'COMMAND .*/{SHAPE_1X1}\.yaml .*\n[\s\S]*\nctrl_split_boot: PASS \(0 finding\(s\)\)', 23,
        named=r'^GRADER (\S+): '),
    Sim('split_boot_selftest', bench('ctrl_split_boot'), ('--build-dir', '{out}', '--self-test'),
        r'ctrl_split_boot self-test: (\d+) of \1 native controls as required; (\d+) of \2 plants caught; '
        r'0 placement controls wrong', 96, every_days=7,
        named=r'^((?:NATIVE-CONTROL|PLACEMENT|PLANT) \S+): (?:as required|caught) '),
    Sim('reboot_selftest', bench('ctrl_reboot'), ('--build-dir', '{out}', '--self-test', '--jobs', '3'),
        r'ctrl_reboot self-test: (\d+) of \1 plants and controls caught\nctrl_reboot: PASS \(0 finding\(s\)\)',
        52, named=r'^((?:PLANT|CONTROL) \S+): caught ', whole=True),
    Sim('nvm_target_1x1', bench('nvm_split_target'), ('--build-dir', '{out}', '--point', '1x1'),
        r'# Saved-state cases on the split CPU, 1x1\n[\s\S]*\n(?:CASE|CONTROL) .*', 103,
        named=r'^((?:CASE \S+(?= pass: )|CONTROL \S+(?= caught: )))'),
    Sim('nvm_capture_1x1', bench('nvm_capture_cpu'), ('--build-dir', '{out}', '--shape', SHAPE_1X1),
        rf'\{{\n  "shape": "{SHAPE_1X1}",\n  "captures": 16,\n[\s\S]*\n  "traffic": "on",\n[\s\S]*\n\}}', 55,
        named=r'^      "index": (\d+),$'),
    *(hooks(point, arm) for arm in ('idle', 'answering') for point in ('1x1', '8x8')),
    Sim('move_proof_selftest', 'scripts/move_proof_selftest.sh', (), 'move_proof self-test: 331/331 arms passed', 28),
    Sim('act_ci_small_host', 'scripts/act_ci_small_host_selftest.py', (), 'small-host runner control: PASS', 3),
)


def result_error(sim: Sim, log: str, names: list[str]) -> str:
    """Check every result, including failures which the passing-name pattern cannot match."""
    prefixes = {
        'chi_window_selftest': r'SELF-TEST ', 'region_decode_selftest': r'SELF-TEST ',
        'fetch_port_selftest': r'\[(?:PASS|FAIL)\] ', 'zynq_image_rx_selftest': r'\[(?:PASS|FAIL)\] ',
        'split_boot_1x1': r'GRADER ', 'split_boot_selftest': r'(?:NATIVE-CONTROL|PLACEMENT|PLANT) ',
        'reboot_selftest': r'(?:PLANT|CONTROL) ', 'nvm_target_1x1': r'(?:CASE|CONTROL) ',
    }
    prefix = r'GROUP ' if sim.name.startswith('hooks_') else prefixes.get(sim.name)
    if prefix:
        for line in log.splitlines():
            if not re.match(prefix, line):
                continue
            if sim.name == 'split_boot_1x1':
                name, separator, verdict = line.removeprefix('GRADER ').partition(': ')
                expected = NAMES[sim.name].get(name)
                if separator and expected and (verdict == expected if expected != 'PASS'
                                               else re.match(r'PASS\b', verdict)
                                               and not re.search(r'\b(?:FAIL|ESCAPED|WRONG)\b', verdict)):
                    continue
                return 'a result has an unexpected verdict'
            if not re.match(sim.named, line) or re.search(r'\b(?:FAIL|ESCAPED|WRONG)\b', line):
                return 'a result has an unexpected verdict'
    totals = []
    if sim.name == 'reboot_selftest':
        totals = [(r'ctrl_reboot self-test: (\d+) of (\d+) plants and controls caught', [len(names)] * 2)]
    elif sim.name.startswith('hooks_'):
        totals = [(r': (\d+) groups,', [len(names)])]
    elif sim.name == 'split_boot_selftest':
        native = sum(name.startswith('NATIVE-CONTROL ') for name in names)
        plants = sum(name.startswith('PLANT ') for name in names)
        totals = [(r'(\d+) of (\d+) native controls as required; (\d+) of (\d+) plants caught',
                   [native, native, plants, plants])]
    for pattern, expected in totals:
        found = re.findall(pattern, log)
        if len(found) != 1 or list(map(int, (found[0],) if isinstance(found[0], str) else found[0])) != expected:
            return 'the total disagrees with the named results'
    return ''
