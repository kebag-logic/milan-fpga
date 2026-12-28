// SPDX-License-Identifier: CERN-OHL-W-2.0
// Deferred protocol delivery (#678) and response-before-notice ordering (#653).
#include "ctrl_app_aecp.h"
#include "mbx_wire.h"
#include "nvm_store.h"
#include "srp_mbx.h"
#include <string.h>

_Static_assert(CTRL_APP_AECP_SLOT < MBX_N_TIMERS, "AECP needs its own timer slot");

static bool locked(void *ctx, uint64_t *owner)
{
	struct ctrl_app_aecp *c = ctx;
	return aecp_locked(&c->aecp->core, owner);
}

static void source(void *ctx, unsigned index, struct acmp_source_state *value)
{
	struct ctrl_app_aecp *c = ctx;
	c->acmp_owner->source(c->acmp_owner->ctx, index, value);
}

static void srp(void *ctx, unsigned index, const struct acmp_stream *value)
{
	struct ctrl_app_aecp *c = ctx;
	c->acmp_owner->srp(c->acmp_owner->ctx, index, value);
}

static void persist(void *ctx, unsigned index)
{
	struct ctrl_app_aecp *c = ctx;
	c->bindings |= 1u << index;
	c->acmp_owner->persist(c->acmp_owner->ctx, index);
}

static void acmp_changed(void *ctx, unsigned index)
{
	struct ctrl_app_aecp *c = ctx;
	c->input_events[index] |= 1u;
	c->acmp_owner->changed(c->acmp_owner->ctx, index);
}

static uint32_t random_value(void *ctx)
{
	struct ctrl_app_aecp *c = ctx;
	return c->environment->random(c->environment->ctx);
}

// GET_STREAM_INFO's flags (Milan v1.2 Tables 5.9 and 5.11): MSRP_FAILURE_VALID
#define STREAM_INFO_MSRP_FAILURE_VALID 0x08000000u
// The failure code's octet in an SRP FailureInformation, after the 8-octet bridge ID (IEEE 802.1Q-2018 35.2.2.8.7)
#define FAILURE_CODE_AT 8u

// What the split datapath's face cannot answer of a STREAM_OUTPUT it reports declaring (its STREAM_DEST_MAC_VALID;
// #943; Milan v1.2 5.4.2.10.2, Tables 5.8, 5.11, 5.12): stream_dest_mac is its Talker's MAAP address, the ACMP source
// port's that PROBE_TX_RESPONSE carries, and the Listener SRP registers for its stream_id on its interface, as the SRP
// delivery reads it, sets REGISTERING whatever its declaration and REGISTERING_FAILED for Asking Failed (IEEE
// 802.1Q-2018 35.2.2.7.2). The face leaves both 0 for an output. While SRP declares a Talker Failed for it, its
// failure code and bridge ID are valid (MSRP_FAILURE_VALID); a failure code is never 0 (Table 35-6).
static bool output(struct ctrl_app_aecp *c, uint16_t index, struct aecp_stream_info *v)
{
	const struct acmp_config *a = &c->app->acmp.acmp.cfg;
	if (index >= a->n_sources) return false;
	struct acmp_source_state st = {0};
	source(c, index, &st);
	const struct srp_interface *i = c->app->srp != NULL && index < CTRL_SRP_SOURCES
		? &c->app->srp->ifs[a->source_interface[index]] : NULL;
	bool listening = i != NULL && i->listener_present[index];
	v->dest_mac = st.dest_mac_valid ? st.stream.dest_mac : 0u;
	v->flags |= i != NULL && srp_mbx_asking_failed(i, index) ? 0x40u : 0u;
	v->flags_ex = listening ? 1u : 0u;
	const uint8_t *failure = i != NULL ? i->sources[index].failure_info : NULL;
	if (failure != NULL && failure[FAILURE_CODE_AT] != 0u) {
		v->flags |= STREAM_INFO_MSRP_FAILURE_VALID;
		v->failure_code = failure[FAILURE_CODE_AT];
		v->failure_bridge_id = wire_be64(failure);
	}
	return true;
}

