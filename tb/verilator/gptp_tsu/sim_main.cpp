// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// sim_main.cpp: checks the gPTP timestamp unit KL_gptp_tsu (#884).
//   R  receive: which frames get a time, and which time
//   T  transmit: the time from a report, the losses, the queue, the seal
//   C  the same reports to the unit and to the plane's KL_gptp_txret: every answer equal, to the nanosecond
//   O  the real observer on a clock of its own: the time against the true one, and resets of each side alone
// Expected times come from the PHC that this bench drives and the corrections in docs/design/GPTP_PLANE.md.

#include <cmath>
#include <cstdint>
#include <cstdio>
#include <deque>
#include <random>
#include <vector>

#include "Vtb_gptp_tsu.h"
#include "verilated.h"

namespace {

// tb_gptp_tsu.sv
constexpr uint64_t IN_LAT = 656;
constexpr uint64_t OUT_LAT = 219;
constexpr uint64_t IN_LAT_MII = 912;
constexpr uint64_t OUT_LAT_MII = 340;
// GPTP_PLANE.md
constexpr uint64_t CORR = 426;
constexpr uint64_t CORR_MII = 3770;
// GPTP_PLANE.md, ns
constexpr double BOUND = 11.2;
constexpr double BOUND_MII = 12.6;
constexpr unsigned GUARD = 203;                                                        // GPTP_PLANE.md, clocks
constexpr unsigned SETTLE = 600;   // clocks after a reset until the seal has its echo
constexpr uint64_t DP_PS = 20000;

int checks = 0;
int failures = 0;

void check(bool ok, const char *what, double got = 0, double exp = 0)
{
	checks++;
	if (!ok) {
		failures++;
		std::printf("  [FAIL] %s got=%.10g exp=%.10g\n", what, got, exp);
	}
}

struct Rec {
	bool ok;
	unsigned type;
	unsigned seq;
	uint64_t ns;
};

struct Report {
	unsigned type;
	unsigned seq;
	bool kind = false;
	unsigned gen = 1;
	unsigned ds = 45;
	unsigned dm = 90;
	bool abort = false;
};

struct Octet {
	uint8_t data;
	bool valid;
	bool ready;
	bool first;        // the first symbol after the start-of-frame delimiter goes to the pads at this clock's edge
};

std::vector<uint8_t> gptp(unsigned type, unsigned seq, size_t len = 60, uint64_t da = 0x0180C200000Eull,
			  uint16_t et = 0x88F7, unsigned sdo = 1)
{
	std::vector<uint8_t> f(len, 0);
	for (unsigned i = 0; i < 6 && i < len; i++)
		f[i] = uint8_t(da >> (8 * (5 - i)));
	if (len > 15) {
		f[6] = 0x02;
		f[12] = uint8_t(et >> 8);
		f[13] = uint8_t(et);
		f[14] = uint8_t((sdo << 4) | type);
		f[15] = 0x12;
	}
	if (len > 45) {
		f[44] = uint8_t(seq >> 8);
		f[45] = uint8_t(seq);
	}
	return f;
}

struct Bench {
	Vtb_gptp_tsu t;
	uint64_t phc = 1'000'000'000'000ull;
	// ps
	uint64_t now = 0;
	uint64_t dp_at = DP_PS;
	uint64_t eth_at = 3000;
	uint64_t eth_ps = 8000;
	std::deque<Rec> s;
	std::deque<Rec> m;
	std::deque<Rec> rs;
	std::deque<Rec> rm;
	std::deque<Octet> pads;
	std::vector<double> left;      // true PHC time at which each driven frame's first symbol left
	bool take = true;
	unsigned oidx = 0;

