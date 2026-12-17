#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Download the Scala build dependencies of the pinned VexiiRiscv before any gate runs (#1055).

The sbt launcher boots the sbt release the CPU project names, and sbt resolves
the project's libraries, its Scala compiler and the compiler bridge's sources,
all from public Maven repositories. Left to the first elaboration, that
download ran inside a simulation: a rate-limited repository (HTTP 429) failed
CPU generation, and the aggregate reported test_ctrl_memory as a FAIL, which
read as a firmware memory overflow and was not one.

Two steps of the elaborate workflow now do that downloading, before the gates,
under ONE deadline, BUDGET seconds from the start of the first:

- `archive` ("Install sbt") puts the sbt release archive in place, checked
  against its pinned SHA-256;
- `fetch` ("Fetch the Scala build dependencies") runs sbt's `update` and
  `compilers` tasks. Loading the project compiles its build definition, and
  the compiler bridge that needs, so a patched build.sbt or project/ source
  that does not compile fails here. Nothing of the CPU is compiled, so a CPU
  source that does not compile is still a gate's FAIL.

Each step makes at most ATTEMPTS attempts, with doubling backoff. An attempt
is killed at ATTEMPT_LIMIT seconds or at the deadline, whichever comes first,
so a transfer that stalls cannot hold the job until its timeout. Every failed
attempt is retried alike: its output is never read to decide what kind of
failure it was. When the last attempt fails, the step fails like any other
step, and the worker's result is an ordinary failure. Each attempt's whole
output is kept as a log.

The workflow caches only what it can check against digests pinned in this
repository (CACHE_PATHS): the sbt archive, against ARCHIVE_SHA256, and sbt's
boot JARs, against the `sbt_boot` digests in ci/image/sources.lock.json
(`admit`). A digest stored in the cache itself would come from the same job
that wrote the files, so none is used. The CPU project's libraries are pinned
nowhere in the repository and are not cached: `fetch` downloads them on every
run.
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
#: The one deadline both steps share, from the start of the first: three attempts that all stall, and their backoff.
BUDGET = ATTEMPTS * ATTEMPT_LIMIT + BACKOFF * (2 ** (ATTEMPTS - 1) - 1)
#: The shortest attempt worth starting as the deadline nears.
SHORTEST = 30
#: The worker's time outside the deadline that the job timeout must still hold at least: the setup before it (about
#: two minutes in that run), and recording and uploading the receipt and logs after it.
RESERVE = 600
KILLED = 124
#: Where "Install sbt" writes the deadline and "Fetch the Scala build dependencies" reads it.
DEADLINE = "$RUNNER_TEMP/scala-deps.deadline"
#: The sbt release "Install sbt" unpacks, under the home directory, and its pinned SHA-256.
ARCHIVE = ".cache/milan-sbt/sbt-1.10.7.tgz"
ARCHIVE_URL = "https://github.com/sbt/sbt/releases/download/v1.10.7/sbt-1.10.7.tgz"
ARCHIVE_SHA256 = "32c15233c636c233ee25a2c31879049db7021cfef70807c187515c39b96b0fe6"
#: The repository's own digests for sbt's boot JARs (`sbt_boot`): the sbt release the CPU project names, booted by
#: this archive's launcher.
PINS = ROOT / "ci" / "image" / "sources.lock.json"
BOOT = ".sbt/boot"
#: What the workflow caches, under the home directory: sbt's boot JARs and the sbt archive. Nothing else is
#: restored: not sbt's global base (~/.sbt/1.0: settings, plugins, compiled bridges), not ~/.ivy2 (locally
#: published artifacts) and not the artifact cache (~/.cache/coursier), whose files no repository digest covers.
CACHE_PATHS = ("~/.sbt/boot", "~/.cache/milan-sbt")
CACHE_STEP = "Cache the sbt archive and boot JARs"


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


