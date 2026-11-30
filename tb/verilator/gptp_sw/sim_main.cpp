// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// sim_main.cpp - gPTP in firmware locks to modelled peers over the mailbox and the timestamp units (#884, #665 F6).
//
// THE FIRMWARE is the split image's gPTP: the end station ports and their adapter (sw/firmware/ctrl/gptp), the loop
// and the mailbox driver, on the host mailbox model at two interfaces (contract 2.5: the gptp channel with its
// ingress trailer, the TIMESTAMP event, the narrowed gPTP publication). THE FABRIC is tb_gptp_sw.sv, once an
// interface (Milan v1.2 8.3.4: one end station an AVB interface, so one PHC and one timestamp unit a MAC; #884's
// ruling of 2026-11-21, item 5): the PHC the firmware's servo steers, the launch observer on the MAC's transmit
// stream, the timestamp unit and the split's control tap, whose bytes the mailbox model takes. THE PEERS are this
// file's own model, written apart from the firmware: each an ideal clock of its own rate and phase, a 300 ns link,
// and Milan v1.2 Table 4.1's intervals.
//
// Runs (argv selects; all by default):
//   slave   each interface's peer is a grandmaster (priority1 100) of its own, on its own clock: interface 0's
//           1000 s ahead of its PHC and 40 ppm fast, interface 1's 500 s ahead and 25 ppm slow. Each port must step
//           once and lock its own PHC to its own grandmaster, with no bridge between them (8.3.4). Then the
//           published snapshot: the words the datapath takes are the snapshot's, the AECP owner's GET_AVB_INFO and
//           GET_AS_PATH answers are the snapshot's, and the AVB_INFO and AS_PATH changes were raised (ruling 7).
//           Then a Pdelay_Req cut short by its last eight octets must be refused, not answered: the trailer is not
//           the message's. Last, interface 1's grandmaster falls silent, and the grandmaster its port takes on its
//           announce receipt timeout, a tick's work, must be published.
// In every run, no pass leaves a port's change for a later one (the adapter publishes from its callbacks).
//   master  each peer is a slave (priority1 250) with a servo of its own; each port is grandmaster, and each peer
//           must lock to its own PHC through the firmware's Sync, Follow_Up and Pdelay answers.
//   flood   interface 0's grandmaster also sends bursts of 32 Pdelay_Req back to back, past the gptp channel's
//           admission (its burst, 7 an interface): the port keeps its lock, the mailbox refuses the excess, and
//           every event message it admits reached the firmware with its own stamp (ruling 2).
// Every offset is read from outside: each PHC's own counter against its peer's model clock at the same instant.
//
// Each check prints its words; the tally is the record. Exit 0 = PASS.
//
// Built with -DGPTP_SW_LCLK (make lclk) the fabric is tb_gptp_sw_lclk.sv instead, the PROTOTYPE of #962 round 1's
// design (b) (docs/design/SECOND_MAC.md): one free-running LocalClock both timestamp units stamp on, and a rate
// and offset stage an interface that the servo steers and whose time is the one read from outside. The firmware
// is unchanged; its stamps reach the port through lclk_conv.c, linked in by --wrap at the one call the adapter
// makes (gptp_port_ts), which is where the firmware's own conversion would sit. LCLK_PD=1 also hands every Pdelay
// stamp to the port as the LocalClock itself, so its peer delay runs on a clock no servo moves. The same runs and
// checks apply, and three more: every converted ingress stamp equals the stage's time on its stamp edge, no
// anchor is skipped and no stamp refused.
//
// Built with -DGPTP_SW_DP (make dp, #962 round 2) the fabric is tb_gptp_sw_dp.sv: the PRODUCT datapath at two
// interfaces (milan_datapath, CTRL_SPLIT_P, GPTP_SW_EN_P, N_IF_P = 2) with a launch observer on each MAC's GMII
// stream, design (a)'s PHC and timestamp unit an interface as the split SoC builds them. The servo's writes are the
// platform HAL's own (ctrl_plat_csr.c on ctrl_plat_csr_ptp_block of the port) as AXI-lite writes into milan_csr;
// the firmware's frames enter the datapath's control ports and leave on its MAC transmit streams, which the bench
// serialises onto GMII. The same runs and checks apply. Built DP_IF=1 (make dp DP_IF=1) it is the ONE-interface
// datapath (N_IF_P = 1) and the one-interface contract, the image every one-interface shape ships: interface 0 alone,
// the reference interface 0 at two interfaces is held to (the ruling of 2026-11-29 on #962 round 2). Its cut request
// and its silent grandmaster are interface 0's, after the records' trace; the two-PHC check needs two.
//
// Built -DGPTP_SW_STAMPS (make ... STAMPS=1; not with GPTP_SW_LCLK) every stamp the firmware's port takes
// (gptp_port_ts, by --wrap, the stamp unchanged) is compared with its PHC at the bench's own instant for that
// message: egress, the instant its first octet after the delimiter is on GMII (launch's sof, the instant the peer's
// link starts from); ingress, its arrival (the peer's departure plus the link). Each run prints, an interface, a
// direction and a message type, the stamp's error against that instant: mean, least, most, count (#962 round 2's
// 4 ns turnaround). GPTP_SW_LAUNCH_SHIFT=k (any build) starts every frame of the firmware k eth clocks later on GMII,
// the instant it is held to moved with it: the stamps' error at each phase of the eth clock against the datapath's.

#include <array>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <deque>
#include <iterator>
#include <map>
#include <string>
#include <vector>

#include "Vtb_gptp_sw.h"
#include "verilated.h"

extern "C" {
#include "ctrl_loop.h"
#include "gptp_mbx.h"
#include "mbx_model.h"
#ifdef GPTP_SW_DP
#include "ctrl_plat_csr.h"
#endif
#if defined(GPTP_SW_STAMPS) && defined(GPTP_SW_LCLK)
#error "GPTP_SW_STAMPS wraps gptp_port_ts, as GPTP_SW_LCLK does: build one of them"
#endif
#ifdef GPTP_SW_STAMPS
void __real_gptp_port_ts(struct gptp_port *p, bool tx, unsigned msg_type, uint16_t seq, uint64_t ns, bool ok);
void __wrap_gptp_port_ts(struct gptp_port *p, bool tx, unsigned msg_type, uint16_t seq, uint64_t ns, bool ok);
#endif
#ifdef GPTP_SW_LCLK
#include "lclk_conv.h"
void __real_gptp_port_ts(struct gptp_port *p, bool tx, unsigned msg_type, uint16_t seq, uint64_t ns, bool ok);
void __wrap_gptp_port_ts(struct gptp_port *p, bool tx, unsigned msg_type, uint16_t seq, uint64_t ns, bool ok);
#endif
}

