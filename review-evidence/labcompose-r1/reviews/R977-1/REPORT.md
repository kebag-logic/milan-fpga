[R977] NEGATIVE - exact head 2427d7d7171e8ba8e1e0b06f9f8ba58a3b9fd6de

# R977-1: internal cleared-context review of PR #1036 (issue #1032, with #891 and #981)

- Head `2427d7d7171e8ba8e1e0b06f9f8ba58a3b9fd6de`, tree `5b8f04d2c4c39b2241ba83c5d03b2f3473257487`.
- Delta reviewed: `287bf06fd940cfafd5199f67ca925ea182d9aa63..2427d7d7`, 37 commits, 69 files, two merges (`03edf9d9` #1032 lane, `fae70a90` #891/#981 lane).
- Role: internal reviewer, cleared context, own detached clone. No source edit, commit, push or GitHub write was made.

## Verdict summary

The #1032 firmware, the GMII/MII stage and the plane's egress switch are carefully built and well planted.

- Plants: the stage self-test catches 8 of 8, the switch suite's three switch controls were confirmed, and my five independent firmware and LiteX probes on the readout and mode paths were caught.

Two acceptance-relevant parts of the change have no test that can fail, and a reviewer's probe shows each one survives:

- **F1:** the receive-side and datapath halves of the speed switch;
- **F2:** the gateware-to-firmware chain that turns 100BASE-TX on at all.

**F3:** the PR closes #891 with that issue's third acceptance criterion reported false and no public decision or follow-up issue.

Further MINOR findings cover the public decision record, a misattributed tracking issue, a stale harness and readability. Every lens has at least one open MINOR or worse, so the verdict is NEGATIVE.

No prior review findings exist on this PR. At this head the PR carries one comment, the review-start notice, and no review objects; issue #1032 carries no comments. So there is nothing to resolve or retain from earlier rounds.

## Scope reconstructed (issue #1032, frozen acceptance)

1. A pin-level Clause 22 peer test resolves 1000BASE-T, 100BASE-TX and no common mode. Each mutant that drops an advertisement bit, or skips the speed switch, fails a test by name.
2. Datapath simulation passes at 100 Mb/s and at 1 Gb/s.
3. Bench: links through the inline tap and the direct cable; enumerates, syncs gPTP and streams at the resolved speed.
4. The routed image meets every timing floor; the area change is recorded.
5. The docs state the supported speeds; the stricter-reading page drops the 1000BASE-T-only entry.

Scope items 3 and 4 also require these to follow the resolved speed, without a reboot and with no frame at the wrong rate:

- the gPTP latency constants;
- the CBS port rate;
- SRP admission;
- the AVB_INTERFACE state.

## Findings

### F1 - MAJOR - Tests, RTL, Conformance, Robustness

**The speed switch's receive-side and datapath RTL has no executing test.**

Locations:

- `hdl/milan/milan_datapath.sv:2568-2572` (`gptp_mii_hold`, the plane's shape held across a published link-down);
- `hdl/milan/milan_datapath.sv:1870` (the `GPTP_LAT` pair in force);
- `hdl/ieee8021as/gptp_plane/KL_gptp_shadow.sv:399` (the ingress correction under MII).

Authority:

- CONTRIBUTING section 3: every functional RTL change ships with a self-checking Verilator harness.
- AGENTS section 6 Tests: each test can fail for the defect it claims to detect.
- #1032 acceptance 2 (datapath simulation at 100 Mb/s) and scope item 3 (the gPTP ingress and egress constants follow the resolved speed).

Evidence:

- `receipts/static-evidence.txt`: no harness elaborates `milan_datapath` with `GPTP_MII_SWITCH_P`, so `gptp_mii_w` is the constant 0 in every datapath build, and the hold register and the pair select are unobservable.
- `gptp_shadow_wrap.sv:288,583` ties `mii_i` to 0.
- `gptp_txts` drives `mii_i` from a static parameter, with both ingress constants at their default 0.
- Reviewer probe: forcing the shadow's ingress correction to the 1 Gb/s constant at any speed (`receipts/probe-shadow-ingress-unswitched.log`) leaves `make run-switch` at 95 of 95 checks in all three runs (1 Gb/s; 100 Mb/s at both MAC clocks). The probe SURVIVED.
- The PR's own limitations section confirms `milan_dp` runs at 1 Gb/s only. The `linkreset` harness, which claims the SoC export's parameters, omits the switch (F6).

Impact:

- The shipping image carries 656/219 ns at 1 Gb/s and 0/0 at 100 Mb/s. With the select regressed, every 100 Mb/s ingress timestamp is wrong by 656 ns and every gate stays green.
- The same holds for `GPTP_LAT` publishing the 1 Gb/s pair at 100 Mb/s.
- It also holds for the plane's shape not being held across a link-down, which commit `9406c11e` exists to provide.

Required outcome:

- A self-checking harness elaborates the datapath (or the shadow plus the datapath's hold) with the switch armed and distinct, nonzero GMII and MII latency pairs.
- It drives a link sequence (1 Gb/s up, down, 100 Mb/s up, down, 1 Gb/s up) and checks `GPTP_LAT`, the ingress-corrected arrival time and the shape held while down.
- Plants for each fail it by name: the select inverted, and the hold removed or unconditional.

Verification: the harness passes at the fixed head, and each plant fails its named check.

### F2 - MAJOR - Tests, Conformance, Robustness

**The chain that enables 100BASE-TX in the shipping split image is untested.**

The chain:

- `sw/litex/milan_soc.py:4003` `add_constant("MILAN_MAC_100M")`;
- through `csr.csv` to `sw/firmware/ctrl/plat/ctrl_plat_gen.py:64,160` (`MAC_100 = "milan_mac_100m"`, `CTRL_PLAT_MAC_100`);
- to `sw/firmware/ctrl/plat/ctrl_plat_main.c:26` (the bus's `mac_100`).

Authority:

- #1032 acceptance 1: each mutant that drops an advertisement bit fails a test by name.
- CODE_QUALITY Rule 3: a production fact has one definition, and derived copies are checked for drift. Here two spellings of one constant have no drift check.
- AGENTS section 6 Robustness: feature-disabled and configuration-dependent behaviour.

Evidence:

- The bus-map fixture `sw/firmware/ctrl/test/ctrl_plat_csr.csv` has no such row.
- `plat_arms.map_run` (`plat_arms.py:252`) parses only `0x` values, and `CTRL_PLAT_MAC_100` is emitted as `1u`/`0u` (`receipts/static-evidence.txt`).
- Every PHY test sets `mac_100` in the bus directly.
- Reviewer probes (`receipts/fw-mutants.log`), each graded by plat, platboot1, platboot2, platmap and platrv32:
  - `gen-mac100-constant-misnamed` (the generator looks for `milan_mac_100x`): SURVIVED, all five arms PASS.
  - `main-mac100-dropped` (the image passes `0u`): SURVIVED, all five arms PASS.

Impact: a one-token slip in any of three files makes the shipping image advertise 1000BASE-T alone again. That is #1032's headline behaviour off, and the tap case gets no link, as before #1032, with every gate green.

Required outcome:

- A test runs the generator's map on a `csr.csv` with and without the constant and checks `CTRL_PLAT_MAC_100`.
- The constant's name has one definition, or a drift check ties the SoC's spelling to the generator's.
- The image's bus wiring of `CTRL_PLAT_MAC_100` is covered.
- Both reviewer plants fail by name.

Verification: rerun `scripts/fw_mutants.py` (this packet). Both probes CAUGHT.

### F3 - MAJOR - Conformance, Docs

**The PR closes #891 with #891's acceptance criterion 3 contradicted, and no public decision or follow-up issue exists.**

Locations:

- the PR body (`Closes #891`, and "#891's third acceptance criterion does not hold");
- `sw/firmware/ctrl/aecp/README.md:60-64` ("that difference is the processor's to fix");
- `CHANGELOG.md:96-97` ("Its fix is owed separately").

Authority:

- #891 acceptance 3: "The all-fabric image is unaffected, because the processor decodes its own header."
- AGENTS section 2: a conflict between Issue and implementation is published and marked as needing a decision.
- AGENTS section 4: newly discovered work becomes another public Issue.
- AGENTS section 7: all acceptance criteria met, and a finding moved to another Issue is not resolved.

Evidence:

- I confirmed `protocol-processor/hdl/packet_engine/KL_pp_rx_validator.sv:452` at the pin `801ef228`: `opcode_r[15:8] <= {2'b00, rx_data_i[5:0]}`, with bit 14 kept as `cr_r`. The criterion is false.
- #891 has 0 comments. No issue number is cited for the processor fix.

Impact: merging auto-closes #891 while its acceptance is unmet. The all-fabric image's 14-bit decode then has no open tracking item.

Required outcome: either of the following.

- A public maintainer decision on #891 amends or waives criterion 3, and an issue for the processor's decode is filed and linked from the README, the CHANGELOG and the PR.
- Or the PR relates to #891 instead of closing it.

Verification: the links resolve, and #891's state matches the decision.

### F4 - MINOR - Docs, Conformance

**The rulings and decisions this lane relies on are not public, and the evidence comment the PR body cites does not exist.**

Where they are cited:

- the PR body: rulings (A), (B) and (C), "owner-delegated, 2026-11-29", and "the manager's decisions of 2026-11-30";
- `docs/design/SPLIT_CONTROL_MEMORY.md:3072` (ruling (A));
- `tb/verilator/ctrl_service_budget/egress_ledger.py:88,95`;
- `sw/litex/ctrl_memory.py:401`;
- the PR body's "The results are in the self-test evidence comment".

Authority:

- AGENTS section 1: project state public to both agents.
- AGENTS section 2: a cold reviewer reconstructs the task from GitHub and the repository alone.
- AGENTS section 4: acceptance frozen, changes requested publicly.
- AGENTS section 5: the TAKEN and REVIEW READY comments.

Evidence:

- #1032 has 0 comments, and the PR has only the review-start notice.
- #1005's one recent comment applies ruling (A) but does not record the ruling or its authority.
- A comment search found no record of (B) or (C).
- The three earlier restatements in the same section (`SPLIT_CONTROL_MEMORY.md:3066-3068`) each link their ruling's comment; the new one does not.
- Ruling (C) waives part of acceptance 3 at 100 Mb/s (gPTP does not sync through the tap).
- Ruling (B) accepts an area band excess.

Impact: two frozen-acceptance departures and a ledger restatement rest on decisions no cold reviewer can verify or cite.

Required outcome: rulings (A), (B) and (C) and the 2026-11-30 decisions are published, with their authority, on #1032 (and (A) on #1005). The cited sites link them. The REVIEW READY / self-test evidence comment is posted or the reference is corrected.

Verification: each citation resolves to a public comment.

### F5 - MINOR - Docs, Conformance

**The AX7101's uncalibrated 100 Mb/s gPTP is tracked against an issue whose scope does not cover it.**

Locations:

- `docs/design/GPTP_PLANE.md:439`;
- `docs/reference/STRICTER_READINGS.md:57`;
- `CHANGELOG.md:109`;
- the PR's "Known limitations".

All of them cite "(#583)".

Authority: #583 is "Arty A7 support: restore or retire the Arty configurations". Its carried item reads "When the Arty configurations are restored, calibrate the gPTP plane's ingress and egress latency at 100 Mb/s on the MII port."

Impact: the open work that ruling (C) leaves, the AX7101's 100 Mb/s latency pair and asCapable without a tap, has no tracking item. It closes or stalls with the Arty's fate.

Required outcome: an issue that tracks the AX7101's 100 Mb/s calibration and the no-tap asCapable demonstration, cited at these sites.

Verification: the citations name it.

### F6 - MINOR - Tests, Docs

**The `linkreset` harness's stated shipping parameters went stale with #1032.**

Location: `tb/verilator/milan_dp/Makefile:927-934`. The comment says "Each shape takes the parameters the split SoC's export hands its milan_datapath instance". The build passes `-GREBOOT_MAC_MIN_MBPS_P=1000` and no `GPTP_MII_SWITCH_P`.

Authority: at this head the export hands the AX7101 `REBOOT_MAC_MIN_MBPS_P=100` and `GPTP_MII_SWITCH_P=1` (`sw/builder/test_builder.py:18241`, gate 1f; `sw/litex/milan_soc.py:1502,1513,2315`).

Impact: the harness, described as the product shape, runs a non-product REBOOT drain bound and the unswitched plane.

Required outcome: the parameters follow the export (derived, or updated with the comment), or the comment states the departure.

Verification: the build line matches gate 1f's stated parameters.

### F7 - MINOR - RTL, Docs

**The new firmware has unexplained magic values.** The owner's pristine-code rule of 2026-11-29 applies.

Locations:

- `sw/firmware/ctrl/plat/ctrl_plat_phy.c:459`: `0x3000u`, the local and remote receiver status bits 10.13 and 10.12.
- `sw/firmware/ctrl/plat/ctrl_plat_phy.c:446`: `& 1u`, ANER 6.0.
- `sw/firmware/ctrl/plat/ctrl_plat_phy.c:395-397`: `ctrl_plat_phy_dump_regs` mixes named registers with raw `3u, 6u, 16u, 17u, 19u, 24u, 27u, 31u`.
- `sw/firmware/ctrl/plat/ctrl_plat.c:424`: `len != 9u`, the length of `milan_phy`.
- `sw/firmware/ctrl/plat/ctrl_plat.c:449`: `k == 7u`. The line break after the dump's GSTAT entry duplicates `ctrl_plat_phy.c`'s private `DUMP_GSTAT`.
- `sw/firmware/ctrl/plat/ctrl_plat.c:580`: `& 3u`, the speed field mask.

Authority: CODE_QUALITY Rule 3 ("Unexplained magic values are forbidden... Name constants with their units, and cite the standard or register map"), and the owner's rule that code be pristine with no cognitive load.

Impact: a reader must reconstruct register bit meanings and a layout coupling across two files. The `k == 7u` coupling breaks silently if the dump order changes.

Required outcome: named constants, with their clause, for each value; the readout's line break derived from one shared definition.

Verification: the values are named, and the readout tests (L8) still pass.

### F8 - MINOR - RTL, Docs

**An elaboration refusal names the wrong value under `MII_SWITCH_P`.**

Location: `hdl/ieee8021as/gptp_plane/KL_gptp_gmii_launch.sv:225-228`. The guard tests `2 * TXTS_DELTA_EXP_P` when `MII_SWITCH_P` is set. The `$error` still prints `TXTS_DELTA_EXP_P` and says it "cannot carry TXTS_DELTA_EXP_P below its saturation value".

Authority: CODE_QUALITY Rule 6 (fail fast and encode invariants) and the pristine rule.

Impact: a refused switching build reports an expected distance that fits the width, which sends the reader the wrong way.

Required outcome: under `MII_SWITCH_P` the message states the doubled MII expected distance it refused.

Verification: read the message. Optionally, elaborate with `TXTS_DELTA_W_P` too narrow for the doubled value.

### R1 - RESIDUE

**A lane is named in a source comment** (owner comment rule of 2026-10-15).

Location: `scripts/ci_litex_legs.py:42`, "measured locally (4.3 s on the lane's host)".

Exact fix: "measured locally (4.3 s)".

### R2 - RESIDUE

**New source text names a lane instead of an issue.**

Locations:

- `sw/litex/ctrl_memory.py:395-404`: the delta's new 65.5 and 66.0 rows add "owed to the hybrid XIP lane's issue" (twice) and "the manager's decisions of 2026-11-30".
- The 61.5 row's new text adds the same lane phrase.

Exact fix: name the hybrid XIP issue by number, and the decisions by their public link (see F4). The existing instances are #746's.

### S1 - SUGGESTION - RTL

**The clock-group form.** `sw/litex/milan_soc.py:1804` declares RXC and TXC `-logically_exclusive`.

Under MII both clocks run at once: RX registers sit on RXC and TX registers on TXC. Only the BUFGCTRL output's two copies are truly exclusive. The STA cut is the same as `-asynchronous`, so no path is timed differently.

The comment's claim that "no path runs from one to the other" has no gate behind it. The `report_clock_interaction` the build writes could be checked for it.

### S2 - SUGGESTION - RTL, Robustness

**MII transmit timing is not constrained.** With TXC reaching the select through fabric routing (`milan_soc.py:1806-1814`), MII transmit timing against TX_CLK (IEEE 802.3 22.3.1, TXD valid 0 to 25 ns after the edge) is placement-dependent and not checked by STA. IOB packing bounds only the flop-to-pad part. The 40 ns period leaves wide margin, and the bench requalification is the check. An output-delay constraint would make it an STA result.

### S3 - SUGGESTION - Robustness

**The poll does not cross-check the PHY's own speed.** The poll resolves the speed from the pages alone (`ctrl_plat_phy.c:323-352`). The dump already reads the RTL8211E's PHYSR (register 17), but nothing cross-checks the PHY's own resolved speed against the published one, for example after a vendor downshift. A mismatch would be published as the page's speed.

## What was applied and found sound, per lens

These are checks that produced no finding. They do not clear a lens, since each lens has an open item above.

### Conformance

- Annex 28B.3 priority: 1000BASE-T through GSTAT and GCTRL (40.5.1.1), then the base page. See `ctrl_plat_phy.c:323-352`.
- Register 4 carries 100BASE-TX full duplex only under THE SPEEDS. Register 9 keeps manual 9.12 and 9.11 and writes the port type (Table 40-3). See `ctrl_plat_phy.c:186-193`.
- Half duplex and 10 Mb/s are never published up on a PHY the advertisement is for (THE FULL DUPLEX RULE, `:363-371`; IEEE 802.1BA 6.5 d).
- SRP admission follows the published speed (`ctrl_plat.c:573-583`, L7).
- The CBS port rate follows `MAC_STATUS` speed through `is_1g` (`milan_datapath.sv:10015`; REGISTER_MAP's `MAC_CTRL[5]` rule).
- Acceptance 5 is met: `STRICTER_READINGS.md` "Link speed", `BUILDING.md`, `REGISTER_MAP.md`.
- #891's 15-bit decode at `aecp.c` is per 9.2.1.1.6.

### RTL

- `KL_gptp_txret.sv:298-326`: the MII correction is `(2*EXP + OBS_LAT_E + 1) * 40 + CDC * DP + DP/2`. The reconstruction guard is sized on the larger of the two shapes. `g_refuse_switch` limits the switch to the 8 ns GMII shape.
- A shape skew between the observer's `obs_mii` (MultiReg into `maceth_tx`) and the plane's `gptp_mii_r` (`axis_clk`) yields a refused distance, never a wrong time. The measured distance self-identifies the shape (`KL_gptp_txret.sv:635-648`).
- `MilanMACMode` (`milan_gmii_mii.py`): the clock switches strictly inside the Ethernet reset. The eth side is released before the sys side. `link_up_o` is gated on the mode in force. The mode-change reset does not reach the PHY's hardware reset pin.
- The MII TX nibble order is low first, with ready on the high nibble. MII RX reuses LiteEth's MII receiver on the capture registers.

### Robustness

- With no PHY, `milan_phy` answers at once (L9).
- A dump always completes on a found PHY: a silent PHY reads as -1 and never blocks.
- A re-target during a mode change is taken at the next idle count.
- A word published down keeps the mode (S2).
- An unacknowledged read publishes down.
- The fault counter saturates.

### Tests

- The platform, boot and PHY arms pass at head: plat 17, platboot1 76, platboot2 77, platmap and platrv32 pass.
- The stage test passes, and its self-test catches 0 missed of 8.
- `gptp_txts run-switch` passes 95 of 95 at 1 Gb/s and at 100 Mb/s at both MAC clocks.
- Five independent reviewer probes were CAUGHT by name: TRAINING reading one receiver, the dump misaddressing ANER, the readout's line break moved, `link_up_o` gated on the count alone, and the MII nibble phase free-running.

### Docs

These gates pass at head:

| Gate | Result |
|---|---|
| `docs_check` | 0 findings |
| `docs_inventory --check` | fresh |
| `check_doc_style` | OK |
| `check_em_dash --base 287bf06f` | 0 findings over 176 added lines |
| `check_gptp_docs` | OK |
| `check_py_idiom` | 0 |
| `measure_naming --check` | 95 of 95 recorded |
| `lint_rtl --check` | 89 of 89 |
| `model_id_ledger --selftest` | 0 findings over 5 configs |

## Reviewer-owned lens ledger

| Lens | CLEAN/UNCLEAN | Examined artifacts (at the head) | Covering round | Exact head |
|---|---|---|---|---|
| Conformance | UNCLEAN (F1, F2, F3, F4, F5) | #1032 body (scope, acceptance); #891, #981, #583, #1005 bodies and comments; the PR body; `ctrl_plat_phy.c/.h`, `ctrl_plat.c:573-583`, `aecp.c`, `milan_datapath.sv:1870,2568,10015`; `STRICTER_READINGS.md` Link speed; `KL_pp_rx_validator.sv:452` | R977-1 | `2427d7d7171e8ba8e1e0b06f9f8ba58a3b9fd6de` |
| RTL | UNCLEAN (F1, F7, F8) | `KL_gptp_gmii_launch.sv`, `KL_gptp_shadow.sv`, `KL_gptp_txret.sv`, `milan_datapath.sv` diff; `milan_gmii_mii.py`; `milan_soc.py` MilanMAC diff; `clock_constraints.py/.tcl`; `ctrl_plat_phy.c`, `ctrl_plat.c`, `ctrl_plat_console.c`; `receipts/gate-lint_rtl.log` | R977-1 | `2427d7d7171e8ba8e1e0b06f9f8ba58a3b9fd6de` |
| Robustness | UNCLEAN (F1, F2) | the PHY poll (`ctrl_plat_phy.c:178-379`), the dump and THE REASON (`:395-486`), the console hook (`ctrl_plat.c:377-455`); `MilanMACMode`; the CDC of `mii` into each domain; `receipts/fw-mutants.log`, `receipts/litex-mutants.log` | R977-1 | `2427d7d7171e8ba8e1e0b06f9f8ba58a3b9fd6de` |
| Tests | UNCLEAN (F1, F2, F6) | `test_plat_phy.cpp` (P1 to P36), `test_plat.cpp`, `test_plat_boot.cpp`, `plat_mutants.py`, `phy_peer.hpp`; `test_milan_gmii_mii.py`; `gptp_txts` Makefile, wrap, mutants; `gptp_shadow` wrap; `milan_dp/Makefile:927-934`; this packet's runs and probes | R977-1 | `2427d7d7171e8ba8e1e0b06f9f8ba58a3b9fd6de` |
| Docs | UNCLEAN (F3, F4, F5, F6, F7, F8; R1 and R2 are residue only) | `GPTP_PLANE.md` "One bus at both speeds", `STRICTER_READINGS.md`, `REGISTER_MAP.md`, `REBOOT_RESET.md`, `BUILDING.md`, `TESTING.md`, `SPLIT_CONTROL_MEMORY.md` section 13, `PP_DESCRIPTOR_OWNERSHIP.md`, `CHANGELOG.md`, `sw/firmware/ctrl/plat/README.md`, `aecp/README.md`; the new script headers (`model_id_ledger.py`, `test_milan_gmii_mii.py`, `milan_gmii_mii.py`); docs gates under `receipts/gate-*` | R977-1 | `2427d7d7171e8ba8e1e0b06f9f8ba58a3b9fd6de` |

## Executed evidence (this packet)

All of this ran in this round at the exact head, in the clone or in disposable copies under `scratch/`.

| Receipt | Command | Result |
|---|---|---|
| `receipts/fw-head/*.log`, `receipts/fw-head-arms.log` | `scripts/plat_arms_run.py` at head | plat, platboot1, platboot2, platmap, platrv32 PASS |
| `receipts/fw-mutants.log`, `receipts/fw-mutants/` | `scripts/fw_mutants.py` | 3 CAUGHT, 2 SURVIVED (F2) |
| `receipts/litex-mutants.log`, `receipts/litex-mutants/` | `scripts/litex_mutants.py` (via `scripts/litex_python.sh`) | 2 of 2 CAUGHT |
| `receipts/test-milan-gmii-mii-selftest.log` | `test_milan_gmii_mii.py --self-test` | rc 0; 0 missed of 8 |
| `receipts/gptp-txts-run-switch.log` | `make -f Makefile -f scripts/vflags_jobs.mk run-switch` (Verilator 5.050 rev v5.050, identity checked) | rc 0; 95/95 in each of three runs |
| `receipts/probe-shadow-ingress-unswitched.log` | the same, with `KL_gptp_shadow.sv:399` planted to `64'(INGRESS_LAT_NS_P)` | rc 0, 95/95 in each run: SURVIVED (F1) |
| `receipts/static-evidence.txt` | `git grep` at head | F1 and F2 static basis |
| `receipts/gate-*.log/.rc` | the docs and lint gates listed above | rc 0, except `gen_register_reference --check`: REFUSED, its package is not installed here (NOT RUN) |
| `receipts/soc-export-1x1.log` | a SoC export to read `csr.csv` | NOT RUN to completion: it needs the builder's entity-gen directory |
| `receipts/restore-verify.txt` | restoration check | see below |

### Restoration

- After the in-clone probe and builds, the build outputs were removed.
- `HEAD`, the HEAD tree and the index tree are `5b8f04d2`.
- `diff-index` is clean, and status is empty, including ignored files.
- No assume-unchanged or skip-worktree flags are set.
- Every tracked blob hash and mode matches.
- The five required gitlinks match: `gptp-processor`, `protocol-processor`, `third_party/lwSRP`, `third_party/tsn-c-stack`, `third_party/verilog-axis`.

## Real limits of this round

- No full banks were run: firmware shards and campaigns, `fw_coverage`, the Verilator sweep, Yosys, xvlog, `milan_dp`, the builder, the CPU budget. For those gates the source-head execution evidence is the author's published receipts (`review-evidence/labcompose-r1/author/receipts/INDEX.md` at `6ee91fb6`), which I read but did not reproduce.
- No manager source bank exists at this head, and none is inferred.
- Image timing and area: I read the two final build receipts. 8x8/1if WNS is +0.196 and WHS +0.036; 1x1/1if WNS is +0.198 and WHS +0.036. Both pass the identity gate. I did not rebuild them.
- The register-reference generator check was not run, because its package is absent here.
- The SoC export probe that would have shown `milan_mac_100m` in the head's `csr.csv` did not complete. F2 is a missing-test finding either way.
- Physical calibration was NOT RUN. The bench table in the PR is from the #1032 lane's earlier image (`7a14c456`), not from these images. Field skips are not hardware proof.

## Pending manager duties

- Hosted/act acceptance at the exact head. Distinguish executed jobs from skipped contexts.
- The current-dev merge candidate's builder and native banks: source base `287bf06f`, live dev `c4c59cfd`.
- The bench requalification of acceptance 3 on the final images.
- The pending `gptp-processor` pin move the PR says it waits for (FPGA-gPTP#116), and the rerun of the gates its delta touches.
- Carry R1 and R2 to the residue checklist.

R977-1 FINISHED
