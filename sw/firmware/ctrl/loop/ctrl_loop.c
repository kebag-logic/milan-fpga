// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// ctrl_loop.c - the bare-metal event loop (see ctrl_loop.h).

#include "ctrl_loop.h"

#include <string.h>

#include "mbx_hal.h"
#include "mbx_wire.h"

void ctrl_loop_init(struct ctrl_loop *l)
{
	memset(l, 0, sizeof *l);
}

bool ctrl_loop_bind_rx(struct ctrl_loop *l, unsigned ch, ctrl_rx_fn fn, void *ctx)
{
	if (ch >= MBX_N_CH || fn == NULL) {
		return false;
	}
	l->rx[ch].fn = fn;
	l->rx[ch].ctx = ctx;
	return true;
}

void ctrl_loop_set_rx_ready(struct ctrl_loop *l, unsigned ch, bool (*ready)(void *ctx))
{
    if (ch < MBX_N_CH) {
        l->rx[ch].ready = ready;
    }
}

#ifdef CTRL_LOOP_ADMISSION
void ctrl_loop_set_rx_cost(struct ctrl_loop *l, unsigned ch, uint32_t cost_us)
{
	if (ch < MBX_N_CH) {
		l->rx[ch].cost_us = cost_us;
	}
}
#endif

bool ctrl_loop_add_sink(struct ctrl_loop *l, ctrl_event_fn fn, void *ctx)
{
	if (l->n_sinks >= CTRL_LOOP_MAX_SINKS || fn == NULL) {
		return false;
	}
	l->sinks[l->n_sinks].fn = fn;
	l->sinks[l->n_sinks].ctx = ctx;
	l->n_sinks++;
	return true;
}

bool ctrl_loop_add_tick(struct ctrl_loop *l, ctrl_tick_fn fn)
{
	if (l->n_ticks >= CTRL_LOOP_MAX_TICKS || fn == NULL) {
		return false;
	}
	l->ticks[l->n_ticks++] = fn;
	return true;
}

bool ctrl_loop_add_poll(struct ctrl_loop *l, ctrl_poll_fn fn, void *ctx)
{
	if (l->n_polls >= CTRL_LOOP_MAX_POLLS || fn == NULL) {
		return false;
	}
	l->polls[l->n_polls].fn = fn;
	l->polls[l->n_polls].ctx = ctx;
	l->n_polls++;
	return true;
}

bool ctrl_loop_set_step(struct ctrl_loop *l, ctrl_step_fn fn, void *ctx, ctrl_clock_fn clock, void *clock_ctx)
{
	if (l->step != NULL || fn == NULL || clock == NULL) {
		return false;
	}
	l->step = fn;
	l->step_ctx = ctx;
	l->clock = clock;
	l->clock_ctx = clock_ctx;
	return true;
}

bool ctrl_loop_set_retry(struct ctrl_loop *l, ctrl_retry_fn fn, ctrl_retry_aged_fn aged, void *ctx)
{
	if (l->retry != NULL || fn == NULL || aged == NULL) {
		return false;
	}
	l->retry = fn;
	l->retry_aged = aged;
	l->retry_ctx = ctx;
	return true;
}

bool ctrl_loop_set_settle(struct ctrl_loop *l, ctrl_settle_fn fn, void *ctx)
{
	if (l->settle != NULL || fn == NULL) {
		return false;
	}
	l->settle = fn;
	l->settle_ctx = ctx;
	return true;
}

bool ctrl_loop_set_transmit(struct ctrl_loop *l, ctrl_transmit_fn fn, ctrl_transmit_aged_fn aged, void *ctx)
{
	if (l->transmit != NULL || fn == NULL || aged == NULL) {
		return false;
	}
	l->transmit = fn;
	l->transmit_aged = aged;
	l->transmit_ctx = ctx;
	return true;
}

bool ctrl_loop_open(struct ctrl_loop *l, uint64_t entity_id, const uint64_t own_mac[MBX_N_IF])
{
	if (!mbx_open()) {
		return false;
	}
	uint32_t open = 0;
	for (unsigned ch = 0; ch < MBX_N_CH; ++ch) {
		if (l->rx[ch].fn != NULL) {
			open |= 1u << ch;
		}
	}
	mbx_filter_set_own_eid(entity_id);
	for (unsigned i = 0; i < MBX_N_IF; ++i) {
		(void)mbx_filter_set_own_mac(i, own_mac[i]);    // every i is an interface of the contract
	}
	mbx_irq_enable(mbx_place(open, MBX_IRQ_ENABLE_RX_LSB, MBX_IRQ_ENABLE_RX_WIDTH) |
		       mbx_place(1u, MBX_IRQ_ENABLE_EVT_LSB, MBX_IRQ_ENABLE_EVT_WIDTH));
	mbx_tick_enable(l->n_ticks > 0u);
	mbx_filter_open(open);
	return true;
}