namespace {

int checks = 0;
int failures = 0;
void check(bool ok, const std::string &what, double got = 0, double exp = 0)
{
	checks++;
	if (!ok) {
		failures++;
		std::printf("  [FAIL] %s got=%.3f exp=%.3f\n", what.c_str(), got, exp);
	}
}

using Bytes = std::vector<uint8_t>;
constexpr uint64_t kPs = 1000;        // ps a ns
constexpr int64_t kLinkNs = 300;      // each link's one-way delay
constexpr unsigned kIf = MBX_N_IF;
constexpr uint16_t kCutSeq = 0x6666;  // the cut Pdelay_Req's sequenceId (run slave)
#ifdef GPTP_SW_DP
static_assert(kIf == GPTP_SW_DP_IF && (kIf == 1 || kIf == 2),
	      "the product bench runs the contract of its DP_IF (make dp DP_IF=n generates it; one MDIR a DP_IF)");
#else
static_assert(kIf == 2, "the closed loop runs two interfaces (make generates the two-interface contract)");
#endif
constexpr unsigned kLast = kIf - 1;   // the interface the slave run's cut request and silence go to

void be(Bytes &f, size_t at, uint64_t v, unsigned n)
{
	for (unsigned i = 0; i < n; i++)
		f[at + i] = uint8_t(v >> (8 * (n - 1 - i)));
}
uint64_t rd(const Bytes &f, size_t at, unsigned n)
{
	uint64_t v = 0;
	for (unsigned i = 0; i < n; i++)
		v = (v << 8) | f[at + i];
	return v;
}
void ts10(Bytes &f, size_t at, uint64_t ns)
{
	be(f, at, ns / 1000000000ull, 6);
	be(f, at + 6, ns % 1000000000ull, 4);
}
uint64_t ts10_get(const Bytes &f, size_t at)
{
	return rd(f, at, 6) * 1000000000ull + rd(f, at + 6, 4);
}

// ---- the bench's packed ports: bits [lsb +: n] of a Verilator port, of any width
template <class T> void put(T &w, unsigned lsb, unsigned n, uint64_t v)
{
	const uint64_t mask = (n >= 64 ? ~0ull : ((1ull << n) - 1)) << lsb;
	w = T((uint64_t(w) & ~mask) | ((v << lsb) & mask));
}
template <class T> uint64_t get(const T &w, unsigned lsb, unsigned n)
{
	return (uint64_t(w) >> lsb) & (n >= 64 ? ~0ull : ((1ull << n) - 1));
}
template <std::size_t W> void put(VlWide<W> &w, unsigned lsb, unsigned n, uint64_t v)
{
	for (unsigned k = 0; k < n; k++) {
		const unsigned b = lsb + k;
		w[b / 32] = (w[b / 32] & ~(1u << (b % 32))) | (uint32_t((v >> k) & 1u) << (b % 32));
	}
}
template <std::size_t W> uint64_t get(const VlWide<W> &w, unsigned lsb, unsigned n)
{
	uint64_t v = 0;
	for (unsigned k = 0; k < n; k++) {
		const unsigned b = lsb + k;
		v |= uint64_t((w[b / 32] >> (b % 32)) & 1u) << k;
	}
	return v;
}

// ---- the peer: an independent model of a one-port 802.1AS time-aware system -------------------------------------
struct Peer {
	bool gm;                       // grandmaster (priority1 100), or a slave (250)
	long double ppm;      // its clock: base_ns + t * (1 + ppm 1e-6 + trim)
	long double base_ns;
	long double trim = 0;          // its own servo's rate correction (the slave)
	long double t_base = 0;
	uint64_t clock_id = 0x02AABBFFFE000001ull;
	uint16_t sync_seq = 0;
	uint16_t ann_seq = 0;
	uint16_t preq_seq = 0;
	long double next_sync = 0;
	long double next_ann = 0;
	long double next_preq = 0;
	// its own Pdelay as initiator
	uint16_t req_seq = 0;
	long double t1 = 0;
	long double t4 = 0;
	long double t2 = 0;
	long double t3 = 0;
	bool have_resp = false;
	std::vector<double> delays;
	// as a slave: the master's Sync waiting for its Follow_Up
	bool sync_wait = false;
	uint16_t sync_wait_seq = 0;
	long double sync_rx = 0;
	long double integ = 0;
	std::vector<double> slave_offsets;   // its measured offset from the master, each pair
	unsigned cut_answers = 0;            // Pdelay_Resp to the cut request (run slave), none expected

	long double at(long double t_ns) const { return base_ns + (t_ns - t_base) * (1.0L + ppm * 1e-6L + trim); }
	void rebase(long double t_ns)
	{
		base_ns = at(t_ns);
		t_base = t_ns;
	}
	Bytes msg(unsigned type, unsigned ptp_len, uint16_t seq, uint8_t control, int8_t logi) const
	{
		Bytes f(14 + ptp_len, 0);
		be(f, 0, 0x0180C200000Eull, 6);
		be(f, 6, 0x02AABB000001ull, 6);
		be(f, 12, 0x88F7, 2);
		f[14] = uint8_t(0x10 | type);
		f[15] = 0x12;
		be(f, 16, ptp_len, 2);
		be(f, 34, clock_id, 8);
		be(f, 42, 1, 2);
		be(f, 44, seq, 2);
		f[46] = control;
		f[47] = uint8_t(logi);
		return f;
	}
};

struct Pending { long double t_ns; Bytes f; };   // a frame on a link, arriving at t_ns of the bench
uint64_t csr_lat_all = 0;   // GPTP_SW_CSR_LAT: every bench's PHC write latency, in datapath edges
unsigned launch_shift = 0;  // GPTP_SW_LAUNCH_SHIFT: eth clocks of idle before each frame of the firmware on GMII

// one interface's fabric drive, peer and link
struct Lane {
	std::deque<int> gmii;                  // octets on the MAC's transmit stream; -1: no octet (the gap)
	Bytes rx_frame;
	size_t rx_at = 0;
	bool rx_busy = false;
	Bytes tap_bytes;                       // the frame the control tap is handing out
	std::deque<Pending> to_dut;            // the peer's frames, by arrival
	std::deque<Pending> to_peer;           // the firmware's frames, by arrival at the peer
	int adjust_hold = 0;
	Peer peer;
	bool peer_on = false;
	long double peer_free_ns = 0;
	bool flood = false;                    // the grandmaster's Pdelay_Req bursts (run flood)
	long double next_flood = 0;
	uint16_t flood_seq = 0x8000;
	// the mailbox's verdicts on what the tap handed it
	unsigned admitted_event = 0;           // event messages (majorSdoId 1, messageType 0 to 3) committed at once
	unsigned refused = 0;                  // frames the gptp channel refused or held (its admission, #917)
	std::vector<unsigned> handed;          // event messages the tap handed out: 1 each
	unsigned notices[8] = {};              // the AECP owner's change notices, by event bit
#ifdef GPTP_SW_DP
	std::deque<std::pair<uint8_t, bool>> ctl_tx;   // the firmware's frames into the datapath's control port
	Bytes mac_tx;                          // the frame leaving on the datapath's MAC transmit stream
	unsigned mac_tx_frames = 0;
#endif
#ifdef GPTP_SW_STAMPS
	// each event message's bench instant, by (direction, type, sequenceId): the instant while its PHC value is
	// owed (the first datapath edge at or after it), then the PHC's value at it, until its stamp reaches the port
	struct Want { long double t_ns; bool have = false; long double phc = 0; };
	std::map<uint32_t, Want> want;
	std::vector<uint32_t> owed;           // the keys whose PHC value is still owed
	struct Err { double sum = 0, lo = 1e30, hi = -1e30; unsigned n = 0; };
	std::map<uint32_t, Err> err;           // by (direction, type)
	static uint32_t key(bool tx, unsigned type, uint16_t seq) { return uint32_t(tx) << 20 | (type & 0xFu) << 16 | seq; }
	void expect(bool tx, const Bytes &f, long double t_ns)
	{
		if (f.size() > 46 && rd(f, 12, 2) == 0x88F7 && (f[14] & 0xFu) <= 3) {
			const uint32_t k = key(tx, f[14] & 0xFu, uint16_t(rd(f, 44, 2)));
			want[k] = Want{t_ns};
			owed.push_back(k);
		}
	}
#endif
#ifdef GPTP_SW_LCLK
	struct lclk_conv conv {};              // the firmware's segments of this interface's stage
	std::map<uint64_t, uint64_t> beat0;    // each received frame's first beat: the LocalClock -> the stage's time
	unsigned ingress_checked = 0;          // converted ingress stamps compared with the stage
	unsigned ingress_wrong = 0;            // and found different
	double ingress_worst = 0;
#endif
};

struct Bench {
	Vtb_gptp_sw t;
	uint64_t now_ps = 0;
	uint64_t next_dp = 0;   // the next rising edge of each clock
	uint64_t next_eth = 0;
	uint64_t eth_until_ps = 0;
	// firmware
	struct mbx_model model {};
	struct ctrl_loop loop {};
	struct gptp_mbx g {};
	unsigned tx_seen = 0;
	unsigned late = 0;   // passes that left a published port's change for a later one (no poll, #884)
	// the PHC writes on their way to the PHC's clock: each lands on the datapath edge `at` (GPTP_SW_CSR_LAT
	// edges after the write; 0, the next edge, unless the run asks), in the order written
	struct CsrWrite { uint64_t at; unsigned i; bool step; int64_t v; };
	std::deque<CsrWrite> csr;
	uint64_t edges = 0;
	uint64_t csr_lat = 0;
#ifdef GPTP_SW_DP
	// the CSR writes the platform HAL makes, one AXI-lite write at a time, in order
	struct AxiWrite { uint32_t addr; uint32_t data; };
	std::deque<AxiWrite> axi;
	std::vector<std::pair<unsigned, Bytes>> launches;   // frames out of the datapath, not yet on GMII
	bool axi_aw = false;   // the address taken
	bool axi_w = false;    // the data taken
	unsigned axi_writes = 0;
	static Bench *the_dp;
#endif
	std::array<Lane, kIf> lane;
	unsigned ms = 0;

