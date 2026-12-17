#!/usr/bin/env python3
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Derive CI installation requests from workflows and their installer inputs.

The generated inventory records requested pins, including explicitly unpinned
distribution and Python packages. The image source lock resolves those requests
to checksummed artifacts. An unknown installation command is a refusal, and so is
an installation left in a generated workflow, whose tools come from the image.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

import yaml

from ci_command_table import Audit, Refusal, Runtime
from ci_gate_workflows import TEMPLATES, derive as generated, load_template
from ci_image_workflows import REGISTRY_IMAGE, STEP_SHELL, locked_image
from ci_install_requests import constraint_path, shell_installs
from ci_syntax import workflow_environment


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = Path("ci/image/tool-inventory.json")


def digest(data: bytes) -> str:
    """Hash an input without depending on its checkout location."""
    return hashlib.sha256(data).hexdigest()


def job_images(body: dict) -> list[dict[str, object]]:
    """Record every job and service image, refusing moving or unresolved tags."""
    result = []
    images = [('container', body['container'])] if 'container' in body else []
    images.extend((f'service:{name}', value) for name, value in body.get('services', {}).items())
    for role, value in images:
        reference = value.get('image') if isinstance(value, dict) else value
        if not isinstance(reference, str) or not re.fullmatch(r'[^\s$]+@sha256:[0-9a-f]{64}', reference):
            raise Refusal(f'job {role} image requires an exact digest: {reference!r}')
        result.append({'tool': reference.split('@')[0], 'kind': 'image', 'pin': reference.split('@')[1],
                       'source': reference, 'role': role})
    return result


def documents(root: Path, workflow: Path) -> list[tuple[dict, bool]]:
    """The workflow's jobs, each with whether its installations are its tool requests.

    A generated workflow's requests are those of its derivation, before the CI tools image supplies them. Its
    committed jobs are read too, since they are what runs, and may install nothing more.
    """
    committed = yaml.safe_load(workflow.read_bytes())
    template = TEMPLATES.get(workflow.stem)
    if template is None or not (root / template).is_file():
        return [(committed, True)]
    return [(generated(workflow.stem, load_template(root, workflow.stem)), True), (committed, False)]


def workflow_digest(root: Path, raw: bytes) -> str:
    """The workflow's digest with the CI tools image's own digest left out: it is the output of this recipe."""
    lock = root / "ci/image/image.lock.json"
    if lock.is_file():
        raw = raw.replace(locked_image(root).encode(), REGISTRY_IMAGE.encode())
    return digest(raw)


def step_requests(audit: Audit, root: Path, relative: str, scopes: tuple[dict, dict, dict]) -> list[dict[str, object]]:
    """One step's tool requests: its commands walked in its own environment and directory, and its action."""
    doc, body, step = scopes
    run = step.get("run", "")
    env = {**doc.get("env", {}), **body.get("env", {}), **step.get("env", {})}
    shell = step.get('shell', body.get('defaults', {}).get('run', {}).get(
        'shell', doc.get('defaults', {}).get('run', {}).get('shell')))
    if shell not in (None, STEP_SHELL):
        raise Refusal(f'uncensused workflow shell {shell!r} at {relative}')
    workflow_environment(audit.census, env, relative)
    constraint = constraint_path(env, root)
    if constraint is not None:
        audit.inputs[constraint.relative_to(root).as_posix()] = digest(constraint.read_bytes())
    audit.requests = []
    audit.env = {k: Runtime(v) if isinstance(v, str) and '${{' in v else str(v) for k, v in env.items()}
    audit.exported_env = dict(audit.env)
    working = step.get('working-directory', body.get('defaults', {}).get('run', {}).get(
        'working-directory', doc.get('defaults', {}).get('run', {}).get('working-directory', '.')))
    if not isinstance(working, str) or '$' in working:
        raise Refusal(f'unresolved workflow working-directory at {relative}')
    audit.shell(run, relative, root / working, dialect='bash -e')  # The runner's default shell.
    rows = audit.requests
    if "sw/litex/patches/apply.sh" in run:
        for patch in sorted((root / "sw/litex/patches").glob("*.patch")):
            audit.inputs[patch.relative_to(root).as_posix()] = digest(patch.read_bytes())
    uses = step.get("uses", "")
    allowed_actions = ("actions/checkout@", "actions/cache@", "actions/upload-artifact@",
                       "actions/download-artifact@", "actions/setup-python@")
    if uses and not uses.startswith(allowed_actions):
        raise Refusal(f"unsupported action installation surface: {uses}")
    if uses.startswith("actions/"):
        rows.append({"tool": "node", "kind": "runner", "pin": None})
    if re.search(r"\bgh\s+(?:api|pr|issue|run|workflow)\b", run):
        rows.append({"tool": "gh", "kind": "runner", "pin": None})
    if uses.startswith("actions/setup-python@"):
        rows.append({"tool": "python", "kind": "action", "pin": step["with"]["python-version"]})
    return rows


