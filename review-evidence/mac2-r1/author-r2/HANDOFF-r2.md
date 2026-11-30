# HANDOFF — #962 round 2 (A874): design (a) implemented for 2if shapes

Status: **STOP**, 2026-11-29. As master, the closed loop on the product datapath is 2 ns worse than round 1's table
(if0 76.8 against 74.8 ns worst, rms 17.5 against 16.0; if1 rms 18.5 against 17.9). Slave and flood are identical.
Diagnosis and options: REPORT-962-r2.md, section "The STOP". This needs a manager ruling.

Checkout: $LANES/962-mac2, branch 962-second-mac. All work is committed (see the report's commit table).
Nothing has been pushed or posted.

To resume after a ruling
- Accepting the product-datapath numbers: run the Vivado drive, then open the PR from PR-962-r2-body.md.
  - `setsid nohup bash $VALIDATION_STORAGE/mac2/scripts/vdrive2if.sh &`
  - It is serial and waits behind gptpsw's routes, at MemAvailable >= 35 GB. Results go to `$VALIDATION_STORAGE/mac2/viv/drive.out`.
  - Read each `build_<D>/gateware/*timing*.rpt` against #818's floor: WNS >= +0.030 ns, WHS >= 0.
- Localizing first: the shift is in the device's reported turnaround (t3 - t2), 4 ns on the product path. It shows on
  if0 too, so it does not come from interface 1.

Scratch: $VALIDATION_STORAGE/mac2. Keep dp2 (the product bench), dpm2 (the campaign), u2 (the unit bench at head),
soc2if (the 8x8/2if export), viv/argv.txt, ident2, oocdp and eqv.
The identity worktree base2 is still registered. Remove it with a log entry when the lane closes:
`git worktree remove --force $VALIDATION_STORAGE/mac2/base2`.
