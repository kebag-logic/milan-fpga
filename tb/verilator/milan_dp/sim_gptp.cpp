// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// The GPTP_PLANE_EN_P=1 elaboration smoke (issue #114): the option-ON
// datapath builds, and the plane's boot Pdelay_Req emerges at the REAL
// MAC boundary through the real merge chain (gptp_ctl_mux -> adp_tx_mux)
// with NOTHING driven but clocks and resets -- the plane's own timer
// cadence is the stimulus. It then plays one peer through the real wide
// RX tap, establishes a nonzero committed publication bank, and grades
// that bank byte-exactly in GET_AVB_INFO / GET_AS_PATH responses at the
// real MAC boundary. A selected Sync then proves CLOCK_DOMAIN lock/unlock,
// descriptor-specific GET_COUNTERS dirty notifications, and the shared AAF /
// CRF tu wire. The donor's own suites remain the deep state-machine oracle;
// THIS leg pins every integration seam in the real datapath.
//
// MILAN_CLK_FREQ_HZ=2 MHz for this leg so the 1200 ms boot cadence
// fires within a runnable window; the ucode hex is generated for the
// same clock (see the Makefile rule).

#include <cstdint>
#include <cstdio>
#include <cstring>
#include <cstdlib>
#include <algorithm>
#include <filesystem>
#include <string>
#include <vector>
#include <unistd.h>
#include <verilated.h>
#include "../../common/verilator_harness.hpp"
#include "../../common/gptp_tx_flags.hpp"
#include "../../common/gptp_launch_observer.hpp"
#include "Vmilan_datapath.h"
#include "Vmilan_datapath___024root.h"

#ifndef PP_MS_CYC_TB
#error "Makefile must couple PP_MS_CYC_TB to GPP_TIM_DIV_MS_P"
#endif

constexpr uint64_t PEER_CID = 0x0080E1FFFE112233ull;
constexpr uint64_t GMID = 0x00AACCFFFE010203ull;
constexpr uint64_t GMID_EMPTY = 0x00AACCFFFE010204ull;
constexpr uint64_t PATH_B1 = 0x001122FFFE000011ull;
constexpr uint64_t PATH_B2 = 0x001122FFFE000022ull;
constexpr uint64_t PATH_B2_NEW = 0x445566FFFE000033ull;
constexpr uint64_t PATH_B3 = 0x001122FFFE000044ull;
constexpr uint64_t PATH_B4 = 0x001122FFFE000055ull;
constexpr uint64_t PATH_B5 = 0x001122FFFE000066ull;
constexpr uint64_t PATH_B6 = 0x001122FFFE000077ull;
//! thisClock of this leg's gptp_ucode.hex (the generator's default MAC
//! 02:A1:B2:C3:D4:E5). IEEE 802.1AS-2011 10.3.10.2.1 d): a slave port's
//! pathTrace is the received pathSequence with thisClock appended.
constexpr uint64_t THIS_CLOCK = 0x02A1B2FFFEC3D4E5ull;
constexpr uint32_t PEER_CQ = 0xF8FE436A;

//! The clockAccuracy of this leg's image (#843, 802.1AS-2011 8.6.2.3). The
//! Makefile generates the image from a config through the builder's own
//! generator options (gen_gptp_leg_ucode.py) and states the value that
//! config's board decided here, so a builder that drops or rewrites the
//! config's clock_accuracy fails on the wire. The #error refuses a build
//! that forgot it.
#ifndef GPTP_CLOCK_ACCURACY_TB
#error "Makefile must pass GPTP_CLOCK_ACCURACY_TB, the leg config's clockAccuracy"
#endif
constexpr unsigned kClockAccuracy = GPTP_CLOCK_ACCURACY_TB;

//! Fabric cycles in one PROCESSOR millisecond. The Makefile derives it from
//! the same variable that sets -GPP_TIM_DIV_MS_P, so the two cannot drift;
//! the #error above refuses a build that forgot to pass it.
constexpr uint64_t kPpMsCyc = PP_MS_CYC_TB;

//! THE BOARD LATENCY CORRECTIONS THIS ELABORATION CARRIES (issue #358),
//! nanoseconds. The Makefile sets each -D from the same variable that sets
//! the matching -G, so the harness's expectation and the gateware's constant
//! are one number. The default build carries zeros and therefore requires
//! the UNCORRECTED stamps, bit for bit; the `gptp-lat` leg carries non-zero,
//! unequal values and requires exactly those shifts.
#ifndef GPTP_LAT_ING_TB
#define GPTP_LAT_ING_TB 0
#endif
#ifndef GPTP_LAT_EGR_TB
#define GPTP_LAT_EGR_TB 0
#endif
constexpr int64_t kLatIngNs = GPTP_LAT_ING_TB;
constexpr int64_t kLatEgrNs = GPTP_LAT_EGR_TB;

//! Nanoseconds the PHC advances per fabric cycle in THIS leg. The recipe
//! programs the counter at the product's 8 ns tick (-GGPTP_PHC_TICK_NS_P=8
//! and the PTP_INCR write below) even though the fabric clock is
//! compressed, so a nanosecond figure divided by this is a cycle count.
constexpr int64_t kPhcTickNs = 8;

//! THE PROVED DIGITAL RECEIVE DISTANCE (issue #358 decision D2), in
//! nanoseconds of this leg's PHC, from the first receive beat accepted at
//! `s_axis_mac_rx_*` - the datapath's own MAC boundary - to the instant the
//! plane samples the arrival stamp. It is ZERO because `rx_mac_filter` is a
//! combinational pass (`assign m_tvalid = s_tvalid & pass_now`) and
//! `KL_gptp_shadow` latches `phc_ns_i` on the same edge that accepts the
//! beat: inside `milan_datapath` nothing stands between the MAC boundary and
//! the stamp point.
//!
//! IT IS PINNED HERE AS A RATCHET, not as a comment. A later pipeline change
//! that inserts one register between that boundary and the tap moves this by
//! a whole tick and fails the named check below, which is what forces the
//! board constants to be measured again instead of silently inheriting a
//! distance that no longer holds.
//!
//! WHAT IT DOES NOT COVER, and this is the reason the split carries an open
//! bound: the receive path from the GMII pins to that MAC boundary is inside
//! the LiteEth chain, which this repository converts for TRANSMIT only
//! (`sw/litex/gen_mac_tx_model.py`) and therefore cannot count here. That
//! distance is digital and it is real; it lands in the unproved remainder
//! together with the PHY, and docs/design/GPTP_PLANE.md says so.
constexpr int64_t kRxStampLagNs = 0;

namespace {

//! The whole option-ON gPTP plane leg: the model's memory faces, the peer
//! model, the frame log and the counted verdicts in one scope rather than at
//! file scope (I.2).
class GptpPlaneHarness {
 public:
  int run();

 private:
  int checks = 0;
  int fails = 0;
  void expect(const char *what, uint64_t got, uint64_t exp) {
    checks++;
    if (got != exp) {
      fails++;
      printf("FAIL %-30s got %016llx exp %016llx\n", what,
             static_cast<unsigned long long>(got), static_cast<unsigned long long>(exp));
    }
  }

  struct Frame {
    std::vector<uint8_t> b;
    void u8(uint8_t v) { b.push_back(v); }
    void u16(uint16_t v) { u8(v >> 8); u8(v & 0xFF); }
    void u32(uint32_t v) { u16(v >> 16); u16(v & 0xFFFF); }
    void u48(uint64_t v) { u16((v >> 32) & 0xFFFF); u32(v & 0xFFFFFFFF); }
    void u64(uint64_t v) { u32(v >> 32); u32(v & 0xFFFFFFFF); }
    void ts(uint64_t ns) { u48(ns / 1000000000ull); u32(ns % 1000000000ull); }
  };

  Frame ptp(uint8_t mtype, uint16_t seq, uint64_t corr,
                   uint16_t flags, uint16_t body_len,
                   uint64_t src = PEER_CID) {
    Frame f;
    f.u48(0x0180C200000Eull);
    f.u48(0x0080E1112233ull);
    f.u16(0x88F7);
    f.u8(0x10 | mtype); f.u8(0x02);
    f.u16(34 + body_len);
    f.u8(0); f.u8(0);
    f.u16(flags);
    f.u64(corr);
    f.u32(0);
    f.u64(src); f.u16(1);
    f.u16(seq);
    f.u8(0x05); f.u8(0x7F);
    return f;
  }

  //! The shortest legal 802.1AS Follow_Up includes the 32-byte organization
  //! extension TLV after preciseOriginTimestamp. The selected peer's one Sync
  //! pair is enough for the engine to publish sync-ok; omitting the TLV would
  //! exercise only the parser's malformed-frame rejection.
  Frame follow_up(uint16_t seq, uint64_t origin_ns) {
    Frame f = ptp(0x8, seq, 0, 0x0008, 42);
    f.ts(origin_ns);
    f.u16(0x0003); f.u16(28);
    f.u8(0x00); f.u8(0x80); f.u8(0xC2);
    f.u8(0x00); f.u8(0x00); f.u8(0x01);
    f.u32(0);
    f.u16(0);
    f.u64(0); f.u32(0);
    f.u32(0);
    return f;
  }

  // The protocol processor assembles every AECP response through this memory
  // face. Model one ordered, always-answering store; the gPTP commands do not
  // touch descriptor memory.
  static constexpr uint32_t RESP_BASE = 0x20100000u;
  static constexpr uint32_t RESP_BYTES = 592u;
  uint8_t rmem[RESP_BYTES];
  bool rm_busy = false;
  bool rm_wpend = false;
  uint32_t rm_cur = 0;
  uint32_t rm_waddr = 0;
  uint32_t rm_wstrb = 0;
  uint64_t rm_wdata = 0;
  int rm_left = 0;

  uint64_t rmem_beat(uint32_t addr) {
    uint64_t v = 0;
    for (int i = 0; i < 8; i++) {
      const uint32_t off = addr - RESP_BASE + static_cast<uint32_t>(i);
      v = (v << 8) | static_cast<uint64_t>((off < RESP_BYTES) ? rmem[off] : 0);
    }
    return v;
  }

  void rmem_drive(Vmilan_datapath *dut) {
    dut->i_resp_mem_req_ready = rm_busy ? 0 : 1;
    dut->i_resp_mem_rsp_valid = rm_busy ? 1 : 0;
    dut->i_resp_mem_rsp_data = rm_busy ? rmem_beat(rm_cur) : 0;
    dut->i_resp_mem_rsp_last = (rm_busy && rm_left == 1) ? 1 : 0;
    dut->i_resp_mem_rsp_err = 0;
    dut->i_resp_mem_wr_ready = rm_wpend ? 0 : 1;
    dut->i_resp_mem_wr_done = rm_wpend ? 1 : 0;
    dut->i_resp_mem_wr_err = 0;
  }

  void rmem_edge(Vmilan_datapath *dut) {
    if (!rm_busy) {
      if (dut->o_resp_mem_req_valid && dut->i_resp_mem_req_ready) {
        rm_cur = dut->o_resp_mem_req_addr;
        rm_left = static_cast<int>(dut->o_resp_mem_req_beats);
        rm_busy = rm_left > 0;
      }
    } else if (dut->o_resp_mem_rsp_ready) {
      rm_cur += 8;
      if (--rm_left <= 0) rm_busy = false;
    }
    if (rm_wpend) {
      for (int i = 0; i < 8; i++) {
        if (rm_wstrb & (1u << i)) {
          const uint32_t off = rm_waddr - RESP_BASE + static_cast<uint32_t>(i);
          if (off < RESP_BYTES)
            rmem[off] = static_cast<uint8_t>(rm_wdata >> (56 - 8 * i));
        }
      }
      rm_wpend = false;
    } else if (dut->o_resp_mem_wr_valid && dut->i_resp_mem_wr_ready) {
      rm_waddr = dut->o_resp_mem_wr_addr;
      rm_wdata = dut->o_resp_mem_wr_data;
      rm_wstrb = dut->o_resp_mem_wr_strb;
      rm_wpend = true;
    }
  }

  static constexpr uint32_t DESC_BASE = 0x20000000u;
  std::vector<uint8_t> desc_img;
  bool dm_busy = false;
  uint32_t dm_cur = 0;
  int dm_left = 0;
  int dm_wait = 0;
  int dm_run = 0;

  struct AemiTemps {
    std::string outdir;
    std::string image;
    std::string log;
    bool keep_log = false;
    ~AemiTemps() {
      std::error_code ec;
      std::filesystem::remove_all(outdir, ec);
      std::filesystem::remove(image, ec);
      if (!keep_log) std::filesystem::remove(log, ec);
    }
    bool fail(const char *step) {
      keep_log = true;
      fprintf(stderr, "shipping AEM %s failed; log retained at %s\n",
              step, log.c_str());
      return false;
    }
  };

  bool load_shipping_aemi() {
    const int pid = static_cast<int>(getpid());
    const std::string tmp = std::filesystem::temp_directory_path().string();
    AemiTemps files{
        tmp + "/milan_gptp_bld_" + std::to_string(pid),
        tmp + "/milan_gptp_aemi_" + std::to_string(pid) + ".bin",
        tmp + "/milan_gptp_aemi_" + std::to_string(pid) + ".log"};
    char overlay[512];
    char cmd[1536];
    snprintf(cmd, sizeof cmd,
             "python3 ../../../sw/builder/endstation_builder.py "
             "../../../configs/endstation_ax7101_1x1_tdm8.yaml -o %s "
             "> %s 2>&1", files.outdir.c_str(), files.log.c_str());
    if (system(cmd) != 0) return files.fail("builder");
    snprintf(overlay, sizeof overlay,
             "%s/endstation_ax7101_1x1_tdm8/aem_overlay.json",
             files.outdir.c_str());
    snprintf(cmd, sizeof cmd,
             "python3 ../../../avdecc/gen_aemi_image.py --overlay %s "
             "--line-bytes 576 -o %s >> %s 2>&1", overlay,
             files.image.c_str(), files.log.c_str());
    if (system(cmd) != 0) return files.fail("image generation");
    FILE *fp = fopen(files.image.c_str(), "rb");
    if (!fp) return files.fail("image read");
    desc_img.clear();
    uint8_t buf[4096];
    for (;;) {
      const size_t n = fread(buf, 1, sizeof buf, fp);
      desc_img.insert(desc_img.end(), buf, buf + n);
      if (n < sizeof buf) break;
    }
    fclose(fp);
    if (desc_img.empty()) return files.fail("image read (empty)");
    return true;
  }

  uint64_t desc_beat(uint32_t addr) {
    uint64_t v = 0;
    for (int i = 0; i < 8; i++) {
      const uint32_t off = addr - DESC_BASE + static_cast<uint32_t>(i);
      v = (v << 8) | static_cast<uint64_t>((off < desc_img.size()) ? desc_img[off] : 0);
    }
    return v;
  }

  void dmem_drive(Vmilan_datapath *dut) {
    const bool beat = dm_busy && dm_wait == 0;
    dut->i_desc_mem_req_ready = dm_busy ? 0 : 1;
    dut->i_desc_mem_rsp_valid = beat ? 1 : 0;
    dut->i_desc_mem_rsp_data = beat ? desc_beat(dm_cur) : 0;
    dut->i_desc_mem_rsp_last = (beat && dm_left == 1) ? 1 : 0;
    dut->i_desc_mem_rsp_err = 0;
  }

  void dmem_edge(Vmilan_datapath *dut) {
    if (!dm_busy) {
      if (dut->o_desc_mem_req_valid && dut->i_desc_mem_req_ready) {
        dm_cur = dut->o_desc_mem_req_addr;
        dm_left = static_cast<int>(dut->o_desc_mem_req_beats);
        dm_busy = dm_left > 0;
        dm_wait = 12;                 // a real, non-zero first-beat latency
        dm_run = 0;
      }
    } else if (dm_wait > 0) {
      dm_wait--;
    } else if (dut->o_desc_mem_rsp_ready) {
      dm_cur += 8;
      if (--dm_left <= 0) dm_busy = false;
      else if (++dm_run == 4) { dm_run = 0; dm_wait = 1; }
    }
  }

  std::vector<std::vector<uint8_t>> tx_frames;
  std::vector<uint64_t> tx_sof_ns;
  std::vector<uint8_t> tx_cur;
  bool tx_open = false;
  uint64_t sim_cyc = 0;
  //! THE MAC THIS LEG STANDS IN FOR (#360). There is no MAC behind
  //! `m_axis_mac_tx_*` here, so this harness is the launch observer: it
  //! reports each gPTP frame it accepted and answers the plane's seal.
  //! Without it the plane never discharges its boot fence and transmits
  //! nothing at all. This leg programs the PHC at 8 ns per fabric cycle
  //! (PTP_INCR below) and the plane is told the same tick, so the launch
  //! this model reports and the one the plane reconstructs are one number.
  milan::tb::GptpLaunchObserver observer{8};
  bool pp_ctr_avb_seen = false;
  bool pp_ctr_ckd_seen = false;
  //! While set, every clock clears the info server's first match stage, so
  //! the processor HOLDs the GSI beat it presents inside its bounded gather
  //! wait (4096 cycles) and resumes when this is cleared.
  bool hold_gsi_beat = false;
  //! the last cycle a GET_AS_PATH path-entry request was presented
  uint64_t asp_entry_cyc = 0;

