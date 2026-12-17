#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Fetch the Scala build dependencies of the pinned VexiiRiscv before any gate runs (#1055).

The sbt launcher boots the sbt release the CPU project names, and sbt resolves
the project's libraries, its Scala compiler and the compiler bridge's sources,
all from public Maven repositories. Left to the first elaboration, that
download ran inside a simulation: a rate-limited repository (HTTP 429) failed
CPU generation, and the aggregate reported test_ctrl_memory as a FAIL, which
read as a firmware memory overflow and was not one.

`fetch` therefore runs sbt's `update` and `compilers` tasks in a step of its
own, before the gates. Loading the project compiles its build definition and
the compiler bridge that build needs; nothing of the CPU is compiled here, so
a CPU source that does not compile is still a gate's FAIL.

The workflow restores the previous result from a cache keyed on the VexiiRiscv
pin (`key` prints it), the patch series, the sbt release and this file. The
cache holds the downloaded artifacts only (CACHE_PATHS), never sbt's global
settings, plugins, compiled bridges or locally published artifacts, and the
restored files are checked against the seal a successful fetch wrote before
sbt uses them (`admit`). With a warm cache, sbt needs no network access.

A failure whose log shows a transport error (no connection, a timeout, HTTP
429 or 5xx) is retried, three attempts in all with doubling backoff, inside a
fixed budget that fits the worker's job timeout. When the last attempt fails
too, the step writes its download-failure marker and exits 92, the runners'
UNKNOWN code (neither a pass nor a failure): no gate on that worker runs, so
none has a verdict. Any other failure, including a build-definition error, a
missing artifact (HTTP 404) or a checksum mismatch, exits 1 and is not
retried. Each attempt's whole output is kept as a log.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
#: Resolution only: every configuration's libraries, and the compiler with the compiler bridge's sources.
TASKS = ("update", "compilers")
ATTEMPTS = 3
#: Seconds before the second attempt; doubled before each later one.
BACKOFF = 30
#: One attempt's wall clock. A cold fetch took 11 to 30 s in the signed local run of PR #1060.
ATTEMPT_LIMIT = 240
#: Every attempt and every backoff together: three attempts that all stall still finish inside it.
FETCH_BUDGET = ATTEMPTS * ATTEMPT_LIMIT + BACKOFF * (2 ** (ATTEMPTS - 1) - 1)
#: The shortest attempt worth starting once the budget runs low.
SHORTEST = 30
#: The worker's time outside the fetch that the job timeout must still hold: the setup before it (about two
#: minutes in that run), and recording and uploading the receipt and logs after it.
RESERVE = 600
#: scripts/run_litex_sims.sh and scripts/run_all_suites.sh: result UNKNOWN, neither a pass nor a failure.
INFRASTRUCTURE = 92
#: What the workflow caches, under the home directory: the artifact cache, the launcher's sbt and the sbt
#: archive. sbt's global base (~/.sbt/1.0: settings, plugins, compiled bridges) and ~/.ivy2 (locally published
#: artifacts) stay out.
CACHE_PATHS = ("~/.cache/coursier", "~/.sbt/boot", "~/.cache/milan-sbt")
#: The restored trees the seal covers; the sbt archive is verified by its own SHA-256 in "Install sbt".
SEALED = (".cache/coursier", ".sbt/boot")
SEAL = ".cache/milan-sbt/scala-deps.seal.json"
#: Lock files and the launcher's log change on every run; they are not artifacts and are never kept.
VOLATILE = re.compile(r"(?:^|/)(?:[^/]*\.lock|update\.log)\Z")

#: A transport failure: the request did not complete, or the repository refused it under load.
TRANSPORT = re.compile(r"Server returned HTTP response code: (?:429|50[0234])\b"
                       r"|\bHTTP/\d(?:\.\d)? (?:429|50[0234])\b|\b429 Too Many Requests\b"
                       r"|\bjava\.net\.(?:UnknownHostException|ConnectException|NoRouteToHostException"
                       r"|SocketTimeoutException|SocketException)\b"
                       r"|\bjavax\.net\.ssl\.SSL\w*Exception\b|\bConnection (?:reset|refused|timed out)\b")
