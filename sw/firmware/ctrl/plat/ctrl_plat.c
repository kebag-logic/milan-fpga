// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// ctrl_plat.c - the split placement's control firmware on its target (see
// ctrl_plat.h). The pools are sized by the generated shape: aecp_entity_gen.h
// (the AEM image), adp_entity_gen.h (the entity) and srp_entity_gen.h (the
// stream counts, force-included as SRP requires).

#include "ctrl_plat.h"

#include <string.h>

#include "acmp_nvm.h"
#include "adp_entity_gen.h"
#include "aecp_entity_gen.h"
#include "aecp_image.h"
#include "ctrl_plat_io.h"
#include "mbx_hal.h"
#include "nvm_store.h"
#include "wire.h"

struct ctrl_plat ctrl_plat;

static const struct adp_entity entity = ADP_ENTITY_GEN_INIT;
_Alignas(max_align_t) static unsigned char arena[SRP_POOL_ARENA_BYTES];
static struct aecp_model model;
static struct aecp_descriptor descriptors[AECP_ENTITY_DESCRIPTORS];
static uint8_t values[AECP_ENTITY_VALUE_BYTES];
static struct aecp_event events[AECP_ENTITY_DESCRIPTORS];
static uint32_t latency[AECP_ENTITY_OUTPUTS];
#if AECP_MBX_OWED_SLOTS != 0u
static struct aecp_owed owed[AECP_MBX_OWED_SLOTS];
#endif
static struct aecp_mapping map_rows[AECP_ENTITY_MAP_ROWS];
static struct aecp_mapping map_scratch[AECP_ENTITY_MAP_MAX];
static struct aecp_map maps[AECP_ENTITY_MAPS] = AECP_ENTITY_MAPS_INIT(map_rows);
static const struct aecp_name_run names[AECP_ENTITY_NAME_RUNS] = AECP_ENTITY_NAME_RUNS_INIT;

_Static_assert(CTRL_SRP_SOURCES <= ACMP_MAX_SOURCES && CTRL_SRP_SINKS <= ACMP_MAX_SINKS,
	       "the generated stream counts fit ACMP");

void ctrl_plat_generated_image(struct ctrl_plat_env *env)
{
	env->aem = aecp_entity_image;
	env->aem_bytes = sizeof aecp_entity_image;
	env->aem_crc = AECP_ENTITY_CRC;
}

// ---- MAAP's allocation port on the datapath CSR window --------------------

static uint32_t window_read(void *ctx, unsigned interface, uint32_t offset)
{
	struct ctrl_plat *p = ctx;
	// the datapath has one stream window, interface 0's (ctrl_plat.h)
	return interface == 0u ? ctrl_plat_io_read32(p->env->csr + offset) : 0u;
}

static void window_write(void *ctx, unsigned interface, uint32_t offset, uint32_t value)
{
	struct ctrl_plat *p = ctx;
	if (interface == 0u) {
		ctrl_plat_io_write32(p->env->csr + offset, value);
	} else {
		++p->csr_dropped;
	}
}

// maap_allocation_fn: the window first, then the allocation ACMP's source
// port reports, so no source reports an address the window does not hold
static void allocation(void *ctx, unsigned interface, uint64_t base, uint16_t count, bool valid)
{
	struct ctrl_plat *p = ctx;
	maap_csr_allocation(&p->maap_csr, interface, base, count, valid);
	p->allocation[interface] = (struct ctrl_plat_allocation){base, count, valid};
}

// ---- the platform's ACMP owner (the innermost acmp_env) --------------------

// STREAM_OUTPUT n's stream_id: the entity's MAC and the output's unique ID
// (IEEE 1722.1-2021 7.2.3, the STREAM_OUTPUT's stream_id)
static uint64_t stream_id(const struct ctrl_plat *p, unsigned n)
{
	return entity.mac << 16 | p->env->streams[n].unique_id;
}

// AECP's lock replaces this one (ctrl_app_aecp.c); it holds no lock of its own
static bool locked(void *ctx, uint64_t *owner)
{
	(void)ctx;
	*owner = 0;
	return false;
}

