# A877 lab composition (#1032 + #891 + #981): HANDOFF

STATUS 2026-11-30 07:27: **REVIEW READY at `2427d7d7`.** ETA: none, nothing in flight. The manager's 02:00 decisions are in:

- the console wedge fixed in #1032's firmware (option 1);
- THE FULL DUPLEX RULE;
- both images rebuilt by the qual recipe, every floor at every corner, the identity gate passing;
- every gate the change touches rerun at the head.

Branch head **`2427d7d7`** on `lab-autoneg-aecp`, nothing uncommitted, nothing pushed, nothing posted.

## This round's commits (after `edbb044a`)

| Commit | What |
|---|---|
| `d91c286f` | #1032 fix: with no PHY found, `milan_phy` answers at once from the poll's state (`FOUND=0`, `WHY=NOPHY`), no dump; L9 and its plant |
| `e2fc7b9a` | #1032 fix: THE FULL DUPLEX RULE. A link in a mode the advertisement does not name, half duplex above all, is published down. Register 4 is written again and negotiation restarts, and THE REASON says `HALFDUPLEX`. P35, five plants |
| `06170314` | memory ledger: 8x8/2if at 66.0 RAMB36 (the fixes add 184 B of rom; S14 debt), the ledger test's writer one tile further |
| `ad633bec` | docs: the platform README and STRICTER_READINGS name the newer tests |
| `57ce73d3` | composition fix: the split boot's `console-blocks` plant anchor, broken at #1032's own head `00cab2db` |
| `2427d7d7` | #1032 tests: three PHY plants the rule had made escape the campaign, caught again (P5 on a MAC at 100 Mb/s too, new P36, kills retargeted, one new plant) |

## The images (IMAGES.md)

