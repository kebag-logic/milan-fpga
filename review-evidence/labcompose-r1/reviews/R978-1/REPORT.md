[R978] NEGATIVE - exact head 2427d7d7171e8ba8e1e0b06f9f8ba58a3b9fd6de

# R978-1: external independent review of PR #1036 (issue #1032, with #891 and #981)

- Head `2427d7d7171e8ba8e1e0b06f9f8ba58a3b9fd6de`, tree `5b8f04d2c4c39b2241ba83c5d03b2f3473257487`.
- Diff reviewed: `287bf06fd940cfafd5199f67ca925ea182d9aa63..2427d7d7171e8ba8e1e0b06f9f8ba58a3b9fd6de`, 35 commits, 69 files.
- Role: external reviewer, cleared context, reconstructed from public state only.
- Verdict: NEGATIVE. One BLOCKER, three MAJOR and seven MINOR findings are open. No lens is clean.

## What was reconstructed, in order

1. AGENTS.md, CONTRIBUTING.md (sections 2, 3, 5, 6), docs/README.md.
2. Issue #1032 (body; it has no comment), issues #891 and #981 (bodies; no comment), #583 and #1005 (bodies and comments).
3. The diff and its history, independently, before any other review or author material.
4. The archived author packet at `6ee91fb6`, `review-evidence/labcompose-r1` (146 files), and the PR body.
5. Exact-head hosted check contexts of PR #1036.
6. Prior public review findings on the PR: none exist. The PR carries two comments, both review-start notices, no review and no inline comment. Nothing is to be resolved or retained.

At review time neither the issue nor the PR carries a manager evidence comment.

## What this review executed

Every run used a disposable copy of the tree. The review clone was never edited (see `receipts/restore-proof.txt`).

| Run | Result | Receipt |
|---|---|---|
| Firmware host gate, plain arms, `--require-rv32` | PASS, rc 0, 98 arms; platform boot 76 and 77 checks | `receipts/fw-plain.log` |
| GMII/MII stage test, and its 8 plants | PASS; 0 missed of 8 | `receipts/gmii-mii.log`, `receipts/gmii-mii-selftest.log` |
| Gate 40 with its plants (`model_id_ledger.py --selftest`) | 0 findings, 7 plants as required | `receipts/model-id-selftest.log` |
| gPTP egress loop, GMII, MII and switching shapes, and 16 controls | 95 checks, 0 failures each run; 16 of 16 caught | `receipts/gptp-txts-mutants.log` |
| #891's two plants through the AECP campaign loop | 2 of 2 caught by their named checks | `receipts/probe-aecp-header.log` |
| Four reviewer mutants of the PHY poll and SRP's rate | 4 of 4 fail named tests (P25, P29, L7, P11) | `receipts/probe-plat.log` |
| Documentation and idiom gates (11 commands) | rc 0 each, with the pinned renderer where needed | `receipts/docs-gates.log`, `receipts/docs-gates-mdvenv.log` |
| `scripts/ci_scope.py --selftest` | **FAIL, rc 1, 1 failure** (F1) | `receipts/ci-scope-selftest.log` |
| Five speed-switch defects planted in the product wiring | **every gate run passes** (F3) | `receipts/probe-soc-wiring.log` |
| The 100 Mb/s latency pair left unapplied | **3 switching runs pass** (F3) | `receipts/probe-mii-latency-pair-unapplied.log` |
| Two reviewer tests on the latched fault bit | **4 checks fail at the head** (F5) | `receipts/probe-plat.log` |

In `docs-gates.log` two commands report rc 2: the default interpreter lacks the renderer and `wavedrom`. Both pass in `docs-gates-mdvenv.log`.

## Findings

### F1 - BLOCKER - Tests, Docs - `scripts/ci_scope.py:70`, `sw/builder/model_id_ledger.py:44`

**Gate 40 reads a documentation page that the CI scope classifier does not list, so the scope self-test fails at this head.**

