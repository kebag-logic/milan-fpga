`default_nettype none
// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// KL_stream_query: the GET_STREAM_INFO, GET_AVB_INFO and GET_AS_PATH answer
// face of milan_datapath.
//
// The processor asks for one 64-bit word at a time: a kind (0 stream info,
// 1 AVB info, 2 AS path), a descriptor {type, index}, a selector and an
// ordinal. This block registers that request, computes the word from the
// datapath's nets and registers the answer. Kind 0 selector 15 is the
// SET_STREAM_FORMAT verdict on the proposed format the processor presents.
//
// Clock and reset: axis_clk; axis_resetn, asynchronous, active low, clears
// every register here.
// Latency: a new request held with req is taken on the fourth clock. It
// registers on the first edge; the answer, computed from that copy, and the
// first serve flag register on the second; the second flag on the third.
// Wait is then low while the live request equals the copy, and a change
// raises it on the clock the change appears. A repeat of the copied request,
// after a clock without one, is taken on the third. The verdict (kind 0,
// selector 15) also waits while the map restore runs (amr_rs_run_w).
// Stores, owned here only: the request copy, the two serve flags, the answer
// register, the AS path snapshot (taken at the first count request of a
// GET_AS_PATH), the AVB snapshot (taken at the first request of a
// GET_AVB_INFO), and the verdict's rolling sweep of the input map. The
// maps, formats and processor views it reads stay in the datapath.
//
// The parameters are the top's numbers and the ports the top's nets, each
// under the top's name, so the moved text reads unchanged. N_STREAMS is the
// AAF inputs, ACMP_SINKS_C the inputs with the CRF input, CRF_SNK_IDX_C its
// index, ACMP_SRC_C the outputs, CRF_TUID_C the CRF output's index and
// ASP_SLOTS_C the path entries after the head. The ADP_ numbers are the
// shape header's: the input map's keys, each direction's declared formats
// and the CRF formats. None has a default, so an instance must name every
// one. Event generation (the Table 5.22 change strobes) stays in the
// datapath. The file is longer than 500 lines because the face is one
// request path: the flags, the verdict and the answer word read the same
// registered request. The page is doc/KL_stream_query.md.
module KL_stream_query #(
  parameter int          N_STREAMS,
  parameter int          ACMP_SRC_C,
  parameter int          ACMP_SINKS_C,
  parameter int          CRF_SNK_IDX_C,
  parameter int          CRF_TUID_C,
  parameter int unsigned ASP_SLOTS_C,
  parameter int          ADP_DMAP_IN_KEYS_C,
  parameter int          ADP_STRIN_NFMT_C,
  parameter int          ADP_STROUT_NFMT_C,
  parameter logic [63:0] ADP_STRIN_FMT_C [0:ADP_STRIN_NFMT_C-1],
  parameter logic [63:0] ADP_STROUT_FMT_C [0:ADP_STROUT_NFMT_C-1],
  parameter logic [63:0] ADP_CRF_FMT_C,
  parameter logic [63:0] ADP_CRF_OUT_FMT_C
) (
  //! the datapath's stream clock and its active-low reset
  input  wire                        axis_clk,
  input  wire                        axis_resetn,
  //! the processor's Milan-info read face: the request, then the answer
  input  wire                        pp_gsi_req_w,
  input  wire  [1:0]                 pp_gsi_kind_w,
  input  wire [15:0]                 pp_gsi_desc_type_w,
  input  wire [15:0]                 pp_gsi_desc_index_w,
  input  wire  [3:0]                 pp_gsi_sel_w,
  input  wire  [7:0]                 pp_gsi_ord_w,
  input  wire [63:0]                 pp_gsi_prop_fmt_w,
  output wire [63:0]                 pp_gsi_data_w,
  output wire                        pp_gsi_wait_w,
  //! the processor's binding and SRP views of each input
  input  wire [ACMP_SINKS_C-1:0]     pp_cd_acmp_bound_w,
  input  wire [ACMP_SINKS_C*64-1:0]  pp_cd_acmp_bound_sid_w,
  input  wire [ACMP_SINKS_C*48-1:0]  pp_cd_acmp_bound_dmac_w,
  input  wire [ACMP_SINKS_C*12-1:0]  pp_cd_acmp_bound_vlan_w,
  input  wire [ACMP_SINKS_C*2-1:0]   pp_cd_srp_tk_reg_state_w,
  input  wire [ACMP_SINKS_C*32-1:0]  pp_cd_srp_acc_latency_w,
  input  wire [ACMP_SINKS_C-1:0]     pp_aecp_strm_started_w,
  //! the processor's declaring and SRP views of each output
  input  wire [ACMP_SRC_C-1:0]       pp_cd_acmp_declaring_w,
  input  wire [ACMP_SRC_C*64-1:0]    pp_cd_src_stream_id_w,
  input  wire [ACMP_SRC_C*2-1:0]     pp_cd_srp_lstn_reg_state_w,
  input  wire [ACMP_SRC_C*2-1:0]     pp_cd_srp_tk_decl_state_w,
  input  wire [ACMP_SRC_C*8-1:0]     pp_cd_srp_src_fail_code_w,
  input  wire [ACMP_SRC_C*64-1:0]    pp_cd_srp_src_fail_bridge_w,
  //! the SR class A priority and VLAN the processor publishes
  input  wire  [2:0]                 pp_cd_srp_class_a_prio_w,
  input  wire [11:0]                 pp_cd_srp_class_a_vid_w,
  //! each row's format as SET_STREAM_FORMAT stored it, and its valid bit
  input  wire [ACMP_SINKS_C*64-1:0]  pp_aecp_fmt_in_w,
  input  wire [ACMP_SINKS_C-1:0]     pp_aecp_fmt_in_v_w,
  input  wire [ACMP_SRC_C*64-1:0]    pp_aecp_fmt_out_w,
  input  wire [ACMP_SRC_C-1:0]       pp_aecp_fmt_out_v_w,
  //! the two audio maps the verdict reads: input store and capture map
  input  wire [ADP_DMAP_IN_KEYS_C*8-1:0] amap_in_store_r,
  input  wire [N_STREAMS*8*13-1:0]   cmap_flat_w,
  //! the map restore's run level, which holds the verdict
  input  wire                        amr_rs_run_w,
  //! each output's presentation offset, and the CRF output's as applied
  input  wire [16*32-1:0]            aecp_pres_offset,
  input  wire [31:0]                 pres_crf_rb_ns_w,
  //! the claimed MAAP block
  input  wire [47:0]                 maap_addr,
  input  wire                        maap_addr_valid,
  //! the gPTP values GET_AVB_INFO serves, and the link
  input  wire [63:0]                 cfg_adp_gptp_gm,
  input  wire [31:0]                 eff_gptp_pdelay_w,
  input  wire  [7:0]                 cfg_adp_gptp_domain,
  input  wire                        clkv_as_cap_w,
  input  wire                        eff_link_w,
  //! the selected owner's live path: head, count and entries
  input  wire [63:0]                 asp_live_head_w,
  input  wire  [3:0]                 asp_live_count_w,
  input  wire [7*64-1:0]             asp_live_path_w
);
  import KL_query_pkg::*;

  //! ELABORATION GUARDS. The CRF input is the row after the AAF inputs, so
  //! a shape has N_STREAMS input rows, or one more. N_STREAMS is the larger
  //! of the listener and talker counts: a shape with fewer listeners than
  //! talkers breaks this, and its CRF input would accept no format.
  //! One format string each: $error takes every later argument as a value.
  if (ACMP_SINKS_C != N_STREAMS && ACMP_SINKS_C != N_STREAMS + 1) begin : gen_guard_sink_rows
    $error("KL_stream_query: ACMP_SINKS_C=%0d is neither N_STREAMS (%0d) nor N_STREAMS+1, so the CRF input is not the row after the AAF inputs.",
           ACMP_SINKS_C, N_STREAMS);
  end
  if (CRF_SNK_IDX_C != ((ACMP_SINKS_C > N_STREAMS) ? N_STREAMS : 0)) begin : gen_guard_crf_index
    $error("KL_stream_query: CRF_SNK_IDX_C=%0d is not the CRF input's row: it is N_STREAMS (%0d) when ACMP_SINKS_C (%0d) is above it, else 0.",
           CRF_SNK_IDX_C, N_STREAMS, ACMP_SINKS_C);
  end

  //! ==== the Milan-info answer block (06 SS6.2/SS6.10) ====================
  //! GET_STREAM_INFO / GET_AVB_INFO / GET_AS_PATH, one word at a time; the
  //! processor lays the responses out and THIS fabric owns every value and
  //! every validity flag it is asked for, because the truth lives here: the
  //! pp's own class-D binding view and SRP registrars (read back on the same
  //! nets every other consumer reads), the declared stream identities, the
  //! gPTP CSR pair and the clock-validator's asCapable.
  //!
  //! THREE STREAM_INPUT FIELDS ARE THE PROCESSOR'S, NOT THIS FACE'S (#508,
  //! processor issues 43 and 49). It never asks for a STREAM_INPUT's
  //! selector 5 (msrp_failure_bridge_id, from its SRP registrar) or
  //! selector 7 (probing_status and acmp_status, from its listener's
  //! committed record), and it replaces selector 4's failure-code byte
  //! [15:8] from the same registrar. This face therefore answers neither
  //! selector for an input and leaves that byte zero: a second copy here
  //! would be a second state owner, and it was one - a bound/settled
  //! approximation of pbsta that never said ACTIVE, and a zero bridge id.
  //! The MSRP_FAILURE_VALID and REGISTERING_FAILED flags stay this face's.
  //!
  //! HONESTY LEDGER (what this face says and why):
  //!  - an input's stream_id, DA and VLAN and their STREAM_ID_VALID,
  //!    STREAM_DEST_MAC_VALID and STREAM_VLAN_ID_VALID flags are valid only
  //!    while the sink is settled, probing_status PROBING_COMPLETED (Milan
  //!    v1.2 5.4.2.10.1, Table 5.9; 5.3.8.5, Table 5.5). This face cannot
  //!    see probing_status, so the PROCESSOR applies that rule to the words
  //!    below (processor #206, #790): while its committed status is not
  //!    PROBING_COMPLETED it clears 0x52000000 in selector 0 and answers
  //!    0 for selector 2 and selector 4 [63:16]. This face's own gate,
  //!    gsi_setl_w (bound, and the binding view's stream_id nonzero), is
  //!    wider: the view latches the identity at settle and zeroes it only
  //!    at unbind, so a sink back in probing still reads "settled" here.
  //!  - an output's stream_id is the processor's CURRENT ID for that
  //!    source, src_stream_id_o (processor #202: moved after a MAAP
  //!    conflict), the one its frames carry and PROBE_TX answers; IEEE
  //!    1722.1-2021 7.4.16.2, "the current id of the stream".
  //!  - stream_format at reset is the addressed ROW's generated declared
  //!    format (ADP_STRIN_FMT_C / ADP_STROUT_FMT_C - the config accepts
  //!    independent per-row format lists, so row 0's fact must never
  //!    answer for row k), and a SET_STREAM_FORMAT setting overlays it
  //!    through the processor's published rows.
  //!  - a source's declared DA is the block-allocator law the maap shim
  //!    already applies (blk_addr + source), valid while a claim is held.
  //!  - propagation_delay is the fabric gPTP measurement when that owner is
  //!    present, otherwise zero.
  //!  - GET_AS_PATH answers one coherent selected-owner snapshot. Fabric mode
  //!    serves the engine-selected full bounded PathTrace; option off serves
  //!    an empty sequence.

  //! CLAMPED index widths - a 1-sink shape's 2-bit vectors must never be
  //! part-selected with a wider index (the lint ratchet's own catch)
  localparam int GSI_SNK_W_C = (ACMP_SINKS_C > 1) ? $clog2(ACMP_SINKS_C) : 1;
  localparam int GSI_SRC_W_C = (ACMP_SRC_C  > 1) ? $clog2(ACMP_SRC_C)  : 1;
  wire [3:0]             gsi_ix_w  = pp_gsi_desc_index_w[3:0];
  wire [GSI_SNK_W_C-1:0] gsi_six_w = pp_gsi_desc_index_w[GSI_SNK_W_C-1:0];
  //! REGISTERED ANSWER SERVER - the third face, same v48 cut. The info
  //! flags (Tables 5.9-5.12) and the iterated AVB/path records compute from
  //! REGISTERED selectors into a register; wait holds each beat for the
  //! clocks the header's Latency paragraph counts.
  logic  [1:0] gsiq_kind_r;
  logic [15:0] gsiq_type_r, gsiq_index_r;
  logic  [3:0] gsiq_sel_r;
  logic  [7:0] gsiq_ord_r;
  logic        gsi_srv1_r, gsi_srv2_r;
  logic [63:0] gsi_data_r;
  logic [63:0] gsi_ans_raw_w;   //! written by the answer comb block below
  //! A GET_AS_PATH response gathers its count and then each entry on separate
  //! requests. Snapshot the complete published path at the first count request
  //! so a concurrent PUBLISH can select the next response but cannot splice
  //! its bytes into one already in flight.
  logic        gsi_req_q_r;
  logic [63:0] asp_resp_head_r;
  logic [3:0]  asp_resp_count_r;
  logic [7*64-1:0] asp_resp_path_r;
  logic [63:0] gsi_gm_snap_r;
  logic [31:0] gsi_pdelay_snap_r;
  logic  [7:0] gsi_domain_snap_r;
  logic        gsi_link_snap_r, gsi_ascap_snap_r;
  logic  [2:0] gsi_prio_snap_r;
  logic [11:0] gsi_vid_snap_r;
  //! Public to the integration harness so it can place a PUBLISH on the exact
  //! edge between the count capture and the remaining in-flight gathers.
  wire asp_resp_capture_w /* verilator public_flat_rd */ =
       pp_gsi_req_w && !gsi_req_q_r && (pp_gsi_kind_w == 2'd2)
       && (pp_gsi_sel_w == 4'd0);
  wire gsi_avb_capture_w = pp_gsi_req_w && !gsi_req_q_r
       && (pp_gsi_kind_w == 2'd1) && (pp_gsi_sel_w == 4'd0);
  //! The harness watches this independently of TX backpressure. Its in-flight
  //! cut must complete PUBLISH after the count snapshot but before the first
  //! path-entry request, otherwise an all-old response would be a false-green
  //! consequence of publishing after the gather had already finished.
  wire asp_resp_entry_w /* verilator public_flat_rd */ =
       pp_gsi_req_w && (pp_gsi_kind_w == 2'd2) && (pp_gsi_sel_w == 4'd8);
  wire gsi_sel_match_w = (gsiq_kind_r  == pp_gsi_kind_w)
                      && (gsiq_type_r  == pp_gsi_desc_type_w)
                      && (gsiq_index_r == pp_gsi_desc_index_w)
                      && (gsiq_sel_r   == pp_gsi_sel_w)
                      && (gsiq_ord_r   == pp_gsi_ord_w);
  always_ff @(posedge axis_clk or negedge axis_resetn) begin : gsi_answer_srv
    if (!axis_resetn) begin
      gsiq_kind_r <= 2'd0;  gsiq_type_r <= 16'd0; gsiq_index_r <= 16'd0;
      gsiq_sel_r  <= 4'd0;  gsiq_ord_r  <= 8'd0;
      gsi_srv1_r  <= 1'b0;  gsi_srv2_r  <= 1'b0;  gsi_data_r <= 64'd0;
      gsi_req_q_r <= 1'b0;
      asp_resp_head_r <= 64'd0;
      asp_resp_count_r <= 4'd0;
      asp_resp_path_r <= '0;
      gsi_gm_snap_r     <= 64'd0;
      gsi_pdelay_snap_r <= 32'd0;
      gsi_domain_snap_r <= 8'd0;
      gsi_link_snap_r   <= 1'b0;
      gsi_ascap_snap_r  <= 1'b0;
      gsi_prio_snap_r   <= 3'd0;
      gsi_vid_snap_r    <= 12'd0;
    end else begin
      gsi_req_q_r  <= pp_gsi_req_w;
      gsiq_kind_r  <= pp_gsi_kind_w;
      gsiq_type_r  <= pp_gsi_desc_type_w;
      gsiq_index_r <= pp_gsi_desc_index_w;
      gsiq_sel_r   <= pp_gsi_sel_w;
      gsiq_ord_r   <= pp_gsi_ord_w;
      gsi_srv1_r   <= pp_gsi_req_w && gsi_sel_match_w;
      gsi_srv2_r   <= pp_gsi_req_w && gsi_sel_match_w && gsi_srv1_r;
      gsi_data_r   <= gsi_ans_raw_w;
      if (asp_resp_capture_w) begin
        asp_resp_head_r  <= asp_live_head_w;
        asp_resp_count_r <= asp_live_count_w;
        asp_resp_path_r  <= asp_live_path_w;
      end
      if (gsi_avb_capture_w) begin
        gsi_gm_snap_r     <= cfg_adp_gptp_gm;
        gsi_pdelay_snap_r <= eff_gptp_pdelay_w;
        gsi_domain_snap_r <= cfg_adp_gptp_domain;
        gsi_link_snap_r   <= eff_link_w;
        gsi_ascap_snap_r  <= clkv_as_cap_w;
        gsi_prio_snap_r   <= pp_cd_srp_class_a_prio_w;
        gsi_vid_snap_r    <= pp_cd_srp_class_a_vid_w;
      end
    end
  end

  wire [GSI_SRC_W_C-1:0] gsi_oix_w = gsiq_index_r[GSI_SRC_W_C-1:0];
  wire        gsi_in_w   = (gsiq_type_r == DESC_STREAM_INPUT_C)
                           && (32'(gsiq_index_r) < ACMP_SINKS_C);
  wire        gsi_out_w  = (gsiq_type_r == DESC_STREAM_OUTPUT_C)
                           && (32'(gsiq_index_r) < ACMP_SRC_C);
  //! the CRF Media Clock Output's row (only where the shape has one: an
  //! index past the AAF talkers is gsi_out_w only then)
  wire        gsi_crf_out_w = gsi_out_w && (32'(gsiq_index_r) == CRF_TUID_C);
  wire        gsi_bnd_w  = gsi_in_w && pp_cd_acmp_bound_w[gsi_six_w];
  wire [63:0] gsi_sid_w  = pp_cd_acmp_bound_sid_w[64*gsi_six_w +: 64];
  wire        gsi_setl_w = gsi_bnd_w && (gsi_sid_w != 64'd0);
  wire [1:0]  gsi_tkreg_w = pp_cd_srp_tk_reg_state_w[2*gsi_six_w +: 2];
  wire        gsi_tkfail_w = gsi_in_w && (gsi_tkreg_w == 2'd2);
  wire        gsi_reging_w = gsi_in_w && (gsi_tkreg_w != 2'd0);
  wire        gsi_decl_w  = gsi_out_w && pp_cd_acmp_declaring_w[gsi_oix_w];
  wire [1:0]  gsi_lreg_w  = pp_cd_srp_lstn_reg_state_w[2*gsi_oix_w +: 2];
  wire [1:0]  gsi_tkdcl_w = pp_cd_srp_tk_decl_state_w[2*gsi_oix_w +: 2];
  wire        gsi_oreging_w = gsi_decl_w && (gsi_lreg_w != 2'd0);
  wire        gsi_ofail_w   = gsi_out_w && (gsi_tkdcl_w == 2'd2);

  //! Milan Tables 5.9/5.11 flags + Tables 5.10/5.12 flags_ex, per direction
  logic [31:0] gsi_flags_w, gsi_flags_ex_w;
  always_comb begin : gsi_flag_law
    gsi_flags_w    = 32'd0;
    gsi_flags_ex_w = 32'd0;
    if (gsi_in_w) begin
      gsi_flags_w = {1'b1,                    // STREAM_FORMAT_VALID
                     gsi_setl_w,              // STREAM_ID_VALID
                     gsi_reging_w,            // MSRP_ACC_LAT_VALID
                     gsi_setl_w,              // STREAM_DEST_MAC_VALID
                     gsi_tkfail_w,            // MSRP_FAILURE_VALID
                     gsi_bnd_w,               // BOUND
                     gsi_setl_w,              // STREAM_VLAN_ID_VALID
                     18'd0,
                     gsi_tkfail_w,            // REGISTERING_FAILED
                     2'b0,
                     //! Milan Table 5.9 bit 28: "0 if the Stream Input is
                     //! bound and started, 1 if the Stream Input is bound and
                     //! stopped, undefined if the Stream Input is not bound."
                     //! This was a hardcoded 0 justified as "bound = started",
                     //! which was true only while stopped was unreachable;
                     //! with §5.4.2.20 served it would report a stopped sink
                     //! as started. It reads the SAME bit the admission gate
                     //! above does, so the answer and the behaviour cannot
                     //! disagree.
                     gsi_bnd_w && !pp_aecp_strm_started_w[gsi_six_w],
                     gsi_bnd_w,               // SAVED_STATE (recommended)
                     gsi_bnd_w,               // FAST_CONNECT (= bound, T5.9)
                     1'b0};                   // CLASS_B
      gsi_flags_ex_w = {31'd0, gsi_reging_w}; // REGISTERING
    end else if (gsi_out_w) begin
      gsi_flags_w = {1'b1,                    // STREAM_FORMAT_VALID
                     gsi_decl_w,              // STREAM_ID_VALID
                     1'b1,                    // MSRP_ACC_LAT_VALID (always)
                     gsi_decl_w,              // STREAM_DEST_MAC_VALID
                     gsi_ofail_w,             // MSRP_FAILURE_VALID
                     1'b0,                    // BOUND (outputs: always 0)
                     gsi_decl_w,              // STREAM_VLAN_ID_VALID
                     18'd0,
                     gsi_decl_w && (gsi_lreg_w == 2'd1),  // REGISTERING_FAILED
                     6'd0};
      gsi_flags_ex_w = {31'd0, gsi_oreging_w};
    end
  end : gsi_flag_law

  wire [47:0] gsi_odmac_w = maap_addr + 48'(gsi_ix_w);
  wire [63:0] gsi_osid_w  = pp_cd_src_stream_id_w[64*gsi_oix_w +: 64];

  //! ---- the SET_STREAM_FORMAT verdict (kind 0 selector 15, issue #67) ----
  //! The processor presents the PROPOSED format on `pp_gsi_prop_fmt_w` and
  //! asks this fabric to judge it: bit 0 = a format this build can serve for
  //! the addressed stream, bit 1 = every channel an existing audio mapping
  //! references still exists in it (Milan §5.4.2.7's SHALL). Anything less
  //! than 3 refuses BAD_ARGUMENTS processor-side.
  //!
  //! SUPPORTED is a family decode, not a list walk: the descriptors
  //! advertise the generated base (`ADP_STRIN0_FMT_C`) plus Milan §6.2's
  //! 48 kHz channel family {1,2,4,6,8} through the ut-bit entry, so a
  //! proposal is supported when it equals the base outside the
  //! channels_per_frame field (qword [31:22]) with the ut bit CLEAR (a SET
  //! names one concrete format, never a family string) and its channel
  //! count is a family member. Inputs take the whole family - the RX
  //! monitor already adapts to any wire count 1..8 under the declared base.
  //! An OUTPUT is talker truth: the framer emits exactly the generated wire
  //! shape, so only the base's own channel count is accepted until talker
  //! adaptation exists. The CRF rows admit exactly the advertised CRF
  //! format (`ADP_CRF_FMT_C`) - §5.3.3.4 keeps the AAF and CRF families
  //! disjoint per stream.
  //! channels_per_frame lives at qword [31:22] (the builder's aaf_pcm32
  //! encoder is the gate-proven authority; the generated 2/4/8ch constants
  //! differ ONLY there). The first cut read [47:38] - the format octet plus
  //! bit_depth - which froze the family compare shut and the channel counts
  //! at a constant 8; the review's mutation run is what caught it.
  localparam logic [63:0] SFMT_VAR_MASK_C = (64'h3FF << 22) | (64'h1 << 52);
  wire [63:0] sfv_prop_w  = pp_gsi_prop_fmt_w;
  wire [9:0]  sfv_ch_w    = sfv_prop_w[31:22];
  //! the addressed ROW's declared first format, per direction: the config
  //! accepts independent per-row format lists, so row k's verdict base and
  //! the current format its GET serves at reset are row k's OWN generated
  //! fact, never row 0's. Out-of-range rows read zero and fail closed.
  logic [63:0] sfv_decl_in_w, sfv_decl_out_w;
  always_comb begin : sfv_decl_rows
    sfv_decl_in_w  = 64'd0;
    sfv_decl_out_w = 64'd0;
    for (int r = 0; r < ADP_STRIN_NFMT_C; r++)
      if (gsiq_index_r == 16'(r)) sfv_decl_in_w = ADP_STRIN_FMT_C[r];
    for (int r = 0; r < ADP_STROUT_NFMT_C; r++)
      if (gsiq_index_r == 16'(r)) sfv_decl_out_w = ADP_STROUT_FMT_C[r];
  end
  wire [63:0] sfv_decl_w = gsi_in_w ? sfv_decl_in_w
                         : gsi_out_w ? sfv_decl_out_w : 64'd0;
  wire sfv_base_ok_w = ((sfv_prop_w & ~SFMT_VAR_MASK_C)
                        == (sfv_decl_w & ~SFMT_VAR_MASK_C))
                       && !sfv_prop_w[52];
  wire sfv_fam_ch_w  = (sfv_ch_w == 10'd1) || (sfv_ch_w == 10'd2)
                    || (sfv_ch_w == 10'd4) || (sfv_ch_w == 10'd6)
                    || (sfv_ch_w == 10'd8);
  wire sfv_crf_row_w = (gsi_in_w  && (32'(gsiq_index_r) == CRF_SNK_IDX_C)
                        && (ACMP_SINKS_C > N_STREAMS))
                    || (gsi_out_w && (32'(gsiq_index_r) == CRF_TUID_C));
  wire sfv_supported_w =
      sfv_crf_row_w ? (sfv_prop_w == (gsi_out_w ? ADP_CRF_OUT_FMT_C
                                                : ADP_CRF_FMT_C))
    : gsi_in_w      ? (sfv_base_ok_w && sfv_fam_ch_w)
    //! talker truth, per row: an output admits exactly the format its own
    //! descriptor declares (base AND channel count) until talker adaptation
    //! exists - the framer emits the declared wire shape and nothing else
    : gsi_out_w     ? (sfv_base_ok_w
                       && (sfv_ch_w == sfv_decl_w[31:22]))
                    : 1'b0;
  //! sfv_need_in_r belongs to the INPUT-side reduction below; it is
  //! declared here because sfv_need_w is its first reader (#193).
  logic [3:0] sfv_need_in_r [N_STREAMS];
  //! sfv_need_out_w belongs to the OUTPUT-side reduction below; it is
  //! declared here because sfv_need_w is its first reader (#193).
  logic [ACMP_SRC_C*4-1:0] sfv_need_out_w;
  //! SURVIVES: the per-stream channels-required reductions below, judged
  //! against the proposal's channel count. The CRF rows carry no audio
  //! mappings, so they survive by construction.
  wire [3:0] sfv_need_w = sfv_crf_row_w ? 4'd0
                        : gsi_in_w  ? sfv_need_in_r[gsi_six_w]
                        : gsi_out_w ? sfv_need_out_w[4*gsi_oix_w +: 4]
                                    : 4'd0;
  wire sfv_survives_w = 32'(sfv_need_w) <= 32'(sfv_ch_w);
  wire [63:0] sfv_verdict_w = {62'd0, sfv_survives_w, sfv_supported_w};

  //! ---- channels-required reductions feeding the verdict ------------------
  //! INPUT side: the render map is keyed by global cluster and its 8-bit
  //! entries carry {en, src, stream[2:0], channel[2:0]}, so the per-stream
  //! maximum needs a scan. One ROLLING key per cycle into per-stream
  //! accumulators, published at each wrap: a full sweep is
  //! ADP_DMAP_IN_KEYS_C cycles, far under any command's lifetime, and map
  //! edits cannot race the verdict - the engine runs one AECP command at a
  //! time, and the vendor-CSR chmap path is bring-up-only (state is set
  //! over ATDECC). One shared read mux instead of per-stream trees: the
  //! amap page walk's timing verdict priced parallel indexed reads out.
  localparam int SFV_KEYS_C = ADP_DMAP_IN_KEYS_C;
  localparam int SFV_KW_C = (SFV_KEYS_C <= 2) ? 1 : $clog2(SFV_KEYS_C);
  logic [SFV_KW_C-1:0] sfv_cur_r;
  logic [3:0] sfv_acc_r     [N_STREAMS];
  //! (sfv_need_in_r is declared above sfv_need_w, its first reader, #193)
  logic [3:0] sfv_nxt_w     [N_STREAMS];
  wire  [7:0] sfv_ent_w = amap_in_store_r[32'(sfv_cur_r)*8 +: 8];
  wire  [3:0] sfv_ent_need_w = {1'b0, sfv_ent_w[2:0]} + 4'd1;
  always_comb begin : sfv_in_next
    for (int s = 0; s < N_STREAMS; s++) begin
      sfv_nxt_w[s] = sfv_acc_r[s];
      if (sfv_ent_w[7] && !sfv_ent_w[6] && (32'(sfv_ent_w[5:3]) == s)
          && (sfv_ent_need_w > sfv_acc_r[s]))
        sfv_nxt_w[s] = sfv_ent_need_w;
    end
  end
  always_ff @(posedge axis_clk or negedge axis_resetn) begin : sfv_in_sweep
    if (!axis_resetn) begin
      sfv_cur_r <= '0;
      for (int s = 0; s < N_STREAMS; s++) begin
        sfv_acc_r[s]     <= 4'd0;
        sfv_need_in_r[s] <= 4'd0;
      end
    end else if (32'(sfv_cur_r) == SFV_KEYS_C - 1) begin
      sfv_cur_r <= '0;
      for (int s = 0; s < N_STREAMS; s++) begin
        sfv_need_in_r[s] <= sfv_nxt_w[s];
        sfv_acc_r[s]     <= 4'd0;
      end
    end else begin
      sfv_cur_r <= sfv_cur_r + SFV_KW_C'(1);
      for (int s = 0; s < N_STREAMS; s++)
        sfv_acc_r[s] <= sfv_nxt_w[s];
    end
  end
  //! OUTPUT side: the capture map is ALREADY stream-channel keyed
  //! (key = stream*8 + channel), so the requirement is a per-stream
  //! priority over eight enable bits - combinational, no sweep. The CRF
  //! row's nibble stays zero: no audio mapping can reference it.
  //! (sfv_need_out_w is declared above sfv_need_w, its first reader, #193)
  always_comb begin : sfv_out_need
    sfv_need_out_w = '0;
    for (int s = 0; s < N_STREAMS; s++)
      for (int c = 0; c < 8; c++)
        if (cmap_flat_w[(s*8 + c)*13 + 12])
          sfv_need_out_w[4*s +: 4] = 4'(c + 1);
  end

  //! ---- the served 802.1AS path (Milan 5.4.2.17 GET_AS_PATH) ----------
  //! Entry 0, when count is nonzero, is the head of the selected owner's
  //! pathTrace: the received head, never replaced by the grandmaster identity
  //! (IEEE 802.1AS-2011 10.3.10.2.1 d), FPGA-gPTP #88), or thisClock; entries
  //! 1.. follow it. No grandmaster is always empty. Option-off aliases are
  //! structural zero, so software writes cannot create either a count or an
  //! entry.
  wire [3:0] asp_served_count_w = asp_resp_count_r;
  logic [63:0] asp_served_entry_w;
  always_comb begin : asp_entry_pick
    asp_served_entry_w = 64'd0;
    if (32'(gsiq_ord_r) < 32'(asp_served_count_w)) begin
      if (gsiq_ord_r == 8'd0) asp_served_entry_w = asp_resp_head_r;
      else
        for (int unsigned k = 1; k < ASP_SLOTS_C + 1; k++)
          if (32'(gsiq_ord_r) == k)
            asp_served_entry_w = asp_resp_path_r[64*(k-1) +: 64];
    end
  end : asp_entry_pick

  always_comb begin : gsi_answer
    gsi_ans_raw_w = 64'd0;
    unique case (gsiq_kind_r)
      2'd0: begin                            // ---- GET_STREAM_INFO ----
        unique case (gsiq_sel_r)
          4'd0: gsi_ans_raw_w = {32'd0, gsi_flags_w};
          //! the CURRENT format: a valid settings row IS the current format
          //! (SET_STREAM_FORMAT stored it); until then the generated base -
          //! and the CRF rows report the CRF format, never the AAF base
          4'd1: gsi_ans_raw_w =
                    gsi_in_w
                      ? (sfv_crf_row_w ? ADP_CRF_FMT_C
                         : pp_aecp_fmt_in_v_w[gsi_six_w]
                           ? pp_aecp_fmt_in_w[64*gsi_six_w +: 64]
                           : sfv_decl_in_w)
                  : gsi_out_w
                      ? (sfv_crf_row_w ? ADP_CRF_OUT_FMT_C
                         : pp_aecp_fmt_out_v_w[gsi_oix_w]
                           ? pp_aecp_fmt_out_w[64*gsi_oix_w +: 64]
                           : sfv_decl_out_w)
                      : 64'd0;
          4'd2: gsi_ans_raw_w = gsi_in_w  ? gsi_sid_w
                              : gsi_decl_w ? gsi_osid_w : 64'd0;
          //! an output's accumulated latency reads the SAME transit entry
          //! its framer stamps, so the answer and the wire cannot disagree
          //! (Milan v1.2 5.4.2.10.2, "the presentation time offset currently
          //! used by the talker"): an AAF talker's row as set, the CRF
          //! output's as applied, whole media clock periods by Eq. (14)
          //! (#632), 0xFFFFFFFF once that passes 32 bits (pres_round)
          4'd3: gsi_ans_raw_w = gsi_in_w
                              ? {32'd0, gsi_reging_w
                                 ? pp_cd_srp_acc_latency_w[32*gsi_six_w +: 32]
                                 : 32'd0}
                              : {32'd0, !gsi_out_w ? 32'd0
                                        : gsi_crf_out_w ? pres_crf_rb_ns_w
                                        : aecp_pres_offset[32*gsi_oix_w +: 32]};
          //! an input's failure-code byte [15:8] is left zero: the
          //! processor replaces it from its SRP registrar (#508)
          4'd4: gsi_ans_raw_w = gsi_setl_w
                              ? {pp_cd_acmp_bound_dmac_w[48*gsi_six_w +: 48],
                                 16'd0}
                              : gsi_decl_w
                              ? {(maap_addr_valid ? gsi_odmac_w : 48'd0),
                                 gsi_ofail_w
                                 ? pp_cd_srp_src_fail_code_w[8*gsi_oix_w +: 8]
                                 : 8'd0, 8'd0}
                              : 64'd0;
          //! a STREAM_OUTPUT's own FailureInformation; an input's selector 5
          //! is never asked of this face (#508)
          4'd5: gsi_ans_raw_w = gsi_ofail_w
                              ? pp_cd_srp_src_fail_bridge_w[64*gsi_oix_w +: 64]
                              : 64'd0;
          //! an input's stream_vlan_id [63:48] is unused: the processor
          //! replaces it with all 16 received VLAN bits (#708)
          4'd6: gsi_ans_raw_w = {gsi_setl_w
                                 ? {4'd0, pp_cd_acmp_bound_vlan_w[12*gsi_six_w +: 12]}
                                 : gsi_decl_w
                                 ? {4'd0, pp_cd_srp_class_a_vid_w}
                                 : 16'd0,
                                 16'd0, gsi_flags_ex_w};
          //! SET_STREAM_FORMAT's verdict on the proposed format (issue #67)
          4'd15: gsi_ans_raw_w = sfv_verdict_w;
          //! selector 7 lands here: an input's probing_status and acmp_status
          //! are the processor's (#508), and an output's are zero
          default: gsi_ans_raw_w = 64'd0;
        endcase
      end
      2'd1: begin                            // ---- GET_AVB_INFO ----
        unique case (gsiq_sel_r)
          4'd0: gsi_ans_raw_w = gsi_gm_snap_r;
          4'd1: gsi_ans_raw_w = {gsi_pdelay_snap_r,
                                 gsi_domain_snap_r,
                                 {3'd0, 1'b1, !gsi_link_snap_r, 1'b1, 1'b1,
                                  gsi_ascap_snap_r},
                                 16'd1};     // one msrp mapping: class A
          4'd8: gsi_ans_raw_w = (gsiq_ord_r == 8'd0)
                              ? {32'd0, 8'd6,       // SRclassID A
                                 {5'd0, gsi_prio_snap_r},
                                 {4'd0, gsi_vid_snap_r}}
                              : 64'd0;
          default: gsi_ans_raw_w = 64'd0;
        endcase
      end
      default: begin                         // ---- GET_AS_PATH ----
        unique case (gsiq_sel_r)
          4'd0: gsi_ans_raw_w = {60'd0, asp_served_count_w};
          4'd8: gsi_ans_raw_w = asp_served_entry_w;
          default: gsi_ans_raw_w = 64'd0;
        endcase
      end
    endcase
  end : gsi_answer
  assign pp_gsi_data_w = gsi_data_r;
  //! live-match: see KL_counter_query. The format judge (kind 0, selector
  //! 15) also waits while the #637 map restore runs (after the D3 terminal
  //! only, so the D3 walk's own judge is never held): a SET_STREAM_FORMAT
  //! dispatched at the terminal is judged against the restored maps, never
  //! between a port's saved set and its reset set (D3 8.4).
  assign pp_gsi_wait_w = pp_gsi_req_w
                         && (!(gsi_srv2_r && gsi_sel_match_w)
                             || (amr_rs_run_w && (pp_gsi_kind_w == 2'd0)
                                 && (pp_gsi_sel_w == 4'd15)));
endmodule
`default_nettype wire
