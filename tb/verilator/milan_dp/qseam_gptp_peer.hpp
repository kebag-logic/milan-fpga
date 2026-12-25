// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// qseam_gptp_peer.hpp - the link partner the seam bench's plane-on leg needs.
//
// The station is its own grandmaster from boot (FPGA-gPTP #82), and the
// datapath counts that first publication as an acquisition, not a change. A
// grandmaster CHANGE needs a peer whose grandmaster wins, and 802.1AS only
// takes a peer's Announce on an asCapable port. So this peer does three
// things, each as sim_gmstep.cpp's peer does them:
//
//   - it stands in for the MAC's launch observer (gptp_launch_observer.hpp),
//     without which the plane never unseals and sends nothing (#360);
//   - it answers every Pdelay_Req, on a clock of its own that runs at 8 ns per
//     fabric cycle, 600 ns of link away, so the port becomes asCapable;
//   - once told to, it announces a grandmaster with a better priority1.
//
// It sends no Sync: the bench grades the grandmaster's identity, not time.
// So the peer's grandmaster lasts only the station's syncReceiptTimeout
// (802.1AS-2011 10.6.3.1, three 125 ms intervals, 750000 cycles here): the
// port then ages, the station takes the grandmaster back, and that is a
// second change. A check placed that long after the first one sees it.
// Everything is in fabric cycles of the leg's 2 MHz model.

#pragma once

#include <cstddef>
#include <cstdint>
#include <deque>
#include <vector>

#include "../../common/gptp_launch_observer.hpp"

namespace qseam {

//! Something the bench clock runs on every cycle: drive() sets its inputs for the cycle,
//! and sample() sees the cycle's handshakes, both before the rising edge.
template <class Dut>
class ClockHook {
 public:
    virtual ~ClockHook() = default;
    virtual void drive(Dut* d, std::uint64_t cyc) = 0;
    virtual void sample(const Dut* d, std::uint64_t cyc) = 0;
};

//! A frame, built big-endian as on the wire.
struct Frame {
    std::vector<std::uint8_t> b;
    void u8(std::uint8_t v) { b.push_back(v); }
    void u16(std::uint16_t v) {
        u8(static_cast<std::uint8_t>(v >> 8));
        u8(static_cast<std::uint8_t>(v));
    }
    void u32(std::uint32_t v) {
        u16(static_cast<std::uint16_t>(v >> 16));
        u16(static_cast<std::uint16_t>(v));
    }
    void u48(std::uint64_t v) {
        u16(static_cast<std::uint16_t>(v >> 32));
        u32(static_cast<std::uint32_t>(v));
    }
    void u64(std::uint64_t v) {
        u32(static_cast<std::uint32_t>(v >> 32));
        u32(static_cast<std::uint32_t>(v));
    }
    //! an 802.1AS timestamp: 48-bit seconds, 32-bit nanoseconds
    void ts(std::uint64_t ns) {
        u48(ns / 1000000000ull);
        u32(static_cast<std::uint32_t>(ns % 1000000000ull));
    }
};

//! n bytes of b from off, big-endian; all ones when the frame is too short.
inline std::uint64_t be(const std::vector<std::uint8_t>& b, std::size_t off, std::size_t n) {
    if (off + n > b.size()) return ~std::uint64_t{0};
    std::uint64_t v = 0;
    for (std::size_t i = 0; i < n; ++i) v = (v << 8) | b[off + i];
    return v;
}

template <class Dut>
class GptpPeer : public ClockHook<Dut> {
 public:
    static constexpr std::uint64_t kClock = 0x0080E1FFFE112233ull;  //!< the peer's clockIdentity
    static constexpr std::uint64_t kMac = 0x0080E1112233ull;
    static constexpr std::uint64_t kPhcTickNs = 8;  //!< the leg's PHC, and the peer's clock, per cycle
    static constexpr std::uint64_t kClkHz = 2000000;
    //! the peer's clock is the cycle count at 8 ns plus this, so its times never look like the DUT's
    static constexpr std::uint64_t kEpochNs = 20000000000ull;
    static constexpr std::uint64_t kLinkNs = 600;
    static constexpr std::uint64_t kAnnouncePeriodCyc = kClkHz;  //!< one second
    //! The station ages the peer's grandmaster this long after the last Sync, which this
    //! peer never sends: syncReceiptTimeout, 3 x 125 ms.
    static constexpr std::uint64_t kSyncReceiptTimeoutCyc = 3 * kClkHz / 8;

