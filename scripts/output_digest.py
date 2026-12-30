#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Generate the function that folds every output of a Verilated top into the bench's output digest.

Why this exists. A refactoring must leave every output of every bench
identical on every clock edge, not only the values a bench happens to check.
tb/common/proof_hooks.hpp holds the digest, a running hash a bench prints at
the end; this script writes the one function that knows the top's outputs, so
no bench lists them by hand and none can be forgotten when a port is added.

How it works. Verilator declares the ports of the top in the PORTS section of
`obj_dir/V<top>.h`: one macro per scalar or wide port (`VL_OUT8(&name,msb,lsb);`,
`VL_OUT16`, `VL_OUT`, `VL_OUT64`, `VL_OUTW(&name,msb,lsb,words);`, the
`VL_INOUT` and `VL_IN` forms). Every output and inout, in declaration order,
becomes one `digest.fold(model.name)` in `fold_outputs()`, which ends with
`digest.end_sample()`.

The script fails closed. An unpacked-array port is declared as a bare
`VlUnpacked<...> &name;` reference, which gives no direction, so whether it is
an output cannot be known from the header: such a top is refused (pack the
array, or digest a wrapper that does). A top with no output is refused, since
a digest of nothing is equal for every design. A line of the section this
script does not recognise is refused, so no port can be left out unnoticed.

The sampling contract. The bench calls `fold_outputs()` after every `eval()`
that follows a clock edge, rising and falling, of any clock it drives; a bench
with several clocks therefore samples every domain, and an output that only
moves while a clock is low is still seen. The two runs compared are the same bench on
two trees, so they sample at the same points. A bench must exit 0: a digest
printed by a run that then fails is not evidence.

`--compare` reads the digest lines of the two runs' logs and passes only when
both have the same labels, every label has at least one sample, and every
digest is equal.

Usage:

    python3 scripts/output_digest.py --header obj_dir/Vtop.h --output obj_dir/Vtop_outputs.hpp
    python3 scripts/output_digest.py --compare parent.log candidate.log
    python3 scripts/output_digest.py --selftest