// Dispatch owed centiseconds, at most `budget`; returns how many.
static uint32_t dispatch_ticks(struct ctrl_loop *l, uint32_t budget)
{
	uint32_t count = l->ticks_owed < budget ? l->ticks_owed : budget;
	for (uint32_t k = 0; k < count; ++k) {
		for (unsigned i = 0; i < l->n_ticks; ++i) {
			l->ticks[i]();
		}
	}
	l->ticks_owed -= count;
	l->stats.ticks += count;
	l->step_age += count;
	return count;
}

static unsigned service_events(struct ctrl_loop *l)
{
	struct mbx_event ev;
	unsigned n = 0;
	// THE DRAIN's order, read before the events: a record before RX_HEAD now follows only events posted by now
	const uint16_t mark = l->drain_ch != 0u ? mbx_rx_mark(l->drain_ch - 1u) : 0u;
	uint32_t ticked = dispatch_ticks(l, CTRL_LOOP_TICKS_PER_PASS);
	while (n < CTRL_LOOP_EVENTS_PER_PASS && mbx_event_take(&ev)) {
		if (ev.type == MBX_EV_TYPE_TICK) {
			l->ticks_owed += ev.tick_count;
			ticked += dispatch_ticks(l, CTRL_LOOP_TICKS_PER_PASS - ticked);
		}
		for (unsigned i = 0; i < l->n_sinks; ++i) {
			l->sinks[i].fn(l->sinks[i].ctx, &ev);
		}
		n++;
	}
	l->stats.events += n;
	// THE TICK's cap: a pass that dispatched a centisecond takes CTRL_LOOP_RX_PER_TICK_PASS records of a channel
	l->rx_cap = ticked != 0u ? CTRL_LOOP_RX_PER_TICK_PASS : CTRL_LOOP_RX_PER_PASS;
	// THE DRAIN's order: a pass that emptied the ring has taken every event posted before the mark
	l->events_left = n == CTRL_LOOP_EVENTS_PER_PASS;
	if (!l->events_left) {
		l->rx_order = mark;
	}
	return n;
}

// A channel's records, in this pass, at most l->rx_cap (THE TICK), and past it to `most` while the clock has not
// passed `stop`: tier 1's first channel to CTRL_LOOP_DRAIN_RECORDS while the pass has spent at most CTRL_LOOP_DRAIN_US,
// THE DRAIN's channel while its slice holds a record (THE TIERS); with no clock bound, the cap. Its bit of rx_left says
// whether the take ended on a limit, records left, or on an empty ring or a module not ready, none it would take.
// THE DRAIN's `stop` leaves the unit: a record past the unit's charge (drain_charge) waits for a slice that holds it,
// unless it is alone, the first record of a slice `alone` admits (#977).
static unsigned service_rx(struct ctrl_loop *l, unsigned ch, unsigned most, uint32_t stop, bool alone)
{
	unsigned n = 0;
	const bool charged = ch + 1u == l->drain_ch && l->drain_charge != NULL;
	l->rx_left |= 1u << ch;
	for (unsigned k = 0; k < most; ++k) {
		uint32_t now = 0u;
		if (k >= l->rx_cap) {
			if (l->clock == NULL || l->rx_held) {
				break;
			}
			now = l->clock(l->clock_ctx);
			if ((int32_t)(stop - now) < 0) {
				break;
			}
		}
		if (l->rx[ch].ready != NULL && !l->rx[ch].ready(l->rx[ch].ctx)) {
			l->rx_left &= ~(1u << ch);
			break;
		}
		// every record's charge is read, and the record waits, its bit kept, while the slice holds less than it at the
		// clock's read above and it is not alone in it
		if (charged && k >= l->rx_cap) {
			const unsigned charge = l->drain_charge(l->rx[ch].ctx);
			if (!(alone && n == 0u) && (int32_t)(stop + CTRL_LOOP_SRP_UNIT_US - charge - now) < 0) {
				break;
			}
		}
#ifdef CTRL_LOOP_ADMISSION
		// THE ADMISSION: a record with a stated cost starts only while the pass's remaining share holds it; otherwise
		// it waits, its bit kept, for a later pass. Past the cap the take has just read the clock above, so that read
		// is the one admitted against; within the cap nothing has read it for this record, so it is read here
		if (l->rx[ch].cost_us != 0u && l->clock != NULL) {
			now = k >= l->rx_cap ? now : l->clock(l->clock_ctx);
			if ((int32_t)(l->deadline - now - l->rx[ch].cost_us) < 0) {
				break;
			}
		}
#endif
		enum mbx_status st = mbx_rx_take(ch, &l->frame);
		if (st == MBX_STATUS_EMPTY) {
			l->rx_left &= ~(1u << ch);
			break;
		}
		if (st == MBX_STATUS_BAD) {
			l->stats.rx_bad++;
			continue;
		}
		l->rx[ch].fn(l->rx[ch].ctx, &l->frame);
		n++;
	}
	l->stats.rx_records += n;
	// a channel that took all it may may have left records: the next passes given whole stand back from them
	l->backlog = l->backlog || (n != 0u && n >= l->rx_cap);
	return n;
}

