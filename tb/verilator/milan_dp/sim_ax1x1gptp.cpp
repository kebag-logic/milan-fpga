// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// Issue #367 physical-rate integration, boundary: milan_datapath AXI-Lite
// and MAC packet interfaces. Model: axis/gtx aliases at the contract clock,
// a one-period nominal PHC, audio/tdm = 782/1591 of axis, i_ps_clk at four
// times axis. Audio edges quantize upward to the half-period grid, phase
// accumulator starts at zero; auxiliary edges use eighth-period resolution.
// Resets assert together, clocks run for 64 axis cycles, and both resets
// release at the next axis falling edge.
// The reset arm repeats this with live traffic and discards in-flight frames.
//
// Peer: an independent 125 MHz timestamp clock, 10 us epoch offset, no
// oscillator drift. Its t2/t3 are quantized physical arrival/departure times.
// Symmetric 320 ns propagation and 20 us residence are event delays, never
// solved from a desired DUT publication. No internal DUT state is written.
// Sync is two-step at 125 ms, Announce at 1 s, Pdelay follows the DUT timer.
// RX uses an 80 ns beat period (800 Mb/s upper envelope), exact keep/last,
// reserves complete packet windows around scheduled PTP ingress, and holds
// stalled beats. TX is collected only on valid/ready, including stall arms.
//
// Audio: eight channel-distinct monotonic PCM32 ramps, six samples per AAF
// PDU, paced on the modeled audio clock (one sample per 512 edges, the TDM
// FSYNC period): the peer talker follows the DUT's INTERNAL media clock. The
// ramps pass through RX depacketization and all four backed loopback pairs
// to eight-channel TX. The CSR stream override, capture-map debug window and
// AAF_CTRL bypass are diagnostic provisioning, NOT licensed streaming.
// TDM master clocks and capture counts are measured; serial TDM input is
// digital silence. No physical render exists in this configuration.
//
// Omitted: LiteEth/PHY, preamble/FCS, MAC buffers and their timestamp error
// (#360), CPU/DDR, ACMP/SRP admission, NVM persistence,
// analog audio, pad delays, PLL lock/jitter/metastability, oscillator drift,
// MMCM DRP/phase actuation, CRF recovery, multiple peers/cease and compliance.
// Response memory is an ordered 592-byte store for GET_AVB_INFO/GET_AS_PATH;
// descriptor reads use the builder-generated AEM image with 12-cycle latency;
// NVM ports remain idle. MMCM is locked, acknowledgments idle,
// INTERNAL media source retained. Ethernet liveness toggles are synthetic.
// All protocol deadlines are simulated cycles. --negative-control corrupts
// peer residence timestamps and one received audio channel, off by default.

#include "../../common/verilator_harness.hpp"
#include "../../common/gptp_tx_flags.hpp"
#include "../../common/gptp_launch_observer.hpp"
#include "Vmilan_datapath.h"
#include "Vmilan_datapath___024root.h"
#include <verilated.h>
#include <algorithm>
#include <array>
#include <cstdint>
#include <cstdio>
#include <deque>
#include <fstream>
#include <iterator>
#include <stdexcept>
#include <string>
#include <vector>

// The contract clock, CPU_HZ in tb/verilator/nvm_capture_cpu/recipe.py. The
// Makefile derives it once and elaborates MILAN_CLK_FREQ_HZ from the same value.
#ifndef MILAN_CLK_HZ_TB
#error "MILAN_CLK_HZ_TB: build through the milan_dp Makefile, which derives it from recipe.py"
#endif

namespace {
constexpr uint64_t kHz = MILAN_CLK_HZ_TB;
//! One axis period: the PHC increment and every cycle/time conversion below.
constexpr uint64_t kPeriodNs = 1000000000 / kHz;
//! Peer-delay tolerance: one period of ingress phase plus 8 ns peer
//! quantization. The check labels spell this period (20 ns, 200 MHz and
//! 28 ns, which verify_abort.py reads) and the 782/1591 audio ratio models
//! the audio master clock at it, so a contract clock with another period
//! stops the build here rather than mislabelling its checks.
constexpr int64_t kDelayBoundNs = static_cast<int64_t>(kPeriodNs) + 8;
static_assert(kPeriodNs * kHz == 1000000000 && kDelayBoundNs == 28,
              "revisit the check labels, verify_abort.py and the audio ratio for this period");
constexpr uint64_t kPeer = 0x0080E1FFFE112233ULL;
constexpr uint64_t kGm = 0x00AACCFFFE010203ULL;
//! thisClock of gptp_ax1x1_ucode.hex (--mac 0x024b4c4b4c01, the AX7101
//! configs' station MAC, #840). IEEE 802.1AS-2011 10.3.10.2.1 d): a slave
//! port's pathTrace is the received pathSequence with thisClock appended.
constexpr uint64_t kThisClock = 0x024B4CFFFE4B4C01ULL;
//! The AX7101 station MAC and its MAC-derived entity_id (#840), the identity
//! the shipping image this leg loads carries.
constexpr uint64_t kStationMac = 0x024B4C4B4C01ULL;
constexpr uint64_t kEntityId = 0x024B4CFFFE4B4C01ULL;
//! Octet k of the station MAC in wire order, the first octet at k = 0.
constexpr uint32_t mac_octet(unsigned k) {
    return static_cast<uint32_t>(kStationMac >> (40 - 8 * k)) & 0xFFu;
}
constexpr uint64_t kSid = 0x0200000000020000ULL;
constexpr uint64_t kPropagation = 320;
constexpr uint64_t kResidence = 20000;
//! THE PEER TALKER FOLLOWS THE DUT'S MEDIA CLOCK (#656): six samples per PDU,
//! each 512 rising edges of the modeled audio clock. Since #629 (A2-a) the
//! grid aligner holds the packet grid on that clock's FSYNC at INTERNAL, and
//! the loopback queue drains on the packet grid. A talker paced on the axis
//! clock runs 10.64 ppm faster than that grid (the 782/1591 plan A ratio), so
//! the queue drops one sample every 1.958 s: an honest, counted slip between
//! two clocks, which the zero-gap order checks below are not about.
constexpr uint64_t kAafAudioEdges = 6 * 512;
constexpr unsigned kGuard = 2048;

struct Frame {
    std::vector<uint8_t> b;
    void u8(uint8_t v) { b.push_back(v); }
    void u16(uint16_t v) { u8(v >> 8); u8(v); }
    void u32(uint32_t v) { u16(v >> 16); u16(v); }
    void u48(uint64_t v) { u16(v >> 32); u32(v); }
    void u64(uint64_t v) { u32(v >> 32); u32(v); }
    void ts(uint64_t ns) { u48(ns / 1000000000); u32(ns % 1000000000); }
};

uint64_t be(const std::vector<uint8_t>& b, size_t off, size_t n) {
    if (off + n > b.size()) return UINT64_MAX;
    uint64_t v = 0;
    for (size_t i = 0; i < n; ++i) v = (v << 8) | b[off + i];
    return v;
}

//! The PHC THIS CYCLE, read where the plane reads it. The plane reads
//! `timestamp_out`, the integer-nanosecond field of the counter's own
//! accumulator (`timestamp_counter.sv`: `assign timestamp_out =
//! acc[ACC_WIDTH-1 -: COUNTER_WIDTH]`); the wire is inlined away in this
//! elaboration, so the harness reads the accumulator and takes that field.
static uint64_t phc_ns(Vmilan_datapath* dut) {
    const auto& acc = dut->rootp->milan_datapath__DOT__ts_counter__DOT__acc;
    return (static_cast<uint64_t>(acc[2]) << 40)
         | (static_cast<uint64_t>(acc[1]) << 8)
         | (acc[0] >> 24);
}

// The peer clock has its own epoch and edge quantization. It never reads PHC.
uint64_t peer_clock(uint64_t ns) { return (ns / 8) * 8 + 10000; }

Frame ptp(uint8_t type, uint16_t seq, uint16_t flags, uint16_t body) {
    Frame f;
    f.u48(0x0180C200000EULL); f.u48(0x0080E1112233ULL); f.u16(0x88F7);
    f.u8(0x10 | type); f.u8(2); f.u16(34 + body);
    f.u16(0); f.u16(flags); f.u64(0); f.u32(0);
    f.u64(kPeer); f.u16(1); f.u16(seq); f.u8(5);
    f.u8(type == 0 || type == 8 ? 0xFD : (type == 0xB ? 0 : 0x7F));
    return f;
}

Frame announce(uint16_t seq) {
    Frame f = ptp(0xB, seq, 8, 50);
    f.ts(0); f.u16(0xFFC4); f.u8(0);
    f.u8(100); f.u32(0xF8FE436A); f.u8(248); f.u64(kGm);
    f.u16(1); f.u8(0xA0); f.u16(8); f.u16(16);
    f.u64(kGm); f.u64(kPeer);
    return f;
}

Frame follow_up(uint16_t seq, uint64_t origin) {
    Frame f = ptp(8, seq, 8, 42);
    f.ts(origin); f.u16(3); f.u16(28);
    f.u48(0x0080C2000001ULL); f.u32(0); f.u16(0);
    f.u64(0); f.u32(0); f.u32(0);
    return f;
}

uint32_t sample(uint32_t index, unsigned channel) {
    // 20 bits of index fit this bounded run; channel tags occupy bits 23:20.
    return ((channel + 1) << 20) | (index & 0xFFFFF);
}

enum class TestControl { Normal, NoTx, StopTx, NoPdelay, ExtraRepeat, LargeStep };

class Harness {
 public:
    Harness(bool negative, bool extended, TestControl test_control)
        : negative_(negative), extended_(extended), test_control_(test_control) {
        check.echo_passes();
    }
    int run();