	void eth_edge()
	{
		now = eth_at;
		eth_at += eth_ps;
		Octet o{0, false, true, false};
		if (!pads.empty()) {
			o = pads.front();
			pads.pop_front();
		}
		t.gmii_data_i = o.data;
		t.gmii_valid_i = o.valid;
		t.gmii_ready_i = o.ready;
		if (o.first)
			left.push_back(double(phc) - 1e12 + double(now - (dp_at - DP_PS)) / 1000.0);
		t.eth_clk_i = 0;
		t.eval();
		t.eth_clk_i = 1;
		t.eval();
	}
	void tick()
	{
		while (eth_at <= dp_at)
			eth_edge();
		now = dp_at;
		dp_at += DP_PS;
		t.phc_ns_i = phc;
		t.clk_i = 0;
		t.s_take_i = t.m_take_i = 0;
		t.eval();
		if (take && t.s_valid_o)
			s.push_back({bool(t.s_ok_o), t.s_type_o, t.s_seq_o, t.s_ns_o});
		if (take && t.m_valid_o)
			m.push_back({bool(t.m_ok_o), t.m_type_o, t.m_seq_o, t.m_ns_o});
		if (t.rs_valid_o)
			rs.push_back({bool(t.rs_ok_o), 0, t.rs_seq_o, t.rs_ns_o});
		if (t.rm_valid_o)
			rm.push_back({bool(t.rm_ok_o), 0, t.rm_seq_o, t.rm_ns_o});
		t.s_take_i = t.m_take_i = take;
		t.eval();
		t.clk_i = 1;
		t.eval();
		phc += 20;
	}
	void run(unsigned n)
	{
		for (unsigned i = 0; i < n; i++)
			tick();
	}
	void clear()
	{
		s.clear();
		m.clear();
		rs.clear();
		rm.clear();
		left.clear();
	}
	void start()
	{
		t.rst_n = t.ref_rst_n = t.eth_rst_n = t.obs_dp_rst_n = 0;
		t.rx_tready_i = 1;
		t.phc_en_i = 1;
		t.phc_incr_i = 20u << 24;
		run(8);
		t.rst_n = t.eth_rst_n = t.obs_dp_rst_n = 1;   // the plane's modules rest until compare_checks
	}

	// ---- receive: one frame, eight octets a beat; returns the PHC at its first accepted beat ----
	bool ev_s = false;
	bool ev_m = false;
	uint64_t at_s = 0;
	uint64_t at_m = 0;
	uint64_t receive(const std::vector<uint8_t> &f, bool bad = false, unsigned stall = 0, unsigned idle = 3)
	{
		uint64_t first = 0;
		for (size_t at = 0; at < f.size(); at += 8) {
			uint64_t d = 0;
			for (unsigned l = 0; l < 8 && at + l < f.size(); l++)
				d |= uint64_t(f[at + l]) << (8 * l);
			bool last = at + 8 >= f.size();
			t.rx_tdata_i = d;
			t.rx_tvalid_i = 1;
			t.rx_tlast_i = last;
			t.rx_tuser_i = last && bad;
			t.rx_tready_i = 0;
			run(stall);
			t.rx_tready_i = 1;
			if (at == 0)
				first = phc;
			if (last) {
				t.eval();
				ev_s = t.s_rx_event_o;
				ev_m = t.m_rx_event_o;
				at_s = t.s_rx_stamp_o;
				at_m = t.m_rx_stamp_o;
			}
			tick();
		}
		t.rx_tvalid_i = t.rx_tlast_i = t.rx_tuser_i = 0;
		run(idle);
		return first;
	}

	// ---- a report driven here; returns the PHC at the edge that takes it ----
	uint64_t report(const Report &r, unsigned idle = 6, bool alloc = false)
	{
		t.rec_type_i = r.type;
		t.rec_seq_i = r.seq;
		if (alloc) {
			t.alloc_i = 1;
			tick();
			t.alloc_i = 0;
		}
		t.rec_valid_i = 1;
		t.rec_kind_i = r.kind;
		t.rec_oidx_i = oidx;
		t.rec_gen_i = r.gen;
		t.rec_delta_s_i = r.ds;
		t.rec_delta_m_i = r.dm;
		t.rec_abort_i = r.abort;
		if (!r.kind)
			oidx = (oidx + 1) & 0xFFF;
		uint64_t at = phc;
		tick();
		t.rec_valid_i = 0;
		run(idle);
		return at;
	}
	void echo() { report({0, 0, true}); }