_Static_assert(CTRL_LOOP_SHARE_US == 2000u, "THE SHARE is not amended");
_Static_assert(CTRL_LOOP_SLICE_US <= CTRL_LOOP_SHARE_US - CTRL_LOOP_SHARE_MARGIN_US, "a slice must fit THE SHARE");
_Static_assert(CTRL_LOOP_BUILD_ONE_PASS_US <= CTRL_LOOP_SLICE_US && CTRL_LOOP_SRP_UNIT_US <= CTRL_LOOP_SLICE_US,
	       "a slice must hold one of each tier-2 unit, or it never starts one");
_Static_assert(!CTRL_LOOP_SHAPE(1u, 2u, 2u) || CTRL_LOOP_TX_MS <= CTRL_LOOP_TX_BOUND_MS,
	       "an MRPDU a timer owes must keep the MRP timer budget");

// Whether channel ch holds a record its module would take now: one waits, and its module is ready (THE TIERS).
static bool holds(const struct ctrl_loop *l, unsigned ch)
{
	return l->rx[ch].fn != NULL && (l->rx[ch].ready == NULL || l->rx[ch].ready(l->rx[ch].ctx)) &&
	       mbx_rx_waiting(ch, mbx_rx_mark(ch));
}

// Whether channel ch states the cost of its records (THE ADMISSION); such a channel is served last of tier 1, out of
// the rotation. No channel does in an image built without gPTP in firmware, where THE ADMISSION is not compiled.
static bool stated(const struct ctrl_loop *l, unsigned ch)
{
#ifdef CTRL_LOOP_ADMISSION
	return l->rx[ch].cost_us != 0u;
#else
	(void)l;
	(void)ch;
	return false;
#endif
}

// Whether tier 1 holds a record: any bound channel but THE DRAIN's (THE TIERS).
static bool tier1_holds(const struct ctrl_loop *l)
{
	for (unsigned ch = 0; ch < MBX_N_CH; ++ch) {
		if (ch + 1u != l->drain_ch && holds(l, ch)) {
			return true;
		}
	}
	return false;
}

// THE RETRY's round, a slice of tier 2 ending at `end` (THE TIERS), told what it has left under the margin, in
// microseconds: a whole slice with no clock bound.
static bool round_of(struct ctrl_loop *l, uint32_t end)
{
	const int32_t left = (l->clock != NULL ? (int32_t)(end - l->clock(l->clock_ctx)) : (int32_t)CTRL_LOOP_SLICE_US) -
			     (int32_t)CTRL_LOOP_SHARE_MARGIN_US;
	l->stats.retry_passes++;
	return l->retry(l->retry_ctx, left > 0 ? (unsigned)left : 0u);
}

// The end of a slice that starts now, or the pass's deadline if that comes first (THE TIERS).
static uint32_t slice_end(const struct ctrl_loop *l, uint32_t deadline)
{
	const uint32_t end = l->clock != NULL ? l->clock(l->clock_ctx) + CTRL_LOOP_SLICE_US : deadline;
	return (int32_t)(deadline - end) < 0 ? deadline : end;
}