 private:
    milan::tb::Model<Vmilan_datapath> model;
    Vmilan_datapath* dut = model.get();
    milan::tb::Checker check{"ax1x1gptp physical"};
    bool negative_;
    bool extended_;
    TestControl test_control_;
    uint64_t cyc = 0;
    uint64_t audio_edges = 0;
    uint64_t ps_edges = 0;
    unsigned audio_acc = 0;
    unsigned audio_level = 0;
    unsigned fs_prev = 0;
    uint64_t fs_edges = 0;
    uint64_t first_fs = 0;
    uint64_t last_fs = 0;
    bool peer_on = false;
    bool audio_on = false;
    bool stall_on = false;
    uint64_t next_sync = 0;
    uint64_t next_announce = 0;
    uint64_t next_audio_edge = 0;
    uint16_t sync_seq = 0;
    uint16_t announce_seq = 0;
    uint32_t audio_index = 1;
    uint8_t audio_seq = 0;
    uint64_t rx_audio = 0;
    uint64_t tx_audio = 0;
    uint64_t payload_bad = 0;
    uint64_t order_bad = 0;
    uint64_t sequence_bad = 0;
    uint64_t payload_comparisons = 0;
    uint64_t order_comparisons = 0;
    uint64_t sequence_comparisons = 0;
    uint64_t good_samples = 0;
    struct OrderSlot {
        unsigned delta = 1;
        unsigned recentre = 0;
    };
    struct Recentre {
        uint64_t decision_pdu = 0;
        uint64_t output_pdu = 0;
        int step = 0;
        unsigned slots = 0;
        unsigned seen = 0;
        unsigned duplicates = 0;
        unsigned skips = 0;
        uint64_t last_wire_slot = 0;
    };
    std::array<OrderSlot, 6> order_capture{};
    std::deque<std::array<OrderSlot, 6>> order_frames;
    std::vector<Recentre> recentres;
    bool recentre_armed = false;
    unsigned recentre_pending = 0;
    unsigned recentre_active = 0;
    unsigned recentre_slots_left = 0;
    OrderSlot order_walk;
    uint64_t input_pdus = 0;
    uint64_t order_plan_bad = 0;
    uint64_t recentre_span_bad = 0;
    uint64_t recentre_slip_bad = 0;
    uint64_t recentre_complete = 0;
    bool order_control_planted = false;
    void recentre_edge();
    void grade_recentre(const OrderSlot& slot, uint64_t wire_slot);
    bool payload_started = false;
    uint32_t last_sample = 0;
    bool seq_started = false;
    uint8_t last_seq = 0;
    uint64_t audio_warm_until = 0;
    uint64_t certain_frames = 0;
    uint64_t uncertain_frames = 0;
    int require_tu = -1;
    uint64_t tu_bad = 0;
    uint64_t tu_comparisons = 0;
    uint64_t pd_requests = 0;
    uint64_t pd_answers = 0;
    uint64_t pd_first = 0;
    uint64_t pd_last = 0;
    uint64_t pd_cadence_bad = 0;
    uint64_t schedule_bad = 0;
    uint64_t stamp_origin = 0;
    int64_t oracle_delay = 0;
    std::vector<uint8_t> tx_cur;
    //! THE MAC THIS LEG STANDS IN FOR (#360). Nothing sits behind
    //! `m_axis_mac_tx_*` here, so this harness is the launch observer the
    //! plane now takes its t1 from: it reports each gPTP frame it accepted
    //! and answers the seal. Without it the plane never discharges its boot
    //! fence and emits no gPTP frame at all. This build runs the fabric and
    //! the PHC at the contract clock, so the modelled MAC's tick is one of
    //! its periods, as in the product.
    milan::tb::GptpLaunchObserver observer{kPeriodNs};
    //! Pdelay_Req frames whose launch this harness has not reported yet. A
    //! peer answers a request that was LAUNCHED; until the observer reports
    //! it there is no launch instant to answer for.
    std::deque<std::vector<uint8_t>> pd_pending;
    bool stalled = false;
    uint64_t held_data = 0;
    uint8_t held_keep = 0;
    bool held_last = false;
    uint64_t stall_beats = 0;
    uint64_t stall_bad = 0;
    uint64_t stall_until = 0;
    bool frame_stall_armed = false;
    bool frame_was_stalled = false;
    uint64_t stalled_ptp_frames = 0;
    std::array<bool, 8> completed{};
    std::deque<std::vector<uint8_t>> replies;

    struct Event {
        uint64_t at = 0;
        Frame frame;
        bool pdelay = false;
        uint64_t t1 = 0;
        uint64_t t2 = 0;
        uint64_t t3 = 0;
    };
    std::deque<Event> events;
    Event rx;
    bool rx_busy = false;
    size_t rx_off = 0;
    uint64_t rx_next = 0;
    uint64_t rx_deadline = 0;

    // Ordered response-memory face, no CPU or DDR timing claim.
    std::array<uint8_t, 592> memory{};
    bool mem_busy = false;
    uint32_t mem_addr = 0;
    unsigned mem_left = 0;
    bool mem_done = false;
    std::vector<uint8_t> descriptor;
    bool desc_busy = false;
    uint32_t desc_addr = 0;
    unsigned desc_left = 0;
    unsigned desc_wait = 0;

    struct Fires {
        bool aw = false;
        bool w = false;
        bool b = false;
        bool ar = false;
        bool r = false;
        uint32_t data = 0;
    };

