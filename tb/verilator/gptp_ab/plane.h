// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// plane.h - what the judge sees of an implementation of gPTP, and how the fabric plane shows it.
//
// The judge (judge.h) reads the wire, the PHC and these three things, and nothing else of the implementation:
//
//   Stamp      the time that it takes for a frame that arrived, and for a Pdelay_Req or a Sync that left
//   a drop     a received frame that it did not take, and says so
//   Published  what it says of itself
//
// Another implementation gives the same three. Software has them at its own port: the time of each received and of
// each sent frame is in a record, with a bit that says if it is valid. The judge calls a frame `unstamped` by two
// rules:
//
//   a Pdelay_Req that left   its stamp comes later than 15 ms after it left, or never
//   a frame that arrived     its stamp never comes. When it comes is not judged; a frame of the run's last 15 ms may
//                            still be without one
//
// The 15 ms are this bench's choice: Milan's 15 ms are for an answer, not for a stamp, so an implementation that reads
// its record later is not wrong for it, and this number is then to be made longer.
#pragma once

#include <deque>
#include <functional>
#include <utility>

#include "bench.h"

struct Stamp {
	bool sent;          // of a frame that left; else of one that arrived
	unsigned type;
	uint16_t sequence;
	Real ns;            // a time of the PHC
	bool valid;         // false: "no time can be given"
};

struct Published {
	Ps t = 0;           // since when
	uint64_t gm = 0;
	bool grandmaster = false;
	bool as_capable = false;
	bool tu = false;
	bool same(const Published &o) const
	{
		return gm == o.gm && grandmaster == o.grandmaster && as_capable == o.as_capable && tu == o.tu;
	}
};

class Plane
{
public:
	explicit Plane(const Bench &bench) : bench_(bench) {}

	std::function<void(const Stamp &)> on_stamp;
	std::function<void(const Bytes &)> on_drop;  // empty: a drop of no frame that is known

	Published published() const
	{
		const Vtb_gptp_ab &d = bench_.dut();
		return {bench_.now(), d.gm_id_o, bool(d.flags_o >> 1 & 1), bool(d.flags_o >> 2 & 1), bool(d.tu_o)};
	}
	double delay_ns() const { return double(int32_t(bench_.dut().pdelay_ns_o)); }

	// after each datapath clock
	void watch()
	{
		const Vtb_gptp_ab &d = bench_.dut();
		if (d.arrival_v_o) {
			const Bytes &f = bench_.last_received();
			on_stamp({false, type_of(f), sequence_of(f), Real(d.arrival_ns_o), true});
			unread_.push_back(f);
		}
		if (d.sent_v_o)
			on_stamp({true, d.sent_type_o, d.sent_seq_o, Real(d.sent_ns_o), bool(d.sent_ok_o)});
		if (d.parse_v_o && !unread_.empty()) {
			read_before_ = std::exchange(read_, std::move(unread_.front()));
			read_at_ = bench_.now();
			unread_.pop_front();
		}
		// The plane counts its drops and does not name them. The tap's are of the frame that arrives. The others are of
		// the frame that the parser reads: one takes it 60 clocks and more, and a drop is counted within 10 after its
		// last octet, when the next frame may have begun.
		for (; tap_drops_ < d.tap_drop_o; tap_drops_++)
			on_drop(bench_.last_received());
		for (const int drops = d.rx_drop_o + d.ev_drop_o; read_drops_ < drops; read_drops_++)
			on_drop(bench_.now() - read_at_ > 10 * kDpPeriod ? read_ : read_before_);
	}

private:
	const Bench &bench_;
	std::deque<Bytes> unread_;  // frames that have a stamp and wait for the parser
	Bytes read_;                // the frame that the parser reads, since when, and the one before it
	Ps read_at_ = 0;
	Bytes read_before_;
	int tap_drops_ = 0;
	int read_drops_ = 0;
};
