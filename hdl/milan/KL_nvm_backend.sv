/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */

/*
 * KL_nvm_backend: the storage device behind the saved-state port of the protocol processor.
 *
 * It keeps the saved records in main memory, one after the other: the image. A READ takes its bytes from there, a
 * WRITE puts them there and an ERASE fills a span with 0xFF. It never touches flash: the firmware loads the image
 * from flash at boot and copies it back later.
 *
 * Until the firmware has set an image length the module acts as an empty flash: reads give 0xFF, writes are taken
 * and dropped, erases end at once. Until it has also marked the image valid, reads still give 0xFF.
 *
 * An operation fails (dev_err_o) when the memory reports an error or the bytes of a WRITE stop coming. With an image
 * set, it also fails when the record does not exist or the span leaves the record or the image.
 *
 * Words used below:
 *   open record   its bytes may be half written. All records are open after a reset and after a new image base,
 *                 length or map table. A WRITE or an ERASE opens its record. A completed WRITE of the whole record
 *                 closes it; an accepted load closes all.
 *   capture       the firmware copies the image for flash: ARM, copy, ATTEST, write the flash, ACK. The ACK quotes
 *                 the number of the capture. From ARM until ATTEST the module holds back every WRITE and ERASE, but
 *                 for T_HOLD_MS_P at most.
 *   attested      no WRITE or ERASE was granted between ARM and ATTEST. One granted before the ARM may still be
 *                 writing. Its record is open, so the firmware does not copy it
 *   load          at boot the firmware sets base, length and map tables, fills the image and strobes RELOAD. The
 *                 module accepts it only if no WRITE or ERASE reached the image since the last of these settings.
 *                 Without an accepted load no capture is taken.
 *   dirty         a completed record is not in an acknowledged flash copy yet
 *   pending       a producer holds a change, or a record is open
 *
 * How it works: doc/KL_nvm_backend.md. Reasons: docs/design/SAVED_STATE_FASTCONNECT.md (FASTCONNECT below) and
 * docs/design/SAVED_STATE_SNAPSHOT_OWNERSHIP.md (OWNERSHIP below).
 */
