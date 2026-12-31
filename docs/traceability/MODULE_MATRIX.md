<!--
SPDX-FileCopyrightText: 2026 Kebag Logic
SPDX-License-Identifier: CERN-OHL-W-2.0
-->
# Module ↔ spec ↔ test traceability matrix

**GENERATED — do not hand-edit.** `python3 docs/traceability/gen_module_matrix.py`
(regenerate on any RTL/TB tree change; `--check` gates staleness **and the untested-count ratchet** in CI).

Every module in `hdl/` mapped to its spec family, the clause(s) it
appears against in the clause matrices, and the testbench(es) that
compile it. A module with no testbench is an **⚪ UNTESTED** row —
that is the coverage gap this matrix exists to make visible.

The count of ⚪ rows is ratcheted by [`untested.budget`](untested.budget): a normal run only ever lowers
it, and `--check` fails when the live count exceeds it — so a new
module without a testbench breaks the gate instead of quietly
growing the backlog. The one escape is a 🗄️ **ARCHIVED** banner
marker in the module's own file, which states *why* no open-flow
test is possible and is reproduced verbatim below.

Legend: ✅ dedicated Verilator TB · ➰ exercised transitively in a broader TB's design · 🔬 in the tsn_fuzz field campaign · 📦 package · 🗄️ archived by a stated decision · ⚪ not compiled by any TB.

**Totals:** 97 modules · 96 with a dedicated TB · 0 exercised-only · 32 field-fuzzed · 0 archived · **0 not in any TB**

## Coverage by spec family

*Which family is thinnest on dedicated testbenches?* — the ordering the tables below cannot show. Weakest first.

```mermaid
xychart-beta
    title "Modules per spec family: dedicated testbenches vs total"
    x-axis ["ieee1722", "ieee17221", "ieee8021q", "ieee8021as", "common", "milan"]
    y-axis "modules" 0 --> 42
    bar [41, 1, 8, 10, 10, 27]
    bar [40, 1, 8, 10, 10, 27]
```

The solid bar is the modules carrying a dedicated Verilator testbench; the pale sliver above it is the shortfall against the family total. Exact numbers, including the archived and fuzzed columns the chart cannot show:

| family | modules | ✅ dedicated TB | ➰ exercised only | 🔬 field-fuzzed | 🗄️ archived | ⚪ untested |
|---|---|---|---|---|---|---|
| IEEE 1722 (AVTP) | 41 | 40 | 0 | 31 | 0 | 0 |
| IEEE 1722.1 (ATDECC) | 1 | 1 | 0 | 0 | 0 | 0 |
| IEEE 802.1Q | 8 | 8 | 0 | 0 | 0 | 0 |
| IEEE 802.1AS | 10 | 10 | 0 | 0 | 0 | 0 |
| Common / integration | 10 | 10 | 0 | 0 | 0 | 0 |
| Milan integration | 27 | 27 | 0 | 0 | 0 | 0 |

## IEEE 1722.1 (ATDECC)

_TX arbitration only - the ADP / ACMP / AECP engines are the protocol-processor submodule's_

| module | file | test | clauses |
|---|---|---|---|
| ✅ `adp_tx_arbiter` | `ieee17221/adp/adp_tx_arbiter.sv` | `adp_tx` · `gptp_txts` · `milan_dp` · ➰capture_coherence,milan_dp_mclk,milan_dp_render | -- |

## IEEE 1722 (AVTP)

_AAF / CRF / MAAP / AVTP common_