- Authority: AGENTS.md section 7 (a successful `rtl-fast` verdict at the PR head). `ci_scope.py`'s own rule: the gate-read table is derived from the gated code, not remembered.
- Evidence, local: `python3 scripts/ci_scope.py --selftest` exits 1 at the exact head. Line 60 of `receipts/ci-scope-selftest.log` reads `FAIL gate-read page docs/reference/PP_DESCRIPTOR_OWNERSHIP.md (named at sw/builder/model_id_ledger.py:44) is relevant`. `GATE_READ_DOCS` has nine pages and not this one. At the base no gate read the page.
- Evidence, hosted, exact head: three executed jobs fail on the same line: `rtl-fast / changes` (job 141674567060), `elaborate / elaborate-gates-0` (job 141674566841) and `rtl-full / full-ci-gate` (job 141674566644).
- Every dependent hosted context is SKIPPED or CANCELLED: firmware-unit, the three firmware mutant campaigns, the boundary jobs, the Verilator shards, Yosys. The `verilator-suites`, `yosys-portability`, `elaborate` and `docs-check` roll-ups report FAILURE in under 80 s because their legs did not run. No hosted gate executed the change.
- Impact: the head has no hosted verdict. A documentation-only change to the identity table would also be classified as documentation only, and gate 40, which reads that table, would not run.
- The PR body states "Every local gate this composition owes passes at the head". This one does not.
- Required outcome: the classifier names every page a gated module reads, its self-test passes, and the hosted `changes` job is green at the new head.
- Verification: `python3 scripts/ci_scope.py --selftest` exits 0; the three hosted jobs above succeed and their dependents execute.

### F2 - MAJOR - Conformance, Docs - issue #1032 acceptance 3 and scope 3; `docs/design/GPTP_PLANE.md:443-446`; `CHANGELOG.md:110-111`

**The bench acceptance is not met at this head, gPTP at 100 Mb/s ships uncalibrated, and the decisions that defer both have no public record.**

- Authority: issue #1032 acceptance 3: "the board links through the inline tap and through the direct cable, and it enumerates, syncs gPTP and streams at the resolved speed". Scope 3: the gPTP latency constants follow the resolved speed. AGENTS.md sections 2, 4 and 7.
- The PR's only bench run is on image `7a14c456`, before this composition. No run exists on the head images. No direct-cable run is reported. The archived packet holds no bench capture.
- At 100 Mb/s the board did not reach asCapable (peer delay 2388 to 2398 ns), and the stream check compared unsynchronised clocks.
- The 100 Mb/s latency pair is zero: `milan_soc.py:1513` passes `GPTP_MII_SWITCH_P` alone.
- The documents state "Without a tap, asCapable is expected but not yet shown". The PR's own figures do not support that.
  - The PR states that the peer delay is half the sum of both turnarounds, and gives 3116 ns for the board and 1652 ns for the test machine. Half their sum is 2384 ns, which matches the measured value.
  - By the same formula the board's own uncompensated share is 1558 ns. That alone is past the 800 ns bound, against any calibrated peer, with or without a tap.
  - This is an inference from the PR's numbers. This review measured nothing on hardware.
- `GPTP_PLANE.md:445` says the tap's own delay passes the bound. The PR body attributes 826 ns to the test machine's turnaround. The two statements differ.
- Issue #1032 has no comment. Rulings (A), (B) and (C) of 2026-11-29 and the decisions of 2026-11-30, which the PR body, `SPLIT_CONTROL_MEMORY.md`, `ctrl_memory.py:401` and `plat_mutants.py:801` cite, are recorded nowhere public. Ruling (C) changes what acceptance 3 means.
- The deferral points at #583. That issue is the Arty board's. Its one calibration note is for the Arty MII port. No public issue carries the AX7101 calibration at 100 Mb/s.
- The PR still says `Closes #1032`.
- Impact: the merge would close the issue with its bench criterion unmet, and with 100 Mb/s documented as a supported speed on which gPTP cannot be expected to converge as shipped.
- Required outcome: acceptance 3 holds on the head images at both speeds, or a maintainer decision on #1032 publicly amends it. The AX7101 calibration is carried by an issue of its own. The documents state what the measurements support.
- Verification: a bench record for the head images linked from the PR, or the public decision; the documents' claims traced to a published measurement.

### F3 - MAJOR - Tests, Conformance - `sw/litex/milan_soc.py:1726,2111-2118,2235`; `hdl/milan/milan_datapath.sv:2563-2572`; `tb/verilator/milan_dp/Makefile:928-934`

**No simulation exercises the speed switch in the product's wiring. Planted defects that skip it pass every gate run.**

