#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Plant omissions against fresh driver inventories and actual union code."""

from collections.abc import Callable
import copy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
from unittest import mock

from ci_case_receipts import canonical, partition, seal_log
from ci_suite_pieces import PIECE_SECONDS, expand_suites, inventory, piece_identity, union
from suite_shards import CI_BUDGET_SECONDS, ROOT, SUITE_SECONDS, WORKER_OVERHEAD_SECONDS, balance, sweep_suites
from ci_gate_workflows import generate, load_template
from ci_suite_workflows import PREFLIGHT_ARTIFACT, PREFLIGHT_JOB, inventory_dependencies


def write_leg(root: Path, suite: str, leg: int, names: list[str], shard: str | None) -> Path:
    """A fixture carries actual output files, so the production digest reader runs."""
    piece = f"{suite}__{leg}"
    path = root / "cases" / (piece + ".json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.with_suffix(".logs").mkdir()
    output = "1 checks: 1 PASS, 0 FAIL\n"
    results = []
    for name in partition(names, shard):
        results.append({"case": name, "outcome": "pass", "returncode": 0,
                        "output_sha256": hashlib.sha256(output.encode()).hexdigest()})
        path.with_suffix(".logs").joinpath(hashlib.sha256(name.encode()).hexdigest() + ".log").write_text(output)
    value = {"schema": 1, "suite": suite, "head": "a" * 40, "tree": "b" * 40,
             "inventory": names, "shard": shard, "results": results}
    path.write_bytes(canonical(value))
    # as a real leg's: more than one tally, and no two legs' logs alike
    log = root / (piece + ".log")
    log.write_text(f"leg {leg}\n" + output * (len(results) + 1))
    seal_log(path, log)
    return path


def log_controls(suite: str, roots: list[Path], paths: list[Path], refused: Callable[..., None]) -> None:
    """With every receipt whole, a log that is not the one its leg wrote is refused, though each still has a tally."""
    logs = [root / f"{suite}__{leg}.log" for leg, root in enumerate(roots)]
    whole = [log.read_bytes() for log in logs]
    for leg, other in ((0, 1), (len(logs) - 1, 0)):   # the last leg too: a check of the first alone is seen
        lines = whole[leg].splitlines(keepends=True)
        for label, data in (("log cut after its first tally", b"".join(lines[:2])),
                            ("log with a part repeated", whole[leg] + lines[-1]), ("log of another leg", whole[other]),
                            ("log with other figures in its last line",
                             b"".join(lines[:-1]) + lines[-1].replace(b"1", b"9"))):
            logs[leg].write_bytes(data)
            refused(f"{label}, leg {leg}", roots, f"the log of {suite}__{leg} is not the one")
        logs[leg].write_bytes(whole[leg])
    logs[0].write_bytes(whole[1])
    logs[1].write_bytes(whole[0])
    refused("logs of two legs exchanged", roots, " is not the one")
    for log, data in zip(logs, whole):
        log.write_bytes(data)
    sealed = paths[0].read_bytes()
    value = json.loads(sealed)
    del value["log"]
    paths[0].write_bytes(canonical(value))
    refused("receipt that names no log", roots, f"the receipt of {suite}__0 names no log")
    paths[0].write_bytes(sealed)
    try:
        seal_log(paths[0], logs[0])
    except ValueError:
        print(suite + ": refused receipt sealed twice")
    else:
        raise AssertionError("sealed a receipt twice")


def read_once(suite: str, roots: list[Path], output: Path) -> None:
    """A log that changes after it has been read does not change what is counted: the joined log is still whole."""
    log = roots[0] / f"{suite}__0.log"
    whole, read = log.read_bytes(), Path.read_bytes

    def then_cut(path: Path) -> bytes:
        """The file's bytes; the log keeps only its first line after its first read."""
        data = read(path)
        if path == log:
            log.write_bytes(data.splitlines(keepends=True)[0])
        return data

    with mock.patch.object(Path, "read_bytes", then_cut):
        union(suite, roots, output, "a" * 40, "b" * 40)
    assert log.read_bytes() != whole, "the control did not cut the log"
    log.write_bytes(whole)
    assert (output / (suite + ".log")).read_bytes().startswith(whole), "the joined log is not the one compared"
    print(suite + ": a log cut after it was read is joined whole")


def schedule_controls(suite: str, root: Path, names: list[str], refused: Callable[..., None]) -> None:
    """Every case proven once and every scheduled log whole, by receipts that are not the schedule's legs."""
    total = len(PIECE_SECONDS[suite])
    words = f"the receipts are not one for each of the {total} scheduled legs"
    if len(names) > total:   # as many legs as cases cannot be divided once more: partition() refuses it
        more = [root / f"more-{leg}" for leg in range(total + 1)]
        for leg, directory in enumerate(more):
            write_leg(directory, suite, leg, names, f"{leg}/{total + 1}")
        (more[-1] / f"{suite}__{total}.log").unlink()
        refused("one more receipt than legs, without its log", more, words)
    whole = [root / f"undivided-{leg}" for leg in range(total)]
    for leg, directory in enumerate(whole):
        path = write_leg(directory, suite, leg, names, None)
        if leg:
            path.unlink()
    refused("one undivided receipt beside the legs' logs", whole, words)


def suite_controls(suite: str, root: Path) -> None:
    """All omissions must fail against this tree's own driver-derived cases."""
    names = inventory(suite)
    roots = [root / f"worker-{leg}" for leg in range(len(PIECE_SECONDS[suite]))]
    paths = [write_leg(directory, suite, leg, names, f"{leg}/{len(roots)}") for leg, directory in enumerate(roots)]
    union(suite, roots, root / "positive", "a" * 40, "b" * 40)
    originals = [path.read_bytes() for path in paths]
    dropped = names[-1]
    for path in paths:
        value = json.loads(path.read_text())
        value["inventory"].remove(dropped)
        value["results"] = [row for row in value["results"] if row["case"] != dropped]
        path.write_bytes(canonical(value))
    def refused(label: str, sources: list[Path], words: str = "") -> None:
        """Every negative arm reaches the same public verifier as hosted jobs, and is refused in `words`."""
        try:
            union(suite, sources, root / "negative", "a" * 40, "b" * 40)
        except (ValueError, OSError, KeyError) as why:
            assert words in str(why), (label, str(why))
            print(suite + ": refused " + label)
        else:
            raise AssertionError("accepted " + label)
    refused("case dropped from all legs and every claimed inventory", roots)
    for path, data in zip(paths, originals):
        path.write_bytes(data)
    refused("missing leg", roots[:-1])
    refused("duplicate leg", roots + roots[:1])
    value = json.loads(paths[0].read_text())
    for field in ("head", "tree"):
        changed = copy.deepcopy(value)
        changed[field] = "c" * 40
        paths[0].write_bytes(canonical(changed))
        refused("changed " + field, roots)
    paths[0].write_bytes(originals[0])
    log_controls(suite, roots, paths, refused)
    read_once(suite, roots, root / "once")
    schedule_controls(suite, root, names, refused)
    log = roots[0] / (f"{suite}__0.log")
    unsealed = {key: field for key, field in value.items() if key != "log"}
    for label, text in (("masked failing log", "1 checks: 0 PASS, 1 FAIL\n"), ("empty log of one leg", ""),
                        ("log of one leg without a tally", "every case ran\n")):
        log.write_text(text)
        paths[0].write_bytes(canonical(unsealed))
        seal_log(paths[0], log)   # the leg itself wrote this log, so only the tally reader can refuse it
        refused(label, roots, f"the log of {suite}__0 fails")
    log.unlink()
    refused("missing executed log", roots)


def preflight_controls(workflow: dict) -> None:
    """The workers skip the self-tests only because one job runs them for the head, and
    verilator-suites is red unless that job succeeded and recorded this run's SHA."""
    jobs = workflow["jobs"]
    shards, preflight, aggregate = jobs["verilator-shards"], jobs[PREFLIGHT_JOB], jobs["verilator-suites"]
    assert preflight["needs"] == shards["needs"] and preflight["if"] == shards["if"], preflight
    runs = [step["run"] for step in preflight["steps"] if "scripts/run_all_suites.sh" in step.get("run", "")]
    assert len(runs) == 1 and "--preflight-only" in runs[0] and "--shard" not in runs[0], runs
    worker = [step["run"] for step in shards["steps"] if step.get("name") == "Run this exhaustive suite shard"]
    assert len(worker) == 1 and "--ci-pieces --no-preflight --shard" in worker[0], worker
    assert PREFLIGHT_JOB in aggregate["needs"], aggregate["needs"]
    [check] = [step for step in aggregate["steps"] if PREFLIGHT_JOB in json.dumps(step.get("env", {}))]
    assert check["if"] == "${{ always() }}" and "continue-on-error" not in check, check
    assert PREFLIGHT_JOB in jobs["ci-cancel-tail"]["needs"], "a failed preflight cancels no other workflow"
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True,
                          check=True).stdout.strip()
    other = "0" * 40 if head != "0" * 40 else "1" * 40
    with tempfile.TemporaryDirectory(prefix="preflight-binding-") as directory:
        temp = Path(directory)
        for label, result, recorded, expect in (
                ("passed for this SHA", "success", head, 0), ("failed", "failure", head, 1),
                ("cancelled", "cancelled", head, 1), ("skipped", "skipped", head, 1),
                ("passed for another SHA", "success", other, 1), ("left no record", "success", None, 1)):
            root = temp / label.replace(" ", "-")
            (root / PREFLIGHT_ARTIFACT).mkdir(parents=True)
            if recorded is not None:
                (root / PREFLIGHT_ARTIFACT / "TARGET_SHA").write_text(recorded + "\n")
            env = dict(os.environ, RUNNER_TEMP=str(root), GITHUB_SHA=head, GATE_SHA=head,
                       PREFLIGHT_RESULT=result)
            ran = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", check["run"]],
                                 cwd=ROOT, env=env, capture_output=True, text=True)
            assert (ran.returncode == 0) == (expect == 0), (label, ran.returncode, ran.stdout, ran.stderr)
            print(f"preflight binding control: a preflight that {label}: "
                  + ("verilator-suites passes" if expect == 0 else "verilator-suites fails"))