  //! The PHC THIS CYCLE, read where the plane reads it, so the launch this
  //! harness reports carries no assumption about the counter's rate. The
  //! plane reads `timestamp_out`, which is the integer-nanosecond field of
  //! the counter's own accumulator (`timestamp_counter.sv`: `assign
  //! timestamp_out = acc[ACC_WIDTH-1 -: COUNTER_WIDTH]`); the wire itself is
  //! inlined away in this elaboration, so the harness reads the accumulator
  //! and takes the same field.
  static uint64_t phc_ns(Vmilan_datapath *dut) {
    const auto &acc = dut->rootp->milan_datapath__DOT__ts_counter__DOT__acc;
    return (static_cast<uint64_t>(acc[2]) << 40)
         | (static_cast<uint64_t>(acc[1]) << 8)
         | (acc[0] >> 24);
  }

  struct CycleFires {
    bool rx = false;
    bool axi_wr = false;
    bool axi_b = false;
    bool axi_ar = false;
    bool axi_r = false;
    uint32_t axi_rdata = 0;
    //! The PHC this cycle, read at the SAME point the plane's flops sample
    //! it (issue #358). A harness that grades an arrival stamp has to hold
    //! the arrival instant in the stamp's own time base, and reading it
    //! after the edge would be one tick late on every frame.
    uint64_t phc = 0;
    uint64_t cyc = 0;
  };

  CycleFires tick(Vmilan_datapath *dut) {
    dut->axis_clk = 0; dut->gtx_clk = 0;
    dut->clk_audio_i = 0; dut->clk_tdm_i = 0;
    rmem_drive(dut); dmem_drive(dut); dut->eval();
    observe_trunk_wires();
    CycleFires fire;
    fire.rx = dut->s_axis_mac_rx_tvalid && dut->s_axis_mac_rx_tready;
    fire.axi_wr = dut->s_axi_awvalid && dut->s_axi_awready
               && dut->s_axi_wvalid && dut->s_axi_wready;
    fire.axi_b = dut->s_axi_bvalid && dut->s_axi_bready;
    fire.axi_ar = dut->s_axi_arvalid && dut->s_axi_arready;
    fire.axi_r = dut->s_axi_rvalid && dut->s_axi_rready;
    fire.axi_rdata = dut->s_axi_rdata;
    fire.phc = phc_ns(dut);
    fire.cyc = sim_cyc;
    if (dut->m_axis_mac_tx_tvalid && dut->m_axis_mac_tx_tready) {
      if (!tx_open) {
        tx_sof_ns.push_back(sim_cyc * 8);
        tx_open = true;
      }
      const uint64_t d = dut->m_axis_mac_tx_tdata;
      for (int i = 0; i < 8; i++)
        if ((dut->m_axis_mac_tx_tkeep >> i) & 1)
          tx_cur.push_back((d >> (8 * i)) & 0xFF);
      if (dut->m_axis_mac_tx_tlast) {
        observer.offer(tx_cur, sim_cyc);
        tx_frames.push_back(tx_cur);
        tx_cur.clear();
        tx_open = false;
      }
    }
    observer.edge(dut, sim_cyc, phc_ns(dut));
    if (dut->rootp->milan_datapath__DOT__pp_ctr_evt_valid_w) {
      const unsigned type =
          dut->rootp->milan_datapath__DOT__pp_ctr_evt_type_w;
      const unsigned index =
          dut->rootp->milan_datapath__DOT__pp_ctr_evt_index_w;
      if (type == 0x0009 && index == 0) pp_ctr_avb_seen = true;
      if (type == 0x0024 && index == 0) pp_ctr_ckd_seen = true;
    }
    rmem_edge(dut); dmem_edge(dut);
    dut->axis_clk = 1; dut->gtx_clk = 1;
    dut->clk_audio_i = 1; dut->clk_tdm_i = 1; dut->eval();
    if (dut->rootp->milan_datapath__DOT__u_stream_query__DOT__asp_resp_entry_w)
      asp_entry_cyc = sim_cyc;
    if (hold_gsi_beat) dut->rootp->milan_datapath__DOT__u_stream_query__DOT__gsi_srv1_r = 0;
    sim_cyc++;
    return fire;
  }

  void axi_write(Vmilan_datapath *dut, uint16_t addr, uint32_t data) {
    dut->s_axi_awaddr = addr; dut->s_axi_awvalid = 1;
    dut->s_axi_wdata = data; dut->s_axi_wstrb = 0xF; dut->s_axi_wvalid = 1;
    dut->s_axi_bready = 1;
    for (int n = 0; n < 2048; n++) {
      if (tick(dut).axi_wr) break;
    }
    dut->s_axi_awvalid = 0; dut->s_axi_wvalid = 0;
    for (int n = 0; n < 2048; n++) {
      if (tick(dut).axi_b) break;
    }
    dut->s_axi_bready = 0;
  }

  uint32_t axi_read(Vmilan_datapath *dut, uint16_t addr) {
    dut->s_axi_araddr = addr; dut->s_axi_arvalid = 1; dut->s_axi_rready = 1;
    for (int n = 0; n < 2048; n++) {
      if (tick(dut).axi_ar) break;
    }
    dut->s_axi_arvalid = 0;
    uint32_t data = 0;
    for (int n = 0; n < 2048; n++) {
      const CycleFires fire = tick(dut);
      if (fire.axi_r) { data = fire.axi_rdata; break; }
    }
    dut->s_axi_rready = 0;
    return data;
  }

  void run(Vmilan_datapath *dut, uint64_t n) {
    while (n--) tick(dut);
  }

  //! The MAC-boundary arrival of the frame `send_wide` last drove: the PHC
  //! at its FIRST ACCEPTED beat, and the cycle that beat was accepted on
  //! (issue #358). This is the harness's own observation of the instant the
  //! datapath took the frame, and it is the reference the ingress stamp is
  //! graded against - nothing inside the plane is read to obtain it.
  uint64_t rx_sof_phc = 0;
  uint64_t rx_sof_cyc = 0;

  void send_wide(Vmilan_datapath *dut,
                        const std::vector<uint8_t> &bytes) {
    for (size_t off = 0; off < bytes.size(); off += 8) {
      uint64_t data = 0;
      uint8_t keep = 0;
      for (size_t i = 0; i < 8 && off + i < bytes.size(); i++) {
        data |= static_cast<uint64_t>(bytes[off + i]) << (8 * i);
        keep |= static_cast<uint8_t>(1u << i);
      }
      dut->s_axis_mac_rx_tdata = data;
      dut->s_axis_mac_rx_tkeep = keep;
      dut->s_axis_mac_rx_tvalid = 1;
      dut->s_axis_mac_rx_tlast = off + 8 >= bytes.size();
      for (;;) {
        const CycleFires fire = tick(dut);
        if (!fire.rx) continue;
        if (off == 0) { rx_sof_phc = fire.phc; rx_sof_cyc = fire.cyc; }
        break;
      }
    }
    dut->s_axis_mac_rx_tvalid = 0;
    dut->s_axis_mac_rx_tlast = 0;
  }

  //! FPGA-gPTP #89: the plane ages a grandmaster whose Sync stops for
  //! syncReceiptTimeout (375 ms, 750 000 cycles at this leg's 2 MHz) even
  //! while its Announces continue (802.1AS-2011 10.3.11, Figure 10-13 with
  //! Cor1). The selected peer therefore sends one Sync pair ahead of each
  //! long wait these phases take, so it stays selected through all of them.
  uint16_t selected_sync_seq_ = 0x7300;
  void run_selected(Vmilan_datapath *dut, uint64_t n, bool pdelay = false) {
    send_sync_pair(dut, selected_sync_seq_++);
    if (pdelay)
      run_peer(dut, n);
    else
      run(dut, n);
  }

  void send_sync_pair(Vmilan_datapath *dut, uint16_t seq) {
    const uint32_t phc_lo = axi_read(dut, 0x530);
    const uint64_t origin = (static_cast<uint64_t>(axi_read(dut, 0x534)) << 32) | phc_lo;
    Frame sync = ptp(0x0, seq, 0, 0x0208, 10);
    sync.ts(0);
    send_wide(dut, sync.b);
    run(dut, 1000);
    Frame fu = follow_up(seq, origin);
    send_wide(dut, fu.b);
  }

  bool await_fabric_lock(Vmilan_datapath *dut, unsigned polls = 350) {
    for (unsigned n = 0; n < polls; n++) {
      run_peer(dut, 1000);
      const uint32_t stat = axi_read(dut, 0x77C);
      if (((stat >> 1) & 1) && !(stat & 1)) return true;
    }
    return false;
  }

  size_t pd_scan = 0;
  int pd_answers = 0;
  int64_t pd_target = 600;
  int64_t pd_expect = 0;
  int64_t pd_bias = 0;  // the plane's delay less `pd_expect`, at 600 ns
  //! How far the peer's clock is ahead of the PHC; a change of it is a clock
  //! step. The peer runs at the PHC's rate, so the engine's neighborRateRatio
  //! is 1, unless `pd_fast_ppm` makes it gain from `pd_fast_from_ns` on.
  uint64_t pd_ahead_ns = 20000000;
  int64_t pd_fast_ppm = 0;
  uint64_t pd_fast_from_ns = 0;
  //! fabric cycles from a request's launch to the peer's response
  uint64_t pd_answer_cyc = 300;
  //! What a stretch of PHC time gains on the peer's clock.
  int64_t peer_gain(int64_t phc_time) const {
    return phc_time * pd_fast_ppm / 1000000;
  }
  //! FPGA-gPTP #94: when nonzero, a second clock identity answers every
  //! request too, the Milan v1.2 4.2.6.2.5 multiple-responder shape
  uint64_t pd_second = 0;
  void service_pdelay(Vmilan_datapath *dut) {
    while (pd_scan < tx_frames.size()) {
      const std::vector<uint8_t> req = tx_frames[pd_scan];
      if (req.size() < 54 || req[12] != 0x88 || req[13] != 0xF7
          || (req[14] & 0xF) != 0x2) {
        pd_scan++;
        continue;
      }
      const uint16_t seq = static_cast<uint16_t>((req[44] << 8) | req[45]);
      //! t1 IS THE LAUNCH THIS HARNESS'S OWN OBSERVER REPORTED (#360), not
      //! the beat the datapath handed the frame over on: the second is the
      //! quantity this issue retires, and it precedes the first by the whole
      //! MAC pipeline. Until the observer has reported the frame there is no
      //! launch to answer for, so the peer waits rather than inventing one.
      uint64_t t1 = 0;
      if (!observer.t1_of(0x2, seq, &t1)) return;
      pd_scan++;
      run(dut, pd_answer_cyc);
      //! ONE TIME BASE for all four instants: the PHC's. t1 is the launch
      //! the observer reported off the PHC, so the residence this peer
      //! manufactures and the t4 it predicts have to be read off the same
      //! counter. Taking `now` from the harness's cycle count instead
      //! measures the residence across the step this leg's own PTP_INCR
      //! write puts between the two, and every published delay inherits
      //! half of it.
      const uint64_t now = phc_ns(dut);
      //! WHERE THIS PEER STANDS (issue #358). The two instants this harness
      //! can see are both INSIDE the DUT: `t1` is the launch its observer
      //! reported at the transmit reference plane, and `now` is a PHC read
      //! at the boundary the response's first beat will be accepted on. The
      //! WIRE is neither of those - it is `kLatEgrNs` after the first and
      //! `kLatIngNs` before the second, because that is precisely what the
      //! two board constants declare the physical path to be.
      //!
      //! So a peer that manufactures its turnaround against the DUT's
      //! internal instants is modelling a link with no physical latency at
      //! all, and a correctly corrected DUT would then report LESS than the
      //! true delay - which is the defect, wearing the other sign. The
      //! residence is taken against the WIRE instants instead, so the link
      //! this peer presents really is `pd_target` one way, whatever the
      //! elaboration's constants are. At the zero defaults the term
      //! vanishes and the manufactured turnaround is bit for bit today's.
      const int64_t residence = static_cast<int64_t>(now - t1)
                              - (kLatIngNs + kLatEgrNs) - 2 * pd_target;
      //! t3 is the peer's steady clock at the response, and the residence
      //! moves t2. A residence laid on t3 would step the peer's clock between
      //! two responses, which the engine refuses (FPGA-gPTP #126).
      const uint64_t t3 = now + pd_ahead_ns
          + static_cast<uint64_t>(peer_gain(static_cast<int64_t>(now - pd_fast_from_ns)));
      const uint64_t t2 = t3 - static_cast<uint64_t>(residence + peer_gain(residence));
      //! the response's first beat is accepted on the next cycle, and this
      //! leg runs the PHC at 8 ns per cycle (PTP_INCR above)
      const uint64_t t4_est = now + 8;
      //! ...and what the DUT should therefore publish: the SAME number in
      //! both legs. Its own two corrections cancel the physical latency
      //! this peer just put on the link, which is the whole acceptance
      //! property of the issue - a corrected board reports the true delay,
      //! not a smaller one. A correction of the wrong sign doubles the
      //! error instead of cancelling it and this prediction goes red.
      pd_expect = (static_cast<int64_t>(t4_est - t1) - residence) / 2
                - (kLatIngNs + kLatEgrNs) / 2;
      Frame resp = ptp(0x3, seq, 0, 0x0200, 20);
      resp.ts(t2);
      for (int i = 0; i < 10; i++) resp.u8(req[34 + i]);
      send_wide(dut, resp.b);
      run(dut, 16);
      if (pd_second != 0) {
        Frame dup = ptp(0x3, seq, 0, 0x0200, 20, pd_second);
        dup.ts(t2);
        for (int i = 0; i < 10; i++) dup.u8(req[34 + i]);
        send_wide(dut, dup.b);
        run(dut, 16);
      }
      Frame fup = ptp(0xA, seq, 0, 0x0000, 20);
      fup.ts(t3);
      for (int i = 0; i < 10; i++) fup.u8(req[34 + i]);
      send_wide(dut, fup.b);
      run(dut, 32);
      pd_answers++;
    }
  }

  void run_peer(Vmilan_datapath *dut, uint64_t n) {
    for (uint64_t i = 0; i < n; i++) {
      tick(dut);
      if ((i & 255) == 0) service_pdelay(dut);
    }
    service_pdelay(dut);
  }

  void announce(Vmilan_datapath *dut, uint16_t seq,
                       const std::vector<uint64_t> &path,
                       uint64_t gmid = GMID, uint64_t src = PEER_CID,
                       uint8_t priority1 = 100, bool empty_tlv = false) {
    //! A fixed Announce may carry no PathTrace suffix; that selected shape
    //! writes no pathTrace, so the previous one stays published (IEEE
    //! 802.1AS-2011 10.3.10.2.1 d), FPGA-gPTP #87). `empty_tlv` sends a
    //! zero-length TLV instead, whose pathTrace is {thisClock}. A present TLV
    //! remains complete and identity-aligned; neither its count nor its head
    //! disqualifies it (FPGA-gPTP #88).
    const bool has_tlv = !path.empty() || empty_tlv;
    const uint16_t tlv = has_tlv ? static_cast<uint16_t>(4 + 8 * path.size())
                                 : 0;
    Frame a = ptp(0xB, seq, 0, 0x0008, static_cast<uint16_t>(30 + tlv), src);
    for (int i = 0; i < 10; i++) a.u8(0);
    a.u16(0xFFC4); a.u8(0);
    a.u8(priority1); a.u32(PEER_CQ); a.u8(248);
    a.u64(gmid);
    a.u16(path.empty() ? 0 : static_cast<uint16_t>(path.size() - 1)); a.u8(0xA0);
    if (has_tlv) {
      a.u16(0x0008); a.u16(static_cast<uint16_t>(8 * path.size()));
      for (uint64_t hop : path) a.u64(hop);
    }
    send_wide(dut, a.b);
  }

  std::vector<uint8_t> aecp_request(uint16_t cmd, uint16_t seq,
                                           const std::vector<uint8_t> &pl) {
    const size_t flen = std::max<size_t>(60, 38 + pl.size());
    std::vector<uint8_t> f(flen, 0);
    const uint8_t src[6] = {
        0x68,0x05,0xCA,0x95,0xB2,0xD1};
    memcpy(f.data() + 6, src, 6);
    f[12] = 0x22; f[13] = 0xF0; f[14] = 0xFB; f[15] = 0x00;
    const uint16_t cdl = static_cast<uint16_t>(12 + pl.size());
    f[16] = static_cast<uint8_t>((cdl >> 8) & 7); f[17] = static_cast<uint8_t>(cdl);
    const uint8_t target[8] = {
        0x02,0x4B,0x4C,0xFF,0xFE,0x4B,0x4C,0x01};
    const uint8_t controller[8] = {
        0x68,0x05,0xCA,0xFF,0xFE,0x95,0xB2,0xD1};
    memcpy(f.data() + 18, target, 8);
    memcpy(f.data() + 26, controller, 8);
    f[34] = static_cast<uint8_t>(seq >> 8); f[35] = static_cast<uint8_t>(seq);
    f[36] = static_cast<uint8_t>((cmd >> 8) & 0x7F); f[37] = static_cast<uint8_t>(cmd);
    std::copy(pl.begin(), pl.end(), f.begin() + 38);
    return f;
  }

