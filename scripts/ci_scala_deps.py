#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Fetch the Scala build dependencies of the pinned VexiiRiscv before any gate runs (#1055).

The sbt launcher boots the sbt release the CPU project names, and sbt resolves
the project's libraries, compiler and compiler bridge, all from public Maven
repositories. Left to the first elaboration, that download ran inside a
simulation: a rate-limited repository (HTTP 429) failed CPU generation, and
the aggregate reported test_ctrl_memory as a FAIL, which read as a firmware
memory overflow and was not one.

`fetch` therefore resolves exactly what compilation needs (`update` and
`compilers`, every configuration; nothing is compiled) in a step of its own,
before the gates. The workflow restores the result from a cache keyed on the
VexiiRiscv pin (`key` prints it) and the sbt release, and saves a miss only
from a job that succeeded, so never after a failed fetch; a warm worker
resolves offline. A download failure is
retried, at most ATTEMPTS times with doubling backoff, and then ends the step
as an INFRASTRUCTURE error with exit 92, the runners' UNKNOWN code (neither a
pass nor a failure): no gate on that worker runs, so none has a verdict. A
failure without a download signature is a build-definition failure, exit 1,
and is not retried. Each attempt's whole output is kept as a log.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
#: Resolution only: every configuration's libraries, and the compiler bridge `compile` would fetch.
TASKS = ("update", "compilers")
ATTEMPTS = 3
#: Seconds before the second attempt; doubled before each later one.
BACKOFF = 30
#: One attempt's wall clock; a stalled download is a download failure.
ATTEMPT_LIMIT = 900
#: scripts/run_litex_sims.sh and scripts/run_all_suites.sh: result UNKNOWN, neither a pass nor a failure.
INFRASTRUCTURE = 92
#: What the launcher, coursier and sbt print when an artifact cannot be downloaded.
DOWNLOAD = re.compile(r"Error downloading|download error|could not retrieve sbt|unresolved dependency"
                      r"|server access error|UnknownHostException|ConnectException|SocketTimeoutException"
                      r"|\b429\b|Too Many Requests")
RATE_LIMIT = re.compile(r"\b429\b|Too Many Requests")


def source() -> Path:
    """The VexiiRiscv checkout the placement step put beside the pinned CPU package."""
    from pythondata_cpu_vexiiriscv import data_location
    tree = Path(data_location) / "ext" / "VexiiRiscv"
    if not (tree / "build.sbt").is_file():
        raise ValueError(f"{tree}: no VexiiRiscv build; run scripts/ci_litex_env.py first")
    return tree


def pin() -> str:
    """The VexiiRiscv revision LiteX itself names, read as scripts/ci_litex_env.py reads it."""
    sys.path.insert(0, str(ROOT / "scripts"))
    from ci_litex_env import _pin
    sha = _pin()[2]
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise ValueError(f"VexiiRiscv pin {sha!r} is not a full revision")
    return sha


def attempt(command: list[str], cwd: Path, log: Path, limit: int) -> tuple[int, str]:
    """Run one resolution, streaming it to the console and keeping it whole in `log`."""
    stalled = threading.Event()

    def stop() -> None:
        """Kill the stalled resolution with every process it started."""
        stalled.set()
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass

    with log.open("w") as stream:
        process = subprocess.Popen(command, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                   text=True, start_new_session=True)
        timer = threading.Timer(limit, stop)
        timer.start()
        try:
            assert process.stdout is not None
            for line in process.stdout:
                sys.stdout.write(line)
                stream.write(line)
            rc = process.wait()
        finally:
            timer.cancel()
        if stalled.is_set():
            stream.write(f"\nkilled after {limit} s: a stalled download\n")
            rc = 124
    return rc, log.read_text()


def fetch(logs: Path, attempts: int = ATTEMPTS, backoff: int = BACKOFF, sbt: str = "sbt",
          tree: Path | None = None, limit: int = ATTEMPT_LIMIT) -> int:
    """0 resolved; 1 a build-definition failure; INFRASTRUCTURE when every attempt failed to download."""
    if not 1 <= attempts <= ATTEMPTS:
        raise ValueError(f"attempts must be between 1 and {ATTEMPTS}")
    tree = source() if tree is None else tree
    logs.mkdir(parents=True, exist_ok=True)
    command = [sbt, "-batch", *TASKS]
    reason = ""
    for number in range(1, attempts + 1):
        log = logs / f"attempt-{number}.log"
        print(f"Scala dependencies: attempt {number} of {attempts}: {' '.join(command)} in {tree}", flush=True)
        rc, text = attempt(command, tree, log, limit)
        if rc == 0:
            print(f"Scala dependencies: resolved on attempt {number} of {attempts}", flush=True)
            return 0
        if rc != 124 and not DOWNLOAD.search(text):
            print(f"Scala dependencies: sbt exited {rc} without a download failure; this is a build "
                  f"failure, not infrastructure, and is not retried (log {log})", file=sys.stderr)
            return 1
        reason = ("HTTP 429, rate limited" if RATE_LIMIT.search(text)
                  else "stalled" if rc == 124 else "download failure")
        print(f"Scala dependencies: attempt {number} of {attempts} failed ({reason}, exit {rc}; "
              f"log {log})", file=sys.stderr, flush=True)
        if number < attempts:
            time.sleep(backoff * 2 ** (number - 1))
    print(f"INFRASTRUCTURE: the Scala build dependencies could not be downloaded in {attempts} attempt(s) "
          f"(last: {reason}). No gate on this worker ran, so none has a verdict: the result is UNKNOWN, "
          "neither a pass nor a failure. Re-run the job.", file=sys.stderr, flush=True)
    return INFRASTRUCTURE


