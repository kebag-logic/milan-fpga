[A877]

## Contents

- **[Status](#status)** -- Gate tally, and `lab-autoneg-aecp` -> `dev-soft-core`.
- **[Linked Issue / roles](#linked-issue--roles)** -- The public tasks, the executor and the reviewers.
- **[Description](#description)** -- What the composition carries, commit by commit, and the rulings it applies.
- **[Composition fixes](#composition-fixes)** -- Gates each lane's own head already failed, fixed here, each named.
- **[Authoritative references](#authoritative-references)** -- The clauses and documents relied on.
- **[How to get into the same state](#how-to-get-into-the-same-state)** -- Checkout and environment.
- **[How to validate](#how-to-validate)** -- Exact commands and expected results.
- **[Images](#images)** -- The two lab images, their floors, hashes, area and entity_model_ids.
- **[Bench proof through the tap](#bench-proof-through-the-tap)** -- #1032's end-to-end run, before this composition.
- **[Known limitations / out of scope](#known-limitations--out-of-scope)** -- What this image does not do, and why.
- **[Definition of Done](#definition-of-done)** -- The merge bar.

## Status

Ready for review at `2427d7d7` (`lab-autoneg-aecp` -> `dev-soft-core`).

- Every local gate this composition owes passes at the head, or at a named earlier head whose inputs nothing later touches.
- Firmware shards 0 to 3 pass: the control campaign catches 919 of 919 plants, the AECP campaign 400 of 400.
- fw_coverage holds 100 % (40 files), the docs workflow 68 of 68, and ctrl_boundary passes both ways, with and without Verilator.
- Both lab images meet #818's floors (WNS and WHS >= +0.030 ns) at every corner and pass the identity gate ([Images](#images)).
- Two exceptions, both in [Known limitations](#known-limitations--out-of-scope): builder gate 11 (no Arty build tree), and the timing hooks' point runs (refused at the base too).
- The hosted gates and both reviews are owed.

Base: `dev-soft-core`. One lab image carries #1032 (AX7101 autonegotiation and 100 Mb/s) and the AECP fixes #891 and #981, so the requalification is one bench pass.

## Linked Issue / roles

Closes #1032, closes #891, closes #981
Relates to #583 (100 Mb/s gPTP calibration), #1005 (the held-egress growth), #903, #926, #1012 (not in this image)

Executor: `[A877]` (composition). The composed work's executors: `[A870]` (#1032), `[A875]` (#891, #981).
Internal cleared-context reviewer: to be assigned
External reviewer: to be assigned

## Description

The two lanes' commits are kept as they were, each behind its own merge, so either side can be reviewed apart. The composition's own commits follow the merges, each one line and each naming the issue it serves.

| Commit | What |
|---|---|
| `03edf9d9` | Merge of `1032-autoneg-100m` at `00cab2db` (#1032, 16 commits): no conflict |
| `fae70a90` | Merge of `aecp-lab-fixes` at `bcaca416`: `f49e8b91` (#891) and `bcaca416` (#981). One conflict, `CHANGELOG.md` (Contents and body), resolved as a union, the AECP sections first |
| `324f6a83` | Ruling (C): the docs state that gPTP at 100 Mb/s is uncalibrated, and that an inline tap keeps it from asCapable (#583) |
| `5d7353a4` to `b6ce0937`, ten commits | Composition fixes, below |
| `6c044939` | Ruling (A): the 8x8/1if held-egress ledger restated at this head |
| `edbb044a` | Composition fix: fw_service_budget's trace fixture on the rotated ids (#981) |
| `d91c286f` | #1032 fix: `milan_phy` answers at once while no PHY is found |
| `e2fc7b9a` | #1032 fix: THE FULL DUPLEX RULE, a link in a mode the advertisement does not name published down, HALFDUPLEX named |
| `06170314` | Memory ledger: the 8x8 two-interface platform image at 66.0 RAMB36 with the two fixes (S14 debt), and the ledger test's synthetic image one tile further, so its probe stays in the memory map |
| `ad633bec` | Docs: the platform README and the link-speed reading name the newer tests (P30 to P35, L8, L9, B28) |
| `57ce73d3` | Composition fix: the split boot's `console-blocks` plant anchored where #1032's console still has it (below) |
| `2427d7d7` | #1032 tests: the PHY poll's plants kept caught under THE FULL DUPLEX RULE: P5 on a MAC at 100 Mb/s too, P36 the BMSR after a restart, one plant for the rule's uncounted restart |

**#1032.** The AX7101 resolves the highest common full-duplex mode, 1000BASE-T or 100BASE-TX, and its MAC runs MII at 100 Mb/s on the GMII bus. A MASTER-SLAVE configuration fault flips the PHY's port type, and `milan_phy` reads the PHY out with a reason. See #1032 and its commits.

**#891.** The split firmware's AECP owner decodes the AEM command_type as 15 bits (IEEE 1722.1-2021 9.2.1.1.6), and a probe reply must carry command_type 3 with u clear.

**#981.** `AEM_LAYOUT_REV` 3 to 4 rotates every hash-derived entity_model_id (IEEE 1722.1-2021 6.2.2.8). Builder gate 40 refuses a descriptor change under an unchanged id. At this head gate 40 reports 0 findings: #1032 moves no descriptor byte, so the ids are #981's.

**Two #1032 firmware fixes** (the manager's decisions of 2026-11-30), each its own commit, each written failing first and with its plants:

- **The readout no longer wedges the console** (`d91c286f`). With no PHY found, every call of the poll owes a probe, and a dump takes its frames only between polls, so a `milan_phy` dump never completed. Its line waited, and the console took no other input, `milan_status` and `milan_gettime` included. Now, while no PHY is found, `milan_phy` answers at once from the poll's state, `FOUND=0` and `WHY=NOPHY`, with no register. L9 holds it; on the unfixed firmware L9 fails.
- **THE FULL DUPLEX RULE** (`e2fc7b9a`). AVB runs on full duplex alone (IEEE 802.1BA; IEEE 802.1AS-2020 clause 11's full-duplex point-to-point link), and the advertisement names nothing else: 1000BASE-T full duplex, and 100BASE-TX full duplex where the MAC runs at 100 Mb/s. So on a PHY the advertisement is for, a link up in any other mode can only follow a write the PHY dropped. It is published down, never up. The advertisement is owed again with its restart: register 4 is written again, then negotiation restarts. THE REASON names a half-duplex result `HALFDUPLEX`. A 100 Mb/s link on a MAC that runs at 1000 Mb/s alone is refused the same way.
  - P35 holds it, from P33's PHY that drops register-4 writes. On the unfixed firmware P35 fails: the poll published 100BASE-TX half duplex up.
  - P4's 1000BASE-T half-duplex case moves with the rule: on a PHY the advertisement is for, that link is now down. A 10/100 PHY the advertisement is not for keeps the release's words (P4's MII cases, P23).
  - The rule's restart is not counted in `renegotiations`, which counts THE OUTCOME's and THE PREFERENCE's restarts, so P17's oracle (THE OUTCOME owing none) stands unchanged.
  - Two older plants move their words with it: `plat-phy-forced-published` to P23's renegotiation count, since the rule now also downs P23's forced 100 Mb/s link; the unarmed readout's plant, which now crashes on the NULL clock (`plat-readout-unarmed-unchecked`).
  - Three more plants escaped the whole control campaign once the rule was in (915 of 918). The rule now repairs, on its own, the states those plants' tests built (`2427d7d7`):
    - `plat-phy-ack-ignored`: a NAKed register read as 0xffff resolves 100BASE-TX full duplex, which the rule downs on P5's 1000 Mb/s MAC. P5 now runs on a MAC at 100 Mb/s too, where that link would be published.
    - `plat-phy-restarted-before-verified`: the rule's owed restart repairs P17's PHY, so the plant's kill moves to P15, which caught it already.
    - `plat-phy-resolved-before-restart`: no test wrote the advertisement again over a published link any more. P36 does, and it fails on the plant.
    - P17 keeps a plant of its own: the rule's restart counted as THE OUTCOME's (`plat-phy-full-duplex-counted`).
- **The memory ledger moves one step** (`06170314`). The fixes add 176 to 184 B of rom at every point. Only the 8x8 two-interface image crosses a tile: 149,612 B of rom, 108 B past the 149,504 B its 65.5 RAMB36 entry holds. Its entry is 66.0, S14 debt under the owner's rule of 2026-11-15, owed to the hybrid XIP lane's issue like the steps before it. The ledger's own test plants a synthetic image half a tile past each entry. That probe would now leave the memory map, so the test's writer moves one more tile of `.bss` to `.text`.
- **The CPU-budget runs stand.** Their harness links `ctrl_srp_image.py`, not `ctrl_plat.c` or `ctrl_plat_phy.c`, so its image is the same before and after both fixes.
- **The simulations that link the platform image are run again on the fixed firmware:**
  - the split boot simulation at both shapes, to ready, and its self-test;
  - the REBOOT simulation and its self-test;
  - the timing hooks' self-test (their point runs are refused at the base too: see the limitations);
  - `milan_dp`'s twin and its plants.

### Rulings applied (owner-delegated, 2026-11-29)

- **(A) The 8x8/1if held-egress ledger.** Measured over all 123 groups at `da25ef15`, the only rows past their figures are `backlog-owed`'s (`owed_behind0` to `owed_behind3`, by 0.014 to 0.097 ms), each within 0.3 ms of its `287bf06f` measurement (+0.106 to +0.115 ms), with no owner bound missed and both loads held (0.533 against 0.70 at 1x1/1if, 0.782 against 0.79 at 8x8/1if). So the seven figures are restated once, by `egress_ledger.figure` at this measurement (`LAB`, `6c044939`): 64.50, 64.75, 65.00, 65.24, 65.47, 63.33 and 63.37 ms. The growth is #891's code layout: its `aecp_rx` is 24 B smaller, and the code after it moves. It is recorded on #1005.
- **(B) Area.** #1032's 100 Mb/s logic costs about 60 to 80 LUT and 45 FF, past the ~50 LUT band set for it. This is accepted as a recorded exception: the owner asked for 100 Mb/s, and the recovery goes to the optimisation line. The routed figures of this composition are under [Images](#images).
- **(C) The 100 Mb/s gPTP latency pair stays zero**, a known limitation under #583. 100 Mb/s links, but gPTP there is uncalibrated. Through the bench's inline tap, the path delay at 100 Mb/s is at least 826 ns, past the 800 ns bound, because of the tap itself: a bench artefact, not a board fault. Without a tap, asCapable at 100 Mb/s is expected but not yet shown. No estimated value is written. `GPTP_PLANE.md` ("One bus at both speeds"), `STRICTER_READINGS.md` ("Link speed") and the changelog state it (`324f6a83`).
- **Memory ledger.** These steps are S14 debt under the owner's rule of 2026-11-15:
  - #1032's own: 8x8/1if 61.0 -> 61.5 and 8x8/2if 65.0 -> 65.5 RAMB36;
  - the two #1032 fixes' (`06170314`): 8x8/2if 65.5 -> 66.0.

  Measured again at `06170314` by `plat_ledger.py`: 0 findings, 9 of 9 controls.

| Point | rom, B | sram, B | RAMB36 (entry) | ctrl_plat, B |
|---|---:|---:|---|---:|
| 1x1, one interface | 134,868 | 57,056 | 47 (the 56 budget) | 18,304 |
| 1x1, two interfaces | 135,548 | 59,424 | 48.5 (the 56 budget) | 20,032 |
| 8x8, one interface | 150,012 | 100,288 | 61.5 (`platform-8x8-one-interface`) | 19,328 |
| 8x8, two interfaces | 149,612 | 117,824 | 66 (`platform-8x8-two-interfaces`) | 22,080 |

Before the fixes, the 8x8 rom figures were 24 B under #1032's own (149,828 and 149,428 B, against the 149,852 and 149,452 B in `ctrl_memory.py`'s entries): #891's `aecp_rx` is 24 B smaller. The fixes then add 184 B at each 8x8 point.

## Composition fixes

Each fixes a gate that already fails at its own lane's head and passes at `287bf06f`. None changes firmware. The image prep's gateware export is the same before and after each, apart from dates, the commit id and a comment tree's order. The images built at `6c044939`, after all but the last two rows, carried the same `ctrl_app.elf` and bitstream payload as `fae70a90`'s. `57ce73d3` came after the two #1032 firmware fixes. The final images are built at the head with it, and the payloads equal `06170314`'s ([Images](#images)).

| Commit | Issue | Gate, and the head where it already failed | Fix |
|---|---|---|---|
| `5d7353a4` | #981 | `check_baremetal_only.py --check` and `check_py_idiom.py`, at `bcaca416` | The reserved id's note names the bench peers, not a retired stack; gate 40's two inner functions documented |
| `7b220643` | #1032 | `check_py_idiom.py` (8 unannotated, 15 undocumented, 3 over-long) and `run_litex_sims.sh` (test_milan_gmii_mii's masked verdict), at `00cab2db` | The GMII/MII stage test and the platform mutants held to the idiom gate; the stage test prints `RESULT:` |
| `15029ecb` | #1032 | `check_py_idiom.py` (two seven-parameter constructors), at `00cab2db` | The PHY's hardware-init-reset option dropped: its one caller always set it |
| `c6de2e0c` | #1032 | `docs_inventory.py --check` and `gen_register_reference.py --check` (and its self-test), at `00cab2db` | The register page's two speed notes moved into their generator's source; the inventory regenerated |
| `8b2b2142` | #1032 | `measure_naming.py --check` (two new boundaries), at `00cab2db` | The speed-switch parameters' timing detail moved off their `//!` boundary comments; comments only |
| `da25ef15` | #1032 | the sweep's `gptp_shadow` (a lifecycle control's anchor gone), at `00cab2db` | The anchor follows the launch's rewritten line |
| `688b2df5` | #1032 | `fw_coverage.py --check` (ctrl_plat.c, ctrl_plat_console.c, ctrl_plat_phy.c under their recorded 100 %), at `00cab2db` | Host tests K7 to K9, L8, B28 and P30 to P34, each with its plants (21, every one caught) |
| `b6ce0937` | #1032 | the same | One exclusion row: `port_type`'s unread branch, which no input reaches |
| `edbb044a` | #981 | the sweep's `fw_service_budget` ("oracle image changed"), at `bcaca416` | Its trace fixture regenerated by `gen_oracle.py` on the rotated ids |
| `57ce73d3` | #1032 | `ctrl_split_boot/run.py --self-test` ("plant console-blocks: its anchor occurs 0 times"), at `00cab2db` | The plant anchored on `milan_status`'s branch alone: #1032's console tests `milan_phy` first, so that branch is no longer the dispatch's first `if` |

## Authoritative references

- IEEE 802.3-2022 22.2.4, 28.2.4.1.3, Table 28B-1, Annex 28B.3, 40.5.1.2, Table 40-3; IEEE 802.1BA-2011 6.5 d); IEEE 802.1Q 8.6.8.2 and 35.2.4 (#1032).
- IEEE 1722.1-2021 9.2.1.1.5 and 9.2.1.1.6 (#891); 6.2.2.8 (#981).
- [GPTP_PLANE.md](../docs/design/GPTP_PLANE.md#one-bus-at-both-speeds), [STRICTER_READINGS.md](../docs/reference/STRICTER_READINGS.md#link-speed), [SPLIT_CONTROL_MEMORY.md](../docs/design/SPLIT_CONTROL_MEMORY.md) section 13, [PP_DESCRIPTOR_OWNERSHIP.md](../docs/reference/PP_DESCRIPTOR_OWNERSHIP.md#identity-reconciliation).

## How to get into the same state

```sh
git fetch origin && git checkout lab-autoneg-aecp
git submodule update --init third_party/verilog-axis protocol-processor gptp-processor third_party/tsn-c-stack third_party/lwSRP
```

The firmware, twin, builder and CPU-budget gates use CI's Verilator 5.050, the product LiteX environment, and the pinned RV32 SDK (`riscv32-ilp32d--glibc--stable-2025.08-1`) at `$HOME/br-milan-rv32/host`, as `scripts/ci_rv32_sdk.py` provisions it.

## How to validate

```sh
# the docs workflow's tree checks, gate 40, the builder
python3 scripts/check_doc_style.py && python3 scripts/check_em_dash.py --base "$(git merge-base origin/dev-soft-core HEAD)"
python3 scripts/docs_inventory.py --check && python3 scripts/docs_check.py && python3 scripts/check_py_idiom.py
python3 sw/builder/model_id_ledger.py --selftest
python3 sw/builder/test_builder.py --require-rv32
# the firmware: four shards, the coverage ratchet, the boundary, the saved-state store
python3 sw/firmware/ctrl/test/test_ctrl_firmware.py --require-rv32 --self-test --jobs 4 --shard 0/4   # and 1/4, 2/4, 3/4
python3 sw/firmware/gtest/fw_coverage.py --check --jobs 4
python3 sw/firmware/ctrl/test/ctrl_boundary.py --require-rv32 --selftest --without verilator   # and --only verilator
python3 sw/firmware/ctrl_nvm/test/test_ctrl_nvm.py --require-rv32 --jobs 4
# the CPU budget at both points, then the ledger, the loads and the flip rows
python3 -B tb/verilator/ctrl_service_budget/run.py --point 1x1 --build-dir <scratch>/budget-1x1 --record-budget-findings --record-share-findings
python3 -B tb/verilator/ctrl_service_budget/run.py --point 8x8-1if --build-dir <scratch>/budget-8x8-1if --record-budget-findings --record-share-findings
python3 -I tb/verilator/ctrl_service_budget/egress_ledger.py --point 8x8-1if <scratch>/budget-8x8-1if/results
python3 -I tb/verilator/ctrl_service_budget/egress_ledger.py --selftest
python3 -B tb/verilator/ctrl_service_budget/load_grade.py --check
python3 -B tb/verilator/ctrl_service_budget/flip_grade.py --check --point 1x1/1if   # and --point 8x8/1if
# the simulations that link the platform image: the split boot, the REBOOT, the timing hooks
python3 -B tb/verilator/ctrl_split_boot/run.py --build-dir <scratch>/split-boot-1x1   # and --shape endstation_ax7101_8x8
python3 -B tb/verilator/ctrl_split_boot/run.py --build-dir <scratch>/split-boot-plants --self-test
python3 -B tb/verilator/ctrl_split_boot/plat_ledger.py --self-test --build-dir <scratch>/plat-ledger
python3 -B tb/verilator/ctrl_reboot/run.py --build-dir <scratch>/reboot-1x1
python3 -B tb/verilator/ctrl_reboot/run.py --build-dir <scratch>/reboot-plants --self-test --jobs 3
python3 -B tb/verilator/ctrl_service_hooks/run.py --self-test   # its --point runs are refused at the base too (limitations)
# the Verilator sweep, the LiteX legs, the RTL gates, the twin, behave
scripts/run_all_suites.sh "$(mktemp -d)" && syn/yosys/run.sh
LITEX_SIM_TIMEOUT=5400 scripts/run_litex_sims.sh "$(mktemp -d)" && python3 sw/litex/test_milan_gmii_mii.py --self-test
python3 scripts/lint_rtl.py --check --self-test && python3 scripts/xvlog_gate.py --check
make -C tb/verilator/milan_dp twin twin-plants && (cd tests && behave --no-capture -f plain)
```

Expected result: each exits 0. The budget runs grade 123 groups at each point with 0 refusals, 0 passes over the 2.0 ms share and only `backlog-owed`'s seven recorded misses; the restated ledger passes at 8x8/1if; the loads are 0.533 (0.70) and 0.782 (0.79). The results are in the self-test evidence comment.

## Images

Built at the branch head `2427d7d7` by the qualification images' recipe (the builder's split argv, then `--eth-port e2`). Placement is the best WNS among the builds meeting every floor, from a 3-directive sweep at each shape:

- **8x8/1if: ExtraPostPlacementOpt**, the qual's directive. ExtraTimingOpt missed setup there, WNS +0.026 ns.
- **1x1/1if: ExtraTimingOpt.** ExtraPostPlacementOpt missed hold there, WHS +0.029 ns.

| | 8x8/1if | 1x1/1if |
|---|---|---|
| Signoff, every corner (WNS and WHS >= +0.030 ns) | met: WNS +0.196, WHS +0.036 ns | met: WNS +0.198, WHS +0.036 ns |
| Identity gate | pass | pass |
| entity_model_id | `0x001BC5ECABAAE754`, unchanged | `0x001BC55164069A22`, unchanged |
| `ctrl_app.elf` sha256 | `c4b317bcfff51d9faa4bb4b23fb2876e0a6bc017f8c0304fd0254944fd4e32ce` | `039b80a4bdb21bd4787174cb50841d44207421c17329c40e1ed9b64b299c42da` |
| Bitstream payload sha256 | `9bbdf206232deb48f8922c2c8a8402d0fa02b3f6aac25bd2fc3396be571db04c` | `485430e79da77bfa7b8536ef1a425af098a27739fbe280690ce18d4f5cf226f1` |
| Routed LUT / FF (c1c42843's) | 45,621 / 53,415 (45,676 / 53,374) | 32,744 / 42,840 (32,579 / 42,803) |
| Image-input hash | `174cec0f37c678055bdf3c7481cf2c6bbaa299f5385d167354e255b75bf3a265` | the same |

- The two #1032 fixes change the firmware: each `ctrl_app.elf` is 44 B larger than `6c044939`'s images' (`7975460f...`, `a7a1be72...`). The AEM is unchanged, so are the entity_model_ids.
- Nothing after the fixes changes the image. The same directive gives the same bitstream payload at `06170314`, `57ce73d3` and `2427d7d7`. The image-input hash still moved at `57ce73d3` and `2427d7d7` (the split boot's plant table, the host tests), so the images are built at the head.
- At 8x8 the directive is c1c42843's, so the delta (-55 LUT, +41 FF) compares like with like. At 1x1 the directives differ, so the delta measures the directive as much as the feature. #1032's own logic is about 60 to 80 LUT and 45 FF, plus one BUFGCTRL (ruling (B)).
- The requalification's controllers see new entity_model_ids at both shapes against c1c42843's images (#981): a model cached under the old ids must not be reused.

## Bench proof through the tap

#1032's lane ran this on its own final 8x8/1if image (`7a14c456`, before this composition), through an inline tap, against the test machine. The requalification runs on the images above.

| Item | 1000BASE-T FD | 100BASE-TX FD | 1000BASE-T FD again |
|---|---|---|---|
| Link | up | up | up |
| `GPTP_LAT` | the qualified 656 / 219 ns pair | zero, the 100 Mb/s default | 656 / 219 ns |
| gPTP | asCapable, peer delay 586 to 596 ns | **not asCapable**, peer delay 2388 to 2398 ns | asCapable, peer delay 579 to 587 ns |
| Enumeration | 132 AEM reads answered; 130 descriptors identical, 2 dynamic fields | the same | the same |
| One stream each way | both bind; the board's input locks with no sequence error | both bind and flow; 40 early presentation times in 320,011 frames, with no common time | first run: two grandmaster changes in 1 s; the repeat with a capture: clean |

- **gPTP at 100 Mb/s through this tap misses asCapable because of the tap.** The board's peer delay is half the sum of both responders' turnarounds. The test machine's alone is 1652 ns, so the delay is at least 826 ns, past the 800 ns bound (IEEE 802.1AS-2011 11.2.2), whatever pair the board carries. Without a tap, asCapable at 100 Mb/s is expected but not yet shown.
- **The board's raw 100 Mb/s turnaround is 3116 ns** (3066 to 3150, 44 exchanges). The recorded calibration needs a Milan-validated peer through the same tap at 100 Mb/s for its zero; none was available. So no pair is set (ruling (C)).
- The two dynamic descriptor fields are ENTITY `available_index` and CLOCK_DOMAIN `clock_source_index`, the same at every speed.

## Known limitations / out of scope

- **gPTP at 100 Mb/s is uncalibrated** (#583, ruling (C)): the latency pair is zero. Through an inline tap it misses asCapable because of the tap; without one it is expected, not yet shown.
- **The 100 Mb/s early presentation times are explained, not excluded.** With no asCapable, the two clocks free-ran, so the check compared unsynchronised clocks.
- **One grandmaster change pair at 1000 Mb/s did not reproduce.** It came and went inside 1 s; the repeat with a capture was clean.
- **#1032's datapath at 100 Mb/s is graded in `gptp_txts` only** (the switching GMII/MII chain at both speeds). `milan_dp`'s legs run at 1 Gb/s.
- **One coverage exclusion row.** `port_type`'s unread branch (`b6ce0937`) is reached by no input: THE ADVERTISEMENT reads register 9, which sets the port type, before any call. There is no exclusion for the readout.
- **#891's third acceptance criterion does not hold.** The all-fabric processor also keeps 14 bits (`protocol-processor/hdl/packet_engine/KL_pp_rx_validator.sv:452`, its bit-14 `cr` flag never read). That is the processor's to fix, under its own issue.
- **#981:** arty_current's pin is not rotated (pins move by hand; gate 40 holds its bytes). Gate 40 treats AVB_INTERFACE's gPTP fields as structure, the stricter of the tree's two readings of 6.2.2.8.
- **Not in this image: #903, #926 and #1012.** #1012 is a documented departure in the lab image: the binding is saved within 100 ms after the BIND_RX_RESPONSE (`SPLIT_CONTROL_MEMORY.md`, the binding record's window), where Milan v1.2 5.5.3.5.3 saves before it responds.
- **The timing hooks' point runs do not run, at the base or here.** `ctrl_service_hooks/run.py --point` links the platform image with no flash map. `ctrl_plat_image.py` has refused that since `7a20a67a`, which `287bf06f` already holds, and the same refusal shows at `287bf06f`. That harness's link is for its own issue. Its portable self-test passes here (28 checks, 96 mutants).
- **Builder gate 11 does not run here.** It needs an Arty build tree, which is not on disk (the builder records it NOT RUN by name).

## Definition of Done

- [ ] Linked Issue acceptance criteria are satisfied (#891's third is contradicted above; #1032's bench criteria are the requalification's)
- [x] New or changed behavior has self-checking tests
- [ ] Required local verification bar passes
- [ ] Self-test evidence is posted in a PR comment
- [x] No undocumented requirement or interface change remains
- [ ] Internal cleared-context review is positive
- [ ] External review is positive
- [ ] Blocking and major findings are fixed and re-reviewed
- [ ] No review round remains in flight
- [ ] Candidate merge result is validated per [CONTRIBUTING.md](../CONTRIBUTING.md)
- [x] Documentation is updated where needed
- [ ] Post-merge containment will be checked before the Issue moves to Done