// What SRP registers for a STREAM_INPUT ACMP reports registering (Milan v1.2 5.4.2.10.1): the matching Talker
// attribute's AccumulatedLatency, and a Talker Failed's failure code and bridge ID, 0 for a Talker Advertise: this port
// owns an input's flags, which carry MSRP_FAILURE_VALID for a Talker Failed alone.
// The board adds no ingress delay of its own to the latency: a frame passes no internal stage, such as a bridge,
// between the network and its MAC's ingress buffer.
static void input_srp(const struct ctrl_app_aecp *c, uint16_t index, const struct acmp_sink_view *s,
		      struct aecp_stream_info *v)
{
	const struct acmp_config *a = &c->app->acmp.acmp.cfg;
	if (c->app->srp == NULL || index >= CTRL_SRP_SINKS || !s->talker_registered) return;
	const struct srp_sink *k = &c->app->srp->ifs[a->sink_interface[index]].sinks[index];
	const bool failed = s->registering_failed;
	v->latency = failed ? k->failed_latency : k->advertise_latency;
	v->failure_code = failed ? k->failure_info[FAILURE_CODE_AT] : 0u;
	v->failure_bridge_id = failed ? wire_be64(k->failure_info) : 0u;
}

static bool stream(void *ctx, unsigned interface, uint16_t type, uint16_t index, struct aecp_stream_info *v)
{
	struct ctrl_app_aecp *c = ctx;
	if (!c->environment->stream(c->environment->ctx, interface, type, index, v)) return false;
	if (type == 5u) {
		struct acmp_sink_view s;
		if (!acmp_view(&c->app->acmp.acmp, index, &s)) return false;
		v->bound = s.bound; v->running = s.started;
		v->stream_id = s.stream.stream_id; v->dest_mac = s.stream.dest_mac; v->vlan = s.stream.vlan_id;
		v->probing_status = (uint8_t)s.probing_status; v->acmp_status = s.acmp_status;
		// Milan Tables 5.9/5.10. Other observations retain their physical owner.
		v->flags = 0x80000000u | (s.settled ? 0x52000000u : 0u) |
			(s.talker_registered ? 0x20000000u : 0u) |
			(s.registering_failed ? STREAM_INFO_MSRP_FAILURE_VALID | 0x40u : 0u) |
			(s.bound ? 0x04000006u : 0u) | (s.bound && !s.started ? 8u : 0u);
		v->flags_ex = s.talker_registered ? 1u : 0u;
		input_srp(c, index, &s, v);
	} else if (!v->brief && (v->flags & 0x10000000u) != 0u) {
		// a STREAM_OUTPUT (the core asks this port of STREAM_INPUTs and STREAM_OUTPUTs alone, aecp_commands.c observe)
		// the face reports declaring, observed whole: undeclared, the face's answer is the fabric's, stream_dest_mac 0
		// and neither flag, and a brief observation, a running check's, uses bound and running alone (aecp.h)
		return output(c, index, v);
	}
	return true;
}

static bool avb(void *ctx, unsigned interface, uint16_t index, struct aecp_avb_info *v)
{
	struct ctrl_app_aecp *c = ctx;
	return c->environment->avb(c->environment->ctx, interface, index, v);
}

static bool path(void *ctx, unsigned interface, uint16_t index, uint64_t *v, size_t capacity, size_t *count)
{
	struct ctrl_app_aecp *c = ctx;
	return c->environment->path(c->environment->ctx, interface, index, v, capacity, count);
}

static bool counters(void *ctx, unsigned interface, uint16_t type, uint16_t index, struct aecp_counters *v)
{
	struct ctrl_app_aecp *c = ctx;
	return c->environment->counters(c->environment->ctx, interface, type, index, v);
}

static void changed(void *ctx, enum aecp_change kind, uint16_t type, uint16_t index)
{
	struct ctrl_app_aecp *c = ctx;
	aecp_nvm_changed(c->state, kind, type, index);
	c->environment->changed(c->environment->ctx, kind, type, index);
}

static void start(void *ctx, uint16_t index, bool value)
{
	struct ctrl_app_aecp *c = ctx;
	c->start_index = index; c->start_value = value; c->start_pending = true;
}

