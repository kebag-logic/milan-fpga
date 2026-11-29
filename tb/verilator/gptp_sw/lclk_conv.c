// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// lclk_conv.c - PROTOTYPE (see lclk_conv.h).

#include "lclk_conv.h"

// the bench's planted defects (make lclk LCLK_MUTANT=n); 0 is the prototype
#ifndef LCLK_MUTANT
#define LCLK_MUTANT 0
#endif

void lclk_conv_init(struct lclk_conv *c, unsigned index, uint32_t incr, void *ctx,
		    bool (*read_anchor)(void *ctx, unsigned index, struct lclk_anchor *a))
{
	*c = (struct lclk_conv){.incr = incr, .ctx = ctx, .read_anchor = read_anchor, .index = index};
	// floor(2^88 / incr), once, by shift and subtract: incr > 2^24 (a tick over 1 ns), so it fits 64 bits
	uint64_t r = 0;
	for (unsigned bit = 89u; bit-- != 0u;) {
		r = (r << 1) | (bit == 88u ? 1u : 0u);
		c->recip <<= 1;
		if (r >= incr) {
			r -= incr;
			c->recip |= 1u;
		}
	}
	// the stage's reset: R = 0 and addend 0 from the LocalClock's zero
	c->seg[0] = (struct lclk_seg){0u, 0, 0u, 0};
	c->nseg = 1u;
}

static void queue(struct lclk_conv *c, int32_t adj)
{
	if (c->nwq == LCLK_WRITES) {
		// more writes in flight than anchors read: the oldest one's segment is lost
		for (unsigned k = 1; k < LCLK_WRITES; k++)
			c->wq[k - 1u] = c->wq[k];
		c->nwq--;
		c->skipped++;
	}
	c->wq[c->nwq++] = adj;
}

void lclk_conv_wrote_rate(struct lclk_conv *c, int32_t adj)
{
	// the stage lands a change of its addend; the same addend again is no change and lands nothing
	if (adj == c->adj_w)
		return;
	c->adj_w = adj;
	queue(c, adj);
}

void lclk_conv_wrote_step(struct lclk_conv *c)
{
	queue(c, c->adj_w);
}

void lclk_conv_wrote_anchor(struct lclk_conv *c)
{
	queue(c, c->adj_w);
}

// take every anchor that landed since the last: each is the first edge of the segment its write began
static void take(struct lclk_conv *c)
{
	struct lclk_anchor a;
	if (c->nwq == 0u || !c->read_anchor(c->ctx, c->index, &a))
		return;
	const uint8_t gens = a.gen - c->gen;   // modulo 256: the generation wraps
	unsigned moved = gens;
	if (moved == 0u)
		return;   // the write has not landed: every stamp so far is on the segments held
	c->gen = a.gen;
	bool gap = false;
	if (moved > c->nwq) {
		// an anchor the firmware did not write (or the stage's reset): resynchronise on what it says
		moved = c->nwq;
		c->skipped++;
		gap = true;
	}
	// the latch holds the latest anchor only: when more than one landed, the segments between are lost, and with
	// them where the segment before ends, so no older segment may convert a stamp past this anchor
	if (moved > 1u) {
		c->skipped += moved - 1u;
		gap = true;
	}
	const int32_t adj = c->wq[moved - 1u];
	for (unsigned k = moved; k < c->nwq; k++)
		c->wq[k - moved] = c->wq[k];
	c->nwq -= moved;
	for (unsigned k = LCLK_SEGS - 1u; k > 0u; k--)
		c->seg[k] = c->seg[k - 1u];
	c->seg[0] = (struct lclk_seg){a.lc, a.r_ns, a.r_frac, adj};
	if (gap)
		c->nseg = 1u;   // a stamp before this anchor is refused, never converted across the gap
	else if (c->nseg < LCLK_SEGS)
		c->nseg++;
	c->anchors++;
}

// a stamp before a segment's anchor: the LocalClock's difference, modulo 2^64, is negative
static bool before(uint64_t lc, uint64_t anchor)
{
	return ((lc - anchor) >> 63) != 0u;
}

// the high 64 bits of a * b, and bit 63 of the low half (the rounding bit), by 32-bit limbs: RV32IM's mul and
// mulhu, no helper
static uint64_t mulhi(uint64_t a, uint64_t b, unsigned *half)
{
	const uint64_t low = 0xFFFFFFFFu;
	const uint64_t al = a & low;
	const uint64_t ah = a >> 32;
	const uint64_t bl = b & low;
	const uint64_t bh = b >> 32;
	const uint64_t ll = al * bl;
	const uint64_t lh = al * bh;
	const uint64_t hl = ah * bl;
	const uint64_t hh = ah * bh;
	const uint64_t mid = (ll >> 32) + (lh & low) + (hl & low);
	*half = (unsigned)((mid >> 31) & 1u);
	return hh + (lh >> 32) + (hl >> 32) + (mid >> 32);
}

bool lclk_conv_time(struct lclk_conv *c, uint64_t lc, uint64_t *ns)
{
	take(c);
	// the newest segment at or before the stamp: the stage's R was linear from that anchor to it
	unsigned k = 0;
#if LCLK_MUTANT != 1   // planted: every stamp on the newest segment
	while (k < c->nseg && before(lc, c->seg[k].lc))
		k++;
#endif
	if (k == c->nseg) {
		c->refused++;
		return false;
	}
	const struct lclk_seg *s = &c->seg[k];
	const uint64_t d = lc - s->lc;
	// within 2^45 ns (9.7 h) of its anchor: the tick count stays exact and n * adj inside 64 bits
	if (d >= (UINT64_C(1) << 45)) {
		c->refused++;
		return false;
	}
	// the ticks since the anchor, to the nearest: exact on a tick, within half a tick between two
	unsigned half;
	const uint64_t n = LCLK_MUTANT == 3 ? 0u : mulhi(d, c->recip, &half) + half;   // planted 3: no rate term
	// R gained the addend each of them: the full sum's floor is the stage's own integer ns
	const int64_t frac = s->r_frac;
	const int64_t ticks = n;   // n < 2^45
	const int64_t f = (LCLK_MUTANT == 2 ? 0 : frac) + ticks * s->adj;   // planted 2
	const uint64_t r_ns = s->r_ns;        // two's complement: the sum is modulo 2^64, as the stage's
	const uint64_t carry = f >> 24;       // the floor, arithmetic
	*ns = lc + r_ns + carry;
	c->converted++;
	c->older += k > 0u;
	return true;
}