def attempt(command: list[str], cwd: Path, log: Path, limit: float) -> tuple[int, str]:
    """Run one attempt, streaming it to the console and keeping it whole in `log`; KILLED at `limit` seconds."""
    stalled = threading.Event()

    def stop() -> None:
        """Kill the attempt with every process it started."""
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


Run = Callable[[list[str], Path, Path, float], tuple[int, str]]


def deadline_at(path: Path | None, budget: float, clock: Callable[[], float]) -> float:
    """The shared deadline: the one the first step wrote to `path`, or one started now and written there."""
    if path is not None and path.is_file():
        value = json.loads(path.read_text()).get("deadline")
        if type(value) not in (int, float) or value > clock() + budget:
            raise ValueError(f"{path}: not a deadline within {budget:.0f} s")
        return float(value)
    deadline = clock() + budget
    if path is not None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"deadline": deadline}) + "\n")
    return deadline


def retried(what: str, command: list[str], cwd: Path, logs: Path, prefix: str, deadline: float, *,
            attempts: int = ATTEMPTS, backoff: float = BACKOFF, limit: float = ATTEMPT_LIMIT,
            shortest: float = SHORTEST, accept: Callable[[], bool] = lambda: True, run: Run = attempt,
            clock: Callable[[], float] = time.time, sleep: Callable[[float], None] = time.sleep) -> int:
    """0 when `command` succeeds within its attempts and before `deadline`; 1 otherwise.

    An attempt fails when it exits other than 0, when it is killed at its limit or at the deadline, or when
    `accept` refuses what it produced. Every failure is retried alike; the output is kept, never judged."""
    if not 1 <= attempts <= ATTEMPTS:
        raise ValueError(f"attempts must be between 1 and {ATTEMPTS}")
    logs.mkdir(parents=True, exist_ok=True)
    floor = min(limit, shortest)
    last, ran = "", 0
    for number in range(1, attempts + 1):
        pause = backoff * 2 ** (number - 2) if number > 1 else 0
        if deadline - clock() - pause < floor:
            last += ("; " if last else "") + "no time left before the shared deadline"
            break
        sleep(pause)
        allowed = min(limit, deadline - clock())
        log = logs / f"{prefix}{number}.log"
        print(f"{what}: attempt {number} of {attempts}, at most {allowed:.0f} s: {' '.join(command)}", flush=True)
        rc, _ = run(command, cwd, log, allowed)
        ran = number
        if rc == 0 and accept():
            print(f"{what}: done on attempt {number} of {attempts}", flush=True)
            return 0
        last = (f"killed after {allowed:.0f} s" if rc == KILLED else f"exit {rc}" if rc
                else "exit 0, but the result was refused")
        print(f"{what}: attempt {number} of {attempts} failed ({last}; log {log})", file=sys.stderr, flush=True)
    print(f"{what}: failed after {ran} attempt(s) ({last}). The step fails; each attempt's log is kept in {logs}.",
          file=sys.stderr, flush=True)
    return 1


def digest(path: Path) -> str:
    """The SHA-256 of one file, read in blocks."""
    hasher = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            hasher.update(block)
    return hasher.hexdigest()


def remove(path: Path) -> None:
    """Delete one restored entry: a link itself, never what it points to."""
    if path.is_symlink() or not path.is_dir():
        path.unlink(missing_ok=True)
    else:
        shutil.rmtree(path)


def archive(home: Path, logs: Path, deadline: Path | None = None, *, url: str = ARCHIVE_URL,
            sha256: str = ARCHIVE_SHA256, curl: str = "curl", budget: float = BUDGET, **options) -> int:
    """Put the pinned sbt archive at home/ARCHIVE: a restored copy if its SHA-256 matches, else downloaded."""
    until = deadline_at(deadline, budget, options.get("clock", time.time))
    target = home / ARCHIVE
    folder = target.parent
    if folder.is_symlink() or (folder.exists() and not folder.is_dir()):
        remove(folder)
    folder.mkdir(parents=True, exist_ok=True)
    for path in folder.iterdir():
        if path != target or path.is_symlink() or not path.is_file():
            remove(path)
    if target.is_file() and digest(target) == sha256:
        print(f"sbt archive: the restored {target.name} matches its pinned SHA-256", flush=True)
        return 0
    target.unlink(missing_ok=True)
    partial = folder / (target.name + ".part")

    def accept() -> bool:
        """Keep the download only when its SHA-256 is the pinned one."""
        if partial.is_file() and digest(partial) == sha256:
            partial.replace(target)
            return True
        print(f"sbt archive: {partial.name} does not match its pinned SHA-256", file=sys.stderr)
        return False

    try:
        return retried("sbt archive", [curl, "-fsSL", "--connect-timeout", "30", "-o", str(partial), url], folder,
                       logs, "archive-attempt-", until, accept=accept, **options)
    finally:
        partial.unlink(missing_ok=True)


