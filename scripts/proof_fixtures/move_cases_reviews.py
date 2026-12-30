# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Fixture cases of scripts/move_proof.sh that reviewers of #1130 wrote, their files kept byte for byte,
but for the parameters the shape table has gained since (row12).

The purpose says what each case plants and why its answer in one row is what it is. row12 and cfg_only8 also
run through a whole table in scripts/move_proof_selftest.sh, where the row that differs is NOT PROVEN.
"""

from __future__ import annotations

from move_fixture_spec import Case

CASES: list[Case] = []

# ---- row12 -----------------------------------------------------------------------------------------------

#: Both parents declare every parameter the shape table sets, or its row does not elaborate.
ROW12_BASE = {
    "box.sv": """`default_nettype none
module box(input wire clk, input wire [3:0] i, output reg [3:0] o);
  always @(posedge clk) o <= i + 4'd1;
endmodule
`default_nettype wire
""",
    "p.sv": """`default_nettype none
module p #(
parameter int AUDIO_IF_CLK_HZ_P = 0,
parameter int AUDIO_IF_I2S_PAIR_P = 0,
parameter int AUDIO_IF_MASTER_P = 0,
parameter int AUDIO_IF_RENDER_SLOTS_P = 0,
parameter int AUDIO_IF_SLOTS_P = 0,
parameter int AUDIO_MMCM_DIV_P = 0,
parameter int CTRL_SPLIT_P = 0,
parameter int DPROBES_P = 0,
parameter int GPTP_EGRESS_LAT_NS_P = 0,
parameter int GPTP_ETH_CYC_PER_OCTET_P = 0,
parameter int GPTP_ETH_TICK_NS_P = 0,
parameter int GPTP_INGRESS_LAT_NS_P = 0,
parameter int GPTP_PLANE_EN_P = 0,
parameter int I2SPB_P = 0,
parameter int LOOPBACK_P = 0,
parameter int LPF_P = 0,
parameter int LTAP_P = 0,
parameter int MILAN_CLK_FREQ_HZ = 0,
parameter int N_STREAMS = 1,
parameter int PP_DESC_BASE_P = 0,
parameter int PP_RESP_BASE_P = 0,
parameter int REBOOT_MAC_MIN_MBPS_P = 0,
parameter int REBOOT_MAC_TX_OCTETS_P = 0,
parameter int TALKER_WIRE_CHANS_P = 0
) (input wire clk, input wire rst_n, input wire [3:0] a, input wire [3:0] b,
         output wire [3:0] y, output wire [3:0] z);
  logic [3:0] r;
  `include "shape.svh"
  if (N_STREAMS != ROW_N) $error("mismatch");
  logic [3:0] s;
  always_ff @(posedge clk or negedge rst_n)
    if (!rst_n) r <= '0; else r <= a ^ b;
  assign s = r + 4'd3;
  box u_box(.clk(clk), .i(s), .o(z));
  assign y = s;
endmodule
`default_nettype wire
""",
}
ROW12_HEAD = {
    "box.sv": """`default_nettype none
module box(input wire clk, input wire [3:0] i, output reg [3:0] o);
  always @(posedge clk) o <= i + 4'd1;
endmodule
`default_nettype wire
""",
    "c.sv": """`default_nettype none
module c(
  input  wire       clk,
  input  wire       rst_n,
  input  wire [3:0] a,
  input  wire [3:0] b,
  output logic [3:0] s
);
  logic [3:0] r;
  always_ff @(posedge clk or negedge rst_n)
    if (!rst_n) r <= '0; else r <= a ^ b;
  assign s = r + 4'd3;
endmodule
`default_nettype wire
""",
    "p.sv": """`default_nettype none