RATE_LIMIT = re.compile(r"(?:response code: |HTTP/\d(?:\.\d)? )429\b|\b429 Too Many Requests\b")
#: A failure no retry can change. It wins over any transport text in the same log.
BUILD = re.compile(r"\.(?:scala|sbt|java):\d+:(?:\d+:)?\s|\bCompilation failed\b"
                   r"|\bnot found: https?://|Server returned HTTP response code: 404\b|\b404 Not Found\b"
                   r"|\bwrong checksum\b|\bchecksum (?:mismatch|error)\b")
#: sbt starting and finishing a compilation, to tell a stalled compiler from a stalled download.
COMPILING = re.compile(r"\bcompiling \d+ \w+ sources?\b|\bNon-compiled module\b")
COMPILED = re.compile(r"\bdone compiling\b|\bCompilation completed\b|\bCompilation failed\b")
KILLED = 124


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


def classify(rc: int, text: str) -> str:
    """`resolved`, `build`, `download` or `stall`; only the last two are retried.

    A build error wins over any transport text beside it. A killed attempt is a stall only when sbt was not
    compiling at that moment: a compilation that runs out of time is a failure, not a download."""
    if rc == 0:
        return "resolved"
    if BUILD.search(text):
        return "build"
    if rc == KILLED:
        started = [match.start() for match in COMPILING.finditer(text)]
        finished = [match.start() for match in COMPILED.finditer(text)]
        return "build" if started and started[-1] > max(finished, default=-1) else "stall"
    return "download" if TRANSPORT.search(text) else "build"


def attempt(command: list[str], cwd: Path, log: Path, limit: float) -> tuple[int, str]:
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
            stream.write(f"\nkilled after {limit:.0f} s\n")
            rc = KILLED
    return rc, log.read_text()


def digest(path: Path) -> str:
    """The SHA-256 of one file, read in blocks."""
    hasher = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            hasher.update(block)
    return hasher.hexdigest()


def inventory(home: Path) -> dict[str, str]:
    """Every regular file under the sealed trees, by path under `home`, with its SHA-256.

    A symbolic link or any other special file is refused: a link can point a later reader anywhere."""
    files = {}
    for tree in SEALED:
        top = home / tree
        if top.is_symlink():
            raise ValueError(f"{tree} is a symbolic link")
        for path in sorted(top.rglob("*")):
            name = path.relative_to(home).as_posix()
            if path.is_symlink() or not (path.is_dir() or path.is_file()):
                raise ValueError(f"{name} is not a regular file or directory")
            if path.is_file() and not VOLATILE.search(name):
                files[name] = digest(path)
    return files


def seal(home: Path) -> int:
    """Record what the fetch resolved, so that only these files are trusted after a restore."""
    files = inventory(home)
    target = home / SEAL
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps({"schema": 1, "files": files}, indent=1, sort_keys=True) + "\n")
    return len(files)


def discard(home: Path) -> None:
    """Drop the restored trees and their seal; the fetch then resolves from the network."""
    for tree in SEALED:
        if (home / tree).is_symlink():
            (home / tree).unlink()
        elif (home / tree).exists():
            shutil.rmtree(home / tree)
    (home / SEAL).unlink(missing_ok=True)


