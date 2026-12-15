#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Record actual step outcomes and refuse an incomplete parallel gate union."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import sys

from ci_case_receipts import source_identity
from ci_gate_workflows import (CARRIERS, INFRASTRUCTURE_STEPS, ROOT, TEMPLATES, builder_command, case_inventory,
                               load_template, worker_id, worker_legs)
from ci_manifest import canonical, read, unique_object

SCOPE_CONDITION = "${{ steps.scope.outputs.rtl == 'true' }}"
SHA = re.compile(r"[0-9a-f]{40}\Z")
SCHEMA = 2
#: scripts/run_litex_sims.sh and scripts/run_all_suites.sh: result UNKNOWN, neither a pass nor a failure.
INFRASTRUCTURE_EXIT = 92


class Infrastructure(ValueError):
    """Every failed worker failed downloading a dependency before any gate ran: no verdict, not a failure."""


@dataclass(frozen=True)
class Collected:
    """Downloaded worker receipts, with the builder and LiteX leg receipts where those commands are divided."""

    receipts: list[dict]
    builder: list[dict] | None = None
    litex: list[dict] | None = None


@dataclass(frozen=True)
class StepContext:
    """Actual step outcomes and the existing scope step's recorded output."""

    steps: dict
    scope: str


def record(name: str, leg: int, source: dict, identity: tuple[str, str], digest: str,
           context: StepContext) -> dict:
    """Transport reported outcomes without substituting success for missing execution."""
    cases = case_inventory(name, source)
    if leg not in worker_legs(name, source):
        raise ValueError("unknown gate worker")
    rows = []
    for case in cases:
        if case["leg"] != leg:
            continue
        result = context.steps.get(case["id"], {})
        if not isinstance(result, dict):
            result = {}
        rows.append({"case": case["id"], "name": case["name"],
                     "outcome": result.get("outcome"), "conclusion": result.get("conclusion")})
    failed = []
    for step_id, step_name in INFRASTRUCTURE_STEPS.get(name, {}).items():
        result = context.steps.get(step_id, {})
        if isinstance(result, dict) and result.get("outcome") == "failure":
            failed.append(step_name)
    return {"schema": SCHEMA, "workflow": name, "leg": leg, "head": identity[0], "tree": identity[1],
            "template_sha256": digest, "inventory": [case["id"] for case in cases],
            "scope": context.scope, "infrastructure": failed, "results": rows}


def infrastructure(name: str, receipts: list[dict], needs: dict) -> None:
    """Report INFRASTRUCTURE when every failed worker's own receipt says a dependency download failed first.

    The receipt must be well formed for its job and must show that no gate there produced an outcome: a gate
    that ran and failed is a failure whatever else failed, and so is any failed worker without such a receipt.
    Otherwise this returns, and the ordinary checks below refuse the union as before (#1055)."""
    declared = list(INFRASTRUCTURE_STEPS.get(name, {}).values())
    named = {}
    for document in receipts:
        steps = document.get("infrastructure") if isinstance(document, dict) else None
        if not steps:
            continue
        if (not isinstance(steps, list) or any(step not in declared for step in steps)
                or steps != [step for step in declared if step in steps]):
            raise ValueError("gate receipt names an undeclared dependency step")
        rows = document.get("results")
        if not isinstance(rows, list) or any(
                not isinstance(row, dict) or (row.get("outcome"), row.get("conclusion")) != ("skipped", "skipped")
                for row in rows):
            continue
        if type(document.get("leg")) is int and document.get("scope") == "true":
            named.setdefault(worker_id(name, document["leg"]), steps)
    failed = sorted(job for job, value in needs.items()
                    if not isinstance(value, dict) or value.get("result") != "success")
    if failed and all(job in named and needs[job].get("result") == "failure" for job in failed):
        raise Infrastructure("INFRASTRUCTURE: " + "; ".join(job + ": " + ", ".join(named[job]) + " failed"
                                                             for job in failed)
                             + ". A dependency could not be downloaded, so no gate on "
                             + ("that worker" if len(failed) == 1 else "those workers")
                             + " ran: the result is UNKNOWN, neither a pass nor a failure. Re-run the job.")