static bool format(void *ctx, uint16_t type, uint16_t index, uint64_t value)
{
	struct ctrl_app_aecp *c = ctx;
	return c->environment->format(c->environment->ctx, type, index, value);
}

// The ENTITY descriptor's available_index is "the same as" ADP's (IEEE
// 1722.1-2021 Table 7-2), and a controller can only compare it with the
// ADPDU it last received: it is the value the most recently sent
// ENTITY_AVAILABLE carried (#665). ADP's
// variable already counts that one (6.2.2.15 increments it after the send),
// so it is one higher; 0 before the first ENTITY_AVAILABLE and after a
// DEPARTING. The 2^32nd ENTITY_AVAILABLE wraps the variable to 0, so until
// the next one this reads 0 rather than 0xFFFFFFFF.
static uint32_t available_index(void *ctx, unsigned interface)
{
	struct ctrl_app_aecp *c = ctx;
	uint32_t next = c->app->adp.ifs[interface].adp.available_index;
	return next != 0u ? next - 1u : 0u;
}

static bool applied(void *ctx)
{
	struct ctrl_app_aecp *c = ctx;
	return c->environment->applied(c->environment->ctx);
}

static unsigned edit(void *ctx, bool remove, uint16_t type, uint16_t index, const uint8_t *records, const uint8_t *pick,
		     size_t count)
{
	struct ctrl_app_aecp *c = ctx;
	return c->environment->edit(c->environment->ctx, remove, type, index, records, pick, count);
}

// F_RESTORE by the restore's terminal. CLOSED is a failure, never done.
static const uint8_t restore_bits[] = {
	[NVM_T_COMPLETE] = 1u << MBX_F_RESTORE_DONE_LSB,
	[NVM_T_BLANK] = 1u << MBX_F_RESTORE_DONE_LSB | 1u << MBX_F_RESTORE_BLANK_LSB,
	[NVM_T_DEFAULTS] = 1u << MBX_F_RESTORE_DONE_LSB | 1u << MBX_F_RESTORE_FAIL_LSB | 1u << MBX_F_RESTORE_RB_LSB,
	[NVM_T_CLOSED] = 1u << MBX_F_RESTORE_FAIL_LSB | 1u << MBX_F_RESTORE_CLOSED_LSB,
};

void ctrl_app_aecp_store_words(const struct nvm_status *s, uint32_t *restore, uint32_t *nvm, bool *dirty)
{
	*restore = restore_bits[s->terminal];
	// blank beside a slot that could not be read: the saved state may be in it
	if (s->bind_terminal == NVM_T_DEFAULTS || (s->terminal == NVM_T_BLANK && s->unread != 0u)) {
		*restore |= 1u << MBX_F_RESTORE_FAIL_LSB;
	}
	// F_NVM as docs/design/SAVED_STATE_FASTCONNECT.md 9.1 to 9.3 define it: BACKED needs a writer that runs, not one
	// HELD or OFF; an abandoned change is a loss until reset; a refused record set leaves no image and all pending
	bool writer = (unsigned)s->phase - NVM_P_IDLE <= NVM_P_VERIFY - NVM_P_IDLE;
	*dirty = s->dirty != 0 || s->pending != 0;
	// OWED: a save is open, or one will come: for a change not captured yet, or as the retry of a failed one
	bool owed = writer && (s->phase != NVM_P_IDLE || s->dirty != 0 || (s->pending != 0 && s->exhausted == 0));
	*nvm = mbx_place(writer && s->abandoned == 0u ? 1u : 0u, MBX_F_NVM_BACKED_LSB, MBX_F_NVM_BACKED_WIDTH) |
	       mbx_place(s->abandoned != 0u ? 1u : 0u, MBX_F_NVM_ALARM_LSB, MBX_F_NVM_ALARM_WIDTH) |
	       mbx_place(*dirty ? 1u : 0u, MBX_F_NVM_DIRTY_LSB, MBX_F_NVM_DIRTY_WIDTH) |
	       mbx_place(s->stale != 0 || s->abandoned != 0u ? 1u : 0u, MBX_F_NVM_STALE_LSB, MBX_F_NVM_STALE_WIDTH) |
	       (s->cause == NVM_C_SHAPE ? 1u << MBX_F_NVM_PEND_LSB : 1u << MBX_F_NVM_IMG_VALID_LSB) |
	       (owed ? 1u << MBX_F_NVM_OWED_LSB : 0u) |
	       mbx_place((uint32_t)s->last_verdict, MBX_F_NVM_VERDICT_LSB, MBX_F_NVM_VERDICT_WIDTH);
}

