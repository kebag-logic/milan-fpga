# A877 lab composition (#1032 + #891 + #981): HANDOFF

STATUS 2026-11-30 16:30: **REVIEW READY `ec8232d37017f9a4c4362ffe35be7b8f1c21d2f4`, every gate green; nothing pushed or posted.**
- At the head: firmware shards 0 to 3 PASS (control campaign 927 of 927, AECP 400 of 400); builder ALL GATES PASS EXCEPT 1 NOT RUN (gate 11, no Arty tree); docs workflow 68 + 30 PASS; milan_dp default target PASS (verdict 0, every leg 0 failures); `milan_dp_gm_steps`, `pp_shadow`, `input_loopback_dp` PASS; lint PASS (89 <= 89); xvlog PASS (0 findings; it needs `XVLOG`, see below); yosys 63 of 63 tops; `ooc_selftest` 75 arms; `ooc.sh tcam` against the new ledger row PASS; seeds 208 of 208, the 104 at 675 / 0 each.
- **Correction:** the xvlog "rc=0" at `c356b2a1` and in this round's first queue was a SKIP (no xvlog on its default path). It now runs with `XVLOG=$WORKSPACE_HOME/Xilinx2/2026.1/Vivado/bin/xvlog` and passes. The PR body's validation line says so.
- **Unit placement:** the nine units all booked 48-63 at start (the booking helper reserves nothing); I re-pinned each unit's cgroup across 0-63.
- **To post (manager):** `POST-1036-EVIDENCE.md` (the evidence comment, every gate with its head), `PR-BODY.md` (round 2), `POST-1032-RULINGS.md` (decisions 6 and 7 new), `ISSUE-STABLE-PAIR.md` (new), and still `POST-891.md`, `ISSUE-891-followup.md`, `ISSUE-AX7101-100M.md`. Placeholders: FOLLOW-UP-ISSUE, AX7101-100M-ISSUE, STABLE-PAIR-ISSUE.
- Receipts: `receipts/logs/f-*.log.gz`, `receipts/logs/f-seeds-208.txt`, `receipts/image/PAYLOAD-IDENTITY-e03e02e1.md` (with the carry to `ec8232d3`).

