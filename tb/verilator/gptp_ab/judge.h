// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// judge.h - the record of what an implementation of gPTP did, against the wire and the PHC.
//
// It knows the implementation by its frames and by plane.h only. Each stamp is compared with the PHC at the instant
// that it names: of a frame that arrived and of a Pdelay_Req that left where the implementation takes it, of a
// Pdelay_Resp and a Sync that left in the Follow_Up that tells it.
#pragma once

#include <algorithm>
#include <map>
#include <optional>
#include <vector>

#include "plane.h"

constexpr PortIdentity kPeer{0x02AABBFFFE000001, 1};
constexpr PortIdentity kPlane{0x02A1B2FFFEC3D4E5, 1};  // of the MAC address in the plane's microcode

// How long a message may be waited for. What is still open at the run's end and younger than this is not judged.
constexpr Ps kAnswerWait = 15 * kMs;        // Pdelay_Resp: Milan v1.2 4.2.6.2.6
constexpr Ps kFollowUpWait = 187500 * kUs;  // Follow_Up of a Sync: a slave waits no longer (Milan v1.2 Table 4.2)
constexpr Ps kPdelayWait = kSec;            // Pdelay_Resp_Follow_Up: the peer's interval (802.1AS-2011 Figure 11-8)
// So long after it gave up the role of grandmaster a Sync or an Announce of it may still be on its way: our own choice.
constexpr Ps kRoleGrace = 10 * kMs;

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
struct Sample {
	Ps t;
	double v;
};

// ---- the messages ---------------------------------------------------------------------------------------------------
// Each is known by its port identity, its type and its sequenceId (IEEE 802.1AS-2011 11.3.8, 11.4.2.6). A Pdelay_Req
// has one Pdelay_Resp, and each Pdelay_Resp and each Sync has one Follow_Up of its own.
struct Departure {
	Ps left;
	Real phc;
	Real correction = 0;  // of a Sync; it adds to its Follow_Up's (11.4.4.2.1)
	Ps told = -1;         // when its Follow_Up left; of a Pdelay_Req, when the implementation had its stamp
	bool cancelled = false;  // the link was lost while that was open: it is owed no more, and it was not seen
};
struct Arrival {
	Ps at;
	Real phc;
	bool stamped = false;
	bool dropped = false;
	bool cancelled = false;  // the link was lost while its answer or its stamp was open
	std::optional<Departure> answer = std::nullopt;  // of a Pdelay_Req
};
// missing: owed, or a number that was left out; double; foreign: nothing asked for it, or it is a grandmaster's and the
// implementation is none; malformed: not whole; unstamped: it has no valid time
struct Fault {
	const char *what;
	unsigned type;
	uint16_t sequence;
	Ps t;
};
// A clock of the implementation as its own stamps show it, against the bench's time.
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
	std::vector<Sample> pdelay;  // the published link delay less the true one, ns
	std::vector<Sample> rate{{0, 0}};  // of the PHC, ppm, at each change
	std::vector<Ps> steps;       // of the PHC: the edges at which it takes them
	std::map<std::pair<unsigned, uint16_t>, Arrival> arrivals;  // the peer's messages, by type and sequence
	std::map<uint16_t, Departure> requests;  // the implementation's Pdelay_Req
	std::map<uint16_t, Departure> syncs;
	// when each of its messages left that it owes by time, by type, in that order: a sequenceId may wrap
	std::map<unsigned, std::vector<Ps>> sent;
	std::vector<Fault> faults;
	unsigned excused = 0;        // answers without a Follow_Up, across a step of the PHC
	unsigned drops = 0;
	unsigned dropped_others = 0; // drops that hit no request, or one that was answered
	unsigned stamps_lost = 0;    // stamps that are not valid
	Spread turnaround;           // Pdelay_Req in to Pdelay_Resp out, us
	Spread arrival_error;        // the stamps of all frames of the peer, ns
	Spread ingress_error;        // the stamps of the requests, in the answers, ns
	Spread egress_error;         // the stamps of the answers and of Sync, in their Follow_Up, ns
	Spread request_error;        // the stamps of the Pdelay_Req that left, ns
	Spread sync_to_follow_up;    // us
	Spread sync_rate;            // cumulativeScaledRateOffset of the Follow_Up, ppm
	Seen local_clock;            // the clock in the answers
	Seen master_clock;           // the time that the Sync carries
};

