// SPDX-License-Identifier: CERN-OHL-W-2.0
#ifndef CTRL_AECP_INTERNAL_H
#define CTRL_AECP_INTERNAL_H
#include "aecp.h"
#include "wire.h"
#include <string.h>

// Fields in 32-bit arithmetic: wire_put_be shifts its value as 64 bits, a runtime
// call a byte on RV32 (#665: a notice's build sets how many a pass carries).
void aecp_put16(uint8_t *, uint32_t);
void aecp_put32(uint8_t *, uint32_t);
void aecp_put48(uint8_t *, uint64_t);
void aecp_put64(uint8_t *, uint64_t);
// Big-endian fields read through one out-of-line copy: at -Os each object that calls wire.h's static
// inline readers keeps a copy of its own (the 8x8 two-interface platform image's ledger, #665).
uint32_t aecp_get32(const uint8_t *);
uint64_t aecp_get64(const uint8_t *);
bool aecp_enter(struct aecp *);
void aecp_port_begin(struct aecp *);
void aecp_port_end(struct aecp *);

// The model's first descriptor of a key, or NULL. It answers from aecp.runs,
// which aecp_index builds from the keys as they are: aecp_init calls it, and a
// key changed after that is found only once aecp_index runs again (#665).
struct aecp_descriptor *aecp_find(struct aecp *, uint16_t, uint16_t, uint16_t);
void aecp_index(struct aecp *);
bool aecp_other_lock(const struct aecp *);
bool aecp_foreign_lock(const struct aecp *);
unsigned aecp_name_offset(uint16_t, uint16_t);
unsigned aecp_scalar_validate(struct aecp *, const struct aecp_descriptor *, enum aecp_change, const uint8_t *);
bool aecp_overridden(const struct aecp *, const struct aecp_descriptor *, unsigned);
void aecp_override(struct aecp *, const struct aecp_descriptor *, unsigned);
void aecp_note(struct aecp *, enum aecp_change, uint16_t, uint16_t);
// Record the n bytes at a value a command is about to change (#665).
void aecp_keep(struct aecp *, void *, size_t);
// A stream's observation, brief as the caller sets it: a running check's reads bound and running alone (#894, #943).
bool aecp_stream_read(struct aecp *, uint16_t, uint16_t, struct aecp_stream_info *);
// A response's Ethernet header and AECPDU common data, through command_type.
#define AECP_HEADER_BYTES 38u
// Command-specific data only. The caller provides AECP_FRAME_BYTES of output
// space, disjoint from the input. This call writes every one of the *bytes
// bytes of output it answers with, so none depends on what the buffer held,
// and zeroes no more than its fixed body (#665).
unsigned aecp_command(struct aecp *, unsigned, uint16_t, const uint8_t *, size_t,
		      uint8_t *, size_t *);
// The checks the waiting command (aecp.held) makes again once applied: AECP_SUCCESS, or the status it is refused
// with (#950).
unsigned aecp_again(struct aecp *);
unsigned aecp_map_command(struct aecp *, uint16_t, const uint8_t *, size_t,
			  uint8_t *, size_t *);
bool aecp_maps_allow_format(struct aecp *, uint16_t, uint16_t, uint64_t);
unsigned aecp_registry_command(struct aecp *, unsigned, uint16_t, uint64_t,
			      const uint8_t *, size_t, uint8_t *, size_t *);
#define AECP_IDENTIFY_CONTROL_TYPE 0x90e0f00000000001ull
#define AECP_CONTROL_TYPE_OFFSET 82u
#define AECP_IDENTIFY_VALUE_OFFSET 108u
static inline bool aecp_is_identify(const struct aecp_descriptor *d)
{
	return d->length > AECP_IDENTIFY_VALUE_OFFSET &&
	       wire_be64(d->value + AECP_CONTROL_TYPE_OFFSET) == AECP_IDENTIFY_CONTROL_TYPE;
}
// Remember the old value and timer, then publish the write and apply CONTROL.reset_time (microseconds).
void aecp_identify_set(struct aecp *, struct aecp_descriptor *, uint16_t index, uint8_t value);

#endif
