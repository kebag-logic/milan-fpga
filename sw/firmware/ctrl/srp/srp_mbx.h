// SPDX-License-Identifier: CERN-OHL-W-2.0
// lwSRP end-station state on the per-interface mailbox. Ports never call
// back into this adapter synchronously. All inputs run on the event loop.
#ifndef CTRL_SRP_MBX_H
#define CTRL_SRP_MBX_H
#include "ctrl_loop.h"
#include "ctrl_pool.h"
#ifndef CTRL_SRP_SOURCES
#error "Generate and force-include srp_entity_gen.h before compiling SRP"
#endif
#ifndef CTRL_SRP_SINKS
#error "Generate and force-include srp_entity_gen.h before compiling SRP"
#endif
#ifdef __cplusplus
extern "C" {
#endif
#include "shish_lan/msrp.h"
#include "shish_lan/mvrp.h"
// The lanes of an interface's sink index (srp_interface, lane_first): a sink's lane is its StreamID's last byte modulo
// this, so the StreamIDs of one talker, which differ in their unique ID, fall in lanes of their own (#977).
#define SRP_SINK_LANES 16u
// IEEE 802.1Q-2018 35.2.2.8.7: a Talker Failed's FailureInformation, the
// failing bridge's 8-octet identifier, then its failure code
#define SRP_FAILURE_BYTES 9u
struct srp_source {
    struct msrp_talker_adv value;
    bool allocated;
    // The FailureInformation it declares while it declares Talker Failed, zero
    // otherwise: what its GET_STREAM_INFO reports (Milan v1.2 5.4.2.10.2).
    uint8_t failure_info[SRP_FAILURE_BYTES];
};
struct srp_sink {
    struct msrp_stream_id stream_id;
    uint8_t dest_mac[6];
    uint16_t vid;
    bool bound;
    bool vlan_requested;
    bool vlan_sent;
    uint8_t desired;
    uint8_t declared;
    uint8_t registered_kinds; // copied indication state: bit 0 Failed, bit 1 Advertise
    // The kinds registered for its StreamID whatever their destination and VID, the same bits, as the registrar walk
    // copies them: a final unbinding with both holds the latest (#925, srp_mbx_bind).
    uint8_t stream_kinds;
    // The kind (that bit) of its StreamID's latest Talker registration on the interface, 0 none, which decides while
    // both kinds are registered (#925, listener_kind).
    uint8_t latest_kind;
    // Latest continuous kind before the first withdrawal of this binding.
    // A later receive cannot erase that withdrawal before ACMP consumes it.
    uint8_t feedback_kind;
    bool withdrawn;
    // What the matching registrations carry, for GET_STREAM_INFO (Milan v1.2
    // 5.4.2.10.1): each kind's AccumulatedLatency, and the Talker Failed's
    // FailureInformation. They hold the last value registered of each kind;
    // registered_kinds says which are registered now. The octets before the
    // words, in the bytes' padding: a sink of 44 B keeps an 8x8 image's two
    // interfaces and SRP's fields after them within a load's 12-bit offset
    // (#665: the 8x8 platform images' ledger).
    uint8_t failure_info[SRP_FAILURE_BYTES];
    uint32_t advertise_latency;
    uint32_t failed_latency;
};
struct srp_mbx;
struct srp_interface {
    struct srp_mbx *owner;
    unsigned index;
    uint64_t mac;
    struct mrp_app *msrp;
    struct mrp_app *mvrp;
    struct msrp_ctx msrp_ctx;
    struct mvrp_ctx mvrp_ctx;
    struct msrp_domain domain;
    struct msrp_domain next_domain;
    struct srp_source sources[CTRL_SRP_SOURCES];
    struct srp_sink sinks[CTRL_SRP_SINKS];
    bool admitted[CTRL_SRP_SOURCES];
    bool registered[CTRL_SRP_SOURCES];
    bool listener_present[CTRL_SRP_SOURCES];
    bool active[CTRL_SRP_SOURCES];
    bool stop_owed[CTRL_SRP_SOURCES];
    // The Listener declaration registered for each source's stream on this interface as its indication last copied it
    // (IEEE 802.1Q-2018 35.2.2.7.2: 1 Asking Failed, 2 Ready, 3 Ready Failed; 0, Ignore, at a registration's end), what
    // its STREAM_OUTPUT shows while the source's DA gate is open: a change there is noticed too (#957, listener).
    uint8_t declaration[CTRL_SRP_SOURCES];
    uint16_t rx_mark;
    bool discard_prefix;
    bool link_seen;
    bool link;
    // Bit 0 the level the last LINK the loop dispatched carried, the register's at attach; bit 1 set by a poll that
    // read an UP no LINK carried, cleared by one that reads a DOWN. The poll takes an UP only while bit 0 is set, or
    // once no LINK is owed after bit 1 was set (#973; srp_mbx.c, carried_up)
    uint8_t link_carried;
    bool vlan_sent;
    bool domain_owed;
    // A Talker's indication, a declaration or a binding changed what snapshot
    // copies since it last walked the registrar: it walks only then (#665). A
    // Listener's change is copied where lwSRP reports it, with no walk, and a
    // Registrar change owes none, each such change of what the walk copies
    // coming with an indication (#930).
    bool stale;
    // The sinks, bit k sink k, whose registered kinds a Talker's indication changed since the receive filter last
    // took them (srp_mbx.c, talker_changed and interested_msrp; #977).
    uint32_t touched;
    // The bound sinks by their StreamID's last byte, in SRP_SINK_LANES lanes: a lane's first sink plus one (0 none),
    // and each sink's next in its lane plus one, each lane ascending, rebuilt by every binding (srp_mbx.c,
    // index_sinks). A Talker's indication, the receive filter and the walk visit only the sinks of its StreamID's
    // lane, where each visited every sink (#977, its ruling of 2026-11-23, item 5).
    uint8_t lane_first[SRP_SINK_LANES];
    uint8_t lane_next[CTRL_SRP_SINKS];
    // The interface's bound sinks, counted where index_sinks rebuilds the index: the Talker values a record can register
    // for its bindings, beside the kept ones (keep_talker, SRP_RECORD_VALUES; #977).
    uint8_t bound_sinks;
    // A participant may hold an attribute mrp_reclaim frees: poll reclaims
    // only then (#665). It is set where one may arise: an attribute's change
    // into a state mrp_reclaim frees, or one a receive created and left in the
    // state of its creation (srp_mbx.c, moved and apply_receive; #665's
    // ruling of 2026-11-20, item 3).
    bool reclaim;
    // Polls left until a reset's new participants are built, the first of them
    // the reset's own pass; receive waits until then (#665, srp_bounds.h).
    uint8_t reopen_polls;
    bool reopening;
    // An Applicant or Registrar of its participants changed since its retained
    // receive's last refusal (moved), which a retry waits for (#665).
    bool moved;
    // The Talker declarations (#895), bit s source s: its SRP parameters valid
    // on this interface (srp_mbx_gate), declared (TALKER_DECL), and its
    // destination changed since it was last declared; sources_owed while a
    // change waits for THE TRANSMIT (declare_sources).
    uint32_t gate;
    uint32_t talkers;
    uint32_t readdressed;
    bool sources_owed;
    // What a source's STREAM_OUTPUT GET_STREAM_INFO shows of its declaration (#936; Milan v1.2 5.4.5.2, Table 5.22:
    // the Talker declaration state, the failure code, the stream VLAN ID), bit s source s: shown and shown_advertise
    // hold talkers and its Talker Advertises as declare_sources last published them, shown_vid the VID they carry,
    // and noticed the sources declared, withdrawn, swapped between Advertise and Failed or carrying another VID, or
    // whose Listener's declaration changed while their DA gate is open (#957, listener), since the composition last
    // took it (ctrl_app_srp.c), which AECP notifies. A reset keeps them, as talkers.
    uint32_t shown;
    uint32_t shown_advertise;
    uint32_t noticed;
    uint16_t shown_vid;
    // srp_mbx_gate's base at its last call, once one was taken: a call with
    // that base and the gate it left changes nothing, so it returns at once
    // (#895). Only srp_mbx_init and srp_mbx_gate write the gate and the
    // sources' destinations, and init clears both fields.
    bool gate_seen;
    // The changes out of the state an attribute is created in that lwSRP
    // reported in the receive now applying, one for each attribute it
    // created that changed (moved, apply_receive; #665's ruling of
    // 2026-11-20, item 3): at most the attribute blocks of the pool, under
    // 256. Here, in the room before gate_base's alignment.
    uint8_t fresh;
    uint64_t gate_base;
};
typedef void (*srp_licence_fn)(void *ctx, unsigned interface, unsigned source, bool active);
struct srp_mbx_config {
    uint64_t mac[MBX_N_IF];
    const struct srp_source *sources[MBX_N_IF];
    uint32_t link_rate_bps;
    srp_licence_fn licence;
    void *ctx;
    // Every source's SRP parameters valid from init, for a composition with no
    // MAAP DA gate; a composition with one leaves it false and drives
    // srp_mbx_gate (#895).
    bool sources_valid;
};
// The Talker attributes an interface keeps for StreamIDs none of its bindings holds, so a binding made later takes
// their registration (#969; Milan v1.2 5.3.8.5, 5.5.3.5.18 step 4; IEEE 802.1Q-2018 10.7.8's NOTE, a likely future
// Member): one for each STREAM_INPUT of the shape, as the release processor's listener keeps (KL_srp_listener_fsm.sv,
// its port registrars), each an lwSRP attribute and so a medium block of the pool. The pool's fixed 16 an interface
// funds them: beside its sources' three and its sinks' four, an interface's attributes are its Domain's and its
// default VID's, at most four while a Domain is adopted (srp_mbx.c change_domain: the old and the new of each), so
// up to 12 kept leave the rest the pool held before.
// The count is the platform's figure: a platform whose registrar holds more of what it receives, as a full participant
// registers it (IEEE 802.1Q-2018 10.7.8), states its own before this header, in the platform header ctrl_loop.h takes.
// The FPGA images state none and keep one for each STREAM_INPUT, the population #977 bounds.
#ifndef SRP_KEPT_TALKERS
#define SRP_KEPT_TALKERS CTRL_SRP_SINKS
#endif
// V, the Talker values one SRP record may register on an interface (#977, its ruling of 2026-11-27 on the population
// bound, item 2): 4 at 1x1/1if and 9 at 8x8/1if. The receive filter keeps at most min(SRP_KEPT_TALKERS, V - bound
// sinks) Talkers beside the bound ones (keep_talker), so a record registers at most V, and THE DRAIN charges each
// Talker vector at most V (rx_charge). At the shapes whose registration THE DRAIN does not charge, V is the whole
// population and bounds none.
#if CTRL_LOOP_SHAPE(1u, 2u, 2u)
#define SRP_RECORD_VALUES 4u
#elif CTRL_LOOP_SHAPE(1u, 9u, 9u)
#define SRP_RECORD_VALUES 9u
#else
#define SRP_RECORD_VALUES (CTRL_SRP_SINKS + SRP_KEPT_TALKERS)
#endif
#define SRP_POOL_FIXED_BLOCKS 16u
#define SRP_POOL_DOMAIN_BLOCKS 4u
struct srp_kept {
    struct msrp_stream_id stream_id;
    uint8_t kind;   // the attribute's: 1 Talker Failed, 2 Talker Advertise (srp_sink.registered_kinds' bits)
};
// Pool counts are derived from the compiled entity shape. The caller owns
// the statically declared arena and binds it through shlan_port_bind_pool.
#define SRP_POOL_SMALL_BLOCKS (2u * MBX_N_IF)
// The medium blocks a platform's figure keeps past what the fixed blocks fund, each interface: none where it keeps one
// for each STREAM_INPUT, so the FPGA images' pools are as they were.
#define SRP_POOL_KEPT_BLOCKS (SRP_KEPT_TALKERS + SRP_POOL_DOMAIN_BLOCKS > SRP_POOL_FIXED_BLOCKS ? \
                              SRP_KEPT_TALKERS + SRP_POOL_DOMAIN_BLOCKS - SRP_POOL_FIXED_BLOCKS : 0u)