    void queue(Event ev) {
        const auto pos = std::upper_bound(events.begin(), events.end(), ev.at,
            [](uint64_t at, const Event& e) { return at < e.at; });
        events.insert(pos, std::move(ev));
    }
    void run_cycles(uint64_t n) { while (n--) tick(); }
    void write(uint16_t addr, uint32_t value);
    uint32_t read(uint16_t addr);
    uint64_t read_identity(uint16_t low_addr);
    Fires tick();
    void clocks(unsigned quarter);
    void memory_drive();
    void memory_edge();
    void descriptor_drive();
    void descriptor_edge();
    void schedule();
    void receive_drive();
    void receive_edge();
    void transmit_edge();
    milan::tb::GptpTxFlags tx_flags;
    void complete_tx();
    void observer_edge();
    void answer_pdelay(const std::vector<uint8_t>& request, uint64_t t1,
                       uint64_t record_cycle);
    Frame audio_frame();
    void grade_audio(const std::vector<uint8_t>& f);
    void reset();
    void start_the_boot_restore_walk();
    void configure();
    void geometry_and_clocks();
    void publication(const char* arm, bool healthy, bool uncertain = false);
    std::vector<uint8_t> query(uint16_t command, uint16_t seq);
    void wire_publication();
    enum class Until { Deadline, Selected, SyncLost, PeerLost, StalledPtp, SelfGm, GmCertain };
    uint64_t reached_at = 0;   //!< when the last window's transition was seen; 0: it was not
    bool reached(Until until);
    void audio_window(const char* arm, uint64_t n, int tu, Until until = Until::Deadline);
    void settle_under_the_peer();
    void loss_recovery();
    void emit_every_gptp_tx_flag_type();
    int report();
};

void Harness::clocks(unsigned quarter) {
    dut->i_ps_clk = quarter & 1;
    if (quarter & 1) ++ps_edges;
    if (quarter == 0 || quarter == 4) {
        audio_acc += 782;
        if (audio_acc >= 1591) {
            audio_acc -= 1591;
            audio_level ^= 1;
            if (audio_level) ++audio_edges;
        }
        dut->clk_audio_i = audio_level;
        dut->clk_tdm_i = audio_level;
        dut->axis_clk = quarter == 4;
        dut->gtx_clk = quarter == 4;
    }
    dut->eval();
    if (dut->tdm_fsync_o && !fs_prev) {
        if (!fs_edges) first_fs = cyc;
        last_fs = cyc;
        ++fs_edges;
    }
    fs_prev = dut->tdm_fsync_o;
}

void Harness::memory_drive() {
    uint64_t data = 0;
    for (unsigned i = 0; i < 8; ++i) {
        const uint32_t off = mem_addr - 0x20100000u + i;
        data = (data << 8) | (off < memory.size() ? memory[off] : 0);
    }
    dut->i_resp_mem_req_ready = !mem_busy;
    dut->i_resp_mem_rsp_valid = mem_busy;
    dut->i_resp_mem_rsp_data = data;
    dut->i_resp_mem_rsp_last = mem_busy && mem_left == 1;
    dut->i_resp_mem_rsp_err = 0;
    dut->i_resp_mem_wr_ready = !mem_done;
    dut->i_resp_mem_wr_done = mem_done;
    dut->i_resp_mem_wr_err = 0;
}

void Harness::memory_edge() {
    if (mem_busy && dut->o_resp_mem_rsp_ready) {
        mem_addr += 8;
        if (--mem_left == 0) mem_busy = false;
    } else if (!mem_busy && dut->o_resp_mem_req_valid) {
        mem_addr = dut->o_resp_mem_req_addr;
        mem_left = dut->o_resp_mem_req_beats;
        mem_busy = mem_left != 0;
    }
    if (mem_done) mem_done = false;
    else if (dut->o_resp_mem_wr_valid) {
        for (unsigned i = 0; i < 8; ++i) {
            const uint32_t off = dut->o_resp_mem_wr_addr - 0x20100000u + i;
            if (off < memory.size() && (dut->o_resp_mem_wr_strb & (1u << i)))
                memory[off] = dut->o_resp_mem_wr_data >> (56 - 8 * i);
        }
        mem_done = true;
    }
}

void Harness::descriptor_drive() {
    uint64_t data = 0;
    for (unsigned i = 0; i < 8; ++i) {
        const uint32_t off = desc_addr - 0x20000000u + i;
        data = (data << 8) | (off < descriptor.size() ? descriptor[off] : 0);
    }
    dut->i_desc_mem_req_ready = !desc_busy;
    dut->i_desc_mem_rsp_valid = desc_busy && desc_wait == 0;
    dut->i_desc_mem_rsp_data = data;
    dut->i_desc_mem_rsp_last = desc_busy && desc_left == 1;
    dut->i_desc_mem_rsp_err = 0;
}

void Harness::descriptor_edge() {
    if (!desc_busy && dut->o_desc_mem_req_valid) {
        desc_addr = dut->o_desc_mem_req_addr;
        desc_left = dut->o_desc_mem_req_beats;
        desc_busy = desc_left != 0;
        desc_wait = 12;
    } else if (desc_busy && desc_wait) --desc_wait;
    else if (desc_busy && dut->o_desc_mem_rsp_ready) {
        desc_addr += 8;
        if (--desc_left == 0) desc_busy = false;
    }
}

Harness::Fires Harness::tick() {
    if (dut->axis_resetn) schedule();
    receive_drive();
    memory_drive(); descriptor_drive();
    // Synthetic observed Ethernet clock toggles; no PHY implementation.
    dut->i_ethrx_tgl = cyc & 1;
    dut->i_ethtx_tgl = cyc & 1;
    if (stall_on && dut->m_axis_mac_tx_tvalid && !frame_stall_armed) {
        frame_stall_armed = true;
        stall_until = cyc + 64; // every frame sees 1.28 us of backpressure
    }
    dut->m_axis_mac_tx_tready = !(stall_on && cyc < stall_until);
    for (unsigned q = 0; q < 4; ++q) clocks(q);
    Fires fire;
    fire.aw = dut->s_axi_awvalid && dut->s_axi_awready;
    fire.w = dut->s_axi_wvalid && dut->s_axi_wready;
    fire.b = dut->s_axi_bready && dut->s_axi_bvalid;
    fire.ar = dut->s_axi_arvalid && dut->s_axi_arready;
    fire.r = dut->s_axi_rready && dut->s_axi_rvalid;
    fire.data = dut->s_axi_rdata;
    if (dut->axis_resetn) {
        recentre_edge();
        receive_edge(); transmit_edge(); memory_edge(); descriptor_edge();
    }
    observer_edge();
    for (unsigned q = 4; q < 8; ++q) clocks(q);
    ++cyc;
    if (cyc % (kHz / 4) == 0) printf("PROGRESS simulated_seconds=%.2f rx_aaf=%llu tx_aaf=%llu\n", double(cyc) / kHz, static_cast<unsigned long long>(rx_audio), static_cast<unsigned long long>(tx_audio));
    return fire;
}

void Harness::write(uint16_t addr, uint32_t value) {
    dut->s_axi_awaddr = addr; dut->s_axi_awvalid = 1;
    dut->s_axi_wdata = value; dut->s_axi_wstrb = 15; dut->s_axi_wvalid = 1;
    dut->s_axi_bready = 1;
    for (unsigned g = 0; g < kGuard; ++g) {
        const Fires f = tick();
        if (f.aw) dut->s_axi_awvalid = 0;
        if (f.w) dut->s_axi_wvalid = 0;
        if (f.b) { dut->s_axi_bready = 0; return; }
    }
    throw std::runtime_error("AXI write response timeout");
}

uint32_t Harness::read(uint16_t addr) {
    dut->s_axi_araddr = addr; dut->s_axi_arvalid = 1; dut->s_axi_rready = 1;
    for (unsigned g = 0; g < kGuard; ++g) {
        const Fires f = tick();
        if (f.ar) dut->s_axi_arvalid = 0;
        if (f.r) { dut->s_axi_rready = 0; return f.data; }
    }
    throw std::runtime_error("AXI read response timeout");
}

uint64_t Harness::read_identity(uint16_t low_addr) {
    // REGISTER_MAP: the first half opens a snapshot until its complement.
    // Consume both halves even when checking reset, without a pending read
    // that could join a later live low word to an earlier snapshot high word.
    const uint32_t low = read(low_addr);
    const uint32_t high = read(low_addr + 4);
    return (uint64_t(high) << 32) | low;
}

Frame Harness::audio_frame() {
    Frame f;
    f.u48(0x91E0F0002A02ULL); f.u48(0x020000000002ULL); f.u16(0x22F0);
    f.u8(2); f.u8(0x81); f.u8(audio_seq++); f.u8(0); f.u64(kSid);
    f.u32(peer_clock(cyc * kPeriodNs) + 2000000); // 2 ms presentation offset
    f.u8(2); f.u8(0x50); f.u8(8); f.u8(32); f.u16(192); f.u16(0);
    for (unsigned s = 0; s < 6; ++s) {
        uint32_t index = audio_index;
        if (test_control_ == TestControl::ExtraRepeat && recentre_complete && !order_control_planted) {
            --index;
            order_control_planted = true;
            printf("CONTROL extra-repeat: first post-recentre input sample %u repeats %u\n",
                   audio_index, index);
        }
        for (unsigned ch = 0; ch < 8; ++ch)
            f.u32(sample(index, negative_ && ch == 3 ? 2 : ch) << 8);
        ++audio_index;
    }
    return f;
}

void Harness::schedule() {
    if (peer_on && cyc >= next_announce) {
        queue({cyc + 500, announce(announce_seq++)});
        next_announce = cyc + kHz;
    }
    if (peer_on && cyc >= next_sync) {
        const uint64_t depart = (cyc + 1000) * kPeriodNs + kPeriodNs / 2 - kPropagation;
        Frame f = ptp(0, sync_seq, 0x0208, 10); f.ts(0);
        queue({cyc + 1000, f});
        queue({cyc + 1500, follow_up(sync_seq++, peer_clock(depart))});
        next_sync = cyc + kHz / 8;
    }
    if (!rx_busy && !events.empty() && events.front().at <= cyc) {
        rx = std::move(events.front()); events.pop_front();
        rx_busy = true; rx_off = 0; rx_next = cyc; rx_deadline = cyc + kGuard;
    }
    // Leave 200 cycles for a complete AAF PDU before each PTP reservation.
    if (!rx_busy && audio_on && audio_edges >= next_audio_edge
            && (events.empty() || events.front().at > cyc + 200)) {
        rx = {cyc, audio_frame()}; rx_busy = true; rx_off = 0;
        rx_next = cyc; rx_deadline = cyc + kGuard;
        next_audio_edge += kAafAudioEdges;
    }
}

void Harness::receive_drive() {
    dut->s_axis_mac_rx_tvalid = rx_busy && cyc >= rx_next;
    dut->s_axis_mac_rx_tlast = rx_busy && rx_off + 8 >= rx.frame.b.size();
    uint64_t data = 0;
    uint8_t keep = 0;
    if (rx_busy) for (size_t i = 0; i < 8 && rx_off + i < rx.frame.b.size(); ++i) {
        data |= static_cast<uint64_t>(rx.frame.b[rx_off + i]) << (i * 8);
        keep |= 1u << i;
    }
    dut->s_axis_mac_rx_tdata = data; dut->s_axis_mac_rx_tkeep = keep;
}

void Harness::receive_edge() {
    if (!rx_busy) return;
    if (cyc > rx_deadline) throw std::runtime_error("MAC RX beat timeout");
    if (!dut->s_axis_mac_rx_tvalid || !dut->s_axis_mac_rx_tready) return;
    if (rx_off == 0 && rx.pdelay) {
        //! the same counter t1 came from: mixing a cycle-derived t4 with a
        //! PHC-derived t1 would measure the offset between the two clocks
        const uint64_t t4 = phc_ns(dut);
        // Only event times enter this oracle; publication is read afterwards.
        oracle_delay = (static_cast<int64_t>(t4 - rx.t1)
                         - static_cast<int64_t>(rx.t3 - rx.t2)) / 2;
        if (cyc != rx.at) ++schedule_bad;
        ++pd_answers;
        printf("Pdelay event seq=%llu t1=%llu t2=%llu t3=%llu t4=%llu oracle=%lld ns\n",
               static_cast<unsigned long long>(be(rx.frame.b, 44, 2)),
               static_cast<unsigned long long>(rx.t1),
               static_cast<unsigned long long>(rx.t2),
               static_cast<unsigned long long>(rx.t3),
               static_cast<unsigned long long>(t4), static_cast<long long>(oracle_delay));
    }
    rx_off += 8; rx_next = cyc + 4;
    if (rx_off >= rx.frame.b.size()) {
        if (be(rx.frame.b, 12, 2) == 0x22F0 && rx.frame.b[14] == 2) ++rx_audio;
        rx_busy = false;
    }
}

//! Report what the modelled MAC launched, and answer the requests whose
//! launch has been reported.
//!
//! The request's t1 is the LAUNCH this harness's own observer reported, not
//! the beat the datapath handed the frame over on - the second is the
//! quantity #360 retires, and it precedes the first by the whole MAC
//! pipeline. The peer therefore waits for its own observer before answering,
//! which is also why the cadence below is measured between launches.
void Harness::observer_edge() {
    observer.edge(dut, cyc, phc_ns(dut));
    while (!pd_pending.empty()) {
        uint64_t t1 = 0;
        uint64_t at = 0;
        if (!observer.t1_of(2, be(pd_pending.front(), 44, 2), &t1, &at)) break;
        const std::vector<uint8_t> request = pd_pending.front();
        pd_pending.pop_front();
        answer_pdelay(request, t1, at);
    }
}

void Harness::answer_pdelay(const std::vector<uint8_t>& request, uint64_t t1,
                            uint64_t record_cycle) {
    //! CADENCE IS A REAL-TIME PROPERTY, so it is measured on this harness's
    //! own clock and not on the PHC. The engine disciplines the PHC to the
    //! peer, so a step lands between two requests that were exactly one
    //! second apart on the wire; reading the cadence off the stepped
    //! counter would call that discipline a cadence fault.
    const uint64_t launch_ns = record_cycle * kPeriodNs - observer.correction_ns();
    if (!pd_requests) pd_first = launch_ns;
    if (pd_requests && (launch_ns - pd_last < 999900000
                       || launch_ns - pd_last > 1000100000)) ++pd_cadence_bad;
    pd_last = launch_ns; ++pd_requests;
    if (!peer_on || test_control_ == TestControl::NoPdelay) return;
    const uint64_t arrival = t1 + kPropagation;
    const uint64_t depart = arrival + kResidence;
    const uint64_t t2 = peer_clock(arrival);
    const uint64_t t3 = peer_clock(depart);
    const uint16_t seq = be(request, 44, 2);
    Frame resp = ptp(3, seq, 0x0200, 20); resp.ts(t2);
    Frame fu = ptp(0xA, seq, 0, 20); fu.ts(t3 + (negative_ ? 2000 : 0));
    for (size_t i = 34; i < 44; ++i) { resp.u8(request[i]); fu.u8(request[i]); }
    //! SCHEDULED IN CYCLES, not in PHC nanoseconds: the PHC restarts with
    //! every reset arm while this harness's cycle count does not, so a
    //! schedule derived from a PHC instant would land in another epoch. The
    //! record was delivered `correction_ns()` after the launch, so the
    //! arrival is that much closer than the event times alone suggest.
    const uint64_t at = record_cycle
        + (2 * kPropagation + kResidence - observer.correction_ns()) / kPeriodNs;
    queue({at, resp, true, t1, t2, t3});
    queue({at + 200, fu});
}

void Harness::transmit_edge() {
    if (stalled && (!dut->m_axis_mac_tx_tvalid || held_data != dut->m_axis_mac_tx_tdata
            || held_keep != dut->m_axis_mac_tx_tkeep || held_last != bool(dut->m_axis_mac_tx_tlast)))
        ++stall_bad;
    stalled = dut->m_axis_mac_tx_tvalid && !dut->m_axis_mac_tx_tready;
    if (stalled) {
        ++stall_beats; frame_was_stalled = true; held_data = dut->m_axis_mac_tx_tdata;
        held_keep = dut->m_axis_mac_tx_tkeep; held_last = dut->m_axis_mac_tx_tlast;
    }
    if (!dut->m_axis_mac_tx_tvalid || !dut->m_axis_mac_tx_tready) return;
    for (unsigned i = 0; i < 8; ++i)
        if (dut->m_axis_mac_tx_tkeep & (1u << i))
            tx_cur.push_back(dut->m_axis_mac_tx_tdata >> (8 * i));
    if (dut->m_axis_mac_tx_tlast) {
        complete_tx(); tx_cur.clear(); frame_stall_armed = false;
        frame_was_stalled = false;
    }
    if (tx_cur.size() > 2048) throw std::runtime_error("MAC TX missing tlast");
}

void Harness::complete_tx() {
    tx_flags.observe(tx_cur);
    const auto& f = tx_cur;
    if (frame_was_stalled && be(f, 12, 2) == 0x88F7) ++stalled_ptp_frames;
    //! the modelled MAC sees every frame; only the gPTP ones become records
    observer.offer(f, cyc);
    if (f.size() >= 68 && be(f, 12, 2) == 0x88F7 && (f[14] & 15) == 2)
        pd_pending.push_back(f);
    const size_t v = be(f, 12, 2) == 0x8100 ? 4 : 0;
    if (f.size() > 38 + v && be(f, 12 + v, 2) == 0x22F0 && f[14 + v] == 2)
        grade_audio(f);
    if (f.size() > 38 && be(f, 12, 2) == 0x22F0 && f[14] == 0xFB)
        replies.push_back(f);
}

// Read-only observation supplies an exact slot plan to the MAC-wire oracle.
// The expected step comes from the declared target (11 minus six arriving
// events), not from the DUT's hold/drop controls or observed audio values.
// Capture slot accounting only transports that plan to the emitted PDU.
void Harness::recentre_edge() {
    auto* r = dut->rootp;
    if (r->milan_datapath__DOT__chan_map_capture__DOT__walk_start_w) {
        if (recentre_pending) {
            recentre_active = recentre_pending;
            recentre_slots_left = recentres[recentre_active - 1].slots;
            recentre_pending = 0;
        }
        order_walk = {};
        if (recentre_slots_left) {
            const auto& event = recentres[recentre_active - 1];
            order_walk = {event.step < 0 ? 0u : static_cast<unsigned>(event.step + 1),
                          recentre_active};
            --recentre_slots_left;
        }
    }
    if (r->milan_datapath__DOT__chan_map_capture__DOT__pdu_start_w) {
        ++input_pdus;
        if (recentre_armed) {
            recentre_armed = false;
            const unsigned fill = r->milan_datapath__DOT__chan_map_capture__DOT__queue_count_r[0];
            int step = static_cast<int>(fill) - 5;
            if (test_control_ == TestControl::LargeStep && !order_control_planted && step < -1) {
                // The real recentre is unchanged. Understate its declaration
                // so its measured wire step must exceed the exact allowance.
                printf("CONTROL large-step: actual step=%d declared step=%d events\n", step, step + 1);
                ++step;
                order_control_planted = true;
            }
            const unsigned slots = step < 0 ? static_cast<unsigned>(-step) : 1;
            recentres.push_back({input_pdus, 0, step, slots, 0,
                                r->milan_datapath__DOT__lb_dup_cnt_w,
                                r->milan_datapath__DOT__lb_skip_cnt_w});
            recentre_pending = recentres.size();
            printf("RECENTRE decision=%u input_pdu=%llu cycle=%llu fill=%u step_events=%d "
                   "dup=%u skip=%u\n", recentre_pending,
                   static_cast<unsigned long long>(input_pdus),
                   static_cast<unsigned long long>(cyc), fill, step,
                   r->milan_datapath__DOT__lb_dup_cnt_w,
                   r->milan_datapath__DOT__lb_skip_cnt_w);
        }
    }
    // A pulse on a PDU's first beat arms the next PDU, matching the public
    // contract. A simultaneous walk uses the previously made decision.
    if (r->milan_datapath__DOT__settle_recentre_p_r
        && (r->milan_datapath__DOT__chan_map_capture__DOT__queue_primed_r & 1))
        recentre_armed = true;
    if (r->milan_datapath__DOT__chan_map_capture__DOT__lb_flush_i) {
        recentre_armed = false;
        recentre_pending = 0;
        recentre_slots_left = 0;
        order_walk = {};
    }
    if (r->milan_datapath__DOT__aaf_packetizer__DOT__pair_ok_w) {
        const unsigned sample_slot = r->milan_datapath__DOT__aaf_packetizer__DOT__nsamp_r[0];
        const unsigned pair_slot = r->milan_datapath__DOT__aaf_packetizer__DOT__pown_o_w;
        if (pair_slot == 0) order_capture.at(sample_slot) = order_walk;
        if (pair_slot == 3 && sample_slot == 5) {
            order_frames.push_back(order_capture);
            order_capture = {};
            if (order_frames.size() > 8) throw std::runtime_error("audio order plan exceeded eight PDUs");
        }
    }
}

void Harness::grade_recentre(const OrderSlot& slot, uint64_t wire_slot) {
    if (!slot.recentre) return;
    auto& event = recentres.at(slot.recentre - 1);
    if (!event.output_pdu) event.output_pdu = tx_audio;
    if (tx_audio > event.output_pdu + 1 ||
        (event.seen && wire_slot != event.last_wire_slot + 1)) ++recentre_span_bad;
    event.last_wire_slot = wire_slot;
    if (++event.seen != event.slots) return;
    ++recentre_complete;
    const auto* r = dut->rootp;
    const unsigned duplicates = r->milan_datapath__DOT__lb_dup_cnt_w;
    const unsigned skips = r->milan_datapath__DOT__lb_skip_cnt_w;
    if (duplicates != event.duplicates || skips != event.skips) ++recentre_slip_bad;
    printf("RECENTRE output=%u input_pdu=%llu output_pdu=%llu last_output_pdu=%llu step_events=%d "
           "dup=%u->%u skip=%u->%u\n", slot.recentre,
           static_cast<unsigned long long>(event.decision_pdu),
           static_cast<unsigned long long>(event.output_pdu),
           static_cast<unsigned long long>(tx_audio), event.step,
           event.duplicates, duplicates, event.skips, skips);
}

void Harness::grade_audio(const std::vector<uint8_t>& f) {
    const size_t v = be(f, 12, 2) == 0x8100 ? 4 : 0;
    ++tx_audio;
    std::array<OrderSlot, 6> plan{};
    if (order_frames.empty()) ++order_plan_bad;
    else { plan = order_frames.front(); order_frames.pop_front(); }
    const bool tu = f[17 + v] & 1;
    if (tu) ++uncertain_frames; else ++certain_frames;
    if (require_tu >= 0) {
        ++tu_comparisons;
        if (tu != bool(require_tu)) ++tu_bad;
    }
    if (seq_started) {
        ++sequence_comparisons;
        if (f[16 + v] != uint8_t(last_seq + 1)) ++sequence_bad;
    }
    seq_started = true; last_seq = f[16 + v];
    if (f.size() != 230 + v || f[32 + v] != 8 || be(f, 34 + v, 2) != 192) {
        ++payload_comparisons; ++payload_bad; return;
    }
    if (cyc < audio_warm_until) return;
    int observed_step = 0;
    int expected_step = 0;
    unsigned decision = 0;
    for (unsigned s = 0; s < 6; ++s) {
        const size_t off = 38 + v + 32 * s;
        const uint32_t index = (be(f, off, 4) >> 8) & 0xFFFFF;
        bool channels_ok = true;
        for (unsigned ch = 0; ch < 8; ++ch) {
            ++payload_comparisons;
            if (be(f, off + 4 * ch, 4) != (uint64_t(sample(index, ch)) << 8))
                channels_ok = false;
        }
        if (!channels_ok) ++payload_bad;
        if (payload_started) {
            ++order_comparisons;
            observed_step += static_cast<int>(index) - static_cast<int>(last_sample) - 1;
            expected_step += static_cast<int>(plan[s].delta) - 1;
            if (plan[s].recentre) decision = plan[s].recentre;
            if (index != last_sample + plan[s].delta) {
                ++order_bad;
                printf("ORDER ERROR output_pdu=%llu sample=%u last=%u index=%u expected_delta=%u recentre=%u\n",
                       static_cast<unsigned long long>(tx_audio), s, last_sample, index,
                       plan[s].delta, plan[s].recentre);
            }
            grade_recentre(plan[s], 6 * tx_audio + s);
        }
        payload_started = true; last_sample = index;
        if (channels_ok) ++good_samples;
    }
    if (decision) printf("RECENTRE WIRE decision=%u output_pdu=%llu declared_step=%d "
                         "observed_step=%d events dup=%u skip=%u\n", decision,
                         static_cast<unsigned long long>(tx_audio), expected_step, observed_step,
                         dut->rootp->milan_datapath__DOT__lb_dup_cnt_w,
                         dut->rootp->milan_datapath__DOT__lb_skip_cnt_w);
}

void Harness::reset() {
    peer_on = false; audio_on = false; stall_on = false; require_tu = -1;
    events.clear(); rx_busy = false; tx_cur.clear(); replies.clear(); stalled = false;
    frame_stall_armed = false; frame_was_stalled = false; stall_until = 0;
    dut->axis_resetn = 0; dut->gtx_resetn = 0;
    dut->s_axi_awvalid = 0; dut->s_axi_wvalid = 0; dut->s_axi_arvalid = 0;
    dut->s_axi_bready = 0; dut->s_axi_rready = 0;
    dut->i_mac_speed = 2; dut->i_link_up = 1; dut->i_full_duplex = 1;
    dut->i_mmcm_locked = 1;
    dut->i_mmcm_ps_done = 0; dut->i_mmcm_drp_rdy = 0; dut->i_mmcm_drp_do = 0;
    dut->i2s_sdout_i = 0; dut->tdm_data_i = 0;
    dut->tdm_bclk_i = 0; dut->tdm_fsync_i = 0;
    mem_busy = false; mem_done = false; desc_busy = false; desc_wait = 0;
    //! the MAC this harness stands in for is reset with the datapath, so its
    //! observer loses its position, its generation and anything it had not
    //! yet reported - exactly as `KL_gptp_gmii_launch` does
    observer.reset();
    pd_pending.clear();
    milan::tb::GptpLaunchObserver::tie_off(dut);
    run_cycles(64);
    dut->axis_resetn = 1; dut->gtx_resetn = 1;
    stamp_origin = cyc * kPeriodNs;
    pd_requests = 0; pd_answers = 0; oracle_delay = 0;
    seq_started = false; payload_started = false;
    audio_seq = 0; audio_index = 1;
    order_frames.clear(); order_capture = {}; order_walk = {};
    recentre_armed = false; recentre_pending = 0; recentre_slots_left = 0;
    run_cycles(512);
}

//! The boot restore walk, as the firmware's nvm_boot() starts it on every
//! boot. Since processor pin d352bbaa AECP is held from reset until the D3
//! walk's terminal, and PP_CTRL[1] starts it. The built AEM image is served
//! from reset, so the walk proves it and ends COMPLETE (done 1, CLOSED 0)
//! before the first AECP command; configure() follows every reset, so each
//! boot of this harness walks once.
void Harness::start_the_boot_restore_walk() {
    constexpr uint16_t kPpCtrl = 0x920;
    constexpr uint16_t kPpStat = 0x924;
    constexpr uint32_t kDone = 1u << 2;
    constexpr uint32_t kClosed = 1u << 16;
    write(kPpCtrl, read(kPpCtrl) | 0x2u);
    uint32_t stat = 0;
    for (int r = 0; r < 400 && !(stat & (kDone | kClosed)); ++r) {
        run_cycles(64);
        stat = read(kPpStat);
    }
    check.hex("[BOOT] PP_STAT the restore walk sequenced (done 1, CLOSED 0)",
              stat & (kDone | kClosed), kDone);
}

void Harness::configure() {
    start_the_boot_restore_walk();
    // MAC_ADDR_LO/HI carry the wire bytes LSB-first (REGISTER_MAP 0x108).
    write(0x108, mac_octet(0) | (mac_octet(1) << 8) | (mac_octet(2) << 16) | (mac_octet(3) << 24));
    write(0x10C, mac_octet(4) | (mac_octet(5) << 8));
    write(0x608, uint32_t(kEntityId >> 32)); write(0x604, uint32_t(kEntityId));
    check.hex("PHC reset increment is 20 ns", read(0x504), kPeriodNs << 24);
    check.hex("advertised talker geometry AAF plus CRF", read(0x618), 0x48010002);
    check.hex("advertised listener geometry AAF plus CRF", read(0x61C), 0x48010002);
    write(0x778, 0x85); write(0x6E4, 777); // inert legacy health writes
    check.hex("software cannot manufacture gPTP health", read(0x77C) & 0x10003, 1);
    check.hex("software cannot manufacture peer delay", read(0x6E4), 0);
    write(0x654, 0x00020001);
    check.hex("unlicensed talker gate closed", read(0x66C) & 8, 0);
    write(0x800, 0); write(0x814, uint32_t(kSid)); write(0x818, kSid >> 32);
    write(0x824, 0x02006000); write(0x828, 0x02050220); write(0x810, 1);
    check.hex("listener override eight-channel format", read(0x824), 0x02006000);
    write(0x900, 1);
    for (unsigned ch = 0; ch < 8; ++ch) {
        write(0x904, 0x100 | ch);
        write(0x908, 0xD000 | ((ch & 1) << 8) | (ch / 2));
    }
    write(0x654, test_control_ == TestControl::NoTx ? 0x00020001 : 0x00020003);
    check.hex("diagnostic talker bypass opens gate", read(0x66C) & 8, 8);
    printf("TRAFFIC: diagnostic AAF_CTRL bypass and CSR listener/map overrides; licensed streaming NOT RUN\n");
    audio_on = true; next_audio_edge = audio_edges;
    audio_warm_until = cyc + kHz / 100; // 10 ms settling, excluded from payload score
    peer_on = true; next_sync = cyc; next_announce = cyc + kHz / 4;
}

void Harness::geometry_and_clocks() {
    const uint32_t pairs0 = read(0x664);
    const uint64_t a0 = audio_edges;
    const uint64_t p0 = ps_edges;
    const uint64_t f0 = fs_edges;
    const uint64_t start = cyc;
    run_cycles(159100);
    const uint64_t delta = cyc - start;
    const int64_t audio_error = static_cast<int64_t>((audio_edges - a0) * 1591)
        - static_cast<int64_t>(delta * 782);
    check.that("audio ratio 782/1591 within one quantized edge", std::abs(audio_error) <= 1591);
    check.that("200 MHz auxiliary clock has four rising edges per Milan cycle",
               ps_edges - p0 == delta * 4);
    const uint32_t pairs = read(0x664) - pairs0;
    check.that("TDM8 master captures four pairs per frame", pairs > 500
        && std::abs(int64_t(pairs) - int64_t(4 * (fs_edges - f0))) <= 4);
    check.that("TDM8 FSYNC period follows audio divided by 512", fs_edges > 100
        && std::abs(double(last_fs - first_fs) / double(fs_edges - 1) - 512.0 * 1591 / 782) < 2);
    write(0x520, 4); run_cycles(32);
    const uint64_t phc0 = (uint64_t(read(0x534)) << 32) | read(0x530);
    const uint64_t c0 = cyc;
    run_cycles(10000); write(0x520, 4); run_cycles(32);
    const uint64_t phc1 = (uint64_t(read(0x534)) << 32) | read(0x530);
    check.dec("PHC advances 20 ns per modeled cycle before Sync selection", phc1 - phc0, (cyc - c0) * kPeriodNs);
}

void Harness::publication(const char* arm, bool healthy, bool uncertain) {
    const uint32_t gen0 = read(0x7E4);
    const uint64_t gm = read_identity(0x624);
    const uint64_t parent = read_identity(0x730);
    const uint32_t delay = read(0x6E4);
    const uint32_t stat = read(0x77C);
    const uint32_t gen1 = read(0x7E4);
    printf("PUBLIC %s at %.6f s: GM=%016llx parent=%016llx delay=%u oracle=%lld CLKV=%08x generation=%x/%x\n",
           arm, double(cyc) / kHz, static_cast<unsigned long long>(gm),
           static_cast<unsigned long long>(parent), delay, static_cast<long long>(oracle_delay), stat, gen0, gen1);
    check.hex("CSR snapshot publication generation stable", gen0, gen1);
    if (healthy) {
        check.hex("selected GM matches independent Announce", gm, kGm);
        check.hex("selected parent matches peer identity", parent, kPeer);
        check.hex("PathTrace has GM, parent and thisClock", gen1 & 15, 3);
        if (uncertain)
            check.hex("asCapable and Sync healthy, tu held after the grandmaster change", stat & 0x10003, 0x10003);
        else
            check.hex("asCapable and Sync healthy, uncertainty cleared", stat & 0x10003, 0x10002);
        // Bound: kDelayBoundNs. No PHY allowance.
        if (pd_answers)
            check.that("peer delay equals independent event oracle within 28 ns",
                       std::abs(int64_t(delay) - oracle_delay) <= kDelayBoundNs);
        else printf("NOT RUN: peer delay equals independent event oracle within 28 ns "
                    "(no accepted response in this reset epoch; uncounted)\n");
    } else {
        check.hex("loss clears asCapable", stat & 0x10000, 0);
        check.hex("loss leaves this station grandmaster", gm, kThisClock);
        check.hex("the grandmaster role is synchronised, uncertainty cleared", stat & 3, 2);
    }
}

std::vector<uint8_t> Harness::query(uint16_t command, uint16_t seq) {
    Frame f;
    f.u48(kStationMac); f.u48(0x0080E1112233ULL); f.u16(0x22F0);
    f.u8(0xFB); f.u8(0); f.u16(16); f.u64(kEntityId);
    f.u64(kPeer); f.u16(seq); f.u16(command);
    f.u16(command == 0x27 ? 9 : 0); f.u16(0);
    while (f.b.size() < 60) f.u8(0);
    queue({cyc + 2000, f});
    const uint64_t end = cyc + 200000;
    while (cyc < end) {
        tick();
        while (!replies.empty()) {
            auto reply = std::move(replies.front()); replies.pop_front();
            if (be(reply, 34, 2) == seq && be(reply, 36, 2) == command) return reply;
        }
    }
    return {};
}

void Harness::wire_publication() {
    const uint32_t delay = read(0x6E4);
    const uint64_t tu0 = tu_bad;
    const uint64_t tu_comparisons0 = tu_comparisons;
    require_tu = 1;
    const auto avb = query(0x27, 0x7001);
    check.dec("GET_AVB_INFO length", avb.size(), 62);
    check.dec("GET_AVB_INFO status SUCCESS", avb.size() > 16 ? avb[16] >> 3 : 255, 0);
    check.hex("GET_AVB_INFO coherent GM", be(avb, 42, 8), kGm);
    check.dec("GET_AVB_INFO delay equals CSR bank", be(avb, 50, 4), delay);
    check.that("GET_AVB_INFO asCapable agrees with CSR", avb.size() > 55 && (avb[55] & 1));
    const auto path = query(0x28, 0x7002);
    // The two answers together take about as long as one PDU interval, 125 us, so none may go out between them.
    // One more millisecond brings eight, at 8000 PDUs a second. Seven are asked for: it is not in step with the PDUs.
    const uint64_t answered = tu_comparisons;
    run_cycles(kHz / 1000);
    require_tu = -1;
    printf("TU outgoing PDUs until the last answer=%llu, and in the millisecond after it=%llu, without tu=%llu\n",
           static_cast<unsigned long long>(answered - tu_comparisons0),
           static_cast<unsigned long long>(tu_comparisons - answered), static_cast<unsigned long long>(tu_bad - tu0));
    check.that("each outgoing PDU carries tu from the first getter to 1 ms after the last answer",
               tu_comparisons - tu_comparisons0 >= 7 && tu_bad == tu0);
    check.dec("GET_AS_PATH three-identity wire length", path.size(), 66);
    check.dec("GET_AS_PATH status SUCCESS", path.size() > 16 ? path[16] >> 3 : 255, 0);
    check.dec("GET_AS_PATH control data length", be(path, 16, 2) & 0x7FF, 40);
    check.dec("GET_AS_PATH three ordered identities", be(path, 38, 4), 3);
    check.hex("GET_AS_PATH GM", be(path, 42, 8), kGm);
    check.hex("GET_AS_PATH parent", be(path, 50, 8), kPeer);
    check.hex("GET_AS_PATH ends with thisClock", be(path, 58, 8), kThisClock);
}

//! Whether public state shows the transition that a window waits for.
bool Harness::reached(Until until) {
    const uint32_t stat = until == Until::Deadline ? 0 : read(0x77C);
    switch (until) {
        // Selected names the peer as GM: this station's own
        // grandmaster role also reads sync (FPGA-gPTP #84). tu is
        // not judged here: it stays set for 2 to 2.25 s more.
        case Until::Selected: return (stat & 0x10002) == 0x10002 && pd_answers >= 2 && read_identity(0x624) == kGm;
        case Until::SyncLost: return (stat & 3) == 1;
        case Until::PeerLost: return (stat & 0x10000) == 0 && pd_requests >= pd_answers + 5;
        case Until::SelfGm: return read_identity(0x624) == kThisClock;
        case Until::GmCertain: return (stat & 3) == 2;
        case Until::StalledPtp: return stalled_ptp_frames > 0;
        case Until::Deadline: break;
    }
    return false;
}

void Harness::audio_window(const char* arm, uint64_t n, int tu, Until until) {
    printf("AUDIO arm=%s deadline=%.6f s\n", arm, double(n) / kHz);
    const uint64_t start = cyc;
    const uint64_t rx0 = rx_audio;
    const uint64_t tx0 = tx_audio;
    const uint64_t bad0 = payload_bad;
    const uint64_t order0 = order_bad;
    const uint64_t seq0 = sequence_bad;
    const uint64_t good0 = good_samples;
    const uint64_t tu0 = tu_bad;
    const uint64_t order_comparisons0 = order_comparisons;
    const uint64_t sequence_comparisons0 = sequence_comparisons;
    const uint64_t tu_comparisons0 = tu_comparisons;
    require_tu = tu;
    reached_at = 0;
    // Observe only public state, at 1 ms intervals. The deadline remains
    // the original bound; a missing transition still fails the assertions
    // below and at the caller. Ten milliseconds exceeds the unchanged
    // >50 packet / >300 sample requirements. No DUT timer is modified.
    const uint64_t end = cyc + n;
    while (cyc < end) {
        run_cycles(std::min(kHz / 1000, end - cyc));
        if (cyc - start < kHz / 100 || reached_at || !reached(until)) continue;
        reached_at = cyc;
        if (extended_) continue;
        // Drain the in-flight Pdelay pair and publication crossing.
        run_cycles(kHz / 1000);
        break;
    }
    require_tu = -1;
    printf("AUDIO elapsed=%.6f s\n", double(cyc - start) / kHz);
    printf("AUDIO result rx=%llu tx=%llu samples=%llu bad_payload=%llu bad_order=%llu\n",
        static_cast<unsigned long long>(rx_audio - rx0), static_cast<unsigned long long>(tx_audio - tx0),
        static_cast<unsigned long long>(good_samples - good0), static_cast<unsigned long long>(payload_bad - bad0),
        static_cast<unsigned long long>(order_bad - order0));
    check.that("both eight-channel packet directions active", rx_audio - rx0 > 50 && tx_audio - tx0 > 50);
    check.that("all eight channel payloads match the supplied ramp", payload_bad == bad0 && good_samples - good0 > 300);
    const auto compared = [this](const char* label, uint64_t comparisons, uint64_t errors) {
        if (comparisons) check.dec(label, errors, 0);
        else printf("NOT RUN: %s (no comparisons in this window; uncounted)\n", label);
    };
    compared("audio sample order, no duplicates or gaps", order_comparisons - order_comparisons0,
             order_bad - order0);
    compared("AAF packet sequence order", sequence_comparisons - sequence_comparisons0, sequence_bad - seq0);
    if (tu >= 0) compared("AAF uncertainty matches public stable state", tu_comparisons - tu_comparisons0,
                          tu_bad - tu0);
    else printf("NOT RUN: stable-tu comparison during transition window\n");
}

// The peer is the grandmaster since 2.25 s; its last step of the PHC restarts
// the 2 to 2.25 s. loss_recovery() judges the exact time, where one public
// event starts it: the change to the own role.
void Harness::settle_under_the_peer() {
    audio_window("settling under the peer", kHz * 5 / 2, -1, Until::GmCertain);
    publication("after backpressure", true, false);
    audio_window("healthy stable", kHz / 50, 0);
}

void Harness::loss_recovery() {
    peer_on = false; events.clear();
    const uint64_t loss = cyc;
    // FPGA-gPTP #89: the 375 ms Sync receipt timeout ages the grandmaster
    // (802.1AS-2011 10.3.11, Figure 10-13 with Cor1), so this station becomes
    // grandmaster at that timeout, measured from the last Sync it consumed,
    // at most one Sync interval before the loss. The grandmaster change sets
    // tu for 2 to 2.25 s (KL_ptp_clock_validity), and a grandmaster's own
    // time is the domain's time (#84): the role reads synchronised.
    audio_window("Sync loss transition", kHz * 45 / 100, -1, Until::SelfGm);
    const uint64_t self_gm = reached_at;
    check.that("the 375 ms Sync timeout makes this station grandmaster",
               self_gm && read_identity(0x624) == kThisClock && self_gm - loss <= kHz * 377 / 1000);
    check.hex("375 ms Sync timeout asserts tu in the synchronised master role",
              read(0x77C) & 3, 3);
    // FPGA-gPTP #90: asCapable falls at the fifth missed response (802.1AS-
    // 2011 Figure 11-8 RESET), so the loss deadline is 450 ms + 5.6 s.
    const uint64_t loss_end = loss + kHz * 605 / 100;
    audio_window("grandmaster change holdover", kHz * 24 / 10, -1, Until::GmCertain);
    const uint64_t certain = reached_at;
    // Both edges are observed by the 1 ms public poll.
    check.that("the grandmaster change holds tu for the 2 s holdover",
               certain && certain - self_gm >= kHz * 2 - kHz / 250);
    check.that("tu clears within 2.25 s of the grandmaster change",
               certain && (read(0x77C) & 3) == 2 && certain - self_gm <= kHz * 9 / 4 + kHz / 250);
    audio_window("peer loss, real fifth missed Pdelay",
                 loss_end > cyc ? loss_end - cyc : 0, 0, Until::PeerLost);
    publication("lost", false);
    // A request is judged at the next request interval. Five unanswered
    // intervals therefore finish when the sixth unanswered request starts.
    check.that("five unanswered Pdelay intervals elapsed", pd_requests >= pd_answers + 6);
    printf("LOSS elapsed %.6f s, no timer compression\n", double(cyc - loss) / kHz);
    peer_on = true; next_sync = cyc; next_announce = cyc + kHz / 4;
    audio_window("recovery transition", kHz * 3, -1, Until::Selected);
    publication("recovered", true, true);
    audio_window("recovered, tu held", kHz / 50, 1);
}

// Stop peer Announce/Sync, retain its Pdelay answers, and let the ordinary
// receipt timer select this station as GM. A peer request also drives both
// response types, so every Table 11-4 word has a real MAC-bound witness.
void Harness::emit_every_gptp_tx_flag_type() {
    next_announce = cyc + kHz * 5;
    next_sync = cyc + kHz * 5;
    require_tu = -1;
    Frame request = ptp(2, 0x7A00, 0x0000, 20);
    request.ts(0); request.u64(0); request.u16(0);
    queue({cyc + 500, request});
    // The 375 ms receipt timeout and then 2.25 s of holdover end within 3 s.
    run_cycles(kHz * (extended_ ? 4 : 3));
    check.hex("tu clears in the reset epoch too", read(0x77C) & 3, 2);
}

int Harness::report() {
    if (cyc != 0) {
        tx_flags.report([this](const char* name, uint64_t got, uint64_t expected) {
            check.dec(name, got, expected);
        }, !negative_ && test_control_ == TestControl::Normal
           ? milan::tb::GptpTxFlags::all_types : 1u << 2);
    }
    const auto cumulative = [this](const char* label, uint64_t comparisons, uint64_t errors) {
        if (comparisons) check.dec(label, errors, 0);
        else printf("NOT RUN: %s (no comparisons; uncounted)\n", label);
    };
    cumulative("all monitored audio payload errors, excluding declared warm-up", payload_comparisons, payload_bad);
    cumulative("all monitored audio sample ordering errors", order_comparisons, order_bad);
    cumulative("all monitored AAF packet sequence errors", sequence_comparisons, sequence_bad);
    cumulative("every emitted audio PDU has its capture order plan", tx_audio, order_plan_bad);
    if (!recentres.empty()) {
        check.dec("declared recentre is consecutive within at most two output PDUs", recentre_span_bad, 0);
        check.dec("every declared recentre step reached the wire", recentre_complete, recentres.size());
        check.dec("declared recentres leave both loopback slip counters unchanged", recentre_slip_bad, 0);
    } else printf("NOT RUN: declared recentre checks (no decisions; uncounted)\n");
    printf("RECENTRE totals decisions=%zu completed=%llu planted=%d\n", recentres.size(),
           static_cast<unsigned long long>(recentre_complete), order_control_planted);
    printf("AUDIO comparisons payload=%llu sample_order=%llu packet_sequence=%llu\n",
           static_cast<unsigned long long>(payload_comparisons),
           static_cast<unsigned long long>(order_comparisons),
           static_cast<unsigned long long>(sequence_comparisons));
    constexpr std::array<const char*, 8> phases = {
        "geometry and clocks", "initial audio payload", "first Pdelay exchange",
        "acquisition and public coherence", "healthy audio", "backpressure",
        "loss and recovery", "reset and reacquisition"};
    for (size_t i = 0; i < phases.size(); ++i)
        if (!completed[i]) printf("NOT RUN TO COMPLETION: %s\n", phases[i]);
    printf("simulated_duration_seconds=%.9f cycles=%llu\n", double(cyc) / kHz,
           static_cast<unsigned long long>(cyc));
    printf("clock_audio_hz=%.6f clock_axis_hz=%llu clock_ps_hz=%llu PHC_increment_ns=%llu\n", double(kHz) * 782 / 1591,
           static_cast<unsigned long long>(kHz), static_cast<unsigned long long>(4 * kHz),
           static_cast<unsigned long long>(kPeriodNs));
    printf("NOT RUN: licensed ACMP/SRP streaming; physical TDM render; CRF recovery; multiple-responder cease; PHY/MAC calibration; CPU/DDR; physical compliance\n");
    printf("NOT RUN: warm-up payload comparisons during first 10 ms of each reset epoch\n");
    printf("exit_status=%d negative_control=%d\n", check.passed() ? 0 : 1, negative_);
    return check.report();
}

int Harness::run() {
    printf("ax1x1gptp PHYSICAL: %g MHz, 782/1591 audio, %g MHz auxiliary; negative_control=%d extended=%d\n",
           kHz / 1e6, 4 * kHz / 1e6, negative_, extended_);
    try {
        std::ifstream image("obj_ax1x1gptp/aemi.bin", std::ios::binary);
        if (!image) throw std::runtime_error("generated AEM image missing");
        descriptor.assign(std::istreambuf_iterator<char>(image), std::istreambuf_iterator<char>());
        if (descriptor.empty()) throw std::runtime_error("generated AEM image empty");
        reset(); configure(); geometry_and_clocks(); completed[0] = true;
        run_cycles(kHz / 100);
        audio_window("initial payload", kHz / 50, 1);
        completed[1] = true;
        if (test_control_ == TestControl::NoTx) return report();
        if (test_control_ == TestControl::StopTx) {
            // Preserve the initial comparisons, then drain admitted traffic.
            // This proves a later empty window cannot borrow earlier evidence.
            write(0x654, 0x00020001);
            run_cycles(kHz / 100);
            audio_window("admission withheld after traffic", kHz / 50, 1);
            return report();
        }
        const auto initial_avb = query(0x27, 0x7010);
        check.dec("pre-acquisition GET_AVB_INFO length", initial_avb.size(), 62);
        check.dec("pre-acquisition GET_AVB_INFO SUCCESS", initial_avb.size() > 16 ? initial_avb[16] >> 3 : 255, 0);
        // Before any peer, this instance is its own grandmaster (IEEE 802.1AS-2011
        // 10.3.12.1.4 b) and i), with Cor1-2013).
        check.hex("pre-acquisition GET_AVB_INFO names thisClock as GM", be(initial_avb, 42, 8), kThisClock);
        run_cycles(kHz * 12 / 10);
        check.dec("first Pdelay response completed", pd_answers, 1);
        if (pd_answers == 1) {
            check.hex("one response cannot assert asCapable", read(0x77C) & 0x10000, 0);
            const uint32_t first_delay = read(0x6E4);
            printf("FIRST PDELAY published=%u oracle=%lld ns\n", first_delay, static_cast<long long>(oracle_delay));
            check.that("first peer delay matches independent event oracle within 28 ns",
                       std::abs(int64_t(first_delay) - oracle_delay) <= kDelayBoundNs);
            completed[2] = true;
        } else {
            printf("NOT RUN: one response cannot assert asCapable (first exchange absent; uncounted)\n");
            printf("NOT RUN: first peer delay matches independent event oracle within 28 ns "
                   "(first exchange absent; uncounted)\n");
        }
        if (negative_ || test_control_ == TestControl::ExtraRepeat
                      || test_control_ == TestControl::LargeStep) return report();
        audio_window("acquisition", kHz * 18 / 10, -1, Until::Selected);
        check.that("boot Pdelay occurs at 1.2 s", pd_requests >= 2
            && pd_first - stamp_origin >= 1200000000 && pd_first - stamp_origin < 1200100000);
        if (pd_requests >= 2) check.dec("Pdelay retains one-second cadence", pd_cadence_bad, 0);
        else printf("NOT RUN: Pdelay retains one-second cadence (fewer than two requests; uncounted)\n");
        if (pd_answers) check.dec("scheduled peer ingress met its event times", schedule_bad, 0);
        else printf("NOT RUN: scheduled peer ingress met its event times "
                    "(no accepted response in this reset epoch; uncounted)\n");
        publication("acquired", true, true);
        if (test_control_ == TestControl::NoPdelay) {
            printf("PDELAY event accounting requests=%llu responses=%llu\n",
                   static_cast<unsigned long long>(pd_requests), static_cast<unsigned long long>(pd_answers));
            return report();
        }
        wire_publication(); completed[3] = true;
        if (!negative_) {
            stall_on = true;
            // The next one-second DUT request is the backpressured PTP
            // witness. Acquisition finishes before 2.4 s, so allow it
            // to reach that request at 3.2 s without changing the cadence.
            // tu is still held by the grandmaster change at 2.25 s.
            audio_window("TX backpressure", extended_ ? kHz * 3 / 10 : kHz, 1, Until::StalledPtp);
            stall_on = false;
            check.that("backpressure actually stalled valid beats", stall_beats > 0);
            if (stall_beats) check.dec("TX held data keep last and valid under stalls", stall_bad, 0);
            else printf("NOT RUN: TX held data keep last and valid under stalls (no stalled beats; uncounted)\n");
            check.that("gPTP packets traversed actual backpressure", stalled_ptp_frames > 0);
            completed[5] = true;
            settle_under_the_peer(); completed[4] = true;
            loss_recovery(); completed[6] = true;
            printf("RESET: assert with audio and peer active, flush model in-flight packets\n");
            reset(); configure();
            // A reset instance is its own grandmaster again (IEEE 802.1AS-2011
            // 10.3.12.1.4 b) and i), with Cor1-2013); the parent identity
            // stays clear.
            check.hex("reset publishes thisClock as GM", read_identity(0x624), kThisClock);
            check.hex("reset clears complete public parent", read_identity(0x730), 0);
            audio_window("reset reacquisition", kHz * 3, -1, Until::Selected);
            publication("reset recovered", true, true);
            audio_window("reset recovered, tu held", kHz / 50, 1); completed[7] = true;
            if (pd_answers) check.dec("all scheduled Pdelay ingress events met deadlines", schedule_bad, 0);
            else printf("NOT RUN: all scheduled Pdelay ingress events met deadlines "
                        "(no accepted response in this reset epoch; uncounted)\n");
            check.that("all epochs retain real Pdelay cadence",
                       pd_requests >= 2 && pd_cadence_bad == 0);
            emit_every_gptp_tx_flag_type();
        } else printf("NOT RUN: long loss/backpressure/reset arms in negative-control mode\n");
    } catch (const std::exception& e) {
        check.fail(e.what());
        printf("NOT RUN: remaining arms after bounded transport failure\n");
    }
    return report();
}
}  // namespace

