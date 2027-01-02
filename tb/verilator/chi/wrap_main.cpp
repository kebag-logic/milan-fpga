// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// KL_chi_top (#1096): the control host interface window as a shell builds it,
// read and written by a host model on its bus slave (Wishbone or AXI4-Lite),
// with an AXI4-Lite slave model on the CSR master and an AXI4 slave model on
// the record mover's memory port. Every offset, field, key and table comes
// from the generated C headers (chi_contract.h, mbx_contract.h), so this bench
// reads the window the way a host does. The Makefile builds it once per form;
// the CHI_TB_* defines say which parameters that build was given.
//
// Checks: the identity, host, features, shape and build words, and the shape's
// interfaces against the mailbox's CAPS.N_IF; the directory
// walk and each present block's identity at its offset, an absent block reads
// 0 and reaches nothing; CSR reads and writes reach the CSR master at the
// block's offset; holes read 0, reach nothing and are not counted; a partial
// strobe is refused per block (counted by the CHI block, or by the mailbox for
// its own block); the interrupt summary per source and per enable; the reload
// key; the PHY pins per slot; the record mover through its registers or its
// ports, to and from the ring; reset with a transfer half taken and a stray
// late answer; HOST_AGE. On AXI4-Lite forms every cycle is also probed: no
// slave output may follow an input in the same cycle.
//
// The mailbox's datapath inputs (links, gPTP, frames, answers) stay at
// Verilator's initial zero: this bench drives the window, and the mailbox
// suite (tb/verilator/mbx, run-wrap) runs through this wrapper on its own.

#include <array>
#include <cstdint>
#include <cstdio>
#include <string>
#include <type_traits>
#include <vector>

#include "../../common/verilator_harness.hpp"
#include "VKL_chi_top.h"
#include "chi_contract.h"
#include "mbx_contract.h"
#include "verilated.h"

#ifndef CHI_TB_BUS
#error "CHI_TB_BUS must be defined"
#endif
#ifndef CHI_TB_CPU
#error "CHI_TB_CPU must be defined"
#endif
#ifndef CHI_TB_MHZ
#error "CHI_TB_MHZ must be defined"
#endif
#ifndef CHI_TB_DMA
#error "CHI_TB_DMA must be defined"
#endif
#ifndef CHI_TB_MOVER
#error "CHI_TB_MOVER must be defined"
#endif
#ifndef CHI_TB_PHY_PINS
#error "CHI_TB_PHY_PINS must be defined"
#endif
#ifndef CHI_TB_INTERFACES
#error "CHI_TB_INTERFACES must be defined"
#endif
#ifndef CHI_TB_RELOAD
#error "CHI_TB_RELOAD must be defined"
#endif
#ifndef CHI_TB_BUILD
#error "CHI_TB_BUILD must be defined"
#endif

#if (CHI_TB_BUS != CHI_BUS_WISHBONE) && (CHI_TB_BUS != CHI_BUS_AXI4_LITE)
#error "CHI_TB_BUS must be CHI_BUS_WISHBONE or CHI_BUS_AXI4_LITE"
#endif
#if CHI_TB_MOVER && !CHI_TB_DMA
#error "CHI_TB_MOVER needs CHI_TB_DMA, as KL_chi_core does"
#endif
#if (CHI_TB_INTERFACES < 1) || (CHI_TB_INTERFACES > CHI_PHY_SLOTS)
#error "CHI_TB_INTERFACES must be in the contract range"
#endif

#define CHI_TB_AXI (CHI_TB_BUS == CHI_BUS_AXI4_LITE)

