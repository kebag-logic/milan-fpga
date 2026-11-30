"""Diagnosis only (not committed): list every refusal ci_tool_inventory.py --check would reach at this tree.

Run from a scratch worktree. Re-runs the check; for each refusal of a mechanical kind it applies a
PROVISIONAL decision and records it in decisions.jsonl for review, then runs again:
  - an uncensused Python builtin: added to the census's python_builtins;
  - an undeclared executing script: a placeholder 'reviewed non-installing' row (reason PLACEHOLDER);
  - an unclassified git command: the form, with each dynamic word as <runtime>, added to git's patterns.
Any other refusal, or a pass, ends the run. Usage: discover_refusals.py <decisions.jsonl> [script args...]
"""
import ast
import json
import re
import shlex
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, "scripts")
from ci_command_table import TABLE, normalize, sha256  # noqa: E402
import ci_tool_inventory  # noqa: E402

CENSUS = Path("ci/image/syntax-census.json")


def edit(path: Path, change) -> None:
    data = json.loads(path.read_text())
    change(data)
    path.write_text(ci_tool_inventory.serialized(data))


def main() -> int:
    log = Path(sys.argv[1]).open("a")
    last = None
    for step in range(200):
        command = sys.argv[2:] or ["scripts/ci_tool_inventory.py", "--check"]
        result = subprocess.run([sys.executable, *command], capture_output=True, text=True)
        out = (result.stdout + result.stderr).strip()
        refusal = [line for line in out.splitlines() if "Refusal: " in line or line.startswith("REFUSED:")]
        if refusal and not out.startswith("REFUSED:"):
            out = "REFUSED: " + refusal[-1].split("Refusal: ", 1)[-1]
        print(step, result.returncode, out, flush=True)
        if out == last:
            print('repeated refusal: stopping', flush=True)
            break
        last = out
        if m := re.match(r"REFUSED: uncensused Python builtin '([^']+)' at (\S+)", out):
            edit(CENSUS, lambda c: c.__setitem__("python_builtins", sorted({*c["python_builtins"], m[1]})))
            decision = {"kind": "builtin", "name": m[1], "at": m[2]}
        elif m := re.match(r"REFUSED: unmodelled workflow environment name '(\w+_RESULT)' at (\S+)", out):
            reason = "A needs result the aggregation step compares with a literal; a runtime value, never code."
            edit(CENSUS, lambda c: c["workflow_environment"].__setitem__(m[1], reason))
            edit(CENSUS, lambda c: c.__setitem__("workflow_environment", dict(sorted(c["workflow_environment"].items()))))
            decision = {"kind": "workflow-environment", "name": m[1], "at": m[2]}
        elif (m := re.match(r"""REFUSED: unclassified command (".*"|'.*') at (\S+)$""", out)) and \
                re.fullmatch(r"(?:\./)?(?:[\w.-]+/)*obj[\w-]*/V\w+", shlex.split(ast.literal_eval(m[1]))[0]):
            # A locally built Verilator test binary, under the table's standing reason for one.
            words = shlex.split(ast.literal_eval(m[1]))
            base, path = words[0].rsplit("/", 1)[1], words[0]
            form = ["<runtime>" if w == "<dynamic>" else w for w in words[1:]]
            def add(t):
                row = t["commands"].setdefault(base, {"class": "non-installing", "executables": [base], "patterns": [],
                                                      "reason": "Execute a locally built test binary; no tool installation."})
                for name in {path, "./" + path.removeprefix("./")} - set(row["executables"]):
                    row["executables"].append(name)
                row["executables"].sort()
                if form not in row["patterns"]:
                    row["patterns"].append(form)
                t["commands"] = dict(sorted(t["commands"].items()))
            edit(TABLE, add)
            decision = {"kind": "built-binary", "command": base, "path": path, "form": form, "at": m[2]}
        elif m := re.match(r"REFUSED: uncensused test operator '([^']+)' at (\S+)", out):
            edit(CENSUS, lambda c: c.__setitem__("shell_test_operators", sorted({*c["shell_test_operators"], m[1]})))
            decision = {"kind": "census-test-operand", "operand": m[1], "at": m[2]}
        elif m := re.match(r"REFUSED: undeclared executing or network script '([^']+)'", out):
            row = {"class": "reviewed non-installing", "reason": "PLACEHOLDER", "sha256": sha256(Path(m[1]))}
            edit(TABLE, lambda t: t["scripts"].__setitem__(m[1], row))
            decision = {"kind": "script", "name": m[1]}
        elif m := re.match(r"REFUSED: changed declared script '([^']+)'", out):
            edit(TABLE, lambda t: t["scripts"][m[1]].__setitem__("sha256", sha256(Path(m[1]))))
            decision = {"kind": "repin", "name": m[1]}
        elif m := re.match(r"REFUSED: unclassified git command at (\S+): git (.*)$", out):
            words = ["<runtime>" if w == "'<dynamic>'" else w.strip("'") for w in m[2].split()]
            edit(TABLE, lambda t: t["commands"]["git"]["patterns"].append(words))
            decision = {"kind": "git", "form": words, "at": m[1]}
        elif (m := re.match(r"REFUSED: unclassified shell invocation at (\S+): (\S+) (.*)$", out)) and \
                m[2] in json.loads(TABLE.read_text())["commands"]:
            words = ["<runtime>" if w == "'<dynamic>'" else w.strip("'") for w in m[3].split()]
            edit(TABLE, lambda t: t["commands"][m[2]]["patterns"].append(words))
            decision = {"kind": "command", "command": m[2], "form": words, "at": m[1]}
        elif (m := re.match(r"""REFUSED: unclassified command (".*"|'.*') at (\S+)$""", out)) and \
                shlex.split(ast.literal_eval(m[1]))[0] in json.loads(TABLE.read_text())["commands"]:
            words = shlex.split(ast.literal_eval(m[1]))
            form = ["<runtime>" if w == "<dynamic>" else normalize(w, Path.cwd()) for w in words[1:]]
            edit(TABLE, lambda t: t["commands"][words[0]]["patterns"].append(form))
            decision = {"kind": "command", "command": words[0], "form": form, "at": m[2]}
        else:
            break
        log.write(json.dumps(decision) + "\n")
        log.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
