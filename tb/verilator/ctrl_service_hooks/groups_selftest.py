# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The groups' part of the hook harness's self-test (#899), run by hooks_selftest.py.

What each of its own rows states, what the face arm tells the CPU budget harness's groups, and which flash times each
group runs with: a wrong one refuses paths that the image serves, so the run has no figure for them. And which groups
are under the composed load. MUTANTS takes each rule back.
"""
from __future__ import annotations

import dataclasses
import os
import tempfile
from collections.abc import Callable
from contextlib import AbstractContextManager
from pathlib import Path
from unittest.mock import patch

import answers
import bind_save
import hooks
import run
import save_window
import scenario

#: The variable the testbench reads a flash part's times from (sim_main.cpp).
FLASH_TIMES = 'BUDGET_FLASH_US'
LOADED_NOTIFY = hooks.loaded_notify_group


#: The shipping point.
POINT = scenario.Point('1x1', 'endstation_ax7101_1x1_tdm8', 1, 1, 2, 1, 1)


def check_own_rows() -> None:
    """Every row of this harness that ends at a response states that response, as answers.py reads it."""
    with patch.object(hooks, 'counter_descriptors', lambda build: [(5, 0)]):
        own = [hooks.loaded_notify_group(POINT), hooks.loaded_counters_group(POINT), hooks.aging_group(POINT),
               *hooks.counters_groups(POINT, {}), *hooks.late_groups(POINT)]
    wrong = answers.unstated([probe for group in own for probe in group.probes])
    if wrong:
        raise AssertionError('; '.join(wrong))


def check_variants() -> None:
    """The answering arm's groups are the CPU budget harness's answering-ports ones, the idle arm's the image's."""
    seen: dict[str, str | None] = {}
    for arm in ('idle', 'answering'):
        def made(_: scenario.Point, build: dict, arm: str = arm) -> list[scenario.Group]:
            """No group, the variant noted."""
            seen[arm] = build.get('variant')
            return []
        with patch.object(scenario, 'all_groups', made), patch.object(hooks, 'counters_groups', lambda p, build: []):
            hooks.groups(POINT, dict(arm=arm))
    if seen != dict(idle=None, answering='answering-ports'):
        raise AssertionError(str(seen))


def check_flash_times() -> None:
    """A group that times the flash part runs with its times, and no other group with any."""
    save = dict(a={}, b=dict(flash_us=(120000, 500)), c=dict(flash_us=(90000, 400)))
    groups = [scenario.Group(name, ['wait cycles 1'], save=own) for name, own in save.items()]
    seen: dict[str, str | None] = {}

    def simulated(argv: list[str], env: dict[str, str] | None = None, **_: object) -> None:
        """No simulation, each listed script's flash times noted."""
        for line in Path(argv[2]).read_text().splitlines():
            seen[Path(line.split('\t')[1]).stem] = (os.environ if env is None else env).get(FLASH_TIMES)
    with tempfile.TemporaryDirectory() as tmp, patch.object(run.subprocess, 'run', simulated):
        run.run_groups(Path(tmp), dict(executable_sha256='0'), Path(tmp), groups, 1)
    if seen != dict(a=None, b='120000:500', c='90000:400'):
        raise AssertionError(str(seen))


def response_unstated(p: scenario.Point) -> scenario.Group:
    """The loaded notify group with its row's response stated in words answers.py does not know (the earlier rule)."""
    g = LOADED_NOTIFY(p)
    g.probes = [dataclasses.replace(probe, expect='aecp_response') for probe in g.probes]
    return g


def check_save_windows_loaded() -> None:
    """A window opened in a save is under the composed load, as its backlog row is; the save alone is not."""
    path = dict(probe='x.if0', path=('x', 0), row='x', interface=0, family='adp', ms=1.0, cpu_cycles=1, wait_ms=0.0)
    loaded = {group: run.hook_row(path, group)['loaded']
              for group in ('backlog-adp', 'backlog-adp@verify-3', 'backlog-adp@blank-aged2-5', 'save')}
    if loaded != {'backlog-adp': True, 'backlog-adp@verify-3': True, 'backlog-adp@blank-aged2-5': True, 'save': False}:
        raise AssertionError(str(loaded))


CHECKS: dict[str, Callable[[], None]] = {
    'every own row states its response': check_own_rows,
    'the face arm chooses the budget harness\'s variant': check_variants,
    'each group runs with its own flash times': check_flash_times,
    'a window in a save is under the composed load': check_save_windows_loaded,
}
#: Each mutant: its name, the rule it replaces, and the check that must fail.
MUTANTS: tuple[tuple[str, Callable[[], AbstractContextManager], str], ...] = (
    ('groups: a row\'s response stated in unknown words', lambda: patch.object(
        hooks, 'loaded_notify_group', response_unstated), 'every own row states its response'),
    ('groups: the answering arm made for the image as linked', lambda: patch.object(
        hooks, 'as_the_budget_reads_it', lambda build: build), 'the face arm chooses the budget harness\'s variant'),
    ('groups: the flash times left out of the run', lambda: patch.object(
        bind_save, 'environment', lambda save, journal: {}), 'each group runs with its own flash times'),
    ('groups: a window in a save counts as alone', lambda: patch.object(
        save_window, 'row', lambda name: name), 'a window in a save is under the composed load'),
)
