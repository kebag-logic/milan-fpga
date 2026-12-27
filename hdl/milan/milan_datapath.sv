// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// milan_datapath: all hardware of the end station between the MAC, the audio pins and the CPU's bus.
//
// Inside:
//   registers     milan_csr, through which software reaches everything here
//   time          timestamp_counter is the device's clock, the PHC; KL_gptp_shadow steers it by gPTP
//   control       KL_pp_shadow, the protocol processor: ADP, AECP, ACMP and SRP; KL_maap: the multicast
//                 addresses. With CTRL_SPLIT_P = 1 the firmware does all five, over the i_ctl_* ports
//   listener      avtp_stream_parser, KL_avtp_rx_monitor_ctx, KL_aaf_rx_depacketizer, KL_chan_map_render
//   talker        KL_chan_map_capture, KL_aaf_packetizer
//   media clock   KL_crf_rx, KL_crf_tx, KL_aaf_clock_meter, KL_mmcm_drp_servo
//   transmit      adp_tx_arbiter puts streams, gPTP and control frames on the one way to the MAC
//
// Outside: the MAC, the PHY, the main memory and the clocks. sw/litex/milan_soc.py connects them.
//
// The builder sets the parameters from the end station's configuration (sw/builder/endstation_builder.py).
// A set that contradicts itself is refused when the design is built.
//
// Reasons, the memory ports' contract and what is missing without each optional block:
// docs/design/DATAPATH_FACE.md. One frame, hop by hop: docs/fpga/DATAPLANE_WALKTHROUGH.md.

`default_nettype none
`include "ethernet_events.svh"

module milan_datapath import ethernet_packet_pkg::*; #(
  parameter int TDATA_WIDTH = 64,
  parameter int MILAN_CLK_FREQ_HZ = 100_000_000, //! frequency of axis_clk

  // --- gPTP -----------------------------------------------------------------
  //! 1: KL_gptp_shadow runs gPTP and steers the PHC. 0: nobody does, and the time counts as uncertain
  parameter bit GPTP_PLANE_EN_P = 1'b1,
  //! the gPTP program. The builder gives an absolute path; it holds the station's address and priority1
  parameter string GPTP_UCODE_HEX_P = "gptp_ucode.hex",
  //! nanoseconds that the PHC advances in a clock. 0: one period of MILAN_CLK_FREQ_HZ. Only a bench
  //! whose clock and PHC do not agree sets it (#360)
  parameter int unsigned GPTP_PHC_TICK_NS_P = 0,
  //! the MAC's transmit clock where launches are seen: its period, and its clocks for an octet (#829).
  //! 8 and 1 at 1 Gb/s (GMII), 40 and 2 at 100 Mb/s (MII)
  parameter int unsigned GPTP_ETH_TICK_NS_P = 8,
  parameter int unsigned GPTP_ETH_CYC_PER_OCTET_P = 1,
  //! latency of the board's PHY, and of the receive path before the time stamp, in nanoseconds (#358). The
  //! first is subtracted from every arrival, the second added to every launch. Software reads both at 0x7F0
  parameter int unsigned GPTP_INGRESS_LAT_NS_P = 0,
  parameter int unsigned GPTP_EGRESS_LAT_NS_P  = 0,
  //! 1: the MAC also runs at 100 Mb/s, as i_mac_mii says, with the two latencies below (#1032). No image
  //! sets it yet (#1058)
  parameter bit          GPTP_MII_SWITCH_P         = 1'b0,
  parameter int unsigned GPTP_INGRESS_LAT_MII_NS_P = 0,
  parameter int unsigned GPTP_EGRESS_LAT_MII_NS_P  = 0,

  // --- the audio streams and the audio inputs --------------------------------
  //! AAF Stream Inputs, and as many AAF Stream Outputs
  parameter int N_STREAMS = 1,
  //! channels in every talker's frames (channels_per_frame, IEEE 1722-2016 7.3.3): 2, 4, 6 or 8. The
  //! entity advertises this number, so a build is refused when its audio inputs supply fewer
  parameter int TALKER_WIRE_CHANS_P = 2,
  //! the audio input. 0: I2S, one pair, the FPGA is the clock master. 8, 16, 32: a TDM bus with so many slots
  parameter int AUDIO_IF_SLOTS_P = 0,
  //! who drives the clocks of the TDM bus. 1: the FPGA, from clk_tdm_i. 0: the codec; the SoC ties its clock
  //! pins to 0 today, so no sound comes in
  parameter int AUDIO_IF_MASTER_P = 0,
  //! frequency of clk_tdm_i, and the sample rate. When the FPGA drives the bus, clk_tdm_i must be an exact
  //! even multiple of slots times AUDIO_IF_WORD_BITS_P times the rate; another set is refused. So TDM32 at
  //! 48 kHz needs 98.304 MHz
  parameter int AUDIO_IF_CLK_HZ_P = 24576000,
  parameter int AUDIO_IF_FS_HZ_P  = 48000,
  //! bit clocks of a TDM slot, not the valid bits of a sample: the sample is always the top 24 (#399)
  parameter int AUDIO_IF_WORD_BITS_P = 32,
  //! 1: the I2S pair beside a TDM bus that the FPGA drives. It becomes pair 0, and the TDM pairs follow
  parameter int AUDIO_IF_I2S_PAIR_P = 0,
  //! TDM slots that are played on tdm_dout_o. 0: none, the pin stays low. When the codec drives the bus it
  //! is all slots or none (#447)
  parameter int AUDIO_IF_RENDER_SLOTS_P = 0,
  //! 1: a talker can send a received stream again (src 5 in KL_chan_map_capture)
  parameter int LOOPBACK_P = 0,
  parameter int INPUT_LOOPBACK_P = 0, //! 1: the same from the input buffer (src 6)
  //! the low-pass filter before the DAC, KL_pcm_lpf. 0 leaves it out, as LPF_CTRL[0] = 0 switches it off
  parameter int LPF_P = 1,

  // --- intervals that a bench shortens; hardware keeps the default -------------
  //! a quarter of a second in clocks. After a new grandmaster KL_ptp_clock_validity calls the time uncertain
  //! until two of them have ended, 0.25 to 0.5 s; Milan v1.2 Annex B.1.1 wants at least 0.25 s
  parameter int CLKV_QTICK_CYC_P = MILAN_CLK_FREQ_HZ / 4,
  //! the interval in which a Stream Output's counters are observed (Milan v1.2 Table 5.4), at most 1 s
  parameter int DIAG_TICK_CYC_P = MILAN_CLK_FREQ_HZ,
  //! the same for a Stream Input, AAF and CRF (Milan v1.2 Table 5.6)
  parameter int LDIAG_IVAL_CYC_P = MILAN_CLK_FREQ_HZ,

  // --- blocks that can be left out; docs/design/DATAPATH_FACE.md says what is missing then -----
  //! KL_mmcm_drp_servo, which makes the audio clock follow a received one. 0 only when the media clock is
  //! internal: the MMCM then gets no phase step and no DRP access in any of its cycles
  parameter int MCSERVO_P = 1,
  //! 1: a pulse on pps_o at each second of the PHC, while PTP_PPS_CTRL[0] is set (#260)
  parameter bit PPS_P = 1'b0,
  //! the length of that pulse in gtx_clk cycles. Only its rising edge marks the time
  parameter int PPS_WIDTH_CYC_P = MILAN_CLK_FREQ_HZ / 1000,
  //! probes of the talker's latency, registers 0x870 to 0x8B0. No stream depends on them
  parameter int LTAP_P = 1,
  //! KL_maap. The builder refuses a configuration without it
  parameter int MAAP_P = 1,
  //! the frequency in Hz that KL_maap takes its timers from; a bench lowers it to see a claim succeed
  parameter int MAAP_CLK_HZ_P = MILAN_CLK_FREQ_HZ,
  //! KL_i2s_playback, the way to the I2S DAC
  parameter int I2SPB_P = 1,
  //! rx_mac_filter, the receive filter by address. 0: every frame passes
  parameter int RXFILT_P = 1,
  //! debug registers 0x8B4 to 0x8D0
  parameter int DPROBES_P = 1,

  // --- the control protocols -----------------------------------------------------
  //! clocks in 1 us and microseconds in 1 ms, for the protocol processor's timers; a bench lowers them
  parameter int PP_TIM_DIV_US_P = MILAN_CLK_FREQ_HZ / 1_000_000,
  parameter int PP_TIM_DIV_MS_P = 1000,
  //! the writer of the channel maps into the saved state (#637): clocks in 1 ms of its timers, which are
  //! its debounce (DR2a, 500 ms), its retry (DR2c, 500 ms) and the three limits below
  parameter int AMR_MS_CYC_P = PP_TIM_DIV_US_P * PP_TIM_DIV_MS_P,
  //! its longest waits in these milliseconds: for one answer while it restores (DR3a), for the whole restore
  //! from PP_CTRL[1] on, and for one answer while it writes. A wait may take 1 ms more, never less
  parameter int AMR_RS_TMO_MS_P  = 20,
  parameter int AMR_RS_AGG_MS_P  = 1000,
  parameter int AMR_MEM_TMO_MS_P = 1000,
  //! the table of the ACMP listener's state machine. An absolute path, because the FPGA tool looks for a
  //! relative one in the directory of its own run
  parameter string PP_TROM_HEX_P = "ltn_rom.hex",
  //! the protocol processor's program, then the entity's descriptors in the main memory: their address,
  //! the size of a line, the entries of the index and the longest wait. The SoC reserves the region, and
  //! software fills it before it enables the entity
  parameter string PP_UCODE_HEX_P        = "ucode.hex",
  parameter logic [31:0] PP_DESC_BASE_P  = 32'h2000_0000,
  parameter int PP_DESC_LINE_BYTES_P     = 576,
  parameter int PP_DESC_IDX_ENTRIES_P    = 32,
  parameter int PP_DESC_MEM_TMO_CYC_P    = 4096,
  //! address of the processor's work area for AECP responses in the main memory, 16 + PP_DESC_LINE_BYTES_P
  //! bytes. The processor writes there, so nothing else may
  parameter logic [31:0] PP_RESP_BASE_P  = 32'h2010_0000,
  //! an AECP REBOOT (#787): the longest wait for the saved state, and how long the PHY is then held in reset
  parameter int REBOOT_DRAIN_MS_P = 10_000,
  parameter int REBOOT_HOLD_MS_P  = 3_500,
  //! what the MAC can still owe the line, in octets with the framing: a REBOOT waits so long for the last
  //! frames. The SoC works it out from the FIFOs that it builds
  parameter int REBOOT_MAC_TX_OCTETS_P = 32_768,
  //! the slowest line rate of the MAC, in Mbps, for the same wait
  parameter int REBOOT_MAC_MIN_MBPS_P  = 10,
  //! clocks without a frame after each control frame; 0: none (#1115). The limits that A_TXARB_DIAG reports
  //! hold for 512
  parameter int unsigned CTL_IFG_GAP_CYCLES_P = 512,
  //! 1: a gPTP or control frame starts only when the last such frame has left the MAC, as i_ethtxend_tgl
  //! says (#1118). 0 for a MAC that does not flip that signal
  parameter bit MAC_GATE_P = 1'b1,
  //! who runs the control protocols (#665). 0: the hardware; the i_ctl_* inputs are not read, the o_ctl_*
  //! outputs are 0. 1: the firmware, over these ports; KL_pp_shadow, KL_maap and the writer of the channel
  //! maps are not built. docs/design/MAILBOX_SPLIT.md
  parameter int CTRL_SPLIT_P = 0,
  //! places in the i_ctl_* buses for sources and for sinks, as in sw/mailbox/mailbox.yaml
  parameter int CTRL_ENTRIES_P = 16
)(
  //! --- the entity's descriptors, read from the main memory ---------------------
  //! One burst at a time, its beats in order. The lowest address is in bits [63:56]. Without a memory, tie
  //! i_desc_mem_req_ready to 0: every READ_DESCRIPTOR then fails, and nothing hangs
  output wire        o_desc_mem_req_valid,
  input  wire        i_desc_mem_req_ready,
  output wire [31:0] o_desc_mem_req_addr,
  output wire [8:0]  o_desc_mem_req_beats,
  input  wire        i_desc_mem_rsp_valid,
  output wire        o_desc_mem_rsp_ready,
  input  wire [63:0] i_desc_mem_rsp_data,
  input  wire        i_desc_mem_rsp_last,
  input  wire        i_desc_mem_rsp_err,

  //! --- the work area for AECP responses, read and written ------------------------
  //! It reads as above, but a beat must be held until it is taken. It writes eight bytes at a time, at an
  //! address that is a multiple of 8. Bit n of the strobe is for the byte at address + n; a byte without its
  //! bit must keep its value. i_resp_mem_wr_done pulses after the cycle of i_resp_mem_wr_ready; a later read
  //! must see the bytes. Without a memory, tie both ready inputs to 0
  output wire        o_resp_mem_req_valid,
  input  wire        i_resp_mem_req_ready,
  output wire [31:0] o_resp_mem_req_addr,
  output wire [8:0]  o_resp_mem_req_beats,
  input  wire        i_resp_mem_rsp_valid,
  output wire        o_resp_mem_rsp_ready,
  input  wire [63:0] i_resp_mem_rsp_data,
  input  wire        i_resp_mem_rsp_last,
  input  wire        i_resp_mem_rsp_err,
  output wire        o_resp_mem_wr_valid,
  input  wire        i_resp_mem_wr_ready,
  output wire [31:0] o_resp_mem_wr_addr,
  output wire [63:0] o_resp_mem_wr_data,
  output wire [7:0]  o_resp_mem_wr_strb,
  input  wire        i_resp_mem_wr_done,
  input  wire        i_resp_mem_wr_err,

  //! --- the records of the saved state, read and written, with the same contract ----
  output wire        o_nvm_mem_req_valid,  //! read request, held until i_nvm_mem_req_ready
  input  wire        i_nvm_mem_req_ready,  //! the bridge accepts the request
  output wire [31:0] o_nvm_mem_req_addr,   //! lane address of the read, low three bits zero
  output wire [8:0]  o_nvm_mem_req_beats,  //! lanes in the burst: this master asks for one
  input  wire        i_nvm_mem_rsp_valid,  //! a response lane is present
  output wire        o_nvm_mem_rsp_ready,  //! the backend takes the lane: REAL backpressure
  input  wire [63:0] i_nvm_mem_rsp_data,   //! the lane read, big-endian as the contract above
  input  wire        i_nvm_mem_rsp_last,   //! final lane of the burst
  input  wire        i_nvm_mem_rsp_err,    //! the read failed: the record operation aborts
  output wire        o_nvm_mem_wr_valid,   //! write presented, held until i_nvm_mem_wr_ready
  input  wire        i_nvm_mem_wr_ready,   //! the bridge accepts the write
  output wire [31:0] o_nvm_mem_wr_addr,    //! lane address of the write, low three bits zero
  output wire [63:0] o_nvm_mem_wr_data,    //! the lane to write, big-endian as the contract above
  output wire [7:0]  o_nvm_mem_wr_strb,    //! lane enable, bit n for lane position n
  input  wire        i_nvm_mem_wr_done,    //! one-cycle commit pulse, in or after the ready cycle
  input  wire        i_nvm_mem_wr_err,     //! ...and the write failed: rides the done pulse

  //! --- clocks and resets; the resets are synchronous and active low -----------------
  //! the clock of every signal here that names no other
  input  wire axis_clk,
  input  wire        clk_audio_i,      //! 24.576 MHz for the DAC, the I2S input and the CRF
  //! the TDM bus's clock when the FPGA drives it, AUDIO_IF_CLK_HZ_P. It is not clk_audio_i, whose frequency
  //! the DAC, the I2S input and the servo rely on
  input  wire        clk_tdm_i,
  input  wire axis_resetn,
  //! the clock of the PHC and of pps_o. The SoC connects axis_clk's clock here too
  input  wire gtx_clk,
  input  wire gtx_resetn,

  // --- the registers, for the CPU: AXI4-Lite, byte addresses ---------------------
  input  wire [15:0] s_axi_awaddr,
  input  wire        s_axi_awvalid,
  output wire        s_axi_awready,
  input  wire [31:0] s_axi_wdata,
  input  wire [3:0]  s_axi_wstrb,
  input  wire        s_axi_wvalid,
  output wire        s_axi_wready,
  output wire [1:0]  s_axi_bresp,
  output wire        s_axi_bvalid,
  input  wire        s_axi_bready,
  input  wire [15:0] s_axi_araddr,
  input  wire        s_axi_arvalid,
  output wire        s_axi_arready,
  output wire [31:0] s_axi_rdata,
  output wire [1:0]  s_axi_rresp,
  output wire        s_axi_rvalid,
  input  wire        s_axi_rready,

  // --- the I2S audio input; the FPGA drives its clocks -----------------------------
  output wire                     i2s_mclk_o,
  output wire                     i2s_sclk_o,
  output wire                     i2s_lrck_o,
  input  wire                     i2s_sdout_i,
  // --- the TDM bus -----------------------------------------------------------------
  // A port cannot change its direction, so both sets of clock pins exist. The inputs are read when the codec
  // drives the bus; the outputs are 0 then.
  input  wire                     tdm_bclk_i,     //! SLAVE role: bit clock in
  input  wire                     tdm_fsync_i,    //! SLAVE role: frame sync in
  output wire                     tdm_bclk_o,     //! MASTER role: generated bit clock
  output wire                     tdm_fsync_o,    //! MASTER role: generated frame sync (1-bclk pulse)
  //! test point: toggles at every media tick, so 24 kHz at 48 kHz. Beside tdm_fsync_o it shows how the media
  //! grid stands to the audio clock
  output wire                     media_lrclk_o,
  //! one rising edge at each second of the PHC, to compare the device's time with a reference outside (#260).
  //! 0 without PPS_P
  output wire                     pps_o,
  output wire                     tdm_mclk_o,     //! MASTER role with AUDIO_IF_I2S_PAIR_P: the codec's master clock, half of clk_tdm_i. Without the I2S pair that clock is on i2s_mclk_o
  output wire                     tdm_dout_o,     //! the played TDM slots
  input  wire                     tdm_data_i,
  // --- the I2S audio output, to the DAC ----------------------------------------------
  output wire                     i2s_dac_mclk_o,
  output wire                     i2s_dac_sclk_o,
  output wire                     i2s_dac_lrck_o,
  output wire                     i2s_dac_sdin_o,

  // --- frames to the MAC ---------------------------------------------------------------
  output wire [TDATA_WIDTH-1:0]   m_axis_mac_tx_tdata,
  output wire [TDATA_WIDTH/8-1:0] m_axis_mac_tx_tkeep,
  output wire                     m_axis_mac_tx_tvalid,
  output wire                     m_axis_mac_tx_tlast,
  input  wire                     m_axis_mac_tx_tready,

  // --- frames from the MAC -------------------------------------------------------------
  input  wire [TDATA_WIDTH-1:0]   s_axis_mac_rx_tdata,
  input  wire [TDATA_WIDTH/8-1:0] s_axis_mac_rx_tkeep,
  input  wire                     s_axis_mac_rx_tvalid,
  input  wire                     s_axis_mac_rx_tlast,
  output wire                     s_axis_mac_rx_tready,

  // --- settings for the MAC and the PHY ------------------------------------------------
  output wire        o_mac_tx_en,
  output wire        o_mac_rx_en,
  output wire        o_mac_promisc,
  output wire        o_mac_allmulti,
  output wire        o_mac_is_1g,
  output wire [7:0]  o_mac_ifg,
  output wire [47:0] o_mac_addr,
  output wire [63:0] o_mc_hash,
  output wire        o_phy_reset_n,

  // --- what the MAC and the PHY report ----------------------------------------------------
  input  wire [1:0]  i_mac_speed,
  input  wire        i_link_up,
  input  wire        i_mac_mii,           //! applied MAC clock selection (sys domain)
  input  wire        i_mac_mode_request,  //! synchronized AX7101 clock-change request
  output wire        o_mac_mode_grant,    //! both resets held for the requesting MAC
  input  wire        i_mac_tx_discard,    //! consuming the suffix of a flushed TX frame
  //! the crossing into the MAC is in reset, so it loses every frame it takes. It is released two clocks after
  //! o_mac_reinit falls
  input  wire        i_mac_tx_xing_rst,
  output wire        o_mac_reinit,     //! reset of the MAC's side in this clock: the link guard's, or LINK_CTRL[1]
  output wire        o_eth_rst,        //! reset of the MAC's Ethernet side; the SoC takes it into those clocks. Ends before o_mac_reinit
  output wire        o_eth_guard,      //! ETH_GUARD (0x7D8). The SoC takes it in and does nothing with it yet (#797)
  input  wire        i_full_duplex,    //! the link is full duplex
  //! an AECP REBOOT (#787, docs/design/REBOOT_RESET.md): 1 holds the PHY in reset, from when the saved state is
  //! written and the last frame has left, or their time is up, until the FPGA has loaded itself again
  output wire        o_reboot_phy_hold,
  output wire        o_icap_csib,      //! ICAPE2 CSIB, active low
  output wire [31:0] o_icap_i,         //! ICAPE2 I, bits of each byte reversed
  //! in no clock of this module: flips at the last octet of each frame that the MAC gives the PHY. Without a
  //! MAC tie it to 0; a REBOOT may then wait its full time
  input  wire        i_ethtxend_tgl,
  //! with CTRL_SPLIT_P = 1: the firmware asks for the REBOOT, a level until the FPGA loads itself again.
  //! Otherwise the protocol processor asks and this input is not read; tie it to 0
  input  wire        i_reboot_req,
  //! in no clock of this module: toggles from the Ethernet clocks, by which the link guard sees that they run.
  //! Without a PHY a fixed level will do, with the guard switched off by LINK_CTRL[2]
  input  wire        i_ethrx_tgl,
  input  wire        i_ethtx_tgl,
  input  wire        i_ethact_tgl,
  //! what KL_gptp_gmii_launch saw at the MAC's transmit output (#360): a record for each frame, and an echo
  //! after a reset. Without a MAC tie them to 0; gPTP then has no transmit times, and its counters show it
  input  wire        i_gptp_txrec_valid,
  input  wire        i_gptp_txrec_kind,     //! 0 = frame, 1 = echo
  input  wire [11:0] i_gptp_txrec_oidx,  //! observer position of this frame
  input  wire  [3:0] i_gptp_txrec_gen,   //! generation the observer adopted
  input  wire  [3:0] i_gptp_txrec_type,  //! messageType read off the wire
  input  wire [15:0] i_gptp_txrec_seq,   //! sequenceId read off the wire
  input  wire  [7:0] i_gptp_txrec_delta, //! measured cycle distance
  input  wire        i_gptp_txrec_abort, //! no measurement in this record
  //! the generation that the gPTP plane offers this observer. The acknowledge says only that it arrived; the
  //! observer's answer is its echo
  output wire        o_gptp_txseal_req,
  output wire  [3:0] o_gptp_txseal_gen,
  input  wire        i_gptp_txseal_ack,
  //! pulses from the MAC, one bit for each event of ethernet_events_t. The bits of the two good-frame events
  //! are not read, because the datapath counts those frames itself. Without such a MAC tie them to 0
  input  wire [_ETH_EVENT_COUNTER-1:0] i_mac_events,
  //! 1 for each event that has a source in this build (STATS_CAP, 0x204). The counter of another one reads 0
  //! and says nothing. The two good-frame events always count as present
  input  wire [_ETH_EVENT_COUNTER-1:0] i_mac_events_cap,

  //! milan_csr's interrupt, a level
  output wire        o_irq_csr,

  //! for the LED of AECP IDENTIFY. Always 0 today: nothing connects the processor's value to it yet
  output wire        o_identify,

  // --- the MMCM of the audio clock, for KL_mmcm_drp_servo -----------------------------------
  // i_ps_clk is the MMCM's PSCLK; the DRP port is in this module's clock. The servo works while a received
  // stream is the clock source (#74, #629). Without an MMCM: i_ps_clk = axis_clk, i_mmcm_locked = 1, and 0
  // on the other inputs.
  input  wire        i_ps_clk,
  output wire [6:0]  o_mmcm_drp_addr,
  output wire        o_mmcm_drp_en,
  output wire        o_mmcm_drp_we,
  output wire [15:0] o_mmcm_drp_di,
  input  wire [15:0] i_mmcm_drp_do,
  input  wire        i_mmcm_drp_rdy,
  output wire        o_mmcm_rst,
  input  wire        i_mmcm_locked,
  output wire        o_mmcm_ps_en,
  output wire        o_mmcm_ps_incdec,
  input  wire        i_mmcm_ps_done,
  // --- the control protocols in firmware, CTRL_SPLIT_P = 1 (#665) ------------------------------
  // Control frames cross between the mailbox's clock and this one in two FIFOs, its other signals in KL_mbx_cdc.
  // "Contract" is sw/mailbox/mailbox.yaml, explained in docs/design/MAILBOX_SPLIT.md. A bus for sources or sinks
  // has CTRL_ENTRIES_P places; the first ACMP_SRC_C or ACMP_SINKS_C are used.
  //! received control frames, one octet a beat, without the FCS; held until i_ctl_rx_ready
  output wire        o_ctl_rx_valid,
  output wire [7:0]  o_ctl_rx_data,
  output wire        o_ctl_rx_last,
  input  wire        i_ctl_rx_ready,
  //! control frames to send, one octet a beat
  input  wire        i_ctl_tx_valid,
  input  wire [7:0]  i_ctl_tx_data,
  input  wire        i_ctl_tx_last,
  output wire        o_ctl_tx_ready,
  //! for the mailbox's LINK and GM events; a new grandmaster by IEEE 802.1AS-2011 clause 10
  output wire        o_ctl_link_up,
  output wire        o_ctl_gm_change_p,
  output wire [63:0] o_ctl_gm_id,
  output wire [7:0]  o_ctl_gptp_domain,
  //! what the firmware publishes (contract 2.2 and 2.4), always whole
  input  wire [CTRL_ENTRIES_P-1:0]    i_ctl_pub_da_gate,     //! DA_GATE.OPEN per source
  input  wire [CTRL_ENTRIES_P-1:0]    i_ctl_pub_licence,     //! LICENCE.ACTIVE per source
  input  wire [CTRL_ENTRIES_P-1:0]    i_ctl_pub_talker_decl, //! TALKER_DECL.DECLARED per source
  input  wire [CTRL_ENTRIES_P*64-1:0] i_ctl_pub_src_sid,     //! SRC_SID per source
  input  wire [31:0]                  i_ctl_pub_idle_slope_bps, //! IDLE_SLOPE.BPS
  input  wire [11:0]                  i_ctl_pub_dom_vid,     //! SR_DOMAIN.VID
  input  wire [2:0]                   i_ctl_pub_dom_prio,    //! SR_DOMAIN.PRIORITY
  input  wire                         i_ctl_pub_dom_adopted, //! SR_DOMAIN.ADOPTED
  input  wire [CTRL_ENTRIES_P-1:0]    i_ctl_pub_bound,       //! BINDING.BOUND per sink
  input  wire [CTRL_ENTRIES_P-1:0]    i_ctl_pub_sid_valid,   //! BINDING.SID_VALID per sink
  input  wire [CTRL_ENTRIES_P-1:0]    i_ctl_pub_started,     //! BINDING.STARTED per sink
  input  wire [CTRL_ENTRIES_P*64-1:0] i_ctl_pub_sid,         //! SID per sink, read only while SID_VALID
  //! the settings (contract 2.3), each from the last commit. F_CTRL.READY has no port: nothing here needs it
  input  wire [15:0]                  i_ctl_cur_config,      //! F_ENTITY.CUR_CONFIG
  input  wire [7:0]                   i_ctl_identify,        //! F_ENTITY.IDENTIFY
  input  wire [15:0]                  i_ctl_clk_src_index,   //! F_CLOCK.SOURCE_INDEX
  input  wire                         i_ctl_lock_held,       //! F_AECP.LOCK_HELD
  input  wire                         i_ctl_dyn_dirty,       //! F_AECP.DYN_DIRTY
  input  wire [CTRL_ENTRIES_P*32-1:0] i_ctl_pt_offset_ns,    //! F_PT_OFFSET.NS per source
  input  wire [CTRL_ENTRIES_P-1:0]    i_ctl_pt_offset_v,     //! F_SRC_VALID.PT_OFFSET per source
  input  wire [CTRL_ENTRIES_P*64-1:0] i_ctl_fmt_out,         //! F_FMT_OUT per source
  input  wire [CTRL_ENTRIES_P-1:0]    i_ctl_fmt_out_v,       //! F_SRC_VALID.FMT_OUT per source
  input  wire [CTRL_ENTRIES_P*64-1:0] i_ctl_fmt_in,          //! F_FMT_IN per sink
  input  wire [CTRL_ENTRIES_P-1:0]    i_ctl_fmt_in_v,        //! F_SNK_VALID.FMT_IN per sink
  //! F_RESTORE and F_NVM: the state of the saved-state store, for software and for the REBOOT
  input  wire [5:0]                   i_ctl_restore,         //! {RB, CLOSED, BLANK, FAIL, DONE, BUSY}
  input  wire [2:0]                   i_ctl_rs_cause,        //! F_RESTORE.RS_CAUSE
  input  wire [1:0]                   i_ctl_restore_cause,   //! F_RESTORE.CAUSE
  input  wire [5:0]                   i_ctl_nvm,             //! {IMG_VALID, PEND, STALE, DIRTY, ALARM, BACKED}
  input  wire [3:0]                   i_ctl_nvm_verdict,     //! F_NVM.VERDICT
  // --- four windows, each a request and its answer (contract, class R) ------------------------
  // The request and all that belongs to it hold until the answer, which is valid while wait is low.
  input  wire        i_ctl_ctr_req,                          //! GET_COUNTERS
  //! the descriptor and which counter; then the answer
  input  wire [15:0] i_ctl_ctr_type,
  input  wire [15:0] i_ctl_ctr_index,
  input  wire [5:0]  i_ctl_ctr_word,
  output wire [31:0] o_ctl_ctr_data,
  output wire        o_ctl_ctr_wait,
  input  wire        i_ctl_amap_req,                         //! GET_AUDIO_MAP
  //! the descriptor, the map, what is asked and which record; then the answer
  input  wire [15:0] i_ctl_amap_type,
  input  wire [15:0] i_ctl_amap_index,
  input  wire [15:0] i_ctl_amap_map_index,
  input  wire [1:0]  i_ctl_amap_sel,
  input  wire [7:0]  i_ctl_amap_rec,
  output wire [63:0] o_ctl_amap_data,
  output wire        o_ctl_amap_wait,
  input  wire        i_ctl_edit_req,                         //! ADD/REMOVE_AUDIO_MAPPINGS, a beat
  //! the beat's phase, 1 to remove, the descriptor, the number of records, this record and its value. They are
  //! there one clock before the request, because the record's capture source passes a register (#927); then
  //! the answer
  input  wire [2:0]  i_ctl_edit_phase,
  input  wire        i_ctl_edit_remove,
  input  wire [15:0] i_ctl_edit_type,
  input  wire [15:0] i_ctl_edit_index,
  input  wire [15:0] i_ctl_edit_count,
  input  wire [7:0]  i_ctl_edit_rec,
  input  wire [63:0] i_ctl_edit_record,
  input  wire [63:0] i_ctl_edit_value,
  output wire [63:0] o_ctl_edit_data,
  output wire        o_ctl_edit_wait,
  input  wire        i_ctl_gsi_req,                          //! GET_STREAM_INFO, GET_AVB_INFO, GET_AS_PATH
  //! what is asked, the descriptor, which part, which entry and the property; then the answer
  input  wire [1:0]  i_ctl_gsi_kind,
  input  wire [15:0] i_ctl_gsi_type,
  input  wire [15:0] i_ctl_gsi_index,
  input  wire [3:0]  i_ctl_gsi_sel,
  input  wire [7:0]  i_ctl_gsi_ord,
  input  wire [63:0] i_ctl_gsi_prop,
  output wire [63:0] o_ctl_gsi_data,
  output wire        o_ctl_gsi_wait,
  // --- events for the firmware (contract, class E) -----------------------------------------------
  //! a descriptor with a changed counter (Milan v1.2 Table 5.22), one a cycle while any waits; then three
  //! pulses: AVB information, AS path, audio map
  output wire        o_ctl_ctr_chg_valid,
  output wire [15:0] o_ctl_ctr_chg_type,
  output wire [15:0] o_ctl_ctr_chg_index,
  output wire        o_ctl_avb_chg_p,
  output wire        o_ctl_asp_chg_p,
  output wire        o_ctl_amap_wr_p
);

  // ---- the streams to and from the MAC, and behind the receive filter ----
  axi_stream_if #(.TDATA_WIDTH_P(TDATA_WIDTH)) tx_axis_to_mac();
  axi_stream_if #(.TDATA_WIDTH_P(TDATA_WIDTH)) rx_axis_from_mac();
  axi_stream_if #(.TDATA_WIDTH_P(TDATA_WIDTH)) rx_axis_fabric();

  //! There is no 802.1Q classifier, no queue and no CBS shaper here (#259): each source joins the transmit path in the
  //! arbiters below. The registers that set these up, CLS_* (0x300) and CBS_* (0x400), do nothing, and neither do
  //! PTP_INGRESS_LAT and PTP_EGRESS_LAT (0x540, 0x544).

  //! KL_tone_gen and KL_i2s_playback still have this parameter and do not use it
  localparam int MCLK_DIV_LOG2_C = $clog2(MILAN_CLK_FREQ_HZ / 12_500_000);

  //! priority of SR class A until the processor takes over the one of the bridge, pp_cd_srp_class_a_prio_w (IEEE
  //! 802.1Q-2018 34.5, Milan v1.2 4.2.7.2)
  localparam logic [2:0] SR_CLASS_A_PRIO_C = 3'd3;
  //! ---- the media clock source (#74, #629) ----
  //! The processor stores the CLOCK_SOURCE index of a SET_CLOCK_SOURCE. Only media_clk_resolve, below, looks it up in
  //! this shape's tables, and all readers use its registered result:
  //!   media_clk_src_r     the index
  //!   crf_clk_selected_r  the clock follows the CRF stream
  //!   aaf_clk_selected_r  the clock follows the stream of an AAF listener; aaf_follow_idx_r says which
  //!   follow_sel_r        one of these two
  //!   int_clk_selected_r  the clock runs free: INTERNAL
  wire [15:0] pp_aecp_clk_src_index_w /* verilator public_flat_rd */;
  logic        crf_clk_selected_r /* verilator public_flat_rd */;
  logic [15:0] media_clk_src_r    /* verilator public_flat_rd */;
  logic        aaf_clk_selected_r /* verilator public_flat_rd */;
  logic        follow_sel_r       /* verilator public_flat_rd */;
  logic        int_clk_selected_r /* verilator public_flat_rd */;
  //! The station MAC with its first wire byte at [47:40], as the engines here want it; the register has that byte at
  //! [7:0]. cfg_mac_addr is declared here because Vivado asks for the declaration before the first reader (#193).
  wire [47:0] cfg_mac_addr;
  wire [47:0] station_mac_be_w = {cfg_mac_addr[7:0],   cfg_mac_addr[15:8],
                                  cfg_mac_addr[23:16], cfg_mac_addr[31:24],
                                  cfg_mac_addr[39:32], cfg_mac_addr[47:40]};
  //! 1 once the firmware has written both halves of the station MAC since the reset (#839). Until then the four sources
  //! that send from this address start no frame: the processor, MAAP, the AAF talkers and the CRF talker. The gate is
  //! at the sources and not at the MAC, so that no arbiter sees a frame that waits. It stays 1 until the reset, so it
  //! cuts no frame.
  wire tx_sa_ok_w;
  //! the handshakes of the four sources, ahead of the gate
  wire pp_txs_tvalid_w,   pp_txs_tready_w;
  wire maap_txs_tvalid_w, maap_txs_tready_w;
  wire aaf_txs_tvalid_w,  aaf_txs_tready_w;
  wire crft_txs_tvalid_w, crft_txs_tready_w;

  //! The test tone for the I2S front end. A tone has to step with the clock that samples it, or samples repeat or drop,
  //! so there are two: this one steps with clk_audio_i / 512, the I2S sample rate.
  KL_tone_gen #(.MCLK_DIV_LOG2(MCLK_DIV_LOG2_C)) tone_gen (
    .clk_i (clk_audio_i), .rst_n (axis_resetn), .adv_i (1'b1),
    .enable_i (cfg_tone_enable), .att_i (cfg_tone_att), .smp_o (tone_smp)
  );

  //! The 48 kHz strobe. Both channel maps and the tone for the capture map step with it: a second divider would drift,
  //! and samples would repeat or drop. It runs free or follows the servo (KL_media_nco). Public: a bench counts it,
  //! since no register shows its rate.
  wire        media_tick_p /* verilator public_flat_rd */;
  //! the phase of the strobe, only for benches: a change of the trim shows here in the next clock, and in the strobe
  //! much later
  wire [15:0] media_tick_phase_w /* verilator public_flat_rd */;

  //! the servo's correction of the strobe, driven far below. Public, because no register shows it
  wire signed [15:0] mnco_servo_trim_w /* verilator public_flat_rd */;
  wire               mnco_servo_en_w   /* verilator public_flat_rd */;

  //! test point: a square wave of half the sample rate, easier to count than a pulse of one clock
  logic media_lrclk_r;
  always_ff @(posedge axis_clk) begin : media_lrclk_tp
    if (!axis_resetn)        media_lrclk_r <= 1'b0;
    else if (media_tick_p)   media_lrclk_r <= ~media_lrclk_r;
  end : media_lrclk_tp
  assign media_lrclk_o = media_lrclk_r;

  KL_media_nco #(
    .CLK_FREQ_HZ_P (MILAN_CLK_FREQ_HZ),
    .FS_HZ_P       (48_000),
    .TRIMW_P       (18)
  ) media_nco (
    .clk_i        (axis_clk),
    .rst_n        (axis_resetn),
    //! not used: the strobe follows the servo or runs free
    .trim_i       (18'sd0),
    .servo_trim_i (mnco_servo_trim_w),
    .servo_en_i   (mnco_servo_en_w),
    .tick_o       (media_tick_p),
    .phase_o      (media_tick_phase_w)
  );

  //! The tone for the capture map, stepped by the strobe with which the map reads it. TONE_CTRL (0x6DC) sets both
  //! tones.
  KL_tone_gen #(.MCLK_DIV_LOG2(MCLK_DIV_LOG2_C), .USE_EXT_ADV_P(1'b1))
  tone_gen_media (
    .clk_i (axis_clk), .rst_n (axis_resetn), .adv_i (media_tick_p),
    .enable_i (cfg_tone_enable), .att_i (cfg_tone_att),
    .smp_o (tone_smp_media)
  );

  //! one captured pair of samples and its slot, from the front end
  wire        aafcap_pv_w;
  wire [3:0]  aafcap_slot_w;
  wire [23:0] aafcap_l_w, aafcap_r_w;

  // ---- does the front end feed as many pairs as a talker sends? ----
  //! A talker with C channels needs C / 2 pair slots. The I2S front end feeds slot 0, a TDM one with S slots feeds 0 to
  //! S / 2 - 1, and both together feed one more. KL_pair_zero_fill sends silence for a slot without a source;
  //! scripts/check_wire_accountability.py reports those. One format string each: $error takes every later argument as a
  //! value.
  //! pairs that the front end feeds
  localparam int AIF_PAIRS_C = (AUDIO_IF_SLOTS_P == 0)
                             ? 1
                             : AUDIO_IF_SLOTS_P / 2 +
                               ((AUDIO_IF_I2S_PAIR_P != 0) ? 1 : 0);
  localparam int WIRE_PAIRS_NEEDED_C = TALKER_WIRE_CHANS_P / 2;
  if (AUDIO_IF_I2S_PAIR_P != 0 &&
      (AUDIO_IF_MASTER_P == 0 || AUDIO_IF_SLOTS_P == 0))
    $error("milan_datapath: AUDIO_IF_I2S_PAIR_P=1 blends the stereo I2S front-end beside a TDM MASTER (HANDOVER 8.3b). With AUDIO_IF_MASTER_P=%0d / AUDIO_IF_SLOTS_P=%0d there is no master to blend with: a SLAVE shares the i2s mclk pin and the plain I2S build already IS the I2S front-end.",
           AUDIO_IF_MASTER_P, AUDIO_IF_SLOTS_P);
  else if (TALKER_WIRE_CHANS_P < 2 || TALKER_WIRE_CHANS_P > 8 ||
      (TALKER_WIRE_CHANS_P % 2) != 0)
    $error("milan_datapath: TALKER_WIRE_CHANS_P=%0d is not an even 2..8. It is the channels_per_frame the framer emits (IEEE 1722-2016 7.3.3) and the pair stream is 2-channel-granular.",
           TALKER_WIRE_CHANS_P);
  else if (WIRE_PAIRS_NEEDED_C > AIF_PAIRS_C)
    $error("milan_datapath: the fabric cannot emit what this build declares. TALKER_WIRE_CHANS_P=%0d needs %0d fed pair slots per talker and the capture front-end selected by AUDIO_IF_SLOTS_P=%0d supplies %0d in total. Raise the framer per docs/ENDSTATION_BUILDER.md section 3. Do NOT lower the entity's declared format, which was tried on 2026-07-27 (dade536) and reverted (e103d8e): it makes an 8x8 board advertise itself as stereo forever.",
           TALKER_WIRE_CHANS_P, WIRE_PAIRS_NEEDED_C, AUDIO_IF_SLOTS_P,
           AIF_PAIRS_C);

  // ---- can the TDM master make its bit clock? ----
  //! bit clock = slots x bits x sample rate, and clk_tdm_i has to be 2 * AIF_BCLK_HALF_C times that. With any other
  //! clock the bus would run at a wrong sample rate, and listeners would drop the frames for their timestamps. At 48
  //! kHz and 32 bits, TDM8 needs 24.576 MHz, TDM16 49.152 MHz and TDM32 98.304 MHz.
  localparam int AIF_WORD_BITS_C = AUDIO_IF_WORD_BITS_P; //! bclks per TDM slot
  localparam int AIF_BCLK_HZ_C   = AUDIO_IF_SLOTS_P * AIF_WORD_BITS_C *
                                   AUDIO_IF_FS_HZ_P;
  //! 1 without a TDM bus, so that nothing is divided by 0
  localparam int AIF_BCLK_HALF_C = (AIF_BCLK_HZ_C <= 0) ? 1
                                 : AUDIO_IF_CLK_HZ_P / (2 * AIF_BCLK_HZ_C);
  if (AUDIO_IF_MASTER_P != 0 && AUDIO_IF_SLOTS_P == 0)
    $error("milan_datapath: AUDIO_IF_MASTER_P=1 with AUDIO_IF_SLOTS_P=0 asks for a TDM bus master on a build whose capture front-end is the stereo I2S one (KL_aaf_capture_i2s, which is already its own I2S clock master). Select a TDM slot count or leave the master off.");
  else if (AUDIO_IF_MASTER_P != 0 &&
           (AIF_BCLK_HALF_C < 1 ||
            AUDIO_IF_CLK_HZ_P != 2 * AIF_BCLK_HALF_C * AIF_BCLK_HZ_C))
    $error("milan_datapath: the TDM MASTER cannot generate the bus this build declares. AUDIO_IF_SLOTS_P=%0d x %0d-bit slots at AUDIO_IF_FS_HZ_P=%0d Hz needs a %0d Hz bit clock, so clk_tdm_i must be an exact even multiple of it, and AUDIO_IF_CLK_HZ_P=%0d is not (nearest half-period divider %0d). Give the master its own MMCM output at 2 x the bit clock (sw/litex/milan_soc.py _CRG audio_tdm_hz) - do NOT re-rate clk_audio_i, which is 24.576 MHz by contract for KL_i2s_playback and KL_mmcm_drp_servo.",
           AUDIO_IF_SLOTS_P, AIF_WORD_BITS_C, AUDIO_IF_FS_HZ_P, AIF_BCLK_HZ_C,
           AUDIO_IF_CLK_HZ_P, AIF_BCLK_HALF_C);

  // ---- the keys of the render map (#447) ----
  //! 0 and 1 are the I2S pair, 2 to 9 the slots 0 to 7 of the TDM lane (docs/CHANNEL_MAP_64.md).
  //! sw/builder/test_builder.py compares these numbers with the ones that make the entity model.
  localparam int CHMAP_RPHYS_I2S_BASE_C = 0;
  localparam int CHMAP_RPHYS_I2S_N_C    = 2;
  localparam int CHMAP_RPHYS_TDM_BASE_C = CHMAP_RPHYS_I2S_BASE_C +
                                          CHMAP_RPHYS_I2S_N_C;
  localparam int CHMAP_RPHYS_TDM_N_C    = 8;
  localparam int CHMAP_PHYS_C = CHMAP_RPHYS_TDM_BASE_C + CHMAP_RPHYS_TDM_N_C;

  // ---- can this build have the render lane that it declares (#447)? ----
  //! The lane shares the TDM bus of the front end, so there has to be one, and at least as wide. It cannot be wider
  //! than the TDM keys of the render map. On a slave bus it is exactly as wide as the bus, because the slave serializer
  //! takes its bank for the whole frame. On a master bus it may be narrower; the other slots carry 0 (#584).
  if (AUDIO_IF_RENDER_SLOTS_P < 0)
    $error("milan_datapath: AUDIO_IF_RENDER_SLOTS_P=%0d is negative. It is a slot COUNT (0 prunes the render lane).",
           AUDIO_IF_RENDER_SLOTS_P);
  else if (AUDIO_IF_RENDER_SLOTS_P > 0 && AUDIO_IF_SLOTS_P == 0)
    $error("milan_datapath: AUDIO_IF_RENDER_SLOTS_P=%0d asks for a TDM render lane on a build whose audio interface is the stereo I2S one (AUDIO_IF_SLOTS_P=0). The render lane serializes TDM slots of the bus the capture front-end frames; select a TDM slot count or leave the render lane pruned.",
           AUDIO_IF_RENDER_SLOTS_P);
  else if (AUDIO_IF_RENDER_SLOTS_P > AUDIO_IF_SLOTS_P)
    $error("milan_datapath: AUDIO_IF_RENDER_SLOTS_P=%0d exceeds AUDIO_IF_SLOTS_P=%0d. Both directions ride ONE frame of AUDIO_IF_SLOTS_P slots, so the render lane cannot be wider than it.",
           AUDIO_IF_RENDER_SLOTS_P, AUDIO_IF_SLOTS_P);
  else if (AUDIO_IF_RENDER_SLOTS_P > CHMAP_RPHYS_TDM_N_C)
    $error("milan_datapath: AUDIO_IF_RENDER_SLOTS_P=%0d exceeds the render crossbar's TDM key lane CHMAP_RPHYS_TDM_N_C=%0d (keys %0d..%0d). A wider lane is refused rather than silently truncated onto the DAC keys.",
           AUDIO_IF_RENDER_SLOTS_P, CHMAP_RPHYS_TDM_N_C,
           CHMAP_RPHYS_TDM_BASE_C,
           CHMAP_RPHYS_TDM_BASE_C + CHMAP_RPHYS_TDM_N_C - 1);
  else if (AUDIO_IF_RENDER_SLOTS_P > 0 && AUDIO_IF_MASTER_P == 0 &&
           AUDIO_IF_RENDER_SLOTS_P < AUDIO_IF_SLOTS_P)
    $error("milan_datapath: AUDIO_IF_RENDER_SLOTS_P=%0d is NARROWER than AUDIO_IF_SLOTS_P=%0d on a codec-driven (slave) bus. The slave render serializer frames its bank as the whole bus frame, so a SLAVE render lane is the FULL bus width: declare AUDIO_IF_RENDER_SLOTS_P=%0d, or 0 to prune the lane. Only a MASTER lane (BUS_SLOTS_P) may be narrower.",
           AUDIO_IF_RENDER_SLOTS_P, AUDIO_IF_SLOTS_P, AUDIO_IF_SLOTS_P);

  //! the timing of the bus, from the TDM master's capture half for its render half (#447); 0 without a TDM master
  localparam int AIF_FPOS_W_C = (AUDIO_IF_SLOTS_P <= 0) ? 1
                              : $clog2(AUDIO_IF_SLOTS_P * AIF_WORD_BITS_C);
  wire                    aifm_bclk_rise_w;
  wire                    aifm_bclk_fall_w;
  wire [AIF_FPOS_W_C-1:0] aifm_frame_pos_w;

  //! The front end: I2S master, TDM master, both, or TDM slave, all with the same pair outputs. The TDM slave runs on
  //! the bus's bit clock. The master makes that clock as a signal in clk_tdm_i, so it is a module of its own.
  generate if (AUDIO_IF_SLOTS_P == 0) begin : g_aif_i2s
    KL_aaf_capture_i2s aaf_capture (
      .clk_i (axis_clk), .rst_n (axis_resetn),
      .clk_audio_i (clk_audio_i),
      .tone_en_i (cfg_tone_enable), .tone_smp_i (tone_smp),
      .i2s_mclk_o (i2s_mclk_o), .i2s_sclk_o (i2s_sclk_o),
      .i2s_lrck_o (i2s_lrck_o), .i2s_sdout_i (i2s_sdout_i),
      .pair_valid_o (aafcap_pv_w), .pair_slot_o (aafcap_slot_w),
      .pair_l_o (aafcap_l_w), .pair_r_o (aafcap_r_w),
      .pairs_captured_o (aaf_pairs_w)
    );
    //! no TDM bus
    assign tdm_bclk_o  = 1'b0;
    assign tdm_fsync_o = 1'b0;
    assign tdm_mclk_o  = 1'b0;
    assign aifm_bclk_rise_w = 1'b0;
    assign aifm_bclk_fall_w = 1'b0;
    assign aifm_frame_pos_w = '0;
  end else if (AUDIO_IF_MASTER_P != 0) begin : g_aif_tdm_master
    //! TDM master: this device drives the bit clock and the frame sync
    if (AUDIO_IF_I2S_PAIR_P == 0) begin : g_solo
    KL_tdm_capture_master #(
      .SLOTS_P      (AUDIO_IF_SLOTS_P),
      .WORD_BITS_P  (AIF_WORD_BITS_C),
      .BCLK_HALF_P  (AIF_BCLK_HALF_C),
      .DATA_DELAY_P (1'b1)
    ) aaf_capture (
      .clk_i (axis_clk), .rst_n (axis_resetn),
      .clk_audio_i (clk_tdm_i),
      .tdm_mclk_o (i2s_mclk_o), .tdm_bclk_o (tdm_bclk_o),
      .tdm_fsync_o (tdm_fsync_o), .tdm_data_i (tdm_data_i),
      //! for the render half
      .bclk_rise_o (aifm_bclk_rise_w), .bclk_fall_o (aifm_bclk_fall_w),
      .frame_pos_o (aifm_frame_pos_w),
      .pair_valid_o (aafcap_pv_w), .pair_slot_o (aafcap_slot_w),
      .pair_l_o (aafcap_l_w), .pair_r_o (aafcap_r_w),
      .pairs_captured_o (aaf_pairs_w)
    );
    assign i2s_sclk_o = 1'b0;
    assign i2s_lrck_o = 1'b0;
    //! the master clock leaves on i2s_mclk_o; tdm_mclk_o is for both front ends together
    assign tdm_mclk_o = 1'b0;
    end else begin : g_blend
    //! Both front ends (AUDIO_IF_I2S_PAIR_P): the I2S pair is slot 0 and the TDM pairs follow (KL_pair_blend). The I2S
    //! one keeps its pins, so the TDM master has its own pin for the master clock, tdm_mclk_o.
    wire        bl_i2s_pv_w;
    wire [23:0] bl_i2s_l_w, bl_i2s_r_w;
    wire        bl_tdm_pv_w;
    wire [3:0]  bl_tdm_slot_w;
    wire [23:0] bl_tdm_l_w, bl_tdm_r_w;
    KL_aaf_capture_i2s aaf_capture_i2s (
      .clk_i (axis_clk), .rst_n (axis_resetn),
      .clk_audio_i (clk_audio_i),
      .tone_en_i (cfg_tone_enable), .tone_smp_i (tone_smp),
      .i2s_mclk_o (i2s_mclk_o), .i2s_sclk_o (i2s_sclk_o),
      .i2s_lrck_o (i2s_lrck_o), .i2s_sdout_i (i2s_sdout_i),
      .pair_valid_o (bl_i2s_pv_w), .pair_slot_o (),
      .pair_l_o (bl_i2s_l_w), .pair_r_o (bl_i2s_r_w),
      .pairs_captured_o ()
    );
    KL_tdm_capture_master #(
      .SLOTS_P      (AUDIO_IF_SLOTS_P),
      .WORD_BITS_P  (AIF_WORD_BITS_C),
      .BCLK_HALF_P  (AIF_BCLK_HALF_C),
      .DATA_DELAY_P (1'b1)
    ) aaf_capture (
      .clk_i (axis_clk), .rst_n (axis_resetn),
      .clk_audio_i (clk_tdm_i),
      .tdm_mclk_o (tdm_mclk_o), .tdm_bclk_o (tdm_bclk_o),
      .tdm_fsync_o (tdm_fsync_o), .tdm_data_i (tdm_data_i),
      //! for the render half
      .bclk_rise_o (aifm_bclk_rise_w), .bclk_fall_o (aifm_bclk_fall_w),
      .frame_pos_o (aifm_frame_pos_w),
      .pair_valid_o (bl_tdm_pv_w), .pair_slot_o (bl_tdm_slot_w),
      .pair_l_o (bl_tdm_l_w), .pair_r_o (bl_tdm_r_w),
      .pairs_captured_o ()
    );
    KL_pair_blend #(.TDM_SLOTS_P (AUDIO_IF_SLOTS_P)) pair_blend (
      .clk_i (axis_clk), .rst_n (axis_resetn),
      .i2s_pair_valid_i (bl_i2s_pv_w),
      .i2s_pair_l_i (bl_i2s_l_w), .i2s_pair_r_i (bl_i2s_r_w),
      .tdm_pair_valid_i (bl_tdm_pv_w), .tdm_pair_slot_i (bl_tdm_slot_w),
      .tdm_pair_l_i (bl_tdm_l_w), .tdm_pair_r_i (bl_tdm_r_w),
      .pair_valid_o (aafcap_pv_w), .pair_slot_o (aafcap_slot_w),
      .pair_l_o (aafcap_l_w), .pair_r_o (aafcap_r_w),
      //! the pairs of both, for A_AAF_PAIRS
      .pairs_merged_o (aaf_pairs_w)
    );
    end
  end else begin : g_aif_tdm
    //! TDM slave: the codec drives the bit clock and the frame sync. The test tone does not reach this front end.
    KL_tdm_capture #(
      .SLOTS_P      (AUDIO_IF_SLOTS_P),
      .WORD_BITS_P  (AIF_WORD_BITS_C),
      .DATA_DELAY_P (1'b1)
    ) aaf_capture (
      .clk_i (axis_clk), .rst_n (axis_resetn),
      .clk_audio_i (clk_audio_i),
      .tdm_mclk_o (i2s_mclk_o), .tdm_bclk_i (tdm_bclk_i),
      .tdm_fsync_i (tdm_fsync_i), .tdm_data_i (tdm_data_i),
      .pair_valid_o (aafcap_pv_w), .pair_slot_o (aafcap_slot_w),
      .pair_l_o (aafcap_l_w), .pair_r_o (aafcap_r_w),
      .pairs_captured_o (aaf_pairs_w)
    );
    assign i2s_sclk_o  = 1'b0;
    assign i2s_lrck_o  = 1'b0;
    //! the codec drives the bus
    assign tdm_bclk_o  = 1'b0;
    assign tdm_fsync_o = 1'b0;
    assign tdm_mclk_o  = 1'b0;
    //! a slave render lane takes its timing from the bus
    assign aifm_bclk_rise_w = 1'b0;
    assign aifm_bclk_fall_w = 1'b0;
    assign aifm_frame_pos_w = '0;
  end endgenerate

  // ---- the capture map: which source each talker channel sends (docs/CHANNEL_MAP_64.md, section 4) ----
  //! cfg_chmap_enable = 0, the value after a reset, sends the front end's pairs as they come; 1 sends what the map
  //! says.
  wire        cmap_pv_w;
  wire [4:0]  cmap_slot_w;
  wire [23:0] cmap_l_w, cmap_r_w;

  //! A write to the capture map for a changed audio map. It goes before a write of the register window at 0x900. A key
  //! from N_STREAMS * 8 on is refused.
  wire        aecp_odmap_wr_p_w;
  wire [5:0]  aecp_odmap_wr_slot_w;
  wire [12:0] aecp_odmap_wr_word_w;
  logic       amap_edit_owr_p_r;
  logic [5:0] amap_edit_owr_slot_r;
  logic [12:0] amap_edit_owr_word_r;
  logic       amap_edit_txn_active_r;
  //! 1 from the reset until the maps have their boot values: the register window cannot write then (amap_boot_walk,
  //! #658)
  logic       amap_boot_busy_w;
  //! 1: AECP can change the maps of that side, inputs or outputs, in this build. Constants
  wire        aecp_dmap_dyn_w;
  wire        aecp_odmap_dyn_w;

  //! channels of a received stream, for both channel maps
  localparam int RX_WIRE_CHANS_C = 8;

  //! LOOPBACK_P = 1 adds a lane from the received streams back to the talkers, source 5 of the capture map. It is
  //! large, so it is off by default. The configuration's fabric.loopback_lane sets it and also what the entity model
  //! claims.
  localparam int LB_STREAMS_C = (LOOPBACK_P != 0) ? N_STREAMS : 1;
  localparam int LB_CH_C      = (LOOPBACK_P != 0) ? RX_WIRE_CHANS_C : 2;

  //! A copy of the received samples for that lane, driven at the depacketizer below. Public: the copy has no counter.
  wire [TDATA_WIDTH-1:0]  lb_tap_tdata_w;
  wire                    lb_tap_tvalid_w /* verilator public_flat_rd */;
  wire                    lb_tap_tlast_w  /* verilator public_flat_rd */;
  wire [3:0]              lb_tap_tuser_w  /* verilator public_flat_rd */;
  wire [LB_STREAMS_C*4-1:0] lb_tap_chans_w;
  //! samples repeated and samples dropped by that lane, for SLIP_LB (0x8D4). Public for benches
  wire [15:0] lb_dup_cnt_w  /* verilator public_flat_rd */;
  wire [15:0] lb_skip_cnt_w /* verilator public_flat_rd */;
  //! the same where TDM frames meet the 48 kHz strobe, for SLIP_TDM (0x8D8) (#74)
  wire [15:0] tdm_dup_cnt_w  /* verilator public_flat_rd */;
  wire [15:0] tdm_skip_cnt_w /* verilator public_flat_rd */;
  //! one pulse after the clock has settled: the queues of that lane go back to their middle fill (g_settle_recentre
  //! below, #645). Public: benches count it
  logic settle_recentre_p_r /* verilator public_flat_rd */;
  //! one status word for each listener (#443)
  wire [N_STREAMS*32-1:0] render_status_w;

  wire [N_STREAMS*8*13-1:0] cmap_flat_w;   //! the capture map, for the map edits and the stream face
  logic [N_STREAMS*8-1:0] amap_out_owner_v_r;
  logic [N_STREAMS*8*16-1:0] amap_out_owner_r;
  logic [N_STREAMS*8*16-1:0] amap_out_cluster_r;

  //! The capture map takes a TDM frame whole, when its last pair arrives (#617). The front end gives AIF_PAIRS_C pairs
  //! in a frame, pair 0 first, and the map keeps CMAP_TDM_SLOTS_C / 2 of them. With both front ends the I2S pair in
  //! slot 0 has a timing of its own, and each frame takes the newest one.
  localparam int CMAP_TDM_SLOTS_C       = 8;
  //! clocks between two slots of the map's walk; the talkers' walk time uses it too (TLK_WALK_CYC_C, #773)
  localparam int CMAP_GAP_CYC_C         = 24;
  localparam int CMAP_TDM_FRAME_PAIRS_C = (AIF_PAIRS_C < CMAP_TDM_SLOTS_C / 2)
                                        ? AIF_PAIRS_C : CMAP_TDM_SLOTS_C / 2;
  //! the slot whose pair ends a frame: 0 with both front ends, since the I2S pair comes last, else the last one kept
  //! (#632)
  localparam int CMAP_TDM_CLOSE_SLOT_C = KL_media_if_latency_pkg::close_slot(
      CMAP_TDM_FRAME_PAIRS_C, AUDIO_IF_I2S_PAIR_P);
  //! ns from the start of a frame to the moment at which this clock domain sees its last pair, for
  //! KL_media_domain_event (#632, #764). It is the time up to the last bit of that pair, then the write into the front
  //! end's FIFO and the read from it. Every front end here has a data delay of one bit. It writes one clock of
  //! clk_tdm_i after the last bit as a TDM master, one bit as a TDM slave, and five clocks of clk_audio_i (512 for a
  //! sample) on I2S.
  localparam bit     DOM_I2S_CLOSE_C  = KL_media_if_latency_pkg::close_is_i2s(
      AUDIO_IF_SLOTS_P, AUDIO_IF_I2S_PAIR_P);
  localparam int     DOM_CLOSE_PAIR_C = DOM_I2S_CLOSE_C ? 0
                                      : KL_media_if_latency_pkg::close_pair(CMAP_TDM_FRAME_PAIRS_C);
  //! an I2S frame is one pair of two words of 32 bits
  localparam int     DOM_WORD_BITS_C  = DOM_I2S_CLOSE_C ? 32 : AIF_WORD_BITS_C;
  localparam longint DOM_MARK_BITS_C  = KL_media_if_latency_pkg::pair_end_bits(
      DOM_CLOSE_PAIR_C, DOM_WORD_BITS_C, 1);
  localparam longint DOM_BIT_HZ_C = DOM_I2S_CLOSE_C ? 64'(64 * AUDIO_IF_FS_HZ_P)
                                                    : 64'(AIF_BCLK_HZ_C);
  localparam longint DOM_WR_HZ_C  = DOM_I2S_CLOSE_C ? 64'(512 * AUDIO_IF_FS_HZ_P)
                                  : (AUDIO_IF_MASTER_P != 0) ? 64'(AUDIO_IF_CLK_HZ_P)
                                                             : DOM_BIT_HZ_C;
  localparam longint DOM_WR_CYC_C = DOM_I2S_CLOSE_C ? 64'd5 : 64'd1;
  localparam int unsigned DOM_MARK_LAT_NS_C = 32'(KL_media_if_latency_pkg::mark_lat_ns(
      DOM_MARK_BITS_C, DOM_BIT_HZ_C, DOM_WR_HZ_C, DOM_WR_CYC_C, 64'(MILAN_CLK_FREQ_HZ)));
  //! the start of the frame that ends in this clock, and of the frame that the map's walk reads, which the map keeps
  //! with the frame: the talkers' time base (#632)
  wire [63:0] dom_mark_ns_w;
  wire [31+8*(INPUT_LOOPBACK_P != 0):0] cmap_walk_ns_w;
  wire input_loop_invalidate_w;
  localparam int INPUT_LOOP_FIRST_C = (N_STREAMS == 1) ? 8 : 1;
  localparam int INPUT_LOOP_CH_C = (N_STREAMS == 1) ? 8 : 63;

  KL_chan_map_capture #(
    .INPUT_LOOPBACK_P (INPUT_LOOPBACK_P),
    .N_SLOTS_P (N_STREAMS*4),
    .N_TDM_P   (CMAP_TDM_SLOTS_C),
    .GAP_CYC_P (CMAP_GAP_CYC_C),
    .TDM_FRAME_PAIRS_P (CMAP_TDM_FRAME_PAIRS_C),
    .TDM_CLOSE_SLOT_P  (CMAP_TDM_CLOSE_SLOT_C),
    //! the lane keeps every channel of every received stream, as the entity model declares; without it, the least that
    //! fits
    .N_LB_STREAMS_P (LB_STREAMS_C),
    .N_LB_CH_P      (LB_CH_C)
  ) chan_map_capture (
    .clk_i (axis_clk), .rst_n (axis_resetn),
    //! One key for each channel, N_STREAMS * 8 in all. The register's word is {en[15], src[14:12], half[8], idxh[7:4],
    //! idx[3:0]}.
    .map_wr_en_i   ((aecp_odmap_wr_p_w &&
                     32'(aecp_odmap_wr_slot_w) < N_STREAMS*8) ||
                    (!aecp_odmap_wr_p_w && !amap_edit_txn_active_r
                     && !amap_boot_busy_w && !aecp_locked
                     && cfg_chmap_wr_en &&
                     cfg_chmap_wr_side &&
                     32'(cfg_chmap_wr_addr) < N_STREAMS*8)),
    .map_wr_addr_i (aecp_odmap_wr_p_w
                    ? aecp_odmap_wr_slot_w[$clog2(N_STREAMS*8)-1:0]
                    : cfg_chmap_wr_addr[$clog2(N_STREAMS*8)-1:0]),
    .map_wr_data_i (aecp_odmap_wr_p_w
                    ? aecp_odmap_wr_word_w
                    : {cfg_chmap_wr_data[15], cfg_chmap_wr_data[8],
                       cfg_chmap_wr_data[14:12], cfg_chmap_wr_data[7:4],
                       cfg_chmap_wr_data[3:0]}),
    //! read back at 0x910 and 0x914; the request stands until map_rd_valid_o
    .map_rd_en_i   (cfg_chmap_rd_en && cfg_chmap_rd_side),
    .map_rd_addr_i (cfg_chmap_rd_addr[$clog2(N_STREAMS*8)-1:0]),
    .map_rd_data_o (cmap_rd_data_w), .map_rd_valid_o (cmap_rd_valid_w),
    .map_flat_o    (cmap_flat_w),
    .i2s_pair_valid_i (aafcap_pv_w),
    .i2s_l_i (aafcap_l_w), .i2s_r_i (aafcap_r_w),
    //! The front end's pairs go to both inputs. The I2S input keeps one pair, whatever its slot; the TDM input keeps
    //! one for each slot.
    .tdm_pair_valid_i (aafcap_pv_w), .tdm_pair_slot_i (aafcap_slot_w),
    .tdm_l_i (aafcap_l_w), .tdm_r_i (aafcap_r_w),
    .tdm_close_ns_i (dom_mark_ns_w[31:0]),
    //! steps with the strobe, as the map reads it
    .tone_smp_i (tone_smp_media),
    //! the copy of the received samples; this input never makes the depacketizer wait
    .lb_tdata_i ({{(INPUT_LOOPBACK_P != 0){24'(rq_tdata_w >> 64)}}, lb_tap_tdata_w}),
    .lb_tvalid_i (lb_tap_tvalid_w),
    .lb_tlast_i (lb_tap_tlast_w), .lb_tuser_i (lb_tap_tuser_w),
    .lb_wire_chans_i (lb_tap_chans_w),
    //! a stream whose binding ends loses its queued samples, so none is played later
    .lb_flush_i (strtbl_bind_fall_w[LB_STREAMS_C-1:0]),
    .lb_recentre_i ({LB_STREAMS_C{settle_recentre_p_r}}),
    .tick_i (media_tick_p),
    .pair_valid_o (cmap_pv_w), .pair_slot_o (cmap_slot_w),
    .pair_l_o (cmap_l_w), .pair_r_o (cmap_r_w),
    //! a sample is repeated when a queue is empty, and the oldest is dropped when it is full
    .lb_dup_cnt_o (lb_dup_cnt_w), .lb_skip_cnt_o (lb_skip_cnt_w),
    .tdm_dup_cnt_o (tdm_dup_cnt_w), .tdm_skip_cnt_o (tdm_skip_cnt_w),
    .tdm_walk_ns_o (cmap_walk_ns_w)
  );

  // ---- silence for the pairs without a source ----
  //! A bound talker has to send (Milan 5.3.7.3), and it sends a PDU only when all its pairs have their samples. So
  //! KL_pair_zero_fill gives each pair slot something in every sample: the captured pair if there is one, else silence.
  //! It steps with clk_audio_i / 512, the sample rate of the front ends, and not with a divider of axis_clk, which
  //! drifts against it.
  localparam int ZF_TOTAL_C = N_STREAMS * (TALKER_WIRE_CHANS_P / 2);
  logic [8:0] zf_adiv_r;
  logic       zf_apulse_r;
  //! in the domain of clk_audio_i, with the reset of axis_clk
  always_ff @(posedge clk_audio_i) begin : zf_audio_div
    if (!axis_resetn) begin
      zf_adiv_r   <= '0;
      zf_apulse_r <= 1'b0;
    end else begin
      zf_adiv_r   <= zf_adiv_r + 1'b1;
      zf_apulse_r <= (zf_adiv_r == 9'd511);
    end
  end : zf_audio_div
  wire zf_tick_w;
  cdc_pulse zf_tick_cdc (
    .src_clk (clk_audio_i), .src_rst_n (axis_resetn),
    .src_pulse (zf_apulse_r),
    .dest_clk (axis_clk), .dest_rst_n (axis_resetn),
    .dest_pulse (zf_tick_w)
  );
  wire        zf_pv_w;
  wire [4:0]  zf_slot_w;
  wire [23:0] zf_l_w, zf_r_w;
  KL_pair_zero_fill #(.TOTAL_P (ZF_TOTAL_C), .SLOT_W_P (5)) pair_zero_fill (
    .clk_i (axis_clk), .rst_n (axis_resetn), .tick_i (zf_tick_w),
    .pair_valid_i (aafcap_pv_w), .pair_slot_i ({1'b0, aafcap_slot_w}),
    .pair_l_i (aafcap_l_w), .pair_r_i (aafcap_r_w),
    .pair_valid_o (zf_pv_w), .pair_slot_o (zf_slot_w),
    .pair_l_o (zf_l_w), .pair_r_o (zf_r_w),
    //! not in A_AAF_PAIRS, which counts captured pairs
    .fill_cnt_o ()
  );

  //! 1: the talkers send what the capture map says. In a build with dynamic output maps that is so from the reset, and
  //! the boot writer has put channel c on cluster c (#658). In any other build software sets CHMAP_CTRL[0], once it has
  //! written the map. cfg_chmap_enable is declared here, ahead of its first reader (#193).
  wire        cfg_chmap_enable;
  wire        cap_xbar_live_w = aecp_odmap_dyn_w | cfg_chmap_enable;
  wire        pkt_pv_w   = cap_xbar_live_w ? cmap_pv_w   : zf_pv_w;
  wire [4:0]  pkt_slot_w = cap_xbar_live_w ? cmap_slot_w : zf_slot_w;
  wire [23:0] pkt_l_w    = cap_xbar_live_w ? cmap_l_w    : zf_l_w;
  wire [23:0] pkt_r_w    = cap_xbar_live_w ? cmap_r_w    : zf_r_w;

  //! the priority and VLAN of the bridge's SRP Domain, once adopted. Declared ahead of the first reader (#193)
  wire        lwsrp_adopt_valid;
  wire [7:0]  lwsrp_op_prio;
  wire [11:0] lwsrp_op_vid;
  //! each AAF talker's stream_id from the processor; it changes after an address conflict (processor #202)
  wire [N_STREAMS*64-1:0] aaf_tx_sid_w;
  // ---- how long a frame takes from the capture to the MAC (#773) ----
  //! Both outputs stamp the instant at which a frame started at the media interface, and the PDU reaches the MAC much
  //! later. So each talker adds as many whole media periods as cover its path. These are the parts of the path, each at
  //! its longest (docs/design/MEDIA_CLOCK_FOLLOWING.md, "The talkers' capture-to-wire latency"):
  //!   TLK_SPAN_NS_C   from the end of the PDU's samples to the arrival of its last frame at the capture map; below 0
  //!                   if the pair that ends a frame comes early in it
  //!   TLK_AGE_CYC_C   from there to the next 48 kHz strobe
  //!   TLK_WALK_CYC_C  from the strobe to the last pair of the last talker
  //! They do not count a frame that is ahead at an arbiter; the page does. The longest wait of a gPTP or control frame
  //! is in docs/fpga/FPGA_DESIGN.md, "How long a gPTP or control frame waits".
  localparam int     TLK_LB_PAIRS_C   = LB_STREAMS_C * ((LB_CH_C < 2) ? 1 : LB_CH_C / 2);
  localparam longint TLK_PS_FLOOR_NS_C = 64'd1_000_000_000 / 64'(AUDIO_IF_FS_HZ_P);
  localparam longint TLK_SPAN_NS_C    = 64'(DOM_MARK_LAT_NS_C) - TLK_PS_FLOOR_NS_C;
  localparam longint TLK_AGE_CYC_C    = KL_media_if_latency_pkg::age_max_cyc(
      64'(MILAN_CLK_FREQ_HZ), 64'(AUDIO_IF_FS_HZ_P));
  localparam longint TLK_WALK_CYC_C   = KL_media_if_latency_pkg::walk_pair_cyc(
      TLK_LB_PAIRS_C, CMAP_GAP_CYC_C, 4 * N_STREAMS - 1)
      + ((INPUT_LOOPBACK_P != 0) ? 64'(2 * 4 * N_STREAMS) : 64'd0);
  localparam int          TLK_AAF_IN_NS_C  = int'(TLK_SPAN_NS_C + KL_media_if_latency_pkg::cyc_ns(
      TLK_AGE_CYC_C + TLK_WALK_CYC_C, 64'(MILAN_CLK_FREQ_HZ)));
  //! the CRF output's path to its timing point: the same marker and one register
  localparam int unsigned TLK_CRF_EV_NS_C  = 32'(64'(DOM_MARK_LAT_NS_C) + KL_media_if_latency_pkg::cyc_ns(
      64'd1, 64'(MILAN_CLK_FREQ_HZ)));

  //! The time base of the AAF talkers: the start of the frame that the map's walk reads, or the PHC while no frames
  //! come (#632, #764). KL_aaf_packetizer adds its lead and the talker's offset. It reads the low 32 bits only.
  wire [63:0] aaf_tbase_w;
  KL_aaf_packetizer #(.N_TALKERS_P(N_STREAMS),
                      .WIRE_CHANS_P(TALKER_WIRE_CHANS_P),
                      //! add the periods that cover the path (#773)
                      .LEAD_P        (1'b1),
                      .FS_HZ_P       (AUDIO_IF_FS_HZ_P),
                      .CLK_HZ_P      (MILAN_CLK_FREQ_HZ),
                      .IN_LATE_NS_P  (TLK_AAF_IN_NS_C),
                      //! the stream_id comes from the processor, not from the talker window (processor #202)
                      .SID_PP_P      (1'b1)) aaf_packetizer (
    .clk_i (axis_clk), .rst_n (axis_resetn),
    .pair_valid_i (pkt_pv_w), .pair_slot_i (pkt_slot_w),
    .pair_l_i (pkt_l_w), .pair_r_i (pkt_r_w),
    .stream_en_i (aaf_stream_en_w),
    .dest_mac_i (eff_aaf_dmac),
    .station_mac_i ({cfg_mac_addr[7:0],   cfg_mac_addr[15:8],
                     cfg_mac_addr[23:16], cfg_mac_addr[31:24],
                     cfg_mac_addr[39:32], cfg_mac_addr[47:40]}),
    //! The VLAN and priority of the adopted SRP Domain, since the reservation names them (Milan 4.2.7.2.1); then the
    //! talker window's VLAN does not count either. Before that AAF_CTRL[27:16] and priority 3.
    .vlan_vid_i (lwsrp_adopt_valid ? lwsrp_op_vid : cfg_aaf_vid),
    .vlan_pcp_i (lwsrp_adopt_valid ? lwsrp_op_prio[2:0]
                                   : SR_CLASS_A_PRIO_C[2:0]),
    .dom_ovr_i  (lwsrp_adopt_valid),
    .stream_id_i (aaf_tx_sid_w),
    //! each talker's own presentation offset (Milan v1.2 5.4.2.9)
    .transit_ns_i (aecp_pres_offset[N_STREAMS*32-1:0]),
    .ptp_ns_i (aaf_tbase_w),
    .ts_uncertain_i (clkv_tu_w),
    //! the talkers' half of the register window at 0x800
    .tctx_wr_en_i (csr_tctx_wr_p_w), .tctx_wr_addr_i (csr_tctx_wr_addr_w),
    .tctx_wr_data_i (csr_tctx_wr_data_w), .tctx_wr_rdy_o (tctx_wr_rdy_w),
    .tctx_rd_en_i (csr_tctx_rd_en_w), .tctx_rd_addr_i (csr_tctx_rd_addr_w),
    .tctx_rd_data_o (tctx_rd_data_w), .tctx_rd_valid_o (tctx_rd_valid_w),
    .m_axis_tdata (aaf_tx_tdata), .m_axis_tkeep (aaf_tx_tkeep),
    .m_axis_tvalid(aaf_txs_tvalid_w), .m_axis_tlast (aaf_tx_tlast),
    .m_axis_tready(aaf_txs_tready_w),
    .frames_sent_o (aaf_frames_w),
    //! the media clock restarted (IEEE 1722-2016 4.4.4.3), a level for each talker
    .mr_i (aaf_mr_w),
    //! a pulse for each PDU, with its talker and its tu and mr bits, for the counters of Milan Table 5.4
    .frame_p_o (aaf_frame_p_w), .frame_idx_o (aaf_frame_idx_w),
    .frame_tu_o (aaf_frame_tu_w),
    .frame_mr_o (aaf_frame_mr_w)
  );
  // ---- to and from the MAC ----
  assign m_axis_mac_tx_tdata  = tx_axis_to_mac.tdata;
  assign m_axis_mac_tx_tkeep  = tx_axis_to_mac.tkeep;
  assign m_axis_mac_tx_tvalid = tx_axis_to_mac.tvalid;
  assign m_axis_mac_tx_tlast  = tx_axis_to_mac.tlast;
  assign tx_axis_to_mac.tready = m_axis_mac_tx_tready;
  //! The gPTP engine takes arrival times behind the receive filter, from rx_axis_fabric. It does not take departure
  //! times at this port: the MAC's queues are still ahead of a frame here. KL_gptp_gmii_launch watches the MAC's
  //! output.
  assign rx_axis_from_mac.tdata  = s_axis_mac_rx_tdata;
  assign rx_axis_from_mac.tkeep  = s_axis_mac_rx_tkeep;
  assign rx_axis_from_mac.tvalid = s_axis_mac_rx_tvalid;
  assign rx_axis_from_mac.tlast  = s_axis_mac_rx_tlast;
  assign s_axis_mac_rx_tready = rx_axis_from_mac.tready;
  //! only observers read the filtered stream, and none of them can stop it
  assign rx_axis_fabric.tready = 1'b1;
  //! public: benches read these
  wire [TDATA_WIDTH-1:0] rx_fabric_data_w /* verilator public_flat_rd */ = rx_axis_fabric.tdata;
  wire [TDATA_WIDTH/8-1:0] rx_fabric_keep_w /* verilator public_flat_rd */ = rx_axis_fabric.tkeep;
  wire rx_fabric_valid_w /* verilator public_flat_rd */ = rx_axis_fabric.tvalid;
  wire rx_fabric_last_w /* verilator public_flat_rd */ = rx_axis_fabric.tlast;

  // ---- between the registers and the datapath ----
  wire        cfg_mac_tx_en, cfg_mac_rx_en, cfg_mac_promisc, cfg_mac_allmulti, cfg_mac_is_1g;
  wire [7:0]  cfg_mac_ifg;
  wire [63:0] cfg_mc_hash;
  wire        cfg_phy_reset_n;

  wire        cfg_stats_snapshot, cfg_stats_reset;
  wire [32*9-1:0] stats_counts;
  wire        stats_rollover;

  wire        cfg_ptp_enable;
  wire [31:0] cfg_ptp_incr, cfg_ptp_adj;
  wire [63:0] cfg_ptp_tod_wr, cfg_ptp_offset;
  wire        cfg_ptp_cmd_load, cfg_ptp_cmd_adjust, cfg_ptp_cmd_snapshot;
  wire [63:0] ptp_tod_rd;
  wire        ptp_tod_rd_valid;
  //! PPS output and its alarm (#260); pps_target_rd_ns is the target in force, for PTP_PPS_RD_LO and PTP_PPS_RD_HI
  wire        cfg_pps_enable, cfg_pps_arm;
  wire [63:0] cfg_pps_target_ns;
  wire [63:0] pps_target_rd_ns;

  wire        cfg_adp_enable;
  wire [63:0] cfg_adp_entity_id, cfg_adp_entity_model_id;
  //! what the gPTP engine publishes
  wire [63:0] gptp_pub_gm_w, gptp_pub_parent_w, gptp_pub_annq_w;
  wire [31:0] gptp_pub_flags_w, gptp_pub_pdelay_w;
  wire [31:0] gptp_pub_offset_w /* verilator public_flat_rd */;
  //! path trace entries 0 to 7. Entry 0 is the received head or this clock; the registers show entries 1 to 7
  wire [8*64-1:0] gptp_pub_path_w;
  wire [63:0] gptp_pub_path_head_w = gptp_pub_path_w[63:0];
  wire [7*64-1:0] gptp_pub_path_tail_w = gptp_pub_path_w[8*64-1:64];
  wire [3:0] gptp_pub_path_count_w, gptp_pub_path_gen_w;
  wire        gptp_pub_disc_w;
  wire signed [31:0] gptp_adj_w;
  wire               gptp_step_we_w;
  wire               gptp_slew_active_w /* verilator public_flat_rd */;
  wire        [63:0] gptp_step_w;
  //! 0 in a build without the gPTP engine
  wire [63:0] cfg_adp_gptp_gm = (GPTP_PLANE_EN_P != 1'b0)
                              ? gptp_pub_gm_w : 64'd0;
  wire [31:0] cfg_gptp_pdelay = (GPTP_PLANE_EN_P != 1'b0)
                              ? gptp_pub_pdelay_w : 32'd0;
  //! the latency corrections that the engine applies at the present link speed, ns: receive in the upper half, send in
  //! the lower, for GPTP_LAT (0x7F0) (#358)
  wire        gptp_mii_w;
  wire [31:0] gptp_lat_ns_pub_w = (GPTP_PLANE_EN_P == 1'b0) ? 32'd0 :
                                  gptp_mii_w ? {16'(GPTP_INGRESS_LAT_MII_NS_P), 16'(GPTP_EGRESS_LAT_MII_NS_P)}
                                             : {16'(GPTP_INGRESS_LAT_NS_P), 16'(GPTP_EGRESS_LAT_NS_P)};
  wire [31:0] eff_gptp_pdelay_w = cfg_gptp_pdelay;
  wire [15:0] cfg_adp_talker_sources, cfg_adp_talker_caps;
  wire [15:0] cfg_adp_listener_sinks, cfg_adp_listener_caps;
  wire [7:0]  cfg_adp_gptp_domain;
  wire [15:0] cfg_adp_current_config, cfg_adp_identify_index;
  wire [31:0] adp_available_index;
  wire [7:0]  adp_depart_cnt, adp_rearm_cnt;
  wire [1:0]  adp_depart_src;
  //! for ADP_DIAG2 (0x674): always 0, the processor does not export them
  wire [7:0]  adp_sent_cnt, adp_disc_rx_cnt;
  wire [3:0]  adp_last_msg, adp_state;
  wire        adp_disc_seen_p;   //! any ENTITY_DISCOVER on the wire (counted in milan_csr)

  //! a controller holds LOCK_ENTITY
  wire                     aecp_locked;
  wire [15:0]              aecp_current_config, aecp_cmd_count, aecp_resp_count;
  //! CTLR_DIAG (0x6F4): always 0, the processor does not export it (#548)
  wire [31:0]              aecp_ctlr_diag;
  //! always 0 too
  wire [15:0]              acmp_cmd_count, acmp_resp_count;
  //! settings of the AAF talkers
  wire                     cfg_aaf_enable;
  wire                     cfg_aaf_bypass;
  wire [47:0]              cfg_aaf_dmac;
  wire [11:0]              cfg_aaf_vid;
  //! ACMP_LOBS: software says that a listener is there
  wire                     cfg_acmp_lobs;
  //! The shape of the entity: the numbers of streams, their formats, the clock sources.
  //! sw/builder/endstation_builder.py generates the file together with the entity model, and milan_csr includes it too,
  //! so a controller is told what this build has. The first +incdir with gen/adp_shape_defaults.svh selects the shape:
  //! one of configs/generated/<config>/, or the tracked copy in hdl/common/.
  `include "gen/adp_shape_defaults.svh"
  //! The look-up of the media clock source; the signals are explained where they are declared. The loop compares the
  //! index with every entry of the table, so an index past the end finds none.
  localparam int unsigned NSIDX_W_FOLLOW_C = (N_STREAMS <= 1) ? 1 : $clog2(N_STREAMS);
  logic [NSIDX_W_FOLLOW_C-1:0] aaf_follow_idx_r /* verilator public_flat_rd */;
  logic                        aaf_sel_w;
  logic                        int_sel_w;
  logic [NSIDX_W_FOLLOW_C-1:0] aaf_idx_w;
  always_comb begin : media_clk_table
    aaf_sel_w = 1'b0;
    int_sel_w = 1'b0;
    aaf_idx_w = '0;
    for (int unsigned k = 0; k < AEM_N_CLKSRC_C; k++) begin
      if (pp_aecp_clk_src_index_w == 16'(k)) begin
        aaf_sel_w = (AEM_CLKSRC_KIND_C[k] == AEM_CLKSRC_AAF_C);
        int_sel_w = (AEM_CLKSRC_KIND_C[k] == AEM_CLKSRC_INTERNAL_C);
        aaf_idx_w = NSIDX_W_FOLLOW_C'(AEM_CLKSRC_SI_C[k]);
      end
    end
  end : media_clk_table
  always_ff @(posedge axis_clk) begin : media_clk_resolve
    if (!axis_resetn) begin
      media_clk_src_r    <= 16'd0;
      crf_clk_selected_r <= 1'b0;
      aaf_clk_selected_r <= 1'b0;
      aaf_follow_idx_r   <= '0;
      follow_sel_r       <= 1'b0;
      int_clk_selected_r <= 1'b0;
    end
    else begin
      media_clk_src_r    <= pp_aecp_clk_src_index_w;
      crf_clk_selected_r <= (pp_aecp_clk_src_index_w == AEM_CRF_CLKSRC_C)
                            && (AEM_CRF_CLKSRC_C != 16'hFFFF);
      aaf_clk_selected_r <= aaf_sel_w;
      aaf_follow_idx_r   <= aaf_sel_w ? aaf_idx_w : '0;
      follow_sel_r       <= aaf_sel_w ||
                            ((pp_aecp_clk_src_index_w == AEM_CRF_CLKSRC_C)
                             && (AEM_CRF_CLKSRC_C != 16'hFFFF));
      int_clk_selected_r <= int_sel_w;
    end
  end : media_clk_resolve
  //! sources of ACMP: the AAF talkers, then the CRF output if the shape has one
  localparam int ACMP_SRC_C = ADP_TALKER_SRC_C;
  localparam int CRF_TUID_C = N_STREAMS;   //! only when ACMP_SRC_C > N_STREAMS
  //! There are drivers for N_STREAMS sources and one more. A further source would have no destination address, and
  //! synthesis makes that 0 without a word. One format string: $error takes every later argument as a value.
  if (ACMP_SRC_C != N_STREAMS && ACMP_SRC_C != N_STREAMS + 1)
    $error("milan_datapath: entity definition declares ADP_TALKER_SRC_C=%0d, which is neither N_STREAMS (%0d) nor N_STREAMS+1. Point +incdir at the configs/generated/<config>/ whose shape matches this elaboration (it must come BEFORE hdl/common/csr on the include path), or rebuild the tracked include with endstation_builder.py --write-rtl.",
           ACMP_SRC_C, N_STREAMS);
  //! sinks of ACMP: the AAF listeners, then the CRF input if the shape has one
  localparam int ACMP_SINKS_C = ADP_LISTENER_SINK_C;
  //! Row k of each direction is audio stream k for every k below N_STREAMS, the larger of the two counts. An entity
  //! with fewer streams in one direction has its CRF row at the index of an audio stream. The number of rows does not
  //! show it: 3 listeners and a CRF input are 4 sinks, and so are 4 listeners without one.
  if (ADP_STRIN_NFMT_C != N_STREAMS) begin : gen_guard_aaf_sink_rows
    $error("milan_datapath: the entity definition declares %0d AAF listeners (ADP_STRIN_NFMT_C) for N_STREAMS=%0d. An entity with fewer listeners than talkers has its CRF input at a row this module gives to an audio stream.",
           ADP_STRIN_NFMT_C, N_STREAMS);
  end
  if (ADP_STROUT_NFMT_C != N_STREAMS) begin : gen_guard_aaf_source_rows
    $error("milan_datapath: the entity definition declares %0d AAF talkers (ADP_STROUT_NFMT_C) for N_STREAMS=%0d. An entity with fewer talkers than listeners has its CRF output at a row this module gives to an audio stream.",
           ADP_STROUT_NFMT_C, N_STREAMS);
  end
  localparam int ACMP_SIDXW_C = $clog2(ACMP_SINKS_C);
  wire [ACMP_SRC_C-1:0]    acmp_talker_active_v, acmp_probe_armed_v;
  wire                     acmp_talker_active, acmp_probe_armed;
  //! the presentation offset of each Stream Output, ns, as a controller set it or as the entity model has it. The CRF
  //! output is row CRF_TUID_C
  logic [16*32-1:0]        aecp_pres_offset;
  //! the CRF output's offset rounded up to whole media clock periods (IEEE 1722-2016 10.7 Eq. (14), #632): the low 32
  //! bits, and bit 32. The AAF talkers use theirs as set
  wire  [31:0]             pres_crf_ns_w;
  wire                     pres_crf_c_w;
  //! LWSRP_CTRL (0x680): who must have a reservation before it sends (FR-SRP-03). cfg_lwsrp_enable asks it of talker 0
  //! and of the CRF output, and cfg_lwsrp_talker_en = 0 releases the CRF output. The other AAF talkers need one either
  //! way. cfg_aaf_bypass releases all of them. Neither bit goes to the processor, which makes its SRP declarations in
  //! any case.
  wire        cfg_lwsrp_enable, cfg_lwsrp_talker_en;
  //! the CRF output's VLAN until an SRP Domain is adopted, and the accumulated latency for the processor
  wire [11:0] cfg_lwsrp_vid;
  wire [31:0] cfg_lwsrp_latency;
  //! The sources that SRP makes reservations for: the AAF talkers, then the CRF output if the shape has one. Milan v1.2
  //! 7.3.3 asks for class A for the CRF stream. Its tag alone is not enough: a bridge drops a class A stream that no
  //! talker has declared (IEEE 802.1Q 35.1.2).
  localparam int SRP_CRF_TK_C   = (ACMP_SRC_C > N_STREAMS) ? 1 : 0;
  localparam int SRP_TALKERS_C  = N_STREAMS + SRP_CRF_TK_C;
  localparam int SRP_CRF_ROW_C  = (N_STREAMS - 1) + N_STREAMS;   //! (L-1)+t
  //! The SRP row of listener stream 0, which milan_csr shows in its stream window. The other row constants have no
  //! reader.
  localparam int SRP_LSN0_ROW_C   = N_STREAMS + (N_STREAMS + ((ACMP_SRC_C > N_STREAMS) ? 1 : 0)) - 1;
  localparam int SRP_LSN0_SLOT_C  = (N_STREAMS + ((ACMP_SRC_C > N_STREAMS) ? 1 : 0)) + N_STREAMS - 1;
  localparam int SRP_CRFSNK_C      = (ADP_LISTENER_SINK_C > N_STREAMS) ? 1 : 0;
  localparam int SRP_CRFSNK_ROW_C  = SRP_LSN0_ROW_C + 1;
  localparam int SRP_CRFSNK_SLOT_C = SRP_LSN0_SLOT_C + 1;
  //! 1: the source has a reservation, so it is ACTIVE and its grant is real (#530, #551); assigned beside the SRP
  //! signals
  wire [SRP_TALKERS_C-1:0] lwsrp_stream_gate;
  //! for LWSRP_STATUS and the registers after it; explained where they are assigned
  wire        lwsrp_slope_en, lwsrp_res_active;
  //! always 0: there is no table of contexts here
  wire        lwsrp_ctx_oor_w;
  wire [31:0] lwsrp_idle_slope;
  wire        lwsrp_listener_ready, lwsrp_listener_reg;
  wire [1:0]  lwsrp_listener_decl;
  wire        lwsrp_domain_ok, lwsrp_over_limit, lwsrp_talker_declared;
  wire        lwsrp_tfail_valid;
  wire [7:0]  lwsrp_tfail_code, lwsrp_rx_drops;
  wire [15:0] lwsrp_tx_count, lwsrp_rx_pdus;
  //! The binding of the CRF input, the last sink. The CRF receiver follows it, so the wrong row would make it lock to
  //! an audio stream.
  localparam int CRF_SNK_IDX_C = (ACMP_SINKS_C > N_STREAMS) ? N_STREAMS : 0;
  wire        acmpl1_bound;
  wire [63:0] acmpl1_sid;
  wire [31:0] aecp_bdbg0_w, aecp_bdbg1_w, aecp_bdbg2_w;
  //! declared ahead of its first reader (#193)
  wire [ACMP_SINKS_C*12-1:0] pp_cd_acmp_bound_vlan_w;
  //! sink 0's VLAN, for ACMPL_STATE
  wire [11:0] acmpl_vlan_w = pp_cd_acmp_bound_vlan_w[11:0];
  //! Sink 0's binding, for the ACMPL registers. The processor publishes what is bound, not its state machine, so the
  //! state, the counts and the debug word are always 0.
  wire [2:0]  acmpl_state;
  wire        acmpl_bound;
  wire [63:0] acmpl_sid;
  wire [15:0] acmpl_tuid;
  wire [4:0]  acmpl_status;
  wire [1:0]  acmpl_probing;
  wire        acmpl_tk_avail, acmpl_lstn_declare, acmpl_active;
  wire [15:0] acmpl_cmd_count, acmpl_probe_count;
  wire [7:0]  acmpl_tx_wedge;
  wire [31:0] acmpl_dbg;
  //! the binding of each sink
  wire [ACMP_SINKS_C-1:0]    acmpl_bound_v_w;
  wire [ACMP_SINKS_C*64-1:0] acmpl_sid_v_w;
  //! what the talker of sink 0's stream declared, for LWSRP_STATUS and ACMPL_TUID
  wire        lwsrp_ta_registered, lwsrp_ta_failed;
  wire [7:0]  lwsrp_ta_fail_code;
  //! what the receive monitor found in the AVTP frame that it parsed last
  wire        avtprx_match, avtprx_tu_bit, avtprx_tv_bit, avtprx_mr_bit;
  wire [7:0]  avtprx_subtype, avtprx_seq;
  wire        avtprx_parse_p;
  wire [7:0]  avtprx_b3;
  wire [63:0] avtprx_sid_frame, avtprx_fsh2;
  wire signed [31:0] crf_delta_w, crf_rate_w;
  wire crf_rate_valid_w;
  //! status of the servo KL_mmcm_drp_servo, for MCSRV_STAT (0x8F8). [31:16] is its trim in 1/16 ppm, signed. A bench
  //! reads it to tell a trim that is held at 0 from a servo that is idle
  wire [31:0] mcsrv_stat_w /* verilator public_flat_rd */;   //! KL_mmcm_drp_servo status (A_MCSRV_STAT 0x8F8)
  //! the servo is locked, which counts for the LOCKED level of the clock domain (#629); 0 in a build without the servo
  wire        mcsrv_locked_w;
  //! the servo's phase word, which no register shows (#632)
  wire [31:0] mcsrv_phase_w /* verilator public_flat_rd */;
  wire        mcsrv_ph_settled_w;
  wire        mcsrv_ps_invert_w;  //! MCSRV_CTRL 0x8FC[0] bench sign knob
  wire        mcsrv_auto_repair_w;//! MCSRV_CTRL 0x8FC[1] bench-gated DRP repair enable (default 0)
  //! The channel maps (docs/CHANNEL_MAP_64.md). Two writers share the render map: a mapping command of a controller
  //! (aecp_dmap_*) and the registers from 0x900 (cfg_chmap_*).
  wire        aecp_dmap_wr_p_w;
  wire [5:0]  aecp_dmap_wr_addr_w;
  wire [7:0]  aecp_dmap_wr_word_w;
  logic       amap_edit_iwr_p_r;
  logic [5:0] amap_edit_iwr_addr_r;
  logic [7:0] amap_edit_iwr_word_r;
  wire        cfg_chmap_wr_en;
  wire        cfg_chmap_wr_side;
  wire [5:0]  cfg_chmap_wr_addr;
  wire [15:0] cfg_chmap_wr_data;
  logic [6:0] cfg_chmap_rphys_w;
  always_comb begin : cfg_chmap_rphys
    cfg_chmap_rphys_w = 7'd0;
    for (int k = 0; k < ADP_DMAP_IN_KEYS_C; k++) begin
      if (cfg_chmap_wr_addr == 6'(k))
        cfg_chmap_rphys_w = ADP_DMAP_IN_RPHYS_C[k];
    end
  end : cfg_chmap_rphys
  //! Reading the maps back (0x910, 0x914). CHMAP_WORD shows what software wrote last, and these show what the map
  //! holds. That tells a slot that is mapped but gets no samples from a slot that is only quiet.
  wire        cfg_chmap_rd_en;
  wire        cfg_chmap_rd_side;
  wire [5:0]  cfg_chmap_rd_addr;
  //! {loop_fed[14], loop_mapped[13], entry[12:0]} (0x0027 per-channel)
  wire [14:0] cmap_rd_data_w;
  wire        cmap_rd_valid_w;
  wire [7:0]  rmap_rd_data_w;     //! render entry only - that RAM has no mask
  logic       rmap_rd_valid_r;
  //! The capture map answers one cycle after the request. The render map answers at once, so its request is registered
  //! here.
  always_ff @(posedge axis_clk) begin : rmap_rd_valid_S
    if (!axis_resetn) rmap_rd_valid_r <= 1'b0;
    else              rmap_rd_valid_r <= cfg_chmap_rd_en && !cfg_chmap_rd_side;
  end : rmap_rd_valid_S
  wire [15:0] cfg_chmap_rd_data  = cfg_chmap_rd_side ? {1'b0, cmap_rd_data_w}
                                                     : {8'd0, rmap_rd_data_w};
  wire        cfg_chmap_rd_valid = cfg_chmap_rd_side ? cmap_rd_valid_w
                                                     : rmap_rd_valid_r;
  //! counters of the CRF input; CRF_STATUS (0x74C) shows the low bits of three
  wire [31:0] crf_pducnt_w;
  wire [31:0] crf_fmterr_w, crf_seqerr_w;
  wire        crf_locked_w;
  //! these seven are read by GET_COUNTERS only (#529)
  wire [31:0] crf_lockcnt_w, crf_unlockcnt_w, crf_intrcnt_w;
  wire [31:0] crf_mrcnt_w, crf_tucnt_w, crf_latecnt_w, crf_earlycnt_w;
  //! one of the ten has changed, so the processor sends the counters again (Milan Table 5.22)
  wire        crf_dirty_p_w;
  //! the mr bit of the followed CRF stream changed: its media clock restarted (IEEE 1722-2016 10.4.3)
  wire        crf_mr_toggle_p_w;
  //! a CRF timestamp, for the servo's phase detector (#632)
  wire        crf_ts_p_w;
  wire [63:0] crf_ts_w;
  //! The clock meter of the AAF stream that the media clock follows (KL_aaf_clock_meter, #629). Its rate has the unit
  //! of KL_crf_rx's. All 0 on a shape that cannot follow an AAF stream.
  wire        aafm_locked_w;
  wire signed [31:0] aafm_rate_w;
  wire        aafm_rate_valid_w;
  wire        aafm_disrupt_p_w;
  wire        aafm_mr_toggle_p_w;
  wire [31:0] aafm_stat_w /* verilator public_flat_rd */;
  //! settings and output of the CRF talker
  wire        cfg_crft_en;
  wire [63:0] cfg_crft_sid;
  wire [47:0] cfg_crft_dmac;
  wire [31:0] crft_count_w, crft_stat_w;
  //! the mr level for the next CRF PDU, and the tu and mr bits that the last complete one carried
  wire        crft_mr_w, crft_tu_last_w, crft_mr_last_w;
  //! the CRF output's MaxFrameSize for its reservation (Milan v1.2 Table 4.4, #774)
  wire [15:0] crft_maxf_w;
  wire [TDATA_WIDTH-1:0]   crft_tx_tdata;
  wire [TDATA_WIDTH/8-1:0] crft_tx_tkeep;
  wire                     crft_tx_tvalid, crft_tx_tlast, crft_tx_tready;
  wire [63:0] avtprx_fsh;
  wire [63:0] aecp_in0_fmt;

  wire        i2spb_converged;
  wire [31:0] i2spb_dbg_frame;
  wire [31:0] avtprx_locked_c, avtprx_unlocked_c, avtprx_intr_c;
  wire [31:0] avtprx_seqmm_c, avtprx_tu_c, avtprx_unsupp_c, avtprx_frx_c;
  wire        avtprx_locked;
  //! a counter of the stream has changed, so the processor sends the counters again (Milan Table 5.22)
  wire [N_STREAMS-1:0] avtprx_dirty_p_w;
  //! public: a bench times from the acceptance of a PDU to its playback
  wire        avtprx_accept_p /* verilator public_flat_rd */;
  wire [31:0] avtprx_ts, avtprx_last_ts, avtprx_last_tsd;
  wire [15:0] pcmrx_pdus, pcmrx_drops;
  wire [15:0] i2spb_underruns, i2spb_overruns;
  wire        cfg_i2spb_clru, cfg_i2spb_clro;   //! I2SPB_STAT W1C strobes
  wire signed [15:0] i2spb_trim;
  wire [15:0] i2spb_fill;
  wire [31:0] avtprx_mreset_c, avtprx_late_c, avtprx_early_c;
  wire [31:0] avtprx_tv_c, avtprx_tnv_c;   //! Milan 1.3 tv tallies (in0)
  wire        cfg_tone_enable;
  wire [2:0]  cfg_tone_att;
  wire [23:0] tone_smp;        //! clk_audio/512 grid (I2S front-end override)
  wire [23:0] tone_smp_media;  //! media_tick_p grid (capture crossbar)
  //! the address allocator KL_maap (IEEE 1722 Annex B; docs/design/MAAP_FABRIC.md)
  wire        cfg_maap_enable, cfg_maap_seed_valid;
  wire [7:0]  cfg_maap_count;
  wire [15:0] cfg_maap_seed_offset;
  wire [47:0] maap_addr;
  wire        maap_addr_valid;
  wire [1:0]  maap_state;
  wire [15:0] maap_offset;
  wire [7:0]  maap_conflicts, maap_defends;
  wire [TDATA_WIDTH-1:0]   maap_tx_tdata;
  wire [TDATA_WIDTH/8-1:0] maap_tx_tkeep;
  wire                     maap_tx_tvalid, maap_tx_tlast, maap_tx_tready;
  //! the talkers' base address: the block that MAAP claimed, or the one in the register
  wire [47:0] eff_aaf_dmac = (cfg_maap_enable && maap_addr_valid)
                             ? maap_addr : cfg_aaf_dmac;
  //! a listener is there for talker 0: software says so (ACMP_LOBS), or its reservation shows it
  wire listener_observed_w = cfg_acmp_lobs |
                             (cfg_lwsrp_enable & lwsrp_listener_ready);

  //! the processor declares the AAF talker, which it does only once it has an address for it
  wire [N_STREAMS-1:0]     acmp_talker_active_aaf_w =
                               acmp_talker_active_v[N_STREAMS-1:0];
  //! a listener is seen for talker j: set by hand (ACMP_LOBS) or known from
  //! its reservation. milan_csr shows it in STATE[2] of the talkers above 0
  //! (strm_snap_S); for talker 0 it shows ACMP_LOBS[0] alone.
  wire [ACMP_SRC_C-1:0] acmp_lobs_v_w;
  generate
    for (genvar gj = 0; gj < ACMP_SRC_C; gj++) begin : g_acmp_lobs
      if (gj == 0) begin : g_lobs0
        assign acmp_lobs_v_w[gj] = listener_observed_w;
      end else begin : g_lobsn
        assign acmp_lobs_v_w[gj] = cfg_acmp_lobs |
                                   (cfg_lwsrp_enable & lwsrp_stream_gate[gj]);
      end
    end
  endgenerate

  //! The CRF output's stream_id and address where CRFT_SID or CRFT_DMAC is 0: what the processor tells a controller for
  //! source CRF_TUID_C, so the PDUs carry what ACMP promised.
  wire [47:0] crft_auto_dmac_w = eff_aaf_dmac + 48'(CRF_TUID_C);
  wire [63:0] crft_auto_sid_w  = {station_mac_be_w, 16'(CRF_TUID_C)};
  wire [47:0] eff_crft_dmac_w = (|cfg_crft_dmac || (ACMP_SRC_C == N_STREAMS))
                                ? cfg_crft_dmac : crft_auto_dmac_w;
  wire [63:0] eff_crft_sid_w  = (|cfg_crft_sid  || (ACMP_SRC_C == N_STREAMS))
                                ? cfg_crft_sid  : crft_auto_sid_w;
  //! talker 0 may send: it is on, it has its address, the processor declares it, and it has a reservation (Milan v1.2
  //! 5.3.7.3, #530, #551). cfg_lwsrp_enable = 0 leaves the reservation out, and cfg_aaf_bypass also the processor
  wire aaf_gate = cfg_aaf_enable & (~cfg_maap_enable | maap_addr_valid) &
                  (cfg_aaf_bypass |
                  (acmp_talker_active &
                   (~cfg_lwsrp_enable | lwsrp_stream_gate[0])));

  // ---- may the timestamps be trusted? ----
  //! A Stream Output is never stopped for a bad clock, since Milan v1.2 5.3.7.3 excludes it. Its PDUs carry tu = 1
  //! instead (Milan 4.3.5.2; IEEE 1722-2016 4.4.4.7). So it is from the reset until the gPTP engine reports that it is
  //! synchronized.
  //! public: a bench reads the verdict
  wire        clkv_tu_w /* verilator public_flat_rd */;
  //! asCapable of the port (IEEE 802.1AS-2020 10.2.5.1); 0 in a build without the gPTP engine
  wire        clkv_as_cap_w;
  wire [31:0] clkv_stat_w, clkv_tucnt_w;
  KL_ptp_clock_validity #(
    .QTICK_CYC_P   (CLKV_QTICK_CYC_P),
    .FABRIC_GPTP_P (GPTP_PLANE_EN_P)
  ) ptp_clock_validity (
    .clk_i (axis_clk), .rst_n (axis_resetn),
    //! a step of the clock makes the timestamps uncertain (4.4.4.7): one by software, or one by the engine
    .phc_load_p_i (cfg_ptp_cmd_load),
    .phc_adj_p_i  ((GPTP_PLANE_EN_P != 1'b0)
                   ? gptp_step_we_w : cfg_ptp_cmd_adjust),
    .gm_id_i      (cfg_adp_gptp_gm),
    .fabric_sync_ok_i (gptp_pub_flags_w[3]),
    .fabric_as_cap_i  (gptp_pub_flags_w[2]),
    .fabric_disc_p_i  (gptp_pub_disc_w),
    .ts_uncertain_o (clkv_tu_w),
    .as_capable_o   (clkv_as_cap_w),
    .stat_o         (clkv_stat_w),
    .tu_ivals_o     (clkv_tucnt_w)
  );

  // ---- which talkers may send ----
  //! The talkers above 0 follow talker 0's rule with one difference: cfg_lwsrp_enable = 0 does not release them from
  //! the reservation. A PROBE_TX alone would start them then, and nothing here paces them. There is one switch for all
  //! of them, AAF_CTRL[0], and none for a single stream: Milan v1.2 5.3.7.3 excludes a stopped Stream Output, and
  //! 5.5.4.1 has a talker send as long as its bandwidth is reserved.
  //!
  //! amap_edit_out_resv_r holds back a talker that is not sending yet while a mapping command changes its channels. A
  //! command for a talker that sends already is refused.
  logic [N_STREAMS-1:0] amap_edit_out_resv_r /* verilator public_flat_rd */;
  wire [N_STREAMS-1:0] aaf_stream_en_raw_w /* verilator public_flat_rd */;
  wire [N_STREAMS-1:0] aaf_stream_en_w /* verilator public_flat_rd */;
  assign aaf_stream_en_raw_w[0] = aaf_gate;
  assign aaf_stream_en_w = aaf_stream_en_raw_w & ~amap_edit_out_resv_r;
  generate
    for (genvar gs = 1; gs < N_STREAMS; gs++) begin : g_aaf_stream_en
      assign aaf_stream_en_raw_w[gs] =
          cfg_aaf_enable &
          (~cfg_maap_enable | maap_addr_valid) &
          (cfg_aaf_bypass |
           (acmp_talker_active_aaf_w[gs] & lwsrp_stream_gate[gs]));
    end
  endgenerate
  wire [63:0]              ptp_now_w /* verilator public_flat_rd */;
  wire [31:0]              aaf_frames_w, aaf_pairs_w;
  wire [TDATA_WIDTH-1:0]   aaf_tx_tdata;
  wire [TDATA_WIDTH/8-1:0] aaf_tx_tkeep;
  wire                     aaf_tx_tvalid, aaf_tx_tlast, aaf_tx_tready;

  wire        cfg_sw_link, cfg_mac_reinit;
  wire        cfg_lpf_enable;
  wire        cfg_crf_en;
  wire [63:0] cfg_crf_sid;
  //! The path trace that GET_AS_PATH answers (#64): entry 0 from the engine beside this, entries 1 to 7 here. The
  //! engine keeps the received one with this clock at its end, or this clock alone before it has a master. asp_count_w
  //! counts them all.
  wire [7*64-1:0] asp_path_w /* verilator public_flat_rd */;
  wire [3:0]      asp_count_w /* verilator public_flat_rd */;
  wire [3:0]      asp_gen_w   /* verilator public_flat_rd */;
  localparam int unsigned ASP_SLOTS_C = $bits(asp_path_w) / 64;
  //! empty in a build without the gPTP engine, and while there is no grandmaster
  wire [3:0] asp_owner_count_w = GPTP_PLANE_EN_P ? asp_count_w : 4'd0;
  wire [63:0] asp_owner_head_w = GPTP_PLANE_EN_P ? gptp_pub_path_head_w
                                                 : 64'd0;
  wire [3:0] asp_live_count_w = !(|cfg_adp_gptp_gm) ? 4'd0
      : asp_owner_count_w;
  wire [7*64-1:0] asp_live_path_w = !(|cfg_adp_gptp_gm) ? '0
      : asp_path_w;
  wire [63:0] asp_live_head_w = (|asp_live_count_w) ? asp_owner_head_w
      : 64'd0;
  wire [63:0] pcm_lpf_tdata;
  wire        pcm_lpf_tvalid;
  wire        pcm_lpf_active;
  //! the link is up: at the PHY, by software's word in LINK_CTRL[0], and by the link guard unless that is off
  wire        eff_link_w;
  wire        cfg_tcam_default_pass, cfg_tcam_addr_filt_en, cfg_tcam_wr_en, cfg_tcam_wr_valid;
  wire [4:0]  cfg_tcam_wr_index;
  wire [47:0] cfg_tcam_wr_key, cfg_tcam_wr_mask;
  wire [7:0]  cfg_tcam_wr_action;

  // ---- to the MAC ----
  assign o_mac_tx_en    = cfg_mac_tx_en;
  assign o_mac_rx_en    = cfg_mac_rx_en;
  assign o_mac_promisc  = cfg_mac_promisc;
  assign o_mac_allmulti = cfg_mac_allmulti;
  assign o_mac_is_1g    = cfg_mac_is_1g;
  assign o_mac_ifg      = cfg_mac_ifg;
  assign o_mac_addr     = cfg_mac_addr;
  assign o_mc_hash      = cfg_mc_hash;
  assign o_phy_reset_n  = cfg_phy_reset_n;
  //! declared ahead of its first reader (#193)
  wire   csr_irq;
  assign o_irq_csr      = csr_irq;

  //! the speed that the MAC reports in gtx_clk, brought to axis_clk
  (* ASYNC_REG = "TRUE" *) logic [1:0] speed_meta, speed_sync;
  always_ff @(posedge axis_clk) begin : mac_speed_cdc
    if (!axis_resetn) begin
      speed_meta <= 2'b10; speed_sync <= 2'b10;
    end else begin
      speed_meta <= i_mac_speed;
      speed_sync <= speed_meta;
    end
  end

  //! 1: the MAC runs at the MII rate now. The gPTP latency corrections follow it, also while the link is down
  (* ASYNC_REG = "TRUE" *) logic [1:0] applied_mii_r;
  always_ff @(posedge axis_clk) begin
    if (!axis_resetn) applied_mii_r <= '0;
    else applied_mii_r <= {applied_mii_r[0], i_mac_mii};
  end
  assign gptp_mii_w = GPTP_MII_SWITCH_P && applied_mii_r[1];

  //! the speed changed, for the interrupt
  logic [1:0] speed_q;
  logic      evt_link_change;
  always_ff @(posedge axis_clk) begin : link_change_detect
    if (!axis_resetn) begin
      speed_q <= 2'b10; evt_link_change <= 1'b0;
    end else begin
      speed_q <= speed_sync;
      evt_link_change <= (speed_q != speed_sync);
    end
  end

  // ---- the registers ----
  //! the port of the SRP rows in milan_csr's stream window; it is never granted, and it reads 0
  wire        srp_ctx_gnt_w;
  wire [63:0] srp_ctx_rd_sid_w;
  wire [15:0] srp_ctx_rd_stat_w;

  // ---- the stream window at 0x800 ----
  //! lctx is the receive monitor's table and tctx the packetizer's. A snapshot is granted at once, since each engine
  //! answers a word only when it has no event pending. So each word is whole, but the engine does not stop between two
  //! words.
  wire        csr_lctx_rd_en_w;
  wire [7:0]  csr_lctx_rd_addr_w;
  wire [31:0] lctx_rd_data_w;
  wire        lctx_rd_valid_w;
  wire        csr_lctx_snap_req_w;
  wire        csr_lctx_wr_p_w;
  wire [7:0]  csr_lctx_wr_addr_w;
  wire [31:0] csr_lctx_wr_data_w;
  //! word 4, bit 1 selected a second media sink that does not exist any more, so it is stored as 0
  wire [31:0] lctx_wr_data_sane_w = (csr_lctx_wr_addr_w[4:0] == 5'd4)
                                      ? (csr_lctx_wr_data_w & ~32'h0000_0002)
                                      : csr_lctx_wr_data_w;
  wire        lctx_wr_rdy_w;
  wire        csr_tctx_rd_en_w;
  wire [6:0]  csr_tctx_rd_addr_w;
  wire [31:0] tctx_rd_data_w;
  wire        tctx_rd_valid_w;
  wire        csr_tctx_snap_req_w;
  wire        csr_tctx_wr_p_w;
  wire [6:0]  csr_tctx_wr_addr_w;
  wire [31:0] csr_tctx_wr_data_w;
  wire        tctx_wr_rdy_w;
  wire        acmp_tbl_gnt_w;
  //! the window's listener record: there is no such table here, so it is never granted and it reads 0
  localparam int ACMP_LSTN_CTX_W_C = 338;
  wire [ACMP_LSTN_CTX_W_C-1:0] acmp_tbl_ctx_w;
  //! restore of a binding by software (0x7A0): always 0, so such a write never completes
  wire        acmp_rest_ack_w;
  wire [1:0]  acmp_rest_status_w;
  //! the journal (0x7B8): always 0. Software may write it, and nothing takes the writes
  wire [31:0] jnl_stat_w, jnl_seq_w;
  //! the patch port of the entity model (0x7C8): always 0, and nothing takes its writes either
  wire [31:0] aemp_stat_w;

  //! the latency taps of the AAF path (0x870)
  wire [16*32-1:0] ltap_regs_w;
  wire [31:0]      ltap_status_w;
  wire             ltap_en_w, ltap_clr_w;

  //! the probe of the receive parser (0x8B4): what it sees before a stream is matched
  wire [5*32-1:0]  aprb_regs_w;
  wire [31:0]      aprb_parsed_w, aprb_matched_w;

  //! Two registers show several 32-bit counters in 8 or 16 bits each: AVTPRX_STAT and AVTPRX_ERR. Such a field stops at
  //! its highest value, because one that wraps would look better the worse the link gets. The whole counters are in the
  //! stream window from 0x830.
  function automatic logic [15:0] sat16_f(input logic [31:0] c);
    sat16_f = (c > 32'h0000_FFFF) ? 16'hFFFF : c[15:0];
  endfunction
  function automatic logic [7:0] sat8_f(input logic [31:0] c);
    sat8_f = (c > 32'h0000_00FF) ? 8'hFF : c[7:0];
  endfunction

  // ---- the protocol processor ----
  logic        pp_enable_w, pp_restore_go_w;
  logic        pp_req_w, pp_we_w;
  logic [19:0] pp_addr_w;
  logic [31:0] pp_wdata_w, pp_rdata_w;
  logic        pp_ack_w, pp_err_w;
  logic        pp_restore_busy_w, pp_restore_done_w, pp_restore_fail_w;
  //! the restore walk found nothing valid; and there is a memory that keeps the saved state at all
  logic        pp_restore_blank_w, pp_nvm_backed_w;
  //! PP_STAT[1], [2], [3] and [7]: the processor's restore together with that of the channel map (#637)
  logic        pp_stat_busy_w, pp_stat_done_w, pp_stat_fail_w, pp_stat_blank_w;
  logic        pp_nvm_alarm_w;
  //! how both restore walks ended, and why (SAVED_STATE_MATERIALIZATION.md 5.2), for PP_STAT[22:16]
  logic        pp_restore_closed_w, pp_restore_rb_w;
  logic [2:0]  pp_rs_cause_w;
  logic [1:0]  pp_restore_cause_w;
  //! the control words of the saved-state backend, and its status; no record data passes here
  logic        pp_nvm_csr_sel_w, pp_nvm_csr_we_w;
  logic [5:0]  pp_nvm_csr_addr_w;
  logic [31:0] pp_nvm_csr_wdata_w, pp_nvm_csr_rdata_w;
  logic        pp_nvm_dirty_w, pp_nvm_stale_w, pp_nvm_img_valid_w;
  //! SAVED_STATE_SNAPSHOT_OWNERSHIP.md 6.1, for PP_STAT[11]
  logic        pp_nvm_pend_w;
  logic        pp_reboot_req_w;  //! the processor's REBOOT request (#203)
  logic [3:0]  pp_nvm_verdict_w;
  logic [15:0] pp_rx_frames_w, pp_tx_frames_w;
  logic [7:0]  pp_rx_drops_w;
  //! the control lane takes the processor's beat
  wire                      pp_tx_tready_w;
  //! Each source's stream_id after a reset: the station's MAC and the source's number, or for the CRF output what
  //! software wrote (eff_crft_sid_w). The processor changes it after an address conflict, so everything else reads
  //! pp_cd_src_stream_id_w (processor #202).
  wire [ACMP_SRC_C*64-1:0]  pp_src_sid_w;
  //! the MaxFrameSize that each source declares
  wire [ACMP_SRC_C*16-1:0]  pp_src_maxf_w;
  //! The grandmaster changed: its identity or its domain, for the ADP advertiser (IEEE 1722.1-2021 6.2.6), and its
  //! identity alone, for the counter of changes.
  logic [63:0]              pp_gm_id_q_r;
  logic [7:0]               pp_gm_dom_q_r;
  logic                     pp_gm_change_p_w /* verilator public_flat_rd */;
  logic                     pp_gm_id_change_p_w /* verilator public_flat_rd */;
  logic [TDATA_WIDTH-1:0]   pp_tx_tdata_w;
  logic [TDATA_WIDTH/8-1:0] pp_tx_tkeep_w;
  logic                     pp_tx_tvalid_w, pp_tx_tlast_w;

  // ---- what the processor publishes ----
  //! Entry s stands at [W*s +: W], with one entry for each Stream Output or Input of the entity, the CRF ones included.
  //! Those marked public are read by benches.
  wire [2:0]                 pp_cd_srp_class_a_prio_w;
  wire [11:0]                pp_cd_srp_class_a_vid_w;
  wire                       pp_cd_srp_domain_adopted_w;
  wire                       pp_cd_srp_domain_change_w;
  wire [ACMP_SRC_C*2-1:0]    pp_cd_srp_tk_decl_state_w /* verilator public_flat_rd */;
  wire [ACMP_SRC_C*2-1:0]    pp_cd_srp_lstn_reg_state_w /* verilator public_flat_rd */;
  wire [ACMP_SRC_C-1:0]      pp_cd_srp_active_w /* verilator public_flat_rd */;
  wire [ACMP_SRC_C-1:0]      pp_cd_srp_sr_admitted_w /* verilator public_flat_rd */;
  wire [ACMP_SRC_C*32-1:0]   pp_cd_srp_granted_slope_bps_w;
  wire [ACMP_SRC_C*8-1:0]    pp_cd_srp_src_fail_code_w;
  wire [ACMP_SRC_C*64-1:0]   pp_cd_srp_src_fail_bridge_w;
  wire [31:0]                pp_cd_srp_sum_slope_bps_w;
  wire                       pp_cd_srp_over_limit_w;
  wire [ACMP_SINKS_C*2-1:0]  pp_cd_srp_tk_reg_state_w;
  wire [ACMP_SINKS_C*2-1:0]  pp_cd_srp_lstn_decl_state_w;
  wire [ACMP_SINKS_C*32-1:0] pp_cd_srp_acc_latency_w;
  wire [ACMP_SINKS_C*8-1:0]  pp_cd_srp_snk_fail_code_w;
  wire [ACMP_SRC_C-1:0]      pp_cd_acmp_declaring_w /* verilator public_flat_rd */;
  //! each source's stream_id now (processor #202). Frames and answers all read this one, so they agree
  wire [ACMP_SRC_C*64-1:0]   pp_cd_src_stream_id_w;
  //! the framers' only reading of it, so that a build with the processor outside needs one set of registers (#665,
  //! #799)
  wire [ACMP_SRC_C*64-1:0]   tx_sid_w;
  //! the CRF output's; what software wrote, in a shape without that output
  wire [63:0]                crft_tx_sid_w;
  assign tx_sid_w = pp_cd_src_stream_id_w;
  //! the AAF talkers are the first sources
  assign aaf_tx_sid_w = tx_sid_w[N_STREAMS*64-1:0];
  generate
    if (ACMP_SRC_C > N_STREAMS) begin : g_crft_sid_pp
      assign crft_tx_sid_w = tx_sid_w[64*CRF_TUID_C +: 64];
    end else begin : g_crft_sid_csr
      assign crft_tx_sid_w = eff_crft_sid_w;
    end
  endgenerate
  wire [ACMP_SINKS_C-1:0]    pp_cd_acmp_bound_w     /* verilator public_flat_rd */;
  wire [ACMP_SINKS_C*64-1:0] pp_cd_acmp_bound_eid_w;
  wire [ACMP_SINKS_C*64-1:0] pp_cd_acmp_bound_sid_w;
  wire [ACMP_SINKS_C*48-1:0] pp_cd_acmp_bound_dmac_w;
  wire [31:0]                pp_cd_adp_avail_index_w /* verilator public_flat_rd */;

  // ---- the processor asks for addresses, and KL_pp_maap_shim answers ----
  //! at least one bit, also for one stream
  localparam int PP_SRC_IDX_W_C = (N_STREAMS > 1) ? $clog2(N_STREAMS) : 1;
  wire                       pp_maap_req_valid_w   /* verilator public_flat_rd */;
  wire                       pp_maap_req_ready_w   /* verilator public_flat_rd */;
  //! never 1 here, because all sources are always enabled; the pp_shadow bench checks that
  wire                       pp_maap_req_release_w /* verilator public_flat_rd */;
  wire [PP_SRC_IDX_W_C-1:0]  pp_maap_req_src_w;
  wire                       pp_maap_rsp_valid_w   /* verilator public_flat_rd */;
  wire                       pp_maap_rsp_ok_w      /* verilator public_flat_rd */;
  wire [47:0]                pp_maap_rsp_da_w      /* verilator public_flat_rd */;
  wire                       pp_maap_confl_valid_w;
  wire [PP_SRC_IDX_W_C-1:0]  pp_maap_confl_src_w;
  wire                       pp_maap_confl_ack_w;
  //! the processor's own allocator, which is off (cfg_maap_internal_i = 0), so all of these are 0
  wire [47:0]                pp_maap_int_addr_nc_w;
  wire                       pp_maap_int_valid_nc_w;
  wire [1:0]                 pp_maap_int_state_nc_w;
  wire [7:0]                 pp_maap_int_confl_nc_w;
  wire [7:0]                 pp_maap_int_dfnd_nc_w;

  // ---- the registers themselves ----
  //! An output that is open here has no reader, so a write to its register changes nothing. Among them are five fields
  //! of the ADP message, for which the processor has constants and no port: entity_capabilities, valid_time,
  //! association_id, controller_capabilities and interface_index.
  milan_csr #(
    //! only the size of the 0x400 window and CAP.num_queues; there is no queue
    .NUM_QUEUES(NUMBER_OF_QUEUES),
    .ADDR_WIDTH(16),
    .N_LISTENERS_P(N_STREAMS),
    .N_TALKERS_P(N_STREAMS),
    .SRP_LSN0_ROW_P(SRP_LSN0_ROW_C),
    .GPTP_PLANE_EN_P(GPTP_PLANE_EN_P),
    //! gives PTP_INCR its reset value, so the clock runs in true ns before software has written it
    .MILAN_CLK_FREQ_HZ_P(MILAN_CLK_FREQ_HZ),
    //! both channel maps can be read back, which CHMAP_SNAP[9:8] tells software
    .CHMAP_RDBK_P(3),
    //! PTP_PPS_CTRL[16] tells software whether the PPS output is built
    .PPS_P(PPS_P),
    .PPS_WIDTH_CYC_P(PPS_WIDTH_CYC_P),
    //! only the major number in VERSION depends on it (#665)
    .CTRL_SPLIT_P(CTRL_SPLIT_P)
    //! milan_csr reads the shape of the entity from the same generated file as this module
  ) csr (
    .aclk    (axis_clk),
    .aresetn (axis_resetn),
    .s_axi_awaddr (s_axi_awaddr),
    .s_axi_awvalid(s_axi_awvalid),
    .s_axi_awready(s_axi_awready),
    .s_axi_wdata  (s_axi_wdata),
    .s_axi_wstrb  (s_axi_wstrb),
    .s_axi_wvalid (s_axi_wvalid),
    .s_axi_wready (s_axi_wready),
    .s_axi_bresp  (s_axi_bresp),
    .s_axi_bvalid (s_axi_bvalid),
    .s_axi_bready (s_axi_bready),
    .s_axi_araddr (s_axi_araddr),
    .s_axi_arvalid(s_axi_arvalid),
    .s_axi_arready(s_axi_arready),
    .s_axi_rdata  (s_axi_rdata),
    .s_axi_rresp  (s_axi_rresp),
    .s_axi_rvalid (s_axi_rvalid),
    .s_axi_rready (s_axi_rready),
    // MAC control/status
    .o_mac_tx_en   (cfg_mac_tx_en),
    .o_mac_rx_en   (cfg_mac_rx_en),
    .o_mac_promisc (cfg_mac_promisc),
    .o_mac_allmulti(cfg_mac_allmulti),
    .o_mac_is_1g   (cfg_mac_is_1g),
    .o_mac_ifg     (cfg_mac_ifg),
    .o_mac_addr    (cfg_mac_addr),
    .o_mc_hash     (cfg_mc_hash),
    .o_phy_reset_n (cfg_phy_reset_n),
    .i_link_up     (i_link_up),
    .i_speed       (speed_sync),
    .i_full_duplex (i_full_duplex),
    // statistics
    .o_stats_snapshot(cfg_stats_snapshot),
    .o_stats_reset   (cfg_stats_reset),
    .i_stats         (stats_counts),
    .i_stats_cap     ({{(32-_ETH_EVENT_COUNTER){1'b0}}, stats_cap_w}),
    // PTP
    .o_ptp_enable      (cfg_ptp_enable),
    .o_ptp_incr        (cfg_ptp_incr),
    .o_ptp_adj         (cfg_ptp_adj),
    .o_ptp_tod_wr      (cfg_ptp_tod_wr),
    .o_ptp_offset      (cfg_ptp_offset),
    .i_clkv_stat       (clkv_stat_w),
    .i_clkv_tucnt      (clkv_tucnt_w),
    .o_ptp_cmd_load    (cfg_ptp_cmd_load),
    .o_ptp_cmd_adjust  (cfg_ptp_cmd_adjust),
    .o_ptp_cmd_snapshot(cfg_ptp_cmd_snapshot),
    .i_ptp_tod         (ptp_tod_rd),
    .i_ptp_tod_valid   (ptp_tod_rd_valid),
    // PPS alarm (0x548..0x55C, #260)
    .o_pps_enable      (cfg_pps_enable),
    .o_pps_target_ns      (cfg_pps_target_ns),
    .o_pps_arm         (cfg_pps_arm),
    .i_pps_target_rd_ns   (pps_target_rd_ns),
    // ADP advertiser identity/control (0x600 group, FR-DISC-*)
    .o_adp_enable         (cfg_adp_enable),
    .o_adp_valid_time     (),
    .o_adp_entity_id      (cfg_adp_entity_id),
    .o_adp_entity_model_id(cfg_adp_entity_model_id),
    .o_adp_entity_caps    (),
    .o_adp_talker_sources (cfg_adp_talker_sources),
    .o_adp_talker_caps    (cfg_adp_talker_caps),
    .o_adp_listener_sinks (cfg_adp_listener_sinks),
    .o_adp_listener_caps  (cfg_adp_listener_caps),
    .o_adp_controller_caps(),
    .i_gptp_gm_id         (gptp_pub_gm_w),
    .i_gptp_parent_id     (gptp_pub_parent_w),
    .i_gptp_pdelay_ns     (gptp_pub_pdelay_w),
    .i_gptp_asp_path      (gptp_pub_path_tail_w),
    .i_gptp_asp_count     (gptp_pub_path_count_w),
    .i_gptp_asp_gen       (gptp_pub_path_gen_w),
    .i_gptp_tap_drop      (gptp_tap_drop_w),
    .i_gptp_rx_drop       (gptp_rx_drop_w),
    .i_gptp_ev_drop       (gptp_ev_drop_w),
    .i_gptp_txts_lost     (gptp_txts_lost_w),
    .i_gptp_lat_ns           (gptp_lat_ns_pub_w),
    .o_adp_gptp_domain    (cfg_adp_gptp_domain),
    .o_adp_current_config (cfg_adp_current_config),
    .o_adp_identify_index (cfg_adp_identify_index),
    .o_adp_interface_index(),
    .o_adp_association_id (),
    .o_adp_advertise_p    (),
    .o_adp_depart_p       (),
    .i_adp_available_index(adp_available_index),
    .i_adp_depart_cnt     (adp_depart_cnt),
    .i_adp_rearm_cnt      (adp_rearm_cnt),
    .i_adp_depart_src     (adp_depart_src),
    .i_adp_sent_cnt       (adp_sent_cnt),
    .i_adp_disc_rx_cnt    (adp_disc_rx_cnt),
    .i_adp_disc_seen_p    (adp_disc_seen_p),
    .i_adp_last_msg       (adp_last_msg),
    .i_adp_state          (adp_state),
    .i_aecp_locked        (aecp_locked),
    .i_aecp_current_config(aecp_current_config),
    .i_aecp_cmd_count     (aecp_cmd_count),
    .i_aecp_resp_count    (aecp_resp_count),
    .i_acmp_cmd_count     (acmp_cmd_count),
    .i_acmp_resp_count    (acmp_resp_count),
    .o_aaf_enable         (cfg_aaf_enable),
    .o_aaf_bypass         (cfg_aaf_bypass),
    .o_acmp_lobs          (cfg_acmp_lobs),
    .i_acmp_probe_armed   (acmp_probe_armed),
    .i_acmp_talker_active (acmp_talker_active),
    //! one bit for each AAF talker
    .i_tlk_gate_v         (8'(aaf_stream_en_w)),
    //! without the CRF output, for which 8 bits would not do in an 8x8 build
    .i_tlk_active_v       (8'(acmp_talker_active_aaf_w)),
    .i_tlk_probe_v        (8'(acmp_probe_armed_v[N_STREAMS-1:0])),
    .i_tlk_lobs_v         (8'(acmp_lobs_v_w[N_STREAMS-1:0])),
    .i_aaf_gate           (aaf_gate),
    .o_aaf_dest_mac       (cfg_aaf_dmac),
    .o_aaf_vid            (cfg_aaf_vid),
    .i_aaf_frames         (aaf_frames_w),
    .i_aaf_pairs          (aaf_pairs_w),
    // SRP
    .o_lwsrp_enable       (cfg_lwsrp_enable),
    .o_lwsrp_talker_en    (cfg_lwsrp_talker_en),
    .o_lwsrp_decl_bypass  (),
    .o_lwsrp_vid          (cfg_lwsrp_vid),
    .o_lwsrp_dest_mac     (),
    .o_lwsrp_max_frame    (),
    .o_lwsrp_interval     (),
    .o_lwsrp_latency      (cfg_lwsrp_latency),
    .i_lwsrp_status       ({lwsrp_rx_drops, lwsrp_tfail_code, 4'd0,
                            lwsrp_ctx_oor_w,
                            lwsrp_tfail_valid, lwsrp_slope_en,
                            lwsrp_stream_gate[0], lwsrp_over_limit,
                            lwsrp_res_active, lwsrp_domain_ok,
                            lwsrp_talker_declared, lwsrp_listener_ready,
                            lwsrp_listener_reg, lwsrp_listener_decl}),
    .i_lwsrp_slope        (lwsrp_idle_slope),
    .i_lwsrp_cnt          ({lwsrp_rx_pdus, lwsrp_tx_count}),
    //! the SRP Domain in use: software follows it and does not set it (Milan 4.2.7.2.1)
    .i_lwsrp_dom          ({7'd0, lwsrp_adopt_valid, lwsrp_op_prio,
                            4'd0, lwsrp_op_vid}),
    //! [31]: the CRF input is bound. [7:6]: the talker of sink 0's stream declared a failure, or an Advertise (#472).
    //! The fields of the old listener state machine are 0
    .i_acmpl_state        ({acmpl1_bound, 3'd0, acmpl_vlan_w, acmpl_tk_avail,
                            acmpl_probing, acmpl_status,
                            lwsrp_ta_failed, lwsrp_ta_registered,
                            acmpl_lstn_declare, acmpl_active,
                            acmpl_bound, acmpl_state}),
    .i_acmpl_talker_lo    (acmpl_talker[31:0]),
    .i_acmpl_talker_hi    (acmpl_talker[63:32]),
    .i_acmpl_cnt          ({acmpl_probe_count, acmpl_cmd_count}),
    .i_acmpl_tuid         ({acmpl_tx_wedge, lwsrp_ta_fail_code, acmpl_tuid}),
    .i_acmpl_dbg          (acmpl_dbg),
    .i_avtprx_tsd         (avtprx_last_tsd),
    .i_i2spb_dbg          (i2spb_dbg_frame),
    .i_ctlr_diag          (aecp_ctlr_diag),
    .i_avtprx_stat        ({sat8_f(avtprx_intr_c), sat8_f(avtprx_unlocked_c),
                            sat8_f(avtprx_locked_c), 7'd0, avtprx_locked}),
    .i_avtprx_frx         (avtprx_frx_c),
    //! the same counters in full, for stream 0 in the window
    .i_avtprx_cnt10       ({avtprx_frx_c, avtprx_early_c, avtprx_late_c,
                            avtprx_unsupp_c, avtprx_tu_c, avtprx_mreset_c,
                            avtprx_seqmm_c, avtprx_intr_c, avtprx_unlocked_c,
                            avtprx_locked_c}),
    .i_avtprx_err         ({sat16_f(avtprx_seqmm_c), sat8_f(avtprx_unsupp_c),
                            sat8_f(avtprx_tu_c)}),
    .i_pcmrx_cnt          ({pcmrx_drops, pcmrx_pdus}),
    .i_pcmrx_ts           (avtprx_last_ts),
    .i_i2spb_stat         ({i2spb_underruns, i2spb_overruns}),
    .o_i2spb_clr_under    (cfg_i2spb_clru),
    .o_i2spb_clr_over     (cfg_i2spb_clro),
    .i_i2spb_trim         ({i2spb_trim, i2spb_fill}),
    .i_maap_stat0         ({maap_conflicts, maap_defends, maap_offset}),
    .i_maap_stat1         ({29'd0, maap_addr_valid, maap_state}),
    .o_maap_enable        (cfg_maap_enable),
    .o_maap_seed_valid    (cfg_maap_seed_valid),
    .o_maap_count         (cfg_maap_count),
    .o_maap_seed_offset   (cfg_maap_seed_offset),
    .o_tone_enable        (cfg_tone_enable),
    .o_tone_att           (cfg_tone_att),
    // link, CRF input and media clock
    .o_sw_link          (cfg_sw_link),
    .o_mac_reinit       (cfg_mac_reinit),
    .o_entity_name8     (),
    .o_lpf_enable       (cfg_lpf_enable),
    .o_crf_en           (cfg_crf_en),
    .o_crf_sid          (cfg_crf_sid),
    .i_crf_delta        (crf_delta_w),
    .i_crf_rate         (crf_rate_w),
    //! the low bits of the counters; GET_COUNTERS answers with all 32
    .i_crf_status       ({crf_pducnt_w[15:0], crf_fmterr_w[7:0],
                          crf_seqerr_w[7:0]}),
    .i_crf_locked       (crf_locked_w),
    .i_mcsrv_stat       (mcsrv_stat_w),
    .i_aafm_stat        (aafm_stat_w),
    .i_aafm_rate        (aafm_rate_w),
    .o_mcsrv_ps_invert  (mcsrv_ps_invert_w),
    .o_mcsrv_auto_repair (mcsrv_auto_repair_w),
    // latency taps, probe, and slips at the media interface: {skipped, repeated} frames (#390)
    .i_ltap_regs        (ltap_regs_w),
    .i_ltap_status      (ltap_status_w),
    .i_aprb_regs        (aprb_regs_w),
    .i_slip_lb          ({lb_skip_cnt_w, lb_dup_cnt_w}),
    .i_slip_tdm         ({tdm_skip_cnt_w, tdm_dup_cnt_w}),
    .i_render_status   (render_status_w),
    .o_ltap_en          (ltap_en_w),
    .o_ltap_clr         (ltap_clr_w),
    .o_chmap_enable     (cfg_chmap_enable),
    .o_chmap_wr_en      (cfg_chmap_wr_en),
    .o_chmap_wr_side    (cfg_chmap_wr_side),
    .o_chmap_wr_addr    (cfg_chmap_wr_addr),
    .o_chmap_wr_data    (cfg_chmap_wr_data),
    .o_chmap_rd_en      (cfg_chmap_rd_en),
    .o_chmap_rd_side    (cfg_chmap_rd_side),
    .o_chmap_rd_addr    (cfg_chmap_rd_addr),
    .i_chmap_rd_data    (cfg_chmap_rd_data),
    .i_chmap_rd_valid   (cfg_chmap_rd_valid),
    .o_crft_en          (cfg_crft_en),
    //! open: the CRF output is tagged when the processor has declared it, and not by software
    .o_crft_class_a     (),
    .o_crft_sid         (cfg_crft_sid),
    .o_crft_dest_mac    (cfg_crft_dmac),
    .i_crft_stat        (crft_stat_w),
    .i_crft_count       (crft_count_w),
    // stream window (0x800)
    .o_lctx_rd_en       (csr_lctx_rd_en_w),
    .o_lctx_rd_addr     (csr_lctx_rd_addr_w),
    .i_lctx_rd_data     (lctx_rd_data_w),
    .i_lctx_rd_valid    (lctx_rd_valid_w),
    .o_lctx_snap_req    (csr_lctx_snap_req_w),
    .i_lctx_snap_ok     (csr_lctx_snap_req_w),
    .o_lctx_wr_p        (csr_lctx_wr_p_w),
    .o_lctx_wr_addr     (csr_lctx_wr_addr_w),
    .o_lctx_wr_data     (csr_lctx_wr_data_w),
    .i_lctx_wr_rdy      (lctx_wr_rdy_w),
    .o_tctx_rd_en       (csr_tctx_rd_en_w),
    .o_tctx_rd_addr     (csr_tctx_rd_addr_w),
    .i_tctx_rd_data     (tctx_rd_data_w),
    .i_tctx_rd_valid    (tctx_rd_valid_w),
    .o_tctx_snap_req    (csr_tctx_snap_req_w),
    .i_tctx_snap_ok     (csr_tctx_snap_req_w),
    .o_tctx_wr_p        (csr_tctx_wr_p_w),
    .o_tctx_wr_addr     (csr_tctx_wr_addr_w),
    .o_tctx_wr_data     (csr_tctx_wr_data_w),
    .i_tctx_wr_rdy      (tctx_wr_rdy_w),
    .o_acmp_tbl_req     (),
    .o_acmp_tbl_idx     (),
    .i_acmp_tbl_gnt     (acmp_tbl_gnt_w),
    .i_acmp_tbl_ctx     (acmp_tbl_ctx_w[316:0]),
    .o_acmp_rest_req    (),
    .o_acmp_rest_idx    (),
    .o_acmp_rest_talker (),
    .o_acmp_rest_tuid   (),
    .o_acmp_rest_ctlr   (),
    .o_acmp_rest_flags  (),
    .i_acmp_rest_ack    (acmp_rest_ack_w),
    .i_acmp_rest_status (acmp_rest_status_w),
    .o_jnl_start        (),
    .o_jnl_wr           (),
    .o_jnl_data         (),
    .o_jnl_end          (),
    .o_jnl_abort        (),
    .i_jnl_stat         (jnl_stat_w),
    .i_jnl_seq          (jnl_seq_w),
    .o_aemp_wdata       (),
    .o_aemp_sel_p       (),
    .o_aemp_field_p     (),
    .o_aemp_data_p      (),
    .o_aemp_commit_p    (),
    .o_aemp_abort_p     (),
    .i_aemp_stat        (aemp_stat_w),
    .o_srp_ctx_req      (),
    .o_srp_ctx_we       (),
    .o_srp_ctx_idx      (),
    .o_srp_ctx_valid    (),
    .o_srp_ctx_dir      (),
    .o_srp_ctx_sid      (),
    .o_srp_ctx_dmac     (),
    .o_srp_ctx_prio_rank(),
    .o_srp_ctx_max_frame(),
    .o_srp_ctx_interval (),
    .o_srp_ctx_latency  (),
    .i_srp_ctx_gnt      (srp_ctx_gnt_w),
    .i_srp_ctx_stolen   (1'b0),
    .i_srp_ctx_rd_sid   (srp_ctx_rd_sid_w),
    .i_srp_ctx_rd_stat  (srp_ctx_rd_stat_w),
    .i_bdbg0            (aecp_bdbg0_w),
    .i_bdbg1            (aecp_bdbg1_w),
    .i_bdbg2            (aecp_bdbg2_w),
    .i_linkg_stat       (linkg_stat_w),
    .i_txarb_diag       (txarb_diag_w),
    .i_mac_reinit       (linkg_reinit_w),
    .o_linkg_dis        (cfg_linkg_dis),
    .o_linkg_freeze     (cfg_linkg_freeze),
    .o_asp_path         (asp_path_w),
    .o_asp_count        (asp_count_w),
    .o_asp_gen          (asp_gen_w),
    .o_tcam_default_pass(cfg_tcam_default_pass),
    .o_tcam_addr_filt_en(cfg_tcam_addr_filt_en),
    .o_tcam_wr_en       (cfg_tcam_wr_en),
    .o_tcam_wr_index    (cfg_tcam_wr_index),
    .o_tcam_wr_valid    (cfg_tcam_wr_valid),
    .o_tcam_wr_key      (cfg_tcam_wr_key),
    .o_tcam_wr_mask     (cfg_tcam_wr_mask),
    .o_tcam_wr_action   (cfg_tcam_wr_action),
    // protocol processor (0x920 window)
    .o_pp_enable        (pp_enable_w),
    .o_pp_restore_go    (pp_restore_go_w),
    .o_pp_req           (pp_req_w),
    .o_pp_we            (pp_we_w),
    .o_pp_addr          (pp_addr_w),
    .o_pp_wdata         (pp_wdata_w),
    .i_pp_rdata         (pp_rdata_w),
    .i_pp_ack           (pp_ack_w),
    .i_pp_err           (pp_err_w),
    .i_pp_restore_busy  (pp_stat_busy_w),
    .i_pp_restore_done  (pp_stat_done_w),
    .i_pp_restore_fail  (pp_stat_fail_w),
    .i_pp_nvm_backed    (pp_nvm_backed_w),
    .i_pp_nvm_blank     (pp_stat_blank_w),
    .i_pp_restore_closed(pp_restore_closed_w),
    .i_pp_restore_rb    (pp_restore_rb_w),
    .i_pp_rs_cause      (pp_rs_cause_w),
    .i_pp_restore_cause (pp_restore_cause_w),
    .i_pp_nvm_alarm     (pp_nvm_alarm_w),
    .i_pp_nvm_dirty     (pp_nvm_dirty_w),
    .i_pp_nvm_stale     (pp_nvm_stale_w),
    .i_pp_nvm_img_valid (pp_nvm_img_valid_w),
    .i_pp_nvm_pend      (pp_nvm_pend_w),
    .i_pp_nvm_verdict   (pp_nvm_verdict_w),
    .o_pp_nvm_csr_sel   (pp_nvm_csr_sel_w),
    .o_pp_nvm_csr_we    (pp_nvm_csr_we_w),
    .o_pp_nvm_csr_addr  (pp_nvm_csr_addr_w),
    .o_pp_nvm_csr_wdata (pp_nvm_csr_wdata_w),
    .i_pp_nvm_csr_rdata (pp_nvm_csr_rdata_w),
    .i_pp_rx_frames     (pp_rx_frames_w),
    .i_pp_rx_drops      (pp_rx_drops_w),
    .i_pp_tx_frames     (pp_tx_frames_w),
    // interrupts
    .i_evt_link_change  (evt_link_change),
    .i_evt_rmon_rollover(stats_rollover),
    .o_eth_guard        (o_eth_guard),
    .o_irq              (csr_irq)
  );

  //! No control frame leaves before the station has its address (#839). Software writes MAC_ADDR_LO and MAC_ADDR_HI
  //! once after a reset, in any order, and tx_sa_ok_w is 1 when both are written. Until then a frame would carry the
  //! reset value or half an address. AWVALID with AWREADY is the cycle in which milan_csr takes a write.
  localparam logic [15:0] MAC_ALO_ADDR_C = 16'h0108;  //! REGISTER_MAP MAC_ADDR_LO
  localparam logic [15:0] MAC_AHI_ADDR_C = 16'h010C;  //! REGISTER_MAP MAC_ADDR_HI
  logic mac_alo_wr_r, mac_ahi_wr_r;
  always_ff @(posedge axis_clk) begin : mac_addr_seq
    if (!axis_resetn) begin
      mac_alo_wr_r <= 1'b0;
      mac_ahi_wr_r <= 1'b0;
    end else if (s_axi_awvalid && s_axi_awready) begin
      if (s_axi_awaddr == MAC_ALO_ADDR_C) mac_alo_wr_r <= 1'b1;
      if (s_axi_awaddr == MAC_AHI_ADDR_C) mac_ahi_wr_r <= 1'b1;
    end
  end : mac_addr_seq
  assign tx_sa_ok_w = mac_alo_wr_r & mac_ahi_wr_r;

  // ---- the PTP hardware clock ----
  //! with the gPTP engine built, it adjusts the clock's rate and offset; software always sets the time
  wire [31:0] eff_ptp_adj_w    = (GPTP_PLANE_EN_P != 1'b0)
                               ? unsigned'(gptp_adj_w)   : cfg_ptp_adj;
  wire [63:0] eff_ptp_offset_w = (GPTP_PLANE_EN_P != 1'b0)
                               ? gptp_step_w             : cfg_ptp_offset;
  wire        eff_ptp_adjust_w = (GPTP_PLANE_EN_P != 1'b0)
                               ? gptp_step_we_w          : cfg_ptp_cmd_adjust;

  //! The engine's slew level, held on for four more cycles: a changed rate takes that long through ptp_sync into the
  //! counter. This counts on gtx_clk being axis_clk. A clock of its own for the PHC needs a real crossing here (#545).
  logic [3:0] gptp_slew_tail_r;
  wire gptp_slew_eff_w = gptp_slew_active_w || (|gptp_slew_tail_r);
  always_ff @(posedge axis_clk) begin : slew_rate_alignment
    if (!axis_resetn) gptp_slew_tail_r <= '0;
    else gptp_slew_tail_r <= {gptp_slew_tail_r[2:0], gptp_slew_active_w};
  end : slew_rate_alignment

  //! The PHC is the counter and the crossing from its registers. The gPTP engine takes the times of its own frames:
  //! arrivals from rx_axis_fabric, departures at the MAC's output, behind the MAC's queues (#360).
  wire        phc_enable_ts_w;
  wire [31:0] phc_incr_ts_w, phc_adj_ts_w;
  wire [63:0] phc_tod_wr_ts_w, phc_offset_ts_w, phc_tod_snap_ts_w;
  wire        phc_load_ts_w, phc_adjust_ts_w, phc_snapshot_ts_w;
  wire        phc_tod_snap_valid_ts_w;
  //! the PPS output (#260); 0 if it is not built
  wire        phc_pps_enable_ts_w, phc_pps_arm_ts_w;
  wire [63:0] phc_pps_target_ns_ts_w, phc_pps_target_live_ns_ts_w;

  //! registers to PHC, and the snapshot back
  ptp_csr_sync #(
    .TS_WIDTH   (64),
    .INCR_WIDTH (32),
    .PPS_P      (PPS_P)
  ) ptp_sync (
    .aclk           (axis_clk),
    .aresetn        (axis_resetn),
    .a_enable       (cfg_ptp_enable),
    .a_incr         (cfg_ptp_incr),
    .a_adj          (eff_ptp_adj_w),
    .a_tod_wr       (cfg_ptp_tod_wr),
    .a_offset       (eff_ptp_offset_w),
    .a_cmd_load     (cfg_ptp_cmd_load),
    .a_cmd_adjust   (eff_ptp_adjust_w),
    .a_cmd_snapshot (cfg_ptp_cmd_snapshot),
    .a_tod_rd       (ptp_tod_rd),
    .a_tod_rd_valid (ptp_tod_rd_valid),
    .a_pps_enable   (cfg_pps_enable),
    .a_pps_target_ns   (cfg_pps_target_ns),
    .a_pps_arm      (cfg_pps_arm),
    .a_pps_target_rd_ns(pps_target_rd_ns),

    .ts_clk         (gtx_clk),
    .ts_resetn      (gtx_resetn),
    .t_enable       (phc_enable_ts_w),
    .t_incr         (phc_incr_ts_w),
    .t_adj          (phc_adj_ts_w),
    .t_tod_wr       (phc_tod_wr_ts_w),
    .t_cmd_load     (phc_load_ts_w),
    .t_offset       (phc_offset_ts_w),
    .t_cmd_adjust   (phc_adjust_ts_w),
    .t_cmd_snapshot (phc_snapshot_ts_w),
    .t_tod_snapshot       (phc_tod_snap_ts_w),
    .t_tod_snapshot_valid (phc_tod_snap_valid_ts_w),
    .t_pps_enable         (phc_pps_enable_ts_w),
    .t_pps_target_ns         (phc_pps_target_ns_ts_w),
    .t_pps_arm            (phc_pps_arm_ts_w),
    .t_pps_target_live_ns    (phc_pps_target_live_ns_ts_w)
  );

  //! gtx_clk is axis_clk in every build, so ptp_now_w is read without a crossing
  timestamp_counter #(
    .COUNTER_WIDTH (64),
    .INCR_WIDTH    (32),
    .FRAC_WIDTH    (24),
    .PPS_P             (PPS_P),
    .PPS_WIDTH_CYC_P (PPS_WIDTH_CYC_P)
  ) ts_counter (
    .clk                  (gtx_clk),
    .resetn               (gtx_resetn),
    .enable_i             (phc_enable_ts_w),
    .incr_i               (phc_incr_ts_w),
    .adj_i                (phc_adj_ts_w),
    .tod_wr_i             (phc_tod_wr_ts_w),
    .cmd_load_i           (phc_load_ts_w),
    .offset_i             (phc_offset_ts_w),
    .cmd_adjust_i         (phc_adjust_ts_w),
    .cmd_snapshot_i       (phc_snapshot_ts_w),
    .pps_enable_i         (phc_pps_enable_ts_w),
    .pps_target_ns_i         (phc_pps_target_ns_ts_w),
    .pps_arm_i            (phc_pps_arm_ts_w),
    .timestamp_out        (ptp_now_w),
    .tod_snapshot_o       (phc_tod_snap_ts_w),
    .tod_snapshot_valid_o (phc_tod_snap_valid_ts_w),
    .pps_o                (pps_o),
    .pps_target_ns_o         (phc_pps_target_live_ns_ts_w)
  );

  // ---- link guard and MAC reset ----
  //! KL_link_guard sees from the PHY's clocks that the link went away and resets the MAC when it is back. Software can
  //! ask for the same reset (LINK_CTRL[1]).
  wire [31:0] linkg_stat_w;
  wire        cfg_linkg_dis, cfg_linkg_freeze;
  wire        linkg_reinit_w, linkg_eth_rst_w, linkg_est_w;
  wire        linkg_epi_start_w, linkg_epi_done_w, linkg_epi_busy_w;
  //! the gPTP engine asks for the same reset, to destroy the frames that it has withdrawn (#360)
  wire        gptp_recov_req_w;

  KL_link_guard link_guard (
    .clk_i        (axis_clk),
    .rst_n        (axis_resetn),
    .rx_tgl_i     (i_ethrx_tgl),
    .tx_tgl_i     (i_ethtx_tgl),
    .act_tgl_i    (i_ethact_tgl),
    .dis_i        (cfg_linkg_dis),
    .freeze_i     (cfg_linkg_freeze),
    .mode_hold_i  (GPTP_MII_SWITCH_P && i_mac_mode_request),
    .mode_grant_o (o_mac_mode_grant),
    .man_reinit_i (cfg_mac_reinit | gptp_recov_req_w),
    .reinit_o     (linkg_reinit_w),
    .eth_rst_o    (linkg_eth_rst_w),
    .link_est_o   (linkg_est_w),
    .stat_o       (linkg_stat_w),
    .epi_start_o  (linkg_epi_start_w),
    .epi_done_o   (linkg_epi_done_w),
    .epi_busy_o   (linkg_epi_busy_w)
  );

  assign eff_link_w = i_link_up & cfg_sw_link &
                      (cfg_linkg_dis | linkg_est_w);
  //! the link without software's word. Nothing reads it: the counters of link changes use eff_link_w
  wire cnt_link_w;
  assign cnt_link_w = i_link_up & (cfg_linkg_dis | linkg_est_w);
  assign o_mac_reinit = linkg_reinit_w;
  assign o_eth_rst    = linkg_eth_rst_w;

  // ---- receive filter by destination address ----
  //! TCAM_CTRL[1] turns it on; before that the default of the table decides. RXFILT_P = 0 builds neither the filter nor
  //! its table: every frame passes, and nothing reads the TCAM registers.
  generate if (RXFILT_P != 0) begin : g_rx_filter
  rx_mac_filter #(.TDATA_WIDTH(TDATA_WIDTH)) rx_filter (
    .clk_i(axis_clk), .rst_n(axis_resetn),
    .addr_filter_en_i(cfg_tcam_addr_filt_en),
    .promisc_i      (cfg_mac_promisc),
    .allmulti_i     (cfg_mac_allmulti),
    //! cfg_mac_addr has the first octet in [7:0], and the filter wants it at the top
    .station_mac_i  ({cfg_mac_addr[7:0],   cfg_mac_addr[15:8],
                      cfg_mac_addr[23:16], cfg_mac_addr[31:24],
                      cfg_mac_addr[39:32], cfg_mac_addr[47:40]}),
    .mc_hash_i      (cfg_mc_hash),
    .default_pass_i (cfg_tcam_default_pass),
    .tcam_wr_en_i   (cfg_tcam_wr_en),
    .tcam_wr_index_i(cfg_tcam_wr_index[3:0]),
    .tcam_wr_valid_i(cfg_tcam_wr_valid),
    .tcam_wr_key_i  (cfg_tcam_wr_key),
    .tcam_wr_mask_i (cfg_tcam_wr_mask),
    .tcam_wr_action_i(cfg_tcam_wr_action),
    .s_tdata (rx_axis_from_mac.tdata),
    .s_tkeep (rx_axis_from_mac.tkeep),
    .s_tvalid(rx_axis_from_mac.tvalid),
    .s_tlast (rx_axis_from_mac.tlast),
    .s_tready(rx_axis_from_mac.tready),
    .m_tdata (rx_axis_fabric.tdata),
    .m_tkeep (rx_axis_fabric.tkeep),
    .m_tvalid(rx_axis_fabric.tvalid),
    .m_tlast (rx_axis_fabric.tlast),
    .m_tready(rx_axis_fabric.tready),
    //! open: nothing here needs the verdict
    .frame_action_o(), .frame_match_o(), .frame_dropped_o()
  );
  end else begin : g_no_rx_filter
    assign rx_axis_fabric.tdata        = rx_axis_from_mac.tdata;
    assign rx_axis_fabric.tkeep        = rx_axis_from_mac.tkeep;
    assign rx_axis_fabric.tvalid       = rx_axis_from_mac.tvalid;
    assign rx_axis_fabric.tlast        = rx_axis_from_mac.tlast;
    assign rx_axis_from_mac.tready  = rx_axis_fabric.tready;
  end endgenerate

  // ---- ADP ----
  //! The processor advertises the entity. It publishes its available_index and no other count, so ADP_DIAG reads 0.
  assign adp_available_index = pp_cd_adp_avail_index_w;
  assign adp_depart_cnt = 8'd0;
  assign adp_rearm_cnt = 8'd0;
  assign adp_depart_src = 2'd0;
  assign adp_sent_cnt = 8'd0;
  assign adp_disc_rx_cnt = 8'd0;
  assign adp_last_msg = 4'd0;
  assign adp_state = 4'd0;
  assign adp_disc_seen_p = 1'b0;

  // ---- faces through which the processor asks for data ----
  //! The counters of the Stream Outputs (Milan v1.2 Table 5.4), one row for each AAF talker and one for the CRF output.
  //! Three of a row's five start again at 0 when the stream starts; the numbers of starts and stops go on.
  wire        aaf_frame_p_w;
  wire [3:0]  aaf_frame_idx_w;
  wire        aaf_frame_tu_w;
  wire        aaf_frame_mr_w;
  wire [N_STREAMS-1:0] aaf_mr_w;
  wire [3:0]  aecp_diag_idx_w;
  wire [5*32-1:0] tkdiag_cnt_w;
  wire [ACMP_SRC_C-1:0] tkd_dirty_p_w /* verilator public_flat_rd */;
  //! GET_COUNTERS
  wire        pp_ctr_req_w;
  wire [15:0] pp_ctr_desc_type_w;
  wire [15:0] pp_ctr_desc_index_w;
  wire  [5:0] pp_ctr_word_w;
  wire [31:0] pp_ctr_data_w;
  wire        pp_ctr_wait_w;
  //! GET_AUDIO_MAP
  wire        pp_amap_req_w;
  wire [15:0] pp_amap_desc_type_w;
  wire [15:0] pp_amap_desc_index_w;
  wire [15:0] pp_amap_map_index_w;
  wire  [1:0] pp_amap_sel_w;
  wire  [7:0] pp_amap_rec_w;
  logic [63:0] pp_amap_data_w;
  wire        pp_amap_wait_w;
  //! ADD_AUDIO_MAPPINGS and REMOVE_AUDIO_MAPPINGS. The processor drives the ppo_ signals, and the server below reads
  //! the pp_ ones. While the restore of the saved maps has the face (amr_own_r), those come from it, and the processor
  //! waits. So a saved map passes the same checks as one from a controller (#637).
  wire        ppo_amap_edit_req_w;
  wire  [2:0] ppo_amap_edit_phase_w;
  wire        ppo_amap_edit_remove_w;
  wire [15:0] ppo_amap_edit_desc_type_w, ppo_amap_edit_desc_index_w;
  wire [15:0] ppo_amap_edit_count_w;
  wire  [7:0] ppo_amap_edit_rec_w;
  wire [63:0] ppo_amap_edit_record_w;
  wire        pp_amap_edit_req_w;
  wire  [2:0] pp_amap_edit_phase_w;
  wire        pp_amap_edit_remove_w;
  wire [15:0] pp_amap_edit_desc_type_w, pp_amap_edit_desc_index_w;
  wire [15:0] pp_amap_edit_count_w;
  wire  [7:0] pp_amap_edit_rec_w;
  wire [63:0] pp_amap_edit_record_w, pp_amap_edit_value_w;
  logic [63:0] pp_amap_edit_data_w;
  wire        pp_amap_edit_wait_w;
  //! the restore's side (block amr_fsm)
  logic        amr_own_r;
  //! hold_r: from the reset to the end of the maps' restore. run_w: the part of it after the processor's own restore.
  //! rb_r: for one cycle, every map goes back to its reset value
  logic        amr_rs_hold_r;
  logic        amr_rs_run_w;
  logic        amr_rb_r;
  logic        amr_ed_req_r;
  logic  [2:0] amr_ed_phase_r;
  logic        amr_ed_remove_r;
  logic [15:0] amr_ed_type_r, amr_ed_index_r, amr_ed_count_r;
  logic  [7:0] amr_ed_rec_r;
  logic [63:0] amr_ed_record_r;
  assign pp_amap_edit_req_w    = amr_own_r ? amr_ed_req_r : ppo_amap_edit_req_w;
  assign pp_amap_edit_phase_w  = amr_own_r ? amr_ed_phase_r : ppo_amap_edit_phase_w;
  assign pp_amap_edit_remove_w = amr_own_r ? amr_ed_remove_r : ppo_amap_edit_remove_w;
  assign pp_amap_edit_desc_type_w  = amr_own_r ? amr_ed_type_r
                                               : ppo_amap_edit_desc_type_w;
  assign pp_amap_edit_desc_index_w = amr_own_r ? amr_ed_index_r
                                               : ppo_amap_edit_desc_index_w;
  assign pp_amap_edit_count_w  = amr_own_r ? amr_ed_count_r : ppo_amap_edit_count_w;
  assign pp_amap_edit_rec_w    = amr_own_r ? amr_ed_rec_r : ppo_amap_edit_rec_w;
  assign pp_amap_edit_record_w = amr_own_r ? amr_ed_record_r : ppo_amap_edit_record_w;
  // GET_STREAM_INFO, GET_AVB_INFO and GET_AS_PATH
  wire        pp_gsi_req_w;
  wire  [1:0] pp_gsi_kind_w;
  wire [15:0] pp_gsi_desc_type_w, pp_gsi_desc_index_w;
  wire  [3:0] pp_gsi_sel_w;
  wire  [7:0] pp_gsi_ord_w;
  wire [63:0] pp_gsi_prop_fmt_w;
  logic [63:0] pp_gsi_data_w;
  wire        pp_gsi_wait_w;
  //! The CRF talker has sent a PDU. An AAF frame in the same cycle goes first, and this event waits for a free cycle.
  logic [31:0] tkd_crfq_r;
  logic        tkd_crf_pend_r;
  wire         tkd_crf_p_w = tkd_crf_pend_r & ~aaf_frame_p_w;
  always_ff @(posedge axis_clk) begin : tkd_crf_evt
    if (!axis_resetn) begin
      tkd_crfq_r     <= 32'd0;
      tkd_crf_pend_r <= 1'b0;
    end else begin
      tkd_crfq_r <= crft_count_w;
      if (crft_count_w != tkd_crfq_r) tkd_crf_pend_r <= 1'b1;
      else if (tkd_crf_p_w)           tkd_crf_pend_r <= 1'b0;
    end
  end : tkd_crf_evt
  //! which rows are sending: the AAF talkers, then the CRF output if the shape has one
  wire [ACMP_SRC_C-1:0] tkd_streaming_w;
  generate if (ACMP_SRC_C > N_STREAMS) begin : g_tkd_crf
    assign tkd_streaming_w = {crft_emit_en_w, aaf_stream_en_w};
  end else begin : g_tkd_nocrf
    assign tkd_streaming_w = aaf_stream_en_w;
  end endgenerate
  // ---- media clock restart: the mr bit ----
  //! A talker toggles mr when the media clock that its timestamps come from is disrupted or changes (IEEE 1722-2016
  //! 4.4.4.3, 10.4.3). mcr_restart_p_w asks for that on every output:
  //!   the followed CRF stream   its receiver loses lock or gets it back (#761), or its own mr toggles
  //!   the followed AAF stream   its meter times out after 100 ms of silence, or its mr toggles (#629)
  //! KL_media_clock_restart sees a change of the source by itself. Only the stream that is followed counts, so the CRF
  //! terms stand behind crf_clk_selected_r; the AAF meter runs only while its stream is selected. A step of the PHC
  //! asks for no restart: it moves the presentation times and not the media clock, and tu reports it (#602).
  //! docs/design/MEDIA_CLOCK_FOLLOWING.md, part (c), has the clauses.
  logic tkd_crflk_q_r;
  always_ff @(posedge axis_clk) begin : mcr_trigger
    if (!axis_resetn) tkd_crflk_q_r <= 1'b0;
    else              tkd_crflk_q_r <= crf_locked_w;
  end : mcr_trigger
  //! public: a bench watches the request
  wire mcr_restart_p_w /* verilator public_flat_rd */ =
       (crf_clk_selected_r
        & ((tkd_crflk_q_r ^ crf_locked_w) | crf_mr_toggle_p_w))
       | aafm_disrupt_p_w | aafm_mr_toggle_p_w;

  //! One level for each output. The CRF talker has one in every shape, because KL_crf_tx is always built and can send
  //! even where the entity has no CRF output. Each stream holds a new value for eight PDUs of its own.
  localparam int MCR_CTX_C = N_STREAMS + 1;
  wire [MCR_CTX_C-1:0] mcr_streaming_w = {cfg_crft_en, aaf_stream_en_w};
  wire [MCR_CTX_C-1:0] mcr_mr_v_w;
  KL_media_clock_restart #(.N_TALKERS_P(MCR_CTX_C)) media_clock_restart (
    .clk_i (axis_clk), .rst_n (axis_resetn),
    .restart_p_i (mcr_restart_p_w),
    //! a change of it is a restart by itself (#74)
    .clk_src_i   (media_clk_src_r),
    .streaming_i (mcr_streaming_w),
    //! each PDU that was sent, AAF or CRF, never both in one cycle
    .frame_p_i   (aaf_frame_p_w | tkd_crf_p_w),
    .frame_idx_i (aaf_frame_p_w ? aaf_frame_idx_w : 4'(N_STREAMS)),
    //! the mr bit that this PDU carried, so the hold counts eight PDUs sent with the new value
    .frame_mr_i  (aaf_frame_p_w ? aaf_frame_mr_w : crft_mr_last_w),
    .mr_o        (mcr_mr_v_w)
  );
  assign aaf_mr_w  = mcr_mr_v_w[N_STREAMS-1:0];
  assign crft_mr_w = mcr_mr_v_w[N_STREAMS];

  //! Milan v1.2 Table 5.4: the counters of each Stream Output that the entity has, from the same events
  KL_talker_diag_ctx #(
    .N_CTX_P    (ACMP_SRC_C),
    .TICK_CYC_P (DIAG_TICK_CYC_P)
  ) talker_diag (
    .clk_i (axis_clk), .rst_n (axis_resetn),
    .streaming_i (tkd_streaming_w),
    .frame_p_i   (aaf_frame_p_w | tkd_crf_p_w),
    .frame_idx_i (aaf_frame_p_w ? aaf_frame_idx_w : 4'(N_STREAMS)),
    //! the tu bit that this PDU carried; the verdict may have changed since
    .tu_i        (aaf_frame_p_w ? aaf_frame_tu_w : crft_tu_last_w),
    .frame_mr_i  (aaf_frame_p_w ? aaf_frame_mr_w : crft_mr_last_w),
    .rd_idx_i    (ctrq_index_r[3:0]),
    .rd_start_o  (tkdiag_cnt_w[0*32 +: 32]),
    .rd_stop_o   (tkdiag_cnt_w[1*32 +: 32]),
    .rd_mreset_o (tkdiag_cnt_w[2*32 +: 32]),
    .rd_tu_o     (tkdiag_cnt_w[3*32 +: 32]),
    .rd_ftx_o    (tkdiag_cnt_w[4*32 +: 32]),
    //! a counter changed, so the processor sends the counters again (#69)
    .dirty_p_o   (tkd_dirty_p_w)
  );

  //! nothing is left in these two blocks
  generate if (ACMP_SRC_C > N_STREAMS) begin : g_aecp_ostrm_crf
  end else begin : g_aecp_ostrm
  end endgenerate

  // ---- registers of the former AECP engine ----
  //! The processor serves AECP and has no output for these, so they read 0.
  assign aecp_bdbg0_w = 32'd0, aecp_bdbg1_w = 32'd0, aecp_bdbg2_w = 32'd0;
  assign aecp_current_config = 16'd0;  //! exported config state is not wired into this legacy CSR
  assign aecp_cmd_count = 16'd0;
  assign aecp_resp_count = 16'd0;
  assign aecp_ctlr_diag = 32'd0;
  assign aemp_stat_w = 32'd0;  //! no AEM patch ingest
  //! What a controller has set for each stream, with a valid bit: presentation offsets, input formats, output formats.
  //! Declared ahead of the first reader (#193).
  logic [ACMP_SRC_C*32-1:0]   pp_aecp_pt_offset_w;
  logic [ACMP_SRC_C-1:0]      pp_aecp_pt_offset_v_w;
  logic [ACMP_SINKS_C*64-1:0] pp_aecp_fmt_in_w;
  logic [ACMP_SINKS_C-1:0]    pp_aecp_fmt_in_v_w;
  logic [ACMP_SRC_C*64-1:0]   pp_aecp_fmt_out_w;
  logic [ACMP_SRC_C-1:0]      pp_aecp_fmt_out_v_w;
  //! the format that stream 0's monitor accepts: the one that a controller set (#67), else the entity's default. It
  //! must not be 0: then no frame would match.
  assign aecp_in0_fmt = pp_aecp_fmt_in_v_w[0]
                        ? pp_aecp_fmt_in_w[63:0] : ADP_STRIN0_FMT_C;
  //! Each output's presentation offset: the one that a controller set (SET_STREAM_INFO, #67; 0 is legal), else the
  //! default.
  always_comb begin : pres_offset_fold
    for (int k = 0; k < ACMP_SRC_C; k++)
      aecp_pres_offset[32*k +: 32] = pp_aecp_pt_offset_v_w[k]
                                     ? pp_aecp_pt_offset_w[32*k +: 32]
                                     : ADP_STROUT_PRES_NS_C[k];
    for (int k = ACMP_SRC_C; k < 16; k++)
      aecp_pres_offset[32*k +: 32] = ADP_STROUT_PRES_NS_C[0];
  end
  //! The AAF talkers use their offsets as set. Only the CRF output's is rounded, up to whole periods of the media
  //! clock: IEEE 1722-2016 10.7 Equation (14). No clause asks that of AAF, where a listener presents each sample at its
  //! own timestamp (#632). GET_STREAM_INFO answers the offset in use (Milan v1.2 5.4.2.10.2), so the CRF output's reads
  //! rounded; the answer to SET_STREAM_INFO has it as set.
  wire [31:0] pres_crf_rb_ns_w;
  //! a legal index in a shape without the CRF output
  localparam int PRES_CRF_SLOT_C = (ACMP_SRC_C > N_STREAMS) ? CRF_TUID_C : 0;
  if (ACMP_SRC_C > N_STREAMS) begin : g_pres_crf
    KL_mtt_round #(
      .N_P        (1),
      .BASE_HZ_P  (AUDIO_IF_FS_HZ_P),
      .RESET_NS_P (ADP_STROUT_PRES_NS_C[PRES_CRF_SLOT_C])
    ) pres_round (
      .clk_i (axis_clk), .rst_n (axis_resetn),
      .raw_ns_i (aecp_pres_offset[32*CRF_TUID_C +: 32]),
      .ofs_ns_o (pres_crf_ns_w),
      .ofs_c_o  (pres_crf_c_w),
      //! one row only
      .rb_row_i (1'b0),
      .rb_ns_o  (pres_crf_rb_ns_w)
    );
  end else begin : g_pres_no_crf
    //! without a CRF output the offset passes as it is, and GET_STREAM_INFO has no such row
    assign pres_crf_ns_w    = aecp_pres_offset[32*CRF_TUID_C +: 32];
    assign pres_crf_c_w     = 1'b0;
    assign pres_crf_rb_ns_w = 32'd0;
  end
  //! The crossbars' map RAMs, written by the block amap_edit_commit. The dyn levels say that the entity has dynamic
  //! maps.
  assign aecp_dmap_wr_p_w    = amap_edit_iwr_p_r;
  assign aecp_dmap_wr_addr_w = amap_edit_iwr_addr_r;
  assign aecp_dmap_wr_word_w = amap_edit_iwr_word_r;
  assign aecp_dmap_dyn_w     = |ADP_DMAP_IN_MASK_C;
  assign aecp_odmap_wr_p_w    = amap_edit_owr_p_r;
  assign aecp_odmap_wr_slot_w = amap_edit_owr_slot_r;
  assign aecp_odmap_wr_word_w = amap_edit_owr_word_r;
  assign aecp_odmap_dyn_w     = |ADP_DMAP_OUT_MASK_C;

  //! the one counter that aecp_diag_idx_w and mon_diag_col_w name
  wire [31:0] mon_diag_q_w;

  // ---- counters of the AVB interface and of the clock domain ----
  //! Milan v1.2 Tables 5.1 and 5.7. Each pair, link up and down, locked and unlocked, counts the two edges of one
  //! registered level that resets to 0. So the first count equals the second or is one more, as 5.3.6.3 and 5.3.11.2
  //! ask.
  //!   link    eff_link_w, the link as the rest of the device sees it, with software's LINK_CTRL bit
  //!   locked  the gPTP time is valid and, while a stream's clock is followed, the servo has locked to it (#629). Milan
  //!           leaves the meaning of locked to the manufacturer.
  //! The count of grandmaster changes takes pp_gm_id_change_p_w: pp_gm_change_p_w would also count a new domain number.

  logic        ctr_link_q_r, ctr_mclk_q_r;
  //! The same conditions count and tell the processor to send the counters again (Milan v1.2 Table 5.22).
  wire ctr_avb_link_edge_w = eff_link_w != ctr_link_q_r;
  wire ctr_mclk_lock_w = ~clkv_tu_w & (~follow_sel_r | mcsrv_locked_w);
  wire ctr_ckd_lock_edge_w = ctr_mclk_lock_w != ctr_mclk_q_r;
  wire ctr_avb_dirty_w = ctr_avb_link_edge_w || pp_gm_id_change_p_w;
  wire ctr_ckd_dirty_w = ctr_ckd_lock_edge_w;
  logic [31:0] ctr_linkup_r, ctr_linkdn_r;
  logic [31:0] ctr_gmchg_r /* verilator public_flat_rd */;
  //! public: the bench milan_dp_mclk reads both
  logic [31:0] ctr_mlock_r   /* verilator public_flat_rd */;
  logic [31:0] ctr_munlock_r /* verilator public_flat_rd */;
  always_ff @(posedge axis_clk or negedge axis_resetn) begin : itf_ctrs
    if (!axis_resetn) begin
      ctr_link_q_r <= 1'b0;
      ctr_mclk_q_r <= 1'b0;
      ctr_linkup_r <= 32'd0;
      ctr_linkdn_r <= 32'd0;
      ctr_gmchg_r  <= 32'd0;
      ctr_mlock_r  <= 32'd0;
      ctr_munlock_r<= 32'd0;
    end else begin
      ctr_link_q_r <= eff_link_w;
      ctr_mclk_q_r <= ctr_mclk_lock_w;
      //! 32 bits, and they wrap to 0, as both clauses say
      if (ctr_avb_link_edge_w &&  eff_link_w) ctr_linkup_r <= ctr_linkup_r + 32'd1;
      if (ctr_avb_link_edge_w && !eff_link_w) ctr_linkdn_r <= ctr_linkdn_r + 32'd1;
      if (pp_gm_id_change_p_w)          ctr_gmchg_r  <= ctr_gmchg_r  + 32'd1;
      if (ctr_ckd_lock_edge_w &&  ctr_mclk_lock_w) ctr_mlock_r  <= ctr_mlock_r  + 32'd1;
      if (ctr_ckd_lock_edge_w && !ctr_mclk_lock_w) ctr_munlock_r<= ctr_munlock_r+ 32'd1;
    end
  end

  //! The answers to GET_COUNTERS. KL_query_pkg has the descriptor types, which the change arbiter below uses too.
  import KL_query_pkg::*;
  wire [15:0] ctrq_index_r;
  wire  [3:0] mon_diag_col_w;
  KL_counter_query #(
      .N_STREAMS     (N_STREAMS),
      .ACMP_SRC_C    (ACMP_SRC_C),
      .ACMP_SINKS_C  (ACMP_SINKS_C),
      .CRF_SNK_IDX_C (CRF_SNK_IDX_C)
    ) u_ctr_query (
      .axis_clk            (axis_clk),
      .axis_resetn         (axis_resetn),
      .pp_ctr_req_w        (pp_ctr_req_w),
      .pp_ctr_desc_type_w  (pp_ctr_desc_type_w),
      .pp_ctr_desc_index_w (pp_ctr_desc_index_w),
      .pp_ctr_word_w       (pp_ctr_word_w),
      .pp_ctr_data_w       (pp_ctr_data_w),
      .pp_ctr_wait_w       (pp_ctr_wait_w),
      .aecp_diag_idx_w     (aecp_diag_idx_w),
      .mon_diag_col_o      (mon_diag_col_w),
      .mon_diag_q_w        (mon_diag_q_w),
      .ctrq_index_o        (ctrq_index_r),
      .tkdiag_cnt_w        (tkdiag_cnt_w),
      .ctr_linkup_r        (ctr_linkup_r),
      .ctr_linkdn_r        (ctr_linkdn_r),
      .ctr_gmchg_r         (ctr_gmchg_r),
      .ctr_mlock_r         (ctr_mlock_r),
      .ctr_munlock_r       (ctr_munlock_r),
      .crf_lockcnt_w       (crf_lockcnt_w),
      .crf_unlockcnt_w     (crf_unlockcnt_w),
      .crf_intrcnt_w       (crf_intrcnt_w),
      .crf_seqerr_w        (crf_seqerr_w),
      .crf_mrcnt_w         (crf_mrcnt_w),
      .crf_tucnt_w         (crf_tucnt_w),
      .crf_fmterr_w        (crf_fmterr_w),
      .crf_latecnt_w       (crf_latecnt_w),
      .crf_earlycnt_w      (crf_earlycnt_w),
      .crf_pducnt_w        (crf_pducnt_w)
    );

  // ---- the channel maps, and GET_AUDIO_MAP ----
  //! A mapping joins one channel of a stream to one cluster of a Stream Port (IEEE 1722.1-2021 7.4.44). The input maps
  //! are amap_in_store_r. The output maps are the capture crossbar's words (cmap_flat_w) with their owners, amap_out_*.
  //!
  //! amap_in_store_r has one byte for each input cluster of the entity, at its port's first cluster (PBASE) plus its
  //! number in the port: [7] mapped, [6] 0 for a stream, [5:3] the stream, [2:0] its channel. An entry with [6] set
  //! reads as not mapped. Every cluster has one channel, number 0. The render crossbar's RAM holds a copy, for the
  //! clusters that it renders (ADP_DMAP_IN_RPHYS_C).
  //!
  //! The sizes come from the entity's shape. The processor looks for the port in the entity's descriptors first, so a
  //! port that is not there never gets this far.
  localparam int AMAP_IN_PORTS_C = ADP_DMAP_IN_NPORTS_C;
  localparam int AMAP_IN_KEYS_C  = ADP_DMAP_IN_KEYS_C;
  localparam int AMAP_IN_KEY_W_C = (AMAP_IN_KEYS_C <= 2)
                                  ? 1 : $clog2(AMAP_IN_KEYS_C);
  localparam logic [15:0] DESC_STREAM_PORT_IN_C = 16'h000E;  //! Table 7-1

  logic [AMAP_IN_KEYS_C*8-1:0] amap_in_store_r;

  localparam int AMAP_OUT_KEYS_C = N_STREAMS * 8;
  localparam int AMAP_OUT_KEY_W_C = (AMAP_OUT_KEYS_C <= 2)
                                   ? 1 : $clog2(AMAP_OUT_KEYS_C);
  localparam int AMAP_OUT_PORTS_C = ADP_DMAP_OUT_NPORTS_C;
  localparam logic [15:0] DESC_STREAM_PORT_OUT_C = 16'h000F;

  //! Which cluster of the port a capture word means, for a word that software writes over the CSR; [16] = found. The
  //! first match in the port's table counts. A source that this build does not have has bit 12 clear, and matches
  //! nothing.
  function automatic logic [16:0] amap_out_cluster(
      input logic [12:0] e, input logic [15:0] port_i);
    logic [16:0] r;
    begin
      r = 17'd0;
      for (int p = 0; p < AMAP_OUT_PORTS_C; p++) begin
        if (port_i == 16'(p)) begin
          for (int c = 0; c < ADP_DMAP_OUT_NSRC_C; c++) begin
            if (!r[16]
                && (c >= 32'(ADP_DMAP_OUT_PCBASE_C[p]))
                && (c < (32'(ADP_DMAP_OUT_PCBASE_C[p])
                         + 32'(ADP_DMAP_OUT_PCLS_C[p])))
                && e[12] && (ADP_DMAP_OUT_CSRC_C[c] == e))
              r = {1'b1, 16'(c - 32'(ADP_DMAP_OUT_PCBASE_C[p]))};
          end
        end
      end
      amap_out_cluster = r;
    end
  endfunction

  KL_map_query #(
      .AMAP_IN_PORTS_C        (AMAP_IN_PORTS_C),
      .AMAP_IN_KEYS_C         (AMAP_IN_KEYS_C),
      .AMAP_OUT_PORTS_C       (AMAP_OUT_PORTS_C),
      .AMAP_OUT_KEYS_C        (AMAP_OUT_KEYS_C),
      .AMAP_OUT_KEY_W_C       (AMAP_OUT_KEY_W_C),
      .DESC_STREAM_PORT_IN_C  (DESC_STREAM_PORT_IN_C),
      .DESC_STREAM_PORT_OUT_C (DESC_STREAM_PORT_OUT_C),
      .ADP_DMAP_IN_PAGE_C     (ADP_DMAP_IN_PAGE_C),
      .ADP_DMAP_IN_MASK_C     (ADP_DMAP_IN_MASK_C),
      .ADP_DMAP_OUT_MASK_C    (ADP_DMAP_OUT_MASK_C),
      .ADP_DMAP_IN_PBASE_C    (ADP_DMAP_IN_PBASE_C),
      .ADP_DMAP_IN_PCLS_C     (ADP_DMAP_IN_PCLS_C),
      .ADP_DMAP_IN_PNMAPS_C   (ADP_DMAP_IN_PNMAPS_C),
      .ADP_DMAP_OUT_PCLS_C    (ADP_DMAP_OUT_PCLS_C)
    ) u_map_query (
      .axis_clk             (axis_clk),
      .axis_resetn          (axis_resetn),
      .pp_amap_req_w        (pp_amap_req_w),
      .pp_amap_desc_type_w  (pp_amap_desc_type_w),
      .pp_amap_desc_index_w (pp_amap_desc_index_w),
      .pp_amap_map_index_w  (pp_amap_map_index_w),
      .pp_amap_sel_w        (pp_amap_sel_w),
      .pp_amap_rec_w        (pp_amap_rec_w),
      .pp_amap_data_w       (pp_amap_data_w),
      .pp_amap_wait_w       (pp_amap_wait_w),
      .amap_in_store_r      (amap_in_store_r),
      .amap_out_owner_v_r   (amap_out_owner_v_r),
      .amap_out_owner_r     (amap_out_owner_r),
      .amap_out_cluster_r   (amap_out_cluster_r),
      .amr_rs_hold_r        (amr_rs_hold_r)
    );

  // ---- ADD_AUDIO_MAPPINGS and REMOVE_AUDIO_MAPPINGS ----
  //! One command is one transaction on the edit face, in phases:
  //!   0  open
  //!   4  judge one mapping
  //!   1  all have passed: is none of the command's output streams sending? If so, keep them from starting
  //!   5  write one mapping
  //!   2  finish, and answer whether a map changed
  //!   3  give up
  //! Nothing is written before every mapping has passed. A mapping that passes leaves a claim, the value that its place
  //! will have, and the command's later mappings are judged against it: two that want different values in one place are
  //! refused, and a REMOVE may name a mapping twice.
  //!
  //! While a transaction is open, software's map writes over the CSR do nothing, so no map changes between the check
  //! and the write. The face waits only for the power-on maps and for the restore of the saved ones. Both end for good,
  //! so a command waits in phase 0 at the latest, and never between two writes.
  logic        amap_edit_seen_r;
  logic  [2:0] amap_edit_seen_phase_r;
  logic  [7:0] amap_edit_seen_rec_r;
  logic        amap_edit_remove_r;
  logic [15:0] amap_edit_type_r, amap_edit_index_r, amap_edit_count_r;
  logic        amap_edit_changed_r;
  logic [AMAP_IN_KEYS_C-1:0] amap_edit_iclaim_v_r;
  logic [AMAP_IN_KEYS_C*8-1:0] amap_edit_iclaim_word_r;
  logic [AMAP_IN_KEYS_C*8-1:0] amap_edit_iclaim_expect_r;
  logic [N_STREAMS*8-1:0] amap_edit_oclaim_v_r;
  logic [N_STREAMS*8*13-1:0] amap_edit_oclaim_word_r;
  logic [N_STREAMS*8*13-1:0] amap_edit_oclaim_expect_r;
  logic [N_STREAMS*8*16-1:0] amap_edit_oclaim_cluster_r;
  wire [N_STREAMS-1:0] amap_edit_out_claim_stream_w;
  for (genvar ar = 0; ar < N_STREAMS; ar++) begin : g_amap_edit_resv
    assign amap_edit_out_claim_stream_w[ar] =
        |amap_edit_oclaim_v_r[ar*8 +: 8];
  end

  wire [15:0] amap_edit_si_w = pp_amap_edit_record_w[63:48];
  wire [15:0] amap_edit_sc_w = pp_amap_edit_record_w[47:32];
  wire [15:0] amap_edit_co_w = pp_amap_edit_record_w[31:16];
  wire [15:0] amap_edit_cc_w = pp_amap_edit_record_w[15:0];

  //! The capture word of one cluster of a port; [13] = the port has that cluster. Bit 12 is 0 if this build does not
  //! have the source: the mapping is stored and reads back all the same.
  function automatic logic [13:0] amap_edit_out_encode(
      input logic [15:0] off_i, input logic [15:0] port_i);
    logic [13:0] r;
    begin
      r = 14'd0;
      for (int p = 0; p < AMAP_OUT_PORTS_C; p++) begin
        if ((port_i == 16'(p))
            && (32'(off_i) < 32'(ADP_DMAP_OUT_PCLS_C[p]))) begin
          for (int c = 0; c < ADP_DMAP_OUT_NSRC_C; c++) begin
            if (c == (32'(ADP_DMAP_OUT_PCBASE_C[p]) + 32'(off_i)))
              r = {1'b1, ADP_DMAP_OUT_CSRC_C[c]};
          end
        end
      end
      amap_edit_out_encode = r;
    end
  endfunction

  logic        amap_edit_context_w, amap_edit_dynamic_w;
  logic        amap_edit_commit_ok_w;
  logic        amap_edit_accept_w, amap_edit_in_key_v_w, amap_edit_out_key_v_w;
  logic [AMAP_IN_KEY_W_C-1:0]  amap_edit_in_key_w;
  logic [AMAP_OUT_KEY_W_C-1:0] amap_edit_out_key_w;
  logic  [7:0] amap_edit_in_word_w, amap_edit_in_live_w;
  logic [12:0] amap_edit_out_word_w, amap_edit_out_live_w;
  logic        amap_edit_out_owner_v_w;
  logic [15:0] amap_edit_out_owner_w;
  logic [15:0] amap_edit_out_cluster_w;
  logic [13:0] amap_edit_out_enc_w;

  //! The word depends on the request alone, and its search is the slowest part of judging a mapping (#927). The
  //! processor may raise req in the cycle in which the fields change, so there it is combinational. KL_mbx_cdc_window
  //! has the fields steady one clock before req, so the split build registers the word and loses no cycle.
  generate if (CTRL_SPLIT_P == 0) begin : g_af_amap_enc
    assign amap_edit_out_enc_w = amap_edit_out_encode(amap_edit_co_w,
                                                      pp_amap_edit_desc_index_w);
  end else begin : g_sp_amap_enc
    logic [13:0] enc_r;
    always_ff @(posedge axis_clk or negedge axis_resetn) begin : amap_edit_enc_reg
      if (!axis_resetn) enc_r <= 14'd0;
      else              enc_r <= amap_edit_out_encode(amap_edit_co_w,
                                                      pp_amap_edit_desc_index_w);
    end : amap_edit_enc_reg
    assign amap_edit_out_enc_w = enc_r;
  end endgenerate

  always_comb begin : amap_edit_validate
    int unsigned ikey_c, okey_c, ipbase_c, ipcls_c;
    logic [7:0] ibase_c, iexpect_c;
    logic [12:0] obase_c, oexpect_c;
    logic [15:0] obase_cluster_c;
    logic istream_ok_c, ostream_ok_c, ostreaming_c;
    logic iclaim_c, oclaim_c;

    pp_amap_edit_data_w = 64'd0;
    amap_edit_dynamic_w = 1'b0;
    amap_edit_context_w = amap_edit_txn_active_r
                          && (pp_amap_edit_remove_w == amap_edit_remove_r)
                          && (pp_amap_edit_desc_type_w == amap_edit_type_r)
                          && (pp_amap_edit_desc_index_w == amap_edit_index_r)
                          && (pp_amap_edit_count_w == amap_edit_count_r);
    amap_edit_commit_ok_w = amap_edit_context_w;
    if (pp_amap_edit_desc_type_w == DESC_STREAM_PORT_OUT_C) begin
      amap_edit_commit_ok_w = amap_edit_context_w
                              && (32'(pp_amap_edit_desc_index_w)
                                  < AMAP_OUT_PORTS_C);
      for (int k = 0; k < N_STREAMS*8; k++) begin
        if (amap_edit_oclaim_v_r[k]
            && tkd_streaming_w[k/8])
          amap_edit_commit_ok_w = 1'b0;
      end
    end
    amap_edit_accept_w = 1'b0;
    amap_edit_in_key_v_w = 1'b0;
    amap_edit_out_key_v_w = 1'b0;
    amap_edit_in_key_w = '0;
    amap_edit_out_key_w = '0;
    amap_edit_in_word_w = {1'b1, 1'b0, amap_edit_si_w[2:0],
                           amap_edit_sc_w[2:0]};
    amap_edit_out_word_w = amap_edit_out_enc_w[12:0];
    amap_edit_in_live_w = 8'd0;
    amap_edit_out_live_w = 13'd0;
    amap_edit_out_owner_v_w = 1'b0;
    amap_edit_out_owner_w = 16'd0;
    amap_edit_out_cluster_w = 16'd0;
    ikey_c = 0;
    okey_c = 0;
    ipbase_c = 0;
    ipcls_c = 0;
    ibase_c = 8'd0;
    iexpect_c = 8'd0;
    obase_c = 13'd0;
    oexpect_c = 13'd0;
    obase_cluster_c = 16'd0;
    istream_ok_c = 1'b0;
    ostream_ok_c = 1'b0;
    ostreaming_c = 1'b0;
    iclaim_c = 1'b0;
    oclaim_c = 1'b0;

    for (int p = 0; p < AMAP_IN_PORTS_C; p++) begin
      if (pp_amap_edit_desc_index_w == 16'(p)) begin
        ipbase_c = 32'(ADP_DMAP_IN_PBASE_C[p]);
        ipcls_c = 32'(ADP_DMAP_IN_PCLS_C[p]);
      end
    end
    //! A channel must exist in the build (SCH) and in the format that the stream has now (IEEE 1722.1-2021 7.4.45.2,
    //! #67). Without the second, a mapping could name a channel that an earlier SET_STREAM_FORMAT took away.
    for (int s = 0; s < ADP_DMAP_IN_NSTRIN_C; s++) begin
      if ((amap_edit_si_w == 16'(s)) && ADP_DMAP_IN_SAAF_C[s]
          && (32'(amap_edit_sc_w) < 32'(ADP_DMAP_IN_SCH_C[s]))
          && ((s >= ACMP_SINKS_C) || !pp_aecp_fmt_in_v_w[s]
              || (32'(amap_edit_sc_w)
                  < 32'(pp_aecp_fmt_in_w[64*s + 22 +: 10]))))
        istream_ok_c = 1'b1;
    end
    for (int s = 0; s < AMAP_OUT_PORTS_C; s++) begin
      if ((amap_edit_si_w == 16'(s))
          && (32'(amap_edit_sc_w) < 32'(ADP_DMAP_OUT_SCH_C[s]))
          && ((s >= ACMP_SRC_C) || !pp_aecp_fmt_out_v_w[s]
              || (32'(amap_edit_sc_w)
                  < 32'(pp_aecp_fmt_out_w[64*s + 22 +: 10]))))
        ostream_ok_c = 1'b1;
    end
    for (int s = 0; s < N_STREAMS; s++) begin
      if (amap_edit_si_w == 16'(s))
        ostreaming_c = tkd_streaming_w[s];
    end

    if ((pp_amap_edit_desc_type_w == DESC_STREAM_PORT_IN_C)
        && (32'(pp_amap_edit_desc_index_w) < AMAP_IN_PORTS_C)
        && (pp_amap_edit_desc_index_w < 16'd64)) begin
      amap_edit_dynamic_w =
          ADP_DMAP_IN_MASK_C[pp_amap_edit_desc_index_w[5:0]];
    end else if ((pp_amap_edit_desc_type_w == DESC_STREAM_PORT_OUT_C)
                 && (32'(pp_amap_edit_desc_index_w) < AMAP_OUT_PORTS_C)
                 && (pp_amap_edit_desc_index_w < 16'd64)) begin
      amap_edit_dynamic_w =
          ADP_DMAP_OUT_MASK_C[pp_amap_edit_desc_index_w[5:0]];
    end

    if ((pp_amap_edit_desc_type_w == DESC_STREAM_PORT_IN_C)
        && amap_edit_dynamic_w && (amap_edit_cc_w == 16'd0)
        && (32'(amap_edit_co_w) < ipcls_c)
        && istream_ok_c
        && (amap_edit_si_w < 16'd8) && (amap_edit_sc_w < 16'd8)) begin
      ikey_c = ipbase_c + 32'(amap_edit_co_w);
      if (ikey_c < AMAP_IN_KEYS_C) begin
        amap_edit_in_key_v_w = 1'b1;
        amap_edit_in_key_w = AMAP_IN_KEY_W_C'(ikey_c);
        amap_edit_in_live_w = amap_in_store_r[ikey_c*8 +: 8];
        iclaim_c = amap_edit_iclaim_v_r[ikey_c];
        ibase_c = iclaim_c ? amap_edit_iclaim_word_r[ikey_c*8 +: 8]
                           : amap_in_store_r[ikey_c*8 +: 8];
        iexpect_c = amap_edit_iclaim_expect_r[ikey_c*8 +: 8];
        if (!pp_amap_edit_remove_w)
          amap_edit_accept_w = iclaim_c
                               ? (ibase_c == amap_edit_in_word_w)
                               : (!ibase_c[7]
                                  || (ibase_c == amap_edit_in_word_w));
        else
          amap_edit_accept_w = iclaim_c
                               ? ((ibase_c == 8'd0)
                                  && (iexpect_c == amap_edit_in_word_w))
                               : (ibase_c == amap_edit_in_word_w);
      end
    end else if ((pp_amap_edit_desc_type_w == DESC_STREAM_PORT_OUT_C)
                 && amap_edit_dynamic_w && amap_edit_out_enc_w[13]
                 && (amap_edit_cc_w == 16'd0)
                 && (32'(amap_edit_si_w) < N_STREAMS)
                 && (amap_edit_sc_w < 16'd8) && ostream_ok_c) begin
      okey_c = 32'(amap_edit_si_w) * 8 + 32'(amap_edit_sc_w);
      if (okey_c < N_STREAMS*8) begin
        amap_edit_out_key_v_w = 1'b1;
        amap_edit_out_key_w = AMAP_OUT_KEY_W_C'(okey_c);
        amap_edit_out_live_w = cmap_flat_w[okey_c*13 +: 13];
        amap_edit_out_owner_v_w = amap_out_owner_v_r[okey_c];
        amap_edit_out_owner_w = amap_out_owner_r[okey_c*16 +: 16];
        amap_edit_out_cluster_w = amap_out_cluster_r[okey_c*16 +: 16];
        oclaim_c = amap_edit_oclaim_v_r[okey_c];
        obase_c = oclaim_c ? amap_edit_oclaim_word_r[okey_c*13 +: 13]
                           : cmap_flat_w[okey_c*13 +: 13];
        obase_cluster_c = oclaim_c
                          ? amap_edit_oclaim_cluster_r[okey_c*16 +: 16]
                          : amap_out_cluster_r[okey_c*16 +: 16];
        oexpect_c = amap_edit_oclaim_expect_r[okey_c*13 +: 13];
        if (!pp_amap_edit_remove_w)
          amap_edit_accept_w = !ostreaming_c
                               && (oclaim_c
                               ? ((obase_c == amap_edit_out_word_w)
                                  && (obase_cluster_c == amap_edit_co_w))
                               : (!amap_edit_out_owner_v_w
                                  || (amap_edit_out_owner_v_w
                                      && (amap_edit_out_owner_w
                                          == pp_amap_edit_desc_index_w)
                                      && (amap_edit_out_cluster_w
                                          == amap_edit_co_w)
                                      && (obase_c == amap_edit_out_word_w))));
        else
          amap_edit_accept_w = !ostreaming_c
                               && (oclaim_c
                               ? ((obase_c == 13'd0)
                                  && (oexpect_c == amap_edit_out_word_w)
                                  && (obase_cluster_c == amap_edit_co_w))
                               : (amap_edit_out_owner_v_w
                                  && (amap_edit_out_owner_w
                                      == pp_amap_edit_desc_index_w)
                                  && (amap_edit_out_cluster_w
                                      == amap_edit_co_w)
                                  && (obase_c == amap_edit_out_word_w)));
      end
    end

    unique case (pp_amap_edit_phase_w)
      3'd0: pp_amap_edit_data_w[0] = amap_edit_dynamic_w;
      3'd1: pp_amap_edit_data_w[0] = amap_edit_commit_ok_w;
      3'd2: pp_amap_edit_data_w[0] = amap_edit_context_w
                                            && amap_edit_changed_r;
      3'd3: pp_amap_edit_data_w[0] = 1'b1;
      3'd4: pp_amap_edit_data_w[0] = amap_edit_context_w
                                            && (pp_amap_edit_rec_w
                                                < amap_edit_count_r[7:0])
                                            && amap_edit_accept_w;
      3'd5: pp_amap_edit_data_w[0] = amap_edit_context_w;
      default: pp_amap_edit_data_w = 64'd0;
    endcase
  end : amap_edit_validate

  assign pp_amap_edit_wait_w = amap_boot_busy_w;

  //! A new step of the face: req rises, or the phase or the mapping's number changes while it stands.
  logic amap_edit_beat_w;
  logic amap_edit_in_change_w, amap_edit_out_change_w;
  logic amap_edit_live_wr_p;
  assign amap_edit_beat_w = pp_amap_edit_req_w
                           && (!amap_edit_seen_r
                               || (amap_edit_seen_phase_r != pp_amap_edit_phase_w)
                               || (amap_edit_seen_rec_r != pp_amap_edit_rec_w));
  assign amap_edit_in_change_w = amap_edit_in_key_v_w
      && amap_edit_iclaim_v_r[amap_edit_in_key_w]
      && (amap_edit_in_live_w
          != amap_edit_iclaim_word_r[amap_edit_in_key_w*8 +: 8]);
  assign amap_edit_out_change_w = amap_edit_out_key_v_w
      && amap_edit_oclaim_v_r[amap_edit_out_key_w]
      && ((amap_edit_out_live_w
           != amap_edit_oclaim_word_r[amap_edit_out_key_w*13 +: 13])
          || (amap_edit_out_owner_v_w != !amap_edit_remove_r)
          || (!amap_edit_remove_r
              && ((amap_edit_out_owner_w != amap_edit_index_r)
                  || (amap_edit_out_cluster_w
                      != amap_edit_oclaim_cluster_r[
                           amap_edit_out_key_w*16 +: 16]))));
  //! a change that must be saved; what the restore of the saved maps writes is none
  assign amap_edit_live_wr_p = axis_resetn && amap_edit_beat_w && !amr_own_r
      && (pp_amap_edit_phase_w == 3'd5) && amap_edit_context_w
      && (amap_edit_in_change_w || amap_edit_out_change_w);

  wire [12:0] cfg_cmap_entry_w = {cfg_chmap_wr_data[15],
                                   cfg_chmap_wr_data[8],
                                   cfg_chmap_wr_data[14:12],
                                   cfg_chmap_wr_data[7:4],
                                   cfg_chmap_wr_data[3:0]};
  wire [15:0] cfg_cmap_port_w = 16'(32'(cfg_chmap_wr_addr) / 8);
  wire [16:0] cfg_cmap_cluster_w = amap_out_cluster(cfg_cmap_entry_w,
                                                    cfg_cmap_port_w);

  // ---- the maps at power-on (#658) ----
  //! At power-on, channel c of each stream maps to cluster c of its own port, as far as the stream, the port and the
  //! format have both. A controller could have added each of these mappings. They are the stores' reset value.
  //!
  //! amap_boot_r is 1 from the reset until the processor's restore has ended. Until then the stores follow the formats:
  //! if a restored format has fewer channels, the mappings of the missing ones go away (Milan v1.2 5.4.2.7). No
  //! controller can be registered yet, so nobody is told, and nothing is saved.
  //!
  //! amap_boot_walk copies the stores to the crossbars' RAMs, one place a cycle, over and over, and once more after
  //! that end. Meanwhile edits wait and software's map writes do nothing, so stores and RAMs agree before the first
  //! edit. The restore of the saved maps (KL_map_records) follows and holds both off in the same way.

  //! the channels of a stream's default format; 0 for a stream that is not there
  function automatic logic [9:0] amap_decl_ch(input logic out_i,
                                              input int s_i);
    logic [9:0] r;
    r = 10'd0;
    for (int k = 0; k < ADP_STRIN_NFMT_C; k++)
      if (!out_i && (k == s_i)) r = ADP_STRIN_FMT_C[k][31:22];
    for (int k = 0; k < ADP_STROUT_NFMT_C; k++)
      if (out_i && (k == s_i)) r = ADP_STROUT_FMT_C[k][31:22];
    return r;
  endfunction

  //! the input maps at power-on
  function automatic logic [AMAP_IN_KEYS_C*8-1:0] amap_in_image();
    logic [AMAP_IN_KEYS_C*8-1:0] r;
    r = '0;
    for (int p = 0; p < AMAP_IN_PORTS_C; p++)
      for (int c = 0; c < 8; c++)
        if (ADP_DMAP_IN_MASK_C[p] && (p < 8) && (p < ADP_DMAP_IN_NSTRIN_C)
            && ADP_DMAP_IN_SAAF_C[p]
            && (c < 32'(ADP_DMAP_IN_PCLS_C[p]))
            && (c < 32'(ADP_DMAP_IN_SCH_C[p]))
            && (c < 32'(amap_decl_ch(1'b0, p)))
            && ((32'(ADP_DMAP_IN_PBASE_C[p]) + c) < AMAP_IN_KEYS_C))
          r[(32'(ADP_DMAP_IN_PBASE_C[p]) + c)*8 +: 8] = {2'b10, 3'(p), 3'(c)};
    if (INPUT_LOOPBACK_P != 0)
      for (int p = 0; p < AMAP_IN_PORTS_C; p++)
        for (int c = 0; c < 8; c++)
          if ((INPUT_LOOP_FIRST_C + 8*p + c < AMAP_IN_KEYS_C)
              && (c < 32'(ADP_DMAP_IN_SCH_C[p]))
              && (c < 32'(amap_decl_ch(1'b0, p))))
            r[(INPUT_LOOP_FIRST_C + 8*p + c)*8 +: 8] = {2'b10, 3'(p), 3'(c)};
    return r;
  endfunction

  //! the output places that are mapped at power-on
  function automatic logic [AMAP_OUT_KEYS_C-1:0] amap_out_image();
    logic [AMAP_OUT_KEYS_C-1:0] r;
    r = '0;
    for (int p = 0; p < AMAP_OUT_PORTS_C; p++)
      for (int c = 0; c < 8; c++)
        if (ADP_DMAP_OUT_MASK_C[p] && (p < N_STREAMS)
            && (c < 32'(ADP_DMAP_OUT_PCLS_C[p]))
            && (c < 32'(ADP_DMAP_OUT_SCH_C[p]))
            && (c < 32'(amap_decl_ch(1'b1, p)))
            && ((32'(ADP_DMAP_OUT_PCBASE_C[p]) + c) < ADP_DMAP_OUT_NSRC_C))
          r[p*8 + c] = 1'b1;
    return r;
  endfunction

  //! their capture words
  function automatic logic [AMAP_OUT_KEYS_C*13-1:0] amap_out_words();
    logic [AMAP_OUT_KEYS_C*13-1:0] r;
    r = '0;
    for (int p = 0; p < AMAP_OUT_PORTS_C; p++)
      for (int c = 0; c < 8; c++)
        if ((p < N_STREAMS)
            && ((32'(ADP_DMAP_OUT_PCBASE_C[p]) + c) < ADP_DMAP_OUT_NSRC_C))
          r[(p*8 + c)*13 +: 13] =
              ADP_DMAP_OUT_CSRC_C[32'(ADP_DMAP_OUT_PCBASE_C[p]) + c];
    return r;
  endfunction

  localparam logic [AMAP_IN_KEYS_C*8-1:0] AMAP_IN_IMAGE_C = amap_in_image();
  localparam logic [AMAP_OUT_KEYS_C-1:0] AMAP_OUT_IMAGE_C = amap_out_image();
  localparam logic [AMAP_OUT_KEYS_C*13-1:0] AMAP_OUT_WORDS_C = amap_out_words();

  //! the port and the cluster of each mapped output place; 0 for the others
  function automatic logic [AMAP_OUT_KEYS_C*16-1:0] amap_out_owner_of(
      input logic [AMAP_OUT_KEYS_C-1:0] v_i);
    logic [AMAP_OUT_KEYS_C*16-1:0] r;
    for (int k = 0; k < AMAP_OUT_KEYS_C; k++)
      r[k*16 +: 16] = v_i[k] ? 16'(k / 8) : 16'd0;
    return r;
  endfunction
  function automatic logic [AMAP_OUT_KEYS_C*16-1:0] amap_out_cluster_of(
      input logic [AMAP_OUT_KEYS_C-1:0] v_i);
    logic [AMAP_OUT_KEYS_C*16-1:0] r;
    for (int k = 0; k < AMAP_OUT_KEYS_C; k++)
      r[k*16 +: 16] = v_i[k] ? 16'(k % 8) : 16'd0;
    return r;
  endfunction

  //! each stream's channels in the format that it has now
  logic [9:0] amap_in_ch_w  [AMAP_IN_PORTS_C];
  logic [9:0] amap_out_ch_w [N_STREAMS];
  always_comb begin : amap_boot_channels
    for (int s = 0; s < AMAP_IN_PORTS_C; s++) begin
      amap_in_ch_w[s] = amap_decl_ch(1'b0, s);
      if ((s < ACMP_SINKS_C) && pp_aecp_fmt_in_v_w[s])
        amap_in_ch_w[s] = pp_aecp_fmt_in_w[64*s + 22 +: 10];
    end
    for (int s = 0; s < N_STREAMS; s++) begin
      amap_out_ch_w[s] = amap_decl_ch(1'b1, s);
      if ((s < ACMP_SRC_C) && pp_aecp_fmt_out_v_w[s])
        amap_out_ch_w[s] = pp_aecp_fmt_out_w[64*s + 22 +: 10];
    end
  end : amap_boot_channels

  //! the power-on maps, less the channels that these formats do not have
  logic [AMAP_IN_KEYS_C*8-1:0] amap_in_boot_w;
  logic [AMAP_OUT_KEYS_C-1:0]  amap_out_boot_w;
  always_comb begin : amap_boot_clip
    amap_in_boot_w = '0;
    for (int k = 0; k < AMAP_IN_KEYS_C; k++)
      for (int s = 0; s < AMAP_IN_PORTS_C; s++)
        if (AMAP_IN_IMAGE_C[k*8 + 7]
            && (32'(AMAP_IN_IMAGE_C[k*8 + 3 +: 3]) == s)
            && (32'(AMAP_IN_IMAGE_C[k*8 +: 3]) < 32'(amap_in_ch_w[s])))
          amap_in_boot_w[k*8 +: 8] = AMAP_IN_IMAGE_C[k*8 +: 8];
    amap_out_boot_w = '0;
    for (int k = 0; k < AMAP_OUT_KEYS_C; k++)
      if (AMAP_OUT_IMAGE_C[k] && ((k % 8) < 32'(amap_out_ch_w[k / 8])))
        amap_out_boot_w[k] = 1'b1;
  end : amap_boot_clip

  //! The walk over the places: amap_boot_r until the restore's end, amap_boot_last_r for one more pass from 0, and
  //! amap_boot_drain_r for the cycle in which the last write reaches the RAM.
  localparam int AMAP_BOOT_KEYS_C = (AMAP_IN_KEYS_C > AMAP_OUT_KEYS_C)
                                  ? AMAP_IN_KEYS_C : AMAP_OUT_KEYS_C;
  localparam int AMAP_BOOT_KW_C = (AMAP_BOOT_KEYS_C <= 2)
                                ? 1 : $clog2(AMAP_BOOT_KEYS_C);
  logic                      amap_boot_r, amap_boot_last_r, amap_boot_drain_r;
  logic [AMAP_BOOT_KW_C-1:0] amap_boot_k_r;
  wire amap_boot_wrap_w = (32'(amap_boot_k_r) == AMAP_BOOT_KEYS_C - 1);
  wire amap_boot_wr_w   = amap_boot_r || amap_boot_last_r;
  //! edits wait for the walk, and then for the restore of the saved maps
  wire amap_sweep_busy_w = amap_boot_wr_w || amap_boot_drain_r;
  assign amap_boot_busy_w = amap_sweep_busy_w || amr_rs_hold_r;

  always_ff @(posedge axis_clk or negedge axis_resetn) begin : amap_boot_walk
    if (!axis_resetn) begin
      amap_boot_r       <= 1'b1;
      amap_boot_last_r  <= 1'b0;
      amap_boot_drain_r <= 1'b0;
      amap_boot_k_r     <= '0;
    end else begin
      amap_boot_drain_r <= amap_boot_last_r && amap_boot_wrap_w;
      if (amap_boot_r && (pp_restore_done_w || pp_restore_closed_w)) begin
        amap_boot_r      <= 1'b0;
        amap_boot_last_r <= 1'b1;
        amap_boot_k_r    <= '0;
      end else if (amr_rb_r) begin
        //! the stores go back to the power-on maps in this cycle (#637), so one more pass takes them to the RAMs
        amap_boot_k_r    <= '0;
        amap_boot_last_r <= amr_rb_r;
      end else if (amap_boot_wr_w) begin
        amap_boot_k_r <= amap_boot_wrap_w ? '0
                                          : amap_boot_k_r + AMAP_BOOT_KW_C'(1);
        if (amap_boot_wrap_w) amap_boot_last_r <= 1'b0;
      end
    end
  end : amap_boot_walk

  //! what the walk writes: an input to its place in the render RAM, if it has one; an output's capture word, 0 if not
  //! mapped
  logic        amap_boot_iwr_w, amap_boot_owr_w;
  logic  [5:0] amap_boot_iaddr_w;
  logic  [7:0] amap_boot_iword_w;
  logic [12:0] amap_boot_oword_w;
  always_comb begin : amap_boot_slot
    amap_boot_iwr_w = 1'b0;
    amap_boot_iaddr_w = 6'd0;
    amap_boot_iword_w = 8'd0;
    amap_boot_owr_w = 1'b0;
    amap_boot_oword_w = 13'd0;
    for (int k = 0; k < AMAP_IN_KEYS_C; k++)
      if ((32'(amap_boot_k_r) == k) && aecp_dmap_dyn_w
          && ADP_DMAP_IN_RPHYS_C[k][6]) begin
        amap_boot_iwr_w = 1'b1;
        amap_boot_iaddr_w = ADP_DMAP_IN_RPHYS_C[k][5:0];
        amap_boot_iword_w = amap_in_store_r[k*8 +: 8];
      end
    for (int k = 0; k < AMAP_OUT_KEYS_C; k++)
      if ((32'(amap_boot_k_r) == k) && aecp_odmap_dyn_w) begin
        amap_boot_owr_w = 1'b1;
        amap_boot_oword_w = amap_out_owner_v_r[k]
                          ? AMAP_OUT_WORDS_C[k*13 +: 13] : 13'd0;
      end
  end : amap_boot_slot

  if (INPUT_LOOPBACK_P != 0) begin : g_input_invalidation
    logic invalidate_r;
    wire edit_change_w = pp_amap_edit_req_w && amap_edit_beat_w
        && (pp_amap_edit_phase_w == 3'd5)
        && amap_edit_context_w && amap_edit_in_change_w;
    wire direct_change_w = !pp_amap_edit_req_w && !amap_edit_txn_active_r
        && !amap_boot_busy_w && !aecp_locked
        && cfg_chmap_wr_en && !cfg_chmap_wr_side
        && (32'(cfg_chmap_wr_addr) < AMAP_IN_KEYS_C)
        && (amap_in_store_r[32'(cfg_chmap_wr_addr)*8 +: 8]
            != {cfg_chmap_wr_data[15], cfg_chmap_wr_data[12],
                cfg_chmap_wr_data[6:4], cfg_chmap_wr_data[2:0]});
    wire restore_change_w = (amap_boot_r || amr_rb_r)
        && (amap_in_store_r != amap_in_boot_w);
    always_ff @(posedge axis_clk or negedge axis_resetn) begin : invalidate_input
      if (!axis_resetn) invalidate_r <= 1'b1;
      else invalidate_r <= edit_change_w || direct_change_w || restore_change_w;
    end : invalidate_input
    assign input_loop_invalidate_w = invalidate_r;
  end else begin : g_no_input_invalidation
    assign input_loop_invalidate_w = 1'b0;
  end

  always_ff @(posedge axis_clk or negedge axis_resetn) begin : amap_edit_commit
    if (!axis_resetn) begin
      amap_edit_seen_r <= 1'b0;
      amap_edit_seen_phase_r <= 3'd0;
      amap_edit_seen_rec_r <= 8'd0;
      amap_edit_txn_active_r <= 1'b0;
      amap_edit_remove_r <= 1'b0;
      amap_edit_type_r <= 16'd0;
      amap_edit_index_r <= 16'd0;
      amap_edit_count_r <= 16'd0;
      amap_edit_changed_r <= 1'b0;
      amap_edit_iclaim_v_r <= '0;
      amap_edit_iclaim_word_r <= '0;
      amap_edit_iclaim_expect_r <= '0;
      amap_edit_oclaim_v_r <= '0;
      amap_edit_oclaim_word_r <= '0;
      amap_edit_oclaim_expect_r <= '0;
      amap_edit_oclaim_cluster_r <= '0;
      amap_edit_out_resv_r <= '0;
      amap_in_store_r <= AMAP_IN_IMAGE_C;
      amap_out_owner_v_r <= AMAP_OUT_IMAGE_C;
      amap_out_owner_r <= amap_out_owner_of(AMAP_OUT_IMAGE_C);
      amap_out_cluster_r <= amap_out_cluster_of(AMAP_OUT_IMAGE_C);
      amap_edit_iwr_p_r <= 1'b0;
      amap_edit_iwr_addr_r <= 6'd0;
      amap_edit_iwr_word_r <= 8'd0;
      amap_edit_owr_p_r <= 1'b0;
      amap_edit_owr_slot_r <= 6'd0;
      amap_edit_owr_word_r <= 13'd0;
    end else begin
      amap_edit_iwr_p_r <= 1'b0;
      amap_edit_owr_p_r <= 1'b0;
      //! the walk of the power-on maps; edits wait meanwhile
      if (amap_boot_wr_w && amap_boot_iwr_w) begin
        amap_edit_iwr_p_r <= 1'b1;
        amap_edit_iwr_addr_r <= amap_boot_iaddr_w;
        amap_edit_iwr_word_r <= amap_boot_iword_w;
      end
      if (amap_boot_wr_w && amap_boot_owr_w) begin
        amap_edit_owr_p_r <= 1'b1;
        amap_edit_owr_slot_r <= 6'(amap_boot_k_r);
        amap_edit_owr_word_r <= amap_boot_oword_w;
      end
      if (!pp_amap_edit_req_w) begin
        amap_edit_seen_r <= 1'b0;
      end else if (amap_edit_beat_w) begin
        amap_edit_seen_r <= 1'b1;
        amap_edit_seen_phase_r <= pp_amap_edit_phase_w;
        amap_edit_seen_rec_r <= pp_amap_edit_rec_w;
        unique case (pp_amap_edit_phase_w)
          3'd0: begin
            amap_edit_txn_active_r <= amap_edit_dynamic_w;
            amap_edit_remove_r <= pp_amap_edit_remove_w;
            amap_edit_type_r <= pp_amap_edit_desc_type_w;
            amap_edit_index_r <= pp_amap_edit_desc_index_w;
            amap_edit_count_r <= pp_amap_edit_count_w;
            amap_edit_changed_r <= 1'b0;
            amap_edit_iclaim_v_r <= '0;
            amap_edit_iclaim_word_r <= '0;
            amap_edit_iclaim_expect_r <= '0;
            amap_edit_oclaim_v_r <= '0;
            amap_edit_oclaim_word_r <= '0;
            amap_edit_oclaim_expect_r <= '0;
            amap_edit_oclaim_cluster_r <= '0;
            amap_edit_out_resv_r <= '0;
          end
          3'd1: begin
            if (amap_edit_commit_ok_w
                && (amap_edit_type_r == DESC_STREAM_PORT_OUT_C))
              amap_edit_out_resv_r <= amap_edit_out_claim_stream_w;
            else
              amap_edit_out_resv_r <= '0;
          end
          3'd2, 3'd3: begin
            amap_edit_txn_active_r <= 1'b0;
            amap_edit_out_resv_r <= '0;
          end
          3'd4: begin
            if (amap_edit_context_w && amap_edit_accept_w
                && (pp_amap_edit_rec_w < amap_edit_count_r[7:0])) begin
              if (amap_edit_in_key_v_w
                  && !amap_edit_iclaim_v_r[amap_edit_in_key_w]) begin
                amap_edit_iclaim_v_r[amap_edit_in_key_w] <= 1'b1;
                amap_edit_iclaim_expect_r[amap_edit_in_key_w*8 +: 8]
                  <= amap_edit_in_word_w;
                amap_edit_iclaim_word_r[amap_edit_in_key_w*8 +: 8]
                  <= amap_edit_remove_r ? 8'd0 : amap_edit_in_word_w;
              end else if (amap_edit_out_key_v_w
                           && !amap_edit_oclaim_v_r[amap_edit_out_key_w]) begin
                amap_edit_oclaim_v_r[amap_edit_out_key_w] <= 1'b1;
                amap_edit_oclaim_expect_r[amap_edit_out_key_w*13 +: 13]
                  <= amap_edit_out_word_w;
                amap_edit_oclaim_word_r[amap_edit_out_key_w*13 +: 13]
                  <= amap_edit_remove_r ? 13'd0 : amap_edit_out_word_w;
                amap_edit_oclaim_cluster_r[
                  amap_edit_out_key_w*16 +: 16] <= amap_edit_co_w;
              end
            end
          end
          3'd5: begin
            if (amap_edit_context_w && amap_edit_in_change_w) begin
              amap_in_store_r[amap_edit_in_key_w*8 +: 8]
                <= amap_edit_iclaim_word_r[amap_edit_in_key_w*8 +: 8];
              if (ADP_DMAP_IN_RPHYS_C[amap_edit_in_key_w][6]) begin
                amap_edit_iwr_p_r <= 1'b1;
                amap_edit_iwr_addr_r
                  <= ADP_DMAP_IN_RPHYS_C[amap_edit_in_key_w][5:0];
                amap_edit_iwr_word_r
                  <= amap_edit_iclaim_word_r[amap_edit_in_key_w*8 +: 8];
              end
              amap_edit_changed_r <= 1'b1;
            end else if (amap_edit_context_w && amap_edit_out_change_w) begin
              amap_edit_owr_p_r <= 1'b1;
              amap_edit_owr_slot_r <= 6'(amap_edit_out_key_w);
              amap_edit_owr_word_r
                <= amap_edit_oclaim_word_r[amap_edit_out_key_w*13 +: 13];
              amap_out_owner_v_r[amap_edit_out_key_w]
                <= !amap_edit_remove_r;
              amap_out_owner_r[amap_edit_out_key_w*16 +: 16]
                <= amap_edit_remove_r ? 16'd0 : amap_edit_index_r;
              amap_out_cluster_r[amap_edit_out_key_w*16 +: 16]
                <= amap_edit_remove_r ? 16'd0
                                      : amap_edit_oclaim_cluster_r[
                                          amap_edit_out_key_w*16 +: 16];
              amap_edit_changed_r <= 1'b1;
            end
          end
          default: ;
        endcase
      end
      if (!pp_amap_edit_req_w && !amap_edit_txn_active_r
          && !amap_boot_busy_w && !aecp_locked
          && cfg_chmap_wr_en && cfg_chmap_wr_side
          && (32'(cfg_chmap_wr_addr) < AMAP_OUT_KEYS_C)) begin
        amap_out_owner_v_r[
          cfg_chmap_wr_addr[AMAP_OUT_KEY_W_C-1:0]]
          <= cfg_cmap_cluster_w[16];
        amap_out_owner_r[32'(cfg_chmap_wr_addr)*16 +: 16]
          <= 16'(32'(cfg_chmap_wr_addr) / 8);
        amap_out_cluster_r[32'(cfg_chmap_wr_addr)*16 +: 16]
          <= cfg_cmap_cluster_w[15:0];
      end
      if (!pp_amap_edit_req_w && !amap_edit_txn_active_r
          && !amap_boot_busy_w && !aecp_locked
          && cfg_chmap_wr_en && !cfg_chmap_wr_side
          && (32'(cfg_chmap_wr_addr) < AMAP_IN_KEYS_C)) begin
        amap_in_store_r[32'(cfg_chmap_wr_addr)*8 +: 8]
          <= {cfg_chmap_wr_data[15], cfg_chmap_wr_data[12],
              cfg_chmap_wr_data[6:4], cfg_chmap_wr_data[2:0]};
      end
      //! the power-on maps; amr_rb_r puts them back when the restore of the saved maps fails (#637)
      if (amap_boot_r || amr_rb_r) begin
        amap_in_store_r <= amap_in_boot_w;
        amap_out_owner_v_r <= amap_out_boot_w;
        amap_out_owner_r <= amap_out_owner_of(amap_out_boot_w);
        amap_out_cluster_r <= amap_out_cluster_of(amap_out_boot_w);
      end
    end
  end : amap_edit_commit

  // ---- saved maps (#637) ----
  localparam int AMR_NI_C = AMAP_IN_PORTS_C;
  localparam int AMR_NO_C = AMAP_OUT_PORTS_C;
  localparam int AMR_NR_C = AMR_NI_C + AMR_NO_C;
  //! KL_map_records has the same check, but the split build does not have KL_map_records.
  if ((AMAP_OUT_KEYS_C > 127) || (AMR_NO_C > 127) || (ADP_TALKER_SRC_C < N_STREAMS)
      || (AMR_RS_TMO_MS_P > 2000) || (AMR_RS_AGG_MS_P > 2000)
      || (AMR_MEM_TMO_MS_P > 2000)) begin : g_amr_shape_check
    $error("milan_datapath: a channel-map set this shape allows would not fit its record or the map writer's cursors, or a map writer deadline exceeds its 11-bit millisecond count");
  end
  logic  [7:0] amr_rid_w;
  logic [15:0] amr_plen_w;
  logic  [7:0] amr_fbyte_w;
  //! to and from the saved-state memory, through KL_pp_shadow
  logic        amr_req_r, amr_we_r, amr_abort_r;
  logic        amr_wvalid_w, amr_rready_w;
  logic        mrec_gnt_w, mrec_wready_w, mrec_rvalid_w;
  logic        mrec_done_w, mrec_err_w;
  logic  [7:0] mrec_rdata_w;

  //! one tick each millisecond, for its timers
  localparam int AMR_MSW_C = (AMR_MS_CYC_P <= 2) ? 1 : $clog2(AMR_MS_CYC_P);
  logic [AMR_MSW_C-1:0] amr_ms_r;
  logic                 amr_tick_r;
  always_ff @(posedge axis_clk or negedge axis_resetn) begin : amr_ms_tick
    if (!axis_resetn) begin
      amr_ms_r   <= '0;
      amr_tick_r <= 1'b0;
    end else begin
      amr_tick_r <= (32'(amr_ms_r) == AMR_MS_CYC_P - 1);
      amr_ms_r   <= (32'(amr_ms_r) == AMR_MS_CYC_P - 1) ? '0
                                                         : amr_ms_r + AMR_MSW_C'(1);
    end
  end : amr_ms_tick

  logic [AMR_NR_C-1:0] amr_dirty_r;
  logic        amr_alarm_r;
  //! the restore failed and every map went back; it read at least one valid record
  logic        amr_rs_fail_r, amr_rs_valid_r;
  //! In the split build the firmware keeps the maps and their saved state, and writes them through the edit face
  //! (#665). So nothing is built here, and nothing holds the maps.
  generate if (CTRL_SPLIT_P == 0) begin : g_af_amr
  KL_map_records #(
      .AMR_NI_C               (AMR_NI_C),
      .AMR_NO_C               (AMR_NO_C),
      .AMR_NR_C               (AMR_NR_C),
      .AMAP_IN_KEYS_C         (AMAP_IN_KEYS_C),
      .AMAP_OUT_KEYS_C        (AMAP_OUT_KEYS_C),
      .N_STREAMS              (N_STREAMS),
      .ADP_TALKER_SRC_C       (ADP_TALKER_SRC_C),
      .DESC_STREAM_PORT_IN_C  (DESC_STREAM_PORT_IN_C),
      .DESC_STREAM_PORT_OUT_C (DESC_STREAM_PORT_OUT_C),
      .ADP_DMAP_IN_MASK_C     (ADP_DMAP_IN_MASK_C),
      .ADP_DMAP_OUT_MASK_C    (ADP_DMAP_OUT_MASK_C),
      .ADP_DMAP_IN_PBASE_C    (ADP_DMAP_IN_PBASE_C),
      .ADP_DMAP_IN_PCLS_C     (ADP_DMAP_IN_PCLS_C),
      .ADP_DMAP_OUT_PCLS_C    (ADP_DMAP_OUT_PCLS_C),
      .AMR_RS_TMO_MS_P        (AMR_RS_TMO_MS_P),
      .AMR_RS_AGG_MS_P        (AMR_RS_AGG_MS_P),
      .AMR_MEM_TMO_MS_P       (AMR_MEM_TMO_MS_P)
    ) u_map_records (
      .axis_clk               (axis_clk),
      .axis_resetn            (axis_resetn),
      .amr_tick_r             (amr_tick_r),
      .pp_restore_go_w        (pp_restore_go_w),
      .pp_restore_done_w      (pp_restore_done_w),
      .pp_restore_closed_w    (pp_restore_closed_w),
      .pp_restore_rb_w        (pp_restore_rb_w),
      .pp_rs_cause_w          (pp_rs_cause_w),
      .amap_in_store_r        (amap_in_store_r),
      .amap_out_owner_v_r     (amap_out_owner_v_r),
      .amap_out_owner_r       (amap_out_owner_r),
      .amap_out_cluster_r     (amap_out_cluster_r),
      .amap_in_boot_w         (amap_in_boot_w),
      .amap_out_boot_w        (amap_out_boot_w),
      .amap_sweep_busy_w      (amap_sweep_busy_w),
      .amap_edit_live_wr_p    (amap_edit_live_wr_p),
      .amap_edit_type_r       (amap_edit_type_r),
      .amap_edit_index_r      (amap_edit_index_r),
      .amap_edit_txn_active_r (amap_edit_txn_active_r),
      .pp_amap_edit_req_w     (pp_amap_edit_req_w),
      .pp_amap_edit_data_w    (pp_amap_edit_data_w[0]),
      .amr_own_r              (amr_own_r),
      .amr_ed_req_r           (amr_ed_req_r),
      .amr_ed_phase_r         (amr_ed_phase_r),
      .amr_ed_remove_r        (amr_ed_remove_r),
      .amr_ed_type_r          (amr_ed_type_r),
      .amr_ed_index_r         (amr_ed_index_r),
      .amr_ed_count_r         (amr_ed_count_r),
      .amr_ed_rec_r           (amr_ed_rec_r),
      .amr_ed_record_r        (amr_ed_record_r),
      .amr_rs_hold_r          (amr_rs_hold_r),
      .amr_rs_run_w           (amr_rs_run_w),
      .amr_rb_r               (amr_rb_r),
      .amr_rs_fail_r          (amr_rs_fail_r),
      .amr_rs_valid_r         (amr_rs_valid_r),
      .amr_req_r              (amr_req_r),
      .amr_we_r               (amr_we_r),
      .amr_abort_r            (amr_abort_r),
      .amr_rid_w              (amr_rid_w),
      .amr_plen_w             (amr_plen_w),
      .amr_wvalid_w           (amr_wvalid_w),
      .amr_fbyte_w            (amr_fbyte_w),
      .amr_rready_w           (amr_rready_w),
      .mrec_gnt_w             (mrec_gnt_w),
      .mrec_wready_w          (mrec_wready_w),
      .mrec_rvalid_w          (mrec_rvalid_w),
      .mrec_rdata_w           (mrec_rdata_w),
      .mrec_done_w            (mrec_done_w),
      .mrec_err_w             (mrec_err_w),
      .amr_dirty_r            (amr_dirty_r),
      .amr_alarm_r            (amr_alarm_r)
    );
  end else begin : g_sp_amr
    assign amr_rs_hold_r = 1'b0;
    assign amr_rs_fail_r = 1'b0;
    assign amr_rs_valid_r = 1'b0;
    assign amr_rb_r = 1'b0;
    assign amr_own_r = 1'b0;
    assign amr_req_r = 1'b0;
    assign amr_we_r = 1'b0;
    assign amr_abort_r = 1'b0;
    assign amr_ed_req_r = 1'b0;
    assign amr_ed_phase_r = 3'd0;
    assign amr_ed_remove_r = 1'b0;
    assign amr_ed_type_r = 16'd0;
    assign amr_ed_index_r = 16'd0;
    assign amr_ed_count_r = 16'd0;
    assign amr_ed_rec_r = 8'd0;
    assign amr_ed_record_r = 64'd0;
    assign amr_dirty_r = '0;
    assign amr_alarm_r = 1'b0;
    assign amr_rs_run_w = 1'b0;
    //! nothing reads these here
    assign amr_rid_w = 8'd0;
    assign amr_plen_w = 16'd0;
    assign amr_wvalid_w = 1'b0;
    assign amr_fbyte_w = 8'd0;
    assign amr_rready_w = 1'b0;
    //! read only so that lint does not report them
    wire unused_record_face_w;
    assign unused_record_face_w = ^{amr_rid_w, amr_plen_w, amr_wvalid_w, amr_fbyte_w, amr_rready_w,
                                    mrec_gnt_w, mrec_wready_w, mrec_rvalid_w, mrec_rdata_w,
                                    mrec_done_w, mrec_err_w};
  end endgenerate

  //! PP_STAT's restore bits cover both restores, the processor's and the one of the maps (#637). done waits for the
  //! second, so what software reads is final. The register's causes are the processor's alone. blank says that both
  //! ended, neither failed and neither found a valid record, so a memory error never looks like a first boot.
  assign pp_stat_busy_w  = pp_restore_busy_w || (pp_restore_done_w && amr_rs_hold_r);
  assign pp_stat_done_w  = pp_restore_done_w && !amr_rs_hold_r;
  assign pp_stat_fail_w  = pp_restore_fail_w || amr_rs_fail_r;
  assign pp_stat_blank_w = pp_restore_blank_w && !amr_rs_hold_r
                           && !amr_rs_fail_r && !amr_rs_valid_r;

  //! declared ahead of its first reader (#193)
  logic [ACMP_SINKS_C-1:0]  pp_aecp_strm_started_w;
  //! the answers to GET_STREAM_INFO, GET_AVB_INFO and GET_AS_PATH, and the check of SET_STREAM_FORMAT
  KL_stream_query #(
      .N_STREAMS          (N_STREAMS),
      .ACMP_SRC_C         (ACMP_SRC_C),
      .ACMP_SINKS_C       (ACMP_SINKS_C),
      .CRF_SNK_IDX_C      (CRF_SNK_IDX_C),
      .CRF_TUID_C         (CRF_TUID_C),
      .ASP_SLOTS_C        (ASP_SLOTS_C),
      .ADP_DMAP_IN_KEYS_C (ADP_DMAP_IN_KEYS_C),
      .ADP_STRIN_NFMT_C   (ADP_STRIN_NFMT_C),
      .ADP_STROUT_NFMT_C  (ADP_STROUT_NFMT_C),
      .ADP_STRIN_FMT_C    (ADP_STRIN_FMT_C),
      .ADP_STROUT_FMT_C   (ADP_STROUT_FMT_C),
      .ADP_CRF_FMT_C      (ADP_CRF_FMT_C),
      .ADP_CRF_OUT_FMT_C  (ADP_CRF_OUT_FMT_C)
    ) u_stream_query (
      .axis_clk                    (axis_clk),
      .axis_resetn                 (axis_resetn),
      .pp_gsi_req_w                (pp_gsi_req_w),
      .pp_gsi_kind_w               (pp_gsi_kind_w),
      .pp_gsi_desc_type_w          (pp_gsi_desc_type_w),
      .pp_gsi_desc_index_w         (pp_gsi_desc_index_w),
      .pp_gsi_sel_w                (pp_gsi_sel_w),
      .pp_gsi_ord_w                (pp_gsi_ord_w),
      .pp_gsi_prop_fmt_w           (pp_gsi_prop_fmt_w),
      .pp_gsi_data_w               (pp_gsi_data_w),
      .pp_gsi_wait_w               (pp_gsi_wait_w),
      .pp_cd_acmp_bound_w          (pp_cd_acmp_bound_w),
      .pp_cd_acmp_bound_sid_w      (pp_cd_acmp_bound_sid_w),
      .pp_cd_acmp_bound_dmac_w     (pp_cd_acmp_bound_dmac_w),
      .pp_cd_acmp_bound_vlan_w     (pp_cd_acmp_bound_vlan_w),
      .pp_cd_srp_tk_reg_state_w    (pp_cd_srp_tk_reg_state_w),
      .pp_cd_srp_acc_latency_w     (pp_cd_srp_acc_latency_w),
      .pp_aecp_strm_started_w      (pp_aecp_strm_started_w),
      .pp_cd_acmp_declaring_w      (pp_cd_acmp_declaring_w),
      .pp_cd_src_stream_id_w       (pp_cd_src_stream_id_w),
      .pp_cd_srp_lstn_reg_state_w  (pp_cd_srp_lstn_reg_state_w),
      .pp_cd_srp_tk_decl_state_w   (pp_cd_srp_tk_decl_state_w),
      .pp_cd_srp_src_fail_code_w   (pp_cd_srp_src_fail_code_w),
      .pp_cd_srp_src_fail_bridge_w (pp_cd_srp_src_fail_bridge_w),
      .pp_cd_srp_class_a_prio_w    (pp_cd_srp_class_a_prio_w),
      .pp_cd_srp_class_a_vid_w     (pp_cd_srp_class_a_vid_w),
      .pp_aecp_fmt_in_w            (pp_aecp_fmt_in_w),
      .pp_aecp_fmt_in_v_w          (pp_aecp_fmt_in_v_w),
      .pp_aecp_fmt_out_w           (pp_aecp_fmt_out_w),
      .pp_aecp_fmt_out_v_w         (pp_aecp_fmt_out_v_w),
      .amap_in_store_r             (amap_in_store_r),
      .cmap_flat_w                 (cmap_flat_w),
      .amr_rs_run_w                (amr_rs_run_w),
      .aecp_pres_offset            (aecp_pres_offset),
      .pres_crf_rb_ns_w            (pres_crf_rb_ns_w),
      .maap_addr                   (maap_addr),
      .maap_addr_valid             (maap_addr_valid),
      .cfg_adp_gptp_gm             (cfg_adp_gptp_gm),
      .eff_gptp_pdelay_w           (eff_gptp_pdelay_w),
      .cfg_adp_gptp_domain         (cfg_adp_gptp_domain),
      .clkv_as_cap_w               (clkv_as_cap_w),
      .eff_link_w                  (eff_link_w),
      .asp_live_head_w             (asp_live_head_w),
      .asp_live_count_w            (asp_live_count_w),
      .asp_live_path_w             (asp_live_path_w)
    );

  // ---- changes that controllers are told of ----
  //! Milan v1.2 Table 5.22. A new grandmaster, gPTP domain, link delay or asCapable sends GET_AVB_INFO, and a new path
  //! sends GET_AS_PATH. The processor finds the changes of the SR class and of the link by itself.
  //!
  //! The wires are those that the answers use, each compared with its value one cycle before. So a write of the same
  //! value says nothing. The first grandmaster after none counts here, but not in pp_gm_change_p_w, which is for ADP.
  //! The domain is no part of the path. gsi_snap_v_r: in the first cycle after a reset there is nothing to compare
  //! with.
  logic gsi_ascap_q_r;
  logic [63:0] gsi_asp_head_q_r;
  logic [3:0] gsi_asp_count_q_r;
  logic [7*64-1:0] gsi_asp_path_q_r;
  logic gsi_snap_v_r;
  logic [63:0] gsi_gm_q_r;
  logic [31:0] gsi_pdly_q_r;
  logic [7:0]  gsi_dom_q_r;
  always_ff @(posedge axis_clk) begin : gsi_change_edges
    if (!axis_resetn) begin
      gsi_ascap_q_r <= 1'b0;
      gsi_asp_head_q_r <= 64'd0;
      gsi_asp_count_q_r <= 4'd0;
      gsi_asp_path_q_r  <= '0;
      gsi_snap_v_r  <= 1'b0;
      gsi_gm_q_r    <= 64'd0;
      gsi_pdly_q_r  <= 32'd0;
      gsi_dom_q_r   <= 8'd0;
    end else begin
      gsi_ascap_q_r <= clkv_as_cap_w;
      gsi_asp_head_q_r <= asp_live_head_w;
      gsi_asp_count_q_r <= asp_live_count_w;
      gsi_asp_path_q_r  <= asp_live_path_w;
      gsi_snap_v_r  <= 1'b1;
      gsi_gm_q_r    <= cfg_adp_gptp_gm;
      gsi_pdly_q_r  <= eff_gptp_pdelay_w;
      gsi_dom_q_r   <= cfg_adp_gptp_domain;
    end
  end
  wire gsi_gm_chg_w  = gsi_snap_v_r && (cfg_adp_gptp_gm != gsi_gm_q_r);
  wire gsi_avb_chg_w = gsi_gm_chg_w
                    || (gsi_snap_v_r
                        && ((clkv_as_cap_w      != gsi_ascap_q_r)
                            || (eff_gptp_pdelay_w   != gsi_pdly_q_r)
                            || (cfg_adp_gptp_domain != gsi_dom_q_r)));
  //! the path as it is answered, not the grandmaster
  wire gsi_asp_chg_w = gsi_snap_v_r
                    && ((asp_live_head_w != gsi_asp_head_q_r)
                        || (asp_live_count_w != gsi_asp_count_q_r)
                        || (asp_live_path_w != gsi_asp_path_q_r));

  //! the processor stores IDENTIFY, but nothing drives this output from it yet
  assign o_identify = 1'b0;

  // ---- ACMP ----
  //! The processor serves the talkers and the listeners. A talker declares only after MAAP has given it a destination
  //! address (KL_pp_maap_shim).
  assign acmp_talker_active_v = pp_cd_acmp_declaring_w;
  assign acmp_talker_active   = acmp_talker_active_v[0];
  //! the processor has no outputs for these, so they read 0
  assign acmp_probe_armed_v   = {ACMP_SRC_C{1'b0}};
  assign acmp_probe_armed     = 1'b0;
  assign acmp_cmd_count = 16'd0;
  assign acmp_resp_count = 16'd0;

  //! the binding of each input: the AAF inputs, then the CRF input if the shape has one
  assign acmpl_bound_v_w = pp_cd_acmp_bound_w;

  //! Inputs that are bound and stopped: their AVTPDUs are discarded (Milan v1.2 5.3.8.7, #78). The binding and the
  //! reservation stay, and so do the counters, which only a new binding resets (Table 5.6). So this is a level of its
  //! own and does not clear acmpl_bound_v_w. An entry of the stream table that software wrote (0x800) has no binding,
  //! so it is never stopped.
  wire [ACMP_SINKS_C-1:0] acmpl_stopped_v_w = acmpl_bound_v_w
                                              & ~pp_aecp_strm_started_w;

  //! The same for the CRF input. KL_crf_rx goes on counting its PDUs (5.3.8.10) and only stops using them. In a shape
  //! without a CRF input CRF_SNK_IDX_C is 0, an AAF input, which must not stop the media clock.
  wire crf_snk_stopped_w = (ACMP_SINKS_C > N_STREAMS)
                           && acmpl_stopped_v_w[CRF_SNK_IDX_C];

  assign acmpl_sid_v_w   = pp_cd_acmp_bound_sid_w;
  //! input 0 alone
  assign acmpl_bound = acmpl_bound_v_w[0];
  assign acmpl_sid   = acmpl_sid_v_w [63:0];
  //! the CRF input alone, 0 if the shape has none
  assign acmpl1_bound = (ACMP_SINKS_C > N_STREAMS) &
                        acmpl_bound_v_w[CRF_SNK_IDX_C];
  assign acmpl1_sid   = (ACMP_SINKS_C > N_STREAMS)
                        ? acmpl_sid_v_w[64*CRF_SNK_IDX_C +: 64] : 64'd0;
  //! What only the former listener engine knew reads 0, ACMPL_STATE (0x6E0) too. acmpl_bound says whether input 0 is
  //! bound.
  assign acmpl_state = 3'd0;
  wire [63:0] acmpl_talker = 64'd0;
  assign acmpl_tuid = 16'd0;
  assign acmpl_status = 5'd0;
  assign acmpl_probing = 2'd0;
  assign acmpl_tk_avail = 1'b0;
  assign acmpl_lstn_declare = 1'b0;
  assign acmpl_active = acmpl_bound;
  assign acmpl_cmd_count = 16'd0;
  assign acmpl_probe_count = 16'd0;
  assign acmpl_tx_wedge = 8'd0;
  assign acmpl_dbg = 32'd0;
  //! the former ACMP table of the window at 0x800
  assign acmp_tbl_gnt_w = 1'b0;
  assign acmp_tbl_ctx_w = {ACMP_LSTN_CTX_W_C{1'b0}};
  //! the former save and restore of the bindings; the processor has its own
  assign acmp_rest_ack_w = 1'b0;
  assign acmp_rest_status_w = 2'd0;
  assign jnl_stat_w = 32'd0;
  assign jnl_seq_w = 32'd0;

  // ---- AVTP receive monitor ----
  //! It reads the received frames beside their path and counts for the streams in the stream table. Software reads the
  //! counters at 0x6B8, and a controller with GET_COUNTERS (#69).
  localparam int NSIDX_W_C = (N_STREAMS <= 1) ? 1 : $clog2(N_STREAMS);
  //! public: a bench reads the table
  wire [64*N_STREAMS-1:0] strtbl_sid_w /* verilator public_flat_rd */;
  //! public: a bench reads which entries are bound, and when a binding ends
  wire [N_STREAMS-1:0]    strtbl_en_w        /* verilator public_flat_rd */;
  wire [N_STREAMS-1:0]    strtbl_bind_rise_w;
  wire [N_STREAMS-1:0]    strtbl_bind_fall_w /* verilator public_flat_rd */;
  //! public: a bench counts the PDUs of each stream
  wire [NSIDX_W_C-1:0]    avtprx_idx /* verilator public_flat_rd */;
  //! every input that takes this PDU: one stream may be bound to several (IEEE 1722.1-2021 8.2, #948)
  wire [N_STREAMS-1:0]    avtprx_vec_w;

  //! What software writes to a listener row of the window at 0x800 also goes to the stream table and the route table.
  //! The two halves of a stream_id (words 0 and 1) are only held here; the write of CTRL (word 4) hands them over with
  //! the enable and the route. All rows share the one pair of registers, so it carries its row's number. Without that,
  //! a CTRL write to one row could give it the stream_id that was meant for another.
  logic [31:0] wing_sid_lo_r, wing_sid_hi_r;
  logic        wing_tbl_we_r, wing_route_we_r;
  logic [3:0]  wing_idx_r;
  logic [63:0] wing_sid_r;
  logic        wing_en_r;
  logic [1:0]  wing_route_r;
  //! the row that the held stream_id is for, and whether it still waits for its CTRL write
  logic [2:0]  wing_stg_idx_r;
  logic        wing_stg_vld_r;
  wire lctx_wr_acc_w = csr_lctx_wr_p_w && lctx_wr_rdy_w;
  //! the row that is being written
  wire [2:0] wing_wr_idx_w = csr_lctx_wr_addr_w[7:5];
  //! the held stream_id is for that row
  wire wing_stg_hit_w = wing_stg_vld_r && (wing_stg_idx_r == wing_wr_idx_w);

  always_ff @(posedge axis_clk) begin : win_commit_glue
    if (!axis_resetn) begin
      wing_sid_lo_r <= '0; wing_sid_hi_r <= '0;
      wing_tbl_we_r <= 1'b0; wing_route_we_r <= 1'b0;
      wing_idx_r <= '0; wing_sid_r <= '0; wing_en_r <= 1'b0;
      wing_route_r <= '0;
      wing_stg_idx_r <= '0; wing_stg_vld_r <= 1'b0;
    end
    else begin
      wing_tbl_we_r   <= 1'b0;
      wing_route_we_r <= 1'b0;
      if (lctx_wr_acc_w) begin
        unique case (csr_lctx_wr_addr_w[4:0])
          //! a half for another row starts a new pair
          5'd0 : begin
            wing_sid_lo_r  <= csr_lctx_wr_data_w;
            if (!wing_stg_hit_w) wing_sid_hi_r <= '0;
            wing_stg_idx_r <= wing_wr_idx_w;
            wing_stg_vld_r <= 1'b1;
          end
          5'd1 : begin
            wing_sid_hi_r  <= csr_lctx_wr_data_w;
            if (!wing_stg_hit_w) wing_sid_lo_r <= '0;
            wing_stg_idx_r <= wing_wr_idx_w;
            wing_stg_vld_r <= 1'b1;
          end
          5'd4 : begin              //! CTRL commit: {en[0], route[2:1]}
            //! the entry changes only if its own stream_id is held, or if the row is switched off
            wing_tbl_we_r   <= wing_stg_hit_w | ~lctx_wr_data_sane_w[0];
            wing_route_we_r <= 1'b1;
            wing_idx_r      <= {1'b0, wing_wr_idx_w};
            //! stream_id 0 gives the entry back to the binding
            wing_sid_r      <= wing_stg_hit_w ? {wing_sid_hi_r, wing_sid_lo_r}
                                              : 64'd0;
            wing_en_r       <= lctx_wr_data_sane_w[0];
            wing_route_r    <= lctx_wr_data_sane_w[2:1];
            wing_stg_vld_r  <= 1'b0;   //! staging is spent by its commit
          end
          default : ;
        endcase
      end
    end
  end : win_commit_glue

  // ---- frame size of each AAF talker, for its reservation ----
  //! It follows the channels in word 0 of the talker's row, clamped as the packetizer clamps them, so the reservation
  //! fits the frames.
  localparam int unsigned AAF_SPF_C        = 6;   //! 48 kHz / 8000 per s
  localparam int unsigned AAF_SMP_OCTETS_C = 4;   //! AAF INT_32BIT
  localparam int unsigned AVTP_AAF_HDR_C   = 24;  //! common + format header

  //! as chn_clamp of KL_aaf_packetizer: even, 2 to 8
  function automatic [3:0] aaf_chn_clamp(input [3:0] c);
    aaf_chn_clamp = (c < 4'd2)  ? 4'd2
                  : (c >= 4'd8) ? 4'd8
                  : (c[0] ? (c + 4'd1) : c);
  endfunction

  //! The width that the packetizer is built with. A smaller value would reserve too little for a talker whose row
  //! nobody writes.
  localparam logic [3:0] TCTX_CHANS_RST_C =
      aaf_chn_clamp(4'(TALKER_WIRE_CHANS_P));

  logic [3:0] tctx_chans_r [N_STREAMS];
  //! a write counts in its own cycle
  wire       tctx_w0_wr_w = csr_tctx_wr_p_w &&
                            (csr_tctx_wr_addr_w[3:0] == 4'd0) &&
                            (32'(csr_tctx_wr_addr_w[6:4]) < N_STREAMS);
  wire [3:0] tctx_chans_w [N_STREAMS];
  wire [15:0] tctx_maxf_w [N_STREAMS];
  generate
    for (genvar gc = 0; gc < N_STREAMS; gc++) begin : g_tctx_tspec
      assign tctx_chans_w[gc] =
          (tctx_w0_wr_w && (32'(csr_tctx_wr_addr_w[6:4]) == gc))
              ? aaf_chn_clamp(csr_tctx_wr_data_w[4:1]) : tctx_chans_r[gc];
      //! Milan v1.2 4.3.3.2 Table 4.4: 24*N + 24 + 1 octets. The 1 is for a sampling clock that is a bit too fast.
      assign tctx_maxf_w[gc] =
          16'(AVTP_AAF_HDR_C) + 16'd1 +
          16'(AAF_SPF_C * AAF_SMP_OCTETS_C) * 16'(tctx_chans_w[gc]);
    end
  endgenerate

  always_ff @(posedge axis_clk) begin : tctx_chans_shadow
    if (!axis_resetn) begin
      for (int t = 0; t < N_STREAMS; t++) tctx_chans_r[t] <= TCTX_CHANS_RST_C;
    end else if (tctx_w0_wr_w && tctx_wr_rdy_w) begin
      for (int t = 0; t < N_STREAMS; t++) begin
        if (32'(csr_tctx_wr_addr_w[6:4]) == t)
          tctx_chans_r[t] <= aaf_chn_clamp(csr_tctx_wr_data_w[4:1]);
      end
    end
  end : tctx_chans_shadow

  // ---- the CRF output's reservation and tag ----
  //! Its frames are tagged only while the processor declares the stream: a bridge forwards a tagged frame of an
  //! undeclared stream to no port (802.1Q 35.1.2), and an untagged one still floods. Without a CRF output the index
  //! must stay legal.
  localparam int CRF_DECL_SLOT_C = (ACMP_SRC_C > N_STREAMS) ? CRF_TUID_C : 0;
  wire crft_class_a_w = (ACMP_SRC_C > N_STREAMS) &
                        (|pp_cd_srp_tk_decl_state_w[2*CRF_DECL_SLOT_C +: 2]);
  //! reserved now, by the processor's own word; an earlier reservation does not count (#551)
  wire crft_res_active_w = (SRP_CRF_TK_C != 0) &
                           lwsrp_stream_gate[SRP_TALKERS_C-1];
  //! The tag's priority and VLAN are the pair that the processor declares: the defaults of SR class A, then what a
  //! received Domain brings (Milan v1.2 4.2.7.2.1).
  wire [2:0]  crft_pcp_w = lwsrp_adopt_valid
                           ? lwsrp_op_prio[2:0]
                           : SR_CLASS_A_PRIO_C[2:0];
  wire [11:0] crft_vid_w = lwsrp_adopt_valid ? lwsrp_op_vid : cfg_lwsrp_vid;
  //! A talker sends while it is declared and a listener is ready (Milan v1.2 5.3.7.3), and that holds for the CRF
  //! output too. As with AAF, two settings lift the rule for bring-up: the AAF bypass, and SRP or its talkers switched
  //! off.
  wire crft_emit_en_w /* verilator public_flat_rd */ = cfg_crft_en &
                        (cfg_aaf_bypass | ~cfg_lwsrp_enable |
                         ~cfg_lwsrp_talker_en | crft_res_active_w);

  //! 0x750, live; the CSR adds [1:0]
  logic [31:0] crft_stat_c;
  always_comb begin : crft_stat_pack
    crft_stat_c        = 32'd0;
    //! [4] was a row of the former SRP engine
    crft_stat_c[4]     = 1'b0;
    crft_stat_c[5]     = crft_class_a_w;        //! frames leaving tagged
    crft_stat_c[6]     = crft_res_active_w;     //! ACTIVE AND real grant
    crft_stat_c[7]     = crft_emit_en_w;        //! emission licensed NOW
    crft_stat_c[19:8]  = crft_class_a_w ? crft_vid_w : 12'd0;
    crft_stat_c[22:20] = crft_class_a_w ? crft_pcp_w : 3'd0;
  end : crft_stat_pack
  assign crft_stat_w = crft_stat_c;

  KL_stream_table #(.N_LISTENERS_P(N_STREAMS)) stream_table (
    .clk_i (axis_clk), .rst_n (axis_resetn),
    //! The bindings alone, without the stop: a rise here resets the input's counters (Milan v1.2 Table 5.6), and a fall
    //! clears the loopback queues. The stop acts later, on the accepted PDU.
    .bound0_i (acmpl_bound), .sid0_i (acmpl_sid),
    //! every AAF input; KL_crf_rx matches the CRF input by itself
    .bound_v_i (acmpl_bound_v_w[N_STREAMS-1:0]),
    .sid_v_i   (acmpl_sid_v_w[64*N_STREAMS-1:0]),
    .wr_en_i (wing_tbl_we_r), .wr_idx_i (wing_idx_r),
    .wr_sid_i (wing_sid_r), .wr_valid_i (wing_en_r),
    .tbl_sid_o (strtbl_sid_w), .tbl_en_o (strtbl_en_w),
    .bind_rise_o (strtbl_bind_rise_w),
    .bind_fall_o (strtbl_bind_fall_w)
  );

  avtp_stream_parser #(
    .TDATA_WIDTH (TDATA_WIDTH), .BIG_ENDIAN (0), .N_STREAMS (N_STREAMS)
  ) avtp_rx_parser (
    .clk (axis_clk), .resetn (axis_resetn),
    .cfg_stream_id_i (strtbl_sid_w),
    .cfg_stream_en_i (strtbl_en_w),
    //! ahead of the receive filter: a stream's frames do not depend on it
    .s_tdata_i  (rx_axis_from_mac.tdata),
    .s_tkeep_i  (rx_axis_from_mac.tkeep),
    .s_tvalid_i (rx_axis_from_mac.tvalid),
    .s_tready_i (rx_axis_from_mac.tready),
    .s_tlast_i  (rx_axis_from_mac.tlast),
    .match_valid_o (avtprx_match),
    .match_index_o (avtprx_idx),
    .match_vec_o   (avtprx_vec_w),
    .stream_id_o   (avtprx_sid_frame),
    .avtp_ts_o     (avtprx_ts),
    .subtype_o     (avtprx_subtype),
    .ts_valid_o    (avtprx_tv_bit),
    .media_restart_o(avtprx_mr_bit),
    .seq_num_o     (avtprx_seq),
    .ts_uncertain_o(avtprx_tu_bit),
    .fsh_o         (avtprx_fsh),
    .fsh2_o        (avtprx_fsh2),
    .parse_valid_o (avtprx_parse_p),
    .b3_o          (avtprx_b3),
    .avtp_frames_o (aprb_parsed_w),
    .matched_frames_o (aprb_matched_w)
  );

  // ---- what the parser saw (0x8B4) ----
  //! The other receive counters stand behind the stream table and read 0 when a bound input accepts nothing. These show
  //! what came before: frames parsed, frames matched, and the stream_id of the last media frame (subtype [7] = 0).
  //! DPROBES_P = 0 leaves them out, and 0x8B4 to 0x8D0 read 0.
  generate if (DPROBES_P != 0) begin : g_aprb
    logic [63:0] aprb_sid_r;      //! stream_id of the last stream-subtype frame
    logic [7:0]  aprb_subtype_r;  //! its subtype
    logic        aprb_hit_r;      //! did that frame match a table entry
    logic [3:0]  aprb_idx_r;      //! matched entry index (valid with aprb_hit_r)
    logic [7:0]  aprb_armed_w;    //! table entries currently armed (live popcount)

    always_comb begin : aprb_armed_count
      aprb_armed_w = '0;
      for (int unsigned k = 0; k < N_STREAMS; k++)
        if (strtbl_en_w[k]) aprb_armed_w = aprb_armed_w + 8'd1;
    end : aprb_armed_count

    always_ff @(posedge axis_clk) begin : aprb_probe
      if (!axis_resetn) begin
        aprb_sid_r     <= '0;
        aprb_subtype_r <= '0;
        aprb_hit_r     <= 1'b0;
        aprb_idx_r     <= '0;
      end
      else if (avtprx_parse_p && !avtprx_subtype[7]) begin
        aprb_sid_r     <= avtprx_sid_frame;
        aprb_subtype_r <= avtprx_subtype;
        aprb_hit_r     <= avtprx_match;
        aprb_idx_r     <= 4'(avtprx_idx);
      end
    end : aprb_probe

    assign aprb_regs_w[32*0 +: 32] = aprb_parsed_w;
    assign aprb_regs_w[32*1 +: 32] = aprb_matched_w;
    assign aprb_regs_w[32*2 +: 32] = aprb_sid_r[31:0];
    assign aprb_regs_w[32*3 +: 32] = aprb_sid_r[63:32];
    assign aprb_regs_w[32*4 +: 32] = {8'd0, aprb_armed_w, 3'd0, aprb_idx_r,
                                      aprb_hit_r, aprb_subtype_r};
  end else begin : g_no_aprb
    assign aprb_regs_w = '0;
  end endgenerate

  // ---- CRF input ----
  //! It measures the phase and the rate of the CRF stream for the servo (Milan v1.2 7.3.2) and counts Table 5.16
  //! (#529).
  KL_crf_rx #(
    .CLK_FREQ_HZ_P (MILAN_CLK_FREQ_HZ),
    .IVAL_CYC_P    (LDIAG_IVAL_CYC_P)
  ) crf_rx (
    .clk_i (axis_clk), .rst_n (axis_resetn),
    //! every frame, also while the input is stopped, because a stopped input still counts (Milan v1.2 5.3.8.10)
    .frame_p_i   (avtprx_parse_p),
    .subtype_i   (avtprx_subtype),
    .seq_i       (avtprx_seq),
    .sid_frame_i (avtprx_sid_frame),
    .pullbase_i  (avtprx_ts),
    .fsh_i       (avtprx_fsh),
    .fsh2_i      (avtprx_fsh2),
    .type_i      (avtprx_b3),
    .mr_i        (avtprx_mr_bit),
    //! the restart that our own streams must repeat (IEEE 1722-2016 10.4.3)
    .mr_toggle_p_o (crf_mr_toggle_p_w),
    //! In a CRF header tu stands where the common header has tv (IEEE 1722-2016 10.4.5); avtprx_tu_bit is the low bit
    //! of the CRF type.
    .tu_i        (avtprx_tv_bit),
    .ptp_now_i   (ptp_now_w),
    //! the binding goes first; without one, a bench can set the stream over the CSR
    .en_i        (cfg_crf_en | acmpl1_bound),
    .sid_i       (acmpl1_bound ? acmpl1_sid : cfg_crf_sid),
    //! stops the use of the PDUs and not the counting
    .stop_i      (crf_snk_stopped_w),
    .delta_o     (crf_delta_w),
    .rate_o      (crf_rate_w),
    .rate_valid_o (crf_rate_valid_w),
    .pdu_count_o (crf_pducnt_w),
    .fmt_err_o   (crf_fmterr_w),
    .seq_err_o   (crf_seqerr_w),
    //! With the three above, the whole row of Table 5.16 for GET_COUNTERS. CRF_STATUS (0x74C) has only low bits of the
    //! PDU, format and sequence counts.
    .mr_cnt_o    (crf_mrcnt_w),
    .tu_cnt_o    (crf_tucnt_w),
    .late_cnt_o  (crf_latecnt_w),
    .early_cnt_o (crf_earlycnt_w),
    .locked_o    (crf_locked_w),
    .cnt_locked_o   (crf_lockcnt_w),
    .cnt_unlocked_o (crf_unlockcnt_w),
    .cnt_intr_o     (crf_intrcnt_w),
    //! a counter changed, so the processor sends the counters again (Table 5.22)
    .dirty_p_o      (crf_dirty_p_w),
    .ts_p_o         (crf_ts_p_w),
    .ts_o           (crf_ts_w)
  );

  // ---- the clock of an AAF input ----
  //! Measured from the timestamps of the input that is followed, in KL_crf_rx's unit, so the servo takes either (#629,
  //! docs/design/MEDIA_CLOCK_FOLLOWING.md). Not built in a shape that offers no such source.
  generate if (AEM_N_AAF_CLKSRC_C != 0) begin : g_aaf_meter
    wire [15:0] max_dev_ns_w;
    wire [15:0] status_w;
    KL_aaf_clock_meter #(
      .CLK_FREQ_HZ_P (MILAN_CLK_FREQ_HZ),
      .N_LISTENERS_P (N_STREAMS)
    ) aaf_clock_meter (
      .clk_i         (axis_clk),
      .rst_n         (axis_resetn),
      .en_i          (aaf_clk_selected_r),
      .follow_idx_i  (aaf_follow_idx_r),
      .bind_rise_i   (strtbl_bind_rise_w),
      .stopped_i     (acmpl_stopped_v_w[N_STREAMS-1:0]),
      //! the PDUs of the followed input, whichever others take them too (#948)
      .match_p_i     (avtprx_match && avtprx_vec_w[aaf_follow_idx_r]),
      .match_idx_i   (aaf_follow_idx_r),
      .subtype_i     (avtprx_subtype),
      .tv_i          (avtprx_tv_bit),
      .tu_i          (avtprx_tu_bit),
      .mr_i          (avtprx_mr_bit),
      .seq_i         (avtprx_seq),
      .ts_ns_i       (avtprx_ts),
      .fsh_i         (avtprx_fsh),
      .locked_o      (aafm_locked_w),
      .rate_ns_o     (aafm_rate_w),
      .rate_valid_o  (aafm_rate_valid_w),
      .disrupt_p_o   (aafm_disrupt_p_w),
      .mr_toggle_p_o (aafm_mr_toggle_p_w),
      .max_dev_ns_o  (max_dev_ns_w),
      .status_o      (status_w)
    );
    //! AAFM_STAT (0x8E0): the largest deviation over the status levels
    assign aafm_stat_w = {max_dev_ns_w, status_w};
  end else begin : g_no_aaf_meter
    assign aafm_locked_w      = 1'b0;
    assign aafm_rate_w        = 32'sd0;
    assign aafm_rate_valid_w  = 1'b0;
    assign aafm_disrupt_p_w   = 1'b0;
    assign aafm_mr_toggle_p_w = 1'b0;
    assign aafm_stat_w        = 32'd0;
  end endgenerate

  // ---- what the servo follows ----
  //! The CRF receiver or the AAF meter. When the source changes, the reference reads unlocked for one cycle, so the
  //! servo keeps its setting and locks anew, even on a source that is locked already. The rate and its valid bit pass
  //! without a register, so a PDU that makes the rate invalid counts in its own cycle (#546).
  logic                        ref_crf_q_r, ref_aaf_q_r;
  logic [NSIDX_W_FOLLOW_C-1:0] ref_idx_q_r;
  always_ff @(posedge axis_clk) begin : ref_src_track
    if (!axis_resetn) begin
      ref_crf_q_r <= 1'b0;
      ref_aaf_q_r <= 1'b0;
      ref_idx_q_r <= '0;
    end else begin
      ref_crf_q_r <= crf_clk_selected_r;
      ref_aaf_q_r <= aaf_clk_selected_r;
      ref_idx_q_r <= aaf_follow_idx_r;
    end
  end : ref_src_track
  wire ref_src_chg_w = (crf_clk_selected_r != ref_crf_q_r)
                    || (aaf_clk_selected_r != ref_aaf_q_r)
                    || (aaf_follow_idx_r   != ref_idx_q_r);
  //! public: a bench reads it
  wire ref_locked_w /* verilator public_flat_rd */ =
       (aaf_clk_selected_r ? aafm_locked_w : crf_locked_w) && !ref_src_chg_w;
  wire signed [31:0] ref_rate_w   = aaf_clk_selected_r ? aafm_rate_w : crf_rate_w;
  wire               ref_rate_valid_w = aaf_clk_selected_r ? aafm_rate_valid_w
                                                           : crf_rate_valid_w;

  // ---- the media event ----
  //! The instant at which each frame starts at the audio pins. KL_media_domain_event takes the strobe that closes a
  //! captured frame and goes back by its known delay, DOM_MARK_LAT_NS_C. The servo brings this event in phase with the
  //! followed CRF stream, KL_crf_tx stamps every 96th, and the AAF talkers stamp their frames with it. So all outputs
  //! stamp the same instants, each with its own offset (IEEE 1722-2016 4.3.5, #632, #764;
  //! docs/design/MEDIA_CLOCK_FOLLOWING.md, Phase alignment).
  //! the last strobe of a frame at the crossbar (#617)
  wire        frame_mark_w = aafcap_pv_w &&
                             (32'(aafcap_slot_w) == CMAP_TDM_CLOSE_SLOT_C);
  wire        dom_ev_p_w;
  wire [63:0] dom_ns_w /* verilator public_flat_rd */;
  wire        dom_live_w /* verilator public_flat_rd */;
  KL_media_domain_event #(
    .MARK_LAT_NS_P (DOM_MARK_LAT_NS_C),
    //! four frames without a strobe: the audio clock has stopped
    .TIMEOUT_CYC_P (4 * (MILAN_CLK_FREQ_HZ / AUDIO_IF_FS_HZ_P))
  ) media_domain_event (
    .clk_i     (axis_clk),
    .rst_n     (axis_resetn),
    .mark_i    (frame_mark_w),
    .alt_i     (media_tick_p),
    .ptp_ns_i  (ptp_now_w),
    .ev_p_o    (dom_ev_p_w),
    .ev_ns_o   (dom_ns_w),
    .mark_ns_o (dom_mark_ns_w),
    .live_o    (dom_live_w)
  );
  //! The crossbar keeps the instant of each frame with the frame, because the frame that a packet takes is not always
  //! the last one before the tick (docs/design/TIME_SYNC.md, Talker capture handoff).
  assign aaf_tbase_w = dom_live_w ? {ptp_now_w[63:32], cmap_walk_ns_w[31:0]} : ptp_now_w;

  // ---- the servo of the audio clock ----
  //! It follows the reference above while a stream's clock is selected, and rests otherwise. It moves the audio MMCM by
  //! fine steps of its phase, and checks the MMCM's dividers; it rewrites them only if MCSRV_CTRL (0x8FC) [1] is set,
  //! which is 0 after a reset. MCSERVO_P = 0 builds nothing and gives the outputs of a servo at rest, so A_MCSRV_STAT
  //! (0x8F8) does not tell the two apart.
  //! the servo measures over 2^9 of its ticks of 1 ms; the settle recentre below counts in these windows too (#645)
  localparam int unsigned MCSRV_WIN_LOG2_C = 9;
  generate if (MCSERVO_P != 0) begin : g_mmcm_servo
  KL_mmcm_drp_servo #(.CLK_FREQ_HZ_P(MILAN_CLK_FREQ_HZ),
                      .WIN_LOG2_P(MCSRV_WIN_LOG2_C)) mmcm_servo (
    .clk_i         (axis_clk),
    .rst_n         (axis_resetn),
    .clk_audio_i   (clk_audio_i),
    .ps_clk_i      (i_ps_clk),
    .ptp_now_i     (ptp_now_w),
    .phc_slew_active_i (gptp_slew_eff_w),
    .sel_i         (follow_sel_r),
    .ref_locked_i  (ref_locked_w),
    .ref_rate_ns_i    (ref_rate_w),
    .ref_rate_valid_i (ref_rate_valid_w),
    //! the phase is corrected only for a CRF stream (#632); an AAF source corrects the rate alone
    .ph_en_i         (crf_clk_selected_r && dom_live_w),
    .dom_ev_p_i      (dom_ev_p_w),
    .dom_ns_i        (dom_ns_w[31:0]),
    .ref_ts_p_i      (crf_ts_p_w),
    .ref_ts_ns_i     (crf_ts_w[31:0]),
    .ref_restart_p_i (crf_mr_toggle_p_w),
    .auto_repair_i (mcsrv_auto_repair_w),
    .ps_invert_i   (mcsrv_ps_invert_w),
    .drp_addr_o    (o_mmcm_drp_addr),
    .drp_en_o      (o_mmcm_drp_en),
    .drp_we_o      (o_mmcm_drp_we),
    .drp_di_o      (o_mmcm_drp_di),
    .drp_do_i      (i_mmcm_drp_do),
    .drp_rdy_i     (i_mmcm_drp_rdy),
    .mmcm_rst_o    (o_mmcm_rst),
    .mmcm_locked_i (i_mmcm_locked),
    .ps_en_o       (o_mmcm_ps_en),
    .ps_incdec_o   (o_mmcm_ps_incdec),
    .ps_done_i     (i_mmcm_ps_done),
    .status_o      (mcsrv_stat_w),
    .phase_o       (mcsrv_phase_w),
    .locked_o      (mcsrv_locked_w),
    .ph_settled_o  (mcsrv_ph_settled_w)
  );
  end else begin : g_no_mmcm_servo
    assign o_mmcm_drp_addr  = 7'd0;
    assign o_mmcm_drp_en    = 1'b0;
    assign o_mmcm_drp_we    = 1'b0;
    assign o_mmcm_drp_di    = 16'd0;
    assign o_mmcm_rst       = 1'b0;
    assign o_mmcm_ps_en     = 1'b0;
    assign o_mmcm_ps_incdec = 1'b0;
    assign mcsrv_stat_w     = 32'd0;
    assign mcsrv_locked_w   = 1'b0;
    assign mcsrv_phase_w    = 32'd0;
    assign mcsrv_ph_settled_w = 1'b0;
  end endgenerate

  // ---- one media clock for all outputs ----
  //! A chain with one master for each link: the CRF or AAF stream -> KL_mmcm_drp_servo -> the audio clock and its
  //! frames -> KL_media_grid_align -> media_tick_p, which paces the AAF talkers. The aligner works with the INTERNAL
  //! source too, so the CRF output, the AAF talkers and the audio pins share one clock whatever the source (#74, #629).
  //! At INTERNAL that is the audio clock as its dividers make it, with the oscillator's error. When the frames stop,
  //! the aligner lets go and the packets run at the nominal rate.
  //!
  //! The aligner keeps the close of a frame (frame_mark_w) apart from the tick, which reads the frame that was closed
  //! last. If the two meet, a frame is sent twice or is lost (#617). media_tick_q_r is one cycle late because a close
  //! in the tick's own cycle still belongs to that tick. MGA_KEEPOFF_CYC_C is the distance; docs/design/TIME_SYNC.md,
  //! "The guarded crossing", has the reason for its size and its limits.
  wire        mga_engaged_w /* verilator public_flat_rd */;
  wire signed [15:0] mga_err_w /* verilator public_flat_rd */;
  wire        mga_sel_w = int_clk_selected_r | follow_sel_r;
  //! 256 cycles, or a quarter of a sample in a bench whose clock is too slow for that
  localparam int unsigned MGA_SAMPLE_CYC_C  = MILAN_CLK_FREQ_HZ / 48_000;
  localparam int unsigned MGA_KEEPOFF_CYC_C = (MGA_SAMPLE_CYC_C / 4 < 256)
                                            ? MGA_SAMPLE_CYC_C / 4 : 256;
  logic media_tick_q_r;                  //! media_tick_p, one cycle late
  always_ff @(posedge axis_clk) begin : mga_tick_delay
    if (!axis_resetn) media_tick_q_r <= 1'b0;
    else              media_tick_q_r <= media_tick_p;
  end : mga_tick_delay
  KL_media_grid_align #(
    .CLK_FREQ_HZ_P      (MILAN_CLK_FREQ_HZ),
    .FS_HZ_P            (48_000),
    .LOCK_KEEPOFF_CYC_P (MGA_KEEPOFF_CYC_C)
  ) media_grid_align (
    .clk_i      (axis_clk),
    .rst_n      (axis_resetn),
    .sel_i      (mga_sel_w),
    .frame_ev_i (frame_mark_w),
    .tick_i     (media_tick_q_r),
    .u_o        (mnco_servo_trim_w),
    .engaged_o  (mga_engaged_w),
    .err_cyc_o      (mga_err_w)
  );
  assign mnco_servo_en_w = mga_sel_w;

  // ---- CRF output ----
  //! 500 PDUs a second (Milan v1.2 7.3.1). Its offset comes rounded from pres_round, so it does not round again.
  //! TLK_CRF_EV_NS_C stands beside the AAF packetizer (#773).
  KL_crf_tx #(.ROUND_MTT_P   (1'b0),
              .TC_P          (1'b1),
              .CLK_HZ_P      (MILAN_CLK_FREQ_HZ),
              .EV_LATE_NS_P  (TLK_CRF_EV_NS_C)) crf_tx (
    .clk_i (axis_clk), .rst_n (axis_resetn),
    //! every 96th media event, with its instant
    .ev_p_i (dom_ev_p_w), .ev_ns_i (dom_ns_w),
    //! only while the talker rule allows it, never the CSR bit alone
    .enable_i      (crft_emit_en_w),
    .sid_i         (crft_tx_sid_w),
    .dest_mac_i    (eff_crft_dmac_w),
    .station_mac_i ({cfg_mac_addr[7:0],   cfg_mac_addr[15:8],
                     cfg_mac_addr[23:16], cfg_mac_addr[31:24],
                     cfg_mac_addr[39:32], cfg_mac_addr[47:40]}),
    //! the CRF output's own presentation offset, rounded (IEEE 1722-2016 10.7 Equation (14), #632)
    .transit_ns_i  (pres_crf_ns_w),
    //! its bit 32, because the CRF timestamp has 64 bits
    .transit_c_i   (pres_crf_c_w),
    .ts_uncertain_i (clkv_tu_w),
    //! the mr bit to send, and tu and mr of the last PDU that was sent
    .mr_i          (crft_mr_w),
    .tu_last_o     (crft_tu_last_w),
    .mr_last_o     (crft_mr_last_w),
    //! the tag that the reservation declares
    .vlan_en_i  (crft_class_a_w),
    .vlan_pcp_i (crft_pcp_w),
    .vlan_vid_i (crft_vid_w),
    .m_axis_tdata (crft_tx_tdata), .m_axis_tkeep (crft_tx_tkeep),
    .m_axis_tvalid(crft_txs_tvalid_w), .m_axis_tlast (crft_tx_tlast),
    .m_axis_tready(crft_txs_tready_w),
    .tx_count_o (crft_count_w),
    .tspec_max_frame_o (crft_maxf_w)
  );

  //! The channels that the last accepted PDU had on the wire. The render path follows these and not the descriptors.
  wire [7:0] mon_wire_chans_w;
  wire [N_STREAMS*4-1:0] mon_wire_chans_all_w;   //! per-stream (follow-up 3)

  //! One monitor for all AAF inputs. The registers at 0x6B8 show input 0, and the window at 0x800 shows each of them.
  wire        avtprx_accept_p_w;
  wire [3:0]  avtprx_accept_idx_w;
  wire        pcmrx_pdu_p_w, pcmrx_drop_p_w;
  wire [3:0]  pcmrx_pdu_idx_w;
  wire [N_STREAMS-1:0] pcmrx_drop_mask_w;
  //! For the depacketizer (#948): a PDU was queued while its frame came in, and then the inputs that accepted it.
  wire        avtprx_enq_p_w, avtprx_done_p_w;
  wire [N_STREAMS-1:0] avtprx_done_mask_w;
  //! A stopped input discards a PDU here, after the monitor: it still receives and counts it (Milan v1.2 5.3.8.7, Table
  //! 5.6). A loop picks the bit, because the index has more values than the vector has bits.
  logic avtprx_stopped_w;
  always_comb begin : accept_stop_sel
    avtprx_stopped_w = 1'b0;
    for (int unsigned k = 0; k < ACMP_SINKS_C; k++) begin
      if (32'(avtprx_accept_idx_w) == k) avtprx_stopped_w = acmpl_stopped_v_w[k];
    end
  end : accept_stop_sel

  assign avtprx_accept_p = avtprx_accept_p_w && !avtprx_stopped_w;
  //! the same for each input of a PDU that several take
  wire [N_STREAMS-1:0] avtprx_deliver_w =
      avtprx_done_mask_w & ~acmpl_stopped_v_w[N_STREAMS-1:0];

  KL_avtp_rx_monitor_ctx #(
    .N_LISTENERS_P (N_STREAMS),
    .CLK_FREQ_HZ_P (MILAN_CLK_FREQ_HZ),
    .IVAL_CYC_P    (LDIAG_IVAL_CYC_P)
  ) avtp_rx_monitor (
    .clk_i (axis_clk), .rst_n (axis_resetn),
    .match_valid_i  (avtprx_match),
    .match_vec_i    (avtprx_vec_w),
    .subtype_i      (avtprx_subtype),
    .seq_num_i      (avtprx_seq),
    .ts_uncertain_i (avtprx_tu_bit),
    .ts_valid_i     (avtprx_tv_bit),
    .media_restart_i(avtprx_mr_bit),
    .avtp_ts_i      (avtprx_ts),
    .fsh_i          (avtprx_fsh),
    .bound_i        (strtbl_en_w),
    .bind_rise_i    (strtbl_bind_rise_w),
    .bind_fall_i    (strtbl_bind_fall_w),
    //! #762: a stopped input's silence or sequence gap interrupts no playback (5.3.8.7)
    .stopped_i      (acmpl_stopped_v_w[N_STREAMS-1:0]),
    .sid0_i         (acmpl_sid),
    .fmt0_i         (aecp_in0_fmt),
    .ptp_now_i      (ptp_now_w[31:0]),
    //! output 0's offset, as the limit for EARLY and LATE; it only counts and discards nothing
    .pres_ofs_i     (aecp_pres_offset[31:0]),
    //! the monitor does not use these two yet (#74)
    .clk_src_i      (media_clk_src_r),
    .servo_conv_i   (i2spb_converged),
    .render_sel_i   (route_render_sel_w),  //! route policy's RENDER stream
    .depkt_pdu_p_i    (pcmrx_pdu_p_w),
    .depkt_pdu_idx_i  (pcmrx_pdu_idx_w),
    .depkt_drop_p_i   (pcmrx_drop_p_w),
    .depkt_drop_mask_i (pcmrx_drop_mask_w),
    //! the window at 0x800
    .lctx_wr_en_i (csr_lctx_wr_p_w), .lctx_wr_addr_i (csr_lctx_wr_addr_w),
    .lctx_wr_data_i (lctx_wr_data_sane_w), .lctx_wr_rdy_o (lctx_wr_rdy_w),
    .lctx_rd_en_i (csr_lctx_rd_en_w), .lctx_rd_addr_i (csr_lctx_rd_addr_w),
    .lctx_rd_data_o (lctx_rd_data_w), .lctx_rd_valid_o (lctx_rd_valid_w),
    .cnt_media_locked_o       (avtprx_locked_c),
    .cnt_media_unlocked_o     (avtprx_unlocked_c),
    .cnt_stream_interrupted_o (avtprx_intr_c),
    .cnt_seq_mismatch_o       (avtprx_seqmm_c),
    .cnt_ts_uncertain_o       (avtprx_tu_c),
    .cnt_unsupported_fmt_o    (avtprx_unsupp_c),
    .cnt_frames_rx_o          (avtprx_frx_c),
    .wire_chans_o             (mon_wire_chans_w),
    .wire_chans_all_o         (mon_wire_chans_all_w),
    .diag_idx_i               (aecp_diag_idx_w),
    .diag_col_i               (mon_diag_col_w),
    //! the counter that diag_idx_i and diag_col_i name, for GET_COUNTERS
    .diag_q_o                 (mon_diag_q_w),
    .cnt_media_reset_o (avtprx_mreset_c),
    .cnt_late_ts_o     (avtprx_late_c),
    .cnt_early_ts_o    (avtprx_early_c),
    .cnt_ts_valid_o     (avtprx_tv_c),
    .cnt_ts_not_valid_o (avtprx_tnv_c),
    .media_locked_o (avtprx_locked),
    //! a counter of an input changed, so the processor sends the counters again (Table 5.22)
    .dirty_p_o      (avtprx_dirty_p_w),
    .pdu_accept_p_o   (avtprx_accept_p_w),
    .pdu_accept_idx_o (avtprx_accept_idx_w),
    .pdu_enq_p_o      (avtprx_enq_p_w),
    .pdu_done_p_o     (avtprx_done_p_w),
    .pdu_done_mask_o  (avtprx_done_mask_w),
    .last_ts_o      (avtprx_last_ts),
    .last_tsd_o     (avtprx_last_tsd)
  );

  // ---- AAF depacketizer ----
  //! It keeps a frame until the monitor has named the inputs that accept it, and then sends the samples once for each
  //! of them, 8 octets a beat, in the order of the wire (#948).
  //! Cycles from a PDU's timestamp to its samples. The render stage divides in that time (#632).
  localparam int RENDER_PAY_LEAD_C = 16;
  //! The longest PDU that the render stage must place: a frame has to fit the FIFO, and 38 octets of it are headers. A
  //! beat has two samples.
  localparam int DPKT_FIFO_BYTES_C = 2048;
  localparam int RENDER_MAX_EV_C   = 2 * ((DPKT_FIFO_BYTES_C - 38 + 7) / 8);
  wire        dpkt_hdr_p_w;
  wire [31:0] dpkt_hdr_ts_w;
  wire        dpkt_hdr_tv_w;
  KL_aaf_rx_depacketizer #(
    .N_STREAMS_P      (N_STREAMS),
    .FIFO_DEPTH_BYTES (DPKT_FIFO_BYTES_C),
    .PAY_LEAD_CYC_P   (RENDER_PAY_LEAD_C)
  ) aaf_rx_depkt (
    .clk_i (axis_clk), .rst_n (axis_resetn),
    //! ahead of the receive filter, as the parser
    .s_tdata_i  (rx_axis_from_mac.tdata),
    .s_tkeep_i  (rx_axis_from_mac.tkeep),
    .s_tvalid_i (rx_axis_from_mac.tvalid),
    .s_tready_i (rx_axis_from_mac.tready),
    .s_tlast_i  (rx_axis_from_mac.tlast),
    //! the monitor's verdicts; tuser says for which input a copy is
    .pdu_enq_p_i     (avtprx_enq_p_w),
    .pdu_done_p_i    (avtprx_done_p_w),
    .pdu_done_mask_i (avtprx_deliver_w),
    .m_axis_tdata (dpkt_pcm_tdata_w),
    .m_axis_tkeep (), //! Listener PCM output is always a full 8-byte beat.
    .m_axis_tvalid(dpkt_pcm_tvalid_w),
    .m_axis_tlast (dpkt_pcm_tlast_w),
    .m_axis_tuser (dpkt_pcm_tuser_w),
    .m_axis_tready(dpkt_pcm_tready_w),
    .hdr_p_o  (dpkt_hdr_p_w),
    .hdr_ts_o (dpkt_hdr_ts_w),
    .hdr_tv_o (dpkt_hdr_tv_w),
    .pdus_o  (pcmrx_pdus),
    .drops_o (pcmrx_drops),
    .pdu_out_p_o (pcmrx_pdu_p_w), .pdu_out_idx_o (pcmrx_pdu_idx_w),
    .drop_p_o (pcmrx_drop_p_w), .drop_mask_o (pcmrx_drop_mask_w)
  );

  // ---- which input is rendered ----
  //! Bit 1 of an input's route field says RENDER, and the lowest such input wins. Bit 0 is not used.
  wire [TDATA_WIDTH-1:0] dpkt_pcm_tdata_w;
  wire                   dpkt_pcm_tvalid_w, dpkt_pcm_tlast_w;
  wire [3:0]             dpkt_pcm_tuser_w;
  wire                   dpkt_pcm_tready_w;

  //! The LOOP source of the capture crossbar is a copy of the beats that the render path takes, so it can hold nothing
  //! up. LOOPBACK_P = 0: no strobe, and nothing is built for it.
  assign lb_tap_tdata_w  = dpkt_pcm_tdata_w;
  assign lb_tap_tvalid_w = (LOOPBACK_P != 0)
                           && dpkt_pcm_tvalid_w && dpkt_pcm_tready_w;
  assign lb_tap_tlast_w  = dpkt_pcm_tlast_w;
  assign lb_tap_tuser_w  = dpkt_pcm_tuser_w;
  //! the channels that the PDUs of each stream have on the wire
  assign lb_tap_chans_w  = mon_wire_chans_all_w[LB_STREAMS_C*4-1:0];
  wire [TDATA_WIDTH-1:0] rend_pcm_tdata_w;
  //! public: a bench reads it
  wire                   rend_pcm_tvalid_w /* verilator public_flat_rd */;
  wire                   rend_pcm_tlast_w;
  wire [3:0]             route_render_sel_w;

  KL_pcm_route #(
    .N_LISTENERS_P (N_STREAMS)
  ) pcm_route (
    .clk_i (axis_clk), .rst_n (axis_resetn),
    .s_tdata_i (dpkt_pcm_tdata_w), .s_tvalid_i (dpkt_pcm_tvalid_w),
    .s_tlast_i (dpkt_pcm_tlast_w), .s_tuser_i (dpkt_pcm_tuser_w),
    .s_tready_o (dpkt_pcm_tready_w),
    //! from CTRL [2:1] of the window at 0x800
    .route_wr_en_i (wing_route_we_r), .route_wr_idx_i (wing_idx_r),
    .route_wr_val_i (wing_route_r),
    .render_tvalid_o (rend_pcm_tvalid_w), .render_tdata_o (rend_pcm_tdata_w),
    .render_tlast_o (rend_pcm_tlast_w),
    .render_sel_o (route_render_sel_w), .render_active_o ()
  );

  // ---- I2S playback ----
  //! Channels 0 and 1 of the rendered input on a DAC. It takes a copy of the beats, so nothing waits for it. I2SPB_P =
  //! 0 builds none of it: the pins stay low and the counters read 0.
  //!
  //! The low-pass filter is for this output alone. LPF_CTRL (0x72C) [0] switches it, and it needs a stream of two
  //! channels. LPF_P = 0 is the same as switched off.
  generate if (LPF_P != 0) begin : g_pcm_lpf
    KL_pcm_lpf pcm_lpf (
      .clk_i (axis_clk), .rst_n (axis_resetn),
      .enable_i (cfg_lpf_enable),
      .chans_i  ({2'b0, mon_wire_chans_w}),   //! wire truth (2ch engages)
      .s_tdata  (rend_pcm_tdata_w),
      .s_tvalid (rend_pcm_tvalid_w),
      .s_tready (1'b1), //! The filter observes a clone and cannot stall routing.
      .m_tdata  (pcm_lpf_tdata),
      .m_tvalid (pcm_lpf_tvalid),
      .active_o (pcm_lpf_active)
    );
  end else begin : g_no_pcm_lpf
    assign pcm_lpf_tdata  = 64'd0;
    assign pcm_lpf_tvalid = 1'b0;
    assign pcm_lpf_active = 1'b0;
  end endgenerate

  //! What the DAC plays: the rendered input, or channels 0 and 1 of the render crossbar, one sample at each media tick
  //! and without the filter (KL_i2s_feed_mux, below).
  wire [TDATA_WIDTH-1:0] i2s_feed_tdata_w;
  wire                   i2s_feed_tvalid_w, i2s_feed_tready_w, i2s_feed_tlast_w;
  wire [7:0]             i2s_feed_chans_w;
  wire                   i2s_feed_lpf_act_w;

  //! A new grandmaster may have moved the PHC by seconds, so the playback FIFO goes back to its middle at once. The
  //! first grandmaster after a reset does not count. Only the FIFO here needs it: the render stage goes by timestamps
  //! (#632).
  logic [63:0] gm_recentre_q_r;
  logic        gm_recentre_p_r;
  always_ff @(posedge axis_clk) begin : g_gm_recentre
    if (!axis_resetn) begin
      gm_recentre_q_r <= '0;
      gm_recentre_p_r <= 1'b0;
    end else begin
      gm_recentre_q_r <= cfg_adp_gptp_gm;
      gm_recentre_p_r <= (cfg_adp_gptp_gm != gm_recentre_q_r) &&
                         (gm_recentre_q_r != 64'd0);
    end
  end : g_gm_recentre
  //! the source and the aligner's state one cycle ago, for the settle recentre below
  localparam int unsigned SRC_SETTLE_ERR_C   = (MILAN_CLK_FREQ_HZ / 48_000) / 64;
  localparam int unsigned SRC_SETTLE_TICKS_C = 2048;
  logic [15:0] src_recentre_q_r;   //! the selected index last seen
  logic        mga_engaged_q_r;
  wire signed [15:0] mga_err_abs_w = (mga_err_w < 16'sd0) ? -mga_err_w : mga_err_w;
  always_ff @(posedge axis_clk) begin : g_src_edges
    if (!axis_resetn) begin
      src_recentre_q_r <= 16'd0;
      mga_engaged_q_r  <= 1'b0;
    end else begin
      src_recentre_q_r <= media_clk_src_r;
      mga_engaged_q_r  <= mga_engaged_w;
    end
  end : g_src_edges
  // ---- settle recentre (#645, #647) ----
  //! After each disturbance of the media clock the LOOP queues of the capture crossbar go back to their middle once,
  //! when the clock has settled. Earlier, the rest of the movement would shift them again.
  //!
  //! These arm it:
  //!   a new source
  //!   the aligner engages
  //!   at INTERNAL, the first PDU of a new binding, because the queue starts wherever that PDU lands
  //!   the aligner is more than SETTLE_EXC_ERR_C cycles off; after a recentre, first SRC_SETTLE_TICKS_C quiet ticks
  //!
  //! It fires when the clock was steady for long enough in one run:
  //!   a stream is followed   the servo is locked, for SETTLE_LOCK_WIN_C of its windows
  //!   INTERNAL               the aligner is within SRC_SETTLE_ERR_C or off, for SRC_SETTLE_TICKS_C ticks
  //!   in any case            2^SETTLE_CEIL_LOG2_C ticks (21.8 s) after the last cause
  //!
  //! With a CRF stream the servo may go on to move the phase by up to half a sample
  //! (docs/design/MEDIA_CLOCK_FOLLOWING.md, Phase alignment).
  //!
  //! an aligner at rest moves by one cycle
  localparam int unsigned SETTLE_EXC_ERR_C   = 2;
  localparam int unsigned SETTLE_LOCK_WIN_C  = 8;
  //! those windows in media ticks
  localparam int unsigned SETTLE_LOCK_TICKS_C =
      SETTLE_LOCK_WIN_C * (1 << MCSRV_WIN_LOG2_C) * (48_000 / 1000);
  localparam int unsigned SETTLE_RUN_W_C     = $clog2(SETTLE_LOCK_TICKS_C + 1);
  localparam int unsigned SETTLE_CEIL_LOG2_C = 20;
  logic                        settle_pend_r /* verilator public_flat_rd */;
  logic                        settle_recover_r /* verilator public_flat_rd */;
  logic [SETTLE_RUN_W_C-1:0]   settle_run_ticks_r /* verilator public_flat_rd */;
  logic [SETTLE_CEIL_LOG2_C:0] settle_ceil_ticks_r;
  wire settle_exc_w = mga_engaged_w &&
                      (mga_err_abs_w > 16'(signed'(SETTLE_EXC_ERR_C)));
  //! A LOOP stream waits from its binding for the end of its first PDU, where its queue starts. An unbind ends the
  //! wait. While a stream's clock is followed this PDU arms nothing.
  logic [LB_STREAMS_C-1:0] settle_bind_wait_r;
  logic [LB_STREAMS_C-1:0] settle_bind_pdu_w;
  always_comb begin : settle_bind_pdu
    for (int s = 0; s < LB_STREAMS_C; s++) begin
      settle_bind_pdu_w[s] = settle_bind_wait_r[s] && lb_tap_tvalid_w &&
                             lb_tap_tlast_w && (32'(lb_tap_tuser_w) == s);
    end
  end : settle_bind_pdu
  wire settle_bind_arm_w = !follow_sel_r && (|settle_bind_pdu_w);
  always_ff @(posedge axis_clk) begin : g_settle_bind_wait
    if (!axis_resetn) settle_bind_wait_r <= '0;
    else settle_bind_wait_r <= (settle_bind_wait_r | strtbl_bind_rise_w[LB_STREAMS_C-1:0]) &
                               ~settle_bind_pdu_w & ~strtbl_bind_fall_w[LB_STREAMS_C-1:0];
  end : g_settle_bind_wait
  wire settle_arm_w = (media_clk_src_r != src_recentre_q_r) ||
                      (mga_engaged_w && !mga_engaged_q_r) ||
                      settle_bind_arm_w ||
                      (settle_exc_w && !settle_pend_r && !settle_recover_r);
  wire settle_steady_w = follow_sel_r
                         ? mcsrv_locked_w
                         : (!mga_engaged_w ||
                            (mga_err_abs_w <= 16'(signed'(SRC_SETTLE_ERR_C))));
  wire [SETTLE_RUN_W_C-1:0] settle_need_w = follow_sel_r
                                            ? SETTLE_RUN_W_C'(SETTLE_LOCK_TICKS_C)
                                            : SETTLE_RUN_W_C'(SRC_SETTLE_TICKS_C);
  wire settle_fire_w = (settle_run_ticks_r >= settle_need_w) ||
                       settle_ceil_ticks_r[SETTLE_CEIL_LOG2_C];
  always_ff @(posedge axis_clk) begin : g_settle_recentre
    if (!axis_resetn) begin
      settle_pend_r       <= 1'b0;
      settle_recover_r    <= 1'b0;
      settle_run_ticks_r  <= '0;
      settle_ceil_ticks_r <= '0;
      settle_recentre_p_r <= 1'b0;
    end else begin
      settle_recentre_p_r <= 1'b0;
      if (settle_arm_w) begin
        settle_pend_r       <= 1'b1;
        settle_run_ticks_r  <= '0;
        settle_ceil_ticks_r <= '0;
      end else if (settle_pend_r) begin
        if (settle_fire_w) begin
          settle_pend_r       <= 1'b0;
          settle_run_ticks_r  <= '0;
          settle_ceil_ticks_r <= '0;
          settle_recentre_p_r <= 1'b1;
          settle_recover_r    <= 1'b1;
        end else begin
          if (media_tick_p) begin
            settle_run_ticks_r  <= settle_steady_w ? settle_run_ticks_r + 1'b1 : '0;
            settle_ceil_ticks_r <= settle_ceil_ticks_r + 1'b1;
          end
          if (settle_exc_w) settle_run_ticks_r <= '0;
        end
      end else if (settle_recover_r) begin
        if (!mga_engaged_w || settle_exc_w) begin
          settle_run_ticks_r <= '0;
        end else if (settle_run_ticks_r >= SETTLE_RUN_W_C'(SRC_SETTLE_TICKS_C)) begin
          settle_recover_r   <= 1'b0;
          settle_run_ticks_r <= '0;
        end else if (media_tick_p) begin
          settle_run_ticks_r <= settle_run_ticks_r + 1'b1;
        end
      end
    end
  end : g_settle_recentre

  generate if (I2SPB_P != 0) begin : g_i2s_player
  KL_i2s_playback #(.MCLK_DIV_LOG2(MCLK_DIV_LOG2_C),
                    .CLK_FREQ_HZ(MILAN_CLK_FREQ_HZ),
                    //! the FIFO's middle: 12 samples of one packet of two channels, and 4 for the clock crossing; about
                    //! 167 us
                    .SETPOINT_P((6 * 2) + 4)) i2s_player (
    .clk_i (axis_clk), .rst_n (axis_resetn),
    .clk_audio_i  (clk_audio_i),
    .servo_en_i   (follow_sel_r),
    .recenter_p_i (gm_recentre_p_r),
    .pcm_tdata_i  (i2s_feed_tdata_w),
    .lpf_tdata_i  (pcm_lpf_tdata),
    .lpf_tvalid_i (pcm_lpf_tvalid),
    .lpf_active_i (i2s_feed_lpf_act_w),
    .pcm_tvalid_i (i2s_feed_tvalid_w),
    .pcm_tready_i (i2s_feed_tready_w),
    .pcm_tlast_i  (i2s_feed_tlast_w),
    .wire_chans_i (i2s_feed_chans_w),
    .i2s_mclk_o (i2s_dac_mclk_o), .i2s_sclk_o (i2s_dac_sclk_o),
    .i2s_lrck_o (i2s_dac_lrck_o), .i2s_sdin_o (i2s_dac_sdin_o),
    .clr_under_i (cfg_i2spb_clru), .clr_over_i (cfg_i2spb_clro),
    .underruns_o (i2spb_underruns), .overruns_o (i2spb_overruns),
    .trim_o (i2spb_trim), .fill_o (i2spb_fill),
    //! not Table 5.6's MEDIA_RESET, which counts the mr bit; the FIFO's own faults count in I2SPB_STAT
    .media_reset_p_o (),
    .converged_o     (i2spb_converged),
    .dbg_frame_o     (i2spb_dbg_frame)
  );
  end else begin : g_no_i2s_player
    assign i2s_dac_mclk_o  = 1'b0;
    assign i2s_dac_sclk_o  = 1'b0;
    assign i2s_dac_lrck_o  = 1'b0;
    assign i2s_dac_sdin_o  = 1'b0;
    assign i2spb_underruns = 16'd0;
    assign i2spb_overruns  = 16'd0;
    assign i2spb_trim      = 16'sd0;
    assign i2spb_fill      = 16'd0;
    assign i2spb_converged = 1'b0;
    assign i2spb_dbg_frame = 32'd0;
  end endgenerate

  // ---- render crossbar ----
  //! It takes a copy of the samples, so it can hold nothing up, and at each tick it gives CHMAP_PHYS_C output channels
  //! by the input maps (docs/CHANNEL_MAP_64.md). The I2S channels go to the DAC, the TDM channels to the serializer
  //! below.
  wire [CHMAP_PHYS_C*24-1:0] chmap_phys_w;
  //! public: a bench counts these pulses
  wire                       chmap_phys_v_w /* verilator public_flat_rd */;
  wire [CHMAP_PHYS_C-1:0]    chmap_mapped_mask_w;

  // ---- when a sample is played (#632) ----
  //! KL_render_queue puts each sample in the frame that its presentation time names (IEEE 1722-2016 4.3.2, 7.5;
  //! docs/design/MEDIA_CLOCK_FOLLOWING.md, Listener presentation). At each media event it hands the crossbar the frame
  //! that the TDM output plays RENDER_LEAD_C frames later.
  //!
  //!   RENDER_PIPE_NS_C      the longest way from the queue to the frame start that takes the samples
  //!   RENDER_PIPE_MIN_NS_C  the shortest
  //!   MAX_HOLD_NS_P         what a listener must be able to hold, 2.126 ms (Milan v1.2 4.4.2.1)
  //!
  //! A sample whose time is past or too far ahead is dropped, and its PDU counts once as late or early. A PDU without a
  //! timestamp is dropped whole and counts as untimed.
  localparam int RENDER_PAIRS_C   = (RX_WIRE_CHANS_C + 1) / 2;
  localparam longint RENDER_PIPE_MIN_NS_C = KL_media_if_latency_pkg::out_pipe_ns(
      0, N_STREAMS, RENDER_PAIRS_C, AUDIO_IF_RENDER_SLOTS_P, 64'(MILAN_CLK_FREQ_HZ),
      64'(AUDIO_IF_CLK_HZ_P), 1'b0);
  localparam longint RENDER_PIPE_NS_C = KL_media_if_latency_pkg::out_pipe_ns(
      0, N_STREAMS, RENDER_PAIRS_C, AUDIO_IF_RENDER_SLOTS_P, 64'(MILAN_CLK_FREQ_HZ),
      64'(AUDIO_IF_CLK_HZ_P), 1'b1);
  localparam int RENDER_LEAD_C = KL_media_if_latency_pkg::out_lead_frames(
      64'(DOM_MARK_LAT_NS_C), RENDER_PIPE_NS_C, 64'(AUDIO_IF_FS_HZ_P));
  //! both ways must end at the same frame start, with 50 ns to spare on either side
  if (!KL_media_if_latency_pkg::out_lead_ok(64'(DOM_MARK_LAT_NS_C), RENDER_PIPE_MIN_NS_C,
                                            RENDER_PIPE_NS_C, 64'(AUDIO_IF_FS_HZ_P), 64'd50))
  begin : g_render_lead_guard
    $error("milan_datapath: the render read at the domain event (%0d ns after its frame instant) reaches the TDM lane %0d to %0d ns later, which straddles a frame start: the out-lead %0d is not one frame start for every delay",
           DOM_MARK_LAT_NS_C, RENDER_PIPE_MIN_NS_C, RENDER_PIPE_NS_C, RENDER_LEAD_C);
  end : g_render_lead_guard

  //! public: a bench reads which sample is played
  wire [TDATA_WIDTH+24*(INPUT_LOOPBACK_P != 0)-1:0] rq_tdata_w  /* verilator public_flat_rd */;
  wire                   rq_tvalid_w /* verilator public_flat_rd */;
  wire                   rq_tlast_w;
  wire [3:0]             rq_tuser_w;
  wire [N_STREAMS*4-1:0] rq_wire_chans_w;
  wire                   rq_render_tick_p_w;
  //! RENDER_STAT (0x8DC) shows these (#443). public: a bench compares them with the register
  wire [N_STREAMS-1:0]   rq_pop_p_w      /* verilator public_flat_rd */;
  wire [N_STREAMS*8-1:0] rq_lead_w       /* verilator public_flat_rd */;
  wire [N_STREAMS-1:0]   rq_idle_w       /* verilator public_flat_rd */;
  wire [N_STREAMS-1:0]   rq_converged_w  /* verilator public_flat_rd */;
  wire [15:0]            rq_late_w       /* verilator public_flat_rd */;
  wire [15:0]            rq_early_w      /* verilator public_flat_rd */;
  wire [15:0]            rq_untimed_w    /* verilator public_flat_rd */;
  wire [15:0]            rq_slips_w      /* verilator public_flat_rd */;
  //! the PDUs dropped for one of these reasons; it stops at its top
  wire [15:0]            rq_refused_w    /* verilator public_flat_rd */;

  for (genvar s = 0; s < N_STREAMS; s++) begin : g_render_status
    assign render_status_w[s*32 +: 32] =
        {rq_refused_w, 6'd0, rq_converged_w[s], rq_idle_w[s],
         rq_lead_w[s*8 +: 8]};
  end : g_render_status

  if (INPUT_LOOPBACK_P != 0 && (ADP_DMAP_IN_KEYS_C != INPUT_LOOP_FIRST_C + INPUT_LOOP_CH_C))
  begin : g_input_loop_shape
    $error("input loopback requires its generated 16-key or 64-key topology");
  end
  KL_render_queue #(
    .INPUT_LOOPBACK_P (INPUT_LOOPBACK_P),
    .INPUT_KEYS_P (AMAP_IN_KEYS_C),
    .INPUT_FIRST_P (INPUT_LOOP_FIRST_C),
    .INPUT_CH_P (INPUT_LOOP_CH_C),
    .N_STREAMS_P    (N_STREAMS),
    .N_CH_P         (RX_WIRE_CHANS_C),
    .FS_HZ_P        (AUDIO_IF_FS_HZ_P),
    .MAX_HOLD_NS_P  (2_126_000),
    .EV_LAT_NS_P    (DOM_MARK_LAT_NS_C),
    .N_IF_P         (1),
    .IF_LEAD_P      (32'(RENDER_LEAD_C)),
    .PAY_LEAD_CYC_P (RENDER_PAY_LEAD_C),
    .MAX_EV_P       (RENDER_MAX_EV_C),
    .CLK_FREQ_HZ_P  (MILAN_CLK_FREQ_HZ)
  ) render_queue (
    .clk_i (axis_clk), .rst_n (axis_resetn),
    .hdr_p_i      (dpkt_hdr_p_w),
    .hdr_ts_ns_i  (dpkt_hdr_ts_w),
    .hdr_tv_i     (dpkt_hdr_tv_w),
    //! a copy of the beats that the render path takes
    .s_tdata_i    ({{(INPUT_LOOPBACK_P != 0){amap_in_store_r,
                     (input_loop_invalidate_w || !dom_live_w),
                     8'(cmap_walk_ns_w >> 32), cmap_walk_ns_w[31:0]}}, dpkt_pcm_tdata_w}),
    .s_tvalid_i   (dpkt_pcm_tvalid_w && dpkt_pcm_tready_w),
    .s_tlast_i    (dpkt_pcm_tlast_w),
    .s_tuser_i    (dpkt_pcm_tuser_w),
    .wire_chans_i (mon_wire_chans_all_w),
    //! the media event and its instant
    .ev_p_i       (dom_ev_p_w),
    .ev_ns_i      (dom_ns_w[31:0]),
    //! the end of a binding empties the input's queue, so nothing old is played after the next one
    .flush_i      (strtbl_bind_fall_w),
    .m_tdata_o    (rq_tdata_w),
    .m_tvalid_o   (rq_tvalid_w),
    .m_tlast_o    (rq_tlast_w),
    .m_tuser_o    (rq_tuser_w),
    .m_wire_chans_o  (rq_wire_chans_w),
    .render_tick_p_o (rq_render_tick_p_w),
    .pop_p_o      (rq_pop_p_w),
    .lead_o       (rq_lead_w),
    .idle_o       (rq_idle_w),
    .converged_o  (rq_converged_w),
    .late_o       (rq_late_w),
    .early_o      (rq_early_w),
    .refused_o    (rq_refused_w),
    .untimed_o    (rq_untimed_w),
    .slips_o      (rq_slips_w)
  );
  //! the whole input map as the crossbar has it
  wire [CHMAP_PHYS_C*8-1:0]  rmap_flat_w;

  KL_chan_map_render #(
    .N_STREAMS_P  (N_STREAMS),
    //! as many channels a stream as the capture crossbar's LOOP source has
    .N_CH_P       (RX_WIRE_CHANS_C),
    .N_PHYS_P     (CHMAP_PHYS_C)
  ) chan_map_render (
    .clk_i (axis_clk), .rst_n (axis_resetn),
    //! at each media event, one sample of each channel of each stream
    .s_tdata_i  (rq_tdata_w[63:0]),
    .s_tvalid_i (rq_tvalid_w),
    .s_tlast_i  (rq_tlast_w),
    .s_tuser_i  (rq_tuser_w),
    //! the stage's own channel counts: it makes an odd one even
    .wire_chans_i (rq_wire_chans_w),
    //! after the stage has given its samples, so they are played in the same tick
    .tick_i (rq_render_tick_p_w),
    //! From the edit server or, while no transaction is open, from software (0x900). A cluster without a place here is
    //! dropped: its number cut to the address would hit another output. The compares have 32 bits, so they hold for any
    //! CHMAP_PHYS_C.
    .map_wr_en_i   ((aecp_dmap_wr_p_w &&
                     32'(aecp_dmap_wr_addr_w) < CHMAP_PHYS_C) ||
                    (!aecp_dmap_wr_p_w && !amap_edit_txn_active_r
                     && !amap_boot_busy_w && !aecp_locked
                     && cfg_chmap_wr_en &&
                     !cfg_chmap_wr_side &&
                     cfg_chmap_rphys_w[6]
                     && (32'(cfg_chmap_rphys_w[5:0]) < CHMAP_PHYS_C))),
    .map_wr_addr_i (aecp_dmap_wr_p_w
                    ? aecp_dmap_wr_addr_w[$clog2(CHMAP_PHYS_C)-1:0]
                    : cfg_chmap_rphys_w[$clog2(CHMAP_PHYS_C)-1:0]),
    //! Software's word has 16 bits (docs/CHANNEL_MAP_64.md): this is mapped, source, stream, channel. The edit server's
    //! word has that form already.
    .map_wr_data_i (aecp_dmap_wr_p_w ? aecp_dmap_wr_word_w
                    : {cfg_chmap_wr_data[15], cfg_chmap_wr_data[12],
                       cfg_chmap_wr_data[6:4], cfg_chmap_wr_data[2:0]}),
    //! for CHMAP_SNAP; rmap_rd_valid_r is its valid bit
    .map_rd_addr_i (cfg_chmap_rd_addr[$clog2(CHMAP_PHYS_C)-1:0]),
    .map_rd_data_o (rmap_rd_data_w),
    .map_flat_o (rmap_flat_w),
    .phys_smp_o (chmap_phys_w), .phys_valid_o (chmap_phys_v_w),
    .mapped_mask_o (chmap_mapped_mask_w)
  );

  //! what the DAC plays, and at what pace
  KL_i2s_feed_mux i2s_feed_mux (
    .clk_i (axis_clk), .rst_n (axis_resetn),
    //! a shape with dynamic input maps always plays from the crossbar, the others only with CHMAP_CTRL [0]
    .sel_render_i (aecp_dmap_dyn_w | cfg_chmap_enable),
    .tap_tdata_i  (rend_pcm_tdata_w),
    .tap_tvalid_i (rend_pcm_tvalid_w),
    .tap_tready_i (1'b1), //! The feed selector observes a non-blocking clone.
    .tap_tlast_i  (rend_pcm_tlast_w),
    .tap_chans_i  (mon_wire_chans_w),
    .lpf_active_i (pcm_lpf_active),
    //! the DAC lane is the crossbar's I2S key window, named once above
    .phys_l_i     (chmap_phys_w[(CHMAP_RPHYS_I2S_BASE_C + 0)*24 +: 24]),
    .phys_r_i     (chmap_phys_w[(CHMAP_RPHYS_I2S_BASE_C + 1)*24 +: 24]),
    .phys_valid_i (chmap_phys_v_w),
    .phys_armed_i (|chmap_mapped_mask_w[CHMAP_RPHYS_I2S_BASE_C
                                        +: CHMAP_RPHYS_I2S_N_C]),
    .pcm_tdata_o (i2s_feed_tdata_w), .pcm_tvalid_o (i2s_feed_tvalid_w),
    .pcm_tready_o (i2s_feed_tready_w), .pcm_tlast_o (i2s_feed_tlast_w),
    .chans_o (i2s_feed_chans_w), .lpf_active_o (i2s_feed_lpf_act_w),
    .feeds_o (),   //! Optional selector activity diagnostic is not published.
    .unarmed_o (), //! Optional unarmed diagnostic is not published.
    .src_render_o () //! Optional source diagnostic is not published.
  );

  // ---- TDM output (#447) ----
  //! The crossbar's TDM channels go into the slots, and the frame is committed once all of them are written. The fabric
  //! makes the bus clock (KL_tdm_render_master) or a codec does (KL_tdm_render).
  //!
  //! When the fabric makes the clock and the binding of a stream that is played here ends, the output goes silent, so
  //! nothing old repeats. Frames are committed again once each stream that is played here has a new sample
  //! (docs/CHANNEL_MAP_64.md, 3.1).
  //! public: a bench reads the counters and the state
  wire [15:0] tdmr_frames_w    /* verilator public_flat_rd */;
  wire [15:0] tdmr_underruns_w /* verilator public_flat_rd */;
  wire [15:0] tdmr_skips_w     /* verilator public_flat_rd */;
  wire [15:0] tdmr_overruns_w  /* verilator public_flat_rd */;
  wire [15:0] tdmr_epochs_w    /* verilator public_flat_rd */;
  wire        tdmr_commit_en_w /* verilator public_flat_rd */;
  //! public: three instants for a bench that measures the delay: a frame is committed (axis_clk), a frame starts, and a
  //! frame with new samples starts (both clk_tdm_i)
  wire        tdmr_commit_p_w  /* verilator public_flat_rd */;
  wire        tdmr_frame_p_w   /* verilator public_flat_rd */;
  wire        tdmr_adopt_p_w   /* verilator public_flat_rd */;

  //! The streams that are played here, by the maps of the TDM channels. The end of another binding silences nothing.
  logic [N_STREAMS-1:0] tdmr_lane_streams_w /* verilator public_flat_rd */;
  always_comb begin : tdm_lane_streams
    logic [7:0] rword;
    tdmr_lane_streams_w = '0;
    for (int k = 0; k < CHMAP_RPHYS_TDM_N_C; k++) begin
      rword = rmap_flat_w[(CHMAP_RPHYS_TDM_BASE_C + k)*8 +: 8];
      if (rword[7] && !rword[6]) begin
        for (int s = 0; s < N_STREAMS; s++)
          if (32'(rword[5:3]) == s) tdmr_lane_streams_w[s] = 1'b1;
      end
    end
  end : tdm_lane_streams

  wire tdmr_epoch_evt_w = |(strtbl_bind_fall_w & tdmr_lane_streams_w);

  //! A stream is fresh again when the render stage has played a sample of it, not when its queue has filled.
  logic [N_STREAMS-1:0] tdmr_fresh_r;
  always_ff @(posedge axis_clk) begin : tdm_lane_freshness
    if (!axis_resetn) tdmr_fresh_r <= '0;
    else begin
      for (int s = 0; s < N_STREAMS; s++) begin
        if (strtbl_bind_fall_w[s])  tdmr_fresh_r[s] <= 1'b0;
        else if (rq_pop_p_w[s])     tdmr_fresh_r[s] <= 1'b1;
      end
    end
  end : tdm_lane_freshness
  //! a stream that is not played here need not be fresh
  wire tdmr_fresh_w = &(tdmr_fresh_r | ~tdmr_lane_streams_w);

  generate if (AUDIO_IF_RENDER_SLOTS_P == 0) begin : g_tdm_render_parked
    //! no TDM output in this shape
    assign tdm_dout_o       = 1'b0;
    assign tdmr_commit_en_w = 1'b0;
    assign tdmr_commit_p_w  = 1'b0;
    assign tdmr_frame_p_w   = 1'b0;
    assign tdmr_adopt_p_w   = 1'b0;
    assign tdmr_frames_w    = 16'd0;
    assign tdmr_underruns_w = 16'd0;
    assign tdmr_skips_w     = 16'd0;
    assign tdmr_overruns_w  = 16'd0;
    assign tdmr_epochs_w    = 16'd0;
  end else begin : g_tdm_render_live
    localparam int RSLOT_W_C = (AUDIO_IF_RENDER_SLOTS_P <= 1) ? 1
                             : $clog2(AUDIO_IF_RENDER_SLOTS_P);
    localparam int RLAST_C   = AUDIO_IF_RENDER_SLOTS_P - 1;

    //! at each tick, writes the TDM channels into the slots one by one and then commits the frame
    logic                 tdmr_wr_en_r;
    logic [RSLOT_W_C-1:0] tdmr_slot_r;
    logic [23:0]          tdmr_data_r;
    logic                 tdmr_tick_r;
    logic                 tdmr_busy_r;
    always_ff @(posedge axis_clk) begin : chmap_tdm_adapter
      if (!axis_resetn) begin
        tdmr_wr_en_r <= 1'b0; tdmr_slot_r <= '0; tdmr_data_r <= 24'd0;
        tdmr_tick_r  <= 1'b0; tdmr_busy_r <= 1'b0;
      end else begin
        tdmr_wr_en_r <= 1'b0;
        tdmr_tick_r  <= 1'b0;
        //! silenced: this frame is given up, and the next one writes every slot again
        if (!tdmr_commit_en_w) begin
          tdmr_busy_r <= 1'b0;
        end else if (!tdmr_busy_r) begin
          if (chmap_phys_v_w) begin
            tdmr_busy_r  <= 1'b1;
            tdmr_slot_r  <= '0;
            tdmr_wr_en_r <= 1'b1;
            tdmr_data_r  <= chmap_phys_w[CHMAP_RPHYS_TDM_BASE_C*24 +: 24];
          end
        end else if (32'(tdmr_slot_r) == RLAST_C) begin
          tdmr_busy_r <= 1'b0;
          tdmr_tick_r <= 1'b1;             //! commit after the last slot
        end else begin
          tdmr_slot_r  <= tdmr_slot_r + 1'b1;
          tdmr_wr_en_r <= 1'b1;
          tdmr_data_r  <= chmap_phys_w[(CHMAP_RPHYS_TDM_BASE_C
                                        + 32'(tdmr_slot_r) + 1)*24 +: 24];
        end
      end
    end : chmap_tdm_adapter

    assign tdmr_commit_p_w = tdmr_tick_r;

    if (AUDIO_IF_MASTER_P != 0) begin : g_master
      //! the block that makes the bus clock also paces the serializer; slots without a channel send 0 (#584)
      KL_tdm_render_master #(
        .SLOTS_P       (AUDIO_IF_RENDER_SLOTS_P),
        .BUS_SLOTS_P   (AUDIO_IF_SLOTS_P),
        .SLOT_BITS_P   (AIF_WORD_BITS_C),
        .FIFO_LOG2_P   (2),
        .FRAME_POS_W_P (AIF_FPOS_W_C)
      ) chan_tdm_render (
        .clk_i (axis_clk), .rst_n (axis_resetn),
        .smp_wr_en_i   (tdmr_wr_en_r),
        .smp_wr_slot_i (tdmr_slot_r),
        .smp_wr_data_i (tdmr_data_r),
        .tick_i        (tdmr_tick_r),
        .epoch_evt_i   (tdmr_epoch_evt_w),
        .fresh_i       (tdmr_fresh_w),
        .commit_en_o   (tdmr_commit_en_w),
        .clk_tdm_i     (clk_tdm_i),
        .bclk_rise_i   (aifm_bclk_rise_w),
        .bclk_fall_i   (aifm_bclk_fall_w),
        .frame_pos_i   (aifm_frame_pos_w),
        .tdm_dout_o    (tdm_dout_o),
        .frame_start_o (tdmr_frame_p_w),
        .adopt_p_o     (tdmr_adopt_p_w),
        .frames_o      (tdmr_frames_w),
        .underruns_o   (tdmr_underruns_w),
        .skips_o       (tdmr_skips_w),
        .overruns_o    (tdmr_overruns_w),
        .epochs_o      (tdmr_epochs_w)
      );
    end else begin : g_slave
      //! This serializer does not go silent as the other one does. No tracked configuration uses it
      //! (docs/CHANNEL_MAP_64.md).
      KL_tdm_render #(
        .SLOTS_P     (AUDIO_IF_RENDER_SLOTS_P),
        .SLOT_BITS_P (AIF_WORD_BITS_C)
      ) chan_tdm_render (
        .clk_i (axis_clk), .rst_n (axis_resetn),
        .smp_wr_en_i   (tdmr_wr_en_r),
        .smp_wr_slot_i (tdmr_slot_r),
        .smp_wr_data_i (tdmr_data_r),
        .tick_i        (tdmr_tick_r),
        .tdm_bclk_i    (tdm_bclk_i),
        .tdm_fsync_i   (tdm_fsync_i),
        .tdm_dout_o    (tdm_dout_o),
        .frames_o      (tdmr_frames_w),
        .underruns_o   (tdmr_underruns_w),
        .overruns_o    (tdmr_overruns_w)
      );
      assign tdmr_commit_en_w = 1'b1;
      assign tdmr_skips_w     = 16'd0;   //! drop-NEWEST: no skip counter
      assign tdmr_epochs_w    = 16'd0;   //! no epoch protocol on this arm
      assign tdmr_frame_p_w   = 1'b0;    //! the bus, not this module, frames
      assign tdmr_adopt_p_w   = 1'b0;
    end
  end endgenerate

  // ---- MAAP ----
  //! It claims the destination addresses of the streams (IEEE 1722-2016 Annex B). With MAAP_P = 0 they come from
  //! AAF_DMAC in the CSR, and MAAP_STAT0/1 (0x6D0, 0x6D4) read 0. The split build has no engine either: the firmware
  //! claims the addresses and writes them to AAF_DMAC (sw/firmware/ctrl/maap/README.md).
  generate if ((MAAP_P != 0) && (CTRL_SPLIT_P == 0)) begin : g_maap
  KL_maap #(.CLK_FREQ_HZ_P(MAAP_CLK_HZ_P)) maap_engine (
    .clk_i (axis_clk), .rst_n (axis_resetn),
    .enable_i (cfg_maap_enable),
    .port_operational_i (eff_link_w),
    .realtime_ns_i     (ptp_now_w[31:0]),
    .count_i  (cfg_maap_count),
    .station_mac_i ({cfg_mac_addr[7:0],   cfg_mac_addr[15:8],
                     cfg_mac_addr[23:16], cfg_mac_addr[31:24],
                     cfg_mac_addr[39:32], cfg_mac_addr[47:40]}),
    .seed_offset_i (cfg_maap_seed_offset),
    .seed_valid_i  (cfg_maap_seed_valid),
    .rx_tdata_i  (rx_axis_fabric.tdata),
    .rx_tkeep_i  (rx_axis_fabric.tkeep),
    .rx_tvalid_i (rx_axis_fabric.tvalid),
    .rx_tready_i (rx_axis_fabric.tready),
    .rx_tlast_i  (rx_axis_fabric.tlast),
    .m_axis_tdata (maap_tx_tdata), .m_axis_tkeep (maap_tx_tkeep),
    .m_axis_tvalid(maap_txs_tvalid_w), .m_axis_tlast (maap_tx_tlast),
    .m_axis_tready(maap_txs_tready_w),
    .addr_o (maap_addr), .addr_valid_o (maap_addr_valid),
    .state_o (maap_state), .offset_o (maap_offset),
    .conflicts_o (maap_conflicts), .defends_o (maap_defends)
  );
  end else begin : g_no_maap
    assign maap_tx_tdata   = {TDATA_WIDTH{1'b0}};
    assign maap_tx_tkeep   = {(TDATA_WIDTH/8){1'b0}};
    assign maap_txs_tvalid_w = 1'b0;
    assign maap_tx_tlast   = 1'b0;
    assign maap_addr       = 48'd0;
    assign maap_addr_valid = 1'b0;
    assign maap_state      = 2'd0;
    assign maap_offset     = 16'd0;
    assign maap_conflicts  = 8'd0;
    assign maap_defends    = 8'd0;
  end endgenerate

  // ==========================================================================
  //  SRP — served by the protocol processor, not by an lwSRP engine here
  // ==========================================================================
  //! hdl/ieee8021q/srp/ is DELETED in full - the applicant, the registrar, the
  //! TA registrar, the walker, the ingress/rx path, the context table, the
  //! MRPDU serializer, the timers and KL_lwsrp_bw_gate. The processor's SRP
  //! engine declares Talker Advertise and Listener Ready, registers the
  //! bridge's answers, adopts the Domain and publishes the result through the
  //! class-D face.
  //!
  //! NO SHAPER READS THE SLOPE OR THE VERDICT HERE. The 802.1Qav chain is
  //! not in this wrapper (NO GENERAL-DATA TX CHAIN at the top of the file,
  //! HONEST BOUND at the CRF merge): no AAF or CRF frame is credit-shaped.
  //! The grant OR and slope sum reach one diagnostic word each:
  //! lwsrp_slope_en -> LWSRP_STATUS[9] and lwsrp_idle_slope -> LWSRP_SLOPE
  //! 0x698. Licences also read the raw grant PER SOURCE, never that OR or
  //! sum. No shaper consumes either diagnostic.
  //!
  //! KL_lwsrp_bw_gate sequenced slope and gate with a settling HOLD between
  //! them: on activation the stream's idleSlope joined the running Sigma,
  //! then HOLD_CYCLES_C elapsed, then the gate opened; on teardown the gate
  //! closed, then HOLD_CYCLES_C, then the slope left the Sigma. Its
  //! invariant, "no stream ever transmits against a slope the shaper has
  //! not budgeted", needs a shaper, and the only one is the retained,
  //! uninstantiated chain. It has no object on this wire, and this wrapper
  //! claims no slope/gate ordering.
  //!
  //! The processor has no hold. KL_srp_admission walks its sources and
  //! latches grant_r, gslope_r and sum_r TOGETHER at the end of a PUBLISHED
  //! round, one that saw every requesting source's current slope (processor
  //! issue 112); the published sr_admitted_o is grant_r AND the live
  //! request, and an accepted (re)declaration retires its source's grant
  //! until its new slope is evaluated.
  //!
  //! THE LICENCE (#530, #551): ACTIVE AND the real per-source grant.
  //! ACTIVE supplies the processor's complete Milan v1.2 5.3.7.3 verdict:
  //! Talker Advertise, not failed, Listener Ready or Ready Failed, admitted.
  //! Its admission term includes opt_r for three PUBLISHED admission rounds.
  //! sr_admitted_o excludes opt_r. Processor #112 clears the declaring
  //! source's grant until its current TSpec has been evaluated. Rounds that
  //! meet a pending declaration publish nothing; other grants and the slope
  //! sum hold. Requiring the real grant prevents optimistic admission alone
  //! from licensing any CRF or AAF consumer, including changed TSpecs.
  //!
  //! OPENING EDGE - a declaration clears its Listener registrar. Normally
  //! Listener Ready arrives after the real grant and adds no start delay.
  //! A registering Listener event decoded inside the optimistic window can
  //! raise ACTIVE earlier. The licence also requires the real grant.
  //! The two-source fixture measures added delay for both TSpec histories;
  //! see tb/verilator/milan_dp/README.md for the measured cycle counts.
  //!
  //! REFUSED - no real grant; ACTIVE may pulse but the licence stays closed.
  //! No STREAM_START/STREAM_STOP pair, Table 5.4 counter reset or PDU follows.
  //! ACTIVE falls when optimism expires; Talker Failed follows.
  //! LWSRP_STATUS[6] remains raw |ACTIVE; source 0's gate bit [8] and
  //! CRFT_CTRL[6]/[7] require the real grant as well.
  //!
  //! CLOSING EDGE - either ACTIVE or the real grant falling closes the gate.
  //! The raw grant does not follow Listener withdrawal; ACTIVE does. The
  //! grant drops with withdrawal or re-declaration until that is evaluated.
  //! LWSRP_SLOPE is latched by PUBLISHED rounds and can retain a withdrawn
  //! declaration's slope until the next publication. No shaper consumes it.
  //! A future shaping lane must prove its own slope/gate ordering.
  assign lwsrp_stream_gate = pp_cd_srp_active_w[SRP_TALKERS_C-1:0] &
                             pp_cd_srp_sr_admitted_w[SRP_TALKERS_C-1:0];
  //! for the registers alone (LWSRP_STATUS [9], LWSRP_SLOPE 0x698): what is admitted, whether it may send or not
  assign lwsrp_slope_en    = |pp_cd_srp_sr_admitted_w;
  assign lwsrp_idle_slope  = pp_cd_srp_sum_slope_bps_w;
  //! the domain's priority and VLAN, which the declarations and the tags use (Milan v1.2 4.2.7.2.1)
  assign lwsrp_adopt_valid = pp_cd_srp_domain_adopted_w;
  assign lwsrp_op_prio     = {5'd0, pp_cd_srp_class_a_prio_w};
  assign lwsrp_op_vid      = pp_cd_srp_class_a_vid_w;
  assign lwsrp_domain_ok   = pp_cd_srp_domain_adopted_w;
  assign lwsrp_over_limit  = pp_cd_srp_over_limit_w;
  assign lwsrp_res_active  = |pp_cd_srp_active_w;
  //! why source 0's declaration failed (802.1Q 35.2.2.8.6)
  assign lwsrp_tfail_code   = pp_cd_srp_src_fail_code_w[7:0];
  assign lwsrp_tfail_valid  = |pp_cd_srp_src_fail_code_w[7:0];
  //! Sink 0. The state is a code: 0 none, 1 advertise, 2 failed. So this is a compare and not a bit (#472).
  localparam logic [1:0] SRP_TK_REG_ADVERTISE_C = 2'd1;
  assign lwsrp_ta_registered = (pp_cd_srp_tk_reg_state_w[1:0] ==
                                SRP_TK_REG_ADVERTISE_C);
  assign lwsrp_ta_failed     = |pp_cd_srp_snk_fail_code_w[7:0];
  assign lwsrp_ta_fail_code  = pp_cd_srp_snk_fail_code_w[7:0];
  //! LWSRP_STATUS[3:0] DESCRIBES ONE SUBJECT, as it did before the lwSRP
  //! engine was deleted (eff99a9c): the Listener attribute REGISTERED on
  //! talker SOURCE 0. Its four-packed value is what the processor publishes
  //! on lstn_reg_state (802.1Q 35.2.2.7.4 FourPackedEvents, encoded by
  //! srp_pkg::srp_decl_e, which this file compares against by name rather
  //! than by bit index). [1:0] is that value; [2] "registered" is any value
  //! but Ignore, AskingFailed INCLUDED - that inclusion is the whole point
  //! of the field: eff99a9c^:hdl/ieee8021q/srp/KL_lwsrp_top.sv:429 needed
  //! listener_reg_o set for an AskingFailed Listener, and the talker term at
  //! eff99a9c^:hdl/milan/milan_datapath.sv:3608-3614 took the registration
  //! DELIBERATELY and not listener_ready, because an AskingFailed Listener
  //! must still see our TalkerAdvertise or it can never become Ready. [3]
  //! "ready" is the Ready/ReadyFailed pair of the same value. lstn_decl_state
  //! - THIS station's own Listener declaration for sink 0 - is a different
  //! subject and is not this word's. Nothing in this module reads it at this
  //! head: the net stays plumbed from KL_pp_shadow for a future reader of the
  //! sink's own declaration, and synthesis prunes it meanwhile. What the sink
  //! side does publish is the REGISTERED Talker attribute, tk_reg_state, read
  //! by the GET_STREAM_INFO path and by lwsrp_ta_registered, both above.
  wire [1:0]  lwsrp_lstn_reg0_w = pp_cd_srp_lstn_reg_state_w[1:0];
  assign lwsrp_listener_decl  = lwsrp_lstn_reg0_w;
  assign lwsrp_listener_reg   = (lwsrp_lstn_reg0_w != srp_pkg::SRP_DECL_IGNORE);
  assign lwsrp_listener_ready =
      (lwsrp_lstn_reg0_w == srp_pkg::SRP_DECL_READY) ||
      (lwsrp_lstn_reg0_w == srp_pkg::SRP_DECL_READY_FAILED);
  assign lwsrp_talker_declared= |pp_cd_srp_tk_decl_state_w;
  //! the former engine's counters
  assign lwsrp_tx_count = 16'd0;
  assign lwsrp_rx_pdus  = 16'd0;
  assign lwsrp_rx_drops = 8'd0;
  //! the former table behind the window at 0x800
  assign lwsrp_ctx_oor_w   = 1'b0;
  assign srp_ctx_gnt_w     = 1'b0;
  assign srp_ctx_rd_sid_w  = 64'd0;
  assign srp_ctx_rd_stat_w = 16'd0;

  //! A_TXARB_DIAG 0x784 lock supervision, one lane per TX-trunk arbiter.
  //!
  //! THE LANE MAP RENUMBERED when the legacy 1722.1/SRP plane was deleted.
  //! It used to be eight muxes - 0 aecp_acmp, 1 ctl_tx, 2 srp_ctl, 3 lstn_ctl,
  //! 4 maap_ctl, 5 aaf_final, 6 crf_dp, 7 adp_tx - because five independent
  //! control sources (AECP responses, ACMP talker answers, ADP advertisements,
  //! lwSRP MRPDUs, ACMP listener probes) each needed a merge step. The
  //! protocol processor emits ONE byte stream for every protocol it owns and
  //! arbitrates internally, so four of those merges have no second source left
  //! and are gone with the planes that fed them.
  //!
  //! Lane order (LSB first): 0 ctl_tx (processor + MAAP -> the control lane),
  //! 1 none (aaf_final, retired, unrenumbered), 2 crf_dp, 3 adp_tx (= the
  //! MAC boundary mux), 4 gptp_ctl (gPTP + the control lane, in builds with
  //! the fabric gPTP plane). Lane 1, lane 4 without the plane, lane 5's lock
  //! bit, the stall bits of lanes 5 and 6 and bit 7 read a STRUCTURAL ZERO -
  //! there is no arbiter there to supervise, as opposed to arbiters that
  //! happen never to have locked. Lane 5's abort is the control lane's frame FIFO's; lane
  //! 6's abort and lock are the MAC's lower-frame gate's closure timeout and
  //! its closure past it now (below).
  //! Anything decoding 0x784 by the old lane numbers reads the WRONG mux.
  //!
  //! Watchdog windows stay STAGGERED shortest-upstream where two merges share
  //! an open frame (the data merge 2^16 and the gPTP merge 2^18 below the MAC
  //! boundary 2^19): an abandoned source starves every downstream mux on the
  //! SAME cycle (the IFG gasket passes tvalid combinationally), so equal
  //! windows would expire together and each level would inject its own close
  //! beat - runts on the wire per event. With the stagger only the true origin
  //! fires; its injected tlast propagates down as an accepted beat and clears
  //! every downstream counter normally. The control merge (2^18) shares no
  //! open frame: the frame FIFO passes a frame only once its last beat is in,
  //! so while ctl_tx's frame is open gptp_ctl sees none of it, and a frame
  //! ctl_tx closes reaches gptp_ctl whole, its beats and the injected closing
  //! beat, one beat a cycle. Their windows may be equal.
  //!
  //! Each window is a NO-PROGRESS detector, not a latency bound: the counter
  //! restarts on every beat the mux hands on, so it sees only a stretch with
  //! no accepted beat. The longest stretch a legal load makes under strict
  //! priority (#1106), with the MAC holding its whole buffer E when it starts
  //! (the lower classes' bounds beside the talker terms), and the window's
  //! margin over it:
  //!              window     1 Gb/s  100 Mb/s  margin 1 Gb/s / 100 Mb/s
  //!    adp_tx   10,486 us    93 us    932 us  10,392 / 9,553 us
  //!                         the MAC refuses only while full; nothing
  //!                         enters, E drains
  //!    crf_dp    1,311 us   114 us  1,071 us   1,196 /   239 us
  //!                         E, a maximum frame's line time, one CRF
  //!                         frame, H
  //!    gptp_ctl  5,243 us   111 us  2,097 us   5,132 / 3,146 us
  //!                         a refused first beat: at most the gPTP
  //!                         bound, since every frame it lets past is a
  //!                         beat handed on
  //!    ctl_tx    5,243 us   132 us  2,355 us   5,110 / 2,888 us
  //!                         the frame FIFO full: the control bound of
  //!                         the frame at its head and the gasket's 512
  //!                         cycles
  //! The last two count the class A work pending when the stretch starts. A
  //! locked frame's stretch at the merges behind the FIFO is the MAC's
  //! refusal, at most E (93 / 932 us), since every source there sends a frame
  //! one beat a cycle; at ctl_tx it is the FIFO's refusal above, and a
  //! packer's 8 idle cycles a beat. Every window is over its stretch at both
  //! rates, so legal traffic sets no stall or abort bit at any supported rate
  //! (tb/verilator/adp_tx sim_trunk.cpp grades each from the built windows).
  //! The lower-frame gate (#1118) shortens the stretches and changes no
  //! window. A refused beat keeps tvalid high, so a window closes a frame
  //! only for a source silent mid-frame.
  wire [7:0] txarb_locked_w, txarb_abort_w, txarb_stall_w;
  //! what has no merge behind it
  logic mac_gate_open_w, mac_gate_to_w, mac_gate_stuck_w;  //! KL_mac_tx_gate, at the MAC port
  assign txarb_locked_w[7]   = 1'b0;
  assign txarb_locked_w[6]   = mac_gate_stuck_w;
  assign txarb_locked_w[5]   = 1'b0;
  logic mac_lo_last_w;  //! adp_tx_mux closed a lower frame at the MAC port
  assign txarb_abort_w [7]   = 1'b0;
  assign txarb_abort_w [6]   = mac_gate_to_w;
  assign txarb_stall_w [7:5] = 3'd0;
  assign txarb_locked_w[1]   = 1'b0;
  assign txarb_abort_w [1]   = 1'b0;
  assign txarb_stall_w [1]   = 1'b0;

  //! No frame starts before software has written both halves of the station MAC (#839). gPTP does not wait: the builder
  //! gives it the address (gen_gptp_ucode.py --mac).
  assign pp_tx_tvalid_w    = pp_txs_tvalid_w   & tx_sa_ok_w;
  assign pp_txs_tready_w   = pp_tx_tready_w    & tx_sa_ok_w;
  assign maap_tx_tvalid    = maap_txs_tvalid_w & tx_sa_ok_w;
  assign maap_txs_tready_w = maap_tx_tready    & tx_sa_ok_w;
  assign aaf_tx_tvalid     = aaf_txs_tvalid_w  & tx_sa_ok_w;
  assign aaf_txs_tready_w  = aaf_tx_tready     & tx_sa_ok_w;
  assign crft_tx_tvalid    = crft_txs_tvalid_w & tx_sa_ok_w;
  assign crft_txs_tready_w = crft_tx_tready    & tx_sa_ok_w;

  //! ctl_tx: the processor goes before MAAP (#1106). Its frames may be MRP, which ranks above MAAP, and the first beat
  //! does not tell. A processor that never pauses holds MAAP off for as long as that lasts (#1116).
  wire [TDATA_WIDTH-1:0]   ctlh_tx_tdata;
  wire [TDATA_WIDTH/8-1:0] ctlh_tx_tkeep;
  wire                     ctlh_tx_tvalid, ctlh_tx_tlast, ctlh_tx_tready;
  //! While the link guard resets the MAC, the gate holds these lanes (#1137), so their merges report no stall. A frame
  //! that its source abandons is closed all the same.
  wire ctl_merge_recovery_w = (MAC_GATE_P || GPTP_MII_SWITCH_P) && linkg_reinit_w;
  adp_tx_arbiter #(.DATA_WIDTH(TDATA_WIDTH), .HI_SRC_P(1'b0), .DRAIN_ABORT_P(GPTP_MII_SWITCH_P), .TO_LOG2_P(18)) ctl_tx_mux (
    .recovery_i(ctl_merge_recovery_w),
    .lo_open_i (1'b1), .lo_last_o (),  // only adp_tx_mux, at the MAC, is gated (#1137)
    .clk_i (axis_clk), .rst_n (axis_resetn),
    .s_data_tdata (pp_tx_tdata_w),  .s_data_tkeep (pp_tx_tkeep_w),
    .s_data_tvalid(pp_tx_tvalid_w), .s_data_tlast (pp_tx_tlast_w),
    .s_data_tready(pp_tx_tready_w),
    .s_adp_tdata (maap_tx_tdata),  .s_adp_tkeep (maap_tx_tkeep),
    .s_adp_tvalid(maap_tx_tvalid), .s_adp_tlast (maap_tx_tlast),
    .s_adp_tready(maap_tx_tready),
    .m_tdata (ctlh_tx_tdata), .m_tkeep (ctlh_tx_tkeep),
    .m_tvalid(ctlh_tx_tvalid), .m_tlast (ctlh_tx_tlast), .m_tready(ctlh_tx_tready),
    .diag_locked_o(txarb_locked_w[0]),
    .abort_evt_o (txarb_abort_w[0]), .stall_evt_o (txarb_stall_w[0])
  );

  //! crf_dp: both are class A. They do not pass the control lane, where a timestamp would wait behind other frames. CRF
  //! goes first: it sends one frame of 60 octets every 2 ms, so an AAF frame waits for one of them at most (#1106).
  wire [TDATA_WIDTH-1:0]   dpcrf_tdata;
  wire [TDATA_WIDTH/8-1:0] dpcrf_tkeep;
  wire                     dpcrf_tvalid, dpcrf_tlast, dpcrf_tready;
  adp_tx_arbiter #(.DATA_WIDTH(TDATA_WIDTH), .HI_SRC_P(1'b1), .DRAIN_ABORT_P(GPTP_MII_SWITCH_P), .TO_LOG2_P(16)) crf_dp_mux (
    .recovery_i(GPTP_MII_SWITCH_P && linkg_reinit_w),
    .lo_open_i (1'b1), .lo_last_o (),  // only adp_tx_mux, at the MAC, is gated (#1137)
    .clk_i (axis_clk), .rst_n (axis_resetn),
    .s_data_tdata (aaf_tx_tdata),  .s_data_tkeep (aaf_tx_tkeep),
    .s_data_tvalid(aaf_tx_tvalid), .s_data_tlast (aaf_tx_tlast),
    .s_data_tready(aaf_tx_tready),
    .s_adp_tdata (crft_tx_tdata),  .s_adp_tkeep (crft_tx_tkeep),
    .s_adp_tvalid(crft_tx_tvalid), .s_adp_tlast (crft_tx_tlast),
    .s_adp_tready(crft_tx_tready),
    .m_tdata (dpcrf_tdata), .m_tkeep (dpcrf_tkeep),
    .m_tvalid(dpcrf_tvalid), .m_tlast (dpcrf_tlast), .m_tready(dpcrf_tready),
    .diag_locked_o(txarb_locked_w[2]),
    .abort_evt_o (txarb_abort_w[2]), .stall_evt_o (txarb_stall_w[2])
  );

  //! The control lane's frame FIFO (#1115). A frame arrives one octet a cycle and would hold the merges for all that
  //! time. Here it is stored whole and then leaves one beat a cycle. 256 beats take the longest control frame;
  //! KL_ctl_tx_fifo checks that. While there is no room, ctl_tx_mux waits.
  localparam int unsigned CTL_TXF_BEATS_C  = 256;
  localparam int unsigned CTL_TXF_LANES_C  = TDATA_WIDTH / 8;

  wire [TDATA_WIDTH-1:0]           ctlf_tdata;
  wire [TDATA_WIDTH/8-1:0]         ctlf_tkeep;
  wire                             ctlf_tvalid, ctlf_tlast, ctlf_tready;
  wire [$clog2(CTL_TXF_BEATS_C):0] ctl_txf_depth_w;
  KL_ctl_tx_fifo #(.DATA_WIDTH(TDATA_WIDTH), .BEATS_P(CTL_TXF_BEATS_C)) ctl_tx_fifo (
    .clk_i     (axis_clk),
    .rst_n     (axis_resetn),
    .s_tdata   (ctlh_tx_tdata),
    .s_tkeep   (ctlh_tx_tkeep),
    .s_tvalid  (ctlh_tx_tvalid),
    .s_tlast   (ctlh_tx_tlast),
    .s_tready  (ctlh_tx_tready),
    .m_tdata   (ctlf_tdata),
    .m_tkeep   (ctlf_tkeep),
    .m_tvalid  (ctlf_tvalid),
    .m_tlast   (ctlf_tlast),
    .m_tready  (ctlf_tready),
    .depth_o   (ctl_txf_depth_w),
    .overflow_o(txarb_abort_w[5])
  );
  //! a control frame is still on its way to the MAC; the reboot waits for it
  wire ctl_txf_busy_w = (ctl_txf_depth_w != '0) | ctlf_tvalid;
  //! the gap after each frame, in octets at the MAC's slowest rate, rounded up
  localparam longint unsigned CTL_IFG_GAP_BITS_C =
      longint'(CTL_IFG_GAP_CYCLES_P) * longint'(REBOOT_MAC_MIN_MBPS_P) * 64'd1_000_000;
  localparam int unsigned CTL_IFG_GAP_OCTETS_C = int'(
      (CTL_IFG_GAP_BITS_C + 64'd8 * longint'(MILAN_CLK_FREQ_HZ) - 64'd1)
      / (64'd8 * longint'(MILAN_CLK_FREQ_HZ)));
  //! the most that the FIFO can still owe when a reboot starts: one frame a beat, each with its gap
  localparam int unsigned REBOOT_PATH_OCTETS_C =
      CTL_TXF_BEATS_C * (CTL_TXF_LANES_C + CTL_IFG_GAP_OCTETS_C);

  //! A gap after each control frame, because the MAC can lose a frame that follows another at once.
  logic [TDATA_WIDTH-1:0]  ctlg2_tdata;       //! ctl_sa_stamp below (#839)
  wire  [TDATA_WIDTH-1:0]  ctlg_src_tdata_w;  //! the gasket's own output
  wire [TDATA_WIDTH/8-1:0] ctlg2_tkeep;
  wire                     ctlg2_tvalid, ctlg2_tlast, ctlg2_tready;
  tx_ifg_gasket #(.DATA_WIDTH(TDATA_WIDTH), .GAP_CYCLES(CTL_IFG_GAP_CYCLES_P)) ctl_ifg (
    .clk_i (axis_clk), .rst_n (axis_resetn),
    .s_tdata (ctlf_tdata),  .s_tkeep (ctlf_tkeep),
    .s_tvalid(ctlf_tvalid), .s_tlast (ctlf_tlast), .s_tready(ctlf_tready),
    .m_tdata (ctlg_src_tdata_w),  .m_tkeep (ctlg2_tkeep),
    .m_tvalid(ctlg2_tvalid), .m_tlast (ctlg2_tlast), .m_tready(ctlg2_tready)
  );

  //! Octets 6 to 11 of each control frame, the source address, are written here from the CSR (#839). The processor
  //! builds a frame before it may leave, so it may have been built before the address was set. KL_aaf_packetizer and
  //! KL_crf_tx put in the address while they send.
  localparam int unsigned TX_SA_BPB_C   = TDATA_WIDTH / 8;   //! octets per beat
  //! beats that can hold a source-address octet (the field ends at octet 12)
  localparam int unsigned TX_SA_BEATS_C = (12 + TX_SA_BPB_C - 1) / TX_SA_BPB_C;
  localparam int unsigned TX_SA_IW_C    = $clog2(TX_SA_BEATS_C + 1);

  //! the number of the beat in its frame; it stops at TX_SA_BEATS_C
  logic [TX_SA_IW_C-1:0] ctl_sa_idx_r;
  always_ff @(posedge axis_clk) begin : ctl_sa_position
    if (!axis_resetn)                                      ctl_sa_idx_r <= '0;
    else if (ctlg2_tvalid && ctlg2_tready) begin
      if (ctlg2_tlast)                                     ctl_sa_idx_r <= '0;
      else if (ctl_sa_idx_r != TX_SA_IW_C'(TX_SA_BEATS_C)) ctl_sa_idx_r <= ctl_sa_idx_r + 1'b1;
    end
  end : ctl_sa_position

  //! octet 6 + k is cfg_mac_addr[8k +: 8]
  always_comb begin : ctl_sa_stamp
    ctlg2_tdata = ctlg_src_tdata_w;
    for (int b = 0; b < int'(TX_SA_BEATS_C); b++)
      for (int ln = 0; ln < int'(TX_SA_BPB_C); ln++)
        if (ctl_sa_idx_r == TX_SA_IW_C'(b) && (b * int'(TX_SA_BPB_C) + ln) >= 6
            && (b * int'(TX_SA_BPB_C) + ln) < 12)
          ctlg2_tdata[8*ln +: 8] = cfg_mac_addr[8*(b * int'(TX_SA_BPB_C) + ln - 6) +: 8];
  end : ctl_sa_stamp

  // ---- gPTP ----
  //! Its frames join behind the control lane's gap, so they do not wait for it. The block owns the grandmaster, the
  //! parent, the link delay, tu and asCapable. Without it (GPTP_PLANE_EN_P = 0) these read 0, and tu reads 1.
  wire [TDATA_WIDTH-1:0]   ctlg3_tdata;
  wire [TDATA_WIDTH/8-1:0] ctlg3_tkeep;
  wire                     ctlg3_tvalid, ctlg3_tlast, ctlg3_tready;
  wire [15:0] gptp_tap_drop_w, gptp_rx_drop_w, gptp_ev_drop_w;
  //! sent frames whose time never came back (#360), in GPTP_DROPE [31:16]
  wire [15:0] gptp_txts_lost_w;

  generate if (GPTP_PLANE_EN_P) begin : g_gptp_plane
    wire [TDATA_WIDTH-1:0]   gtx_tdata_w;
    wire [TDATA_WIDTH/8-1:0] gtx_tkeep_w;
    wire                     gtx_tvalid_w, gtx_tlast_w, gtx_tready_w;
    //! signed, as both ends read it; ptp_csr_sync declares it unsigned (docs/development/CODE_QUALITY.md, Rule 4)
    wire signed [31:0] phc_adj_eff_ns_ts_w = signed'(phc_adj_ts_w);

    KL_gptp_shadow #(
        .TDATA_WIDTH_P (TDATA_WIDTH),
        .CLK_HZ_P      (MILAN_CLK_FREQ_HZ),
        .UCODE_HEX_P   (GPTP_UCODE_HEX_P),
        .PHC_TICK_NS_P (GPTP_PHC_TICK_NS_P),
        .ETH_TICK_NS_P (GPTP_ETH_TICK_NS_P),
        .ETH_CYC_PER_OCTET_P(GPTP_ETH_CYC_PER_OCTET_P),
        .INGRESS_LAT_NS_P(GPTP_INGRESS_LAT_NS_P),
        .EGRESS_LAT_NS_P (GPTP_EGRESS_LAT_NS_P),
        .MII_SWITCH_P    (GPTP_MII_SWITCH_P),
        .INGRESS_LAT_MII_NS_P(GPTP_INGRESS_LAT_MII_NS_P),
        .EGRESS_LAT_MII_NS_P (GPTP_EGRESS_LAT_MII_NS_P)
    ) u_gptp_shadow (
        .clk_i           (axis_clk),
        .rst_n           (axis_resetn),
        .mii_i           (gptp_mii_w),
        .rx_tdata_i      (rx_axis_fabric.tdata),
        .rx_tkeep_i      (rx_axis_fabric.tkeep),
        .rx_tvalid_i     (rx_axis_fabric.tvalid),
        .rx_tready_i     (rx_axis_fabric.tready),
        .rx_tlast_i      (rx_axis_fabric.tlast),
        .phc_ns_i        (ptp_now_w),
        //! what drives the PHC now, in its own clock domain, and not what software or this block has asked for
        .phc_en_eff_i    (phc_enable_ts_w),
        .phc_incr_eff_ns_i(phc_incr_ts_w),
        .phc_adj_eff_ns_i(phc_adj_eff_ns_ts_w),
        .phc_load_eff_i  (phc_load_ts_w),
        .phc_adjust_eff_i(phc_adjust_ts_w),
        .phc_adj_o       (gptp_adj_w),
        .phc_step_we_o   (gptp_step_we_w),
        .phc_step_o      (gptp_step_w),
        .phc_slew_active_o (gptp_slew_active_w),
        .tx_tdata_o      (gtx_tdata_w),
        .tx_tkeep_o      (gtx_tkeep_w),
        .tx_tvalid_o     (gtx_tvalid_w),
        .tx_tlast_o      (gtx_tlast_w),
        .tx_tready_i     (gtx_tready_w),
        .rec_valid_i     (i_gptp_txrec_valid),
        .rec_kind_i      (i_gptp_txrec_kind),
        .rec_oidx_i      (i_gptp_txrec_oidx),
        .rec_gen_i       (i_gptp_txrec_gen),
        .rec_type_i      (i_gptp_txrec_type),
        .rec_seq_i       (i_gptp_txrec_seq),
        .rec_delta_i     (i_gptp_txrec_delta),
        .rec_abort_i     (i_gptp_txrec_abort),
        .seal_req_o      (o_gptp_txseal_req),
        .seal_gen_o      (o_gptp_txseal_gen),
        .seal_ack_i      (i_gptp_txseal_ack),
        .mac_reinit_i    (linkg_reinit_w),
        .mac_eth_rst_i   (linkg_eth_rst_w),
        .epi_start_i     (linkg_epi_start_w),
        .epi_done_i      (linkg_epi_done_w),
        .epi_busy_i      (linkg_epi_busy_w),
        .epi_dis_i       (cfg_linkg_dis),
        .recov_req_o     (gptp_recov_req_w),
        //! the link as the rest of the device sees it, on this clock already
        .port_enabled_i  (eff_link_w),
        .pub_gm_id_o     (gptp_pub_gm_w),
        .pub_parent_id_o (gptp_pub_parent_w),
        .pub_flags_o     (gptp_pub_flags_w),
        .pub_pdelay_ns_o (gptp_pub_pdelay_w),
        .pub_offset_o    (gptp_pub_offset_w),
        .pub_annq_o      (gptp_pub_annq_w),
        .pub_path_count_o(gptp_pub_path_count_w),
        .pub_path_o      (gptp_pub_path_w),
        .pub_path_gen_o  (gptp_pub_path_gen_w),
        .pub_commit_o    (),
        .pub_disc_o      (gptp_pub_disc_w),
        .dbg_tap_drop_o  (gptp_tap_drop_w),
        .dbg_rx_drop_o   (gptp_rx_drop_w),
        .dbg_ev_drop_o   (gptp_ev_drop_w),
        .dbg_busy_o      (),
        .dbg_rx_ts_o     (),
        .dbg_tspush_v_o  (),
        .dbg_tspush_o    (),
        .dbg_tspop_v_o   (),
        //! in GPTP_DROPE [31:16]
        .dbg_txts_lost_o (gptp_txts_lost_w),
        //! Per-cause egress-timestamp forensics. They are module outputs
        //! with no CSR of their own: the shipping build publishes the
        //! aggregate above and the benches read these through the
        //! hierarchy, which is the idiom tb/verilator/milan_dp already
        //! uses for the plane's internals. Left open here deliberately -
        //! a CSR per cause would take addresses the register map does not
        //! have for a diagnostic only a bench reads.
        .dbg_txts_disc_o (),
        .dbg_txts_barr_o (),
        .dbg_txts_stall_o(),
        .dbg_txts_phcl_o (),
        .dbg_txts_dirt_cyc_o(),
        .dbg_txts_state_o(),
        .dbg_txts_torn_o ()
    );

    //! gptp_ctl: gPTP goes first (#1106). After it has closed a frame it drains nothing, because neither source goes on
    //! with a frame that was cut (#1137).
    adp_tx_arbiter #(.DATA_WIDTH(TDATA_WIDTH), .HI_SRC_P(1'b1), .DRAIN_ABORT_P(1'b0), .TO_LOG2_P(18)) gptp_ctl_mux (
      .recovery_i(ctl_merge_recovery_w),
      .lo_open_i (1'b1), .lo_last_o (),  // only adp_tx_mux, at the MAC, is gated (#1137)
      .clk_i (axis_clk), .rst_n (axis_resetn),
      .s_data_tdata (ctlg2_tdata),  .s_data_tkeep (ctlg2_tkeep),
      .s_data_tvalid(ctlg2_tvalid), .s_data_tlast (ctlg2_tlast),
      .s_data_tready(ctlg2_tready),
      .s_adp_tdata (gtx_tdata_w),  .s_adp_tkeep (gtx_tkeep_w),
      .s_adp_tvalid(gtx_tvalid_w), .s_adp_tlast (gtx_tlast_w),
      .s_adp_tready(gtx_tready_w),
      .m_tdata (ctlg3_tdata), .m_tkeep (ctlg3_tkeep),
      .m_tvalid(ctlg3_tvalid), .m_tlast (ctlg3_tlast),
      .m_tready(ctlg3_tready),
      .diag_locked_o(txarb_locked_w[4]),
      .abort_evt_o (txarb_abort_w[4]), .stall_evt_o (txarb_stall_w[4])
    );

  end else begin : g_gptp_off
    //! without gPTP the control lane passes, only software sets the clock, and what gPTP publishes reads 0
    assign txarb_locked_w[4] = 1'b0;
    assign txarb_abort_w [4] = 1'b0;
    assign txarb_stall_w [4] = 1'b0;
    assign ctlg3_tdata  = ctlg2_tdata;
    assign ctlg3_tkeep  = ctlg2_tkeep;
    assign ctlg3_tvalid = ctlg2_tvalid;
    assign ctlg3_tlast  = ctlg2_tlast;
    assign ctlg2_tready = ctlg3_tready;
    assign gptp_adj_w = '0;
    assign gptp_step_we_w = 1'b0;
    assign gptp_slew_active_w = 1'b0;
    assign gptp_step_w = '0;
    assign gptp_pub_gm_w = '0;
    assign gptp_pub_parent_w = '0;
    assign gptp_pub_annq_w = '0;
    assign gptp_pub_flags_w = '0;
    assign gptp_pub_pdelay_w = '0;
    assign gptp_pub_offset_w = '0;
    assign gptp_pub_path_w = '0;
    assign gptp_pub_path_count_w = '0;
    assign gptp_pub_path_gen_w = '0;
    assign gptp_pub_disc_w = 1'b0;
    assign gptp_tap_drop_w = '0;
    assign gptp_rx_drop_w = '0;
    assign gptp_ev_drop_w = '0;
    assign gptp_txts_lost_w = '0;
    assign o_gptp_txseal_req = 1'b0;
    assign o_gptp_txseal_gen = '0;
    assign gptp_recov_req_w  = 1'b0;
  end endgenerate

  //! adp_tx, at the MAC: class A goes first (#1106). A lower frame starts only while the MAC holds none
  //! (mac_gate_open_w, #1118); class A never waits for the gate.
  adp_tx_arbiter #(.DATA_WIDTH(TDATA_WIDTH), .HI_SRC_P(1'b0), .DRAIN_ABORT_P(GPTP_MII_SWITCH_P), .TO_LOG2_P(19)) adp_tx_mux (
    .recovery_i(GPTP_MII_SWITCH_P && linkg_reinit_w),
    .lo_open_i (mac_gate_open_w),
    .lo_last_o (mac_lo_last_w),
    .clk_i (axis_clk),
    .rst_n (axis_resetn),
    .s_data_tdata (dpcrf_tdata),
    .s_data_tkeep (dpcrf_tkeep),
    .s_data_tvalid(dpcrf_tvalid),
    .s_data_tlast (dpcrf_tlast),
    .s_data_tready(dpcrf_tready),
    .s_adp_tdata (ctlg3_tdata),
    .s_adp_tkeep (ctlg3_tkeep),
    .s_adp_tvalid(ctlg3_tvalid),
    .s_adp_tlast (ctlg3_tlast),
    .s_adp_tready(ctlg3_tready),
    .m_tdata (tx_axis_to_mac.tdata),
    .m_tkeep (tx_axis_to_mac.tkeep),
    .m_tvalid(tx_axis_to_mac.tvalid),
    .m_tlast (tx_axis_to_mac.tlast),
    .m_tready(tx_axis_to_mac.tready),
    .diag_locked_o(txarb_locked_w[3]),
    .abort_evt_o (txarb_abort_w[3]),
    .stall_evt_o (txarb_stall_w[3])
  );

  //! what happened since the reset; nothing else clears it
  logic [7:0] txarb_abort_sticky_r, txarb_stall_sticky_r;
  always_ff @(posedge axis_clk) begin : txarb_sticky
    if (!axis_resetn) begin
      txarb_abort_sticky_r <= 8'h0;
      txarb_stall_sticky_r <= 8'h0;
    end else begin
      txarb_abort_sticky_r <= txarb_abort_sticky_r | txarb_abort_w;
      txarb_stall_sticky_r <= txarb_stall_sticky_r | txarb_stall_w;
    end
  end : txarb_sticky
  wire [31:0] txarb_diag_w = {8'hA7, txarb_stall_sticky_r,
                              txarb_abort_sticky_r, txarb_locked_w};

  // ---- event counters ----
  //! Good frames are counted here, at the MAC's interface, because not every MAC reports them; the MAC's own pulses for
  //! these two are not used. A frame that is thrown away on its way into the MAC is no good frame, but the reboot
  //! counts its end.
  wire tx_mac_beat_w = m_axis_mac_tx_tvalid & m_axis_mac_tx_tready;
  wire tx_mac_last_w = tx_mac_beat_w & m_axis_mac_tx_tlast;
  wire tx_mac_good_w = mac_tx_good_frame(tx_mac_last_w, GPTP_MII_SWITCH_P & i_mac_tx_discard);
  //! What the reboot no longer counts as waiting in the MAC: everything, when the link guard resets both sides of it,
  //! or the rest of a frame that is thrown away.
  wire mac_tx_flush_w = (linkg_reinit_w & linkg_eth_rst_w) | (GPTP_MII_SWITCH_P & i_mac_tx_discard);

  // ---- the gate at the MAC (#1118) ----
  //! At most one gPTP or control frame is inside the MAC, so class A waits for one at most. The gate closes when such a
  //! frame goes in and opens when it has left for the PHY (i_ethtxend_tgl). KL_mac_tx_gate.sv explains its count, the
  //! resets and lane 6 of A_TXARB_DIAG.
  //!
  //! The timeout is the longest that a lower frame can take to leave: all that the MAC may hold ahead of it and one
  //! frame of the largest size (2,000 octets, 8 of preamble, 12 of gap), at the MAC's slowest rate, rounded up. The
  //! count reaches higher than the frames that the MAC can hold, of which the smallest takes 84 octets.
  localparam int unsigned MAC_GATE_FRAME_OCTETS_C = 2_000 + 8 + 12;
  localparam int unsigned MAC_GATE_TO_US_C  =
      (REBOOT_MAC_TX_OCTETS_P + MAC_GATE_FRAME_OCTETS_C) * 8 / REBOOT_MAC_MIN_MBPS_P + 1;
  localparam int unsigned MAC_GATE_TO_CYC_C =
      int'((longint'(MILAN_CLK_FREQ_HZ) * MAC_GATE_TO_US_C + 999_999) / 1_000_000);
  localparam int unsigned MAC_GATE_CNT_MAX_C = REBOOT_MAC_TX_OCTETS_P / 84 + 2;
  //! closed during the link guard's reset, and while the rest of a frame is thrown away
  wire mac_gate_recovery_w = linkg_reinit_w | (GPTP_MII_SWITCH_P & i_mac_tx_discard);
  //! and two cycles longer, while the crossing into the MAC is still in reset and loses what it takes
  wire mac_gate_drop_w     = mac_gate_recovery_w | i_mac_tx_xing_rst;
  //! the MAC is empty only while the guard holds both of its sides in reset
  wire mac_gate_forget_w   = linkg_reinit_w & linkg_eth_rst_w;
  if (MAC_GATE_P) begin : g_mac_gate
    KL_mac_tx_gate #(.TO_CYC_P(MAC_GATE_TO_CYC_C), .CNT_MAX_P(MAC_GATE_CNT_MAX_C)) mac_gate (
      .clk_i           (axis_clk),
      .rst_n           (axis_resetn),
      .mac_took_i      (tx_mac_good_w),
      .mac_took_lo_i   (mac_lo_last_w),
      .mac_txend_tgl_i (i_ethtxend_tgl),
      .recovery_i      (mac_gate_recovery_w),
      .drop_i          (mac_gate_drop_w),
      .forget_i        (mac_gate_forget_w),
      .reinit_i        (linkg_reinit_w),
      .open_o          (mac_gate_open_w),
      .to_evt_o        (mac_gate_to_w),
      .stuck_o         (mac_gate_stuck_w)
    );
  end else begin : g_no_mac_gate
    assign mac_gate_open_w  = 1'b1;
    assign mac_gate_to_w    = 1'b0;
    assign mac_gate_stuck_w = 1'b0;
  end
  wire rx_mac_good_w = s_axis_mac_rx_tvalid & s_axis_mac_rx_tready
                     & s_axis_mac_rx_tlast;
  logic [_ETH_EVENT_COUNTER-1:0] mac_events_w;
  always_comb begin : mac_event_merge
    mac_events_w = i_mac_events;
    mac_events_w[TX_FIFO_GOOD_FRAME] = tx_mac_good_w;
    mac_events_w[RX_FIFO_GOOD_FRAME] = rx_mac_good_w;
  end : mac_event_merge

  //! CSR 0x204, which of the counters work: the two for good frames always, the others if the MAC drives them
  wire [_ETH_EVENT_COUNTER-1:0] stats_cap_w = i_mac_events_cap
                                            | (1 << TX_FIFO_GOOD_FRAME)
                                            | (1 << RX_FIFO_GOOD_FRAME);

  ethernet_events ethernet_counters(
    .clk(axis_clk),
    .resetn(axis_resetn),
    .stats_reset(cfg_stats_reset),
    .events(mac_events_w),
    .counts_o(stats_counts),
    .rollover_o(stats_rollover)
  );

  // ---- latency taps ----
  //! KL_aaf_latency_tap_bank notes when samples pass these points. It only watches.
  KL_aaf_latency_tap_bank #(
    .ENABLE_P  (LTAP_P),
    .TIMEOUT_C (MILAN_CLK_FREQ_HZ / 2000)   //! ~0.5 ms per-stage re-arm guard
  ) aaf_latency_tap_bank (
    .clk_i (axis_clk), .rst_n (axis_resetn),
    .en_i  (ltap_en_w), .clr_i (ltap_clr_w),
    .now_i (ptp_now_w[31:0]),

    .cap_pair_p_i    (aafcap_pv_w),
    .aaf_tx_tvalid_i (aaf_tx_tvalid),
    .aaf_tx_tready_i (aaf_tx_tready),
    .aaf_tx_tlast_i  (aaf_tx_tlast),
    .mac_tx_tvalid_i (m_axis_mac_tx_tvalid),
    .mac_tx_tready_i (m_axis_mac_tx_tready),
    .mac_tx_tlast_i  (m_axis_mac_tx_tlast),

    .mac_rx_tvalid_i (s_axis_mac_rx_tvalid),
    .mac_rx_tready_i (s_axis_mac_rx_tready),
    .mac_rx_tlast_i  (s_axis_mac_rx_tlast),
    .avtp_accept_p_i (avtprx_accept_p),
    .dpkt_tvalid_i   (dpkt_pcm_tvalid_w),
    .dpkt_tready_i   (dpkt_pcm_tready_w),
    .dpkt_tlast_i    (dpkt_pcm_tlast_w),
    //! the last point: the render path takes the samples
    .render_tvalid_i (rend_pcm_tvalid_w),
    .render_tready_i (1'b1), //! Latency observer cannot backpressure render.
    .render_tlast_i  (rend_pcm_tlast_w),

    .regs_o   (ltap_regs_w),
    .status_o (ltap_status_w)
  );

  // ---- what the processor needs from here ----
  //! Two pulses. pp_gm_change_p_w: a new grandmaster or gPTP domain, because an ADPDU carries both (IEEE 1722.1-2021
  //! 6.2.6). pp_gm_id_change_p_w: a new grandmaster alone, for the counter GPTP_GM_CHANGED (Milan v1.2 Table 5.1). The
  //! first grandmaster after none is no change.
  wire pp_gm_id_edge_w  = (|pp_gm_id_q_r) & (pp_gm_id_q_r  != cfg_adp_gptp_gm);
  wire pp_gm_dom_edge_w = (|pp_gm_id_q_r) & (pp_gm_dom_q_r != cfg_adp_gptp_domain);
  always_ff @(posedge axis_clk) begin : pp_gm_edge
    if (!axis_resetn) begin
      pp_gm_id_q_r        <= 64'd0;
      pp_gm_dom_q_r       <= 8'd0;
      pp_gm_change_p_w    <= 1'b0;
      pp_gm_id_change_p_w <= 1'b0;
    end else begin
      pp_gm_id_q_r        <= cfg_adp_gptp_gm;
      pp_gm_dom_q_r       <= cfg_adp_gptp_domain;
      pp_gm_change_p_w    <= pp_gm_id_edge_w | pp_gm_dom_edge_w;
      pp_gm_id_change_p_w <= pp_gm_id_edge_w;
    end
  end : pp_gm_edge

  //! each source's stream_id as its frames carry it: the station MAC and the source's number, or the CRF output's own
  generate
    for (genvar gsid = 0; gsid < ACMP_SRC_C; gsid++) begin : g_pp_sid
      if (gsid == CRF_TUID_C) begin : g_sid_crf
        assign pp_src_sid_w[64*gsid +: 64] = eff_crft_sid_w;
      end else begin : g_sid_aaf
        assign pp_src_sid_w[64*gsid +: 64] = {station_mac_be_w, 16'(gsid)};
      end
    end
  endgenerate

  //! each source's MaxFrameSize, from the block that makes its frames (Milan v1.2 4.3.3.2 Table 4.4, #774)
  generate
    for (genvar gmf = 0; gmf < ACMP_SRC_C; gmf++) begin : g_pp_maxf
      if (gmf == CRF_TUID_C) begin : g_maxf_crf
        assign pp_src_maxf_w[16*gmf +: 16] = crft_maxf_w;
      end else begin : g_maxf_aaf
        assign pp_src_maxf_w[16*gmf +: 16] = tctx_maxf_w[gmf];
      end
    end
  endgenerate

  // ---- the protocol processor ----
  //! KL_pp_shadow serves ADP, ACMP, AECP and SRP. It reads the received frames without holding them up and sends
  //! through ctl_tx_mux. Its state comes back as pp_cd_* and pp_aecp_*. Answers that need the datapath's own values
  //! come from the blocks above.

  //! The AECP settings face, republished by KL_pp_shadow (see the instance).
  //! `public_flat_rd` because no consumer reads these yet: without a probe a
  //! review found that `cur_config` and `clk_src_index` are both 16 bits, so
  //! the two could be swapped at the port map and every suite would stay
  //! green. The milan_dp bench now moves the clock-source and IDENTIFY faces
  //! through real AECP commands and reads them back here, asserting the
  //! configuration face does NOT move with them. It cannot move the
  //! configuration face itself: the image declares one configuration, so the
  //! only legal index is also the reset value — the bench prints that as an
  //! explicit gap rather than implying coverage it does not have.
  logic [15:0]              pp_aecp_cur_config_w /* verilator public_flat_rd */;
  logic  [7:0]              pp_aecp_identify_w /* verilator public_flat_rd */;
  logic                     pp_aecp_dyn_dirty_w;

  //! Which counters changed, for the notifications of Table 5.22. Here one bit for each Stream Input, the CRF input
  //! last if the shape has one (#529). KL_ctr_change_arb adds the outputs, the interface and the clock domain, and
  //! hands the changes to the processor one at a time.
  localparam int unsigned PP_CTR_SIN_N_C = N_STREAMS
                                         + ((ACMP_SINKS_C > N_STREAMS) ? 1 : 0);
  wire  [PP_CTR_SIN_N_C-1:0] pp_ctr_sin_dirty_w;
  if (PP_CTR_SIN_N_C > N_STREAMS) begin : g_ctr_crf_dirty
    assign pp_ctr_sin_dirty_w = {crf_dirty_p_w, avtprx_dirty_p_w};
  end else begin : g_ctr_no_crf_dirty
    assign pp_ctr_sin_dirty_w = avtprx_dirty_p_w;
  end
  logic        pp_ctr_evt_valid_w /* verilator public_flat_rd */;
  logic [15:0] pp_ctr_evt_type_w  /* verilator public_flat_rd */;
  logic [15:0] pp_ctr_evt_index_w /* verilator public_flat_rd */;

  KL_ctr_change_arb #(
      .PP_CTR_SIN_N_C       (PP_CTR_SIN_N_C),
      .ACMP_SRC_C           (ACMP_SRC_C),
      .DESC_STREAM_INPUT_C  (DESC_STREAM_INPUT_C),
      .DESC_STREAM_OUTPUT_C (DESC_STREAM_OUTPUT_C),
      .DESC_AVB_INTERFACE_C (DESC_AVB_INTERFACE_C),
      .DESC_CLOCK_DOMAIN_C  (DESC_CLOCK_DOMAIN_C)
    ) u_ctr_arb (
      .axis_clk           (axis_clk),
      .axis_resetn        (axis_resetn),
      .pp_ctr_sin_dirty_w (pp_ctr_sin_dirty_w),
      .tkd_dirty_p_w      (tkd_dirty_p_w),
      .ctr_avb_dirty_w    (ctr_avb_dirty_w),
      .ctr_ckd_dirty_w    (ctr_ckd_dirty_w),
      .pp_ctr_evt_valid_w (pp_ctr_evt_valid_w),
      .pp_ctr_evt_type_w  (pp_ctr_evt_type_w),
      .pp_ctr_evt_index_w (pp_ctr_evt_index_w)
    );

  //! CTRL_SPLIT_P = 0 builds the processor. Otherwise g_sp_ctrl, below, takes the same signals from the ctl ports
  //! (#665).
  generate if (CTRL_SPLIT_P == 0) begin : g_af_pp
  KL_pp_shadow #(
      .TDATA_WIDTH_P  (TDATA_WIDTH),
      .CLK_HZ_P       (MILAN_CLK_FREQ_HZ),
      //! one entry for each stream descriptor of the entity, so the CRF streams have one too
      .N_STREAM_IN_P  (ACMP_SINKS_C),
      .N_STREAM_OUT_P (ACMP_SRC_C),
      .SRP_DOM_DEF_VID_P (ADP_SRP_DOM_DEF_VID_C),
      .TIM_DIV_US_P   (PP_TIM_DIV_US_P),
      .TIM_DIV_MS_P   (PP_TIM_DIV_MS_P),
      .TROM_HEX_P     (PP_TROM_HEX_P),
      .UCODE_HEX_P         (PP_UCODE_HEX_P),
      .DESC_BASE_P         (PP_DESC_BASE_P),
      .DESC_LINE_BYTES_P   (PP_DESC_LINE_BYTES_P),
      .DESC_IDX_ENTRIES_P  (PP_DESC_IDX_ENTRIES_P),
      //! generated with the descriptors
      .DESC_NAME_ENTRIES_P (AEM_NAME_ENTRIES_C),
      .DESC_MEM_TMO_CYC_P  (PP_DESC_MEM_TMO_CYC_P),
      .RESP_BASE_P         (PP_RESP_BASE_P),
      //! the shape of the saved state, from the same generated header
      .N_SPORT_IN_P        (ADP_DMAP_IN_NPORTS_C),
      .N_SPORT_OUT_P       (ADP_DMAP_OUT_NPORTS_C),
      .N_AUDIO_UNIT_P      (AEM_N_AUDIO_UNIT_C),
      .N_CLK_DOM_P         (AEM_N_CLKDOM_C),
      .N_CONTROL_P         (AEM_N_CONTROL_C)
    ) pp_shadow (
      .clk_i             (axis_clk),
      .rst_n             (axis_resetn),
      //! what a controller has set
      .aecp_cur_config_o   (pp_aecp_cur_config_w),
      .aecp_identify_o     (pp_aecp_identify_w),
      .aecp_clk_src_index_o(pp_aecp_clk_src_index_w),
      .aecp_strm_started_o (pp_aecp_strm_started_w),
      .aecp_pt_offset_o    (pp_aecp_pt_offset_w),
      .aecp_pt_offset_v_o  (pp_aecp_pt_offset_v_w),
      .aecp_fmt_in_o       (pp_aecp_fmt_in_w),
      .aecp_fmt_in_v_o     (pp_aecp_fmt_in_v_w),
      .aecp_fmt_out_o      (pp_aecp_fmt_out_w),
      .aecp_fmt_out_v_o    (pp_aecp_fmt_out_v_w),
      .aecp_dyn_dirty_o    (pp_aecp_dyn_dirty_w),
      //! a controller holds the lock, so the maps must not change locally (Milan v1.2 5.4.2.27, 5.4.2.28)
      .aecp_lock_held_o    (aecp_locked),
      .reboot_req_o        (pp_reboot_req_w),
      //! GET_COUNTERS
      .ctr_req_o         (pp_ctr_req_w),
      .ctr_desc_type_o   (pp_ctr_desc_type_w),
      .ctr_desc_index_o  (pp_ctr_desc_index_w),
      .ctr_word_o        (pp_ctr_word_w),
      .ctr_data_i        (pp_ctr_data_w),
      .ctr_wait_i        (pp_ctr_wait_w),
      //! a counter changed (Table 5.22)
      .ctr_change_i      (pp_ctr_evt_valid_w),
      .ctr_change_desc_type_i (pp_ctr_evt_type_w),
      .ctr_change_desc_index_i(pp_ctr_evt_index_w),
      //! GET_AUDIO_MAP, and the changes of the maps
      .amap_req_o        (pp_amap_req_w),
      .amap_desc_type_o  (pp_amap_desc_type_w),
      .amap_desc_index_o (pp_amap_desc_index_w),
      .amap_map_index_o  (pp_amap_map_index_w),
      .amap_sel_o        (pp_amap_sel_w),
      .amap_rec_o        (pp_amap_rec_w),
      .amap_data_i       (pp_amap_data_w),
      .amap_wait_i       (pp_amap_wait_w),
      .amap_edit_req_o   (ppo_amap_edit_req_w),
      .amap_edit_phase_o (ppo_amap_edit_phase_w),
      .amap_edit_remove_o(ppo_amap_edit_remove_w),
      .amap_edit_desc_type_o(ppo_amap_edit_desc_type_w),
      .amap_edit_desc_index_o(ppo_amap_edit_desc_index_w),
      .amap_edit_count_o (ppo_amap_edit_count_w),
      .amap_edit_rec_o   (ppo_amap_edit_rec_w),
      .amap_edit_record_o(ppo_amap_edit_record_w),
      .amap_edit_value_o (pp_amap_edit_value_w),
      .amap_edit_data_i  (pp_amap_edit_data_w),
      .amap_edit_wait_i  (pp_amap_edit_wait_w),
      .amap_live_wr_i    (amap_edit_live_wr_p),
      //! the saved maps, on the way to the memory (#637)
      .mrec_req_i        (amr_req_r),
      .mrec_gnt_o        (mrec_gnt_w),
      .mrec_op_i         (amr_we_r ? 2'd1 : 2'd0),
      .mrec_region_i     (amr_rid_w),
      .mrec_offset_i     (16'd0),   // whole-record commands: each starts at byte 0
      .mrec_len_i        (amr_plen_w + 16'd8),
      .mrec_wvalid_i     (amr_wvalid_w),
      .mrec_wready_o     (mrec_wready_w),
      .mrec_wdata_i      (amr_fbyte_w),
      .mrec_rvalid_o     (mrec_rvalid_w),
      .mrec_rdata_o      (mrec_rdata_w),
      .mrec_rready_i     (amr_rready_w),
      .mrec_done_o       (mrec_done_w),
      .mrec_err_o        (mrec_err_w),
      .mrec_abort_i      (amr_abort_r),
      .amap_unflushed_i  (|amr_dirty_r),
      .amap_alarm_i      (amr_alarm_r),
      //! GET_STREAM_INFO, GET_AVB_INFO, GET_AS_PATH
      .gsi_req_o         (pp_gsi_req_w),
      .gsi_kind_o        (pp_gsi_kind_w),
      .gsi_desc_type_o   (pp_gsi_desc_type_w),
      .gsi_desc_index_o  (pp_gsi_desc_index_w),
      .gsi_sel_o         (pp_gsi_sel_w),
      .gsi_ord_o         (pp_gsi_ord_w),
      .gsi_prop_fmt_o    (pp_gsi_prop_fmt_w),
      .gsi_data_i        (pp_gsi_data_w),
      .gsi_wait_i        (pp_gsi_wait_w),
      .gsi_avb_chg_i     (gsi_avb_chg_w),
      .gsi_asp_chg_i     (gsi_asp_chg_w),
      //! from the registers at 0x600
      .entity_id_i       (cfg_adp_entity_id),
      .entity_model_id_i (cfg_adp_entity_model_id),
      //! [47:40] is the first octet on the wire
      .station_mac_i     (station_mac_be_w),
      .talker_sources_i  (cfg_adp_talker_sources),
      .talker_caps_i     (cfg_adp_talker_caps),
      .listener_sinks_i  (cfg_adp_listener_sinks),
      .listener_caps_i   (cfg_adp_listener_caps),
      //! Of the ADPDU's fields, entity_capabilities, valid_time, association_id, controller_capabilities and
      //! interface_index have no port.
      .current_cfg_i     (cfg_adp_current_config),
      .identify_index_i  (cfg_adp_identify_index),
      //! every source that the shape has; one that is off never gets an address and never sends
      .cfg_src_en_i      ({ACMP_SRC_C{1'b1}}),
      //! as the frames carry it
      .cfg_stream_id_i   (pp_src_sid_w),
      //! as the frames need it
      .cfg_tspec_max_frame_i (pp_src_maxf_w),
      .cfg_acc_lat_ns_i  (cfg_lwsrp_latency),
      //! the SRP admission ceiling follows the negotiated link rate
      .port_rate_bps_i   (cfg_mac_is_1g ? 32'd1_000_000_000 : 32'd100_000_000),
      //! either of the two enable bits, ADP_CTRL [0] (0x600) or PP_CTRL [0] (0x920), but not before the saved maps are
      //! back (#637)
      .enable_i          ((pp_enable_w | cfg_adp_enable) && !amr_rs_hold_r),
      .restore_go_i      (pp_restore_go_w),
      .link_up_i         (eff_link_w),
      //! makes the entity send an ADPDU again (IEEE 1722.1-2021 6.2.6)
      .gm_change_i       (pp_gm_change_p_w),
      .gm_id_i           (cfg_adp_gptp_gm),
      .gptp_domain_i     (cfg_adp_gptp_domain),
      .rx_tdata_i        (rx_axis_fabric.tdata),
      .rx_tkeep_i        (rx_axis_fabric.tkeep),
      .rx_tvalid_i       (rx_axis_fabric.tvalid),
      .rx_tready_i       (rx_axis_fabric.tready),
      .rx_tlast_i        (rx_axis_fabric.tlast),
      //! the frames leave by the port below
      .tx_drain_i        (1'b0),
      .m_axis_tx_tdata   (pp_tx_tdata_w),
      .m_axis_tx_tkeep   (pp_tx_tkeep_w),
      .m_axis_tx_tvalid  (pp_txs_tvalid_w),
      .m_axis_tx_tlast   (pp_tx_tlast_w),
      .m_axis_tx_tready  (pp_txs_tready_w),
      //! reads the descriptors
      .desc_mem_req_valid_o (o_desc_mem_req_valid),
      .desc_mem_req_ready_i (i_desc_mem_req_ready),
      .desc_mem_req_addr_o  (o_desc_mem_req_addr),
      .desc_mem_req_beats_o (o_desc_mem_req_beats),
      .desc_mem_rsp_valid_i (i_desc_mem_rsp_valid),
      .desc_mem_rsp_ready_o (o_desc_mem_rsp_ready),
      .desc_mem_rsp_data_i  (i_desc_mem_rsp_data),
      .desc_mem_rsp_last_i  (i_desc_mem_rsp_last),
      .desc_mem_rsp_err_i   (i_desc_mem_rsp_err),
      //! writes and reads the responses
      .resp_mem_req_valid_o (o_resp_mem_req_valid),
      .resp_mem_req_ready_i (i_resp_mem_req_ready),
      .resp_mem_req_addr_o  (o_resp_mem_req_addr),
      .resp_mem_req_beats_o (o_resp_mem_req_beats),
      .resp_mem_rsp_valid_i (i_resp_mem_rsp_valid),
      .resp_mem_rsp_ready_o (o_resp_mem_rsp_ready),
      .resp_mem_rsp_data_i  (i_resp_mem_rsp_data),
      .resp_mem_rsp_last_i  (i_resp_mem_rsp_last),
      .resp_mem_rsp_err_i   (i_resp_mem_rsp_err),
      .resp_mem_wr_valid_o  (o_resp_mem_wr_valid),
      .resp_mem_wr_ready_i  (i_resp_mem_wr_ready),
      .resp_mem_wr_addr_o   (o_resp_mem_wr_addr),
      .resp_mem_wr_data_o   (o_resp_mem_wr_data),
      .resp_mem_wr_strb_o   (o_resp_mem_wr_strb),
      .resp_mem_wr_done_i   (i_resp_mem_wr_done),
      .resp_mem_wr_err_i    (i_resp_mem_wr_err),
      //! writes and reads the saved state
      .nvm_mem_req_valid_o  (o_nvm_mem_req_valid),
      .nvm_mem_req_ready_i  (i_nvm_mem_req_ready),
      .nvm_mem_req_addr_o   (o_nvm_mem_req_addr),
      .nvm_mem_req_beats_o  (o_nvm_mem_req_beats),
      .nvm_mem_rsp_valid_i  (i_nvm_mem_rsp_valid),
      .nvm_mem_rsp_ready_o  (o_nvm_mem_rsp_ready),
      .nvm_mem_rsp_data_i   (i_nvm_mem_rsp_data),
      .nvm_mem_rsp_last_i   (i_nvm_mem_rsp_last),
      .nvm_mem_rsp_err_i    (i_nvm_mem_rsp_err),
      .nvm_mem_wr_valid_o   (o_nvm_mem_wr_valid),
      .nvm_mem_wr_ready_i   (i_nvm_mem_wr_ready),
      .nvm_mem_wr_addr_o    (o_nvm_mem_wr_addr),
      .nvm_mem_wr_data_o    (o_nvm_mem_wr_data),
      .nvm_mem_wr_strb_o    (o_nvm_mem_wr_strb),
      .nvm_mem_wr_done_i    (i_nvm_mem_wr_done),
      .nvm_mem_wr_err_i     (i_nvm_mem_wr_err),
      .nvm_csr_sel_i        (pp_nvm_csr_sel_w),
      .nvm_csr_we_i         (pp_nvm_csr_we_w),
      .nvm_csr_addr_i       (pp_nvm_csr_addr_w),
      .nvm_csr_wdata_i      (pp_nvm_csr_wdata_w),
      .nvm_csr_rdata_o      (pp_nvm_csr_rdata_w),
      .host_req_i        (pp_req_w),
      .host_we_i         (pp_we_w),
      .host_addr_i       (pp_addr_w),
      .host_wdata_i      (pp_wdata_w),
      .host_rdata_o      (pp_rdata_w),
      .host_ack_o        (pp_ack_w),
      .host_err_o        (pp_err_w),
      .restore_busy_o    (pp_restore_busy_w),
      .restore_done_o    (pp_restore_done_w),
      .restore_fail_o    (pp_restore_fail_w),
      .nvm_backed_o      (pp_nvm_backed_w),
      .restore_blank_o   (pp_restore_blank_w),
      .restore_closed_o  (pp_restore_closed_w),
      .restore_rb_o      (pp_restore_rb_w),
      .rs_cause_o        (pp_rs_cause_w),
      .restore_cause_o   (pp_restore_cause_w),
      .nvm_alarm_o       (pp_nvm_alarm_w),
      .nvm_dirty_o       (pp_nvm_dirty_w),
      .nvm_stale_o       (pp_nvm_stale_w),
      .nvm_pend_o        (pp_nvm_pend_w),
      .nvm_verdict_o     (pp_nvm_verdict_w),
      .nvm_img_valid_o   (pp_nvm_img_valid_w),
      .rx_frames_o       (pp_rx_frames_w),
      .rx_drops_o        (pp_rx_drops_w),
      .tx_frames_o       (pp_tx_frames_w),
      //! the state of SRP, ACMP and ADP
      .srp_class_a_prio_o      (pp_cd_srp_class_a_prio_w),
      .srp_class_a_vid_o       (pp_cd_srp_class_a_vid_w),
      .srp_domain_adopted_o    (pp_cd_srp_domain_adopted_w),
      .srp_domain_change_o     (pp_cd_srp_domain_change_w),
      .srp_tk_decl_state_o     (pp_cd_srp_tk_decl_state_w),
      .srp_lstn_reg_state_o    (pp_cd_srp_lstn_reg_state_w),
      .srp_active_o            (pp_cd_srp_active_w),
      .srp_sr_admitted_o       (pp_cd_srp_sr_admitted_w),
      .srp_granted_slope_bps_o (pp_cd_srp_granted_slope_bps_w),
      .srp_src_fail_code_o     (pp_cd_srp_src_fail_code_w),
      .srp_src_fail_bridge_o   (pp_cd_srp_src_fail_bridge_w),
      .srp_sum_slope_bps_o     (pp_cd_srp_sum_slope_bps_w),
      .srp_over_limit_o        (pp_cd_srp_over_limit_w),
      .srp_tk_reg_state_o      (pp_cd_srp_tk_reg_state_w),
      .srp_lstn_decl_state_o   (pp_cd_srp_lstn_decl_state_w),
      .srp_acc_latency_o       (pp_cd_srp_acc_latency_w),
      .srp_snk_fail_code_o     (pp_cd_srp_snk_fail_code_w),
      .acmp_declaring_o        (pp_cd_acmp_declaring_w),
      .src_stream_id_o         (pp_cd_src_stream_id_w),
      .acmp_bound_o            (pp_cd_acmp_bound_w),
      .acmp_bound_eid_o        (pp_cd_acmp_bound_eid_w),
      .acmp_bound_sid_o        (pp_cd_acmp_bound_sid_w),
      .acmp_bound_dmac_o       (pp_cd_acmp_bound_dmac_w),
      .acmp_bound_vlan_o       (pp_cd_acmp_bound_vlan_w),
      .adp_next_avail_index_o  (pp_cd_adp_avail_index_w),
      //! asks for a stream's address; KL_pp_maap_shim, below, answers
      .maap_req_valid_o        (pp_maap_req_valid_w),
      .maap_req_ready_i        (pp_maap_req_ready_w),
      .maap_req_release_o      (pp_maap_req_release_w),
      .maap_req_src_o          (pp_maap_req_src_w),
      .maap_rsp_valid_i        (pp_maap_rsp_valid_w),
      .maap_rsp_ok_i           (pp_maap_rsp_ok_w),
      .maap_rsp_da_i           (pp_maap_rsp_da_w),
      .maap_conflict_valid_i   (pp_maap_confl_valid_w),
      .maap_conflict_src_i     (pp_maap_confl_src_w),
      .maap_conflict_ack_o     (pp_maap_confl_ack_w),
      //! The processor's own MAAP is off: KL_maap is the only one, because two would defend one claim.
      .cfg_maap_internal_i     (1'b0),
      .cfg_maap_count_i        (cfg_maap_count),
      .cfg_maap_seed_offset_i  (cfg_maap_seed_offset),
      .cfg_maap_seed_valid_i   (cfg_maap_seed_valid),
      //! what it would claim; nothing reads these
      .maap_addr_o             (pp_maap_int_addr_nc_w),
      .maap_addr_valid_o       (pp_maap_int_valid_nc_w),
      .maap_state_o            (pp_maap_int_state_nc_w),
      .maap_conflicts_o        (pp_maap_int_confl_nc_w),
      .maap_defends_o          (pp_maap_int_dfnd_nc_w),
      .dbg_now_ms_o      ()
    );
  //! the ctl ports' outputs, read by nothing here
  assign o_ctl_rx_valid      = 1'b0;
  assign o_ctl_rx_data       = 8'd0;
  assign o_ctl_rx_last       = 1'b0;
  assign o_ctl_tx_ready      = 1'b0;
  assign o_ctl_link_up       = 1'b0;
  assign o_ctl_gm_change_p   = 1'b0;
  assign o_ctl_gm_id         = 64'd0;
  assign o_ctl_gptp_domain   = 8'd0;
  assign o_ctl_ctr_data      = 32'd0;
  assign o_ctl_ctr_wait      = 1'b0;
  assign o_ctl_amap_data     = 64'd0;
  assign o_ctl_amap_wait     = 1'b0;
  assign o_ctl_edit_data     = 64'd0;
  assign o_ctl_edit_wait     = 1'b0;
  assign o_ctl_gsi_data      = 64'd0;
  assign o_ctl_gsi_wait      = 1'b0;
  assign o_ctl_ctr_chg_valid = 1'b0;
  assign o_ctl_ctr_chg_type  = 16'd0;
  assign o_ctl_ctr_chg_index = 16'd0;
  assign o_ctl_avb_chg_p     = 1'b0;
  assign o_ctl_asp_chg_p     = 1'b0;
  assign o_ctl_amap_wr_p     = 1'b0;
  end else begin : g_sp_ctrl
    //! The split build (#665) has no processor: the firmware gives the same signals through the ctl ports, in the
    //! groups of sw/mailbox/census_ports.py. Of the CTRL_ENTRIES_P entries of a port the shape uses the first ones.
    if ((ACMP_SRC_C > CTRL_ENTRIES_P) || (ACMP_SINKS_C > CTRL_ENTRIES_P)) begin : g_entries_check
      $error("milan_datapath: the split's ctl ports carry %0d entries, and this shape has %0d sources and %0d sinks",
             CTRL_ENTRIES_P, ACMP_SRC_C, ACMP_SINKS_C);
    end

    //! C: what the firmware publishes. A sink's stream_id counts only while its valid bit is set, so a half-written one
    //! is never used.
    assign pp_cd_acmp_declaring_w     = i_ctl_pub_da_gate[ACMP_SRC_C-1:0];
    assign pp_cd_srp_active_w         = i_ctl_pub_licence[ACMP_SRC_C-1:0];
    assign pp_cd_srp_sr_admitted_w    = i_ctl_pub_licence[ACMP_SRC_C-1:0];
    assign pp_cd_src_stream_id_w      = i_ctl_pub_src_sid[ACMP_SRC_C*64-1:0];
    assign pp_cd_srp_sum_slope_bps_w  = i_ctl_pub_idle_slope_bps;
    assign pp_cd_srp_class_a_vid_w    = i_ctl_pub_dom_vid;
    assign pp_cd_srp_class_a_prio_w   = i_ctl_pub_dom_prio;
    assign pp_cd_srp_domain_adopted_w = i_ctl_pub_dom_adopted;
    assign pp_cd_acmp_bound_w         = i_ctl_pub_bound[ACMP_SINKS_C-1:0];
    assign pp_aecp_strm_started_w     = i_ctl_pub_started[ACMP_SINKS_C-1:0];
    for (genvar s = 0; s < ACMP_SRC_C; s++) begin : g_tk_decl
      assign pp_cd_srp_tk_decl_state_w[2*s +: 2] = {1'b0, i_ctl_pub_talker_decl[s]};
    end
    for (genvar k = 0; k < ACMP_SINKS_C; k++) begin : g_sink_sid
      assign pp_cd_acmp_bound_sid_w[64*k +: 64] =
          i_ctl_pub_sid_valid[k] ? i_ctl_pub_sid[64*k +: 64] : 64'd0;
    end
    //! what it does not publish; only registers and GET_STREAM_INFO read these, and the firmware answers that by itself
    assign pp_cd_srp_domain_change_w   = 1'b0;
    assign pp_cd_srp_lstn_reg_state_w  = '0;
    assign pp_cd_srp_granted_slope_bps_w = '0;
    assign pp_cd_srp_src_fail_code_w   = '0;
    assign pp_cd_srp_src_fail_bridge_w = '0;
    assign pp_cd_srp_over_limit_w      = 1'b0;
    assign pp_cd_srp_tk_reg_state_w    = '0;
    assign pp_cd_srp_lstn_decl_state_w = '0;
    assign pp_cd_srp_acc_latency_w     = '0;
    assign pp_cd_srp_snk_fail_code_w   = '0;
    assign pp_cd_acmp_bound_eid_w      = '0;
    assign pp_cd_acmp_bound_dmac_w     = '0;
    assign pp_cd_acmp_bound_vlan_w     = '0;
    assign pp_cd_adp_avail_index_w     = 32'd0;

    //! F: the settings
    assign pp_aecp_cur_config_w    = i_ctl_cur_config;
    assign pp_aecp_identify_w      = i_ctl_identify;
    assign pp_aecp_clk_src_index_w = i_ctl_clk_src_index;
    assign aecp_locked             = i_ctl_lock_held;
    assign pp_aecp_dyn_dirty_w     = i_ctl_dyn_dirty;
    assign pp_aecp_pt_offset_w     = i_ctl_pt_offset_ns[ACMP_SRC_C*32-1:0];
    assign pp_aecp_pt_offset_v_w   = i_ctl_pt_offset_v[ACMP_SRC_C-1:0];
    assign pp_aecp_fmt_out_w       = i_ctl_fmt_out[ACMP_SRC_C*64-1:0];
    assign pp_aecp_fmt_out_v_w     = i_ctl_fmt_out_v[ACMP_SRC_C-1:0];
    assign pp_aecp_fmt_in_w        = i_ctl_fmt_in[ACMP_SINKS_C*64-1:0];
    assign pp_aecp_fmt_in_v_w      = i_ctl_fmt_in_v[ACMP_SINKS_C-1:0];
    assign {pp_restore_rb_w, pp_restore_closed_w, pp_restore_blank_w,
            pp_restore_fail_w, pp_restore_done_w, pp_restore_busy_w} = i_ctl_restore;
    assign pp_rs_cause_w           = i_ctl_rs_cause;
    assign pp_restore_cause_w      = i_ctl_restore_cause;
    assign {pp_nvm_img_valid_w, pp_nvm_pend_w, pp_nvm_stale_w,
            pp_nvm_dirty_w, pp_nvm_alarm_w, pp_nvm_backed_w} = i_ctl_nvm;
    assign pp_nvm_verdict_w        = i_ctl_nvm_verdict;

    //! R: the four windows for requests; req and its fields stay until wait is low
    assign pp_ctr_req_w          = i_ctl_ctr_req;
    assign pp_ctr_desc_type_w    = i_ctl_ctr_type;
    assign pp_ctr_desc_index_w   = i_ctl_ctr_index;
    assign pp_ctr_word_w         = i_ctl_ctr_word;
    assign o_ctl_ctr_data        = pp_ctr_data_w;
    assign o_ctl_ctr_wait        = pp_ctr_wait_w;
    assign pp_amap_req_w         = i_ctl_amap_req;
    assign pp_amap_desc_type_w   = i_ctl_amap_type;
    assign pp_amap_desc_index_w  = i_ctl_amap_index;
    assign pp_amap_map_index_w   = i_ctl_amap_map_index;
    assign pp_amap_sel_w         = i_ctl_amap_sel;
    assign pp_amap_rec_w         = i_ctl_amap_rec;
    assign o_ctl_amap_data       = pp_amap_data_w;
    assign o_ctl_amap_wait       = pp_amap_wait_w;
    assign ppo_amap_edit_req_w        = i_ctl_edit_req;
    assign ppo_amap_edit_phase_w      = i_ctl_edit_phase;
    assign ppo_amap_edit_remove_w     = i_ctl_edit_remove;
    assign ppo_amap_edit_desc_type_w  = i_ctl_edit_type;
    assign ppo_amap_edit_desc_index_w = i_ctl_edit_index;
    assign ppo_amap_edit_count_w      = i_ctl_edit_count;
    assign ppo_amap_edit_rec_w        = i_ctl_edit_rec;
    assign ppo_amap_edit_record_w     = i_ctl_edit_record;
    assign pp_amap_edit_value_w       = i_ctl_edit_value;
    assign o_ctl_edit_data       = pp_amap_edit_data_w;
    assign o_ctl_edit_wait       = pp_amap_edit_wait_w;
    assign pp_gsi_req_w          = i_ctl_gsi_req;
    assign pp_gsi_kind_w         = i_ctl_gsi_kind;
    assign pp_gsi_desc_type_w    = i_ctl_gsi_type;
    assign pp_gsi_desc_index_w   = i_ctl_gsi_index;
    assign pp_gsi_sel_w          = i_ctl_gsi_sel;
    assign pp_gsi_ord_w          = i_ctl_gsi_ord;
    assign pp_gsi_prop_fmt_w     = i_ctl_gsi_prop;
    assign o_ctl_gsi_data        = pp_gsi_data_w;
    assign o_ctl_gsi_wait        = pp_gsi_wait_w;

    //! E: the events
    assign o_ctl_ctr_chg_valid = pp_ctr_evt_valid_w;
    assign o_ctl_ctr_chg_type  = pp_ctr_evt_type_w;
    assign o_ctl_ctr_chg_index = pp_ctr_evt_index_w;
    assign o_ctl_avb_chg_p     = gsi_avb_chg_w;
    assign o_ctl_asp_chg_p     = gsi_asp_chg_w;
    assign o_ctl_amap_wr_p     = amap_edit_live_wr_p;

    //! M: the frames
    assign o_ctl_link_up     = eff_link_w;
    assign o_ctl_gm_change_p = pp_gm_change_p_w;
    assign o_ctl_gm_id       = cfg_adp_gptp_gm;
    assign o_ctl_gptp_domain = cfg_adp_gptp_domain;
    KL_ctrl_split #(.TDATA_WIDTH_P(TDATA_WIDTH)) ctrl_split (
      .clk_i            (axis_clk),
      .rst_n            (axis_resetn),
      .rx_tdata_i       (rx_axis_fabric.tdata),
      .rx_tkeep_i       (rx_axis_fabric.tkeep),
      .rx_tvalid_i      (rx_axis_fabric.tvalid),
      .rx_tready_i      (rx_axis_fabric.tready),
      .rx_tlast_i       (rx_axis_fabric.tlast),
      .rx_valid_o       (o_ctl_rx_valid),
      .rx_data_o        (o_ctl_rx_data),
      .rx_last_o        (o_ctl_rx_last),
      .rx_ready_i       (i_ctl_rx_ready),
      .tx_valid_i       (i_ctl_tx_valid),
      .tx_data_i        (i_ctl_tx_data),
      .tx_last_i        (i_ctl_tx_last),
      .tx_ready_o       (o_ctl_tx_ready),
      //! these frames too wait until the station MAC is written (#839)
      .m_axis_tx_tdata  (pp_tx_tdata_w),
      .m_axis_tx_tkeep  (pp_tx_tkeep_w),
      .m_axis_tx_tvalid (pp_txs_tvalid_w),
      .m_axis_tx_tlast  (pp_tx_tlast_w),
      .m_axis_tx_tready (pp_txs_tready_w),
      .rx_frames_o      (pp_rx_frames_w),
      .rx_drops_o       (pp_rx_drops_w),
      .tx_frames_o      (pp_tx_frames_w)
    );

    //! G: the firmware has the descriptors, the responses and the saved state, so these three ports rest
    assign o_desc_mem_req_valid = 1'b0;
    assign o_desc_mem_req_addr  = 32'd0;
    assign o_desc_mem_req_beats = 9'd0;
    assign o_desc_mem_rsp_ready = 1'b0;
    assign o_resp_mem_req_valid = 1'b0;
    assign o_resp_mem_req_addr  = 32'd0;
    assign o_resp_mem_req_beats = 9'd0;
    assign o_resp_mem_rsp_ready = 1'b0;
    assign o_resp_mem_wr_valid  = 1'b0;
    assign o_resp_mem_wr_addr   = 32'd0;
    assign o_resp_mem_wr_data   = 64'd0;
    assign o_resp_mem_wr_strb   = 8'd0;
    assign o_nvm_mem_req_valid  = 1'b0;
    assign o_nvm_mem_req_addr   = 32'd0;
    assign o_nvm_mem_req_beats  = 9'd0;
    assign o_nvm_mem_rsp_ready  = 1'b0;
    assign o_nvm_mem_wr_valid   = 1'b0;
    assign o_nvm_mem_wr_addr    = 32'd0;
    assign o_nvm_mem_wr_data    = 64'd0;
    assign o_nvm_mem_wr_strb    = 8'd0;
    //! Each access to the processor's window is refused at once, so PP_SPADDR and PP_SPDATA never hang. Its saved-state
    //! window reads 0.
    assign pp_ack_w             = pp_req_w;
    assign pp_err_w             = 1'b1;
    assign pp_rdata_w           = 32'd0;
    assign pp_nvm_csr_rdata_w   = 32'd0;
    //! the firmware asks for the reboot through the platform's reset port (#871, #787)
    assign pp_reboot_req_w      = i_reboot_req;
    //! the saved maps, which the split build does not have here
    assign mrec_gnt_w           = 1'b0;
    assign mrec_wready_w        = 1'b0;
    assign mrec_rvalid_w        = 1'b0;
    assign mrec_rdata_w         = 8'd0;
    assign mrec_done_w          = 1'b0;
    assign mrec_err_w           = 1'b0;
    //! the firmware claims the addresses
    assign pp_maap_req_valid_w    = 1'b0;
    assign pp_maap_req_release_w  = 1'b0;
    assign pp_maap_req_src_w      = '0;
    assign pp_maap_confl_ack_w    = 1'b0;
    assign pp_maap_int_addr_nc_w  = 48'd0;
    assign pp_maap_int_valid_nc_w = 1'b0;
    assign pp_maap_int_state_nc_w = 2'd0;
    assign pp_maap_int_confl_nc_w = 8'd0;
    assign pp_maap_int_dfnd_nc_w  = 8'd0;
  end endgenerate

  // ---- reboot on an AECP command (#787) ----
  //! KL_reboot_ctrl loads the configuration from flash again, once the saved state is written and the MAC has sent
  //! every frame that it was given. Frames in the control lane's FIFO count too (#1115).
  KL_reboot_ctrl #(
      .T_DRAIN_MS_P     (REBOOT_DRAIN_MS_P),
      .T_HOLD_MS_P      (REBOOT_HOLD_MS_P),
      .MAC_TX_OCTETS_P  (REBOOT_MAC_TX_OCTETS_P),
      .PATH_TX_OCTETS_P (REBOOT_PATH_OCTETS_C),
      .PATH_FRAMES_P    (CTL_TXF_BEATS_C),
      .MAC_MIN_MBPS_P   (REBOOT_MAC_MIN_MBPS_P)
    ) reboot_ctrl (
      .clk_i           (axis_clk),
      .rst_n           (axis_resetn),
      .ms_tick_i       (amr_tick_r),
      .reboot_req_i    (pp_reboot_req_w),
      .nvm_backed_i    (pp_nvm_backed_w),
      .nvm_dirty_i     (pp_nvm_dirty_w),
      .nvm_pend_i      (pp_nvm_pend_w),
      .mac_tx_beat_i   (tx_mac_beat_w),
      .mac_tx_frame_i  (tx_mac_last_w),
      .mac_txend_tgl_i (i_ethtxend_tgl),
      .mac_flush_i     (mac_tx_flush_w),
      .path_busy_i     (ctl_txf_busy_w),
      .phy_hold_o      (o_reboot_phy_hold),
      .icap_csib_o     (o_icap_csib),
      .icap_i_o        (o_icap_i)
    );

  // ---- one address for each source ----
  //! KL_pp_maap_shim gives each source its address in the block that KL_maap has claimed. Without a claim, or with
  //! MAAP_P = 0, it answers at once that there is none, so the processor never waits for it.
    generate if (CTRL_SPLIT_P == 0) begin : g_af_shim
    KL_pp_maap_shim #(
      .N_SRC_P (ACMP_SRC_C)
    ) pp_maap_shim (
      .clk_i            (axis_clk),
      .rst_n            (axis_resetn),
      .blk_addr_i       (maap_addr),
      .blk_valid_i      (maap_addr_valid),
      .blk_count_i      (cfg_maap_count),
      .req_valid_i      (pp_maap_req_valid_w),
      .req_ready_o      (pp_maap_req_ready_w),
      .req_release_i    (pp_maap_req_release_w),
      .req_src_i        (pp_maap_req_src_w),
      .rsp_valid_o      (pp_maap_rsp_valid_w),
      .rsp_ok_o         (pp_maap_rsp_ok_w),
      .rsp_da_o         (pp_maap_rsp_da_w),
      .conflict_valid_o (pp_maap_confl_valid_w),
      .conflict_src_o   (pp_maap_confl_src_w),
      .conflict_ack_i   (pp_maap_confl_ack_w)
    );
    end else begin : g_sp_shim
      assign pp_maap_req_ready_w   = 1'b0;
      assign pp_maap_rsp_valid_w   = 1'b0;
      assign pp_maap_rsp_ok_w      = 1'b0;
      assign pp_maap_rsp_da_w      = 48'd0;
      assign pp_maap_confl_valid_w = 1'b0;
      assign pp_maap_confl_src_w   = '0;
    end endgenerate

endmodule

`default_nettype wire
