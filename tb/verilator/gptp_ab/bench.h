// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// bench.h - the plane's clocks, its MAC and its wire: frames go in and come out at instants of the bench's time.
//
// The MAC has no queue and no latency of its own; how the real one's latency shows in the stamps is gptp_txts's
// matter. A frame's instant is that of its first octet after the start-of-frame delimiter, in both directions.
#pragma once

#include <deque>
#include <functional>
#include <map>
#include <memory>
#include <utility>

#include "Vtb_gptp_ab.h"
#include "peer.h"
#include "verilated.h"

constexpr Ps kDpPeriod = 20 * kNs;
constexpr Ps kEthPeriod = 8 * kNs;
constexpr Ps kDpHalf = kDpPeriod / 2;

struct WireSettings {
	Ps eth_phase = 250;        // of the transmit clock against the datapath's, ps; never a multiple of 4000
	unsigned launch_shift = 0; // transmit clocks that each frame of the plane waits before its preamble
};

// a frame of the peer at the plane, and the PHC when it arrived
struct Arrival {
	Bytes frame;
	Ps at = 0;
	Real phc = 0;
};

class Bench
{
public:
	explicit Bench(const WireSettings &wire) : wire_(wire)
	{
		dut_.rst_n = 0;
		for (int k = 0; k < 8; k++) {
			tick_eth();
			tick_dp();
		}
		dut_.rst_n = 1;
		eth_until_ = 200 * kUs;
	}
	~Bench() { dut_.final(); }

	Ps now() const { return now_; }
	const Vtb_gptp_ab &dut() const { return dut_; }

	// `what` runs at the first datapath clock at or after `when`, before that clock's edge
	void at(Ps when, std::function<void()> what) { events_.emplace(when, std::move(what)); }

	// the PHC at an instant within the last datapath clock
	Real phc(Ps t) const { return Real(dut_.phc_ns_o) + Real(t - last_dp_) / kNs * (1 + rate_ppm() * 1e-6L); }
	Real rate_ppm() const { return Real(int32_t(dut_.phc_adj_o)) / (Real(1 << 24) * 20) * 1e6L; }

	void link(bool up)
	{
		dut_.link_i = up;
		if (!up) {
			arriving_.clear();
			gmii_.clear();
		}
	}
	bool link() const { return dut_.link_i; }

	// a frame of the peer that arrives at `in`, whole behind the MAC; the MAC gives at least 60 octets
	void receive(Bytes frame, Ps in)
	{
		if (!link())
			return;
		if (frame.size() < 60)
			frame.resize(60, 0);
		arriving_.push_back({std::move(frame), in, phc(in)});
	}
	// The last frame that the plane has whole. Frames are 672 ns apart and more, so the stamp of a frame comes before the
	// next one is whole.
	const Arrival &last_received() const { return last_received_; }
	// called with each frame of the plane and the instant at which it leaves, before that instant
	std::function<void(Bytes, Ps)> on_launch;
	// called at each datapath clock, after its edge
	std::function<void()> on_clock;

