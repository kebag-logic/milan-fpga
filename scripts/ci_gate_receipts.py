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
from ci_gate_workflows import (CARRIERS, DOWNLOAD_FAILURES, INFRASTRUCTURE_STEPS, ROOT, TEMPLATES, builder_command,
                               case_inventory, load_template, worker_id, worker_legs)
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
    """Actual step outcomes, the existing scope step's recorded output, and the dependency steps that wrote their
    download-failure marker (INFRASTRUCTURE_STEPS)."""

    steps: dict
    scope: str
    downloads: frozenset[str] = frozenset()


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
        if isinstance(result, dict) and result.get("outcome") == "failure" and step_id in context.downloads:
            failed.append(step_name)
    return {"schema": SCHEMA, "workflow": name, "leg": leg, "head": identity[0], "tree": identity[1],
            "template_sha256": digest, "inventory": [case["id"] for case in cases],
            "scope": context.scope, "infrastructure": failed, "results": rows}


def well_formed(name: str, cases: list[dict], identity: tuple[str, str], digest: str, document: dict) -> None:
    """One receipt's structure and binding: this workflow, head, tree, template and inventory, and exactly its
    leg's gates in order, whatever their outcomes."""
    expected = {"schema", "workflow", "leg", "head", "tree", "template_sha256", "inventory", "scope",
                "infrastructure", "results"}
    if (not isinstance(document, dict) or set(document) != expected or type(document["schema"]) is not int
            or document["schema"] != SCHEMA):
        raise ValueError("gate receipt schema differs")
    if type(document["leg"]) is not int:
        raise ValueError("gate leg must be an integer")
    for field, value in (("workflow", name), ("head", identity[0]), ("tree", identity[1]),
                         ("template_sha256", digest), ("inventory", [case["id"] for case in cases])):
        if document[field] != value:
            raise ValueError("gate receipt " + field + " differs from its source")
    declared = list(INFRASTRUCTURE_STEPS.get(name, {}).values())
    steps = document["infrastructure"]
    if not isinstance(steps, list) or steps != [step for step in declared if step in steps]:
        raise ValueError("gate receipt names an undeclared dependency step")
    if not isinstance(document["scope"], str):
        raise ValueError("scope must be the recorded string output")
    selected = [case for case in cases if case["leg"] == document["leg"]]
    rows = document["results"]
    if not isinstance(rows, list) or len(rows) != len(selected):
        raise ValueError("gate leg has missing or extra execution")
    for case, row in zip(selected, rows):
        if not isinstance(row, dict) or set(row) != {"case", "name", "outcome", "conclusion"}:
            raise ValueError("gate result schema differs")
        if row["case"] != case["id"] or row["name"] != case["name"]:
            raise ValueError("gate execution differs from its original inventory")


def admitted(name: str, source: dict, identity: tuple[str, str], digest: str, receipts: list[dict],
             needs: dict) -> None:
    """The evidence is complete in form before anything is classified: exactly the workflow's worker jobs, every
    receipt well formed and bound to this head, and no worker with more than one receipt (#1055)."""
    legs = worker_legs(name, source)
    if set(needs) != {worker_id(name, leg) for leg in legs}:
        raise ValueError("aggregate has a missing or extra dependent job")
    cases = case_inventory(name, source)
    for document in receipts:
        well_formed(name, cases, identity, digest, document)
    held = [document["leg"] for document in receipts]
    if len(held) != len(set(held)) or not set(held) <= set(legs):
        raise ValueError("missing, duplicate or extra gate leg")


def infrastructure(name: str, receipts: list[dict], needs: dict) -> None:
    """Report INFRASTRUCTURE when every failed worker's own receipt says a dependency download failed first.

    The receipts are already admitted. The failed worker's receipt must name a dependency step whose download
    failed, and show that no gate there produced an outcome: a gate that ran and failed is a failure whatever
    else failed, and so is any failed worker without such a receipt. Otherwise this returns, and the ordinary
    checks refuse the union as before (#1055)."""
    named = {}
    for document in receipts:
        if (document["infrastructure"] and document["scope"] == "true"
                and all((row["outcome"], row["conclusion"]) == ("skipped", "skipped")
                        for row in document["results"])):
            named[worker_id(name, document["leg"])] = document["infrastructure"]
    failed = sorted(job for job, value in needs.items()
                    if not isinstance(value, dict) or value.get("result") != "success")
    if failed and all(job in named and isinstance(needs[job], dict) and needs[job].get("result") == "failure"
                      for job in failed):
        raise Infrastructure("INFRASTRUCTURE: " + "; ".join(job + ": " + ", ".join(named[job]) + " failed"
                                                             for job in failed)
                             + ". A dependency could not be downloaded, so no gate on "
                             + ("that worker" if len(failed) == 1 else "those workers")
                             + " ran: the result is UNKNOWN, neither a pass nor a failure. Re-run the failed jobs,"
                             + " and any run of this head that `Cancel late CI failures` stopped.")


def verify(name: str, source: dict, identity: tuple[str, str], digest: str,
           collected: Collected, needs: dict) -> list[str]:
    """Require each source gate once and every dependent job successful, with exact source binding.

    Where the builder command is divided, its executed legs must also form the
    builder union, and a skipped division may leave no builder receipt. The
    LiteX simulation legs are held to their own union the same way (#737).
    """
    receipts, builder, litex = collected.receipts, collected.builder, collected.litex
    admitted(name, source, identity, digest, receipts, needs)
    infrastructure(name, receipts, needs)
    legs = worker_legs(name, source)
    for job in sorted(needs):
        if not isinstance(needs[job], dict) or needs[job].get("result") != "success":
            raise ValueError(job + ": dependent job failed, cancelled or skipped")
    if len(receipts) != len(legs):
        raise ValueError("missing, duplicate or extra gate leg")
    cases = case_inventory(name, source)
    inventory = [case["id"] for case in cases]
    seen = []
    scopes = set()
    divided = []
    simulated = []
    for document in receipts:
        if document["infrastructure"] != []:
            raise ValueError("a successful worker's receipt names a failed dependency step")
        scope = document["scope"]
        scopes.add(scope)
        for case, row in zip([case for case in cases if case["leg"] == document["leg"]], document["results"]):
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
            markers = Path(os.environ["RUNNER_TEMP"]) / DOWNLOAD_FAILURES if os.environ.get("RUNNER_TEMP") else None
            downloads = frozenset(step for step in INFRASTRUCTURE_STEPS.get(args.workflow, {})
                                  if markers is not None and (markers / step).is_file())
            value = record(args.workflow, args.leg, source, identity, digest, StepContext(
                actual, os.environ.get("CI_GATE_SCOPE", ""), downloads))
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
