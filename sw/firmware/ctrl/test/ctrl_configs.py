# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""ctrl_configs.py - the firmware's builders, and what a capture of their compiles must hold (#697).

The boundary gate (ctrl_boundary.py) judges the compiles a capture of the
builders' compiler invocations holds (ctrl_capture.py); this module says which
builders those are and refuses a capture that does not hold them whole.

THE BUILDERS. BUILDERS is the known set: every builder of the firmware that
compiles, each with the commands that run it when the gate makes the capture
itself: its builds, not its suites (a suite builder's --build-only builds
every binary and image its suites build, and runs and plants nothing). A
capture judged must hold an invocation of each from a run of its own (a
compile one builder makes under another's run, as the coverage gate runs the
control and store gates, holds only the one whose run it is), unless the run
leaves it out (Scope): it has none of what that builder needs (--without
verilator), or it judges only the builders that need it (--only verilator,
which leaves out the firmware builders, judged by the run that holds
them); each one left out is named on every run. The builders are found by
text as well, as a cross-check that cannot pass on its own: every Python
module and Makefile of the checkout, tracked or new and not ignored, that
names the firmware's tree (sw/firmware/ctrl, or its shared builder
ctrl_build), the gate's own modules excepted, must be one of BUILDERS, be
listed in PART_OF with the builder it runs under (and have compiled in the
capture, unless the run leaves that one out), or, when it is no program (a
Makefile, or a Python module with a __main__ block, is one), have compiled
in the capture; or it must be listed in OUTSIDE with the reason its compiles, if any, are
none of the firmware's, or be listed in SUITES with what it compiles only in
a suite, which a build-only run does not run (a planted-defect campaign
compiles planted copies, and the checkout's tests against them, and the
builds compile every source of the checkout it does). Any other refuses the
gate by name, and so does a compiler a builder runs by a path that is no
wrapper. So a builder dropped from BUILDERS refuses by name even where
another builder still runs it.
A run that judges only the builders that need Verilator leaves that
cross-check to the run that holds the firmware builders, whose capture holds
the builders found by text.

WHAT A CAPTURE MUST HOLD, each refused by name (held): a dependency list of
every source a recorded invocation compiles (ctrl_shim, THE DEPENDENCY PASS),
unless the compile itself failed and so compiled nothing (the RV32 self-test
compiles planted header defects that must fail; each such compile is named
on the run, failed), and the compiler's own expansion of every invocation
that names an input (ctrl_expand, THE EXPANSION), which is one
(ctrl_expand.refusal). A precompiled header an invocation reads first must
be one a compile the capture holds made.

