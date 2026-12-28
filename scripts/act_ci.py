#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Run this repository's GitHub workflows locally at one exact PR head.

The runner is host-side security code. Invoke the copy from a clean trusted
worktree at the live remote tip of the pull request's own base, never the copy
in the pull request being tested. That base must be on an explicit allow-list,
``dev`` or ``dev-soft-core``; any other base is refused. The validation base
is that live tip, resolved once at invocation: only ``refs/heads/<base>`` is
fetched, and a trusted worktree at any other commit, including the other
allowed base's tip, is refused. GitHub's recorded PR base oid is frozen when
the PR is opened, so it never refuses a run: it is printed, it selects which
note is printed, and it is the base SHA in the generated event, because that
payload feeds scope classification and hosted receives the recorded value.
Candidate files
are fetched without credentials into a fresh per-run repository and are only
executed by ``act`` inside unprivileged containers with no Docker socket,
ambient configuration, host secrets, or persistent writable cache.

Typical use, from the candidate worktree::

    python3 -I /path/to/trusted-base/scripts/act_ci.py --pr 268
    python3 -I /path/to/trusted-base/scripts/act_ci.py --pr 268 --workflow rtl-full
    python3 -I /path/to/trusted-base/scripts/act_ci.py --pr 268 --dry-run

``--branch <base> --sha <full>`` replays a commit that was an integration
branch tip as the push that made it, instead of a PR, with every workflow in
full. The SHA must be on the first-parent history of the branch's live tip;
the evidence directory then holds branch-push.json, the record of that
(ref, SHA) pair. The live tip is the validation base, so the trusted runner
is the copy at that tip. ``--drill`` admits a ci-drill/<YYYY-MM-DD> branch
instead, and its record says so::

    python3 -I /path/to/trusted-base/scripts/act_ci.py --branch dev-soft-core --sha <full-sha>

Use ``--sudo`` only on hosts whose Docker socket is unavailable to the current
user. ``--slot N`` (1-63, with ``--sudo``) replays against a Docker daemon this
invocation starts and stops in its own network namespace, so replays in
different slots run side by side; slot 0, the default, is the default local
daemon exactly as before. The environment never selects a daemon: an invoking
environment carrying DOCKER_HOST, DOCKER_CONTEXT or DOCKER_CONFIG is refused::

    python3 -I /path/to/trusted-base/scripts/act_ci.py --pr 268 --sudo --slot 1

Exit 0 means every selected workflow passed; exit 1 means a workflow
failed; exit 2 is a setup, trust-boundary, cleanup, or exact-head refusal.
A handled terminal signal returns ``128 + signum`` only after cleanup; SIGINT
therefore returns 130 and names itself in the final diagnostic.
"""

from __future__ import annotations

import argparse
import ast
import contextlib
import contextvars
import ctypes
import fcntl
import hashlib
import importlib.util
import io
import inspect
import io
import ipaddress
import itertools
import json
import os
import pathlib
import re
import secrets
import shlex
import shutil
import signal
import socket
import socketserver
import stat
import subprocess
import sys
import tempfile
import threading
import textwrap
import time
from dataclasses import dataclass, field, fields, replace
from typing import Callable, Iterable, Iterator, Mapping, Sequence
from unittest import mock


RC_OK, RC_FAILED, RC_REFUSED = 0, 1, 2
ROOT = pathlib.Path(__file__).resolve().parent.parent
# BEGIN EVIDENCE HELPER PINS
EVIDENCE_HELPERS = {
    "ci_local_manifest.py": "5d914692847656d7da6f3e24907c59d6fc0261695fbfa999f2a8dcb1b107b7dd",
    "ci_manifest.py": "b17e183dc920173abc84b38cb6af2eaffee5b609a08b924092010e0f55f7dfa1",
    "ci_workflow_plan.py": "4d98b26611de437e6b1879543fb2ff20d041e1932434af3b991a5f644e08d933",
}
# END EVIDENCE HELPER PINS
DEFAULT_BASE = "dev"
#: The base branches a replayed pull request may target, as an explicit
#: allow-list; a PR on any other base is refused. A run validates against the
#: live tip of the PR's OWN base, read once at invocation, fetches only that
#: ref, and requires the trusted runner to be loaded from that tip, so a
#: worktree at another allowed base's tip is refused like any stale one.
VALIDATION_BASES = ("dev", "dev-soft-core")
#: A CI drill's stand-in integration branch: one dated ref per drill, which
#: only a branch run under --drill may name. Its evidence says so
#: (BranchPush.drill), and never stands for an integration branch.
DRILL_REF_RE = re.compile(r"ci-drill/[0-9]{4}-[0-9]{2}-[0-9]{2}")
#: The structured record of a branch run, written beside ci-manifest.json:
#: which ref the runner looked up, the live tip it read, and the commit and
#: push base it replayed (BranchPush.record).
BRANCH_PUSH_RECORD = "branch-push.json"
BRANCH_PUSH_SCHEMA = "milan-act-ci/branch-push-1"
RUNNER_IMAGE = "catthehacker/ubuntu:full-latest"
#: The literal ``runs-on`` labels a candidate job may name; act maps each one
#: to RUNNER_IMAGE (#784). The workflows pin ``ubuntu-24.04``: hosted
#: ``ubuntu-latest`` moved to the 26.04 image, where the pinned CPython 3.12
#: wheels do not install, so ``ubuntu-latest`` is refused like any other label.
#: act would run a built-in label such as ``ubuntu-latest`` on its own default
#: image and skip any other as an unsupported platform, still exiting 0.
RUNS_ON_LABELS = ("ubuntu-24.04",)
SUPPORTED_ACT_VERSION = (0, 2, 89)
REQUIRED_ACT_BUILD = "0.2.89+milan-ci12"
#: The SHA-256 of the static executable scripts/build_ci_act.py builds as
#: REQUIRED_ACT_BUILD. The version text alone proves nothing about the bytes:
#: any build can print it through `-X main.version`. So the executable is read
#: once and those bytes are hashed; any other bytes are refused before act is
#: invoked, and the run starts only a private copy of the verified bytes.
#: The trusted base's copy of this constant is the anchor.
REQUIRED_ACT_SHA256 = "8cb219c0a70d225e9f8fae152dc57c458e1c1b04a1737b289ea1c7b342164ea5"
SHA_RE = re.compile(r"^[0-9a-f]{40}$")
REPOSITORY_RE = re.compile(
    r"^[A-Za-z0-9](?:[A-Za-z0-9_.-]{0,98}[A-Za-z0-9])?/"
    r"[A-Za-z0-9](?:[A-Za-z0-9_.-]{0,98}[A-Za-z0-9])?$"
)
ACT_VERSION_RE = re.compile(r"\b(\d+)\.(\d+)\.(\d+)\b")
SAFE_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
MAX_WORKFLOW_BYTES = 1024 * 1024
MAX_CHECKED_FILE_BYTES = 4 * 1024 * 1024
MAX_GITMODULES_BYTES = 64 * 1024
DOCKER_ID_RE = re.compile(r"^[0-9a-f]{64}$")
DOCKER_OWNER_LABEL = "org.kebag-logic.milan-act-ci.owner"
#: Each job receives a distinct scheduler affinity: one manager-booked range of
#: its job geometry's width (JobGeometry, #873). Source matrices are
#: materialized as concrete jobs, so the geometry's job limit is global across
#: the selected workflows, without a second nested matrix multiplier.
#: Per-job CPU width -> the booked range widths a job of that width accepts,
#: widest first: sixteen keeps its twelve-CPU fallback, a narrower width has
#: none. The pinned dispatcher accepts sixteen or its MILAN_CI_FALLBACK_CPUS
#: (ci/act/cpu_ranges.go), so it is given the narrowest width listed here.
JOB_CPU_WIDTHS: dict[int, tuple[int, ...]] = {16: (16, 12), 8: (8,), 6: (6,)}
#: The most job containers one replay runs at once (#873).
MAX_CONCURRENT_JOBS = 8
#: The most CPUs one replay's concurrent jobs hold together: the four jobs of
#: sixteen it ran before #873. Jobs times width beyond it over-subscribes CPU.
REPLAY_CPU_LIMIT = 64
BOOKED_CPU_RANGES: contextvars.ContextVar[tuple[str, ...]] = contextvars.ContextVar(
    "booked_cpu_ranges", default=())
#: A job container's memory cap in GiB: the default and the most any geometry
#: gives a job. Swap is included in the same bound; exhaustion fails the replay
#: rather than expanding the host.
MAX_CONTAINER_MEMORY_GIB = 8
#: act 0.2.89's own matrix width when a job names no ``strategy.max-parallel``
#: (pkg/model/workflow.go, Strategy.GetMaxParallel); a job without a matrix
#: runs one container. A fact of the pinned act, like SUPPORTED_ACT_VERSION,
#: not of any workflow.
ACT_DEFAULT_MAX_PARALLEL = 4
#: Read-only auditing includes updates so a later move cannot pass silently.
JOB_CPU_RANGE_EVENTS = ("create", "update", "start", "die", "destroy")
ACT_TOOLCACHE_VOLUME = "act-toolcache"
ACT_TOOLCACHE_TARGET = "/opt/hostedtoolcache"
ACT_TOOLCACHE_SEED_SUFFIX = "-toolcache-seed"
# act 0.2.89 names each job's workspace and environment volumes
# ``act-<workflow>-<job>-<sha256>`` and ``...-env`` from the workflow and
# job names, never from a run token, and removes them only inside its own
# graceful teardown; forced process-group containment bypasses that path.
ACT_JOB_VOLUME_RE = re.compile(
    r"^act-[A-Za-z0-9-]{0,58}[A-Za-z0-9]-[0-9a-f]{64}(?:-env)?$"
)
ACT_JOB_VOLUME_PREFIX_RE = re.compile(r"^act-(?:[A-Za-z0-9]+-)+$")
DOCKER_VOLUME_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
# One attached seed run bounds the daemon-side image copy-up (minutes for a
# multi-gigabyte runner tool cache) plus a possible first-time image pull.
ACT_TOOLCACHE_SEED_TIMEOUT = 30 * 60
DOCKER_COMMAND_TIMEOUT = 30
DOCKER_MUTATION_STABLE_SECONDS = 0.5
RUN_DIRECTORY_RECLAIM_TIMEOUT = 120
HOST_COMMAND_TIMEOUT = 30 * 60
CLEANUP_SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
#: Replay slots (#532). Slot 0 is the default local Docker daemon exactly as
#: it was before slots existed. Every other slot is one Docker daemon this
#: runner starts for a single invocation and stops on every exit, in its own
#: network namespace with its own data-root, exec-root, socket, containerd
#: and address pool. act 0.2.89's global names (``act-toolcache``, job
#: volumes, job containers) are then per daemon, so replays in different
#: slots run side by side and each keeps every ownership, lease and cleanup
#: guarantee this file gives the default daemon.
SLOT_LIMIT = 63
DEFAULT_SLOT_ROOT = pathlib.Path("/var/lib/milan-act-ci")
SLOT_LABEL = "org.kebag-logic.milan-act-ci.slot"
#: What one isolated slot - its daemon, containerd and job containers
#: together - may hold in memory, with no swap beyond it (unit-property size
#: syntax). SLOT_SERVICE_MEMORY_GIB of it is the daemon's and services' share;
#: a job geometry's jobs times its per-job cap must fit the rest (JobGeometry):
#: four eight-GiB job caps, or eight of four GiB, leave four GiB for overhead.
#: A slot that overruns is killed inside its own slice rather than starving the
#: host or a sibling slot. A run with any OOM inside the slice, at this cap or
#: at a job container's geometry cap below it, is refused rather than
#: reported as a verdict (SlotMemory, read from the slice's hierarchical
#: memory.events before teardown). That is all it detects: reclaim at a limit,
#: and an allocation that fails there without an OOM, still yield a verdict,
#: and each slot run prints its peak and how often a limit was hit. Slot 0
#: keeps only the per-container bound it had, with no slice to read.
SLOT_MEMORY_GIB = 36
SLOT_SERVICE_MEMORY_GIB = 4
SLOT_MEMORY_MAX = f"{SLOT_MEMORY_GIB}G"
SLOT_COMMAND_TIMEOUT_SECONDS = 60
#: A slot daemon's start job (until dockerd reports ready) and its stop job
#: (dockerd stops its containers first), bounded by the service manager itself.
SLOT_DAEMON_TIMEOUT_SECONDS = 5 * 60
#: How long a stopped slot unit may take to leave the service manager's unit table.
SLOT_SETTLE_SECONDS = 10
#: The Docker CLI's endpoint selectors. Only ``--slot`` chooses a daemon, so
#: an invoking environment that carries one is refused: never obeyed, and no
#: longer silently dropped either.
INHERITED_DOCKER_VARIABLES = ("DOCKER_CONFIG", "DOCKER_CONTEXT", "DOCKER_HOST")
SLOT_DOCKER_HOST_RE = re.compile(
    r"^unix:///run/milan-act-slot-([1-9][0-9]?)/docker\.sock$"
)
CGROUP_ROOT = pathlib.Path("/sys/fs/cgroup")
#: A host interface name the slot firewall may quote: the 15-character
#: interface-name limit and a conservative alphabet, so a route query can
#: never place anything but a name in the rule.
UPLINK_INTERFACE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,14}$")
#: Every host executable an isolated slot's lifecycle runs; each is resolved
#: before the lock or any mutation, so a missing one refuses a clean host.
SLOT_HOST_TOOLS = (
    "dockerd", "ip", "nft", "nsenter", "pasta", "systemctl", "systemd-run", "touch",
)

WORKFLOWS: dict[str, str] = {
    "docs": ".github/workflows/docs.yml",
    "elaborate": ".github/workflows/elaborate.yml",
    "rtl-fast": ".github/workflows/rtl-fast.yml",
    "rtl-full": ".github/workflows/rtl.yml",
}
TRUSTED_ACTION_USES = frozenset(
    {
        "actions/cache@v4",
        "actions/checkout@v4",
        "actions/download-artifact@v4",
        "actions/setup-python@v5",
        "actions/upload-artifact@v4",
    }
)
#: act 0.2.89's own grammar for a remote `uses:` (newRemoteAction): owner,
#: repository, an optional subpath, and a mandatory ref.
ACTION_REFERENCE_RE = re.compile(r"^([^/@]+)/([^/@]+)(?:/([^@]*))?@(.+)$")
#: act names an action's cache directory after the WHOLE `uses:` string with
#: these characters turned into `-` (safeFilename), so `actions/cache@v4` is
#: read from `actions-cache@v4` and a subpath action keeps its subpath.
ACTION_CACHE_KEY_TRANSLATION = str.maketrans({char: "-" for char in '<>:"/\\|?*'})
TRUSTED_SUBMODULES = (
    (
        "external",
        "external",
        "git@github.com:kebag-logic/fpga-avb-ethernet.git",
    ),
    (
        "third_party/verilog-axis",
        "third_party/verilog-axis",
        "https://github.com/alexforencich/verilog-axis",
    ),
    (
        "protocol-processor",
        "protocol-processor",
        "https://github.com/Mister-M-alt/"
        "protocol-processor-control-plane-avb-milan.git",
    ),
    (
        "gptp-processor",
        "gptp-processor",
        "https://github.com/Mister-M-alt/FPGA-gPTP.git",
    ),
    (
        "third_party/lwSRP",
        "third_party/lwSRP",
        "https://github.com/kebag-logic/lwSRP.git",
    ),
    (
        "third_party/tsn-c-stack",
        "third_party/tsn-c-stack",
        "https://github.com/kebag-logic/tsn-c-stack.git",
    ),
)
REQUIRED_SUBMODULES = tuple(
    path for name, path, _url in TRUSTED_SUBMODULES if name != "external"
)

PR_FIELDS = (
    "number,state,isDraft,baseRefName,baseRefOid,headRefName,headRefOid,"
    "headRepository,headRepositoryOwner,isCrossRepository,url"
)


class Refusal(RuntimeError):
    """An unsafe, ambiguous, stale, or unavailable validation prerequisite."""


class TerminationRequest(BaseException):
    """A terminal signal translated into a cleanup-bearing Python unwind."""

    def __init__(self, signum: int) -> None:
        self.signum = signum
        super().__init__(signal.Signals(signum).name)

    @staticmethod
    @contextlib.contextmanager
    def delivered_after(
        released: Iterable[int], primary: BaseException | None, cleanup: str
    ) -> Iterator[None]:
        """Run `cleanup` inside its caller's hold of the cleanup signals, then deliver one held meanwhile (#730).

        The exit restores `released`, the mask from before the hold, so a
        signal held during the cleanup is raised there and nowhere earlier.
        Round 3's first failure still wins: a `primary` already propagating
        into the cleanup is kept, and the signal is printed beside it.
        Without one the signal propagates with its conventional exit status,
        and a failure of the cleanup itself, which it displaces, is printed
        beside it.
        """
        failure: BaseException | None = None
        try:
            yield
        except BaseException as exc:
            failure = exc
            raise
        finally:
            try:
                signal.pthread_sigmask(signal.SIG_SETMASK, released)
            except BaseException as delivered:
                beside = delivered if primary is not None else failure
                try:
                    if beside is delivered:
                        print(
                            f"act-ci: {cleanup} was interrupted ({type(delivered).__name__}: "
                            f"{delivered}); the failure already propagating is kept",
                            file=sys.stderr,
                            flush=True,
                        )
                    elif beside is not None:
                        print(
                            f"act-ci: {cleanup} also failed: {type(beside).__name__}: {beside}",
                            file=sys.stderr,
                            flush=True,
                        )
                except Exception:
                    # Diagnostics have no authority to replace what propagates.
                    pass
                if primary is None:
                    raise


@dataclass
class _CleanupSignalLatch:
    """Record one cleanup signal without changing masks or dispositions."""

    signum: int | None = None

    def __call__(self, signum: int, _frame: object) -> None:
        if self.signum is not None:
            return
        self.signum = signum
        raise TerminationRequest(signum)


@contextlib.contextmanager
def cleanup_termination_signals() -> Iterator[None]:
    """Make INT/TERM/HUP run cleanup and defer repeats until it completes."""
    watched = CLEANUP_SIGNALS
    previous = {item: signal.getsignal(item) for item in watched}
    request_cleanup = _CleanupSignalLatch()

    for item in watched:
        signal.signal(item, request_cleanup)
    try:
        yield
    finally:
        for item, handler in previous.items():
            signal.signal(item, handler)


@contextlib.contextmanager
def blocked_cleanup_signals() -> Iterator[None]:
    """Defer a first signal that arrives after cleanup has already begun."""
    previous = signal.pthread_sigmask(signal.SIG_BLOCK, CLEANUP_SIGNALS)
    try:
        yield
    finally:
        signal.pthread_sigmask(signal.SIG_SETMASK, previous)


def start_cleanup_safe_thread(thread: threading.Thread) -> None:
    """Start a worker with cleanup signals blocked before it can receive them."""
    previous = signal.pthread_sigmask(signal.SIG_BLOCK, CLEANUP_SIGNALS)
    try:
        thread.start()
    finally:
        signal.pthread_sigmask(signal.SIG_SETMASK, previous)


def start_cleanup_thread_or_refuse(
    thread: threading.Thread, description: str
) -> None:
    """Start a cleanup-safe worker; a start failure is a Refusal naming `description`."""
    try:
        start_cleanup_safe_thread(thread)
    except TerminationRequest:
        raise
    except Exception as exc:
        raise Refusal(f"cannot start {description}") from exc


@contextlib.contextmanager
def deferred_cleanup_signal_delivery() -> Iterator[None]:
    """Latch one parent signal without exporting a blocked mask through exec."""
    previous = {item: signal.getsignal(item) for item in CLEANUP_SIGNALS}
    pending: list[int] = []
    installed_handlers = tuple(previous.values())
    first_handler = installed_handlers[0]
    cleanup_already_latched = (
        isinstance(first_handler, _CleanupSignalLatch)
        and first_handler.signum is not None
        and all(handler is first_handler for handler in installed_handlers)
    )

    if cleanup_already_latched or all(
        handler == signal.SIG_IGN for handler in installed_handlers
    ):
        # A first cleanup signal has already latched and repeats must remain
        # harmless. Use caught no-op handlers so exec resets the child to its
        # default dispositions instead of inheriting SIG_IGN.
        def ignore_repeat(_signum: int, _frame: object) -> None:
            """A caught no-op handler for a repeat signal."""
            return

        for item in CLEANUP_SIGNALS:
            signal.signal(item, ignore_repeat)
        try:
            yield
        finally:
            with blocked_cleanup_signals():
                for item, handler in previous.items():
                    signal.signal(item, handler)
        return

    def latch(signum: int, _frame: object) -> None:
        """Record the first signal and defer it."""
        if not pending:
            pending.append(signum)

    for item in CLEANUP_SIGNALS:
        signal.signal(item, latch)
    try:
        yield
    finally:
        # The child has already exec'd before this restoration. Blocking only
        # this parent-side handler transition prevents a partially restored
        # disposition set without exporting a mask to the child.
        with blocked_cleanup_signals():
            if pending:
                # Match cleanup_termination_signals.request_cleanup before
                # unwinding: repeats cannot interrupt the cleanup entry/tail.
                for item in CLEANUP_SIGNALS:
                    signal.signal(item, signal.SIG_IGN)
            else:
                for item, handler in previous.items():
                    signal.signal(item, handler)
    if pending:
        raise TerminationRequest(pending[0])


def cancel_and_join_cleanup_threads(
    cancel: threading.Event,
    signal_lock: threading.Lock,
    workers: Sequence[tuple[threading.Thread, threading.Event]],
    problems: list[str],
    *,
    timeout: float = DOCKER_COMMAND_TIMEOUT + 10,
) -> None:
    """Cancel workers and prove them dead before a cleanup boundary can unwind."""
    registered_but_unstarted = False
    with blocked_cleanup_signals():
        with signal_lock:
            cancel.set()
        for worker, completed in workers:
            if worker.ident is None:
                problems.append("interrupt monitor was registered but never started")
                registered_but_unstarted = True
                continue
            worker.join(timeout=timeout)
            if worker.is_alive():
                problems.append("interrupt monitor survived its bounded shutdown")
                # Monitor operations are independently bounded. Do not permit
                # Docker teardown to overlap the worker after a latency error.
                worker.join()
            if worker.is_alive() or not completed.is_set():
                raise Refusal("interrupt monitor termination was not proven")
        if registered_but_unstarted:
            raise Refusal("interrupt monitor was registered but never started")


def run_with_cleanup_signals(action: Callable[[], int]) -> int:
    """Run `action` under the cleanup-signal handlers; an interrupt returns 128 + signum after cleanup."""
    try:
        with cleanup_termination_signals():
            return action()
    except TerminationRequest as exc:
        name = signal.Signals(exc.signum).name
        print(f"act-ci: interrupted by {name} after cleanup", file=sys.stderr)
        return 128 + exc.signum


@dataclass(frozen=True)
class PullRequest:
    number: int
    state: str
    draft: bool
    base_ref: str
    base_sha: str
    head_ref: str
    head_sha: str
    head_repo: str
    cross_repo: bool
    url: str

    @classmethod
    def from_json(cls, raw: object) -> "PullRequest":
        """A PullRequest from `gh pr view` JSON; any malformed field is a Refusal."""
        if not isinstance(raw, dict):
            raise Refusal("GitHub returned pull-request metadata that is not an object")
        head_repo = raw.get("headRepository")
        if not isinstance(head_repo, dict):
            raise Refusal("GitHub returned no head repository for the pull request")
        values = {
            "number": raw.get("number"),
            "state": raw.get("state"),
            "draft": raw.get("isDraft"),
            "base_ref": raw.get("baseRefName"),
            "base_sha": raw.get("baseRefOid"),
            "head_ref": raw.get("headRefName"),
            "head_sha": raw.get("headRefOid"),
            "head_repo": head_repo.get("nameWithOwner"),
            "cross_repo": raw.get("isCrossRepository"),
            "url": raw.get("url"),
        }
        if not isinstance(values["number"], int) or values["number"] <= 0:
            raise Refusal("GitHub returned an invalid pull-request number")
        for name in ("state", "base_ref", "head_ref", "head_repo", "url"):
            if not isinstance(values[name], str) or not values[name]:
                raise Refusal(f"GitHub returned an invalid pull-request field: {name}")
        for name in ("base_sha", "head_sha"):
            if not isinstance(values[name], str) or not SHA_RE.fullmatch(values[name]):
                raise Refusal(f"GitHub returned an invalid pull-request SHA: {name}")
        if not isinstance(values["draft"], bool):
            raise Refusal("GitHub returned an invalid pull-request draft state")
        if not isinstance(values["cross_repo"], bool):
            raise Refusal("GitHub returned an invalid cross-repository state")
        return cls(**values)  # type: ignore[arg-type]


def branch_ref_problem(ref: str, drill: bool) -> str:
    """Why `ref` cannot be replayed as a branch run, or "" when it can.

    An ordinary branch run names an integration branch (VALIDATION_BASES). A
    drill names one dated ci-drill/<YYYY-MM-DD> ref, and only a drill may
    name it, so drill evidence can never be produced under an integration
    branch's name, nor an integration run under a drill's.
    """
    if drill:
        return "" if DRILL_REF_RE.fullmatch(ref) else (
            f"drill branch {ref!r} is not ci-drill/<YYYY-MM-DD>")
    if ref in VALIDATION_BASES:
        return ""
    if DRILL_REF_RE.fullmatch(ref):
        return f"branch {ref!r} is a drill branch; replay it with --drill"
    return f"branch {ref!r} is not one of {', '.join(VALIDATION_BASES)}"


@dataclass(frozen=True)
class BranchHead:
    """A commit that was an integration branch's tip, replayed as the push that made it the tip.

    A batched full run tests what is ON the branch, not a proposal for it, so
    there is no pull request to describe. ``ref`` is the short branch name,
    on VALIDATION_BASES, or a drill's ci-drill/<YYYY-MM-DD> ref when ``drill``
    is set (branch_ref_problem). ``tip`` is the branch's live tip, which the runner
    itself resolved from the remote at invocation. ``head_sha`` is the
    caller's ``--sha``: the tip itself, or for a re-run or a bisect step an
    older commit on the tip's first-parent history. Branch pushes cannot be
    forced, so no commit off that history was ever the tip: an unmerged PR
    head and a merge's second-parent commits are refused
    (verify_branch_history). The converse does not hold: a fast-forward or a
    rebase merge lands several commits on that line in one update, so not
    every commit on it was itself a tip. The recorded (ref, SHA) pair, a
    commit on the branch's first-parent line, is what a batch result
    proves. ``before`` is the push's base commit as the caller named it, or
    None for the commit's first parent; verify_branch_history checks it
    against the fetched history before any job runs.
    """

    ref: str
    head_sha: str
    tip: str
    before: str | None = None
    drill: bool = False

    def __post_init__(self) -> None:
        problem = branch_ref_problem(self.ref, self.drill)
        if problem:
            raise Refusal(problem)
        for name in ("head_sha", "tip", "before"):
            value = getattr(self, name)
            if value is not None and not SHA_RE.fullmatch(value):
                raise Refusal(f"branch run {name} is not a full commit SHA: {value!r}")


@dataclass(frozen=True)
class ValidatedRun:
    """The pull request, its repository, and the ONE base every check reads.

    #292 was a base DISAGREEMENT: the trusted-worktree check read GitHub's
    frozen recorded oid while the fetch check read the live branch, so no
    worktree satisfied both. Threading one resolved SHA through six
    signatures repairs that symptom but keeps the shape that caused it - an
    argument position any call site can fill with a different string - and a
    source-shape check is not a durable guard for it: [R3] on PR #336 drove
    an ordinary pass-through helper through exactly such a check with every
    arm green, reinstating #292 in one line.

    So there is no base argument left to fill. The resolve returns this
    object, every consumer takes it, and the base is reachable only as
    ``run.validation_base``. Substituting the recorded oid now takes a second
    ValidatedRun - a visible new construction site, not a one-word edit - and
    the self-test pins that production has exactly one per run kind.

    A run is about exactly one subject: a pull request (``pr``) or an
    integration branch commit (``branch``). A branch run's validation base is
    the branch's live tip, as a PR run's is its base's: the trusted runner is
    the copy at that tip, and the candidate is a commit on its first-parent
    history, usually the tip itself.
    """

    pr: PullRequest | None
    repository: str
    validation_base: str
    branch: BranchHead | None = None

    def __post_init__(self) -> None:
        if not SHA_RE.fullmatch(self.validation_base):
            raise Refusal(
                f"validation base is not a full commit SHA: "
                f"{self.validation_base!r}"
            )
        if (self.pr is None) == (self.branch is None):
            raise Refusal("a validated run names exactly one pull request or one branch head")
        if self.branch is not None and self.branch.tip != self.validation_base:
            raise Refusal(
                f"branch run validates {self.validation_base}, not the live "
                f"{self.branch.ref} tip {self.branch.tip} it resolved"
            )

    @property
    def subject(self) -> "PullRequest | BranchHead":
        """The pull request or branch head this run replays."""
        if self.pr is not None:
            return self.pr
        if self.branch is not None:
            return self.branch
        raise Refusal("a validated run names exactly one pull request or one branch head")

    @property
    def head_sha(self) -> str:
        """The exact commit the candidate checkout must be at."""
        return self.subject.head_sha

    @property
    def base_ref(self) -> str:
        """The allow-listed branch the trusted runner and the base fetch read."""
        if self.pr is not None:
            return self.pr.base_ref
        if self.branch is not None:
            return self.branch.ref
        raise Refusal("a validated run names exactly one pull request or one branch head")

    @property
    def event_name(self) -> str:
        """The GitHub event the replay presents: the PR's, or the push that made the tip."""
        return "pull_request" if self.pr is not None else "push"


@dataclass(frozen=True)
class BranchPush:
    """What a branch run established before any job ran, as its evidence records it.

    verify_branch_history builds it from the fetched history, once. ``ref``
    is the full ref the runner looked up and ``tip`` the live tip that lookup
    returned at invocation; ``head`` is the replayed commit, on the tip's
    first-parent history, and ``tree`` its tree; ``before`` is the push's
    base, on the head's own first-parent history. ``drill`` marks a CI
    drill's branch. The record is written into the evidence directory beside
    ci-manifest.json, whose push subject has no ref key. No signature covers
    that file itself: the receipt, a line of the signed transcript, carries
    the record's SHA-256, and branch_record_bound is a consumer's check.
    """

    repository: str
    ref: str
    head: str
    tree: str
    tip: str
    before: str
    drill: bool

    def record(self, workflows: Sequence[str]) -> dict[str, object]:
        """The evidence record: this push and the workflows the run replayed."""
        return {
            "schema": BRANCH_PUSH_SCHEMA,
            "repository": self.repository,
            "ref": self.ref,
            "head": self.head,
            "tree": self.tree,
            "before": self.before,
            "tip_at_invocation": self.tip,
            "drill": self.drill,
            "workflows": list(workflows),
        }

    def record_bytes(self, workflows: Sequence[str]) -> bytes:
        """The record exactly as BRANCH_PUSH_RECORD holds it: sorted-key JSON on one line."""
        return (json.dumps(self.record(workflows), sort_keys=True) + "\n").encode("utf-8")

    def receipt(self, workflows: Sequence[str]) -> str:
        """The transcript line printed once every pre-job check has passed (execute_workflows).

        It names the pair and the SHA-256 of the record, which is complete
        before any job runs, so the signed transcript binds the record file.
        """
        digest = hashlib.sha256(self.record_bytes(workflows)).hexdigest()
        return (f"act-ci: branch receipt {self.ref} head {self.head} tree {self.tree} "
                f"before {self.before} live tip {self.tip} record sha256 {digest}"
                + (" (drill)" if self.drill else ""))


def branch_record_bound(record: bytes, transcript: str) -> bool:
    """Whether a branch record is the one its signed transcript's single receipt names.

    A consumer of a branch run's evidence requires this, and also that the
    record's head and tree equal the ci-manifest subject's. A record whose
    ref, drill flag or any other byte was edited after the run fails it.
    """
    receipts = [line for line in transcript.splitlines() if line.startswith("act-ci: branch receipt ")]
    if len(receipts) != 1:
        return False
    named = receipts[0].partition(" record sha256 ")[2].removesuffix(" (drill)")
    return named == hashlib.sha256(record).hexdigest()


@dataclass(frozen=True)
class RunDirectory:
    path: pathlib.Path
    parent: pathlib.Path
    device: int
    inode: int


@dataclass
class RunDirectoryLease:
    """Mutable acquisition state registered before a run-directory mutation."""

    parent: pathlib.Path
    path: pathlib.Path | None = None
    run: RunDirectory | None = None
    accepted: bool = False
    released: bool = False


@dataclass(frozen=True)
class RunLayout:
    root: pathlib.Path
    checkout: pathlib.Path
    invocation: pathlib.Path
    home: pathlib.Path
    xdg_config: pathlib.Path
    xdg_cache: pathlib.Path
    xdg_data: pathlib.Path
    temporary: pathlib.Path
    artifacts: pathlib.Path
    action_cache: pathlib.Path
    cache_server: pathlib.Path
    event_path: pathlib.Path
    env_file: pathlib.Path
    secret_file: pathlib.Path
    var_file: pathlib.Path
    input_file: pathlib.Path


@dataclass(frozen=True)
class RemoteAction:
    """One remote `uses:` reference as act parses it: owner, repository, optional subpath, and ref."""

    spec: str
    owner: str
    repo: str
    path: str
    ref: str

    @property
    def clone_url(self) -> str:
        """The exact URL act clones and later compares with `remote.origin.url`; a `.git` suffix would differ."""
        return f"https://github.com/{self.owner}/{self.repo}"

    @property
    def cache_key(self) -> str:
        """The directory name act 0.2.89 derives from the `uses:` string."""
        return self.spec.translate(ACTION_CACHE_KEY_TRANSLATION)


@dataclass(frozen=True)
class DockerBoundary:
    """One unpredictable runner-owned Docker network and ephemeral cache slot."""

    token: str
    name: str
    network_id: str | None = None
    gateway: str | None = None
    toolcache_owned: bool = False
    toolcache_seeded: bool = False
    job_volume_prefixes: tuple[str, ...] = ()
    #: The replay slot whose daemon holds this boundary; it picks the job
    #: containers' CPUs, and creation refuses any other slot's endpoint.
    slot: int = 0


@dataclass
class DockerBoundaryLease:
    """Mutable acquisition state registered before any Docker mutation."""

    boundary: DockerBoundary
    complete: bool = False
    released: bool = False


@dataclass(frozen=True)
class ReplaySlot:
    """One replay slot and every host name its number derives (#532).

    Slot 0 is the default local daemon and owns no slot resource. An isolated
    slot's names are a pure function of its number, so two invocations of one
    slot collide on every one of them and two slots share none.
    """

    number: int
    root: pathlib.Path = DEFAULT_SLOT_ROOT

    def __post_init__(self) -> None:
        if (
            isinstance(self.number, bool)
            or not isinstance(self.number, int)
            or not 0 <= self.number <= SLOT_LIMIT
        ):
            raise Refusal(
                f"replay slot must be an integer from 0 to {SLOT_LIMIT}, "
                f"not {self.number!r}"
            )

    @property
    def isolated(self) -> bool:
        """Whether this slot runs its own daemon rather than the default one."""
        return self.number != 0

    @property
    def name(self) -> str:
        """The stem of the slot's namespace, runtime directory, units and lock."""
        return f"milan-act-slot-{self.number}"

    @property
    def netns_path(self) -> pathlib.Path:
        """The bind mount `ip netns add` creates for the slot's network namespace."""
        return pathlib.Path("/run/netns") / self.name

    @property
    def runtime_directory(self) -> pathlib.Path:
        """The daemon unit's RuntimeDirectory: socket, pidfile and exec-root; the service manager removes it on stop."""
        return pathlib.Path("/run") / self.name

    @property
    def docker_host(self) -> str:
        """The slot daemon's socket as a Docker endpoint."""
        return f"unix://{self.runtime_directory / 'docker.sock'}"

    @property
    def daemon_unit(self) -> str:
        """The transient unit running the slot's dockerd."""
        return f"{self.name}-dockerd.service"

    @property
    def uplink_unit(self) -> str:
        """The transient unit running the slot namespace's NAT uplink."""
        return f"{self.name}-net.service"

    @property
    def uplink_pidfile(self) -> pathlib.Path:
        """The uplink's PID file; the service manager removes it when the unit stops."""
        return pathlib.Path("/run") / f"{self.name}-net.pid"

    @property
    def slice_unit(self) -> str:
        """The slice holding the whole slot; underscores keep it top-level, not under a parent slots share."""
        return f"milan_act_slot_{self.number}.slice"

    @property
    def nft_table(self) -> str:
        """The slot's own inet table, the only host firewall state it creates."""
        return f"milan_act_slot_{self.number}"

    @property
    def lock_path(self) -> pathlib.Path:
        """The host-wide lock one invocation holds on the slot."""
        return pathlib.Path("/run/lock") / f"{self.name}.lock"

    @property
    def data_root(self) -> pathlib.Path:
        """The slot daemon's persistent data-root: its image cache and nothing a run leaves."""
        return self.root / f"slot-{self.number}"

    @property
    def address_pool(self) -> str:
        """The only IPv4 range the slot daemon allocates bridge networks from."""
        return f"10.231.{self.number}.0/24"


@dataclass(frozen=True)
class LaunchOptions:
    """How the selected workflows are launched: which act, through sudo or not, for real or dry, and in which slot.

    The four travel together from main into run_validation, so they are one
    value rather than four keywords.
    """

    act_binary: str
    use_sudo: bool
    dry_run: bool
    slot: ReplaySlot = ReplaySlot(0)
    evidence_directory: pathlib.Path | None = None


@dataclass(frozen=True)
class AbsenceWindow:
    """How long a removed resource must stay absent, with injectable clocks."""

    seconds: float | None = None
    monotonic: Callable[[], float] = time.monotonic
    sleep: Callable[[float], None] = time.sleep


@dataclass(frozen=True)
class CommandContext:
    """Where a host or Docker command runs: under sudo or not, in which directory, with which environment.

    The three cross every Docker and process boundary together, so they travel as one value.
    """

    use_sudo: bool
    cwd: pathlib.Path
    env: Mapping[str, str]


def require_tool(name: str) -> str:
    """Find a host executable on SAFE_PATH, preserving pasta's invoked name; absence is a Refusal."""
    # Candidate worktrees are commonly the invocation directory. Never resolve
    # a host-side prerequisite through their current directory or PATH entry.
    found = shutil.which(name, path=SAFE_PATH)
    if not found:
        raise Refusal(f"required executable is unavailable: {name}")
    # pasta selects its multi-call mode by the invoked name, not the target.
    if name == "pasta":
        return str(pathlib.Path(found).absolute())
    return str(pathlib.Path(found).resolve())


def capture(
    command: Sequence[str],
    *,
    cwd: pathlib.Path,
    description: str,
    env: Mapping[str, str] | None = None,
) -> str:
    """Stripped stdout of one host command; a failure, timeout, or launch error is a Refusal."""
    try:
        result = run_tracked_process_group_command(
            command,
            context=CommandContext(
                use_sudo=False,
                cwd=cwd,
                env=dict(os.environ if env is None else env),
            ),
            timeout=HOST_COMMAND_TIMEOUT,
        )
    except subprocess.TimeoutExpired as exc:
        raise Refusal(f"{description} timed out") from exc
    except (OSError, UnicodeError) as exc:
        raise Refusal(f"cannot run {description}: {exc}") from exc
    if result.returncode != 0:
        detail = result.stderr.strip().splitlines()
        suffix = f": {detail[-1]}" if detail else ""
        raise Refusal(f"{description} failed{suffix}")
    return result.stdout.strip()


def repository_name() -> str:
    """The trusted OWNER/REPO name from `gh repo view`; malformed metadata is a Refusal."""
    raw = capture(
        [require_tool("gh"), "repo", "view", "--json", "nameWithOwner"],
        cwd=ROOT,
        description="GitHub repository lookup",
    )
    try:
        value = json.loads(raw)["nameWithOwner"]
    except (json.JSONDecodeError, KeyError, TypeError) as exc:
        raise Refusal("GitHub returned malformed repository metadata") from exc
    if not isinstance(value, str) or not REPOSITORY_RE.fullmatch(value):
        raise Refusal("GitHub returned an invalid repository name")
    return value


def query_pull_request(number: int, repository: str) -> PullRequest:
    """Read pull request `number` in `repository` through `gh`; malformed metadata is a Refusal."""
    raw = capture(
        [
            require_tool("gh"),
            "pr",
            "view",
            str(number),
            "--repo",
            repository,
            "--json",
            PR_FIELDS,
        ],
        cwd=ROOT,
        description=f"pull request #{number} lookup",
    )
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise Refusal("GitHub returned malformed pull-request metadata") from exc
    return PullRequest.from_json(parsed)


def require_validation_base_ref(pr: PullRequest) -> str:
    """The PR's base ref when it is on the VALIDATION_BASES allow-list; any other base is a Refusal.

    Exact string membership, never a prefix or pattern: the ref is
    interpolated into the remote lookup and the fetch refspec, so each of
    those call sites re-asserts it here rather than trusting an earlier call.
    """
    if pr.base_ref not in VALIDATION_BASES:
        raise Refusal(
            f"pull request #{pr.number} targets {pr.base_ref}, not one of "
            f"{', '.join(VALIDATION_BASES)}"
        )
    return pr.base_ref


def base_fetch_refs(run: ValidatedRun) -> tuple[str, str]:
    """(fetch refspec, tracking ref) for the run's own base, and no other base."""
    if run.pr is not None:
        base_ref = require_validation_base_ref(run.pr)
    elif run.branch is not None and not branch_ref_problem(run.branch.ref, run.branch.drill):
        base_ref = run.branch.ref
    else:
        raise Refusal(f"branch run targets {run.base_ref}, which is not replayable")
    tracking = f"refs/remotes/origin/{base_ref}"
    return f"refs/heads/{base_ref}:{tracking}", tracking


def validate_pull_request(pr: PullRequest, repository: str) -> None:
    """Refuse a PR that is not open, is off the base allow-list, is cross-repository, or misreports its URL."""
    if not REPOSITORY_RE.fullmatch(repository):
        raise Refusal(f"invalid repository name: {repository!r}")
    if pr.state != "OPEN":
        raise Refusal(f"pull request #{pr.number} is {pr.state}, not OPEN")
    require_validation_base_ref(pr)
    if pr.cross_repo or pr.head_repo != repository:
        raise Refusal(
            f"pull request #{pr.number} has untrusted head repository "
            f"{pr.head_repo}; only same-repository heads are supported"
        )
    expected_url = f"https://github.com/{repository}/pull/{pr.number}"
    if pr.url != expected_url:
        raise Refusal(
            f"pull request #{pr.number} returned an unexpected URL: {pr.url}"
        )


def changed_pr_fields(expected: PullRequest, current: PullRequest) -> list[str]:
    """The PullRequest field names that differ, ignoring the informational recorded base oid."""
    return [
        item.name
        for item in fields(PullRequest)
        if (
            item.name != "base_sha"
            and getattr(expected, item.name) != getattr(current, item.name)
        )
    ]


def require_live_pull_request(
    expected: PullRequest,
    repository: str,
    query: Callable[[int, str], PullRequest] = query_pull_request,
) -> None:
    """Re-read the PR and refuse any change but a moved recorded base oid, which is only noted."""
    current = query(expected.number, repository)
    validate_pull_request(current, repository)
    changed = changed_pr_fields(expected, current)
    if changed:
        raise Refusal(
            f"pull request #{expected.number} changed during validation "
            f"({', '.join(changed)}); discard this run"
        )
    if current.base_sha != expected.base_sha:
        print(
            f"act-ci: NOTE: recorded base oid moved from {expected.base_sha} "
            f"to {current.base_sha} during validation; the validation base is "
            f"the live {expected.base_ref} tip resolved at invocation and the "
            f"unchanged exact-head evidence for {expected.head_sha} remains "
            "valid",
            flush=True,
        )


def require_live_subject(
    run: "ValidatedRun",
    query: Callable[[int, str], PullRequest] = query_pull_request,
) -> None:
    """Re-read a PR run's pull request (require_live_pull_request); a branch run has nothing to re-read.

    A branch run proves the (ref, tip) pair resolved at invocation, and its
    candidate is that fixed commit. The branch moving on while the run is in
    progress is the normal case for a batch and changes nothing it tested,
    so it is deliberately not re-checked.
    """
    if run.pr is not None:
        require_live_pull_request(run.pr, run.repository, query)


def parse_ls_remote_tip(raw: str, base_ref: str) -> str:
    """The ``refs/heads/<base_ref>`` SHA in ``git ls-remote`` output.

    ``git ls-remote <url> <pattern>`` matches the pattern against the TAIL of
    each ref name, not the whole of it, so the reply legitimately carries refs
    the caller did not ask for: a branch or TAG merely ENDING in
    ``refs/heads/<base_ref>`` matches too. Selecting the EXACT ref is
    therefore the correctness requirement, and counting the reply's lines is
    not a substitute for it - [R3] on PR #336 measured the cost of the line
    count on git 2.55.0: `git tag refs/heads/dev` is enough to make every
    lookup return two lines, so one pushed ref refused every run of a
    mandatory gate, repository-wide, until someone found and deleted it.

    Split out of the lookup so the refusals that read REMOTE-CONTROLLED bytes
    - a reply carrying no matching ref, the exact ref twice, or a line with no
    ref at all - are exercised by the self-test rather than trusted ([R1] on
    PR #336).
    """
    wanted = f"refs/heads/{base_ref}"
    tips: list[str] = []
    for line in raw.splitlines():
        sha, tab, name = line.partition("\t")
        if not tab:
            raise Refusal(
                f"live {base_ref} tip lookup returned a line carrying no ref: "
                f"{line!r}"
            )
        if name == wanted:
            tips.append(sha)
    if len(tips) != 1:
        raise Refusal(
            f"live {base_ref} tip lookup returned {len(tips)} {wanted} refs, "
            "not one"
        )
    return tips[0]


def query_remote_base_tip(repository: str, base_ref: str) -> str:
    """Read the live remote base tip once, credential-free, over HTTPS.

    Run from a scratch directory with a scratch HOME, the way every other
    remote operation in this runner already is. ``git_environment`` clears
    the system and per-user configuration but CANNOT clear a repository's own
    ``.git/config``, and that file is untracked, so the trusted worktree's
    cleanliness check never sees it: reading from ROOT let a local
    ``insteadOf`` retarget this lookup, and made the ordinary
    ``url."ssh://git@github.com/".insteadOf https://github.com/`` mirror
    rewrite refuse every run under ``protocol.allow=never``. A scratch HOME
    likewise keeps a ``.netrc`` beside the checkout out of the request that
    the docs call credential-free ([R3] on PR #336).
    """
    remote_url = f"https://github.com/{repository}.git"
    with tempfile.TemporaryDirectory(prefix="act-ci-ls-remote-") as scratch:
        scratch_root = pathlib.Path(scratch)
        raw = capture(
            [*git_prefix(), "ls-remote", "--", remote_url, f"refs/heads/{base_ref}"],
            cwd=scratch_root,
            env=git_environment(scratch_root),
            description=f"live {base_ref} tip lookup",
        )
    return parse_ls_remote_tip(raw, base_ref)


def base_construction_report(source: str) -> list[str]:
    """The top-level functions that construct a ValidatedRun, self-test aside.

    The value object removes the base ARGUMENT, so no call site can hand a
    consumer the wrong string any more - which is what the 172-line
    source-shape reader this replaces existed to catch, and what [R3] on
    PR #336 walked past with a pass-through helper whose parameter merely
    shared the audited name. What a value object cannot remove is a second
    CONSTRUCTION: ``ValidatedRun(pr, repository, pr.base_sha)`` elsewhere
    would reinstate #292 whole.

    So that is what this reads, and the whole of what it claims: production
    builds the object in exactly one place, the audited resolve. One
    property, checkable, with no oversized claim attached - a correct check
    carrying one is how three defects in this lane's own evidence were
    written ([R2] named the pattern).
    """
    tree = ast.parse(source)
    span = next(
        (
            (node.lineno, node.end_lineno or node.lineno)
            for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef) and node.name == "selftest"
        ),
        None,
    )

    def owner(line: int) -> str:
        """The top-level function containing `line`, or `<module>`."""
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and (
                node.lineno <= line <= (node.end_lineno or node.lineno)
            ):
                return node.name
        return "<module>"

    sites: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
            continue
        if node.func.id != "ValidatedRun":
            continue
        if span is not None and span[0] <= node.lineno <= span[1]:
            continue
        sites.append((node.lineno, owner(node.lineno)))
    return [name for _line, name in sorted(sites)]


def emit_flushed(message: str) -> None:
    """Print one runner note, flushed - a transcript line, not buffered text."""
    print(message, flush=True)


def resolve_validation_base(
    pr: PullRequest,
    repository: str,
    *,
    query_tip: Callable[[str, str], str] = query_remote_base_tip,
    emit: Callable[[str], None] = emit_flushed,
) -> ValidatedRun:
    """Resolve the one base every later check reads, and bind it to the run.

    GitHub freezes a pull request's recorded base oid (``baseRefOid``) when
    the PR is opened; it does not track the base branch afterward. The runner
    therefore validates against the live remote base tip resolved once here.
    The recorded oid stays informational: it is read only to choose which
    note to print, and never refuses a run.

    The repository name and the base ref are re-asserted here rather than
    inherited from an earlier call, because both are interpolated into the
    remote lookup below. The ordering arm this replaces pinned where
    ``validate_pull_request`` APPEARS in ``main``, which is not the same as
    it having run: moving that call into a never-invoked closure kept the
    arm green and left these two values unchecked ([R3] on PR #336).

    The two collaborators are keyword-only so a call site cannot fill them
    positionally, and the self-test pins their defaults.
    """
    if not REPOSITORY_RE.fullmatch(repository):
        raise Refusal(f"invalid repository name: {repository!r}")
    require_validation_base_ref(pr)
    live = query_tip(repository, pr.base_ref)
    if not SHA_RE.fullmatch(live):
        raise Refusal(
            f"live {pr.base_ref} tip is not a full commit SHA: {live!r}"
        )
    if live == pr.base_sha:
        emit(
            f"act-ci: validation base {live} (live {pr.base_ref} tip; "
            "matches the recorded base oid)"
        )
    else:
        emit(
            f"act-ci: NOTE: recorded base oid {pr.base_sha} is stale; "
            f"validating against the live {pr.base_ref} tip {live}"
        )
    return ValidatedRun(pr, repository, live)


@dataclass(frozen=True)
class BranchRequest:
    """What the command line asks a branch run to replay: --branch, --sha, --before and --drill."""

    ref: str
    sha: str
    before: str | None = None
    drill: bool = False


def resolve_branch_head(
    request: BranchRequest,
    repository: str,
    *,
    query_tip: Callable[[str, str], str] = query_remote_base_tip,
    emit: Callable[[str], None] = emit_flushed,
) -> ValidatedRun:
    """Bind a branch run to the branch's live tip, read NOW, and the SHA the caller `request`s.

    Every argument's shape is checked before the network is read. The runner
    reads the live tip through the same exact-ref lookup a PR run's base
    uses. The live tip is the run's validation base, so the trusted runner
    must be the copy at that tip. The caller's SHA must then be that tip or a
    commit on its first-parent history; that is checked against the fetched
    history (verify_branch_history), before any job runs.
    So the run proves "this SHA is on this branch's first-parent line", never
    a label on an unmerged commit, and a re-run of the same SHA after more merges, or a
    bisect step on an older merge, is still accepted. Moves while the run is
    in progress are expected (merges continue during a batch) and do not
    change what was tested.
    """
    ref, expected_sha, before = request.ref, request.sha, request.before
    if not REPOSITORY_RE.fullmatch(repository):
        raise Refusal(f"invalid repository name: {repository!r}")
    problem = branch_ref_problem(ref, request.drill)
    if problem:
        raise Refusal(problem)
    if not SHA_RE.fullmatch(expected_sha):
        raise Refusal(f"--sha must be a full 40-hex commit SHA, not {expected_sha!r}")
    if before is not None and not SHA_RE.fullmatch(before):
        raise Refusal(f"--before must be a full 40-hex commit SHA, not {before!r}")
    live = query_tip(repository, ref)
    if not SHA_RE.fullmatch(live):
        raise Refusal(f"live {ref} tip is not a full commit SHA: {live!r}")
    emit(f"act-ci: branch {ref} live tip {live} read at invocation; requested commit "
         f"{expected_sha}, to be checked against the fetched history")
    return ValidatedRun(None, repository, live,
                        branch=BranchHead(ref, expected_sha, live, before, request.drill))


def select_workflows(requested: Iterable[str] | None) -> tuple[str, ...]:
    """The workflow aliases to run, de-duplicated in request order; `all` alone selects every one."""
    values = list(requested or ["all"])
    if "all" in values:
        if len(values) != 1:
            raise Refusal("--workflow all cannot be combined with another workflow")
        return tuple(WORKFLOWS)
    seen: list[str] = []
    for value in values:
        if value not in WORKFLOWS:
            raise Refusal(f"unknown workflow: {value}")
        if value not in seen:
            seen.append(value)
    if not seen:
        raise Refusal("at least one workflow must be selected")
    return tuple(seen)


def parse_act_version(text: str) -> tuple[int, int, int]:
    """The (major, minor, patch) triple in act's version text; unparseable text is a Refusal."""
    found = ACT_VERSION_RE.search(text)
    if not found:
        raise Refusal(f"cannot parse act version from {text!r}")
    return tuple(int(value) for value in found.groups())  # type: ignore[return-value]


def require_supported_act_version(version: tuple[int, int, int]) -> None:
    """Refuse any act version but the audited SUPPORTED_ACT_VERSION."""
    if version != SUPPORTED_ACT_VERSION:
        want = ".".join(str(part) for part in SUPPORTED_ACT_VERSION)
        got = ".".join(str(part) for part in version)
        raise Refusal(
            f"act {got} is not the audited version {want}; review its Docker "
            "tool-cache behavior before changing the pin"
        )


def require_supported_act_build(text: str) -> None:
    """The scheduling patch is part of the runtime pin, not an optional performance setting."""
    require_supported_act_version(parse_act_version(text))
    if text.strip() != "act version " + REQUIRED_ACT_BUILD:
        raise Refusal(f"act is not the pinned dispatcher {REQUIRED_ACT_BUILD}, which carries atomic "
                      "fail-fast admission and the shared action directory fix; build scripts/build_ci_act.py's "
                      "pinned dispatcher")


def require_pinned_act_bytes(content: bytes, path: str, expected: str | None = None) -> None:
    """Refuse act bytes read from `path` that are not the pinned build; they have not been run."""
    expected = REQUIRED_ACT_SHA256 if expected is None else expected
    digest = hashlib.sha256(content).hexdigest()
    if digest != expected:
        raise Refusal(f"act executable {path} has SHA-256 {digest}, not the pinned {REQUIRED_ACT_BUILD} "
                      f"build's {expected}; build scripts/build_ci_act.py's pinned dispatcher")


def private_act_directory(directory: pathlib.Path) -> None:
    """Create `directory` fresh, mode 0700 and owned by the runner, or refuse."""
    try:
        directory.mkdir(mode=0o700)
        os.chmod(directory, 0o700)
        info = directory.lstat()
    except OSError as exc:
        raise Refusal(f"cannot create the private act directory {directory}: {exc}") from exc
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
        raise Refusal(f"private act directory {directory} is not a 0700 directory owned by the runner")


def stage_pinned_act_binary(path: str, directory: pathlib.Path, expected: str | None = None) -> str:
    """Read `path` once, refuse other bytes, and return a private 0500 copy of exactly those bytes.

    The copy is the only act executable the run starts. Hashing `path` and
    starting `path` later would run whatever sits there at spawn time, so an
    install by rename between the check and a spawn would run unverified bytes.
    The line it prints puts the build into the run's log, whose digest is signed.
    `directory` lies in the run directory, which is removed when the run ends.
    """
    try:
        with open(path, "rb") as source:
            content = source.read()
    except OSError as exc:
        raise Refusal(f"cannot read act executable {path}: {exc}") from exc
    require_pinned_act_bytes(content, path, expected)
    private_act_directory(directory)
    copy = directory / "act"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC
    try:
        with os.fdopen(os.open(copy, flags, 0o500), "wb") as target:
            target.write(content)
            target.flush()
            os.fchmod(target.fileno(), 0o500)
            os.fsync(target.fileno())
    except OSError as exc:
        raise Refusal(f"cannot write the private act copy {copy}: {exc}") from exc
    print(f"act-ci: act build {REQUIRED_ACT_BUILD}, SHA-256 {hashlib.sha256(content).hexdigest()}", flush=True)
    return str(copy)


def resolve_act_binary(value: str) -> str:
    """The absolute act executable for a path or a SAFE_PATH name; an unavailable one is a Refusal."""
    if os.sep in value:
        path = pathlib.Path(value).expanduser().resolve()
        if not path.is_file() or not os.access(path, os.X_OK):
            raise Refusal(f"act executable is unavailable: {path}")
        return str(path)
    found = shutil.which(value, path=SAFE_PATH)
    if not found:
        raise Refusal(f"act executable is unavailable: {value}")
    return str(pathlib.Path(found).resolve())


def validate_act_binary(path: str, candidate_worktree: pathlib.Path) -> None:
    """Refuse an act executable that resolves inside the candidate worktree."""
    resolved = pathlib.Path(path).resolve()
    for untrusted in (candidate_worktree,):
        if resolved == untrusted or resolved.is_relative_to(untrusted):
            raise Refusal(f"act executable is inside the candidate worktree: {resolved}")


def git_environment(home: pathlib.Path) -> dict[str, str]:
    """Return a non-interactive Git environment with no ambient configuration."""
    return {
        "PATH": SAFE_PATH,
        "HOME": str(home),
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_ASKPASS": os.devnull,
        "GCM_INTERACTIVE": "never",
        "GIT_NO_REPLACE_OBJECTS": "1",
        "GIT_OPTIONAL_LOCKS": "0",
    }


def git_prefix() -> list[str]:
    """The git command prefix that disables hooks, credentials, and every protocol but HTTPS."""
    return [
        require_tool("git"),
        "-c",
        "core.hooksPath=/dev/null",
        "-c",
        "core.fsmonitor=false",
        "-c",
        "credential.helper=",
        "-c",
        "protocol.allow=never",
        "-c",
        "protocol.https.allow=always",
    ]


def git_capture(
    root: pathlib.Path,
    arguments: Sequence[str],
    *,
    description: str,
    home: pathlib.Path | None = None,
) -> str:
    """Stripped stdout of one git command in `root` under the no-ambient-configuration environment."""
    safe_home = home or root
    return capture(
        [*git_prefix(), "-C", str(root), *arguments],
        cwd=root,
        env=git_environment(safe_home),
        description=description,
    )


def checkout_state(root: pathlib.Path) -> tuple[str, str, str]:
    """(HEAD SHA, porcelain status, replacement refs) for the worktree at `root`."""
    head = git_capture(
        root,
        ["rev-parse", "--verify", "HEAD"],
        description=f"HEAD lookup in {root}",
    )
    dirty = git_capture(
        root,
        [
            "status",
            "--porcelain=v1",
            "--untracked-files=all",
            "--ignore-submodules=none",
        ],
        description=f"worktree cleanliness check in {root}",
    )
    replacements = git_capture(
        root,
        ["for-each-ref", "--format=%(refname)", "refs/replace"],
        description=f"replacement-object check in {root}",
    )
    return head, dirty, replacements


def blob_oid(data: bytes) -> str:
    """The Git blob object ID of `data`."""
    header = f"blob {len(data)}\0".encode("ascii")
    return hashlib.sha1(header + data).hexdigest()  # noqa: S324 - Git object ID


def expected_file(root: pathlib.Path, commit: str, relative: str) -> tuple[str, str]:
    """(mode, blob OID) of `relative` at `commit`; anything but one regular tracked blob is a Refusal."""
    raw = git_capture(
        root,
        ["ls-tree", commit, "--", relative],
        description=f"tree lookup for {relative}",
    )
    lines = raw.splitlines()
    if len(lines) != 1 or "\t" not in lines[0]:
        raise Refusal(f"{relative} is not one unambiguous tracked file at {commit}")
    metadata, found_path = lines[0].split("\t", 1)
    parts = metadata.split()
    if len(parts) != 3 or found_path != relative or parts[1] != "blob":
        raise Refusal(f"{relative} is not a regular tracked blob at {commit}")
    mode, _, oid = parts
    if mode not in ("100644", "100755") or not SHA_RE.fullmatch(oid):
        raise Refusal(f"{relative} has unsupported mode or object ID at {commit}")
    return mode, oid


def validate_file_bytes(root: pathlib.Path, commit: str, relative: str) -> None:
    """Refuse a checked-out file whose bytes or mode differ from `relative` at `commit`."""
    expected_mode, expected_oid = expected_file(root, commit, relative)
    try:
        data, info = read_regular_file_bounded(
            root,
            relative,
            maximum=MAX_CHECKED_FILE_BYTES,
            description="checked-out file",
        )
    except (OSError, ValueError) as exc:
        raise Refusal(f"cannot read checked-out {relative}: {exc}") from exc
    actual_mode = "100755" if info.st_mode & stat.S_IXUSR else "100644"
    if actual_mode != expected_mode or blob_oid(data) != expected_oid:
        raise Refusal(
            f"checked-out {relative} bytes/mode do not match commit {commit}; "
            "index flags cannot hide workflow edits"
        )


def validate_checkout(
    subject: "PullRequest | BranchHead",
    root: pathlib.Path,
    workflows: Sequence[str],
    *,
    label: str,
) -> None:
    """Refuse a worktree that is dirty, carries replacement refs, or is not at the subject's exact head.

    `subject` is the run's pull request or branch head; only its
    ``head_sha`` is read.
    """
    if not root.is_dir():
        raise Refusal(f"{label} is not a directory: {root}")
    head, dirty, replacements = checkout_state(root)
    if replacements:
        raise Refusal(
            f"{label} has replacement refs ({replacements.splitlines()[0]})"
        )
    if dirty:
        raise Refusal(f"{label} is dirty (first entry: {dirty.splitlines()[0]})")
    if not SHA_RE.fullmatch(head):
        raise Refusal(f"{label} HEAD is not a full commit SHA: {head!r}")
    if head != subject.head_sha:
        what = "PR head" if isinstance(subject, PullRequest) else f"{subject.ref} commit"
        raise Refusal(
            f"{label} HEAD {head} is not {what} {subject.head_sha}; fetch and "
            "check out the exact pushed head"
        )
    for workflow in workflows:
        validate_file_bytes(root, subject.head_sha, WORKFLOWS[workflow])


def validate_trusted_runner(
    run: ValidatedRun,
    *,
    state: Callable[[pathlib.Path], tuple[str, str, str]] = checkout_state,
    verify_bytes: Callable[[pathlib.Path, str, str], None] = validate_file_bytes,
) -> None:
    """Refuse a runner loaded from the candidate or a modified/stale base.

    The worktree is required at the VALIDATION BASE - the live remote tip -
    not at the frozen recorded oid, which is the half of #292 that made no
    trusted worktree satisfy both checks. The two collaborators are injected
    so the self-test exercises that comparison ([R1] on PR #336 found it
    asserted by nothing, and the audited-install proof routes around it).
    """
    head, dirty, replacements = state(ROOT)
    if replacements:
        raise Refusal(
            "trusted runner worktree has replacement refs; use a clean "
            f"{run.base_ref} worktree"
        )
    if dirty:
        raise Refusal(
            "trusted runner worktree is dirty; invoke the exact clean remote "
            f"{run.base_ref} copy"
        )
    if head != run.validation_base:
        raise Refusal(
            f"runner was loaded from {head}, not the live {run.base_ref} tip "
            f"{run.validation_base}; fast-forward the trusted worktree to the "
            f"current remote {run.base_ref} tip and invoke it again"
        )
    try:
        relative = pathlib.Path(__file__).resolve().relative_to(ROOT).as_posix()
    except ValueError as exc:
        raise Refusal("runner is not installed beneath its trusted repository") from exc
    verify_bytes(ROOT, run.validation_base, relative)


def validate_installed_runner_file(
    path: pathlib.Path, expected_sha256: str, candidate_worktree: pathlib.Path
) -> None:
    """Validate an independently audited, content-pinned bootstrap install."""
    if not re.fullmatch(r"[0-9a-f]{64}", expected_sha256):
        raise Refusal("--trusted-install-sha256 requires 64 lowercase hex digits")
    absolute = path.absolute()
    try:
        source_info = absolute.lstat()
    except OSError as exc:
        raise Refusal(f"cannot inspect installed runner {absolute}: {exc}") from exc
    if stat.S_ISLNK(source_info.st_mode) or not stat.S_ISREG(source_info.st_mode):
        raise Refusal("installed runner must be a non-symlink regular file")
    resolved = absolute.resolve()
    if resolved == candidate_worktree or resolved.is_relative_to(candidate_worktree):
        raise Refusal("installed runner is inside the candidate worktree")
    if source_info.st_mode & (stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH):
        raise Refusal("installed runner must have no writable mode bits")
    try:
        actual = hashlib.sha256(resolved.read_bytes()).hexdigest()
    except OSError as exc:
        raise Refusal(f"cannot read installed runner {resolved}: {exc}") from exc
    if actual != expected_sha256:
        raise Refusal(
            f"installed runner SHA-256 {actual} does not match audited pin "
            f"{expected_sha256}"
        )


def validate_runner(
    run: ValidatedRun,
    candidate_worktree: pathlib.Path,
    trusted_install_sha256: str | None,
) -> None:
    """Validate the trusted-worktree runner, or the content-pinned install when a pin is given."""
    if trusted_install_sha256 is None:
        validate_trusted_runner(run)
        return
    validate_installed_runner_file(
        pathlib.Path(__file__), trusted_install_sha256, candidate_worktree
    )


def validate_bootstrap_options(
    trusted_install_sha256: str | None,
    repository_argument: str | None,
    worktree_argument: pathlib.Path | None,
) -> None:
    """Refuse a content-pinned bootstrap that does not name both --repo and --worktree."""
    if trusted_install_sha256 is not None and (
        repository_argument is None or worktree_argument is None
    ):
        raise Refusal(
            "--trusted-install-sha256 requires explicit --repo and --worktree"
        )


def make_run_directory(
    lease: RunDirectoryLease | None = None,
    *,
    after_create: Callable[[], None] | None = None,
    inspect_path: Callable[[pathlib.Path], os.stat_result] = pathlib.Path.lstat,
) -> RunDirectory:
    """Acquire a private run directory while its mutable lease is registered."""
    active_lease = lease or RunDirectoryLease(
        pathlib.Path(tempfile.gettempdir()).resolve()
    )
    if (
        active_lease.path is not None
        or active_lease.run is not None
        or active_lease.accepted
        or active_lease.released
    ):
        raise Refusal("refusing to reuse an initialized run-directory lease")
    try:
        # A delivered signal cannot land between mkdir returning and the lease
        # recording that accepted mutation. The caller's pre-registered lease
        # also closes the function-return/CALL-to-STORE handoff window.
        with blocked_cleanup_signals():
            for _attempt in range(128):
                path = active_lease.parent / (
                    f"milan-act-ci-{secrets.token_hex(16)}"
                )
                active_lease.path = path
                try:
                    path.mkdir(mode=0o700)
                except FileExistsError:
                    active_lease.path = None
                    continue
                active_lease.accepted = True
                if after_create is not None:
                    after_create()
                try:
                    info = inspect_path(path)
                except OSError as exc:
                    raise Refusal(
                        f"cannot inspect new temporary run directory {path}: {exc}"
                    ) from exc
                if not stat.S_ISDIR(info.st_mode):
                    raise Refusal("new temporary run path is not a directory")
                run = RunDirectory(
                    path,
                    active_lease.parent,
                    info.st_dev,
                    info.st_ino,
                )
                active_lease.run = run
                return run
        raise Refusal("cannot allocate an unpredictable temporary run directory")
    except BaseException as primary:
        try:
            with blocked_cleanup_signals():
                cleanup_partial_run_directory(active_lease, use_sudo=False)
        except Refusal as cleanup_error:
            raise Refusal(
                f"temporary run-directory setup rollback failed: {cleanup_error}"
            ) from primary
        raise


def cleanup_partial_run_directory(
    lease: RunDirectoryLease,
    use_sudo: bool,
    *,
    run_command: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    remove_tree: Callable[[pathlib.Path], None] = shutil.rmtree,
    sudo_binary: str | None = None,
) -> None:
    """Reconcile an accepted directory even before its identity was returned."""
    if lease.released or not lease.accepted:
        return
    if lease.path is None:
        raise Refusal("accepted temporary run directory has no recorded path")
    run = lease.run
    if run is None:
        try:
            info = lease.path.lstat()
        except OSError as exc:
            raise Refusal(
                f"cannot inspect partial temporary run directory {lease.path}: {exc}"
            ) from exc
        if not stat.S_ISDIR(info.st_mode):
            raise Refusal(
                f"partial temporary run path is not a directory: {lease.path}"
            )
        run = RunDirectory(
            lease.path,
            lease.parent,
            info.st_dev,
            info.st_ino,
        )
        lease.run = run
    cleanup_run_directory(
        run,
        use_sudo,
        run_command=run_command,
        remove_tree=remove_tree,
        sudo_binary=sudo_binary,
    )
    lease.released = True


def cleanup_run_directory(
    run: RunDirectory,
    use_sudo: bool,
    *,
    run_command: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    remove_tree: Callable[[pathlib.Path], None] = shutil.rmtree,
    sudo_binary: str | None = None,
) -> None:
    """Remove the exact generated run directory, reclaiming sudo-owned data first; any doubt is a Refusal."""
    path = run.path
    if path.parent.resolve() != run.parent or not path.name.startswith("milan-act-ci-"):
        raise Refusal(f"refusing cleanup outside the exact generated run path: {path}")
    if not path.exists() and not path.is_symlink():
        return
    try:
        info = path.lstat()
    except OSError as exc:
        raise Refusal(f"cannot inspect temporary run directory {path}: {exc}") from exc
    if (
        not stat.S_ISDIR(info.st_mode)
        or info.st_dev != run.device
        or info.st_ino != run.inode
    ):
        raise Refusal(f"temporary run directory identity changed; not deleting {path}")
    if use_sudo:
        sudo = sudo_binary or require_tool("sudo")
        command = [
            sudo,
            "-n",
            "--",
            require_tool("chown"),
            "-R",
            f"{os.getuid()}:{os.getgid()}",
            str(path),
        ]
        try:
            if run_command is subprocess.run:
                result = run_tracked_process_group_command(
                    command,
                    context=CommandContext(
                        use_sudo=True,
                        cwd=run.parent,
                        env={"PATH": SAFE_PATH, "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8"},
                    ),
                    timeout=RUN_DIRECTORY_RECLAIM_TIMEOUT,
                )
            else:
                result = run_command(
                    command,
                    text=True,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    check=False,
                )
        except subprocess.TimeoutExpired as exc:
            raise Refusal(f"sudo ownership recovery timed out for {path}") from exc
        except (OSError, UnicodeError) as exc:
            raise Refusal(
                f"cannot launch or decode sudo ownership recovery for {path}: {exc}"
            ) from exc
        if result.returncode != 0:
            detail = (result.stderr or "").strip().splitlines()
            suffix = f": {detail[-1]}" if detail else ""
            raise Refusal(f"cannot reclaim sudo-owned run data at {path}{suffix}")
    try:
        remove_tree(path)
    except OSError as exc:
        raise Refusal(f"cannot remove temporary run directory {path}: {exc}") from exc
    if path.exists():
        raise Refusal(f"temporary run directory still exists after cleanup: {path}")


@contextlib.contextmanager
def temporary_run_directory(use_sudo: bool) -> Iterator[pathlib.Path]:
    """Yield a private run directory and reclaim it, even from a partial acquisition, on exit."""
    lease = RunDirectoryLease(pathlib.Path(tempfile.gettempdir()).resolve())
    try:
        run = make_run_directory(lease)
        yield run.path
    finally:
        if lease.accepted and not lease.released:
            with blocked_cleanup_signals():
                cleanup_partial_run_directory(lease, use_sudo)


def make_layout(run_root: pathlib.Path, subject: "PullRequest | BranchHead") -> RunLayout:
    """Create the per-run directories and empty input files beneath `run_root` for the run's subject."""
    state = run_root / "state" / subject.head_sha
    layout = RunLayout(
        root=run_root,
        checkout=run_root / "candidate" / subject.head_sha,
        invocation=run_root / "invocation",
        home=run_root / "home",
        xdg_config=run_root / "xdg-config",
        xdg_cache=run_root / "xdg-cache",
        xdg_data=run_root / "xdg-data",
        temporary=run_root / "tmp",
        artifacts=state / "artifacts",
        action_cache=state / "actions",
        cache_server=state / "workflow-cache",
        event_path=state / "event.json",
        env_file=state / "empty.env",
        secret_file=state / "empty.secrets",
        var_file=state / "empty.vars",
        input_file=state / "empty.input",
    )
    for directory in (
        layout.invocation,
        layout.home,
        layout.xdg_config,
        layout.xdg_cache,
        layout.xdg_data,
        layout.temporary,
        layout.artifacts,
        layout.action_cache,
        layout.cache_server,
        layout.event_path.parent,
    ):
        directory.mkdir(parents=True, exist_ok=True)
    for empty_file in (
        layout.env_file,
        layout.secret_file,
        layout.var_file,
        layout.input_file,
    ):
        empty_file.write_text("", encoding="utf-8")
    return layout


def controlled_act_environment(layout: RunLayout, slot: int = 0) -> dict[str, str]:
    """The complete host environment visible to act and the Docker CLI; no ambient values survive.

    An isolated slot adds exactly one assignment, its daemon's socket, set
    here from the slot number and never inherited. isolated_command_prefix
    reads the same assignment to enter that slot's network namespace, so the
    endpoint and the namespace cannot disagree.
    """
    environment = {
        "PATH": SAFE_PATH,
        "HOME": str(layout.home),
        "XDG_CONFIG_HOME": str(layout.xdg_config),
        "XDG_CACHE_HOME": str(layout.xdg_cache),
        "XDG_DATA_HOME": str(layout.xdg_data),
        "TMPDIR": str(layout.temporary),
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
    }
    selected = ReplaySlot(slot)
    if selected.isolated:
        environment["DOCKER_HOST"] = selected.docker_host
    return environment


def slot_of_environment(env: Mapping[str, str]) -> int:
    """The isolated slot whose daemon `env` addresses, or 0 for the default daemon.

    Only a slot socket the runner itself assigns is accepted; any other
    endpoint, and any Docker context or configuration override, is a Refusal.
    """
    overrides = sorted(
        name for name in ("DOCKER_CONFIG", "DOCKER_CONTEXT") if name in env
    )
    if overrides:
        raise Refusal(
            "controlled environment carries a Docker endpoint override: "
            + ", ".join(overrides)
        )
    endpoint = env.get("DOCKER_HOST")
    if endpoint is None:
        return 0
    match = SLOT_DOCKER_HOST_RE.fullmatch(endpoint)
    if match is None or int(match.group(1)) > SLOT_LIMIT:
        raise Refusal(
            f"refusing a Docker endpoint that is not a replay slot socket: {endpoint!r}"
        )
    return int(match.group(1))


def refuse_inherited_docker_endpoint(environ: Mapping[str, str]) -> None:
    """Refuse an invoking environment that names a Docker endpoint; only --slot selects a daemon."""
    inherited = sorted(name for name in INHERITED_DOCKER_VARIABLES if name in environ)
    if inherited:
        raise Refusal(
            "the invoking environment sets "
            + ", ".join(inherited)
            + "; a Docker daemon is selected only by --slot N (0 is the default "
            "local daemon), never inherited: unset them and choose a slot"
        )


def select_slot(
    number: int | None, root: pathlib.Path | None, *, use_sudo: bool
) -> ReplaySlot:
    """The replay slot the command line names; slot 0 when it names none.

    An isolated slot needs --sudo (it starts a daemon) and its own CPUs on this
    host; --slot-root belongs to isolated slots only.
    """
    slot = ReplaySlot(
        0 if number is None else number,
        DEFAULT_SLOT_ROOT if root is None else root,
    )
    if not slot.isolated:
        if root is not None:
            raise Refusal(
                "--slot-root applies only to an isolated slot (--slot 1 or higher)"
            )
        return slot
    if not use_sudo:
        raise Refusal(
            f"replay slot {slot.number} runs its own Docker daemon and requires --sudo"
        )
    return slot


def validate_isolation_layout(layout: RunLayout) -> None:
    """Refuse any effective act config/input planted in the private boundary."""
    forbidden = (
        layout.xdg_config / "act" / "actrc",
        layout.home / ".actrc",
        layout.invocation / ".actrc",
        layout.invocation / ".env",
        layout.invocation / ".secrets",
        layout.invocation / ".vars",
        layout.invocation / ".input",
    )
    for path in forbidden:
        if path.exists() or path.is_symlink():
            raise Refusal(f"private act boundary contains ambient input: {path}")
    for path in (
        layout.env_file,
        layout.secret_file,
        layout.var_file,
        layout.input_file,
    ):
        try:
            info = path.lstat()
            content = path.read_bytes()
        except OSError as exc:
            raise Refusal(f"cannot verify explicit empty act input {path}: {exc}") from exc
        if not stat.S_ISREG(info.st_mode) or content:
            raise Refusal(f"explicit act input is not an empty regular file: {path}")


def expected_submodule_config() -> dict[str, str]:
    """The `git config` keys and values the trusted .gitmodules manifest must equal."""
    expected: dict[str, str] = {}
    for name, path, url in TRUSTED_SUBMODULES:
        expected[f"submodule.{name}.path"] = path
        expected[f"submodule.{name}.url"] = url
    return expected


def validate_submodule_manifest(
    checkout: pathlib.Path, commit: str, gitlinks: Sequence[str]
) -> None:
    """Validate the committed manifest before any candidate-directed fetch."""
    _mode, oid = expected_file(checkout, commit, ".gitmodules")
    size_text = git_capture(
        checkout,
        ["cat-file", "-s", oid],
        home=checkout.parent,
        description="candidate .gitmodules size check",
    )
    try:
        size = int(size_text)
    except ValueError as exc:
        raise Refusal("Git returned an invalid .gitmodules blob size") from exc
    if not 0 <= size <= MAX_GITMODULES_BYTES:
        raise Refusal(
            f".gitmodules exceeds the {MAX_GITMODULES_BYTES}-byte safety limit"
        )

    raw = git_capture(
        checkout,
        ["config", "--null", "--list", f"--blob={commit}:.gitmodules"],
        home=checkout.parent,
        description="candidate .gitmodules parse",
    )
    actual: dict[str, str] = {}
    records = raw.split("\0")
    if records and records[-1] == "":
        records.pop()
    for record in records:
        if "\n" not in record:
            raise Refusal("candidate .gitmodules contains a malformed entry")
        key, value = record.split("\n", 1)
        if key in actual:
            raise Refusal(f"candidate .gitmodules repeats {key!r}")
        actual[key] = value

    expected = expected_submodule_config()
    if actual != expected:
        missing = sorted(expected.keys() - actual.keys())
        unexpected = sorted(actual.keys() - expected.keys())
        changed = sorted(
            key
            for key in expected.keys() & actual.keys()
            if expected[key] != actual[key]
        )
        details: list[str] = []
        if missing:
            details.append(f"missing {missing[0]!r}")
        if unexpected:
            details.append(f"unexpected {unexpected[0]!r}")
        if changed:
            details.append(f"changed {changed[0]!r}")
        raise Refusal(
            "candidate .gitmodules differs from the trusted manifest"
            + (f" ({'; '.join(details)})" if details else "")
        )

    expected_gitlinks = {path for _name, path, _url in TRUSTED_SUBMODULES}
    actual_gitlinks = set(gitlinks)
    if actual_gitlinks != expected_gitlinks or len(gitlinks) != len(actual_gitlinks):
        raise Refusal("candidate gitlinks differ from the trusted submodule paths")


def initialize_required_submodules(checkout: pathlib.Path, home: pathlib.Path) -> None:
    """Fetch only the HTTPS dependencies approved by the trusted manifest."""
    capture(
        [
            *git_prefix(),
            "-C",
            str(checkout),
            "submodule",
            "update",
            "--init",
            "--",
            *REQUIRED_SUBMODULES,
        ],
        cwd=checkout,
        env=git_environment(home),
        description="trusted public pinned submodule materialization",
    )


def require_exact_fetched_refs(
    run: ValidatedRun, fetched_base: str, fetched_head: str
) -> None:
    """Refuse any ref movement since metadata lookup and the base resolve.

    A branch run fetches one ref, its live tip: the caller passes that tip as
    both `fetched_base` and `fetched_head`, and its commit is checked against
    the tip's history afterwards (verify_branch_history).
    """
    if run.pr is not None and fetched_head != run.head_sha:
        head_ref = run.pr.head_ref
        raise Refusal(
            f"remote head {head_ref} moved from {run.head_sha} to "
            f"{fetched_head} between metadata lookup and fetch; discard this run"
        )
    if fetched_base != run.validation_base:
        raise Refusal(
            f"remote {run.base_ref} moved from {run.validation_base} to "
            f"{fetched_base} between the invocation-time base resolve and "
            "fetch; re-run to resolve the new tip"
        )


def verify_branch_history(run: ValidatedRun, checkout: pathlib.Path, home: pathlib.Path) -> BranchPush:
    """Check a branch run's commit and push base against the fetched history, once, before any job.

    Pushes to an integration branch cannot be forced, so every commit that
    was ever its tip is on the first-parent history of its live tip, and the
    replayed commit must be on it: an unmerged PR head is not, and neither is
    a commit a merge brought in through its second parent. Not every commit
    on that history was a tip (a rebase merge lands several at once); each
    is a commit of the branch's first-parent line, which is what is proved. The
    commit's own first-parent history is the rest of that list, from the
    commit on. The push's ``before`` is the commit's first parent, or the
    caller's ``--before`` (a batch names the previous batch), which must be
    on that history too, an earlier tip: a side-branch ancestor would narrow
    the range the push-range gates judge.
    """
    branch = run.branch
    if branch is None:
        raise Refusal("only a branch run has a branch history to verify")
    tip_history = git_capture(
        checkout, ["rev-list", "--first-parent", branch.tip],
        home=home, description=f"{branch.ref} first-parent history",
    ).split()
    if branch.head_sha not in tip_history:
        raise Refusal(
            f"{branch.head_sha} was never a {branch.ref} tip: it is not on the "
            f"first-parent history of the live tip {branch.tip}"
        )
    earlier = tip_history[tip_history.index(branch.head_sha) + 1:]
    if branch.before is None:
        if not earlier:
            raise Refusal(f"{branch.ref} commit {branch.head_sha} has no parent to push from")
        before = earlier[0]
    elif branch.before == branch.head_sha:
        raise Refusal("--before names the replayed commit itself; a push range must not be empty")
    elif branch.before not in earlier:
        raise Refusal(
            f"--before {branch.before} is not on the first-parent history of {branch.ref} "
            f"commit {branch.head_sha}: it was never an earlier {branch.ref} tip"
        )
    else:
        before = branch.before
    tree = git_capture(checkout, ["rev-parse", f"{branch.head_sha}^{{tree}}"],
                       home=home, description="branch commit tree")
    return BranchPush(run.repository, f"refs/heads/{branch.ref}", branch.head_sha, tree,
                      branch.tip, before, branch.drill)


def materialize_remote_head(
    run: ValidatedRun, layout: RunLayout
) -> BranchPush | None:
    """Fetch the public same-repository refs into a new credential-free repo and check out the candidate.

    A PR run fetches the PR head and its base, and returns None. A branch run
    fetches only the branch, checks its commit and push base against that
    history before reading the commit's tree (an unmerged PR head is not
    even fetched), and returns that verified push (verify_branch_history).
    """
    subject = run.subject
    repository = run.repository
    base_refspec, base_tracking = base_fetch_refs(run)
    checkout = layout.checkout
    checkout.mkdir(parents=True)
    env = git_environment(layout.home)
    prefix = git_prefix()
    capture(
        [*prefix, "init", "--quiet", str(checkout)],
        cwd=layout.root,
        env=env,
        description="isolated candidate repository creation",
    )
    remote_url = f"https://github.com/{repository}.git"
    capture(
        [*prefix, "-C", str(checkout), "remote", "add", "origin", remote_url],
        cwd=layout.root,
        env=env,
        description="isolated candidate remote setup",
    )
    capture(
        [
            *prefix,
            "-C",
            str(checkout),
            "fetch",
            "--force",
            "--no-tags",
            "origin",
            base_refspec,
            *([f"refs/pull/{run.pr.number}/head:refs/remotes/origin/pr/{run.pr.number}"]
              if run.pr is not None else []),
        ],
        cwd=layout.root,
        env=env,
        description="exact remote PR/base fetch" if run.pr is not None else "exact remote branch fetch",
    )
    fetched_base = git_capture(
        checkout,
        ["rev-parse", f"{base_tracking}^{{commit}}"],
        home=layout.home,
        description="fetched base verification",
    )
    if run.pr is not None:
        fetched_head = git_capture(
            checkout,
            ["rev-parse", f"refs/remotes/origin/pr/{run.pr.number}^{{commit}}"],
            home=layout.home,
            description="fetched PR head verification",
        )
    else:
        fetched_head = fetched_base
    require_exact_fetched_refs(run, fetched_base, fetched_head)
    push = None if run.branch is None else verify_branch_history(run, checkout, layout.home)
    tree = git_capture(
        checkout,
        ["ls-tree", "-r", subject.head_sha],
        home=layout.home,
        description="candidate tree mode check",
    )
    gitlinks: list[str] = []
    for line in tree.splitlines():
        if line.startswith("120000 "):
            path = line.split("\t", 1)[-1]
            raise Refusal(f"candidate tree contains unsupported symlink: {path}")
        if line.startswith("160000 "):
            gitlinks.append(line.split("\t", 1)[-1])
    validate_submodule_manifest(checkout, subject.head_sha, gitlinks)
    capture(
        [*prefix, "-C", str(checkout), "checkout", "--quiet", "--detach", subject.head_sha],
        cwd=layout.root,
        env=env,
        description="exact candidate checkout",
    )
    # A hosted checkout presents each uninitialised gitlink as an empty path;
    # docs link checks intentionally run before selected submodules are fetched.
    # Fresh Git versions may omit those empty directories, so materialise only
    # the checked gitlink paths. Empty directories do not dirty the checkout.
    for relative in gitlinks:
        target = (checkout / relative).resolve()
        if not target.is_relative_to(checkout):
            raise Refusal(f"candidate gitlink escapes the checkout: {relative}")
        target.mkdir(parents=True, exist_ok=True)
    if push is not None:
        require_reviewed_branch_workflows(checkout)
    return push


# BEGIN BRANCH WORKFLOW PINS
BRANCH_WORKFLOWS = {
    ".github/workflows/docs.yml": "6b8d9d1f2e0c4472cebb201f622f45552b3beacf1781e08b37a286bce11ea7be",
    ".github/workflows/elaborate.yml": "2a41029ee68989cb229dda6cbe0e96fd3f6255d354f22a8525a643c0679fb112",
    ".github/workflows/rtl-fast.yml": "e0a89b82d7177f717da34912ea6a38f7a98f5341a7d5886bbb1890873996dc7c",
    ".github/workflows/rtl.yml": "67c4cfcbfab838fa9841bd94b7c56b0d29b8b196ba249c795bf09b39d231e731",
}
# END BRANCH WORKFLOW PINS


def require_reviewed_branch_workflows(checkout: pathlib.Path) -> None:
    """Refuse a branch commit whose workflow files are not exactly the reviewed set.

    act replays the commit's own workflows, not the runner's, and a batch, a
    retry and a bisect step must each run every job. The self-test proves
    that for the reviewed workflows: every RTL gate runs on a docs-only push
    (selftest_branch_scope) and only the physical gPTP job skips
    (selftest_branch_job_conditions). So every file under .github/workflows/
    must be byte-identical to BRANCH_WORKFLOWS, which is part of this runner's
    own pinned bytes (scripts/generate_ci_evidence_pins.py writes it), and no
    other file may be there. A commit with other workflow bytes is out of
    scope for a branch run, and is refused before any receipt.
    """
    directory = checkout / ".github/workflows"
    found: dict[str, str] = {}
    for item in sorted(directory.rglob("*")) if directory.is_dir() else ():
        relative = item.relative_to(checkout).as_posix()
        if item.is_symlink() or not (item.is_file() or item.is_dir()):
            raise Refusal(f"branch commit workflow path is not a regular file or directory: {relative}")
        if item.is_file():
            found[relative] = hashlib.sha256(item.read_bytes()).hexdigest()
    differences = sorted(
        [f"{name} differs" for name in found.keys() & BRANCH_WORKFLOWS.keys()
         if found[name] != BRANCH_WORKFLOWS[name]]
        + [f"{name} is not reviewed" for name in found.keys() - BRANCH_WORKFLOWS.keys()]
        + [f"{name} is missing" for name in BRANCH_WORKFLOWS.keys() - found.keys()])
    if differences:
        raise Refusal("this commit's workflows are not the reviewed set (" + "; ".join(differences)
                      + "); a branch run replays only commits whose .github/workflows/ is byte-identical "
                      "to the runner's BRANCH_WORKFLOWS")


def read_regular_file_bounded(
    root: pathlib.Path,
    relative: str,
    *,
    maximum: int,
    description: str,
) -> tuple[bytes, os.stat_result]:
    """Read one regular file beneath root without following any symlink."""
    relative_path = pathlib.PurePosixPath(relative)
    parts = relative_path.parts
    display = root / relative
    if (
        relative_path.is_absolute()
        or not parts
        or any(part in ("", ".", "..") for part in parts)
    ):
        raise Refusal(f"{description} has an unsafe relative path: {relative}")
    directory_flags = os.O_RDONLY | os.O_CLOEXEC | os.O_DIRECTORY | os.O_NOFOLLOW
    file_flags = os.O_RDONLY | os.O_CLOEXEC | os.O_NONBLOCK | os.O_NOFOLLOW
    descriptors: list[int] = []
    try:
        current = os.open(root, directory_flags)
        descriptors.append(current)
        for component in parts[:-1]:
            current = os.open(component, directory_flags, dir_fd=current)
            descriptors.append(current)
        selected = os.open(parts[-1], file_flags, dir_fd=current)
        descriptors.append(selected)
        info = os.fstat(selected)
        if not stat.S_ISREG(info.st_mode):
            raise Refusal(f"{description} is not a regular file: {display}")
        if info.st_size > maximum:
            raise Refusal(
                f"{description} exceeds the {maximum}-byte safety limit: {display}"
            )
        chunks: list[bytes] = []
        total = 0
        while total <= maximum:
            chunk = os.read(selected, min(65536, maximum + 1 - total))
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
        if total > maximum:
            raise Refusal(
                f"{description} exceeds the {maximum}-byte safety limit: {display}"
            )
        return b"".join(chunks), info
    except Refusal:
        raise
    except OSError as exc:
        raise Refusal(f"cannot safely read {description} {display}: {exc}") from exc
    finally:
        for descriptor in reversed(descriptors):
            try:
                os.close(descriptor)
            except OSError:
                pass


def load_workflow(root: pathlib.Path, relative: str) -> dict[str, object]:
    """The workflow mapping at `relative`, parsed without anchors, aliases, or duplicate keys."""
    path = root / relative
    try:
        raw, _info = read_regular_file_bounded(
            root,
            relative,
            maximum=MAX_WORKFLOW_BYTES,
            description="workflow",
        )
    except ValueError as exc:
        raise Refusal(f"cannot safely read workflow {path}: {exc}") from exc
    try:
        text = raw.decode("utf-8", errors="strict")
    except UnicodeError as exc:
        raise Refusal(f"workflow is not valid UTF-8: {path}") from exc
    if re.search(r"(^|[\s\[{,])[&*][A-Za-z0-9_-]+", text):
        raise Refusal(f"workflow YAML anchors/aliases are unsupported: {path}")
    try:
        import yaml
        from yaml.constructor import ConstructorError
    except ImportError as exc:
        raise Refusal("PyYAML is required for workflow sandbox validation") from exc

    class UniqueKeyLoader(yaml.BaseLoader):
        def construct_mapping(
            self, node: yaml.MappingNode, deep: bool = False
        ) -> dict[str, object]:
            """Construct a mapping, refusing non-string or duplicate keys."""
            mapping = {}
            for key_node, value_node in node.value:
                key = self.construct_object(key_node, deep=deep)
                if not isinstance(key, str):
                    raise ConstructorError(
                        "while constructing a mapping",
                        node.start_mark,
                        "workflow mapping keys must be strings",
                        key_node.start_mark,
                    )
                if key in mapping:
                    raise ConstructorError(
                        "while constructing a mapping",
                        node.start_mark,
                        f"duplicate workflow key {key!r}",
                        key_node.start_mark,
                    )
                mapping[key] = self.construct_object(value_node, deep=deep)
            return mapping

    UniqueKeyLoader.add_constructor(
        yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG,
        UniqueKeyLoader.construct_mapping,
    )
    try:
        loaded = yaml.load(text, Loader=UniqueKeyLoader)
    except (yaml.YAMLError, UnicodeError) as exc:
        raise Refusal(f"cannot safely parse workflow {path}: {exc}") from exc
    if not isinstance(loaded, dict):
        raise Refusal(f"workflow is not a mapping: {path}")
    return loaded


def validate_workflow_sandbox(root: pathlib.Path, workflows: Sequence[str]) -> None:
    """Reject workflow features that can ask host Docker for extra authority."""
    for workflow in workflows:
        relative = WORKFLOWS[workflow]
        document = load_workflow(root, relative)
        jobs = document.get("jobs")
        if not isinstance(jobs, dict) or not jobs:
            raise Refusal(f"workflow has no jobs mapping: {relative}")
        for job_id, job in jobs.items():
            if not isinstance(job_id, str) or not isinstance(job, dict):
                raise Refusal(f"workflow {relative} has a malformed job")
            if "uses" in job:
                raise Refusal(
                    f"workflow {relative} job {job_id} uses a reusable workflow; "
                    "the trusted sandbox cannot inspect its container policy"
                )
            runs_on = job.get("runs-on")
            if runs_on not in RUNS_ON_LABELS:
                raise Refusal(
                    f"workflow {relative} job {job_id} runs on {runs_on!r}; only the "
                    f"literal label {' or '.join(RUNS_ON_LABELS)} is replayed"
                )
            if "container" in job or "services" in job:
                raise Refusal(
                    f"workflow {relative} job {job_id} requests job/service containers; "
                    "host mounts and container options are not allowed"
                )
            steps = job.get("steps")
            if not isinstance(steps, list) or not steps:
                raise Refusal(f"workflow {relative} job {job_id} has no steps list")
            for step_index, step in enumerate(steps):
                if not isinstance(step, dict):
                    raise Refusal(
                        f"workflow {relative} job {job_id} step {step_index} "
                        "is not a mapping"
                    )
                action = step.get("uses")
                if action is None:
                    continue
                if not isinstance(action, str) or action not in TRUSTED_ACTION_USES:
                    raise Refusal(
                        f"workflow {relative} job {job_id} step {step_index} uses "
                        f"unapproved action {action!r}; local, docker://, and "
                        "unaudited remote actions can execute through the host "
                        "Docker daemon"
                    )


def job_container_width(job: Mapping[str, object], where: str) -> int:
    """The job containers act 0.2.89 runs at once for one job: one, or its matrix's max-parallel.

    act runs min(max-parallel, legs) of a matrix job's legs at once, and never
    fewer than one. The leg count is not read, so a matrix job's width is that
    number's upper bound. A strategy or max-parallel this cannot read as act
    does (anything but a mapping, a literal decimal integer) is a Refusal.
    """
    strategy = job.get("strategy")
    if strategy is None:
        return 1
    if not isinstance(strategy, dict):
        raise Refusal(
            f"{where} has a strategy that is not a mapping; its concurrency cannot "
            "be derived"
        )
    if "matrix" not in strategy:
        return 1
    raw = strategy.get("max-parallel")
    if raw is None:
        return ACT_DEFAULT_MAX_PARALLEL
    if not isinstance(raw, str) or re.fullmatch(r"[0-9]{1,6}", raw) is None:
        raise Refusal(
            f"{where} max-parallel {raw!r} is not a literal integer; its "
            "concurrency cannot be derived"
        )
    return max(1, int(raw))


def replay_container_concurrency(root: pathlib.Path, workflows: Sequence[str]) -> int:
    """Bound actual matrix legs across workflows with the patched shared admission gate."""
    count = 0
    for workflow in workflows:
        relative = WORKFLOWS[workflow]
        jobs = load_workflow(root, relative).get("jobs")
        if not isinstance(jobs, dict) or not jobs:
            raise Refusal(f"workflow has no jobs mapping: {relative}")
        for job_id, job in jobs.items():
            if not isinstance(job, dict):
                raise Refusal(f"workflow {relative} has a malformed job")
            count += job_container_width(job, f"workflow {relative} job {job_id}")
    return min(JOB_GEOMETRY.get().jobs, count)


def parse_action_reference(spec: str) -> RemoteAction | None:
    """The remote action `spec` names; None for a `./` local or `docker://` step; any other shape is a Refusal."""
    if spec.startswith("./") or spec.startswith("docker://"):
        return None
    match = ACTION_REFERENCE_RE.fullmatch(spec)
    if match is None:
        raise Refusal(f"step uses {spec!r}, which is not of the form owner/repo[/path]@ref")
    owner, repo, path, ref = match.groups()
    return RemoteAction(spec=spec, owner=owner, repo=repo, path=path or "", ref=ref)


def workflow_step_uses(root: pathlib.Path, relative: str) -> list[str]:
    """Every step-level `uses:` string in the workflow at `relative` beneath `root`, in document order."""
    document = load_workflow(root, relative)
    jobs = document.get("jobs")
    if not isinstance(jobs, dict):
        raise Refusal(f"workflow has no jobs mapping: {relative}")
    uses: list[str] = []
    for job in jobs.values():
        steps = job.get("steps") if isinstance(job, dict) else None
        for step in steps if isinstance(steps, list) else ():
            if isinstance(step, dict) and isinstance(step.get("uses"), str):
                uses.append(step["uses"])
    return uses


def collect_workflow_actions(
    root: pathlib.Path, relatives: Sequence[str]
) -> tuple[RemoteAction, ...]:
    """The distinct remote actions the workflows at `relatives` use, sorted by `uses:` string.

    Local and `docker://` steps are not remote actions and are skipped here;
    the sandbox scan, which runs first, is what refuses them. Two distinct
    references that act would read from one cache directory are refused,
    because act re-clones a directory whose origin URL is not the one it
    expects, and in offline mode that is the race this step exists to end.
    """
    actions: dict[str, RemoteAction] = {}
    for relative in relatives:
        for spec in workflow_step_uses(root, relative):
            action = parse_action_reference(spec)
            if action is not None:
                actions.setdefault(spec, action)
    keyed: dict[str, str] = {}
    for spec, action in sorted(actions.items()):
        other = keyed.setdefault(action.cache_key, spec)
        if other != spec:
            raise Refusal(
                f"actions {other} and {spec} share act's cache directory {action.cache_key}"
            )
    return tuple(action for _spec, action in sorted(actions.items()))


def action_cache_directory(layout: RunLayout, action: RemoteAction) -> pathlib.Path:
    """Where act reads `action` from beneath this run's `--action-cache-path`."""
    return layout.action_cache / action.cache_key


def resolve_action_commit(
    directory: pathlib.Path,
    action: RemoteAction,
    *,
    home: pathlib.Path,
    run_git: Callable[..., str],
) -> str:
    """The commit `action.ref` names in the clone at `directory`, tried as act does: tag, origin branch, SHA.

    `git checkout --detach <name>` cannot take a branch that exists only as
    `origin/<name>` after a fresh clone, so the ref is resolved first, in
    the order act's own duck-typing uses, and the checkout takes the SHA.
    """
    failures: list[str] = []
    for candidate in (
        f"refs/tags/{action.ref}",
        f"refs/remotes/origin/{action.ref}",
        action.ref,
    ):
        try:
            resolved = run_git(
                [
                    *git_prefix(),
                    "-C",
                    str(directory),
                    "rev-parse",
                    "--verify",
                    "--quiet",
                    "--end-of-options",
                    f"{candidate}^{{commit}}",
                ],
                cwd=directory,
                env=git_environment(home),
                description=f"action {action.spec} resolve of {candidate}",
            )
        except Refusal as exc:
            failures.append(str(exc))
            continue
        if SHA_RE.fullmatch(resolved):
            return resolved
        failures.append(f"{candidate} resolved to {resolved!r}")
    raise Refusal(
        f"action {action.spec}: ref {action.ref!r} is neither a tag, an origin branch, "
        f"nor a commit of the clone ({'; '.join(failures)})"
    )


def materialize_action(
    layout: RunLayout, action: RemoteAction, run_git: Callable[..., str]
) -> str:
    """Clone `action` credential-free into its cache directory and check its ref out detached; the SHA."""
    directory = action_cache_directory(layout, action)
    env = git_environment(layout.home)
    run_git(
        [*git_prefix(), "clone", "--quiet", action.clone_url, str(directory)],
        cwd=layout.root,
        env=env,
        description=f"action {action.spec} clone",
    )
    commit = resolve_action_commit(directory, action, home=layout.home, run_git=run_git)
    run_git(
        [*git_prefix(), "-C", str(directory), "checkout", "--quiet", "--detach", commit],
        cwd=layout.root,
        env=env,
        description=f"action {action.spec} checkout",
    )
    return commit


def materialize_workflow_actions(
    layout: RunLayout,
    workflows: Sequence[str],
    *,
    dry_run: bool,
    run_git: Callable[..., str] = capture,
) -> tuple[RemoteAction, ...]:
    """Populate the run's action cache serially before act can start; under dry-run only print the plan.

    act materialises an action lazily from whichever sibling job reaches it
    first - a full clone into `<action-cache-path>/<key>` and a checkout of
    the ref - while the other siblings copy that same directory into their
    containers. A copy taken mid-checkout sees the default branch's files
    or a torn bundle (#337: `jest.config.ts` missing under
    `actions-cache@v4`; `__dirname` undefined in a truncated
    `dist/restore/index.js`). So the runner performs every clone itself,
    one at a time, and launches act with `--action-offline-mode` so no job
    fetches again. Each job still force-checks-out and hard-resets the
    populated clone to the same ref, which leaves its files as they are; the
    pinned dispatcher copies it only between checkouts. The audited set is
    re-checked here rather than inherited from the sandbox scan's position
    in the sequence: this is the step that puts candidate-named repositories
    on the network.
    """
    actions = collect_workflow_actions(
        layout.checkout, [WORKFLOWS[workflow] for workflow in workflows]
    )
    for action in actions:
        if action.spec not in TRUSTED_ACTION_USES:
            raise Refusal(
                f"action {action.spec} is outside the audited set and is not cloned"
            )
    for action in actions:
        if dry_run:
            directory = action_cache_directory(layout, action)
            emit_flushed(
                f"act-ci: action {action.spec} planned at {directory} (dry-run, not cloned)"
            )
            continue
        commit = materialize_action(layout, action, run_git)
        emit_flushed(f"act-ci: action {action.spec} materialised at {commit}")
    return actions


def act_container_name(*parts: str) -> str:
    """Mirror act 0.2.89 ``createContainerName``; the self-test pins it to a live name."""
    sanitized = re.sub(r"[^a-zA-Z0-9]", "-", "-".join(parts)).replace("--", "-")
    digest = hashlib.sha256(sanitized.encode("ascii")).hexdigest()
    return f"{sanitized[:63].strip('-')}-{digest}"


def act_job_volume_prefix(workflow_name: object) -> str:
    """The name prefix act gives every job volume of one workflow name."""
    if not isinstance(workflow_name, str) or not workflow_name.strip():
        raise Refusal(
            "workflow must declare a non-empty name; act derives job volume "
            "names from it"
        )
    if workflow_name.strip() in ("null", "Null", "NULL", "~"):
        # The sandbox loader keeps YAML scalars as strings; act's decoder reads
        # these as no name and falls back to the file name.
        raise Refusal(
            f"workflow name {workflow_name!r} is a YAML null literal, which act "
            "reads as no name"
        )
    prefix = re.sub(r"[^a-zA-Z0-9]", "-", f"act-{workflow_name}/").replace(
        "--", "-"
    )
    if len(prefix) > 63 or not ACT_JOB_VOLUME_PREFIX_RE.fullmatch(prefix):
        raise Refusal(
            f"workflow name {workflow_name!r} yields an unleasable act "
            "job-volume prefix"
        )
    return prefix


def workflow_job_volume_scope(
    root: pathlib.Path, workflows: Sequence[str]
) -> dict[str, str]:
    """Map each selected workflow alias to the act job-volume prefix it leases."""
    scope: dict[str, str] = {}
    for workflow in workflows:
        relative = WORKFLOWS[workflow]
        document = load_workflow(root, relative)
        try:
            scope[workflow] = act_job_volume_prefix(document.get("name"))
        except Refusal as exc:
            raise Refusal(f"workflow {relative}: {exc}") from exc
    # act separates the workflow and job segments with the same "-" it uses
    # inside them, so one prefix extending another could not be told apart.
    prefixes = set(scope.values())
    for prefix in sorted(prefixes):
        for other in sorted(prefixes):
            if other != prefix and other.startswith(prefix):
                raise Refusal(
                    f"workflow name prefixes {prefix!r} and {other!r} overlap; "
                    "their act job volumes could not be told apart"
                )
    return scope


def is_leased_act_job_volume(boundary: DockerBoundary, name: str) -> bool:
    """True when act's name shape matches and a leased prefix owns the name."""
    return bool(ACT_JOB_VOLUME_RE.fullmatch(name)) and any(
        name.startswith(prefix) for prefix in boundary.job_volume_prefixes
    )


def build_event(run: ValidatedRun, push: BranchPush | None = None) -> dict[str, object]:
    """The smallest event payload every repository workflow consumes.

    A branch run presents the push that made its commit the tip, from the
    verified `push` (verify_branch_history): ``ref``, ``before`` and
    ``after``, with ``created``, ``deleted`` and ``forced`` false as on a
    real push. act v0.2.89 takes github.ref from ``ref`` and, only when
    ``deleted`` is false, github.sha from ``after``. The workflows then
    judge the whole tree, not the push range: rtl.yml and elaborate.yml treat
    any non-PR event as exhaustive, and rtl-fast.yml lists every file as
    changed for a push under act. Only docs.yml's added-line em-dash gate
    reads ``before``. The rest of this docstring is about the pull_request
    payload, which is unchanged byte for byte.

    Hosted scope compares the synthetic merge with its first parent, the
    live base that job builds on. Replay checks out the PR head instead,
    so with ACT=true the three selectors resolve the payload's base ref to
    refs/remotes/origin/<base-ref>, fetched and verified by
    materialize_remote_head against run.validation_base. After requiring a
    unique merge base, they compose live and head with merge-tree --write-tree
    and compare live to that tree, never the frozen recorded base oid.
    This matches hosted paths even when dev renamed a page into a gate-read
    path or independently made the same RTL edit. A head-only merge-base
    diff can miss the renamed gate input, so it cannot stand in for composition.
    Missing or multiple merge bases and merge conflicts refuse classification. Full-history
    checkouts preserve the ancestry. A lane that merges newer dev and restores
    its RTL therefore stays relevant, while stale-base docs stay docs-only.
    The merge-train candidate banks validate composition before every merge.

    The trust and fetch checks still read run.validation_base directly.
    The recorded oid remains metadata for diagnostics, not a scope input.
    """
    if run.branch is not None:
        if (push is None or push.head != run.branch.head_sha
                or push.ref != f"refs/heads/{run.branch.ref}" or push.tip != run.validation_base):
            raise Refusal("a branch run's push event needs its own verified push (verify_branch_history)")
        return {
            "ref": push.ref,
            "before": push.before,
            "after": push.head,
            "created": False,
            "deleted": False,
            "forced": False,
            "repository": {
                "full_name": run.repository,
                "default_branch": DEFAULT_BASE,
            },
            "head_commit": {"id": push.head},
        }
    pr = run.pr  # a run names exactly one subject (ValidatedRun), so this is the PR
    repository = run.repository
    action = "synchronize" if pr.draft else "ready_for_review"
    return {
        "action": action,
        "number": pr.number,
        "repository": {
            "full_name": repository,
            "default_branch": DEFAULT_BASE,
        },
        "pull_request": {
            "number": pr.number,
            "draft": pr.draft,
            "html_url": pr.url,
            "base": {
                "ref": pr.base_ref,
                "sha": pr.base_sha,
                "repo": {"full_name": repository},
            },
            "head": {
                "ref": pr.head_ref,
                "sha": pr.head_sha,
                "repo": {"full_name": pr.head_repo},
            },
        },
    }


def isolated_command_prefix(
    executable: str, use_sudo: bool, env: Mapping[str, str]
) -> list[str]:
    """`executable` alone, or under sudo a `sudo -n -- env -i` prefix carrying exactly `env`.

    An isolated slot's endpoint in `env` also enters that slot's network
    namespace, so act binds its servers to the slot's own bridge gateway.
    """
    slot = slot_of_environment(env)
    if not use_sudo:
        if slot:
            raise Refusal(
                f"replay slot {slot} is reachable only through --sudo"
            )
        return [executable]
    namespace = (
        [require_tool("nsenter"), f"--net={ReplaySlot(slot).netns_path}", "--"]
        if slot
        else []
    )
    assignments = [f"{key}={value}" for key, value in sorted(env.items())]
    return [
        require_tool("sudo"),
        "-n",
        "--",
        *namespace,
        require_tool("env"),
        "-i",
        *assignments,
        executable,
    ]


def docker_prefix(use_sudo: bool, env: Mapping[str, str]) -> list[str]:
    """The isolated command prefix for the host docker executable."""
    return isolated_command_prefix(require_tool("docker"), use_sudo, env)


def run_docker(
    arguments: Sequence[str],
    *,
    context: CommandContext,
    description: str,
    check: bool = True,
    timeout: float = DOCKER_COMMAND_TIMEOUT,
    run_command: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> subprocess.CompletedProcess[str]:
    """One Docker CLI command's completed result; a timeout, launch error, or checked failure is a Refusal."""
    command = [*docker_prefix(context.use_sudo, context.env), *arguments]
    try:
        if run_command is subprocess.run:
            result = run_tracked_process_group_command(
                command,
                context=context,
                timeout=timeout,
            )
        else:
            result = run_command(
                command,
                cwd=context.cwd,
                env=dict(context.env),
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=timeout,
                check=False,
            )
    except subprocess.TimeoutExpired as exc:
        raise Refusal(f"{description} timed out") from exc
    except (OSError, UnicodeError) as exc:
        raise Refusal(f"cannot run {description}: {exc}") from exc
    if check and result.returncode != 0:
        detail = (result.stderr or "").strip().splitlines()
        suffix = f": {detail[-1]}" if detail else ""
        raise Refusal(f"{description} failed{suffix}")
    return result


def docker_reports_missing_toolcache(
    result: subprocess.CompletedProcess[str],
) -> bool:
    """Whether a failed `docker volume` result says the act tool-cache volume does not exist."""
    detail = (result.stderr or "").lower()
    return (
        result.returncode != 0
        and ACT_TOOLCACHE_VOLUME in detail
        and "no such volume" in detail
    )


def docker_reports_missing_volume(
    result: subprocess.CompletedProcess[str], name: str
) -> bool:
    """True only when Docker itself says this exact volume does not exist."""
    detail = (result.stderr or "").lower()
    return (
        result.returncode != 0
        and name.lower() in detail
        and "no such volume" in detail
    )


def list_docker_volume_names(
    *,
    context: CommandContext,
    docker_command: Callable[..., subprocess.CompletedProcess[str]] = run_docker,
) -> list[str]:
    """Every volume name the daemon lists; a failed inventory is a refusal."""
    result = docker_command(
        ["volume", "ls", "--quiet"],
        context=context,
        description="Docker volume inventory",
        check=False,
    )
    if result.returncode != 0:
        detail = (result.stderr or "").strip().splitlines()
        suffix = f": {detail[-1]}" if detail else ""
        raise Refusal(f"Docker volume inventory failed{suffix}")
    names: list[str] = []
    for line in (result.stdout or "").splitlines():
        name = line.strip()
        if not name:
            continue
        if not DOCKER_VOLUME_NAME_RE.fullmatch(name):
            raise Refusal("Docker returned a malformed volume name")
        names.append(name)
    return names


def docker_volume_record(
    name: str,
    *,
    context: CommandContext,
    docker_command: Callable[..., subprocess.CompletedProcess[str]] = run_docker,
) -> Mapping[str, object] | None:
    """The inspected volume, or None only when Docker reports it absent."""
    result = docker_command(
        ["volume", "inspect", name],
        context=context,
        description=f"volume {name} inspection",
        check=False,
    )
    if result.returncode != 0:
        if docker_reports_missing_volume(result, name):
            return None
        detail = (result.stderr or "").strip().splitlines()
        suffix = f": {detail[-1]}" if detail else ""
        raise Refusal(f"cannot inspect volume {name}{suffix}")
    try:
        volumes = json.loads(result.stdout)
        volume = volumes[0]
    except (json.JSONDecodeError, IndexError, KeyError, TypeError) as exc:
        raise Refusal(f"Docker returned malformed metadata for volume {name}") from exc
    if (
        not isinstance(volumes, list)
        or len(volumes) != 1
        or not isinstance(volume, dict)
        or volume.get("Name") != name
    ):
        raise Refusal(f"Docker returned malformed metadata for volume {name}")
    return volume


def require_act_job_volumes_absent(
    boundary: DockerBoundary,
    *,
    context: CommandContext,
    docker_command: Callable[..., subprocess.CompletedProcess[str]] = run_docker,
) -> None:
    """Refuse before any mutation when act would reuse a job volume nobody owns."""
    if not boundary.job_volume_prefixes:
        raise Refusal("Docker boundary leases no act job-volume scope")
    present = [
        name
        for name in list_docker_volume_names(
            context=context, docker_command=docker_command
        )
        if is_leased_act_job_volume(boundary, name)
    ]
    if present:
        raise Refusal(
            "act job volume(s) already exist inside this run's lease scope: "
            + ", ".join(present)
            + "; act derives these names from workflow and job names rather "
            "than the run token, so a pre-existing one would become the "
            "candidate's workspace or environment; serialize every act runner, "
            "prove no container uses them, then remove them before retrying"
        )


def owned_volume_mounts(
    inventory: Sequence[Mapping[str, object]], owned: set[str]
) -> list[str]:
    """Named volumes mounted by owned containers.

    The leased tool cache is excluded, and so is every anonymous volume,
    whose 64-hex name is removed with its container.
    """
    names: set[str] = set()
    for item in inventory:
        if item.get("Id") not in owned:
            continue
        mounts = item.get("Mounts")
        if not isinstance(mounts, list):
            raise Refusal("owned act container has malformed mount metadata")
        for mount in mounts:
            if not isinstance(mount, dict) or mount.get("Type") != "volume":
                continue
            name = mount.get("Name")
            if not isinstance(name, str) or not DOCKER_VOLUME_NAME_RE.fullmatch(name):
                raise Refusal("owned act container mounts a malformed volume name")
            if name != ACT_TOOLCACHE_VOLUME and not DOCKER_ID_RE.fullmatch(name):
                names.add(name)
    return sorted(names)


def absence_window_seconds(
    absence: AbsenceWindow | None,
    docker_command: Callable[..., subprocess.CompletedProcess[str]],
) -> float:
    """The window a real daemon must keep a removed volume absent; fakes get none."""
    clock = absence or AbsenceWindow()
    if clock.seconds is None:
        return DOCKER_MUTATION_STABLE_SECONDS if docker_command is run_docker else 0.0
    return clock.seconds


def remove_act_job_volume(
    name: str,
    *,
    context: CommandContext,
    docker_command: Callable[..., subprocess.CompletedProcess[str]] = run_docker,
    absence: AbsenceWindow | None = None,
) -> bool:
    """Remove one leased job volume without force and require stable absence.

    Returns whether the daemon still held the volume when removal began.
    """
    result = docker_command(
        ["volume", "rm", name],
        context=context,
        description=f"act job volume {name} removal",
        check=False,
    )
    removed = result.returncode == 0
    if result.returncode != 0 and not docker_reports_missing_volume(result, name):
        detail = (result.stderr or "").strip().splitlines()
        suffix = f": {detail[-1]}" if detail else ""
        raise Refusal(f"cannot remove act job volume {name}{suffix}")
    clock = absence or AbsenceWindow()
    window = absence_window_seconds(absence, docker_command)
    stable_since: float | None = None
    probes = 0
    while True:
        probes += 1
        if probes > 1000:
            raise Refusal(f"act job volume {name} absence window never elapsed")
        probe = docker_command(
            ["volume", "inspect", name],
            context=context,
            description=f"act job volume {name} absence check",
            check=False,
        )
        if probe.returncode == 0:
            raise Refusal(f"act job volume {name} survived removal")
        if not docker_reports_missing_volume(probe, name):
            detail = (probe.stderr or "").strip().splitlines()
            suffix = f": {detail[-1]}" if detail else ""
            raise Refusal(f"cannot verify act job volume {name} absence{suffix}")
        now = clock.monotonic()
        if stable_since is None:
            stable_since = now
        remaining = window - (now - stable_since)
        if remaining <= 1e-6:
            return removed
        clock.sleep(min(0.05, remaining))


def cleanup_act_job_volumes(
    boundary: DockerBoundary,
    observed: Sequence[str],
    *,
    context: CommandContext,
    docker_command: Callable[..., subprocess.CompletedProcess[str]] = run_docker,
) -> list[str]:
    """Remove every job volume act created for this boundary and prove absence.

    Only a name inside the workflow-scoped lease is removed, because only that
    scope was proved absent at acquisition. A volume an owned container mounted
    outside the scope cannot be proved to be this run's creation: it is
    preserved and reported as lease drift. Nothing is forced, so a volume
    another container still holds is preserved and reported too.
    """
    errors: list[str] = []
    if not boundary.job_volume_prefixes:
        errors.append("Docker boundary leases no act job-volume scope")
    listed: list[str] = []
    try:
        listed = list_docker_volume_names(
            context=context, docker_command=docker_command
        )
    except Refusal as exc:
        errors.append(str(exc))
    in_scope = {name for name in listed if is_leased_act_job_volume(boundary, name)}
    strays = sorted(
        name for name in observed if not is_leased_act_job_volume(boundary, name)
    )
    if strays:
        errors.append(
            "owned container(s) mounted volume(s) outside the leased act "
            "job-volume scope, preserved for the operator: " + ", ".join(strays)
        )
    leased_observed = {
        name for name in observed if is_leased_act_job_volume(boundary, name)
    }
    removed: list[str] = []
    for name in sorted(in_scope.union(leased_observed)):
        try:
            if remove_act_job_volume(
                name,
                context=context,
                docker_command=docker_command,
            ):
                removed.append(name)
        except Refusal as exc:
            errors.append(str(exc))
    try:
        survivors = [
            name
            for name in list_docker_volume_names(
                context=context, docker_command=docker_command
            )
            if is_leased_act_job_volume(boundary, name)
        ]
    except Refusal as exc:
        errors.append(str(exc))
    else:
        if survivors:
            errors.append(
                "act job volume(s) survived cleanup: " + ", ".join(survivors)
            )
    if errors:
        raise Refusal("act job volume cleanup failed: " + "; ".join(errors))
    return removed


def docker_reports_missing_network(
    result: subprocess.CompletedProcess[str], target: str
) -> bool:
    """Whether a failed `docker network` result says `target` does not exist."""
    detail = (result.stderr or "").lower()
    return (
        result.returncode != 0
        and target.lower() in detail
        and ("no such network" in detail or "not found" in detail)
    )


def docker_reports_missing_container(
    result: subprocess.CompletedProcess[str], target: str
) -> bool:
    """Whether a failed `docker container` result says `target` does not exist."""
    detail = (result.stderr or "").lower()
    return (
        result.returncode != 0
        and target.lower() in detail
        and ("no such container" in detail or "no such object" in detail)
    )


def decode_act_toolcache_volume(text: str) -> Mapping[str, object]:
    """The single volume object in `docker volume inspect` JSON; anything else is a Refusal."""
    try:
        volumes = json.loads(text)
        volume = volumes[0]
    except (json.JSONDecodeError, IndexError, KeyError, TypeError) as exc:
        raise Refusal("Docker returned malformed act tool-cache metadata") from exc
    if not isinstance(volumes, list) or len(volumes) != 1 or not isinstance(
        volume, dict
    ):
        raise Refusal("Docker returned malformed act tool-cache metadata")
    return volume


def parse_act_toolcache_volume(
    text: str, boundary: DockerBoundary
) -> Mapping[str, object]:
    """The act tool-cache volume, refused unless local and labelled with `boundary`'s token."""
    volume = decode_act_toolcache_volume(text)
    labels = volume.get("Labels")
    if (
        volume.get("Name") != ACT_TOOLCACHE_VOLUME
        or volume.get("Driver") != "local"
        or volume.get("Scope") != "local"
        or not isinstance(labels, dict)
        or labels.get(DOCKER_OWNER_LABEL) != boundary.token
    ):
        raise Refusal("act tool-cache volume identity or ownership changed")
    return volume


def require_act_toolcache_absent(
    *,
    context: CommandContext,
    docker_command: Callable[..., subprocess.CompletedProcess[str]] = run_docker,
) -> None:
    """Refuse when the shared act tool-cache volume exists or its absence cannot be verified."""
    result = docker_command(
        ["volume", "inspect", ACT_TOOLCACHE_VOLUME],
        context=context,
        description="act tool-cache absence check",
        check=False,
    )
    if result.returncode == 0:
        raise Refusal(
            f"shared Docker volume {ACT_TOOLCACHE_VOLUME!r} already exists; "
            f"inspect its {DOCKER_OWNER_LABEL!r} label; serialize every act "
            "runner and prove no container uses an unlabelled legacy cache "
            "before removal, or remove a labelled cache only after proving no "
            "runner, container, or network with that owner token remains"
        )
    if not docker_reports_missing_toolcache(result):
        detail = (result.stderr or "").strip().splitlines()
        suffix = f": {detail[-1]}" if detail else ""
        raise Refusal(f"cannot verify act tool-cache absence{suffix}")


def inspect_act_toolcache_volume(
    boundary: DockerBoundary,
    *,
    context: CommandContext,
    docker_command: Callable[..., subprocess.CompletedProcess[str]] = run_docker,
) -> Mapping[str, object]:
    """The owned act tool-cache volume's metadata; a missing or foreign volume is a Refusal."""
    if not boundary.toolcache_owned:
        raise Refusal("Docker boundary has no owned act tool-cache volume")
    result = docker_command(
        ["volume", "inspect", ACT_TOOLCACHE_VOLUME],
        context=context,
        description="act tool-cache inspection",
        check=False,
    )
    if result.returncode != 0:
        if docker_reports_missing_toolcache(result):
            raise Refusal("owned act tool-cache volume disappeared")
        detail = (result.stderr or "").strip().splitlines()
        suffix = f": {detail[-1]}" if detail else ""
        raise Refusal(f"act tool-cache inspection failed{suffix}")
    return parse_act_toolcache_volume(result.stdout, boundary)


def discard_act_toolcache_if_owned(
    boundary: DockerBoundary,
    *,
    context: CommandContext,
    docker_command: Callable[..., subprocess.CompletedProcess[str]] = run_docker,
    stability_window: float | None = None,
    monotonic: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    """Remove an owned cache and require a stable post-CLI absence window."""
    window = (
        DOCKER_MUTATION_STABLE_SECONDS
        if stability_window is None and docker_command is run_docker
        else (stability_window or 0)
    )
    stable_since: float | None = None
    removals = 0
    while True:
        result = docker_command(
            ["volume", "inspect", ACT_TOOLCACHE_VOLUME],
            context=context,
            description="partial act tool-cache inspection",
            check=False,
        )
        if result.returncode != 0:
            if not docker_reports_missing_toolcache(result):
                detail = (result.stderr or "").strip().splitlines()
                suffix = f": {detail[-1]}" if detail else ""
                raise Refusal(f"cannot reconcile partial act tool cache{suffix}")
            now = monotonic()
            if stable_since is None:
                stable_since = now
            remaining = window - (now - stable_since)
            if remaining <= 1e-6:
                return
            sleep(min(0.05, remaining))
            continue
        stable_since = None
        volume = decode_act_toolcache_volume(result.stdout)
        labels = volume.get("Labels")
        if not isinstance(labels, dict):
            raise Refusal("partial act tool cache has malformed ownership labels")
        if labels.get(DOCKER_OWNER_LABEL) != boundary.token:
            return
        parse_act_toolcache_volume(
            result.stdout, replace(boundary, toolcache_owned=True)
        )
        if removals >= 3:
            raise Refusal("owned act tool cache survived repeated rollback")
        removed = docker_command(
            ["volume", "rm", ACT_TOOLCACHE_VOLUME],
            context=context,
            description="partial act tool-cache rollback",
            check=False,
        )
        if removed.returncode != 0:
            detail = (removed.stderr or "").strip().splitlines()
            suffix = f": {detail[-1]}" if detail else ""
            raise Refusal(f"partial act tool-cache rollback failed{suffix}")
        removals += 1


def create_act_toolcache_volume(
    planned: DockerBoundary,
    *,
    context: CommandContext,
    docker_command: Callable[..., subprocess.CompletedProcess[str]] = run_docker,
) -> DockerBoundary:
    """Create the labelled act tool-cache volume for `planned`, rolling it back on any failure."""
    if planned.toolcache_owned:
        raise Refusal("refusing to recreate an initialized act tool-cache volume")
    require_act_toolcache_absent(
        context=context, docker_command=docker_command
    )
    boundary = replace(planned, toolcache_owned=True)
    try:
        result = docker_command(
            [
                "volume",
                "create",
                "--driver",
                "local",
                "--label",
                f"{DOCKER_OWNER_LABEL}={planned.token}",
                ACT_TOOLCACHE_VOLUME,
            ],
            context=context,
            description="ephemeral act tool-cache creation",
        )
        if result.stdout.strip() != ACT_TOOLCACHE_VOLUME:
            raise Refusal("Docker returned the wrong act tool-cache volume name")
        inspect_act_toolcache_volume(
            boundary,
            context=context,
            docker_command=docker_command,
        )
    except BaseException as primary:
        try:
            with blocked_cleanup_signals():
                discard_act_toolcache_if_owned(
                    boundary,
                    context=context,
                    docker_command=docker_command,
                )
        except Refusal as cleanup_error:
            raise Refusal(
                f"act tool-cache setup rollback failed: {cleanup_error}"
            ) from primary
        raise
    return boundary


def toolcache_seed_container_name(boundary: DockerBoundary) -> str:
    """The name of the seed container that populates `boundary`'s tool cache."""
    return f"{boundary.name}{ACT_TOOLCACHE_SEED_SUFFIX}"


def discard_toolcache_seed_container(
    boundary: DockerBoundary,
    *,
    context: CommandContext,
    docker_command: Callable[..., subprocess.CompletedProcess[str]] = run_docker,
    stability_window: float | None = None,
    monotonic: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    """Remove an owned seed container and require a stable absence window."""
    name = toolcache_seed_container_name(boundary)
    window = (
        DOCKER_MUTATION_STABLE_SECONDS
        if stability_window is None and docker_command is run_docker
        else (stability_window or 0)
    )
    stable_since: float | None = None
    removals = 0
    while True:
        result = docker_command(
            ["container", "inspect", name],
            context=context,
            description="act tool-cache seed container inspection",
            check=False,
        )
        if result.returncode != 0:
            if not docker_reports_missing_container(result, name):
                detail = (result.stderr or "").strip().splitlines()
                suffix = f": {detail[-1]}" if detail else ""
                raise Refusal(
                    f"cannot reconcile act tool-cache seed container{suffix}"
                )
            now = monotonic()
            if stable_since is None:
                stable_since = now
            remaining = window - (now - stable_since)
            if remaining <= 1e-6:
                return
            sleep(min(0.05, remaining))
            continue
        stable_since = None
        try:
            containers = json.loads(result.stdout)
            item = containers[0]
            config = item.get("Config")
            labels = config.get("Labels") if isinstance(config, dict) else None
        except (json.JSONDecodeError, IndexError, TypeError, AttributeError) as exc:
            raise Refusal(
                "Docker returned malformed seed container metadata"
            ) from exc
        if not isinstance(labels, dict):
            raise Refusal("act tool-cache seed container has malformed labels")
        if labels.get(DOCKER_OWNER_LABEL) != boundary.token:
            # Never delete a container this run does not own, even under the
            # unpredictable seed name; the volume rollback will fail loudly.
            return
        if removals >= 3:
            raise Refusal(
                "owned act tool-cache seed container survived repeated rollback"
            )
        removed = docker_command(
            ["container", "rm", "--force", "--volumes", name],
            context=context,
            description="act tool-cache seed container removal",
            check=False,
        )
        if removed.returncode != 0:
            detail = (removed.stderr or "").strip().splitlines()
            suffix = f": {detail[-1]}" if detail else ""
            raise Refusal(
                f"act tool-cache seed container removal failed{suffix}"
            )
        removals += 1


def seed_act_toolcache_volume(
    boundary: DockerBoundary,
    *,
    context: CommandContext,
    docker_command: Callable[..., subprocess.CompletedProcess[str]] = run_docker,
) -> DockerBoundary:
    """Populate the fresh tool cache exactly once before any sibling job.

    Concurrent sibling-job container creates against one freshly created empty
    ``act-toolcache`` volume race inside the Docker daemon's image copy-up
    (an ``os.ReadDir`` emptiness gate followed by an unsynchronized directory
    copy): a losing create dies with ``failed to mkdir .../_data/Python: file
    exists`` while a trailing create can skip the copy entirely and run its
    job against a partially populated cache (#315). One owned, networkless
    seed container therefore performs the only empty-volume mount; its exit
    status proves the cache is populated before act may launch sibling jobs,
    which then all skip the daemon copy-up deterministically.
    """
    if not boundary.toolcache_owned:
        raise Refusal("cannot seed an unowned act tool-cache volume")
    if boundary.toolcache_seeded:
        raise Refusal("refusing to reseed an initialized act tool cache")
    name = toolcache_seed_container_name(boundary)
    try:
        result = docker_command(
            [
                "run",
                "--name",
                name,
                "--label",
                f"{DOCKER_OWNER_LABEL}={boundary.token}",
                "--network",
                "none",
                "--volume",
                f"{ACT_TOOLCACHE_VOLUME}:{ACT_TOOLCACHE_TARGET}",
                "--entrypoint",
                "/bin/bash",
                RUNNER_IMAGE,
                "-c",
                f'test -n "$(ls -A {ACT_TOOLCACHE_TARGET})"',
            ],
            context=context,
            description="act tool-cache deterministic seed",
            check=False,
            timeout=ACT_TOOLCACHE_SEED_TIMEOUT,
        )
        if result.returncode != 0:
            detail = (result.stderr or "").strip().splitlines()
            suffix = f": {detail[-1]}" if detail else ""
            raise Refusal(
                f"act tool-cache seed did not prove a populated cache{suffix}"
            )
        discard_toolcache_seed_container(
            boundary,
            context=context,
            docker_command=docker_command,
        )
        inspect_act_toolcache_volume(
            boundary,
            context=context,
            docker_command=docker_command,
        )
    except BaseException as primary:
        try:
            with blocked_cleanup_signals():
                discard_toolcache_seed_container(
                    boundary,
                    context=context,
                    docker_command=docker_command,
                )
        except Refusal as cleanup_error:
            raise Refusal(
                f"act tool-cache seed rollback failed: {cleanup_error}"
            ) from primary
        raise
    return replace(boundary, toolcache_seeded=True)


def cleanup_act_toolcache_volume(
    boundary: DockerBoundary,
    *,
    context: CommandContext,
    docker_command: Callable[..., subprocess.CompletedProcess[str]] = run_docker,
) -> None:
    """Remove the owned act tool-cache volume and prove it absent; any failure is a Refusal."""
    inspect_act_toolcache_volume(
        boundary,
        context=context,
        docker_command=docker_command,
    )
    result = docker_command(
        ["volume", "rm", ACT_TOOLCACHE_VOLUME],
        context=context,
        description="ephemeral act tool-cache removal",
        check=False,
    )
    if result.returncode != 0:
        detail = (result.stderr or "").strip().splitlines()
        suffix = f": {detail[-1]}" if detail else ""
        raise Refusal(f"act tool-cache removal failed{suffix}")
    discard_act_toolcache_if_owned(
        boundary,
        context=context,
        docker_command=docker_command,
    )
    require_act_toolcache_absent(
        context=context,
        docker_command=docker_command,
    )


def new_docker_boundary(
    job_volume_prefixes: Iterable[str] = (),
    slot: int = 0,
) -> DockerBoundary:
    """A planned boundary in `slot` with a fresh unpredictable ownership token and network name."""
    token = secrets.token_hex(16)
    if not re.fullmatch(r"[0-9a-f]{32}", token):
        raise Refusal("cannot generate a safe Docker ownership token")
    prefixes = tuple(sorted(set(job_volume_prefixes)))
    for prefix in prefixes:
        if len(prefix) > 63 or not ACT_JOB_VOLUME_PREFIX_RE.fullmatch(prefix):
            raise Refusal(f"invalid act job-volume lease prefix: {prefix!r}")
    return DockerBoundary(
        token=token,
        name=f"milan-act-ci-{token}",
        job_volume_prefixes=prefixes,
        slot=ReplaySlot(slot).number,
    )


def inspect_docker_network(
    boundary: DockerBoundary,
    *,
    context: CommandContext,
    docker_command: Callable[..., subprocess.CompletedProcess[str]] = run_docker,
) -> str:
    """The IPv4 gateway of `boundary`'s network; changed identity, ownership, or gateway is a Refusal."""
    if boundary.network_id is None or not DOCKER_ID_RE.fullmatch(boundary.network_id):
        raise Refusal("Docker boundary has no valid network ID")
    result = docker_command(
        ["network", "inspect", boundary.network_id],
        context=context,
        description="Docker boundary inspection",
    )
    try:
        networks = json.loads(result.stdout)
        network = networks[0]
        actual_id = network["Id"]
        actual_name = network["Name"]
        labels = network["Labels"]
        ipam_config = network["IPAM"]["Config"]
    except (json.JSONDecodeError, IndexError, KeyError, TypeError) as exc:
        raise Refusal("Docker returned malformed boundary metadata") from exc
    if not isinstance(labels, dict):
        raise Refusal("Docker boundary has no ownership labels")
    if not isinstance(ipam_config, list):
        raise Refusal("Docker boundary has malformed IPAM configuration")
    gateways: list[str] = []
    for entry in ipam_config:
        if not isinstance(entry, dict) or "Gateway" not in entry:
            continue
        raw_gateway = entry["Gateway"]
        if not isinstance(raw_gateway, str):
            raise Refusal("Docker boundary has a malformed gateway address")
        try:
            gateway_address = ipaddress.ip_address(raw_gateway)
        except ValueError as exc:
            raise Refusal("Docker boundary has an invalid gateway address") from exc
        if gateway_address.version == 4:
            gateways.append(str(gateway_address))
    if len(gateways) != 1:
        raise Refusal(
            "Docker boundary must expose exactly one IPv4 bridge gateway"
        )
    gateway = gateways[0]
    if (
        actual_id != boundary.network_id
        or actual_name != boundary.name
        or labels.get(DOCKER_OWNER_LABEL) != boundary.token
        or (boundary.gateway is not None and boundary.gateway != gateway)
    ):
        raise Refusal("Docker boundary identity, ownership, or gateway changed")
    return gateway


def inspect_docker_boundary(
    boundary: DockerBoundary,
    *,
    context: CommandContext,
    docker_command: Callable[..., subprocess.CompletedProcess[str]] = run_docker,
) -> str:
    """The boundary's gateway once both its network and its tool-cache volume verify."""
    gateway = inspect_docker_network(
        boundary,
        context=context,
        docker_command=docker_command,
    )
    inspect_act_toolcache_volume(
        boundary,
        context=context,
        docker_command=docker_command,
    )
    return gateway


def discard_docker_network_if_owned(
    boundary: DockerBoundary,
    *,
    context: CommandContext,
    docker_command: Callable[..., subprocess.CompletedProcess[str]] = run_docker,
    stability_window: float | None = None,
    monotonic: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    """Remove an owned network and require a stable post-CLI absence window."""
    window = (
        DOCKER_MUTATION_STABLE_SECONDS
        if stability_window is None and docker_command is run_docker
        else (stability_window or 0)
    )
    stable_since: float | None = None
    removals = 0
    while True:
        result = docker_command(
            ["network", "inspect", boundary.name],
            context=context,
            description="partial Docker boundary inspection",
            check=False,
        )
        if result.returncode != 0:
            if not docker_reports_missing_network(result, boundary.name):
                detail = (result.stderr or "").strip().splitlines()
                suffix = f": {detail[-1]}" if detail else ""
                raise Refusal(f"cannot reconcile partial Docker boundary{suffix}")
            now = monotonic()
            if stable_since is None:
                stable_since = now
            remaining = window - (now - stable_since)
            if remaining <= 1e-6:
                return
            sleep(min(0.05, remaining))
            continue
        stable_since = None
        try:
            networks = json.loads(result.stdout)
            network = networks[0]
            network_id = network["Id"]
            name = network["Name"]
            labels = network["Labels"]
        except (json.JSONDecodeError, IndexError, KeyError, TypeError) as exc:
            raise Refusal("Docker returned malformed partial boundary metadata") from exc
        if not isinstance(labels, dict):
            raise Refusal("partial Docker boundary has malformed ownership labels")
        if name != boundary.name or labels.get(DOCKER_OWNER_LABEL) != boundary.token:
            return
        if not isinstance(network_id, str) or not DOCKER_ID_RE.fullmatch(network_id):
            raise Refusal("partial Docker boundary has a malformed network ID")
        if removals >= 3:
            raise Refusal("owned Docker boundary survived repeated rollback")
        removed = docker_command(
            ["network", "rm", network_id],
            context=context,
            description="partial Docker boundary rollback",
            check=False,
        )
        if removed.returncode != 0:
            detail = (removed.stderr or "").strip().splitlines()
            suffix = f": {detail[-1]}" if detail else ""
            raise Refusal(f"partial Docker boundary rollback failed{suffix}")
        removals += 1


def cleanup_partial_docker_boundary(
    boundary: DockerBoundary,
    *,
    context: CommandContext,
    docker_command: Callable[..., subprocess.CompletedProcess[str]] = run_docker,
) -> None:
    """Roll back whichever of the network and the tool cache this run owns; a failure is a Refusal."""
    errors: list[str] = []
    for cleanup in (discard_docker_network_if_owned, discard_act_toolcache_if_owned):
        try:
            cleanup(
                boundary,
                context=context,
                docker_command=docker_command,
            )
        except Refusal as exc:
            errors.append(str(exc))
    if errors:
        raise Refusal("partial Docker boundary cleanup failed: " + "; ".join(errors))


def create_docker_boundary(
    planned: DockerBoundary,
    *,
    context: CommandContext,
    docker_command: Callable[..., subprocess.CompletedProcess[str]] = run_docker,
    lease: DockerBoundaryLease | None = None,
    after_toolcache: Callable[[], None] | None = None,
) -> DockerBoundary:
    """Create the tool cache, seed it, then the network, as one lease-tracked unit rolled back on failure."""
    if (
        planned.network_id is not None
        or planned.toolcache_owned
        or planned.toolcache_seeded
    ):
        raise Refusal("refusing to recreate an initialized Docker boundary")
    active_lease = lease or DockerBoundaryLease(planned)
    if (
        active_lease.boundary != planned
        or active_lease.complete
        or active_lease.released
    ):
        raise Refusal("Docker boundary lease was not initialized from the plan")
    if planned.slot != slot_of_environment(context.env):
        raise Refusal(
            f"Docker boundary planned for replay slot {planned.slot} cannot be "
            "created through another slot's daemon"
        )
    require_act_job_volumes_absent(
        planned,
        context=context,
        docker_command=docker_command,
    )
    boundary = planned
    try:
        boundary = create_act_toolcache_volume(
            planned,
            context=context,
            docker_command=docker_command,
        )
        active_lease.boundary = boundary
        boundary = seed_act_toolcache_volume(
            boundary,
            context=context,
            docker_command=docker_command,
        )
        active_lease.boundary = boundary
        if after_toolcache is not None:
            after_toolcache()
        result = docker_command(
            [
                "network",
                "create",
                "--driver",
                "bridge",
                "--label",
                f"{DOCKER_OWNER_LABEL}={planned.token}",
                planned.name,
            ],
            context=context,
            description="isolated Docker network creation",
        )
        network_id = result.stdout.strip()
        if not DOCKER_ID_RE.fullmatch(network_id):
            raise Refusal("Docker returned an invalid boundary network ID")
        boundary = replace(boundary, network_id=network_id)
        active_lease.boundary = boundary
        gateway = inspect_docker_boundary(
            boundary,
            context=context,
            docker_command=docker_command,
        )
        boundary = replace(boundary, gateway=gateway)
        active_lease.boundary = boundary
        active_lease.complete = True
    except BaseException as primary:
        try:
            with blocked_cleanup_signals():
                cleanup_partial_docker_boundary(
                    active_lease.boundary,
                    context=context,
                    docker_command=docker_command,
                )
                active_lease.released = True
        except Refusal as cleanup_error:
            raise Refusal(
                f"Docker boundary setup rollback failed: {cleanup_error}"
            ) from primary
        raise
    return boundary


def docker_container_inventory(
    *,
    context: CommandContext,
    docker_command: Callable[..., subprocess.CompletedProcess[str]] = run_docker,
    cancel: threading.Event | None = None,
) -> list[dict[str, object]]:
    """Every container's inspect metadata, or an empty list once `cancel` is set."""
    if cancel is not None and cancel.is_set():
        return []
    listed = docker_command(
        ["container", "ls", "--all", "--quiet", "--no-trunc"],
        context=context,
        description="Docker container inventory",
    )
    if cancel is not None and cancel.is_set():
        return []
    ids = [line for line in listed.stdout.splitlines() if line]
    if len(ids) != len(set(ids)) or any(
        not DOCKER_ID_RE.fullmatch(item) for item in ids
    ):
        raise Refusal("Docker returned an invalid container inventory")
    inventory: list[dict[str, object]] = []
    for requested_id in ids:
        if cancel is not None and cancel.is_set():
            return []
        inspected = docker_command(
            ["container", "inspect", requested_id],
            context=context,
            description="Docker container metadata inspection",
            check=False,
        )
        if cancel is not None and cancel.is_set():
            return []
        if inspected.returncode != 0:
            # An act cleanup or an unrelated host task may remove a container
            # between the inventory and inspection. Its absence is already the
            # cleanup result we need; every other daemon error fails closed.
            if "No such container:" in inspected.stderr:
                continue
            detail = inspected.stderr.strip().splitlines()
            suffix = f": {detail[-1]}" if detail else ""
            raise Refusal(f"Docker container metadata inspection failed{suffix}")
        try:
            raw = json.loads(inspected.stdout)
            item = raw[0]
        except (json.JSONDecodeError, IndexError, TypeError) as exc:
            raise Refusal("Docker returned malformed container metadata") from exc
        if not isinstance(item, dict):
            raise Refusal("Docker returned a malformed container entry")
        container_id = item.get("Id")
        if not isinstance(container_id, str) or not DOCKER_ID_RE.fullmatch(
            container_id
        ):
            raise Refusal("Docker returned a malformed container ID")
        if container_id != requested_id:
            raise Refusal("Docker returned metadata for the wrong container")
        inventory.append(item)
        if cancel is not None and cancel.is_set():
            return []
    return inventory


def owned_container_ids(
    inventory: Sequence[Mapping[str, object]], boundary: DockerBoundary
) -> set[str]:
    """Select only containers proven to belong to this unpredictable boundary."""
    records: dict[str, Mapping[str, object]] = {}
    names: dict[str, str] = {}
    owned: set[str] = set()
    for item in inventory:
        container_id = item.get("Id")
        if not isinstance(container_id, str) or not DOCKER_ID_RE.fullmatch(
            container_id
        ):
            raise Refusal("cannot establish ownership of a malformed container ID")
        records[container_id] = item
        raw_name = item.get("Name")
        if isinstance(raw_name, str) and raw_name.startswith("/") and len(raw_name) > 1:
            names[raw_name[1:]] = container_id

        config = item.get("Config")
        labels = config.get("Labels") if isinstance(config, dict) else None
        host_config = item.get("HostConfig")
        network_mode = (
            host_config.get("NetworkMode") if isinstance(host_config, dict) else None
        )
        network_settings = item.get("NetworkSettings")
        networks = (
            network_settings.get("Networks")
            if isinstance(network_settings, dict)
            else None
        )
        label_owned = (
            isinstance(labels, dict)
            and labels.get(DOCKER_OWNER_LABEL) == boundary.token
        )
        mode_owned = network_mode == boundary.name or (
            boundary.network_id is not None and network_mode == boundary.network_id
        )
        network_owned = isinstance(networks, dict) and boundary.name in networks
        if label_owned or mode_owned or network_owned:
            owned.add(container_id)

    changed = True
    while changed:
        changed = False
        for container_id, item in records.items():
            if container_id in owned:
                continue
            host_config = item.get("HostConfig")
            network_mode = (
                host_config.get("NetworkMode")
                if isinstance(host_config, dict)
                else None
            )
            if not isinstance(network_mode, str) or not network_mode.startswith(
                "container:"
            ):
                continue
            target = network_mode.removeprefix("container:")
            if not target:
                raise Refusal("Docker returned an empty container-network target")
            matches = {known_id for known_id in records if known_id.startswith(target)}
            if target in names:
                matches.add(names[target])
            if len(matches) > 1:
                raise Refusal("Docker returned an ambiguous container-network target")
            if matches.intersection(owned):
                owned.add(container_id)
                changed = True
    return owned


def running_container_ids(
    inventory: Sequence[Mapping[str, object]], selected: set[str]
) -> list[str]:
    """The sorted IDs in `selected` whose state is Running."""
    running: list[str] = []
    for item in inventory:
        container_id = item.get("Id")
        if container_id not in selected:
            continue
        state = item.get("State")
        if isinstance(state, dict) and state.get("Running") is True:
            if not isinstance(container_id, str):
                raise Refusal("Docker returned a malformed running container ID")
            running.append(container_id)
    return sorted(running)


def verify_runner_toolcache_mounts(
    inventory: Sequence[Mapping[str, object]],
    boundary: DockerBoundary,
    *,
    require_any: bool,
) -> int:
    """Prove every directly labeled act job uses the owned global cache slot."""
    verified = 0
    for item in inventory:
        config = item.get("Config")
        labels = config.get("Labels") if isinstance(config, dict) else None
        if not (
            isinstance(labels, dict)
            and labels.get(DOCKER_OWNER_LABEL) == boundary.token
        ):
            continue
        mounts = item.get("Mounts")
        if not isinstance(mounts, list):
            raise Refusal("owned act container has malformed mount metadata")
        candidates = [
            mount
            for mount in mounts
            if isinstance(mount, dict)
            and (
                mount.get("Name") == ACT_TOOLCACHE_VOLUME
                or mount.get("Destination") == ACT_TOOLCACHE_TARGET
            )
        ]
        if (
            len(candidates) != 1
            or candidates[0].get("Type") != "volume"
            or candidates[0].get("Name") != ACT_TOOLCACHE_VOLUME
            or candidates[0].get("Destination") != ACT_TOOLCACHE_TARGET
            or candidates[0].get("RW") is not True
        ):
            raise Refusal(
                "owned act container does not use exactly the verified ephemeral "
                "tool-cache volume"
            )
        verified += 1
    if require_any and verified == 0:
        raise Refusal("no owned act container exposed a verifiable tool-cache mount")
    return verified


def cleanup_owned_containers(
    boundary: DockerBoundary,
    *,
    context: CommandContext,
    docker_command: Callable[..., subprocess.CompletedProcess[str]] = run_docker,
    observed_volumes: list[str] | None = None,
) -> int:
    """Stop and remove every container `boundary` owns and return how many there were; a survivor is a Refusal."""
    inventory = docker_container_inventory(
        context=context, docker_command=docker_command
    )
    owned = owned_container_ids(inventory, boundary)
    initial_count = len(owned)
    attempt_errors: list[str] = []
    mount_errors: list[str] = []
    if observed_volumes is not None:
        # Record act's job volumes while the containers that prove their
        # ownership still exist; removal below would orphan the names.
        try:
            observed_volumes.extend(owned_volume_mounts(inventory, owned))
        except Refusal as exc:
            mount_errors.append(str(exc))
    running = running_container_ids(inventory, owned)
    if running:
        try:
            result = docker_command(
                ["container", "stop", "--time", "3", *running],
                context=context,
                description="owned Docker container stop",
                check=False,
            )
            if result.returncode != 0:
                attempt_errors.append("graceful stop failed")
        except Refusal as exc:
            attempt_errors.append(str(exc))

    try:
        inventory = docker_container_inventory(
            context=context,
            docker_command=docker_command,
        )
        remaining = sorted(owned_container_ids(inventory, boundary))
    except Refusal as exc:
        attempt_errors.append(str(exc))
        remaining = sorted(owned)
    if remaining:
        try:
            result = docker_command(
                ["container", "rm", "--force", "--volumes", *remaining],
                context=context,
                description="owned Docker container removal",
                check=False,
            )
            if result.returncode != 0:
                attempt_errors.append("forced removal failed")
        except Refusal as exc:
            attempt_errors.append(str(exc))

    verification_errors: list[str] = list(mount_errors)
    try:
        final_inventory = docker_container_inventory(
            context=context,
            docker_command=docker_command,
        )
        survivors = owned_container_ids(final_inventory, boundary)
        if survivors:
            verification_errors.append(
                f"{len(survivors)} owned container(s) survived cleanup"
            )
    except Refusal as exc:
        verification_errors.append(str(exc))
    if verification_errors:
        details = [*attempt_errors, *verification_errors]
        raise Refusal("Docker container cleanup failed: " + "; ".join(details))
    return initial_count


def remove_boundary_network(
    boundary: DockerBoundary,
    observed_volumes: list[str],
    *,
    context: CommandContext,
    docker_command: Callable[..., subprocess.CompletedProcess[str]] = run_docker,
) -> list[str]:
    """Stop this boundary's containers and remove its network; the problems found, in order.

    Teardown reports every failure rather than stopping at the first, so each
    step returns its complaints instead of raising them. `observed_volumes`
    collects the job-volume names the stopped containers were seen mounting,
    so the reconciliation that follows judges what was observed rather than
    what the daemon still lists.
    """
    errors: list[str] = []
    try:
        cleanup_owned_containers(
            boundary,
            context=context,
            docker_command=docker_command,
            observed_volumes=observed_volumes,
        )
    except Refusal as exc:
        errors.append(str(exc))
    try:
        inspect_docker_network(
            boundary,
            context=context,
            docker_command=docker_command,
        )
    except Refusal as exc:
        errors.append(str(exc))
    else:
        network_id = boundary.network_id
        if network_id is None:
            errors.append("Docker boundary has no network ID during cleanup")
            network_id = boundary.name
        try:
            result = docker_command(
                ["network", "rm", network_id],
                context=context,
                description="Docker boundary network removal",
                check=False,
            )
            if result.returncode != 0:
                errors.append("Docker boundary network removal failed")
        except Refusal as exc:
            errors.append(str(exc))
    return errors


def verify_boundary_name_released(
    boundary: DockerBoundary,
    *,
    context: CommandContext,
    docker_command: Callable[..., subprocess.CompletedProcess[str]] = run_docker,
) -> list[str]:
    """Roll back a still-owned network and prove its NAME is free again; the problems found."""
    errors: list[str] = []
    try:
        discard_docker_network_if_owned(
            boundary,
            context=context,
            docker_command=docker_command,
        )
        name_check = docker_command(
            ["network", "inspect", boundary.name],
            context=context,
            description="Docker boundary name absence check",
            check=False,
        )
        if name_check.returncode == 0:
            errors.append("Docker boundary network name survived cleanup")
        elif not docker_reports_missing_network(name_check, boundary.name):
            detail = name_check.stderr.strip().splitlines()
            suffix = f": {detail[-1]}" if detail else ""
            errors.append(f"cannot verify Docker boundary name absence{suffix}")
    except Refusal as exc:
        errors.append(str(exc))
    return errors


def verify_boundary_network_absent(
    boundary: DockerBoundary,
    *,
    context: CommandContext,
    docker_command: Callable[..., subprocess.CompletedProcess[str]] = run_docker,
) -> list[str]:
    """Prove the daemon no longer knows this boundary's network ID; the problems found."""
    errors: list[str] = []
    if boundary.network_id is None:
        return errors
    try:
        result = docker_command(
            ["network", "inspect", boundary.network_id],
            context=context,
            description="Docker boundary absence check",
            check=False,
        )
        if result.returncode == 0:
            errors.append("Docker boundary network survived cleanup")
        elif not any(
            marker in result.stderr
            for marker in (
                f"network {boundary.network_id} not found",
                f"No such network: {boundary.network_id}",
            )
        ):
            detail = result.stderr.strip().splitlines()
            suffix = f": {detail[-1]}" if detail else ""
            errors.append(f"cannot verify Docker boundary absence{suffix}")
    except Refusal as exc:
        errors.append(str(exc))
    return errors


def verify_no_owned_containers(
    boundary: DockerBoundary,
    *,
    context: CommandContext,
    docker_command: Callable[..., subprocess.CompletedProcess[str]] = run_docker,
) -> list[str]:
    """Prove no surviving container still carries this boundary's token; the problems found."""
    errors: list[str] = []
    try:
        final_inventory = docker_container_inventory(
            context=context,
            docker_command=docker_command,
        )
        survivors = owned_container_ids(final_inventory, boundary)
        if survivors:
            errors.append(f"{len(survivors)} owned container(s) remain")
    except Refusal as exc:
        errors.append(str(exc))
    return errors


def cleanup_docker_boundary(
    boundary: DockerBoundary,
    *,
    context: CommandContext,
    docker_command: Callable[..., subprocess.CompletedProcess[str]] = run_docker,
) -> None:
    """Remove containers, network, and tool cache, then prove each absent; every problem is one Refusal."""
    observed_volumes: list[str] = []
    errors = remove_boundary_network(
        boundary, observed_volumes, context=context, docker_command=docker_command
    )

    if docker_command is run_docker:
        errors += verify_boundary_name_released(
            boundary, context=context, docker_command=docker_command
        )

    try:
        cleanup_act_toolcache_volume(
            boundary,
            context=context,
            docker_command=docker_command,
        )
    except Refusal as exc:
        errors.append(str(exc))
    try:
        cleanup_act_job_volumes(
            boundary,
            observed_volumes,
            context=context,
            docker_command=docker_command,
        )
    except Refusal as exc:
        errors.append(str(exc))

    errors += verify_boundary_network_absent(
        boundary, context=context, docker_command=docker_command
    )
    errors += verify_no_owned_containers(
        boundary, context=context, docker_command=docker_command
    )
    if errors:
        raise Refusal("Docker boundary cleanup failed: " + "; ".join(errors))


@contextlib.contextmanager
def temporary_docker_boundary(
    planned: DockerBoundary,
    *,
    context: CommandContext,
) -> Iterator[DockerBoundary]:
    """Yield a created boundary and tear it down, partially or fully, on exit."""
    lease = DockerBoundaryLease(planned)
    try:
        create_docker_boundary(
            planned,
            context=context,
            lease=lease,
        )
        yield lease.boundary
    finally:
        if not lease.released:
            with blocked_cleanup_signals():
                if lease.complete:
                    cleanup_docker_boundary(
                        lease.boundary,
                        context=context,
                    )
                else:
                    cleanup_partial_docker_boundary(
                        lease.boundary,
                        context=context,
                    )
                lease.released = True


def path_present(path: pathlib.Path) -> bool:
    """Whether anything, a dangling symlink included, occupies `path`."""
    return path.is_symlink() or path.exists()


def validate_slot_root(
    root: pathlib.Path,
    *,
    inspect: Callable[[pathlib.Path], os.stat_result] = pathlib.Path.lstat,
) -> None:
    """Refuse a slot root unless it and each directory above it is root-owned, real and closed to group/other writes.

    The operator creates it once, deliberately, on the filesystem that is to
    hold every isolated slot's image cache; the runner never creates it. Each
    component from `/` down is inspected without following a symlink (#532
    DECISION: root-owned, not writable by group or other, no symlink in its
    path). Checking the ancestors too is what makes the check hold until the
    root daemon starts: only root can rename or replace any of them.
    """
    if not root.is_absolute() or ".." in root.parts:
        raise Refusal(f"slot root must be an absolute path without '..': {root}")
    for depth in range(1, len(root.parts) + 1):
        component = pathlib.Path(*root.parts[:depth])
        try:
            info = inspect(component)
        except FileNotFoundError as exc:
            raise Refusal(
                f"slot root {root} does not exist ({component} is missing); create it "
                f"once with `sudo install -d -m 0755 -o root -g root {root}`"
            ) from exc
        except OSError as exc:
            raise Refusal(f"cannot inspect slot root component {component}: {exc}") from exc
        if (
            not stat.S_ISDIR(info.st_mode)
            or info.st_uid != 0
            or info.st_mode & (stat.S_IWGRP | stat.S_IWOTH)
        ):
            raise Refusal(
                f"slot root {root}: {component} must be a real directory (not a "
                "symlink) owned by root and not writable by group or other"
            )


def new_slot_token() -> str:
    """A fresh unpredictable token naming the daemon one invocation starts."""
    token = secrets.token_hex(16)
    if not re.fullmatch(r"[0-9a-f]{32}", token):
        raise Refusal("cannot generate a safe replay slot token")
    return token


def run_privileged_host_command(
    command: Sequence[str],
    *,
    description: str,
    timeout: float = SLOT_COMMAND_TIMEOUT_SECONDS,
) -> subprocess.CompletedProcess[str]:
    """One `sudo -n --` host command's result, contained like every host command; a timeout is a Refusal."""
    try:
        return run_tracked_process_group_command(
            [require_tool("sudo"), "-n", "--", *command],
            context=CommandContext(
                use_sudo=True,
                cwd=pathlib.Path("/"),
                env={"PATH": SAFE_PATH, "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8"},
            ),
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise Refusal(f"{description} timed out") from exc
    except (OSError, UnicodeError) as exc:
        raise Refusal(f"cannot run {description}: {exc}") from exc


def require_host_success(
    result: subprocess.CompletedProcess[str], description: str
) -> None:
    """Refuse a failed host command, naming its last line of stderr."""
    if result.returncode != 0:
        detail = (result.stderr or "").strip().splitlines()
        suffix = f": {detail[-1]}" if detail else ""
        raise Refusal(f"{description} failed{suffix}")


def lock_replay_slot(
    slot: ReplaySlot,
    *,
    run: Callable[..., subprocess.CompletedProcess[str]] = run_privileged_host_command,
    owner: int = 0,
) -> int:
    """Hold `slot`'s host-wide lock for this invocation; a slot another invocation holds is a Refusal.

    The lock file is created through sudo once and never replaced (`touch`
    keeps an existing inode), so every invocation locks the same file, and
    only a regular file owned by `owner` (root) is accepted.
    """
    require_host_success(
        run(
            [require_tool("touch"), str(slot.lock_path)],
            description=f"replay slot {slot.number} lock creation",
        ),
        f"replay slot {slot.number} lock creation",
    )
    try:
        descriptor = os.open(
            slot.lock_path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC
        )
    except OSError as exc:
        raise Refusal(f"cannot open replay slot lock {slot.lock_path}: {exc}") from exc
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != owner:
            raise Refusal(
                f"replay slot lock is not a root-owned regular file: {slot.lock_path}"
            )
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError as exc:
        os.close(descriptor)
        raise Refusal(
            f"replay slot {slot.number} is in use by another runner invocation"
        ) from exc
    except BaseException:
        os.close(descriptor)
        raise
    return descriptor


@dataclass(frozen=True)
class SlotHost:
    """The collaborators one slot lifecycle calls through: host commands, path probes, the lock, Docker, time, reads.

    The defaults are production; the self-test replaces them together to
    drive acquisition and teardown against a fake host, so they are one value.
    """

    run: Callable[..., subprocess.CompletedProcess[str]] = run_privileged_host_command
    exists: Callable[[pathlib.Path], bool] = path_present
    lock: Callable[[ReplaySlot], int] = lock_replay_slot
    unlock: Callable[[int], None] = os.close
    docker_command: Callable[..., subprocess.CompletedProcess[str]] = run_docker
    inspect_root: Callable[[pathlib.Path], os.stat_result] = pathlib.Path.lstat
    monotonic: Callable[[], float] = time.monotonic
    sleep: Callable[[float], None] = time.sleep
    read_text: Callable[[pathlib.Path], str] = pathlib.Path.read_text


@dataclass
class SlotLease:
    """Mutable acquisition state of one isolated slot, registered before any host mutation.

    `attempted` names each slot resource before the command that creates it,
    so an interrupt or failure between the two still tears that resource down.
    Holding the lock is what makes a resource under the slot's names this
    invocation's own. `uplinks` are the interfaces the slot firewall allows.
    """

    slot: ReplaySlot
    token: str
    lock: int | None = None
    attempted: list[str] = field(default_factory=list)
    released: bool = False
    uplinks: tuple[str, ...] = ()


def slot_uplink_command(slot: ReplaySlot) -> list[str]:
    """The transient unit giving the slot namespace outbound connectivity through socket-level NAT.

    No inbound port is forwarded, and the gateway is not mapped to the host's
    loopback, so nothing in the slot reaches a host loopback service.
    """
    return [
        require_tool("systemd-run"),
        f"--unit={slot.uplink_unit}",
        "--collect",
        f"--slice={slot.slice_unit}",
        "--property=Type=forking",
        f"--property=PIDFile={slot.uplink_pidfile}",
        "--",
        require_tool("pasta"),
        "--runas",
        "0:0",
        "--netns-only",
        "--config-net",
        "--netns",
        str(slot.netns_path),
        "--tcp-ports",
        "none",
        "--udp-ports",
        "none",
        "--tcp-ns",
        "none",
        "--udp-ns",
        "none",
        "--no-map-gw",
        "--pid",
        str(slot.uplink_pidfile),
    ]


def slot_daemon_command(slot: ReplaySlot, token: str) -> list[str]:
    """The transient unit running the slot's own dockerd inside the slot namespace.

    `/run/containerd` is masked for this unit alone, so dockerd starts its own
    containerd rather than attaching to the system one the default daemon
    uses; `/dev/null` as the configuration keeps any host daemon.json out.
    """
    return [
        require_tool("systemd-run"),
        f"--unit={slot.daemon_unit}",
        "--collect",
        f"--slice={slot.slice_unit}",
        "--property=Type=notify",
        f"--property=NetworkNamespacePath={slot.netns_path}",
        "--property=TemporaryFileSystem=/run/containerd",
        f"--property=RuntimeDirectory={slot.name}",
        "--property=Delegate=yes",
        "--property=LimitNOFILE=infinity",
        "--property=LimitNPROC=infinity",
        "--property=TasksMax=infinity",
        f"--property=TimeoutStartSec={SLOT_DAEMON_TIMEOUT_SECONDS}",
        f"--property=TimeoutStopSec={SLOT_DAEMON_TIMEOUT_SECONDS}",
        "--",
        require_tool("dockerd"),
        "--config-file",
        "/dev/null",
        "--data-root",
        str(slot.data_root),
        "--exec-root",
        str(slot.runtime_directory / "exec"),
        "--host",
        slot.docker_host,
        "--pidfile",
        str(slot.runtime_directory / "dockerd.pid"),
        "--containerd-namespace",
        slot.name,
        "--containerd-plugins-namespace",
        f"{slot.name}-plugins",
        "--bridge",
        "none",
        "--default-address-pool",
        f"base={slot.address_pool},size=24",
        "--exec-opt",
        "native.cgroupdriver=systemd",
        "--cgroup-parent",
        slot.slice_unit,
        "--feature",
        "containerd-snapshotter=true",
        "--label",
        f"{SLOT_LABEL}={slot.number}",
        "--label",
        f"{DOCKER_OWNER_LABEL}={token}",
    ]


def require_uplink_names(uplinks: Sequence[str]) -> tuple[str, ...]:
    """`uplinks` as the firewall may quote them; none, a duplicate, loopback or an unquotable name is a Refusal."""
    names = tuple(uplinks)
    if (
        not names
        or len(set(names)) != len(names)
        or any(not UPLINK_INTERFACE_RE.fullmatch(name) or name == "lo" for name in names)
    ):
        raise Refusal(f"no usable uplink interface for an isolated slot: {list(names)!r}")
    return names


def slot_uplink_interfaces(host: SlotHost) -> tuple[str, ...]:
    """The host interfaces carrying a unicast default route: the only ones a slot's traffic may leave through.

    An unreachable, blackhole or prohibit default is not an uplink, and a
    multipath default contributes every next hop. A host with no usable
    default route, or one this query cannot read, is a Refusal before any
    slot resource exists.
    """
    found: list[str] = []
    for family in ("-4", "-6"):
        description = f"host default route query ({family})"
        result = host.run(
            [require_tool("ip"), "-json", family, "route", "show", "default"],
            description=description,
        )
        require_host_success(result, description)
        try:
            routes = json.loads((result.stdout or "").strip() or "[]")
        except json.JSONDecodeError as exc:
            raise Refusal(f"{description} returned malformed JSON") from exc
        if not isinstance(routes, list) or not all(isinstance(route, dict) for route in routes):
            raise Refusal(f"{description} returned something other than a route list")
        for route in routes:
            if route.get("type", "unicast") != "unicast":
                continue
            hops = route.get("nexthops", [route])
            if not isinstance(hops, list) or not all(isinstance(hop, dict) for hop in hops):
                raise Refusal(f"{description} returned a malformed multipath route")
            for hop in hops:
                name = hop.get("dev")
                if not isinstance(name, str):
                    raise Refusal(f"{description} returned a default route with no interface")
                if name not in found:
                    found.append(name)
    return require_uplink_names(found)


def slot_firewall_rules(slot: ReplaySlot, uplinks: Sequence[str]) -> str:
    """The slot's own nft table: slot traffic may leave only through `uplinks`, and never for a host-local address.

    The uplink is the slot's only host-side socket owner, so every connection
    a slot job makes is one the host originates. The first rule closes the
    host loopback, the default daemon's bridge gateways and every other
    runner's artifact and cache servers to the slot. The second rejects
    whatever the host would route anywhere but out of an interface carrying
    its default route: a container behind any Docker bridge, a port Docker
    publishes on a host address (its destination rewrite runs before this
    filter), and any other local bridge, tunnel or VM network. Docker isolates
    its networks from each other only on the forward path, which
    host-originated traffic never takes, so without that rule a slot reached
    containers slot 0's jobs cannot. DNS and the internet stay reachable
    through the uplinks. `create` makes the transaction fail whole if the
    table already exists.
    """
    table = f"inet {slot.nft_table}"
    selector = f'socket cgroupv2 level 1 "{slot.slice_unit}"'
    allowed = ", ".join(f'"{name}"' for name in require_uplink_names(uplinks))
    return (
        f"create table {table}\n"
        f"add chain {table} output "
        "{ type filter hook output priority filter; policy accept; }\n"
        f"add rule {table} output {selector} "
        "fib daddr type local counter reject\n"
        f"add rule {table} output {selector} oifname != {{ {allowed} }} counter reject\n"
    )


def slot_recovery_commands(slot: ReplaySlot) -> str:
    """The operator commands that remove a dead invocation's slot resources by name."""
    return "; ".join(
        (
            f"sudo systemctl stop {slot.daemon_unit} {slot.uplink_unit} "
            f"{slot.slice_unit}",
            f"sudo systemctl revert {slot.slice_unit}",
            f"sudo nft delete table inet {slot.nft_table}",
            f"sudo ip netns delete {slot.name}",
        )
    )


def unit_property(unit: str, name: str, host: SlotHost) -> str:
    """One unit property of `unit`; an unanswerable query is a Refusal."""
    result = host.run(
        [require_tool("systemctl"), "show", f"--property={name}", "--value", unit],
        description=f"{unit} {name} query",
    )
    require_host_success(result, f"{unit} {name} query")
    return result.stdout.strip()


def nft_table_present(slot: ReplaySlot, host: SlotHost) -> bool:
    """Whether the slot's nft table exists; an answer that is neither is a Refusal."""
    result = host.run(
        [require_tool("nft"), "list", "table", "inet", slot.nft_table],
        description=f"replay slot {slot.number} firewall query",
    )
    if result.returncode == 0:
        return True
    if "no such file or directory" in (result.stderr or "").lower():
        return False
    require_host_success(result, f"replay slot {slot.number} firewall query")
    return True


def slot_residue(slot: ReplaySlot, host: SlotHost) -> list[str]:
    """Every resource under the slot's names that already exists: a dead invocation's residue."""
    found = [
        str(path)
        for path in (slot.netns_path, slot.runtime_directory, slot.uplink_pidfile)
        if host.exists(path)
    ]
    for unit in (slot.daemon_unit, slot.uplink_unit):
        state = unit_property(unit, "LoadState", host)
        if state != "not-found":
            found.append(f"{unit} ({state})")
    slice_state = unit_property(slot.slice_unit, "ActiveState", host)
    if slice_state != "inactive":
        found.append(f"{slot.slice_unit} ({slice_state})")
    if nft_table_present(slot, host):
        found.append(f"nft table inet {slot.nft_table}")
    return found


def verify_slot_daemon_identity(
    slot: ReplaySlot,
    token: str,
    *,
    context: CommandContext,
    docker_command: Callable[..., subprocess.CompletedProcess[str]] = run_docker,
) -> None:
    """Refuse unless the daemon at the slot socket is the one this invocation started, on the slot data-root."""
    result = docker_command(
        ["info", "--format", "{{json .}}"],
        context=context,
        description=f"replay slot {slot.number} daemon identity check",
    )
    try:
        info = json.loads(result.stdout)
        labels = info["Labels"]
        data_root = info["DockerRootDir"]
    except (json.JSONDecodeError, KeyError, TypeError) as exc:
        raise Refusal(
            f"replay slot {slot.number} daemon returned malformed identity"
        ) from exc
    expected = {f"{SLOT_LABEL}={slot.number}", f"{DOCKER_OWNER_LABEL}={token}"}
    if (
        not isinstance(labels, list)
        or not expected.issubset(labels)
        or data_root != str(slot.data_root)
    ):
        raise Refusal(
            f"the daemon at {slot.docker_host} is not the one this invocation "
            f"started on {slot.data_root}"
        )


def acquire_replay_slot(
    lease: SlotLease,
    *,
    context: CommandContext,
    scratch: pathlib.Path,
    host: SlotHost,
) -> None:
    """Lock the slot, prove it clean, find its uplinks, then create namespace, slice cap, uplink, firewall, daemon."""
    slot = lease.slot
    for tool in SLOT_HOST_TOOLS:
        require_tool(tool)
    validate_slot_root(slot.root, inspect=host.inspect_root)
    lease.lock = host.lock(slot)
    residue = slot_residue(slot, host)
    if residue:
        raise Refusal(
            f"replay slot {slot.number} holds a dead invocation's resources ("
            + ", ".join(residue)
            + f"); nothing was adopted or removed. Recover with: "
            f"{slot_recovery_commands(slot)}"
        )
    lease.uplinks = slot_uplink_interfaces(host)
    ip_tool = require_tool("ip")
    systemctl = require_tool("systemctl")
    steps: tuple[tuple[str, list[str], float], ...] = (
        ("netns", [ip_tool, "netns", "add", slot.name], SLOT_COMMAND_TIMEOUT_SECONDS),
        (
            "netns",
            [ip_tool, "-n", slot.name, "link", "set", "lo", "up"],
            SLOT_COMMAND_TIMEOUT_SECONDS,
        ),
        (
            "slice",
            [
                systemctl,
                "set-property",
                "--runtime",
                slot.slice_unit,
                f"MemoryMax={SLOT_MEMORY_MAX}",
                "MemorySwapMax=0",
            ],
            SLOT_COMMAND_TIMEOUT_SECONDS,
        ),
        ("uplink", slot_uplink_command(slot), SLOT_COMMAND_TIMEOUT_SECONDS),
    )
    for resource, command, timeout in steps:
        if resource not in lease.attempted:
            lease.attempted.append(resource)
        description = f"replay slot {slot.number} {resource} setup"
        require_host_success(
            host.run(command, description=description, timeout=timeout), description
        )
    cgroup = unit_property(slot.slice_unit, "ControlGroup", host)
    if cgroup != f"/{slot.slice_unit}":
        raise Refusal(
            f"replay slot {slot.number} slice is not a top-level cgroup: {cgroup!r}"
        )
    rules = scratch / f"{slot.nft_table}.nft"
    try:
        rules.write_text(slot_firewall_rules(slot, lease.uplinks), encoding="utf-8")
    except OSError as exc:
        raise Refusal(f"cannot write replay slot {slot.number} firewall rules: {exc}") from exc
    lease.attempted.append("firewall")
    description = f"replay slot {slot.number} firewall setup"
    require_host_success(
        host.run([require_tool("nft"), "-f", str(rules)], description=description),
        description,
    )
    lease.attempted.append("daemon")
    description = f"replay slot {slot.number} daemon start"
    require_host_success(
        host.run(
            slot_daemon_command(slot, lease.token),
            description=description,
            timeout=SLOT_DAEMON_TIMEOUT_SECONDS + SLOT_COMMAND_TIMEOUT_SECONDS,
        ),
        description,
    )
    verify_slot_daemon_identity(
        slot, lease.token, context=context, docker_command=host.docker_command
    )


def await_slot_state(
    unit: str,
    name: str,
    accepted: str,
    host: SlotHost,
) -> list[str]:
    """Poll `unit`'s property `name` until it reads `accepted`; the problem when it never does."""
    deadline = host.monotonic() + SLOT_SETTLE_SECONDS
    while True:
        try:
            state = unit_property(unit, name, host)
        except Refusal as exc:
            return [str(exc)]
        if state == accepted:
            return []
        if host.monotonic() >= deadline:
            return [f"{unit} survived teardown ({name}={state})"]
        host.sleep(0.2)


def stop_slot_unit(unit: str, host: SlotHost, *, timeout: float) -> list[str]:
    """Stop one transient slot unit and prove the service manager unloaded it; the problems found."""
    errors: list[str] = []
    try:
        host.run(
            [require_tool("systemctl"), "stop", unit],
            description=f"{unit} stop",
            timeout=timeout,
        )
    except Refusal as exc:
        errors.append(str(exc))
    return errors + await_slot_state(unit, "LoadState", "not-found", host)


def require_slot_path_absent(path: pathlib.Path, host: SlotHost) -> list[str]:
    """The problem when `path` still exists after its owner stopped."""
    return [f"{path} survived teardown"] if host.exists(path) else []


def release_slot_slice(slot: ReplaySlot, host: SlotHost) -> list[str]:
    """Stop the slot slice, which ends anything still in it, revert its cap, and prove both; the problems found.

    The absence proofs decide, not the two commands' exit status: a slice a
    failed setup never realised cannot be stopped, yet is correctly gone.
    """
    errors: list[str] = []
    systemctl = require_tool("systemctl")
    for action in ("stop", "revert"):
        try:
            host.run(
                [systemctl, action, slot.slice_unit],
                description=f"{slot.slice_unit} {action}",
            )
        except Refusal as exc:
            errors.append(str(exc))
    errors += await_slot_state(slot.slice_unit, "ActiveState", "inactive", host)
    errors += require_slot_path_absent(CGROUP_ROOT / slot.slice_unit, host)
    try:
        if unit_property(slot.slice_unit, "DropInPaths", host):
            errors.append(f"{slot.slice_unit} kept its runtime memory cap")
    except Refusal as exc:
        errors.append(str(exc))
    return errors


def remove_slot_firewall(slot: ReplaySlot, host: SlotHost) -> list[str]:
    """Delete the slot's nft table and prove it absent, independently; the problems found."""
    errors: list[str] = []
    try:
        host.run(
            [require_tool("nft"), "delete", "table", "inet", slot.nft_table],
            description=f"replay slot {slot.number} firewall removal",
        )
    except Refusal as exc:
        errors.append(str(exc))
    try:
        if nft_table_present(slot, host):
            errors.append(f"nft table inet {slot.nft_table} survived teardown")
    except Refusal as exc:
        errors.append(str(exc))
    return errors


def remove_slot_netns(slot: ReplaySlot, host: SlotHost) -> list[str]:
    """Delete the slot's network namespace and prove its bind mount absent; the problems found."""
    errors: list[str] = []
    try:
        host.run(
            [require_tool("ip"), "netns", "delete", slot.name],
            description=f"replay slot {slot.number} namespace removal",
        )
    except Refusal as exc:
        errors.append(str(exc))
    return errors + require_slot_path_absent(slot.netns_path, host)


def release_replay_slot(lease: SlotLease, *, host: SlotHost) -> None:
    """Tear down every attempted slot resource, each independently, prove each absent, and unlock.

    The daemon stops first, taking its containerd and containers with it,
    then the uplink, then the slice, which ends anything left in the slot.
    Any unproved absence is one Refusal naming the slot and the recovery.
    """
    slot = lease.slot
    errors: list[str] = []
    if "daemon" in lease.attempted:
        errors += stop_slot_unit(
            slot.daemon_unit,
            host,
            timeout=SLOT_DAEMON_TIMEOUT_SECONDS + SLOT_COMMAND_TIMEOUT_SECONDS,
        )
        errors += require_slot_path_absent(slot.runtime_directory, host)
    if "uplink" in lease.attempted:
        errors += stop_slot_unit(
            slot.uplink_unit, host, timeout=SLOT_COMMAND_TIMEOUT_SECONDS
        )
        errors += require_slot_path_absent(slot.uplink_pidfile, host)
    if "slice" in lease.attempted:
        errors += release_slot_slice(slot, host)
    if "firewall" in lease.attempted:
        errors += remove_slot_firewall(slot, host)
    if "netns" in lease.attempted:
        errors += remove_slot_netns(slot, host)
    if lease.lock is not None:
        try:
            host.unlock(lease.lock)
        except OSError as exc:
            errors.append(f"cannot release replay slot lock: {exc}")
        lease.lock = None
    lease.released = True
    if errors:
        raise Refusal(
            f"replay slot {slot.number} teardown failed: "
            + "; ".join(errors)
            + f". Recover with: {slot_recovery_commands(slot)}"
        )


@dataclass(frozen=True)
class SlotMemory:
    """One isolated slot's memory accounting, read from its slice while the slice still exists.

    The counts are the slice's hierarchical `memory.events`, which include
    every cgroup below it: `oom` and `oom_kill` count an OOM at a job
    container's job-geometry cap as well as one at the slice's own
    SLOT_MEMORY_MAX, whichever job it hit, and `max` counts how often usage
    reached any of those limits. `peak` is the slice's `memory.peak` in
    bytes, None when unreadable.
    """

    slot: int
    oom: int
    oom_kill: int
    max_hits: int
    peak: int | None

    @property
    def exhausted(self) -> bool:
        """Whether memory, not the candidate, decided at least one job in the slot."""
        return bool(self.oom or self.oom_kill)

    def report(self) -> str:
        """The one-line accounting every slot run prints."""
        peak = "unrecorded" if self.peak is None else f"{self.peak / 2**30:.1f} GiB"
        return (
            f"memory peak {peak} of its {SLOT_MEMORY_MAX} cap; a memory limit in the slot "
            f"was hit {self.max_hits} time(s); {self.oom_kill} OOM kill(s) and {self.oom} "
            "OOM event(s) in the slot"
        )

    def refusal(self) -> str:
        """Why an exhausted slot's evidence is invalid."""
        return (
            f"replay slot {self.slot} recorded {self.oom_kill} OOM kill(s) and {self.oom} "
            f"OOM event(s) at a memory limit inside it (a job container's {JOB_GEOMETRY.get().container_memory} "
            f"or the slot's MemoryMax={SLOT_MEMORY_MAX}): memory, not the candidate, decided "
            "at least one job, so the evidence is invalid (valid build: False) whichever "
            "job it hit and whatever the jobs returned; bound the job's memory and replay it"
        )

    def evidence(self) -> dict[str, object]:
        """The accounting as the evidence directory records it; `oom_free` says only that no OOM invalidated it."""
        return {"slot": self.slot, "memory_max": SLOT_MEMORY_MAX, "peak": self.peak,
                "max": self.max_hits, "oom": self.oom, "oom_kill": self.oom_kill,
                "oom_free": not self.exhausted}


#: The cgroup2 mount option that would make `memory.events` count only the
#: cgroup itself, which would hide every kill below the slice.
LOCAL_EVENTS_OPTION = "memory_localevents"
PROC_MOUNTS = pathlib.Path("/proc/self/mounts")


def read_slot_memory(slot: ReplaySlot, host: SlotHost) -> SlotMemory:
    """The slice's own `memory.events` and `memory.peak`; a Refusal when the counts cannot be proved.

    Only the counts decide anything, so an unreadable peak is reported as
    unrecorded, while unreadable or incomplete events, or a cgroup2 mount
    whose `memory.events` is local, refuse: no OOM count is then provable.
    """
    cgroup = CGROUP_ROOT / slot.slice_unit
    cannot = f"cannot prove replay slot {slot.number}'s memory accounting"
    try:
        mounts = [line.split() for line in host.read_text(PROC_MOUNTS).splitlines()]
        options = [words[3].split(",") for words in mounts
                   if len(words) > 3 and words[1] == str(CGROUP_ROOT) and words[2] == "cgroup2"]
        events = dict(
            line.split() for line in host.read_text(cgroup / "memory.events").splitlines()
        )
        oom, kills, hits = int(events["oom"]), int(events["oom_kill"]), int(events["max"])
    except (OSError, ValueError, KeyError) as exc:
        raise Refusal(f"{cannot}: {exc}") from exc
    if len(options) != 1:
        raise Refusal(f"{cannot}: {len(options)} cgroup2 mount(s) at {CGROUP_ROOT}")
    if LOCAL_EVENTS_OPTION in options[0]:
        raise Refusal(
            f"{cannot}: cgroup2 is mounted with {LOCAL_EVENTS_OPTION}, so the slice's "
            "memory.events would not count a kill below it"
        )
    try:
        peak: int | None = int(host.read_text(cgroup / "memory.peak"))
    except (OSError, ValueError):
        peak = None
    return SlotMemory(slot.number, oom, kills, hits, peak)


def report_slot_memory_beside(slot: ReplaySlot, host: SlotHost) -> None:
    """Print the slot's accounting next to a body's own exception, which it never replaces."""
    try:
        line = read_slot_memory(slot, host).report()
    except Refusal as exc:
        line = str(exc)
    print(f"act-ci: slot {slot.number}: {line}", flush=True)


@contextlib.contextmanager
def replay_slot(
    slot: ReplaySlot,
    *,
    context: CommandContext,
    scratch: pathlib.Path,
    host: SlotHost = SlotHost(),
) -> Iterator[Callable[[], SlotMemory | None]]:
    """Run the body against `slot`'s daemon: none to start for slot 0, one owned for this invocation otherwise.

    The body receives the slot's meter: read_slot_memory for an isolated
    slot, None for slot 0, which has no slice. Before teardown removes the
    slice, an isolated slot always prints its accounting. After a body that
    returns, any OOM in the slot is then a Refusal; a body that raises keeps
    its own exception, with the accounting printed beside it.
    """
    if not slot.isolated:
        yield lambda: None
        return
    if not context.use_sudo or slot_of_environment(context.env) != slot.number:
        raise Refusal(
            f"replay slot {slot.number} needs --sudo and its own endpoint in the "
            "controlled environment"
        )
    lease = SlotLease(slot, new_slot_token())
    try:
        acquire_replay_slot(lease, context=context, scratch=scratch, host=host)
        print(
            f"act-ci: slot {slot.number}: own daemon {slot.docker_host}, "
            f"data-root {slot.data_root}, externally booked CPU ranges, "
            f"memory {SLOT_MEMORY_MAX}, uplinks {','.join(lease.uplinks)}",
            flush=True,
        )
        try:
            yield lambda: read_slot_memory(slot, host)
        except BaseException:
            report_slot_memory_beside(slot, host)
            raise
        memory = read_slot_memory(slot, host)
        print(f"act-ci: slot {slot.number}: {memory.report()}", flush=True)
        if memory.exhausted:
            raise Refusal(memory.refusal())
    finally:
        if not lease.released:
            with blocked_cleanup_signals():
                release_replay_slot(lease, host=host)


def act_prefix(act_binary: str, use_sudo: bool, env: Mapping[str, str]) -> list[str]:
    """The isolated command prefix for the act executable."""
    return isolated_command_prefix(act_binary, use_sudo, env)








@dataclass(frozen=True)
class JobGeometry:
    """How many job containers one replay runs at once, and what each one is held to (#873).

    `jobs` bounds act's admission: one token per manager-booked range, each
    owning its range until that job's cleanup ends. `cpus` is the width of the
    range a job is created on, and `memory_gib` its container's memory and
    swap cap. The default is the runner's geometry before #873: four jobs of
    sixteen CPUs (or the twelve-CPU fallback) at eight GiB. A geometry exists
    only when it fits by construction: its jobs times `memory_gib`, plus the
    slot's service share, within SLOT_MEMORY_MAX, and its jobs times `cpus`
    within REPLAY_CPU_LIMIT. Any other is a Refusal, never a smaller replay.
    """

    jobs: int = 4
    cpus: int = 16
    memory_gib: int = MAX_CONTAINER_MEMORY_GIB

    def __post_init__(self) -> None:
        """Refuse a count, width or cap out of range, and any memory or CPU over-subscription."""
        for name in ("jobs", "cpus", "memory_gib"):
            value = getattr(self, name)
            if type(value) is not int:
                raise Refusal(f"job geometry {name} must be an integer, not {value!r}")
        if not 1 <= self.jobs <= MAX_CONCURRENT_JOBS:
            raise Refusal(f"unsupported concurrent job count: {self.jobs}; need 1 to {MAX_CONCURRENT_JOBS}")
        if self.cpus not in JOB_CPU_WIDTHS:
            raise Refusal(f"unsupported per-job CPU width: {self.cpus}; need "
                          + " or ".join(str(width) for width in JOB_CPU_WIDTHS))
        if not 1 <= self.memory_gib <= MAX_CONTAINER_MEMORY_GIB:
            raise Refusal(f"unsupported per-job memory cap: {self.memory_gib} GiB; need 1 to "
                          f"{MAX_CONTAINER_MEMORY_GIB}")
        memory = self.jobs * self.memory_gib + SLOT_SERVICE_MEMORY_GIB
        if memory > SLOT_MEMORY_GIB:
            raise Refusal(
                f"memory over-subscribed: {self.jobs} jobs of {self.memory_gib} GiB plus the slot's "
                f"{SLOT_SERVICE_MEMORY_GIB} GiB service share need {memory} GiB, over its "
                f"MemoryMax={SLOT_MEMORY_MAX}; {self.jobs} jobs fit at most "
                f"{(SLOT_MEMORY_GIB - SLOT_SERVICE_MEMORY_GIB) // self.jobs} GiB each")
        cpus = self.jobs * self.cpus
        if cpus > REPLAY_CPU_LIMIT:
            raise Refusal(
                f"CPU over-subscribed: {self.jobs} jobs of {self.cpus} CPUs need {cpus} CPUs, over "
                f"the {REPLAY_CPU_LIMIT} one replay may book; at most {REPLAY_CPU_LIMIT // self.cpus} "
                f"jobs of {self.cpus} fit")

    @property
    def range_widths(self) -> tuple[int, ...]:
        """The booked range widths a job of this geometry is created on, widest first."""
        return JOB_CPU_WIDTHS[self.cpus]

    @property
    def fallback_cpus(self) -> int:
        """The narrowest accepted width: the pinned dispatcher's MILAN_CI_FALLBACK_CPUS."""
        return self.range_widths[-1]

    @property
    def container_memory(self) -> str:
        """Each job container's memory and swap cap, in Docker size syntax."""
        return f"{self.memory_gib}g"


DEFAULT_JOB_GEOMETRY = JobGeometry()
#: The geometry main() builds from --jobs, --job-cpus and --job-memory before
#: --cpu-ranges is parsed against it; every reader below takes it from here.
JOB_GEOMETRY: contextvars.ContextVar[JobGeometry] = contextvars.ContextVar(
    "job_geometry", default=DEFAULT_JOB_GEOMETRY)


def job_geometry_arguments(jobs: int | None, cpus: int | None, memory_gib: int | None) -> JobGeometry:
    """The geometry the command line asks for; an option it omits keeps the default's value."""
    chosen = {name: value for name, value in (("jobs", jobs), ("cpus", cpus), ("memory_gib", memory_gib))
              if value is not None}
    return replace(DEFAULT_JOB_GEOMETRY, **chosen)


def cpu_range_overlaps(named: Sequence[tuple[str, str]]) -> list[str]:
    """Each CPU two `(owner, "first-last")` ranges share, as `<owner> and <owner> share CPU <n>`; [] if disjoint."""
    holders: dict[int, str] = {}
    shared: list[str] = []
    for owner, text in named:
        first, last = (int(part) for part in text.split("-"))
        for cpu in range(first, last + 1):
            if cpu in holders:
                shared.append(f"{holders[cpu]} and {owner} share CPU {cpu}")
            else:
                holders[cpu] = owner
    return shared


def parse_cpu_ranges(raw: str | None) -> tuple[str, ...]:
    """Validate externally booked ranges; never derive placement from a slot number."""
    if not raw:
        raise Refusal("missing --cpu-ranges: manager-booked ranges are required")
    ranges = tuple(raw.split(","))
    host_cpus = os.cpu_count() or 1
    widths = JOB_GEOMETRY.get().range_widths
    for text in ranges:
        if not re.fullmatch(r"(?:0|[1-9][0-9]*)-(?:0|[1-9][0-9]*)", text):
            raise Refusal("invalid CPU range: " + text)
        first, last = map(int, text.split("-"))
        width = last - first + 1
        if width not in widths:
            raise Refusal(f"CPU range {text} has unsupported width {width}; need "
                          + " or ".join(str(each) for each in widths))
        if first % width:
            raise Refusal("CPU range is not aligned to its width: " + text)
        if last >= host_cpus:
            raise Refusal(f"CPU range {text} exceeds this host's {host_cpus} CPUs")
    shared = cpu_range_overlaps([(str(i), span) for i, span in enumerate(ranges)])
    if shared:
        raise Refusal("CPU ranges overlap: " + shared[0])
    return ranges


def job_cpu_ranges(slot: int, concurrency: int) -> tuple[str, ...]:
    """Select explicitly booked ranges for the bounded admission width."""
    ReplaySlot(slot)
    ranges = parse_cpu_ranges(",".join(BOOKED_CPU_RANGES.get()))
    jobs = JOB_GEOMETRY.get().jobs
    if not 1 <= concurrency <= jobs:
        raise Refusal("unsupported concurrent job count: " + str(concurrency))
    if len(ranges) < concurrency:
        raise Refusal(f"insufficient CPU ranges: {concurrency} jobs need distinct ranges")
    return ranges[:jobs]



def describe_job_cpu_ranges(slot: int, concurrency: int, ranges: Sequence[str]) -> str:
    """Report creation-time affinity, independent of daemon slot numbering."""
    return (f"act-ci: slot {slot}: up to {concurrency} concurrent jobs; "
            "created directly on reserved CPU ranges: " + ",".join(ranges))



def build_act_command(
    prefix: Sequence[str],
    workflow: str,
    layout: RunLayout,
    artifact_port: int,
    boundary: DockerBoundary,
    *,
    event_name: str = "pull_request",
) -> list[str]:
    """The exact act command line for `workflow` inside `boundary`; an unfit boundary or port is a Refusal.

    `event_name` is the run's event (ValidatedRun.event_name): ``pull_request``
    for a PR run, ``push`` for a branch run; nothing else is replayed.
    """
    if event_name not in ("pull_request", "push"):
        raise Refusal(f"act event {event_name!r} is not replayed")
    if not 1 <= artifact_port <= 65535:
        raise Refusal(f"invalid artifact-server port: {artifact_port}")
    if not boundary.toolcache_owned:
        raise Refusal("Docker boundary has no exclusive act tool-cache volume")
    if not boundary.toolcache_seeded:
        raise Refusal(
            "Docker boundary tool cache was never deterministically seeded; "
            "concurrent sibling jobs must not race the daemon copy-up"
        )
    if not boundary.job_volume_prefixes:
        raise Refusal("Docker boundary leases no act job-volume scope")
    try:
        gateway = ipaddress.ip_address(boundary.gateway or "")
    except ValueError as exc:
        raise Refusal("Docker boundary has no valid server-bind gateway") from exc
    if gateway.version != 4:
        raise Refusal("Docker boundary server-bind gateway must be IPv4")
    server_address = str(gateway)
    geometry = JOB_GEOMETRY.get()
    artifact_path = layout.artifacts / workflow
    artifact_path.mkdir(parents=True, exist_ok=True)
    return [
        *prefix,
        event_name,
        "--strict",
        "--no-recurse",
        "--rm",
        "--directory",
        str(layout.checkout),
        "--workflows",
        str(layout.checkout / WORKFLOWS[workflow]),
        "--eventpath",
        str(layout.event_path),
        *(word for label in RUNS_ON_LABELS for word in ("--platform", f"{label}={RUNNER_IMAGE}")),
        "--artifact-server-path",
        str(artifact_path),
        "--artifact-server-addr",
        server_address,
        "--artifact-server-port",
        str(artifact_port),
        "--action-cache-path",
        str(layout.action_cache),
        "--action-offline-mode",
        "--cache-server-path",
        str(layout.cache_server),
        "--cache-server-addr",
        server_address,
        "--cache-server-port",
        "0",
        "--env-file",
        str(layout.env_file),
        "--secret-file",
        str(layout.secret_file),
        "--var-file",
        str(layout.var_file),
        "--input-file",
        str(layout.input_file),
        "--secret",
        "GITHUB_TOKEN=",
        "--container-daemon-socket",
        "-",
        "--concurrent-jobs",
        str(min(geometry.jobs, len(BOOKED_CPU_RANGES.get()))),
        "--env", "MILAN_CI_CPU_RANGES=" + ",".join(BOOKED_CPU_RANGES.get()),
        "--env", "MILAN_CI_FALLBACK_CPUS=" + str(geometry.fallback_cpus),
        "--container-options",
        f"--label={DOCKER_OWNER_LABEL}={boundary.token} "
        f"--memory={geometry.container_memory} --memory-swap={geometry.container_memory}",
        "--network",
        boundary.name,
    ]


def allocate_tcp_port() -> int:
    """Select a currently free host port; a later bind race fails closed in act."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            listener.bind(("", 0))
            port = listener.getsockname()[1]
    except OSError as exc:
        raise Refusal(f"cannot allocate an artifact-server port: {exc}") from exc
    if not isinstance(port, int) or not 1 <= port <= 65535:
        raise Refusal(f"host returned an invalid artifact-server port: {port!r}")
    return port


@dataclass(frozen=True)
class ContainmentPolicy:
    """The signal ladder a stranded process group is walked down, and the seams around it.

    The default is the production ladder. One production site substitutes the
    escalation per call - the timeout path of run_tracked_process_group_command
    walks straight to SIGKILL - and the self-test substitutes fields to shorten
    the wait or to observe the walk.
    """

    escalation: Sequence[tuple[int, float]] = (
        (signal.SIGINT, 10),
        (signal.SIGTERM, 10),
        (signal.SIGKILL, 5),
    )
    group_exists: Callable[..., bool] | None = None
    signal_group: Callable[..., None] | None = None
    sleep: Callable[[float], None] = time.sleep
    recovery_notice: Callable[[str], None] | None = None


def terminate_act_process_group(
    process: subprocess.Popen[object],
    *,
    use_sudo: bool,
    primary: BaseException,
    policy: ContainmentPolicy = ContainmentPolicy(),
) -> None:
    """Escalate signals until the process group is provably gone, then reap its leader."""
    check_group = policy.group_exists or process_group_exists
    send_group_signal = policy.signal_group or signal_process_group
    sleep = policy.sleep
    notify_recovery = policy.recovery_notice or (
        lambda message: print(message, file=sys.stderr, flush=True)
    )
    group_absent = False
    for sent_signal, timeout in policy.escalation:
        try:
            if not check_group(process.pid, use_sudo=use_sudo):
                group_absent = True
                break
        except Exception:
            # Inspection failure must not suppress the privileged signal.
            pass
        try:
            send_group_signal(process.pid, sent_signal, use_sudo=use_sudo)
        except ProcessLookupError:
            # A missing result is encouraging but is not the final proof; the
            # absence check below remains authoritative.
            pass
        except Exception:
            # Escalate through the remaining signals, then require proof.
            continue
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                process.poll()
            except Exception:
                pass
            try:
                if not check_group(process.pid, use_sudo=use_sudo):
                    group_absent = True
                    break
            except Exception:
                pass
            try:
                sleep(0.1)
            except Exception:
                pass
        if group_absent:
            break

    # Detection is not containment. If the escalation could not establish
    # absence, stay on this side of the Docker boundary and keep using bounded
    # kill/check commands until the group is provably gone. An operator can
    # restore sudo/daemon health or terminate the printed PGID externally.
    recovery_round = 0
    while not group_absent:
        recovery_round += 1
        detail = "still live"
        try:
            group_absent = not check_group(process.pid, use_sudo=use_sudo)
        except Exception as exc:
            detail = f"absence is unprovable ({exc})"
        if group_absent:
            break
        try:
            send_group_signal(process.pid, signal.SIGKILL, use_sudo=use_sudo)
        except ProcessLookupError:
            detail = "kill reports missing; awaiting independent absence proof"
        except Exception as exc:
            detail = f"kill failed ({exc})"
        if recovery_round == 1 or recovery_round % 20 == 0:
            try:
                notify_recovery(
                    "act-ci: containment hold for host process group "
                    f"{process.pid}: {detail}; Docker teardown is paused. "
                    "Restore sudo/kill access or terminate that process group "
                    "externally; retrying until absence is proven."
                )
            except Exception:
                # Diagnostics have no authority to release containment.
                pass
        try:
            process.poll()
        except Exception:
            pass
        try:
            sleep(0.25)
        except Exception:
            pass

    try:
        process.wait(timeout=1)
    except subprocess.TimeoutExpired:
        raise Refusal("cannot reap interrupted host process leader") from primary


@dataclass(frozen=True)
class ProcessSeams:
    """The spawn and containment collaborators a process-group boundary calls through.

    The defaults are production; only the self-test replaces a field, and it
    replaces several at once, so they are one value rather than four keywords.
    """

    popen: Callable[..., subprocess.Popen[object]] = subprocess.Popen
    terminate_group: Callable[..., None] = terminate_act_process_group
    group_exists: Callable[..., bool] | None = None
    before_terminate_group: Callable[[], None] | None = None
    observe: Callable[[str], None] | None = None


def run_act_process(
    command: Sequence[str],
    *,
    context: CommandContext,
    check: bool = False,
    started: Callable[[int], None] | None = None,
    seams: ProcessSeams = ProcessSeams(),
) -> subprocess.CompletedProcess[object]:
    """Run act in its own process group and reap that group on interruption."""
    del check  # This boundary always returns the workflow status to its caller.
    popen = seams.popen
    terminate_group = seams.terminate_group
    group_exists = seams.group_exists
    before_terminate_group = seams.before_terminate_group
    process: subprocess.Popen[object] | None = None
    try:
        # Latch parent cleanup signals across fork/exec, Popen return, and
        # assignment. Caught dispositions reset on exec, so unlike a blocked
        # mask this does not prevent the act child receiving INT/TERM/HUP.
        with deferred_cleanup_signal_delivery():
            capture_options = ({"stdout": subprocess.PIPE, "stderr": subprocess.STDOUT, "text": True}
                               if seams.observe is not None else {})
            process = popen(
                command,
                cwd=context.cwd,
                env=dict(context.env),
                start_new_session=True,
                **capture_options,
            )
        if started is not None:
            started(process.pid)
        if seams.observe is not None:
            if process.stdout is None:
                raise Refusal("structured execution stream is unavailable")
            for line in process.stdout:
                seams.observe(line)
        returncode = process.wait()
        check_group = group_exists or process_group_exists
        if check_group(process.pid, use_sudo=context.use_sudo):
            raise Refusal("act process group survived its leader")
        return subprocess.CompletedProcess(command, returncode)
    except BaseException as primary:
        if process is not None:
            if before_terminate_group is not None:
                before_terminate_group()
            with blocked_cleanup_signals():
                terminate_group(process, use_sudo=context.use_sudo, primary=primary)
        raise


def sudo_process_group_signal(
    process_group: int,
    sent_signal: int,
    *,
    run_command: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> subprocess.CompletedProcess[str]:
    """The result of `sudo kill -SIGNAL -- -PGID`; a timeout or launch error is a Refusal."""
    signal_name = (
        "0"
        if sent_signal == 0
        else signal.Signals(sent_signal).name.removeprefix("SIG")
    )
    try:
        return run_command(
            [
                require_tool("sudo"),
                "-n",
                "--",
                require_tool("kill"),
                f"-{signal_name}",
                "--",
                f"-{process_group}",
            ],
            env={
                "PATH": SAFE_PATH,
                "LANG": "C.UTF-8",
                "LC_ALL": "C.UTF-8",
            },
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=DOCKER_COMMAND_TIMEOUT,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise Refusal("privileged process-group signal timed out") from exc
    except OSError as exc:
        raise Refusal(f"cannot run privileged process-group signal: {exc}") from exc


def process_group_signal_reports_missing(
    result: subprocess.CompletedProcess[str],
) -> bool:
    """Whether a failed privileged kill says the process group does not exist."""
    return result.returncode != 0 and "no such process" in result.stderr.lower()


def process_group_exists(
    process_group: int,
    *,
    use_sudo: bool,
    run_command: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    kill_group: Callable[[int, int], None] = os.killpg,
) -> bool:
    """Whether `process_group` still has a member; an unanswerable check is a Refusal."""
    if process_group <= 0:
        raise Refusal("invalid host process-group ID")
    if use_sudo:
        result = sudo_process_group_signal(
            process_group, 0, run_command=run_command
        )
        if result.returncode == 0:
            return True
        if process_group_signal_reports_missing(result):
            return False
        detail = result.stderr.strip().splitlines()
        suffix = f": {detail[-1]}" if detail else ""
        raise Refusal(f"cannot inspect host process group{suffix}")
    try:
        kill_group(process_group, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError as exc:
        raise Refusal("cannot inspect unprivileged host process group") from exc


def signal_process_group(
    process_group: int,
    sent_signal: int,
    *,
    use_sudo: bool,
    run_command: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    kill_group: Callable[[int, int], None] = os.killpg,
) -> None:
    """Send `sent_signal` to the whole group; a missing group is a ProcessLookupError."""
    if not use_sudo:
        try:
            kill_group(process_group, sent_signal)
            return
        except PermissionError as exc:
            raise Refusal("cannot signal unprivileged host process group") from exc
    result = sudo_process_group_signal(
        process_group, sent_signal, run_command=run_command
    )
    if result.returncode != 0:
        if process_group_signal_reports_missing(result):
            raise ProcessLookupError(process_group)
        detail = result.stderr.strip().splitlines()
        suffix = f": {detail[-1]}" if detail else ""
        raise Refusal(f"cannot signal host process group{suffix}")


def run_tracked_process_group_command(
    command: Sequence[str],
    *,
    context: CommandContext,
    timeout: float,
    seams: ProcessSeams = ProcessSeams(),
) -> subprocess.CompletedProcess[str]:
    """Run a host command without letting a sudo child outlive its CLI."""
    popen = seams.popen
    terminate_group = seams.terminate_group
    group_exists = seams.group_exists
    process: subprocess.Popen[str] | None = None
    group_absent = False
    current_mask = signal.pthread_sigmask(signal.SIG_BLOCK, set())
    cleanup_mask_inherited = all(item in current_mask for item in CLEANUP_SIGNALS)
    try:
        if (
            threading.current_thread() is threading.main_thread()
            and not cleanup_mask_inherited
        ):
            with deferred_cleanup_signal_delivery():
                process = popen(
                    command,
                    cwd=context.cwd,
                    env=dict(context.env),
                    text=True,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    start_new_session=True,
                )
        else:
            # Protected cleanup scopes and runner workers already have these
            # signals blocked, closing the Popen handoff; workers also cannot
            # call signal.signal(). A failed child is killed as a complete
            # PGID below, with SIGKILL first because the mask survives exec.
            process = popen(
                command,
                cwd=context.cwd,
                env=dict(context.env),
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                start_new_session=True,
            )
        stdout, stderr = process.communicate(timeout=timeout)
        check_group = group_exists or process_group_exists
        if check_group(process.pid, use_sudo=context.use_sudo):
            raise Refusal("host command process group survived its leader")
        group_absent = True
        return subprocess.CompletedProcess(
            command,
            process.returncode,
            stdout,
            stderr,
        )
    except BaseException as primary:
        if process is not None and not group_absent:
            with blocked_cleanup_signals():
                if (
                    terminate_group is terminate_act_process_group
                    and (
                        threading.current_thread() is not threading.main_thread()
                        or cleanup_mask_inherited
                    )
                ):
                    terminate_group(
                        process,
                        use_sudo=context.use_sudo,
                        primary=primary,
                        policy=ContainmentPolicy(escalation=((signal.SIGKILL, 5),)),
                    )
                else:
                    terminate_group(process, use_sudo=context.use_sudo, primary=primary)
                # The leader is reaped above; drain its captured pipes without
                # allowing pipe cleanup to precede process-group containment.
                try:
                    process.communicate(timeout=1)
                except subprocess.TimeoutExpired as exc:
                    raise Refusal(
                        "cannot drain terminated host command pipes"
                    ) from exc
        raise


def process_group_inventory(process_group: int) -> list[tuple[int, str, int]]:
    """Return (pid, state, effective uid) for one host process group."""
    try:
        result = subprocess.run(
            [require_tool("ps"), "-eo", "pid=,pgid=,stat=,euid="],
            env={"PATH": SAFE_PATH, "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8"},
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=DOCKER_COMMAND_TIMEOUT,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise Refusal("act process-group inventory timed out") from exc
    if result.returncode != 0:
        detail = result.stderr.strip().splitlines()
        suffix = f": {detail[-1]}" if detail else ""
        raise Refusal(f"cannot inventory act process group{suffix}")
    members: list[tuple[int, str, int]] = []
    for line in result.stdout.splitlines():
        fields = line.split()
        if len(fields) != 4:
            raise Refusal("host returned malformed process-group metadata")
        try:
            pid, pgid, effective_uid = int(fields[0]), int(fields[1]), int(fields[3])
        except ValueError as exc:
            raise Refusal("host returned malformed process-group identity") from exc
        if pgid == process_group:
            members.append((pid, fields[2], effective_uid))
    return sorted(members)


def wait_for_frozen_process_group(
    process_group: int,
    expected_pids: set[int],
    *,
    timeout: float = 5,
) -> list[tuple[int, str, int]]:
    """The group's members once every one is stopped; a missed deadline is a Refusal."""
    deadline = time.monotonic() + timeout
    while True:
        members = process_group_inventory(process_group)
        current_pids = {pid for pid, _state, _uid in members}
        if (
            members
            and expected_pids.issubset(current_pids)
            and all(state.startswith("T") for _pid, state, _uid in members)
        ):
            return members
        if time.monotonic() >= deadline:
            raise Refusal("act process group did not freeze completely")
        time.sleep(0.1)


def require_runtime(
    act_binary: str,
    use_sudo: bool,
    layout: RunLayout,
    env: Mapping[str, str],
) -> list[str]:
    """The act prefix once the pinned act bytes, its version and a reachable Docker daemon are proven.

    The prefix names the run's private copy of the verified bytes, never
    `act_binary`, so the version probe and every later spawn run those bytes
    even if the operator's file is replaced meanwhile.
    """
    private_act = stage_pinned_act_binary(act_binary, layout.root / "act-bin")
    version_text = capture(
        [private_act, "--version"],
        cwd=layout.invocation,
        env=env,
        description="act version check",
    )
    require_supported_act_build(version_text)

    run_docker(
        ["info", "--format", "{{.ServerVersion}}"],
        context=CommandContext(use_sudo=use_sudo, cwd=layout.invocation, env=env),
        description="Docker daemon check",
    )
    return act_prefix(private_act, use_sudo, env)


@dataclass(frozen=True)
class SpawnSeams:
    """The collaborators one act spawn calls through: the live-state query, the spawn, and the last gate.

    The defaults are production; the self-test and the workflow loop each
    replace one or two of them, so they travel as one value rather than three
    keywords threaded through every caller.
    """

    query: Callable[[int, str], PullRequest] = query_pull_request
    run_process: Callable[..., subprocess.CompletedProcess[object]] = run_act_process
    pre_spawn: Callable[[], None] | None = None


def execute_act_boundary(
    command: Sequence[str],
    *,
    run: ValidatedRun,
    context: CommandContext,
    integrity_check: Callable[[], None],
    seams: SpawnSeams = SpawnSeams(),
) -> int:
    """Bind one act process between fresh remote-state and byte checks.

    ``seams.pre_spawn`` runs after every other pre-spawn check and immediately
    before the process starts; the lease gate lives there so no round trip
    separates its inventory from act's first mount.

    act stays interruptible inside a caller's hold of the cleanup signals,
    the CPU-range monitor's: they are unblocked for the whole boundary, so a
    held one is delivered on entry. Closing the window preserves an active
    failure if a signal interrupts the first restore; the final restore
    completes before the monitor receives either outcome (#730).
    """
    held = signal.pthread_sigmask(signal.SIG_BLOCK, ())
    primary: BaseException | None = None
    try:
        try:
            signal.pthread_sigmask(signal.SIG_UNBLOCK, CLEANUP_SIGNALS)
            require_live_subject(run, seams.query)
            integrity_check()
            if seams.pre_spawn is not None:
                seams.pre_spawn()
            try:
                result = seams.run_process(
                    command,
                    context=replace(context, env=dict(context.env)),
                    check=False,
                )
            except OSError as exc:
                raise Refusal(f"cannot start act: {exc}") from exc
            require_live_subject(run, seams.query)
            integrity_check()
            return result.returncode
        except BaseException as exc:
            primary = exc
            raise
        finally:
            signal.pthread_sigmask(signal.SIG_SETMASK, held)
    except TerminationRequest as delivered:
        # The first restore can itself be interrupted before it blocks.
        # The latch defers repeats; restore the hold before any diagnostic.
        signal.pthread_sigmask(signal.SIG_SETMASK, held)
        if primary is None or primary is delivered:
            raise
        try:
            print(
                f"act-ci: act boundary closing was interrupted ({type(delivered).__name__}: "
                f"{delivered}); the failure already propagating is kept",
                file=sys.stderr,
                flush=True,
            )
        except Exception:
            # Diagnostics have no authority to replace what propagates.
            pass
        raise primary
    finally:
        signal.pthread_sigmask(signal.SIG_SETMASK, held)


@dataclass
class JobCpuRanges:
    """Read-only CPU placement audit; the dispatcher owns creation and admission."""

    boundary: DockerBoundary
    ranges: tuple[str, ...]
    read_cpus: Callable[[str], subprocess.CompletedProcess[str]]
    held: dict[str, int] = field(default_factory=dict)
    placements: dict[str, str] = field(default_factory=dict)
    outcome: dict[str, str] = field(default_factory=dict)
    most_at_once: int = 0
    problems: list[str] = field(default_factory=list)

    def parse(self, line: str) -> tuple[str, str] | None:
        """(action, container ID) of one owned container's event line; anything else is recorded as a problem."""
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            self.problems.append(f"unreadable Docker event line {line.strip()[:80]!r}")
            return None
        actor = event.get("Actor") if isinstance(event, dict) else None
        action = event.get("Action") if isinstance(event, dict) else None
        container_id = actor.get("ID") if isinstance(actor, dict) else None
        attributes = actor.get("Attributes") if isinstance(actor, dict) else None
        if (
            not isinstance(event, dict)
            or event.get("Type") != "container"
            or action not in JOB_CPU_RANGE_EVENTS
            or not isinstance(container_id, str)
            or not DOCKER_ID_RE.fullmatch(container_id)
            or not isinstance(attributes, dict)
        ):
            self.problems.append(f"malformed Docker event line {line.strip()[:80]!r}")
            return None
        if attributes.get(DOCKER_OWNER_LABEL) != self.boundary.token:
            self.problems.append(
                f"Docker reported container {container_id[:12]}, which this boundary does not own"
            )
            return None
        return action, container_id

    def effective_cpus(self, container_id: str) -> str | None:
        """The container's cpuset as the daemon holds it; None once the daemon has no such container.

        An inspect that fails or times out proves nothing, so it is a Refusal.
        """
        result = self.read_cpus(container_id)
        if result.returncode == 0:
            return (result.stdout or "").strip()
        if "No such container" in (result.stderr or ""):
            return None
        detail = (result.stderr or "").strip().splitlines()
        raise Refusal("docker container inspect failed" + (f": {detail[-1]}" if detail else ""))

    def release(self, container_id: str) -> None:
        """Only proven removal releases an observed range."""
        self.held.pop(container_id, None)

    def check(self, container_id: str) -> None:
        """Inspect initial and later placement without issuing any mutation."""
        try:
            cpus = self.effective_cpus(container_id)
        except Refusal as exc:
            self.problems.append(str(exc))
            return
        if cpus is None:
            self.release(container_id)
            self.outcome.setdefault(container_id, "gone")
            return
        if cpus not in self.ranges:
            self.problems.append(f"job container {container_id[:12]} has unbooked CPU range {cpus!r}")
            self.outcome[container_id] = "invalid"
            return
        index = self.ranges.index(cpus)
        if container_id in self.held and self.held[container_id] != index:
            self.problems.append(f"job container {container_id[:12]} moved after creation")
            return
        for holder in list(self.held):
            if holder != container_id and self.held[holder] == index:
                # A queued destroy event may trail a completed removal.
                if self.effective_cpus(holder) is None:
                    self.release(holder)
                else:
                    self.problems.append(f"job containers share CPU range {cpus}")
                    return
        self.held[container_id] = index
        self.placements[container_id] = cpus
        self.outcome[container_id] = "verified"
        self.most_at_once = max(self.most_at_once, len(self.held))

    def observe(self, line: str) -> None:
        """Audit one owned event; updates are checked but never requested."""
        event = self.parse(line)
        if event is None:
            return
        action, container_id = event
        if action == "destroy":
            self.release(container_id)
        elif action in ("create", "start", "update"):
            self.check(container_id)

    @property
    def created(self) -> int:
        """Owned job containers observed by the monitor."""
        return len(self.outcome)

    @property
    def verified(self) -> int:
        """Containers whose actual cpuset matched their original reservation."""
        return sum(1 for each in self.outcome.values() if each == "verified")

    def summary(self) -> str:
        """Report inspection coverage and peak simultaneous reservations."""
        gone = sum(1 for each in self.outcome.values() if each == "gone")
        return (f"{self.created} job container(s) created: {self.verified} verified, "
                f"{gone} removed before inspection; at most {self.most_at_once} held a range at once")


def read_job_cpu_events(process: subprocess.Popen[str], record: JobCpuRanges) -> None:
    """Feed every line of the event stream to `record` until it ends; a reader failure is recorded, never raised."""
    try:
        for line in process.stdout or ():
            if line.strip():
                record.observe(line)
    except Exception as exc:
        record.problems.append(f"the CPU-range monitor stopped reading events: {exc}")


def join_job_cpu_reader(
    reader: threading.Thread, record: JobCpuRanges, stream_group: int
) -> BaseException | None:
    """Wait until the monitor's reader has provably ended; the first join failure, for the caller to raise after.

    Each of the reader's inspections is bounded on its own. A reader still
    running after the bounded wait is a problem and a printed containment
    hold, and the wait goes on: Docker teardown never overlaps an inspection in
    flight, and a failed join proves nothing about the thread.
    """
    failure: BaseException | None = None
    timeout: float | None = DOCKER_COMMAND_TIMEOUT + 10
    while True:
        try:
            reader.join(timeout=timeout)
        except Exception as exc:
            failure = failure or exc
            time.sleep(0.25)
        if not reader.is_alive():
            return failure
        if timeout is not None:
            timeout = None
            record.problems.append("the CPU-range monitor survived its bounded shutdown")
            try:
                print(
                    "act-ci: containment hold for the CPU-range monitor's reader (event "
                    f"stream process group {stream_group}); Docker teardown is paused "
                    "until it ends",
                    file=sys.stderr,
                    flush=True,
                )
            except Exception:
                # Diagnostics have no authority to release containment.
                pass


def stop_job_cpu_range_monitor(
    process: subprocess.Popen[str],
    reader: threading.Thread | None,
    record: JobCpuRanges,
    *,
    context: CommandContext,
    seams: ProcessSeams,
    primary: BaseException | None = None,
) -> None:
    """End the event stream's whole process group, then join its reader, before the Docker boundary can unwind.

    Each step runs whatever an earlier one raised: a failed containment or
    leader reap still has the reader joined, proven ended, and its pipe
    closed. Only then is a failure surfaced, and the first one wins. A
    `primary` already propagating, an interrupt or the body's own failure,
    is left for the caller to re-raise with its exit status and diagnostic,
    and every cleanup failure is printed beside it. Without one, the first
    cleanup failure is raised and each later one printed.
    """
    failures: list[BaseException] = []
    with blocked_cleanup_signals():
        try:
            ended_early = process.poll() is not None
        except Exception as exc:
            ended_early = False
            record.problems.append(f"cannot tell whether the Docker event stream ended early: {exc}")
        try:
            seams.terminate_group(
                process,
                use_sudo=context.use_sudo,
                primary=Refusal("the CPU-range monitor is stopping"),
            )
        except BaseException as exc:
            failures.append(exc)
        if reader is not None and reader.ident is not None:
            failure = join_job_cpu_reader(reader, record, process.pid)
            if failure is not None:
                failures.append(failure)
        try:
            if process.stdout is not None:
                process.stdout.close()
        except Exception as exc:
            failures.append(exc)
        if ended_early:
            record.problems.append(
                f"the Docker event stream ended before act did (exit {process.returncode}); "
                "later container placements were not observed"
            )
        for later in failures if primary is not None else failures[1:]:
            try:
                print(
                    f"act-ci: CPU-range monitor cleanup also failed: {type(later).__name__}: {later}",
                    file=sys.stderr,
                    flush=True,
                )
            except Exception:
                # Diagnostics have no authority to replace the first failure.
                pass
    if primary is not None:
        return
    if failures:
        raise failures[0]


@contextlib.contextmanager
def job_cpu_range_monitor(
    boundary: DockerBoundary,
    ranges: Sequence[str],
    *,
    context: CommandContext,
    seams: ProcessSeams = ProcessSeams(),
) -> Iterator[JobCpuRanges]:
    """Audit placement while preserving the existing signal-safe event cleanup."""

    def read_cpus(container_id: str) -> subprocess.CompletedProcess[str]:
        """Read one owned container's effective cpuset."""
        return run_docker(
            ["container", "inspect", "--format", "{{.HostConfig.CpusetCpus}}", container_id],
            context=context,
            description="job container CPU-range read",
            check=False,
        )

    record = JobCpuRanges(boundary, tuple(ranges), read_cpus)
    if not ranges:
        yield record
        return
    command = [
        *docker_prefix(context.use_sudo, context.env),
        "events",
        "--since",
        str(int(time.time()) - 1),
        "--format",
        "{{json .}}",
        "--filter",
        "type=container",
        "--filter",
        f"label={DOCKER_OWNER_LABEL}={boundary.token}",
        *(word for name in JOB_CPU_RANGE_EVENTS for word in ("--filter", f"event={name}")),
    ]
    process: subprocess.Popen[str] | None = None
    reader: threading.Thread | None = None
    primary: BaseException | None = None
    released = signal.pthread_sigmask(signal.SIG_BLOCK, ())
    with blocked_cleanup_signals():
        held = signal.pthread_sigmask(signal.SIG_BLOCK, ())
    try:
        try:
            with deferred_cleanup_signal_delivery():
                process = seams.popen(
                    command,
                    cwd=context.cwd,
                    env=dict(context.env),
                    text=True,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
        except OSError as exc:
            raise Refusal(f"cannot start the CPU-range monitor: {exc}") from exc
        # Held from here, by one C call, so the body's end has no unmasked point.
        signal.pthread_sigmask(signal.SIG_BLOCK, held)
        reader = threading.Thread(
            target=read_job_cpu_events,
            args=(process, record),
            name="act-ci-cpu-range-monitor",
            daemon=True,
        )
        start_cleanup_thread_or_refuse(reader, "CPU-range monitor")
        yield record
    except BaseException as exc:
        primary = exc
        raise
    finally:
        with TerminationRequest.delivered_after(released, primary, "CPU-range monitor cleanup"):
            if process is not None:
                stop_job_cpu_range_monitor(
                    process, reader, record, context=context, seams=seams, primary=primary
                )


def report_job_cpu_ranges(workflow: str, record: JobCpuRanges) -> None:
    """Print what `workflow`'s job containers got, and each problem as a warning; nothing for a run without ranges."""
    if not record.ranges:
        return
    print(f"act-ci: {workflow}: CPU ranges: {record.summary()}", flush=True)
    for problem in record.problems:
        print(
            f"act-ci: WARNING: {workflow}: CPU ranges: {problem}",
            file=sys.stderr,
            flush=True,
        )


@dataclass(frozen=True)
class WorkflowPlan:
    """What one validation run executes: the selection it came from, and how each workflow is launched.

    The six travel together from `run_validation` into the helpers it hoists,
    so a reader checks one value rather than six more keywords. `cpu_ranges`
    are booked externally and assigned before container creation.
    """

    workflows: Sequence[str]
    candidate_worktree: pathlib.Path
    job_volume_scope: Mapping[str, str]
    prefix: Sequence[str]
    dry_run: bool
    cpu_ranges: tuple[str, ...] = ()
    evidence_directory: pathlib.Path | None = None
    #: The replay slot's meter (replay_slot); None for slot 0.
    slot_memory: Callable[[], SlotMemory | None] = lambda: None
    #: A branch run's verified push (verify_branch_history); None for a PR run.
    branch_push: BranchPush | None = None


def check_run_integrity(
    run: ValidatedRun, layout: RunLayout, plan: WorkflowPlan
) -> None:
    """Re-verify the isolation layout and both checkouts."""
    validate_isolation_layout(layout)
    validate_checkout(
        run.subject, plan.candidate_worktree, plan.workflows, label="candidate worktree"
    )
    validate_checkout(
        run.subject, layout.checkout, plan.workflows, label="materialized checkout"
    )


class JobFailed(Refusal):
    """The first observed job failure, after its durable execution event was written."""


@dataclass
class ReplayEvents:
    """Retain scheduler observations; ordinary command output cannot forge a verdict."""

    path: pathlib.Path
    first_failure: str | None = None
    outcomes: dict[str, str] = field(default_factory=dict)

    def observe(self, line: str) -> None:
        """Record structured step/job results and interrupt on the first failed job."""
        print(line, end="", flush=True)
        try:
            value = json.loads(line)
        except (ValueError, TypeError):
            return
        if not isinstance(value, dict) or value.get("raw_output") or value.get("dryrun"):
            return
        started = (value.get("stepid") == ["--setup-job"]
                   and value.get("msg") == "\u2b50 Run Set up job")
        if "stepResult" not in value and "jobResult" not in value and "cpuRange" not in value and not started:
            return
        job = value.get("job")
        if not isinstance(job, str) or not job.strip() or not isinstance(value.get("jobID"), str):
            raise Refusal("scheduler result lacks a job identity")
        row = {key: value[key] for key in ("job", "jobID", "matrix", "step", "stepID", "stage",
                                           "stepResult", "jobResult", "cpuRange") if key in value}
        row["job"] = job.strip()
        if started:
            row["jobStarted"] = True
        with self.path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n")
            stream.flush()
        if "jobResult" in row:
            self.outcomes[row["job"]] = row["jobResult"]
            if row["jobResult"] not in ("success", "skipped"):
                self.first_failure = row["job"]
                raise JobFailed("first failed job: " + row["job"])


def workflow_selection(layout: RunLayout, workflows: Sequence[str]) -> pathlib.Path:
    """Stage byte-identical workflow files outside the checkout for one shared scheduler."""
    directory = layout.temporary / "selected-workflows"
    directory.mkdir()
    for name in workflows:
        source = layout.checkout / WORKFLOWS[name]
        target = directory / source.name
        with target.open("xb") as stream:
            stream.write(source.read_bytes())
        target.chmod(0o444)
    return directory


def verify_workflow_selection(layout: RunLayout, workflows: Sequence[str], directory: pathlib.Path) -> None:
    """Refuse changed bytes, extra files or symlinks in the private selection."""
    expected = {pathlib.Path(WORKFLOWS[name]).name for name in workflows}
    if directory.is_symlink() or {path.name for path in directory.iterdir()} != expected:
        raise Refusal("private workflow selection inventory differs")
    for name in workflows:
        source = layout.checkout / WORKFLOWS[name]
        target = directory / source.name
        if not stat.S_ISREG(target.lstat().st_mode) or target.read_bytes() != source.read_bytes():
            raise Refusal("private workflow selection differs: " + source.name)


def prepare_evidence_directory(requested: pathlib.Path | None, candidate: pathlib.Path) -> pathlib.Path:
    """Create a private durable destination, refusing the candidate tree or an existing target."""
    if requested is None:
        directory = pathlib.Path(tempfile.mkdtemp(prefix="act-ci-evidence-")).resolve()
        if directory.is_relative_to(candidate):
            directory.rmdir()
            raise Refusal("evidence directory must be outside the candidate tree")
        return directory
    directory = requested.expanduser().absolute()
    if directory.resolve().is_relative_to(candidate):
        raise Refusal("evidence directory must be outside the candidate tree")
    try:
        directory.mkdir(mode=0o700)
    except OSError as exc:
        raise Refusal("evidence directory must be a new writable directory") from exc
    return directory.resolve()


def stage_evidence_helpers(source: pathlib.Path, readers: pathlib.Path,
                           pins: Mapping[str, str]) -> None:
    """Copy verified bytes, never links or imported modules, into a fresh private directory."""
    readers.mkdir()
    for name, digest in pins.items():
        path = source / name
        if path.is_symlink() or not path.is_file():
            raise Refusal("pinned evidence helper is unavailable: " + name)
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != digest:
            raise Refusal("pinned evidence helper differs: " + name)
        target = readers / name
        target.write_bytes(raw)
        target.chmod(0o444)


def local_manifest_subject(run: ValidatedRun, tree: str, merge_base: str | None) -> dict[str, str]:
    """The evidence subject, in exactly the shape the pinned ci_manifest.py schema accepts.

    That schema refuses undocumented keys. A PR subject carries the base and
    merge base the PR was judged against. A push subject is the four keys a
    hosted push manifest carries; a branch run's ref, live tip and push base
    are in its own record beside this manifest (BRANCH_PUSH_RECORD), whose
    head and tree must equal this subject's.
    """
    subject = {"repository": run.repository, "head": run.head_sha, "event": run.event_name, "tree": tree}
    if run.pr is not None:
        subject["base"] = run.validation_base
        subject["merge_base"] = merge_base or ""
    return subject


def emit_local_manifest(run: ValidatedRun, layout: RunLayout, events: ReplayEvents,
                        artifacts: pathlib.Path, output: pathlib.Path, failed: bool) -> None:
    """Run only digest-pinned reader code; candidate workflows and ZIP members remain data."""
    readers = layout.temporary / "evidence-readers"
    stage_evidence_helpers(pathlib.Path(__file__).resolve().parent, readers, EVIDENCE_HELPERS)
    pins = readers / "pins.json"
    pins.write_text(json.dumps(EVIDENCE_HELPERS))
    tree = git_capture(layout.checkout, ["rev-parse", "HEAD^{tree}"],
                       description="read manifest tree", home=layout.home)
    merge_base = None if run.pr is None else git_capture(
        layout.checkout, ["merge-base", run.validation_base, run.head_sha],
        description="read manifest ancestry", home=layout.home)
    subject = local_manifest_subject(run, tree, merge_base)
    subject_path = readers / "subject.json"
    subject_path.write_text(json.dumps(subject))
    saved_events = output / "act-execution.jsonl"
    saved_events.write_bytes(events.path.read_bytes() if events.path.exists() else b"")
    command = [sys.executable, "-I", "-X", "pycache_prefix=" + str(readers / "bytecode"),
               str(readers / "ci_local_manifest.py"), "--pins", str(pins), "--root", str(layout.checkout),
               "--subject", str(subject_path), "--events", str(saved_events), "--artifacts", str(artifacts),
               "--output", str(output / "ci-manifest.json")]
    if failed:
        command.append("--failed")
    collected = capture(command, cwd=layout.invocation, env=controlled_act_environment(layout),
                        description="collect actual local execution manifest")
    print("act-ci: " + collected)
    print("act-ci: durable execution evidence: " + str(output))


def execute_workflows(
    run: ValidatedRun,
    layout: RunLayout,
    plan: WorkflowPlan,
    boundary: DockerBoundary,
    *,
    context: CommandContext,
) -> int:
    """Run all selected workflows through one four-job scheduler and one cleanup boundary."""
    for workflow in plan.workflows:
        if plan.job_volume_scope[workflow] not in boundary.job_volume_prefixes:
            raise Refusal(f"Docker boundary does not lease the act job volumes of {workflow}")
    selection = workflow_selection(layout, plan.workflows)

    def integrity_check() -> None:
        """Re-verify both checkouts, isolation inputs and every copied workflow byte."""
        check_run_integrity(run, layout, plan)
        verify_workflow_selection(layout, plan.workflows, selection)

    inspect_docker_boundary(boundary, context=context)
    command = build_act_command(plan.prefix, plan.workflows[0], layout, allocate_tcp_port(), boundary,
                                event_name=run.event_name)
    command[command.index("--workflows") + 1] = str(selection)
    artifacts = layout.artifacts / "combined"
    artifacts.mkdir()
    command[command.index("--artifact-server-path") + 1] = str(artifacts)
    command.append("--json")
    command.append("--verbose")

    def print_receipt() -> None:
        """Print a branch run's receipt, once every pre-job check has passed."""
        if plan.branch_push is not None:
            print(plan.branch_push.receipt(plan.workflows), flush=True)

    if plan.dry_run:
        integrity_check()
        print_receipt()
        print(f"act-ci: combined {','.join(plan.workflows)}: {shlex.join(command)}")
        return RC_OK
    print(f"act-ci: running {','.join(plan.workflows)} together at {run.head_sha}", flush=True)
    events = ReplayEvents(layout.temporary / "act-execution.jsonl")

    def observed_process(argv: Sequence[str], **kwargs: object) -> subprocess.CompletedProcess[object]:
        """Observe the real scheduler stream inside the existing process-group boundary."""
        return run_act_process(argv, seams=ProcessSeams(observe=events.observe), **kwargs)

    def lease_gate() -> None:
        """Nothing may acquire any selected workflow's volumes between validation and spawn."""
        require_act_job_volumes_absent(boundary, context=context)
        print_receipt()  # the spawn boundary runs this gate after every other pre-spawn check

    with job_cpu_range_monitor(boundary, plan.cpu_ranges, context=context) as moved:
        try:
            result = execute_act_boundary(command, run=run, context=context, integrity_check=integrity_check,
                                          seams=SpawnSeams(pre_spawn=lease_gate, run_process=observed_process))
        except JobFailed as exc:
            print("act-ci: " + str(exc) + "; cancelling the complete replay", file=sys.stderr)
            result = RC_FAILED
    report_job_cpu_ranges("combined", moved)
    if moved.problems:
        result = RC_FAILED
    if plan.evidence_directory is not None:
        (plan.evidence_directory / "cpu-placements.json").write_text(json.dumps(
            {"ranges": list(plan.cpu_ranges), "placements": moved.placements,
             "problems": moved.problems, "peak_jobs": moved.most_at_once}, sort_keys=True) + "\n")
    observed_volumes: list[str] = []
    leftovers = cleanup_owned_containers(boundary, context=context, observed_volumes=observed_volumes)
    leftover_volumes = cleanup_act_job_volumes(boundary, observed_volumes, context=context)
    if moved.problems:
        raise Refusal("CPU placement audit failed: " + "; ".join(moved.problems))
    # Every job container is gone, so no later kill can belong to a job: read
    # the slot's accounting before the manifest, which cannot see it.
    memory = plan.slot_memory()
    if memory is not None and plan.evidence_directory is not None:
        (plan.evidence_directory / "slot-memory.json").write_text(
            json.dumps(memory.evidence(), sort_keys=True) + "\n")
    if plan.evidence_directory is not None:
        if plan.branch_push is not None:
            (plan.evidence_directory / BRANCH_PUSH_RECORD).write_bytes(
                plan.branch_push.record_bytes(plan.workflows))
        emit_local_manifest(run, layout, events, artifacts, plan.evidence_directory, result != 0)
    if memory is not None and memory.exhausted:
        print(f"act-ci: slot {memory.slot}: {memory.report()}; valid build: False", flush=True)
        raise Refusal(memory.refusal())
    if leftovers or leftover_volumes:
        raise Refusal(f"act left {leftovers} owned container(s) and {len(leftover_volumes)} job volume(s) "
                      "after the combined replay; the runner removed them and refuses the run")
    require_live_subject(run)
    integrity_check()
    if result != 0:
        print(f"act-ci: combined replay: FAILED ({result})", file=sys.stderr)
        return RC_FAILED
    for workflow in plan.workflows:
        print(f"act-ci: {workflow}: PASS at {run.head_sha}")
    return RC_OK


def run_validation(
    run: ValidatedRun,
    workflows: Sequence[str],
    candidate_worktree: pathlib.Path,
    *,
    launch: LaunchOptions,
) -> int:
    """Materialize, verify, and run every selected workflow for `run`; RC_OK, RC_FAILED, or a Refusal."""
    subject = run.subject
    act_binary, use_sudo, dry_run = launch.act_binary, launch.use_sudo, launch.dry_run
    slot = launch.slot
    with temporary_run_directory(use_sudo and not dry_run) as run_root:
        layout = make_layout(run_root, subject)
        branch_push = materialize_remote_head(run, layout)
        validate_checkout(
            subject, candidate_worktree, workflows, label="candidate worktree"
        )
        validate_checkout(subject, layout.checkout, workflows, label="materialized checkout")
        validate_workflow_sandbox(layout.checkout, workflows)
        job_volume_scope = workflow_job_volume_scope(layout.checkout, workflows)
        concurrency = replay_container_concurrency(layout.checkout, workflows)
        cpu_ranges = job_cpu_ranges(slot.number, concurrency)
        initialize_required_submodules(layout.checkout, layout.home)
        validate_checkout(subject, layout.checkout, workflows, label="materialized checkout")
        require_live_subject(run)

        event = build_event(run, branch_push)
        layout.event_path.write_text(
            json.dumps(event, indent=2) + "\n", encoding="utf-8"
        )
        env = controlled_act_environment(layout, slot.number)
        context = CommandContext(use_sudo=use_sudo, cwd=layout.invocation, env=env)
        validate_isolation_layout(layout)
        with replay_slot(slot, context=context, scratch=layout.temporary) as slot_memory:
            prefix = (
                act_prefix(act_binary, use_sudo, env)
                if dry_run
                else require_runtime(act_binary, use_sudo, layout, env)
            )
            planned_boundary = new_docker_boundary(
                job_volume_scope.values(), slot=slot.number
            )
            pr = run.pr
            if pr is not None:
                print(f"act-ci: PR #{pr.number} {event['action']} exact head {pr.head_sha}")
                print(
                    f"act-ci: base {run.validation_base} (live {pr.base_ref} tip; "
                    f"recorded base oid {pr.base_sha}), draft={str(pr.draft).lower()}"
                )
            else:
                print(f"act-ci: branch {run.base_ref} push of {run.head_sha} "
                      f"(before {event['before']}; live tip {run.validation_base}); "
                      "receipt follows the last pre-job check")
            print("act-ci: credentials=none docker-socket=none caches=ephemeral")
            print(describe_job_cpu_ranges(slot.number, concurrency, cpu_ranges))
            materialize_workflow_actions(layout, workflows, dry_run=dry_run)
            plan = WorkflowPlan(
                workflows=workflows,
                candidate_worktree=candidate_worktree,
                job_volume_scope=job_volume_scope,
                prefix=prefix,
                dry_run=dry_run,
                cpu_ranges=cpu_ranges,
                evidence_directory=launch.evidence_directory,
                slot_memory=slot_memory,
                branch_push=branch_push,
            )
            with temporary_docker_boundary(
                planned_boundary,
                context=context,
            ) as boundary:
                return execute_workflows(run, layout, plan, boundary, context=context)


def expect_refusal(label: str, action: Callable[[], object]) -> bool:
    """Print one arm line and return whether `action` raised Refusal."""
    try:
        action()
    except Refusal:
        print(f"  ok   {label}")
        return True
    print(f"  FAIL {label}")
    return False


class SelftestTally:
    """The running failure count behind the self-test's `check` and `refused` arms."""

    def __init__(self) -> None:
        self.failures = 0

    def check(self, label: str, condition: bool) -> None:
        """Print ok/FAIL for `label` and count a failure when `condition` is false."""
        print(f"  {'ok  ' if condition else 'FAIL'} {label}")
        self.failures += 0 if condition else 1

    def refused(self, label: str, action: Callable[[], object]) -> None:
        """Count a failure unless `action` raises Refusal."""
        self.failures += 0 if expect_refusal(label, action) else 1


@dataclass(frozen=True)
class SelftestFixture:
    """The synthetic pull request the offline arms share, and the SHAs it is built from."""

    base: str
    head: str
    repository: str
    raw: dict[str, object]
    pr: PullRequest
    live_tip: str


@dataclass(frozen=True)
class DockerFixture:
    """One self-test boundary with the fake daemon's fixed replies: metadata and not-found errors."""

    boundary: DockerBoundary
    layout: RunLayout
    context: CommandContext
    port: int
    volume_metadata: str
    missing_volume: str
    foreign_volume_metadata: str
    network_metadata: str
    missing_network: str
    missing_network_name: str
    seed_container_name: str
    seed_container_metadata: str
    missing_seed_container: str


@dataclass(frozen=True)
class GitFixture:
    """A scratch repository with one committed workflow at two commits, and how to drive it."""

    repo: pathlib.Path
    test_git: Callable[..., str]
    workflow_path: pathlib.Path
    workflow_text: str
    first_commit: str
    test_head: str
    test_pr: PullRequest


def selftest_fixture() -> SelftestFixture:
    """The validated fixture PR #268 and its SHAs."""
    base = "1" * 40
    head = "2" * 40
    repository = "kebag-logic/milan-fpga"
    raw = {
        "number": 268,
        "state": "OPEN",
        "isDraft": False,
        "baseRefName": "dev",
        "baseRefOid": base,
        "headRefName": "268-act-first-validation",
        "headRefOid": head,
        "headRepository": {"nameWithOwner": repository},
        "headRepositoryOwner": {"login": "kebag-logic"},
        "isCrossRepository": False,
        "url": f"https://github.com/{repository}/pull/268",
    }
    pr = PullRequest.from_json(raw)
    validate_pull_request(pr, repository)
    return SelftestFixture(
        base=base,
        head=head,
        repository=repository,
        raw=raw,
        pr=pr,
        live_tip="3" * 40,
    )


def selftest_event_payload(
    tally: SelftestTally,
    fixture: SelftestFixture,
    fixture_run: ValidatedRun,
    draft_run: ValidatedRun,
) -> None:
    """Arms: the event payload for a ready and a draft PR."""
    check = tally.check
    base = fixture.base
    head = fixture.head
    event = build_event(fixture_run)
    event_pr = event["pull_request"]
    assert isinstance(event_pr, dict)
    check(
        "ready event is selected for a non-draft PR",
        event["action"] == "ready_for_review" and event_pr["draft"] is False,
    )
    check(
        "event pins the exact head and base",
        event_pr["head"]["sha"] == head and event_pr["base"]["sha"] == base,
    )
    check(
        "event names the repository default branch without private markers",
        event["repository"]["default_branch"] == DEFAULT_BASE
        and "milan_act_ci" not in event,
    )

    draft_event = build_event(draft_run)
    check(
        "draft event uses synchronize and preserves draft=true",
        draft_event["action"] == "synchronize"
        and draft_event["pull_request"]["draft"] is True,
    )


def selftest_base_resolution(tally: SelftestTally, fixture: SelftestFixture) -> ValidatedRun:
    """Arms: resolving the live base tip against a stale and a matching recorded oid; the resolved run."""
    check = tally.check
    refused = tally.refused
    repository = fixture.repository
    pr = fixture.pr
    live_tip = fixture.live_tip
    noted: list[str] = []
    resolved = resolve_validation_base(
        pr, repository, query_tip=lambda _repo, _ref: live_tip, emit=noted.append
    )
    check(
        "a stale recorded base oid resolves to the live dev tip and proceeds",
        resolved.validation_base == live_tip
        and resolved.validation_base != pr.base_sha,
    )
    check(
        "the stale-base note prints the recorded and live base SHAs",
        len(noted) == 1
        and pr.base_sha in noted[0]
        and live_tip in noted[0]
        and "recorded base oid" in noted[0]
        and "stale" in noted[0],
    )
    matched: list[str] = []
    check(
        "a recorded base oid matching the live tip resolves unchanged",
        resolve_validation_base(
            pr,
            repository,
            query_tip=lambda _repo, _ref: pr.base_sha,
            emit=matched.append,
        ).validation_base
        == pr.base_sha
        and len(matched) == 1
        and "matches the recorded base oid" in matched[0],
    )
    refused(
        "an invalid live-tip lookup result is refused",
        lambda: resolve_validation_base(
            pr, repository, query_tip=lambda _repo, _ref: "not-a-sha"
        ),
    )
    return resolved


def selftest_fetch_window(
    tally: SelftestTally,
    fixture: SelftestFixture,
    resolved: ValidatedRun,
) -> None:
    """Arms: the fetch-time ref equality and the recorded oid in the event payload."""
    check = tally.check
    head = fixture.head
    pr = fixture.pr
    live_tip = fixture.live_tip
    def fetch_window_message(fetched_base: str, fetched_head: str) -> str | None:
        """The refusal text for the fetched pair, or None when it is accepted."""
        try:
            require_exact_fetched_refs(resolved, fetched_base, fetched_head)
        except Refusal as exc:
            return str(exc)
        return None

    check(
        "a stale recorded base with a moved dev passes the fetch equality "
        "check against the resolved live tip",
        fetch_window_message(live_tip, head) is None,
    )
    moved_head = "4" * 40
    head_message = fetch_window_message(live_tip, moved_head)
    check(
        "a head moved between metadata lookup and fetch is refused naming "
        "the head",
        head_message is not None
        and "head" in head_message
        and head in head_message
        and moved_head in head_message,
    )
    window_tip = "5" * 40
    base_message = fetch_window_message(window_tip, head)
    check(
        "dev moving between the invocation-time resolve and the fetch is "
        "refused naming both base SHAs",
        base_message is not None
        and resolved.validation_base in base_message
        and window_tip in base_message
        and "resolve" in base_message,
    )
    stale_event = build_event(resolved)
    stale_event_pr = stale_event["pull_request"]
    assert isinstance(stale_event_pr, dict)
    check(
        "the event retains the recorded base oid as metadata",
        stale_event_pr["base"]["sha"] == pr.base_sha,
    )
    check(
        "the recorded payload oid is not the fetched live scope base",
        stale_event_pr["base"]["sha"] != resolved.validation_base,
    )


def scope_fixture_environment(root: pathlib.Path) -> dict[str, str]:
    """Isolate fixture Git and shell children from every caller Git setting."""
    home = root / ".scope-home"
    home.mkdir(exist_ok=True)
    env = {key: value for key, value in os.environ.items()
           if not key.startswith("GIT_") and key not in ("HOME", "XDG_CONFIG_HOME")}
    env.update(HOME=str(home), XDG_CONFIG_HOME=str(home),
               GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull,
               GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0",
               GIT_AUTHOR_NAME="Scope fixture", GIT_AUTHOR_EMAIL="scope@example.invalid",
               GIT_COMMITTER_NAME="Scope fixture", GIT_COMMITTER_EMAIL="scope@example.invalid",
               GIT_AUTHOR_DATE="2001-01-01T00:00:00+0000",
               GIT_COMMITTER_DATE="2001-01-01T00:00:00+0000",
               GIT_CONFIG_COUNT="4", GIT_CONFIG_KEY_0="commit.gpgsign",
               GIT_CONFIG_VALUE_0="false", GIT_CONFIG_KEY_1="core.hooksPath",
               GIT_CONFIG_VALUE_1=os.devnull, GIT_CONFIG_KEY_2="maintenance.auto",
               GIT_CONFIG_VALUE_2="false", GIT_CONFIG_KEY_3="gc.auto",
               GIT_CONFIG_VALUE_3="0")
    return env


def scope_fixture_git(root: pathlib.Path, *args: str) -> str:
    """Run Git only in the disposable fixture, with no external hooks."""
    return subprocess.check_output(
        ["git", "-c", "core.hooksPath=/dev/null", "-c", "user.name=Scope fixture",
         "-c", "user.email=scope@example.invalid", "-C", str(root), *args],
        text=True, stderr=subprocess.STDOUT, env=scope_fixture_environment(root),
    ).strip()


def scope_fixture_commit_file(root: pathlib.Path, parent: str, path: str, text: str) -> str:
    """Commit one independent change from parent."""
    scope_fixture_git(root, "checkout", "--quiet", "--detach", parent)
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    scope_fixture_git(root, "add", path)
    scope_fixture_git(root, "commit", "--quiet", "-m", "Scope control")
    return scope_fixture_git(root, "rev-parse", "HEAD")


@dataclass(frozen=True)
class ScopeEventCase:
    """A PR history with independent changed-path and relevance oracles."""

    label: str
    recorded: str
    live: str
    head: str
    paths: list[str]
    rtl: str


def scope_fixture_history(root: pathlib.Path, shipping: pathlib.Path) -> list[ScopeEventCase]:
    """Forked PRs and lanes that merge newer dev, restore RTL, then edit docs."""
    scope_fixture_git(root, "init", "--quiet")
    (root / "scripts").mkdir()
    classifier, _info = read_regular_file_bounded(
        shipping, "scripts/ci_scope.py", maximum=MAX_CHECKED_FILE_BYTES,
        description="scope fixture classifier",
    )
    (root / "scripts/ci_scope.py").write_bytes(classifier)
    (root / "hdl").mkdir()
    (root / "hdl/x.sv").write_text("// original RTL\n", encoding="utf-8")
    (root / "docs").mkdir()
    page = "".join(f"line {number}\n" for number in range(40))
    (root / "docs/page.md").write_text(page, encoding="utf-8")
    # A documentation-shaped gitlink exposes removal of the explicit pointer rule.
    (root / ".gitmodules").write_text(
        '[submodule "pointer"]\n\tpath = docs/pointer.md\n'
        '\turl = https://example.invalid/pointer.git\n', encoding="utf-8")
    scope_fixture_git(root, "add", ".")
    scope_fixture_git(root, "commit", "--quiet", "-m", "Initial scope fixture")
    pointer = scope_fixture_git(root, "rev-parse", "HEAD")
    scope_fixture_git(root, "update-index", "--add", "--cacheinfo", f"160000,{pointer},docs/pointer.md")
    scope_fixture_git(root, "commit", "--quiet", "-m", "Pointer baseline")
    common = scope_fixture_git(root, "rev-parse", "HEAD")
    recorded = scope_fixture_commit_file(root, common, "scripts/base.py", "base = 1\n")
    live = scope_fixture_commit_file(root, recorded, "hdl/base.sv", "// base change\n")
    docs = scope_fixture_commit_file(root, common, "docs/note.md", "PR documentation\n")
    b16 = scope_fixture_commit_file(root, docs, "docs/findings/README.md", "Finding index\n")
    rtl = scope_fixture_commit_file(root, common, "hdl/pr.sv", "// PR change\n")
    scope_fixture_git(root, "checkout", "--quiet", "--detach", common)
    scope_fixture_git(root, "update-index", "--cacheinfo", f"160000,{recorded},docs/pointer.md")
    scope_fixture_git(root, "commit", "--quiet", "-m", "Pointer control")
    moved = scope_fixture_git(root, "rev-parse", "HEAD")
    newer = scope_fixture_commit_file(root, common, "hdl/x.sv", "// newer dev RTL\n")
    scope_fixture_git(root, "checkout", "--quiet", "--detach", docs)
    scope_fixture_git(root, "merge", "--quiet", "--no-ff", "--no-edit", newer)
    restored = scope_fixture_commit_file(root, scope_fixture_git(root, "rev-parse", "HEAD"),
                           "hdl/x.sv", "// original RTL\n")
    restored = scope_fixture_commit_file(root, restored, "docs/note.md", "Final PR documentation\n")
    later = scope_fixture_commit_file(root, newer, "hdl/later.sv", "// unrelated dev RTL\n")
    shared_head = scope_fixture_commit_file(root, docs, "hdl/shared.sv", "// shared change\n")
    shared_live = scope_fixture_commit_file(root, live, "hdl/shared.sv", "// shared change\n")
    scope_fixture_git(root, "checkout", "--quiet", "--detach", live)
    (root / "docs/reference").mkdir(exist_ok=True)
    scope_fixture_git(root, "mv", "docs/page.md", "docs/reference/REGISTER_MAP.md")
    scope_fixture_git(root, "commit", "--quiet", "-m", "Base renames gate-read page")
    renamed = scope_fixture_git(root, "rev-parse", "HEAD")
    edited = scope_fixture_commit_file(root, common, "docs/page.md", page.replace("line 20", "line twenty"))
    return [
        ScopeEventCase("stale-base docs", recorded, live, docs, ["docs/note.md"], "false"),
        ScopeEventCase("B16 shape", recorded, live, b16,
                  ["docs/findings/README.md", "docs/note.md"], "false"),
        ScopeEventCase("stale-base RTL", recorded, live, rtl, ["hdl/pr.sv"], "true"),
        ScopeEventCase("submodule pointer", recorded, live, moved, ["docs/pointer.md"], "true"),
        ScopeEventCase("empty delta", recorded, live, common, [], "true"),
        ScopeEventCase("REV", common, newer, restored, ["docs/note.md", "hdl/x.sv"], "true"),
        ScopeEventCase("REV+E", common, later, restored, ["docs/note.md", "hdl/x.sv"], "true"),
        ScopeEventCase("identical-on-dev", recorded, shared_live, shared_head, ["docs/note.md"], "false"),
        ScopeEventCase("base-side rename", recorded, renamed, edited,
                  ["docs/reference/REGISTER_MAP.md"], "true"),
    ]



def scope_fixture_merge_checkout(root: pathlib.Path, case: ScopeEventCase) -> str:
    """Build a synthetic merge with the live base as first parent, even for no delta."""
    scope_fixture_git(root, "checkout", "--quiet", "--detach", case.live)
    scope_fixture_git(root, "merge", "--quiet", "--no-ff", "--no-edit", case.head)
    merge = scope_fixture_git(root, "rev-parse", "HEAD")
    if merge == case.live:
        merge = scope_fixture_git(root, "commit-tree", f"{merge}^{{tree}}", "-p", case.live,
                    "-p", case.head, "-m", "Empty PR merge")
        scope_fixture_git(root, "checkout", "--quiet", "--detach", merge)
    return merge


def scope_fixture_scope_script(shipping: pathlib.Path, workflow: str, job: str, step_id: str) -> str:
    """Read the actual workflow body, omitting only its recursive selftest call."""
    # Scope runs before dependency installation; the fixture needs only the
    # literal block shape independently pinned by ci_events.py.
    raw, _info = read_regular_file_bounded(
        shipping, ".github/workflows/" + workflow, maximum=MAX_WORKFLOW_BYTES,
        description="scope fixture workflow",
    )
    text = raw.decode("utf-8")
    owners = [job]
    if workflow == "elaborate.yml" and job == "elaborate":
        # Two builder legs and three LiteX simulation legs (#737), each its own scope owner.
        owners = re.findall(r"^  (elaborate-gates-[0-9]+):$", text, re.MULTILINE)
        assert len(owners) == 5 and len(set(owners)) == 5, "missing elaboration scope owner"
    scripts = []
    for owner in owners:
        _, found, tail = text.partition(f"  {owner}:\n")
        assert found, f"missing scope job: {workflow}/{owner}"
        tail = re.split(r"^  [A-Za-z0-9_-]+:\s*$", tail, maxsplit=1, flags=re.MULTILINE)[0]
        _, found, tail = tail.partition(f"        id: {step_id}\n")
        assert found, f"missing scope step: {workflow}/{owner}"
        _, found, tail = tail.partition("        run: |\n")
        assert found, f"missing scope script: {workflow}/{owner}"
        lines = []
        for line in tail.splitlines():
            if line.strip() and not line.startswith("          "):
                break
            lines.append(line)
        scripts.append(textwrap.dedent("\n".join(lines)))
    assert len(set(scripts)) == 1, "scope owners execute different commands"
    script = scripts[0]
    proof = "python3 scripts/ci_scope.py --selftest"
    assert script.count(proof) == 1, "scope selftest wiring changed"
    return script.replace(proof, ":")


def scope_fixture_execute(root: pathlib.Path, script: str, recorded: str, head: str,
            checked_out: str, *, inputs: dict[str, str] | None = None) -> tuple[list[str], str]:
    """Execute one shipping scope body and read both its paths and output."""
    with tempfile.TemporaryDirectory(prefix="scope-output-") as raw:
        work = pathlib.Path(raw)
        output = work / "output"
        env = dict(scope_fixture_environment(root), ACT="false", EVENT_NAME="pull_request",
                   PR_BASE_SHA=recorded, PR_BASE_REF="dev",
                   PR_HEAD_SHA=head, GITHUB_SHA=checked_out, PR_DRAFT="false",
                   PUSH_BEFORE_SHA=recorded, GITHUB_OUTPUT=str(output), RUNNER_TEMP=raw)
        env.update(inputs or {})
        # Use the interpreter running the gate for the workflow's python3.
        (work / "python3").symlink_to(sys.executable)
        env["PATH"] = raw + os.pathsep + env["PATH"]
        subprocess.run(["bash", "-euo", "pipefail", "-c", script], cwd=root,
                       env=env, check=True, capture_output=True, text=True)
        changed = next(work.glob("changed*"))
        verdicts = dict(line.split("=", 1) for line in output.read_text().splitlines())
        return changed.read_text().splitlines(), verdicts["rtl"]



def scope_fixture_environment_control(shipping: pathlib.Path, poison: str) -> bool:
    """Exercise real history and shell Git with hostile caller settings."""
    with tempfile.TemporaryDirectory(prefix="scope-environment-") as raw:
        work = pathlib.Path(raw)
        victim = work / "victim"
        victim.mkdir()
        scope_fixture_git(victim, "init", "--quiet")
        scope_fixture_git(victim, "commit", "--quiet", "--allow-empty", "-m", "Victim")
        before = {str(path.relative_to(victim)): path.read_bytes()
                  for path in (victim / ".git").rglob("*") if path.is_file()}
        caller_home = work / "caller"
        caller_home.mkdir()
        config = caller_home / ".gitconfig"
        config.write_text("[commit]\n\tgpgsign = true\n", encoding="utf-8")
        inherited = {"HOME": str(caller_home), "GIT_CONFIG_GLOBAL": str(config),
                     "GIT_CONFIG_SYSTEM": str(config), "GIT_AUTHOR_NAME": "Wrong author",
                     "GIT_COMMITTER_DATE": "2002-02-02T00:00:00+0000"}
        if poison == "gitdir":
            inherited.update(GIT_DIR=str(victim / ".git"), GIT_WORK_TREE=str(victim),
                             GIT_INDEX_FILE=str(victim / ".git/index"))
        root = work / "fixture"
        root.mkdir()
        with mock.patch.dict(os.environ, inherited):
            case = scope_fixture_history(root, shipping)[0]
            merge = scope_fixture_merge_checkout(root, case)
            script = scope_fixture_scope_script(shipping, "rtl-fast.yml", "changes", "scope")
            result = scope_fixture_execute(root, script, case.recorded, case.head, merge)
            identity = scope_fixture_git(root, "show", "-s", "--format=%an|%cn|%at|%ct", merge)
        after = {str(path.relative_to(victim)): path.read_bytes()
                 for path in (victim / ".git").rglob("*") if path.is_file()}
        return (result == (case.paths, case.rtl) and before == after
                and identity == "Scope fixture|Scope fixture|978307200|978307200")



def selftest_scope_event(
    tally: SelftestTally, fixture: SelftestFixture, shipping_root: pathlib.Path
) -> None:
    """Execute hosted and live-base replay scope from the production event builder."""

    for poison in ("signing", "gitdir"):
        tally.check(f"scope fixture isolates ambient {poison}",
                    scope_fixture_environment_control(shipping_root, poison))
    with tempfile.TemporaryDirectory(prefix="act-ci-scope-selftest-") as raw:
        repo = pathlib.Path(raw)
        for case in scope_fixture_history(repo, shipping_root):
            pr = replace(fixture.pr, base_sha=case.recorded, head_sha=case.head)
            resolved = resolve_validation_base(
                pr, fixture.repository, query_tip=lambda _repo, _ref: case.live,
                emit=lambda _note: None,
            )
            event = build_event(resolved)
            payload = event["pull_request"]
            assert isinstance(payload, dict)
            for workflow, job, step in (
                    ("rtl.yml", "full-ci-gate", "gate"),
                    ("rtl-fast.yml", "changes", "scope"),
                    ("elaborate.yml", "elaborate", "scope")):
                script = scope_fixture_scope_script(shipping_root, workflow, job, step)
                merge = scope_fixture_merge_checkout(repo, case)
                hosted = scope_fixture_execute(repo, script, case.recorded, case.head, merge)
                scope_fixture_git(repo, "checkout", "--quiet", "--detach", case.head)
                scope_fixture_git(repo, "update-ref", f"refs/remotes/origin/{payload['base']['ref']}",
                                  resolved.validation_base)
                replay = scope_fixture_execute(repo, script, payload["base"]["sha"],
                                 payload["head"]["sha"], case.head,
                                 inputs={"ACT": "true", "PR_BASE_REF": payload["base"]["ref"]})
                tally.check(
                    f"scope event {case.label} {workflow}: hosted = replay = {case.paths}",
                    hosted == replay == (case.paths, case.rtl),
                )


def scope_history_wired(source: str) -> bool:
    """Require the classifier selftest to call history and accumulate its failures."""
    expected = ast.dump(ast.parse("failures += history_selftest(ROOT)").body[0])
    functions = [node for node in ast.parse(source).body
                 if isinstance(node, ast.FunctionDef) and node.name == "selftest"]
    return (len(functions) == 1
            and sum(ast.dump(node) == expected for node in functions[0].body) == 1)


def selftest_scope_history_wiring(tally: SelftestTally, shipping_root: pathlib.Path) -> None:
    """Independently pin the executed history population and kill disconnections."""
    raw, _info = read_regular_file_bounded(
        shipping_root, "scripts/ci_scope.py", maximum=MAX_CHECKED_FILE_BYTES,
        description="scope history wiring",
    )
    source = raw.decode("utf-8")
    call = "failures += history_selftest(ROOT)"
    tally.check("classifier selftest accumulates the history result", scope_history_wired(source))
    for label, replacement in (("removed", "pass"), ("discarded", "history_selftest(ROOT)"),
                               ("zeroed", "failures += 0 * history_selftest(ROOT)")):
        tally.check(f"classifier history wiring rejects {label} result",
                    not scope_history_wired(source.replace(call, replacement)))


def selftest_flat_install(tally: SelftestTally, shipping_root: pathlib.Path) -> None:
    """Run the complete selftest from one non-writable file under isolated Python."""
    # The isolated child executes every other arm; only this launcher is skipped.
    if sys.flags.isolated:
        return
    with tempfile.TemporaryDirectory(prefix="act-ci-flat-selftest-") as raw:
        installed = pathlib.Path(raw) / "act_ci.py"
        source = pathlib.Path(__file__).read_text(encoding="utf-8")
        anchor = '    """Independently pin the executed history population and kill disconnections."""\n'
        assert source.count(anchor) == 1
        for sibling_import in (False, True):
            if installed.exists():
                installed.chmod(0o755)
            planted = source.replace(anchor, anchor + "    import ci_scope_history\n")
            installed.write_text(planted if sibling_import else source, encoding="utf-8")
            installed.chmod(0o555)
            result = subprocess.run(
                [sys.executable, "-I", str(installed), "--selftest", "--worktree", str(shipping_root)],
                cwd=raw, capture_output=True, text=True, check=False,
            )
            if sibling_import:
                tally.check("flat isolated selftest rejects a sibling import outside scope events",
                            result.returncode != 0
                            and "No module named 'ci_scope_history'" in result.stderr)
            else:
                tally.check("flat isolated full selftest uses the explicit shipping worktree",
                            result.returncode == 0 and "selftest: PASS" in result.stdout)
                tally.check("the flat 0555 install replays a reviewed branch commit through main, its "
                            "workflow pins in its own bytes",
                            "  ok   a branch dry run through main succeeds\n" in result.stdout
                            and "  ok   main refuses the unreviewed-workflow commit" in result.stdout)
                if result.returncode:
                    print(result.stdout + result.stderr)


#: The tree and push base materialize_for_transcript reports for a branch run.
TRANSCRIPT_TREE = "5" * 40
TRANSCRIPT_BEFORE = "6" * 40


def materialize_for_transcript(
    run: ValidatedRun, layout: RunLayout
) -> BranchPush | None:
    """A materialization stand-in that writes only the workflow headers the lease reads.

    A branch run gets a verified push of its commit with a fixed tree and
    push base (TRANSCRIPT_TREE, TRANSCRIPT_BEFORE).
    """
    # The real job-volume lease reads the declared workflow name from
    # this checkout, so materialize the selected workflow's header.
    for alias in ("docs", "elaborate"):
        transcript_workflow = layout.checkout / WORKFLOWS[alias]
        transcript_workflow.parent.mkdir(parents=True, exist_ok=True)
        transcript_workflow.write_text(
            f"name: {alias}\non: pull_request\njobs:\n  check:\n"
            "    runs-on: ubuntu-24.04\n    steps:\n      - run: true\n",
            encoding="utf-8",
        )
    if run.branch is None:
        return None
    return BranchPush(run.repository, f"refs/heads/{run.branch.ref}", run.head_sha, TRANSCRIPT_TREE,
                      run.validation_base, TRANSCRIPT_BEFORE, run.branch.drill)


def selftest_validation_transcript(
    tally: SelftestTally,
    fixture: SelftestFixture,
    resolved: ValidatedRun,
    shipping_root: pathlib.Path,
) -> None:
    """Arm: the ordinary validation path prints the resolved base and enters its Docker boundary."""
    check = tally.check
    pr = fixture.pr
    #: The ordinary PR path used to reach its status transcript with an
    #: unbound ``validation_base`` name while all construction-only arms
    #: stayed green (#340). Drive run_validation through that transcript and
    #: into the Docker-boundary context without touching Git, Docker, or act.
    dry_boundaries: list[DockerBoundary] = []


    @contextlib.contextmanager
    def dry_boundary(
        planned: DockerBoundary, **_kwargs: object
    ) -> Iterator[DockerBoundary]:
        """A boundary stand-in that records the fully populated boundary it yields."""
        active = replace(
            planned,
            network_id="a" * 64,
            gateway="172.18.0.1",
            toolcache_owned=True,
            toolcache_seeded=True,
        )
        dry_boundaries.append(active)
        yield active

    transcript = io.StringIO()
    transcript_error: Exception | None = None
    transcript_rc: int | None = None
    with mock.patch.multiple(
        sys.modules[__name__],
        materialize_remote_head=materialize_for_transcript,
        validate_checkout=lambda *_args, **_kwargs: None,
        validate_workflow_sandbox=lambda *_args, **_kwargs: None,
        initialize_required_submodules=lambda *_args, **_kwargs: None,
        require_live_pull_request=lambda *_args, **_kwargs: None,
        inspect_docker_boundary=lambda *_args, **_kwargs: None,
        temporary_docker_boundary=dry_boundary,
        allocate_tcp_port=lambda: 43210,
    ), mock.patch.object(os, "cpu_count", return_value=512):
        try:
            with contextlib.redirect_stdout(transcript):
                transcript_rc = run_validation(
                    resolved,
                    ("docs",),
                    shipping_root,
                    launch=LaunchOptions("/trusted/act", use_sudo=False, dry_run=True),
                )
        except Exception as exc:  # the result is graded below
            transcript_error = exc
    expected_base_line = (
        f"act-ci: base {resolved.validation_base} (live {pr.base_ref} tip; "
        f"recorded base oid {pr.base_sha}), draft=false"
    )
    check(
        "the normal validation path prints the resolved base and enters its "
        "Docker boundary",
        transcript_error is None
        and transcript_rc == RC_OK
        and expected_base_line in transcript.getvalue().splitlines()
        and len(dry_boundaries) == 1
        and "act-ci: combined docs:" in transcript.getvalue(),
    )
    check(
        "the normal validation path leases the selected workflow's act job volumes",
        len(dry_boundaries) == 1
        and dry_boundaries[0].job_volume_prefixes == ("act-docs-",),
    )
    check(
        "dry-run prints the job bound and the bounded container options as "
        "one quoted argv word",
        f" --concurrent-jobs {JOB_GEOMETRY.get().jobs} "
        in transcript.getvalue()
        and " --container-options "
        f"'--label={DOCKER_OWNER_LABEL}="
        in transcript.getvalue()
        and f" --memory={JOB_GEOMETRY.get().container_memory}"
        f" --memory-swap={JOB_GEOMETRY.get().container_memory}'" in transcript.getvalue(),
    )
    combined = [shlex.split(line.split(": ", 2)[2]) for line in transcript.getvalue().splitlines()
                if line.startswith("act-ci: combined ")]
    check(
        "the PR dry run's act argv is word for word the argv it had before branch runs existed",
        len(combined) == 1 and normalized_act_argv(combined[0], pr.head_sha) == list(PR_DRY_RUN_ARGV),
    )


def write_runs_on_workflow(root: pathlib.Path, runs_on: str) -> None:
    """Write the docs workflow under `root` with one job whose ``runs-on`` is the YAML text `runs_on`."""
    path = root / WORKFLOWS["docs"]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"name: docs\non: pull_request\njobs:\n  check:\n    runs-on: {runs_on}\n"
        "    steps:\n      - run: true\n",
        encoding="utf-8",
    )


def runs_on_refusal(root: pathlib.Path, runs_on: str) -> str:
    """The sandbox's Refusal for a docs job on `runs_on` under `root`, or an empty string when it is accepted."""
    write_runs_on_workflow(root, runs_on)
    return refusal_text(lambda: validate_workflow_sandbox(root, ("docs",)))


def act_platforms(command: Sequence[str]) -> list[str]:
    """The ``label=image`` word after each ``--platform`` in an act command line, in order."""
    return [command[index + 1] for index, word in enumerate(command[:-1]) if word == "--platform"]


def selftest_runner_labels(tally: SelftestTally) -> None:
    """Arms: the sandbox accepts exactly the literal ubuntu-24.04, refusing others by name (#784)."""
    check = tally.check
    with tempfile.TemporaryDirectory(prefix="act-ci-runs-on-") as raw:
        root = pathlib.Path(raw)
        check("a job on ubuntu-24.04 is accepted by the sandbox", runs_on_refusal(root, "ubuntu-24.04") == "")
        for label in ("ubuntu-latest", "ubuntu-26.04", "ubuntu-22.04"):
            check(
                f"a job on {label} is refused before act, and the refusal names {label}",
                f"runs on '{label}'" in runs_on_refusal(root, label),
            )
        for description, runs_on in (
            ("an upper-case spelling", "Ubuntu-24.04"),
            ("the arm image", "ubuntu-24.04-arm"),
            ("a one-label list", "[ubuntu-24.04]"),
        ):
            check(
                f"{description} of an accepted label is refused: only the exact literal is replayed",
                runs_on_refusal(root, runs_on) != "",
            )


def selftest_runner_platforms(tally: SelftestTally, docker: DockerFixture) -> None:
    """Arms: act's platform list maps every runs-on label the sandbox accepts, and no other, to RUNNER_IMAGE (#784)."""
    check = tally.check
    platforms = act_platforms(build_act_command(["act"], "docs", docker.layout, docker.port, docker.boundary))
    #: act skips a job whose label it cannot map as an unsupported platform
    #: and still exits 0, so an accepted label missing here is a green replay
    #: of a job that never ran.
    check(
        "act's platform list maps ubuntu-24.04 to the runner image, once, and no other label",
        platforms == [f"ubuntu-24.04={RUNNER_IMAGE}"],
    )
    probes = ("ubuntu-latest", "ubuntu-24.04", "ubuntu-26.04", "ubuntu-22.04", "ubuntu-20.04", "self-hosted")
    with tempfile.TemporaryDirectory(prefix="act-ci-runs-on-") as raw:
        accepted = {label for label in probes if runs_on_refusal(pathlib.Path(raw), label) == ""}
    check(
        "every runs-on label the sandbox accepts has a platform entry, and nothing else does",
        accepted == {platform.split("=", 1)[0] for platform in platforms}
        and all(platform.endswith(f"={RUNNER_IMAGE}") for platform in platforms),
    )


def dry_run_replay(
    resolved: ValidatedRun, shipping_root: pathlib.Path, runs_on: str
) -> tuple[int | None, str, str, int]:
    """Dry-run a docs workflow with one job on `runs_on` through run_validation and the real sandbox.

    Git, GitHub, Docker and act are faked as in selftest_validation_transcript;
    validate_workflow_sandbox is not. Returns act-ci's exit status (None on a
    Refusal), the Refusal's text, the printed transcript and how many Docker
    boundaries were entered.
    """
    boundaries: list[DockerBoundary] = []

    @contextlib.contextmanager
    def dry_boundary(planned: DockerBoundary, **_kwargs: object) -> Iterator[DockerBoundary]:
        """A boundary stand-in that records the populated boundary it yields."""
        active = replace(planned, network_id="a" * 64, gateway="172.18.0.1",
                         toolcache_owned=True, toolcache_seeded=True)
        boundaries.append(active)
        yield active

    def materialize(_run: ValidatedRun, layout: RunLayout) -> None:
        """A materialization stand-in that writes only the docs workflow."""
        write_runs_on_workflow(layout.checkout, runs_on)

    transcript = io.StringIO()
    rc: int | None = None
    message = ""
    with mock.patch.multiple(
        sys.modules[__name__],
        materialize_remote_head=materialize,
        validate_checkout=lambda *_args, **_kwargs: None,
        initialize_required_submodules=lambda *_args, **_kwargs: None,
        require_live_pull_request=lambda *_args, **_kwargs: None,
        inspect_docker_boundary=lambda *_args, **_kwargs: None,
        temporary_docker_boundary=dry_boundary,
        allocate_tcp_port=lambda: 43210,
    ), mock.patch.object(os, "cpu_count", return_value=512):
        try:
            with contextlib.redirect_stdout(transcript):
                rc = run_validation(resolved, ("docs",), shipping_root,
                                    launch=LaunchOptions("/trusted/act", use_sudo=False, dry_run=True))
        except Refusal as exc:
            message = str(exc)
    return rc, message, transcript.getvalue(), len(boundaries)


def selftest_runner_label_replay(
    tally: SelftestTally, resolved: ValidatedRun, shipping_root: pathlib.Path
) -> None:
    """Arms: a ubuntu-24.04 job replays to an act command that maps it; other labels are refused first (#784)."""
    check = tally.check
    memory = JOB_GEOMETRY.get().container_memory
    rc, message, transcript, entered = dry_run_replay(resolved, shipping_root, "ubuntu-24.04")
    check(
        "a job on ubuntu-24.04 passes the sandbox and dry-run replays to an act command "
        "that maps ubuntu-24.04 to the runner image",
        rc == RC_OK and message == "" and entered == 1
        and f" --platform ubuntu-24.04={RUNNER_IMAGE} " in transcript,
    )
    check(
        f"a ubuntu-24.04 replay holds its job containers to the {memory} memory and swap bound",
        f" --memory={memory} --memory-swap={memory}'" in transcript,
    )
    for label in ("ubuntu-latest", "ubuntu-26.04"):
        rc, message, transcript, entered = dry_run_replay(resolved, shipping_root, label)
        check(
            f"a job on {label} is refused naming {label}, before any Docker boundary "
            "or act command",
            rc is None and f"runs on '{label}'" in message and entered == 0
            and "--platform" not in transcript,
        )



def cpu_range_monitor_stand_in(
    log: list[tuple[str, ...]],
    outcomes: Mapping[str, str] | None = None,
    problems: Sequence[str] = (),
) -> Callable[..., contextlib.AbstractContextManager[JobCpuRanges]]:
    """A job_cpu_range_monitor stand-in that starts nothing and records ("cpus-on", *ranges), then ("cpus-off",).

    Its record carries the planted container `outcomes` and `problems`, as
    the record of a run whose container placements were verified or refused
    would.
    """

    @contextlib.contextmanager
    def monitor(
        boundary: DockerBoundary, ranges: Sequence[str], **_kwargs: object
    ) -> Iterator[JobCpuRanges]:
        """Record the monitor around its body, however the body ends."""
        log.append(("cpus-on", *ranges))
        record = JobCpuRanges(
            boundary,
            tuple(ranges),
            lambda *_args: docker_completed([]),
        )
        record.outcome.update(outcomes or {})
        record.most_at_once = record.verified
        record.problems.extend(problems)
        try:
            yield record
        finally:
            log.append(("cpus-off",))

    return monitor


def workflow_control_fakes(
    resolved: ValidatedRun,
    log: list[tuple[str, ...]],
    boundaries: list[DockerBoundary],
    *,
    leased_prefixes: tuple[str, ...] | None,
    leftover_containers: int,
    leftover_volumes: Sequence[str],
) -> dict[str, object]:
    """The fakes one run_validation control patches in: act, Docker, GitHub, gate."""
    real_execute = execute_act_boundary

    @contextlib.contextmanager
    def leased_boundary(
        planned: DockerBoundary, **_kwargs: object
    ) -> Iterator[DockerBoundary]:
        """Yield the planned boundary as acquired, optionally under another lease."""
        active = replace(
            planned,
            network_id="a" * 64,
            gateway="172.18.0.1",
            toolcache_owned=True,
            toolcache_seeded=True,
            job_volume_prefixes=(
                planned.job_volume_prefixes
                if leased_prefixes is None
                else leased_prefixes
            ),
        )
        boundaries.append(active)
        yield active

    def spawn(
        command: Sequence[str], **_kwargs: object
    ) -> subprocess.CompletedProcess[object]:
        """Record the act spawn in place of a real process."""
        workflow_file = command[command.index("--workflows") + 1]
        log.append(("spawn", workflow_file.rsplit("/", 1)[-1]))
        return subprocess.CompletedProcess(list(command), 0)

    def execute(command: Sequence[str], **kwargs: object) -> int:
        """The real spawn boundary with the spawn and the GitHub query faked."""
        seams = kwargs.pop("seams", SpawnSeams())
        assert isinstance(seams, SpawnSeams)
        return real_execute(
            command,
            seams=replace(
                seams, run_process=spawn, query=lambda *_args: resolved.pr
            ),
            **kwargs,
        )

    def containers(
        boundary: DockerBoundary,
        *,
        observed_volumes: list[str] | None = None,
        **_kwargs: object,
    ) -> int:
        """Record container cleanup and hand one observed volume onward."""
        log.append(("containers",))
        if observed_volumes is not None:
            observed_volumes.append(
                f"{boundary.job_volume_prefixes[0]}observed-" + "0" * 64
            )
        return leftover_containers

    def volumes(
        _boundary: DockerBoundary, observed: Sequence[str], **_kwargs: object
    ) -> list[str]:
        """Record volume reconciliation with what it was handed."""
        log.append(("volumes", *observed))
        return list(leftover_volumes)

    return {
        "materialize_remote_head": materialize_for_transcript,
        "validate_checkout": lambda *_args, **_kwargs: None,
        "validate_workflow_sandbox": lambda *_args, **_kwargs: None,
        "initialize_required_submodules": lambda *_args, **_kwargs: None,
        "require_live_pull_request": lambda *_args, **_kwargs: None,
        "require_runtime": lambda *_args, **_kwargs: ["act"],
        "inspect_docker_boundary": lambda *_args, **_kwargs: None,
        "temporary_docker_boundary": leased_boundary,
        "allocate_tcp_port": lambda: 43210,
        "require_act_job_volumes_absent": lambda *_args, **_kwargs: log.append(
            ("gate",)
        ),
        "execute_act_boundary": execute,
        "job_cpu_range_monitor": cpu_range_monitor_stand_in(log),
        "cleanup_owned_containers": containers,
        "cleanup_act_job_volumes": volumes,
    }



@dataclass(frozen=True)
class PlantedRun:
    """What a workflow-control run plants besides leftovers: act's exit status, each CPU-range record's contents,
    and the slot's memory accounting with the evidence directory it is recorded in."""

    act_returncode: int = 0
    cpu_outcomes: Mapping[str, str] = field(default_factory=dict)
    cpu_problems: Sequence[str] = ()
    slot_memory: SlotMemory | None = None
    evidence_directory: pathlib.Path | None = None


def run_workflow_control(
    resolved: ValidatedRun,
    shipping_root: pathlib.Path,
    *,
    leftover_volumes: Sequence[str],
    leftover_containers: int = 0,
    leased_prefixes: tuple[str, ...] | None = None,
    planted: PlantedRun = PlantedRun(),
) -> tuple[int | None, str, str, list[tuple[str, ...]], tuple[str, ...]]:
    """Drive execute_workflows through the real spawn boundary on a 128-CPU host.

    Every faked call lands in one ordered log so the gate-before-spawn and
    containers-before-volumes orders are measured, not assumed. act exits
    with `planted`'s status, and each workflow's CPU-range record carries its
    container outcomes and problems. A planted slot accounting is what the
    slot's meter returns, and the manifest collector into its evidence
    directory is logged rather than run. The printed text holds stdout and
    stderr together.
    """
    log: list[tuple[str, ...]] = []
    boundaries: list[DockerBoundary] = []
    output = io.StringIO()
    message = ""
    rc: int | None = None
    fakes = workflow_control_fakes(
        resolved,
        log,
        boundaries,
        leased_prefixes=leased_prefixes,
        leftover_containers=leftover_containers,
        leftover_volumes=leftover_volumes,
    )
    spawn_boundary = fakes["execute_act_boundary"]
    assert callable(spawn_boundary)

    def exits_as_planted(command: Sequence[str], **kwargs: object) -> int:
        """The faked spawn boundary, then act's planted exit status."""
        spawn_boundary(command, **kwargs)
        return planted.act_returncode

    fakes["execute_act_boundary"] = exits_as_planted
    fakes["job_cpu_range_monitor"] = cpu_range_monitor_stand_in(
        log, planted.cpu_outcomes, planted.cpu_problems
    )
    fakes["emit_local_manifest"] = lambda *_args, **_kwargs: log.append(("manifest",))
    if planted.slot_memory is not None:

        @contextlib.contextmanager
        def metered_slot(*_args: object, **_kwargs: object) -> Iterator[Callable[[], SlotMemory | None]]:
            """A slot whose meter returns the planted accounting."""
            log.append(("slot-on",))
            yield lambda: planted.slot_memory
            log.append(("slot-off",))

        fakes["replay_slot"] = metered_slot
    with mock.patch.multiple(sys.modules[__name__], **fakes), mock.patch.object(
        os, "cpu_count", return_value=512
    ):
        try:
            with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
                rc = run_validation(
                    resolved,
                    ("docs", "elaborate"),
                    shipping_root,
                    launch=LaunchOptions("/trusted/act", use_sudo=False, dry_run=False,
                                         evidence_directory=planted.evidence_directory),
                )
        except Refusal as exc:
            message = str(exc)
    leased = tuple(boundaries[0].job_volume_prefixes) if boundaries else ()
    return rc, message, output.getvalue(), log, leased



def selftest_workflow_order(
    tally: SelftestTally,
    resolved: ValidatedRun,
    shipping_root: pathlib.Path,
) -> None:
    """Arms: the combined run leases every workflow and preserves the complete cleanup order."""
    check = tally.check
    clean_rc, clean_message, clean_output, clean_log, clean_leased = (
        run_workflow_control(
            resolved, shipping_root, leftover_volumes=()
        )
    )
    ordered = ["cpus-on", "gate", "spawn", "cpus-off", "containers", "volumes"]
    check(
        "a two-workflow run leases both, and starts the CPU-range monitor, gates, "
        "spawns, stops the monitor, cleans containers, then reconciles volumes, "
        "once for the shared scheduler in that order",
        clean_rc == RC_OK
        and clean_message == ""
        and "act-ci: docs: PASS" in clean_output
        and "act-ci: elaborate: PASS" in clean_output
        and [entry[0] for entry in clean_log] == ordered
        and clean_log[2] == ("spawn", "selected-workflows")
        and clean_leased == ("act-docs-", "act-elaborate-"),
    )
    check(
        "the shared CPU-range monitor receives both independent jobs' disjoint ranges",
        clean_log[0] == ("cpus-on", "0-15", "16-31", "32-47", "48-63"),
    )
    check(
        "volumes observed on a workflow's containers reach that workflow's "
        "reconciliation",
        len(clean_log) == 6
        and clean_log[5] == ("volumes", "act-docs-observed-" + "0" * 64),
    )
    leftover_rc, leftover_message, _leftover_output, _leftover_log, _l = (
        run_workflow_control(
            resolved,
            shipping_root,
            leftover_volumes=("act-docs-check-" + "0" * 64,),
        )
    )
    check(
        "a job volume act left after a workflow refuses the run after removal",
        leftover_rc is None
        and "job volume(s) after the combined replay" in leftover_message
        and "refuses the run" in leftover_message,
    )
    stranded_rc, stranded_message, _stranded_output, stranded_log, _s = (
        run_workflow_control(
            resolved, shipping_root, leftover_volumes=(), leftover_containers=1
        )
    )
    check(
        "a leftover container refuses the run only after that workflow's "
        "volumes were reconciled",
        stranded_rc is None
        and "owned container(s)" in stranded_message
        and [entry[0] for entry in stranded_log] == ordered,
    )
    unleased_rc, unleased_message, _unleased_output, unleased_log, _u = (
        run_workflow_control(
            resolved,
            shipping_root,
            leftover_volumes=(),
            leased_prefixes=("act-other-",),
        )
    )
    check(
        "a boundary that does not lease the selected workflow refuses before act",
        unleased_rc is None
        and "does not lease the act job volumes of docs" in unleased_message
        and not any(entry[0] == "spawn" for entry in unleased_log),
    )


def selftest_cpu_range_warnings(tally: SelftestTally, resolved: ValidatedRun, shipping_root: pathlib.Path) -> None:
    """Placement audit failures cannot leave a successful workflow verdict."""
    for status in (0, 3):
        rc, message, output, log, _leased = run_workflow_control(
            resolved, shipping_root, leftover_volumes=(),
            planted=PlantedRun(status, {"a" * 64: "invalid"}, ("unbooked CPU range",)))
        tally.check(f"placement failure refuses after cleanup with scheduler rc {status}",
                    rc is None and "CPU placement audit failed" in message and "PASS at" not in output
                    and [row[0] for row in log][-2:] == ["containers", "volumes"])


def selftest_slot_memory_evidence(tally: SelftestTally, resolved: ValidatedRun, shipping_root: pathlib.Path) -> None:
    """Planted control: a job killed at a memory limit refuses the replay and records invalid evidence,
    whatever act returned."""
    slot = ReplaySlot(1, pathlib.Path("/srv/slots"))
    planted_host = FakeSlotHost(slot)
    planted_host.memory_events = OOM_KILLED_EVENTS
    planted_host.memory_peak = "209715200\n"
    killed = read_slot_memory(slot, planted_host.seams())
    clean = SlotMemory(1, 0, 0, 37, 209715200)
    with tempfile.TemporaryDirectory(prefix="act-ci-slot-memory-") as scratch:
        for case, (memory, status, refused) in enumerate(((killed, RC_OK, True), (killed, 3, True),
                                                          (clean, RC_OK, False))):
            evidence = pathlib.Path(scratch) / f"evidence-{case}"
            evidence.mkdir()
            rc, message, output, log, _leased = run_workflow_control(
                resolved, shipping_root, leftover_volumes=(),
                planted=PlantedRun(status, slot_memory=memory, evidence_directory=evidence))
            recorded = json.loads((evidence / "slot-memory.json").read_text(encoding="utf-8"))
            rows = [row[0] for row in log]
            if refused:
                tally.check(
                    f"a slot whose events show a real host cgroup's OOM kill refuses the replay with act rc {status}, "
                    "by count and as invalid evidence, after recording it and the manifest",
                    rc is None
                    and message == memory.refusal()
                    and "recorded 1 OOM kill(s) and 1 OOM event(s)" in message
                    and "act-ci: slot 1: memory peak 0.2 GiB of its 36G cap; a memory limit in the slot was "
                    "hit 37 time(s); 1 OOM kill(s) and 1 OOM event(s) in the slot; valid build: False\n" in output
                    and "PASS at" not in output
                    and recorded == {"slot": 1, "memory_max": SLOT_MEMORY_MAX, "peak": 209715200, "max": 37,
                                     "oom": 1, "oom_kill": 1, "oom_free": False}
                    and rows[-3:] == ["containers", "volumes", "manifest"])
            else:
                tally.check(
                    "a slot with no OOM keeps the replay's PASS and records valid accounting beside the manifest",
                    rc == RC_OK and message == "" and "act-ci: docs: PASS" in output
                    and "valid build: False" not in output
                    and recorded["oom_free"] is True and recorded["oom_kill"] == 0
                    and rows[-2:] == ["manifest", "slot-off"])



def trusted_runner_message(
    resolved: ValidatedRun,
    worktree_head: str,
    dirty: str = "",
    replacements: str = "",
) -> tuple[str | None, list[tuple[pathlib.Path, str, str]]]:
    """(refusal text or None, recorded collaborator calls) for one trusted-worktree state."""
    #: every collaborator argument is recorded, not just some: [R2] on
    #: PR #336 found that capturing only the commit let a mutation swap
    #: the ROOT and stay green, and [R3] found the same defect one
    #: argument to the right - the file whose bytes are verified was
    #: discarded, so verifying README.md instead of the runner itself
    #: kept this arm green.
    seen: list[tuple[pathlib.Path, str, str]] = []
    roots: list[pathlib.Path] = []
    try:
        validate_trusted_runner(
            resolved,
            state=lambda root: (
                roots.append(root),
                (worktree_head, dirty, replacements),
            )[1],
            verify_bytes=lambda root, commit, rel: seen.append(
                (root, commit, rel)
            ),
        )
    except Refusal as exc:
        return str(exc), seen
    return None, seen + [(root, "state", "state") for root in roots]


def selftest_trusted_runner(
    tally: SelftestTally,
    fixture: SelftestFixture,
    resolved: ValidatedRun,
) -> None:
    """Arms: the trusted worktree is compared to the live tip, with dirty and replaced states refused first."""
    check = tally.check
    pr = fixture.pr
    #: [R1] on PR #336: the trusted-worktree comparison is the lane's
    #: load-bearing change and was asserted by nothing - the live proof runs
    #: the audited-install path, which skips it entirely. These arms drive it
    #: with both collaborators injected, so a revert to the recorded oid is
    #: red in both directions.
    accepted, verified = trusted_runner_message(resolved, resolved.validation_base)
    installed_runner_relative = (
        pathlib.Path(__file__).resolve().relative_to(ROOT).as_posix()
    )
    check(
        "a trusted worktree at the live tip is accepted while the recorded "
        "base oid is stale",
        accepted is None,
    )
    check(
        "the runner's own bytes - that file, in the trusted root, at the "
        "validation base and not the recorded oid - are what is verified",
        verified
        == [
            (ROOT, resolved.validation_base, installed_runner_relative),
            (ROOT, "state", "state"),
        ],
    )
    stale_worktree, _ = trusted_runner_message(resolved, pr.base_sha)
    check(
        "a trusted worktree at the stale recorded base is refused naming the "
        "loaded head and the live tip",
        stale_worktree is not None
        and pr.base_sha in stale_worktree
        and resolved.validation_base in stale_worktree
        and "live" in stale_worktree,
    )
    #: [R3] on PR #336: the precedence arms below used a fixture head that
    #: already EQUALLED the validation base, so the base branch could not
    #: fire whatever the order was, and `refused` passes on any Refusal.
    #: Both now drive a head that differs and name the check that must win.
    dirty_message, dirty_verified = trusted_runner_message(
        resolved, pr.base_sha, dirty="M scripts/act_ci.py"
    )
    check(
        "a dirty trusted worktree is refused for being dirty, before the "
        "base comparison and before any bytes are read",
        dirty_message is not None
        and "dirty" in dirty_message
        and resolved.validation_base not in dirty_message
        and dirty_verified == [],
    )
    replaced_message, replaced_verified = trusted_runner_message(
        resolved, pr.base_sha, replacements="refs/replace/deadbeef"
    )
    check(
        "a trusted worktree carrying replacement refs is refused for those, "
        "before the base comparison and before any bytes are read",
        replaced_message is not None
        and "replacement refs" in replaced_message
        and resolved.validation_base not in replaced_message
        and replaced_verified == [],
    )


def selftest_wiring_pins(tally: SelftestTally) -> None:
    """Arms: one production ValidatedRun construction, and the real collaborators as defaults."""
    check = tally.check
    #: [R2] F8/F10 on PR #336 asked who HANDS each consumer the base, because
    #: reverting one call site reinstated #292 with the suite green. That was
    #: answered by reading the call sites, and [R3] then drove an ordinary
    #: pass-through helper through the reader: its parameter merely shared the
    #: audited name, so every site still "looked" wired while the frozen oid
    #: flowed. The question is now unaskable instead of re-answered - there is
    #: no base argument - and what remains checkable is the construction.
    constructors = base_construction_report(inspect.getsource(sys.modules[__name__]))
    check(
        "production constructs the validated run once per run kind, in the "
        "two audited resolves (a PR's live base, a branch's own live tip), so "
        "no other construction can bind the recorded oid as the validation base",
        constructors == ["resolve_validation_base", "resolve_branch_head"],
    )
    check(
        "the branch resolve defaults to the real exact-ref live-tip lookup",
        resolve_branch_head.__kwdefaults__
        == {"query_tip": query_remote_base_tip, "emit": emit_flushed},
    )
    #: [R3] on PR #336: the injected collaborators are the runner's own trust
    #: checks, and nothing pinned their production defaults - a one-line
    #: default swap made validate_trusted_runner verify nothing, and made the
    #: "live remote tip" a local rev-parse, with every arm green. They are
    #: keyword-only so a call site cannot fill them positionally either.
    check(
        "the trusted-runner check defaults to reading the real checkout "
        "state and verifying real bytes",
        validate_trusted_runner.__kwdefaults__
        == {"state": checkout_state, "verify_bytes": validate_file_bytes},
    )
    check(
        "the resolve defaults to the real remote lookup and a flushed note",
        resolve_validation_base.__kwdefaults__
        == {"query_tip": query_remote_base_tip, "emit": emit_flushed},
    )


def selftest_remote_tip_lookup(tally: SelftestTally, fixture: SelftestFixture) -> None:
    """Arms: the resolve re-checks its inputs, and ls-remote replies are parsed by exact ref."""
    check = tally.check
    refused = tally.refused
    head = fixture.head
    repository = fixture.repository
    raw = fixture.raw
    pr = fixture.pr
    live_tip = fixture.live_tip
    refused(
        "the resolve re-checks the repository name it interpolates, rather "
        "than inheriting the check from main's ordering",
        lambda: resolve_validation_base(
            pr, "not a repo", query_tip=lambda _repo, _ref: live_tip
        ),
    )
    off_base = PullRequest.from_json({**raw, "baseRefName": "main"})
    refused(
        "and re-checks the base ref it interpolates, for the same reason",
        lambda: resolve_validation_base(
            off_base, repository, query_tip=lambda _repo, _ref: live_tip
        ),
    )

    #: [R1] F2: the lookup parses REMOTE-CONTROLLED bytes; its two refusals
    #: were unarmed because every arm above injects query_tip.
    check(
        "a well-formed ls-remote reply yields the tip",
        parse_ls_remote_tip(f"{live_tip}\trefs/heads/dev\n", "dev") == live_tip,
    )
    refused(
        "an ls-remote reply naming no ref is refused",
        lambda: parse_ls_remote_tip("", "dev"),
    )
    refused(
        "an ls-remote reply naming another ref is refused",
        lambda: parse_ls_remote_tip(f"{live_tip}\trefs/heads/main\n", "dev"),
    )
    #: [R3] on PR #336: `git ls-remote <url> refs/heads/dev` matches the
    #: pattern against each ref's TAIL, so the reply carries refs nobody
    #: asked for and a line count refuses them all. Verified on git 2.55.0:
    #: `git tag refs/heads/dev` is enough. The first arm is the regression -
    #: an unrelated tail match must be IGNORED, not fatal - and the second
    #: keeps the ambiguity that actually matters fatal.
    check(
        "a ref merely ending in the wanted name is ignored, so one pushed "
        "branch or tag cannot refuse every run of the gate",
        parse_ls_remote_tip(
            f"{live_tip}\trefs/heads/dev\n{head}\trefs/tags/refs/heads/dev\n",
            "dev",
        )
        == live_tip,
    )
    refused(
        "an ls-remote reply carrying the wanted ref twice is refused",
        lambda: parse_ls_remote_tip(
            f"{live_tip}\trefs/heads/dev\n{head}\trefs/heads/dev\n", "dev"
        ),
    )
    refused(
        "an ls-remote reply line carrying no ref at all is refused",
        lambda: parse_ls_remote_tip(f"{live_tip} refs/heads/dev\n", "dev"),
    )


def selftest_validation_base_fetch(tally: SelftestTally, fixture: SelftestFixture) -> None:
    """Arms: each allowed base resolves and fetches only its own live tip."""
    check = tally.check
    refused = tally.refused
    head = fixture.head
    repository = fixture.repository
    raw = fixture.raw
    pr = fixture.pr
    live_tip = fixture.live_tip
    soft_pr = PullRequest.from_json({**raw, "baseRefName": "dev-soft-core"})
    queried: list[str] = []
    soft_run = resolve_validation_base(
        soft_pr,
        repository,
        query_tip=lambda repo, ref: (queried.append(ref), live_tip)[1],
        emit=lambda _note: None,
    )
    check(
        "a dev-soft-core pull request resolves the live tip of its own base, "
        "looked up once",
        queried == ["dev-soft-core"] and soft_run.validation_base == live_tip,
    )
    check(
        "the fetch names only the pull request's own base: dev-soft-core",
        base_fetch_refs(soft_run)
        == (
            "refs/heads/dev-soft-core:refs/remotes/origin/dev-soft-core",
            "refs/remotes/origin/dev-soft-core",
        ),
    )
    dev_run = resolve_validation_base(
        pr, repository, query_tip=lambda _repo, _ref: live_tip, emit=lambda _note: None
    )
    check(
        "the fetch names only the pull request's own base: dev",
        base_fetch_refs(dev_run)
        == (
            "refs/heads/dev:refs/remotes/origin/dev",
            "refs/remotes/origin/dev",
        ),
    )
    refused(
        "the fetch re-checks the base ref it interpolates",
        lambda: base_fetch_refs(
            replace(dev_run, pr=replace(pr, base_ref="main"))
        ),
    )
    check(
        "ls-remote reply parsing selects the exact dev-soft-core ref, not dev",
        parse_ls_remote_tip(
            f"{head}\trefs/heads/dev\n{live_tip}\trefs/heads/dev-soft-core\n",
            "dev-soft-core",
        )
        == live_tip,
    )


def selftest_validation_base_trust(
    tally: SelftestTally,
    fixture: SelftestFixture,
) -> None:
    """Arms: the trusted worktree must sit at the live tip of the PR's own base, with two distinct base tips."""
    check = tally.check
    pr = fixture.pr
    installed_runner_relative = (
        pathlib.Path(__file__).resolve().relative_to(ROOT).as_posix()
    )
    #: The resolve and the fetch both read pr.base_ref through
    #: require_validation_base_ref (the fetch itself is driven in
    #: selftest_materialized_base_fetch). What remains is the trusted
    #: worktree: it must sit at the live tip of the PR's OWN base. The two
    #: bases are modelled with DISTINCT tips, so a worktree at the other
    #: allowed base's tip is refused for being that tip, not merely stale.
    dev_tip, soft_tip = "6" * 40, "7" * 40
    dev_run = resolve_validation_base(
        pr, fixture.repository, query_tip=lambda _repo, _ref: dev_tip, emit=lambda _note: None
    )
    soft_run = resolve_validation_base(
        replace(pr, base_ref="dev-soft-core"),
        fixture.repository,
        query_tip=lambda _repo, _ref: soft_tip,
        emit=lambda _note: None,
    )
    for run, own, other, other_name in (
        (soft_run, soft_tip, dev_tip, "dev"),
        (dev_run, dev_tip, soft_tip, "dev-soft-core"),
    ):
        name = run.pr.base_ref
        message, verified = trusted_runner_message(run, other)
        check(
            f"a {name} run refuses a trusted worktree at the {other_name} tip, "
            "naming both tips and its own base, before any bytes are read",
            message is not None
            and other in message
            and own in message
            and name in message
            and verified == [],
        )
        accepted, seen = trusted_runner_message(run, own)
        check(
            f"a {name} run accepts a trusted worktree at the {name} tip and "
            "verifies the runner bytes at that tip",
            accepted is None
            and seen
            == [
                (ROOT, own, installed_runner_relative),
                (ROOT, "state", "state"),
            ],
        )
    check(
        "the dirty refusal names the run's own base",
        "dev-soft-core"
        in (trusted_runner_message(soft_run, dev_tip, dirty="M x")[0] or ""),
    )


class StopAfterFetchedRefs(Exception):
    """Ends a recorded materialization once its fetched refs were accepted."""


def materialize_fetch_probe(
    run: ValidatedRun, remote_tips: Mapping[str, str]
) -> tuple[str | None, list[list[str]]]:
    """(refusal text or None, recorded git argv) for the real materialize_remote_head.

    Git is recorded, not run. The fetch creates only the tracking refs its
    refspecs name, from `remote_tips` (remote ref -> SHA); a rev-parse of a
    ref that was not fetched is a Refusal, as in real Git. The probe stops
    at the first command after the fetched-ref check.
    """
    calls: list[list[str]] = []
    fetched: dict[str, str] = {}

    def recorded_capture(command: Sequence[str], **_kwargs: object) -> str:
        """Record one git argv and answer the fetch and rev-parse steps."""
        argv = list(command)
        calls.append(argv)
        if "fetch" in argv:
            for spec in argv[argv.index("origin") + 1:]:
                source, _, destination = spec.partition(":")
                if source.startswith("refs/pull/"):
                    fetched[destination] = run.pr.head_sha
                elif source in remote_tips:
                    fetched[destination] = remote_tips[source]
        elif "rev-parse" in argv:
            ref = argv[-1].removesuffix("^{commit}")
            if ref not in fetched:
                raise Refusal(f"recorded git: {ref} was not fetched")
            return fetched[ref]
        elif "ls-tree" in argv:
            raise StopAfterFetchedRefs
        return ""

    with tempfile.TemporaryDirectory(prefix="act-ci-fetch-probe-") as raw:
        root = pathlib.Path(raw)
        layout = RunLayout(**{item.name: root / item.name for item in fields(RunLayout)})
        with mock.patch.object(sys.modules[__name__], "capture", recorded_capture):
            try:
                materialize_remote_head(run, layout)
            except StopAfterFetchedRefs:
                return None, calls
            except Refusal as exc:
                return str(exc), calls
    return "materialization completed past the probe", calls


def selftest_materialized_base_fetch(tally: SelftestTally, fixture: SelftestFixture) -> None:
    """Arms: the real materialization fetches, verifies and refuses on the PR's own base only."""
    check = tally.check
    pr = fixture.pr
    dev_tip, soft_tip, moved = "6" * 40, "7" * 40, "8" * 40
    for base, own in (("dev", dev_tip), ("dev-soft-core", soft_tip)):
        run = resolve_validation_base(
            replace(pr, base_ref=base), fixture.repository,
            query_tip=lambda _repo, _ref, own=own: own, emit=lambda _note: None,
        )
        refspec = f"refs/heads/{base}:refs/remotes/origin/{base}"
        for label, tips in (
            ("distinct", {"refs/heads/dev": dev_tip, "refs/heads/dev-soft-core": soft_tip}),
            ("equal", {"refs/heads/dev": own, "refs/heads/dev-soft-core": own}),
        ):
            outcome, calls = materialize_fetch_probe(run, tips)
            fetches = [argv for argv in calls if "fetch" in argv]
            check(
                f"a {base} run with {label} base tips fetches exactly its own "
                "base refspec beside the PR head",
                len(fetches) == 1
                and [spec for spec in fetches[0] if spec.startswith("refs/heads/")] == [refspec],
            )
            check(
                f"a {base} run with {label} base tips verifies its own tracking "
                "ref and is accepted",
                outcome is None
                and any(argv[-1] == f"refs/remotes/origin/{base}^{{commit}}" for argv in calls),
            )
        outcome, _calls = materialize_fetch_probe(
            run, {"refs/heads/dev": moved, "refs/heads/dev-soft-core": moved}
        )
        check(
            f"a {base} tip that moved before the fetch is refused naming "
            "the base and both SHAs",
            outcome is not None and base in outcome and own in outcome and moved in outcome,
        )
        check(
            f"the {base} run's event payload names {base} as the base ref",
            build_event(run)["pull_request"]["base"]["ref"] == base,
        )


def selftest_selection_and_metadata(tally: SelftestTally, fixture: SelftestFixture) -> None:
    """Arms: workflow selection, and the pull-request states and metadata that are refused."""
    check = tally.check
    refused = tally.refused
    repository = fixture.repository
    raw = fixture.raw
    check(
        "all selects each workflow once in stable order",
        select_workflows(["all"]) == tuple(WORKFLOWS),
    )
    check(
        "explicit workflow selection de-duplicates",
        select_workflows(["docs", "rtl-full", "docs"])
        == ("docs", "rtl-full"),
    )
    refused(
        "all plus another workflow is refused",
        lambda: select_workflows(["all", "docs"]),
    )

    cross_raw = dict(raw)
    cross_raw["isCrossRepository"] = True
    cross_raw["headRepository"] = {"nameWithOwner": "attacker/fork"}
    refused(
        "cross-repository candidate is refused",
        lambda: validate_pull_request(PullRequest.from_json(cross_raw), repository),
    )
    closed_raw = dict(raw)
    closed_raw["state"] = "MERGED"
    refused(
        "non-open pull request is refused",
        lambda: validate_pull_request(PullRequest.from_json(closed_raw), repository),
    )
    def accepted(action: Callable[[], object]) -> bool:
        """True when `action` returns without a Refusal."""
        try:
            action()
        except Refusal:
            return False
        return True

    check(
        "the validation-base allow-list is exactly dev and dev-soft-core, "
        "in that order",
        VALIDATION_BASES == ("dev", "dev-soft-core"),
    )
    check(
        "a pull request targeting dev-soft-core is accepted",
        accepted(
            lambda: validate_pull_request(
                PullRequest.from_json({**raw, "baseRefName": "dev-soft-core"}),
                repository,
            )
        ),
    )
    refused(
        "a pull request targeting main, outside the allow-list, is refused",
        lambda: validate_pull_request(
            PullRequest.from_json({**raw, "baseRefName": "main"}), repository
        ),
    )
    refused(
        "a third base that merely extends an allowed name is refused",
        lambda: validate_pull_request(
            PullRequest.from_json(
                {**raw, "baseRefName": "dev-soft-core-optimisation"}
            ),
            repository,
        ),
    )
    refused(
        "a base that is a prefix of an allowed name is refused",
        lambda: validate_pull_request(
            PullRequest.from_json({**raw, "baseRefName": "dev-soft"}), repository
        ),
    )
    malformed = dict(raw)
    malformed["headRefOid"] = "short"
    refused(
        "malformed GitHub metadata is refused",
        lambda: PullRequest.from_json(malformed),
    )


def docker_completed(
    arguments: Sequence[str],
    returncode: int = 0,
    stdout: str = "",
    stderr: str = "",
) -> subprocess.CompletedProcess[str]:
    """A completed Docker result for `arguments`."""
    return subprocess.CompletedProcess(
        list(arguments), returncode, stdout, stderr
    )


def selftest_docker_fixture(layout: RunLayout) -> DockerFixture:
    """A fully populated boundary for `layout`, a free port, and the fake daemon's replies about it."""
    allocated_port = allocate_tcp_port()
    selftest_boundary = DockerBoundary(
        token="a" * 32,
        name=f"milan-act-ci-{'a' * 32}",
        network_id="b" * 64,
        gateway="172.30.0.1",
        toolcache_owned=True,
        toolcache_seeded=True,
        job_volume_prefixes=("act-docs-", "act-rtl-full-"),
    )

    volume_metadata = json.dumps(
        [
            {
                "Name": ACT_TOOLCACHE_VOLUME,
                "Driver": "local",
                "Scope": "local",
                "Labels": {
                    DOCKER_OWNER_LABEL: selftest_boundary.token,
                },
            }
        ]
    )

    missing_volume = (
        f"Error response from daemon: No such volume: "
        f"{ACT_TOOLCACHE_VOLUME}"
    )
    foreign_volume_metadata = volume_metadata.replace(
        selftest_boundary.token, "f" * 32
    )

    network_metadata = json.dumps(
        [
            {
                "Id": selftest_boundary.network_id,
                "Name": selftest_boundary.name,
                "Labels": {
                    DOCKER_OWNER_LABEL: selftest_boundary.token,
                },
                "IPAM": {"Config": [{"Gateway": selftest_boundary.gateway}]},
            }
        ]
    )
    missing_network = (
        f"Error response from daemon: No such network: "
        f"{selftest_boundary.network_id}"
    )
    missing_network_name = (
        f"Error response from daemon: No such network: "
        f"{selftest_boundary.name}"
    )
    seed_container_name = toolcache_seed_container_name(selftest_boundary)
    seed_container_metadata = json.dumps(
        [
            {
                "Id": "ab" * 32,
                "Name": f"/{seed_container_name}",
                "Config": {
                    "Labels": {
                        DOCKER_OWNER_LABEL: selftest_boundary.token,
                    },
                },
            }
        ]
    )
    missing_seed_container = (
        f"Error response from daemon: No such container: "
        f"{seed_container_name}"
    )
    return DockerFixture(
        boundary=selftest_boundary,
        layout=layout,
        context=CommandContext(use_sudo=False, cwd=layout.invocation, env={}),
        port=allocated_port,
        volume_metadata=volume_metadata,
        missing_volume=missing_volume,
        foreign_volume_metadata=foreign_volume_metadata,
        network_metadata=network_metadata,
        missing_network=missing_network,
        missing_network_name=missing_network_name,
        seed_container_name=seed_container_name,
        seed_container_metadata=seed_container_metadata,
        missing_seed_container=missing_seed_container,
    )


def selftest_act_command(tally: SelftestTally, docker: DockerFixture) -> None:
    """Arms: the act command line isolates the job and binds its servers to the bridge gateway."""
    check = tally.check
    geometry = JOB_GEOMETRY.get()
    selftest_boundary = docker.boundary
    first = docker.layout
    allocated_port = docker.port
    command = build_act_command(
        ["act"], "rtl-full", first, allocated_port, selftest_boundary
    )
    check(
        "act command selects the real strict exhaustive workflow",
        "--strict" in command
        and str(first.checkout / WORKFLOWS["rtl-full"]) in command,
    )
    check(
        "candidate checkout is copied from immutable materialization",
        "--no-skip-checkout" not in command
        and "--bind" not in command
        and str(first.checkout) in command,
    )
    check(
        "job containers receive no Docker socket or host network",
        command[command.index("--container-daemon-socket") + 1] == "-"
        and command[command.index("--network") + 1]
        == selftest_boundary.name
        and "--privileged" not in command,
    )
    check(
        "artifact and cache servers bind only to the bridge gateway",
        command[command.index("--artifact-server-addr") + 1]
        == selftest_boundary.gateway
        and command[command.index("--cache-server-addr") + 1]
        == selftest_boundary.gateway,
    )
    check(
        "job container options are one argv word: the ownership label, the "
        "CPU set, then the memory and swap limits",
        command.count("--container-options") == 1
        and command[command.index("--container-options") + 1]
        == f"--label={DOCKER_OWNER_LABEL}={selftest_boundary.token} "
        f"--memory={geometry.container_memory} --memory-swap={geometry.container_memory}",
    )
    #: Hosted jobs each get their own runner; a replica's jobs share one
    #: host, so act starts at most the job geometry's jobs of a stage at once.
    #: Below one, act falls back to one job per host CPU.
    check(
        f"act starts at most {geometry.jobs} jobs of a stage at once, "
        "stated exactly once",
        command.count("--concurrent-jobs") == 1
        and command[command.index("--concurrent-jobs") + 1]
        == str(geometry.jobs)
        and geometry.jobs >= 1,
    )
    check(
        "only an explicitly empty GitHub token reaches candidate jobs",
        command[command.index("--secret") + 1] == "GITHUB_TOKEN="
        and not any("ghp_" in value for value in command),
    )
    check(
        "every ambient act input is replaced by an explicit empty file",
        all(
            flag in command
            for flag in (
                "--env-file",
                "--secret-file",
                "--var-file",
                "--input-file",
            )
        ),
    )
    check(
        "artifact uploads receive a real isolated listener port",
        command[command.index("--artifact-server-port") + 1]
        == str(allocated_port),
    )
    #: #337: every job reads the cache the runner populated before act
    #: started; without this flag act fetches and checks out each action
    #: from whichever sibling reaches it first while the others copy it.
    check(
        "act reads the pre-populated per-head action cache offline, exactly once",
        command.count("--action-offline-mode") == 1
        and command[command.index("--action-cache-path") + 1]
        == str(first.action_cache),
    )


def selftest_container_cpu_bound(tally: SelftestTally, docker: DockerFixture) -> None:
    """Creation affinity is passed to the pinned dispatcher, never a staging cpuset."""
    command = build_act_command(["act"], "rtl-fast", docker.layout, docker.port, docker.boundary)
    options = shlex.split(command[command.index("--container-options") + 1])
    tally.check("booked ranges and named fallback reach creation scheduler",
                "MILAN_CI_CPU_RANGES=" + ",".join(BOOKED_CPU_RANGES.get()) in command
                and "MILAN_CI_FALLBACK_CPUS=" + str(JOB_GEOMETRY.get().fallback_cpus) in command)
    tally.check("no staging affinity or privileged job", not any("cpuset" in word for word in options)
                and options[0] == f"--label={DOCKER_OWNER_LABEL}={docker.boundary.token}"
                and "--privileged" not in command)



def selftest_container_memory_bound(tally: SelftestTally, docker: DockerFixture) -> None:
    """Arms: job containers are held to the geometry's memory cap, swap included, in one word of four bounded tokens."""
    check = tally.check
    memory = JOB_GEOMETRY.get().container_memory
    selftest_boundary = docker.boundary
    command = build_act_command(
        ["act"], "rtl-full", docker.layout, docker.port, selftest_boundary
    )
    option_words = shlex.split(command[command.index("--container-options") + 1])
    memory_words = [word for word in option_words if word.startswith("--memory=")]
    swap_words = [word for word in option_words if word.startswith("--memory-swap=")]
    #: Hosted runners on the RUNS_ON_LABELS label have 16 GB: a job that
    #: needs more fails hosted too, and a bounded container fails the replica
    #: instead of the host. Swap equal to memory is Docker for "no swap beyond it".
    check(
        f"job containers are held to {memory} of memory and the "
        "same swap ceiling, one limit each, in Docker size syntax",
        memory_words == [f"--memory={memory}"]
        and swap_words == [f"--memory-swap={memory}"]
        and re.fullmatch(r"[1-9][0-9]*[kmg]", memory) is not None,
    )
    check(
        "container options preserve label, memory and swap in order",
        option_words
        == [
            f"--label={DOCKER_OWNER_LABEL}={selftest_boundary.token}",
            f"--memory={memory}",
            f"--memory-swap={memory}",
        ],
    )


def write_concurrency_workflow(root: pathlib.Path, workflow: str, jobs: str) -> None:
    """Write `workflow`'s file under `root` with the given ``jobs:`` body, indented two spaces."""
    path = root / WORKFLOWS[workflow]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"name: {workflow}\non: pull_request\njobs:\n{jobs}", encoding="utf-8")


def selftest_job_concurrency(tally: SelftestTally, shipping_root: pathlib.Path) -> None:
    """Arms: a replay's concurrent job containers come from max-parallel and the job geometry's jobs (#730, #873)."""
    check = tally.check
    refused = tally.refused
    matrix = {"matrix": {"shard": ["0", "1", "2", "3", "4"]}}
    check(
        "a job without a matrix runs one container, with or without a strategy or a max-parallel",
        job_container_width({}, "j") == 1
        and job_container_width({"strategy": {"fail-fast": "false"}}, "j") == 1
        and job_container_width({"strategy": {"max-parallel": "3"}}, "j") == 1,
    )
    check(
        f"a matrix job runs act's default {ACT_DEFAULT_MAX_PARALLEL} wide, or its literal "
        "max-parallel, never below one, as act 0.2.89 does",
        job_container_width({"strategy": matrix}, "j") == ACT_DEFAULT_MAX_PARALLEL
        and job_container_width({"strategy": {**matrix, "max-parallel": "2"}}, "j") == 2
        and job_container_width({"strategy": {**matrix, "max-parallel": "0"}}, "j") == 1
        and job_container_width({"strategy": {**matrix, "max-parallel": "9"}}, "j") == 9,
    )
    for label, strategy in (
        ("a strategy that is not a mapping", "fail-fast"),
        ("an expression max-parallel", {**matrix, "max-parallel": "${{ inputs.width }}"}),
        ("a negative max-parallel", {**matrix, "max-parallel": "-1"}),
        ("a fractional max-parallel", {**matrix, "max-parallel": "1.5"}),
        ("a seven-digit max-parallel", {**matrix, "max-parallel": "1234567"}),
        ("a list max-parallel", {**matrix, "max-parallel": ["2"]}),
    ):
        refused(
            f"{label} is refused: the concurrency cannot be derived",
            lambda strategy=strategy: job_container_width({"strategy": strategy}, "j"),
        )
    plain = "    runs-on: ubuntu-24.04\n    steps:\n      - run: true\n"
    orders = list(itertools.permutations(("docs", "rtl-fast", "rtl-full")))
    with tempfile.TemporaryDirectory(prefix="act-ci-concurrency-") as raw:
        root = pathlib.Path(raw)
        write_concurrency_workflow(root, "rtl-full", "".join(f"  job{n}:\n{plain}" for n in range(3)))
        write_concurrency_workflow(root, "rtl-fast", "".join(f"  job{n}:\n{plain}" for n in range(2)))
        write_concurrency_workflow(root, "docs", f"  only:\n{plain}")
        for limit in (1, 2, 3, 4):
            with mock.patch.object(sys.modules[__name__], "JOB_GEOMETRY", contextvars.ContextVar(
                    "test_job_geometry", default=JobGeometry(limit))):
                check(f"all selected workflows share the {limit}-job limit in every order",
                      {replay_container_concurrency(root, order) for order in orders} == {limit})
                check(f"a single small workflow does not invent {limit} jobs",
                      replay_container_concurrency(root, ("docs",)) == 1
                      and replay_container_concurrency(root, ("rtl-fast",)) == min(limit, 2))
        for maximum in (1, 4, 9):
            write_concurrency_workflow(root, "rtl-full", f"  matrix:\n{plain}    strategy:\n"
                                       f"      max-parallel: {maximum}\n      matrix:\n        n: [1, 2]\n")
            check(f"nested matrix width {maximum} shares the global four-job admission gate",
                  replay_container_concurrency(root, ("rtl-full",)) == min(maximum, JOB_GEOMETRY.get().jobs))
        with mock.patch.object(sys.modules[__name__], "JOB_GEOMETRY", contextvars.ContextVar(
                "test_job_geometry", default=JobGeometry(8, 6, 4))):
            check("an 8-job geometry admits 8 legs of a 9-wide nested matrix, and all selected workflows "
                  "share that 8-job limit in every order",
                  replay_container_concurrency(root, ("rtl-full",)) == 8
                  and {replay_container_concurrency(root, order) for order in orders} == {8})
    shipping = {name: replay_container_concurrency(shipping_root, (name,)) for name in WORKFLOWS}
    check(
        f"every shipping workflow derives 1 to {JOB_GEOMETRY.get().jobs} concurrent containers, and "
        "rtl-full's matrix legs run more than one at once",
        all(1 <= each <= JOB_GEOMETRY.get().jobs for each in shipping.values())
        and shipping["rtl-full"] > 1,
    )
    with mock.patch.object(sys.modules[__name__], "JOB_GEOMETRY", contextvars.ContextVar(
            "test_job_geometry", default=JobGeometry(8, 6, 4))):
        eight = {name: replay_container_concurrency(shipping_root, (name,)) for name in WORKFLOWS}
    check(
        "under an 8-job geometry every shipping workflow derives 1 to 8 concurrent containers, and "
        f"rtl-full more than the default {DEFAULT_JOB_GEOMETRY.jobs}",
        all(1 <= each <= 8 for each in eight.values()) and eight["rtl-full"] > DEFAULT_JOB_GEOMETRY.jobs,
    )








def selftest_job_cpu_ranges(tally: SelftestTally) -> None:
    """Prove supplied range alignment, width, availability and disjointness."""
    with mock.patch.object(os, "cpu_count", return_value=128):
        for raw in (None, "", "0-7", "1-16", "0-15,12-23", "0-15,0-15", "128-143", "00-15", "0-15,", "-1-14"):
            tally.refused(f"invalid or missing CPU ranges {raw!r}", lambda raw=raw: parse_cpu_ranges(raw))
        for raw in ("0-15,16-31,32-47,48-63", "0-11,12-23,24-35,36-47", "0-15,24-35"):
            tally.check("booked ranges accepted: " + raw, parse_cpu_ranges(raw) == tuple(raw.split(",")))
        tally.check("fallback has one named setting", JOB_CPU_WIDTHS[16] == (16, 12)
                    and DEFAULT_JOB_GEOMETRY.fallback_cpus == 12)
        tally.check("slot number cannot relocate booked CPUs", job_cpu_ranges(0, 4) == job_cpu_ranges(63, 4))
        with mock.patch.object(sys.modules[__name__], "BOOKED_CPU_RANGES",
                               contextvars.ContextVar("test_cpu_ranges", default=("0-15",))):
            tally.refused("too few booked ranges for concurrent jobs", lambda: job_cpu_ranges(0, 4))
        with mock.patch.object(sys.modules[__name__], "BOOKED_CPU_RANGES",
                               contextvars.ContextVar("test_cpu_ranges", default=())):
            tally.refused("no implicit host CPU allocation", lambda: job_cpu_ranges(0, 1))
        for count in (0, 5):
            tally.refused("unsupported job admission width", lambda count=count: job_cpu_ranges(0, count))


@contextlib.contextmanager
def selftest_geometry(geometry: JobGeometry, ranges: Sequence[str]) -> Iterator[None]:
    """Run the body as a replay of `geometry` on the manager-booked `ranges`; neither outlives it."""
    module = sys.modules[__name__]
    with mock.patch.object(module, "JOB_GEOMETRY", contextvars.ContextVar("test_job_geometry", default=geometry)), \
            mock.patch.object(module, "BOOKED_CPU_RANGES",
                              contextvars.ContextVar("test_cpu_ranges", default=tuple(ranges))):
        yield


def aligned_cpu_ranges(count: int, width: int) -> tuple[str, ...]:
    """`count` adjacent ranges of `width` CPUs from CPU 0, each aligned to its width."""
    return tuple(f"{n * width}-{n * width + width - 1}" for n in range(count))


def selftest_job_geometry(tally: SelftestTally, docker: DockerFixture) -> None:
    """Arms (#873): 8 jobs run on 6- or 8-CPU ranges, and a memory or CPU over-subscription is refused."""
    check = tally.check
    check("the default geometry is the runner's before #873, 4 jobs of 16 CPUs (12 fallback) at 8g, "
          "and a command line naming no geometry option keeps it",
          (DEFAULT_JOB_GEOMETRY.jobs, DEFAULT_JOB_GEOMETRY.cpus, DEFAULT_JOB_GEOMETRY.memory_gib) == (4, 16, 8)
          and DEFAULT_JOB_GEOMETRY.range_widths == (16, 12) and DEFAULT_JOB_GEOMETRY.container_memory == "8g"
          and JOB_GEOMETRY.get() == DEFAULT_JOB_GEOMETRY
          and job_geometry_arguments(None, None, None) == DEFAULT_JOB_GEOMETRY
          and job_geometry_arguments(8, 6, 4) == JobGeometry(8, 6, 4)
          and job_geometry_arguments(None, 8, None) == JobGeometry(4, 8, 8))
    with mock.patch.object(os, "cpu_count", return_value=128):
        check("the default geometry still refuses 6- and 8-CPU ranges by their width",
              all(refusal_text(lambda raw=raw: parse_cpu_ranges(raw)).startswith(f"CPU range {raw.split(',')[0]} "
                                                                                 "has unsupported width")
                  for raw in ("0-5", "0-7,8-15", "0-5,16-31")))
        for cpus, unaligned, beyond, foreign in ((6, "3-8", "126-131", ("0-15", "0-11", "0-7")),
                                                 (8, "4-11", "128-135", ("0-15", "0-11", "0-5"))):
            ranges = aligned_cpu_ranges(8, cpus)
            with selftest_geometry(JobGeometry(8, cpus, 4), ranges):
                check(f"8 jobs on {cpus}-CPU ranges: the 8 booked ranges parse, admit 8 concurrent jobs "
                      "and are all selected",
                      parse_cpu_ranges(",".join(ranges)) == ranges and job_cpu_ranges(0, 8) == ranges)
                command = build_act_command(["act"], "rtl-full", docker.layout, docker.port, docker.boundary)
                options = shlex.split(command[command.index("--container-options") + 1])
                check(f"8 jobs on {cpus}-CPU ranges: act starts 8 jobs at once, stated once, the dispatcher gets "
                      f"every range and fallback width {cpus}, and each container is held to 4g of memory and swap",
                      command.count("--concurrent-jobs") == 1
                      and command[command.index("--concurrent-jobs") + 1] == "8"
                      and "MILAN_CI_CPU_RANGES=" + ",".join(ranges) in command
                      and f"MILAN_CI_FALLBACK_CPUS={cpus}" in command
                      and options == [f"--label={DOCKER_OWNER_LABEL}={docker.boundary.token}",
                                      "--memory=4g", "--memory-swap=4g"])
                check(f"8 jobs on {cpus}-CPU ranges: a ninth concurrent job is refused",
                      refusal_text(lambda: job_cpu_ranges(0, 9)) == "unsupported concurrent job count: 9")
                with mock.patch.object(sys.modules[__name__], "BOOKED_CPU_RANGES",
                                       contextvars.ContextVar("test_cpu_ranges", default=ranges[:7])):
                    check(f"8 jobs on {cpus}-CPU ranges: seven booked ranges for 8 concurrent jobs are refused",
                          refusal_text(lambda: job_cpu_ranges(0, 8)).startswith("insufficient CPU ranges: 8 jobs"))
                kept = (
                    ("unaligned", unaligned, "CPU range is not aligned to its width: " + unaligned),
                    ("repeated", f"{ranges[0]},{ranges[1]},{ranges[0]}", "CPU ranges overlap: 0 and 2 share CPU 0"),
                    ("beyond the host", f"{ranges[1]},{beyond}", f"CPU range {beyond} exceeds this host's 128 CPUs"),
                )
                check(f"8 jobs on {cpus}-CPU ranges keep the --cpu-ranges refusals: an unaligned, a repeated "
                      "and a beyond-the-host range each refused for its own reason",
                      all(refusal_text(lambda raw=raw: parse_cpu_ranges(raw)) == reason for _, raw, reason in kept))
                check(f"8 jobs on {cpus}-CPU ranges refuse any other width: " + ", ".join(foreign),
                      all(refusal_text(lambda raw=raw: parse_cpu_ranges(raw)) == f"CPU range {raw} has unsupported "
                          f"width {int(raw.split('-')[1]) + 1}; need {cpus}" for raw in foreign))
    for jobs, cpus, memory in ((8, 6, 8), (8, 8, 5), (6, 8, 6), (5, 6, 7)):
        need = jobs * memory + SLOT_SERVICE_MEMORY_GIB
        check(f"memory over-subscription is refused: {jobs} jobs of {memory} GiB plus the "
              f"{SLOT_SERVICE_MEMORY_GIB} GiB service share need {need} GiB, over the slot's {SLOT_MEMORY_MAX}",
              refusal_text(lambda: JobGeometry(jobs, cpus, memory)).startswith(
                  f"memory over-subscribed: {jobs} jobs of {memory} GiB plus the slot's {SLOT_SERVICE_MEMORY_GIB} "
                  f"GiB service share need {need} GiB, over its MemoryMax={SLOT_MEMORY_MAX}"))
    for jobs, cpus, memory in ((8, 16, 4), (5, 16, 6), (8, 16, 1)):
        check(f"CPU over-subscription is refused: {jobs} jobs of {cpus} CPUs need {jobs * cpus}, over the "
              f"{REPLAY_CPU_LIMIT} one replay may book, though their memory ({memory} GiB each) fits",
              jobs * memory + SLOT_SERVICE_MEMORY_GIB <= SLOT_MEMORY_GIB
              and refusal_text(lambda: JobGeometry(jobs, cpus, memory)).startswith(
                  f"CPU over-subscribed: {jobs} jobs of {cpus} CPUs need {jobs * cpus} CPUs, over the "
                  f"{REPLAY_CPU_LIMIT} one replay may book"))
    check("a geometry exactly at both bounds is accepted: 8 x 6 and 8 x 8 at 4 GiB, and 4 x 16 at 8 GiB, "
          f"fill the slot's {SLOT_MEMORY_MAX} with its service share; 8 x 8 and 4 x 16 hold {REPLAY_CPU_LIMIT} CPUs",
          all(refusal_text(lambda shape=shape: JobGeometry(*shape)) == ""
              for shape in ((8, 6, 4), (8, 8, 4), (4, 16, 8), (1, 6, 1))))
    out_of_range = (
        ((0, 16, 8), "unsupported concurrent job count: 0; need 1 to 8"),
        ((9, 6, 3), "unsupported concurrent job count: 9; need 1 to 8"),
        ((4, 12, 8), "unsupported per-job CPU width: 12; need 16 or 8 or 6"),
        ((4, 4, 8), "unsupported per-job CPU width: 4; need 16 or 8 or 6"),
        ((4, 32, 8), "unsupported per-job CPU width: 32; need 16 or 8 or 6"),
        ((4, 16, 0), "unsupported per-job memory cap: 0 GiB; need 1 to 8"),
        ((2, 16, 9), "unsupported per-job memory cap: 9 GiB; need 1 to 8"),
        ((True, 16, 8), "job geometry jobs must be an integer, not True"),
        ((4, "8", 8), "job geometry cpus must be an integer, not '8'"),
        ((4, 16, 8.0), "job geometry memory_gib must be an integer, not 8.0"),
    )
    check("a job count, CPU width or memory cap out of range, or not an integer, is refused by name: "
          + "; ".join(repr(shape) for shape, _ in out_of_range),
          all(refusal_text(lambda shape=shape: JobGeometry(*shape)) == reason for shape, reason in out_of_range))


def selftest_job_geometry_arguments(tally: SelftestTally) -> None:
    """Arms (#873): the command line's geometry, and --cpu-ranges read against it, refuse before any collaborator."""
    check = tally.check
    clean = {"PATH": SAFE_PATH}
    for flag, value in (("--jobs", "8"), ("--job-cpus", "6"), ("--job-memory", "4")):
        # A main that let the option through would start the self-test again; the stub ends that run with
        # RC_OK, so a missing usage error fails this arm rather than recursing.
        with mock.patch.object(sys.modules[__name__], "selftest_configured", lambda _root: RC_OK):
            status, _stderr, reached = main_with_recorded_collaborators(["--selftest", flag, value], clean)
        check(f"--selftest with {flag} is a usage error", status == 2 and reached == [])
    cases = (
        ("8 jobs at the default 8 GiB are refused for memory before any collaborator",
         ["--jobs", "8", "--job-cpus", "6"], aligned_cpu_ranges(8, 6), "memory over-subscribed: 8 jobs of 8 GiB"),
        ("8 jobs at the default 16 CPUs are refused for CPU before any collaborator",
         ["--jobs", "8", "--job-memory", "4"], aligned_cpu_ranges(8, 16), "CPU over-subscribed: 8 jobs of 16 CPUs"),
        ("a ninth job is refused before any collaborator",
         ["--jobs", "9", "--job-cpus", "6", "--job-memory", "3"], aligned_cpu_ranges(9, 6),
         "unsupported concurrent job count: 9"),
        ("--cpu-ranges is read against the chosen width: 16-CPU ranges under --job-cpus 6 are refused",
         ["--jobs", "4", "--job-cpus", "6", "--job-memory", "8"], aligned_cpu_ranges(4, 16),
         "CPU range 0-15 has unsupported width 16; need 6"),
    )
    for label, argv, ranges, reason in cases:
        with selftest_geometry(DEFAULT_JOB_GEOMETRY, ranges):
            status, stderr, reached = main_with_recorded_collaborators(["--pr", "1", *argv], clean)
        check(label, status == RC_REFUSED and f"act-ci: REFUSED: {reason}" in stderr and reached == [])
    for cpus in (6, 8):
        with selftest_geometry(DEFAULT_JOB_GEOMETRY, aligned_cpu_ranges(8, cpus)):
            status, stderr, reached = main_with_recorded_collaborators(
                ["--pr", "1", "--jobs", "8", "--job-cpus", str(cpus), "--job-memory", "4"], clean)
            chosen = JOB_GEOMETRY.get()
        check(f"--jobs 8 --job-cpus {cpus} --job-memory 4 on 8 ranges of {cpus} reaches its first collaborator "
              "with that geometry, which does not outlive the run",
              reached == ["validate_bootstrap_options"] and chosen == JobGeometry(8, cpus, 4)
              and JOB_GEOMETRY.get() == DEFAULT_JOB_GEOMETRY)



def docker_event_line(action: str, container_id: str, token: str) -> str:
    """One ``docker events --format '{{json .}}'`` line about a container whose owner label is `token`."""
    actor = {"ID": container_id, "Attributes": {DOCKER_OWNER_LABEL: token, "name": "act-job"}}
    return json.dumps({"Type": "container", "Action": action, "Actor": actor}) + "\n"











def selftest_job_cpu_record(tally: SelftestTally, docker: DockerFixture) -> None:
    """Audit initial placement, stop/restart ownership and actual illegal moves."""
    cpus: dict[str, str] = {}
    reads: list[str] = []
    def inspect(container: str) -> subprocess.CompletedProcess[str]:
        """Model only inspect; this collaborator cannot move a container."""
        reads.append(container)
        return (docker_completed([], stdout=cpus[container] + "\n") if container in cpus else
                docker_completed([], 1, stderr="No such container"))
    record = JobCpuRanges(docker.boundary, ("0-15", "16-31"), inspect)
    def event(action: str, name: str) -> None:
        """Deliver an owned event with an independently specified actual cpuset."""
        record.observe(docker_event_line(action, name * 64, docker.boundary.token))
    cpus["a" * 64] = "0-15"; event("create", "a"); event("die", "a")
    cpus["b" * 64] = "16-31"; event("create", "b"); event("start", "a")
    tally.check("two initial ranges stay disjoint across stop and restart", not record.problems
                and record.verified == 2 and record.most_at_once == 2 and len(record.held) == 2)
    cpus["c" * 64] = "0-15"; event("create", "c")
    tally.check("concurrent CPU sharing refuses", record.problems == ["job containers share CPU range 0-15"])
    record.problems.clear(); cpus.pop("c" * 64)
    cpus["a" * 64] = "16-31"; event("update", "a")
    tally.check("move after creation refuses", any("moved after creation" in p for p in record.problems))
    record.problems.clear(); cpus["a" * 64] = ""; event("start", "a")
    tally.check("unpinned start refuses", any("unbooked CPU" in p for p in record.problems))
    record.problems.clear(); cpus.pop("a" * 64); event("destroy", "a")
    cpus["c" * 64] = "0-15"; event("create", "c")
    tally.check("only removal releases range", not record.problems and len(record.held) == 2)
    before = len(reads)
    record.observe(docker_event_line("create", "d" * 64, "foreign")); record.observe("{}")
    tally.check("foreign and malformed events inspect nothing", len(reads) == before and len(record.problems) == 2)






class HeldEventPipe:
    """An event pipe whose lines arrive only once `after` is set, and which ends only once `contained` is set.

    A real ``docker events`` stream runs until its process group is killed,
    so a monitor that joins its reader before containment, or not at all,
    shows in `trail`: ``stream ended`` after containment, ``stream gave up``
    when containment never came.
    """

    def __init__(
        self, lines: Sequence[str], after: threading.Event, contained: threading.Event, trail: list[str]
    ) -> None:
        self.lines = list(lines)
        self.after = after
        self.contained = contained
        self.trail = trail
        self.closed = False

    def __iter__(self) -> Iterator[str]:
        """Each line once `after` is set, then the end once `contained` is."""
        self.after.wait(5)
        yield from self.lines
        self.trail.append("stream ended" if self.contained.wait(5) else "stream gave up")

    def close(self) -> None:
        """Close the stand-in pipe."""
        self.closed = True


class FakeEventStream:
    """A ``docker events`` stand-in: stdout replays fixed lines; poll() reports `exited`, None while running.

    With `after` set, stdout is a HeldEventPipe and runs until the monitor
    contains the stream. A `poll_error` is raised by every poll(). `trail`
    records, in order, what the stream and the monitor around it did, and
    `stderr` what the runner printed there while the monitor ran.
    """

    def __init__(
        self,
        lines: Sequence[str],
        exited: int | None = None,
        *,
        after: threading.Event | None = None,
        trail: list[str] | None = None,
        poll_error: Exception | None = None,
    ) -> None:
        self.contained = threading.Event()
        self.trail = trail if trail is not None else []
        self.stderr = ""
        self.stdout: io.StringIO | HeldEventPipe = (
            io.StringIO("".join(lines))
            if after is None
            else HeldEventPipe(lines, after, self.contained, self.trail)
        )
        self.pid = 424242
        self.returncode = exited
        self.poll_error = poll_error

    def poll(self) -> int | None:
        """The stand-in's exit status, or None while it is meant to be running."""
        if self.poll_error is not None:
            raise self.poll_error
        return self.returncode


def drive_job_cpu_monitor(
    docker: DockerFixture,
    ranges: Sequence[str],
    stream: FakeEventStream,
    body: Callable[[], None],
    *,
    reap_failure: Exception | None = None,
    read_seconds: float = 0.0,
) -> tuple[list[tuple[Sequence[str], dict[str, object]]], list[str], JobCpuRanges | None, str]:
    """Run job_cpu_range_monitor around `body` with a fake stream; (spawns, terminations, record, outcome).

    Reads go to a stand-in daemon that holds each container's
    cpuset; an inspection takes `read_seconds`. Containment ends the stream, then
    raises `reap_failure` if one is given, as a leader that cannot be reaped
    does. The stream's trail gets ``contained``, ``verified`` and, once the
    monitor has returned or raised, ``monitor exited``. The monitor runs
    under the runner's own signal handlers, so an interrupted body's outcome
    is ``exit <128 + signum>``, and the stream keeps what went to stderr.
    """
    spawns: list[tuple[Sequence[str], dict[str, object]]] = []
    terminations: list[str] = []
    moved: list[JobCpuRanges] = []
    order = stream.trail

    def popen(command: Sequence[str], **kwargs: object) -> FakeEventStream:
        """Record the spawn and hand back the fake stream."""
        spawns.append((command, kwargs))
        return stream

    def terminate(process: FakeEventStream, *, use_sudo: bool, primary: BaseException) -> None:
        """Record the containment walk the monitor asks for, end the stream, then fail if planted."""
        terminations.append(f"{process.pid}:{use_sudo}:{primary}")
        order.append("contained")
        process.contained.set()
        if reap_failure is not None:
            raise reap_failure

    def run_docker_stand_in(arguments: Sequence[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        """Answer an inspection after `read_seconds` with the container's cpuset."""
        if list(arguments[:2]) != ["container", "inspect"]:
            raise AssertionError("CPU audit attempted a Docker mutation")
        time.sleep(read_seconds)
        order.append("verified")
        return docker_completed(arguments, stdout=ranges[0] + "\n")

    def monitored() -> int:
        """The body inside the monitor, as execute_workflows runs act: in act's boundary's signal window.

        Leaving the monitor, where the Docker boundary's teardown would begin,
        appends ``pipe open`` and ``reader alive`` if either still is, then
        ``boundary teardown`` (#730).
        """
        try:
            with job_cpu_range_monitor(
                docker.boundary,
                ranges,
                context=docker.context,
                seams=ProcessSeams(popen=popen, terminate_group=terminate),
            ) as record:
                moved.append(record)
                held = signal.pthread_sigmask(signal.SIG_BLOCK, ())
                try:
                    signal.pthread_sigmask(signal.SIG_UNBLOCK, CLEANUP_SIGNALS)
                    body()
                finally:
                    signal.pthread_sigmask(signal.SIG_SETMASK, held)
        finally:
            if not stream.stdout.closed:
                order.append("pipe open")
            if any(thread.name == "act-ci-cpu-range-monitor" for thread in threading.enumerate()):
                order.append("reader alive")
            order.append("boundary teardown")
        return RC_OK

    outcome = "returned"
    stderr = io.StringIO()
    with mock.patch.multiple(
        sys.modules[__name__], run_docker=run_docker_stand_in, require_tool=fake_host_tool
    ), contextlib.redirect_stderr(stderr):
        try:
            status = run_with_cleanup_signals(monitored)
            if status != RC_OK:
                outcome = f"exit {status}"
        except Exception as exc:
            outcome = f"raised {exc}"
        order.append("monitor exited")
        for thread in threading.enumerate():
            if thread.name == "act-ci-cpu-range-monitor":
                thread.join(timeout=10)
    stream.stderr = stderr.getvalue()
    return spawns, terminations, (moved[0] if moved else None), outcome


def busy_reader_trail(
    docker: DockerFixture, body_failure: BaseException | None, reap_failure: Exception | None
) -> tuple[list[str], JobCpuRanges | None, str, FakeEventStream]:
    """(trail, record, outcome, stream) of a monitor whose reader is still inspecting a container when the body ends.

    The stream's only line comes once the body has ended, and its inspection takes
    a fifth of a second, so the reader is busy for the whole shutdown. A
    TerminationRequest body failure is delivered as its real signal, for the
    runner's handler to raise.
    """
    trail: list[str] = []
    body_done = threading.Event()
    line = docker_event_line("create", "a" * 64, docker.boundary.token)
    stream = FakeEventStream([line], after=body_done, trail=trail)

    def body() -> None:
        """End the body at once, then let the stream speak."""
        trail.append("body ended")
        body_done.set()
        if isinstance(body_failure, TerminationRequest):
            signal.raise_signal(body_failure.signum)
        if body_failure is not None:
            raise body_failure

    _spawns, _terminations, record, outcome = drive_job_cpu_monitor(
        docker, ("4-7",), stream, body, reap_failure=reap_failure, read_seconds=0.2
    )
    return trail, record, outcome, stream


def joined_before_exit(trail: Sequence[str]) -> bool:
    """Whether containment, inspection and stream completion preceded monitor exit."""
    return (
        "stream gave up" not in trail
        and trail[-1:] == ["monitor exited"]
        and {"contained", "verified", "stream ended"} <= set(trail)
        and trail.index("contained") < trail.index("stream ended") < trail.index("monitor exited")
        and trail.index("verified") < trail.index("monitor exited")
    )


def selftest_job_cpu_monitor(tally: SelftestTally, docker: DockerFixture) -> None:
    """Arms: the monitor streams only its own containers' events and is contained and joined on every exit."""
    check = tally.check
    token = docker.boundary.token
    lines = [docker_event_line("create", "a" * 64, token), docker_event_line("update", "a" * 64, token)]
    stream = FakeEventStream(lines)
    with mock.patch.object(time, "time", return_value=1_700_000_000.75):
        spawns, terminations, record, outcome = drive_job_cpu_monitor(
            docker, ("4-7",), stream, lambda: None
        )
    command, kwargs = spawns[0] if spawns else ([], {})
    tail = list(command[list(command).index("events"):]) if "events" in command else []
    check(
        "the monitor streams container events from a second before act, filtered to this "
        "boundary's owner label and the five actions it reads, in a session of its own",
        len(spawns) == 1
        and tail[:3] == ["events", "--since", "1699999999"]
        and tail[3:] == [
            "--format", "{{json .}}", "--filter", "type=container",
            "--filter", f"label={DOCKER_OWNER_LABEL}={token}",
            *(word for name in JOB_CPU_RANGE_EVENTS for word in ("--filter", f"event={name}")),
        ]
        and kwargs.get("start_new_session") is True
        and kwargs.get("stdout") == subprocess.PIPE,
    )
    check(
        "after its body the monitor walks the stream's group down the containment ladder once, "
        "joins its reader with every line applied, and closes the pipe",
        outcome == "returned"
        and terminations == ["424242:False:the CPU-range monitor is stopping"]
        and record is not None
        and record.verified == 1
        and record.problems == []
        and stream.stdout.closed,
    )
    def fail() -> None:
        """A body that fails the way an interrupted act boundary does."""
        raise RuntimeError("act boundary failed")

    _spawns, failed_terminations, _record, failed = drive_job_cpu_monitor(
        docker, ("4-7",), FakeEventStream(lines), fail
    )
    check(
        "a body that raises still has the stream contained before the exception reaches the "
        "Docker boundary",
        failed == "raised act boundary failed" and len(failed_terminations) == 1,
    )
    trail: list[str] = []
    poll_stream = FakeEventStream(
        lines[:1], after=threading.Event(), trail=trail, poll_error=OSError("wait failed")
    )
    poll_stream.stdout.after.set()  # type: ignore[union-attr]
    _spawns, poll_terminations, polled, poll_outcome = drive_job_cpu_monitor(
        docker, ("4-7",), poll_stream, lambda: None, read_seconds=0.2
    )
    check(
        "a stream whose poll fails is still contained once, its reader joined and its pipe "
        "closed, and the failed poll is a problem, not a verdict",
        poll_outcome == "returned"
        and len(poll_terminations) == 1
        and joined_before_exit(trail)
        and polled is not None
        and polled.problems == ["cannot tell whether the Docker event stream ended early: wait failed"]
        and poll_stream.stdout.closed,
    )
    _spawns, _terminations, early, _outcome = drive_job_cpu_monitor(
        docker, ("4-7",), FakeEventStream([], exited=1), lambda: None
    )
    check(
        "an event stream that ended before act is reported as a problem, not a verdict",
        early is not None
        and early.problems
        == [
            "the Docker event stream ended before act did (exit 1); "
            "later container placements were not observed"
        ],
    )
    none_spawned, none_terminated, empty, _outcome = drive_job_cpu_monitor(
        docker, (), FakeEventStream(lines), lambda: None
    )
    check(
        "a run without job ranges starts no monitor and inspects nothing",
        none_spawned == [] and none_terminated == [] and empty is not None and empty.verified == 0,
    )
    selftest_job_cpu_monitor_busy(tally, docker)
    selftest_job_cpu_monitor_failures(tally, docker)
    selftest_job_cpu_monitor_shutdown(tally, docker)
    selftest_job_cpu_monitor_masked(tally, docker)


def selftest_job_cpu_monitor_busy(tally: SelftestTally, docker: DockerFixture) -> None:
    """Arms: a reader still inspecting a container is joined before the monitor exits, however its body ends.

    The first failure wins: a body failure or an interrupt already
    propagating keeps its outcome, exit status and diagnostic when the
    cleanup fails as well, and the cleanup failure is printed beside it.
    """
    check = tally.check
    busy, busy_record, busy_outcome, busy_stream = busy_reader_trail(docker, None, None)
    check(
        "a reader still inspecting a container when the body returns is joined, its inspection finished "
        "and the stream ended by containment, before the monitor lets the Docker boundary unwind",
        busy_outcome == "returned"
        and joined_before_exit(busy)
        and busy_record is not None
        and busy_record.verified == 1
        and busy_stream.stdout.closed
        and busy_stream.stderr == "",
    )
    reap = Refusal("cannot reap interrupted host process leader")
    beside = (
        "act-ci: CPU-range monitor cleanup also failed: Refusal: cannot reap interrupted host "
        "process leader\n"
    )
    reaped, reaped_record, reaped_outcome, reaped_stream = busy_reader_trail(docker, None, reap)
    check(
        "a containment whose leader reap fails still has the busy reader joined and the pipe "
        "closed before the monitor exits, and with no earlier failure the reap failure is what "
        "it raises",
        reaped_outcome == "raised cannot reap interrupted host process leader"
        and joined_before_exit(reaped)
        and reaped_record is not None
        and reaped_record.verified == 1
        and reaped_stream.stdout.closed
        and reaped_stream.stderr == "",
    )
    both, both_record, both_outcome, both_stream = busy_reader_trail(
        docker, RuntimeError("act boundary failed"), reap
    )
    check(
        "a body that raises and a reap that fails together still join the busy reader first; "
        "the body's failure is what the monitor raises, and the reap failure is printed beside it",
        both_outcome == "raised act boundary failed"
        and joined_before_exit(both)
        and both_record is not None
        and both_record.verified == 1
        and both_stream.stdout.closed
        and both_stream.stderr == beside,
    )
    signalled, _signalled_record, signalled_outcome, signalled_stream = busy_reader_trail(
        docker, TerminationRequest(signal.SIGTERM), None
    )
    check(
        "a body ended by a termination signal still joins the busy reader before the signal "
        "reaches the Docker boundary, and the runner exits 143 after cleanup",
        signalled_outcome == "exit 143"
        and joined_before_exit(signalled)
        and signalled_stream.stderr == "act-ci: interrupted by SIGTERM after cleanup\n",
    )
    for signum in CLEANUP_SIGNALS:
        name = signal.Signals(signum).name
        trail, record, outcome, stream = busy_reader_trail(docker, TerminationRequest(signum), reap)
        check(
            f"a {name} that ends the body, then a reap that fails, still joins the busy reader "
            f"first; the runner exits {128 + signum} with its interrupt diagnostic, and the reap "
            "failure is printed beside it",
            outcome == f"exit {128 + signum}"
            and joined_before_exit(trail)
            and record is not None
            and record.verified == 1
            and stream.stdout.closed
            and stream.stderr == beside + f"act-ci: interrupted by {name} after cleanup\n",
        )


class FlakyJoinReader:
    """A reader thread whose first join raises, as a failed join would, though the thread runs on.

    The thread runs until `release` is set, which only a retried join does,
    so it is still running after the pause that follows the failed join.
    """

    def __init__(self, thread: threading.Thread, release: threading.Event) -> None:
        self.thread = thread
        self.ident = thread.ident
        self.release = release
        self.joins = 0

    def join(self, timeout: float | None = None) -> None:
        """Raise on the first call; release and join the thread on every later one."""
        self.joins += 1
        if self.joins == 1:
            raise RuntimeError("join interrupted")
        self.release.set()
        self.thread.join(timeout)

    def is_alive(self) -> bool:
        """Whether the thread underneath still runs."""
        return self.thread.is_alive()


def held_reader(finished: list[str]) -> tuple[threading.Thread, threading.Event]:
    """A started stand-in reader that runs until its event is set, then appends ``reader ended`` to `finished`.

    The wait is bounded, so a regression that abandons the reader cannot
    hang the self-test.
    """
    release = threading.Event()
    thread = threading.Thread(
        target=lambda: (release.wait(10), finished.append("reader ended")), daemon=True
    )
    thread.start()
    return thread, release


def stop_with_flaky_join(
    docker: DockerFixture, terminate: Callable[..., None], primary: BaseException | None
) -> tuple[str, list[str], list[str], bool]:
    """(raised, reader trail when it raised or returned, cleanup lines printed, pipe closed) of a stop.

    stop_job_cpu_range_monitor runs with `terminate` as its containment,
    `primary` as the failure already propagating, and a reader whose first
    join fails while it runs on.
    """
    finished: list[str] = []
    worker, release = held_reader(finished)
    stream = FakeEventStream([])
    record = JobCpuRanges(docker.boundary, ("4-7",),
                          lambda *_args: docker_completed([]))
    stderr = io.StringIO()
    raised = ""
    try:
        with contextlib.redirect_stderr(stderr):
            stop_job_cpu_range_monitor(
                stream,  # type: ignore[arg-type]
                FlakyJoinReader(worker, release),  # type: ignore[arg-type]
                record,
                context=docker.context,
                seams=ProcessSeams(terminate_group=terminate),
                primary=primary,
            )
    except RuntimeError as exc:
        raised = f"{type(exc).__name__}: {exc}"
    ended = list(finished)
    release.set()
    worker.join()
    printed = [line for line in stderr.getvalue().splitlines() if "cleanup also failed" in line]
    return raised, ended, printed, stream.stdout.closed


class ReleaseOnHold(io.StringIO):
    """A stderr stand-in that sets `release` once the containment hold has been printed to it."""

    def __init__(self, release: threading.Event) -> None:
        super().__init__()
        self.release = release

    def write(self, text: str) -> int:
        """Keep `text`; release the held reader once the hold line is in."""
        written = super().write(text)
        if "containment hold" in self.getvalue():
            self.release.set()
        return written


class UnreadablePipe:
    """An event pipe whose read fails, as a reader crash does."""

    def __iter__(self) -> Iterator[str]:
        """Fail the read."""
        raise OSError("read failed")


def selftest_job_cpu_monitor_shutdown(tally: SelftestTally, docker: DockerFixture) -> None:
    """Arms: a failed or overlong join still waits for the reader, the first failure wins, and stop runs masked."""
    check = tally.check

    def contained(*_args: object, **_kwargs: object) -> None:
        """A containment that succeeds."""

    def reap_fails(*_args: object, **_kwargs: object) -> None:
        """A containment whose leader reap fails."""
        raise Refusal("cannot reap interrupted host process leader")

    reap_line = (
        "act-ci: CPU-range monitor cleanup also failed: Refusal: cannot reap interrupted host "
        "process leader"
    )
    join_line = "act-ci: CPU-range monitor cleanup also failed: RuntimeError: join interrupted"
    raised, ended, printed, closed = stop_with_flaky_join(docker, contained, None)
    check(
        "a reader join that fails is retried while the reader still runs after the pause, and "
        "the join failure is raised only once the reader has ended, with the pipe closed",
        raised == "RuntimeError: join interrupted"
        and ended == ["reader ended"]
        and printed == []
        and closed,
    )
    raised, ended, printed, closed = stop_with_flaky_join(docker, reap_fails, None)
    check(
        "with no failure already propagating, a reap failure and then a join failure raise the "
        "first, the reap's, once the reader has ended, and print the join failure beside it",
        raised == "Refusal: cannot reap interrupted host process leader"
        and ended == ["reader ended"]
        and printed == [join_line]
        and closed,
    )
    raised, ended, printed, closed = stop_with_flaky_join(
        docker, reap_fails, TerminationRequest(signal.SIGTERM)
    )
    check(
        "with an interrupt already propagating, the same reap and join failures leave it to "
        "propagate once the reader has ended, and both are printed beside it, in order",
        raised == "" and ended == ["reader ended"] and printed == [reap_line, join_line] and closed,
    )
    finished: list[str] = []
    worker, release = held_reader(finished)
    record = JobCpuRanges(docker.boundary, ("4-7",),
                          lambda *_args: docker_completed([]))
    hold = ReleaseOnHold(release)
    with mock.patch.multiple(
        sys.modules[__name__], DOCKER_COMMAND_TIMEOUT=0.05 - 10
    ), contextlib.redirect_stderr(hold):
        held = join_job_cpu_reader(worker, record, 424242)
    alive_at_return = worker.is_alive()
    release.set()
    worker.join()
    check(
        "a reader still running when its bounded wait (patched to 0.05 s) expires is held for, "
        "not abandoned: the hold is printed and recorded, and the join returns only once the "
        "reader has ended",
        held is None
        and not alive_at_return
        and finished == ["reader ended"]
        and record.problems == ["the CPU-range monitor survived its bounded shutdown"]
        and hold.getvalue()
        == "act-ci: containment hold for the CPU-range monitor's reader (event stream process "
        "group 424242); Docker teardown is paused until it ends\n",
    )
    masks: list[bool] = []

    def masked(*_args: object, **_kwargs: object) -> None:
        """Record whether the cleanup signals are blocked while containment runs."""
        masks.append(set(CLEANUP_SIGNALS) <= signal.pthread_sigmask(signal.SIG_BLOCK, []))

    previous = signal.pthread_sigmask(signal.SIG_UNBLOCK, CLEANUP_SIGNALS)
    try:
        stop_job_cpu_range_monitor(
            FakeEventStream([]),  # type: ignore[arg-type]
            None,
            record,
            context=docker.context,
            seams=ProcessSeams(terminate_group=masked),
        )
    finally:
        signal.pthread_sigmask(signal.SIG_SETMASK, previous)
    crashed = JobCpuRanges(docker.boundary, ("4-7",),
                           lambda *_args: docker_completed([]))
    unreadable = FakeEventStream([])
    unreadable.stdout = UnreadablePipe()  # type: ignore[assignment]
    read_job_cpu_events(unreadable, crashed)  # type: ignore[arg-type]
    check(
        "the stream's containment runs with the cleanup signals blocked, and a reader whose read "
        "fails records the failure as a problem rather than raising it",
        masks == [True]
        and crashed.problems == ["the CPU-range monitor stopped reading events: read failed"],
    )


def contained_before_teardown(trail: Sequence[str]) -> bool:
    """Whether containment, inspection, stream completion and pipe close preceded teardown (#730)."""
    return (
        "boundary teardown" in trail
        and {"contained", "verified", "stream ended"} <= set(trail)
        and trail.index("contained") < trail.index("stream ended") < trail.index("boundary teardown")
        and trail.index("verified") < trail.index("boundary teardown")
        and "pipe open" not in trail
        and "reader alive" not in trail
    )


class SignalAtStep:
    """A tracer from the body's last line through the call releasing the monitor's signal mask (#730).

    Once `armed`, it records each line the main thread runs there as
    ``file:function:line``, and delivers `signum` at step `at`: an index into
    those lines, or the first line with that label. ``None`` only records.
    The signal goes to the main thread, or with `process_wide` to the whole
    process, where any thread that does not block it could take it.
    """

    def __init__(self, signum: int, at: int | str | None, process_wide: bool = False) -> None:
        self.signum = signum
        self.at = at
        self.process_wide = process_wide
        self.armed = False
        self.steps: list[str] = []
        self.delivered = ""

    def __call__(self, frame: object, event: str, _arg: object) -> SignalAtStep:
        """Record each line through the native unmask call, including context-manager and join internals."""
        if not self.armed:
            return self
        code = frame.f_code  # type: ignore[attr-defined]
        if event == "line":
            lineno = frame.f_lineno  # type: ignore[attr-defined]
            label = f"{pathlib.Path(code.co_filename).name}:{code.co_name}:{lineno}"
            self.steps.append(label)
            if self.at in (len(self.steps) - 1, label):
                self.at = None
                self.delivered = label
                if self.process_wide:
                    os.kill(os.getpid(), self.signum)
                else:
                    signal.raise_signal(self.signum)
            caller = frame.f_back  # type: ignore[attr-defined]
            if code.co_name == "pthread_sigmask" and caller is not None and caller.f_code.co_name == "delivered_after":
                # This line calls the native unmask operation. Later lines
                # convert its result after the protected section has ended.
                self.armed = False
        return self


def signal_at_step(
    docker: DockerFixture,
    tracer: SignalAtStep,
    *,
    body_failure: Exception | None = None,
    reap_failure: Exception | None = None,
) -> tuple[list[str], JobCpuRanges | None, str, FakeEventStream, set[int]]:
    """The trail, record, outcome, stream and cleanup signals left blocked or pending under `tracer` (#730).

    The stream's only line comes once containment has begun, so the reader
    is still inspecting a container while the monitor joins it, at every step.
    The body arms the tracer as its last act, then raises `body_failure` if
    one is given.
    """
    trail: list[str] = []
    stream = FakeEventStream([], trail=trail)
    line = docker_event_line("create", "a" * 64, docker.boundary.token)
    stream.stdout = HeldEventPipe([line], stream.contained, stream.contained, trail)

    def body() -> None:
        """End the body and arm the tracer."""
        trail.append("body ended")
        tracer.armed = True
        if body_failure is not None:
            raise body_failure

    mask = signal.pthread_sigmask(signal.SIG_BLOCK, ())
    previous = sys.gettrace()
    sys.settrace(tracer)
    try:
        _spawns, _terminations, record, outcome = drive_job_cpu_monitor(
            docker, ("4-7",), stream, body, reap_failure=reap_failure, read_seconds=0.05
        )
    finally:
        sys.settrace(previous)
    blocked = set(CLEANUP_SIGNALS) & (signal.pthread_sigmask(signal.SIG_BLOCK, ()) - mask)
    return trail, record, outcome, stream, blocked | settle_cleanup_signals(mask)


def settle_cleanup_signals(mask: Iterable[int]) -> set[int]:
    """The cleanup signals left pending, which it consumes before it restores `mask` (#730).

    A regression that leaves one held must fail its own arm, not reach a later one.
    """
    signal.pthread_sigmask(signal.SIG_BLOCK, CLEANUP_SIGNALS)
    pending = set(CLEANUP_SIGNALS) & signal.sigpending()
    while signal.sigtimedwait(CLEANUP_SIGNALS, 0) is not None:
        pass
    signal.pthread_sigmask(signal.SIG_SETMASK, mask)
    return pending


def monitor_cleanup_entry() -> str:
    """The label of the first statement in job_cpu_range_monitor's outer ``finally``: R633-4's delivery point (#730)."""
    source = pathlib.Path(__file__).read_text(encoding="utf-8")
    monitor = next(
        node
        for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef) and node.name == "job_cpu_range_monitor"
    )
    outer = next(node for node in monitor.body if isinstance(node, ast.Try) and node.finalbody)
    return f"{pathlib.Path(__file__).name}:job_cpu_range_monitor:{outer.finalbody[0].lineno}"


def selftest_job_cpu_monitor_masked(tally: SelftestTally, docker: DockerFixture) -> None:
    """Arms: no step from the body's end to the monitor's exit lets a first signal skip its cleanup (#730).

    Each run has a busy reader. It passes when the stream was contained, the
    inspection finished and the stream ended before the boundary's teardown would
    begin, with the pipe closed and no reader left, the runner exits
    128 + the signal with its interrupt diagnostic, and no cleanup signal is
    left blocked or pending.
    """
    check = tally.check
    entry = monitor_cleanup_entry()

    def conventional(signum: int, run: tuple[list[str], JobCpuRanges | None, str, FakeEventStream, set[int]]) -> bool:
        """Whether `run` ended as a first `signum` must, whatever step it arrived at."""
        trail, record, outcome, stream, left = run
        name = signal.Signals(signum).name
        return (
            outcome == f"exit {128 + signum}"
            and contained_before_teardown(trail)
            and record is not None
            and record.verified == 1
            and stream.stderr == f"act-ci: interrupted by {name} after cleanup\n"
            and not left
        )

    for signum in CLEANUP_SIGNALS:
        name = signal.Signals(signum).name
        check(
            f"a first {name} at the monitor's cleanup entry ({entry}, R633-4's point) waits for "
            f"the containment, the busy reader's join and the pipe close, then exits {128 + signum}",
            conventional(signum, signal_at_step(docker, SignalAtStep(signum, entry))),
        )
    recorder = SignalAtStep(signal.SIGTERM, None)
    signal_at_step(docker, recorder)
    steps = recorder.steps
    missed: list[str] = []
    for index, step in enumerate(steps):
        signum = CLEANUP_SIGNALS[index % len(CLEANUP_SIGNALS)]
        for process_wide in (False, True):
            tracer = SignalAtStep(signum, index, process_wide)
            if not conventional(signum, signal_at_step(docker, tracer)) or tracer.delivered != step:
                missed.append(f"{step} ({signal.Signals(signum).name}, process-wide {process_wide})")
                break
        if missed:
            break
    for miss in missed:
        print(f"    missed: {miss}")
    landmarks = (
        entry,
        "contextlib.py:__exit__:",
        ":stop_job_cpu_range_monitor:",
        ":join_job_cpu_reader:",
        ":delivered_after:",
    )
    check(
        f"a first signal at each of the {len(steps)} steps from the body's end through the mask's release, "
        "sent to the main thread and to the whole process, waits for the containment, the reader's "
        "join and the pipe close, and exits 128 + the signal; the steps include contextlib's exit, the "
        "cleanup entry, stop_job_cpu_range_monitor, the reader join and the release",
        not missed and all(any(mark in step for step in steps) for mark in landmarks),
    )
    reap = Refusal("cannot reap interrupted host process leader")
    trail, record, outcome, stream, left = signal_at_step(
        docker, SignalAtStep(signal.SIGTERM, entry), reap_failure=reap
    )
    check(
        "a first SIGTERM held at the cleanup entry, then a reap that fails: the busy reader is joined "
        "first, the runner exits 143 with its interrupt diagnostic, and the reap failure is printed "
        "beside it, as for a SIGTERM that ends the body",
        outcome == "exit 143"
        and contained_before_teardown(trail)
        and stream.stderr
        == "act-ci: CPU-range monitor cleanup also failed: Refusal: cannot reap interrupted host process "
        "leader\nact-ci: interrupted by SIGTERM after cleanup\n"
        and not left,
    )
    trail, record, outcome, stream, left = signal_at_step(
        docker, SignalAtStep(signal.SIGTERM, entry), body_failure=RuntimeError("act boundary failed")
    )
    check(
        "a body failure, then a first SIGTERM held at the cleanup entry: the busy reader is joined "
        "first, the body's failure is what the monitor raises, and the signal is printed beside it",
        outcome == "raised act boundary failed"
        and contained_before_teardown(trail)
        and stream.stderr
        == "act-ci: CPU-range monitor cleanup was interrupted (TerminationRequest: SIGTERM); the "
        "failure already propagating is kept\n"
        and not left,
    )


def selftest_job_cpu_monitor_failures(tally: SelftestTally, docker: DockerFixture) -> None:
    """Arms: the monitor's start failures contain what started."""
    check = tally.check
    lines = [docker_event_line("create", "a" * 64, docker.boundary.token)]

    def no_popen(*_args: object, **_kwargs: object) -> FakeEventStream:
        """A stream that cannot start."""
        raise OSError("no docker")

    with mock.patch.multiple(sys.modules[__name__], require_tool=fake_host_tool):
        unstarted = refusal_text(
            lambda: job_cpu_range_monitor(
                docker.boundary,
                ("4-7",),
                context=docker.context,
                seams=ProcessSeams(popen=no_popen),
            ).__enter__()
        )
    stream = FakeEventStream(lines)
    terminations: list[str] = []

    def contain(process: FakeEventStream, **_kwargs: object) -> None:
        """Record the containment walk."""
        terminations.append(str(process.pid))

    def no_thread(_thread: threading.Thread, description: str) -> None:
        """A reader thread that cannot start."""
        raise Refusal(f"cannot start {description}")

    with mock.patch.multiple(
        sys.modules[__name__], require_tool=fake_host_tool, start_cleanup_thread_or_refuse=no_thread
    ):
        threadless = refusal_text(
            lambda: job_cpu_range_monitor(
                docker.boundary,
                ("4-7",),
                context=docker.context,
                seams=ProcessSeams(popen=lambda *_args, **_kwargs: stream, terminate_group=contain),
            ).__enter__()
        )
    check(
        "a stream that cannot start is a Refusal with nothing to contain; a reader that cannot "
        "start still has the started stream contained and its pipe closed",
        unstarted == "cannot start the CPU-range monitor: no docker"
        and threadless == "cannot start CPU-range monitor"
        and terminations == ["424242"]
        and stream.stdout.closed,
    )


def selftest_act_command_refusals(tally: SelftestTally, docker: DockerFixture) -> None:
    """Arms: an unfit port or boundary cannot produce an act command."""
    refused = tally.refused
    selftest_boundary = docker.boundary
    first = docker.layout
    allocated_port = docker.port
    refused(
        "a boundary without a job-volume lease cannot build an act command",
        lambda: build_act_command(
            ["act"],
            "rtl-full",
            first,
            allocated_port,
            replace(selftest_boundary, job_volume_prefixes=()),
        ),
    )
    refused(
        "artifact-server port zero is refused rather than advertised",
        lambda: build_act_command(
            ["act"], "docs", first, 0, selftest_boundary
        ),
    )
    refused(
        "a missing bridge gateway cannot produce an act command",
        lambda: build_act_command(
            ["act"],
            "docs",
            first,
            allocated_port,
            replace(selftest_boundary, gateway=None),
        ),
    )
    refused(
        "a boundary without an exclusive tool cache cannot run act",
        lambda: build_act_command(
            ["act"],
            "docs",
            first,
            allocated_port,
            replace(selftest_boundary, toolcache_owned=False),
        ),
    )
    refused(
        "a boundary with an unseeded tool cache cannot run act",
        lambda: build_act_command(
            ["act"],
            "docs",
            first,
            allocated_port,
            replace(selftest_boundary, toolcache_seeded=False),
        ),
    )


ACTION_FIXTURE_WORKFLOW = (
    "name: actions\non: push\njobs:\n  use:\n    runs-on: ubuntu-24.04\n"
    "    steps:\n      - uses: actions/checkout@v4\n      - uses: actions/cache@v4\n"
    "      - uses: actions/checkout@v4\n"
)


def recording_git(calls: list[tuple[list[str], object]]) -> Callable[..., str]:
    """A git stand-in that appends (argv, env) to `calls` and answers every rev-parse with one SHA."""

    def run(command: Sequence[str], **kwargs: object) -> str:
        """Record the call; a rev-parse resolves, everything else succeeds silently."""
        calls.append((list(command), kwargs.get("env")))
        return "c" * 40 if "rev-parse" in command else ""

    return run


def selftest_action_materialisation(tally: SelftestTally, docker: DockerFixture) -> None:
    """Arms: the collector, act's directory naming, the resolve order, and the credential-free clone argv."""
    check = tally.check
    refused = tally.refused
    first = docker.layout
    fixture_root = first.temporary / "action-fixture"
    fixture_root.mkdir()
    (fixture_root / "mixed.yml").write_text(
        "name: mixed\non: push\njobs:\n"
        "  one:\n    runs-on: ubuntu-24.04\n    steps:\n"
        "      - uses: owner/repo@v1\n      - uses: owner/repo/sub@v1\n"
        "      - uses: ./local\n      - uses: docker://alpine:3.20\n      - run: true\n"
        "  two:\n    runs-on: ubuntu-24.04\n    steps:\n"
        "      - uses: owner/repo@v1\n      - uses: actions/cache@v4\n",
        encoding="utf-8",
    )
    collected = collect_workflow_actions(fixture_root, ("mixed.yml",))
    check(
        "the collector yields each remote action once, sorted, skipping local and "
        "docker:// steps",
        tuple(action.spec for action in collected)
        == ("actions/cache@v4", "owner/repo/sub@v1", "owner/repo@v1"),
    )
    cache = collected[0]
    check(
        "an action is cloned into the directory act 0.2.89 derives from its uses: "
        "string, from act's exact clone URL",
        action_cache_directory(first, cache) == first.action_cache / "actions-cache@v4"
        and action_cache_directory(first, collected[1])
        == first.action_cache / "owner-repo-sub@v1"
        and cache.clone_url == "https://github.com/actions/cache",
    )
    refused(
        "a uses: string that is neither local, docker://, nor owner/repo@ref is refused",
        lambda: parse_action_reference("actions/cache"),
    )
    calls: list[tuple[list[str], object]] = []
    commit = materialize_action(first, cache, recording_git(calls))
    argv = [command for command, _env in calls]
    directory = str(first.action_cache / "actions-cache@v4")
    check(
        "the clone is a full credential-free HTTPS clone, a tag-first resolve, then "
        "a detached checkout of the resolved SHA",
        len(argv) == 3
        and argv[0][-4:] == ["clone", "--quiet", "https://github.com/actions/cache", directory]
        and argv[1][-1] == "refs/tags/v4^{commit}"
        and argv[2][-4:] == ["checkout", "--quiet", "--detach", "c" * 40]
        and commit == "c" * 40,
    )
    expected_env = git_environment(first.home)
    check(
        "every action git call runs with the runner's no-prompt, no-helper, "
        "HTTPS-only environment and no token",
        all(env == expected_env for _command, env in calls)
        and expected_env["GIT_TERMINAL_PROMPT"] == "0"
        and expected_env["GIT_ASKPASS"] == os.devnull
        and not any("TOKEN" in key for key in expected_env)
        and all(
            "credential.helper=" in command and "protocol.allow=never" in command
            for command in argv
        ),
    )
    attempts: list[str] = []

    def branch_only_git(command: Sequence[str], **_kwargs: object) -> str:
        """Resolve only the origin-branch candidate, recording each attempt."""
        attempts.append(command[-1])
        if command[-1].startswith("refs/remotes/origin/"):
            return "d" * 40
        raise Refusal("resolve failed")

    check(
        "a ref is resolved the way act duck-types it: tag, then origin branch, then SHA",
        resolve_action_commit(
            first.action_cache / "x", cache, home=first.home, run_git=branch_only_git
        )
        == "d" * 40
        and attempts == ["refs/tags/v4^{commit}", "refs/remotes/origin/v4^{commit}"],
    )

    def failing_git(command: Sequence[str], **kwargs: object) -> str:
        """Fail every call the way capture reports a nonzero git exit."""
        raise Refusal(f"{kwargs.get('description')} failed: fatal: repository not found")

    try:
        materialize_action(first, cache, failing_git)
    except Refusal as exc:
        clone_refusal: str | None = str(exc)
    else:
        clone_refusal = None
    check(
        "a failing clone is a Refusal naming the action",
        clone_refusal is not None and "actions/cache@v4" in clone_refusal,
    )


def selftest_action_plan(tally: SelftestTally, docker: DockerFixture) -> None:
    """Arms: dry-run prints the plan and clones nothing; the audited set is re-checked; the real git default."""
    check = tally.check
    first = docker.layout
    workflow_path = first.checkout / WORKFLOWS["docs"]
    workflow_path.parent.mkdir(parents=True, exist_ok=True)
    workflow_path.write_text(ACTION_FIXTURE_WORKFLOW, encoding="utf-8")
    calls: list[tuple[list[str], object]] = []
    plan = io.StringIO()
    with contextlib.redirect_stdout(plan):
        planned = materialize_workflow_actions(
            first, ("docs",), dry_run=True, run_git=recording_git(calls)
        )
    check(
        "dry-run prints the planned action set and clones nothing",
        tuple(action.spec for action in planned) == ("actions/cache@v4", "actions/checkout@v4")
        and not calls
        and "act-ci: action actions/cache@v4 planned at" in plan.getvalue()
        and "act-ci: action actions/checkout@v4 planned at" in plan.getvalue(),
    )
    workflow_path.write_text(
        ACTION_FIXTURE_WORKFLOW + "      - uses: example/setup@v1\n", encoding="utf-8"
    )
    tally.refused(
        "the materialiser re-checks each action against the audited set rather than "
        "inheriting the sandbox scan's position in the sequence",
        lambda: materialize_workflow_actions(
            first, ("docs",), dry_run=False, run_git=recording_git(calls)
        ),
    )
    check(
        "and that refusal reaches git for nothing",
        not calls,
    )
    check(
        "the materialiser defaults to the real tracked capture boundary",
        materialize_workflow_actions.__kwdefaults__ == {"run_git": capture},
    )
    workflow_path.unlink()


@dataclass(frozen=True)
class ActionDrive:
    """What one faked full validation run recorded: the call order, its result, and the layout it used."""

    events: list[str]
    rc: int | None
    error: Exception | None
    layout: RunLayout | None


def drive_validation_with_actions(
    resolved: ValidatedRun,
    shipping_root: pathlib.Path,
    run_git: Callable[..., str],
) -> ActionDrive:
    """Run the full, non-dry validation path with Git, Docker, and act faked; the recorded call order."""
    events: list[str] = []
    layouts: list[RunLayout] = []
    real_materialize = materialize_workflow_actions

    def materialize_for_actions(_run: ValidatedRun, layout: RunLayout) -> None:
        """A checkout stand-in carrying the two selected workflows, each using both actions."""
        layouts.append(layout)
        for workflow in ("docs", "elaborate"):
            path = layout.checkout / WORKFLOWS[workflow]
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(ACTION_FIXTURE_WORKFLOW, encoding="utf-8")

    @contextlib.contextmanager
    def recording_boundary(
        planned: DockerBoundary, **_kwargs: object
    ) -> Iterator[DockerBoundary]:
        """A boundary stand-in that records its entry and yields a populated boundary."""
        events.append("boundary")
        yield replace(
            planned,
            network_id="a" * 64,
            gateway="172.18.0.1",
            toolcache_owned=True,
            toolcache_seeded=True,
        )

    def act_for_actions(_command: Sequence[str], **_kwargs: object) -> int:
        """An act stand-in that records the launch and passes."""
        events.append("act")
        return 0

    def materialize_with_fake_git(
        layout: RunLayout, workflows: Sequence[str], **kwargs: object
    ) -> tuple[RemoteAction, ...]:
        """The real materialiser, recorded, with the fake git in place of capture."""
        events.append("materialise")
        return real_materialize(layout, workflows, run_git=run_git, **kwargs)  # type: ignore[arg-type]

    rc: int | None = None
    error: Exception | None = None
    with mock.patch.multiple(
        sys.modules[__name__],
        materialize_remote_head=materialize_for_actions,
        validate_checkout=lambda *_args, **_kwargs: None,
        validate_workflow_sandbox=lambda *_args, **_kwargs: None,
        initialize_required_submodules=lambda *_args, **_kwargs: None,
        require_live_pull_request=lambda *_args, **_kwargs: None,
        require_runtime=lambda *_args, **_kwargs: ["/trusted/act"],
        inspect_docker_boundary=lambda *_args, **_kwargs: None,
        temporary_docker_boundary=recording_boundary,
        allocate_tcp_port=lambda: 43211,
        execute_act_boundary=act_for_actions,
        job_cpu_range_monitor=cpu_range_monitor_stand_in([]),
        cleanup_owned_containers=lambda *_args, **_kwargs: 0,
        cleanup_act_job_volumes=lambda *_args, **_kwargs: [],
        materialize_workflow_actions=materialize_with_fake_git,
    ), mock.patch.object(os, "cpu_count", return_value=512):
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                rc = run_validation(
                    resolved,
                    ("docs", "elaborate"),
                    shipping_root,
                    launch=LaunchOptions("/trusted/act", use_sudo=False, dry_run=False),
                )
        except Exception as exc:  # the result is graded by the caller
            error = exc
    return ActionDrive(events, rc, error, layouts[0] if layouts else None)


def selftest_action_launch_order(
    tally: SelftestTally, resolved: ValidatedRun, shipping_root: pathlib.Path
) -> None:
    """Arms: one population before the boundary and the first act launch; a failed clone launches nothing."""
    check = tally.check
    calls: list[tuple[list[str], object]] = []
    drive = drive_validation_with_actions(resolved, shipping_root, recording_git(calls))
    clones = [command[-2] for command, _env in calls if "clone" in command]
    check(
        "the action cache is populated exactly once per run, before the Docker "
        "boundary exists and before the first act launch",
        drive.error is None
        and drive.rc == RC_OK
        and drive.events == ["materialise", "boundary", "act"],
    )
    check(
        "two workflows sharing two actions produce one clone each, in sorted order",
        clones == ["https://github.com/actions/cache", "https://github.com/actions/checkout"],
    )
    check(
        "the clones in the real sequence carry the run's own credential-free git "
        "environment",
        drive.layout is not None
        and bool(calls)
        and all(env == git_environment(drive.layout.home) for _command, env in calls),
    )

    def failing_clone(command: Sequence[str], **kwargs: object) -> str:
        """Fail the clone the way capture reports it; resolve nothing else."""
        raise Refusal(f"{kwargs.get('description')} failed: fatal: could not read from remote")

    failed = drive_validation_with_actions(resolved, shipping_root, failing_clone)
    check(
        "a failing clone refuses the run naming the action, before any boundary or act "
        "launch",
        isinstance(failed.error, Refusal)
        and "actions/cache@v4" in str(failed.error)
        and failed.events == ["materialise"],
    )


def selftest_boundary_plants(tally: SelftestTally, docker: DockerFixture) -> None:
    """Arms: plants and silent recorders, plant-free runner environments, and an admissible probe workflow."""
    check = tally.check
    first = docker.layout
    root = first.temporary / "boundary-plants"
    root.mkdir()
    plants = plant_boundary_secrets(root, (3128, 8080))
    environment = plants.environment()
    direct = plants.environment(proxied=False)
    files = (".netrc", ".git-credentials", ".config/gh/hosts.yml", ".docker/config.json")
    check(
        "the plants occupy every operator-environment name the boundary must withhold, each "
        "credential file carries the planted token, and both recorders are executable and silent",
        all(name in environment for name in PLANTED_ENVIRONMENT_NAMES)
        and not any(name.lower().endswith("_proxy") for name in direct)
        and environment["HTTPS_PROXY"] == plants.proxy_url == environment["all_proxy"]
        and all(plants.token in (plants.home / name).read_text(encoding="utf-8") for name in files)
        and str(plants.home / "planted-credential-helper")
        in (plants.home / ".gitconfig").read_text(encoding="utf-8")
        and all(
            os.access(plants.home / name, os.X_OK) for name in ("planted-credential-helper", "planted-ssh")
        )
        and not recorder_activity(plants, "fixture"),
    )
    runner_environments = (git_environment(first.home), controlled_act_environment(first))
    prefix = " ".join(isolated_command_prefix("/trusted/act", True, controlled_act_environment(first)))
    check(
        "no plant reaches the runner's git environment, act's environment, or the sudo prefix "
        "by construction",
        all(
            name not in built and built["HOME"] != str(plants.home)
            for built in runner_environments
            for name in PLANTED_ENVIRONMENT_NAMES
        )
        and plants.token not in prefix
        and str(plants.home) not in prefix,
    )
    fixture_root = first.temporary / "boundary-probe-fixture"
    for path, contents in boundary_probe_sources(plants).items():
        (fixture_root / path).parent.mkdir(parents=True, exist_ok=True)
        (fixture_root / path).write_text(contents, encoding="utf-8")
    WORKFLOWS[BOUNDARY_PROBE_WORKFLOW] = BOUNDARY_PROBE_PATH
    try:
        validate_workflow_sandbox(fixture_root, (BOUNDARY_PROBE_WORKFLOW,))
        scope = workflow_job_volume_scope(fixture_root, (BOUNDARY_PROBE_WORKFLOW,))
    finally:
        WORKFLOWS.pop(BOUNDARY_PROBE_WORKFLOW, None)
    text = boundary_probe_sources(plants)[BOUNDARY_PROBE_PATH]
    check(
        "the probe workflow passes the trusted sandbox, leases its own job-volume prefix, maps the "
        "token secret, reports every check in both states, and carries no plant but the token marker",
        scope == {BOUNDARY_PROBE_WORKFLOW: "act-boundary-probe-selftest-"}
        and "PROBE_TOKEN: ${{ secrets.GITHUB_TOKEN }}" in text
        and all(f"report {name} visible" in text and f"report {name} absent" in text for name in BOUNDARY_PROBE_NAMES)
        and f"/dev/tcp/127.0.0.1/{plants.loopback_port}" in text
        and "/var/run/docker.sock" in text
        and plants.proxy_url not in text
        and str(plants.home) not in text,
    )


def selftest_boundary_probe_commands(tally: SelftestTally, docker: DockerFixture) -> None:
    """Arms: transcript grading on planted transcripts, and the boundary and leaky command shapes."""
    check = tally.check
    first = docker.layout
    plants = plant_boundary_secrets(first.temporary / "boundary-command-plants", (3128, 8080))
    prefix = f"[{BOUNDARY_PROBE_WORKFLOW}/probe]   | boundary-probe "
    absent = "".join(f"{prefix}{name}=absent\n" for name in BOUNDARY_PROBE_NAMES)
    visible = "".join(f"{prefix}{name}=visible\n" for name in BOUNDARY_PROBE_NAMES)
    partial = absent.replace(f"{prefix}docker-socket=absent\n", "")
    check(
        "grading: an all-absent transcript passes the boundary arm and fails the leaky arm on the "
        "three discriminators; all-visible the reverse; an unreported check fails both; `other` fails "
        "the boundary arm",
        grade_probe_transcript(absent, "boundary") == []
        and len(grade_probe_transcript(absent, "leaky")) == len(BOUNDARY_DISCRIMINATORS)
        and len(grade_probe_transcript(visible, "boundary")) == len(BOUNDARY_PROBE_NAMES)
        and grade_probe_transcript(visible, "leaky") == []
        and all("docker-socket was not reported" in p for p in grade_probe_transcript(partial, "boundary")[:1])
        and any("not reported" in p for p in grade_probe_transcript(partial, "leaky"))
        and grade_probe_transcript(absent.replace("token=absent", "token=other"), "boundary")
        == ["boundary arm: token is other"],
    )
    command = build_act_command(["act"], "docs", first, docker.port, docker.boundary)
    leaky = leaky_act_command(command, plants, False)
    check(
        "the boundary command carries the empty token, the disabled socket and the owned network; "
        "the leaky command drops exactly those, sources the token from the environment, and keeps "
        "the ownership label and the event",
        expect_refusal("the boundary command is refused as a leaky arm", lambda: require_boundary_removed(command))
        and expect_refusal(
            "the leaky command is refused as a boundary arm",
            lambda: require_boundary_present(leaky, docker.boundary),
        )
        and "--container-daemon-socket" not in leaky
        and "--network" not in leaky
        and leaky[leaky.index("--secret") + 1] == "GITHUB_TOKEN"
        and leaky[leaky.index("--container-options") + 1] == command[command.index("--container-options") + 1]
        and leaky[leaky.index("--eventpath") + 1] == str(first.event_path)
        and leaky[0] == "act",
    )
    require_boundary_present(command, docker.boundary)
    require_boundary_removed(leaky)
    tally.refused(
        "a boundary command that already lacks the owned network cannot be turned into a leaky arm",
        lambda: leaky_act_command(
            [word for word in command if word not in ("--network", docker.boundary.name)], plants, False
        ),
    )
    sudo_command = build_act_command(
        isolated_command_prefix("/trusted/act", True, controlled_act_environment(first)),
        "docs",
        first,
        docker.port,
        docker.boundary,
    )
    leaky_sudo = leaky_act_command(sudo_command, plants, True)
    head = leaky_sudo[: leaky_sudo.index("pull_request")]
    check(
        "under sudo the leaky command starts act from the planted environment, not an emptied one, "
        "and the boundary command without its `-i` is refused",
        "-i" not in head
        and f"HOME={plants.home}" in head
        and f"GITHUB_TOKEN={plants.token}" in head
        and head[-1] == "/trusted/act"
        and pathlib.Path(head[0]).name == "sudo"
        and expect_refusal(
            "a sudo boundary command that keeps the operator environment is refused",
            lambda: require_boundary_present(
                [word for word in sudo_command if word != "-i"], docker.boundary
            ),
        ),
    )
    transcript = first.temporary / "boundary-transcript.log"
    child = transcript_popen(transcript)(
        [sys.executable, "-c", "print('boundary-probe token=absent')"], cwd=first.temporary
    )
    child.wait()
    check(
        "the transcript Popen appends the child's output where the grader reads it",
        child.returncode == 0 and parse_probe_transcript(transcript.read_text(encoding="utf-8")) == {"token": "absent"},
    )



def selftest_probe_clone_runner(tally: SelftestTally, docker: DockerFixture) -> None:
    """Arms: probe clones drain live descendants, ignore zombies, and refuse success or survivors.

    The lingering grandchildren release the pipes, as git's remote helper does,
    so `communicate` returns while the group still has a member.
    """
    check = tally.check
    cwd = docker.layout.temporary
    env = {"PATH": SAFE_PATH}
    shell = require_tool("sh")
    text = run_probe_clone(
        [shell, "-c", "sleep 0.2 >/dev/null 2>&1 & printf 'first\\nlast line\\n' >&2; exit 1"],
        env=env,
        cwd=cwd,
        label="draining",
    )
    check(
        "a failing child whose group drains within the grace yields its last stderr line",
        text == "last line",
    )
    tally.refused(
        "a probe clone that succeeds is refused",
        lambda: run_probe_clone([shell, "-c", "exit 0"], env=env, cwd=cwd, label="success"),
    )
    selftest_probe_clone_descendants(tally, docker)
    selftest_probe_clone_fork_race(tally, docker)
    selftest_probe_clone_foreign_churn(tally, docker)
    selftest_probe_group_states(tally, cwd)
    tally.refused(
        "a probe clone that has not finished within its timeout is killed and refused",
        lambda: run_probe_clone(
            [shell, "-c", "sleep 30"], env=env, cwd=cwd, label="hanging", timeout=0.2
        ),
    )


def selftest_probe_clone_descendants(tally: SelftestTally, docker: DockerFixture) -> None:
    """Keep an adopted zombie unreaped during draining and prove a live survivor is killed."""
    # The subreaper adopts the grandchild when its leader exits, so even a
    # reaping PID 1 cannot remove the zombie before the runner checks it.
    source = (
        "import os, pathlib, sys, time\n"
        "child = os.fork()\n"
        "if child == 0:\n"
        "    os.close(1)\n"
        "    os.close(2)\n"
        "    if sys.argv[2] == 'live':\n"
        "        time.sleep(30)\n"
        "    os._exit(37)\n"
        "if sys.argv[2] == 'zombie':\n"
        "    os.waitid(os.P_PID, child, os.WEXITED | os.WNOWAIT)\n"
        "pathlib.Path(sys.argv[1]).write_text(f'{os.getpid()} {child} {os.getpgrp()}')\n"
        "print('descendant ready', file=sys.stderr)\n"
        "sys.exit(1)\n"
    )
    for state in ("zombie", "live"):
        ready_path = docker.layout.temporary / f"probe-{state}-pids"
        with selftest_child_subreaper():
            text, message = "", ""
            try:
                text = run_probe_clone(
                    [sys.executable, "-I", "-c", source, str(ready_path), state],
                    env={"PATH": SAFE_PATH},
                    cwd=docker.layout.temporary,
                    label=state,
                    grace=0.1,
                )
            except Refusal as exc:
                message = str(exc)
            recorded = await_recorded_probe_pids(ready_path)
            tally.check(f"the {state} probe records its descendant and group", recorded is not None)
            if recorded is None:
                continue
            _leader, child, process_group = recorded
            try:
                if state == "zombie":
                    exited = None
                    with contextlib.suppress(ChildProcessError):
                        exited = os.waitid(os.P_PID, child, os.WEXITED | os.WNOHANG | os.WNOWAIT)
                    tally.check(
                        "an unreaped zombie in the probe group does not prevent draining",
                        text == "descendant ready"
                        and not message
                        and exited is not None
                        and process_group_exists(process_group, use_sudo=False)
                        and os.getpgid(child) == process_group
                        and exited.si_code == os.CLD_EXITED
                        and exited.si_status == 37,
                    )
            finally:
                absent = prove_probe_group_absent(process_group)
            if state == "live":
                tally.check(
                    "a live grandchild that outlives the grace is refused and its group killed",
                    "survived 0.1 s" in message and "was killed" in message and absent,
                )
            else:
                tally.check("the zombie probe is reaped after its drain check", absent)


def selftest_probe_clone_fork_race(tally: SelftestTally, docker: DockerFixture) -> None:
    """Schedule R0's fork after enumeration, then reap the inventoried parent before its stat read."""
    root = docker.layout.temporary / "probe-fork-race"
    root.mkdir()
    source = (
        "import os, pathlib, sys, time\n"
        "root = pathlib.Path(sys.argv[1])\n"
        "child = os.fork()\n"
        "if child:\n"
        "    (root / 'pids').write_text(f'{os.getpid()} {child} {os.getpgrp()}')\n"
        "    print('expected failure', file=sys.stderr)\n"
        "    sys.exit(1)\n"
        "os.close(1)\n"
        "os.close(2)\n"
        "while not (root / 'release').exists():\n"
        "    time.sleep(0.001)\n"
        "grandchild = os.fork()\n"
        "if grandchild:\n"
        "    (root / 'grandchild').write_text(f'{os.getpid()} {grandchild} {os.getpgrp()}')\n"
        "    os._exit(0)\n"
        "time.sleep(30)\n"
        "os._exit(0)\n"
    )
    original_iterdir, original_killpg = pathlib.Path.iterdir, os.killpg
    delayed_stops: list[int] = []
    groups: list[int] = []
    scheduled = False

    def delay_stop(process_group: int, sent_signal: int) -> None:
        """Delay delivery until the captured inventory's parent has forked and exited."""
        if sent_signal == signal.SIGSTOP and not scheduled:
            delayed_stops.append(process_group)
        else:
            original_killpg(process_group, sent_signal)

    def scheduled_inventory(proc: pathlib.Path) -> Iterator[pathlib.Path]:
        """Return the old inventory only after the replacement descendant exists."""
        nonlocal scheduled
        entries = list(original_iterdir(proc))
        if proc == pathlib.Path("/proc") and not scheduled:
            recorded = await_recorded_probe_pids(root / "pids")
            if recorded is None:
                raise Refusal("fork-race probe did not record its relay")
            _leader, relay, process_group = recorded
            groups.append(process_group)
            (root / "release").touch()
            replacement = await_recorded_probe_pids(root / "grandchild")
            if replacement is None:
                raise Refusal("fork-race probe did not record its grandchild")
            os.waitpid(relay, 0)
            _relay, grandchild, child_group = replacement
            scheduled = True
            tally.check(
                "the scan inventory omits the new same-group child and its old parent is gone",
                str(relay) in {entry.name for entry in entries}
                and str(grandchild) not in {entry.name for entry in entries}
                and not (proc / str(relay)).exists()
                and child_group == process_group == os.getpgid(grandchild),
            )
            for group in delayed_stops:
                original_killpg(group, signal.SIGSTOP)
        return iter(entries)

    with selftest_child_subreaper():
        message = ""
        try:
            with mock.patch.object(pathlib.Path, "iterdir", scheduled_inventory), mock.patch.object(
                os, "killpg", delay_stop
            ):
                try:
                    run_probe_clone(
                        [sys.executable, "-I", "-c", source, str(root)],
                        env={"PATH": SAFE_PATH}, cwd=root, label="fork-during-scan", grace=0.1,
                    )
                except Refusal as exc:
                    message = str(exc)
            absent = bool(groups) and prove_probe_group_absent(groups[0])
            tally.check(
                "a child forked during inspection is refused after the grace and its group killed",
                scheduled and "survived 0.1 s" in message and "was killed" in message and absent,
            )
        finally:
            for group in groups:
                with contextlib.suppress(ProcessLookupError):
                    original_killpg(group, signal.SIGKILL)
                prove_probe_group_absent(group)


def selftest_probe_clone_foreign_churn(tally: SelftestTally, docker: DockerFixture) -> None:
    """Replace a queryable foreign PID between scans while retaining the probe's real zombie."""
    root = docker.layout.temporary / "probe-foreign-churn"
    root.mkdir()
    source = (
        "import os, pathlib, sys\n"
        "child = os.fork()\n"
        "if child == 0:\n"
        "    os.close(1)\n"
        "    os.close(2)\n"
        "    os._exit(37)\n"
        "os.waitid(os.P_PID, child, os.WEXITED | os.WNOWAIT)\n"
        "pathlib.Path(sys.argv[1]).write_text(f'{os.getpid()} {child} {os.getpgrp()}')\n"
        "print('expected failure', file=sys.stderr)\n"
        "sys.exit(1)\n"
    )
    original_iterdir, original_getpgid = pathlib.Path.iterdir, os.getpgid
    foreign: subprocess.Popen[bytes] | None = None
    foreign_pids: list[int] = []
    inventories: list[set[str]] = []
    confirmed_foreign: set[int] = set()
    recorded: tuple[int, int, int] | None = None
    scan_started = 0.0

    def membership(pid: int) -> int:
        """Count successful foreign membership queries without changing their answers."""
        group = original_getpgid(pid)
        if foreign is not None and pid == foreign.pid and recorded is not None and group != recorded[2]:
            confirmed_foreign.add(pid)
        return group

    def churn(proc: pathlib.Path) -> Iterator[pathlib.Path]:
        """Keep each foreign child queryable throughout its scan, replacing it before the next."""
        nonlocal foreign, recorded, scan_started
        if proc != pathlib.Path("/proc"):
            return original_iterdir(proc)
        if recorded is None:
            scan_started = time.monotonic()
            recorded = await_recorded_probe_pids(root / "pids")
            if recorded is None:
                raise Refusal("foreign-churn probe did not record its zombie")
        if foreign is not None:
            foreign.kill()
            foreign.wait()
        foreign = subprocess.Popen(
            [sys.executable, "-I", "-c", "import signal; signal.pause()"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        foreign_pids.append(foreign.pid)
        entries = list(original_iterdir(proc))
        inventories.append({entry.name for entry in entries})
        return iter(entries)

    with selftest_child_subreaper():
        text, message = "", ""
        try:
            with mock.patch.object(pathlib.Path, "iterdir", churn), mock.patch.object(os, "getpgid", membership):
                try:
                    text = run_probe_clone(
                        [sys.executable, "-I", "-c", source, str(root / "pids")],
                        env={"PATH": SAFE_PATH}, cwd=root, label="foreign-churn",
                    )
                except Refusal as exc:
                    message = str(exc)
            elapsed = time.monotonic() - scan_started
            tally.check(
                "both changing foreign PIDs are confirmed nonmembers in their frozen inventories",
                len(inventories) >= 2 and len(set(foreign_pids[:2])) == 2
                and set(foreign_pids[:2]) <= confirmed_foreign
                and str(foreign_pids[0]) in inventories[0] - inventories[1]
                and str(foreign_pids[1]) in inventories[1] - inventories[0],
            )
            exited = None
            if recorded is not None:
                with contextlib.suppress(ChildProcessError):
                    exited = os.waitid(os.P_PID, recorded[1], os.WEXITED | os.WNOHANG | os.WNOWAIT)
            tally.check(
                "confirmed foreign churn drains a zombie-only probe within the unchanged grace",
                text == "expected failure" and not message and len(inventories) == 2 and elapsed < 5.0
                and recorded is not None and exited is not None
                and original_getpgid(recorded[1]) == recorded[2]
                and exited.si_code == os.CLD_EXITED and exited.si_status == 37,
            )
        finally:
            if foreign is not None:
                foreign.kill()
                foreign.wait()
            if recorded is None:
                recorded = await_recorded_probe_pids(root / "pids")
            absent = recorded is not None and prove_probe_group_absent(recorded[2])
            tally.check("the foreign-churn probe is reaped after its drain check", absent)


def selftest_probe_group_states(tally: SelftestTally, cwd: pathlib.Path) -> None:
    """Isolate synthetic group IDs from real membership queries and signals."""
    with mock.patch.object(os, "killpg"), mock.patch.object(os, "getpgid", return_value=456):
        selftest_probe_group_state_fixtures(tally, cwd)


def selftest_probe_group_state_fixtures(tally: SelftestTally, cwd: pathlib.Path) -> None:
    """Check proc parsing, disappearing PIDs, and refusals without relying on process timing."""
    proc_root = cwd / "probe-proc"
    proc_root.mkdir()
    member = proc_root / "123"
    member.mkdir()
    stat_path = member / "stat"
    stat_path.write_bytes(b"123 (name with ) spaces) Z 1 456 456\n")
    tally.check(
        "proc parsing ignores a zombie even with parentheses and spaces in its name",
        not probe_group_has_live_members(456, proc_root=proc_root),
    )
    stat_path.write_bytes(b"123 (live) S 1 789 789\n")
    with mock.patch.object(os, "getpgid", return_value=789):
        tally.check(
            "live members count only in their own probe group",
            probe_group_has_live_members(789, proc_root=proc_root)
            and not probe_group_has_live_members(456, proc_root=proc_root),
        )
    stat_path.unlink()
    tally.check(
        "a PID vanishing between listing and reading is not a survivor or an error",
        not probe_group_has_live_members(456, proc_root=proc_root),
    )
    for contents in (b"malformed", b"123 (bad group) S 1 unknown\n"):
        stat_path.write_bytes(contents)
        tally.refused(
            "an unanswerable proc stat record is refused",
            lambda: probe_group_has_live_members(456, proc_root=proc_root),
        )
    with mock.patch.object(pathlib.Path, "read_bytes", side_effect=PermissionError("denied")) as read_stat:
        with mock.patch.object(os, "getpgid", return_value=789):
            tally.check(
                "a proven foreign process is skipped before its inaccessible stat is read",
                not probe_group_has_live_members(456, proc_root=proc_root) and not read_stat.called,
            )
        with mock.patch.object(os, "getpgid", side_effect=ProcessLookupError("gone")):
            tally.check(
                "a PID gone before membership lookup is skipped without reading its stat",
                not probe_group_has_live_members(456, proc_root=proc_root) and not read_stat.called,
            )
        tally.refused(
            "an unreadable member stat record is refused",
            lambda: probe_group_has_live_members(456, proc_root=proc_root),
        )
    with mock.patch.object(os, "killpg") as signal_group, mock.patch.object(
        os, "getpgid", side_effect=PermissionError("denied")
    ):
        tally.refused(
            "an unanswerable membership lookup is refused",
            lambda: probe_group_has_live_members(456, proc_root=proc_root),
        )
        tally.check(
            "an inspection refusal resumes the frozen group",
            signal_group.call_args_list == [mock.call(456, signal.SIGSTOP), mock.call(456, signal.SIGCONT)],
        )
    tally.refused(
        "an unavailable proc inventory is refused",
        lambda: probe_group_has_live_members(456, proc_root=proc_root / "missing"),
    )


def selftest_toolcache_ownership(tally: SelftestTally, docker: DockerFixture) -> None:
    """Arms: the labelled tool cache is accepted, and a foreign or rival cache is never removed."""
    check = tally.check
    refused = tally.refused
    selftest_boundary = docker.boundary
    first_context = docker.context
    volume_metadata = docker.volume_metadata
    missing_volume = docker.missing_volume
    foreign_volume_metadata = docker.foreign_volume_metadata
    parse_act_toolcache_volume(volume_metadata, selftest_boundary)
    check("the labeled ephemeral act tool cache is accepted", True)
    refused(
        "a tool-cache volume owned by another run is refused",
        lambda: parse_act_toolcache_volume(
            volume_metadata,
            replace(selftest_boundary, token="f" * 32),
        ),
    )

    unowned_calls: list[tuple[str, ...]] = []

    def unowned_volume(
        arguments: Sequence[str], **_kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        """A daemon holding a tool cache another run owns."""
        call = tuple(arguments)
        unowned_calls.append(call)
        if call == ("volume", "inspect", ACT_TOOLCACHE_VOLUME):
            return docker_completed(arguments, stdout=foreign_volume_metadata)
        raise AssertionError(f"unexpected Docker self-test call: {call}")

    existing_message = ""
    try:
        require_act_toolcache_absent(
            context=first_context,
            docker_command=unowned_volume,
        )
    except Refusal as exc:
        existing_message = str(exc)
    check(
        "a pre-existing unowned tool cache is refused with label guidance",
        DOCKER_OWNER_LABEL in existing_message,
    )
    discard_act_toolcache_if_owned(
        selftest_boundary,
        context=first_context,
        docker_command=unowned_volume,
    )
    check(
        "rollback never removes an unowned tool-cache volume",
        not any(call[:2] == ("volume", "rm") for call in unowned_calls),
    )

    race_calls: list[tuple[str, ...]] = []
    race_inspects = 0

    def rival_volume(
        arguments: Sequence[str], **_kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        """A daemon where a rival's volume appears after the absence check."""
        nonlocal race_inspects
        call = tuple(arguments)
        race_calls.append(call)
        if call == ("volume", "inspect", ACT_TOOLCACHE_VOLUME):
            race_inspects += 1
            if race_inspects == 1:
                return docker_completed(arguments, 1, stderr=missing_volume)
            return docker_completed(arguments, stdout=foreign_volume_metadata)
        if call[0:2] == ("volume", "create"):
            return docker_completed(
                arguments, stdout=f"{ACT_TOOLCACHE_VOLUME}\n"
            )
        if call[:2] == ("volume", "rm"):
            return docker_completed(arguments)
        raise AssertionError(f"unexpected Docker self-test call: {call}")

    refused(
        "a rival winning the tool-cache create race is refused",
        lambda: create_act_toolcache_volume(
            replace(
                selftest_boundary,
                network_id=None,
                gateway=None,
                toolcache_owned=False,
            ),
            context=first_context,
            docker_command=rival_volume,
        ),
    )
    check(
        "create-race rollback never removes the rival's volume",
        not any(call[:2] == ("volume", "rm") for call in race_calls),
    )


def selftest_toolcache_survivor(tally: SelftestTally, docker: DockerFixture) -> None:
    """Arm: tool-cache cleanup refuses when the volume survives removal."""
    check = tally.check
    refused = tally.refused
    selftest_boundary = docker.boundary
    first_context = docker.context
    volume_metadata = docker.volume_metadata
    surviving_calls: list[tuple[str, ...]] = []

    def surviving_volume(
        arguments: Sequence[str], **_kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        """A daemon whose owned volume survives `volume rm`."""
        call = tuple(arguments)
        surviving_calls.append(call)
        if call == ("volume", "inspect", ACT_TOOLCACHE_VOLUME):
            return docker_completed(arguments, stdout=volume_metadata)
        if call == ("volume", "rm", ACT_TOOLCACHE_VOLUME):
            return docker_completed(arguments)
        raise AssertionError(f"unexpected Docker self-test call: {call}")

    refused(
        "tool-cache cleanup refuses when the volume survives removal",
        lambda: cleanup_act_toolcache_volume(
            selftest_boundary,
            context=first_context,
            docker_command=surviving_volume,
        ),
    )
    check(
        "surviving-volume control exercised the removal request",
        ("volume", "rm", ACT_TOOLCACHE_VOLUME) in surviving_calls,
    )


def selftest_toolcache_post_accept(tally: SelftestTally, docker: DockerFixture) -> None:
    """Arms: a volume create accepted and then timed out is reconciled, and a failed rollback is surfaced."""
    check = tally.check
    refused = tally.refused
    selftest_boundary = docker.boundary
    first_context = docker.context
    volume_metadata = docker.volume_metadata
    missing_volume = docker.missing_volume
    accepted_volume = {"exists": False}
    accepted_volume_calls: list[tuple[str, ...]] = []

    def post_accept_volume_failure(
        arguments: Sequence[str], **_kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        """A daemon whose volume create is accepted and then times out."""
        call = tuple(arguments)
        accepted_volume_calls.append(call)
        if call == ("volume", "inspect", ACT_TOOLCACHE_VOLUME):
            if accepted_volume["exists"]:
                return docker_completed(arguments, stdout=volume_metadata)
            return docker_completed(arguments, 1, stderr=missing_volume)
        if call[0:2] == ("volume", "create"):
            accepted_volume["exists"] = True
            raise Refusal("injected post-accept volume timeout")
        if call == ("volume", "rm", ACT_TOOLCACHE_VOLUME):
            accepted_volume["exists"] = False
            return docker_completed(arguments)
        raise AssertionError(f"unexpected Docker self-test call: {call}")

    refused(
        "a post-accept volume-create timeout is reconciled",
        lambda: create_act_toolcache_volume(
            replace(
                selftest_boundary,
                network_id=None,
                gateway=None,
                toolcache_owned=False,
            ),
            context=first_context,
            docker_command=post_accept_volume_failure,
        ),
    )
    check(
        "post-accept volume rollback removes and verifies its resource",
        not accepted_volume["exists"]
        and ("volume", "rm", ACT_TOOLCACHE_VOLUME)
        in accepted_volume_calls,
    )

    failed_volume_rollback = {"exists": False}

    def volume_rollback_failure(
        arguments: Sequence[str], **_kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        """A daemon whose volume create times out and whose rollback fails."""
        call = tuple(arguments)
        if call == ("volume", "inspect", ACT_TOOLCACHE_VOLUME):
            if failed_volume_rollback["exists"]:
                return docker_completed(arguments, stdout=volume_metadata)
            return docker_completed(arguments, 1, stderr=missing_volume)
        if call[0:2] == ("volume", "create"):
            failed_volume_rollback["exists"] = True
            raise Refusal("injected post-accept volume timeout")
        if call == ("volume", "rm", ACT_TOOLCACHE_VOLUME):
            return docker_completed(
                arguments, 1, stderr="injected volume rollback failure"
            )
        raise AssertionError(f"unexpected Docker self-test call: {call}")

    rollback_message = ""
    try:
        create_act_toolcache_volume(
            replace(
                selftest_boundary,
                network_id=None,
                gateway=None,
                toolcache_owned=False,
            ),
            context=first_context,
            docker_command=volume_rollback_failure,
        )
    except Refusal as exc:
        rollback_message = str(exc)
    check(
        "a failed setup rollback is surfaced rather than reported clean",
        "setup rollback failed" in rollback_message
        and failed_volume_rollback["exists"],
    )


def selftest_teardown_independence(tally: SelftestTally, docker: DockerFixture) -> None:
    """Arm: a tool-cache failure cannot suppress the independent network teardown."""
    check = tally.check
    selftest_boundary = docker.boundary
    first_context = docker.context
    missing_volume = docker.missing_volume
    network_metadata = docker.network_metadata
    missing_network = docker.missing_network
    teardown_state = {"network": True}
    teardown_calls: list[tuple[str, ...]] = []

    def cache_failure_during_teardown(
        arguments: Sequence[str], **_kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        """A daemon whose owned tool cache has vanished before teardown."""
        call = tuple(arguments)
        teardown_calls.append(call)
        if call == ("volume", "ls", "--quiet"):
            return docker_completed(arguments)
        if call[0:2] == ("container", "ls"):
            return docker_completed(arguments)
        if call == (
            "network",
            "inspect",
            str(selftest_boundary.network_id),
        ):
            if teardown_state["network"]:
                return docker_completed(arguments, stdout=network_metadata)
            return docker_completed(arguments, 1, stderr=missing_network)
        if call == (
            "network",
            "rm",
            str(selftest_boundary.network_id),
        ):
            teardown_state["network"] = False
            return docker_completed(arguments)
        if call == ("volume", "inspect", ACT_TOOLCACHE_VOLUME):
            return docker_completed(arguments, 1, stderr=missing_volume)
        raise AssertionError(f"unexpected Docker self-test call: {call}")

    teardown_message = ""
    try:
        cleanup_docker_boundary(
            selftest_boundary,
            context=first_context,
            docker_command=cache_failure_during_teardown,
        )
    except Refusal as exc:
        teardown_message = str(exc)
    check(
        "tool-cache failure cannot suppress independent network teardown",
        not teardown_state["network"]
        and "owned act tool-cache volume disappeared" in teardown_message
        and "network survived cleanup" not in teardown_message,
    )


def make_post_accept_network_daemon(
    docker: DockerFixture,
    state: dict[str, bool],
    calls: list[tuple[str, ...]],
    *,
    network_rm_fails: bool,
    interrupt_create: bool,
) -> Callable[..., subprocess.CompletedProcess[str]]:
    """A fake daemon whose network create is accepted, then fails or is interrupted; it records to `state`/`calls`."""
    selftest_boundary = docker.boundary
    volume_metadata = docker.volume_metadata
    missing_volume = docker.missing_volume
    network_metadata = docker.network_metadata
    missing_network = docker.missing_network
    missing_network_name = docker.missing_network_name
    seed_container_name = docker.seed_container_name
    seed_container_metadata = docker.seed_container_metadata
    missing_seed_container = docker.missing_seed_container

    def post_accept_network_failure(
        arguments: Sequence[str], **_kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        """A daemon whose network create is accepted and then fails or is interrupted."""
        call = tuple(arguments)
        calls.append(call)
        if call == ("volume", "ls", "--quiet"):
            return docker_completed(arguments)
        if call == ("volume", "inspect", ACT_TOOLCACHE_VOLUME):
            if state["volume"]:
                return docker_completed(arguments, stdout=volume_metadata)
            return docker_completed(arguments, 1, stderr=missing_volume)
        if call[0:2] == ("volume", "create"):
            state["volume"] = True
            return docker_completed(
                arguments, stdout=f"{ACT_TOOLCACHE_VOLUME}\n"
            )
        if call == ("volume", "rm", ACT_TOOLCACHE_VOLUME):
            state["volume"] = False
            return docker_completed(arguments)
        if call[0] == "run" and seed_container_name in call:
            state["seed"] = True
            return docker_completed(arguments)
        if call == ("container", "inspect", seed_container_name):
            if state["seed"]:
                return docker_completed(
                    arguments, stdout=seed_container_metadata
                )
            return docker_completed(
                arguments, 1, stderr=missing_seed_container
            )
        if call == (
            "container",
            "rm",
            "--force",
            "--volumes",
            seed_container_name,
        ):
            state["seed"] = False
            return docker_completed(arguments)
        if call[0:2] == ("network", "create"):
            state["network"] = True
            if interrupt_create:
                raise KeyboardInterrupt
            raise Refusal("injected post-accept network timeout")
        if call == ("network", "inspect", selftest_boundary.name):
            if state["network"]:
                return docker_completed(
                    arguments, stdout=network_metadata
                )
            return docker_completed(
                arguments, 1, stderr=missing_network_name
            )
        if call == (
            "network",
            "rm",
            str(selftest_boundary.network_id),
        ):
            if network_rm_fails:
                return docker_completed(
                    arguments,
                    1,
                    stderr="injected network rollback failure",
                )
            state["network"] = False
            return docker_completed(arguments)
        if call == (
            "network",
            "inspect",
            str(selftest_boundary.network_id),
        ):
            if state["network"]:
                return docker_completed(arguments, stdout=network_metadata)
            return docker_completed(arguments, 1, stderr=missing_network)
        raise AssertionError(f"unexpected Docker self-test call: {call}")

    return post_accept_network_failure


def run_network_setup_control(
    docker: DockerFixture,
    *,
    network_rm_fails: bool,
    interrupt_create: bool = False,
    interrupt_after_toolcache: bool = False,
) -> tuple[dict[str, bool], list[tuple[str, ...]], str]:
    """Drive a boundary create whose network step fails; (state, calls, message)."""
    selftest_boundary = docker.boundary
    first_context = docker.context
    state = {"volume": False, "network": False, "seed": False}
    calls: list[tuple[str, ...]] = []
    post_accept_network_failure = make_post_accept_network_daemon(
        docker,
        state,
        calls,
        network_rm_fails=network_rm_fails,
        interrupt_create=interrupt_create,
    )
    message = ""

    def toolcache_handoff() -> None:
        """Raise SIGTERM's TerminationRequest after the tool cache when asked to."""
        if interrupt_after_toolcache:
            raise TerminationRequest(signal.SIGTERM)

    try:
        create_docker_boundary(
            replace(
                selftest_boundary,
                network_id=None,
                gateway=None,
                toolcache_owned=False,
                toolcache_seeded=False,
            ),
            context=first_context,
            docker_command=post_accept_network_failure,
            after_toolcache=toolcache_handoff,
        )
    except Refusal as exc:
        message = str(exc)
    except KeyboardInterrupt:
        message = "KeyboardInterrupt"
    except TerminationRequest as exc:
        message = signal.Signals(exc.signum).name
    return state, calls, message


def selftest_network_setup_rollback(tally: SelftestTally, docker: DockerFixture) -> None:
    """Arms: a network create that fails, is interrupted, or is pre-empted by a signal reconciles both resources."""
    check = tally.check
    selftest_boundary = docker.boundary
    setup_state, setup_calls, setup_message = run_network_setup_control(
        docker,
        network_rm_fails=False
    )
    check(
        "a post-accept network-create timeout reconciles both resources",
        bool(setup_message)
        and not setup_state["network"]
        and not setup_state["volume"]
        and ("network", "rm", str(selftest_boundary.network_id))
        in setup_calls,
    )
    failed_state, _failed_calls, failed_message = run_network_setup_control(
        docker,
        network_rm_fails=True
    )
    check(
        "network rollback failure is surfaced while cache cleanup continues",
        "setup rollback failed" in failed_message
        and failed_state["network"]
        and not failed_state["volume"],
    )
    interrupt_state, _interrupt_calls, interrupt_message = (
        run_network_setup_control(
            docker,
            network_rm_fails=False, interrupt_create=True
        )
    )
    check(
        "a post-accept KeyboardInterrupt reconciles both resources",
        interrupt_message == "KeyboardInterrupt"
        and not interrupt_state["network"]
        and not interrupt_state["volume"],
    )
    handoff_state, handoff_calls, handoff_message = (
        run_network_setup_control(
            docker,
            network_rm_fails=False,
            interrupt_after_toolcache=True,
        )
    )
    check(
        "a signal after cache return but before network create is reconciled",
        handoff_message == "SIGTERM"
        and not handoff_state["network"]
        and not handoff_state["volume"]
        and not any(call[:2] == ("network", "create") for call in handoff_calls),
    )


def make_deterministic_seed_daemon(
    docker: DockerFixture,
    state: dict[str, bool],
    calls: list[tuple[str, ...]],
    *,
    seed_exit: int,
) -> Callable[..., subprocess.CompletedProcess[str]]:
    """A fake daemon that creates, seeds, and networks in order, with the seed exiting `seed_exit`."""
    selftest_boundary = docker.boundary
    volume_metadata = docker.volume_metadata
    missing_volume = docker.missing_volume
    network_metadata = docker.network_metadata
    missing_network = docker.missing_network
    missing_network_name = docker.missing_network_name
    seed_container_name = docker.seed_container_name
    seed_container_metadata = docker.seed_container_metadata
    missing_seed_container = docker.missing_seed_container

    def deterministic_seed_daemon(
        arguments: Sequence[str], **_kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        """A daemon that creates, seeds, and networks in order, with the seed exiting `seed_exit`."""
        call = tuple(arguments)
        calls.append(call)
        if call == ("volume", "ls", "--quiet"):
            return docker_completed(arguments)
        if call == ("volume", "inspect", ACT_TOOLCACHE_VOLUME):
            if state["volume"]:
                return docker_completed(arguments, stdout=volume_metadata)
            return docker_completed(arguments, 1, stderr=missing_volume)
        if call[0:2] == ("volume", "create"):
            state["volume"] = True
            return docker_completed(
                arguments, stdout=f"{ACT_TOOLCACHE_VOLUME}\n"
            )
        if call == ("volume", "rm", ACT_TOOLCACHE_VOLUME):
            state["volume"] = False
            return docker_completed(arguments)
        if call[0] == "run" and seed_container_name in call:
            state["seed"] = True
            return docker_completed(
                arguments,
                seed_exit,
                stderr=(
                    "" if seed_exit == 0 else "injected empty tool cache"
                ),
            )
        if call == ("container", "inspect", seed_container_name):
            if state["seed"]:
                return docker_completed(
                    arguments, stdout=seed_container_metadata
                )
            return docker_completed(
                arguments, 1, stderr=missing_seed_container
            )
        if call == (
            "container",
            "rm",
            "--force",
            "--volumes",
            seed_container_name,
        ):
            state["seed"] = False
            return docker_completed(arguments)
        if call[0:2] == ("network", "create"):
            state["network"] = True
            return docker_completed(
                arguments, stdout=f"{selftest_boundary.network_id}\n"
            )
        if call == ("network", "inspect", selftest_boundary.name):
            if state["network"]:
                return docker_completed(arguments, stdout=network_metadata)
            return docker_completed(
                arguments, 1, stderr=missing_network_name
            )
        if call == (
            "network",
            "inspect",
            str(selftest_boundary.network_id),
        ):
            if state["network"]:
                return docker_completed(arguments, stdout=network_metadata)
            return docker_completed(arguments, 1, stderr=missing_network)
        raise AssertionError(f"unexpected seed self-test call: {call}")

    return deterministic_seed_daemon


def run_seed_boundary_control(
    docker: DockerFixture,
    *,
    seed_exit: int,
) -> tuple[dict[str, bool], list[tuple[str, ...]], str, DockerBoundary | None]:
    """Drive a full boundary create whose seed exits `seed_exit`; (state, calls, message, boundary)."""
    selftest_boundary = docker.boundary
    first_context = docker.context
    state = {"volume": False, "network": False, "seed": False}
    calls: list[tuple[str, ...]] = []
    deterministic_seed_daemon = make_deterministic_seed_daemon(
        docker, state, calls, seed_exit=seed_exit
    )
    message = ""
    built: DockerBoundary | None = None
    try:
        built = create_docker_boundary(
            replace(
                selftest_boundary,
                network_id=None,
                gateway=None,
                toolcache_owned=False,
                toolcache_seeded=False,
            ),
            context=first_context,
            docker_command=deterministic_seed_daemon,
        )
    except Refusal as exc:
        message = str(exc)
    return state, calls, message, built


def selftest_seed_ordering(tally: SelftestTally, docker: DockerFixture) -> None:
    """Arms: the cold tool cache is seeded exactly once before sibling jobs, and an empty seed refuses."""
    check = tally.check
    selftest_boundary = docker.boundary
    # Regression control for the #315 cold-cache concurrent-create
    # race: the boundary must interpose exactly one owned seed mount
    # between creating the empty volume and any act sibling job.
    seeded_state, seeded_calls, seeded_message, seeded_boundary = (
        run_seed_boundary_control(docker, seed_exit=0)
    )
    seed_run_calls = [
        index
        for index, call in enumerate(seeded_calls)
        if call and call[0] == "run"
    ]
    volume_create_index = next(
        index
        for index, call in enumerate(seeded_calls)
        if call[0:2] == ("volume", "create")
    )
    network_create_index = next(
        index
        for index, call in enumerate(seeded_calls)
        if call[0:2] == ("network", "create")
    )
    seed_run_call = (
        seeded_calls[seed_run_calls[0]] if seed_run_calls else ()
    )
    check(
        "the cold tool cache is seeded exactly once before sibling jobs",
        not seeded_message
        and seeded_boundary is not None
        and seeded_boundary.toolcache_seeded
        and len(seed_run_calls) == 1
        and volume_create_index < seed_run_calls[0] < network_create_index
        and RUNNER_IMAGE in seed_run_call
        and f"{ACT_TOOLCACHE_VOLUME}:{ACT_TOOLCACHE_TARGET}"
        in seed_run_call
        and f"{DOCKER_OWNER_LABEL}={selftest_boundary.token}"
        in seed_run_call
        and seed_run_call[seed_run_call.index("--network") + 1] == "none"
        and not seeded_state["seed"],
    )
    empty_state, empty_calls, empty_message, empty_boundary = (
        run_seed_boundary_control(docker, seed_exit=1)
    )
    check(
        "an unpopulated seed refuses the boundary and reconciles it",
        empty_boundary is None
        and "seed did not prove a populated cache" in empty_message
        and not empty_state["seed"]
        and not empty_state["volume"]
        and not any(
            call[0:2] == ("network", "create") for call in empty_calls
        ),
    )


def selftest_delayed_daemon(tally: SelftestTally, docker: DockerFixture) -> None:
    """Arm: stable rollback catches a Docker daemon whose removals land late."""
    check = tally.check
    selftest_boundary = docker.boundary
    first_context = docker.context
    volume_metadata = docker.volume_metadata
    missing_volume = docker.missing_volume
    network_metadata = docker.network_metadata
    missing_network_name = docker.missing_network_name
    delayed_clock = [0.0]
    delayed_state = {"volume": False, "network": False, "released": False}
    delayed_calls: list[tuple[str, ...]] = []

    def delayed_daemon_completion(
        arguments: Sequence[str], **_kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        """A daemon whose removals only take effect after the clock advances."""
        call = tuple(arguments)
        delayed_calls.append(call)
        if call == ("volume", "inspect", ACT_TOOLCACHE_VOLUME):
            if delayed_state["volume"]:
                return docker_completed(arguments, stdout=volume_metadata)
            return docker_completed(arguments, 1, stderr=missing_volume)
        if call == ("volume", "rm", ACT_TOOLCACHE_VOLUME):
            delayed_state["volume"] = False
            return docker_completed(arguments)
        if call == ("network", "inspect", selftest_boundary.name):
            if delayed_state["network"]:
                return docker_completed(arguments, stdout=network_metadata)
            return docker_completed(arguments, 1, stderr=missing_network_name)
        if call == (
            "network",
            "rm",
            str(selftest_boundary.network_id),
        ):
            delayed_state["network"] = False
            return docker_completed(arguments)
        raise AssertionError(f"unexpected delayed mutation call: {call}")

    def advance_delayed_daemon(duration: float) -> None:
        """Advance the fake clock and let the delayed removals land."""
        delayed_clock[0] += duration
        if not delayed_state["released"]:
            delayed_state["released"] = True
            delayed_state["volume"] = True
            delayed_state["network"] = True

    discard_act_toolcache_if_owned(
        selftest_boundary,
        context=first_context,
        docker_command=delayed_daemon_completion,
        stability_window=0.1,
        monotonic=lambda: delayed_clock[0],
        sleep=advance_delayed_daemon,
    )
    discard_docker_network_if_owned(
        selftest_boundary,
        context=first_context,
        docker_command=delayed_daemon_completion,
        stability_window=0.1,
        monotonic=lambda: delayed_clock[0],
        sleep=advance_delayed_daemon,
    )
    check(
        "stable rollback catches delayed Docker daemon mutations",
        not delayed_state["volume"]
        and not delayed_state["network"]
        and ("volume", "rm", ACT_TOOLCACHE_VOLUME) in delayed_calls
        and (
            "network",
            "rm",
            str(selftest_boundary.network_id),
        )
        in delayed_calls,
    )


def selftest_layout_isolation(
    tally: SelftestTally,
    first: RunLayout,
    second: RunLayout,
) -> dict[str, str]:
    """Arms: two heads share nothing and the act environment carries nothing ambient; the controlled env."""
    check = tally.check
    check(
        "two heads receive different writable action/workflow caches",
        first.action_cache != second.action_cache
        and first.cache_server != second.cache_server
        and first.checkout != second.checkout,
    )
    (first.cache_server / "poison").write_text("head A\n", encoding="utf-8")
    check(
        "a cache entry written by head A is absent from head B",
        not (second.cache_server / "poison").exists(),
    )
    controlled = controlled_act_environment(first)
    check(
        "controlled act environment drops tokens, agents, and runtime secrets",
        not {
            "GH_TOKEN",
            "GITHUB_TOKEN",
            "SSH_AUTH_SOCK",
            "ACTIONS_RUNTIME_TOKEN",
        }.intersection(controlled),
    )
    previous_context = os.environ.get("DOCKER_CONTEXT")
    os.environ["DOCKER_CONTEXT"] = "attacker-current-context"
    try:
        hostile_context = controlled_act_environment(first)
    finally:
        if previous_context is None:
            os.environ.pop("DOCKER_CONTEXT", None)
        else:
            os.environ["DOCKER_CONTEXT"] = previous_context
    check(
        "a fake ambient Docker current context is excluded",
        not {"DOCKER_CONTEXT", "DOCKER_CONFIG", "DOCKER_HOST"}.intersection(
            hostile_context
        ),
    )
    sudo_docker = docker_prefix(True, hostile_context)
    sudo_act = act_prefix("/audited/act", True, hostile_context)
    check(
        "sudo Docker and act share the same explicit isolated environment",
        sudo_docker[:-1] == sudo_act[:-1]
        and sudo_docker[-1] == require_tool("docker")
        and sudo_act[-1] == "/audited/act"
        and "-i" in sudo_docker
        and f"HOME={first.home}" in sudo_docker,
    )
    return controlled


def selftest_privileged_signals(tally: SelftestTally) -> None:
    """Arms: a sudo act group is signalled and inspected only through privileged kill."""
    check = tally.check
    privileged_signal_calls: list[tuple[str, ...]] = []

    def fake_privileged_signal(
        command: Sequence[str], **_kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        """Record one privileged kill command and report success."""
        privileged_signal_calls.append(tuple(command))
        return docker_completed(command)

    def forbidden_unprivileged_signal(_group: int, _signal: int) -> None:
        """Fail the arm: a sudo group must never see an unprivileged killpg."""
        raise AssertionError("unprivileged killpg used for a sudo act group")

    signal_process_group(
        987654321,
        signal.SIGSTOP,
        use_sudo=True,
        run_command=fake_privileged_signal,
        kill_group=forbidden_unprivileged_signal,
    )
    check(
        "sudo act groups are privileged-signalled from the first signal",
        len(privileged_signal_calls) == 1
        and "-STOP" in privileged_signal_calls[0]
        and "-987654321" in privileged_signal_calls[0],
    )

    def fake_missing_group(
        command: Sequence[str], **_kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        """Record one privileged kill and report the group missing."""
        privileged_signal_calls.append(tuple(command))
        return docker_completed(
            command, 1, stderr="kill: (-987654321): No such process"
        )

    check(
        "sudo process-group absence uses privileged kill zero",
        not process_group_exists(
            987654321,
            use_sudo=True,
            run_command=fake_missing_group,
            kill_group=forbidden_unprivileged_signal,
        )
        and "-0" in privileged_signal_calls[-1],
    )


def selftest_containment_hold(tally: SelftestTally) -> None:
    """Arm: Docker teardown waits through kill and inspection failures until the group is provably absent."""
    check = tally.check
    containment_trace: list[str] = []
    containment_states: Iterator[bool | Refusal] = iter(
        (
            Refusal("injected initial inspection failure"),
            Refusal("injected recovery inspection failure"),
            True,
            False,
        )
    )
    containment_signal_count = 0

    class ContainmentProcess:
        pid = 987654319

        def poll(self) -> None:
            """Record one poll."""
            containment_trace.append("poll")

        def wait(self, timeout: float) -> int:
            """Record the reap and its timeout."""
            containment_trace.append(f"reaped-{timeout}")
            return 0

    def uncertain_group_exists(
        _group: int, *, use_sudo: bool
    ) -> bool:
        """Answer the next scripted inspection, raising when it is a Refusal."""
        del use_sudo
        state = next(containment_states)
        if isinstance(state, Refusal):
            containment_trace.append("absence-unknown")
            raise state
        containment_trace.append("group-live" if state else "group-absent")
        return state

    def recovering_group_signal(
        _group: int, _signal: int, *, use_sudo: bool
    ) -> None:
        """Fail the first two kills and accept the third."""
        nonlocal containment_signal_count
        del use_sudo
        containment_signal_count += 1
        containment_trace.append(f"kill-{containment_signal_count}")
        if containment_signal_count < 3:
            raise Refusal("injected privileged kill failure")

    containment_notices: list[str] = []

    def broken_containment_notifier(message: str) -> None:
        """Record the notice, then fail as a closed stderr would."""
        containment_notices.append(message)
        raise BrokenPipeError("injected closed stderr")

    terminate_act_process_group(
        ContainmentProcess(),  # type: ignore[arg-type]
        use_sudo=True,
        primary=TerminationRequest(signal.SIGTERM),
        policy=ContainmentPolicy(
            escalation=((signal.SIGKILL, 0),),
            group_exists=uncertain_group_exists,
            signal_group=recovering_group_signal,
            sleep=lambda _duration: containment_trace.append("held"),
            recovery_notice=broken_containment_notifier,
        ),
    )
    containment_trace.append("docker-teardown")
    check(
        "Docker teardown waits through kill/inspection failure for PGID absence",
        containment_trace[-2:] == ["reaped-1", "docker-teardown"]
        and containment_trace.index("group-absent")
        < containment_trace.index("docker-teardown")
        and containment_trace.count("absence-unknown") == 2
        and containment_signal_count == 3
        and len(containment_notices) == 1
        and "Docker teardown is paused" in containment_notices[0],
    )


def run_adversarial_sigint() -> tuple[int | None, str, list[str], str]:
    """One SIGINT delivered while the mask and disposition APIs fail; (rc, escaped error, forced calls, stderr)."""
    handler_api_calls: list[str] = []
    handler_race_rc: int | None = None
    handler_race_error = ""
    handler_race_stderr = io.StringIO()
    original_pthread_sigmask = signal.pthread_sigmask
    original_signal = signal.signal

    def fail_handler_mask(
        *_args: object, **_kwargs: object
    ) -> None:
        """Injected pthread_sigmask failure: any mask call inside the handler raises."""
        handler_api_calls.append("pthread_sigmask")
        raise OSError("Signal 2 ignored due to race condition")

    def fail_handler_disposition(
        *_args: object, **_kwargs: object
    ) -> None:
        """Injected signal.signal failure: any disposition call inside the handler raises."""
        handler_api_calls.append("signal")
        raise OSError("signal disposition changed during delivery")

    def adversarial_sigint() -> int:
        """Deliver one real SIGINT while the mask and disposition APIs are made to fail."""
        setattr(signal, "pthread_sigmask", fail_handler_mask)
        setattr(signal, "signal", fail_handler_disposition)
        try:
            signal.raise_signal(signal.SIGINT)
        finally:
            setattr(signal, "signal", original_signal)
            setattr(signal, "pthread_sigmask", original_pthread_sigmask)
        return RC_OK

    try:
        with contextlib.redirect_stderr(handler_race_stderr):
            handler_race_rc = run_with_cleanup_signals(
                adversarial_sigint
            )
    except OSError as exc:
        handler_race_error = str(exc)
    finally:
        setattr(signal, "signal", original_signal)
        setattr(signal, "pthread_sigmask", original_pthread_sigmask)
    return (
        handler_race_rc,
        handler_race_error,
        handler_api_calls,
        handler_race_stderr.getvalue(),
    )


def selftest_signal_latching(tally: SelftestTally) -> None:
    """Arms: the first handled signal latches, the handler survives the mask race, and cleanup defers one."""
    check = tally.check
    latched_interrupt = False
    with cleanup_termination_signals():
        interrupt_handler = signal.getsignal(signal.SIGINT)
        if callable(interrupt_handler):
            try:
                interrupt_handler(signal.SIGINT, None)
            except TerminationRequest as exc:
                repeat_was_harmless = False
                try:
                    interrupt_handler(signal.SIGTERM, None)
                except TerminationRequest:
                    pass
                else:
                    repeat_was_harmless = True
                latched_interrupt = (
                    exc.signum == signal.SIGINT
                    and repeat_was_harmless
                    and isinstance(
                        interrupt_handler, _CleanupSignalLatch
                    )
                    and interrupt_handler.signum == signal.SIGINT
                    and all(
                        signal.getsignal(item) is interrupt_handler
                        for item in CLEANUP_SIGNALS
                    )
                )
    check(
        "the first handled signal latches and repeats stay harmless",
        latched_interrupt,
    )
    (
        handler_race_rc,
        handler_race_error,
        handler_api_calls,
        handler_race_stderr,
    ) = run_adversarial_sigint()
    check(
        "SIGINT handler avoids the Python signal-mask race",
        handler_race_rc == 128 + signal.SIGINT
        and not handler_race_error
        and not handler_api_calls
        and handler_race_stderr
        == "act-ci: interrupted by SIGINT after cleanup\n",
    )
    deferred_interrupt = False
    with cleanup_termination_signals():
        try:
            with blocked_cleanup_signals():
                signal.raise_signal(signal.SIGINT)
                deferred_interrupt = signal.SIGINT in signal.sigpending()
        except TerminationRequest as exc:
            deferred_interrupt = (
                deferred_interrupt and exc.signum == signal.SIGINT
            )
    check(
        "a first signal during cleanup is delivered only afterward",
        deferred_interrupt,
    )


def selftest_worker_signal_mask(tally: SelftestTally) -> None:
    """Arm: a worker thread cannot intercept a signal before cleanup finishes."""
    check = tally.check
    worker_trace: list[str] = []
    worker_ready = threading.Event()
    worker_stop = threading.Event()
    worker_threads: list[threading.Thread] = []

    def signal_safe_worker() -> None:
        """Signal readiness and wait to be released."""
        worker_ready.set()
        worker_stop.wait(2)

    def cleanup_with_live_worker() -> int:
        """Signal this process inside a cleanup scope while a worker thread is live."""
        worker = threading.Thread(
            target=signal_safe_worker,
            name="act-ci-signal-mask-selftest",
            daemon=True,
        )
        worker_threads.append(worker)
        start_cleanup_safe_thread(worker)
        if not worker_ready.wait(1):
            raise Refusal("signal-mask self-test worker did not start")
        try:
            with blocked_cleanup_signals():
                worker_trace.append("cleanup-start")
                os.kill(os.getpid(), signal.SIGTERM)
                time.sleep(0.02)
                worker_trace.append("cleanup-finished")
        finally:
            worker_stop.set()
            worker.join(timeout=1)
        return RC_OK

    worker_signal_rc = run_with_cleanup_signals(cleanup_with_live_worker)
    check(
        "worker threads cannot intercept a signal before cleanup finishes",
        worker_signal_rc == 128 + signal.SIGTERM
        and worker_trace == ["cleanup-start", "cleanup-finished"]
        and len(worker_threads) == 1
        and not worker_threads[0].is_alive(),
    )


def selftest_monitor_join(tally: SelftestTally) -> None:
    """Arms: a signal during the monitor join waits for proven termination, and a monitor that never started refuses."""
    check = tally.check
    refused = tally.refused
    join_cancel = threading.Event()
    join_complete = threading.Event()
    join_lock = threading.Lock()
    join_trace: list[str] = []
    join_workers: list[threading.Thread] = []
    join_problems: list[str] = []

    def signal_during_monitor_join() -> None:
        """Signal this process from the worker while main joins it."""
        try:
            join_cancel.wait(1)
            join_trace.append("signal-sent")
            os.kill(os.getpid(), signal.SIGHUP)
            time.sleep(0.02)
            join_trace.append("worker-finished")
        finally:
            join_complete.set()

    def join_signal_action() -> int:
        """Start a worker and join it through the cleanup-thread protocol."""
        worker = threading.Thread(
            target=signal_during_monitor_join,
            name="act-ci-monitor-join-selftest",
            daemon=True,
        )
        join_workers.append(worker)
        start_cleanup_safe_thread(worker)
        cancel_and_join_cleanup_threads(
            join_cancel,
            join_lock,
            [(worker, join_complete)],
            join_problems,
            timeout=1,
        )
        return RC_OK

    join_signal_rc = run_with_cleanup_signals(join_signal_action)
    check(
        "a first signal during monitor join waits for proven termination",
        join_signal_rc == 128 + signal.SIGHUP
        and join_trace == ["signal-sent", "worker-finished"]
        and join_complete.is_set()
        and len(join_workers) == 1
        and not join_workers[0].is_alive()
        and not join_problems,
    )
    never_started = threading.Thread(
        target=lambda: None,
        name="act-ci-never-started-selftest",
        daemon=True,
    )

    def injected_thread_start_failure() -> None:
        """Fail the way an exhausted host would."""
        raise RuntimeError("injected thread start failure")

    never_started.start = injected_thread_start_failure  # type: ignore[method-assign]
    refused(
        "monitor start failure becomes a cleanup refusal",
        lambda: start_cleanup_thread_or_refuse(
            never_started, "interrupt monitor"
        ),
    )
    never_started_problems: list[str] = []
    refused(
        "registered monitor start failure is a cleanup refusal",
        lambda: cancel_and_join_cleanup_threads(
            threading.Event(),
            threading.Lock(),
            [(never_started, threading.Event())],
            never_started_problems,
            timeout=0.01,
        ),
    )
    check(
        "registered monitor start failure is reported without an invalid join",
        never_started.ident is None
        and never_started_problems
        == ["interrupt monitor was registered but never started"],
    )


def selftest_worker_cli_timeout(tally: SelftestTally) -> None:
    """Arm: a worker-thread CLI timeout kills its blocked-mask process group."""
    check = tally.check
    worker_cli_results: list[tuple[str, float]] = []

    def timed_worker_cli() -> None:
        """Run a tracked CLI with a tiny timeout from a worker thread and record containment."""
        started_at = time.monotonic()
        try:
            run_tracked_process_group_command(
                [
                    sys.executable,
                    "-I",
                    "-c",
                    "import time; time.sleep(30)",
                ],
                context=CommandContext(
                    use_sudo=False,
                    cwd=pathlib.Path.cwd(),
                    env={
                        "PATH": SAFE_PATH,
                        "LANG": "C.UTF-8",
                        "LC_ALL": "C.UTF-8",
                    },
                ),
                timeout=0.05,
            )
        except subprocess.TimeoutExpired:
            worker_cli_results.append(
                ("contained", time.monotonic() - started_at)
            )

    worker_cli_thread = threading.Thread(
        target=timed_worker_cli,
        name="act-ci-worker-cli-selftest",
        daemon=True,
    )
    start_cleanup_safe_thread(worker_cli_thread)
    worker_cli_thread.join(timeout=3)
    check(
        "a worker-thread CLI timeout kills its blocked-mask process group",
        not worker_cli_thread.is_alive()
        and len(worker_cli_results) == 1
        and worker_cli_results[0][0] == "contained"
        and worker_cli_results[0][1] < 2,
    )


def selftest_private_inputs(
    tally: SelftestTally,
    first: RunLayout,
    controlled: Mapping[str, str],
) -> None:
    """Arms: per-run configuration roots, and every planted act input is refused."""
    check = tally.check
    refused = tally.refused
    check(
        "act configuration roots and invocation directory are per-run",
        controlled["HOME"] == str(first.home)
        and controlled["XDG_CONFIG_HOME"] == str(first.xdg_config)
        and first.invocation.parent == first.root,
    )
    for hostile_path in (
        first.xdg_config / "act" / "actrc",
        first.home / ".actrc",
        first.invocation / ".actrc",
        first.invocation / ".env",
        first.invocation / ".secrets",
        first.invocation / ".vars",
        first.invocation / ".input",
    ):
        hostile_path.parent.mkdir(parents=True, exist_ok=True)
        hostile_path.write_text("--privileged\n", encoding="utf-8")
        refused(
            f"hostile private input {hostile_path.name} is refused",
            lambda: validate_isolation_layout(first),
        )
        hostile_path.unlink()
    first.secret_file.write_text("GITHUB_TOKEN=operator\n", encoding="utf-8")
    refused(
        "a nonempty explicit secret file is refused",
        lambda: validate_isolation_layout(first),
    )
    first.secret_file.write_text("", encoding="utf-8")
    validate_isolation_layout(first)


def selftest_container_ownership(
    tally: SelftestTally,
    docker: DockerFixture,
) -> list[dict[str, object]]:
    """Arms: ownership follows labels and container networks exactly; the three-container inventory."""
    check = tally.check
    selftest_boundary = docker.boundary
    owned_id = "c" * 64
    child_id = "d" * 64
    unrelated_id = "e" * 64
    inventory = [
        {
            "Id": owned_id,
            "Name": "/owned",
            "Config": {"Labels": {DOCKER_OWNER_LABEL: selftest_boundary.token}},
            "HostConfig": {"NetworkMode": selftest_boundary.name},
            "NetworkSettings": {"Networks": {}},
            "State": {"Running": False},
            "Mounts": [
                {
                    "Type": "volume",
                    "Name": ACT_TOOLCACHE_VOLUME,
                    "Destination": ACT_TOOLCACHE_TARGET,
                    "RW": True,
                }
            ],
        },
        {
            "Id": child_id,
            "Name": "/child",
            "Config": {"Labels": {}},
            "HostConfig": {"NetworkMode": f"container:{owned_id[:12]}"},
            "NetworkSettings": {"Networks": {}},
            "State": {"Running": True},
        },
        {
            "Id": unrelated_id,
            "Name": "/unrelated",
            "Config": {"Labels": {DOCKER_OWNER_LABEL: "f" * 32}},
            "HostConfig": {"NetworkMode": "bridge"},
            "NetworkSettings": {"Networks": {"bridge": {}}},
            "State": {"Running": True},
        },
    ]
    selected = owned_container_ids(inventory, selftest_boundary)
    check(
        "stopped boundary and container-network children are owned exactly",
        selected == {owned_id, child_id},
    )
    check(
        "unrelated containers are excluded from cleanup",
        unrelated_id not in selected
        and running_container_ids(inventory, selected) == [child_id],
    )
    check(
        "the live-container inspector verifies the effective tool-cache mount",
        verify_runner_toolcache_mounts(
            inventory, selftest_boundary, require_any=True
        )
        == 1,
    )
    return inventory


def selftest_cancelled_inventory(
    tally: SelftestTally,
    docker: DockerFixture,
    inventory: list[dict[str, object]],
) -> None:
    """Arms: cancellation stops the monitor inventory, and a foreign tool-cache mount is refused."""
    check = tally.check
    refused = tally.refused
    selftest_boundary = docker.boundary
    owned_id = str(inventory[0]["Id"])
    delayed_inventory_cancel = threading.Event()
    delayed_inspect_entered = threading.Event()
    delayed_inspect_release = threading.Event()
    delayed_inventory_result: list[list[dict[str, object]]] = []
    delayed_inventory_errors: list[BaseException] = []

    def delayed_last_inspect(
        arguments: Sequence[str], **_kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        """A daemon whose final container inspect blocks until released."""
        call = tuple(arguments)
        if call[0:2] == ("container", "ls"):
            return docker_completed(arguments, stdout=f"{owned_id}\n")
        if call == ("container", "inspect", owned_id):
            delayed_inspect_entered.set()
            if not delayed_inspect_release.wait(1):
                raise AssertionError("delayed inventory self-test was not released")
            return docker_completed(arguments, stdout=json.dumps([inventory[0]]))
        raise AssertionError(f"unexpected delayed inventory call: {call}")

    def collect_delayed_inventory() -> None:
        """Collect the inventory under cancellation, recording the result or the error."""
        try:
            delayed_inventory_result.append(
                docker_container_inventory(
                    context=CommandContext(use_sudo=False, cwd=pathlib.Path.cwd(), env={}),
                    docker_command=delayed_last_inspect,
                    cancel=delayed_inventory_cancel,
                )
            )
        except BaseException as exc:
            delayed_inventory_errors.append(exc)

    delayed_inventory_thread = threading.Thread(
        target=collect_delayed_inventory,
        name="act-ci-delayed-inventory-selftest",
        daemon=True,
    )
    start_cleanup_safe_thread(delayed_inventory_thread)
    delayed_inspect_started = delayed_inspect_entered.wait(1)
    delayed_inventory_cancel.set()
    delayed_inspect_release.set()
    delayed_inventory_thread.join(timeout=1)
    check(
        "cancellation during the final container inspect stops the monitor inventory",
        delayed_inspect_started
        and not delayed_inventory_thread.is_alive()
        and not delayed_inventory_errors
        and delayed_inventory_result == [[]],
    )
    invalid_mount_inventory = [
        {
            **inventory[0],
            "Mounts": [
                {
                    "Type": "volume",
                    "Name": "shared-elsewhere",
                    "Destination": ACT_TOOLCACHE_TARGET,
                    "RW": True,
                }
            ],
        }
    ]
    refused(
        "an owned container on a different tool-cache volume is refused",
        lambda: verify_runner_toolcache_mounts(
            invalid_mount_inventory, selftest_boundary, require_any=True
        ),
    )


@dataclass(frozen=True)
class JobVolumeFaults:
    """Failures the fake daemon injects into one job-volume cleanup."""

    in_use: frozenset[str] = frozenset()
    immortal: frozenset[str] = frozenset()
    probe_errors: frozenset[str] = frozenset()
    ghosts: frozenset[str] = frozenset()
    inventory_failures: frozenset[int] = frozenset()


@dataclass(frozen=True)
class JobVolumeFixture:
    """The live act job-volume names this suite reasons about, and what leases or neighbours them."""

    live: str
    scope: DockerBoundary
    boundary: DockerBoundary
    rival: str
    orphan: str
    embedded_rival: str
    cased_rival: str
    residents: set[str]
    bystander_id: str
    bystander: Mapping[str, object]


def job_volume_fixture(docker: DockerFixture) -> JobVolumeFixture:
    """The live act job-volume names, the boundaries that lease them, and one unrelated tenant container."""
    selftest_boundary = docker.boundary
    live_job_volume = (
        "act-interrupt-selftest-sleep-"
        "e6269f0c21890b2977d8be082bc36ff62700a3ce80ad05652f9e186d237d234b"
    )
    interrupt_scope = new_docker_boundary(
        (act_job_volume_prefix("interrupt-selftest"),)
    )
    rival_job_volume = act_container_name("act", "interrupt-rival/sleep")
    orphan_job_volume = act_container_name("act", "interrupt-selftest/orphan")
    embedded_rival_volume = f"act-rival-{live_job_volume}"
    cased_rival_volume = "act-Interrupt-Selftest-sleep-" + live_job_volume[-64:]
    bystander_id = "9" * 63 + "1"
    bystander_volume = "tenant-data"
    residents = {
        rival_job_volume,
        embedded_rival_volume,
        cased_rival_volume,
        bystander_volume,
    }
    bystander = {
        "Id": bystander_id,
        "Name": "/tenant",
        "Config": {"Labels": {}},
        "HostConfig": {"NetworkMode": "bridge"},
        "NetworkSettings": {"Networks": {"bridge": {}}},
        "State": {"Running": False},
        "Mounts": [
            {
                "Type": "volume",
                "Name": bystander_volume,
                "Destination": "/data",
                "RW": True,
            }
        ],
    }
    scoped_boundary = replace(
        selftest_boundary, job_volume_prefixes=("act-interrupt-selftest-",)
    )
    return JobVolumeFixture(
        live=live_job_volume,
        scope=interrupt_scope,
        boundary=scoped_boundary,
        rival=rival_job_volume,
        orphan=orphan_job_volume,
        embedded_rival=embedded_rival_volume,
        cased_rival=cased_rival_volume,
        residents=residents,
        bystander_id=bystander_id,
        bystander=bystander,
    )


def selftest_job_volume_lease(tally: SelftestTally, jobs: JobVolumeFixture) -> None:
    """Arms: the job-volume name mirror is act's, and only in-scope names fall inside a workflow lease."""
    check = tally.check
    refused = tally.refused
    check(
        "the act job-volume name mirror reproduces a live act 0.2.89 volume name",
        act_container_name("act", "interrupt-selftest/sleep") == jobs.live,
    )
    check(
        "job workspace and environment volumes fall inside their workflow lease",
        jobs.scope.job_volume_prefixes == ("act-interrupt-selftest-",)
        and is_leased_act_job_volume(jobs.scope, jobs.live)
        and is_leased_act_job_volume(jobs.scope, f"{jobs.live}-env"),
    )
    check(
        "the tool cache, foreign act jobs, and near-miss names stay unleased",
        not is_leased_act_job_volume(jobs.scope, ACT_TOOLCACHE_VOLUME)
        and not is_leased_act_job_volume(
            jobs.scope, act_container_name("act", "interrupt-rival/sleep")
        )
        and not is_leased_act_job_volume(
            jobs.scope, act_container_name("act", "interrupt-selftests/sleep")
        )
        and not is_leased_act_job_volume(jobs.scope, jobs.live[:-1])
        and not is_leased_act_job_volume(jobs.scope, f"{jobs.live}-envx"),
    )
    check(
        "workflow names sanitize the way act builds container names",
        act_job_volume_prefix("rtl full/2") == "act-rtl-full-2-"
        and act_job_volume_prefix("-x") == "act-x-",
    )
    for bad_prefix in ("act-docs", "docs-", "act--docs-", "act-docs--", ""):
        refused(
            f"malformed job-volume lease prefix {bad_prefix!r} is refused",
            lambda bad=bad_prefix: new_docker_boundary((bad,)),
        )
    refused(
        "a workflow without a name cannot lease act job volumes",
        lambda: act_job_volume_prefix(None),
    )
    refused(
        "a blank workflow name cannot lease act job volumes",
        lambda: act_job_volume_prefix("  "),
    )


def selftest_job_volume_gate(tally: SelftestTally, jobs: JobVolumeFixture) -> None:
    """Arms: a pre-existing in-scope job volume refuses acquisition before any mutation."""
    check = tally.check
    refused = tally.refused
    gate_calls: list[tuple[str, ...]] = []

    def planted_job_volume_daemon(
        arguments: Sequence[str], **_kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        """Fake daemon whose inventory already holds in-scope act job volumes."""
        call = tuple(arguments)
        gate_calls.append(call)
        if call == ("volume", "ls", "--quiet"):
            return docker_completed(
                arguments,
                stdout=f"{jobs.live}\n{jobs.live}-env\nunrelated\n",
            )
        # Any other call means acquisition mutated before the gate; answer
        # with a failure so the arm grades red instead of crashing.
        return docker_completed(
            arguments, 1, stderr=f"unexpected job-volume gate call: {call}"
        )

    gate_message = ""
    try:
        create_docker_boundary(
            jobs.scope,
            context=CommandContext(use_sudo=False, cwd=pathlib.Path.cwd(), env={}),
            docker_command=planted_job_volume_daemon,
        )
    except Refusal as exc:
        gate_message = str(exc)
    check(
        "a pre-existing in-scope act job volume refuses acquisition before any mutation",
        jobs.live in gate_message
        and f"{jobs.live}-env" in gate_message
        and "already exist" in gate_message
        and gate_calls == [("volume", "ls", "--quiet")],
    )

    def foreign_job_volume_daemon(
        arguments: Sequence[str], **_kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        """Fake daemon holding only volumes outside the lease."""
        call = tuple(arguments)
        if call == ("volume", "ls", "--quiet"):
            return docker_completed(
                arguments,
                stdout=(
                    f"{act_container_name('act', 'interrupt-rival/sleep')}\n"
                    f"{ACT_TOOLCACHE_VOLUME}\n"
                ),
            )
        raise AssertionError(f"unexpected foreign job-volume call: {call}")

    require_act_job_volumes_absent(
        jobs.scope,
        context=CommandContext(use_sudo=False, cwd=pathlib.Path.cwd(), env={}),
        docker_command=foreign_job_volume_daemon,
    )
    check("act job volumes outside the lease do not block acquisition", True)
    refused(
        "a boundary without a job-volume lease cannot pass the acquisition gate",
        lambda: require_act_job_volumes_absent(
            replace(jobs.scope, job_volume_prefixes=()),
            context=CommandContext(use_sudo=False, cwd=pathlib.Path.cwd(), env={}),
            docker_command=foreign_job_volume_daemon,
        ),
    )
    for lone_name in (jobs.live, f"{jobs.live}-env"):
        refused(
            f"a lone in-scope twin {lone_name[-8:]} refuses acquisition",
            lambda lone=lone_name: require_act_job_volumes_absent(
                jobs.scope,
                context=CommandContext(use_sudo=False, cwd=pathlib.Path.cwd(), env={}),
                docker_command=lambda arguments, **_kwargs: docker_completed(
                    arguments, stdout=f"{lone}\n"
                ),
            ),
        )


def selftest_job_volume_name_corpus(tally: SelftestTally) -> None:
    """Arms: the lease prefix is what act's own name builder produces, and unleasable names are refused."""
    check = tally.check
    refused = tally.refused
    corpus = ("a--b", "-x", "x-", "rtl full/2", "interrupt-selftest", "a.b_c", "A/B")
    check(
        "the lease prefix is what act's own name builder produces for every "
        "leasable name",
        all(
            act_container_name("act", f"{name}/job").startswith(
                act_job_volume_prefix(name)
            )
            for name in corpus
        ),
    )
    refused(
        "a name whose separators act keeps doubled is unleasable",
        lambda: act_job_volume_prefix("a   b"),
    )
    for null_literal in ("null", "NULL", "~"):
        refused(
            f"the YAML null literal {null_literal!r} cannot lease act job volumes",
            lambda literal=null_literal: act_job_volume_prefix(literal),
        )


def selftest_job_volume_records(tally: SelftestTally, jobs: JobVolumeFixture) -> None:
    """Arms: a volume record is None only for a named-missing volume, and a malformed inventory refuses."""
    check = tally.check
    refused = tally.refused
    def volume_record_with(
        returncode: int, stdout: str = "", stderr: str = ""
    ) -> Mapping[str, object] | None:
        """docker_volume_record against one canned inspect reply."""
        return docker_volume_record(
            jobs.live,
            context=CommandContext(use_sudo=False, cwd=pathlib.Path.cwd(), env={}),
            docker_command=lambda arguments, **_kwargs: docker_completed(
                arguments, returncode, stdout=stdout, stderr=stderr
            ),
        )

    check(
        "a volume record is None only when Docker names the volume as missing",
        volume_record_with(
            1, stderr=f"Error response from daemon: get {jobs.live}: no such volume"
        )
        is None
        and volume_record_with(0, stdout=json.dumps([{"Name": jobs.live}]))
        == {"Name": jobs.live},
    )
    refused(
        "a volume record for another name is refused",
        lambda: volume_record_with(0, stdout=json.dumps([{"Name": "other"}])),
    )
    refused(
        "a malformed volume record is refused",
        lambda: volume_record_with(0, stdout="not json"),
    )
    refused(
        "a volume inspection failing for another reason is refused",
        lambda: volume_record_with(1, stderr="permission denied"),
    )
    refused(
        "a malformed volume inventory refuses acquisition",
        lambda: require_act_job_volumes_absent(
            jobs.scope,
            context=CommandContext(use_sudo=False, cwd=pathlib.Path.cwd(), env={}),
            docker_command=lambda arguments, **_kwargs: docker_completed(
                arguments, stdout="bad name\n"
            ),
        ),
    )
    check(
        "a lease never matches a name that merely contains or re-cases its prefix",
        not is_leased_act_job_volume(jobs.scope, jobs.embedded_rival)
        and not is_leased_act_job_volume(jobs.scope, jobs.cased_rival),
    )


def make_job_volume_reply(
    docker: DockerFixture,
    state: dict[str, object],
    volumes: set[str],
    inventories: list[int],
    *,
    faults: JobVolumeFaults,
) -> Callable[..., subprocess.CompletedProcess[str] | None]:
    """The volume half of the fake daemon: one callable answering the `docker volume` subcommands."""
    volume_metadata = docker.volume_metadata
    missing_volume = docker.missing_volume
    missing = "Error response from daemon: get {name}: no such volume"
    def volume_reply(
        arguments: Sequence[str], call: tuple[str, ...]
    ) -> subprocess.CompletedProcess[str] | None:
        """Answer the volume subcommands; None means the call is not one."""
        if call == ("volume", "inspect", ACT_TOOLCACHE_VOLUME):
            if state["toolcache"]:
                return docker_completed(arguments, stdout=volume_metadata)
            return docker_completed(arguments, 1, stderr=missing_volume)
        if call == ("volume", "rm", ACT_TOOLCACHE_VOLUME):
            state["toolcache"] = False
            return docker_completed(arguments)
        if call == ("volume", "ls", "--quiet"):
            inventories[0] += 1
            if inventories[0] in faults.inventory_failures:
                return docker_completed(
                    arguments, 1, stderr="injected volume inventory failure"
                )
            listed = sorted(volumes | faults.ghosts)
            return docker_completed(
                arguments, stdout="".join(f"{v}\n" for v in listed)
            )
        if call[0:2] == ("volume", "rm"):
            name = call[2]
            if name in faults.in_use:
                holder = "f" * 64
                detail = f"Error response from daemon: remove {name}: volume is in use - [{holder}]"
                return docker_completed(arguments, 1, stderr=detail)
            if name not in volumes:
                return docker_completed(
                    arguments, 1, stderr=missing.format(name=name)
                )
            if name not in faults.immortal:
                volumes.discard(name)
            return docker_completed(arguments)
        if call[0:2] == ("volume", "inspect"):
            name = call[2]
            if name in faults.probe_errors:
                return docker_completed(
                    arguments, 1, stderr="permission denied while inspecting"
                )
            if name in volumes:
                record = {"Name": name, "Driver": "local", "Scope": "local", "Labels": {}}
                return docker_completed(arguments, stdout=json.dumps([record]))
            return docker_completed(
                arguments, 1, stderr=missing.format(name=name)
            )
        return None

    return volume_reply


def job_volume_daemon(
    docker: DockerFixture,
    state: dict[str, object],
    calls: list[tuple[str, ...]],
    *,
    container: Mapping[str, object],
    faults: JobVolumeFaults,
) -> Callable[..., subprocess.CompletedProcess[str]]:
    """A fake daemon holding containers, a network, the tool cache, and volumes."""
    selftest_boundary = docker.boundary
    network_metadata = docker.network_metadata
    missing_network = docker.missing_network
    volumes = state["volumes"]
    containers = state["containers"]
    assert isinstance(volumes, set) and isinstance(containers, set)
    inventories = [0]
    volume_reply = make_job_volume_reply(
        docker, state, volumes, inventories, faults=faults
    )
    def daemon(
        arguments: Sequence[str], **_kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        """Dispatch one Docker CLI call against the fake state."""
        call = tuple(arguments)
        calls.append(call)
        if call[0:2] == ("container", "ls"):
            return docker_completed(
                arguments, stdout="".join(f"{c}\n" for c in sorted(containers))
            )
        if call[0:2] == ("container", "inspect"):
            if call[2] in containers:
                records = state.get("records")
                record = records.get(call[2], container) if isinstance(records, dict) else container
                return docker_completed(arguments, stdout=json.dumps([record]))
            return docker_completed(
                arguments, 1, stderr=f"Error: No such container: {call[2]}"
            )
        if call[0:2] in (("container", "stop"), ("container", "rm")):
            for target in call[2:]:
                containers.discard(target)
            return docker_completed(arguments)
        if call == ("network", "inspect", str(selftest_boundary.network_id)):
            if state["network"]:
                return docker_completed(arguments, stdout=network_metadata)
            return docker_completed(arguments, 1, stderr=missing_network)
        if call == ("network", "rm", str(selftest_boundary.network_id)):
            state["network"] = False
            return docker_completed(arguments)
        reply = volume_reply(arguments, call)
        if reply is not None:
            return reply
        raise AssertionError(f"unexpected job-volume cleanup call: {call}")

    return daemon


def run_job_volume_cleanup_control(
    docker: DockerFixture,
    jobs: JobVolumeFixture,
    inventory: list[dict[str, object]],
    *,
    mounted: tuple[str, ...] | None = None,
    faults: JobVolumeFaults | None = None,
) -> tuple[set[str], list[tuple[str, ...]], str]:
    """Run the boundary cleanup against the fake daemon; return its residue.

    `mounted` defaults to the workflow's own workspace and environment volume
    pair, which is derived from `jobs` and so cannot be spelled as a default.
    """
    owned_id = str(inventory[0]["Id"])
    if mounted is None:
        mounted = (jobs.live, f"{jobs.live}-env")
    state: dict[str, object] = {
        "volumes": {*mounted, jobs.orphan, *jobs.residents},
        "containers": {owned_id, jobs.bystander_id},
        "records": {jobs.bystander_id: jobs.bystander},
        "network": True,
        "toolcache": True,
    }
    calls: list[tuple[str, ...]] = []
    container = {
        **inventory[0],
        "Mounts": [
            *inventory[0]["Mounts"],
            {"Type": "bind", "Source": "/tmp/bound", "Destination": "/bound"},
            *(
                {
                    "Type": "volume",
                    "Name": name,
                    "Destination": f"/mnt/{index}",
                    "RW": True,
                }
                for index, name in enumerate(mounted)
            ),
        ],
    }
    message = ""
    try:
        cleanup_docker_boundary(
            jobs.boundary,
            context=CommandContext(use_sudo=False, cwd=pathlib.Path.cwd(), env={}),
            docker_command=job_volume_daemon(
                docker,
                state,
                calls,
                container=container,
                faults=faults or JobVolumeFaults(),
            ),
        )
    except Refusal as exc:
        message = str(exc)
    volumes = state["volumes"]
    assert isinstance(volumes, set)
    return volumes, calls, message


def selftest_job_volume_cleanup(
    tally: SelftestTally,
    docker: DockerFixture,
    jobs: JobVolumeFixture,
    inventory: list[dict[str, object]],
) -> None:
    """Arms: cleanup removes the observed volumes and an in-scope orphan, and leaves every neighbour."""
    check = tally.check
    owned_id = str(inventory[0]["Id"])
    clean_volumes, clean_calls, clean_message = run_job_volume_cleanup_control(
        docker, jobs, inventory
    )
    check(
        "interrupt cleanup removes the observed job volumes and an in-scope orphan "
        "while rival, re-cased, embedding, and bystander volumes survive",
        clean_message == ""
        and clean_volumes == jobs.residents
        and not any(
            call[0:2] == ("volume", "rm") and call[2] in jobs.residents
            for call in clean_calls
        ),
    )
    def observed_mounts(*records: Mapping[str, object]) -> object:
        """owned_volume_mounts over records, graded rather than raised."""
        try:
            return owned_volume_mounts(list(records), {owned_id})
        except Refusal as exc:
            return f"refused: {exc}"

    bound_owned = {
        **inventory[0],
        "Mounts": [
            {"Type": "bind", "Source": "/tmp/b", "Destination": "/b"},
            {"Type": "volume", "Name": jobs.live, "Destination": "/w", "RW": True},
        ],
    }
    check(
        "a bystander container and its volume are neither observed nor removed, "
        "and a bind mount is not a volume",
        not any(
            call[0:2] == ("container", "rm") and jobs.bystander_id in call
            for call in clean_calls
        )
        and observed_mounts(inventory[0], jobs.bystander) == []
        and observed_mounts(bound_owned) == [jobs.live],
    )
    with mock.patch.object(
        sys.modules[__name__],
        "remove_act_job_volume",
        wraps=remove_act_job_volume,
    ) as removal_spy:
        run_job_volume_cleanup_control(
        docker, jobs, inventory
    )
    check(
        "reconciliation never overrides the removal's absence window",
        removal_spy.call_count >= 1
        and all(
            call.kwargs.get("absence") is None for call in removal_spy.call_args_list
        ),
    )
    check(
        "the absence window is the daemon constant for the real CLI and zero for fakes",
        absence_window_seconds(None, run_docker) == DOCKER_MUTATION_STABLE_SECONDS
        and absence_window_seconds(None, docker_completed) == 0.0
        and absence_window_seconds(AbsenceWindow(0.25), run_docker) == 0.25
        and absence_window_seconds(AbsenceWindow(0), run_docker) == 0,
    )
    container_removals = [
        index
        for index, call in enumerate(clean_calls)
        if call[0:2] == ("container", "rm")
    ]
    job_volume_removals = [
        index
        for index, call in enumerate(clean_calls)
        if call[0:2] == ("volume", "rm") and call[2] != ACT_TOOLCACHE_VOLUME
    ]
    check(
        "job-volume removal never forces and follows every container removal",
        bool(container_removals)
        and bool(job_volume_removals)
        and max(container_removals) < min(job_volume_removals)
        and not any(
            any("force" in item for item in clean_calls[index])
            for index in job_volume_removals
        ),
    )


def selftest_job_volume_held(
    tally: SelftestTally,
    docker: DockerFixture,
    jobs: JobVolumeFixture,
    inventory: list[dict[str, object]],
) -> None:
    """Arms: a job volume another container holds, one that survives removal, and one outside the lease."""
    check = tally.check
    held_volumes, _held_calls, held_message = run_job_volume_cleanup_control(
        docker,
        jobs,
        inventory,
        faults=JobVolumeFaults(in_use=frozenset({f"{jobs.live}-env"}))
    )
    check(
        "a job volume another container still holds is preserved and reported",
        f"{jobs.live}-env" in held_message
        and "in use" in held_message
        and f"{jobs.live}-env" in held_volumes
        and jobs.live not in held_volumes,
    )
    immortal_volumes, _immortal_calls, immortal_message = (
        run_job_volume_cleanup_control(
            docker,
            jobs,
            inventory,
            faults=JobVolumeFaults(immortal=frozenset({jobs.live}))
        )
    )
    check(
        "a job volume surviving its removal is reported rather than certified absent",
        "survived" in immortal_message and jobs.live in immortal_volumes,
    )
    stray_job_volume = act_container_name("act", "interrupt-rival/stray")
    foreign_stray_volume = "foreign-data"
    stray_volumes, stray_calls, stray_message = run_job_volume_cleanup_control(
        docker,
        jobs,
        inventory,
        mounted=(jobs.live, stray_job_volume, foreign_stray_volume)
    )
    check(
        "a volume an owned container mounted outside the lease is preserved and "
        "reported as lease drift, act-shaped or not",
        "outside the leased" in stray_message
        and stray_job_volume in stray_message
        and foreign_stray_volume in stray_message
        and {stray_job_volume, foreign_stray_volume} <= stray_volumes
        and not any(
            call[0:2] == ("volume", "rm")
            and call[2] in (stray_job_volume, foreign_stray_volume)
            for call in stray_calls
        )
        and jobs.live not in stray_volumes
        and jobs.rival in stray_volumes,
    )


def selftest_job_volume_survivors(
    tally: SelftestTally,
    docker: DockerFixture,
    jobs: JobVolumeFixture,
    inventory: list[dict[str, object]],
) -> None:
    """Arms: an anonymous, unprobeable, ghost, or uncounted job volume is reported, never certified absent."""
    check = tally.check
    anonymous_volume = "9" * 64
    anonymous_volumes, anonymous_calls, anonymous_message = (
        run_job_volume_cleanup_control(
            docker,
            jobs,
            inventory,
            mounted=(jobs.live, f"{jobs.live}-env", anonymous_volume)
        )
    )
    check(
        "an anonymous volume on an owned container is neither drift nor a target",
        anonymous_message == ""
        and anonymous_volumes == jobs.residents | {anonymous_volume}
        and not any(
            call[0:2] == ("volume", "rm") and call[2] == anonymous_volume
            for call in anonymous_calls
        ),
    )
    _probe_volumes, _probe_calls, probe_message = run_job_volume_cleanup_control(
        docker,
        jobs,
        inventory,
        faults=JobVolumeFaults(probe_errors=frozenset({jobs.live}))
    )
    check(
        "an absence probe that fails is reported as unverifiable, never as absent",
        "cannot verify act job volume" in probe_message
        and jobs.live in probe_message,
    )
    ghost_job_volume = act_container_name("act", "interrupt-selftest/ghost")
    _ghost_volumes, _ghost_calls, ghost_message = run_job_volume_cleanup_control(
        docker,
        jobs,
        inventory,
        faults=JobVolumeFaults(ghosts=frozenset({ghost_job_volume}))
    )
    check(
        "an in-scope volume the final inventory still lists is a reported survivor",
        "survived cleanup" in ghost_message and ghost_job_volume in ghost_message,
    )
    _first_volumes, _first_calls, first_inventory_message = (
        run_job_volume_cleanup_control(
            docker,
            jobs,
            inventory,
            faults=JobVolumeFaults(inventory_failures=frozenset({1}))
        )
    )
    check(
        "a failed volume inventory before reconciliation is reported, not skipped",
        "Docker volume inventory failed" in first_inventory_message,
    )
    _last_volumes, _last_calls, last_inventory_message = (
        run_job_volume_cleanup_control(
            docker,
            jobs,
            inventory,
            faults=JobVolumeFaults(inventory_failures=frozenset({2}))
        )
    )
    check(
        "a failed volume inventory after reconciliation is reported, not certified",
        "Docker volume inventory failed" in last_inventory_message,
    )


def selftest_job_volume_absence(tally: SelftestTally, jobs: JobVolumeFixture) -> None:
    """Arms: a volume reappearing inside the absence window is a survivor, and a durably absent one is not."""
    check = tally.check
    refused = tally.refused
    reappearing_clock = [0.0]
    reappearing_state = {"present": False, "probes": 0}

    def reappearing_daemon(
        arguments: Sequence[str], **_kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        """Fake daemon whose removed volume reappears once the clock advances."""
        call = tuple(arguments)
        if call == ("volume", "rm", jobs.live):
            return docker_completed(arguments)
        if call == ("volume", "inspect", jobs.live):
            reappearing_state["probes"] += 1
            if reappearing_state["present"]:
                return docker_completed(
                    arguments, stdout=json.dumps([{"Name": jobs.live}])
                )
            return docker_completed(
                arguments,
                1,
                stderr=f"Error response from daemon: get {jobs.live}: "
                "no such volume",
            )
        return docker_completed(
            arguments, 1, stderr=f"unexpected reappearing daemon call: {call}"
        )

    def reappear(duration: float) -> None:
        """Advance the fake clock and bring the volume back."""
        reappearing_clock[0] += duration
        reappearing_state["present"] = True

    refused(
        "a job volume reappearing inside the absence window is a reported survivor",
        lambda: remove_act_job_volume(
            jobs.live,
            context=CommandContext(use_sudo=False, cwd=pathlib.Path.cwd(), env={}),
            docker_command=reappearing_daemon,
            absence=AbsenceWindow(0.1, lambda: reappearing_clock[0], reappear),
        ),
    )
    check(
        "the absence window probed more than once before the volume reappeared",
        reappearing_state["probes"] >= 2,
    )
    reappearing_state.update(present=False, probes=0)
    reappearing_clock[0] = 0.0

    def stay_absent(duration: float) -> None:
        """Advance the fake clock with the volume still absent."""
        reappearing_clock[0] += duration

    certified: object = None
    try:
        certified = remove_act_job_volume(
            jobs.live,
            context=CommandContext(use_sudo=False, cwd=pathlib.Path.cwd(), env={}),
            docker_command=reappearing_daemon,
            absence=AbsenceWindow(0.1, lambda: reappearing_clock[0], stay_absent),
        )
    except Refusal as exc:
        certified = f"refused: {exc}"
    check(
        "a job volume absent for the whole window is certified removed",
        certified is True and reappearing_state["probes"] >= 2,
    )


def selftest_job_volume_mounts(
    tally: SelftestTally,
    docker: DockerFixture,
    jobs: JobVolumeFixture,
    inventory: list[dict[str, object]],
) -> None:
    """Arms: malformed mount metadata fails cleanup, and the leased name pattern is act's own."""
    check = tally.check
    refused = tally.refused
    owned_id = str(inventory[0]["Id"])
    def malformed_mount_control(mounts: object) -> str:
        """Cleanup message for an owned container whose Mounts metadata is ``mounts``."""
        state: dict[str, object] = {
            "volumes": set(),
            "containers": {owned_id},
            "network": True,
            "toolcache": True,
        }
        calls: list[tuple[str, ...]] = []
        observed: list[str] = []
        try:
            cleanup_owned_containers(
                jobs.boundary,
                context=CommandContext(use_sudo=False, cwd=pathlib.Path.cwd(), env={}),
                docker_command=job_volume_daemon(
                    docker,
                    state,
                    calls,
                    container={**inventory[0], "Mounts": mounts},
                    faults=JobVolumeFaults(),
                ),
                observed_volumes=observed,
            )
        except Refusal as exc:
            return str(exc)
        return ""

    check(
        "malformed owned-container mount metadata fails container cleanup",
        "malformed mount metadata" in malformed_mount_control(None)
        and "malformed volume name"
        in malformed_mount_control(
            [{"Type": "volume", "Name": "bad name", "Destination": "/x", "RW": True}]
        ),
    )
    check(
        "the job-volume name pattern is act's: no underscore, at most 63 stem bytes",
        not is_leased_act_job_volume(
            jobs.scope,
            "act-interrupt-selftest-a_b-" + "0" * 64,
        )
        and is_leased_act_job_volume(
            jobs.scope,
            "act-interrupt-selftest-" + "s" * 40 + "-" + "0" * 64,
        )
        and not is_leased_act_job_volume(
            jobs.scope,
            "act-interrupt-selftest-" + "s" * 41 + "-" + "0" * 64,
        ),
    )
    refused(
        "a workflow name whose prefix act would trim is refused",
        lambda: act_job_volume_prefix("x" * 60),
    )
    check(
        "a missing-volume report must name the volume it is about",
        not docker_reports_missing_volume(
            subprocess.CompletedProcess(
                [], 1, "", "Error response from daemon: get other: no such volume"
            ),
            jobs.live,
        )
        and docker_reports_missing_volume(
            subprocess.CompletedProcess(
                [],
                1,
                "",
                f"Error response from daemon: get {jobs.live}: no such volume",
            ),
            jobs.live,
        ),
    )


def selftest_job_volume_leftovers(
    tally: SelftestTally,
    docker: DockerFixture,
    jobs: JobVolumeFixture,
    inventory: list[dict[str, object]],
) -> None:
    """Arms: a job volume act left behind is removed and reported, and reconciliation needs a lease."""
    check = tally.check
    refused = tally.refused
    leftover_state: dict[str, object] = {
        "volumes": {jobs.orphan, jobs.rival},
        "containers": set(),
        "network": True,
        "toolcache": True,
    }
    leftover_calls: list[tuple[str, ...]] = []
    leftover_removed: list[str] = []
    try:
        leftover_removed = cleanup_act_job_volumes(
            jobs.boundary,
            [act_container_name("act", "interrupt-selftest/gone")],
            context=CommandContext(use_sudo=False, cwd=pathlib.Path.cwd(), env={}),
            docker_command=job_volume_daemon(
                docker,
                leftover_state,
                leftover_calls,
                container=inventory[0],
                faults=JobVolumeFaults(),
            ),
        )
    except Refusal as exc:
        leftover_removed = [f"refused: {exc}"]
    check(
        "a job volume act left after a workflow is removed and reported as leftover; "
        "an observed name the daemon no longer holds is not",
        leftover_removed == [jobs.orphan]
        and leftover_state["volumes"] == {jobs.rival},
    )
    refused(
        "reconciliation without a lease scope is refused",
        lambda: cleanup_act_job_volumes(
            replace(jobs.boundary, job_volume_prefixes=()),
            [],
            context=CommandContext(use_sudo=False, cwd=pathlib.Path.cwd(), env={}),
            docker_command=job_volume_daemon(
                docker,
                {"volumes": set(), "containers": set(), "network": True, "toolcache": True},
                [],
                container=inventory[0],
                faults=JobVolumeFaults(),
            ),
        ),
    )


def selftest_act_binary_pin(tally: SelftestTally) -> None:
    """Arms: other bytes are refused unrun, and only a private copy of the verified bytes runs."""
    check = tally.check
    with temporary_run_directory(False) as root:
        layout = make_layout(root, boundary_selftest_pull_request())
        marker = root / "forged-act-ran"
        forged = root / "forged-act"
        forged.write_text(f"#!/bin/sh\n: > '{marker}'\necho 'act version {REQUIRED_ACT_BUILD}'\n",
                          encoding="utf-8")
        forged.chmod(0o700)
        tally.refused("an executable with the pinned version text but other bytes is refused",
                      lambda: require_runtime(str(forged), False, layout, {"PATH": SAFE_PATH}))
        check("the refused executable was never invoked", not marker.exists())
        check("a refused executable leaves no private act directory", not (root / "act-bin").exists())
        selftest_private_act_copy(tally, root, forged, marker)
        copy = root / "verified-bin" / "act"
        require_supported_act_build(f"act version {REQUIRED_ACT_BUILD}\n")
        check("the version text the refused executable prints satisfies the label pin alone", True)
    check("the private act copy is removed with the run directory", not copy.exists())


def selftest_private_act_copy(tally: SelftestTally, root: pathlib.Path, forged: pathlib.Path,
                              marker: pathlib.Path) -> None:
    """Arms: the staged copy holds the verified bytes and keeps running them after a replacement."""
    check = tally.check
    installed = root / "installed-act"
    installed.write_text(f"#!/bin/sh\necho 'act version {REQUIRED_ACT_BUILD}'\necho verified\n",
                         encoding="utf-8")
    installed.chmod(0o700)
    verified = installed.read_bytes()
    digest = hashlib.sha256(verified).hexdigest()
    tally.refused("staging other bytes is refused",
                  lambda: stage_pinned_act_binary(str(forged), root / "refused-bin"))
    check("a refused staging creates no private directory", not (root / "refused-bin").exists())
    said = io.StringIO()
    with contextlib.redirect_stdout(said):
        copy = pathlib.Path(stage_pinned_act_binary(str(installed), root / "verified-bin", digest))
    check("the run's log names the act build and the SHA-256 of the bytes it runs",
          said.getvalue() == f"act-ci: act build {REQUIRED_ACT_BUILD}, SHA-256 {digest}\n")
    directory_info, copy_info = copy.parent.lstat(), copy.lstat()
    check("the private act directory is 0700 and owned by the runner",
          stat.S_IMODE(directory_info.st_mode) == 0o700 and directory_info.st_uid == os.getuid())
    check("the private act copy is a 0500 regular file holding the verified bytes",
          stat.S_ISREG(copy_info.st_mode) and stat.S_IMODE(copy_info.st_mode) == 0o500
          and copy.read_bytes() == verified)
    replacement = root / "installed-act.new"
    replacement.write_bytes(forged.read_bytes())
    replacement.chmod(0o700)
    os.replace(replacement, installed)
    ran = subprocess.run([str(copy)], check=True, capture_output=True, text=True).stdout
    check("after the original is replaced, the private copy still runs the verified bytes",
          ran.splitlines()[-1:] == ["verified"] and not marker.exists())
    tally.refused("the private act directory must be fresh",
                  lambda: stage_pinned_act_binary(str(installed), root / "verified-bin",
                                                  hashlib.sha256(installed.read_bytes()).hexdigest()))


def selftest_act_version(tally: SelftestTally) -> None:
    """Arms: only the audited act version is accepted."""
    check = tally.check
    refused = tally.refused
    check(
        "act version parser accepts the tested version",
        parse_act_version("act version 0.2.89") == SUPPORTED_ACT_VERSION,
    )
    require_supported_act_version(SUPPORTED_ACT_VERSION)
    require_supported_act_build("act version 0.2.89+milan-ci12")
    tally.refused("the upstream dispatcher cannot claim atomic fail-fast admission",
                  lambda: require_supported_act_build("act version 0.2.89"))
    tally.refused("a different scheduling patch cannot satisfy the runtime pin",
                  lambda: require_supported_act_build("act version 0.2.89+milan-ci1"))
    tally.refused("the build without the shared action directory fix cannot satisfy the runtime pin",
                  lambda: require_supported_act_build("act version 0.2.89+milan-ci11"))
    selftest_act_binary_pin(tally)
    check("the audited act version is accepted", True)
    refused(
        "an unaudited newer act version is refused",
        lambda: require_supported_act_version((0, 2, 90)),
    )
    refused(
        "unparseable act version is refused",
        lambda: parse_act_version("act unknown"),
    )


def successful_process(
    *_args: object, **_kwargs: object
) -> subprocess.CompletedProcess[object]:
    """A stand-in act process that always exits 0."""
    return subprocess.CompletedProcess([], 0)


def selftest_spawn_handoff(tally: SelftestTally) -> None:
    """Arm: a signal between spawn and Popen return still terminates the stored group."""
    check = tally.check
    spawn_handoff_trace: list[str] = []

    class SpawnHandoffProcess:
        pid = 987654320

    def signal_before_popen_return(
        *_args: object, **_kwargs: object
    ) -> subprocess.Popen[object]:
        """Spawn, then signal this process before the constructor returns."""
        spawn_handoff_trace.append("spawned")
        os.kill(os.getpid(), signal.SIGTERM)
        spawn_handoff_trace.append("constructor-returned")
        return SpawnHandoffProcess()  # type: ignore[return-value]

    def record_spawn_termination(
        process: subprocess.Popen[object],
        *,
        use_sudo: bool,
        primary: BaseException,
    ) -> None:
        """Record which process group was terminated."""
        del use_sudo, primary
        spawn_handoff_trace.append(f"terminated-{process.pid}")

    def repeat_signal_at_spawn_cleanup_entry() -> None:
        """Send a repeat signal on cleanup entry and record that it was ignored."""
        spawn_handoff_trace.append("cleanup-entered")
        os.kill(os.getpid(), signal.SIGHUP)
        spawn_handoff_trace.append("repeat-ignored")

    spawn_handoff_rc = run_with_cleanup_signals(
        lambda: run_act_process(
            ["act"],
            context=CommandContext(use_sudo=False, cwd=pathlib.Path.cwd(), env={}),
            seams=ProcessSeams(
                popen=signal_before_popen_return,
                terminate_group=record_spawn_termination,
                before_terminate_group=repeat_signal_at_spawn_cleanup_entry,
            ),
        ).returncode
    )
    check(
        "a signal after spawn but before Popen return terminates the stored group",
        spawn_handoff_rc == 128 + signal.SIGTERM
        and spawn_handoff_trace
        == [
            "spawned",
            "constructor-returned",
            "cleanup-entered",
            "repeat-ignored",
            "terminated-987654320",
        ],
    )


def check_surviving_group_refusal(
    tally: SelftestTally,
    trace: list[str],
    label: str,
    expected_error: str,
    expected_trace: Sequence[str],
    action: Callable[[], object],
) -> None:
    """Run `action` and check its refusal text and `trace` against the expectation."""
    trace.clear()
    error = ""
    try:
        action()
    except Refusal as exc:
        error = str(exc)
    tally.check(
        label,
        error == expected_error and trace == expected_trace,
    )


def selftest_surviving_group(tally: SelftestTally) -> None:
    """Arms: a successful act or host-command leader cannot leave a live process group."""
    surviving_group_trace: list[str] = []

    class SuccessfulLeader:
        def __init__(self, pid: int) -> None:
            self.pid = pid
            self.returncode = RC_OK

        def wait(self) -> int:
            """Record the wait and exit successfully."""
            surviving_group_trace.append(f"waited-{self.pid}")
            return RC_OK

        def communicate(self, timeout: float) -> tuple[str, str]:
            """Record the drain and return empty pipes."""
            del timeout
            surviving_group_trace.append(f"communicated-{self.pid}")
            return "", ""

    def spawn_successful_leader(
        process: SuccessfulLeader,
    ) -> Callable[..., subprocess.Popen[object]]:
        """A popen stand-in that returns `process` and records the spawn."""
        def spawn(*_args: object, **_kwargs: object) -> subprocess.Popen[object]:
            """Record the spawn and return the leader."""
            surviving_group_trace.append(f"spawned-{process.pid}")
            return process  # type: ignore[return-value]

        return spawn

    def report_surviving_group(process_group: int, *, use_sudo: bool) -> bool:
        """Report the group as still present."""
        del use_sudo
        surviving_group_trace.append(f"group-present-{process_group}")
        return True

    def contain_surviving_group(
        process: subprocess.Popen[object],
        *,
        use_sudo: bool,
        primary: BaseException,
    ) -> None:
        """Record the containment and the exception that caused it."""
        del use_sudo
        surviving_group_trace.append(
            f"contained-{process.pid}-{type(primary).__name__}"
        )

    act_leader = SuccessfulLeader(987654315)
    check_surviving_group_refusal(
        tally,
        surviving_group_trace,
        "a successful act leader cannot leave a live process group",
        "act process group survived its leader",
        [
            "spawned-987654315",
            "waited-987654315",
            "group-present-987654315",
            "contained-987654315-Refusal",
        ],
        lambda: run_act_process(
            ["act"],
            context=CommandContext(use_sudo=False, cwd=pathlib.Path.cwd(), env={}),
            seams=ProcessSeams(
                popen=spawn_successful_leader(act_leader),
                terminate_group=contain_surviving_group,
                group_exists=report_surviving_group,
            ),
        ),
    )

    host_leader = SuccessfulLeader(987654316)
    check_surviving_group_refusal(
        tally,
        surviving_group_trace,
        "a successful host-command leader cannot leave a live process group",
        "host command process group survived its leader",
        [
            "spawned-987654316",
            "communicated-987654316",
            "group-present-987654316",
            "contained-987654316-Refusal",
            "communicated-987654316",
        ],
        lambda: run_tracked_process_group_command(
            ["git", "status"],
            context=CommandContext(use_sudo=False, cwd=pathlib.Path.cwd(), env={}),
            timeout=1,
            seams=ProcessSeams(
                popen=spawn_successful_leader(host_leader),
                terminate_group=contain_surviving_group,
                group_exists=report_surviving_group,
            ),
        ),
    )


def selftest_nested_cleanup(tally: SelftestTally) -> None:
    """Arm: a repeat signal inside a tracked cleanup command cannot abort the tail."""
    check = tally.check
    nested_cleanup_trace: list[str] = []

    class NestedCleanupProcess:
        pid = 987654317
        returncode = 0

        def communicate(self, timeout: float) -> tuple[str, str]:
            """Record the cleanup command finishing."""
            del timeout
            nested_cleanup_trace.append("cleanup-command-finished")
            return "", ""

    def repeat_during_cleanup_popen(
        *_args: object, **_kwargs: object
    ) -> subprocess.Popen[str]:
        """Spawn the cleanup command and send a repeat signal before returning."""
        nested_cleanup_trace.append("cleanup-command-spawned")
        os.kill(os.getpid(), signal.SIGHUP)
        nested_cleanup_trace.append("repeat-ignored")
        return NestedCleanupProcess()  # type: ignore[return-value]

    def tracked_cleanup_after_first_signal() -> int:
        """Take a first signal, then run a tracked command in the cleanup tail."""
        try:
            os.kill(os.getpid(), signal.SIGTERM)
        finally:
            nested_cleanup_trace.append("cleanup-entered")
            run_tracked_process_group_command(
                ["docker", "network", "rm"],
                context=CommandContext(use_sudo=False, cwd=pathlib.Path.cwd(), env={}),
                timeout=1,
                seams=ProcessSeams(popen=repeat_during_cleanup_popen),
            )
            nested_cleanup_trace.append("cleanup-tail-finished")
        return RC_OK

    nested_cleanup_rc = run_with_cleanup_signals(
        tracked_cleanup_after_first_signal
    )
    check(
        "a repeat signal inside a tracked cleanup command cannot abort the tail",
        nested_cleanup_rc == 128 + signal.SIGTERM
        and nested_cleanup_trace
        == [
            "cleanup-entered",
            "cleanup-command-spawned",
            "repeat-ignored",
            "cleanup-command-finished",
            "cleanup-tail-finished",
        ],
    )


def selftest_docker_timeout(tally: SelftestTally) -> None:
    """Arm: a timed-out sudo Docker CLI is contained before rollback begins."""
    check = tally.check
    docker_timeout_trace: list[str] = []

    class DockerTimeoutProcess:
        pid = 987654318
        returncode = -signal.SIGKILL
        communicate_calls = 0

        def communicate(self, timeout: float) -> tuple[str, str]:
            """Time out on the first drain and succeed on the second."""
            self.communicate_calls += 1
            docker_timeout_trace.append(f"communicate-{self.communicate_calls}")
            if self.communicate_calls == 1:
                raise subprocess.TimeoutExpired(["docker"], timeout)
            return "", ""

    def spawn_timeout_command(
        *_args: object, **_kwargs: object
    ) -> subprocess.Popen[str]:
        """Spawn the timing-out Docker command stand-in."""
        docker_timeout_trace.append("spawned")
        return DockerTimeoutProcess()  # type: ignore[return-value]

    def contain_timeout_command(
        process: subprocess.Popen[object],
        *,
        use_sudo: bool,
        primary: BaseException,
    ) -> None:
        """Record that the group was contained."""
        del use_sudo, primary
        docker_timeout_trace.append(f"group-absent-{process.pid}")

    docker_timeout_caught = False
    try:
        run_tracked_process_group_command(
            ["docker", "volume", "create"],
            context=CommandContext(use_sudo=True, cwd=pathlib.Path.cwd(), env={}),
            timeout=0.01,
            seams=ProcessSeams(
                popen=spawn_timeout_command,
                terminate_group=contain_timeout_command,
            ),
        )
    except subprocess.TimeoutExpired:
        docker_timeout_caught = True
        docker_timeout_trace.append("rollback-entry")
    check(
        "a timed-out sudo Docker CLI is contained before rollback begins",
        docker_timeout_caught
        and docker_timeout_trace
        == [
            "spawned",
            "communicate-1",
            "group-absent-987654318",
            "communicate-2",
            "rollback-entry",
        ],
    )


def selftest_child_signal_mask(tally: SelftestTally) -> dict[str, str]:
    """Arm: spawned children inherit no cleanup-signal mask and honor SIGTERM; the child environment."""
    check = tally.check
    child_environment = {
        "PATH": SAFE_PATH,
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
    }
    with deferred_cleanup_signal_delivery():
        child_mask_probe = subprocess.run(
            [
                sys.executable,
                "-I",
                "-c",
                (
                    "import signal; "
                    "print(sorted(int(item) for item in "
                    "signal.pthread_sigmask(signal.SIG_BLOCK, set())))"
                ),
            ],
            env=child_environment,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=5,
            check=False,
        )
    with deferred_cleanup_signal_delivery():
        term_probe = subprocess.Popen(
            [sys.executable, "-I", "-c", "import time; time.sleep(30)"],
            env=child_environment,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    os.kill(term_probe.pid, signal.SIGTERM)
    try:
        term_probe_status = term_probe.wait(timeout=5)
    except subprocess.TimeoutExpired:
        term_probe.kill()
        term_probe.wait(timeout=5)
        term_probe_status = 0
    try:
        inherited_mask = {
            int(item) for item in json.loads(child_mask_probe.stdout or "[]")
        }
    except (json.JSONDecodeError, TypeError, ValueError):
        inherited_mask = set(CLEANUP_SIGNALS)
    check(
        "spawned children inherit no cleanup-signal mask and honor SIGTERM",
        child_mask_probe.returncode == 0
        and inherited_mask.isdisjoint(CLEANUP_SIGNALS)
        and term_probe_status == -signal.SIGTERM,
    )
    return child_environment


@contextlib.contextmanager
def selftest_child_subreaper() -> Iterator[None]:
    """Give orphaned probe zombies a reaper even under act's bare PID 1."""
    libc = ctypes.CDLL(None, use_errno=True)
    try:
        prctl = libc.prctl
    except AttributeError:
        yield
        return
    current = ctypes.c_int()
    if prctl(37, ctypes.byref(current), 0, 0, 0) != 0:
        error = ctypes.get_errno()
        raise Refusal(
            f"self-test cannot inspect child subreaper state: errno {error}"
        )
    if prctl(36, 1, 0, 0, 0) != 0:
        error = ctypes.get_errno()
        raise Refusal(
            f"self-test cannot enable child subreaper: errno {error}"
        )
    try:
        yield
    finally:
        if prctl(36, current.value, 0, 0, 0) != 0:
            error = ctypes.get_errno()
            raise Refusal(
                f"self-test cannot restore child subreaper: errno {error}"
            )


def reap_adopted_process_group(process_group: int) -> None:
    """Reap only orphaned probe descendants adopted from one command PGID."""
    if process_group <= 1:
        return
    while True:
        try:
            waited, _raw_status = os.waitpid(-process_group, os.WNOHANG)
        except ChildProcessError:
            return
        if waited == 0:
            return


def await_recorded_probe_pids(
    ready_path: pathlib.Path,
) -> tuple[int, int, int] | None:
    """The (leader, child, PGID) the probe wrote, or None if it never did."""
    ready_deadline = time.monotonic() + 10
    while time.monotonic() < ready_deadline:
        try:
            fields = tuple(
                int(item) for item in ready_path.read_text().split()
            )
        except (FileNotFoundError, OSError, UnicodeError, ValueError):
            fields = ()
        if len(fields) == 3 and all(item > 1 for item in fields):
            return (fields[0], fields[1], fields[2])
        time.sleep(0.05)
    return None


def await_probe_runner_exit(runner_pid: int, process_group: int) -> int:
    """Reap the forked runner, killing it if it will not finish in time; its exit code."""
    # The production boundary may consume its complete 10 s INT, 10 s TERM,
    # and 5 s KILL escalation before it can report containment.
    exit_deadline = time.monotonic() + 35
    while time.monotonic() < exit_deadline:
        reap_adopted_process_group(process_group)
        waited, raw_status = os.waitpid(runner_pid, os.WNOHANG)
        if waited == runner_pid:
            return os.waitstatus_to_exitcode(raw_status)
        time.sleep(0.05)
    try:
        os.kill(runner_pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    _waited, raw_status = os.waitpid(runner_pid, 0)
    return os.waitstatus_to_exitcode(raw_status)


def prove_probe_group_absent(process_group: int) -> bool:
    """Whether the recorded PGID went away on its own.

    A group that did not is a failed check, so this also tears it down rather
    than leaving the rest of the self-test to inherit it.
    """
    if not (process_group > 1 and process_group != os.getpgrp()):
        return False
    absence_deadline = time.monotonic() + 3
    while time.monotonic() < absence_deadline:
        reap_adopted_process_group(process_group)
        try:
            if not process_group_exists(process_group, use_sudo=False):
                return True
        except Refusal:
            pass
        time.sleep(0.05)
    try:
        # Test cleanup first gives a cooperative leader a chance to
        # reap its child. This keeps a deliberately failed mutation
        # from stranding an unkillable zombie under a non-reaping
        # container PID 1.
        os.killpg(process_group, signal.SIGTERM)
    except ProcessLookupError:
        pass
    cleanup_deadline = time.monotonic() + 3
    while time.monotonic() < cleanup_deadline:
        reap_adopted_process_group(process_group)
        try:
            if not process_group_exists(process_group, use_sudo=False):
                break
        except Refusal:
            pass
        time.sleep(0.05)
    try:
        if process_group_exists(process_group, use_sudo=False):
            os.killpg(process_group, signal.SIGKILL)
    except (ProcessLookupError, Refusal):
        pass
    cleanup_deadline = time.monotonic() + 3
    while time.monotonic() < cleanup_deadline:
        reap_adopted_process_group(process_group)
        try:
            if not process_group_exists(process_group, use_sudo=False):
                break
        except Refusal:
            pass
        time.sleep(0.05)
    return False


def process_directed_signal_probe_under_reaper(
    action: Callable[[], int],
    *,
    ready_path: pathlib.Path,
    sent_signal: int,
) -> bool:
    """Signal a runner and prove its recorded command PGID is gone."""
    try:
        ready_path.unlink()
    except FileNotFoundError:
        pass
    runner_pid = os.fork()
    if runner_pid == 0:
        try:
            exit_status = action()
        except BaseException:
            exit_status = 99
        os._exit(exit_status)

    recorded = await_recorded_probe_pids(ready_path)
    if recorded is not None:
        os.kill(runner_pid, sent_signal)
    else:
        os.kill(runner_pid, signal.SIGKILL)

    process_group = recorded[2] if recorded is not None else -1
    runner_status = await_probe_runner_exit(runner_pid, process_group)
    group_absent = prove_probe_group_absent(process_group)

    passed = (
        recorded is not None
        and recorded[0] != recorded[1]
        and runner_status == 128 + sent_signal
        and group_absent
    )
    if not passed:
        print(
            "process-directed signal probe detail: "
            f"signal={signal.Signals(sent_signal).name} "
            f"runner={runner_pid} recorded={recorded!r} "
            f"runner_status={runner_status!r} group_absent={group_absent} "
            f"parent_pgrp={os.getpgrp()}",
            file=sys.stderr,
        )
    return passed


def process_directed_signal_probe(
    action: Callable[[], int],
    *,
    ready_path: pathlib.Path,
    sent_signal: int,
) -> bool:
    """Run the probe with this process as child subreaper."""
    with selftest_child_subreaper():
        return process_directed_signal_probe_under_reaper(
            action,
            ready_path=ready_path,
            sent_signal=sent_signal,
        )


def process_directed_capture_probe(
    command: Sequence[str],
    *,
    cwd: pathlib.Path,
    env: Mapping[str, str],
    ready_path: pathlib.Path,
    sent_signal: int,
) -> bool:
    """Whether a signal during `capture` of `command` contains the whole command tree."""
    def run_probe_command() -> int:
        """Capture the command; reaching the return means it was not interrupted."""
        capture(
            command,
            cwd=cwd,
            env=env,
            description="process-directed capture self-test",
        )
        return RC_FAILED

    return process_directed_signal_probe(
        lambda: run_with_cleanup_signals(run_probe_command),
        ready_path=ready_path,
        sent_signal=sent_signal,
    )


def noncooperative_tree_program() -> str:
    """A leader that spawns a sleeping child, reports both PIDs and its PGID, then ignores signals."""
    return (
        f"#!{sys.executable}\n"
        "import os, pathlib, subprocess, sys, time\n"
        "child = subprocess.Popen([sys.executable, '-I', '-c', "
        "'import time; time.sleep(300)'], stdout=subprocess.DEVNULL, "
        "stderr=subprocess.DEVNULL)\n"
        "pathlib.Path(os.environ['ACT_CI_PIDFILE']).write_text("
        "f'{os.getpid()} {child.pid} {os.getpgrp()}')\n"
        "time.sleep(300)\n"
    )


def cooperative_tree_program() -> str:
    """A leader that spawns a child, reports both PIDs and its PGID, and exits 128+signum on a signal."""
    return (
        f"#!{sys.executable}\n"
        "import os, pathlib, signal, subprocess, sys\n"
        "child = subprocess.Popen([sys.executable, '-I', '-c', "
        "'import signal,time; signal.signal(signal.SIGINT, "
        "signal.SIG_DFL); time.sleep(300)'])\n"
        "def terminate(signum, _frame):\n"
        "    try:\n"
        "        child.terminate()\n"
        "    except ProcessLookupError:\n"
        "        pass\n"
        "    try:\n"
        "        child.wait(timeout=5)\n"
        "    except subprocess.TimeoutExpired:\n"
        "        child.kill()\n"
        "        child.wait(timeout=5)\n"
        "    raise SystemExit(128 + signum)\n"
        "for item in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):\n"
        "    signal.signal(item, terminate)\n"
        "pathlib.Path(os.environ['ACT_CI_PIDFILE']).write_text("
        "f'{os.getpid()} {child.pid} {os.getpgrp()}')\n"
        "while True:\n"
        "    signal.pause()\n"
    )


def selftest_captured_tree_probes(
    tally: SelftestTally,
    capture_probe_root: pathlib.Path,
    child_environment: Mapping[str, str],
) -> None:
    """Arms: a process-directed TERM or HUP during `capture` contains a non-cooperative child tree."""
    check = tally.check
    tree_helper = capture_probe_root / "noncooperative-tree.py"
    tree_helper.write_text(noncooperative_tree_program(), encoding="utf-8")
    tree_helper.chmod(0o755)
    for sent_signal in CLEANUP_SIGNALS:
        tree_ready = capture_probe_root / f"tree-{sent_signal}.ready"
        check(
            f"process-directed {signal.Signals(sent_signal).name} "
            "contains a captured child tree",
            process_directed_capture_probe(
                [sys.executable, "-I", str(tree_helper)],
                cwd=capture_probe_root,
                env={
                    **child_environment,
                    "ACT_CI_PIDFILE": str(tree_ready),
                },
                ready_path=tree_ready,
                sent_signal=sent_signal,
            ),
        )


def selftest_main_entry_probe(tally: SelftestTally, capture_probe_root: pathlib.Path) -> None:
    """Arm: production main, interrupted during its first repository lookup, contains the lookup's tree."""
    check = tally.check
    entry_helper_root = capture_probe_root / "entry-bin"
    entry_helper_root.mkdir()
    fake_gh = entry_helper_root / "gh"
    fake_gh.write_text(cooperative_tree_program(), encoding="utf-8")
    fake_gh.chmod(0o755)
    entry_ready = capture_probe_root / "entry.ready"
    original_safe_path = SAFE_PATH

    def run_main_entry_probe() -> int:
        """Run production main against a stub gh that reports its PIDs."""
        # This runs in the forked probe child, which os._exit discards, so
        # the module attribute is patched in place rather than rebound. The
        # synthetic booking ends at CPU 63, so the host count is patched as
        # in the other main-path probes; a smaller host would refuse it.
        with mock.patch.object(
            sys.modules[__name__],
            "SAFE_PATH",
            f"{entry_helper_root}:{original_safe_path}",
        ), mock.patch.object(os, "cpu_count", return_value=512):
            os.environ["ACT_CI_PIDFILE"] = str(entry_ready)
            for name in INHERITED_DOCKER_VARIABLES:
                os.environ.pop(name, None)
            return main([str(pathlib.Path(__file__)), "--pr", "1", "--cpu-ranges", ",".join(BOOKED_CPU_RANGES.get())])

    check(
        "production main contains an interrupted early repository lookup",
        process_directed_signal_probe(
            run_main_entry_probe,
            ready_path=entry_ready,
            sent_signal=signal.SIGTERM,
        ),
    )


def selftest_git_remote_helper_probes(
    tally: SelftestTally,
    capture_probe_root: pathlib.Path,
) -> None:
    """Arms: a process-directed TERM or HUP during a fetch contains the Git remote-helper tree."""
    check = tally.check
    git_repo = capture_probe_root / "repo"
    git_repo.mkdir()
    git_env = git_environment(capture_probe_root)
    capture(
        [*git_prefix(), "init", "--quiet", str(git_repo)],
        cwd=capture_probe_root,
        env=git_env,
        description="Git interruption self-test repository creation",
    )
    capture(
        [
            *git_prefix(),
            "-C",
            str(git_repo),
            "remote",
            "add",
            "origin",
            "https://example.invalid/milan-act-ci-probe.git",
        ],
        cwd=capture_probe_root,
        env=git_env,
        description="Git interruption self-test remote creation",
    )
    helper_root = capture_probe_root / "git-exec"
    helper_root.mkdir()
    remote_helper = helper_root / "git-remote-https"
    remote_helper.write_text(noncooperative_tree_program(), encoding="utf-8")
    remote_helper.chmod(0o755)
    fetch_command = [
        *git_prefix(),
        "-C",
        str(git_repo),
        "fetch",
        "--force",
        "--no-tags",
        "origin",
    ]
    for sent_signal in CLEANUP_SIGNALS:
        git_ready = capture_probe_root / f"git-{sent_signal}.ready"
        probe_env = {
            **git_env,
            "GIT_EXEC_PATH": str(helper_root),
            "ACT_CI_PIDFILE": str(git_ready),
        }
        check(
            f"process-directed {signal.Signals(sent_signal).name} "
            "contains a Git remote-helper tree",
            process_directed_capture_probe(
                fetch_command,
                cwd=git_repo,
                env=probe_env,
                ready_path=git_ready,
                sent_signal=sent_signal,
            ),
        )


def selftest_remote_change(
    tally: SelftestTally,
    fixture: SelftestFixture,
    fixture_run: ValidatedRun,
) -> None:
    """Arms: remote movement across an act process is refused, except a moved recorded base oid, which is noted."""
    check = tally.check
    refused = tally.refused
    pr = fixture.pr
    def execute_with_remote_change(changed: PullRequest) -> int:
        """Run the act boundary with the PR re-read as `changed` after the process."""
        answers = iter((pr, changed))

        def moving_query(_number: int, _repository: str) -> PullRequest:
            """Answer the pinned PR first, then the changed one."""
            return next(answers)

        return execute_act_boundary(
            ["act"],
            run=fixture_run,
            context=CommandContext(use_sudo=False, cwd=ROOT, env={}),
            integrity_check=lambda: None,
            seams=SpawnSeams(query=moving_query, run_process=successful_process),
        )

    for label, changed in (
        ("head SHA", replace(pr, head_sha="4" * 40)),
        ("state", replace(pr, state="CLOSED")),
        ("draft state", replace(pr, draft=True)),
        ("base ref", replace(pr, base_ref="main")),
    ):
        refused(
            f"remote {label} movement across an act process is refused",
            lambda changed=changed: execute_with_remote_change(changed),
        )

    check(
        "recorded base oid movement is noted without discarding exact-head "
        "evidence",
        execute_with_remote_change(replace(pr, base_sha="5" * 40)) == RC_OK,
    )


def selftest_act_signal_window(
    tally: SelftestTally, fixture: SelftestFixture, fixture_run: ValidatedRun
) -> None:
    """Arms: inside the CPU-range monitor's hold, act's boundary reopens the cleanup signals for act alone (#730)."""
    check = tally.check
    seen: list[set[int]] = []

    def act_process(*_args: object, **_kwargs: object) -> subprocess.CompletedProcess[object]:
        """A stand-in act that records the cleanup signals blocked while it runs, then takes a SIGTERM."""
        seen.append(set(CLEANUP_SIGNALS) & signal.pthread_sigmask(signal.SIG_BLOCK, ()))
        signal.raise_signal(signal.SIGTERM)
        seen.append({0})
        return subprocess.CompletedProcess([], 0)

    def boundary(run_process: Callable[..., subprocess.CompletedProcess[object]]) -> tuple[int, set[int]]:
        """(the signal that ended it, cleanup signals blocked after) of act's boundary run inside a hold."""
        raised = 0
        with cleanup_termination_signals():
            try:
                execute_act_boundary(
                    ["act"],
                    run=fixture_run,
                    context=CommandContext(use_sudo=False, cwd=ROOT, env={}),
                    integrity_check=lambda: None,
                    seams=SpawnSeams(query=lambda _number, _repository: fixture.pr, run_process=run_process),
                )
            except TerminationRequest as exc:
                raised = exc.signum
            return raised, set(CLEANUP_SIGNALS) & signal.pthread_sigmask(signal.SIG_BLOCK, ())

    previous = signal.pthread_sigmask(signal.SIG_BLOCK, CLEANUP_SIGNALS)
    try:
        during = boundary(act_process)
        returned = boundary(successful_process)
        signal.raise_signal(signal.SIGHUP)
        held = boundary(act_process)
    finally:
        left = settle_cleanup_signals(previous)
    check(
        "inside the CPU-range monitor's hold, act's boundary runs act with INT, TERM and HUP "
        "unblocked, so a SIGTERM during act raises at once, and the hold is back after the boundary "
        "raises or returns",
        seen[:1] == [set()]
        and during == (signal.SIGTERM, set(CLEANUP_SIGNALS))
        and returned == (0, set(CLEANUP_SIGNALS)),
    )
    check(
        "a SIGHUP held before act's boundary is delivered as the boundary opens, before act starts, "
        "and the hold is back after it",
        held == (signal.SIGHUP, set(CLEANUP_SIGNALS)) and len(seen) == 1 and not left,
    )
    for signum, pending in itertools.product(CLEANUP_SIGNALS, (False, True)):
        passed, evidence = act_interrupt_signal_case(fixture, fixture_run, signum, pending)
        where = "pending before act" if pending else "during act"
        check(
            f"first {signal.Signals(signum).name} {where}, no earlier failure: "
            f"conventional status and only the interrupt diagnostic, cleanup complete ({evidence})", passed,
        )
    selftest_act_closing_signal(tally, fixture, fixture_run)


def act_interrupt_signal_case(
    fixture: SelftestFixture, fixture_run: ValidatedRun, signum: int, pending: bool
) -> tuple[bool, str]:
    """Deliver a first signal through the real monitor and boundary; require only its conventional diagnostic (#730)."""
    trail: list[str] = []
    stream = FakeEventStream([], trail=trail)
    stream.stdout = HeldEventPipe([], stream.contained, stream.contained, trail)
    context = CommandContext(use_sudo=False, cwd=ROOT, env={})
    started: list[set[int]] = []
    masks: list[set[int]] = []
    outcome: BaseException | int | None = None
    stderr = io.StringIO()

    def act_process(*_args: object, **_kwargs: object) -> subprocess.CompletedProcess[object]:
        """Record the open window and deliver the signal during act without an external process."""
        started.append(set(CLEANUP_SIGNALS) & signal.pthread_sigmask(signal.SIG_BLOCK, ()))
        if not pending:
            signal.raise_signal(signum)
        trail.append("act returned")
        return subprocess.CompletedProcess([], 0)

    def contain(*_args: object, **_kwargs: object) -> None:
        """Record the restored hold and release the real reader during containment."""
        masks.append(set(CLEANUP_SIGNALS) & signal.pthread_sigmask(signal.SIG_BLOCK, ()))
        trail.append("contained")
        stream.contained.set()

    def action() -> int:
        """Hold the pending signal in the monitor or deliver it during the interruptible act call."""
        try:
            with job_cpu_range_monitor(
                DockerBoundary(token="a" * 32, name="interrupt-signal-probe"), ("4-7",), context=context,
                seams=ProcessSeams(popen=lambda *_args, **_kwargs: stream, terminate_group=contain),
            ):
                if pending:
                    signal.raise_signal(signum)
                return execute_act_boundary(
                    ["act"], run=fixture_run, context=context, integrity_check=lambda: None,
                    seams=SpawnSeams(query=lambda *_args: fixture.pr, run_process=act_process),
                )
        finally:
            if not stream.stdout.closed:
                trail.append("pipe open")
            if any(thread.name == "act-ci-cpu-range-monitor" for thread in threading.enumerate()):
                trail.append("reader alive")
            trail.append("outer teardown")

    incoming = signal.pthread_sigmask(signal.SIG_BLOCK, ())
    with mock.patch.object(sys.modules[__name__], "require_tool", fake_host_tool), \
            contextlib.redirect_stderr(stderr):
        try:
            outcome = run_with_cleanup_signals(action)
        except BaseException as exc:
            outcome = exc
        finally:
            remaining = signal.pthread_sigmask(signal.SIG_BLOCK, ()) != incoming
            left = settle_cleanup_signals(incoming)
            stream.contained.set()
            for thread in threading.enumerate():
                if thread.name == "act-ci-cpu-range-monitor":
                    thread.join(timeout=10)
    diagnostic = stderr.getvalue()
    name = signal.Signals(signum).name
    passed = (
        outcome == 128 + signum and diagnostic == f"act-ci: interrupted by {name} after cleanup\n"
        and started == ([] if pending else [set()]) and masks == [set(CLEANUP_SIGNALS)]
        and trail == ["contained", "stream ended", "outer teardown"]
        and stream.stdout.closed and not remaining and not left
    )
    return passed, f"outcome={outcome!r}, started={started!r}, stderr={diagnostic!r}, trail={trail!r}"


def act_closing_signal_case(
    fixture: SelftestFixture,
    fixture_run: ValidatedRun,
    signum: int,
    line: int,
    earlier: BaseException | None,
) -> tuple[bool, str]:
    """Deliver a first signal at one closing restore of the real act boundary; prove precedence and cleanup (#730)."""
    trail: list[str] = []
    stream = FakeEventStream([], trail=trail)
    stream.stdout = HeldEventPipe([], stream.contained, stream.contained, trail)
    context = CommandContext(use_sudo=False, cwd=ROOT, env={})
    fired: list[BaseException | None] = []
    masks: list[set[int]] = []
    checks: list[None] = []
    outcome: BaseException | int | None = None
    stderr = io.StringIO()

    def integrity() -> None:
        """Fail the closing integrity check, after the stand-in act has run interruptibly."""
        checks.append(None)
        if len(checks) == 2 and earlier is not None:
            raise earlier

    def act_process(*_args: object, **_kwargs: object) -> subprocess.CompletedProcess[object]:
        """Record act's open signal window without starting any external process."""
        masks.append(set(CLEANUP_SIGNALS) & signal.pthread_sigmask(signal.SIG_BLOCK, ()))
        return subprocess.CompletedProcess([], 0)

    def contain(*_args: object, **_kwargs: object) -> None:
        """Record the restored mask at containment and release the reader."""
        masks.append(set(CLEANUP_SIGNALS) & signal.pthread_sigmask(signal.SIG_BLOCK, ()))
        trail.append("contained")
        stream.contained.set()

    def trace(frame: object, event: str, _arg: object) -> object:
        """Inject before the chosen mask call, while retaining the active exception as evidence."""
        if (not fired and event == "line"
                and frame.f_code is execute_act_boundary.__code__  # type: ignore[attr-defined]
                and frame.f_lineno == line):  # type: ignore[attr-defined]
            fired.append(sys.exception())
            signal.raise_signal(signum)
        return trace

    def action() -> int:
        """Run the real monitor and act boundary; inspect the obligations at outer teardown."""
        try:
            with job_cpu_range_monitor(
                DockerBoundary(token="a" * 32, name="closing-signal-probe"), ("4-7",), context=context,
                seams=ProcessSeams(popen=lambda *_args, **_kwargs: stream, terminate_group=contain),
            ):
                try:
                    return execute_act_boundary(
                        ["act"], run=fixture_run, context=context, integrity_check=integrity,
                        seams=SpawnSeams(query=lambda *_args: fixture.pr, run_process=act_process),
                    )
                finally:
                    masks.append(set(CLEANUP_SIGNALS) & signal.pthread_sigmask(signal.SIG_BLOCK, ()))
        finally:
            if not stream.stdout.closed:
                trail.append("pipe open")
            if any(thread.name == "act-ci-cpu-range-monitor" for thread in threading.enumerate()):
                trail.append("reader alive")
            trail.append("outer teardown")

    incoming = signal.pthread_sigmask(signal.SIG_BLOCK, ())
    previous = sys.gettrace()
    with mock.patch.object(sys.modules[__name__], "require_tool", fake_host_tool), \
            contextlib.redirect_stderr(stderr):
        try:
            sys.settrace(trace)
            outcome = run_with_cleanup_signals(action)
        except BaseException as exc:
            outcome = exc
            if isinstance(exc, Refusal):
                print(f"act-ci: REFUSED: {exc}", file=sys.stderr)
        finally:
            sys.settrace(previous)
            remaining = signal.pthread_sigmask(signal.SIG_BLOCK, ()) != incoming
            pending = settle_cleanup_signals(incoming)
            stream.contained.set()
            for thread in threading.enumerate():
                if thread.name == "act-ci-cpu-range-monitor":
                    thread.join(timeout=10)
    diagnostic = stderr.getvalue()
    name = signal.Signals(signum).name
    precedence = (
        outcome is earlier and f"TerminationRequest: {name}" in diagnostic
        and "the failure already propagating is kept" in diagnostic
        and (not isinstance(earlier, Refusal) or f"REFUSED: {earlier}" in diagnostic)
    ) if earlier is not None else (
        outcome == 128 + signum and diagnostic == f"act-ci: interrupted by {name} after cleanup\n"
    )
    clean = (
        fired == [earlier] and masks == [set(), set(CLEANUP_SIGNALS), set(CLEANUP_SIGNALS)]
        and trail == ["contained", "stream ended", "outer teardown"]
        and stream.stdout.closed and not remaining and not pending
    )
    return clean and precedence, f"outcome={outcome!r}, fired={fired!r}, masks={masks!r}, trail={trail!r}"


def selftest_act_closing_signal(
    tally: SelftestTally, fixture: SelftestFixture, fixture_run: ValidatedRun
) -> None:
    """Arms: signals at the real boundary's closing restores preserve its active failure, hold and cleanup (#730)."""
    source = pathlib.Path(__file__).read_text(encoding="utf-8")
    boundary = next(node for node in ast.parse(source).body
                    if isinstance(node, ast.FunctionDef) and node.name == "execute_act_boundary")
    restores = sorted(node.finalbody[0].lineno for node in ast.walk(boundary)
                      if isinstance(node, ast.Try) and node.finalbody)
    for signum, line, failure in itertools.product(
        CLEANUP_SIGNALS, restores, (None, Refusal("original integrity failure"), RuntimeError("original failure"))
    ):
        passed, evidence = act_closing_signal_case(fixture, fixture_run, signum, line, failure)
        tally.check(
            f"first {signal.Signals(signum).name} at act closing restore line {line}, "
            f"earlier {type(failure).__name__}: preserves outcome and completes containment, "
            f"reader completion and pipe close before teardown ({evidence})", passed,
        )


def selftest_interrupt_probe_signal_window(tally: SelftestTally, docker: DockerFixture) -> None:
    """Arms: the live interruption probe also opens its signal window inside the CPU monitor's hold, offline (#730)."""
    monitor = InterruptMonitor(context=docker.context, boundary=docker.boundary)
    monitor.frozen.set()
    monitor.launched_process_group = 424242
    seen: list[set[int]] = []

    def interrupted(*_args: object, **_kwargs: object) -> subprocess.CompletedProcess[object]:
        """Observe act's signal mask, then deliver the gate's expected SIGINT."""
        seen.append(set(CLEANUP_SIGNALS) & signal.pthread_sigmask(signal.SIG_BLOCK, ()))
        signal.raise_signal(signal.SIGINT)
        seen.append({0})
        return subprocess.CompletedProcess([], 0)

    previous = signal.pthread_sigmask(signal.SIG_BLOCK, CLEANUP_SIGNALS)
    try:
        with mock.patch.multiple(
            sys.modules[__name__],
            run_act_process=interrupted,
            require_act_job_volumes_absent=lambda *_args, **_kwargs: None,
            process_group_exists=lambda *_args, **_kwargs: False,
        ), cleanup_termination_signals():
            interrupt_live_act(["act"], monitor)
            after = set(CLEANUP_SIGNALS) & signal.pthread_sigmask(signal.SIG_BLOCK, ())
    finally:
        left = settle_cleanup_signals(previous)
    tally.check(
        "the live interruption probe unblocks INT, TERM and HUP inside the CPU monitor's hold, "
        "takes its expected SIGINT immediately, and restores the hold before returning",
        seen == [set()] and after == set(CLEANUP_SIGNALS) and not left,
    )


def selftest_run_directory_rollback(tally: SelftestTally) -> None:
    """Arms: a signal or a stat failure right after run-directory creation reconciles the accepted path."""
    check = tally.check
    refused = tally.refused
    acquisition_parent = pathlib.Path(tempfile.gettempdir()).resolve()
    interrupted_run_lease = RunDirectoryLease(acquisition_parent)

    def interrupt_after_run_create() -> None:
        """Raise SIGTERM's TerminationRequest once the directory exists."""
        raise TerminationRequest(signal.SIGTERM)

    interrupted_run_signal = 0
    try:
        make_run_directory(
            interrupted_run_lease,
            after_create=interrupt_after_run_create,
        )
    except TerminationRequest as exc:
        interrupted_run_signal = exc.signum
    check(
        "a signal after run-directory creation reconciles the accepted path",
        interrupted_run_signal == signal.SIGTERM
        and interrupted_run_lease.accepted
        and interrupted_run_lease.released
        and interrupted_run_lease.path is not None
        and not interrupted_run_lease.path.exists(),
    )

    failed_stat_lease = RunDirectoryLease(acquisition_parent)

    def failed_run_stat(_path: pathlib.Path) -> os.stat_result:
        """Fail the post-create inspection."""
        raise OSError("injected post-create stat failure")

    refused(
        "a post-create run-directory stat failure is reconciled",
        lambda: make_run_directory(
            failed_stat_lease,
            inspect_path=failed_run_stat,
        ),
    )
    check(
        "the stat-failure path is absent after acquisition rollback",
        failed_stat_lease.accepted
        and failed_stat_lease.released
        and failed_stat_lease.path is not None
        and not failed_stat_lease.path.exists(),
    )


def selftest_sudo_cleanup_failures(tally: SelftestTally) -> None:
    """Arms: a failed or unlaunchable sudo chown cannot report cleanup success."""
    refused = tally.refused
    cleanup = make_run_directory()

    def failed_chown(
        *_args: object, **_kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        """A chown stand-in that fails."""
        return subprocess.CompletedProcess([], 1, "", "injected chown failure")

    refused(
        "sudo chown failure cannot report cleanup success",
        lambda: cleanup_run_directory(
            cleanup,
            True,
            run_command=failed_chown,
            sudo_binary="sudo",
        ),
    )
    shutil.rmtree(cleanup.path)

    cleanup = make_run_directory()

    def failed_chown_launch(
        *_args: object, **_kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        """A chown stand-in that cannot launch."""
        raise OSError("injected chown launch failure")

    refused(
        "sudo chown launch failure is a cleanup refusal",
        lambda: cleanup_run_directory(
            cleanup,
            True,
            run_command=failed_chown_launch,
            sudo_binary="sudo",
        ),
    )
    shutil.rmtree(cleanup.path)


def selftest_installed_runner(tally: SelftestTally, fixture: SelftestFixture) -> None:
    """Arms: a content-pinned immutable runner install is accepted only with the right pin, place, and options."""
    check = tally.check
    refused = tally.refused
    repository = fixture.repository
    with tempfile.TemporaryDirectory(prefix="act-ci-install-selftest-") as raw_temp:
        install_root = pathlib.Path(raw_temp)
        installed = install_root / "trusted" / "act_ci.py"
        installed.parent.mkdir()
        installed.write_text("audited runner\n", encoding="utf-8")
        installed.chmod(0o555)
        digest = hashlib.sha256(installed.read_bytes()).hexdigest()
        validate_installed_runner_file(installed, digest, install_root / "candidate")
        check("content-pinned immutable runner installation is accepted", True)
        refused(
            "installed runner with the wrong content pin is refused",
            lambda: validate_installed_runner_file(
                installed, "0" * 64, install_root / "candidate"
            ),
        )
        refused(
            "runner installed inside the candidate worktree is refused",
            lambda: validate_installed_runner_file(installed, digest, install_root),
        )
        refused(
            "bootstrap install requires explicit repository and worktree",
            lambda: validate_bootstrap_options(digest, None, None),
        )
        validate_bootstrap_options(digest, repository, install_root / "candidate")
        check("bootstrap accepts both explicit identity arguments", True)


def selftest_cleanup_failures(tally: SelftestTally) -> None:
    """Arms: a failed removal or a replacement symlink cannot masquerade as completed cleanup."""
    refused = tally.refused
    cleanup = make_run_directory()

    def failed_remove(_path: pathlib.Path) -> None:
        """A removal stand-in that fails."""
        raise OSError("injected removal failure")

    refused(
        "directory removal failure cannot report cleanup success",
        lambda: cleanup_run_directory(cleanup, False, remove_tree=failed_remove),
    )
    shutil.rmtree(cleanup.path)

    cleanup = make_run_directory()
    shutil.rmtree(cleanup.path)
    cleanup.path.symlink_to(cleanup.path / "missing-target")
    refused(
        "broken replacement symlink cannot masquerade as completed cleanup",
        lambda: cleanup_run_directory(cleanup, False),
    )
    cleanup.path.unlink()


def selftest_git_fixture(root: pathlib.Path, pr: PullRequest) -> GitFixture:
    """A scratch repository beneath `root` with the docs workflow committed at a base and a head."""
    repo = root / "repo"
    repo.mkdir()
    git = require_tool("git")
    test_env = git_environment(root)

    def test_git(*arguments: str) -> str:
        """Stripped stdout of one git command in the self-test repository."""
        return capture(
            [git, "-c", "core.hooksPath=/dev/null", "-C", str(repo), *arguments],
            cwd=repo,
            env=test_env,
            description="self-test git command",
        )

    test_git("init", "--quiet")
    test_git("config", "user.name", "act-ci selftest")
    test_git("config", "user.email", "act-ci@example.invalid")
    workflow_path = repo / WORKFLOWS["docs"]
    workflow_path.parent.mkdir(parents=True)
    workflow_text = (
        "name: docs\non: push\njobs:\n  docs:\n    runs-on: ubuntu-24.04\n"
        "    steps:\n      - run: true\n"
    )
    workflow_path.write_text(workflow_text, encoding="utf-8")
    test_git("add", WORKFLOWS["docs"])
    test_git("commit", "--quiet", "-m", "base")
    first_commit = test_git("rev-parse", "HEAD")
    (repo / "README").write_text("second\n", encoding="utf-8")
    test_git("add", "README")
    test_git("commit", "--quiet", "-m", "head")
    test_head = test_git("rev-parse", "HEAD")
    test_pr = replace(pr, head_sha=test_head)
    return GitFixture(
        repo=repo,
        test_git=test_git,
        workflow_path=workflow_path,
        workflow_text=workflow_text,
        first_commit=first_commit,
        test_head=test_head,
        test_pr=test_pr,
    )


def selftest_index_flags(tally: SelftestTally, git_fixture: GitFixture) -> None:
    """Arms: no index flag, symlink, or replacement object can hide selected workflow bytes."""
    refused = tally.refused
    repo = git_fixture.repo
    test_git = git_fixture.test_git
    workflow_path = git_fixture.workflow_path
    workflow_text = git_fixture.workflow_text
    first_commit = git_fixture.first_commit
    test_head = git_fixture.test_head
    test_pr = git_fixture.test_pr
    for flag in ("assume-unchanged", "skip-worktree"):
        test_git("update-index", f"--{flag}", WORKFLOWS["docs"])
        workflow_path.write_text("candidate-hidden-edit\n", encoding="utf-8")
        refused(
            f"{flag} cannot hide selected workflow bytes",
            lambda: validate_checkout(
                test_pr, repo, ("docs",), label="self-test checkout"
            ),
        )
        workflow_path.write_text(workflow_text, encoding="utf-8")
        test_git("update-index", f"--no-{flag}", WORKFLOWS["docs"])

    test_git("update-index", "--assume-unchanged", WORKFLOWS["docs"])
    workflow_path.unlink()
    workflow_path.symlink_to("/dev/zero")
    refused(
        "an index flag cannot hide a selected workflow symlink",
        lambda: validate_checkout(
            test_pr, repo, ("docs",), label="self-test checkout"
        ),
    )
    workflow_path.unlink()
    workflow_path.write_text(workflow_text, encoding="utf-8")
    test_git("update-index", "--no-assume-unchanged", WORKFLOWS["docs"])

    test_git("replace", test_head, first_commit)
    refused(
        "replacement object is refused even when HEAD text is unchanged",
        lambda: validate_checkout(
            test_pr, repo, ("docs",), label="self-test checkout"
        ),
    )
    test_git("replace", "-d", test_head)


def selftest_submodule_manifest(tally: SelftestTally, git_fixture: GitFixture) -> None:
    """Arms: only the exact trusted submodule manifest and gitlinks are accepted, over HTTPS alone."""
    check = tally.check
    refused = tally.refused
    repo = git_fixture.repo
    test_git = git_fixture.test_git
    # Independent fixture: deriving this from TRUSTED_SUBMODULES hid an
    # omitted dependency because both the candidate and oracle omitted it.
    manifest = (
        ("external", "external", "git@github.com:kebag-logic/fpga-avb-ethernet.git"),
        ("third_party/verilog-axis", "third_party/verilog-axis",
         "https://github.com/alexforencich/verilog-axis"),
        ("protocol-processor", "protocol-processor",
         "https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan.git"),
        ("gptp-processor", "gptp-processor", "https://github.com/Mister-M-alt/FPGA-gPTP.git"),
        ("third_party/lwSRP", "third_party/lwSRP", "https://github.com/kebag-logic/lwSRP.git"),
        ("third_party/tsn-c-stack", "third_party/tsn-c-stack", "https://github.com/kebag-logic/tsn-c-stack.git"),
    )
    check("the trusted manifest includes exactly the six approved entries", TRUSTED_SUBMODULES == manifest)
    gitmodules_text = "".join(
        f'[submodule "{name}"]\n\tpath = {path}\n\turl = {url}\n'
        for name, path, url in manifest
    )
    (repo / ".gitmodules").write_text(gitmodules_text, encoding="utf-8")
    test_git("add", ".gitmodules")
    gitlink_oid = "9" * 40
    trusted_gitlinks = tuple(path for _name, path, _url in manifest)
    for gitlink in trusted_gitlinks:
        test_git(
            "update-index",
            "--add",
            "--cacheinfo",
            f"160000,{gitlink_oid},{gitlink}",
        )
    test_git("commit", "--quiet", "-m", "trusted submodule manifest")
    manifest_commit = test_git("rev-parse", "HEAD")
    validate_submodule_manifest(repo, manifest_commit, trusted_gitlinks)
    check("the exact trusted submodule manifest is accepted", True)

    with mock.patch.object(sys.modules[__name__], "capture", return_value="") as fetched:
        initialize_required_submodules(repo, repo.parent)
    check(
        "materialization fetches all five public pins including lwSRP and tsn-c-stack and excludes external",
        fetched.call_args.args[0]
        == [*git_prefix(), "-C", str(repo), "submodule", "update", "--init", "--",
            "third_party/verilog-axis", "protocol-processor", "gptp-processor", "third_party/lwSRP",
            "third_party/tsn-c-stack"],
    )
    selftest_lwsrp_manifest(tally, git_fixture, gitmodules_text, trusted_gitlinks)
    selftest_stack_manifest(tally, git_fixture, gitmodules_text, trusted_gitlinks)

    hostile_manifest = gitmodules_text.replace(
        "https://github.com/alexforencich/verilog-axis",
        "https://127.0.0.1:9/attacker/verilog-axis",
    )
    (repo / ".gitmodules").write_text(hostile_manifest, encoding="utf-8")
    test_git("add", ".gitmodules")
    test_git("commit", "--quiet", "-m", "hostile submodule URL")
    hostile_commit = test_git("rev-parse", "HEAD")
    refused(
        "candidate submodule URL changes are refused before fetch",
        lambda: validate_submodule_manifest(
            repo, hostile_commit, trusted_gitlinks
        ),
    )

    hostile_update = gitmodules_text.replace(
        "\turl = https://github.com/alexforencich/verilog-axis\n",
        "\turl = https://github.com/alexforencich/verilog-axis\n"
        "\tupdate = !touch /tmp/act-ci-host-command\n",
    )
    (repo / ".gitmodules").write_text(hostile_update, encoding="utf-8")
    test_git("add", ".gitmodules")
    test_git("commit", "--quiet", "-m", "hostile submodule update")
    hostile_update_commit = test_git("rev-parse", "HEAD")
    refused(
        "candidate submodule update commands are refused before fetch",
        lambda: validate_submodule_manifest(
            repo, hostile_update_commit, trusted_gitlinks
        ),
    )
    refused(
        "candidate gitlink path changes are refused before fetch",
        lambda: validate_submodule_manifest(
            repo, manifest_commit, (*trusted_gitlinks[:-1], "unexpected")
        ),
    )
    prefix = git_prefix()
    check(
        "Git disables every protocol except credential-free HTTPS",
        "protocol.allow=never" in prefix
        and "protocol.https.allow=always" in prefix
        and not any("protocol.ssh.allow=always" == part for part in prefix),
    )


def selftest_lwsrp_manifest(
    tally: SelftestTally, git_fixture: GitFixture, manifest: str, gitlinks: tuple[str, ...]
) -> None:
    """Arms: lwSRP additions, omissions and redirections fail before materialization."""
    repo = git_fixture.repo
    test_git = git_fixture.test_git
    stanza = ('[submodule "third_party/lwSRP"]\n\tpath = third_party/lwSRP\n'
              '\turl = https://github.com/kebag-logic/lwSRP.git\n')
    variants = (
        ("drops lwSRP", manifest.replace(stanza, ""), gitlinks),
        ("duplicates lwSRP", manifest + stanza, gitlinks),
        ("adds another lwSRP", manifest + stanza.replace("third_party/lwSRP", "third_party/lwSRP-extra"),
         gitlinks),
        ("redirects lwSRP", manifest.replace("https://github.com/kebag-logic/lwSRP.git",
                                             "https://127.0.0.1:9/attacker/lwSRP.git"), gitlinks),
        ("drops lwSRP gitlink", manifest, tuple(link for link in gitlinks if link != "third_party/lwSRP")),
        ("adds lwSRP gitlink", manifest, (*gitlinks, "third_party/lwSRP-extra")),
    )
    for label, candidate, candidate_links in variants:
        (repo / ".gitmodules").write_text(candidate, encoding="utf-8")
        test_git("add", ".gitmodules")
        test_git("commit", "--quiet", "--allow-empty", "-m", label)
        commit = test_git("rev-parse", "HEAD")
        tally.refused(
            f"candidate that {label} is refused before fetch",
            lambda: validate_submodule_manifest(repo, commit, candidate_links),
        )
        if label not in ("drops lwSRP", "adds another lwSRP"):
            continue
        # Plant candidate-controlled trust for each config-only omission or
        # addition. The unchanged gitlink check cannot mask the missing refusal.
        candidate_config = expected_submodule_config()
        for suffix, value in (("path", "third_party/lwSRP"),
                              ("url", "https://github.com/kebag-logic/lwSRP.git")):
            if label == "drops lwSRP":
                candidate_config.pop(f"submodule.third_party/lwSRP.{suffix}")
            else:
                candidate_config[f"submodule.third_party/lwSRP-extra.{suffix}"] = (
                    value + "-extra" if suffix == "path" else value
                )
        planted = SelftestTally()
        with mock.patch.object(sys.modules[__name__], "expected_submodule_config",
                               return_value=candidate_config), contextlib.redirect_stdout(io.StringIO()):
            planted.refused(
                label, lambda: validate_submodule_manifest(repo, commit, candidate_links)
            )
        tally.check(f"{label} control catches candidate-controlled trust", planted.failures == 1)


def selftest_stack_manifest(
    tally: SelftestTally, git_fixture: GitFixture, manifest: str, gitlinks: tuple[str, ...]
) -> None:
    """Arms: a tsn-c-stack omission, redirection or extra gitlink fails before materialization (#697)."""
    repo = git_fixture.repo
    test_git = git_fixture.test_git
    stanza = ('[submodule "third_party/tsn-c-stack"]\n\tpath = third_party/tsn-c-stack\n'
              '\turl = https://github.com/kebag-logic/tsn-c-stack.git\n')
    variants = (
        ("drops tsn-c-stack", manifest.replace(stanza, ""), gitlinks),
        ("redirects tsn-c-stack", manifest.replace("https://github.com/kebag-logic/tsn-c-stack.git",
                                                   "https://127.0.0.1:9/attacker/tsn-c-stack.git"), gitlinks),
        ("drops tsn-c-stack gitlink", manifest,
         tuple(link for link in gitlinks if link != "third_party/tsn-c-stack")),
        ("adds tsn-c-stack gitlink", manifest, (*gitlinks, "third_party/tsn-c-stack-extra")),
    )
    for label, candidate, candidate_links in variants:
        (repo / ".gitmodules").write_text(candidate, encoding="utf-8")
        test_git("add", ".gitmodules")
        test_git("commit", "--quiet", "--allow-empty", "-m", label)
        commit = test_git("rev-parse", "HEAD")
        tally.refused(
            f"candidate that {label} is refused before fetch",
            lambda: validate_submodule_manifest(repo, commit, candidate_links),
        )


def selftest_sandbox_policy(tally: SelftestTally, repo: pathlib.Path) -> None:
    """Arms: every job-level and step-level authority the sandbox forbids is refused before act."""
    check = tally.check
    #: Each arm requires its own refusal reason, not merely a Refusal: a
    #: fixture on a label the sandbox does not accept, such as ubuntu-latest
    #: since #784, is refused by the runs-on check first and would pass
    #: without reaching the authority it names.
    sandbox_job_workflows = {
        "self-hosted-job.yml": (
            "self-hosted runner authority is refused",
            "    runs-on: self-hosted\n"
            "    steps:\n      - run: echo safe\n",
            "runs on 'self-hosted'",
        ),
        "missing-runs-on-job.yml": (
            "a missing runner label is refused",
            "    steps:\n      - run: echo safe\n",
            "runs on None",
        ),
        "dynamic-runs-on-job.yml": (
            "a nonliteral runner label is refused",
            "    runs-on: ${{ matrix.os }}\n"
            "    steps:\n      - run: echo safe\n",
            "runs on '${{ matrix.os }}'",
        ),
        "job-container.yml": (
            "job container authority is refused",
            "    runs-on: ubuntu-24.04\n"
            "    container: alpine:3.20\n"
            "    steps:\n      - run: echo safe\n",
            "requests job/service containers",
        ),
        "service-container.yml": (
            "service container authority is refused",
            "    runs-on: ubuntu-24.04\n"
            "    services:\n      database:\n        image: postgres:16\n"
            "    steps:\n      - run: echo safe\n",
            "requests job/service containers",
        ),
        "reusable-workflow-job.yml": (
            "reusable workflow authority is refused",
            "    uses: example/workflows/.github/workflows/build.yml@v1\n"
            "    runs-on: ubuntu-24.04\n"
            "    steps:\n      - run: echo safe\n",
            "uses a reusable workflow",
        ),
    }
    original_docs = WORKFLOWS["docs"]
    try:
        for filename, (label, job, reason) in sandbox_job_workflows.items():
            (repo / filename).write_text(
                "name: sandbox-job-negative\non: push\njobs:\n"
                f"  unsafe:\n{job}",
                encoding="utf-8",
            )
            WORKFLOWS["docs"] = filename
            check(label, reason in refusal_text(lambda: validate_workflow_sandbox(repo, ("docs",))))
    finally:
        WORKFLOWS["docs"] = original_docs

    forbidden_action_workflows = {
        "docker-url.yml": "docker://alpine:3.20",
        "neutral-remote-action.yml": "example/setup@v1",
        "same-namespace-version-drift.yml": "actions/checkout@v5",
        "neutral-local-action.yml": "./local-action",
    }
    local_action = repo / "local-action"
    local_action.mkdir()
    (local_action / "action.yml").write_text(
        "name: local action\nruns:\n  using: docker\n"
        "  image: Dockerfile\n",
        encoding="utf-8",
    )
    (local_action / "Dockerfile").write_text(
        "FROM alpine:3.20\n", encoding="utf-8"
    )
    try:
        for filename, action in forbidden_action_workflows.items():
            (repo / filename).write_text(
                "name: action-negative\non: push\njobs:\n"
                "  unsafe:\n    runs-on: ubuntu-24.04\n    steps:\n"
                f"      - uses: {action}\n",
                encoding="utf-8",
            )
            WORKFLOWS["docs"] = filename
            check(
                f"step-level action {action} is refused before act",
                f"uses unapproved action {action!r}"
                in refusal_text(lambda: validate_workflow_sandbox(repo, ("docs",))),
            )
    finally:
        WORKFLOWS["docs"] = original_docs


def selftest_job_volume_scope(tally: SelftestTally, repo: pathlib.Path) -> None:
    """Arms: a workflow leases act job volumes by its declared name, and overlapping names cannot share."""
    check = tally.check
    refused = tally.refused
    original_docs = WORKFLOWS["docs"]
    (repo / "nameless.yml").write_text(
        "on: push\njobs:\n  safe:\n    runs-on: ubuntu-24.04\n"
        "    steps:\n      - run: echo safe\n",
        encoding="utf-8",
    )
    WORKFLOWS["docs"] = "nameless.yml"
    try:
        refused(
            "a workflow without a declared name cannot lease act job volumes",
            lambda: workflow_job_volume_scope(repo, ("docs",)),
        )
    finally:
        WORKFLOWS["docs"] = original_docs
    for filename, name in (("rtl-short.yml", "rtl"), ("rtl-long.yml", "rtl-fast")):
        (repo / filename).write_text(
            f"name: {name}\non: push\njobs:\n  safe:\n    runs-on: ubuntu-24.04\n"
            "    steps:\n      - run: echo safe\n",
            encoding="utf-8",
        )
    original_elaborate = WORKFLOWS["elaborate"]
    WORKFLOWS["docs"] = "rtl-short.yml"
    WORKFLOWS["elaborate"] = "rtl-long.yml"
    try:
        refused(
            "a workflow name that is a hyphen-prefix of another cannot share a lease",
            lambda: workflow_job_volume_scope(repo, ("docs", "elaborate")),
        )
        check(
            "either overlapping workflow alone still leases its own volumes",
            workflow_job_volume_scope(repo, ("docs",)) == {"docs": "act-rtl-"}
            and workflow_job_volume_scope(repo, ("elaborate",))
            == {"elaborate": "act-rtl-fast-"},
        )
    finally:
        WORKFLOWS["docs"] = original_docs
        WORKFLOWS["elaborate"] = original_elaborate


def selftest_workflow_reader(tally: SelftestTally, repo: pathlib.Path) -> None:
    """Arms: workflow reads refuse a symlink, a FIFO, a device, and an oversized file."""
    refused = tally.refused
    reader_root = repo / "workflow-reader"
    reader_root.mkdir()
    safe_workflow = reader_root / "safe.yml"
    safe_workflow.write_text(
        "name: safe\non: push\njobs:\n  safe:\n    runs-on: ubuntu-24.04\n"
        "    steps:\n      - run: true\n",
        encoding="utf-8",
    )
    symlink_workflow = reader_root / "symlink.yml"
    symlink_workflow.symlink_to(safe_workflow)
    refused(
        "workflow reads do not follow a candidate symlink",
        lambda: load_workflow(reader_root, "symlink.yml"),
    )
    fifo_workflow = reader_root / "fifo.yml"
    os.mkfifo(fifo_workflow)
    refused(
        "workflow reads reject a FIFO without blocking",
        lambda: load_workflow(reader_root, "fifo.yml"),
    )
    refused(
        "workflow reads reject a host device before reading it",
        lambda: load_workflow(pathlib.Path("/"), "dev/null"),
    )
    oversized_workflow = reader_root / "oversized.yml"
    oversized_workflow.write_bytes(b"x" * (MAX_WORKFLOW_BYTES + 1))
    refused(
        "workflow reads reject an oversized regular file before parsing",
        lambda: load_workflow(reader_root, "oversized.yml"),
    )


def fake_host_tool(name: str) -> str:
    """A require_tool stand-in: the slot arms pin argv shapes, not this host's installed tools."""
    return f"/usr/bin/{name}"


#: The host's mount table as the slot arms plant it: one cgroup2 hierarchy at
#: CGROUP_ROOT, whose memory.events are hierarchical.
SLOT_MOUNTS = (
    "proc /proc proc rw,nosuid,nodev,noexec,relatime 0 0\n"
    "cgroup2 /sys/fs/cgroup cgroup2 rw,nosuid,nodev,noexec,relatime,nsdelegate,"
    "memory_recursiveprot 0 0\n"
)
#: A real host cgroup's memory.events, verbatim, from a capped cgroup in which a
#: process allocated 400 MiB past a 200 MiB MemoryMax with no swap (#744).
OOM_KILLED_EVENTS = (
    "low 0\nhigh 0\nmax 37\noom 1\noom_kill 1\noom_group_kill 0\nsock_throttled 0\n"
)


class FakeSlotHost:
    """A host that answers every slot command from a small resource model and records each one.

    `state` holds the slot resources that exist: netns, runtime (the daemon's
    runtime directory), pidfile (the uplink's), daemon and uplink (loaded
    units), slice (an active slice), cgroup, dropins (the runtime cap) and
    table. `fail_on` makes one command kind return failure, every time or, as
    `kind@n`, only its n-th time; `raise_on` makes one raise, and `survive`
    keeps a resource through every removal. `unit_states` is what a present
    unit reports, `routes` what each default-route query prints, the memory
    files what the slice's cgroup holds (None: unreadable), and `root_stats`
    what the slot root's components are. `masked` records, per command,
    whether every cleanup signal was blocked while it ran; `body_failure` is
    raised inside the slot, or else the body returns `body_verdict`, and
    `verdict` is what left the slot; `transcript` is what the lifecycle printed.
    """

    def __init__(
        self,
        slot: ReplaySlot,
        *,
        fail_on: str = "",
        raise_on: tuple[str, BaseException] | None = None,
        survive: frozenset[str] = frozenset(),
    ) -> None:
        self.slot = slot
        self.fail_on = fail_on
        self.raise_on = raise_on
        self.survive = survive
        self.state: set[str] = set()
        self.keys: list[str] = []
        self.commands: dict[str, list[str]] = {}
        self.masked: list[tuple[str, bool]] = []
        self.rules = ""
        self.token = ""
        self.identity = "ok"
        self.cgroup = f"/{slot.slice_unit}"
        self.lock_busy = False
        self.clock = 0.0
        self.unit_states = {"daemon": "loaded", "uplink": "loaded", "slice": "active"}
        self.routes = {
            "-4": '[{"dst":"default","gateway":"192.0.2.1","dev":"eth0","flags":[]}]\n',
            "-6": "[]\n",
        }
        self.memory_events: str | None = "low 0\nhigh 0\nmax 3\noom 0\noom_kill 0\n"
        # The slice's own non-hierarchical counts, clean in every scenario:
        # a reader of this file would miss every kill below the slice.
        self.local_events = "low 0\nhigh 0\nmax 0\noom 0\noom_kill 0\n"
        self.memory_peak: str | None = "13421772800\n"
        self.mounts: str | None = SLOT_MOUNTS
        self.root_stats: dict[pathlib.Path, os.stat_result] = {}
        self.body_failure: BaseException | None = None
        self.body_verdict = RC_OK
        self.verdict: int | None = None
        self.transcript = ""

    def unit_kind(self, unit: str) -> str:
        """Which slot resource a unit name is."""
        return {
            self.slot.daemon_unit: "daemon",
            self.slot.uplink_unit: "uplink",
            self.slot.slice_unit: "slice",
        }[unit]

    def classify(self, command: Sequence[str]) -> str:
        """The command kind the fault switches and the recorded order use."""
        tool, words = pathlib.Path(command[0]).name, list(command[1:])
        if tool == "systemd-run":
            if f"--unit={self.slot.uplink_unit}" in words:
                return "uplink-start"
            return "daemon-start"
        if tool == "systemctl" and words[0] == "show":
            return f"show-{words[1].split('=', 1)[1]}-{self.unit_kind(words[-1])}"
        if tool == "systemctl" and words[0] in ("stop", "revert"):
            return f"{words[0]}-{self.unit_kind(words[1])}"
        if tool == "systemctl" and words[0] == "set-property":
            return "slice-cap"
        if tool == "ip" and words[0] == "-n":
            return "lo-up"
        if tool == "ip" and words[0] == "-json":
            return f"uplink-query{words[1]}"
        if tool in ("ip", "nft"):
            return {
                "add": "netns-add",
                "delete": "netns-delete" if tool == "ip" else "firewall-delete",
                "-f": "firewall-create",
                "list": "firewall-query",
            }[words[0] if tool == "nft" else words[1]]
        return f"unknown-{tool}"

    def remove(self, *resources: str) -> None:
        """Drop `resources` from the model unless the scenario keeps one alive."""
        self.state.difference_update(set(resources) - self.survive)

    def answer(self, kind: str, command: Sequence[str]) -> tuple[int, str, str]:
        """(returncode, stdout, stderr) for one command, applying its effect on the model."""
        present = {
            "netns-add": "netns",
            "uplink-start": "uplink",
            "firewall-create": "table",
        }.get(kind)
        if present in self.state:
            return 1, "", "File exists"
        effects: dict[str, Callable[[], object]] = {
            "netns-add": lambda: self.state.add("netns"),
            "slice-cap": lambda: self.state.add("dropins"),
            "uplink-start": lambda: self.state.update({"uplink", "pidfile", "slice", "cgroup"}),
            "daemon-start": lambda: self.state.update({"daemon", "runtime", "slice", "cgroup"}),
            "firewall-create": lambda: self.state.add("table"),
            "firewall-delete": lambda: self.remove("table"),
            "stop-daemon": lambda: self.remove("daemon", "runtime"),
            "stop-uplink": lambda: self.remove("uplink", "pidfile"),
            "stop-slice": lambda: self.remove(
                "slice", "cgroup", "daemon", "runtime", "uplink", "pidfile"
            ),
            "revert-slice": lambda: self.remove("dropins"),
            "netns-delete": lambda: self.remove("netns"),
        }
        if kind in effects:
            effects[kind]()
        if kind == "firewall-create":
            self.rules = pathlib.Path(command[-1]).read_text(encoding="utf-8")
        if kind == "daemon-start":
            self.token = next(
                word.split("=", 1)[1]
                for word in command
                if word.startswith(f"{DOCKER_OWNER_LABEL}=")
            )
        if kind == "firewall-query":
            if "table" in self.state:
                return 0, "table", ""
            return 1, "", "Error: No such file or directory"
        if kind.startswith("uplink-query"):
            return 0, self.routes[kind.removeprefix("uplink-query")], ""
        return 0, self.unit_reply(kind) + "\n", ""

    def unit_reply(self, kind: str) -> str:
        """What one `show` query prints about the model's units."""
        present = {
            "show-LoadState-daemon": "daemon",
            "show-LoadState-uplink": "uplink",
            "show-ActiveState-slice": "slice",
        }
        if kind in present:
            resource = present[kind]
            absent = "inactive" if resource == "slice" else "not-found"
            return self.unit_states[resource] if resource in self.state else absent
        return {
            "show-ControlGroup-slice": self.cgroup,
            "show-DropInPaths-slice": "/run/drop-ins/50-MemoryMax.conf"
            if "dropins" in self.state
            else "",
        }.get(kind, "")

    def faulted(self, kind: str) -> bool:
        """Whether `fail_on` fails this call of `kind`: every call, or only the n-th of `kind@n`."""
        name, _separator, nth = self.fail_on.partition("@")
        return name == kind and (not nth or self.keys.count(kind) == int(nth))

    def run(
        self, command: Sequence[str], *, description: str, timeout: float = 0
    ) -> subprocess.CompletedProcess[str]:
        """Record and answer one privileged host command."""
        del description, timeout
        kind = self.classify(command)
        self.keys.append(kind)
        self.commands[kind] = list(command)
        mask = signal.pthread_sigmask(signal.SIG_BLOCK, set())
        self.masked.append((kind, all(item in mask for item in CLEANUP_SIGNALS)))
        if self.raise_on is not None and self.raise_on[0] == kind:
            raise self.raise_on[1]
        if self.faulted(kind):
            return subprocess.CompletedProcess(list(command), 1, "", "injected failure")
        returncode, stdout, stderr = self.answer(kind, command)
        return subprocess.CompletedProcess(list(command), returncode, stdout, stderr)

    def exists(self, path: pathlib.Path) -> bool:
        """Whether the model holds the resource living at `path`."""
        resource = {
            self.slot.netns_path: "netns",
            self.slot.runtime_directory: "runtime",
            self.slot.uplink_pidfile: "pidfile",
            CGROUP_ROOT / self.slot.slice_unit: "cgroup",
        }[path]
        return resource in self.state

    def lock(self, slot: ReplaySlot) -> int:
        """Take the slot lock, or refuse as a held lock does."""
        self.keys.append("lock")
        if self.lock_busy or slot != self.slot:
            raise Refusal(f"replay slot {slot.number} is in use by another runner invocation")
        return 99

    def unlock(self, descriptor: int) -> None:
        """Release the slot lock."""
        self.keys.append(f"unlock-{descriptor}")

    def docker(
        self, arguments: Sequence[str], **_kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        """Answer the identity check from the daemon the model last started."""
        self.keys.append("docker-" + "-".join(arguments[:1]))
        if self.fail_on == "docker-info":
            raise Refusal("replay slot daemon identity check failed: injected")
        token = "f" * 32 if self.identity == "foreign" else self.token
        root = "/elsewhere" if self.identity == "root" else str(self.slot.data_root)
        payload = (
            "not json"
            if self.identity == "malformed"
            else json.dumps(
                {
                    "Labels": [
                        f"{SLOT_LABEL}={self.slot.number}",
                        f"{DOCKER_OWNER_LABEL}={token}",
                    ],
                    "DockerRootDir": root,
                }
            )
        )
        return docker_completed(list(arguments), stdout=payload)

    def inspect_root(self, component: pathlib.Path) -> os.stat_result:
        """What `root_stats` says `component` is; a root-owned 0755 directory otherwise."""
        return self.root_stats.get(
            component, os.stat_result((stat.S_IFDIR | 0o755, 0, 0, 1, 0, 0, 0, 0, 0, 0))
        )

    def read_text(self, path: pathlib.Path) -> str:
        """The slice's memory file, or the mount table, at `path`; an unreadable one raises as the real read would."""
        cgroup = CGROUP_ROOT / self.slot.slice_unit
        contents = {
            cgroup / "memory.events": self.memory_events,
            cgroup / "memory.events.local": self.local_events,
            cgroup / "memory.peak": self.memory_peak,
            PROC_MOUNTS: self.mounts,
        }[path]
        self.keys.append(f"read-{path.name}")
        if contents is None:
            raise PermissionError(13, "Permission denied", str(path))
        return contents

    def monotonic(self) -> float:
        """A clock that advances only when the lifecycle sleeps."""
        return self.clock

    def sleep(self, seconds: float) -> None:
        """Advance the fake clock."""
        self.clock += seconds

    def seams(self) -> SlotHost:
        """This model as the lifecycle's collaborators."""
        return SlotHost(
            run=self.run,
            exists=self.exists,
            lock=self.lock,
            unlock=self.unlock,
            docker_command=self.docker,
            inspect_root=self.inspect_root,
            monotonic=self.monotonic,
            sleep=self.sleep,
            read_text=self.read_text,
        )


SLOT_ACQUISITION_KINDS = [
    "lock",
    "show-LoadState-daemon",
    "show-LoadState-uplink",
    "show-ActiveState-slice",
    "firewall-query",
    "uplink-query-4",
    "uplink-query-6",
    "netns-add",
    "lo-up",
    "slice-cap",
    "uplink-start",
    "show-ControlGroup-slice",
    "firewall-create",
    "daemon-start",
    "docker-info",
]
SLOT_TEARDOWN_KINDS = [
    "read-mounts",
    "read-memory.events",
    "read-memory.peak",
    "stop-daemon",
    "show-LoadState-daemon",
    "stop-uplink",
    "show-LoadState-uplink",
    "stop-slice",
    "revert-slice",
    "show-ActiveState-slice",
    "show-DropInPaths-slice",
    "firewall-delete",
    "firewall-query",
    "netns-delete",
    "unlock-99",
]


def drive_fake_slot(
    host: FakeSlotHost,
    layout: RunLayout,
    *,
    env_slot: int | None = None,
    scratch: pathlib.Path | None = None,
) -> tuple[str, int]:
    """Enter and leave `host.slot` against the model; (the refusal or interrupt text, keys seen at entry)."""
    context = CommandContext(
        use_sudo=True,
        cwd=layout.invocation,
        env=controlled_act_environment(
            layout, host.slot.number if env_slot is None else env_slot
        ),
    )
    entry_keys = -1
    outcome = ""
    printed = io.StringIO()

    def body() -> int:
        """The run inside the slot: the host's scripted failure, or else its verdict."""
        nonlocal entry_keys
        with replay_slot(
            host.slot,
            context=context,
            scratch=layout.temporary if scratch is None else scratch,
            host=host.seams(),
        ):
            entry_keys = len(host.keys)
            if host.body_failure is not None:
                raise host.body_failure
            return host.body_verdict

    with mock.patch.object(
        sys.modules[__name__], "require_tool", fake_host_tool
    ), mock.patch.object(os, "cpu_count", return_value=512):
        try:
            with contextlib.redirect_stdout(printed):
                host.verdict = body()
        except (Refusal, TerminationRequest) as exc:
            outcome = f"{type(exc).__name__}: {exc}"
    host.transcript = printed.getvalue()
    return outcome, entry_keys


def slot_uplink_command_pinned(slot: ReplaySlot) -> list[str]:
    """The uplink argv the fake host is expected to have run, built with the fake tool paths."""
    with mock.patch.object(sys.modules[__name__], "require_tool", fake_host_tool):
        return slot_uplink_command(slot)


def slot_daemon_command_pinned(slot: ReplaySlot, token: str) -> list[str]:
    """The daemon argv the fake host is expected to have run, built with the fake tool paths."""
    with mock.patch.object(sys.modules[__name__], "require_tool", fake_host_tool):
        return slot_daemon_command(slot, token)


def selftest_slot_selection(tally: SelftestTally) -> None:
    """Arms: --slot selects slot 0 by default, bounds the number, needs --sudo, and derives disjoint names and CPUs."""
    check = tally.check
    refused = tally.refused
    default = select_slot(None, None, use_sudo=False)
    check(
        "no --slot selects slot 0, the default local daemon, which owns no slot resource",
        default == ReplaySlot(0) and not default.isolated,
    )
    for bad in (-1, SLOT_LIMIT + 1, True):
        refused(
            f"replay slot {bad!r} is outside 0-{SLOT_LIMIT} and refused",
            lambda bad=bad: select_slot(bad, None, use_sudo=True),
        )
    refused(
        "an isolated slot without --sudo is refused: it starts its own daemon",
        lambda: select_slot(1, None, use_sudo=False),
    )
    refused(
        "--slot-root with slot 0 is refused: the default daemon has no slot root",
        lambda: select_slot(0, pathlib.Path("/srv/slots"), use_sudo=True),
    )
    check("slot selection is independent of CPU placement",
          select_slot(1, None, use_sudo=True).number == 1
          and select_slot(2, None, use_sudo=True).number == 2)
    slot = ReplaySlot(5, pathlib.Path("/srv/slots"))
    check(
        "an isolated slot derives every host name from its number",
        (
            slot.name,
            str(slot.netns_path),
            str(slot.runtime_directory),
            slot.docker_host,
            slot.daemon_unit,
            slot.uplink_unit,
            str(slot.uplink_pidfile),
            slot.slice_unit,
            slot.nft_table,
            str(slot.lock_path),
            str(slot.data_root),
            slot.address_pool,
        )
        == (
            "milan-act-slot-5",
            "/run/netns/milan-act-slot-5",
            "/run/milan-act-slot-5",
            "unix:///run/milan-act-slot-5/docker.sock",
            "milan-act-slot-5-dockerd.service",
            "milan-act-slot-5-net.service",
            "/run/milan-act-slot-5-net.pid",
            "milan_act_slot_5.slice",
            "milan_act_slot_5",
            "/run/lock/milan-act-slot-5.lock",
            "/srv/slots/slot-5",
            "10.231.5.0/24",
        ),
    )
    names: list[str] = []
    for number in range(1, SLOT_LIMIT + 1):
        each = ReplaySlot(number)
        names.extend(
            str(value)
            for value in (
                each.name, each.netns_path, each.runtime_directory,
                each.docker_host, each.daemon_unit, each.uplink_unit,
                each.uplink_pidfile, each.slice_unit, each.nft_table,
                each.lock_path, each.data_root, each.address_pool,
            )
        )
    check(
        "no two slots share a namespace, unit, socket, slice, table, lock, data-root "
        "or address pool, and one slot's names are identical every time",
        len(names) == len(set(names)) == 12 * SLOT_LIMIT
        and ReplaySlot(7).lock_path == ReplaySlot(7).lock_path,
    )


def selftest_slot_environment(tally: SelftestTally, layout: RunLayout) -> None:
    """Arms: only a runner-assigned slot socket reaches Docker and act, and it enters that slot's namespace."""
    check = tally.check
    refused = tally.refused
    default_env = controlled_act_environment(layout)
    slot_env = controlled_act_environment(layout, 3)
    check(
        "slot 0's controlled environment is unchanged: no Docker endpoint at all",
        default_env == controlled_act_environment(layout, 0)
        and "DOCKER_HOST" not in default_env,
    )
    check(
        "an isolated slot's environment adds exactly its own socket",
        slot_env == {**default_env, "DOCKER_HOST": "unix:///run/milan-act-slot-3/docker.sock"}
        and all(slot_of_environment(controlled_act_environment(layout, n)) == n
                for n in range(SLOT_LIMIT + 1)),
    )
    with mock.patch.object(sys.modules[__name__], "require_tool", fake_host_tool):
        assignments = [f"{key}={value}" for key, value in sorted(slot_env.items())]
        namespace = ["/usr/bin/nsenter", "--net=/run/netns/milan-act-slot-3", "--"]
        check(
            "an isolated slot's sudo Docker and act prefixes enter its namespace "
            "identically, differing only in the executable",
            docker_prefix(True, slot_env)
            == ["/usr/bin/sudo", "-n", "--", *namespace, "/usr/bin/env", "-i",
                *assignments, "/usr/bin/docker"]
            and act_prefix("/audited/act", True, slot_env)[:-1]
            == docker_prefix(True, slot_env)[:-1],
        )
        check(
            "slot 0's sudo prefix enters no namespace",
            "/usr/bin/nsenter" not in docker_prefix(True, default_env),
        )
        refused(
            "an isolated slot's endpoint without sudo is refused by the prefix",
            lambda: docker_prefix(False, slot_env),
        )
        for endpoint in (
            "unix:///var/run/docker.sock",
            "tcp://127.0.0.1:2375",
            "unix:///run/milan-act-slot-0/docker.sock",
            f"unix:///run/milan-act-slot-{SLOT_LIMIT + 1}/docker.sock",
        ):
            refused(
                f"a Docker endpoint that is no slot socket is refused: {endpoint}",
                lambda endpoint=endpoint: docker_prefix(
                    True, {**default_env, "DOCKER_HOST": endpoint}
                ),
            )
            refused(
                f"the endpoint parser itself refuses {endpoint}",
                lambda endpoint=endpoint: slot_of_environment({"DOCKER_HOST": endpoint}),
            )
        for name in ("DOCKER_CONTEXT", "DOCKER_CONFIG"):
            refused(
                f"{name} in the controlled environment is refused by the prefix",
                lambda name=name: docker_prefix(True, {**default_env, name: "x"}),
            )


def main_with_recorded_collaborators(
    argv: Sequence[str], environ: Mapping[str, str]
) -> tuple[int, str, list[str]]:
    """(main's status, its stderr, the collaborators it reached) with every collaborator stopped at entry."""
    reached: list[str] = []

    def stop(name: str) -> Callable[..., object]:
        """A collaborator stand-in that records its name and ends the run."""
        def collaborator(*_args: object, **_kwargs: object) -> object:
            """Record the call and refuse, so nothing beyond it runs."""
            reached.append(name)
            raise Refusal(f"stopped at {name}")
        return collaborator

    stderr = io.StringIO()
    status: int | None = None
    with mock.patch.dict(os.environ, environ, clear=True), mock.patch.multiple(
        sys.modules[__name__],
        repository_name=stop("repository_name"),
        query_pull_request=stop("query_pull_request"),
        validate_bootstrap_options=stop("validate_bootstrap_options"),
        resolve_act_binary=stop("resolve_act_binary"),
        run_docker=stop("run_docker"),
    ), mock.patch.object(os, "cpu_count", return_value=512), contextlib.redirect_stderr(
        stderr
    ), contextlib.redirect_stdout(io.StringIO()):
        try:
            status = main(["act_ci.py", *argv, *([] if "--selftest" in argv else
                           ["--cpu-ranges", ",".join(BOOKED_CPU_RANGES.get())])])
        except SystemExit as exc:
            status = exc.code if isinstance(exc.code, int) else RC_REFUSED
    return (RC_REFUSED if status is None else status), stderr.getvalue(), reached


def selftest_inherited_docker_environment(tally: SelftestTally) -> None:
    """Arms: an inherited Docker endpoint refuses every Docker mode before any collaborator; a clean one proceeds."""
    check = tally.check
    modes = (
        ["--pr", "1"],
        ["--pr", "1", "--dry-run"],
        ["--interrupt-selftest"],
        ["--boundary-selftest"],
    )
    clean = {"PATH": SAFE_PATH}
    for name in INHERITED_DOCKER_VARIABLES:
        outcomes = [
            main_with_recorded_collaborators(mode, {**clean, name: ""}) for mode in modes
        ]
        check(
            f"an inherited {name} refuses the PR run, dry run and both live "
            "self-tests before any collaborator runs",
            all(
                status == RC_REFUSED and name in stderr and reached == []
                for status, stderr, reached in outcomes
            ),
        )
    clean_outcomes = [main_with_recorded_collaborators(mode, clean) for mode in modes]
    check(
        "the same modes in a clean environment reach their first collaborator",
        [reached for _status, _stderr, reached in clean_outcomes]
        == [["validate_bootstrap_options"]] * 2 + [["resolve_act_binary"]] * 2,
    )
    check(
        "the refusal names the replacement: --slot, never an inherited endpoint",
        refusal_text(lambda: refuse_inherited_docker_endpoint({"DOCKER_HOST": "x"}))
        .endswith("never inherited: unset them and choose a slot")
        and refusal_text(lambda: refuse_inherited_docker_endpoint({})) == "",
    )


def refusal_text(action: Callable[[], object]) -> str:
    """The Refusal message `action` raises, or an empty string when it does not refuse."""
    try:
        action()
    except Refusal as exc:
        return str(exc)
    return ""


def selftest_slot_arguments(tally: SelftestTally) -> None:
    """Arms: the command line refuses slot combinations that cannot be honoured, before any collaborator."""
    check = tally.check
    clean = {"PATH": SAFE_PATH}
    status, _stderr, reached = main_with_recorded_collaborators(
        ["--selftest", "--slot", "1"], clean
    )
    check("--selftest with --slot is a usage error", status == 2 and reached == [])
    status, stderr, reached = main_with_recorded_collaborators(
        ["--boundary-selftest", "--slot", "1", "--sudo"], clean
    )
    check(
        "--boundary-selftest in an isolated slot is refused before act is resolved",
        status == RC_REFUSED and "slot 0 only" in stderr and reached == [],
    )
    status, stderr, reached = main_with_recorded_collaborators(
        ["--pr", "1", "--slot", "1"], clean
    )
    check(
        "a PR run in an isolated slot without --sudo is refused before any collaborator",
        status == RC_REFUSED and "requires --sudo" in stderr and reached == [],
    )
    status, stderr, reached = main_with_recorded_collaborators(
        ["--pr", "1", "--slot-root", "/srv/slots"], clean
    )
    check(
        "--slot-root without an isolated slot is refused before any collaborator",
        status == RC_REFUSED and "--slot-root applies only" in stderr and reached == [],
    )


def selftest_host_tool_paths(tally: SelftestTally) -> None:
    """Arms: SAFE_PATH lookup preserves the uplink's multi-call name and resolves other tools."""
    with tempfile.TemporaryDirectory(prefix="act-ci-tool-path-selftest-") as raw:
        root = pathlib.Path(raw).resolve()
        trusted, untrusted = root / "trusted", root / "untrusted"
        trusted.mkdir()
        untrusted.mkdir()
        target = trusted / "passt"
        target.write_text('#!/bin/sh\nprintf \'%s\\n\' "${0##*/}"\n', encoding="utf-8")
        target.chmod(0o755)
        for tool in SLOT_HOST_TOOLS:
            (trusted / tool).symlink_to(target.name)
        pasta = trusted / "pasta"
        (untrusted / "pasta").write_text('#!/bin/sh\nprintf \'untrusted\\n\'\n', encoding="utf-8")
        (untrusted / "pasta").chmod(0o755)
        with mock.patch.object(sys.modules[__name__], "SAFE_PATH", str(trusted)), mock.patch.dict(
            os.environ, {"PATH": str(untrusted)}
        ):
            selected = require_tool("pasta")
            tally.check(
                "pasta keeps its absolute SAFE_PATH spelling despite an ambient PATH impostor",
                selected == str(pasta),
            )
            tally.check(
                "the invoked pasta symlink still resolves to its executable identity",
                pathlib.Path(selected).resolve() == target,
            )
            tally.check(
                "every other slot host tool still resolves its final symlink",
                all(require_tool(tool) == str(target) for tool in SLOT_HOST_TOOLS if tool != "pasta"),
            )
            uplink = slot_uplink_command(ReplaySlot(1))
            # Execute only the fake uplink, never the unit launcher.
            result = subprocess.run(
                uplink[uplink.index("--") + 1 :],
                cwd=untrusted, env={"PATH": str(untrusted)},
                capture_output=True, text=True, check=False, timeout=10,
            )
            tally.check(
                "the slot uplink's fake multi-call executable observes the invoked name pasta",
                result.returncode == 0 and result.stdout == "pasta\n",
            )
            pasta.unlink()
            tally.refused(
                "missing SAFE_PATH pasta refuses despite the ambient PATH impostor",
                lambda: require_tool("pasta"),
            )
            pasta.symlink_to("missing-target")
            tally.refused("a dangling pasta symlink refuses", lambda: require_tool("pasta"))
            pasta.unlink()
            pasta.symlink_to(target.name)
            target.chmod(0o644)
            tally.refused("a non-executable pasta target refuses", lambda: require_tool("pasta"))


def selftest_slot_commands(tally: SelftestTally) -> None:
    """Arms: the uplink, daemon and firewall a slot starts are pinned word for word."""
    check = tally.check
    slot = ReplaySlot(2, pathlib.Path("/srv/slots"))
    with mock.patch.object(sys.modules[__name__], "require_tool", fake_host_tool):
        uplink = slot_uplink_command(slot)
        daemon = slot_daemon_command(slot, "c" * 32)
    check(
        "the uplink is socket-level NAT in the slot namespace: no inbound or outbound "
        "port forward and no gateway mapped to host loopback",
        uplink
        == [
            "/usr/bin/systemd-run", "--unit=milan-act-slot-2-net.service", "--collect",
            "--slice=milan_act_slot_2.slice", "--property=Type=forking",
            "--property=PIDFile=/run/milan-act-slot-2-net.pid", "--", "/usr/bin/pasta",
            "--runas", "0:0", "--netns-only", "--config-net",
            "--netns", "/run/netns/milan-act-slot-2",
            "--tcp-ports", "none", "--udp-ports", "none",
            "--tcp-ns", "none", "--udp-ns", "none", "--no-map-gw",
            "--pid", "/run/milan-act-slot-2-net.pid",
        ],
    )
    check(
        "the slot daemon runs in the slot namespace and slice with its own containerd, "
        "data-root, exec-root, socket, address pool, no host configuration and both labels",
        daemon
        == [
            "/usr/bin/systemd-run", "--unit=milan-act-slot-2-dockerd.service", "--collect",
            "--slice=milan_act_slot_2.slice", "--property=Type=notify",
            "--property=NetworkNamespacePath=/run/netns/milan-act-slot-2",
            "--property=TemporaryFileSystem=/run/containerd",
            "--property=RuntimeDirectory=milan-act-slot-2", "--property=Delegate=yes",
            "--property=LimitNOFILE=infinity", "--property=LimitNPROC=infinity",
            "--property=TasksMax=infinity",
            f"--property=TimeoutStartSec={SLOT_DAEMON_TIMEOUT_SECONDS}",
            f"--property=TimeoutStopSec={SLOT_DAEMON_TIMEOUT_SECONDS}",
            "--", "/usr/bin/dockerd", "--config-file", "/dev/null",
            "--data-root", "/srv/slots/slot-2",
            "--exec-root", "/run/milan-act-slot-2/exec",
            "--host", "unix:///run/milan-act-slot-2/docker.sock",
            "--pidfile", "/run/milan-act-slot-2/dockerd.pid",
            "--containerd-namespace", "milan-act-slot-2",
            "--containerd-plugins-namespace", "milan-act-slot-2-plugins",
            "--bridge", "none", "--default-address-pool", "base=10.231.2.0/24,size=24",
            "--exec-opt", "native.cgroupdriver=systemd",
            "--cgroup-parent", "milan_act_slot_2.slice",
            "--feature", "containerd-snapshotter=true",
            "--label", f"{SLOT_LABEL}=2", "--label", f"{DOCKER_OWNER_LABEL}={'c' * 32}",
        ],
    )
    check(
        "the slot firewall is one new table rejecting the slot cgroup's traffic to "
        "host-local addresses and out of any interface but the uplinks, created whole "
        "or not at all",
        slot_firewall_rules(slot, ("eth0", "wg0"))
        == "create table inet milan_act_slot_2\n"
        "add chain inet milan_act_slot_2 output "
        "{ type filter hook output priority filter; policy accept; }\n"
        'add rule inet milan_act_slot_2 output socket cgroupv2 level 1 '
        '"milan_act_slot_2.slice" fib daddr type local counter reject\n'
        'add rule inet milan_act_slot_2 output socket cgroupv2 level 1 '
        '"milan_act_slot_2.slice" oifname != { "eth0", "wg0" } counter reject\n',
    )
    selftest_slot_uplinks(tally, slot)


def selftest_slot_uplinks(tally: SelftestTally, slot: ReplaySlot) -> None:
    """Arms: the firewall's uplinks are the host's unicast default-route interfaces, and nothing else is quoted."""
    check = tally.check
    refused = tally.refused
    for label, uplinks in (
        ("no uplink", ()),
        ("loopback as the uplink", ("lo",)),
        ("a duplicated uplink", ("eth0", "eth0")),
        ("an uplink name that would leave its quotes", ('eth0" }',)),
        ("an uplink name over 15 characters", ("e" * 16,)),
    ):
        refused(
            f"the slot firewall refuses {label}",
            lambda uplinks=uplinks: slot_firewall_rules(slot, uplinks),
        )

    def uplinks_of(ipv4: str, ipv6: str = "[]\n") -> tuple[str, ...]:
        """The uplinks the query finds when the host prints `ipv4` and `ipv6`."""
        host = FakeSlotHost(slot)
        host.routes = {"-4": ipv4, "-6": ipv6}
        with mock.patch.object(sys.modules[__name__], "require_tool", fake_host_tool):
            return slot_uplink_interfaces(host.seams())

    check(
        "the uplinks are every unicast default route's interface, IPv4 then IPv6, "
        "each once, with multipath next hops and no unreachable default",
        uplinks_of(
            '[{"dst":"default","dev":"enp1s0"},{"dst":"default","dev":"wlan0","metric":600}]',
            '[{"dst":"default","nexthops":[{"dev":"enp1s0"},{"dev":"wg0"}]},'
            '{"type":"unreachable","dst":"default","dev":"lo"}]',
        )
        == ("enp1s0", "wlan0", "wg0"),
    )
    for label, ipv4 in (
        ("a host with no default route", "[]\n"),
        ("a host whose only default is unreachable", '[{"type":"blackhole","dst":"default"}]'),
        ("a default route naming no interface", '[{"dst":"default","gateway":"192.0.2.1"}]'),
        ("a default route through loopback", '[{"dst":"default","dev":"lo"}]'),
        ("an unquotable interface name", '[{"dst":"default","dev":"eth 0"}]'),
        ("malformed route output", "default via 192.0.2.1 dev eth0\n"),
        ("a route list of non-objects", '["default"]'),
        ("a malformed multipath route", '[{"dst":"default","nexthops":{"dev":"eth0"}}]'),
    ):
        refused(f"{label} is refused before any slot resource", lambda ipv4=ipv4: uplinks_of(ipv4))
    failing = FakeSlotHost(slot, fail_on="uplink-query-6")
    with mock.patch.object(sys.modules[__name__], "require_tool", fake_host_tool):
        refused(
            "a default-route query that fails is refused, never read as no route",
            lambda: slot_uplink_interfaces(failing.seams()),
        )


def selftest_slot_act_command(tally: SelftestTally, docker: DockerFixture) -> None:
    """Arms: an isolated slot changes only its job containers' CPUs, and a boundary stays in its own slot."""
    check = tally.check
    refused = tally.refused
    with mock.patch.object(os, "cpu_count", return_value=512):
        default_command = build_act_command(
            ["act"], "rtl-full", docker.layout, docker.port, docker.boundary
        )
        slot_command = build_act_command(
            ["act"], "rtl-full", docker.layout, docker.port, replace(docker.boundary, slot=2)
        )
    options = default_command.index("--container-options") + 1
    check(
        "container options preserve the label and memory limits",
        default_command[options]
        == f"--label={DOCKER_OWNER_LABEL}={docker.boundary.token} "
        f"--memory={JOB_GEOMETRY.get().container_memory} --memory-swap={JOB_GEOMETRY.get().container_memory}",
    )
    check(
        "daemon slot numbering cannot change booked creation affinity",
        slot_command[:options] == default_command[:options]
        and slot_command[options + 1 :] == default_command[options + 1 :]
        and slot_command[options]
        == default_command[options],
    )
    docker_calls: list[Sequence[str]] = []

    def record(arguments: Sequence[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        """Record a Docker call the refusal must precede."""
        docker_calls.append(arguments)
        return docker_completed(arguments)

    refused(
        "a boundary planned for one slot is not created through another slot's daemon",
        lambda: create_docker_boundary(
            new_docker_boundary(("act-docs-",), slot=2),
            context=docker.context,
            docker_command=record,
        ),
    )
    check("that refusal precedes every Docker call", docker_calls == [])
    refused(
        f"a boundary cannot be planned in slot {SLOT_LIMIT + 1}",
        lambda: new_docker_boundary(("act-docs-",), slot=SLOT_LIMIT + 1),
    )


def selftest_slot_lifecycle(tally: SelftestTally, layout: RunLayout) -> None:
    """Arms: a slot is locked, proved clean, built in order, verified, then torn down and proved absent."""
    check = tally.check
    slot = ReplaySlot(2, pathlib.Path("/srv/slots"))
    host = FakeSlotHost(slot)
    outcome, entry = drive_fake_slot(host, layout)
    check(
        "acquisition locks the slot, proves it clean, then creates the namespace, "
        "memory cap, uplink, firewall and daemon in that order and verifies the daemon",
        outcome == "" and host.keys[:entry] == SLOT_ACQUISITION_KINDS,
    )
    check(
        "teardown stops the daemon, uplink and slice, reverts the cap, deletes the "
        "table and namespace, proves each gone, then unlocks",
        host.keys[entry:] == SLOT_TEARDOWN_KINDS and host.state == set(),
    )
    selftest_slot_loaded_firewall(tally, layout, host)
    systemctl, ip_tool, nft = "/usr/bin/systemctl", "/usr/bin/ip", "/usr/bin/nft"

    def show(name: str, unit: str) -> list[str]:
        """The pinned unit-property query."""
        return [systemctl, "show", f"--property={name}", "--value", unit]

    check(
        "the queries, namespace, memory cap, firewall and every teardown command are "
        "pinned word for word",
        host.commands
        == {
            "show-LoadState-daemon": show("LoadState", "milan-act-slot-2-dockerd.service"),
            "show-LoadState-uplink": show("LoadState", "milan-act-slot-2-net.service"),
            "show-ActiveState-slice": show("ActiveState", "milan_act_slot_2.slice"),
            "show-ControlGroup-slice": show("ControlGroup", "milan_act_slot_2.slice"),
            "show-DropInPaths-slice": show("DropInPaths", "milan_act_slot_2.slice"),
            "uplink-query-4": [ip_tool, "-json", "-4", "route", "show", "default"],
            "uplink-query-6": [ip_tool, "-json", "-6", "route", "show", "default"],
            "firewall-query": [nft, "list", "table", "inet", "milan_act_slot_2"],
            "netns-add": [ip_tool, "netns", "add", "milan-act-slot-2"],
            "lo-up": [ip_tool, "-n", "milan-act-slot-2", "link", "set", "lo", "up"],
            "slice-cap": [
                systemctl, "set-property", "--runtime", "milan_act_slot_2.slice",
                f"MemoryMax={SLOT_MEMORY_MAX}", "MemorySwapMax=0",
            ],
            "uplink-start": slot_uplink_command_pinned(slot),
            "firewall-create": [nft, "-f", str(layout.temporary / "milan_act_slot_2.nft")],
            "daemon-start": slot_daemon_command_pinned(slot, host.token),
            "stop-daemon": [systemctl, "stop", "milan-act-slot-2-dockerd.service"],
            "stop-uplink": [systemctl, "stop", "milan-act-slot-2-net.service"],
            "stop-slice": [systemctl, "stop", "milan_act_slot_2.slice"],
            "revert-slice": [systemctl, "revert", "milan_act_slot_2.slice"],
            "firewall-delete": [nft, "delete", "table", "inet", "milan_act_slot_2"],
            "netns-delete": [ip_tool, "netns", "delete", "milan-act-slot-2"],
        }
        and SLOT_MEMORY_MAX == "36G",
    )
    default_host = FakeSlotHost(slot)
    with contextlib.redirect_stdout(io.StringIO()):
        with replay_slot(
            ReplaySlot(0),
            context=CommandContext(False, layout.invocation, controlled_act_environment(layout)),
            scratch=layout.temporary,
            host=default_host.seams(),
        ):
            pass
    check("slot 0 runs no slot command and takes no lock", default_host.keys == [])
    for env_slot, reason in ((3, "another slot's endpoint"), (0, "no endpoint")):
        wrong = FakeSlotHost(slot)
        outcome, _entry = drive_fake_slot(wrong, layout, env_slot=env_slot)
        check(
            f"an isolated slot whose context carries {reason} is refused before its lock",
            outcome.startswith("Refusal") and wrong.keys == [],
        )
    busy = FakeSlotHost(slot)
    busy.lock_busy = True
    outcome, _entry = drive_fake_slot(busy, layout)
    check(
        "a slot another invocation holds is refused before any host command",
        "in use by another runner invocation" in outcome and busy.keys == ["lock"],
    )
    bare = FakeSlotHost(slot)
    every_tool = fake_host_tool

    def without_pasta(name: str) -> str:
        """A host on which every slot tool but the uplink exists."""
        if name == "pasta":
            raise Refusal("required executable is unavailable: pasta")
        return every_tool(name)

    with mock.patch.object(sys.modules[__name__], "fake_host_tool", without_pasta):
        outcome, _entry = drive_fake_slot(bare, layout)
    check(
        "a host missing any slot tool is refused before the lock or any mutation",
        "unavailable: pasta" in outcome and bare.keys == [],
    )


def selftest_slot_loaded_firewall(
    tally: SelftestTally, layout: RunLayout, host: FakeSlotHost
) -> None:
    """Arms: the firewall a slot loads allows exactly the uplinks its host's default routes use."""
    check = tally.check
    slot = host.slot
    check(
        "the firewall loaded is exactly the slot's rules, allowing the host's default-route "
        "interface as its only uplink",
        host.rules == slot_firewall_rules(slot, ("eth0",)) and len(host.token) == 32,
    )
    routed = FakeSlotHost(slot)
    routed.routes = {
        "-4": '[{"dst":"default","dev":"enp1s0"}]',
        "-6": '[{"dst":"default","dev":"wg0"}]',
    }
    outcome, _entry = drive_fake_slot(routed, layout)
    check(
        "the firewall allows exactly the interfaces this host's default routes use, and "
        "the slot announces them",
        outcome == ""
        and routed.rules == slot_firewall_rules(slot, ("enp1s0", "wg0"))
        and 'oifname != { "enp1s0", "wg0" }' in routed.rules
        and "memory 36G, uplinks enp1s0,wg0\n" in routed.transcript,
    )


SLOT_ROLLBACK_CASES = (
    ("netns-add", {"netns-delete"}),
    ("lo-up", {"netns-delete"}),
    ("slice-cap", {"stop-slice", "revert-slice", "netns-delete"}),
    ("uplink-start", {"stop-uplink", "stop-slice", "revert-slice", "netns-delete"}),
    ("control-group", {"stop-uplink", "stop-slice", "revert-slice", "netns-delete"}),
    (
        "firewall-create",
        {"stop-uplink", "stop-slice", "revert-slice", "firewall-delete", "netns-delete"},
    ),
    (
        "daemon-start",
        {"stop-daemon", "stop-uplink", "stop-slice", "revert-slice", "firewall-delete",
         "netns-delete"},
    ),
    (
        "docker-info",
        {"stop-daemon", "stop-uplink", "stop-slice", "revert-slice", "firewall-delete",
         "netns-delete"},
    ),
)
SLOT_REMOVALS = {
    "netns-delete", "stop-slice", "revert-slice", "stop-uplink", "stop-daemon",
    "firewall-delete",
}


def selftest_slot_rollback(tally: SelftestTally, layout: RunLayout) -> None:
    """Arms: a failure at any acquisition step removes exactly what was attempted, and nothing else."""
    check = tally.check
    slot = ReplaySlot(2, pathlib.Path("/srv/slots"))
    for step, removals in SLOT_ROLLBACK_CASES:
        host = FakeSlotHost(slot, fail_on="" if step == "control-group" else step)
        if step == "control-group":
            host.cgroup = f"/system.slice/{slot.slice_unit}"
        outcome, _entry = drive_fake_slot(host, layout)
        check(
            f"a failed {step} refuses, removes exactly the resources attempted so far, "
            "leaves nothing and releases the lock",
            outcome.startswith("Refusal")
            and {key for key in host.keys if key in SLOT_REMOVALS} == removals
            and host.state == set()
            and host.keys[-1] == "unlock-99",
        )
    for identity, described in (
        ("foreign", "another invocation's token"),
        ("root", "another data-root"),
        ("malformed", "malformed identity"),
    ):
        host = FakeSlotHost(slot)
        host.identity = identity
        outcome, _entry = drive_fake_slot(host, layout)
        check(
            f"a slot daemon reporting {described} refuses and the slot is torn down",
            outcome.startswith("Refusal")
            and "daemon" in outcome
            and host.state == set()
            and host.keys[-1] == "unlock-99",
        )
    interrupted = FakeSlotHost(
        slot, raise_on=("daemon-start", TerminationRequest(signal.SIGINT))
    )
    outcome, _entry = drive_fake_slot(interrupted, layout)
    check(
        "an interrupt during the daemon start still tears the whole slot down and "
        "propagates the interrupt",
        outcome.startswith("TerminationRequest")
        and "stop-daemon" in interrupted.keys
        and interrupted.state == set()
        and interrupted.keys[-1] == "unlock-99",
    )


def selftest_slot_residue(tally: SelftestTally, layout: RunLayout) -> None:
    """Arms: a dead invocation's resource refuses the slot before any mutation and is left untouched."""
    check = tally.check
    slot = ReplaySlot(2, pathlib.Path("/srv/slots"))
    residues = {
        "netns": str(slot.netns_path),
        "runtime": str(slot.runtime_directory),
        "pidfile": str(slot.uplink_pidfile),
        "daemon": f"{slot.daemon_unit} (loaded)",
        "uplink": f"{slot.uplink_unit} (loaded)",
        "slice": f"{slot.slice_unit} (active)",
        "table": f"nft table inet {slot.nft_table}",
    }
    verdicts = []
    for resource, named in residues.items():
        host = FakeSlotHost(slot)
        host.state = {resource}
        outcome, _entry = drive_fake_slot(host, layout)
        verdicts.append(
            named in outcome
            and slot_recovery_commands(slot) in outcome
            and host.state == {resource}
            and host.keys[-1] == "unlock-99"
            and not SLOT_REMOVALS.intersection(host.keys)
            and not {"netns-add", "slice-cap", "uplink-start"}.intersection(host.keys)
        )
    check(
        "each residue of a dead invocation (namespace, runtime directory, uplink "
        "pidfile, daemon unit, uplink unit, active slice, table) refuses before any "
        "mutation, is named with the recovery commands and survives untouched",
        all(verdicts) and len(verdicts) == 7,
    )
    for resource, states in (
        ("daemon", ("masked", "error", "bad-setting")),
        ("uplink", ("masked", "error", "bad-setting")),
        ("slice", ("failed", "activating", "deactivating", "reloading", "maintenance")),
    ):
        caught = []
        for state in states:
            host = FakeSlotHost(slot)
            host.state = {resource}
            host.unit_states[resource] = state
            outcome, _entry = drive_fake_slot(host, layout)
            caught.append(f"({state})" in outcome and "netns-add" not in host.keys)
        check(
            f"a {resource} unit left in any state but the absent one "
            f"({', '.join(states)}) is residue, not a clean slot",
            all(caught),
        )
    for query in (
        "show-LoadState-daemon", "show-LoadState-uplink", "show-ActiveState-slice", "firewall-query",
    ):
        host = FakeSlotHost(slot, fail_on=f"{query}@1")
        outcome, _entry = drive_fake_slot(host, layout)
        check(
            f"a residue query that cannot answer ({query}) refuses the slot before any "
            "mutation instead of reading as absent",
            "query failed: injected failure" in outcome
            and not SLOT_REMOVALS.intersection(host.keys)
            and "netns-add" not in host.keys
            and host.keys[-1] == "unlock-99",
        )


#: Every resource the teardown proves absent, as the model names it, with the
#: problem its survival must produce.
SLOT_SURVIVORS = (
    ("daemon", "daemon unit", "{slot.daemon_unit} survived teardown (LoadState=loaded)"),
    ("runtime", "runtime directory", "{slot.runtime_directory} survived teardown"),
    ("uplink", "uplink unit", "{slot.uplink_unit} survived teardown (LoadState=loaded)"),
    ("pidfile", "uplink PID file", "{slot.uplink_pidfile} survived teardown"),
    ("slice", "active slice", "{slot.slice_unit} survived teardown (ActiveState=active)"),
    ("cgroup", "slice cgroup", "{cgroup} survived teardown"),
    ("dropins", "memory cap", "{slot.slice_unit} kept its runtime memory cap"),
    ("table", "firewall table", "nft table inet {slot.nft_table} survived teardown"),
    ("netns", "namespace", "{slot.netns_path} survived teardown"),
)


def selftest_slot_teardown_failures(tally: SelftestTally, layout: RunLayout) -> None:
    """Arms: a resource that survives teardown refuses the run, naming it, while every other step still runs."""
    check = tally.check
    slot = ReplaySlot(2, pathlib.Path("/srv/slots"))
    cgroup = CGROUP_ROOT / slot.slice_unit
    for resource, described, problem in SLOT_SURVIVORS:
        named = problem.format(slot=slot, cgroup=cgroup)
        host = FakeSlotHost(slot, survive=frozenset({resource}))
        outcome, entry = drive_fake_slot(host, layout)
        check(
            f"a surviving {described} makes teardown refuse, naming it and the recovery, "
            "while every other teardown step and the unlock still run",
            outcome.startswith("Refusal")
            and "teardown failed" in outcome
            and named in outcome
            and "Recover with" in outcome
            and SLOT_REMOVALS.issubset(host.keys[entry:])
            and host.keys[-1] == "unlock-99",
        )
    raised = FakeSlotHost(
        slot, raise_on=("stop-daemon", Refusal("systemctl stop timed out"))
    )
    outcome, entry = drive_fake_slot(raised, layout)
    check(
        "a daemon stop that cannot even run still leaves the slice stop to end the "
        "daemon and proves the rest absent",
        "systemctl stop timed out" in outcome
        and SLOT_REMOVALS.issubset(raised.keys[entry:])
        and raised.state == set(),
    )
    stuck_table = FakeSlotHost(
        slot, raise_on=("firewall-delete", Refusal("nft delete timed out"))
    )
    outcome, _entry = drive_fake_slot(stuck_table, layout)
    check(
        "a table delete that cannot even run is still proved absent or reported",
        "nft delete timed out" in outcome
        and f"nft table inet {slot.nft_table} survived teardown" in outcome
        and stuck_table.keys[-1] == "unlock-99",
    )
    unwritable = FakeSlotHost(slot)
    outcome, _entry = drive_fake_slot(
        unwritable, layout, scratch=layout.temporary / "absent" / "directory"
    )
    check(
        "unwritable firewall rules refuse the slot and roll back what was built",
        "cannot write replay slot 2 firewall rules" in outcome
        and "firewall-create" not in unwritable.keys
        and unwritable.state == set()
        and unwritable.keys[-1] == "unlock-99",
    )


def selftest_slot_teardown_queries(tally: SelftestTally, layout: RunLayout) -> None:
    """Arms: a teardown proof whose query cannot answer refuses the run instead of reading as absent."""
    check = tally.check
    slot = ReplaySlot(2, pathlib.Path("/srv/slots"))
    for fault, named in (
        ("show-LoadState-daemon@2", f"{slot.daemon_unit} LoadState query failed"),
        ("show-LoadState-uplink@2", f"{slot.uplink_unit} LoadState query failed"),
        ("show-ActiveState-slice@2", f"{slot.slice_unit} ActiveState query failed"),
        ("show-DropInPaths-slice", f"{slot.slice_unit} DropInPaths query failed"),
        ("firewall-query@2", "replay slot 2 firewall query failed"),
    ):
        host = FakeSlotHost(slot, fail_on=fault)
        outcome, entry = drive_fake_slot(host, layout)
        check(
            f"a teardown proof whose query cannot answer ({fault}) refuses the run, "
            "naming the query, while every removal and the unlock still run",
            "teardown failed" in outcome
            and named in outcome
            and SLOT_REMOVALS.issubset(host.keys[entry:])
            and host.keys[-1] == "unlock-99",
        )


def selftest_slot_teardown_signals(tally: SelftestTally, layout: RunLayout) -> None:
    """Arm: slot teardown runs with every cleanup signal blocked, and acquisition does not."""
    slot = ReplaySlot(2, pathlib.Path("/srv/slots"))
    host = FakeSlotHost(slot)
    pending = signal.sigpending() & set(CLEANUP_SIGNALS)
    previous = signal.pthread_sigmask(signal.SIG_UNBLOCK, set() if pending else CLEANUP_SIGNALS)
    try:
        outcome, _entry = drive_fake_slot(host, layout)
    finally:
        signal.pthread_sigmask(signal.SIG_SETMASK, previous)
    kinds = [kind for kind, _blocked in host.masked]
    first = kinds.index("stop-daemon") if "stop-daemon" in kinds else 0
    tally.check(
        "every slot teardown command runs with SIGINT, SIGTERM and SIGHUP blocked, so a "
        "repeated signal cannot cut it short, while acquisition ran with them unblocked",
        not pending
        and outcome == ""
        and first > 0
        and all(blocked for _kind, blocked in host.masked[first:])
        and not any(blocked for _kind, blocked in host.masked[:first]),
    )


def selftest_slot_root(tally: SelftestTally) -> None:
    """Arms: a slot root must be an absolute, root-owned real directory closed to group and other writes."""
    check = tally.check
    refused = tally.refused

    def stat_of(mode: int, uid: int = 0) -> Callable[[pathlib.Path], os.stat_result]:
        """An inspector reporting one fixed mode and owner."""
        return lambda _path: os.stat_result((mode, 0, 0, 1, uid, 0, 0, 0, 0, 0))

    def missing(_path: pathlib.Path) -> os.stat_result:
        """An inspector for a root that does not exist."""
        raise FileNotFoundError(_path)

    directory = stat.S_IFDIR | 0o755
    check(
        "a root-owned 0755 directory is an acceptable slot root",
        refusal_text(
            lambda: validate_slot_root(pathlib.Path("/srv/slots"), inspect=stat_of(directory))
        )
        == "",
    )
    for label, root, inspect in (
        ("a relative slot root", pathlib.Path("slots"), stat_of(directory)),
        ("a slot root through '..'", pathlib.Path("/srv/../slots"), stat_of(directory)),
        ("a missing slot root", pathlib.Path("/srv/slots"), missing),
        ("a symlinked slot root", pathlib.Path("/srv/slots"), stat_of(stat.S_IFLNK | 0o777)),
        ("a slot root owned by a user", pathlib.Path("/srv/slots"), stat_of(directory, 1000)),
        ("a group-writable slot root", pathlib.Path("/srv/slots"), stat_of(stat.S_IFDIR | 0o775)),
        ("an other-writable slot root", pathlib.Path("/srv/slots"), stat_of(stat.S_IFDIR | 0o757)),
    ):
        refused(
            f"{label} is refused",
            lambda root=root, inspect=inspect: validate_slot_root(root, inspect=inspect),
        )
    check(
        "a missing slot root's refusal names the one-time creation command",
        "sudo install -d -m 0755 -o root -g root /srv/slots"
        in refusal_text(lambda: validate_slot_root(pathlib.Path("/srv/slots"), inspect=missing)),
    )
    selftest_slot_root_ancestors(tally)


def selftest_slot_root_ancestors(tally: SelftestTally) -> None:
    """Arms: every directory above a slot root is held to the root's own rule, and none is followed."""
    root = pathlib.Path("/srv/slots/deep")
    inspected: list[pathlib.Path] = []

    def only(component: str, mode: int, uid: int = 0) -> Callable[[pathlib.Path], os.stat_result]:
        """An inspector for which only `component` differs from a root-owned 0755 directory."""
        def inspect_component(path: pathlib.Path) -> os.stat_result:
            """One component's status, recorded."""
            inspected.append(path)
            if path != pathlib.Path(component):
                return os.stat_result((stat.S_IFDIR | 0o755, 0, 0, 1, 0, 0, 0, 0, 0, 0))
            if not mode:
                raise FileNotFoundError(path)
            return os.stat_result((mode, 0, 0, 1, uid, 0, 0, 0, 0, 0))
        return inspect_component

    tally.check(
        "a slot root whose every ancestor is a root-owned 0755 directory is accepted, and "
        "each component from / down is inspected without following it",
        refusal_text(lambda: validate_slot_root(root, inspect=only("/unrelated", 0))) == ""
        and inspected
        == [pathlib.Path(path) for path in ("/", "/srv", "/srv/slots", "/srv/slots/deep")],
    )
    for label, component, mode, uid in (
        ("a symlinked parent", "/srv", stat.S_IFLNK | 0o777, 0),
        ("a symlinked top-level directory", "/srv", stat.S_IFLNK | 0o755, 0),
        ("a parent owned by a user", "/srv/slots", stat.S_IFDIR | 0o755, 1000),
        ("a group-writable parent", "/srv/slots", stat.S_IFDIR | 0o775, 0),
        ("a sticky other-writable parent such as /tmp", "/srv", stat.S_IFDIR | 0o1777, 0),
        ("a parent that is not a directory", "/srv/slots", stat.S_IFREG | 0o755, 0),
    ):
        text = refusal_text(
            lambda component=component, mode=mode, uid=uid: validate_slot_root(
                root, inspect=only(component, mode, uid)
            )
        )
        tally.check(
            f"a slot root under {label} is refused, naming that component",
            f"{component} must be a real directory" in text,
        )
    tally.check(
        "a slot root whose parent is missing is refused with the one-time creation command",
        "sudo install -d -m 0755 -o root -g root /srv/slots/deep"
        in refusal_text(lambda: validate_slot_root(root, inspect=only("/srv/slots", 0))),
    )


def selftest_slot_lock(tally: SelftestTally) -> None:
    """Arms: the real slot lock is exclusive across open descriptions, root-only and never follows a symlink."""
    check = tally.check
    refused = tally.refused
    ensured: list[list[str]] = []

    def ensure(command: Sequence[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        """Record the lock-file creation and perform it unprivileged."""
        ensured.append(list(command))
        pathlib.Path(command[-1]).touch()
        return subprocess.CompletedProcess(list(command), 0, "", "")

    with tempfile.TemporaryDirectory(prefix="act-ci-slot-lock-") as raw:
        lock_file = pathlib.Path(raw) / "slot.lock"

        @dataclass(frozen=True)
        class ScratchSlot(ReplaySlot):
            """A slot whose lock lives in a scratch directory."""

            @property
            def lock_path(self) -> pathlib.Path:
                """The scratch lock file."""
                return lock_file

        slot = ScratchSlot(4)
        owner = os.getuid()
        with mock.patch.object(sys.modules[__name__], "require_tool", fake_host_tool):
            held = lock_replay_slot(slot, run=ensure, owner=owner)
            refused(
                "a second acquisition of a held slot lock is refused",
                lambda: lock_replay_slot(slot, run=ensure, owner=owner),
            )
            os.close(held)
            again = lock_replay_slot(slot, run=ensure, owner=owner)
            os.close(again)
            check(
                "a released slot lock is acquired again, and the file is only ever touched",
                ensured == [["/usr/bin/touch", str(lock_file)]] * 3,
            )
            refused(
                "a slot lock owned by anyone but root is refused",
                lambda: lock_replay_slot(slot, run=ensure, owner=owner + 1),
            )
            lock_file.unlink()
            lock_file.symlink_to(pathlib.Path(raw) / "elsewhere")
            (pathlib.Path(raw) / "elsewhere").touch()
            refused(
                "a slot lock path that is a symlink is not followed",
                lambda: lock_replay_slot(slot, run=ensure, owner=owner),
            )


def selftest_slot_wiring(tally: SelftestTally) -> None:
    """Arms: the slot lifecycle defaults to the real host, lock, Docker, clock and reads."""
    check = tally.check
    defaults = SlotHost()
    check(
        "the slot lifecycle defaults to real privileged commands, path probes, the "
        "real lock, the real Docker CLI, the real clock and real file reads",
        (
            defaults.run, defaults.exists, defaults.lock, defaults.unlock,
            defaults.docker_command, defaults.inspect_root, defaults.monotonic,
            defaults.sleep, defaults.read_text,
        )
        == (
            run_privileged_host_command, path_present, lock_replay_slot, os.close,
            run_docker, pathlib.Path.lstat, time.monotonic, time.sleep,
            pathlib.Path.read_text,
        )
        and replay_slot.__wrapped__.__kwdefaults__["host"] == SlotHost(),
    )
    owner = inspect.signature(lock_replay_slot).parameters["owner"]
    source = ast.parse(inspect.getsource(lock_replay_slot)).body[0]
    check(
        "the production slot lock accepts only a root-owned file: its owner default is "
        "the literal 0, never the invoking user",
        owner.default == 0
        and isinstance(source, ast.FunctionDef)
        and [
            default.value
            for argument, default in zip(source.args.kwonlyargs, source.args.kw_defaults)
            if argument.arg == "owner" and isinstance(default, ast.Constant)
        ]
        == [0],
    )
    commands: list[tuple[list[str], CommandContext, float]] = []

    def tracked(
        command: Sequence[str], *, context: CommandContext, timeout: float
    ) -> subprocess.CompletedProcess[str]:
        """Record the contained command a privileged host command becomes."""
        commands.append((list(command), context, timeout))
        return subprocess.CompletedProcess(list(command), 0, "", "")

    with mock.patch.multiple(
        sys.modules[__name__],
        run_tracked_process_group_command=tracked,
        require_tool=fake_host_tool,
    ):
        run_privileged_host_command(["/usr/bin/ip", "netns", "list"], description="probe")
    check(
        "a slot host command runs as `sudo -n --`, never prompting, from / with only a "
        "fixed PATH and locale, under the default bound",
        commands
        == [
            (
                ["/usr/bin/sudo", "-n", "--", "/usr/bin/ip", "netns", "list"],
                CommandContext(
                    use_sudo=True,
                    cwd=pathlib.Path("/"),
                    env={"PATH": SAFE_PATH, "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8"},
                ),
                SLOT_COMMAND_TIMEOUT_SECONDS,
            )
        ],
    )
    for raised, described in (
        (subprocess.TimeoutExpired(["ip"], 1), "timed out"),
        (OSError(2, "No such file or directory"), "cannot run probe"),
    ):
        def failing(*_args: object, raised: BaseException = raised, **_kwargs: object) -> None:
            """A contained command that cannot complete."""
            raise raised

        with mock.patch.multiple(
            sys.modules[__name__],
            run_tracked_process_group_command=failing,
            require_tool=fake_host_tool,
        ):
            text = refusal_text(
                lambda: run_privileged_host_command(["/usr/bin/ip"], description="probe")
            )
        check(f"a slot host command that {described} is a Refusal", described in text)


def selftest_slot_memory_cap(tally: SelftestTally, layout: RunLayout) -> None:
    """Arms: any OOM in a slot, at its cap or a container's, is refused by count, and so is an unprovable count;
    teardown always runs."""
    check = tally.check
    slot = ReplaySlot(2, pathlib.Path("/srv/slots"))
    host = FakeSlotHost(slot)
    outcome, entry = drive_fake_slot(host, layout)
    check(
        "a slot with no OOM passes, printing its peak, its limit hits and both OOM "
        "counts, read from the slice's hierarchical memory.events after the mount "
        "table and never from its memory.events.local",
        outcome == ""
        and "act-ci: slot 2: memory peak 12.5 GiB of its 36G cap; a memory limit in "
        "the slot was hit 3 time(s); 0 OOM kill(s) and 0 OOM event(s) in the slot\n"
        in host.transcript
        and host.keys[entry : entry + 3] == ["read-mounts", "read-memory.events", "read-memory.peak"]
        and "read-memory.events.local" not in host.keys,
    )
    for events, verdict, described, named in (
        # #742: kills at a job container's limit below the slice, with the
        # slice's own memory.events.local clean and every job passing.
        ("low 0\nhigh 0\nmax 5361\noom 210\noom_kill 210\noom_group_kill 0\n", RC_OK,
         "210 kills at a container's limit below a slice whose own events are clean, "
         "every job passing", "recorded 210 OOM kill(s) and 210 OOM event(s)"),
        (OOM_KILLED_EVENTS, RC_OK, "a real host cgroup's events after one OOM kill, every job passing",
         "recorded 1 OOM kill(s) and 1 OOM event(s)"),
        (OOM_KILLED_EVENTS, RC_FAILED, "a real host cgroup's events after one OOM kill, a job failing",
         "recorded 1 OOM kill(s) and 1 OOM event(s)"),
        ("low 0\nmax 7\noom 1\noom_kill 0\n", RC_OK, "an OOM that killed nothing",
         "recorded 0 OOM kill(s) and 1 OOM event(s)"),
        ("low 0\nmax 0\noom 0\noom_kill 2\n", RC_OK, "kills counted with no OOM event",
         "recorded 2 OOM kill(s) and 0 OOM event(s)"),
    ):
        host = FakeSlotHost(slot)
        host.memory_events = events
        host.body_verdict = verdict
        outcome, entry = drive_fake_slot(host, layout)
        check(
            f"a slot with {described} is refused by count as invalid evidence, not "
            "reported as a verdict, after printing its accounting, and the whole slot "
            "is still torn down and unlocked",
            outcome.startswith("Refusal")
            and named in outcome
            and "valid build: False" in outcome
            and named.removeprefix("recorded ") + " in the slot\n" in host.transcript
            and SLOT_REMOVALS.issubset(host.keys[entry:])
            and host.state == set()
            and host.keys[-1] == "unlock-99",
        )
    unprovable = "cannot prove replay slot 2's memory accounting"
    for events, mounts, described, named in (
        (None, SLOT_MOUNTS, "unreadable events", unprovable),
        ("oom\n", SLOT_MOUNTS, "malformed events", unprovable),
        ("low 0\nmax 0\noom_kill 0\n", SLOT_MOUNTS, "events without an oom count", unprovable),
        ("low 0\nmax 0\noom 0\n", SLOT_MOUNTS, "events without an oom_kill count", unprovable),
        ("low 0\noom 0\noom_kill 0\n", SLOT_MOUNTS, "events without a max count", unprovable),
        ("low 0\nmax 0\noom 0\noom_kill 0\n", None, "an unreadable mount table", unprovable),
        ("low 0\nmax 0\noom 0\noom_kill 0\n", "proc /proc proc rw 0 0\n",
         "no cgroup2 hierarchy at the cgroup root", "0 cgroup2 mount(s) at /sys/fs/cgroup"),
        ("low 0\nmax 0\noom 0\noom_kill 0\n", SLOT_MOUNTS.replace("memory_recursiveprot", "memory_localevents"),
         "a cgroup2 mount whose events are local", "mounted with memory_localevents"),
    ):
        host = FakeSlotHost(slot)
        host.memory_events = events
        host.mounts = mounts
        outcome, entry = drive_fake_slot(host, layout)
        check(
            f"a slot with {described} is refused, since no OOM count is provable, not "
            "reported as a verdict, and the whole slot is still torn down and unlocked",
            outcome.startswith("Refusal")
            and unprovable in outcome
            and named in outcome
            and "memory peak" not in host.transcript
            and SLOT_REMOVALS.issubset(host.keys[entry:])
            and host.state == set()
            and host.keys[-1] == "unlock-99",
        )


def selftest_slot_memory_report(tally: SelftestTally, layout: RunLayout) -> None:
    """Arms: a slot's accounting is printed whatever the body did, and only an OOM refuses."""
    check = tally.check
    slot = ReplaySlot(2, pathlib.Path("/srv/slots"))
    unprovable = "cannot prove replay slot 2's memory accounting"
    host = FakeSlotHost(slot)
    host.memory_peak = None
    outcome, _entry = drive_fake_slot(host, layout)
    check(
        "an unreadable peak is reported as unrecorded and refuses nothing",
        outcome == "" and "memory peak unrecorded of its 36G cap" in host.transcript,
    )
    host = FakeSlotHost(slot)
    host.memory_events = "low 0\nhigh 0\nmax 5361\noom 0\noom_kill 0\n"
    host.memory_peak = f"{36 * 2**30}\n"
    host.body_verdict = RC_FAILED
    outcome, _entry = drive_fake_slot(host, layout)
    check(
        "a FAILED run whose slot sat at a limit without an OOM keeps its FAILED, since "
        "only an OOM is refused, and reports the peak and how often a limit was hit",
        outcome == ""
        and host.verdict == RC_FAILED
        and "act-ci: slot 2: memory peak 36.0 GiB of its 36G cap; a memory limit in the "
        "slot was hit 5361 time(s); 0 OOM kill(s) and 0 OOM event(s) in the slot\n"
        in host.transcript,
    )
    for events, printed in (
        ("low 0\nhigh 0\nmax 3\noom 0\noom_kill 0\n", "0 OOM kill(s) and 0 OOM event(s) in the slot"),
        (OOM_KILLED_EVENTS, "1 OOM kill(s) and 1 OOM event(s) in the slot"),
        (None, unprovable),
    ):
        host = FakeSlotHost(slot)
        host.memory_events = events
        host.body_failure = Refusal("the body failed")
        outcome, entry = drive_fake_slot(host, layout)
        check(
            "a body that raises keeps its own exception, with the slot's accounting "
            f"({printed}) printed beside it before teardown, and the slot is torn down",
            outcome == "Refusal: the body failed"
            and "act-ci: slot 2: " in host.transcript
            and printed in host.transcript
            and host.keys[entry : entry + 2] == ["read-mounts", "read-memory.events"]
            and host.state == set()
            and host.keys[-1] == "unlock-99",
        )


def selftest_live_gate_slot(tally: SelftestTally) -> None:
    """Arms: the live interruption gate runs in the slot the command line names, and enters it before act."""
    check = tally.check
    calls: list[tuple[object, ...]] = []

    def recorded(*arguments: object) -> int:
        """Record one live self-test's arguments instead of running it."""
        calls.append(arguments)
        return RC_OK

    with mock.patch.dict(os.environ, {"PATH": SAFE_PATH}, clear=True), mock.patch.multiple(
        sys.modules[__name__],
        resolve_act_binary=lambda _name: "/trusted/act",
        validate_act_binary=lambda *_args: None,
        interrupt_selftest=recorded,
        boundary_selftest=recorded,
        run_with_cleanup_signals=lambda action: action(),
    ), mock.patch.object(os, "cpu_count", return_value=512):
        status = main(
            ["act_ci.py", "--interrupt-selftest", "--sudo", "--slot", "2", "--slot-root", "/srv/slots",
             "--cpu-ranges", ",".join(BOOKED_CPU_RANGES.get())]
        )
    check(
        "--interrupt-selftest --slot 2 runs the live gate in slot 2 on its slot root, "
        "never silently in slot 0",
        status == RC_OK and calls == [("/trusted/act", True, ReplaySlot(2, pathlib.Path("/srv/slots")))],
    )
    entered: list[tuple[int, int]] = []

    @contextlib.contextmanager
    def stop_in_slot(
        selected: ReplaySlot, *, context: CommandContext, **_kwargs: object
    ) -> Iterator[None]:
        """Record the slot entered and the endpoint its context carries, then stop."""
        entered.append((selected.number, slot_of_environment(context.env)))
        raise Refusal("stopped inside the slot")
        yield

    def stop_before_act(*_args: object, **_kwargs: object) -> list[str]:
        """Stop where act would be resolved: reaching it outside the slot is the defect."""
        raise Refusal("reached act outside the slot")

    with mock.patch.multiple(
        sys.modules[__name__],
        replay_slot=stop_in_slot,
        require_runtime=stop_before_act,
        commit_interrupt_selftest_checkout=lambda *_args: None,
    ):
        text = refusal_text(
            lambda: interrupt_selftest("/trusted/act", False, ReplaySlot(2, pathlib.Path("/srv/slots")))
        )
    check(
        "the live gate enters its slot, with that slot's own endpoint, before it resolves act",
        text == "stopped inside the slot" and entered == [(2, 2)],
    )


def selftest_slot_guards(tally: SelftestTally, layout: RunLayout) -> None:
    """Arms: acquisition validates the slot root, CPUs stop at the host's last, and a dangling symlink is present."""
    check = tally.check
    slot = ReplaySlot(2, pathlib.Path("/srv/slots"))
    for component, mode, uid, described in (
        (pathlib.Path("/srv"), stat.S_IFDIR | 0o755, 1000, "a user-owned parent"),
        (pathlib.Path("/srv/slots"), stat.S_IFLNK | 0o777, 0, "a symlink as the root"),
    ):
        host = FakeSlotHost(slot)
        host.root_stats = {component: os.stat_result((mode, 0, 0, 1, uid, 0, 0, 0, 0, 0))}
        outcome, _entry = drive_fake_slot(host, layout)
        check(
            f"acquiring a slot whose root has {described} refuses before the lock or any "
            "host command",
            f"{component} must be a real directory" in outcome and host.keys == [],
        )
    with tempfile.TemporaryDirectory(prefix="act-ci-slot-path-") as raw:
        scratch = pathlib.Path(raw)
        (scratch / "dangling").symlink_to(scratch / "nowhere")
        (scratch / "file").touch()
        check(
            "a dangling symlink occupies a slot path, as a file does; only nothing is absent",
            path_present(scratch / "dangling")
            and path_present(scratch / "file")
            and not path_present(scratch / "nowhere"),
        )


def selftest_slot_validation_path(
    tally: SelftestTally, resolved: ValidatedRun, shipping_root: pathlib.Path
) -> None:
    """Arm: a PR run in an isolated slot creates its boundary inside the slot and launches act in its namespace."""
    check = tally.check
    events: list[str] = []
    slot = ReplaySlot(2)

    @contextlib.contextmanager
    def recorded_slot(
        selected: ReplaySlot, *, context: CommandContext, **_kwargs: object
    ) -> Iterator[None]:
        """Record entering and leaving the slot and the endpoint the context carries."""
        events.append(f"slot-enter-{selected.number}-{slot_of_environment(context.env)}")
        yield
        events.append("slot-exit")

    @contextlib.contextmanager
    def recorded_boundary(planned: DockerBoundary, **_kwargs: object) -> Iterator[DockerBoundary]:
        """Record the boundary's slot and yield it populated."""
        events.append(f"boundary-enter-{planned.slot}")
        yield replace(
            planned, network_id="a" * 64, gateway="192.0.2.1",
            toolcache_owned=True, toolcache_seeded=True,
        )
        events.append("boundary-exit")

    transcript = io.StringIO()
    with mock.patch.multiple(
        sys.modules[__name__],
        materialize_remote_head=materialize_for_transcript,
        validate_checkout=lambda *_args, **_kwargs: None,
        validate_workflow_sandbox=lambda *_args, **_kwargs: None,
        initialize_required_submodules=lambda *_args, **_kwargs: None,
        require_live_pull_request=lambda *_args, **_kwargs: None,
        inspect_docker_boundary=lambda *_args, **_kwargs: None,
        replay_slot=recorded_slot,
        temporary_docker_boundary=recorded_boundary,
        allocate_tcp_port=lambda: 43210,
        require_tool=fake_host_tool,
    ), mock.patch.object(os, "cpu_count", return_value=512):
        with contextlib.redirect_stdout(transcript):
            rc = run_validation(
                resolved,
                ("docs",),
                shipping_root,
                launch=LaunchOptions("/trusted/act", True, True, slot),
            )
    check(
        "an isolated slot's PR run enters the slot with its own endpoint, creates and "
        "removes its boundary inside it, and prints act under that slot's namespace and CPUs",
        rc == RC_OK
        and events == ["slot-enter-2-2", "boundary-enter-2", "boundary-exit", "slot-exit"]
        and "/usr/bin/nsenter --net=/run/netns/milan-act-slot-2 -- /usr/bin/env -i "
        "DOCKER_HOST=unix:///run/milan-act-slot-2/docker.sock" in transcript.getvalue()
        and "MILAN_CI_CPU_RANGES=0-15,16-31,32-47,48-63" in transcript.getvalue()
        and "created directly on reserved CPU ranges: 0-15,16-31,32-47,48-63\n" in transcript.getvalue(),
    )


def dry_run_transcript(
    resolved: ValidatedRun, workflow: str, slot: ReplaySlot, shipping_root: pathlib.Path
) -> tuple[int | None, str]:
    """(rc, printed text) of a --dry-run of `workflow` from `shipping_root` in `slot` on a 512-CPU host.

    The real run_validation reads the shipping workflow file. Only GitHub,
    git, the slot's daemon and the Docker boundary are stood in, so nothing
    starts, pulls or seeds; an isolated slot runs under --sudo, as it must.
    """

    def materialize(_run: ValidatedRun, layout: RunLayout) -> None:
        """Copy the shipping workflow file into the run's checkout."""
        target = layout.checkout / WORKFLOWS[workflow]
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((shipping_root / WORKFLOWS[workflow]).read_bytes())

    @contextlib.contextmanager
    def no_daemon(_selected: ReplaySlot, **_kwargs: object) -> Iterator[None]:
        """Enter the slot without starting its daemon."""
        yield

    @contextlib.contextmanager
    def no_boundary(planned: DockerBoundary, **_kwargs: object) -> Iterator[DockerBoundary]:
        """Yield the planned boundary populated, without creating or seeding anything."""
        yield replace(
            planned, network_id="a" * 64, gateway="172.18.0.1",
            toolcache_owned=True, toolcache_seeded=True,
        )

    transcript = io.StringIO()
    rc: int | None = None
    with mock.patch.multiple(
        sys.modules[__name__],
        materialize_remote_head=materialize,
        validate_checkout=lambda *_args, **_kwargs: None,
        initialize_required_submodules=lambda *_args, **_kwargs: None,
        require_live_pull_request=lambda *_args, **_kwargs: None,
        inspect_docker_boundary=lambda *_args, **_kwargs: None,
        replay_slot=no_daemon,
        temporary_docker_boundary=no_boundary,
        allocate_tcp_port=lambda: 43210,
        require_tool=fake_host_tool,
    ), mock.patch.object(os, "cpu_count", return_value=512):
        with contextlib.redirect_stdout(transcript):
            try:
                rc = run_validation(
                    resolved,
                    (workflow,),
                    shipping_root,
                    launch=LaunchOptions("/trusted/act", slot.isolated, True, slot),
                )
            except Refusal as exc:
                print(f"act-ci: REFUSED: {exc}")
    return rc, transcript.getvalue()


def selftest_dry_run_cpu_ranges(tally: SelftestTally, resolved: ValidatedRun, shipping_root: pathlib.Path) -> None:
    """Dry runs show manager-booked creation ranges for every daemon slot."""
    for slot in (ReplaySlot(0), ReplaySlot(3)):
        rc, printed = dry_run_transcript(resolved, "rtl-full", slot, shipping_root)
        tally.check(f"slot {slot.number} uses external ranges without staging",
                    rc == RC_OK and "created directly on reserved CPU ranges:" in printed
                    and "MILAN_CI_CPU_RANGES=0-15,16-31,32-47,48-63" in printed
                    and "--cpuset-cpus=" not in printed)



def selftest_slot_stages(tally: SelftestTally, docker: DockerFixture) -> None:
    """Every replay-slot arm (#532) that needs a run directory: selection, commands, lifecycle, wiring."""
    selftest_slot_selection(tally)
    selftest_slot_environment(tally, docker.layout)
    selftest_inherited_docker_environment(tally)
    selftest_slot_arguments(tally)
    selftest_job_geometry_arguments(tally)
    selftest_host_tool_paths(tally)
    selftest_slot_commands(tally)
    selftest_slot_act_command(tally, docker)
    selftest_slot_lifecycle(tally, docker.layout)
    selftest_slot_rollback(tally, docker.layout)
    selftest_slot_residue(tally, docker.layout)
    selftest_slot_teardown_failures(tally, docker.layout)
    selftest_slot_teardown_queries(tally, docker.layout)
    selftest_slot_teardown_signals(tally, docker.layout)
    selftest_slot_memory_cap(tally, docker.layout)
    selftest_slot_memory_report(tally, docker.layout)
    selftest_slot_guards(tally, docker.layout)
    selftest_slot_root(tally)
    selftest_slot_lock(tally)
    selftest_slot_wiring(tally)
    selftest_live_gate_slot(tally)


def selftest_run_directory_stages(
    tally: SelftestTally, pr: PullRequest
) -> DockerFixture:
    """Every arm that needs a real run directory; the Docker fixture the later arms reuse."""
    with temporary_run_directory(False) as first_root:
        first = make_layout(first_root, pr)
        other_pr = replace(pr, head_sha="3" * 40)
        with temporary_run_directory(False) as second_root:
            second = make_layout(second_root, other_pr)
            docker = selftest_docker_fixture(first)
            selftest_act_command(tally, docker)
            selftest_runner_platforms(tally, docker)
            selftest_combined_execution(tally, docker)
            selftest_container_cpu_bound(tally, docker)
            selftest_branch_act_command(tally, docker)
            selftest_job_cpu_ranges(tally)
            selftest_job_geometry(tally, docker)
            selftest_job_cpu_record(tally, docker)
            selftest_job_cpu_monitor(tally, docker)
            selftest_container_memory_bound(tally, docker)
            selftest_act_command_refusals(tally, docker)
            selftest_action_materialisation(tally, docker)
            selftest_action_plan(tally, docker)
            selftest_boundary_plants(tally, docker)
            selftest_boundary_probe_commands(tally, docker)
            selftest_probe_clone_runner(tally, docker)
            selftest_toolcache_ownership(tally, docker)
            selftest_toolcache_survivor(tally, docker)
            selftest_toolcache_post_accept(tally, docker)
            selftest_teardown_independence(tally, docker)
            selftest_network_setup_rollback(tally, docker)
            selftest_seed_ordering(tally, docker)
            selftest_delayed_daemon(tally, docker)
            selftest_slot_stages(tally, docker)
            controlled = selftest_layout_isolation(tally, first, second)
            selftest_privileged_signals(tally)
            selftest_containment_hold(tally)
            selftest_signal_latching(tally)
            selftest_worker_signal_mask(tally)
            selftest_monitor_join(tally)
            selftest_worker_cli_timeout(tally)
            selftest_private_inputs(tally, first, controlled)
    return docker


def selftest_job_volume_stages(
    tally: SelftestTally,
    docker: DockerFixture,
    inventory: list[dict[str, object]],
) -> None:
    """Every act job-volume arm, in the order the lease, gate, cleanup, and reconciliation run."""
    jobs = job_volume_fixture(docker)
    selftest_job_volume_lease(tally, jobs)
    selftest_job_volume_gate(tally, jobs)
    selftest_job_volume_name_corpus(tally)
    selftest_job_volume_records(tally, jobs)
    selftest_job_volume_cleanup(tally, docker, jobs, inventory)
    selftest_job_volume_held(tally, docker, jobs, inventory)
    selftest_job_volume_survivors(tally, docker, jobs, inventory)
    selftest_job_volume_absence(tally, jobs)
    selftest_job_volume_mounts(tally, docker, jobs, inventory)
    selftest_job_volume_leftovers(tally, docker, jobs, inventory)


def selftest_shipping_workflows(
    tally: SelftestTally, shipping_root: pathlib.Path
) -> None:
    """Arms: the shipping workflows satisfy the sandbox policy and lease disjoint act job volumes."""
    try:
        validate_workflow_sandbox(shipping_root, tuple(WORKFLOWS))
    except Refusal as exc:
        tally.check(f"shipping workflows satisfy the sandbox policy ({exc})", False)
    else:
        tally.check("shipping workflows satisfy the sandbox policy", True)
    try:
        shipping_scope = workflow_job_volume_scope(shipping_root, tuple(WORKFLOWS))
    except Refusal as exc:
        tally.check(
            f"shipping workflows lease act job volumes by declared name ({exc})",
            False,
        )
    else:
        tally.check(
            "shipping workflows lease act job volumes by declared name",
            shipping_scope
            == {
                "docs": "act-docs-",
                "elaborate": "act-elaborate-",
                "rtl-fast": "act-rtl-fast-",
                "rtl-full": "act-rtl-full-",
            },
        )
        shipping_prefixes = sorted(shipping_scope.values())
        tally.check(
            "no shipping workflow name is a hyphen-prefix of another, so a rival "
            "workflow's volumes stay outside every lease",
            not any(
                longer.startswith(shorter)
                for index, shorter in enumerate(shipping_prefixes)
                for longer in shipping_prefixes[index + 1 :]
            ),
        )


def selftest_combined_execution(tally: SelftestTally, docker: DockerFixture) -> None:
    """Plant copied-workflow drift and prove scheduler failures reach process-group cleanup."""
    layout = replace(docker.layout, checkout=docker.layout.temporary / "combined-checkout")
    layout.checkout.mkdir()
    write_concurrency_workflow(layout.checkout, "docs", "  check:\n    steps:\n      - run: true\n")
    write_concurrency_workflow(layout.checkout, "elaborate", "  elaborate:\n    steps:\n      - run: true\n")
    names = ("docs", "elaborate")
    selected = workflow_selection(layout, names)
    verify_workflow_selection(layout, names, selected)
    tally.check("one scheduler receives both original workflow byte streams", len(list(selected.iterdir())) == 2)
    target = selected / "docs.yml"
    original = target.read_bytes()
    target.chmod(0o600)
    target.write_bytes(original + b"# changed source\n")
    tally.refused("changed private workflow bytes are refused",
                  lambda: verify_workflow_selection(layout, names, selected))
    target.write_bytes(original)
    extra = selected / "injected.yml"
    extra.write_bytes(original)
    tally.refused("an extra private workflow is refused", lambda: verify_workflow_selection(layout, names, selected))
    extra.unlink()
    target.unlink()
    tally.refused("a missing selected workflow is refused", lambda: verify_workflow_selection(layout, names, selected))
    target.symlink_to(layout.checkout / WORKFLOWS["docs"])
    tally.refused("a selected workflow symlink is refused", lambda: verify_workflow_selection(layout, names, selected))
    target.unlink()
    target.write_bytes(original)
    verify_workflow_selection(layout, names, selected)
    events = ReplayEvents(layout.temporary / "observations.jsonl")
    row = {"job": "docs/check  ", "jobID": "check", "matrix": {}, "jobResult": "success"}
    with contextlib.redirect_stdout(io.StringIO()):
        events.observe(json.dumps({**row, "raw_output": True, "jobResult": "failure"}) + "\n")
        events.observe(json.dumps(row) + "\n")
    tally.check("command output cannot forge a scheduler failure",
                events.first_failure is None and events.outcomes == {"docs/check": "success"})
    starting = {"job": "elaborate/elaborate", "jobID": "elaborate", "matrix": {},
                "stepid": ["--setup-job"], "msg": "\u2b50 Run Set up job"}
    with contextlib.redirect_stdout(io.StringIO()):
        events.observe(json.dumps({**starting, "raw_output": True}) + "\n")
        events.observe(json.dumps(starting) + "\n")
    tally.check("an actual setup start records admission before its first step completes",
                json.loads(events.path.read_text().splitlines()[-1]).get("jobStarted") is True)
    failing = {**row, "job": "elaborate/elaborate", "jobResult": "failure"}
    program = "import json,time; print(" + repr(json.dumps(failing)) + ", flush=True); time.sleep(60)"
    context = CommandContext(False, layout.invocation, controlled_act_environment(layout))
    caught = False
    with contextlib.redirect_stdout(io.StringIO()):
        try:
            run_act_process([sys.executable, "-c", program], context=context,
                            seams=ProcessSeams(observe=events.observe))
        except JobFailed:
            caught = True
    recorded = [json.loads(line) for line in events.path.read_text().splitlines()]
    tally.check("the first failed job is retained before interrupting and reaping the execution group",
                caught and events.first_failure == "elaborate/elaborate" and len(recorded) == 3
                and recorded[-1]["jobResult"] == "failure")


def selftest_evidence_boundary(tally: SelftestTally, root: pathlib.Path) -> None:
    """Refuse reused destinations, candidate destinations, and altered or linked readers."""
    candidate = root / "evidence-candidate"
    candidate.mkdir()
    fresh = root / "durable-evidence"
    tally.check("durable evidence is a fresh private directory",
                prepare_evidence_directory(fresh, candidate) == fresh.resolve()
                and stat.S_IMODE(fresh.stat().st_mode) == 0o700)
    tally.refused("existing evidence destination refuses",
                  lambda: prepare_evidence_directory(fresh, candidate))
    tally.refused("evidence inside the candidate refuses",
                  lambda: prepare_evidence_directory(candidate / "output", candidate))
    alias = root / "evidence-candidate-alias"
    alias.symlink_to(candidate, target_is_directory=True)
    tally.refused("evidence through a candidate alias refuses",
                  lambda: prepare_evidence_directory(alias / "output", candidate))
    source = root / "evidence-helper-source"
    source.mkdir()
    helper = source / "reader.py"
    helper.write_bytes(b"# pinned reader bytes\n")
    pins = {helper.name: hashlib.sha256(helper.read_bytes()).hexdigest()}
    installed = root / "evidence-helper-installed"
    stage_evidence_helpers(source, installed, pins)
    tally.check("collector staging binds exact read-only bytes",
                (installed / helper.name).read_bytes() == helper.read_bytes()
                and stat.S_IMODE((installed / helper.name).stat().st_mode) == 0o444)
    helper.write_bytes(b"# changed reader bytes\n")
    tally.refused("changed collector helper refuses before execution",
                  lambda: stage_evidence_helpers(source, root / "bad-evidence-helper", pins))
    helper.unlink()
    helper.symlink_to(installed / helper.name)
    tally.refused("linked collector helper refuses before execution",
                  lambda: stage_evidence_helpers(source, root / "linked-evidence-helper", pins))


def selftest_configured(shipping_root: pathlib.Path) -> int:
    """Run offline controls with explicitly booked synthetic CPU ranges."""
    with mock.patch.object(sys.modules[__name__], "BOOKED_CPU_RANGES",
                           contextvars.ContextVar("test_cpu_ranges", default=("0-15", "16-31", "32-47", "48-63"))):
        return selftest(shipping_root)


def selftest_branch_head(tally: SelftestTally, fixture: SelftestFixture, pr_run: ValidatedRun) -> None:
    """Arms: a branch run is bound to the (ref, SHA) pair the remote reports at invocation (R2).

    A batch result proves "this SHA was this branch's tip"; it must be
    impossible to attach a branch label to any other commit, such as an
    unmerged PR head, and every argument's shape is checked before the
    network is read.
    """
    check, refused = tally.check, tally.refused
    repository = fixture.repository
    tip, unmerged = fixture.live_tip, fixture.head
    notes: list[str] = []
    run = resolve_branch_head(BranchRequest("dev-soft-core", tip), repository,
                              query_tip=lambda _repo, _ref: tip, emit=notes.append)
    check(
        "a branch run of the live tip validates that tip: one SHA for base, candidate and runner",
        run.pr is None and run.branch == BranchHead("dev-soft-core", tip, tip)
        and run.validation_base == tip and run.head_sha == tip
        and run.base_ref == "dev-soft-core" and run.event_name == "push"
        and notes == [f"act-ci: branch dev-soft-core live tip {tip} read at invocation; requested "
                      f"commit {tip}, to be checked against the fetched history"],
    )
    asked: list[tuple[str, str]] = []

    def lookup(repo: str, ref: str) -> str:
        """The live-tip lookup stand-in: record what was asked, answer the fixture tip."""
        asked.append((repo, ref))
        return tip

    older = resolve_branch_head(BranchRequest("dev-soft-core", unmerged), repository, query_tip=lookup,
                                emit=lambda _m: None)
    check("the lookup read the exact named ref of the named repository",
          asked == [(repository, "dev-soft-core")])
    check("the live tip, never the caller's SHA, is the validation base; the SHA is the candidate, "
          "checked against the tip's first-parent history after the fetch",
          older.validation_base == tip and older.branch is not None and older.branch.tip == tip
          and older.head_sha == unmerged)
    asked.clear()
    for label, ref, sha, before, drill in (
            ("an abbreviated --sha", "dev-soft-core", tip[:12], None, False),
            ("an abbreviated --before", "dev-soft-core", tip, tip[:12], False),
            ("a non-hex --before", "dev-soft-core", tip, "g" * 40, False),
            ("a branch outside the allow-list", "main", tip, None, False),
            ("a full ref spelling", "refs/heads/dev-soft-core", tip, None, False),
            ("a drill branch without --drill", "ci-drill/2026-12-24", tip, None, False),
            ("an integration branch under --drill", "dev-soft-core", tip, None, True),
            ("a drill ref with a suffix", "ci-drill/2026-12-24x", tip, None, True),
            ("a drill ref with a sub-path", "ci-drill/2026-12-24/x", tip, None, True),
            ("an undated drill ref", "ci-drill/latest", tip, None, True),
            ("a drill-shaped sibling", "ci-drill-2026-12-24", tip, None, True)):
        refused(f"{label} is refused before any lookup",
                lambda ref=ref, sha=sha, before=before, drill=drill: resolve_branch_head(
                    BranchRequest(ref, sha, before, drill), repository, query_tip=lookup,
                    emit=lambda _m: None))
    check("no refused argument reached the network", asked == [])
    drill = resolve_branch_head(BranchRequest("ci-drill/2026-12-24", tip, drill=True), repository,
                                query_tip=lookup, emit=lambda _m: None)
    check("a drill names its dated ref, is marked drill, and fetches that ref alone",
          drill.branch == BranchHead("ci-drill/2026-12-24", tip, tip, drill=True)
          and asked == [(repository, "ci-drill/2026-12-24")]
          and base_fetch_refs(drill) == ("refs/heads/ci-drill/2026-12-24:refs/remotes/origin/ci-drill/2026-12-24",
                                         "refs/remotes/origin/ci-drill/2026-12-24"))
    refused("a malformed live tip is refused",
            lambda: resolve_branch_head(BranchRequest("dev", tip), repository,
                                        query_tip=lambda *_a: "HEAD", emit=lambda _m: None))
    refused("a branch head outside the allow-list cannot be built", lambda: BranchHead("feature", tip, tip))
    refused("a drill branch head without the drill mark cannot be built",
            lambda: BranchHead("ci-drill/2026-12-24", tip, tip))
    refused("a branch head with an abbreviated tip cannot be built", lambda: BranchHead("dev", tip, tip[:8]))
    refused("a branch head with an abbreviated before cannot be built",
            lambda: BranchHead("dev", tip, tip, before=tip[:8]))
    queried: list[object] = []
    require_live_subject(run, lambda *a: queried.append(a))
    check("a branch run in progress does not re-read any PR (the tip may move during a batch)",
          queried == [])
    require_live_subject(pr_run, lambda number, repo: queried.append((number, repo)) or fixture.pr)
    check("a PR run still re-reads its pull request", queried == [(fixture.pr.number, repository)])
    refused("a branch run whose fetched tip moved since the resolve is refused",
            lambda: require_exact_fetched_refs(run, unmerged, unmerged))
    require_exact_fetched_refs(run, tip, tip)
    check("a branch run whose fetched tip is the resolved tip passes the fetch check", True)
    check("a branch run fetches its own branch and nothing else",
          base_fetch_refs(run) == ("refs/heads/dev-soft-core:refs/remotes/origin/dev-soft-core",
                                   "refs/remotes/origin/dev-soft-core"))


def selftest_branch_event(tally: SelftestTally, fixture: SelftestFixture, pr_run: ValidatedRun) -> None:
    """Arms: a branch run presents its verified push; the PR payload is unchanged byte for byte."""
    check, refused = tally.check, tally.refused
    tip, before, tree = fixture.live_tip, fixture.base, "5" * 40
    run = resolve_branch_head(BranchRequest("dev-soft-core", tip), fixture.repository,
                              query_tip=lambda *_a: tip, emit=lambda _m: None)
    push = BranchPush(fixture.repository, "refs/heads/dev-soft-core", tip, tree, tip, before, False)
    event = build_event(run, push)
    check(
        "the push event names the ref, the verified push range and the repository, and is not a "
        "deletion, so act takes github.sha from after",
        event == {"ref": "refs/heads/dev-soft-core", "before": before, "after": tip,
                  "created": False, "deleted": False, "forced": False,
                  "repository": {"full_name": fixture.repository, "default_branch": DEFAULT_BASE},
                  "head_commit": {"id": tip}},
    )
    refused("a push event without a verified push is refused", lambda: build_event(run))
    for label, other in (("another commit", replace(push, head=before)),
                         ("another ref", replace(push, ref="refs/heads/dev")),
                         ("another live tip", replace(push, tip=before))):
        refused(f"a push event from the push of {label} is refused",
                lambda other=other: build_event(run, other))
    #: The PR payload this change must not touch, written out in full.
    expected_pr_event = {
        "action": "ready_for_review",
        "number": 268,
        "repository": {"full_name": fixture.repository, "default_branch": DEFAULT_BASE},
        "pull_request": {
            "number": 268, "draft": False, "html_url": f"https://github.com/{fixture.repository}/pull/268",
            "base": {"ref": "dev", "sha": fixture.base, "repo": {"full_name": fixture.repository}},
            "head": {"ref": "268-act-first-validation", "sha": fixture.head,
                     "repo": {"full_name": fixture.repository}},
        },
    }
    check("the PR event is byte-identical to the payload before branch runs existed",
          json.dumps(build_event(pr_run), indent=2) == json.dumps(expected_pr_event, indent=2))


def selftest_branch_act_command(tally: SelftestTally, docker: DockerFixture) -> None:
    """Arms: act is told the run's event and nothing else; the PR command is unchanged."""
    check, refused = tally.check, tally.refused
    default = build_act_command(["act"], "docs", docker.layout, docker.port, docker.boundary)
    pull = build_act_command(["act"], "docs", docker.layout, docker.port, docker.boundary,
                             event_name="pull_request")
    push = build_act_command(["act"], "docs", docker.layout, docker.port, docker.boundary,
                             event_name="push")
    check("the PR command still names pull_request, word for word as before",
          default == pull and default[1] == "pull_request")
    check("a branch command differs from it only in the event word",
          push[1] == "push" and push[:1] + push[2:] == default[:1] + default[2:])
    refused("an event other than pull_request or push is refused",
            lambda: build_act_command(["act"], "docs", docker.layout, docker.port, docker.boundary,
                                      event_name="workflow_dispatch"))


def selftest_branch_history(tally: SelftestTally, git_fixture: GitFixture, home: pathlib.Path) -> None:
    """Arms: only a commit that was once the branch's tip is replayed, from an earlier tip (R2).

    History built here: root -> head -> merge, where the merge's second parent
    is a side commit (a merged PR's own commit), plus one commit off head that
    nothing merged (an open PR's head). Only root, head and merge were tips;
    merge is the live tip.
    """
    check, refused = tally.check, tally.refused
    test_git, repo = git_fixture.test_git, git_fixture.repo
    root, head = git_fixture.first_commit, git_fixture.test_head
    tree = test_git("rev-parse", f"{head}^{{tree}}")
    side = test_git("commit-tree", "-p", root, "-m", "merged PR commit", tree)
    merge = test_git("commit-tree", "-p", head, "-p", side, "-m", "merge", tree)
    unmerged = test_git("commit-tree", "-p", head, "-m", "open PR head", tree)
    repository = git_fixture.test_pr.head_repo

    def branch(sha: str, before: str | None = None) -> ValidatedRun:
        """A dev-soft-core run of `sha` whose live tip is the merge."""
        return resolve_branch_head(BranchRequest("dev-soft-core", sha, before), repository,
                                   query_tip=lambda *_a: merge, emit=lambda _m: None)

    def push(sha: str, before: str) -> BranchPush:
        """The push the history check must return for `sha` from `before`."""
        return BranchPush(repository, "refs/heads/dev-soft-core", sha, tree, merge, before, False)

    check("the live tip is accepted, pushed from its first parent",
          verify_branch_history(branch(merge), repo, home) == push(merge, head))
    check("an older tip (a re-run after more merges, or a bisect step) is accepted, from its own "
          "first parent",
          verify_branch_history(branch(head), repo, home) == push(head, root))
    check("a named earlier tip is accepted as before (a batch pushes from the previous batch)",
          verify_branch_history(branch(merge, before=root), repo, home) == push(merge, root))
    for label, run, reason in (
            ("an unmerged PR head labelled dev-soft-core", branch(unmerged), "was never a dev-soft-core tip"),
            ("a merged PR's own commit, which was never the tip", branch(side), "was never a dev-soft-core tip"),
            ("the root, which has no parent to push from", branch(root), "has no parent to push from"),
            ("a before equal to the commit (an empty push range)", branch(merge, before=merge),
             "must not be empty"),
            ("a side-branch ancestor as before, which narrows the push range", branch(merge, before=side),
             "never an earlier dev-soft-core tip"),
            ("a later tip as before", branch(head, before=merge), "never an earlier dev-soft-core tip"),
            ("a before that is not an ancestor", branch(merge, before=unmerged),
             "never an earlier dev-soft-core tip")):
        check(f"{label} is refused, naming why",
              reason in refusal_text(lambda run=run: verify_branch_history(run, repo, home)))


def selftest_branch_record(tally: SelftestTally, fixture: SelftestFixture,
                           pr_run: ValidatedRun, shipping_root: pathlib.Path) -> None:
    """Arms: the subject fits the pinned schema; the branch record carries the pair it cannot."""
    check = tally.check
    tree, merge_base, tip, before = "5" * 40, "6" * 40, fixture.live_tip, fixture.base
    branch_run = resolve_branch_head(BranchRequest("dev-soft-core", tip), fixture.repository,
                                     query_tip=lambda *_a: tip, emit=lambda _m: None)
    pr_subject = local_manifest_subject(pr_run, tree, merge_base)
    push_subject = local_manifest_subject(branch_run, tree, None)
    check("the PR subject is unchanged: the same six keys in the same order",
          list(pr_subject.items()) == [("repository", fixture.repository), ("head", fixture.head),
                                       ("event", "pull_request"), ("tree", tree),
                                       ("base", fixture.base), ("merge_base", merge_base)])
    check("the push subject is exactly the four keys of a hosted push manifest",
          push_subject == {"repository": fixture.repository, "head": tip, "event": "push", "tree": tree})
    integration = BranchPush(fixture.repository, "refs/heads/dev-soft-core", tip, tree, tip, before, False)
    other = replace(integration, ref="refs/heads/dev")
    workflows = tuple(WORKFLOWS)
    check("the record of a branch run is exactly its push and the workflows it replayed",
          integration.record(workflows) == {
              "schema": "milan-act-ci/branch-push-1", "repository": fixture.repository,
              "ref": "refs/heads/dev-soft-core", "head": tip, "tree": tree, "before": before,
              "tip_at_invocation": tip, "drill": False,
              "workflows": ["docs", "elaborate", "rtl-fast", "rtl-full"]})
    check("two refs sharing one commit have equal manifest subjects but different records and receipts",
          local_manifest_subject(branch_run, tree, None) == push_subject
          and {k: v for k, v in other.record(workflows).items() if v != integration.record(workflows)[k]}
          == {"ref": "refs/heads/dev"}
          and other.receipt(workflows) != integration.receipt(workflows))
    written = integration.record_bytes(workflows)
    check("the record file is the record as sorted-key JSON on one line",
          written == (json.dumps(integration.record(workflows), sort_keys=True) + "\n").encode())
    check("the receipt names ref, commit, tree, before, live tip and the record's SHA-256 on one line",
          integration.receipt(workflows)
          == f"act-ci: branch receipt refs/heads/dev-soft-core head {tip} tree {tree} "
             f"before {before} live tip {tip} record sha256 {hashlib.sha256(written).hexdigest()}")
    drill = replace(integration, ref="refs/heads/ci-drill/2026-12-24", drill=True)
    check("a drill's record and receipt say drill",
          drill.record(workflows)["drill"] is True and drill.receipt(workflows).endswith(" (drill)"))
    transcript = f"act-ci: running\n{integration.receipt(workflows)}\nact-ci: done\n"
    drill_transcript = drill.receipt(workflows) + "\n"
    relabelled = written.replace(b'"drill": false', b'"drill": true')
    check("a record is bound by its transcript's receipt, a drill's by its own",
          branch_record_bound(written, transcript)
          and branch_record_bound(drill.record_bytes(workflows), drill_transcript))
    check("a record edited to another ref, to a drill, or from a drill to the integration ref is not bound",
          relabelled != written
          and not branch_record_bound(other.record_bytes(workflows), transcript)
          and not branch_record_bound(relabelled, transcript)
          and not branch_record_bound(written, drill_transcript))
    check("a transcript with no receipt or two receipts binds no record",
          not branch_record_bound(written, "act-ci: running\n")
          and not branch_record_bound(written, transcript + integration.receipt(workflows) + "\n"))
    # The worktree is untrusted: read the schema without following links, and
    # execute only bytes equal to this runner's own pin, never the file again.
    raw, _info = read_regular_file_bounded(shipping_root, "scripts/ci_manifest.py", maximum=1 << 20,
                                           description="shipping evidence schema")
    pinned = hashlib.sha256(raw).hexdigest() == EVIDENCE_HELPERS["ci_manifest.py"]
    check("the evidence schema judged here is the pinned helper", pinned)
    if not pinned:
        return
    with tempfile.TemporaryDirectory(prefix="act-ci-schema-selftest-") as staged_raw:
        staged = pathlib.Path(staged_raw) / "ci_manifest.py"
        staged.write_bytes(raw)  # the pinned bytes read above, never the worktree file again
        staged.chmod(0o444)
        loader = importlib.util.spec_from_file_location("act_ci_selftest_ci_manifest", staged)
        if loader is None or loader.loader is None:
            check("the staged evidence schema loads", False)
            return
        schema = importlib.util.module_from_spec(loader)
        loader.loader.exec_module(schema)
    subject_errors = schema.subject_errors

    def schema_refuses(subject: dict[str, str]) -> bool:
        """True when the shipping schema rejects `subject`."""
        try:
            subject_errors(subject)
        except ValueError:
            return True
        return False

    check("the shipping schema accepts both subjects",
          not schema_refuses(pr_subject) and not schema_refuses(push_subject))
    check("the shipping schema refuses a push subject carrying the PR's base keys or a ref, "
          "which is why the ref lives in the branch record",
          schema_refuses({**push_subject, "base": tip, "merge_base": tip})
          and schema_refuses({**push_subject, "ref": "refs/heads/dev-soft-core"}))


def scope_fixture_push_outputs(root: pathlib.Path, script: str, event: Mapping[str, object],
                               *, act: bool) -> dict[str, str]:
    """Execute one shipping scope body for a push `event` and read every output it publishes."""
    with tempfile.TemporaryDirectory(prefix="scope-push-") as raw:
        work = pathlib.Path(raw)
        output = work / "output"
        env = dict(scope_fixture_environment(root), ACT="true" if act else "false", EVENT_NAME="push",
                   PUSH_BEFORE_SHA=str(event["before"]), GITHUB_SHA=str(event["after"]),
                   PR_BASE_REF="", PR_HEAD_SHA="", PR_DRAFT="",
                   GITHUB_OUTPUT=str(output), RUNNER_TEMP=raw)
        # Use the interpreter running the gate for the workflow's python3.
        (work / "python3").symlink_to(sys.executable)
        env["PATH"] = raw + os.pathsep + env["PATH"]
        subprocess.run(["bash", "-euo", "pipefail", "-c", script], cwd=root,
                       env=env, check=True, capture_output=True, text=True)
        return dict(line.split("=", 1) for line in output.read_text().splitlines())


def selftest_branch_scope(tally: SelftestTally, fixture: SelftestFixture, shipping_root: pathlib.Path) -> None:
    """Arms: a branch replay of a docs-only tip still runs every RTL gate (all three scope steps).

    A batch validates the whole tip, so the push range of its last merge must
    not decide which gates run. The fixture's tip changes one page; the
    hosted push scope of rtl-fast.yml judges that range docs-only, which
    proves the fixture discriminates, and under act every scope step must
    answer RTL-relevant.
    """
    check = tally.check
    with tempfile.TemporaryDirectory(prefix="act-ci-branch-scope-") as raw:
        root = pathlib.Path(raw)
        scope_fixture_git(root, "init", "--quiet")
        (root / "scripts").mkdir()
        classifier, _info = read_regular_file_bounded(
            shipping_root, "scripts/ci_scope.py", maximum=MAX_CHECKED_FILE_BYTES,
            description="branch scope classifier",
        )
        (root / "scripts/ci_scope.py").write_bytes(classifier)
        (root / "hdl").mkdir()
        (root / "hdl/x.sv").write_text("// RTL\n", encoding="utf-8")
        scope_fixture_git(root, "add", ".")
        scope_fixture_git(root, "commit", "--quiet", "-m", "Batch base")
        before = scope_fixture_git(root, "rev-parse", "HEAD")
        tip = scope_fixture_commit_file(root, before, "docs/note.md", "Batch documentation\n")
        run = resolve_branch_head(BranchRequest("dev-soft-core", tip), fixture.repository,
                                  query_tip=lambda *_a: tip, emit=lambda _m: None)
        event = build_event(run, verify_branch_history(run, root, root / ".scope-home"))
        hosted = scope_fixture_push_outputs(
            root, scope_fixture_scope_script(shipping_root, "rtl-fast.yml", "changes", "scope"),
            event, act=False)
        check("the fixture tip is docs-only for a hosted push of rtl-fast.yml", hosted == {"rtl": "false"})
        for workflow, job, step, expected in (
                ("rtl.yml", "full-ci-gate", "gate", {"rtl": "true", "run_full": "true"}),
                ("rtl-fast.yml", "changes", "scope", {"rtl": "true"}),
                ("elaborate.yml", "elaborate", "scope", {"rtl": "true"})):
            script = scope_fixture_scope_script(shipping_root, workflow, job, step)
            check(f"a branch replay of a docs-only tip runs every RTL gate of {workflow}",
                  scope_fixture_push_outputs(root, script, event, act=True) == expected)


#: Every job-level ``if`` of the four workflows, and whether it lets the job
#: run in a branch replay: a push event, the scope steps publishing rtl=true
#: and run_full=true (selftest_branch_scope), and every needed job green.
#: Only the physical gPTP job, which runs on a schedule or dispatch, skips.
#: A condition this table does not hold fails the arm until it is judged.
BRANCH_RUN_CONDITIONS: dict[str | None, bool] = {
    None: True,
    "${{ always() }}": True,
    "${{ always() && !cancelled() }}": True,
    "${{ always() && (github.event_name == 'push' || github.event_name == 'pull_request') }}": True,
    "${{ always() && (github.event_name == 'push' || (github.event_name == 'pull_request' "
    "&& github.event.pull_request.head.repo.full_name == github.repository)) }}": True,
    "${{ needs.changes.outputs.rtl == 'true' }}": True,
    "${{ needs.full-ci-gate.outputs.run_full == 'true' }}": True,
    "${{ always() && needs.full-ci-gate.outputs.run_full == 'true' }}": True,
    "${{ always() && (needs.full-ci-gate.result != 'success' "
    "|| needs.full-ci-gate.outputs.run_full != 'false') }}": True,
    "${{ needs.full-ci-gate.outputs.run_full == 'true' && (github.event_name == 'schedule' "
    "|| github.event_name == 'workflow_dispatch') }}": False,
}


def selftest_branch_workflow_pins(tally: SelftestTally, shipping_root: pathlib.Path) -> None:
    """Arms: the reviewed workflow set is the shipping tree's, and any other set is refused, naming why."""
    check = tally.check
    with tempfile.TemporaryDirectory(prefix="act-ci-branch-pins-") as raw:
        checkout = pathlib.Path(raw)
        (checkout / ".github/workflows").mkdir(parents=True)
        for relative in sorted(BRANCH_WORKFLOWS):
            copied, _info = read_regular_file_bounded(shipping_root, relative, maximum=MAX_WORKFLOW_BYTES,
                                                      description="reviewed workflow")
            (checkout / relative).write_bytes(copied)
        shipped = sorted(path.relative_to(shipping_root).as_posix()
                         for path in (shipping_root / ".github/workflows").rglob("*") if path.is_file())
        check("BRANCH_WORKFLOWS pins every shipping workflow file and nothing else",
              shipped == sorted(BRANCH_WORKFLOWS))
        check("the shipping workflows are the reviewed set",
              refusal_text(lambda: require_reviewed_branch_workflows(checkout)) == "")
        docs = checkout / WORKFLOWS["docs"]
        reviewed = docs.read_bytes()
        docs.write_bytes(reviewed + b"\n")
        check("one changed byte is refused, naming the file",
              ".github/workflows/docs.yml differs" in refusal_text(lambda: require_reviewed_branch_workflows(checkout)))
        docs.unlink()
        check("a missing reviewed workflow is refused",
              ".github/workflows/docs.yml is missing" in refusal_text(
                  lambda: require_reviewed_branch_workflows(checkout)))
        docs.write_bytes(reviewed)
        (checkout / ".github/workflows/nested").mkdir()
        (checkout / ".github/workflows/nested/extra.yml").write_text("name: extra\n")
        check("an extra file anywhere under .github/workflows/ is refused",
              ".github/workflows/nested/extra.yml is not reviewed" in refusal_text(
                  lambda: require_reviewed_branch_workflows(checkout)))
        (checkout / ".github/workflows/nested/extra.yml").unlink()
        (checkout / ".github/workflows/nested/link.yml").symlink_to(docs)
        check("a symlink under .github/workflows/ is refused",
              "not a regular file" in refusal_text(lambda: require_reviewed_branch_workflows(checkout)))


def selftest_branch_job_conditions(tally: SelftestTally, shipping_root: pathlib.Path) -> None:
    """Arms: in a branch replay every job of the four workflows runs, except the physical gPTP job."""
    check = tally.check
    unjudged: list[str] = []
    skipped: list[tuple[str, str]] = []
    for alias, relative in WORKFLOWS.items():
        jobs = load_workflow(shipping_root, relative).get("jobs")
        if not isinstance(jobs, dict):
            unjudged.append(f"{relative}: no jobs mapping")
            continue
        for job_id, job in jobs.items():
            condition = job.get("if") if isinstance(job, dict) else "malformed job"
            if condition not in BRANCH_RUN_CONDITIONS:
                unjudged.append(f"{relative}:{job_id}: {condition!r}")
            elif not BRANCH_RUN_CONDITIONS[condition]:
                skipped.append((alias, job_id))
    check("every job condition of the four workflows is judged for a branch replay: "
          + ("; ".join(unjudged) or "none unjudged"), unjudged == [])
    check("a branch replay skips the physical gPTP job and nothing else",
          skipped == [("rtl-full", "physical-gptp")])


#: First-parent commits of the branch fixture whose workflows are not the
#: reviewed set, each restored by the next: (name, workflow file, the
#: shipping text, its replacement). An empty shipping text adds the file.
#: They are rtl-fast.yml's range-only push scope from before branch runs,
#: a job output that publishes false, a workflow without its push trigger,
#: a mandatory job under the physical gPTP job's false condition, and one
#: workflow the runner has never reviewed.
STALE_WORKFLOWS = (
    ("range-only-scope", "rtl-fast.yml",
     '            if [ "${ACT:-false}" = true ]; then\n'
     '              # A local push replay (act_ci.py --branch) validates the whole\n'
     '              # tip for a batch, never the last merge alone: every file counts.\n'
     '              git ls-files > "$RUNNER_TEMP/changed-files"\n'
     '            elif [ -n "$base" ] \\\n',
     '            if [ -n "$base" ] \\\n'),
    ("run-full-false", "rtl.yml",
     "      run_full: ${{ steps.gate.outputs.run_full }}\n", "      run_full: 'false'\n"),
    ("no-push-trigger", "rtl.yml", "  push:\n    branches:\n      - dev\n", ""),
    ("known-false-condition", "rtl.yml",
     "    name: Verilator shard ${{ matrix.shard }}/${{ matrix.total }}\n    needs: full-ci-gate\n"
     "    if: ${{ needs.full-ci-gate.outputs.run_full == 'true' }}\n",
     "    name: Verilator shard ${{ matrix.shard }}/${{ matrix.total }}\n    needs: full-ci-gate\n"
     "    if: ${{ needs.full-ci-gate.outputs.run_full == 'true' && "
     "(github.event_name == 'schedule' || github.event_name == 'workflow_dispatch') }}\n"),
    ("unreviewed-workflow", "extra.yml", "", "name: extra\non: push\njobs: {}\n"),
)


def branch_main_remote(root: pathlib.Path, shipping_root: pathlib.Path) -> dict[str, str]:
    """A local stand-in for the remote: the shipping workflows and an integration branch history.

    First-parent history of the tip: tip -> merge -> older -> root -> one
    commit per STALE_WORKFLOWS entry, each restored by the next -> first,
    where the merge's second parent is a side commit and root restores the
    shipping workflows. An open PR's head sits on its own branch, and a drill
    branch and dev point at the same tip.
    """
    scope_fixture_git(root, "init", "--quiet")
    shipped = {}
    for relative in WORKFLOWS.values():
        raw, _info = read_regular_file_bounded(shipping_root, relative, maximum=MAX_WORKFLOW_BYTES,
                                               description="branch fixture workflow")
        shipped[relative] = raw.decode("utf-8")
        (root / relative).parent.mkdir(parents=True, exist_ok=True)
        (root / relative).write_text(shipped[relative], encoding="utf-8")
    scope_fixture_git(root, "add", ".")
    scope_fixture_git(root, "commit", "--quiet", "-m", "First")
    shas = {"first": scope_fixture_git(root, "rev-parse", "HEAD")}
    parent = shas["first"]
    for name, workflow, shipping_text, stale_text in STALE_WORKFLOWS:
        relative = ".github/workflows/" + workflow
        if shipping_text:
            assert shipped[relative].count(shipping_text) == 1, f"stale fixture {name} missed"
            stale = shipped[relative].replace(shipping_text, stale_text)
        else:
            stale = stale_text
        shas[name] = scope_fixture_commit_file(root, parent, relative, stale)
        if shipping_text:
            parent = scope_fixture_commit_file(root, shas[name], relative, shipped[relative])
        else:
            scope_fixture_git(root, "rm", "--quiet", relative)
            scope_fixture_git(root, "commit", "--quiet", "-m", "Restore the reviewed workflows")
            parent = scope_fixture_git(root, "rev-parse", "HEAD")
    shas["root"] = parent
    shas["older"] = scope_fixture_commit_file(root, shas["root"], "docs/older.md", "Older\n")
    shas["side"] = scope_fixture_commit_file(root, shas["root"], "docs/side.md", "Side\n")
    scope_fixture_git(root, "checkout", "--quiet", "--detach", shas["older"])
    scope_fixture_git(root, "merge", "--quiet", "--no-ff", "--no-edit", shas["side"])
    shas["merge"] = scope_fixture_git(root, "rev-parse", "HEAD")
    shas["tip"] = scope_fixture_commit_file(root, shas["merge"], "docs/tip.md", "Tip\n")
    shas["open"] = scope_fixture_commit_file(root, shas["tip"], "docs/open.md", "Open PR\n")
    for ref, sha in (("dev-soft-core", shas["tip"]), ("dev", shas["tip"]),
                     ("ci-drill/2026-12-24", shas["tip"]), ("open-pr", shas["open"])):
        scope_fixture_git(root, "update-ref", f"refs/heads/{ref}", sha)
    return shas


@dataclass
class BranchMainResult:
    """What one main() branch dry run against the local remote did."""

    status: int
    stdout: str
    stderr: str
    resolves: list[dict[str, object]]
    fetches: list[list[str]]
    remotes: list[str]
    written: dict[str, object]
    histories: int

    def combined(self) -> list[str]:
        """The final act argv the dry run printed, or [] when it printed none."""
        lines = [line for line in self.stdout.splitlines() if line.startswith("act-ci: combined ")]
        return shlex.split(lines[0].split(": ", 2)[2]) if len(lines) == 1 else []

    def receipts(self) -> list[str]:
        """Every branch receipt line the run printed."""
        return [line for line in self.stdout.splitlines() if line.startswith("act-ci: branch receipt ")]

    def event(self) -> object:
        """The event file act would read, decoded: the one at the final argv's --eventpath, else None."""
        argv = self.combined()
        return self.written.get(argv[argv.index("--eventpath") + 1]) if "--eventpath" in argv else None


def branch_main_dry_run(remote: pathlib.Path, tip: str, repository: str, *argv: str,
                        integrity_fails: bool = False) -> BranchMainResult:
    """main() for a branch dry run, with GitHub answered by the local remote and Docker by stand-ins.

    `integrity_fails` plants a failing final integrity check, the last check
    before the dry run prints its act argv. Every event file the run wrote is
    read back, as bytes on disk, just before its run directory is removed.
    The reviewed-workflow check runs as in production, on the runner's own
    BRANCH_WORKFLOWS.

    Only the remote's address is redirected: the fetch argv main builds is
    recorded as built, then run against the local remote. The trusted-runner,
    worktree, sandbox and Docker checks are the PR transcript's stand-ins, and
    the submodule manifest check, which the fixture has no submodules for, is
    skipped too.
    """
    resolves: list[dict[str, object]] = []
    fetches: list[list[str]] = []
    remotes: list[str] = []
    written: dict[str, object] = {}
    histories: list[str] = []
    real_resolve, real_capture = resolve_branch_head, capture
    real_directory, real_history = temporary_run_directory, verify_branch_history

    def resolve(request: BranchRequest, repo: str) -> ValidatedRun:
        """The real resolve, with the live lookup answered by the local remote's tip."""
        resolves.append({"request": request, "repository": repo})
        return real_resolve(request, repo, query_tip=lambda *_a: tip)

    def redirected(arguments: Sequence[str], **kwargs: object) -> str:
        """Run every command as built, except that origin is the local remote."""
        words = list(arguments)
        if words[-4:-1] == ["remote", "add", "origin"]:
            remotes.append(words[-1])
            words[-1] = str(remote)
        if "fetch" in words:
            at = words.index("fetch")
            fetches.append(words[at:])
            words[at:at] = ["-c", "protocol.file.allow=always"]
        return real_capture(words, **kwargs)  # type: ignore[arg-type]

    @contextlib.contextmanager
    def kept_events(use_sudo: bool) -> Iterator[pathlib.Path]:
        """The real run directory; each event file in it is decoded just before it is removed."""
        with real_directory(use_sudo) as run_root:
            try:
                yield run_root
            finally:
                for event_file in run_root.glob("state/*/event.json"):
                    written[str(event_file)] = json.loads(event_file.read_bytes())

    def counted_history(*args: object) -> BranchPush:
        """The real history check, counted."""
        histories.append("checked")
        return real_history(*args)  # type: ignore[arg-type]

    @contextlib.contextmanager
    def dry_boundary(planned: DockerBoundary, **_kwargs: object) -> Iterator[DockerBoundary]:
        """The transcript's boundary stand-in."""
        yield replace(planned, network_id="a" * 64, gateway="172.18.0.1",
                      toolcache_owned=True, toolcache_seeded=True)

    def failing_integrity(*_args: object) -> None:
        """A final integrity check that refuses."""
        raise Refusal("planted integrity failure")

    stdout, stderr = io.StringIO(), io.StringIO()
    integrity = {"check_run_integrity": failing_integrity} if integrity_fails else {}
    with mock.patch.dict(os.environ, {"PATH": SAFE_PATH}, clear=True), mock.patch.multiple(
        sys.modules[__name__],
        **integrity,
        resolve_branch_head=resolve,
        capture=redirected,
        temporary_run_directory=kept_events,
        verify_branch_history=counted_history,
        validate_bootstrap_options=lambda *_a, **_k: None,
        validate_runner=lambda *_a, **_k: None,
        resolve_act_binary=lambda *_a: "/trusted/act",
        validate_act_binary=lambda *_a, **_k: None,
        validate_checkout=lambda *_a, **_k: None,
        validate_submodule_manifest=lambda *_a, **_k: None,
        validate_workflow_sandbox=lambda *_a, **_k: None,
        initialize_required_submodules=lambda *_a, **_k: None,
        inspect_docker_boundary=lambda *_a, **_k: None,
        temporary_docker_boundary=dry_boundary,
        allocate_tcp_port=lambda: 43210,
    ), mock.patch.object(os, "cpu_count", return_value=512), contextlib.redirect_stdout(
        stdout
    ), contextlib.redirect_stderr(stderr):
        try:
            status = contextvars.copy_context().run(main, [
                "act_ci.py", *argv, "--repo", repository, "--dry-run",
                "--cpu-ranges", ",".join(BOOKED_CPU_RANGES.get())])
        except SystemExit as exc:
            status = exc.code if isinstance(exc.code, int) else RC_REFUSED
    return BranchMainResult(status, stdout.getvalue(), stderr.getvalue(), resolves, fetches, remotes,
                            written, len(histories))


#: The final act argv of the PR transcript's dry run (selftest_validation_transcript),
#: as printed by the runner before branch runs existed, with its per-run
#: directory, owner token and head SHA as placeholders (normalized_act_argv).
#: A branch run's argv is the same word for word except its event word.
PR_DRY_RUN_ARGV = (
    "/trusted/act", "pull_request", "--strict", "--no-recurse", "--rm",
    "--directory", "<run>/candidate/<head>", "--workflows", "<run>/tmp/selected-workflows",
    "--eventpath", "<run>/state/<head>/event.json",
    "--platform", "ubuntu-24.04=catthehacker/ubuntu:full-latest",
    "--artifact-server-path", "<run>/state/<head>/artifacts/combined",
    "--artifact-server-addr", "172.18.0.1", "--artifact-server-port", "43210",
    "--action-cache-path", "<run>/state/<head>/actions", "--action-offline-mode",
    "--cache-server-path", "<run>/state/<head>/workflow-cache",
    "--cache-server-addr", "172.18.0.1", "--cache-server-port", "0",
    "--env-file", "<run>/state/<head>/empty.env", "--secret-file", "<run>/state/<head>/empty.secrets",
    "--var-file", "<run>/state/<head>/empty.vars", "--input-file", "<run>/state/<head>/empty.input",
    "--secret", "GITHUB_TOKEN=", "--container-daemon-socket", "-", "--concurrent-jobs", "4",
    "--env", "MILAN_CI_CPU_RANGES=0-15,16-31,32-47,48-63", "--env", "MILAN_CI_FALLBACK_CPUS=12",
    "--container-options", "--label=org.kebag-logic.milan-act-ci.owner=<owner> --memory=8g --memory-swap=8g",
    "--network", "milan-act-ci-<owner>", "--json", "--verbose",
)


def normalized_act_argv(argv: Sequence[str], head: str) -> list[str]:
    """An act argv with its per-run directory, owner token and `head` SHA written as placeholders."""
    words = []
    for word in argv:
        word = re.sub(r"^.*/milan-act-ci-[0-9a-f]{32}/", "<run>/", word)
        word = word.replace(head, "<head>")
        words.append(re.sub(r"(?<![0-9a-f])[0-9a-f]{32}(?![0-9a-f])", "<owner>", word))
    return words


def act_event_word(argv: Sequence[str]) -> str:
    """The event an act argv replays: the word after the act executable, or "" when there is none."""
    return argv[argv.index("/trusted/act") + 1] if "/trusted/act" in argv[:-1] else ""


def selftest_branch_main(tally: SelftestTally, fixture: SelftestFixture, shipping_root: pathlib.Path) -> None:
    """Arms: main() drives a branch run to its final act argv, event and fetch, and refuses with reasons.

    Each value is read where the run produced it: the arguments main handed
    the resolve, the fetch argv as materialization built it, the event the
    run wrote, the receipt it printed and the act argv it would spawn.
    """
    check = tally.check
    repository = fixture.repository
    with tempfile.TemporaryDirectory(prefix="act-ci-branch-main-") as raw:
        remote = pathlib.Path(raw) / "remote"
        remote.mkdir()
        shas = branch_main_remote(remote, shipping_root)
        tip = shas["tip"]

        def dry(*argv: str, integrity_fails: bool = False) -> BranchMainResult:
            """main() for a branch dry run against this remote."""
            return branch_main_dry_run(remote, tip, repository, *argv, integrity_fails=integrity_fails)

        def tree(sha: str) -> str:
            """The fixture commit's tree."""
            return scope_fixture_git(remote, "rev-parse", f"{sha}^{{tree}}")

        def push_event(sha: str, before: str, ref: str = "refs/heads/dev-soft-core") -> dict[str, object]:
            """The push event a branch run of `sha` from `before` must write."""
            return {"ref": ref, "before": before, "after": sha,
                    "created": False, "deleted": False, "forced": False,
                    "repository": {"full_name": repository, "default_branch": DEFAULT_BASE},
                    "head_commit": {"id": sha}}

        def receipt(sha: str, before: str) -> str:
            """The receipt of an integration branch run of `sha` from `before`, record digest included."""
            record = {"schema": BRANCH_PUSH_SCHEMA, "repository": repository, "ref": "refs/heads/dev-soft-core",
                      "head": sha, "tree": tree(sha), "before": before, "tip_at_invocation": tip,
                      "drill": False, "workflows": ["docs", "elaborate", "rtl-fast", "rtl-full"]}
            digest = hashlib.sha256((json.dumps(record, sort_keys=True) + "\n").encode()).hexdigest()
            return (f"act-ci: branch receipt refs/heads/dev-soft-core head {sha} tree {tree(sha)} "
                    f"before {before} live tip {tip} record sha256 {digest}")

        plain = dry("--branch", "dev-soft-core", "--sha", tip)
        argv = plain.combined()
        check("a branch dry run through main succeeds", plain.status == RC_OK and plain.stderr == "")
        check("main hands the resolve the branch, the SHA and no before",
              plain.resolves == [{"request": BranchRequest("dev-soft-core", tip), "repository": repository}])
        check("the branch run fetches exactly its own branch from the public repository",
              plain.remotes == [f"https://github.com/{repository}.git"]
              and plain.fetches == [["fetch", "--force", "--no-tags", "origin",
                                     "refs/heads/dev-soft-core:refs/remotes/origin/dev-soft-core"]])
        check("the event file act reads is the push of the tip from its first parent",
              plain.event() == push_event(tip, shas["merge"]) and len(plain.written) == 1)
        check("the history is checked once",
              plain.histories == 1)
        check("the receipt is printed once, after the lookup and before act",
              plain.receipts() == [receipt(tip, shas["merge"])]
              and plain.stdout.index("read at invocation") < plain.stdout.index("branch receipt")
              < plain.stdout.index("act-ci: combined "))
        check("act is spawned for a push of every workflow, with the PR run's argv but for the event word",
              normalized_act_argv(argv, tip)
              == [("push" if word == "pull_request" else word) for word in PR_DRY_RUN_ARGV]
              and "act-ci: combined docs,elaborate,rtl-fast,rtl-full: " in plain.stdout)

        late = dry("--branch", "dev-soft-core", "--sha", tip, integrity_fails=True)
        check("a run refused by its last pre-job check prints no receipt",
              late.status == RC_REFUSED and "planted integrity failure" in late.stderr
              and late.receipts() == [] and late.combined() == [])

        older = dry("--branch", "dev-soft-core", "--sha", shas["merge"], "--before", shas["root"])
        check("an older tip from a named earlier tip: main forwards --before and the event file carries it",
              older.status == RC_OK
              and older.resolves == [{"request": BranchRequest("dev-soft-core", shas["merge"], shas["root"]),
                                      "repository": repository}]
              and older.event() == push_event(shas["merge"], shas["root"])
              and older.receipts() == [receipt(shas["merge"], shas["root"])]
              and act_event_word(older.combined()) == "push"
              and "act-ci: combined docs,elaborate,rtl-fast,rtl-full: " in older.stdout)

        drill = dry("--branch", "ci-drill/2026-12-24", "--sha", tip, "--drill")
        check("a drill run fetches its drill ref and its receipt says drill",
              drill.status == RC_OK
              and drill.fetches == [["fetch", "--force", "--no-tags", "origin",
                                     "refs/heads/ci-drill/2026-12-24:refs/remotes/origin/ci-drill/2026-12-24"]]
              and drill.event() == push_event(tip, shas["merge"], "refs/heads/ci-drill/2026-12-24")
              and len(drill.receipts()) == 1 and drill.receipts()[0].endswith(" (drill)"))

        selftest_branch_main_refusals(check, dry, shas)

def selftest_branch_main_refusals(check: Callable[[str, bool], None], dry: Callable[..., BranchMainResult],
                                  shas: Mapping[str, str]) -> None:
    """Arms: main refuses a branch run, naming why, before any receipt, event file or act argv."""
    tip = shas["tip"]
    for name, workflow, shipping_text, _stale_text in STALE_WORKFLOWS:
        stale = dry("--branch", "dev-soft-core", "--sha", shas[name])
        reason = f".github/workflows/{workflow} " + ("differs" if shipping_text else "is not reviewed")
        check(f"main refuses the {name} commit, naming its workflow, before any receipt, event or act argv",
              stale.status == RC_REFUSED and reason in stale.stderr and stale.histories == 1
              and stale.receipts() == [] and stale.combined() == [] and stale.written == {})
    for label, argv_tail, reason, fetched in (
            ("an open PR's head", ["--sha", shas["open"]], "was never a dev-soft-core tip", True),
            ("a merged PR's own commit", ["--sha", shas["side"]], "was never a dev-soft-core tip", True),
            ("a side-branch before", ["--sha", tip, "--before", shas["side"]],
             "never an earlier dev-soft-core tip", True),
            ("a before that is not an ancestor", ["--sha", tip, "--before", shas["open"]],
             "never an earlier dev-soft-core tip", True),
            ("an abbreviated before", ["--sha", tip, "--before", shas["root"][:12]],
             "--before must be a full 40-hex commit SHA", False)):
        refused_run = dry("--branch", "dev-soft-core", *argv_tail)
        check(f"main refuses {label}, naming why, with no receipt and no act argv",
              refused_run.status == RC_REFUSED and reason in refused_run.stderr
              and refused_run.receipts() == [] and refused_run.combined() == []
              and bool(refused_run.fetches) == fetched)
    for label, branch_argv in (
            ("a branch outside the allow-list", ["--branch", "main", "--sha", tip]),
            ("a drill branch without --drill", ["--branch", "ci-drill/2026-12-24", "--sha", tip])):
        refused_run = dry(*branch_argv)
        check(f"main refuses {label} before any fetch",
              refused_run.status == RC_REFUSED and refused_run.fetches == [] and refused_run.written == {})


def selftest_branch_record_written(tally: SelftestTally, fixture: SelftestFixture,
                                   pr_run: ValidatedRun, shipping_root: pathlib.Path) -> None:
    """Arms: a branch run writes its record into the evidence directory; a PR run writes none."""
    check = tally.check
    tip = fixture.live_tip
    branch_run = resolve_branch_head(BranchRequest("dev-soft-core", tip), fixture.repository,
                                     query_tip=lambda *_a: tip, emit=lambda _m: None)
    push = BranchPush(fixture.repository, "refs/heads/dev-soft-core", tip, TRANSCRIPT_TREE, tip,
                      TRANSCRIPT_BEFORE, False)
    with tempfile.TemporaryDirectory(prefix="act-ci-branch-record-") as raw:
        branch_evidence, pr_evidence = pathlib.Path(raw) / "branch", pathlib.Path(raw) / "pr"
        branch_evidence.mkdir()
        pr_evidence.mkdir()
        rc, message, output, log, _leased = run_workflow_control(
            branch_run, shipping_root, leftover_volumes=(),
            planted=PlantedRun(evidence_directory=branch_evidence))
        record = branch_evidence / BRANCH_PUSH_RECORD
        check("a branch run records its push and workflows beside the manifest it collects",
              rc == RC_OK and message == "" and record.is_file()
              and json.loads(record.read_text()) == push.record(("docs", "elaborate"))
              and ("manifest",) in log)
        check("its receipt is printed once, by the last pre-spawn gate, and names the written record",
              output.count("act-ci: branch receipt ") == 1
              and output.index("act-ci: running ") < output.index("act-ci: branch receipt ")
              and branch_record_bound(record.read_bytes(), output))
        rc, message, output, _log, _leased = run_workflow_control(
            pr_run, shipping_root, leftover_volumes=(), planted=PlantedRun(evidence_directory=pr_evidence))
        check("a PR run writes no branch record and prints no receipt",
              rc == RC_OK and not (pr_evidence / BRANCH_PUSH_RECORD).exists()
              and "branch receipt" not in output)


def selftest_branch_arguments(tally: SelftestTally) -> None:
    """Arms: the command line names exactly one subject; a branch run needs its SHA and every workflow."""
    check = tally.check
    sha = "4" * 40

    def usage_error(*argv: str) -> bool:
        """True when main() rejects `argv` as a usage error (argparse exit 2) before any work."""
        with contextlib.redirect_stderr(io.StringIO()):
            try:
                main(["act_ci.py", *argv])
            except SystemExit as exc:
                return exc.code == 2
        return False

    check("--branch with --pr is a usage error", usage_error("--branch", "dev", "--sha", sha, "--pr", "5"))
    check("--branch without --sha is a usage error", usage_error("--branch", "dev"))
    check("--sha without --branch is a usage error", usage_error("--pr", "5", "--sha", sha))
    check("--before without --branch is a usage error", usage_error("--pr", "5", "--before", sha))
    check("--drill without --branch is a usage error", usage_error("--pr", "5", "--drill"))
    check("a branch run of one workflow is a usage error: a branch run replays all of them",
          usage_error("--branch", "dev", "--sha", sha, "--workflow", "docs")
          and usage_error("--branch", "dev", "--sha", sha, "--workflow", "all", "--workflow", "docs"))
    check("--selftest refuses branch arguments",
          usage_error("--selftest", "--branch", "dev", "--sha", sha) and usage_error("--selftest", "--drill"))
    status, _stderr, reached = main_with_recorded_collaborators(
        ["--branch", "dev", "--sha", sha, "--workflow", "all"], {"PATH": SAFE_PATH})
    check("a branch run naming --workflow all proceeds to its first collaborator",
          status == RC_REFUSED and reached == ["validate_bootstrap_options"])


def selftest(shipping_root: pathlib.Path = ROOT) -> int:
    """Run every offline arm; RC_OK when all pass, else RC_FAILED."""
    tally = SelftestTally()
    fixture = selftest_fixture()
    pr, repository, base = fixture.pr, fixture.repository, fixture.base
    fixture_run = ValidatedRun(pr, repository, base)
    draft_raw = dict(fixture.raw)
    draft_raw["isDraft"] = True
    draft_run = ValidatedRun(PullRequest.from_json(draft_raw), repository, base)
    selftest_event_payload(tally, fixture, fixture_run, draft_run)
    selftest_branch_event(tally, fixture, fixture_run)
    selftest_branch_head(tally, fixture, fixture_run)
    selftest_branch_arguments(tally)
    selftest_branch_record(tally, fixture, fixture_run, shipping_root)
    selftest_branch_scope(tally, fixture, shipping_root)
    selftest_branch_job_conditions(tally, shipping_root)
    selftest_branch_workflow_pins(tally, shipping_root)
    selftest_branch_main(tally, fixture, shipping_root)
    tip = fixture.live_tip
    tally.refused("a run naming both a PR and a branch cannot be built",
                  lambda: ValidatedRun(pr, repository, tip, branch=BranchHead("dev", tip, tip)))
    tally.refused("a run naming neither a PR nor a branch cannot be built",
                  lambda: ValidatedRun(None, repository, tip))
    tally.refused("a branch run cannot validate against anything but the live tip it resolved",
                  lambda: ValidatedRun(None, repository, base, branch=BranchHead("dev", tip, tip)))
    resolved = selftest_base_resolution(tally, fixture)
    selftest_fetch_window(tally, fixture, resolved)
    selftest_scope_event(tally, fixture, shipping_root)
    selftest_scope_history_wiring(tally, shipping_root)
    selftest_flat_install(tally, shipping_root)
    selftest_validation_transcript(tally, fixture, resolved, shipping_root)
    selftest_runner_labels(tally)
    selftest_runner_label_replay(tally, resolved, shipping_root)
    selftest_slot_validation_path(tally, resolved, shipping_root)
    selftest_dry_run_cpu_ranges(tally, resolved, shipping_root)
    selftest_workflow_order(tally, resolved, shipping_root)
    selftest_branch_record_written(tally, fixture, resolved, shipping_root)
    selftest_cpu_range_warnings(tally, resolved, shipping_root)
    selftest_slot_memory_evidence(tally, resolved, shipping_root)
    selftest_action_launch_order(tally, resolved, shipping_root)
    selftest_trusted_runner(tally, fixture, resolved)
    selftest_wiring_pins(tally)
    tally.refused(
        "a validated run cannot be built on anything but a full commit SHA",
        lambda: ValidatedRun(pr, repository, "not-a-sha"),
    )
    selftest_remote_tip_lookup(tally, fixture)
    selftest_validation_base_fetch(tally, fixture)
    selftest_validation_base_trust(tally, fixture)
    selftest_materialized_base_fetch(tally, fixture)
    selftest_selection_and_metadata(tally, fixture)

    docker = selftest_run_directory_stages(tally, pr)
    with tempfile.TemporaryDirectory(prefix="act-ci-evidence-selftest-") as evidence_raw:
        selftest_evidence_boundary(tally, pathlib.Path(evidence_raw))

    inventory = selftest_container_ownership(tally, docker)
    selftest_cancelled_inventory(tally, docker, inventory)
    selftest_job_volume_stages(tally, docker, inventory)
    selftest_act_version(tally)
    selftest_spawn_handoff(tally)
    selftest_surviving_group(tally)
    selftest_nested_cleanup(tally)
    selftest_docker_timeout(tally)
    child_environment = selftest_child_signal_mask(tally)

    with tempfile.TemporaryDirectory(
        prefix="act-ci-capture-signal-selftest-"
    ) as raw_capture_probe:
        capture_probe_root = pathlib.Path(raw_capture_probe)
        selftest_captured_tree_probes(tally, capture_probe_root, child_environment)
        selftest_main_entry_probe(tally, capture_probe_root)
        selftest_git_remote_helper_probes(tally, capture_probe_root)

    selftest_remote_change(tally, fixture, fixture_run)
    selftest_act_signal_window(tally, fixture, fixture_run)
    selftest_interrupt_probe_signal_window(tally, docker)
    selftest_run_directory_rollback(tally)
    selftest_sudo_cleanup_failures(tally)
    selftest_installed_runner(tally, fixture)
    selftest_cleanup_failures(tally)

    with tempfile.TemporaryDirectory(prefix="act-ci-git-selftest-") as raw_temp:
        git_fixture = selftest_git_fixture(pathlib.Path(raw_temp), pr)
        selftest_index_flags(tally, git_fixture)
        selftest_branch_history(tally, git_fixture, pathlib.Path(raw_temp))
        selftest_submodule_manifest(tally, git_fixture)
        selftest_sandbox_policy(tally, git_fixture.repo)
        selftest_job_volume_scope(tally, git_fixture.repo)
        selftest_workflow_reader(tally, git_fixture.repo)

    selftest_shipping_workflows(tally, shipping_root)
    selftest_job_concurrency(tally, shipping_root)

    failures = tally.failures
    print("selftest:", "PASS" if failures == 0 else f"{failures} FAILURE(S)")
    return RC_OK if failures == 0 else RC_FAILED


def interrupt_selftest_sources(
    relative_workflow: str, seed_path: str, probe_path: str, marker: str
) -> dict[str, str]:
    """The three probe workflows by path: a sleeper, a cache writer, and a cache reader."""
    return {
        relative_workflow: (
            "name: interrupt-selftest\n"
            "on: pull_request\n"
            "jobs:\n"
            "  sleep:\n"
            "    runs-on: ubuntu-24.04\n"
            "    steps:\n"
            "      - run: sleep 300\n"
        ),
        seed_path: (
            "name: toolcache-seed-selftest\n"
            "on: pull_request\n"
            "jobs:\n"
            "  seed:\n"
            "    runs-on: ubuntu-24.04\n"
            "    steps:\n"
            "      - shell: bash\n"
            "        run: |\n"
            "          set -euo pipefail\n"
            f'          test "$RUNNER_TOOL_CACHE" = "{ACT_TOOLCACHE_TARGET}"\n'
            f'          printf "head-a\\n" > "$RUNNER_TOOL_CACHE/{marker}"\n'
        ),
        probe_path: (
            "name: toolcache-probe-selftest\n"
            "on: pull_request\n"
            "jobs:\n"
            "  probe:\n"
            "    runs-on: ubuntu-24.04\n"
            "    steps:\n"
            "      - shell: bash\n"
            "        run: |\n"
            "          set -euo pipefail\n"
            f'          test "$RUNNER_TOOL_CACHE" = "{ACT_TOOLCACHE_TARGET}"\n'
            f'          test ! -e "$RUNNER_TOOL_CACHE/{marker}"\n'
        ),
    }


def commit_interrupt_selftest_checkout(
    layout: RunLayout, workflow_sources: Mapping[str, str]
) -> None:
    """Write the probe workflows into the checkout, commit them, and write the event payload."""
    for path, contents in workflow_sources.items():
        workflow_path = layout.checkout / path
        workflow_path.parent.mkdir(parents=True, exist_ok=True)
        workflow_path.write_text(contents, encoding="utf-8")
    git = git_prefix()
    git_env = git_environment(layout.home)
    capture(
        [*git, "init", "--quiet", str(layout.checkout)],
        cwd=layout.root,
        env=git_env,
        description="interrupt self-test repository creation",
    )
    capture(
        [
            *git,
            "-C",
            str(layout.checkout),
            "add",
            *workflow_sources,
        ],
        cwd=layout.root,
        env=git_env,
        description="interrupt self-test workflow staging",
    )
    capture(
        [
            *git,
            "-C",
            str(layout.checkout),
            "-c",
            "user.name=act-ci selftest",
            "-c",
            "user.email=act-ci@example.invalid",
            "commit",
            "--quiet",
            "-m",
            "interrupt self-test",
        ],
        cwd=layout.root,
        env=git_env,
        description="interrupt self-test workflow commit",
    )
    layout.event_path.write_text(
        json.dumps({"action": "ready_for_review", "pull_request": {}}) + "\n",
        encoding="utf-8",
    )


def spawn_delayed_docker_cli_probe(
    layout: RunLayout, context: CommandContext
) -> tuple[str, str, bool]:
    """Run a volume create through a CLI that sleeps past its timeout; (token, volume, timed out)."""
    cli_probe_token = secrets.token_hex(16)
    cli_probe_volume = f"milan-act-ci-cli-timeout-{cli_probe_token}"
    cli_probe_script = layout.temporary / "delayed-docker-cli.py"
    cli_probe_script.write_text(
        "import subprocess, sys, time\n"
        "time.sleep(2)\n"
        "raise SystemExit(subprocess.run(sys.argv[1:], check=False).returncode)\n",
        encoding="utf-8",
    )
    cli_probe_script.chmod(0o555)
    cli_probe_command = [
        *isolated_command_prefix(sys.executable, context.use_sudo, context.env),
        "-I",
        str(cli_probe_script),
        require_tool("docker"),
        "volume",
        "create",
        "--driver",
        "local",
        "--label",
        f"{DOCKER_OWNER_LABEL}={cli_probe_token}",
        cli_probe_volume,
    ]
    cli_probe_timed_out = False
    try:
        run_tracked_process_group_command(
            cli_probe_command,
            context=context,
            timeout=0.2,
        )
    except subprocess.TimeoutExpired:
        cli_probe_timed_out = True
    time.sleep(2.2)
    return cli_probe_token, cli_probe_volume, cli_probe_timed_out


def require_delayed_docker_cli_contained(
    context: CommandContext,
    cli_probe_token: str,
    cli_probe_volume: str,
    cli_probe_timed_out: bool,
) -> None:
    """Refuse unless the timed-out CLI's delayed volume create never landed; a landed one is removed first."""
    cli_probe_inspect = run_docker(
        ["volume", "inspect", cli_probe_volume],
        context=context,
        description="delayed Docker CLI containment probe",
        check=False,
    )
    if cli_probe_inspect.returncode == 0:
        try:
            cli_probe_metadata = json.loads(cli_probe_inspect.stdout)[0]
            cli_probe_labels = cli_probe_metadata["Labels"]
        except (json.JSONDecodeError, IndexError, KeyError, TypeError) as exc:
            raise Refusal(
                "delayed Docker CLI probe left malformed volume metadata"
            ) from exc
        if (
            not isinstance(cli_probe_labels, dict)
            or cli_probe_labels.get(DOCKER_OWNER_LABEL) != cli_probe_token
        ):
            raise Refusal("delayed Docker CLI probe volume ownership changed")
        run_docker(
            ["volume", "rm", cli_probe_volume],
            context=context,
            description="delayed Docker CLI probe cleanup",
        )
        cli_probe_absent = run_docker(
            ["volume", "inspect", cli_probe_volume],
            context=context,
            description="delayed Docker CLI probe cleanup verification",
            check=False,
        )
        if (
            cli_probe_absent.returncode == 0
            or cli_probe_volume.lower()
            not in (cli_probe_absent.stderr or "").lower()
            or "no such volume"
            not in (cli_probe_absent.stderr or "").lower()
        ):
            raise Refusal("delayed Docker CLI probe volume survived cleanup")
        raise Refusal(
            "timed-out Docker CLI child survived and performed a delayed mutation"
        )
    missing_cli_probe = (cli_probe_inspect.stderr or "").lower()
    if (
        not cli_probe_timed_out
        or cli_probe_volume.lower() not in missing_cli_probe
        or "no such volume" not in missing_cli_probe
    ):
        raise Refusal("cannot verify delayed Docker CLI containment")


@dataclass(frozen=True)
class PlantedVolumes:
    """Act-shaped volumes the interrupt self-test creates itself, and the label that proves it did.

    `rival` is outside the sleeping job's lease and must survive untouched;
    `collision` is inside it and must refuse acquisition while surviving.
    `created` records intent before each create, so a create the daemon
    accepts after a CLI timeout is still reconciled by the final cleanup.
    """

    token: str
    rival: str
    collision: str
    created: list[str]


def new_planted_volumes() -> PlantedVolumes:
    """Two act-shaped volume names the runner did not create, under one fresh ownership label."""
    planted_token = secrets.token_hex(16)
    planted_digest = hashlib.sha256(planted_token.encode("ascii")).hexdigest()
    return PlantedVolumes(
        token=planted_token,
        rival=f"act-interrupt-rival-{planted_token}-{planted_digest}",
        collision=(
            f"act-interrupt-selftest-planted-{planted_token}-{planted_digest}"
        ),
        created=[],
    )


def planted_selftest_volume(
    name: str, planted: PlantedVolumes, *, context: CommandContext
) -> Mapping[str, object] | None:
    """The planted volume's record, None when absent; a foreign owner refuses."""
    volume = docker_volume_record(name, context=context)
    if volume is None:
        return None
    labels = volume.get("Labels")
    if (
        not isinstance(labels, dict)
        or labels.get(DOCKER_OWNER_LABEL) != planted.token
    ):
        raise Refusal(f"planted volume {name} ownership changed")
    return volume


def plant_selftest_volume(
    name: str, planted: PlantedVolumes, *, context: CommandContext
) -> None:
    """Create one act-shaped volume the runner did not create, labelled as planted."""
    # Record intent first: a create the daemon accepts after a CLI
    # timeout must still be reconciled by the final cleanup.
    planted.created.append(name)
    run_docker(
        [
            "volume",
            "create",
            "--label",
            f"{DOCKER_OWNER_LABEL}={planted.token}",
            name,
        ],
        context=context,
        description=f"planted volume {name} creation",
    )
    if planted_selftest_volume(name, planted, context=context) is None:
        raise Refusal(f"planted volume {name} did not appear")


def remove_planted_selftest_volume(
    name: str, planted: PlantedVolumes, *, context: CommandContext
) -> None:
    """Remove a planted volume and prove its absence; already absent is fine."""
    if planted_selftest_volume(name, planted, context=context) is None:
        return
    run_docker(
        ["volume", "rm", name],
        context=context,
        description=f"planted volume {name} removal",
    )
    if planted_selftest_volume(name, planted, context=context) is not None:
        raise Refusal(f"planted volume {name} survived removal")


def require_planted_collision_refused(
    planned: DockerBoundary,
    planted: PlantedVolumes,
    job_volume_prefix: str,
    *,
    context: CommandContext,
) -> None:
    """Plant both volumes, prove the in-scope one refuses acquisition, and leave the rival standing."""
    if (
        not ACT_JOB_VOLUME_RE.fullmatch(planted.rival)
        or is_leased_act_job_volume(planned, planted.rival)
        or not is_leased_act_job_volume(planned, planted.collision)
    ):
        raise Refusal("interrupt self-test planted names are misclassified")
    plant_selftest_volume(planted.rival, planted, context=context)
    plant_selftest_volume(planted.collision, planted, context=context)
    collision_message = ""
    try:
        with temporary_docker_boundary(
            new_docker_boundary(
                (job_volume_prefix,), slot=slot_of_environment(context.env)
            ),
            context=context,
        ):
            raise Refusal(
                "collision probe acquired a boundary despite a planted "
                "in-scope act job volume"
            )
    except Refusal as exc:
        collision_message = str(exc)
    if (
        planted.collision not in collision_message
        or "already exist" not in collision_message
    ):
        raise Refusal(
            "collision probe did not refuse the planted in-scope "
            f"volume: {collision_message}"
        )
    for name in (planted.rival, planted.collision):
        if planted_selftest_volume(name, planted, context=context) is None:
            raise Refusal(f"collision refusal did not preserve {name}")
    remove_planted_selftest_volume(planted.collision, planted, context=context)


def require_act_job_volumes_reclaimed(
    observed: Sequence[str],
    job_volume_scope: Mapping[str, str],
    planted: PlantedVolumes,
    *,
    context: CommandContext,
) -> None:
    """Prove both observed job volumes and every in-scope survivor are gone, and the rival is not."""
    if len(observed) != 2:
        raise Refusal("interrupt self-test did not observe the act job volumes")
    for name in observed:
        if docker_volume_record(name, context=context) is not None:
            raise Refusal(f"interrupt self-test left act job volume {name}")
    scope_boundary = new_docker_boundary(job_volume_scope.values())
    job_volume_survivors = [
        name
        for name in list_docker_volume_names(context=context)
        if is_leased_act_job_volume(scope_boundary, name)
    ]
    if job_volume_survivors:
        raise Refusal(
            "interrupt self-test left act job volume(s): "
            + ", ".join(job_volume_survivors)
        )
    if planted_selftest_volume(planted.rival, planted, context=context) is None:
        raise Refusal(
            "interrupt cleanup removed an act-shaped volume outside its lease"
        )


def reclaim_planted_selftest_volumes(
    planted: PlantedVolumes, *, context: CommandContext
) -> list[str]:
    """Remove every planted volume; the problems found, each also printed on stderr as it happens."""
    planted_errors: list[str] = []
    for name in planted.created:
        try:
            remove_planted_selftest_volume(name, planted, context=context)
        except Refusal as exc:
            planted_errors.append(str(exc))
            # A primary failure is propagating past this scope;
            # the residue must still be attributable on stderr.
            print(
                f"act-ci: interrupt self-test: {exc}",
                file=sys.stderr,
                flush=True,
            )
    return planted_errors


def require_expected_job_mounts(
    inventory: Sequence[Mapping[str, object]],
    selected: set[str],
    boundary: DockerBoundary,
) -> list[str]:
    """The two leased volumes an act job must mount: its workspace and that name's `-env` twin."""
    mounted = owned_volume_mounts(inventory, selected)
    if (
        len(mounted) != 2
        or mounted[1] != f"{mounted[0]}-env"
        or not all(
            is_leased_act_job_volume(boundary, name)
            for name in mounted
        )
    ):
        raise Refusal(
            "act job mounted an unexpected "
            "volume set: "
            + ", ".join(mounted)
        )
    return mounted


def run_completed_live_probe(
    selected_workflow: str,
    *,
    prefix: Sequence[str],
    layout: RunLayout,
    context: CommandContext,
    job_volume_scope: Mapping[str, str],
) -> None:
    """Run `selected_workflow` to completion in a fresh boundary; a non-zero exit is a Refusal."""
    with temporary_docker_boundary(
        new_docker_boundary(
            (job_volume_scope[selected_workflow],),
            slot=slot_of_environment(context.env),
        ),
        context=context,
    ) as probe_boundary:
        probe_command = build_act_command(
            prefix,
            selected_workflow,
            layout,
            allocate_tcp_port(),
            probe_boundary,
        )
        probe_command.append("--pull=false")
        require_act_job_volumes_absent(
            probe_boundary,
            context=context,
        )
        probe_result = run_act_process(
            probe_command,
            context=context,
        )
        if probe_result.returncode != 0:
            raise Refusal(
                f"{selected_workflow} exited "
                f"{probe_result.returncode}"
            )


@dataclass
class InterruptMonitor:
    """The worker that freezes a live act job once it is running, and the state main reads back.

    `started` is handed to run_act_process as its `started` hook and spawns the
    worker thread; main cancels and joins through `cancel`, `signal_lock`,
    `threads`, `completions`, and `problems`.
    """

    context: CommandContext
    boundary: DockerBoundary
    cancel: threading.Event = field(default_factory=threading.Event)
    frozen: threading.Event = field(default_factory=threading.Event)
    privileged_child_seen: threading.Event = field(default_factory=threading.Event)
    signal_lock: threading.Lock = field(default_factory=threading.Lock)
    problems: list[str] = field(default_factory=list)
    threads: list[threading.Thread] = field(default_factory=list)
    completions: list[threading.Event] = field(default_factory=list)
    observed_job_volumes: list[str] = field(default_factory=list)
    launched_process_group: int | None = None

    def started(self, process_group: int) -> None:
        """Record the launched group and start the monitor thread that will freeze it."""
        self.launched_process_group = process_group
        monitor_complete = threading.Event()
        monitor = threading.Thread(
            target=self.freeze_then_complete,
            args=(process_group, monitor_complete),
            name="act-ci-interrupt-monitor",
            daemon=True,
        )
        self.threads.append(monitor)
        self.completions.append(monitor_complete)
        start_cleanup_thread_or_refuse(
            monitor, "interrupt monitor"
        )

    def freeze_then_complete(
        self, process_group: int, monitor_complete: threading.Event
    ) -> None:
        """Run the freeze and mark completion however it ends."""
        try:
            self.freeze_live_act(process_group)
        finally:
            monitor_complete.set()

    def interrupt_main(self, message: str, sent_signal: int) -> None:
        """Record `message` and signal main, unless the monitor is already cancelled."""
        with self.signal_lock:
            if self.cancel.is_set():
                return
            if message:
                self.problems.append(message)
            os.kill(os.getpid(), sent_signal)

    def freeze_live_act(self, process_group: int) -> None:
        """Wait for an owned running job, then freeze its group; a missed deadline signals main."""
        deadline = time.monotonic() + 120
        while not self.cancel.is_set():
            try:
                inventory = docker_container_inventory(
                    context=self.context,
                    cancel=self.cancel,
                )
                if self.cancel.is_set():
                    return
                selected = owned_container_ids(inventory, self.boundary)
                if running_container_ids(inventory, selected):
                    self.freeze_running_job(process_group, inventory, selected)
                    return
            except Refusal:
                # Container creation/removal can race one inventory;
                # retry until the bounded deadline.
                pass
            if time.monotonic() >= deadline:
                self.interrupt_main(
                    "no owned running act container appeared "
                    "within 120s",
                    signal.SIGINT,
                )
                return
            self.cancel.wait(0.25)

    def freeze_running_job(
        self,
        process_group: int,
        inventory: Sequence[Mapping[str, object]],
        selected: set[str],
    ) -> None:
        """Verify the running job's cache and volume mounts and group, STOP it, and signal main."""
        use_sudo = self.context.use_sudo
        if self.cancel.is_set():
            return
        try:
            inspect_act_toolcache_volume(
                self.boundary,
                context=self.context,
            )
            if self.cancel.is_set():
                return
            verify_runner_toolcache_mounts(
                inventory,
                self.boundary,
                require_any=True,
            )
            self.observed_job_volumes[:] = require_expected_job_mounts(
                inventory, selected, self.boundary
            )
        except Refusal as exc:
            self.interrupt_main(str(exc), signal.SIGINT)
            return
        if self.cancel.is_set():
            return
        try:
            members = process_group_inventory(
                process_group
            )
            if not members:
                raise Refusal(
                    "live act process group disappeared"
                )
            if use_sudo:
                if not any(
                    pid != process_group and uid == 0
                    for pid, _state, uid in members
                ):
                    raise Refusal(
                        "no privileged act child appeared"
                    )
                self.privileged_child_seen.set()
            if self.cancel.is_set():
                return
        except (OSError, Refusal) as exc:
            self.interrupt_main(
                f"cannot freeze live act process: {exc}",
                signal.SIGINT,
            )
            return
        # Cancellation and the privileged STOP are
        # one serialized transition. Main cannot
        # begin Docker teardown until this worker
        # either completes the injection or exits.
        with self.signal_lock:
            if self.cancel.is_set():
                return
            try:
                signal_process_group(
                    process_group,
                    signal.SIGSTOP,
                    use_sudo=use_sudo,
                )
                frozen_members = (
                    wait_for_frozen_process_group(
                        process_group,
                        {
                            pid
                            for pid, _state, _uid in members
                        },
                    )
                )
                if use_sudo and not any(
                    pid != process_group
                    and uid == 0
                    and state.startswith("T")
                    for pid, state, uid in frozen_members
                ):
                    raise Refusal(
                        "privileged act child was not frozen"
                    )
                self.frozen.set()
                os.kill(os.getpid(), signal.SIGINT)
            except (OSError, Refusal) as exc:
                self.problems.append(
                    "cannot freeze live act process: "
                    f"{exc}"
                )
                os.kill(os.getpid(), signal.SIGINT)


def interrupt_live_act(command: Sequence[str], monitor: InterruptMonitor) -> None:
    """Run act until `monitor` freezes it and signals main; refuse unless the frozen group is gone."""
    use_sudo = monitor.context.use_sudo
    interrupted_signal: int | None = None
    try:
        held = signal.pthread_sigmask(signal.SIG_BLOCK, ())
        try:
            signal.pthread_sigmask(signal.SIG_UNBLOCK, CLEANUP_SIGNALS)
            require_act_job_volumes_absent(
                monitor.boundary, context=monitor.context
            )
            result = run_act_process(
                command,
                context=monitor.context,
                started=monitor.started,
            )
        finally:
            signal.pthread_sigmask(signal.SIG_SETMASK, held)
    except (KeyboardInterrupt, TerminationRequest) as exc:
        if (
            isinstance(exc, TerminationRequest)
            and exc.signum not in (signal.SIGINT, signal.SIGTERM)
        ):
            raise
        interrupted_signal = (
            signal.SIGINT
            if isinstance(exc, KeyboardInterrupt)
            else exc.signum
        )
    finally:
        cancel_and_join_cleanup_threads(
            monitor.cancel,
            monitor.signal_lock,
            list(
                zip(
                    monitor.threads,
                    monitor.completions,
                    strict=True,
                )
            ),
            monitor.problems,
        )
    if interrupted_signal is None:
        raise Refusal(
            f"interrupt self-test act process exited {result.returncode} "
            "before fault injection"
        )
    if interrupted_signal != signal.SIGINT:
        raise Refusal(
            "interrupt self-test did not deliver the expected SIGINT"
        )
    if monitor.problems:
        raise Refusal(monitor.problems[0])
    if not monitor.frozen.is_set():
        raise Refusal("interrupt self-test did not freeze act")
    if use_sudo and not monitor.privileged_child_seen.is_set():
        raise Refusal("interrupt self-test did not inspect root act")
    if monitor.launched_process_group is None:
        raise Refusal("interrupt self-test did not record the act group")
    if process_group_exists(
        monitor.launched_process_group, use_sudo=use_sudo
    ):
        raise Refusal("interrupt self-test left an act process-group member")


def interrupt_selftest_pull_request() -> PullRequest:
    """The synthetic PR the interrupt self-test materializes its probe workflows under."""
    return PullRequest(
        number=1,
        state="OPEN",
        draft=False,
        base_ref=DEFAULT_BASE,
        base_sha="1" * 40,
        head_ref="interrupt-selftest",
        head_sha="2" * 40,
        head_repo="kebag-logic/milan-fpga",
        cross_repo=False,
        url="https://github.com/kebag-logic/milan-fpga/pull/1",
    )


def run_interrupt_probe(
    workflows: Sequence[str],
    layout: RunLayout,
    prefix: Sequence[str],
    planted: PlantedVolumes,
    reaped: threading.Event,
    *,
    context: CommandContext,
) -> DockerBoundary:
    """Seed, probe, then freeze and reclaim one interrupted act job; the boundary it was planned in.

    `workflows` is the interrupted workflow followed by the tool-cache seed
    and probe workflows, in that order.
    """
    workflow, seed_workflow, probe_workflow = workflows
    job_volume_scope = workflow_job_volume_scope(
        layout.checkout, (workflow, seed_workflow, probe_workflow)
    )

    run_completed_live_probe(
        seed_workflow,
        prefix=prefix,
        layout=layout,
        context=context,
        job_volume_scope=job_volume_scope,
    )
    require_act_toolcache_absent(context=context)
    run_completed_live_probe(
        probe_workflow,
        prefix=prefix,
        layout=layout,
        context=context,
        job_volume_scope=job_volume_scope,
    )
    require_act_toolcache_absent(context=context)

    planned = new_docker_boundary(
        (job_volume_scope[workflow],), slot=slot_of_environment(context.env)
    )
    require_planted_collision_refused(
        planned, planted, job_volume_scope[workflow], context=context
    )
    with temporary_docker_boundary(
        planned,
        context=context,
    ) as boundary:
        command = build_act_command(
            prefix,
            workflow,
            layout,
            allocate_tcp_port(),
            boundary,
        )
        command.append("--pull=false")
        monitor = InterruptMonitor(context=context, boundary=boundary)
        cpu_ranges = job_cpu_ranges(
            boundary.slot, replay_container_concurrency(layout.checkout, (workflow,))
        )
        with job_cpu_range_monitor(boundary, cpu_ranges, context=context) as moved:
            interrupt_live_act(command, monitor)
        reaped.set()
        report_job_cpu_ranges(workflow, moved)
        if cpu_ranges and (moved.verified < 1 or moved.problems):
            raise Refusal(
                "interrupt self-test's CPU-range monitor did not verify the live job "
                "container on its reserved range"
            )
    require_act_job_volumes_reclaimed(
        monitor.observed_job_volumes,
        job_volume_scope,
        planted,
        context=context,
    )
    return planned


def release_interrupt_selftest_workflows(
    planted: PlantedVolumes, workflows: Sequence[str], *, context: CommandContext
) -> list[str]:
    """Reclaim every planted volume and drop the probe workflows; the problems found."""
    with blocked_cleanup_signals():
        planted_errors = reclaim_planted_selftest_volumes(planted, context=context)
        for selected_workflow in workflows:
            WORKFLOWS.pop(selected_workflow, None)
    return planted_errors


def require_interrupt_selftest_residue_absent(
    planned: DockerBoundary, reaped: threading.Event, *, context: CommandContext
) -> None:
    """Prove no owned container, tool-cache volume, or process group survived the interrupted run."""
    final_inventory = docker_container_inventory(context=context)
    survivors = owned_container_ids(final_inventory, planned)
    if survivors:
        raise Refusal(
            f"interrupt self-test left {len(survivors)} owned container(s)"
        )
    require_act_toolcache_absent(context=context)
    if not reaped.is_set():
        raise Refusal("interrupt self-test did not prove process-group absence")


def interrupt_selftest(
    act_binary: str, use_sudo: bool, slot: ReplaySlot = ReplaySlot(0)
) -> int:
    """Prove tool-cache separation, then SIGINT act and verify cleanup, inside `slot`'s daemon."""
    probe_pr = interrupt_selftest_pull_request()
    workflow = "interrupt-selftest"
    relative_workflow = ".github/workflows/interrupt-selftest.yml"
    seed_workflow = "toolcache-seed-selftest"
    seed_path = ".github/workflows/toolcache-seed-selftest.yml"
    probe_workflow = "toolcache-probe-selftest"
    probe_path = ".github/workflows/toolcache-probe-selftest.yml"
    marker = "milan-act-ci-cross-run-marker"
    with temporary_run_directory(use_sudo) as run_root:
        layout = make_layout(run_root, probe_pr)
        layout.checkout.mkdir(parents=True)
        workflow_sources = interrupt_selftest_sources(
            relative_workflow, seed_path, probe_path, marker
        )
        commit_interrupt_selftest_checkout(layout, workflow_sources)
        env = controlled_act_environment(layout, slot.number)
        context = CommandContext(use_sudo=use_sudo, cwd=layout.invocation, env=env)
        validate_isolation_layout(layout)
        with replay_slot(slot, context=context, scratch=layout.temporary):
            prefix = require_runtime(act_binary, use_sudo, layout, env)

            planted = new_planted_volumes()
            rival_preserved = False
            process_group_reaped = threading.Event()

            cli_probe_token, cli_probe_volume, cli_probe_timed_out = (
                spawn_delayed_docker_cli_probe(layout, context)
            )
            require_delayed_docker_cli_contained(
                context, cli_probe_token, cli_probe_volume, cli_probe_timed_out
            )

            try:
                WORKFLOWS[workflow] = relative_workflow
                WORKFLOWS[seed_workflow] = seed_path
                WORKFLOWS[probe_workflow] = probe_path
                planned = run_interrupt_probe(
                    (workflow, seed_workflow, probe_workflow),
                    layout,
                    prefix,
                    planted,
                    process_group_reaped,
                    context=context,
                )
                rival_preserved = True
            finally:
                planted_errors = release_interrupt_selftest_workflows(
                    planted, (workflow, seed_workflow, probe_workflow), context=context
                )
            if planted_errors:
                raise Refusal(
                    "interrupt self-test planted volume cleanup failed: "
                    + "; ".join(planted_errors)
                )
            if not rival_preserved:
                raise Refusal("interrupt self-test did not prove rival volume preservation")

            require_interrupt_selftest_residue_absent(
                planned, process_group_reaped, context=context
            )
    if run_root.exists() or run_root.is_symlink():
        raise Refusal("interrupt self-test left its exact run directory")
    print(
        "interrupt-selftest: PASS (SIGINT returned after the frozen act process "
        "group, containers, network, tool-cache volume, both act job volumes, "
        "and run directory were absent; a planted in-scope volume refused "
        "acquisition and a planted rival volume survived; the tool cache did "
        "not cross runs)"
    )
    if slot.isolated:
        print(
            f"interrupt-selftest: slot {slot.number}: its daemon, uplink, "
            "firewall table, slice and namespace were then torn down and "
            "proved absent"
        )
    return RC_OK


BOUNDARY_PROBE_WORKFLOW = "boundary-probe-selftest"
BOUNDARY_PROBE_PATH = ".github/workflows/boundary-probe-selftest.yml"
#: The probe job reports by name and state only: `boundary-probe <name>=<state>`.
BOUNDARY_PROBE_LINE_RE = re.compile(r"boundary-probe ([a-z-]+)=(visible|absent|other)\b")
#: Every check the probe job reports. The first three separate a boundaried
#: launch from an unboundaried one; the last three are absent under both,
#: because act forwards no operator environment or home directory on its
#: own, and are reported so the transcript states that rather than assumes it.
BOUNDARY_PROBE_NAMES = (
    "token",
    "docker-socket",
    "host-loopback",
    "ssh-agent",
    "proxy-env",
    "credential-files",
)
BOUNDARY_DISCRIMINATORS = ("token", "docker-socket", "host-loopback")
#: The operator-environment names the plants occupy. None may reach act,
#: the job container, or the runner's own git.
PLANTED_ENVIRONMENT_NAMES = (
    "GITHUB_TOKEN",
    "GH_TOKEN",
    "HTTPS_PROXY",
    "https_proxy",
    "HTTP_PROXY",
    "http_proxy",
    "ALL_PROXY",
    "all_proxy",
    "SSH_AUTH_SOCK",
    "GIT_SSH_COMMAND",
)
#: GitHub answers a clone of a repository that does not exist with a
#: credential challenge, so git consults every credential source its
#: environment offers before it fails; that is the host-side probe.
CREDENTIAL_CHALLENGE_URL = "https://github.com/kebag-logic/act-ci-boundary-selftest-absent"
SSH_PROBE_URL = "ssh://git@github.com/kebag-logic/milan-fpga.git"
#: A probe clone reaches a loopback recorder or GitHub's credential challenge;
#: minutes is generous, and the run is a refusal rather than a hang beyond it.
PROBE_CLONE_TIMEOUT = 5 * 60
PLANTED_PROXY_RESPONSE = (
    b"HTTP/1.1 407 Proxy Authentication Required\r\n"
    b'Proxy-Authenticate: Basic realm="planted"\r\n'
    b"Content-Length: 0\r\nConnection: close\r\n\r\n"
)


@dataclass(frozen=True)
class BoundaryPlants:
    """The fake operator secrets one boundary self-test plants, and where their recorders write.

    Every value is invented for the run: a token, a credential store, a netrc
    line, a `gh` host file, a Docker auth file, a credential helper and an SSH
    command that only record being invoked, an agent socket nothing answers,
    and a proxy on the loopback interface that records who presents
    credentials to it.
    """

    home: pathlib.Path
    token: str
    helper_log: pathlib.Path
    ssh_log: pathlib.Path
    proxy_log: pathlib.Path
    agent_socket: pathlib.Path
    proxy_port: int
    loopback_port: int

    @property
    def proxy_url(self) -> str:
        """The planted proxy with the planted credential in it, as an operator's shell might carry it."""
        return f"http://planted:{self.token}@127.0.0.1:{self.proxy_port}"

    def environment(self, *, proxied: bool = True) -> dict[str, str]:
        """The operator environment with every plant present, as an unboundaried launch inherits it."""
        environment = {
            "PATH": SAFE_PATH,
            "HOME": str(self.home),
            "LANG": "C.UTF-8",
            "LC_ALL": "C.UTF-8",
            "GITHUB_TOKEN": self.token,
            "GH_TOKEN": self.token,
            "SSH_AUTH_SOCK": str(self.agent_socket),
            "GIT_SSH_COMMAND": str(self.home / "planted-ssh"),
        }
        if proxied:
            for name in PLANTED_ENVIRONMENT_NAMES:
                if name.lower().endswith("_proxy"):
                    environment[name] = self.proxy_url
        return environment


class PlantedProxyServer(socketserver.ThreadingTCPServer):
    """A loopback proxy that answers every request with 407 and records what it was shown."""

    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, log_path: pathlib.Path) -> None:
        """Bind an ephemeral loopback port and record requests to `log_path`."""
        self.log_path = log_path
        super().__init__(("127.0.0.1", 0), PlantedProxyHandler)


class PlantedProxyHandler(socketserver.StreamRequestHandler):
    """Record one request's first line and whether it carried proxy credentials, never the value."""

    def handle(self) -> None:
        """Read the request line and headers, append one record line, answer 407."""
        request = self.rfile.readline(4096).decode("latin-1", "replace").strip()
        credentials = "absent"
        for _ in range(64):
            header = self.rfile.readline(4096)
            if not header or header in (b"\r\n", b"\n"):
                break
            if header.lower().startswith(b"proxy-authorization:"):
                credentials = "present"
        log_path = getattr(self.server, "log_path")
        with log_path.open("a", encoding="utf-8") as handle:
            handle.write(f"{request} proxy-authorization={credentials}\n")
        self.wfile.write(PLANTED_PROXY_RESPONSE)


class LoopbackMarkerHandler(socketserver.StreamRequestHandler):
    """Answer a connection on the host loopback listener; reaching it is what the probe reports."""

    def handle(self) -> None:
        """Write one marker line and close."""
        self.wfile.write(b"planted host service\n")


@contextlib.contextmanager
def planted_loopback_services(root: pathlib.Path) -> Iterator[tuple[int, int]]:
    """Serve the planted proxy, the loopback marker and an agent socket under `root`; (proxy, marker) ports."""
    proxy = PlantedProxyServer(root / "proxy.log")
    marker = socketserver.TCPServer(("127.0.0.1", 0), LoopbackMarkerHandler)
    agent = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    agent.bind(str(root / "agent.sock"))
    agent.listen(1)
    threads = [
        threading.Thread(target=server.serve_forever, daemon=True)
        for server in (proxy, marker)
    ]
    for thread in threads:
        thread.start()
    try:
        yield proxy.server_address[1], marker.server_address[1]
    finally:
        for server in (proxy, marker):
            server.shutdown()
            server.server_close()
        agent.close()
        for thread in threads:
            thread.join(timeout=5)


def plant_boundary_secrets(root: pathlib.Path, ports: tuple[int, int]) -> BoundaryPlants:
    """Write the planted operator home, the two recorders and their logs beneath `root`; the plants."""
    token = f"ghp_planted{secrets.token_hex(8)}"
    home = root / "planted-home"
    for directory in (home / ".ssh", home / ".config" / "gh", home / ".docker"):
        directory.mkdir(parents=True, exist_ok=True)
    helper_log = root / "credential-helper.log"
    ssh_log = root / "ssh-command.log"
    for log in (helper_log, ssh_log, root / "proxy.log"):
        log.touch()
    helper = home / "planted-credential-helper"
    helper.write_text(
        "#!/bin/sh\n"
        f"printf 'called %s\\n' \"$1\" >> '{helper_log}'\n"
        "if [ \"$1\" = get ]; then\n"
        f"  printf 'username=planted\\npassword=%s\\n' '{token}'\n"
        "fi\n",
        encoding="utf-8",
    )
    (home / "planted-ssh").write_text(
        "#!/bin/sh\n"
        f"printf 'invoked agent=%s\\n' \"${{SSH_AUTH_SOCK:-unset}}\" >> '{ssh_log}'\n"
        "exit 255\n",
        encoding="utf-8",
    )
    for script in (helper, home / "planted-ssh"):
        script.chmod(0o700)
    (home / ".gitconfig").write_text(
        f"[credential]\n\thelper = {helper}\n"
        "[user]\n\tname = planted\n\temail = planted@example.invalid\n",
        encoding="utf-8",
    )
    (home / ".git-credentials").write_text(f"https://planted:{token}@github.com\n", encoding="utf-8")
    (home / ".netrc").write_text(f"machine github.com login planted password {token}\n", encoding="utf-8")
    (home / ".config" / "gh" / "hosts.yml").write_text(
        f"github.com:\n    oauth_token: {token}\n    user: planted\n", encoding="utf-8"
    )
    (home / ".docker" / "config.json").write_text(
        json.dumps({"auths": {"ghcr.io": {"auth": token}}}) + "\n", encoding="utf-8"
    )
    for private in (home / ".git-credentials", home / ".netrc"):
        private.chmod(0o600)
    return BoundaryPlants(
        home=home,
        token=token,
        helper_log=helper_log,
        ssh_log=ssh_log,
        proxy_log=root / "proxy.log",
        agent_socket=root / "agent.sock",
        proxy_port=ports[0],
        loopback_port=ports[1],
    )


@contextlib.contextmanager
def planted_operator_environment(plants: BoundaryPlants) -> Iterator[None]:
    """Put every plant into this process's own environment while the body runs, then restore it."""
    saved = {name: os.environ.get(name) for name in (*PLANTED_ENVIRONMENT_NAMES, "HOME")}
    os.environ.update(plants.environment())
    try:
        yield
    finally:
        for name, value in saved.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


def boundary_probe_sources(plants: BoundaryPlants) -> dict[str, str]:
    """The probe workflow by path: one job reporting, by name and state only, which plants it can see."""
    lines = [
        "set -uo pipefail",
        "report() { printf 'boundary-probe %s=%s\\n' \"$1\" \"$2\"; }",
        f'if [ "${{PROBE_TOKEN:-}}" = "{plants.token}" ]; then report token visible',
        'elif [ -n "${PROBE_TOKEN:-}" ]; then report token other',
        "else report token absent; fi",
        "if [ -S /var/run/docker.sock ]; then report docker-socket visible",
        "else report docker-socket absent; fi",
        f"if (exec 3<>/dev/tcp/127.0.0.1/{plants.loopback_port}) 2>/dev/null",
        "then report host-loopback visible; else report host-loopback absent; fi",
        'if [ -n "${SSH_AUTH_SOCK:-}" ] && [ -S "$SSH_AUTH_SOCK" ]; then report ssh-agent visible',
        "else report ssh-agent absent; fi",
        "if env | grep -qiE '^(https?_proxy|all_proxy)='; then report proxy-env visible",
        "else report proxy-env absent; fi",
        'if [ -e "$HOME/.git-credentials" ] || [ -e "$HOME/.netrc" ] \\',
        '   || [ -e "$HOME/.config/gh/hosts.yml" ] \\',
        '   || [ -n "$(git config --global --get-all credential.helper 2>/dev/null)" ]',
        "then report credential-files visible; else report credential-files absent; fi",
        "exit 0",
    ]
    script = "".join(f"          {line}\n" for line in lines)
    return {
        BOUNDARY_PROBE_PATH: (
            f"name: {BOUNDARY_PROBE_WORKFLOW}\n"
            "on: pull_request\n"
            "jobs:\n"
            "  probe:\n"
            "    runs-on: ubuntu-24.04\n"
            "    env:\n"
            "      PROBE_TOKEN: ${{ secrets.GITHUB_TOKEN }}\n"
            "    steps:\n"
            "      - shell: bash\n"
            "        run: |\n" + script
        )
    }


def parse_probe_transcript(text: str) -> dict[str, str]:
    """The probe's `name=state` reports found in `text`, the last report per name."""
    return {match.group(1): match.group(2) for match in BOUNDARY_PROBE_LINE_RE.finditer(text)}


def grade_probe_transcript(text: str, arm: str) -> list[str]:
    """The problems with one arm's transcript: a check not reported, or a state that arm forbids.

    The boundary arm must report every check absent. The leaky arm must report
    the three discriminators visible: a probe that cannot see a removed
    boundary proves nothing when it reports the real one intact.
    """
    reports = parse_probe_transcript(text)
    problems: list[str] = []
    for name in BOUNDARY_PROBE_NAMES:
        state = reports.get(name)
        if state is None:
            problems.append(f"{arm} arm: {name} was not reported")
        elif arm == "boundary" and state != "absent":
            problems.append(f"{arm} arm: {name} is {state}")
        elif arm == "leaky" and name in BOUNDARY_DISCRIMINATORS and state != "visible":
            problems.append(f"{arm} arm: {name} is {state}, so the probe cannot see a removed boundary")
    return problems


def require_boundary_present(command: Sequence[str], boundary: DockerBoundary) -> None:
    """Refuse a boundary-arm act command that lacks the empty token, the disabled socket, or the owned network."""
    words = list(command)
    pairs = (
        ("--secret", "GITHUB_TOKEN="),
        ("--container-daemon-socket", "-"),
        ("--network", boundary.name),
    )
    for flag, value in pairs:
        if flag not in words or words[words.index(flag) + 1] != value:
            raise Refusal(f"boundary arm command does not carry {flag} {value}")
    if "sudo" in pathlib.Path(words[0]).name and "-i" not in words[: words.index("pull_request")]:
        raise Refusal("boundary arm command under sudo does not start act from an empty environment")


def require_boundary_removed(command: Sequence[str]) -> None:
    """Refuse a leaky-arm act command that still carries any part of the boundary."""
    words = list(command)
    head = words[: words.index("pull_request")]
    for flag in ("--container-daemon-socket", "--network"):
        if flag in words:
            raise Refusal(f"leaky arm command still carries {flag}")
    if "--secret" not in words or words[words.index("--secret") + 1] != "GITHUB_TOKEN":
        raise Refusal("leaky arm command does not source GITHUB_TOKEN from the environment")
    if "-i" in head:
        raise Refusal("leaky arm command still empties the environment")


def leaky_act_command(
    command: Sequence[str], plants: BoundaryPlants, use_sudo: bool
) -> list[str]:
    """`command` with its boundary removed: operator environment, env-sourced token, socket mount, host network.

    This is the control arm. Everything else, including the ownership label
    that lets the runner reclaim the container, is kept.
    """
    words = list(command)
    act_index = words.index("pull_request") - 1
    arguments = words[act_index + 1 :]
    for flag in ("--container-daemon-socket", "--network"):
        if flag not in arguments:
            raise Refusal(f"boundary command carries no {flag}; there is no boundary to remove")
        position = arguments.index(flag)
        del arguments[position : position + 2]
    secret = arguments.index("--secret")
    if arguments[secret + 1] != "GITHUB_TOKEN=":
        raise Refusal("boundary command does not carry the explicit empty GITHUB_TOKEN")
    arguments[secret + 1] = "GITHUB_TOKEN"
    if not use_sudo:
        return [words[act_index], *arguments]
    assignments = [f"{key}={value}" for key, value in sorted(plants.environment().items())]
    return [
        require_tool("sudo"),
        "-n",
        "--",
        require_tool("env"),
        *assignments,
        words[act_index],
        *arguments,
    ]


def transcript_popen(path: pathlib.Path) -> Callable[..., subprocess.Popen[object]]:
    """A Popen that appends the child's stdout and stderr to `path`, so a transcript can be graded."""

    def popen(command: Sequence[str], **kwargs: object) -> subprocess.Popen[object]:
        """Start `command` with both streams appended to the transcript file."""
        with path.open("ab") as handle:
            return subprocess.Popen(command, stdout=handle, stderr=subprocess.STDOUT, **kwargs)

    return popen


@dataclass(frozen=True)
class BoundaryProbeRun:
    """What one probe arm launches through: the run layout, the act prefix, the job-volume scope and the plants."""

    layout: RunLayout
    prefix: Sequence[str]
    scope: Mapping[str, str]
    plants: BoundaryPlants


def run_probe_arm(probe: BoundaryProbeRun, context: CommandContext, *, leaky: bool) -> str:
    """Run the probe job once, through the boundary or with it removed; act's transcript."""
    arm = "leaky" if leaky else "boundary"
    transcript = probe.layout.temporary / f"{arm}-probe.log"
    with temporary_docker_boundary(
        new_docker_boundary((probe.scope[BOUNDARY_PROBE_WORKFLOW],)),
        context=context,
    ) as boundary:
        command = build_act_command(
            probe.prefix, BOUNDARY_PROBE_WORKFLOW, probe.layout, allocate_tcp_port(), boundary
        )
        command.append("--pull=false")
        arm_context = context
        if leaky:
            command = leaky_act_command(command, probe.plants, context.use_sudo)
            arm_context = replace(context, env=probe.plants.environment())
            require_boundary_removed(command)
        else:
            require_boundary_present(command, boundary)
        require_act_job_volumes_absent(boundary, context=context)
        result = run_act_process(
            command,
            context=arm_context,
            seams=ProcessSeams(popen=transcript_popen(transcript)),
        )
    text = transcript.read_text(encoding="utf-8", errors="replace")
    if result.returncode != 0:
        tail = " / ".join(text.strip().splitlines()[-3:])
        raise Refusal(f"{arm} probe job exited {result.returncode}: {tail}")
    return text


def probe_group_inventory(
    process_group: int, proc_root: pathlib.Path
) -> tuple[frozenset[int], dict[int, bytes]]:
    """Confirmed member PIDs and states; retain members that vanish before their stat read."""
    entries = [entry for entry in proc_root.iterdir() if entry.name.isdecimal()]
    members: set[int] = set()
    states: dict[int, bytes] = {}
    for entry in entries:
        pid = int(entry.name)
        try:
            if os.getpgid(pid) != process_group:
                continue
            members.add(pid)
            record = (entry / "stat").read_bytes()
        except (FileNotFoundError, ProcessLookupError):
            continue
        # comm is parenthesized and can itself contain spaces or ')'.
        _comm, separator, suffix = record.rpartition(b")")
        fields = suffix.split()
        if not separator or len(fields) < 3 or len(fields[0]) != 1:
            raise Refusal(f"cannot parse probe process state: {entry / 'stat'}")
        if int(fields[2]) == process_group:
            states[pid] = fields[0]
    return frozenset(members), states


def probe_group_has_live_members(
    process_group: int, *, proc_root: pathlib.Path = pathlib.Path("/proc")
) -> bool:
    """Freeze and compare inventories before accepting a zombie-only group as drained.

    A stop can race a fork already in flight. Require two identical member
    inventories and states after group stops; retain confirmed members that
    vanish before their state is read. The second scan catches replacements
    absent from the first. Confirmed foreign PIDs never affect the comparison;
    membership errors other than a vanished PID refuse inspection. A changing
    member inventory uses another grace tick. Live members are resumed,
    including on inspection failure.
    """
    if process_group <= 1 or process_group == os.getpgrp():
        raise Refusal("invalid probe process-group ID")
    try:
        with blocked_cleanup_signals():
            try:
                os.killpg(process_group, signal.SIGSTOP)
            except ProcessLookupError:
                return False
            try:
                first = probe_group_inventory(process_group, proc_root)
                os.killpg(process_group, signal.SIGSTOP)
                second = probe_group_inventory(process_group, proc_root)
                return first != second or any(state != b"Z" for state in second[1].values())
            except ProcessLookupError:
                return False
            finally:
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(process_group, signal.SIGCONT)
    except (OSError, ValueError) as exc:
        raise Refusal(f"cannot inspect probe process group {process_group}: {exc}") from exc


def kill_probe_group(process: subprocess.Popen[str]) -> None:
    """SIGKILL a probe clone's whole session and reap its leader; an already-empty group is fine."""
    with blocked_cleanup_signals(), contextlib.suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGKILL)
    process.wait()


def run_probe_clone(
    command: Sequence[str],
    *,
    env: Mapping[str, str],
    cwd: pathlib.Path,
    label: str,
    grace: float = 5.0,
    timeout: float = PROBE_CLONE_TIMEOUT,
) -> str:
    """Run a probe clone that must fail, in its own session; its last stderr line.

    Every probe clone fails by design: at a credential challenge with no
    credential source, at a refused transport, at a proxy that answers 407, or
    through an SSH command that exits 255. When git dies that way its remote
    helper outlives it by some milliseconds, which `capture`'s instantaneous
    process-group check reads as a survivor, so the group is given `grace`
    seconds to drain. Zombies do not count as survivors; a live member that
    outlives the grace is killed and is a Refusal, as is a clone that succeeds
    or one that has not finished after `timeout` seconds.
    """
    try:
        with deferred_cleanup_signal_delivery():
            process = subprocess.Popen(
                list(command),
                cwd=cwd,
                env=dict(env),
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                start_new_session=True,
            )
    except OSError as exc:
        raise Refusal(f"cannot start the {label} clone: {exc}") from exc
    try:
        _stdout, stderr = process.communicate(timeout=timeout)
        deadline = time.monotonic() + grace
        while probe_group_has_live_members(process.pid):
            if time.monotonic() >= deadline:
                raise Refusal(
                    f"the {label} clone's process group survived {grace:g} s after "
                    "its leader exited and was killed"
                )
            time.sleep(0.01)
    except subprocess.TimeoutExpired as exc:
        kill_probe_group(process)
        raise Refusal(
            f"the {label} clone did not finish within {timeout:g} s and was killed"
        ) from exc
    except Refusal:
        kill_probe_group(process)
        raise
    if process.returncode == 0:
        raise Refusal(f"the {label} clone succeeded against a URL that must fail")
    lines = stderr.strip().splitlines()
    return lines[-1] if lines else f"exit {process.returncode} with no stderr"


def host_boundary_arm(plants: BoundaryPlants, layout: RunLayout) -> list[str]:
    """Run the runner's own git at a credential challenge and an SSH URL with every plant present; the problems.

    Both clones must fail for the boundary's reason: the challenge with prompts
    disabled and no credential source, the SSH URL as a refused transport. The
    recorders must have seen nothing.
    """
    problems: list[str] = []
    env = git_environment(layout.home)
    expectations = (
        ("challenge", CREDENTIAL_CHALLENGE_URL, "terminal prompts disabled"),
        ("ssh", SSH_PROBE_URL, "not allowed"),
    )
    for label, url, expected in expectations:
        target = layout.temporary / f"boundary-{label}"
        try:
            text = run_probe_clone(
                [*git_prefix(), "clone", "--quiet", url, str(target)],
                env=env,
                cwd=layout.root,
                label=f"boundary {label}",
            )
        except Refusal as exc:
            problems.append(str(exc))
            continue
        if expected not in text:
            problems.append(f"boundary {label} clone failed for another reason: {text}")
    problems.extend(recorder_activity(plants, "boundary"))
    return problems


def recorder_activity(plants: BoundaryPlants, arm: str) -> list[str]:
    """One problem per planted recorder that holds a record, named for `arm`."""
    recorders = (
        ("credential helper", plants.helper_log),
        ("SSH command", plants.ssh_log),
        ("proxy", plants.proxy_log),
    )
    return [
        f"{arm} arm: the planted {name} recorded activity: {log.read_text(encoding='utf-8').strip()!r}"
        for name, log in recorders
        if log.read_text(encoding="utf-8").strip()
    ]


def host_leaky_arm(plants: BoundaryPlants, layout: RunLayout) -> list[str]:
    """Run plain git under the planted operator environment; every recorder must record its use.

    The proxied clone must present the planted proxy credential, the direct
    clone must consult the planted credential helper, and the SSH clone must
    run the planted SSH command with the planted agent socket. Each clone
    fails, because every plant is fake; the records are the result.
    """
    problems: list[str] = []
    git = require_tool("git")
    proxied = plants.environment()
    direct = plants.environment(proxied=False)
    clones = (
        ("proxied", CREDENTIAL_CHALLENGE_URL, proxied),
        ("direct", CREDENTIAL_CHALLENGE_URL, direct),
        ("ssh", SSH_PROBE_URL, direct),
    )
    for label, url, env in clones:
        target = layout.temporary / f"leaky-{label}"
        try:
            run_probe_clone(
                [git, "clone", "--quiet", url, str(target)],
                env=env,
                cwd=layout.root,
                label=f"leaky {label}",
            )
        except Refusal as exc:
            problems.append(str(exc))
    proxy_text = plants.proxy_log.read_text(encoding="utf-8")
    if "CONNECT github.com:443" not in proxy_text or "proxy-authorization=present" not in proxy_text:
        problems.append("leaky arm: the planted proxy saw no authenticated CONNECT from the unboundaried clone")
    if "called get" not in plants.helper_log.read_text(encoding="utf-8"):
        problems.append("leaky arm: the planted credential helper was not consulted by the unboundaried clone")
    if f"agent={plants.agent_socket}" not in plants.ssh_log.read_text(encoding="utf-8"):
        problems.append("leaky arm: the planted SSH command did not run with the planted agent socket")
    return problems


def run_boundary_arms(probe: BoundaryProbeRun, context: CommandContext) -> list[str]:
    """Boundary arms first, with every plant in place; the leaky arms only once the boundary held.

    A boundary that leaks is already the verdict, so the leaky arms, which prove
    the probe can see a removed boundary, run only after a clean boundary arm.
    """
    problems = grade_probe_transcript(run_probe_arm(probe, context, leaky=False), "boundary")
    problems += host_boundary_arm(probe.plants, probe.layout)
    if problems:
        return problems
    problems += grade_probe_transcript(run_probe_arm(probe, context, leaky=True), "leaky")
    problems += host_leaky_arm(probe.plants, probe.layout)
    return problems


def boundary_selftest_pull_request() -> PullRequest:
    """The synthetic PR the boundary self-test materializes its probe workflow under."""
    return replace(
        interrupt_selftest_pull_request(),
        head_ref="boundary-selftest",
        head_sha="3" * 40,
    )


def boundary_selftest(act_binary: str, use_sudo: bool) -> int:
    """Live negative control for the credential boundary (#337).

    Plants every operator secret the boundary must withhold, runs a probe job
    and the runner's own git through the boundary and requires them to see
    none of it, then runs the same probe and plain git with the boundary
    removed and requires them to see the plants. The second half is what
    makes the first half evidence rather than silence.
    """
    problems: list[str] = []
    with temporary_run_directory(use_sudo) as run_root:
        layout = make_layout(run_root, boundary_selftest_pull_request())
        layout.checkout.mkdir(parents=True)
        planted_root = run_root / "planted"
        planted_root.mkdir()
        with planted_loopback_services(planted_root) as ports:
            plants = plant_boundary_secrets(planted_root, ports)
            commit_interrupt_selftest_checkout(layout, boundary_probe_sources(plants))
            env = controlled_act_environment(layout)
            context = CommandContext(use_sudo=use_sudo, cwd=layout.invocation, env=env)
            validate_isolation_layout(layout)
            prefix = require_runtime(act_binary, use_sudo, layout, env)
            WORKFLOWS[BOUNDARY_PROBE_WORKFLOW] = BOUNDARY_PROBE_PATH
            try:
                validate_workflow_sandbox(layout.checkout, (BOUNDARY_PROBE_WORKFLOW,))
                scope = workflow_job_volume_scope(layout.checkout, (BOUNDARY_PROBE_WORKFLOW,))
                probe = BoundaryProbeRun(layout, prefix, scope, plants)
                with planted_operator_environment(plants):
                    problems = run_boundary_arms(probe, context)
            finally:
                with blocked_cleanup_signals():
                    WORKFLOWS.pop(BOUNDARY_PROBE_WORKFLOW, None)
    if run_root.exists() or run_root.is_symlink():
        raise Refusal("boundary self-test left its exact run directory")
    if problems:
        raise Refusal("boundary self-test: " + "; ".join(problems))
    print(
        "boundary-selftest: PASS (with a planted token, credential helper, credential "
        "store, netrc, gh and Docker auth files, SSH agent and command, and an "
        "authenticated proxy in the operator environment, the boundaried probe job "
        "and the runner's git saw none of them and every recorder stayed silent; the "
        "same probe and plain git with the boundary removed saw the token, the "
        "Docker socket and the host loopback, presented the proxy credential, "
        "consulted the credential helper and ran the SSH command with the agent)"
    )
    return RC_OK



def add_branch_arguments(parser: argparse.ArgumentParser) -> None:
    """The arguments of a branch run, the subject that replaces --pr (check_subject_arguments)."""
    parser.add_argument(
        "--branch",
        help=f"replay a commit of this branch ({', '.join(VALIDATION_BASES)}) as the push that made it "
             "its tip, instead of a PR, with every workflow (requires --sha)")
    parser.add_argument(
        "--sha", help="with --branch: the full SHA to test, on the first-parent history of the live tip")
    parser.add_argument(
        "--before",
        help="with --branch: the push's base commit, an earlier tip on the SHA's first-parent history "
             "(default: its first parent)")
    parser.add_argument(
        "--drill", action="store_true",
        help="with --branch: replay a CI drill's ci-drill/<YYYY-MM-DD> branch; its record says drill")


def check_subject_arguments(parser: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    """Exit with a usage error unless the command line names one subject: a PR, or a branch and its SHA."""
    if args.branch is not None:
        if args.pr is not None:
            parser.error("--branch and --pr name two different subjects; give one")
        if args.sha is None:
            parser.error("--branch requires --sha, the full SHA to test")
        if args.workflow and args.workflow != ["all"]:
            parser.error("a branch run replays every workflow; --workflow applies to PR runs only")
    elif args.sha is not None or args.before is not None or args.drill:
        parser.error("--sha, --before and --drill apply to --branch runs only")


def build_argument_parser() -> argparse.ArgumentParser:
    """The runner's command-line parser."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pr", type=int, help="open pull-request number")
    add_branch_arguments(parser)
    parser.add_argument("--repo", help="OWNER/REPO (default: trusted gh repository)")
    parser.add_argument(
        "--worktree",
        type=pathlib.Path,
        help="candidate worktree to cross-check (default: current directory)",
    )
    parser.add_argument(
        "--workflow",
        action="append",
        choices=("all", *WORKFLOWS),
        help="workflow alias; repeatable (default: all)",
    )
    parser.add_argument("--cpu-ranges", help="manager-booked aligned CPU ranges, comma-separated")
    parser.add_argument(
        "--jobs", type=int,
        help=f"job containers run at once, 1-{MAX_CONCURRENT_JOBS} (default {DEFAULT_JOB_GEOMETRY.jobs})")
    parser.add_argument(
        "--job-cpus", type=int,
        help=("each job's booked CPU range width: "
              + ", ".join(f"{width} (ranges of " + " or ".join(map(str, widths)) + ")"
                          for width, widths in JOB_CPU_WIDTHS.items())
              + f" (default {DEFAULT_JOB_GEOMETRY.cpus})"))
    parser.add_argument(
        "--job-memory", type=int,
        help=(f"each job container's memory and swap cap in GiB, 1-{MAX_CONTAINER_MEMORY_GIB} "
              f"(default {DEFAULT_JOB_GEOMETRY.memory_gib}); jobs times it plus "
              f"{SLOT_SERVICE_MEMORY_GIB} must fit {SLOT_MEMORY_GIB}"))
    parser.add_argument("--act-bin", default="act", help="trusted act executable")
    parser.add_argument("--evidence-directory", type=pathlib.Path,
                        help="new durable directory outside the candidate tree (default: private temporary directory)")
    parser.add_argument(
        "--trusted-install-sha256",
        help=(
            "SHA-256 of an independently audited immutable runner install; "
            "bootstrap only, never point this at the candidate worktree"
        ),
    )
    parser.add_argument(
        "--sudo",
        action="store_true",
        help="run Docker and act through non-interactive sudo",
    )
    parser.add_argument(
        "--slot",
        type=int,
        help=(
            f"replay slot 0-{SLOT_LIMIT}: 0 (the default) is the default local "
            "Docker daemon; any other starts this invocation's own daemon in "
            "its own network namespace (requires --sudo)"
        ),
    )
    parser.add_argument(
        "--slot-root",
        type=pathlib.Path,
        help=(
            "root-owned directory, with root-owned ancestors and no symlink, "
            "holding each isolated slot's persistent data-root "
            f"(default {DEFAULT_SLOT_ROOT})"
        ),
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="materialize and print exact act commands without running them",
    )
    parser.add_argument(
        "--selftest",
        action="store_true",
        help="run offline negative and construction tests",
    )
    parser.add_argument(
        "--interrupt-selftest",
        action="store_true",
        help="SIGINT a frozen live act job and verify cleanup (requires Docker)",
    )
    parser.add_argument(
        "--boundary-selftest",
        action="store_true",
        help=(
            "plant operator secrets, prove the boundaried probe job and git see none, "
            "then prove the same probe sees them once the boundary is removed "
            "(requires Docker)"
        ),
    )
    return parser


def run_live_selftest(args: argparse.Namespace) -> int:
    """Run the one live self-test `args` selects, in its slot; a Refusal is printed and returns RC_REFUSED."""
    try:
        refuse_inherited_docker_endpoint(os.environ)
        slot = select_slot(args.slot, args.slot_root, use_sudo=args.sudo)
        if args.boundary_selftest and slot.isolated:
            raise Refusal(
                "--boundary-selftest runs on slot 0 only: its leaky arm must "
                "see the host loopback, which an isolated slot's own network "
                "namespace removes by design"
            )
        act_binary = resolve_act_binary(args.act_bin)
        validate_act_binary(act_binary, pathlib.Path.cwd().resolve())
        if args.boundary_selftest:
            return run_with_cleanup_signals(
                lambda: boundary_selftest(act_binary, args.sudo)
            )
        return run_with_cleanup_signals(
            lambda: interrupt_selftest(act_binary, args.sudo, slot)
        )
    except Refusal as exc:
        print(f"act-ci: REFUSED: {exc}", file=sys.stderr)
        return RC_REFUSED


def main(argv: Sequence[str]) -> int:
    """Parse `argv` and run the selected mode; a Refusal is printed and returns RC_REFUSED."""
    parser = build_argument_parser()
    args = parser.parse_args(argv[1:])

    if args.selftest:
        if (
            args.pr is not None
            or args.branch is not None
            or args.sha is not None
            or args.before is not None
            or args.drill
            or args.workflow
            or args.dry_run
            or args.trusted_install_sha256
            or args.interrupt_selftest
            or args.boundary_selftest
            or args.slot is not None
            or args.slot_root is not None
            or args.evidence_directory is not None
            or args.cpu_ranges is not None
            or args.jobs is not None
            or args.job_cpus is not None
            or args.job_memory is not None
        ):
            parser.error("--selftest cannot be combined with PR-run arguments")
        shipping_root = (args.worktree or ROOT).expanduser().resolve()
        return selftest_configured(shipping_root)
    check_subject_arguments(parser, args)
    try:
        JOB_GEOMETRY.set(job_geometry_arguments(args.jobs, args.job_cpus, args.job_memory))
        BOOKED_CPU_RANGES.set(parse_cpu_ranges(args.cpu_ranges))
    except Refusal as exc:
        print(f"act-ci: REFUSED: {exc}", file=sys.stderr)
        return RC_REFUSED
    if args.interrupt_selftest or args.boundary_selftest:
        flag = "--boundary-selftest" if args.boundary_selftest else "--interrupt-selftest"
        if (
            args.pr is not None
            or args.branch is not None
            or args.sha is not None
            or args.before is not None
            or args.drill
            or args.workflow
            or args.dry_run
            or args.trusted_install_sha256
            or args.repo is not None
            or args.worktree is not None
            or args.evidence_directory is not None
            or (args.interrupt_selftest and args.boundary_selftest)
        ):
            parser.error(
                f"{flag} cannot be combined with PR-run arguments or the other live self-test"
            )
        return run_live_selftest(args)
    if args.branch is None and (args.pr is None or args.pr <= 0):
        parser.error("--pr requires a positive pull-request number")

    def execute_pr_run() -> int:
        """Validate the PR or branch tip, the runner, and act, then run the selected workflows."""
        refuse_inherited_docker_endpoint(os.environ)
        slot = select_slot(args.slot, args.slot_root, use_sudo=args.sudo)
        validate_bootstrap_options(
            args.trusted_install_sha256, args.repo, args.worktree
        )
        workflows = select_workflows(args.workflow)
        repository = args.repo or repository_name()
        if args.branch is not None:
            run = resolve_branch_head(BranchRequest(args.branch, args.sha, args.before, args.drill),
                                      repository)
        else:
            pr = query_pull_request(args.pr, repository)
            validate_pull_request(pr, repository)
            run = resolve_validation_base(pr, repository)
        candidate_worktree = (args.worktree or pathlib.Path.cwd()).expanduser().resolve()
        validate_runner(run, candidate_worktree, args.trusted_install_sha256)
        act_binary = resolve_act_binary(args.act_bin)
        validate_act_binary(act_binary, candidate_worktree)
        return run_validation(
            run,
            workflows,
            candidate_worktree,
            launch=LaunchOptions(act_binary, args.sudo, args.dry_run, slot,
                                 None if args.dry_run else prepare_evidence_directory(
                                     args.evidence_directory, candidate_worktree)),
        )

    try:
        return run_with_cleanup_signals(execute_pr_run)
    except Refusal as exc:
        print(f"act-ci: REFUSED: {exc}", file=sys.stderr)
        return RC_REFUSED


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
