/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */

/*
------------------------------------------------------------------------------
  File        : avtp_stream_parser.sv
  Author      : Kebag Logic

  Date        : 2026-07-05
  Description : AVTP stream identifier + presentation-time extractor. It is a NON-INTRUSIVE
                MONITOR on an RX AXI-Stream carrying full Ethernet frames: it
                never backpressures or modifies the data path, it just parses
                each frame's header and, for AVTP stream packets whose
                stream_id matches a programmable table, emits one metadata pulse
                per frame carrying every matching table entry (`match_vec`),
                the highest of them (`match_index`), the 64-bit stream_id, the
                32-bit AVTP presentation timestamp and the subtype. Several
                entries can hold one stream_id: IEEE 1722.1-2021 8.2 lets each
                sink bind on its own, so one stream can be the source of several
                Stream Inputs, and the monitor serves the PDU to each context
                `match_vec` names (#948). `match_index` remains for the
                diagnostics that report one entry.

                Frame byte layout parsed (big-endian on the wire; this module
                converts LE beats when BIG_ENDIAN=0, like traffic_classifier):
                  [0..11]  dst/src MAC
                  [12..13] TPID: 0x8100 -> C-VLAN present (AVTP hdr +4), else
                           this is the EtherType
                  AVTP EtherType 0x22F0 at [12] (no VLAN) or [16] (VLAN)
                  AVTP common stream header at O = 14 (no VLAN) / 18 (VLAN):
                    O+0      subtype
                    O+1      [7]sv [6:4]version [3]mr (media clock
                             restart) [2:1]f_s_d [0]tv (timestamp valid)
                    O+2      sequence_num
                    O+3      [0]tu
                    O+4..11  stream_id (64-bit, MS byte first)
                    O+12..15 avtp_timestamp (32-bit presentation time)

                Only STREAM subtypes (AAF/CVF/CRF/IIDC/MMA/TSCF/SVF/RVF) with
                sv=1 AND version=0 are considered; an unsupported (non-zero)
                version is DISCARDED whole per IEEE 1722-2016 4.4.3.4 - no
                parse_valid, no match_valid, no counter tick, so downstream
                never sees the PDU. Control subtypes (ADP/AECP/ACMP/MAAP) and
                non-AVTP frames produce no match. `match_valid`
                pulses one cycle, on the last beat of a good frame: a frame
                that the MAC marks as bad gives no pulse and no count (#1035).

  Company     : Kebag Logic
  Project     : Milan AVTP
------------------------------------------------------------------------------
*/

`include "ethernet_packet_pkg.sv"
import ethernet_packet_pkg::*;
import avtp_subtype_pkg::*;

`default_nettype none