  size_t aecp_scan = 0;
  std::vector<uint8_t> await_aecp(Vmilan_datapath *dut, uint16_t seq,
                                         uint16_t cmd, int max_cycles = 200000) {
    for (int cyc = 0; cyc < max_cycles; cyc++) {
      while (aecp_scan < tx_frames.size()) {
        std::vector<uint8_t> f = tx_frames[aecp_scan++];
        if (f.size() > 37 && f[12] == 0x22 && f[13] == 0xF0
            && f[14] == 0xFB && (f[15] & 0xF) == 1
            && ((static_cast<unsigned>(f[34]) << 8) | f[35]) == seq
            && (((static_cast<unsigned>(f[36]) & 0x7F) << 8) | f[37]) == cmd)
          return f;
      }
      tick(dut);
    }
    return {};
  }

  std::vector<uint8_t> aecp_xact(Vmilan_datapath *dut, uint16_t cmd,
                                        uint16_t seq,
                                        const std::vector<uint8_t> &pl) {
    const std::vector<uint8_t> req = aecp_request(cmd, seq, pl);
    send_wide(dut, req);
    run(dut, 40);
    return await_aecp(dut, seq, cmd);
  }

  uint64_t be64(const std::vector<uint8_t> &f, size_t off) {
    uint64_t v = 0;
    for (int i = 0; i < 8; i++) v = (v << 8) | f[off + i];
    return v;
  }

  uint32_t be32(const std::vector<uint8_t> &f, size_t off) {
    uint32_t v = 0;
    for (int i = 0; i < 4; i++) v = (v << 8) | f[off + i];
    return v;
  }

  std::vector<uint8_t> get_counters(Vmilan_datapath *dut,
                                           uint16_t seq, uint16_t type) {
    return aecp_xact(dut, 0x0029, seq,
                     {static_cast<uint8_t>(type >> 8), static_cast<uint8_t>(type), 0x00, 0x00});
  }

  uint32_t counter_word(const std::vector<uint8_t> &f, unsigned word) {
    if (f.size() < 174 || word > 32) return 0xDEADBEEFu;
    const size_t off = word == 32 ? 42u : 46u + 4u * word;
    return be32(f, off);
  }

  int aecp_status(const std::vector<uint8_t> &f) {
    return f.size() > 16 ? (f[16] >> 3) & 0x1F : -1;
  }

  bool unsolicited_cmd(const std::vector<uint8_t> &f, uint16_t cmd) {
    return f.size() > 37 && f[12] == 0x22 && f[13] == 0xF0
        && f[14] == 0xFB && (f[15] & 0xF) == 1 && (f[36] & 0x80)
        && (((static_cast<unsigned>(f[36]) & 0x7F) << 8) | f[37]) == cmd;
  }

  unsigned unsolicited_count(size_t first, uint16_t cmd) {
    unsigned n = 0;
    for (size_t i = first; i < tx_frames.size(); i++)
      if (unsolicited_cmd(tx_frames[i], cmd)) n++;
    return n;
  }

  //! Return an owned copy. tx_frames keeps growing while the following
  //! solicited comparison is built, so retaining a pointer or reference into
  //! the vector would be invalidated by a reallocation before it is graded.
  std::vector<uint8_t> last_unsolicited(size_t first, uint16_t cmd) {
    std::vector<uint8_t> last;
    for (size_t i = first; i < tx_frames.size(); i++)
      if (unsolicited_cmd(tx_frames[i], cmd)) last = tx_frames[i];
    return last;
  }

  bool unsolicited_desc(const std::vector<uint8_t> &f, uint16_t cmd,
                               uint16_t type) {
    return unsolicited_cmd(f, cmd) && f.size() >= 42
        && ((static_cast<unsigned>(f[38]) << 8) | f[39]) == type
        && f[40] == 0 && f[41] == 0;
  }

  unsigned unsolicited_desc_count(size_t first, uint16_t type) {
    unsigned n = 0;
    for (size_t i = first; i < tx_frames.size(); i++)
      if (unsolicited_desc(tx_frames[i], 0x0029, type)) n++;
    return n;
  }

  std::vector<uint8_t> last_unsolicited_desc(size_t first,
                                                    uint16_t type) {
    std::vector<uint8_t> last;
    for (size_t i = first; i < tx_frames.size(); i++)
      if (unsolicited_desc(tx_frames[i], 0x0029, type)) last = tx_frames[i];
    return last;
  }

  bool same_from(const std::vector<uint8_t> &a,
                        const std::vector<uint8_t> &b, size_t off) {
    return a.size() == b.size() && a.size() > off
        && std::equal(a.begin() + off, a.end(), b.begin() + off);
  }

  bool await_unsolicited_desc_count(Vmilan_datapath *dut, size_t first,
                                           uint16_t type, unsigned want,
                                           uint64_t max_cycles) {
    for (uint64_t elapsed = 0; elapsed < max_cycles; elapsed += 100) {
      if (unsolicited_desc_count(first, type) >= want) return true;
      run_peer(dut, 100);
    }
    return unsolicited_desc_count(first, type) >= want;
  }

  struct MediaTuSeen {
    bool aaf = false;
    bool crf = false;
  };

  //! Observe the real MAC-bound AAF and CRF headers. Looking for an exact bit,
  //! rather than merely sampling the first completion, tolerates a frame that
  //! was already in flight at a verdict edge without weakening the wiring test:
  //! a disconnected/stuck tu input can never satisfy both the certain and
  //! uncertain calls made below.
  MediaTuSeen await_media_tu(Vmilan_datapath *dut, size_t first,
                                    unsigned want_tu, uint64_t max_cycles) {
    MediaTuSeen seen;
    size_t scan = first;
    for (uint64_t n = 0; n < max_cycles && !(seen.aaf && seen.crf); n++) {
      while (scan < tx_frames.size()) {
        const std::vector<uint8_t> &f = tx_frames[scan++];
        if (f.size() > 21 && f[12] == 0x81 && f[13] == 0x00
            && f[16] == 0x22 && f[17] == 0xF0 && f[18] == 0x02
            && (f[21] & 1) == want_tu)
          seen.aaf = true;
        if (f.size() > 15 && f[12] == 0x22 && f[13] == 0xF0
            && f[14] == 0x04 && (f[15] & 1) == want_tu)
          seen.crf = true;
        if (f.size() > 19 && f[12] == 0x81 && f[13] == 0x00
            && f[16] == 0x22 && f[17] == 0xF0 && f[18] == 0x04
            && (f[19] & 1) == want_tu)
          seen.crf = true;
      }
      tick(dut);
      if ((n & 255) == 0) service_pdelay(dut);
    }
    service_pdelay(dut);
    return seen;
  }

  void bring_the_plane_out_of_reset(Vmilan_datapath *dut) {
    dut->axis_resetn = 0;
    dut->gtx_resetn = 0;
    dut->s_axi_awvalid = dut->s_axi_wvalid = dut->s_axi_arvalid = 0;
    dut->s_axi_bready = dut->s_axi_rready = 0;
    dut->s_axis_mac_rx_tvalid = 0;
    dut->s_axis_mac_rx_tlast = 0;
    dut->m_axis_mac_tx_tready = 1;
    dut->i_mac_speed = 2;
    dut->i_link_up = 1;
    dut->i_full_duplex = 1;
    dut->i_mac_events = 0;
    dut->i2s_sdout_i = 0;
    dut->tdm_bclk_i = 0;
    dut->tdm_fsync_i = 0;
    dut->tdm_data_i = 0;
    dut->i_mmcm_locked = 1;
    for (int i = 0; i < 16; i++) tick(dut);
    dut->axis_resetn = 1;
    dut->gtx_resetn = 1;
    //! #839: the fabric holds every CSR-addressed transmitter (the
    //! processor's AECP answers and pushes, AAF, CRF) until both halves of
    //! the station MAC are written, as configure_fabric() does first thing.
    //! This leg keeps the reset address (all zero) its stream IDs root in;
    //! the gPTP plane's own address is its program's.
    axi_write(dut, 0x108, 0x0);
    axi_write(dut, 0x10C, 0x0);
  }

  // Match the generated product identity. AECP targets the entity id, while
  // the descriptor image supplies the same identity to the processor store:
  // the AX7101 configs' MAC-derived 024B4CFFFE4B4C01 (#840).
  void prove_the_retired_publication_writes_are_inert(Vmilan_datapath *dut) {
    axi_write(dut, 0x608, 0x024B4CFF);
    axi_write(dut, 0x604, 0xFE4B4C01);
    axi_write(dut, 0x504, 8u << 24);       // 8.0 ns; matches sim_cyc model

    // The option is omitted from this elaboration: these are assertions about
    // the RTL default.  Before any peer answers, the engine publishes thisClock
    // as grandmaster (IEEE 802.1AS-2011 10.3.12.1.4 b) and i), with
    // Cor1-2013); parent and pdelay are zero. That first grandmaster identity
    // is a change, so it arms the Milan v1.2 Annex B.1.1 holdover. Retained
    // legacy addresses remain mapped for ABI stability, but every write is
    // inert and cannot manufacture a publication or healthy CLKV claim.
    expect("default-on VERSION", axi_read(dut, 0x004), 0x00020060);
    axi_write(dut, 0x624, 0x55667788); axi_write(dut, 0x628, 0x11223344);
    axi_write(dut, 0x6E4, 1234);
    axi_write(dut, 0x730, 0xDDEEFF00); axi_write(dut, 0x734, 0x99AABBCC);
    axi_write(dut, 0x778, 0x00000085); // maximal retired sync/asCapable fields
    // The nonzero compatibility domain write: the engine speaks only domain 0
    // (802.1AS 8.1), so this 5 must never surface on the CSR readback, the
    // GET_AVB_INFO gather below, or the MAC-bound Pdelay_Req scanned below.
    axi_write(dut, 0x62C, 5);
    expect("fabric GM low overrides SW", axi_read(dut, 0x624),
           static_cast<uint32_t>(THIS_CLOCK));
    expect("fabric GM high overrides SW", axi_read(dut, 0x628),
           static_cast<uint32_t>(THIS_CLOCK >> 32));
    expect("fabric pdelay overrides SW", axi_read(dut, 0x6E4), 0);
    expect("fabric parent low overrides SW", axi_read(dut, 0x730), 0);
    expect("fabric parent high overrides SW", axi_read(dut, 0x734), 0);
    expect("fabric domain overrides SW (engine owns domain 0)",
           axi_read(dut, 0x62C), 0);
    uint32_t clkv = axi_read(dut, 0x77C);
    expect("legacy write cannot clear tu", clkv & 1, 1);
    expect("legacy sync claim is inert", (clkv >> 1) & 1, 0);
    expect("reset publication of thisClock arms the holdover", (clkv >> 3) & 1, 1);
    expect("compatibility CLKV fields read zero", (clkv >> 2) & 0x3FFD, 0);
    expect("legacy asCapable claim is inert", (clkv >> 16) & 1, 0);
  }

  // #1106: the trunk is strict priority, class A first, then gPTP, then MRP,
  // then ATDECC and MAAP. Each mux's inputs are named here by the class they
  // carry, and the elaborated HI_SRC_P (0 = s_data, 1 = s_adp) must rank the
  // higher class first. The processor's stream carries MRP and ATDECC, so it
  // ranks as MRP; the gPTP and control lane ranks as gPTP. AAF and CRF are
  // both class A, and the #1106 tie rule puts CRF first. adp_tx/ proves what
  // the parameter does at a contested boundary; this reads the elaborated
  // parameters, and prove_each_trunk_input_carries_its_source below holds the
  // table's input names to the port connections.
  enum TrunkRank { kClassA, kGptp, kMrp, kAtdeccMaap };
  void prove_the_trunk_ranks_the_higher_class_first() {
    struct Mux { const char *name; TrunkRank s_data, s_adp; int tie_hi; int hi; };
    const Mux trunk[] = {
        {"ctl_tx_mux: processor (MRP, ATDECC) vs MAAP", kMrp, kAtdeccMaap, -1,
         Vmilan_datapath___024root::milan_datapath__DOT__ctl_tx_mux__DOT__HI_SRC_P},
        {"crf_dp_mux: AAF vs CRF, both class A", kClassA, kClassA, 1,
         Vmilan_datapath___024root::milan_datapath__DOT__crf_dp_mux__DOT__HI_SRC_P},
        {"gptp_ctl_mux: control lane vs gPTP", kMrp, kGptp, -1,
         Vmilan_datapath___024root::milan_datapath__DOT__g_gptp_plane__DOT__gptp_ctl_mux__DOT__HI_SRC_P},
        {"adp_tx_mux: class A lane vs gPTP and control", kClassA, kGptp, -1,
         Vmilan_datapath___024root::milan_datapath__DOT__adp_tx_mux__DOT__HI_SRC_P},
    };
    for (const Mux &m : trunk) {
      int want = m.s_data < m.s_adp ? 0 : m.s_adp < m.s_data ? 1 : m.tie_hi;
      char label[128];
      snprintf(label, sizeof label, "#1106 %s ranks the higher class first", m.name);
      expect(label, m.hi, want);
    }
  }

  // #1106: each trunk merge input against the producer the rank table names
  // for it. Every cycle the input's tvalid, and its tdata while valid, must
  // equal the producer's, and every producer must be seen valid at least once,
  // so an idle trunk cannot pass. An input bundle swapped with HI_SRC_P left
  // as it is flips the priority at that merge, which the rank table alone does
  // not see (tb/verilator/milan_dp/trunk_rank_mutants.py plants both kinds).
  struct TrunkWire {
    const char *label;   // "<mux> <input> carries <producer>"
    const CData *in_valid;
    const QData *in_data;
    const CData *src_valid;
    const QData *src_data;
    uint64_t differ;
    uint64_t seen;
  };
  std::vector<TrunkWire> trunk_wires;

  void bind_trunk_wires(Vmilan_datapath *dut) {
    auto *r = dut->rootp;
    trunk_wires = {
        {"ctl_tx_mux s_data carries the processor stream",
         &r->milan_datapath__DOT__ctl_tx_mux__DOT__s_data_tvalid,
         &r->milan_datapath__DOT__ctl_tx_mux__DOT__s_data_tdata,
         &r->milan_datapath__DOT__pp_tx_tvalid_w, &r->milan_datapath__DOT__pp_tx_tdata_w, 0, 0},
        {"ctl_tx_mux s_adp carries MAAP",
         &r->milan_datapath__DOT__ctl_tx_mux__DOT__s_adp_tvalid,
         &r->milan_datapath__DOT__ctl_tx_mux__DOT__s_adp_tdata,
         &r->milan_datapath__DOT__maap_tx_tvalid, &r->milan_datapath__DOT__maap_tx_tdata, 0, 0},
        {"crf_dp_mux s_data carries AAF",
         &r->milan_datapath__DOT__crf_dp_mux__DOT__s_data_tvalid,
         &r->milan_datapath__DOT__crf_dp_mux__DOT__s_data_tdata,
         &r->milan_datapath__DOT__aaf_tx_tvalid, &r->milan_datapath__DOT__aaf_tx_tdata, 0, 0},
        {"crf_dp_mux s_adp carries CRF",
         &r->milan_datapath__DOT__crf_dp_mux__DOT__s_adp_tvalid,
         &r->milan_datapath__DOT__crf_dp_mux__DOT__s_adp_tdata,
         &r->milan_datapath__DOT__crft_tx_tvalid, &r->milan_datapath__DOT__crft_tx_tdata, 0, 0},
        {"gptp_ctl_mux s_data carries the control lane",
         &r->milan_datapath__DOT__g_gptp_plane__DOT__gptp_ctl_mux__DOT__s_data_tvalid,
         &r->milan_datapath__DOT__g_gptp_plane__DOT__gptp_ctl_mux__DOT__s_data_tdata,
         &r->milan_datapath__DOT__ctlg2_tvalid, &r->milan_datapath__DOT__ctlg2_tdata, 0, 0},
        {"gptp_ctl_mux s_adp carries the gPTP plane",
         &r->milan_datapath__DOT__g_gptp_plane__DOT__gptp_ctl_mux__DOT__s_adp_tvalid,
         &r->milan_datapath__DOT__g_gptp_plane__DOT__gptp_ctl_mux__DOT__s_adp_tdata,
         &r->milan_datapath__DOT__g_gptp_plane__DOT__gtx_tvalid_w,
         &r->milan_datapath__DOT__g_gptp_plane__DOT__gtx_tdata_w, 0, 0},
        {"adp_tx_mux s_data carries the class A lane",
         &r->milan_datapath__DOT__adp_tx_mux__DOT__s_data_tvalid,
         &r->milan_datapath__DOT__adp_tx_mux__DOT__s_data_tdata,
         &r->milan_datapath__DOT__dpcrf_tvalid, &r->milan_datapath__DOT__dpcrf_tdata, 0, 0},
        {"adp_tx_mux s_adp carries the gPTP and control lane",
         &r->milan_datapath__DOT__adp_tx_mux__DOT__s_adp_tvalid,
         &r->milan_datapath__DOT__adp_tx_mux__DOT__s_adp_tdata,
         &r->milan_datapath__DOT__ctlg3_tvalid, &r->milan_datapath__DOT__ctlg3_tdata, 0, 0},
    };
  }

