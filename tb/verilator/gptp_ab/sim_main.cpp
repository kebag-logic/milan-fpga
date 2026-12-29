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
// Limits are figures.py's matter. Times are in seconds from the event that the run is about.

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
};
constexpr Ps kEvent = 6 * kSec;    // what the run is about happens so long after the link's start
constexpr Ps kSettled = 2 * kSec;  // the steady part begins so long after the lock
constexpr double kLockNs = 100;

void figure(const std::string &name, double value, const char *unit)
{
	if (std::isfinite(value))
		std::printf("FIGURE %s %.3f %s\n", name.c_str(), value, unit);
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
void steady_figures(const Record &r, Ps from, Ps to)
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
	figure("clock.steps", double(std::count_if(r.steps.begin(), r.steps.end(),
						   [&](Ps t) { return t >= from && t < to; })), "count");
}
void wire_figures(const Station &s)
{
	const Record &r = s.record;
	figure("turnaround", r.turnaround, "us");
	figure("stamp.ingress", r.ingress_error, "ns");
	figure("stamp.egress", r.egress_error, "ns");
	const Vtb_gptp_ab &d = s.bench.dut();
	figure("stamps.lost", d.txts_lost_o, "count");
	unsigned asked = 0;
	unsigned answered = 0;
	for (const auto &q : r.requests) {
		asked++;
		answered += q.second.answered;
	}
	figure("requests.asked", asked, "count");
	figure("requests.answered", answered, "count");
	const int dropped = d.tap_drop_o + d.rx_drop_o + d.ev_drop_o;
	figure("frames.dropped", dropped, "count");
	// frames other than Pdelay_Req; below 0, a request was lost without a count
	figure("frames.dropped_others", dropped - int(asked - answered), "count");
}
void master_figures(const Record &r, Ps from)
{
	Spread interval;
	for (size_t i = 1; i < r.syncs.size(); i++)
		if (r.syncs[i - 1] >= from)
			interval.add(double(r.syncs[i] - r.syncs[i - 1]) / kMs);
	figure("sync.interval", interval, "ms");
	figure("sync.to_follow_up", r.sync_to_follow_up, "us");
}

// ---- the runs -----------------------------------------------------------------------------------------------------
void run_steady(Station &s, const Options &o)
{
	const Ps start = o.peer.start;
	const Ps end = start + kEvent + o.length;
	if (o.flood)
		s.flood(start + kEvent);
	s.bench.run_until(end);
	const Record &r = s.record;
	const Ps lock = lock_time(r.offset, start, end);
	figure("lock", seconds(lock, start), "s");
	figure("as_capable", seconds(first(r, start, [](const Published &p) { return p.as_capable; }), start), "s");
	if (lock >= 0)
		steady_figures(r, o.flood ? std::max(lock + kSettled, start + kEvent) : lock + kSettled, end);
	wire_figures(s);
	if (!o.peer.master)
		master_figures(r, start + kEvent);
}

void run_better(Station &s, const Options &o)
{
	const Ps event = o.peer.start + kEvent;
	const Ps end = event + o.length;
	constexpr uint64_t kBetter = 0x02CCDDFFFE000002;
	s.bench.at(event, [&s] { s.change_grandmaster({kBetter, 50, 1, 1, Clock(2e12L, -30)}); });
	s.bench.run_until(end);
	const Record &r = s.record;
	const Ps changed = first(r, event, [](const Published &p) { return p.gm == kBetter; });
	lock_figures(r, "before.lock", o.peer.start, event);
	figure("new.identity", seconds(changed, event), "s");
	figure("tu.on", seconds(first(r, event, [](const Published &p) { return p.tu; }), event), "s");
	figure("tu.off", seconds(first(r, std::max(changed, event), [](const Published &p) { return !p.tu; }), event), "s");
	lock_figures(r, "new.lock", event, end);
}

// how far the PHC is from the silent grandmaster's clock, so long after its last Sync could be used
void holdover_figures(const Record &r, Ps event)
{
	for (const double after : {0.25, 0.5, 1.0, 2.0, 5.0}) {
		const Ps t = event + Ps(after * double(kSec));
		char name[32];
		std::snprintf(name, sizeof name, "holdover.%.2fs", after);
		figure(name, between(r.offset, event, t).peak(), "ns");
	}
}

void run_quiet(Station &s, const Options &o, bool announces_stop)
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
	holdover_figures(r, event);
	const Ps identity = first(r, back, [](const Published &p) { return p.gm == Station::kPeerId; });
	figure("again.identity", seconds(identity, back), "s");
	lock_figures(r, "again.lock", back, end);
}

void run_linkdown(Station &s, const Options &o)
{
	const Ps event = o.peer.start + kEvent;
	const Ps up = event + kSec;
	const Ps end = up + o.length;
	s.bench.at(event, [&s] { s.bench.link(false); });
	s.bench.at(up, [&s] { s.bench.link(true); });
	s.bench.run_until(end);
	const Record &r = s.record;
	lock_figures(r, "before.lock", o.peer.start, event);
	figure("capable.off", seconds(first(r, event, [](const Published &p) { return !p.as_capable; }), event), "s");
	figure("capable.while_down", at(r, up).as_capable, "bool");
	figure("capable.on", seconds(first(r, up, [](const Published &p) { return p.as_capable; }), up), "s");
	figure("tu.on", seconds(first(r, event, [](const Published &p) { return p.tu; }), event), "s");
	lock_figures(r, "again.lock", up, end);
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
	if (o.run == "slave" || o.run == "master")
		run_steady(s, o);
	else if (o.run == "better")
		run_better(s, o);
	else if (o.run == "silent" || o.run == "nosync")
		run_quiet(s, o, o.run == "silent");
	else if (o.run == "linkdown")
		run_linkdown(s, o);
	else
		refuse("no such run: " + o.run);
	return 0;
}