module avtp_stream_parser #(
  parameter int TDATA_WIDTH = 64,     //! AXIS data width
  parameter bit BIG_ENDIAN  = 0,      //! 0 = LE beats (datapath default)
  parameter int N_STREAMS   = 8,      //! programmable stream-match table depth
  //! match-index width; $clog2(1) = 0 would make the port an illegal
  //! ascending [-1:0] range, so N_STREAMS = 1 floors at one bit
  localparam int IDXW_P     = (N_STREAMS <= 1) ? 1 : $clog2(N_STREAMS)
)(
  input  wire clk,                    //! clock
  input  wire resetn,                 //! synchronous active-low reset

  //! --- programmable stream-match table (from CSR, later integration) ---
  input  wire [64*N_STREAMS-1:0] cfg_stream_id_i,   //! per-entry match stream_id
  input  wire [N_STREAMS-1:0]    cfg_stream_en_i,   //! per-entry valid

  //! --- monitored RX AXI-Stream (observed, never driven) ---
  input  wire [TDATA_WIDTH-1:0]     s_tdata_i,
  input  wire [TDATA_WIDTH/8-1:0]   s_tkeep_i,
  input  wire                       s_tvalid_i,
  input  wire                       s_tready_i,
  input  wire                       s_tlast_i,
  input  wire                       s_tuser_i,       //! with the last beat: the frame is bad (wrong FCS or too short)

  //! --- extracted per-frame metadata (one-cycle pulse on match) ---
  output logic                      match_valid_o,   //! matched AVTP stream frame
  output logic [IDXW_P-1:0]         match_index_o,   //! highest matched table entry
  output logic [N_STREAMS-1:0]      match_vec_o,     //! every matched table entry
  output logic [63:0]               stream_id_o,     //! parsed stream_id
  output logic [31:0]               avtp_ts_o,       //! presentation time
  output logic [7:0]                subtype_o,       //! AVTP subtype
  output logic                      ts_valid_o,      //! tv bit (ts is meaningful)
//! mr (media clock restart), IEEE 1722-2016 4.4.4.3 - a LEVEL the talker
//! TOGGLES on a media-clock restart and then holds for >= 8 AVTPDUs. The
//! listener's Milan Table 5.6 MEDIA_RESET counts the TOGGLE, so the
//! consumer keeps the previous value per stream; this port is the raw bit.
output logic                      media_restart_o, //! mr bit (O+1 bit 3)
  output logic [7:0]                seq_num_o,       //! sequence_num (O+2)
  output logic                      ts_uncertain_o,  //! tu bit (O+3 bit 0)
  output logic [63:0]               fsh_o,           //! format-specific header
  output logic [63:0]               fsh2_o,          //! bytes o+24..31 (CRF ts low)
  output logic                      parse_valid_o,   //! fire pulse, unmatched too
  output logic [7:0]                b3_o,            //! AVTP byte o+3 (CRF type)
                                                     //! bytes O+16..O+23 (AAF:
                                                     //! format/nsr/ch/depth/
                                                     //! data_len/sp+evt)
  //! free-running counters (RMON-style, cleared by reset)
  output logic [31:0]               avtp_frames_o,   //! AVTP stream frames seen
  output logic [31:0]               matched_frames_o //! of those, matched a stream
);

  // Enough header bytes: worst case VLAN -> O=18, last needed byte is the
  // format-specific header's O+23 = 41 (AAF sp/event live at O+22).
  localparam int HDR_BYTES  = 56;                 // 7 beats @ 64b: CRF's 64-bit
                                                  // timestamp ends at o+27 = 45
                                                  // (VLAN o=18); fsh2 runs to
                                                  // o+31 = 49
  localparam int HDRW       = HDR_BYTES * 8;
  localparam int BPW        = TDATA_WIDTH / 8;     // bytes per beat
  localparam int IDXW       = IDXW_P;

  //! input pipeline stage (2026-07-21): the RX-CDC FIFO's BRAM dout fed
  //! this parser's shift/capture cones directly - BRAM Tco + the widened
  //! fsh2/type capture fanout broke the AX 100 MHz builds (AX25 -0.478:
  //! storage_32/CLKARDCLK -> avtp_ts/fsh2 CE). One register stage in
  //! front (the aecp-ingress input-reg medicine) restores the budget; the
  //! parser is a pure handshake-qualified tap, so every output pulse and
  //! capture shifts one cycle together - invisible to consumers (the dp
  //! TB's byte-exact PCM/accept alignment checks gate this claim).
  logic [TDATA_WIDTH-1:0] s_tdata_q;
  logic                   s_tvalid_q, s_tready_q, s_tlast_q, s_tuser_q;
  always_ff @(posedge clk) begin : in_reg
    if (!resetn) begin
      s_tvalid_q <= 1'b0;
      s_tready_q <= 1'b0;
      s_tlast_q  <= 1'b0;
      s_tuser_q  <= 1'b0;
      s_tdata_q  <= '0;
    end
    else begin
      s_tdata_q  <= s_tdata_i;
      s_tvalid_q <= s_tvalid_i;
      s_tready_q <= s_tready_i;
      s_tlast_q  <= s_tlast_i;
      s_tuser_q  <= s_tuser_i;
    end
  end : in_reg

  //! beat in big-endian byte order (byte 0 of the beat in the MS lane)
  wire [TDATA_WIDTH-1:0] beat_be = BIG_ENDIAN ? s_tdata_q
                                              : reorder_endian_func(s_tdata_q, TDATA_WIDTH);

  //! rolling header buffer, MS byte = frame byte 0 (same convention as the
  //! classifier). Shift a beat in on every accepted input beat until we hold
  //! HDR_BYTES; `bytes_in` saturates so mid/late beats don't disturb it.
  logic [HDRW-1:0]              hdr;
  logic [$clog2(HDR_BYTES+BPW):0] bytes_in;
  wire  in_acc  = s_tvalid_q && s_tready_q;
  wire  hdr_full_next = (bytes_in + BPW) >= HDR_BYTES;

  //! byte accessor into the MS-first buffer
  function automatic [7:0] hbyte(input int n);
    return hdr[HDRW-1 - n*8 -: 8];
  endfunction

  //! --- combinational field extraction from the (current) header buffer ---
  wire        vlan     = (hbyte(12) == ETH_TYPE_VLAN[15:8]) &&
                         (hbyte(13) == ETH_TYPE_VLAN[7:0]);
  wire [4:0]  et_off   = vlan ? 5'd16 : 5'd12;     // EtherType byte offset
  wire        is_avtp  = (hbyte(et_off)   == ETH_TYPE_AVTP[15:8]) &&
                         (hbyte(et_off+1) == ETH_TYPE_AVTP[7:0]);
  wire [5:0]  o        = et_off + 6'd2;            // AVTP common header offset
  wire [7:0]  subtype  = hbyte(o);
  wire [7:0]  b1       = hbyte(o+1);
  wire        sv       = b1[7];
  wire [2:0]  avtp_ver = b1[6:4];                // version: only 0 is legal
  wire        mr       = b1[3];
  wire        tv       = b1[0];
  wire [63:0] sid      = {hbyte(o+4), hbyte(o+5), hbyte(o+6),  hbyte(o+7),
                          hbyte(o+8), hbyte(o+9), hbyte(o+10), hbyte(o+11)};
  wire [31:0] ats      = {hbyte(o+12), hbyte(o+13), hbyte(o+14), hbyte(o+15)};
  wire [7:0]  seq      = hbyte(o+2);
  wire        tu       = hbyte(o+3) & 8'h01 ? 1'b1 : 1'b0;
  wire [63:0] fsh      = {hbyte(o+16), hbyte(o+17), hbyte(o+18), hbyte(o+19),
                          hbyte(o+20), hbyte(o+21), hbyte(o+22), hbyte(o+23)};
  //! second format-specific word (o+24..o+31): for CRF this carries the
  //! 64-bit reference timestamp's low half (ts = {fsh[31:0], fsh2[63:32]})
  wire [63:0] fsh2     = {hbyte(o+24), hbyte(o+25), hbyte(o+26), hbyte(o+27),
                          hbyte(o+28), hbyte(o+29), hbyte(o+30), hbyte(o+31)};

  //! stream subtypes (IEEE 1722-2016 Table 6): 0x00..0x07 are the stream data
  //! subtypes (IIDC, MMA, AAF, CVF, CRF, TSCF, SVF, RVF).
  wire is_stream_subtype = (subtype <= 8'h07);

  //! match the parsed stream_id against the enabled table entries: every
  //! entry that holds it, since several sinks may bind one stream (#948)
  logic                match_hit;
  logic [IDXW-1:0]     match_idx;
  logic [N_STREAMS-1:0] match_vec;
  always_comb begin
    match_hit = 1'b0;
    match_idx = '0;
    for (int e = 0; e < N_STREAMS; e++) begin
      match_vec[e] = cfg_stream_en_i[e] && (cfg_stream_id_i[e*64 +: 64] == sid);
      if (match_vec[e]) begin
        match_hit = 1'b1;
        match_idx = IDXW'(e);
      end
    end
  end

  //! the parse fires on the last beat of a good frame, so exactly once per frame:
  //! only then is the FCS known (IEEE 802.3 4.2.4.1.2), and nothing downstream
  //! sees a bad frame (#1035). It fires only for AVTP stream packets with sv=1 and
  //! version=0. A non-zero version never fires: that IS the IEEE 1722-2016
  //! 4.4.3.4 discard ("it shall discard the AVTPDU") - no parse/match pulse,
  //! no avtp_frames tick, nothing downstream ever sees the PDU.
  wire hdr_ready = (bytes_in >= HDR_BYTES);
  wire fire      = in_acc && s_tlast_q && !s_tuser_q && hdr_ready && is_avtp &&
                   is_stream_subtype && sv && (avtp_ver == 3'd0);

  always_ff @(posedge clk) begin : parse
    if (!resetn) begin
      hdr            <= '0;
      bytes_in       <= '0;
      match_valid_o  <= 1'b0;
      match_index_o  <= '0;
      match_vec_o    <= '0;
      stream_id_o    <= '0;
      avtp_ts_o      <= '0;
      subtype_o      <= '0;
      ts_valid_o     <= 1'b0;
      media_restart_o <= 1'b0;
      seq_num_o      <= '0;
      ts_uncertain_o <= 1'b0;
      fsh_o          <= '0;
      fsh2_o         <= '0;
      parse_valid_o  <= 1'b0;
      b3_o           <= '0;
      avtp_frames_o  <= '0;
      matched_frames_o <= '0;
    end else begin
      match_valid_o <= 1'b0;               // default: single-cycle pulse
      parse_valid_o <= 1'b0;

      if (in_acc) begin
        // shift the beat in until the buffer holds the header
        if (!hdr_ready)
          hdr <= {hdr[HDRW-TDATA_WIDTH-1:0], beat_be};
        if (!hdr_full_next && !hdr_ready)
          bytes_in <= bytes_in + BPW;
        else if (!hdr_ready)
          bytes_in <= HDR_BYTES[$clog2(HDR_BYTES+BPW):0];

        if (fire) begin
          match_index_o    <= IDXW'(match_idx);
          match_vec_o      <= match_vec;
          stream_id_o      <= sid;
          avtp_ts_o        <= ats;
          subtype_o        <= subtype;
          ts_valid_o       <= tv;
          media_restart_o  <= mr;
          seq_num_o        <= seq;
          ts_uncertain_o   <= tu;
          fsh_o            <= fsh;
          fsh2_o           <= fsh2;
          b3_o             <= hbyte(o+3);
          parse_valid_o    <= 1'b1;
          match_valid_o    <= match_hit;
          avtp_frames_o    <= avtp_frames_o + 1'b1;
          if (match_hit) matched_frames_o <= matched_frames_o + 1'b1;
        end

        if (s_tlast_q) begin               // end of frame: rearm for the next
          bytes_in <= '0;
        end
      end
    end
  end : parse

endmodule

`default_nettype wire