    //! From now on, announce gm, with a priority1 better than the station's, once a second.
    void announce(std::uint64_t gm, std::uint8_t priority1) {
        gm_ = gm;
        priority1_ = priority1;
        announcing_ = true;
        next_announce_ = 0;
    }

    void drive(Dut* d, std::uint64_t cyc) override {
        schedule(cyc);
        drive_rx(d);
        //! the observer only needs the PHC for its own t1, which this peer never reads
        observer_.edge(d, cyc, cyc * kPhcTickNs);
        answer_requests();
    }

    void sample(const Dut* d, std::uint64_t cyc) override {
        if (d->s_axis_mac_rx_tvalid && d->s_axis_mac_rx_tready) rx_accepted();
        if (d->m_axis_mac_tx_tvalid) take_tx_beat(d, cyc);
    }

 private:
    //! A frame waiting to go, and the cycle it may go from. A Pdelay_Resp's t2 is fixed
    //! when it is queued, and its Follow_Up's t3 when the Resp starts.
    struct Outgoing {
        std::uint8_t type;
        std::uint16_t seq;
        std::uint64_t not_before;
        std::uint64_t stamp;
        std::vector<std::uint8_t> requester;  //!< a Pdelay_Req's sourcePortIdentity
    };

    static constexpr std::uint8_t kPdelayReq = 0x2;
    static constexpr std::uint8_t kPdelayResp = 0x3;
    static constexpr std::uint8_t kPdelayRespFu = 0xA;
    static constexpr std::uint8_t kAnnounce = 0xB;
    //! logMessageInterval: an Announce carries its own interval, log2 of kAnnouncePeriodCyc's
    //! one second (802.1AS-2011 10.5.2.2.11); the Pdelay replies carry 0x7F (11.4.2.8).
    static constexpr std::uint8_t kAnnounceLogInterval = 0;
    static constexpr std::uint8_t kReplyLogInterval = 0x7F;
    //! currentUtcOffset, TAI - UTC in seconds. Not used: currentUtcOffsetValid stays clear.
    static constexpr std::uint16_t kUtcOffsetS = 37;

    //! The common PTP header: the peer's port 1, domain 0.
    static Frame header(std::uint8_t type, std::uint16_t seq, std::uint16_t flags, std::uint16_t body) {
        Frame f;
        f.u48(0x0180C200000Eull);
        f.u48(kMac);
        f.u16(0x88F7);
        f.u8(static_cast<std::uint8_t>(0x10 | type));
        f.u8(2);
        f.u16(static_cast<std::uint16_t>(34 + body));
        f.u16(0);
        f.u16(flags);
        f.u64(0);
        f.u32(0);
        f.u64(kClock);
        f.u16(1);
        f.u16(seq);
        f.u8(5);
        f.u8(type == kAnnounce ? kAnnounceLogInterval : kReplyLogInterval);
        return f;
    }

    //! An Announce of gm, one step from it, with its path trace {gm, this peer}.
    Frame announce_frame(std::uint16_t seq) const {
        Frame f = header(kAnnounce, seq, 0x0008, 30 + 4 + 16);
        for (int i = 0; i < 10; ++i) f.u8(0);
        f.u16(kUtcOffsetS);
        f.u8(0);
        f.u8(priority1_);
        f.u32(0xF8FE436A);
        f.u8(248);
        f.u64(gm_);
        f.u16(1);
        f.u8(0xA0);
        f.u16(0x0008);
        f.u16(16);
        f.u64(gm_);
        f.u64(kClock);
        return f;
    }

    Frame pdelay_frame(const Outgoing& o) const {
        const bool resp = o.type == kPdelayResp;
        Frame f = header(o.type, o.seq, resp ? 0x0200 : 0x0000, 20);
        f.ts(o.stamp);
        for (const std::uint8_t v : o.requester) f.u8(v);
        return f;
    }

