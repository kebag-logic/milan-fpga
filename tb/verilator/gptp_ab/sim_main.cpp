// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// sim_main.cpp - one run of the fabric gPTP plane against a modelled peer (#884), and its figures.
//
//   Vtb_gptp_ab_sim RUN [name=value ...]
//
// RUN is one of
//   slave     the peer is the grandmaster
//   master    the plane is the grandmaster, the peer follows it
//   better    a better grandmaster appears behind the peer, with another time and rate
//   silent    the grandmaster falls silent, and comes back after `quiet` seconds
//   nosync    only its Sync stops, for as long
//   linkdown  the link is down for 1 s
//
// The first line, "RUN ...", repeats the arguments, and the last one, "END seconds samples", says that the run came to
// its end. Between them each figure is one line, "FIGURE name value unit"; a figure that the run could not take has the
// value "none". "FAULT what message sequence time" names each message that is missing, double, foreign, malformed or
// unstamped (judge.h). Limits are figures.py's matter: the values are not rounded here. Times are in seconds from the
// event that the run is about.

#include <cinttypes>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>

#include "station.h"

namespace
{

struct Options {
	std::string run;
	WireSettings wire;
	PeerSettings peer;
	Ps length = 6 * kSec;    // of the last part of the run; slave and master have this one part, and the event's before it
	Ps quiet = 6 * kSec;     // how long the grandmaster is silent
	bool flood = false;      // bursts of 32 Pdelay_Req, from kEvent on
	bool repeats = false;    // former messages once more, from kEvent on
	Real residence = 0;      // ns; the peer's Sync comes from a grandmaster behind it and took so long
};
constexpr Ps kEvent = 6 * kSec;    // what the run is about happens so long after the link's start
constexpr Ps kSettled = 2 * kSec;  // the steady part begins so long after the lock
// tu may be 1 for so long after the last step, and that one may come with the lock: 9 quarters of a second in
// KL_ptp_clock_validity.sv, the first one cut short
constexpr Ps kCertain = 2250 * kMs;
constexpr double kLockNs = 100;

void figure(const std::string &name, double value, const char *unit)
{
	if (std::isfinite(value))
		std::printf("FIGURE %s %.12g %s\n", name.c_str(), value, unit);
	else
		std::printf("FIGURE %s none %s\n", name.c_str(), unit);
}
void figure(const std::string &name, const Spread &s, const char *unit)
{
	figure(name + ".least", s.n ? s.low : NAN, unit);
	figure(name + ".mean", s.mean(), unit);
	figure(name + ".most", s.n ? s.high : NAN, unit);
}

Spread between(const std::vector<Sample> &row, Ps from, Ps to)
{
	Spread s;
	for (const Sample &x : row)
		if (x.t >= from && x.t < to)
			s.add(x.v);
	return s;
}

// The instant from which the offset stays within 100 ns up to `to`; -1 if that is not at least the last second.
Ps lock_time(const std::vector<Sample> &offset, Ps from, Ps to)
{
	Ps lock = from;
	for (const Sample &x : offset)
		if (x.t >= from && x.t < to && std::fabs(x.v) > kLockNs)
			lock = x.t + kMs;
	return lock <= to - kSec ? lock : -1;
}
double seconds(Ps t, Ps since) { return t < 0 ? NAN : double(t - since) / double(kSec); }

// the first change of what is published, at or after `from`, that `is` accepts
template <class Is> Ps first(const Record &r, Ps from, Is is)
{
	for (const Published &p : r.published)
		if (p.t >= from && is(p))
			return p.t;
	return -1;
}
// Since when, from `from` on, `is` accepts what is published, without a break up to the run's end; -1 if it does not at
// the end.
template <class Is> Ps held(const Record &r, Ps from, Is is)
{
	Ps since = -1;
	for (const Published &p : r.published)
		since = !is(p) ? -1 : since < 0 ? std::max(p.t, from) : since;
	return since;
}
// what is published at `t`
Published at(const Record &r, Ps t)
{
	Published last{};
	for (const Published &p : r.published)
		if (p.t <= t)
			last = p;
	return last;
}

// The last instant at which asCapable is 1 while the link is down, from `lost` to `back`; -1 if it was not 1 before.
Ps last_capable(const Record &r, Ps lost, Ps back)
{
	bool capable = at(r, lost - 1).as_capable;
	Ps last = capable ? lost : -1;
	for (const Published &p : r.published) {
		if (p.t < lost || p.t >= back)
			continue;
		if (capable)
			last = p.t;
		capable = p.as_capable;
	}
	return capable ? back : last;
}

// When the plane had the last whole pair of Sync and Follow_Up before `t`; -1 if it had none.
Ps last_pair(const Record &r, Ps t)
{
	Ps last = -1;
	for (const auto &[key, told] : r.arrivals) {
		const auto sync = r.arrivals.find({kSync, key.second});
		if (key.first == kFollowUp && !told.dropped && told.at < t && sync != r.arrivals.end() && !sync->second.dropped)
			last = std::max(last, told.at);
	}
	return last;
}

// How often a burst of the flood arrived, whole and back to back.
unsigned bursts(const Record &r)
{
	std::vector<Ps> times;
	for (const auto &[key, arrival] : r.arrivals)
		if (key.first == kPdelayReq)
			times.push_back(arrival.at);
	std::sort(times.begin(), times.end());
	unsigned n = 0;
	for (size_t i = 0; i + kBurst <= times.size(); i++)
		if (times[i + kBurst - 1] - times[i] <= 25 * kUs) {
			n++;
			i += kBurst - 1;
		}
	return n;
}

// The first change to tu after `event`; -1 if it was 1 before, so that the event did not raise it.
Ps uncertain(const Record &r, Ps event)
{
	return at(r, event - 1).tu ? -1 : first(r, event, [](const Published &p) { return p.tu; });
}
// How long tu is 1 between `from` and `to`.
Ps uncertain_for(const Record &r, Ps from, Ps to)
{
	Ps sum = 0;
	for (size_t i = 0; i < r.published.size(); i++) {
		const Ps until = i + 1 < r.published.size() ? r.published[i + 1].t : to;
		if (r.published[i].tu)
			sum += std::max<Ps>(0, std::min(until, to) - std::max(r.published[i].t, from));
	}
	return sum;
}

unsigned identity_changes(const Record &r, Ps from, Ps to)
{
	unsigned n = 0;
	uint64_t last = at(r, from).gm;
	for (const Published &p : r.published)
		if (p.t > from && p.t < to && p.gm != last) {
			n++;
			last = p.gm;
		}
	return n;
}

// A message that the implementation owes by time, from `from` on: its intervals, and the longest time without one. That
// counts the wait for the first one and the time from the last one to the end, so a sender that stops is seen.
void owed_figures(const Record &r, const std::string &name, unsigned type, Ps from, Ps to)
{
	Spread interval, gap;
	const auto sent = r.sent.find(type);
	Ps last = from, before = -1;
	if (sent != r.sent.end())
		for (const Ps t : sent->second) {
			if (from < 0 || t < from || t >= to)
				continue;
			if (before >= 0)
				interval.add(double(t - before) / kMs);
			gap.add(double(t - last) / kMs);
			last = before = t;
		}
	if (from >= 0)
		gap.add(double(to - last) / kMs);
	figure(name + ".interval", interval, "ms");
	figure(name + ".gap", gap.n ? gap.high : NAN, "ms");
}

// ---- the figures that several runs share --------------------------------------------------------------------------
// The lock before the event, and the one after it. Who had none before has not come back to it.
void lock_figures(const Record &r, Ps start, Ps event, const char *name, Ps since, Ps to)
{
	const Ps before = lock_time(r.offset, start, event);
	figure("before.lock", seconds(before, start), "s");
	figure(name, before < 0 ? NAN : seconds(lock_time(r.offset, since, to), since), "s");
}
// Since when it names the right grandmaster and has the right role, up to the run's end. The offset does not show it: a
// clock that is left alone stays within 100 ns for seconds.
void role_figures(const Record &r, const std::string &when, Ps since, uint64_t gm)
{
	const bool leads = gm == kPlane.clock;
	figure(when + "identity", seconds(held(r, since, [&](const Published &p) { return p.gm == gm; }), since), "s");
	figure(when + "role", seconds(held(r, since, [&](const Published &p) { return p.grandmaster == leads; }), since), "s");
}
void steady_figures(const Record &r, Ps from, Ps to)  // an empty span if the run did not lock
{
	const Spread offset = between(r.offset, from, to);
	figure("offset.peak", offset.peak(), "ns");
	figure("offset.rms", offset.rms(), "ns");
	figure("offset.mean", offset.mean(), "ns");
	figure("pdelay.error", between(r.pdelay, from, to), "ns");

	// the rate in force at `from`, and each later one
	Spread rate, change;
	for (size_t i = 0; from < to && i < r.rate.size() && r.rate[i].t < to; i++) {
		if (r.rate[i].t > from) {
			rate.add(r.rate[i].v);
			change.add(r.rate[i].v - r.rate[i - 1].v);
		} else {
			rate = {};
			rate.add(r.rate[i].v);
			change = {};
			change.add(0);
		}
	}
	figure("rate.mean", rate.mean(), "ppm");
	figure("rate.width", rate.width(), "ppm");
	figure("rate.largest_change", change.peak(), "ppm");
}
// Every run ends with these: what the implementation owes on the wire it owes in each of them.
void wire_figures(Station &s, Ps end)
{
	s.judge.close(end);
	const Record &r = s.judge.record;
	figure("turnaround", r.turnaround, "us");
	figure("stamp.arrival", r.arrival_error, "ns");
	figure("stamp.ingress", r.ingress_error, "ns");
	figure("stamp.egress", r.egress_error, "ns");
	figure("stamp.request", r.request_error, "ns");
	figure("stamps.lost", r.stamps_lost, "count");
	unsigned asked = 0, answered = 0;
	for (const auto &[key, arrival] : r.arrivals) {
		asked += key.first == kPdelayReq;
		answered += arrival.answer && arrival.answer->told >= 0;
	}
	figure("requests.asked", asked, "count");
	figure("requests.answered", answered, "count");
	figure("requests.excused", r.excused, "count");
	figure("requests.bursts", bursts(r), "count");
	figure("frames.dropped", r.drops, "count");
	figure("frames.dropped_others", r.dropped_others, "count");
	for (const char *what : {"missing", "double", "foreign", "malformed", "unstamped"})
		figure(std::string("messages.") + what,
		       double(std::count_if(r.faults.begin(), r.faults.end(),
					    [&](const Fault &f) { return !std::strcmp(f.what, what); })), "count");
	for (const Fault &f : r.faults)
		std::printf("FAULT %s %s %u %.6f\n", f.what, name_of(f.type), f.sequence, double(f.t) / kSec);
}
void master_figures(const Record &r, Ps end)
{
	const Ps role = first(r, 0, [](const Published &p) { return p.grandmaster && p.as_capable; });
	owed_figures(r, "announce", kAnnounce, role, end);
	owed_figures(r, "sync", kSync, role, end);
	figure("sync.to_follow_up", r.sync_to_follow_up, "us");
	// what each Follow_Up says of the grandmaster's rate against the plane's own clock, less the ratio that the first and
	// the last stamps show: the largest of them, without its sign
	const double rate = double((r.master_clock.rate() / r.local_clock.rate() - 1) * 1e6L);
	figure("sync.rate_error", std::max(std::fabs(r.sync_rate.low - rate), std::fabs(r.sync_rate.high - rate)), "ppm");
}

// ---- the runs; each returns its end ---------------------------------------------------------------------------------
Ps run_steady(Station &s, const Options &o)
{
	const Ps start = o.peer.start;
	const Ps end = start + kEvent + o.length;
	s.gm.residence = o.residence;
	if (o.flood)
		s.flood(start + kEvent);
	if (o.repeats)
		s.bench.at(start + kEvent, [&s] { s.repeats = true; });
	s.bench.run_until(end);
	const Record &r = s.judge.record;
	const Ps lock = lock_time(r.offset, start, end);
	figure("lock", seconds(lock, start), "s");
	figure("as_capable", seconds(first(r, start, [](const Published &p) { return p.as_capable; }), start), "s");
	role_figures(r, "", start, o.peer.master ? kPeer.clock : kPlane.clock);
	const Ps settled = lock < 0 ? end : lock + kSettled;
	steady_figures(r, o.flood ? std::max(settled, start + kEvent) : settled, end);
	figure("clock.steps", lock < 0 ? NAN : double(std::count_if(r.steps.begin(), r.steps.end(),
								    [&](Ps t) { return t >= lock; })), "count");
	figure("tu.first", seconds(first(r, start, [](const Published &p) { return !p.tu; }), start), "s");
	const Ps certain = lock < 0 ? end : lock + kCertain;
	figure("tu.settled", certain < end ? double(uncertain_for(r, certain, end)) / kSec : NAN, "s");
	owed_figures(r, "request", kPdelayReq, start, end);
	if (!o.peer.master)
		master_figures(r, end);
	return end;
}

Ps run_better(Station &s, const Options &o)
{
	const Ps event = o.peer.start + kEvent;
	const Ps end = event + o.length;
	constexpr uint64_t kBetter = 0x02CCDDFFFE000002;
	// behind a bridge: 2.5 ms of its time travel in the correction. B.2.2 allows a bridge 10 ms
	constexpr Real kResidence = 2.5e6L;
	s.bench.at(event, [&s] { s.change_grandmaster({kBetter, 50, 1, 1, Clock(2e12L, -30), kResidence}); });
	s.bench.run_until(end);
	const Record &r = s.judge.record;
	const Ps changed = held(r, event, [](const Published &p) { return p.gm == kBetter; });
	lock_figures(r, o.peer.start, event, "new.lock", event, end);
	role_figures(r, "new.", event, kBetter);
	figure("tu.on", seconds(uncertain(r, event), event), "s");
	// from the change of the identity to the end of the one interval of tu that covers it
	const bool covered = changed >= 0 && at(r, changed).tu;
	const Ps certain = first(r, changed, [](const Published &p) { return !p.tu; });
	figure("tu.length", covered ? seconds(certain, changed) : NAN, "s");
	return end;
}

// the most that the PHC was away from the silent grandmaster's clock, up to so long after the event
void holdover_figures(const Record &r, Ps event, Ps end)
{
	for (const double after : {0.25, 0.5, 1.0, 2.0, 5.0}) {
		const Ps t = event + Ps(after * double(kSec));
		char name[32];
		std::snprintf(name, sizeof name, "holdover.peak.%.2fs", after);
		figure(name, t <= end ? between(r.offset, event, t).peak() : NAN, "ns");
	}
}

Ps run_quiet(Station &s, const Options &o, bool announces_stop)
{
	const Ps event = o.peer.start + kEvent;
	const Ps back = event + o.quiet;
	const Ps end = back + std::max<Ps>(o.length, 0);
	s.bench.at(event, [&s, announces_stop] {
		s.syncs = false;
		s.announces = !announces_stop;
	});
	s.bench.at(back, [&s] { s.syncs = s.announces = true; });
	s.bench.run_until(end);
	const Record &r = s.judge.record;
	lock_figures(r, o.peer.start, event, "again.lock", back, end);
	// which silence it was: the Announce that arrived in it; one that left before the event has 1 ms to arrive
	figure("quiet.announces", double(std::count_if(r.arrivals.begin(), r.arrivals.end(), [&](const auto &a) {
		       return a.first.first == kAnnounce && a.second.at > event + kMs && a.second.at < back;
	       })), "count");
	// from the event, and from the last pair before it: the timeout runs from there (802.1AS-2011 10.2.7.2.1 d)
	const Ps pair = last_pair(r, back);
	const Ps doubted = uncertain(r, event);
	const Ps role = first(r, event, [](const Published &p) { return p.grandmaster; });
	const Ps alone = role < back ? role : -1;  // a role that it takes after the silence is none in it, and owes nothing
	figure("tu.on", seconds(doubted, event), "s");
	figure("tu.timeout", pair < 0 ? NAN : seconds(doubted, pair), "s");
	figure("grandmaster", seconds(alone, event), "s");
	figure("grandmaster.timeout", pair < 0 ? NAN : seconds(alone, pair), "s");
	owed_figures(r, "announce", kAnnounce, alone, back);  // it is the grandmaster now
	owed_figures(r, "sync", kSync, alone, back);
	figure("identity.changes", identity_changes(r, event, back), "count");
	holdover_figures(r, event, back);
	role_figures(r, "again.", back, kPeer.clock);
	return end;
}

Ps run_linkdown(Station &s, const Options &o)
{
	const Ps event = o.peer.start + kEvent;
	const Ps up = event + kSec;
	const Ps end = up + o.length;
	s.bench.at(event, [&s, event] {
		s.bench.link(false);
		s.judge.link_lost(event);
	});
	s.bench.at(up, [&s] { s.bench.link(true); });
	s.bench.run_until(end);
	const Record &r = s.judge.record;
	lock_figures(r, o.peer.start, event, "again.lock", up, end);
	role_figures(r, "again.", up, kPeer.clock);
	figure("capable.off", seconds(last_capable(r, event, up), event), "s");
	figure("capable.on", seconds(first(r, up, [](const Published &p) { return p.as_capable; }), up), "s");
	figure("tu.on", seconds(uncertain(r, event), event), "s");
	return end;
}

// ---- the command line ---------------------------------------------------------------------------------------------
void refuse(const std::string &why)
{
	std::fprintf(stderr, "gptp_ab: %s\n", why.c_str());
	std::exit(2);
}
void set_option(Options &o, const std::string &text)
{
	const size_t eq = text.find('=');
	if (eq == std::string::npos)
		refuse("not name=value: " + text);
	const std::string name = text.substr(0, eq);
	char *rest = nullptr;
	const double v = std::strtod(text.c_str() + eq + 1, &rest);
	if (*rest || rest == text.c_str() + eq + 1)
		refuse("not a number: " + text);
	if (name == "ppm")
		o.peer.ppm = v;
	else if (name == "seed")
		o.peer.seed = uint64_t(v);
	else if (name == "delay_ns")
		o.peer.link_delay = Ps(v) * kNs;
	else if (name == "seconds")
		o.length = Ps(v * double(kSec));
	else if (name == "quiet")
		o.quiet = Ps(v * double(kSec));
	else if (name == "flood")
		o.flood = v != 0;
	else if (name == "repeats")
		o.repeats = v != 0;
	else if (name == "answer_us")
		o.peer.answer_time = Ps(v) * kUs;
	else if (name == "residence_ns")
		o.residence = v;
	else if (name == "eth_phase_ps")
		o.wire.eth_phase = Ps(v);
	else if (name == "launch_shift")
		o.wire.launch_shift = unsigned(v);
	else
		refuse("no such option: " + name);
	if (o.wire.eth_phase <= 0 || o.wire.eth_phase >= kEthPeriod || o.wire.eth_phase % (4 * kNs) == 0)
		refuse("eth_phase_ps is within one period of 8000, and not at an edge of the other clock");
}

}  // namespace

int main(int argc, char **argv)
{
	if (argc < 2)
		refuse("which run?");
	Options o;
	o.run = argv[1];
	for (int i = 2; i < argc; i++)
		set_option(o, argv[i]);
	o.peer.master = o.run != "master";

	std::printf("RUN");
	for (int i = 1; i < argc; i++)
		std::printf(" %s", argv[i]);
	std::printf("\n");
	Station s(o.wire, o.peer);
	Ps end = 0;
	if (o.run == "slave" || o.run == "master")
		end = run_steady(s, o);
	else if (o.run == "better")
		end = run_better(s, o);
	else if (o.run == "silent" || o.run == "nosync")
		end = run_quiet(s, o, o.run == "silent");
	else if (o.run == "linkdown")
		end = run_linkdown(s, o);
	else
		refuse("no such run: " + o.run);
	wire_figures(s, end);
	std::printf("END %.6f %zu\n", double(end) / kSec, s.judge.record.offset.size());
	return 0;
}
