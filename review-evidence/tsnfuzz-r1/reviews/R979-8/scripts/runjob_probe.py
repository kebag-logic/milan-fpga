#!/usr/bin/env python3
"""Probe fuzz/run_job.sh's exit statuses and stop contract (docs/FUZZING.md, Stops).

Usage: runjob_probe.py CHECKOUT WORK_ROOT [CASE ...]
  CHECKOUT   a tsn-c-stack checkout at the reviewed head (read only)
  WORK_ROOT  an empty scratch directory outside the checkout; every case gets
             its own FUZZ_WORK below it, except where a case says otherwise
  CASE       case names to run; default all

Each case starts the job in a session of its own, so that every process the
job leaves behind can be found by its session ID after the job has exited.
Prints one line per check: PASS or FAIL, the case and what was observed.
Exits 0 when every check passed, 1 otherwise.
"""
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

results = []


def record(ok, case, what):
    results.append(ok)
    print(f"{'PASS' if ok else 'FAIL'} {case}: {what}", flush=True)


def survivors(session):
    """Commands of the live processes whose session ID is `session`."""
    found = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            stat = (entry / "stat").read_text()
        except OSError:
            continue
        fields = stat.rsplit(")", 1)[1].split()
        # fields[0] is the state, fields[3] the session ID (proc(5)).
        if int(fields[3]) == session and fields[0] != "Z":
            found.append(stat.split("(", 1)[1].rsplit(")", 1)[0])
    return found


def start(checkout, work, args, ignore_sigint=False, prefix=(), stderr=subprocess.PIPE):
    """Start run_job.sh in its own session; SIGINT default unless ignore_sigint."""
    def child_setup():
        signal.signal(signal.SIGINT, signal.SIG_IGN if ignore_sigint else signal.SIG_DFL)
    env = dict(os.environ, FUZZ_WORK=str(work))
    return subprocess.Popen([*prefix, str(checkout / "fuzz" / "run_job.sh"), *args], env=env, cwd=checkout,
                            start_new_session=True, preexec_fn=child_setup, stdout=subprocess.DEVNULL,
                            stderr=stderr, text=True)


def finish(job, limit=120):
    """(exit status, standard error, survivors at exit, survivors 1 s later)."""
    try:
        _, err = job.communicate(timeout=limit)
    except subprocess.TimeoutExpired:
        os.killpg(job.pid, signal.SIGKILL)
        _, err = job.communicate()
        return "hung", err, [], []
    at_exit = survivors(job.pid)
    time.sleep(1.0)
    return job.returncode, err or "", at_exit, survivors(job.pid)


def wait_for_fuzzer(work, harness, seed, limit=120):
    """Wait until libFuzzer has loaded the corpus: its log shows INITED."""
    log = work / "logs" / f"{harness}-{seed}.log"
    deadline = time.time() + limit
    while time.time() < deadline:
        if log.exists() and "INITED" in log.read_text(errors="replace"):
            return True
        time.sleep(0.1)
    return False


def case_usage(checkout, root):
    inside = checkout / "build-probe-fuzz-work"
    link = root / "link-into-checkout"
    link.symlink_to(checkout)
    cases = {
        "no arguments": ([], root / "u"),
        "unknown harness": (["aecp", "1", "5"], root / "u"),
        "seed 0": (["adp", "0", "5"], root / "u"),
        "seconds 0": (["adp", "1", "0"], root / "u"),
        "seed with a sign": (["adp", "-1", "5"], root / "u"),
        "four arguments": (["adp", "1", "5", "x"], root / "u"),
        "FUZZ_WORK inside the checkout": (["adp", "1", "5"], inside),
        "FUZZ_WORK is the checkout": (["adp", "1", "5"], checkout),
        "FUZZ_WORK inside through a symlink": (["adp", "1", "5"], link / "build-probe-fuzz-work"),
    }
    for name, (args, work) in cases.items():
        status, err, _, _ = finish(start(checkout, work, args))
        record(status == 2 and err.strip() != "", "usage", f"{name}: status {status}, stderr {err.strip()!r}")
    record(not inside.exists(), "usage", "nothing was created inside the checkout")
    empty = dict(os.environ)
    empty.pop("FUZZ_WORK", None)
    done = subprocess.run([str(checkout / "fuzz" / "run_job.sh"), "adp", "1", "5"], env=empty, cwd=checkout,
                          capture_output=True, text=True)
    record(done.returncode == 2, "usage", f"FUZZ_WORK unset: status {done.returncode}, stderr {done.stderr.strip()!r}")
    closed = subprocess.run(f"{checkout}/fuzz/run_job.sh aecp 1 5 2>&-", shell=True, env=empty, cwd=checkout)
    record(closed.returncode == 3, "usage", f"usage error with standard error closed: status {closed.returncode}")


def case_clean(checkout, root):
    """Four concurrent 10 s jobs on one fresh FUZZ_WORK, then a restart of one."""
    work = root / "clean"
    jobs = {h: start(checkout, work, [h, "3", "10"]) for h in ("adp", "acmp", "acmp_adp", "maap")}
    for harness, job in jobs.items():
        status, err, at_exit, later = finish(job, 600)
        log = (work / "logs" / f"{harness}-3.log").read_text(errors="replace")
        artifacts = sorted(p.name for p in (work / "artifacts" / harness).iterdir())
        record(status == 0 and not later, "clean", f"{harness}: status {status}, survivors {later}, "
               f"artifacts {artifacts}, stderr {err.strip()!r}, headers {log.count('=== ')}, "
               f"Done lines {log.count('Done ')}")
    status, _, _, _ = finish(start(checkout, work, ["adp", "3", "5"]), 600)
    log = (work / "logs" / "adp-3.log").read_text(errors="replace")
    record(status == 0 and log.count("=== ") == 2, "clean", f"restart appends: status {status}, "
           f"headers {log.count('=== ')}")