  void observe_trunk_wires() {
    for (TrunkWire &w : trunk_wires) {
      const bool valid = *w.src_valid;
      if (bool(*w.in_valid) != valid || (valid && *w.in_data != *w.src_data)) w.differ++;
      if (valid) w.seen++;
    }
  }

  // Lane 5's abort is the control lane's frame FIFO dropping a frame longer
  // than it holds (#1115). No control source can offer one (the module's
  // elaboration check), so adp_tx/sim_fifo.cpp drives the real drop; this
  // white-box pulse of the FIFO's own overflow register proves the parent's
  // bit mapping: bit 13 sticky, lane 5's lock and stall and lanes 7:6 zero,
  // and the reset clears it. It runs last: the reset ends the leg.
  void prove_the_control_fifo_drop_reaches_lane_five(Vmilan_datapath *dut) {
    auto *root = dut->rootp;
    uint32_t txdiag = axi_read(dut, 0x784);
    expect("TXARB lane 5 abort reads zero before a drop", (txdiag >> 13) & 1, 0);
    root->milan_datapath__DOT__ctl_tx_fifo__DOT__u_fifo__DOT__overflow_reg = 1;
    tick(dut);                         // the sticky samples the pulse
    tick(dut);
    txdiag = axi_read(dut, 0x784);
    expect("the control FIFO's drop is lane 5's abort, sticky", (txdiag >> 13) & 1, 1);
    expect("TXARB lane 5 lock and stall and lanes 7:6 stay zero",
           txdiag & 0x00E0C0E0u, 0);
    dut->axis_resetn = 0;
    run(dut, 8);
    dut->axis_resetn = 1;
    run(dut, 8);
    txdiag = axi_read(dut, 0x784);
    expect("the reset clears lane 5's abort", (txdiag >> 13) & 1, 0);
  }

  void prove_each_trunk_input_carries_its_source(Vmilan_datapath *dut) {
    // The fabric MAAP sends its first PROBE when it is enabled (KL_maap,
    // IEEE 1722-2016 Table B.7 Begin!), so the leg's last step gives the
    // processor-and-MAAP merge both of its producers. A_MAAP_CTRL 0x6CC:
    // bit 0 enable, bits 15:8 the address count.
    axi_write(dut, 0x6CC, (8u << 8) | 1u);
    for (uint64_t n = 0; n < 2000000ull && trunk_wires[1].seen == 0; n++) tick(dut);
    axi_write(dut, 0x6CC, 0);
    for (const TrunkWire &w : trunk_wires) {
      char label[128];
      snprintf(label, sizeof label, "#1106 %s, every cycle", w.label);
      expect(label, w.differ, 0);
      snprintf(label, sizeof label, "#1106 %s, seen valid", w.label);
      expect(label, w.seen > 0 ? 1 : 0, 1);
    }
  }

  // A_TXARB_DIAG is a public ABI, not a comment about implementation names.
  // Exercise the real default-only gptp_ctl_mux and prove its three verdicts
  // reach lane 4.  The counter preloads below shorten a 2^18 watchdog wait;
  // adp_tx/sim_super is the behavioral source-abandonment oracle, while this
  // white-box stimulus proves the parent integration's bit mapping.
  void prove_the_gptp_merge_verdicts_reach_lane_four(Vmilan_datapath *dut) {
    dut->m_axis_mac_tx_tready = 0;
    bool gptp_presented = false;
    for (uint64_t n = 0; n < 12000000ull && !gptp_presented; n++) {
      tick(dut);
      gptp_presented = dut->m_axis_mac_tx_tvalid
          && ((dut->m_axis_mac_tx_tdata & 0x0000FFFFFFFFFFFFull)
              == 0x00000E0000C28001ull);
    }
    expect("gPTP SOF presented at MAC", gptp_presented, 1);
    dut->m_axis_mac_tx_tready = 1;
    tick(dut);                         // accept beat 0 and acquire lane-4 lock
    dut->m_axis_mac_tx_tready = 0;
    uint32_t txdiag = axi_read(dut, 0x784);
    expect("TXARB_DIAG presence tag", txdiag >> 24, 0xA7);
    expect("gPTP merge lock is lane 4", (txdiag >> 4) & 1, 1);
    expect("TXARB lanes 7:5 read zero (no oversize control frame)", txdiag & 0x00E0E0E0u, 0);

    // The byte-to-wide gPTP gearbox may take several clocks to assemble beat 1.
    // Expiring the watchdog in that inter-beat gap is correctly an abandoned-
    // source verdict, not a downstream stall. Wait until the real held source is
    // presenting its next beat while the MAC still refuses it, then shorten only
    // the watchdog interval.
    auto *root = dut->rootp;
    for (int n = 0; n < 64 &&
         !root->milan_datapath__DOT__g_gptp_plane__DOT__gptp_ctl_mux__DOT__src_tvalid_w;
         n++) tick(dut);
    expect("stalled gPTP source remains valid",
           root->milan_datapath__DOT__g_gptp_plane__DOT__gptp_ctl_mux__DOT__src_tvalid_w,
           1);
    root->milan_datapath__DOT__g_gptp_plane__DOT__gptp_ctl_mux__DOT__to_cnt_r
        = 1u << 18;
    tick(dut);                         // held-valid refusal -> stall pulse
    tick(dut);                         // CSR sticky samples the pulse
    txdiag = axi_read(dut, 0x784);
    expect("gPTP merge stall sticky is lane 4", (txdiag >> 20) & 1, 1);
    expect("TXARB reserved lanes stay zero after stall",
           txdiag & 0x00E0E0E0u, 0);

    dut->m_axis_mac_tx_tready = 1;
    run(dut, 128);                     // drain the real Pdelay frame
    while (dut->m_axis_mac_tx_tvalid) tick(dut);
    root->milan_datapath__DOT__g_gptp_plane__DOT__gptp_ctl_mux__DOT__locked_r = 1;
    root->milan_datapath__DOT__g_gptp_plane__DOT__gptp_ctl_mux__DOT__sel_r = 1;
    root->milan_datapath__DOT__g_gptp_plane__DOT__gptp_ctl_mux__DOT__flush_r = 0;
    root->milan_datapath__DOT__g_gptp_plane__DOT__gptp_ctl_mux__DOT__to_cnt_r
        = 1u << 18;
    dut->eval();
    expect("abort preload selects an absent gPTP source",
           root->milan_datapath__DOT__g_gptp_plane__DOT__gptp_ctl_mux__DOT__src_tvalid_w,
           0);
    tick(dut);                         // selected gPTP source absent -> abort
    tick(dut);                         // injected close accepted + CSR samples
    txdiag = axi_read(dut, 0x784);
    expect("gPTP merge abort sticky is lane 4", (txdiag >> 12) & 1, 1);
    expect("TXARB reserved lanes stay zero after abort",
           txdiag & 0x00E0E0E0u, 0);
  }

  // scan the MAC boundary for the plane's boot Pdelay_Req: an 0x88F7
  // frame whose transportSpecific|msgType byte is 0x12
  void prove_the_boot_pdelay_req_reaches_the_mac(Vmilan_datapath *dut) {
    bool seen_pdreq = false;
    bool seen_ann = false;
    int pdreq_domain = -1;
    size_t boot_scan = tx_frames.size();
    for (uint64_t n = 0; n < 12000000ull; n++) {
      tick(dut);
      while (boot_scan < tx_frames.size()) {
        const std::vector<uint8_t> &frame = tx_frames[boot_scan++];
        if (frame.size() > 14 && frame[12] == 0x88 && frame[13] == 0xF7) {
          if (frame[14] == 0x12) {
            seen_pdreq = true;
            if (frame.size() > 18 && pdreq_domain < 0)
              pdreq_domain = frame[18];   // PTP header domainNumber
          }
          if (frame[14] == 0x1B) seen_ann = true;
        }
      }
    }
    expect("the plane's Pdelay_Req reaches the MAC", seen_pdreq, 1);
    // The compatibility write of 5 to 0x62C above must not reach the wire: the
    // engine-owned domain is the one the MAC-bound frame speaks.
    expect("MAC-bound Pdelay_Req speaks the engine domain", pdreq_domain, 0);
    // no peer ever answers, so asCapable never rises: the announce
    // receipt timeout expires inside the scan window but the becgate
    // must HOLD -- an Announce here would mean an ungated become-master
    expect("no Announce without asCapable", seen_ann, 0);
  }

  // Ignore requests accumulated during the deliberately unanswered phase.
  // Two fresh fabric-timestamped exchanges raise asCapable; the peer then
  // announces a nonzero GM and parent which the engine publishes atomically.
  void answer_pdelay_until_ascapable_and_grade_the_delay(Vmilan_datapath *dut) {
    pd_scan = tx_frames.size();
    for (uint64_t n = 0; n < 10000000ull && pd_answers < 3; n++) {
      tick(dut);
      if ((n & 255) == 0) service_pdelay(dut);
    }
    service_pdelay(dut);
    expect("three fresh Pdelay exchanges answered", pd_answers >= 3, 1);
    run(dut, 10000);
    const uint32_t pdelay = axi_read(dut, 0x6E4);
    expect("fabric publication pdelay is nonzero", pdelay != 0, 1);
    expect("fabric pdelay matches peer timing",
           static_cast<int64_t>(static_cast<int32_t>(pdelay)) >= pd_expect - 32
           && static_cast<int64_t>(static_cast<int32_t>(pdelay)) <= pd_expect + 32, 1);
    expect("fabric asCapable reached the CSR", (axi_read(dut, 0x77C) >> 16) & 1, 1);
    pd_bias = static_cast<int32_t>(pdelay) - pd_expect;

    // Drive a legal small negative symmetric-delay result. The donor keeps the
    // signed value for acceptance, but every parent public consumer is unsigned:
    // CSR and the byte-exact GET_AVB_INFO field must see zero, not 0xffff_ffxx.
    const int positive_answers = pd_answers;
    pd_target = -40;
    for (uint64_t n = 0; n < 10000000ull && pd_answers == positive_answers; n++) {
      tick(dut);
      if ((n & 255) == 0) service_pdelay(dut);
    }
    service_pdelay(dut);
    expect("negative Pdelay exchange answered", pd_answers > positive_answers, 1);
    run(dut, 10000);
    expect("negative Pdelay model reached signed noise", pd_expect < 0, 1);
    expect("negative Pdelay clamps in the public CSR", axi_read(dut, 0x6E4), 0);
    expect("negative Pdelay retains asCapable",
           (axi_read(dut, 0x77C) >> 16) & 1, 1);
  }

  void publish_the_peer_announce_into_the_live_bank(Vmilan_datapath *dut) {
    const std::vector<uint64_t> path_a = {GMID, PATH_B1, PATH_B2, PEER_CID};
    announce(dut, 0x7001, path_a);
    uint64_t gm = 0;
    for (int n = 0; n < 32 && gm != GMID; n++) {
      run(dut, 1000);
      gm = (static_cast<uint64_t>(axi_read(dut, 0x628)) << 32) | axi_read(dut, 0x624);
    }
    const uint64_t parent = (static_cast<uint64_t>(axi_read(dut, 0x734)) << 32)
                          | axi_read(dut, 0x730);
    expect("peer-driven GM reached live CSR", gm, GMID);
    expect("peer-driven parent reached live CSR", parent, PEER_CID);
    const uint32_t asp_live_a = axi_read(dut, 0x7E4);
    expect("fabric live AS_PATH count is five", asp_live_a & 0xF, 5);
    expect("fabric live AS_PATH generation advanced",
           ((asp_live_a >> 4) & 0xF) != 0, 1);

    // 0x7DC/0x7E0 remain mapped but are inert in product mode too. There is no
    // parallel writable mirror beside the engine-owned state.
    axi_write(dut, 0x7DC, 0x01234567u);
    axi_write(dut, 0x7E0, 0xDEADBEEFu);
    expect("fabric mode ASP stage LO is inert",
           axi_read(dut, 0x7DC), 0u);
    expect("fabric mode ASP stage HI is inert",
           axi_read(dut, 0x7E0), 0u);
    axi_write(dut, 0x7E4, 0xC0000107u);
    expect("software publish cannot move live fabric 0x7E4",
           axi_read(dut, 0x7E4), asp_live_a);
  }

  // The boot restore walk, as the firmware's nvm_boot() starts it on every
  // boot. Since processor pin d352bbaa AECP is held from reset until the D3
  // walk's terminal, and PP_CTRL[1] starts it; the shipping AEM image is
  // served from reset, so the walk proves it and ends COMPLETE (done 1,
  // CLOSED 0) before the first AECP command.
  void start_the_boot_restore_walk(Vmilan_datapath *dut) {
    constexpr uint16_t kPpCtrl = 0x920;
    constexpr uint16_t kPpStat = 0x924;
    constexpr uint32_t kDone = 1u << 2;
    constexpr uint32_t kClosed = 1u << 16;
    axi_write(dut, kPpCtrl, axi_read(dut, kPpCtrl) | 0x2u);
    uint32_t stat = 0;
    for (int r = 0; r < 400 && !(stat & (kDone | kClosed)); ++r) {
      run(dut, 64);
      stat = axi_read(dut, kPpStat);
    }
    expect("[BOOT] PP_STAT the restore walk sequenced (done 1, CLOSED 0)",
           stat & (kDone | kClosed), kDone);
  }

  // The same nonzero committed bank must traverse the processor's gather
  // face and the real AECP response buffer onto the shared MAC wire.
  void grade_the_committed_bank_on_the_aecp_wire(Vmilan_datapath *dut) {
    aecp_scan = tx_frames.size();
    std::vector<uint8_t> avb = aecp_xact(
        dut, 0x0027, 0x7101, {0x00, 0x09, 0x00, 0x00});
    expect("GET_AVB_INFO response length", avb.size(), 62);
    expect("GET_AVB_INFO SUCCESS", aecp_status(avb), 0);
    expect("GET_AVB_INFO cdl", avb.size() >= 18
           ? (((static_cast<unsigned>(avb[16]) & 7) << 8) | avb[17]) : 0, 36);
    expect("GET_AVB_INFO descriptor", avb.size() >= 42
           ? be32(avb, 38) : 0, 0x00090000u);
    expect("GET_AVB_INFO nonzero GM", avb.size() >= 50
           ? be64(avb, 42) : 0, GMID);
    expect("GET_AVB_INFO byte-exact negative-delay clamp", avb.size() >= 54
           ? be32(avb, 50) : ~0u, 0);
    expect("GET_AVB_INFO domain/flags/map", avb.size() >= 58
           ? be32(avb, 54) : 0, 0x00170001u);
    expect("GET_AVB_INFO exact class mapping", avb.size() >= 62
           ? be32(avb, 58) : 0, 0x06030002u);

    std::vector<uint8_t> path = aecp_xact(
        dut, 0x0028, 0x7102, {0x00, 0x00, 0x00, 0x00});
    expect("GET_AS_PATH full-tail wire length", path.size(), 82);
    expect("GET_AS_PATH SUCCESS", aecp_status(path), 0);
    expect("GET_AS_PATH cdl", path.size() >= 18
           ? (((static_cast<unsigned>(path[16]) & 7) << 8) | path[17]) : 0, 56);
    expect("GET_AS_PATH count five", path.size() >= 42
           ? be32(path, 38) : 0, 5);
    expect("GET_AS_PATH ordered GM", path.size() >= 50
           ? be64(path, 42) : 0, GMID);
    expect("GET_AS_PATH ordered bridge one", path.size() >= 58
           ? be64(path, 50) : 0, PATH_B1);
    expect("GET_AS_PATH ordered bridge two", path.size() >= 66
           ? be64(path, 58) : 0, PATH_B2);
    expect("GET_AS_PATH ordered parent", path.size() >= 74
           ? be64(path, 66) : 0, PEER_CID);
    expect("GET_AS_PATH ends with thisClock", path.size() >= 82
           ? be64(path, 74) : 0, THIS_CLOCK);
  }