	long double ns() const { return (long double)now_ps / kPs; }
	uint64_t phc(unsigned i) { return get(t.phc_ns_o, 64 * i, 64); }

	// ---- the PHC HAL: each interface's CSR PTP block, as the firmware's servo drives it (REQ-PTP-02, 03); built
	// GPTP_SW_LCLK, each interface's rate stage, and the firmware's segments learn of the write
	static void adjfine(void *ctx, unsigned i, int32_t addend)
	{
		Bench *b = static_cast<Bench *>(ctx);
#ifdef GPTP_SW_DP
		(void)b;
		ctrl_plat_csr_ptp_rate(ctrl_plat_csr_ptp_block(0u, i), addend);
#else
		b->csr.push_back({b->edges + b->csr_lat, i, false, addend});
#endif
#ifdef GPTP_SW_LCLK
		lclk_conv_wrote_rate(&b->lane[i].conv, addend);
#endif
	}
	static void step(void *ctx, unsigned i, int64_t delta)
	{
		Bench *b = static_cast<Bench *>(ctx);
#ifdef GPTP_SW_DP
		(void)b;
		ctrl_plat_csr_ptp_step(ctrl_plat_csr_ptp_block(0u, i), delta);
#else
		b->csr.push_back({b->edges + b->csr_lat, i, true, delta});
#endif
#ifdef GPTP_SW_LCLK
		lclk_conv_wrote_step(&b->lane[i].conv);
#endif
	}
#ifdef GPTP_SW_LCLK
	// the stage's anchor, as the firmware reads it from the CSR: the latch, then its generation
	static bool read_anchor(void *ctx, unsigned i, struct lclk_anchor *a)
	{
		Bench *b = static_cast<Bench *>(ctx);
		a->lc = get(b->t.anc_lc_o, 64 * i, 64);
		a->r_frac = uint32_t(get(b->t.anc_r_o, 88 * i, 24));
		a->r_ns = int64_t(get(b->t.anc_r_o, 88 * i + 24, 64));
		a->gen = uint8_t(get(b->t.anc_gen_o, 8 * i, 8));
		return true;
	}
	uint64_t lc() { return t.lc_ns_o; }
#endif
	// ---- the AECP owner's change notice (ctrl_app_aecp_changed's events)
	static void changed(void *ctx, unsigned i, unsigned events)
	{
		Bench *b = static_cast<Bench *>(ctx);
		for (unsigned k = 0; k < 8; k++)
			if (events & (1u << k))
				b->lane[i].notices[k]++;
	}

	void edge_dp()
	{
#ifdef GPTP_SW_STAMPS
		// the PHC's value at each owed instant: this edge's value less the time since it, at the nominal rate (the
		// servo's trim moves it by under a picosecond over one edge)
		for (unsigned i = 0; i < kIf; i++) {
			Lane &l = lane[i];
			for (size_t k = 0; k < l.owed.size();) {
				auto w = l.want.find(l.owed[k]);
				if (w != l.want.end() && !w->second.have && w->second.t_ns > ns()) {
					k++;
					continue;
				}
				if (w != l.want.end() && !w->second.have) {
					w->second.phc = (long double)phc(i) - (ns() - w->second.t_ns);
					w->second.have = true;
				}
				l.owed[k] = l.owed.back();
				l.owed.pop_back();
			}
		}
#endif
#ifdef GPTP_SW_DP
		// the CSR's AXI-lite write port: the head write's address and data held until each is taken
		if (!axi.empty()) {
			t.s_axi_awaddr = uint16_t(axi.front().addr);
			t.s_axi_wdata = axi.front().data;
			t.s_axi_awvalid = !axi_aw;
			t.s_axi_wvalid = !axi_w;
		} else {
			t.s_axi_awvalid = 0;
			t.s_axi_wvalid = 0;
		}
		t.s_axi_bready = 1;
		// the firmware's bytes into each control port
		for (unsigned i = 0; i < kIf; i++) {
			Lane &l = lane[i];
			put(t.ctl_tx_valid_i, i, 1, !l.ctl_tx.empty());
			put(t.ctl_tx_data_i, 8 * i, 8, l.ctl_tx.empty() ? 0u : l.ctl_tx.front().first);
			put(t.ctl_tx_last_i, i, 1, !l.ctl_tx.empty() && l.ctl_tx.front().second);
		}
#else
		while (!csr.empty() && csr.front().at <= edges) {
			const CsrWrite w = csr.front();
			csr.pop_front();
			if (w.step) {
				put(t.phc_offset_i, 64 * w.i, 64, uint64_t(w.v));
				lane[w.i].adjust_hold = 1;
			} else {
				put(t.phc_adj_i, 32 * w.i, 32, uint32_t(w.v));
			}
		}
#endif
		edges++;
		for (unsigned i = 0; i < kIf; i++) {
			Lane &l = lane[i];
			// the receive tap: one beat of eight octets a clock while a frame is being taken
			if (!l.rx_busy && !l.to_dut.empty() && l.to_dut.front().t_ns <= ns()) {
				l.rx_frame = l.to_dut.front().f;
#ifdef GPTP_SW_STAMPS
				l.expect(false, l.rx_frame, l.to_dut.front().t_ns);
#endif
				l.to_dut.pop_front();
				l.rx_at = 0;
				l.rx_busy = true;
			}
			if (l.rx_busy) {
				uint64_t d = 0;
				unsigned keep = 0;
				for (unsigned k = 0; k < 8 && l.rx_at + k < l.rx_frame.size(); k++) {
					d |= uint64_t(l.rx_frame[l.rx_at + k]) << (8 * k);
					keep |= 1u << k;
				}
				put(t.rx_tdata_i, 64 * i, 64, d);
				put(t.rx_tkeep_i, 8 * i, 8, keep);
				put(t.rx_tvalid_i, i, 1, 1);
				put(t.rx_tlast_i, i, 1, l.rx_at + 8 >= l.rx_frame.size());
			} else {
				put(t.rx_tvalid_i, i, 1, 0);
				put(t.rx_tlast_i, i, 1, 0);
			}
#ifndef GPTP_SW_DP
			put(t.phc_adjust_i, i, 1, l.adjust_hold > 0);
#endif
			put(t.s_rx_ready_i, i, 1, 1);
		}
		// the control taps' bytes are taken on this edge
		t.eval();
#ifdef GPTP_SW_LCLK
		// the edge a frame's first beat is accepted: the unit's ingress stamp is the LocalClock of this cycle, and
		// the stage's time of the same cycle is what the conversion must give for it
		for (unsigned i = 0; i < kIf; i++) {
			Lane &l = lane[i];
			if (l.rx_busy && l.rx_at == 0) {
				l.beat0[lc()] = phc(i);
				while (!l.beat0.empty() && l.beat0.begin()->first + 2000000000ull < lc())
					l.beat0.erase(l.beat0.begin());
			}
		}
#endif
		bool took[kIf];
		uint8_t byte[kIf];
		bool last[kIf];
		for (unsigned i = 0; i < kIf; i++) {
			took[i] = get(t.s_rx_valid_o, i, 1);
			byte[i] = uint8_t(get(t.s_rx_data_o, 8 * i, 8));
			last[i] = get(t.s_rx_last_o, i, 1);
		}
#ifdef GPTP_SW_DP
		const bool aw_took = t.s_axi_awvalid && t.s_axi_awready;
		const bool w_took = t.s_axi_wvalid && t.s_axi_wready;
		bool ctl_took[kIf];
		bool beat[kIf];
		uint64_t beat_data[kIf];
		unsigned beat_keep[kIf];
		bool beat_last[kIf];
		for (unsigned i = 0; i < kIf; i++) {
			ctl_took[i] = get(t.ctl_tx_valid_i, i, 1) && get(t.ctl_tx_ready_o, i, 1);
			beat[i] = get(t.mac_tx_tvalid_o, i, 1);   // the MAC takes every beat
			beat_data[i] = get(t.mac_tx_tdata_o, 64 * i, 64);
			beat_keep[i] = unsigned(get(t.mac_tx_tkeep_o, 8 * i, 8));
			beat_last[i] = get(t.mac_tx_tlast_o, i, 1);
		}
#endif
		t.dp_clk_i = 1;
		t.eval();
		t.dp_clk_i = 0;
		t.eval();
#ifdef GPTP_SW_DP
		axi_aw = axi_aw || aw_took;
		axi_w = axi_w || w_took;
		if (!axi.empty() && axi_aw && axi_w) {
			axi.pop_front();
			axi_aw = axi_w = false;
			axi_writes++;
		}
		for (unsigned i = 0; i < kIf; i++) {
			Lane &l = lane[i];
			if (ctl_took[i])
				l.ctl_tx.pop_front();
			if (beat[i]) {
				for (unsigned k = 0; k < 8; k++)
					if (beat_keep[i] & (1u << k))
						l.mac_tx.push_back(uint8_t(beat_data[i] >> (8 * k)));
				if (beat_last[i]) {
					// onto the MAC's GMII stream as it leaves the datapath, launched once the loop has the next
					// eth edge after this instant (run_until): from inside this edge it may be one behind
					launches.push_back({i, l.mac_tx});
					l.mac_tx.clear();
					l.mac_tx_frames++;
				}
			}
		}
#endif
		for (unsigned i = 0; i < kIf; i++) {
			Lane &l = lane[i];
			if (l.adjust_hold > 0)
				l.adjust_hold--;
			if (l.rx_busy) {
				l.rx_at += 8;
				if (l.rx_at >= l.rx_frame.size())
					l.rx_busy = false;
			}
			if (took[i]) {
				l.tap_bytes.push_back(byte[i]);
				if (last[i]) {
					// the record the gptp ring takes: the frame and its trailer, as the tap handed them out
					const Bytes &f = l.tap_bytes;
					const bool event = f.size() > 23 && rd(f, 12, 2) == 0x88F7 && (f[14] >> 4) == 1 && (f[14] & 0xF) <= 3;
					if (event)
						l.handed.push_back(1);
					if (mbx_model_rx(&model, f.data(), f.size(), i))
						l.admitted_event += event;
					else
						l.refused++;
					l.tap_bytes.clear();
				}
			}
			// the egress record FIFO, drained into the mailbox's TIMESTAMP events
			put(t.ts_take_i, i, 1, 0);
			if (get(t.ts_valid_o, i, 1)) {
				const uint64_t hi = get(t.ts_data_o, 86 * i + 64, 22);
				const uint64_t ns_v = get(t.ts_data_o, 86 * i, 64);
				mbx_model_timestamp(&model, i, (hi >> 21) & 1u, (hi >> 20) & 1u, uint8_t((hi >> 16) & 0xFu),
						    uint16_t(hi & 0xFFFFu), ns_v);
				put(t.ts_take_i, i, 1, 1);
			}
		}
	}
	void edge_eth()
	{
		for (unsigned i = 0; i < kIf; i++) {
			Lane &l = lane[i];
			if (!l.gmii.empty() && l.gmii.front() >= 0) {
				put(t.gmii_tvalid_i, i, 1, 1);
				put(t.gmii_tdata_i, 8 * i, 8, uint8_t(l.gmii.front()));
			} else {
				put(t.gmii_tvalid_i, i, 1, 0);
			}
			if (!l.gmii.empty())
				l.gmii.pop_front();
		}
		t.eth_clk_i = 1;
		t.eval();
		t.eth_clk_i = 0;
		t.eval();
	}
	// one frame of the firmware onto interface i's GMII stream: preamble, delimiter, octets, FCS, inter-frame gap
	void launch(unsigned i, const Bytes &f)
	{
		Lane &l = lane[i];
		// octet 0 is presented on the (queued + 8)th eth edge from the next one: the observer's reference octet
		for (unsigned k = 0; k < launch_shift; k++)
			l.gmii.push_back(-1);
		long double sof = (long double)next_eth / kPs + 8.0L * (l.gmii.size() + 8);
		for (int k = 0; k < 7; k++)
			l.gmii.push_back(0x55);
		l.gmii.push_back(0xD5);
		for (uint8_t b : f)
			l.gmii.push_back(b);
		for (size_t pad = f.size(); pad < 60; pad++)
			l.gmii.push_back(0);
		for (int k = 0; k < 4; k++)
			l.gmii.push_back(0xA5);
		for (int k = 0; k < 12; k++)
			l.gmii.push_back(-1);
		l.to_peer.push_back({sof + kLinkNs, f});
#ifdef GPTP_SW_STAMPS
		l.expect(true, f, sof);
#endif
		eth_until_ps = now_ps + uint64_t(8000.0L * (l.gmii.size() + 64));
	}
	bool gmii_busy() const
	{
		for (const Lane &l : lane)
			if (!l.gmii.empty())
				return true;
		return false;
	}

