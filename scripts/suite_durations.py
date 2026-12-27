# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The Verilator sweep's duration table: hosted seconds per default suite, and which figures are provisional.

scripts/suite_shards.py balances the CI workers from it; this file holds only the data, so a change that adds or
re-measures a suite edits it alone. The rules for a figure, and the new-suite steps, are suite_shards.py's module
docstring; its self-test checks the table against the discovered inventory and each provisional figure against the
driver's suite_timeout.
"""

#: #727: hosted seconds per default suite, rounded up, by suite_shards.py's rule. Dev run 38217650945 at
#: c6bd08c6, all five Verilator workers, except `maap`: #696 lengthens it, measured on its worker 1/5 in run 38208503834
#: at 26e2748f (dev's own window was 185 s), and `gptp_tables` (#713): the larger of its hosted windows, worker 0/6 of
#: dev run 38601263345 at f6260253, where that worker passed all eight of its suites (its pull-request run 38538854504
#: at 7fb3664b measured 474 s). `media_phase` (#781) keeps its 1400 s suite_timeout figure, above its own hosted window:
#: 582 s passing on worker 4/17 of pull-request run 40131149135 at 8a4fa2f9 (job 120983200812, whose suite step ran 655
#: s for its four suites), while three earlier hosted windows ran past 900 s to TIMEOUT, so its variance is wide.
#: #799: the ruled replay set (CI_WORKFLOWS.md) but media_phase carries its largest window in runs 40724689169 and
#: 40740015218; follow_ring 1493 s, dev run 40460559108. #998 raises what its three runs exceeded (CI_WORKFLOWS.md).
SUITE_SECONDS = {
    "aaf": 77,
    "aaf_audio_loop": 22,
    "aaf_clock_meter": 1055,
    "aaf_latency_tap_bank": 16,
    "aaf_latency_taps": 15,
    "adp_tx": 1105,  # with #1118 and #1174, shard 22/29 of run 52045858738
    "aes3": 6,
    "avtp_parser": 27,
    "avtp_rxmon": 455,
    "avtp_stream": 11,
    "capture_coherence": 1737,
    "cbs": 6,
    "cdc": 6,
    "chmap_capture": 176,
    "chmap_render": 6,
    "chi": 240,
    "classifier": 6,
    "clkvalid": 18,
    "cls": 6,
    "controller_rate": 9,
    "counter_query": 240,
    "crf_rx": 832,
    "crf_tx": 6,
    "csr": 329,
    "csr_page": 125,  # shard 16/29 of run 52045858738
    "ctr_change_arb": 240,
    "datapath": 6,
    "eth_tx_reset": 6,
    "follow_ring": 1493,
    "fw_service_budget": 2,
    "gptp_plane": 784,
    "gptp_shadow": 679,  # #1008: max(672, 679), runs 45735453538 and 45755846909 at gptp-processor 3ce71b76
    "gptp_tables": 568,
    "gptp_txts": 107,
    "i2spb": 15,
    "ifg": 6,
    "input_loopback": 300,
    "input_loopback_dp": 300,
    "lat_history_ring": 6,
    "link_guard": 7,
    "maap": 1375,
    "mac_rmon": 12,
    "map_query": 360,
    "map_records": 145,  # shard 21/29 of run 52045858738
    "mbx": 299,
    "media_grid_align": 255,
    "media_nco": 17,
    "media_phase": 1400,
    "milan_dp": 2797,
    "milan_dp_gm_steps": 926,
    "milan_dp_mclk": 2038,
    "milan_dp_render": 1264,
    "mmcm_servo": 1145,
    "mmcm_servo_autorepair": 295,  # #1192: 209 s local, cold on four CPUs, x the #998 factor 1.41, until hosted
    "nvm_backend": 38,
    "nvm_cosim": 801,
    "pair_fill": 6,
    "pcmlpf": 6,
    "pp_shadow": 1251,
    "ptp": 26,
    "ptp_sync": 11,
    "ptp_ts": 127,
    "queues": 6,
    "reboot_ctrl": 300,
    "render_queue": 126,
    "rx_filter": 18,
    "shaper_core": 7,
    "stream_query": 720,
    "tcam": 29,
    "tcam_csr": 6,
    "tdm": 7,
    "tdm_render": 21,
    "tkdiag": 28,
    "tsn_fuzz": 62,
}

#: Suites whose SUITE_SECONDS figure is provisional: the wall clock the driver's suite_timeout gives a new suite,
#: until the change's own hosted run measures it (step 3 of suite_shards.py's new-suite steps).
PROVISIONAL_SUITES: frozenset[str] = frozenset({"chi", "counter_query", "ctr_change_arb",
                                                "input_loopback", "input_loopback_dp", "map_query",
                                                "reboot_ctrl", "stream_query"})