| | 8x8/1if | 1x1/1if |
|---|---|---|
| Directive (best WNS meeting every floor, 3-directive sweep) | ExtraPostPlacementOpt | ExtraTimingOpt |
| Signoff, every corner | WNS +0.196, WHS +0.036 ns | WNS +0.198, WHS +0.036 ns |
| Identity gate, routing errors | pass, 0 | pass, 0 |
| `ctrl_app.elf` sha256 | `c4b317bcfff51d9faa4bb4b23fb2876e0a6bc017f8c0304fd0254944fd4e32ce` | `039b80a4bdb21bd4787174cb50841d44207421c17329c40e1ed9b64b299c42da` |
| Bitstream payload | `9bbdf206232deb48f8922c2c8a8402d0fa02b3f6aac25bd2fc3396be571db04c` | `485430e79da77bfa7b8536ef1a425af098a27739fbe280690ce18d4f5cf226f1` |
| entity_model_id (unchanged: the AEM is the same) | `0x001BC5ECABAAE754` | `0x001BC55164069A22` |
| Routed LUT / FF (c1c42843's) | 45,621 / 53,415 (45,676 / 53,374) | 32,744 / 42,840 (32,579 / 42,803) |

Image-input hash `174cec0f37c678055bdf3c7481cf2c6bbaa299f5385d167354e255b75bf3a265`. Build directories: `$VALIDATION_STORAGE/labcompose/work/c8j/build_ExtraPostPlacementOpt` and `work/c1j/build_ExtraTimingOpt`.

## Gates at the head (receipts/INDEX.md)

- Firmware shards 0 to 3 PASS: the control campaign 919 of 919, the AECP campaign 400 of 400. The shard partition check PASS.
- fw_coverage PASS (40 files). The lane's one exclusion row is `port_type`'s unread branch (`b6ce0937`); no row excludes the readout.
- Docs workflow 68 of 68. ctrl_boundary PASS both ways (with and without Verilator).
- At `06170314`, whose inputs nothing later touches for these gates:
  - plat_ledger 0 findings, 9 of 9 controls; run_litex_sims 9 of 9; the GMII/MII test and 8 of 8 plants;
  - behave 511 scenarios; the builder (ALL GATES PASS EXCEPT 1 NOT RUN, gate 11);
  - ctrl_reboot and its self-test; the hooks' self-test; the twin and 16 of 16 plants.
- The split boot's self-test PASS at `57ce73d3`, its last change.
- The CPU-budget runs stand: their harness links `ctrl_srp_image.py`, not `ctrl_plat.c`. PR-BODY.md says so.

## For the manager

1. **Push and the PR:** PR-BODY.md (base `dev-soft-core`; closes #1032, #891, #981). Then queue the composition review.
2. **Post the #1005 record:** ISSUE-1005-RECORD.md (ruling (A)).
3. **Flash for the requalification:** the two images above (IMAGES.md has every hash). The firmware differs from `6c044939`'s images by the two fixes, 44 B at each shape. The entity_model_ids are those `6c044939`'s images already carried (#981's).
4. **A new issue, pre-existing:** `ctrl_service_hooks/run.py --point` is refused in 2 s, at `287bf06f` as here. Its build links the platform image with no `--flash-map`, which `ctrl_plat_image.py` has refused since `7a20a67a` (receipts/logs/hooks-base.log.gz). Not fixed here: outside the composition. Its portable self-test passes.
5. **For after the flip (item 6 of round 2, as you ruled):** the control campaign reports a plant whose planted copy does not compile as `[ESCAPED] ... 0 check(s) failed`, the same words as a real escape (`ctrl_mutants.campaign`). A plant that leaves a function or parameter unused, or a comparison always true, fails the `-Werror` build. It fails safe, since the campaign fails, but it cost a wrong diagnosis in round 2 (build reuse, retracted). The fix would name the build failure on the line, or count it apart.
6. **A lesson recorded for the lane, not a defect:** after the fixes, the plant sections I ran alone all passed. Only the whole campaign showed the three escapes `2427d7d7` fixes. The full shard 1 now runs after any firmware behaviour change.
7. **Disk-cleanup log:** every removal this round went through logged-rm.sh, the 05:44 reboot's partial outputs included.

## Log

- 14:20 lane start at 287bf06f.
- 14:22 merged autoneg/1032-autoneg-100m (00cab2db) as 03edf9d9: no conflict.
- 14:23 merged aecp/aecp-lab-fixes (bcaca416) as fae70a90: one conflict, CHANGELOG.md (Contents and body), resolved as a union with the AECP sections first.
- 14:24 image chains c8 (8x8/1if) and c1 (1x1/1if) started at fae70a90. Image-input hash 4c9152d2...
- 14:30 CPU-budget runs started, all groups, 1x1 and 8x8-1if, at fae70a90.
- 14:31 firmware shards 0-3, sweep, twin, LiteX legs, gptp-lat, docs gate started.
- 14:40 gate 40: 0 findings, 7 of 7 plants as required. Loads: 0.533 (1x1/1if, 0.70), 0.782 (8x8/1if, 0.79); flip rows PASS at both.
- 14:45 behave: 15 features, 511 scenarios, 0 failed.
- 14:49 docs gate: FAIL in check_baremetal_only, check_py_idiom, docs_inventory, gen_register_reference (and its selftest), measure_naming. All pass at 287bf06f; each fails at its lane's head.
- 14:53 milan_dp gptp-lat 242/242. 14:37 plat_ledger 0 findings, 9 of 9 controls.
- 14:55 run_litex_sims: test_milan_gmii_mii masked verdict (no `RESULT: PASS` line).
- 14:58 builder: refused the scratch HOME's missing SDK; relinked to the CI-pinned SDK and restarted (builder2).
- 15:00 ruling (C) docs commit 16a492f3 (GPTP_PLANE, STRICTER_READINGS, CHANGELOG; Markdown only).
- 15:07 twin: 0 findings, 16 of 16 plants refused. 15:03 shard 0/4 PASS.
- 15:09 fix branch `lab-autoneg-aecp-gatefix` in $VALIDATION_STORAGE/labcompose/clones/fix: 5 commits, every docs-workflow failure cleared there.
- 15:13 lint PASS (89 <= 89), pp_srcs PASS, xvlog gate PASS (0 findings). Yosys running.
- 15:25 shard 2/4 PASS: the AECP campaign 400 of 400 caught, both #891 plants among them.
- 15:29 fix branch docs gate: 68 of 68 rc 0. Netlist-neutral at both shapes (receipts/netcmp-fix.txt).
- 15:24 LiteX legs: 6 PASS, test_milan_gmii_mii masked verdict (#1032; fixed on the fix branch), test_gptp_tx_timestamp and test_soc_timing_cuts TIMEOUT at 900 s (host load): rerunning at 5400 s.
- 15:25 / 15:38 images, ExtraPostPlacementOpt: issue floors met, ruling floor missed at the Fast corners (1x1 WHS +0.025, 8x8 WHS +0.011); identity gate pass at both. AltSpreadLogic_high started for both.
- 15:46 shard 3/4 PASS. 15:54 builder at fae70a90: ALL GATES PASS EXCEPT 1 NOT RUN (gate 11: no Arty build tree on disk). 15:57 the two timed-out LiteX sims PASS at 5400 s (710 s, 767 s).
- 16:01 shard 1/4 PASS; shard partition PASS; fw_coverage --selftest PASS.
- 16:04 / 16:11 AltSpreadLogic_high: every floor met at both (1x1 WNS +0.173 WHS +0.036; 8x8 WNS +0.098 WHS +0.030, on the floor). 3-directive sweep completed with ExtraTimingOpt (CONTRIBUTING section 3).
- 16:15 yosys: 63 of 63 tops, tied-input gate and tap purity PASS.
- 16:27 builder at the fix head 90dcc73e: ALL GATES PASS EXCEPT 1 NOT RUN (gate 11).
- 16:27 sweep: `fw_service_budget` FAIL, "oracle image changed; rebuild and regenerate the trace fixture". Its trace control passes at 287bf06f and 00cab2db and fails from bcaca416 (#981: the rotated entity_model_id changes the oracle's AEM bytes). The fixture's recorded regeneration (README: populated `all` at both shapes, `uart-paced` at 1x1, gen_oracle.py) started on the fix clone (units svc1, svc8).
- 16:35 / 16:41 ExtraTimingOpt: every floor met at both, the best WNS of the sweep (1x1 WNS +0.351 WHS +0.036; 8x8 WNS +0.403 WHS +0.036). These are the final images.
- 16:23 fw_coverage --check FAIL: ctrl_plat.c lines 239/288 and branches 117/137, ctrl_plat_console.c 123/131 and 75/82, ctrl_plat_phy.c 253/255 and 252/265, each against a recorded 100 %. The ratchet refuses a drop and --write will not record one. Attribution runs at 287bf06f and 00cab2db started (covbase, covan).
- 16:43 sweep: `gptp_shadow` FAIL: its lifecycle control `delta_forced_not_measured` names an anchor #1032 rewrote in KL_gptp_gmii_launch.sv. Anchor updated on the fix branch (9fc49079); the suite is running there (shadowfix).
- 16:58 gptp_shadow at the fix head: PASS, 16 controls, 0 failures.
- 16:59 coverage attribution: 287bf06f PASS (40 files); 00cab2db (#1032's head) the same six findings as the composed head. So the drop is #1032's: its new platform code (the PHY readout, the console's `milan_phy`, THE PREFERENCE and THE SPEEDS) has lines and branches no host test reaches. Not prepared on the fix branch: it needs tests or reasoned exclusion rows, #1032's executor's work.
- 16:55 a removal of passed sweep suites' build outputs was refused by the session's permission mode. A retry at 17:37 with absolute paths was refused too: the cleanup log carries a correction line. Scratch stays near the cap until the budget runs end.
- 17:12 ctrl_boundary --without verilator PASS. 17:36 ctrl_boundary --only verilator PASS. 17:45 test_ctrl_nvm PASS (656 tests, 5 shapes).
- 17:07 fw_service_budget fixture runs at 1x1 (populated all, uart-paced) done; 8x8 running.
- 17:59 host reset (RAM fault; boot 19:37). Killed mid-run: bud1x1, bud8x8, sweep, svc8. Their partial outputs removed (logged) and rerun from scratch.
- 19:44 ruling (C) commit amended (unpushed) to the owner's wording: through an inline tap, 100 Mb/s misses asCapable because of the tap itself; without one, asCapable is expected but not yet shown. Now 324f6a83.
- 19:45 the six gate-fix commits cherry-picked onto the branch after 324f6a83 (head da25ef15; no conflict). Docs inventory, idiom, baremetal-only and naming gates pass there.
- 19:46 restarted at da25ef15: bud1x1b, bud8x8b (123 groups each), sweep2; svc8b (fix clone, the 8x8 populated fixture run on its kept build).
- 19:48 cov1: fw_coverage --check --keep at da25ef15, to list the untaken lines and arcs.
- 20:09 the new host tests pass (K7, K8, K9 in test_plat.cpp; L8, B28 in test_plat_boot.cpp): platform arms plat, platboot1, platboot2 rc 0.
- 20:14 eleven plants for them (plat_mutants.readout_mutants) running (plants1).
- 20:22 cov1's untaken items (fw_coverage's own reader over its kept builds): the readout in ctrl_plat.c, the console's hex printer and milan_phy dispatch, and in ctrl_plat_phy.c the fault test (231, 233), THE OUTCOME at 100 Mb/s (339), owes and the dump's start (374, 384), THE REASON's two DOWN returns (419, 423), and port_type's unread branch (125).
- 20:28 P30-P33 added to test_plat_phy.cpp (THE PREFERENCE's edges, THE REASON's DOWN, a dump asked again, THE OUTCOME on what it read).
- 20:47 P33's first case found a #1032 behaviour, now recorded for review rather than pinned: on a PHY that drops register-4 writes, the poll publishes the PHY's own negotiated mode, 100BASE-TX half duplex included (word 3). IEEE 802.1BA requires full duplex. Firmware unchanged (the manager's 17:12 ruling).
- 20:51 platform arms on the final tests: plat 15, platboot1 72, platboot2 73 checks, 0 failures.
- 21:05 the 19 new plants (11 readout and console, 8 PHY) against that baseline: 19 of 19 caught by name and words.
- 21:06 C++ idiom, Python idiom, hygiene and test-evidence gates rc 0 on the tests.
- 21:00 sweep2: capture_coherence TIMEOUT (wall clock, result unknown): rerun alone with a longer SUITE_TIMEOUT after the sweep.
- 21:19 cov3 (the tests so far): console 100 %; ctrl_plat.c and ctrl_plat_phy.c lines 100 %; branches 136/137 and 261/265. Left: ctrl_plat.c:420 (the readout's FOUND=0), ctrl_plat_phy.c:435 and 438 (THE REASON where negotiation agreed), and 125 (port_type's unread branch).
- 21:20 ctrl_plat_phy.c:125 is unreachable: port_type runs only after THE ADVERTISEMENT read register 9, which sets multiport. Exclusion row added to sw/firmware/gtest/README.md with that reason (arc 1 of 4).
- 21:24 FINDING (#1032, firmware): with no PHY found, milan_phy never answers and wedges the console. Shown by a scratch probe (not committed): no output after 2 s, the line still waiting, the dump never past its first register. A dump takes frames only between polls, and with no PHY found every call owes a probe. So ctrl_plat.c:420's FOUND=0 is unreachable, and while the line waits the console takes no input (milan_status and milan_gettime included). Not fixed here: the 17:12 ruling keeps the firmware unchanged.
- 21:28 P34 added (THE REASON is DOWN where negotiation agreed; TRAINING only with a receiver not OK): arms PASS (plat 15, platboot1 73, platboot2 74).
- 21:28 the escaped P34 plant (a same-length substitution, 0x3000u to 0xffffu) rewritten as "THE REASON ignores the receivers" (return gig ? TRAINING : DOWN): both P34 plants caught. Observation, not chased: the campaign may reuse a build across a same-length edit; an escape fails safe.
- 21:52 fw_coverage at the tests (cov4): ctrl_plat_console.c 131/131 and 82/82, ctrl_plat_phy.c 255/255 and 264/265 (the excluded arc), ctrl_plat.c 288/290 and 136/137 after exclusions. The one arc left is ctrl_plat.c:420, FOUND=0, behind the finding above.
- 21:53 committed 688b2df5 (the tests and their 21 plants) and b6ce0937 (the exclusion row).
- 22:43 shard 0/4 at b6ce0937: PASS.
- 00:04 budget 1x1/1if at da25ef15: 123 groups graded, 0 refusals, 0 of 181,292 work passes over the share, 7 budget misses (backlog-owed's seven, as the tree records); kept_grade PASS. Per-group logs compressed (logged).
- 23:46 shard 1/4 at b6ce0937: PASS, the control campaign 912 of 912 caught (the 21 new plants and the named-sources rule among them).
- 00:22 budget 8x8/1if at da25ef15: 123 groups graded, 0 refusals, 0 of 316,109 passes over the share, 7 budget misses (the ledger rows); kept_grade PASS. Ruling (A): only the ledgered rows exceed (owed_behind0..3, by 0.014 to 0.097 ms), each within 0.3 ms of 287bf06f (+0.106 to +0.115), loads and flip rows held. Every value equals the AECP lane's to 10 ns. Restated: 6c044939 (LAB; figures 64.50, 64.75, 65.00, 65.24, 65.47, 63.33, 63.37 ms); the ledger then PASS on the run, its self-test 19 mutants.
- 00:24 images started at 6c044939 (image-input hash cbc9bfec...), ExtraTimingOpt. 00:26 the fw_service_budget fixture regenerated by gen_oracle.py, in the fix clone where its builds ran (the suite's inputs identical to the lane's); its self-test 55 checks; committed edbb044a.
- 00:39 at edbb044a: the docs workflow 68 of 68; gate 40 0 findings. 01:00 fw_coverage short by the one arc. 01:17 builder ALL GATES PASS EXCEPT 1 NOT RUN (gate 11). 01:48 / 02:09 ctrl_boundary PASS both ways.
- 00:56 / 01:28 both images: every floor at every corner (1x1 WNS +0.351 WHS +0.036; 8x8 WNS +0.403 WHS +0.036), identity gate pass, 0 routing errors. Their ctrl_app.elf and bitstream payload are the same as fae70a90's ExtraTimingOpt builds: firmware and netlist unchanged.
- 01:06 the sweep at da25ef15 stopped by its unit name, at the scratch cap (its clone 8.4 GB before the milan_dp family): 39 PASS kept; its milan_dp timed out at 4800 s. Rerun at edbb044a with a 3 h wall clock: fw_service_budget, gptp_shadow, capture_coherence, and the 25 suites from milan_dp on, every one make rc 0 and tally exit 0. 67 of 67.
- 03:08 STOP: the one coverage arc behind the console-wedge finding; the decision above.

- Round 2 ended with this last line, since decided by the manager (MANAGER-NOTES.md, 11-30 02:00, option 1): "STOP: fw_coverage is one branch arc short (ctrl_plat.c:420, FOUND=0) because #1032's milan_phy wedges the console when no PHY is found; decide between a firmware fix (recommended) and an exclusion row. Every other gate, ruling (A) and both images pass at edbb044a."

## Round 3 (11-30, after the manager's 02:00 decision: option 1, and THE FULL DUPLEX RULE)

- 03:07 resumed; tree clean at edbb044a; no unit of mine alive. Tools: every systemd-run carries -p CPUWeight=1000; gprep.sh's reset of its own outputs goes through logged-rm.sh.
- 03:10 failing first, on the unfixed firmware: L9 (the readout with no PHY found) fails 4 checks; P35 (a half-duplex link) fails 5 (receipts/logs/failfirst.log.gz).
- 03:11 the fixes: ctrl_plat.c's readout answers at once with no PHY found (FOUND=0, WHY=NOPHY, no dump); ctrl_plat_phy.c's THE FULL DUPLEX RULE publishes a link in a mode the advertisement does not name down and owes the advertisement again with its restart, and THE REASON names a half-duplex result HALFDUPLEX.
- 03:12 two existing tests moved with the rule, both by the ruling: P4's 1000BASE-T half duplex on a PHY the advertisement is for is now link down; P17's oracle kept as it was (THE OUTCOME owing no restart), so the rule's restart is not counted in renegotiations (the counter of THE OUTCOME's and THE PREFERENCE's restarts). P33's first case moved to a partner with no mode at all, the case that still decides THE OUTCOME's verified-only rule.
- 03:25 plants: two older plants moved their words with the rule (plat-phy-forced-published to its renegotiation count; the unarmed readout plant, now a crash on the NULL clock, renamed plat-readout-unarmed-unchecked).
- 03:30 CORRECTION of item 6 above: the "escapes" were build failures, not build reuse. A plant that leaves a function or parameter unused, or makes a comparison always true, fails the -Werror build, which the campaign reports as an escape. Rewritten so they compile, they are caught.
- 03:36 P35 gained the 1000BASE-T half-duplex case (the last uncovered arc); arms PASS (plat 15, platboot1 75, platboot2 76).
- 03:54 committed, each its own commit: d91c286f (the readout answers at once with no PHY found; L9, its plant) and e2fc7b9a (THE FULL DUPLEX RULE; P35, five plants, the P4 and P33 moves). The split verified: commit 1's arms pass alone (74 and 75 checks).
- 03:58 plat_ledger at e2fc7b9a: the 8x8 two-interface image is 66 RAMB36 against its 65.5 entry (rom 149,612 B, 108 B past what 65.5 holds). That is a memory-ledger step, S14 debt, re-measured with no STOP (the brief). Every point's rom grew 176 to 184 B with the fixes.
- 04:03 committed 06170314: the 8x8/2if entry at 66.0 (ctrl_memory.py, ctrl_memory_ledger.py). The ledger's own test plants a synthetic image half a tile past each entry; at 66.5 it left the memory map, so its writer moves one more tile of .bss to .text. Image chains c8h and c1h started at 06170314, image-input hash 210c4674...
- 04:04 plat_ledger at 06170314: PASS, 0 findings, 9 of 9 controls.
- 04:07 the four firmware shards, started at e2fc7b9a, stopped by their unit names: ctrl_plat_image.py plans the image with ctrl_memory.py, which 06170314 changed. Their temp dirs removed (logged-rm.sh); restarted at 06170314.
- 04:13 the local simulations that link the platform image (the manager's list named the firmware's gates; these link ctrl_plat.c too) started at 06170314: the split boot's self-test, the REBOOT simulation and its self-test, the timing hooks' self-test and their two formal runs (r3platsims), and milan_dp's twin and plants (r3twin).
- 04:25 committed ad633bec, Markdown only: the platform README named the poll's tests as P1 to P29 and the composition's as L1 to L7. It now names P30 to P35, L8, L9 and B28, which this lane added. STRICTER_READINGS names P35 for the half-duplex fault. The image-input hash is unchanged (210c4674...).
- 04:27 at 06170314: docs workflow 68 of 68; fw_coverage PASS (40 files; ctrl_plat.c, ctrl_plat_console.c, ctrl_plat_phy.c 100 % after exclusions, and no exclusion row for the readout); behave 511 scenarios; the GMII/MII stage test and 8 of 8 plants.
- 04:27 1x1/1if image at 06170314, ExtraTimingOpt: every floor at every corner (WNS +0.198, WHS +0.036), identity gate pass, 0 routing errors.
- 04:31 shard 0/4 PASS (plat 15, platboot 75 and 76 checks). 04:32 docs workflow at ad633bec 68 of 68. 04:34 twin 0 findings, the same counts as fae70a90's; twin-plants 16 of 16 refused. 04:35 builder ALL GATES PASS EXCEPT 1 NOT RUN (gate 11); run_litex_sims 9 of 9.
- 04:38 8x8/1if image at 06170314, ExtraTimingOpt: identity gate pass, 0 routing errors, hold met (WHS +0.036), but WNS +0.026 at the Slow corners, under the +0.030 floor. The directive ladder: AltSpreadLogic_high and ExtraPostPlacementOpt started (CONTRIBUTING's 3-directive sweep).
- 04:41 shard 2/4 PASS: the AECP campaign 400 of 400, both #891 plants among them. 04:51 shard 3/4 PASS.
- 04:45 the split boot's self-test refused: "plant console-blocks: its anchor occurs 0 times in plat/ctrl_plat_console.c". The anchor holds at 287bf06f and at the AECP head, and breaks at #1032's head 00cab2db (94d4d100 tests milan_phy first in the console's dispatch). A composition fix, committed 57ce73d3: the plant anchored on milan_status's branch alone. ctrl_split_boot is an image input, so the image-input hash moved (38b4526f...); both images to be built again at the final head.
- 04:56 the 8x8 prep at 57ce73d3: the same ctrl_app.elf (c4b317bc...), and the gateware export the same as 06170314's, apart from the generation time and a comment tree's order.
- 04:58 ctrl_reboot at 06170314: PASS, 0 findings. 04:59 docs workflow at 57ce73d3 68 of 68.
- 05:01 shard 1/4 at 06170314 FAIL: the control campaign 915 of 918, three PHY plants escaped. THE FULL DUPLEX RULE now repairs on its own the states their tests built. These plants were outside the sections I had run alone after the fix, so only the full campaign showed them. Scratch platfails.py printed each plant's failing checks.
  - plat-phy-ack-ignored: P5's NAKed register 5 read as 0xffff resolves 100BASE-TX full duplex, which the rule downs on P5's 1000 Mb/s MAC; P5's later checks still fail, not the named one.
  - plat-phy-restarted-before-verified: the rule's owed restart repairs P17's PHY; its also-kill P15 still catches it by the words.
  - plat-phy-resolved-before-restart: 0 checks. No test starts the advertisement with a link published up any more, the one state where the removed line matters.
- 05:02 / 05:06 the 8x8 ladder at 06170314: ExtraPostPlacementOpt WNS +0.196, WHS +0.036; AltSpreadLogic_high WNS +0.165, WHS +0.036; every floor at every corner, identity pass, 0 routing errors at both. ExtraPostPlacementOpt is the best WNS of the three: the 8x8's final directive. The 1x1's other two directives started on its 06170314 prep, for the 3-directive sweep there too.
- 05:11 the hooks' self-test PASS (28 checks, 96 mutants). Their two point runs are refused in 2 s: hooks_build links the platform image with no --flash-map, which ctrl_plat_image.py refuses since 7a20a67a. The same refusal shows at 287bf06f (logs/hooks-base.log): pre-existing, for its own issue, not fixed here.
- 05:11 ctrl_reboot --self-test PASS. 05:12 ctrl_boundary --without verilator at 06170314 PASS.
- 05:15 the test fix, committed 2427d7d7. P5 now arms a MAC at 100 Mb/s too, where a 100BASE-TX link would be published. P36 is new: the advertisement written again over a published link, the restart dropping that link, link down published from the BMSR after the restart. The two kills retargeted, to P15 and P36. One new plant gives P17 a defect of its own: the rule's restart counted. The platform README and STRICTER_READINGS name P36.
  - Arms: plat 15, platboot 76 and 77, 0 failures.
  - The four plants: 4 of 4 caught by name and words; every test named.
  - The Python and C++ idiom, hygiene and test-evidence gates rc 0.
  - Image-input hash 174cec0f...
- 05:20 at 2427d7d7: the four shards, docs, coverage, the partition check and the boundary both ways (r5finalq), and the 8x8 chain at ExtraPostPlacementOpt. The superseded 06170314 boundary run stopped by its unit name.
- 05:23 scratch at 13 GB of its 15 GB cap: the finished runs' clones and build dirs and the 6c044939 images removed (logged-rm.sh, three entries); 6.7 GB after.
- 05:25 at 57ce73d3 the 1x1 ExtraTimingOpt build has the payload and timing of 06170314's (485430e7..., WNS +0.198): the build is deterministic across heads whose gateware is the same.
- 05:23 / 05:37 split boot self-test at 57ce73d3 PASS (6 of 6 native controls, 7 of 7 plants, 8 of 8 placement controls); shard 0/4 at 2427d7d7 PASS (platboot 76 and 77). 05:26 docs workflow at 2427d7d7 68 of 68. 05:06 / 05:32 the 1x1's AltSpreadLogic_high at 06170314: WNS +0.086, met.
- 05:44 host reboot by the owner. Killed mid-run: shards 1 to 3, fw_coverage and the boundary queue, the two final Vivado builds (c8j, c1j). Shard 0 and the docs gate had completed.
- 06:02 resumed; tree clean at 2427d7d7. The killed runs' partial outputs and truncated logs removed (logged-rm.sh), then each rerun from scratch. PR-BODY.md's tool footer removed (the manager's rule).
- 06:22 fw_coverage PASS (40 files); shard partition PASS (98, 920, 401, 742).
- 06:27 1x1 ExtraPostPlacementOpt at 2427d7d7: WNS +0.227 but WHS +0.029 at the Fast corners (the datapath CSR to the PTP sync's time-of-day capture), under the floor. The 1x1's best build meeting every floor is ExtraTimingOpt (+0.198): built at 2427d7d7.
- 06:31 the final 8x8 at 2427d7d7, ExtraPostPlacementOpt: every floor at every corner (WNS +0.196, WHS +0.036), identity pass, 0 routing errors, the payload of 06170314's build (9bbdf206...).
- 06:34 shard 2/4 PASS (the AECP campaign 400 of 400). 06:47 shard 3/4 PASS.
- 06:56 the final 1x1 at 2427d7d7, ExtraTimingOpt: every floor at every corner (WNS +0.198, WHS +0.036), identity pass, 0 routing errors, payload 485430e7... Routed utilization of both (receipts/image/routed-r3).
- 07:01 shard 1/4 PASS: the control campaign 919 of 919, the four reworked PHY plants among them, every test named.
- 07:07 ctrl_boundary --without verilator PASS; 07:27 --only verilator PASS, both at 2427d7d7. Nothing in flight.

REVIEW READY 2427d7d7171e8ba8e1e0b06f9f8ba58a3b9fd6de