def boot_pins(lock: Path = PINS) -> dict[str, str]:
    """The repository's SHA-256 for each boot JAR, by its path under the home directory."""
    pins = {}
    for row in json.loads(lock.read_text())["sbt_boot"]:
        path, value = row["path"], row["sha256"]
        if (not isinstance(path, str) or not path.startswith("boot/") or ".." in path.split("/")
                or not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value)):
            raise ValueError(f"{lock.name}: malformed sbt_boot row {row!r}")
        pins[".sbt/" + path] = value
    if not pins:
        raise ValueError(f"{lock.name}: no sbt_boot pins")
    return pins


def admit(home: Path, pins: dict[str, str]) -> str:
    """Check restored boot JARs against the repository's digests before the launcher reads them; say what was kept.

    A file the pins do not name, such as a lock file, a log or anything a later step of the job that saved the
    cache wrote, is removed. A link or special file, a pinned JAR whose bytes differ, or an incomplete pinned set
    discards every restored boot file, and the launcher downloads them again."""
    top = home / BOOT

    def discard(reason: str) -> str:
        """Drop the whole restored boot directory."""
        remove(home / ".sbt" if (home / ".sbt").is_symlink() else top)
        return f"restored boot JARs not trusted ({reason}); discarded, the launcher downloads them"

    if not (home / ".sbt").is_symlink() and not top.is_symlink() and not top.exists():
        return "no boot JARs restored"
    if (home / ".sbt").is_symlink() or top.is_symlink() or not top.is_dir():
        return discard(f"{BOOT} is not a directory")
    kept, removed = 0, 0
    for path in sorted(top.rglob("*")):
        name = path.relative_to(home).as_posix()
        if path.is_symlink() or not (path.is_dir() or path.is_file()):
            return discard(f"{name} is not a regular file or directory")
        if path.is_dir():
            continue
        if name not in pins:
            path.unlink()
            removed += 1
        elif digest(path) != pins[name]:
            return discard(f"{name} differs from its pinned SHA-256")
        else:
            kept += 1
    if kept and kept != len(pins):
        return discard(f"{len(pins) - kept} pinned boot JAR(s) missing")
    return f"{kept} boot JAR(s) match {PINS.relative_to(ROOT)}, {removed} unpinned file(s) removed"


def fetch(logs: Path, attempts: int = ATTEMPTS, backoff: float = BACKOFF, sbt: str = "sbt",
          tree: Path | None = None, limit: float = ATTEMPT_LIMIT, budget: float = BUDGET, *,
          home: Path | None = None, deadline: Path | None = None, pins: dict[str, str] | None = None,
          shortest: float = SHORTEST, run: Run = attempt, clock: Callable[[], float] = time.time,
          sleep: Callable[[float], None] = time.sleep) -> int:
    """0 resolved; 1 not resolved within the attempts and the shared deadline.

    With `home`, the job's home whose boot JARs the workflow restored, they are checked first; without it, as on
    a developer's machine, nothing there is read or removed."""
    tree = source() if tree is None else tree
    until = deadline_at(deadline, budget, clock)
    if home is not None:
        print(f"Scala dependencies: {admit(home, boot_pins() if pins is None else pins)}", flush=True)
    return retried("Scala dependencies", [sbt, "-batch", *TASKS], tree, logs, "attempt-", until,
                   attempts=attempts, backoff=backoff, limit=limit, shortest=shortest, run=run, clock=clock,
                   sleep=sleep)