  // Both product talkers consume the same fabric-owner CLKV verdict. Before
  // any valid Sync/Follow_Up pair, keep streaming but stamp uncertainty on
  // the actual MAC-bound AAF and CRF headers.
  void prove_uncertainty_stamps_both_media_wires(Vmilan_datapath *dut) {
    axi_write(dut, 0x654, 0x00020003u);  // AAF enable + admission bypass, VID 2
    axi_write(dut, 0x754, 0x00010001u);
    axi_write(dut, 0x758, 0x02000000u);
    axi_write(dut, 0x75C, 0xF0002A07u);
    axi_write(dut, 0x760, 0x000091E0u);
    axi_write(dut, 0x750, 1u);           // CRF Media Clock Output enable
    const size_t unsync_media_first = tx_frames.size();
    const MediaTuSeen unsync_media =
        await_media_tu(dut, unsync_media_first, 1, 200000);
    expect("unsynchronised fabric verdict is tu", axi_read(dut, 0x77C) & 1, 1);
    expect("fabric tu reaches AAF before Sync", unsync_media.aaf, 1);
    expect("fabric tu reaches CRF before Sync", unsync_media.crf, 1);
  }

  // Register this controller, then refresh the selected parent twice. A
  // tail-only change with stable GM/parent must advance the complete served
  // generation and emit exactly one Table 5.22 GET_AS_PATH push; replaying
  // the identical selected tuple must do neither. The changed push body must
  // equal the solicited response that follows it.
  void prove_a_registered_controller_sees_no_retired_dirt(Vmilan_datapath *dut) {
    std::vector<uint8_t> reg = aecp_xact(
        dut, 0x0024, 0x7103, {0x00, 0x00, 0x00, 0x00});
    expect("REGISTER_UNSOLICITED_NOTIFICATION SUCCESS", aecp_status(reg), 0);
    run(dut, 200000);

    // Repeat the retired-publication attack with a controller registered.
    // Merely preserving public readback is insufficient: an inert address must
    // also leave both counter families and every Table 5.22 dirty input quiet.
    const std::vector<uint8_t> inert_avb_before =
        get_counters(dut, 0x7120, 0x0009);
    const std::vector<uint8_t> inert_ckd_before =
        get_counters(dut, 0x7121, 0x0024);
    const size_t inert_first = tx_frames.size();
    pp_ctr_avb_seen = false;
    pp_ctr_ckd_seen = false;
    axi_write(dut, 0x624, 0xFFFFFFFFu);
    axi_write(dut, 0x628, 0xFFFFFFFFu);
    axi_write(dut, 0x62C, 0xFFFFFFFFu);
    axi_write(dut, 0x6E4, 0xFFFFFFFFu);
    axi_write(dut, 0x730, 0xFFFFFFFFu);
    axi_write(dut, 0x734, 0xFFFFFFFFu);
    axi_write(dut, 0x778, 0xFFFFFFFFu);
    axi_write(dut, 0x7DC, 0xFFFFFFFFu);
    axi_write(dut, 0x7E0, 0xFFFFFFFFu);
    axi_write(dut, 0x7E4, 0xFFFFFFFFu);
    run_peer(dut, 20000);
    expect("retired writes do not dirty AVB counters", pp_ctr_avb_seen, 0);
    expect("retired writes do not dirty CLOCK counters", pp_ctr_ckd_seen, 0);
    expect("retired writes emit no GET_AVB_INFO push",
           unsolicited_count(inert_first, 0x0027), 0);
    expect("retired writes emit no GET_AS_PATH push",
           unsolicited_count(inert_first, 0x0028), 0);
    expect("retired writes emit no GET_COUNTERS push",
           unsolicited_count(inert_first, 0x0029), 0);
    const std::vector<uint8_t> inert_avb_after =
        get_counters(dut, 0x7122, 0x0009);
    const std::vector<uint8_t> inert_ckd_after =
        get_counters(dut, 0x7123, 0x0024);
    expect("retired writes leave AVB counters unchanged",
           same_from(inert_avb_before, inert_avb_after, 38), 1);
    expect("retired writes leave CLOCK counters unchanged",
           same_from(inert_ckd_before, inert_ckd_after, 38), 1);
  }

  // Exercise the per-descriptor one-second limiter through the real product
  // event path. LINK_DOWN emits immediately. LINK_UP follows within one
  // compressed processor second, must remain dirty without a second push,
  // then must be released exactly once when that descriptor's limiter opens.
  void prove_the_per_descriptor_one_second_limiter(Vmilan_datapath *dut) {
    const std::vector<uint8_t> rate_avb_before =
        get_counters(dut, 0x7124, 0x0009);
    const size_t rate_first = tx_frames.size();
    pp_ctr_avb_seen = false;
    axi_write(dut, 0x71C, 0u);
    for (unsigned n = 0; n < 200 && !pp_ctr_avb_seen; n++) run_peer(dut, 100);
    const uint64_t down_evt_cyc = sim_cyc;
    expect("LINK_DOWN reaches AVB counter descriptor arbiter",
           pp_ctr_avb_seen, 1);
    const bool down_emitted =
        await_unsolicited_desc_count(dut, rate_first, 0x0009, 1, 50000);
    expect("LINK_DOWN emits first AVB GET_COUNTERS push", down_emitted, 1);
    expect("first AVB limiter window contains one push",
           unsolicited_desc_count(rate_first, 0x0009), 1);
    const std::vector<uint8_t> down_push =
        last_unsolicited_desc(rate_first, 0x0009);
    const std::vector<uint8_t> rate_avb_down =
        get_counters(dut, 0x7125, 0x0009);
    expect("LINK_DOWN increments AVB counter",
           counter_word(rate_avb_down, 1) - counter_word(rate_avb_before, 1), 1);
    expect("LINK_DOWN leaves LINK_UP stable",
           counter_word(rate_avb_down, 0) - counter_word(rate_avb_before, 0), 0);
    expect("LINK_DOWN push body equals solicited counters",
           same_from(down_push, rate_avb_down, 38), 1);

    pp_ctr_avb_seen = false;
    axi_write(dut, 0x71C, 1u);
    for (unsigned n = 0; n < 200 && !pp_ctr_avb_seen; n++) run_peer(dut, 100);
    const uint64_t up_evt_cyc = sim_cyc;
    expect("LINK_UP reaches AVB counter descriptor arbiter", pp_ctr_avb_seen, 1);
    expect("LINK_UP event is inside first one-second limiter window",
           (up_evt_cyc - down_evt_cyc) < 1000ull * kPpMsCyc, 1);
    run_peer(dut, 200ull * kPpMsCyc);
    expect("within-window LINK_UP push is suppressed",
           unsolicited_desc_count(rate_first, 0x0009), 1);
    const bool up_released =
        await_unsolicited_desc_count(dut, rate_first, 0x0009, 2,
                                     1200ull * kPpMsCyc);
    expect("pending LINK_UP releases when AVB limiter opens", up_released, 1);
    expect("pending LINK_UP releases exactly one second push",
           unsolicited_desc_count(rate_first, 0x0009), 2);
    const std::vector<uint8_t> up_push =
        last_unsolicited_desc(rate_first, 0x0009);
    const std::vector<uint8_t> rate_avb_after =
        get_counters(dut, 0x7126, 0x0009);
    expect("released LINK_UP increments AVB counter",
           counter_word(rate_avb_after, 0) - counter_word(rate_avb_before, 0), 1);
    expect("released state retains one LINK_DOWN",
           counter_word(rate_avb_after, 1) - counter_word(rate_avb_before, 1), 1);
    expect("released LINK_UP push body equals solicited counters",
           same_from(up_push, rate_avb_after, 38), 1);
  }

  // One selected-peer Sync/Follow_Up raises the fabric sync publication.
  // The resulting tu 1->0 edge must increment CLOCK_DOMAIN.LOCKED, traverse
  // ctr_ckd_dirty_w and the descriptor arbiter, and arrive as a GET_COUNTERS
  // notification. The same verdict must clear tu on both media wire formats.
  void prove_the_sync_lock_reaches_the_clock_domain_counters(Vmilan_datapath *dut) {
    std::vector<uint8_t> ckd_before = get_counters(dut, 0x7110, 0x0024);
    expect("pre-Sync CLOCK_DOMAIN counters SUCCESS", aecp_status(ckd_before), 0);
    expect("CLOCK_DOMAIN counters_valid", counter_word(ckd_before, 32), 3);
    const uint32_t lock_before = counter_word(ckd_before, 0);
    const uint32_t unlock_before = counter_word(ckd_before, 1);
    pp_ctr_ckd_seen = false;
    const size_t sync_first = tx_frames.size();
    send_sync_pair(dut, 0x7200);
    const bool fabric_locked = await_fabric_lock(dut);
    expect("fabric Sync reaches CLKV sync-ok", (axi_read(dut, 0x77C) >> 1) & 1,
           1);
    expect("fabric Sync clears CLKV tu after hold", fabric_locked, 1);
    const size_t locked_media_first = tx_frames.size();
    const MediaTuSeen locked_media =
        await_media_tu(dut, locked_media_first, 0, 100000);
    expect("fabric certainty reaches AAF tu", locked_media.aaf, 1);
    expect("fabric certainty reaches CRF tu", locked_media.crf, 1);
    run_peer(dut, 100000);
    expect("CLKV lock edge reaches counter descriptor arbiter",
           pp_ctr_ckd_seen, 1);
    expect("CLKV lock emits one CLOCK_DOMAIN GET_COUNTERS push",
           unsolicited_desc_count(sync_first, 0x0024), 1);
    const std::vector<uint8_t> lock_push =
        last_unsolicited_desc(sync_first, 0x0024);
    std::vector<uint8_t> ckd_locked = get_counters(dut, 0x7111, 0x0024);
    expect("fabric lock increments CLOCK_DOMAIN.LOCKED",
           counter_word(ckd_locked, 0) - lock_before, 1);
    expect("fabric lock leaves CLOCK_DOMAIN.UNLOCKED stable",
           counter_word(ckd_locked, 1) - unlock_before, 0);
    expect("CLOCK_DOMAIN push body equals solicited counters",
           same_from(lock_push, ckd_locked, 38), 1);
  }

  // Let the locally compressed per-descriptor notification limiter reopen
  // before the later GM switch, without exceeding syncReceiptTimeout. Pdelay
  // service keeps the selected peer capable throughout.
  unsigned prove_the_path_trace_refresh_generations(Vmilan_datapath *dut) {
    run_selected(dut, 150000, true);
    const size_t changed_first = tx_frames.size();
    const unsigned gen_a = (axi_read(dut, 0x7E4) >> 4) & 0xF;
    const std::vector<uint64_t> path_b =
        {GMID, PATH_B1, PATH_B2_NEW, PEER_CID};
    announce(dut, 0x7002, path_b);
    unsigned gen_b = gen_a;
    for (int n = 0; n < 64 && gen_b == gen_a; n++) {
      run(dut, 1000);
      gen_b = (axi_read(dut, 0x7E4) >> 4) & 0xF;
    }
    expect("tail-only parent refresh advances generation", gen_b,
           (gen_a + 1) & 0xF);
    expect("tail-only refresh leaves GM stable",
           (static_cast<uint64_t>(axi_read(dut, 0x628)) << 32) | axi_read(dut, 0x624), GMID);
    expect("tail-only refresh leaves parent stable",
           (static_cast<uint64_t>(axi_read(dut, 0x734)) << 32) | axi_read(dut, 0x730),
           PEER_CID);
    run_selected(dut, 200000);
    expect("tail-only refresh emits one GET_AS_PATH push",
           unsolicited_count(changed_first, 0x0028), 1);
    const std::vector<uint8_t> changed_push =
        last_unsolicited(changed_first, 0x0028);
    std::vector<uint8_t> path_new = aecp_xact(
        dut, 0x0028, 0x7104, {0x00, 0x00, 0x00, 0x00});
    expect("tail-only refresh reaches solicited path",
           path_new.size() >= 74 ? be64(path_new, 58) : 0, PATH_B2_NEW);
    expect("changed push body equals current solicited path",
           same_from(changed_push, path_new, 38), 1);

    const size_t identical_first = tx_frames.size();
    announce(dut, 0x7003, path_b);
    run_selected(dut, 200000);
    expect("identical parent refresh keeps generation",
           (axi_read(dut, 0x7E4) >> 4) & 0xF, gen_b);
    expect("identical parent refresh emits no false AS_PATH push",
           unsolicited_count(identical_first, 0x0028), 0);

    // A selected fixed Announce without PathTrace writes no pathTrace (IEEE
    // 802.1AS-2011 10.3.10.2.1 d), FPGA-gPTP #87). Product fabric mode keeps
    // serving path B: the count and generation hold, no GET_AS_PATH push
    // leaves, and the solicited response is path B unchanged. Every gPTP
    // drop counter holding shows the frame reached the engine.
    const size_t absent_first = tx_frames.size();
    const uint32_t drops_w0 = axi_read(dut, 0x7E8);
    const uint32_t drops_e0 = axi_read(dut, 0x7EC);
    announce(dut, 0x7004, {});
    run_selected(dut, 200000);
    expect("TLV-less refresh is neither tapped off nor parser-dropped",
           axi_read(dut, 0x7E8), drops_w0);
    expect("TLV-less refresh is not event-dropped", axi_read(dut, 0x7EC),
           drops_e0);
    const uint32_t asp_kept = axi_read(dut, 0x7E4);
    expect("TLV-less fabric publication keeps the path count",
           asp_kept & 0xF, 5);
    expect("TLV-less refresh keeps fabric path generation",
           (asp_kept >> 4) & 0xF, gen_b);
    expect("TLV-less selection retains scalar GM",
           (static_cast<uint64_t>(axi_read(dut, 0x628)) << 32) | axi_read(dut, 0x624), GMID);
    expect("TLV-less refresh emits no GET_AS_PATH push",
           unsolicited_count(absent_first, 0x0028), 0);
    std::vector<uint8_t> path_kept = aecp_xact(
        dut, 0x0028, 0x7105, {0x00, 0x00, 0x00, 0x00});
    expect("TLV-less GET_AS_PATH serves the kept path B",
           path_kept.size() == path_new.size() &&
               same_from(path_kept, path_new, 38), 1);
    return gen_b;
  }

  // The PathTrace cases above intentionally take longer than one Sync receipt
  // window. Re-establish the selected peer immediately before the GM-switch
  // proof, then reopen the compressed counter-notification limiter while the
  // domain is still locked.
  void prove_the_gm_switch_drives_both_counter_families(Vmilan_datapath *dut,
                                                         unsigned gen_kept) {
    send_sync_pair(dut, 0x7201);
    expect("pre-switch fabric domain is locked", await_fabric_lock(dut), 1);
    run_peer(dut, 150000);

    // The scalar GM remains live independently of PathTrace. Switching to a
    // better master on a TLV-less Announce drives AVB_INFO and GPTP_GM_CHANGED,
    // but writes no pathTrace (FPGA-gPTP #87): the served AS_PATH is path B on
    // both sides, its head still GMID, and therefore stays silent. It also
    // drives the product counter families: AVB_INTERFACE records the GM change,
    // while the discontinuity makes the previously locked CLOCK_DOMAIN unlock.
    const std::vector<uint8_t> avb_ctr_before =
        get_counters(dut, 0x7112, 0x0009);
    const std::vector<uint8_t> ckd_ctr_before =
        get_counters(dut, 0x7113, 0x0024);
    expect("AVB_INTERFACE counters_valid", counter_word(avb_ctr_before, 32),
           0x23);
    pp_ctr_avb_seen = false;
    pp_ctr_ckd_seen = false;
    const size_t empty_gm_first = tx_frames.size();
    const unsigned long gmchg_before =
        dut->rootp->milan_datapath__DOT__ctr_gmchg_r;
    announce(dut, 0x7006, {}, GMID_EMPTY, GMID_EMPTY, 90);
    uint64_t empty_gm = 0;
    for (int n = 0; n < 64 && empty_gm != GMID_EMPTY; n++) {
      run(dut, 1000);
      empty_gm = (static_cast<uint64_t>(axi_read(dut, 0x628)) << 32)
               | axi_read(dut, 0x624);
    }
    expect("TLV-less better Announce changes scalar GM", empty_gm, GMID_EMPTY);
    expect("TLV-less GM switch keeps the path count", axi_read(dut, 0x7E4) & 0xF,
           5);
    expect("TLV-less GM switch spends no path generation",
           (axi_read(dut, 0x7E4) >> 4) & 0xF, gen_kept);
    expect("fabric GM switch asserts CLKV tu hold", axi_read(dut, 0x77C) & 1, 1);
    const MediaTuSeen switch_media =
        await_media_tu(dut, empty_gm_first, 1, 90000);
    expect("GM-switch tu reaches AAF wire", switch_media.aaf, 1);
    expect("GM-switch tu reaches CRF wire", switch_media.crf, 1);
    run_peer(dut, 5000);
    expect("GM switch reaches AVB counter descriptor arbiter",
           pp_ctr_avb_seen, 1);
    expect("GM-switch tu reaches CLOCK_DOMAIN descriptor arbiter",
           pp_ctr_ckd_seen, 1);
    expect("GM switch emits one AVB_INTERFACE GET_COUNTERS push",
           unsolicited_desc_count(empty_gm_first, 0x0009), 1);
    expect("GM-switch tu emits one CLOCK_DOMAIN GET_COUNTERS push",
           unsolicited_desc_count(empty_gm_first, 0x0024), 1);
    const std::vector<uint8_t> avb_ctr_push =
        last_unsolicited_desc(empty_gm_first, 0x0009);
    const std::vector<uint8_t> ckd_ctr_push =
        last_unsolicited_desc(empty_gm_first, 0x0024);
    const std::vector<uint8_t> avb_ctr_after =
        get_counters(dut, 0x7114, 0x0009);
    const std::vector<uint8_t> ckd_ctr_after =
        get_counters(dut, 0x7115, 0x0024);
    expect("GET_COUNTERS records fabric GPTP_GM_CHANGED",
           counter_word(avb_ctr_after, 5) - counter_word(avb_ctr_before, 5), 1);
    expect("GET_COUNTERS records GM-switch CLOCK_DOMAIN.UNLOCKED",
           counter_word(ckd_ctr_after, 1) - counter_word(ckd_ctr_before, 1), 1);
    expect("GM-switch hold has not relocked CLOCK_DOMAIN early",
           counter_word(ckd_ctr_after, 0) - counter_word(ckd_ctr_before, 0), 0);
    expect("AVB counter push body equals solicited counters",
           same_from(avb_ctr_push, avb_ctr_after, 38), 1);
    expect("CLOCK_DOMAIN push body equals solicited counters",
           same_from(ckd_ctr_push, ckd_ctr_after, 38), 1);
    run_selected(dut, 200000);
    expect("TLV-less GM switch emits no false GET_AS_PATH push",
           unsolicited_count(empty_gm_first, 0x0028), 0);
    expect("TLV-less GM switch still emits one GET_AVB_INFO push",
           unsolicited_count(empty_gm_first, 0x0027), 1);
    expect("TLV-less GM switch still increments GPTP_GM_CHANGED",
           dut->rootp->milan_datapath__DOT__ctr_gmchg_r - gmchg_before, 1);
    std::vector<uint8_t> path_kept = aecp_xact(
        dut, 0x0028, 0x710A, {0x00, 0x00, 0x00, 0x00});
    expect("#87 TLV-less GM switch: GET_AS_PATH keeps count five",
           path_kept.size() >= 42 ? be32(path_kept, 38) : 0, 5);
    expect("#87 TLV-less GM switch: GET_AS_PATH entry 0 is still GMID",
           path_kept.size() >= 50 ? be64(path_kept, 42) : 0, GMID);
    expect("#87 TLV-less GM switch: GET_AS_PATH still ends with thisClock",
           path_kept.size() >= 82 ? be64(path_kept, 74) : 0, THIS_CLOCK);
  }