namespace {

#define CHI_TB_STR2(x) #x
#define CHI_TB_STR(x) CHI_TB_STR2(x)
// The tally's label names the form, so a sweep log tells the builds apart.
constexpr const char* kLabel = "chi_top (BUS " CHI_TB_STR(CHI_TB_BUS) ", CPU " CHI_TB_STR(CHI_TB_CPU)
    ", CTRL_MHZ " CHI_TB_STR(CHI_TB_MHZ) ", DMA " CHI_TB_STR(CHI_TB_DMA) ", MOVER " CHI_TB_STR(CHI_TB_MOVER)
    ", PHY_PINS " CHI_TB_STR(CHI_TB_PHY_PINS) ", INTERFACES " CHI_TB_STR(CHI_TB_INTERFACES)
    ", RELOAD " CHI_TB_STR(CHI_TB_RELOAD) ")";

// The window's registers are 32-bit words.
constexpr std::uint32_t kWordBytes = sizeof(std::uint32_t);
constexpr std::uint32_t kFullStrobe = 0xFu;
constexpr std::uint32_t kPartialStrobe = 0x3u;
constexpr std::uint32_t kAllOnes = 0xFFFFFFFFu;

constexpr std::uint32_t kBusTimeout = 64;   // edges an access may take
constexpr std::uint32_t kResetEdges = 4;
constexpr std::uint32_t kHeldEdges = 8;     // a transfer left half taken before a reset
constexpr std::uint32_t kSettleEdges = 4;   // a level source reaching irq_o
constexpr std::uint32_t kSyncEdges = 3;     // an asynchronous PHY pin through its two flops
constexpr std::uint32_t kMoverPoll = 200;   // status polls a transfer may take
constexpr std::uint32_t kAgeTicks = 2;
constexpr std::uint32_t kAliveValue = 7;
// The wrapper's STREAM_IN_P and STREAM_OUT_P defaults, which no leg overrides.
constexpr std::uint32_t kStreams = 1;

// The CSR model's memory: one word per CSR offset, each holding a pattern of
// its own offset, except the CSR identity word.
constexpr std::uint32_t kCsrWords = CHI_BLK_CSR_BYTES / kWordBytes;
constexpr std::uint32_t kCsrPattern = 0xC5000000u;
constexpr std::uint32_t kRoutedRead = 0x1234u;    // a CSR offset read through the window
constexpr std::uint32_t kRoutedWrite = 0x0040u;   // a CSR offset written through the window
constexpr std::uint32_t kRoutedData = 0xA5A55A5Au;
constexpr std::uint32_t kRefusedWrite = 0x0080u;  // a CSR offset given a partial strobe
constexpr std::uint32_t kHeldOffset = 0x0010u;    // the CSR offset of a transfer cut by reset
constexpr std::uint32_t kStrayData = 0xDEADBEEFu;

// The record mover: its four words in the MOVER block (KL_chi_core: CFG, MEM,
// CMD, STATUS) and the operand fields its ports document. The contract names
// the block; the mover's own registers are KL_mbx_dma's.
constexpr std::uint32_t kMoverCfg = 0x0u;
constexpr std::uint32_t kMoverMem = 0x4u;
constexpr std::uint32_t kMoverCmd = 0x8u;
constexpr std::uint32_t kMoverStatus = 0xCu;
constexpr std::uint32_t kStatusBusyBit = 0;
constexpr std::uint32_t kStatusErrBit = 1;
constexpr std::uint32_t kCfgMaskLsb = 16;    // CFG [31:16]: the ring's word mask, [15:0] its first word
constexpr std::uint32_t kCmdBytesLsb = 16;   // CMD [27:16]: bytes, [15:0] the ring index
constexpr std::uint32_t kCmdToRingBit = 31;  // CMD [31]: memory to the ring
// Two-word transfers: memory to the ADP transmit ring, and the ADP receive
// ring to memory. The host only writes a transmit ring and only reads a
// receive ring, so each direction is checked against what the host can see.
constexpr std::uint32_t kRingMask = 3;
constexpr std::uint32_t kMoveBytes = 2 * kWordBytes;
constexpr std::uint32_t kMemBase = 0x20000000u;
constexpr std::uint32_t kMemBack = kMemBase + 0x100u;  // where the ring is moved back to
constexpr std::uint32_t kMemMisaligned = kMemBase + 2;
constexpr std::uint32_t kDmaPattern = 0xD0000000u;     // memory beat n reads this | n

constexpr std::uint32_t kBlkIdent[CHI_N_BLOCKS] = CHI_BLK_IDENT_TBL;
constexpr std::uint32_t kBlkOffset[CHI_N_BLOCKS] = CHI_BLK_OFFSET_TBL;
constexpr std::uint32_t kBlkBytes[CHI_N_BLOCKS] = CHI_BLK_BYTES_TBL;
constexpr std::uint32_t kBlkFeature[CHI_N_BLOCKS] = CHI_BLK_FEATURE_TBL;

constexpr std::uint32_t bit(std::uint32_t lsb) { return 1u << lsb; }

std::uint32_t field(std::uint32_t value, std::uint32_t lsb, std::uint32_t width) {
    const std::uint32_t mask = width >= 32 ? kAllOnes : (1u << width) - 1u;
    return (value >> lsb) & mask;
}

constexpr std::uint32_t place(std::uint32_t value, std::uint32_t lsb) { return value << lsb; }

std::uint32_t chi_id_value() {
    return place(CHI_MAGIC, CHI_ID_MAGIC_LSB) | place(CHI_MAJOR, CHI_ID_MAJOR_LSB) |
           place(CHI_MINOR, CHI_ID_MINOR_LSB);
}

// The interrupt sources of CHI_IRQ_STATUS.
enum class Line { mbx, csr, phy };
struct Source {
    Line line;
    const char* name;
    std::uint32_t status_lsb;
    std::uint32_t enable_lsb;
};
constexpr Source kMbxSource{Line::mbx, "MBX", CHI_IRQ_STATUS_MBX_LSB, CHI_IRQ_ENABLE_MBX_LSB};
constexpr Source kCsrSource{Line::csr, "CSR", CHI_IRQ_STATUS_CSR_LSB, CHI_IRQ_ENABLE_CSR_LSB};
constexpr Source kPhySource{Line::phy, "PHY", CHI_IRQ_STATUS_PHY_LSB, CHI_IRQ_ENABLE_PHY_LSB};
constexpr std::uint32_t kAllEnables =
    bit(CHI_IRQ_ENABLE_MBX_LSB) | bit(CHI_IRQ_ENABLE_CSR_LSB) | bit(CHI_IRQ_ENABLE_PHY_LSB);

// What each handshake did before one rising edge, sampled after the inputs
// settle and before the edge, so every model sees the same edge.
struct Edge {
    // the host's AXI4-Lite slave
    bool aw = false;
    bool w = false;
    bool ar = false;
    bool b = false;
    bool r = false;
    std::uint32_t bresp = 0;
    std::uint32_t rdata = 0;
    std::uint32_t rresp = 0;
    bool ack = false;  // Wishbone
    std::uint32_t ack_data = 0;
    // the CSR master
    bool csr_aw = false;
    bool csr_w = false;
    bool csr_ar = false;
    std::uint32_t csr_awaddr = 0;
    std::uint32_t csr_wdata = 0;
    std::uint32_t csr_wstrb = 0;
    std::uint32_t csr_araddr = 0;
    // the mover's memory port
    bool dma_aw = false;
    bool dma_w = false;
    bool dma_ar = false;
    bool dma_r = false;
    std::uint32_t dma_awaddr = 0;
    std::uint32_t dma_awid = 0;
    std::uint32_t dma_wdata = 0;
    std::uint32_t dma_araddr = 0;
    std::uint32_t dma_arlen = 0;
    std::uint32_t dma_arid = 0;
    bool dma_wlast = false;
};

class ChiTopHarness {
 public:
    ChiTopHarness() : dut_(model_.get()), check_(kLabel) {}

    int run();

 private:
    milan::tb::Model<VKL_chi_top> model_;
    VKL_chi_top* dut_;
    milan::tb::Checker check_;

    // The CSR model.
    std::vector<std::uint32_t> csr_mem_ = std::vector<std::uint32_t>(kCsrWords);
    bool csr_hold_ = false;  // never ready: a transfer stays half taken
    bool csr_aw_ = false;
    bool csr_w_ = false;
    bool csr_b_ = false;
    bool csr_r_ = false;
    bool csr_stray_ = false;  // one B and one R nobody asked for
    std::uint32_t csr_awaddr_ = 0;
    std::uint32_t csr_wdata_ = 0;
    std::uint32_t csr_rdata_ = 0;
    std::uint32_t csr_writes_ = 0;
    std::uint32_t csr_reads_ = 0;
    std::uint32_t csr_last_waddr_ = 0;
    std::uint32_t csr_last_wdata_ = 0;
    std::uint32_t csr_last_raddr_ = 0;

    // The memory model on the mover's AXI4 port.
    bool dma_r_ = false;
    bool dma_b_ = false;
    std::uint32_t dma_beat_ = 0;
    std::uint32_t dma_beats_ = 0;
    std::uint32_t dma_rid_ = 0;
    std::uint32_t dma_awid_ = 0;
    std::uint32_t dma_reads_ = 0;
    std::uint32_t dma_writes_ = 0;
    std::uint32_t dma_ar_addr_ = 0;
    std::uint32_t dma_ar_len_ = 0;
    std::uint32_t dma_aw_addr_ = 0;
    std::vector<std::uint32_t> dma_wbeats_;

    // The host's open access.
    bool done_ = false;
    std::uint32_t rdata_ = 0;

    // Monitors over the whole run.
    bool reload_expected_ = false;
    std::uint32_t reload_cycles_ = 0;
    std::uint32_t reload_strays_ = 0;
    std::uint32_t wb_errors_ = 0;
    std::uint32_t dma_moves_ = 0;
    std::uint32_t phy_drives_ = 0;
    std::uint32_t edges_ = 0;
    std::uint32_t probed_ = 0;
    std::uint32_t comb_cycles_ = 0;

