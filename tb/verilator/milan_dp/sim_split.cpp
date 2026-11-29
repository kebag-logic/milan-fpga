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
//           station MAC are written (#839), then leaves the MAC byte for byte
//   [LINK]  the datapath's effective link sets LINK.UP, and its loss clears it
//   [GPTP]  (make split-sw, GPTP_SW_EN_P; #884) a gPTP event message at the MAC
//           reaches the gptp ring whole with its eight-octet ingress stamp after
//           it, a general message with the no-stamp trailer; the narrowed
//           publication's grandmaster comes back through the datapath to
//           KL_mbx's GM registers, and its change posts no AVB_INFO_CHANGED (the
//           firmware raises it from its own snapshot)
//   [TAP]   KL_ctrl_split alone (tb_split_top's u_tap): each tuple class it
//           accepts is handed out whole and each it refuses is not; a burst
//           past its FIFO loses frames, and each lost control frame is
//           counted once, a refused frame or a runt never, saturating at 255
//
// Each failing check prints FAIL with its label; the tally line is the
// suite's verdict.

#include <cstdint>
#include <cstdio>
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
                tx_data_ = d_->tx_tdata;
                tx_keep_ = d_->tx_tkeep;
                tx_last_ = d_->tx_tlast;
            }
            d_->dp_clk = rising;
            d_->eval();
            if (rising) on_dp_rise();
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
        d_->dp_rst_n = 1;
        sys(20);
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
    void mac_rx(const std::vector<std::uint8_t>& f) {
        for (std::size_t k = 0; k < f.size(); k += 8) {
            Beat b{};
            for (std::size_t j = 0; j < 8 && k + j < f.size(); ++j) {
                b.data |= static_cast<std::uint64_t>(f[k + j]) << (8u * j);
                b.keep |= 1u << j;
            }
            b.last = (k + 8 >= f.size());
            rx_q_.push_back(b);
        }
    }

    //! Queue a frame for u_tap's receive side, little lane order; the tap takes a beat a cycle.
    void tap_send(const std::vector<std::uint8_t>& f) {
        for (std::size_t k = 0; k < f.size(); k += 8) {
            Beat b{};
            for (std::size_t j = 0; j < 8 && k + j < f.size(); ++j) {
                b.data |= static_cast<std::uint64_t>(f[k + j]) << (8u * j);
                b.keep |= 1u << j;
            }
            b.last = (k + 8 >= f.size());
            tap_q_.push_back(b);
        }
    }
    //! Hold u_tap's byte side (the mailbox not ready), or release it.
    void tap_hold(bool hold) { d_->tap_ready = hold ? 0 : 1; }
    bool tap_idle() const { return tap_q_.empty() && !d_->tap_tvalid; }

    std::vector<std::vector<std::uint8_t>> tx_frames;   //!< every frame the MAC sent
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
        }
        if (tx_take_) {
            for (unsigned j = 0; j < 8; ++j) {
                if (tx_keep_ & (1u << j)) tx_cur_.push_back(static_cast<std::uint8_t>(tx_data_ >> (8u * j)));
            }
            if (tx_last_) {
                tx_frames.push_back(tx_cur_);
                tx_cur_.clear();
            }
        }
    }

    Vtb_split_top* d_;
    std::uint64_t u_ = 0;
    std::uint64_t sys_cycles_ = 0;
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
    // an ENTITY_DISCOVER for this entity (IEEE 1722.1-2021 6.2.1.5): delivered whole
    const auto f = mbx_tb::adpdu(2, kOwnEid);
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

#ifdef SPLIT_GPTP_SW
// a gPTP frame as the wire carries it (IEEE 802.1AS-2020 11.3.4, 10.6.2): untagged, majorSdoId 1
std::vector<std::uint8_t> gptp_frame(unsigned type, unsigned seq) {
    std::vector<std::uint8_t> f(64, 0);
    const std::uint64_t da = 0x0180C200000Eull;
    for (int i = 0; i < 6; ++i) f[i] = static_cast<std::uint8_t>(da >> (8 * (5 - i)));
    f[6] = 0x02;
    f[12] = 0x88;
    f[13] = 0xF7;
    f[14] = static_cast<std::uint8_t>(0x10u | type);
    f[15] = 0x12;
    f[44] = static_cast<std::uint8_t>(seq >> 8);
    f[45] = static_cast<std::uint8_t>(seq);
    return f;
}

