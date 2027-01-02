/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */
//---------------------------------------------------------------------------//
//  File        : tb_mbx_top.sv
//  Project     : Milan FPGA Platform (packet mailbox suite, #665 lane F0)
//
//  Description : Wiring: one KL_mbx behind ONE of its two bus
//                adapters, chosen by HOST_P (0 the Wishbone adapter the
//                on-chip RISC-V reaches, 1 the AXI4-Lite adapter a hard core
//                reaches). The harness builds this top twice and runs the
//                same checks through each, so the two hosts are graded
//                against one contract rather than each against its own
//                expectations.
//
//                The one decision that matters: the adapter that is not
//                built is not tied into the mailbox. Its bus inputs are read
//                into an unused sink and its outputs are driven to zero, so
//                a check that passes through the wrong adapter cannot pass.
//
//                Two additions to the wiring (#870), in the bench's build
//                only (BENCH_P = 1, which the suite's recipe sets; 0, the
//                default, is the wiring the SoC has, which the mailbox's
//                out-of-context area recipe measures). Outside a request
//                cycle the host port carries the bench's noise, not the
//                adapter's held request: KL_mbx reads the port with
//                host_req_i only, so a mailbox that decoded a later
//                cycle's bus (its register read's timing cut undone)
//                answers from the noise. And the receive ring write port
//                and the heads and tails KL_mbx reads are probed, so the
//                bench sees every cycle whether a ring word under the head
//                the core sees is written, and what the port carries when it
//                writes nothing; so are the receive verdict's two cycles,
//                and the register read multiplexer's selects in the cycle it
//                is sampled, so the bench sees how many of them are set; and
//                whether a channel holds a frame its bucket had no token for
//                (#917), and whether one does while its bucket holds a token.
//
//                WRAP_P = 1 (#1096): the same ports reach the mailbox through
//                the control host interface wrapper instead, KL_chi_top built
//                with the adapter HOST_P names (and the record mover on the
//                mailbox port when WRAP_DMA_P), so the mailbox suite runs
//                unchanged through the window; tb/verilator/chi builds it. The
//                bench addresses the mailbox from 0, so this top places each
//                address at the MBX block's offset. The probes read the
//                mailbox inside the wrapper, and irq_o is the mailbox's own
//                line: the wrapper's summary interrupt is enabled by
//                CHI_IRQ_ENABLE, which the chi suite grades. The noise is not
//                driven: the host port lies inside the wrapper, and the bare
//                forms keep that check.
//---------------------------------------------------------------------------//