// Milan v1.2 5.5.4.1: a source's destination is valid once MAAP holds its
// interface's range, address base + n (maap_csr.h). Table 5.47: a Listener
// Asking Failed is registered for its stream while SRP's registrar on its
// interface holds a Listener for it that is not Ready or Ready Failed, the
// registration GET_STREAM_INFO reads (ctrl_app_aecp.c, output; #943, #954)
static void source(void *ctx, unsigned n, struct acmp_source_state *out)
{
	struct ctrl_plat *p = ctx;
	const unsigned interface = p->acmp.source_interface[n];
	const struct ctrl_plat_allocation *a = &p->allocation[interface];
	const struct srp_interface *srp = &p->srp.ifs[interface];
	out->dest_mac_valid = a->valid && n < a->count;
	out->stream = (struct acmp_stream){stream_id(p, n), a->base + n, (uint16_t)p->env->policy->sr_vid};
	out->asking_failed = srp->listener_present[n] && !srp->registered[n];
}

// SRP's request, persistence and change notices are the wrappers' (the SRP
// delivery, the AECP bridge); the platform keeps no state for them
static void stream(void *ctx, unsigned n, const struct acmp_stream *value)
{
	(void)ctx;
	(void)n;
	(void)value;
}

static void notice(void *ctx, unsigned n)
{
	(void)ctx;
	(void)n;
}

// ---- AECP's platform observations -----------------------------------------

// the loop's millisecond clock, which every module's timers already read.
// GET_AS_PATH is the face's, through the datapath's GSI window (aecp_face.h; #897)
static uint32_t random_value(void *ctx)
{
	(void)ctx;
	return mbx_now_ms();
}

// The clock of ADP's seed (adp_mbx.h, THE DRAW): the flash driver's microseconds as they are asked
static uint32_t adp_clock(void *ctx)
{
	const struct ctrl_plat *p = ctx;
	return (uint32_t)p->env->flash->now_us(p->env->flash->ctx);
}

// ---- the receive monitor's formats on the datapath CSR window (#946) -------
//
// The monitor judges every PDU of a stream above 0 against its context's
// format words, which nothing but this window writes, and a PDU not in them is
// UNSUPPORTED_FORMAT and discarded (Milan v1.2 Table 5.6, 4.4.2.2). So each
// AAF STREAM_INPUT above 0 (ctrl_plat_csr_sink_context) holds the current
// format in force, the one a controller reads (aecp_face.h, applied): written
// after the open's acknowledged publication, and then by each change the core
// keeps, in the change itself, before the core answers it. The core keeps a
// change the face applied at once, and one it does again after IN_PROGRESS;
// one it undoes leaves the values the contexts already hold.
//
// A context's format moves only while its input is unbound. SET_STREAM_FORMAT
// and SET_CONFIGURATION refuse a bound input (STREAM_IS_RUNNING), and a change
// that waits is not applied while an input whose context it moves is bound:
// one bound meanwhile leaves it undone, and the core keeps the values in force
// and answers ENTITY_MISBEHAVING at AECP_WAIT_MS (aecp.h, applied; IEEE
// 1722.1-2021 7.4.9). A stream reaches a context only once its binding's
// stream_id is published, after the probe, so whenever one is published its
// context holds the current format.

#define STREAM_INPUT 5u  // IEEE 1722.1-2021 Table 7-1

// The face's change and applied ports this wraps, and whether the core's next
// change is a waiting one the applied port found applied
static struct {
	void (*changed)(void *, enum aecp_change, uint16_t, uint16_t);
	bool (*applied)(void *);
	bool redo;
} sinks;

// The model's STREAM_INPUTs with a context of their own in the configuration
// in force whose context a change of `kind` moves: a SET_STREAM_FORMAT's its
// own, a SET_CONFIGURATION's every one (it refuses any bound input,
// aecp_commands.c), any other change's none. Each takes its current format
// there (write), or the result is whether one is bound.
static bool sinks_of(enum aecp_change kind, uint16_t type, uint16_t index, bool write)
{
	const struct aecp *core = &ctrl_plat.aecp.core;
	const struct aecp_model *m = core->cfg.model;
	bool every = kind == AECP_CHANGE_CONFIGURATION;
	bool one = kind == AECP_CHANGE_FORMAT && type == STREAM_INPUT;
	bool bound = false;
	for (size_t n = 0; n < m->count; ++n) {
		const struct aecp_descriptor *d = &m->descriptors[n];
		uint64_t format = 0;
		if ((every || (one && d->index == index)) &&
		    ctrl_plat_csr_sink_context(d->value, d->length, d->configuration, core->configuration, &format)) {
			if (write) {
				ctrl_plat_csr_sink_format(ctrl_plat.env->csr, d->index, format);
			} else {
				// an input with a context is one of ACMP's sinks: the generated shape's
				struct acmp_sink_view v = {0};
				(void)acmp_view(&ctrl_plat.app.acmp.acmp, d->index, &v);
				bound |= v.bound;
			}
		}
	}
	return bound;
}

