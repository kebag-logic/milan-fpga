// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// sim_split.cpp - the split placement's control path, end to end (#665).
//
// tb_split_top composes KL_mbx (100 MHz, the mailbox's clock), KL_mbx_cdc, two
// byte FIFOs and milan_datapath with CTRL_SPLIT_P = 1 (50 MHz, the datapath's
// clock), as milan_soc.py's split SoC does. Every check writes the contract's
// registers through KL_mbx's host port and reads either the contract's
// registers or what the datapath's consumers read (tb_split_top's probes), so
// a check passes only through the crossing and the ctl ports:
//
//   [PUB]   the publication block reaches its class-D consumers, a sink's
//           stream_id only once SID_VALID is set, within its bound
//   [FACE]  a commit's settings reach the datapath only at the commit, every
//           one at once, and the acknowledgement clears BUSY within
//           MBX_FACE_ACK_CYCLES
//   [WIN]   each window's request is answered DONE under its own tag within
//           its wait bound, by the datapath's answer logic
//   [EDIT]  the EDIT window's ADD and REMOVE_AUDIO_MAPPINGS beats (#927): each
//           phase-4 verdict is its own record's, beat after beat, with records
//           whose capture-source words differ; a REMOVE and an ADD through
//           every phase leave the live output map holding the added cluster's
//           word, and the map is put back
//   [RX]    an ADP frame at the MAC reaches the adp ring whole; an AAF frame
//           never reaches the mailbox; a burst at the MAC past the datapath's
//           own tap FIFO is counted in the datapath's PP_DIAG[15:8] net
//   [TX]    a frame committed to the adp ring is held until both halves of the
//           station MAC are written (#839), then leaves the MAC byte for byte,
//           its beats one a clock: the control lane's frame FIFO stores it
//           whole ahead of the trunk (#1115)
//   [LINK]  the datapath's effective link sets LINK.UP, and its loss clears it
//   [EVT]   each kind of event is raised in the datapath and read as its record
//           in the event ring, with the values of the datapath and with no
//           record of another kind: a counter change with its descriptor, the
//           LINK, a live write of the audio map, AVB_INFO, AS_PATH, and the
//           GM with an id and a domain that differ
//   [RBT]   the platform's reboot request, timed at the pins in the datapath's
//           milliseconds: the PHY held once the MAC has been quiet for one, and
//           the reload words after the hold's own count, or later while
//           F_NVM.OWED says that the writer still needs the flash, up to the
//           hold's limit
//   [CLA]   at 1 Gb/s and 100 Mb/s, with the shape's AAF talker sending: a
//           class A frame arriving while a maximum control frame holds the
//           MAC boundary and the control lane's frame FIFO refuses its input
//           takes the next boundary within its hand-over, waits no more than
//           that frame's line time and the refusal, and takes a contested
//           boundary over the control lane (#1115)
//   [TAP]   KL_ctrl_split alone (tb_split_top's u_tap): each tuple class it
//           accepts is handed out whole and each it refuses is not; a burst
//           past its FIFO loses frames, and each lost control frame is
//           counted once, a refused frame or a runt never, saturating at 255
//
// Each failing check prints FAIL with its label; the tally line is the
// suite's verdict.

#include <cstdint>
#include <cstdio>
#include <algorithm>
#include <cstring>
#include <deque>
#include <memory>
#include <string>
#include <vector>

#include "Vtb_split_top.h"
#include "verilated.h"
#include "mbx_contract.h"
#include "frames.hpp"

namespace {

constexpr std::uint64_t kOwnEid = 0x0011223344556677ull;
constexpr std::uint64_t kDpCyclesPerMs = 100000; //!< AMR_MS_CYC_P at the leg's MILAN_CLK_FREQ_HZ, the default 100 MHz
constexpr std::uint64_t kRebootHoldMs = 2;       //!< the leg's REBOOT_HOLD_MS_P (Makefile, SPLIT_BUILD)
constexpr std::uint64_t kRebootHoldMaxMs = 8;    //!< ...and its REBOOT_HOLD_MAX_MS_P

class Tb {
 public:
    explicit Tb(Vtb_split_top* d) : d_(d) {}

    //! One unit: sys toggles on even units (period 4), dp on every fourth, offset by one (period 8).
    void unit() {
        ++u_;
        if (u_ % 2 == 0) {
            const bool rising = !d_->sys_clk;
            d_->sys_clk = rising;
            d_->eval();
            if (rising) {
                ++sys_cycles_;
                d_->ms_tick_p_i = 0;
            }
        } else if (u_ % 4 == 1) {
            const bool rising = !d_->dp_clk;
            if (rising) {
                tap_beat_ = d_->tap_tvalid;
                tap_take_ = d_->tap_valid && d_->tap_ready;
                tap_byte_ = d_->tap_data;
                tap_byte_last_ = d_->tap_last;
                rx_take_ = d_->rx_tvalid && d_->rx_tready;
                aw_take_ = d_->s_axi_awvalid && d_->s_axi_awready;
                w_take_ = d_->s_axi_wvalid && d_->s_axi_wready;
                b_take_ = d_->s_axi_bvalid && d_->s_axi_bready;
                ar_take_ = d_->s_axi_arvalid && d_->s_axi_arready;
                r_take_ = d_->s_axi_rvalid && d_->s_axi_rready;
                r_data_ = d_->s_axi_rdata;
                tx_take_ = d_->tx_tvalid && d_->tx_tready;
                tx_valid_ = d_->tx_tvalid;
                tx_ready_ = d_->tx_tready;
                cla_valid_ = d_->p_cla_valid;
                cla_take_ = d_->p_cla_valid && d_->p_cla_ready;
                cla_last_ = d_->p_cla_last;
                ctlf_refused_ = d_->p_ctlf_refused;
                tx_data_ = d_->tx_tdata;
                tx_keep_ = d_->tx_tkeep;
                tx_last_ = d_->tx_tlast;
            }
            d_->dp_clk = rising;
            d_->eval();
            if (rising) {
                ++dp_cycles_;
                on_dp_rise();
            }
        }
    }

    //! Run until n more sys rising edges have passed.
    void sys(std::uint64_t n) {
        const std::uint64_t until = sys_cycles_ + n;
        while (sys_cycles_ < until) unit();
    }

    void reset() {
        d_->sys_rst_n = 0;
        d_->dp_rst_n = 0;
        d_->host_req_i = 0;
        d_->rx_tvalid = 0;
        d_->tx_tready = 1;
        d_->link_up = 1;
        d_->reboot_req = 0;
        d_->mac_speed = 2;
        // the CSR window is idle but for csr_wr and csr_rd: no request, every response taken
        d_->s_axi_awvalid = 0;
        d_->s_axi_wvalid = 0;
        d_->s_axi_arvalid = 0;
        d_->s_axi_bready = 1;
        d_->s_axi_rready = 1;
        d_->tap_tvalid = 0;
        d_->tap_ready = 1;
        sys(20);
        d_->sys_rst_n = 1;
        release_dp();
        sys(20);
    }

    //! The datapath's own reset released, and the clock it counts its milliseconds from.
    void release_dp() {
        d_->dp_rst_n = 1;
        dp_released_ = dp_cycles_;
    }
    std::uint64_t dp_since_reset() const { return dp_cycles_ - dp_released_; }

    //! Run to just past the next rising edge of the datapath clock.
    void dp_clock() {
        const std::uint64_t now = dp_cycles_;
        while (dp_cycles_ == now) unit();
    }

    //! One host access: the request for one sys cycle, then the cycle its ack arrives.
    std::uint32_t access(std::uint32_t byte_off, bool we, std::uint32_t v) {
        drive_host(byte_off, we, v);
        for (int i = 0; i < 8; ++i) {
            if (d_->host_ack_o) {
                const std::uint32_t r = d_->host_rdata_o;
                sys(1);
                return r;
            }
            sys(1);
        }
        std::printf("FAIL host access at 0x%x never acknowledged\n", byte_off);
        ++fail_;
        return 0;
    }
    void wr(std::uint32_t off, std::uint32_t v) { (void)access(off, true, v); }
    std::uint32_t rd(std::uint32_t off) { return access(off, false, 0); }

    //! One write to the datapath's CSR window (AXI4-Lite on dp_clk), address and data offered together, as the
    //! platform's configure step makes it; returns once its response is taken.
    void csr_wr(std::uint16_t addr, std::uint32_t v) {
        d_->s_axi_awaddr = addr;
        d_->s_axi_wdata = v;
        d_->s_axi_wstrb = 0xF;
        d_->s_axi_awvalid = 1;
        d_->s_axi_wvalid = 1;
        const std::uint64_t b0 = b_count_;
        for (int i = 0; i < 400 && b_count_ == b0; ++i) sys(1);
        if (b_count_ == b0) {
            std::printf("FAIL CSR write at 0x%x never answered\n", addr);
            ++fail_;
        }
    }
    //! One read of the datapath's CSR window (AXI4-Lite on dp_clk); returns the word once its response is taken.
    //! The bound covers the defaults sweep after reset, during which the window takes no read.
    std::uint32_t csr_rd(std::uint16_t addr) {
        d_->s_axi_araddr = addr;
        d_->s_axi_arvalid = 1;
        const std::uint64_t r0 = r_count_;
        for (int i = 0; i < 2000 && r_count_ == r0; ++i) sys(1);
        if (r_count_ == r0) {
            std::printf("FAIL CSR read at 0x%x never answered\n", addr);
            ++fail_;
        }
        return r_word_;
    }

    //! Queue a frame for the MAC's receive side, little lane order.
    //! `bad`: its last beat is marked, as the MAC does for a wrong FCS.
    void mac_rx(const std::vector<std::uint8_t>& f, bool bad = false) {
        for (std::size_t k = 0; k < f.size(); k += 8) {
            Beat b{};
            for (std::size_t j = 0; j < 8 && k + j < f.size(); ++j) {
                b.data |= static_cast<std::uint64_t>(f[k + j]) << (8u * j);
                b.keep |= 1u << j;
            }
            b.last = (k + 8 >= f.size());
            b.bad = b.last && bad;
            rx_q_.push_back(b);
        }
    }

    //! Queue a frame for u_tap's receive side, little lane order; the tap takes a beat a cycle.
    //! `bad`: its last beat is marked, as the MAC does for a wrong FCS.
    void tap_send(const std::vector<std::uint8_t>& f, bool bad = false) {
        for (std::size_t k = 0; k < f.size(); k += 8) {
            Beat b{};
            for (std::size_t j = 0; j < 8 && k + j < f.size(); ++j) {
                b.data |= static_cast<std::uint64_t>(f[k + j]) << (8u * j);
                b.keep |= 1u << j;
            }
            b.last = (k + 8 >= f.size());
            b.bad = b.last && bad;
            tap_q_.push_back(b);
        }
    }
    //! Hold u_tap's byte side (the mailbox not ready), or release it.
    void tap_hold(bool hold) { d_->tap_ready = hold ? 0 : 1; }
    bool tap_idle() const { return tap_q_.empty() && !d_->tap_tvalid; }

    //! The MAC's acceptance: with rate 0 it takes every beat; else at the line rate, in sixteenths of an octet a
    //! datapath clock (40 at 1 Gb/s, 4 at 100 Mb/s, 50 MHz), each frame charged its octets and 24 more for its
    //! FCS, preamble, start delimiter and gap. hold refuses every beat, a MAC with no room.
    void line(unsigned rate) {
        rate_ = rate;
        credit_ = 0;
    }
    void mac_hold(bool hold) { hold_ = hold; }

