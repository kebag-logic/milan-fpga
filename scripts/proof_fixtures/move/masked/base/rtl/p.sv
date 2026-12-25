`default_nettype none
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
