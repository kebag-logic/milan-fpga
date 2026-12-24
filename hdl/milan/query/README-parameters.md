# README-parameters: `KL_ctr_change_arb`

Filled from the [parameters template](../../../docs/templates/README-parameters.template.md).

Module(s): `hdl/milan/query/KL_ctr_change_arb.sv`
Instantiated by: `hdl/milan/milan_datapath.sv` (`u_ctr_arb`), in both control placements.

The module's page is [doc/KL_ctr_change_arb.md](doc/KL_ctr_change_arb.md).

## Contents

- **[Parameters](#parameters)** -- The six parameters, all set by `milan_datapath`, none with a default.
- **[Derived localparams that matter](#derived-localparams-that-matter)** -- The number of sources and the pointer's width.
- **[Cross-parameter / cross-module pairings (STRICT)](#cross-parameter--cross-module-pairings-strict)** -- The rows the processor keeps and the descriptor types the GET_COUNTERS face answers.
- **[Validation](#validation)** -- Where each value is checked, and which ones are not.

## Parameters

| Parameter | Type / valid range | Default | Set by (instantiation site) | Config-schema origin | Notes |
|-----------|--------------------|---------|-----------------------------|----------------------|-------|
| `PP_CTR_SIN_N_C` | `int unsigned`, at least 1 | none | `milan_datapath:u_ctr_arb`, its `PP_CTR_SIN_N_C`: `N_STREAMS`, plus 1 when `ACMP_SINKS_C > N_STREAMS` | (builder policy): `N_STREAMS` from the stream count, the CRF input from the generated shape header | the served STREAM_INPUT rows; one pending bit each |
| `ACMP_SRC_C` | `int`, at least 1 | none | `milan_datapath:u_ctr_arb`, its `ACMP_SRC_C` (`ADP_TALKER_SRC_C`) | (builder policy): the generated shape header | the STREAM_OUTPUT rows; one pending bit each |
| `DESC_STREAM_INPUT_C` | `logic [15:0]`, `16'h0005` | none | `milan_datapath:u_ctr_arb`, its `DESC_STREAM_INPUT_C` | (builder policy): IEEE 1722.1-2021 Table 7-4 | the type an input's offer carries |
| `DESC_STREAM_OUTPUT_C` | `logic [15:0]`, `16'h0006` | none | `milan_datapath:u_ctr_arb`, its `DESC_STREAM_OUTPUT_C` | (builder policy): Table 7-4 | the type an output's offer carries |
| `DESC_AVB_INTERFACE_C` | `logic [15:0]`, `16'h0009` | none | `milan_datapath:u_ctr_arb`, its `DESC_AVB_INTERFACE_C` | (builder policy): Table 7-4 | the type of AVB_INTERFACE 0's offer |
| `DESC_CLOCK_DOMAIN_C` | `logic [15:0]`, `16'h0024` | none | `milan_datapath:u_ctr_arb`, its `DESC_CLOCK_DOMAIN_C` | (builder policy): Table 7-4 | the type of CLOCK_DOMAIN 0's offer |

The names are `milan_datapath`'s own, so the moved text reads unchanged; none has a default, so an instance that
leaves one out does not elaborate.

## Derived localparams that matter

| Localparam | Derivation | Why it matters |
|------------|------------|----------------|
| `PP_CTR_EVT_N_C` | `PP_CTR_SIN_N_C + ACMP_SRC_C + 2` | the number of sources, N: every pulse is offered within N clocks |
| `PP_CTR_RR_W_C` | `$clog2(PP_CTR_EVT_N_C)`, at least 1 | the width of the round-robin pointer |

## Cross-parameter / cross-module pairings (STRICT)

| This parameter | Must pair with | Failure mode when violated |
|----------------|----------------|----------------------------|
| `PP_CTR_SIN_N_C` | the processor's dirty bits per STREAM_INPUT (`KL_pp_shadow`'s `N_STREAM_IN_P = ACMP_SINKS_C`) | an input the processor has no bit for is notified for nothing, or one it has is never notified |
| `ACMP_SRC_C` | the talker diagnostics' pulses, `tkd_dirty_p_w`, one per STREAM_OUTPUT | a mismatched width does not elaborate at the instance |
| `DESC_*` | the types `milan_datapath`'s GET_COUNTERS face answers for | an offer names a descriptor the face does not answer, and the processor reports the wrong descriptor |

## Validation

- **Elaboration.** A missing parameter, or a pulse vector of another width, does not elaborate.
- **Simulation.** `tb/verilator/ctr_change_arb` runs four shapes against a reference model, with 13 planted
  defects; `milan_dp` reads the offer at the datapath's level.
- **UNCHECKED.** The module holds no assertion of its own: the move that made it may add no new procedural
  or generate line (`scripts/move_proof.sh`, stage 12). The relation between `PP_CTR_SIN_N_C` and the
  processor's row count is checked only by the datapath benches.
