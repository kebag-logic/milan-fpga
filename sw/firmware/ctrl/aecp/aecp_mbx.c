// SPDX-License-Identifier: CERN-OHL-W-2.0
#include "aecp_mbx.h"
#include "mbx_hal.h"
#include <string.h>

// The most a reset leaves pending is at least what the image's descriptors hold (aecp.h; #894's held-egress
// ruling, item (b)(iv)): a shape whose descriptors hold more fails the build.
_Static_assert(AECP_NOTICES_HELD <= AECP_NOTICES_MOST, "AECP_NOTICES_MOST: the descriptors hold more notices");

static uint16_t tx_count(uint32_t reg)
{
	return (uint16_t)mbx_hal_read32(MBX_CH_BASE + MBX_CH_AECP * MBX_CH_STRIDE + reg);
}

// A completion is kept for a notice's last frame alone, of a walk that reached its last recipient (fan_end): only a
// counter notice waits on one.
static bool send(void *ctx, unsigned interface, const uint8_t *frame, size_t len, uint32_t cookie)
{
	(void)ctx;
	(void)cookie;
	return mbx_tx_send(MBX_CH_AECP, interface, frame, (uint16_t)len) == MBX_STATUS_OK;
}

// A record the mover failed to move is reported for itself (mbx_tx_begin, #665): the frame before this one lost.
static enum aecp_fan fan(void *ctx, unsigned interface, const uint8_t *frame, size_t len)
{
	(void)ctx;
	const enum mbx_status status = mbx_tx_begin(MBX_CH_AECP, interface, frame, (uint16_t)len);
	return status == MBX_STATUS_OK ? AECP_FAN_TAKEN : status == MBX_STATUS_LOST ? AECP_FAN_LOST : AECP_FAN_REFUSED;
}

// What the last fan call started, and the completion of the notice it ended: none for a last frame not committed,
// and none for a walk left owed at a recipient, whose notice is not yet delivered (#665; Milan v1.2 5.4.5.2).
static enum aecp_fan fan_end(void *ctx, uint32_t cookie, bool whole)
{
	struct aecp_mbx *m = ctx;
	if (!mbx_tx_commit(MBX_CH_AECP)) {
		return AECP_FAN_LOST;
	}
	if (!whole) {
		return AECP_FAN_TAKEN;
	}
	if (m->completion_count == AECP_MBX_COMPLETIONS) {
		return AECP_FAN_REFUSED;
	}
	unsigned n = (m->completion_head + m->completion_count) % AECP_MBX_COMPLETIONS;
	m->completions[n] = (struct aecp_mbx_completion){cookie, tx_count(MBX_CH_REG_TX_HEAD)};
	++m->completion_count;
	return AECP_FAN_TAKEN;
}

static uint32_t now(void *ctx)
{
	(void)ctx;
	return mbx_now_ms();
}

static void timer(void *ctx, bool armed, uint32_t deadline)
{
	struct aecp_mbx *m = ctx;
	if (m->armed == armed && (!armed || m->deadline == deadline)) {
		return;
	}
	m->armed = armed;
	m->deadline = deadline;
	if (armed) {
		++m->tag;
		mbx_timer_arm(m->slot, m->tag, deadline);
	} else {
		mbx_timer_cancel(m->slot);
	}
}

static uint32_t random_value(void *ctx)
{
	struct aecp_mbx *m = ctx;
	return m->environment->random(m->environment->ctx);
}

static bool stream(void *ctx, unsigned interface, uint16_t type, uint16_t index, struct aecp_stream_info *out)
{
	struct aecp_mbx *m = ctx;
	return m->environment->stream(m->environment->ctx, interface, type, index, out);
}

static bool avb(void *ctx, unsigned interface, uint16_t index, struct aecp_avb_info *out)
{
	struct aecp_mbx *m = ctx;
	return m->environment->avb(m->environment->ctx, interface, index, out);
}

static bool path(void *ctx, unsigned interface, uint16_t index, uint64_t *out, size_t capacity, size_t *count)
{
	struct aecp_mbx *m = ctx;
	return m->environment->path(m->environment->ctx, interface, index, out, capacity, count);
}

static bool counters(void *ctx, unsigned interface, uint16_t type, uint16_t index, struct aecp_counters *out)
{
	struct aecp_mbx *m = ctx;
	return m->environment->counters(m->environment->ctx, interface, type, index, out);
}

static void changed(void *ctx, enum aecp_change kind, uint16_t type, uint16_t index)
{
	struct aecp_mbx *m = ctx;
	m->environment->changed(m->environment->ctx, kind, type, index);
}

static void start(void *ctx, uint16_t index, bool started)
{
	struct aecp_mbx *m = ctx;
	m->environment->start(m->environment->ctx, index, started);
}

static bool format(void *ctx, uint16_t type, uint16_t index, uint64_t proposed)
{
	struct aecp_mbx *m = ctx;
	return m->environment->format(m->environment->ctx, type, index, proposed);
}

static uint32_t available_index(void *ctx, unsigned interface)
{
	struct aecp_mbx *m = ctx;
	return m->environment->available_index(m->environment->ctx, interface);
}

static bool applied(void *ctx)
{
	struct aecp_mbx *m = ctx;
	return m->environment->applied(m->environment->ctx);
}

static unsigned edit(void *ctx, bool remove, uint16_t type, uint16_t index, const uint8_t *records, const uint8_t *pick,
		     size_t count)
{
	struct aecp_mbx *m = ctx;
	return m->environment->edit(m->environment->ctx, remove, type, index, records, pick, count);
}