  // Explicit `[GM]` replaces the kept path. A GET_AS_PATH response is held at
  // its count beat, after the first-count snapshot, while an empty PathTrace,
  // {thisClock} (FPGA-gPTP #88), commits; only then are its entries gathered.
  // Its count, entry 0 and entry 1 must remain wholly old while live state and
  // the following read are wholly new: IEEE 1722.1-2021 7.4.41.2 pairs count
  // with path_sequence. Serving the count, entry 0 or entries 1..7 from the
  // live path instead of that snapshot fails here.
  uint32_t prove_explicit_and_withdrawn_path_trace_coherence(
        Vmilan_datapath *dut, unsigned gen_kept) {
    const std::vector<uint64_t> one_path = {GMID_EMPTY};
    const size_t one_first = tx_frames.size();
    announce(dut, 0x7007, one_path, GMID_EMPTY, GMID_EMPTY, 90);
    uint32_t asp_one = axi_read(dut, 0x7E4);
    for (int n = 0; n < 64 && (asp_one & 0xF) != 2; n++) {
      run(dut, 1000);
      asp_one = axi_read(dut, 0x7E4);
    }
    expect("explicit one-entry fabric PathTrace serves count two",
           asp_one & 0xF, 2);
    expect("kept to explicit GM advances generation once",
           (asp_one >> 4) & 0xF, (gen_kept + 1) & 0xF);
    run_selected(dut, 200000);
    expect("kept to explicit GM emits one AS_PATH push",
           unsolicited_count(one_first, 0x0028), 1);
    std::vector<uint8_t> path_one = aecp_xact(
        dut, 0x0028, 0x7106, {0x00, 0x00, 0x00, 0x00});
    expect("explicit one-entry GET_AS_PATH minimum-Ethernet wire length",
           path_one.size(), 60);
    expect("explicit one-entry GET_AS_PATH cdl", path_one.size() >= 18
           ? (((static_cast<unsigned>(path_one[16]) & 7) << 8) | path_one[17]) : 0, 32);
    expect("explicit one-entry GET_AS_PATH count", path_one.size() >= 42
           ? be32(path_one, 38) : 0, 2);
    expect("explicit one-entry GET_AS_PATH head", path_one.size() >= 50
           ? be64(path_one, 42) : 0, GMID_EMPTY);
    expect("explicit one-entry GET_AS_PATH ends with thisClock",
           path_one.size() >= 58 ? be64(path_one, 50) : 0, THIS_CLOCK);

    const uint16_t cut_seq = 0x7107;
    const std::vector<uint8_t> cut_req = aecp_request(
        0x0028, cut_seq, {0x00, 0x00, 0x00, 0x00});
    send_wide(dut, cut_req);
    bool cut_capture = false;
    for (int n = 0; n < 200000 && !cut_capture; n++) {
      tick(dut);
      cut_capture = dut->rootp->milan_datapath__DOT__u_stream_query__DOT__asp_resp_capture_w;
    }
    expect("in-flight fabric response reached first-count snapshot",
           cut_capture, 1);
    const size_t withdraw_first = tx_frames.size();
    const unsigned gen_one = (asp_one >> 4) & 0xF;
    //! The processor gathers every entry within cycles of the count capture,
    //! long before an Announce sent now can commit. So the captured response
    //! is held at its count beat while the independent gPTP plane commits the
    //! empty path: the publication lands after the snapshot and before the
    //! first path-entry request (asp_resp_entry_w), well inside the gather
    //! wait. A gather that had already finished would make an all-old answer
    //! a false green.
    const uint64_t capture_cyc = sim_cyc;
    hold_gsi_beat = true;
    announce(dut, 0x7008, {}, GMID_EMPTY, GMID_EMPTY, 90, true);
    bool withdrew_in_gather = false;
    for (int n = 0; n < 3000 && !withdrew_in_gather; n++) {
      tick(dut);
      withdrew_in_gather =
          dut->rootp->milan_datapath__DOT__gptp_pub_path_count_w == 1;
    }
    hold_gsi_beat = false;
    const bool entry_before_commit = asp_entry_cyc >= capture_cyc;
    printf("[cut] count beat held %llu cycles; commit seen %d; path-entry "
           "request before the commit %d\n",
           static_cast<unsigned long long>(sim_cyc - capture_cyc),
           static_cast<int>(withdrew_in_gather),
           static_cast<int>(entry_before_commit));
    expect("empty path commits after first-count snapshot, before entry gather",
           withdrew_in_gather && !entry_before_commit, 1);
    std::vector<uint8_t> cut_old = await_aecp(dut, cut_seq, 0x0028);
    expect("in-flight response remains wholly old count two",
           cut_old.size() >= 50 ? be32(cut_old, 38) : 0, 2);
    expect("in-flight response remains wholly old GM",
           cut_old.size() >= 50 ? be64(cut_old, 42) : 0, GMID_EMPTY);
    expect("in-flight response remains wholly old: ends with thisClock",
           cut_old.size() >= 58 ? be64(cut_old, 50) : 0, THIS_CLOCK);
    uint32_t asp_withdrawn = axi_read(dut, 0x7E4);
    for (int n = 0; n < 64 && (asp_withdrawn & 0xF) != 1; n++) {
      run(dut, 1000);
      asp_withdrawn = axi_read(dut, 0x7E4);
    }
    expect("empty PathTrace serves count one", asp_withdrawn & 0xF, 1);
    expect("explicit GM to empty path advances generation once",
           (asp_withdrawn >> 4) & 0xF, (gen_one + 1) & 0xF);
    run_selected(dut, 200000);
    expect("explicit GM to empty path emits one AS_PATH push",
           unsolicited_count(withdraw_first, 0x0028), 1);
    const std::vector<uint8_t> withdraw_push =
        last_unsolicited(withdraw_first, 0x0028);
    std::vector<uint8_t> cut_new = aecp_xact(
        dut, 0x0028, 0x7108, {0x00, 0x00, 0x00, 0x00});
    expect("post-cut response is wholly new count one",
           cut_new.size() >= 42 ? be32(cut_new, 38) : ~0u, 1);
    expect("#88 post-cut response is {thisClock}",
           cut_new.size() >= 50 ? be64(cut_new, 42) : 0, THIS_CLOCK);
    expect("empty-path push body equals post-cut solicited response",
           same_from(withdraw_push, cut_new, 38), 1);
    return asp_withdrawn;
  }

  // Drive the complete fixed parent ABI through the response gather and wire
  // formatter. Shortening any wrapper, CSR, snapshot or ordinal loop to the
  // smaller smoke-test path must lose the final identity and fail here.
  void prove_the_maximum_bounded_path_trace(Vmilan_datapath *dut,
                                             uint32_t asp_withdrawn) {
    const size_t max_first = tx_frames.size();
    const unsigned gen_withdrawn = (asp_withdrawn >> 4) & 0xF;
    const std::vector<uint64_t> path_max = {
        GMID_EMPTY, PATH_B1, PATH_B2, PATH_B3,
        PATH_B4, PATH_B5, PATH_B6, PEER_CID};
    announce(dut, 0x7009, path_max, GMID_EMPTY, PEER_CID, 80);
    uint32_t asp_max = axi_read(dut, 0x7E4);
    for (int n = 0; n < 64 && (asp_max & 0xF) != 8; n++) {
      run(dut, 1000);
      asp_max = axi_read(dut, 0x7E4);
    }
    expect("maximum bounded fabric PathTrace serves count eight", asp_max & 0xF,
           8);
    expect("{thisClock} to maximum path advances generation once",
           (asp_max >> 4) & 0xF, (gen_withdrawn + 1) & 0xF);
    run_selected(dut, 200000);
    expect("maximum path emits one GET_AS_PATH push",
           unsolicited_count(max_first, 0x0028), 1);
    expect("maximum path emits no false GET_AVB_INFO push",
           unsolicited_count(max_first, 0x0027), 0);
    const std::vector<uint8_t> max_push =
        last_unsolicited(max_first, 0x0028);
    std::vector<uint8_t> path_max_wire = aecp_xact(
        dut, 0x0028, 0x7109, {0x00, 0x00, 0x00, 0x00});
    expect("maximum GET_AS_PATH wire length", path_max_wire.size(), 106);
    expect("maximum GET_AS_PATH cdl", path_max_wire.size() >= 18
           ? (((static_cast<unsigned>(path_max_wire[16]) & 7) << 8) | path_max_wire[17]) : 0,
           80);
    expect("maximum GET_AS_PATH count", path_max_wire.size() >= 42
           ? be32(path_max_wire, 38) : 0, 8);
    expect("maximum GET_AS_PATH final identity", path_max_wire.size() >= 106
           ? be64(path_max_wire, 98) : 0, PEER_CID);
    expect("maximum push body equals solicited path",
           same_from(max_push, path_max_wire, 38), 1);
  }

  // FPGA-gPTP #88: a path not headed by its grandmaster is served as
  // received. GET_AS_PATH entry 0 is the received head, never the
  // grandmaster identity put in its place, and thisClock still ends it. The
  // Table 5.22 push on a path change is proven above; this solicited read
  // grades the served sequence itself.
  void prove_the_served_head_is_the_received_head(Vmilan_datapath *dut) {
    const unsigned gen_max = (axi_read(dut, 0x7E4) >> 4) & 0xF;
    // The peer's Sync stopped in the leg above, so its port is aged (IEEE
    // 802.1AS-2011 10.3.11, FPGA-gPTP #89); a usable pair clears that first.
    run_selected(dut, 20000);
    announce(dut, 0x710B, {PATH_B3, PEER_CID}, GMID_EMPTY, PEER_CID, 80);
    uint32_t asp_head = axi_read(dut, 0x7E4);
    for (int n = 0; n < 64 && (asp_head & 0xF) != 3; n++) {
      run(dut, 1000);
      asp_head = axi_read(dut, 0x7E4);
    }
    expect("#88 path headed elsewhere serves count three", asp_head & 0xF, 3);
    expect("#88 path headed elsewhere advances generation once",
           (asp_head >> 4) & 0xF, (gen_max + 1) & 0xF);
    expect("#88 path headed elsewhere keeps the scalar GM",
           (static_cast<uint64_t>(axi_read(dut, 0x628)) << 32) | axi_read(dut, 0x624),
           GMID_EMPTY);
    std::vector<uint8_t> path_head = aecp_xact(
        dut, 0x0028, 0x710C, {0x00, 0x00, 0x00, 0x00});
    expect("#88 GET_AS_PATH count three", path_head.size() >= 42
           ? be32(path_head, 38) : 0, 3);
    expect("#88 GET_AS_PATH entry 0 is the received head",
           path_head.size() >= 50 ? be64(path_head, 42) : 0, PATH_B3);
    expect("#88 GET_AS_PATH entry 1 is the parent",
           path_head.size() >= 58 ? be64(path_head, 50) : 0, PEER_CID);
    expect("#88 GET_AS_PATH ends with thisClock",
           path_head.size() >= 66 ? be64(path_head, 58) : 0, THIS_CLOCK);
  }

  // Only entry 0 changes: the count and the tail are equal, so the served
  // sequence differs only in its head. Milan Table 5.22 pushes GET_AS_PATH
  // when the path sequence changes, and the 0x7E4 generation moves with it;
  // a comparator that skips entry 0 misses both. The earlier registration
  // has passed its 7.4.37.2 timeout this late in the leg, so register again;
  // a refused registration fails the push check below.
  void prove_an_entry_zero_change_is_a_path_change(Vmilan_datapath *dut) {
    aecp_xact(dut, 0x0024, 0x710F, {0x00, 0x00, 0x00, 0x00});
    run_selected(dut, 200000);
    const size_t head_first = tx_frames.size();
    const unsigned gen_before = (axi_read(dut, 0x7E4) >> 4) & 0xF;
    announce(dut, 0x710D, {PATH_B2, PEER_CID}, GMID_EMPTY, PEER_CID, 80);
    uint32_t asp_new = axi_read(dut, 0x7E4);
    for (int n = 0; n < 64 && ((asp_new >> 4) & 0xF) == gen_before; n++) {
      run(dut, 1000);
      asp_new = axi_read(dut, 0x7E4);
    }
    expect("entry-0-only change keeps count three", asp_new & 0xF, 3);
    expect("entry-0-only change advances generation once",
           (asp_new >> 4) & 0xF, (gen_before + 1) & 0xF);
    run_selected(dut, 200000);
    expect("entry-0-only change emits one GET_AS_PATH push",
           unsolicited_count(head_first, 0x0028), 1);
    const std::vector<uint8_t> head_push =
        last_unsolicited(head_first, 0x0028);
    std::vector<uint8_t> path_new_head = aecp_xact(
        dut, 0x0028, 0x710E, {0x00, 0x00, 0x00, 0x00});
    expect("entry-0-only change: GET_AS_PATH count three",
           path_new_head.size() >= 42 ? be32(path_new_head, 38) : 0, 3);
    expect("entry-0-only change: GET_AS_PATH serves the new entry 0",
           path_new_head.size() >= 50 ? be64(path_new_head, 42) : 0, PATH_B2);
    expect("entry-0-only change: GET_AS_PATH keeps entry 1",
           path_new_head.size() >= 58 ? be64(path_new_head, 50) : 0, PEER_CID);
    expect("entry-0-only change: GET_AS_PATH keeps thisClock last",
           path_new_head.size() >= 66 ? be64(path_new_head, 58) : 0,
           THIS_CLOCK);
    expect("entry-0-only push body equals solicited path",
           same_from(head_push, path_new_head, 38), 1);
  }

