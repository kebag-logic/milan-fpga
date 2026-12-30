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
//   silent    the grandmaster falls silent, and comes back after 6 s
//   nosync    only its Sync stops, for 6 s
//   linkdown  the link is down for 1 s
//
// Each figure is one line, "FIGURE name value unit"; a figure that the run could not take has the value "none".
// "FAULT what message sequence time" names a message of the plane that is missing, double or foreign. The last line,
// "END seconds samples figures", says that the run came to its end. Limits are figures.py's matter: the values are not
// rounded here. Times are in seconds from the event that the run is about.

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
	bool flood = false;      // bursts of 32 Pdelay_Req, from kEvent on
	Real residence = 0;      // ns; the peer's Sync comes from a grandmaster behind it and took so long
};
constexpr Ps kEvent = 6 * kSec;    // what the run is about happens so long after the link's start
constexpr Ps kSettled = 2 * kSec;  // the steady part begins so long after the lock
constexpr double kLockNs = 100;

unsigned g_figures = 0;
void figure(const std::string &name, double value, const char *unit)
{
	g_figures++;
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

// ---- the figures that several runs share --------------------------------------------------------------------------
void lock_figures(const Record &r, const std::string &name, Ps event, Ps to)
{
	figure(name, seconds(lock_time(r.offset, event, to), event), "s");
}
void steady_figures(const Record &r, Ps from, Ps to)  // an empty span if the run did not lock
{
	const Spread offset = between(r.offset, from, to);
	figure("offset.peak", offset.peak(), "ns");
	figure("offset.rms", offset.rms(), "ns");
	figure("offset.mean", offset.mean(), "ns");
	figure("pdelay.error", between(r.pdelay, from, to), "ns");

	const Spread rate = between(r.rate, from, to);
	Spread change;
	for (size_t i = 1; i < r.rate.size(); i++)
		if (r.rate[i].t >= from && r.rate[i].t < to)
			change.add(r.rate[i].v - r.rate[i - 1].v);
	figure("rate.mean", rate.mean(), "ppm");
	figure("rate.width", rate.width(), "ppm");
	figure("rate.largest_change", change.peak(), "ppm");
}
void wire_figures(Station &s, Ps end)
{
	s.close(end);
	const Record &r = s.record;
	figure("turnaround", r.turnaround, "us");
	figure("stamp.arrival", r.arrival_error, "ns");
	figure("stamp.ingress", r.ingress_error, "ns");
	figure("stamp.egress", r.egress_error, "ns");
	figure("stamp.request", r.request_error, "ns");
	const Vtb_gptp_ab &d = s.bench.dut();
	figure("stamps.lost", d.txts_lost_o, "count");
	unsigned answered = 0;
	for (const auto &q : r.requests)
		answered += q.second.answer && q.second.answer->followed;
	figure("requests.asked", double(r.requests.size()), "count");
	figure("requests.answered", answered, "count");
	figure("frames.dropped", d.tap_drop_o + d.rx_drop_o + d.ev_drop_o, "count");
	figure("frames.dropped_others", r.dropped_others, "count");
	for (const char *what : {"missing", "double", "foreign"})
		figure(std::string("messages.") + what,
		       double(std::count_if(r.faults.begin(), r.faults.end(),
					    [&](const Fault &f) { return !std::strcmp(f.what, what); })), "count");
	for (const Fault &f : r.faults)
		std::printf("FAULT %s %s %u %.6f\n", f.what, name_of(f.type), f.sequence, double(f.t) / kSec);
}
void master_figures(const Record &r, Ps from)
{
	Spread interval;
	Ps last = -1;
	for (const auto &sync : r.syncs) {  // in the order of their numbers
		if (last >= from)
			interval.add(double(sync.second.left - last) / kMs);
		last = sync.second.left;
	}
	figure("sync.interval", interval, "ms");
	figure("sync.to_follow_up", r.sync_to_follow_up, "us");
	// what each Follow_Up says of the grandmaster's rate against the plane's own clock, less what the stamps show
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
	s.bench.run_until(end);
	const Record &r = s.record;
	const Ps lock = lock_time(r.offset, start, end);
	figure("lock", seconds(lock, start), "s");
	figure("as_capable", seconds(first(r, start, [](const Published &p) { return p.as_capable; }), start), "s");
	const Ps settled = lock < 0 ? end : lock + kSettled;
	steady_figures(r, o.flood ? std::max(settled, start + kEvent) : settled, end);
	figure("clock.steps", lock < 0 ? NAN : double(std::count_if(r.steps.begin(), r.steps.end(),
								    [&](Ps t) { return t >= lock; })), "count");
	wire_figures(s, end);
	if (!o.peer.master)
		master_figures(r, start + kEvent);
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
	const Record &r = s.record;
	const Ps changed = first(r, event, [](const Published &p) { return p.gm == kBetter; });
	lock_figures(r, "before.lock", o.peer.start, event);
	figure("new.identity", seconds(changed, event), "s");
	figure("tu.on", seconds(first(r, event, [](const Published &p) { return p.tu; }), event), "s");
	// from the change of the identity to the end of the one interval of tu that covers it
	const bool covered = changed >= 0 && at(r, changed).tu;
	const Ps certain = first(r, changed, [](const Published &p) { return !p.tu; });
	figure("tu.length", covered ? seconds(certain, changed) : NAN, "s");
	lock_figures(r, "new.lock", event, end);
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
	const Ps back = event + 6 * kSec;
	const Ps end = back + o.length;
	s.bench.at(event, [&s, announces_stop] {
		s.syncs = false;
		s.announces = !announces_stop;
	});
	s.bench.at(back, [&s] { s.syncs = s.announces = true; });
	s.bench.run_until(end);
	const Record &r = s.record;
	lock_figures(r, "before.lock", o.peer.start, event);
	figure("tu.on", seconds(first(r, event, [](const Published &p) { return p.tu; }), event), "s");
	figure("grandmaster", seconds(first(r, event, [](const Published &p) { return p.grandmaster; }), event), "s");
	figure("identity.changes", identity_changes(r, event, back), "count");
	holdover_figures(r, event, std::min(back, end));
	const Ps identity = first(r, back, [](const Published &p) { return p.gm == Station::kPeer.clock; });
	figure("again.identity", seconds(identity, back), "s");
	lock_figures(r, "again.lock", back, end);
	return end;
}

Ps run_linkdown(Station &s, const Options &o)
{
	const Ps event = o.peer.start + kEvent;
	const Ps up = event + kSec;
	const Ps end = up + o.length;
	s.bench.at(event, [&s] { s.bench.link(false); });
	s.bench.at(up, [&s] { s.bench.link(true); });
	s.bench.run_until(end);
	const Record &r = s.record;
	lock_figures(r, "before.lock", o.peer.start, event);
	figure("capable.off", seconds(last_capable(r, event, up), event), "s");
	figure("capable.on", seconds(first(r, up, [](const Published &p) { return p.as_capable; }), up), "s");
	figure("tu.on", seconds(first(r, event, [](const Published &p) { return p.tu; }), event), "s");
	lock_figures(r, "again.lock", up, end);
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
	else if (name == "flood")
		o.flood = v != 0;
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
	std::printf("END %.6f %zu %u\n", double(end) / kSec, s.record.offset.size(), g_figures);
	return 0;
}
