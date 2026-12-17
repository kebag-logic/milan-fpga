#!/usr/bin/env python3
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Read the tool requests of installation commands: package names, pins and checksums, never executed.

The tool inventory reads every workflow's requests through these readers, and the workflow generator reads the
requests it moves into the CI tools image. An unknown installation command is a refusal.
"""

from __future__ import annotations

from pathlib import Path
import re
import shlex


class Refusal(ValueError):
    """An input outside the reviewed language: named, and never skipped."""


def requirement_lines(path: Path) -> list[dict[str, object]]:
    """Read package requests and their supplied wheel checksums."""
    rows = []
    for line in path.read_text().replace("\\\n", " ").splitlines():
        words = shlex.split(line, comments=True)
        if not words:
            continue
        request = words[0]
        if request.startswith("git+https://"):
            source, pin = request.rsplit("@", 1)
            if not re.fullmatch(r"[0-9a-f]{40}", pin):
                raise Refusal(f"{path.name}: non-exact Git requirement")
            name = source.rsplit("/", 1)[1].removesuffix(".git")
            rows.append({"tool": name, "kind": "git", "pin": pin, "source": source[4:]})
        else:
            name, separator, pin = request.partition("==")
            if not separator or any(not w.startswith("--hash=sha256:") for w in words[1:]):
                raise Refusal(f"{path.name}: unsupported requirement {request}")
            rows.append({"tool": name.lower(), "kind": "pip", "pin": pin,
                         "sha256": sorted(w.split(":", 1)[1] for w in words[1:])})
    return rows


def canonical_name(name: str) -> str:
    """Compare package names as pip does: case-folded, with runs of `-`, `_` and `.` equal."""
    return re.sub(r"[-_.]+", "-", name).lower()


def constraint_path(env: dict[str, str], root: Path) -> Path | None:
    """The checkout file `PIP_CONSTRAINT` names, accepted only as `${{ github.workspace }}/<path>`."""
    value = env.get("PIP_CONSTRAINT")
    if value is None:
        return None
    match = re.fullmatch(r"\$\{\{ github\.workspace \}\}/((?:[\w-][\w.-]*/)*[\w-][\w.-]*)", value)
    if match is None or not (root / match[1]).is_file():
        raise Refusal(f"unmodelled PIP_CONSTRAINT value {value!r}")
    return root / match[1]


def constraints(path: Path | None) -> dict[str, dict[str, object]]:
    """Read a constraints file of exact `name @ URL#sha256=` lines; refuse every other form."""
    if path is None:
        return {}
    result = {}
    for line in path.read_text().splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        match = re.fullmatch(r"([A-Za-z0-9][\w.-]*) @ (https://files\.pythonhosted\.org/packages/"
                             r"[0-9a-f/]+/([^/#]+))#sha256=([0-9a-f]{64})", line)
        if match is None:
            raise Refusal(f"{path.name}: unsupported constraint {line}")
        name = canonical_name(match[1])
        if match[3].endswith(".whl"):
            parts = match[3].split("-")[:2]
        else:
            parts = match[3].removesuffix(".tar.gz").rsplit("-", 1)
        if len(parts) != 2 or canonical_name(parts[0]) != name or name in result:
            raise Refusal(f"{path.name}: unsupported constraint {line}")
        result[name] = {"pin": parts[1], "sha256": match[4]}
    return result


def constrained(row: dict[str, object], pins: dict[str, dict[str, object]]) -> dict[str, object]:
    """Apply a constraint as pip does: it fixes an unpinned request and must agree with a pinned one."""
    pin = pins.get(canonical_name(str(row["tool"])))
    if row["kind"] != "pip" or pin is None:
        return row
    if row["pin"] is None:
        return {**row, "pin": pin["pin"], "sha256": [pin["sha256"]]}
    if row["pin"] != pin["pin"] or ("sha256" in row and pin["sha256"] not in row["sha256"]):
        raise Refusal(f"pip request {row['tool']}=={row['pin']} conflicts with its constraint")
    return row


def package_words(words: list[str], root: Path) -> list[dict[str, object]]:
    """Enumerate pip requests, including every referenced requirements file."""
    result = []
    i = 0
    while i < len(words):
        word = words[i]
        if word in ("-r", "--requirement"):
            i += 1
            result.extend(requirement_lines(root / words[i]))
        elif word in ("--cache-dir", "--index-url"):
            i += 1
        elif word in ("--quiet", "-q", "--require-hashes", "--no-deps"):
            pass
        elif word.startswith("-"):
            raise Refusal(f"unsupported pip option {word}")
        else:
            name, _, pin = word.partition("==")
            if not re.fullmatch(r"[\w.-]+", name):
                raise Refusal(f"unsupported pip request {word}")
            result.append({"tool": name.lower(), "kind": "pip", "pin": pin or None})
        i += 1
    return result


def expand(word: str, variables: dict[str, str]) -> str:
    """Resolve only literal workflow and shell installation variables."""
    value = re.sub(r"\$\{(\w+)\}|\$(\w+)",
                   lambda match: variables.get(match[1] or match[2], match[0]), word)
    return value


def shell_installs(run: str, env: dict[str, str], root: Path) -> list[dict[str, object]]:
    """Parse the installation commands actually used by these workflows."""
    result = []
    variables = dict(env)
    lines = run.replace("\\\n", " ").splitlines()
    for line in lines:
        assignment = re.fullmatch(r"\s*(\w+)=(.*)", line)
        if assignment:
            words = shlex.split(assignment[2], comments=True)
            if len(words) == 1:
                variables[assignment[1]] = expand(words[0], variables)
        words = shlex.split(line, comments=True)
        if words and words[0] == "sudo":
            words = words[1:]
        if words[:2] == ["apt-get", "-o"] and len(words) > 3 and words[3] == "install":
            # A download cache directory changes where archives are kept, never what installs.
            if not re.fullmatch(r"Dir::Cache::archives=\$\{RUNNER_TEMP\}/[\w-]+", words[2]):
                raise Refusal(f"unsupported apt option {words[2]}")
            words = ["apt-get", *words[3:]]
        if words[:2] == ["apt-get", "install"]:
            for word in words[2:]:
                if word in ("-y", "--no-install-recommends"):
                    continue
                name, _, pin = word.partition("=")
                if not re.fullmatch(r"[a-z0-9][a-z0-9+.-]*", name):
                    raise Refusal(f"unsupported apt request {word}")
                result.append({"tool": name, "kind": "apt", "pin": pin or None})
        elif words[:3] == ["python3", "-m", "venv"]:
            # The environment holds the interpreter's own bundled pip; it fetches and requests nothing.
            if len(words) != 4 or words[3].startswith("-"):
                raise Refusal(f"unsupported venv form {line.strip()}")
        elif words[:4] == ["python3", "-m", "pip", "install"]:
            pins = constraints(constraint_path(env, root))
            result.extend(constrained(row, pins) for row in package_words(words[4:], root))
        elif words[:2] == ["git", "clone"]:
            urls = [word for word in words if word.startswith("https://")]
            if len(urls) != 1:
                raise Refusal("clone needs exactly one public HTTPS source")
            url = urls[0]
            name = url.rsplit("/", 1)[1].removesuffix(".git")
            if "--branch" in words:
                pin = expand(words[words.index("--branch") + 1], variables)
            elif name == "tsn-gen":
                pin = variables.get("TSN_GEN_REV", "")
            else:
                raise Refusal(f"unrecognized clone pin for {name}")
            if not pin or "$" in pin:
                raise Refusal(f"unresolved clone pin for {name}")
            result.append({"tool": name, "kind": "git", "pin": pin, "source": url})
        elif words and words[0] in ("curl", "wget"):
            resolved = [expand(word, variables) for word in words]
            urls = [word for word in resolved if word.startswith("https://")]
            if len(urls) != 1 or "$" in urls[0]:
                raise Refusal("download needs one resolved public HTTPS source")
            url = urls[0]
            match = re.search(r"/([^/]+)/releases/download/([^/]+)/", url)
            if not match:
                raise Refusal(f"unrecognized release download {url}")
            result.append({"tool": match[1], "kind": "archive", "pin": match[2],
                           "source": url, "sha256": variables.get("sha256")})
        elif words[:2] == ['apt-get', 'update']:
            if words[2:] not in ([], ['-qq']):
                raise Refusal('unsupported apt update options')
        elif words:
            raise Refusal(f"unsupported installation command: {line.strip()}")
    return result