    // The clock, the models and the probe.
    void step();
    void steps(std::uint32_t n) {
        for (std::uint32_t i = 0; i < n; ++i) step();
    }
    void reset_dut();
    void reset_models();
    void drive_models();
    Edge sample() const;
    void model_edge(const Edge& e);
    void host_edge(const Edge& e);
    void watch();
#if CHI_TB_AXI
    void probe_axil();
#endif

    // The bus host.
    void host_begin(bool we, std::uint32_t offset, std::uint32_t value, std::uint32_t be);
    void host_end();
    std::uint32_t access(bool we, std::uint32_t offset, std::uint32_t value, std::uint32_t be);
    std::uint32_t read32(std::uint32_t offset) { return access(false, offset, 0, 0); }
    void write32(std::uint32_t offset, std::uint32_t value, std::uint32_t be = kFullStrobe) {
        access(true, offset, value, be);
    }
    std::uint32_t read_chi(std::uint32_t reg) { return read32(CHI_BLK_CHI_OFFSET + reg); }
    void write_chi(std::uint32_t reg, std::uint32_t value, std::uint32_t be = kFullStrobe) {
        write32(CHI_BLK_CHI_OFFSET + reg, value, be);
    }
    std::uint32_t chi_bus_err() {
        return field(read_chi(CHI_REG_BUS_ERR), CHI_BUS_ERR_COUNT_LSB, CHI_BUS_ERR_COUNT_WIDTH);
    }
    std::uint32_t mbx_bus_err() {
        return field(read32(CHI_BLK_MBX_OFFSET + MBX_REG_BUS_ERR), MBX_BUS_ERR_COUNT_LSB, MBX_BUS_ERR_COUNT_WIDTH);
    }