// the gptp ring's record at word w: its bytes (LEN of them) and its trailer, the last eight
bool gptp_record(Tb& tb, std::uint32_t at, std::vector<std::uint8_t>& bytes, std::uint64_t& trailer) {
    static const std::uint32_t base[MBX_N_CH] = MBX_CH_RX_BASE_TBL;
    static const std::uint32_t words[MBX_N_CH] = MBX_CH_RX_WORDS_TBL;
    const std::uint32_t w0 = tb.rd(base[MBX_CH_GPTP] + 4u * (at % words[MBX_CH_GPTP]));
    const std::uint32_t len = (w0 >> MBX_RXREC_W0_LEN_LSB) & 0xFFFFu;
    if (len < 8u) return false;
    std::vector<std::uint8_t> all;
    for (std::uint32_t k = 0; k < len; k += 4) {
        const std::uint32_t w = tb.rd(base[MBX_CH_GPTP] + 4u * ((at + 2u + k / 4) % words[MBX_CH_GPTP]));
        for (std::uint32_t j = 0; j < 4 && k + j < len; ++j) all.push_back(static_cast<std::uint8_t>(w >> (8u * j)));
    }
    trailer = 0;
    for (std::uint32_t k = len - 8u; k < len; ++k) trailer = (trailer << 8) | all[k];
    bytes.assign(all.begin(), all.end() - 8);
    return true;
}