def admit(home: Path) -> str:
    """Check the restored trees against their seal before sbt reads them, and say what was kept.

    No restored file: a cold fetch. No valid seal, a link or special file, or a sealed file that is missing or
    altered: everything is discarded. A file the seal does not name was written after the fetch, by a gate or
    any later step of the job that saved the cache, and is removed; so are lock files and the launcher's log."""
    if not any((home / tree).is_symlink() or (home / tree).exists() for tree in SEALED):
        return "nothing restored; resolving from the network"
    try:
        sealed = json.loads((home / SEAL).read_text())
        files = sealed["files"]
        if (sealed.get("schema") != 1 or not isinstance(files, dict)
                or not all(isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value)
                           for value in files.values())):
            raise ValueError("malformed seal")
        present = inventory(home)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        discard(home)
        return f"restored files not trusted ({exc}); discarded, resolving from the network"
    altered = sorted(name for name, value in files.items() if present.get(name) != value)
    if altered:
        discard(home)
        return (f"{len(altered)} sealed file(s) missing or altered, first {altered[0]}; discarded, "
                "resolving from the network")
    unsealed = sorted(set(present) - set(files))
    for tree in SEALED:
        for path in (home / tree).rglob("*"):
            if path.is_file() and VOLATILE.search(path.relative_to(home).as_posix()):
                unsealed.append(path.relative_to(home).as_posix())
    for name in unsealed:
        (home / name).unlink()
    return f"{len(files)} sealed file(s) verified, {len(unsealed)} unsealed file(s) removed"


def fetch(logs: Path, attempts: int = ATTEMPTS, backoff: float = BACKOFF, sbt: str = "sbt",
          tree: Path | None = None, limit: float = ATTEMPT_LIMIT, budget: float = FETCH_BUDGET, *,
          home: Path | None = None, marker: Path | None = None,
          run: Callable[[list[str], Path, Path, float], tuple[int, str]] = attempt,
          clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep) -> int:
    """0 resolved; 1 a build failure; INFRASTRUCTURE when every attempt failed to download or stalled.

    With `home`, the job's home whose trees the workflow restored, the restore is checked first and the result
    sealed after; without it, as on a developer's machine, no cache is read, sealed or discarded."""
    if not 1 <= attempts <= ATTEMPTS:
        raise ValueError(f"attempts must be between 1 and {ATTEMPTS}")
    tree = source() if tree is None else tree
    logs.mkdir(parents=True, exist_ok=True)
    if marker is not None:
        marker.unlink(missing_ok=True)
    if home is not None:
        print(f"Scala dependencies: {admit(home)}", flush=True)
    command = [sbt, "-batch", *TASKS]
    deadline = clock() + budget
    reason = ""
    for number in range(1, attempts + 1):
        log = logs / f"attempt-{number}.log"
        allowed = min(limit, deadline - clock())
        print(f"Scala dependencies: attempt {number} of {attempts}, at most {allowed:.0f} s: "
              f"{' '.join(command)} in {tree}", flush=True)
        rc, text = run(command, tree, log, allowed)
        kind = classify(rc, text)
        if kind == "resolved":
            sealed = f"; sealed {seal(home)} file(s)" if home is not None else ""
            print(f"Scala dependencies: resolved on attempt {number} of {attempts}{sealed}", flush=True)
            return 0
        if kind == "build":
            what = (f"was still compiling when killed after {allowed:.0f} s" if rc == KILLED
                    else f"exited {rc} without a download failure")
            print(f"Scala dependencies: sbt {what}; this is a build failure, not infrastructure, and is not "
                  f"retried (log {log})", file=sys.stderr)
            return 1
        reason = ("HTTP 429, rate limited" if RATE_LIMIT.search(text)
                  else f"stalled, killed after {allowed:.0f} s" if kind == "stall" else "download failure")
        print(f"Scala dependencies: attempt {number} of {attempts} failed ({reason}, exit {rc}; "
              f"log {log})", file=sys.stderr, flush=True)
        pause = backoff * 2 ** (number - 1)
        if number == attempts or deadline - clock() - pause < SHORTEST:
            break
        sleep(pause)
    message = (f"INFRASTRUCTURE: the Scala build dependencies could not be downloaded in {number} attempt(s) "
               f"(last: {reason}). No gate on this worker ran, so none has a verdict: the result is UNKNOWN, "
               "neither a pass nor a failure. Re-run the failed jobs, and any run of this head that "
               "`Cancel late CI failures` stopped.")
    if marker is not None:
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(message + "\n")
    print(message, file=sys.stderr, flush=True)
    return INFRASTRUCTURE