| module | file | test | clauses |
|---|---|---|---|
| ✅ `KL_aaf_capture_i2s` | `ieee1722/aaf/KL_aaf_capture_i2s.sv` | `aaf` · `media_phase` · `milan_dp` · ➰capture_coherence,milan_dp_mclk,milan_dp_render · 🔬`make aaf` | -- |
| ✅ `KL_aaf_latency_tap_bank` | `ieee1722/aaf/KL_aaf_latency_tap_bank.sv` | `aaf_latency_tap_bank` · `milan_dp` · ➰capture_coherence,milan_dp_mclk,milan_dp_render · 🔬`make aaf` | -- |
| ✅ `KL_aaf_latency_chain` | `ieee1722/aaf/KL_aaf_latency_taps.sv` | `aaf_latency_tap_bank` · `aaf_latency_taps` · `milan_dp` · 🔬`make aaf` | -- |
| ✅ `KL_aaf_packetizer` | `ieee1722/aaf/KL_aaf_packetizer.sv` | `aaf` · `aaf_audio_loop` · `capture_coherence` · `chmap_capture` · `input_loopback` · `media_phase` · `milan_dp` · `tdm` · ➰milan_dp_mclk,milan_dp_render · 🔬`make aaf` | 35.2.2.8.4, 4.3.3.2, 802.3 |
| ✅ `KL_aaf_rx_depacketizer` | `ieee1722/aaf/KL_aaf_rx_depacketizer.sv` | `aaf_audio_loop` · `avtp_rxmon` · `clock_hold` · `input_loopback` · `milan_dp` · `tsn_fuzz` · ➰capture_coherence,milan_dp_mclk,milan_dp_render · 🔬`make aaf` | -- |
| ✅ `KL_aes3_rx` | `ieee1722/aaf/KL_aes3_rx.sv` | `aes3` · 🔬`make aaf` | -- |
| ✅ `KL_aes3_tx` | `ieee1722/aaf/KL_aes3_tx.sv` | `aes3` · 🔬`make aaf` | -- |
| ✅ `KL_chan_map_capture` | `ieee1722/aaf/KL_chan_map_capture.sv` | `capture_coherence` · `chmap_capture` · `follow_ring` · `input_loopback` · `media_grid_align` · `media_phase` · `milan_dp` · ➰milan_dp_mclk,milan_dp_render · 🔬`make aaf` | -- |
| ✅ `KL_chan_map_render` | `ieee1722/aaf/KL_chan_map_render.sv` | `chmap_render` · `media_phase` · `milan_dp` · ➰capture_coherence,milan_dp_mclk,milan_dp_render · 🔬`make aaf` | -- |
| ✅ `KL_i2s_feed_mux` | `ieee1722/aaf/KL_i2s_feed_mux.sv` | `milan_dp` · ➰capture_coherence,milan_dp_mclk,milan_dp_render · 🔬`make aaf` | -- |
| ✅ `KL_i2s_playback` | `ieee1722/aaf/KL_i2s_playback.sv` | `i2spb` · `milan_dp` · `mmcm_servo` · ➰capture_coherence,milan_dp_mclk,milan_dp_render · 🔬`make aaf` | -- |
| ✅ `KL_lat_history_ring` | `ieee1722/aaf/KL_lat_history_ring.sv` | `lat_history_ring` · 🔬`make aaf` | -- |
| ✅ `KL_media_adv` | `ieee1722/aaf/KL_media_adv.sv` | `milan_dp` · 🔬`make aaf` | -- |
| ✅ `KL_pair_blend` | `ieee1722/aaf/KL_pair_blend.sv` | `media_phase` · `milan_dp` · `pair_fill` · ➰capture_coherence,milan_dp_mclk,milan_dp_render · 🔬`make aaf` | -- |
| ✅ `KL_pair_zero_fill` | `ieee1722/aaf/KL_pair_zero_fill.sv` | `milan_dp` · `pair_fill` · ➰capture_coherence,milan_dp_mclk,milan_dp_render · 🔬`make aaf` | -- |
| ✅ `KL_pcm_lpf` | `ieee1722/aaf/KL_pcm_lpf.sv` | `milan_dp` · `pcmlpf` · ➰capture_coherence,milan_dp_mclk,milan_dp_render · 🔬`make aaf` | -- |
| ✅ `KL_pcm_route` | `ieee1722/aaf/KL_pcm_route.sv` | `avtp_rxmon` · `milan_dp` · ➰capture_coherence,milan_dp_mclk,milan_dp_render · 🔬`make aaf` | -- |
| ✅ `KL_render_queue` | `ieee1722/aaf/KL_render_queue.sv` | `clock_hold` · `follow_ring` · `input_loopback` · `media_phase` · `milan_dp` · `render_queue` · ➰capture_coherence,milan_dp_mclk,milan_dp_render · 🔬`make aaf` | -- |
| ✅ `KL_tdm_capture` | `ieee1722/aaf/KL_tdm_capture.sv` | `milan_dp` · `tdm` · ➰capture_coherence,milan_dp_mclk,milan_dp_render · 🔬`make aaf` | -- |
| ✅ `KL_tdm_capture_master` | `ieee1722/aaf/KL_tdm_capture_master.sv` | `capture_coherence` · `media_phase` · `milan_dp` · `tdm` · `tdm_render` · ➰milan_dp_mclk,milan_dp_render · 🔬`make aaf` | -- |
| ✅ `KL_tdm_render` | `ieee1722/aaf/KL_tdm_render.sv` | `milan_dp` · `tdm_render` · ➰capture_coherence,milan_dp_mclk,milan_dp_render · 🔬`make aaf` | -- |
| ✅ `KL_tdm_render_master` | `ieee1722/aaf/KL_tdm_render_master.sv` | `media_phase` · `milan_dp` · `milan_dp_render` · `tdm_render` · ➰capture_coherence,milan_dp_mclk · 🔬`make aaf` | -- |
| ✅ `KL_tone_gen` | `ieee1722/aaf/KL_tone_gen.sv` | `chmap_capture` · `milan_dp` · ➰capture_coherence,milan_dp_mclk,milan_dp_render · 🔬`make aaf` | -- |
| ✅ `aaf_talker_i2s` | `ieee1722/aaf/aaf_talker_i2s.sv` | `aaf` · `milan_dp` · 🔬`make aaf` | -- |
| 🔬 `KL_avtp_common_parser` | `ieee1722/avtp/KL_avtp_common_parser.sv` | 🔬`make aaf` | -- |
| ✅ `KL_avtp_rx_monitor` | `ieee1722/avtp/KL_avtp_rx_monitor.sv` | `aaf_audio_loop` · `avtp_rxmon` · `input_loopback` · `milan_dp` · `tsn_fuzz` · 🔬`make aaf` | -- |
| ✅ `KL_avtp_rx_monitor_ctx` | `ieee1722/avtp/KL_avtp_rx_monitor_ctx.sv` | `avtp_rxmon` · `milan_dp` · ➰capture_coherence,milan_dp_mclk,milan_dp_render · 🔬`make aaf` | -- |
| ✅ `KL_media_clock_restart` | `ieee1722/avtp/KL_media_clock_restart.sv` | `milan_dp` · `tkdiag` · ➰capture_coherence,milan_dp_mclk,milan_dp_render · 🔬`make aaf` | -- |
| ✅ `KL_stream_table` | `ieee1722/avtp/KL_stream_table.sv` | `avtp_parser` · `avtp_rxmon` · `avtp_stream` · `milan_dp` · ➰capture_coherence,milan_dp_mclk,milan_dp_render · 🔬`make aaf` | -- |
| ✅ `KL_talker_diag_ctx` | `ieee1722/avtp/KL_talker_diag_ctx.sv` | `milan_dp` · `tkdiag` · ➰capture_coherence,milan_dp_mclk,milan_dp_render · 🔬`make aaf` | -- |
| ✅ `avtp_stream_parser` | `ieee1722/avtp/avtp_stream_parser.sv` | `aaf_audio_loop` · `avtp_parser` · `avtp_rxmon` · `avtp_stream` · `input_loopback` · `milan_dp` · `tsn_fuzz` · ➰capture_coherence,milan_dp_mclk,milan_dp_render · 🔬`make aaf` | -- |
| 📦 `avtp_subtype_pkg` | `ieee1722/avtp/avtp_subtype_pkg.sv` | 🔬`make aaf` | -- |
| ✅ `KL_aaf_clock_meter` | `ieee1722/crf/KL_aaf_clock_meter.sv` | `aaf_clock_meter` · `clock_hold` · `follow_ring` · `milan_dp` · `milan_dp_mclk` · ➰capture_coherence,milan_dp_render | -- |
| ✅ `KL_crf_rx` | `ieee1722/crf/KL_crf_rx.sv` | `aaf_clock_meter` · `clock_hold` · `crf_rx` · `follow_ring` · `media_phase` · `milan_dp` · ➰capture_coherence,milan_dp_mclk,milan_dp_render | -- |
| ✅ `KL_crf_tx` | `ieee1722/crf/KL_crf_tx.sv` | `crf_tx` · `media_phase` · `milan_dp` · ➰capture_coherence,milan_dp_mclk,milan_dp_render | 35.2.2.8.4, 4.3.3.2, 802.3 |
| ✅ `KL_media_clock_hold` | `ieee1722/crf/KL_media_clock_hold.sv` | `clock_hold` · `milan_dp` · ➰capture_coherence,milan_dp_mclk,milan_dp_render | -- |
| ✅ `KL_media_domain_event` | `ieee1722/crf/KL_media_domain_event.sv` | `clock_hold` · `follow_ring` · `media_phase` · `milan_dp` · ➰capture_coherence,milan_dp_mclk,milan_dp_render | -- |
| ✅ `KL_media_grid_align` | `ieee1722/crf/KL_media_grid_align.sv` | `capture_coherence` · `follow_ring` · `media_grid_align` · `milan_dp` · ➰milan_dp_mclk,milan_dp_render | -- |
| 📦 `KL_media_if_latency_pkg` | `ieee1722/crf/KL_media_if_latency_pkg.sv` | -- | -- |
| ✅ `KL_media_nco` | `ieee1722/crf/KL_media_nco.sv` | `capture_coherence` · `follow_ring` · `media_grid_align` · `media_nco` · `milan_dp` · ➰milan_dp_mclk,milan_dp_render | -- |
| ✅ `KL_mmcm_drp_servo` | `ieee1722/crf/KL_mmcm_drp_servo.sv` | `aaf_clock_meter` · `clock_hold` · `crf_rx` · `follow_ring` · `media_phase` · `milan_dp` · `mmcm_servo` · `mmcm_servo_autorepair` · ➰capture_coherence,milan_dp_mclk,milan_dp_render | -- |
| ✅ `KL_mtt_round` | `ieee1722/crf/KL_mtt_round.sv` | `media_phase` · `milan_dp` · ➰capture_coherence,milan_dp_mclk,milan_dp_render | -- |
| ✅ `KL_maap` | `ieee1722/maap/KL_maap.sv` | `maap` · `milan_dp` · ➰capture_coherence,milan_dp_mclk,milan_dp_render | -- |

