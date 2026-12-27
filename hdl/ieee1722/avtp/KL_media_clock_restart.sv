/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */
/*
 * KL_media_clock_restart: the AVTP bit mr, "media clock restart", for every stream this end station sends.
 *
 * mr is a level. A talker toggles it to tell its listeners that the media clock restarted, and then keeps the new
 * level for at least eight of its AVTPDUs (IEEE 1722-2016 4.4.4.3 for media streams, 10.4.3 for CRF streams).
 *
 * Requests     The media clock's source changes, or restart_p_i pulses: the followed stream breaks off or toggles its
 *              own mr, or a followed CRF stream comes back (#761). A followed AAF stream that comes back is no request.
 *              The signal is mcr_restart_p_w in milan_datapath. A request goes to all streams at once.
 * Per stream   Each stream has a target level, takes it when its last level has been out for HOLD_PDU_P PDUs, and
 *              counts only its own PDUs. A CRF stream sends 500 PDUs a second and an AAF stream 8000, so they toggle
 *              at different times, and their levels may differ. That is harmless: a listener watches one stream.
 * Two requests A second request on a stream that still owes the first one its toggle does not add another (#387). The
 *              stream owes it until a PDU with the new level was reported on frame_p_i. After that a request is a new
 *              restart and waits for the eight PDUs.
 *
 * A PDU is reported when it has been sent, but it took its mr when it was launched. A request between these two
 * instants of the first PDU with a new level is still taken as the same one.
 *
 * A step of the PHC alone is no restart (#602); it shows in tu (KL_ptp_clock_validity).
 */

`default_nettype none

module KL_media_clock_restart #(
  //! number of streams
  parameter int unsigned N_TALKERS_P = 1,
  //! PDUs for which a level stays; the standard asks for 8 or more
  parameter int unsigned HOLD_PDU_P  = 8
)(
  input  wire                    clk_i,
  input  wire                    rst_n,

  //! pulse: restart, for every reason but a change of the source
  input  wire                    restart_p_i,
  //! clock_source_index of the CLOCK_DOMAIN. A change is a restart. It must be 0 after reset, or reset itself would
  //! count as one
  input  wire [15:0]             clk_src_i,

  //! stream t is sending
  input  wire [N_TALKERS_P-1:0]  streaming_i,

  //! pulse: a PDU was sent, with its stream and the mr it carried. KL_talker_diag_ctx counts MEDIA_RESET from the same
  //! three signals
  input  wire                    frame_p_i,
  input  wire [3:0]              frame_idx_i,
  input  wire                    frame_mr_i,

  //! the mr for the next PDU of each stream
  output logic [N_TALKERS_P-1:0] mr_o
);

  if (N_TALKERS_P < 1 || N_TALKERS_P > 16)
    $error("KL_media_clock_restart: N_TALKERS_P=%0d outside 1..16 (4-bit idx).",
           N_TALKERS_P);
  if (HOLD_PDU_P < 8)
    $error("KL_media_clock_restart: HOLD_PDU_P=%0d below the 1722-2016 4.4.4.3 floor of 8.",
           HOLD_PDU_P);

  localparam int unsigned IXW_C   = $clog2(N_TALKERS_P == 1 ? 2 : N_TALKERS_P);
  localparam int unsigned HOLDW_C = $clog2(HOLD_PDU_P + 1);

  //! the level each stream shall have
  logic [N_TALKERS_P-1:0]   tgt_r /* verilator public_flat_rw */;
  logic [15:0]              clk_src_q_r;
  wire                      src_change_w = (clk_src_q_r != clk_src_i);
  //! PDUs sent with the present level, up to HOLD_PDU_P. 0 on a sending stream: no listener has seen the level yet
  logic [HOLDW_C-1:0]       hold_r [N_TALKERS_P];

  wire                      idx_ok_w = 32'(frame_idx_i) < N_TALKERS_P;
  wire [IXW_C-1:0]          fidx_w   = frame_idx_i[IXW_C-1:0];

  always_ff @(posedge clk_i) begin : mcr_track
    if (!rst_n) begin
      tgt_r <= '0;
      mr_o  <= '0;
      clk_src_q_r <= 16'd0;
      for (int t = 0; t < N_TALKERS_P; t++)
        hold_r[t] <= HOLDW_C'(HOLD_PDU_P);
    end else begin
      clk_src_q_r <= clk_src_i;

      // The target is the opposite of the level in use. On a stream that still waits it is so already, so a second
      // request changes nothing.
      if (restart_p_i | src_change_w) tgt_r <= ~mr_o;
      // A stream that took a new level but sent no PDU with it keeps that level: its listeners will see this toggle.
      for (int t = 0; t < N_TALKERS_P; t++)
        if ((restart_p_i | src_change_w) && streaming_i[t] && (hold_r[t] == '0))
          tgt_r[t] <= mr_o[t];

      // A PDU that was launched before the toggle carries the old level and does not count.
      if (frame_p_i && idx_ok_w && (frame_mr_i == mr_o[fidx_w])
          && (hold_r[fidx_w] != HOLDW_C'(HOLD_PDU_P)))
        hold_r[fidx_w] <= hold_r[fidx_w] + 1'b1;

      for (int t = 0; t < N_TALKERS_P; t++) begin
        if (!streaming_i[t]) begin
          // Nothing to hold on a stream that does not send: it starts with the target.
          mr_o[t]   <= tgt_r[t];
          hold_r[t] <= HOLDW_C'(HOLD_PDU_P);
        end
        else if ((mr_o[t] != tgt_r[t]) && (hold_r[t] == HOLDW_C'(HOLD_PDU_P))) begin : g_adopt
          mr_o[t]   <= tgt_r[t];
          hold_r[t] <= '0;
        end
      end
    end
  end : mcr_track

endmodule

`default_nettype wire
