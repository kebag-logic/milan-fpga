[A874] #962 round 1: second MAC, design (a) or (b); measured, modelled, planned; STOP for the choice

Lane: 962-second-mac at `f5dcc741`, base `e05f800a` (PR #966's head). Nothing pushed, nothing posted.
The last commit, `f5dcc741`, is doc-only; the sizing rows were measured at `f70ab5ed`.
Design note: `docs/design/SECOND_MAC.md` (passes `scripts/check_doc_style.py`).
Receipts: `receipts/INDEX.md`.

## The question

Two AVB interfaces need two gPTP end stations (Milan v1.2 8.3.4). Which design gives the second interface its
time?
- (a) a full second PHC and timestamp unit;
- (b) one free-running LocalClock, with a rate and offset stage per interface.

## Recommendation: design (a)

- **Same architecture at every shape.** The 1x1/1if and 8x8/1if images keep it unchanged. (b) at one interface
  would grow those images by about 780 FF, so (b) could only be a second time architecture for 2if shapes, with
  two stamp meanings in one mailbox contract.
- **Area.** LUT is a tie within the instruments' spread: flat Yosys favours (b) by 153, hierarchy-preserving
  favours (a) by 260. FF favour (a) by 1,074.
- **No firmware, contract or hart-load change.** The platform HAL binds port 1 to its own PTP block; that is all.
- **Already proven at two interfaces** by #884's closed loop, re-run here at this head, also at 200-edge write
  latency.

(b) is correct and measured, and kept on record. Its gains are small at Milan's operating point:
- 0.1 ns a stamp on GMII and 0.8 ns on MII;
- no trim term in peer delay;
- none of (a)'s rare guard losses (one in 14 h on GMII, one in 4 h on MII, each within allowedLostResponses).

## Fabric cost, pinned Yosys flow

`syn/ooc/sizing/second_mac/measure.sh` at `f70ab5ed`: Yosys 0.66 (sha256 `ec566d8f…`), sv2v v0.0.12 (sha256
`b29952bc…`). It runs `ooc.sh`'s program: sv2v, the elaboration guard, then `synth_xilinx -family xc7 -flatten`,
`stat`. Each top is also run hierarchy-preserving. The host Yosys is the Arch 0.66 package, not the CI-built binary;
the version matches the pin, and the binary's hash is recorded.

| Two interfaces, beside today's one | (a) | (b) |
|---|---:|---:|
| Yosys LUT, flat (hierarchy-preserving) | +928 (+1,010) | +775 (+1,270) |
| FF | +1,491 | +2,565 |
| Vivado LUT, 0.31 to 0.71 band | +290 to +660 | +240 to +550 |
| DSP, block RAM | 0, 0 | 0, 0 |

Per-top rows (flat):
- `sz_a_if` 686 LUT / 1,149 FF;
- `sz_b_if` 558 / 1,443;
- `sz_b_lc` 103 / 486;
- `KL_gptp_gmii_launch` 242 / 342 (both designs).

Most of (b)'s extra FF is its 160-bit anchor, held five times on the existing crossing's pattern. Both designs keep
a CSR-to-PHC crossing the datapath's own comment calls a single clock. Removing crossings is a separate CDC
decision; this comparison keeps them.

## Timestamp error budget (egress digital bound; IEEE 802.1AS-2020 11.3.9, 8.4.3)

| | (a) GMII | (b) GMII | (a) MII | (b) MII |
|---|---:|---:|---:|---:|
| Total, rounded up | ±11.2 ns | ±11.1 ns | ±12.6 ns | ±11.8 ns |

(b) drops the applied-rate term (±0.09 / ±0.76 ns), because no servo trims the clock its units stamp on. It adds
±0.002 ns of tick rounding in the conversion. A step inside the window is a counted loss in (a); in (b) it is
converted on its own segment.

Peer delay:
- (a) runs it on a trimmed clock: Δ × turnaround / 2, which is 5 ns a ppm at Milan's 10 ms.
- (b) runs it on the LocalClock (11.2.19.3.3). In the bench, NRR then reads the peers' true +40.000 and −25.000 ppm,
  where (a) reads 0.000.

The stamp granule is 20 ns, inside B.1.2's 40 ns. B.1.1's ±100 ppm applies to (b)'s LocalClock directly.

Domains: Milan v1.2 pins 802.1AS-2011, which fixes domain 0, so each interface is one PTP Instance in domain 0 and
802.1AS-2020's multiple-domain clauses do not apply. No copy of the standard is in this checkout. Every clause above
is one this tree already cites. **The issue's example clauses 16 and 19.2 were not verified.**

## Firmware, mailbox, hart load

- (a): `ctrl_plat.c` drops two `if (port == 0u)` tests, so port i steers PTP block i. The register map gains a
  second PTP block. No contract change. Hart load is unchanged (0.27 % at 8x8/2if with two ports, measured on #884).
- (b):
  - The adapter converts Sync stamps.
  - The port runs peer delay on the LocalClock, and `local_off` and a step's void go.
  - The HAL reads an anchor after each write, keeps one write in flight, and anchors at boot and every few hours.
  - Contract 2.5's stamps change meaning (a minor's wording, same layout).
  - The conversion is 1,284 B of text and 176 B a port, built with the split's RV32IM flags and the CI SDK: no
    helper, no divide, about 112 instructions a stamp. About 4,200 instructions and 96 CSR reads a second at two
    slave ports, under 0.02 % of the hart.

## Prototype, measured

(a)'s blocks were already the closed loop's own, so the new prototype is (b)'s riskiest block: converting a
LocalClock stamp into the interface's time. The RTL is `KL_ptp_rate_stage.sv` and `tb_gptp_sw_lclk.sv`; the firmware
side is `lclk_conv.c`.

- **Closed loop** (`make lclk`, the firmware unchanged, the conversion `--wrap`ped in at the adapter's one stamp
  call). (b) reproduces (a) to the digit in every run. Every check of the suite passes in both, plus (b)'s four:
  stamps exact, no anchor skipped, no stamp refused, no egress loss.

  | Run | Lock | Worst after lock | RMS | Conversions exact |
  |---|---|---|---|---|
  | slave, if0 / if1 | 2.7 s / 2.5 s | 93.0 / 82.0 ns | 20.1 / 16.4 ns | 146 of 146 / 104 of 104 |
  | master, if0 / if1 | 3.4 s / 3.1 s | 74.8 / 96.9 ns | 16.0 / 17.9 ns | 21 of 21 each |
  | flood, if0 | 2.9 s | 95.0 ns | 24.9 ns | 490 of 490 |

- **Unit bench** (`make lclk-unit`, 4,000,000 edges, writes landing 0 to 50 edges late, random past stamps checked
  exactly against the stage):
  - with up to 4 writes in flight: 463,776 conversions, 314,795 of them on an older segment, 0 wrong;
  - with the one-write-in-flight rule: 491,034 conversions, 341,181 on an older segment, 0 wrong, 0 anchors lost.
- **A defect found and fixed in the prototype.** Two landings before one read lost a segment silently, and stamps in
  it were converted wrong (worst 4.9e11 ns). The conversion now refuses any stamp across such a gap.
- **Planted defects:**
  - newest segment only: survives the closed loop, fails the unit bench (314,795 wrongly refused);
  - fraction dropped: fails both (70 and 54 stamps off by 1 ns; 224,294 wrong);
  - rate term dropped: fails both (no lock by 8 s, 19.4 µs off; 233,387 wrong);
  - RTL anchor latched an edge early: fails the unit bench (70,844 wrong).

## No growth of the 1if images: byte identity of their generated outputs

The base `e05f800a` (a detached worktree) and the lane each generated, under the LiteX venv with `PYTHONHASHSEED=0`:
- the builder for both shapes at both placements;
- `plat_ledger.py`: the split exports, and the platform images 1x1-if1, 1x1-if2, 8x8-if1, 8x8-if1-gptp and 8x8-if2;
- the all-fabric SoC of both shapes;
- the 8x8/1if `--sw-gptp` split SoC.

Result: 1,851 files each, none in one tree only, **0 different**.
- 1,278 are byte-identical, the three 1if platform ELFs among them.
- 503 are identical once each tree's own paths are placeholders.
- 70 are identical once the generation clock is too. That covers LiteX's date stamps, `ar` member mtimes, hashes
  quoting those, and the order of LiteX's header hierarchy tree, compared as a multiset. That order varies between
  two runs of the same tree (receipt).

A negative control planted three changes in place: one ELF byte, one Verilog statement, one extra block in the
header tree. Exactly those three were DIFFERENT; restored, 0. The ledger's verdicts are identical. Neither tree
changed a tracked file. `git diff e05f800a..f5dcc741` touches no image input and no gitlink.

The shipped bench still catches what it caught: `gptp_sw_mutants.py` baseline PASS, and 14 of 14 planted firmware
defects killed by their named checks after this lane's `sim_main.cpp` edits. Every gate listed in the receipts exits
0 at `f5dcc741`.

## Deviations, stated

- I built the prototype of (b) before the area rows were in. With them, (a) is the better candidate. (a)'s riskiest
  block is already #884's closed loop, which I re-ran here at this head, also with 200-edge write latency.
- Four `rm`/`rmdir` calls in scratch were logged after they ran, not before. They are marked LATE ENTRY in the
  cleanup log.
- No Vivado, no bench, as instructed. Fit and timing at 2if are therefore not measured.

## For the choice

1. (a) or (b) for #962.
2. If (a): next round implements the split SoC's second interface: the second `MilanMAC`, its PTP block and the
   HAL binding. Fit and timing go to Vivado at #818's floor.
