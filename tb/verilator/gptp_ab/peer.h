// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// peer.h - the station at the other end of the link: its clocks, its frames, and its servo when it is the slave.
// Written apart from the plane, from IEEE 802.1AS-2011 and Milan v1.2 Table 4.1.
#pragma once

#include <cmath>
#include <cstddef>
#include <cstdint>
#include <vector>

using Ps = int64_t;                  // the bench's time, in ps
using Bytes = std::vector<uint8_t>;  // a frame from its destination address on, without FCS
using Real = long double;            // ns of a clock that starts far from 0 needs more than 53 bits

constexpr Ps kNs = 1000;
constexpr Ps kUs = 1000 * kNs;
constexpr Ps kMs = 1000 * kUs;
constexpr Ps kSec = 1000 * kMs;

// messageType
constexpr unsigned kSync = 0x0;
constexpr unsigned kPdelayReq = 0x2;
constexpr unsigned kPdelayResp = 0x3;
constexpr unsigned kFollowUp = 0x8;
constexpr unsigned kPdelayRespFollowUp = 0xA;
constexpr unsigned kAnnounce = 0xB;
inline const char *name_of(unsigned type)
{
	switch (type) {
	case kSync: return "Sync";
	case kPdelayReq: return "Pdelay_Req";
	case kPdelayResp: return "Pdelay_Resp";
	case kFollowUp: return "Follow_Up";
	case kPdelayRespFollowUp: return "Pdelay_Resp_Follow_Up";
	case kAnnounce: return "Announce";
	default: return "message";
	}
}
// places in a frame, from the destination address
constexpr size_t kType = 14;
constexpr size_t kLength = 16;
constexpr size_t kDomain = 18;
constexpr size_t kFlags = 20;
constexpr size_t kCorrection = 22;
constexpr size_t kSourcePort = 34;
constexpr size_t kSequence = 44;
constexpr size_t kBody = 48;
constexpr size_t kRequestingPort = 58;
constexpr size_t kTlv = 58;         // of a Follow_Up
constexpr size_t kGrandmaster = 67;  // of an Announce: grandmasterIdentity
constexpr size_t kRateOffset = 68;  // in it: cumulativeScaledRateOffset

inline void put_be(Bytes &f, size_t at, uint64_t v, unsigned n)
{
	for (unsigned i = 0; i < n; i++)
		f[at + i] = uint8_t(v >> (8 * (n - 1 - i)));
}
inline uint64_t get_be(const Bytes &f, size_t at, unsigned n)
{
	uint64_t v = 0;
	for (unsigned i = 0; i < n; i++)
		v = v << 8 | f[at + i];
	return v;
}
inline unsigned type_of(const Bytes &f) { return f[kType] & 0xFu; }
inline uint16_t sequence_of(const Bytes &f) { return uint16_t(get_be(f, kSequence, 2)); }

// The least messageLength of a type (IEEE 802.1AS-2011 11.4.3 to 11.4.7, 10.5.3); of others the header.
inline size_t least_length(unsigned type)
{
	switch (type) {
	case kSync: return 44;
	case kPdelayReq:
	case kPdelayResp:
	case kPdelayRespFollowUp: return 54;
	case kFollowUp:
	case kAnnounce: return 76;
	default: return 34;
	}
}
// Is this a whole message of the one gPTP domain? The one place that decides: no reader sees a frame that is not.
inline bool whole(const Bytes &f)
{
	if (f.size() < 14 + 34 || get_be(f, 12, 2) != 0x88F7 || f[kType] >> 4 != 1 || (f[kType + 1] & 0xF) != 2)
		return false;
	if (get_be(f, 0, 6) != 0x0180C200000E || f[kDomain] != 0)  // 11.3.4 and 10.4.3; the domain is 0 (8.1)
		return false;
	// messageLength says where it ends (11.4.2.2), and nothing behind that end is part of it
	const unsigned type = type_of(f);
	const size_t length = get_be(f, kLength, 2);
	if (length < least_length(type) || f.size() < 14 + length)
		return false;
	if ((type == kSync || type == kPdelayResp) && !(f[kFlags] & 0x02))  // twoStepFlag (Table 11-4)
		return false;
	// the nanoseconds of a timestamp are below 10^9 (6.3.3.4); these three carry one
	const bool timed = type == kFollowUp || type == kPdelayResp || type == kPdelayRespFollowUp;
	if (timed && get_be(f, kBody + 6, 4) >= 1000000000u)
		return false;
	// a Follow_Up has its information TLV (11.4.4.3)
	return type != kFollowUp || (get_be(f, kTlv, 4) == 0x0003001C && get_be(f, kTlv + 4, 6) == 0x0080C2000001);
}

struct PortIdentity {
	uint64_t clock;
	uint16_t port;
	bool operator==(const PortIdentity &o) const { return clock == o.clock && port == o.port; }
};
inline PortIdentity port_at(const Bytes &f, size_t at) { return {get_be(f, at, 8), uint16_t(get_be(f, at + 8, 2))}; }

// correctionField: signed, in ns times 2^16 (IEEE 802.1AS-2011 11.4.2.4)
inline Real correction_of(const Bytes &f) { return Real(int64_t(get_be(f, kCorrection, 8))) / 65536; }
// A frame's time is its timestamp, in whole ns, and its correction (11.2.15.2.4, 11.4.4.2.1).
inline Real time_of(const Bytes &f)
{
	return Real(get_be(f, kBody, 6) * 1000000000u + get_be(f, kBody + 6, 4)) + correction_of(f);
}
// `time` as a timestamp that is `corrected` ns before it, cut to whole ns, and the rest as the correction
inline void put_time(Bytes &f, Real time, Real corrected = 0)
{
	const uint64_t stamp = uint64_t(std::floor(time - corrected));
	put_be(f, kBody, stamp / 1000000000u, 6);
	put_be(f, kBody + 6, stamp % 1000000000u, 4);
	put_be(f, kCorrection, uint64_t(int64_t(std::floor((time - Real(stamp)) * 65536))), 8);
}