- Authority: issue #1032 acceptance 1 ("Each mutant that ... skips the speed switch, fails a test by name") and acceptance 2 (datapath simulation at 100 Mb/s). CONTRIBUTING.md section 3: every functional RTL change ships with a self-checking harness. AGENTS.md section 6, Tests: real integration wiring is tested where practical.
- What is tested: the mode machine alone (`test_milan_gmii_mii.py` S1, S2), the stages alone (G1 to M2), and the plane and observer on a converted chain with the mode static.
- What is not: `MilanMAC`'s use of them, and the datapath's own mode hold.
  - `gptp_txts_wrap.sv:366-369` ties `mode_rst` and `mode_reinit` to 0 and takes `mii` from a build parameter.
  - The split boot simulation models the link word with a stand-in (`boot_soc.py:81-89`), not `MilanMAC`.
  - No bench sets `GPTP_MII_SWITCH_P`, `GPTP_INGRESS_LAT_MII_NS_P` or `GPTP_EGRESS_LAT_MII_NS_P`. With the switch parameter at 0, `gptp_mii_w` is constant, so `gptp_mii_hold` cannot be observed.
- Probe, `receipts/probe-soc-wiring.log`: five defects, one at a time, each through four gates. All twenty results are rc 0.
  - the MAC's mode never driven from the mode machine;
  - the datapath's link not gated by the mode change;
  - the mode reset not reaching the PHY stage;
  - the observer's mode never synchronised;
  - the plane's shape never following the speed.
- Probe, `receipts/probe-mii-latency-pair-unapplied.log`: with the 100 Mb/s ingress and egress latencies never applied, the switching runs at both speeds still pass, 95 checks each. No bench gives that pair a value other than zero.
- `milan_dp/Makefile:928` says the link-reset leg takes the parameters the split export hands its datapath. It passes `REBOOT_MAC_MIN_MBPS_P=1000` and no switch. Builder gate 1f (`test_builder.py:18241`) holds the export to 100 and `GPTP_MII_SWITCH_P=1`.
- The PR body discloses that `milan_dp` runs at 1 Gb/s only. That is acceptance 2 unmet, not waived.
- Limit of this evidence: the full builder bank and `milan_dp` were outside this review's allowed runs. The claim rests on the gates listed and on the absence of any bench that names these signals.
- Impact: a change that leaves the MAC in GMII on a 100 Mb/s link, or shows the datapath a link while the transmit clock switches (scope 4: no frame at the wrong rate), reaches the bench with every simulation green.
- Required outcome: a self-checking simulation elaborates the product wiring across a published speed change in both directions, and each defect above fails it by name. The 100 Mb/s latency pair is exercised at a value that is not zero. The link-reset leg's parameters are the export's.
- Verification: the five planted defects and the unapplied pair each fail a named check.

### F4 - MAJOR - Docs, Tests - `review-evidence/labcompose-r1/author/receipts/INDEX.md`; PR #1036 body and comments

**The public evidence does not contain the receipts it cites.**

- Authority: AGENTS.md section 5 (reproducible evidence in a PR comment before review) and section 6, Docs: enough evidence for a cold reviewer.
- `INDEX.md` cites 36 distinct files under `logs/`. The archived tree has no `logs/` directory. It holds image receipts, 36 suite logs of the sweep at `da25ef15` and one netlist comparison.
- The receipts for these claims are therefore not public: the four firmware shards (919 of 919, 400 of 400, 742 invocations), the coverage ratchet, the builder, the split boot, the REBOOT simulation, the CPU budget and the 28 suites run at `edbb044a`.
- The PR body says "The results are in the self-test evidence comment". The PR has no such comment.
- Issue #1032 carries no takeover comment, no review-ready comment and no executor or reviewer.
- The final builds' signoff figures are in two summary files. Their four corner timing reports are not in the packet; `routed-r3` holds utilization only.
- What this review could confirm itself is in the table above. It did not rerun the mutation campaigns, the coverage ratchet, the builder, the split boot, the REBOOT simulation, the CPU budget or any image build.
- Required outcome: the cited logs, or an evidence comment with exact commands and results, are public for the reviewed head.
- Verification: every row of `INDEX.md` resolves to a published file.

### F5 - MINOR - Robustness, Tests, Docs - `sw/firmware/ctrl/plat/ctrl_plat_phy.c:235-246,395-397,448-450`; `ctrl_plat_phy.h:281-286`

**The readout and the poll both read register 10, whose fault bit clears on read. Each can take the fault the other needs.**