#: A stand-in sbt for the self-test: each run reads its scripted outcome from the next line of `plan`.
FAKE_SBT = """#!/usr/bin/env bash
plan="$(dirname "$0")/plan"; n="$(dirname "$0")/runs"
count=$(( $(cat "$n" 2>/dev/null || echo 0) + 1 )); echo "$count" > "$n"
case "$(sed -n "${count}p" "$plan")" in
  ok)    echo "[success] Total time: 1 s"; exit 0 ;;
  429)   echo "[error] download error: Caught java.io.IOException: Server returned HTTP response code: 429"
         echo "[error] (update) sbt.librarymanagement.ResolveException: Error downloading x:y:1"; exit 1 ;;
  setting)
         echo "[error] java.lang.RuntimeException: Connection refused by configuration check"
         echo "[error] Project loading failed: (r)etry, (q)uit, (l)ast, or (i)gnore?"; exit 1 ;;
  compile)
         echo "[info] compiling 1 Scala source to /p/project/target/scala-2.12/sbt-1.0/classes ..."
         echo "[error] /p/project/Defs.scala:429:28: type mismatch;"
         echo "[error] (Compile / compileIncremental) Compilation failed"; exit 1 ;;
  stall) echo "[info] [launcher] getting org.scala-sbt sbt 1.10.0  (this may take some time)..."; exec sleep 30 ;;
esac
exit 3
"""
#: A stand-in curl: the same plan, writing the file named after -o.
FAKE_CURL = """#!/usr/bin/env bash
plan="$(dirname "$0")/plan"; n="$(dirname "$0")/runs"
count=$(( $(cat "$n" 2>/dev/null || echo 0) + 1 )); echo "$count" > "$n"
out=""; while [ $# -gt 0 ]; do [ "$1" = "-o" ] && out="$2"; shift; done
case "$(sed -n "${count}p" "$plan")" in
  ok)    printf 'sbt release' > "$out"; exit 0 ;;
  bad)   printf 'not the sbt release' > "$out"; exit 0 ;;
  dns)   echo "curl: (6) Could not resolve host: github.com" >&2; exit 6 ;;
  stall) printf 'sbt' > "$out"; exec sleep 30 ;;
esac
exit 3
"""
RELEASE = hashlib.sha256(b"sbt release").hexdigest()


