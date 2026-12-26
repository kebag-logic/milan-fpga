<!--
SPDX-FileCopyrightText: 2026 Kebag Logic
SPDX-License-Identifier: CERN-OHL-W-2.0
-->
# `milan/milan` -- modules & test coverage

**GENERATED** by `docs/traceability/gen_module_matrix.py` -- do not
hand-edit. Part of the Milan integration family; rolled up in
[`docs/traceability/MODULE_MATRIX.md`](../../docs/traceability/MODULE_MATRIX.md).

| module | file | test | clauses |
|---|---|---|---|
| ✅ `KL_ctl_tx_fifo` | `KL_ctl_tx_fifo.sv` | `adp_tx` · `milan_dp` · ➰capture_coherence,milan_dp_mclk,milan_dp_render | -- |
| ✅ `KL_ctrl_split` | `KL_ctrl_split.sv` | `milan_dp` · ➰capture_coherence,milan_dp_mclk,milan_dp_render | -- |
| ✅ `KL_mac_tx_gate` | `KL_mac_tx_gate.sv` | `adp_tx` · `milan_dp` · ➰capture_coherence,milan_dp_mclk,milan_dp_render | -- |
| ✅ `KL_nvm_backend` | `KL_nvm_backend.sv` | `milan_dp` · `nvm_backend` · `nvm_cosim` · ➰capture_coherence,milan_dp_mclk,milan_dp_render | -- |
| ✅ `KL_pp_maap_shim` | `KL_pp_maap_shim.sv` | `milan_dp` · ➰capture_coherence,milan_dp_mclk,milan_dp_render | -- |
| ✅ `KL_pp_shadow` | `KL_pp_shadow.sv` | `milan_dp` · ➰capture_coherence,milan_dp_mclk,milan_dp_render | 34.3, 34.4 |
| ✅ `KL_reboot_ctrl` | `KL_reboot_ctrl.sv` | `gptp_txts` · `milan_dp` · `reboot_ctrl` · ➰capture_coherence,milan_dp_mclk,milan_dp_render | -- |
| ✅ `milan_datapath` | `milan_datapath.sv` | `capture_coherence` · `milan_dp` · `milan_dp_mclk` · `milan_dp_render` | 34.4, 35.2.2.8.4, 35.2.7, 4.3.3.2 |
