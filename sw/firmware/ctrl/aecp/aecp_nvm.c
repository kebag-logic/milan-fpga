// SPDX-License-Identifier: CERN-OHL-W-2.0
// KLJ2 adaptation only; the core owns all live values, maps and validation.
#include "aecp_nvm.h"
#include "aecp_internal.h"
#include "nvm_store.h"
#include "wire.h"
#include <string.h>

static bool value(struct aecp_nvm *n, unsigned group, unsigned index, struct aecp_value *v)
{
	*v = (struct aecp_value){AECP_CHANGE_CONFIGURATION, 0, (uint16_t)index, 0};
	switch (group) {
	case NVM_G_CFG: return index == 0u;
	case NVM_G_RATE: v->kind = AECP_CHANGE_RATE; v->type = 2u; return true;
	case NVM_G_CLKS: v->kind = AECP_CHANGE_CLOCK; v->type = 36u; return true;
	case NVM_G_FMTI: v->kind = AECP_CHANGE_FORMAT; v->type = 5u; return true;
	case NVM_G_FMTO: v->kind = AECP_CHANGE_FORMAT; v->type = 6u; return true;
	case NVM_G_PTOF: v->kind = AECP_CHANGE_LATENCY; v->type = 6u; return true;
	case NVM_G_NAME:
		for (size_t k = 0; k < n->name_runs; ++k) {
			const struct aecp_name_run *r = &n->names[k];
			unsigned at = index - r->ordinal;
			if (at < r->count) {
				*v = (struct aecp_value){AECP_CHANGE_NAME, r->type, (uint16_t)(r->index + at), r->name};
				return true;
			}
		}
		return false;
	default: return false; // DR5: SUID and MCR remain deliberately erased.
	}
}

static struct aecp_map *map(struct aecp_nvm *n, unsigned group, unsigned index)
{
	for (size_t k = 0; k < n->core->cfg.map_count; ++k) {
		struct aecp_map *m = &n->core->cfg.maps[k];
		if (m->configuration == n->core->configuration && m->index == index &&
		    m->type == (group == NVM_G_MAPI ? 14u : 15u)) return m;
	}
	return NULL;
}

static enum nvm_apply verdict(unsigned status)
{
	return status == AECP_SUCCESS ? NVM_APPLIED :
		status == AECP_ENTITY_MISBEHAVING ? NVM_FAULT : NVM_REFUSED;
}

static int model_ready(void *ctx)
{
	struct aecp_nvm *n = ctx;
	return n->core->cfg.model->count != 0u;
}

static enum nvm_apply refused(struct aecp_nvm *n, const struct aecp_map *m)
{
	aecp_map_refused(n->core, m);
	return NVM_REFUSED;
}

static enum nvm_apply apply(void *ctx, unsigned group, unsigned index, const uint8_t *p, unsigned len)
{
	struct aecp_nvm *n = ctx;
	if (group == NVM_G_MAPI || group == NVM_G_MAPO) {
		struct aecp_map *m = map(n, group, index);
		if (m == NULL || m->capacity > n->scratch_count) return NVM_FAULT;
		if (len != m->capacity * 8u) return refused(n, m);
		size_t count = 0;
		bool unused = false;
		for (size_t k = 0; k < m->capacity; ++k) {
			const uint8_t *r = p + k * 8u;
			bool erased = aecp_get64(r) == UINT64_MAX;
			if (erased) unused = true;
			else {
				if (unused) return refused(n, m); // No map edit on malformed framing.
				n->scratch[count++] = (struct aecp_mapping){(uint16_t)wire_be16(r),
					(uint16_t)wire_be16(r + 2), (uint16_t)wire_be16(r + 4), (uint16_t)wire_be16(r + 6)};
			}
		}
		unsigned status = aecp_map_restore(n->core, m, n->scratch, count);
		return status == AECP_BAD_ARGUMENTS ? refused(n, m) : verdict(status);
	}
	struct aecp_value v;
	return value(n, group, index, &v) ? verdict(aecp_value_restore(n->core, v, p, len)) : NVM_REFUSED;
}

static enum nvm_apply settle(void *ctx)
{
	struct aecp_nvm *n = ctx;
	return verdict(aecp_restore_settle(n->core));
}

static int rollback(void *ctx, enum nvm_walk walk)
{
	struct aecp_nvm *n = ctx;
	return walk == NVM_W_BIND || aecp_restore_defaults(n->core) ? 0 : -1;
}

