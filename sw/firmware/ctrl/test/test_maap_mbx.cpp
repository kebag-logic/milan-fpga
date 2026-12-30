// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
// H-MAAP observes original inputs and accepted TX_HEAD writes on the host.
#include <gtest/gtest.h>
#include <algorithm>
#include <array>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <memory>
#include <vector>

#include "fw_gtest.hpp"
#include "ctrl_app.h"
#include "maap_mbx.h"
#include "maap_csr.h"
#include "mbx_model.h"
#include "wire.h"

FW_TALLY_LABEL("ctrl H-MAAP mailbox");

namespace {
constexpr std::uint64_t kMac = 0x020000000080ULL;
constexpr std::uint64_t kBase = 0x91e0f0000100ULL;
using Frame = std::array<std::uint8_t, 60>;

Frame incoming(unsigned type, std::uint64_t destination = MAAP_MULTICAST,
               std::uint64_t requested = kBase) {
    Frame f{};
    wire_put_be(f.data(), destination, 6); wire_put_be(f.data() + 6, 0x060000000040ULL, 6);
    f[12] = 0x22; f[13] = 0xf0; f[14] = 0xfe; f[15] = static_cast<std::uint8_t>(type);
    f[16] = 8; f[17] = 16;
    wire_put_be(f.data() + 26, requested, 6); f[33] = 8;
    if (type == 2) { wire_put_be(f.data() + 34, requested, 6); f[41] = 8; }
    return f;
}

class MaapHost : public ::testing::Test {
 protected:
    mbx_model model{};
    ctrl_loop loop{};
    maap_mbx adapter{};
    acmp declaration_owner{};
    acmp_ports declaration_ports{};
    acmp_env declaration_env{};
    std::array<std::uint64_t, MBX_N_IF> macs{};
    std::array<bool, MBX_N_IF> valid{};
    // The source owner is independent of MAAP's range validity.
    std::array<bool, ACMP_MAX_SOURCES> source_valid{};
    // the interface's DA_GATE in the publication block when its allocation was reported
    std::array<std::uint32_t, MBX_N_IF> gate_at_report{};
    std::vector<std::uint64_t> commits;
    // Reference bus: 100 ns per ordered transaction. No measured CPU claim.
    std::uint64_t now_ns = 0;

    static uint32_t declaration_now(void* ctx) {
        return static_cast<MaapHost*>(ctx)->model.now_ms;
    }
    static bool declaration_send(void*, unsigned, const uint8_t*, size_t) { return true; }
    static void declaration_source(void* ctx, unsigned source, acmp_source_state* state) {
        auto* r = static_cast<MaapHost*>(ctx);
        for (const auto& i : r->adapter.ifs)
            EXPECT_FALSE(i.core.in_call) << "declaration query stays outside MAAP callbacks";
        state->dest_mac_valid = r->source_valid[source];
    }
    static uint32_t expected_gate(unsigned interface) {
        return MBX_N_IF == 1u ? 0xffu : interface == 0u ? 0x55u : 0xaau;
    }
    void listeners(bool present) {
        for (unsigned source = 0; source < 8; ++source) {
            ASSERT_TRUE(acmp_listener_registered(&declaration_owner, source % MBX_N_IF, source, present));
        }
    }
    void probe(unsigned source = 0) {
        std::array<uint8_t, 70> frame{};
        wire_put_be(frame.data() + 12, 0x22f0u, 2);
        frame[14] = 0xfcu;
        frame[17] = 44u;
        wire_put_be(frame.data() + 34, 1u, 8);
        wire_put_be(frame.data() + 50, source, 2);
        acmp_rx(&declaration_owner, source % MBX_N_IF, frame.data(), frame.size());
    }

