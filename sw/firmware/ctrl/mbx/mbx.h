// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// mbx.h - the portable mailbox driver: rings, doorbells, the interrupt, time,
// fabric timers and events (#665 lane F0).
//
// This is the layer every protocol adapter is written against. It is
// portable C11: every fabric access goes through mbx_hal.h's three bus
// functions, every layout comes from the generated mbx_contract.h, and it
// allocates nothing, so the same file runs on the on-chip RISC-V, on a hard
// core and on the host against the mailbox model.
//
// The doorbells are the counter writes the contract defines: releasing an RX
// record writes RX_TAIL, committing a TX record writes TX_HEAD, consuming an
// event writes EVT_TAIL. The fabric holds the one interrupt high while an RX
// ring or the event ring holds a record (IRQ_STATUS levels), so a service
// pass that drains them leaves the line low.

// No synchronous callbacks (#678): a port must return before any core
// input is dispatched by the single bare-metal event loop. A port never
// calls back into a protocol core or the store, including on zero-delay
// timer arms or TX completion. Interrupts defer dispatch to the loop.
// F2 to F5 inherit this rule for every protocol port.

#ifndef MBX_H
#define MBX_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "mbx_contract.h"

#ifdef __cplusplus
extern "C" {
#endif

enum mbx_status {
	MBX_STATUS_OK = 0,      // done
	MBX_STATUS_EMPTY,       // nothing to take
	MBX_STATUS_FULL,        // the transmit ring has no room for the record now
	MBX_STATUS_BAD,         // refused: a malformed record or argument
	MBX_STATUS_LOST,        // mbx_tx_begin: the record before it was not committed, its move failed; none started
};

// One received frame, copied out of its receive ring.
struct mbx_frame {
	uint16_t len;                           // frame bytes
	uint8_t interface;                      // interface it arrived on
	uint32_t arrival_ms;                    // NOW_MS at its last byte
	uint8_t bytes[MBX_FRAME_BYTES_MAX];     // Ethernet header first, no FCS
};

// One fabric event, its four words decoded by type.
struct mbx_event {
	uint8_t type;           // MBX_EV_TYPE_*
	uint8_t interface;
	uint16_t seq;
	uint8_t timer_slot;     // TIMER
	uint16_t timer_tag;     // TIMER: the tag of the arm that expired
	uint32_t deadline_ms;   // TIMER
	uint32_t now_ms;        // TIMER, LINK and TICK: NOW_MS at posting
	bool link_up;           // LINK
	uint64_t gm_id;         // GM
	uint8_t domain;         // GM
	uint16_t tick_count;    // TICK: centiseconds since the previous TICK
	uint16_t desc_type;     // COUNTERS_CHANGED: the descriptor whose counters moved
	uint16_t desc_index;    // COUNTERS_CHANGED
	bool every;             // COUNTERS_CHANGED: every served descriptor may have moved (ALL)
	uint16_t count;         // AVB_INFO_CHANGED, AS_PATH_CHANGED, AMAP_LIVE_WRITE: changes coalesced
	// TIMESTAMP (contract 2.5): one event message's stamp, or its loss
	bool ts_egress;         // a transmitted frame's (else a received frame's)
	bool ts_ok;             // a measurement; false: the frame was not timed
	uint8_t ts_msg_type;    // its messageType
	uint16_t ts_seq;        // its sequenceId
	uint64_t ts_ns;         // the PHC's time, ns
};

// The face block's request and answer windows (contract 2.3), in the contract's order.
enum mbx_window { MBX_WIN_CTR, MBX_WIN_AMAP, MBX_WIN_EDIT, MBX_WIN_GSI, MBX_WINDOWS };
// Request registers a window holds at most.
#define MBX_WIN_REQUEST_WORDS 6u

// Check the window's ID and CAPS against the contract this firmware was built
// against and take the current counters. False means the bitstream carries
// another contract: the caller must not open a channel.
bool mbx_open(void);

// The filter's entity_id (OWN_EID), its channel gates (FILTER_EN) and the
// MAAP range of the range_overlap test.
void mbx_filter_set_own_eid(uint64_t entity_id);
void mbx_filter_open(uint32_t channel_mask);
void mbx_filter_set_maap_range(uint64_t base, uint16_t count);
// The 48-bit own unicast MAC of an interface (OWN_MAC_LO/HI), the destination
// an `own` match tuple takes on a frame that arrived on that interface. False,
// writing nothing, for an interface the contract does not have.
bool mbx_filter_set_own_mac(unsigned interface, uint64_t mac);
// Entry `entry` of an interface's bound-talker table (BOUND_EID, BOUND_EN):
// with bound, the adp channel passes that talker's ENTITY_AVAILABLE and
// ENTITY_DEPARTING on that interface (the eq_bound term); without, the entry
// no longer takes part. BOUND_EN is cleared before the identity is written, so
// a half-written entry never matches. False, writing nothing, for an interface
// or an entry the contract does not have.
bool mbx_filter_set_bound_talker(unsigned interface, unsigned entry, bool bound, uint64_t talker_entity_id);
// The publication block (contract 2.2): the class-D state the firmware
// owner publishes for interface `interface`'s datapath in the split placement
// (#665, comment 6088423771). Each call writes one register, and returns
// false, writing nothing, for an interface or a sink the contract does not
// have. The caller writes each value before it sends the response that
// promises it (docs/ARCHITECTURE_HW_SW_SPLIT.md, section 1).
//   mbx_pub_da_gate     DA_GATE: bit s, allocated source s satisfies acmp_declaring
//   mbx_pub_licence     LICENCE: bit s, source s holds its SRP licence
//   mbx_pub_idle_slope  IDLE_SLOPE: the bandwidth SRP admitted, bits per second
//   mbx_pub_domain      SR_DOMAIN: the operational SR class A priority and VID,
//                       and whether they were adopted from a received Domain
//   mbx_pub_talker_decl TALKER_DECL: bit s, source s has a Talker declaration
bool mbx_pub_da_gate(unsigned interface, uint32_t open);
bool mbx_pub_licence(unsigned interface, uint32_t active);
bool mbx_pub_idle_slope(unsigned interface, uint32_t bps);
bool mbx_pub_domain(unsigned interface, bool adopted, uint8_t priority, uint16_t vid);
bool mbx_pub_talker_decl(unsigned interface, uint32_t declared);
// The gPTP publication (contract 2.5): every GPTP_* word of the interface, in
// the contract's order (MBX_PUB_GPTP_WORDS of them, GPTP_GM_LO first), each
// written but GPTP_STATE, which is written last, so its GEN, which the caller
// moved, publishes them as one snapshot. Bus writes: MBX_PUB_GPTP_WORDS.
bool mbx_pub_gptp(unsigned interface, const uint32_t words[MBX_PUB_GPTP_WORDS]);
// Source `source`'s entry (contract 2.4): one word of its stream_id, SRC_SID_HI
// with high, else SRC_SID_LO, which the datapath stamps on the source's frames
// as SRC_SID_HI:SRC_SID_LO. The DA gate's owner writes both while the source's
// DA_GATE bit is clear (maap_mbx.c; #905). One write.
bool mbx_pub_src_sid(unsigned interface, unsigned source, bool high, uint32_t word);
// Sink `sink`'s entry, for a stream_id that moved: whether it is bound and
// started, and the stream_id it settled on, 0 for none. BINDING is written
// first, with SID_VALID clear; a nonzero stream_id is then written to SID_LO
// and SID_HI and published by setting SID_VALID, so a half-written stream_id
// never reaches the datapath. One write without a stream_id, four with one.
bool mbx_pub_sink(unsigned interface, unsigned sink, bool bound, bool started, uint64_t stream_id);
// Sink `sink`'s BINDING alone, for a stream_id that did not move: whether it is
// bound and started, with SID_VALID as the entry holds it, so the stream_id
// stays on the datapath through the write. One write.
bool mbx_pub_sink_binding(unsigned interface, unsigned sink, bool bound, bool started, bool sid_valid);
// The face block (contract 2.3; #665): the settings the firmware writes for
// interface `interface`'s datapath in the split placement, and the request
// windows its observation ports read. Each setting write names one register
// by its offset inside the
// interface's block (MBX_FACE_REG_F_*), a source's or a sink's entry by the
// entry's (MBX_FACE_SRC_REG_*, MBX_FACE_SNK_REG_*), and returns false, writing
// nothing, for an interface or an entry the contract does not have. A setting
// reaches the datapath only through a commit, which holds every setting until
// the datapath acknowledges it: a write while a commit waits is refused by the
// fabric, so write only while mbx_face_busy() is false.
bool mbx_face_write(unsigned interface, uint32_t reg, uint32_t value);
bool mbx_face_write_source(unsigned interface, unsigned source, uint32_t reg, uint32_t value);
bool mbx_face_write_sink(unsigned interface, unsigned sink, uint32_t reg, uint32_t value);
// F_STATUS.BUSY: a commit of interface `interface` waits for its acknowledgement.
bool mbx_face_busy(unsigned interface);
// Commit interface `interface`'s settings and wait for the acknowledgement,
// reading F_STATUS at most MBX_FACE_ACK_CYCLES + 1 times (each read takes a
// cycle or more, so the fabric's bound passes first). OK: acknowledged. FULL:
// a commit already waited, nothing was written. BAD: no acknowledgement within
// the bound, or no such interface; the commit, if one was written, still waits.
enum mbx_status mbx_face_commit(unsigned interface);
// One request through window `window` of interface `interface`: its request
// registers' words in the contract's order (CTR: CTR_REQ, CTR_WORD; AMAP:
// AMAP_REQ, AMAP_PAGE; EDIT: EDIT_REQ, EDIT_BEAT, EDIT_RECORD_LO, _HI,
// EDIT_VALUE_LO, _HI; GSI: GSI_REQ, GSI_SEL, GSI_PROP_LO, _HI), then GO, then
// STATUS read at most the window's wait_cycles + 1 times. OK: answered, the
// answer (DATA_HI:DATA_LO, or DATA) in *data. EMPTY: the datapath did not
// answer within the bound. FULL: a request already waited, nothing was
// written. BAD: no such interface or window.
enum mbx_status mbx_win_read(unsigned interface, unsigned window, const uint32_t *request, uint64_t *data);
// mbx_win_read writing only request words from .. to - 1 (to past the window's
// last is its last): every other request register keeps what an earlier request
// wrote, as the contract's rw registers do, so the beats of one EDIT transaction
// write EDIT_REQ once and each beat only what moves (#923).
enum mbx_status mbx_win_ask(unsigned interface, unsigned window, const uint32_t *request, unsigned from, unsigned to,
			    uint64_t *data);

// LICENCE.ACTIVE's bit for source `source` of interface `interface`, as the SRP
// owner last published it: the source is streaming (Milan v1.2 5.3.7.3). False
// for an interface or a source the contract does not have.
bool mbx_pub_licensed(unsigned interface, unsigned source);

// FILTER_MISMATCH: untagged frames of a control EtherType that matched no
// channel's tuple, saturating at 0xFFFF.
uint16_t mbx_filter_mismatch(void);

// Copy channel ch's next RX record into *f and release it (RX_TAIL).
// EMPTY when the ring is empty; BAD when the record is malformed, in which
// case the ring is resynchronised to RX_HEAD.
enum mbx_status mbx_rx_take(unsigned ch, struct mbx_frame *f);

// Snapshot the published RX prefix and test whether the consumed cursor is
// still at or before it. A lifecycle consumer can discard that prefix for
// one interface while retaining other interfaces. Check on each bounded
// pass; comparison is modulo 2^16 and must not span 32768 consumed words.
uint16_t mbx_rx_mark(unsigned ch);
bool mbx_rx_before(unsigned ch, uint16_t mark);
// A record not yet taken stands before mark.
bool mbx_rx_waiting(unsigned ch, uint16_t mark);
// The frame length channel ch's next RX record's header word states, the record left in the ring (#977: THE DRAIN's
// charge, ctrl_loop.h). Read only while a record waits (mbx_rx_waiting). A header that is no record may state more
// than MBX_FRAME_BYTES_MAX, which only charges more: mbx_rx_take refuses it.
uint16_t mbx_rx_next_len(unsigned ch);
// The byte at offset `at` of the frame of channel ch's next RX record, the record left in the ring (#977). Read only
// while a record waits and for `at` under its length.
uint8_t mbx_rx_next_byte(unsigned ch, unsigned at);

// Write one frame as a TX record of channel ch and commit it (TX_HEAD).
// FULL when the ring lacks the room now; BAD for a length outside 14 to the
// channel's max_frame_bytes or an unknown interface, and for a frame the
// record mover failed to move. Frames leave in the order they were
// committed, across every channel.
enum mbx_status mbx_tx_send(unsigned ch, unsigned interface, const uint8_t *frame, uint16_t len);
// mbx_tx_send in two halves (#665: a notice to every recipient): mbx_tx_begin
// commits the record before it and starts this one, and mbx_tx_commit, or the
// next mbx_tx_begin, commits it. Between them the mover may be reading frame,
// so the caller leaves it alone, and makes no other access to the channel or
// the window: a window access waits for the move and can hold it up. A frame
// the mover cannot take in one go, off a word, goes through the word loop.
// A record's commit judges the move that record started and no other (the
// mover's ERR stays set until its next start, mbx_dma.h): a record the word
// loop wrote is committed whatever a move before it left. A record whose own
// move failed is not committed, and the failure is reported for that record:
// mbx_tx_commit is false, and mbx_tx_begin, which commits the record before
// its own, is LOST and starts nothing, so its caller sends that record again
// before this one.
enum mbx_status mbx_tx_begin(unsigned ch, unsigned interface, const uint8_t *frame, uint16_t len);
bool mbx_tx_commit(unsigned ch);

// Take the next fabric event and release it (EVT_TAIL); false when none.
bool mbx_event_take(struct mbx_event *ev);

// A posted centisecond still precedes a new timer arm. Inspect the bounded
// event-ring prefix without consuming it; other event types do not block.
bool mbx_tick_pending(void);

// NOW_MS, the time base of every timer deadline.
uint32_t mbx_now_ms(void);

// Arm a fabric timer slot to expire at deadline_ms with the caller's tag, or
// cancel it. An expiry already posted keeps the tag of the arm it belongs to.
void mbx_timer_arm(unsigned slot, uint16_t tag, uint32_t deadline_ms);
void mbx_timer_cancel(unsigned slot);

// Start or stop the centisecond TICK events (TICK_CTL.EN).
void mbx_tick_enable(bool enable);

// The link level and the grandmaster of an interface, read coherently.
bool mbx_link_up(unsigned interface);
uint64_t mbx_gm_id(unsigned interface, uint8_t *domain);

// The interrupt: the raw causes, the enables, and the sticky error.
uint32_t mbx_irq_status(void);
void mbx_irq_enable(uint32_t mask);
void mbx_irq_clear_err(void);

#ifdef __cplusplus
}
#endif

#endif // MBX_H
