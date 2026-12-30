// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// station.h - the peer at work on the bench, and the record of what the plane did.
//
// The offset is read from outside: the PHC against the peer's clock at one instant. The stamps of the plane are
// compared with the PHC at the instant that they name: those of all arrivals, and those of the departures that the
// plane tells in a Follow_Up. Its stamp of its own Pdelay_Req is worked out from the delay that it publishes.
#pragma once

#include <algorithm>
#include <map>
#include <optional>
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
	bool same(const Published &o) const
	{
		return gm == o.gm && grandmaster == o.grandmaster && as_capable == o.as_capable && tu == o.tu;
	}
};
struct Sample {
	Ps t;
	double v;
};

// ---- what the plane owes -------------------------------------------------------------------------------------------
// Each message of the plane is known by its port identity, its type and its sequenceId (IEEE 802.1AS-2011 11.3.8,
// 11.4.2.6). A Pdelay_Req has one Pdelay_Resp, and each Pdelay_Resp and each Sync has one Follow_Up of its own.
struct Departure {
	Ps left;
	Real phc;
	Real correction;  // of a Sync; it adds to its Follow_Up's (11.4.4.2.1)
	bool followed = false;
};
struct Request {
	Ps arrived;
	Real phc;
	bool dropped = false;  // the plane counted it as dropped
	std::optional<Departure> answer = std::nullopt;
};
// a message of the plane that is missing, double or foreign: one that nothing asked for
struct Fault {
	const char *what;
	unsigned type;
	uint16_t sequence;
	Ps t;
};
// A clock of the plane as its own stamps show it, against the bench's time.
struct Seen {
	Ps first = -1;
	Ps last = -1;
	Real from = 0;
	Real to = 0;
	void stamp(Ps t, Real time)
	{
		if (first < 0) {
			first = t;
			from = time;
		}
		last = t;
		to = time;
	}
	Real rate() const { return last - first >= kSec ? (to - from) * kNs / Real(last - first) : NAN; }
};

struct Record {
	std::vector<Published> published{{}};
	std::vector<Sample> offset;  // the slave's clock less the master's, ns, each millisecond
	std::vector<Sample> pdelay;  // the plane's published link delay less the true one, ns
	std::vector<Sample> rate;    // of the PHC, ppm, at each change
	std::vector<Ps> steps;       // of the PHC
	std::map<uint16_t, Request> requests;
	std::map<uint16_t, Departure> syncs;
	std::vector<Fault> faults;
	unsigned dropped_others = 0; // drops that hit no request, or one that was answered
	Spread turnaround;           // Pdelay_Req in to Pdelay_Resp out, us
	Spread arrival_error;        // the plane's stamps of all frames of the peer, ns
	Spread ingress_error;        // the plane's stamps of the requests, in its answers, ns
	Spread egress_error;         // the plane's stamps of its answers and Sync, in their Follow_Up, ns
	Spread request_error;        // the plane's stamps of its own Pdelay_Req, ns
	Spread sync_to_follow_up;    // us
	Spread sync_rate;            // cumulativeScaledRateOffset of the plane's Follow_Up, ppm
	Seen local_clock;            // the plane's clock in its answers
	Seen master_clock;           // the time that its Sync carries
};

