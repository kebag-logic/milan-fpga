// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// lclk_conv.h - PROTOTYPE, not shipping firmware (#962 round 1, docs/design/SECOND_MAC.md, design (b)).
//
// The firmware half of a rate and offset stage (KL_ptp_rate_stage.sv): the segments of one interface's time
// against the LocalClock, one an anchor, and the conversion of a LocalClock stamp into that interface's time.
// C11, no floating point, no heap, no 64-bit divide from libgcc (the split's RV32IM hart refuses them). A
// conversion divides nothing: it counts the LocalClock's ticks with a reciprocal of the tick, taken once at init,
// and the stage's R gains exactly that count times the addend.
#ifndef LCLK_CONV_H
#define LCLK_CONV_H

#include <stdbool.h>
#include <stdint.h>

#define LCLK_SEGS 4u      // segments kept: a stamp older than the oldest is refused
#define LCLK_WRITES 4u    // writes not yet anchored, at most

// an anchor as the stage latched it: the LocalClock and R on the first edge of a segment, and its generation
struct lclk_anchor {
	uint64_t lc;          // integer ns
	int64_t r_ns;         // R's integer ns (two's complement)
	uint32_t r_frac;      // R's fraction, Q0.24
	uint8_t gen;
};

struct lclk_seg {
	uint64_t lc;
	int64_t r_ns;
	uint32_t r_frac;
	int32_t adj;          // the addend in effect from the anchor on
};

struct lclk_conv {
	uint32_t incr;                    // the LocalClock's nominal step, Q8.24 ns a tick (PTP_INCR)
	uint64_t recip;                   // floor(2^88 / incr): ticks of d ns = (d * recip) / 2^64, rounded
	struct lclk_seg seg[LCLK_SEGS];
	unsigned nseg;                    // valid segments, newest at seg[0]
	int32_t adj_w;                    // the addend last written
	int32_t wq[LCLK_WRITES];          // the addend each write not yet anchored leaves in effect, oldest first
	unsigned nwq;
	uint8_t gen;                      // the last anchor generation taken
	void *ctx;
	bool (*read_anchor)(void *ctx, unsigned index, struct lclk_anchor *a);
	unsigned index;
	// the record
	uint32_t anchors;                 // anchors taken
	uint32_t skipped;                 // anchors that moved past before they were read (a segment lost)
	uint32_t refused;                 // stamps older than every segment, or too far from theirs
	uint32_t converted;
	uint32_t older;                   // converted on a segment before the newest: a write landed after the stamp
};

void lclk_conv_init(struct lclk_conv *c, unsigned index, uint32_t incr, void *ctx,
		    bool (*read_anchor)(void *ctx, unsigned index, struct lclk_anchor *a));
// after the HAL wrote the stage: a new addend (step false), or a step (the addend unchanged); either lands once
void lclk_conv_wrote_rate(struct lclk_conv *c, int32_t adj);
void lclk_conv_wrote_step(struct lclk_conv *c);
// after the HAL strobed an anchor with no change: it lands once too, the addend unchanged
void lclk_conv_wrote_anchor(struct lclk_conv *c);
// the interface's time of a LocalClock stamp; false when no segment holds it
bool lclk_conv_time(struct lclk_conv *c, uint64_t lc, uint64_t *ns);

#endif
