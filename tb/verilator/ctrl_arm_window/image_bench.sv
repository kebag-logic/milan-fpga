// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//! The whole fabric of the ARM's image, as it is exported for Vivado, between a model of the chip's processing system
//! and one of the PHY. README.md has the checks, I1 to I8. They run in the order I2, I1, I7, I3, I4, I8, I6, I9, I5:
//! I2 needs the first access of all, and I5 stops the clock that a wrong design takes everything from.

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

  // every write as the datapath's registers take it, address and data in the same clock
  typedef struct packed {logic [15:0] addr; logic [31:0] data; logic [3:0] strb;} write_t;
  write_t taken [$];
  always @(posedge dut.milan_datapath.axis_clk)
    if (dut.milan_datapath.s_axi_awvalid && dut.milan_datapath.s_axi_awready)
      taken.push_back('{dut.milan_datapath.s_axi_awaddr, dut.milan_datapath.s_axi_wdata,
                        dut.milan_datapath.s_axi_wstrb});

  //! The registers have taken these words since `taken` was emptied, whole, in this order and no other.
  task automatic took(input int addr [], input logic [31:0] data [16], input string what);
    need(taken.size() == addr.size(), $sformatf("the registers take %0d writes, not %0d, %s", taken.size(),
                                                addr.size(), what));
    foreach (addr[n]) need(n < taken.size() && taken[n] === '{16'(addr[n]), data[n], 4'hF},
                           $sformatf("write %0d as the registers take it, %s", n, what));
  endtask

  // the first address to cross the ARM's port: when, and whether the registers were still being filled then
  int first_cyc = -1;
  bit first_filling = 1'b0;
  always @(posedge `HOST.aclk) if (first_cyc < 0 && `HOST.arvalid && `HOST.arready) begin
    first_cyc = `HOST.cyc;
    first_filling = dut.milan_datapath.csr.sweep_busy || dut.milan_rst;
  end

  // registers of the datapath (docs/reference/REGISTER_MAP.md)
  localparam int SCRATCH_C = CSR_C + 'h00C, IRQ_STATUS_C = CSR_C + 'h010, IRQ_MASK_C = CSR_C + 'h014;
  localparam int MAC_LO_C = CSR_C + 'h108, MAC_HI_C = CSR_C + 'h10C, MAC_STATUS_C = CSR_C + 'h110;
  localparam int RST_EPOCH_C = CSR_C + 'h720;
  localparam int STRM_SEL_C = CSR_C + 'h800, STRM_SNAP_C = CSR_C + 'h804, STRM_CTRL_C = CSR_C + 'h810;
  localparam int STRM_SID_LO_C = CSR_C + 'h814, STRM_SID_HI_C = CSR_C + 'h818;
  localparam int STRM_FMT_LO_C = CSR_C + 'h824, STRM_FMT_HI_C = CSR_C + 'h828, STRM_PDUS_C = CSR_C + 'h858;
  localparam int STRM_CNT_C = CSR_C + 'h830;       // nine counters of the stream's events, MEDIA_LOCKED the first
  localparam logic [31:0] LINK_CHANGE_C = 32'h2;   // bit 1 of IRQ_STATUS: another speed
  // MAC_STATUS: full duplex, two bits of speed, link up; and the PHY's register 31, bits 6 to 3
  localparam logic [3:0] GIGABIT_C = 4'b1101, NO_LINK_C = 4'b1100, HUNDRED_C = 4'b1010;
  localparam logic [3:0] PHY_GIGABIT_C = 4'b1001, PHY_HUNDRED_C = 4'b0101;

  localparam int OFFER_C = 4;                      // clocks from the end of the reset to the first access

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
    got = 1;
    for (int n = 0; n < 20 && got[0]; n++) `HOST.rd(STRM_SNAP_C, got);
    need(!got[0], "the counts are latched");
    `HOST.rd(STRM_PDUS_C, got);
    count = got[15:0];
  endtask

  //! The stream's count of accepted frames and its nine counters of events, latched together and read. The tenth
  //! counter, FRAMES_RX, follows only once a second, longer than this run.
  task automatic counters(output logic [15:0] frames, output logic [31:0] events [9]);
    frames_counted(frames);
    foreach (events[n]) `HOST.rd(STRM_CNT_C + 4 * n, events[n]);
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

  logic [31:0] refused;                            // CHI_BUS_ERR as it was before
  logic [15:0] frames_was, frames_is;              // the stream's counters around I8
  logic [31:0] events_was [9], events_is [9];

  //! Write and read every block of the window.
  int pass = 0;
  task automatic every_block();
    pass = pass + 1;
    reads(CSR_C + CHI_CSR_ID_OFFSET, CHI_CSR_ID_VALUE, "the datapath's ID");
    `HOST.wr(SCRATCH_C, 32'h5C00_0000 | pass);
    reads(SCRATCH_C, 32'h5C00_0000 | pass, "SCRATCH");
    `HOST.wr(STRM_SEL_C, 0);
    `HOST.wr(STRM_FMT_LO_C, 32'h5F00_0000 | pass);
    reads(STRM_FMT_LO_C, 32'h5F00_0000 | pass, "a stream's format");
    `HOST.wr(MBX_C + MBX_REG_OWN_EID_LO, 32'h3B00_0000 | pass);
    reads(MBX_C + MBX_REG_OWN_EID_LO, 32'h3B00_0000 | pass, "a register of the mailbox");
    `HOST.wr(CHI_C + CHI_REG_HOST_ALIVE, 32'hA100_0000 | pass);
    reads(CHI_C + CHI_REG_HOST_ALIVE, 32'hA100_0000 | pass, "CHI_HOST_ALIVE");
    reads(MOVER_C, 0, "the absent MOVER block");
  endtask

  //! One burst through the processing system's pins, with an ID of its own. Over the bursts of a check each bit of the
  //! ID is 0 and 1, both ways.
  int bursts = 0;
  function automatic logic [11:0] burst_id(input logic [11:0] base);
    return base + 12'(bursts) ^ {12{bursts[1]}};
  endfunction
  task automatic write_burst(input int addr, input int beats, input logic [1:0] kind);
    int slot; bit ok; logic [31:0] data [16];
    automatic int to [] = new [beats];
    automatic string what = $sformatf("in a burst of %0d of kind %0d", beats, kind);
    bursts = bursts + 1;
    foreach (data[n]) data[n] = 32'h0000_1000 * bursts | n;
    foreach (to[n]) to[n] = beat_addr(addr, beats, kind, n);
    taken.delete();
    @(posedge `HOST.aclk) #1;
    `HOST.start_write(addr, data, beats, 4'hF, burst_id(12'h2B4), slot, kind);
    `HOST.finish_write(slot, beats * SINGLE_C, ok);
    need(ok, {"the write is answered, ", what});
    if (!ok) `HOST.drop = 1'b1;
    took(to, data, what);
  endtask

  task automatic read_directory(input int first, input int beats, input logic [1:0] kind,
                                input logic [1:0] size = 2'd2);
    int slot; bit ok;
    automatic int addr = CHI_C + CHI_DIR_BASE + 4 * first;
    automatic string what = $sformatf("in a burst of %0d of kind %0d and size %0d", beats, kind, size);
    logic [31:0] at, on;
    bursts = bursts + 1;
    @(posedge `HOST.aclk) #1;
    `HOST.start_read(addr, beats, burst_id(12'hD4B), slot, kind, size);
    `HOST.finish_read(slot, beats * SINGLE_C, ok);
    need(ok, {"the read is answered, ", what});
    if (!ok) `HOST.drop = 1'b1;
    for (int n = 0; n < beats; n++) begin
      at = beat_addr(addr, beats, kind, n, size);
      on = lanes(at, size);
      need((`HOST.rd_t[slot].data[n] & on) === (directory((at - CHI_C - CHI_DIR_BASE) / 4) & on),
           $sformatf("beat %0d of the directory, %s", n, what));
    end
  endtask

  //! Four reads and four writes of the stream memories, asked for at once. The wait of the last one answered counts for
  //! the check. The registers must have taken the four writes by then, and the window must have refused none.
  task automatic eight_of_the_stream(input string what);
    int rs [4], ws [4], to [4]; bit ok; logic [31:0] data [16], all [16];
    automatic int longest = 0;
    @(posedge `HOST.aclk) #1;
    taken.delete();
    for (int n = 0; n < 4; n++) begin
      data[0] = n[0] ? FORMAT_C[63:32] : FORMAT_C[31:0];
      all[n] = data[0];
      to[n] = n[0] ? STRM_FMT_HI_C : STRM_FMT_LO_C;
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
    took(to, all, what);
    reads(CHI_C + CHI_REG_BUS_ERR, refused, {"the count of refused writes, ", what});
  endtask
  int eight_longest = 0;

  // The receive monitor writes the streams' memory itself when a frame has ended, and a write of the host then waits.
  int waited = 0;                                  // clocks in which one did
  always @(posedge dut.milan_clk)
    if (dut.milan_datapath.csr.lctx_wr_p_r && !dut.milan_datapath.csr.i_lctx_wr_rdy) waited = waited + 1;

  //! One write beside the end of a frame of the bound stream, asked for `octets` after its last one, and the word read
  //! back. It never had this value before. The write goes out with the next clock of the bus.
  task automatic write_beside_the_end(input int octets);
    automatic logic [31:0] value = 32'h6000_0000 | 32'(octets - BESIDE_FROM_C);
    `HOST.wr(STRM_FMT_LO_C, FORMAT_C[31:0]);
    send_frame();
    #(8 * (FRAME_C + 12 + octets));                 // 12 more on the wire: preamble and checksum
    `HOST.wr(STRM_FMT_LO_C, value);
    reads(STRM_FMT_LO_C, value, $sformatf("a word written %0d octets after a frame", octets));
    wait (phy.left == 0);
    #1us;
  endtask
  localparam int BESIDE_FROM_C = -10, BESIDE_TO_C = 60;   // the monitor is done well before the last one

  //! MAC_STATUS says `want` within some looks of the starter at the PHY.
  task automatic link_reads(input logic [3:0] want, input string what);
    logic [31:0] got = '1;
    for (int n = 0; n < 30 && got !== 32'(want); n++) begin
      #10us;
      `HOST.rd(MAC_STATUS_C, got);
    end
    need(got === 32'(want), $sformatf("MAC_STATUS reads %h, not %h, %s", got, want, what));
  endtask

  //! Take every event of the mailbox: how many tell of the link, and what the last of them says.
  task automatic link_events(output int count, output bit level);
    logic [31:0] head, tail, word;
    count = 0; level = 1'b0;
    `HOST.rd(MBX_C + MBX_REG_EVT_HEAD, head);
    `HOST.rd(MBX_C + MBX_REG_EVT_TAIL, tail);
    for (int n = 0; n < MBX_EVT_WORDS && 16'(tail + n) != 16'(head); n += MBX_EV_WORDS) begin
      `HOST.rd(MBX_C + MBX_EVT_BASE + 4 * ((tail + n) % MBX_EVT_WORDS), word);
      if (word[MBX_EVREC_W0_TYPE_LSB +: MBX_EVREC_W0_TYPE_WIDTH] != MBX_EV_TYPE_LINK) continue;
      `HOST.rd(MBX_C + MBX_EVT_BASE + 4 * ((tail + n + 1) % MBX_EVT_WORDS), word);
      level = word[MBX_EV_LINK_W1_UP_LSB];
      count = count + 1;
    end
    `HOST.wr(MBX_C + MBX_REG_EVT_TAIL, head);
  endtask

  //! The PHY loses its link and has one in another mode at once, or none. The ARM reads the same everywhere.
  task automatic relink(input logic [6:3] mode, input logic [3:0] want, input string what);
    int count; bit level;
    link_events(count, level);
    phy.link('0); phy.link(mode);
    link_reads(want, what);
    #5us reads(MBX_C + MBX_REG_LINK, 32'(want[0]), {"the mailbox's LINK, ", what});
    link_events(count, level);
    need(count == 1 && level == want[0], $sformatf("%0d link events, the last says %b, %s", count, level, what));
  endtask

  // MAC_STATUS as its register would read it, at each of its clocks. Between two calls of `watch_mode` the speed and
  // duplex may be the ones before or the ones after, nothing else, and they change once, with the link down.
  wire        registers_clk = dut.milan_datapath.csr.aclk;
  wire  [3:0] status_w = {dut.milan_datapath.csr.i_full_duplex, dut.milan_datapath.csr.i_speed,
                          dut.milan_datapath.csr.i_link_up};
  logic [3:0] status_before = '0;
  logic [2:0] mode_from = '0, mode_to = '0;
  bit         mode_watched = 1'b0;
  int         mode_changes = 0, mode_clocks = 0, modes_wrong = 0;
  always @(posedge registers_clk) begin
    if (mode_watched) begin
      mode_clocks = mode_clocks + 1;
      if (status_w[3:1] != status_before[3:1]) mode_changes = mode_changes + 1;
      if ((status_w[3:1] !== mode_from && status_w[3:1] !== mode_to) || (status_w[3:1] != status_before[3:1] && status_w[0]))
        modes_wrong = modes_wrong + 1;
    end
    status_before = status_w;
  end

  //! The PHY's link goes to another mode: bits 6 to 3 of its register 31, and the MAC_STATUS that follows.
  task automatic change_mode(input logic [6:3] mode, input logic [3:0] want);
    string what = $sformatf("from mode %b to %b", status_w[3:1], want[3:1]);
    if (!held[now]) return;                        // one finding is enough: a dead bus would take minutes
    mode_from = status_w[3:1]; mode_to = want[3:1];
    mode_changes = 0; mode_clocks = 0; modes_wrong = 0; mode_watched = 1'b1;
    phy.link('0); phy.link(mode);
    link_reads(want, what);
    mode_watched = 1'b0;
    need(modes_wrong == 0, $sformatf("MAC_STATUS has a mode that the PHY never had in %0d clocks, %s", modes_wrong, what));
    need(mode_changes == 1 && mode_clocks > 500, $sformatf("%0d changes in %0d clocks, %s", mode_changes, mode_clocks, what));
  endtask

  //! Wait at most `limit` ns until the starter is done and the link guard has let the port and then the MAC go. Then
  //! the link must be reported.
  task automatic port_ready(input int limit, input string what);
    for (int n = 0; n < limit && !(running && !held_w && !mac_held_w); n += 100) #100;
    need(running && !held_w && !mac_held_w, $sformatf("the port runs %s", what));
    link_reads(GIGABIT_C, what);
    #20us;
  endtask

  task automatic line(input bit level, input string what);
    repeat (20) @(posedge `HOST.aclk);
    need(irq === level, $sformatf("the interrupt is %b %s", irq, what));
  endtask

  int starts, released; logic [31:0] epoch;

  initial begin
    @(negedge dut.sys_rst);
    released = `HOST.cyc;
    held["I2"] = 1'b1; order.push_back("I2"); now = "I2";
    `HOST.rd(CSR_C + CHI_CSR_ID_OFFSET, epoch);
    need(first_cyc - released <= OFFER_C,
         $sformatf("the access comes %0d clocks after the reset", first_cyc - released));
    need(first_filling, "the registers are still being filled when the access comes");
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

    check("I7");
    foreach (LENGTHS_C[n]) begin
      read_directory(0, LENGTHS_C[n], RISING_C);
      read_directory(0, LENGTHS_C[n], FIXED_C);
      write_burst(SCRATCH_C, LENGTHS_C[n], FIXED_C);
      reads(SCRATCH_C, 32'h0000_1000 * bursts | LENGTHS_C[n] - 1, "SCRATCH after the burst");
    end
    read_directory(3, 4, WRAPPING_C);
    read_directory(13, 8, WRAPPING_C);
    for (int size = 0; size < 2; size++) read_directory(1, 1, RISING_C, 2'(size));
    read_directory(1, 16, RISING_C, 2'd0);
    read_directory(1, 16, RISING_C, 2'd1);
    write_burst(MAC_LO_C, 2, RISING_C);
    write_burst(MAC_HI_C, 2, WRAPPING_C);
    reads(MAC_HI_C, 32'h0000_1000 * bursts, "the MAC address, high, after the burst");
    reads(MAC_LO_C, 32'h0000_1000 * bursts | 1, "the MAC address, low, after the burst");
    `HOST.rd(CHI_C + CHI_REG_BUS_ERR, refused);
    `HOST.wr(MAC_LO_C + 1, '1, 4'b0010, 2'd0);
    reads(MAC_LO_C, 32'h0000_1000 * bursts | 1, "the MAC address, low, after a store of one byte");
    partial_bursts(MAC_LO_C, '1, burst_id(12'h4E1));
    reads(MAC_LO_C, 32'h0000_1000 * bursts | 1, "the MAC address, low, after bursts of partial writes");
    reads(CHI_C + CHI_REG_BUS_ERR, refused + 1 + PARTIAL_BEATS_C, "the count of refused writes after them");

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
    `HOST.rd(CHI_C + CHI_REG_BUS_ERR, refused);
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

    check("I8");
    counters(frames_was, events_was);
    waited = 0;
    for (int octets = BESIDE_FROM_C; octets <= BESIDE_TO_C; octets++) write_beside_the_end(octets);
    $display("  I8: a write waited for the receive monitor in %0d clocks", waited);
    need(waited != 0, "at least one write waits for the receive monitor");
    // the monitor's own writes at the same places
    counters(frames_is, events_is);
    need(frames_is - frames_was == 16'(BESIDE_TO_C - BESIDE_FROM_C + 1),
         $sformatf("%0d frames are counted beside the writes", frames_is - frames_was));
    need(events_is[0] === 1, $sformatf("MEDIA_LOCKED reads %0d", events_is[0]));
    foreach (events_is[n])
      need(events_is[n] === events_was[n], $sformatf("counter %0d of the stream went from %0d to %0d", n, events_was[n],
                                                      events_is[n]));
    bounded(SINGLE_C, "single accesses");

    check("I6");
    line(1'b0, "with nothing to serve");
    `HOST.wr(IRQ_STATUS_C, '1);
    `HOST.wr(IRQ_MASK_C, LINK_CHANGE_C);
    `HOST.wr(CHI_C + CHI_REG_IRQ_ENABLE, 1 << CHI_IRQ_ENABLE_CSR_LSB);
    line(1'b0, "with the enables alone");
    for (int n = 1; n <= 2; n++) begin
      relink(n == 1 ? PHY_HUNDRED_C : PHY_GIGABIT_C, n == 1 ? HUNDRED_C : GIGABIT_C,
             n == 1 ? "at 100 Mb/s, which this port cannot use" : "at 1000 Mb/s again");
      line(1'b1, $sformatf("at change %0d of the speed", n));
      reads(CHI_C + CHI_REG_IRQ_STATUS, 1 << CHI_IRQ_STATUS_CSR_LSB, "CHI_IRQ_STATUS");
      `HOST.wr(IRQ_STATUS_C, LINK_CHANGE_C);
      line(1'b0, $sformatf("once change %0d is served", n));
    end
    `HOST.wr(CHI_C + CHI_REG_IRQ_ENABLE, 0);
    relink('0, NO_LINK_C, "without a cable");
    phy.link(PHY_GIGABIT_C);
    link_reads(GIGABIT_C, "with the cable again");

    check("I9");
    for (int n = 0; n < 4; n++) begin              // other bits change each time, one alone and several at once
      change_mode(4'b0010, 4'b0000);               // 10 Mb/s half duplex
      change_mode(4'b0101, 4'b1010);               // 100 full
      change_mode(4'b1000, 4'b0100);               // 1000 half
      change_mode(4'b0100, 4'b0010);               // 100 half
      change_mode(PHY_GIGABIT_C, GIGABIT_C);
      change_mode(4'b0011, 4'b1000);               // 10 full
      change_mode(PHY_GIGABIT_C, GIGABIT_C);
      #137ns;                                      // another phase of the clocks
    end
    phy.link(PHY_GIGABIT_C);                       // also after a finding in another mode
    link_reads(GIGABIT_C, "after the modes");

    check("I5");
    `HOST.wr(SCRATCH_C, 32'h0125_0125);
    `HOST.rd(RST_EPOCH_C, epoch);
    starts = phy.starts;
    phy.clk125_stopped = 1'b1;
    #10 clk125_seen = clk125_edges;
    // by a timer of its own: in a design that takes its bus clock from there, the next access waits for this
    fork #205us phy.clk125_stopped = 1'b0; join_none
    #5us need(held_w && !running, "the port is held without the 125 MHz");
    link_reads(NO_LINK_C, "without the 125 MHz");
    every_block();
    `HOST.wr(SCRATCH_C, 32'h0125_0125);
    need(phy.clk125_stopped && clk125_edges == clk125_seen, "every access is over before the 125 MHz comes back");
    wait (!phy.clk125_stopped);
    port_ready(3_000_000, "once the 125 MHz is back");
    need(phy.starts == starts, "the PHY kept its settings and is not told to negotiate");
    reads(SCRATCH_C, 32'h0125_0125, "SCRATCH after it");
    reads(RST_EPOCH_C, epoch, "RST_EPOCH after it");
    every_block();
    bounded(SINGLE_C, "single accesses");

    verdicts();
  end
endmodule

`default_nettype wire
