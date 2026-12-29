#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The fast pre-gate: the static checks that rtl-fast's first job runs once the selector has chosen its jobs.

Three kinds of defect are visible in a change's text before anything is built:
a new program that names the firmware's tree and that none of the TSN stack
boundary gate's lists name, which firmware-boundary refuses after both
firmware-boundary-capture legs, and a firmware source that gcov measures but
the coverage ratchet does not record, which firmware-unit's coverage step
refuses after the host suites run, and a wiring of the datapath that a text
gate refuses, which the Yosys sweep runs only after its last top. This script reads the checkout in seconds,
in the `changes` job of .github/ci-templates/rtl-fast.yml. Every rtl-fast gate
job but bdd-conformance (seconds of BDD suites) needs that job, so a refusal
here fails the run before any of them starts. When it refuses nothing, both
later checks run unchanged and remain the verdict.

It fails only on what it decides exactly: the boundary's programs, as the
later check does, the runtime builder's flags, and the two wiring gates. What it can only
estimate, the boundary's modules and the ratchet, it warns about.

THE BOUNDARY'S PROGRAMS (a refusal, exit 1). ctrl_configs.unlisted_programs
is the part of ctrl_configs.held that needs no capture, with the same lists.
Run with the firmware-boundary job's scope (--without verilator), it refuses
exactly the programs that job would refuse for this reason.