class Judge
{
public:
	Record record;

	// ---- the wire; `phc` is the PHC at that instant ----
	void arrived(const Bytes &f, Ps at, Real phc) { record.arrivals[{type_of(f), sequence_of(f)}] = {at, phc}; }
	// a frame that is not whole (peer.h) is judged by no field of it, and gives no credit
	void malformed(const Bytes &f, Ps left)
	{
		const bool named = f.size() >= kSequence + 2;
		fault("malformed", f.size() > kType ? type_of(f) : 0xF, named ? sequence_of(f) : 0, left);
	}
	void left(const Bytes &f, Ps left, Real phc)
	{
		const unsigned type = type_of(f);
		const uint16_t seq = sequence_of(f);
		const bool ours = port_at(f, kSourcePort) == kPlane;
		switch (type) {
		case kPdelayReq:
			if (!ours || !record.requests.emplace(seq, Departure{left, phc}).second)
				return fault(ours ? "double" : "foreign", type, seq, left);
			return originated(type, seq, left);
		case kAnnounce:  // it announces itself: there is no other clock behind it
			if (!ours || !leads(left) || get_be(f, kGrandmaster, 8) != kPlane.clock)
				return fault("foreign", type, seq, left);
			return originated(type, seq, left);
		case kPdelayResp:
		case kPdelayRespFollowUp: {
			const auto r = record.arrivals.find({kPdelayReq, seq});
			if (!ours || r == record.arrivals.end() || !(port_at(f, kRequestingPort) == kPeer))
				return fault("foreign", type, seq, left);
			Arrival &request = r->second;
			if (type == kPdelayRespFollowUp) {
				if (tells(request.answer ? &*request.answer : nullptr, f, left))
					record.local_clock.stamp(request.answer->left, time_of(f));
				return;
			}
			if (request.answer)
				return fault("double", type, seq, left);
			request.answer = Departure{left, phc};
			record.turnaround.add(double(left - request.at) / kUs);
			record.ingress_error.add(double(time_of(f) - request.phc));
			return;
		}
		case kSync:
			if (!ours || !leads(left))
				return fault("foreign", type, seq, left);
			if (!record.syncs.emplace(seq, Departure{left, phc, correction_of(f)}).second)
				return fault("double", type, seq, left);
			return originated(type, seq, left);
		case kFollowUp: {
			const auto s = record.syncs.find(seq);
			if (!tells(ours && s != record.syncs.end() ? &s->second : nullptr, f, left))
				return;
			record.sync_to_follow_up.add(double(left - s->second.left) / kUs);
			record.sync_rate.add(double(int32_t(get_be(f, kRateOffset, 4))) * 0x1p-41 * 1e6);
			record.master_clock.stamp(s->second.left, time_of(f) + s->second.correction);
			return;
		}
		}
	}

	// ---- what the implementation says ----
	void stamp(const Stamp &s, Ps now)
	{
		record.stamps_lost += !s.valid;
		if (!s.valid || (s.sent && s.type != kPdelayReq))  // the others are told in a Follow_Up, and judged there
			return;
		if (s.sent) {
			const auto r = record.requests.find(s.sequence);
			if (r == record.requests.end() || r->second.told >= 0)
				return fault(r == record.requests.end() ? "foreign" : "double", s.type, s.sequence, now);
			r->second.told = now;
			record.request_error.add(double(s.ns - r->second.phc));
			return;
		}
		const auto a = record.arrivals.find({s.type, s.sequence});
		if (a == record.arrivals.end() || a->second.stamped)
			return fault(a == record.arrivals.end() ? "foreign" : "double", s.type, s.sequence, now);
		a->second.stamped = true;
		record.arrival_error.add(double(s.ns - a->second.phc));
	}
	void drop(const Bytes &f)
	{
		record.drops++;
		const auto a = f.empty() ? record.arrivals.end() : record.arrivals.find({type_of(f), sequence_of(f)});
		if (a == record.arrivals.end() || a->first.first != kPdelayReq || a->second.dropped)
			record.dropped_others++;
		if (a != record.arrivals.end())
			a->second.dropped = true;
	}
	void state(const Published &now)
	{
		if (now.same(record.published.back()))
			return;
		if (record.published.back().grandmaster)
			led_until_ = now.t;
		record.published.push_back(now);
	}
	// `stepped`: the PHC took a step at this edge, not that it was told to
	void clock(Ps now, double rate_ppm, bool stepped)
	{
		if (rate_ppm != record.rate.back().v)
			record.rate.push_back({now, rate_ppm});
		if (stepped)
			record.steps.push_back(now);
	}