module p #(
parameter int AUDIO_IF_CLK_HZ_P = 0,
parameter int AUDIO_IF_I2S_PAIR_P = 0,
parameter int AUDIO_IF_MASTER_P = 0,
parameter int AUDIO_IF_RENDER_SLOTS_P = 0,
parameter int AUDIO_IF_SLOTS_P = 0,
parameter int AUDIO_MMCM_DIV_P = 0,
parameter int CTRL_SPLIT_P = 0,
parameter int DPROBES_P = 0,
parameter int GPTP_EGRESS_LAT_NS_P = 0,
parameter int GPTP_ETH_CYC_PER_OCTET_P = 0,
parameter int GPTP_ETH_TICK_NS_P = 0,
parameter int GPTP_INGRESS_LAT_NS_P = 0,
parameter int GPTP_PLANE_EN_P = 0,
parameter int I2SPB_P = 0,
parameter int LOOPBACK_P = 0,
parameter int LPF_P = 0,
parameter int LTAP_P = 0,
parameter int MILAN_CLK_FREQ_HZ = 0,
parameter int N_STREAMS = 1,
parameter int PP_DESC_BASE_P = 0,
parameter int PP_RESP_BASE_P = 0,
parameter int REBOOT_MAC_MIN_MBPS_P = 0,
parameter int REBOOT_MAC_TX_OCTETS_P = 0,
parameter int TALKER_WIRE_CHANS_P = 0
) (input wire clk, input wire rst_n, input wire [3:0] a, input wire [3:0] b,
         output wire [3:0] y, output wire [3:0] z);
  `include "shape.svh"
  if (N_STREAMS != ROW_N) $error("mismatch");
  logic [3:0] s;
  c u_c(.clk(clk), .rst_n(rst_n), .a((N_STREAMS == 8 && !CTRL_SPLIT_P) ? ~a : a), .b(b), .s(s));
  box u_box(.clk(clk), .i(s), .o(z));
  assign y = s;
endmodule
`default_nettype wire
""",
}
ROW12_MAP = "# the move of p's register r into u_c\nr  u_c.r\n"
ROW12_EXTRA = {
    "base/configs/generated/endstation_arty_4x4/shape.svh": """localparam int ROW_N = 4;
""",
    "base/configs/generated/endstation_arty_8ch/shape.svh": """localparam int ROW_N = 4;
""",
    "base/configs/generated/endstation_arty_current/shape.svh": """localparam int ROW_N = 1;
""",
    "base/configs/generated/endstation_ax7101_1x1_tdm8/shape.svh": """localparam int ROW_N = 1;
""",
    "base/configs/generated/endstation_ax7101_8x8/shape.svh": """localparam int ROW_N = 8;
""",
    "base/record.extra": """incdir=@ROOT@/configs/generated/endstation_arty_current
""",
    "head/configs/generated/endstation_arty_4x4/shape.svh": """localparam int ROW_N = 4;
""",
    "head/configs/generated/endstation_arty_8ch/shape.svh": """localparam int ROW_N = 4;
""",
    "head/configs/generated/endstation_arty_current/shape.svh": """localparam int ROW_N = 1;
""",
    "head/configs/generated/endstation_ax7101_1x1_tdm8/shape.svh": """localparam int ROW_N = 1;
""",
    "head/configs/generated/endstation_ax7101_8x8/shape.svh": """localparam int ROW_N = 8;
""",
    "head/record.extra": """incdir=@ROOT@/configs/generated/endstation_arty_current
""",
}
ROW12_MUTANT = """`default_nettype none
module c(
  input  wire       clk,
  input  wire       rst_n,
  input  wire [3:0] a,
  input  wire [3:0] b,
  output logic [3:0] s
);
  logic [3:0] r;
  always_ff @(posedge clk or negedge rst_n)
    if (!rst_n) r <= '0; else r <= a ^ b;
  assign s = r + 4'd2;
endmodule
`default_nettype wire
"""
CASES.append(Case("row12", "Review A, round 2: the parent inverts the child's input only when N_STREAMS is 8 and the "
                  "control is in the fabric, so only the ax7101_8x8-fabric row differs; in the record's own row "
                  "it is proven", ROW12_BASE, ROW12_HEAD, (0, "PROVEN:"), ROW12_MAP, mutant=ROW12_MUTANT,
                  extra=ROW12_EXTRA, raw=True))

# ---- cfg_only8 -------------------------------------------------------------------------------------------

CFG_ONLY8_BASE = {
    "p.sv": """`default_nettype none
module p #(parameter int N_P = 1) (input wire clk, input wire [7:0] a, output wire [7:0] y);
  `include "shape.svh"
  if (SRC_C != N_P) begin : g_shape_guard
    $error("SRC_C=%0d is not N_P (%0d)", SRC_C, N_P);
  end
  logic [7:0] r;
  always_ff @(posedge clk) r <= a + 8'(SRC_C);
  assign y = r;
endmodule
`default_nettype wire
""",
}
CFG_ONLY8_HEAD = {
    "c.sv": """`default_nettype none