def selftest() -> int:
    """Each outcome of both steps, against a scripted sbt and curl; the deadline and the boot pins included."""
    import tempfile
    checks = failures = 0

    def verdict(label: str, ok: bool, detail: str) -> None:
        """Count and print one check."""
        nonlocal checks, failures
        checks += 1
        failures += not ok
        print(f"  [{'ok' if ok else 'FAIL'}] {label}: {detail}")

    def scripted(script: str, plan: list[str], call: Callable[[Path, Path], int]) -> tuple[int, int, list[str]]:
        """Run one step against a scripted tool: its exit code, how often the tool ran, and the logs kept."""
        with tempfile.TemporaryDirectory() as scratch:
            base = Path(scratch)
            fake = base / "tool"
            fake.write_text(script)
            fake.chmod(0o755)
            (base / "plan").write_text("\n".join(plan) + "\n")
            got = call(base, fake)
            ran = int((base / "runs").read_text()) if (base / "runs").is_file() else 0
            kept = sorted(path.name for path in (base / "logs").iterdir()) if (base / "logs").is_dir() else []
        return got, ran, kept

    def check(label: str, plan: list[str], want: int, runs: int, **options: float) -> None:
        """One scripted fetch: its exit code, how often sbt ran and the log each attempt kept."""
        got, ran, kept = scripted(FAKE_SBT, plan, lambda base, fake: fetch(
            base / "logs", sbt=str(fake), tree=base, backoff=0, home=base / "home", pins={}, **options))
        ok = (got, ran, kept) == (want, runs, [f"attempt-{n}.log" for n in range(1, runs + 1)])
        verdict(label, ok, f"exit {got} after {ran} run(s), logs {kept}")

    check("a warm or reachable repository resolves on the first attempt", ["ok"], 0, 1)
    check("a 429 then a success resolves on the second attempt", ["429", "ok"], 0, 2)
    check("a 429 on every attempt fails after exactly three", ["429", "429", "429", "ok"], 1, 3)
    check("a build-definition error is retried like any failure and then fails", ["compile"] * 4, 1, 3)
    check("a setting that prints a transport phrase is an ordinary failure", ["setting"] * 4, 1, 3)
    check("a stalled attempt is killed at its limit and retried", ["stall", "ok"], 0, 2, limit=1, shortest=1)
    check("a stall is killed at the shared deadline, before its own limit", ["stall", "ok"], 1, 1,
          budget=2, shortest=1)
    try:
        fetch(Path("/nonexistent"), attempts=ATTEMPTS + 1, tree=Path("/nonexistent"))
    except ValueError:
        verdict(f"more than {ATTEMPTS} attempts", True, "refused")
    else:
        verdict(f"more than {ATTEMPTS} attempts", False, "accepted")
    archive_controls(verdict, scripted)
    schedule_controls(verdict)
    boot_controls(verdict)
    workflow_controls(verdict)
    print(f"ci_scala_deps selftest: {checks} checks: {checks - failures} PASS, {failures} FAIL")
    return 1 if failures else 0


def archive_controls(verdict: Callable[[str, bool, str], None], scripted: Callable) -> None:
    """The sbt archive: a matching restore is kept, anything else is downloaded again, under the same rules."""

    def check(label: str, plan: list[str], want: int, runs: int, restored: bytes | None = None,
              **options: float) -> None:
        """One scripted archive step: exit code, curl runs, and what is left in the archive folder."""
        left: list[str] = []

        def call(base: Path, fake: Path) -> int:
            """Plant the restored folder, run the step, and list the folder."""
            folder = (base / "home" / ARCHIVE).parent
            folder.mkdir(parents=True)
            (folder / "planted.sbt").write_text("planted")
            if restored is not None:
                (base / "home" / ARCHIVE).write_bytes(restored)
            got = archive(base / "home", base / "logs", base / "deadline", sha256=RELEASE, curl=str(fake),
                          backoff=0, **options)
            left.extend(sorted(path.name for path in folder.iterdir()))
            return got

        got, ran, _ = scripted(FAKE_CURL, plan, call)
        name = Path(ARCHIVE).name
        ok = (got, ran, left) == (want, runs, [name] if want == 0 else [])
        verdict(label, ok, f"exit {got} after {ran} curl run(s), folder {left}")

    check("a restored archive with the pinned SHA-256 is used without a download", ["ok"], 0, 0, b"sbt release")
    check("a restored archive that differs is replaced by a download", ["ok"], 0, 1, b"tampered")
    check("a download that differs is retried", ["bad", "ok"], 0, 2)
    check("a DNS failure is retried and the step then fails", ["dns"] * 4, 1, 3)
    check("a stalled transfer is killed at its limit and retried", ["stall", "ok"], 0, 2, limit=1, shortest=1)
    check("a stalled transfer is killed at the shared deadline", ["stall", "ok"], 1, 1, budget=2, shortest=1)


