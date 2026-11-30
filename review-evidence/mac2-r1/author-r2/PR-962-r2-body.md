Second MAC with its own PHC and timestamp unit for the two-interface shapes (#962, design (a))

Base: `884-gptp-firmware` (stacks on #966). Draft. Refs #962; closes nothing yet. Interface 1's gaps below remain, and so does the fit gate.

## What

The decision of 2026-11-29 chose design (a): a PHC and a timestamp unit an interface. This builds it for the shapes
that ship two AVB interfaces, behind options a one-interface build never takes:

- `milan_csr`: a second PTP block at `0x560`..`0x594` (`PTP1_P`), with the first block's words; the register map is regenerated.
- `KL_ctrl_if` and `milan_datapath` `N_IF_P = 2`: interface 1's crossing, PHC, timestamp unit and control tap.
- `ctrl_plat.c`: port i steers block i (`CTRL_PLAT_CSR_PTP_STRIDE`), and the line is unchanged at one interface.
- `milan_soc.py --ctrl-interfaces 2`:
  - a second `MilanMAC` on the board's other port (renamed clock domains, no ICAPE2);
  - the mailbox's own two-interface variant, written into the build directory;
  - `CtrlFrameMux` and a second `KL_mbx_cdc`.
- Memory ledger: `platform-8x8-two-interfaces-gptp` at 69.0 RAMB36 (#884's ruling item 4).
- `tb/verilator/gptp_sw`:
  - `make dp`: the closed loop on the product datapath, at one or two interfaces (`DP_IF`);
  - `dp_mutants.py`;
  - the stamp census `STAMPS=1` and the launch-phase knob `GPTP_SW_LAUNCH_SHIFT`.

`mailbox.yaml` is unchanged.

## Evidence

Closed loop on the product datapath, against the same bench at one interface (measured at `61a9189c`):

| Run | One interface | Two interfaces, if0 | Two interfaces, if1 |
|---|---|---|---|
| slave | 2.7 s, 93.0 ns, rms 20.1 ns, steady +11.54 ns | identical | 2.5 s, 82.0 ns, rms 16.4 ns, steady +10.76 ns |
| master | 3.4 s, 76.8 ns, rms 17.5 ns, steady +11.00 ns | identical | 3.1 s, 94.9 ns, rms 18.5 ns, steady +11.01 ns |
| flood | 2.9 s, 95.0 ns, rms 24.9 ns | identical | not flooded |

Each cell: lock, worst offset after lock, rms, steady offset.
- Interface 0 at two interfaces matches one interface to the digit.
- Interface 1 locks within 3.5 s, stays under 100 ns, and settles within 1 ns of interface 0.

The unit bench (`make`) gives 74.8 ns and rms 16.0 ns as master. The 2 ns between the two benches is the launch phase
of the firmware's Pdelay frames: the benches' clocks are exact and locked, so the crossing's phase does not average.
`docs/design/GPTP_SOFTWARE.md` states it, with a five-phase sweep that stays within the plane's published ±10 ns term.

- One-interface outputs against lane gptpsw's head, by #962 round 1's method:
  - 0 differ at `61a9189c` (base `83dbf50f`) and at `b6f330a1` (base `80893b97`);
  - the negative control flags 4 of 4 at both heads.
- Yosys equivalence of `milan_csr` at `PTP1_P = 0` against the base: proven, 0 cells unproven.
- Yosys out-of-context `milan_datapath` at one interface:
  - FF, LUTRAM, RAMB, DSP and CARRY4 are equal, and LUT is 393 lower;
  - the one-interface delta is ports, constant tie-offs and `PTP1_P = 0`.
- `dp_mutants.py`: PASS. The baseline passes `slave`, and 4 of 4 planted second-interface defects fail it.
- `gptp_sw_mutants.py`: PASS. The baseline passes, and 15 of 15 planted defects are killed.
- `test_ctrl_frame_mux.py`: PASS, with 3 of 3 planted defects caught.
- Static gates at `b6f330a1`, all 14 pass:
  - docs, doc style, doc paths, gPTP docs, RTL source lists;
  - the SV, C++, Python and shell idioms, hygiene and the em-dash gate;
  - `lint_rtl` at 89 ≤ 89, and the register reference check.

Owed before this is marked ready:
- the Vivado 8x8/2if fit at #818's floor;
- `scripts/run_all_suites.sh`;
- `syn/yosys/run.sh`.

## Not in this PR

- Firmware PHY ownership of e2: interface 1's link status resets up.
- The datapath's face windows, publication and events for interface 1. A firmware request for them times out, as the
  contract defines.
- Media streams on interface 1; they stay with the stream engines' redundancy (#594).