#: A stand-in sbt for the self-test: each run reads its scripted outcome from the next line of `plan`.
FAKE_SBT = """#!/usr/bin/env bash
plan="$(dirname "$0")/plan"; n="$(dirname "$0")/runs"
count=$(( $(cat "$n" 2>/dev/null || echo 0) + 1 )); echo "$count" > "$n"
case "$(sed -n "${count}p" "$plan")" in
  ok)    echo "[success] Total time: 1 s"; exit 0 ;;
  429)   echo "[error] download error: Caught java.io.IOException: Server returned HTTP response code: 429"
         echo "[error] (update) sbt.librarymanagement.ResolveException: Error downloading x:y:1"; exit 1 ;;
  dns)   echo "[error] [launcher] ...coursier.error.ResolutionError: Error downloading org.scala-sbt:sbt:1.10.0"
         echo "  download error: Caught java.net.UnknownHostException (repo1.maven.org) while downloading" \
              "https://repo1.maven.org/maven2/org/scala-sbt/sbt/1.10.0/sbt-1.10.0.pom"
         echo "[error] [launcher] could not retrieve sbt 1.10.0"; exit 1 ;;
  build) echo "[error] build.sbt:3: error: not found: value spinalVersion"; exit 1 ;;
  line429)
         echo "[info] compiling 1 Scala source to /p/project/target/scala-2.12/sbt-1.0/classes ..."
         echo "[error] /p/project/Defs.scala:429:28: type mismatch;"
         echo "[error] (Compile / compileIncremental) Compilation failed"; exit 1 ;;
  compile429)
         echo "[error] download error: Caught java.io.IOException: Server returned HTTP response code: 429"
         echo "[error] /p/project/Defs.scala:12:5: not found: value spinal"
         echo "[error] (Compile / compileIncremental) Compilation failed"; exit 1 ;;
  missing)
         echo "[error] sbt.librarymanagement.ResolveException: Error downloading x:y_2.12:9.9.9"
         echo "[error]   not found: $HOME/.ivy2/localx/y_2.12/9.9.9/ivys/ivy.xml"
         echo "[error]   not found: https://repo1.maven.org/maven2/x/y_2.12/9.9.9/y_2.12-9.9.9.pom"; exit 1 ;;
  ivy)   echo "[error] unresolved dependency: x#y;9: not found"; exit 1 ;;
  stall) echo "[info] [launcher] getting org.scala-sbt sbt 1.10.0  (this may take some time)..."; exec sleep 30 ;;
  slowc) echo "[info] compiling 1 Scala source to /p/project/target ..."; exec sleep 30 ;;
esac
exit 3
"""


