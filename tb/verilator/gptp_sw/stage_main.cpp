// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// stage_main.cpp - the PROTOTYPE rate and offset stage against its firmware conversion, exhaustively (#962 round 1,
// docs/design/SECOND_MAC.md, design (b)): `make lclk-unit`.
//
// The closed loop (make lclk) proves the stage and lclk_conv.c in service, but a stamp taken before a write lands
// and converted after its anchor is read is too rare there to be seen in a run. This bench makes it the common case.
// The Verilated KL_ptp_rate_stage runs on a 64-bit LocalClock near 2^61 ns, 20 ns a tick; random addends (the whole
// 200 ppm envelope), steps (to 2^40 ns either way) and anchor strobes are written, each landing 0 to 50 edges after
// the firmware made it, in order, at most LCLK_WRITES in flight; the stage's time is recorded on every edge; and at
// random later edges the firmware converts random past stamps of the last 1,500 edges. Every conversion it returns
// must equal the stage's time on the stamp's edge exactly, and it may refuse only a stamp older than every segment it
// holds. Exit 0 = PASS. The planted defects (make lclk-unit LCLK_MUTANT=n) must fail it.
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <deque>
#include <random>
#include <vector>

#include "VKL_ptp_rate_stage.h"
#include "verilated.h"

extern "C" {
#include "lclk_conv.h"
}

namespace {

constexpr uint64_t kTick = 20;                      // ns a tick
constexpr uint64_t kBase = 0x1F00000000000000ull;   // the LocalClock's start, near 2^61 ns
constexpr uint64_t kEdges = 4000000;
constexpr uint64_t kHistory = 1u << 15;             // edges of recorded time, a ring
constexpr uint64_t kReach = 1500;                   // how far back a converted stamp lies, at most

struct Write { uint64_t at; int kind; int64_t v; };   // kind 0 addend, 1 step, 2 anchor

struct Bench {
	VKL_ptp_rate_stage s;
	uint64_t edge = 0;
	std::vector<uint64_t> g = std::vector<uint64_t>(kHistory);   // the stage's time on each recorded edge
	std::vector<uint64_t> landed;                                 // the edge each write landed on, in order

	uint64_t lc(uint64_t e) const { return kBase + e * kTick; }
	static bool anchor(void *ctx, unsigned, struct lclk_anchor *a)
	{
		const VKL_ptp_rate_stage &s = static_cast<Bench *>(ctx)->s;
		a->lc = s.anc_lc_o;
		a->r_frac = s.anc_r_o[0] & 0xFFFFFFu;
		a->r_ns = int64_t((uint64_t(s.anc_r_o[2]) << 40) | (uint64_t(s.anc_r_o[1]) << 8) | (s.anc_r_o[0] >> 24));
		a->gen = s.anc_gen_o;
		return true;
	}
	void tick()
	{
		s.lc_ns_i = lc(edge);
		s.eval();
		g[edge % kHistory] = s.ns_o;   // the time of this edge's cycle, as a stamp of it would read it
		s.clk_i = 1;
		s.eval();
		s.clk_i = 0;
		s.eval();
		s.step_i = 0;
		s.anchor_i = 0;
		edge++;
	}
};

}  // namespace