	void run_until(long double t_end_ns)
	{
		while (ns() < t_end_ns) {
			uint64_t nxt = next_dp;
			// the eth clock runs through each frame and its crossings, and for the first 200 us (the seal)
			bool eth = now_ps < eth_until_ps || gmii_busy() || now_ps < 200000000ull;
			if (eth && next_eth < nxt)
				nxt = next_eth;
			now_ps = nxt;
			if (now_ps == next_dp) {
				for (unsigned i = 0; i < kIf; i++)
					peer_tick(i);   // each peer acts at its own instants, on the bench's clock
				edge_dp();
				next_dp += 20 * kPs;
			}
			if (eth && now_ps == next_eth) {
				edge_eth();
				next_eth += 8 * kPs;
			} else if (!eth) {
				next_eth = now_ps - (now_ps % (8 * kPs)) + 8 * kPs;
			}
#ifdef GPTP_SW_DP
			for (const auto &f : launches)
				launch(f.first, f.second);
			launches.clear();
#endif
			service();
		}
	}

	// the firmware's loop, every 50 us; NOW_MS every millisecond
	uint64_t next_service_ps = 0;
	uint64_t next_ms_ps = 0;
	void service()
	{
		if (link_at_ps && now_ps >= link_at_ps) {
			link_at_ps = 0;
			for (unsigned i = 0; i < kIf; i++)
				mbx_model_set_link(&model, i, true);
		}
		if (now_ps >= next_ms_ps) {
			next_ms_ps += 1000000000ull;
			mbx_model_advance_ms(&model, 1);
			ms++;
		}
		if (now_ps < next_service_ps)
			return;
		next_service_ps = now_ps + 50000000ull;
		for (int k = 0; k < 16; k++) {
			const unsigned work = ctrl_loop_service(&loop);
			// each callback publishes the port it ran (gptp_mbx.c), so no pass leaves a change of a port that
			// has published for a later one; a port's first state waits for the first centisecond
			for (unsigned i = 0; i < kIf; i++)
				late += gptp_port_pub_dirty(&g.port[i]) && gptp_mbx_snapshot(&g, i) != nullptr ? 1u : 0u;
			if (work == 0)
				break;
		}
		// the firmware's frames, from the mailbox's transmit merge to each interface's wire
		while (tx_seen < model.tx_sent) {
			const struct mbx_model_tx *tx = mbx_model_tx_frame(&model, tx_seen++);
#ifdef GPTP_SW_DP
			// into the datapath's control port of its interface: it leaves on that MAC
			if (tx->interface < kIf)
				for (size_t k = 0; k < tx->len; k++)
					lane[tx->interface].ctl_tx.push_back({tx->bytes[k], k + 1 == tx->len});
#else
			if (tx->interface < kIf)
				launch(tx->interface, Bytes(tx->bytes, tx->bytes + tx->len));
#endif
		}
	}