static int latch(void *ctx, unsigned group, unsigned index, uint8_t *p, unsigned len)
{
	struct aecp_nvm *n = ctx;
	if (group == NVM_G_MAPI || group == NVM_G_MAPO) {
		struct aecp_map *m = map(n, group, index);
		if (m == NULL || len != m->capacity * 8u) return 0;
		memset(p, 0xff, len);
		for (size_t k = 0; k < m->count; ++k) {
			const struct aecp_mapping *r = &m->rows[k];
			aecp_put16(p + 8u*k, r->stream);
			aecp_put16(p + 8u*k + 2u, r->channel);
			aecp_put16(p + 8u*k + 4u, r->cluster);
			aecp_put16(p + 8u*k + 6u, r->cluster_channel);
		}
		return 1;
	}
	struct aecp_value v;
	return value(n, group, index, &v) && aecp_value_latch(n->core, v, p, len);
}

static void release(void *ctx)
{
	struct aecp_nvm *n = ctx;
	n->released = true; // The application opens AECP after this callback returns.
}

void aecp_nvm_init(struct aecp_nvm *n, struct aecp *core, const struct aecp_name_run *names, size_t count,
		   struct aecp_mapping *scratch, size_t capacity)
{
	memset(n, 0, sizeof *n);
	n->core = core; n->names = names; n->name_runs = count;
	n->scratch = scratch; n->scratch_count = capacity;
	n->port = (struct nvm_state){model_ready, apply, settle, rollback, latch, release, n};
}

// Every id nvm_rec_id_of returns has its bit: the names are layout 3's last block (#920).
_Static_assert(NVM_ID_NAME + MILAN_NVM3_N_NAME <= 32u * AECP_NVM_WORDS, "every record id of the shape has a pending bit");

// The record's id without the walk to its offset (nvm_rec_id_of): a mark costs
// the same in any pass (#665, the share in ctrl_loop.h).
static void mark(struct aecp_nvm *n, unsigned group, unsigned index)
{
	int id = nvm_rec_id_of(group, index);
	if (id < 0) return;
	uint32_t bit = 1u << ((unsigned)id % 32u);
	uint32_t *word = &n->pending[(unsigned)id / 32u];
	if ((*word & bit) == 0u) ++n->pending_count; // a record queued twice is delivered once
	*word |= bit;
}

void aecp_nvm_changed(struct aecp_nvm *n, enum aecp_change kind, uint16_t type, uint16_t index)
{
	switch (kind) {
	case AECP_CHANGE_CONFIGURATION: mark(n, NVM_G_CFG, 0); break;
	case AECP_CHANGE_RATE: mark(n, NVM_G_RATE, index); break;
	case AECP_CHANGE_CLOCK: mark(n, NVM_G_CLKS, index); break;
	case AECP_CHANGE_FORMAT: mark(n, type == 5u ? NVM_G_FMTI : NVM_G_FMTO, index); break;
	case AECP_CHANGE_LATENCY: mark(n, NVM_G_PTOF, index); break;
	case AECP_CHANGE_MAP: mark(n, type == 14u ? NVM_G_MAPI : NVM_G_MAPO, index); break;
	case AECP_CHANGE_NAME:
		for (size_t k = 0; k < n->name_runs; ++k) {
			const struct aecp_name_run *r = &n->names[k];
			unsigned at = (unsigned)index - r->index;
			if (r->type == type && at < r->count) mark(n, NVM_G_NAME, r->ordinal + at);
		}
		break;
	default: break;
	}
}

// The lowest pending record, one a pass. A clear word is passed over whole
// (#665: testing all 256 bits cost about 20,000 cycles of every pass), and a
// pass with nothing pending tests no word (#920: the space is 36 words).
bool aecp_nvm_poll(struct aecp_nvm *n)
{
	if (n->pending_count == 0u) {
		return false;
	}
	for (unsigned w = 0; w < sizeof n->pending / sizeof n->pending[0]; ++w) {
		uint32_t word = n->pending[w];
		if (word == 0u) {
			continue;
		}
		unsigned bit = 0;
		while ((word & 1u) == 0u) {
			word >>= 1;
			++bit;
		}
		n->pending[w] &= ~(1u << bit);
		--n->pending_count;
		nvm_store_changed_id(32u * w + bit);
		return true;
	}
	return false;
}