// The face's applied port, wrapped: a waiting change that would move a bound
// input's context is not applied. Applied, the core's next change is that
// one, the change it noted: done again, or, refused by the checks it makes
// again first (a SET_STREAM_FORMAT's running check), given with the values in
// force, which its contexts hold (aecp.c, the waiting command; #950)
static bool sink_applied(void *ctx)
{
	const struct aecp *core = &ctrl_plat.aecp.core;
	bool applied = sinks.applied(ctx) &&
		       !(core->waiting && sinks_of(core->noted, core->noted_type, core->noted_index, false));
	sinks.redo = applied && core->waiting;
	return applied;
}

// The face's change port, wrapped: a change the core keeps, one done again or
// one the face applied (else the core waits, the change undone), moves its
// contexts now; a waiting one refused once applied writes them at the values
// in force
static void sink_changed(void *ctx, enum aecp_change kind, uint16_t type, uint16_t index)
{
	bool redo = sinks.redo;
	sinks.redo = false;
	sinks.changed(ctx, kind, type, index);
	if (redo || sinks.applied(ctx)) {
		(void)sinks_of(kind, type, index, true);
	}
}

// ---- SRP -------------------------------------------------------------------

static void licence(void *ctx, unsigned interface, unsigned n, bool active)
{
	struct ctrl_plat *p = ctx;
	p->licences[interface] = active ? p->licences[interface] | 1u << n : p->licences[interface] & ~(1u << n);
}

// Every interface declares every source: its stream from the generated table,
// on the entity's VID; unallocated until MAAP's range is in force
static void configure_sources(struct ctrl_plat *p)
{
	for (unsigned i = 0; i < MBX_N_IF; ++i) {
		p->srp_config.mac[i] = entity.mac;
		p->srp_config.sources[i] = p->sources[i];
		for (unsigned n = 0; n < CTRL_SRP_SOURCES; ++n) {
			const struct ctrl_plat_stream *s = &p->env->streams[n];
			struct msrp_talker_adv *v = &p->sources[i][n].value;
			wire_put_be(v->stream_id.bytes, stream_id(p, n), 8);
			v->vlan_id = (uint16_t)p->env->policy->sr_vid;
			v->max_frame_size = s->max_frame_size;
			v->max_interval_frames = s->max_interval_frames;
			v->priority_and_rank = s->priority_and_rank;
		}
	}
	p->srp_config.link_rate_bps = p->env->link_rate_bps;
	p->srp_config.licence = licence;
	p->srp_config.ctx = p;
}

// ---- the REBOOT (ctrl_plat.h) ----------------------------------------------

// Each channel's take, behind the REBOOT's gate: from its SUCCESS no received
// frame of any channel is taken, so no command reaches a protocol. A frame
// stays in its ring, and the mailbox drops whole one that then finds no room
// (RX_DROP), as the processor's top discards every frame from that point
// (protocol-processor 06_aecp_engine.md 6.11; REQ-FWX-001; #871).
static bool taking(void *ctx)
{
	const struct ctrl_loop_rx *own = ctx;
	return !aecp_reboot_accepted(&ctrl_plat.aecp.core) && (own->ready == NULL || own->ready(own->ctx));
}

static void taken(void *ctx, const struct mbx_frame *f)
{
	const struct ctrl_loop_rx *own = ctx;
	own->fn(own->ctx, f);
}

static void gate(struct ctrl_plat *p)
{
	for (unsigned ch = 0; ch < MBX_N_CH; ++ch) {
		p->rx[ch] = p->app.loop.rx[ch];
		if (p->rx[ch].fn != NULL) {
			(void)ctrl_loop_bind_rx(&p->app.loop, ch, taken, &p->rx[ch]);
			ctrl_loop_set_rx_ready(&p->app.loop, ch, taking);
		}
	}
}

