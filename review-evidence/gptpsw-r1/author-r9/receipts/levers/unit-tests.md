# Unit tests and plants for the two fix commits (the gate's own arms, run directly through ctrl_arms.py / gptp_arms.py)

| Arm | Result | Notes |
|---|---|---|
| port (built with -DCTRL_LOOP_ADMISSION) | PASS, 54 tests | Loop.L29ARecordWithAStatedCostStartsOnlyWhileTheShareHoldsIt is new |
| portable (the loop as plain images build it) | PASS, 53 tests | L29 compiled out |
| gptp | PASS, 64 tests | GptpCodec.TheDivideIsTheHostsOverEveryDividendShape is new |
| gptp_ubsan | PASS, 64 tests | |

Plants, each in a copy of the firmware tree:

| Plant | Caught by | Failing words |
|---|---|---|
| the divide one iteration short (`i < 63`) | GptpCodec.TheDivideIsTheHostsOverEveryDividendShape (and two existing codec tests) | `seconds of 1000000000` |
| `admission-ignored` (ctrl_mutants.py): the admission's break removed | Loop.L29 | `L29 a record whose cost the pass's remaining share does not hold waits` |
| `admission-not-last` (ctrl_mutants.py): the stated channel back in the rotation | Loop.L29 | `L29 the other channels' records first, then the stated channel's` |

The two ctrl_mutants.py entries are also run by the firmware gate's self-test; see gates/e9e34621-fw-shard-*.verdicts
(appended to the handoff when the shards finish).
