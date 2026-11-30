# A877 receipts

Branch `lab-autoneg-aecp`, head **`2427d7d7`**. Earlier heads named below:

- composed `fae70a90`;
- the gate fixes `da25ef15`, the tests `b6ce0937`, ruling (A) `6c044939`, the fixture `edbb044a`;
- #1032's two firmware fixes `d91c286f` and `e2fc7b9a`, the ledger step `06170314`, docs `ad633bec`;
- the split boot's plant anchor `57ce73d3`, the PHY tests `2427d7d7`.

Environment: CI's Verilator 5.050, the LiteX venv, the pinned RV32 SDK (`riscv32-ilp32d--glibc--stable-2025.08-1`) at `$HOME/br-milan-rv32/host`, Vivado 2026.1.

Logs are in [logs/](logs/), compressed. A gate cited at an earlier head gives the reason no later commit touches its inputs. The host reboot at 05:44 cut shards 1 to 3, fw_coverage and both final builds at `2427d7d7`. Each was rerun from scratch, its partial outputs removed first (disk-cleanup.log).

## What changed after the firmware fixes, and what each change reaches

| Commit | Files | Reaches |
|---|---|---|
| `06170314` | `sw/litex/ctrl_memory.py`, `ctrl_memory_ledger.py`, `test_ctrl_memory.py` | the image's memory plan (the same tiles bar 8x8/2if's entry), the ledger gates, every gate that plans an image (the shards, the split boot) |
| `ad633bec` | two Markdown files | the docs workflow only |
| `57ce73d3` | `tb/verilator/ctrl_split_boot/run.py`, its `PLANTS` table | the split boot's `--self-test` only; an image input by the hash's rule, so the images are built again |
| `2427d7d7` | `test_plat_phy.cpp`, `plat_mutants.py`, two Markdown files | the platform arms (shard 0), the control campaign (shard 1), fw_coverage, the docs workflow |

The firmware is the same at all four: the same `ctrl_app.elf` at each image prep (8x8 `c4b317bc...`, 1x1 `039b80a4...`).

## The firmware fixes' gates, at the final head