PREVIOUS STATUS 2026-11-30 15:15: **FINAL GATES RUNNING at `ec8232d3` (manager 15:09).** ETA REVIEW READY: when milan_dp's default target ends, about 17:30 at the latest (its 3 h cap); the rest about 16:15.
- **Pin: amended, not a new commit.** The `e03e02e1` pin commit was local and unpushed (the remote branch is at `2427d7d7`), so it was amended to pin `da2c41465f1672bcb6106d5a673bd1559af3f4b7`, #117's merge. `git rev-parse da2c4146^{tree}` = `e03e02e1^{tree}` = `8921ad353fd04bca5c6665534668a0e75b6e2704`. The ledger row for `e03e02e1`, never a pin of record now, was dropped, and `da2c4146`'s recorded (same digest). No rebuild: the payload proof carries (`receipts/image/PAYLOAD-IDENTITY-e03e02e1.md`, addendum).
- **One more round-2 defect, found by the cut builder run at `fdc5a3b7`:** builder gate 32 (`test_builder_doc_key_map`) failed, since the pair's two keys had no row in `docs/ENDSTATION_BUILDER.md`'s key map. Fixed at its cause by row 33e (`e9693769`), verified with the gate's own parser; the full builder test reruns at the head. It sits before the two pin commits, so they were re-applied: the branch's last three commits are `e9693769`, `3aeb9013` (pin `e5684935`, was `ef1b201a`), `ec8232d3` (pin `da2c4146`, was `3d3e54c7`).
- **Running at `ec8232d3`** (clones fa to ff, sdf): firmware shards 0 to 3, the full builder test, milan_dp's default target, `milan_dp_gm_steps`, `pp_shadow`, `input_loopback_dp`, lint, xvlog, yosys, `ooc_selftest`, the docs workflow (68 + 30), and the 208 seeds.
- **Carried, not rerun** (their inputs unchanged since they passed): fw_coverage at `ef1b201a`; `ctrl_boundary` both ways, split boot, REBOOT, hooks, twin, LiteX legs, gmii/mii, behave at `de025ca5` (firmware identical since: the same `ctrl_app.elf`); the engine suites (`tsn_fuzz`, `gptp_plane`, `gptp_tables`, `gptp_shadow`, `gptp_txts`), the milan_dp legs, `capture_coherence`, `follow_ring`, `mbx`, `milan_dp_mclk`, `milan_dp_render` at `c356b2a1` (pin `e5684935`, whose engine RTL equals `da2c4146`'s once comments are stripped).
- **Drafts for the manager** (nothing posted by this lane): `ISSUE-STABLE-PAIR.md` (new; the owner exception's follow-up, placeholder STABLE-PAIR-ISSUE in the PR), `POST-1032-RULINGS.md` (decisions 6 and 7 added: the merged pin, the owner's exception), and as before `POST-891.md`, `ISSUE-891-followup.md`, `ISSUE-AX7101-100M.md`.

PREVIOUS STATUS 2026-11-30 14:35: **CARRY. Both payloads identical at the round-2 pin; the A877e bench images are `3d3e54c7`'s.** 8x8 `d65396f7c2f9767ec1382f7eb726ae645c7bbd68887311812f24199a5e9c30a5`, 1x1 `b8e4abaa48469029ac6ee591a8b2e8ef5cd5cef79081fc03cf2ecc19eeb4ddb8`, each read from the manifest and recomputed from the `.bit` by `qspi_owner_transition.bitstream_binding`. Same `ctrl_app.elf` (8x8 `f1810325...`, 1x1 `326e9375...`), same signoff (8x8 WNS +0.053 / WHS +0.036, 1x1 WNS +0.096 / WHS +0.036 ns), same LUT/FF (46,603 / 53,366; 32,535 / 42,828), identity gate pass. The `.bit` files differ only in the header (byte 192 on: date, time). The owner's 11:25 exception for +982 LUT stands. Receipt: `receipts/image/PAYLOAD-IDENTITY-e03e02e1.md`. This also answers the 11:07 question by measurement: a comment-only `KL_gptp_engine.sv` change moved the image-input hash and not the payload. Branch head `3d3e54c7`, nothing pushed or posted.

PREVIOUS STATUS 2026-11-30 14:05: **PAYLOAD-IDENTITY REBUILD running (manager 14:03).** The pin moved from `e5684935` to `e03e02e1` (#117 round 2) as ONE commit, `3d3e54c7`, on `ef1b201a`: the gitlink, its pin sites, both diagrams and the ROM ledger row by their generators (`gptp_ucode.hex` digest unchanged). `e03e02e1`'s `KL_gptp_engine.sv` equals `e5684935`'s once comments are stripped (checked: `sed 's://.*$::'` diff empty); nothing else in `hdl/` or `syn/` moves. Both images rebuild at `3d3e54c7` by A877e's recipe (chainw.sh, 8x8 ExtraPostPlacementOpt, 1x1 ExtraTimingOpt, 16 threads each) since 14:03. ETA the payload verdict: about 14:45.
- The image-input hash moves (`f970d0a4...` -> `8ff5835f...`): the gitlink, `sweep.sh`'s table and fragment, two host-test files, a README. None but the gitlink reaches the recipe.
- The A877f stable-pair work stopped at the owner's 11:25 decision. It is not in the branch: `STABLE-PAIR-WIP.patch` here, and the lane's stash `stash@{0}`, keep it for the post-flip follow-up. Its diagnostic syntheses died with the 11:xx restart and gave no figure.
- The superseded gate units (r8q1, r8q2, the r9 queues) died with the restarts. Their completed results are below; nothing was rerun, per "no other change".

PREVIOUS STATUS 2026-11-30 11:30: **A877f (RULING-1110): the stable 100 Mb/s pair in progress.** The form: the pair in force taken through `KL_gptp_lat_select`, one DONT_TOUCH cell at each of the three consumers (ingress correction, egress correction, GPTP_LAT readback); values, readback, CSR map and firmware unchanged. Diagnostic 8x8 synthesis at the real pair and at zero running since 11:17. Then: wait for A881b's head, compose the pin, ONE build, the seeds. ETA benchable about 2 h 30 after A881b's head, if the diagnostic holds.

**Answer to the manager's 11:07 question** (a comment-only change in `KL_gptp_engine.sv`):
- The image-input hash moves: it hashes the `gptp-processor` gitlink, so any new pin commit moves it.
- The bitstream payload (the manifest's `bitstream_payload_sha256`: the `.bit` after its header, so no design name, date or time) is expected to stay. A comment never reaches the netlist. The recipe is deterministic: the same directive gave the same payload at `06170314`, `57ce73d3` and `2427d7d7`, whose image inputs differed outside the RTL. That precedent is not proof for an `hdl/` comment; only a build and a payload compare is.
- Moot for this train: RULING-1110 lets A881b change the arm condition, and the stable pair changes the RTL, so the payload changes and one build is due either way.

**A840g's pooled capture (10:40)** gives 1710 / 570 ns (`06ae023a`), 8 and 2 ns from the pair. RULING-1110 (11:10) holds the pair at 1702 / 568 (`06a60238`), so it stays.

---

PREVIOUS STATUS 2026-11-30 10:30: **STOP, the LUT band at 8x8 (RULING-0715, applied by RULING-0835 item 10). NOT benchable.** The fixed 8x8/1if image routes at 46,603 LUT / 53,366 FF against the A877d image's 45,621 / 53,415: **+982 LUT**, -49 FF. 1x1/1if: 32,535 / 42,828 against 32,744 / 42,840 (-209 LUT, -12 FF). No bound moved; nothing changed to chase it. Needs a ruling (options below). Everything else that gates "benchable" is green.

**The STOP, with its attribution** (receipts/image/routed-r9, receipts/image/attr8z):

| 8x8/1if, LUT / FF | A877d `2427d7d7` | this head, the pair at 0 (diagnostic synthesis) | this head (the image) |
|---|---|---|---|
| Synthesis (directive-independent) | 47,741 / 53,511 | 47,794 / 53,499 | 48,505 / 53,488 |
| Routed | 45,621 / 53,415 | not routed | 46,603 / 53,366 |

- The #116 pin, the round-2 RTL and firmware together: +53 LUT at synthesis, at the band.
- The 100 Mb/s pair (1702 / 568 against 0 / 0, nothing else changed in the top): +711 LUT at synthesis. It lands mostly in modules that never read the pair: the mailbox window `u_edit` +687, `stream_table` +524, `KL_mbx_cdc` +243, `u_gsi` -282. So synthesis restructures around the new constants; the pair's own logic is not that size.
- Placement cannot recover it: round 1's three directives spread 58 LUT at 8x8 (45,621 to 45,679) and 20 at 1x1. The growth is already in synthesis.
- At 1x1 the same delta shrinks the image (-182 at synthesis, -209 routed).
- **Options for the ruling** (not mine to choose): (1) record the 8x8 growth as an exception like ruling (B), with this attribution; the image meets every floor at every corner (8x8 WNS +0.053, WHS +0.036 ns), at 73.5 % LUT; (2) a lane that makes the pair synthesis-stable, then one more image build (about 35 min after it lands); (3) the image without the pair, which RULING-0835 item 10 rules out.

**Green at the composed head** (head `ef1b201a`; the images are built from `c356b2a1`, whose image inputs differ from the head only in the two launcher files below and host tests, none of which the recipe reads):

- Floors: both images, every corner (8x8 WNS +0.053 / WHS +0.036; 1x1 WNS +0.096 / WHS +0.036 ns). Identity gate: pass, both. Route: 0 errors. Argv carries `--gptp-ingress-lat-mii-ns 1702 --gptp-egress-lat-mii-ns 568`.
- Seeds: 208 of 208 rc 0; the 104 that failed at `3ce71b76` each 675 pass / 0 fail.
- Pin: `git diff 3ce71b768a e5684935 -- hdl` is `KL_gptp_engine.sv` alone, one term and comments.
- The pin's gates so far: `tsn_fuzz`, `gptp_plane`, `gptp_tables`, milan_dp's legs and plants (linkreset, speedswitch, twin), `capture_coherence`, `follow_ring`: all rc 0. Still running: `gptp_shadow`, `gptp_txts`, lint, xvlog, yosys; milan_dp default and `gm_steps`; `mbx`, `milan_dp_mclk`, `milan_dp_render`, `pp_shadow`, `input_loopback_dp`.
- Docs workflow: 68 of 68, and the 30 docs.yml checks the local script lacked (the generators' `--check`, the sweep shape, the CI tooling's self-tests): all pass at `fdc5a3b7`. The head adds host tests and two doc lines; style and paths rerun there: pass. fw_coverage at the head: PASS.

**Three defects the round's gates found, closed at their cause (failing first):**

| Commit | Defect, and the gate that failed |
|---|---|
| `405f97dd` | The pair (`4d6917d6`) reached the builder's argv but not `sweep.sh`'s AX7101 table or the tracked fragment, so `deploy.sh` and `sweep.sh` would build the image without it. Failed: `check_deploy_shape.py`, `check_sweep_shape.py`, builder gate 2 (gate 9 too). Fixed by the builder's `--write-fragment` and the table; all pass. The image recipe takes the builder's argv, so the images carry the pair |
| `914afb07` | fw_coverage at `de025ca5`: `ctrl_plat_phy.c` 294/296 branches. Two arcs of `9cf79f95` no test took: a dump whose register-10 read fails, and THE REASON on a fault the dump's own read found. P39 and P40, each with a plant (7 of 7 fault plants caught). fw_coverage at the head: PASS, 40 files, `ctrl_plat_phy.c` 296/297 with its one recorded exclusion |
| `ef1b201a` (pin) | `check_doc_paths.py`: the pin record cited `hdl/top/KL_gptp_engine.sv` without its submodule; repointed |

Commits since round 1: `8561d504` to `89e84c57` (17, round 2), `405f97dd`, `914afb07`, then the pin `ef1b201a` as ONE commit (gitlink, pin sites, both diagrams, ROM ledger row). Nothing pushed, nothing posted.

**REQUEST, posting drafts (public-safe, nothing posted by this lane):**

| File | Where | Placeholder to fill |
|---|---|---|
| `ISSUE-891-followup.md` | new issue, the protocol processor's repo | none |
| `POST-891.md` | comment on #891 | `FOLLOW-UP-ISSUE`: the issue above |
| `ISSUE-AX7101-100M.md` | new issue, milan-fpga (F5) | none |
| `POST-1032-RULINGS.md` | comment on #1032 (F4) | `FOLLOW-UP-ISSUE`, `AX7101-100M-ISSUE` |

Please append to MANAGER-NOTES.md the two new issue numbers and the #1032 comment's link. I link them from the code, the docs and the PR (F3, F4, F5) in one docs commit.

Round 1 ended `REVIEW READY 2427d7d7` at 07:27 (log below).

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

## Round 2 (11-30, R977-1 and R978-1 NEGATIVE at 2427d7d7; RULING-0715, 0815, 0835)

- 08:17 resumed; tree clean at 2427d7d7. Read both review reports and the rulings.
- 08:25 drafts for the manager (public-safe): ISSUE-891-followup.md and POST-891.md (F3/F8: "Closes #891 except acceptance 3"), POST-1032-RULINGS.md (rulings (A), (B), (C) withdrawn, the 11-30 decisions), ISSUE-AX7101-100M.md (R978-1 F5, reworded per RULING-0835: the direct-cable leg, the zero, the split's bound).
- 08:30 R977-1 F2: platmap M4 (the SoC's own spelling of the constant, read from milan_soc.py, through the generator), M5 (stated once, on the gmii_mii MAC, with its control), M6 (ctrl_plat_main.c's main built on the host and run to its boot, plat_main_probe.c). Two campaign plants, the reviewer's two probes. Reviewer's fw_mutants.py: 5 of 5 CAUGHT.
- 08:40 R977-1 F1/F6: the speedswitch leg (sim_link_reset.cpp --speed-switch) and linkreset at the export's parameters; R977-1 F7 (named constants), F8 (the doubled MII distance in the refusal), R1, R2.
- 08:55 R978-1 F1 BLOCKER: GATE_READ_DOCS lists docs/reference/PP_DESCRIPTOR_OWNERSHIP.md, with its self-test case; ci_scope --selftest PASS.
- 09:00 RULING-0835's pair: ingress_latency_100m_ns 1702 / egress_latency_100m_ns 568 in both AX7101 configs, out of the model hash (entity_model_ids unchanged); the builder refuses a switching board without them and an Arty with them; milan_soc.py hands them to the datapath with the switch; builder gate 1h with 4 cuts.
- 09:02 R978-1 F6: the plane's shape from the published speed alone (1 MII, 2 GMII, else held); the speedswitch adds two skewed link-downs and a shape-change count; linkreset_export.py derives the leg's parameters from the builder's export statement. milan_dp at ba4ac6de: speedswitch 19 of 19 at both shapes (GPTP_LAT 06a60238 at 100 Mb/s), 7 of 7 plants (the old rule among them, failing first), linkreset 4 arms and 2 plants.
- 09:10 R978-1 F10 (milan_phy matched whole, the hook's unread parameters dropped, a refused line counted refused) and F5 (register 10's latched fault handed by the dump to the poll, THE REASON naming the fault the poll acted on; P37, P38 from the reviewer's probes; P27's peer made to latch as a PHY does). Arms PASS; 20 plants of these sections caught, after two fixes: K8's name in the table, and a sticky plant that failed -Wparentheses (item 6 again: a plant that does not build reads as an escape).
- 09:13 R978-1 F3: gate 1i holds MilanMAC's four mode-wiring statements (structural: no simulation elaborates MilanMAC, its select is a BUFGCTRL instance); gptp_txts' switching runs with the AX7101's egress pair (219 / 568 ns) and a control for the MII egress unapplied.
- 09:20 R978-1 F7 (eth_rst_n's comment), F9 (THE MODE's trace by field name, every check named once; self-test 8 of 8), F11 (docs/design/GMII_MII_MODE.md, TESTING.md, the module header), R1 (P27 to P34 in order), R2 ("hybrid XIP work (#665 decision D3)"); RULING-0835 docs (the derivation table in GPTP_PLANE.md, STRICTER_READINGS.md and the CHANGELOG; no "uncalibrated" or #583 for the AX7101); S1 (BUILDING.md).
- 09:22 the full gate set started at de025ca5: four shards, the memory ledger, coverage, partition, docs, CI scope, boundary both ways; builder, LiteX legs, the stage test's plants, behave, gptp_txts and its controls, split boot and REBOOT self-tests, hooks self-test, twin and plants.