## IEEE 802.1Q

_TS/CBS shaping · VLAN/TCAM filtering (SRP/MRP is the protocol-processor submodule's)_

| module | file | test | clauses |
|---|---|---|---|
| ✅ `rx_mac_filter` | `ieee8021q/filtering/rx_mac_filter.sv` | `milan_dp` · `rx_filter` · `tcam_csr` · ➰capture_coherence,milan_dp_mclk,milan_dp_render | -- |
| ✅ `tcam` | `ieee8021q/filtering/tcam.sv` | `milan_dp` · `rx_filter` · `tcam` · `tcam_csr` · ➰capture_coherence,milan_dp_mclk,milan_dp_render | -- |
| ✅ `credit_based_shaper` | `ieee8021q/ts/credit_based_shaper.sv` | `cbs` · `controller_rate` · `datapath` · `shaper_core` | -- |
| ✅ `traffic_class_map` | `ieee8021q/ts/traffic_class_map.sv` | `classifier` · `cls` · `controller_rate` · `datapath` | -- |
| ✅ `traffic_classifier` | `ieee8021q/ts/traffic_classifier.sv` | `classifier` · `controller_rate` · `datapath` | -- |
| ✅ `traffic_controller_802_1q` | `ieee8021q/ts/traffic_controller_802_1q.sv` | `controller_rate` · `datapath` | -- |
| ✅ `traffic_queues` | `ieee8021q/ts/traffic_queues.sv` | `controller_rate` · `datapath` · `queues` | -- |
| ✅ `traffic_shaping_core` | `ieee8021q/ts/traffic_shaping_core.sv` | `controller_rate` · `datapath` · `shaper_core` | -- |

## IEEE 802.1AS

_gPTP timestamping / pdelay / sync_

| module | file | test | clauses |
|---|---|---|---|
| ✅ `KL_gptp_gmii_launch` | `ieee8021as/gptp_plane/KL_gptp_gmii_launch.sv` | `gptp_ab` · `gptp_shadow` · `gptp_tables` · `gptp_tsu` · `gptp_txts` · `tsn_fuzz` | 8.4.3 |
| ✅ `KL_gptp_shadow` | `ieee8021as/gptp_plane/KL_gptp_shadow.sv` | `gptp_ab` · `gptp_shadow` · `gptp_tables` · `gptp_txts` · `milan_dp` · `tsn_fuzz` · ➰capture_coherence,milan_dp_mclk,milan_dp_render | 8.4.3 |
| ✅ `KL_gptp_txret` | `ieee8021as/gptp_plane/KL_gptp_txret.sv` | `gptp_ab` · `gptp_shadow` · `gptp_tables` · `gptp_tsu` · `gptp_txts` · `milan_dp` · `tsn_fuzz` · ➰capture_coherence,milan_dp_mclk,milan_dp_render | 8.4.3 |
| ✅ `KL_gptp_txticket` | `ieee8021as/gptp_plane/KL_gptp_txticket.sv` | `gptp_ab` · `gptp_shadow` · `gptp_tables` · `gptp_txts` · `milan_dp` · `tsn_fuzz` · ➰capture_coherence,milan_dp_mclk,milan_dp_render | -- |
| ✅ `KL_gptp_tsu` | `ieee8021as/gptp_tsu/KL_gptp_tsu.sv` | `gptp_tsu` | -- |
| 📦 `KL_gptp_tsu_pkg` | `ieee8021as/gptp_tsu/KL_gptp_tsu_pkg.sv` | -- | -- |
| ✅ `KL_ptp_clock_validity` | `ieee8021as/ptp_timestamp/KL_ptp_clock_validity.sv` | `clkvalid` · `clock_hold` · `gptp_ab` · `gptp_shadow` · `gptp_tables` · `milan_dp` · `milan_dp_mclk` · `tsn_fuzz` · ➰capture_coherence,milan_dp_render | -- |
| ✅ `ptp_csr_sync` | `ieee8021as/ptp_timestamp/ptp_csr_sync.sv` | `gptp_ab` · `milan_dp` · `ptp_sync` · `ptp_ts` · ➰capture_coherence,milan_dp_mclk,milan_dp_render | -- |
| ✅ `ptp_ts_core` | `ieee8021as/ptp_timestamp/ptp_ts_core.sv` | `ptp_ts` | -- |
| ✅ `ptp_ts_top` | `ieee8021as/ptp_timestamp/ptp_ts_top.sv` | `ptp_ts` | -- |
| ✅ `timestamp_counter` | `ieee8021as/ptp_timestamp/timestamp_counter.sv` | `gptp_ab` · `gptp_plane` · `gptp_shadow` · `gptp_tables` · `gptp_txts` · `milan_dp` · `ptp` · `ptp_ts` · `tsn_fuzz` · ➰capture_coherence,milan_dp_mclk,milan_dp_render | 8.2 |

## Common / integration

_CSR, CDC, RMON, utilities_

| module | file | test | clauses |
|---|---|---|---|
| ✅ `KL_link_guard` | `common/KL_link_guard.sv` | `gptp_ab` · `gptp_shadow` · `gptp_tables` · `gptp_txts` · `link_guard` · `milan_dp` · `tsn_fuzz` · ➰capture_coherence,milan_dp_mclk,milan_dp_render | -- |
| ✅ `axis_mux_rr_2in_1out` | `common/axis_mux_rr_2in_1out.sv` | `ptp_ts` | -- |
| ✅ `cdc_handshake` | `common/cdc_handshake.sv` | `aaf_clock_meter` · `cdc` · `clock_hold` · `crf_rx` · `follow_ring` · `gptp_ab` · `gptp_shadow` · `gptp_tables` · `gptp_tsu` · `gptp_txts` · `media_phase` · `milan_dp` · `mmcm_servo` · `mmcm_servo_autorepair` · `ptp_ts` · `tsn_fuzz` · ➰capture_coherence,milan_dp_mclk,milan_dp_render | -- |
| ✅ `cdc_pair_fifo` | `common/cdc_pair_fifo.sv` | `aaf` · `aes3` · `capture_coherence` · `i2spb` · `media_phase` · `milan_dp` · `milan_dp_render` · `mmcm_servo` · `tdm` · `tdm_render` · ➰milan_dp_mclk | -- |
| ✅ `cdc_pulse` | `common/cdc_pulse.sv` | `aaf_clock_meter` · `aes3` · `cdc` · `clock_hold` · `crf_rx` · `follow_ring` · `gptp_ab` · `gptp_shadow` · `gptp_tables` · `gptp_tsu` · `gptp_txts` · `i2spb` · `mac_rmon` · `media_phase` · `milan_dp` · `mmcm_servo` · `mmcm_servo_autorepair` · `ptp_ts` · `tsn_fuzz` · ➰capture_coherence,milan_dp_mclk,milan_dp_render | -- |
| 📦 `ethernet_packet_pkg` | `common/ethernet_packet_pkg.sv` | -- | -- |
| ✅ `tx_ifg_gasket` | `common/tx_ifg_gasket.sv` | `adp_tx` · `ifg` · `milan_dp` · ➰capture_coherence,milan_dp_mclk,milan_dp_render | -- |
| ✅ `milan_csr` | `common/csr/milan_csr.sv` | `csr` · `milan_dp` · `milan_dp_mclk` · ➰capture_coherence,milan_dp_render | -- |
| ✅ `KL_mac_rmon_events` | `common/eth_event_counter/KL_mac_rmon_events.sv` | `mac_rmon` | -- |
| ✅ `ethernet_events` | `common/eth_event_counter/ethernet_events.sv` | `gptp_txts` · `milan_dp` · ➰capture_coherence,milan_dp_mclk,milan_dp_render | -- |
| ✅ `event_counter` | `common/eth_event_counter/event_counter.sv` | `gptp_txts` · `milan_dp` · ➰capture_coherence,milan_dp_mclk,milan_dp_render | -- |

## Milan integration

_datapath + top wrappers_

| module | file | test | clauses |
|---|---|---|---|
| ✅ `KL_chi_core` | `milan/chi/KL_chi_core.sv` | `chi` · `mbx` | -- |
| 📦 `KL_chi_pkg` | `milan/chi/KL_chi_pkg.sv` | -- | -- |
| ✅ `KL_chi_regs` | `milan/chi/KL_chi_regs.sv` | `chi` · `mbx` | -- |
| ✅ `KL_chi_top` | `milan/chi/KL_chi_top.sv` | `chi` · `mbx` | -- |
| ✅ `KL_mbx` | `milan/mailbox/KL_mbx.sv` | `chi` · `mbx` · `milan_dp` | -- |
| ✅ `KL_mbx_axil` | `milan/mailbox/KL_mbx_axil.sv` | `chi` · `mbx` | -- |
| ✅ `KL_mbx_cdc` | `milan/mailbox/KL_mbx_cdc.sv` | `milan_dp` | -- |
| ✅ `KL_mbx_cdc_window` | `milan/mailbox/KL_mbx_cdc_window.sv` | `milan_dp` | -- |
| ✅ `KL_mbx_dma` | `milan/mailbox/KL_mbx_dma.sv` | `chi` · `mbx` | -- |
| ✅ `KL_mbx_evt` | `milan/mailbox/KL_mbx_evt.sv` | `chi` · `mbx` · `milan_dp` | -- |
| 📦 `KL_mbx_pkg` | `milan/mailbox/KL_mbx_pkg.sv` | -- | -- |
| ✅ `KL_mbx_ring` | `milan/mailbox/KL_mbx_ring.sv` | `chi` · `mbx` · `milan_dp` | -- |
| ✅ `KL_mbx_rx` | `milan/mailbox/KL_mbx_rx.sv` | `chi` · `mbx` · `milan_dp` | -- |
| ✅ `KL_mbx_tx` | `milan/mailbox/KL_mbx_tx.sv` | `chi` · `mbx` · `milan_dp` | -- |
| ✅ `KL_mbx_wb` | `milan/mailbox/KL_mbx_wb.sv` | `chi` · `mbx` | -- |
| ✅ `KL_chan_maps` | `milan/map/KL_chan_maps.sv` | `capture_coherence` · `milan_dp` · `milan_dp_render` · ➰milan_dp_mclk | -- |
| 📦 `KL_map_pkg` | `milan/map/KL_map_pkg.sv` | -- | -- |
| ✅ `KL_map_records` | `milan/map/KL_map_records.sv` | `map_records` · `milan_dp` · ➰capture_coherence,milan_dp_mclk,milan_dp_render | -- |
| ✅ `KL_ctl_tx_fifo` | `milan/KL_ctl_tx_fifo.sv` | `adp_tx` · `milan_dp` · ➰capture_coherence,milan_dp_mclk,milan_dp_render | -- |
| ✅ `KL_ctrl_split` | `milan/KL_ctrl_split.sv` | `milan_dp` · ➰capture_coherence,milan_dp_mclk,milan_dp_render | -- |
| ✅ `KL_mac_tx_gate` | `milan/KL_mac_tx_gate.sv` | `adp_tx` · `milan_dp` · ➰capture_coherence,milan_dp_mclk,milan_dp_render | -- |
| ✅ `KL_nvm_backend` | `milan/KL_nvm_backend.sv` | `milan_dp` · `nvm_backend` · `nvm_cosim` · ➰capture_coherence,milan_dp_mclk,milan_dp_render | -- |
| ✅ `KL_pp_maap_shim` | `milan/KL_pp_maap_shim.sv` | `milan_dp` · ➰capture_coherence,milan_dp_mclk,milan_dp_render | -- |
| ✅ `KL_pp_shadow` | `milan/KL_pp_shadow.sv` | `milan_dp` · ➰capture_coherence,milan_dp_mclk,milan_dp_render | 34.3, 34.4 |
| ✅ `KL_reboot_ctrl` | `milan/KL_reboot_ctrl.sv` | `gptp_txts` · `milan_dp` · `reboot_ctrl` · ➰capture_coherence,milan_dp_mclk,milan_dp_render | -- |
| ✅ `milan_datapath` | `milan/milan_datapath.sv` | `capture_coherence` · `milan_dp` · `milan_dp_mclk` · `milan_dp_render` | 34.4, 35.2.2.8.4, 35.2.7, 4.3.3.2 |
| ✅ `KL_counter_query` | `milan/query/KL_counter_query.sv` | `counter_query` · `milan_dp` · ➰capture_coherence,milan_dp_mclk,milan_dp_render | -- |
| ✅ `KL_ctr_change_arb` | `milan/query/KL_ctr_change_arb.sv` | `ctr_change_arb` · `milan_dp` · ➰capture_coherence,milan_dp_mclk,milan_dp_render | -- |
| ✅ `KL_map_query` | `milan/query/KL_map_query.sv` | `map_query` · `milan_dp` · ➰capture_coherence,milan_dp_mclk,milan_dp_render | -- |
| 📦 `KL_query_pkg` | `milan/query/KL_query_pkg.sv` | -- | -- |
| ✅ `KL_stream_query` | `milan/query/KL_stream_query.sv` | `milan_dp` · `stream_query` · ➰capture_coherence,milan_dp_mclk,milan_dp_render | -- |