| Gate | Head | Result | Log |
|---|---|---|---|
| Firmware shard 0/4 (the suites; the platform arms: plat 15, platboot 76 and 77 checks) | `2427d7d7` | PASS | logs/r5shard0.log.gz |
| Firmware shard 1/4 (the control campaign, 919 plants, its named-sources rule) | `2427d7d7` | PASS: 919 of 919 caught, the four reworked PHY plants among them; every test named | logs/r5shard1.log.gz |
| Firmware shard 2/4 (the AECP campaign) | `2427d7d7` | PASS: 400 of 400 caught, both #891 plants among them | logs/r5shard2.log.gz |
| Firmware shard 3/4 (the SRP campaign) | `2427d7d7` | PASS: its 742 invocations, 0 escaped | logs/r5shard3.log.gz |
| Shard partition (`test_ctrl_firmware_shards.py`) | `2427d7d7` | PASS: 2161 invocations each in one shard (98, 920, 401, 742) | logs/r5-partition.log.gz |
| `fw_coverage.py --check` | `2427d7d7` | PASS, 40 files. ctrl_plat.c, ctrl_plat_console.c and ctrl_plat_phy.c are at 100 % after exclusions. No row excludes the readout; the lane's one row is `port_type`'s unread branch (`b6ce0937`) | logs/r5-coverage.log.gz |
| Docs workflow's tree checks (68) | `2427d7d7` | 68 of 68 rc 0 | logs/r5-docs.log.gz |
| `ctrl_boundary.py --selftest --without verilator` | `2427d7d7` | PASS | logs/r5-boundary-noverilator.log.gz |
| `ctrl_boundary.py --selftest --only verilator` | `2427d7d7` | PASS | logs/r5-boundary-verilator.log.gz |
| The four retargeted or new PHY plants alone, the arms first | working tree = `2427d7d7` | arms PASS; 4 of 4 caught by name and words | logs/arms36.log.gz, plants10.log.gz |
| The three escapes, each plant's failing checks printed | `06170314` + scratch platfails.py | the diagnosis behind `2427d7d7` | logs/platfails1.log.gz |
| Shard 1/4 at `06170314`, before the test fix | `06170314` | FAIL: 915 of 918, three PHY plants escaped (fixed at `2427d7d7`) | logs/r3shard1.log.gz |
| The split boot's self-test | `57ce73d3` | PASS: 6 of 6 native controls, 7 of 7 plants (`console-blocks` among them), 8 of 8 placement controls | logs/r4splitboot.log.gz |
| The same at `06170314`, before the anchor fix | `06170314` | REFUSED: `console-blocks`' anchor occurs 0 times (fixed at `57ce73d3`) | logs/r3-splitboot-selftest.log.gz |
| The split boot to ready, both shapes (the image chains' first step) | `2427d7d7` | rc 0 at 8x8 and 1x1 | logs/chain-c8j.log.gz, chain-c1j.log.gz |
| `plat_ledger.py --self-test` | `06170314` | PASS: 0 findings, 9 of 9 controls, 8x8/2if at 66 RAMB36 | logs/r3platledger2.log.gz |
| `run_litex_sims.sh` (test_ctrl_memory among them) | `06170314` | 9 of 9 | logs/r3litex.log.gz |
| The GMII/MII stage test and its 8 plants | `06170314` | PASS; 0 missed of 8 | logs/r3-gmiimii.log.gz |
| behave | `06170314` | 15 features, 511 scenarios passed | logs/r3-behave.log.gz |
| Builder (`test_builder.py --require-rv32`) | `06170314` | ALL GATES PASS EXCEPT 1 NOT RUN (gate 11: no Arty build tree on disk) | logs/r3builder2.log.gz |
| `ctrl_reboot/run.py` and its `--self-test` | `06170314` | PASS, 0 findings; self-test PASS | logs/r3-reboot.log.gz, r3-reboot-selftest.log.gz |
| `ctrl_service_hooks/run.py --self-test` | `06170314` | 28 of 28 checks; 96 of 96 mutants | logs/r3-hooks-selftest.log.gz |
| `ctrl_service_hooks/run.py --point 1x1` and `8x8` | `06170314`, and `287bf06f` | REFUSED in 2 s at both heads: the hooks build links the platform image with no `--flash-map`, which `ctrl_plat_image.py` refuses since `7a20a67a`. Pre-existing, for its own issue | logs/r3-hooks-1x1.log.gz, r3-hooks-8x8.log.gz, hooks-base.log.gz |
| `milan_dp` twin and its 16 plants | `06170314` | 0 findings, the same counts as `fae70a90`'s; 16 of 16 refused | logs/r3-twin.log.gz, r3-twin-plants.log.gz |
| Failing first, on the unfixed firmware | `edbb044a` + the new tests | L9 fails 4 checks, P35 fails 5 | logs/failfirst.log.gz |

These cite `06170314` because none of their inputs changed after it: `ad633bec` is Markdown, `57ce73d3` touches only the split boot's plant table, and `2427d7d7` only the host tests, the plants and Markdown. The ledger, LiteX, GMII/MII, behave, builder, REBOOT, hooks and twin read none of those.

## The CPU budget (all 123 groups at each point, `da25ef15`)

The harness links `ctrl_srp_image.py`, not `ctrl_plat.c` or `ctrl_plat_phy.c`, so its image is the same at every later head, the two firmware fixes included (the manager's decision of 2026-11-30).

| Point | Result | Log |
|---|---|---|
| 1x1/1if | 123 graded, 0 refusals, 7 budget misses (backlog-owed's seven, as the tree records), 0 of 181,292 passes over the 2.0 ms share; kept_grade PASS | logs/bud1x1b.log.gz, kept-1x1.log.gz |
| 8x8/1if | 123 graded, 0 refusals, 7 budget misses (the seven ledger rows), 0 of 316,109 passes over the share; kept_grade PASS | logs/bud8x8b.log.gz, kept-8x8.log.gz |
| Ruling (A)'s conditions at 8x8/1if | 1: only the ledgered rows miss, HOLDS; 2: each within 0.3 ms of 287bf06f (+0.106 to +0.115), HOLDS; 3: loads and flip rows, HOLDS. Restated at 6c044939 | logs/ruling-a.txt.gz |
| Egress ledger, restated, and its self-test; loads and flip rows | `6c044939` on the run above | PASS; self-test 19 mutants; 0.533 (0.70), 0.782 (0.79) | logs/egress-ledger-final.txt.gz, egress-selftest-final.log.gz, final-*grade*.log.gz |

## The images (`2427d7d7`)

| Receipt | What |
|---|---|
| image/build-c8j-ExtraPostPlacementOpt.txt | the final 8x8/1if: every floor at every corner (WNS +0.196, WHS +0.036), identity pass, 0 routing errors |
| image/build-c1j-ExtraTimingOpt.txt | the final 1x1/1if: every floor at every corner (WNS +0.198, WHS +0.036), identity pass, 0 routing errors |
| image/build-c8h-*.txt (06170314) | the 8x8 sweep: ExtraTimingOpt WNS +0.026 (missed), AltSpreadLogic_high +0.165, ExtraPostPlacementOpt +0.196 |
| image/build-c1h-*.txt (06170314), build-c1j-ExtraPostPlacementOpt.txt | the 1x1 sweep: ExtraTimingOpt +0.198, AltSpreadLogic_high +0.086, ExtraPostPlacementOpt WHS +0.029 (missed) |
| image/build-c1i-ExtraTimingOpt.txt (57ce73d3) | the same payload as 06170314's ExtraTimingOpt build: the build is deterministic across these heads |
| image/routed-r3/ | routed utilization of the final images |
| image/build-c8f-*, build-c1f-* and the rest | the earlier images and sweeps, superseded (their build directories removed, logged) |

## Earlier gates, cited at their head

| Gate | Head | Result | Log |
|---|---|---|---|
| The sweep's 67 Verilator suites | `da25ef15` (39) and `edbb044a` (28) | 67 of 67 | sweep-da25ef15/, logs/suite*.log.gz |
| Gate 40 and its 7 plants | `edbb044a` | 0 findings; 7 of 7 | logs/final-gate40.log.gz |
| test_ctrl_nvm (656 tests, 5 shapes) | `fae70a90` | PASS | logs (fwq-*) |
| lint (89 <= 89), pp_srcs, xvlog gate, yosys (63 of 63 tops) | `fae70a90` | PASS | logs/rtlq-*.log.gz |
| milan_dp gptp-lat | `fae70a90` | 242 of 242 | logs/gptplat.log.gz |
| fw_service_budget fixture runs and gen_oracle.py | the fix clone, inputs identical to edbb044a's | PASS | logs/svc1.log.gz, svc8b.log.gz, gen-oracle.log.gz, fwsb-final.log.gz |

The sweep, the RTL gates and test_ctrl_nvm read no file the later commits change, bar the platform firmware in the sweep's `milan_dp` twin (rerun above) and the memory plan (the ledger gates, rerun above).

## Probes (scratch, not committed)

| Probe | What it showed |
|---|---|
| logs/probe1.log.gz | with no PHY found, milan_phy printed nothing in 2 s on the unfixed firmware, its line still waiting |
| logs/probe2.log.gz | P34's three cases' dumped registers, read to explain one escaped plant |

## 2026-11-30 14:35, the #116 round-2 pin: payload identity (CARRY)

- `image/PAYLOAD-IDENTITY-e03e02e1.md`: the verdict and its table.
- `image/build-c8m-ExtraPostPlacementOpt.txt`, `image/build-c1m-ExtraTimingOpt.txt`: the rebuilds at `3d3e54c7`, against `image/build-c8k-ExtraPostPlacementOpt.txt` and `image/build-c1k-ExtraTimingOpt.txt` (A877e).
- `logs/build-c8m-*.log.gz`, `logs/build-c1m-*.log.gz`, `logs/chain-c8m.log.gz`, `logs/chain-c1m.log.gz`.
- `image/routed-r9/`, `image/attr8z/`: A877e's band figures and the pair's attribution, behind the owner's exception.
- `../STABLE-PAIR-WIP.patch`: the stopped synthesis-stable pair (post-flip follow-up), not in the branch.

## 2026-11-30 16:30, round 2 at the final head `ec8232d3` (pin `da2c4146`, #117's merge)

- `logs/f-shard0..3.log.gz`: the firmware's four shards (control campaign 927 of 927, AECP 400 of 400).
- `logs/f-builder.log.gz`: the full builder test (all gates but gate 11, NOT RUN: no Arty tree).
- `logs/f-docs.log.gz`: the docs workflow, 68 tree checks and 30 more of `docs.yml`.
- `logs/f-milandp.log.gz`, `logs/f-milan_dp_gm_steps.log.gz`, `logs/f-pp_shadow.log.gz`, `logs/f-input_loopback_dp.log.gz`, `logs/f-r2fq.log.gz`: the datapath suites and the RTL queue.
- `logs/f-lint.log.gz`, `logs/f-xvlog.log.gz` (the run with `XVLOG` set), `logs/f-yosys.log.gz`, `logs/f-oocself.log.gz`.
- `logs/f-seeds.log.gz`, `logs/f-seeds-208.txt`: the 208 seeds, rc per seed.
- `../POST-1036-EVIDENCE.md`: the evidence comment draft that cites all of the above.
