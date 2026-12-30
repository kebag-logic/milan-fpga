// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// What happens to PTP time and to the talker's PDUs in one row of the table (#1335). All times are ns of the
// bench's own time, which no device can see.
#pragma once

#include <cmath>
#include <cstdint>
#include <map>
#include <random>
#include <vector>

namespace story {

//! One device's PTP time: straight pieces, each with a jump at its start and a rate.
class PtpClock {
 public:
    //! from `at_ns` on: a jump, then `ppm` faster than the bench's time
    void run(double at_ns, double jump_ns, double ppm) {
        pieces_.push_back({at_ns, offset(at_ns) + jump_ns, ppm, nullptr, 0.0, 0.0});
    }
    //! from `at_ns` on: the time of `other`, from which it is `away_ns` off at first; that shrinks by a factor e
    //! every `tau_ns`
    void join(double at_ns, const PtpClock& other, double away_ns, double tau_ns) {
        pieces_.push_back({at_ns, 0.0, 0.0, &other, away_ns, tau_ns});
    }
    //! until `until_ns`: an error of up to `peak_ns`, a new one every 125 ms, as noisy Syncs give it
    void noise(double at_ns, double until_ns, double peak_ns) {
        noise_from_ns_ = at_ns;
        noise_until_ns_ = until_ns;
        noise_peak_ns_ = peak_ns;
    }
    double at(double t_ns) const { return t_ns + offset(t_ns) + noise_at(t_ns); }

 private:
    struct Piece {
        double from_ns;
        double offset_ns;
        double ppm;
        const PtpClock* other;
        double away_ns;
        double tau_ns;
    };
    double offset(double t_ns) const {
        const Piece* p = nullptr;
        for (const auto& q : pieces_) if (t_ns >= q.from_ns) p = &q;
        if (p == nullptr) return 0.0;
        const double since = t_ns - p->from_ns;
        if (p->other != nullptr) return p->other->offset(t_ns) + p->away_ns * std::exp(-since / p->tau_ns);
        return p->offset_ns + since * p->ppm * 1e-6;
    }
    double noise_at(double t_ns) const {
        if (t_ns < noise_from_ns_ || t_ns >= noise_until_ns_) return 0.0;
        std::minstd_rand draw(static_cast<uint32_t>((t_ns - noise_from_ns_) / 125e6) * 7919u + 1u);
        draw.discard(3);
        return noise_peak_ns_ * (2.0 * static_cast<double>(draw() % 10001u) / 10000.0 - 1.0);
    }
    std::vector<Piece> pieces_;
    double noise_from_ns_ = INFINITY;
    double noise_until_ns_ = INFINITY;
    double noise_peak_ns_ = 0.0;
};

//! Stretches of time in which something is so.
class Spans {
 public:
    void add(double from_ns, double until_ns) { spans_.push_back({from_ns, until_ns}); }
    //! what still holds at `at_ns` ends there
    void end(double at_ns) {
        for (auto& s : spans_) if (s.until > at_ns) s.until = at_ns;
    }
    bool holds(double t_ns) const {
        for (const auto& s : spans_) if (t_ns >= s.from && t_ns < s.until) return true;
        return false;
    }

 private:
    struct Span { double from, until; };
    std::vector<Span> spans_;
};

//! What the network does to a PDU: SWAP sends it after the next one.
enum class Fault { LOSE, REPEAT, SWAP };

struct Story {
    PtpClock talker;                 //! the talker's PTP time
    PtpClock ours;                   //! our PTP time
    Spans talker_tu;                 //! the talker's PDUs carry tu = 1
    Spans no_sync;                   //! our gPTP plane is not synchronised
    std::vector<double> breaks_ns;   //! our gPTP plane reports a discontinuity
    std::map<uint64_t, Fault> faults;  //! by PDU number of the AAF stream
    std::map<uint64_t, int> jumps;     //! from this PDU on, sequence_num is so many further
    Spans rare_loss;                 //! one PDU in a thousand is lost

    uint8_t sequence_num(uint64_t pdu) const {
        uint64_t n = pdu;
        for (const auto& [from, by] : jumps) if (pdu >= from) n += static_cast<uint64_t>(by);
        return static_cast<uint8_t>(n);
    }
};

}  // namespace story