class Station
{
public:
	Station(const WireSettings &wire, const PeerSettings &peer)
	    : bench(wire), settings_(peer), oscillator_(peer.master ? 1e12L : 0, peer.ppm), local_(oscillator_),
	      random_(peer.seed)
	{
		gm.id = kPeer.clock;
		gm.priority1 = peer.master ? 100 : 250;
		gm.clock = oscillator_;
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
	// 32 Pdelay_Req back to back, once in every 200 ms at a random time of them. No 802.1AS port does this: it is a
	// load. They are of the peer's one sequence, like its others (11.3.8).
	void flood(Ps from)
	{
		constexpr Ps kSlot = 200 * kMs;
		const Ps burst = from + random(kSlot - 100 * kUs);
		bench.at(burst, [this, burst] {
			for (unsigned k = 0; k < 32; k++)
				ask_delay(burst);
		});
		bench.at(from + kSlot, [this, from] { flood(from + kSlot); });
	}

	// The end of the run: what is still owed then is missing. The last 10 ms do not count, the time that B.2.3 gives an
	// answer; for a Follow_Up the same 10 ms are this bench's own.
	void close(Ps end)
	{
		const Ps due = end - 10 * kMs;
		const auto follow_up = [&](unsigned type, uint16_t seq, const Departure &d) {
			if (!d.followed && d.left < due)
				record.faults.push_back({"missing", type, seq, d.left});
		};
		for (const auto &[seq, request] : record.requests) {
			if (request.answer)
				follow_up(kPdelayRespFollowUp, seq, *request.answer);
			else if (!request.dropped && request.arrived < due)
				record.faults.push_back({"missing", kPdelayResp, seq, request.arrived});
			record.dropped_others += request.answer && request.dropped;
		}
		for (const auto &[seq, sync] : record.syncs)
			follow_up(kFollowUp, seq, sync);
	}

	Bench bench;
	Record record;
	static constexpr PortIdentity kPeer{0x02AABBFFFE000001, 1};
	static constexpr PortIdentity kPlane{0x02A1B2FFFEC3D4E5, 1};  // of the MAC address in its microcode

private:
	// a Pdelay_Req of the peer: t1 to t4 of equation (11-5), t3 comes last
	struct Asked {
		Real t1 = 0;
		Real t2 = 0;
		Real t4 = 0;
		std::optional<PortIdentity> answered_by = std::nullopt;
	};
	// a Pdelay_Req of the plane: the PHC when it left, and the plane's stamp of the answer
	struct PlaneAsked {
		Real phc = 0;
		Real t4 = 0;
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
			bench.receive(frame, in);
		});
		return leaves;
	}
	void sync(Ps t)
	{
		if (!syncs || !bench.link())
			return;
		const uint16_t seq = ++sync_seq_;
		const Ps left = send(t, frames_.sync(seq));
		send(left + 100 * kUs, frames_.follow_up(seq, gm, gm.clock.at(left), oscillator_.rate()));
	}
	void announce(Ps t)
	{
		if (announces)
			send(t, frames_.announce(++announce_seq_, gm));
	}
	void ask_delay(Ps t)
	{
		const uint16_t seq = ++asked_seq_;
		const Ps left = send(t, frames_.pdelay_req(seq), [this, seq](Ps in) {
			record.requests[seq] = {in, bench.phc(in)};
		});
		asked_[seq].t1 = oscillator_.at(left);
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
		const unsigned type = type_of(f);
		const uint16_t seq = sequence_of(f);
		const bool of_plane = port_at(f, kSourcePort) == kPlane;
		const auto fault = [&](const char *what) { record.faults.push_back({what, type, seq, left}); };
		switch (type) {
		case kPdelayReq:
			plane_asked_[seq].phc = phc;
			return;
		case kPdelayResp:
		case kPdelayRespFollowUp: {
			const auto r = record.requests.find(seq);
			if (!of_plane || r == record.requests.end() || !(port_at(f, kRequestingPort) == kPeer))
				return fault("foreign");
			Request &request = r->second;
			if (type == kPdelayRespFollowUp) {
				if (follow_up(request.answer ? &*request.answer : nullptr, f, fault))
					record.local_clock.stamp(request.answer->left, time_of(f));
				return;
			}
			if (request.answer)
				return fault("double");
			request.answer = Departure{left, phc, 0};
			record.turnaround.add(double(left - request.arrived) / kUs);
			record.ingress_error.add(double(time_of(f) - request.phc));
			return;
		}
		case kSync:
			if (!of_plane)
				fault("foreign");
			else if (!record.syncs.emplace(seq, Departure{left, phc, correction_of(f)}).second)
				fault("double");
			return;
		case kFollowUp: {
			const auto s = record.syncs.find(seq);
			if (!follow_up(of_plane && s != record.syncs.end() ? &s->second : nullptr, f, fault))
				return;
			record.sync_to_follow_up.add(double(left - s->second.left) / kUs);
			record.sync_rate.add(double(int32_t(get_be(f, 68, 4))) * 0x1p-41 * 1e6);
			record.master_clock.stamp(s->second.left, time_of(f) + s->second.correction);
			return;
		}
		}
	}
	// `f` tells when `event` left: true if it is the first to do so
	template <class Report> bool follow_up(Departure *event, const Bytes &f, Report fault)
	{
		if (!event || event->followed) {
			fault(event ? "double" : "foreign");
			return false;
		}
		event->followed = true;
		record.egress_error.add(double(time_of(f) + event->correction - event->phc));
		return true;
	}
	// The peer's part. It takes each answer and each Sync once, and only with a Follow_Up of its own.
	void peer_received(const Bytes &f, Ps in)
	{
		const uint16_t seq = sequence_of(f);
		const PortIdentity from = port_at(f, kSourcePort);
		switch (type_of(f)) {
		case kPdelayReq: {
			const Ps left = send(in + 20 * kUs + random(8 * kUs), frames_.pdelay_resp(f, oscillator_.at(in)));
			send(left + 50 * kUs, frames_.pdelay_resp_follow_up(f, oscillator_.at(left)),
			     [this, seq, turnaround = oscillator_.at(left) - oscillator_.at(in)](Ps arrived) {
				     bench.at(arrived + kMs, [this, seq, turnaround] { judge_request(seq, turnaround); });
			     });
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
	// The plane's t1 from its published delay D: equation (11-5) solved for it, with the peer's true t3 - t2, the
	// plane's t4 and the true rate ratio. D is cut to whole ns, so 2 D + 1 is right to 1 ns. The plane has no rate
	// ratio before its third exchange, and publishes no negative delay.
	void judge_request(uint16_t seq, Real turnaround)
	{
		const int32_t delay = int32_t(bench.dut().pdelay_ns_o);
		if (++plane_answered_ < 3 || delay <= 0)
			return;
		const PlaneAsked &a = plane_asked_[seq];
		const Real ratio = oscillator_.rate() / (1 + bench.rate_ppm() * 1e-6L);
		record.request_error.add(double(a.t4 - (turnaround + 2 * Real(delay) + 1) / ratio - a.phc));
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
		if (d.arrival_v_o) {
			const Arrival &a = bench.last_received();
			record.arrival_error.add(double(Real(d.arrival_ns_o) - a.phc));
			if (type_of(a.frame) == kPdelayResp)
				plane_asked_[sequence_of(a.frame)].t4 = Real(d.arrival_ns_o);
			unread_.push_back(a.frame);
		}
		if (d.parse_v_o && !unread_.empty()) {
			read_before_ = std::exchange(read_, std::move(unread_.front()));
			read_at_ = bench.now();
			unread_.pop_front();
		}
		// A frame takes the parser 60 clocks and more, and a drop is counted within 10 after its last octet: the next
		// frame may have begun by then. The tap's drops are of the frame that arrives.
		for (; tap_drops_ < d.tap_drop_o; tap_drops_++)
			dropped(bench.last_received().frame);
		for (const int drops = d.rx_drop_o + d.ev_drop_o; read_drops_ < drops; read_drops_++)
			dropped(bench.now() - read_at_ > 10 * kDpPeriod ? read_ : read_before_);
		if (d.phc_step_o)
			record.steps.push_back(bench.now());
		if (int32_t(d.phc_adj_o) != rate_seen_) {
			rate_seen_ = int32_t(d.phc_adj_o);
			record.rate.push_back({bench.now(), double(bench.rate_ppm())});
		}
		const Published now{bench.now(), d.gm_id_o, bool(d.flags_o >> 1 & 1), bool(d.flags_o >> 2 & 1), bool(d.tu_o)};
		if (!now.same(record.published.back()))
			record.published.push_back(now);
	}
	void dropped(const Bytes &f)
	{
		if (f.empty() || type_of(f) != kPdelayReq) {
			record.dropped_others++;
			return;
		}
		const auto r = record.requests.find(sequence_of(f));
		if (r != record.requests.end() && !r->second.dropped)
			r->second.dropped = true;
		else
			record.dropped_others++;
	}

	PeerSettings settings_;
	Clock oscillator_;           // the peer's own; its Pdelay runs in this time, as 802.1AS has it
	Clock local_;                // the same, kept to the plane's time by the servo when the peer is the slave
	std::mt19937_64 random_;
	PeerFrames frames_{kPeer};
	PeerServo servo_;
	Ps free_at_ = 0;             // the link is free for the peer's next frame
	uint16_t sync_seq_ = 0;
	uint16_t announce_seq_ = 0;
	uint16_t asked_seq_ = 0;
	std::map<uint16_t, Asked> asked_;
	std::optional<SyncIn> sync_in_;
	std::optional<std::pair<Real, Real>> base_;  // t3 and t4 from which the rate ratio is taken
	Real rate_ratio_ = 1;
	Real delay_ = 0;
	std::map<uint16_t, PlaneAsked> plane_asked_;
	unsigned plane_answered_ = 0;
	// the plane's state at the last clock
	int32_t rate_seen_ = 0;
	std::deque<Bytes> unread_;   // frames that have a stamp and wait for the plane's parser
	Bytes read_;                 // the frame that the parser reads, since when, and the one before it
	Ps read_at_ = 0;
	Bytes read_before_;
	int tap_drops_ = 0;
	int read_drops_ = 0;
};