#: A stand-in sbt for the self-test: each run reads its scripted outcome from the next line of `plan`.
FAKE_SBT = """#!/usr/bin/env bash
plan="$(dirname "$0")/plan"; n="$(dirname "$0")/runs"
count=$(( $(cat "$n" 2>/dev/null || echo 0) + 1 )); echo "$count" > "$n"
case "$(sed -n "${count}p" "$plan")" in
  ok)    echo "[success] Total time: 1 s"; exit 0 ;;
  429)   echo "[error] download error: Caught java.io.IOException: Server returned HTTP response code: 429"
         echo "[error] (update) sbt.librarymanagement.ResolveException: Error downloading x:y:1"; exit 1 ;;
  dns)   echo "[error] [launcher] could not retrieve sbt 1.10.0"; exit 1 ;;
  build) echo "[error] build.sbt:3: error: not found: value spinalVersion"; exit 1 ;;
  stall) exec sleep 30 ;;
esac
exit 3
"""


def selftest() -> int:
    """Each outcome the fetch step can report, against a scripted sbt; the attempt cap included."""
    import tempfile
    checks = failures = 0

    def check(label: str, plan: list[str], want: int, runs: int, **options: int) -> None:
        """One scripted fetch: its exit code, how often sbt ran, and the log each attempt kept."""
        nonlocal checks, failures
        with tempfile.TemporaryDirectory() as scratch:
            base = Path(scratch)
            fake = base / "sbt"
            fake.write_text(FAKE_SBT)
            fake.chmod(0o755)
            (base / "plan").write_text("\n".join(plan) + "\n")
            logs = base / "logs"
            got = fetch(logs, sbt=str(fake), tree=base, backoff=0, **options)
            ran = int((base / "runs").read_text())
            kept = sorted(path.name for path in logs.iterdir())
        checks += 1
        ok = (got, ran, kept) == (want, runs, [f"attempt-{n}.log" for n in range(1, runs + 1)])
        failures += not ok
        print(f"  [{'ok' if ok else 'FAIL'}] {label}: exit {got} after {ran} run(s), logs {kept}")

    check("a warm or reachable repository resolves on the first attempt", ["ok"], 0, 1)
    check("a 429 then a success resolves on the second attempt", ["429", "ok"], 0, 2)
    check("a 429 on every attempt is INFRASTRUCTURE after exactly three", ["429", "429", "429", "ok"],
          INFRASTRUCTURE, 3)
    check("no network and no cache (the launcher cannot boot) is INFRASTRUCTURE", ["dns"] * 4,
          INFRASTRUCTURE, 3)
    check("a build-definition error is a failure, not retried", ["build", "ok"], 1, 1)
    check("a stalled download is killed and counted as a download failure", ["stall"], INFRASTRUCTURE, 1,
          attempts=1, limit=1)
    checks += 1
    try:
        fetch(Path("/nonexistent"), attempts=ATTEMPTS + 1, tree=Path("/nonexistent"))
    except ValueError:
        print(f"  [ok] more than {ATTEMPTS} attempts is refused")
    else:
        failures += 1
        print(f"  [FAIL] more than {ATTEMPTS} attempts was accepted")
    print(f"ci_scala_deps selftest: {checks} checks: {checks - failures} PASS, {failures} FAIL")
    return 1 if failures else 0


def main() -> int:
    """Print the cache pin, fetch the dependencies, or prove the fetch's outcomes."""
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="operation", required=True)
    sub.add_parser("key", help="print pin=<VexiiRiscv revision> for $GITHUB_OUTPUT")
    run = sub.add_parser("fetch")
    run.add_argument("--logs", type=Path, required=True)
    sub.add_parser("selftest")
    args = parser.parse_args()
    try:
        if args.operation == "key":
            print("pin=" + pin())
            return 0
        if args.operation == "selftest":
            return selftest()
        return fetch(args.logs)
    except (OSError, ValueError, ImportError, SystemExit) as exc:
        print(f"Scala dependencies refused: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