	// ---- a frame on the transmit bytes, with its preamble, and the gap after it ----
	void send(const std::vector<uint8_t> &f, unsigned gap = 12)
	{
		bool mii = eth_ps == 40000;
		std::vector<uint8_t> w(7, 0x55);
		w.push_back(0xD5);
		w.insert(w.end(), f.begin(), f.end());
		w.resize(w.size() + 4, 0xA5);
		for (size_t i = 0; i < w.size(); i++) {
			if (mii)
				pads.push_back({w[i], true, false, i == 8});
			pads.push_back({w[i], true, true, !mii && i == 8});
		}
		for (unsigned i = 0; i < gap * (mii ? 2 : 1); i++)
			pads.push_back({0, false, true, false});
	}
	void flush(unsigned more = 60)
	{
		while (!pads.empty())
			tick();
		run(more);
	}
	// the speed changes while the MAC holds the transmit side in reset
	void speed(bool mii)
	{
		t.eth_rst_n = 0;
		run(8);
		eth_ps = mii ? 40000 : 8000;
		t.mii_i = t.eth_mii_i = mii;
		run(40);
		t.eth_rst_n = 1;
	}
	void reset_unit(bool observer_too, unsigned clocks)
	{
		t.rst_n = 0;
		t.obs_dp_rst_n = !observer_too;
		run(clocks);
		t.rst_n = t.obs_dp_rst_n = 1;
	}
	void reset_observer()
	{
		t.eth_rst_n = 0;
		run(8);
		t.eth_rst_n = 1;
	}
};

void receive_checks(Bench &b)
{
	b.clear();
	uint64_t at = b.receive(gptp(0x0, 0x1234));
	check(b.ev_s && b.at_s == at - IN_LAT, "R1 GMII: the PHC at the first beat less the receive latency",
	      double(b.at_s - at), -double(IN_LAT));
	check(b.ev_m && b.at_m == at, "R1 the fixed MII shape has no latency here", double(b.at_m - at), 0);
	b.t.mii_i = 1;
	at = b.receive(gptp(0x0, 0x1235));
	check(b.ev_s && b.at_s == at - IN_LAT_MII, "R1 MII: the latency of MII", double(b.at_s - at), -double(IN_LAT_MII));
	b.t.mii_i = 0;
	at = b.receive(gptp(0x0, 0x1236));
	check(b.ev_s && b.at_s == at - IN_LAT, "R1 back at GMII: its own latency again", double(b.at_s - at), -double(IN_LAT));
	for (unsigned type = 1; type < 4; type++) {
		at = b.receive(gptp(type, type));
		check(b.ev_s && b.ev_m && b.at_s == at - IN_LAT, "R2 messageType 1 to 3 is an event message", type);
	}
	for (unsigned type = 4; type < 16; type++) {
		b.receive(gptp(type, type));
		check(!b.ev_s && !b.ev_m, "R3 messageType 4 to 15 is not timed", type);
	}
	b.receive(gptp(0x0, 4, 60, 0x0180C2000021ull));
	check(!b.ev_s, "R4 another destination is not timed");
	b.receive(gptp(0x0, 5, 60, 0x0180C200000Eull, 0x88B5));
	check(!b.ev_s, "R4 another EtherType is not timed");
	b.receive(gptp(0x0, 7, 60, 0x0180C200000Eull, 0x88F7, 0));
	check(!b.ev_s, "R4 majorSdoId 0 (IEEE 1588) is not timed");
	b.receive(gptp(0x0, 8, 16));
	check(!b.ev_s, "R5 a frame of two beats is not timed");
	b.receive(gptp(0x0, 8, 8));
	check(!b.ev_s, "R5 a frame of one beat is not timed");
	at = b.receive(gptp(0x0, 9));
	check(b.ev_s && b.at_s == at - IN_LAT, "R5 the frame after them is timed");
	b.receive(gptp(0x2, 10), true);
	check(!b.ev_s && !b.ev_m, "R6 a frame marked bad at its last beat is not timed");
	at = b.receive(gptp(0x2, 10));
	check(b.ev_s && b.at_s == at - IN_LAT, "R6 the good frame after it is timed");
	at = b.receive(gptp(0x2, 11), false, 3);
	check(b.ev_s && b.at_s == at - IN_LAT, "R7 a beat counts when it is taken, not when it is offered",
	      double(b.at_s - at), -double(IN_LAT));
	unsigned own = 0;
	for (unsigned i = 0; i < 80; i++) {
		at = b.receive(gptp(0x2, 0x100 + i), false, 0, 0);
		own += b.ev_s && b.at_s == at - IN_LAT;
	}
	check(own == 80, "R8 80 frames without a gap: each its own time", own, 80);
	check(b.s.empty() && b.m.empty(), "R9 a received frame makes no transmit record", double(b.s.size()), 0);
}

void seal_checks(Bench &b)
{
	// the unit comes from its reset
	b.reset_unit(false, 4);
	b.clear();
	b.run(GUARD + 5);
	b.report({0x2, 1});
	check(b.s.empty(), "T0 no record before the first request for the seal", double(b.s.size()), 0);
	unsigned rises = 0;
	unsigned last = b.t.s_seal_req_o;
	for (unsigned i = 0; i < 4 * 514; i++) {
		b.tick();
		rises += b.t.s_seal_req_o && !last;
		last = b.t.s_seal_req_o;
	}
	check(rises == 4, "T0 the request is repeated, every 514 clocks", rises, 4);
	check(b.t.s_seal_gen_o == 1, "T0 the generation is 1", b.t.s_seal_gen_o, 1);
	unsigned lost = b.t.s_lost_o;
	b.report({0x0, 9});
	check(b.s.size() == 1 && !b.s.back().ok && b.s.back().ns == 0 && b.s.back().seq == 9,
	      "T1 before the echo a frame gets a record without a time");
	check(b.t.s_lost_o == lost + 1, "T1 and it is counted", b.t.s_lost_o, lost + 1);
	b.report({0, 0, true, 2});
	b.report({0x0, 10});
	check(!b.s.back().ok, "T1 an echo of another generation does not lift the seal");
	b.echo();
	b.run(600);
	check(b.t.s_seal_req_o == 0, "T1 after the echo the request rests");
}

void transmit_checks(Bench &b)
{
	b.clear();
	unsigned lost = b.t.s_lost_o;
	for (unsigned type = 0; type < 4; type++) {
		uint64_t at = b.report({type, 0x50 + type});
		check(b.s.size() == type + 1 && b.s.back().ok && b.s.back().type == type && b.s.back().seq == 0x50 + type,
		      "T2 an event message gives one record with its messageType and sequenceId", type);
		check(b.s.back().ns == at - CORR + OUT_LAT, "T2 GMII: less 426 ns, plus the transmit latency",
		      double(b.s.back().ns - at), double(OUT_LAT) - double(CORR));
		check(b.m.back().ok && b.m.back().ns == at - CORR_MII, "T2 the fixed MII shape: less 3770 ns",
		      double(b.m.back().ns - at), -double(CORR_MII));
	}
	b.t.mii_i = 1;
	uint64_t at = b.report({0x2, 0x60, false, 1, 90});
	check(b.s.back().ok && b.s.back().ns == at - CORR_MII + OUT_LAT_MII, "T2 MII: less 3770 ns, plus the latency of MII",
	      double(b.s.back().ns - at), double(OUT_LAT_MII) - double(CORR_MII));
	check(b.t.s_lost_o == lost, "T2 no loss is counted", b.t.s_lost_o, lost);
	b.report({0x2, 0x61, false, 1, 45});
	check(!b.s.back().ok, "T3 MII: the distance of GMII gives no time");
	b.t.mii_i = 0;
	b.report({0x2, 0x62, false, 1, 90});
	check(!b.s.back().ok, "T3 GMII: the distance of MII gives no time");
	b.report({0x2, 0x63, false, 1, 44, 89});
	check(!b.s.back().ok && !b.m.back().ok, "T3 a wrong distance gives no time");
	b.report({0x2, 0x64, false, 1, 45, 90, true});
	check(!b.s.back().ok && !b.m.back().ok, "T3 an aborted frame gets no time");
	check(b.t.s_lost_o == lost + 4, "T3 all four are counted", b.t.s_lost_o, lost + 4);
	b.clear();
	for (unsigned type = 4; type < 16; type++)
		b.report({type, type});
	check(b.s.empty(), "T4 a general message gives no record", double(b.s.size()), 0);

	// ---- the queue: 32 places, in order ----
	b.take = false;
	unsigned drop = b.t.s_drop_o;
	std::vector<uint64_t> ats;
	for (unsigned i = 0; i < 33; i++)
		ats.push_back(b.report({0x0, 100 + i}, i % 3));
	b.run(4);
	check(b.t.s_drop_o == drop + 1, "T5 the 33rd record finds no place and is counted", b.t.s_drop_o, drop + 1);
	b.take = true;
	b.run(50);
	bool order = b.s.size() == 32;
	for (unsigned i = 0; order && i < 32; i++)
		order = b.s[i].seq == 100 + i && b.s[i].ns == ats[i] - CORR + OUT_LAT;
	check(order, "T5 the 32 come out in order, each with its own time", double(b.s.size()), 32);
	// full, and one taken in the clock in which another comes
	b.clear();
	b.take = false;
	for (unsigned i = 0; i < 32; i++)
		b.report({0x0, 200 + i}, 0);
	drop = b.t.s_drop_o;
	b.report({0x0, 232}, 0);
	b.take = true;
	b.run(50);
	check(b.s.size() == 33 && b.s.back().seq == 232 && b.t.s_drop_o == drop,
	      "T5 a place that is freed in the same clock is used", double(b.s.size()), 33);

	// ---- a report of generation 0 ----
	b.clear();
	b.report({0x0, 8, false, 0});
	check(b.s.size() == 1 && !b.s.back().ok, "T6 a frame of generation 0 gets no time");
	b.report({0x0, 9});
	check(!b.s.back().ok, "T6 the seal is open again: a report of generation 1 needs the echo first");
	unsigned rises = 0;
	unsigned last = b.t.s_seal_req_o;
	for (unsigned i = 0; i < 2 * 514; i++) {
		b.tick();
		rises += b.t.s_seal_req_o && !last;
		last = b.t.s_seal_req_o;
	}
	check(rises == 2, "T6 and it is asked for", rises, 2);
	b.echo();
	b.report({0x0, 10});
	check(b.s.back().ok, "T6 after the echo there is a time again");
}

// the PHC's inputs, changed for one clock or for good
void phc_event(Bench &b, unsigned what, std::mt19937 &rng)
{
	switch (what) {
	case 0:
		b.t.phc_load_i = 1;
		b.tick();
		b.t.phc_load_i = 0;
		break;
	case 1:
		b.t.phc_adjust_i = 1;
		b.tick();
		b.t.phc_adjust_i = 0;
		break;
	case 2:
		b.t.phc_en_i = 0;
		b.tick();
		b.t.phc_en_i = 1;
		break;
	case 3:
		b.t.phc_incr_i = (20u << 24) + 1;
		b.tick();
		b.t.phc_incr_i = 20u << 24;
		break;
	default: {
		// 200 ppm of 20 ns is 67108.864 units of 2^-24 ns: 67109 is the last correction inside
		static const int32_t adj[] = {0, 67109, -67109, 67110, -67110, 1000, -40000};
		b.t.phc_adj_i = uint32_t(adj[rng() % 7]);
		break;
	}
	}
}

void compare_checks(Bench &b)
{
	// open the plane's modules: their recovery, and the echo that both sides get
	b.t.ref_rst_n = 0;
	b.run(4);
	b.t.ref_rst_n = 1;
	b.run(4);
	b.t.epi_busy_i = b.t.epi_start_i = 1;
	b.tick();
	b.t.epi_start_i = 0;
	b.run(4);
	b.t.epi_done_i = 1;
	b.tick();
	b.t.epi_done_i = b.t.epi_busy_i = 0;
	b.echo();
	b.run(GUARD + 20);
	check(b.t.ref_open_o, "C0 the plane's two modules are open");
	b.clear();

	std::mt19937 rng(884);
	unsigned times[2] = {0, 0};
	unsigned none = 0;
	unsigned equal_s = 0;
	unsigned equal_m = 0;
	unsigned n = 0;
	double worst = 0;
	for (unsigned i = 0; i < 6000; i++) {
		unsigned dice = rng() % 100;
		if (dice < 8)
			phc_event(b, rng() % 6, rng);
		if (dice >= 8 && dice < 12)
			b.t.mii_i = !b.t.mii_i;
		// short distances, and some around the guard
		static const unsigned around[] = {GUARD - 3, GUARD - 2, GUARD - 1, GUARD, GUARD + 1};
		b.run(dice % 3 ? rng() % 40 : around[rng() % 5]);
		Report r{unsigned(rng() % 4), unsigned(rng() & 0xFFFF)};
		r.ds = b.t.mii_i ? 90 : 45;
		if (rng() % 12 == 0)
			r.ds = r.dm = (rng() % 2) ? 45 : 90;
		r.abort = rng() % 16 == 0;
		b.report(r, 4, true);
		n++;
		if (b.s.size() != 1 || b.m.size() != 1 || b.rs.size() != 1 || b.rm.size() != 1) {
			check(false, "C1 one answer of each module for one report", i);
			return;
		}
		equal_s += b.s[0].ok == b.rs[0].ok && b.s[0].ns == b.rs[0].ns && b.s[0].seq == b.rs[0].seq;
		equal_m += b.m[0].ok == b.rm[0].ok && b.m[0].ns == b.rm[0].ns && b.m[0].seq == b.rm[0].seq;
		worst = std::fmax(worst, std::fabs(double(int64_t(b.s[0].ns - b.rs[0].ns))));
		if (b.s[0].ok)
			times[b.t.mii_i]++;
		else
			none++;
		b.clear();
	}
	std::printf("  C: %u reports, %u times with GMII, %u with MII, %u without a time; largest difference %.0f ns\n", n,
		    times[0], times[1], none, worst);
	check(equal_s == n, "C1 the switching shape: every answer is the plane's", equal_s, n);
	check(equal_m == n, "C1 the fixed MII shape: every answer is the plane's", equal_m, n);
	check(times[0] > 500 && times[1] > 500 && none > 500, "C2 each kind of answer came often enough");
	b.t.phc_adj_i = 0;
	b.t.mii_i = 0;
	b.run(GUARD + 20);
}

// frames through the real observer, each against the true time at which it left
void true_time(Bench &b, unsigned count, const char *what)
{
	bool mii = b.t.mii_i;
	double lat = double(mii ? OUT_LAT_MII : OUT_LAT);
	double bound = mii ? BOUND_MII : BOUND;
	double lo = 1e9;
	double hi = -1e9;
	double sum = 0;
	b.clear();
	for (unsigned i = 0; i < count; i++) {
		b.eth_at += (i * 37) % b.eth_ps;   // every phase between the two clocks
		b.send(gptp(0x2, 0x700 + i));
		b.flush(80);
	}
	unsigned ok = 0;
	for (size_t i = 0; i < b.s.size() && i < b.left.size(); i++) {
		double err = double(b.s[i].ns) - 1e12 - lat - b.left[i];
		lo = std::fmin(lo, err);
		hi = std::fmax(hi, err);
		sum += err;
		ok += b.s[i].ok && b.s[i].seq == 0x700 + i && std::fabs(err) <= bound;
	}
	std::printf("  O: %s: %zu frames, error %.2f to %.2f ns, mean %.2f\n", mii ? "MII" : "GMII", b.s.size(), lo, hi,
		    sum / double(count));
	check(ok == count && b.s.size() == count, what, ok, count);
}

void observer_checks(Bench &b)
{
	b.t.real_i = 1;
	b.t.ref_rst_n = 0;   // the plane's modules rest: nothing announces frames to them here
	b.speed(false);
	b.reset_unit(true, 4);
	b.run(SETTLE);
	true_time(b, 200, "O1 GMII: 200 frames within 11.2 ns of the true time");
	b.speed(true);
	b.send(gptp(0x2, 1));      // may be the one that shows the observer's reset
	b.flush();
	b.run(SETTLE);
	true_time(b, 200, "O1 MII: 200 frames within 12.6 ns of the true time");
	b.speed(false);
	b.send(gptp(0x2, 1));
	b.flush();
	b.run(SETTLE);
	true_time(b, 50, "O1 GMII again after MII: 50 frames within 11.2 ns");

	for (int mii = 0; mii < 2; mii++) {
		b.speed(mii);
		b.send(gptp(0x2, 1));
		b.flush();
		b.run(SETTLE);
		// a reset of the unit after 0 to 3 more reports, so the crossing's toggle stands both ways
		for (unsigned k = 0; k < 8; k++) {
			for (unsigned i = 0; i < k % 4; i++)
				b.send(gptp(0x2, 0x900 + i));
			b.flush();
			b.clear();
			b.reset_unit(k < 4, 5);
			b.run(SETTLE);
			check(b.s.empty(), "O2 after a reset of the unit no old record comes", double(b.s.size()), 0);
			b.send(gptp(0x2, 0x910));
			b.flush();
			check(b.s.size() == 1 && b.s[0].ok && b.s[0].seq == 0x910, "O2 and the next frame gets its time",
			      double(b.s.size()), 1);
		}
		// two resets without a frame between them, so in one of the two the echo comes a second time
		for (unsigned k = 0; k < 2; k++) {
			b.reset_unit(true, 5);
			b.run(SETTLE);
		}
		for (unsigned k = 0; k < 2; k++) {
			b.clear();
			b.reset_unit(true, 5);
			b.run(SETTLE);
			b.send(gptp(0x2, 0x918 + k));
			b.flush();
			check(b.s.size() == 1 && b.s[0].ok, "O2 an echo from before the reset does not silence the unit",
			      double(b.s.size()), 1);
			b.reset_unit(true, 5);
			b.run(SETTLE);
		}
		// frames that leave while the unit is in reset: their reports wait in the observer
		b.clear();
		for (unsigned i = 0; i < 5; i++)
			b.send(gptp(0x2, 0x920 + i));
		b.run(4);
		b.t.rst_n = b.t.obs_dp_rst_n = 0;
		b.flush(4);
		b.t.rst_n = b.t.obs_dp_rst_n = 1;
		b.run(SETTLE);
		check(b.s.empty(), "O3 reports that waited for the end of the reset make no record", double(b.s.size()), 0);
		b.send(gptp(0x2, 0x930));
		b.flush();
		check(b.s.size() == 1 && b.s[0].ok, "O3 and the next frame gets its time", double(b.s.size()), 1);
		// a reset of the observer alone, after 0 to 3 more reports. Its crossing for the generation has a
		// toggle too: standing one way it brings generation 1 back by itself, the other way it does not. A
		// reset of the unit alone, with one more request, turns it.
		unsigned with_time = 0;
		unsigned without = 0;
		for (unsigned k = 0; k < 8; k++) {
			if (k == 4) {
				b.reset_unit(false, 5);
				b.run(SETTLE);
			}
			for (unsigned i = 0; i < k % 4; i++)
				b.send(gptp(0x2, 0x940 + i));
			b.flush();
			b.clear();
			unsigned lost = b.t.s_lost_o;
			b.reset_observer();
			b.run(100);
			check(b.s.empty() && b.t.s_lost_o == lost, "O4 a reset of the observer makes no record of its own",
			      double(b.s.size()), 0);
			b.send(gptp(0x2, 0x950));
			b.flush();
			bool one = b.s.size() == 1 && b.s[0].seq == 0x950 && b.left.size() == 1;
			if (one && b.s[0].ok) {
				double err = double(b.s[0].ns) - 1e12 - double(mii ? OUT_LAT_MII : OUT_LAT) - b.left.back();
				one = std::fabs(err) <= (mii ? BOUND_MII : BOUND);
				with_time++;
			} else {
				without++;
			}
			check(one, "O4 the first frame after it gets a record: the right time, or none", double(b.s.size()), 1);
			b.run(SETTLE);
			b.send(gptp(0x2, 0x951));
			b.flush();
			check(b.s.size() == 2 && b.s[1].ok && b.s[1].seq == 0x951, "O4 after the seal there is a time again",
			      double(b.s.size()), 2);
		}
		std::printf("  O: %s: after a reset of the observer %u first frames with a time, %u without\n",
			    mii ? "MII" : "GMII", with_time, without);
		check(with_time > 0 && without > 0, "O4 both ways of the toggle were seen", with_time, 4);
	}
	check(b.t.obs_overrun_o <= 2, "O5 only the reset loses reports in the observer's queue", b.t.obs_overrun_o, 2);
}

}  // namespace

int main(int argc, char **argv)
{
	Verilated::commandArgs(argc, argv);
	Bench b;
	b.start();
	receive_checks(b);
	seal_checks(b);
	transmit_checks(b);
	compare_checks(b);
	observer_checks(b);
	std::printf("== gPTP timestamp unit (KL_gptp_tsu): checks: %d   failures: %d ==\n", checks, failures);
	std::printf("RESULT: %s\n", failures ? "FAIL" : "PASS");
	return failures ? 1 : 0;
}