def verify(name: str, source: dict, identity: tuple[str, str], digest: str,
           collected: Collected, needs: dict) -> list[str]:
    """Require each source gate once and every dependent job successful, with exact source binding.

    Where the builder command is divided, its executed legs must also form the
    builder union, and a skipped division may leave no builder receipt. The
    LiteX simulation legs are held to their own union the same way (#737).
    """
    receipts, builder, litex = collected.receipts, collected.builder, collected.litex
    infrastructure(name, receipts, needs)
    legs = worker_legs(name, source)
    expected_jobs = {worker_id(name, leg) for leg in legs}
    if set(needs) != expected_jobs:
        raise ValueError("aggregate has a missing or extra dependent job")
    for job in expected_jobs:
        if not isinstance(needs[job], dict) or needs[job].get("result") != "success":
            raise ValueError(job + ": dependent job failed, cancelled or skipped")
    if len(receipts) != len(legs) or {row.get("leg") for row in receipts} != set(legs):
        raise ValueError("missing, duplicate or extra gate leg")
    cases = case_inventory(name, source)
    inventory = [case["id"] for case in cases]
    seen = []
    scopes = set()
    divided = []
    simulated = []
    for document in receipts:
        expected = {"schema", "workflow", "leg", "head", "tree", "template_sha256", "inventory", "scope",
                    "infrastructure", "results"}
        if set(document) != expected or type(document["schema"]) is not int or document["schema"] != SCHEMA:
            raise ValueError("gate receipt schema differs")
        if document["infrastructure"] != []:
            raise ValueError("a successful worker's receipt names a failed dependency step")
        if type(document["leg"]) is not int:
            raise ValueError("gate leg must be an integer")
        for field, value in (("workflow", name), ("head", identity[0]), ("tree", identity[1]),
                             ("template_sha256", digest), ("inventory", inventory)):
            if document[field] != value:
                raise ValueError("gate receipt " + field + " differs from its source")
        selected = [case for case in cases if case["leg"] == document["leg"]]
        rows = document["results"]
        if not isinstance(rows, list) or len(rows) != len(selected):
            raise ValueError("gate leg has missing or extra execution")
        scope = document["scope"]
        if not isinstance(scope, str):
            raise ValueError("scope must be the recorded string output")
        scopes.add(scope)
        for case, row in zip(selected, rows):
            if set(row) != {"case", "name", "outcome", "conclusion"}:
                raise ValueError("gate result schema differs")
            if row["case"] != case["id"] or row["name"] != case["name"]:
                raise ValueError("gate execution differs from its original inventory")
            result = (row["outcome"], row["conclusion"])
            if result != ("success", "success"):
                legitimate_skip = (name == "elaborate" and case["condition"] == SCOPE_CONDITION
                                   and scope == "false" and result == ("skipped", "skipped"))
                if not legitimate_skip:
                    raise ValueError(case["name"] + ": missing, failed, cancelled or unjustifiably skipped")
            elif name == "elaborate" and scope != "true":
                raise ValueError("executed elaboration has inconsistent scope evidence")
            seen.append(case["id"])
            if "builder" in case:
                divided.append(result == ("success", "success"))
            if "litex" in case:
                simulated.append(result == ("success", "success"))
    if len(scopes) != 1 or sorted(seen) != sorted(inventory) or len(set(seen)) != len(seen):
        raise ValueError("gate union or scope evidence is inconsistent")
    if any(divided):
        from ci_builder_legs import requirements, union
        union(builder or [], identity[0], identity[1], requirements(builder_command(name, source)))
    elif builder:
        raise ValueError("builder leg receipts without an executed builder division")
    if any(simulated):
        from ci_litex_legs import union as litex_union
        litex_union(litex or [], identity[0], identity[1])
    elif litex:
        raise ValueError("LiteX leg receipts without an executed LiteX division")
    return seen


def main() -> int:
    """Write worker evidence or verify the downloaded exact-head union."""
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    write = commands.add_parser("record")
    write.add_argument("--workflow", choices=CARRIERS, required=True)
    write.add_argument("--leg", type=int, required=True)
    write.add_argument("--output", type=Path, required=True)
    check = commands.add_parser("verify")
    check.add_argument("--workflow", choices=CARRIERS, required=True)
    check.add_argument("--root", type=Path, required=True)
    check.add_argument("--head", required=True)
    check.add_argument("--output", type=Path)
    args = parser.parse_args()
    try:
        identity = source_identity(ROOT)
        head = os.environ.get("GITHUB_SHA", "") if args.command == "record" else args.head
        if not SHA.fullmatch(head) or identity[0] != head:
            raise ValueError("checkout HEAD differs from the exact run SHA")
        source = load_template(ROOT, args.workflow)
        digest = hashlib.sha256(ROOT.joinpath(TEMPLATES[args.workflow]).read_bytes()).hexdigest()
        if args.command == "record":
            actual = json.loads(os.environ["CI_GATE_STEPS"], object_pairs_hook=unique_object)
            value = record(args.workflow, args.leg, source, identity, digest, StepContext(
                actual, os.environ.get("CI_GATE_SCOPE", "")))
            args.output.parent.mkdir(parents=True, exist_ok=True)
            with args.output.open("xb") as stream:
                stream.write(canonical(value) + b"\n")
        else:
            receipts = [read(path) for path in sorted(args.root.rglob("receipt.json"))]
            builder = [read(path) for path in sorted(args.root.rglob("builder-leg-*.json"))]
            litex = [read(path) for path in sorted(args.root.rglob("litex-leg-*.json"))]
            needs = json.loads(os.environ["CI_GATE_NEEDS"], object_pairs_hook=unique_object)
            names = verify(args.workflow, source, identity, digest, Collected(receipts, builder, litex), needs)
            if args.output:
                observed = sorted([row for receipt in receipts for row in receipt["results"]],
                                  key=lambda row: row["case"])
                unions = {}
                if builder:
                    from ci_builder_legs import requirements, union
                    unions["builder"] = union(builder, *identity, requirements(builder_command(args.workflow, source)))
                if litex:
                    from ci_litex_legs import union as litex_union
                    unions["litex"] = litex_union(litex, *identity)
                if unions:
                    observed = {"steps": observed, **unions}
                value = {"suite": "gate/" + args.workflow, "head": identity[0], "tree": identity[1],
                         "inventory": [case["id"] for case in case_inventory(args.workflow, source)],
                         "legs": [{"shard": str(receipt["leg"]) + "/" + str(len(worker_legs(args.workflow, source))),
                                   "cases": [row["case"] for row in receipt["results"]]} for receipt in receipts],
                         "union": "pass", "verdicts_sha256": hashlib.sha256(canonical(observed)).hexdigest()}
                args.output.parent.mkdir(parents=True, exist_ok=True)
                args.output.write_bytes(canonical(value) + b"\n")
            print(f"{args.workflow}: {len(names)} source gates exactly once; all worker jobs successful")
    except Infrastructure as exc:
        print(f"gate evidence: {exc}", file=sys.stderr)
        return INFRASTRUCTURE_EXIT
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"gate evidence refused: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
