#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""A REBOOT's reload finds the flash idle (issue #1210), on the all-fabric writer.

The reload reads the configuration from the flash the writer saves into. The
host model carries `KL_reboot_ctrl`'s rule (`nvm_host.c`, `advance_reset`):
the PHY hold ends 3,500 ms after it began, or later when the open capture
ends, and at 12,000 ms in any case. A run ends at the reload.

Each case makes a change, and a REBOOT at every 250 ms from 0 to 9 s after it
(to 7 s with the slowest flash, so the hold meets one attempt, not two):

  good        a flash inside its data sheet, 3,000 ms for an erase
  fails       an erase that ends in time and leaves a byte
  slow        an erase of 5,000 ms, past the writer's own timeout
  very slow   one of 9,000 ms, past the 8,000 ms commit deadline too
  never idle  a page program that never ends, at once or after a 3,000 ms erase

each with the binding manager's alarm down and up. The alarm takes the drain
away, so the hold alone keeps the reload off the flash. Required: the flash is
idle at the reload and the hold ends before its limit, except in the last
cases, which reach the limit and reload there; and a good flash has every
change saved at the reload. After a failed attempt the hold does not wait for
the retry, so no other case claims its change.

In one more case a console commit meets the RELEASE that waits for the flash,
and is deferred.
"""
from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import test_nvm_firmware as nvm

HOLD_MS, LIMIT_MS = 3_500, 12_000
STEP_MS, LAST_MS, LAST_VERY_SLOW_MS = 250, 9_000, 7_000
RELOAD = re.compile(r"^HOST reload reboot_ms=(\d+) drain_ms=(\d+) hold_ms=(\d+) flash_busy=(\d) unsaved=(\d)$", re.M)
#: the flash of each case: the model's options
FLASH = {
    "good": ("--erase-ms", "3000"),
    "fails": ("--erase-ms", "3000", "--fail", "erase"),
    "slow": ("--erase-ms", "5000"),
    "very slow": ("--erase-ms", "9000"),
    "never idle": ("--fail", "program"),
    "never idle after the longest erase": ("--erase-ms", "3000", "--fail", "program"),
}
DEFERRED = "commit (console) deferred, the flash is still busy"

MUTATIONS = {
    "release_while_busy": (
        "\tnvm_release_due = (nvm_flash_status() & NVM_SR_WIP) != 0;\n",
        "\tnvm_release_due = 0;\n",
        "slow, alarm up: the flash is busy at the reload"),
    "release_of_a_failed_program_at_once": (
        "\t\tnvm_release();\n\t\tnvm_commits_failed++;\n",
        "\t\tif (vd == VD_ERASE)\n\t\t\tnvm_release();\n\t\telse\n"
        "\t\t\tmilan_write(MILAN_PP_NVM_STAT, NVM_STROBE_RELEASE);\n\t\tnvm_commits_failed++;\n",
        "never idle after the longest erase, alarm up: the hold ended off its limit"),
    "release_never_sent": (
        "\tif (nvm_release_due)\n\t\tnvm_release();\n",
        "",
        "slow, alarm up: the hold ran to its limit"),
    "commit_over_a_due_release": (
        "\tif (nvm_release_due) {\n\t\tprintf(",
        "\tif (0) {\n\t\tprintf(",
        "a console commit: the flash is busy at the reload"),
}


def reload_of(bench: nvm.Bench, args: tuple[str, ...], after_ms: int) -> tuple[str, list[int]]:
    """One run up to the reload, the REBOOT after_ms after the last option: its transcript, then drain, hold, busy,
    unsaved and how late the REBOOT came."""
    out, _, _ = nvm.run(bench, *args, "--reboot-ms", str(after_ms))
    found = RELOAD.search(out)
    if not found:
        raise SystemExit(f"the run ended before the reload: {' '.join(args)}")
    came, *rest = (int(x) for x in found.groups())
    return out, [*rest, came - after_ms]


def judge(name: str, runs: list[list[int]]) -> list[str]:
    """The rule over one case's runs; one finding per broken term."""
    never = name.startswith("never idle")
    terms = (
        ("the flash is busy at the reload", [r for r in runs if r[2] and not never]),
        ("the hold ran to its limit", [r for r in runs if r[1] >= LIMIT_MS and not never]),
        ("the hold ended off its limit", [r for r in runs if never and r[1] != LIMIT_MS]),
        ("the hold is shorter than 3,500 ms", [r for r in runs if r[1] < HOLD_MS]),
        ("the REBOOT did not come when the case asked", [r for r in runs if r[4]]),
        ("a change is not saved at the reload", [r for r in runs if r[3] and name.startswith("good")]),
    )
    return [f"{name}: {what} in {len(bad)} of {len(runs)} runs, first {bad[0]}" for what, bad in terms if bad]


def grade(bench: nvm.Bench) -> list[str]:
    """Every case at every distance on one bench."""
    findings = []
    longest = {}
    with ThreadPoolExecutor(bench.jobs) as pool:
        for flash, options in FLASH.items():
            last = LAST_VERY_SLOW_MS if flash == "very slow" else LAST_MS
            for alarm in ((), ("--alarm",)):
                name = f"{flash}, alarm {'up' if alarm else 'down'}"
                args = (*options, "--boot", *alarm, "--dirty")
                runs = [r for _, r in pool.map(lambda d: reload_of(bench, args, d), range(0, last + 1, STEP_MS))]
                findings += judge(name, runs)
                longest[name] = max(r[1] for r in runs)
    out, got = reload_of(bench, (*FLASH["very slow"], "--boot", "--alarm", "--dirty", "--idle-ms", "5000",
                                 "--uart", "milan_nvm commit"), 0)
    findings += judge("a console commit", [got])
    if DEFERRED not in out:
        findings.append("a console commit: it was not deferred while the flash was busy")
    print(f"reboot-hold {bench.cfg.stem}: longest hold "
          + ", ".join(f"{name} {ms} ms" for name, ms in longest.items()))
    return [f"reboot hold, {x}" for x in findings]


def self_test(bench: nvm.Bench, work: Path, source: str) -> list[str]:
    """Each planted RELEASE defect must be caught by its own finding."""
    findings = []
    for label, (old, new, words) in MUTATIONS.items():
        if source.count(old) != 1:
            findings.append(f"reboot-hold self-test: the {label} plant no longer matches the firmware")
            continue
        got = grade(nvm.replant(bench, work / label, source.replace(old, new)))
        named = [x for x in got if words in x]
        if named:
            print(f"  reboot-hold self-test OK: {label:<26} caught by {len(got)} finding(s); named: {named[0]}")
        else:
            findings.append(f"reboot-hold self-test: the {label} defect was NOT caught by {words!r}; findings: {got}")
    return findings
