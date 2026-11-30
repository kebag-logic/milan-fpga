# Fable ruling 11-29 17:07 (owner-delegated) on gptpsw STOP 3

Option (i) at 8x8/1if, the 2if half of option (iii), no further lever. Finish at 336ed581.
- The 0.35 ms held-row cap (Fable's, not an owner bound) is relaxed to 0.75 ms above the plain row for the gPTP point: one deferred gPTP record (400 us) + layout noise.
- The 10 ms figure stays (Pdelay turnaround bound; cite the clause yourself, Fable recalled IEEE 802.1AS-2011 Annex B unverified). THE SHARE stays: option (ii) is out.
- Serve-last (1') is the order. No aging bound, no gPTP-only zero-copy (lever 3's second half dropped).
- 8x8/1if one hart: ACCEPTED as 1'+3 (worst pass 1.838 ms, gPTP record 7.73 ms, turnaround 0.243 ms, held rows +0.489 ms). Bench A/B configuration.
- 8x8/2if one hart: NOT qualified (record 10.57 > 10 ms). Software gPTP at two interfaces waits for the second hart; its gPTP record row is reported, not held, owed to #872. The share still holds there.

Next task:
1. Both full legs at 336ed581: 125 groups at 8x8/1if, 110 at 8x8/2if.
2. The gPTP point's held-row ledger by the ledger's own rule.
3. GPTP_SOFTWARE.md + PR body: the admission, the serve-last order, the measured 2if figure, two interfaces need the second hart.
4. The four routes, queued behind the lab's composed builds (vivado-slot.sh).
5. Review-ready handoff. (Then the manager: one composition review, one candidate, merge into the optimisation line.)

STOP on: any pass > 2.000 ms at either point, or worst pass > 1.96 ms at 8x8/1if; at 8x8/1if a gPTP record or turnaround > 10 ms; a held row > 0.75 ms above plain; at 8x8/2if a gPTP record > 12 ms (starvation check); a plain image change or any closed-loop regression.
If the 8x8/1if full leg misses the share: option (iii) in full (PR merges with gPTP points reported, documented two-hart only), and the lane ends with no further lever.
Scratch: cleared by the manager to 4.5 GB (10 GB cap); keep it under.
