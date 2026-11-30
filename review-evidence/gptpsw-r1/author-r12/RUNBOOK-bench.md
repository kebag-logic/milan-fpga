# Desk runbook: #884's owed bench qualification of gPTP in firmware

What it qualifies: the `--sw-gptp` build (image B) against the fabric-plane build (image A), on the same board,
bench and cabling. "No performance loss" (the owner's decision of 2026-11-21) is read as an **A/B equivalence**:
B must be no worse than A on every measure below. Ruling item 3 is the gate that lets the plane's RTL be deleted.
Under it, the qualification must pass with the board **as slave and as grandmaster**.

Prerequisites **not yet met**:
- **A two-hart B image.** At `336ed581` the one-hart `--sw-gptp` image misses THE SHARE at 8x8/1if (two SRP passes,
  up to 2.111 ms) and its gPTP record bound at 8x8/2if (11.581 ms). Under RULING-1707's option (iii), gPTP in
  firmware is documented two-hart only (#872), so no one-hart B image is a qualified configuration to bench.
- **The A images.** The fabric plane was not routed at this head.
- **A floor-clean 1x1/1if B: met at `80893b97`.** Of three directives, ExtraTimingOpt meets #818's floor at every
  corner (+0.078 / +0.036 ns, `REPORT.md`, round 10); its bitstream is `66f52b79…cbba6814`. It is a one-hart image,
  so the first prerequisite still holds for it.

The one-hart 8x8/1if `--sw-gptp` bitstream routed at `336ed581` (AltSpreadLogic_high, +0.192 ns) may be used for a
dry run of this runbook's procedure only, never for its verdict.
Its firmware is byte-identical to the head's (`d4a29be5`; `REPORT.md`, round 8), so it is still that head's image.
Each window needs four images, all from one head, each with its build argv and sha256 recorded:
- 8x8/1if A and 8x8/1if B;
- 1x1/1if A and 1x1/1if B.

Run the four on the same board. Never rebuild between A and B.

Spec references are IEEE 802.1AS-2020 by clause number, and Milan v1.2 where it tightens a clause. Every number
the firmware is held to below is already held in the closed loop (`docs/design/GPTP_SOFTWARE.md`, Verification).
The bench adds the PHYs, the real oscillators and the wire.

## 0. Setup (both images)

- Bench roles, named generically: the reference grandmaster, a reference slave, the test machine (capture with
  hardware receive timestamps), and the reference talker with its controller.
- One link from the board's port to the reference grandmaster's port, or through the bench's gPTP bridge if the
  bench has one. Record which in the log. Keep the cable and the port fixed for the whole A/B.
- Before measuring, confirm which time observable the bench has. A bench is not ready until one of the first two
  exists:
  1. **Preferred:** a pulse derived from the board's PHC, compared on a time-interval counter or scope against the
     grandmaster's pulse. This is the only direct measure of time error.
  2. With the board as grandmaster: the reference slave's own offset from its master. This measures the board's
     time as the slave sees it, including the path.
  3. Supporting only, never the verdict: the board's published servo offset, which it reports about itself, and
     the media-clock phase against the reference talker.
- Before the first run, record:
  - the board's latency constants for this PHY (`--gptp-ingress-lat-ns 656`, `--gptp-egress-lat-ns 219` in the
    route argv);
  - the grandmaster's priority1/priority2/clockClass;
  - the board's own priority1;
  - the intervals: Milan's Sync, Announce and Pdelay intervals, as the closed loop runs them.

## 1. Accuracy (steady state)

- For each image, A then B, then A again, so drift of the bench shows up: boot, wait for lock, then capture
  **30 min** of the chosen time observable.
- Report:
  - the offset histogram, with mean, standard deviation, p99 and max(|offset|);
  - rate wander over 1 s and 10 s windows;
  - the count of PHC steps after lock (expected 0);
  - the number of asCapable drops (10.2.5.1, 11.2.2; expected 0);
  - the measured link delay against the cable's expected value.
- **Pass:** B's p99 and max(|offset|) are within A's, plus the observable's resolution; B shows no step after lock
  and no asCapable drop. The closed loop's digital bound (±11.2 ns) is not the bench bound, because the PHY's
  asymmetry adds to it. Record that asymmetry; do not subtract it.
- The long soak, 12 h of B only, is the last item after the A/B passes: no step, no asCapable drop, and no
  grandmaster change unless one is induced.

## 2. Lock time

- For each image: power the board up 10 times, and pull and restore the link 10 times with the grandmaster
  steady.
- Time each run from link-up to the first sample within 100 ns that stays within 100 ns for 10 s. The closed
  loop's figure is about 2.5 s to 2.7 s as slave, within its 8 s bound.
- **Pass:** B's median and worst lock time are within A's, plus one Sync interval. Every run locks within 8 s.
  B never takes more than one step per lock, which is the closed loop's behaviour.

## 3. Grandmaster takeover

Run each case for each image, 5 times:

| Case | Induce | Expected |
|---|---|---|
| GM silent | Stop the reference grandmaster's Announce and Sync | The board's port reaches announce receipt timeout after announceReceiptTimeout (default 3, 10.7.3.2) announce intervals. BMCA (10.3) then selects the next best: the board itself, or a second reference GM if one is configured. The new grandmaster is published, so GET_AVB_INFO and GET_AS_PATH answer it |
| Sync stops, Announce continues | Stop the grandmaster's Sync only | Sync receipt timeout after syncReceiptTimeout (default 3, 10.7.3.1) sync intervals, within Milan v1.2 4.2.6.2.3's window. A Sync without its Follow_Up postpones nothing (the R884-1-F2 class) |
| Better GM appears | Bring up a grandmaster with better priority1 | One BMCA change, published once. The board steps or slews to it and locks within section 2's bound |
| Board as GM | The reference grandmaster off, the board's priority1 best | The reference slave locks to the board, and section 1's measures are taken from the slave |
| Second responder | A second Pdelay responder on the link, if the bench has a way to inject one | asCapable is cleared at once and the cease runs (Milan v1.2 4.2.6.2.5; the R884-2-F1 class) |

- **Pass:** every case behaves as expected, in the same time as A within one interval of the timeout concerned.
  The publication matches the wire, as read by the reference talker's controller: GET_AVB_INFO's grandmaster and
  GET_AS_PATH.

## 4. Plane A/B bookkeeping

- Log each run as: image (A/B), shape, sha256, role, case, start and end time, observable, raw capture file name
  and hash.
- Do not put bench host or device names in any public text. Use the roles of section 0.
- Verdict table: shape × {accuracy, lock time, takeover, as slave, as grandmaster} × {A, B, B within A}.
- Ruling item 3 is met only when every cell of B is within A, at both shapes.

## OWNER DECIDES before the window

- The equivalence margin: "within A plus the observable's resolution" (proposed), or a fixed figure in ns.
- Whether a second reference grandmaster is available for the takeover cases. Without one, the "GM silent" case
  tests only the takeover by the board itself.
- The soak length, 12 h as proposed.

## Addendum from #962 round 2 (appended by the #962 lane under the manager's ruling of 2026-11-29 12:54)

- The closed loop's lock figures depend on the bench's launch phase. Its eth (8 ns) and datapath (20 ns) clocks are
  exact and phase-locked, so the egress crossing's sampling phase (GPTP_PLANE.md's ±10 ns term) is fixed per launch
  path, not averaged.
  - The unit bench stamps the Pdelay frames +22 ns from its instant, and the product datapath +26 ns.
  - So the peer measures 289 ns against 287 ns. Master if0's worst offset is 74.8 ns against 76.8 ns.
  - Over the five phases the egress error runs 14 to 30 ns (mean 22).
  - Tools: `make ... STAMPS=1` and `GPTP_SW_LAUNCH_SHIFT=k`, in `tb/verilator/gptp_sw` on branch 962-second-mac.
  - Draft issue: mac2-a874/ISSUE-DRAFT-turnaround.md.
- For section 0, record whether the board's eth and datapath clocks are derived from one oscillator and locked. If
  they are, the phase is deterministic on the wire too. Measure the egress stamp's mean per message kind (Sync
  against Pdelay) and report it against the ±10 ns term, as the asymmetry section 1 already records.
- A closed-loop figure is a reference only on the bench that measured it. The product-datapath loop at one interface
  (`make dp DP_IF=1`) is #962's reference for the two-interface image.