// A channel's ring has handed every frame committed to it to the datapath
static bool drained(unsigned ch)
{
	const uint32_t at = MBX_CH_BASE + ch * MBX_CH_STRIDE;
	return (uint16_t)mbx_hal_read32(at + MBX_CH_REG_TX_TAIL) == (uint16_t)mbx_hal_read32(at + MBX_CH_REG_TX_HEAD);
}

// ---- the boot --------------------------------------------------------------

static enum ctrl_plat_stage reach(struct ctrl_plat *p, enum ctrl_plat_stage stage, const char *line)
{
	ctrl_plat_console_puts(&p->console, line);
	p->stage = stage;
	return stage;
}

// After steps 2-3, the one MAAP owner: the allocation port's invalid report
// clears the fabric allocator's enable and the talkers' admission before the
// core's MAAP starts (maap_csr.c)
static bool maap_owner(struct ctrl_plat *p)
{
	const struct ctrl_plat_env *env = p->env;
	struct maap_csr_port port = {p, window_read, window_write};
	if (!maap_csr_init(&p->maap_csr, port, env->aaf_outputs, env->crf_output, env->policy->aaf_ctrl,
			   env->policy->crf_tx_ctrl)) {
		return false;
	}
	for (unsigned i = 0; i < MBX_N_IF; ++i) {
		allocation(p, i, 0, 0, false);
	}
	return true;
}

// MAAP's preferred first range (ctrl_app.h). The image never defines it, so
// MAAP draws its range (IEEE 1722-2016 B.3.6.1); only a simulation pins it, as
// #665's two-placement comparison requires of both placements
#ifndef CTRL_PLAT_MAAP_PREFERRED
#define CTRL_PLAT_MAAP_PREFERRED 0u
#endif

// Step 5: the application, AECP and its face, bound into one loop
static bool compose(struct ctrl_plat *p)
{
	p->acmp = (struct acmp_config){.entity_id = entity.entity_id, .n_interfaces = MBX_N_IF,
		.n_sinks = CTRL_SRP_SINKS, .n_sources = CTRL_SRP_SOURCES};
	for (unsigned i = 0; i < MBX_N_IF; ++i) {
		p->acmp.mac[i] = entity.mac;
		p->aecp_config.mac[i] = entity.mac;
	}
	for (unsigned n = 0; n < CTRL_SRP_SINKS; ++n) {
		p->acmp.sink_interface[n] = (uint8_t)(n % MBX_N_IF);
	}
	for (unsigned n = 0; n < CTRL_SRP_SOURCES; ++n) {
		p->acmp.source_interface[n] = (uint8_t)(n % MBX_N_IF);
	}
	p->acmp_env = (struct acmp_env){p, locked, source, stream, notice, notice};
	p->config = (struct ctrl_app_config){.entity = &entity, .arena = arena, .arena_bytes = sizeof arena,
		.classes = srp_pool_classes, .n_classes = SRP_POOL_N_CLASSES, .acmp = &p->acmp,
		.acmp_env = &p->acmp_env, .maap_allocation = allocation, .maap_ctx = p,
		.maap_preferred = CTRL_PLAT_MAAP_PREFERRED};
	p->aecp_config.entity_id = entity.entity_id;
	p->aecp_config.interfaces = MBX_N_IF;
	p->aecp_config.model = &model;
	p->aecp_config.maps = maps;
	p->aecp_config.map_count = AECP_ENTITY_MAPS;
	p->aecp_config.events = events;
	p->aecp_config.latency = latency;
	p->aecp_config.reboot = p->env->reboot != 0u;
#if AECP_MBX_OWED_SLOTS != 0u
	p->aecp_config.owed = owed;
	p->aecp_config.owed_slots = AECP_MBX_OWED_SLOTS;
	p->aecp_config.queue = &aecp_owed_queue;
#endif
	p->aecp_platform = (struct aecp_ports){.random = random_value};
	aecp_face_init(&p->face, &p->aecp_platform);
	// the receive monitor's formats follow the face's changes (#946)
	sinks.changed = p->face.ports.changed;
	sinks.applied = p->face.ports.applied;
	sinks.redo = false;
	p->face.ports.changed = sink_changed;
	p->face.ports.applied = sink_applied;
	return ctrl_app_compose(&p->app, &p->config) &&
	       ctrl_app_compose_aecp(&p->app, &p->bridge, &p->aecp, &p->aecp_config, &p->face.ports, &p->state) &&
	       ctrl_app_aecp_attach_face(&p->bridge, &p->face);
}