def schedule_controls(verdict: Callable[[str, bool, str], None]) -> None:
    """Both steps on a simulated clock at the production limits: one deadline holds every attempt of both."""
    import tempfile
    now = [0.0]
    limits: list[float] = []

    def stalled(command: list[str], cwd: Path, log: Path, limit: float) -> tuple[int, str]:
        """An attempt that stalls until its limit kills it."""
        limits.append(limit)
        now[0] += limit
        log.write_text("stalled\n")
        return KILLED, log.read_text()

    def quick(seconds: float) -> Run:
        """An attempt that succeeds after `seconds`."""
        def done(command: list[str], cwd: Path, log: Path, limit: float) -> tuple[int, str]:
            now[0] += seconds
            log.write_text("done\n")
            return 0, log.read_text()
        return done

    def pause(seconds: float) -> None:
        """Backoff on the simulated clock."""
        now[0] += seconds

    timing = {"clock": lambda: now[0], "sleep": pause}
    with tempfile.TemporaryDirectory() as scratch:
        base = Path(scratch)
        got = fetch(base / "logs", tree=base, deadline=base / "deadline", run=stalled, **timing)
    verdict("three stalled fetches at the production limits", got == 1 and limits == [ATTEMPT_LIMIT] * ATTEMPTS
            and now[0] <= BUDGET, f"exit {got}, limits {limits}, {now[0]:.0f} s of a {BUDGET} s deadline")
    now[0], limits[:] = 0.0, []
    with tempfile.TemporaryDirectory() as scratch:
        base = Path(scratch)
        first = archive(base / "home", base / "logs", base / "deadline", run=stalled, **timing)
        second = fetch(base / "logs", tree=base, deadline=base / "deadline", run=quick(1), **timing)
    verdict("an archive that stalls three times leaves the fetch no time", (first, second) == (1, 1)
            and limits == [ATTEMPT_LIMIT] * ATTEMPTS and now[0] <= BUDGET,
            f"exits {first}, {second}, limits {limits}, {now[0]:.0f} s of a {BUDGET} s deadline")
    def downloaded(command: list[str], cwd: Path, log: Path, limit: float) -> tuple[int, str]:
        """A download of the scripted release that takes 100 s."""
        Path(command[command.index("-o") + 1]).write_bytes(b"sbt release")
        return quick(100)(command, cwd, log, limit)

    now[0], limits[:] = 0.0, []
    with tempfile.TemporaryDirectory() as scratch:
        base = Path(scratch)
        first = archive(base / "home", base / "logs", base / "deadline", sha256=RELEASE, run=downloaded, **timing)
        second = fetch(base / "logs", tree=base, deadline=base / "deadline", run=stalled, **timing)
    verdict("the fetch after a 100 s archive download gets what is left of the same deadline",
            (first, second) == (0, 1) and limits == [ATTEMPT_LIMIT, ATTEMPT_LIMIT, BUDGET - 100 - 2 * ATTEMPT_LIMIT
                                                     - 3 * BACKOFF] and now[0] <= BUDGET,
            f"exits {first}, {second}, fetch limits {limits}, {now[0]:.0f} s of a {BUDGET} s deadline")