- Authority: IEEE 802.3 Table 40-3: bit 10.15 latches high and is cleared when register 10 is read. The test peer already models it (`phy_peer.hpp`, `fault_latches`).
- The header explains that the dump never reads BMSR because its link bit latches. It says nothing of register 10, which the dump reads at index 7.
- Probe A (`receipts/probe-plat.log`, baseline): a fault latches after a poll and a dump runs before the next poll. The dump clears the bit. The poll then counts no fault and flips no port type. Three checks fail.
- Probe B: the poll reads the fault first, the usual order. THE REASON then does not say `MSFAULT`. One check fails. P27 passes only because it sets the register again after the poll.
- Impact: each `milan_phy` asked while a fault is latched can cost THE PREFERENCE one flip. In the usual order the reason word names another cause while the `MSF` count rises. Both are in the path the issue asks for: "reports why when it cannot".
- Required outcome: a latched fault is seen once by THE PREFERENCE whichever reader comes first, the reason word agrees with the poll's count, and the header states the rule for every latching bit the dump reads.
- Verification: probes A and B pass (`scripts/probe_tests_gstat_latch.inc`), with a plant for each.

### F6 - MINOR - RTL - `hdl/milan/milan_datapath.sv:2563-2572`

**The plane's mode is derived a second time, from two inputs that cross domains through separate synchronisers.**

- `gptp_mii_r` samples `speed_sync` while `i_link_up` is high. The link bit crosses through a `MultiReg` in `milan_soc.py`; the speed crosses raw and is synchronised in `mac_speed_cdc`.
- A word published down carries speed 0. If the speed arrives one cycle before the link falls, the register latches MII and holds it through the link-down. The block's own comment says the opposite.
- The same skew at link-up gives one cycle of the wrong shape.
- This is by inspection. It was not reproduced. With today's 100 and 50 MHz clocks the two are probably captured on one edge, so the effect is latent. `milan_cd` is a parameter.
- The MAC already holds the mode in force (`MilanMACMode.mii`). The observer takes that level; the plane re-derives it. Two sources state one fact.
- Required outcome: the plane's mode comes from one source, coherent with the link it qualifies, in any clock relation the SoC permits.
- Verification: a bench that skews the two inputs by one cycle each way and holds the mode through a link-down.

### F7 - MINOR - RTL, Docs - `hdl/ieee8021as/gptp_plane/KL_gptp_gmii_launch.sv:154-161`

**The new `mii_i` port sits inside `eth_rst_n`'s documentation comment.**

- `eth_rst_n`'s comment ended with three continuation lines. The new port and its comment were inserted before them. Those lines, on the reset that clears the transmit side, now follow `mii_i`.
- Impact: a reader, and any tool that reads `//!` port comments, attributes the reset's contract to the mode input.
- Required outcome: each port's comment is whole and beside its own port.
- Verification: read the port list; `scripts/measure_naming.py --check` stays green.

### F8 - MINOR - Conformance, Docs - issue #891 acceptance 3; `sw/firmware/ctrl/aecp/README.md:53-64`

**The PR states that #891's third criterion does not hold, and still closes #891.**

- The criterion says the all-fabric image is unaffected. The README and the PR body say the processor also keeps 14 bits (`KL_pp_rx_validator.sv:452`, confirmed at the pinned revision) and that the fix is "the processor's, under its own issue".
- No such issue was found in the processor's repository. No comment on #891 amends the criterion.
- The firmware fix itself is correct. Both plants are caught (`receipts/probe-aecp-header.log`). Criteria 1 and 2 hold.
- Authority: AGENTS.md section 4: a wrong criterion is changed publicly, and newly found work becomes a public issue.
- Required outcome: the processor defect has a public issue, and #891's criterion is amended publicly or the issue stays open.
- Verification: the issue link in the README; the decision on #891.

### F9 - MINOR - Tests - `sw/litex/test_milan_gmii_mii.py:216-286`

**Two check names are each printed by two different checks, and the function that holds them is hard to read.**

- `receipts/gmii-mii.log` prints "S2 a word published down keeps the mode" twice and "S2 a link up at the mode in force passes at once" twice. A failure line cannot say which check failed. Acceptance 1 relies on names.
- `s1_s2` grades two scenarios in 70 lines. It reads a four-field trace by position (`r[0]` to `r[3]`) throughout, and passes its marks out of the stimulus as attributes set on the bench object.
- Authority: owner rule of 2026-11-29: clear names, one purpose per function, readable over short.
- Required outcome: every check name is unique in a run, and the trace is read by field name.
- Verification: the run's check names have no duplicate; the eight plants still fail by name.