// THE PHY READOUT (#1032): milan_phy owes the poll a dump, then prints it once complete, with the poll's own state
// and its last BMSR: the address and whether a PHY answered there, the advertisement's state, the restarts owed
// (THE OUTCOME's and THE PREFERENCE's), the MASTER-SLAVE faults read and the port type preferred (01 multiport, ff
// the PHY's own before register 9 is read), the published link word, the clock at the dump, microseconds, and THE
// REASON. A register that was not acknowledged prints as ----. An unarmed poll has no PHY to read. With no PHY found
// the state answers at once, with no register: a dump's frames are taken between polls, and while no PHY is found
// every call owes a probe, so a dump would never complete and the console's line would wait for it.
static void reg(struct ctrl_plat_console *c, unsigned r, int32_t v, const char *sep)
{
	ctrl_plat_console_puts(c, "R");
	ctrl_plat_console_hex(c, r, 2u);
	ctrl_plat_console_puts(c, "=");
	if (v < 0) {
		ctrl_plat_console_puts(c, "----");
	} else {
		ctrl_plat_console_hex(c, (uint32_t)v, 4u);
	}
	ctrl_plat_console_puts(c, sep);
}

// The readout's first line: the poll's state as `at`, microseconds, describes it.
static void phy_state(struct ctrl_plat_console *c, const struct ctrl_plat_phy *phy, uint32_t at)
{
	ctrl_plat_console_puts(c, "PHY AT=");
	ctrl_plat_console_hex(c, phy->address, 2u);
	ctrl_plat_console_puts(c, phy->found ? " FOUND=1 ADV=" : " FOUND=0 ADV=");
	ctrl_plat_console_hex(c, phy->adv, 2u);
	ctrl_plat_console_puts(c, " RENEG=");
	ctrl_plat_console_hex(c, phy->renegotiations, 4u);
	ctrl_plat_console_puts(c, " MSF=");
	ctrl_plat_console_hex(c, phy->ms_faults, 2u);
	ctrl_plat_console_puts(c, " MP=");
	ctrl_plat_console_hex(c, phy->multiport, 2u);
	ctrl_plat_console_puts(c, " LINK=");
	ctrl_plat_console_hex(c, phy->published, 8u);
	ctrl_plat_console_puts(c, " US=");
	ctrl_plat_console_hex(c, at, 8u);
	ctrl_plat_console_puts(c, " WHY=");
	ctrl_plat_console_puts(c, ctrl_plat_phy_reason(phy));
	ctrl_plat_console_puts(c, "\r\n");
}

static bool phy_readout(void *ctx, struct ctrl_plat_console *c, const char *line, unsigned len)
{
	struct ctrl_plat *p = ctx;
	struct ctrl_plat_phy *phy = &p->phy;
	(void)line;
	if (len != sizeof CTRL_PLAT_PHY_COMMAND - 1u) {
		ctrl_plat_console_puts(c, "?\r\n");
		return true;
	}
	if (phy->clock == NULL) {
		ctrl_plat_console_puts(c, "PHY=none\r\n");
		return true;
	}
	if (!phy->found) {
		phy_state(c, phy, (uint32_t)phy->clock(phy->ctx));
		return true;
	}
	if (!p->phy_asked) {
		p->phy_asked = true;
		p->phy_mark = phy->dumps;
		ctrl_plat_phy_dump(phy);
		return false;
	}
	if (phy->dumps == p->phy_mark) {
		return false;
	}
	p->phy_asked = false;
	phy_state(c, phy, phy->dumped_at);
	for (unsigned k = 0; k < CTRL_PLAT_PHY_DUMP_REGS; ++k) {
		const unsigned r = ctrl_plat_phy_dump_regs[k];
		reg(c, r, phy->dumped[k], k == CTRL_PLAT_PHY_DUMP_GSTAT || k + 1u == CTRL_PLAT_PHY_DUMP_REGS ? "\r\n" : " ");
		if (k == 0u) {
			reg(c, CTRL_PLAT_PHY_BMSR, phy->bmsr, " ");
		}
	}
	return true;
}

