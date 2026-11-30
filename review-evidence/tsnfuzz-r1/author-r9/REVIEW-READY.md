# Round 9: the maintainer's sent-frame oracle and text delta (tsn-c-stack #45)

Head: tsn-c-stack `9ab6f52` (from `e9900c6`). lwSRP #23 is unchanged at `a44942a`. No new campaign. Nothing under `src/`, `include/` or `tests/` changes.

## What changed, finding by finding

| Finding | Change |
|---|---|
| R979-8 F1 (the ADP and ACMP sent-frame checks read the core's own subtype, control_data_length and frame length) | The sent-frame checks of `fuzz_adp.c`, `acmp_fake.c` and `fuzz_maap.c` compare with protocol values spelled in the harness (`ORACLE_` names), each citing its clause: ADP subtype 0xFA, control_data_length 56, frame 82 octets, message types 0 and 1 (IEEE 1722.1-2021 6.2.2.1, 6.2.2.6, Figure 6-1, Table 6-1); ACMP subtype 0xFC (IEEE 1722-2016 Table 6), control_data_length 44, frame 70 octets, PROBE_TX_COMMAND 0 (IEEE 1722.1-2021 8.2.1, Figure 8-1, Table 8-2; Milan v1.2 5.5.2.2); MAAP frame 60 octets and message types 1 to 3 (IEEE 1722-2016 Figure B.1, B.2). The message-type and frame-length checks have the same cause, so they are fixed too. `acmp_frame.c` keeps the core's constants and its header says whose values it writes and why. `docs/FUZZING.md` says the sent-frame and timer-window checks spell their protocol values in the harness. Commit `c86e1ba`. |
| R979-8 F2 (`play_sink_event` also plays the source events) | Renamed `play_indexed_event`. Commit `2b2d82b`. |
| R979-8 RS1, RS2, RS3 | The reviewer's exact texts: the exit-3 lists name the work directory and the job log; `ASAN_OPTIONS` is named as an input in the script header and the guide; one importer paragraph rewrapped, no word changed. Commit `9ab6f52`. |

## Evidence (receipts/, the script is receipts/evidence.sh), on a fresh clone at `9ab6f52`

- R979-8's `plant_probe.py`, 60 s per plant: K01 to K14 all CAUGHT, the reviewer's four (K10, K11, K13, K14) included; J1, J4 and J3 give run_job.sh status 1, 4 and 3 as documented.
- The tree probe, 60 s per plant: M1 to M4 (wrong message-type constants) and L1 to L3 (wrong frame lengths) CAUGHT, 7 of 7; U1 to U4 (no plant, one per harness) SURVIVED, 4 of 4.
- `grep -rn play_sink_event fuzz/` finds nothing.
- 12 concurrent 30 s jobs on one `FUZZ_WORK`, every harness: all exit 0.
- `import_pcap.py --self-test` exits 0.