`default_nettype none

module tb_mbx_top
  import KL_mbx_pkg::*;
#(
  parameter int unsigned HOST_P     = 0,  //! 0 Wishbone (KL_mbx_wb), 1 AXI4-Lite (KL_mbx_axil)
  parameter int unsigned BENCH_P    = 0,  //! 1 the bench's noise and probes (#870), 0 the SoC's wiring
  parameter int unsigned WRAP_P     = 0,  //! 1 the mailbox inside KL_chi_top (#1096), 0 the mailbox alone
  parameter int unsigned WRAP_DMA_P = 0,  //! with WRAP_P: 1 the record mover on the mailbox port (DMA_P)
  parameter int unsigned SOURCES_P  = MBX_N_PUB_SOURCES_C,  //! source entries of the image (#1431)
  parameter int unsigned SINKS_P    = MBX_N_PUB_SINKS_C     //! sink entries of the image
) (
  input  wire                        clk_i,          //! the mailbox clock
  input  wire                        rst_n,          //! synchronous active-low reset

  input  wire                        wb_cyc_i,       //! Wishbone CYC
  input  wire                        wb_stb_i,       //! Wishbone STB
  input  wire                        wb_we_i,        //! Wishbone WE
  input  wire  [29:0]                wb_adr_i,       //! Wishbone word address
  input  wire  [31:0]                wb_dat_i,       //! Wishbone write data
  input  wire  [3:0]                 wb_sel_i,       //! Wishbone byte selects
  output logic                       wb_ack_o,       //! Wishbone ACK
  output logic [31:0]                wb_dat_o,       //! Wishbone read data
  output logic                       wb_err_o,       //! Wishbone ERR

  input  wire                        s_awvalid_i,    //! AXI4-Lite AWVALID
  output logic                       s_awready_o,    //! AXI4-Lite AWREADY
  input  wire  [MBX_ADDR_W_C+1:0]    s_awaddr_i,     //! AXI4-Lite AWADDR
  input  wire                        s_wvalid_i,     //! AXI4-Lite WVALID
  output logic                       s_wready_o,     //! AXI4-Lite WREADY
  input  wire  [31:0]                s_wdata_i,      //! AXI4-Lite WDATA
  input  wire  [3:0]                 s_wstrb_i,      //! AXI4-Lite WSTRB
  output logic                       s_bvalid_o,     //! AXI4-Lite BVALID
  input  wire                        s_bready_i,     //! AXI4-Lite BREADY
  output logic [1:0]                 s_bresp_o,      //! AXI4-Lite BRESP
  input  wire                        s_arvalid_i,    //! AXI4-Lite ARVALID
  output logic                       s_arready_o,    //! AXI4-Lite ARREADY
  input  wire  [MBX_ADDR_W_C+1:0]    s_araddr_i,     //! AXI4-Lite ARADDR
  output logic                       s_rvalid_o,     //! AXI4-Lite RVALID
  input  wire                        s_rready_i,     //! AXI4-Lite RREADY
  output logic [31:0]                s_rdata_o,      //! AXI4-Lite RDATA
  output logic [1:0]                 s_rresp_o,      //! AXI4-Lite RRESP

  output logic                       irq_o,          //! the mailbox interrupt

  input  wire                        ms_tick_p_i,    //! one-cycle pulse per millisecond
  input  wire  [MBX_N_IF_C-1:0]      link_up_i,      //! link level per interface
  input  wire  [MBX_N_IF_C-1:0]      gm_change_p_i,  //! grandmaster change pulse per interface
  input  wire  [MBX_N_IF_C-1:0][63:0] gm_id_i,  //! gptp_grandmaster_id per interface
  input  wire  [MBX_N_IF_C-1:0][7:0] gptp_domain_i,  //! gptp_domain_number per interface

  input  wire                        rx_valid_i,     //! ingress byte offered
  output logic                       rx_ready_o,     //! ingress byte taken
  input  wire  [7:0]                 rx_data_i,      //! ingress byte
  input  wire                        rx_last_i,      //! ingress last byte
  input  wire  [MBX_IF_W_C-1:0]      rx_if_i,        //! ingress interface

  output logic                       tx_valid_o,     //! egress byte offered
  input  wire                        tx_ready_i,     //! egress byte taken
  output logic [7:0]                 tx_data_o,      //! egress byte
  output logic                       tx_last_o,      //! egress last byte
  output logic [MBX_IF_W_C-1:0]      tx_if_o,        //! egress interface
  output logic [MBX_CH_W_C-1:0]      tx_ch_o,        //! egress channel

  // the publication block, field by field (g_pins)
  output logic [MBX_N_IF_C-1:0][MBX_N_PUB_SOURCES_C-1:0] pub_da_gate_o,  //! DA_GATE.OPEN
  output logic [MBX_N_IF_C-1:0][MBX_N_PUB_SOURCES_C-1:0] pub_licence_o,  //! LICENCE.ACTIVE
  output logic [MBX_N_IF_C-1:0][MBX_IDLE_SLOPE_BPS_WIDTH_C-1:0] pub_idle_slope_bps_o,  //! IDLE_SLOPE.BPS
  output logic [MBX_N_IF_C-1:0][MBX_SR_DOMAIN_VID_WIDTH_C-1:0] pub_dom_vid_o,  //! SR_DOMAIN.VID
  output logic [MBX_N_IF_C-1:0][MBX_SR_DOMAIN_PRIORITY_WIDTH_C-1:0] pub_dom_prio_o,  //! SR_DOMAIN.PRIORITY
  output logic [MBX_N_IF_C-1:0][MBX_SR_DOMAIN_ADOPTED_WIDTH_C-1:0] pub_dom_adopted_o,  //! SR_DOMAIN.ADOPTED
  output logic [MBX_N_IF_C-1:0][MBX_N_PUB_SOURCES_C-1:0] pub_talker_decl_o,  //! TALKER_DECL.DECLARED
  output logic [MBX_N_IF_C-1:0][MBX_N_PUB_SOURCES_C-1:0][63:0] pub_src_sid_o,  //! SRC_SID_HI:SRC_SID_LO per source
  output logic [MBX_N_IF_C-1:0][MBX_N_PUB_SINKS_C-1:0] pub_bound_o,  //! BINDING.BOUND per sink
  output logic [MBX_N_IF_C-1:0][MBX_N_PUB_SINKS_C-1:0] pub_sid_valid_o,  //! BINDING.SID_VALID per sink
  output logic [MBX_N_IF_C-1:0][MBX_N_PUB_SINKS_C-1:0] pub_started_o,  //! BINDING.STARTED per sink
  output logic [MBX_N_IF_C-1:0][MBX_N_PUB_SINKS_C-1:0][63:0] pub_sid_o,  //! SID_HI:SID_LO per sink

  // the face block (contract 2.3), field by field (g_pins): the bench answers the
  // windows and acknowledges the commits as the datapath of the split would
  // the face block: the settings, held from a commit until its acknowledgement
  output logic [MBX_N_IF_C-1:0] fw_send_o,   //! a commit waits for its acknowledgement: every fw_*_o below holds
  input  wire  [MBX_N_IF_C-1:0] fw_ack_p_i,   //! one-cycle pulse per interface: the datapath took the commit
  output logic [MBX_N_IF_C-1:0][MBX_F_CTRL_READY_WIDTH_C-1:0] fw_ctrl_ready_o,  //! F_CTRL.READY per interface
  output logic [MBX_N_IF_C-1:0][MBX_F_ENTITY_CUR_CONFIG_WIDTH_C-1:0] fw_entity_cur_config_o,  //! F_ENTITY.CUR_CONFIG per interface
  output logic [MBX_N_IF_C-1:0][MBX_F_ENTITY_IDENTIFY_WIDTH_C-1:0] fw_entity_identify_o,  //! F_ENTITY.IDENTIFY per interface
  output logic [MBX_N_IF_C-1:0][MBX_F_CLOCK_SOURCE_INDEX_WIDTH_C-1:0] fw_clock_source_index_o,  //! F_CLOCK.SOURCE_INDEX per interface
  output logic [MBX_N_IF_C-1:0][MBX_F_AECP_LOCK_HELD_WIDTH_C-1:0] fw_aecp_lock_held_o,  //! F_AECP.LOCK_HELD per interface
  output logic [MBX_N_IF_C-1:0][MBX_F_AECP_DYN_DIRTY_WIDTH_C-1:0] fw_aecp_dyn_dirty_o,  //! F_AECP.DYN_DIRTY per interface
  output logic [MBX_N_IF_C-1:0][MBX_F_RESTORE_BUSY_WIDTH_C-1:0] fw_restore_busy_o,  //! F_RESTORE.BUSY per interface
  output logic [MBX_N_IF_C-1:0][MBX_F_RESTORE_DONE_WIDTH_C-1:0] fw_restore_done_o,  //! F_RESTORE.DONE per interface
  output logic [MBX_N_IF_C-1:0][MBX_F_RESTORE_FAIL_WIDTH_C-1:0] fw_restore_fail_o,  //! F_RESTORE.FAIL per interface
  output logic [MBX_N_IF_C-1:0][MBX_F_RESTORE_BLANK_WIDTH_C-1:0] fw_restore_blank_o,  //! F_RESTORE.BLANK per interface
  output logic [MBX_N_IF_C-1:0][MBX_F_RESTORE_CLOSED_WIDTH_C-1:0] fw_restore_closed_o,  //! F_RESTORE.CLOSED per interface
  output logic [MBX_N_IF_C-1:0][MBX_F_RESTORE_RB_WIDTH_C-1:0] fw_restore_rb_o,  //! F_RESTORE.RB per interface
  output logic [MBX_N_IF_C-1:0][MBX_F_RESTORE_RS_CAUSE_WIDTH_C-1:0] fw_restore_rs_cause_o,  //! F_RESTORE.RS_CAUSE per interface
  output logic [MBX_N_IF_C-1:0][MBX_F_RESTORE_CAUSE_WIDTH_C-1:0] fw_restore_cause_o,  //! F_RESTORE.CAUSE per interface
  output logic [MBX_N_IF_C-1:0][MBX_F_NVM_BACKED_WIDTH_C-1:0] fw_nvm_backed_o,  //! F_NVM.BACKED per interface
  output logic [MBX_N_IF_C-1:0][MBX_F_NVM_ALARM_WIDTH_C-1:0] fw_nvm_alarm_o,  //! F_NVM.ALARM per interface
  output logic [MBX_N_IF_C-1:0][MBX_F_NVM_DIRTY_WIDTH_C-1:0] fw_nvm_dirty_o,  //! F_NVM.DIRTY per interface
  output logic [MBX_N_IF_C-1:0][MBX_F_NVM_STALE_WIDTH_C-1:0] fw_nvm_stale_o,  //! F_NVM.STALE per interface
  output logic [MBX_N_IF_C-1:0][MBX_F_NVM_PEND_WIDTH_C-1:0] fw_nvm_pend_o,  //! F_NVM.PEND per interface
  output logic [MBX_N_IF_C-1:0][MBX_F_NVM_IMG_VALID_WIDTH_C-1:0] fw_nvm_img_valid_o,  //! F_NVM.IMG_VALID per interface
  output logic [MBX_N_IF_C-1:0][MBX_F_NVM_OWED_WIDTH_C-1:0] fw_nvm_owed_o,  //! F_NVM.OWED per interface
  output logic [MBX_N_IF_C-1:0][MBX_F_NVM_VERDICT_WIDTH_C-1:0] fw_nvm_verdict_o,  //! F_NVM.VERDICT per interface
  output logic [MBX_N_IF_C-1:0][MBX_N_PUB_SOURCES_C-1:0][31:0] fw_pt_offset_ns_o,  //! F_PT_OFFSET.NS per source
  output logic [MBX_N_IF_C-1:0][MBX_N_PUB_SOURCES_C-1:0] fw_pt_offset_v_o,  //! F_SRC_VALID.PT_OFFSET per source
  output logic [MBX_N_IF_C-1:0][MBX_N_PUB_SOURCES_C-1:0][63:0] fw_fmt_out_o,  //! F_FMT_OUT_HI.FMT:F_FMT_OUT_LO.FMT per source
  output logic [MBX_N_IF_C-1:0][MBX_N_PUB_SOURCES_C-1:0] fw_fmt_out_v_o,  //! F_SRC_VALID.FMT_OUT per source
  output logic [MBX_N_IF_C-1:0][MBX_N_PUB_SINKS_C-1:0][63:0] fw_fmt_in_o,  //! F_FMT_IN_HI.FMT:F_FMT_IN_LO.FMT per sink
  output logic [MBX_N_IF_C-1:0][MBX_N_PUB_SINKS_C-1:0] fw_fmt_in_v_o,  //! F_SNK_VALID.FMT_IN per sink
  // the CTR window: the request holds from its GO until its answer or 64 cycles
  output logic [MBX_N_IF_C-1:0] ctr_req_o,   //! a request is open: its fields and tag hold
  output logic [MBX_N_IF_C-1:0][MBX_CTR_STATUS_TAG_WIDTH_C-1:0] ctr_tag_o,  //! the open request's tag
  output logic [MBX_N_IF_C-1:0][15:0] ctr_type_o,  //! CTR_REQ.TYPE per interface
  output logic [MBX_N_IF_C-1:0][15:0] ctr_index_o,  //! CTR_REQ.INDEX per interface
  output logic [MBX_N_IF_C-1:0][5:0] ctr_word_o,  //! CTR_WORD.WORD per interface
  input  wire  [MBX_N_IF_C-1:0] ctr_ans_p_i,   //! one-cycle pulse: the answer, with its data and tag
  input  wire  [MBX_N_IF_C-1:0][MBX_CTR_STATUS_TAG_WIDTH_C-1:0] ctr_ans_tag_i,  //! the tag of the request it answers
  input  wire  [MBX_N_IF_C-1:0][31:0] ctr_ans_data_i,  //! the answer, valid with ctr_ans_p_i
  // the AMAP window: the request holds from its GO until its answer or 64 cycles
  output logic [MBX_N_IF_C-1:0] amap_req_o,   //! a request is open: its fields and tag hold
  output logic [MBX_N_IF_C-1:0][MBX_AMAP_STATUS_TAG_WIDTH_C-1:0] amap_tag_o,  //! the open request's tag
  output logic [MBX_N_IF_C-1:0][15:0] amap_type_o,  //! AMAP_REQ.TYPE per interface
  output logic [MBX_N_IF_C-1:0][15:0] amap_index_o,  //! AMAP_REQ.INDEX per interface
  output logic [MBX_N_IF_C-1:0][15:0] amap_map_index_o,  //! AMAP_PAGE.MAP_INDEX per interface
  output logic [MBX_N_IF_C-1:0][1:0] amap_sel_o,  //! AMAP_PAGE.SEL per interface
  output logic [MBX_N_IF_C-1:0][7:0] amap_rec_o,  //! AMAP_PAGE.REC per interface
  input  wire  [MBX_N_IF_C-1:0] amap_ans_p_i,   //! one-cycle pulse: the answer, with its data and tag
  input  wire  [MBX_N_IF_C-1:0][MBX_AMAP_STATUS_TAG_WIDTH_C-1:0] amap_ans_tag_i,  //! the tag of the request it answers
  input  wire  [MBX_N_IF_C-1:0][63:0] amap_ans_data_i,  //! the answer, valid with amap_ans_p_i
  // the EDIT window: the request holds from its GO until its answer or 64 cycles
  output logic [MBX_N_IF_C-1:0] edit_req_o,   //! a request is open: its fields and tag hold
  output logic [MBX_N_IF_C-1:0][MBX_EDIT_STATUS_TAG_WIDTH_C-1:0] edit_tag_o,  //! the open request's tag
  output logic [MBX_N_IF_C-1:0][15:0] edit_type_o,  //! EDIT_REQ.TYPE per interface
  output logic [MBX_N_IF_C-1:0][15:0] edit_index_o,  //! EDIT_REQ.INDEX per interface
  output logic [MBX_N_IF_C-1:0][2:0] edit_phase_o,  //! EDIT_BEAT.PHASE per interface
  output logic [MBX_N_IF_C-1:0] edit_remove_o,  //! EDIT_BEAT.REMOVE per interface
  output logic [MBX_N_IF_C-1:0][7:0] edit_rec_o,  //! EDIT_BEAT.REC per interface
  output logic [MBX_N_IF_C-1:0][15:0] edit_count_o,  //! EDIT_BEAT.COUNT per interface
  output logic [MBX_N_IF_C-1:0][63:0] edit_record_o,  //! EDIT_RECORD_HI.RECORD:EDIT_RECORD_LO.RECORD per interface
  output logic [MBX_N_IF_C-1:0][63:0] edit_value_o,  //! EDIT_VALUE_HI.VALUE:EDIT_VALUE_LO.VALUE per interface
  input  wire  [MBX_N_IF_C-1:0] edit_ans_p_i,   //! one-cycle pulse: the answer, with its data and tag
  input  wire  [MBX_N_IF_C-1:0][MBX_EDIT_STATUS_TAG_WIDTH_C-1:0] edit_ans_tag_i,  //! the tag of the request it answers
  input  wire  [MBX_N_IF_C-1:0][63:0] edit_ans_data_i,  //! the answer, valid with edit_ans_p_i
  // the GSI window: the request holds from its GO until its answer or 64 cycles
  output logic [MBX_N_IF_C-1:0] gsi_req_o,   //! a request is open: its fields and tag hold
  output logic [MBX_N_IF_C-1:0][MBX_GSI_STATUS_TAG_WIDTH_C-1:0] gsi_tag_o,  //! the open request's tag
  output logic [MBX_N_IF_C-1:0][15:0] gsi_type_o,  //! GSI_REQ.TYPE per interface
  output logic [MBX_N_IF_C-1:0][15:0] gsi_index_o,  //! GSI_REQ.INDEX per interface
  output logic [MBX_N_IF_C-1:0][1:0] gsi_kind_o,  //! GSI_SEL.KIND per interface
  output logic [MBX_N_IF_C-1:0][3:0] gsi_sel_o,  //! GSI_SEL.SEL per interface
  output logic [MBX_N_IF_C-1:0][7:0] gsi_ord_o,  //! GSI_SEL.ORD per interface
  output logic [MBX_N_IF_C-1:0][63:0] gsi_prop_o,  //! GSI_PROP_HI.FMT:GSI_PROP_LO.FMT per interface
  input  wire  [MBX_N_IF_C-1:0] gsi_ans_p_i,   //! one-cycle pulse: the answer, with its data and tag
  input  wire  [MBX_N_IF_C-1:0][MBX_GSI_STATUS_TAG_WIDTH_C-1:0] gsi_ans_tag_i,  //! the tag of the request it answers
  input  wire  [MBX_N_IF_C-1:0][63:0] gsi_ans_data_i,  //! the answer, valid with gsi_ans_p_i
  // the face block's events, one-cycle pulses per interface with their qualifiers
  input  wire  [MBX_N_IF_C-1:0] ctr_chg_p_i,   //! a served descriptor's counters moved
  input  wire  [MBX_N_IF_C-1:0][15:0] ctr_chg_type_i,  //! its descriptor_type, valid with ctr_chg_p_i
  input  wire  [MBX_N_IF_C-1:0][15:0] ctr_chg_index_i,  //! its descriptor_index, valid with ctr_chg_p_i
  input  wire  [MBX_N_IF_C-1:0] avb_chg_p_i,   //! a served GET_AVB_INFO word changed
  input  wire  [MBX_N_IF_C-1:0] asp_chg_p_i,   //! the served AS_PATH sequence changed
  input  wire  [MBX_N_IF_C-1:0] amap_wr_p_i,   //! an edit's commit beat changed the live map
  // the host port outside a request cycle, and the probes of the receive side (#870)
  input  wire  [MBX_ADDR_W_C-1:0]    noise_addr_i,     //! the address KL_mbx sees when no request is made
  input  wire  [31:0]                noise_data_i,     //! the write data then
  input  wire  [4:0]                 noise_ctl_i,      //! the direction (bit 4) and strobes then
  output logic [MBX_N_CH_C*16-1:0]   probe_rx_head_o,  //! KL_mbx's RX_HEAD per channel: the head the core sees
  output logic [MBX_N_CH_C*16-1:0]   probe_rx_tail_o,  //! KL_mbx's RX_TAIL per channel
  output logic                       probe_rxw_en_o,   //! a receive ring word is written at this edge
  output logic [MBX_CH_W_C-1:0]      probe_rxw_ch_o,   //! its ring's channel
  output logic [MBX_RING_AW_C-1:0]   probe_rxw_addr_o, //! its index inside that ring
  output logic [31:0]                probe_rxw_data_o, //! the word on the port, written or not
  output logic [1:0]                 probe_rx_vrd_o,   //! bit 0 the receive verdict is taken, bit 1 it acts
  output logic [2:0]                 probe_rd_sel_o,   //! a register read is answered (bit 0), with one select
                                                       //! of the read multiplexer set (bit 1), or two (bit 2)
  output logic [1:0]                 probe_rx_hold_o,  //! bit 0 a channel holds a frame (#917), bit 1 one holds
                                                       //! a frame while its bucket holds a token
  output logic                       probe_host_req_o, //! a request stands on the mailbox's host port
  // the event poster and the heads of the transmit rings (#1417)
  output logic                       probe_evt_wr_o,   //! an event ring word is written at this edge
  output logic [$clog2(MBX_EVT_WORDS_C)-1:0] probe_evt_addr_o,  //! its index inside the ring
  output logic [31:0]                probe_evt_data_o, //! the word
  output logic [15:0]                probe_evt_head_o, //! EVT_HEAD
  output logic [15:0]                probe_evt_tail_o, //! EVT_TAIL as KL_mbx_evt sees it
  output logic                       probe_evt_tick_en_o,   //! TICK_CTL.EN as KL_mbx_evt sees it
  output logic                       probe_evt_tmr_cmd_o,   //! TMR_CMD is written at this edge
  output logic [MBX_N_CH_C*16-1:0]   probe_tx_head_o   //! TX_HEAD per channel, as KL_mbx_tx sees it
);

  // KL_mbx's struct ports (contract 2.2 to 2.4), one struct an interface: the pins above give the harness each field
  // on its own, and the mailbox of either form below takes the structs whole
  mbx_pub_t          [MBX_N_IF_C-1:0] pub_w;       //! the publication block
  mbx_face_t         [MBX_N_IF_C-1:0] face_w;      //! the settings
  mbx_ctr_sys_req_t  [MBX_N_IF_C-1:0] ctr_req_w;   //! the CTR window: the open request
  mbx_ctr_sys_ans_t  [MBX_N_IF_C-1:0] ctr_ans_w;   //! ...and its answer
  mbx_amap_sys_req_t [MBX_N_IF_C-1:0] amap_req_w;  //! the AMAP window: the open request
  mbx_amap_sys_ans_t [MBX_N_IF_C-1:0] amap_ans_w;  //! ...and its answer
  mbx_edit_sys_req_t [MBX_N_IF_C-1:0] edit_req_w;  //! the EDIT window: the open request
  mbx_edit_sys_ans_t [MBX_N_IF_C-1:0] edit_ans_w;  //! ...and its answer
  mbx_gsi_sys_req_t  [MBX_N_IF_C-1:0] gsi_req_w;   //! the GSI window: the open request
  mbx_gsi_sys_ans_t  [MBX_N_IF_C-1:0] gsi_ans_w;   //! ...and its answer
  mbx_evt_sys_t      [MBX_N_IF_C-1:0] evt_w;       //! the events

  for (genvar i = 0; i < int'(MBX_N_IF_C); i++) begin : g_pins
    assign pub_da_gate_o[i]           = pub_w[i].da_gate;
    assign pub_licence_o[i]           = pub_w[i].licence;
    assign pub_idle_slope_bps_o[i]    = pub_w[i].idle_slope_bps;
    assign pub_dom_vid_o[i]           = pub_w[i].dom_vid;
    assign pub_dom_prio_o[i]          = pub_w[i].dom_prio;
    assign pub_dom_adopted_o[i]       = pub_w[i].dom_adopted;
    assign pub_talker_decl_o[i]       = pub_w[i].talker_decl;
    assign pub_src_sid_o[i]           = pub_w[i].src_sid;
    assign pub_bound_o[i]             = pub_w[i].bound;
    assign pub_sid_valid_o[i]         = pub_w[i].sid_valid;
    assign pub_started_o[i]           = pub_w[i].started;
    assign pub_sid_o[i]               = pub_w[i].sid;

    assign fw_entity_cur_config_o[i]  = face_w[i].cur_config;
    assign fw_entity_identify_o[i]    = face_w[i].identify;
    assign fw_clock_source_index_o[i] = face_w[i].clk_src_index;
    assign fw_aecp_lock_held_o[i]     = face_w[i].lock_held;
    assign fw_aecp_dyn_dirty_o[i]     = face_w[i].dyn_dirty;
    assign fw_restore_busy_o[i]       = face_w[i].restore.busy;
    assign fw_restore_done_o[i]       = face_w[i].restore.done;
    assign fw_restore_fail_o[i]       = face_w[i].restore.fail;
    assign fw_restore_blank_o[i]      = face_w[i].restore.blank;
    assign fw_restore_closed_o[i]     = face_w[i].restore.closed;
    assign fw_restore_rb_o[i]         = face_w[i].restore.rb;
    assign fw_restore_rs_cause_o[i]   = face_w[i].rs_cause;
    assign fw_restore_cause_o[i]      = face_w[i].restore_cause;
    assign fw_nvm_backed_o[i]         = face_w[i].nvm.backed;
    assign fw_nvm_alarm_o[i]          = face_w[i].nvm.alarm;
    assign fw_nvm_dirty_o[i]          = face_w[i].nvm.dirty;
    assign fw_nvm_stale_o[i]          = face_w[i].nvm.stale;
    assign fw_nvm_pend_o[i]           = face_w[i].nvm.pend;
    assign fw_nvm_img_valid_o[i]      = face_w[i].nvm.img_valid;
    assign fw_nvm_owed_o[i]           = face_w[i].nvm.owed;
    assign fw_nvm_verdict_o[i]        = face_w[i].nvm_verdict;
    assign fw_pt_offset_ns_o[i]       = face_w[i].pt_offset_ns;
    assign fw_pt_offset_v_o[i]        = face_w[i].pt_offset_v;
    assign fw_fmt_out_o[i]            = face_w[i].fmt_out;
    assign fw_fmt_out_v_o[i]          = face_w[i].fmt_out_v;
    assign fw_fmt_in_o[i]             = face_w[i].fmt_in;
    assign fw_fmt_in_v_o[i]           = face_w[i].fmt_in_v;

    assign ctr_req_o[i]               = ctr_req_w[i].req;
    assign ctr_tag_o[i]               = ctr_req_w[i].tag;
    assign ctr_type_o[i]              = ctr_req_w[i].q.desc_type;
    assign ctr_index_o[i]             = ctr_req_w[i].q.desc_index;
    assign ctr_word_o[i]              = ctr_req_w[i].q.word;
    assign ctr_ans_w[i]               = '{ans_p: ctr_ans_p_i[i], tag: ctr_ans_tag_i[i], data: ctr_ans_data_i[i]};

    assign amap_req_o[i]              = amap_req_w[i].req;
    assign amap_tag_o[i]              = amap_req_w[i].tag;
    assign amap_type_o[i]             = amap_req_w[i].q.desc_type;
    assign amap_index_o[i]            = amap_req_w[i].q.desc_index;
    assign amap_map_index_o[i]        = amap_req_w[i].q.map_index;
    assign amap_sel_o[i]              = amap_req_w[i].q.sel;
    assign amap_rec_o[i]              = amap_req_w[i].q.rec;
    assign amap_ans_w[i]              = '{ans_p: amap_ans_p_i[i], tag: amap_ans_tag_i[i], data: amap_ans_data_i[i]};

    assign edit_req_o[i]              = edit_req_w[i].req;
    assign edit_tag_o[i]              = edit_req_w[i].tag;
    assign edit_type_o[i]             = edit_req_w[i].q.desc_type;
    assign edit_index_o[i]            = edit_req_w[i].q.desc_index;
    assign edit_phase_o[i]            = edit_req_w[i].q.phase;
    assign edit_remove_o[i]           = edit_req_w[i].q.remove;
    assign edit_rec_o[i]              = edit_req_w[i].q.rec;
    assign edit_count_o[i]            = edit_req_w[i].q.count;
    assign edit_record_o[i]           = edit_req_w[i].q.record;
    assign edit_value_o[i]            = edit_req_w[i].q.value;
    assign edit_ans_w[i]              = '{ans_p: edit_ans_p_i[i], tag: edit_ans_tag_i[i], data: edit_ans_data_i[i]};

    assign gsi_req_o[i]               = gsi_req_w[i].req;
    assign gsi_tag_o[i]               = gsi_req_w[i].tag;
    assign gsi_type_o[i]              = gsi_req_w[i].q.desc_type;
    assign gsi_index_o[i]             = gsi_req_w[i].q.desc_index;
    assign gsi_kind_o[i]              = gsi_req_w[i].q.kind;
    assign gsi_sel_o[i]               = gsi_req_w[i].q.sel;
    assign gsi_ord_o[i]               = gsi_req_w[i].q.ord;
    assign gsi_prop_o[i]              = gsi_req_w[i].q.prop;
    assign gsi_ans_w[i]               = '{ans_p: gsi_ans_p_i[i], tag: gsi_ans_tag_i[i], data: gsi_ans_data_i[i]};

    assign evt_w[i] = '{
      ctr_chg_p: ctr_chg_p_i[i], ctr_chg_type: ctr_chg_type_i[i], ctr_chg_index: ctr_chg_index_i[i],
      avb_chg_p: avb_chg_p_i[i], asp_chg_p: asp_chg_p_i[i], amap_wr_p: amap_wr_p_i[i],
      link_up: link_up_i[i], gm_change_p: gm_change_p_i[i], gm_id: gm_id_i[i],
      gptp_domain: gptp_domain_i[i]
    };
  end : g_pins

  if (WRAP_P == 0) begin : g_bare
    logic                    host_req_w;
    logic                    host_we_w;
    logic [MBX_ADDR_W_C-1:0] host_addr_w;
    logic [31:0]             host_wdata_w;
    logic [3:0]              host_be_w;
    logic                    host_ack_w;
    logic [31:0]             host_rdata_w;

    if (HOST_P == 0) begin : g_wb
      KL_mbx_wb u_wb (
        .clk_i        (clk_i),
        .rst_n        (rst_n),
        .wb_cyc_i     (wb_cyc_i),
        .wb_stb_i     (wb_stb_i),
        .wb_we_i      (wb_we_i),
        .wb_adr_i     (wb_adr_i),
        .wb_dat_i     (wb_dat_i),
        .wb_sel_i     (wb_sel_i),
        .wb_ack_o     (wb_ack_o),
        .wb_dat_o     (wb_dat_o),
        .wb_err_o     (wb_err_o),
        .host_req_o   (host_req_w),
        .host_we_o    (host_we_w),
        .host_addr_o  (host_addr_w),
        .host_wdata_o (host_wdata_w),
        .host_be_o    (host_be_w),
        .host_ack_i   (host_ack_w),
        .host_rdata_i (host_rdata_w)
      );
      assign s_awready_o = 1'b0;
      assign s_wready_o  = 1'b0;
      assign s_bvalid_o  = 1'b0;
      assign s_bresp_o   = 2'b00;
      assign s_arready_o = 1'b0;
      assign s_rvalid_o  = 1'b0;
      assign s_rdata_o   = '0;
      assign s_rresp_o   = 2'b00;
      logic unused_axil_w;
      assign unused_axil_w = ^{s_awvalid_i, s_awaddr_i, s_wvalid_i, s_wdata_i, s_wstrb_i, s_bready_i,
                               s_arvalid_i, s_araddr_i, s_rready_i};
    end : g_wb
    else begin : g_axil
      KL_mbx_axil u_axil (
        .clk_i        (clk_i),
        .rst_n        (rst_n),
        .s_awvalid_i  (s_awvalid_i),
        .s_awready_o  (s_awready_o),
        .s_awaddr_i   (s_awaddr_i),
        .s_wvalid_i   (s_wvalid_i),
        .s_wready_o   (s_wready_o),
        .s_wdata_i    (s_wdata_i),
        .s_wstrb_i    (s_wstrb_i),
        .s_bvalid_o   (s_bvalid_o),
        .s_bready_i   (s_bready_i),
        .s_bresp_o    (s_bresp_o),
        .s_arvalid_i  (s_arvalid_i),
        .s_arready_o  (s_arready_o),
        .s_araddr_i   (s_araddr_i),
        .s_rvalid_o   (s_rvalid_o),
        .s_rready_i   (s_rready_i),
        .s_rdata_o    (s_rdata_o),
        .s_rresp_o    (s_rresp_o),
        .host_req_o   (host_req_w),
        .host_we_o    (host_we_w),
        .host_addr_o  (host_addr_w),
        .host_wdata_o (host_wdata_w),
        .host_be_o    (host_be_w),
        .host_ack_i   (host_ack_w),
        .host_rdata_i (host_rdata_w)
      );
      assign wb_ack_o = 1'b0;
      assign wb_dat_o = '0;
      assign wb_err_o = 1'b0;
      logic unused_wb_w;
      assign unused_wb_w = ^{wb_cyc_i, wb_stb_i, wb_we_i, wb_adr_i, wb_dat_i, wb_sel_i};
    end : g_axil

    logic                    mbx_we_w;
    logic [MBX_ADDR_W_C-1:0] mbx_addr_w;
    logic [31:0]             mbx_wdata_w;
    logic [3:0]              mbx_be_w;
    if (BENCH_P != 0) begin : g_bench
      // the request in its own cycle, the bench's noise in every other
      assign mbx_we_w    = host_req_w ? host_we_w : noise_ctl_i[4];
      assign mbx_addr_w  = host_req_w ? host_addr_w : noise_addr_i;
      assign mbx_wdata_w = host_req_w ? host_wdata_w : noise_data_i;
      assign mbx_be_w    = host_req_w ? host_be_w : noise_ctl_i[3:0];
      // the receive side as KL_mbx sees it: the ring write port its rings take,
      // and the heads and tails its registers read
      assign probe_rx_head_o  = u_mbx.rx_head_w;
      assign probe_rx_tail_o  = u_mbx.rx_tail_w;
      assign probe_rxw_en_o   = u_mbx.rxw_en_w;
      assign probe_rxw_ch_o   = u_mbx.rxw_ch_w;
      assign probe_rxw_addr_o = u_mbx.rxw_addr_w;
      assign probe_rxw_data_o = u_mbx.rxw_data_w;
      assign probe_rx_vrd_o   = {u_mbx.u_rx.verdict_acts_w, u_mbx.u_rx.take_verdict_w};
      // the read multiplexer's selects in the cycle it is sampled (rd_q_r)
      assign probe_rd_sel_o   = {u_mbx.rd_q_r && !$onehot0(u_mbx.rd_hit_w), u_mbx.rd_q_r && |u_mbx.rd_hit_w,
                                 u_mbx.rd_q_r};
      assign probe_host_req_o = host_req_w;
      assign probe_evt_wr_o      = u_mbx.evw_en_w;
      assign probe_evt_addr_o    = u_mbx.evw_addr_w;
      assign probe_evt_data_o    = u_mbx.evw_data_w;
      assign probe_evt_head_o    = u_mbx.evt_head_w;
      assign probe_evt_tail_o    = u_mbx.u_evt.evt_tail_words_i;
      assign probe_evt_tick_en_o = u_mbx.u_evt.tick_en_i;
      assign probe_evt_tmr_cmd_o = u_mbx.tmr_cmd_p_w;
      assign probe_tx_head_o     = u_mbx.tx_head_w;
      // the held records (#917): a channel holds one only while its bucket is empty
      always_comb begin : hold_probe
        probe_rx_hold_o = '0;
        for (int c = 0; c < int'(MBX_N_CH_C); c++) begin
          if (u_mbx.u_rx.held_r[c]) probe_rx_hold_o[0] = 1'b1;
          if (u_mbx.u_rx.held_r[c] && u_mbx.u_rx.tokens_r[c] != 8'd0) probe_rx_hold_o[1] = 1'b1;
        end
      end : hold_probe
    end : g_bench
    else begin : g_soc
      assign mbx_we_w         = host_we_w;
      assign mbx_addr_w       = host_addr_w;
      assign mbx_wdata_w      = host_wdata_w;
      assign mbx_be_w         = host_be_w;
      assign probe_rx_head_o  = '0;
      assign probe_rx_tail_o  = '0;
      assign probe_rxw_en_o   = 1'b0;
      assign probe_rxw_ch_o   = '0;
      assign probe_rxw_addr_o = '0;
      assign probe_rxw_data_o = '0;
      assign probe_rx_vrd_o   = '0;
      assign probe_rd_sel_o   = '0;
      assign probe_rx_hold_o  = '0;
      assign probe_host_req_o = 1'b0;
      assign probe_evt_wr_o      = 1'b0;
      assign probe_evt_addr_o    = '0;
      assign probe_evt_data_o    = '0;
      assign probe_evt_head_o    = '0;
      assign probe_evt_tail_o    = '0;
      assign probe_evt_tick_en_o = 1'b0;
      assign probe_evt_tmr_cmd_o = 1'b0;
      assign probe_tx_head_o     = '0;
      logic unused_noise_w;
      assign unused_noise_w = ^{noise_addr_i, noise_data_i, noise_ctl_i};
    end : g_soc

    KL_mbx #(.SOURCES_P(SOURCES_P), .SINKS_P(SINKS_P)) u_mbx (
      .clk_i         (clk_i),
      .rst_n         (rst_n),
      .host_req_i    (host_req_w),
      .host_we_i     (mbx_we_w),
      .host_addr_i   (mbx_addr_w),
      .host_wdata_i  (mbx_wdata_w),
      .host_be_i     (mbx_be_w),
      .host_ack_o    (host_ack_w),
      .host_rdata_o  (host_rdata_w),
      .irq_o         (irq_o),
      .ms_tick_p_i   (ms_tick_p_i),
      .rx_valid_i    (rx_valid_i),
      .rx_ready_o    (rx_ready_o),
      .rx_data_i     (rx_data_i),
      .rx_last_i     (rx_last_i),
      .rx_if_i       (rx_if_i),
      .tx_valid_o    (tx_valid_o),
      .tx_ready_i    (tx_ready_i),
      .tx_data_o     (tx_data_o),
      .tx_last_o     (tx_last_o),
      .tx_if_o       (tx_if_o),
      .tx_ch_o       (tx_ch_o),
      .pub_o         (pub_w),
      .fw_send_o     (fw_send_o),
      .fw_ack_p_i    (fw_ack_p_i),
      .fw_ctrl_ready_o(fw_ctrl_ready_o),
      .face_o        (face_w),
      .ctr_req_o     (ctr_req_w),
      .ctr_ans_i     (ctr_ans_w),
      .amap_req_o    (amap_req_w),
      .amap_ans_i    (amap_ans_w),
      .edit_req_o    (edit_req_w),
      .edit_ans_i    (edit_ans_w),
      .gsi_req_o     (gsi_req_w),
      .gsi_ans_i     (gsi_ans_w),
      .evt_i         (evt_w)
    );
  end : g_bare
  else begin : g_wrap
    logic [29:0] win_adr_w;     //! the Wishbone word address in the window
    logic [31:0] win_awaddr_w;  //! the AXI4-Lite write byte address in the window
    logic [31:0] win_araddr_w;  //! the AXI4-Lite read byte address in the window
    tb_chi_mbx_window #(.HOST_P(HOST_P)) u_window (
      .wb_adr_i, .s_awaddr_i, .s_araddr_i,
      .wb_adr_o(win_adr_w), .s_awaddr_o(win_awaddr_w), .s_araddr_o(win_araddr_w));

    // The CSR master, the mover's memory port and the PHY pins are not this bench's: the chi suite grades them.
    /* verilator lint_off PINCONNECTEMPTY */
    KL_chi_top #(
      .BUS_P(HOST_P), .DMA_P(WRAP_DMA_P != 0),  // tb_chi_mbx_window checks HOST_P is the CHI_HOST.BUS value
      .MBX_SOURCES_P(SOURCES_P), .MBX_SINKS_P(SINKS_P)
    ) u_chi (
      .clk_i, .rst_n,
      .wb_cyc_i, .wb_stb_i, .wb_we_i, .wb_adr_i(win_adr_w), .wb_dat_i, .wb_sel_i, .wb_ack_o, .wb_dat_o, .wb_err_o,
      .s_awvalid_i, .s_awready_o, .s_awaddr_i(win_awaddr_w), .s_wvalid_i, .s_wready_o, .s_wdata_i, .s_wstrb_i,
      .s_bvalid_o, .s_bready_i, .s_bresp_o, .s_arvalid_i, .s_arready_o, .s_araddr_i(win_araddr_w),
      .s_rvalid_o, .s_rready_i, .s_rdata_o, .s_rresp_o,
      .m_csr_awvalid_o(), .m_csr_awready_i(1'b0), .m_csr_awaddr_o(), .m_csr_awprot_o(), .m_csr_wvalid_o(),
      .m_csr_wready_i(1'b0), .m_csr_wdata_o(), .m_csr_wstrb_o(), .m_csr_bvalid_i(1'b0), .m_csr_bready_o(),
      .m_csr_bresp_i(2'b00), .m_csr_arvalid_o(), .m_csr_arready_i(1'b0), .m_csr_araddr_o(), .m_csr_arprot_o(),
      .m_csr_rvalid_i(1'b0), .m_csr_rready_o(), .m_csr_rdata_i(32'h0), .m_csr_rresp_i(2'b00), .csr_irq_i(1'b0),
      .mover_cfg_i(32'h0), .mover_mem_i(32'h0), .mover_cmd_i(32'h0), .mover_start_p_i(1'b0), .mover_busy_o(),
      .mover_err_o(),
      .dma_awvalid_o(), .dma_awready_i(1'b0), .dma_awid_o(), .dma_awaddr_o(), .dma_awlen_o(), .dma_awsize_o(),
      .dma_awburst_o(), .dma_awlock_o(), .dma_awcache_o(), .dma_awprot_o(), .dma_awqos_o(), .dma_wvalid_o(),
      .dma_wready_i(1'b0), .dma_wdata_o(), .dma_wstrb_o(), .dma_wlast_o(), .dma_bvalid_i(1'b0), .dma_bready_o(),
      .dma_bid_i(4'h0), .dma_bresp_i(2'b00), .dma_arvalid_o(), .dma_arready_i(1'b0), .dma_arid_o(),
      .dma_araddr_o(), .dma_arlen_o(), .dma_arsize_o(), .dma_arburst_o(), .dma_arlock_o(), .dma_arcache_o(),
      .dma_arprot_o(), .dma_arqos_o(), .dma_rvalid_i(1'b0), .dma_rready_o(), .dma_rid_i(4'h0),
      .dma_rdata_i(32'h0), .dma_rresp_i(2'b00), .dma_rlast_i(1'b0),
      .ms_tick_p_i, .irq_o(), .reload_p_o(), .phy_mdc_o(), .phy_mdio_o(), .phy_mdio_oe_o(), .phy_mdio_i(1'b0),
      .phy_rst_o(), .phy_int_i(1'b0),
      .rx_valid_i, .rx_ready_o, .rx_data_i, .rx_last_i,
      .rx_if_i, .tx_valid_o, .tx_ready_i, .tx_data_o, .tx_last_o, .tx_if_o, .tx_ch_o,
      .pub_o(pub_w), .fw_send_o, .fw_ack_p_i, .fw_ctrl_ready_o, .face_o(face_w),
      .ctr_req_o(ctr_req_w), .ctr_ans_i(ctr_ans_w), .amap_req_o(amap_req_w), .amap_ans_i(amap_ans_w),
      .edit_req_o(edit_req_w), .edit_ans_i(edit_ans_w), .gsi_req_o(gsi_req_w), .gsi_ans_i(gsi_ans_w), .evt_i(evt_w)
    );
    /* verilator lint_on PINCONNECTEMPTY */

    // the mailbox's own interrupt line, as the bare forms give it (see the description)
    assign irq_o = u_chi.u_mbx.irq_o;

    // the bare forms' probes (g_bench), read from the mailbox inside the wrapper
    assign probe_rx_head_o  = u_chi.u_mbx.rx_head_w;
    assign probe_rx_tail_o  = u_chi.u_mbx.rx_tail_w;
    assign probe_rxw_en_o   = u_chi.u_mbx.rxw_en_w;
    assign probe_rxw_ch_o   = u_chi.u_mbx.rxw_ch_w;
    assign probe_rxw_addr_o = u_chi.u_mbx.rxw_addr_w;
    assign probe_rxw_data_o = u_chi.u_mbx.rxw_data_w;
    assign probe_rx_vrd_o   = {u_chi.u_mbx.u_rx.verdict_acts_w, u_chi.u_mbx.u_rx.take_verdict_w};
    assign probe_rd_sel_o   = {u_chi.u_mbx.rd_q_r && !$onehot0(u_chi.u_mbx.rd_hit_w),
                               u_chi.u_mbx.rd_q_r && |u_chi.u_mbx.rd_hit_w, u_chi.u_mbx.rd_q_r};
    assign probe_host_req_o = u_chi.u_mbx.host_req_i;
    assign probe_evt_wr_o      = u_chi.u_mbx.evw_en_w;
    assign probe_evt_addr_o    = u_chi.u_mbx.evw_addr_w;
    assign probe_evt_data_o    = u_chi.u_mbx.evw_data_w;
    assign probe_evt_head_o    = u_chi.u_mbx.evt_head_w;
    assign probe_evt_tail_o    = u_chi.u_mbx.u_evt.evt_tail_words_i;
    assign probe_evt_tick_en_o = u_chi.u_mbx.u_evt.tick_en_i;
    assign probe_evt_tmr_cmd_o = u_chi.u_mbx.tmr_cmd_p_w;
    assign probe_tx_head_o     = u_chi.u_mbx.tx_head_w;
    always_comb begin : hold_probe
      probe_rx_hold_o = '0;
      for (int c = 0; c < int'(MBX_N_CH_C); c++) begin
        if (u_chi.u_mbx.u_rx.held_r[c]) probe_rx_hold_o[0] = 1'b1;
        if (u_chi.u_mbx.u_rx.held_r[c] && u_chi.u_mbx.u_rx.tokens_r[c] != 8'd0) probe_rx_hold_o[1] = 1'b1;
      end
    end : hold_probe

    logic unused_wrap_w;  //! the noise: the host port it would ride is inside the wrapper
    assign unused_wrap_w = ^{noise_addr_i, noise_data_i, noise_ctl_i};
  end : g_wrap

endmodule : tb_mbx_top

`default_nettype wire