def record_requests(records: dict[str, dict[str, object]], rows: list[dict[str, object]], where: dict) -> None:
    """Add each request with the job and step that makes it; provenance is the set of those steps."""
    for row in rows:
        installers = records.setdefault(json.dumps(row, sort_keys=True), {**row, "installed_by": []})["installed_by"]
        if where not in installers:
            installers.append(where)


def derive(root: Path) -> dict[str, object]:
    """Derive tool requests with every installing job and step as provenance."""
    records: dict[str, dict[str, object]] = {}
    inputs = {}
    audit = Audit(root, inputs)
    audit.install_reader = shell_installs
    workflows = sorted((root / ".github/workflows").glob("*.yml"))
    if not workflows:
        raise Refusal("no workflows found")
    for workflow in workflows:
        relative = workflow.relative_to(root).as_posix()
        inputs[relative] = workflow_digest(root, workflow.read_bytes())
        for doc, requesting in documents(root, workflow):
            for job, body in doc["jobs"].items():
                if 'uses' in body:
                    raise Refusal(f'unsupported reusable workflow at {relative}: job {job}')
                if requesting or body.get("container", locked_image(root)) != locked_image(root):
                    for row in job_images(body):
                        record_requests(records, [row], {"workflow": relative, "job": job, "step": row["role"],
                                                         "index": -1})
                for index, step in enumerate(body.get("steps", [])):
                    rows = step_requests(audit, root, relative, (doc, body, step))
                    name = step.get("name", step.get("uses") or str(index))
                    if requesting:
                        record_requests(records, rows, {"workflow": relative, "job": job, "step": name,
                                                        "index": index})
                    elif any(row["kind"] != "runner" for row in rows):
                        raise Refusal(f"{relative}: job {job} installs outside its derivation at {name!r}")
    audit.requests = []
    audit.env = {}
    audit.exported_env = {}
    for directory in ("tb/verilator",):
        for path in sorted((root / directory).rglob("*")):
            if path.is_file() and (path.name == "Makefile" or path.suffix == ".mk"):
                audit.script(path.relative_to(root).as_posix(), "suite recipe population", root)
    return {"schema": 2, "inputs": dict(sorted(inputs.items())),
            "residue": sorted(audit.residue),
            "tools": [records[key] for key in sorted(records)]}


def serialized(value: object) -> str:
    """Use one canonical, reviewable generated representation."""
    return json.dumps(value, sort_keys=True, indent=2) + "\n"


def main() -> int:
    """Generate or compare the installation inventory, failing on drift."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--write", action="store_true")
    modes.add_argument("--check", action="store_true")
    args = parser.parse_args()
    try:
        content = serialized(derive(args.root))
        target = args.root / OUTPUT
        if args.write:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content)
        elif not target.is_file() or target.read_text() != content:
            raise Refusal("tool inventory differs from workflow installation requests")
    except (OSError, ValueError, KeyError, yaml.YAMLError) as error:
        print(f"REFUSED: {error}", file=sys.stderr)
        return 2
    print("CI tool inventory matches workflow installation requests")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