void check_gptp(Tb& tb) {
    tb.wr(MBX_REG_FILTER_EN, (1u << MBX_CH_ADP) | (1u << MBX_CH_GPTP));
    const std::uint32_t head0 = tb.rd(ch_reg(MBX_CH_GPTP, MBX_CH_REG_RX_HEAD));
    const auto sync = gptp_frame(0x0, 0x1234);
    tb.mac_rx(sync);
    tb.sys(800);
    const std::uint32_t head1 = tb.rd(ch_reg(MBX_CH_GPTP, MBX_CH_REG_RX_HEAD));
    std::vector<std::uint8_t> bytes;
    std::uint64_t trailer = 0;
    const bool got = head1 != head0 && gptp_record(tb, head0, bytes, trailer);
    tb.check("[GPTP] a Sync at the MAC reaches the gptp ring, its bytes and then its trailer", got && bytes == sync);
    tb.check("[GPTP] ...and its trailer is a stamp, not the no-stamp code", got && trailer != ~0ull);
    const std::uint64_t first = trailer;
    tb.wr(ch_reg(MBX_CH_GPTP, MBX_CH_REG_RX_TAIL), head1);
    const auto fu = gptp_frame(0x8, 0x1234);
    tb.mac_rx(fu);
    tb.sys(800);
    const std::uint32_t head2 = tb.rd(ch_reg(MBX_CH_GPTP, MBX_CH_REG_RX_HEAD));
    const bool got2 = head2 != head1 && gptp_record(tb, head1, bytes, trailer);
    tb.check("[GPTP] a Follow_Up (a general message) carries the no-stamp trailer", got2 && bytes == fu && trailer == ~0ull);
    tb.wr(ch_reg(MBX_CH_GPTP, MBX_CH_REG_RX_TAIL), head2);
    tb.mac_rx(gptp_frame(0x2, 0x55));
    tb.sys(800);
    const std::uint32_t head3 = tb.rd(ch_reg(MBX_CH_GPTP, MBX_CH_REG_RX_HEAD));
    const bool got3 = head3 != head2 && gptp_record(tb, head2, bytes, trailer);
    tb.check("[GPTP] a later Pdelay_Req's stamp is later on the PHC", got3 && trailer != ~0ull && trailer > first);
    tb.wr(ch_reg(MBX_CH_GPTP, MBX_CH_REG_RX_TAIL), head3);
    // the narrowed publication: the grandmaster comes back to KL_mbx's GM registers through the datapath
    const std::uint64_t gm = 0x0011223344556677ull;
    const std::uint32_t evt0 = tb.rd(MBX_REG_EVT_HEAD);
    tb.wr(pub(MBX_PUB_REG_GPTP_GM_LO), static_cast<std::uint32_t>(gm));
    tb.wr(pub(MBX_PUB_REG_GPTP_GM_HI), static_cast<std::uint32_t>(gm >> 32));
    tb.wr(pub(MBX_PUB_REG_GPTP_STATE), (1u << MBX_GPTP_STATE_GEN_LSB) | (1u << MBX_GPTP_STATE_AS_CAPABLE_LSB) |
                                          (1u << MBX_GPTP_STATE_SYNC_OK_LSB));
    const std::uint64_t took = wait_for(tb, [&] {
        return tb.rd(MBX_IF_BASE + MBX_IF_REG_GM_LO) == static_cast<std::uint32_t>(gm) &&
               tb.rd(MBX_IF_BASE + MBX_IF_REG_GM_HI) == static_cast<std::uint32_t>(gm >> 32);
    }, 400);
    tb.check("[GPTP] the published grandmaster reaches KL_mbx's GM registers through the datapath", took <= 400);
    // the events posted since: the GM change, and no AVB_INFO_CHANGED (the firmware raises that itself)
    static const std::uint32_t ev_base = MBX_EVT_BASE;
    bool avb = false;
    const std::uint32_t evt1 = tb.rd(MBX_REG_EVT_HEAD);
    for (std::uint32_t at = evt0; at != evt1; at = (at + MBX_EV_WORDS) & 0xFFFFu) {
        const std::uint32_t w0 = tb.rd(ev_base + 4u * (at % MBX_EVT_WORDS));
        avb = avb || ((w0 >> MBX_EVREC_W0_TYPE_LSB) & ((1u << MBX_EVREC_W0_TYPE_WIDTH) - 1u)) == MBX_EV_TYPE_AVB_INFO_CHANGED;
    }
    tb.check("[GPTP] a published grandmaster change posts no AVB_INFO_CHANGED from the datapath", !avb);
    // a commit while the one before crosses, then the next update begun and not committed: the datapath holds
    // the second commit whole, never its grandmaster with the begun update's word (REQ-PTP-07, #884)
    const std::uint64_t a = 0x1212121212121212ull, b = 0x2222222222222222ull;
    const std::uint32_t ok = (1u << MBX_GPTP_STATE_AS_CAPABLE_LSB) | (1u << MBX_GPTP_STATE_SYNC_OK_LSB);
    tb.wr(pub(MBX_PUB_REG_GPTP_GM_LO), static_cast<std::uint32_t>(a));
    tb.wr(pub(MBX_PUB_REG_GPTP_GM_HI), static_cast<std::uint32_t>(a >> 32));
    tb.wr(pub(MBX_PUB_REG_GPTP_STATE), (2u << MBX_GPTP_STATE_GEN_LSB) | ok);
    tb.wr(pub(MBX_PUB_REG_GPTP_GM_LO), static_cast<std::uint32_t>(b));
    tb.wr(pub(MBX_PUB_REG_GPTP_GM_HI), static_cast<std::uint32_t>(b >> 32));
    tb.wr(pub(MBX_PUB_REG_GPTP_STATE), (3u << MBX_GPTP_STATE_GEN_LSB) | ok);
    tb.wr(pub(MBX_PUB_REG_GPTP_GM_LO), 0x33333333u);
    tb.sys(400);
    const std::uint32_t held_lo = tb.rd(MBX_IF_BASE + MBX_IF_REG_GM_LO);   // GM_LO first: it snapshots GM_HI
    const std::uint64_t held = (std::uint64_t{tb.rd(MBX_IF_BASE + MBX_IF_REG_GM_HI)} << 32) | held_lo;
    tb.check_eq("[GPTP] a commit while one crosses, then an update begun: the datapath holds the commit whole",
                held, b);
}
#endif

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
        std::printf("[TX] commit to the MAC's last byte: %llu mailbox cycles, %zu bytes\n",
                    static_cast<unsigned long long>(took), tb.tx_frames.front().size());
    }
    tb.check_eq("[TX] the packer counts one frame", d->p_tx_frames, static_cast<std::uint16_t>(frames0 + 1));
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
    check_tap(tb);
    check_tap_drops(tb);
    check_dp_drops(tb);
    check_identity(tb);
#ifdef SPLIT_GPTP_SW
    check_gptp(tb);
#endif
    std::printf("ran %llu mailbox cycles\n", static_cast<unsigned long long>(tb.sys_cycles()));
    dut->final();
    return tb.finish();
}
