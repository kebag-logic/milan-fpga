#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The harness the sim_pool.py tests share: fake legs, a Scenario that runs the real runner on them, and its
environment (#517, #720).

test_sim_pool.py's arms and test_sim_pool_backpressure.py's controls import it. A Scenario is one fresh
directory holding fake legs, the FIFOs that hold them and the runner's captures. scenario() tears it down
however an arm ends, and end_on_sigterm() makes a time bound's SIGTERM run that teardown. clean_env() is the
environment every runner and every make starts with: this process's, less what belongs to the caller and not
to the test.

Run locally with scripts/run_sim_pool_tests.sh.
"""

import contextlib
import ctypes
import json
import os
import select
import signal
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path

HERE = Path(__file__).resolve().parent
RUNNER = HERE / "sim_pool.py"
#: The caller's state no runner or make started here may inherit: the frame-dump selection, make's own
#: state, and SIM_JOBS. The CI's `Set CPU-derived job budgets` step exports SIM_JOBS=min(cpus, 4) for the
#: job's own pools. The milan_dp recipe reads the same name as sim_pool.py's #517 ceiling of two, and
#: sim_pool.py refuses 4 (#720). An arm that wants a worker count passes it on the make command line.
INHERITED = ("MILAN_COUNTER_FRAME_OUT", "MAKEFLAGS", "MFLAGS", "MAKELEVEL", "SIM_JOBS")


#: the fake leg every arm runs; a leg's executable imports it with its config
FAKE_LEG = r'''
import fcntl, json, os, resource, signal, subprocess, sys

FRAME_VAR = "MILAN_COUNTER_FRAME_OUT"


def record(path, **fields):
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        os.write(fd, (json.dumps(fields) + "\n").encode())
    finally:
        os.close(fd)


def live_children(ppid):
    """Children of `ppid` that are not zombies, read from /proc."""
    alive = 0
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        try:
            with open("/proc/" + entry + "/stat", "rb") as fh:
                raw = fh.read()
        except OSError:
            continue
        fields = raw[raw.rfind(b")") + 2:].split()
        if int(fields[1]) == ppid and fields[0] != b"Z":
            alive += 1
    return alive


def status(name):
    with open("/proc/self/status") as fh:
        for line in fh:
            if line.startswith(name + ":"):
                return line.split()[1]
    return None


def hold(path):
    """Block until the arm writes a byte or lets go of the FIFO."""
    fd = os.open(path, os.O_RDONLY)
    try:
        os.read(fd, 1)
    finally:
        os.close(fd)


def write_chunks(chunks):
    for stream, text in chunks:
        os.write(1 if stream == "out" else 2, text.encode("latin-1"))


def main(cfg):
    name = cfg["name"]
    ppid = os.getppid()
    siblings = live_children(ppid)
    descendant = None
    if cfg.get("descendant_hold"):
        ready_read, ready_write = os.pipe()
        code = ("import os, sys, json\n"
                "os.write(int(sys.argv[3]), b'r')\n"
                "os.close(int(sys.argv[3]))\n"
                "fd = os.open(sys.argv[1], os.O_RDONLY)\n"
                "os.read(fd, 1)\n"
                "out = os.open(sys.argv[2], os.O_WRONLY | os.O_APPEND)\n"
                "os.write(out, (json.dumps({'event': 'survived', 'pid': os.getpid()})"
                " + chr(10)).encode())\n")
        descendant = subprocess.Popen([sys.executable, "-S", "-c", code,
                                       cfg["descendant_hold"], cfg["ledger"], str(ready_write)],
                                      pass_fds=(ready_write,),
                                      start_new_session=cfg.get("descendant_session", False)).pid
        os.close(ready_write)
        assert os.read(ready_read, 1) == b'r'
        os.close(ready_read)
    environ = dict(os.environ)
    record(cfg["ledger"], event="start", leg=name, pid=os.getpid(), ppid=ppid,
           argv=sys.argv, cwd=os.getcwd(), stdin=os.readlink("/proc/self/fd/0"),
           sid=os.getsid(0), pgid=os.getpgid(0), siblings=siblings,
           sigblk=status("SigBlk"), sigign=status("SigIgn"), environ=environ,
           descendant=descendant)
    shared = None
    if cfg.get("shared"):
        shared = os.open(cfg["shared"], os.O_WRONLY | os.O_CREAT, 0o644)
        try:
            fcntl.flock(shared, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            record(cfg["ledger"], event="contention", leg=name)
            cfg["exit"] = 4
    write_chunks(cfg.get("out", []))
    fd = os.open(cfg["announce"], os.O_WRONLY)
    os.write(fd, (json.dumps({"leg": name, "pid": os.getpid(), "holds": bool(cfg.get("hold")),
                              "descendant": descendant}) + "\n").encode())
    os.close(fd)
    if cfg.get("hold"):
        hold(cfg["hold"])
        record(cfg["ledger"], event="survived" if cfg.get("killed") else "released",
               leg=name, pid=os.getpid())
    if cfg.get("dump") and FRAME_VAR in os.environ:
        try:
            with open(os.environ[FRAME_VAR], "wb") as dump:
                dump.write(name.encode())
        except OSError:
            write_chunks([["out", "  [FAIL] optional reference frame dump\n"]])
            record(cfg["ledger"], event="end", leg=name)
            sys.exit(1)
    write_chunks(cfg.get("after", []))
    record(cfg["ledger"], event="end", leg=name)
    if cfg.get("crash"):
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        os.kill(os.getpid(), getattr(signal, cfg["crash"]))
    sys.exit(cfg.get("exit", 0))
'''


class Scenario:
    """One directory, its fake legs, the FIFOs that hold them, and a runner."""

    def __init__(self, root: Path) -> None:
        """Lay out the ledger, the announcement FIFO and the fake leg module."""
        self.dir = root
        self.ledger = root / "ledger.jsonl"
        self.ledger.touch()
        self.announce = root / "announce.fifo"
        os.mkfifo(self.announce)
        #! Held read-write, so a leg never blocks opening it and a read here
        #! never sees end-of-file between two legs.
        self.announce_fd = os.open(self.announce, os.O_RDWR)
        self.announcements = os.fdopen(os.dup(self.announce_fd), "rb", buffering=0)
        (root / "fake_leg.py").write_text(FAKE_LEG)
        self.holds: dict[str, int] = {}
        self.pidfds: dict[int, int] = {}
        self.runner: subprocess.Popen | None = None
        self.stdout_path = root / "runner.out"
        self.stderr_path = root / "runner.err"

    def hold_fifo(self, name: str) -> str:
        """A FIFO a leg or descendant blocks on until `release(name)`."""
        path = self.dir / f"hold-{name}.fifo"
        os.mkfifo(path)
        self.holds[name] = os.open(path, os.O_RDWR)
        return str(path)

    def leg(self, name: str, **cfg: object) -> str:
        """Write one fake leg executable, ./obj_<name>/V<name>, and return that path."""
        cfg.update(name=name, ledger=str(self.ledger), announce=str(self.announce))
        exe_dir = self.dir / f"obj_{name}"
        exe_dir.mkdir()
        exe = exe_dir / f"V{name}"
        exe.write_text(f"#!{sys.executable} -S\nimport sys\n"
                       f"sys.path.insert(0, {str(self.dir)!r})\n"
                       f"import fake_leg\nfake_leg.main({cfg!r})\n")
        exe.chmod(0o755)
        return f"./obj_{name}/V{name}"

    def start(self, args: list[str], env: dict[str, str],
              ignore: tuple[signal.Signals, ...] = ()) -> None:
        """Start the runner here, stdout and stderr to files so it never blocks,
        with every interrupt at its default unless `ignore` names it, and
        nothing blocked: the state make hands a recipe line."""

        def signal_state() -> None:
            """Runs in the runner's process before it execs."""
            for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
                signal.signal(sig, signal.SIG_IGN if sig in ignore else signal.SIG_DFL)
            signal.pthread_sigmask(signal.SIG_SETMASK, set())

        with self.stdout_path.open("wb") as out, self.stderr_path.open("wb") as err:
            self.runner = subprocess.Popen(
                [sys.executable, str(RUNNER), *args], cwd=self.dir, env=env,
                stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                preexec_fn=signal_state)

    def next_start(self) -> dict:
        """Block until the next leg announces itself, or fail by name when the runner ends first: the FIFO is
        held open here, so a read alone never sees end-of-file (#720). A pidfd is kept on the leg when it holds,
        and on its descendant, which always holds: both are then alive, so the pid cannot have been reused."""
        self.wait_for_announcement()
        news = json.loads(self.announcements.readline())
        alive = [news["descendant"]] if news["descendant"] is not None else []
        if news["holds"]:
            alive.append(news["pid"])
        for pid in alive:
            self.pidfds[pid] = os.pidfd_open(pid)
        return news

    def wait_for_announcement(self) -> None:
        """Return once an announcement can be read; fail, naming the runner's
        status and the end of its stderr, if the runner ends with none pending.
        An announcement is taken first even when both are ready, since a leg
        announces before the runner can reap it."""
        runner_fd = os.pidfd_open(self.runner.pid)
        try:
            poller = select.poll()
            poller.register(self.announcements.fileno(), select.POLLIN)
            poller.register(runner_fd, select.POLLIN)
            ready = {fd for fd, _events in poller.poll()}
        finally:
            os.close(runner_fd)
        if self.announcements.fileno() not in ready:
            status = self.runner.wait()
            stderr = self.stderr_path.read_text(errors="replace")[-2000:] if self.stderr_path.exists() else ""
            raise AssertionError(f"the runner exited with status {status} before the next leg started; "
                                 f"its stderr ends: {stderr!r}")

    def release(self, name: str) -> None:
        """Let one held leg or descendant carry on."""
        os.write(self.holds[name], b"g")

    def runner_children(self) -> int:
        """The runner's children that are alive now, read from /proc."""
        alive = 0
        for entry in os.listdir("/proc"):
            if not entry.isdigit():
                continue
            with contextlib.suppress(OSError):
                raw = Path(f"/proc/{entry}/stat").read_bytes()
                fields = raw[raw.rfind(b")") + 2:].split()
                if int(fields[1]) == self.runner.pid and fields[0] != b"Z":
                    alive += 1
        return alive

    def wait_exit(self, pid: int) -> None:
        """Block until process `pid` (announced earlier) has ended."""
        poller = select.poll()
        poller.register(self.pidfds[pid], select.POLLIN)
        poller.poll()

    def finish(self) -> int:
        """Wait for the runner, let every hold go, wait out every announced
        process, and return the runner's status."""
        status = self.runner.wait()
        # A pidfd gets POLLHUP only after the process is reaped. POLLIN
        # alone accepts zombies, and releasing a leaked child before checking
        # would let it exit by itself and hide the cleanup defect.
        for pid, pidfd in self.pidfds.items():
            poller = select.poll()
            poller.register(pidfd, select.POLLIN | select.POLLHUP)
            events = poller.poll(0)
            assert events and events[0][1] & select.POLLHUP, f"owned PID {pid} survived or was not reaped"
        for fd in self.holds.values():
            os.close(fd)
        self.holds.clear()
        for pid in list(self.pidfds):
            self.wait_exit(pid)
        return status

    def events(self, kind: str | None = None) -> list[dict]:
        """The ledger, optionally only one kind of event."""
        rows = [json.loads(line) for line in self.ledger.read_text().splitlines()]
        return [row for row in rows if kind is None or row["event"] == kind]

    def stdout(self) -> bytes:
        """What the runner printed on stdout."""
        return self.stdout_path.read_bytes()

    def stderr(self) -> str:
        """What the runner printed on stderr."""
        return self.stderr_path.read_text()

    def close(self) -> None:
        """Leave nothing running, whatever an arm did or failed to do."""
        if self.runner is not None and self.runner.poll() is None:
            self.runner.kill()
            self.runner.wait()
        for pidfd in self.pidfds.values():
            with contextlib.suppress(OSError):
                signal.pidfd_send_signal(pidfd, signal.SIGKILL)
        # The test process is also a subreaper, solely for failed fixtures.
        # Assertions run before this cleanup, so this cannot give a broken
        # runner credit for killing or reaping its own descendants.
        while True:
            children = Path(f"/proc/self/task/{os.getpid()}/children").read_text().split()
            if not children:
                break
            for child in children:
                os.kill(int(child), signal.SIGKILL)
            for child in children:
                os.waitpid(int(child), 0)
        for fd in list(self.holds.values()) + list(self.pidfds.values()):
            with contextlib.suppress(OSError):
                os.close(fd)
        self.announcements.close()
        os.close(self.announce_fd)


def end_on_sigterm() -> None:
    """Make the bound's SIGTERM a SystemExit that unwinds through every scenario's close() (#720), which ends
    the runner and its legs: in sessions of their own, they are outside the group `timeout` signals."""
    signal.signal(signal.SIGTERM, lambda signo, _frame: sys.exit(128 + signo))


@contextlib.contextmanager
def scenario() -> Iterator[Scenario]:
    """A Scenario in a fresh directory, torn down however the arm ends."""
    assert ctypes.CDLL(None).prctl(36, 1, 0, 0, 0) == 0, "cannot adopt failed fixture descendants"
    with tempfile.TemporaryDirectory(prefix="sim-pool-test-") as root:
        case = Scenario(Path(root))
        try:
            yield case
        finally:
            # A bound's SIGTERM waits for the teardown, then ends the test through end_on_sigterm().
            blocked = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGTERM})
            try:
                case.close()
            finally:
                signal.pthread_sigmask(signal.SIG_SETMASK, blocked)


def transcript(*parts: tuple[str | None, str, str]) -> bytes:
    """What the recipe printed for each (banner, command, leg bytes) in order."""
    text = ""
    for banner, command, body in parts:
        if banner is not None:
            text += banner + "\n"
        text += command + "\n" + body
    return text.encode("latin-1")


def run_to_end(case: Scenario, args: list[str], env: dict[str, str]) -> int:
    """Start the runner on legs that never hold, and wait for everything."""
    case.start(args, env)
    return case.finish()


def clean_env(**extra: str) -> dict[str, str]:
    """This process's environment without the INHERITED names, plus `extra`."""
    env = {key: value for key, value in os.environ.items() if key not in INHERITED}
    env.update(extra)
    return env