enum ctrl_plat_stage ctrl_plat_boot(const struct ctrl_plat_env *env)
{
	struct ctrl_plat *p = &ctrl_plat;
	memset(p, 0, sizeof *p);
	p->env = env;
	ctrl_plat_console_init(&p->console, &env->uart, env->csr);
	ctrl_plat_console_puts(&p->console, CTRL_PLAT_BANNER);
	p->console.phy = phy_readout;
	p->console.phy_ctx = p;
	if (!ctrl_plat_csr_identity(env->csr, &p->version)) {
		return reach(p, CTRL_PLAT_IDENTITY, "Milan split: CSR identity mismatch; fabric remains disabled\r\n");
	}
	ctrl_plat_csr_policy(env->csr, env->policy);
	// past the identity check: the PHY's link is published on every path from here (ctrl_plat.h, THE PHY)
	ctrl_plat_phy_arm(&p->phy, &env->phy, env->flash->now_us, env->flash->ctx);
	if (!maap_owner(p)) {
		return reach(p, CTRL_PLAT_COMPOSE, "Milan split: MAAP port refused; entity disabled\r\n");
	}
	p->console.aem_loaded = aecp_image_load(&model, env->aem, env->aem_bytes, env->aem_crc, descriptors,
						AECP_ENTITY_DESCRIPTORS, values, sizeof values);
	if (!p->console.aem_loaded) {
		return reach(p, CTRL_PLAT_IMAGE, "Milan split: AEM image refused; entity disabled\r\n");
	}
	if (!compose(p)) {
		return reach(p, CTRL_PLAT_COMPOSE, "Milan split: composition refused; entity disabled\r\n");
	}
	adp_mbx_set_clock(adp_clock, p);
	// The console's poll, before SRP's two. It is refused only by a full table,
	// and ctrl_app_attach_srp below refuses unless two more slots are free, so
	// a composition that leaves the console no slot stops at SRP, by name
	(void)ctrl_loop_add_poll(&p->app.loop, ctrl_plat_console_poll, &p->console);
	// Steps 6-7: the saved state, bindings first, before anything opens. The
	// store's tick is the loop's first centisecond consumer, bound before the
	// open (acmp_nvm.h), so its table of CTRL_LOOP_MAX_TICKS has room; the
	// step it owes is THE STEP, taken in a pass that took no input and has
	// room (ctrl_loop.h); the PHY poll's frames are that step's too, in a call whose
	// store takes no step of its save (ctrl_plat_phy.h)
	aecp_nvm_init(&p->state, &p->aecp.core, names, AECP_ENTITY_NAME_RUNS, map_scratch, AECP_ENTITY_MAP_MAX);
	acmp_nvm_init(&p->binding, &p->app.acmp.acmp, NVM_G_BIND, &p->state.port);
	nvm_store_boot(env->flash, &p->binding.port);
	(void)ctrl_loop_add_tick(&p->app.loop, nvm_store_tick);
	(void)ctrl_loop_set_step(&p->app.loop, ctrl_plat_phy_store_step, &p->phy, nvm_store_clock, NULL);
	if (!ctrl_app_open_held(&p->app, &p->config)) {
		return reach(p, CTRL_PLAT_MAILBOX, "Milan split: mailbox contract mismatch; entity disabled\r\n");
	}
	configure_sources(p);
	if (!srp_mbx_init(&p->srp, &p->srp_config) || !ctrl_app_attach_srp(&p->app, &p->srp)) {
		return reach(p, CTRL_PLAT_SRP, "Milan split: SRP refused; entity disabled\r\n");
	}
	// Step 8: AECP only at an accepted terminal, its face acknowledged
	if (!ctrl_app_open_aecp(&p->bridge)) {
		return reach(p, CTRL_PLAT_AECP, "Milan split: AECP not released; entity disabled\r\n");
	}
	// every interface acknowledged the face: each input's format in force, before any stream is bound (#946),
	// every one, as a configuration's change writes them
	(void)sinks_of(AECP_CHANGE_CONFIGURATION, 0, 0, true);
	// Step 9: ADP last, once AECP and ACMP accept requests
	ctrl_app_release_adp(&p->app);
	// With a reset port, every channel's take behind the REBOOT's gate
	if (p->aecp_config.reboot) {
		gate(p);
	}
	return reach(p, CTRL_PLAT_READY, CTRL_PLAT_READY_LINE);
}