  //! FPGA-gPTP #120: the magnitude of the -150 ns lower bound (the engine's
  //! NPD_LO_C, the project's own bound; 802.1AS has none)
  static constexpr int64_t kDelayLowerNs = 150;
  //! FPGA-gPTP #109: the magnitude of the -800 ns floor under the engine's
  //! signed stored and published word
  static constexpr int64_t kDelayFloorNs = 800;
  //! how near the engine's signed delay must be to the unfloored prediction
  //! (it absorbs the harness's estimate of t4)
  static constexpr int64_t kDelayNearNs = 32;
  //! the engine's signed link delay word, before the public bank's clamp
  static int64_t engine_delay(const Vmilan_datapath *dut) {
    return static_cast<int32_t>(dut->rootp->milan_datapath__DOT__g_gptp_plane__DOT__u_gptp_shadow__DOT__u_engine__DOT__pub_pdelay_r);
  }
  //! Serve the peer until it has answered one more request and the plane has
  //! read the answer; false when no request came.
  bool answer_one_request(Vmilan_datapath *dut) {
    const int before = pd_answers;
    for (uint64_t n = 0; n < 10000000ull && pd_answers == before; n++) {
      tick(dut);
      if ((n & 255) == 0) service_pdelay(dut);
    }
    run(dut, 10000);
    return pd_answers > before;
  }
  //! The engine's signed delay is the peer's prediction: exactly the floor
  //! for a prediction below it, else within kDelayNearNs.
  bool engine_stores_the_prediction(const Vmilan_datapath *dut) const {
    const int64_t want = pd_expect + pd_bias;
    const int64_t got = engine_delay(dut);
    printf("the engine stores %lld ns, the prediction is %lld ns\n",
           static_cast<long long>(got), static_cast<long long>(want));
    if (want < -kDelayFloorNs) return got == -kDelayFloorNs;
    return got >= want - kDelayNearNs && got <= want + kDelayNearNs;
  }
  //! FPGA-gPTP #109 and #120 at the product's public faces. The engine
  //! keeps a negative computed delay signed (floored at -800 ns). From
  //! -150 ns up it is a good exchange (Milan v1.2 4.2.6.2.7 requires -80 to
  //! 0 ns to keep asCapable); below -150 ns it clears asCapable, and two
  //! good exchanges in a row requalify the port. Every public consumer is
  //! unsigned: each delay reads 0 in the CSR and byte-exact in
  //! GET_AVB_INFO, kept or not. The peer presents each delay through the
  //! real tap, MAC launch record and PHC, so the delay the plane computes
  //! is predicted, not exact: the trials stay clear of the -150 ns boundary,
  //! which gptp_plane grades to the nanosecond.
  void prove_every_negative_delay_reads_zero_publicly(Vmilan_datapath *dut) {
    uint16_t seq = 0x7140;
    const int64_t target_before = pd_target;
    for (const int64_t d : {int64_t{-3}, int64_t{-80}, int64_t{-81},
                            int64_t{-263}, int64_t{-5000000}}) {
      const bool kept = d >= -kDelayLowerNs;
      const std::string tag = std::string(kept ? "[#109]" : "[#120]") +
          " delay " + std::to_string(static_cast<long long>(d)) + " ns: ";
      const auto check = [&](const char *what, uint64_t got, uint64_t exp) {
        expect((tag + what).c_str(), got, exp);
      };
      //! `pd_expect` is the model's prediction, so the peer's residence is
      //! biased by what the plane measures beside it
      pd_target = d - pd_bias - (pd_expect - pd_target);
      check("the exchange is answered", answer_one_request(dut), 1);
      printf("%s", tag.c_str());
      check("the engine's signed delay is the prediction, floored at -800 ns",
            engine_stores_the_prediction(dut), 1);
      check("harness precondition: the peer presents a negative delay",
            pd_expect + pd_bias < 0, 1);
      check("the public CSR reads 0", axi_read(dut, 0x6E4), 0);
      check(kept ? "asCapable kept" : "asCapable clears",
            (axi_read(dut, 0x77C) >> 16) & 1, kept ? 1 : 0);
      aecp_scan = tx_frames.size();
      const std::vector<uint8_t> avb =
          aecp_xact(dut, 0x0027, seq++, {0x00, 0x09, 0x00, 0x00});
      check("GET_AVB_INFO SUCCESS", aecp_status(avb), 0);
      check("GET_AVB_INFO propagation delay reads 0",
            avb.size() >= 54 ? be32(avb, 50) : ~0u, 0);
      if (kept) continue;
      //! The next trial, and the phases after this one, start capable: two
      //! good exchanges in a row requalify the port. They present the delay
      //! from before the trials, -40 ns, so the public word stays 0.
      pd_target = target_before;
      for (int k = 1; k <= 2; k++) {
        const std::string ex = "ordinary exchange " + std::to_string(k) + ": ";
        check((ex + "it is answered").c_str(), answer_one_request(dut), 1);
        printf("%s%s", tag.c_str(), ex.c_str());
        check((ex + "the engine's signed delay is the prediction").c_str(),
              engine_stores_the_prediction(dut), 1);
        check((ex + "the public CSR reads 0").c_str(), axi_read(dut, 0x6E4), 0);
        check((ex + (k == 1 ? "asCapable still clear"
                            : "it requalifies the port")).c_str(),
              (axi_read(dut, 0x77C) >> 16) & 1, k == 1 ? 0 : 1);
      }
    }
    pd_target = target_before;
  }

  //! FPGA-gPTP #126 at the product's public faces: the peer's clock steps back
  //! by 10 ms between two responses, within a rate window of 16 ms. The engine
  //! refuses the ratio and counts that exchange as one lost response, so the
  //! last good delay and asCapable stand. An engine that takes the step for a
  //! rate computes a delay below -150 ns here and clears asCapable.
  void prove_a_neighbor_clock_step_keeps_ascapable(Vmilan_datapath *dut) {
    const int64_t target_before = pd_target;
    pd_target = 600;
    expect("[#126] the exchange before the step is answered",
           answer_one_request(dut), 1);
    const uint32_t delay = axi_read(dut, 0x6E4);
    expect("[#126] harness precondition: the public delay is not 0",
           delay != 0, 1);
    //! another delay, so that a held one and a fresh one read differently
    pd_target = 700;
    pd_ahead_ns -= 10000000;
    expect("[#126] the exchange across the step is answered",
           answer_one_request(dut), 1);
    expect("[#126] a neighbor's clock step keeps asCapable",
           fabric_ascapable(dut), 1);
    expect("[#126] the last good delay stays public", axi_read(dut, 0x6E4),
           delay);
    pd_target = 500;
    expect("[#126] the exchange after the step is answered",
           answer_one_request(dut), 1);
    expect("[#126] the exchange after the step is measured again",
           engine_stores_the_prediction(dut), 1);
    expect("[#126] asCapable stands after it", fabric_ascapable(dut), 1);
    pd_target = target_before;
  }

  //! The engine measures the link in the neighbor's time, so it multiplies its
  //! own turnaround by the neighborRateRatio (IEEE 802.1AS-2020 11.2.19.3.4).
  //! This peer runs 300 ppm fast and answers after 1 ms of PHC time: with the
  //! ratio unused the delay is 150 ns short, far over kDelayNearNs.
  void prove_the_rate_ratio_corrects_the_delay(Vmilan_datapath *dut) {
    const int64_t target_before = pd_target;
    const uint64_t answer_before = pd_answer_cyc;
    pd_target = 600;
    pd_fast_from_ns = phc_ns(dut);
    pd_fast_ppm = 300;
    //! the rate window from this exchange to the next lies wholly in the new rate
    expect("[rate ratio] the exchange that opens the window is answered",
           answer_one_request(dut), 1);
    pd_answer_cyc = 1000000 / 8;
    expect("[rate ratio] the late answer of the fast peer arrives",
           answer_one_request(dut), 1);
    expect("[rate ratio] the delay is corrected by the neighborRateRatio",
           engine_stores_the_prediction(dut), 1);
    expect("[rate ratio] asCapable stands", fabric_ascapable(dut), 1);
    //! back to the PHC's rate from where the peer's clock is now, without a step
    pd_ahead_ns += static_cast<uint64_t>(
        peer_gain(static_cast<int64_t>(phc_ns(dut) - pd_fast_from_ns)));
    pd_fast_ppm = 0;
    pd_answer_cyc = answer_before;
    pd_target = target_before;
  }

  // ---- FPGA-gPTP #94: the engine's portEnabled is eff_link ---------------
  //! fabric cycles per gPTP millisecond and per Pdelay_Req interval at this
  //! leg's 2 MHz clock (the engine's timer counts these, not kPpMsCyc)
  static constexpr uint64_t kGptpMsCyc = 2000;
  static constexpr uint64_t kIntervalCyc = 1000 * kGptpMsCyc;
  //! the second responder of the storm shape
  static constexpr uint64_t SECOND_CID = 0x0080E1FFFE445566ull;

  static bool is_pdreq(const std::vector<uint8_t> &f) {
    return f.size() >= 54 && f[12] == 0x88 && f[13] == 0xF7
        && (f[14] & 0xF) == 0x2;
  }

  bool fabric_ascapable(Vmilan_datapath *dut) {
    return ((axi_read(dut, 0x77C) >> 16) & 1) != 0;
  }

  //! Serve the peer, polling every 50 ms, until asCapable reads `want`.
  bool await_ascapable(Vmilan_datapath *dut, bool want, unsigned polls) {
    for (unsigned n = 0; n < polls; n++) {
      if (fabric_ascapable(dut) == want) return true;
      run_peer(dut, 50 * kGptpMsCyc);
    }
    return fabric_ascapable(dut) == want;
  }

  //! the cycle the first beat of the `k`-th Pdelay_Req from frame `first` on
  //! reached the MAC, or all ones
  uint64_t pdreq_cyc(size_t first, size_t k) const {
    for (size_t i = first; i < tx_frames.size(); i++)
      if (is_pdreq(tx_frames[i]) && k-- == 0) return tx_sof_ns[i] / 8;
    return ~0ull;
  }

  //! Serve the peer until a Pdelay_Req from frame `first` on has reached the
  //! MAC, at most `cycles`; its cycle, or all ones
  uint64_t await_pdreq(Vmilan_datapath *dut, size_t first, uint64_t cycles) {
    for (uint64_t n = 0; n < cycles && pdreq_cyc(first, 0) == ~0ull;
         n += kGptpMsCyc)
      run_peer(dut, kGptpMsCyc);
    return pdreq_cyc(first, 0);
  }

  //! The storm: two identities answer each request until the cease drops
  //! asCapable (Milan v1.2 4.2.6.2.5). The cycle of the last request it
  //! answered before the cease, or all ones.
  uint64_t cease_on_two_responders(Vmilan_datapath *dut) {
    const size_t first = tx_frames.size();
    pd_second = SECOND_CID;
    const bool ceased = await_ascapable(dut, false, 200);
    pd_second = 0;
    uint64_t last = ~0ull;
    for (size_t i = first; ceased && i < tx_frames.size(); i++)
      if (is_pdreq(tx_frames[i])) last = tx_sof_ns[i] / 8;
    return last;
  }

  // The LINK_CTRL[0] toggle above cleared eff_link, so the plane's port was
  // NOT_ENABLED for it (IEEE 802.1AS-2011 10.2.4.11, Figure 11-8): asCapable
  // fell and the peer's vector with it. Two fresh exchanges re-earn it
  // (Milan v1.2 4.2.6.2.4) and the peer is selected again, Sync-fed, before
  // the Sync phase. Setup only: the #94 phases at the end grade the port.
  void re_earn_the_port_after_the_link_returns(Vmilan_datapath *dut) {
    await_ascapable(dut, true, 100);
    announce(dut, 0x7001, {GMID, PATH_B1, PATH_B2, PEER_CID});
    for (int n = 0; n < 32 && axi_read(dut, 0x624) !=
         static_cast<uint32_t>(GMID); n++)
      run(dut, 1000);
    send_sync_pair(dut, selected_sync_seq_++);
  }

  // A link loss is portEnabled FALSE, so asCapable falls at once rather than
  // at the fifth lost response, 4 s on. The return's edge is taken before the
  // next phase reads asCapable, so that phase's TRUE is one earned after it.
  void prove_ascapable_falls_at_a_link_loss(Vmilan_datapath *dut) {
    expect("#94 asCapable is TRUE before the link loss",
           await_ascapable(dut, true, 100), 1);
    dut->i_link_up = 0;
    run(dut, 2 * kGptpMsCyc);
    expect("#94 asCapable falls at link loss", fabric_ascapable(dut), 0);
    run(dut, 500 * kGptpMsCyc);
    dut->i_link_up = 1;
    run(dut, 2 * kGptpMsCyc);
  }

  // eff_link is the PHY link AND LINK_CTRL[0], the firmware's link
  // qualification, AND the link guard's estimate; each term is portEnabled's
  // (IEEE 802.1AS-2011 10.2.4.11). With the PHY link up, LINK_CTRL[0] alone
  // withdrawn clears asCapable at once too.
  void prove_ascapable_falls_when_link_ctrl_withdraws_the_link(
      Vmilan_datapath *dut) {
    expect("#94 asCapable is TRUE before LINK_CTRL[0] withdraws the link",
           await_ascapable(dut, true, 100), 1);
    axi_write(dut, 0x71C, 0u);
    run(dut, 2 * kGptpMsCyc);
    expect("#94 asCapable falls when LINK_CTRL[0] withdraws the link",
           fabric_ascapable(dut), 0);
    run(dut, 500 * kGptpMsCyc);
    axi_write(dut, 0x71C, 1u);
    run(dut, 2 * kGptpMsCyc);
  }

  // Inside the cease, 1.3 s into its 3 s countdown, the link drops for
  // 0.5 s. The toggle ends the cease (4.2.6.2.5), and the first Pdelay_Req
  // reaches the MAC within one interval of the link's return.
  void prove_a_link_loss_inside_the_cease_ends_it(Vmilan_datapath *dut) {
    await_ascapable(dut, true, 100);
    const uint64_t last = cease_on_two_responders(dut);
    run_peer(dut, 1300 * kGptpMsCyc);
    dut->i_link_up = 0;
    run_peer(dut, 500 * kGptpMsCyc);
    const size_t first = tx_frames.size();
    dut->i_link_up = 1;
    const uint64_t back = sim_cyc;
    const uint64_t req = await_pdreq(dut, first, 2 * kIntervalCyc);
    expect("#94 a link loss inside the cease ends it: a Pdelay_Req within "
           "one interval of the return", last != ~0ull && req != ~0ull &&
           req - back <= kIntervalCyc, 1);
  }

  // Without a link loss the countdown is the exit, as before #94: the beat
  // that ceases sends nothing, three beats count down (this leg's 3 s
  // image), the last resumes, the next sends. The first request after the
  // cease follows the last before it by 5 s (302 s at the 5-minute default).
  void prove_the_cease_countdown_exit_is_unchanged(Vmilan_datapath *dut) {
    await_ascapable(dut, true, 100);
    const uint64_t last = cease_on_two_responders(dut);
    const size_t first = tx_frames.size();
    const uint64_t req = await_pdreq(dut, first, 7 * kIntervalCyc);
    expect("#94 the cease countdown exit is unchanged: 5 s from the last "
           "request", last != ~0ull && req != ~0ull &&
           req - last >= 5 * kIntervalCyc - kGptpMsCyc &&
           req - last <= 5 * kIntervalCyc + kGptpMsCyc, 1);
  }

  //! KL_link_guard's DEAD_CYC_C, which the datapath leaves at its default:
  //! the cycles without a receive-clock transition that declare it dead
  static constexpr uint64_t kGuardDeadCyc = 4096;

  // The guard's estimate is eff_link's third term: the receive clock, which
  // this leg never ran, so the guard was never armed. One transition arms
  // it; after DEAD_CYC_C cycles with no other the guard declares the clock
  // dead, eff_link falls and asCapable with it. This phase runs last: the
  // guard then starts its MAC recovery for a clock that never returns here.
  void prove_ascapable_falls_when_the_guard_loses_the_receive_clock(
      Vmilan_datapath *dut) {
    expect("#94 asCapable is TRUE before the guard loses the receive clock",
           await_ascapable(dut, true, 100), 1);
    dut->i_ethrx_tgl ^= 1;
    run(dut, kGuardDeadCyc + 2 * kGptpMsCyc);
    expect("#94 asCapable falls when the guard loses the receive clock",
           fabric_ascapable(dut), 0);
  }