static void publish_store(struct ctrl_app_aecp *c)
{
	uint32_t restore = 0;
	uint32_t nvm = 0;
	bool dirty = false;
	ctrl_app_aecp_store_words(nvm_store_status(), &restore, &nvm, &dirty);
	aecp_face_status(c->face, restore, nvm, dirty);
}

// The face block's events (contract 2.3): each a Table 5.22 notification of
// Milan v1.2 5.4.5.2, input events behind their causal ACMP responses (#653).
static void face_event(void *ctx, const struct mbx_event *e)
{
	static const uint32_t families[MBX_CTRCHG_N_SRC] = MBX_CTRCHG_TYPE_TBL;
	struct ctrl_app_aecp *c = ctx;
	struct aecp *a = &c->aecp->core;
	if (e->type == MBX_EV_TYPE_COUNTERS_CHANGED && !e->every) {
		ctrl_app_aecp_changed(c, e->desc_type, e->desc_index, 8u);
	} else if (e->type == MBX_EV_TYPE_COUNTERS_CHANGED) {
		// a change the fabric keeps no bit for: every descriptor it serves may have
		// moved (aecp_changed takes the configuration in force only)
		for (size_t n = 0; n < a->cfg.model->count; ++n) {
			const struct aecp_descriptor *d = &a->cfg.model->descriptors[n];
			for (unsigned f = 0; f < MBX_CTRCHG_N_SRC; ++f) {
				if (d->type == families[f]) {
					ctrl_app_aecp_changed(c, d->type, d->index, 8u);
				}
			}
		}
	} else if (e->type == MBX_EV_TYPE_AVB_INFO_CHANGED) {
		ctrl_app_aecp_changed(c, 9u, e->interface, 2u);
	} else if (e->type == MBX_EV_TYPE_AS_PATH_CHANGED) {
		ctrl_app_aecp_changed(c, 9u, e->interface, 4u);
	} else if (e->type == MBX_EV_TYPE_AMAP_LIVE_WRITE) {
		c->live_map_writes += e->count;
	}
}

static bool deliver(void *ctx)
{
	struct ctrl_app_aecp *c = ctx;
	struct acmp *a = &c->app->acmp.acmp;
	if (c->start_pending) {
		c->start_pending = false;
		// The AECP poll precedes this poll: an expired request cannot apply late.
		if (c->aecp->core.start_pending) {
			struct acmp_sink_view old;
			bool exists = acmp_view(a, c->start_index, &old);
			// Milan 5.4.2.19/.20: an unbound input is a successful no-op.
			bool ok = exists && (!old.bound || acmp_set_started(a, c->start_index, c->start_value));
			aecp_start_done(&c->aecp->core, ok, ok && old.bound && old.started != c->start_value);
		}
	}
	bool pending = aecp_nvm_poll(c->state);
	// A Talker declared, withdrawn, swapped between Advertise and Failed or declared on another VID, or the Listener
	// registered for its stream on its own interface changed: its STREAM_OUTPUT's GET_STREAM_INFO notice (#936, #957;
	// Milan v1.2 5.4.5.2, Table 5.22; IEEE 1722.1-2021 7.5.2), as the release processor sends one at each declaration,
	// withdrawal and Listener registration change. SRP's delivery took the change from SRP.
	uint32_t noticed = c->app->srp_noticed;
	if (noticed != 0u) {
		c->app->srp_noticed = 0u;
		for (uint16_t n = 0; noticed != 0u; ++n, noticed >>= 1) {
			if ((noticed & 1u) != 0u) {
				aecp_changed(&c->aecp->core, 6, n, 1u);
			}
		}
	}
	for (unsigned n = 0; n < a->cfg.n_sinks; ++n) {
		if ((c->bindings & (1u << n)) != 0u) {
			c->bindings &= ~(1u << n);
			nvm_store_changed(NVM_G_BIND, n);
		}
		if (c->input_events[n] != 0u) {
			if (acmp_change_pending(a, n)) pending = true;
			else {
				aecp_changed(&c->aecp->core, 5, (uint16_t)n, c->input_events[n]);
				c->input_events[n] = 0;
			}
		}
	}
	// last, so the store's status holds every change of this pass, a binding's too
	if (c->face != NULL) {
		publish_store(c);
		pending = aecp_face_poll(c->face) || pending;
	}
	return pending;
}