def selftest() -> int:
    """Each outcome the fetch step can report, against a scripted sbt; the cache seal and the budget included."""
    import tempfile
    checks = failures = 0

    def verdict(label: str, ok: bool, detail: str) -> None:
        """Count and print one check."""
        nonlocal checks, failures
        checks += 1
        failures += not ok
        print(f"  [{'ok' if ok else 'FAIL'}] {label}: {detail}")

    def check(label: str, plan: list[str], want: int, runs: int, **options: float) -> None:
        """One scripted fetch: its exit code, how often sbt ran, the log each attempt kept, and the marker."""
        with tempfile.TemporaryDirectory() as scratch:
            base = Path(scratch)
            fake = base / "sbt"
            fake.write_text(FAKE_SBT)
            fake.chmod(0o755)
            (base / "plan").write_text("\n".join(plan) + "\n")
            logs, marker = base / "logs", base / "markers" / "scala_deps"
            got = fetch(logs, sbt=str(fake), tree=base, backoff=0, home=base / "home", marker=marker, **options)
            ran = int((base / "runs").read_text())
            kept = sorted(path.name for path in logs.iterdir())
            marked = marker.is_file()
        ok = ((got, ran, kept, marked)
              == (want, runs, [f"attempt-{n}.log" for n in range(1, runs + 1)], want == INFRASTRUCTURE))
        verdict(label, ok, f"exit {got} after {ran} run(s), logs {kept}, marker {'written' if marked else 'none'}")

    check("a warm or reachable repository resolves on the first attempt", ["ok"], 0, 1)
    check("a 429 then a success resolves on the second attempt", ["429", "ok"], 0, 2)
    check("a 429 on every attempt is INFRASTRUCTURE after exactly three", ["429", "429", "429", "ok"],
          INFRASTRUCTURE, 3)
    check("no network and no cache (the launcher cannot boot) is INFRASTRUCTURE", ["dns"] * 4,
          INFRASTRUCTURE, 3)
    check("a build-definition error is a failure, not retried", ["build", "ok"], 1, 1)
    check("a compiler error on line 429 is a failure, not a rate limit", ["line429", "ok"], 1, 1)
    check("a compiler error beside a 429 is a failure, not retried", ["compile429", "ok"], 1, 1)
    check("an artifact the repository does not have (404) is a failure", ["missing", "ok"], 1, 1)
    check("an unresolved coordinate without a transport error is a failure", ["ivy", "ok"], 1, 1)
    check("a stalled download is killed and counted as a download failure", ["stall"], INFRASTRUCTURE, 1,
          attempts=1, limit=1)
    check("a compilation that runs out of time is a failure, not a stall", ["slowc", "ok"], 1, 1, limit=1)
    try:
        fetch(Path("/nonexistent"), attempts=ATTEMPTS + 1, tree=Path("/nonexistent"))
    except ValueError:
        verdict(f"more than {ATTEMPTS} attempts", True, "refused")
    else:
        verdict(f"more than {ATTEMPTS} attempts", False, "accepted")
    schedule_controls(verdict)
    seal_controls(verdict)
    workflow_controls(verdict)
    print(f"ci_scala_deps selftest: {checks} checks: {checks - failures} PASS, {failures} FAIL")
    return 1 if failures else 0


def schedule_controls(verdict: Callable[[str, bool, str], None]) -> None:
    """Three stalls at the production limits, on a simulated clock: every attempt runs and the step ends in budget."""
    import tempfile
    now = [0.0]
    limits = []

    def stalled(command: list[str], cwd: Path, log: Path, limit: float) -> tuple[int, str]:
        """An attempt that stalls in a download until its limit kills it."""
        limits.append(limit)
        now[0] += limit
        log.write_text("[info] [launcher] getting org.scala-sbt sbt 1.10.0\n")
        return KILLED, log.read_text()

    def pause(seconds: float) -> None:
        """Backoff on the simulated clock."""
        now[0] += seconds

    with tempfile.TemporaryDirectory() as scratch:
        base = Path(scratch)
        got = fetch(base / "logs", tree=base, home=base / "home", marker=base / "marker", run=stalled,
                    clock=lambda: now[0], sleep=pause)
    verdict("three stalls at the production limits", got == INFRASTRUCTURE and limits == [ATTEMPT_LIMIT] * ATTEMPTS
            and now[0] <= FETCH_BUDGET, f"exit {got}, limits {limits}, {now[0]:.0f} s of a {FETCH_BUDGET} s budget")
    now[0] = 0.0
    limits.clear()
    with tempfile.TemporaryDirectory() as scratch:
        base = Path(scratch)
        got = fetch(base / "logs", tree=base, home=base / "home", run=stalled, clock=lambda: now[0], sleep=pause,
                    budget=ATTEMPT_LIMIT + BACKOFF + 60)
    verdict("a budget too short for a third attempt", got == INFRASTRUCTURE and len(limits) == 2
            and now[0] <= ATTEMPT_LIMIT + BACKOFF + 60, f"exit {got}, limits {limits}, {now[0]:.0f} s")