    //! A frame the MAC sent: the datapath clocks of its first and last beats, the clocks the MAC was ready until
    //! each, an idle clock while the MAC was ready inside it, and a refused beat that changed before it was taken
    struct Sent {
        std::uint64_t first = 0;
        std::uint64_t last = 0;
        std::uint64_t ready_first = 0;
        std::uint64_t ready_last = 0;
        bool bubble = false;
        bool unstable = false;
    };
    std::vector<Sent> sent;
    //! A class A frame's first beat offered at adp_tx_mux: its clock, the control FIFO refusing its input then,
    //! and the clock that beat was taken
    struct Arrival {
        std::uint64_t at = 0;
        std::uint64_t taken = 0;
        bool refused = false;
    };
    std::vector<Arrival> arrivals;
    std::uint64_t dp_cycles() const { return dp_cycles_; }
    bool ctlf_refused() const { return ctlf_refused_; }
    //! the octets of the frame the MAC is taking
    const std::vector<std::uint8_t>& tx_open() const { return tx_cur_; }

    std::vector<std::vector<std::uint8_t>> tx_frames;   //!< every frame the MAC sent
    std::vector<bool> tx_spaced;                        //!< ...an idle cycle between two of its beats
    std::vector<std::vector<std::uint8_t>> tap_out;     //!< every frame u_tap handed out
    std::uint64_t sys_cycles() const { return sys_cycles_; }
    Vtb_split_top* dut() { return d_; }

    void check(const char* label, bool ok) {
        ++checks_;
        if (!ok) {
            ++fail_;
            std::printf("FAIL %s\n", label);
        }
    }
    void check_eq(const char* label, std::uint64_t got, std::uint64_t want) {
        ++checks_;
        if (got != want) {
            ++fail_;
            std::printf("FAIL %s: got 0x%llx, want 0x%llx\n", label, static_cast<unsigned long long>(got),
                        static_cast<unsigned long long>(want));
        }
    }
    int finish() const {
        std::printf("checks: %d   failures: %d\n", checks_, fail_);
        return fail_ ? 1 : 0;
    }

 private:
    struct Beat {
        std::uint64_t data = 0;
        std::uint32_t keep = 0;
        bool last = false;
        bool bad = false;
    };

    void drive_host(std::uint32_t byte_off, bool we, std::uint32_t v) {
        d_->host_req_i = 1;
        d_->host_we_i = we;
        d_->host_addr_i = byte_off / 4u;
        d_->host_wdata_i = v;
        d_->host_be_i = 0xF;
        sys(1);
        d_->host_req_i = 0;
        d_->host_we_i = 0;
    }

    void on_dp_rise() {
        if (aw_take_) d_->s_axi_awvalid = 0;
        if (w_take_) d_->s_axi_wvalid = 0;
        if (b_take_) ++b_count_;
        if (ar_take_) d_->s_axi_arvalid = 0;
        if (r_take_) {
            r_word_ = r_data_;
            ++r_count_;
        }
        if (tap_beat_ && !tap_q_.empty()) tap_q_.pop_front();
        if (tap_q_.empty()) {
            d_->tap_tvalid = 0;
            d_->tap_tlast = 0;
        } else {
            d_->tap_tvalid = 1;
            d_->tap_tdata = tap_q_.front().data;
            d_->tap_tkeep = tap_q_.front().keep;
            d_->tap_tlast = tap_q_.front().last;
            d_->tap_tuser = tap_q_.front().bad;
        }
        if (tap_take_) {
            tap_cur_.push_back(tap_byte_);
            if (tap_byte_last_) {
                tap_out.push_back(tap_cur_);
                tap_cur_.clear();
            }
        }
        if (rx_take_ && !rx_q_.empty()) rx_q_.erase(rx_q_.begin());
        if (rx_q_.empty()) {
            d_->rx_tvalid = 0;
            d_->rx_tlast = 0;
        } else {
            d_->rx_tvalid = 1;
            d_->rx_tdata = rx_q_.front().data;
            d_->rx_tkeep = rx_q_.front().keep;
            d_->rx_tlast = rx_q_.front().last;
            d_->rx_tuser = rx_q_.front().bad;
        }
        if (tx_ready_) ++ready_cycles_;
        // inside a frame: an idle clock the MAC was ready, or a refused beat that changed before it was taken
        if (!tx_cur_.empty() && tx_ready_ && !tx_valid_) sent_.bubble = true;
        if (held_ && (!tx_valid_ || tx_data_ != held_data_ || tx_keep_ != held_keep_ || tx_last_ != held_last_)) {
            sent_.unstable = true;
        }
        held_ = tx_valid_ && !tx_ready_;
        held_data_ = tx_data_;
        held_keep_ = tx_keep_;
        held_last_ = tx_last_;
        if (cla_valid_ && !cla_open_) {
            arrivals.push_back({dp_cycles_, 0, ctlf_refused_});
            cla_open_ = true;
            cla_wait_ = true;
        }
        if (cla_take_ && cla_wait_) {
            arrivals.back().taken = dp_cycles_;
            cla_wait_ = false;
        }
        if (cla_take_ && cla_last_) cla_open_ = false;
        if (tx_take_ && tx_cur_.empty()) {
            sent_.first = dp_cycles_;
            sent_.ready_first = ready_cycles_;
        }
        if (tx_take_) {
            //! a beat taken a cycle after the frame's previous one, the MAC always ready
            if (!tx_cur_.empty() && dp_cycles_ != tx_prev_cycle_ + 1) tx_cur_spaced_ = true;
            tx_prev_cycle_ = dp_cycles_;
            for (unsigned j = 0; j < 8; ++j) {
                if (tx_keep_ & (1u << j)) tx_cur_.push_back(static_cast<std::uint8_t>(tx_data_ >> (8u * j)));
            }
            if (tx_last_) {
                sent_.last = dp_cycles_;
                sent_.ready_last = ready_cycles_;
                sent.push_back(sent_);
                sent_ = Sent{};
                tx_frames.push_back(tx_cur_);
                tx_spaced.push_back(tx_cur_spaced_);
                tx_cur_.clear();
                tx_cur_spaced_ = false;
            }
        }
        if (rate_ != 0) {
            if (tx_take_) credit_ -= 16 * __builtin_popcount(tx_keep_) + (tx_last_ ? 16 * 24 : 0);
            credit_ = std::min<long>(credit_ + rate_, 127);
        }
        d_->tx_tready = !hold_ && (rate_ == 0 || credit_ >= 0);
    }