Exit 0 = header written, or the digests equal (or self-test passed); 1 = the
digests differ, or the self-test failed; 2 = the header declares no output, an
unpacked-array port or a port line this script does not know, or a log has no
usable digest.
"""

from __future__ import annotations

import argparse
import io
import re
import subprocess
import sys
import tempfile
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from threading import Event
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
TB_COMMON = HERE.parent / "tb" / "common"
sys.path.insert(0, str(HERE))

from proof_selftest import Arms, run_kept  # noqa: E402

#: The PORTS section of a Verilated top's header, up to the next section comment.
PORTS_SECTION = re.compile(r"^\s*// PORTS\n(.*?)^\s*// [A-Z]+\n", re.M | re.S)
#: A scalar or wide port; group 1 is its direction, group 2 its name.
MACRO_PORT = re.compile(r"^\s*VL_(OUT|INOUT|IN)(?:8|16|64|W)?\(&(\w+),[\d,]+\);$")
#: An unpacked-array port, whose direction the header does not give: refused.
UNPACKED_PORT = re.compile(r"^\s*::VlUnpacked<.*>\s*&(\w+);$")
#: The model class a Verilated header declares.
MODEL = re.compile(r"^class\s+(?:alignas\(\w+\)\s+)?(V\w+)\s+(?:VL_NOT_FINAL\s+)?(?:final\s+)?:", re.M)
#: The line OutputDigest::print writes.
DIGEST_LINE = re.compile(r"^output digest (\S+): (0x[0-9a-f]{16}) over (\d+) samples$", re.M)


class Unknown(ValueError):
    """A header or a log this script cannot read with certainty."""


def ports(header: str) -> list[tuple[str, str]]:
    """Every port of the PORTS section as (direction, name); refuses an unpacked-array port."""
    section = PORTS_SECTION.search(header)
    if not section:
        raise Unknown("no PORTS section in the header")
    found = []
    for line in section.group(1).splitlines():
        if not line.strip() or line.strip().startswith("//"):
            continue
        macro, unpacked = MACRO_PORT.match(line), UNPACKED_PORT.match(line)
        if unpacked:
            raise Unknown(f"unsupported: unpacked-array port {unpacked.group(1)}; the header gives no direction")
        if not macro:
            raise Unknown(f"port declaration not understood: {line.strip()}")
        found.append(macro.groups())
    return found


def outputs(header: str) -> list[str]:
    """The ports to fold: outputs and inouts, in declaration order."""
    return [name for direction, name in ports(header) if direction != "IN"]


def model_class(header: str, fallback: str) -> str:
    """The class name of the Verilated model, `V<top>`."""
    found = MODEL.search(header)
    return found.group(1) if found else fallback


def render(model: str, header_name: str, folded: list[str], hooks: str = "proof_hooks.hpp") -> str:
    """The text of the generated header."""
    guard = re.sub(r"\W", "_", f"{model}_OUTPUTS_HPP").upper()
    folds = "".join(f"    digest.fold(model.{port});\n" for port in folded)
    return (f"// Generated by scripts/output_digest.py from {header_name}; do not edit.\n"
            f"// Folds every output of {model[1:]}, in declaration order, into the digest: one sample.\n"
            f"#ifndef {guard}\n#define {guard}\n\n"
            f'#include "{header_name}"\n#include "{hooks}"\n\n'
            f"inline void fold_outputs(milan::tb::OutputDigest& digest, const {model}& model) {{\n"
            f"{folds}    digest.end_sample();\n}}\n\n#endif  // {guard}\n")


def generated(header: Path, output: Path) -> tuple[int, str]:
    """Write `output` from the Verilated `header`: 0, or 2 when the top has no output or a port line is unknown, and
    what to say of it. It prints nothing itself, because the self-test calls it in threads."""
    text = header.read_text()
    try:
        folded = outputs(text)
    except Unknown as error:
        return 2, f"REFUSED: {header}: {error}"
    if not folded:
        return 2, f"REFUSED: {header} declares no output; a digest of nothing is equal for every design"
    output.write_text(render(model_class(text, header.stem), header.name, folded, hooks_include(output)))
    return 0, f"output_digest: {len(folded)} output(s) of {header.stem[1:]} -> {output}"


def generate(header: Path, output: Path) -> int:
    """The command: write `output` and say so, or say on the error output why not; its exit status."""
    status, message = generated(header, output)
    print(message, file=sys.stderr if status else sys.stdout)
    return status


def hooks_include(output: Path) -> str:
    """How the generated header names proof_hooks.hpp: relative to itself inside the checkout, so a
    bench needs no include flag, and absolute outside it."""
    hooks = (TB_COMMON / "proof_hooks.hpp").resolve()
    here = output.resolve().parent
    if here.is_relative_to(HERE.parent):
        return str(hooks.relative_to(here, walk_up=True))
    return str(hooks)


def digests(log: str) -> dict[str, tuple[str, int]]:
    """Each label's digest and sample count from a bench log; refuses a log with none, or a label twice."""
    found: dict[str, tuple[str, int]] = {}
    for label, value, samples in DIGEST_LINE.findall(log):
        if label in found:
            raise Unknown(f"digest {label} is printed twice")
        found[label] = (value, int(samples))
    if not found:
        raise Unknown("no digest line")
    empty = [label for label, (_, samples) in found.items() if samples == 0]
    if empty:
        raise Unknown(f"digest {', '.join(empty)} has no sample")
    return found


def compare_logs(parent: Path, candidate: Path) -> int:
    """0 when every digest of the two logs is equal, 1 when one differs or is missing, 2 when a log is unusable."""
    try:
        before, after = digests(parent.read_text()), digests(candidate.read_text())
    except Unknown as error:
        print(f"REFUSED: {error}", file=sys.stderr)
        return 2
    differ = [f"{label}: parent {before.get(label)}, candidate {after.get(label)}"
              for label in sorted(set(before) | set(after)) if before.get(label) != after.get(label)]
    for line in differ:
        print(f"DIFFERS {line}")
    print(f"output_digest: {len(before)} digest(s) compared, {len(differ)} different")
    return 1 if differ else 0


