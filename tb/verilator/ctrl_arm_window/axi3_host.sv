// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//! The ARM's general purpose port as a bus master for simulation: AXI3, 32 bits, 12-bit IDs, up to eight reads and
//! eight writes asked for at once. The design takes their addresses at its own pace; the others wait at the port.
//!
//! A bench starts an access with `start_read` or `start_write` and waits for it with `finish_read` or `finish_write`;
//! `rd` and `wr` do both for one word. Each access is a record in a table. Every answer is held against the oldest
//! open record with its ID, and `faults` counts what does not fit: an answer to no open access, RLAST on a beat that
//! is not the last or missing on the last, and an answer other than OKAY.
//!
//! The waits are in clocks of `aclk`, from the clock in which the access is asked for to the one in which its last
//! answer is taken. The time that an address waits behind others at the port counts too.

`default_nettype none

module axi3_host (
  input  wire         aclk,
  output logic        arvalid, awvalid, wvalid, wlast,
  output logic [31:0] araddr, awaddr, wdata,
  output logic [11:0] arid, awid, wid,
  output logic [3:0]  arlen, awlen, wstrb,
  output logic [1:0]  arburst, awburst, arsize, awsize,
  output logic        rready, bready,
  input  wire         arready, awready, wready, rvalid, rlast, bvalid,
  input  wire  [31:0] rdata,
  input  wire  [11:0] rid, bid,
  input  wire  [1:0]  rresp, bresp
);
  `include "bus.svh"
  localparam int ROOM_C = 32;    //! records in each table; they are used in turn
  localparam int OPEN_C = 8;     //! the port's limit of open accesses, each way
  localparam int GIVE_UP_C = 4000;   //! clocks that `rd` and `wr` wait for an answer, far beyond every bound

  typedef struct {
    logic [31:0] addr;
    logic [11:0] id;
    logic [3:0]  len;            //! beats less one
    logic [1:0]  burst;
    logic [1:0]  size;           //! 0, 1, 2: a beat has 1, 2 or 4 bytes
    logic [3:0]  strb;           //! byte enables; of these a beat has the ones at its own place
    logic [31:0] data [16];
    int          beats;          //! answered so far
    bit          sent, done;
    int          from_cyc, wait_cyc;
  } access_t;

  access_t rd_t [ROOM_C];
  access_t wr_t [ROOM_C];
  int rd_new = 0, rd_sent = 0, rd_ended = 0;
  int wr_new = 0, wr_sent = 0, wr_ended = 0, w_at = 0, w_beat = 0;
  int cyc = 0;
  int faults = 0;                //! answers that break the protocol
  int longest = 0;               //! the longest wait of a single access since `forget`
  bit lazy = 1'b0;               //! 1: take answers in every third clock only
  bit drop = 1'b0;               //! 1: forget every open access

  wire rd_go_w = rd_sent != rd_new && rd_sent - rd_ended < OPEN_C;
  wire wr_go_w = wr_sent != wr_new && wr_sent - wr_ended < OPEN_C;
  logic [31:0] w_lanes;          // the bits that carry the beat of `wdata`
  always_comb begin
    arvalid = rd_go_w;
    araddr  = rd_t[rd_sent % ROOM_C].addr;
    arid    = rd_t[rd_sent % ROOM_C].id;
    arlen   = rd_t[rd_sent % ROOM_C].len;
    arburst = rd_t[rd_sent % ROOM_C].burst;
    arsize  = rd_t[rd_sent % ROOM_C].size;
    awvalid = wr_go_w;
    awaddr  = wr_t[wr_sent % ROOM_C].addr;
    awid    = wr_t[wr_sent % ROOM_C].id;
    awlen   = wr_t[wr_sent % ROOM_C].len;
    awburst = wr_t[wr_sent % ROOM_C].burst;
    awsize  = wr_t[wr_sent % ROOM_C].size;
    // AXI3 lets the data come before its address; this master sends it from the clock of the address on
    wvalid  = w_at != wr_new && (w_at < wr_sent || wr_go_w);
    wdata   = wr_t[w_at % ROOM_C].data[w_beat];
    wid     = wr_t[w_at % ROOM_C].id;
    w_lanes = lanes(beat_addr(wr_t[w_at % ROOM_C].addr, int'(wr_t[w_at % ROOM_C].len) + 1, wr_t[w_at % ROOM_C].burst,
                              w_beat, wr_t[w_at % ROOM_C].size), wr_t[w_at % ROOM_C].size);
    wstrb   = wr_t[w_at % ROOM_C].strb & {w_lanes[24], w_lanes[16], w_lanes[8], w_lanes[0]};
    wlast   = w_beat == int'(wr_t[w_at % ROOM_C].len);
    rready  = !lazy || cyc % 3 == 0;
    bready  = !lazy || cyc % 3 == 1;
  end

  //! The oldest open record of table `t` with this ID, or -1.
  function automatic int owner(input access_t t [ROOM_C], input int first, input int last, input logic [11:0] id);
    for (int n = first; n < last; n++)
      if (t[n % ROOM_C].sent && !t[n % ROOM_C].done && t[n % ROOM_C].id == id) return n % ROOM_C;
    return -1;
  endfunction

  always @(posedge aclk) begin : bus
    automatic int at;
    cyc <= cyc + 1;
    if (arvalid && arready) begin rd_t[rd_sent % ROOM_C].sent = 1'b1; rd_sent <= rd_sent + 1; end
    if (awvalid && awready) begin wr_t[wr_sent % ROOM_C].sent = 1'b1; wr_sent <= wr_sent + 1; end
    if (wvalid && wready) begin
      w_beat <= wlast ? 0 : w_beat + 1;
      if (wlast) w_at <= w_at + 1;
    end
    if (rvalid && rready) begin
      at = owner(rd_t, rd_ended, rd_new, rid);
      if (at < 0) faults = faults + 1;
      else begin
        rd_t[at].data[rd_t[at].beats] = rdata;
        if (rlast != (rd_t[at].beats == int'(rd_t[at].len)) || rresp != 2'b00) faults = faults + 1;
        if (rd_t[at].beats == int'(rd_t[at].len)) begin
          rd_t[at].wait_cyc = cyc - rd_t[at].from_cyc;
          rd_t[at].done = 1'b1;
        end
        rd_t[at].beats = rd_t[at].beats + 1;
      end
    end
    if (bvalid && bready) begin
      at = owner(wr_t, wr_ended, wr_new, bid);
      // an answer before the last word has gone out answers nothing
      if (at < 0 || bresp != 2'b00 || (at == w_at % ROOM_C && w_at != wr_new && !(wvalid && wready && wlast)))
        faults = faults + 1;
      if (at >= 0) begin
        wr_t[at].wait_cyc = cyc - wr_t[at].from_cyc;
        wr_t[at].done = 1'b1;
      end
    end
    // a record leaves the table's open part in order
    while (rd_ended < rd_new && rd_t[rd_ended % ROOM_C].done) rd_ended = rd_ended + 1;
    while (wr_ended < wr_new && wr_t[wr_ended % ROOM_C].done) wr_ended = wr_ended + 1;
    if (drop) begin
      rd_sent <= rd_new; rd_ended = rd_new;
      wr_sent <= wr_new; wr_ended = wr_new; w_at <= wr_new; w_beat <= 0;
      drop = 1'b0;
    end
  end

  //! Ask for a read of `beats` words, at rising addresses unless `burst` says otherwise; `slot` names it. With `size` 0
  //! or 1 a beat is a byte or a half word.
  task automatic start_read(input logic [31:0] addr, input int beats, input logic [11:0] id, output int slot,
                            input logic [1:0] burst = 2'b01, input logic [1:0] size = 2'd2);
    slot = rd_new % ROOM_C;
    rd_t[slot].addr = addr; rd_t[slot].id = id; rd_t[slot].len = 4'(beats - 1); rd_t[slot].burst = burst;
    rd_t[slot].size = size;
    rd_t[slot].beats = 0; rd_t[slot].sent = 1'b0; rd_t[slot].done = 1'b0; rd_t[slot].from_cyc = cyc;
    rd_new = rd_new + 1;
  endtask

  //! Ask for a write of the first `beats` words of `data`. With `size` 0 or 1 each beat writes the byte or half word of
  //! its own place, so `strb` 4'hF writes all of them.
  task automatic start_write(input logic [31:0] addr, input logic [31:0] data [16], input int beats,
                             input logic [3:0] strb, input logic [11:0] id, output int slot,
                             input logic [1:0] burst = 2'b01, input logic [1:0] size = 2'd2);
    slot = wr_new % ROOM_C;
    wr_t[slot].addr = addr; wr_t[slot].id = id; wr_t[slot].len = 4'(beats - 1); wr_t[slot].strb = strb;
    wr_t[slot].data = data; wr_t[slot].burst = burst; wr_t[slot].size = size;
    wr_t[slot].sent = 1'b0; wr_t[slot].done = 1'b0; wr_t[slot].from_cyc = cyc;
    wr_new = wr_new + 1;
  endtask

  //! Wait for a read, at most `limit` clocks; `ok` is 0 when it was not answered by then.
  task automatic finish_read(input int slot, input int limit, output bit ok);
    for (int n = 0; n < limit && !rd_t[slot].done; n++) @(posedge aclk) #1;
    ok = rd_t[slot].done;
  endtask

  task automatic finish_write(input int slot, input int limit, output bit ok);
    for (int n = 0; n < limit && !wr_t[slot].done; n++) @(posedge aclk) #1;
    ok = wr_t[slot].done;
  endtask

  //! One word read, with ID 0 and nothing else open. No answer in GIVE_UP_C clocks is a fault and reads DEAD_DEAD.
  task automatic rd(input logic [31:0] addr, output logic [31:0] data);
    int slot; bit ok;
    @(posedge aclk) #1;
    start_read(addr, 1, 12'h000, slot);
    finish_read(slot, GIVE_UP_C, ok);
    data = ok ? rd_t[slot].data[0] : 32'hDEAD_DEAD;
    if (!ok) begin faults = faults + 1; longest = GIVE_UP_C; drop = 1'b1; end
    else if (rd_t[slot].wait_cyc > longest) longest = rd_t[slot].wait_cyc;
  endtask

  //! One word written, in the same way.
  task automatic wr(input logic [31:0] addr, input logic [31:0] data, input logic [3:0] strb = 4'hF,
                    input logic [1:0] size = 2'd2);
    int slot; bit ok; logic [31:0] words [16];
    words[0] = data;
    @(posedge aclk) #1;
    start_write(addr, words, 1, strb, 12'h000, slot, 2'b01, size);
    finish_write(slot, GIVE_UP_C, ok);
    if (!ok) begin faults = faults + 1; longest = GIVE_UP_C; drop = 1'b1; end
    else if (wr_t[slot].wait_cyc > longest) longest = wr_t[slot].wait_cyc;
  endtask

  //! How many accesses have been asked for and not yet answered.
  function automatic int unanswered();
    return rd_new - rd_ended + wr_new - wr_ended;
  endfunction

  //! Start a new measurement of the longest wait.
  task automatic forget();
    longest = 0;
  endtask
endmodule

`default_nettype wire