int main(int argc, char** argv) {
    Verilated::commandArgs(argc, argv);
    setvbuf(stdout, nullptr, _IOLBF, 0);
    bool negative = false;
    bool extended = false;
    TestControl test_control = TestControl::Normal;
    if (argc == 2 && std::string(argv[1]) == "--negative-control") negative = true;
    else if (argc == 2 && std::string(argv[1]) == "--extended") extended = true;
    else if (argc == 2 && std::string(argv[1]) == "--no-tx-control") test_control = TestControl::NoTx;
    else if (argc == 2 && std::string(argv[1]) == "--stop-tx-control") test_control = TestControl::StopTx;
    else if (argc == 2 && std::string(argv[1]) == "--no-pdelay-control") test_control = TestControl::NoPdelay;
    else if (argc == 2 && std::string(argv[1]) == "--extra-repeat-control") test_control = TestControl::ExtraRepeat;
    else if (argc == 2 && std::string(argv[1]) == "--large-step-control") test_control = TestControl::LargeStep;
    else if (argc != 1) {
        fprintf(stderr, "usage: %s [--negative-control|--extended|--no-tx-control|"
                        "--stop-tx-control|--no-pdelay-control|--extra-repeat-control|--large-step-control]\n", argv[0]);
        return 2;
    }
    Harness harness(negative, extended, test_control);
    return harness.run();
}
