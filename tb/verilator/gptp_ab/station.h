// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// station.h - the peer at work on the bench. It takes the messages as a neighbour of the plane does, and tells the
// judge what arrives and what leaves.
#pragma once

#include <random>

#include "judge.h"

constexpr unsigned kBurst = 32;  // Pdelay_Req of the flood, back to back: they arrive within 31 times 672 ns

struct PeerSettings {
	bool master = true;  // priority1 100 and Sync; or priority1 250 and a servo that follows the plane
	Real ppm = 40;       // the peer's oscillator against the plane's
	Ps link_delay = 300 * kNs;
	uint64_t seed = 1;   // the phases of its messages, and the jitter of each
	Ps start = 100 * kMs; // the link comes up
	Ps answer_time = 20 * kUs;  // from a Pdelay_Req to its answer: the minimum before jitter, notice, repeats and queueing
};

class Station
{
public:
	Station(const WireSettings &wire, const PeerSettings &peer)
	    : bench(wire), settings_(peer), oscillator_(peer.master ? 1e12L : 0, peer.ppm), local_(oscillator_),
	      random_(peer.seed), answer_random_(peer.seed + 1000)
	{
		gm.id = kPeer.clock;
		gm.priority1 = peer.master ? 100 : 250;
		gm.clock = oscillator_;
		bench.on_launch = [this](Bytes f, Ps leaves) { plane_sent(std::move(f), leaves); };
		bench.on_clock = [this] {
			plane.watch();
			judge.state(plane.published());
			judge.clock(bench.now(), double(bench.rate_ppm()), bench.dut().phc_step_o);
		};
		plane.on_stamp = [this](const Stamp &s) { judge.stamp(s, bench.now()); };
		plane.on_drop = [this](const Bytes &f) { judge.drop(f); };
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
	// The whole former answer comes before every second answer, and the former Follow_Up within each answer. A Sync has
	// the former Follow_Up before its own, every second time. Not the whole answer before each: a Pdelay_Resp with
	// another sequenceId ends the exchange, a Follow_Up with another one does not (802.1AS-2011 Figure 11-8).
	bool repeats = false;
	// IEEE 802.1AS sends a new grandmaster's Announce at once, not at the next interval
	void change_grandmaster(const Grandmaster &next)
	{
		gm = next;
		announce(bench.now());
	}
	// kBurst Pdelay_Req back to back, once in every 200 ms at a random time of them. No 802.1AS port does this: it is a
	// load. They are of the peer's one sequence, like its others (11.3.8).
	void flood(Ps from)
	{
		constexpr Ps kSlot = 200 * kMs;
		const Ps burst = from + random(kSlot - 100 * kUs);
		bench.at(burst, [this, burst] {
			for (unsigned k = 0; k < kBurst; k++)
				ask_delay(burst);
		});
		bench.at(from + kSlot, [this, from] { flood(from + kSlot); });
	}

	Bench bench;
	Plane plane{bench};
	Judge judge;

private:
	// a Pdelay_Req of the peer: t1 to t4 of equation (11-5), t3 comes last
	struct Asked {
		Real t1 = 0;
		Real t2 = 0;
		Real t4 = 0;
		std::optional<PortIdentity> answered_by = std::nullopt;
	};
	struct SyncIn {
		PortIdentity from;
		uint16_t sequence;
		Real received;
		Real correction;
	};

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
	Ps send(Ps wanted, Bytes frame)
	{
		const Ps leaves = std::max(wanted + kUs, free_at_);
		free_at_ = leaves + Ps(std::max<size_t>(frame.size(), 60) + 24) * kEthPeriod;
		const Ps in = leaves + settings_.link_delay;
		bench.at(in, [this, in, frame = std::move(frame)] {
			if (!bench.link())
				return;
			judge.arrived(frame, in, bench.phc(in));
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
		if (repeats && seq % 2)
			send(left + 50 * kUs, former_follow_up_);
		former_follow_up_ = frames_.follow_up(seq, gm, gm.clock.at(left), oscillator_.rate());
		send(left + 100 * kUs, former_follow_up_);
	}
	void announce(Ps t)
	{
		if (announces)
			send(t, frames_.announce(++announce_seq_, gm));
	}
	void answer(const Bytes &request, Real received, Ps t)
	{
		const bool before = sequence_of(request) % 2;
		if (repeats && before) {
			send(t, former_answer_[0]);
			send(t + 50 * kUs, former_answer_[1]);
			t += 500 * kUs;
		}
		former_answer_[0] = frames_.pdelay_resp(request, received);
		const Ps left = send(t, former_answer_[0]);
		if (repeats)
			send(left + 25 * kUs, former_answer_[1]);
		former_answer_[1] = frames_.pdelay_resp_follow_up(request, oscillator_.at(left));
		send(left + 50 * kUs, former_answer_[1]);
	}
	void ask_delay(Ps t)
	{
		const uint16_t seq = ++asked_seq_;
		const Ps left = send(t, frames_.pdelay_req(seq));
		asked_[seq].t1 = oscillator_.at(left);
	}

	// ---- the plane's frames ----
	void plane_sent(Bytes frame, Ps leaves)
	{
		if (!whole(frame)) {
			bench.at(leaves, [this, frame = std::move(frame), leaves] { judge.malformed(frame, leaves); });
			return;
		}
		bench.at(leaves, [this, frame, leaves] { judge.left(frame, leaves, bench.phc(leaves)); });
		const Ps in = leaves + settings_.link_delay;
		bench.at(std::max(in, bench.now()), [this, frame = std::move(frame), in] {
			if (bench.link())
				peer_received(frame, in);
		});
	}
	// It takes each answer and each Sync once, and only with a Follow_Up of its own.
	void peer_received(const Bytes &f, Ps in)
	{
		const uint16_t seq = sequence_of(f);
		const PortIdentity from = port_at(f, kSourcePort);
		switch (type_of(f)) {
		case kPdelayReq: {
			// from a row of random numbers of its own: the peer's other times do not depend on how often it is asked
			const Ps t = in + settings_.answer_time + Ps(answer_random_() % uint64_t(8 * kUs));
			bench.at(t, [this, f, received = oscillator_.at(in), t] { answer(f, received, t); });
			break;
		}
		case kPdelayResp:
		case kPdelayRespFollowUp: {
			const auto a = asked_.find(seq);
			if (a == asked_.end() || !(port_at(f, kRequestingPort) == kPeer))
				break;
			if (type_of(f) == kPdelayResp && !a->second.answered_by) {
				a->second.answered_by = from;
				a->second.t2 = time_of(f);
				a->second.t4 = oscillator_.at(in);
			} else if (type_of(f) == kPdelayRespFollowUp && a->second.answered_by && *a->second.answered_by == from) {
				measure_delay(a->second, time_of(f));
				asked_.erase(a);
			}
			break;
		}
		case kSync:
			sync_in_ = SyncIn{from, seq, local_.at(in), correction_of(f)};
			break;
		case kFollowUp:
			if (settings_.master || !sync_in_ || !(sync_in_->from == from) || sync_in_->sequence != seq)
				break;
			servo_.pair(in, sync_in_->received - (time_of(f) + sync_in_->correction) - delay_, local_);
			sync_in_.reset();
			break;
		}
	}
	// IEEE 802.1AS-2011 11.2.15.2.3 and equation (11-5). The rate ratio is taken over at least 0.9 s, a Pdelay interval
	// of Milan v1.2 Table 4.1, so stamps 20 ns off keep it within the 0.1 ppm of B.2.4.
	void measure_delay(const Asked &a, Real t3)
	{
		if (!base_)
			base_ = {t3, a.t4};
		else if (a.t4 - base_->second >= 0.9e9L) {
			rate_ratio_ = (t3 - base_->first) / (a.t4 - base_->second);
			base_ = {t3, a.t4};
		}
		delay_ = (rate_ratio_ * (a.t4 - a.t1) - (t3 - a.t2)) / 2;
	}

	void sample(Ps t)
	{
		bench.at(t, [this, t] {
			const Real phc = bench.phc(t);
			const Real offset = settings_.master ? phc - gm.clock.at(t) : local_.at(t) - phc;
			judge.record.offset.push_back({t, double(offset)});
			judge.record.pdelay.push_back({t, plane.delay_ns() - double(settings_.link_delay) / kNs});
			sample(t + kMs);
		});
	}

	PeerSettings settings_;
	Clock oscillator_;           // the peer's own; its Pdelay runs in this time, as 802.1AS has it
	Clock local_;                // the same, kept to the plane's time by the servo when the peer is the slave
	std::mt19937_64 random_;
	std::mt19937_64 answer_random_;
	PeerFrames frames_{kPeer};
	PeerServo servo_;
	Bytes former_follow_up_;     // what `repeats` sends once more
	Bytes former_answer_[2];
	Ps free_at_ = 0;             // the link is free for the peer's next frame
	uint16_t sync_seq_ = 0;
	uint16_t announce_seq_ = 0;
	uint16_t asked_seq_ = 0;
	std::map<uint16_t, Asked> asked_;
	std::optional<SyncIn> sync_in_;
	std::optional<std::pair<Real, Real>> base_;  // t3 and t4 from which the rate ratio is taken
	Real rate_ratio_ = 1;
	Real delay_ = 0;
};