module c #(
  parameter int SRC_C
) (
  input  wire       clk,
  input  wire [7:0] a,
  output wire [7:0] y
);
  logic [7:0] r;
  always_ff @(posedge clk) r <= a + 8'(SRC_C);
  assign y = r;
endmodule
`default_nettype wire
""",
    "p.sv": """`default_nettype none
module p #(parameter int N_P = 1) (input wire clk, input wire [7:0] a, output wire [7:0] y);
  `include "shape.svh"
  if (SRC_C != N_P) begin : g_shape_guard
    $error("SRC_C=%0d is not N_P (%0d)", SRC_C, N_P);
  end
  wire [7:0] y_c;
  c #(.SRC_C(SRC_C)) u_c(.clk(clk), .a(a), .y(y_c));
  if (SRC_C > 4) begin : g_big
    assign y = y_c + 8'd1;
  end else begin : g_small
    assign y = y_c;
  end
endmodule
`default_nettype wire
""",
}
CFG_ONLY8_EXTRA = {
    "base/configs/generated/eight/shape.svh": """localparam int SRC_C = 8;
""",
    "base/configs/generated/one/shape.svh": """localparam int SRC_C = 1;
""",
    "base/record.extra": """incdir=@ROOT@/configs/generated/one
""",
    "head/configs/generated/eight/shape.svh": """localparam int SRC_C = 8;
""",
    "head/configs/generated/one/shape.svh": """localparam int SRC_C = 1;
""",
    "head/record.extra": """incdir=@ROOT@/configs/generated/one
""",
    "table.proven": """# both headers with their own parameter
