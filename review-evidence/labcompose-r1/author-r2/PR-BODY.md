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

Ready for review at `ec8232d3` (`lab-autoneg-aecp` -> `dev-soft-core`), round 2. The lab images are benchable under the owner's recorded exception for the 8x8/1if image's LUT growth ([Images](#images)).

- Every local gate this composition owes passes at the head, or at a named earlier head whose inputs to that gate nothing since has changed (the evidence comment names each).
- The firmware's four shards pass at the head: the control campaign catches 927 of 927 plants, the AECP campaign 400 of 400. The full builder test, the docs workflow, milan_dp's default target, lint, xvlog and yosys pass there too.
- `fuzz_ptp`: 208 of 208 seeds pass at the head, the 104 that failed at `3ce71b76` among them (each 675 pass, 0 fail).
- Both images meet #818's floors (WNS and WHS >= +0.030 ns) at every corner and pass the identity gate. Rebuilt at the #116 round-2 pin, each gives the same bitstream payload, so the benched images are this head's.
- The 8x8/1if image routes 982 LUT over round 1's. 711 of it, at synthesis, follows the 100 Mb/s pair's constants into logic that never reads them. The owner accepted it as a recorded exception on 2026-11-30; a synthesis-stable form of the pair is #1041, after this merge.
- Two exceptions, both in [Known limitations](#known-limitations--out-of-scope): builder gate 11 (no Arty build tree), and the timing hooks' point runs (refused at the base too).
- The hosted gates and both reviews are owed.

Base: `dev-soft-core`. One lab image carries #1032 (AX7101 autonegotiation and 100 Mb/s), the AECP fixes #891 and #981, and FPGA-gPTP #116's fix, so the requalification is one bench pass.

## Linked Issue / roles

Part of #1032: its direct-cable bench leg is owed (#1037), so #1032 stays open.
Closes #891 except its acceptance 3, which the decision on #891 moves to Mister-M-alt/protocol-processor-control-plane-avb-milan#222 (the processor's decode).
Closes #981
Relates to #1005 (the held-egress growth), FPGA-gPTP #116 and #117 (the pin), FPGA-gPTP #118 (the engine's one-octet exception), #1041 (the 8x8 LUT exception's follow-up), #903, #926, #1012 (not in this image)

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
| `8561d504` to `89e84c57`, 17 commits | Round 2: the review findings, the 100 Mb/s pair (below) |
| `405f97dd` | Round 2: the pair in `sweep.sh`'s AX7101 table and its generated fragment, so `deploy.sh` and `sweep.sh` build the image's shape |
| `914afb07` | Round 2: P39 and P40, THE REASON on a fault the dump's own read found, and a failed register-10 read handing no fault |
| `e9693769` | Round 2: the 100 Mb/s pair's two keys given their row (33e) in the builder's key map |
| `3aeb9013` | The `gptp-processor` pin at FPGA-gPTP #116's reviewed fix, `e5684935`, alone, with its pin sites, both diagrams and the ROM ledger row (below) |
| `ec8232d3` | The pin moved to FPGA-gPTP #117's merge, `da2c4146`, the same way: tests and comments only over `e5684935` (below) |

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

### The gptp-processor pin: FPGA-gPTP #116 (decision 6)

Two commits move `gptp-processor` from `3ce71b76`, each a fast-forward. `3aeb9013` pins `e5684935`, the reviewed fix: the donor's `main` at `a96d11ea` (PRs #112, #114 and #115: the engine suite's runner and documents, nothing parent-visible) and the three #116 commits above it. `ec8232d3` pins `da2c4146`, the donor's merge of PR #117, whose tree is its reviewed round-2 head `e03e02e1`'s (`8921ad35`).

- **The defect.** An Announce cut to 67 or 68 octets reserved the engine's Announce context, the parser refused it, and no event released it. Every later Announce was dropped until reset, so BMCA never adopted a better master (IEEE 802.1AS-2011 10.3.10.2.1, 10.3.11). The lab image is affected.
- **The fix.** Every captured end of frame arms the context's release: `hdl/top/KL_gptp_engine.sv` loses one term of the release condition. It is the only `hdl/` change; `syn/` is unchanged, and so are the engine's ports and parameters, the ROM (its new ledger row repeats `3ce71b76`'s digest), the generator's options and the builder.
- **Round 2 (`e5684935` -> `e03e02e1`, merged as `da2c4146`) adds tests and comments only.** The engine holds a queued owner's context past a chaser (phase 8q), a control plants a release armed at every end of frame, and the arm's comment states a one-octet exception ([FPGA-gPTP #118](https://github.com/Mister-M-alt/FPGA-gPTP/issues/118)). The plane's tap drops a frame that ends on its first beat (`KL_gptp_shadow.sv`, graded by `gptp_shadow`'s `check_foreign_ethertype_and_runt_are_invisible`), so the parent never presents one. `KL_gptp_engine.sv` at `da2c4146` equals `e5684935`'s once comments are stripped; nothing else in `hdl/` or `syn/` moves, and the ROM digest is unchanged.
- **Each pin commit is the pin alone**, with its pin sites, both diagrams and the ROM ledger row by their generators, as the previous pin's was. The images were built at `c356b2a1`, the bare gitlink over `89e84c57`, and rebuilt at the round-2 pin with the same bitstream payloads ([Images](#images)).
- **Its gates.** Every suite that elaborates the engine (`tsn_fuzz`, `gptp_plane`, `gptp_tables`, `gptp_shadow`, `gptp_txts`, `milan_dp` with its legs and plants, `gm_steps`), the RTL gates (lint, xvlog, yosys, `ooc.sh` and its self-test), the docs workflow's ratchets over the submodule, and `fuzz_ptp`'s 208 seeds: the 104 whose storm carries a 67- or 68-octet Announce, which failed at `3ce71b76`, and 104 that passed. Results at the head: every one passes; the seeds 208 of 208, the 104 at 675 pass, 0 fail each. The engine's suites ran at `e5684935`, whose engine RTL `da2c4146` repeats once comments are stripped; the evidence comment names each head.

### Round 2: the review findings at `2427d7d7`

Each finding is closed at its cause, with a test that fails on the defect.

| Finding | Commit | The fix, and what fails without it |
|---|---|---|
| Internal F1, external F3: no executing test of the speed switch's datapath RTL | `35b08458`, `ba4ac6de`, `c5b82a32` | `milan_dp`'s speedswitch leg, at both shapes on the export's pairs: `GPTP_LAT` and the shadow's ingress correction after each published speed, the shape held across each down, two downs skewed a cycle. 7 plants, R977-1's probe among them. `gptp_txts`' switching runs add the AX7101's egress pair, and a control plants the MII egress unapplied |
| Internal F2: the 100BASE-TX enable chain untested | `afa19539` | The bus-map arm: the SoC's own spelling of `milan_mac_100m` turns `CTRL_PLAT_MAC_100` on (M4), stated once on the MII-capable MAC (M5), and the image's `main()`, run on the host, hands the boot the map's bus (M6). The reviewer's two probes are plants, both caught |
| Internal F3, external F8: #891 closed with acceptance 3 false | drafts for the maintainer | "Closes #891 except its acceptance 3", which moves to Mister-M-alt/protocol-processor-control-plane-avb-milan#222 in the processor's repository |
| Internal F4, external F2/F4: decisions and evidence not public | the rulings' comment on #1032 | Rulings (A), (B), the withdrawn (C), and the 11-30 decisions, with their authority; the evidence comment for this head |
| Internal F5, external F2: the AX7101's 100 Mb/s gPTP tracked under the Arty's #583 | `de025ca5` | #1037; the AX7101's docs cite no #583 |
| Internal F6: linkreset's parameters stale | `35b08458`, `ba4ac6de` | Taken from the builder's export statement (`linkreset_export.py`) |
| Internal F7: magic values | `8561d504` | Named, with their clauses; the readout's line break from one shared index |
| Internal F8, external F7: the launch's refusal message, a port comment out of place | `2617c530`, `ed3f7919` | The refusal names the doubled MII distance; `eth_rst_n`'s comment beside its port |
| External F1 (BLOCKER): CI scope self-test fails | `c29ff7be` | Gate 40's page in `GATE_READ_DOCS`, with its self-test case |
| External F2: gPTP at 100 Mb/s uncalibrated | `4d6917d6`, `de025ca5` | The measured pair, 1702 / 568 ns, per board; the builder refuses a switching board without it (gate 1h, 4 cuts); the derivation in `GPTP_PLANE.md` |
| External F3: the product wiring's speed switch untested | `ba4ac6de`, `38a9a02d` | The datapath's shape: the speedswitch leg. MilanMAC's four mode-wiring statements: builder gate 1i, whose four cuts are the reviewer's defects. No simulation elaborates MilanMAC (its select is a BUFGCTRL instance), so gate 1i is structural |
| External F5: register 10's latched fault taken by the readout | `9cf79f95` | A fault the dump's read takes is the poll's next FAULT read's; THE REASON names the fault the poll acted on. P37, P38 from the reviewer's probes; 5 plants |
| External F6: the plane's mode from two unsynchronised inputs | `ba4ac6de` | The shape from the published speed alone; the old rule is a plant the skewed down catches |
| External F9: duplicate check names in the stage test | `c3bdba7d` | The trace by field name, each check named once; 8 of 8 plants |
| External F10: `milan_phy` by prefix, a refused line counted as a command | `9cf79f95` | Matched whole; the hook's unread parameters dropped; K8 and L8 assert the counters |
| External F11: the mode switch documented nowhere | `d240d61f` | `docs/design/GMII_MII_MODE.md`; the stage test in `TESTING.md` |
| Residue: a host in a comment, lane names in the ledger, the P-entries' order | `b42ef4d9`, `f4d9e828`, `9cf79f95` | Fixed as given |
| Suggestion S1 (external): BUILDING.md's speed line | `89e84c57` | 100 Mb/s named the split placement's |

**Three defects of round 2's own commits, found by its gates and closed at their cause:**

| Commit | Defect | Gate, and the head where it failed |
|---|---|---|
| `405f97dd` | The pair (`4d6917d6`) reached the builder's argv but not `sweep.sh`'s AX7101 table or its tracked fragment, so `deploy.sh` and `sweep.sh` would build the image without it. The image recipe takes the builder's argv, so the images carry the pair | `check_deploy_shape.py`, `check_sweep_shape.py` and builder gate 2, at `de025ca5` |
| `914afb07` | Two branches of `9cf79f95` no test took: a dump whose register-10 read fails, and THE REASON on a fault the dump's own read found. P39 and P40, each with a plant | `fw_coverage.py --check` (`ctrl_plat_phy.c` 294 of 296 branches), at `de025ca5` |
| `e9693769` | The pair's two config keys had no row in the builder's key map | builder gate 32 (`test_builder_doc_key_map`), at `fdc5a3b7` |

### Rulings and decisions applied (maintainer ruling, 2026-11-29 and 2026-11-30)

- **(A) The 8x8/1if held-egress ledger.** Measured over all 123 groups at `da25ef15`, the only rows past their figures are `backlog-owed`'s (`owed_behind0` to `owed_behind3`, by 0.014 to 0.097 ms), each within 0.3 ms of its `287bf06f` measurement (+0.106 to +0.115 ms), with no owner bound missed and both loads held (0.533 against 0.70 at 1x1/1if, 0.782 against 0.79 at 8x8/1if). So the seven figures are restated once, by `egress_ledger.figure` at this measurement (`LAB`, `6c044939`): 64.50, 64.75, 65.00, 65.24, 65.47, 63.33 and 63.37 ms. The growth is #891's code layout: its `aecp_rx` is 24 B smaller, and the code after it moves. It is recorded on #1005.
- **(B) Area.** #1032's 100 Mb/s logic costs about 60 to 80 LUT and 45 FF, past the ~50 LUT band set for it. This is accepted as a recorded exception: the owner asked for 100 Mb/s, and the recovery goes to the optimisation line. The routed figures of this composition are under [Images](#images).
- **(C), withdrawn on 2026-11-30 (08:35).** (C) kept the 100 Mb/s latency pair at zero and called the miss through the tap a bench artefact. The board's own share of its measured turnaround is past the 800 ns bound by itself, so (C) did not hold. The pair is now set from the bench's figures, as the 1 Gb/s pair was (`4d6917d6`): 3116 ns DIFF less an 846 ns zero (the tap's stated 832 ns plus the 14 ns cable term), 2270 ns, split 3:1 to ingress 1702 ns and egress 568 ns. `GPTP_PLANE.md` ("One bus at both speeds") holds the derivation. At 100 Mb/s an inline tap delays 832 ns, so asCapable through one needs a peer that compensates the tap.
- **(D) The 8x8/1if LUT growth, the owner's decision of 2026-11-30.** The image routes 982 LUT over round 1's, past the ~50 band. A diagnostic synthesis puts 711 of it on the 100 Mb/s pair's constants, mostly in logic that never reads them ([Images](#images)). The owner accepted it as a recorded exception and kept the pair. A synthesis-stable form of the pair is #1041, after this merge.
- **Memory ledger.** These steps are S14 debt under the owner's rule of 2026-11-15:
  - #1032's own: 8x8/1if 61.0 -> 61.5 and 8x8/2if 65.0 -> 65.5 RAMB36;
  - the two #1032 fixes' (`06170314`): 8x8/2if 65.5 -> 66.0.

  Measured again at `de025ca5` by `plat_ledger.py`: 0 findings, 9 of 9 controls.

| Point | rom, B | sram, B | RAMB36 (entry) | ctrl_plat, B |
|---|---:|---:|---|---:|
| 1x1, one interface | 134,900 | 57,056 | 47 (the 56 budget) | 18,304 |
| 1x1, two interfaces | 135,572 | 59,424 | 48.5 (the 56 budget) | 20,032 |
| 8x8, one interface | 150,036 | 100,288 | 61.5 (`platform-8x8-one-interface`) | 19,328 |
| 8x8, two interfaces | 149,636 | 117,824 | 66 (`platform-8x8-two-interfaces`) | 22,080 |

Before the fixes, the 8x8 rom figures were 24 B under #1032's own (149,828 and 149,428 B, against the 149,852 and 149,452 B in `ctrl_memory.py`'s entries): #891's `aecp_rx` is 24 B smaller. The two 11-30 fixes add 184 B at each 8x8 point, and round 2's firmware 24 B more; no point crosses a tile. Measured at `de025ca5`: 0 findings, 9 of 9 controls.

## Composition fixes

Each fixes a gate that already fails at its own lane's head and passes at `287bf06f`. None changes firmware. The image prep's gateware export is the same before and after each, apart from dates, the commit id and a comment tree's order. The images built at `6c044939`, after all but the last two rows, carried the same `ctrl_app.elf` and bitstream payload as `fae70a90`'s. `57ce73d3` came after the two #1032 firmware fixes. This round's images are under [Images](#images).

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
python3 scripts/lint_rtl.py --check --self-test
XVLOG=<Vivado 2026.1>/bin/xvlog python3 scripts/xvlog_gate.py --check   # without an xvlog it prints SKIPPED and exits 0
make -C tb/verilator/milan_dp twin twin-plants && (cd tests && behave --no-capture -f plain)
# round 2: the speed switch, the pair's wiring, the launch shapes, the CI scope
make -C tb/verilator/milan_dp linkreset speedswitch linkreset-plants speedswitch-plants
make -C tb/verilator/gptp_txts && python3 scripts/ci_scope.py --selftest
python3 scripts/check_sweep_shape.py --self-test && python3 scripts/check_deploy_shape.py --self-test
python3 scripts/check_gptp_docs.py --with-submodule && make -C gptp-processor docs
# the gPTP fix, through the parent: tsn_fuzz's fuzz_ptp per seed (104 that failed at 3ce71b76, 104 that passed)
(cd tb/verilator/tsn_fuzz && make obj_ptp/Vptp_cosim && python3 fuzz_ptp.py --seed <seed> --dut obj_ptp/Vptp_cosim)
```

Expected result: each exits 0. The budget runs grade 123 groups at each point with 0 refusals, 0 passes over the 2.0 ms share and only `backlog-owed`'s seven recorded misses; the restated ledger passes at 8x8/1if; the loads are 0.533 (0.70) and 0.782 (0.79). The results are in the self-test evidence comment.

## Images

Built from `c356b2a1` (the bare pin over `89e84c57`), and again with the pin at `e03e02e1` (the tree `da2c4146` merged) with the same bitstream payload at each shape, by the qualification images' recipe: the builder's split argv, carrying `--gptp-ingress-lat-mii-ns 1702 --gptp-egress-lat-mii-ns 568`, then `--eth-port e2`. Each shape at the directive round 1 selected, on the same 16-thread booking. The rebuild's `.bit` differs from the first only in the header's date and time, which the payload excludes. The head's image inputs differ from the rebuild's only in the gitlink, whose tree is the same, and the image-input hash excludes Markdown, so the payload proof carries to `ec8232d3`.

| | 8x8/1if, ExtraPostPlacementOpt | 1x1/1if, ExtraTimingOpt |
|---|---|---|
| Signoff, every corner (WNS and WHS >= +0.030 ns) | met: WNS +0.053, WHS +0.036 ns | met: WNS +0.096, WHS +0.036 ns |
| Identity gate | pass | pass |
| entity_model_id | `0x001BC5ECABAAE754`, unchanged | `0x001BC55164069A22`, unchanged |
| `ctrl_app.elf` sha256 | `f1810325725c65db5970926e9065aceae30e7623f558853242f78d74033722f8` | `326e93759db10d8eefcd1bdd091709345a8a76637d7999431ca984e1b3db285f` |
| Bitstream payload sha256 | `d65396f7c2f9767ec1382f7eb726ae645c7bbd68887311812f24199a5e9c30a5` | `b8e4abaa48469029ac6ee591a8b2e8ef5cd5cef79081fc03cf2ecc19eeb4ddb8` |
| Routed LUT / FF (round 1's `2427d7d7` image) | 46,603 / 53,366 (45,621 / 53,415): **+982 LUT, outside the ~50 band; the owner's recorded exception** | 32,535 / 42,828 (32,744 / 42,840): -209 LUT |

**The 8x8 band miss, attributed, and accepted by the owner as a recorded exception on 2026-11-30.** Synthesis does not depend on the directive, so it separates the RTL's effect from placement's:

| 8x8/1if synthesis, LUT / FF | |
|---|---|
| Round 1's image, `2427d7d7` | 47,741 / 53,511 |
| This image's sources, the 100 Mb/s pair set to 0 (diagnostic, not routed) | 47,794 / 53,499 |
| This image | 48,505 / 53,488 |

- The #116 pin, round 2's RTL and its firmware add 53 LUT.
- The pair's two constants add 711 more, mostly in modules that never read them: the mailbox window (+687), the stream table (+524) and the mailbox CDC (+243). Synthesis restructures around the constants; the pair's own logic is not that size.
- Round 1's three directives spread 58 LUT at 8x8 and 20 at 1x1, so placement cannot recover it.
- At 1x1 the same changes shrink the image.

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
- **The board's raw 100 Mb/s turnaround is 3116 ns** (3066 to 3150, 44 exchanges). At the time no pair was set (ruling (C)). (C) is withdrawn: this head's pair, 1702 / 568 ns, is derived from that figure ((C) under the rulings). A second capture on 2026-11-30 gave 3130 ns, 14 ns from it; the pair stands as ruled.
- The two dynamic descriptor fields are ENTITY `available_index` and CLOCK_DOMAIN `clock_source_index`, the same at every speed.

## Known limitations / out of scope

- **#1032's direct-cable leg is owed** (#1037), so this PR is "Part of #1032". The 100 Mb/s proof on the fixed image runs through the tap, with the test machine compensating the tap's 832 ns. The instrument's zero comes from the tap's stated delay; the direct-cable leg measures it.
- **The 100 Mb/s split is an assignment**, 3:1 receive:transmit, as at 1 Gb/s. Splitting the sum needs a second instrument.
- **The bench proof below ran on `7a14c456`**, before this composition and before the 100 Mb/s pair. The requalification and the 100 Mb/s proof run on the images under [Images](#images).
- **The 100 Mb/s early presentation times are explained, not excluded.** With no asCapable, the two clocks free-ran, so the check compared unsynchronised clocks. The 100 Mb/s proof on the fixed image reruns that stream with synchronised clocks.
- **One grandmaster change pair at 1000 Mb/s did not reproduce.** It came and went inside 1 s; the repeat with a capture was clean.
- **MilanMAC's mode wiring is held structurally** (builder gate 1i, its four cuts the review's defects). No simulation elaborates MilanMAC: its transmit clock select is a BUFGCTRL instance, which migen cannot simulate. Its parts are simulated alone (`test_milan_gmii_mii.py`), and the datapath and plane with the switch (`milan_dp` speedswitch, `gptp_txts` run-switch).
- **MII transmit timing against TX_CLK is not an STA result** (external S2). The 40 ns period leaves wide margin; the bench is the check today. `docs/design/GMII_MII_MODE.md` states it.
- **One coverage exclusion row.** `port_type`'s unread branch (`b6ce0937`) is reached by no input: THE ADVERTISEMENT reads register 9, which sets the port type, before any call. There is no exclusion for the readout.
- **#891's acceptance 3 moves to Mister-M-alt/protocol-processor-control-plane-avb-milan#222.** The all-fabric processor also keeps 14 bits (`protocol-processor/hdl/packet_engine/KL_pp_rx_validator.sv:449-453` at `801ef228`). Its fix and pin move are that issue's.
- **#981:** arty_current's pin is not rotated (pins move by hand; gate 40 holds its bytes). Gate 40 treats AVB_INTERFACE's gPTP fields as structure, the stricter of the tree's two readings of 6.2.2.8.
- **Not in this image: #903, #926 and #1012.** #1012 is a documented departure in the lab image: the binding is saved within 100 ms after the BIND_RX_RESPONSE (`SPLIT_CONTROL_MEMORY.md`, the binding record's window), where Milan v1.2 5.5.3.5.3 saves before it responds.
- **The timing hooks' point runs do not run, at the base or here.** `ctrl_service_hooks/run.py --point` links the platform image with no flash map. `ctrl_plat_image.py` has refused that since `7a20a67a`, which `287bf06f` already holds, and the same refusal shows at `287bf06f`. That harness's link is for its own issue. Its portable self-test passes here.
- **Builder gate 11 does not run here.** It needs an Arty build tree, which is not on disk (the builder records it NOT RUN by name).
- **Two internal suggestions are not taken.** S1: the transmit clocks' group form; the STA cut equals `-asynchronous`, so no path times differently. S3: the poll does not cross-check the PHY's own resolved speed (PHYSR) against the pages; a robustness idea for its own issue.

## Definition of Done

- [ ] Linked Issue acceptance criteria are satisfied (#891's third is contradicted above; #1032's bench criteria are the requalification's)
- [x] New or changed behavior has self-checking tests
- [x] Required local verification bar passes (local evidence; the hosted gates remain)
- [ ] Self-test evidence is posted in a PR comment
- [x] No undocumented requirement or interface change remains
- [ ] Internal cleared-context review is positive
- [ ] External review is positive
- [ ] Blocking and major findings are fixed and re-reviewed
- [ ] No review round remains in flight
- [ ] Candidate merge result is validated per [CONTRIBUTING.md](../CONTRIBUTING.md)
- [x] Documentation is updated where needed
- [ ] Post-merge containment will be checked before the Issue moves to Done