	void run_until(Ps end)
	{
		while (next_dp_ <= end) {
			if (next_eth_ < next_dp_ && next_eth_ <= eth_until_) {
				now_ = next_eth_;
				next_eth_ += kEthPeriod;
				tick_eth();
				continue;
			}
			now_ = next_dp_;
			while (!events_.empty() && events_.begin()->first <= now_) {
				auto what = std::move(events_.begin()->second);
				events_.erase(events_.begin());
				what();
			}
			tick_dp();
			last_dp_ = now_;
			next_dp_ += kDpPeriod;
			keep_eth_clock();
			if (on_clock)
				on_clock();
		}
	}

private:
	// The transmit clock is simulated only while something depends on it.
	void keep_eth_clock()
	{
		const bool reset = dut_.eth_rst_o;
		if (reset && !mac_reset_)
			gmii_.clear();
		if (dut_.seal_req_o || reset != mac_reset_)
			run_eth_until(now_ + 2 * kUs);
		mac_reset_ = reset;
	}
	void run_eth_until(Ps end)
	{
		if (eth_until_ < now_) {
			const Ps periods = (now_ - wire_.eth_phase) / kEthPeriod + 1;
			next_eth_ = wire_.eth_phase + periods * kEthPeriod;
		}
		if (end > eth_until_)
			eth_until_ = end;
	}
	void tick_eth()
	{
		const bool octet = !gmii_.empty() && gmii_.front() >= 0;
		dut_.gmii_tvalid_i = octet;
		if (octet)
			dut_.gmii_tdata_i = uint8_t(gmii_.front());
		if (!gmii_.empty())
			gmii_.pop_front();
		dut_.eth_clk_i = 1;
		dut_.eval();
		dut_.eth_clk_i = 0;
		dut_.eval();
	}
	void tick_dp()
	{
		drive_received();
		const bool beat = dut_.tx_tvalid_o;
		if (beat)
			for (unsigned k = 0; k < 8; k++)
				if (dut_.tx_tkeep_o >> k & 1)
					leaving_.push_back(uint8_t(dut_.tx_tdata_o >> (8 * k)));
		const bool last = beat && dut_.tx_tlast_o;
		dut_.clk_i = 1;
		dut_.eval();
		dut_.clk_i = 0;
		dut_.eval();
		if (last)
			launch(std::exchange(leaving_, {}));
	}
	void drive_received()
	{
		dut_.rx_tvalid_i = 0;
		dut_.rx_tlast_i = 0;
		if (arriving_.empty())
			return;
		const Bytes &f = arriving_.front().frame;
		uint64_t data = 0;
		unsigned keep = 0;
		for (unsigned k = 0; k < 8 && received_ + k < f.size(); k++) {
			data |= uint64_t(f[received_ + k]) << (8 * k);
			keep |= 1u << k;
		}
		received_ += 8;
		dut_.rx_tdata_i = data;
		dut_.rx_tkeep_i = uint8_t(keep);
		dut_.rx_tvalid_i = 1;
		dut_.rx_tlast_i = received_ >= f.size();
		if (dut_.rx_tlast_i) {
			last_received_ = std::move(arriving_.front());
			arriving_.pop_front();
			received_ = 0;
		}
	}
	// a frame of the plane onto the GMII stream; the guard's reset destroys what the MAC holds
	void launch(Bytes frame)
	{
		if (dut_.eth_rst_o || !link())
			return;
		run_eth_until(now_);
		gmii_.insert(gmii_.end(), wire_.launch_shift, kIdle);
		gmii_.insert(gmii_.end(), 7, 0x55);
		gmii_.push_back(0xD5);
		const Ps leaves = next_eth_ + Ps(gmii_.size()) * kEthPeriod;
		gmii_.insert(gmii_.end(), frame.begin(), frame.end());
		if (frame.size() < 60)
			gmii_.insert(gmii_.end(), 60 - frame.size(), 0);
		gmii_.insert(gmii_.end(), 4, 0xA5);   // the FCS, which the observer does not read
		gmii_.insert(gmii_.end(), 12, kIdle); // the gap between frames
		run_eth_until(next_eth_ + Ps(gmii_.size() + 64) * kEthPeriod);
		on_launch(std::move(frame), leaves);
	}

	static constexpr int kIdle = -1;
	WireSettings wire_;
	VerilatedContext context_;
	Vtb_gptp_ab dut_{&context_};
	Ps now_ = 0;
	Ps last_dp_ = 0;
	Ps next_dp_ = 0;
	Ps next_eth_ = wire_.eth_phase;
	Ps eth_until_ = 0;
	bool mac_reset_ = false;
	std::multimap<Ps, std::function<void()>> events_;
	std::deque<Arrival> arriving_; // frames of the peer behind the MAC
	Arrival last_received_;
	size_t received_ = 0;          // octets of the first one already given to the plane
	Bytes leaving_;                // the frame that the plane is giving out
	std::deque<int> gmii_;         // octets for the transmit stream, or kIdle
};