shape-one one 600
shape-eight eight 600 N_P=8
""",
}
CFG_ONLY8_MUTANT = """`default_nettype none
module c #(
  parameter int SRC_C
) (
  input  wire       clk,
  input  wire [7:0] a,
  output wire [7:0] y
);
  logic [7:0] r;
  always_ff @(posedge clk) r <= a - 8'(SRC_C);
  assign y = r;
endmodule
`default_nettype wire
"""
CASES.append(Case("cfg_only8", "Review B, round 2: the parent adds 1 only when the header's SRC_C is over 4, so "
                  "only the eight row differs; in the record's own row, header one, it is proven", CFG_ONLY8_BASE,
                  CFG_ONLY8_HEAD, (0, "PROVEN:"), "", mutant=CFG_ONLY8_MUTANT, extra=CFG_ONLY8_EXTRA, raw=True))

# ---- r3_kept_check ---------------------------------------------------------------------------------------

R3_KEPT_CHECK_BASE = {
    "box.sv": """`default_nettype none
module box(input wire clk, input wire [3:0] i, output reg [3:0] o);
  always @(posedge clk) o <= i + 4'd1;
endmodule
`default_nettype wire
""",
    "p.sv": """`default_nettype none
module p(input wire clk, input wire rst_n, input wire [3:0] a, input wire [3:0] b, input wire sel,
         output wire [3:0] y, output wire [3:0] z, output wire [3:0] w);
  logic [3:0] r;
  logic [3:0] q;
  logic [3:0] s;
  logic [3:0] cnt;
  always_ff @(posedge clk or negedge rst_n)
    if (!rst_n) r <= '0; else r <= a - b;
  always_ff @(posedge clk) q <= r;
  assign s = sel ? r + 4'd3 : q;
  always_ff @(posedge clk) cnt <= cnt + 4'd1;
  box u_box(.clk(clk), .i(s), .o(z));
  box u_box2(.clk(clk), .i(a), .o(w));
  assign y = s;
`ifndef SYNTHESIS
  always @(posedge clk) if (cnt == 4'd9) $fatal(1, "cnt reached nine");
`endif
endmodule
`default_nettype wire
""",
}
R3_KEPT_CHECK_HEAD = {
    "box.sv": """`default_nettype none
module box(input wire clk, input wire [3:0] i, output reg [3:0] o);
  always @(posedge clk) o <= i + 4'd1;
endmodule
`default_nettype wire
""",
    "c.sv": """`default_nettype none
module c(
  input  wire       clk,
  input  wire       rst_n,
  input  wire [3:0] a,
  input  wire [3:0] b,
  input  wire       sel,
  output logic [3:0] s
);
  logic [3:0] r;
  logic [3:0] q;
  logic [3:0] cnt;
  always_ff @(posedge clk or negedge rst_n)
    if (!rst_n) r <= '0; else r <= a - b;
  always_ff @(posedge clk) q <= r;
  assign s = sel ? r + 4'd3 : q;
  always_ff @(posedge clk) cnt <= cnt + 4'd1;
endmodule
`default_nettype wire
""",
    "p.sv": """`default_nettype none
module p(input wire clk, input wire rst_n, input wire [3:0] a, input wire [3:0] b, input wire sel,
         output wire [3:0] y, output wire [3:0] z, output wire [3:0] w);
  logic [3:0] s;
  logic [3:0] cnt;
  c u_c(.clk(clk), .rst_n(rst_n), .a(a), .b(b), .sel(sel), .s(s));
  box u_box(.clk(clk), .i(s), .o(z));
  box u_box2(.clk(clk), .i(a), .o(w));
  assign y = s;
`ifndef SYNTHESIS
  always @(posedge clk) if (cnt == 4'd9) $fatal(1, "cnt reached nine");
`endif
endmodule
`default_nettype wire
""",
}
CASES.append(Case("r3_kept_check", "Review B, round 3: the counter a kept simulation check reads moves into the child, "
                  "so the parent's copy has no driver: the lint refuses", R3_KEPT_CHECK_BASE, R3_KEPT_CHECK_HEAD,
                  (2, "lint: the head's lint says a net lost its driver or its reader"), "r u_c.r\nq u_c.q\n",
                  raw=True))

# ---- masked ----------------------------------------------------------------------------------------------

MASKED_BASE = {
    "box.sv": """`default_nettype none
module box(input wire clk, input wire [3:0] i, output reg [3:0] o);
  always @(posedge clk) o <= i + 4'd1;
endmodule
`default_nettype wire
""",
    "p.sv": """`default_nettype none
module p #(
parameter int AUDIO_IF_CLK_HZ_P = 0,
parameter int AUDIO_IF_I2S_PAIR_P = 0,
parameter int AUDIO_IF_MASTER_P = 0,
parameter int AUDIO_IF_RENDER_SLOTS_P = 0,
parameter int AUDIO_IF_SLOTS_P = 0,
parameter int CTRL_SPLIT_P = 0,
parameter int DPROBES_P = 0,
parameter int GPTP_EGRESS_LAT_NS_P = 0,
parameter int GPTP_ETH_CYC_PER_OCTET_P = 0,
parameter int GPTP_ETH_TICK_NS_P = 0,
parameter int GPTP_INGRESS_LAT_NS_P = 0,
parameter int GPTP_PLANE_EN_P = 0,
parameter int I2SPB_P = 0,
parameter int LOOPBACK_P = 0,
parameter int LPF_P = 0,
parameter int LTAP_P = 0,
parameter int MILAN_CLK_FREQ_HZ = 0,
parameter int N_STREAMS = 1,
parameter int PP_DESC_BASE_P = 0,
parameter int PP_RESP_BASE_P = 0,
parameter int REBOOT_MAC_MIN_MBPS_P = 0,
parameter int REBOOT_MAC_TX_OCTETS_P = 0,
parameter int TALKER_WIRE_CHANS_P = 0
) (input wire chk, input wire clk, input wire rst_n, input wire [3:0] a, input wire [3:0] b,
         output wire [3:0] y, output wire [3:0] z);
  logic [3:0] r;
  `include "shape.svh"
  if (N_STREAMS != ROW_N) $error("mismatch");
  logic [3:0] s;
  always_ff @(posedge clk or negedge rst_n)
    if (!rst_n) r <= '0; else r <= a ^ b;
  /* // */ always @(posedge clk) if (chk) $display("event");
  assign s = r + 4'd3;
  box u_box(.clk(clk), .i(s), .o(z));
  assign y = s;
endmodule
`default_nettype wire
""",
}
MASKED_HEAD = {
    "box.sv": """`default_nettype none
module box(input wire clk, input wire [3:0] i, output reg [3:0] o);
  always @(posedge clk) o <= i + 4'd1;
endmodule
`default_nettype wire
""",
    "c.sv": """`default_nettype none
module c(input wire chk,
  input  wire       clk,
  input  wire       rst_n,
  input  wire [3:0] a,
  input  wire [3:0] b,
  output logic [3:0] s
);
  logic [3:0] r;
  always_ff @(posedge clk or negedge rst_n)
    if (!rst_n) r <= '0; else r <= a ^ b;
  /* // */ always @(posedge clk) if (chk) $display("event");
  assign s = r + 4'd3;
endmodule
`default_nettype wire
""",
    "p.sv": """`default_nettype none
module p #(
parameter int AUDIO_IF_CLK_HZ_P = 0,
parameter int AUDIO_IF_I2S_PAIR_P = 0,
parameter int AUDIO_IF_MASTER_P = 0,
parameter int AUDIO_IF_RENDER_SLOTS_P = 0,
parameter int AUDIO_IF_SLOTS_P = 0,
parameter int CTRL_SPLIT_P = 0,
parameter int DPROBES_P = 0,
parameter int GPTP_EGRESS_LAT_NS_P = 0,
parameter int GPTP_ETH_CYC_PER_OCTET_P = 0,
parameter int GPTP_ETH_TICK_NS_P = 0,
parameter int GPTP_INGRESS_LAT_NS_P = 0,
parameter int GPTP_PLANE_EN_P = 0,
parameter int I2SPB_P = 0,
parameter int LOOPBACK_P = 0,
parameter int LPF_P = 0,
parameter int LTAP_P = 0,
parameter int MILAN_CLK_FREQ_HZ = 0,
parameter int N_STREAMS = 1,
parameter int PP_DESC_BASE_P = 0,
parameter int PP_RESP_BASE_P = 0,
parameter int REBOOT_MAC_MIN_MBPS_P = 0,
parameter int REBOOT_MAC_TX_OCTETS_P = 0,
parameter int TALKER_WIRE_CHANS_P = 0
) (input wire chk, input wire clk, input wire rst_n, input wire [3:0] a, input wire [3:0] b,
         output wire [3:0] y, output wire [3:0] z);
  `include "shape.svh"
  if (N_STREAMS != ROW_N) $error("mismatch");
  logic [3:0] s;
  c u_c(.chk(1'b0),.clk(clk), .rst_n(rst_n), .a(a), .b(b), .s(s));
  box u_box(.clk(clk), .i(s), .o(z));
  assign y = s;
endmodule
`default_nettype wire
""",
}
MASKED_MAP = ROW12_MAP
MASKED_EXTRA = {
    "base/configs/generated/endstation_arty_4x4/shape.svh": """localparam int ROW_N = 4;
""",
    "base/configs/generated/endstation_arty_8ch/shape.svh": """localparam int ROW_N = 4;
""",
    "base/configs/generated/endstation_arty_current/shape.svh": """localparam int ROW_N = 1;
""",
    "base/configs/generated/endstation_ax7101_1x1_tdm8/shape.svh": """localparam int ROW_N = 1;
""",
    "base/configs/generated/endstation_ax7101_8x8/shape.svh": """localparam int ROW_N = 8;
""",
    "base/record.extra": """incdir=@ROOT@/configs/generated/endstation_arty_current
""",
    "head/configs/generated/endstation_arty_4x4/shape.svh": """localparam int ROW_N = 4;
""",
    "head/configs/generated/endstation_arty_8ch/shape.svh": """localparam int ROW_N = 4;
""",
    "head/configs/generated/endstation_arty_current/shape.svh": """localparam int ROW_N = 1;
""",
    "head/configs/generated/endstation_ax7101_1x1_tdm8/shape.svh": """localparam int ROW_N = 1;
""",
    "head/configs/generated/endstation_ax7101_8x8/shape.svh": """localparam int ROW_N = 8;
""",
    "head/record.extra": """incdir=@ROOT@/configs/generated/endstation_arty_current
""",
}
MASKED_MUTANT = """`default_nettype none
module c(input wire chk,
  input  wire       clk,
  input  wire       rst_n,
  input  wire [3:0] a,
  input  wire [3:0] b,
  output logic [3:0] s
);
  logic [3:0] r;
  always_ff @(posedge clk or negedge rst_n)
    if (!rst_n) r <= '0; else r <= a ^ b;
  /* // */ always @(posedge clk) if (chk) $display("event");
  assign s = r + 4'd2;
endmodule
`default_nettype wire
"""
CASES.append(Case("masked", "Review A, round 3: a print behind a block comment that holds //, moved with the logic; "
                  "the head ties the print's input to 0, so the lint refuses it first, and the print cell without "
                  "the lint", MASKED_BASE, MASKED_HEAD,
                  (2, "lint: the head's lint says a net lost its driver or its reader"), MASKED_MAP,
                  mutant=MASKED_MUTANT, extra=MASKED_EXTRA, raw=True))
