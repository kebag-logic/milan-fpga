// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// test_plat_boot.cpp - the split platform's boot and composition (#665;
// plat/ctrl_plat.c) on the host: the mailbox model behind mbx_hal.h, F1's
// flash model behind the flash port, and the CSR window and UART of
// plat_bus.hpp behind ctrl_plat_io.h, at the generated shape it is built for.
// Every mailbox access records the CSR and UART accesses before it, and every
// flash access the mailbox accesses before it, so a test reads the boot's
// steps in the order the buses carry them (docs/ARCHITECTURE_HW_SW_SPLIT.md
// section 2, Milan v1.2 5.6.1):
//
//   B1  the boot reaches READY in step order: the identity read first, the
//       policy's fifteen writes, MAAP's invalid report taking the stream
//       window from the fabric allocator, the saved state read from the
//       flash, then the mailbox; the face commit before ADP's first timer;
//       the banner first and the ready line last
//   B2  a window that is not a Milan datapath stops the boot at IDENTITY,
//       before any write and any mailbox access
//   B3  a refused AEM image stops it at IMAGE, after the policy and before the
//       mailbox, and the console reports AEM=disabled
//   B4  a stream count MAAP's port refuses stops it after the policy
//   B5  a bitstream with another mailbox contract stops it at MAILBOX, ADP
//       never started
//   B6  a face the datapath never acknowledges stops it at AECP, ADP never
//       started
//   B7  a stopped boot keeps the console and never services the loop; a ready
//       one services the loop, the console among its polls
//   B8  the platform's ports: MAAP's allocation reaches the window and then
//       ACMP's source port, the other ports answer as documented
//   B9  SRP's sources carry the generated streams on every interface
//   B10 a controller's bind after READY is written back to the flash by the
//       store's service on the loop's centisecond tick (Milan v1.2 5.5.2.4,
//       acmp_nvm.h's boot order)
//
// THE REBOOT (IEEE 1722.1-2021 7.4.43; #871; ctrl_plat.h). The reset port is a
// register on the host bus; a write of 1 to it is the reset's request:
//   B11 a REBOOT of the ENTITY is answered SUCCESS and notified to the other
//       registered controller. Every interface then sends ENTITY_DEPARTING
//       (Milan v1.2 5.6.3.3), and the port is written once, after all of them
//       have left the mailbox. No command is answered after the SUCCESS
//   B12 while the mailbox holds the response, the port is not written, nor is
//       ADP shut down; once the response leaves, it is
//   B13 too short, another type, another ENTITY index and another
//       controller's lock are refused as 7.4.43 states. Each notifies no one,
//       leaves the port unwritten and the entity in service
//   B14 an image with no reset port answers REBOOT NOT_IMPLEMENTED and stays
//       in service
//   B15 across the reset (the flash kept, everything else from reset, as the
//       reload does), the saved name and binding are restored and ADP
//       advertises again within its valid time (Milan v1.2 Table 5.50)
//   B16 a REBOOT during the journal write that saves a change: the store runs
//       on while the datapath's drain waits on F_NVM, so the write completes
//       and the change is restored after the reset (docs/design/REBOOT_RESET.md
//       section 4)
//   B17 once the reset port has fired, nothing is taken and nothing is sent: a
//       bind stays in its ring, a bound listener's frames stop, and no journal
//       write starts during the PHY hold
//   B18 an ENTITY_DEPARTING that ADP's ring had no room for at ADP's poll
//       holds the reset, though the ring has drained since, until it leaves
//   NoFrameOfAnyChannelIsTakenFromTheSuccess: after the REBOOT's SUCCESS a
//       frame on each of the five channels (an ENTITY_DISCOVER, a BIND_RX, an
//       AEM command, a MAAP PROBE and an MSRP PDU) stays in its ring, and none
//       is applied or answered (REQ-FWX-001, the processor's discard;
//       protocol-processor 06_aecp_engine.md 6.11)
//   NoOtherChannelTransmitsAfterTheDeparting: once ENTITY_DEPARTING is
//       committed, no ACMP, AECP, MAAP or SRP transmission starts until the
//       reset port fires, though the mailbox holds the DEPARTING for seconds
//       while a bound listener, SRP and MAAP run. AECP's check has no defect
//       of its own, because AECP starts no frame after its SUCCESS; each of
//       its three layers carries one: the loop's stop
//       (plat-reboot-transmits-after-the-departing), the receive gate
//       (plat-reboot-takes-aecp-frames-after-the-success) and AECP's own
//       silence (reboot-serves-after-its-success,
//       reboot-probes-after-its-success and
//       reboot-retries-after-its-success in aecp_reboot_mutants.py)
//   TheDepartingWaitsForEveryOtherRing: ENTITY_DEPARTING waits while the ACMP,
//       the MAAP or the SRP ring holds a frame, so no frame committed before it
//       follows it. AECP's ring holds only the REBOOT's own frames by then,
//       whose completion aecp_reboot_due waits for
//       (TheResetWaitsForTheResponseToLeave)
//   TheGateHoldsInThePassThatTakesTheReboot: a MAAP frame, an MSRP PDU and a
//       second AEM command queued with the REBOOT are not taken in the pass
//       that takes it: the gate holds from the SUCCESS itself, before its
//       frames are handed over (the processor accepts at the SUCCESS)
//   TheGateHoldsWhileTheResponseCannotBeHandedOver: with AECP's transmit ring
//       full, so the SUCCESS is not handed over, a frame on each of the five
//       channels stays in its ring
//
// GET_AS_PATH through the face (#897), numbered after THE REBOOT's tests:
//   B24 GET_AS_PATH on every AVB_INTERFACE answers SUCCESS with the count and
//       path_sequence its datapath serves through the GSI window, kind 2
//       (IEEE 1722.1-2021 7.4.41, Milan v1.2 5.4.2.24; #897)
//
// THE SAVED STATE (#1197; docs/design/SAVED_STATE_FASTCONNECT.md 9.1 to 9.3), F_NVM as the datapath holds it:
//   B29 a blank boot reads backed; a change reads dirty until the save that
//       holds it has ended
//   B30 a failed save reads recovering while attempts are left, and not backed
//       once the store abandoned the change; a REBOOT then does not wait
//   B31 a later good save clears dirty, not the alarm's loss; the reset does
//   B32 a writer held by an unread slot is not backed, with a change or
//       without, and a REBOOT does not wait for it
//   B33 a change and a REBOOT at any distance after it, the alarm up or not:
//       the PHY hold waits while F_NVM.OWED is up, which never rises again in
//       a REBOOT, so the reload finds the flash idle, before the hold's limit;
//       a good flash holds the change by then
//   B34 the same over the gap between a failed attempt and its retry: a flash
//       that fails twice keeps the change, and one that always fails ends the
//       wait when the store gives up
//   B35 a flash still busy once the store gave up keeps the reload waiting,
//       and one that never ends its erase does so up to the limit
//   B36 a change while a save of the same record runs needs a second save: on
//       a flash as slow as its data sheet allows both end before the hold's
//       limit, wherever in the first save the change comes and whenever the
//       REBOOT does, and the reset restores the second change
//   B37 a flash whose status cannot be read counts as busy, so the reload
//       waits up to the limit
//   B38 a flash that fails and takes its data sheet's longest erase for each
//       attempt: after the alarm the limit cuts the third one, and the reset
//       restores what the other slot holds
//
// THE PHY (#919), the Phy fixture's own tests (Phy.B11, Phy.B12, Phy.L1 to L6):
//   B11 the PHY poll (#919, ctrl_plat_phy.h) is armed past the identity check:
//       a foreign window's MDIO pins are never touched, so its word keeps
//       its reset, link down, and the link is never qualified (#972); a stage
//       refused past it keeps publishing the PHY's link on its console's
//       turns (#70)
//   B12 THE STEP's client: a call whose store takes a step of its save carries
//       no PHY frame, and one whose store step is an idle one, or that has no
//       store step, carries one; a call that owes no centisecond's step takes
//       the PHY's frame and leaves the store's step count unchanged, and one
//       that owes no frame either takes the save's extra step (#920); the
//       client owes a step while the PHY owes a frame
//   L1  the ready loop publishes the PHY's link to milan_mac_link_status
//   L2  the datapath's effective link (milan_datapath.sv eff_link_w, the
//       published link_up through the SoC's synchroniser), modelled as a level
//       that stands between two turns from the word's reset, link down in the
//       split (#972): the boot moves LINK_UP once, at the first poll's
//       publication, and LINK_DOWN not at all; a 3 s loss, and a loss that
//       recovered between two polls, each move LINK_DOWN and LINK_UP by one
//   L3  each edge's counter change reaches AECP, which sends a registered
//       controller one unsolicited GET_COUNTERS for the AVB_INTERFACE, LINK_DOWN
//       then LINK_UP moved by one
//   L4  the port enable is down from reset until the poll's first
//       publication of the PHY's link, so the gPTP plane sends nothing before
//       it (#972); the link's return is published by the first
//       poll after it, so the gPTP plane's port enable rises then and its
//       Pdelay_Req cease ends (Milan v1.2 4.2.6.2.5), within
//       CTRL_PLAT_PHY_POLL_US of the return
//   L5  a save in flight across several poll periods leaves the poll its
//       period: a loss and a return during it are each published within one
//       (#665's ruling of 2026-11-17)
//   L6  a probe that always misses owes a frame in every call, and the save
//       is still durable within its stated worst case (nvm_store.h)
//   L7  THE SPEEDS (#1032): SRP's admission (IEEE 802.1Q 35.2.4) runs at the
//       rate of the link the poll published up, 100 Mb/s at 100BASE-TX and
//       the configuration's at 1000BASE-T, and back again; a link down keeps
//       the last rate
//   L8  THE PHY READOUT (#1032): milan_phy prints the poll's state, then the
//       dump's registers in their order with BMSR after BMCR, each as the
//       PHY holds it, and ---- for one the PHY did not acknowledge
//       (IEEE 802.3 22.2.4 for each register's meaning); only the bare
//       command is a readout
//   L9  THE PHY READOUT with no PHY found answers at once, FOUND=0 and
//       WHY=NOPHY with no register (there is no PHY to read), and the console
//       then serves the next line
//   B28 an image with no PHY to poll answers milan_phy with PHY=none

#ifndef PLAT_TEST_LINK_RESET
#error "PLAT_TEST_LINK_RESET: milan_mac_link_status's reset, from sw/litex/mac_link_status.py (plat_arms.py)"
#endif

#include <gtest/gtest.h>

#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <string>
#include <vector>

#include "acmp_fake.hpp"
#include "fw_gtest.hpp"
#include "plat_bus.hpp"

#include "ctrl_plat.h"
#include "ctrl_plat_policy_gen.h"
extern "C" {
#include "host/nvm_fmodel.h"
}
#include "mbx_hal.h"
#include "mbx_model.h"
// the store's headers carry no extern "C", and its shape header asserts in C11's spelling
#define _Static_assert static_assert
extern "C" {
#include "nvm_store.h"
}
#undef _Static_assert

FW_TALLY_LABEL("ctrl split platform boot (host model, " PLAT_TEST_SHAPE ")");

namespace {

using plat_bus::bus;
using plat_bus::kCsr;

// One mailbox access, with the CSR and UART accesses before it.
struct Mbx {
    std::size_t plat;   // bus().log.size() when it was made
    bool write;
    std::uint32_t offset;
    std::uint32_t value;
};

mbx_model fabric;
std::vector<Mbx> mailbox;
bool other_contract = false;

// One frame the model sent, with bus().log.size() when it left the mailbox.
struct Sent {
    std::size_t plat;
    mbx_model_tx frame;
};
std::vector<Sent> frames;

void take_frames() {
    while (frames.size() < fabric.tx_sent) {
        frames.push_back({bus().log.size(), *mbx_model_tx_frame(&fabric, static_cast<std::uint32_t>(frames.size()))});
    }
}
// mailbox.size() at each flash read, program and erase
std::vector<std::size_t> media;

// F1's flash port on the model, each media access stamped with the mailbox's
int flash_read(void* ctx, std::uint32_t addr, std::uint8_t* dst, std::uint32_t len) {
    media.push_back(mailbox.size());
    return nvm_fmodel_port.read(ctx, addr, dst, len);
}

int flash_program(void* ctx, std::uint32_t addr, const std::uint8_t* src, std::uint32_t len) {
    media.push_back(mailbox.size());
    return nvm_fmodel_port.program(ctx, addr, src, len);
}

int flash_erase(void* ctx, std::uint32_t addr) {
    media.push_back(mailbox.size());
    return nvm_fmodel_port.erase(ctx, addr);
}

// The AVB_INTERFACE's link counters as the datapath counts them (milan_datapath.sv ctr_linkup_r and ctr_linkdn_r,
// IEEE 1722.1-2021 Table 7-158: LINK_UP quadlet 0, LINK_DOWN quadlet 1; CTR_VALID_AVB_C), answered through the
// face's CTR window
struct LinkCounters {
    bool served = false;
    std::uint32_t up = 0, down = 0;
};
LinkCounters counters;

struct Far {
    bool ack = true;
    std::vector<std::size_t> commits;   // the mailbox access count at each F_COMMIT
    std::vector<std::uint64_t> path;    // the path sequence the datapath serves (GSI kind 2)
    // GSI kind 2 answers the processor face's words (selector 0 the count, 8 the entry at the
    // ordinal); the CTR window answers the AVB_INTERFACE's link counters once they are served; every
    // other window is silent
    static mbx_model_reply answer(void* p, unsigned, unsigned w, const std::uint32_t* r, std::uint64_t* data) {
        const auto& f = *static_cast<const Far*>(p);
        *data = 0;
        if (w == MBX_WIN_GSI && (r[1] & 3u) == 2u) {
            const unsigned sel = (r[1] >> 4) & 15u;
            const unsigned ord = (r[1] >> 8) & 255u;
            if (sel == 0u) *data = f.path.size();
            if (sel == 8u && ord < f.path.size()) *data = f.path[ord];
            return MBX_MODEL_ANSWER;
        }
        if (!counters.served || w != MBX_WIN_CTR ||
            (r[0] >> MBX_CTR_REQ_TYPE_LSB & 0xffffu) != MBX_CTRCHG_AVB_INTERFACE_TYPE) {
            return MBX_MODEL_SILENT;
        }
        const std::uint32_t word = r[1] >> MBX_CTR_WORD_WORD_LSB & 0x3fu;
        *data = word == 0u ? counters.up : word == 1u ? counters.down : word == 32u ? 0x23u : 0u;
        return MBX_MODEL_ANSWER;
    }
    static bool commit(void* p, unsigned, const std::uint32_t*) {
        auto& f = *static_cast<Far*>(p);
        f.commits.push_back(mailbox.size());
        return f.ack;
    }
};

const ctrl_plat_policy kPolicy = CTRL_PLAT_POLICY_INIT;
const ctrl_plat_stream kStreams[CTRL_SRP_SOURCES] = CTRL_PLAT_STREAMS_INIT;

}  // namespace

// mbx_hal.h on the model, every access in the shared order; another
// contract's bitstream answers ID without this contract's magic
// ADP's TX_TAIL as the driver reads it (ADepartingTheRingRefusedHoldsTheReset): while adp_full is nonzero, that many
// reads find its ring full; else, with adp_one, room for one ADP frame, so the driver, which reads the tail only when
// the room it last read is short (mbx.c), reads it at each send; else the model's
unsigned adp_full = 0;
bool adp_one = false;
constexpr unsigned kAdpRecord = MBX_TX_HDR_WORDS + (82u + 3u) / 4u;  // an ADPDU's frame, Milan v1.2 5.6.3
// A channel, or -1: reads of its TX_TAIL find its last word not yet taken, so its ring holds a frame
int busy_ch = -1;
// Set, reads of AECP's TX_TAIL find its ring full, so no AECP frame can be handed over
bool aecp_full = false;

extern "C" std::uint32_t mbx_hal_read32(std::uint32_t offset) {
    std::uint32_t value = mbx_model_read(&fabric, offset);
    if ((adp_full != 0u || adp_one) && offset == MBX_CH_BASE + MBX_CH_ADP * MBX_CH_STRIDE + MBX_CH_REG_TX_TAIL) {
        const unsigned room = adp_full != 0u ? 0u : kAdpRecord;
        adp_full -= adp_full != 0u ? 1u : 0u;
        value = static_cast<std::uint16_t>(fabric.ch[MBX_CH_ADP].tx_head - (MBX_CH_ADP_TX_WORDS - room));
    }
    if (busy_ch >= 0 && offset == MBX_CH_BASE + static_cast<unsigned>(busy_ch) * MBX_CH_STRIDE + MBX_CH_REG_TX_TAIL) {
        value = static_cast<std::uint16_t>(fabric.ch[busy_ch].tx_head - 1u);
    }
    if (aecp_full && offset == MBX_CH_BASE + MBX_CH_AECP * MBX_CH_STRIDE + MBX_CH_REG_TX_TAIL) {
        value = static_cast<std::uint16_t>(fabric.ch[MBX_CH_AECP].tx_head - MBX_CH_AECP_TX_WORDS);
    }
    if (other_contract && offset == MBX_REG_ID) value = 0u;
    mailbox.push_back({bus().log.size(), false, offset, value});
    return value;
}

// Set, the mailbox's transmit stops at the ADP ring's next commit, before it is taken (B12);
// held_at is mailbox.size() at that commit
bool hold_adp = false;
std::size_t held_at = 0;