  // ---- issue #207: the three drop counters through the real CSR route ----
  // Each counter moves through its own refusing stage, injected at the MAC
  // RX seam and read at 0x7E8/0x7EC over the same AXI path software uses.
  void prove_the_three_drop_counters_through_the_csr(Vmilan_datapath *dut) {
    auto *root = dut->rootp;
    {
      // a) the parser refuses a foreign-domain Sync: only [15:0] of 0x7E8
      //    moves (gPTP is domain 0; the donor parser drops the header).
      uint32_t w0 = axi_read(dut, 0x7E8);
      uint32_t e0 = axi_read(dut, 0x7EC);
      Frame fd = ptp(0x0, 0x5107, 0, 0x0208, 10);
      fd.ts(0);
      fd.b[18] = 5;                       // domainNumber, frame byte 14+4
      send_wide(dut, fd.b);
      run(dut, 3000);
      uint32_t w1 = axi_read(dut, 0x7E8);
      uint32_t e1 = axi_read(dut, 0x7EC);
      expect("foreign domain moves the parser count",
             static_cast<uint16_t>((w1 & 0xFFFF) - (w0 & 0xFFFF)) >= 1, 1);
      expect("foreign domain leaves the tap count", w1 >> 16, w0 >> 16);
      expect("foreign domain leaves the event count", e1, e0);

      // b) a full queue refuses the next accepted frame's event: only 0x7EC
      //    moves. The four-deep level is held full around exactly one valid
      //    Sync - the same poke-the-corner idiom as the merge-stall arms. A
      //    forced level makes every slot look live, so dispatch must not be
      //    able to pop inside the window: s1's Pdelay_Resp is held at the MAC
      //    and s1b, a second real Pdelay_Req, waits at the queue head behind
      //    s1's response claim (FPGA-gPTP #89: no stale entry runs, so what
      //    it would run cannot decide this arm or any after it). The level is
      //    forced to four on every cycle until s2's event has arrived; both
      //    pointers must then equal their values before the window, and the
      //    level is restored to its own, so the engine is left as found.
      auto *eng = &root->milan_datapath__DOT__g_gptp_plane__DOT__u_gptp_shadow__DOT__u_engine__DOT__evq_lvl_r;
      const auto &evq_rp = root->milan_datapath__DOT__g_gptp_plane__DOT__u_gptp_shadow__DOT__u_engine__DOT__evq_rp_r;
      const auto &evq_wp = root->milan_datapath__DOT__g_gptp_plane__DOT__u_gptp_shadow__DOT__u_engine__DOT__evq_wp_r;
      const auto &resp_claim = root->milan_datapath__DOT__g_gptp_plane__DOT__u_gptp_shadow__DOT__u_engine__DOT__resp_claim_valid_r;
      dut->m_axis_mac_tx_tready = 0;
      Frame s1 = ptp(0x2, 0x5108, 0, 0x0000, 20);
      s1.u64(0); s1.u16(0); s1.ts(0);
      s1.b.resize(68);
      send_wide(dut, s1.b);
      for (int n = 0; n < 20000 && !resp_claim; n++)
        run(dut, 1);                      // s1's response is claimed, held
      Frame s1b = ptp(0x2, 0x510A, 0, 0x0000, 20);
      s1b.u64(0); s1b.u16(0); s1b.ts(0);
      s1b.b.resize(68);
      send_wide(dut, s1b.b);
      for (int n = 0; n < 20000 && *eng == 0; n++)
        run(dut, 1);                      // s1b now waits at the head
      const unsigned lvl0 = *eng;
      const unsigned rp0 = evq_rp;
      const unsigned wp0 = evq_wp;
      *eng = 4; dut->eval();              // queue reads full; pushes refused
      Frame s2 = ptp(0x0, 0x5109, 0, 0x0208, 10);
      s2.ts(0);
      send_wide(dut, s2.b);
      for (int n = 0; n < 400; n++) {     // s2's event arrives against full
        *eng = 4; dut->eval();
        run(dut, 1);
      }
      const unsigned rp1 = evq_rp;
      const unsigned wp1 = evq_wp;
      *eng = static_cast<uint8_t>(lvl0);
      dut->eval();
      printf("[#207] full-queue window: level %u, rp %u->%u, wp %u->%u\n",
             lvl0, rp0, rp1, wp0, wp1);
      uint32_t w2 = axi_read(dut, 0x7E8);
      uint32_t e2 = axi_read(dut, 0x7EC);
      expect("a full queue moves only the event count",
             static_cast<uint16_t>(e2 - e1) >= 1, 1);
      expect("the full-queue refusal leaves the parser count",
             w2 & 0xFFFF, w1 & 0xFFFF);
      expect("the full-queue refusal leaves the tap count", w2 >> 16, w1 >> 16);
      expect("the full-queue window pops and pushes no event",
             rp1 == rp0 && wp1 == wp0, 1);
      dut->m_axis_mac_tx_tready = 1;      // release the held response
      run(dut, 4000);                     // drain the real backlog

      // c) a back-to-back burst overruns the 2 KB tap FIFO: the shed frames
      //    are counted at 0x7E8[31:16] and, having never reached the parser,
      //    cannot move [15:0]. Forty 130-octet Syncs are ~5.6 KB against a
      //    2 KB FIFO drained byte-serially. Delivered frames may pile
      //    events; the event counter is deliberately unasserted here.
      for (int k = 0; k < 40; k++) {
        Frame sy = ptp(0x0, static_cast<uint16_t>(0x6000 + k), 0, 0x0208, 96);
        sy.ts(0);
        for (int i = 0; i < 86; i++) sy.u8(static_cast<uint8_t>(i));
        send_wide(dut, sy.b);
      }
      run(dut, 6000);
      uint32_t w3 = axi_read(dut, 0x7E8);
      expect("a burst moves the tap count", static_cast<uint16_t>((w3 >> 16) - (w2 >> 16)) >= 1, 1);
      expect("shed frames never reach the parser count",
             w3 & 0xFFFF, w2 & 0xFFFF);
    }
  }

  //! One PTP timestamp field off the wire: 48-bit seconds then 32-bit
  //! nanoseconds, big-endian, as IEEE Std 1588 5.3.3 defines the type.
  static uint64_t wire_ts_ns(const std::vector<uint8_t> &f, size_t off) {
    uint64_t sec = 0;
    for (int i = 0; i < 6; i++) sec = (sec << 8) | f[off + i];
    uint64_t ns = 0;
    for (int i = 0; i < 4; i++) ns = (ns << 8) | f[off + 6 + i];
    return sec * 1000000000ull + ns;
  }

  //! The gPTP frame of this messageType and sequenceId the DUT put on the
  //! MAC transmit boundary, if it sent one. Wire offsets: EtherType at 12,
  //! the PTP header at 14, so messageType is the low nibble of 14 and
  //! sequenceId is the 16-bit field at 44; the message body starts at 48.
  bool tx_of(unsigned type, uint16_t seq, std::vector<uint8_t> *out) const {
    for (const std::vector<uint8_t> &f : tx_frames) {
      if (f.size() < 58 || f[12] != 0x88 || f[13] != 0xF7) continue;
      if ((f[14] & 0xF) != type) continue;
      if (static_cast<uint16_t>((f[44] << 8) | f[45]) != seq) continue;
      *out = f;
      return true;
    }
    return false;
  }

  //! [T-LAT] THE BOARD'S TIMESTAMP LATENCY CORRECTIONS, on the wire, in
  //! both directions (issue #358).
  //!
  //! The bench finding of 2026-09-20 measured the DUT's ingress-late plus
  //! egress-early stamp error as a SUM, from outside. Neither half can be
  //! measured from one tap clock, so the fabric applies two declared
  //! per-board constants and THIS check is what proves each one reaches the
  //! stamp it is meant for, separately, at the value the configuration
  //! declared.
  //!
  //! WHY THE RESPONDER EXCHANGE AND NOT THE INITIATOR ONE. As the initiator
  //! the DUT publishes only a mean delay, in which the two corrections are
  //! already summed and halved - a swap of the two constants would pass.
  //! As the RESPONDER it puts both of its own stamps on the wire: the
  //! Pdelay_Resp carries `requestReceiptTimestamp` (t2, an arrival stamp)
  //! and the Pdelay_Resp_Follow_Up carries `responseOriginTimestamp` (t3, a
  //! launch stamp), IEEE Std 802.1AS 11.4.3 and 11.4.4. So the two
  //! directions are graded against two independent harness references: t2
  //! against the PHC this harness read at the first accepted beat of its
  //! own request, and t3 against the launch its own observer reported for
  //! the response.
  //!
  //! AND WHY THE DISTANCE IS GRADED AS WELL AS THE SHIFT. The two
  //! differences also ARE the D2 digital measurement: printed as cycles of
  //! this leg's PHC tick, pinned as constants, and therefore a ratchet. A
  //! later change that moves either stamp point one register earlier or
  //! later fails this check rather than quietly changing what the board
  //! constants are supposed to absorb.
  void prove_the_board_latency_corrections_reach_both_stamps(
      Vmilan_datapath *dut) {
    constexpr uint16_t kSeq = 0x5801;
    Frame request = ptp(0x2, kSeq, 0, 0x0000, 20);
    request.ts(0);
    request.u64(0); request.u16(0);
    send_wide(dut, request.b);
    const uint64_t req_arrival = rx_sof_phc;
    const uint64_t req_arr_cyc = rx_sof_cyc;

    //! Give the plane time to answer and its observer time to report the
    //! response's launch. A response the observer has not reported yet has
    //! no reconstructed t3 to publish, so the Follow_Up simply has not been
    //! sent; waiting is the only correct thing to do.
    std::vector<uint8_t> resp;
    std::vector<uint8_t> fup;
    uint64_t resp_launch = 0;
    for (int n = 0; n < 400; n++) {
      run_peer(dut, 2000);
      if (tx_of(0x3, kSeq, &resp) && tx_of(0xA, kSeq, &fup)
          && observer.t1_of(0x3, kSeq, &resp_launch))
        break;
    }
    expect("[T-LAT] the DUT answered the Pdelay_Req it was sent",
           tx_of(0x3, kSeq, &resp) ? 1 : 0, 1);
    expect("[T-LAT] the DUT sent the two-step Follow_Up",
           tx_of(0xA, kSeq, &fup) ? 1 : 0, 1);
    expect("[T-LAT] this harness's observer reported the response launch",
           observer.t1_of(0x3, kSeq, &resp_launch) ? 1 : 0, 1);
    if (resp.size() < 58 || fup.size() < 58 || resp_launch == 0) return;

    const uint64_t t2 = wire_ts_ns(resp, 48);
    const uint64_t t3 = wire_ts_ns(fup, 48);
    //! The DUT's arrival stamp is LATE of the boundary by the digital
    //! distance and EARLY of it again by the correction it applies, so what
    //! the harness sees is one number carrying both. It is graded as one
    //! number for that reason: splitting it here would need the plane's own
    //! internals, which is the thing under test.
    const int64_t ing_gap = static_cast<int64_t>(req_arrival)
                          - static_cast<int64_t>(t2);
    const int64_t egr_gap = static_cast<int64_t>(t3)
                          - static_cast<int64_t>(resp_launch);
    printf("[T-LAT] ingress: boundary PHC %llu ns (cycle %llu), t2 %llu ns, "
           "gap %lld ns = %lld cycles (pinned digital %lld ns + configured "
           "%lld ns)\n",
           static_cast<unsigned long long>(req_arrival),
           static_cast<unsigned long long>(req_arr_cyc),
           static_cast<unsigned long long>(t2),
           static_cast<long long>(ing_gap),
           static_cast<long long>(ing_gap / kPhcTickNs),
           static_cast<long long>(kRxStampLagNs),
           static_cast<long long>(kLatIngNs));
    printf("[T-LAT] egress: observed launch %llu ns, t3 %llu ns, "
           "gap %lld ns = %lld cycles (configured %lld ns)\n",
           static_cast<unsigned long long>(resp_launch),
           static_cast<unsigned long long>(t3),
           static_cast<long long>(egr_gap),
           static_cast<long long>(egr_gap / kPhcTickNs),
           static_cast<long long>(kLatEgrNs));
    expect("[T-LAT] ingress stamp = boundary - digital - correction",
           static_cast<uint64_t>(ing_gap),
           static_cast<uint64_t>(kRxStampLagNs + kLatIngNs));
    expect("[T-LAT] egress stamp = observed launch + correction",
           static_cast<uint64_t>(egr_gap),
           static_cast<uint64_t>(kLatEgrNs));
    //! The two constants are UNEQUAL in the corrected leg, so this refuses a
    //! build that applied one of them to both stamps or swapped them - the
    //! failure a summed measurement cannot see.
    expect("[T-LAT] the two directions carry different corrections",
           (kLatIngNs == kLatEgrNs) ? 1 : (ing_gap != egr_gap ? 1 : 0), 1);
    //! ...and the applied pair is PUBLISHED, so a controller host reads what
    //! the fabric is doing rather than what a file elsewhere says (0x7F0).
    expect("[T-LAT] GPTP_LAT publishes the applied pair",
           axi_read(dut, 0x7F0),
           (static_cast<uint32_t>(kLatIngNs) << 16)
             | static_cast<uint32_t>(kLatEgrNs));
  }

  // Keep answering Pdelay while the selected peer's Announce expires.
  // The resulting GM Sync/Follow_Up and one peer request exercise all five
  // Ethernet TX types at the MAC boundary (11.4.2.3/Table 11-4).
  void emit_every_gptp_tx_flag_type(Vmilan_datapath *dut) {
    Frame request = ptp(0x2, 0x7A00, 0, 0x0000, 20);
    request.ts(0);
    request.u64(0); request.u16(0);
    send_wide(dut, request.b);
    run_peer(dut, 8000000);
  }

  //! [CA] THE DUT'S OWN ANNOUNCE CARRIES ITS CONFIG'S clockAccuracy (#843).
  //! After the peer's Announce expires the plane is grandmaster and every
  //! Announce at the MAC boundary is its own. grandmasterClockQuality is
  //! message offset 48, frame octets 62..65 behind the 14-octet Ethernet
  //! header, and clockAccuracy is its second octet, frame octet 63 (IEEE
  //! 802.1AS-2011 10.5.3.2.3, Table 10-7).
  void prove_the_announce_carries_the_config_clock_accuracy() {
    unsigned announces = 0;
    unsigned wrong = 0;
    uint32_t last_cq = 0;
    for (const std::vector<uint8_t> &f : tx_frames) {
      if (f.size() < 66 || f[12] != 0x88 || f[13] != 0xF7
          || (f[14] & 0xF) != 0xB)
        continue;
      announces++;
      last_cq = (static_cast<uint32_t>(f[62]) << 24)
              | (static_cast<uint32_t>(f[63]) << 16)
              | (static_cast<uint32_t>(f[64]) << 8) | f[65];
      if (f[63] != kClockAccuracy) wrong++;
    }
    printf("[CA] %u DUT Announce frame(s); last clockQuality 0x%08X, "
           "expected clockAccuracy 0x%02X\n", announces,
           static_cast<unsigned>(last_cq), kClockAccuracy);
    expect("[CA] the DUT announced as grandmaster", announces > 0 ? 1 : 0, 1);
    expect("[CA] every DUT Announce carries the config's clockAccuracy",
           wrong, 0);
  }

  int report() {
    milan::tb::GptpTxFlags tx_flags;
    for (const auto& frame : tx_frames) tx_flags.observe(frame);
    tx_flags.report([this](const char* name, uint64_t got, uint64_t expected) {
      expect(name, got, expected);
    }, milan::tb::GptpTxFlags::all_types);

    printf("%d checks: %d PASS, %d FAIL\n", checks, checks - fails, fails);
    return fails ? 1 : 0;
  }
};

int GptpPlaneHarness::run() {
  expect("shipping AEM image generated", load_shipping_aemi(), 1);
  const milan::tb::Model<Vmilan_datapath> model;
  Vmilan_datapath *const dut = model.get();

  bind_trunk_wires(dut);
  bring_the_plane_out_of_reset(dut);
  prove_the_retired_publication_writes_are_inert(dut);
  prove_the_trunk_ranks_the_higher_class_first();
  prove_the_gptp_merge_verdicts_reach_lane_four(dut);
  prove_the_boot_pdelay_req_reaches_the_mac(dut);
  answer_pdelay_until_ascapable_and_grade_the_delay(dut);
  publish_the_peer_announce_into_the_live_bank(dut);
  start_the_boot_restore_walk(dut);
  grade_the_committed_bank_on_the_aecp_wire(dut);
  prove_uncertainty_stamps_both_media_wires(dut);
  prove_a_registered_controller_sees_no_retired_dirt(dut);
  prove_the_per_descriptor_one_second_limiter(dut);
  re_earn_the_port_after_the_link_returns(dut);
  prove_the_sync_lock_reaches_the_clock_domain_counters(dut);
  const unsigned gen_kept = prove_the_path_trace_refresh_generations(dut);
  prove_the_gm_switch_drives_both_counter_families(dut, gen_kept);
  const uint32_t asp_withdrawn =
      prove_explicit_and_withdrawn_path_trace_coherence(dut, gen_kept);
  prove_the_maximum_bounded_path_trace(dut, asp_withdrawn);
  prove_the_three_drop_counters_through_the_csr(dut);
  prove_the_board_latency_corrections_reach_both_stamps(dut);
  emit_every_gptp_tx_flag_type(dut);
  prove_the_announce_carries_the_config_clock_accuracy();
  prove_the_served_head_is_the_received_head(dut);
  prove_an_entry_zero_change_is_a_path_change(dut);
  prove_every_negative_delay_reads_zero_publicly(dut);
  prove_a_neighbor_clock_step_keeps_ascapable(dut);
  prove_the_rate_ratio_corrects_the_delay(dut);
  prove_ascapable_falls_at_a_link_loss(dut);
  prove_ascapable_falls_when_link_ctrl_withdraws_the_link(dut);
  prove_a_link_loss_inside_the_cease_ends_it(dut);
  prove_the_cease_countdown_exit_is_unchanged(dut);
  prove_ascapable_falls_when_the_guard_loses_the_receive_clock(dut);
  prove_each_trunk_input_carries_its_source(dut);
  prove_the_control_fifo_drop_reaches_lane_five(dut);

  return report();
}

}  // namespace

int main(int argc, char **argv) {
  Verilated::commandArgs(argc, argv);
  GptpPlaneHarness harness;
  return harness.run();
}
