# HANDOFF — #962 round 1 (A874)

Status: COMPLETE, STOPPED for the owner's choice of design (a) or (b). 2026-11-29 10:16 CET.
ETA: none; nothing is left running.
Checkout: $LANES/962-mac2, branch 962-second-mac, head `f5dcc741`, base `e05f800a`. No push, no post.

## Result

Recommendation: **design (a)**, a full PHC and timestamp unit an interface. See REPORT-962.md and
docs/design/SECOND_MAC.md.
- Same architecture at every shape, so the 1if images are untouched.
- LUT tie; FF 1,074 lower than (b).
- No firmware, contract or hart-load change.

Design (b) was prototyped and measured. It reproduces (a) to the digit in the two-peer closed loop. Its conversion
is exact over 954,810 unit-bench conversions, 656,000 of them across a landed write. It is kept on record.

No growth of the 1x1/1if and 8x8/1if images: their generated outputs at base and head are identical (1,851 files,
0 different; receipts/identity/).

## Commits on 962-second-mac (one line, no trailers)

| SHA | Subject |
|---|---|
| `29991e6a` | Prototype one LocalClock with a rate stage an interface in the gPTP closed loop |
| `c1dc66dd` | Size a second interface's PHC block against a LocalClock rate stage |
| `ffd57a3d` | Compare a PHC an interface with one LocalClock for the second MAC |
| `f70ab5ed` | Write the prototype conversion without casts and hoist the sizing script's failure text |
| `f5dcc741` | State which Yosys binary and commit the second MAC's rows come from |

## For the next round

- The owner chooses (a) or (b) on #962. The report is unposted; it is REPORT-962.md here.
- If (a), round 2 implements the split SoC's second interface:
  - a second `MilanMAC` with its observer and tap;
  - the datapath's second interface;
  - a second PTP block in milan_csr and the register map;
  - `ctrl_plat.c` binding port 1 to it;
  - then Vivado fit and timing at #818's floor, and the 2if closed loop on the product SoC.
- The prototype stays in tb/verilator/gptp_sw (`make lclk`, `make lclk-unit`); it is not in the suite's `make`.
- The suite's `make` (design (a)) is unchanged in behaviour: its binary hashes the same after this lane's edits,
  and `gptp_sw_mutants.py` still kills 14 of 14.

## Housekeeping

- Scratch: $VALIDATION_STORAGE/mac2.
- The base worktree at e05f800a was removed (logged).
- Four scratch removals were logged late; they are marked LATE ENTRY in the cleanup log.

DONE f5dcc74147