	// ---- each peer's behaviour -------------------------------------------------------------------------------
	// a peer's link: its frames leave one after another at 1 Gb/s (8 ns an octet, preamble and gap included), and
	// each event message carries its real departure (a grandmaster's egress stamp)
	long double peer_depart(unsigned i, long double want_ns, size_t len)
	{
		Lane &l = lane[i];
		long double d = want_ns > l.peer_free_ns ? want_ns : l.peer_free_ns;
		l.peer_free_ns = d + 8.0L * (len + 8 + 4 + 12);
		return d;
	}
	// a peer's frames reach its tap in arrival order, whatever order they were sent in
	void send_peer(unsigned i, long double depart_ns, Bytes f)
	{
		Pending p{depart_ns + kLinkNs, std::move(f)};
		auto &q = lane[i].to_dut;
		auto at = q.end();
		while (at != q.begin() && std::prev(at)->t_ns > p.t_ns)
			--at;
		q.insert(at, std::move(p));
	}
	void peer_tick(unsigned i)
	{
		Lane &l = lane[i];
		Peer &peer = l.peer;
		const long double t = ns();
		// frames of the firmware arriving at the peer
		while (!l.to_peer.empty() && l.to_peer.front().t_ns <= t) {
			Pending p = l.to_peer.front();
			l.to_peer.pop_front();
			if (l.peer_on)
				peer_rx(i, p.t_ns, p.f);
		}
		if (!l.peer_on)
			return;
		if (t >= peer.next_preq) {
			peer.next_preq += 1e9L;
			peer.req_seq = ++peer.preq_seq;
			long double d = peer_depart(i, t, 68);
			peer.t1 = peer.at(d);
			peer.have_resp = false;
			send_peer(i, d, peer.msg(0x2, 54, peer.req_seq, 5, 0));
		}
		if (l.flood && t >= l.next_flood) {
			// a burst of Pdelay_Req back to back, past the gptp channel's admission (MBX_CH_GPTP_RATE_BURST)
			l.next_flood += 200e6L;
			for (unsigned k = 0; k < 32; k++)
				send_peer(i, peer_depart(i, t, 68), peer.msg(0x2, 54, l.flood_seq++, 5, 0));
		}
		if (t >= peer.next_ann) {
			peer.next_ann += 1e9L;
			Bytes a = peer.msg(0xB, 76, ++peer.ann_seq, 5, 0);
			a[48 + 13] = peer.gm ? 100 : 250;
			a[48 + 14] = 248;
			a[48 + 15] = 0x22;
			be(a, 48 + 16, 0x436A, 2);
			a[48 + 18] = 248;
			be(a, 48 + 19, peer.clock_id, 8);
			a[48 + 29] = 0xA0;
			be(a, 78, 0x0008, 2);
			be(a, 80, 8, 2);
			be(a, 82, peer.clock_id, 8);
			send_peer(i, peer_depart(i, t, a.size()), a);
		}
		if (peer.gm && t >= peer.next_sync) {
			peer.next_sync += 125e6L;
			Bytes s = peer.msg(0x0, 44, ++peer.sync_seq, 0, -3);
			s[20] = 0x02;
			long double d = peer_depart(i, t, 60);
			const uint64_t origin = uint64_t(peer.at(d));   // the two-step Sync's egress stamp
			send_peer(i, d, s);
			Bytes fu = peer.msg(0x8, 76, peer.sync_seq, 2, -3);
			ts10(fu, 48, origin);
			be(fu, 58, 0x0003, 2);
			be(fu, 60, 28, 2);
			fu[62] = 0x00;
			fu[63] = 0x80;
			fu[64] = 0xC2;
			fu[67] = 1;
			send_peer(i, peer_depart(i, t + 100000.0L, fu.size()), fu);
		}
	}
	void peer_rx(unsigned i, long double t_arr, const Bytes &f)
	{
		Peer &peer = lane[i].peer;
		if (f.size() < 48 || rd(f, 12, 2) != 0x88F7)
			return;
		unsigned type = f[14] & 0xF;
		uint16_t seq = uint16_t(rd(f, 44, 2));
		long double c_arr = peer.at(t_arr);
		if (type == 0x2) {   // the firmware's Pdelay_Req: answer as a responder, 20 us of turnaround
			Bytes r = peer.msg(0x3, 54, seq, 5, 0x7F);
			r[20] = 0x02;
			ts10(r, 48, uint64_t(c_arr));
			std::copy(f.begin() + 34, f.begin() + 44, r.begin() + 58);
			long double depart = peer_depart(i, t_arr + 20000.0L, 68);
			send_peer(i, depart, r);
			Bytes fu = peer.msg(0xA, 54, seq, 5, 0x7F);
			ts10(fu, 48, uint64_t(peer.at(depart)));
			std::copy(f.begin() + 34, f.begin() + 44, fu.begin() + 58);
			send_peer(i, peer_depart(i, depart + 50000.0L, 68), fu);
		} else if (type == 0x3 && seq == kCutSeq) {
			peer.cut_answers++;
		} else if (type == 0x3 && seq == peer.req_seq) {
			peer.t4 = c_arr;
			peer.t2 = (long double)ts10_get(f, 48);
			peer.have_resp = true;
		} else if (type == 0xA && seq == peer.req_seq && peer.have_resp) {
			peer.t3 = (long double)ts10_get(f, 48);
			peer.delays.push_back(double(((peer.t4 - peer.t1) - (peer.t3 - peer.t2)) / 2));
		} else if (type == 0x0 && !peer.gm) {
			peer.sync_wait = true;
			peer.sync_wait_seq = seq;
			peer.sync_rx = c_arr;
		} else if (type == 0x8 && !peer.gm && peer.sync_wait && seq == peer.sync_wait_seq) {
			peer.sync_wait = false;
			long double pd = peer.delays.empty() ? 0 : peer.delays.back();
			long double offset = peer.sync_rx - ((long double)ts10_get(f, 48) + pd);   // the slave's offset
			peer.slave_offsets.push_back(double(offset));
			// the peer's own servo (independent of the firmware's): a step over 20 us, else a PI on its rate,
			// both gains per 125 ms pair: half the offset, a tenth into the integral
			peer.rebase(t_arr);
			if (std::fabs(double(offset)) > 20000.0) {
				peer.base_ns -= offset;
			} else {
				peer.integ += 0.1L * offset / 125e6L;
				peer.trim = -(0.5L * offset / 125e6L) - peer.integ;
			}
		}
	}

	// interface i's peer: a grandmaster or a slave, its clock's rate and its phase at t = 0
	void peer(unsigned i, bool gm, long double ppm, long double base_ns, uint64_t clock_id)
	{
		Lane &l = lane[i];
		l.peer = Peer{};
		l.peer.gm = gm;
		l.peer.ppm = ppm;
		l.peer.base_ns = base_ns;
		l.peer.clock_id = clock_id;
		l.peer_on = true;
	}
	void start()
	{
		csr_lat = csr_lat_all;
#ifdef GPTP_SW_DP
		the_dp = this;
		// the station MAC, both halves, as the platform's policy writes them first: the transmit gate opens on them
		// (milan_datapath's #839 gate); the PTP blocks keep their reset, the nominal increment
		axi.push_back({0x108u, 0x92000001u});
		axi.push_back({0x10Cu, 0x001Bu});
#endif
		t.dp_rst_n = 0;
		t.eth_rst_n = 0;
		for (int k = 0; k < 8; k++) {
			t.dp_clk_i = 1;
			t.eth_clk_i = 1;
			t.eval();
			t.dp_clk_i = 0;
			t.eth_clk_i = 0;
			t.eval();
		}
		t.dp_rst_n = 1;
		t.eth_rst_n = 1;
		mbx_model_reset(&model);
		mbx_model_bind(&model, nullptr, nullptr);
		ctrl_loop_init(&loop);
		struct gptp_config cfg[kIf] = {};
		std::array<uint64_t, kIf> macs{};
		for (unsigned i = 0; i < kIf; i++) {
			macs[i] = 0x001B92000001ull + i;
			cfg[i].clock_id = 0x001B92FFFE000001ull + i;
			for (unsigned b = 0; b < 6; b++)
				cfg[i].mac[b] = uint8_t(macs[i] >> (8 * (5 - b)));
			cfg[i].priority1 = 248;
			cfg[i].priority2 = 248;
			cfg[i].phc_clk_hz = 50000000u;
		}
#ifdef GPTP_SW_LCLK
		for (unsigned i = 0; i < kIf; i++)
			lclk_conv_init(&lane[i].conv, i, uint32_t(20u << 24), this, read_anchor);
		the_bench = this;
#endif
#ifdef GPTP_SW_STAMPS
		the_bench = this;
#endif
		struct gptp_mbx_phc phc = {this, adjfine, step};
		struct gptp_mbx_aecp aecp = {this, changed};
		if (!gptp_mbx_attach(&g, &loop, cfg, &phc) || !ctrl_loop_open(&loop, 0x001B92FFFE000001ull, macs.data()))
			std::printf("  [FAIL] the firmware did not open\n");
		// THE ADMISSION's only binding in an image: the adapter states a gptp record's cost to the loop
		check(loop.rx[MBX_CH_GPTP].cost_us == GPTP_MBX_RECORD_US, "the adapter states a gptp record's cost to the loop",
		      loop.rx[MBX_CH_GPTP].cost_us, GPTP_MBX_RECORD_US);
		gptp_mbx_notify(&g, &aecp);
		link_at_ps = 1000000000ull;   // the links come up 1 ms after reset, the timestamp units sealed by then
	}
	uint64_t link_at_ps = 0;
	// interface i's PHC against its peer's clock now, ns: positive when the PHC is ahead
	double offset_now(unsigned i) { return double((long double)phc(i) - lane[i].peer.at(ns())); }
#if defined(GPTP_SW_LCLK) || defined(GPTP_SW_STAMPS)
	static Bench *the_bench;
#endif
};
#ifdef GPTP_SW_DP
Bench *Bench::the_dp = nullptr;
#endif
#if defined(GPTP_SW_LCLK) || defined(GPTP_SW_STAMPS)
Bench *Bench::the_bench = nullptr;
#endif
#ifdef GPTP_SW_LCLK
bool pd_on_lc = false;   // LCLK_PD=1: a Pdelay stamp reaches the port as the LocalClock itself
#endif

}  // namespace

