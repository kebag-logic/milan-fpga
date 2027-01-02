# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The Verilator sweep's duration table: hosted seconds per default suite, and which figures are provisional.

scripts/suite_shards.py balances the CI workers from it; this file holds only the data, so a change that adds or
re-measures a suite edits it alone. The rules for a figure, and the new-suite steps, are suite_shards.py's module
docstring; its self-test checks the table against the discovered inventory and each provisional figure against the
driver's suite_timeout.
"""

#: Hosted seconds per default suite (#727): the median of its windows over the green runs named beside it, rounded up,
#: as `suite_shards.py --measure` prints it from their worker logs (#1301, CI_WORKFLOWS.md, "The #998 budget"). A figure
#: with no such runs names what it is instead: `one hosted run`, `local`, `provisional`, or `serial, before its legs`
#: for a suite that CI divides and only the serial sweep takes whole.
SUITE_SECONDS = {
    "aaf": 51,  # median of 10 runs, 2026-12-28
    "aaf_audio_loop": 6,  # median of 11 runs, 2026-12-28
    "aaf_clock_meter": 538,  # median of 11 runs, 2026-12-28
    "aaf_latency_tap_bank": 9,  # median of 11 runs, 2026-12-28
    "aaf_latency_taps": 5,  # median of 11 runs, 2026-12-28
    "adp_tx": 668,  # median of 9 runs, 2026-12-28
    "aes3": 6,  # median of 11 runs, 2026-12-28
    "avtp_parser": 28,  # median of 11 runs, 2026-12-28
    "avtp_rxmon": 518,  # median of 11 runs, 2026-12-28
    "avtp_stream": 10,  # median of 11 runs, 2026-12-28
    "capture_coherence": 1737,  # serial, before its legs: one hosted run
    "cbs": 6,  # median of 11 runs, 2026-12-28
    "cdc": 5,  # median of 11 runs, 2026-12-28
    "chmap_capture": 169,  # median of 11 runs, 2026-12-28
    "chmap_render": 6,  # median of 11 runs, 2026-12-28
    "chi": 107,  # median of 11 runs, 2026-12-28
    "classifier": 6,  # median of 11 runs, 2026-12-28
    "clkvalid": 13,  # median of 11 runs, 2026-12-28
    "clock_hold": 900,  # serial, before its legs: hosted run 52921590148 timed out at 900 s (lower bound)
    "cls": 6,  # median of 11 runs, 2026-12-28
    "controller_rate": 7,  # median of 10 runs, 2026-12-28
    "counter_query": 137,  # median of 11 runs, 2026-12-28
    "crf_rx": 658,  # median of 11 runs, 2026-12-28
    "crf_tx": 5,  # median of 11 runs, 2026-12-28
    "csr": 377,  # median of 11 runs, 2026-12-28
    "csr_page": 117,  # median of 11 runs, 2026-12-28
    "ctr_change_arb": 127,  # median of 11 runs, 2026-12-28
    "datapath": 7,  # median of 10 runs, 2026-12-28
    "eth_tx_reset": 5,  # median of 11 runs, 2026-12-28
    "follow_ring": 1493,  # serial, before its legs: one hosted run
    "fw_service_budget": 2,  # median of 11 runs, 2026-12-28
    "gptp_ab": 600,  # provisional: its suite_timeout
    "gptp_plane": 969,  # median of 10 runs, 2026-12-28
    "gptp_shadow": 1239,  # median of 10 runs, 2026-12-28
    "gptp_tables": 511,  # median of 11 runs, 2026-12-28
    "gptp_tsu": 93,  # one hosted run: 52848150301, 2026-12-31
    "gptp_txts": 189,  # median of 11 runs, 2026-12-28
    "i2spb": 124,  # local: the signed run of 2026-12-29
    "ifg": 5,  # median of 11 runs, 2026-12-28
    "input_loopback": 14,  # median of 11 runs, 2026-12-28
    "input_loopback_dp": 40,  # median of 11 runs, 2026-12-28
    "lat_history_ring": 4,  # median of 11 runs, 2026-12-28
    "link_guard": 6,  # median of 11 runs, 2026-12-28
    "maap": 1375,  # serial, before its legs: one hosted run
    "mac_rmon": 9,  # median of 11 runs, 2026-12-28
    "map_query": 114,  # median of 11 runs, 2026-12-28
    "map_records": 163,  # median of 11 runs, 2026-12-28
    "mbx": 1686,  # serial, before its legs: one hosted run 53259172274, 2027-01-02, 1498 s, and #1431's 135 s local x 1.39
    "media_grid_align": 183,  # median of 11 runs, 2026-12-28
    "media_nco": 14,  # median of 11 runs, 2026-12-28
    "media_phase": 1400,  # serial, before its legs: its suite_timeout
    "milan_dp": 2797,  # serial, before its legs: one hosted run
    "milan_dp_gm_steps": 818,  # median of 11 runs, 2026-12-28
    "milan_dp_mclk": 2038,  # serial, before its legs: one hosted run
    "milan_dp_render": 1264,  # serial, before its legs: one hosted run
    "mmcm_servo": 722,  # median of 9 runs, 2026-12-28
    "mmcm_servo_autorepair": 160,  # median of 10 runs, 2026-12-28
    "nvm_backend": 61,  # median of 11 runs, 2026-12-28
    "nvm_cosim": 616,  # median of 10 runs, 2026-12-28
    "pair_fill": 5,  # median of 11 runs, 2026-12-28
    "pcmlpf": 4,  # median of 11 runs, 2026-12-28
    "pp_shadow": 1251,  # serial, before its legs: one hosted run
    "ptp": 25,  # median of 11 runs, 2026-12-28
    "ptp_sync": 11,  # median of 11 runs, 2026-12-28
    "ptp_ts": 133,  # median of 11 runs, 2026-12-28
    "queues": 5,  # median of 11 runs, 2026-12-28
    "reboot_ctrl": 203,  # median of 11 runs, 2026-12-28
    "render_queue": 128,  # median of 11 runs, 2026-12-28
    "rx_filter": 15,  # median of 11 runs, 2026-12-28
    "shaper_core": 5,  # median of 11 runs, 2026-12-28
    "stream_query": 170,  # median of 11 runs, 2026-12-28
    "tcam": 22,  # median of 11 runs, 2026-12-28
    "tcam_csr": 6,  # median of 11 runs, 2026-12-28
    "tdm": 5,  # median of 11 runs, 2026-12-28
    "tdm_render": 23,  # median of 11 runs, 2026-12-28
    "tkdiag": 30,  # median of 11 runs, 2026-12-28
    "tsn_fuzz": 44,  # median of 11 runs, 2026-12-28
}

#: The same for each CI leg of a divided suite, `<suite>__<leg>`.
LEG_SECONDS = {
    "clock_hold__0": 300,  # local: 2026-12-31 source run <=148 s, doubled for hosted speed, rounded up
    "clock_hold__1": 300,  # local: 2026-12-31 source run <=148 s, doubled for hosted speed, rounded up
    "capture_coherence__0": 466,  # median of 11 runs, 2026-12-28
    "capture_coherence__1": 446,  # median of 11 runs, 2026-12-28
    "capture_coherence__2": 292,  # median of 11 runs, 2026-12-28
    "capture_coherence__3": 253,  # median of 11 runs, 2026-12-28
    "capture_coherence__4": 312,  # median of 11 runs, 2026-12-28
    "capture_coherence__5": 293,  # median of 11 runs, 2026-12-28
    "capture_coherence__6": 229,  # median of 11 runs, 2026-12-28
    "capture_coherence__7": 239,  # median of 11 runs, 2026-12-28
    "follow_ring__0": 364,  # median of 11 runs, 2026-12-28
    "follow_ring__1": 746,  # median of 10 runs, 2026-12-28
    "gptp_shadow__0": 776,  # local: the signed run of 2026-12-29
    "gptp_shadow__1": 768,  # local: the signed run of 2026-12-29
    "gptp_shadow__2": 763,  # local: the signed run of 2026-12-29
    "maap__0": 300,  # median of 11 runs, 2026-12-28
    "maap__1": 280,  # median of 11 runs, 2026-12-28
    "maap__2": 224,  # median of 11 runs, 2026-12-28
    "maap__3": 269,  # median of 11 runs, 2026-12-28
    "media_phase__0": 271,  # median of 11 runs, 2026-12-28
    "media_phase__1": 331,  # median of 11 runs, 2026-12-28
    "media_phase__2": 305,  # median of 11 runs, 2026-12-28
    "mbx__0": 737,  # local: 2027-01-02, 530 s on four cores x 1.39 (1498 s hosted for about 1075 s local), rounded up
    "mbx__1": 573,  # local: 2027-01-02, 412 s on four cores x 1.39 (1498 s hosted for about 1075 s local), rounded up
    "mbx__2": 645,  # local: 2027-01-02, 464 s on four cores x 1.39 (1498 s hosted for about 1075 s local), rounded up
    "milan_dp__0": 788,  # median of 11 runs, 2026-12-28
    "milan_dp__1": 659,  # median of 11 runs, 2026-12-28
    "milan_dp__2": 147,  # median of 11 runs, 2026-12-28
    "milan_dp__3": 234,  # median of 11 runs, 2026-12-28
    "milan_dp__4": 871,  # median of 10 runs, 2026-12-28
    "milan_dp__5": 244,  # median of 11 runs, 2026-12-28
    "milan_dp__6": 717,  # median of 11 runs, 2026-12-28
    "milan_dp__7": 438,  # median of 11 runs, 2026-12-28
    "milan_dp_mclk__0": 897,  # median of 11 runs, 2026-12-28
    "milan_dp_mclk__1": 682,  # median of 11 runs, 2026-12-28
    "milan_dp_mclk__2": 809,  # median of 11 runs, 2026-12-28
    "milan_dp_mclk__3": 434,  # median of 11 runs, 2026-12-28
    "milan_dp_render__0": 545,  # median of 11 runs, 2026-12-28
    "milan_dp_render__1": 78,  # median of 11 runs, 2026-12-28
    "milan_dp_render__2": 697,  # median of 11 runs, 2026-12-28
    "milan_dp_render__3": 102,  # median of 11 runs, 2026-12-28
    "pp_shadow__0": 243,  # median of 11 runs, 2026-12-28
    "pp_shadow__1": 259,  # median of 10 runs, 2026-12-28
    "pp_shadow__2": 326,  # median of 11 runs, 2026-12-28
    "pp_shadow__3": 333,  # median of 11 runs, 2026-12-28
}

#: Suites whose SUITE_SECONDS figure is provisional: the wall clock the driver's suite_timeout gives a new suite,
#: until the change's own hosted run measures it (step 3 of suite_shards.py's new-suite steps).
PROVISIONAL_SUITES: frozenset[str] = frozenset({"gptp_ab"})
