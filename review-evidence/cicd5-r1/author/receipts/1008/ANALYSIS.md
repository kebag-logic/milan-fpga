# #1008 round 5: measurement, the LiteX re-deal, and the next jobs

Source: `../hosted/` (`tools/measure_hosted.py`, read-only `gh api`), every run created after PR #1019's merge
(2026-11-26 14:46 UTC) whose head contains `ba13338b`. These are 2 to 4 successful windows per job, fewer than
round 4's 20. The bound is round 4's: a hosted window of at most 1276 s, which is 30 minutes at 1.41x.

## Over the bound

| Job | Slowest, s | What the slowest window spent (`steps-over-budget.txt`, `rtl-full-shard-steps.txt`) |
|---|---:|---|
| rtl-fast `firmware-verilator` | 1452 | 360 s `Build Verilator from source on cache miss`, 1057 s the boundary hold |
| elaborate `elaborate-gates-4` | 1372 | 402 s Verilator rebuild on a miss, 806 s LiteX leg 2 of 3 |
| elaborate `elaborate-gates-1` | 1446 | 1267 s builder leg 1 of 2 (880 and 923 s in the other two runs) |
| rtl-full `Verilator shard 3/27` | 1604 | 756 s `Build Yosys from source on cache miss`, 799 s the suites |
| rtl-full `Verilator shard 24/27`, `25/27`, `26/27` | 1321, 1309, 1356 | the suite step alone, 740 to 1340 s across runs |

## Why the rebuilds recur

Every Verilator cache in the repository's cache list is scoped to a pull request's merge ref
(`refs/pull/N/merge`). None is in `dev-soft-core`'s scope under the current key, which binds every workflow
file. So each pull request's first run misses and rebuilds Verilator inside every timed job that needs it: two
in rtl-fast (`verilator-lint`, `firmware-verilator`), three in elaborate (`elaborate-gates-2` to `-4`) and the
rtl-full shards.

## The next jobs, in order

1. A Verilator tool job, as #789's `yosys-tool`: rtl-fast first (`verilator-lint`, `firmware-verilator` share
   the recipe and key), then elaborate's three LiteX workers. It moves 292 to 402 s out of each consumer.
   The generator's `fast_yosys_tool` and `ci_fast_tool_selftest.py` (656 lines) are Yosys-specific; doing
   this without copying them means generalising both, then regenerating the command table's walk.
2. Builder leg 1 of `elaborate`: split it again. The driver prints buffered output, so the hosted log
   carries no per-gate time; a local per-gate measurement comes first.
3. The rtl-full shards 24 to 26: re-deal from `suite_shards.py --measure` on these runs.

## Cost of this round's new docs gates

Recorded in the PR body: the gates' measured local times and the workers they run on.

## Done in the resumed round: the elaborate LiteX legs

The LiteX legs were dealt on October figures (`test_soc_timing_cuts` 240 s). In the three runs since #1019 it took
up to 474 s, and its leg with `test_ctrl_memory` 804 s. `scripts/ci_litex_legs.py` now deals on each member's
largest time in those runs (`litex-member-seconds.txt`). The legs hold 500, 506 and 524 s, and the slowest LiteX
worker projects at 1090 s, against 1372 s measured (`litex-redeal-projection.txt`).