### F10 - MINOR - Robustness - `sw/firmware/ctrl/plat/ctrl_plat_console.c:148-166`; `sw/firmware/ctrl/plat/ctrl_plat.c:419-428`

**`milan_phy` is matched by prefix, handed to a hook that ignores the line, and a refused line is counted as a command.**

- The console sends every line that starts with `milan_phy` to the hook. The hook discards `line` (`(void)line`) and answers `?` unless the length is 9.
- So `milan_phy x` prints `?` and increments `commands`. Every other refused line increments `refused` (K7 holds that for the unhooked case).
- The hook's `line` parameter has no reader. The prefix match and the length test together are an exact match written in two files.
- Authority: owner rule of 2026-11-29: no dead code, no clever tricks.
- Required outcome: a refused line is counted as refused, and the interface carries no parameter that nothing reads.
- Verification: L8 also asserts the counters for `milan_phy x`.

### F11 - MINOR - Docs - `sw/litex/test_milan_gmii_mii.py`; `sw/litex/milan_gmii_mii.py:3-21`; `docs/`

**The new stage test and the mode switch's architecture are documented in no page.**

- No Markdown file names `test_milan_gmii_mii.py`. Its sibling LiteX tests are in `docs/testing/TESTING.md` and `docs/testing/CI_WORKFLOWS.md`.
- No Markdown file describes the transmit clock select, the three-phase reset window, or the two constraints that come with it. They are stated only in docstrings and in source comments. `GPTP_PLANE.md` covers the plane's side alone.
- The module header does not say how the module is tested.
- Authority: owner rule of 2026-11-29: every committed script is documented in the repository's docs; each module header says how to run or test it. AGENTS.md section 5: authoritative documentation follows an architecture change.
- Required outcome: the test is in the testing index, and one design page states the mode switch, its reset order and its constraints.
- Verification: `scripts/docs_inventory.py --check` and `scripts/check_doc_style.py` green with the new text.

## Residue

- **R1 - RESIDUE - `sw/firmware/ctrl/test/test_plat_phy.cpp:99-127`.** The header index lists P27, P29, P28, P30, P31, P32, P34, P33. Fix: move the P28 entry above P29 and the P33 entry above P34.
- **R2 - RESIDUE - `sw/litex/ctrl_memory.py`, the four added reason lines ending "owed to the hybrid XIP lane's issue".** A lane is named in new source text. Fix: write "owed to hybrid XIP work (#665 decision D3)", as line 242 of the same file already does.

## Suggestions

- **S1 - SUGGESTION - `docs/integration/BUILDING.md:183`.** The platform line gives 100 Mb/s without a placement. `STRICTER_READINGS.md` says the all-fabric release firmware still advertises 1000BASE-T alone. One clause would join them.
- **S2 - SUGGESTION - `sw/builder/model_id_ledger.py`, `main`.** A `Refusal` raised while building the rows leaves as a traceback. `--write` already prints `REFUSED`. The gate could do the same.
- **S3 - SUGGESTION - `sw/litex/milan_soc.py:1797-1814`.** Under MII the transmit clock reaches its select through fabric routing, and no constraint relates TXD to TX_CLK at the pads. A recorded insertion delay or an output delay constraint would make the 15 ns setup of IEEE 802.3 22.3.1 a checked figure.

## Checked and found sound

- The PHY poll's resolution logic, read against IEEE 802.3 22.2.4, 28.2.4.1.3, Annex 28B.3 and 40.5.1: register 4 and 9 writes, the port-type preference, THE OUTCOME at both advertisements, THE FULL DUPLEX RULE. Four reviewer mutants fail named tests.
- SRP's rate follows the published word before SRP can act on the new link: THE STEP is the last act of a pass (`ctrl_loop.c:371-376`), and `link_rate` runs before the next pass.
- The mode machine's three phases, the reset reach (`mode_rst` on both Ethernet sides, `mode_reinit` on both sys sides), and the PHY chip's own reset left untouched by a mode change.
- The clock constraints: one period per pad clock, the exclusive group for the two transmit-domain clocks, and the MultiReg rule for a register that sees both.
- The observer and plane arithmetic at the MII shape, held by the bias checks at both speeds.
- #891: the dispatch mask, the probe reply and the mask at `aecp.c:373` are 15-bit; no `0x3fff` or `0xbfff` remains in the firmware.
- #981: the masks of gate 40 against IEEE 1722.1-2021 descriptor offsets; the ledger, the table and the retired and reserved lists.
- Commit form: 35 one-line messages, no trailer.
- Final image receipts agree with the PR's figures: WNS +0.196 and +0.198 ns, WHS +0.036 ns, 45,621 / 53,415 and 32,744 / 42,840 LUT / FF.

