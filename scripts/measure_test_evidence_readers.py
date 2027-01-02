#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The DUT-source reader dispositions of `measure_test_evidence.py`.

This is the table behind the third inventory of the Rule 8 measurement
(docs/development/CODE_QUALITY.md): every test program under a `tb/` tree that
reads production HDL text, keyed by its path, with the recorded reason that the
read is not an implementation-derived oracle. It is data, not machinery -
nothing here reads a file or decides what a reader is - which is why it lives
in its own module: the measurement stays under rule 12's long-module ratchet,
and a reviewer weighing one disposition never has to read the scan.

`measure_test_evidence.py` imports the table and requires it to match the live
readers exactly. A reader with no entry is UNEXPLAINED, which the ratchet
refuses, and an entry whose reader has gone is stale, which `--check` refuses.
A new reader is debt until review classifies it here.
"""

DUT_READER_DISPOSITIONS = {
    "protocol-processor/tb/name_state/mutants.py":
        "mutation campaign; plants name capture, replay and pending defects in isolated copies "
        "and requires named value assertions to fail in completed runs; name values and record "
        "ordinals come from an independent fixed inventory, never from RTL text",
    "tb/verilator/csr_page/plants.py":
        "mutation campaign (#645); it plants one defect in a copy of milan_csr.sv or of a module cut from it and "
        "requires the sweep of the compiled copy to contradict the generated page on the named register, after "
        "clean copies; the page, which comes from the text, is what is tested, and the compiled block is the judge",
    "tb/verilator/milan_dp/gen_short_widths.py":
        "planted copies (#1316); it takes one bit from one of the two widths in a copy of KL_chan_maps.sv, once the "
        "width's text is found exactly once, and the elaboration of the copy must stop at the guard's own message; "
        "no value is read out of the RTL",
    "tb/verilator/adp_tx/mutants.py":
        "mutation campaign (#1106); it plants round robin and four other grant defects into copies of "
        "adp_tx_arbiter.sv and requires the named strict-priority checks to fail after a clean control; "
        "expected winners and bounds come from each case's scenario, never from the text",
    "tb/verilator/adp_tx/sim_fifo.cpp":
        "agreement check (#1135); F7 reads MBX_FRAME_BYTES_MAX_C from KL_mbx_pkg.sv and FRAME_OCTETS_MAX_P "
        "from KL_ctl_tx_fifo.sv and requires the FIFO's limit to hold the mailbox's largest frame; every "
        "beat, refusal and overflow it grades comes from the frames the harness offers, never from the text",
    "tb/verilator/adp_tx/sim_torn.cpp":
        "agreement check (#1137); S reads gptp_ctl_mux's DRAIN_ABORT_P from milan_datapath.sv, or "
        "the copy mutants.py names, and requires it to be the bench wrapper's own; what that setting must do "
        "is graded on the elaborated merges by E2, whose expected frames come from the bench's offers",
    "tb/verilator/adp_tx/sim_trunk.cpp":
        "agreement check (#1135); S reads the three TO_LOG2_P windows and CTL_IFG_GAP_CYCLES_P from "
        "milan_datapath.sv and requires the trunk wrapper to be built with them; the bounds and the longest "
        "stretches it grades them against are computed from the line rates and the MAC's buffers, never "
        "from the text; M (#1121) reads the mailbox floor, the SRP ring's size and both T_egress "
        "figures from the firmware's headers and holds the waits it measures to them; N (#1252) reads the "
        "firmware's wait between two counters notices and holds the waits it measures behind the mailbox to it",
    "tb/verilator/ctrl_arm_window/run.py":
        "shortened copy; it takes KL_link_guard.sv with a shorter settling time into the build, and refuses a source "
        "without that text; no value is read from it, and the verdicts come from the running simulation",
    "tb/verilator/zynq_image_rx/run.py":
        "planted defects (#1421); it puts one of two defects into a copy of milan_datapath.sv, and refuses a source "
        "without the text it replaces; no value is read from it, and the verdicts come from the running simulation",
    "tb/verilator/ctrl_service_budget/egress_bound.py":
        "structural/derived-bound check (#1121); it reads the terms of the gPTP and control bounds that "
        "sim_trunk.cpp grades, the frame FIFO's depth, the packers' frame limit, the mailbox rings, each engine's "
        "least record and the join grader's count from the tree, derives both T_egress figures from them and requires "
        "ctrl_loop.h to state them, and likewise the wait behind the mailbox and aecp.h's wait between two counters "
        "notices (#1252); the waits themselves are measured on the RTL by sim_trunk.cpp's runs M and N",
    "tb/verilator/ctrl_wire_timing/wire_selftest.py":
        "reuse guard check (#868); it names the build's RTL sources by path and requires the guard to refuse a "
        "build whose recorded digest of one differs, and it reads back only the runs' own logs and results; no "
        "RTL text is read for a value, and the graded times come from a log's cycles and the standards' limits",
    "tb/verilator/aaf/start_mutants.py":
        "mutation campaign; plants named defects in isolated RTL and requires named assertion failures; "
        "expected timestamps and samples are independent of RTL text",
    "protocol-processor/tb/pp_top/acmp_mutants.py":
        "mutation campaign; it plants one ACMP listener, validator, top SRP-service, bound-view, "
        "SRP matcher or top timer arm-queue defect from its own table into an isolated copy and "
        "requires every named check to fail in a completed run; no expected value is read from the text",
    "protocol-processor/tb/pp_top/notify_mutants.py":
        "mutation campaign; it plants one notification, identify or inflight defect from its own table "
        "into an isolated copy and requires every named check to fail in a completed run; no expected "
        "value is read from the text",
    "protocol-processor/tb/pp_top/d3_mutants.py":
        "mutation campaign; it plants one D3 saved-state defect from its own table into an "
        "isolated copy and requires every named check to fail in a completed run; no expected "
        "value is read from the text",
    "protocol-processor/tb/acmp_talker/retry_mutants.py":
        "mutation campaign; plants named defects in a scratch copy and requires named assertion "
        "failures from completed cycle-bounded simulations; reads no expected behavior from RTL",
    "protocol-processor/tb/elab_guards/guards.py":
        "elaboration-guard bench; inventories severity-task locations and compiles complete HDL trees "
        "at independently fixed violating and passing boundary values; fixed scratch contexts expose "
        "otherwise masked derived limits without changing guard conditions; verdicts use front-end "
        "exit status, severity and the named guard location, never expected values read from RTL",
    "protocol-processor/tb/elab_guards/mutants.py":
        "mutation campaign; locates named guards and plants fixed severity, placement and one-unit "
        "boundary defects in isolated HDL copies; requires the corresponding named refusal or "
        "passing-side check to fail, with each boundary arm failed by every selected front end; "
        "no expected boundary value is derived from source text",
    "protocol-processor/tb/desc_store/test_gen_desc_image.py":
        "unit test of the descriptor packer and its model lint; it imports the generator by path "
        "to call build() and its CLI on synthetic models and on the two models packaged beside it, "
        "passes the packaged model_ids.json in as the recorded digests, and reads no expectation "
        "from source",
    "protocol-processor/tb/pp_top/name_wr_mutant.py":
        "mutation campaign; removes the accepted name-write export in a copy "
        "and requires the named pulse check to fail",
    "tb/verilator/pp_shadow/pending_mutant.py":
        "mutation campaign; restores the late mark trigger in a copy and "
        "requires both K10/K12 durability checks to fail",

    "tb/verilator/mmcm_servo/slew_mutants.py":
        "mutation campaign; copies the servo and requires named failures for "
        "discard removal, tied-low level, partial-tail trust, omitted tally, "
        "boundary step double counting, retained guard streak, streak increment "
        "on slew discard and slew discard counted as a guard trip; "
        "no expectations read from RTL",
    "tb/verilator/mbx/dma_mutants.py":
        "mutation campaign; it plants one of the record mover's named defects (#665) into a copy of "
        "KL_mbx_dma and requires its named check of dma_main.cpp to fail; the bench's expectations "
        "are a driver's word loop written from the mailbox contract, never read from RTL",
    "tb/verilator/aaf_clock_meter/mutants.py":
        "mutation campaign; it plants one of the #629 design's named AAF clock meter "
        "and meter-in-front-of-servo defects into a copy of the meter or the servo and "
        "requires the named check of the meter, servo or unit leg to fail; no expected "
        "value is read from RTL",
    "tb/verilator/avtp_rxmon/lockstep_mutants.py":
        "mutation campaign; it plants one of four counter-context defects (a lost increment, a torn "
        "read, a wrong stream index, a missed reset) into a copy and requires its named lockstep "
        "check to fail; expected values come from the frozen reference module and the harness's "
        "own arithmetic, never from the text",
    "tb/verilator/avtp_rxmon/format_mutants.py":
        "mutation campaign; it plants one of five #765 current-format compare defects (the channel "
        "count dropped, its high bits dropped, a matching count rejected, a constant count, stream 0's "
        "format word not loaded) into a copy and requires its named [UF] check of the N=4 harness to "
        "fail; expected values come from the Milan v1.2 Table 6.2 formats the harness drives, never "
        "from the text",
    "tb/verilator/avtp_rxmon/ctxfmt_mutants.py":
        "mutation campaign; it plants one of four #946 context-format defects (the bind walk taking "
        "fmt0_i's words, a stream above 0 judged against fmt0_i's count, the window's write landing in "
        "another context, an unlock walk writing over the format) into a copy and requires its named "
        "[CF] check of the N=8 harness to fail; expected values come from the formats the harness "
        "writes and drives, never from the text",
    "tb/verilator/avtp_rxmon/fanout_mutants.py":
        "mutation campaign; it plants one of twenty-three #948 fan-out defects across the parser, the context "
        "engine and the depacketizer (each PDU to one matching entry, a bundle served to one context, "
        "a done mask without its last accept, accepts carried into the next bundle, no second pass, a "
        "second pass under the first input or from the wrong word, a frame none accepted read out, a "
        "frame read before its verdicts, a frame's fate written to the previous entry, a two-entry verdict "
        "queue, a "
        "dropped frame counted for no input, no frame-size compare, six samples assumed, every input "
        "sized by input 0's format, a 24-bit or a 16-bit sample sized as four octets, a hold-only "
        "tail's last word popped early, a frame short of its payload read out, a pulse taken only while its "
        "frame is on the tap, the store taking the tap as it comes, the pending DEPKT tallies three bits and "
        "drained only when idle, a half-full tally waiting for an idle walker) into a copy and requires its "
        "named [FO] check of the N=8 harness to fail; expected values come from the payloads and "
        "formats the harness drives, never from the text",
    "tb/verilator/avtp_rxmon/depkt_mutants.py":
        "mutation campaign; it plants one of eleven #948 depacketizer frame-boundary defects (a hold-only "
        "tail's last word popped with the beat before it, the tagged hold sized as untagged, a frame "
        "short of its payload read out in part, or dropped but counted for no input or not in drops_o, "
        "its length read at the untagged offset, a short last beat taken for a full one, the store taking the "
        "tap as it comes, a pulse taken only while its frame is on the tap, a same-cycle pulse missed, a "
        "two-cycle lag) into a copy and "
        "requires its named [DT] check of the four-input harness to fail; expected values come from the "
        "frames and verdicts the harness drives, never from the text",
    "tb/verilator/chmap_capture/lockstep_mutants.py":
        "mutation campaign; it plants one of three source-table and skid defects into a copy and "
        "requires its named lockstep check to fail; expected samples come from the harness's own "
        "stimulus, never from the text",
    "tb/verilator/capture_coherence/mutants.py":
        "mutation campaign; it plants one TDM frame-handoff, snapshot, counter or grid-aligner "
        "binding defect, or a #632 time-base defect, into a copy of the capture crossbar, the "
        "junction wrapper or the datapath, "
        "and requires a named failure from the junction, datapath or chmap_capture harness; no "
        "expected value is read from RTL",
    "tb/verilator/media_phase/phase_mutants.py":
        "mutation campaign; it plants one #632/#764 phase-loop defect (the phase term, its sign, "
        "the rate damping, the integrator carry, the slew clamp, the fold, a re-fold) or one "
        "per-interface latency defect into a copy of the servo, the domain event, the CRF output "
        "or the synthetic three-interface wrapper, and requires the named check of its case to "
        "fail; expected phases come from the harness's own clocks and pin decoders, never from "
        "the text",
    "tb/verilator/crf_rx/mutants.py":
        "mutation campaign; copies the receiver and servo, requiring named failures "
        "for validation_error_unlocks, validation_error_refreshes_timeout, tu, jump, "
        "refill, accept-edge, ignored-validity and PI-resume defects, and the #765 "
        "subtype defects (an AAF PDU ignored or accepted, a matching CRF PDU rejected); "
        "no expectations read from RTL",
    "tb/verilator/maap/mutants.py":
        "mutation campaign; it plants one #686 Annex B defect from its own table (DEFEND destination "
        "and length, timer draws, ANNOUNCE conflict detection, PROBE count and timing) into a scratch "
        "copy of KL_maap, builds the suite with the Makefile's own recipe and requires the named check "
        "to fail; every expected value comes from the IEEE 1722-2016 clause, none from the RTL text",
    "gptp-processor/tb/check_phc_contract.py":
        "structural boundary check; it asserts required/forbidden tokens, not behavior",
    "gptp-processor/tb/tsngen/mutants.py":
        "mutation campaign; it stages three engine defects and requires failure",
    "protocol-processor/tb/desc_mem_guard/mutate.py":
        "mutation campaign; it removes the guard's two request holds in a copy and "
        "requires the completed late-byte assertion to fail",
    "protocol-processor/tb/nvm_port/measure_figures.py":
        "mutation campaign; it rewrites one RTL arm and requires the suite to fail",
    "protocol-processor/tb/pp_top/gsi_mutants.py":
        "mutation campaign; it plants one GET_STREAM_INFO seam defect from its own table "
        "into an isolated copy and requires the named response check to fail",
    "protocol-processor/tb/aecp_cmds/mutants.py":
        "mutation campaign; it plants one decode, dispatch, length-floor, GET_DYNAMIC_INFO, "
        "unsolicited-job or response-field defect from its own table into an isolated copy of "
        "the engine or the generator, builds and sweeps it, and requires the named decode check "
        "to fail in a completed run; the expected programs, floors and sizes are the AECP command "
        "table's (hdl/aecp/ucode/aecp_commands.json), never read from RTL text",
    "protocol-processor/tb/srp_admission/mutants.py":
        "mutation campaign; it plants one admission defect into a temporary tree, "
        "requires the named check to fail, and runs clean controls first",
    "tb/verilator/clock_hold/mutants.py":
        "mutation campaign; it plants one defect of the rule on uncertain PTP time (#1335) into a copy of the "
        "datapath, the hold, the depacketizer or the presentation queue, and requires the named check of one row "
        "to fail. It is the explicit mutants target, outside the default sweep",
    "tb/verilator/follow_ring/mutants.py":
        "mutation campaign; it plants the #645 ruling's settle-recentre controls (no pulse, "
        "the band in place of 8 LOCKED windows, removed excursion arm, removed recovery "
        "qualification, missed fine pull, quiet-noise arm, and the bind arm removed, keyed "
        "on the bind's rise or ungated under following) into a copy of the "
        "datapath, overshoot and single-drop into a copy of the capture crossbar, and the "
        "render-only and W1 bindings by define; each must fail its named wire or law check. "
        "It is the explicit mutants target, outside the default sweep",
    "tb/verilator/follow_ring/settle_control.py":
        "controller harness; it copies the shipping recentre control verbatim for "
        "compilation at four axis rates, then applies independent stimuli and "
        "hard-coded expectations for quiet noise, recovery dwell, reset, source "
        "priority, LOCKED dwell, ceiling and the bind arm; it reads no expected value "
        "from the text",
    "tb/verilator/gptp_plane/phc_step.py":
        "mutation campaign; it generates each arm's ROM from the donor microcode generator, planting "
        "one of six named defects from its own table (a stale rate window, a measured crossing "
        "exchange, measurement never rearmed, two deletions of a crossing exchange's liveness "
        "credit, and liveness credit for a stepped request that was never answered; the two "
        "deletions, one per review round, plant the same deletion, so five distinct defects run) "
        "into a scratch copy, and requires the named runtime check of the real-counter step "
        "regression to fail while the clean image and a control that deletes only the cease rule "
        "pass; expected values come from the independent peer model and the physical link "
        "constants, none from the generator text",
    "tb/verilator/gptp_shadow/test_mutant_lifecycle.py":
        "orchestration lifecycle fixture; it identifies the planted mutation and "
        "compares caller bytes/modes/index across interruption. Synthetic commands "
        "grade isolation and cleanup only; RTL behavior still requires the real suite",
    "tb/verilator/milan_dp/stream_counters.py":
        "packet/reset/cadence campaign; stages baseline and named plants in isolated RTL/fixture copies, "
        "requiring named failures and escapes with only the corresponding check group omitted. "
        "Expected totals come from the MAC packet census and injected traffic; notification "
        "expectations come from the ruled spacing/gap contract; phase checks exhaust one second, "
        "never deriving expected packet totals or deadlines from RTL text",
    "tb/verilator/milan_dp/bootsa_mutants.py":
        "mutation campaign; it plants one of twelve #839 station-MAC defects (no hold, no stamp, "
        "neither, either half alone completing the pair, the stamp on the destination octets, the "
        "stamp's beat position kept across a frame's end or wrapping past the source address, the "
        "hold gone from MAAP, the AAF talkers and the CRF talker together or from each alone) into "
        "a copy of the datapath and requires every named check of its case to fail; no expected "
        "value is read from RTL. It is the explicit bootsa-mutants target, outside the default sweep",
    "tb/verilator/milan_dp/crflic_mutants.py":
        "mutation campaign; it plants one of three streaming-licence defects into a copy and requires a "
        "named failure. It is the explicit crflic-mutants target, outside the default sweep",
    "tb/verilator/milan_dp/gsi_mutants.py":
        "mutation campaign; it plants one of eight #508 GET_STREAM_INFO seam defects into a copy of "
        "the datapath or of the processor tree and requires a named failure. It is the explicit "
        "gsi-mutants target, outside the default sweep",
    "tb/verilator/milan_dp/trunk_rank_mutants.py":
        "mutation campaign (#1106); it flips one TX trunk merge's HI_SRC_P or swaps its two input "
        "bundles in a copy of milan_datapath.sv, rebuilds the gptp leg on it and requires that "
        "merge's named rank or connection check to fail after a clean control; the expected ranks "
        "and producers come from the harness's own table, never from the text",
    "tb/verilator/milan_dp/unb_mutants.py":
        "mutation campaign; it plants one of five #653 unbind defects (the response held behind "
        "the push, a CRF unbind that misses, doubles or mislabels its unlock, or arms no push) "
        "into a copy of the processor tree or of the CRF engine and requires named failures "
        "beside named passes. It is the explicit unb-mutants target, outside the default sweep",
    "tb/verilator/milan_dp/dynmap_mutants.py":
        "mutation campaign; it plants one of four #658 power-on map defects (an empty image, no clip "
        "of a restored input format or of an output format row, no crossbar writer) into a copy of "
        "the datapath, and the empty image under the listener and talker end-to-end legs too, and "
        "requires a named failure. It is the explicit dynmap-mutants target, outside the default sweep",
    "tb/verilator/milan_dp/render_csr_controls.py":
        "mutation campaign; the explicit render-csr-controls target plants wrong-lead "
        "and bit-9 selector defects into copies and requires named failures. Its "
        "absent-stage control removes the instance and requires structural zero "
        "despite accepted ingress; no expected value is derived from source text",
    "tb/verilator/milan_dp/render_mutants.py":
        "mutation campaign; it plants one of four presentation-law defects into a copy and requires "
        "a named failure",
    "tb/verilator/milan_dp_gm_steps/gmstep_mutants.py":
        "mutation campaign; it plants #387 re-base and #545 slew-connection defects into a copy and requires a "
        "named failure on milan_dp's gmstep leg or, for five, its option-off leg. The milan_dp_gm_steps sweep "
        "plants the five #387/#602 acceptance controls on the gmstep leg without its #621 phase, which holds "
        "none of their named checks; gmstep-mutants plants all on the whole leg, and --slew selects the three "
        "#545 controls",
    "tb/verilator/milan_dp_mclk/mclk_mutants.py":
        "mutation campaign; it plants the #629 design's fourteen named root defects as "
        "mutant schemata in copies of the datapath, the AAF clock meter and the CSR "
        "block, selected per run by a plusarg, and requires each short leg to fail its "
        "named check while the schemata at id 0 and the clean legs pass; no expected "
        "value is read from RTL",
    "tb/verilator/gptp_ab/mutants.py":
        "mutation campaign (#884); it plants one defect of the gPTP plane, its microcode or the bench from its own "
        "table into a copy, builds the copy through the suite's own recipe and requires the limit it names to "
        "break; then it forges records of a run and requires the table to refuse each. make mutants checks every "
        "limit on the clean sources first and the tracked source is never edited.",
    "tb/verilator/tdm_render/master_mutants.py":
        "mutation campaign (#584); it plants one KL_tdm_render_master lane-width defect from "
        "its own table into a copy, elaborates the copy through the suite's own recipe "
        "(RM_SRC) and requires the named leg to fail on its words; an unplanted control "
        "runs first and the tracked source is never edited.",
    "tb/verilator/milan_dp_render/ship8_mutants.py":
        "mutation campaign (#584); it plants one projection, adapter or bus-binding defect from its own "
        "table into a copy of the generated 8x8 shape header or milan_datapath.sv, elaborates the copy through "
        "the suite's own recipe (SHIP8_SHAPE, DP_SRC) and requires sim_ship8_render to fail on its words, or "
        "the elaboration to refuse it by its guard's; the unplanted leg runs first and no expected value is "
        "read from RTL",
    "tb/verilator/milan_dp_render/tdm8_render_mutants.py":
        "mutation campaign; it plants one render-lane defect from its own table into "
        "a copy or runs a leg-side defect arm, and requires the named check to fail. "
        "The suite's default target runs its --leg-defects arms; the gateware and "
        "shape mutants are the explicit tdm8render-mutants target",
    "tb/verilator/mbx/decode_check.py":
        "decode check and its mutation campaign (#1321); it emits KL_mbx.sv from each contract, builds it with "
        "the tree's leaves, plants one defect into that text or into the generator's list of read selects, and "
        "requires exactly the named checks to fail; what each word must do comes from the contract, no "
        "expected value is read from RTL",
    "tb/verilator/mbx/mutants.py":
        "mutation campaign; it plants one packet-mailbox defect from its own table into a scratch "
        "copy of hdl/milan/mailbox or of the bench, builds the suite with the Makefile's own recipe and "
        "requires the named check to fail; no expected value is read from RTL",
    "tb/verilator/nvm_backend/mutate.py":
        "mutation campaign; it plants one of four backend defects into a copy and requires failure",
    "tb/verilator/nvm_cosim/run_cases.py":
        "co-simulation driver; it reads the SHIPPING backend and the "
        "SHIPPING writer because they ARE the pair under test -- it "
        "compiles that writer for the host and Verilates that backend "
        "behind it, planting a named defect through mutate.py or taking a "
        "pre-contract copy for the non-vacuity control. It grades nothing "
        "from the text: every verdict is a named check in cosim_checks.py "
        "over a dumped journal",
    "tb/verilator/ptp_ts/sva_campaign.py":
        "mutation campaign; it plants one of fifteen axis_mux_rr_2in_1out defects into a "
        "scratch copy and requires the named SVA property, or for one row the scoreboard, "
        "to fail; no expected value is read from the text",
    "tb/verilator/render_queue/mutants.py":
        "mutation campaign; it plants one of twenty-six presentation-stage defects into a copy "
        "and requires its named failure",
    "tb/verilator/rx_filter/binding_mutant.py":
        "mutation campaign; it ties a real named binding low and requires failure",
    "tb/verilator/i2spb/mutants.py":
        "mutation campaign; it plants twelve defects in the playback's delay and requires each named failure",
    "tb/verilator/tcam/mutants.py":
        "mutation campaign; it injects three RTL defects and requires failure",
    "tb/verilator/tkdiag/mcr_mutants.py":
        "mutation campaign; it plants one of four restart-engine defects against the #387 "
        "pending-restart merge and its wire boundary into a copy and requires a named failure",
    "tb/verilator/mmcm_servo_autorepair/division_plants.py":
        "mutation campaign; it plants one of thirty-four defects in the divider words, their masks, the gain, the "
        "relock or the elaboration checks (#1192) or in the way out of a repair (#1198, #1227) into a copy of "
        "KL_mmcm_drp_servo.sv and requires the named check to fail; the expected registers, gains and "
        "limits are written down in the harnesses, not read from RTL",
    "tb/verilator/mmcm_servo/ps_seam_plants.py":
        "mutation campaign; it plants one of twenty-eight phase-runner or servo-arm defects from its own "
        "table into a copy of KL_mmcm_drp_servo.sv, runs the seam bench on it and requires exactly the "
        "checks the plant lists to fail; the unplanted copy runs first and no expected value is read "
        "from RTL. "
        "It is the explicit ps-seam-plants target, outside the default sweep",
    "tb/verilator/csr/lock_mutants.py":
        "mutation campaign; it plants one of seven CSR read-path defects (decode, torn and stale "
        "snapshot, reset value, stage-1 claim) into a copy and requires the named lockstep check "
        "to fail; expected values come from the frozen e8454e27 block and the harness, never "
        "from the text it mutates",
    "tb/verilator/milan_dp/speedswitch_plants.py":
        "mutation campaign (#1032); it plants one of seven speed-switch defects (the datapath's shape "
        "rule and pair select, the shadow's ingress select and shape input) in place in a clean checkout, "
        "rebuilds the 1x1 linkreset model and requires the check it names to fail, then restores and "
        "verifies the source; expected values come from the builder's export statement, never from the "
        "text it mutates",
    "tb/verilator/milan_dp/gatereinit_plants.py":
        "mutation campaign (#1137); it plants one of nine defects of the lower-frame gate's datapath "
        "wiring (its recovery, crossing, whole-reset and reset-level inputs, lane 6's two bits, class A held "
        "while it is stuck, either control merge's watchdog running through the link-guard reset) in place "
        "in a clean checkout, rebuilds the gatereinit model and requires the "
        "check it names to fail, then restores and verifies the source; expected values come from the "
        "run's own frames and the reset's phases, never from the text it mutates",
    "tb/verilator/milan_dp/split_mutants.py":
        "mutation campaign; it plants one defect of the split placement's control path from its own "
        "table into an isolated copy and requires the check the arm names to fail in a completed run; "
        "no expected value is read from the text",
    "tb/verilator/milan_dp/query_seam_plants.py":
        "mutation campaign; it plants one of twenty-six answer-window, counter-event or map-edit defects "
        "from its own table into an isolated copy of the datapath and requires every check the arm "
        "names to fail and the window digest to move in a completed run; expected answers come from "
        "the run's own settled beats, never from the text",
    "tb/verilator/milan_dp/split_cdc_check.py":
        "structural CDC check; it elaborates KL_mbx_cdc and its window, judges each sink's clock "
        "domain from the netlist, and plants raw crossings into isolated copies, each refused by its "
        "own words; no expected value is read from the text",
    "tb/verilator/input_loopback/mutants.py":
        "mutation campaign (#979); it plants one of seven mapped-copy and capture defects into copies of "
        "KL_render_queue.sv or KL_chan_map_capture.sv and requires the unchanged sample scoreboard to "
        "fail after a clean control; no expected value is read from the text",
    "tb/verilator/input_loopback_dp/mutants.py":
        "mutation campaign (#979); it plants one connection, retention or held-output defect into a copy "
        "of milan_datapath.sv or KL_render_queue.sv and requires that plant's named runtime checks to "
        "fail after both clean controls; expected values come from command intent and injected "
        "samples, never from the text",
    "tb/verilator/milan_dp/srptx_mutants.py":
        "mutation campaign (#867); it plants one defect of the split build's SRP transmit path from its "
        "own table into an isolated copy of lwSRP, the SRP adapter or the datapath, and requires "
        "srptx_grade.py to report the arm's words in a completed run after a clean control; no "
        "expected value is read from the text",
}