// Once the loop has stopped for a REBOOT, the store alone, on its own
// centisecond, and its F_NVM, which the drain reads. No frame or event is
// taken, so nothing becomes dirty and no journal write starts during the PHY
// hold, when the reload may read the flash (docs/design/REBOOT_RESET.md
// section 4; #871).
static void quiet(struct ctrl_plat *p)
{
	const uint32_t now = mbx_now_ms();
	if ((uint32_t)(now - p->quiet_ms) >= 10u) {
		p->quiet_ms = now;
		nvm_store_service();
	}
	uint32_t restore = 0;
	uint32_t nvm = 0;
	bool dirty = false;
	ctrl_app_aecp_store_words(nvm_store_status(), &restore, &nvm, &dirty);
	aecp_face_status(&p->face, restore, nvm, dirty);
	(void)aecp_face_poll(&p->face);
	(void)ctrl_plat_console_poll(&p->console);
}

// Once the REBOOT's frames are out (aecp_reboot_due), the loop is not serviced
// again, so no channel starts another transmission (REQ-FWX-001). Once every
// other channel's ring has drained, ADP's SHUTDOWN: each advertising interface
// sends ENTITY_DEPARTING (Milan v1.2 5.6.3.3), so nothing follows it. Once
// those have left too, the reset port (IEEE 1722.1-2021 7.4.43).
static void depart(struct ctrl_plat *p)
{
	quiet(p);
	if (p->reboot == 1u) {
		for (unsigned ch = 0; ch < MBX_N_CH; ++ch) {
			if (ch != MBX_CH_ADP && !drained(ch)) {
				return;
			}
		}
		adp_mbx_set_enable(&p->app.adp, false);
		p->reboot = 2u;
	} else if (p->reboot == 2u) {
		bool owed = false;
		for (unsigned i = 0; i < MBX_N_IF; ++i) {
			(void)adp_poll(&p->app.adp.ifs[i].adp);
			owed = owed || p->app.adp.ifs[i].adp.departing_owed != 0u;
		}
		if (owed || !drained(MBX_CH_ADP)) {
			return;
		}
		ctrl_plat_io_write32(p->env->reboot, 1u);
		p->reboot = 3u;
	}
}

// THE SPEEDS (#1032): SRP's bandwidth admission (IEEE 802.1Q 35.2.4) at the rate of the link the PHY poll last
// published up: 100 Mb/s at 100BASE-TX, else the configuration's. A speed change always passes through a published
// loss, which SRP takes as a link change and declares again from, at the new rate, before the link is up.
static void link_rate(struct ctrl_plat *p)
{
	const uint32_t word = p->phy.published;
	if ((word & CTRL_PLAT_PHY_LINK_UP) != 0u) {
		const uint32_t speed = word >> CTRL_PLAT_PHY_SPEED_LSB & CTRL_PLAT_PHY_SPEED_MASK;
		p->srp.config.link_rate_bps = speed == CTRL_PLAT_PHY_SPEED_100 ? 100000000u : p->env->link_rate_bps;
	}
}

void ctrl_plat_step(void)
{
	if (ctrl_plat.stage != CTRL_PLAT_READY) {
		(void)ctrl_plat_console_poll(&ctrl_plat.console);
		// a refused stage's turn has no loop and no store step: a frame has the turn's share (THE PHY)
		(void)ctrl_plat_phy_step(&ctrl_plat.phy, CTRL_LOOP_SHARE_US);
	} else if (ctrl_plat.reboot != 0u) {
		depart(&ctrl_plat);
	} else if (aecp_reboot_due(&ctrl_plat.aecp.core)) {
		ctrl_plat.reboot = 1u;
	} else {
		link_rate(&ctrl_plat);
		ctrl_loop_step(&ctrl_plat.app.loop);
	}
}