`default_nettype none

module KL_nvm_backend #(
    //! core clock in Hz
    parameter int unsigned CLK_HZ_P       = 125_000_000,
    //! how many records of each kind the image holds; KL_pp_shadow passes the shape's own numbers
    parameter int unsigned N_STREAM_IN_P  = 9,
    parameter int unsigned N_STREAM_OUT_P = 9,
    parameter int unsigned N_SPORT_IN_P   = 8,
    parameter int unsigned N_SPORT_OUT_P  = 8,
    parameter int unsigned N_AUDIO_UNIT_P = 1,
    parameter int unsigned N_CLK_DOM_P    = 1,
    parameter int unsigned N_NAME_P       = 99,
    //! in ms, FASTCONNECT 9.4: longest time without a heartbeat, and longest commit from START to ACK
    parameter int unsigned T_ALIVE_MS_P   = 2000,
    parameter int unsigned T_COMMIT_MS_P  = 8000,
    //! longest time in ms that one capture holds back a WRITE or an ERASE
    parameter int unsigned T_HOLD_MS_P    = 50,
    //! longest wait in ms for the next byte of a WRITE (#1154). An initiator that gives up in the middle of a record
    //! sends no more bytes; without this bound the WRITE would hold the module until reset
    parameter int unsigned T_WSTARVE_MS_P = 50,
    //! width of the capture number
    parameter int unsigned CAP_ID_W_P     = 16
) (
    input  wire         clk_i,          //! core clock
    input  wire         rst_n,          //! synchronous active-low reset

    //! ---- device face: one operation on one record ----
    input  wire         dev_req_i,      //! command request, held until dev_gnt_o
    output logic        dev_gnt_o,      //! command accepted (one cycle)
    input  wire  [1:0]  dev_op_i,       //! READ / WRITE / ERASE_REGION
    input  wire  [7:0]  dev_region_i,   //! record id (FASTCONNECT 4.2)
    input  wire  [15:0] dev_offset_i,   //! byte offset inside the record
    input  wire  [15:0] dev_len_i,      //! byte count (ERASE: 0 = whole record)
    input  wire         dev_wvalid_i,   //! write byte present
    output logic        dev_wready_o,   //! this module accepts the write byte
    input  wire  [7:0]  dev_wdata_i,    //! write byte
    output logic        dev_rvalid_o,   //! read byte present
    output logic [7:0]  dev_rdata_o,    //! read byte
    input  wire         dev_rready_i,   //! initiator accepts the read byte
    output logic        dev_busy_o,     //! command in flight
    output logic        dev_done_o,     //! one-cycle pulse: complete
    output logic        dev_err_o,      //! one-cycle pulse: failed

    //! ---- main memory: one read or one write at a time ----
    output logic        mem_req_valid_o,  //! read request, held until ready
    input  wire         mem_req_ready_i,  //! bridge accepts the request
    output logic [31:0] mem_req_addr_o,   //! byte address, 8-byte aligned
    output logic [8:0]  mem_req_beats_o,  //! 64-bit beats in the burst (1)
    input  wire         mem_rsp_valid_i,  //! response beat present
    output logic        mem_rsp_ready_o,  //! this module takes the beat
    input  wire  [63:0] mem_rsp_data_i,   //! beat data, big-endian byte lane
    input  wire         mem_rsp_last_i,   //! final beat of the burst
    input  wire         mem_rsp_err_i,    //! the read failed
    output logic        mem_wr_valid_o,   //! write presented, held until ready
    input  wire         mem_wr_ready_i,   //! bridge accepts the write
    output logic [31:0] mem_wr_addr_o,    //! byte address, 8-byte aligned
    output logic [63:0] mem_wr_data_o,    //! lane data (byte replicated)
    output logic [7:0]  mem_wr_strb_o,    //! per-byte enable, bit n = byte n
    input  wire         mem_wr_done_i,    //! write committed (one-cycle pulse)
    input  wire         mem_wr_err_i,     //! ... and it failed

    //! ---- register window (PP_NVM_SEL, PP_NVM_DATA, PP_NVM_STAT) ----
    //! word address: [5] = 0: [4:0] is one of the R_* words below;
    //! [5] = 1: map table entry, [4] 0 input 1 output, [3:0] port
    input  wire         csr_sel_i,      //! CSR access
    input  wire         csr_we_i,       //! 1 = write
    input  wire  [5:0]  csr_addr_i,     //! see above
    input  wire  [31:0] csr_wdata_i,    //! write data
    output logic [31:0] csr_rdata_o,    //! read data

    //! ---- what the producers of records report ----
    //! a level: 1 while a producer holds a change it has not written yet. No ACK clears it
    input  wire         pend_i,
    //! a producer gave up a change after its last retry; stays 1 until reset
    input  wire         alarm_i,

    //! ---- status (FASTCONNECT 9.1) ----
    output logic        nvm_backed_o,   //! a writer is there and answers in time
    output logic        nvm_dirty_o,    //! a completed record is not in a flash copy yet
    output logic        nvm_stale_o,    //! a loss that has not been made good
    output logic [3:0]  nvm_verdict_o,  //! the firmware's last result (FASTCONNECT 6.2)
    output logic        img_valid_o,    //! the firmware marked the image valid
    //! an accepted change is in no completed record yet: pend_i, or a record is open
    output logic        nvm_pend_o,
    output logic        nvm_unres_o,    //! diagnostic: at least one record is open
    //! a capture is open: the firmware may be writing the flash. A REBOOT's reload waits for its end
    output logic        nvm_owed_o
);

  // operations of the device face; 2'b11 is reserved
  localparam logic [1:0] OP_READ_C  = 2'd0;
  localparam logic [1:0] OP_WRITE_C = 2'd1;
  localparam logic [1:0] OP_ERASE_C = 2'd2;

  localparam int unsigned REC_HDR_C = 8;     // header of a record, bytes
  localparam int unsigned NAME_BYTES_C = 64;    // one name, bytes

  // First id of each kind of record (FASTCONNECT 4.2): CFG configuration index, SYS_UID system unique id, RATE
  // sampling rate, CLK_SRC clock source, CLK_REF media clock reference, BIND binding of an input, FMT_IN and FMT_OUT
  // stream format, PTIME_OFS presentation time offset, MAP_IN and MAP_OUT channel map, NAME name
  localparam int unsigned ID_CFG_C       = 'h00;
  localparam int unsigned ID_SYS_UID_C   = 'h01;
  localparam int unsigned ID_RATE_C      = 'h02;
  localparam int unsigned ID_CLK_SRC_C   = 'h0A;
  localparam int unsigned ID_CLK_REF_C   = 'h12;
  localparam int unsigned ID_BIND_C      = 'h20;
  localparam int unsigned ID_FMT_IN_C    = 'h30;
  localparam int unsigned ID_FMT_OUT_C   = 'h40;
  localparam int unsigned ID_PTIME_OFS_C = 'h50;
  localparam int unsigned ID_MAP_IN_C    = 'h60;
  localparam int unsigned ID_MAP_OUT_C   = 'h70;
  localparam int unsigned ID_NAME_C      = 'h80;
  //! ids 0x80 to 0xFF. sw/builder reads this line and refuses a configuration with more names (#652)
  localparam int unsigned N_NAME_MAX_C = 128;

  // bytes of a record with its header. A channel-map record has no fixed size: map_in_len_r, map_out_len_r
  localparam int unsigned SZ_CFG_C       = REC_HDR_C + 2;
  localparam int unsigned SZ_SYS_UID_C   = REC_HDR_C + 8;
  localparam int unsigned SZ_RATE_C      = REC_HDR_C + 4;
  localparam int unsigned SZ_CLK_SRC_C   = REC_HDR_C + 2;
  localparam int unsigned SZ_CLK_REF_C   = REC_HDR_C + 66;
  localparam int unsigned SZ_BIND_C      = REC_HDR_C + 20;
  localparam int unsigned SZ_FMT_C       = REC_HDR_C + 8;
  localparam int unsigned SZ_PTIME_OFS_C = REC_HDR_C + 4;
  localparam int unsigned SZ_NAME_C      = REC_HDR_C + NAME_BYTES_C;

  // where each kind begins in the image. The kinds from the output maps on follow the input maps, whose size is known
  // only at run time: map_out_base_w, name_base_w
  localparam int unsigned BASE_CFG_C       = 0;
  localparam int unsigned BASE_SYS_UID_C   = BASE_CFG_C       + SZ_CFG_C;
  localparam int unsigned BASE_RATE_C      = BASE_SYS_UID_C   + SZ_SYS_UID_C;
  localparam int unsigned BASE_CLK_SRC_C   = BASE_RATE_C      + N_AUDIO_UNIT_P * SZ_RATE_C;
  localparam int unsigned BASE_CLK_REF_C   = BASE_CLK_SRC_C   + N_CLK_DOM_P    * SZ_CLK_SRC_C;
  localparam int unsigned BASE_BIND_C      = BASE_CLK_REF_C   + N_CLK_DOM_P    * SZ_CLK_REF_C;
  localparam int unsigned BASE_FMT_IN_C    = BASE_BIND_C      + N_STREAM_IN_P  * SZ_BIND_C;
  localparam int unsigned BASE_FMT_OUT_C   = BASE_FMT_IN_C    + N_STREAM_IN_P  * SZ_FMT_C;
  localparam int unsigned BASE_PTIME_OFS_C = BASE_FMT_OUT_C   + N_STREAM_OUT_P * SZ_FMT_C;
  localparam int unsigned BASE_MAP_IN_C    = BASE_PTIME_OFS_C + N_STREAM_OUT_P * SZ_PTIME_OFS_C;

  // ---- shapes that are refused. One format string for each $error: a further string would print as a value ----
  if (N_STREAM_IN_P < 1 || N_STREAM_IN_P > 16 || N_STREAM_OUT_P < 1 || N_STREAM_OUT_P > 16) begin : g_refuse_streams
    $error("KL_nvm_backend: N_STREAM_IN_P=%0d / N_STREAM_OUT_P=%0d outside 1..16: the BINDING, FORMAT and OFFSET blocks hold sixteen ids each (0x20, 0x30, 0x40, 0x50).",
           N_STREAM_IN_P, N_STREAM_OUT_P);
  end else if (N_SPORT_IN_P < 1 || N_SPORT_IN_P > 16 || N_SPORT_OUT_P < 1 || N_SPORT_OUT_P > 16) begin : g_refuse_sports
    $error("KL_nvm_backend: N_SPORT_IN_P=%0d / N_SPORT_OUT_P=%0d outside 1..16: the channel-map blocks hold sixteen ids each (0x60, 0x70) and the tables are indexed by csr_addr_i[3:0].",
           N_SPORT_IN_P, N_SPORT_OUT_P);
  end else if (N_AUDIO_UNIT_P < 1 || N_AUDIO_UNIT_P > 8 || N_CLK_DOM_P < 1 || N_CLK_DOM_P > 8) begin : g_refuse_units
    $error("KL_nvm_backend: N_AUDIO_UNIT_P=%0d / N_CLK_DOM_P=%0d outside 1..8: the RATE block (0x02) and the CLOCK_SOURCE block (0x0A) hold eight ids each.",
           N_AUDIO_UNIT_P, N_CLK_DOM_P);
  end else if (N_NAME_P < 1 || N_NAME_P > N_NAME_MAX_C) begin : g_refuse_names
    $error("KL_nvm_backend: N_NAME_P=%0d outside 1..%0d: the NAME block is 0x80..0xFF.",
           N_NAME_P, N_NAME_MAX_C);
  end else if (CLK_HZ_P < 1000) begin : g_refuse_clock
    $error("KL_nvm_backend: CLK_HZ_P=%0d is below 1 kHz, so no millisecond tick can be derived for the section 9.4 deadlines.",
           CLK_HZ_P);
  end else if (T_ALIVE_MS_P < 1 || T_ALIVE_MS_P > 65535 || T_COMMIT_MS_P < 1 || T_COMMIT_MS_P > 65535) begin : g_refuse_deadlines
    $error("KL_nvm_backend: T_ALIVE_MS_P=%0d / T_COMMIT_MS_P=%0d outside 1..65535: the deadline down-counters are sixteen bits wide.",
           T_ALIVE_MS_P, T_COMMIT_MS_P);
  end else if (T_HOLD_MS_P < 1 || T_HOLD_MS_P >= T_COMMIT_MS_P) begin : g_refuse_hold
    $error("KL_nvm_backend: T_HOLD_MS_P=%0d must be at least 1 and below T_COMMIT_MS_P=%0d: the hold bounds a copy, never a flash transaction.",
           T_HOLD_MS_P, T_COMMIT_MS_P);
  end else if (T_WSTARVE_MS_P < 1 || T_WSTARVE_MS_P > 65535) begin : g_refuse_wstarve
    $error("KL_nvm_backend: T_WSTARVE_MS_P=%0d outside 1..65535: 0 would end a write between two live bytes, and the range is the 16 bits of the other deadlines.",
           T_WSTARVE_MS_P);
  end else if (CAP_ID_W_P < 2 || CAP_ID_W_P > 16) begin : g_refuse_capid
    $error("KL_nvm_backend: CAP_ID_W_P=%0d outside 2..16: the identity rides the acknowledgement word's upper half.",
           CAP_ID_W_P);
  end

  localparam int unsigned REGION_W_C = 9;

  // ---- where a record is: its id gives its first byte and its length ----
  //! channel-map records, for each port: the bytes of the maps before it, and its own bytes. The firmware loads them
  logic [15:0] map_in_prefix_r [0:N_SPORT_IN_P-1];
  logic [15:0] map_in_len_r    [0:N_SPORT_IN_P-1];
  logic [15:0] map_out_prefix_r [0:N_SPORT_OUT_P-1];
  logic [15:0] map_out_len_r    [0:N_SPORT_OUT_P-1];

  localparam int unsigned MAP_IN_IDX_W_C  = (N_SPORT_IN_P  > 1)
                                          ? $clog2(N_SPORT_IN_P)  : 1;
  localparam int unsigned MAP_OUT_IDX_W_C = (N_SPORT_OUT_P > 1)
                                          ? $clog2(N_SPORT_OUT_P) : 1;

  logic [17:0] rec_base_w;
  logic [11:0] rec_len_w;
  logic        rec_allocated_w;
  logic [MAP_IN_IDX_W_C-1:0]  map_in_port_w;
  logic [MAP_OUT_IDX_W_C-1:0] map_out_port_w;
  logic [17:0] map_out_base_w, name_base_w;
  logic [REGION_W_C-1:0] region_w;

  //! 9 bits: the end of the last kind can be 0x100
  assign region_w = {1'b0, dev_region_i};

  //! meaningful only for an id of the kind; the decode below reads them only then
  assign map_in_port_w  = MAP_IN_IDX_W_C'(dev_region_i - 8'(ID_MAP_IN_C));
  assign map_out_port_w = MAP_OUT_IDX_W_C'(dev_region_i - 8'(ID_MAP_OUT_C));

  //! the kind before ends where its last port's record ends
  assign map_out_base_w = 18'(BASE_MAP_IN_C)
                        + 18'(map_in_prefix_r[MAP_IN_IDX_W_C'(N_SPORT_IN_P  - 1)])
                        + 18'(map_in_len_r   [MAP_IN_IDX_W_C'(N_SPORT_IN_P  - 1)]);
  assign name_base_w    = map_out_base_w
                        + 18'(map_out_prefix_r[MAP_OUT_IDX_W_C'(N_SPORT_OUT_P - 1)])
                        + 18'(map_out_len_r   [MAP_OUT_IDX_W_C'(N_SPORT_OUT_P - 1)]);

  always_comb begin
    rec_base_w      = 18'd0;
    rec_len_w       = 12'd0;
    rec_allocated_w = 1'b0;
    if (region_w == REGION_W_C'(ID_CFG_C)) begin
      rec_base_w      = 18'(BASE_CFG_C);
      rec_len_w       = 12'(SZ_CFG_C);
      rec_allocated_w = 1'b1;
    end else if (region_w == REGION_W_C'(ID_SYS_UID_C)) begin
      rec_base_w      = 18'(BASE_SYS_UID_C);
      rec_len_w       = 12'(SZ_SYS_UID_C);
      rec_allocated_w = 1'b1;
    end else if (region_w >= REGION_W_C'(ID_RATE_C)
              && region_w <  REGION_W_C'(ID_RATE_C + N_AUDIO_UNIT_P)) begin
      rec_base_w      = 18'(BASE_RATE_C) + 18'(dev_region_i - 8'(ID_RATE_C)) * 18'(SZ_RATE_C);
      rec_len_w       = 12'(SZ_RATE_C);
      rec_allocated_w = 1'b1;
    end else if (region_w >= REGION_W_C'(ID_CLK_SRC_C)
              && region_w <  REGION_W_C'(ID_CLK_SRC_C + N_CLK_DOM_P)) begin
      rec_base_w      = 18'(BASE_CLK_SRC_C) + 18'(dev_region_i - 8'(ID_CLK_SRC_C)) * 18'(SZ_CLK_SRC_C);
      rec_len_w       = 12'(SZ_CLK_SRC_C);
      rec_allocated_w = 1'b1;
    end else if (region_w >= REGION_W_C'(ID_CLK_REF_C)
              && region_w <  REGION_W_C'(ID_CLK_REF_C + N_CLK_DOM_P)) begin
      rec_base_w      = 18'(BASE_CLK_REF_C) + 18'(dev_region_i - 8'(ID_CLK_REF_C)) * 18'(SZ_CLK_REF_C);
      rec_len_w       = 12'(SZ_CLK_REF_C);
      rec_allocated_w = 1'b1;
    end else if (region_w >= REGION_W_C'(ID_BIND_C)
              && region_w <  REGION_W_C'(ID_BIND_C + N_STREAM_IN_P)) begin
      rec_base_w      = 18'(BASE_BIND_C) + 18'(dev_region_i - 8'(ID_BIND_C)) * 18'(SZ_BIND_C);
      rec_len_w       = 12'(SZ_BIND_C);
      rec_allocated_w = 1'b1;
    end else if (region_w >= REGION_W_C'(ID_FMT_IN_C)
              && region_w <  REGION_W_C'(ID_FMT_IN_C + N_STREAM_IN_P)) begin
      rec_base_w      = 18'(BASE_FMT_IN_C) + 18'(dev_region_i - 8'(ID_FMT_IN_C)) * 18'(SZ_FMT_C);
      rec_len_w       = 12'(SZ_FMT_C);
      rec_allocated_w = 1'b1;
    end else if (region_w >= REGION_W_C'(ID_FMT_OUT_C)
              && region_w <  REGION_W_C'(ID_FMT_OUT_C + N_STREAM_OUT_P)) begin
      rec_base_w      = 18'(BASE_FMT_OUT_C) + 18'(dev_region_i - 8'(ID_FMT_OUT_C)) * 18'(SZ_FMT_C);
      rec_len_w       = 12'(SZ_FMT_C);
      rec_allocated_w = 1'b1;
    end else if (region_w >= REGION_W_C'(ID_PTIME_OFS_C)
              && region_w <  REGION_W_C'(ID_PTIME_OFS_C + N_STREAM_OUT_P)) begin
      rec_base_w      = 18'(BASE_PTIME_OFS_C) + 18'(dev_region_i - 8'(ID_PTIME_OFS_C)) * 18'(SZ_PTIME_OFS_C);
      rec_len_w       = 12'(SZ_PTIME_OFS_C);
      rec_allocated_w = 1'b1;
    end else if (region_w >= REGION_W_C'(ID_MAP_IN_C)
              && region_w <  REGION_W_C'(ID_MAP_IN_C + N_SPORT_IN_P)) begin
      rec_base_w      = 18'(BASE_MAP_IN_C) + 18'(map_in_prefix_r[map_in_port_w]);
      rec_len_w       = 12'(map_in_len_r[map_in_port_w]);
      rec_allocated_w = 1'b1;
    end else if (region_w >= REGION_W_C'(ID_MAP_OUT_C)
              && region_w <  REGION_W_C'(ID_MAP_OUT_C + N_SPORT_OUT_P)) begin
      rec_base_w      = map_out_base_w + 18'(map_out_prefix_r[map_out_port_w]);
      rec_len_w       = 12'(map_out_len_r[map_out_port_w]);
      rec_allocated_w = 1'b1;
    end else if (region_w >= REGION_W_C'(ID_NAME_C)
              && region_w <  REGION_W_C'(ID_NAME_C + N_NAME_P)) begin
      rec_base_w      = name_base_w + 18'(dev_region_i - 8'(ID_NAME_C)) * 18'(SZ_NAME_C);
      rec_len_w       = 12'(SZ_NAME_C);
      rec_allocated_w = 1'b1;
    end
  end

  // ---- registers ----
  localparam logic [4:0] R_IMG_BASE_C = 5'd0;
  localparam logic [4:0] R_IMG_LEN_C  = 5'd1;
  localparam logic [4:0] R_SEQ_C      = 5'd2;
  localparam logic [4:0] R_STAT_C     = 5'd3;
  localparam logic [4:0] R_ACK_C      = 5'd4;
  localparam logic [4:0] R_CAPID_C    = 5'd5;
  //! words 8 to 15: the open records, 32 ids in a word
  localparam logic [4:0] R_OWN0_C     = 5'd8;
  //! tells the firmware that this gateware knows captures; an older one reads 0 here
  localparam logic [7:0] CAP_TAG_C    = 8'hC3;
  //! results 11 to 13 (erase, program, verify): a flash operation of the firmware failed
  localparam logic [3:0] VD_ERASE_C   = 4'd11;
  localparam logic [3:0] VD_VERIFY_C  = 4'd13;

  logic [31:0] img_base_r;
  logic [31:0] img_len_r;
  logic [31:0] seq_r;
  logic [3:0]  verdict_r;
  logic        img_valid_r;
  logic        backed_r, stale_r, ever_backed_r;
  logic        reg_we_w, heartbeat_w, commit_ack_w, commit_start_w;
  logic        img_configured_w, img_readable_w;
  //! rebase_w: base, length or a map table is written, so no record's place or content is known any more
  logic        arm_w, attest_w, release_w, reload_w, rebase_w, map_we_w, flash_failed_w;
  logic        reload_ok_w;
  logic [CAP_ID_W_P-1:0] ack_id_w;

  assign reg_we_w       = csr_sel_i & csr_we_i & ~csr_addr_i[5];
  assign map_we_w       = csr_sel_i & csr_we_i &  csr_addr_i[5];
  assign heartbeat_w    = reg_we_w & (csr_addr_i[4:0] == R_ACK_C) & csr_wdata_i[0];
  assign commit_ack_w   = reg_we_w & (csr_addr_i[4:0] == R_ACK_C) & csr_wdata_i[1];
  assign commit_start_w = reg_we_w & (csr_addr_i[4:0] == R_ACK_C) & csr_wdata_i[2];
  assign arm_w          = reg_we_w & (csr_addr_i[4:0] == R_ACK_C) & csr_wdata_i[3];
  assign attest_w       = reg_we_w & (csr_addr_i[4:0] == R_ACK_C) & csr_wdata_i[4];
  assign release_w      = reg_we_w & (csr_addr_i[4:0] == R_ACK_C) & csr_wdata_i[5];
  assign reload_w       = reg_we_w & (csr_addr_i[4:0] == R_ACK_C) & csr_wdata_i[6];
  assign ack_id_w       = csr_wdata_i[16 +: CAP_ID_W_P];
  assign rebase_w       = (reg_we_w & ((csr_addr_i[4:0] == R_IMG_BASE_C)
                                      | (csr_addr_i[4:0] == R_IMG_LEN_C)))
                        | map_we_w;
  assign flash_failed_w = reg_we_w & (csr_addr_i[4:0] == R_STAT_C)
                        & (csr_wdata_i[3:0] >= VD_ERASE_C)
                        & (csr_wdata_i[3:0] <= VD_VERIFY_C);
  assign img_configured_w = (img_len_r != 32'd0);
  assign img_readable_w   = img_configured_w & img_valid_r;

  always_ff @(posedge clk_i) begin
    if (!rst_n) begin
      img_base_r  <= 32'd0;
      img_len_r   <= 32'd0;
      seq_r       <= 32'd0;
      verdict_r   <= 4'd0;
      img_valid_r <= 1'b0;
    end else if (reg_we_w) begin
      case (csr_addr_i[4:0])
        R_IMG_BASE_C: begin img_base_r <= csr_wdata_i; img_valid_r <= 1'b0; end
        R_IMG_LEN_C:  begin img_len_r  <= csr_wdata_i; img_valid_r <= 1'b0; end
        R_SEQ_C:      seq_r <= csr_wdata_i;
        //! [3:0] the firmware's last result (FASTCONNECT 6.2), [4] the image is valid
        R_STAT_C:     begin verdict_r <= csr_wdata_i[3:0]; img_valid_r <= csr_wdata_i[4]; end
        default:      ;
      endcase
    end
  end

  always_ff @(posedge clk_i) begin
    if (csr_sel_i && csr_we_i && csr_addr_i[5]) begin
      if (!csr_addr_i[4]) begin
        if (32'(csr_addr_i[3:0]) < 32'(N_SPORT_IN_P)) begin
          map_in_prefix_r[MAP_IN_IDX_W_C'(csr_addr_i[3:0])] <= csr_wdata_i[15:0];
          map_in_len_r   [MAP_IN_IDX_W_C'(csr_addr_i[3:0])] <= csr_wdata_i[31:16];
        end
      end else begin
        if (32'(csr_addr_i[3:0]) < 32'(N_SPORT_OUT_P)) begin
          map_out_prefix_r[MAP_OUT_IDX_W_C'(csr_addr_i[3:0])] <= csr_wdata_i[15:0];
          map_out_len_r   [MAP_OUT_IDX_W_C'(csr_addr_i[3:0])] <= csr_wdata_i[31:16];
        end
      end
    end
  end

  logic commit_busy_r;
  logic dev_busy_w;

  // ---- captures, open records, dirty ----
  logic                  cap_open_r, cap_hold_r, cap_valid_r, cap_attested_r;
  logic                  ack_refused_r, arm_refused_r;
  logic [CAP_ID_W_P-1:0] cap_id_r;
  localparam int unsigned HOLD_W_C = $clog2(T_HOLD_MS_P + 1);
  logic [HOLD_W_C-1:0]   hold_left_ms_r;
  logic                  dirty_live_r, dirty_cap_r, producer_pend_r;
  logic [255:0]          open_r;
  logic                  any_open_w, dirty_img_w;
  logic                  arm_ok_w, attest_ok_w, ack_ok_w, cap_close_w, cap_dropped_w;
  logic                  hold_expired_w, cap_spoiled_w, grant_mutation_w, rec_completed_w;
  //! kept from the grant: the record; the operation writes to the image; it is a WRITE of the whole record
  logic [7:0]            op_region_r;
  logic                  op_mutates_r, op_whole_write_r;
  //! opens the record one cycle after the grant, from op_region_r, so that one comparator for each record serves
  //! opening and closing. It is early enough for a capture: an ARM holds back the request of its own cycle, so the
  //! last grant before it opens its record in the cycle of the ARM
  logic                  grant_mutation_r;
  //! load_clean_r: no WRITE or ERASE reached the image since rebase_w. boot_load_open_r: a RELOAD can be accepted.
  //! load_accepted_r: one was; only a reset clears it
  logic                  load_clean_r, boot_load_open_r, reload_refused_r;
  logic                  load_accepted_r;
  logic                  mutation_busy_w, window_live_w;
  //! a capture is holding back a WRITE or an ERASE that could start now; the next ARM is refused then
  logic                  mutation_deferred_w, mutation_deferred_r;
  logic                  pending_w;

  assign any_open_w  = |open_r;
  assign dirty_img_w = dirty_live_r | dirty_cap_r;

  always_comb begin
    if (csr_addr_i[5]) begin
      if (!csr_addr_i[4]) begin
        csr_rdata_o = {map_in_len_r   [MAP_IN_IDX_W_C'(csr_addr_i[3:0])],
                       map_in_prefix_r[MAP_IN_IDX_W_C'(csr_addr_i[3:0])]};
      end else begin
        csr_rdata_o = {map_out_len_r   [MAP_OUT_IDX_W_C'(csr_addr_i[3:0])],
                       map_out_prefix_r[MAP_OUT_IDX_W_C'(csr_addr_i[3:0])]};
      end
    end else if (csr_addr_i[4:3] == R_OWN0_C[4:3]) begin
      csr_rdata_o = open_r[32 * csr_addr_i[2:0] +: 32];
    end else begin
      case (csr_addr_i[4:0])
        R_IMG_BASE_C: csr_rdata_o = img_base_r;
        R_IMG_LEN_C:  csr_rdata_o = img_len_r;
        R_SEQ_C:      csr_rdata_o = seq_r;
        //! the bits are described in REGISTER_MAP.md, PP_NVM_STAT
        R_STAT_C:     csr_rdata_o = {CAP_TAG_C, any_open_w, pending_w, arm_refused_r,
                                     ack_refused_r, cap_attested_r, cap_valid_r,
                                     cap_hold_r, cap_open_r,
                                     verdict_r, reload_refused_r, commit_busy_r,
                                     nvm_stale_o, dirty_img_w, img_valid_r,
                                     backed_r, img_configured_w, dev_busy_w,
                                     boot_load_open_r, load_accepted_r, 2'd0};
        R_CAPID_C:    csr_rdata_o = 32'(cap_id_r);
        default:      csr_rdata_o = 32'd0;
      endcase
    end
  end

  // ---- time in ms ----
  localparam int unsigned MS_DIV_C = (CLK_HZ_P >= 1000) ? CLK_HZ_P / 1000 : 1;
  localparam int unsigned MS_W_C   = (MS_DIV_C > 1) ? $clog2(MS_DIV_C) : 1;

  logic [MS_W_C-1:0] ms_div_r;
  logic              ms_tick_w;
  logic [15:0]       alive_left_ms_r;
  logic [15:0]       commit_left_ms_r;

  assign ms_tick_w = (ms_div_r == '0);

  always_ff @(posedge clk_i) begin
    if (!rst_n) ms_div_r <= MS_W_C'(MS_DIV_C - 1);
    else        ms_div_r <= ms_tick_w ? MS_W_C'(MS_DIV_C - 1) : ms_div_r - 1'b1;
  end

  // ---- backed and stale: is there a writer that keeps the state? (FASTCONNECT 9.2) ----
  logic alive_expired_w, commit_expired_w, loss_cause_w, loss_w;
  logic backed_next_w, stale_next_w, dirty_img_next_w;
  logic dirty_live_next_w, dirty_cap_next_w;

  //! the time is over at the tick that takes the count from 1 to 0; the strobes named here are still in time then
  assign alive_expired_w  = ms_tick_w & (alive_left_ms_r == 16'd1) & ~heartbeat_w;
  assign commit_expired_w = commit_busy_r & ms_tick_w & (commit_left_ms_r == 16'd1)
                            & ~commit_start_w & ~ack_ok_w & ~release_w;

  //! only a writer that was there once can be lost. alarm_i stays, so backed stays 0
  assign loss_cause_w = alive_expired_w | commit_expired_w | flash_failed_w | alarm_i;
  assign loss_w       = loss_cause_w & ever_backed_r;

  //! a loss wins over a heartbeat in the same cycle: the writer lives, but its commit or a change is lost
  assign backed_next_w = loss_cause_w ? 1'b0
                       : heartbeat_w  ? 1'b1
                                      : backed_r;

  //! stale ends when a writer is there and nothing is dirty. It reads the next values, so stale is never 1 while
  //! backed is 1 and dirty is 0
  assign dirty_img_next_w = dirty_live_next_w | dirty_cap_next_w;
  assign stale_next_w = loss_w                              ? 1'b1
                      : (backed_next_w & ~dirty_img_next_w) ? 1'b0
                                                            : stale_r;

  always_ff @(posedge clk_i) begin
    if (!rst_n) begin
      alive_left_ms_r  <= 16'd0;
      commit_left_ms_r <= 16'd0;
      commit_busy_r    <= 1'b0;
      backed_r         <= 1'b0;
      stale_r          <= 1'b0;
      ever_backed_r    <= 1'b0;
    end else begin
      if (heartbeat_w) begin
        alive_left_ms_r <= 16'(T_ALIVE_MS_P);
        ever_backed_r   <= 1'b1;
      end else if (ms_tick_w && (alive_left_ms_r != 16'd0)) begin
        alive_left_ms_r <= alive_left_ms_r - 16'd1;
      end

      if (commit_start_w) begin
        commit_left_ms_r <= 16'(T_COMMIT_MS_P);
        commit_busy_r    <= 1'b1;
      end else if (ack_ok_w || release_w || reload_ok_w || rebase_w) begin
        commit_busy_r <= 1'b0;
      end else if (commit_busy_r && ms_tick_w && (commit_left_ms_r != 16'd0)) begin
        commit_left_ms_r <= commit_left_ms_r - 16'd1;
        if (commit_left_ms_r == 16'd1) commit_busy_r <= 1'b0;
      end

      backed_r <= backed_next_w;
      stale_r  <= stale_next_w;
    end
  end

  // ---- the capture (OWNERSHIP 5.2) ----
  //! a commit that takes too long does not end the capture: a late ACK still counts
  logic img_replaced_w;
  assign img_replaced_w = reload_ok_w | rebase_w;
  //! refused while a request that an earlier capture held back still waits: no request is held back twice.
  //! load_accepted_r is the module's own check of the load; img_valid_r is only the firmware's word
  assign arm_ok_w       = arm_w & img_configured_w & img_valid_r & ~cap_open_r & ~img_replaced_w
                        & ~mutation_deferred_r & load_accepted_r;
  assign hold_expired_w = cap_hold_r & ms_tick_w & (hold_left_ms_r == HOLD_W_C'(1));
  //! possible only after T_HOLD_MS_P ran out; the copy may be half old, half new
  assign cap_spoiled_w  = grant_mutation_w & cap_open_r & ~cap_attested_r;
  assign attest_ok_w    = attest_w & cap_open_r & ~cap_attested_r & cap_valid_r
                        & ~cap_spoiled_w & ~img_replaced_w;
  assign ack_ok_w       = commit_ack_w & cap_open_r & cap_attested_r & cap_valid_r
                        & (ack_id_w == cap_id_r) & ~img_replaced_w;
  //! an ACK with another number is refused and changes nothing else; one with this number ends the capture,
  //! accepted or not
  assign cap_close_w    = cap_open_r & ((commit_ack_w & (ack_id_w == cap_id_r))
                                        | release_w | img_replaced_w);
  assign cap_dropped_w  = cap_close_w & ~ack_ok_w;

  //! dirty_live: completed records that the capture does not hold. dirty_cap: those it holds; only they are cleared by
  //! the ACK. A record completed in the cycle of the ARM stays live: the copy may lack it
  assign dirty_live_next_w = rec_completed_w ? 1'b1
                           : reload_ok_w     ? 1'b0
                           : arm_ok_w        ? 1'b0
                           : cap_dropped_w   ? (dirty_live_r | dirty_cap_r)
                                           : dirty_live_r;
  assign dirty_cap_next_w  = reload_ok_w                ? 1'b0
                           : arm_ok_w                   ? dirty_live_r
                           : (ack_ok_w | cap_dropped_w) ? 1'b0
                                                        : dirty_cap_r;

  always_ff @(posedge clk_i) begin
    if (!rst_n) begin
      cap_open_r      <= 1'b0;
      cap_hold_r      <= 1'b0;
      cap_valid_r     <= 1'b0;
      cap_attested_r  <= 1'b0;
      cap_id_r        <= '0;
      hold_left_ms_r  <= '0;
      ack_refused_r   <= 1'b0;
      arm_refused_r   <= 1'b0;
      dirty_live_r    <= 1'b0;
      dirty_cap_r     <= 1'b0;
      producer_pend_r <= 1'b0;
    end else begin
      cap_open_r     <= arm_ok_w ? 1'b1 : cap_close_w ? 1'b0 : cap_open_r;
      cap_hold_r     <= arm_ok_w ? 1'b1
                      : (cap_close_w | attest_w | hold_expired_w) ? 1'b0 : cap_hold_r;
      cap_valid_r    <= arm_ok_w ? 1'b1
                      : (cap_close_w | cap_spoiled_w) ? 1'b0 : cap_valid_r;
      cap_attested_r <= arm_ok_w ? 1'b0
                      : cap_close_w ? 1'b0 : attest_ok_w ? 1'b1 : cap_attested_r;
      if (arm_ok_w) cap_id_r <= cap_id_r + 1'b1;
      if (arm_ok_w)
        hold_left_ms_r <= HOLD_W_C'(T_HOLD_MS_P);
      else if (cap_hold_r && ms_tick_w && (hold_left_ms_r != '0))
        hold_left_ms_r <= hold_left_ms_r - 1'b1;
      if (commit_ack_w) ack_refused_r <= ~ack_ok_w;
      else if (arm_ok_w) ack_refused_r <= 1'b0;
      if (arm_w) arm_refused_r <= ~arm_ok_w;
      dirty_live_r    <= dirty_live_next_w;
      dirty_cap_r     <= dirty_cap_next_w;
      producer_pend_r <= pend_i;
    end
  end

  assign pending_w     = producer_pend_r | any_open_w;
  assign nvm_backed_o  = backed_r;
  assign nvm_dirty_o   = dirty_img_w;
  assign nvm_stale_o   = stale_r;
  assign nvm_verdict_o = verdict_r;
  assign img_valid_o   = img_valid_r;
  assign nvm_pend_o    = pending_w;
  assign nvm_unres_o   = any_open_w;
  assign nvm_owed_o    = cap_open_r;

  // ---- the byte pump: device face to memory, one byte at a time ----
  typedef enum logic [3:0] {
    S_IDLE,     // wait for a command
    S_RDBLANK,  // READ without a valid image: 0xFF
    S_RDFETCH,  // READ: ask for the word of the byte, or use the last one
    S_RDWAIT,   // READ: wait for the beat
    S_RDHOLD,   // READ: offer the byte
    S_WTAKE,    // WRITE: wait for a byte
    S_WREQ,     // WRITE: offer it to the memory
    S_WDONE,    // WRITE: wait until it is written
    S_WDISCARD, // WRITE without an image: drop the bytes
    S_EREQ,     // ERASE: offer one byte 0xFF
    S_EDONE,    // ERASE: wait until it is written
    S_FIN,      // pulse done
    S_ERR       // pulse err
  } state_e;

  state_e      state_r;
  logic [31:0] byte_addr_r;
  logic [15:0] bytes_left_r;
  logic [7:0]  data_byte_r;
  logic        grant_r, done_r, err_r, op_is_write_r;
  logic [15:0] op_len_w;
  logic [31:0] span_end_w;
  logic        span_ok_w;
  //! the last word read, so that its eight bytes need one memory read
  logic        word_valid_r;
  logic [28:0] word_addr_r;
  logic [63:0] word_data_r;
  logic        word_cached_w;

  //! an ERASE of length 0 means the whole record
  assign op_len_w = (dev_op_i == OP_ERASE_C && dev_len_i == 16'd0)
                  ? 16'(rec_len_w) : dev_len_i;
  assign span_end_w = 32'(rec_base_w) + 32'(dev_offset_i) + 32'(op_len_w);
  //! the only check of the record id: the processor's port makes none
  assign span_ok_w  = rec_allocated_w
                    && ({16'd0, dev_offset_i} + {16'd0, op_len_w} <= 32'(rec_len_w))
                    && (span_end_w <= img_len_r);
  assign word_cached_w = word_valid_r && (word_addr_r == byte_addr_r[31:3]);

  //! A capture holds back a WRITE or an ERASE by giving no grant, from the cycle of the ARM on. A READ goes on.
  //! dev_req_i stays up meanwhile, so the request is not lost
  logic op_is_mutation_w, grant_w;
  assign op_is_mutation_w = (dev_op_i == OP_WRITE_C) || (dev_op_i == OP_ERASE_C);
  assign grant_w          = (state_r == S_IDLE) && dev_req_i
                          && !((cap_hold_r | arm_ok_w) && op_is_mutation_w);
  //! the grant of an operation that will write to the image
  assign grant_mutation_w = grant_w && op_is_mutation_w && img_configured_w && span_ok_w
                          && (op_len_w != 16'd0);
  assign rec_completed_w = done_r & op_is_write_r & op_mutates_r & op_whole_write_r;

  assign mutation_deferred_w = dev_req_i & op_is_mutation_w & (state_r == S_IDLE) & ~grant_w;

  always_ff @(posedge clk_i) begin
    if (!rst_n) mutation_deferred_r <= 1'b0;
    else        mutation_deferred_r <= mutation_deferred_w;
  end

  //! The bound on a WRITE whose bytes stop (T_WSTARVE_MS_P). It counts only while the pump waits for a byte, so a slow
  //! memory never ends a WRITE. The WRITE ends with an error and its record stays open.
  //! There is no bound while the memory has the byte, on purpose: its late answer could reach the next operation. So
  //! the module stays busy until the reset if the memory never answers
  localparam int unsigned STARVE_W_C = $clog2(T_WSTARVE_MS_P + 1);
  logic [STARVE_W_C-1:0] starve_left_ms_r;
  logic                  starving_w, starve_expired_w;
  assign starving_w       = ((state_r == S_WTAKE) || (state_r == S_WDISCARD)) && !dev_wvalid_i;
  assign starve_expired_w = starving_w && ms_tick_w && (starve_left_ms_r == '0);

  always_ff @(posedge clk_i) begin
    if (!rst_n || !starving_w)                    starve_left_ms_r <= STARVE_W_C'(T_WSTARVE_MS_P);
    else if (ms_tick_w && starve_left_ms_r != '0) starve_left_ms_r <= starve_left_ms_r - 1'b1;
  end

  always_ff @(posedge clk_i) begin
    if (!rst_n) begin
      state_r          <= S_IDLE;
      byte_addr_r      <= 32'd0;
      bytes_left_r     <= 16'd0;
      data_byte_r      <= 8'd0;
      grant_r          <= 1'b0;
      done_r           <= 1'b0;
      err_r            <= 1'b0;
      op_is_write_r    <= 1'b0;
      word_valid_r     <= 1'b0;
      word_addr_r      <= 29'd0;
      word_data_r      <= 64'd0;
      op_region_r      <= 8'd0;
      op_mutates_r     <= 1'b0;
      op_whole_write_r <= 1'b0;
      grant_mutation_r <= 1'b0;
    end else begin
      grant_r          <= 1'b0;
      done_r           <= 1'b0;
      err_r            <= 1'b0;
      grant_mutation_r <= grant_mutation_w;
      if (reg_we_w && (csr_addr_i[4:0] == R_IMG_BASE_C)) word_valid_r <= 1'b0;
      case (state_r)
        S_IDLE: begin
          if (grant_w) begin
            grant_r          <= 1'b1;
            op_region_r      <= dev_region_i;
            op_mutates_r     <= grant_mutation_w;
            op_whole_write_r <= (dev_op_i == OP_WRITE_C) && (dev_offset_i == 16'd0)
                             && (op_len_w == 16'(rec_len_w));
            byte_addr_r      <= img_base_r + 32'(rec_base_w) + 32'(dev_offset_i);
            bytes_left_r     <= op_len_w;
            op_is_write_r    <= (dev_op_i == OP_WRITE_C);
            if (!img_configured_w) begin
              //! no image: act as an empty flash
              if (dev_op_i == OP_READ_C && dev_len_i != 16'd0)       state_r <= S_RDBLANK;
              else if (dev_op_i == OP_WRITE_C && dev_len_i != 16'd0) state_r <= S_WDISCARD;
              else                                                   state_r <= S_FIN;
            end else if (!span_ok_w) begin
              state_r <= S_ERR;
            end else if (op_len_w == 16'd0) begin
              state_r <= S_FIN;
            end else begin
              case (dev_op_i)
                OP_READ_C:  state_r <= img_readable_w ? S_RDFETCH : S_RDBLANK;
                OP_WRITE_C: begin state_r <= S_WTAKE; word_valid_r <= 1'b0; end
                default:    begin state_r <= S_EREQ;  word_valid_r <= 1'b0; end
              endcase
            end
          end
        end
        S_RDBLANK: begin
          if (dev_rready_i) begin
            if (bytes_left_r <= 16'd1) state_r <= S_FIN;
            else                       bytes_left_r <= bytes_left_r - 16'd1;
          end
        end
        S_RDFETCH: begin
          if (word_cached_w) begin
            data_byte_r <= word_data_r[63 - 8 * byte_addr_r[2:0] -: 8];
            state_r     <= S_RDHOLD;
          end else if (mem_req_ready_i) begin
            state_r <= S_RDWAIT;
          end
        end
        S_RDWAIT: begin
          if (mem_rsp_valid_i) begin
            if (mem_rsp_err_i) begin
              word_valid_r <= 1'b0;
              state_r      <= S_ERR;
            end else if (mem_rsp_last_i) begin
              word_valid_r <= 1'b1;
              word_addr_r  <= byte_addr_r[31:3];
              word_data_r  <= mem_rsp_data_i;
              data_byte_r  <= mem_rsp_data_i[63 - 8 * byte_addr_r[2:0] -: 8];
              state_r      <= S_RDHOLD;
            end
          end
        end
        S_RDHOLD: begin
          if (dev_rready_i) begin
            byte_addr_r <= byte_addr_r + 32'd1;
            if (bytes_left_r <= 16'd1) state_r <= S_FIN;
            else begin
              bytes_left_r <= bytes_left_r - 16'd1;
              state_r      <= S_RDFETCH;
            end
          end
        end
        S_WTAKE: begin
          if (dev_wvalid_i) begin
            data_byte_r <= dev_wdata_i;
            state_r     <= S_WREQ;
          end else if (starve_expired_w) begin
            state_r <= S_ERR;
          end
        end
        S_WREQ: begin
          if (mem_wr_ready_i) begin
            //! the memory may report the end in the cycle in which it takes the write
            if (mem_wr_done_i) begin
              if (mem_wr_err_i) state_r <= S_ERR;
              else begin
                byte_addr_r <= byte_addr_r + 32'd1;
                if (bytes_left_r <= 16'd1) state_r <= S_FIN;
                else begin bytes_left_r <= bytes_left_r - 16'd1; state_r <= S_WTAKE; end
              end
            end else begin
              state_r <= S_WDONE;
            end
          end
        end
        S_WDONE: begin
          if (mem_wr_done_i) begin
            if (mem_wr_err_i) state_r <= S_ERR;
            else begin
              byte_addr_r <= byte_addr_r + 32'd1;
              if (bytes_left_r <= 16'd1) state_r <= S_FIN;
              else begin bytes_left_r <= bytes_left_r - 16'd1; state_r <= S_WTAKE; end
            end
          end
        end
        S_WDISCARD: begin
          if (dev_wvalid_i) begin
            if (bytes_left_r <= 16'd1) state_r <= S_FIN;
            else                       bytes_left_r <= bytes_left_r - 16'd1;
          end else if (starve_expired_w) begin
            state_r <= S_ERR;
          end
        end
        S_EREQ: begin
          if (mem_wr_ready_i) begin
            if (mem_wr_done_i) begin
              if (mem_wr_err_i) state_r <= S_ERR;
              else begin
                byte_addr_r <= byte_addr_r + 32'd1;
                if (bytes_left_r <= 16'd1) state_r <= S_FIN;
                else                       bytes_left_r <= bytes_left_r - 16'd1;
              end
            end else begin
              state_r <= S_EDONE;
            end
          end
        end
        S_EDONE: begin
          if (mem_wr_done_i) begin
            if (mem_wr_err_i) state_r <= S_ERR;
            else begin
              byte_addr_r <= byte_addr_r + 32'd1;
              if (bytes_left_r <= 16'd1) state_r <= S_FIN;
              else begin bytes_left_r <= bytes_left_r - 16'd1; state_r <= S_EREQ; end
            end
          end
        end
        S_FIN: begin
          done_r  <= 1'b1;
          state_r <= S_IDLE;
        end
        default: begin        // S_ERR
          err_r   <= 1'b1;
          state_r <= S_IDLE;
        end
      endcase
    end
  end

  //! memory side: the first byte of a word is in bits [63:56]
  assign mem_req_valid_o = (state_r == S_RDFETCH) && !word_cached_w;
  assign mem_req_addr_o  = {byte_addr_r[31:3], 3'b000};
  assign mem_req_beats_o = 9'd1;
  assign mem_rsp_ready_o = (state_r == S_RDWAIT);
  assign mem_wr_valid_o  = (state_r == S_WREQ) || (state_r == S_EREQ);
  assign mem_wr_addr_o   = {byte_addr_r[31:3], 3'b000};
  assign mem_wr_data_o   = (state_r == S_EREQ) ? {64{1'b1}} : {8{data_byte_r}};
  assign mem_wr_strb_o   = 8'd1 << byte_addr_r[2:0];

  //! device side
  assign dev_busy_w   = (state_r != S_IDLE);
  assign dev_gnt_o    = grant_r;
  assign dev_wready_o = (state_r == S_WTAKE) || (state_r == S_WDISCARD);
  assign dev_rvalid_o = (state_r == S_RDHOLD) || (state_r == S_RDBLANK);
  assign dev_rdata_o  = (state_r == S_RDBLANK) ? 8'hFF : data_byte_r;
  assign dev_busy_o   = dev_busy_w;
  assign dev_done_o   = done_r;
  assign dev_err_o    = err_r;

  // ---- open records ----
  //! 1 when the shape has a record with this id
  function automatic logic alloc_f(input int unsigned id);
    return (id == ID_CFG_C)      || (id == ID_SYS_UID_C)
        || (id >= ID_RATE_C      && id < ID_RATE_C      + N_AUDIO_UNIT_P)
        || (id >= ID_CLK_SRC_C   && id < ID_CLK_SRC_C   + N_CLK_DOM_P)
        || (id >= ID_CLK_REF_C   && id < ID_CLK_REF_C   + N_CLK_DOM_P)
        || (id >= ID_BIND_C      && id < ID_BIND_C      + N_STREAM_IN_P)
        || (id >= ID_FMT_IN_C    && id < ID_FMT_IN_C    + N_STREAM_IN_P)
        || (id >= ID_FMT_OUT_C   && id < ID_FMT_OUT_C   + N_STREAM_OUT_P)
        || (id >= ID_PTIME_OFS_C && id < ID_PTIME_OFS_C + N_STREAM_OUT_P)
        || (id >= ID_MAP_IN_C    && id < ID_MAP_IN_C    + N_SPORT_IN_P)
        || (id >= ID_MAP_OUT_C   && id < ID_MAP_OUT_C   + N_SPORT_OUT_P)
        || (id >= ID_NAME_C      && id < ID_NAME_C      + N_NAME_P);
  endfunction

  assign mutation_busy_w = (state_r != S_IDLE) & op_mutates_r;

  // ---- the load at boot (OWNERSHIP 5.3) ----
  //! The firmware claims that the image is what it loaded; the module accepts only what it could check itself
  assign reload_ok_w = reload_w & load_clean_r & boot_load_open_r;

  //! The image is in use: an operation was granted while no clean load is under way. From then on the records may hold
  //! new changes. A RELOAD would mark them all as saved, so none is accepted until the next reset. A READ counts too:
  //! the processor restores its state from this image, and a later load would put another one under it
  assign window_live_w = grant_w & img_configured_w & ~load_clean_r;

  always_ff @(posedge clk_i) begin
    if (!rst_n) begin
      load_clean_r     <= 1'b0;
      boot_load_open_r <= 1'b1;
      load_accepted_r  <= 1'b0;
      reload_refused_r <= 1'b0;
    end else begin
      //! an operation still under way would write into the new image, so the load is not clean then
      load_clean_r <= grant_mutation_w ? 1'b0
                    : rebase_w         ? ~mutation_busy_w
                                       : load_clean_r;
      if (reload_ok_w | window_live_w) boot_load_open_r <= 1'b0;
      if (reload_ok_w) load_accepted_r  <= 1'b1;
      if (reload_w)    reload_refused_r <= ~reload_ok_w;
    end
  end

  for (genvar gi = 0; gi < 256; gi++) begin : g_own
    if (alloc_f(gi)) begin : g_alloc
      logic this_rec_w, open_next_w;
      assign this_rec_w  = (op_region_r == 8'(gi));
      //! the order: a new image wins; then a grant, because its operation is still to come; then an accepted load; then
      //! a completed WRITE
      assign open_next_w = rebase_w
                         | (grant_mutation_r & this_rec_w)
                         | (~reload_ok_w & open_r[gi] & ~(rec_completed_w & this_rec_w));
      always_ff @(posedge clk_i) begin
        if (!rst_n) open_r[gi] <= 1'b1;   // what the memory holds is not known yet
        else        open_r[gi] <= open_next_w;
      end
    end else begin : g_none
      assign open_r[gi] = 1'b0;
    end
  end

endmodule

`default_nettype wire