#ifdef GPTP_SW_DP
// the platform's CSR window (ctrl_plat_io.h), at base 0: each write an AXI-lite write of milan_csr, in order. The
// HAL makes no read: the PHC's rate is the bench's configured clock.
extern "C" void ctrl_plat_io_write32(uintptr_t address, uint32_t value)
{
	Bench::the_dp->axi.push_back({uint32_t(address), value});
}
extern "C" uint32_t ctrl_plat_io_read32(uintptr_t address)
{
	(void)address;
	return 0;
}
#endif

#ifdef GPTP_SW_LCLK
// THE FIRMWARE'S CONVERSION, at the one call the adapter makes with a stamp (gptp_mbx.c, both directions): a
// LocalClock stamp becomes the interface's time through the segments the stage's anchors give. With LCLK_PD a
// Pdelay stamp goes as the LocalClock itself, the port's step bookkeeping added back so that local_clock() is the
// LocalClock exactly (gptp.c: the stamp less local_off).
extern "C" void __wrap_gptp_port_ts(struct gptp_port *p, bool tx, unsigned msg_type, uint16_t seq, uint64_t ns,
				    bool ok)
{
	Bench *b = Bench::the_bench;
	Lane &l = b->lane[p->index];
	if (ok) {
		const bool pd = msg_type == GPTP_MSG_PDELAY_REQ || msg_type == GPTP_MSG_PDELAY_RESP;
		uint64_t g = 0;
		const bool conv = lclk_conv_time(&l.conv, ns, &g);
		if (!tx && conv) {
			auto it = l.beat0.find(ns);
			if (it != l.beat0.end()) {
				const double err = double(int64_t(g - it->second));
				l.ingress_checked++;
				l.ingress_wrong += err != 0;
				l.ingress_worst = std::fmax(l.ingress_worst, std::fabs(err));
			}
		}
		if (pd_on_lc && pd)
			ns = ns + p->local_off;
		else if (conv)
			ns = g;
		else
			ok = false;   // a stamp no segment holds is no measurement
	}
	__real_gptp_port_ts(p, tx, msg_type, seq, ns, ok);
}
#endif

#ifdef GPTP_SW_STAMPS
// every stamp the port takes, against its bench instant; passed on unchanged
extern "C" void __wrap_gptp_port_ts(struct gptp_port *p, bool tx, unsigned msg_type, uint16_t seq, uint64_t ns,
				    bool ok)
{
	Lane &l = Bench::the_bench->lane[p->index];
	auto it = l.want.find(Lane::key(tx, msg_type, seq));
	if (ok && it != l.want.end() && it->second.have) {
		const double e = double((long double)ns - it->second.phc);
		Lane::Err &r = l.err[Lane::key(tx, msg_type, 0)];
		r.sum += e;
		r.lo = std::fmin(r.lo, e);
		r.hi = std::fmax(r.hi, e);
		r.n++;
		l.want.erase(it);
	}
	__real_gptp_port_ts(p, tx, msg_type, seq, ns, ok);
}
#endif