    // The checks, in the order run() calls them.
    void check_identity();
    void check_directory();
    void check_block(std::uint32_t ident, std::uint32_t offset, bool present);
    void check_routing();
    void check_holes();
    void check_partial();
    void check_irq();
    void set_source(const Source& s, bool high);
    void check_source(const Source& s);
    void check_clear_right_behind();
    void check_reload();
    void check_phy();
    void check_mover();
    void mover_start(std::uint32_t ring, std::uint32_t mem, std::uint32_t cmd);
    bool mover_wait(bool& err);
    void check_reset();
    void reset_after(const char* what);
    void check_host_age();
    void check_monitors();
};

int ChiTopHarness::run() {
    reset_dut();
    check_identity();
    check_directory();
    check_routing();
    check_holes();
    check_partial();
    check_irq();
    check_reload();
    check_phy();
    check_mover();
    check_reset();
    check_host_age();
    check_monitors();
    return check_.report();
}

// ---- the clock, the models and the probe ----------------------------------

void ChiTopHarness::step() {
    dut_->clk_i = 0;
    dut_->eval();
    drive_models();
    dut_->eval();
#if CHI_TB_AXI
    probe_axil();
#endif
    const Edge e = sample();
    dut_->clk_i = 1;
    dut_->eval();
    model_edge(e);
    host_edge(e);
    watch();
    ++edges_;
}

void ChiTopHarness::reset_dut() {
    host_end();
    dut_->rst_n = 0;
    steps(kResetEdges);
    dut_->rst_n = 1;
    step();
}

void ChiTopHarness::reset_models() {
    for (std::uint32_t w = 0; w < kCsrWords; ++w) csr_mem_[w] = kCsrPattern | (w * kWordBytes);
    csr_mem_[CHI_CSR_ID_OFFSET / kWordBytes] = CHI_CSR_ID_VALUE;
    csr_aw_ = csr_w_ = csr_b_ = csr_r_ = false;
    dma_r_ = dma_b_ = false;
}

void ChiTopHarness::drive_models() {
    const bool ready = dut_->rst_n && !csr_hold_;
    dut_->m_csr_awready_i = ready;
    dut_->m_csr_wready_i = ready;
    dut_->m_csr_arready_i = ready;
    dut_->m_csr_bvalid_i = csr_b_ || csr_stray_;
    dut_->m_csr_bresp_i = 0;
    dut_->m_csr_rvalid_i = csr_r_ || csr_stray_;
    dut_->m_csr_rdata_i = csr_stray_ ? kStrayData : csr_rdata_;
    dut_->m_csr_rresp_i = 0;
#if CHI_TB_DMA
    dut_->dma_awready_i = dut_->rst_n;
    dut_->dma_wready_i = dut_->rst_n;
    dut_->dma_arready_i = dut_->rst_n && !dma_r_;
    dut_->dma_bvalid_i = dma_b_;
    dut_->dma_bid_i = dma_awid_;
    dut_->dma_bresp_i = 0;
    dut_->dma_rvalid_i = dma_r_;
    dut_->dma_rid_i = dma_rid_;
    dut_->dma_rdata_i = kDmaPattern | dma_beat_;
    dut_->dma_rresp_i = 0;
    dut_->dma_rlast_i = dma_r_ && dma_beat_ + 1 == dma_beats_;
#endif
}

Edge ChiTopHarness::sample() const {
    Edge e;
    e.aw = dut_->s_awvalid_i && dut_->s_awready_o;
    e.w = dut_->s_wvalid_i && dut_->s_wready_o;
    e.ar = dut_->s_arvalid_i && dut_->s_arready_o;
    e.b = dut_->s_bvalid_o && dut_->s_bready_i;
    e.r = dut_->s_rvalid_o && dut_->s_rready_i;
    e.bresp = dut_->s_bresp_o;
    e.rdata = dut_->s_rdata_o;
    e.rresp = dut_->s_rresp_o;
    e.ack = dut_->wb_cyc_i && dut_->wb_stb_i && dut_->wb_ack_o;
    e.ack_data = dut_->wb_dat_o;
    e.csr_aw = dut_->m_csr_awvalid_o && dut_->m_csr_awready_i;
    e.csr_w = dut_->m_csr_wvalid_o && dut_->m_csr_wready_i;
    e.csr_ar = dut_->m_csr_arvalid_o && dut_->m_csr_arready_i;
    e.csr_awaddr = dut_->m_csr_awaddr_o;
    e.csr_wdata = dut_->m_csr_wdata_o;
    e.csr_wstrb = dut_->m_csr_wstrb_o;
    e.csr_araddr = dut_->m_csr_araddr_o;
    e.dma_aw = dut_->dma_awvalid_o && dut_->dma_awready_i;
    e.dma_w = dut_->dma_wvalid_o && dut_->dma_wready_i;
    e.dma_ar = dut_->dma_arvalid_o && dut_->dma_arready_i;
    e.dma_r = dut_->dma_rvalid_i && dut_->dma_rready_o;
    e.dma_awaddr = dut_->dma_awaddr_o;
    e.dma_awid = dut_->dma_awid_o;
    e.dma_wdata = dut_->dma_wdata_o;
    e.dma_wlast = dut_->dma_wlast_o;
    e.dma_araddr = dut_->dma_araddr_o;
    e.dma_arlen = dut_->dma_arlen_o;
    e.dma_arid = dut_->dma_arid_o;
    return e;
}

// The slave models answer the cycle after a request: B once AW and W have
// both been taken, R with the word an AR named, and R beats one per cycle.
void ChiTopHarness::model_edge(const Edge& e) {
    csr_b_ = csr_r_ = csr_stray_ = dma_b_ = false;
    if (!dut_->rst_n) {
        reset_models();
        return;
    }
    if (e.csr_aw) {
        csr_aw_ = true;
        csr_awaddr_ = e.csr_awaddr;
    }
    if (e.csr_w) {
        csr_w_ = true;
        csr_wdata_ = e.csr_wdata;
        check_.hex("CSR master: WSTRB is a whole word", e.csr_wstrb, kFullStrobe);
    }
    if (csr_aw_ && csr_w_) {
        csr_mem_[csr_awaddr_ / kWordBytes] = csr_wdata_;
        ++csr_writes_;
        csr_last_waddr_ = csr_awaddr_;
        csr_last_wdata_ = csr_wdata_;
        csr_aw_ = csr_w_ = false;
        csr_b_ = true;
    }
    if (e.csr_ar) {
        ++csr_reads_;
        csr_last_raddr_ = e.csr_araddr;
        csr_rdata_ = csr_mem_[e.csr_araddr / kWordBytes];
        csr_r_ = true;
    }
    if (e.dma_r && ++dma_beat_ == dma_beats_) dma_r_ = false;
    if (e.dma_ar) {
        ++dma_reads_;
        dma_ar_addr_ = e.dma_araddr;
        dma_ar_len_ = e.dma_arlen;
        dma_rid_ = e.dma_arid;
        dma_beat_ = 0;
        dma_beats_ = e.dma_arlen + 1;
        dma_r_ = true;
    }
    if (e.dma_aw) {
        ++dma_writes_;
        dma_aw_addr_ = e.dma_awaddr;
        dma_awid_ = e.dma_awid;
    }
    if (e.dma_w) dma_wbeats_.push_back(e.dma_wdata);
    if (e.dma_w && e.dma_wlast) dma_b_ = true;
}

// The host drops each valid the edge it was taken, and the access is done at
// its answer.
void ChiTopHarness::host_edge(const Edge& e) {
    if (e.aw) dut_->s_awvalid_i = 0;
    if (e.w) dut_->s_wvalid_i = 0;
    if (e.ar) dut_->s_arvalid_i = 0;
    if (e.b) {
        check_.hex("AXI4-Lite host: BRESP is OKAY", e.bresp, 0);
        done_ = true;
    }
    if (e.r) {
        check_.hex("AXI4-Lite host: RRESP is OKAY", e.rresp, 0);
        rdata_ = e.rdata;
        done_ = true;
    }
    if (e.ack) {
        dut_->wb_cyc_i = 0;
        dut_->wb_stb_i = 0;
        rdata_ = e.ack_data;
        done_ = true;
    }
}

// Outputs that must hold over the whole run, counted every cycle.
void ChiTopHarness::watch() {
    if (dut_->reload_p_o) {
        ++reload_cycles_;
        if (!reload_expected_) ++reload_strays_;
    }
    if (dut_->wb_err_o) ++wb_errors_;
    if (!CHI_TB_DMA && (dut_->dma_awvalid_o || dut_->dma_wvalid_o || dut_->dma_arvalid_o)) ++dma_moves_;
    if (!CHI_TB_PHY_PINS && (dut_->phy_mdc_o || dut_->phy_mdio_o || dut_->phy_mdio_oe_o || dut_->phy_rst_o)) {
        ++phy_drives_;
    }
}

#if CHI_TB_AXI
// Every slave output, then each input flipped and the inputs scrambled: a
// registered slave moves none of them before the edge.
void ChiTopHarness::probe_axil() {
    const auto outputs = [this] {
        return std::array<std::uint32_t, 8>{dut_->s_awready_o, dut_->s_wready_o, dut_->s_bvalid_o,
                                            dut_->s_bresp_o,   dut_->s_arready_o, dut_->s_rvalid_o,
                                            dut_->s_rdata_o,   dut_->s_rresp_o};
    };
    const auto before = outputs();
    bool moved = false;
    const auto flip = [&](auto& input, std::uint32_t mask) {
        const auto kept = input;
        input = static_cast<std::remove_reference_t<decltype(input)>>(~kept & mask);
        dut_->eval();
        moved = moved || outputs() != before;
        input = kept;
    };
    flip(dut_->s_awvalid_i, 1);
    flip(dut_->s_wvalid_i, 1);
    flip(dut_->s_arvalid_i, 1);
    flip(dut_->s_bready_i, 1);
    flip(dut_->s_rready_i, 1);
    flip(dut_->s_awaddr_i, kAllOnes);
    flip(dut_->s_araddr_i, kAllOnes);
    flip(dut_->s_wdata_i, kAllOnes);
    flip(dut_->s_wstrb_i, kFullStrobe);
    dut_->eval();
    ++probed_;
    if (moved) ++comb_cycles_;
}
#endif

// ---- the bus host ----------------------------------------------------------

void ChiTopHarness::host_begin(bool we, std::uint32_t offset, std::uint32_t value, std::uint32_t be) {
    done_ = false;
    rdata_ = 0;
#if CHI_TB_AXI
    if (we) {
        dut_->s_awvalid_i = 1;
        dut_->s_awaddr_i = offset;
        dut_->s_wvalid_i = 1;
        dut_->s_wdata_i = value;
        dut_->s_wstrb_i = be;
        dut_->s_bready_i = 1;
    } else {
        dut_->s_arvalid_i = 1;
        dut_->s_araddr_i = offset;
        dut_->s_rready_i = 1;
    }
#else
    dut_->wb_cyc_i = 1;
    dut_->wb_stb_i = 1;
    dut_->wb_we_i = we;
    dut_->wb_adr_i = offset / kWordBytes;
    dut_->wb_dat_i = value;
    dut_->wb_sel_i = be;
#endif
}

void ChiTopHarness::host_end() {
    dut_->s_awvalid_i = dut_->s_wvalid_i = dut_->s_arvalid_i = dut_->s_bready_i = dut_->s_rready_i = 0;
    dut_->s_awaddr_i = dut_->s_araddr_i = dut_->s_wdata_i = 0;
    dut_->s_wstrb_i = 0;
    dut_->wb_cyc_i = dut_->wb_stb_i = dut_->wb_we_i = 0;
    dut_->wb_adr_i = dut_->wb_dat_i = 0;
    dut_->wb_sel_i = 0;
}

std::uint32_t ChiTopHarness::access(bool we, std::uint32_t offset, std::uint32_t value, std::uint32_t be) {
    host_begin(we, offset, value, be);
    for (std::uint32_t n = 0; n < kBusTimeout && !done_; ++n) step();
    const bool answered = done_;
    host_end();
    step();
    if (!answered) {
        char what[96];
        std::snprintf(what, sizeof what, "%s at 0x%06X timed out", we ? "write" : "read", offset);
        check_.fail(what);
        return 0;
    }
    return rdata_;
}

// ---- the checks ------------------------------------------------------------

void ChiTopHarness::check_identity() {
    check_.hex("CHI ID: magic, major, minor", read_chi(CHI_REG_ID), chi_id_value());
    const std::uint32_t host = read_chi(CHI_REG_HOST);
    check_.dec("CHI HOST.BUS", field(host, CHI_HOST_BUS_LSB, CHI_HOST_BUS_WIDTH), CHI_TB_BUS);
    check_.dec("CHI HOST.CPU", field(host, CHI_HOST_CPU_LSB, CHI_HOST_CPU_WIDTH), CHI_TB_CPU);
    check_.dec("CHI HOST.CTRL_MHZ", field(host, CHI_HOST_CTRL_MHZ_LSB, CHI_HOST_CTRL_MHZ_WIDTH), CHI_TB_MHZ);
    // The whole word, so every feature this form leaves out reads 0.
    check_.hex("CHI FEATURES: the form's features only", read_chi(CHI_REG_FEATURES),
               place(CHI_TB_MOVER, CHI_FEATURES_MOVER_LSB) | place(CHI_TB_PHY_PINS, CHI_FEATURES_PHY_PINS_LSB) |
                   place(CHI_TB_RELOAD, CHI_FEATURES_RELOAD_LSB));
    check_.hex("CHI SHAPE: streams and interfaces", read_chi(CHI_REG_SHAPE),
               place(kStreams, CHI_SHAPE_STREAM_IN_LSB) | place(kStreams, CHI_SHAPE_STREAM_OUT_LSB) |
                   place(CHI_TB_INTERFACES, CHI_SHAPE_INTERFACES_LSB));
    // As a host decodes it: the contract's field must be wide enough for the count.
    check_.dec("CHI SHAPE.INTERFACES decodes the interface count",
               field(read_chi(CHI_REG_SHAPE), CHI_SHAPE_INTERFACES_LSB, CHI_SHAPE_INTERFACES_WIDTH), CHI_TB_INTERFACES);
    // A host selects a PHY slot, a link and a face by SHAPE.INTERFACES, so it is the mailbox's own count, read
    // back over the bus from both blocks as a host finds them (KL_chi_core refuses a wrapper built otherwise).
    check_.dec("CHI SHAPE.INTERFACES is the mailbox's CAPS.N_IF",
               field(read_chi(CHI_REG_SHAPE), CHI_SHAPE_INTERFACES_LSB, CHI_SHAPE_INTERFACES_WIDTH),
               field(read32(CHI_BLK_MBX_OFFSET + MBX_REG_CAPS), MBX_CAPS_N_IF_LSB, MBX_CAPS_N_IF_WIDTH));
    check_.hex("CHI BUILD_LO", read_chi(CHI_REG_BUILD_LO), static_cast<std::uint32_t>(CHI_TB_BUILD));
    check_.hex("CHI BUILD_HI", read_chi(CHI_REG_BUILD_HI), static_cast<std::uint32_t>(CHI_TB_BUILD >> 32));
}

// The host's walk: the count, each entry against the contract's table, and
// each block's first word at the offset its entry gives.
void ChiTopHarness::check_directory() {
    const std::uint32_t count =
        field(read_chi(CHI_REG_DIR_COUNT), CHI_DIR_COUNT_COUNT_LSB, CHI_DIR_COUNT_COUNT_WIDTH);
    check_.dec("CHI DIR_COUNT: one entry per block", count, CHI_N_BLOCKS);
    const std::uint32_t features = read_chi(CHI_REG_FEATURES);
    for (std::uint32_t n = 0; n < count && n < CHI_N_BLOCKS; ++n) {
        const std::uint32_t entry = CHI_DIR_BASE + n * CHI_DIR_STRIDE;
        const std::uint32_t block = read_chi(entry + CHI_DIR_REG_BLOCK);
        const std::uint32_t offset = read_chi(entry + CHI_DIR_REG_OFFSET);
        const std::uint32_t ident = field(block, CHI_DIR_BLOCK_IDENT_LSB, CHI_DIR_BLOCK_IDENT_WIDTH);
        const std::uint32_t feature = field(block, CHI_DIR_BLOCK_FEATURE_LSB, CHI_DIR_BLOCK_FEATURE_WIDTH);
        const bool present = field(block, CHI_DIR_BLOCK_PRESENT_LSB, CHI_DIR_BLOCK_PRESENT_WIDTH) != 0;
        check_.dec("directory entry: IDENT", ident, kBlkIdent[n]);
        check_.hex("directory entry: FEATURE", feature, kBlkFeature[n]);
        check_.hex("directory entry: OFFSET", offset, kBlkOffset[n]);
        check_.hex("directory entry: BYTES", read_chi(entry + CHI_DIR_REG_BYTES), kBlkBytes[n]);
        const bool expected = feature == CHI_FEATURE_ALWAYS || field(features, feature, 1) != 0;
        check_.that("directory entry: PRESENT is the block's feature bit", present == expected);
        check_block(ident, offset, present);
    }
    check_.hex("directory: the entry after the last is empty",
               read_chi(CHI_DIR_BASE + count * CHI_DIR_STRIDE + CHI_DIR_REG_BLOCK), 0);
}

void ChiTopHarness::check_block(std::uint32_t ident, std::uint32_t offset, bool present) {
    if (!present) {
        const std::uint32_t writes = csr_writes_, reads = dma_reads_;
        check_.hex("absent block: reads 0", read32(offset), 0);
        write32(offset, kAllOnes);
        check_.hex("absent block: a write changes nothing", read32(offset), 0);
        check_.that("absent block: a write reaches no model", csr_writes_ == writes && dma_reads_ == reads);
        return;
    }
    switch (ident) {
        case CHI_BLK_CSR_IDENT: {
            const std::uint32_t reads = csr_reads_;
            check_.hex("CSR block: its identity word", read32(offset + CHI_CSR_ID_OFFSET), CHI_CSR_ID_VALUE);
            check_.that("CSR block: the read reached the CSR master once", csr_reads_ == reads + 1);
            check_.hex("CSR block: at the identity's offset", csr_last_raddr_, CHI_CSR_ID_OFFSET);
            break;
        }
        case CHI_BLK_MBX_IDENT:
            check_.hex("MBX block: the mailbox's ID", read32(offset + MBX_REG_ID),
                       place(MBX_MAGIC, MBX_ID_MAGIC_LSB) | place(MBX_VERSION_MAJOR, MBX_ID_MAJOR_LSB) |
                           place(MBX_VERSION_MINOR, MBX_ID_MINOR_LSB));
            break;
        case CHI_BLK_MOVER_IDENT:
            check_.hex("MOVER block: CFG reads 0 after reset", read32(offset + kMoverCfg), 0);
            break;
        case CHI_BLK_CHI_IDENT:
            check_.hex("CHI block: its ID at the directory's offset", read32(offset + CHI_REG_ID), chi_id_value());
            break;
        default:
            check_.fail("directory: a block the bench does not know");
    }
}

void ChiTopHarness::check_routing() {
    check_.hex("CSR read: the word at its offset", read32(CHI_BLK_CSR_OFFSET + kRoutedRead), kCsrPattern | kRoutedRead);
    check_.hex("CSR read: the CSR master's address", csr_last_raddr_, kRoutedRead);
    const std::uint32_t writes = csr_writes_;
    write32(CHI_BLK_CSR_OFFSET + kRoutedWrite, kRoutedData);
    check_.dec("CSR write: reached the CSR master once", csr_writes_, writes + 1);
    check_.hex("CSR write: the CSR master's address", csr_last_waddr_, kRoutedWrite);
    check_.hex("CSR write: the CSR master's data", csr_last_wdata_, kRoutedData);
    check_.hex("CSR write: reads back", read32(CHI_BLK_CSR_OFFSET + kRoutedWrite), kRoutedData);
    const std::uint32_t last = CHI_BLK_CSR_BYTES - kWordBytes;
    check_.hex("CSR read: the block's last word", read32(CHI_BLK_CSR_OFFSET + last), kCsrPattern | last);
}

void ChiTopHarness::check_holes() {
    std::vector<std::uint32_t> holes = {CHI_BLK_CSR_OFFSET + CHI_BLK_CSR_BYTES,
                                        CHI_BLK_MBX_OFFSET + CHI_BLK_MBX_BYTES,
                                        CHI_BLK_CHI_OFFSET + CHI_BLK_CHI_BYTES, CHI_WINDOW_BYTES - kWordBytes};
    if (!CHI_TB_MOVER) holes.push_back(CHI_BLK_MOVER_OFFSET);
    for (const std::uint32_t hole : holes) {
        const std::uint32_t errors = chi_bus_err(), mbx_errors = mbx_bus_err();
        const std::uint32_t writes = csr_writes_, reads = csr_reads_;
        write32(hole, kAllOnes);
        check_.hex("hole: reads 0 after a write", read32(hole), 0);
        check_.that("hole: reaches neither the CSR master nor the mailbox",
                    csr_writes_ == writes && csr_reads_ == reads && mbx_bus_err() == mbx_errors);
        check_.dec("hole: not counted in CHI BUS_ERR", chi_bus_err(), errors);
    }
}

// A write with a partial strobe is refused by every block: the CHI block
// counts the refusals of the CSR block, the mover and itself; the mailbox
// counts its own.
void ChiTopHarness::check_partial() {
    std::uint32_t errors = chi_bus_err();
    const std::uint32_t writes = csr_writes_, word = CHI_BLK_CSR_OFFSET + kRefusedWrite;
    write32(word, kAllOnes, kPartialStrobe);
    check_.dec("CSR partial write: does not reach the CSR master", csr_writes_, writes);
    check_.hex("CSR partial write: the word is unchanged", read32(word), kCsrPattern | kRefusedWrite);
    check_.dec("CSR partial write: counted in CHI BUS_ERR", chi_bus_err(), ++errors);

    write_chi(CHI_REG_IRQ_ENABLE, kAllOnes, kPartialStrobe);
    check_.hex("CHI partial write: IRQ_ENABLE is unchanged", read_chi(CHI_REG_IRQ_ENABLE), 0);
    check_.dec("CHI partial write: counted in CHI BUS_ERR", chi_bus_err(), ++errors);

    if (CHI_TB_MOVER) {
        write32(CHI_BLK_MOVER_OFFSET + kMoverCfg, kAllOnes, kPartialStrobe);
        check_.hex("MOVER partial write: CFG is unchanged", read32(CHI_BLK_MOVER_OFFSET + kMoverCfg), 0);
        check_.dec("MOVER partial write: counted in CHI BUS_ERR", chi_bus_err(), ++errors);
    }

    const std::uint32_t mbx_errors = mbx_bus_err();
    write32(CHI_BLK_MBX_OFFSET + MBX_REG_IRQ_ENABLE, kAllOnes, kPartialStrobe);
    check_.hex("MBX partial write: IRQ_ENABLE is unchanged", read32(CHI_BLK_MBX_OFFSET + MBX_REG_IRQ_ENABLE), 0);
    check_.dec("MBX partial write: counted by the mailbox", mbx_bus_err(), mbx_errors + 1);
    check_.dec("MBX partial write: not counted by the CHI block", chi_bus_err(), errors);
    // The refusal also raised the mailbox's ERR: clear it for the checks after.
    write32(CHI_BLK_MBX_OFFSET + MBX_REG_IRQ_STATUS, bit(MBX_IRQ_STATUS_ERR_LSB));
}

// A source's level: the mailbox's ERR (raised by a refused write, cleared by
// writing it), the CSR line, or PHY interrupt pin 0.
void ChiTopHarness::set_source(const Source& s, bool high) {
    switch (s.line) {
        case Line::mbx:
            if (high) {
                write32(CHI_BLK_MBX_OFFSET + MBX_REG_BUS_ERR, kAllOnes, kPartialStrobe);
            } else {
                write32(CHI_BLK_MBX_OFFSET + MBX_REG_IRQ_STATUS, bit(MBX_IRQ_STATUS_ERR_LSB));
            }
            break;
        case Line::csr:
            dut_->csr_irq_i = high;
            break;
        case Line::phy:
            dut_->phy_int_i = high ? 1 : 0;
            break;
    }
    steps(kSettleEdges);
}

// One source, with every other enable set and then with only its own.
void ChiTopHarness::check_source(const Source& s) {
    const std::string name = std::string(s.name) + " interrupt: ";
    write_chi(CHI_REG_IRQ_ENABLE, kAllEnables & ~bit(s.enable_lsb));
    set_source(s, true);
    check_.dec((name + "IRQ_STATUS reads it").c_str(), field(read_chi(CHI_REG_IRQ_STATUS), s.status_lsb, 1), 1);
    check_.dec((name + "irq_o stays low without its enable").c_str(), dut_->irq_o, 0);
    write_chi(CHI_REG_IRQ_ENABLE, bit(s.enable_lsb));
    check_.dec((name + "irq_o high with its enable alone").c_str(), dut_->irq_o, 1);
    set_source(s, false);
    check_.dec((name + "irq_o low once the source falls").c_str(), dut_->irq_o, 0);
    check_.dec((name + "IRQ_STATUS clear").c_str(), field(read_chi(CHI_REG_IRQ_STATUS), s.status_lsb, 1), 0);
    write_chi(CHI_REG_IRQ_ENABLE, 0);
}

// The mailbox's interrupt falls one clock after the answer to the write that clears its cause (MAILBOX_SPLIT.md). So on
// Wishbone a read in the bus cycle right behind that write still finds it high. One idle clock, or AXI4-Lite, hides it.
void ChiTopHarness::check_clear_right_behind() {
    for (const std::uint32_t idle : {0u, 1u}) {
        set_source(kMbxSource, true);
        host_begin(true, CHI_BLK_MBX_OFFSET + MBX_REG_IRQ_STATUS, bit(MBX_IRQ_STATUS_ERR_LSB), kFullStrobe);
        for (std::uint32_t n = 0; n < kBusTimeout && !done_; ++n) step();
        host_end();
        steps(idle);
        check_.dec(idle == 0u ? "MBX interrupt: IRQ_STATUS in the bus cycle right behind its clear"
                              : "MBX interrupt: IRQ_STATUS one idle clock behind its clear",
                   field(read_chi(CHI_REG_IRQ_STATUS), CHI_IRQ_STATUS_MBX_LSB, 1), !CHI_TB_AXI && idle == 0u ? 1 : 0);
    }
}

void ChiTopHarness::check_irq() {
    write_chi(CHI_REG_IRQ_ENABLE, 0);
    write32(CHI_BLK_MBX_OFFSET + MBX_REG_IRQ_ENABLE, bit(MBX_IRQ_ENABLE_ERR_LSB));
    check_source(kMbxSource);
    check_clear_right_behind();
    write32(CHI_BLK_MBX_OFFSET + MBX_REG_IRQ_ENABLE, 0);
    check_source(kCsrSource);
    if (CHI_TB_PHY_PINS) {
        check_source(kPhySource);
    } else {
        dut_->phy_int_i = 1;
        write_chi(CHI_REG_IRQ_ENABLE, kAllEnables);
        steps(kSyncEdges);
        check_.dec("PHY interrupt without the pins: IRQ_STATUS.PHY stays 0",
                   field(read_chi(CHI_REG_IRQ_STATUS), CHI_IRQ_STATUS_PHY_LSB, 1), 0);
        check_.dec("PHY interrupt without the pins: irq_o stays low", dut_->irq_o, 0);
        write_chi(CHI_REG_IRQ_ENABLE, 0);
        dut_->phy_int_i = 0;
    }
}

void ChiTopHarness::check_reload() {
    const std::uint32_t cycles = reload_cycles_, errors = chi_bus_err();
    reload_expected_ = true;
    write_chi(CHI_REG_RELOAD, CHI_RELOAD_KEY);
    reload_expected_ = false;
    check_.dec("RELOAD key: reload_p_o high one cycle, only with RELOAD_P", reload_cycles_ - cycles, CHI_TB_RELOAD);
    write_chi(CHI_REG_RELOAD, CHI_RELOAD_KEY ^ 1u);
    check_.dec("RELOAD wrong key: no pulse", reload_cycles_ - cycles, CHI_TB_RELOAD);
    check_.dec("RELOAD wrong key: counted in CHI BUS_ERR", chi_bus_err(), errors + 1);
}

void ChiTopHarness::check_phy() {
    const std::uint32_t drive =
        bit(CHI_PHY_MDC_LSB) | bit(CHI_PHY_MDIO_O_LSB) | bit(CHI_PHY_MDIO_OE_LSB) | bit(CHI_PHY_PHY_RST_LSB);
    const auto slot = [](std::uint32_t i) { return CHI_PHY_BASE + i * CHI_PHY_STRIDE; };
    if (!CHI_TB_PHY_PINS) {
        for (std::uint32_t i = 0; i < CHI_PHY_SLOTS; ++i) {
            write_chi(slot(i), kAllOnes);
            check_.hex("PHY slot without the pins: reads 0", read_chi(slot(i)), 0);
        }
        return;  // and watch() saw no pin driven
    }
    for (std::uint32_t i = 0; i < CHI_TB_INTERFACES; ++i) {
        write_chi(slot(i), drive);
        check_.hex("PHY slot: MDC on its interface only", dut_->phy_mdc_o, bit(i));
        check_.hex("PHY slot: MDIO_O on its interface only", dut_->phy_mdio_o, bit(i));
        check_.hex("PHY slot: MDIO_OE on its interface only", dut_->phy_mdio_oe_o, bit(i));
        check_.hex("PHY slot: PHY_RST on its interface only", dut_->phy_rst_o, bit(i));
        dut_->phy_mdio_i = bit(i);
        steps(kSyncEdges);
        for (std::uint32_t j = 0; j < CHI_TB_INTERFACES; ++j) {
            check_.dec("PHY slot: MDIO_I reads its own interface's pin",
                       field(read_chi(slot(j)), CHI_PHY_MDIO_I_LSB, CHI_PHY_MDIO_I_WIDTH), i == j);
        }
        dut_->phy_mdio_i = 0;
        write_chi(slot(i), 0);
        check_.hex("PHY slot: cleared, MDC low", dut_->phy_mdc_o, 0);
    }
    if (CHI_TB_INTERFACES < CHI_PHY_SLOTS) {
        write_chi(slot(CHI_TB_INTERFACES), drive);
        check_.hex("PHY slot past the interfaces: reads 0", read_chi(slot(CHI_TB_INTERFACES)), 0);
    }
}

// One transfer: through the MOVER block when the window has it, else through
// the SoC's ports.
void ChiTopHarness::mover_start(std::uint32_t ring, std::uint32_t mem, std::uint32_t cmd) {
    const std::uint32_t cfg = place(kRingMask, kCfgMaskLsb) | (ring / kWordBytes);
    if (CHI_TB_MOVER) {
        write32(CHI_BLK_MOVER_OFFSET + kMoverCfg, cfg);
        write32(CHI_BLK_MOVER_OFFSET + kMoverMem, mem);
        write32(CHI_BLK_MOVER_OFFSET + kMoverCmd, cmd);
        check_.hex("MOVER block: CFG reads back", read32(CHI_BLK_MOVER_OFFSET + kMoverCfg), cfg);
        check_.hex("MOVER block: MEM reads back", read32(CHI_BLK_MOVER_OFFSET + kMoverMem), mem);
        check_.hex("MOVER block: CMD reads back", read32(CHI_BLK_MOVER_OFFSET + kMoverCmd), cmd);
        return;
    }
    dut_->mover_cfg_i = cfg;
    dut_->mover_mem_i = mem;
    dut_->mover_cmd_i = cmd;
    dut_->mover_start_p_i = 1;
    step();
    dut_->mover_start_p_i = 0;
}

bool ChiTopHarness::mover_wait(bool& err) {
    for (std::uint32_t n = 0; n < kMoverPoll; ++n) {
        bool busy = false;
        if (CHI_TB_MOVER) {
            const std::uint32_t status = read32(CHI_BLK_MOVER_OFFSET + kMoverStatus);
            busy = field(status, kStatusBusyBit, 1) != 0;
            err = field(status, kStatusErrBit, 1) != 0;
        } else {
            step();
            busy = dut_->mover_busy_o;
            err = dut_->mover_err_o;
        }
        if (!busy) return true;
    }
    check_.fail("mover: still busy at the poll limit");
    return false;
}

// Two words from memory into a transmit ring, two from a receive ring out to
// memory, then a misaligned start the mover refuses.
void ChiTopHarness::check_mover() {
    if (!CHI_TB_DMA) {
        dut_->mover_start_p_i = 1;
        step();
        dut_->mover_start_p_i = 0;
        steps(kSettleEdges);
        check_.that("no mover: a start pulse leaves busy and err low", !dut_->mover_busy_o && !dut_->mover_err_o);
        return;  // and watch() saw no memory request
    }
    const std::uint32_t to_ring = bit(kCmdToRingBit) | place(kMoveBytes, kCmdBytesLsb);
    bool err = true;
    const std::uint32_t reads = dma_reads_, mbx_errors = mbx_bus_err();
    mover_start(MBX_CH_ADP_TX_BASE, kMemBase, to_ring);
    check_.that("mover to the ring: finishes without an error", mover_wait(err) && !err);
    check_.dec("mover to the ring: one memory read", dma_reads_, reads + 1);
    check_.hex("mover to the ring: from MEM", dma_ar_addr_, kMemBase);
    check_.dec("mover to the ring: ARLEN of two beats", dma_ar_len_, kMoveBytes / kWordBytes - 1);
    check_.dec("mover to the ring: the mailbox refused no word", mbx_bus_err(), mbx_errors);

    std::vector<std::uint32_t> ring;
    for (std::uint32_t n = 0; n < kMoveBytes / kWordBytes; ++n) {
        ring.push_back(read32(CHI_BLK_MBX_OFFSET + MBX_CH_ADP_RX_BASE + n * kWordBytes));
    }
    const std::uint32_t writes = dma_writes_;
    dma_wbeats_.clear();
    mover_start(MBX_CH_ADP_RX_BASE, kMemBack, place(kMoveBytes, kCmdBytesLsb));
    check_.that("mover from the ring: finishes without an error", mover_wait(err) && !err);
    check_.dec("mover from the ring: one memory write", dma_writes_, writes + 1);
    check_.hex("mover from the ring: to MEM", dma_aw_addr_, kMemBack);
    check_.that("mover from the ring: the words the host reads there, in order", dma_wbeats_ == ring);

    mover_start(MBX_CH_ADP_TX_BASE, kMemMisaligned, to_ring);
    check_.that("mover misaligned MEM: refused with ERR", mover_wait(err) && err);
    check_.dec("mover misaligned MEM: no memory read", dma_reads_, reads + 1);
}

// Reset with the host's access open, then the same checks after it.
void ChiTopHarness::reset_after(const char* what) {
    steps(kHeldEdges);
    csr_hold_ = false;
    const std::uint32_t reads = csr_reads_, writes = csr_writes_;
    reset_dut();
    steps(kSettleEdges);
    const std::string name = std::string("reset with ") + what + ": ";
    check_.that((name + "the CSR master starts nothing after it").c_str(),
                csr_reads_ == reads && csr_writes_ == writes);
    check_.that((name + "the CSR master's valids are low").c_str(),
                !dut_->m_csr_awvalid_o && !dut_->m_csr_wvalid_o && !dut_->m_csr_arvalid_o);
    check_.that((name + "no answer to the host").c_str(), !dut_->s_bvalid_o && !dut_->s_rvalid_o && !dut_->wb_ack_o);
    check_.hex((name + "CHI ID reads after it").c_str(), read_chi(CHI_REG_ID), chi_id_value());
    check_.hex((name + "a CSR read after it").c_str(), read32(CHI_BLK_CSR_OFFSET + kHeldOffset),
               kCsrPattern | kHeldOffset);
}

void ChiTopHarness::check_reset() {
    csr_hold_ = true;
    host_begin(false, CHI_BLK_CSR_OFFSET + kHeldOffset, 0, 0);
    reset_after("a CSR read half taken");
    csr_hold_ = true;
#if CHI_TB_AXI
    // The address alone: the slave holds it until its data comes.
    dut_->s_awvalid_i = 1;
    dut_->s_awaddr_i = CHI_BLK_CSR_OFFSET + kHeldOffset;
#else
    host_begin(true, CHI_BLK_CSR_OFFSET + kHeldOffset, kRoutedData, kFullStrobe);
#endif
    reset_after("a CSR write half taken");
    // One B and one R with no access open: dropped, never an answer.
    csr_stray_ = true;
    step();
    check_.hex("stray CSR answer: CHI ID reads, not the stray data", read_chi(CHI_REG_ID), chi_id_value());
    check_.hex("stray CSR answer: a CSR read gets its own word", read32(CHI_BLK_CSR_OFFSET + kHeldOffset),
               kCsrPattern | kHeldOffset);
}

void ChiTopHarness::check_host_age() {
    write_chi(CHI_REG_HOST_ALIVE, kAliveValue);
    check_.dec("HOST_ALIVE reads back", read_chi(CHI_REG_HOST_ALIVE), kAliveValue);
    check_.dec("HOST_AGE: 0 after HOST_ALIVE", read_chi(CHI_REG_HOST_AGE), 0);
    for (std::uint32_t n = 0; n < kAgeTicks; ++n) {
        dut_->ms_tick_p_i = 1;
        step();
        dut_->ms_tick_p_i = 0;
        step();
    }
    check_.dec("HOST_AGE: one per millisecond tick", read_chi(CHI_REG_HOST_AGE), kAgeTicks);
}

void ChiTopHarness::check_monitors() {
    check_.dec("reload_p_o high outside a key write (cycles)", reload_strays_, 0);
    check_.dec("Wishbone ERR raised (cycles)", wb_errors_, 0);
    check_.that("CSR master: BREADY and RREADY held high", dut_->m_csr_bready_o && dut_->m_csr_rready_o);
    check_.dec("memory requests without the mover (cycles)", dma_moves_, 0);
    check_.dec("PHY pins driven without PHY_PINS_P (cycles)", phy_drives_, 0);
    if (CHI_TB_AXI) {
        check_.dec("AXI4-Lite slave outputs that followed an input in the cycle", comb_cycles_, 0);
        check_.that("AXI4-Lite probe ran before every edge", probed_ == edges_ && edges_ > 0);
    }
}

}  // namespace

int main(int argc, char** argv) {
    Verilated::commandArgs(argc, argv);
    ChiTopHarness harness;
    return harness.run();
}