def main() -> int:
    """Cover complete ownership, source inventories and each fail-closed union."""
    physical = sweep_suites(ROOT / "tb/verilator")
    workflow = generate("rtl", load_template(ROOT, "rtl"))
    for job_id in ["verilator-suites", *("union-" + suite for suite in PIECE_SECONDS)]:
        steps = workflow["jobs"][job_id]["steps"]
        expected = inventory_dependencies()
        matches = [index for index, step in enumerate(steps) if step.get("name") == expected["name"]]
        assert len(matches) == 1
        assert steps[matches[0]]["run"] == expected["run"]
        readers = [index for index, step in enumerate(steps)
                   if any(name in step.get("run", "") for name in ("ci_suite_pieces.py", "ci_suite_collect.py"))]
        assert readers and matches[0] < min(readers)
    preflight_controls(workflow)
    pieces = expand_suites(physical)
    assert set(SUITE_SECONDS) == set(pieces)
    assert "milan_dp_gptp" not in pieces
    owners, load = balance(pieces, len(WORKER_OVERHEAD_SECONDS))
    assert owners["tsn_fuzz"] == 1 and owners["chmap_capture"] == 3
    assert max(load[:-1]) <= CI_BUDGET_SECONDS and load[-1] <= 2160, load
    assert [name for name in pieces if owners[name] == len(load) - 1] == ["milan_dp_mclk__0"]
    legs = len(PIECE_SECONDS["milan_dp"])
    for bad in ("milan_dp", "milan_dp__04", f"milan_dp__{legs}", "other__0", "milan_dp__-1"):
        try:
            piece_identity(bad)
        except ValueError:
            pass
        else:
            raise AssertionError("accepted " + bad)
    with tempfile.TemporaryDirectory(prefix="suite-piece-controls-") as directory:
        for suite in PIECE_SECONDS:
            suite_controls(suite, Path(directory) / suite)
    print(f"suite pieces: {len(physical)} parents, {len(pieces)} scheduled units, all controls PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
