<!--
SPDX-FileCopyrightText: 2026 Kebag Logic
SPDX-License-Identifier: CERN-OHL-W-2.0
-->
# `ieee8021as/ptp_timestamp` -- modules & test coverage

**GENERATED** by `docs/traceability/gen_module_matrix.py` -- do not
hand-edit. Part of the IEEE 802.1AS family; rolled up in
[`docs/traceability/MODULE_MATRIX.md`](../../../docs/traceability/MODULE_MATRIX.md).

| module | file | test | clauses |
|---|---|---|---|
| ✅ `KL_ptp_clock_validity` | `KL_ptp_clock_validity.sv` | `clkvalid` · `clock_hold` · `gptp_ab` · `gptp_shadow` · `gptp_tables` · `milan_dp` · `milan_dp_mclk` · `tsn_fuzz` · ➰capture_coherence,milan_dp_render | -- |
| ✅ `ptp_csr_sync` | `ptp_csr_sync.sv` | `gptp_ab` · `milan_dp` · `ptp_sync` · `ptp_ts` · ➰capture_coherence,milan_dp_mclk,milan_dp_render | -- |
| ✅ `ptp_ts_core` | `ptp_ts_core.sv` | `ptp_ts` | -- |
| ✅ `ptp_ts_top` | `ptp_ts_top.sv` | `ptp_ts` | -- |
| ✅ `timestamp_counter` | `timestamp_counter.sv` | `gptp_ab` · `gptp_plane` · `gptp_shadow` · `gptp_tables` · `gptp_txts` · `milan_dp` · `ptp` · `ptp_ts` · `tsn_fuzz` · ➰capture_coherence,milan_dp_mclk,milan_dp_render | 8.2 |