def stop_case(checkout, work, name, send, expect=5, ignore_sigint=False, harness="adp"):
    job = start(checkout, work, [harness, "5", "300"], ignore_sigint=ignore_sigint)
    if not wait_for_fuzzer(work, harness, 5):
        record(False, name, "libFuzzer never started")
        os.killpg(job.pid, signal.SIGKILL)
        return
    # The log may hold INITED lines of earlier cases: let this run start too.
    time.sleep(2.0)
    send(job)
    status, err, at_exit, later = finish(job)
    record(status == expect and not at_exit, name, f"status {status}, survivors at exit {at_exit}, "
           f"1 s later {later}, stderr {err.strip()!r}")


def case_stops(checkout, root):
    work = root / "clean"
    stop_case(checkout, work, "SIGTERM to the script", lambda j: os.kill(j.pid, signal.SIGTERM))
    stop_case(checkout, work, "SIGTERM to the process group", lambda j: os.killpg(j.pid, signal.SIGTERM))
    stop_case(checkout, work, "SIGINT to the script", lambda j: os.kill(j.pid, signal.SIGINT))
    stop_case(checkout, work, "SIGINT to the process group", lambda j: os.killpg(j.pid, signal.SIGINT))

    def ignored_then_term(job):
        os.kill(job.pid, signal.SIGINT)
        time.sleep(1.0)
        record(job.poll() is None, "SIGINT ignored at start", "the job runs on after SIGINT to the script")
        os.kill(job.pid, signal.SIGTERM)
    stop_case(checkout, work, "SIGINT ignored at start, then SIGTERM", ignored_then_term, ignore_sigint=True)

    # A foreign finding of another job on this harness must not change a stop.
    foreign = work / "artifacts" / "adp" / "9-1-1-crash-0000"
    foreign.write_bytes(b"")
    stop_case(checkout, work, "stop beside another job's crash input", lambda j: os.kill(j.pid, signal.SIGTERM))
    foreign.unlink()


def case_setup_stops(checkout, root):
    """Stops while the job waits for the lock, and while it builds."""
    work = root / "clean"
    holder = subprocess.Popen(["flock", str(work / "build.lock"), "sleep", "30"])
    time.sleep(0.5)
    for name, signum, group in (("SIGTERM waiting for the lock", signal.SIGTERM, False),
                                ("SIGINT to the group waiting for the lock", signal.SIGINT, True)):
        job = start(checkout, work, ["adp", "6", "300"])
        time.sleep(1.0)
        (os.killpg if group else os.kill)(job.pid, signum)
        status, err, at_exit, later = finish(job)
        record(status == 5 and not at_exit, name, f"status {status}, survivors at exit {at_exit}, "
               f"1 s later {later}, stderr {err.strip()!r}")
    holder.kill()
    holder.wait()

    for delay in (0.3, 1.0, 2.0, 3.5):
        work = root / f"build-stop-{delay}"
        job = start(checkout, work, ["maap", "7", "300"])
        time.sleep(delay)
        os.kill(job.pid, signal.SIGTERM)
        status, err, at_exit, later = finish(job)
        built = sorted(p.name for p in (work / "build").glob("*") if p.is_file()) if (work / "build").exists() else []
        record(status == 5, f"SIGTERM {delay} s into a fresh build", f"status {status}, survivors at exit "
               f"{at_exit}, 1 s later {later}, stderr {err.strip()!r}, build files {built}")
        record(not at_exit, f"SIGTERM {delay} s into a fresh build", f"no process outlives the job: {at_exit}")
        status, err, _, _ = finish(start(checkout, work, ["maap", "7", "5"]), 600)
        record(status == 0, f"restart after the stop at {delay} s", f"status {status}, stderr {err.strip()!r}")


def case_timeout(checkout, root):
    work = root / "clean"
    job = start(checkout, work, ["acmp", "8", "300"], prefix=("timeout", "8"))
    status, err, at_exit, later = finish(job)
    record(status == 124 and not later, "under timeout(1)", f"status {status}, survivors at exit {at_exit}, "
           f"1 s later {later}, stderr {err.strip()!r}")


def case_failures(checkout, root):
    work = root / "failures"
    work.mkdir()
    (work / "logs").write_text("a file where the log directory belongs\n")
    status, err, _, _ = finish(start(checkout, work, ["adp", "1", "5"]))
    record(status == 3, "set -e failure outside the classification", f"status {status}, stderr {err.strip()!r}")


CASES = {"usage": case_usage, "clean": case_clean, "stops": case_stops, "setup_stops": case_setup_stops,
         "timeout": case_timeout, "failures": case_failures}


def main(argv):
    if len(argv) < 3:
        print(__doc__, file=sys.stderr)
        return 2
    checkout = Path(argv[1]).resolve()
    root = Path(argv[2]).resolve()
    root.mkdir(parents=True, exist_ok=True)
    for name in argv[3:] or CASES:
        CASES[name](checkout, root)
    print(f"{results.count(True)} passed, {results.count(False)} failed")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