def boot_controls(verdict: Callable[[str, bool, str], None]) -> None:
    """Restored boot JARs are trusted only against the repository's digests, never against one in the cache."""
    import tempfile
    jar = ".sbt/boot/scala-2.12.19/org.scala-sbt/sbt/1.10.0/sbt-1.10.0.jar"
    library = ".sbt/boot/scala-2.12.19/lib/scala-library.jar"
    pins = {jar: hashlib.sha256(b"sbt").hexdigest(), library: hashlib.sha256(b"library").hexdigest()}

    def restored(base: Path) -> Path:
        """A home holding the pinned JARs, as a successful job saved them, with the launcher's lock and log."""
        home = base / "home"
        for name, body in ((jar, b"sbt"), (library, b"library"), (".sbt/boot/sbt.boot.lock", b""),
                           (".sbt/boot/update.log", b"log")):
            (home / name).parent.mkdir(parents=True, exist_ok=True)
            (home / name).write_bytes(body)
        return home

    with tempfile.TemporaryDirectory() as scratch:
        home = restored(Path(scratch))
        bridge = home / ".sbt/boot/scala-2.12.19/org.scala-sbt/sbt/1.10.0/compiler-bridge-bin.jar"
        bridge.write_bytes(b"compiled later")
        said = admit(home, pins)
        verdict("a file the pins do not name is removed; the pinned JARs are kept", not bridge.exists()
                and (home / jar).read_bytes() == b"sbt" and not (home / ".sbt/boot/sbt.boot.lock").exists(), said)
    with tempfile.TemporaryDirectory() as scratch:
        home = restored(Path(scratch))
        (home / library).write_bytes(b"library with a planted resource")
        seal = home / ".cache/milan-sbt/scala-deps.seal.json"
        seal.parent.mkdir(parents=True)
        seal.write_text(json.dumps({"schema": 1, "files": {library: digest(home / library)}}))
        said = admit(home, pins)
        verdict("an altered JAR is discarded even beside a cache-held digest that matches it",
                not (home / BOOT).exists(), said)
    with tempfile.TemporaryDirectory() as scratch:
        home = restored(Path(scratch))
        (home / jar).unlink()
        said = admit(home, pins)
        verdict("an incomplete pinned set is discarded", not (home / BOOT).exists(), said)
    with tempfile.TemporaryDirectory() as scratch:
        home = restored(Path(scratch))
        (home / ".sbt/boot/link").symlink_to(Path(scratch))
        said = admit(home, pins)
        verdict("a restored symbolic link discards the boot JARs", not (home / BOOT).exists()
                and Path(scratch).is_dir(), said)
    with tempfile.TemporaryDirectory() as scratch:
        said = admit(Path(scratch), pins)
        verdict("nothing restored", said == "no boot JARs restored", said)
    real = boot_pins()
    verdict("the repository pins the boot JARs of sbt 1.10.0 and its Scala library", any(
        name.startswith(".sbt/boot/scala-2.12.19/org.scala-sbt/sbt/1.10.0/") for name in real)
        and ".sbt/boot/scala-2.12.19/lib/scala-library.jar" in real, f"{len(real)} pinned boot JAR(s)")


def workflow_controls(verdict: Callable[[str, bool, str], None]) -> None:
    """The workflow caches CACHE_PATHS exactly, and checks the archive against the same pinned SHA-256."""
    import yaml
    template = yaml.safe_load((ROOT / ".github/ci-templates/elaborate.yml").read_text())
    steps = [step for job in template["jobs"].values() for step in job.get("steps", [])]
    paths = [tuple(step["with"]["path"].split()) for step in steps if step.get("name") == CACHE_STEP]
    verdict("the cache holds only what repository digests cover", paths == [CACHE_PATHS] and not any(
        path in ("~/.sbt", "~/.ivy2", "~/.sbt/1.0", "~/.cache/coursier") for path in CACHE_PATHS),
        f"cached {paths}")
    install = [step.get("run", "") for step in steps if step.get("name") == "Install sbt"]
    verdict("Install sbt checks the archive this file downloads", len(install) == 1
            and f'"{ARCHIVE_SHA256}  $archive"' in install[0] and f'archive="$HOME/{ARCHIVE}"' in install[0],
            "one Install sbt step" if len(install) == 1 else f"{len(install)} Install sbt steps")


def main() -> int:
    """Print the cache pin, download the archive or the dependencies, or prove both steps' outcomes."""
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="operation", required=True)
    sub.add_parser("key", help="print pin=<VexiiRiscv revision> for $GITHUB_OUTPUT")
    for operation in ("archive", "fetch"):
        run = sub.add_parser(operation)
        run.add_argument("--logs", type=Path, required=True)
        run.add_argument("--deadline", type=Path,
                         help="the shared deadline: read if the first step wrote it, else started and written")
        run.add_argument("--home", type=Path, required=operation == "archive",
                         help="the home whose restored cache is checked before use")
    sub.add_parser("selftest")
    args = parser.parse_args()
    try:
        if args.operation == "key":
            print("pin=" + pin())
            return 0
        if args.operation == "selftest":
            return selftest()
        if args.operation == "archive":
            return archive(args.home, args.logs, args.deadline)
        return fetch(args.logs, home=args.home, deadline=args.deadline)
    except (OSError, ValueError, KeyError, ImportError, SystemExit) as exc:
        print(f"Scala dependencies refused: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
