# REPORT: routed area and timing, `--sw-gptp` at `336ed581` and, for 1x1/1if, at `80893b97` (RULING-1707, task 4)

**Round 10 (head `80893b97`):** the commit is test only, and every image is byte-identical to round 9's
(`receipts/r10/identity/`). The 1x1/1if route was re-run at the head on all three directives, by the 2026-10-30
rule (the gate is #818's floor at every corner, on the best of three). **ExtraTimingOpt meets it: worst-corner WNS
+0.078 ns, WHS +0.036 ns, no failing endpoint.** That bitstream is the 1x1/1if B image (see "The 1x1/1if route, best
of three").

**Round 9 (head `83dbf50f`):** no firmware image changed (`receipts/r9/identity/`); the routes stand.

**Round 8 (heads `d4a29be5` to `140b5875`; `140b5875` changes only the coverage ratchet and its README): the routes
stand for the head.** The round-8 commits change no firmware image. The
firmware each routed bitstream carries is byte-identical to the head's (`receipts/r8/identity/`):
- 8x8/1if: `3ecc599b…e56c7341`, the 8x8/1if `--sw-gptp` platform image `plat_ledger.py` builds at `40ef67f6` and at
  `d4a29be5`;
- 1x1/1if: `e8e2a49f…5366b749`, the 1x1/1if `--sw-gptp` platform image built by the same steps in both trees.

No route was re-run, and no Vivado slot was taken in round 8.

**The four ruled routes are done.**
- **8x8/1if:** all three directives route and meet #818's floor. AltSpreadLogic_high has the most worst-corner WNS
  (+0.192 ns), so it is the winner.
- **1x1/1if on AltSpreadLogic_high:** routes with timing met, but its worst-corner WNS is **+0.023 ns, 7 ps under
  #818's +0.030 ns floor**. So it is not a floor-clean bitstream. Round 10 re-ran 1x1/1if on all three directives at
  `80893b97`, and ExtraTimingOpt meets the floor (above, and "The 1x1/1if route, best of three").

All four ran serially through `vivado-slot.sh` (`VIVADO_MIN_GB=35`), behind the lab's builds, from a clean clone at
`336ed581`. Gating recipe: AreaOptimized_high synthesis, ExploreArea opt, the placement directive named,
`--eth-port e2`, Vivado 2026.1. Route 1 finished before the 17:59 host reset and its receipt is kept; routes 2 to 4
ran after the reboot.

| Route (`--sw-gptp`, `336ed581`) | LUT | FF | Block RAM tiles | DSP | WNS, worst corner | WHS, worst corner | #818's floor |
|---|---:|---:|---:|---:|---:|---:|---|
| 8x8/1if ExtraPostPlacementOpt | 39,739 | 48,227 | 100.5 | 7 | +0.073 ns | +0.036 ns | met |
| 8x8/1if **AltSpreadLogic_high** | 39,750 | 48,227 | 100.5 | 7 | **+0.192 ns** | +0.036 ns | met; the winner |
| 8x8/1if ExtraTimingOpt | 39,754 | 48,227 | 100.5 | 7 | +0.186 ns | +0.036 ns | met |
| 1x1/1if AltSpreadLogic_high | 27,187 | 37,748 | 82 | 7 | **+0.023 ns** | +0.036 ns | **not met**, by 7 ps |

- **Corners:** at every route the slow corners (Slow_85C, Slow_0C) hold the worst setup and the fast corners the
  worst hold. No endpoint fails at any corner.
- **Against `d2df1a3f`:** the 8x8/1if ExtraPostPlacementOpt route there was 39,702 LUT, 48,226 FF, 100.5 tiles and
  7 DSP, at +0.139 / +0.018 ns. At `336ed581` the same directive has 37 more LUT and 1 more FF (not attributed), and
  +0.073 / +0.036 ns. The other two directives reach +0.19 ns.
- **The fabric plane (the A images) was not routed:** RULING-1707's four routes are `--sw-gptp` only. So the area
  against the plane at this head is still not a measured A/B. The earlier plane figure (`40bd7738`: 43.2k LUT,
  51.3k FF, 95.5 tiles, 11 DSP) is from another head.

## The 1x1/1if route, best of three (round 10, `80893b97`)

Run serially through `vivado-slot.sh` (`VIVADO_MIN_GB=35`, slot 0, MemAvailable 55 GB at the start), from a clean
clone at `80893b97` (0 tracked files modified), by the same gating recipe and the same prep (`rprep.sh`). The prep's
platform image is `e8e2a49f…5366b749`, the image the round-8 route carried (`receipts/r10/route/prep-*.log`).

| Route (`--sw-gptp`, 1x1/1if, `80893b97`) | LUT | FF | Block RAM tiles | DSP | WNS, worst corner | WHS, worst corner | #818's floor |
|---|---:|---:|---:|---:|---:|---:|---|
| AltSpreadLogic_high | 27,187 | 37,748 | 82 | 7 | +0.023 ns | +0.036 ns | not met |
| **ExtraTimingOpt** | 27,186 | 37,748 | 82 | 7 | **+0.078 ns** | +0.036 ns | **met; the best of three** |
| ExtraPostPlacementOpt | 27,213 | 37,748 | 82 | 7 | +0.001 ns | +0.036 ns | not met |

- **Every corner of the ExtraTimingOpt route:** Slow_85C and Slow_0C WNS +0.078 ns, WHS +0.102 ns; Fast_85C and
  Fast_0C WNS +1.660 ns, WHS +0.036 ns; 0 failing endpoints at each (`receipts/r10/route/`).
- **AltSpreadLogic_high reproduces round 8's figures exactly** (+0.023 / +0.036 ns, 27,187 LUT): the inputs are the
  same. Its bitstream's hash differs from round 8's, as each bitstream carries its build's timestamp.
- **The worst setup path is the same reset fanout at every directive:** `FDPE_3/C` to a register's reset in
  `milan_datapath/aaf_packetizer` (`buf_l_r_reg[11][1]` at ExtraTimingOpt, `tsw_val_r_reg[24]` at
  ExtraPostPlacementOpt), no logic level, 18.8 to 18.9 ns of route. No gPTP or mailbox cell is on it. The spread
  across directives (+0.001 to +0.078 ns) is placement noise on that one net, and it is the datapath's, not this PR's.

## The 1x1/1if route at `336ed581` (round 8; superseded by the best of three above)

- **Worst setup path, Slow_85C:** `FDPE_3/C` to `milan_datapath/aaf_packetizer/buf_l_r_reg[8][13]/R` in
  `milansoc_crg_clkout1`. It has no logic levels: 0.348 ns of logic and 18.878 ns of route, a reset fanout to the
  AAF packetizer's buffer.
- No gPTP or mailbox cell is on the path.
- Not a STOP condition of RULING-1707. The ruling scoped one 1x1/1if route, on the 8x8 winner, so I did not queue
  more Vivado work ahead of the lab.
- The manager's round-10 order chose the first of the options this section offered: the best of three at the head.
  It is above.

## Bitstreams kept (scratch `rt/out4/keep/`, and `rt10/out/keep/` for round 10)

| Route | Bitstream sha256 | Firmware `ctrl_app.elf` sha256 |
|---|---|---|
| 8x8/1if AltSpreadLogic_high (for a dry run of the runbook only: no one-hart image is a qualified B) | `de0dd71e…3f405d5f` | `3ecc599b…e56c7341`, the 8x8/1if `--sw-gptp` image |
| 8x8/1if ExtraTimingOpt | `d8c90c6a…a20a8d58` | the same |
| 8x8/1if ExtraPostPlacementOpt | `ba9d75e4…c3b8f52e` | the same |
| 1x1/1if AltSpreadLogic_high, `336ed581` (under the floor) | `f21167c1…d837f57e` | `e8e2a49f…5366b749` |
| **1x1/1if ExtraTimingOpt, `80893b97` (meets the floor; the 1x1/1if B image)** | `66f52b79…cbba6814` | `e8e2a49f…5366b749` |
| 1x1/1if AltSpreadLogic_high, `80893b97` (under the floor) | `930e3ee1…c7f51e83` | the same |
| 1x1/1if ExtraPostPlacementOpt, `80893b97` (under the floor) | `e22d5485…646c2980` | the same |

Each is 3,825,992 B. The full hashes, argv and receipts are in `receipts/route/*-336ed581-*` and
`receipts/route/bitstreams-336ed581.txt`, and for round 10 in `receipts/r10/route/` and
`receipts/r10/route/bitstreams-80893b97.txt`.