bool aecp_mbx_init(struct aecp_mbx *m, const struct aecp_config *cfg,
		   const struct aecp_ports *environment, unsigned timer_slot)
{
	memset(m, 0, sizeof *m);
	if (timer_slot >= MBX_N_TIMERS || cfg->interfaces > MBX_N_IF) {
		return false;
	}
	m->slot = timer_slot;
	m->environment = environment;
	m->ports = (struct aecp_ports){m, send, now, random_value, timer,
		stream, avb, path, counters, changed, start, format, available_index, applied, fan, fan_end,
		environment->edit != NULL ? edit : NULL};
	bool ok = aecp_init(&m->core, cfg, &m->ports);
	m->core.edited_ms = 0u - AECP_PACE_MS; // no edit yet: the pace is open from the first millisecond
	return ok;
}

static void frame(void *ctx, const struct mbx_frame *f)
{
	struct aecp_mbx *m = ctx;
	aecp_rx(&m->core, f->interface, f->bytes, f->len);
}

// THE PACE (aecp_mbx.h): the channel's next record waits in its ring until AECP_PACE_MS after an edit was taken, by
// the core's clock, which each pass's poll moves on.
static bool ready(void *ctx)
{
	struct aecp_mbx *m = ctx;
	return aecp_ready(&m->core) && (uint32_t)(m->core.now - m->core.edited_ms) >= AECP_PACE_MS;
}

static void event(void *ctx, const struct mbx_event *e)
{
	struct aecp_mbx *m = ctx;
	if (e->type == MBX_EV_TYPE_TIMER && e->timer_slot == m->slot) {
		if (!m->armed || e->timer_tag != m->tag) {
			++m->stale_expiries;
		} else {
			m->armed = false;
			(void)aecp_poll(&m->core);
		}
	}
}

static bool poll(void *ctx)
{
	struct aecp_mbx *m = ctx;
	if (m->completion_count != 0u) {
		// the tail before the clock: a frame has left before the time noted for it (#1234)
		uint16_t tail = tx_count(MBX_CH_REG_TX_TAIL);
		uint32_t observed = mbx_now_ms();
		while (m->completion_count != 0u) {
			const struct aecp_mbx_completion *c = &m->completions[m->completion_head];
			if ((uint16_t)(tail - c->end) >= 0x8000u) {
				break;
			}
			aecp_tx_complete(&m->core, c->cookie, observed);
			m->completion_head = (m->completion_head + 1u) % AECP_MBX_COMPLETIONS;
			--m->completion_count;
		}
	}
	bool busy = aecp_poll(&m->core);
	return busy || m->completion_count != 0u;
}

// THE RETRY's client (ctrl_loop.h, #665): what the pass has left holds the round, and fewer notices while records wait.
static bool retry(void *ctx, unsigned left_us)
{
	struct aecp_mbx *m = ctx;
	struct ctrl_loop *l = m->loop;
	const uint32_t sent = m->core.tx_cookie;
	const unsigned yield = l->retry_firm ? AECP_ROUND_FIRM_NOTICES : AECP_ROUND_YIELD_NOTICES;
	// beside tier-1 records or THE DRAIN's, the round is a queue's first notice alone, tier 1's (THE TIERS, #894)
	const unsigned most = l->round_one ? 1u : l->backlog ? yield : AECP_NOTICES_MOST;
	bool owed = aecp_retry(&m->core, most, (int32_t)left_us - (int32_t)AECP_ROUND_COLD_US);
	// a round that built beside records spends a yield, and a queue served to its end starts the next with them all
	m->yields = owed ? m->yields + (l->backlog && m->core.tx_cookie != sent ? 1u : 0u) : 0u;
	l->retry_firm = m->yields + 1u > AECP_ROUND_YIELDS;
	l->retry_queued = owed;
	// the next notice is a queue's first once the queue is served to its end, until a round sends one
	l->retry_first = !owed || (l->retry_first && m->core.tx_cookie == sent);
	return owed;
}

// THE RETRY's pace, which the loop reads as each pass given whole starts.
static bool retry_aged(void *ctx)
{
	struct aecp_mbx *m = ctx;
	struct ctrl_loop *l = m->loop;
	return aecp_retry_aged(&m->core, l->backlog && !l->retry_firm ? AECP_ROUND_YIELD_PACE_MS : AECP_ROUND_PACE_MS);
}

bool aecp_mbx_attach(struct aecp_mbx *m, struct ctrl_loop *l)
{
	if (l->rx[MBX_CH_AECP].fn != NULL || l->n_sinks == CTRL_LOOP_MAX_SINKS || l->n_polls == CTRL_LOOP_MAX_POLLS ||
	    !ctrl_loop_set_retry(l, retry, retry_aged, m)) {
		return false;
	}
	// a due change-notice retry waits for the loop's retry pass: the poll and the timer's sink only hold it
	m->core.retry_hold = true;
	m->core.notice_us = AECP_NOTICE_US;
	l->retry_firm = AECP_ROUND_YIELDS == 0u;
	l->retry_first = true;
	// AECP's records are tier 1's first (THE TIERS, #894)
	l->first_ch = MBX_CH_AECP + 1u;
	(void)ctrl_loop_add_sink(l, event, m);
	(void)ctrl_loop_add_poll(l, poll, m);
	(void)ctrl_loop_bind_rx(l, MBX_CH_AECP, frame, m);
	ctrl_loop_set_rx_ready(l, MBX_CH_AECP, ready);
	m->loop = l;
	return true;
}

void aecp_mbx_open(struct aecp_mbx *m)
{
	aecp_open(&m->core);
}