THE FILES READ FIRST: every file the expansion read before its source
(-include, -imacros, in any spelling, and what those include), by kind: the
implementation's (a file the baseline reads, or one in a directory it
searches), an installed tool's (read_first), or the builders' own. A file of
the stack that is not one of its public headers refuses the gate by name, and
so does a file of the checkout outside the stack read first into a compile of
the stack's own sources. A file a builder writes outside the checkout (the
SRP builds' shape header, the two-interface builds' mailbox contract, both
force-included into every unit they compile) is the builder's: it is judged
by what it reads, as every file a compile reads is (ctrl_boundary).
"""

from __future__ import annotations

import os
import re
import subprocess
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from ctrl_build import HERE, ROOT, RV32_CODE_FLAGS, SPLIT_ISA, STACK, STACK_INCLUDE, Refusal
from ctrl_capture import Capture, Expansion, Invocation

#: The boundary gate's own modules: never a builder.
GATE = frozenset(HERE / name for name in ("ctrl_boundary.py", "ctrl_capture.py", "ctrl_configs.py", "ctrl_pin.py",
                                          "ctrl_pin_env.py", "ctrl_pin_store.py", "ctrl_pin_lifecycle.py",
                                          "ctrl_pin_bench.py", "ctrl_plants.py", "ctrl_layer.py", "layer_plants.py",
                                          "ctrl_shim.py", "ctrl_expand.py", "ctrl_runs.py"))
#: The shipped configs: each a shape the image builders take (ctrl_image.py --shape, ctrl_srp_image.py --config).
CONFIGS = ROOT / "configs"
#: What a builder of the firmware names: its tree, or the shared builder the arms, campaigns and fixtures
#: are written on.
BUILDER_NAMES = ("sw/firmware/ctrl", "ctrl_build")
#: What a file an expansion read first is (read_first).
IMPLEMENTATION, TOOL, OWN = "the compiler's own", "an installed tool's", "the builders'"
#: The languages a compiler compiles a source in, each of which the recorder lists the reads of.
COMPILED = ("c", "c++", "assembler")
#: What sets each of ctrl_build.RV32_CODE_FLAGS on a command line, in its order: the last of a kind decides (#723).
RV32_KINDS = tuple(map(re.compile, ("-march=", "-mabi=", "-f(?:no-)?(?:freestanding|hosted)$",
                                    "-f(?:no-)?stack-protector", "-O")))


@dataclass(frozen=True)
class Builder:
    """One builder of the firmware that compiles: its file (a script, or a Makefile), from the checkout's root;
    the commands that make its compiles when the gate makes the capture itself, its builds and not its suites,
    from the root ({python} the interpreter, {work} a directory of the run's own, {verilator} the Verilator); and
    what it needs that a run may have none of ("verilator")."""

    path: str
    runs: tuple[tuple[str, ...], ...]
    needs: str = ""


#: The known set: every builder of the firmware that compiles. The hosted firmware-boundary-capture job runs the
#: first six through the gate's own capture, in two legs (--without verilator --leg, ctrl_runs.LEGS,
#: rtl-fast.yml), and firmware-boundary judges both; the suite builders run by their --build-only: every arm's
#: binaries and RV32 build, every shape's store binaries and RV32 build, and both gates' coverage builds, none
#: run and no defect planted (the RV32 self-test compiles its planted header, ABI and runtime cases and runs no
#: binary); the gate runs the stack's gate and the image builders itself on
#: every run (ctrl_runs.owned); the last four need Verilator, and the hosted firmware-verilator job runs them
#: through the gate's own capture (--only verilator). Each runs every configuration its own list holds: the
#: bench's firmware-build target (compiles only), the differential with its self-test,
#: the wire comparison at every reference it pins
#: (--every), the loopback harness's build at both shapes; the differential and the comparison keep what they
#: build in the run's directory, where a control replays it. Issue #998; REQ-VER-01 and REQ-VER-04.
BUILDERS = (
    Builder("sw/firmware/gtest/fw_rv32_selftest.py",
            (("{python}", "sw/firmware/gtest/fw_rv32_selftest.py", "--require-rv32"),)),
    Builder("sw/firmware/ctrl/test/test_ctrl_firmware.py",
            (("{python}", "sw/firmware/ctrl/test/test_ctrl_firmware.py", "--require-rv32", "--build-only", "--jobs",
              "4"),)),
    Builder("sw/firmware/ctrl_nvm/test/test_ctrl_nvm.py",
            (("{python}", "sw/firmware/ctrl_nvm/test/test_ctrl_nvm.py", "--require-rv32", "--build-only", "--jobs",
              "4"),)),
    Builder("sw/firmware/gtest/fw_coverage.py",
            (("{python}", "sw/firmware/gtest/fw_coverage.py", "--build-only", "--jobs", "4"),)),
    Builder("sw/litex/test_ctrl_memory.py", (("{python}", "sw/litex/test_ctrl_memory.py", "--build-only"),)),
    Builder("tb/verilator/milan_dp/stream_counter_f5.py",
            tuple(("{python}", "tb/verilator/milan_dp/stream_counter_f5.py", "--build-only", "--shape", shape,
                   "--work", "{work}/f5-" + shape) for shape in ("1", "8"))),
    Builder("third_party/tsn-c-stack/scripts/check_boundary.py", ()),
    Builder("sw/firmware/ctrl/test/ctrl_image.py", ()),
    Builder("sw/firmware/ctrl/test/ctrl_srp_image.py", ()),
    Builder("sw/firmware/ctrl/test/ctrl_plat_image.py", ()),
    Builder("sw/firmware/ctrl/test/ctrl_image_selftest.py", ()),
    Builder("tb/verilator/mbx/Makefile",
            (("make", "-C", "tb/verilator/mbx", "firmware-build",
              "VERILATOR={verilator}", "VBUILD_JOBS=4"),), "verilator"),
    Builder("sw/firmware/ctrl/test/maap_differential.py",
            (("{python}", "sw/firmware/ctrl/test/maap_differential.py", "--self-test", "--keep",
              "{work}/maap-differential"),), "verilator"),
    Builder("sw/firmware/ctrl/test/aecp_wire.py",
            (("{python}", "sw/firmware/ctrl/test/aecp_wire.py", "--every", "--output", "{work}/aecp-wire",
              "--verilator", "{verilator}"),), "verilator"),
    # the enabled parent loopback harness (#979): the AECP sources into libaecp.a, linked into its model
    Builder("tb/verilator/input_loopback_dp/run.py",
            tuple(("{python}", "tb/verilator/input_loopback_dp/run.py", "--shape", shape, "--work",
                   "{work}/input-loopback-" + shape, "--build-only") for shape in ("1", "8")), "verilator"),
)
#: What a run may say it has none of: each builder that needs it is left out of the capture, and named.
NEEDS = {"verilator": "Verilator"}
#: The programs found by text that run, in the builds, only under another builder (as its module, or a program
#: it runs): left out where that one is, and otherwise held as any builder found by text is.
PART_OF = {
    "sw/litex/ctrl_memory_probe.py": "sw/litex/test_ctrl_memory.py",
    # the AECP arms, which the control gate builds; its own command, a developer's, builds a selection of them
    "sw/firmware/ctrl/test/aecp_arms.py": "sw/firmware/ctrl/test/test_ctrl_firmware.py",
    # the split platform's arms (#665), which the control gate builds
    "sw/firmware/ctrl/test/plat_arms.py": "sw/firmware/ctrl/test/test_ctrl_firmware.py",
    # the shared builder: its program is the stack's pin check (--stack-pin), which the bench's Makefile runs and
    # which compiles nothing; it compiles as the module of every builder of the firmware
    "sw/firmware/ctrl/test/ctrl_build.py": "tb/verilator/mbx/Makefile",
}
#: The modules found by text that compile in the capture, under a builder that imports them, and that PART_OF does
#: not name. It excuses none of them: held still wants their compiles. It tells the fast pre-gate which modules
#: need no warning (unlisted_modules).
MODULES = frozenset((
    "sw/firmware/ctrl/test/ctrl_arms.py",
    "sw/firmware/ctrl/test/ctrl_service_bounds.py",
    "sw/firmware/ctrl/test/srp_arms.py",
    "sw/firmware/ctrl_nvm/test/nvm_bench.py",
    "sw/firmware/gtest/fw_gtest.py",
))
#: The builders found by text whose compiles, if any, are none of the firmware's, each with the reason.
OUTSIDE = {
    "tb/verilator/mbx/ci_ownership.py": "compares make dry runs and plants recipe defects; compiles nothing",
    "tb/verilator/mbx/held_defects.py": "the held frame's planted defects (#917), which the mailbox campaign "
                                        "(mutants.py) plants; it compiles nothing",
    "tb/verilator/milan_dp/Makefile": "delegates firmware builds to the separately captured F5 program; "
                                     "its own compiler recipes build RTL harnesses",
    "sw/litex/ctrl_memory.py": "reads linked ELF bytes and plans memory banks; it compiles nothing",
    "sw/litex/milan_soc.py": "loads a prelinked control image; its optional BIOS and milan_baremetal builds "
                            "compile no control-stack source",
    "sw/litex/mac_link_status.py": "the MAC link-status word's reset (#972), which milan_soc.py's MilanMAC reads and "
                                  "a harness elaborates; it compiles nothing",
    "docs/diagrams/submodule_boundaries.gen.py": "draws the submodule diagram; it compiles nothing",
    "scripts/ci_events.py": "models the CI workflows; it compiles nothing",
    "scripts/ci_fast_legs_selftest.py": "proves the fast workflow's campaign and census legs (#1008) against the "
                                        "driver's dispatch with every campaign stood in for; it compiles nothing",
    "scripts/ci_scope.py": "selects the CI scope from the paths a change touches; it compiles nothing",
    "scripts/ci_pregate.py": "the fast pre-gate: reads this list and the coverage ratchet against the checkout's "
                             "text; it compiles nothing",
    "sw/firmware/ctrl/adp/adp_entity.py": "writes the ADP shape header; it compiles nothing",
    "sw/firmware/ctrl/test/ctrl_mutant.py": "the campaign tables' record of one defect; it compiles nothing",
    "sw/firmware/ctrl/test/ctrl_hot.py": "compares the split link script's hot list with its recorded order and "
                                         "a link map's sections (#665); it compiles nothing",
    "sw/firmware/ctrl/test/plat_mutants.py": "the split platform's planted defects (#665 S3), which the control "
                                             "campaign plants; it compiles nothing",
    "sw/firmware/ctrl/test/sink_mutants.py": "the receive monitor's formats' planted defects (#946), which the "
                                             "control campaign plants; it compiles nothing",
    "sw/firmware/ctrl/test/ctrl_mem_mutants.py": "the memory primitives' planted defects (#665), which the control "
                                                 "campaign plants; it compiles nothing",
    "sw/firmware/ctrl/test/srp_talker_mutants.py": "SRP's Talker declarations' planted defects (#895), which the "
                                                   "SRP campaign (srp_mutants.py) plants; it compiles nothing",
    "sw/firmware/ctrl/test/srp_listener_mutants.py": "SRP's Listener copies' planted defects (#930), which the "
                                                     "SRP campaign (srp_mutants.py) plants; it compiles nothing",
    "sw/firmware/ctrl/test/srp_reclaim_mutants.py": "the SRP cut's planted defects (#665's ruling of 2026-11-20, "
                                                    "item 3), which the SRP campaign (srp_mutants.py) plants; it "
                                                    "compiles nothing",
    "sw/firmware/ctrl/test/srp_link_mutants.py": "SRP's link level's planted defects (#973), which the SRP campaign "
                                                 "(srp_mutants.py) plants; it compiles nothing",
    "sw/firmware/ctrl/test/srp_snapshot_mutants.py": "the SRP snapshot's and reclaim's planted defects (#665), which "
                                                     "the SRP campaign (srp_mutants.py) plants; it compiles nothing",
    "sw/firmware/ctrl/plat/ctrl_plat_gen.py": "writes the split platform's policy and bus map headers (#665 S3); it "
                                              "compiles nothing",
    "sw/chi/gen_chi.py": "writes the control host interface contract's C header, chi_contract.h (#1095), and checks "
                         "it against the other outputs; it compiles nothing",
    "sw/chi/chi_model.py": "reads the control host interface contract (#1095) and names its C header's path for the "
                           "generator; it compiles nothing",
    "sw/chi/chi_emit.py": "writes the text of the control host interface contract's outputs (#1095), and its "
                          "reference page names a firmware header; it compiles nothing",
    "tb/verilator/chi/Makefile": "the control host interface wrapper's bench (#1096): its model includes the "
                                 "generated contract headers chi_contract.h and mbx_contract.h, constants alone, and "
                                 "compiles none of the firmware's sources",
    "tb/verilator/ctrl_arm_window/run.py": "the control host interface window's simulation on an ARM's bus: its bench "
                                           "takes the constants of chi_contract.h and mbx_contract.h, and it compiles "
                                           "none of the firmware's sources",
    "tb/verilator/ctrl_split_boot/run.py": "the split boot simulation (#665 S3), which no hosted job runs (the "
                                           "CPU budget harness's prerequisites): build.flash_map delegates map images "
                                           "to ctrl_srp_image.py; it delegates every platform compile of the "
                                           "firmware to ctrl_plat_image.py, unchanged or given a planted copy of the "
                                           "firmware's tree outside the checkout, and the runtime to "
                                           "ctrl_image_runtime.py; its own compiles build the boot SoC's "
                                           "Verilator model",
    "tb/verilator/ctrl_reboot/run.py": "the AECP REBOOT simulation (#871), which no hosted job runs (the CPU "
                                       "budget harness's prerequisites): build.flash_map delegates map images to "
                                       "ctrl_srp_image.py; through the split boot simulation's image() it delegates "
                                       "every platform compile of the firmware to ctrl_plat_image.py, unchanged or "
                                       "given a planted copy of the firmware's tree under --build-dir, outside the "
                                       "checkout, and the runtime to ctrl_image_runtime.py; its own compiles build the "
                                       "REBOOT SoC's Verilator model, whose testbench reads the mailbox's register "
                                       "offsets from mbx_contract.h and compiles no firmware or stack source",
    "tb/verilator/ctrl_split_boot/plat_ledger.py": "the ledger gate of the platform's and the size fixture's images "
                                                   "(#665, #1171), which a hosted LiteX worker runs: build.flash_map "
                                                   "delegates map images to ctrl_srp_image.py; it delegates every "
                                                   "platform compile of the firmware to ctrl_plat_image.py and every "
                                                   "fixture compile to ctrl_srp_image.py, unchanged, and the runtime "
                                                   "to ctrl_image_runtime.py; it compiles nothing itself",
    "sw/litex/platform_image.py": "the launch's platform image (#1178), which no hosted job runs (the CPU budget "
                                  "harness's prerequisites): build.flash_map delegates map images to "
                                  "ctrl_srp_image.py; it delegates the platform compile of the firmware to "
                                  "ctrl_plat_image.py, unchanged, and the runtime to ctrl_image_runtime.py; it "
                                  "compiles nothing itself",
    "sw/firmware/ctrl_nvm/test/nvm_mutants.py": "the saved-state store campaign's planted defects, which "
                                                "test_ctrl_nvm.py compiles; it compiles nothing",
    "scripts/nvm_layout3.py": "reads the split placement's record space from the F1 store's nvm_layout3.h (#823); "
                              "it compiles nothing",
    "scripts/nvm_klj3.py": "the split placement's KLJ3 reference codec (#823), whose bytes the F1 store's host "
                           "suite compares; it compiles nothing",
    "scripts/check_nvm_klj3.py": "grades the KLJ3 reference codec against its rules (#823); it compiles nothing",
    "scripts/nvm_format_32x32_tables.py": "the 32x32 format page's tables and the file:line anchors it cites in the "
                                          "F1 store (#823); it compiles nothing",
    "sw/firmware/ctrl_nvm/plat/gen_flash_port.py": "writes the flash port's register and memory map from a split "
                                                   "SoC's csr.csv (#665); its self-test compiles a probe of the "
                                                   "headers it writes with the host compiler, no firmware or stack "
                                                   "source",
    "sw/firmware/ctrl/test/ctrl_reuse.py": "cuts the processor's sources into fragments the arms compile; it "
                                           "compiles nothing",
    "sw/firmware/ctrl/test/srp_reuse.py": "cuts the processor's SRP sources into fragments the SRP arms compile; it "
                                          "compiles nothing",
    "sw/firmware/ctrl/test/ctrl_image_runtime.py": "compiles the bare-metal runtime from picolibc's and "
                                                   "compiler-rt's sources outside the checkout, no firmware or stack "
                                                   "source",
    "sw/firmware/ctrl/test/test_ctrl_firmware_shards.py": "proves the control gate's four-job dispatch (#716) with "
                                                          "every arm and campaign a stand-in; it compiles nothing",
    # the end-station builder and its gates (#983's host profile names the firmware's host program and generators)
    "sw/builder/endstation_builder.py": "derives a config's SoC arguments, descriptors and headers; it names the "
                                        "firmware's host program and generators in its host profile's text, and "
                                        "runs only the gPTP microcode generator; it compiles nothing",
    "sw/builder/test_builder.py": "the end-station builder's gates: they compile milan_baremetal.c and copies of it "
                                  "(the RV32 compiler's or the host's) and gate 41's shape probe, a program written "
                                  "outside the checkout that reads ctrl_loop.h, mbx.h, mbx_contract.h and "
                                  "ctrl_loop_host.h with srp_entity.py's shape header; they run the firmware's "
                                  "generators and compile no firmware or stack source",
    "sw/mailbox/gen_mailbox.py": "writes the mailbox contract; it compiles nothing",
    "sw/mailbox/mailbox_emit.py": "writes the mailbox contract's text; it compiles nothing",
    "sw/mailbox/mailbox_types.py": "writes the mailbox package's struct types; it compiles nothing",
    "sw/mailbox/publication_census.py": "counts the datapath's reads of the mailbox's publication block in the "
                                        "netlists sv2v and Yosys elaborate (#665 F-INT); it compiles no C",
    "sw/mailbox/census_ports.py": "classifies every port of the processor wrapper in the census's netlists, naming "
                                  "the firmware that writes each face (#665 S1); it compiles nothing",
    # the CPU budget harness (#665): no hosted job runs its build, which needs picolibc's and compiler-rt's
    # packages, the patched LiteX tree and Verilator together, so none of it is a known builder
    "tb/verilator/ctrl_service_budget/build.py": "delegates every compile of the firmware: its image to "
                                                 "ctrl_srp_image.py, run unchanged at the shapes, interface counts and "
                                                 "AECP composition the gate runs it at (ctrl_runs.image_runs; the "
                                                 "split layout's reset entry is test_ctrl_memory.py's, and the runtime "
                                                 "archives change only the link), a control's planted copy of the "
                                                 "firmware's tree outside the checkout to the same builder, a variant "
                                                 "arm's image to fixture_variant.py and its runtime to "
                                                 "ctrl_image_runtime.py, and the hybrid-XIP arm's relink of the "
                                                 "image's objects to ctrl_srp_image.link, which compiles the split "
                                                 "layout's reset entry from an unchanged copy and changes only the "
                                                 "linker script; the split SoC's export, for the flash port's map, to "
                                                 "milan_soc.py and gen_flash_port.py, and a planted copy of the "
                                                 "saved-state store's tree to ctrl_srp_image.py; its own compiles "
                                                 "build the test SoC's Verilator model",
    "tb/verilator/ctrl_service_budget/notice_window.py": "writes the stimulus of the notice groups and reads "
                                                         "AECP_QUEUED_MS, AECP_QUEUED_FIRST_MS, AECP_RETRY_MAX_MS "
                                                         "and AECP_NOTICES_MOST from the headers; it compiles nothing",
    "tb/verilator/ctrl_service_budget/talker_notice.py": "writes the talker-notice groups' stimulus (#936), grades "
                                                         "their notices and names the planted defects build.py "
                                                         "builds for its arm; it compiles nothing",
    "tb/verilator/ctrl_service_budget/whole_grade.py": "grades a run's log and reads a pass given whole's stated "
                                                       "costs from ctrl_loop.h; it compiles nothing",
    "tb/verilator/ctrl_service_budget/round_grade.py": "grades a run's log and reads a round's stated costs from "
                                                       "aecp.h and aecp_mbx.h at the shape ctrl_loop.h's table "
                                                       "lists; it compiles nothing",
    "tb/verilator/ctrl_service_budget/rows_tiers.py": "solves the rows by every source under the tiers and reads "
                                                      "CTRL_LOOP_SLICE_US, CTRL_LOOP_JOIN_CS, CTRL_LOOP_TX_BOUND_MS, "
                                                      "CTRL_LOOP_T_EGRESS_MS and CTRL_LOOP_TX_MS "
                                                      "from ctrl_loop.h, AECP_MBX_OWED_SLOTS and AECP_PACE_MS from "
                                                      "aecp_mbx.h, AECP_RETRY_MAX_MS and AECP_OWED_BYTES from "
                                                      "aecp.h, the loop's channel bindings from the firmware's "
                                                      "sources and the "
                                                      "polls' stated costs from poll_grade.py; it compiles nothing",
    "tb/verilator/ctrl_service_budget/paced_rows.py": "THE PACE in the tier model: it reads ctrl_loop.h's "
                                                      "CTRL_LOOP_T_INGRESS_MS and "
                                                      "CTRL_LOOP_T_EGRESS_OTHER_MS, and its controls plant "
                                                      "aecp_mbx.h's AECP_PACE_MS in memory; it compiles nothing",
    "tb/verilator/ctrl_service_budget/join_grade.py": "grades a run's join intervals and reads ctrl_loop.h's "
                                                      "CTRL_LOOP_T_EGRESS_MS; it compiles nothing",
    "tb/verilator/ctrl_service_budget/mrpdu_grade.py": "grades a run's MRP timers' builds and reads ctrl_loop.h's "
                                                       "CTRL_LOOP_TX_BOUND_MS derivation; it compiles nothing",
    "tb/verilator/ctrl_service_budget/selftest_notice.py": "the notice rows' and THE TRANSMIT's self-test; it reads "
                                                           "ctrl_loop.h's CTRL_LOOP_TX_BOUND_MS derivation and "
                                                           "compiles nothing",
    "tb/verilator/ctrl_service_budget/queued_bound.py": "the last queued notice's bound in the tier model: it reads "
                                                        "AECP_QUEUED_MS as ctrl_loop.h's table states it "
                                                        "(CTRL_LOOP_QUEUED_MS), and its controls plant it in "
                                                        "memory; it compiles nothing",
    "tb/verilator/ctrl_service_budget/egress_bound.py": "T_egress at each rate from the hardware's constants "
                                                        "(#1121): it reads ctrl_loop.h's CTRL_LOOP_T_EGRESS_* "
                                                        "figures, aecp.h's AECP_COUNTERS_WAIT_MS (#1252) and "
                                                        "the mailbox's and the engines' headers, "
                                                        "and its controls plant them and the datapath in memory; "
                                                        "it compiles nothing",
    "tb/verilator/ctrl_service_budget/wire_rows.py": "FPGA_DESIGN.md's table of the deadlines on the wire (#1121): it "
                                                     "reads ctrl_loop.h's T_ingress, T_egress and join time, and its "
                                                     "controls plant them in memory; it compiles nothing",
    "sw/mailbox/mailbox_margins.py": "FR_NFR.md's response-margin table (#917, #1121): it reads ctrl_loop.h's "
                                     "CTRL_LOOP_T_EGRESS_OTHER_* figures; it compiles nothing",
    "tb/verilator/ctrl_service_budget/flip_grade.py": "the flip check, the rows rows_tiers.py solves, and its "
                                                      "controls plant ctrl_loop.h's and aecp.h's text in memory; it "
                                                      "compiles nothing",
    "tb/verilator/ctrl_service_budget/poll_grade.py": "grades a run's log and reads AECP_FAN_BYTES from aecp.h; it "
                                                      "compiles nothing",
    "tb/verilator/ctrl_service_budget/slice_grade.py": "grades a run's log and reads CTRL_LOOP_SLICE_US from "
                                                       "ctrl_loop.h; it compiles nothing",
    "tb/verilator/ctrl_service_budget/shape_costs.py": "THE SHAPES: reads ctrl_loop.h's table of shapes, aecp.h's "
                                                       "and aecp_mbx.h's round costs, and the shape header "
                                                       "srp_entity.py and the AEM image's header aecp_entity.py write "
                                                       "for a configuration, in memory, and its controls plant "
                                                       "ctrl_loop.h, aecp.h and aecp_mbx.h in memory; it compiles "
                                                       "nothing",
    "tb/verilator/ctrl_service_budget/load_grade.py": "computes the long-window load from the contract's rates and "
                                                      "reads the timers it cites from ctrl_loop.h, srp_mbx.c, aecp.c "
                                                      "and the TSN stack's headers; it compiles nothing",
    "tb/verilator/ctrl_service_budget/selftest_round.py": "the round gate's self-test; it reads a round's stated costs "
                                                          "from aecp.h, aecp_mbx.h and ctrl_loop.h's table and "
                                                          "compiles nothing",
    "tb/verilator/ctrl_service_budget/save_window.py": "writes the stimulus of a save's windows and names the "
                                                       "store's source whose phases it stages; it compiles nothing",
    "tb/verilator/ctrl_service_budget/model_counts.py": "holds scenario.py's ADP model counts to the counts adp_mbx.h "
                                                        "states, read as text; it compiles nothing",
    "tb/verilator/ctrl_service_budget/scenario.py": "writes the harness's stimulus and reads AECP_REGISTRATIONS from "
                                                    "aecp.h; it compiles nothing",
    "tb/verilator/ctrl_service_budget/selftest.py": "the harness's grader self-test; it reads AECP_REGISTRATIONS from "
                                                    "aecp.h and compiles nothing",
    "tb/verilator/ctrl_service_budget/share.py": "the per-pass share from scenario.py's bounds and ctrl_loop.h's "
                                                 "derivation, which it names; it compiles nothing",
    "tb/verilator/ctrl_service_budget/split_soc.py": "exports the test SoC with LiteX, its software and gateware "
                                                     "compiles off, and reads the image's placeholder mailbox and "
                                                     "record mover addresses from ctrl_build.RV32_FLAGS and "
                                                     "SPLIT_RV32_FLAGS and the flash port's generated map; it "
                                                     "compiles no firmware or stack source",
    "tb/verilator/nvm_split_target/target_cases.py": "the saved-state cases' arms and planted defects on the split "
                                                     "CPU (#665), which the CPU budget harness's build.py builds; it "
                                                     "compiles nothing",
    # the two-placement simulation (#665, make -C tb/verilator/milan_dp twin): its comparison and the decoder it
    # reads both halves' captures with
    "tb/verilator/milan_dp/twin_compare.py": "compares the two-placement simulation's captures (#665), through "
                                             "twin_decode.py; it compiles nothing",
    "tb/verilator/milan_dp/twin_decode.py": "decodes the two-placement simulation's captures (#665), MSRP through "
                                            "srp_wire_compare.py; it compiles nothing",
    "tests/steps/aecp_owed_notice_steps.py": "the owed-notice feature's steps (#894): pins its model's rules to the "
                                             "text of aecp.c, aecp.h and aecp_mbx.h; it compiles nothing",
    # the wire timing of the split placement (#868, tb/verilator/ctrl_wire_timing/run.py): its grader's PHY poll
    "tb/verilator/ctrl_wire_timing/wire_phy.py": "grades the PHY poll of a run's log and reads CTRL_PLAT_PHY_STEP_US "
                                                 "from ctrl_plat_phy.h; it compiles nothing",
    # the split build's SRP transmit path (#867, make -C tb/verilator/milan_dp srptx): its grader
    "tb/verilator/milan_dp/srptx_grade.py": "grades the split half's SRP transmit captures (#867), MSRP through "
                                            "srp_wire_compare.py; it compiles nothing",
    "tb/verilator/milan_dp/srptx_capture.py": "the reader of the SRP transmit captures (#990) that srptx_grade.py "
                                              "and the campaign of planted recordings use; it compiles nothing",
}
#: The builders found by text that compile only in a suite, which a suite builder's build-only run does not run,
#: each with what it compiles there. The builds compile every source of the checkout these compile, against the
#: checkout's own trees.
SUITES = {
    "tb/verilator/mbx/mutants.py": "planted RTL copies and the mailbox harness; firmware sources are built "
                                     "by firmware-build, while the RTL worker owns these simulation checks",
    "sw/firmware/ctrl/test/ctrl_mutants.py": "the control campaign (test_ctrl_firmware.py --self-test): copies of "
                                             "the firmware's tree and the stack's src/ and include/ with a defect "
                                             "planted, and the checkout's tests and the stack's tests against them",
    "sw/firmware/ctrl/test/aecp_mutants.py": "the AECP campaign (test_ctrl_firmware.py --self-test): copies of the "
                                             "firmware's tree with a defect planted, and the checkout's tests "
                                             "against them",
    "sw/firmware/ctrl/test/srp_mutants.py": "the SRP campaign (test_ctrl_firmware.py --self-test): copies of the "
                                            "firmware's tree with a defect planted, and the checkout's tests "
                                            "against them",
    "sw/firmware/gtest/fw_coverage_selftest.py": "the coverage reader's planted cases (fw_coverage.py --selftest): "
                                                 "programs it writes outside the checkout",
    "sw/firmware/ctrl/test/plat_trace.py": "the split platform's CSR trace arm (#665 S3, test_ctrl_firmware.py's "
                                           "plattrace): ctrl_plat_csr.c, or a planted copy of it outside the "
                                           "checkout, and milan_baremetal.c as builder gate 35 compiles it, on the "
                                           "host",
    "tb/verilator/ctrl_service_budget/fixture_variant.py": "the CPU budget harness's labelled variant arms (#665, "
                                                           "run.py --variant): ctrl_srp_image.py's compiles, the size "
                                                           "fixture read from build.py's edited copy outside the "
                                                           "checkout",
    "tb/verilator/ctrl_service_budget/mailbox_at.py": "runs ctrl_srp_image.py unchanged but for its one "
                                                      "CTRL_MBX_BASE flag, in ctrl_build's RV32 flags and its own, "
                                                      "at the product window's address (#1097, run.py --glue "
                                                      "product); it compiles nothing itself",
    "tb/verilator/ctrl_chi_window/run.py": "the window simulation (#1097), which sw/litex/test_ctrl_chi_window.py "
                                           "runs in the elaborate workflow: it reads the generated contract headers "
                                           "chi_contract.h and mbx_contract.h, constants alone, and its own compiles "
                                           "build its probe (probe.S) with the RV32 compiler fw_rv32.py finds and the "
                                           "test SoC's Verilator model; it compiles no firmware or stack source",
    "tb/verilator/milan_dp/twin_fw.py": "the two-placement simulation's split firmware (#665, make -C "
                                        "tb/verilator/milan_dp twin): the platform composition plat_arms.arm_platboot "
                                        "lists, and lwSRP, compiled for the host with CTRL_PLAT_MAAP_PREFERRED defined",
    "tb/verilator/milan_dp/srptx_mutants.py": "the SRP transmit path's planted defects (#867, make -C "
                                              "tb/verilator/milan_dp srptx-mutants): twin_fw.py's composition with "
                                              "one copy of srp_mbx.c or lwSRP's mrp_mad.c planted (--replace), or "
                                              "the split half with milan_datapath.sv planted, in a scratch "
                                              "directory it removes",
}


def run(argv: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    """One tool, its output captured, its messages in English."""
    return subprocess.run(argv, cwd=cwd, capture_output=True, text=True, check=False,
                          env={**os.environ, "LC_ALL": "C"})


def rel(path: Path) -> str:
    """A path of the checkout, named from its root."""
    return path.relative_to(ROOT).as_posix() if path.is_relative_to(ROOT) else str(path)


# ---- the builders ---------------------------------------------------------------------------


@lru_cache(maxsize=None)
def candidates() -> list[Path]:
    """Every Python module and Makefile of the checkout, tracked or new (and not ignored), listed once per run."""
    res = run(["git", "-C", str(ROOT), "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--",
               "*.py", "*Makefile", "*.mk"])
    if res.returncode:
        raise Refusal(f"cannot list the checkout's files: {res.stderr.strip()}")
    return sorted({ROOT / name for name in res.stdout.split("\0") if name and (ROOT / name).is_file()})


def builder(path: Path, text: str) -> bool:
    """Whether a file is one of the firmware's builders: it names the firmware's tree, and it is not one of the
    boundary gate's own modules (its controls' builders are not the checkout's)."""
    return path.resolve() not in GATE and any(n in text for n in BUILDER_NAMES)


@lru_cache(maxsize=None)
def checkout_builders() -> tuple[tuple[Path, str], ...]:
    """Every builder the checkout holds, with its text: read once per run, as the gate writes nothing there."""
    texts = ((path, path.read_text(encoding="utf-8", errors="replace")) for path in candidates())
    return tuple((path, text) for path, text in texts if builder(path, text))


def builder_texts(planted: dict[Path, str] | None = None) -> dict[Path, str]:
    """The text of every builder the checkout holds, with `planted` replacing a file's text, or adding a new
    file, for the self-test."""
    texts = dict(checkout_builders())
    for path, text in (planted or {}).items():
        texts.pop(path, None)
        if builder(path, text):
            texts[path] = text
    return dict(sorted(texts.items()))


def program(path: Path, text: str) -> bool:
    """Whether a builder found by text is a program: a Makefile, or a Python module with a __main__ block."""
    return path.suffix != ".py" or re.search(r"^if __name__ == ['\"]__main__['\"]:", text, re.M) is not None


def makefiles() -> list[Path]:
    """The Makefiles among the builders."""
    return [path for path in builder_texts() if path.suffix != ".py"]


@dataclass(frozen=True)
class Scope:
    """Which known builders a run judges: every one but those needing what it has none of (`without`), or, with
    `only`, those that need it alone (the gate's own runs beside them, which need nothing)."""

    without: frozenset[str] = frozenset()
    only: str = ""

    def left_out(self) -> list[Builder]:
        """The known builders the run leaves out."""
        return [b for b in BUILDERS if (b.needs and b.needs in self.without) or
                (self.only and b.runs and b.needs != self.only)]

    def judges(self, needs: str) -> bool:
        """Whether a control that needs this ("" for nothing) is the run's: its plant needs a builder the run
        holds."""
        return needs == self.only if self.only else needs not in self.without


def found_builders(scope: Scope, planted: dict[Path, str] | None = None,
                   known: tuple[Builder, ...] = BUILDERS) -> list[tuple[str, bool]]:
    """Each builder found by text that `known`, OUTSIDE and SUITES do not name and that does not run under a builder
    the run leaves out (PART_OF), by name, with whether it is a program PART_OF does not list either. Such a program
    is refused whatever a capture holds (unlisted_programs); any other must have compiled in the capture (held). A run
    that judges only the builders that need one thing (`only`) leaves this cross-check to the run that holds the
    firmware builders, so it finds none."""
    if scope.only:
        return []
    out = {b.path for b in scope.left_out()}
    names = {b.path for b in known}
    found = []
    for path, text in builder_texts(planted).items():
        name = rel(path)
        if name in names or name in OUTSIDE or name in SUITES or PART_OF.get(name) in out:
            continue
        found.append((name, program(path, text) and name not in PART_OF))
    return found


def unlisted_program_reason(name: str) -> str:
    """Why the gate refuses a program found by text that none of its lists name."""
    return (f"{name} names the firmware's tree and is a program, and is neither a known builder "
            "(ctrl_configs.BUILDERS) nor listed as one that runs under another (PART_OF), compiles "
            "none of the firmware's (OUTSIDE) or compiles only in a suite (SUITES)")


def unlisted_programs(scope: Scope, planted: dict[Path, str] | None = None,
                      known: tuple[Builder, ...] = BUILDERS) -> list[str]:
    """The reason held refuses each program found by text that none of the lists name. It reads the checkout's
    text alone, so the fast pre-gate (scripts/ci_pregate.py) reports these refusals minutes into a run, before any
    capture exists; held still judges them, with the same scope and lists, after the captures."""
    return [unlisted_program_reason(name) for name, refused in found_builders(scope, planted, known) if refused]


def unlisted_modules(scope: Scope, planted: dict[Path, str] | None = None) -> list[str]:
    """What the fast pre-gate warns of: each module found by text that none of the lists name. held refuses it unless
    it compiled in the capture, which the checkout's text cannot say, so this is no refusal."""
    return [f"{name} names the firmware's tree and no list of ctrl_configs.py names it: firmware-boundary refuses it "
            "unless it compiles in the capture. Name it in OUTSIDE if it compiles nothing of the firmware's, in SUITES "
            "if it compiles only in a suite, or in MODULES if a builder's run compiles through it"
            for name, refused in found_builders(scope, planted)
            if not refused and name not in PART_OF and name not in MODULES]


def rv32_differs(args: Sequence[str], isas: tuple[str, ...] = ("rv32i",)) -> list[str]:
    """Each of RV32_CODE_FLAGS that a compile's final arguments do not end with, by name, and what decides instead;
    and each response file, which could hold any option and which no builder here uses."""
    differs = [f"{arg} (a response file, not read here)" for arg in args if arg.startswith("@")]
    for kind, want in zip(RV32_KINDS, RV32_CODE_FLAGS, strict=True):
        last = next((arg for arg in reversed(args) if kind.match(arg)), "no such option")
        if last not in ([f"-march={isa}" for isa in isas] if want.startswith("-march=") else [want]):
            differs.append(f"{want} ({last})")
    return differs


def rv32_compile_reasons(capture: Capture) -> list[str]:
    """Each RV32 compile of a C source of the checkout, its submodules' included, whose final arguments are not
    RV32_CODE_FLAGS, at RV32I or the split placement's ISA (which of the two, the objects' own check says:
    fw_rv32.object_findings). A builder's probes and planted sources lie outside the checkout and choose their own
    flags. An RV32 compiler is known by its name, as in fw_rv32.CANDIDATES."""
    reasons = []
    for inv in capture.invocations:
        ours = [s.path for s in inv.sources if s.lang == "c" and Path(s.path).is_relative_to(ROOT.resolve())
                and tracked(Path(s.path))]
        if "riscv" in inv.tool and ours and (differs := rv32_differs(inv.args, ("rv32i", SPLIT_ISA))):
            reasons.append(f"{', '.join(sorted(inv.builders)) or 'a builder'} compiled {rel(Path(ours[0]))} for RV32, "
                           f"not with ctrl_build.RV32_CODE_FLAGS: {', '.join(differs)}")
    return reasons


def held(capture: Capture, scope: Scope, planted: dict[Path, str] | None = None,
         trees: tuple[Path, ...] = (ROOT,), own: Capture | None = None, known: tuple[Builder, ...] = BUILDERS) -> None:
    """Refuse, by name, a known builder (`known`: BUILDERS, but for a control) the capture holds no invocation of
    from a run of its own, a builder found by text that is a program and none of `known`, PART_OF, OUTSIDE or
    SUITES, one that is no program and compiled nothing in it and is none of those, an RV32 compile of the
    checkout's C without the shared flags (rv32_compile_reasons), a compiler a builder ran by a path that is no
    wrapper, a compiled source the recorder holds no dependency list of, and an invocation whose
    expansion is none or reads a file first that the stack's side does not admit (expanded; `trees` are the
    checkout roots judged, the checkout's and a control's copy of it, which only the control's `own` capture
    compiles)."""
    out = {b.path for b in scope.left_out()}
    reasons = [f"the capture holds no invocation of {b.path} from a run of its own, a builder of the firmware that "
               "compiles (its compiles under another builder's run are that one's)"
               for b in known if b.path not in out and b.path not in capture.ran]
    for name, refused in found_builders(scope, planted, known):
        if refused:
            reasons.append(unlisted_program_reason(name))
        elif name not in capture.builders:
            reasons.append(f"{name} names the firmware's tree, compiled nothing in the capture, and is neither a known "
                           "builder (ctrl_configs.BUILDERS), one whose compiles are none of the firmware's (OUTSIDE), "
                           "nor one that compiles only in a suite (SUITES)")
    for bypass in capture.bypassed:
        reasons.append(f"{', '.join(bypass['from']) or 'a builder'} ran {bypass['bypass']}, a compiler the capture "
                       "does not wrap, so it records none of that compiler's invocations")
    reasons += [reason for leaf in capture.leaves for reason in once("unlisted", leaf, unlisted)]
    reasons += [reason for leaf in capture.leaves for reason in once("rv32", leaf, rv32_compile_reasons)]
    mine = [] if own is None else [id(leaf) for leaf in own.leaves]
    for leaf in capture.leaves:
        where = places(trees if id(leaf) in mine else (ROOT,))
        reasons += once(f"expanded {where}", leaf, lambda c, at=where: expanded(c, at))
    if reasons:
        raise Refusal("; ".join(dict.fromkeys(reasons)))


def unlisted(capture: Capture) -> list[str]:
    """Each source a compile that passed compiled whose dependency pass gave no list (ctrl_shim, THE DEPENDENCY
    PASS): it failed, was incomplete, or read standard input. A compile that failed compiled nothing (failed)."""
    reasons = []
    for inv in capture.invocations:
        for source in inv.sources:
            if source.lang in COMPILED and source.deps is None and inv.rc == 0:
                why = source.error or "the recorder holds no dependency list of it"
                reasons.append(f"{command(inv)}, whose dependency output for {source.path} is none: {why}")
    return reasons


def failed(capture: Capture) -> list[Invocation]:
    """Each compile that failed, a source of which its dependency pass gave no list either: it compiled nothing (the
    RV32 self-test's planted header defects), so nothing it read is in an object."""
    return [inv for inv in capture.invocations
            if inv.rc and any(s.lang in COMPILED and s.deps is None for s in inv.sources)]


#: What is read from each capture, once per capture: a control's capture is joined from the run's and its own.
READ: dict[tuple[str, int], tuple[Capture, object]] = {}


def once(kind: str, capture: Capture, read: Callable[[Capture], object]) -> object:
    """What `read` gives for a capture, read once (by kind and identity)."""
    known = READ.get((kind, id(capture)))
    if known is None or known[0] is not capture:
        READ[(kind, id(capture))] = known = (capture, read(capture))
    return known[1]


def command(inv: Invocation) -> str:
    """An invocation, named: who ran it and how (its arguments cut short)."""
    words = " ".join([inv.tool, *inv.args])
    return f"{', '.join(sorted(inv.builders)) or 'a builder'} ran {words[:200]}{' ...' if len(words) > 200 else ''}"


def expansions(inv: Invocation) -> list[Expansion]:
    """An invocation's expansion, then those of the compiles that made each precompiled header it read first."""
    return [inv.expansion, *inv.first] if inv.expansion is not None else []


def read_first(inv: Invocation) -> list[tuple[str, str]]:
    """Every file an invocation read before its source, resolved, with what it is: the implementation's (its
    baseline read it, or it lies in a directory its baseline searches), an installed tool's (as the expansion
    judges one: outside the checkout, the temporary directory and the compile's, there before the capture began),
    or the builders' own. A precompiled header's header and what it read are read first by every compile that
    reads the precompiled header."""
    return once_read_first(tuple(expansions(inv)))


@lru_cache(maxsize=None)
def once_read_first(made: tuple[Expansion, ...]) -> list[tuple[str, str]]:
    """read_first of a tuple of expansions, made once."""
    own = frozenset().union(*(b.own for e in made for _, b in e.baseline))
    found: dict[str, str] = {}
    for exp in made:
        for _, where, _, tool in (*exp.entered, *(exp.mains if exp is not made[0] else ())):
            if where in own or any(where.startswith(d.rstrip("/") + "/") for d in own):
                found[where] = IMPLEMENTATION
            else:
                found[where] = TOOL if tool else OWN
    return list(found.items())


def places(trees: tuple[Path, ...]) -> tuple[tuple[Path, ...], tuple[Path, ...]]:
    """The checkout roots judged (the checkout's, and a control's copy of it), and the stack of each."""
    roots = tuple(dict.fromkeys(t.resolve() for t in trees))
    return roots, tuple(root / STACK.relative_to(ROOT) for root in roots)


def kind_of(where: str, places_of: tuple[tuple[Path, ...], tuple[Path, ...]]) -> str:
    """Where a file read first lies: "public" (a stack's public header), "stack" (another file of a stack),
    "checkout" (another file of a root judged: tracked in the checkout, or in a control's copy), or "outside" (a
    build's own)."""
    path, (roots, stacks) = Path(where), places_of
    for stack in stacks:
        if path.is_relative_to(stack):
            return "public" if path.is_relative_to(stack / STACK_INCLUDE) else "stack"
    return "checkout" if any(path.is_relative_to(root) for root in roots) and tracked(path) else "outside"


def expanded(capture: Capture, where_of: tuple[tuple[Path, ...], tuple[Path, ...]]) -> list[str]:
    """Each invocation the capture could not have expanded, whose expansion is none, or whose expansion read a file
    first that is a stack's but not one of its public headers, or a file of the checkout outside the stack read
    into a compile of the stack's own sources."""
    stacks = where_of[1]
    reasons = []
    for inv in capture.invocations:
        made = inv.expansion
        if inv.failed or made is not None and made.error:
            reasons.append(f"{command(inv)}, which the compiler could not expand: {inv.failed or made.error}")
            continue
        if made is None:
            continue
        # an installed tool's file is no file of a root judged: a copy's file is judged by where it lives
        ours = [(where, kind_of(where, where_of)) for where, what in read_first(inv) if what != IMPLEMENTATION]
        stack_own = any(Path(s.path).is_relative_to(stack) for s in inv.sources if s.path != "-" for stack in stacks)
        for where, kind in ours:
            if kind == "stack":
                reasons.append(f"{command(inv)}, which reads {where} first, a file of the stack that is not one of "
                               "its public headers")
            elif kind == "checkout" and stack_own:
                reasons.append(f"{command(inv)}, which reads {where} first into a compile of the stack's own "
                               "sources: a file of the checkout outside the stack")
    return reasons


def tracked(path: Path) -> bool:
    """Whether a file is one the checkout tracks, or one of a control's copy of the checkout (outside it): a
    build's own file under the checkout (a generated header in an object directory) is not."""
    if not path.is_relative_to(ROOT.resolve()):
        return path.is_file()
    return path.relative_to(ROOT.resolve()).as_posix() in tracked_files()


@lru_cache(maxsize=None)
def tracked_files() -> frozenset[str]:
    """Every file the checkout tracks, its submodules' included, listed once per run."""
    res = run(["git", "-C", str(ROOT), "ls-files", "-z", "--recurse-submodules"])
    if res.returncode:
        raise Refusal(f"cannot list the checkout's files: {res.stderr.strip()}")
    return frozenset(name for name in res.stdout.split("\0") if name)