bool ctrl_app_compose_aecp(struct ctrl_app *app, struct ctrl_app_aecp *c, struct aecp_mbx *m,
			  const struct aecp_config *cfg, const struct aecp_ports *env, struct aecp_nvm *state)
{
	if (app->loop.rx[MBX_CH_ACMP].fn == NULL || app->loop.rx[MBX_CH_AECP].fn != NULL ||
	    app->loop.n_polls + 2u > CTRL_LOOP_MAX_POLLS) return false;
	memset(c, 0, sizeof *c);
	c->app = app; c->aecp = m; c->state = state; c->environment = env;
	c->ports = (struct aecp_ports){.ctx = c, .random = random_value, .stream = stream,
		.avb = avb, .path = path, .counters = counters, .changed = changed, .start = start, .format = format, .available_index = available_index,
		.applied = applied, .edit = env->edit != NULL ? edit : NULL};
	if (!aecp_mbx_init(m, cfg, &c->ports, CTRL_APP_AECP_SLOT) || !aecp_mbx_attach(m, &app->loop)) return false;
	c->acmp_owner = app->acmp.acmp.env;
	c->acmp_ports = (struct acmp_env){c, locked, source, srp, persist, acmp_changed};
	app->acmp.acmp.env = &c->acmp_ports;
	(void)ctrl_loop_add_poll(&app->loop, deliver, c);
	return true;
}

bool ctrl_app_aecp_attach_face(struct ctrl_app_aecp *c, struct aecp_face *face)
{
	if (c->face != NULL || c->app->loop.n_sinks == CTRL_LOOP_MAX_SINKS) return false;
	c->face = face;
	aecp_face_attach(face, &c->aecp->core);
	(void)ctrl_loop_add_sink(&c->app->loop, face_event, c);
	return true;
}

bool ctrl_app_open_aecp(struct ctrl_app_aecp *c)
{
	// a CLOSED restore's status too, though AECP stays held
	if (c->face != NULL) publish_store(c);
	if (!c->state->released) return false;
	if (c->face != NULL) {
		// the restored settings, with the store's status, reach the datapath, acknowledged, before AECP does
		if (!aecp_face_open(c->face)) return false;
	}
	// the restored maps into the datapath's store, which the acknowledged terminal released (#923)
	aecp_restore_commit(&c->aecp->core);
	uint32_t channels = 0;
	for (unsigned n = 0; n < MBX_N_CH; ++n) {
		if (c->app->loop.rx[n].fn != NULL) channels |= 1u << n;
	}
	mbx_irq_enable(mbx_place(channels, MBX_IRQ_ENABLE_RX_LSB, MBX_IRQ_ENABLE_RX_WIDTH) |
		       mbx_place(1u, MBX_IRQ_ENABLE_EVT_LSB, MBX_IRQ_ENABLE_EVT_WIDTH));
	mbx_filter_open(channels);
	aecp_mbx_open(c->aecp);
	return true;
}

void ctrl_app_aecp_changed(struct ctrl_app_aecp *c, uint16_t type, uint16_t index, unsigned events)
{
	if (type == 5u && index < c->app->acmp.acmp.cfg.n_sinks) c->input_events[index] |= (uint8_t)events;
	else aecp_changed(&c->aecp->core, type, index, events);
}
