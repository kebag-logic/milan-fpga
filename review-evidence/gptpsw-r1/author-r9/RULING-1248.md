# Fable ruling, 2026-11-29 12:48 (owner-delegated): A872b STOP at d2df1a3f

Fix it in the lane. THE SHARE (2.000 ms) does not move, and the gPTP image at 8x8/1if must meet it like every other image. This per-pass gPTP cost is the gPTP optimisation the owner named.

LEVERS, cheapest first; stop at the first that meets the target:
1. ADMISSION: a gPTP record starts only while the pass's remaining share holds its stated cost; otherwise it waits for the next pass. The Pdelay turnaround is 0.23 ms against a 10 ms bound, so one pass of delay is affordable. Skip this lever if the loop already does it.
2. HOT LIST (your option b): the 11-18 filter rule is amended. Runtime members that only the gPTP images link (__lshrdi3, __ashldi3) may be listed under the gPTP scope, provided the plain ELFs stay byte-identical to d2df1a3f's.
3. CUT THE WORK (your option c): take the 64-bit variable shifts out of the per-record path, and remove one copy per gptp-channel record. Prove equivalence: closed loop 48/48, 14/14 plants, the lock table unchanged.
Option (d), the second hart, is not this lane's.

TARGET: zero passes over THE SHARE on the full leg at 8x8/1if and 8x8/2if, with the worst pass at or under 1.96 ms.

HELD ROWS (option a), only after the share is met: the gPTP point gets its own figures by the ledger's own rule, from the final measurement. This supersedes round 4's "the figure does not move" for the gPTP point only; the plain point's ledger is untouched.

STOP ON:
- any pass over 2.000 ms after all three levers (that finding goes to the owner: software gPTP at 8x8/1if then waits for the second hart);
- a gPTP held row more than 0.35 ms above its plain counterpart;
- the Pdelay turnaround, or the last admitted gPTP record, over 10 ms;
- any closed-loop regression;
- a plain image that changes.

OTHER POINTS:
- Commits: keep the fixes separate from the merge and relearn commits.
- Routes: resume at the final head, four only: 8x8/1if on three directives, then 1x1/1if on the winning one. They queue behind #1032's composed builds.
- Size fixture 8x8-one-interface 58.5 -> 59.0: approved under the 11-15 rule, as S14 debt.
- KL_ctrl_split equivalence (698 of 1,008 points proven): a flagged item for the composition review, not a STOP.
