# README-parameters: `KL_ctr_change_arb`, `KL_counter_query`, `KL_query_pkg`

Filled from the [parameters template](../../../docs/templates/README-parameters.template.md).

Module(s): `hdl/milan/query/KL_ctr_change_arb.sv`, `hdl/milan/query/KL_counter_query.sv`, and the package
`hdl/milan/query/KL_query_pkg.sv`
Instantiated by: `hdl/milan/milan_datapath.sv` (`u_ctr_arb`, `u_ctr_query`), in both control placements.

The modules' pages are [doc/KL_ctr_change_arb.md](doc/KL_ctr_change_arb.md) and
[doc/KL_counter_query.md](doc/KL_counter_query.md).

## Contents

- **[Parameters](#parameters)** -- The ten parameters of the two modules, all set by `milan_datapath`, none with a default.
- **[Derived localparams that matter](#derived-localparams-that-matter)** -- The arbiter's sources and pointer, the face's masks and columns, and the package's descriptor types.
- **[Cross-parameter / cross-module pairings (STRICT)](#cross-parameter--cross-module-pairings-strict)** -- The rows the processor keeps, the read ports the face drives, and the descriptor types both name.
- **[Validation](#validation)** -- Where each value is checked, and which ones are not.

## Parameters

| Parameter | Type / valid range | Default | Set by (instantiation site) | Config-schema origin | Notes |
|-----------|--------------------|---------|-----------------------------|----------------------|-------|
| `PP_CTR_SIN_N_C` | `int unsigned`, at least 1 | none | `milan_datapath:u_ctr_arb`, its `PP_CTR_SIN_N_C`: `N_STREAMS`, plus 1 when `ACMP_SINKS_C > N_STREAMS` | (builder policy): `N_STREAMS` from the stream count, the CRF input from the generated shape header | the served STREAM_INPUT rows; one pending bit each |
| `ACMP_SRC_C` | `int`, at least 1 | none | `milan_datapath:u_ctr_arb`, its `ACMP_SRC_C` (`ADP_TALKER_SRC_C`) | (builder policy): the generated shape header | the STREAM_OUTPUT rows; one pending bit each |
| `DESC_STREAM_INPUT_C` | `logic [15:0]`, `16'h0005` | none | `milan_datapath:u_ctr_arb`, `KL_query_pkg`'s `DESC_STREAM_INPUT_C` | (builder policy): IEEE 1722.1-2021 Table 7-4 | the type an input's offer carries |
| `DESC_STREAM_OUTPUT_C` | `logic [15:0]`, `16'h0006` | none | `milan_datapath:u_ctr_arb`, `KL_query_pkg`'s `DESC_STREAM_OUTPUT_C` | (builder policy): Table 7-4 | the type an output's offer carries |
| `DESC_AVB_INTERFACE_C` | `logic [15:0]`, `16'h0009` | none | `milan_datapath:u_ctr_arb`, `KL_query_pkg`'s `DESC_AVB_INTERFACE_C` | (builder policy): Table 7-4 | the type of AVB_INTERFACE 0's offer |
| `DESC_CLOCK_DOMAIN_C` | `logic [15:0]`, `16'h0024` | none | `milan_datapath:u_ctr_arb`, `KL_query_pkg`'s `DESC_CLOCK_DOMAIN_C` | (builder policy): Table 7-4 | the type of CLOCK_DOMAIN 0's offer |
| `N_STREAMS` | `int`, 1 to 16 | none | `milan_datapath:u_ctr_query`, its parameter `N_STREAMS` | (builder policy): the larger of the listener and talker counts | the AAF inputs: the face answers STREAM_INPUT indices below it from the monitor |
| `ACMP_SINKS_C` | `int`, `N_STREAMS` or `N_STREAMS + 1` | none | `milan_datapath:u_ctr_query`, its `ACMP_SINKS_C` (`ADP_LISTENER_SINK_C`) | (builder policy): the generated shape header | above `N_STREAMS`, the shape has a CRF input and the face answers its row |
| `CRF_SNK_IDX_C` | `int`, `N_STREAMS` or 0 | none | `milan_datapath:u_ctr_query`, its `CRF_SNK_IDX_C`: `N_STREAMS` when `ACMP_SINKS_C > N_STREAMS`, else 0 | (builder policy): derived in `milan_datapath` | the CRF input's STREAM_INPUT index |
| `ACMP_SRC_C` (face) | `int`, 1 to 16 | none | `milan_datapath:u_ctr_query`, its `ACMP_SRC_C` | (builder policy): the generated shape header | the STREAM_OUTPUT rows the face answers |

The names are `milan_datapath`'s own, so the moved text reads unchanged; none has a default, so an instance that
leaves one out does not elaborate. The face's descriptor types are not parameters: it imports them from
`KL_query_pkg`, and `milan_datapath` passes the same constants to the arbiter.

## Derived localparams that matter

| Localparam | Derivation | Why it matters |
|------------|------------|----------------|
| `PP_CTR_EVT_N_C` | `PP_CTR_SIN_N_C + ACMP_SRC_C + 2` | the number of sources, N: every pulse is offered within N clocks |
| `PP_CTR_RR_W_C` | `$clog2(PP_CTR_EVT_N_C)`, at least 1 | the width of the round-robin pointer |
| `CTR_VALID_SIN_C`, `CTR_VALID_CRF_C`, `CTR_VALID_SOUT_C`, `CTR_VALID_AVB_C`, `CTR_VALID_CKD_C` (face) | fixed: `0xFFF`, `0xF3F`, `0x1F`, `0x23`, `0x3` | the counters_valid mask of each family; bit n claims quadlet n |
| `MON_*_C` (face) | fixed: the monitor's column numbers, 0 to 11 | the order `KL_avtp_rx_monitor_ctx` keeps its twelve tallies in, which is not the standard's |
| `DESC_*` (`KL_query_pkg`) | fixed: IEEE 1722.1-2021 Table 7-4 | the four descriptor types the face answers for and the arbiter offers |

## Cross-parameter / cross-module pairings (STRICT)

| This parameter | Must pair with | Failure mode when violated |
|----------------|----------------|----------------------------|
| `PP_CTR_SIN_N_C` | the processor's dirty bits per STREAM_INPUT (`KL_pp_shadow`'s `N_STREAM_IN_P = ACMP_SINKS_C`). They are equal only when a shape has at least as many listeners as talkers: the builder sets `N_STREAMS` to the larger of the two counts (`sw/builder/endstation_builder.py`, `datapath_params`) and `ACMP_SINKS_C` to the listeners plus the CRF input. Every shipped shape has equal counts | an input the processor has no bit for is notified for nothing, or one it has is never notified; with 2 listeners and 4 talkers and a CRF input, the CRF input's pulse is dropped |
| `ACMP_SRC_C` | the talker diagnostics' pulses, `tkd_dirty_p_w`, one per STREAM_OUTPUT | a mismatched width still elaborates, padded or cut, with a Verilator width warning at the instance |
| `DESC_*` | the types the GET_COUNTERS face answers for; both now read `KL_query_pkg` | an offer names a descriptor the face does not answer, and the processor reports the wrong descriptor |
| `N_STREAMS` (face) | the stream monitor's contexts, `KL_avtp_rx_monitor_ctx`'s `N_LISTENERS_P` | the monitor clamps an index it has no context for to sink 0, so an input past its contexts answers sink 0's counters |
| `ACMP_SINKS_C`, `CRF_SNK_IDX_C` (face) | the processor's STREAM_INPUT rows and the builder's CRF index. As for the arbiter, they line up only when a shape has at least as many listeners as talkers | with 2 listeners, 4 talkers and a CRF input, `ACMP_SINKS_C` is not above `N_STREAMS`, so the CRF input's row answers nothing |
| `ACMP_SRC_C` (face) | the talker diagnostics' contexts, `KL_talker_diag_ctx`'s `N_CTX_P`, which `milan_datapath` sets from the same `ACMP_SRC_C`; they read at the low four bits of `ctrq_index_o` | the diagnostics clamp an index past their contexts to 0, so an output the face answers but they lack reports output 0's counters |

## Validation

- **Elaboration.** A missing parameter does not elaborate: none has a default.
- **Lint.** A pulse vector of another width elaborates, with a `WIDTHEXPAND` or `WIDTHTRUNC` warning at the
  instance. `scripts/lint_rtl.py --check` counts it against `hdl/milan`'s ratchet and fails, and every bench built
  without `-Wno-fatal` stops on it.
- **Simulation.** `tb/verilator/ctr_change_arb` runs five shapes against a reference model, with 17 planted
  defects; `tb/verilator/counter_query` runs five shapes of the face against its own, with 20; `milan_dp` reads the
  offer and the answers at the datapath's level.
- **UNCHECKED.** Neither module holds an assertion of its own, because each was made by a verbatim move; the
  elaboration asserts of the relations above (`PP_CTR_SIN_N_C`, and the face's `ACMP_SINKS_C` and `CRF_SNK_IDX_C`)
  follow in a pull request that is not a move. Until then the relations are checked only by the datapath benches,
  at the shipped shapes.