// A clock: its time at one instant of the bench, and its rate from there on.
class Clock
{
public:
	Clock() = default;
	Clock(Real start_ns, Real ppm) : base_(start_ns), rate_(1 + ppm * 1e-6L) {}
	Real at(Ps t) const { return base_ + Real(t - since_) / kNs * (rate_ + trim_); }
	Real rate() const { return rate_ + trim_; }
	void step(Ps t, Real delta_ns) { rebase(t); base_ += delta_ns; }
	void trim(Ps t, Real correction) { rebase(t); trim_ = correction; }

private:
	void rebase(Ps t)
	{
		base_ = at(t);
		since_ = t;
	}
	Real base_ = 0;
	Real rate_ = 1;
	Real trim_ = 0;
	Ps since_ = 0;
};

// The grandmaster that the peer announces, itself or one behind it.
struct Grandmaster {
	uint64_t id = 0;
	uint8_t priority1 = 100;
	uint16_t steps_removed = 0;
	uint16_t time_base = 0;  // gmTimeBaseIndicator
	Clock clock;             // the time that its Sync carries
	Real residence = 0;      // ns from its own Sync to the peer's; it travels in the correction
};

// The frames that the peer sends.
class PeerFrames
{
public:
	explicit PeerFrames(const PortIdentity &port) : port_(port) {}

	Bytes sync(uint16_t seq) const
	{
		Bytes f = message(kSync, 44, seq, 0, -3);
		f[kFlags] = 0x02;  // twoStepFlag
		return f;
	}
	// `sent` is the grandmaster's time when the Sync left; `local_rate` is the rate of the peer's own oscillator
	Bytes follow_up(uint16_t seq, const Grandmaster &gm, Real sent, Real local_rate) const
	{
		Bytes f = message(kFollowUp, 76, seq, 2, -3);
		put_time(f, sent, gm.residence);
		put_be(f, kTlv, 0x0003001C, 4);  // organization extension, 28 octets
		put_be(f, kTlv + 4, 0x0080C2000001, 6);
		const Real ratio = gm.clock.rate() / local_rate - 1;
		put_be(f, kRateOffset, uint32_t(int32_t(std::floor(ratio * 0x1p41L))), 4);  // 11.4.4.3.6
		put_be(f, 72, gm.time_base, 2);
		return f;
	}
	Bytes announce(uint16_t seq, const Grandmaster &gm) const
	{
		const unsigned path = gm.steps_removed ? 2 : 1;
		Bytes f = message(kAnnounce, 68 + 8 * path, seq, 5, 0);
		f[kFlags + 1] = 0x08;  // ptpTimescale, Table 10-6
		f[61] = gm.priority1;
		put_be(f, 62, 0xF822436A, 4);  // clockClass 248, clockAccuracy 0x22, variance 0x436A
		f[66] = 248;                   // priority2
		put_be(f, 67, gm.id, 8);
		put_be(f, 75, gm.steps_removed, 2);
		f[77] = 0xA0;  // timeSource: internal oscillator
		put_be(f, 78, 0x0008, 2);
		put_be(f, 80, 8 * path, 2);
		put_be(f, 82, gm.id, 8);
		if (path == 2)
			put_be(f, 90, port_.clock, 8);
		return f;
	}
	Bytes pdelay_req(uint16_t seq) const { return message(kPdelayReq, 54, seq, 5, 0); }
	Bytes pdelay_resp(const Bytes &request, Real received) const
	{
		Bytes f = answer(kPdelayResp, request, received);
		f[kFlags] = 0x02;
		return f;
	}
	Bytes pdelay_resp_follow_up(const Bytes &request, Real sent) const
	{
		return answer(kPdelayRespFollowUp, request, sent);
	}

private:
	Bytes message(unsigned type, unsigned length, uint16_t seq, uint8_t control, int8_t log_interval) const
	{
		Bytes f(14 + length, 0);
		put_be(f, 0, 0x0180C200000E, 6);
		put_be(f, 6, 0x02AABB000001, 6);
		put_be(f, 12, 0x88F7, 2);
		f[kType] = uint8_t(0x10 | type);
		f[15] = 0x02;
		put_be(f, kLength, length, 2);
		put_be(f, kSourcePort, port_.clock, 8);
		put_be(f, kSourcePort + 8, port_.port, 2);
		put_be(f, kSequence, seq, 2);
		f[46] = control;
		f[47] = uint8_t(log_interval);
		return f;
	}
	Bytes answer(unsigned type, const Bytes &request, Real time) const
	{
		Bytes f = message(type, 54, sequence_of(request), 5, 0x7F);
		put_time(f, time);
		std::copy_n(request.begin() + kSourcePort, 10, f.begin() + kRequestingPort);
		return f;
	}
	PortIdentity port_;
};

// The peer's servo as a slave: a step above 20 us, else half of the offset and a tenth into the integral, a pair.
class PeerServo
{
public:
	void pair(Ps t, Real offset_ns, Clock &clock)
	{
		constexpr Real kInterval = 125e6L;
		if (std::fabs(double(offset_ns)) > 20000) {
			clock.step(t, -offset_ns);
			return;
		}
		integral_ += 0.1L * offset_ns / kInterval;
		clock.trim(t, -0.5L * offset_ns / kInterval - integral_);
	}

private:
	Real integral_ = 0;
};
