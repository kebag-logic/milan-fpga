// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//! The whole fabric of the ARM's image, as it is exported for Vivado, between a model of the chip's processing system
//! and one of the PHY. README.md has the checks, I1 to I6. They run in the order I2, I1, I3, I4, I6, I5: I2 needs the
//! first access of all, and I5 stops the clock that a wrong design takes everything from.

`default_nettype none
`define HOST dut.PS7.host

module bench;
  `include "contract.svh"
  `include "checks.svh"

  wire       clk125, rxc, rx_ctl, mdc;
  wire [3:0] rxd;
  tri1       mdio;                                 // the board's pull-up
  phy phy (.mdc, .mdio, .clk125, .rxc, .rx_ctl, .rxd);
  dut dut (.clk1251(clk125), .eth1_rx_ctl(rx_ctl), .eth1_rx_data(rxd), .eth1_tx_ctl(), .eth1_tx_data(),
           .eth_clocks1_rx(rxc), .eth_clocks1_tx(), .eth_mdio1_mdc(mdc), .eth_mdio1_mdio(mdio));

  wire irq     = dut.PS7.IRQF2P[0];
  wire running    = dut.starter_running;           // the PHY's clock starter has done its work
  wire held_w     = dut.eth_tx_rst;                // the port to the PHY is in reset
  wire mac_held_w = dut.mac_held;                  // the MAC's side to the datapath is in reset, by the link guard

  // the PHY's two clocks as they reach the design: a stop counts only if no edge comes
  int rxc_edges = 0, clk125_edges = 0, rxc_seen = 0, clk125_seen = 0;
  always @(posedge rxc) rxc_edges = rxc_edges + 1;
  always @(posedge clk125) clk125_edges = clk125_edges + 1;

  //! Stop the receive clock; it ends with the octet that is on its way.
  task automatic stop_rxc();
    phy.rxc_stopped = 1'b1;
    #10 rxc_seen = rxc_edges;
  endtask

  task automatic start_rxc();
    need(rxc_edges == rxc_seen, $sformatf("the receive clock stood still, but for %0d edges", rxc_edges - rxc_seen));
    phy.rxc_stopped = 1'b0;
  endtask

  // registers of the datapath (docs/reference/REGISTER_MAP.md)
  localparam int SCRATCH_C = CSR_C + 'h00C, IRQ_STATUS_C = CSR_C + 'h010, IRQ_MASK_C = CSR_C + 'h014;
  localparam int MAC_LO_C = CSR_C + 'h108, MAC_HI_C = CSR_C + 'h10C, RST_EPOCH_C = CSR_C + 'h720;
  localparam int STRM_SEL_C = CSR_C + 'h800, STRM_SNAP_C = CSR_C + 'h804, STRM_CTRL_C = CSR_C + 'h810;
  localparam int STRM_SID_LO_C = CSR_C + 'h814, STRM_SID_HI_C = CSR_C + 'h818;
  localparam int STRM_FMT_LO_C = CSR_C + 'h824, STRM_FMT_HI_C = CSR_C + 'h828, STRM_PDUS_C = CSR_C + 'h858;
  localparam logic [31:0] LINK_CHANGE_C = 32'h2;   // bit 1 of IRQ_STATUS

  // the stream: eight channels of INT32 at 48 kHz, six samples a frame
  localparam logic [63:0] STREAM_C = 64'h0200_0000_0002_0000;
  localparam logic [63:0] FORMAT_C = 64'h0205_0220_0200_6000;
  localparam int FRAME_C = 14 + 24 + 8 * 6 * 4;
  logic [7:0] frame [];
  logic [7:0] sequence_num = 8'd0;

  //! One frame of the stream; returns when its first octet goes out.
  task automatic send_frame();
    frame = new [FRAME_C];
    foreach (frame[n]) frame[n] = 8'(n);
    {frame[0], frame[1], frame[2], frame[3], frame[4], frame[5]}   = 48'h91E0_F000_2A02;
    {frame[6], frame[7], frame[8], frame[9], frame[10], frame[11]} = 48'h0200_0000_0002;
    {frame[12], frame[13], frame[14], frame[15]} = 32'h22F0_0281;            // AVTP, AAF, stream and time valid
    frame[16] = sequence_num; frame[17] = 8'h00;
    for (int n = 0; n < 8; n++) frame[18 + n] = STREAM_C[63 - 8 * n -: 8];
    {frame[26], frame[27], frame[28], frame[29]} = 32'h0;
    {frame[30], frame[31], frame[32], frame[33]} = 32'h0250_0820;            // INT32, 48 kHz, 8 channels, 32 bits
    {frame[34], frame[35], frame[36], frame[37]} = {16'(FRAME_C - 38), 16'h0};
    sequence_num = sequence_num + 8'd1;
    phy.send(frame, FRAME_C);
  endtask

  task automatic bind_stream();
    `HOST.wr(MAC_LO_C, 32'h0000_0002);
    `HOST.wr(MAC_HI_C, 32'h0000_0100);
    `HOST.wr(STRM_SEL_C, 0);
    `HOST.wr(STRM_SID_LO_C, STREAM_C[31:0]);
    `HOST.wr(STRM_SID_HI_C, STREAM_C[63:32]);
    `HOST.wr(STRM_FMT_LO_C, FORMAT_C[31:0]);
    `HOST.wr(STRM_FMT_HI_C, FORMAT_C[63:32]);
    `HOST.wr(STRM_CTRL_C, 1);
  endtask

  //! The stream's count of accepted frames, latched and read.
  task automatic frames_counted(output logic [15:0] count);
    logic [31:0] got;
    `HOST.wr(STRM_SNAP_C, 1);
    do `HOST.rd(STRM_SNAP_C, got); while (got[0]);
    `HOST.rd(STRM_PDUS_C, got);
    count = got[15:0];
  endtask

  //! Six frames must raise the count by six.
  task automatic frames_count(input string what);
    logic [15:0] was, is;
    frames_counted(was);
    repeat (6) send_frame();
    #20us;
    frames_counted(is);
    need(is - was == 16'd6, $sformatf("%s, %0d of 6 frames are counted", what, is - was));
  endtask

  //! Write and read every block of the window.
  int pass = 0;
  task automatic every_block();
    pass = pass + 1;
    reads(CSR_C + CHI_CSR_ID_OFFSET, CHI_CSR_ID_VALUE, "the datapath's ID");
    `HOST.wr(SCRATCH_C, 32'h5C00_0000 | pass);
    reads(SCRATCH_C, 32'h5C00_0000 | pass, "SCRATCH");
    `HOST.wr(STRM_SEL_C, 0);
    `HOST.wr(STRM_FMT_LO_C, FORMAT_C[31:0]);
    reads(STRM_FMT_LO_C, FORMAT_C[31:0], "a stream's format");
    `HOST.wr(MBX_C + MBX_REG_OWN_EID_LO, 32'h3B00_0000 | pass);
    reads(MBX_C + MBX_REG_OWN_EID_LO, 32'h3B00_0000 | pass, "a register of the mailbox");
    `HOST.wr(CHI_C + CHI_REG_HOST_ALIVE, 32'hA100_0000 | pass);
    reads(CHI_C + CHI_REG_HOST_ALIVE, 32'hA100_0000 | pass, "CHI_HOST_ALIVE");
    reads(MOVER_C, 0, "the absent MOVER block");
  endtask

  //! Four reads and four writes of the stream memories, open together; the longest wait counts for the check.
  task automatic eight_of_the_stream(input string what);
    int rs [4], ws [4]; bit ok; logic [31:0] data [16];
    automatic int longest = 0;
    @(posedge `HOST.aclk) #1;
    for (int n = 0; n < 4; n++) begin
      data[0] = n[0] ? FORMAT_C[63:32] : FORMAT_C[31:0];
      `HOST.start_read(n[0] ? STRM_FMT_HI_C : STRM_FMT_LO_C, 1, 12'h810 + 12'(n), rs[n]);
      `HOST.start_write(n[0] ? STRM_FMT_HI_C : STRM_FMT_LO_C, data, 1, 4'hF, 12'h7E0 + 12'(n), ws[n]);
    end
    for (int n = 0; n < 4; n++) begin
      `HOST.finish_read(rs[n], 2 * EIGHT_C, ok);
      need(ok && `HOST.rd_t[rs[n]].data[0] === (n[0] ? FORMAT_C[63:32] : FORMAT_C[31:0]),
           $sformatf("read %0d of the stream, %s", n, what));
      if (!ok) longest = 2 * EIGHT_C;
      else if (`HOST.rd_t[rs[n]].wait_cyc > longest) longest = `HOST.rd_t[rs[n]].wait_cyc;
      `HOST.finish_write(ws[n], 2 * EIGHT_C, ok);
      need(ok, $sformatf("write %0d of the stream, %s", n, what));
      if (!ok) longest = 2 * EIGHT_C;
      else if (`HOST.wr_t[ws[n]].wait_cyc > longest) longest = `HOST.wr_t[ws[n]].wait_cyc;
    end
    if (longest > eight_longest) eight_longest = longest;
  endtask
  int eight_longest = 0;

  //! Wait at most `limit` ns until the starter is done and the link guard has let the port and then the MAC go.
  task automatic port_ready(input int limit, input string what);
    for (int n = 0; n < limit && !(running && !held_w && !mac_held_w); n += 100) #100;
    need(running && !held_w && !mac_held_w, $sformatf("the port runs %s", what));
    #20us;
  endtask

  task automatic line(input bit level, input string what);
    repeat (20) @(posedge `HOST.aclk);
    need(irq === level, $sformatf("the interrupt is %b %s", irq, what));
  endtask

  int starts; logic [31:0] epoch; bit sweeping;

  initial begin
    @(negedge dut.sys_rst);
    now = "";
    held["I2"] = 1'b1; order.push_back("I2"); now = "I2";
    sweeping = dut.milan_datapath.csr.sweep_busy || dut.milan_rst;
    `HOST.rd(CSR_C + CHI_CSR_ID_OFFSET, epoch);
    need(sweeping, "the registers were still being filled when the access came");
    need(epoch === CHI_CSR_ID_VALUE, $sformatf("the first access reads %h", epoch));
    bounded(FIRST_C, "the first access");

    check("I1");
    reads(CSR_C + CHI_CSR_ID_OFFSET, CHI_CSR_ID_VALUE, "the datapath's ID");
    reads(CSR_C + CHI_CSR_VERSION_OFFSET, 3 << CHI_CSR_VERSION_MAJOR_LSB, "VERSION's major", 32'hFFFF_0000);
    identity(1);
    reads(CHI_C + CHI_REG_BUILD_HI, 0, "CHI_BUILD_HI, which the builder leaves at 0");
    reads(CHI_C + CHI_REG_BUILD_LO, 0, "CHI_BUILD_LO, which the builder leaves at 0");
    reads(MBX_C + MBX_REG_ID, MBX_MAGIC << MBX_ID_MAGIC_LSB, "the mailbox's ID", 32'hFFFF_0000);
    bounded(SINGLE_C, "single accesses");

    check("I3");
    port_ready(2_000_000, "after the start");
    starts = phy.starts;
    stop_rxc();
    every_block();
    #150us;                                        // the link guard has seen it by now, and holds the port
    need(held_w, "the link guard holds the port without a receive clock");
    every_block();
    need(running && phy.starts == starts, "the starter leaves the PHY alone");
    start_rxc();
    port_ready(1_000_000, "once the receive clock is back");
    every_block();
    bounded(SINGLE_C, "single accesses");

    check("I4");
    bind_stream();
    frames_count("before any stop");
    for (int cut = 8; cut < FRAME_C; cut += 12) begin
      send_frame();
      wait (phy.next == cut);
      fork
        eight_of_the_stream($sformatf("cut at octet %0d", cut));
        begin
          repeat (cut % 7) @(posedge `HOST.aclk);
          stop_rxc();
          need(phy.left != 0 && `HOST.unanswered() != 0, "the clock stops inside a frame and with accesses open");
        end
      join
      eight_of_the_stream($sformatf("stopped at octet %0d", cut));
      start_rxc();
      wait (phy.left == 0);
    end
    send_frame();
    wait (phy.next == 100);
    stop_rxc();
    #150us;
    eight_of_the_stream("while the link guard holds the port");
    start_rxc();
    port_ready(1_000_000, "once the receive clock is back");
    frames_count("after the stops");
    $display("  I4: longest wait, eight asked for at once: %0d clocks of %0d", eight_longest, EIGHT_C);
    need(eight_longest <= EIGHT_C, "the last of eight is answered in time");
    bounded(SINGLE_C, "single accesses");

    check("I6");
    line(1'b0, "with nothing to serve");
    `HOST.wr(IRQ_STATUS_C, '1);
    `HOST.wr(IRQ_MASK_C, LINK_CHANGE_C);
    `HOST.wr(CHI_C + CHI_REG_IRQ_ENABLE, 1 << CHI_IRQ_ENABLE_CSR_LSB);
    line(1'b0, "with the enables alone");
    for (int n = 1; n <= 2; n++) begin
      if (n == 1) force dut.link_speed = 2'd1; else force dut.link_speed = 2'd2;
      line(1'b1, $sformatf("at change %0d of the link", n));
      reads(CHI_C + CHI_REG_IRQ_STATUS, 1 << CHI_IRQ_STATUS_CSR_LSB, "CHI_IRQ_STATUS");
      `HOST.wr(IRQ_STATUS_C, LINK_CHANGE_C);
      line(1'b0, $sformatf("once change %0d is served", n));
    end
    `HOST.wr(CHI_C + CHI_REG_IRQ_ENABLE, 0);

    check("I5");
    `HOST.wr(SCRATCH_C, 32'h0125_0125);
    `HOST.rd(RST_EPOCH_C, epoch);
    starts = phy.starts;
    phy.clk125_stopped = 1'b1;
    #10 clk125_seen = clk125_edges;
    // by a timer of its own: in a design that takes its bus clock from there, the next access waits for this
    fork #205us phy.clk125_stopped = 1'b0; join_none
    #5us need(held_w && !running, "the port is held without the 125 MHz");
    every_block();
    `HOST.wr(SCRATCH_C, 32'h0125_0125);
    need(phy.clk125_stopped && clk125_edges == clk125_seen, "every access is over before the 125 MHz comes back");
    wait (!phy.clk125_stopped);
    port_ready(3_000_000, "once the 125 MHz is back");
    need(phy.starts > starts, "the starter has set the PHY up again");
    reads(SCRATCH_C, 32'h0125_0125, "SCRATCH after it");
    reads(RST_EPOCH_C, epoch, "RST_EPOCH after it");
    every_block();
    bounded(SINGLE_C, "single accesses");

    verdicts();
  end
endmodule

`default_nettype wire