    void schedule(std::uint64_t cyc) {
        if (announcing_ && cyc >= next_announce_) {
            queue_.push_back({kAnnounce, announce_seq_++, cyc, 0, {}});
            next_announce_ = cyc + kAnnouncePeriodCyc;
        }
        if (rx_busy_) return;
        for (auto it = queue_.begin(); it != queue_.end(); ++it) {
            if (it->not_before > cyc) continue;
            const Outgoing o = *it;
            queue_.erase(it);
            start(o, cyc);
            return;
        }
    }

    //! t3 is the peer's clock as the Resp leaves; the DUT's t4 is its PHC as it arrives,
    //! kLinkNs later, so the link delay it computes is kLinkNs.
    void start(const Outgoing& o, std::uint64_t cyc) {
        if (o.type == kPdelayResp)
            queue_.push_back({kPdelayRespFu, o.seq, cyc + 16, kEpochNs + cyc * kPhcTickNs - kLinkNs, o.requester});
        rx_ = o.type == kAnnounce ? announce_frame(o.seq).b : pdelay_frame(o).b;
        rx_off_ = 0;
        rx_busy_ = true;
    }

    void drive_rx(Dut* d) const {
        std::uint64_t data = 0;
        std::uint8_t keep = 0;
        for (std::size_t i = 0; rx_busy_ && i < 8 && rx_off_ + i < rx_.size(); ++i) {
            data |= std::uint64_t{rx_[rx_off_ + i]} << (8 * i);
            keep = static_cast<std::uint8_t>(keep | (1u << i));
        }
        d->s_axis_mac_rx_tvalid = rx_busy_;
        d->s_axis_mac_rx_tlast = rx_busy_ && rx_off_ + 8 >= rx_.size();
        d->s_axis_mac_rx_tdata = data;
        d->s_axis_mac_rx_tkeep = keep;
    }

    void rx_accepted() {
        rx_off_ += 8;
        if (rx_off_ >= rx_.size()) rx_busy_ = false;
    }

    void take_tx_beat(const Dut* d, std::uint64_t cyc) {
        for (unsigned i = 0; i < 8; ++i)
            if (d->m_axis_mac_tx_tkeep & (1u << i))
                tx_.push_back(static_cast<std::uint8_t>(d->m_axis_mac_tx_tdata >> (8 * i)));
        if (!d->m_axis_mac_tx_tlast) return;
        observer_.offer(tx_, cyc);
        if (tx_.size() >= 54 && be(tx_, 12, 2) == 0x88F7 && (tx_[14] & 0xF) == kPdelayReq) requests_.push_back(tx_);
        tx_.clear();
    }

    //! A Pdelay_Req is answered once the observer has reported its launch (looked for on
    //! every cycle): t2 is the peer's clock at that launch, kLinkNs on.
    void answer_requests() {
        while (!requests_.empty()) {
            const std::vector<std::uint8_t>& req = requests_.front();
            const auto seq = static_cast<std::uint16_t>(be(req, 44, 2));
            std::uint64_t t1 = 0;
            std::uint64_t at = 0;
            if (!observer_.t1_of(kPdelayReq, seq, &t1, &at)) return;
            const std::uint64_t t2 = kEpochNs + at * kPhcTickNs - observer_.correction_ns() + kLinkNs;
            queue_.push_back({kPdelayResp, seq, at + 300, t2, {req.begin() + 34, req.begin() + 44}});
            requests_.pop_front();
        }
    }

    milan::tb::GptpLaunchObserver observer_{kPhcTickNs};
    std::deque<Outgoing> queue_;
    std::deque<std::vector<std::uint8_t>> requests_;
    std::vector<std::uint8_t> rx_;
    std::size_t rx_off_ = 0;
    bool rx_busy_ = false;
    std::vector<std::uint8_t> tx_;
    bool announcing_ = false;
    std::uint64_t gm_ = 0;
    std::uint8_t priority1_ = 0;
    std::uint64_t next_announce_ = 0;
    std::uint16_t announce_seq_ = 0;
};

}  // namespace qseam
