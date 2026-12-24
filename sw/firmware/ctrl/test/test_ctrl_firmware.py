#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Gate: the control-plane firmware of #665 lanes F0 to F5, built and run on the host.

WHAT IT RUNS. The firmware under sw/firmware/ctrl is portable C11; here it is
compiled for the host exactly as the target compiles it, against the mailbox
model (host/mbx_model.c) behind mbx_hal.h, and graded by these arms. The
ADP, ACMP and MAAP cores and their own tests are the TSN stack's, from the
pinned tsn-c-stack submodule (#697), built into the same arms:

  model    the mailbox suite (tb/verilator/mbx/suite.hpp, the checks the RTL
           passes through both bus adapters) run on the model, so the model
           the other arms rely on answers to the RTL's expectations;
  port     the lwSRP port layer (static pool, debug sink), the mailbox
           driver and the event loop (test_port_loop.cpp);
  adp      the ADP core over fake ports (the stack's tests/test_adp.cpp),
           the adapter's tag race and every response path's service-latency
           bound (test_adp.cpp);
  reentry_debug, reentry_release
           synchronous callbacks from every port to every entry, on the same
           instance and another, asserting or counted and ignored respectively
           (the stack's tests/test_adp_reentry.cpp);
  unit     the firmware's own seams on GoogleMock: the mailbox window
           (mbx_hal.h) and lwSRP's port layer (shlan_port.h) under the app's
           composition, the driver's contract and refusals, the adapter's
           bounds (test_unit_seams.cpp, test_unit_driver.cpp), the MMIO
           platform over a host window (test_mmio.cpp), and the platform's
           memcpy, memmove, memset and memcmp under host names (test_ctrl_mem.cpp);
  walk     the PROCESSOR's own ADP stimulus and expectations, cut out of the
           pinned submodule's tb/adp_engine/sim_main.cpp at build time (its
           entity constants, its model_frame builder and its Table 5.51
           transcription ADV), driving the firmware through the model
           (adp_walk.cpp). The pin and the file's blob are proved first;
  acmp     the ACMP core over fake ports (every Milan v1.2 5.5.3 transition,
           the talker's 5.5.4 answers, the 5.6.4 discovery machine, the saved
           record, the no-callback guard), then its mailbox adapter on the
           model: the timers on the interface's slot, the ADP channel's tap,
           every path's service cost (the H-ACMP and H-DISC hooks), owed frames
           and the response before its notification, the adp channel's
           bound-talker table (the stack's tests/test_acmp.cpp,
           test_acmp_mbx.cpp);
  acmpif2  test_acmp_mbx.cpp again, the firmware and the model compiled
           against the contract elaborated for two AVB interfaces (written by
           gen_mailbox.py into the build), so the adapter's per-interface
           slots, tags, gPTP pair, table and paths run at two interfaces;
  acmpwalk the PROCESSOR's own ACMP expectations, cut out of the pinned
           submodule at build time: its F05.3 matrix model of Milan Table 5.30
           (tb/acmp_listener), its Table 5.54 transcription (tb/adp_engine) and
           its F05.11 constants (tb/acmp_talker), against the firmware's core,
           every difference asserted to be what it is (acmp_walk.cpp);
  acmpnvm  the ACMP core and its binding owner (acmp_nvm.c) on lane F1's store
           over the host flash model at the shipping 1x1 shape: a bind saved
           and fast-connected after a power cycle, an unread slot refusing
           persistence (test_acmp_nvm.cpp);
  entity   for every shipped config, the ENTITY_AVAILABLE the firmware builds
           from adp_entity.py's header, field by field against what the fabric
           is programmed with (boot_policy.fabric_constants), compiled with
           (the builder's ADP shape include) and the processor's
           ADP_ENTITY_CAPS_C;
  maap     Annex B transitions and PDUs, allocation CSR writes and the H-MAAP
           host mailbox hook; maap_if2 repeats the hook at two interfaces;
  maap_debug the no-synchronous-callback assertion in a debug build;
  rv32     the portable set and the MMIO platform cross-compiled freestanding
           for RV32I with the pinned SDK and isolated freestanding headers;
           every undefined symbol a named runtime interface (string, format
           or assertion) or arithmetic helper, with ELF ABI and static-frame
           checks (no heap, no OS);
  lwsrp    lwSRP's own MRP core on the port layer and
           the mailbox (lwsrp_port.cpp). lwSRP is referenced, never vendored:
           the checkout must be the pinned revision (ctrl_arms.LWSRP_REV)
           with its src/ unmodified, or the arm refuses.
  srp      per-interface MSRP/MVRP, static entity shapes, service latency,
           debug reentry guards and processor-derived wire stimuli; the
           Talker declarations as their validity moves them (#895,
           srp_talker.cpp) at 1x1/1if and 8x8/2if; the Listener copies
           against the reference walk over random record sequences (#930,
           srp_listeners.cpp) at 1x1/1if and 8x8/1if, and the SRP cut's
           reclaim and receive filter against the adapter before it
           (#665's ruling of 2026-11-20, item 3) in the same suite; a
           Listener withdrawn 5 to 200 ms after the board's own LeaveAll
           sent as Lv within 240 ms, and none deregistered across
           LeaveAlls when none is withdrawn, against an lwSRP MSRP peer
           (lwSRP #20, srp_own_leaveall.cpp) at 8x8/1if on every input
           and at 1x1/1if; a link that comes up at each phase of a loop
           pass as SRP's first UP (#973, srp_link_pass.cpp) at 1x1/1if
           and 8x8/1if, each run a process of its own;
  srpcmp   srp_wire_compare.py's own self-test: the independent Clause 10.8
           decoder and transmit-opportunity comparator the placement switch
           compares the two placements' SRP frames with (#665, ruling
           6088423771), its five named controls passing and its eighteen
           named planted defects each present and caught;
  aecp     the complete command, notification and saved-state owner, composed
           with ACMP and SRP at one and two interfaces; every generated AEM
           image, mailbox completion ordering, latency and debug guards;
  hot      ctrl_hot.py: the split link script's hot list is the order
           plat/litex_vexii/ctrl_split_hot.txt records with its traces, and the gate's
           self-test refuses each of its named planted defects by its own
           rule (#665). ctrl_srp_image.py applies the gate to every split
           image it links, its link map naming each entry's section.
           image, mailbox completion ordering, latency and debug guards.
  plat, platboot, platrv32, plattrace
           the split platform (plat_arms.py): its CSR window, console and MMIO
           on host buses; its boot and composition at one and two interfaces
           on the models; the whole platform cross-compiled for RV32I; and its
           CSR initialisation against milan_baremetal.c's, every shipped
           config, with planted controls.
  platsinks
           each AAF Stream Input above 0 holds its current format in its
           receive-monitor context on the CSR window, at 8x8/1if and the
           shipping 1x1/1if (plat_arms.arm_platsinks, test_plat_sinks.cpp;
           #946); beside them, a waiting SET_STREAM_FORMAT refused once
           applied onto an input with no context bound, or an output started,
           meanwhile (#950), and GET_TX_STATE's REGISTERING_FAILED at every
           output (#954).

Every arm but rv32, srpcmp, hot and entity's header generation is a GoogleTest
binary (sw/firmware/gtest/README.md), graded by the tally it prints.

--self-test then plants each defect of ctrl_mutants.py into a COPY of the
firmware tree and requires the named GoogleTest test of the named arm to
fail on the check's own words; srp_mutants.py does the same for SRP.
The pin must refuse an edited and a moved clone. --slice K/N plants a contiguous
slice of the complete control table; --mutation-shard INDEX COUNT uses interleaved
partitions instead. Each mode covers the entire table across its partitions.

--coverage DIR builds the firmware with gcov's instrumentation into DIR and
runs every arm that executes it (sw/firmware/gtest/fw_coverage.py reads DIR).

--build-only builds and links every arm's binaries (with --coverage, the
coverage builds) and runs none; it plants nothing and ends BUILT, never PASS.
The TSN stack boundary gate's builds are such runs (ctrl_configs.BUILDERS):
the boundary needs the compiles, not the tests (#697).

--campaign-shard INDEX COUNT further divides the control, AECP or SRP phase of --shard.
Each live table is dealt in order, with each defect in exactly one leg; every
leg runs its phase's controls (#1008).

--shard INDEX/4 schedules the complete gate across four jobs: normal suites,
control mutants, AECP mutants, and SRP mutants with the pin controls.
It requires --self-test and cannot narrow coverage or another partition.
Every sharded run proves exhaustive, disjoint dispatch against the live default.

Usage:
    python3 sw/firmware/ctrl/test/test_ctrl_firmware.py
    python3 sw/firmware/ctrl/test/test_ctrl_firmware.py --require-rv32 --self-test
    python3 sw/firmware/ctrl/test/test_ctrl_firmware.py --require-rv32 --self-test --slice 2/4
    python3 sw/firmware/ctrl/test/test_ctrl_firmware.py --lwsrp <lwSRP checkout>
    python3 sw/firmware/ctrl/test/test_ctrl_firmware.py --coverage <dir> [--lwsrp <lwSRP checkout>]
    python3 sw/firmware/ctrl/test/test_ctrl_firmware.py --require-rv32 --build-only

Exit 0 = every arm passed and every planted defect reddened (with
--build-only, every binary built); 1 = a finding;
2 = refused (the processor pin, the tsn-c-stack pin or a modified stack, a
missing compiler, an extraction marker).
"""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import ctrl_arms  # noqa: E402
import ctrl_mutants  # noqa: E402
import srp_arms  # noqa: E402
import srp_mutants  # noqa: E402
import srp_pub_mutants  # noqa: E402
import srp_drain_mutants  # noqa: E402
import srp_lane_mutants  # noqa: E402
import srp_listener_mutants  # noqa: E402
import srp_reclaim_mutants  # noqa: E402
import srp_early_mutants  # noqa: E402
import srp_link_mutants  # noqa: E402
import srp_host_mutants  # noqa: E402
import aecp_arms  # noqa: E402
import aecp_mutants  # noqa: E402
import plat_arms  # noqa: E402
import fw_gtest  # noqa: E402
from ctrl_build import CTRL, Refusal, Tree, stack_pin  # noqa: E402
from ctrl_reuse import cut_reuse  # noqa: E402

PHASES = ("suites", "control", "aecp", "srp")
SHARD_COUNT = len(PHASES)


def shard_part(text: str) -> tuple[int, int]:
    """One zero-based member of the complete four-job schedule."""
    index, _, count = text.partition("/")
    if not (index.isdigit() and count.isdigit() and int(count) == SHARD_COUNT
            and 0 <= int(index) < SHARD_COUNT):
        raise argparse.ArgumentTypeError(f"{text!r} is not INDEX/{SHARD_COUNT} with 0 <= INDEX < {SHARD_COUNT}")
    return int(index), int(count)


def selected_phases(shard: tuple[int, int] | None) -> tuple[str, ...]:
    """Keep the default complete; each hosted member owns one whole phase."""
    return PHASES if shard is None else (PHASES[shard[0]],)


def run_suites(args: argparse.Namespace, tree: Tree) -> list:
    """The normal suites, including compiled service bounds and each live shape."""
    outcomes = [ctrl_arms.arm_service_bounds(tree), ctrl_arms.arm_model(tree), ctrl_arms.arm_port(tree),
                ctrl_arms.arm_portable(tree),
                ctrl_arms.arm_adp(tree),
                ctrl_arms.arm_unit(tree), ctrl_arms.arm_walk(tree), ctrl_arms.arm_acmp(tree),
                ctrl_arms.arm_acmpwalk(tree), ctrl_arms.arm_acmpnvm(tree), ctrl_arms.arm_acmpif2(tree),
                ctrl_arms.arm_entity(tree), ctrl_arms.arm_rv32(tree, args.require_rv32),
                ctrl_arms.arm_maap(tree), ctrl_arms.arm_maap_debug(tree), ctrl_arms.arm_maap_if2(tree),
                ctrl_arms.arm_reentry_debug(tree), ctrl_arms.arm_reentry_release(tree),
                ctrl_arms.arm_srpcmp(), ctrl_arms.arm_hot()]
    if args.lwsrp is not None:
        outcomes.append(ctrl_arms.arm_lwsrp(tree, args.lwsrp.resolve()))
        for i in (1, 2):
            outcomes.append(srp_arms.arm_srp(tree, args.lwsrp.resolve(), i))
            outcomes.append(srp_arms.arm_srp(tree, args.lwsrp.resolve(), i, firmware=srp_arms.Firmware(debug=True)))
            for suite in ("srp_rx_retry.cpp", "srp_app.cpp", "test_acmp_mbx.cpp",
                          "srp_latency.cpp", "srp_walk.cpp"):
                outcomes.append(srp_arms.arm_srp(tree, args.lwsrp.resolve(), i, test=suite))
        outcomes.extend(srp_arms.talker_arms(tree, args.lwsrp.resolve()))
        outcomes.extend(srp_arms.listener_arms(tree, args.lwsrp.resolve()))
        outcomes.extend(srp_arms.own_leaveall_arms(tree, args.lwsrp.resolve()))
        outcomes.extend(srp_arms.link_pass_arms(tree, args.lwsrp.resolve()))
        outcomes.extend(srp_arms.mbx_entity_arms(tree, args.lwsrp.resolve()))
        outcomes.extend(srp_arms.kept_figure_arms(tree, args.lwsrp.resolve()))
        outcomes.extend(srp_arms.all_shapes(tree, args.lwsrp.resolve(), args.require_rv32))
        outcomes.extend(srp_arms.host_shape_arms(tree, args.lwsrp.resolve()))
    outcomes.extend(aecp_arms.all_arms(tree))
    outcomes.extend(plat_arms.all_arms(tree, args.require_rv32))
    outcomes.extend(plat_arms.sink_arms(tree))
    return outcomes


def run_srp_mutants(args: argparse.Namespace, out: Path) -> bool:
    """Keep both interface campaigns and the dependency pin refusals together."""
    if args.lwsrp is None:
        return False
    lwsrp = args.lwsrp.resolve()
    complete_srp_table = srp_mutants.DEFECTS
    # A campaign leg (#1008) plants its interleaved share of each of the three tables; every leg runs the pin
    # controls.
    leg = getattr(args, "campaign_shard", None)
    share = slice(None) if leg is None else slice(leg[0], None, leg[1])
    try:
        # the drain's charge, THE SETTLE and the re-declarations' pass bite at the one-interface shapes alone (#977)
        srp_mutants.DEFECTS = tuple(d for d in complete_srp_table
                                    if not d.name.startswith(srp_drain_mutants.PREFIX))[share]
        failed = srp_mutants.campaign(out / "srp-mutants", lwsrp, args.jobs)
        srp_mutants.DEFECTS = tuple(d for d in complete_srp_table
                                  if d.name.startswith(("four-way-", "binding-", "feedback-", "r10-",
                                                        "p11-", "srp-bound-", "srp-term-",
                                                        "srp-poll-extra", "srp-send-extra", "talker-",
                                                        srp_listener_mutants.PREFIX, srp_reclaim_mutants.PREFIX,
                                                        srp_drain_mutants.PREFIX, srp_link_mutants.PREFIX,
                                                        srp_lane_mutants.PREFIX, *srp_pub_mutants.ROUND5))
                                  and not d.name.startswith(srp_drain_mutants.PREFIX_8X8))[share]
        failed = srp_mutants.campaign(out / "srp-if1-mutants", lwsrp, args.jobs, 1) or failed
        # the Listener copies at 8x8/1if too (#930), the SRP cut (#665's ruling of 2026-11-20, item 3), the
        # Talkers kept for StreamIDs no binding holds (#969), the link level in a loop pass (#973) and #977's
        # drain charge, THE SETTLE, the re-declarations' pass and the sink index
        srp_mutants.DEFECTS = tuple(d for d in complete_srp_table
                                    if d.name.startswith((srp_listener_mutants.PREFIX, srp_reclaim_mutants.PREFIX,
                                                          srp_drain_mutants.PREFIX, srp_early_mutants.PREFIX,
                                                          srp_link_mutants.PREFIX, srp_lane_mutants.PREFIX))
                                    and not d.name.startswith(srp_drain_mutants.PREFIX_1X1))[share]
        failed = srp_mutants.campaign(out / "srp-8x8-if1-mutants", lwsrp, args.jobs, 1,
                                      srp_listener_mutants.ENTITY) or failed
        # THE DRAIN's registration figures at the host shape (1, 1, 2), built as the host platform's program (#983)
        srp_mutants.DEFECTS = srp_host_mutants.defects(srp_mutants.Defect)[share]
        failed = srp_mutants.campaign(out / "srp-host-mutants", lwsrp, args.jobs, 1, srp_host_mutants.ENTITY) or failed
    finally:
        srp_mutants.DEFECTS = complete_srp_table
    return ctrl_mutants.lwsrp_pin_arms(out / "mutants", lwsrp) != 0 or failed


def campaign_leg(args: argparse.Namespace) -> argparse.Namespace:
    """A campaign leg's share (#1008): the control and AECP phases plant it as their interleaved mutation partition,
    and the SRP phase reads `campaign_shard` itself. The dispatch proof derives each leg through this too."""
    if args.campaign_shard is not None:
        args.mutation_shard = args.campaign_shard
    return args


def srp_smallest_table() -> tuple:
    """The smallest of the SRP phase's tables, which bounds its legs: the 8x8 one-interface campaign's or the host
    shape's (#983)."""
    tables = (tuple(d for d in srp_mutants.DEFECTS
                    if d.name.startswith((srp_listener_mutants.PREFIX, srp_reclaim_mutants.PREFIX,
                                          srp_early_mutants.PREFIX, srp_link_mutants.PREFIX))),
              srp_host_mutants.defects(srp_mutants.Defect))
    return min(tables, key=len)


def run_selected(args: argparse.Namespace, tree: Tree, out: Path) -> bool:
    """Dispatch complete phases; a failed normal run still prevents mutations."""
    failed = False
    for phase in selected_phases(args.shard):
        if phase == "suites":
            failed = ctrl_arms.report(run_suites(args, tree))
            if failed:
                return True
        elif args.self_test:
            if phase == "control":
                failed = ctrl_mutants.campaign(out / "mutants", tree.reuse, args.jobs,
                                               args.slice, args.mutation_shard) or failed
            elif phase == "aecp":
                aecp_shard = args.mutation_shard or (args.slice[0] - 1, args.slice[1])
                failed = aecp_mutants.campaign(out / "aecp-mutants", args.jobs, aecp_shard) or failed
            elif phase == "srp":
                failed = run_srp_mutants(args, out) or failed
            else:
                raise Refusal(f"unknown firmware phase {phase!r}")
    return failed


def coverage(out: Path, lwsrp: Path, jobs: int) -> int:
    """Every arm that runs the firmware, built for gcov into `out`; 0 when each passed."""
    tree = Tree(CTRL, out / "build", out / "reuse", fw_gtest.Build(coverage=True, jobs=jobs))
    try:
        print(f"tsn-c-stack at {stack_pin()}")
        cut_reuse(tree.reuse)
        outcomes = [ctrl_arms.arm_port(tree), ctrl_arms.arm_adp(tree), ctrl_arms.arm_unit(tree),
                    ctrl_arms.arm_walk(tree), ctrl_arms.arm_acmp(tree), ctrl_arms.arm_acmpwalk(tree),
                    ctrl_arms.arm_acmpnvm(tree), ctrl_arms.arm_entity(tree), ctrl_arms.arm_maap(tree),
                    ctrl_arms.arm_maap_if2(tree),
                    ctrl_arms.arm_reentry_debug(tree), ctrl_arms.arm_reentry_release(tree)]
        if lwsrp is not None:
            outcomes.append(ctrl_arms.arm_lwsrp(tree, lwsrp.resolve()))
        for i in (1, 2):
            for suite in ("srp_mbx.cpp", "srp_rx_retry.cpp", "srp_app.cpp", "test_acmp_mbx.cpp",
                          "srp_latency.cpp", "srp_walk.cpp"):
                outcomes.append(srp_arms.arm_srp(tree, lwsrp.resolve(), i, test=suite))
        outcomes.extend(srp_arms.talker_arms(tree, lwsrp.resolve()))
        outcomes.extend(srp_arms.listener_arms(tree, lwsrp.resolve()))
        outcomes.extend(aecp_arms.all_arms(tree))
        outcomes.extend(plat_arms.coverage_arms(tree))
        outcomes.extend(plat_arms.sink_arms(tree))
    except Refusal as exc:
        print(f"REFUSED: {exc}")
        return 2
    failed = ctrl_arms.report(outcomes)
    print(f"test_ctrl_firmware coverage run: {verdict(failed)}")
    return 1 if failed else 0


def verdict(failed: bool) -> str:
    """FAIL, PASS, or in a build-only run BUILT: it ran nothing, so it passed nothing."""
    return "FAIL" if failed else "PASS" if fw_gtest.EXECUTION.run else "BUILT"


def part(text: str) -> tuple[int, int]:
    """K/N, 1 <= K <= N: one slice of the planted-defect table."""
    k, _, n = text.partition("/")
    if not (k.isdigit() and n.isdigit() and 1 <= int(k) <= int(n)):
        raise argparse.ArgumentTypeError(f"{text!r} is not K/N with 1 <= K <= N")
    return int(k), int(n)


def main(argv: list[str] | None = None) -> int:
    """Run the arms, then the planted defects when asked."""
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("--require-rv32", action="store_true", help="fail, not skip, when no RV32 compiler is found")
    ap.add_argument("--lwsrp", type=Path, default=CTRL.parents[2] / "third_party/lwSRP",
                    help="an exact pinned lwSRP checkout (default: the submodule)")
    ap.add_argument("--self-test", action="store_true", help="also plant every defect and require it caught")
    ap.add_argument("--shard", type=shard_part, metavar="INDEX/4",
                    help="with --self-test: one of four exhaustive, disjoint phase partitions")
    ap.add_argument("--campaign-shard", nargs=2, type=int, metavar=("INDEX", "COUNT"),
                    help="divide the control, AECP or SRP phase of --shard into exhaustive mutation legs")
    ap.add_argument("--mutation-shard", nargs=2, type=int, metavar=("INDEX", "COUNT"),
                    help="with --self-test: run zero-based INDEX of COUNT mutation partitions")
    ap.add_argument("--build-dir", type=Path, help="keep builds here (default: a temporary directory)")
    ap.add_argument("--coverage", type=Path, help="build for gcov into this directory and run the arms there")
    ap.add_argument("--jobs", type=int, default=4, help="parallel compilation jobs (1–4)")
    ap.add_argument("--build-only", action="store_true",
                    help="build and link every binary and run none (the TSN stack boundary gate's builds)")
    ap.add_argument("--slice", type=part, default=(1, 1), metavar="K/N",
                    help="with --self-test: plant slice K of N of the defect table")
    args = ap.parse_args(argv)
    args.jobs = min(4, max(1, args.jobs))
    if args.build_only and args.self_test:
        ap.error("--build-only runs no test, so it plants no defect: drop --self-test")
    if args.shard is not None and (not args.self_test or args.coverage is not None
                                  or args.mutation_shard is not None or args.slice != (1, 1)):
        ap.error("--shard requires --self-test and excludes --coverage, --mutation-shard and --slice")
    if args.campaign_shard is not None:
        index, count = args.campaign_shard
        if (args.shard is None or args.shard[0] not in (1, 2, 3) or not args.self_test
                or args.mutation_shard is not None or args.slice != (1, 1)
                or args.coverage is not None or args.build_only):
            ap.error("--campaign-shard requires a control, AECP or SRP --shard and --self-test alone")
        size = len({1: ctrl_mutants.MUTANTS, 2: aecp_mutants.DEFECTS, 3: srp_smallest_table()}[args.shard[0]])
        if not 0 <= index < count <= size:
            ap.error("campaign shard requires 0 <= INDEX < COUNT <= campaign size")
    fw_gtest.EXECUTION.run = not args.build_only
    if args.mutation_shard is not None:
        index, count = args.mutation_shard
        if not args.self_test or not 0 <= index < count or count > len(ctrl_mutants.MUTANTS):
            ap.error("mutation shard requires --self-test and 0 <= INDEX < COUNT <= mutant count")
        if args.slice != (1, 1):
            ap.error("choose either --slice or --mutation-shard")
    if args.coverage is not None:
        return coverage(args.coverage.resolve(), args.lwsrp, args.jobs)
    if args.shard is not None:
        from test_ctrl_firmware_shards import campaign_cases, run_cases
        run_cases(sys.modules[__name__])
        if args.campaign_shard is not None:
            campaign_cases(sys.modules[__name__], args.shard, args.campaign_shard[1])
    campaign_leg(args)
    print(f"toolchain: {fw_gtest.toolchain()}")
    with tempfile.TemporaryDirectory(prefix="ctrl-fw-") as tmp:
        out = args.build_dir.resolve() if args.build_dir else Path(tmp)
        try:
            tree = Tree(CTRL, out / "checkout", out / "reuse", fw_gtest.Build(jobs=args.jobs))
            print(f"tsn-c-stack at {stack_pin()}")
            cut_reuse(tree.reuse)
            failed = run_selected(args, tree, out)
        except Refusal as exc:
            print(f"REFUSED: {exc}")
            return 2
    print(f"test_ctrl_firmware: {verdict(failed)}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