extern "C" void mbx_hal_write32(std::uint32_t offset, std::uint32_t value) {
    mailbox.push_back({bus().log.size(), true, offset, value});
    if (hold_adp && offset == MBX_CH_BASE + MBX_CH_ADP * MBX_CH_STRIDE + MBX_CH_REG_TX_HEAD) {
        hold_adp = false;
        held_at = mailbox.size();
        mbx_model_tx_pause(&fabric, true);
    }
    mbx_model_write(&fabric, offset, value, 0xFu);
    take_frames();
}

extern "C" void mbx_hal_wait(void) {}

// The flash model's clock counted from the boot's own start, plus an origin of the test's: boots run alike read
// alike, so two boots differ only in the origin. The model's clock runs on across a reload, so each boot marks
// its start.
std::uint64_t clock_origin_us = 0;
std::uint64_t boot_start_us = 0;
std::uint64_t biased_now_us(void* ctx) {
    return nvm_fmodel_port.now_us(ctx) - boot_start_us + clock_origin_us;
}

namespace {

struct Boot : ::testing::Test {
    Far far{};
    mbx_model_far side{&far, Far::answer, Far::commit};
    ctrl_plat_env env{};
    nvm_flash flash{};
    std::vector<std::uint8_t> image;

    void SetUp() override {
        clock_origin_us = 0;
        boot_start_us = 0;
        fabric_from_reset();
        counters = LinkCounters{};
        nvm_fmodel_blank();
        nvm_fmodel_power_on();
        nvm_fmodel_window(NVM_SLOT_A, NVM_SLOT_B + NVM_SLOT_BYTES);
        nvm_fmodel_times(1000, 100);
        flash = {flash_read, flash_program, flash_erase, nvm_fmodel_port.busy, nvm_fmodel_port.now_us,
                 nvm_fmodel_port.ctx};
        env.flash = &flash;
        env.csr = kCsr;
        env.uart = plat_bus::kUartRegs;
        env.policy = &kPolicy;
        env.streams = kStreams;
        env.aaf_outputs = CTRL_PLAT_AAF_OUTPUTS;
        env.crf_output = CTRL_PLAT_CRF_OUTPUT;
        env.link_rate_bps = CTRL_PLAT_LINK_BPS;
        ctrl_plat_generated_image(&env);
    }
    // SRP keeps its one instance as its timer's owner (srp_mbx.h): the image
    // boots once per reset, a test once per case, so each case destroys it
    void TearDown() override {
        srp_mbx_destroy(&ctrl_plat.srp);
        mbx_model_far_bind(&fabric, nullptr);
    }
    // Every bus and the mailbox from reset, as SetUp and the configuration reload start them
    void fabric_from_reset() {
        bus().reset();
        // the adapter's clock is file-scope state, which a reset zeroes with the rest of the image's data
        adp_mbx_set_clock(nullptr, nullptr);
        mailbox.clear();
        media.clear();
        frames.clear();
        hold_adp = false;
        held_at = 0;
        spi_us = 0;
        busy_ch = -1;
        aecp_full = false;
        adp_full = 0;
        adp_one = false;
        other_contract = false;
        mbx_model_reset(&fabric);
        mbx_model_far_bind(&fabric, &side);
        for (unsigned i = 0; i < MBX_N_IF; ++i) mbx_model_set_link(&fabric, i, true);
    }
    // The reset a REBOOT ends in: the configuration reload starts the fabric, the CPU and its
    // memory from the bitstream, and the flash keeps its contents (docs/design/REBOOT_RESET.md)
    void reload() {
        TearDown();
        fabric_from_reset();
        nvm_fmodel_power_on();
    }
    // Both clocks on by whole milliseconds. The flash model charges a step's SPI bytes to its own clock, so that time is
    // taken off its next advance
    void time_ms(unsigned ms) {
        mbx_model_advance_ms(&fabric, ms);
        const std::uint64_t paid = std::min<std::uint64_t>(spi_us, 1000ull * ms);
        nvm_fmodel_advance_us(1000ull * ms - paid);
        spi_us -= paid;
    }
    void step() {
        const std::uint64_t from = nvm_fmodel_now_us();
        ctrl_plat_step();
        spi_us += nvm_fmodel_now_us() - from;
        take_frames();
    }
    // One loop pass, a millisecond on
    void pass_ms(unsigned ms = 1) {
        time_ms(ms);
        step();
    }
    // F_NVM's flags as the datapath holds them, the same on every interface (docs/design/SAVED_STATE_FASTCONNECT.md 9.1)
    static constexpr std::uint32_t kBacked = 1u << MBX_F_NVM_BACKED_LSB, kAlarm = 1u << MBX_F_NVM_ALARM_LSB,
                                   kDirty = 1u << MBX_F_NVM_DIRTY_LSB, kStale = 1u << MBX_F_NVM_STALE_LSB,
                                   kPend = 1u << MBX_F_NVM_PEND_LSB, kImage = 1u << MBX_F_NVM_IMG_VALID_LSB;
    static std::uint32_t saved_state() {
        mbx_model_face v{};
        mbx_model_face_view(&fabric, 0, &v);
        for (unsigned i = 1; i < MBX_N_IF; ++i) {
            mbx_model_face other{};
            mbx_model_face_view(&fabric, i, &other);
            EXPECT_TRUE(other.nvm == v.nvm && other.restore == v.restore) << "every interface holds the same status";
        }
        return v.nvm & (kBacked | kAlarm | kDirty | kStale | kPend | kImage);
    }
    // KL_reboot_ctrl's drain: until no live writer or nothing accepted outside a slot, at most 10,000 ms
    unsigned drain() {
        unsigned ms = 0;
        for (; ms < 10000u && (saved_state() & kBacked) != 0u && (saved_state() & (kDirty | kPend)) != 0u; ms += 10) {
            pass_ms(10);
        }
        return ms;
    }
    // F_NVM.OWED, a REBOOT's reload waiting on it, and how often it rose since the count was cleared
    static bool owed() {
        (void)saved_state();
        mbx_model_face v{};
        mbx_model_face_view(&fabric, 0, &v);
        return (v.nvm >> MBX_F_NVM_OWED_LSB & 1u) != 0u;
    }
    static bool flash_busy() { return nvm_fmodel_port.busy(nvm_fmodel_port.ctx) != 0; }
    // A REBOOT up to the IPROG word, as KL_reboot_ctrl times it: the drain, then the PHY hold, 3,500 ms and on while
    // F_NVM.OWED is up, at most 12,000 ms (docs/design/REBOOT_RESET.md section 3). The flash is judged at that word.
    static constexpr unsigned kHoldMs = 3500u, kHoldMaxMs = 12000u;
    // Section 4's sum: the pass it allows the CPU, and two saves of the largest container with one name changed in each
    static constexpr unsigned kPassMs = 2u, kTwoSavesMs = 8380u;
    struct Iprog {
        unsigned drain_ms;
        unsigned hold_ms;
        unsigned rises;
        bool busy;
        bool kept;
    };
    Iprog reboot_to_iprog() {
        aem(42, entity0(), kCtl, kCtlMac);
        for (unsigned k = 0; k < 500 && reboot_writes().empty(); ++k) pass_ms();
        EXPECT_EQ(reboot_writes().size(), 1u) << "the REBOOT fires the reset port";
        Iprog at{};
        bool was = owed();
        const auto tick = [&] {
            time_ms(1);
            if ((at.drain_ms + at.hold_ms) % kPassMs == 0u) step();
            at.rises += owed() && !was ? 1u : 0u;
            was = owed();
        };
        for (; at.drain_ms < 10000u && (saved_state() & kBacked) != 0u && (saved_state() & kDirty) != 0u;
             ++at.drain_ms) tick();
        for (; at.hold_ms < kHoldMs || (was && at.hold_ms < kHoldMaxMs); ++at.hold_ms) tick();
        at.busy = flash_busy();
        at.kept = (saved_state() & kDirty) == 0u;
        return at;
    }
    // Passes until the store's status satisfies `reached`, and one more, which publishes it
    template <typename Reached>
    void pass_until(Reached reached, const char* what) {
        unsigned ms = 0;
        for (; ms < 12000u && !reached(*nvm_store_status()); ++ms) pass_ms();
        ASSERT_LT(ms, 12000u) << what;
        pass_ms();
    }
    // A change whose three attempts all fail at the flash: the store abandons it (D3 DR2c)
    void abandon_a_change(const std::vector<std::uint8_t>& name) {
        nvm_fmodel_fault(NVM_F_PROGRAM_REFUSE, 1000, 0);
        aem(16, name, kCtl, kCtlMac);
        pass_until([](const nvm_status& s) { return s.commits_failed == 1u; }, "the first attempt fails");
        EXPECT_EQ(saved_state(), kImage | kBacked | kDirty | kStale) << "recovering while attempts are left";
        pass_until([](const nvm_status& s) { return s.abandoned == 1u; }, "the third attempt fails");
        EXPECT_EQ(saved_state(), kImage | kAlarm | kDirty | kStale) << "not backed once the store gave up";
    }
    // An AEM command from a controller, as the datapath delivers it (IEEE 1722.1-2021 9.2.1)
    void aem(std::uint16_t cmd, const std::vector<std::uint8_t>& body, std::uint64_t controller,
             std::uint64_t mac) {
        std::vector<std::uint8_t> f(38 + body.size());
        auto put = [&f](std::size_t at, std::uint64_t v, unsigned n) {
            for (unsigned k = 0; k < n; ++k) f[at + k] = static_cast<std::uint8_t>(v >> (8 * (n - k - 1)));
        };
        put(0, ctrl_plat.config.entity->mac, 6);
        put(6, mac, 6);
        put(12, 0x22f0u, 2);
        f[14] = 0xfbu;
        put(16, 12u + body.size(), 2);
        put(18, ctrl_plat.config.entity->entity_id, 8);
        put(26, controller, 8);
        put(34, ++sequence, 2);
        put(36, cmd, 2);
        std::copy(body.begin(), body.end(), f.begin() + 38);
        ASSERT_TRUE(mbx_model_rx(&fabric, f.data(), f.size(), 0)) << "the command reaches the mailbox";
    }
    std::uint16_t sequence = 0;
    std::uint64_t spi_us = 0;  // the steps' SPI time, already on the flash's clock
    // The writes of the reset port, as bus().log positions
    std::vector<std::size_t> reboot_writes() const {
        std::vector<std::size_t> out;
        for (std::size_t k = 0; k < bus().log.size(); ++k) {
            if (bus().log[k].write && bus().log[k].address == kReboot) out.push_back(k);
        }
        return out;
    }
    static std::uint64_t field(const mbx_model_tx& f, std::size_t at, unsigned n) {
        std::uint64_t v = 0;
        for (unsigned k = 0; k < n; ++k) v = v << 8 | f.bytes[at + k];
        return v;
    }
    // The AECP frames sent from `from` on with command_type cmd (u included)
    std::vector<const Sent*> aecp_frames(std::size_t from, std::uint16_t cmd) const {
        std::vector<const Sent*> out;
        for (std::size_t k = from; k < frames.size(); ++k) {
            const auto& f = frames[k].frame;
            if (f.channel == MBX_CH_AECP && field(f, 36, 2) == cmd) out.push_back(&frames[k]);
        }
        return out;
    }
    // The ENTITY_DEPARTINGs sent from `from` on (IEEE 1722.1-2021 6.2.1, message_type 1)
    std::vector<const Sent*> departing(std::size_t from) const {
        std::vector<const Sent*> out;
        for (std::size_t k = from; k < frames.size(); ++k) {
            const auto& f = frames[k].frame;
            if (f.channel == MBX_CH_ADP && (f.bytes[15] & 0x0fu) == 1u) out.push_back(&frames[k]);
        }
        return out;
    }
    // Each channel's register `reg` written from mailbox position `from` to `to`, ADP's skipped when `adp` is
    // false: an RX_TAIL write is a frame taken, a TX_HEAD write a transmission started (mbx.c)
    static std::size_t ring_writes(std::size_t from, std::size_t to, std::uint32_t reg, bool adp) {
        std::size_t n = 0;
        for (std::size_t k = from; k < to && k < mailbox.size(); ++k) {
            const auto& m = mailbox[k];
            if (!m.write || m.offset < MBX_CH_BASE || m.offset >= MBX_CH_BASE + MBX_N_CH * MBX_CH_STRIDE) continue;
            const std::uint32_t ch = (m.offset - MBX_CH_BASE) / MBX_CH_STRIDE;
            if ((m.offset - MBX_CH_BASE) % MBX_CH_STRIDE == reg && (adp || ch != MBX_CH_ADP)) ++n;
        }
        return n;
    }
    // One channel's register `reg` written from mailbox position `from` to `to`
    static std::size_t ch_writes(std::size_t from, std::size_t to, std::uint32_t reg, unsigned ch) {
        std::size_t n = 0;
        for (std::size_t k = from; k < to && k < mailbox.size(); ++k) {
            const auto& m = mailbox[k];
            n += m.write && m.offset == MBX_CH_BASE + ch * MBX_CH_STRIDE + reg;
        }
        return n;
    }
    // A MAAP PROBE from another station for the entity's own range, which the mailbox's range term passes
    // (IEEE 1722-2016 B.2: message_type 1 at byte 15, requested_start_address at 26, requested_count at 32)
    void maap_probe() {
        ASSERT_NE(fabric.maap_count, 0u) << "MAAP holds a range";
        std::vector<std::uint8_t> f(60, 0);
        const std::uint8_t head[] = {0x91, 0xe0, 0xf0, 0x00, 0xff, 0x00, 0x02, 0x00, 0x00, 0x00, 0x00, 0x99,
                                     0x22, 0xf0, 0xfe, 0x01, 0x08, 0x10};
        std::copy(std::begin(head), std::end(head), f.begin());
        for (unsigned k = 0; k < 6; ++k) f[26 + k] = static_cast<std::uint8_t>(fabric.maap_base >> (8 * (5 - k)));
        f[33] = 1;
        ASSERT_TRUE(mbx_model_rx(&fabric, f.data(), f.size(), 0)) << "the MAAP PROBE reaches the mailbox";
    }
    // An MSRP PDU from the link partner (IEEE 802.1Q-2018 35.2.2: ProtocolVersion 0, then an EndMark)
    void msrp_pdu() {
        std::vector<std::uint8_t> f(60, 0);
        const std::uint8_t head[] = {0x01, 0x80, 0xc2, 0x00, 0x00, 0x0e, 0x02, 0x00, 0x00, 0x00, 0x00, 0x98,
                                     0x22, 0xea};
        std::copy(std::begin(head), std::end(head), f.begin());
        ASSERT_TRUE(mbx_model_rx(&fabric, f.data(), f.size(), 0)) << "the MSRP PDU reaches the mailbox";
    }
    // A frame on each of the five channels: an ENTITY_DISCOVER, a BIND_RX, an AEM command, a MAAP PROBE and an
    // MSRP PDU
    void one_frame_per_channel() {
        discover();
        bind_rx();
        aem(7, entity0(), kCtl, kCtlMac);
        maap_probe();
        msrp_pdu();
    }
    // A BIND_RX of sink 0 from a controller, as the datapath delivers it (IEEE 1722.1-2021 8.2.1)
    void bind_rx() {
        acmp_test::Pdu bind;
        bind.msg = spec::MSG_BIND_RX_COMMAND;
        bind.controller = acmp_test::kCtl1;
        bind.talker = acmp_test::kTkA;
        bind.listener = ctrl_plat.config.entity->entity_id;
        const auto frame = acmp_test::acmpdu(bind);
        ASSERT_TRUE(mbx_model_rx(&fabric, frame.data(), frame.size(), 0)) << "the BIND_RX reaches the mailbox";
    }
    // An ENTITY_DISCOVER for every entity (IEEE 1722.1-2021 6.2.1: message_type 2, entity_id 0, cdl 56)
    void discover() {
        std::vector<std::uint8_t> f(14 + 68, 0);
        const std::uint8_t head[] = {0x91, 0xe0, 0xf0, 0x01, 0x00, 0x00, 0x02, 0x00, 0x00, 0x00, 0x00, 0x83,
                                     0x22, 0xf0, 0xfa, 0x02, 0x00, 56};
        std::copy(std::begin(head), std::end(head), f.begin());
        ASSERT_TRUE(mbx_model_rx(&fabric, f.data(), f.size(), 0)) << "the ENTITY_DISCOVER reaches the mailbox";
    }
    bool bound() const {
        acmp_sink_view sink{};
        return acmp_view(&ctrl_plat.app.acmp.acmp, 0, &sink) && sink.bound;
    }
    static constexpr std::uintptr_t kReboot = 0xf0001800u;
    static constexpr std::uint64_t kCtl = 0x0011223344556677ull, kCtlMac = 0x020000000081ull;
    static constexpr std::uint64_t kOther = 0x0099aabbccddeeffull, kOtherMac = 0x020000000082ull;
    static std::vector<std::uint8_t> entity0() { return {0, 0, 0, 0}; }
    void steps(unsigned n) {
        for (unsigned k = 0; k < n; ++k) ctrl_plat_step();
    }
    // The mailbox writes to TMR_CMD arming interface 0's ADP slot.
    std::vector<std::size_t> adp_arms() const {
        std::vector<std::size_t> out;
        for (std::size_t k = 0; k < mailbox.size(); ++k) {
            const auto& a = mailbox[k];
            const std::uint32_t slot = (a.value >> MBX_TMR_CMD_SLOT_LSB) & ((1u << MBX_TMR_CMD_SLOT_WIDTH) - 1u);
            const std::uint32_t op = (a.value >> MBX_TMR_CMD_OP_LSB) & ((1u << MBX_TMR_CMD_OP_WIDTH) - 1u);
            if (a.write && a.offset == MBX_REG_TMR_CMD && slot == CTRL_APP_ADP_FIRST_SLOT && op == MBX_TMR_OP_ARM) {
                out.push_back(k);
            }
        }
        return out;
    }
    // The policy's writes as configure_fabric() makes them on the seeded window.
    std::vector<std::pair<std::uint32_t, std::uint32_t>> policy_writes() const {
        using plat_bus::seed;
        return {{0x600u, seed(0x600u) & ~1u}, {0x920u, seed(0x920u) & ~1u}, {0x604u, kPolicy.entity_id_lo},
                {0x608u, kPolicy.entity_id_hi}, {0x60cu, kPolicy.model_id_lo}, {0x610u, kPolicy.model_id_hi},
                {0x108u, kPolicy.station_mac_lo}, {0x10cu, kPolicy.station_mac_hi},
                {0x100u, seed(0x100u) | kPolicy.mac_ctrl_set}, {0x700u, kPolicy.tcam_ctrl},
                {0x654u, kPolicy.aaf_ctrl}, {0x684u, kPolicy.sr_vid},
                {0x680u, kPolicy.lwsrp_ctrl_reset | CTRL_PLAT_LWSRP_LIVE}, {0x6ccu, kPolicy.maap_ctrl},
                {0x750u, kPolicy.crf_tx_ctrl}};
    }
    std::string ask(const std::string& line, unsigned turns = 200) {
        bus().tx.clear();
        bus().type(line);
        steps(turns);
        return bus().tx;
    }
};

TEST_F(Boot, B1ReachesReadyInStepOrder) {
    ASSERT_EQ(ctrl_plat_boot(&env), CTRL_PLAT_READY) << "B1 the boot reaches its ready state";
    // steps 6-7 before the open: the bindings are restored before any ACMP command can arrive
    ASSERT_FALSE(media.empty()) << "B1 the saved state is read from the flash";
    EXPECT_EQ(*std::max_element(media.begin(), media.end()), 0u)
        << "B1 the saved state is read before the mailbox's first access";
    EXPECT_EQ(nvm_store_status()->terminal, NVM_T_BLANK) << "B1 a blank flash restores nothing";
    ASSERT_FALSE(bus().log.empty()) << "B1 the identity is read before anything";
    EXPECT_TRUE(!bus().log[0].write && bus().log[0].address == kCsr + CTRL_PLAT_CSR_ID)
        << "B1 the identity is read before anything";
    auto writes = bus().writes();
    auto want = policy_writes();
    // MAAP's invalid report on interface 0's window: admission and the fabric allocator off
    want.push_back({0x654u, kPolicy.aaf_ctrl & ~1u});
    want.push_back({0x750u, kPolicy.crf_tx_ctrl & ~1u});
    want.push_back({0x6ccu, kPolicy.maap_ctrl & ~1u});
    ASSERT_GE(writes.size(), want.size()) << "B1 the policy's fifteen writes, then the one MAAP owner";
    const std::vector<std::pair<std::uint32_t, std::uint32_t>> first(writes.begin(), writes.begin() + 18);
    EXPECT_EQ(first, want) << "B1 the policy's fifteen writes, then the one MAAP owner";
    ASSERT_FALSE(mailbox.empty()) << "B1 the mailbox only after the policy";
    std::size_t policy_end = 0;
    for (std::size_t k = 0, seen = 0; k < bus().log.size() && seen < 18; ++k) {
        if (bus().log[k].write) {
            ++seen;
            policy_end = k + 1;
        }
    }
    EXPECT_GE(mailbox.front().plat, policy_end) << "B1 the mailbox only after the policy and the one MAAP owner";
    ASSERT_FALSE(far.commits.empty()) << "B1 the face is committed before AECP opens";
    auto arms = adp_arms();
    ASSERT_FALSE(arms.empty()) << "B1 ADP starts";
    EXPECT_GT(arms.front(), far.commits.front()) << "B1 ADP's first timer after the face commit";
    steps(100);
    const std::string banner = CTRL_PLAT_BANNER, ready = CTRL_PLAT_READY_LINE;
    EXPECT_EQ(bus().tx.find(banner), 0u) << "B1 the banner first";
    EXPECT_EQ(bus().tx.find(banner, 1), std::string::npos) << "B1 one banner per boot";
    EXPECT_EQ(bus().tx.size() >= ready.size() ? bus().tx.substr(bus().tx.size() - ready.size()) : "", ready)
        << "B1 the ready line last";
}

TEST_F(Boot, B2ForeignWindowStopsAtIdentity) {
    bus().csr[CTRL_PLAT_CSR_ID] = 0x12345678u;
    EXPECT_EQ(ctrl_plat_boot(&env), CTRL_PLAT_IDENTITY) << "B2 a foreign window stops the boot";
    EXPECT_TRUE(bus().writes().empty()) << "B2 nothing is written to a foreign window";
    EXPECT_TRUE(mailbox.empty()) << "B2 nor to the mailbox";
}

TEST_F(Boot, B3RefusedImageStopsAtImage) {
    image.assign(env.aem, env.aem + env.aem_bytes);
    image[image.size() / 2] ^= 0x01u;
    env.aem = image.data();
    EXPECT_EQ(ctrl_plat_boot(&env), CTRL_PLAT_IMAGE) << "B3 a refused image stops the boot";
    EXPECT_EQ(bus().writes().size(), 18u) << "B3 after the policy and the one MAAP owner";
    EXPECT_TRUE(mailbox.empty()) << "B3 before the mailbox";
    EXPECT_NE(ask("milan_status\r").find(" AEM=disabled\r\n"), std::string::npos)
        << "B3 the console reports AEM=disabled";
}

TEST_F(Boot, B4RefusedStreamCountStopsAfterThePolicy) {
    env.aaf_outputs = 9;
    EXPECT_EQ(ctrl_plat_boot(&env), CTRL_PLAT_COMPOSE) << "B4 MAAP's port refuses nine AAF outputs";
    EXPECT_EQ(bus().writes().size(), 15u) << "B4 after the policy, before any stream window write";
    EXPECT_TRUE(mailbox.empty()) << "B4 before the mailbox";
}

TEST_F(Boot, B5OtherContractStopsAtMailbox) {
    other_contract = true;
    EXPECT_EQ(ctrl_plat_boot(&env), CTRL_PLAT_MAILBOX) << "B5 another contract stops the boot";
    EXPECT_TRUE(adp_arms().empty()) << "B5 ADP never starts";
    EXPECT_TRUE(far.commits.empty()) << "B5 AECP's face is never committed";
}

TEST_F(Boot, B6UnacknowledgedFaceStopsAtAecp) {
    far.ack = false;
    EXPECT_EQ(ctrl_plat_boot(&env), CTRL_PLAT_AECP) << "B6 no acknowledgement, no AECP";
    EXPECT_FALSE(far.commits.empty()) << "B6 the face was offered";
    EXPECT_TRUE(adp_arms().empty()) << "B6 ADP never starts";
}

TEST_F(Boot, B7OnlyAReadyBootServicesTheLoop) {
    far.ack = false;
    ASSERT_EQ(ctrl_plat_boot(&env), CTRL_PLAT_AECP);
    const std::size_t accesses = mailbox.size();
    EXPECT_NE(ask("milan_gettime\r").find("TAI_NS=0x"), std::string::npos) << "B7 a stopped boot keeps the console";
    EXPECT_EQ(mailbox.size(), accesses) << "B7 and never services the loop";
    TearDown();
    SetUp();
    far.ack = true;
    ASSERT_EQ(ctrl_plat_boot(&env), CTRL_PLAT_READY);
    const std::uint32_t passes = ctrl_plat.app.loop.stats.passes;
    EXPECT_NE(ask("milan_gettime\r").find("TAI_NS=0x"), std::string::npos) << "B7 the console is a loop poll";
    EXPECT_GT(ctrl_plat.app.loop.stats.passes, passes) << "B7 a ready boot services the loop";
}

TEST_F(Boot, B8PlatformPortsAnswerAsDocumented) {
    ASSERT_EQ(ctrl_plat_boot(&env), CTRL_PLAT_READY);
    acmp_source_state s{};
    ctrl_plat.acmp_env.source(ctrl_plat.acmp_env.ctx, 0, &s);
    EXPECT_FALSE(s.dest_mac_valid) << "B8 no destination before MAAP holds a range";
    const std::size_t before = bus().writes().size();
    const std::uint64_t base = 0x91e0f000fe00ull;
    ctrl_plat.config.maap_allocation(ctrl_plat.config.maap_ctx, 0, base, CTRL_SRP_SOURCES, true);
    auto writes = bus().writes();
    ASSERT_GT(writes.size(), before);
    EXPECT_EQ(writes.back(), (std::pair<std::uint32_t, std::uint32_t>{0x750u, kPolicy.crf_tx_ctrl}))
        << "B8 the allocation reaches the window, admission restored last";
    for (unsigned n = 0; n < CTRL_SRP_SOURCES; ++n) {
        ctrl_plat.acmp_env.source(ctrl_plat.acmp_env.ctx, n, &s);
        EXPECT_EQ(s.dest_mac_valid, ctrl_plat.acmp.source_interface[n] == 0u)
            << "B8 each source's destination valid once MAAP holds its interface's range";
        if (ctrl_plat.acmp.source_interface[n] != 0u) continue;
        EXPECT_EQ(s.stream.dest_mac, base + n) << "B8 source n holds base + n";
        EXPECT_EQ(s.stream.stream_id, ctrl_plat.config.entity->mac << 16 | kStreams[n].unique_id)
            << "B8 the stream_id is the MAC and the unique ID";
        EXPECT_EQ(s.stream.vlan_id, kPolicy.sr_vid) << "B8 on the SR class VID";
        EXPECT_FALSE(s.asking_failed) << "B8 no asking-failed source";
    }
    // a report shorter than the sources (maap_csr refuses its count): a source past it holds no address
    ctrl_plat.config.maap_allocation(ctrl_plat.config.maap_ctx, 0, base, 1, true);
    for (unsigned n = 1; n < CTRL_SRP_SOURCES; ++n) {
        if (ctrl_plat.acmp.source_interface[n] != 0u) continue;
        ctrl_plat.acmp_env.source(ctrl_plat.acmp_env.ctx, n, &s);
        EXPECT_FALSE(s.dest_mac_valid) << "B8 a source past the reported count has no destination";
    }
    std::uint64_t owner = 1;
    EXPECT_FALSE(ctrl_plat.acmp_env.locked(ctrl_plat.acmp_env.ctx, &owner)) << "B8 the platform holds no lock";
    EXPECT_EQ(owner, 0u) << "B8 the platform holds no lock";
    ctrl_plat.acmp_env.srp(ctrl_plat.acmp_env.ctx, 0, nullptr);
    ctrl_plat.acmp_env.persist(ctrl_plat.acmp_env.ctx, 0);
    ctrl_plat.acmp_env.changed(ctrl_plat.acmp_env.ctx, 0);
    EXPECT_EQ(ctrl_plat.aecp_platform.random(nullptr), mbx_now_ms()) << "B8 random is the loop's clock";
    ctrl_plat.srp_config.licence(ctrl_plat.srp_config.ctx, 0, 1, true);
    EXPECT_EQ(ctrl_plat.licences[0], 2u) << "B8 a licence sets its source's bit";
    ctrl_plat.srp_config.licence(ctrl_plat.srp_config.ctx, 0, 1, false);
    EXPECT_EQ(ctrl_plat.licences[0], 0u) << "B8 a revocation clears it";
#if MBX_N_IF > 1
    const std::size_t dropped = ctrl_plat.csr_dropped;
    const std::size_t at = bus().log.size();
    ctrl_plat.config.maap_allocation(ctrl_plat.config.maap_ctx, 1, base + 0x100u, CTRL_SRP_SOURCES, true);
    EXPECT_GT(ctrl_plat.csr_dropped, dropped) << "B8 interface 1 has no window: its writes are dropped";
    EXPECT_EQ(bus().log.size(), at) << "B8 and nothing reaches interface 0's";
    ctrl_plat.acmp_env.source(ctrl_plat.acmp_env.ctx, 1, &s);
    EXPECT_TRUE(s.dest_mac_valid && s.stream.dest_mac == base + 0x100u + 1u)
        << "B8 source 1, on interface 1, holds its interface's range";
#endif
}

TEST_F(Boot, B9SrpSourcesCarryTheGeneratedStreams) {
    ASSERT_EQ(ctrl_plat_boot(&env), CTRL_PLAT_READY);
    const std::uint64_t mac = ctrl_plat.config.entity->mac;
    for (unsigned i = 0; i < MBX_N_IF; ++i) {
        for (unsigned n = 0; n < CTRL_SRP_SOURCES; ++n) {
            const msrp_talker_adv& v = ctrl_plat.sources[i][n].value;
            std::uint64_t id = 0;
            for (unsigned b = 0; b < 8; ++b) id = id << 8 | v.stream_id.bytes[b];
            EXPECT_EQ(id, mac << 16 | kStreams[n].unique_id) << "B9 the stream_id is the MAC and the unique ID";
            EXPECT_EQ(v.vlan_id, kPolicy.sr_vid) << "B9 on the SR class VID";
            EXPECT_EQ(v.max_frame_size, kStreams[n].max_frame_size) << "B9 the generated TSpec";
            EXPECT_EQ(v.max_interval_frames, kStreams[n].max_interval_frames) << "B9 the generated TSpec";
            EXPECT_EQ(v.priority_and_rank, kStreams[n].priority_and_rank) << "B9 the generated class";
            EXPECT_FALSE(ctrl_plat.sources[i][n].allocated) << "B9 unallocated at boot";
        }
        EXPECT_EQ(ctrl_plat.srp_config.mac[i], mac) << "B9 the entity MAC on every interface";
    }
    EXPECT_EQ(ctrl_plat.srp_config.link_rate_bps, CTRL_PLAT_LINK_BPS) << "B9 the generated link rate";
}

TEST_F(Boot, B10ABindAfterReadyIsWrittenBackThroughTheLoop) {
    ASSERT_EQ(ctrl_plat_boot(&env), CTRL_PLAT_READY);
    const unsigned commits = nvm_store_status()->commits_ok;
    const unsigned programs = nvm_fmodel_count()->programs;
    // a controller binds sink 0 through the mailbox, as the datapath delivers it
    acmp_test::Pdu bind;
    bind.msg = spec::MSG_BIND_RX_COMMAND;
    bind.controller = acmp_test::kCtl1;
    bind.talker = acmp_test::kTkA;
    bind.listener = ctrl_plat.config.entity->entity_id;
    const auto frame = acmp_test::acmpdu(bind);
    ASSERT_TRUE(mbx_model_rx(&fabric, frame.data(), frame.size(), 0)) << "B10 the bind reaches the mailbox";
    // the loop's passes, 10 ms of both clocks apart, so each carries one centisecond; the store's step
    // is taken by the pass after it, which takes nothing (THE STEP, ctrl_loop.h)
    for (unsigned k = 0; k < 2000u && nvm_store_status()->commits_ok == commits; ++k) {
        mbx_model_advance_ms(&fabric, 10u);
        nvm_fmodel_advance_us(10000u);
        ctrl_plat_step();
        ctrl_plat_step();
    }
    acmp_sink_view sink{};
    ASSERT_TRUE(acmp_view(&ctrl_plat.app.acmp.acmp, 0, &sink));
    EXPECT_TRUE(sink.bound) << "B10 the bind is taken";
    EXPECT_EQ(nvm_store_status()->commits_ok, commits + 1u)
        << "B10 the bind is written back by the store's service on the loop's tick";
    EXPECT_GT(nvm_fmodel_count()->programs, programs) << "B10 the bind reaches the flash";
}

// ---- THE REBOOT (#871) ------------------------------------------------------

namespace {

// SET_NAME's body for the ENTITY's entity_name (IEEE 1722.1-2021 7.4.17.1)
std::vector<std::uint8_t> entity_name(const std::string& name) {
    std::vector<std::uint8_t> b(8 + 64, 0);
    std::copy(name.begin(), name.end(), b.begin() + 8);
    return b;
}

// GET_NAME's answer for the ENTITY's entity_name, from the frames from `from` on
std::string answered_name(const std::vector<Sent>& sent, std::size_t from) {
    for (std::size_t k = from; k < sent.size(); ++k) {
        const auto& f = sent[k].frame;
        if (f.channel == MBX_CH_AECP && f.bytes[36] == 0 && f.bytes[37] == 17u && f.len >= 46u + 64u) {
            const char* name = reinterpret_cast<const char*>(f.bytes + 46);
            return std::string(name, strnlen(name, 64));
        }
    }
    return "<no GET_NAME response>";
}

}  // namespace

TEST_F(Boot, B11ARebootIsAnsweredNotifiedDepartsAndThenResets) {
    env.reboot = kReboot;
    ASSERT_EQ(ctrl_plat_boot(&env), CTRL_PLAT_READY);
    aem(36, {}, kOther, kOtherMac);
    for (unsigned k = 0; k < 50; ++k) pass_ms();
    const std::size_t from = frames.size();
    aem(42, entity0(), kCtl, kCtlMac);
    for (unsigned k = 0; k < 500 && reboot_writes().empty(); ++k) pass_ms();
    const auto resp = aecp_frames(from, 42), note = aecp_frames(from, 0x8000u | 42u);
    const auto gone = departing(from);
    const auto writes = reboot_writes();
    ASSERT_EQ(resp.size(), 1u) << "B11 the REBOOT is answered once";
    EXPECT_EQ(field(resp[0]->frame, 16, 2) >> 11, 0u) << "B11 a REBOOT of the ENTITY is SUCCESS";
    EXPECT_EQ(field(resp[0]->frame, 26, 8), kCtl) << "B11 the response goes to the requester";
    EXPECT_EQ(field(resp[0]->frame, 38, 4), 0u) << "B11 the response echoes ENTITY 0";
    ASSERT_EQ(note.size(), 1u) << "B11 the other registered controller is notified";
    EXPECT_EQ(field(note[0]->frame, 26, 8), kOther) << "B11 the other registered controller is notified";
    EXPECT_EQ(gone.size(), static_cast<std::size_t>(MBX_N_IF)) << "B11 every interface sends ENTITY_DEPARTING";
    ASSERT_EQ(writes.size(), 1u) << "B11 the reset port is written once";
    EXPECT_EQ(bus().log[writes[0]].value, 1u) << "B11 the reset port is written once";
    EXPECT_LE(resp[0]->plat, writes[0]) << "B11 the response leaves before the reset";
    EXPECT_LE(note[0]->plat, writes[0]) << "B11 the notification leaves before the reset";
    for (const auto* d : gone) {
        EXPECT_GE(d->plat, note[0]->plat) << "B11 ENTITY_DEPARTING follows the notification";
        EXPECT_LE(d->plat, writes[0]) << "B11 ENTITY_DEPARTING leaves before the reset";
    }
    const std::size_t after = frames.size();
    aem(7, entity0(), kCtl, kCtlMac);
    for (unsigned k = 0; k < 50; ++k) pass_ms();
    EXPECT_TRUE(aecp_frames(after, 7).empty()) << "B11 no command is answered after the SUCCESS";
    EXPECT_EQ(reboot_writes().size(), 1u) << "B11 the reset port is written once";
}

TEST_F(Boot, B12TheResetWaitsForTheResponseToLeave) {
    env.reboot = kReboot;
    ASSERT_EQ(ctrl_plat_boot(&env), CTRL_PLAT_READY);
    for (unsigned k = 0; k < 50; ++k) pass_ms();
    const std::size_t from = frames.size();
    mbx_model_tx_pause(&fabric, true);
    aem(42, entity0(), kCtl, kCtlMac);
    for (unsigned k = 0; k < 300; ++k) pass_ms();
    EXPECT_TRUE(aecp_frames(from, 42).empty()) << "B12 the mailbox holds the response";
    EXPECT_TRUE(reboot_writes().empty()) << "B12 no reset while the mailbox holds the response";
    EXPECT_TRUE(ctrl_plat.app.adp.ifs[0].adp.enabled) << "B12 nor is ADP shut down";
    // the response leaves, and the mailbox then holds what ADP commits next: its ENTITY_DEPARTINGs
    hold_adp = true;
    mbx_model_tx_pause(&fabric, false);
    take_frames();
    for (unsigned k = 0; k < 300; ++k) pass_ms();
    EXPECT_FALSE(hold_adp) << "B12 the mailbox holds ENTITY_DEPARTING";
    EXPECT_FALSE(ctrl_plat.app.adp.ifs[0].adp.enabled) << "B12 the response has left, so ADP is shut down";
    EXPECT_TRUE(departing(from).empty()) << "B12 the mailbox holds ENTITY_DEPARTING";
    EXPECT_TRUE(reboot_writes().empty()) << "B12 no reset while the mailbox holds ENTITY_DEPARTING";
    mbx_model_tx_pause(&fabric, false);
    take_frames();
    for (unsigned k = 0; k < 500 && reboot_writes().empty(); ++k) pass_ms();
    const auto resp = aecp_frames(from, 42);
    const auto gone = departing(from);
    const auto writes = reboot_writes();
    ASSERT_EQ(resp.size(), 1u) << "B12 the response leaves";
    ASSERT_EQ(writes.size(), 1u) << "B12 once the response leaves, the reset port is written";
    EXPECT_LE(resp[0]->plat, writes[0]) << "B12 the response leaves before the reset";
    ASSERT_EQ(gone.size(), static_cast<std::size_t>(MBX_N_IF)) << "B12 ENTITY_DEPARTING leaves";
    for (const auto* d : gone) EXPECT_LE(d->plat, writes[0]) << "B12 ENTITY_DEPARTING leaves before the reset";
}

TEST_F(Boot, B13RefusalsLeaveTheEntityInService) {
    env.reboot = kReboot;
    ASSERT_EQ(ctrl_plat_boot(&env), CTRL_PLAT_READY);
    aem(36, {}, kOther, kOtherMac);
    for (unsigned k = 0; k < 20; ++k) pass_ms();
    struct Case {
        std::vector<std::uint8_t> body;
        unsigned status;
        const char* what;
    };
    const std::vector<Case> cases = {
        {{0, 0}, 7u, "B13 BAD_ARGUMENTS short of Figure 7-68's four bytes"},
        {{0, 5, 0, 0}, 11u, "B13 NOT_SUPPORTED for a STREAM_INPUT"},
        {{0, 0x0b, 0, 0}, 11u, "B13 NOT_SUPPORTED for a MEMORY_OBJECT, which this entity lacks"},
        {{0, 0, 0, 1}, 2u, "B13 NO_SUCH_DESCRIPTOR for another ENTITY index"},
        {{}, 3u, "B13 ENTITY_LOCKED under another controller's lock"},
    };
    for (const auto& c : cases) {
        if (c.status == 3u) {
            aem(1, std::vector<std::uint8_t>(16, 0), kOther, kOtherMac);
            for (unsigned k = 0; k < 20; ++k) pass_ms();
        }
        const std::size_t from = frames.size();
        aem(42, c.status == 3u ? entity0() : c.body, kCtl, kCtlMac);
        for (unsigned k = 0; k < 30; ++k) pass_ms();
        const auto resp = aecp_frames(from, 42);
        ASSERT_EQ(resp.size(), 1u) << c.what;
        EXPECT_EQ(field(resp[0]->frame, 16, 2) >> 11, c.status) << c.what;
        EXPECT_EQ(field(resp[0]->frame, 16, 2) & 0x7ffu, 16u) << c.what << ", at cdl 16";
        EXPECT_TRUE(aecp_frames(from, 0x8000u | 42u).empty()) << c.what << ", notifying no one";
        aem(7, entity0(), kCtl, kCtlMac);
        for (unsigned k = 0; k < 30; ++k) pass_ms();
        EXPECT_EQ(aecp_frames(from, 7).size(), 1u) << c.what << ", leaving the entity in service";
    }
    EXPECT_TRUE(reboot_writes().empty()) << "B13 a refused REBOOT resets nothing";
    EXPECT_TRUE(departing(0).empty()) << "B13 a refused REBOOT sends no ENTITY_DEPARTING";
}

TEST_F(Boot, B14WithoutAResetPortRebootIsNotImplemented) {
    ASSERT_EQ(env.reboot, 0u);
    ASSERT_EQ(ctrl_plat_boot(&env), CTRL_PLAT_READY);
    const std::size_t from = frames.size();
    aem(42, entity0(), kCtl, kCtlMac);
    for (unsigned k = 0; k < 50; ++k) pass_ms();
    const auto resp = aecp_frames(from, 42);
    ASSERT_EQ(resp.size(), 1u) << "B14 the REBOOT is answered";
    EXPECT_EQ(field(resp[0]->frame, 16, 2) >> 11, 1u) << "B14 without a reset port REBOOT is NOT_IMPLEMENTED";
    aem(7, entity0(), kCtl, kCtlMac);
    for (unsigned k = 0; k < 30; ++k) pass_ms();
    EXPECT_EQ(aecp_frames(from, 7).size(), 1u) << "B14 and the entity stays in service";
    EXPECT_TRUE(departing(0).empty()) << "B14 and sends no ENTITY_DEPARTING";
}

TEST_F(Boot, B15TheResetRestoresTheSavedStateAndAdvertisesAgain) {
    env.reboot = kReboot;
    ASSERT_EQ(ctrl_plat_boot(&env), CTRL_PLAT_READY);
    aem(16, entity_name("after the reboot"), kCtl, kCtlMac);
    acmp_test::Pdu bind;
    bind.msg = spec::MSG_BIND_RX_COMMAND;
    bind.controller = acmp_test::kCtl1;
    bind.talker = acmp_test::kTkA;
    bind.listener = ctrl_plat.config.entity->entity_id;
    const auto frame = acmp_test::acmpdu(bind);
    ASSERT_TRUE(mbx_model_rx(&fabric, frame.data(), frame.size(), 0));
    for (unsigned k = 0; k < 2000 && (nvm_store_status()->dirty != 0 || nvm_store_status()->pending != 0 ||
                                     nvm_store_status()->commits_ok == 0u); ++k) {
        // each pass carries a centisecond, and the store's step is taken by the pass after it, which takes
        // nothing (THE STEP, ctrl_loop.h)
        pass_ms(10);
        ctrl_plat_step();
    }
    ASSERT_GT(nvm_store_status()->commits_ok, 0u) << "B15 the name and the binding are saved";
    aem(42, entity0(), kCtl, kCtlMac);
    for (unsigned k = 0; k < 500 && reboot_writes().empty(); ++k) pass_ms();
    ASSERT_EQ(reboot_writes().size(), 1u) << "B15 the REBOOT fires the reset port";
    reload();
    ASSERT_EQ(ctrl_plat_boot(&env), CTRL_PLAT_READY) << "B15 the image boots again after the reset";
    acmp_sink_view sink{};
    ASSERT_TRUE(acmp_view(&ctrl_plat.app.acmp.acmp, 0, &sink));
    EXPECT_TRUE(sink.bound) << "B15 the binding is restored";
    const std::size_t from = frames.size();
    aem(17, std::vector<std::uint8_t>(8, 0), kCtl, kCtlMac);
    auto available = [] {
        return std::any_of(frames.begin(), frames.end(), [](const Sent& s) {
            return s.frame.channel == MBX_CH_ADP && (s.frame.bytes[15] & 0x0fu) == 0u;
        });
    };
    unsigned ms = 0;
    for (; ms < 20000u && !available(); ms += 10) pass_ms(10);
    EXPECT_LT(ms, 20000u) << "B15 ADP advertises again within its valid time";
    EXPECT_EQ(answered_name(frames, from), "after the reboot") << "B15 the saved name is restored";
}

TEST_F(Boot, B16ARebootDuringTheJournalWriteKeepsTheChange) {
    env.reboot = kReboot;
    nvm_fmodel_times(200000, 2000);
    ASSERT_EQ(ctrl_plat_boot(&env), CTRL_PLAT_READY);
    const unsigned erases = nvm_fmodel_count()->erases, commits = nvm_store_status()->commits_ok;
    aem(16, entity_name("kept"), kCtl, kCtlMac);
    for (unsigned k = 0; k < 4000 && nvm_fmodel_count()->erases == erases; ++k) pass_ms();
    ASSERT_GT(nvm_fmodel_count()->erases, erases) << "B16 the change's journal write has started";
    ASSERT_EQ(nvm_store_status()->commits_ok, commits) << "B16 and has not completed";
    aem(42, entity0(), kCtl, kCtlMac);
    for (unsigned k = 0; k < 500 && reboot_writes().empty(); ++k) pass_ms();
    ASSERT_EQ(reboot_writes().size(), 1u) << "B16 the REBOOT fires the reset port";
    EXPECT_LT(drain(), 10000u) << "B16 the drain ends because the write completed, not at its deadline";
    EXPECT_EQ(nvm_store_status()->commits_ok, commits + 1u) << "B16 the write in progress completes";
    nvm_fmodel_advance_us(3500000);
    reload();
    ASSERT_EQ(ctrl_plat_boot(&env), CTRL_PLAT_READY) << "B16 the image boots again after the reset";
    const std::size_t from = frames.size();
    aem(17, std::vector<std::uint8_t>(8, 0), kCtl, kCtlMac);
    for (unsigned k = 0; k < 50; ++k) pass_ms();
    EXPECT_EQ(answered_name(frames, from), "kept") << "B16 the change made before the REBOOT is kept";
}

TEST_F(Boot, B17NothingIsTakenOrSentOnceTheResetPortFired) {
    env.reboot = kReboot;
    ASSERT_EQ(ctrl_plat_boot(&env), CTRL_PLAT_READY);
    // a bound listener, saved, so ACMP and SRP have frames of their own to send
    bind_rx();
    for (unsigned k = 0; k < 1600 && (nvm_store_status()->dirty != 0 || nvm_store_status()->pending != 0 ||
                                      nvm_store_status()->commits_ok == 0u); ++k) {
        // each pass carries a centisecond, and the store's step is taken by the pass after it, which takes
        // nothing (THE STEP, ctrl_loop.h)
        pass_ms(10);
        ctrl_plat_step();
    }
    ASSERT_TRUE(bound() && nvm_store_status()->commits_ok != 0u && nvm_store_status()->dirty == 0)
        << "B17 the listener is bound and saved before the REBOOT";
    aem(42, entity0(), kCtl, kCtlMac);
    for (unsigned k = 0; k < 500 && reboot_writes().empty(); ++k) pass_ms();
    ASSERT_EQ(reboot_writes().size(), 1u) << "B17 the REBOOT fires the reset port";
    const std::size_t from = frames.size(), at = mailbox.size();
    const unsigned erases = nvm_fmodel_count()->erases, commits = nvm_store_status()->commits_ok;
    bind_rx();
    // the PHY hold's 3,500 ms, past the store's debounce and a write's
    for (unsigned k = 0; k < 350; ++k) {
        pass_ms(10);
        // A second opportunity between ticks: a wrongly running loop must
        // reach its SRP build after dispatching the posted centisecond.
        pass_ms(0);
    }
    EXPECT_EQ(ring_writes(at, mailbox.size(), MBX_CH_REG_RX_TAIL, true), 0u)
        << "B17 a bind after the reset port fired is not taken";
    EXPECT_TRUE(std::none_of(frames.begin() + static_cast<std::ptrdiff_t>(from), frames.end(),
                             [](const Sent& s) { return s.frame.channel == MBX_CH_ACMP; }))
        << "B17 a bind after the reset port fired is not answered";
    EXPECT_EQ(ring_writes(at, mailbox.size(), MBX_CH_REG_TX_HEAD, true), 0u)
        << "B17 nothing is sent once the reset port fired";
    EXPECT_EQ(nvm_fmodel_count()->erases, erases) << "B17 no journal write starts during the PHY hold";
    EXPECT_EQ(nvm_store_status()->commits_ok, commits) << "B17 no journal write starts during the PHY hold";
}

TEST_F(Boot, B18ADepartingTheRingRefusedHoldsTheReset) {
    env.reboot = kReboot;
    // full at the boot's first read, then room for one frame: the driver reads ADP's tail at each send
    adp_full = 1u;
    adp_one = true;
    ASSERT_EQ(ctrl_plat_boot(&env), CTRL_PLAT_READY);
    for (unsigned k = 0; k < 50; ++k) pass_ms();
    const std::size_t from = frames.size();
    aem(42, entity0(), kCtl, kCtlMac);
    // from the loop's stop, ADP's ring is full for its SHUTDOWN's sends and its next poll's, then drained
    bool owed = false;
    bool stopped = false;
    for (unsigned k = 0; k < 1000 && reboot_writes().empty(); ++k) {
        pass_ms();
        if (!stopped && ctrl_plat.reboot != 0u) {
            stopped = true;
            adp_full = 2u * MBX_N_IF;
            adp_one = false;
        }
        for (unsigned i = 0; i < MBX_N_IF; ++i) owed = owed || ctrl_plat.app.adp.ifs[i].adp.departing_owed != 0u;
    }
    EXPECT_TRUE(owed) << "B18 ENTITY_DEPARTING was owed while ADP's ring had no room";
    const auto gone = departing(from);
    const auto writes = reboot_writes();
    ASSERT_EQ(writes.size(), 1u) << "B18 the reset port is written once ENTITY_DEPARTING has left";
    ASSERT_EQ(gone.size(), static_cast<std::size_t>(MBX_N_IF)) << "B18 ENTITY_DEPARTING leaves before the reset";
    for (const auto* d : gone) EXPECT_LE(d->plat, writes[0]) << "B18 ENTITY_DEPARTING leaves before the reset";
}

// The five mailbox channels, each by the name its tests' words carry
struct Channel {
    unsigned ch;
    const char* name;
};
constexpr Channel kChannels[] = {{MBX_CH_ADP, "ADP"}, {MBX_CH_ACMP, "ACMP"}, {MBX_CH_AECP, "AECP"},
                                 {MBX_CH_MAAP, "MAAP"}, {MBX_CH_SRP, "SRP"}};

TEST_F(Boot, B19NoFrameOfAnyChannelIsTakenFromTheSuccess) {
    env.reboot = kReboot;
    ASSERT_EQ(ctrl_plat_boot(&env), CTRL_PLAT_READY);
    for (unsigned k = 0; k < 50; ++k) pass_ms();
    const std::size_t from = frames.size();
    // the mailbox holds the response, so the window from the SUCCESS to the reset lasts
    mbx_model_tx_pause(&fabric, true);
    aem(42, entity0(), kCtl, kCtlMac);
    for (unsigned k = 0; k < 20; ++k) pass_ms();
    // AECP's own state, not the accessor the gate reads, so a defect in that accessor still reaches the checks
    ASSERT_NE(ctrl_plat.aecp.core.reboot, 0u) << "B19 the REBOOT is accepted at its SUCCESS";
    ASSERT_TRUE(aecp_frames(from, 42).empty()) << "B19 the mailbox holds the response";
    const std::size_t at = mailbox.size();
    one_frame_per_channel();
    for (unsigned k = 0; k < 300; ++k) pass_ms();
    for (const auto& c : kChannels)
        EXPECT_EQ(ch_writes(at, mailbox.size(), MBX_CH_REG_RX_TAIL, c.ch), 0u)
            << "B19 no " << c.name << " frame is taken after the REBOOT's SUCCESS";
    mbx_model_tx_pause(&fabric, false);
    take_frames();
    for (unsigned k = 0; k < 500 && reboot_writes().empty(); ++k) pass_ms();
    ASSERT_EQ(reboot_writes().size(), 1u) << "B19 the reset port is written once";
    for (const auto& c : kChannels)
        EXPECT_EQ(ch_writes(at, mailbox.size(), MBX_CH_REG_RX_TAIL, c.ch), 0u)
            << "B19 no " << c.name << " frame is taken after the REBOOT's SUCCESS";
    EXPECT_FALSE(bound()) << "B19 a BIND_RX after the REBOOT's SUCCESS is not applied";
    EXPECT_TRUE(std::none_of(frames.begin() + static_cast<std::ptrdiff_t>(from), frames.end(),
                             [](const Sent& s) { return s.frame.channel == MBX_CH_ACMP; }))
        << "B19 a BIND_RX after the REBOOT's SUCCESS is not answered";
    EXPECT_TRUE(aecp_frames(from, 7).empty()) << "B19 an AEM command after the REBOOT's SUCCESS is not answered";
}

// AECP's check has no defect of its own, because AECP starts no frame after its SUCCESS. Each of its three layers
// carries one: the loop's stop (plat-reboot-transmits-after-the-departing, caught on this test's ACMP, MAAP and SRP
// checks), the receive gate (plat-reboot-takes-aecp-frames-after-the-success, caught by
// NoFrameOfAnyChannelIsTakenFromTheSuccess and TheGateHoldsWhileTheResponseCannotBeHandedOver) and AECP's own
// silence (reboot-serves-after-its-success, reboot-probes-after-its-success and reboot-retries-after-its-success in
// aecp_reboot_mutants.py)
TEST_F(Boot, B20NoOtherChannelTransmitsAfterTheDeparting) {
    env.reboot = kReboot;
    ASSERT_EQ(ctrl_plat_boot(&env), CTRL_PLAT_READY);
    // a bound listener before the REBOOT, so ACMP and SRP have frames of their own to send
    bind_rx();
    for (unsigned k = 0; k < 50; ++k) pass_ms();
    ASSERT_TRUE(bound()) << "B20 the listener is bound before the REBOOT";
    const std::size_t from = frames.size();
    aem(42, entity0(), kCtl, kCtlMac);
    for (unsigned k = 0; k < 500 && aecp_frames(from, 42).empty(); ++k) pass_ms();
    ASSERT_EQ(aecp_frames(from, 42).size(), 1u) << "B20 the SUCCESS has left";
    // the mailbox then holds what ADP commits next, its ENTITY_DEPARTING, for 5 s
    hold_adp = true;
    for (unsigned k = 0; k < 500 && hold_adp; ++k) pass_ms();
    ASSERT_FALSE(hold_adp) << "B20 the mailbox holds ENTITY_DEPARTING";
    for (unsigned k = 0; k < 500; ++k) {
        pass_ms(10);
        // Do not mask a forbidden SRP build by posting another tick before
        // every opportunity to run it. The five-second window is unchanged.
        pass_ms(0);
    }
    EXPECT_TRUE(reboot_writes().empty()) << "B20 no reset while the mailbox holds ENTITY_DEPARTING";
    mbx_model_tx_pause(&fabric, false);
    take_frames();
    for (unsigned k = 0; k < 500 && reboot_writes().empty(); ++k) pass_ms();
    const auto writes = reboot_writes();
    ASSERT_EQ(writes.size(), 1u) << "B20 the reset port is written once ENTITY_DEPARTING has left";
    std::size_t port = mailbox.size();
    for (std::size_t k = held_at; k < mailbox.size(); ++k) {
        if (mailbox[k].plat > writes[0]) {
            port = k;
            break;
        }
    }
    EXPECT_EQ(ring_writes(held_at, port, MBX_CH_REG_TX_HEAD, false), 0u)
        << "B20 no other channel starts a transmission after ENTITY_DEPARTING";
    for (const auto& c : kChannels) {
        if (c.ch != MBX_CH_ADP) {
            EXPECT_EQ(ch_writes(held_at, port, MBX_CH_REG_TX_HEAD, c.ch), 0u)
                << "B20 no " << c.name << " transmission starts after ENTITY_DEPARTING";
        }
    }
    const auto gone = departing(from);
    ASSERT_FALSE(gone.empty()) << "B20 ENTITY_DEPARTING leaves";
    for (std::size_t k = static_cast<std::size_t>(gone[0] - frames.data()); k < frames.size(); ++k)
        EXPECT_EQ(frames[k].frame.channel, MBX_CH_ADP) << "B20 no frame but ADP's leaves after ENTITY_DEPARTING";
}

// Each ring but ADP's and AECP's in turn, with a boot of its own: AECP's ring holds only the REBOOT's own frames
// once the loop has stopped, and aecp_reboot_due waits for those (TheResetWaitsForTheResponseToLeave)
TEST_F(Boot, B21TheDepartingWaitsForEveryOtherRing) {
    env.reboot = kReboot;
    bool first = true;
    for (const auto& c : kChannels) {
        if (c.ch == MBX_CH_ADP || c.ch == MBX_CH_AECP) continue;
        if (!first) reload();
        first = false;
        ASSERT_EQ(ctrl_plat_boot(&env), CTRL_PLAT_READY);
        for (unsigned k = 0; k < 50; ++k) pass_ms();
        const std::size_t from = frames.size();
        aem(42, entity0(), kCtl, kCtlMac);
        for (unsigned k = 0; k < 500 && aecp_frames(from, 42).empty(); ++k) pass_ms();
        ASSERT_EQ(aecp_frames(from, 42).size(), 1u) << "B21 the SUCCESS has left";
        // the ring still holds a frame's last word
        busy_ch = static_cast<int>(c.ch);
        for (unsigned k = 0; k < 300; ++k) pass_ms();
        EXPECT_TRUE(departing(from).empty()) << "B21 no ENTITY_DEPARTING while the " << c.name << " ring holds a frame";
        EXPECT_TRUE(ctrl_plat.app.adp.ifs[0].adp.enabled)
            << "B21 no ENTITY_DEPARTING while the " << c.name << " ring holds a frame";
        EXPECT_TRUE(reboot_writes().empty()) << "B21 nor the reset";
        busy_ch = -1;
        for (unsigned k = 0; k < 500 && reboot_writes().empty(); ++k) pass_ms();
        const auto gone = departing(from);
        const auto writes = reboot_writes();
        ASSERT_EQ(writes.size(), 1u) << "B21 once the ring has drained, the reset port is written";
        ASSERT_EQ(gone.size(), static_cast<std::size_t>(MBX_N_IF)) << "B21 ENTITY_DEPARTING leaves";
        for (const auto* d : gone) EXPECT_LE(d->plat, writes[0]) << "B21 ENTITY_DEPARTING leaves before the reset";
    }
}

// The REBOOT, a second AEM command behind it, a MAAP PROBE and an MSRP PDU wait in their rings for one pass. MAAP
// and SRP are serviced after AECP in a pass (ctrl_loop_service), so the gate refuses them in the pass that takes the
// REBOOT, before its SUCCESS is handed over: acceptance is at the SUCCESS itself
TEST_F(Boot, B22TheGateHoldsInThePassThatTakesTheReboot) {
    env.reboot = kReboot;
    ASSERT_EQ(ctrl_plat_boot(&env), CTRL_PLAT_READY);
    for (unsigned k = 0; k < 50; ++k) pass_ms();
    const std::size_t at = mailbox.size();
    aem(42, entity0(), kCtl, kCtlMac);
    aem(7, entity0(), kCtl, kCtlMac);
    maap_probe();
    msrp_pdu();
    pass_ms();
    ASSERT_NE(ctrl_plat.aecp.core.reboot, 0u) << "B22 the REBOOT is taken in this pass";
    EXPECT_EQ(ch_writes(at, mailbox.size(), MBX_CH_REG_RX_TAIL, MBX_CH_AECP), 1u)
        << "B22 no AECP frame queued behind the REBOOT is taken";
    EXPECT_EQ(ch_writes(at, mailbox.size(), MBX_CH_REG_RX_TAIL, MBX_CH_MAAP), 0u)
        << "B22 no MAAP frame queued with the REBOOT is taken";
    EXPECT_EQ(ch_writes(at, mailbox.size(), MBX_CH_REG_RX_TAIL, MBX_CH_SRP), 0u)
        << "B22 no SRP frame queued with the REBOOT is taken";
    for (unsigned k = 0; k < 500 && reboot_writes().empty(); ++k) pass_ms();
    ASSERT_EQ(reboot_writes().size(), 1u) << "B22 the reset port is written once";
    EXPECT_EQ(ch_writes(at, mailbox.size(), MBX_CH_REG_RX_TAIL, MBX_CH_AECP), 1u)
        << "B22 no AECP frame queued behind the REBOOT is taken";
    EXPECT_EQ(ch_writes(at, mailbox.size(), MBX_CH_REG_RX_TAIL, MBX_CH_MAAP), 0u)
        << "B22 no MAAP frame queued with the REBOOT is taken";
    EXPECT_EQ(ch_writes(at, mailbox.size(), MBX_CH_REG_RX_TAIL, MBX_CH_SRP), 0u)
        << "B22 no SRP frame queued with the REBOOT is taken";
}

// AECP's transmit ring full, so the REBOOT's SUCCESS is accepted but not handed over: a frame on each channel then
// stays in its ring, and once the ring has room the REBOOT completes and the reset port fires
TEST_F(Boot, B23TheGateHoldsWhileTheResponseCannotBeHandedOver) {
    env.reboot = kReboot;
    // from the boot's first read, so the driver, which reads the tail only when the room it last read is short
    // (mbx.c), finds no room at the REBOOT's response; AECP sends nothing before it
    aecp_full = true;
    ASSERT_EQ(ctrl_plat_boot(&env), CTRL_PLAT_READY);
    for (unsigned k = 0; k < 50; ++k) pass_ms();
    const std::size_t from = frames.size(), before = mailbox.size();
    aem(42, entity0(), kCtl, kCtlMac);
    for (unsigned k = 0; k < 20; ++k) pass_ms();
    ASSERT_EQ(ctrl_plat.aecp.core.reboot, 1u) << "B23 the REBOOT is accepted, its frames not handed over";
    ASSERT_EQ(ch_writes(before, mailbox.size(), MBX_CH_REG_TX_HEAD, MBX_CH_AECP), 0u)
        << "B23 the SUCCESS is not handed over while AECP's ring is full";
    const std::size_t at = mailbox.size();
    one_frame_per_channel();
    for (unsigned k = 0; k < 300; ++k) pass_ms();
    for (const auto& c : kChannels)
        EXPECT_EQ(ch_writes(at, mailbox.size(), MBX_CH_REG_RX_TAIL, c.ch), 0u)
            << "B23 no " << c.name << " frame is taken while the REBOOT's SUCCESS waits to be handed over";
    aecp_full = false;
    for (unsigned k = 0; k < 500 && reboot_writes().empty(); ++k) pass_ms();
    ASSERT_EQ(reboot_writes().size(), 1u) << "B23 once AECP's ring has room, the reset port is written";
    EXPECT_EQ(aecp_frames(from, 42).size(), 1u) << "B23 the SUCCESS leaves before the reset";
    for (const auto& c : kChannels)
        EXPECT_EQ(ch_writes(at, mailbox.size(), MBX_CH_REG_RX_TAIL, c.ch), 0u)
            << "B23 no " << c.name << " frame is taken while the REBOOT's SUCCESS waits to be handed over";
}

TEST_F(Boot, B24GetAsPathAnswersTheDatapathsSequence) {
    far.path = {0x001bc5fffe001122ull, 0x001bc5fffe334455ull, 0x0200fffe00000001ull};
    ASSERT_EQ(ctrl_plat_boot(&env), CTRL_PLAT_READY);
    // every AVB_INTERFACE the image holds on an interface the build has
    std::vector<unsigned> interfaces;
    const aecp_model* model = ctrl_plat.aecp.core.cfg.model;
    for (std::size_t n = 0; n < model->count; ++n) {
        const aecp_descriptor& d = model->descriptors[n];
        if (d.type == 9u && d.configuration == ctrl_plat.aecp.core.configuration && d.index < MBX_N_IF) {
            interfaces.push_back(d.index);
        }
    }
    ASSERT_FALSE(interfaces.empty()) << "B24 the image holds an AVB_INTERFACE";
    for (const unsigned i : interfaces) {
        // GET_AS_PATH (IEEE 1722.1-2021 7.4.41.1) to the entity, as the datapath delivers it
        std::vector<std::uint8_t> frame(42, 0);
        const auto be = [&](std::size_t at, std::uint64_t v, unsigned n) {
            for (unsigned k = 0; k < n; ++k) frame[at + k] = static_cast<std::uint8_t>(v >> (8u * (n - 1u - k)));
        };
        be(0, ctrl_plat.config.entity->mac, 6);
        be(6, 0x020000000081ull, 6);
        be(12, 0x22f0u, 2);
        frame[14] = 0xfbu;
        be(16, 16u, 2);
        be(18, ctrl_plat.config.entity->entity_id, 8);
        be(26, 0x1020304050607080ull, 8);
        be(34, 0x4321u + i, 2);
        be(36, 0x0028u, 2);
        be(38, i, 2);
        const std::uint32_t before = fabric.tx_sent;
        ASSERT_TRUE(mbx_model_rx(&fabric, frame.data(), frame.size(), i)) << "B24 the command reaches the mailbox";
        const mbx_model_tx* response = nullptr;
        for (unsigned k = 0; k < 200u && response == nullptr; ++k) {
            ctrl_plat_step();
            for (std::uint32_t n = before; n < fabric.tx_sent && response == nullptr; ++n) {
                const auto* t = mbx_model_tx_frame(&fabric, n);
                if (t != nullptr && t->len >= 42u && t->bytes[14] == 0xfbu && (t->bytes[15] & 0xfu) == 1u &&
                    t->bytes[36] == 0x00u && t->bytes[37] == 0x28u) {
                    response = t;
                }
            }
        }
        ASSERT_NE(response, nullptr) << "B24 GET_AS_PATH is answered";
        const auto get = [&](std::size_t at, unsigned n) {
            std::uint64_t v = 0;
            for (unsigned k = 0; k < n; ++k) v = v << 8 | response->bytes[at + k];
            return v;
        };
        EXPECT_EQ(get(16, 2) >> 11, 0u) << "B24 GET_AS_PATH answers SUCCESS on AVB interface " << i;
        EXPECT_EQ(get(38, 2), i) << "B24 its descriptor_index";
        ASSERT_EQ(get(40, 2), far.path.size()) << "B24 the count the datapath serves";
        for (std::size_t k = 0; k < far.path.size(); ++k) {
            EXPECT_EQ(get(42 + 8 * k, 8), far.path[k]) << "B24 path_sequence entry " << k << ", in order";
        }
    }
}


// ---- the PHY poll (#919) ---------------------------------------------------

constexpr ctrl_plat_phy_bus kPhyBus = {0xf0002004u, 0xf0002008u, 0xf000201cu, 0u};
constexpr std::uint32_t kGigFull = 13u;
constexpr unsigned kPollMs = CTRL_PLAT_PHY_POLL_US / 1000u;
// The first poll's frames after ready, the boot's advertisement's nine among them (#840), one a step
constexpr unsigned kFirstPollMs = 10u;

// The boot with a 1000BASE-T PHY behind the bus at address 0, and the datapath's effective link as the RTL
// builds it from the published word (L2): a level that stands between two turns, its edges counted, posted to the
// mailbox as the LINK level and to the face as the AVB_INTERFACE's counter change, and kept as the gPTP plane's
// port enable
struct Phy : Boot {
    phy_peer::Peer peer;
    bool level = false;                                 // the split's link_status resets link down (#972)
    std::size_t seen = 0;
    std::vector<std::pair<std::uint64_t, bool>> edges;  // the port enable's edges, (us, level)
    std::uint32_t scanned = 0;                          // the mailbox's frames read for notices
    std::vector<std::pair<std::uint32_t, std::uint32_t>> notices;   // the AVB_INTERFACE's (LINK_UP, LINK_DOWN)
    void SetUp() override {
        Boot::SetUp();
        peer = phy_peer::Peer{};
        peer.word = PLAT_TEST_LINK_RESET;
        level = (PLAT_TEST_LINK_RESET & 1u) != 0u;
        seen = 0;
        edges.clear();
        scanned = 0;
        notices.clear();
        peer.w = kPhyBus.mdio_w;
        peer.r = kPhyBus.mdio_r;
        peer.status = kPhyBus.link_status;
        peer.gigabit(0u);
        bus().phy = &peer;
        env.phy = kPhyBus;
        counters.served = true;
        // the mailbox's LINK level is the effective link's, from the word's reset (L2)
        mbx_model_set_link(&fabric, 0, level);
    }
    // Each unsolicited GET_COUNTERS (IEEE 1722.1-2021 7.4.42) of the AVB_INTERFACE the mailbox sent: an AEM_RESPONSE
    // (message_type 1) with the u bit, its block's quadlets 0 and 1
    void scan() {
        for (; scanned < fabric.tx_sent; ++scanned) {
            const mbx_model_tx* f = mbx_model_tx_frame(&fabric, scanned);
            ASSERT_NE(f, nullptr) << "a frame the capture dropped before it was read";
            const auto quad = [f](unsigned at) {
                return std::uint32_t(f->bytes[at]) << 24 | std::uint32_t(f->bytes[at + 1]) << 16 |
                       std::uint32_t(f->bytes[at + 2]) << 8 | f->bytes[at + 3];
            };
            if (f->len >= 54u && f->bytes[12] == 0x22u && f->bytes[13] == 0xf0u && f->bytes[14] == 0xfbu &&
                (f->bytes[15] & 0x0fu) == 1u && (f->bytes[36] & 0x80u) != 0u &&
                ((f->bytes[36] & 0x7fu) << 8 | f->bytes[37]) == 0x0029u && (f->bytes[38] << 8 | f->bytes[39]) == 9) {
                notices.push_back({quad(46), quad(50)});
            }
        }
    }
    void turn() {
        ctrl_plat_step();
        scan();
        if (peer.published.size() == seen) return;
        seen = peer.published.size();
        const bool up = (peer.word & 1u) != 0u;
        if (up == level) return;
        level = up;
        ++(up ? counters.up : counters.down);
        edges.push_back({nvm_fmodel_now_us(), up});
        mbx_model_set_link(&fabric, 0, up);
        mbx_model_face_event(&fabric, 0, MBX_MODEL_EV_COUNTERS, MBX_CTRCHG_AVB_INTERFACE_TYPE, 0);
    }
    // `ms` milliseconds of both clocks, one at a time, `turns` turns in each
    void run(unsigned ms, unsigned turns = 4) {
        for (unsigned k = 0; k < ms; ++k) {
            mbx_model_advance_ms(&fabric, 1u);
            nvm_fmodel_advance_us(1000u);
            for (unsigned n = 0; n < turns; ++n) turn();
        }
    }
    // A loss of `ms`, then the link back, its loss latched in BMSR as a PHY latches it
    void flap(unsigned ms) {
        peer.link(false);
        run(ms);
        peer.link(true);
        peer.latched_down = true;
    }
    unsigned pin_accesses() const {
        return bus().count(0, kPhyBus.mdio_w, true) + bus().count(0, kPhyBus.mdio_r, false) +
               bus().count(0, kPhyBus.link_status, true);
    }
};

// The platform seeds ADP's draw from its microsecond clock, wired before ADP starts (adp_mbx.h, THE DRAW;
// #970): three boots alike but for a clock origin one microsecond apart leave three generator states. A clock read in
// milliseconds or in coarser granules, or wired after ADP's startup draw (NOW_MS), leaves two alike at least.
TEST_F(Boot, B25TheAdpDrawIsSeededFromThePlatformsClock) {
    std::uint32_t seeded[3] = {};
    flash.now_us = biased_now_us;
    for (unsigned k = 0; k < 3u; ++k) {
        if (k != 0u) reload();
        clock_origin_us = 5000000u + k;
        boot_start_us = nvm_fmodel_now_us();
        ASSERT_EQ(ctrl_plat_boot(&env), CTRL_PLAT_READY) << "B25 the boot reaches its ready state";
        ASSERT_TRUE(ctrl_plat.app.adp.ifs[0].adp.enabled && ctrl_plat.app.adp.ifs[0].adp.draws == 1u)
            << "B25 ADP is enabled at ready, its startup delay drawn";
        seeded[k] = ctrl_plat.app.adp.ifs[0].adp.rng;
    }
    EXPECT_TRUE(seeded[0] != seeded[1] && seeded[1] != seeded[2] && seeded[0] != seeded[2])
        << "B25 boots one microsecond apart in the clock's origin seed ADP's draw differently (#970)";
}

// A LINK_UP after ready takes the platform clock's reading at that LINK_UP: boots alike up to it, the clock one
// microsecond apart only from the link's loss on, draw apart on the interface that rose, and leave every other
// interface's generator as it was (IEEE 1722.1-2021 6.2.4.2.2; Milan v1.2 5.6.3.5.3).
TEST_F(Boot, B27ALinkUpReadsThePlatformsClockAtTheLinkUp) {
    flash.now_us = biased_now_us;
    for (unsigned i = 0; i < MBX_N_IF; ++i) {
        std::uint32_t rose[3] = {};
        for (unsigned k = 0; k < 3u; ++k) {
            if (i != 0u || k != 0u) reload();
            clock_origin_us = 5000000u;
            boot_start_us = nvm_fmodel_now_us();
            ASSERT_EQ(ctrl_plat_boot(&env), CTRL_PLAT_READY) << "B27 the boot reaches its ready state";
            for (unsigned n = 0; n < 5u; ++n) pass_ms();
            mbx_model_set_link(&fabric, i, false);
            for (unsigned n = 0; n < 5u; ++n) pass_ms();
            clock_origin_us += k;
            std::uint32_t others[MBX_N_IF] = {};
            for (unsigned j = 0; j < MBX_N_IF; ++j) others[j] = ctrl_plat.app.adp.ifs[j].adp.rng;
            const std::uint32_t draws = ctrl_plat.app.adp.ifs[i].adp.draws;
            mbx_model_set_link(&fabric, i, true);
            for (unsigned n = 0; n < 5u; ++n) pass_ms();
            ASSERT_TRUE(ctrl_plat.app.adp.ifs[i].adp.draws == draws + 1u &&
                        ctrl_plat.app.adp.ifs[i].adp.last_draw == ADP_DRAW_DELAY)
                << "B27 the LINK_UP draws its delay";
            rose[k] = ctrl_plat.app.adp.ifs[i].adp.rng;
            for (unsigned j = 0; j < MBX_N_IF; ++j) {
                if (j != i) {
                    EXPECT_EQ(ctrl_plat.app.adp.ifs[j].adp.rng, others[j])
                        << "B27 another interface's LINK_UP leaves this one's generator";
                }
            }
        }
        EXPECT_TRUE(rose[0] != rose[1] && rose[1] != rose[2] && rose[0] != rose[2])
            << "B27 boots apart only in the clock at the LINK_UP draw apart (#970)";
    }
}

TEST_F(Boot, B29TheSavedStateFollowsASave) {
    nvm_fmodel_times(200000, 2000);
    ASSERT_EQ(ctrl_plat_boot(&env), CTRL_PLAT_READY);
    pass_ms();
    EXPECT_EQ(saved_state(), kImage | kBacked) << "B29 a blank store: a writer, and nothing to save";
    aem(16, entity_name("saved"), kCtl, kCtlMac);
    pass_ms(20);
    pass_ms();
    EXPECT_EQ(saved_state(), kImage | kBacked | kDirty) << "B29 a change waits for its save";
    pass_until([](const nvm_status& s) { return s.phase == NVM_P_ERASE_WAIT; }, "B29 the save starts");
    EXPECT_EQ(saved_state(), kImage | kBacked | kDirty) << "B29 the open save still holds the change";
    pass_until([](const nvm_status& s) { return s.commits_ok == 1u; }, "B29 the save ends");
    EXPECT_EQ(saved_state(), kImage | kBacked) << "B29 saved";
    bind_rx();
    pass_ms();
    ASSERT_TRUE(bound());
    EXPECT_EQ(saved_state(), kImage | kBacked | kDirty) << "B29 a binding is open from the pass that accepted it";
}

TEST_F(Boot, B30ARebootDoesNotWaitForAnAbandonedChange) {
    env.reboot = kReboot;
    ASSERT_EQ(ctrl_plat_boot(&env), CTRL_PLAT_READY);
    abandon_a_change(entity_name("lost"));
    aem(42, entity0(), kCtl, kCtlMac);
    for (unsigned k = 0; k < 500 && reboot_writes().empty(); ++k) pass_ms();
    ASSERT_EQ(reboot_writes().size(), 1u) << "B30 the REBOOT fires the reset port";
    EXPECT_EQ(drain(), 0u) << "B30 no save will come, so the drain does not wait";
}

TEST_F(Boot, B31TheAlarmHoldsTheLossUntilReset) {
    ASSERT_EQ(ctrl_plat_boot(&env), CTRL_PLAT_READY);
    abandon_a_change(entity_name("lost"));
    nvm_fmodel_fault(NVM_F_NONE, 0, 0);
    aem(16, entity_name("written"), kCtl, kCtlMac);
    pass_until([](const nvm_status& s) { return s.commits_ok == 1u; }, "B31 a later save ends");
    EXPECT_EQ(saved_state(), kImage | kAlarm | kStale) << "B31 the slot holds everything, and the loss still stands";
    reload();
    ASSERT_EQ(ctrl_plat_boot(&env), CTRL_PLAT_READY);
    pass_ms();
    EXPECT_EQ(saved_state(), kImage | kBacked) << "B31 the reset clears it";
}

// A change, then a REBOOT: the reload reads the flash the store writes, so the PHY hold waits for the store
// (docs/design/REBOOT_RESET.md section 4). With the alarm up the drain waits for nothing, and the hold alone does.
TEST_F(Boot, B33TheReloadFindsAnIdleFlash) {
    struct Flash {
        const char* name;
        nvm_fault fault;
        unsigned erase_us;
    };
    const Flash flashes[] = {{"a good flash", NVM_F_NONE, 3000000u},
                             {"an erase that leaves a byte", NVM_F_ERASE_STUCK, 700000u},
                             {"a program that is lost", NVM_F_PROGRAM_DROP, 700000u}};
    env.reboot = kReboot;
    for (const Flash& f : flashes) {
        for (const bool alarm : {false, true}) {
            for (const unsigned gap : {20u, 500u, 900u, 1100u, 2000u, 3500u, 4200u, 6000u, 8500u}) {
                reload();
                nvm_fmodel_blank();
                nvm_fmodel_fault(NVM_F_NONE, 0, 0);
                nvm_fmodel_times(1000, 100);
                ASSERT_EQ(ctrl_plat_boot(&env), CTRL_PLAT_READY);
                if (alarm) abandon_a_change(entity_name("lost"));
                nvm_fmodel_fault(f.fault, f.fault == NVM_F_NONE ? 0u : 1000u, 0);
                nvm_fmodel_times(f.erase_us, 1000);
                aem(16, entity_name("later"), kCtl, kCtlMac);
                for (unsigned k = 0; k < gap; ++k) pass_ms();
                const Iprog at = reboot_to_iprog();
                const auto where = [&] {
                    return ", " + std::string(f.name) + ", alarm " + (alarm ? "up" : "down") + ", " +
                           std::to_string(gap) + " ms after the change: hold " + std::to_string(at.hold_ms) + " ms";
                };
                EXPECT_FALSE(at.busy) << "B33 the reload finds an idle flash" << where();
                EXPECT_LT(at.hold_ms, kHoldMaxMs) << "B33 the hold ends before its limit" << where();
                EXPECT_EQ(at.rises, 0u) << "B33 F_NVM.OWED does not rise again" << where();
                if (alarm) {
                    EXPECT_EQ(at.drain_ms, 0u) << "B33 the drain does not wait" << where();
                }
                if (f.fault == NVM_F_NONE) {
                    EXPECT_TRUE(at.kept) << "B33 the change is in a slot" << where();
                }
            }
        }
    }
    reload();
    ASSERT_EQ(ctrl_plat_boot(&env), CTRL_PLAT_READY);
}

// The store is idle for a second between a failed attempt and its retry; the REBOOT's hold must not end there. The
// REBOOT comes with the change, or in that second.
TEST_F(Boot, B34TheReloadWaitsForARetry) {
    env.reboot = kReboot;
    for (const bool alarm : {false, true}) {
        for (const unsigned way : {0u, 1u, 2u, 3u}) {
            const bool recovers = way % 2u == 0u;
            const bool between = way >= 2u;
            reload();
            nvm_fmodel_blank();
            nvm_fmodel_fault(NVM_F_NONE, 0, 0);
            nvm_fmodel_times(1000, 100);
            ASSERT_EQ(ctrl_plat_boot(&env), CTRL_PLAT_READY);
            if (alarm) abandon_a_change(entity_name("lost"));
            // the attempts' erases leave a byte: two, or all
            nvm_fmodel_fault(NVM_F_ERASE_STUCK, recovers ? 2u : 1000u, 0);
            nvm_fmodel_times(alarm ? 1000000u : 3400000u, 1000);
            const unsigned failed = nvm_store_status()->commits_failed;
            aem(16, entity_name("retried"), kCtl, kCtlMac);
            if (between) {
                pass_until([failed](const nvm_status& s) { return s.commits_failed == failed + 1u; }, "B34 an attempt fails");
                ASSERT_EQ(nvm_store_status()->phase, NVM_P_IDLE) << "B34 the REBOOT comes before the retry";
            }
            const Iprog at = reboot_to_iprog();
            const std::string where = std::string(alarm ? ", alarm up" : ", alarm down") +
                                      (between ? ", REBOOT before the retry" : "") + ": drain " +
                                      std::to_string(at.drain_ms) + " ms, hold " + std::to_string(at.hold_ms) + " ms";
            EXPECT_EQ(at.drain_ms == 0u, alarm) << "B34 only the drain without the alarm waits" << where;
            if (!alarm && !between) {
                EXPECT_EQ(at.drain_ms, 10000u) << "B34 the hold meets the retries" << where;
            }
            EXPECT_FALSE(at.busy) << "B34 the reload finds an idle flash" << where;
            EXPECT_EQ(at.rises, 0u) << "B34 F_NVM.OWED does not rise again" << where;
            EXPECT_LT(at.hold_ms, kHoldMaxMs) << "B34 the hold ends before its limit" << where;
            if (alarm) {
                EXPECT_GT(at.hold_ms, kHoldMs) << "B34 the hold waits for the last attempt" << where;
            }
            EXPECT_EQ(at.kept, recovers) << "B34 the last attempt's change is in a slot" << where;
            reload();
            ASSERT_EQ(ctrl_plat_boot(&env), CTRL_PLAT_READY);
            const std::size_t from = frames.size();
            aem(17, std::vector<std::uint8_t>(8, 0), kCtl, kCtlMac);
            for (unsigned k = 0; k < 50; ++k) pass_ms();
            EXPECT_EQ(answered_name(frames, from) == "retried", recovers) << "B34 what the reset restores" << where;
        }
    }
}

TEST_F(Boot, B35TheReloadWaitsForTheFlashItselfUpToTheLimit) {
    env.reboot = kReboot;
    for (const bool ends : {true, false}) {
        reload();
        nvm_fmodel_blank();
        nvm_fmodel_fault(NVM_F_NONE, 0, 0);
        nvm_fmodel_times(1000, 100);
        ASSERT_EQ(ctrl_plat_boot(&env), CTRL_PLAT_READY);
        // the third attempt's erase runs past the store's own timeout, or never ends
        nvm_fmodel_fault(NVM_F_PROGRAM_REFUSE, 2, 0);
        aem(16, entity_name("lost"), kCtl, kCtlMac);
        pass_until([](const nvm_status& s) { return s.commits_failed == 2u; }, "B35 two attempts fail");
        nvm_fmodel_times(9000000, 1000);
        if (!ends) nvm_fmodel_fault(NVM_F_ERASE_HANG, 1, 0);
        pass_until([](const nvm_status& s) { return s.phase == NVM_P_ERASE_WAIT; }, "B35 the third erase starts");
        const Iprog at = reboot_to_iprog();
        EXPECT_EQ(nvm_store_status()->abandoned, 1u) << "B35 the store gave up";
        EXPECT_LT(at.drain_ms, 10000u) << "B35 the drain ends as the store gives up";
        EXPECT_EQ(at.busy, !ends) << "B35 the flash at the reload, hold " << at.hold_ms << " ms";
        if (ends) {
            EXPECT_GT(at.hold_ms, kHoldMs) << "B35 the hold waits for the erase to end";
            EXPECT_LT(at.hold_ms, kHoldMaxMs) << "B35 and ends with it";
        } else {
            EXPECT_EQ(at.hold_ms, kHoldMaxMs) << "B35 a flash that never ends its erase: the reload comes all the same";
        }
    }
}

TEST_F(Boot, B36TwoSavesEndBeforeTheHoldsLimit) {
    env.reboot = kReboot;
    for (const bool alarm : {false, true}) {
        for (const nvm_phase running : {NVM_P_SEAL, NVM_P_ERASE_WAIT, NVM_P_PROGRAM_WAIT, NVM_P_VERIFY}) {
            for (const unsigned gap : {0u, 5u, 10u, 15u, 20u, 25u, 500u, 2000u, 3100u}) {
                reload();
                nvm_fmodel_blank();
                nvm_fmodel_fault(NVM_F_NONE, 0, 0);
                nvm_fmodel_times(1000, 100);
                ASSERT_EQ(ctrl_plat_boot(&env), CTRL_PLAT_READY);
                if (alarm) abandon_a_change(entity_name("lost"));
                nvm_fmodel_fault(NVM_F_NONE, 0, 0);
                nvm_fmodel_times(3000000, 5000);
                aem(16, entity_name("first"), kCtl, kCtlMac);
                pass_until([running](const nvm_status& s) { return s.phase == running; }, "B36 the first save runs");
                aem(16, entity_name("second"), kCtl, kCtlMac);
                for (unsigned k = 0; k < gap; ++k) pass_ms();
                const Iprog at = reboot_to_iprog();
                const std::string where = std::string(", alarm ") + (alarm ? "up" : "down") + ", changed in phase " +
                                          std::to_string(running) + ", REBOOT " + std::to_string(gap) +
                                          " ms later: hold " + std::to_string(at.hold_ms) + " ms";
                EXPECT_FALSE(at.busy) << "B36 the reload finds an idle flash" << where;
                EXPECT_LE(at.hold_ms, kTwoSavesMs) << "B36 two saves end well before the hold's limit" << where;
                EXPECT_EQ(at.rises, 0u) << "B36 F_NVM.OWED does not rise again" << where;
                EXPECT_TRUE(at.kept) << "B36 the second change is in a slot" << where;
                reload();
                ASSERT_EQ(ctrl_plat_boot(&env), CTRL_PLAT_READY);
                const std::size_t from = frames.size();
                aem(17, std::vector<std::uint8_t>(8, 0), kCtl, kCtlMac);
                for (unsigned k = 0; k < 50; ++k) pass_ms();
                EXPECT_EQ(answered_name(frames, from), "second") << "B36 what the reset restores" << where;
            }
        }
    }
}

TEST_F(Boot, B32AHeldWriterIsNotBackedAndARebootDoesNotWait) {
    env.reboot = kReboot;
    nvm_fmodel_fault_at(NVM_SLOT_A);
    nvm_fmodel_fault(NVM_F_READ_FAIL_AT, 1000000, 0);
    ASSERT_EQ(ctrl_plat_boot(&env), CTRL_PLAT_READY);
    ASSERT_EQ(nvm_store_status()->phase, NVM_P_HELD) << "B32 a slot never read holds the writer";
    pass_ms();
    EXPECT_EQ(saved_state(), kImage) << "B32 a held writer backs nothing";
    mbx_model_face v{};
    mbx_model_face_view(&fabric, 0, &v);
    EXPECT_EQ(v.restore, 1u << MBX_F_RESTORE_DONE_LSB | 1u << MBX_F_RESTORE_BLANK_LSB | 1u << MBX_F_RESTORE_FAIL_LSB)
        << "B32 blank, but not a clean blank flash";
    aem(16, entity_name("lost"), kCtl, kCtlMac);
    pass_ms(20);
    pass_ms();
    EXPECT_EQ(saved_state(), kImage | kDirty) << "B32 a change accepted, and nothing claims to save it";
    const Iprog at = reboot_to_iprog();
    EXPECT_EQ(at.drain_ms, 0u) << "B32 no save will come, so the drain does not wait";
    EXPECT_EQ(at.hold_ms, kHoldMs) << "B32 nor does the PHY hold";
}

// A flash that cannot be asked counts as busy: it may be, so the reload waits up to the limit (nvm_flash.h, busy).
TEST_F(Boot, B37AFlashThatDoesNotAnswerHoldsTheReloadToTheLimit) {
    env.reboot = kReboot;
    ASSERT_EQ(ctrl_plat_boot(&env), CTRL_PLAT_READY);
    pass_ms();
    ASSERT_FALSE(owed()) << "B37 nothing to save";
    flash.busy = [](void*) { return -1; };
    const Iprog at = reboot_to_iprog();
    EXPECT_EQ(at.drain_ms, 0u) << "B37 nothing to drain";
    EXPECT_EQ(at.hold_ms, kHoldMaxMs) << "B37 the hold runs to its limit";
}

// Three attempts at the data sheet's longest erase do not fit in the hold (docs/design/REBOOT_RESET.md section 4): the
// flash is at fault, so the change may be lost, but never what was saved before it.
TEST_F(Boot, B38TheLimitCutsTheThirdAttemptOfAFailingFlash) {
    env.reboot = kReboot;
    struct Failure {
        const char* name;
        nvm_fault fault;
        unsigned count;
    };
    for (const Failure& f : {Failure{"a program that is lost", NVM_F_PROGRAM_DROP, 1000u},
                             Failure{"an erase that leaves a byte", NVM_F_ERASE_STUCK, 1000u},
                             Failure{"an erase that leaves a byte twice", NVM_F_ERASE_STUCK, 2u}}) {
        reload();
        nvm_fmodel_blank();
        nvm_fmodel_fault(NVM_F_NONE, 0, 0);
        nvm_fmodel_times(1000, 100);
        ASSERT_EQ(ctrl_plat_boot(&env), CTRL_PLAT_READY);
        aem(16, entity_name("saved"), kCtl, kCtlMac);
        pass_until([](const nvm_status& s) { return s.commits_ok == 1u; }, "B38 a change is saved");
        abandon_a_change(entity_name("lost"));
        nvm_fmodel_fault(f.fault, f.count, 0);
        nvm_fmodel_times(3000000, 5000);
        aem(16, entity_name("later"), kCtl, kCtlMac);
        for (unsigned k = 0; k < 20; ++k) pass_ms();
        const Iprog at = reboot_to_iprog();
        EXPECT_EQ(at.hold_ms, kHoldMaxMs) << "B38 the hold runs to its limit, " << f.name;
        EXPECT_EQ(nvm_store_status()->commits_failed, 5u) << "B38 the third attempt runs, " << f.name;
        EXPECT_TRUE(at.busy) << "B38 and the flash is busy with it, " << f.name;
        nvm_fmodel_fault(NVM_F_NONE, 0, 0);
        reload();
        ASSERT_EQ(ctrl_plat_boot(&env), CTRL_PLAT_READY);
        const std::size_t from = frames.size();
        aem(17, std::vector<std::uint8_t>(8, 0), kCtl, kCtlMac);
        for (unsigned k = 0; k < 50; ++k) pass_ms();
        EXPECT_EQ(answered_name(frames, from), "saved") << "B38 the slot saved before is what the reset restores, " << f.name;
    }
}

#if MBX_N_IF > 1
// The interface is in the seed: two interfaces enabled at one clock reading are seeded apart (#970).
std::uint64_t stopped_now_us(void*) {
    return 0;
}

TEST_F(Boot, B26TwoInterfacesAreSeededApart) {
    flash.now_us = stopped_now_us;
    ASSERT_EQ(ctrl_plat_boot(&env), CTRL_PLAT_READY) << "B26 the boot reaches its ready state";
    EXPECT_NE(ctrl_plat.app.adp.ifs[0].adp.rng, ctrl_plat.app.adp.ifs[1].adp.rng)
        << "B26 two interfaces enabled at one clock reading are seeded apart";
}
#endif

TEST_F(Phy, B11ArmedPastTheIdentityCheck) {
    bus().csr[CTRL_PLAT_CSR_ID] = 0x12345678u;
    ASSERT_EQ(ctrl_plat_boot(&env), CTRL_PLAT_IDENTITY);
    run(2u * kPollMs);
    EXPECT_EQ(pin_accesses(), 0u) << "B11 a foreign window's MDIO pins are never touched";
    // #972: so the word keeps its reset, link down, and the datapath never sees a link
    EXPECT_EQ(peer.word, PLAT_TEST_LINK_RESET) << "B11 a boot refused at the identity check leaves the word at reset";
    EXPECT_TRUE(edges.empty() && (peer.word & 1u) == 0u)
        << "B11 a boot refused at the identity check never qualifies the link";
    TearDown();
    SetUp();
    image.assign(env.aem, env.aem + env.aem_bytes);
    image[image.size() / 2] ^= 0x01u;
    env.aem = image.data();
    ASSERT_EQ(ctrl_plat_boot(&env), CTRL_PLAT_IMAGE);
    run(kFirstPollMs);
    EXPECT_FALSE(peer.published.empty()) << "B11 a stage refused past the identity check keeps publishing the link";
    EXPECT_EQ(peer.word, kGigFull) << "B11 a stage refused past the identity check keeps publishing the link";
    EXPECT_TRUE(peer.fault.empty()) << peer.fault;
}

TEST_F(Phy, B12StepCarriesTheStoresSaveOrAPhyFrame) {
    ASSERT_EQ(ctrl_plat_boot(&env), CTRL_PLAT_READY);
    run(kFirstPollMs);
    ASSERT_EQ(peer.word, kGigFull);
    ASSERT_EQ(nvm_store_status()->phase, NVM_P_IDLE) << "a blank flash's store is idle";
    nvm_fmodel_advance_us(CTRL_PLAT_PHY_POLL_US);
    // the store's idle step: no flash, no record, so the PHY's frame follows it
    nvm_store_tick();
    std::uint32_t steps = nvm_store_status()->steps;
    std::size_t frames = peer.frames.size();
    EXPECT_TRUE(ctrl_plat_phy_store_step(&ctrl_plat.phy, nvm_store_clock(nullptr) + CTRL_LOOP_SHARE_US))
        << "B12 the client owes a step while the PHY owes a frame";
    EXPECT_EQ(nvm_store_status()->steps, steps + 1u) << "B12 the store's owed step is taken first";
    EXPECT_EQ(peer.frames.size(), frames + 1u) << "B12 a call whose store step is an idle one carries one PHY frame";
    // a save in flight: its step leaves the PHY no room in that call
    ASSERT_EQ(nvm_store_commit_now(), 1);
    nvm_store_tick();
    steps = nvm_store_status()->steps;
    frames = peer.frames.size();
    EXPECT_TRUE(ctrl_plat_phy_store_step(&ctrl_plat.phy, nvm_store_clock(nullptr) + CTRL_LOOP_SHARE_US))
        << "B12 the client owes a step while the PHY owes a frame";
    EXPECT_EQ(nvm_store_status()->steps, steps + 1u) << "B12 the store's step of its save is taken";
    EXPECT_EQ(peer.frames.size(), frames) << "B12 a call whose store takes a step of its save carries no PHY frame";
    // no centisecond step owed: the PHY's frame, and the save's extra step (#920) yields to it in that call
    ASSERT_FALSE(nvm_store_owed());
    steps = nvm_store_status()->steps;
    EXPECT_TRUE(ctrl_plat_phy_store_step(&ctrl_plat.phy, nvm_store_clock(nullptr) + CTRL_LOOP_SHARE_US))
        << "B12 the client owes a step while the PHY owes a frame";
    EXPECT_EQ(peer.frames.size(), frames + 1u) << "B12 a call with no store step carries the PHY's frame";
    EXPECT_EQ(nvm_store_status()->steps, steps) << "B12 the yielding call leaves the store's step count unchanged";
    // the poll's end: each call owing no centisecond step takes the next frame, none of the save's steps
    for (unsigned k = 0; k < 32u && ctrl_plat.phy.stage != CTRL_PLAT_PHY_IDLE; ++k) {
        (void)ctrl_plat_phy_store_step(&ctrl_plat.phy, nvm_store_clock(nullptr) + CTRL_LOOP_SHARE_US);
    }
    ASSERT_EQ(ctrl_plat.phy.stage, CTRL_PLAT_PHY_IDLE) << "the poll ends";
    EXPECT_EQ(nvm_store_status()->steps, steps) << "B12 the yielding call leaves the store's step count unchanged";
    // no frame owed and no centisecond step owed: the save's extra step
    ASSERT_NE(nvm_store_status()->phase, NVM_P_IDLE) << "the save is still in flight";
    frames = peer.frames.size();
    (void)ctrl_plat_phy_store_step(&ctrl_plat.phy, nvm_store_clock(nullptr) + CTRL_LOOP_SHARE_US);
    EXPECT_EQ(nvm_store_status()->steps, steps + 1u) << "B12 a call with no frame owed takes the extra step";
    EXPECT_EQ(peer.frames.size(), frames) << "B12 a call with no frame owed takes the extra step";
    // then a store step owed with no room for it: the store's owed step alone keeps the client owing
    nvm_store_tick();
    EXPECT_TRUE(ctrl_plat_phy_store_step(&ctrl_plat.phy, nvm_store_clock(nullptr)))
        << "B12 the client owes a step while the store owes one";
}

TEST_F(Phy, L1ReadyLoopPublishesTheLink) {
    ASSERT_EQ(ctrl_plat_boot(&env), CTRL_PLAT_READY);
    run(kFirstPollMs);
    EXPECT_FALSE(peer.published.empty()) << "L1 the ready loop publishes the PHY's link";
    EXPECT_EQ(peer.word, kGigFull) << "L1 the ready loop publishes the PHY's link";
    const std::size_t pubs = peer.published.size();
    run(3u * kPollMs);
    EXPECT_GE(peer.published.size(), pubs + 2u) << "L1 a poll a period, each publishing the link";
    EXPECT_LE(peer.published.size(), pubs + 3u) << "L1 a poll a period, each publishing the link";
    EXPECT_TRUE(peer.fault.empty()) << peer.fault;
}

TEST_F(Phy, L2EveryEdgeIsCounted) {
    ASSERT_EQ(ctrl_plat_boot(&env), CTRL_PLAT_READY);
    run(kFirstPollMs);
    ASSERT_EQ(peer.word, kGigFull);
    // the word's reset, link down (#972), then the first poll's link up
    EXPECT_EQ(counters.down, 0u) << "L2 a PHY up at boot: the first poll's link up alone moves a counter";
    EXPECT_EQ(counters.up, 1u) << "L2 a PHY up at boot: the first poll's link up alone moves a counter";
    flap(3000u);
    run(kPollMs + 10u);
    EXPECT_EQ(counters.down, 1u) << "L2 a 3 s loss moves LINK_DOWN and LINK_UP by one each";
    EXPECT_EQ(counters.up, 2u) << "L2 a 3 s loss moves LINK_DOWN and LINK_UP by one each";
    peer.latched_down = true;
    run(kPollMs + 10u);
    EXPECT_EQ(counters.down, 2u) << "L2 a loss that recovered between two polls moves LINK_DOWN and LINK_UP by one each";
    EXPECT_EQ(counters.up, 3u) << "L2 a loss that recovered between two polls moves LINK_DOWN and LINK_UP by one each";
    run(2u * kPollMs);
    EXPECT_EQ(counters.up + counters.down, 5u) << "L2 a steady link moves neither";
}

// REGISTER_UNSOLICITED_NOTIFICATION (IEEE 1722.1-2021 7.4.37) from a controller, as the datapath delivers it
std::vector<std::uint8_t> registration(std::uint64_t mac, std::uint64_t entity) {
    std::vector<std::uint8_t> b(38, 0u);
    const auto put = [&b](std::size_t at, std::uint64_t v, unsigned n) {
        for (unsigned k = 0; k < n; ++k) b[at + k] = static_cast<std::uint8_t>(v >> (8u * (n - k - 1u)));
    };
    put(0, mac, 6);
    put(6, 0x020000000081ull, 6);
    put(12, 0x22f0u, 2);
    b[14] = 0xfbu;
    put(16, 12u, 2);
    put(18, entity, 8);
    put(26, 0x1020304050607080ull, 8);
    put(34, 0x1234u, 2);
    put(36, 0x0024u, 2);
    return b;
}

TEST_F(Phy, L3EachEdgeNotifiesTheCounters) {
    ASSERT_EQ(ctrl_plat_boot(&env), CTRL_PLAT_READY);
    run(kFirstPollMs);
    const auto reg = registration(ctrl_plat.config.entity->mac, ctrl_plat.config.entity->entity_id);
    ASSERT_TRUE(mbx_model_rx(&fabric, reg.data(), reg.size(), 0));
    run(20);
    notices.clear();
    const std::uint32_t up0 = counters.up, down0 = counters.down;
    flap(3000u);
    run(1500u);
    EXPECT_EQ(notices, (std::vector<std::pair<std::uint32_t, std::uint32_t>>{{up0, down0 + 1u}, {up0 + 1u, down0 + 1u}}))
        << "L3 each link edge sends one unsolicited GET_COUNTERS, LINK_DOWN then LINK_UP moved by one";
}

TEST_F(Phy, L4ReturnEndsTheCeaseWithinAPoll) {
    ASSERT_EQ(ctrl_plat_boot(&env), CTRL_PLAT_READY);
    run(kFirstPollMs);
    // #972: the port enable is down from reset, so the gPTP plane sends nothing before the PHY's link, and rises
    // as the first poll publishes it
    ASSERT_EQ(edges.size(), 1u) << "L4 the port enable is down from reset and rises with the first publication";
    EXPECT_TRUE(edges[0].second) << "L4 the port enable is down from reset and rises with the first publication";
    edges.clear();
    flap(3000u);
    const std::uint64_t back = nvm_fmodel_now_us();
    run(2u * kPollMs + 10u);
    ASSERT_EQ(edges.size(), 2u) << "L4 the port enable falls with the loss and rises with the return";
    EXPECT_FALSE(edges[0].second) << "L4 the port enable falls with the loss";
    EXPECT_TRUE(edges[1].second) << "L4 the port enable rises with the return";
    EXPECT_LE(edges[1].first - back, std::uint64_t{CTRL_PLAT_PHY_POLL_US} + 10000u)
        << "L4 the first poll after the link's return publishes it up: the gPTP plane's port enable rises within "
           "CTRL_PLAT_PHY_POLL_US of the return, ending its Pdelay_Req cease";
}

// A save in flight: its phases CAPTURE to VERIFY (nvm_store.h)
bool saving() {
    const auto phase = nvm_store_status()->phase;
    return phase >= NVM_P_CAPTURE && phase <= NVM_P_VERIFY;
}

TEST_F(Phy, L5ASaveKeepsThePollItsPeriod) {
    nvm_fmodel_times(500000, 100);   // the save's erase holds it in flight for 500 ms, four poll periods
    ASSERT_EQ(ctrl_plat_boot(&env), CTRL_PLAT_READY);
    run(kFirstPollMs);
    ASSERT_EQ(peer.word, kGigFull);
    edges.clear();   // the boot's edge, the first poll's link up (L4)
    const unsigned commits = nvm_store_status()->commits_ok;
    ASSERT_EQ(nvm_store_commit_now(), 1);
    run(20u);
    ASSERT_TRUE(saving()) << "the save is in flight";
    peer.link(false);
    const std::uint64_t lost = nvm_fmodel_now_us();
    run(kPollMs + 10u);
    ASSERT_EQ(edges.size(), 1u) << "L5 a loss during a save is published within one poll period";
    EXPECT_FALSE(edges[0].second) << "L5 a loss during a save is published within one poll period";
    EXPECT_LE(edges[0].first - lost, std::uint64_t{CTRL_PLAT_PHY_POLL_US} + 10000u)
        << "L5 a loss during a save is published within one poll period";
    peer.link(true);
    const std::uint64_t back = nvm_fmodel_now_us();
    run(kPollMs + 10u);
    ASSERT_EQ(edges.size(), 2u) << "L5 a return during a save is published within one poll period";
    EXPECT_TRUE(edges[1].second) << "L5 a return during a save is published within one poll period";
    EXPECT_LE(edges[1].first - back, std::uint64_t{CTRL_PLAT_PHY_POLL_US} + 10000u)
        << "L5 a return during a save is published within one poll period";
    EXPECT_TRUE(saving()) << "L5 the save spans both publications";
    for (unsigned ms = 0; ms < 3000u && nvm_store_status()->commits_ok == commits; ++ms) run(1u);
    EXPECT_EQ(nvm_store_status()->commits_ok, commits + 1u) << "L5 the save completes";
    EXPECT_TRUE(peer.fault.empty()) << peer.fault;
}

TEST_F(Phy, L6AProbeThatAlwaysMissesLeavesTheSaveItsWorstCase) {
    peer.acknowledge = false;   // no PHY answers: each probe misses, and the next is owed at once
    ASSERT_EQ(ctrl_plat_boot(&env), CTRL_PLAT_READY);
    run(kFirstPollMs);
    ASSERT_EQ(peer.word, 0u) << "an absent PHY is published link down";
    const unsigned commits = nvm_store_status()->commits_ok;
    const std::uint32_t steps = nvm_store_status()->steps;
    const std::size_t frames = peer.frames.size();
    const std::uint64_t from = nvm_fmodel_now_us();
    ASSERT_EQ(nvm_store_commit_now(), 1);
    for (unsigned ms = 0; ms < 60000u && nvm_store_status()->commits_ok == commits; ++ms) run(1u);
    ASSERT_EQ(nvm_store_status()->commits_ok, commits + 1u) << "L6 the save is durable while every probe misses";
    const std::uint64_t took = nvm_fmodel_now_us() - from;
    const std::uint32_t taken = nvm_store_status()->steps - steps;
    EXPECT_LE(took, std::uint64_t{taken} * (CTRL_LOOP_STEP_AGE + 1u) * 10000u)
        << "L6 the save is durable within its stated worst case, CTRL_LOOP_STEP_AGE + 1 centiseconds a step "
           "(nvm_store.h)";
    EXPECT_GT(peer.frames.size(), frames + took / 10000u) << "L6 the probe takes the calls the store's steps leave";
}

TEST_F(Phy, L7SrpAdmitsAtThePublishedRate) {
    constexpr ctrl_plat_phy_bus kPhyBus100 = {0xf0002004u, 0xf0002008u, 0xf000201cu, 1u};
    env.phy = kPhyBus100;
    peer.negotiates = true;
    peer.restart_drops = true;
    ASSERT_EQ(ctrl_plat_boot(&env), CTRL_PLAT_READY);
    run(kFirstPollMs + 2u * kPollMs);
    ASSERT_EQ(peer.word, kGigFull);
    EXPECT_EQ(ctrl_plat.srp.config.link_rate_bps, env.link_rate_bps) << "L7 1000BASE-T: the configuration's rate";
    // the partner drops 1000BASE-T: 100BASE-TX full duplex
    peer.regs[10] = 0x0000u;
    peer.negotiate();
    peer.latched_down = true;
    run(3u * kPollMs);
    ASSERT_EQ(peer.word, 11u) << "the poll publishes 100BASE-TX full duplex";
    EXPECT_EQ(ctrl_plat.srp.config.link_rate_bps, 100000000u) << "L7 100BASE-TX: 100 Mb/s";
    peer.link(false);
    run(2u * kPollMs);
    EXPECT_EQ(ctrl_plat.srp.config.link_rate_bps, 100000000u) << "L7 a link down keeps the last rate";
    peer.regs[10] = 0x0800u;
    peer.negotiate();
    peer.latched_down = true;
    run(3u * kPollMs);
    ASSERT_EQ(peer.word, kGigFull);
    EXPECT_EQ(ctrl_plat.srp.config.link_rate_bps, env.link_rate_bps) << "L7 back at 1000BASE-T";
    EXPECT_TRUE(peer.fault.empty()) << peer.fault;
}

// `digits` lower-case hex digits of `value`, as ctrl_plat_console_hex prints them
std::string hex(std::uint32_t value, int digits) {
    char text[9];
    std::snprintf(text, sizeof text, "%0*x", digits, static_cast<unsigned>(value));
    return text;
}

TEST_F(Phy, L8TheReadoutPrintsThePollsStateAndTheRegistersInOrder) {
    ASSERT_EQ(ctrl_plat_boot(&env), CTRL_PLAT_READY);
    run(kFirstPollMs);
    ASSERT_EQ(peer.word, kGigFull);
    peer.nak = 27u;   // a vendor register the PHY does not acknowledge
    const std::uint32_t dumps = ctrl_plat.phy.dumps;
    bus().tx.clear();
    bus().type("milan_phy\r");
    run(20u);
    ASSERT_EQ(ctrl_plat.phy.dumps, dumps + 1u) << "L8 milan_phy takes one dump";
    const ctrl_plat_phy& p = ctrl_plat.phy;
    const std::string state = "PHY AT=00 FOUND=1 ADV=00 RENEG=" + hex(p.renegotiations, 4) + " MSF=" +
                              hex(p.ms_faults, 2) + " MP=" + hex(p.multiport, 2) + " LINK=0000000d US=" +
                              hex(p.dumped_at, 8) + " WHY=UP\r\n";
    const auto& r = peer.regs;
    const auto field = [this](unsigned n) { return "R" + hex(n, 2) + "=" + hex(peer.read_register(n), 4); };
    const std::string first = field(0) + " " + field(1) + " " + field(2) + " " + field(3) + " " + field(4) + " " +
                              field(5) + " " + field(6) + " " + field(9) + " " + field(10) + "\r\n";
    const std::string second = field(15) + " " + field(16) + " " + field(17) + " " + field(19) + " " + field(24) +
                               " R1b=---- " + field(31) + "\r\n";
    EXPECT_EQ(bus().tx, state + first + second)
        << "L8 the poll's state, then the registers as the PHY holds them, BMSR after BMCR, GSTAT ending the first "
           "line, and a register the PHY did not acknowledge as ----";
    // what the readout shows, by each register's meaning (IEEE 802.3 22.2.4): the readout is the PHY's own view
    EXPECT_NE(r[0] & 0x1000u, 0u) << "L8 R00 bit 12: auto-negotiation enabled (22.2.4.1.4)";
    EXPECT_EQ(r[1] & 0x0024u, 0x0024u) << "L8 R01 bits 2 and 5: link up, auto-negotiation complete (22.2.4.2)";
    EXPECT_EQ(r[4] & 0x001fu, 0x0001u) << "L8 R04's selector: IEEE 802.3 (28.2.1.2.1)";
    EXPECT_NE(r[9] & 0x0200u, 0u) << "L8 R09 bit 9: 1000BASE-T full duplex advertised (40.5.1.1)";
    const uint32_t refused = ctrl_plat.console.refused;
    const uint32_t commands = ctrl_plat.console.commands;
    EXPECT_EQ(ask("milan_phy x\r", 40u), "?\r\n") << "L8 a longer line is refused";
    EXPECT_EQ(ctrl_plat.phy.dumps, dumps + 1u) << "L8 and takes no dump";
    EXPECT_EQ(ctrl_plat.console.refused, refused + 1u) << "L8 it is counted as a refusal";
    EXPECT_EQ(ctrl_plat.console.commands, commands) << "L8 and not as a command";
    EXPECT_TRUE(peer.fault.empty()) << peer.fault;
}

TEST_F(Phy, L9TheReadoutAnswersAtOnceWithNoPhyFound) {
    peer.acknowledge = false;   // no PHY answers PHYID1 at any address: every call owes a probe (L6)
    ASSERT_EQ(ctrl_plat_boot(&env), CTRL_PLAT_READY);
    run(kFirstPollMs);
    ASSERT_FALSE(ctrl_plat.phy.found) << "no PHY found";
    bus().tx.clear();
    bus().type("milan_phy\rmilan_gettime\r");
    run(20u);
    const std::string out = bus().tx;
    EXPECT_EQ(out.find("PHY AT="), 0u) << "L9 with no PHY found the readout answers at once";
    EXPECT_NE(out.find(" FOUND=0 "), std::string::npos) << "L9 FOUND=0, no PHY answered PHYID1 (22.2.4.3.1)";
    EXPECT_NE(out.find(" WHY=NOPHY\r\n"), std::string::npos) << "L9 and the reason is NOPHY";
    EXPECT_EQ(out.find("R00="), std::string::npos) << "L9 no register is read with no PHY to read";
    EXPECT_NE(out.find("TAI_NS="), std::string::npos) << "L9 the console then serves the next line";
    EXPECT_TRUE(peer.fault.empty()) << peer.fault;
}

// The MRPDUs the mailbox sent on interface 0, the polled PHY's, from frame `k` on: MSRP (EtherType 0x22EA) and MVRP
// (0x88F5), IEEE 802.1Q-2018 Table 10-2
unsigned mrpdus(const mbx_model& fabric, std::uint32_t k) {
    unsigned n = 0;
    for (; k < fabric.tx_sent; ++k) {
        const mbx_model_tx* f = mbx_model_tx_frame(&fabric, k);
        if (f == nullptr || f->interface != 0u || f->len < 14u) continue;
        const unsigned type = unsigned(f->bytes[12]) << 8 | f->bytes[13];
        n += type == 0x22eau || type == 0x88f5u;
    }
    return n;
}

// A Listener Ready for source 0's stream from the link partner (IEEE 802.1Q-2018 35.2.2.8: attribute type 3, the
// StreamID, JoinIn with the Ready four-packed event), as srp_fixture.hpp builds it
std::vector<std::uint8_t> listener_ready(const struct ctrl_plat& p) {
    const std::uint8_t* id = p.sources[0][0].value.stream_id.bytes;
    std::vector<std::uint8_t> f(14 + 1 + 4 + 2 + 8 + 1 + 1 + 2 + 2);
    const std::uint8_t head[14] = {0x01, 0x80, 0xc2, 0x00, 0x00, 0x0e, 0x02, 0x03, 0x04, 0x01, 0x02, 0x03, 0x22, 0xea};
    std::memcpy(f.data(), head, sizeof head);
    std::uint8_t* m = f.data() + 14;
    m[1] = 3u;                      // Listener
    m[2] = 8u;                      // its FirstValue, the StreamID
    m[4] = 2u + 8u + 1u + 1u + 2u;  // the vector attribute's length
    m[6] = 1u;                      // one value
    std::memcpy(m + 7, id, 8);
    m[15] = 1u * 36u;               // JoinIn
    m[16] = 2u * 64u;               // Ready
    return f;
}

TEST_F(Phy, L10NoLinkBelow100MbsCarriesAReservation) {
    // THE RATE FLOOR (#1135; ctrl_plat_phy.h): a PHY that holds a 10 Mb/s link (a 10/100 PHY negotiating 10BASE-T
    // with its register 4 writes dropped, or with every restart of its new advertisement lost, so its pages resolve
    // 100BASE-TX full duplex while PHYSR reads the 10 Mb/s link in force (THE RESOLUTION), or forced to 10 Mb/s
    // full duplex with its register 0 writes dropped; the gigabit PHY forced so) never has it published: the
    // datapath's effective link (L2) stays down, so the gPTP port stays disabled (L4) and the mailbox's LINK level
    // down, SRP sends no MRPDU, declaring nothing, and a partner's Listener Ready sets no licence, so no class A
    // frame passes the policer. The same 10/100 PHY negotiating 100BASE-TX full duplex is the control: its link
    // rises and SRP declares; so does the one whose first restart alone was lost, once the restart the mismatch owes
    // negotiates 100 Mb/s, never before. Each runs the peer at the rate it names; an MII PHY has no gigabit
    // registers.
    struct Case {
        const char* name;
        std::uint16_t bmsr;
        std::uint16_t bmcr;
        std::uint16_t anar;      // register 4 as negotiated before the boot
        std::uint16_t partner;
        unsigned dropped;
        unsigned lost;           // the restart writes the PHY loses
        bool negotiates;
        unsigned speed;          // the negotiated link at the end, Mb/s (0: forced, none negotiated)
    };
    const Case cases[] = {
        {"10BASE-T negotiated", 0x002cu, 0x1000u, 0x01e1u, 0x0061u, 4u, 0u, true, 10u},
        {"10BASE-T negotiated, every restart lost", 0x002cu, 0x1000u, 0x0041u, 0x01e1u, 32u, 1000u, true, 10u},
        {"10BASE-T negotiated, its first restart lost", 0x002cu, 0x1000u, 0x0041u, 0x01e1u, 32u, 1u, true, 100u},
        {"10 Mb/s forced", 0x002cu, 0x0100u, 0x01e1u, 0x01e1u, 0u, 0u, false, 0u},
        {"the gigabit PHY forced to 10 Mb/s", 0x0124u, 0x0100u, 0x01e1u, 0x01e1u, 0u, 0u, false, 0u},
        {"100BASE-TX full duplex (the control)", 0x002cu, 0x1000u, 0x01e1u, 0x01e1u, 32u, 0u, true, 100u}};
    for (const Case& c : cases) {
        if (&c != cases) {
            TearDown();
            SetUp();
        }
        peer.regs[1] = c.bmsr;
        if ((c.bmsr & 0x0100u) == 0u) {
            peer.regs[9] = 0u;
            peer.regs[10] = 0u;
            peer.regs[15] = 0u;
        }
        peer.regs[0] = c.bmcr;
        peer.regs[4] = c.anar;
        peer.regs[5] = c.partner;
        peer.ignored = c.dropped;
        peer.negotiates = c.negotiates;
        if (c.negotiates) peer.negotiate();
        peer.drop_restarts = c.lost;
        ASSERT_EQ(ctrl_plat_boot(&env), CTRL_PLAT_READY) << c.name;
        const std::uint32_t from = fabric.tx_sent;
        // 5 s: on a link that is up, MAAP's probes have claimed the sources' addresses (IEEE 1722-2016 B.3.3) and SRP
        // declares their Talkers
        run(5000u);
        const std::vector<std::uint8_t> ready = listener_ready(ctrl_plat);
        ASSERT_TRUE(mbx_model_rx(&fabric, ready.data(), ready.size(), 0)) << c.name;
        bool licensed = false;
        for (unsigned k = 0; k < 8u * kPollMs; ++k) {
            run(1u);
            licensed = licensed || ctrl_plat.licences[0] != 0u;
        }
        EXPECT_EQ(peer.active_speed, c.speed) << "L10 " << c.name << ": the link the peer negotiated";
        if (c.speed < 100u) {
            unsigned up = 0;
            for (const phy_peer::Publication& p : peer.published) up += p.word & 1u;
            EXPECT_EQ(up, 0u) << "L10 " << c.name << ": a 10 Mb/s link is never published up";
            EXPECT_TRUE(edges.empty()) << "L10 " << c.name << ": the effective link never rises";
            EXPECT_EQ(mrpdus(fabric, from), 0u) << "L10 " << c.name << ": SRP sends no MRPDU, no reservation";
            EXPECT_FALSE(licensed) << "L10 " << c.name << ": a Listener Ready sets no licence, so no class A";
        } else {
            for (const phy_peer::Publication& p : peer.published) {
                EXPECT_TRUE((p.word & 1u) == 0u || p.active == 100u) << "L10 " << c.name << ": up only at 100 Mb/s";
            }
            EXPECT_EQ(peer.word, 11u) << "L10 " << c.name << ": publishes 100BASE-TX full duplex";
            EXPECT_FALSE(edges.empty()) << "L10 " << c.name << ": the effective link rises";
            EXPECT_NE(mrpdus(fabric, from), 0u) << "L10 " << c.name << ": SRP declares";
            EXPECT_TRUE(licensed) << "L10 " << c.name << ": a Listener Ready sets the licence";
        }
        EXPECT_TRUE(peer.fault.empty()) << c.name << ": " << peer.fault;
    }
}

TEST_F(Boot, B28WithoutAPhyTheReadoutIsNone) {
    ASSERT_EQ(ctrl_plat_boot(&env), CTRL_PLAT_READY);
    steps(200);   // the boot's banner and ready line leave the ring first
    EXPECT_EQ(ask("milan_phy\r"), "PHY=none\r\n") << "B28 an unarmed poll answers PHY=none";
}

}  // namespace