    Vtb_split_top* d_;
    std::uint64_t u_ = 0;
    std::uint64_t sys_cycles_ = 0;
    std::uint64_t dp_cycles_ = 0;
    std::uint64_t dp_released_ = 0;  //!< dp_cycles_ when the datapath's reset was last released
    std::vector<Beat> rx_q_;
    bool rx_take_ = false;
    bool aw_take_ = false;
    bool w_take_ = false;
    bool b_take_ = false;
    std::uint64_t b_count_ = 0;
    bool ar_take_ = false;
    bool r_take_ = false;
    std::uint32_t r_data_ = 0;
    std::uint32_t r_word_ = 0;
    std::uint64_t r_count_ = 0;
    bool tx_take_ = false;
    bool tx_last_ = false;
    std::uint64_t tx_data_ = 0;
    std::uint32_t tx_keep_ = 0;
    std::vector<std::uint8_t> tx_cur_;
    bool tx_cur_spaced_ = false;
    bool tx_valid_ = false;
    bool tx_ready_ = false;
    std::uint64_t ready_cycles_ = 0;
    Sent sent_;
    bool held_ = false;
    std::uint64_t held_data_ = 0;
    std::uint32_t held_keep_ = 0;
    bool held_last_ = false;
    bool cla_valid_ = false;
    bool cla_take_ = false;
    bool cla_last_ = false;
    bool cla_open_ = false;
    bool cla_wait_ = false;
    bool ctlf_refused_ = false;
    unsigned rate_ = 0;
    long credit_ = 0;
    bool hold_ = false;
    std::uint64_t tx_prev_cycle_ = 0;
    std::deque<Beat> tap_q_;
    bool tap_beat_ = false;
    bool tap_take_ = false;
    bool tap_byte_last_ = false;
    std::uint8_t tap_byte_ = 0;
    std::vector<std::uint8_t> tap_cur_;
    int checks_ = 0;
    int fail_ = 0;
};

std::uint32_t pub(std::uint32_t reg) { return MBX_PUB_BASE + reg; }
std::uint32_t pub_sink(unsigned k, std::uint32_t reg) { return MBX_PUB_BASE + MBX_PUB_SINK_BASE + MBX_PUB_SINK_STRIDE * k + reg; }
std::uint32_t pub_src(unsigned s, std::uint32_t reg) { return MBX_PUB_BASE + MBX_PUB_SRC_BASE + MBX_PUB_SRC_STRIDE * s + reg; }
std::uint32_t face(std::uint32_t reg) { return MBX_FACE_BASE + reg; }
std::uint32_t face_src(unsigned s, std::uint32_t reg) { return MBX_FACE_BASE + MBX_FACE_SOURCE_BASE + MBX_FACE_SOURCE_STRIDE * s + reg; }
std::uint32_t ch_reg(unsigned ch, std::uint32_t reg) { return MBX_CH_BASE + MBX_CH_STRIDE * ch + reg; }

//! Wait until pred() holds or n sys cycles pass; the cycles it took, or n + 1.
template <class Pred>
std::uint64_t wait_for(Tb& tb, Pred pred, std::uint64_t n) {
    for (std::uint64_t i = 0; i <= n; ++i) {
        if (pred()) return i;
        tb.sys(1);
    }
    return n + 1;
}

void check_pub(Tb& tb) {
    auto* d = tb.dut();
    const std::uint64_t sid = 0x91E0F00001230001ull;
    const std::uint32_t bound_started = (1u << MBX_BINDING_BOUND_LSB) | (1u << MBX_BINDING_STARTED_LSB);
    // the firmware's order (mbx_pub_sink): BINDING without SID_VALID, the two words, then BINDING with it
    tb.wr(pub_sink(0, MBX_PUB_SINK_REG_BINDING), bound_started);
    tb.wr(pub_sink(0, MBX_PUB_SINK_REG_SID_LO), static_cast<std::uint32_t>(sid));
    tb.wr(pub_sink(0, MBX_PUB_SINK_REG_SID_HI), static_cast<std::uint32_t>(sid >> 32));
    tb.sys(60);
    tb.check_eq("[PUB] sink 0 bound reaches the listener", d->p_bound & 1u, 1);
    tb.check_eq("[PUB] sink 0 started reaches the listener", d->p_started & 1u, 1);
    tb.check_eq("[PUB] a stream_id without SID_VALID never reaches the listener", d->p_bound_sid0, 0);
    tb.wr(pub_sink(0, MBX_PUB_SINK_REG_BINDING), bound_started | (1u << MBX_BINDING_SID_VALID_LSB));
    const std::uint64_t took = wait_for(tb, [&] { return d->p_bound_sid0 == sid; }, 60);
    tb.check("[PUB] the stream_id reaches the listener once SID_VALID is set, within 60 mailbox cycles", took <= 60);
    std::printf("[PUB] SID_VALID to the listener: %llu mailbox cycles\n", static_cast<unsigned long long>(took));
    // a move of STARTED alone keeps the stream
    tb.wr(pub_sink(0, MBX_PUB_SINK_REG_BINDING), (1u << MBX_BINDING_BOUND_LSB) | (1u << MBX_BINDING_SID_VALID_LSB));
    tb.sys(60);
    tb.check_eq("[PUB] STOP moves started alone", d->p_started & 1u, 0);
    tb.check_eq("[PUB] ...and keeps the settled stream", d->p_bound_sid0, sid);
    // the source side and the interface registers
    const std::uint64_t src_sid = 0x0011223344550000ull;
    tb.wr(pub_src(0, MBX_PUB_SRC_REG_SRC_SID_LO), static_cast<std::uint32_t>(src_sid));
    tb.wr(pub_src(0, MBX_PUB_SRC_REG_SRC_SID_HI), static_cast<std::uint32_t>(src_sid >> 32));
    tb.wr(pub(MBX_PUB_REG_DA_GATE), 1u);
    tb.wr(pub(MBX_PUB_REG_LICENCE), 1u);
    tb.wr(pub(MBX_PUB_REG_TALKER_DECL), 1u);
    tb.wr(pub(MBX_PUB_REG_IDLE_SLOPE), 1234567u);
    tb.wr(pub(MBX_PUB_REG_SR_DOMAIN), (2u << MBX_SR_DOMAIN_VID_LSB) | (3u << MBX_SR_DOMAIN_PRIORITY_LSB) |
                                          (1u << MBX_SR_DOMAIN_ADOPTED_LSB));
    tb.sys(60);
    tb.check_eq("[PUB] DA_GATE.OPEN reaches the talker's declaration predicate", d->p_declaring & 1u, 1);
    tb.check_eq("[PUB] LICENCE.ACTIVE reaches the stream gate's ACTIVE term", d->p_active & 1u, 1);
    tb.check_eq("[PUB] ...and its admitted term", d->p_admitted & 1u, 1);
    // the declaration state's encoding {0 NONE, 1 ADVERTISE, 2 FAILED}, as GET_STREAM_INFO reads it
    tb.check_eq("[PUB] TALKER_DECL.DECLARED reaches the declaration state as ADVERTISE", d->p_tk_decl0, 1);
    tb.check_eq("[PUB] the talker stream_id reaches the framer", d->p_src_sid0, src_sid);
    tb.check_eq("[PUB] IDLE_SLOPE.BPS", d->p_slope, 1234567u);
    tb.check_eq("[PUB] SR_DOMAIN.VID", d->p_vid, 2);
    tb.check_eq("[PUB] SR_DOMAIN.PRIORITY", d->p_prio, 3);
    tb.check_eq("[PUB] SR_DOMAIN.ADOPTED", d->p_adopted, 1);
}

//! #867 item 6: LICENCE reaches the policer as the all-fabric build's ACTIVE
//! AND admitted does. The split's generate drives the two nets the processor
//! drives in the all-fabric build (pp_cd_srp_active_w, pp_cd_srp_sr_admitted_w);
//! the stream gate every talker's emission reads (lwsrp_stream_gate) and every
//! consumer after it are outside the generate, one RTL in both placements. So
//! bit s alone must reach both nets and the gate as bit s alone, for every
//! talker of the shape, the CRF source's licence term must read the top bit,
//! and a cleared LICENCE must close them all.
void check_policer(Tb& tb) {
    auto* d = tb.dut();
    const unsigned n = d->p_n_talkers;
    tb.check("[POL] the shape has a talker for the stream gate to police", n >= 1 && n <= 16);
    for (unsigned s = 0; s < n && s < 16; ++s) {
        tb.wr(pub(MBX_PUB_REG_LICENCE), 1u << s);
        tb.sys(60);
        std::printf("[POL] LICENCE 0x%04x: active 0x%04x admitted 0x%04x gate 0x%04x crf %u\n", 1u << s,
                    static_cast<unsigned>(d->p_active), static_cast<unsigned>(d->p_admitted),
                    static_cast<unsigned>(d->p_stream_gate), static_cast<unsigned>(d->p_crf_res_active));
        tb.check_eq("[POL] LICENCE bit s alone reaches ACTIVE as bit s alone", d->p_active, 1u << s);
        tb.check_eq("[POL] ...and admitted as bit s alone", d->p_admitted, 1u << s);
        tb.check_eq("[POL] ...and opens source s's stream gate alone", d->p_stream_gate, 1u << s);
        tb.check_eq("[POL] the CRF source's licence term reads the gate's top bit", d->p_crf_res_active,
                    d->p_crf_tk && s == n - 1 ? 1u : 0u);
    }
    tb.wr(pub(MBX_PUB_REG_LICENCE), 0u);
    tb.sys(60);
    tb.check_eq("[POL] a cleared LICENCE closes every stream gate", d->p_stream_gate, 0);
    tb.check_eq("[POL] ...and the CRF source's licence term", d->p_crf_res_active, 0);
}

void check_face(Tb& tb) {
    auto* d = tb.dut();
    const std::uint64_t fmt = 0x0205022000806000ull;
    tb.wr(face(MBX_FACE_REG_F_CLOCK), 1u << MBX_F_CLOCK_SOURCE_INDEX_LSB);
    tb.wr(face(MBX_FACE_REG_F_ENTITY), 255u << MBX_F_ENTITY_IDENTIFY_LSB);
    tb.wr(face(MBX_FACE_REG_F_AECP), 1u << MBX_F_AECP_LOCK_HELD_LSB);
    tb.wr(face(MBX_FACE_REG_F_RESTORE), 1u << MBX_F_RESTORE_DONE_LSB);
    tb.wr(face(MBX_FACE_REG_F_NVM), 1u << MBX_F_NVM_BACKED_LSB);
    tb.wr(face_src(0, MBX_FACE_SRC_REG_F_PT_OFFSET), 2000000u);
    tb.wr(face_src(0, MBX_FACE_SRC_REG_F_FMT_OUT_LO), static_cast<std::uint32_t>(fmt));
    tb.wr(face_src(0, MBX_FACE_SRC_REG_F_FMT_OUT_HI), static_cast<std::uint32_t>(fmt >> 32));
    tb.wr(face_src(0, MBX_FACE_SRC_REG_F_SRC_VALID), (1u << MBX_F_SRC_VALID_PT_OFFSET_LSB) |
                                                         (1u << MBX_F_SRC_VALID_FMT_OUT_LSB));
    tb.sys(60);
    tb.check_eq("[FACE] a setting not committed does not reach the datapath", d->p_clk_src, 0);
    tb.check_eq("[FACE] ...nor a format", d->p_fmt_out0, 0);
    tb.wr(face(MBX_FACE_REG_F_COMMIT), 1u << MBX_F_COMMIT_GO_LSB);
    const std::uint64_t took = wait_for(tb, [&] {
        return !(tb.rd(face(MBX_FACE_REG_F_STATUS)) & (1u << MBX_F_STATUS_BUSY_LSB));
    }, MBX_FACE_ACK_CYCLES);
    tb.check("[FACE] the commit is acknowledged within MBX_FACE_ACK_CYCLES", took <= MBX_FACE_ACK_CYCLES);
    std::printf("[FACE] commit to BUSY clear: %llu polls\n", static_cast<unsigned long long>(took));
    tb.check_eq("[FACE] F_CLOCK.SOURCE_INDEX reaches the media clock's selector", d->p_clk_src, 1);
    tb.check_eq("[FACE] F_ENTITY.IDENTIFY", d->p_identify, 255);
    tb.check_eq("[FACE] F_AECP.LOCK_HELD reaches the map lock", d->p_lock_held, 1);
    tb.check_eq("[FACE] F_RESTORE.DONE reaches CSR status", d->p_restore_done, 1);
    tb.check_eq("[FACE] F_NVM.BACKED reaches the REBOOT drain", d->p_nvm_backed, 1);
    tb.check_eq("[FACE] source 0's F_FMT_OUT", d->p_fmt_out0, fmt);
    tb.check_eq("[FACE] ...its valid bit", d->p_fmt_out_v0, 1);
    tb.check_eq("[FACE] source 0's F_PT_OFFSET", d->p_pt_offset0, 2000000u);
}

//! One window: its request words, GO, and the answer; the status it closed with.
struct Win {
    const char* name;
    std::uint32_t req;
    std::uint32_t cmd;
    std::uint32_t status;
    std::uint32_t data_lo;
    std::uint32_t data_hi;
    std::uint32_t done_lsb;
    std::uint32_t timeout_lsb;
    std::uint32_t tag_lsb;
    std::uint32_t wait;
};

std::uint32_t run_window(Tb& tb, const Win& w, std::uint64_t* data, std::uint64_t* took) {
    tb.wr(face(w.cmd), 1u);
    *took = wait_for(tb, [&] {
        const std::uint32_t s = tb.rd(face(w.status));
        return ((s >> w.done_lsb) & 1u) || ((s >> w.timeout_lsb) & 1u);
    }, 4u * w.wait);
    const std::uint32_t s = tb.rd(face(w.status));
    *data = tb.rd(face(w.data_lo));
    if (w.data_hi != w.data_lo) *data |= static_cast<std::uint64_t>(tb.rd(face(w.data_hi))) << 32;
    return s;
}

void check_windows(Tb& tb) {
    const Win ctr{"CTR", MBX_FACE_REG_CTR_REQ, MBX_FACE_REG_CTR_CMD, MBX_FACE_REG_CTR_STATUS, MBX_FACE_REG_CTR_DATA,
                  MBX_FACE_REG_CTR_DATA, MBX_CTR_STATUS_DONE_LSB, MBX_CTR_STATUS_TIMEOUT_LSB, MBX_CTR_STATUS_TAG_LSB,
                  MBX_WIN_CTR_WAIT_CYCLES};
    const Win amap{"AMAP", MBX_FACE_REG_AMAP_REQ, MBX_FACE_REG_AMAP_CMD, MBX_FACE_REG_AMAP_STATUS,
                   MBX_FACE_REG_AMAP_DATA_LO, MBX_FACE_REG_AMAP_DATA_HI, MBX_AMAP_STATUS_DONE_LSB,
                   MBX_AMAP_STATUS_TIMEOUT_LSB, MBX_AMAP_STATUS_TAG_LSB, MBX_WIN_AMAP_WAIT_CYCLES};
    const Win gsi{"GSI", MBX_FACE_REG_GSI_REQ, MBX_FACE_REG_GSI_CMD, MBX_FACE_REG_GSI_STATUS, MBX_FACE_REG_GSI_DATA_LO,
                  MBX_FACE_REG_GSI_DATA_HI, MBX_GSI_STATUS_DONE_LSB, MBX_GSI_STATUS_TIMEOUT_LSB,
                  MBX_GSI_STATUS_TAG_LSB, MBX_WIN_GSI_WAIT_CYCLES};
    // GET_COUNTERS of STREAM_OUTPUT 0 (IEEE 1722.1-2021 7.4.42), word 0, its STREAM_START counter
    tb.wr(face(MBX_FACE_REG_CTR_REQ), (0x0006u << MBX_CTR_REQ_TYPE_LSB) | (0u << MBX_CTR_REQ_INDEX_LSB));
    tb.wr(face(MBX_FACE_REG_CTR_WORD), 0u);
    std::uint64_t data = 0;
    std::uint64_t took = 0;
    for (unsigned round = 0; round < 2; ++round) {
        const std::uint32_t s = run_window(tb, ctr, &data, &took);
        tb.check("[WIN] CTR closes DONE, not TIMEOUT", ((s >> ctr.done_lsb) & 1u) && !((s >> ctr.timeout_lsb) & 1u));
        tb.check_eq("[WIN] CTR's answer carries the request's tag, a new one each GO", (s >> ctr.tag_lsb) & 0xFu,
                    round + 1u);
        std::printf("[WIN] CTR round %u: status 0x%x data 0x%llx in %llu polls\n", round, s,
                    static_cast<unsigned long long>(data), static_cast<unsigned long long>(took));
    }
    // GET_AUDIO_MAP of STREAM_PORT_OUTPUT 0, map 0 (IEEE 1722.1-2021 7.4.44)
    tb.wr(face(MBX_FACE_REG_AMAP_REQ), (0x000Fu << MBX_AMAP_REQ_TYPE_LSB) | (0u << MBX_AMAP_REQ_INDEX_LSB));
    tb.wr(face(MBX_FACE_REG_AMAP_PAGE), 0u);
    std::uint32_t s = run_window(tb, amap, &data, &took);
    tb.check("[WIN] AMAP closes DONE, not TIMEOUT", ((s >> amap.done_lsb) & 1u) && !((s >> amap.timeout_lsb) & 1u));
    std::printf("[WIN] AMAP: status 0x%x data 0x%llx in %llu polls\n", s, static_cast<unsigned long long>(data),
                static_cast<unsigned long long>(took));
    // GET_STREAM_INFO of STREAM_INPUT 0 (IEEE 1722.1-2021 7.4.16)
    tb.wr(face(MBX_FACE_REG_GSI_REQ), (0x0005u << MBX_GSI_REQ_TYPE_LSB) | (0u << MBX_GSI_REQ_INDEX_LSB));
    tb.wr(face(MBX_FACE_REG_GSI_SEL), 0u);
    s = run_window(tb, gsi, &data, &took);
    tb.check("[WIN] GSI closes DONE, not TIMEOUT", ((s >> gsi.done_lsb) & 1u) && !((s >> gsi.timeout_lsb) & 1u));
    std::printf("[WIN] GSI: status 0x%x data 0x%llx in %llu polls\n", s, static_cast<unsigned long long>(data),
                static_cast<unsigned long long>(took));
    // the same request again: the answer is the datapath's served word, not a stale one
    std::uint64_t again = 0;
    s = run_window(tb, gsi, &again, &took);
    tb.check_eq("[WIN] GSI answers the same request with the same word", again, data);
    tb.check("[WIN] ...and that word is not the empty one", data != 0);
    std::uint64_t map0 = 0;
    std::uint64_t map1 = 0;
    (void)run_window(tb, amap, &map0, &took);
    (void)run_window(tb, amap, &map1, &took);
    tb.check_eq("[WIN] AMAP answers the same request with the same word", map1, map0);
    tb.check("[WIN] ...and that word is not the empty one", map0 != 0);
}

//! One EDIT beat on STREAM_PORT_OUTPUT 0 (IEEE 1722.1-2021 7.4.45 and 7.4.46, descriptor type 0x000F):
//! the phase, the record {stream_index, stream_channel, cluster_offset, cluster_channel 0}, GO, and
//! the verdict's bit 0. A beat that closes TIMEOUT, or DONE under another tag, fails its own check.
struct EditTxn {
    bool remove;
    unsigned count;
};
std::uint32_t edit_beat(Tb& tb, const EditTxn& t, unsigned phase, unsigned rec, unsigned si, unsigned sc,
                        unsigned co) {
    static const Win edit{"EDIT", MBX_FACE_REG_EDIT_REQ, MBX_FACE_REG_EDIT_CMD, MBX_FACE_REG_EDIT_STATUS,
                          MBX_FACE_REG_EDIT_DATA_LO, MBX_FACE_REG_EDIT_DATA_HI, MBX_EDIT_STATUS_DONE_LSB,
                          MBX_EDIT_STATUS_TIMEOUT_LSB, MBX_EDIT_STATUS_TAG_LSB, MBX_WIN_EDIT_WAIT_CYCLES};
    static unsigned tag = 0;
    tb.wr(face(MBX_FACE_REG_EDIT_REQ), (0x000Fu << MBX_EDIT_REQ_TYPE_LSB) | (0u << MBX_EDIT_REQ_INDEX_LSB));
    tb.wr(face(MBX_FACE_REG_EDIT_BEAT), (phase << MBX_EDIT_BEAT_PHASE_LSB) |
                                            ((t.remove ? 1u : 0u) << MBX_EDIT_BEAT_REMOVE_LSB) |
                                            (rec << MBX_EDIT_BEAT_REC_LSB) | (t.count << MBX_EDIT_BEAT_COUNT_LSB));
    tb.wr(face(MBX_FACE_REG_EDIT_RECORD_LO), (co << 16) | 0u);
    tb.wr(face(MBX_FACE_REG_EDIT_RECORD_HI), (si << 16) | sc);
    tb.wr(face(MBX_FACE_REG_EDIT_VALUE_LO), 0u);
    tb.wr(face(MBX_FACE_REG_EDIT_VALUE_HI), 0u);
    std::uint64_t data = 0;
    std::uint64_t took = 0;
    const std::uint32_t s = run_window(tb, edit, &data, &took);
    tag = (tag + 1u) & 0xFu;
    tb.check("[EDIT] each beat closes DONE under its own tag, not TIMEOUT",
             ((s >> edit.done_lsb) & 1u) && !((s >> edit.timeout_lsb) & 1u) && ((s >> edit.tag_lsb) & 0xFu) == tag);
    return static_cast<std::uint32_t>(data & 1u);
}

//! One whole transaction of one record through the phases a command takes: 0 opens it, 4 checks
//! and claims the record, 1 checks the commit, 5 applies the record, 2 ends it. Each verdict must
//! be 1, and the end must report the change.
void edit_one(Tb& tb, const char* what, bool remove, unsigned si, unsigned sc, unsigned co) {
    const EditTxn t{remove, 1};
    const std::string p = std::string("[EDIT] ") + what;
    tb.check_eq((p + ": phase 0 opens it on the dynamic port").c_str(), edit_beat(tb, t, 0, 0, si, sc, co), 1);
    tb.check_eq((p + ": phase 4 accepts the record").c_str(), edit_beat(tb, t, 4, 0, si, sc, co), 1);
    tb.check_eq((p + ": phase 1 can commit").c_str(), edit_beat(tb, t, 1, 0, si, sc, co), 1);
    tb.check_eq((p + ": phase 5 applies it").c_str(), edit_beat(tb, t, 5, 0, si, sc, co), 1);
    tb.check_eq((p + ": phase 2 ends it and reports the change").c_str(), edit_beat(tb, t, 2, 0, si, sc, co), 1);
}

void check_edit(Tb& tb) {
    auto* d = tb.dut();
    const unsigned pcls = d->p_opcls0;
    // the face commit's format gives STREAM_OUTPUT 0 two channels, and the boot clip leaves the
    // power-on image's mappings 0 -> 0 and 1 -> 1 (#658); no talker streams, so the port can be edited
    tb.check_eq("[EDIT] no talker streams, so STREAM_PORT_OUTPUT 0 can be edited", d->p_streaming, 0);
    tb.check_eq("[EDIT] the live map holds channel 0 at cluster 0's word", d->p_omap_word0, d->p_ocsrc0);
    tb.check_eq("[EDIT] ...and channel 1 at cluster 1's", d->p_omap_word1, d->p_ocsrc1);
    // Phase 4 beat after beat, each record's cluster offset alternating between one past the port's
    // clusters (no capture-source word: refused) and one the live map already holds (its own word:
    // accepted, since an ADD of a held mapping is idempotent). A verdict taken from an earlier
    // beat's record reads the opposite answer. Phase 3 then ends the transaction with nothing applied.
    const EditTxn probe{false, 4};
    tb.check_eq("[EDIT] phase 0 opens an ADD on STREAM_PORT_OUTPUT 0", edit_beat(tb, probe, 0, 0, 0, 0, 0), 1);
    tb.check_eq("[EDIT] phase 4: a cluster offset past the port's clusters is refused",
                edit_beat(tb, probe, 4, 0, 0, 0, pcls), 0);
    tb.check_eq("[EDIT] phase 4: the next beat's held mapping 0 -> 0 is accepted",
                edit_beat(tb, probe, 4, 1, 0, 0, 0), 1);
    tb.check_eq("[EDIT] phase 4: the next beat's offset past the clusters is refused again",
                edit_beat(tb, probe, 4, 2, 0, 0, pcls + 1u), 0);
    tb.check_eq("[EDIT] phase 4: the next beat's held mapping 1 -> 1 is accepted",
                edit_beat(tb, probe, 4, 3, 0, 1, 1), 1);
    tb.check_eq("[EDIT] phase 3 ends the transaction", edit_beat(tb, probe, 3, 0, 0, 0, 0), 1);
    tb.check_eq("[EDIT] ...and applies nothing", d->p_omap_word1, d->p_ocsrc1);
    // channel 1 moved from cluster 1 to cluster 2, then back: each commit writes the live map with
    // the word the record's cluster encodes
    edit_one(tb, "REMOVE 1 -> 1", true, 0, 1, 1);
    tb.check_eq("[EDIT] the REMOVE clears channel 1's live word", d->p_omap_word1, 0);
    edit_one(tb, "ADD 1 -> 2", false, 0, 1, 2);
    tb.check_eq("[EDIT] the ADD writes cluster 2's word into channel 1", d->p_omap_word1, d->p_ocsrc2);
    tb.check_eq("[EDIT] ...and records channel 1's cluster as 2", d->p_omap_cluster1, 2);
    tb.check_eq("[EDIT] ...and leaves channel 0 as it was", d->p_omap_word0, d->p_ocsrc0);
    edit_one(tb, "REMOVE 1 -> 2", true, 0, 1, 2);
    edit_one(tb, "ADD 1 -> 1", false, 0, 1, 1);
    tb.check_eq("[EDIT] the map is put back: channel 1 at cluster 1's word", d->p_omap_word1, d->p_ocsrc1);
}

void check_rx(Tb& tb) {
    auto* d = tb.dut();
    tb.wr(MBX_REG_OWN_EID_LO, static_cast<std::uint32_t>(kOwnEid));
    tb.wr(MBX_REG_OWN_EID_HI, static_cast<std::uint32_t>(kOwnEid >> 32));
    tb.wr(MBX_REG_FILTER_EN, 1u << MBX_CH_ADP);
    const std::uint32_t head0 = tb.rd(ch_reg(MBX_CH_ADP, MBX_CH_REG_RX_HEAD));
    const std::uint16_t frames0 = d->p_rx_frames;
    // an AAF frame (IEEE 1722-2016 subtype 0x02): the tap never hands it to the mailbox
    auto aaf = mbx_tb::adpdu(2, kOwnEid);
    aaf[14] = 0x02;
    tb.mac_rx(aaf);
    tb.sys(400);
    tb.check_eq("[RX] an AAF frame reaches no ring", tb.rd(ch_reg(MBX_CH_ADP, MBX_CH_REG_RX_HEAD)), head0);
    tb.check_eq("[RX] ...and the tap hands out no frame", d->p_rx_frames, frames0);
    // an ENTITY_DISCOVER for this entity (IEEE 1722.1-2021 6.2.1.5), but with a wrong FCS
    const auto f = mbx_tb::adpdu(2, kOwnEid);
    tb.mac_rx(f, true);
    tb.sys(600);
    tb.check_eq("[RX] an ADP ENTITY_DISCOVER with a wrong FCS reaches no ring",
                tb.rd(ch_reg(MBX_CH_ADP, MBX_CH_REG_RX_HEAD)), head0);
    tb.check_eq("[RX] ...and the tap hands out no frame for it", d->p_rx_frames, frames0);
    // the same frame, good: delivered whole
    tb.mac_rx(f);
    tb.sys(600);
    const std::uint32_t head1 = tb.rd(ch_reg(MBX_CH_ADP, MBX_CH_REG_RX_HEAD));
    tb.check("[RX] an ADP ENTITY_DISCOVER reaches the adp ring", head1 != head0);
    tb.check_eq("[RX] the tap hands out one frame", d->p_rx_frames, static_cast<std::uint16_t>(frames0 + 1));
    static const std::uint32_t base[MBX_N_CH] = MBX_CH_RX_BASE_TBL;
    const std::uint32_t w0 = tb.rd(base[MBX_CH_ADP] + 4u * head0);
    tb.check_eq("[RX] its record's length is the frame's", (w0 >> MBX_RXREC_W0_LEN_LSB) & 0xFFFFu, f.size());
    bool same = true;
    for (std::size_t k = 0; k < f.size(); k += 4) {
        const std::uint32_t w = tb.rd(base[MBX_CH_ADP] + 4u * (head0 + 2u + k / 4));
        for (std::size_t j = 0; j < 4 && k + j < f.size(); ++j) {
            same = same && (static_cast<std::uint8_t>(w >> (8u * j)) == f[k + j]);
        }
    }
    tb.check("[RX] ...and its bytes are the frame's", same);
}

void check_tx(Tb& tb) {
    auto* d = tb.dut();
    static const std::uint32_t base[MBX_N_CH] = MBX_CH_TX_BASE_TBL;
    static const std::uint32_t words[MBX_N_CH] = MBX_CH_TX_WORDS_TBL;
    const std::uint16_t frames0 = d->p_tx_frames;
    const auto f = mbx_tb::adpdu(0, kOwnEid);       // ENTITY_AVAILABLE
    std::uint32_t head = tb.rd(ch_reg(MBX_CH_ADP, MBX_CH_REG_TX_HEAD));
    auto put = [&](std::uint32_t i, std::uint32_t v) { tb.wr(base[MBX_CH_ADP] + 4u * ((head + i) & (words[MBX_CH_ADP] - 1u)), v); };
    put(0, (static_cast<std::uint32_t>(f.size()) << MBX_TXREC_W0_LEN_LSB) | (MBX_TX_KIND << MBX_TXREC_W0_KIND_LSB));
    put(1, 0u);
    for (std::size_t k = 0; k < f.size(); k += 4) {
        std::uint32_t w = 0;
        for (std::size_t j = 0; j < 4 && k + j < f.size(); ++j) w |= static_cast<std::uint32_t>(f[k + j]) << (8u * j);
        put(2u + static_cast<std::uint32_t>(k / 4), w);
    }
    head = (head + 2u + static_cast<std::uint32_t>((f.size() + 3u) / 4u)) & 0xFFFFu;
    tb.wr(ch_reg(MBX_CH_ADP, MBX_CH_REG_TX_HEAD), head);
    // #839: the transmit gate holds the control lane until both halves of the station MAC are written, so the
    // frame waits for the station MAC the platform writes; it is the frame's own source address (frames.hpp's
    // kSrcMac), in the CSR's LSB-first order ({MAC_ADDR_HI[15:0], MAC_ADDR_LO}, wire octet 6 + k in bits 8k),
    // so the stamp leaves the frame as it was committed
    std::uint64_t mac = 0;
    for (unsigned k = 0; k < 6; ++k) mac |= ((mbx_tb::kSrcMac >> (8u * (5u - k))) & 0xFFu) << (8u * k);
    const auto mac_lo = static_cast<std::uint32_t>(mac);
    const auto mac_hi = static_cast<std::uint32_t>(mac >> 32);
    (void)wait_for(tb, [&] { return !tb.tx_frames.empty(); }, 4000);
    tb.check("[TX] the gate holds the committed frame before the station MAC is written (#839)", tb.tx_frames.empty());
    tb.csr_wr(0x108, mac_lo);
    (void)wait_for(tb, [&] { return !tb.tx_frames.empty(); }, 4000);
    tb.check("[TX] ...and with its low half alone", tb.tx_frames.empty());
    tb.csr_wr(0x10C, mac_hi);
    const std::uint64_t took = wait_for(tb, [&] { return !tb.tx_frames.empty(); }, 4000);
    tb.check("[TX] the committed frame leaves the MAC", !tb.tx_frames.empty());
    if (tb.tx_frames.empty()) {
        std::printf("[TX] TX_HEAD 0x%x TX_TAIL 0x%x TX_ERR 0x%x\n", tb.rd(ch_reg(MBX_CH_ADP, MBX_CH_REG_TX_HEAD)),
                    tb.rd(ch_reg(MBX_CH_ADP, MBX_CH_REG_TX_TAIL)), tb.rd(ch_reg(MBX_CH_ADP, MBX_CH_REG_TX_ERR)));
    }
    if (!tb.tx_frames.empty()) {
        tb.check("[TX] ...byte for byte", tb.tx_frames.front() == f);
        // #1115: the packer fills a beat in nine clocks; the control lane's frame FIFO stores the frame whole, so
        // the MAC, always ready here, takes its beats one a clock
        tb.check("[TX] ...its beats on consecutive cycles, stored whole ahead of the trunk (#1115)",
                 !tb.tx_spaced.front());
        std::printf("[TX] commit to the MAC's last byte: %llu mailbox cycles, %zu bytes\n",
                    static_cast<unsigned long long>(took), tb.tx_frames.front().size());
    }
    tb.check_eq("[TX] the packer counts one frame", d->p_tx_frames, static_cast<std::uint16_t>(frames0 + 1));
}

//! Commit frame f to channel ch's mailbox transmit ring, as the firmware does: its record at TX_HEAD, then TX_HEAD past it.
void commit(Tb& tb, unsigned ch, const std::vector<std::uint8_t>& f) {
    static const std::uint32_t base[MBX_N_CH] = MBX_CH_TX_BASE_TBL;
    static const std::uint32_t words[MBX_N_CH] = MBX_CH_TX_WORDS_TBL;
    std::uint32_t head = tb.rd(ch_reg(ch, MBX_CH_REG_TX_HEAD));
    auto put = [&](std::uint32_t i, std::uint32_t v) { tb.wr(base[ch] + 4u * ((head + i) & (words[ch] - 1u)), v); };
    put(0, (static_cast<std::uint32_t>(f.size()) << MBX_TXREC_W0_LEN_LSB) | (MBX_TX_KIND << MBX_TXREC_W0_KIND_LSB));
    put(1, 0u);
    for (std::size_t k = 0; k < f.size(); k += 4) {
        std::uint32_t w = 0;
        for (std::size_t j = 0; j < 4 && k + j < f.size(); ++j) w |= static_cast<std::uint32_t>(f[k + j]) << (8u * j);
        put(2u + static_cast<std::uint32_t>(k / 4), w);
    }
    head = (head + 2u + static_cast<std::uint32_t>((f.size() + 3u) / 4u)) & 0xFFFFu;
    tb.wr(ch_reg(ch, MBX_CH_REG_TX_HEAD), head);
}

//! A maximum control frame (MBX_FRAME_BYTES_MAX octets): an ENTITY_AVAILABLE's addresses, its source the station
//! MAC check_tx writes, EtherType 0x22F0 with AECP's subtype, then a pattern marked by tag at octet 15
std::vector<std::uint8_t> max_control(std::uint8_t tag) {
    std::vector<std::uint8_t> f(MBX_FRAME_BYTES_MAX);
    const auto adp = mbx_tb::adpdu(0, kOwnEid);
    std::copy(adp.begin(), adp.begin() + 12, f.begin());
    f[12] = 0x22;
    f[13] = 0xF0;
    f[14] = 0xFB;
    f[15] = tag;
    for (std::size_t k = 16; k < f.size(); ++k) f[k] = static_cast<std::uint8_t>(k * 7u + tag);
    return f;
}

//! A class A frame: an IEEE 1722-2016 AAF (subtype 0x02) or CRF (0x04) PDU, VLAN tagged or not
bool class_a(const std::vector<std::uint8_t>& f) {
    const std::size_t at = f.size() > 17 && f[12] == 0x81 && f[13] == 0x00 ? 16 : 12;
    return f.size() > at + 2 && f[at] == 0x22 && f[at + 1] == 0xF0 && (f[at + 2] == 0x02 || f[at + 2] == 0x04);
}

//! [CLA]'s start: the MAC at its speed and line rate, the link up, the AAF talker sending through AAF_CTRL's
//! enable and diagnostic bypass, and a class A frame just sent; AAF_CTRL's word before, to set back after.
std::uint32_t start_class_a(Tb& tb, unsigned speed, unsigned rate, const std::string& at) {
    tb.dut()->mac_speed = speed;
    tb.line(rate);
    (void)wait_for(tb, [&] { return (tb.rd(MBX_REG_LINK) >> MBX_LINK_UP_LSB) & 1u; }, 3000000);
    const std::uint32_t aaf0 = tb.csr_rd(0x654);
    tb.csr_wr(0x654, aaf0 | 3u);   // AAF_ENABLE and AAF_BYPASS
    const std::size_t n0 = tb.tx_frames.size();
    auto sent_a = [&](std::size_t k) {
        std::size_t n = 0;
        for (; k < tb.tx_frames.size(); ++k) n += class_a(tb.tx_frames[k]);
        return n;
    };
    (void)wait_for(tb, [&] { return sent_a(n0) >= 2; }, 2000000);
    tb.check((at + "the shape's AAF talker sends class A frames at the MAC").c_str(), sent_a(n0) >= 2);
    const std::size_t n1 = tb.tx_frames.size();
    (void)wait_for(tb, [&] { return tb.tx_frames.size() > n1 && class_a(tb.tx_frames.back()); }, 2000000);
    return aaf0;
}

//! [CLA] (#1115) class A behind a maximum control grant, on the shipping AX7101 shape's datapath with its MAC at
//! one line rate. The shape's AAF talker sends (AAF_CTRL's diagnostic bypass, so no reservation is needed). After
//! a class A frame leaves, two maximum control frames are committed; once the MAC has taken the first one's first
//! beats it refuses, so that frame holds adp_tx_mux and the second fills the control lane's frame FIFO, which
//! refuses its input. A class A frame arrives during that refusal; the MAC then takes beats at the line rate.
//! Class A must take the boundary after the control frame in flight, ahead of the one the FIFO holds, its first
//! beat within two of the MAC's ready clocks after that frame's last (the hand-over), and its wait from arrival
//! within the refusal left plus one maximum control frame's line time. The gasket's gap keeps the second control
//! frame from that boundary, so the MAC then refuses from the end of that class A frame, while it still owes the
//! frame's framing, until the second control frame is offered at adp_tx_mux and another class A frame arrives:
//! class A must take that contested boundary. The control frames' valid holds from the first beat to the last, a
//! refused beat unchanged, and no TX-trunk watchdog reports a stall or closes a frame.
void check_class_a(Tb& tb, unsigned speed, unsigned rate, const char* name) {
    auto* d = tb.dut();
    const std::string at = std::string("[CLA] ") + name + ": ";
    auto check = [&](const char* what, bool ok) { tb.check((at + what).c_str(), ok); };
    const std::uint32_t aaf0 = start_class_a(tb, speed, rate, at);
    const std::size_t from = tb.tx_frames.size();
    const auto f1 = max_control(0xA1);
    const auto f2 = max_control(0xA2);
    commit(tb, MBX_CH_AECP, f1);
    commit(tb, MBX_CH_SRP, f2);
    (void)wait_for(tb, [&] {
        const auto& o = tb.tx_open();
        return o.size() >= 16 && o[14] == 0xFB && o[15] == 0xA1;
    }, 400000);
    tb.mac_hold(true);
    const std::size_t a0 = tb.arrivals.size();
    auto refused_arrival = [&]() -> const Tb::Arrival* {
        for (std::size_t k = a0; k < tb.arrivals.size(); ++k) {
            if (tb.arrivals[k].refused) return &tb.arrivals[k];
        }
        return nullptr;
    };
    (void)wait_for(tb, [&] { return refused_arrival() != nullptr; }, 400000);
    check("a class A frame arrives while the control FIFO refuses its input", refused_arrival() != nullptr);
    tb.sys(1000);   // the refusal outlasts the arrival
    check("...and the FIFO still refuses when the MAC resumes", tb.ctlf_refused());
    const std::uint64_t release = tb.dp_cycles();
    tb.mac_hold(false);
    // the contested boundary: refused from the end of the class A frame after the control frame in flight, while
    // the MAC still owes that frame's framing
    (void)wait_for(tb, [&] {
        const std::size_t n = tb.tx_frames.size();
        return n >= 2 && class_a(tb.tx_frames[n - 1]) && tb.tx_frames[n - 2] == f1;
    }, 2000000);
    tb.mac_hold(true);
    const std::size_t a1 = tb.arrivals.size();
    const std::uint64_t contest = wait_for(tb, [&] { return d->p_ctl_valid && tb.arrivals.size() > a1; }, 400000);
    check("the second control frame and a class A frame are both offered at adp_tx_mux while the MAC refuses",
          contest <= 400000);
    std::printf("%sthe contested boundary formed %llu mailbox cycles into the refusal\n", at.c_str(),
                static_cast<unsigned long long>(contest));
    tb.sys(200);
    tb.mac_hold(false);
    auto index = [&](const std::vector<std::uint8_t>& f) {
        for (std::size_t k = from; k < tb.tx_frames.size(); ++k) {
            if (tb.tx_frames[k] == f) return k;
        }
        return tb.tx_frames.size();
    };
    (void)wait_for(tb, [&] { return index(f1) < tb.tx_frames.size() && index(f2) < tb.tx_frames.size(); }, 2000000);
    const std::size_t i1 = index(f1);
    const std::size_t i2 = index(f2);
    const bool both = i1 < tb.tx_frames.size() && i2 < tb.tx_frames.size();
    check("both control frames leave the MAC byte for byte", both);
    const Tb::Arrival* arr = refused_arrival();
    if (!both || arr == nullptr || i1 + 1 >= tb.tx_frames.size()) {
        tb.csr_wr(0x654, aaf0);
        tb.line(0);
        return;
    }
    check("class A takes the boundary after the control frame in flight, ahead of the one the FIFO holds",
          class_a(tb.tx_frames[i1 + 1]) && i1 + 1 < i2);
    check("class A takes the contested boundary, ahead of the control frame the FIFO held",
          i1 + 2 < i2 && class_a(tb.tx_frames[i1 + 2]));
    const Tb::Sent& c = tb.sent[i1];
    const Tb::Sent& a = tb.sent[i1 + 1];
    const std::uint64_t handover = a.ready_first - c.ready_last;
    check("the hand-over: class A's first beat within two of the MAC's ready clocks after the control frame's last",
          handover <= 2);
    // one maximum control frame's line time, its octets and framing, in datapath clocks at this rate
    const std::uint64_t frame_cyc = ((MBX_FRAME_BYTES_MAX + 24u) * 16u + rate - 1u) / rate;
    const std::uint64_t waited = arr->taken - arr->at;
    const std::uint64_t bound = (release - arr->at) + frame_cyc + 4u;
    check("class A's wait is the refusal left and one maximum control frame's line time at most",
          arr->taken > arr->at && waited <= bound);
    check("the control frame's valid holds from its first beat to its last, and its refused beat is unchanged",
          !c.bubble && !c.unstable);
    check("...and the one the FIFO held", !tb.sent[i2].bubble && !tb.sent[i2].unstable);
    check("no TX-trunk watchdog reports a stall or closes a frame (A_TXARB_DIAG)", ((d->p_txarb_diag >> 8) & 0xFFFFu) == 0u);
    std::printf("%sclass A waited %llu clocks (bound %llu: %llu refused, %llu a maximum control frame), hand-over %llu "
                "ready clocks\n", at.c_str(), static_cast<unsigned long long>(waited),
                static_cast<unsigned long long>(bound), static_cast<unsigned long long>(release - arr->at),
                static_cast<unsigned long long>(frame_cyc), static_cast<unsigned long long>(handover));
    tb.csr_wr(0x654, aaf0);
    tb.sys(40000);
    tb.line(0);
    d->mac_speed = 2;
}

void check_link(Tb& tb) {
    auto* d = tb.dut();
    // the link guard qualifies the PHY's level over SETTLE_CYC_C datapath cycles (KL_link_guard)
    const std::uint64_t up = wait_for(tb, [&] { return (tb.rd(MBX_REG_LINK) >> MBX_LINK_UP_LSB) & 1u; }, 3000000);
    tb.check("[LINK] the datapath's effective link reaches LINK.UP", up <= 3000000);
    d->link_up = 0;
    const std::uint64_t down = wait_for(tb, [&] { return !((tb.rd(MBX_REG_LINK) >> MBX_LINK_UP_LSB) & 1u); }, 200000);
    tb.check("[LINK] ...and its loss clears it", down <= 200000);
    d->link_up = 1;
    const std::uint64_t again = wait_for(tb, [&] { return (tb.rd(MBX_REG_LINK) >> MBX_LINK_UP_LSB) & 1u; }, 3000000);
    tb.check("[LINK] ...and its return sets it again", again <= 3000000);
    std::printf("[LINK] up after %llu polls, down after %llu, up again after %llu\n",
                static_cast<unsigned long long>(up), static_cast<unsigned long long>(down),
                static_cast<unsigned long long>(again));
}

//! What the reboot path's two pins did over a run of datapath clocks. Clocks count from 1; 0 means never.
struct RebootPins {
    std::uint64_t hold_rose = 0;   //!< the first clock with the PHY held
    std::uint64_t hold_lost = 0;   //!< the clocks after that one with the PHY not held
    std::uint64_t csib_fell = 0;   //!< the first clock with ICAPE2's CSIB low
    std::uint64_t csib_last = 0;   //!< the last one
    std::uint64_t csib_low = 0;    //!< how many there were
    bool idle() const { return hold_rose == 0 && csib_fell == 0; }
};

//! Run n datapath clocks, looking at both pins after every one.
RebootPins watch_reboot(Tb& tb, std::uint64_t n) {
    RebootPins p;
    for (std::uint64_t k = 1; k <= n; ++k) {
        tb.dp_clock();
        if (tb.dut()->phy_hold) {
            if (p.hold_rose == 0) p.hold_rose = k;
        } else if (p.hold_rose != 0) {
            ++p.hold_lost;
        }
        if (!tb.dut()->icap_csib) {
            if (p.csib_fell == 0) p.csib_fell = k;
            p.csib_last = k;
            ++p.csib_low;
        }
    }
    return p;
}

//! The clocks from a request made now to the PHY hold. The hold rises on the second tick the controller can count,
//! a whole quiet millisecond after the first. A tick is registered, so it is read one clock after its millisecond;
//! the request takes two clocks to pass the drain, so a tick read on either of those is not counted.
std::uint64_t clocks_to_hold(const Tb& tb) {
    const std::uint64_t now = tb.dp_since_reset();
    return ((now + 1) / kDpCyclesPerMs + 2) * kDpCyclesPerMs + 1 - now;
}

//! Ten clocks of the datapath's reset, the request released with it: true if both pins are idle on every one.
bool reset_ends_reboot(Tb& tb) {
    tb.dut()->reboot_req = 0;
    tb.dut()->dp_rst_n = 0;
    const bool idle = watch_reboot(tb, 10).idle();
    tb.release_dp();
    return idle;
}

//! A reboot run to its reload: the hold on its tick, then CSIB low for the eight words' clocks, the PHY held all along.
void check_reload(Tb& tb) {
    const std::uint64_t to_hold = clocks_to_hold(tb);
    // the hold's count starts on that tick, and the tick after its last millisecond ends it
    const std::uint64_t to_csib = to_hold + (kRebootHoldMs + 1) * kDpCyclesPerMs;
    tb.dut()->reboot_req = 1;
    const RebootPins p = watch_reboot(tb, to_csib + kDpCyclesPerMs / 4);
    tb.check_eq("[RBT] after a reset, the hold rises on the second tick of the restarted millisecond", p.hold_rose, to_hold);
    if (p.hold_rose == 0) return;  // nothing below has a start to be timed from
    tb.check("[RBT] ...and the PHY stays held from there on, through the reload", p.hold_lost == 0);
    tb.check_eq("[RBT] CSIB falls once the hold's milliseconds are over, to the clock", p.csib_fell, to_csib);
    if (p.csib_fell == 0) return;
    tb.check("[RBT] ...and is low for eight clocks in a row, once",
             p.csib_low == 8 && p.csib_last - p.csib_fell == 7);
    if (p.csib_fell < p.hold_rose) return;  // no interval to report: the check above has named the early fall
    std::printf("[RBT] held %llu datapath clocks after the request, CSIB low %llu later for %llu\n",
                static_cast<unsigned long long>(p.hold_rose),
                static_cast<unsigned long long>(p.csib_fell - p.hold_rose),
                static_cast<unsigned long long>(p.csib_low));
}

//! F_NVM as the firmware writes it, committed across the crossing: true once the commit is acknowledged.
bool commit_nvm(Tb& tb, std::uint32_t word) {
    tb.wr(face(MBX_FACE_REG_F_NVM), word);
    tb.wr(face(MBX_FACE_REG_F_COMMIT), 1u << MBX_F_COMMIT_GO_LSB);
    return wait_for(tb, [&] {
        return !(tb.rd(face(MBX_FACE_REG_F_STATUS)) & (1u << MBX_F_STATUS_BUSY_LSB));
    }, MBX_FACE_ACK_CYCLES) <= MBX_FACE_ACK_CYCLES;
}

//! A reboot whose writer still needs the flash: F_NVM.OWED keeps the reload back past the hold's own milliseconds,
//! and the first tick after it falls lets it go.
void check_owed(Tb& tb) {
    tb.check("[RBT] F_NVM.OWED is committed", commit_nvm(tb, 1u << MBX_F_NVM_OWED_LSB));
    const std::uint64_t to_csib = clocks_to_hold(tb) + (kRebootHoldMs + 1) * kDpCyclesPerMs;
    tb.dut()->reboot_req = 1;
    const RebootPins held = watch_reboot(tb, to_csib + 2 * kDpCyclesPerMs + kDpCyclesPerMs / 4);
    tb.check("[RBT] F_NVM.OWED holds the reload back: two ticks past the hold's milliseconds CSIB is high",
             held.csib_fell == 0);
    tb.check("[RBT] ...and the PHY stays held", held.hold_rose != 0 && held.hold_lost == 0);
    tb.check("[RBT] ...and its fall is committed", commit_nvm(tb, 0));
    const RebootPins freed = watch_reboot(tb, kDpCyclesPerMs);
    tb.check("[RBT] F_NVM.OWED low: CSIB falls on the next tick", freed.csib_fell != 0);
}

//! A reboot whose writer never lets the flash go: the reload comes at the hold's limit, F_NVM.OWED still high.
void check_limit(Tb& tb) {
    tb.check("[RBT] F_NVM.OWED is committed for good", commit_nvm(tb, 1u << MBX_F_NVM_OWED_LSB));
    const std::uint64_t to_hold = clocks_to_hold(tb);
    const std::uint64_t to_csib = to_hold + (kRebootHoldMaxMs + 1) * kDpCyclesPerMs;
    tb.dut()->reboot_req = 1;
    const RebootPins p = watch_reboot(tb, to_csib + kDpCyclesPerMs / 4);
    tb.check_eq("[RBT] F_NVM.OWED high throughout: CSIB falls once the hold's limit is over, to the clock", p.csib_fell,
                to_csib);
    tb.check("[RBT] ...and the PHY is held on its tick and up to there", p.hold_rose == to_hold && p.hold_lost == 0);
    if (p.csib_fell == 0) return;
    tb.check("[RBT] ...and CSIB is low for eight clocks in a row, once, at the limit too",
             p.csib_low == 8 && p.csib_last - p.csib_fell == 7);
}

//! The platform's reboot request, last of all. No writer backs the saved state here, so the drain ends at once, and
//! what is timed is the datapath's millisecond, which only KL_reboot_ctrl counts in the split. The first reboot is
//! cut short by a reset in its hold, off a tick; the second runs to its reload.
void check_reboot(Tb& tb) {
    // both requests come a quarter of a millisecond after a tick, wherever the checks before this one have ended
    constexpr std::uint64_t kPhase = kDpCyclesPerMs / 4;
    constexpr std::uint64_t kTwoTicks = 2 * kDpCyclesPerMs + kPhase;
    const std::uint64_t to_phase = (kDpCyclesPerMs + kPhase - tb.dp_since_reset() % kDpCyclesPerMs) % kDpCyclesPerMs;
    tb.check("[RBT] no request: over two ticks the PHY is not held and CSIB stays high",
             watch_reboot(tb, 2 * kDpCyclesPerMs + to_phase).idle());

    const std::uint64_t to_hold = clocks_to_hold(tb);
    tb.dut()->reboot_req = 1;
    const RebootPins cut = watch_reboot(tb, to_hold + kDpCyclesPerMs / 8);
    tb.check_eq("[RBT] a request holds the PHY on the second tick it can count, to the clock", cut.hold_rose, to_hold);
    tb.check("[RBT] ...and it stays held until the reset", cut.hold_lost == 0);
    tb.check("[RBT] ...and CSIB stays high up to there and into the hold", cut.csib_fell == 0);

    tb.check("[RBT] a reset in the hold ends it, and both pins are idle from the reset's first clock to its last",
             reset_ends_reboot(tb));
    tb.check("[RBT] ...and leaves nothing behind: over two ticks both pins stay idle",
             watch_reboot(tb, kTwoTicks).idle());

    check_reload(tb);
    tb.check("[RBT] a reset after the reload releases the PHY", reset_ends_reboot(tb));
    check_owed(tb);
    tb.check("[RBT] ...and a reset ends that reboot too", reset_ends_reboot(tb));
    check_limit(tb);
    tb.check("[RBT] ...and a reset ends the one at the limit", reset_ends_reboot(tb));
}

//! One record of the event ring, without its sequence number.
struct Event {
    std::uint32_t type = 0;
    std::uint32_t iface = 0;
    std::uint32_t w1 = 0;
    std::uint32_t w2 = 0;
    std::uint32_t w3 = 0;   //!< what happened, in a GM record; in every other one the time, which is left out
    bool operator==(const Event& other) const {
        return type == other.type && iface == other.iface && w1 == other.w1 && w2 == other.w2 && w3 == other.w3;
    }
};

//! Every record in the event ring, oldest first, until the ring stays empty for longer than a
//! transfer across the crossing takes. Reading a record gives its room back.
std::vector<Event> take_events(Tb& tb) {
    std::vector<Event> events;
    std::uint32_t tail = tb.rd(MBX_REG_EVT_TAIL) & 0xFFFFu;
    for (int quiet = 0; quiet < 4; ++quiet) {
        while ((tb.rd(MBX_REG_EVT_HEAD) & 0xFFFFu) != tail) {
            const auto word = [&](std::uint32_t n) { return tb.rd(MBX_EVT_BASE + 4u * ((tail + n) % MBX_EVT_WORDS)); };
            const std::uint32_t head = word(0);
            const std::uint32_t type = (head >> MBX_EVREC_W0_TYPE_LSB) & 0xFFu;
            events.push_back({type, (head >> MBX_EVREC_W0_IF_LSB) & 0xFu, word(1), word(2),
                              type == MBX_EV_TYPE_GM ? word(3) : 0});
            tail = (tail + MBX_EV_WORDS) & 0xFFFFu;
            tb.wr(MBX_REG_EVT_TAIL, tail);
            quiet = 0;
        }
        tb.sys(50);
    }
    return events;
}

//! The record of a descriptor's counter change on interface 0; not the one that stands for all descriptors.
Event counters(std::uint32_t type, std::uint32_t index) {
    return {MBX_EV_TYPE_COUNTERS_CHANGED, 0, type | (index << MBX_EV_COUNTERS_CHANGED_W1_INDEX_LSB), 0, 0};
}

//! What was done posts exactly these records, in any order: a lost, a second, a strange or a wrong one fails.
void expect_events(Tb& tb, const std::string& what, const std::vector<Event>& want) {
    const std::vector<Event> got = take_events(tb);
    const bool held = std::is_permutation(got.begin(), got.end(), want.begin(), want.end());
    tb.check(("[EVT] " + what).c_str(), held);
    if (held) return;
    for (const Event& e : got) {
        std::printf("     got type %u, interface %u: %08x %08x %08x\n", e.type, e.iface, e.w1, e.w2, e.w3);
    }
}

//! A descriptor's counters post once in each holdoff: one holdoff later. Only here does the bench's millisecond pass.
void pass_holdoff(Tb& tb) {
    for (unsigned ms = 0; ms < MBX_CTRCHG_HOLDOFF_MS; ++ms) {
        tb.dut()->ms_tick_p_i = 1;
        tb.sys(2);
    }
}

void check_link_events(Tb& tb) {
    tb.dut()->link_up = 0;
    (void)wait_for(tb, [&] { return !((tb.rd(MBX_REG_LINK) >> MBX_LINK_UP_LSB) & 1u); }, 200000);
    expect_events(tb, "the link's loss posts LINK down and the interface's counters",
                  {{MBX_EV_TYPE_LINK, 0, 0, 0, 0}, counters(MBX_CTRCHG_AVB_INTERFACE_TYPE, 0)});
}

//! The descriptor of a counter change, at the datapath's own nets: this build has one stream each way, and the
//! crossing carries the contract's sixteen.
void check_stream_events(Tb& tb) {
    struct Source {
        const char* what;
        std::uint32_t type;
        std::uint32_t index;
    };
    static constexpr Source kSources[] = {
        {"a counter of STREAM_INPUT 7 posts that descriptor", MBX_CTRCHG_STREAM_INPUT_TYPE, 7},
        {"a counter of STREAM_OUTPUT 2 posts that descriptor", MBX_CTRCHG_STREAM_OUTPUT_TYPE, 2},
        {"a counter of STREAM_OUTPUT 15 posts that descriptor", MBX_CTRCHG_STREAM_OUTPUT_TYPE, 15},
    };
    auto* d = tb.dut();
    for (const Source& s : kSources) {
        d->ctr_evt_type_i = s.type;
        d->ctr_evt_index_i = s.index;
        d->ctr_evt_i = 1;
        tb.sys(2);   // one datapath clock: a longer change would be a second one
        d->ctr_evt_i = 0;
        expect_events(tb, s.what, {counters(s.type, s.index)});
    }
    // a second record of one descriptor would wait in the mailbox for its holdoff, unseen by the steps above
    pass_holdoff(tb);
    expect_events(tb, "...and the interface and the three streams post nothing more after a holdoff", {});
}

void check_gptp_events(Tb& tb) {
    constexpr std::uint64_t kFirst = 0xA1A2A3A4A5A6A7A8ull;
    constexpr std::uint64_t kSecond = 0xB1B2B3B4B5B6B7B8ull;
    auto* d = tb.dut();
    // the first grandmaster after none is news for GET_AVB_INFO, but no change for ADP
    d->gm_id_i = kFirst;
    expect_events(tb, "a first grandmaster posts AVB_INFO_CHANGED with one change",
                  {{MBX_EV_TYPE_AVB_INFO_CHANGED, 0, 1, 0, 0}});
    d->as_path_head_i = kFirst;
    expect_events(tb, "a new path posts AS_PATH_CHANGED with one change", {{MBX_EV_TYPE_AS_PATH_CHANGED, 0, 1, 0, 0}});
    d->gm_id_i = kSecond;
    d->gptp_domain_i = 0x5Au;
    expect_events(tb, "a new grandmaster in a new domain posts GM, AVB_INFO_CHANGED and the interface's counters",
                  {{MBX_EV_TYPE_GM, 0, static_cast<std::uint32_t>(kSecond), static_cast<std::uint32_t>(kSecond >> 32),
                    0x5Au},
                   {MBX_EV_TYPE_AVB_INFO_CHANGED, 0, 1, 0, 0},
                   counters(MBX_CTRCHG_AVB_INTERFACE_TYPE, 0)});
    d->gm_id_i = 0;
    d->gptp_domain_i = 0;
    d->as_path_head_i = 0;
}

void check_events(Tb& tb) {
    // the counts that the checks before this one left waiting post in the first, and their descriptors may post
    // again after the second
    for (int i = 0; i < 2; ++i) {
        pass_holdoff(tb);
        (void)take_events(tb);
    }
    check_link_events(tb);
    check_stream_events(tb);
    edit_one(tb, "REMOVE 1 -> 1, for its event", true, 0, 1, 1);
    expect_events(tb, "a live write of the map posts AMAP_LIVE_WRITE with one write",
                  {{MBX_EV_TYPE_AMAP_LIVE_WRITE, 0, 1, 0, 0}});
    edit_one(tb, "ADD 1 -> 1, to put the map back", false, 0, 1, 1);
    (void)take_events(tb);
    check_gptp_events(tb);
}

//! A frame of n bytes for u_tap: destination, a source, the EtherType, the subtype byte, then a pattern.
std::vector<std::uint8_t> tap_frame(std::uint64_t da, std::uint16_t etype, std::uint8_t subtype, unsigned tag,
                                    std::size_t n = 64) {
    std::vector<std::uint8_t> f(n);
    for (std::size_t i = 0; i < n; ++i) f[i] = static_cast<std::uint8_t>(tag + i);
    for (unsigned i = 0; i < 6; ++i) f[i] = static_cast<std::uint8_t>(da >> (8u * (5u - i)));
    for (unsigned i = 6; i < 12; ++i) f[i] = static_cast<std::uint8_t>(0x20u + i);
    f[12] = static_cast<std::uint8_t>(etype >> 8);
    f[13] = static_cast<std::uint8_t>(etype);
    f[14] = subtype;
    return f;
}

constexpr std::uint64_t kDaAdp = 0x91E0F0010000ull;    // the ADP and ACMP multicast address (IEEE 1722.1-2021)
constexpr std::uint64_t kDaMaap = 0x91E0F000FF00ull;   // the MAAP multicast address (IEEE 1722-2016 Annex B)
constexpr std::uint64_t kDaMsrp = 0x0180C200000Eull;   // MSRP's group address (IEEE 802.1Q)
constexpr std::uint64_t kDaMvrp = 0x0180C2000021ull;   // MVRP's group address (IEEE 802.1Q)
constexpr std::uint64_t kDaUnicast = 0x001122334455ull;

void check_tap(Tb& tb) {
    auto* d = tb.dut();
    struct Tuple {
        const char* what;
        std::uint64_t da;
        std::uint16_t etype;
        std::uint8_t subtype;
        bool kept;
    };
    // the subtypes of IEEE 1722.1-2021 (ADP, AECP, ACMP) and IEEE 1722-2016 Annex B (MAAP) on
    // EtherType 0x22F0; MSRP (0x22EA) and MVRP (0x88F5) only at their own group address
    static const Tuple kTuples[] = {
        {"ADP (0x22F0, subtype 0xFA)", kDaAdp, 0x22F0, 0xFA, true},
        {"AECP (0x22F0, subtype 0xFB)", kDaUnicast, 0x22F0, 0xFB, true},
        {"ACMP (0x22F0, subtype 0xFC)", kDaAdp, 0x22F0, 0xFC, true},
        {"MAAP (0x22F0, subtype 0xFE)", kDaMaap, 0x22F0, 0xFE, true},
        {"MSRP at 01-80-C2-00-00-0E", kDaMsrp, 0x22EA, 0x00, true},
        {"MVRP at 01-80-C2-00-00-21", kDaMvrp, 0x88F5, 0x00, true},
        {"MSRP's EtherType at MVRP's group address", kDaMvrp, 0x22EA, 0x00, false},
        {"MVRP's EtherType at MSRP's group address", kDaMsrp, 0x88F5, 0x00, false},
        {"MSRP's EtherType at a unicast address", kDaUnicast, 0x22EA, 0x00, false},
        {"AAF (0x22F0, subtype 0x02)", kDaAdp, 0x22F0, 0x02, false},
        {"a 0x22F0 subtype with no control channel (0xFD)", kDaAdp, 0x22F0, 0xFD, false},
    };
    unsigned tag = 0;
    for (const Tuple& t : kTuples) {
        const std::size_t out0 = tb.tap_out.size();
        const std::uint16_t frames0 = d->tap_frames;
        const auto f = tap_frame(t.da, t.etype, t.subtype, tag++);
        tb.tap_send(f);
        tb.sys(400);
        if (t.kept) {
            const std::string label = std::string("[TAP] ") + t.what + " is handed out whole, and counted";
            tb.check(label.c_str(), tb.tap_out.size() == out0 + 1 && tb.tap_out.back() == f &&
                                        d->tap_frames == static_cast<std::uint16_t>(frames0 + 1));
        } else {
            const std::string label = std::string("[TAP] ") + t.what + " is refused";
            tb.check(label.c_str(), tb.tap_out.size() == out0 && d->tap_frames == frames0);
        }
    }
    // a control frame with a wrong FCS, then a good one: the good one alone comes out
    const std::size_t out0 = tb.tap_out.size();
    const auto good = tap_frame(kDaAdp, 0x22F0, 0xFA, tag++);
    tb.tap_send(tap_frame(kDaAdp, 0x22F0, 0xFA, tag++), true);
    tb.tap_send(good);
    tb.sys(400);
    tb.check("[TAP] a control frame with a wrong FCS is refused", tb.tap_out.size() == out0 + 1);
    tb.check("[TAP] ...and the good frame behind it is handed out whole", tb.tap_out.back() == good);
    tb.check_eq("[TAP] a FIFO that never filled has lost nothing", d->tap_drops, 0);
}

void check_tap_drops(Tb& tb) {
    auto* d = tb.dut();
    // the mailbox stalls, and the tap is offered 100 ADP frames of 64 bytes, 6,400 bytes at its
    // 4,096-byte FIFO, then one of 24 bytes and eight of 16 that fill what room is left, to its last word
    std::vector<std::vector<std::uint8_t>> kept;
    for (unsigned n = 0; n < 100; ++n) kept.push_back(tap_frame(kDaAdp, 0x22F0, 0xFA, n));
    kept.push_back(tap_frame(kDaAdp, 0x22F0, 0xFA, 0x7Fu, 24));
    for (unsigned n = 0; n < 8; ++n) kept.push_back(tap_frame(kDaAdp, 0x22F0, 0xFA, 0x80u + n, 16));
    const std::size_t out0 = tb.tap_out.size();
    tb.tap_hold(true);
    for (const auto& f : kept) tb.tap_send(f);
    (void)wait_for(tb, [&] { return tb.tap_idle(); }, 8000);
    tb.sys(40);
    const unsigned lost = d->tap_drops;
    tb.check("[TAP] a burst past the FIFO's 4,096 bytes counts the frames it lost", lost > 0);
    // refused frames turned away by the full FIFO lose no control frame
    for (unsigned n = 0; n < 8; ++n) tb.tap_send(tap_frame(kDaAdp, 0x22F0, 0x02, n));
    (void)wait_for(tb, [&] { return tb.tap_idle(); }, 8000);
    tb.sys(40);
    tb.check_eq("[TAP] ...and not the refused frames a full FIFO turns away", d->tap_drops, lost);
    // one-beat runts (8 bytes, shorter than any control frame) turned away by the full FIFO; with a
    // word of room each would be stored and reclaimed instead, and this check would hold nothing
    tb.check("[TAP] the burst leaves the FIFO full to its last word", d->tap_full);
    for (unsigned n = 0; n < 8; ++n) tb.tap_send(tap_frame(kDaAdp, 0x22F0, 0xFA, 0x90u + n, 8));
    (void)wait_for(tb, [&] { return tb.tap_idle(); }, 8000);
    tb.sys(40);
    tb.check_eq("[TAP] ...nor the one-beat runts a full FIFO turns away", d->tap_drops, lost);
    for (unsigned n = 0; n < 8; ++n) tb.tap_send(tap_frame(kDaAdp, 0x22F0, 0xFA, 0xA0u + n), true);
    (void)wait_for(tb, [&] { return tb.tap_idle(); }, 8000);
    tb.sys(40);
    tb.check_eq("[TAP] ...nor the frames with a wrong FCS a full FIFO turns away", d->tap_drops, lost);
    tb.tap_hold(false);
    tb.sys(40000);
    const std::size_t handed = tb.tap_out.size() - out0;
    tb.check_eq("[TAP] every frame of the burst is handed out or counted lost", handed + lost, kept.size());
    tb.check("[TAP] ...and the FIFO holds 4,096 bytes of it before it loses one", handed >= 4096u / 64u);
    std::size_t at = 0;
    bool in_order = true;
    for (std::size_t i = out0; i < tb.tap_out.size(); ++i) {
        while (at < kept.size() && kept[at] != tb.tap_out[i]) ++at;
        in_order = in_order && at < kept.size();
        ++at;
    }
    tb.check("[TAP] ...each frame handed out whole and in order", in_order);
    std::printf("[TAP] burst: %zu frames offered, %zu handed out, %u counted lost\n", kept.size(), handed, lost);
    // a second burst of 320 frames: 255 lost or more, and the count holds at 255
    tb.tap_hold(true);
    for (unsigned n = 0; n < 320; ++n) tb.tap_send(tap_frame(kDaAdp, 0x22F0, 0xFA, n));
    (void)wait_for(tb, [&] { return tb.tap_idle(); }, 20000);
    tb.sys(40);
    tb.check_eq("[TAP] the count saturates at 255", d->tap_drops, 255);
    tb.tap_hold(false);
    tb.sys(40000);
}

//! The datapath's own tap, through its PP_DIAG[15:8] net (pp_rx_drops_w): it reads 0 while
//! nothing was lost, and a burst at the MAC, eight bytes a cycle at a tap that drains one,
//! loses frames it counts there, each frame of the burst handed out or counted lost.
void check_dp_drops(Tb& tb) {
    auto* d = tb.dut();
    tb.check_eq("[RX] the datapath's drop count reads 0 while its tap has lost nothing", d->p_rx_drops, 0);
    const std::uint16_t frames0 = d->p_rx_frames;
    const auto f = mbx_tb::adpdu(2, kOwnEid);
    constexpr unsigned kBurst = 100;
    for (unsigned n = 0; n < kBurst; ++n) tb.mac_rx(f);
    tb.sys(40000);
    const unsigned lost = d->p_rx_drops;
    const unsigned handed = static_cast<std::uint16_t>(d->p_rx_frames - frames0);
    tb.check("[RX] a burst at the MAC past the tap's FIFO is counted in the datapath's drop count", lost > 0);
    tb.check_eq("[RX] ...and every frame of it is handed out or counted lost", handed + lost, kBurst);
    std::printf("[RX] burst at the MAC: %u frames offered, %u handed out, %u counted lost\n", kBurst, handed,
                lost);
}

//! The split image's identity (#665, docs/ARCHITECTURE_HW_SW_SPLIT.md section 7): the datapath built with
//! CTRL_SPLIT_P = 1 reads VERSION major 0x0003 over the one minor, where an all-fabric one reads 0x0002_0060
//! (milan_dp's sim_main.cpp), and the ID word is the block's in both.
void check_identity(Tb& tb) {
    tb.check_eq("[ID] the split datapath's ID reads 'MILN'", tb.csr_rd(0x000), 0x4D494C4Eu);
    const std::uint32_t version = tb.csr_rd(0x004);
    tb.check_eq("[ID] the split datapath reads VERSION 0x0003_0060", version, 0x00030060u);
    tb.check_eq("[ID] the split datapath reads VERSION major 0x0003 (VERSION >> 16)", version >> 16, 0x0003u);
}

}  // namespace

int main(int argc, char** argv) {
    auto ctx = std::make_unique<VerilatedContext>();
    ctx->commandArgs(argc, argv);
    auto dut = std::make_unique<Vtb_split_top>(ctx.get());
    Tb tb(dut.get());
    tb.reset();
    check_pub(tb);
    check_policer(tb);
    check_face(tb);
    check_windows(tb);
    check_edit(tb);
    check_rx(tb);
    check_tx(tb);
    check_link(tb);
    check_class_a(tb, 2, 40, "1 Gb/s");
    check_class_a(tb, 1, 4, "100 Mb/s");
    check_tap(tb);
    check_tap_drops(tb);
    check_dp_drops(tb);
    check_events(tb);
    check_identity(tb);
    check_reboot(tb);
    std::printf("ran %llu mailbox cycles\n", static_cast<unsigned long long>(tb.sys_cycles()));
    dut->final();
    return tb.finish();
}
