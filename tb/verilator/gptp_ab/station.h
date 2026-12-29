// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// station.h - the peer at work on the bench, and the record of what the plane did.
//
// Everything is read from outside: the PHC against the peer's clock at one instant, and each stamp of the plane
// against the PHC at the instant that the stamp names.
#pragma once

#include <algorithm>
#include <map>
#include <random>
#include <vector>

#include "bench.h"

struct PeerSettings {
	bool master = true;  // priority1 100 and Sync; or priority1 250 and a servo that follows the plane
	Real ppm = 40;       // the peer's oscillator against the plane's
	Ps link_delay = 300 * kNs;
	uint64_t seed = 1;   // the phases of its messages, and the jitter of each
	Ps start = 100 * kMs; // the link comes up
};

// least, most, mean and rms of a row of numbers
struct Spread {
	unsigned n = 0;
	double low = INFINITY;
	double high = -INFINITY;
	double sum = 0;
	double squares = 0;
	void add(double v)
	{
		n++;
		low = std::min(low, v);
		high = std::max(high, v);
		sum += v;
		squares += v * v;
	}
	double mean() const { return n ? sum / n : NAN; }
	double rms() const { return n ? std::sqrt(squares / n) : NAN; }
	double peak() const { return n ? std::max(std::fabs(low), std::fabs(high)) : NAN; }
	double width() const { return n ? high - low : NAN; }
};

// what the plane publishes, at each change
struct Published {
	Ps t;
	uint64_t gm;
	bool grandmaster;
	bool as_capable;
	bool tu;
};
struct Sample {
	Ps t;
	double v;
};
// a Pdelay_Req of the peer, by its arrival at the plane
struct Request {
	Ps arrived;
	Real phc;
	bool answered = false;
};

struct Record {
	std::vector<Published> published;
	std::vector<Sample> offset;  // the slave's clock less the master's, ns, each millisecond
	std::vector<Sample> pdelay;  // the plane's published link delay less the true one, ns
	std::vector<Sample> rate;    // of the PHC, ppm, at each change
	std::vector<Ps> steps;       // of the PHC
	std::map<uint16_t, Request> requests;
	Spread turnaround;           // Pdelay_Req in to Pdelay_Resp out, us
	Spread ingress_error;        // the plane's stamps of the requests, in its answers, ns
	Spread egress_error;         // the plane's stamps of its answers and Sync, ns
	std::vector<Ps> syncs;       // departures
	Spread sync_to_follow_up;    // us
};

class Station
{
public:
	Station(const WireSettings &wire, const PeerSettings &peer)
	    : bench(wire), settings_(peer), local_(peer.master ? 1e12L : 0, peer.ppm), random_(peer.seed)
	{
		gm.id = kPeerId;
		gm.priority1 = peer.master ? 100 : 250;
		gm.clock = local_;
		bench.on_launch = [this](Bytes f, Ps leaves) { plane_sent(std::move(f), leaves); };
		bench.on_clock = [this] { watch(); };
		bench.at(peer.start, [this] { bench.link(true); });
		every(1000 * kMs, [this](Ps t) { ask_delay(t); });
		every(1000 * kMs, [this](Ps t) { announce(t); });
		if (peer.master)
			every(125 * kMs, [this](Ps t) { sync(t); });
		sample(kMs);
	}

	// ---- what a run changes while it is under way ----
	Grandmaster gm;
	bool announces = true;
	bool syncs = true;
	// IEEE 802.1AS sends a new grandmaster's Announce at once, not at the next interval
	void change_grandmaster(const Grandmaster &next)
	{
		gm = next;
		announce(bench.now());
	}
	// 32 Pdelay_Req back to back, once in every 200 ms at a random time of them
	void flood(Ps from)
	{
		constexpr Ps kSlot = 200 * kMs;
		const Ps burst = from + random(kSlot - 100 * kUs);
		bench.at(burst, [this, burst] {
			for (unsigned k = 0; k < 32; k++)
				request(burst, flood_seq_++);
		});
		bench.at(from + kSlot, [this, from] { flood(from + kSlot); });
	}

	Bench bench;
	Record record;
	static constexpr uint64_t kPeerId = 0x02AABBFFFE000001;

private:
	// ---- the peer's messages ----
	// `what` runs once an interval, first at a random part of it after the start, and each time up to 10 us late
	void every(Ps interval, std::function<void(Ps)> what)
	{
		repeat(settings_.start + random(interval), interval, std::move(what));
	}
	void repeat(Ps due, Ps interval, std::function<void(Ps)> what)
	{
		const Ps t = due + random(10 * kUs);
		bench.at(t, [this, t, due, interval, what] {
			what(t);
			repeat(due + interval, interval, what);
		});
	}
	Ps random(Ps below) { return Ps(random_() % uint64_t(below)); }

	// Puts a frame on the link and returns when it leaves. A microsecond of notice lets a link with a negative delay
	// deliver in time.
	Ps send(Ps wanted, Bytes frame, std::function<void(Ps)> arrives = {})
	{
		const Ps leaves = std::max(wanted + kUs, free_at_);
		free_at_ = leaves + Ps(std::max<size_t>(frame.size(), 60) + 24) * kEthPeriod;
		const Ps in = leaves + settings_.link_delay;
		bench.at(in, [this, in, frame = std::move(frame), arrives] {
			if (!bench.link())
				return;
			if (arrives)
				arrives(in);
			bench.receive(frame);
		});
		return leaves;
	}
	void sync(Ps t)
	{
		if (!syncs || !bench.link())
			return;
		const uint16_t seq = ++sync_seq_;
		const Ps left = send(t, frames_.sync(seq));
		send(left + 100 * kUs, frames_.follow_up(seq, gm, gm.clock.at(left), local_.rate()));
	}
	void announce(Ps t)
	{
		if (announces)
			send(t, frames_.announce(++announce_seq_, gm));
	}
	void ask_delay(Ps t)
	{
		asked_seq_ = uint16_t(asked_seq_ + 1) & 0x7FFF;
		asked_at_ = local_.at(request(t, asked_seq_));
	}
	Ps request(Ps t, uint16_t seq)
	{
		return send(t, frames_.pdelay_req(seq), [this, seq](Ps in) {
			record.requests[seq] = {in, bench.phc(in)};
		});
	}