// Whether a pass given whole may follow another: input it would keep from a record or from its centisecond may not
// wait on more than one (THE DRAIN and THE TRANSMIT's bounds).
static bool whole_runs(const struct ctrl_loop *l)
{
	return l->whole < CTRL_LOOP_WHOLE_RUN && (!l->backlog || l->retry_firm) && !l->events_left &&
	       (l->drain_ch == 0u || !mbx_rx_waiting(l->drain_ch - 1u, mbx_rx_mark(l->drain_ch - 1u)));
}

unsigned ctrl_loop_service(struct ctrl_loop *l)
{
	// THE SHARE's deadline, read as the pass starts
	uint32_t deadline = l->clock != NULL ? l->clock(l->clock_ctx) + CTRL_LOOP_SHARE_US : 0u;
#ifdef CTRL_LOOP_ADMISSION
	l->deadline = deadline;
#endif
	// A pass given whole stands after an ordinary one, and after another only as whole_runs says, and each is one
	// input's wait: THE TRANSMIT's build first, then THE STEP, then THE RETRY, which fills what the other two leave of
	// the slice when it is aged. The build and the round are tier 2, a slice from the pass's start: taken after an
	// ordinary pass whose tier 1 left no record it would take, or after a pass given whole while tier 1 holds none, so
	// tier 1 is served between two slices and a record waits for one at most; the round only once THE DRAIN's channel
	// is served too (SRP first). A queue's first notice is tier 1's, a round of one whatever either holds (THE TIERS)
	if (l->run != 0u || whole_runs(l)) {
		const bool tier2 = l->run != 0u ? l->tier1_done :
				   (l->retry == NULL && l->transmit == NULL) || !tier1_holds(l);
		l->round_one = !(l->run != 0u ? l->drained : tier2);
		const bool round = l->retry != NULL && (!l->round_one || l->retry_first) && l->retry_aged(l->retry_ctx);
		const bool stepping = l->step != NULL && l->step_age > CTRL_LOOP_STEP_AGE;
		uint32_t end = deadline - CTRL_LOOP_SHARE_US + CTRL_LOOP_SLICE_US;
		bool given = true;
		if (tier2 && l->transmit != NULL && l->transmit_aged(l->transmit_ctx)) {
			l->transmit(l->transmit_ctx, CTRL_LOOP_BUILD_MOST);
			l->stats.transmit_passes++;
		} else if (stepping) {
			l->step_age = 0u;
			(void)l->step(l->step_ctx, deadline);
			l->stats.aged_passes++;
			end = slice_end(l, deadline);
		} else {
			given = round;
		}
		if (round) {
			(void)round_of(l, end);
		}
		if (given) {
			l->stats.passes++;
			l->run = 0u;
			l->whole++;
			return 1u;
		}
	}
	// THE SETTLE: the record a pass before took, its deferred work first (#977)
	const bool settled = l->settle != NULL && l->settle(l->settle_ctx);
	const uint32_t ticks = l->stats.ticks;
	const uint32_t taken = l->stats.rx_records;
	unsigned work = service_events(l);
	l->backlog = false;
	// THE TIERS, tier 1: its first channel's records (AECP's), past CTRL_LOOP_RX_PER_PASS to CTRL_LOOP_DRAIN_RECORDS
	// while the pass has spent at most CTRL_LOOP_DRAIN_US
	const uint32_t start = deadline - CTRL_LOOP_SHARE_US;
	l->rx_left = 0u;
	work += l->first_ch != 0u ? service_rx(l, l->first_ch - 1u, CTRL_LOOP_DRAIN_RECORDS, start + CTRL_LOOP_DRAIN_US,
					      false) : 0u;
#ifdef CTRL_LOOP_ADMISSION
	const bool open = l->rx_left == 0u;   // tier 1's first channel left no record it would take
	const unsigned due = l->rx_cap;       // a channel's due this pass (THE TICK)
#endif
	// Then, once the first channel's take left no record it would take, every other tier-1 channel's: each its due, then
	// what the pass has left, a record of each channel in turn: passes given whole may stand between two, and a pass that
	// takes few records would leave them waiting on the next. Each pass starts one channel on, so the channel the pass's
	// time runs out at is each in turn, not the last every time
	for (unsigned most = l->rx_cap, sweep = l->rx_left == 0u; sweep != 0u; most = 1u) {
		sweep = 0u;
		for (unsigned k = 0, ch = l->rx_from; k < MBX_N_CH; ++k, ch = ch + 1u < MBX_N_CH ? ch + 1u : 0u) {
			if (l->rx[ch].fn != NULL && ch + 1u != l->drain_ch && ch + 1u != l->first_ch && !stated(l, ch)) {
				sweep += service_rx(l, ch, most, start + CTRL_LOOP_DRAIN_US, false);
			}
		}
		work += sweep;
		if (l->rx_cap != 0u && !l->backlog) {
			break;
		}
		l->rx_cap = 0u;
	}
#ifdef CTRL_LOOP_ADMISSION
	// THE ADMISSION: a channel with a stated cost is tier 1's last, served once the others' takes are done, in a
	// pass whose first channel left no record, its due, each record started only while what the pass has left holds
	// its cost (service_rx). service_rx reads a take's cap from rx_cap, which the rotation zeroes once it sweeps
	// past the due, so the stated take is given its due there. Its `most` is that cap, so the take never runs past
	// the cap and never reads its `stop`; THE ADMISSION reads l->deadline itself. The rotation's cap is put back so
	// rx_cap keeps its meaning for the rest of the pass, though nothing after reads it differently today: with a
	// clock THE DRAIN zeroes it, and with none the rotation zeroes it only when a channel kept its bit, when THE
	// DRAIN does not run. The take ends at its due with its bit kept, as any take that ends on its limit, so THE
	// DRAIN's channel waits for the next pass then
	if (open) {
		const uint32_t cap = l->rx_cap;
		l->rx_cap = due;
		for (unsigned ch = 0; ch < MBX_N_CH; ++ch) {
			if (l->rx[ch].fn != NULL && stated(l, ch) && ch + 1u != l->drain_ch && ch + 1u != l->first_ch) {
				work += service_rx(l, ch, due, l->deadline, false);
			}
		}
		l->rx_cap = cap;
	}
#endif
	l->rx_from = (l->rx_from + 1u) % MBX_N_CH;
	// Tier 2: THE DRAIN's channel (SRP's), only once tier 1's takes left no record they would take, in a slice ending
	// CTRL_LOOP_SLICE_US after the pass started, each record started only while the slice holds its stated cost; with
	// no clock bound, its cap. What each tier left decides the pass given whole that may follow: a record posted after
	// its channel's take found the ring empty waits for that one slice
	l->tier1_done = l->rx_left == 0u;
	l->drain_taken = 0u;
	if (l->drain_ch != 0u && l->tier1_done) {
		l->rx_cap = l->clock != NULL ? 0u : l->rx_cap;
		// a record is alone in a slice no settle, tier-1 record or centisecond came before (#977)
		const bool alone = !settled && l->stats.rx_records == taken && l->stats.ticks == ticks;
		l->drain_taken = service_rx(l, l->drain_ch - 1u, CTRL_LOOP_DRAIN_RECORDS,
					    start + CTRL_LOOP_SLICE_US - CTRL_LOOP_SRP_UNIT_US, alone);
		work += l->drain_taken;
	}
	l->drained = l->tier1_done && l->rx_left == 0u;
	bool owed = l->ticks_owed != 0u;
	for (unsigned i = 0; i < l->n_polls; ++i) {
		owed = l->polls[i].fn(l->polls[i].ctx) || owed;
	}
	// THE RETRY, only in a pass that took no input and dispatched no centisecond, before THE STEP, whose
	// deadline counts its time: a slice of its own, from its start (THE TIERS)
	if (l->retry != NULL && work == 0u && l->stats.ticks == ticks) {
		l->round_one = false;
		owed = round_of(l, slice_end(l, deadline)) || owed;
	}
	// THE STEP, only in a pass that took no input: no input's service waits on it
	if (l->step != NULL && work == 0u) {
		bool waits = l->step(l->step_ctx, deadline);
		l->step_age = waits ? l->step_age : 0u;
		owed = waits || owed;
	}
	l->stats.passes++;
	l->run++;
	l->whole = 0u;
	if (owed) {
		l->stats.owed_passes++;
		work++;
	}
	return work;
}

void ctrl_loop_step(struct ctrl_loop *l)
{
	if (ctrl_loop_service(l) == 0u) {
		mbx_hal_wait();
	}
}

void ctrl_loop_run(struct ctrl_loop *l)
{
	for (;;) {
		ctrl_loop_step(l);
	}
}