#define SRP_POOL_MEDIUM_BLOCKS \
    ((SRP_POOL_FIXED_BLOCKS + SRP_POOL_KEPT_BLOCKS + 3u * CTRL_SRP_SOURCES + 4u * CTRL_SRP_SINKS) * MBX_N_IF)
#define SRP_POOL_LARGE_BLOCKS (2u * MBX_N_IF)
#define SRP_POOL_N_CLASSES 3u
#define SRP_POOL_ARENA_BYTES (SRP_POOL_SMALL_BLOCKS * 96u + SRP_POOL_MEDIUM_BLOCKS * 288u + SRP_POOL_LARGE_BLOCKS * 544u)
// A StreamID no binding of its interface holds while its Talker Advertise and Talker Failed both stay registered, or
// since a registration it was kept for (#969, talker_changed), and the kind registered latest, which its next binding
// takes (#925, srp_mbx_bind). Each registration is an lwSRP attribute, whose instance takes a medium or large block (it
// is over the small class's 64 bytes). A StreamID held with both kinds has both of its own, and one held with one kind
// has a kept one, at most SRP_KEPT_TALKERS an interface: so half the pool's medium and large blocks and half the kept
// bound bound the StreamIDs held.
struct srp_held {
    struct msrp_stream_id stream_id;
    uint8_t interface;
    uint8_t latest_kind;
};
#define SRP_HELD_STREAMS ((SRP_POOL_MEDIUM_BLOCKS + SRP_POOL_LARGE_BLOCKS + SRP_KEPT_TALKERS * MBX_N_IF) / 2u)
struct srp_mbx {
    struct srp_interface ifs[MBX_N_IF];
    struct ctrl_loop *loop;
    struct srp_mbx_config config;
    uint16_t owed_len;
    unsigned owed_if;
    uint16_t owed_ethertype;
    unsigned cursor;
    // The interface whose build goes first when more than one is due: a poll
    // builds one interface at most (#665, srp_bounds.h).
    unsigned build_turn;
    bool busy;
    bool initialized;
    uint32_t reentries;
    uint32_t refused;
    uint32_t rx_discarded; // allocation refusal still present at the receive deadline
    uint32_t malformed;
    uint32_t received;
    uint32_t transmitted;
    uint32_t stops;
    uint32_t walks;        // registrar walks snapshot made (#665)
    // What THE TRANSMIT owes, read whole (tx_owed) by its due and the poll: the interfaces that owe an MRPDU now, bit n
    // interface n (THE TRANSMIT's pass), and the participant + 1 a build resumes at in the next slice, 0 none (THE
    // TIERS). A build's pause takes its interface's due, so a due set again before the build ends is owed after it.
    union {
        struct {
            uint8_t tx_due;
            uint8_t tx_resume;
        };
        uint16_t tx_owed;
    };
    uint8_t join_left[2u * MBX_N_IF];  // each participant's join timer: centiseconds left, 0 idle (tick)
    // The retained receive's retry (#665): the blocks the pools had returned at its last refusal (ctrl_pool_returned),
    // and whether a retry was made since the last centisecond (tick).
    uint32_t pending_freed;
    bool retry_spent;
    // The centiseconds each source's withdrawal still holds a changed
    // destination back (#895, declare_sources).
    uint16_t held_cs[CTRL_SRP_SOURCES];
    // The StreamIDs held, the first held_count of held (#925, srp_held).
    uint8_t held_count;
    // THE TRANSMIT's declarations a call made that re-declared a Listener or joined a VLAN, and whether the last call
    // ended on them, its build owed to the next (srp_mbx.c, transmit; CTRL_LOOP_DECLARE_ALONE, #977).
    uint8_t declarations;
    bool declared_alone;
    // Each interface's Talker attributes kept for StreamIDs none of its bindings holds (#969, srp_mbx.c keep_talker),
    // before the frames, within a load's reach of the adapter's address with one interface: kept_count is those its
    // participant held at the last count of them (count_kept) and each one the filter kept since, at most the pool's
    // attribute blocks, under 256, and kept lists the first SRP_KEPT_TALKERS of them; kept_due, what owes the next
    // receive a count (srp_mbx.c SRP_KEPT_BOUND, SRP_KEPT_PENDING), and kept_returned, the blocks the pools had
    // returned at that count (ctrl_pool_returned). A reset zeroes the count with the participants (reset_interface).
    uint32_t kept_returned[MBX_N_IF];
    uint8_t kept_count[MBX_N_IF];
    uint8_t kept_due[MBX_N_IF];
    struct srp_kept kept[MBX_N_IF][SRP_KEPT_TALKERS];
    // The last octets of the StreamIDs each interface's kept list lists and of those held, bit b of word b / 32 for an
    // octet b, which each list's search reads first (#977, srp_mbx.c keep_talker, held_stream): a bit is set with each
    // one listed or held; the kept list's are zeroed with its count, the held table's once it holds none.
    uint32_t kept_octets[MBX_N_IF][8];
    uint32_t held_octets[8];
    // After them, as it is read only through a scan from its start (#925).
    struct srp_held held[SRP_HELD_STREAMS];
    // The two frame buffers last, so every other field sits within a load's
    // reach of the adapter's address (#665: the retry's code fits the ledger).
    // lwSRP builds each MRPDU at owed_frame + 14 and the adapter writes the
    // Ethernet header before it, so a frame is never copied (#665).
    struct mbx_frame pending_rx; // len is zero unless receive must retry
    uint8_t owed_frame[MBX_FRAME_BYTES_MAX];
};
extern const struct ctrl_pool_class srp_pool_classes[SRP_POOL_N_CLASSES];
// Whether the Listener SRP registers for source n's stream on interface i asks failed: one is registered (any
// declaration) and it is neither Ready nor Ready Failed (IEEE 802.1Q-2018 35.2.2.7.2). The one rule of a source's
// GET_TX_STATE_RESPONSE REGISTERING_FAILED (Milan v1.2 5.5.4.3, Table 5.47; ctrl_app_srp.c source) and of its
// STREAM_OUTPUT's GET_STREAM_INFO REGISTERING_FAILED (Table 5.11; ctrl_app_aecp.c output), on every platform.
static inline bool srp_mbx_asking_failed(const struct srp_interface *i, unsigned n)
{
    return i->listener_present[n] && !i->registered[n];
}
bool srp_mbx_init(struct srp_mbx *m, const struct srp_mbx_config *config);
bool srp_mbx_attach(struct srp_mbx *m, struct ctrl_loop *loop);
void srp_mbx_destroy(struct srp_mbx *m);
// ACMP-facing port. A false result leaves the binding unchanged; retry
// after owed transmission commits and retained reception completes or expires.
// Null identity unbinds.
bool srp_mbx_bind(struct srp_mbx *m, unsigned interface, unsigned sink,
                  const struct msrp_stream_id *identity, const uint8_t dest_mac[6], uint16_t vid);
// MAAP-facing port (#895): the sources of interface whose SRP parameters are
// valid (bit s, source s), Milan v1.2 4.3.3.1: MAAP allocated the destination
// with no conflict, and a PROBE_TX_COMMAND for the output arrived in the last
// 15 s or a matching Listener is registered (the MAAP adapter's DA gate), and
// the range base it allocated. Each valid source's destination is base + s
// (Milan v1.2 5.5.4.1), declared while it stays valid. It records the change,
// which THE TRANSMIT declares; it calls no lwSRP function and makes no mailbox
// access. False before attach, after destroy, for an interface out of range
// and on reentry, when nothing is recorded.
bool srp_mbx_gate(struct srp_mbx *m, unsigned interface, uint32_t valid, uint64_t base);
#ifdef __cplusplus
}
#endif
#endif