def seal_controls(verdict: Callable[[str, bool, str], None]) -> None:
    """A restored cache is trusted only as sealed: later and altered files never reach sbt."""
    import tempfile
    jar = ".cache/coursier/v1/https/repo1.maven.org/maven2/x/y/1/y-1.jar"
    boot = ".sbt/boot/scala-2.12.19/org.scala-sbt/sbt/1.10.0/sbt-1.10.0.jar"

    def restored(base: Path) -> Path:
        """A home as a successful fetch sealed it."""
        home = base / "home"
        for name, body in ((jar, b"jar"), (boot, b"boot"), (".sbt/boot/sbt.boot.lock", b"")):
            (home / name).parent.mkdir(parents=True, exist_ok=True)
            (home / name).write_bytes(body)
        seal(home)
        return home

    with tempfile.TemporaryDirectory() as scratch:
        home = restored(Path(scratch))
        planted = home / ".cache/coursier/v1/https/repo1.maven.org/maven2/x/y/1/plugins.sbt"
        planted.write_text('Global / onLoadMessage := "CACHE_SETTING_APPLIED"\n')
        said = admit(home)
        verdict("a file written after the seal is removed before sbt runs",
                not planted.exists() and (home / jar).read_bytes() == b"jar"
                and not (home / ".sbt/boot/sbt.boot.lock").exists(), said)
    with tempfile.TemporaryDirectory() as scratch:
        home = restored(Path(scratch))
        (home / boot).write_bytes(b"tampered")
        said = admit(home)
        verdict("an altered sealed file discards the whole restore", not (home / ".sbt/boot").exists()
                and not (home / ".cache/coursier").exists() and not (home / SEAL).exists(), said)
    with tempfile.TemporaryDirectory() as scratch:
        home = restored(Path(scratch))
        (home / SEAL).unlink()
        said = admit(home)
        verdict("a restore without its seal is discarded", not (home / ".cache/coursier").exists(), said)
    with tempfile.TemporaryDirectory() as scratch:
        home = restored(Path(scratch))
        (home / ".cache/coursier/v1/link").symlink_to(Path(scratch))
        said = admit(home)
        verdict("a restored symbolic link discards the whole restore", not (home / ".cache/coursier").exists()
                and Path(scratch).is_dir(), said)
    with tempfile.TemporaryDirectory() as scratch:
        home = restored(Path(scratch))
        said = admit(home)
        verdict("an intact restore is kept", (home / jar).read_bytes() == b"jar" and (home / SEAL).is_file(), said)


def workflow_controls(verdict: Callable[[str, bool, str], None]) -> None:
    """The workflow caches CACHE_PATHS exactly: global settings, plugins and local publications are never restored."""
    import yaml
    template = yaml.safe_load((ROOT / ".github/ci-templates/elaborate.yml").read_text())
    caches = [step for job in template["jobs"].values() for step in job.get("steps", [])
              if step.get("name") == "Cache the Scala dependencies"]
    paths = [tuple(step["with"]["path"].split()) for step in caches]
    verdict("the Scala cache holds artifacts only", paths == [CACHE_PATHS] and not any(
        path in ("~/.sbt", "~/.ivy2", "~/.sbt/1.0") for path in CACHE_PATHS), f"cached {paths}")


def main() -> int:
    """Print the cache pin, fetch the dependencies, or prove the fetch's outcomes."""
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="operation", required=True)
    sub.add_parser("key", help="print pin=<VexiiRiscv revision> for $GITHUB_OUTPUT")
    run = sub.add_parser("fetch")
    run.add_argument("--logs", type=Path, required=True)
    run.add_argument("--marker", type=Path, required=True,
                     help="written only when the step ends as INFRASTRUCTURE; the receipt reads it")
    run.add_argument("--home", type=Path,
                     help="the home whose restored cache is checked against its seal, then sealed again")
    sub.add_parser("selftest")
    args = parser.parse_args()
    try:
        if args.operation == "key":
            print("pin=" + pin())
            return 0
        if args.operation == "selftest":
            return selftest()
        return fetch(args.logs, home=args.home, marker=args.marker)
    except (OSError, ValueError, ImportError, SystemExit) as exc:
        print(f"Scala dependencies refused: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