namespace {

#ifdef GPTP_SW_STAMPS
void census(const Bench &b, const char *run)
{
	static const char *const names[4] = {"Sync", "Delay_Req", "Pdelay_Req", "Pdelay_Resp"};
	for (unsigned i = 0; i < kIf; i++)
		for (const auto &e : b.lane[i].err)
			std::printf("  [ STAMPS %s if%u ] %s %-11s stamp - PHC at its bench instant: mean %+.2f ns, least %+.1f, "
				    "most %+.1f, %u stamps\n", run, i, (e.first >> 20) ? "egress " : "ingress",
				    names[(e.first >> 16) & 3u], e.second.sum / e.second.n, e.second.lo, e.second.hi, e.second.n);
}
#endif

// a run's record beside its checks, the same in both builds so the two designs compare run for run
void record(Bench &b, const char *run)
{
	for (unsigned i = 0; i < kIf; i++) {
		const struct gptp_port &p = b.g.port[i];
		std::printf("  [ RECORD %s if%u ] pdelay %d ns, NRR-1 %.3f ppm, steps %u, egress stamps lost %u (port) %u "
			    "(unit), pairs used %u", run, i, p.pd.delay_ns, double(p.pd.nrr_q32) * 1e6 / 4294967296.0,
			    p.ctr.steps, p.ctr.ts_lost, unsigned(get(b.t.ts_lost_o, 16 * i, 16)), p.ctr.sync_used);
#ifdef GPTP_SW_DP
		std::printf(", frames out of the datapath's MAC stream %u, CSR writes %u", b.lane[i].mac_tx_frames,
			    b.axi_writes);
#endif
#ifdef GPTP_SW_LCLK
		const struct lclk_conv &c = b.lane[i].conv;
		std::printf(", anchors %u, skipped %u, refused %u, converted %u (%u on an older segment), ingress checked %u "
			    "wrong %u worst %.0f ns", c.anchors, c.skipped, c.refused, c.converted, c.older,
			    b.lane[i].ingress_checked, b.lane[i].ingress_wrong, b.lane[i].ingress_worst);
#endif
		std::printf("\n");
	}
#ifdef GPTP_SW_STAMPS
	census(b, run);
#endif
}

#ifdef GPTP_SW_LCLK
// the prototype's own checks, every run
void check_lclk(Bench &b, const char *run)
{
	for (unsigned i = 0; i < kIf; i++) {
		const Lane &l = b.lane[i];
		if (l.handed.empty())
			continue;   // an interface the run gave no peer
		const std::string at = std::string(run) + " if" + std::to_string(i) + " ";
		check(l.ingress_checked > 0 && l.ingress_wrong == 0,
		      at + "every converted ingress stamp is the stage's time on its stamp edge", l.ingress_worst, 0);
		check(l.conv.skipped == 0, at + "no anchor moved past before the firmware read it", l.conv.skipped, 0);
		check(l.conv.refused == 0, at + "no stamp fell outside the segments held", l.conv.refused, 0);
		check(get(b.t.ts_lost_o, 16 * i, 16) == 0, at + "no egress stamp lost: the LocalClock is never moved",
		      double(get(b.t.ts_lost_o, 16 * i, 16)), 0);
	}
}
#endif

// a run's trace: (s, offset ns) of interface i, and its lock time (the last sample past 100 ns) and worst after it
struct Lock {
	double lock = 0;
	double worst = 0;
	double rms = 0;   // after the lock, the record beside the checks
	double mean = 0;  // after the lock, its convergence tail with it
	double steady = 0; // the last 4 s of the trace (t >= kSteadyS): the steady offset, the same window every run
};
constexpr double kSteadyS = 6.0;
Lock lock_of(const std::vector<std::pair<double, double>> &trace)
{
	Lock r;
	unsigned n = 0;
	for (auto &p : trace)
		if (std::fabs(p.second) > 100.0)
			r.lock = p.first;
	for (auto &p : trace)
		if (p.first > r.lock) {
			r.worst = std::fmax(r.worst, std::fabs(p.second));
			r.rms += p.second * p.second;
			r.mean += p.second;
			n++;
		}
	r.rms = n ? std::sqrt(r.rms / n) : 0;
	r.mean = n ? r.mean / n : 0;
	unsigned m = 0;
	for (auto &p : trace)
		if (p.first >= kSteadyS - 1e-9) {
			r.steady += p.second;
			m++;
		}
	r.steady = m ? r.steady / m : 0;
	return r;
}

// a field of a published word, by the contract's place
uint32_t field(uint32_t w, unsigned lsb, unsigned width)
{
	return (w >> lsb) & (width >= 32u ? ~0u : (1u << width) - 1u);
}

// interface i's published words as its datapath holds them: the GPTP_* words of the last GEN that moved
void published(const struct mbx_model &m, unsigned i, uint32_t w[MBX_PUB_GPTP_WORDS])
{
	struct mbx_model_pub v;
	mbx_model_pub_view(&m, i, &v);
	std::memcpy(w, v.gptp, sizeof v.gptp);
}

void run_slave()
{
	Bench b;
	const uint64_t gm[2] = {0x02AABBFFFE000001ull, 0x02AACCFFFE000002ull};
	b.peer(0, true, 40.0L, 1'000'000'000'000.0L, gm[0]);
	if constexpr (kIf > 1)
		b.peer(1, true, -25.0L, 500'000'000'000.0L, gm[1]);
	b.start();
	std::vector<std::pair<double, double>> trace[kIf];
	for (int k = 1; k <= 100; k++) {
		b.run_until(k * 100e6L);   // every 100 ms
		for (unsigned i = 0; i < kIf; i++)
			trace[i].push_back({k * 0.1, b.offset_now(i)});
	}
	// the last interface's peer sends a Pdelay_Req cut short by its last eight octets: with the trailer its record is
	// as long as a whole one's, so only the adapter's taking the trailer off refuses it (IEEE 802.1AS-2020 11.4.5)
	const std::string last = "SLAVE if" + std::to_string(kLast) + " ";
	const uint32_t bad0 = b.g.port[kLast].ctr.rx_bad;
	Bytes cut = b.lane[kLast].peer.msg(0x2, 54, kCutSeq, 5, 0);
	cut.resize(cut.size() - 8u);
	b.send_peer(kLast, b.peer_depart(kLast, b.ns(), cut.size()), cut);
	b.run_until(10.05e9L);
	check(b.g.port[kLast].ctr.rx_bad == bad0 + 1u && b.lane[kLast].peer.cut_answers == 0,
	      last + "a Pdelay_Req cut short by its last eight octets is refused, not answered",
	      double(b.g.port[kLast].ctr.rx_bad - bad0), 1);
	for (unsigned i = 0; i < kIf; i++) {
		const Lock l = lock_of(trace[i]);
		const struct gptp_port &p = b.g.port[i];
		const std::string at = "SLAVE if" + std::to_string(i) + " ";
		std::printf("  [ RECORD SLAVE if%u ] lock %.1f s, after it worst %.1f ns, rms %.1f ns, mean %+.2f ns, "
			    "steady %+.2f ns\n", i, l.lock, l.worst, l.rms, l.mean, l.steady);
		std::printf("[ SLAVE if%u ] role %d, asCapable %d, GM %016llx, steps %u, lock (PHC within 100 ns of its GM) "
			    "%.1f s, then worst |offset| %.1f ns; pdelay %d ns\n", i, int(gptp_port_role(&p)), int(p.pub.as_capable),
			    static_cast<unsigned long long>(p.pub.gm_id), p.ctr.steps, l.lock, l.worst, p.pub.pdelay_ns);
		for (size_t s = 0; s < trace[i].size(); s += 20)
			std::printf("    t=%4.1f s  PHC%u - GM%u = %14.1f ns\n", trace[i][s].first, i, i, trace[i][s].second);
		check(gptp_port_role(&p) == GPTP_ROLE_SLAVE, at + "the port is its grandmaster's slave");
		check(p.pub.gm_id == gm[i], at + "the published grandmaster is its own peer, not the other interface's");
		check(l.lock <= 8.0, at + "the PHC is within 100 ns of its grandmaster by 8 s", l.lock, 8.0);
		check(l.worst < 100.0, at + "and stays within 100 ns (NFR-TIME-01: 1 us)", l.worst, 100.0);
		check(std::abs(p.pub.pdelay_ns - kLinkNs) <= 25, at + "the measured link delay is its link's", p.pub.pdelay_ns,
		      double(kLinkNs));
		check(p.ctr.steps == 1, at + "one step, then slew", p.ctr.steps, 1);
		double pd = b.lane[i].peer.delays.empty() ? -1e9 : b.lane[i].peer.delays.back();
		check(std::fabs(pd - kLinkNs) <= 25.0, at + "the peer measures the link through the firmware's answers", pd,
		      double(kLinkNs));
		check(b.g.rx_unstamped == 0, at + "every event message reached its port with its stamp", b.g.rx_unstamped, 0);
		// ---- the published snapshot (#884's ruling item 7)
		const struct gptp_pub *s = gptp_mbx_snapshot(&b.g, i);
		check(s != nullptr && s->gm_id == gm[i], at + "the snapshot holds the grandmaster it published");
		if (s == nullptr)
			continue;
		// decoded by the contract's places, not by the firmware's encoder
		uint32_t have[MBX_PUB_GPTP_WORDS];
		published(b.model, i, have);
		const uint32_t st = have[2];
		const uint64_t pgm = uint64_t(have[1]) << 32 | have[0];
		check(pgm == s->gm_id && field(st, MBX_GPTP_STATE_DOMAIN_LSB, MBX_GPTP_STATE_DOMAIN_WIDTH) == s->domain &&
		      field(st, MBX_GPTP_STATE_AS_CAPABLE_LSB, MBX_GPTP_STATE_AS_CAPABLE_WIDTH) == (s->as_capable ? 1u : 0u) &&
		      field(st, MBX_GPTP_STATE_SYNC_OK_LSB, MBX_GPTP_STATE_SYNC_OK_WIDTH) == (s->sync_ok ? 1u : 0u) &&
		      field(st, MBX_GPTP_STATE_SLEW_LSB, MBX_GPTP_STATE_SLEW_WIDTH) == (s->slew ? 1u : 0u) &&
		      field(st, MBX_GPTP_STATE_DISC_LSB, MBX_GPTP_STATE_DISC_WIDTH) == s->disc &&
		      field(st, MBX_GPTP_STATE_GEN_LSB, MBX_GPTP_STATE_GEN_WIDTH) == b.g.gen[i],
		      at + "the words the datapath takes are the snapshot's, its GEN last", double(have[0]),
		      double(uint32_t(s->gm_id)));
		uint64_t agm = 0;
		uint32_t apd = 0;
		uint8_t adom = 0;
		bool acap = false;
		gptp_mbx_avb(&b.g, i, &agm, &apd, &adom, &acap);
		check(agm == s->gm_id && apd == uint32_t(s->pdelay_ns) && adom == s->domain && acap == s->as_capable,
		      at + "GET_AVB_INFO's gPTP fields are the snapshot's", double(apd), double(s->pdelay_ns));
		uint64_t path[GPTP_PATH_MAX] = {};
		size_t n = 0;
		const bool ok = gptp_mbx_path(&b.g, i, path, GPTP_PATH_MAX, &n);
		check(ok && n == s->path_count && n >= 1 && path[0] == gm[i], at + "GET_AS_PATH is the snapshot's path, its "
		      "grandmaster first", double(n), double(s->path_count));
		check(b.lane[i].notices[1] >= 1 && b.lane[i].notices[2] >= 1,
		      at + "the AVB_INFO and AS_PATH changes were raised to the AECP owner", b.lane[i].notices[1], 1);
	}
	// no bridge between the two end stations (Milan v1.2 8.3.4): each PHC follows its own grandmaster
	if constexpr (kIf > 1) {
		const double apart = double((long double)b.phc(1) - (long double)b.phc(0));
		const double gms = double(b.lane[1].peer.at(b.ns()) - b.lane[0].peer.at(b.ns()));
		check(std::fabs(apart - gms) < 200.0,
		      "SLAVE the two PHCs stand apart as their grandmasters do (8.3.4: no bridge)", apart / 1e9, gms / 1e9);
	}
	// the last interface's grandmaster falls silent: its announce receipt timeout (IEEE 802.1AS-2020 10.7.3.2) is a
	// tick's work, with no frame of the peer's to follow it, and the port's new grandmaster must still be published
	b.lane[kLast].peer_on = false;
	b.run_until(14.5e9L);
	uint32_t w[MBX_PUB_GPTP_WORDS];
	published(b.model, kLast, w);
	const uint64_t now_gm = uint64_t(w[1]) << 32 | w[0];
	check(now_gm != gm[kLast] && now_gm == b.g.port[kLast].pub.gm_id,
	      last + "its grandmaster silent, the port's next grandmaster is published",
	      double(now_gm & 0xFFFFu), double(b.g.port[kLast].pub.gm_id & 0xFFFFu));
	check(b.late == 0, "SLAVE the publication follows every port change in the pass that made it", b.late, 0);
	record(b, "SLAVE");
#ifdef GPTP_SW_LCLK
	check_lclk(b, "SLAVE");
#endif
}

void run_master()
{
	Bench b;
	b.peer(0, false, -60.0L, 5'000'000.0L, 0x02AABBFFFE000001ull);
	if constexpr (kIf > 1)
		b.peer(1, false, 35.0L, 9'000'000.0L, 0x02AACCFFFE000002ull);
	b.start();
	std::vector<std::pair<double, double>> trace[kIf];
	for (int k = 1; k <= 100; k++) {
		b.run_until(k * 100e6L);
		for (unsigned i = 0; i < kIf; i++)
			trace[i].push_back({k * 0.1, b.offset_now(i)});
	}
	for (unsigned i = 0; i < kIf; i++) {
		const Lock l = lock_of(trace[i]);
		const struct gptp_port &p = b.g.port[i];
		const Peer &peer = b.lane[i].peer;
		const std::string at = "MASTER if" + std::to_string(i) + " ";
		std::printf("  [ RECORD MASTER if%u ] lock %.1f s, after it worst %.1f ns, rms %.1f ns, mean %+.2f ns, "
			    "steady %+.2f ns\n", i, l.lock, l.worst, l.rms, l.mean, l.steady);
		std::printf("[ MASTER if%u ] role %d, asCapable %d, GM %016llx, peer slave pairs %zu, lock (peer within 100 ns "
			    "of the PHC) %.1f s, then worst |offset| %.1f ns; peer's link delay %.1f ns\n", i,
			    int(gptp_port_role(&p)), int(p.pub.as_capable), static_cast<unsigned long long>(p.pub.gm_id),
			    peer.slave_offsets.size(), l.lock, l.worst, peer.delays.empty() ? -1.0 : peer.delays.back());
		for (size_t s = 0; s < trace[i].size(); s += 20)
			std::printf("    t=%4.1f s  PHC%u - peer%u = %14.1f ns\n", trace[i][s].first, i, i, trace[i][s].second);
		check(gptp_port_role(&p) == GPTP_ROLE_MASTER, at + "the port is grandmaster");
		check(p.pub.sync_ok, at + "and publishes the synchronization verdict");
		check(peer.slave_offsets.size() > 50, at + "the peer took the firmware's Sync and Follow_Up pairs",
		      double(peer.slave_offsets.size()), 50);
		check(l.lock <= 8.0, at + "the peer's clock is within 100 ns of its PHC by 8 s", l.lock, 8.0);
		check(l.worst < 100.0, at + "and stays within 100 ns", l.worst, 100.0);
		double pd = peer.delays.empty() ? -1e9 : peer.delays.back();
		check(std::fabs(pd - kLinkNs) <= 25.0, at + "the peer measures the link through the firmware's answers", pd,
		      double(kLinkNs));
	}
	check(b.late == 0, "MASTER the publication follows every port change in the pass that made it", b.late, 0);
	record(b, "MASTER");
#ifdef GPTP_SW_LCLK
	check_lclk(b, "MASTER");
#endif
}

void run_flood()
{
	Bench b;
	b.peer(0, true, 40.0L, 1'000'000'000'000.0L, 0x02AABBFFFE000001ull);
	b.lane[0].flood = true;
	b.lane[0].next_flood = 2.5e9L;   // after the lock is taken
	b.start();
	std::vector<std::pair<double, double>> trace;
	for (int k = 1; k <= 80; k++) {
		b.run_until(k * 100e6L);
		trace.push_back({k * 0.1, b.offset_now(0)});
	}
	const Lock l = lock_of(trace);
	const Lane &ln = b.lane[0];
	std::printf("  [ RECORD FLOOD if0 ] lock %.1f s, after it worst %.1f ns, rms %.1f ns, mean %+.2f ns, "
		    "steady %+.2f ns\n", l.lock, l.worst, l.rms, l.mean, l.steady);
	std::printf("[ FLOOD ] 32 Pdelay_Req every 200 ms from 2.5 s: event messages handed out %zu, committed at once %u, "
		    "refused or held frames %u, received stamped %u, unstamped %u, egress records lost %u; lock %.1f s, "
		    "then worst |offset| %.1f ns\n", ln.handed.size(), ln.admitted_event, ln.refused, b.g.rx_stamped,
		    b.g.rx_unstamped,
		    unsigned(get(b.t.ts_drop_o, 0, 16)), l.lock, l.worst);
	// mbx_model_rx's false is a refusal or a hold (#917), the held frame committed at the next refill, so the
	// firmware's own tally is the delivered count: every event message it received carried its stamp, and it
	// received no more than the tap handed out, the channel's refusals the rest
	unsigned handed = 0;
	for (const auto &f : ln.handed)
		handed += f;
	check(ln.refused > 0, "FLOOD the gptp channel refused or held the bursts' excess (its admission, 7 an interface)",
	      ln.refused, 1);
	check(b.g.rx_unstamped == 0 && b.g.rx_stamped > 0 && b.g.rx_stamped <= handed,
	      "FLOOD every event message the channel delivered reached the firmware with its own stamp",
	      double(b.g.rx_unstamped), 0);
	check(get(b.t.ts_drop_o, 0, 16) == 0, "FLOOD the answers' egress stamps all fit the unit's FIFO",
	      double(get(b.t.ts_drop_o, 0, 16)), 0);
	check(l.lock <= 8.0 && l.worst < 100.0, "FLOOD the port keeps its lock through the flood", l.worst, 100.0);
	check(b.late == 0, "FLOOD the publication follows every port change in the pass that made it", b.late, 0);
	record(b, "FLOOD");
#ifdef GPTP_SW_LCLK
	check_lclk(b, "FLOOD");
#endif
}

}  // namespace

int main(int argc, char **argv)
{
	Verilated::commandArgs(argc, argv);
	std::string only = argc > 1 && argv[1][0] != '+' ? argv[1] : "";
	csr_lat_all = std::getenv("GPTP_SW_CSR_LAT") ? std::strtoull(std::getenv("GPTP_SW_CSR_LAT"), nullptr, 10) : 0;
	launch_shift = std::getenv("GPTP_SW_LAUNCH_SHIFT") ?
			       unsigned(std::strtoul(std::getenv("GPTP_SW_LAUNCH_SHIFT"), nullptr, 10)) : 0u;
	std::printf("== PHC writes land %llu datapath edges after the firmware makes them ==\n",
		    static_cast<unsigned long long>(csr_lat_all));
#ifdef GPTP_SW_LCLK
	pd_on_lc = std::getenv("LCLK_PD") != nullptr && std::string(std::getenv("LCLK_PD")) == "1";
	std::printf("== fabric: one LocalClock and a rate and offset stage an interface (design (b), prototype); "
		    "Pdelay on the LocalClock: %s ==\n", pd_on_lc ? "yes" : "no");
#elif defined(GPTP_SW_DP)
	std::printf("== fabric: the product datapath at %u interface%s (milan_datapath N_IF_P = %u, design (a)) ==\n", kIf,
		    kIf > 1 ? "s" : "", kIf);
#else
	std::printf("== fabric: a PHC and a timestamp unit an interface (design (a)) ==\n");
#endif
	if (only.empty() || only == "slave")
		run_slave();
	if (only.empty() || only == "master")
		run_master();
	if (only.empty() || only == "flood")
		run_flood();
	std::printf("== gptp in firmware, closed loop over the mailbox model and the timestamp units: checks: %d   "
		    "failures: %d ==\n", checks, failures);
	std::printf("RESULT: %s\n", failures ? "FAIL" : "PASS");
	return failures ? 1 : 0;
}