int main(int argc, char **argv)
{
	Verilated::commandArgs(argc, argv);
	std::mt19937_64 rng(962);
	// STAGE_FLIGHT: the writes the firmware lets be in flight at once; 1 is the firmware's rule (a write waits for
	// the last one's anchor), LCLK_WRITES (the default) the stress, where anchors are lost and their gaps refused
	const char *fl = std::getenv("STAGE_FLIGHT");
	const unsigned flight_max = fl ? unsigned(std::strtoul(fl, nullptr, 10)) : LCLK_WRITES;
	Bench b;
	b.s.rst_n = 0;
	b.s.lc_frac_i = 0;
	for (int k = 0; k < 4; k++)
		b.tick();
	b.edge = 0;
	b.s.rst_n = 1;
	struct lclk_conv c;
	lclk_conv_init(&c, 0, uint32_t(kTick << 24), &b, Bench::anchor);
	// the reset's segment starts at LocalClock 0; the bench's starts at kBase with R = 0 and addend 0, the same line
	// the boot's anchor: the reset's segment holds a stamp within 2^45 ns of LocalClock 0 only, so the firmware
	// anchors once before its first conversion (and, in service, again before any segment grows that old)
	std::deque<Write> flight{Write{0, 2, 0}};
	lclk_conv_wrote_anchor(&c);
	unsigned writes = 0, steps = 0, anchors = 0, conversions = 0, wrong = 0, refused_ok = 0, refused_bad = 0;
	unsigned older = 0;
	int64_t worst = 0;
	int32_t adj = 0;
	for (uint64_t e = 0; e < kEdges; e++) {
		// the firmware writes, now and then, never more than the conversion can hold in flight
		if (flight.size() < flight_max && c.nwq < flight_max && rng() % 400 == 0) {
			const uint64_t at = b.edge + rng() % 51;
			const uint64_t last = flight.empty() ? 0 : flight.back().at;
			const int kind = int(rng() % 10 < 7 ? 0 : (rng() % 2 ? 1 : 2));
			// on distinct edges: two writes the crossing delivered on one edge would be one landing (a real
			// crossing can merge them, which is why the firmware's rule is one write in flight)
			Write w{flight.empty() || at > last ? at : last + 1, kind, 0};
			if (kind == 0) {
				int32_t next;
				do {
					next = int32_t(int64_t(rng() % 134217) - 67108);   // within 200 ppm at 20 ns a tick
				} while (next == adj);
				adj = next;
				w.v = next;
				lclk_conv_wrote_rate(&c, next);
			} else if (kind == 1) {
				const int64_t mag = int64_t(rng() % (1ull << (rng() % 41)));
				w.v = rng() % 2 ? mag : -mag;
				lclk_conv_wrote_step(&c);
				steps++;
			} else {
				lclk_conv_wrote_anchor(&c);
				anchors++;
			}
			flight.push_back(w);
			writes++;
		}
		// a write lands on its edge: the inputs the stage sees from this edge on
		while (!flight.empty() && flight.front().at <= b.edge) {
			const Write w = flight.front();
			flight.pop_front();
			if (w.kind == 0)
				b.s.adj_i = uint32_t(int32_t(w.v));
			else if (w.kind == 1) {
				b.s.offset_i = uint64_t(w.v);
				b.s.step_i = 1;
			} else {
				b.s.anchor_i = 1;
			}
			b.landed.push_back(b.edge);
		}
		b.tick();
		// the firmware converts a stamp of a past edge, now and then
		if (b.edge > kReach && rng() % 7 == 0) {
			const uint64_t back = 1 + rng() % kReach;
			const uint64_t se = b.edge - back;
			uint64_t ns = 0;
			const unsigned older0 = c.older;
			if (lclk_conv_time(&c, b.lc(se), &ns)) {
				conversions++;
				const int64_t err = int64_t(ns - b.g[se % kHistory]);
				if (err != 0) {
					wrong++;
					if (std::llabs(err) > std::llabs(worst))
						worst = err;
				}
				older += c.older - older0;
			} else {
				// a refusal is right only for a stamp before every segment the firmware holds: older than the
				// newest LCLK_SEGS anchors, or before a gap of lost anchors
				(b.lc(se) < c.seg[c.nseg - 1u].lc ? refused_ok : refused_bad)++;
			}
		}
	}
	std::printf("[ STAGE ] %llu edges: %u writes (%u steps, %u anchor strobes), %u anchors taken, %u skipped; "
		    "%u conversions (%u on an older segment), %u wrong (worst %lld ns); refused %u older than every "
		    "segment held, %u otherwise\n", static_cast<unsigned long long>(kEdges), writes, steps, anchors,
		    c.anchors, c.skipped, conversions, older, wrong, static_cast<long long>(worst), refused_ok,
		    refused_bad);
	int failures = 0;
	std::printf("[ STAGE ] writes in flight at most %u\n", flight_max);
	failures += wrong != 0;
	failures += refused_bad != 0;
	failures += flight_max == 1 && c.skipped != 0;   // the firmware's rule loses no anchor
	failures += older == 0;      // the bench must reach the path it exists for
	failures += conversions < 100000;
	std::printf("RESULT: %s\n", failures ? "FAIL" : "PASS");
	return failures ? 1 : 0;
}
