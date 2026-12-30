// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//! The window alone on the ARM's bus: the converter and KL_chi_top, at the clock run.py asks for. The testbench
//! answers for the registers, so it sees every beat that leaves the window. README.md has the checks, W1 to W6.

`default_nettype none
`define HOST host

module bench;
  `include "contract.svh"
  `include "checks.svh"

  logic sys_clk = 1'b0, sys_rst = 1'b1;
  always #(500.0 / MHZ_C) sys_clk = ~sys_clk;

  wire        arvalid, arready, awvalid, awready, wvalid, wready, wlast, rvalid, rready, rlast, bvalid, bready, irq;
  wire [31:0] araddr, awaddr, wdata, rdata;
  wire [11:0] arid, awid, wid, rid, bid;
  wire [3:0]  arlen, awlen, wstrb;
  wire [1:0]  arburst, awburst, arsize, awsize;
  wire [1:0]  rresp, bresp;
  axi3_host host (.aclk(sys_clk), .*);

  // ---- the registers' far side: 64 KiB of words, and a list of the beats that reached it ----
  logic [31:0] words [16384];
  typedef struct packed {logic [31:0] addr; logic [31:0] data; logic [3:0] strb;} write_t;
  logic [31:0] seen_r [$];
  write_t      seen_w [$];
  wire         m_arvalid, m_awvalid, m_wvalid, m_rready, m_bready;
  wire  [31:0] m_araddr, m_awaddr, m_wdata;
  wire  [3:0]  m_wstrb;
  logic        m_rvalid = 1'b0, m_bvalid = 1'b0;
  logic [31:0] m_rdata;
  wire         take_r = m_arvalid && !m_rvalid, take_w = m_awvalid && m_wvalid && !m_bvalid;
  initial foreach (words[n]) words[n] = 32'hC500_0000 | 4 * n;
  always @(posedge sys_clk) begin
    if (m_rready) m_rvalid <= 1'b0;
    if (m_bready) m_bvalid <= 1'b0;
    if (take_r) begin m_rvalid <= 1'b1; m_rdata <= words[m_araddr[15:2]]; seen_r.push_back(m_araddr); end
    if (take_w) begin
      m_bvalid <= 1'b1;
      seen_w.push_back('{m_awaddr, m_wdata, m_wstrb});
      for (int b = 0; b < 4; b++) if (m_wstrb[b]) words[m_awaddr[15:2]][8 * b +: 8] <= m_wdata[8 * b +: 8];
    end
  end

  dut dut (
    .sys_clk, .sys_rst, .irq,
    .s_arvalid(arvalid), .s_arready(arready), .s_araddr(araddr), .s_arid(arid), .s_arlen(arlen),
    .s_arburst(arburst), .s_arsize({1'b0, arsize}), .s_arcache('0), .s_arlock('0), .s_arprot('0), .s_arqos('0),
    .s_awvalid(awvalid), .s_awready(awready), .s_awaddr(awaddr), .s_awid(awid), .s_awlen(awlen),
    .s_awburst(awburst), .s_awsize({1'b0, awsize}), .s_awcache('0), .s_awlock('0), .s_awprot('0), .s_awqos('0),
    .s_wvalid(wvalid), .s_wready(wready), .s_wdata(wdata), .s_wstrb(wstrb), .s_wid(wid), .s_wlast(wlast),
    .s_rvalid(rvalid), .s_rready(rready), .s_rdata(rdata), .s_rid(rid), .s_rlast(rlast), .s_rresp(rresp),
    .s_bvalid(bvalid), .s_bready(bready), .s_bid(bid), .s_bresp(bresp),
    .m_arvalid, .m_arready(take_r), .m_araddr, .m_arprot(), .m_rvalid, .m_rready, .m_rdata, .m_rresp(2'b00),
    .m_awvalid, .m_awready(take_w), .m_awaddr, .m_awprot(), .m_wvalid, .m_wready(take_w), .m_wdata, .m_wstrb,
    .m_bvalid, .m_bready, .m_bresp(2'b00));

  //! W2: eight reads and eight writes asked for at once, no ID twice, in the registers in the order of asking. The
  //! wait of the last one answered counts for the check.
  int group_longest = 0;
  task automatic eight_open(input int from);
    int rs [8], ws [8]; bit ok; logic [31:0] data [16];
    seen_r.delete(); seen_w.delete();
    @(posedge sys_clk) #1;
    for (int n = 0; n < 8; n++) begin
      data[0] = 32'hA000_0000 | from | n;
      host.start_read(CSR_C + from + 4 * n, 1, 12'hF1E - 12'(273 * n), rs[n]);
      host.start_write(CSR_C + from + 'h100 + 4 * n, data, 1, 4'hF, 12'h8E1 + 12'(273 * n), ws[n]);
    end
    for (int n = 0; n < 8; n++) begin
      host.finish_read(rs[n], EIGHT_C * 2, ok);
      need(ok && host.rd_t[rs[n]].data[0] === (32'hC500_0000 | from + 4 * n), $sformatf("read %0d of eight", n));
      if (host.rd_t[rs[n]].wait_cyc > group_longest) group_longest = host.rd_t[rs[n]].wait_cyc;
      host.finish_write(ws[n], EIGHT_C * 2, ok);
      need(ok && words[(from + 'h100) / 4 + n] === (32'hA000_0000 | from | n), $sformatf("write %0d of eight", n));
      if (host.wr_t[ws[n]].wait_cyc > group_longest) group_longest = host.wr_t[ws[n]].wait_cyc;
    end
    need(seen_r.size() == 8 && seen_w.size() == 8, "each access reaches the registers once");
    for (int n = 0; n < 8; n++)
      need(seen_r[n][15:0] == 16'(from + 4 * n) && seen_w[n].addr[15:0] == 16'(from + 'h100 + 4 * n), "in order");
  endtask

  //! W3: one burst each way of `beats` words from word `first` of 16 on, which no other burst uses. Each has an ID
  //! of its own, and none has 0.
  int bursts = 0;
  task automatic burst(input int beats, input logic [1:0] kind, input int first);
    int slot, at; bit ok; logic [31:0] data [16];
    automatic int from = 'h1000 + 'h40 * bursts + 4 * first;
    automatic string what = $sformatf("%0d words of kind %0d from word %0d on", beats, kind, first);
    seen_r.delete(); seen_w.delete();
    foreach (data[n]) data[n] = 32'hB000_0000 | bursts << 8 | n;
    @(posedge sys_clk) #1;
    host.start_write(CSR_C + from, data, beats, 4'hF, 12'(12'h5A3 + 37 * bursts), slot, kind);
    host.finish_write(slot, beats * SINGLE_C, ok);
    need(ok, {"a write is answered, ", what});
    if (!ok) begin host.drop = 1'b1; @(posedge sys_clk) #1; end
    host.start_read(CSR_C + from, beats, 12'(12'hA5C - 37 * bursts), slot, kind);
    host.finish_read(slot, beats * SINGLE_C, ok);
    need(ok, {"a read is answered, ", what});
    if (!ok) host.drop = 1'b1;
    need(seen_r.size() == beats && seen_w.size() == beats, {"one beat a word, ", what});
    for (int n = 0; n < beats; n++) begin
      at = beat_addr(from, beats, kind, n);
      need(seen_w[n].addr[15:0] == 16'(at) && seen_r[n][15:0] == 16'(at),
           $sformatf("the address of beat %0d, %s", n, what));
      need(seen_w[n].data === data[n] && seen_w[n].strb === 4'hF,
           $sformatf("beat %0d as it is written, %h with the bytes %b, %s", n, seen_w[n].data, seen_w[n].strb, what));
      // a fixed burst leaves its last word at the one address
      need(host.rd_t[slot].data[n] === data[kind == FIXED_C ? beats - 1 : n], $sformatf("beat %0d reads, %s", n, what));
    end
    bursts = bursts + 1;
    host.lazy = !host.lazy;
  endtask

  //! W3 for beats of a byte or a half word: a read from byte `first` on. Every byte in reach reads the low half of its
  //! own address, and each beat carries those of its place.
  localparam int NARROW_C = 'h8000;
  task automatic narrow(input logic [1:0] size, input int beats, input logic [1:0] kind, input int first);
    int slot; bit ok; logic [31:0] at, want, on;
    automatic string what = $sformatf("%0d beats of %0d bytes of kind %0d from byte %0d on", beats, 1 << size, kind,
                                      first);
    seen_r.delete();
    @(posedge sys_clk) #1;
    host.start_read(CSR_C + NARROW_C + first, beats, 12'h3C7, slot, kind, size);
    host.finish_read(slot, beats * SINGLE_C, ok);
    need(ok, {"a read is answered, ", what});
    if (!ok) host.drop = 1'b1;
    need(seen_r.size() == beats, {"one access a beat, ", what});
    for (int n = 0; n < beats; n++) begin
      at = beat_addr(NARROW_C + first, beats, kind, n, size);
      on = lanes(at, size);
      want = words[at[15:2]];
      need(seen_r[n][15:2] == at[15:2], $sformatf("the word of beat %0d, %s", n, what));
      need((host.rd_t[slot].data[n] & on) === (want & on), $sformatf("beat %0d reads, %s", n, what));
    end
    host.lazy = !host.lazy;
  endtask

  //! W4: every way to write less than a word, to the same register: by the byte enables of a whole word, as a store
  //! of a byte or a half word, and twice in a burst.
  task automatic partial(input int addr, input int errors, input string what);
    int slot; bit ok; logic [31:0] kept, count, data [16];
    host.rd(addr, kept);
    host.rd(errors, count);
    for (int strobes = 1; strobes < 15; strobes++) host.wr(addr, ~kept, 4'(strobes));
    for (int at = 0; at < 4; at++) host.wr(addr + at, ~kept, 4'b0001 << at, 2'd0);
    for (int at = 0; at < 4; at += 2) host.wr(addr + at, ~kept, 4'b0011 << at, 2'd1);
    foreach (data[n]) data[n] = ~kept;
    @(posedge sys_clk) #1;
    host.start_write(addr, data, 2, 4'b0011, 12'h4E1, slot, FIXED_C);
    host.finish_write(slot, 2 * SINGLE_C, ok);
    need(ok, {what, ": a burst of partial writes is answered"});
    reads(addr, kept, {what, " after partial writes"});
    reads(errors, count + 14 + 4 + 2 + 2, {what, ": the count of refused writes"});
  endtask

  task automatic line(input bit level, input string what);
    repeat (4) @(posedge sys_clk);
    need(irq === level, $sformatf("the line is %b %s", irq, what));
  endtask

  //! A partial write to the mailbox sets the mailbox's own interrupt cause, ERR.
  task automatic cause();
    host.wr(MBX_C + MBX_REG_OWN_EID_LO, 32'h0, 4'h1);
  endtask

  //! Read NOW_MS until it goes on, and give its new value.
  task automatic next_ms(output logic [31:0] count);
    logic [31:0] before_it;
    host.rd(MBX_C + MBX_REG_NOW_MS, before_it);
    count = before_it;
    for (int n = 0; n < 40_000 && count == before_it; n++) host.rd(MBX_C + MBX_REG_NOW_MS, count);
    need(count == before_it + 1, $sformatf("NOW_MS goes on by one, from %0d to %0d", before_it, count));
  endtask

  // the clock in which NOW_MS took each new value
  int went_on [$];
  logic [31:0] ms_seen = '0;
  always @(posedge sys_clk) if (dut.KL_chi_top.u_mbx.now_ms_r !== ms_seen) begin
    ms_seen = dut.KL_chi_top.u_mbx.now_ms_r;
    went_on.push_back(host.cyc);
  end

  logic [31:0] was, is, age;
  localparam int SPAN_MS_C = 8;
  localparam logic [31:0] ERR_C = 32'h1 << MBX_IRQ_STATUS_ERR_LSB;
  localparam logic [31:0] MBX_LINE_C = 32'h1 << CHI_IRQ_STATUS_MBX_LSB;

  initial begin
    repeat (20) @(posedge sys_clk);
    #1 sys_rst = 1'b0;

    check("W1");
    identity(0);
    reads(MBX_C + MBX_REG_ID, MBX_MAGIC << MBX_ID_MAGIC_LSB, "the mailbox's ID", 32'hFFFF_0000);
    bounded(SINGLE_C, "single accesses");

    check("W2");
    eight_open('h200);
    host.lazy = 1'b1;
    eight_open('h400);
    host.lazy = 1'b0;
    $display("  W2: longest wait, eight each way asked for at once: %0d clocks of %0d", group_longest, EIGHT_C);
    need(group_longest <= EIGHT_C, "the last of them is answered in time");

    check("W3");
    for (int beats = 1; beats <= 16; beats++) begin
      burst(beats, RISING_C, 0);
      burst(beats, FIXED_C, 16 - beats);
    end
    for (int beats = 2; beats <= 16; beats *= 2)
      for (int first = 0; first < beats; first++) burst(beats, WRAPPING_C, first);
    for (int n = 0; n < 32; n++) for (int b = 0; b < 4; b++) words[NARROW_C / 4 + n][8 * b +: 8] = 8'(4 * n + b);
    for (int size = 0; size < 2; size++) begin
      for (int first = 0; first < 4; first++) begin
        narrow(2'(size), 1, RISING_C, first);
        foreach (LENGTHS_C[n]) narrow(2'(size), LENGTHS_C[n], RISING_C, first);
        narrow(2'(size), 3, FIXED_C, first);
      end
      for (int beats = 2; beats <= 16; beats *= 2)
        for (int first = 0; first < beats; first++) narrow(2'(size), beats, WRAPPING_C, first << size);
    end
    host.lazy = 1'b0;

    check("W4");
    partial(CSR_C + 'h3000, CHI_C + CHI_REG_BUS_ERR, "a register of the datapath");
    partial(CHI_C + CHI_REG_IRQ_ENABLE, CHI_C + CHI_REG_BUS_ERR, "a register of the CHI block");
    partial(MBX_C + MBX_REG_OWN_EID_LO, MBX_C + MBX_REG_BUS_ERR, "a register of the mailbox");
    foreach (CHI_HOLES_C[n]) begin
      reads(BASE_C + CHI_HOLES_C[n], 0, "an address without a block");
      host.wr(BASE_C + CHI_HOLES_C[n], 32'h5A5A_5A5A);
      reads(BASE_C + CHI_HOLES_C[n], 0, "an address without a block, after a write");
    end

    check("W5");
    host.wr(MBX_C + MBX_REG_IRQ_STATUS, '1);
    line(1'b0, "with nothing to serve");
    cause();
    line(1'b0, "with every source off");
    host.wr(MBX_C + MBX_REG_IRQ_ENABLE, ERR_C);
    reads(CHI_C + CHI_REG_IRQ_STATUS, MBX_LINE_C, "CHI_IRQ_STATUS");
    line(1'b0, "with the source off in the CHI block");
    host.wr(CHI_C + CHI_REG_IRQ_ENABLE, MBX_LINE_C);
    line(1'b1, "with cause and enable");
    host.wr(MBX_C + MBX_REG_IRQ_STATUS, ERR_C);
    line(1'b0, "once it is served");
    reads(CHI_C + CHI_REG_IRQ_STATUS, 0, "CHI_IRQ_STATUS once it is served");
    cause();
    line(1'b1, "at the second cause");
    host.wr(CHI_C + CHI_REG_IRQ_ENABLE, 0);
    line(1'b0, "with the enable taken away");
    host.wr(MBX_C + MBX_REG_IRQ_STATUS, ERR_C);

    check("W6");
    reads(CHI_C + CHI_REG_HOST_AGE, 32'hFFFF, "CHI_HOST_AGE before the first sign of life");
    next_ms(was);
    went_on.delete();                                // from the next change on
    host.wr(CHI_C + CHI_REG_HOST_ALIVE, 32'd1);      // right behind a change, so that both count the same ones
    reads(CHI_C + CHI_REG_HOST_AGE, 0, "CHI_HOST_AGE after the first sign of life");
    #((SPAN_MS_C - 0.5) * 1_000_000);
    next_ms(is);
    host.rd(CHI_C + CHI_REG_HOST_AGE, age);
    $display("  W6: NOW_MS went on by %0d, the last %0d in %0d clocks, and CHI_HOST_AGE reads %0d",
             is - was, went_on.size() - 1, went_on[$] - went_on[0], age);
    need(is - was == SPAN_MS_C && went_on.size() == SPAN_MS_C, "NOW_MS counts each millisecond once");
    for (int n = 1; n < went_on.size(); n++)
      need(went_on[n] - went_on[n - 1] == MHZ_C * 1000, $sformatf("a millisecond has %0d clocks",
                                                                 went_on[n] - went_on[n - 1]));
    need(age == SPAN_MS_C, "CHI_HOST_AGE counts the same milliseconds");

    verdicts();
  end
endmodule

`default_nettype wire
