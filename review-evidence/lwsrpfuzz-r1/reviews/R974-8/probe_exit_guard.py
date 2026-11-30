#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
#
# Reviewer probe of fuzz/run_job.sh's exit-status guard (EXIT trap) and of the
# stop-contract sentence "Without a writable standard error, a usage error or a
# stop exits 3" (doc/fuzzing.md, Stops, C6).
#
# Usage: python3 -I probe_exit_guard.py CHECKOUT SCRATCH
#   CHECKOUT  an exported copy of the reviewed tree (never the review clone)
#   SCRATCH   an empty disposable directory; FUZZ_WORK trees are made in it
#
# Each case prints one line: ID, what it does, the expected and the observed
# status. A negative observed status is death by that signal number.
# Standard-error kinds: "ok" a pipe that is read, "closed" fd 2 closed,
# "full" /dev/full, "epipe-dfl" a pipe with no reader and SIGPIPE at its
# default action, "epipe-ign" the same pipe with SIGPIPE ignored.
import os
import signal
import subprocess
import sys
import time

checkout, scratch = sys.argv[1], sys.argv[2]
job = os.path.join(checkout, "fuzz", "run_job.sh")


def spawn(args, work, stderr_kind, ignore_pipe=False):
    env = dict(os.environ, FUZZ_WORK=work)
    pass_fds = ()
    read_end = None
    if stderr_kind == "ok":
        err = subprocess.PIPE
    elif stderr_kind == "full":
        err = open("/dev/full", "wb")
    elif stderr_kind == "closed":
        err = subprocess.DEVNULL  # replaced by a close in preexec below
    else:
        read_end, write_end = os.pipe()
        os.close(read_end)  # no reader: a write raises SIGPIPE or EPIPE
        err = write_end

    def preexec():
        if ignore_pipe:
            signal.signal(signal.SIGPIPE, signal.SIG_IGN)
        else:
            signal.signal(signal.SIGPIPE, signal.SIG_DFL)
        if stderr_kind == "closed":
            os.close(2)

    p = subprocess.Popen([job] + args, env=env, stdout=subprocess.DEVNULL, stderr=err,
                         preexec_fn=preexec, restore_signals=False, pass_fds=pass_fds)
    if isinstance(err, int) and err > 2:
        os.close(err)
    return p


def finish(p):
    out = p.communicate()[1]
    return p.returncode, (out or b"").decode(errors="replace").strip().splitlines()[-1:] or [""]


def report(case, what, expected, rc, note=""):
    verdict = "as expected" if rc == expected else "DIFFERS"
    print(f"{case}\t{what}\texpected {expected}\tobserved {rc}\t{verdict}\t{note}", flush=True)


warm = os.path.join(scratch, "warm")
# W0: warm the default build so later cases measure the script, not a build.
p = spawn(["mrpdu", "3", "2"], warm, "ok")
rc, last = finish(p)
report("W0", "warm-up 2 s default mrpdu job", 0, rc, last[0])

# Usage errors with each standard-error kind.
for kind, exp in (("ok", 2), ("closed", 3), ("full", 3), ("epipe-ign", 3), ("epipe-dfl", 3)):
    p = spawn(["nosuch", "1"], warm, kind.split("-")[0] if kind in ("ok", "closed", "full") else "epipe",
              ignore_pipe=(kind == "epipe-ign"))
    rc, _ = finish(p)
    report(f"U-{kind}", "usage error, stderr " + kind, exp, rc)

# A setup failure (FUZZ_WORK names a regular file): status 3, not 1.
plain = os.path.join(scratch, "plainfile")
open(plain, "w").close()
p = spawn(["mrpdu", "1", "2"], plain, "ok")
rc, last = finish(p)
report("E1", "FUZZ_WORK is a regular file", 3, rc, last[0])
for kind, ign in (("closed", False), ("epipe", True), ("epipe", False)):
    p = spawn(["mrpdu", "1", "2"], plain, kind, ignore_pipe=ign)
    rc, _ = finish(p)
    report(f"E1-{kind}{'-ign' if ign else ''}", f"as E1, stderr {kind}{' (SIGPIPE ignored)' if ign else ''}", 3, rc)


def stop_case(case, kind, ignore_pipe, seed):
    p = spawn(["mrpdu", str(seed), "120"], warm, kind, ignore_pipe=ignore_pipe)
    log = os.path.join(warm, "logs", f"default-mrpdu-{seed}.log")
    deadline = time.time() + 60
    while time.time() < deadline:
        if os.path.exists(log) and b"INITED" in open(log, "rb").read():
            break
        time.sleep(0.2)
    time.sleep(1)
    os.kill(p.pid, signal.SIGTERM)
    rc, _ = finish(p)
    report(case, f"SIGTERM while libFuzzer runs, stderr {kind}{' (SIGPIPE ignored)' if ignore_pipe else ''}",
           5 if kind == "ok" else 3, rc)


stop_case("K5", "ok", False, 11)
stop_case("K5-closed", "closed", False, 12)
stop_case("K5-epipe-ign", "epipe", True, 13)
stop_case("K5-epipe-dfl", "epipe", False, 14)