def main() -> int:
    """Parse the command line; generate the header or run the self-test."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--header", type=Path, help="the Verilated top's header, obj_dir/V<top>.h")
    parser.add_argument("--output", type=Path, help="the header to write")
    parser.add_argument("--compare", type=Path, nargs=2, metavar=("PARENT_LOG", "CANDIDATE_LOG"),
                        help="compare the digest lines of two bench logs")
    parser.add_argument("--selftest", action="store_true", help="run the planted-defect self-test")
    parser.add_argument("--require-tools", action="store_true", help="with --selftest: a skipped arm fails")
    args = parser.parse_args()
    if args.selftest:
        return selftest(args.require_tools)
    if args.compare:
        return compare_logs(*args.compare)
    if not (args.header and args.output):
        parser.error("--header and --output, or --compare, are required")
    return generate(args.header, args.output)


#: The self-test's top: a counter, an event output, a wide output, a packed array, and an output that
#: only moves while the clock is low.
DESIGN = """module dig_top (input logic clk, input logic rst_n, output logic [3:0] count_o,
                output logic event_o, output logic [69:0] wide_o, output logic [2:0][7:0] lane_o,
                output logic low_o);
  logic [3:0] count_r;
  always_ff @(posedge clk) begin : count_step
    if (!rst_n) count_r <= 4'd0;
    else        count_r <= count_r + 4'd1;
  end : count_step
  always_ff @(posedge clk) begin : event_step
    if (!rst_n) event_o <= 1'b0;
    else        event_o <= (count_r == 4'd9);
  end : event_step
  assign count_o = count_r;
  assign wide_o = {count_r, 62'd0, count_r};
  assign lane_o[0] = 8'(count_r);
  assign lane_o[1] = 8'h11;
  assign lane_o[2] = (count_r == 4'd5) ? 8'h55 : 8'h00;
  assign low_o = clk ? 1'b0 : (count_r == 4'd7);
endmodule
"""
#: The same behaviour with the counter moved into a child: the digest must not change.
MOVED = DESIGN.replace("""  logic [3:0] count_r;
  always_ff @(posedge clk) begin : count_step
    if (!rst_n) count_r <= 4'd0;
    else        count_r <= count_r + 4'd1;
  end : count_step
""", """  logic [3:0] count_r;
  dig_count u_count (.clk(clk), .rst_n(rst_n), .count_o(count_r));
""") + """module dig_count (input logic clk, input logic rst_n, output logic [3:0] count_o);
  always_ff @(posedge clk) begin : count_step
    if (!rst_n) count_o <= 4'd0;
    else        count_o <= count_o + 4'd1;
  end : count_step
endmodule
"""
#: Planted defects, each visible on one output only.
DEFECTS = (
    ("an event one edge early", DESIGN.replace("(count_r == 4'd9)", "(count_r == 4'd8)")),
    ("a change in the last element of a packed-array output only", DESIGN.replace("8'h55", "8'h56")),
    ("a pulse seen only after a falling edge", DESIGN.replace("(count_r == 4'd7)", "(count_r == 4'd6)")),
    ("a change in the high word of a wide output only", DESIGN.replace("{count_r, 62'd0", "{~count_r, 62'd0")),
)
BENCH = """#include "Vdig_top.h"
#include "Vdig_top_outputs.hpp"
#include "proof_hooks.hpp"
int main() {
    Vdig_top model;
    milan::tb::OutputDigest digest;
    model.rst_n = 0;
    for (int cycle = 0; cycle < 40; ++cycle) {
        model.clk = 0;
        model.eval();
        fold_outputs(digest, model);
        model.clk = 1;
        model.eval();
        fold_outputs(digest, model);
        model.rst_n = cycle >= 2 ? 1 : 0;
    }
    model.final();
    digest.print("dig_top");
    return EXIT_STATUS;
}
"""


def _digest_of(work: Path, design: str, exit_status: int = 0) -> str:
    """Verilate `design`, generate its fold, build and run the bench; its digest line, or why there is none.

    A run that exits non-zero gives no digest, whatever it printed."""
    work.mkdir()
    (work / "dig_top.sv").write_text(design)
    (work / "main.cpp").write_text(BENCH.replace("EXIT_STATUS", str(exit_status)))
    obj = work / "obj"
    build = subprocess.run(["verilator", "--cc", "dig_top.sv", "--top-module", "dig_top", "-Mdir", str(obj)],
                           cwd=work, capture_output=True, text=True, check=False)
    if build.returncode != 0:
        return "verilate failed: " + build.stderr
    status, message = generated(obj / "Vdig_top.h", obj / "Vdig_top_outputs.hpp")
    if status != 0:
        return message
    build = subprocess.run(["verilator", "--cc", "--exe", "--build", "-j", "4", "dig_top.sv", "main.cpp",
                            "--top-module", "dig_top", "-Mdir", str(obj), "-CFLAGS", f"-I{TB_COMMON} -Wall"],
                           cwd=work, capture_output=True, text=True, check=False)
    if build.returncode != 0:
        return "build failed: " + build.stdout + build.stderr
    run = subprocess.run([str(obj / "Vdig_top")], capture_output=True, text=True, check=False)
    return run.stdout.strip() if run.returncode == 0 else f"bench exited {run.returncode}"


HEADER = """class alignas(VL_CACHE_LINE_BYTES) Vt VL_NOT_FINAL : public VerilatedModel {
  public:
    // PORTS
    VL_IN8(&clk,0,0);
    VL_OUT8(&a,0,0);
    VL_OUT16(&b,9,0);
    VL_OUT(&c,31,0);
    VL_OUT64(&d,40,0);
    VL_OUTW(&e,99,0,4);
    VL_INOUT8(&f,0,0);
    VL_IN(&h,31,0);

    // CELLS
"""


def parse_arms(arms: Arms) -> None:
    """The header and log readers, without any tool."""
    arms.check("every output and inout form is found, inputs are not", outputs(HEADER) == list("abcdef"))
    unpacked = HEADER.replace("    VL_IN(&h,31,0);", "    ::VlUnpacked<::CData/*7:0*/, 3> &g;\n    VL_IN(&h,31,0);")
    arms.check("a header with an unpacked-array port is refused", generate_refuses(unpacked))
    try:
        outputs(HEADER.replace("VL_OUT16(&b,9,0);", "VL_OUTX(b);"))
        arms.check("a port line in an unknown form is refused", False, "accepted")
    except Unknown:
        arms.check("a port line in an unknown form is refused", True)
    arms.check("a top without outputs is refused", generate_refuses(HEADER.split("    VL_OUT8")[0] + "    // CELLS\n"))
    line = "output digest t: 0x{} over {} samples\n"
    logs = {"equal": (line.format("1" * 16, 9), line.format("1" * 16, 9), 0),
            "different": (line.format("1" * 16, 9), line.format("2" * 16, 9), 1),
            "a label missing": (line.format("1" * 16, 9) + line.replace(" t:", " u:").format("1" * 16, 9),
                                line.format("1" * 16, 9), 1),
            "no sample": (line.format("1" * 16, 0), line.format("1" * 16, 0), 2),
            "no digest line": ("PASS\n", "PASS\n", 2)}
    with tempfile.TemporaryDirectory(prefix="output_digest_selftest.") as scratch:
        for name, (before, after, expected) in logs.items():
            parent, candidate = Path(scratch) / "parent.log", Path(scratch) / "candidate.log"
            parent.write_text(before)
            candidate.write_text(after)
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                status = compare_logs(parent, candidate)
            arms.check(f"--compare: {name} gives exit {expected}", status == expected, f"exit {status}")


def selftest(require_tools: bool = False) -> int:
    """The readers, then builds: equal for a move, different for each planted defect, none for a failed run."""
    arms = Arms("output_digest", require_tools)
    parse_arms(arms)
    output_arms(arms)
    if not arms.needs("digest builds", "verilator", "make"):
        return arms.report()
    runs = [("parent", DESIGN, 0), ("moved", MOVED, 0), ("failing", DESIGN, 3)]
    runs += [(name, design, 0) for name, design in DEFECTS]
    with tempfile.TemporaryDirectory(prefix="output_digest_selftest.") as scratch:
        with ThreadPoolExecutor(max_workers=6) as pool:
            refusals = pool.map(lambda case: _verilated_refuses(Path(scratch) / f"refuse{case[0]}", case[1]),
                                enumerate(ARRAY_TOPS))
            lines = list(pool.map(lambda run: _digest_of(Path(scratch) / f"run{run[0]}", run[1], run[2]),
                                  [(index, design, status) for index, (_, design, status) in enumerate(runs)]))
            for source, refused in zip(ARRAY_TOPS, list(refusals)):
                arms.check(f"Verilated `{source.split(';')[0]}` is refused, exit 2", refused)
    parent, moved, failing = lines[:3]
    value = _exact_digest(parent)
    arms.check(f"the digest line is printed over {SAMPLES} samples, both edges", value is not None, parent)
    arms.check("moving the counter into a child leaves the digest unchanged", parent == moved, f"{parent} / {moved}")
    arms.check("a bench that prints its digest and then fails gives no digest", failing == "bench exited 3", failing)
    for (name, _), line in zip(DEFECTS, lines[3:]):
        mutant = _exact_digest(line)
        arms.check(f"{name} changes the digest, over {SAMPLES} samples",
                   value is not None and mutant is not None and mutant != value, f"{parent} / {line}")
    return arms.report()


#: Samples of the self-test bench: 40 cycles, each folded after its falling and its rising edge.
SAMPLES = 80
#: Astra's array-only tops: an input-only array and an output-only array, both refused.
ARRAY_TOPS = ("module inp(input logic [7:0] a[4]); endmodule\n",
              "module outp(output logic [7:0] a[4]); assign a[0] = 8'h1; assign a[1] = 8'h2; assign a[2] = 8'h3; "
              "assign a[3] = 8'h4; endmodule\n")


def _exact_digest(line: str) -> str | None:
    """The digest value of a bench's whole output when it is one digest line over SAMPLES samples, else None."""
    found = DIGEST_LINE.fullmatch(line)
    return found.group(2) if found and found.group(1) == "dig_top" and int(found.group(3)) == SAMPLES else None


def _verilated_refuses(work: Path, source: str) -> bool:
    """Verilate a top and generate its fold: True when the generator refuses with exit 2."""
    work.mkdir()
    top = re.match(r"module (\w+)", source).group(1)
    (work / f"{top}.sv").write_text(source)
    build = subprocess.run(["verilator", "--cc", f"{top}.sv", "--top-module", top, "-Mdir", "obj"],
                           cwd=work, capture_output=True, text=True, check=False)
    if build.returncode != 0:
        return False
    return refuses(work / "obj" / f"V{top}.h", work / "obj" / f"V{top}_outputs.hpp")


def refuses(header: Path, output: Path) -> bool:
    """True when the generator refuses `header` with exit 2. Safe in a thread: it leaves the process's output alone."""
    return generated(header, output)[0] == 2


def refuses_redirected(header: Path, output: Path) -> bool:
    """The planted form of `refuses`: it redirects the output of the whole process, from whatever thread it is in."""
    with redirect_stdout(io.StringIO()):
        return generated(header, output)[0] == 2


def generate_refuses(header_text: str) -> bool:
    """True when `header_text` is refused with exit 2."""
    with tempfile.TemporaryDirectory(prefix="output_digest_selftest.") as scratch:
        header = Path(scratch) / "Vnone.h"
        header.write_text(header_text)
        return refuses(header, Path(scratch) / "out.hpp")


def two_at_once(call: Callable[[Path, Path], bool]) -> None:
    """Run `call` in two threads that overlap in the one bad order: the first is inside the generator when the second
    begins, and the second ends last. A stand-in for the generator holds each of them there."""
    first_inside, second_inside, first_done = Event(), Event(), Event()

    def held(header: Path, _output: Path) -> tuple[int, str]:
        """The generator's stand-in: says that its thread is inside, then waits for the other one's turn."""
        mine, other = (first_inside, second_inside) if header == Path("first") else (second_inside, first_done)
        mine.set()
        if not other.wait(timeout=60):
            raise TimeoutError(f"the {header} thread waits alone")
        return 2, ""

    def second() -> bool:
        """The later thread: it begins only when the first is inside."""
        first_inside.wait(timeout=60)
        return call(Path("second"), Path())

    with patch.dict(globals(), generated=held), ThreadPoolExecutor(max_workers=2) as pool:
        ends = pool.submit(call, Path("first"), Path()), pool.submit(second)
        ends[0].result()
        first_done.set()
        ends[1].result()


def output_arms(arms: Arms) -> None:
    """A self-test that loses the process's output fails; the form in use does not lose it, the planted one does."""
    for name, call, expected in (("a refusal in two threads at once keeps the output", refuses, 0),
                                 ("a redirect in two threads at once loses the output, and is refused",
                                  refuses_redirected, 1)):
        said = io.StringIO()
        with redirect_stdout(said):
            status = run_kept("planted", lambda _tools, job=call: two_at_once(job) or 0, False)
            print("the line after it")
        log = said.getvalue()
        kept = log.endswith("the line after it\n") and ("[FAIL] planted" in log) == bool(expected)
        arms.check(name, status == expected and kept, f"status {status}: {log}")


if __name__ == "__main__":
    sys.exit(main())