## Reviewer-owned ledger

| Lens | State | Examined artifacts | Covering round | Exact head |
|---|---|---|---|---|
| Conformance | UNCLEAN (F2, F3, F8) | Issues #1032, #891, #981 against the diff; `ctrl_plat_phy.c`, `ctrl_plat_phy.h`, `ctrl_plat.c:573-583`, `aecp.c:351-353,472`, `model_id_ledger.py`, `STRICTER_READINGS.md` | none: applied by R978-1, not clean | `2427d7d7171e8ba8e1e0b06f9f8ba58a3b9fd6de` |
| RTL | UNCLEAN (F6, F7) | `KL_gptp_gmii_launch.sv`, `KL_gptp_shadow.sv`, `KL_gptp_txret.sv`, `milan_datapath.sv:104-116,1865-1872,2551-2572,9310-9320`, `milan_gmii_mii.py`, `milan_soc.py` diff, `clock_constraints.py`, `clock_constraints.tcl` | none: applied by R978-1, not clean | same |
| Robustness | UNCLEAN (F5, F10) | `ctrl_plat_phy.c` (unacknowledged reads, dropped writes, forced modes, the readout), `ctrl_plat_console.c:148-166`, `ctrl_plat.c:377-455`, `MilanMACMode`, `phy_peer.hpp` | none: applied by R978-1, not clean | same |
| Tests | UNCLEAN (F1, F3, F4, F5, F9) | `test_plat_phy.cpp`, `test_plat_boot.cpp`, `test_plat.cpp`, `test_aecp.cpp`, `plat_mutants.py`, `aecp_header_mutants.py`, `test_milan_gmii_mii.py`, `gptp_txts` Makefile, wrap and `mutants.py`, `ci_scope.py`; the runs in the table above | none: applied by R978-1, not clean | same |
| Docs | UNCLEAN (F1, F2, F4, F5, F7, F8, F11) | `GPTP_PLANE.md:419-446`, `STRICTER_READINGS.md`, `REGISTER_MAP.md`, `PP_DESCRIPTOR_OWNERSHIP.md`, `ENDSTATION_BUILDER.md`, `SPLIT_CONTROL_MEMORY.md`, `CHANGELOG.md`, the plat and aecp READMEs, `TESTING.md`, the PR body, the archived packet | none: applied by R978-1, not clean | same |

All five lenses were applied in this round. None is covered clean by it.

## Real limits

- No hardware was used. Nothing here is bench proof. Physical calibration was not run.
- Not run by this review: the firmware mutation campaigns, the coverage ratchet, the builder bank, `milan_dp`, the split boot and REBOOT simulations, the CPU budget, Yosys, any Vivado build. For these the only evidence is the author's, and F4 says what of it is public.
- F3's claim rests on four gates and on source search, not on the full bank.
- F2's arithmetic uses the PR's published figures only.
- F6 is by inspection.
- Hosted contexts were inspected, not accepted. Executed jobs and skipped contexts are told apart in F1.
- IEEE clause readings are from the clauses as the tree cites them and from the reviewer's knowledge of the standards; no standards text was opened.
- The `external` submodule was not initialised in the clone as handed over. The five submodules the PR names match their gitlinks.
- Published receipts have local paths replaced by `$PACKET`, `$CLONE`, `$HOME` and `$TOOLS`. Nothing else in them was changed.

## Pending manager duties

- Hosted and local-replica acceptance at the head that answers F1.
- The current-dev merge candidate and its builder and native banks, at the merge turn.
- Publication of the author's logs (F4) and of the rulings the PR cites (F2).
- The bench requalification on the head images, and the decision on what `Closes` may name (F2, F8).
- The residue checklist: R1 and R2.
- A second review round at the corrected head. This round's verdict does not cover later commits.

## Receipts

`MANIFEST.sha256` lists every published file. `scripts/reproduce.sh` reruns the checks and probes on disposable copies.

R978-1 FINISHED
