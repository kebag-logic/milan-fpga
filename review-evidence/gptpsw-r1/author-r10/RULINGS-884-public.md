# For the manager: the three rulings of 2026-11-29, worded for #884 (R883-7-F6)

The design pages and source comments cite "#884's ruling of 2026-11-29", but #884 carries no such comment yet. The
text below is the three rulings in public-safe wording: no lane, reviewer or tool names, no bench names. Post each as
its own comment on #884 (or one comment with three headed sections). Once posted, the two design pages'
citations (`docs/design/GPTP_SOFTWARE.md`, `docs/design/SPLIT_CONTROL_MEMORY.md`) need the comment anchors added, as
the 11-21 and 11-22 citations carry them; that is a one-line edit per citation, owed after posting. Source comments
keep the form "#884's ruling of 2026-11-29, item N" without anchors, by the comment rule.

---

## Ruling of 2026-11-29, 08:58 (owner-delegated): the merge of dev-soft-core-optimisation 287bf06f

1. **The identity condition, restated.** With `--sw-gptp` off, the 1x1/1if and 8x8/1if images may differ from
   `287bf06f`'s only by mailbox contract 2.5 and the relearned link order. Proven in three parts:
   - a control build: a clean `287bf06f` tree with only the 2.5 contract's generator outputs swapped in, with the
     base's hot list and linker script; its plain ELFs must equal the merge's before the relearn;
   - the residue: any differing object is traced to a statement of the reviewed PR, and anything untraced stops the
     work;
   - after the relearn: the differing objects equal the compiler's dependency closure of `mbx_contract.h`, from the
     `.d` files; in the gateware the plain HDL diff is limited to the `KL_mbx*` sources and the CSR map is unchanged;
     and the plain 1x1/1if and 8x8/1if CPU-budget runs hold every row within its ledger and the load within 0.70 at
     1x1/1if and 0.79 at 8x8/1if.
2. **`platform-8x8-two-interfaces` moves from 65.0 to 65.5 RAMB36**, recorded as debt under the owner's rule of
   2026-11-15. Its cause is contract 2.5 on the base's larger `ctrl_plat`: 64 B more, and about 200 B more of rom.
   The fit and timing of 8x8/2if are owed at its next route. Another lane that moves the same entry to the same
   figure re-measures if it merges second; the two moves do not stack.

## Ruling of 2026-11-29, 12:48 (owner-delegated): the gPTP image's share at 8x8/1if

1. **THE SHARE (2.000 ms) does not move**, and the gPTP image at 8x8/1if must meet it like every other image.
2. **Levers, cheapest first**, stopping at the first that meets the target:
   - the admission: a gPTP record starts only while the pass's remaining share holds its stated cost, and
     otherwise waits for the next pass (the Pdelay turnaround, 0.23 ms against its 10 ms bound, affords one pass of
     delay);
   - the hot list: the runtime members only the gPTP images link may be listed under the gPTP scope, provided the
     plain ELFs stay byte-identical;
   - the work: the 64-bit variable shifts leave the per-record path, with equivalence proven by the closed loop and
     its planted defects, the lock table unchanged.
   The second hart is not this PR's.
3. **The target** is no work pass over THE SHARE on the full legs at 8x8/1if and 8x8/2if, the worst pass at or under
   1.96 ms. A pass over 2.000 ms after the levers goes to the owner: software gPTP at 8x8/1if then waits for the
   second hart.
4. **The fixes** stay in commits apart from the merge and the relearn; no fix may change a plain image.
5. **The size fixture's `8x8-one-interface` moves from 58.5 to 59.0 RAMB36**, as debt under the 2026-11-15 rule.
6. **`KL_ctrl_split`'s equivalence** (698 of 1,008 points proven) is an item for the composition review.

## Ruling of 2026-11-29, 17:07 (owner-delegated): option (i) at 8x8/1if, option (iii) otherwise

1. **The held-row cap** for the gPTP point is 0.75 ms above the plain row: one deferred gPTP record (400 us) and the
   layout's noise.
2. **The 10 ms figure stays**, the Pdelay turnaround's bound (IEEE 802.1AS-2020 B.2.3). THE SHARE stays.
3. **The order is serve-last**: the stated channel is tier 1's last. No aging bound is added, and no gPTP-only
   zero-copy.
4. **8x8/1if on one hart** is accepted only if its full leg keeps THE SHARE. **8x8/2if on one hart** is not
   qualified: its gPTP record is reported, not held, and software gPTP at two interfaces waits for the second hart
   (#872).
5. **If the 8x8/1if full leg misses THE SHARE**, option (iii) applies in full: the PR merges with the gPTP points
   reported, gPTP in firmware is documented for two harts only, and no further lever is tried. The 8x8/1if full leg
   did miss it (two SRP passes, 2.111 and 2.062 ms), so option (iii) is what the PR carries.
6. **Stop conditions** for the measurement: a pass over 2.000 ms at either point, or a worst pass over 1.96 ms at
   8x8/1if; at 8x8/1if a gPTP record or turnaround over 10 ms; a held row over 0.75 ms above plain; at 8x8/2if a gPTP
   record over 12 ms (a starvation check); a plain image change; any closed-loop regression.