	// The link is lost: what could still come over it, or be told of it, is owed no more. What was late already stays so,
	// and nothing counts as done for it.
	void link_lost(Ps now)
	{
		const auto forgive = [now](Departure &d, Ps wait) {
			if (d.told < 0 && now - d.left <= wait)
				d.cancelled = true;
		};
		for (auto &[key, arrival] : record.arrivals) {
			if (arrival.answer)
				forgive(*arrival.answer, kPdelayWait);
			else if (now - arrival.at <= kAnswerWait)
				arrival.cancelled = true;
		}
		for (auto &[seq, sync] : record.syncs)
			forgive(sync, kFollowUpWait);
		for (auto &[seq, request] : record.requests)
			forgive(request, kAnswerWait);
	}
	// The end of the run: what is open for longer than it may be is a fault.
	void close(Ps end)
	{
		const auto told = [&](const char *what, unsigned type, uint16_t seq, const Departure &d, Ps wait) {
			if (d.told < 0 && d.cancelled)
				return;
			if ((d.told < 0 ? end : d.told) - d.left > wait)
				fault(what, type, seq, d.left);
		};
		// An answer has no Follow_Up if the PHC stepped between its two times, which would then be wrong by the step: one
		// lost response for the partner (802.1AS-2011 11.2.15.3). At the instant of the edge that takes the step the PHC is
		// still the old one (Bench::phc), for the arrival and for the departure. Each step excuses one answer, as a partner
		// has one request open at a time.
		std::vector<Ps> steps = record.steps;
		const auto excused = [&](const Arrival &request) {
			const auto step = std::find_if(steps.begin(), steps.end(), [&request](Ps t) {
				return request.at <= t && t < request.answer->left;
			});
			if (request.answer->told >= 0 || step == steps.end())
				return false;
			steps.erase(step);
			record.excused++;
			return true;
		};
		for (const auto &[key, arrival] : record.arrivals) {
			const auto [type, seq] = key;
			const bool open = !arrival.dropped && !arrival.cancelled && end - arrival.at > kAnswerWait;
			if (open && !arrival.stamped && type < kFollowUp)
				fault("unstamped", type, seq, arrival.at);
			if (type != kPdelayReq)
				continue;
			if (!arrival.answer) {
				if (open)
					fault("missing", kPdelayResp, seq, arrival.at);
			} else if (!excused(arrival)) {
				told("missing", kPdelayRespFollowUp, seq, *arrival.answer, kPdelayWait);
			}
			record.dropped_others += arrival.answer && arrival.dropped;
		}
		for (const auto &[seq, sync] : record.syncs)
			told("missing", kFollowUp, seq, sync, kFollowUpWait);
		for (const auto &[seq, request] : record.requests)
			told("unstamped", kPdelayReq, seq, request, kAnswerWait);
	}

private:
	void fault(const char *what, unsigned type, uint16_t seq, Ps t) { record.faults.push_back({what, type, seq, t}); }
	// Is it the grandmaster, or was it a moment ago? Sync and Announce are a grandmaster's here.
	bool leads(Ps t) const
	{
		return record.published.back().grandmaster || (led_until_ >= 0 && t - led_until_ <= kRoleGrace);
	}
	// A message that nothing asked for: its number is one more than that of the last one of its type (11.3.8, 10.4.7),
	// and the first one may have any.
	void originated(unsigned type, uint16_t seq, Ps left)
	{
		const auto [last, is_first] = last_number_.try_emplace(type, seq);
		if (const uint16_t due = uint16_t(last->second + 1); !is_first && seq != due)
			fault("missing", type, due, left);
		last->second = seq;
		record.sent[type].push_back(left);
	}
	// `f` tells when `event` left: true if it is the first to do so
	bool tells(Departure *event, const Bytes &f, Ps left)
	{
		if (!event || event->told >= 0) {
			fault(event ? "double" : "foreign", type_of(f), sequence_of(f), left);
			return false;
		}
		event->told = left;
		record.egress_error.add(double(time_of(f) + event->correction - event->phc));
		return true;
	}
	std::map<unsigned, uint16_t> last_number_;
	Ps led_until_ = -1;
};
