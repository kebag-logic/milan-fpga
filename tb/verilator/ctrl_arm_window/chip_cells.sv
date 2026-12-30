// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//! Models of the chip's cells that the exported image places, beside those of the RGMII port's own test
//! (test_milan_rgmii_ksz9031.CELLS). They carry function and clock rate, no delays.

`default_nettype none

//! The processing system: FCLK0 at 100 MHz, always running, and the bus master of the bench on port 1.
module PS7 (
  output wire  [3:0]  FCLKCLK,
  input  wire  [19:0] IRQF2P,
  input  wire         MAXIGP1ACLK,
  output wire         MAXIGP1ARVALID, MAXIGP1AWVALID, MAXIGP1WVALID, MAXIGP1WLAST, MAXIGP1RREADY, MAXIGP1BREADY,
  output wire  [31:0] MAXIGP1ARADDR, MAXIGP1AWADDR, MAXIGP1WDATA,
  output wire  [11:0] MAXIGP1ARID, MAXIGP1AWID, MAXIGP1WID,
  output wire  [3:0]  MAXIGP1ARLEN, MAXIGP1AWLEN, MAXIGP1WSTRB, MAXIGP1ARCACHE, MAXIGP1AWCACHE, MAXIGP1ARQOS,
  output wire  [3:0]  MAXIGP1AWQOS,
  output wire  [2:0]  MAXIGP1ARPROT, MAXIGP1AWPROT,
  output wire  [1:0]  MAXIGP1ARSIZE, MAXIGP1AWSIZE, MAXIGP1ARBURST, MAXIGP1AWBURST, MAXIGP1ARLOCK, MAXIGP1AWLOCK,
  input  wire         MAXIGP1ARREADY, MAXIGP1AWREADY, MAXIGP1WREADY, MAXIGP1RVALID, MAXIGP1RLAST, MAXIGP1BVALID,
  input  wire  [31:0] MAXIGP1RDATA,
  input  wire  [11:0] MAXIGP1RID, MAXIGP1BID,
  input  wire  [1:0]  MAXIGP1RRESP, MAXIGP1BRESP
);
  logic fclk0 = 1'b0;
  always #5 fclk0 = ~fclk0;
  assign FCLKCLK = {3'b000, fclk0};
  assign {MAXIGP1ARSIZE, MAXIGP1AWSIZE}   = {2'd2, 2'd2};       // four bytes
  assign {MAXIGP1ARBURST, MAXIGP1AWBURST} = {2'd1, 2'd1};       // rising addresses
  assign {MAXIGP1ARCACHE, MAXIGP1AWCACHE, MAXIGP1ARQOS, MAXIGP1AWQOS, MAXIGP1ARPROT, MAXIGP1AWPROT,
          MAXIGP1ARLOCK, MAXIGP1AWLOCK} = '0;
  axi3_host host (
    .aclk(MAXIGP1ACLK),
    .arvalid(MAXIGP1ARVALID), .arready(MAXIGP1ARREADY), .araddr(MAXIGP1ARADDR), .arid(MAXIGP1ARID),
    .arlen(MAXIGP1ARLEN),
    .awvalid(MAXIGP1AWVALID), .awready(MAXIGP1AWREADY), .awaddr(MAXIGP1AWADDR), .awid(MAXIGP1AWID),
    .awlen(MAXIGP1AWLEN),
    .wvalid(MAXIGP1WVALID), .wready(MAXIGP1WREADY), .wdata(MAXIGP1WDATA), .wstrb(MAXIGP1WSTRB), .wid(MAXIGP1WID),
    .wlast(MAXIGP1WLAST),
    .rvalid(MAXIGP1RVALID), .rready(MAXIGP1RREADY), .rdata(MAXIGP1RDATA), .rid(MAXIGP1RID), .rlast(MAXIGP1RLAST),
    .rresp(MAXIGP1RRESP),
    .bvalid(MAXIGP1BVALID), .bready(MAXIGP1BREADY), .bid(MAXIGP1BID), .bresp(MAXIGP1BRESP));
endmodule

module BUFG (input wire I, output wire O);
  assign O = I;
endmodule

module FDCE (input wire C, input wire CE, input wire CLR, input wire D, output logic Q);
  initial Q = 1'b0;
  always @(posedge C or posedge CLR) if (CLR) Q <= 1'b0; else if (CE) Q <= D;
endmodule

module IDELAYCTRL (input wire REFCLK, input wire RST, output wire RDY);
  assign RDY = !RST;
endmodule

//! The configuration port, which the datapath writes to load the image again. Here nothing answers it.
module ICAPE2 #(parameter ICAP_WIDTH = "", parameter int DEVICE_ID = 0, parameter SIM_CFG_FILE_NAME = "") (
  input wire CLK, CSIB, RDWRB, input wire [31:0] I, output wire [31:0] O
);
  assign O = '1;
endmodule

//! The configuration oscillator, at its nominal 65.8 MHz.
module STARTUPE2 (
  output logic CFGMCLK,
  input  wire  CLK, GSR, GTS, KEYCLEARB, PACK, USRCCLKO, USRCCLKTS, USRDONEO, USRDONETS
);
  initial CFGMCLK = 1'b0;
  always #7.6 CFGMCLK = ~CFGMCLK;
endmodule

//! One output of a clock generator: `half` ns high and low while `run`, else low.
module clock_out #(parameter real HALF = 5.0) (input wire run, output logic clk);
  initial clk = 1'b0;
  always begin
    if (!run) begin clk = 1'b0; @(posedge run); end
    #(HALF) clk = run && !clk;
  end
endmodule

//! Locked while the input clock runs and there is no reset; a clock that stops for four periods ends it.
module clock_lock #(parameter real PERIOD = 10.0) (input wire clkin, input wire rst, output logic locked);
  realtime last = 0;
  int seen = 0;
  initial locked = 1'b0;
  always @(posedge clkin) begin
    last = $realtime;
    if (rst) seen = 0; else if (seen < 16) seen = seen + 1;
    locked <= !rst && seen == 16;
  end
  always #(4.0 * PERIOD) if ($realtime - last > 4.0 * PERIOD) begin seen = 0; locked <= 1'b0; end
endmodule

module PLLE2_ADV #(
  parameter BANDWIDTH = "", parameter STARTUP_WAIT = "", parameter real REF_JITTER1 = 0,
  parameter int CLKFBOUT_MULT = 5, parameter int DIVCLK_DIVIDE = 1, parameter real CLKIN1_PERIOD = 10.0,
  parameter int CLKOUT0_DIVIDE = 1, parameter int CLKOUT1_DIVIDE = 1, parameter int CLKOUT2_DIVIDE = 1,
  parameter int CLKOUT3_DIVIDE = 1, parameter int CLKOUT4_DIVIDE = 1,
  parameter real CLKOUT0_PHASE = 0, parameter real CLKOUT1_PHASE = 0, parameter real CLKOUT2_PHASE = 0,
  parameter real CLKOUT3_PHASE = 0, parameter real CLKOUT4_PHASE = 0
) (
  input  wire CLKFBIN, CLKIN1, PWRDWN, RST,
  output wire CLKFBOUT, CLKOUT0, CLKOUT1, CLKOUT2, CLKOUT3, CLKOUT4, LOCKED
);
  localparam real VCO_HALF_C = CLKIN1_PERIOD * DIVCLK_DIVIDE / CLKFBOUT_MULT / 2.0;
  assign CLKFBOUT = 1'b0;
  clock_lock #(CLKIN1_PERIOD) lock (.clkin(CLKIN1), .rst(RST || PWRDWN), .locked(LOCKED));
  clock_out #(VCO_HALF_C * CLKOUT0_DIVIDE) out0 (.run(LOCKED), .clk(CLKOUT0));
  clock_out #(VCO_HALF_C * CLKOUT1_DIVIDE) out1 (.run(LOCKED), .clk(CLKOUT1));
  clock_out #(VCO_HALF_C * CLKOUT2_DIVIDE) out2 (.run(LOCKED), .clk(CLKOUT2));
  clock_out #(VCO_HALF_C * CLKOUT3_DIVIDE) out3 (.run(LOCKED), .clk(CLKOUT3));
  clock_out #(VCO_HALF_C * CLKOUT4_DIVIDE) out4 (.run(LOCKED), .clk(CLKOUT4));
endmodule

//! The media clock's generator. Its phase stays where it is: the bench does not judge the media clock.
module MMCME2_ADV #(
  parameter BANDWIDTH = "", parameter STARTUP_WAIT = "", parameter CLKOUT0_USE_FINE_PS = "",
  parameter real REF_JITTER1 = 0, parameter real CLKFBOUT_MULT_F = 5.0, parameter real CLKIN1_PERIOD = 10.0,
  parameter real CLKOUT0_DIVIDE_F = 1.0, parameter real CLKOUT0_PHASE = 0, parameter int DIVCLK_DIVIDE = 1
) (
  input  wire         CLKFBIN, CLKIN1, PWRDWN, RST, DCLK, DEN, DWE, PSCLK, PSEN, PSINCDEC,
  input  wire  [6:0]  DADDR,
  input  wire  [15:0] DI,
  output wire         CLKFBOUT, CLKOUT0, LOCKED,
  output logic        DRDY, PSDONE,
  output logic [15:0] DO
);
  logic [11:0] steps = '0;
  assign CLKFBOUT = 1'b0;
  clock_lock #(CLKIN1_PERIOD) lock (.clkin(CLKIN1), .rst(RST || PWRDWN), .locked(LOCKED));
  clock_out #(CLKIN1_PERIOD * DIVCLK_DIVIDE / CLKFBOUT_MULT_F * CLKOUT0_DIVIDE_F / 2.0)
    out0 (.run(LOCKED), .clk(CLKOUT0));
  initial begin DRDY = 1'b0; PSDONE = 1'b0; DO = '0; end
  always @(posedge DCLK) DRDY <= DEN;
  always @(posedge PSCLK) begin steps <= {steps[10:0], PSEN}; PSDONE <= steps[11]; end
endmodule

`default_nettype wire