    static void allocation(void* ctx, unsigned interface, std::uint64_t, std::uint16_t, bool good) {
        auto* r = static_cast<MaapHost*>(ctx);
        r->valid.at(interface) = good;
        r->gate_at_report.at(interface) = r->gate(interface);
    }
    std::uint32_t gate(unsigned interface) const {
        mbx_model_pub v;
        mbx_model_pub_view(&model, interface, &v);
        return v.da_gate;
    }
    static void trace(void* ctx, bool write, std::uint32_t offset, std::uint32_t) {
        auto& r = *static_cast<MaapHost*>(ctx);
        auto prior_ms = r.now_ns / 1000000u;
        r.now_ns += 100;
        mbx_model_advance_ms(&r.model, static_cast<unsigned>(r.now_ns / 1000000u - prior_ms));
        if (write && offset == MBX_CH_BASE + MBX_CH_STRIDE * MBX_CH_MAAP + MBX_CH_REG_TX_HEAD)
            r.commits.push_back(r.now_ns);
    }
    void SetUp() override {
        source_valid.fill(true);
        mbx_model_reset(&model); mbx_model_bind(&model, nullptr, nullptr); mbx_host_trace(trace, this);
        ctrl_loop_init(&loop);
        for (unsigned k = 0; k < MBX_N_IF; ++k) { macs[k] = kMac + k; mbx_model_set_link(&model, k, true); }
        ASSERT_TRUE(maap_mbx_init(&adapter, macs.data(), 8, 2, allocation, this));
        acmp_config config{};
        config.entity_id = 1u;
        config.n_interfaces = MBX_N_IF;
        config.n_sources = 8u;
        config.da_fresh_ms = 15000u;
        for (unsigned source = 0; source < 8; ++source) config.source_interface[source] = source % MBX_N_IF;
        declaration_ports.ctx = this;
        declaration_ports.now_ms = declaration_now;
        declaration_ports.send = declaration_send;
        declaration_env.ctx = this;
        declaration_env.source = declaration_source;
        ASSERT_TRUE(acmp_init(&declaration_owner, &config, &declaration_ports, &declaration_env));
        listeners(true);
        maap_mbx_bind_acmp(&adapter, &declaration_owner);
        ASSERT_TRUE(maap_mbx_attach(&adapter, &loop));
        ASSERT_TRUE(ctrl_loop_open(&loop, 1, macs.data()));
        ASSERT_TRUE(maap_mbx_start(&adapter, kBase));
        ctrl_loop_service(&loop);
    }
    void TearDown() override {
        EXPECT_EQ(mbx_tx_refused(), 0u) << "no frame of MAAP's is one the mailbox driver refuses";
        mbx_host_trace(nullptr, nullptr);
    }
    std::uint64_t accesses() const { return model.reads + model.writes; }
    void advance(unsigned ms) { now_ns += static_cast<std::uint64_t>(ms) * 1000000; mbx_model_advance_ms(&model, ms); }
    void expiry(unsigned interface = 0) {
        const auto slot = adapter.ifs[interface].slot;
        ASSERT_TRUE(model.timers[slot].armed);
        advance(model.timers[slot].deadline_ms - model.now_ms);
        ctrl_loop_service(&loop);
    }
    void acquire() {
        // Other interface expiries can share the pass; stop them for this path.
        for (unsigned k = 1; k < MBX_N_IF; ++k) maap_release(&adapter.ifs[k].core);
        for (unsigned k = 0; k < 3; ++k) expiry();
        ASSERT_TRUE(valid[0]);
    }
    bool inject(const Frame& f, unsigned interface = 0, unsigned len = 60) {
        return mbx_model_rx(&model, f.data(), len, interface);
    }
    bool service_bound(std::uint64_t start) const {
        return !commits.empty() && commits.back() - start <= 10000000ULL;
    }
};

TEST_F(MaapHost, HMaapTimerCommitsAndIntervals) {
    for (unsigned k = 1; k < MBX_N_IF; ++k) maap_release(&adapter.ifs[k].core);
    for (unsigned k = 0; k < 4; ++k) {
        const auto slot = adapter.ifs[0].slot;
        const auto wait = model.timers[slot].deadline_ms - model.now_ms;
        auto deadline = now_ns - now_ns % 1000000u + static_cast<std::uint64_t>(wait) * 1000000u;
        auto before = accesses();
        expiry();
        EXPECT_TRUE(service_bound(deadline)) << "H-MAAP original timer deadline to TX_HEAD within 10 ms";
        EXPECT_LE(accesses() - before, MAAP_MBX_PASS_MAX) << "H-MAAP event work bound";
        std::printf("  H-MAAP timer %u: %llu accesses, %llu ns from original deadline (model)\n", k,
                    static_cast<unsigned long long>(accesses() - before),
                    static_cast<unsigned long long>(commits.back() - deadline));
        const auto* frame = mbx_model_tx_frame(&model, model.tx_sent - 1);
        ASSERT_NE(frame, nullptr);
        EXPECT_EQ(frame->bytes[15], k < 2 ? 1u : 3u);
        EXPECT_EQ(frame->bytes[17], 16u);
        if (k < 3) { EXPECT_GT(wait, 500u); EXPECT_LT(wait, 600u); }
        else { EXPECT_GT(wait, 30000u); EXPECT_LT(wait, 32000u); }
    }
}

// The datapath's talker DA gate (lane F-INT; #665 comment 6088423771): DA_GATE
// opens every source of the claimed range before the allocation is reported,
// which a PROBE_TX_RESPONSE then promises, and closes before a loss is.
TEST_F(MaapHost, DaGateIsPublishedBeforeEachAllocationIsReported) {
    for (unsigned k = 0; k < MBX_N_IF; ++k) {
        EXPECT_TRUE(gate(k) == 0u && gate_at_report[k] == 0u && !valid[k])
            << "DA gate closed while the range is only probed, interface " << k;
    }
    acquire();
    EXPECT_EQ(gate_at_report[0], expected_gate(0)) << "DA gate opens the eight sources before the allocation is reported";
    EXPECT_EQ(gate(0), expected_gate(0)) << "DA gate stays open while the range is held";
    ASSERT_TRUE(inject(incoming(2, macs[0])));
    ctrl_loop_service(&loop);
    ASSERT_FALSE(valid[0]) << "a DEFEND to the own MAC takes the range";
    EXPECT_EQ(gate_at_report[0], 0u) << "DA gate closes before the loss is reported";
    EXPECT_EQ(gate(0), 0u) << "DA gate stays closed while the range is probed again";
    for (unsigned k = 1; k < MBX_N_IF; ++k) {
        EXPECT_EQ(gate(k), 0u) << "DA gate of another interface is its own";
    }
    maap_mbx adapter2{};
    EXPECT_FALSE(maap_mbx_init(&adapter2, macs.data(), MBX_N_PUB_SOURCES + 1u, 2, allocation, this))
        << "DA gate: more sources than the publication block has are refused";
    EXPECT_TRUE(maap_mbx_init(&adapter2, macs.data(), MBX_N_PUB_SOURCES, 2, allocation, this))
        << "DA gate: as many as it has are taken";
}

// R583-1-F2 (#665 comment 6092086337): the gate is published on the interface
// that allocated. Interface 1 (the last) acquires alone: its gate opens
// before its own report and no other interface's moves. maap_if2 runs this at
// two interfaces, where a gate written to interface 0 fails it.
TEST_F(MaapHost, DaGateOpensOnTheAcquiringInterfaceAloneBeforeItsReport) {
    const unsigned last = MBX_N_IF - 1u;
    for (unsigned k = 0; k < MBX_N_IF; ++k) {
        if (k != last) maap_release(&adapter.ifs[k].core);
    }
    for (unsigned n = 0; n < 3; ++n) expiry(last);
    ASSERT_TRUE(valid[last]) << "interface " << last << " acquires alone";
    EXPECT_EQ(gate_at_report[last], expected_gate(last)) << "DA gate of the acquiring interface opens before its own report";
    EXPECT_EQ(gate(last), expected_gate(last)) << "DA gate of the acquiring interface stays open while it holds the range";
    for (unsigned k = 0; k + 1u < MBX_N_IF; ++k) {
        EXPECT_TRUE(gate(k) == 0u && !valid[k]) << "DA gate of interface " << k << ", which holds no range, stays closed";
    }
}

// Every interface acquires: each interface's gate was open before its own
// report, whichever interface allocated first.
TEST_F(MaapHost, DaGateOfEveryInterfaceOpensBeforeItsOwnReport) {
    for (unsigned n = 0; n < 4u * MBX_N_IF; ++n) {
        for (unsigned k = 0; k < MBX_N_IF; ++k) {
            if (!valid[k] && model.timers[adapter.ifs[k].slot].armed) expiry(k);
        }
    }
    for (unsigned k = 0; k < MBX_N_IF; ++k) {
        ASSERT_TRUE(valid[k]) << "interface " << k << " acquires";
        EXPECT_EQ(gate_at_report[k], expected_gate(k)) << "DA gate of interface " << k << " opens before its own report";
        EXPECT_EQ(gate(k), expected_gate(k)) << "DA gate of interface " << k << " stays open while it holds the range";
    }
}

TEST_F(MaapHost, HMaapConflictLossAndRetry) {
    acquire();
    auto start = now_ns; auto before = accesses(); auto n = model.tx_sent;
    ASSERT_TRUE(inject(incoming(1)));
    ctrl_loop_service(&loop);
    EXPECT_TRUE(service_bound(start)) << "H-MAAP RX_HEAD to DEFEND TX_HEAD within 10 ms";
    EXPECT_LE(accesses() - before, MAAP_MBX_PASS_MAX);
    std::printf("  H-MAAP DEFEND: %llu accesses, %llu ns from RX_HEAD (model)\n",
                static_cast<unsigned long long>(accesses() - before),
                static_cast<unsigned long long>(commits.back() - start));
    auto frame = mbx_model_tx_frame(&model, n); ASSERT_NE(frame, nullptr);
    EXPECT_EQ(frame->bytes[15], 2u);
    EXPECT_EQ(frame->bytes[0], 6u); EXPECT_EQ(frame->bytes[5], 0x40u) << "unicast DEFEND destination";
    start = now_ns;
    ASSERT_TRUE(inject(incoming(2, macs[0])));
    ctrl_loop_service(&loop);
    EXPECT_FALSE(valid[0]); EXPECT_EQ(adapter.ifs[0].core.state, MAAP_PROBE);
    EXPECT_TRUE(service_bound(start)) << "H-MAAP own unicast DEFEND triggers retry";
    auto current = adapter.ifs[0].core.base;
    start = now_ns; ASSERT_TRUE(inject(incoming(3, MAAP_MULTICAST, current)));
    ctrl_loop_service(&loop);
    EXPECT_TRUE(service_bound(start)); EXPECT_EQ(adapter.ifs[0].core.conflicts, 2u);
    maap_mbx_stop(&adapter);
    EXPECT_EQ(model.maap_count, 0u) << "release closes range filter";
}

// IEEE 1722-2016 Table B.7 and B.3.3: after a link loss the station probes for the range it held, so its streams keep
// their destination addresses. The range here is one the core drew after a conflict, not the start's supplied one.
TEST_F(MaapHost, HMaapALinkLossKeepsTheRange) {
    maap& core = adapter.ifs[0].core;
    ASSERT_TRUE(inject(incoming(2, macs[0])));
    ctrl_loop_service(&loop);
    acquire();
    const auto held = core.base;
    ASSERT_NE(held, kBase) << "the held range is a drawn one";
    mbx_model_set_link(&model, 0, false);
    ctrl_loop_service(&loop);
    ASSERT_FALSE(valid[0]) << "the loss withdraws the allocation";
    const auto sent = model.tx_sent;
    mbx_model_set_link(&model, 0, true);
    ctrl_loop_service(&loop);
    for (unsigned k = 0; k < 10u && !valid[0]; ++k) expiry();
    ASSERT_TRUE(valid[0]) << "the range is acquired again";
    EXPECT_EQ(core.base, held) << "a link loss keeps the held range";
    const auto* first = mbx_model_tx_frame(&model, sent);
    ASSERT_NE(first, nullptr);
    EXPECT_EQ(first->bytes[15], 1u) << "the first frame after the link returns is a PROBE";
    EXPECT_EQ(wire_be64(first->bytes + 24) & 0xffffffffffffULL, held) << "the PROBE asks for the held range";
}

// IEEE 1722-2016 B.3.6.4 and Table B.7: a peer may send from the all-zero source address. Its PROBE for the held range
// is answered with a DEFEND, and its ANNOUNCE of that range takes it.
TEST_F(MaapHost, HMaapAPeerWithAnAllZeroSourceIsAPeer) {
    acquire();
    const auto from_zero = [](unsigned type) {
        Frame f = incoming(type);
        std::fill_n(f.begin() + 6, 6, std::uint8_t{0});
        return f;
    };
    const auto sent = model.tx_sent;
    ASSERT_TRUE(inject(from_zero(1)));
    ctrl_loop_service(&loop);
    ASSERT_GT(model.tx_sent, sent) << "a PROBE from the zero address is answered";
    const auto* answer = mbx_model_tx_frame(&model, sent);
    ASSERT_NE(answer, nullptr);
    EXPECT_EQ(answer->bytes[15], 2u) << "the answer is a DEFEND";
    EXPECT_EQ(wire_be64(answer->bytes) >> 16, 0u) << "the DEFEND goes to the zero address";
    EXPECT_TRUE(valid[0]) << "the range is kept against a PROBE";
    ASSERT_TRUE(inject(from_zero(3)));
    ctrl_loop_service(&loop);
    EXPECT_FALSE(valid[0]) << "an ANNOUNCE from the zero address takes the range";
    EXPECT_NE(adapter.ifs[0].core.base, kBase) << "a new range is probed";
}

TEST_F(MaapHost, DaGateFreshProbeDeclaresOnlyItsSource) {
    listeners(false);
    acquire();
    probe();
    ctrl_loop_service(&loop);
    EXPECT_EQ(gate(0), 1u) << "fresh probe opens only its configured source";
}

TEST_F(MaapHost, DaGateListenerDeclaresWithoutProbe) {
    acquire();
    EXPECT_EQ(gate(0), expected_gate(0)) << "registered Listener opens the gate without a probe";
    listeners(false);
    ctrl_loop_service(&loop);
    EXPECT_EQ(gate(0), 0u) << "last Listener withdrawal closes a gate without probe demand";
}

TEST_F(MaapHost, DaGateWithoutDemandStaysClosed) {
    listeners(false);
    acquire();
    EXPECT_EQ(gate_at_report[0], 0u) << "address acquisition alone creates no declaration demand";
    EXPECT_EQ(gate(0), 0u) << "neither probe nor Listener keeps the gate closed";
}

TEST_F(MaapHost, DaGateProbeExpiresAtFifteenSeconds) {
    listeners(false);
    acquire();
    probe();
    ctrl_loop_service(&loop);
    advance(14999u);
    ctrl_loop_service(&loop);
    EXPECT_EQ(gate(0), 1u) << "probe remains fresh before 15000 milliseconds";
    advance(1u);
    ctrl_loop_service(&loop);
    EXPECT_EQ(gate(0), 0u) << "probe expires at 15000 milliseconds without a Listener";
    advance(1u);
    ctrl_loop_service(&loop);
    EXPECT_EQ(gate(0), 0u) << "aged probe cannot keep declaring";
}

TEST_F(MaapHost, DaGateInvalidDestinationRefusesBothDemandArms) {
    probe();
    ctrl_loop_service(&loop);
    EXPECT_EQ(gate(0), 0u) << "invalid destination keeps fresh probe and Listener demand closed";
    acquire();
    maap_mbx_stop(&adapter);
    EXPECT_EQ(gate_at_report[0], 0u) << "address loss closes demand before the allocation report";
}

TEST_F(MaapHost, DaGateWaitsForSourceOwnerAfterAllocation) {
    source_valid.fill(false);
    acquire();
    EXPECT_EQ(gate_at_report[0], 0u) << "allocation report cannot replace source destination validity";
    EXPECT_EQ(gate(0), 0u);
    source_valid[0] = true;
    ctrl_loop_service(&loop);
    EXPECT_EQ(gate(0), 1u) << "next poll publishes the newly valid source only";
}

TEST_F(MaapHost, DaGateLeavesASourcePastTheRangeClosed) {
    maap_mbx_stop(&adapter); mbx_model_reset(&model); ctrl_loop_init(&loop);
    for (unsigned k = 0; k < MBX_N_IF; ++k) mbx_model_set_link(&model, k, true);
    ASSERT_TRUE(maap_mbx_init(&adapter, macs.data(), 3, 2, allocation, this));
    maap_mbx_bind_acmp(&adapter, &declaration_owner);
    ASSERT_TRUE(maap_mbx_attach(&adapter, &loop));
    ASSERT_TRUE(ctrl_loop_open(&loop, 1, macs.data()));
    ASSERT_TRUE(maap_mbx_start(&adapter, kBase));
    for (unsigned n = 0; n < 4u * MBX_N_IF; ++n) {
        for (unsigned k = 0; k < MBX_N_IF; ++k) {
            if (!valid[k] && model.timers[adapter.ifs[k].slot].armed) expiry(k);
        }
    }
    for (unsigned k = 0; k < MBX_N_IF; ++k) {
        ASSERT_TRUE(valid[k]) << "interface " << k << " acquires";
        EXPECT_EQ(gate_at_report[k], expected_gate(k) & 7u) << "a source past the range is closed at report " << k;
        EXPECT_EQ(gate(k), expected_gate(k) & 7u) << "a source past the range has no address on interface " << k;
    }
}

TEST_F(MaapHost, HMaapFilterTupleAndRate) {
    auto mismatch = mbx_filter_mismatch();
    for (unsigned type : {1u, 3u}) EXPECT_FALSE(inject(incoming(type, macs[0])));
    EXPECT_FALSE(inject(incoming(2, 0x020000000001ULL)));
    auto bad = incoming(1); bad[14] = 0xff; EXPECT_FALSE(inject(bad));
    EXPECT_EQ(mbx_filter_mismatch(), mismatch + 4) << "tuple refusals counted once";
    bad = incoming(1); bad[12] = 0x81; bad[13] = 0;
    EXPECT_FALSE(inject(bad)); EXPECT_EQ(mbx_filter_mismatch(), mismatch + 4) << "tagged frame uncounted";
    bad = incoming(1, MAAP_MULTICAST, kBase + 100);
    EXPECT_FALSE(inject(bad)); EXPECT_EQ(mbx_filter_mismatch(), mismatch + 4) << "identity refusal uncounted";
    EXPECT_EQ(model.ch[MBX_CH_MAAP].rx_head, model.ch[MBX_CH_MAAP].rx_tail) << "no core delivery for refused frames";
    auto defend = incoming(2, macs[0]); ASSERT_TRUE(inject(defend));
    ctrl_loop_service(&loop); EXPECT_EQ(adapter.ifs[0].core.conflicts, 1u) << "own unicast reaches core";
    auto current = adapter.ifs[0].core.base;
    auto f = incoming(1, MAAP_MULTICAST, current);
    for (unsigned k = 0; k < 12; ++k) {
        (void)inject(f);
        mbx_frame drained{};
        (void)mbx_rx_take(MBX_CH_MAAP, &drained); // keep ring capacity independent of bucket capacity
    }
    EXPECT_GT(model.ch[MBX_CH_MAAP].rate_drop, 0u) << "token bucket enforced separately";
}

TEST_F(MaapHost, HMaapBacklogAndStallNeverRestartClock) {
    acquire();
    auto f = incoming(1);
    // Fill the event ring; the last expiry cannot bypass existing events.
    for (unsigned k = 0; k < 16; ++k) mbx_model_set_gm(&model, 0, k + 2, 0);
    for (unsigned k = 0; k < 7; ++k) ASSERT_TRUE(inject(f));
    auto start = now_ns, before = accesses();
    for (unsigned k = 0; k < 12; ++k) {
        auto pass = accesses(); ctrl_loop_service(&loop);
        EXPECT_LE(accesses() - pass, MAAP_MBX_PASS_MAX) << "H-MAAP full backlog pass bound";
    }
    EXPECT_EQ(model.ch[MBX_CH_MAAP].rx_head, model.ch[MBX_CH_MAAP].rx_tail);
    EXPECT_LE(accesses() - before, 12u * MAAP_MBX_PASS_MAX);
    EXPECT_TRUE(service_bound(start)) << "H-MAAP backlog included";
    mbx_model_tx_pause(&model, true);
    for (unsigned k = 0; k < 7; ++k) ASSERT_EQ(mbx_tx_send(MBX_CH_MAAP, 0, f.data(), 60), MBX_STATUS_OK);
    advance(20); ASSERT_TRUE(inject(f)); start = now_ns;
    auto previous = commits.size(); ctrl_loop_service(&loop);
    EXPECT_EQ(commits.size(), previous); EXPECT_GT(adapter.ifs[0].core.queued, 0u);
    advance(5); mbx_model_tx_pause(&model, false); ctrl_loop_service(&loop);
    EXPECT_TRUE(service_bound(start)) << "H-MAAP short TX stall charged to original RX";
    mbx_model_tx_pause(&model, true);
    for (unsigned k = 0; k < 7; ++k) ASSERT_EQ(mbx_tx_send(MBX_CH_MAAP, 0, f.data(), 60), MBX_STATUS_OK);
    advance(20); ASSERT_TRUE(inject(f)); start = now_ns; ctrl_loop_service(&loop);
    advance(11); mbx_model_tx_pause(&model, false); ctrl_loop_service(&loop);
    EXPECT_FALSE(service_bound(start)) << "late recovery is a failed bound, not a fresh 10 ms";
}

TEST_F(MaapHost, StaleTagsForeignInputsAndLinkEdges) {
    auto& i = adapter.ifs[0];
    mbx_event ev{}; ev.type = MBX_EV_TYPE_TIMER; ev.timer_slot = i.slot;
    ev.timer_tag = static_cast<std::uint16_t>(i.tag - 1);
    loop.sinks[0].fn(loop.sinks[0].ctx, &ev);
    EXPECT_EQ(i.stale_expiries, 1u) << "old timer tag ignored";
    maap_release(&i.core); ev.timer_tag = i.tag;
    loop.sinks[0].fn(loop.sinks[0].ctx, &ev); EXPECT_EQ(i.stale_expiries, 2u);
    ev.timer_slot = MBX_N_TIMERS - 1; loop.sinks[0].fn(loop.sinks[0].ctx, &ev);
    ev.type = MBX_EV_TYPE_GM; loop.sinks[0].fn(loop.sinks[0].ctx, &ev);
    ev.type = MBX_EV_TYPE_LINK; ev.interface = MBX_N_IF;
    loop.sinks[0].fn(loop.sinks[0].ctx, &ev);
    mbx_frame frame{}; frame.interface = MBX_N_IF;
    loop.rx[MBX_CH_MAAP].fn(loop.rx[MBX_CH_MAAP].ctx, &frame);
    EXPECT_EQ(adapter.foreign_if, 2u);
    ASSERT_TRUE(maap_mbx_start(&adapter, kBase));
    mbx_model_set_link(&model, 0, false); ctrl_loop_service(&loop);
    EXPECT_EQ(i.core.state, MAAP_INITIAL); EXPECT_FALSE(valid[0]);
    mbx_model_set_link(&model, 0, true); ctrl_loop_service(&loop);
    EXPECT_EQ(i.core.state, MAAP_PROBE);
    ev.interface = 0; ev.link_up = true; auto n = model.tx_sent;
    loop.sinks[0].fn(loop.sinks[0].ctx, &ev); EXPECT_EQ(model.tx_sent, n) << "duplicate link level ignored";
}

TEST_F(MaapHost, AttachRefusalsAndTimerWrap) {
    maap_mbx other{};
    EXPECT_FALSE(maap_mbx_init(&other, macs.data(), 8, UINT32_MAX, allocation, this));
    EXPECT_FALSE(maap_mbx_init(&other, macs.data(), 8, 0, nullptr, this));
    EXPECT_FALSE(maap_mbx_init(&other, macs.data(), 0, 0, allocation, this));
    EXPECT_FALSE(maap_mbx_attach(&adapter, &loop));
    ctrl_loop full{}; full.n_sinks = CTRL_LOOP_MAX_SINKS;
    EXPECT_FALSE(maap_mbx_attach(&adapter, &full));
    full.n_sinks = 0; full.n_polls = CTRL_LOOP_MAX_POLLS;
    EXPECT_FALSE(maap_mbx_attach(&adapter, &full));
    EXPECT_EQ(full.rx[MBX_CH_MAAP].fn, nullptr) << "no partial attachment";
    maap_mbx_stop(&adapter); model.now_ms = UINT32_MAX - 200u;
    adapter.ifs[0].tag = UINT16_MAX;
    ASSERT_TRUE(maap_mbx_start(&adapter, kBase));
    EXPECT_EQ(adapter.ifs[0].tag, 0u);
    auto n = model.tx_sent; expiry(); EXPECT_GT(model.tx_sent, n) << "deadline wraps with fabric clock";
    EXPECT_FALSE(maap_mbx_start(&adapter, MAAP_POOL_BASE - 1));
}

TEST_F(MaapHost, InterfaceIsolationAndRangeEnvelope) {
    for (unsigned k = 0; k < MBX_N_IF; ++k) {
        ASSERT_TRUE(inject(incoming(2, macs[k]), k));
        ctrl_loop_service(&loop);
        EXPECT_EQ(adapter.ifs[k].core.conflicts, 1u) << "record index selects state";
        for (unsigned j = k + 1; j < MBX_N_IF; ++j) EXPECT_EQ(adapter.ifs[j].core.conflicts, 0u);
    }
    for (unsigned k = 0; k < MBX_N_IF; ++k) {
        const auto& c = adapter.ifs[k].core;
        EXPECT_LE(model.maap_base, c.base);
        EXPECT_GE(model.maap_base + model.maap_count, c.base + c.count) << "filter covers every tentative range";
    }
    for (unsigned k = 0; k < MBX_N_IF; ++k) maap_release(&adapter.ifs[k].core);
    EXPECT_EQ(model.maap_count, 0u);
}

TEST_F(MaapHost, ExplicitAppComposition) {
    maap_mbx_stop(&adapter); mbx_model_reset(&model);
    static std::array<std::uint8_t, 1024> arena;
    const ctrl_pool_class classes[] = {{64, 4}};
    adp_entity entity{}; entity.mac = kMac; entity.entity_id = 1; entity.talker_stream_sources = 8;
    ctrl_app_config config{&entity, 0, arena.data(), arena.size(), classes, 1, nullptr, nullptr, nullptr, nullptr,
                           nullptr, nullptr, 0};
    ctrl_app app{};
    for (unsigned k = 0; k < MBX_N_IF; ++k) mbx_model_set_link(&model, k, true);
    EXPECT_FALSE(ctrl_app_start_maap(&app, &config, allocation, this, MAAP_POOL_BASE - 1));
    EXPECT_FALSE(ctrl_app_start_maap(&app, &config, allocation, this, MAAP_POOL_BASE + MAAP_POOL_SIZE));
    EXPECT_FALSE(ctrl_app_start_maap(&app, &config, allocation, this, UINT64_MAX));
    EXPECT_FALSE(ctrl_app_start_maap(&app, &config, nullptr, this, kBase));
    auto saved = config.arena_bytes; config.arena_bytes = 0;
    EXPECT_FALSE(ctrl_app_start_maap(&app, &config, allocation, this, kBase));
    config.arena_bytes = saved;
    ASSERT_TRUE(ctrl_app_start_maap(&app, &config, allocation, this, kBase));
    EXPECT_EQ(model.filter_en, (1u << MBX_CH_ADP) | (1u << MBX_CH_MAAP));
    EXPECT_EQ(app.maap.ifs[0].core.state, MAAP_PROBE);
    EXPECT_NE(app.maap.ifs[0].slot, app.adp.ifs[0].slot) << "protocol timer slots disjoint";
    mbx_model_reset(&model);
    ASSERT_TRUE(ctrl_app_start_maap(&app, &config, allocation, this, 0));
}

// R529-1-F1 probe extended through the actual loop wait/wake boundary.
TEST_F(MaapHost, AppWaitWakesForMaapWithinBudget) {
    maap_mbx_stop(&adapter); mbx_model_reset(&model);
    std::array<std::uint8_t, 1024> arena{};
    const ctrl_pool_class classes[] = {{64, 4}};
    adp_entity entity{}; entity.mac = kMac; entity.entity_id = 1; entity.talker_stream_sources = 8;
    ctrl_app_config config{&entity, 0, arena.data(), arena.size(), classes, 1, nullptr, nullptr, nullptr, nullptr,
                           nullptr, nullptr, 0};
    ctrl_app app{};
    for (unsigned k = 0; k < MBX_N_IF; ++k) mbx_model_set_link(&model, k, true);
    ASSERT_TRUE(ctrl_app_start_maap(&app, &config, allocation, this, kBase));
    EXPECT_EQ(model.irq_enable, (1u << (MBX_IRQ_ENABLE_RX_LSB + MBX_CH_ADP)) |
              (1u << (MBX_IRQ_ENABLE_RX_LSB + MBX_CH_MAAP)) | (1u << MBX_IRQ_ENABLE_EVT_LSB))
        << "MAAP wake preserves ADP and event interrupts";
    for (unsigned k = 0; k < MBX_N_IF; ++k) {
        for (unsigned n = 0; n < 8 && ctrl_loop_service(&app.loop); ++n) {}
        ASSERT_FALSE(mbx_model_irq(&model));
        struct WaitInput {
            mbx_model* model;
            const std::uint64_t* now_ns;
            unsigned interface;
            unsigned waits = 0;
            bool woke = false;
            std::uint64_t published_ns = 0;
        } input{&model, &now_ns, k};
        mbx_model_bind(&model, [](void* ctx) {
            auto& w = *static_cast<WaitInput*>(ctx);
            ++w.waits;
            EXPECT_FALSE(mbx_model_irq(w.model)) << "loop entered idle wait";
            w.published_ns = *w.now_ns;
            const auto frame = incoming(1);
            EXPECT_TRUE(mbx_model_rx(w.model, frame.data(), frame.size(), w.interface));
            w.woke = mbx_model_irq(w.model);
        }, &input);
        const auto previous = commits.size();
        ctrl_loop_step(&app.loop);
        EXPECT_EQ(input.waits, 1u);
        EXPECT_TRUE(input.woke) << "accepted MAAP wakes idle loop";
        // A waiting platform cannot service until an enabled cause wakes it.
        if (input.woke) ctrl_loop_step(&app.loop);
        EXPECT_EQ(app.maap.ifs[k].core.conflicts, 1u) << "woken input reaches indexed core";
        ASSERT_EQ(commits.size(), previous + 1u) << "wake commits the conflict retry";
        EXPECT_TRUE(service_bound(input.published_ns)) << "H-MAAP wake from original RX within 10 ms";
        EXPECT_EQ(model.ch[MBX_CH_MAAP].rx_head, model.ch[MBX_CH_MAAP].rx_tail);
        EXPECT_FALSE(mbx_model_irq(&model));
        std::printf("  H-MAAP wake interface %u: %llu ns from RX_HEAD (model)\n", k,
                    static_cast<unsigned long long>(commits.back() - input.published_ns));
        mbx_model_bind(&model, nullptr, nullptr);
    }
    maap_mbx_stop(&app.maap);
}

#if MBX_N_IF > 1
TEST_F(MaapHost, InterfaceOneStallDrainsWithinBudget) {
    maap_release(&adapter.ifs[0].core);
    for (unsigned k = 0; k < 3; ++k) expiry(1);
    ASSERT_TRUE(valid[1]);
    auto f = incoming(1);
    mbx_model_tx_pause(&model, true);
    for (unsigned k = 0; k < 7; ++k) ASSERT_EQ(mbx_tx_send(MBX_CH_MAAP, 0, f.data(), 60), MBX_STATUS_OK);
    ASSERT_TRUE(inject(f, 1));
    auto start = now_ns; auto previous = commits.size();
    ctrl_loop_step(&loop);
    EXPECT_EQ(commits.size(), previous); EXPECT_EQ(adapter.ifs[1].core.queued, 1u);
    advance(5); mbx_model_tx_pause(&model, false);
    const auto before = accesses();
    ctrl_loop_step(&loop);
    EXPECT_LE(accesses() - before, MAAP_MBX_PASS_MAX);
    EXPECT_EQ(adapter.ifs[1].core.queued, 0u) << "interface 1 poll drains deferred output";
    ASSERT_EQ(commits.size(), previous + 1u) << "interface 1 response committed";
    EXPECT_TRUE(service_bound(start)) << "H-MAAP interface 1 stall charged to original RX";
    auto frame = mbx_model_tx_frame(&model, model.tx_sent - 1);
    ASSERT_NE(frame, nullptr);
    EXPECT_EQ(frame->interface, 1u); EXPECT_EQ(frame->bytes[15], 2u);
    std::printf("  H-MAAP interface 1 stall: %llu ns from RX_HEAD (model)\n",
                static_cast<unsigned long long>(commits.back() - start));
}
#endif

TEST_F(MaapHost, CallbackWorkAndEveryOutputCount) {
    // Counts 1..9 cover every shipped AAF+CRF shape, 16 is the publication block's; audio rate is not a MAAP input.
    for (unsigned count = 1; count <= MBX_N_PUB_SOURCES; ++count) {
        maap_mbx_stop(&adapter); mbx_model_reset(&model); ctrl_loop_init(&loop);
        for (unsigned k = 0; k < MBX_N_IF; ++k) mbx_model_set_link(&model, k, true);
        ASSERT_TRUE(maap_mbx_init(&adapter, macs.data(), count, 2, allocation, this));
        acmp_config config = declaration_owner.cfg;
        config.n_sources = count;
        for (unsigned source = 0; source < count; ++source) config.source_interface[source] = 0;
        ASSERT_TRUE(acmp_init(&declaration_owner, &config, &declaration_ports, &declaration_env));
        for (unsigned source = 0; source < count; ++source)
            ASSERT_TRUE(acmp_listener_registered(&declaration_owner, 0, source, true));
        maap_mbx_bind_acmp(&adapter, &declaration_owner);
        ASSERT_TRUE(maap_mbx_attach(&adapter, &loop));
        ASSERT_TRUE(ctrl_loop_open(&loop, 1, macs.data()));
        ASSERT_TRUE(maap_mbx_start(&adapter, kBase));
        for (unsigned k = 1; k < MBX_N_IF; ++k) maap_release(&adapter.ifs[k].core);
        for (unsigned retry = 0; retry < 3; ++retry) {
            auto& i = adapter.ifs[0];
            mbx_event ev{}; ev.type = MBX_EV_TYPE_TIMER; ev.timer_slot = i.slot; ev.timer_tag = i.tag;
            auto before = accesses();
            loop.sinks[0].fn(loop.sinks[0].ctx, &ev);
            EXPECT_LE(accesses() - before, MAAP_MBX_EVENT_MAX) << "callback work bound";
            if (retry == 2) {
                EXPECT_EQ(accesses() - before, 47u) << "final probe and ANNOUNCE cost, DA_GATE included";
            }
        }
        EXPECT_TRUE(valid[0]) << "every output count acquired";
        EXPECT_EQ(adapter.ifs[0].core.count, count);
        EXPECT_EQ(gate(0), (1u << count) - 1u) << "DA gate opens each of the count sources";
    }
}

TEST_F(MaapHost, IgnoredInputCommitsStateWithinOriginalBudget) {
    for (unsigned k = 1; k < MBX_N_IF; ++k) maap_release(&adapter.ifs[k].core);
    auto probe = incoming(1); probe[11] = 0xc0; // local reversed-octet priority wins
    auto start = now_ns; auto n = commits.size();
    ASSERT_TRUE(inject(probe));
    ctrl_loop_service(&loop);
    EXPECT_EQ(commits.size(), n) << "ignored input does not transmit";
    EXPECT_EQ(adapter.ifs[0].core.state, MAAP_PROBE);
    EXPECT_LE(now_ns - start, 10000000u) << "state completion uses original RX budget";
}

TEST_F(MaapHost, AcquiredRangeFeedsExistingCsrPath) {
    struct Destination {
        std::array<std::array<std::uint32_t, 1024>, MBX_N_IF> words{};
        maap_csr output{};
    } destination;
    const maap_csr_port csr_port{&destination,
        [](void* ctx, unsigned interface, std::uint32_t offset) {
            return static_cast<Destination*>(ctx)->words.at(interface).at(offset / 4);
        },
        [](void* ctx, unsigned interface, std::uint32_t offset, std::uint32_t value) {
            static_cast<Destination*>(ctx)->words.at(interface).at(offset / 4) = value;
        }};
    ASSERT_TRUE(maap_csr_init(&destination.output, csr_port, 8, true, 1, 1));
    maap_mbx_stop(&adapter); mbx_model_reset(&model); ctrl_loop_init(&loop);
    mbx_model_set_link(&model, 0, true);
    ASSERT_TRUE(maap_mbx_init(&adapter, macs.data(), 9, 2, maap_csr_allocation, &destination.output));
    ASSERT_TRUE(maap_mbx_attach(&adapter, &loop));
    ASSERT_TRUE(ctrl_loop_open(&loop, 1, macs.data()));
    ASSERT_TRUE(maap_mbx_start(&adapter, kBase));
    for (unsigned k = 0; k < 3; ++k) expiry();
    const auto& words = destination.words[0];
    EXPECT_EQ(words[0x658 / 4], static_cast<std::uint32_t>(kBase)) << "allocation reaches AAF CSR";
    EXPECT_EQ(words[0x65c / 4], kBase >> 32);
    EXPECT_EQ(words[0x75c / 4], static_cast<std::uint32_t>(kBase + 8)) << "allocation reaches CRF CSR";
    EXPECT_EQ(words[0x654 / 4], 1u);
    ASSERT_TRUE(inject(incoming(2, macs[0]))); ctrl_loop_service(&loop);
    EXPECT_EQ(words[0x654 / 4], 0u) << "conflict withdraws media admission";
    EXPECT_EQ(words[0x750 / 4], 0u);
    // Stop protocol activity before the callback's context goes away.
    maap_mbx_stop(&adapter);
}

TEST_F(MaapHost, ModelHostRateRaisesTheBucketAndSurvivesReset) {
    const std::uint32_t kBurst[MBX_N_CH] = MBX_CH_RATE_BURST_TBL;
    const std::uint32_t kRefill[MBX_N_CH] = MBX_CH_RATE_REFILL_MS_TBL;

    mbx_model_set_rate(&model, MBX_CH_MAAP, 255, 1);
    EXPECT_EQ(model.rate_set, MBX_MODEL_RATE_SET) << "the host set is recorded";
    EXPECT_EQ(model.rate_burst[MBX_CH_MAAP], 255) << "the host bucket is taken";
    EXPECT_EQ(model.rate_refill_ms[MBX_CH_MAAP], 1) << "the host refill is taken";
    EXPECT_EQ(model.ch[MBX_CH_MAAP].tokens, 255) << "setting the rate refills the bucket";
    for (unsigned c = 0; c < MBX_N_CH; ++c) {
        if (c == MBX_CH_MAAP) {
            continue;
        }
        EXPECT_EQ(model.rate_burst[c], kBurst[c]) << "other channels keep the RTL's";
        EXPECT_EQ(model.rate_refill_ms[c], kRefill[c]) << "other channels keep the RTL's";
    }

    auto current = adapter.ifs[0].core.base;
    auto f = incoming(1, MAAP_MULTICAST, current);
    for (unsigned k = 0; k < 12; ++k) {
        (void)inject(f);
        mbx_frame drained{};
        (void)mbx_rx_take(MBX_CH_MAAP, &drained); // keep ring capacity independent of bucket capacity
    }
    EXPECT_EQ(model.ch[MBX_CH_MAAP].rate_drop, 0u) << "the host's bucket admits what the RTL's would drop";

    auto m = std::make_unique<mbx_model>();
    mbx_model_reset(m.get());
    EXPECT_NE(m->rate_set, MBX_MODEL_RATE_SET) << "a fresh model has no host rate";
    EXPECT_EQ(m->ch[MBX_CH_AECP].tokens, kBurst[MBX_CH_AECP]) << "a fresh bucket holds the contract tokens";
    mbx_model_set_rate(m.get(), MBX_CH_AECP, 32, 2);
    mbx_model_reset(m.get());
    EXPECT_EQ(m->rate_set, MBX_MODEL_RATE_SET) << "a reset keeps a host's rates";
    EXPECT_EQ(m->rate_burst[MBX_CH_AECP], 32) << "a reset keeps a host's rates";
    EXPECT_EQ(m->rate_refill_ms[MBX_CH_AECP], 2) << "a reset keeps a host's rates";
    EXPECT_EQ(m->ch[MBX_CH_AECP].tokens, 32) << "a reset keeps a host's rates";

    std::array<std::uint16_t, MBX_N_CH> burst_before{}, refill_before{};
    std::copy(std::begin(m->rate_burst), std::end(m->rate_burst), burst_before.begin());
    std::copy(std::begin(m->rate_refill_ms), std::end(m->rate_refill_ms), refill_before.begin());
    mbx_model_set_rate(m.get(), MBX_N_CH, 9, 9);
    for (unsigned c = 0; c < MBX_N_CH; ++c) {
        EXPECT_EQ(m->rate_burst[c], burst_before[c]) << "a channel past the last is ignored";
        EXPECT_EQ(m->rate_refill_ms[c], refill_before[c]) << "a channel past the last is ignored";
    }
}

TEST_F(MaapHost, ModelHostRateClampsItsFigures) {
    auto m = std::make_unique<mbx_model>();
    mbx_model_reset(m.get());
    mbx_model_set_rate(m.get(), MBX_CH_ADP, 0, 0);
    EXPECT_EQ(m->rate_burst[MBX_CH_ADP], 1) << "zero tokens clamp to one";
    EXPECT_EQ(m->rate_refill_ms[MBX_CH_ADP], 1) << "zero refill clamps to one";
    EXPECT_EQ(m->ch[MBX_CH_ADP].tokens, 1) << "the clamped bucket is refilled";
    mbx_model_set_rate(m.get(), MBX_CH_ADP, 1000, 100000);
    EXPECT_EQ(m->rate_burst[MBX_CH_ADP], 255) << "tokens clamp at 255";
    EXPECT_EQ(m->rate_refill_ms[MBX_CH_ADP], 65535) << "refill clamps at 65535";
}

TEST_F(MaapHost, ModelHostHeldRecordIsDueAtTheNextRefill) {
    EXPECT_EQ(mbx_model_held_due_ms(&model), -1) << "none held";
    auto f = incoming(1, MAAP_MULTICAST, adapter.ifs[0].core.base);
    auto& ch = model.ch[MBX_CH_MAAP];
    for (unsigned k = 0; k <= MBX_CH_MAAP_RATE_BURST; ++k) {
        (void)inject(f);
        mbx_frame drained{};
        (void)mbx_rx_take(MBX_CH_MAAP, &drained);
        if (ch.rx_held_words != 0u) {
            break;
        }
    }
    ASSERT_NE(ch.rx_held_words, 0u) << "a record is held once the bucket is empty";
    const std::int32_t due = mbx_model_held_due_ms(&model);
    EXPECT_EQ(due, static_cast<std::int32_t>(MBX_CH_MAAP_RATE_REFILL_MS) - static_cast<std::int32_t>(ch.refill))
        << "due at the next refill";
    EXPECT_GE(due, 1) << "a held record is due at least one millisecond ahead";
    mbx_model_advance_ms(&model, static_cast<std::uint32_t>(due - 1));
    EXPECT_NE(ch.rx_held_words, 0u) << "not before it is due";
    mbx_model_advance_ms(&model, 1);
    EXPECT_EQ(ch.rx_held_words, 0u) << "committed when due";
    EXPECT_EQ(mbx_model_held_due_ms(&model), -1) << "nothing held after the commit";
}

TEST_F(MaapHost, ModelHostRateChangeCommitsTheHeldRecordOnce) {
    // #917's held record across a host rate change: B is committed once, by one of the new bucket's tokens,
    // and no later frame is stored over it.
    mbx_model_set_rate(&model, MBX_CH_MAAP, 1, 1000);
    auto& ch = model.ch[MBX_CH_MAAP];
    mbx_frame taken{};
    while (mbx_rx_take(MBX_CH_MAAP, &taken) == MBX_STATUS_OK) {
    }
    auto a = incoming(1, MAAP_MULTICAST, adapter.ifs[0].core.base);
    auto b = a;
    auto c = a;
    a[59] = 0xa0; b[59] = 0xb0; c[59] = 0xc0;
    ASSERT_TRUE(inject(a)) << "A takes the bucket's one token";
    ASSERT_EQ(mbx_rx_take(MBX_CH_MAAP, &taken), MBX_STATUS_OK);
    EXPECT_EQ(taken.bytes[59], 0xa0) << "A drained";
    EXPECT_FALSE(inject(b)) << "B is held for want of a token";
    ASSERT_NE(ch.rx_held_words, 0u) << "B is held";
    const std::uint16_t head = ch.rx_head;
    const std::uint16_t b_words = ch.rx_held_words;
    const std::uint16_t pass = ch.rx_pass;

    mbx_model_set_rate(&model, MBX_CH_MAAP, 1, 1000);
    EXPECT_EQ(ch.rx_held_words, 0u) << "the rate change commits B";
    EXPECT_EQ(ch.rx_head, static_cast<std::uint16_t>(head + b_words)) << "RX_HEAD advances by B once";
    EXPECT_EQ(ch.rx_pass, static_cast<std::uint16_t>(pass + 1u)) << "one record committed";
    EXPECT_EQ(ch.tokens, 0u) << "B took the new bucket's one token";
    EXPECT_EQ(mbx_model_held_due_ms(&model), -1) << "nothing held after the commit";

    EXPECT_FALSE(inject(c)) << "C is held behind B, not stored over it";
    EXPECT_EQ(ch.rx_head, static_cast<std::uint16_t>(head + b_words)) << "C does not move RX_HEAD";
    EXPECT_EQ(ch.rx_pass, static_cast<std::uint16_t>(pass + 1u)) << "C is not committed";
    ASSERT_EQ(mbx_rx_take(MBX_CH_MAAP, &taken), MBX_STATUS_OK) << "B is in the ring";
    EXPECT_EQ(taken.len, 60u) << "B intact";
    EXPECT_EQ(taken.bytes[59], 0xb0) << "B intact, not overwritten by C";
    EXPECT_EQ(mbx_rx_take(MBX_CH_MAAP, &taken), MBX_STATUS_EMPTY) << "C waits for the refill";

    const std::int32_t due = mbx_model_held_due_ms(&model);
    ASSERT_GE(due, 1) << "C is due at the next refill";
    advance(static_cast<unsigned>(due));
    EXPECT_EQ(ch.rx_held_words, 0u) << "the refill commits C";
    ASSERT_EQ(mbx_rx_take(MBX_CH_MAAP, &taken), MBX_STATUS_OK) << "C is in the ring";
    EXPECT_EQ(taken.bytes[59], 0xc0) << "C intact";
    EXPECT_EQ(mbx_rx_take(MBX_CH_MAAP, &taken), MBX_STATUS_EMPTY) << "no record past C after the refill";
    EXPECT_EQ(ch.rx_drop, 0u) << "nothing dropped";
    EXPECT_EQ(ch.rate_drop, 0u) << "nothing dropped";
}

TEST_F(MaapHost, ModelHostRxFullOnlyForAnAdmissibleFrameWithoutRoom) {
    mbx_model_set_rate(&model, MBX_CH_MAAP, 255, 1);
    auto refused = incoming(1, MAAP_MULTICAST, adapter.ifs[0].core.base + 100);
    auto f = incoming(1, MAAP_MULTICAST, adapter.ifs[0].core.base);
    EXPECT_FALSE(mbx_model_rx_full(&model, refused.data(), refused.size(), 0))
        << "a refused frame is never full";
    EXPECT_FALSE(mbx_model_rx_full(&model, f.data(), f.size(), 0)) << "room in an empty ring";
    unsigned stored = 0;
    while (!mbx_model_rx_full(&model, f.data(), f.size(), 0) && stored < 4096u) {
        ASSERT_TRUE(inject(f)) << "the ring takes every frame rx_full admits";
        ++stored;
    }
    ASSERT_LT(stored, 4096u) << "the ring filled before the cap";
    EXPECT_GT(stored, 0u) << "the ring took frames";
    auto& ch = model.ch[MBX_CH_MAAP];
    const auto drops = ch.rx_drop;
    const auto rates = ch.rate_drop;
    const auto mism = model.filter_mismatch;
    (void)mbx_model_rx_full(&model, f.data(), f.size(), 0);
    (void)mbx_model_rx_full(&model, refused.data(), refused.size(), 0);
    EXPECT_EQ(ch.rx_drop, drops) << "the query has no side effects";
    EXPECT_EQ(ch.rate_drop, rates) << "the query has no side effects";
    EXPECT_EQ(model.filter_mismatch, mism) << "the query has no side effects";
    EXPECT_FALSE(inject(f)) << "mbx_model_rx drops what rx_full reported";
    EXPECT_EQ(ch.rx_drop, drops + 1) << "mbx_model_rx drops what rx_full reported";
    mbx_frame drained{};
    (void)mbx_rx_take(MBX_CH_MAAP, &drained);
    EXPECT_FALSE(mbx_model_rx_full(&model, f.data(), f.size(), 0)) << "room again after a take";
}
} // namespace