THE RUNTIME BUILDER'S FLAGS (a refusal, exit 1). No capture holds the compiles
of ctrl_image_runtime.py: its sources lie outside the checkout. So it runs
here with a compiler that only records its arguments, and each compile must
end with ctrl_build.RV32_CODE_FLAGS, later overrides included (#723). held
judges every other builder's compiles the same way, from the capture.

THE WIRING GATES (a refusal, exit 1). check_tied_inputs.sh and
check_tap_purity.sh read text and need no Yosys, so they run here whole, as
syn/yosys/run.sh runs them. Any status but 0 refuses, a gate that cannot read
its input included. That is stricter than the sweep for check_tap_purity.sh:
run.sh reports its verdict and does not fail on it. The log gets everything
that a refusing gate printed, and the annotation the lines that name the fault.

THE BOUNDARY'S MODULES (warnings, exit 0). ctrl_configs.unlisted_modules names
each Python module with no __main__ block that names the firmware's tree and
that none of the lists name. firmware-boundary refuses it unless it compiled
in the capture, and no text says whether it will.

THE COVERAGE RATCHET (warnings, exit 0). fw_coverage.unrecorded names each
changed firmware C source, or header that defines a function, that the
ratchet does not record, and each recorded one the change deleted. It reads
text, and only gcov establishes what the host suites measure, so nothing
about the change or the ratchet fails the run here: an input this half cannot
read is a warning too. firmware-unit's `fw_coverage.py --check` stays the
verdict, and nothing here writes the ratchet. Each warning is a workflow
annotation.

The self-test proves this code, never the change: the coverage arms read
planted texts and a planted ratchet alone, and the boundary arms judge only
what each plant adds to the checkout's own refusals.

Usage:
    python3 scripts/ci_pregate.py --without verilator --changed-files FILE
    python3 scripts/ci_pregate.py --selftest

Exit 0 = no refusal (warnings may be printed); 1 = a program, a flag or the wiring refused, or a self-test arm failed;
2 = the boundary check could not run (a checkout git cannot list).
"""

from __future__ import annotations

import argparse
import contextlib
import io
import os
import subprocess
import sys
import tempfile
from collections.abc import Callable, Sequence
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "sw/firmware/ctrl/test"), str(ROOT / "sw/firmware/gtest")]

from ctrl_build import RV32_CODE_FLAGS, Refusal  # noqa: E402
from ctrl_capture import Capture, Invocation, Source  # noqa: E402
from ctrl_configs import (  # noqa: E402
    BUILDER_NAMES,
    MODULES,
    NEEDS,
    OUTSIDE,
    PART_OF,
    SUITES,
    Scope,
    held,
    rv32_differs,
    unlisted_modules,
    unlisted_programs,
)
from fw_coverage import RATCHET, read_ratchet, unrecorded  # noqa: E402

#: The annotation titles a reader of the run's summary sees.
BOUNDARY_TITLE = "firmware boundary pre-gate"
COVERAGE_TITLE = "coverage ratchet pre-check"
WIRING_TITLE = "datapath wiring pre-gate"
#: The gates that syn/yosys/run.sh runs behind its last top and that need no Yosys.
#: how the two gates begin a line that names a fault, and their verdict
WIRING_FAULTS = ("[WARNING]", "[VIOLATION]", "[STALE]", "[ERROR]", "TIED-INPUT GATE:", "TAP-PURITY RESULT:")
WIRING_GATES = (ROOT / "scripts/check_tied_inputs.sh", ROOT / "syn/yosys/check_tap_purity.sh")
#: The runtime builder, and the tools it is given: a compiler that records its arguments and writes an object with an
#: RV32I ILP32 header and a dependency file, the readelf that names its ISA, and an archiver.
RUNTIME = ROOT / "sw/firmware/ctrl/test/ctrl_image_runtime.py"
RECORDER = {
    "gcc": """printf '%s\\n' "$@" "" >> "$RECORD/log"
while [ "$1" != -o ]; do shift; done
printf '\\177ELF\\1\\1\\1\\0\\0\\0\\0\\0\\0\\0\\0\\0\\1\\0\\363\\0' > "$2"
head -c 32 /dev/zero >> "$2"
echo "$2: $RECORD/libc/picolibc-minimal.h" > "${2%.o}.d"
""",
    "readelf": """echo '  Tag_RISCV_arch: "rv32i2p1"'\n""",
    "ar": """: > "$2"\n""",
}


def checkout_text(rel: str) -> str | None:
    """A changed file's text in the checkout, or None when the change deleted it."""
    path = ROOT / rel
    return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else None


def annotation(kind: str, title: str, message: str) -> str:
    """One workflow command line (`::error` or `::warning`), its message escaped as the runner requires."""
    escaped = message.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    return f"::{kind} title={title}::{escaped}"


def coverage_warnings(changed_files: Path, ratchet: Path = RATCHET,
                      read: Callable[[str], str | None] = checkout_text) -> list[str]:
    """The coverage half: a warning per changed source fw_coverage.unrecorded names, or one that says why the half
    could not judge. It raises for no change and no ratchet, because the gcov step alone may refuse either."""
    try:
        changed = [line.strip() for line in changed_files.read_text(encoding="utf-8").splitlines() if line.strip()]
        return unrecorded(changed, read_ratchet(ratchet.read_text(encoding="utf-8")), read)
    except (OSError, ValueError) as exc:
        return [f"not checked, {type(exc).__name__}: {exc}; firmware-unit's fw_coverage.py --check is the verdict"]


def runtime_flag_reasons(text: str | None = None) -> list[str]:
    """Why the runtime builder (or a control's text of it) is refused: the shared RV32 flags that its compiles, run
    with RECORDER's tools in place of the SDK, do not end with. Its sources are only named, never read."""
    with tempfile.TemporaryDirectory(prefix="ci-pregate.") as tmp:
        work, script = Path(tmp), RUNTIME
        (work / "libc").mkdir()
        (work / "libc/picolibc-minimal.h").touch()
        for name, body in RECORDER.items():
            (work / f"riscv32-{name}").write_text(f"#!/bin/sh\n{body}", encoding="utf-8")
            (work / f"riscv32-{name}").chmod(0o755)
        if text is not None:
            script = work / RUNTIME.name
            script.write_text(text, encoding="utf-8")
        ran = subprocess.run([sys.executable, "-B", str(script), "--picolibc", tmp, "--compiler-rt", tmp,
                              "--litex-software", tmp, "--output", str(work / "out")], capture_output=True, text=True,
                             env={**os.environ, "RECORD": tmp, "MILAN_RV32_CC": str(work / "riscv32-gcc"),
                                  "PYTHONPATH": str(RUNTIME.parent)}, check=False)
        log = (work / "log").read_text(encoding="utf-8") if (work / "log").is_file() else ""
    if ran.returncode or not log:
        raise Refusal(f"{RUNTIME.name} did not run on the recording compiler: {(ran.stdout + ran.stderr)[-400:]}")
    differs = dict.fromkeys(", ".join(rv32_differs(args.splitlines())) for args in log.split("\n\n") if args)
    return [f"{RUNTIME.relative_to(ROOT)} does not compile with ctrl_build.RV32_CODE_FLAGS: {found}; in brackets, what "
            "its command line has instead" for found in differs if found]


def wiring_reasons(gates: Sequence[Path] = WIRING_GATES, soc: Path | None = None) -> list[str]:
    """What each gate that does not exit 0 says: the lines it marks as a fault and its verdict, or, without such a line,
    its last ones. Its whole output is printed. `soc` is a control's wiring file."""
    env = {**os.environ, "SOC": str(soc)} if soc else {k: v for k, v in os.environ.items() if k != "SOC"}
    reasons = []
    for gate in gates:
        ran = subprocess.run(["bash", str(gate)], capture_output=True, text=True, env=env, check=False)
        if ran.returncode:
            print(f"---- {gate.name} exits {ran.returncode} ----\n{ran.stdout}{ran.stderr}", end="")
            lines = [line.strip() for line in (ran.stdout + ran.stderr).splitlines() if line.strip()]
            said = [line for line in lines if line.startswith(WIRING_FAULTS)] or lines[-6:]
            reasons.append(f"{gate.name} exits {ran.returncode}: {' / '.join(said)}")
    return reasons


#: A builder of one compile, for the controls alone: they plant their flags here and never in the builder judged.
FIXTURE = """import os, subprocess, sys
from ctrl_build import RV32_CODE_FLAGS
subprocess.run([os.environ["MILAN_RV32_CC"], FLAGS, "-c", "a.c", "-o", sys.argv[-1] + ".o"], check=True)
"""


def report(refusals: Sequence[str], modules: Sequence[str], warnings: Sequence[str],
           wiring: Sequence[str] = ()) -> int:
    """Print every check's annotations and the summary; the exit status is the refusals' alone."""
    for warning in warnings:
        print(annotation("warning", COVERAGE_TITLE, warning))
    for module in modules:
        print(annotation("warning", BOUNDARY_TITLE, module))
    for refusal in refusals:
        print(annotation("error", BOUNDARY_TITLE, refusal))
    for refusal in wiring:
        print(annotation("error", WIRING_TITLE, refusal))
    bad = len(refusals) + len(wiring)
    print(f"ci_pregate: {bad} refusal(s), {len(modules)} unlisted module warning(s), "
          f"{len(warnings)} coverage warning(s); {'FAIL' if bad else 'PASS'}")
    return 1 if bad else 0


def boundary_arms() -> list[tuple[str, bool]]:
    """Planted builders: the pre-gate refuses an unlisted program by name, and nothing a list or the scope
    accounts for; held refuses the same program with the same reason. It warns of an unlisted module by name, which
    held refuses when the capture holds no compile of it. Each arm judges only what its plant adds to the checkout's
    own refusals and warnings, so the arms hold on a head the real check refuses."""
    names = BUILDER_NAMES[0]
    module = f"# builds {names}\n"
    program = module + "if __name__ == \"__main__\":\n    pass\n"
    planted = ROOT / "sw/builder/pregate_planted_builder.py"
    without = Scope(frozenset({"verilator"}))
    outside = {ROOT / name: program for name in OUTSIDE}
    part_of = {ROOT / name: program for name in PART_OF}
    names_listed = (*MODULES, *OUTSIDE, *PART_OF, *SUITES)
    listed = unlisted_modules(without, {ROOT / name: module for name in names_listed})

    def added(scope: Scope, plant: dict[Path, str],
              found: Callable[..., list[str]] = unlisted_programs) -> list[str]:
        """The refusals, or the warnings, the plant adds to the checkout's own under this scope."""
        before = found(scope)
        return [reason for reason in found(scope, plant) if reason not in before]

    def held_says(text: str) -> str:
        """What held refuses an empty capture with, given this text as the planted file."""
        try:
            held(Capture((), (), (), ()), without, {planted: text})
        except Refusal as exc:
            return str(exc)
        return ""

    refused = added(without, {planted: program})
    warned = added(without, {planted: module}, unlisted_modules)
    return [
        ("an unlisted program that names the firmware's tree is refused by name",
         len(refused) == 1 and refused[0].startswith("sw/builder/pregate_planted_builder.py ")),
        ("held refuses that program with the same reason", bool(refused) and refused[0] in held_says(program)),
        ("the same file with no __main__ block is no program, left to the capture",
         not added(without, {planted: module})),
        ("that module is warned of by name, and held refuses it when the capture holds no compile of it",
         len(warned) == 1 and warned[0].startswith("sw/builder/pregate_planted_builder.py ")
         and "sw/builder/pregate_planted_builder.py names the firmware's tree, compiled nothing" in held_says(module)),
        ("a program is refused and not warned of", not added(without, {planted: program}, unlisted_modules)),
        ("no module a list names is warned of",
         not [reason for reason in listed if reason.startswith(tuple(f"{name} " for name in names_listed))]),
        ("no program OUTSIDE names is refused", not added(without, outside)),
        ("no program PART_OF names is refused, with its builder left out or held",
         not added(without, part_of) and not added(Scope(), part_of)),
        ("a run that judges only the Verilator builders refuses none",
         not unlisted_programs(Scope(only="verilator"), {planted: program})),
    ]


def flag_arms() -> list[tuple[str, bool]]:
    """A fixture in the runtime builder's place, its shared flags planted away or overridden: each is refused by the
    builder's name and the option's. Then one recorded compile of a firmware source, as held judges it."""

    def refused(flags: str, *options: str) -> bool:
        """Whether a compile with these flags is refused for exactly these options."""
        found = runtime_flag_reasons(FIXTURE.replace("FLAGS, \"-c\"", f"{flags}, \"-c\""))
        named = [option for option in ("@extra.rsp", *RV32_CODE_FLAGS) if f" {option} (" in "".join(found)]
        return (named == list(options) and len(found) == bool(options)
                and all(reason.startswith("sw/firmware/ctrl/test/ctrl_image_runtime.py ") for reason in found))

    def held_refuses(*args: str) -> bool:
        """Whether held names the flags of one RV32 compile of the mailbox driver, by a planted builder."""
        source = Source(str(ROOT / "sw/firmware/ctrl/mbx/mbx.c"), "c", None, "")
        inv = Invocation("riscv32-linux-gcc", args, str(ROOT), (source,), None, "", (), frozenset({"planted.py"}))
        try:
            held(Capture((), (), (inv,), ()), Scope(frozenset({"verilator"})))
        except Refusal as exc:
            return "planted.py compiled sw/firmware/ctrl/mbx/mbx.c for RV32, not with" in str(exc)
        return False

    split = tuple("-march=rv32im" if flag == "-march=rv32i" else flag for flag in RV32_CODE_FLAGS)
    return [
        ("a runtime builder with the shared flags passes, and without them is refused for each by name (#723)",
         refused("*RV32_CODE_FLAGS") and refused("\"-g\"", *RV32_CODE_FLAGS)),
        ("a slice of them that loses the stack protector's is refused",
         refused("*RV32_CODE_FLAGS[:3], *RV32_CODE_FLAGS[4:]", "-fno-stack-protector")),
        ("a later -O2, -fhosted or -fstack-protector-strong is refused",
         refused('*RV32_CODE_FLAGS, "-O2"', "-Os") and refused('*RV32_CODE_FLAGS, "-fhosted"', "-ffreestanding")
         and refused('*RV32_CODE_FLAGS, "-fstack-protector-strong"', "-fno-stack-protector")),
        ("a response file, which could hold any of them, is refused by its argument",
         refused('*RV32_CODE_FLAGS, "@extra.rsp"', "@extra.rsp")),
        ("a private list, in one string, is refused for what it lacks",
         refused('*"-Wall -march=rv32i -mabi=ilp32 -Os".split()', "-ffreestanding", "-fno-stack-protector")),
        ("held refuses a recorded compile of the firmware that lost a flag, and neither the shared nor the split ones",
         held_refuses(*RV32_CODE_FLAGS[:3]) and held_refuses(*RV32_CODE_FLAGS, "-O2")
         and not held_refuses(*RV32_CODE_FLAGS) and not held_refuses(*split)),
    ]


def wiring_arms() -> list[tuple[str, bool]]:
    """The wiring gates' planted arms: every status, both real gates by name, and a wiring file that cannot be read."""
    with tempfile.TemporaryDirectory(prefix="ci-pregate.") as tmp:
        def quiet(gate: Path, soc: Path | None = None) -> list[str]:
            """The reasons of one gate, without its output."""
            with contextlib.redirect_stdout(io.StringIO()):
                return wiring_reasons([gate], soc)

        def says(status: int, text: str = "planted") -> list[str]:
            """The reasons for a gate that prints `text` and ends with `status`."""
            gate = Path(tmp) / "gate.sh"
            gate.write_text(f"cat <<'EOT'\n{text}\nEOT\nexit {status}\n", encoding="utf-8")
            return quiet(gate)

        def planted(old: str, new: str) -> Path:
            """The real wiring file with one text in it changed."""
            soc, text = Path(tmp) / "soc.py", (ROOT / "sw/litex/milan_soc.py").read_text(encoding="utf-8")
            if text.count(old) != 1:
                raise Refusal(f"the planted text {old!r} occurs {text.count(old)} times in milan_soc.py")
            soc.write_text(text.replace(old, new), encoding="utf-8")
            return soc

        with contextlib.redirect_stdout(io.StringIO()) as out:
            status = report([], [], [], says(1))
        (Path(tmp) / "empty.py").touch()
        unread = quiet(WIRING_GATES[0], Path(tmp) / "empty.py")
        tied = quiet(WIRING_GATES[0], planted("i_i_mac_events = mac_events,", "i_i_mac_events = 0,"))
        long = "\n".join(["[WARNING] port=0", *["[tied] other=0"] * 8, "TIED-INPUT GATE: FAIL"])
        swept = (ROOT / "syn/yosys/run.sh").read_text(encoding="utf-8")
        return [
            ("a wiring gate that passes gives no refusal", says(0) == []),
            ("one that refuses, cannot read or finds itself broken gives one, with its words",
             [says(s) for s in (1, 2, 3)] == [[f"gate.sh exits {s}: planted"] for s in (1, 2, 3)]),
            ("a refusal names the fault, wherever the gate printed it",
             says(1, long) == ["gate.sh exits 1: [WARNING] port=0 / TIED-INPUT GATE: FAIL"]),
            ("a port of the datapath that is tied in the real wiring file is refused by its name",
             len(tied) == 1 and "[WARNING] i_i_mac_events=0" in tied[0] and "[tied]" not in tied[0]),
            ("a wiring refusal alone makes the exit status 1, under its own title",
             status == 1 and f"::error title={WIRING_TITLE}::gate.sh" in out.getvalue()),
            ("check_tied_inputs.sh refuses a wiring file without the datapath's ports",
             len(unread) == 1 and unread[0].startswith("check_tied_inputs.sh exits")),
            ("the sweep runs every gate that is judged here",
             all(f'"$R/{gate.relative_to(ROOT)}"' in swept for gate in WIRING_GATES)),
        ]


def coverage_arms() -> list[tuple[str, bool]]:
    """Planted changes against a planted ratchet: headers, sources, deletions and paths the ratchet never measures;
    then the inputs a lawful or a broken change can bring, none of which may fail the step."""
    ctrl = "sw/firmware/ctrl/"
    recorded = {ctrl + "srp/srp_mbx.c", ctrl + "mbx/mbx_wire.h", ctrl + "plat/getters.h"}
    texts = {
        ctrl + "srp/srp_mbx.h": "#define N 4u\nstatic inline bool asking(const struct s *i, unsigned n)\n"
                                "{\n    return i->present[n];\n}\n",
        ctrl + "srp/srp_kept.h": "// keep (a) { b }\n#ifndef K\n#define K(n) { (n) }\n#endif\nstruct k { int a; };\n"
                                 "/* f(void) { } */\nbool srp_init(struct k *m);\n",
        ctrl + "plat/new_port.c": "int f(void) { return 0; }\n",
        ctrl + "plat/getters.h": "#define GETTER(name, shift) \\\n"
                                 "\tstatic inline int name(int w) { return w >> (shift); }\nGETTER(low, 0)\n",
        ctrl + "srp/srp_mbx.c": "int g(void) { return 1; }\n",
        ctrl + "test/fixture.c": "int h(void) { return 2; }\n",
        ctrl + "host/model.h": "static inline int m(void) { return 3; }\n",
        ctrl + "test/srp_mbx.cpp": "int t() { return 4; }\n",
        "sw/litex/outside.c": "int o(void) { return 5; }\n",
    }

    def warned(*changed: str) -> list[str]:
        """The warnings for these changed paths, read from the planted texts."""
        return unrecorded(changed, recorded, texts.get)

    def unjudged(changed: bytes | None, ratchet: bytes) -> bool:
        """Whether planted input files that cannot be judged (None: no list) give one warning that says so."""
        with tempfile.TemporaryDirectory(prefix="ci-pregate.") as tmp:
            paths, rows = Path(tmp) / "changed-files", Path(tmp) / "coverage.ratchet"
            rows.write_bytes(ratchet)
            if changed is not None:
                paths.write_bytes(changed)
            found = coverage_warnings(paths, rows, texts.get)
        return len(found) == 1 and found[0].startswith("not checked, ")

    with contextlib.redirect_stdout(io.StringIO()):
        statuses = report([], ["a module"], ["a warning"]), report(["a refusal"], [], [])
    return [
        ("a header that gains a function the ratchet does not record warns", len(warned(ctrl + "srp/srp_mbx.h")) == 1),
        ("a header changed only in comments, macros and declarations does not", not warned(ctrl + "srp/srp_kept.h")),
        ("a recorded header whose functions all come from a macro does not", not warned(ctrl + "plat/getters.h")),
        ("a new C source the ratchet does not record warns", len(warned(ctrl + "plat/new_port.c")) == 1),
        ("a recorded C source changed does not", not warned(ctrl + "srp/srp_mbx.c")),
        ("a recorded file the change deleted warns, an unrecorded one does not",
         len(warned(ctrl + "mbx/mbx_wire.h")) == 1 and not warned(ctrl + "mbx/gone.h")),
        ("a checkout that holds no recorded file gives one warning for each",
         len(unrecorded(recorded, recorded, {}.get)) == len(recorded)),
        ("tests, host models, C++ and sources outside the measured roots never warn",
         not warned(ctrl + "test/fixture.c", ctrl + "host/model.h", ctrl + "test/srp_mbx.cpp",
                    "sw/litex/outside.c")),
        ("a ratchet row or a changed-file list that cannot be read is a warning",
         unjudged(b"a.c\n", b"a.c  lines 1/1\n") and unjudged(None, b"") and unjudged(b"\xff\n", b"")),
        ("warnings leave the exit status 0, a refused program makes it 1", statuses == (0, 1)),
    ]


def checkout_reads(run: Callable[[], list[tuple[str, bool]]]) -> tuple[list[tuple[str, bool]], list[str]]:
    """The arms `run` returns, and every file of the checkout that running it opened."""
    opened: list[str] = []
    watching = True
    planted = Path(tempfile.gettempdir()).absolute()

    def hook(event: str, args: tuple) -> None:
        """Note an opened path under the checkout, outside the directory the planted files are made in."""
        if watching and event == "open" and isinstance(args[0], (str, Path)):
            path = Path(args[0]).absolute()
            if path.is_relative_to(ROOT) and not (planted.is_relative_to(ROOT) and path.is_relative_to(planted)):
                opened.append(str(path.relative_to(ROOT)))

    sys.addaudithook(hook)
    try:
        return run(), opened
    finally:
        watching = False


def selftest() -> int:
    """Run every planted arm; exit 1 on any that misbehaves."""
    coverage, opened = checkout_reads(coverage_arms)
    arms = [*boundary_arms(), *flag_arms(), *wiring_arms(), *coverage,
            ("the coverage arms open no file of the checkout, so no lawful header or ratchet fails them", not opened)]
    for name, ok in arms:
        print(f"  [{'ok' if ok else 'FAIL'}] {name}")
    bad = sum(1 for _, ok in arms if not ok)
    print(f"ci_pregate selftest: {len(arms) - bad}/{len(arms)} arms: {'PASS' if bad == 0 else 'FAIL'}")
    return 1 if bad else 0


def main(argv: Sequence[str] | None = None) -> int:
    """Refuse unlisted programs and bad wiring, and warn about the coverage ratchet for one changed-file list."""
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--selftest", action="store_true", help="the planted arms")
    mode.add_argument("--changed-files", type=Path, help="the changed paths, one per line (the changes job's list)")
    ap.add_argument("--without", action="append", choices=sorted(NEEDS), default=[],
                    help="leave out the builders that need this, as the firmware-boundary job does")
    args = ap.parse_args(argv)
    if args.selftest:
        return selftest()
    try:
        scope = Scope(frozenset(args.without))
        refusals, modules = [*unlisted_programs(scope), *runtime_flag_reasons()], unlisted_modules(scope)
    except (OSError, Refusal) as exc:
        print(f"UNCHECKED: {exc}")
        return 2
    return report(refusals, modules, coverage_warnings(args.changed_files), wiring_reasons())


if __name__ == "__main__":
    sys.exit(main())