	// ---- the plane's frames ----
	void plane_sent(Bytes frame, Ps leaves)
	{
		bench.at(leaves, [this, frame, leaves] { judge(frame, leaves, bench.phc(leaves)); });
		const Ps in = leaves + settings_.link_delay;
		bench.at(std::max(in, bench.now()), [this, frame = std::move(frame), in] {
			if (bench.link())
				peer_received(frame, in);
		});
	}
	// the record's part: `phc` is the PHC when the frame left
	void judge(const Bytes &f, Ps left, Real phc)
	{
		const uint16_t seq = sequence_of(f);
		const Real stamp = f.size() >= kBody + 10 ? Real(get_time(f, kBody)) : 0;
		switch (type_of(f)) {
		case kPdelayResp: {
			auto r = record.requests.find(seq);
			if (r == record.requests.end())
				break;
			r->second.answered = true;
			record.turnaround.add(double(left - r->second.arrived) / kUs);
			record.ingress_error.add(double(stamp - r->second.phc));
			response_phc_[seq] = phc;
			break;
		}
		case kPdelayRespFollowUp:
			if (response_phc_.count(seq))
				record.egress_error.add(double(stamp - response_phc_[seq]));
			break;
		case kSync:
			record.syncs.push_back(left);
			sync_phc_ = phc;
			break;
		case kFollowUp:
			record.sync_to_follow_up.add(double(left - record.syncs.back()) / kUs);
			record.egress_error.add(double(stamp - sync_phc_));
			break;
		}
	}
	// the peer's part
	void peer_received(const Bytes &f, Ps in)
	{
		const Real received = local_.at(in);
		const uint16_t seq = sequence_of(f);
		switch (type_of(f)) {
		case kPdelayReq: {
			const Ps left = send(in + 20 * kUs + random(8 * kUs), frames_.pdelay_resp(f, received));
			send(left + 50 * kUs, frames_.pdelay_resp_follow_up(f, local_.at(left)));
			break;
		}
		case kPdelayResp:
			if (seq == asked_seq_) {
				answer_in_ = received;
				request_received_ = Real(get_time(f, kBody));
			}
			break;
		case kPdelayRespFollowUp:
			if (seq == asked_seq_)
				delay_ = ((answer_in_ - asked_at_) - (Real(get_time(f, kBody)) - request_received_)) / 2;
			break;
		case kSync:
			sync_in_ = received;
			sync_in_seq_ = seq;
			break;
		case kFollowUp:
			if (!settings_.master && seq == sync_in_seq_)
				servo_.pair(in, sync_in_ - Real(get_time(f, kBody)) - delay_, local_);
			break;
		}
	}

	// ---- the record ----
	void sample(Ps t)
	{
		bench.at(t, [this, t] {
			const Real phc = bench.phc(t);
			record.offset.push_back({t, double(settings_.master ? phc - gm.clock.at(t) : local_.at(t) - phc)});
			const double delay = double(int32_t(bench.dut().pdelay_ns_o));
			record.pdelay.push_back({t, delay - double(settings_.link_delay) / kNs});
			sample(t + kMs);
		});
	}
	void watch()
	{
		const Vtb_gptp_ab &d = bench.dut();
		if (d.phc_step_o)
			record.steps.push_back(bench.now());
		if (int32_t(d.phc_adj_o) != rate_seen_) {
			rate_seen_ = int32_t(d.phc_adj_o);
			record.rate.push_back({bench.now(), double(bench.rate_ppm())});
		}
		if (d.gm_id_o != gm_seen_ || d.flags_o != flags_seen_ || d.tu_o != tu_seen_) {
			gm_seen_ = d.gm_id_o;
			flags_seen_ = d.flags_o;
			tu_seen_ = d.tu_o;
			record.published.push_back(
				{bench.now(), gm_seen_, bool(flags_seen_ >> 1 & 1), bool(flags_seen_ >> 2 & 1), tu_seen_});
		}
	}

	PeerSettings settings_;
	Clock local_;                // the peer's own oscillator; its servo trims it when it is the slave
	std::mt19937_64 random_;
	PeerFrames frames_{kPeerId};
	PeerServo servo_;
	Ps free_at_ = 0;             // the link is free for the peer's next frame
	uint16_t sync_seq_ = 0;
	uint16_t announce_seq_ = 0;
	uint16_t asked_seq_ = 0;
	uint16_t flood_seq_ = 0x8000;
	// the peer's own Pdelay exchange, in its own time, and its last Sync
	Real asked_at_ = 0;
	Real answer_in_ = 0;
	Real request_received_ = 0;
	Real delay_ = 0;
	Real sync_in_ = 0;
	uint16_t sync_in_seq_ = 0;
	// the PHC at the plane's last departures
	std::map<uint16_t, Real> response_phc_;
	Real sync_phc_ = 0;
	// the plane's state at the last clock
	uint64_t gm_seen_ = 0;
	uint32_t flags_seen_ = 0;
	int32_t rate_seen_ = 0;
	bool tu_seen_ = false;
};
