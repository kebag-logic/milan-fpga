/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 *
 * P12 NxN integration harness: milan_datapath at N_STREAMS=4, CSR 0x800
 * window -> REAL engines end-to-end (docs/fpga/FPGA_DESIGN.md section 2):
 *
 *   1. provision listener streams 1..2 THROUGH the window (SID/FMT staged,
 *      CTRL commit -> LCTX CFG words + stream-table entry + route field),
 *      readback of the CFG words through the engine-arbitrated LCTX port B
 *      (the monitor context RAM, not a CSR shadow);
 *   2. feed tagged AAF frames of both streams + an unknown sid on the MAC
 *      RX AXIS: classification tuser rides parser -> monitor -> depkt ->
 *      route; both streams reach isolated PCMRX counters while only a
 *      RENDER-selected stream reaches the fabric render clone;
 *   3. read ISOLATED per-stream counters back through the window with SNAP
 *      (Table 7-157 block from the live LCTX; stream 0 legacy aliases and
 *      idx 3 stay zero); a seq-gap on stream 1 moves ONLY stream 1;
 *   4. talker side: TCTX CFG words written and read back through the live
 *      KL_aaf_packetizer window port.
 *
 * P12 follow-up gates (render selection + talker t>0 arming):
 *   5. route ABI {bit1 RENDER, bit0 reserved}: the reserved bit is
 *      masked from storage/readback, RENDER reaches the fabric clone, and
 *      NULL suppresses it (render truth = the datapath render-tap valid,
 *      a verilator-public probe - the flat CSRs expose no per-stream tap);
 *   6. talker t>0 arming composition (aaf_stream_en_w, verilator-public;
 *      2026-07-26 mirrored contract): t1 arms via the window TCTX CTRL[0]
 *      commit; the composition mirrors t0 TERM BY TERM - per-stream ACMP
 *      talker_active (N-context responder), cfg_aaf_bypass as the escape
 *      hatch for EVERY stream, per-stream lwSRP gate with the engine-off
 *      escape, and the engine-wide MAAP term (one claim engine, block of
 *      N addresses, stream j = base+j); window CTRL[0]=0 disarms t1.
 *      t>0 wire emission needs a sample source for its slots: the chmap
 *      capture crossbar (0x900/CMAP) feeds any of the 32 pair slots; the
 *      PHYSICAL I2S front-end alone still emits slot 0 only - frame-level
 *      TCTX-identity emission + per-slot gate drop are proven in
 *      tb/verilator/aaf sim_main_nx [I2T]/[I2T4].
 *      KL_aaf_packetizer window port;
 *   5. N-sink ACMP round: a CONNECT_RX bind of listener context 2 (a
 *      window stream's record-only explicit-sid context) reads back
 *      END-TO-END through the window's ACMP table master (SID/DMAC live,
 *      STATE via SNAP); unbound idx 3 and ctx 0 stay honest zero.
 */

#include "../../common/verilator_harness.hpp"
#include "Vmilan_datapath.h"
#include "Vmilan_datapath___024root.h"
#include "verilated.h"
#include <cstdio>
#include <cstdint>
#include <cstring>
#include <cstdlib>
#include <algorithm>
#include <array>
#include <deque>
#include <filesystem>
#include <functional>
#include <string>
#include <vector>
#include <map>
#include <set>
#include <unistd.h>
#include <cstdio>
#ifdef DIVERGENT_TB
#include "divergent_expect.h"   // generated: the two per-row declared bases
#endif

// Stream count the C++ side walks. Paired with the RTL -GN_STREAMS by the
// Makefile: the default obj_nxn build is N=4; the obj_nxn8 build passes
// -GN_STREAMS=8 AND -DNSTREAMS_TB=8 so the sweep below walks idx 3..7 (the
// AX 8x8 target - the top half of the index space only exists at N=8).
#ifndef NSTREAMS_TB
#define NSTREAMS_TB 4
#endif
//! The stream count above, typed. The macro stays because the Makefile
//! overrides it and the `#if` arms below read it; every C++ use goes
//! through this (ES.31, Enum.1).
constexpr int kNstreamsTb = NSTREAMS_TB;
//! #584: the AX7101 8x8 leg, whose STREAM_PORT_INPUTs own ONE cluster each
#ifdef AX8X8_TB
constexpr bool kAx8x8 = true;
#else
constexpr bool kAx8x8 = false;
#endif

//! AXI4-Lite handshake guard: cycles a single beat may wait before the BFM
//! gives up rather than hanging the leg.
constexpr int kAxiGuardCycles = 4096;


namespace {

//! The whole NxN integration leg: the model, its descriptor and response
//! memory faces, the AXI and MAC BFMs, the AECP/ACMP wire helpers and every
//! graded section, in one scope rather than at file scope (I.2).
class NxnDatapathHarness {
 public:
    int run();
#ifdef STREAM_COUNTERS_TB
#include "stream_counters.hpp"
#endif

 private:
    Vmilan_datapath* dut;
    long checks = 0;
    long fails = 0;
    void ck(const char* what, unsigned long got, unsigned long exp) {
        checks++;
        if (got != exp) {
            fails++;
            printf("  [FAIL] %-46s got=0x%lx exp=0x%lx\n", what, got, exp);
        } else {
            printf("  [ok]   %-46s = 0x%lx\n", what, got);
        }
    }

    //! Milan Table 5.1 GPTP_GM_CHANGED, read where it is counted.  The
    //! ownerless-mode test reads the counter itself so a zero delta proves that
    //! inert publication writes did not create a hidden grandmaster event.
    unsigned long gm_changed_ctr() {
        return dut->rootp->milan_datapath__DOT__ctr_gmchg_r;
    }

    // ---- AECP RESPONSE MEMORY model -------------------------------------------
    // PORTED VERBATIM IN SHAPE from tb/verilator/pp_shadow, which is the proven
    // one. Two hand-rolled attempts failed here before I copied it, and the reason
    // is one line: wr_ready must go LOW while a commit is pending, so wr_done can
    // never coincide with the wr_ready that accepted the write. That is the only
    // shape KL_aecp_resp_buf's flush arm accepts - it sets wbusy_r on the ready and
    // only THEN looks for the done. Get it wrong and the write never completes,
    // the watchdog fires, and every AECP answer degrades to ENTITY_MISBEHAVING(10)
    // - which looks like an RTL defect and is not.
    //
    // The response buffer is NOT optional the way the descriptor image is: every
    // AECP answer is assembled in it. This leg's deliberate omission is the
    // DESCRIPTOR image (see the [AECP] banner below); the response path is backed.
    static constexpr uint32_t RESP_BASE  = 0x20100000u;   // PP_RESP_BASE_P default
    static constexpr uint32_t RESP_BYTES = 592u;          // 16 + PP_DESC_LINE_BYTES_P

    uint8_t  rmem[RESP_BYTES];
    // A memory that NEVER ACKS is a distinct failure from a memory that answers an
    // error, and until 2026-08-13 nothing in this tree drove it: the SoC-side
    // bridge left its bus states only on `ack`, so one unanswered access parked it
    // there for good - with `cyc`/`stb` held, which the shared-memory arbiter reads as an
    // outstanding transaction and stops re-arbitrating on, taking every other
    // master with it. On the board that showed up as descriptor-store fault 8
    // (FAULT_TIMEOUT), response-buffer fault 1 (FAULT_WTMO) and every AECP command
    // answered ENTITY_MISBEHAVING. Held low, these four inputs ARE that bridge:
    // section [AECP-WTMO] below drives them so the seam is graded, not assumed.
    bool     rm_answering = true;
    bool     rm_busy  = false;                 // read burst in flight
    uint32_t rm_cur   = 0;
    int      rm_left  = 0;
    bool     rm_wpend = false;                 // accepted, commits next edge
    uint32_t rm_waddr = 0;
    uint64_t rm_wdata = 0;
    uint32_t rm_wstrb = 0;

    uint64_t rmem_beat(uint32_t byte_addr) {
        uint64_t v = 0;
        for (int i = 0; i < 8; i++) {                 // big-endian: byte n at [63-8n-:8]
            const uint32_t off = byte_addr - RESP_BASE + static_cast<uint32_t>(i);
            v = (v << 8) | static_cast<uint64_t>((off < RESP_BYTES) ? rmem[off] : 0);
        }
        return v;
    }

    void rmem_drive() {
        if (!rm_answering) {                           // the wedged-bridge arm
            dut->i_resp_mem_req_ready = 0;
            dut->i_resp_mem_rsp_valid = 0;
            dut->i_resp_mem_rsp_data  = 0;
            dut->i_resp_mem_rsp_last  = 0;
            dut->i_resp_mem_rsp_err   = 0;
            dut->i_resp_mem_wr_ready  = 0;
            dut->i_resp_mem_wr_done   = 0;
            dut->i_resp_mem_wr_err    = 0;
            return;
        }
        dut->i_resp_mem_req_ready = rm_busy ? 0 : 1;
        dut->i_resp_mem_rsp_valid = rm_busy ? 1 : 0;
        dut->i_resp_mem_rsp_data  = rm_busy ? rmem_beat(rm_cur) : 0;
        dut->i_resp_mem_rsp_last  = (rm_busy && rm_left == 1) ? 1 : 0;
        dut->i_resp_mem_rsp_err   = 0;
        dut->i_resp_mem_wr_ready  = rm_wpend ? 0 : 1;   // low while a commit is owed
        dut->i_resp_mem_wr_done   = rm_wpend ? 1 : 0;
        dut->i_resp_mem_wr_err    = 0;
    }

    void rmem_edge() {
        if (!dut->axis_resetn) {                       // see nmem_edge
            rm_busy = rm_wpend = false;
            rm_left = 0;
            return;
        }
        if (!rm_answering) return;                     // accepts nothing either
        if (!rm_busy) {
            if (dut->o_resp_mem_req_valid && dut->i_resp_mem_req_ready) {
                rm_cur  = dut->o_resp_mem_req_addr;
                rm_left = static_cast<int>(dut->o_resp_mem_req_beats);
                rm_busy = (rm_left > 0);
            }
        } else if (dut->o_resp_mem_rsp_ready) {         // real backpressure
            rm_cur += 8;
            if (--rm_left <= 0) rm_busy = false;
        }
        if (rm_wpend) {
            for (int i = 0; i < 8; i++) {
                if (rm_wstrb & (1u << i)) {             // zero-strobe byte untouched
                    const uint32_t k = rm_waddr - RESP_BASE + static_cast<uint32_t>(i);
                    if (k < RESP_BYTES) rmem[k] = static_cast<uint8_t>(rm_wdata >> (56 - 8 * i));
                }
            }
            rm_wpend = false;
        } else if (dut->o_resp_mem_wr_valid && dut->i_resp_mem_wr_ready) {
            rm_waddr = dut->o_resp_mem_wr_addr;
            rm_wdata = dut->o_resp_mem_wr_data;
            rm_wstrb = dut->o_resp_mem_wr_strb;
            rm_wpend = true;
        }
    }

    // ---- SAVED-STATE WINDOW: KL_nvm_backend's memory face ---------------------
    // The record area of a KLJ2 window, served the way the response memory
    // above is served (the same handshake, which the backend's face shares by
    // contract). It answers only once a section loads a window
    // (load_the_saved_state_window below); until then the four ready/valid
    // inputs stay low, which the backend reads as "no memory to offer", so a
    // leg that configures no image sees exactly what it always saw.
    static constexpr uint32_t NVM_AREA_BASE = 0x20200028u;  // window + 40-byte header
    std::vector<uint8_t> nmem;                 // the record area, byte for byte
    bool     nm_answering = false;
    bool     nm_busy  = false;
    uint32_t nm_cur   = 0;
    int      nm_left  = 0;
    bool     nm_wpend = false;
    uint32_t nm_waddr = 0;
    uint64_t nm_wdata = 0;
    uint32_t nm_wstrb = 0;
    //! #637: the window's control tuple as the last load wrote it, so a
    //! planted power cycle can load the RETAINED bytes again, and a read
    //! error planted on the bursts that start in [nm_err_lo, nm_err_hi)
    std::vector<std::pair<uint32_t, uint32_t> > nm_tables;
    uint32_t nm_img_len = 0;
    uint32_t nm_err_lo = 0;
    uint32_t nm_err_hi = 0;
    //! ...a memory that never answers the bursts starting in [nm_silent_lo,
    //! nm_silent_hi), a write error on every lane write in [nm_werr_lo,
    //! nm_werr_hi), and the cycles at which the lane write holding byte
    //! nm_watch_addr was accepted (each record WRITE's first byte)
    uint32_t nm_silent_lo = 0;
    uint32_t nm_silent_hi = 0;
    uint32_t nm_werr_lo = 0;
    uint32_t nm_werr_hi = 0;
    uint32_t nm_watch_addr = 0xFFFFFFFFu;
    std::vector<long> nm_watch_hits;
    long nm_cycle = 0;
    //! ...and a slow memory: a lane write in [nm_wslow_lo, nm_wslow_hi)
    //! commits nm_wslow_cyc clocks after it is accepted
    uint32_t nm_wslow_lo = 0;
    uint32_t nm_wslow_hi = 0;
    long nm_wslow_cyc = 0;
    long nm_wwait = 0;
    //! ...and slow reads: a burst starting in [nm_rslow_lo, nm_rslow_hi)
    //! answers nm_rslow_cyc clocks after it is accepted
    uint32_t nm_rslow_lo = 0;
    uint32_t nm_rslow_hi = 0;
    long nm_rslow_cyc = 0;
    long nm_rwait = 0;
    //! ...and a held byte: the lane write that carries byte nm_whold_addr
    //! does not commit until the bench sets nm_wwait to 0
    uint32_t nm_whold_addr = 0xFFFFFFFFu;
    static constexpr long kHoldForever = 1L << 40;
    //! ...and a count of the lane writes accepted in [nm_wcount_lo, nm_wcount_hi)
    uint32_t nm_wcount_lo = 0;
    uint32_t nm_wcount_hi = 0;
    long nm_wcount = 0;

    uint64_t nmem_beat(uint32_t byte_addr) {
        uint64_t v = 0;
        for (int i = 0; i < 8; i++) {                 // big-endian: byte n at [63-8n-:8]
            const uint32_t off = byte_addr - NVM_AREA_BASE + static_cast<uint32_t>(i);
            v = (v << 8) | static_cast<uint64_t>((off < nmem.size()) ? nmem[off] : 0xFF);
        }
        return v;
    }

    void nmem_drive() {
        if (!nm_answering) return;
        dut->i_nvm_mem_req_ready = nm_busy ? 0 : 1;
        const bool silent = nm_busy && nm_cur >= nm_silent_lo && nm_cur < nm_silent_hi;
        dut->i_nvm_mem_rsp_valid = (nm_busy && !silent && nm_rwait == 0) ? 1 : 0;
        dut->i_nvm_mem_rsp_data  = nm_busy ? nmem_beat(nm_cur) : 0;
        dut->i_nvm_mem_rsp_last  = (nm_busy && nm_left == 1) ? 1 : 0;
        dut->i_nvm_mem_rsp_err   = (nm_busy && nm_cur >= nm_err_lo
                                    && nm_cur < nm_err_hi) ? 1 : 0;
        dut->i_nvm_mem_wr_ready  = nm_wpend ? 0 : 1;   // low while a commit is owed
        dut->i_nvm_mem_wr_done   = (nm_wpend && nm_wwait == 0) ? 1 : 0;
        //! a failing write answers when it commits, so a held lane holds its error too
        dut->i_nvm_mem_wr_err    = (nm_wpend && nm_wwait == 0 && nm_waddr >= nm_werr_lo
                                    && nm_waddr < nm_werr_hi) ? 1 : 0;
    }

    //! The three memories drop what they owe on every clock of the datapath's
    //! reset and take nothing on it: their requester is gone, and a request
    //! still up on the reset's first clock would otherwise be taken and its
    //! beat owed for good (#1164). The bytes written stay.
    void nmem_edge() {
        nm_cycle++;
        if (!dut->axis_resetn) {
            nm_busy = nm_wpend = false;
            nm_left = 0;
            nm_wwait = nm_rwait = 0;
            return;
        }
        if (!nm_answering) return;
        if (!nm_busy) {
            if (dut->o_nvm_mem_req_valid && dut->i_nvm_mem_req_ready) {
                nm_cur  = dut->o_nvm_mem_req_addr;
                nm_left = static_cast<int>(dut->o_nvm_mem_req_beats);
                nm_busy = (nm_left > 0);
                nm_rwait = (nm_cur >= nm_rslow_lo && nm_cur < nm_rslow_hi)
                           ? nm_rslow_cyc : 0;
            }
        } else if (nm_rwait > 0) {
            nm_rwait--;
        } else if (dut->o_nvm_mem_rsp_ready && !(nm_cur >= nm_silent_lo
                                                 && nm_cur < nm_silent_hi)) {
            nm_cur += 8;                                // real backpressure
            if (--nm_left <= 0) nm_busy = false;
        }
        if (nm_wpend && nm_wwait > 0) {
            nm_wwait--;
        } else if (nm_wpend) {
            for (int i = 0; i < 8; i++) {
                if (nm_wstrb & (1u << i)) {             // zero-strobe byte untouched
                    const uint32_t k = nm_waddr - NVM_AREA_BASE + static_cast<uint32_t>(i);
                    if (k < nmem.size()) nmem[k] = static_cast<uint8_t>(nm_wdata >> (56 - 8 * i));
                }
            }
            nm_wpend = false;
        } else if (dut->o_nvm_mem_wr_valid && dut->i_nvm_mem_wr_ready) {
            nm_waddr = dut->o_nvm_mem_wr_addr;
            nm_wdata = dut->o_nvm_mem_wr_data;
            nm_wstrb = dut->o_nvm_mem_wr_strb;
            nm_wpend = true;
            nm_wwait = (nm_waddr >= nm_wslow_lo && nm_waddr < nm_wslow_hi)
                       ? nm_wslow_cyc : 0;
            if (nm_waddr == (nm_whold_addr & ~7u) && ((nm_wstrb >> (nm_whold_addr & 7u)) & 1u))
                nm_wwait = kHoldForever;
            if (nm_waddr == (nm_watch_addr & ~7u)
                && ((nm_wstrb >> (nm_watch_addr & 7u)) & 1u))
                nm_watch_hits.push_back(nm_cycle);
            if (nm_waddr >= nm_wcount_lo && nm_waddr < nm_wcount_hi) nm_wcount++;
        }
    }

    // ---- AEM DESCRIPTOR MEMORY: THE MEMORY THAT WORKS --------------------------
    // The nine desc_mem ports are the entity model's supply. Every AECP check
    // written before [AECP-IMG] drove them DEAD, and that was the whole of the
    // coverage: a bridge that never transacts and a harness that offers no memory
    // produce the SAME waveform, so a plane that could not fetch a single beat
    // passed every gate. On 2026-08-13 that is what silicon shipped - img_valid 0,
    // descriptor-store fault 8 (FAULT_TIMEOUT), dbg_lane_wr parked at 2 - and no
    // desk test in this tree could go red.
    //
    // So this model ANSWERS, and it answers the way main memory does rather than
    // the way a testbench does:
    //
    //   * ONE outstanding burst, beats IN ORDER, `last` on the final one, and
    //     o_desc_mem_rsp_ready honoured as REAL backpressure even though
    //     KL_aecp_desc_store ties it 1 - a model that ignored it would hide the
    //     day the store stops always sinking;
    //   * the FIRST beat of every burst is DESC_MISS_CYC clocks late. A
    //     zero-latency memory is the one shape that cannot exist behind a bus,
    //     and it is precisely the shape that hides handshake defects: req_ready
    //     and rsp_valid in the same cycle never separate "accepted" from
    //     "answered";
    //   * rsp_valid DROPS mid-burst. The contract orders the beats, it does not
    //     promise them gapless, so a consumer that assumed gapless would only
    //     ever fail against a memory that is not.
    static constexpr uint32_t DESC_BASE = 0x20000000u;   // PP_DESC_BASE_P default

    // MEASURED, not invented. The reference SoC's miss to main memory is about
    // 1,424 ns and milan_dp elaborates the processor at MILAN_CLK_FREQ_HZ =
    // 100 MHz, so a miss is 142 clocks. The store's own no-progress watchdog is
    // DESC_MEM_TMO_CYC_P = 4,096 clocks, which is the constraint that keeps this
    // a realistic memory instead of a disguised timeout test.
    static constexpr int DESC_MISS_CYC  = 142;
    static constexpr int DESC_GAP_EVERY = 4;    // beats between one-clock bubbles

    std::vector<uint8_t> desc_img;   // the AEMI image, byte for byte
    // what the wire MUST carry, keyed (type << 16) | index - see aemi_load()
    std::map<uint32_t, std::vector<uint8_t> > desc_want;
    struct NameWant {
        uint16_t type;
        uint16_t index;
        uint16_t name_index;
        std::vector<uint8_t> bytes;
    };
    std::vector<NameWant> name_want;

    // Boot the processor with the image matching this elaborated entity shape.
    // The descriptor store validates and caches its index at startup, just like
    // the board, so replacing only the backing bytes later is not a valid image
    // change and cannot prove the declared NxN descriptor set.
    #if NSTREAMS_TB == 8
    static constexpr char AEMI_CFG_C[] = "endstation_ax7101_8x8";
    #elif NSTREAMS_TB == 4
    static constexpr char AEMI_CFG_C[] = "endstation_arty_4x4";
    #else
    static constexpr char AEMI_CFG_C[] = "endstation_ax7101_1x1_tdm8";
    #endif

    bool     dm_answering = false;   // [AECP]/[AECP-WTMO] need it OFF
    bool     dm_busy   = false;      // read burst in flight
    uint32_t dm_cur    = 0;
    int      dm_left   = 0;
    int      dm_wait   = 0;          // clocks still owed before the beat
    int      dm_run    = 0;          // beats since the last bubble
    long dm_bursts = 0;
    long dm_beats = 0;

    uint64_t desc_beat(uint32_t byte_addr) {
        uint64_t v = 0;
        for (int i = 0; i < 8; i++) {                 // big-endian: byte n at [63-8n-:8]
            const uint32_t off = byte_addr - DESC_BASE + static_cast<uint32_t>(i);
            v = (v << 8) | static_cast<uint64_t>((off < desc_img.size()) ? desc_img[off] : 0);
        }
        return v;
    }

    void dmem_drive() {
        const bool beat = dm_answering && dm_busy && (dm_wait == 0);
        dut->i_desc_mem_req_ready = (dm_answering && !dm_busy) ? 1 : 0;
        dut->i_desc_mem_rsp_valid = beat ? 1 : 0;
        dut->i_desc_mem_rsp_data  = beat ? desc_beat(dm_cur) : 0;
        dut->i_desc_mem_rsp_last  = (beat && dm_left == 1) ? 1 : 0;
        dut->i_desc_mem_rsp_err   = 0;
    }

    void dmem_edge() {
        if (!dut->axis_resetn) {                       // see nmem_edge
            dm_busy = false;
            dm_left = dm_wait = 0;
            return;
        }
        if (!dm_answering) return;                    // offers nothing either
        if (!dm_busy) {
            if (dut->o_desc_mem_req_valid && dut->i_desc_mem_req_ready) {
                dm_cur  = dut->o_desc_mem_req_addr;
                dm_left = static_cast<int>(dut->o_desc_mem_req_beats);
                dm_busy = (dm_left > 0);
                dm_wait = DESC_MISS_CYC;              // the miss, paid per burst
                dm_run  = 0;
                dm_bursts++;
            }
        } else if (dm_wait > 0) {
            dm_wait--;
        } else if (dut->o_desc_mem_rsp_ready) {       // real backpressure
            dm_cur += 8;
            dm_beats++;
            if (--dm_left <= 0) dm_busy = false;
            else if (++dm_run == DESC_GAP_EVERY) { dm_run = 0; dm_wait = 1; }
        }
    }

    // THE IMAGE IS THE ONE THE BUILD SHIPS. avdecc/gen_aemi_image.py is the join
    // between gen_aem_store's descriptor bytes and the submodule's image packer,
    // and sw/litex writes THAT script's output at PP_DESC_BASE_P. Regenerating it
    // here is what makes the byte-exact comparison below worth anything: a
    // harness that packed its own image would agree with itself while the shipped
    // one enumerated nothing.
    //
    // The --json document is the second half, and the reason no image arithmetic
    // appears in this file: it carries every descriptor's bytes keyed by (type,
    // index), so the expectation never restates the header walk, the index map or
    // the elem_off + index*stride locate the store performs. Two independent
    // paths to the same bytes; a store that located the wrong offset has nowhere
    // to hide. --line-bytes MUST match PP_DESC_LINE_BYTES_P (576) or the packer
    // would accept a descriptor longer than the store's line buffer.
    //
    // A REAL OVERLAY, BUILT HERE, and not the generator's built-in spec. The
    // generator requires --overlay on purpose (07f256fc): the built-in shape names
    // no board, so its ADP identity spans - entity_id, entity_model_id, the
    // capability words - would go into the image UNBAKED, and an image whose
    // identity is zeros enumerates as a different entity than the one the ROM
    // describes. Refusing to guess is the right behaviour and this harness must
    // not be the reason it is weakened.
    //
    // So the harness builds its own overlay first, from a TRACKED config, into its
    // own temp dir. sw/builder/out/ being gitignored was the original reason to
    // avoid an overlay; -o removes it. Nothing about the suite depends on WHICH
    // shape: the store serves whatever main memory holds and knows nothing of the
    // elaborated stream count, so the 1x1 shipping config is used for every leg
    // and the expectation IS that same image. The gain over the built-in spec is
    // that the bytes compared are now the bytes a board would actually be served.
    //
    // CWD: the harness already runs from tb/verilator/milan_dp - the processor
    // $readmemh's ltn_rom.hex and ucode.hex by relative name - so the generator
    // sits at a known relative depth.
    std::string shell_quote(const std::string& arg) {
        std::string quoted("'");
        for (char c : arg)
            quoted += (c == '\'') ? "'\\''" : std::string(1, c);
        quoted += '\'';
        return quoted;
    }

    bool aemi_load(const char* cfg, std::string* why) {
        // Respect the runner's scratch policy. Several CI/review lanes run these
        // large binaries concurrently, and /tmp may have a much smaller per-user
        // quota than TMPDIR. mkdtemp also removes the PID-reuse collision that the
        // old four fixed /tmp names permitted.
        const char* scratch = getenv("TMPDIR");
        if (!scratch || !*scratch) scratch = "/tmp";
        std::string temp_template = std::string(scratch) + "/milan_nxn_XXXXXX";
        std::vector<char> temp_buf(temp_template.begin(), temp_template.end());
        temp_buf.push_back('\0');
        char* made = mkdtemp(temp_buf.data());
        if (!made) {
            *why = std::string("cannot create descriptor-image scratch under ")
                 + scratch;
            return false;
        }
        const std::string temp_dir(made);
        const std::string bin = temp_dir + "/image.bin";
        const std::string js  = temp_dir + "/image.json";

        desc_img.clear();
        desc_want.clear();
        name_want.clear();
        if (!run_the_image_generators(cfg, temp_dir, bin, js, why))
            return false;
        std::string doc;
        if (!read_the_generated_image_and_document(bin, js, doc, why))
            return false;
        parse_the_descriptor_document(doc);
        if (!walk_the_packed_name_index(why)) return false;
        if (desc_img.empty() || desc_want.empty() || name_want.empty()) {
            *why = "the generator produced an empty image, document or name table";
            return false;
        }
        std::error_code cleanup_error;
        std::filesystem::remove_all(temp_dir, cleanup_error);
        if (cleanup_error) {
            *why = std::string("descriptor-image scratch cleanup failed: ")
                 + cleanup_error.message() + " (" + temp_dir + ")";
            return false;
        }
        return true;
    }

    // The builder writes into <outdir>/<config-stem>/; no --write-rtl and no
    // --write-fragment, so it touches nothing tracked.
    bool run_the_image_generators(const char* cfg, const std::string& temp_dir,
                                  const std::string& bin, const std::string& js,
                                  std::string* why) {
        const std::string log = temp_dir + "/generator.log";
        const std::string bld = temp_dir + "/builder";
        const std::string ovl = bld + "/" + cfg + "/aem_overlay.json";
        const std::string build_cmd =
            "python3 ../../../sw/builder/endstation_builder.py "
            + shell_quote(std::string("../../../configs/") + cfg + ".yaml")
            + " -o " + shell_quote(bld) + " > " + shell_quote(log) + " 2>&1";
        if (system(build_cmd.c_str()) != 0) {
            *why = std::string("endstation_builder.py failed; its output is in ")
                 + log;
            return false;
        }

        const std::string image_cmd =
            "python3 ../../../avdecc/gen_aemi_image.py --overlay "
            + shell_quote(ovl) + " -o " + shell_quote(bin) + " --json "
            + shell_quote(js) + " --line-bytes 576 > " + shell_quote(log)
            + " 2>&1";
        if (system(image_cmd.c_str()) != 0) {
            *why = std::string("gen_aemi_image.py failed; its output is in ") + log;
            return false;                            // the log is left for reading
        }
        return true;
    }

    //! ...and the two files they wrote come back as the raw image and the
    //! machine-written document beside it.
    bool read_the_generated_image_and_document(const std::string& bin,
                                               const std::string& js,
                                               std::string& doc,
                                               std::string* why) {
        FILE* fh = fopen(bin.c_str(), "rb");
        if (!fh) { *why = "the generator wrote no image"; return false; }
        uint8_t buf[4096];
        size_t n;
        while ((n = fread(buf, 1, sizeof buf, fh)) > 0)
            desc_img.insert(desc_img.end(), buf, buf + n);
        fclose(fh);

        fh = fopen(js.c_str(), "rb");
        if (!fh) { *why = "the generator wrote no document"; return false; }
        while ((n = fread(buf, 1, sizeof buf, fh)) > 0)
            doc.append(reinterpret_cast<const char*>(buf), n);
        fclose(fh);
        return true;
    }

    // The document is machine-written (json.dump), one object per descriptor
    // with configuration/type/index/bytes in that order, so a scan from each
    // "type" key to its object's "bytes" is unambiguous.
    void parse_the_descriptor_document(const std::string& doc) {
        size_t p = 0;
        while ((p = doc.find("\"type\":", p)) != std::string::npos) {
            const long ty = strtol(doc.c_str() + p + 7, nullptr, 10);
            const size_t pi = doc.find("\"index\":", p);
            const size_t pb = doc.find("\"bytes\":", p);
            if (pi == std::string::npos || pb == std::string::npos) break;
            const long ix = strtol(doc.c_str() + pi + 8, nullptr, 10);
            size_t q0 = doc.find('"', pb + 8);
            if (q0 == std::string::npos) break;
            const size_t q1 = doc.find('"', ++q0);
            if (q1 == std::string::npos) break;
            std::vector<uint8_t> d;
            for (size_t i = q0; i + 1 < q1; i += 2)
                d.push_back(static_cast<uint8_t>(strtol(doc.substr(i, 2).c_str(), nullptr, 16)));
            desc_want[(static_cast<uint32_t>(ty) << 16) | (static_cast<uint32_t>(ix) & 0xFFFFu)] = d;
            p = q1;
        }
    }

    // Independently walk the packed index rows to recover the descriptor to
    // name-table mapping the RTL consumes. The expectation bytes come from
    // the JSON descriptor fields, not from the table being graded.
    bool walk_the_packed_name_index(std::string* why) {
        const auto be16 = [](const std::vector<uint8_t>& v, size_t at) {
            return static_cast<uint16_t>((static_cast<uint16_t>(v[at]) << 8) | v[at + 1]);
        };
        const auto be32 = [](const std::vector<uint8_t>& v, size_t at) {
            return (static_cast<uint32_t>(v[at]) << 24) | (static_cast<uint32_t>(v[at + 1]) << 16)
                 | (static_cast<uint32_t>(v[at + 2]) << 8) | v[at + 3];
        };
        if (desc_img.size() < 32) {
            *why = "the generated image has no complete header";
            return false;
        }
        const uint16_t nent = be16(desc_img, 8);
        const uint16_t nname = be16(desc_img, 10);
        const uint32_t ioff = be32(desc_img, 12);
        const uint32_t noff = be32(desc_img, 16);
        std::map<uint32_t, uint16_t> run_first;
        std::vector<bool> used(nname, false);
        for (uint16_t row = 0; row < nent; ++row) {
            const size_t at = ioff + 16u * row;
            if (at + 16 > desc_img.size()) {
                *why = "the generated image has a truncated index map";
                return false;
            }
            const uint16_t cfg_i = be16(desc_img, at);
            const uint16_t type = be16(desc_img, at + 2);
            const uint16_t count = be16(desc_img, at + 4);
            const uint16_t nbase = be16(desc_img, at + 12);
            const uint32_t run_key = (static_cast<uint32_t>(cfg_i) << 16) | type;
            const uint16_t first = run_first[run_key];
            run_first[run_key] = static_cast<uint16_t>(first + count);
            if (nbase == 0xFFFFu) continue;
            for (uint16_t rel = 0; rel < count; ++rel) {
                const uint16_t ix = static_cast<uint16_t>(first + rel);
                const uint32_t key = (static_cast<uint32_t>(type) << 16) | ix;
                std::map<uint32_t, std::vector<uint8_t> >::const_iterator di =
                    desc_want.find(key);
                if (cfg_i != 0 || di == desc_want.end()) {
                    *why = "a named index row has no matching descriptor";
                    return false;
                }
                const unsigned semantic_count = (type == 0x0000) ? 2u : 1u;
                for (unsigned ni = 0; ni < semantic_count; ++ni) {
                    const uint32_t slot = static_cast<uint32_t>(nbase) + rel + ni;
                    const size_t field = (type == 0x0000)
                                       ? (ni == 0 ? 48u : 180u) : 4u;
                    if (slot >= nname || field + 64 > di->second.size()
                        || noff + 64u * (slot + 1) > desc_img.size()) {
                        *why = "a named descriptor points outside its image";
                        return false;
                    }
                    std::vector<uint8_t> bytes(di->second.begin() + field,
                                               di->second.begin() + field + 64);
                    if (!std::equal(bytes.begin(), bytes.end(),
                                    desc_img.begin() + noff + 64u * slot)) {
                        *why = "the packed name table differs from its descriptor";
                        return false;
                    }
                    name_want.push_back(
                        {static_cast<uint16_t>(type), ix, static_cast<uint16_t>(ni), bytes});
                    used[slot] = true;
                }
            }
        }
        for (uint16_t slot = 0; slot < nname; ++slot) {
            if (!used[slot]) {
                *why = "the packed name table contains an unreferenced entry";
                return false;
            }
        }
        return true;
    }

    const std::vector<uint8_t>* desc_of(unsigned ty, unsigned ix) {
        std::map<uint32_t, std::vector<uint8_t> >::const_iterator it =
            desc_want.find((static_cast<uint32_t>(ty) << 16) | ix);
        return (it == desc_want.end()) ? nullptr : &it->second;
    }

    //! [T67] holds the audio clock low (see its banner); every other step
    //! toggles it 1:1 with axis_clk
    bool audio_held = false;
    void lo() { dut->axis_clk = 0; dut->gtx_clk = 0; dut->clk_audio_i = 0;
#ifdef STREAM_COUNTERS_TB
                       dut->clk_tdm_i = 0;
#endif
                       rmem_drive(); dmem_drive(); nmem_drive(); dut->eval();
                       rmem_edge(); dmem_edge(); nmem_edge(); }
    void hi() { dut->axis_clk = 1; dut->gtx_clk = 1;
                dut->clk_audio_i = audio_held ? 0 : 1;
#ifdef STREAM_COUNTERS_TB
                dut->clk_tdm_i = audio_held ? 0 : 1;
#endif
                dut->eval(); }
    unsigned long tkd_dirty_seen = 0;
    //! the Table 5.22 descriptor arbiter's scalar face toward the processor
    //! (issue #69): which {type, index} tuples it delivered since the last
    //! clear. A lossy arbiter (clear-all on pick, or no accumulation) shows up
    //! here as a missing tuple after simultaneous per-descriptor pulses.
    unsigned long pp_ctr_evt_sin_seen = 0;
    unsigned long pp_ctr_evt_sout_seen = 0;
    bool pp_ctr_evt_avb_seen = false;
    bool pp_ctr_evt_ckd_seen = false;
    //! every delivery none of the four records above can hold: another
    //! descriptor type, or an index they keep no bit for. With it the five
    //! account for every tuple, so a window can be required to have
    //! delivered one tuple and nothing else.
    unsigned long pp_ctr_evt_other_n = 0;
    //! The width of the two sticky bitmaps above: an index at or past it has
    //! no bit to set, and shifting into one would be undefined.
    static constexpr unsigned kSeenBits = 8 * sizeof(unsigned long);
    void step() {
        lo();
        hi();
        tkd_dirty_seen |= dut->rootp->milan_datapath__DOT__tkd_dirty_p_w;
        #if defined(DYNMAP_DEFAULT_TB) || defined(MAPREC_DRAIN_TB)
        if (maprec_quiet_armed) maprec_quiet_step();
        if (maprec_expiry_watch.armed) maprec_expiry_watch_step();
        if (maprec_attempts.armed) maprec_attempts_step();
        #endif
        #ifdef MAPREC_DRAIN_TB
        if (maprec_drain_watch.armed) maprec_drain_watch_step();
        #endif
        #if defined(DYNMAP_DEFAULT_TB) || defined(MAPREC_MP_TB) || defined(MAPREC_DRAIN_TB)
        //! on every clock, so the reads and writes a case makes in between
        //! (each clocks the design itself) cannot hide one
        if (dut->rootp->milan_datapath__DOT__amr_own_r) maprec_walk_owned = true;
        #endif
        if (dut->rootp->milan_datapath__DOT__pp_ctr_evt_valid_w) {
            const unsigned ty = dut->rootp->milan_datapath__DOT__pp_ctr_evt_type_w;
            const unsigned ix = dut->rootp->milan_datapath__DOT__pp_ctr_evt_index_w;
            if (ty == 0x0005 && ix < kSeenBits)
                pp_ctr_evt_sin_seen |= 1ul << ix;
            else if (ty == 0x0006 && ix < kSeenBits)
                pp_ctr_evt_sout_seen |= 1ul << ix;
            else if (ty == 0x0009 && ix == 0)
                pp_ctr_evt_avb_seen = true;
            else if (ty == 0x0024 && ix == 0)
                pp_ctr_evt_ckd_seen = true;
            else
                pp_ctr_evt_other_n++;
        }
    }

    // ---- AXI4-Lite BFM (same protocol as the milan_dp legacy harness) ----
    void axi_write(uint16_t a, uint32_t d) {
        dut->s_axi_awaddr = a; dut->s_axi_awvalid = 1;
        dut->s_axi_wdata = d;  dut->s_axi_wvalid = 1; dut->s_axi_wstrb = 0xF;
        dut->s_axi_bready = 1;
        for (int g = 0; g < kAxiGuardCycles; ++g) {
            dut->eval();
            bool acc = dut->s_axi_awready && dut->s_axi_wready;
            step();
            if (acc) break;
        }
        dut->s_axi_awvalid = 0; dut->s_axi_wvalid = 0;
        for (int g = 0; g < kAxiGuardCycles; ++g) { dut->eval(); if (dut->s_axi_bvalid) break; step(); }
        step();
        dut->s_axi_bready = 0;
    }

    uint32_t axi_read(uint16_t a) {
        dut->s_axi_araddr = a; dut->s_axi_arvalid = 1; dut->s_axi_rready = 1;
        for (int g = 0; g < kAxiGuardCycles; ++g) {
            dut->eval();
            bool acc = dut->s_axi_arready;
            step();
            if (acc) break;
        }
        dut->s_axi_arvalid = 0;
        uint32_t v = 0;
        for (int g = 0; g < kAxiGuardCycles; ++g) { dut->eval(); if (dut->s_axi_rvalid) { v = dut->s_axi_rdata; break; } step(); }
        step();
        dut->s_axi_rready = 0;
        return v;
    }

    static constexpr uint16_t A_ID = 0x000;
    static constexpr uint16_t A_VERSION = 0x004;
    static constexpr uint16_t A_AAF_CTRL = 0x654;
    static constexpr uint16_t A_AAF_FRAMES = 0x660;
    static constexpr uint16_t A_LWSRP_CTRL = 0x680;
    static constexpr uint16_t A_CRFT_CTRL = 0x750;
    static constexpr uint16_t A_ADP_CTRL = 0x600;
    static constexpr uint16_t A_ADP_EIDLO = 0x604;
    static constexpr uint16_t A_ADP_EIDHI = 0x608;
    static constexpr uint16_t A_ADP_TALK = 0x618;
    static constexpr uint16_t A_ADP_LIST = 0x61C;
    static constexpr uint16_t A_AVTPRX_STAT = 0x6B8;
    static constexpr uint16_t A_AVTPRX_FRX = 0x6BC;
    static constexpr uint16_t A_PCMRX_CNT = 0x6C4;
    static constexpr uint16_t A_MAAP_CTRL = 0x6CC;
    static constexpr uint16_t A_STRM_SEL = 0x800;
    static constexpr uint16_t A_STRM_SNAP = 0x804;
    static constexpr uint16_t A_SW_CTRL = 0x810;
    static constexpr uint16_t A_SW_SID_LO = 0x814;
    static constexpr uint16_t A_SW_SID_HI = 0x818;
    static constexpr uint16_t A_SW_DMAC_LO = 0x81C;
    static constexpr uint16_t A_SW_DMAC_HI = 0x820;
    static constexpr uint16_t A_SW_FMT_LO = 0x824;
    static constexpr uint16_t A_SW_FMT_HI = 0x828;
    static constexpr uint16_t A_SW_STATE = 0x82C;
    static constexpr uint16_t A_SW_CNT0 = 0x830;
    static constexpr uint16_t A_SW_PDUS = 0x858;
    static constexpr uint16_t A_PP_STAT = 0x924;
    static constexpr uint16_t A_PP_SPADDR = 0x928;
    static constexpr uint16_t A_PP_SPDATA = 0x92C;

    // ---- the processor's SIDE PORT, through the 0x920 CSR window --------------
    // A fabric walk must never stall an AXI read, so the access is POSTED
    // (milan_csr.sv g_pp_csr): a WRITE to SPADDR arms AND posts a read, PP_STAT[0]
    // (sp_busy) falls when the processor acked, PP_STAT[5] is that access's error,
    // and SPDATA holds the answer. Side-port window 2 is the snapshot dictionary
    // (KL_pp_side_port.sv WIN_SNAP_C), whose word 0 reads "KLPP" - which is what
    // separates "the store says img_valid = 0" from "this window reads zero".
    static constexpr uint32_t SP_SNAPSHOT = 0x20000;

    uint32_t sp_read(uint32_t word_addr, bool* ok) {
        axi_write(A_PP_SPADDR, word_addr);
        uint32_t st = 0;
        int g = 0;
        for (; g < 256; g++) {
            st = axi_read(A_PP_STAT);
            if ((st & 1) == 0) break;               // sp_busy fell: the walk acked
            step();
        }
        if (ok) *ok = (g < 256) && (((st >> 5) & 1) == 0);
        return axi_read(A_PP_SPDATA);
    }

    // Route ABI (KL_pcm_route / window CTRL[2:1]): bit0 is reserved and masked;
    // bit1 selects the fabric render clone.
    static constexpr unsigned RT_NULL = 0;
    static constexpr unsigned RT_RETIRED = 1;
    static constexpr unsigned RT_RENDER = 2;
    static constexpr unsigned RT_RENDER_RETIRED = 3;

    // composed per-stream talker enables (milan_datapath aaf_stream_en_w)
    unsigned tap_stream_en() {
        return dut->rootp->milan_datapath__DOT__aaf_stream_en_w;
    }
    unsigned tap_stream_en_raw() {
        return dut->rootp->milan_datapath__DOT__aaf_stream_en_raw_w;
    }
    unsigned tap_amap_out_resv() {
        return dut->rootp->milan_datapath__DOT__amap_edit_out_resv_r;
    }

    void snap_and_wait() {
        axi_write(A_STRM_SNAP, 1);
        for (int g = 0; g < 256; ++g)
            if ((axi_read(A_STRM_SNAP) & 1) == 0) return;
    }

    long render_beats = 0;   // datapath render-tap beats (public probe)

    void render_sample() {
        if (dut->rootp->milan_datapath__DOT__rend_pcm_tvalid_w) render_beats++;
    }

    // ---- ACMP PROBE_TX sniffer: the listener matches a PROBE_TX_RESPONSE on
    // controller+talker+tuid+sequence_id (Milan 5.5.3.5.18 step 1), so answers
    // must echo the probe's OWN sequence_id — harvest it off the egress while
    // inject() drains. A probe launches within the bind's drain window, and the
    // 100 MHz TMR_NO_RESP (20M cycles) means no second draw can occur inside a
    // leg, so the per-luid latch stays valid across the follow-up CSR reads.
    std::vector<uint8_t> acmp_sniff_fr;
    uint16_t probe_seq_by_luid[16];
    //! ...and a SEEN flag beside it. The sequence_id is a legitimate 0 on the
    //! first draw (measured: sink 0's first PROBE_TX carries seq 0), so
    //! "probe_seq != 0" is not a liveness test.
    bool     probe_seen_luid[16];
    void acmp_sniff() {
        if (dut->m_axis_mac_tx_tvalid && dut->m_axis_mac_tx_tready) {
            for (int l = 0; l < 8; l++)
                if ((dut->m_axis_mac_tx_tkeep >> l) & 1)
                    acmp_sniff_fr.push_back(
                        (dut->m_axis_mac_tx_tdata >> (8*l)) & 0xFF);
            if (dut->m_axis_mac_tx_tlast) {
                if (acmp_sniff_fr.size() >= 70 && acmp_sniff_fr[12] == 0x22 &&
                    acmp_sniff_fr[13] == 0xF0 && acmp_sniff_fr[14] == 0xFC &&
                    (acmp_sniff_fr[15] & 0xF) == 0x0) {   // CONNECT_TX_COMMAND
                    int luid = ((acmp_sniff_fr[52] << 8) | acmp_sniff_fr[53]) & 0xF;
                    probe_seq_by_luid[luid] =
                        static_cast<uint16_t>((acmp_sniff_fr[62] << 8) | acmp_sniff_fr[63]);
                    probe_seen_luid[luid] = true;
                }
                acmp_sniff_fr.clear();
            }
        }
    }

    // ---- inject one little-lane frame on the MAC RX port ----
    void inject(const uint8_t* f, size_t len, int drain = 1200,
                       bool tx_ready = true) {
        std::vector<uint64_t> beats;
        for (size_t bt = 0; bt < (len + 7) / 8; bt++) {
            uint64_t v = 0;
            for (int j = 0; j < 8; j++)
                if (bt*8 + j < len) v |= static_cast<uint64_t>(f[bt*8+j]) << (8*j);
            beats.push_back(v);
        }
        size_t idx = 0;
        dut->m_axis_mac_tx_tready = tx_ready ? 1 : 0;
        acmp_sniff_fr.clear();   // a fragment drained elsewhere is not a frame
        for (int c = 0; c < drain; c++) {
            if (idx < beats.size()) {
                dut->s_axis_mac_rx_tdata  = beats[idx];
                dut->s_axis_mac_rx_tkeep  = 0xFF;
                dut->s_axis_mac_rx_tvalid = 1;
                dut->s_axis_mac_rx_tlast  = (idx == beats.size()-1);
            } else {
                dut->s_axis_mac_rx_tvalid = 0; dut->s_axis_mac_rx_tlast = 0;
            }
            lo();
            bool in_acc = dut->s_axis_mac_rx_tvalid && dut->s_axis_mac_rx_tready;
            render_sample();
            acmp_sniff();
            hi();
            if (in_acc) idx++;
        }
        dut->s_axis_mac_rx_tvalid = 0;
    }

    // ---- gh #58 D1 end-to-end: one AECP AEM transaction through the REAL RX
    // path, the response fished off the MAC TX trunk (subtype 0xFB).
    // dst MAC = the station MAC, which this harness leaves at its reset 0.
    //
    // CONTROLLER IDENTITIES (issue #69). Milan 5.4.5.2's exclusion rule - push
    // "to all registered controllers EXCEPT the requesting controller" - is only
    // observable with TWO registered controllers, so the requester is an argument
    // here: {source MAC, controller_entity_id}. CTL_A is the identity every
    // existing call has always used (the default keeps them byte-identical).
    struct Ctlr { uint8_t mac[6]; uint8_t eid[8]; };
    static constexpr Ctlr CTL_A = {{0x68,0x05,0xCA,0x95,0xB2,0xD1},
                            {0x68,0x05,0xCA,0xFF,0xFE,0x95,0xB2,0xD1}};
    static constexpr Ctlr CTL_B = {{0x00,0x1B,0x21,0x44,0x55,0x66},
                            {0x00,0x1B,0x21,0xFF,0xFE,0x44,0x55,0x66}};
    std::vector<uint8_t> aecp_request(uint16_t cmd, uint16_t sq,
                                             const std::vector<uint8_t>& pl,
                                             const Ctlr& from = CTL_A) {
        const size_t flen = std::max<size_t>(60, 38 + pl.size());
        std::vector<uint8_t> f(flen, 0);
        memcpy(f.data()+6, from.mac, 6);
        f[12]=0x22; f[13]=0xF0; f[14]=0xFB; f[15]=0x00;      // AECP AEM_COMMAND
        uint16_t cdl = static_cast<uint16_t>(12 + pl.size());
        f[16]=static_cast<uint8_t>((cdl >> 8) & 0x7); f[17]=static_cast<uint8_t>(cdl);
        const uint8_t teid[8] = {
            0x02,0x00,0x00,0xFF,0xFE,0x00,0x00,0x01};
        memcpy(f.data()+18, teid, 8);                         // = A_ADP_EID
        memcpy(f.data()+26, from.eid, 8);
        f[34]=static_cast<uint8_t>(sq >> 8); f[35]=static_cast<uint8_t>(sq);
        f[36]=static_cast<uint8_t>((cmd >> 8) & 0x7F); f[37]=static_cast<uint8_t>(cmd);
        for (size_t i = 0; i < pl.size(); i++) f[38+i] = pl[i];
        return f;
    }
    // THE UNSOLICITED LOG. Since the registry's triggers are live (#69), a
    // waiter for a solicited response can meet an AEM frame with the u bit
    // (IEEE 1722.1-2021 7.4.1, the unsolicited flag) or an AEM_COMMAND this
    // entity ORIGINATES (Milan 5.4.5.3 CONTROLLER_AVAILABLE) on the same trunk.
    // A controller demultiplexes on exactly those bits, and so does this bench:
    // every such frame is logged for the [NOTIFY] section and the waiter keeps
    // waiting for the echo of ITS command. Nothing is dropped on the floor.
    std::vector<std::vector<uint8_t> > uns_log;
    long uns_log_cycle = 0;                  // cycles walked by the watchers
    std::vector<long> uns_log_when;          // uns_log_cycle at each frame
    bool aecp_is_unsolicited(const std::vector<uint8_t>& f) {
        return f.size() > 37 && (f[15] & 0xF) == 1 && (f[36] & 0x80) != 0;
    }
    bool aecp_is_originated(const std::vector<uint8_t>& f) {
        return f.size() > 37 && (f[15] & 0xF) == 0;   // an AEM_COMMAND we sent
    }
    // THE FORCED-REALLOCATION LEVER (#542), off unless the build passes
    // -DNOTIFY_REALLOC_TB. await_aecp and drain_tx are the only code that
    // pushes into uns_log, and a push that meets a full buffer moves every
    // entry to a new one and frees the old. A frame arriving while a waiter
    // waits can do that, so a pointer or reference into the log held across
    // either call can dangle, but only when the arrival meets a full buffer,
    // which no leg arranges. The lever makes it certain: each call first
    // moves the log into a buffer allocated while the old one is still live
    // (so it cannot land at the old address), pushes one empty entry stamped
    // -1 there, and frees the old buffer. No reader matches an empty entry,
    // so no verdict moves. A stale pointer reads the freed old buffer, whose
    // entries were moved out, so the check that reads it fails, and an
    // AddressSanitizer build reports that read as a heap-use-after-free.
#ifdef NOTIFY_REALLOC_TB
    static constexpr bool kForceRealloc = true;
#else
    static constexpr bool kForceRealloc = false;
#endif
    //! moves of a log holding a REAL frame, one a pointer could name: the
    //! lever's own empty entries do not count, or it would bank its own moves
    long realloc_moves = 0;
    void force_uns_log_realloc() {
        if (!kForceRealloc) return;
        if (std::any_of(uns_log.begin(), uns_log.end(),
                        [](const std::vector<uint8_t>& f) { return !f.empty(); }))
            realloc_moves++;
        std::vector<std::vector<uint8_t> > moved;
        moved.reserve(uns_log.size() + 1);
        for (std::vector<uint8_t>& f : uns_log) moved.push_back(std::move(f));
        moved.emplace_back();
        uns_log.swap(moved);
        uns_log_when.push_back(-1);
    }   // `moved` owns the old buffer now, and frees it here
    //! `each`, when given, runs ahead of every clock with its index: the
    //! [DYNMAP] section holds a sweep open with it while an answer is owed
    std::vector<uint8_t> await_aecp(int cyc = 200000,
                                    const std::function<void(int)>& each = nullptr) {
        std::vector<uint8_t> cur, resp;
        cur.reserve(1514);                  // one Ethernet frame off the TX trunk
        dut->m_axis_mac_tx_tready = 1;
        force_uns_log_realloc();
        for (int c = 0; c < cyc && resp.empty(); c++) {
            if (each) each(c);
            lo();
            if (dut->m_axis_mac_tx_tvalid && dut->m_axis_mac_tx_tready) {
                for (int l = 0; l < 8; l++)
                    if ((dut->m_axis_mac_tx_tkeep >> l) & 1)
                        cur.push_back((dut->m_axis_mac_tx_tdata >> (8*l)) & 0xFF);
                if (dut->m_axis_mac_tx_tlast) {
                    if (cur.size() > 17 && cur[12] == 0x22 && cur[13] == 0xF0 &&
                        cur[14] == 0xFB) {
                        if (aecp_is_unsolicited(cur) || aecp_is_originated(cur)) {
                            uns_log.push_back(cur);
                            uns_log_when.push_back(uns_log_cycle);
                        } else {
                            resp = std::move(cur);  // hand over, do not copy
                        }
                    }
                    cur.clear();
                }
            }
            hi();
            uns_log_cycle++;
        }
        return resp;
    }
    // walk `cyc` cycles with the trunk open, logging every unsolicited or
    // originated AEM frame - the [NOTIFY] section's observation window. A
    // frame still on the trunk at the last cycle is read to its end (one
    // frame's beats at most), so a window that ends inside a frame never cuts
    // it in two and drops it
    void drain_tx(int cyc) {
        std::vector<uint8_t> cur;
        cur.reserve(1514);
        dut->m_axis_mac_tx_tready = 1;
        force_uns_log_realloc();
        for (int c = 0; c < cyc || (!cur.empty() && c < cyc + 2048); c++) {
            lo();
            if (dut->m_axis_mac_tx_tvalid && dut->m_axis_mac_tx_tready) {
                for (int l = 0; l < 8; l++)
                    if ((dut->m_axis_mac_tx_tkeep >> l) & 1)
                        cur.push_back((dut->m_axis_mac_tx_tdata >> (8*l)) & 0xFF);
                if (dut->m_axis_mac_tx_tlast) {
                    if (cur.size() > 17 && cur[12] == 0x22 && cur[13] == 0xF0 &&
                        cur[14] == 0xFB &&
                        (aecp_is_unsolicited(cur) || aecp_is_originated(cur))) {
                        uns_log.push_back(cur);
                        uns_log_when.push_back(uns_log_cycle);
                    }
                    cur.clear();
                }
            }
            hi();
            uns_log_cycle++;
        }
    }
    std::vector<uint8_t> aecp_xact(uint16_t cmd, uint16_t sq,
                                          const std::vector<uint8_t>& pl,
                                          int cyc = 200000) {
        const std::vector<uint8_t> f = aecp_request(cmd, sq, pl);
        inject(f.data(), f.size(), 40);
        return await_aecp(cyc);
    }
    std::vector<uint8_t> aecp_xact_from(const Ctlr& from, uint16_t cmd,
                                               uint16_t sq,
                                               const std::vector<uint8_t>& pl,
                                               int cyc = 200000) {
        const std::vector<uint8_t> f = aecp_request(cmd, sq, pl, from);
        inject(f.data(), f.size(), 40);
        return await_aecp(cyc);
    }
    long aecp_status(const std::vector<uint8_t>& b) {
        return b.size() > 16 ? (b[16] >> 3) & 0x1F : -1;
    }

    //! ONE served descriptor, graded end to end against the image this harness
    //! generated: the answer exists, its status is SUCCESS, its declared length
    //! agrees with the descriptor's real length, and the BYTES on the wire are
    //! the image's. Returns that length so the caller can bound the response
    //! memory's lane commits from the payload size alone.
    //!
    //! The wire layout (1722.1-2021 9.2.1 + 7.4.5.2), offsets from the frame:
    //!   +16..17  status[4:0] then control_data_length[10:0] = 12 + payload
    //!   +34..35  sequence_id, echoed
    //!   +36..37  u = 0 + command_type, echoed
    //!   +38..39  configuration_index      +40..41 reserved
    //!   +42..    the descriptor itself
    //! so the payload is 4 + descriptor_length and the frame is 42 + that length.
    size_t grade_read_desc(const char* tag, unsigned ty, unsigned ix,
                                  uint16_t seq) {
        char w[112];
        const std::vector<uint8_t>* want = desc_of(ty, ix);
        snprintf(w, sizeof w, "%s: the image HAS this descriptor", tag);
        ck(w, static_cast<long>(want != nullptr), 1);
        if (!want) return 0;

        std::vector<uint8_t> pl(8, 0);              // cfg, reserved, type, index
        pl[4] = static_cast<uint8_t>(ty >> 8); pl[5] = static_cast<uint8_t>(ty);
        pl[6] = static_cast<uint8_t>(ix >> 8); pl[7] = static_cast<uint8_t>(ix);
        const std::vector<uint8_t> r = aecp_xact(0x0004, seq, pl);

        snprintf(w, sizeof w, "%s: READ_DESCRIPTOR was ANSWERED", tag);
        ck(w, static_cast<long>(r.size() >= 46), 1);
        if (r.size() < 46) return 0;

        snprintf(w, sizeof w, "%s: an AEM_RESPONSE (message_type 1)", tag);
        ck(w, r[15] & 0x0F, 1);
        snprintf(w, sizeof w, "%s: status SUCCESS(0)", tag);
        ck(w, aecp_status(r), 0);
        snprintf(w, sizeof w, "%s: sequence_id echoed", tag);
        ck(w, (static_cast<unsigned>(r[34]) << 8) | r[35], seq);
        snprintf(w, sizeof w, "%s: command_type echoed, u = 0", tag);
        ck(w, (static_cast<unsigned>(r[36]) << 8) | r[37], 0x0004);
        //! the LENGTH comes from the image, never from the frame being graded
        snprintf(w, sizeof w, "%s: cdl = 12 + 4 + the descriptor", tag);
        ck(w, ((static_cast<unsigned>(r[16]) & 7) << 8) | r[17], 16 + want->size());
        size_t flen = 42 + want->size();
        if (flen < 60) flen = 60;                   // the Ethernet minimum
        snprintf(w, sizeof w, "%s: the frame is as long as it claims", tag);
        ck(w, static_cast<long>(r.size()), static_cast<long>(flen));
        snprintf(w, sizeof w, "%s: configuration_index @24 echoed", tag);
        ck(w, (static_cast<unsigned>(r[38]) << 8) | r[39], 0);
        snprintf(w, sizeof w, "%s: reserved @26 is zero", tag);
        ck(w, (static_cast<unsigned>(r[40]) << 8) | r[41], 0);

        long bad = 0;
        for (size_t i = 0; i < want->size(); i++)
            if (42 + i >= r.size() || r[42 + i] != (*want)[i]) bad++;
        snprintf(w, sizeof w, "%s: the bytes ARE the image's, exactly", tag);
        ck(w, bad, 0);
        //! ...and they are the descriptor that was ASKED for. The compare above
        //! already fails on a wrong index; these two say WHICH failure it was,
        //! which is the difference between "the locate is wrong" and "the image
        //! is wrong".
        snprintf(w, sizeof w, "%s: descriptor_type field @28", tag);
        ck(w, (static_cast<unsigned>(r[42]) << 8) | r[43], ty);
        snprintf(w, sizeof w, "%s: descriptor_index field @30", tag);
        ck(w, (static_cast<unsigned>(r[44]) << 8) | r[45], ix);
        return want->size();
    }

    // ---------------------------------------------------------------------------
    // THE MODEL-DRIVEN COMMAND SWEEP
    // ---------------------------------------------------------------------------
    // Every expectation below is DERIVED FROM THE GENERATED ENTITY MODEL - the
    // same `desc_want` map `grade_read_desc` grades against, built by running
    // endstation_builder.py and gen_aemi_image.py live in this testbench. Nothing
    // here is a literal, and nothing is taken from the DUT's own answer, so a
    // device that is consistently wrong still fails.
    //
    // This is the layer that answers "do all the commands respond correctly TO
    // THE ENTITY MODEL". READ_DESCRIPTOR walks every row of the model rather than
    // the two descriptors it used to spot-check, and each read-side command is
    // graded against the very field of the very descriptor the standard says it
    // mirrors:
    //   GET_CONFIGURATION  = ENTITY.current_configuration       @310 (IEEE 7.4.8.2)
    //   GET_SAMPLING_RATE  = AUDIO_UNIT.current_sampling_rate   @136 (IEEE 7.4.22.2)
    //   GET_CLOCK_SOURCE   = CLOCK_DOMAIN.clock_source_index     @70 (IEEE 7.4.24.2)
    // GET_STREAM_FORMAT is deliberately NOT graded against the descriptor's
    // current_format: IEEE 7.4.10.2 says "the current stream format", and current
    // means after a SET_STREAM_FORMAT or a Milan 5.5 bind has adapted it, so the
    // integrator's face - not the static image - is the authority. Its SHAPE is
    // graded here and its VALUE byte-exactly in protocol-processor/tb/pp_top.
    unsigned model_be16(const std::vector<uint8_t>& d, size_t off) {
        return (off + 1 < d.size()) ? ((static_cast<unsigned>(d[off]) << 8) | d[off + 1]) : 0u;
    }
    unsigned long model_be32(const std::vector<uint8_t>& d, size_t off) {
        if (off + 3 >= d.size()) return 0ul;
        return (static_cast<unsigned long>(d[off]) << 24) | (static_cast<unsigned long>(d[off + 1]) << 16)
             | (static_cast<unsigned long>(d[off + 2]) << 8) | static_cast<unsigned long>(d[off + 3]);
    }

    //! shared prologue for the {type, index} read-side commands: send it, prove
    //! it was answered as an AEM response with the right status, cdl and echoes.
    //! Returns false when the frame is too short to grade a value out of, so a
    //! caller never indexes into a truncated answer.
    bool grade_ti_head(const char* tag, const std::vector<uint8_t>& r,
                              uint16_t op, uint16_t seq, unsigned ty, unsigned ix,
                              unsigned want_cdl) {
        char w[144];
        snprintf(w, sizeof w, "%s: ANSWERED, not silence", tag);
        ck(w, static_cast<long>(r.size() >= 46), 1);
        if (r.size() < 46) return false;
        snprintf(w, sizeof w, "%s: an AEM_RESPONSE (message_type 1)", tag);
        ck(w, r[15] & 0x0F, 1);
        snprintf(w, sizeof w, "%s: status SUCCESS(0)", tag);
        ck(w, aecp_status(r), 0);
        snprintf(w, sizeof w, "%s: sequence_id echoed", tag);
        ck(w, (static_cast<unsigned>(r[34]) << 8) | r[35], seq);
        snprintf(w, sizeof w, "%s: command_type echoed, u = 0", tag);
        ck(w, (static_cast<unsigned>(r[36]) << 8) | r[37], op);
        snprintf(w, sizeof w, "%s: control_data_length is the clause's", tag);
        ck(w, ((static_cast<unsigned>(r[16]) & 7) << 8) | r[17], static_cast<long>(want_cdl));
        snprintf(w, sizeof w, "%s: descriptor_type @24 echoed", tag);
        ck(w, (static_cast<unsigned>(r[38]) << 8) | r[39], static_cast<long>(ty));
        snprintf(w, sizeof w, "%s: descriptor_index @26 echoed", tag);
        ck(w, (static_cast<unsigned>(r[40]) << 8) | r[41], static_cast<long>(ix));
        return true;
    }

    //! #765: the channel count of the format the receive monitor compares
    //! with a PDU on STREAM_INPUT `s`. Input 0 follows the processor's
    //! current format (GET_STREAM_FORMAT, which the fmt0_i fold serves);
    //! every other input follows the LCTX format this harness writes (FMT_LO)
    uint8_t rx_chans(int s) {
        if (s != 0) return static_cast<uint8_t>((FMT_LO >> 22) & 0x3FF);
        uint64_t fmt = 0;
        const long ch = current_channels(0x0005, 0, &fmt);
        ck("[765] STREAM_INPUT 0's current channel count is readable", ch > 0, 1);
        return static_cast<uint8_t>(ch > 0 ? ch : 0);
    }
    //! octets of an AAF PDU at `chans`: 14 + 24 header and six four-octet
    //! samples per channel (Milan v1.2 Table 6.1, 48 kHz), padded to the
    //! 120 the fixed-size callers inject
    static int aaf_bytes(uint8_t chans) {
        return std::max(120, 38 + 24 * static_cast<int>(chans));
    }

    // AAF PDU: sid = 8 wire bytes, chans = wire channels_per_frame,
    // stream_data_length six samples per channel (48 octets at 2 channels)
    const uint8_t* mkaaf(const uint8_t sid[8], uint8_t seq, uint8_t chans,
                                uint8_t pay0) {
        static uint8_t f[38 + 24 * 255];          // any 8-bit channel count
        memset(f, 0, sizeof f);
        const uint8_t dmac[6] = {
            0x91,0xE0,0xF0,0x00,0x2A,0x02};
        memcpy(f, dmac, 6);
        memcpy(f+6, sid, 6);                       // src MAC = sid MAC half
        f[12]=0x22; f[13]=0xF0;
        f[14]=0x02;                                // AAF
        f[15]=0x81;                                // sv, tv
        f[16]=seq;
        memcpy(f+18, sid, 8);
        f[26]=0x00; f[27]=0x00; f[28]=0x10; f[29]=0x00;  // avtp_ts = 0x1000 (not late/early)
        f[30]=0x02;                                // format INT32
        f[31]=static_cast<uint8_t>(0x05 << 4);                // nsr = 48 kHz
        f[32]=chans;
        f[33]=32;                                  // bit depth
        const int dlen = 24 * chans;               // data_len (48 at 2 ch)
        f[34]=static_cast<uint8_t>(dlen >> 8); f[35]=static_cast<uint8_t>(dlen);
        for (int i = 0; i < dlen; i++) f[38+i] = static_cast<uint8_t>(pay0 + i);
        return f;
    }

    // ======================================================================
    //  [NOTIFY] Milan v1.2 5.4.5 unsolicited notifications ON THE WIRE
    //  (issue #69). The processor proves its registry, scheduler, limiter and
    //  controller monitor in its own benches (tb/pp_top, tb/aecp_notify,
    //  tb/ca_originator); this section proves the INTEGRATION the parent owns:
    //    * the two inverted gates of 5.4.5.2 hold end to end through the real
    //      RX path, the real TX trunk and two distinct controllers - the
    //      requester never hears its own command, and a SET that stores the
    //      value already held is silent;
    //    * the Table 5.22 triggers THIS FABRIC drives reach registered
    //      controllers as AEM responses with u = 1: the counter-change
    //      descriptor arbiter (GET_COUNTERS), the changed PathTrace publication and
    //      the first grandmaster commit (GET_AS_PATH / GET_AVB_INFO);
    //    * the content bar of the notification-content test: the last
    //      unsolicited response is byte-identical, from the command body on,
    //      to the solicited response that follows it.
    //  Every count filters by command_type, descriptor and target controller,
    //  so a push another source legitimately fires mid-section (a streaming
    //  output's diag, say) can neither inflate nor mask a verdict.
    //
    //  WHAT ONLY THE TIMED LEG CAN SEE (obj_notify: the processor's timebase
    //  compressed through PP_TIM_DIV_US_P / PP_TIM_DIV_MS_P so one processor
    //  millisecond is MS_CYC_TB = 100 fabric cycles and a minute is runnable):
    //  the GET_COUNTERS one-per-descriptor-per-second limit measured as a
    //  withheld push RELEASED about 1000 ms later and then silent while nothing
    //  changes, and the 5.4.5.3 departing-
    //  controller monitor - CONTROLLER_AVAILABLE 30 to 60 s after the last
    //  command, exactly one retry, then a targeted DEREGISTER notification.
    //  At the other legs' real timebase a processor second is 1e8 cycles,
    //  longer than the whole leg, and the first push of a descriptor may
    //  already have been spent before any controller registered: those legs
    //  grade the command-driven and class-pending (AVB_INFO / AS_PATH) pushes.
    // ======================================================================
    #ifndef MS_CYC_TB
    #define MS_CYC_TB 100000     // MILAN_CLK_FREQ_HZ / 1000 at the real timebase
    #endif
    //! ...and the same number, typed, for everything below that is not a
    //! preprocessor arm (ES.31).
    static constexpr int kMsCycTb = MS_CYC_TB;
    static constexpr int NOTIFY_WIN = 60000;   // cycles a push has to reach the trunk

    uint16_t notify_cmd(const std::vector<uint8_t>& f) {
        return static_cast<uint16_t>(((static_cast<unsigned>(f[36]) & 0x7F) << 8) | f[37]);
    }
    unsigned notify_cdl(const std::vector<uint8_t>& f) {
        return ((static_cast<unsigned>(f[16]) & 7) << 8) | f[17];
    }
    //! the sequence_id of a notify_last() copy (-1 when it is empty: absent)
    long notify_seq(const std::vector<uint8_t>& f) {
        return f.size() > 35 ? static_cast<long>((static_cast<unsigned>(f[34]) << 8) | f[35]) : -1L;
    }
    //! a RESPONSE to controller c: its MAC is the destination and its entity_id
    //! is the controller_entity_id field
    bool notify_to(const std::vector<uint8_t>& f, const Ctlr& c) {
        return memcmp(f.data(), c.mac, 6) == 0 && memcmp(f.data() + 26, c.eid, 8) == 0;
    }
    //! a COMMAND this entity originates toward controller c: its MAC is the
    //! destination and its entity_id is the TARGET (IEEE 9.2.1.3), while the
    //! controller_entity_id field names the sender, this entity
    static constexpr uint8_t NOTIFY_OWN_EID[8] = {
        0x02,0x00,0x00,0xFF,0xFE,0x00,0x00,0x01};
    bool notify_cmd_to(const std::vector<uint8_t>& f, const Ctlr& c) {
        return memcmp(f.data(), c.mac, 6) == 0 && memcmp(f.data() + 18, c.eid, 8) == 0
            && memcmp(f.data() + 26, NOTIFY_OWN_EID, 8) == 0;
    }
    //! unsolicited frames in the log for command `cmd`, to `to` (any when null),
    //! naming descriptor {ty, ix} at the body (any when ty < 0)
    long notify_count(uint16_t cmd, const Ctlr* to, int ty = -1, int ix = -1) {
        long n = 0;
        for (size_t i = 0; i < uns_log.size(); i++) {
            const std::vector<uint8_t>& f = uns_log[i];
            if (!aecp_is_unsolicited(f) || notify_cmd(f) != cmd) continue;
            if (to && !notify_to(f, *to)) continue;
            if (ty >= 0 && (f.size() < 42
                            || ((static_cast<unsigned>(f[38]) << 8) | f[39]) != static_cast<unsigned>(ty)
                            || ((static_cast<unsigned>(f[40]) << 8) | f[41]) != static_cast<unsigned>(ix))) continue;
            n++;
        }
        return n;
    }
    //! a COPY of the LAST matching unsolicited frame - the one the content bar
    //! names - or an empty frame when none matches (a match is always longer
    //! than 37 bytes, so empty means absent). A copy, never a pointer into
    //! uns_log (#542): the content bars keep it across a solicited exchange,
    //! and every wait can push into the log and reallocate it.
    std::vector<uint8_t> notify_last(uint16_t cmd, const Ctlr& to,
                                     int ty = -1, int ix = -1) {
        size_t last = uns_log.size();
        for (size_t i = 0; i < uns_log.size(); i++) {
            const std::vector<uint8_t>& f = uns_log[i];
            if (!aecp_is_unsolicited(f) || notify_cmd(f) != cmd || !notify_to(f, to)) continue;
            if (ty >= 0 && (f.size() < 42
                            || ((static_cast<unsigned>(f[38]) << 8) | f[39]) != static_cast<unsigned>(ty)
                            || ((static_cast<unsigned>(f[40]) << 8) | f[41]) != static_cast<unsigned>(ix))) continue;
            last = i;
        }
        return last < uns_log.size() ? uns_log[last] : std::vector<uint8_t>();
    }
    //! the cycle stamp of the i-th matching frame (-1 when absent)
    long notify_when(uint16_t cmd, const Ctlr& to, unsigned nth, bool originated) {
        unsigned seen = 0;
        for (size_t i = 0; i < uns_log.size(); i++) {
            const std::vector<uint8_t>& f = uns_log[i];
            const bool kind = originated ? aecp_is_originated(f) : aecp_is_unsolicited(f);
            if (!kind || notify_cmd(f) != cmd) continue;
            if (originated ? !notify_cmd_to(f, to) : !notify_to(f, to)) continue;
            if (seen++ == nth) return uns_log_when[i];
        }
        return -1;
    }
    //! byte-identical from offset `off` on (the frames are the same length);
    //! an empty `a` is an absent frame and never matches
    bool notify_same_from(const std::vector<uint8_t>& a,
                          const std::vector<uint8_t>& b, size_t off) {
        return a.size() == b.size() && a.size() > off
            && std::equal(a.begin() + off, a.end(), b.begin() + off);
    }
    //! SET_NAME(ENTITY, 0, name_index 0 = entity_name, configuration 0)
    std::vector<uint8_t> notify_set_name(const Ctlr& c, const char* name,
                                                uint16_t sq) {
        std::vector<uint8_t> pl(72, 0);
        const size_t n = std::min<size_t>(strlen(name), 64);
        memcpy(pl.data() + 8, name, n);
        return aecp_xact_from(c, 0x0010, sq, pl);
    }
    void notify_clear() { uns_log.clear(); uns_log_when.clear(); }

    //! the AECP sequence_id cursor every [NOTIFY] step shares
    uint16_t notify_sq = 0x6900;

    void notify_section(bool timed) {
        if (timed)
            printf("-- [NOTIFY] Milan 5.4.5 unsolicited notifications on the wire "
                   "(TIMED: one processor ms = %d cycles) --\n", kMsCycTb);
        else
            printf("-- [NOTIFY] Milan 5.4.5 unsolicited notifications on the "
                   "wire --\n");
        const long realloc_moves0 = realloc_moves;
        const uint8_t teid[8] = {
            0x02,0x00,0x00,0xFF,0xFE,0x00,0x00,0x01};
        const std::vector<uint8_t> name_key(8, 0);   // ENTITY,0 / name 0 / cfg 0
        // the name the image shipped, restored at the end so every later
        // section reads the model it was generated against
        const std::vector<uint8_t> g0 = aecp_xact_from(CTL_A, 0x0011, notify_sq++, name_key);
        ck("[NOTIFY] GET_NAME(ENTITY,0) answers SUCCESS (the restore point)",
           g0.size() >= 110 ? aecp_status(g0) : -1, 0);
        char name0[65]; memset(name0, 0, sizeof name0);
        if (g0.size() >= 110) memcpy(name0, g0.data() + 46, 64);
        const std::vector<uint8_t> fl0(4, 0);
        register_two_controllers(timed, fl0);
        prove_the_exclusion_gate_pushes_to_b_alone(teid);
        prove_a_no_op_set_pushes_nothing();
        const std::vector<uint8_t> nB2 =
            prove_each_registry_entry_has_its_own_sequence();
        // ---- (N5) the content bar ---------------------------------------
        const std::vector<uint8_t> gB = aecp_xact_from(CTL_B, 0x0011, notify_sq++, name_key);
        ck("[NOTIFY] GET_NAME right after is byte-identical from the body on",
           static_cast<long>(gB.size() >= 110 && notify_same_from(nB2, gB, 38)), 1);
        //! the timed leg alone: no section before this one sets output 0's
        //! or the CRF output's offset there, so each first step is the
        //! factory offset held; the other legs' whole-model walk leaves
        //! output 0's row at 750,000 ns (#67)
        if (timed) prove_set_stream_info_pushes_on_the_offset_stored();
        if (timed) prove_the_crf_input_counters_push_under_the_one_second_limit();
        prove_the_ownerless_publication_faces_stay_ownerless();
        if (timed) prove_the_departing_controller_monitor(fl0);
        deregister_both_controllers_and_restore_the_name(g0, name0);
        //! a lever build whose lever never moved a real frame proves nothing
        if (kForceRealloc) {
            printf("  [i]    #542 lever: %ld moves of a log holding a real "
                   "frame in this section\n", realloc_moves - realloc_moves0);
            ck("[NOTIFY] (#542 lever) the waits moved logs holding real frames",
               static_cast<long>(realloc_moves > realloc_moves0), 1);
        }
    }

    // ---- (N1) two registered controllers, A and B ---------------------
    void register_two_controllers(bool timed,
                                  const std::vector<uint8_t>& fl0) {
        if (timed) {
            //! The link rose at reset, which moved LINK_UP and spent the
            //! AVB_INTERFACE descriptor's immediate first push on an empty
            //! registry at t = 0 ms. Walk past the processor's first second so
            //! the counters arm below starts with every limiter window expired:
            //! a change then pushes at once, and only the NEXT one is withheld.
            while (uns_log_cycle < 1100L * kMsCycTb) drain_tx(NOTIFY_WIN);
        }
        notify_clear();
        const std::vector<uint8_t> rA = aecp_xact_from(CTL_A, 0x0024, notify_sq++, fl0);
        const std::vector<uint8_t> rB = aecp_xact_from(CTL_B, 0x0024, notify_sq++, fl0);
        ck("[NOTIFY] REGISTER from controller A answers SUCCESS", aecp_status(rA), 0);
        ck("[NOTIFY] REGISTER from controller B answers SUCCESS", aecp_status(rB), 0);
        ck("[NOTIFY] ...B's response went to B (dst MAC + controller_entity_id)",
           static_cast<long>(rB.size() >= 34 && notify_to(rB, CTL_B)), 1);
    }

    // ---- (N2) the exclusion gate: A's change reaches B, and only B -----
    void prove_the_exclusion_gate_pushes_to_b_alone(const uint8_t* teid) {
        notify_clear();
        const long t_set_a1 = uns_log_cycle;
        const std::vector<uint8_t> sA1 = notify_set_name(CTL_A, "Notify-A1", notify_sq++);
        ck("[NOTIFY] SET_NAME from A (a real change) is SUCCESS",
           sA1.size() >= 110 ? aecp_status(sA1) : -1, 0);
        drain_tx(NOTIFY_WIN);
        printf("  [i]    command-to-push latency: %ld cycles (SET_NAME injected to "
               "the unsolicited frame's last beat)\n",
               notify_when(0x0010, CTL_B, 0, false) >= 0
                   ? notify_when(0x0010, CTL_B, 0, false) - t_set_a1 : -1L);
        ck("[NOTIFY] exactly ONE unsolicited SET_NAME egressed",
           notify_count(0x0010, nullptr), 1);
        ck("[NOTIFY] ...to controller B (dst MAC and controller_entity_id)",
           notify_count(0x0010, &CTL_B), 1);
        ck("[NOTIFY] ...and none to A, the requester (5.4.5.2 'except')",
           notify_count(0x0010, &CTL_A), 0);
        const std::vector<uint8_t> nB1 = notify_last(0x0010, CTL_B);
        ck("[NOTIFY] ...B's sequence_id starts at 0 (5.4.2.21: a new entry)",
           notify_seq(nB1), 0);
        ck("[NOTIFY] ...target_entity_id is this entity",
           static_cast<long>(!nB1.empty() && memcmp(nB1.data() + 18, teid, 8) == 0), 1);
        ck("[NOTIFY] ...status SUCCESS with the full cdl-84 SET_NAME body",
           static_cast<long>(nB1.size() >= 110 && aecp_status(nB1) == 0
                  && notify_cdl(nB1) == 84), 1);
        ck("[NOTIFY] ...carrying the NEW name: current state, not history",
           static_cast<long>(notify_same_from(nB1, sA1, 38)), 1);
    }

    // ---- (N3) the no-op gate: storing the value held pushes nothing ----
    void prove_a_no_op_set_pushes_nothing() {
        notify_clear();
        const std::vector<uint8_t> sA2 = notify_set_name(CTL_A, "Notify-A1", notify_sq++);
        ck("[NOTIFY] SET_NAME of the value already held is SUCCESS",
           sA2.size() >= 110 ? aecp_status(sA2) : -1, 0);
        drain_tx(NOTIFY_WIN);
        ck("[NOTIFY] ...and pushes NOTHING: no state was modified (5.4.5.2)",
           notify_count(0x0010, nullptr), 0);
    }

    // ---- (N4) one sequence_id variable per registry entry ---------------
    //! returns a copy of B's last push for the (N5) content bar, which reads
    //! it after an exchange that can reallocate the log (#542)
    std::vector<uint8_t> prove_each_registry_entry_has_its_own_sequence() {
        notify_clear();
        const std::vector<uint8_t> sB1 = notify_set_name(CTL_B, "Notify-B1", notify_sq++);
        ck("[NOTIFY] SET_NAME from B is SUCCESS",
           sB1.size() >= 110 ? aecp_status(sB1) : -1, 0);
        drain_tx(NOTIFY_WIN);
        ck("[NOTIFY] B's change reaches A alone",
           static_cast<long>(notify_count(0x0010, &CTL_A) == 1
                  && notify_count(0x0010, &CTL_B) == 0), 1);
        ck("[NOTIFY] ...A's entry starts its own sequence at 0",
           notify_seq(notify_last(0x0010, CTL_A)), 0);
        notify_clear();
        const std::vector<uint8_t> sA3 = notify_set_name(CTL_A, "Notify-A3", notify_sq++);
        ck("[NOTIFY] a second change from A is SUCCESS",
           sA3.size() >= 110 ? aecp_status(sA3) : -1, 0);
        drain_tx(NOTIFY_WIN);
        const std::vector<uint8_t> nB2 = notify_last(0x0010, CTL_B);
        ck("[NOTIFY] ...reaches B with sequence_id 1 (its entry advanced)",
           notify_seq(nB2), 1);
        ck("[NOTIFY] ...and A's entry did not move (independent per entry)",
           notify_count(0x0010, &CTL_A), 0);
        return nB2;
    }

    // ---- (N6) SET_STREAM_INFO pushes on the offset STORED (#632) --------
    //! Milan v1.2 5.4.2.9: the SET sets the presentation time offset to the
    //! commanded value and the response echoes it. 5.4.2.10.2: GET_STREAM_INFO
    //! reads the offset the talker currently uses: an AAF output's as set,
    //! the CRF output's rounded up to whole media clock periods (IEEE
    //! 1722-2016 10.7 Eq. 14). 5.4.5.2 (IEEE 1722.1-2021 7.5.2): a push
    //! follows a command that modifies the state, so the gate compares the
    //! commanded value with the one stored, never with the readback. Each
    //! output from A, counted at B:
    //!   1. 2,000,000 ns, the offset held: nothing;
    //!   2. 2,010,000 ns (96.48 periods): one push;
    //!   3. 2,010,000 ns again: nothing modified, nothing pushed;
    //!   4. 2,020,834 ns: the stored offset changes, so one push.
    //! On AAF output 0 GET reads each value as set, and step 4 is a plain
    //! change of value. On the CRF output GET reads 2,010,000 applied as 97
    //! periods, 2,020,834 ns, so step 4 writes back the value GET read, and
    //! it applies as 98 (2,041,667 ns): only there do the stored and the
    //! applied offsets differ, so only there can a gate that compares with
    //! the readback push on step 3 and stay silent on step 4.
    //! The outputs are stopped first: a streaming one refuses the SET. The
    //! timed leg runs it, where no controller has set the rows yet.
    struct OffsetStep { int n; uint32_t set; long pushes; unsigned long reads; const char* what; };
    void set_stream_info_offset_steps(uint16_t out, const char* who, const char* reads,
                                      const std::array<OffsetStep, 4>& steps) {
        char tag[200];
        for (const OffsetStep& s : steps) {
            notify_clear();
            const std::vector<uint8_t> r = aecp_xact_from(
                CTL_A, 0x000E, notify_sq++, si_pl(0x0006, out, 0x20000000u, s.set));
            snprintf(tag, sizeof tag, "[NOTIFY] SET_STREAM_INFO %sstep %d is SUCCESS", who, s.n);
            ck(tag, r.size() >= 38 ? aecp_status(r) : -1L, 0);
            drain_tx(NOTIFY_WIN);
            snprintf(tag, sizeof tag, "[NOTIFY] SET_STREAM_INFO %sstep %d: %s", who, s.n, s.what);
            ck(tag, notify_count(0x000E, &CTL_B, 0x0006, out), s.pushes);
            snprintf(tag, sizeof tag, "[NOTIFY] SET_STREAM_INFO %sstep %d: none to A, the requester", who, s.n);
            ck(tag, notify_count(0x000E, &CTL_A), 0);
            if (s.pushes != 0) {
                //! the push carries the response's content (5.4.5.1): the value set
                const std::vector<uint8_t> n = notify_last(0x000E, CTL_B, 0x0006, out);
                snprintf(tag, sizeof tag, "[NOTIFY] SET_STREAM_INFO %sstep %d: the push carries the value set", who,
                         s.n);
                ck(tag, static_cast<long>(lat_of(n)), static_cast<long>(s.set));
            }
            const std::vector<uint8_t> g = aecp_xact_from(CTL_A, 0x000F, notify_sq++,
                                                          desc_key(0x0006, out));
            snprintf(tag, sizeof tag, "[NOTIFY] SET_STREAM_INFO %sstep %d: GET_STREAM_INFO reads the offset %s", who,
                     s.n, reads);
            ck(tag, static_cast<long>(lat_of(g)), static_cast<long>(s.reads));
        }
        // the factory offset again (a change, so it pushes), then quiet
        aecp_xact_from(CTL_A, 0x000E, notify_sq++, si_pl(0x0006, out, 0x20000000u, 2000000u));
        drain_tx(NOTIFY_WIN); notify_clear();
    }
    void prove_set_stream_info_pushes_on_the_offset_stored() {
        const uint32_t aaf = axi_read(A_AAF_CTRL), crf = axi_read(0x750);
        axi_write(A_AAF_CTRL, 0x00020000); axi_write(0x750, 0);
        drain_tx(20000);
        static constexpr std::array<OffsetStep, 4> kAafSteps = {{
            {1, 2000000u, 0, 2000000ul, "2,000,000 ns, the offset held, pushes nothing"},
            {2, 2010000u, 1, 2010000ul, "2,010,000 ns, a change, pushes once"},
            {3, 2010000u, 0, 2010000ul, "2,010,000 ns again modifies nothing and pushes nothing (5.4.5.2)"},
            {4, 2020834u, 1, 2020834ul, "2,020,834 ns, a plain change of value, pushes once"},
        }};
        set_stream_info_offset_steps(0, "", "as set", kAafSteps);
        static constexpr std::array<OffsetStep, 4> kCrfSteps = {{
            {1, 2000000u, 0, 2000000ul, "2,000,000 ns, the offset held, pushes nothing"},
            {2, 2010000u, 1, 2020834ul, "2,010,000 ns, a change, pushes once"},
            {3, 2010000u, 0, 2020834ul, "2,010,000 ns again modifies nothing and pushes nothing (5.4.5.2)"},
            {4, 2020834u, 1, 2041667ul, "2,020,834 ns, the value GET read, changes the stored offset and pushes once"},
        }};
        set_stream_info_offset_steps(static_cast<uint16_t>(kNstreamsTb), "CRF ", "applied, whole periods",
                                     kCrfSteps);
        axi_write(A_AAF_CTRL, aaf); axi_write(0x750, crf);
        drain_tx(20000); notify_clear();
    }

    // ---- (N10) the CRF Media Clock Input's counters (#529) ------------
    //! the cycle stamp of the i-th unsolicited GET_COUNTERS for {ty, ix}
    //! addressed to `to` (-1 when absent)
    long notify_ctr_when(const Ctlr& to, int ty, int ix, unsigned nth) {
        unsigned seen = 0;
        for (size_t i = 0; i < uns_log.size(); i++) {
            const std::vector<uint8_t>& f = uns_log[i];
            if (!aecp_is_unsolicited(f) || notify_cmd(f) != 0x0029
                || !notify_to(f, to) || f.size() < 42
                || ((static_cast<unsigned>(f[38]) << 8) | f[39]) != static_cast<unsigned>(ty)
                || ((static_cast<unsigned>(f[40]) << 8) | f[41]) != static_cast<unsigned>(ix))
                continue;
            if (seen++ == nth) return uns_log_when[i];
        }
        return -1;
    }
    //! KL_crf_rx raises its Table 5.22 source on the era wipe (the bind
    //! edge) and on every event or anomaly commit. The descriptor arbiter
    //! must hand it to the processor as {STREAM_INPUT, N_STREAMS}, and the
    //! scheduler must push GET_COUNTERS for that row to every registered
    //! controller at once, then at most once a second, and not again until
    //! something changes. TIMED LEG ONLY:
    //! at a real timebase a processor second outlasts the leg, and on the
    //! other legs the CRF sections before this one have already spent the
    //! row's first push. The bench lever raises the edge: no ACMP bind is
    //! needed to change the counters, and none happens on this leg.
    void prove_the_crf_input_counters_push_under_the_one_second_limit() {
        const int ix = CRF_LUID;
        notify_clear();
        crf_lever(true);                        // not bound -> bound: the wipe
        drain_tx(NOTIFY_WIN);
        ck("[NOTIFY-CRF] the CRF bind edge pushed GET_COUNTERS(STREAM_INPUT, N) "
           "to A", notify_count(0x0029, &CTL_A, 0x0005, ix), 1);
        ck("[NOTIFY-CRF] ...and to B", notify_count(0x0029, &CTL_B, 0x0005, ix), 1);
        //! a copy: the solicited GET_COUNTERS below can reallocate the log
        const std::vector<uint8_t> n1 = notify_last(0x0029, CTL_B, 0x0005, ix);
        ck("[NOTIFY-CRF] ...status SUCCESS with the full cdl-148 body",
           static_cast<long>(n1.size() >= 174 && aecp_status(n1) == 0
                  && notify_cdl(n1) == 148), 1);
        ck("[NOTIFY-CRF] ...claiming the Table 5.16 ten (0xF3F)",
           n1.empty() ? 0 : ctr_word(n1, 32), CRF_CTR_MASK);
        const std::vector<uint8_t> key = {0x00, 0x05, 0x00,
                                          static_cast<uint8_t>(ix)};
        const std::vector<uint8_t> g = aecp_xact_from(CTL_B, 0x0029, notify_sq++, key);
        ck("[NOTIFY-CRF] ...byte-identical from the body on to the solicited "
           "answer", static_cast<long>(notify_same_from(n1, g, 38)), 1);
        ck("[NOTIFY-CRF] ...and so is A's copy", static_cast<long>(notify_same_from(
               notify_last(0x0029, CTL_A, 0x0005, ix), g, 38)), 1);

        //! a second edge inside the same processor second: withheld, then
        //! released once, when the row's limiter opens
        const long t1 = notify_ctr_when(CTL_B, 0x0005, ix, 0);
        crf_lever(false);
        crf_lever(true);
        while (uns_log_cycle - t1 < 900L * kMsCycTb) drain_tx(10 * kMsCycTb);
        ck("[NOTIFY-CRF] a second change inside the second is WITHHELD",
           notify_count(0x0029, &CTL_B, 0x0005, ix), 1);
        while (uns_log_cycle - t1 < 1100L * kMsCycTb) drain_tx(10 * kMsCycTb);
        ck("[NOTIFY-CRF] ...and RELEASED exactly once after it",
           notify_count(0x0029, &CTL_B, 0x0005, ix), 2);
        const long t2 = notify_ctr_when(CTL_B, 0x0005, ix, 1);
        printf("  [i]    CRF row pushes to B %ld ms apart\n",
               (t1 >= 0 && t2 >= 0) ? (t2 - t1) / kMsCycTb : -1L);
        //! the log's cycle stamp stops outside drain_tx and await_aecp, so
        //! it skips the lever writes and the injected command between the
        //! two pushes (about 3 ms here): the floor sits that far below 1000
        ck("[NOTIFY-CRF] ...no earlier than one second after the first",
           static_cast<long>(t1 >= 0 && t2 - t1 >= 990L * kMsCycTb), 1);
        //! ...and then QUIET. The release must clear the row's pending bit:
        //! a row whose bit never clears pushes again each time its limiter
        //! reopens, forever, with no counter moving. Two more of the row's
        //! seconds with no change must bring no third push to either.
        while (uns_log_cycle - t2 < 2100L * kMsCycTb) drain_tx(10 * kMsCycTb);
        ck("[NOTIFY-CRF] ...and no further push to B in the next two seconds "
           "without a change", notify_count(0x0029, &CTL_B, 0x0005, ix), 2);
        ck("[NOTIFY-CRF] ...nor to A", notify_count(0x0029, &CTL_A, 0x0005, ix), 2);
        crf_lever(false);
    }

    // ---- (N6-N8c) GPTP-off is permanently ownerless (#116) -----------
    //
    // The retained software publication addresses are ABI landmarks only.
    // With GPTP_PLANE_EN_P=0 there is no runtime owner: maximal writes must
    // leave the CSR face, GET_AVB_INFO, GET_AS_PATH, validity verdict, and
    // unsolicited-notification detectors at the same ownerless state.
    void prove_the_ownerless_publication_faces_stay_ownerless() {
        constexpr uint16_t A_GM_LO = 0x624;
        constexpr uint16_t A_GM_HI = 0x628;
        constexpr uint16_t A_DOMAIN = 0x62C;
        constexpr uint16_t A_PDELAY = 0x6E4;
        constexpr uint16_t A_PARENT_LO = 0x730;
        constexpr uint16_t A_PARENT_HI = 0x734;
        constexpr uint16_t A_CLKV_CTRL = 0x778;
        constexpr uint16_t A_CLKV_STAT = 0x77C;
        constexpr uint16_t A_ASP_LO = 0x7DC;
        constexpr uint16_t A_ASP_HI = 0x7E0;
        constexpr uint16_t A_ASP_CMD = 0x7E4;
        const unsigned long gmchg_before = gm_changed_ctr();

        notify_clear();
        axi_write(A_GM_LO,     0xDEADBEEFu);
        axi_write(A_GM_HI,     0x01234567u);
        axi_write(A_DOMAIN,    0x000000FFu);
        axi_write(A_PDELAY,    0xFFFFFFFFu);
        axi_write(A_PARENT_LO, 0x89ABCDEFu);
        axi_write(A_PARENT_HI, 0x76543210u);
        axi_write(A_CLKV_CTRL, 0xFFFFFFFFu);
        axi_write(A_ASP_LO,    0x11111111u);
        axi_write(A_ASP_HI,    0xAABBCCDDu);
        axi_write(A_ASP_CMD,   0xFFFFFFFFu);
        drain_tx(NOTIFY_WIN);

        ck("[OWNERLESS] GM LO write is inert", axi_read(A_GM_LO), 0);
        ck("[OWNERLESS] GM HI write is inert", axi_read(A_GM_HI), 0);
        ck("[OWNERLESS] domain write is inert", axi_read(A_DOMAIN), 0);
        ck("[OWNERLESS] pdelay write is inert", axi_read(A_PDELAY), 0);
        ck("[OWNERLESS] parent LO write is inert", axi_read(A_PARENT_LO), 0);
        ck("[OWNERLESS] parent HI write is inert", axi_read(A_PARENT_HI), 0);
        ck("[OWNERLESS] CLKV control write is inert", axi_read(A_CLKV_CTRL), 0);
        ck("[OWNERLESS] AS path LO write is inert", axi_read(A_ASP_LO), 0);
        ck("[OWNERLESS] AS path HI write is inert", axi_read(A_ASP_HI), 0);
        ck("[OWNERLESS] AS path command/write is inert", axi_read(A_ASP_CMD), 0);

        const uint32_t clkv = axi_read(A_CLKV_STAT);
        ck("[OWNERLESS] timestamp uncertainty is permanent", clkv & 1u, 1);
        ck("[OWNERLESS] sync_ok remains clear", (clkv >> 1) & 1u, 0);
        ck("[OWNERLESS] retired no-lease bit remains clear",
           (clkv >> 2) & 1u, 0);
        ck("[OWNERLESS] software discontinuity cannot arm holdover",
           (clkv >> 3) & 1u, 0);
        ck("[OWNERLESS] retired lease count remains zero",
           (clkv >> 4) & 0xFFFu, 0);
        ck("[OWNERLESS] asCapable remains clear", (clkv >> 16) & 1u, 0);

        ck("[OWNERLESS] writes emit no GET_AVB_INFO notification",
           notify_count(0x0027, nullptr), 0);
        ck("[OWNERLESS] writes emit no GET_AS_PATH notification",
           notify_count(0x0028, nullptr), 0);
        ck("[OWNERLESS] writes emit no AVB_INTERFACE counter notification",
           notify_count(0x0029, nullptr, 0x0009, 0), 0);
        ck("[OWNERLESS] writes do not count a grandmaster change",
           gm_changed_ctr() - gmchg_before, 0);

        const std::vector<uint8_t> ga = {0x00, 0x09, 0x00, 0x00};
        const std::vector<uint8_t> avb =
            aecp_xact_from(CTL_A, 0x0027, notify_sq++, ga);
        uint64_t served_gm = 0;
        if (avb.size() >= 50)
            for (unsigned b = 42; b < 50; b++)
                served_gm = (served_gm << 8) | avb[b];
        const uint32_t served_pdelay = avb.size() >= 54
            ? (static_cast<uint32_t>(avb[50]) << 24) | (static_cast<uint32_t>(avb[51]) << 16)
              | (static_cast<uint32_t>(avb[52]) << 8) | static_cast<uint32_t>(avb[53])
            : 0xDEADBEEFu;
        ck("[OWNERLESS] solicited GET_AVB_INFO succeeds",
           avb.size() >= 58 ? aecp_status(avb) : -1, 0);
        ck("[OWNERLESS] GET_AVB_INFO grandmaster is zero", served_gm, 0);
        ck("[OWNERLESS] GET_AVB_INFO propagation delay is zero",
           served_pdelay, 0);
        ck("[OWNERLESS] GET_AVB_INFO domain is zero",
           avb.size() >= 58 ? avb[54] : 0xEE, 0);
        ck("[OWNERLESS] GET_AVB_INFO asCapable flag is clear",
           avb.size() >= 58 ? avb[55] & 1u : 0xEE, 0);

        const std::vector<uint8_t> gp(4, 0);
        const std::vector<uint8_t> path =
            aecp_xact_from(CTL_B, 0x0028, notify_sq++, gp);
        ck("[OWNERLESS] solicited GET_AS_PATH succeeds",
           path.size() >= 42 ? aecp_status(path) : -1, 0);
        ck("[OWNERLESS] GET_AS_PATH has the empty cdl",
           path.size() >= 42 ? notify_cdl(path) : 0, 16);
        ck("[OWNERLESS] GET_AS_PATH count is zero",
           path.size() >= 42
               ? ((static_cast<unsigned>(path[40]) << 8) | path[41]) : 0xEEEEu,
           0);
    }

    // ---- (N9) the departing-controller monitor (Milan 5.4.5.3) --------
    //! B goes silent after its last command; A keeps talking (a GET
    //! every 20 s re-arms A's monitor). The entity must probe B with
    //! CONTROLLER_AVAILABLE 30..60 s after B's last command, retry
    //! exactly once 250 ms later, then remove B and tell B alone.
    //! B SPEAKS ONCE HERE so the graded window has an exact reference.
    //! The monitor re-arms on any command from a registered controller,
    //! so t_b_last is then B's command and not an estimate: without it
    //! the reference was B's GET_AS_PATH several arms back, and every
    //! millisecond any later arm spends came straight out of the 30 s
    //! floor. That is a measurement bug in the harness, not a property
    //! of the device, and it bites silently - it only ever makes a
    //! conforming device look early.
    void prove_the_departing_controller_monitor(
            const std::vector<uint8_t>& fl0) {
        const std::vector<uint8_t> ga = {0x00, 0x09, 0x00, 0x00};
        aecp_xact_from(CTL_B, 0x0027, notify_sq++, ga);
        printf("  [i]    monitor arm: walking up to 70 s of processor time\n");
        notify_clear();
        const long t_b_last = uns_log_cycle;
        long t_a_poll = uns_log_cycle;
        long ms_walked = 0;
        while (ms_walked < 70000L) {
            drain_tx(NOTIFY_WIN);
            ms_walked = (uns_log_cycle - t_b_last) / kMsCycTb;
            if (uns_log_cycle - t_a_poll >= 20000L * kMsCycTb) {
                const std::vector<uint8_t> r = aecp_xact_from(CTL_A, 0x0027, notify_sq++, ga);
                if (aecp_status(r) != 0) printf("  [i]    A's poll failed at %ld ms\n", ms_walked);
                t_a_poll = uns_log_cycle;
            }
            if (notify_count(0x0025, &CTL_B) >= 1
                && ms_walked > (notify_when(0x0025, CTL_B, 0, false) - t_b_last) / kMsCycTb + 2000L)
                break;
        }
        const long p0 = notify_when(0x0003, CTL_B, 0, true);
        const long p1 = notify_when(0x0003, CTL_B, 1, true);
        const long p2 = notify_when(0x0003, CTL_B, 2, true);
        const long d0 = notify_when(0x0025, CTL_B, 0, false);
        printf("  [i]    CONTROLLER_AVAILABLE to B at %ld ms, retry at %ld ms, "
               "DEREGISTER push at %ld ms (after B's last command)\n",
               p0 >= 0 ? (p0 - t_b_last) / kMsCycTb : -1L,
               p1 >= 0 ? (p1 - t_b_last) / kMsCycTb : -1L,
               d0 >= 0 ? (d0 - t_b_last) / kMsCycTb : -1L);
        ck("[NOTIFY-T] the entity ORIGINATED a CONTROLLER_AVAILABLE command to B",
           static_cast<long>(p0 >= 0), 1);
        ck("[NOTIFY-T] ...30 s to 60 s after B's last command",
           static_cast<long>(p0 >= 0 && (p0 - t_b_last) >= 30000L * kMsCycTb
                  && (p0 - t_b_last) <= 60000L * kMsCycTb), 1);
        ck("[NOTIFY-T] ...addressed to B (dst MAC, target_entity_id) from "
           "this entity (controller_entity_id), an AEM_COMMAND with cdl 12",
           static_cast<long>(p0 >= 0 && [&]{
               for (size_t i = 0; i < uns_log.size(); i++)
                   if (uns_log_when[i] == p0)
                       return aecp_is_originated(uns_log[i])
                           && notify_cdl(uns_log[i]) == 12
                           && uns_log[i].size() >= 60;
               return false; }()), 1);
        ck("[NOTIFY-T] exactly ONE retry (IEEE 9.3.6: retried is a bit)",
           static_cast<long>(p1 >= 0 && p2 < 0), 1);
        //! the originator times its 250 ms from ITS transmit; the trunk sees
        //! that plus the difference of two slot-to-wire latencies, so the
        //! wire interval sits a few hundred microseconds either side of it
        printf("  [i]    probe-to-retry wire interval: %ld cycles = %.3f ms\n",
               (p0 >= 0 && p1 >= 0) ? (p1 - p0) : -1L,
               (p0 >= 0 && p1 >= 0) ? static_cast<double>(p1 - p0) / kMsCycTb : -1.0);
        ck("[NOTIFY-T] ...250 ms after the first on the wire (the 9.3.6 "
           "timeout, within 5 ms of it)",
           static_cast<long>(p1 >= 0 && (p1 - p0) >= 245L * kMsCycTb
                  && (p1 - p0) <= 255L * kMsCycTb), 1);
        ck("[NOTIFY-T] silence removes B: unsolicited DEREGISTER_UNSOLICITED_"
           "NOTIFICATION to B", notify_count(0x0025, &CTL_B), 1);
        ck("[NOTIFY-T] ...within 1 s of the retry",
           static_cast<long>(d0 >= 0 && p1 >= 0 && d0 > p1
                  && (d0 - p1) <= 1000L * kMsCycTb), 1);
        ck("[NOTIFY-T] ...and to B ONLY (Table 5.22: 'this controller only')",
           notify_count(0x0025, &CTL_A), 0);
        ck("[NOTIFY-T] A, which kept talking, was never probed",
           notify_when(0x0003, CTL_A, 0, true) < 0 ? 1L : 0L, 1);
        // The monitor just probed and evicted B, but exports no CSR count.
        // #548 pins the retained ABI word through the real AXI-Lite path.
        ck("[NOTIFY-T] CTLR_DIAG (0x6F4) is STRUCTURAL ZERO after controller traffic",
           axi_read(0x6F4), 0);
        //! B is gone: A's next change has nobody to tell
        notify_clear();
        const std::vector<uint8_t> sA4 = notify_set_name(CTL_A, "Notify-A4", notify_sq++);
        ck("[NOTIFY-T] a change from A after B's removal is SUCCESS",
           sA4.size() >= 110 ? aecp_status(sA4) : -1, 0);
        drain_tx(NOTIFY_WIN);
        ck("[NOTIFY-T] ...and pushes nothing: the registry no longer holds B",
           notify_count(0x0010, nullptr), 0);
        //! ...and B may come back
        const std::vector<uint8_t> rB2 = aecp_xact_from(CTL_B, 0x0024, notify_sq++, fl0);
        ck("[NOTIFY-T] B re-registers after its removal (SUCCESS)",
           aecp_status(rB2), 0);
        notify_clear();
        const std::vector<uint8_t> sA5 = notify_set_name(CTL_A, "Notify-A5", notify_sq++);
        drain_tx(NOTIFY_WIN);
        ck("[NOTIFY-T] ...and hears A's next change, sequence restarted at 0",
           static_cast<long>(sA5.size() >= 110 && aecp_status(sA5) == 0
                  && notify_count(0x0010, &CTL_B) == 1
                  && notify_seq(notify_last(0x0010, CTL_B)) == 0), 1);
    }

    // ---- (N10) deregistration, and the restore --------------------------
    void deregister_both_controllers_and_restore_the_name(
            const std::vector<uint8_t>& g0, const char* name0) {
        const std::vector<uint8_t> dB = aecp_xact_from(CTL_B, 0x0025, notify_sq++, {});
        ck("[NOTIFY] DEREGISTER from B answers SUCCESS", aecp_status(dB), 0);
        notify_clear();
        const std::vector<uint8_t> sA = notify_set_name(CTL_A, "Notify-A9", notify_sq++);
        ck("[NOTIFY] a change from A with B gone is SUCCESS",
           sA.size() >= 110 ? aecp_status(sA) : -1, 0);
        drain_tx(NOTIFY_WIN);
        ck("[NOTIFY] ...and pushes nothing: A is the requester, B is gone",
           notify_count(0x0010, nullptr), 0);
        const std::vector<uint8_t> dA = aecp_xact_from(CTL_A, 0x0025, notify_sq++, {});
        ck("[NOTIFY] DEREGISTER from A answers SUCCESS", aecp_status(dA), 0);
        const std::vector<uint8_t> s0 = notify_set_name(CTL_A, name0, notify_sq++);
        ck("[NOTIFY] the shipped entity_name is restored",
           static_cast<long>(s0.size() >= 110 && aecp_status(s0) == 0
                  && memcmp(s0.data() + 46, g0.data() + 46, 64) == 0), 1);
        notify_clear();
    }

    // ======================================================================
    //  [GSI] #508: the Stream Input fields the processor owns, end to end
    // ======================================================================
    //  At processor pin a8f8ce81 (its issues 43 and 49) the processor serves
    //  a Stream Input's probing_status and acmp_status (Milan 5.3.8.6) from
    //  its ACMP listener's committed record, and its msrp_failure_code and
    //  msrp_failure_bridge_id (Milan 5.3.8.8) from its SRP registrar. It never
    //  asks this fabric for those words, and milan_datapath no longer answers
    //  them. This section drives the real transitions through the real
    //  wiring - ACMP and MSRP frames on the MAC RX port, AECP from two
    //  registered controllers, every answer taken off the MAC TX trunk - on
    //  this leg's shipping AX 1x1 shape, whose two sinks are the AAF input (0)
    //  and the CRF input (1):
    //    G0  DISABLED before any bind; a missing descriptor answers
    //        NO_SUCH_DESCRIPTOR with the zero body;
    //    G1  a bind is ACTIVE at once with acmp_status 0: the bind sends its
    //        probe (Milan 5.5.3.5.3). The duplicate probe announces nothing;
    //    G2  the second unanswered probe is ACTIVE, LISTENER_TALKER_TIMEOUT;
    //        an error answer on the other sink is ACTIVE with that status;
    //    G3  the retry with no discovered talker is PASSIVE (5.5.3.5.29);
    //    G4  an unbind is DISABLED; a successful probe is COMPLETED;
    //    G5  a registered Talker Failed carries its FailureCode and its full
    //        64-bit BridgeID into the sink it names, distinct per sink;
    //    G6  an unchanged refresh announces nothing;
    //    G7  a changed FailureInformation changes that sink alone, once;
    //    G8  withdrawal pushes twice per controller: registrar withdrawal,
    //        then settlement teardown to PASSIVE, both with cleared failure;
    //    G9  STOP_STREAMING pushes its own response, never to the requester
    //        (Milan 5.4.5.2), and its started/stopped change one
    //        GET_STREAM_INFO to each controller, the requester included
    //        (Table 5.22, 5.4.5.1; processor issue #192);
    //    G10 a reset returns both sinks to DISABLED with nothing carried;
    //    G11 #790: stream_id, stream_dest_mac, stream_vlan_id and their
    //        three Table 5.9 flags only while settled (5.4.2.10.1): bound
    //        and probing before the first answer, settled, back in
    //        PROBING_PASSIVE after TMR_NO_TK with the settled stream still
    //        in the binding view, and unbound, on sink 0 after G10. No
    //        controller is registered after that reset, so G11 grades the
    //        solicited answers.
    //  Each named change pushes once to both registered controllers; G8 has
    //  two changes and grades both pushes to each controller. Its first push
    //  already reads PASSIVE: the owners are read live, after teardown.
    //  Both bodies equal the solicited answer. gsi_mutants.py requires the
    //  named checks to fail, including an extra withdrawal push in G8.
    //
    //  THE SECTION OWNS THE MAC PORTS. One RX queue and one TX accumulator
    //  carry every frame it sends and every frame the entity sends, so a
    //  PROBE_TX or a push that leaves while a command is pending is never a
    //  fragment some other waiter dropped. No CSR is touched between G0 and
    //  G10: an AXI access clocks the model without watching the trunk.
    // ======================================================================
    //! the talker every bind names. This leg plays no ADP for it, so the
    //! listener's discovery never sees it and a retry falls to PASSIVE.
    static constexpr uint8_t kGsiTalkerEid[8] = {
        0x02,0x11,0x22,0xFF,0xFE,0x33,0x44,0x55};
    //! the AX 1x1 shape's two sinks, the AAF input and the CRF input: the
    //! section runs on that leg alone and refuses any other shape
    static constexpr int kGsiSinks = 2;
    //! Milan 5.3.8.6 probing_status codes
    static constexpr unsigned kPbDisabled = 0;
    static constexpr unsigned kPbPassive = 1;
    static constexpr unsigned kPbActive = 2;
    static constexpr unsigned kPbCompleted = 3;
    //! the IEEE 1722.1 Table 8-3 ACMP status codes the section plays or reads
    static constexpr unsigned kAcmpDestMacFail = 3;   // TALKER_DEST_MAC_FAIL
    static constexpr unsigned kAcmpTimeout = 7;       // LISTENER_TALKER_TIMEOUT
    //! AEM status NO_SUCH_DESCRIPTOR (IEEE 1722.1 Table 7-126)
    static constexpr long kAemNoSuchDescriptor = 2;
    //! A sink's stream and the FailureInformation its Talker Failed carries.
    //! Every value differs between the two sinks, so an answer read from the
    //! wrong sink cannot pass a check on the right one.
    struct GsiSink {
        uint64_t sid;
        uint64_t dmac;
        uint64_t bridge;
        unsigned code;
    };
    static constexpr GsiSink kGsiSink[2] = {
        {0x0211223344550000ull, 0x91E0F000A000ull, 0x0123456789ABCDEFull, 1},
        {0x0211223344550001ull, 0x91E0F000A001ull, 0xFEDCBA9876543210ull, 2}};
    //! G7's replacement FailureInformation for sink 1
    static constexpr uint64_t kGsiBridgeB = 0x0F1E2D3C4B5A6978ull;
    static constexpr unsigned kGsiCodeB = 8;
    //! a window a push reaches both controllers in: the measured command to
    //! push latency is about 2,600 cycles per frame at this leg's clock
    static constexpr long kGsiWinMs = 100;

    std::deque<std::vector<uint8_t> > gsi_rx_q;
    size_t gsi_rx_beat = 0;
    int gsi_rx_gap = 0;
    std::vector<uint8_t> gsi_tx_cur;
    //! solicited AEM answers, keyed by sequence_id
    std::map<uint16_t, std::vector<uint8_t> > gsi_resp;
    //! ACMP answers the listener sent, keyed (message_type << 8) | sink
    std::map<unsigned, std::vector<uint8_t> > gsi_acmp_rsp;
    //! ...and the uns_log_cycle their last byte left at, same key (#653)
    std::map<unsigned, long> gsi_acmp_when;
    //! the uns_log_cycle the last beat of the latest RX frame was taken at,
    //! and that frame's subtype byte
    long gsi_rx_last = -1;
    uint8_t gsi_rx_last_sub = 0;
    std::array<std::vector<uint8_t>, kGsiSinks> gsi_probe;
    std::array<long, kGsiSinks> gsi_probes{};
    //! the Talker Failed the bridge declares on each sink's stream, if any:
    //! re-declared after every DUT LeaveAll, as a bridge port does
    std::array<bool, kGsiSinks> gsi_tf_on{};
    std::array<uint64_t, kGsiSinks> gsi_tf_bridge{};
    std::array<unsigned, kGsiSinks> gsi_tf_code{};
    long gsi_leave_alls = 0;
    uint16_t gsi_sq = 0x5080;
    uint16_t gsi_acmp_sq = 0x0800;

    static uint64_t gsi_be(const std::vector<uint8_t>& f, size_t off, int n) {
        uint64_t v = 0;
        for (int i = 0; i < n; i++) v = (v << 8) | f[off + static_cast<size_t>(i)];
        return v;
    }
    static void gsi_put(std::vector<uint8_t>& f, size_t off, uint64_t v, int n) {
        for (int i = 0; i < n; i++)
            f[off + static_cast<size_t>(i)] = static_cast<uint8_t>(v >> (8 * (n - 1 - i)));
    }

    //! Present the head of the RX queue, little lane order with a true keep.
    void gsi_drive_rx() {
        if (gsi_rx_q.empty() || gsi_rx_gap > 0) {
            dut->s_axis_mac_rx_tvalid = 0;
            dut->s_axis_mac_rx_tlast = 0;
            return;
        }
        const std::vector<uint8_t>& f = gsi_rx_q.front();
        const size_t beats = (f.size() + 7) / 8;
        uint64_t d = 0;
        uint8_t k = 0;
        for (size_t i = 0; i < 8; i++) {
            const size_t o = gsi_rx_beat * 8 + i;
            if (o < f.size()) {
                d |= static_cast<uint64_t>(f[o]) << (8 * i);
                k = static_cast<uint8_t>(k | (1u << i));
            }
        }
        dut->s_axis_mac_rx_tdata = d;
        dut->s_axis_mac_rx_tkeep = k;
        dut->s_axis_mac_rx_tvalid = 1;
        dut->s_axis_mac_rx_tlast = (gsi_rx_beat + 1 == beats) ? 1 : 0;
    }

    //! One clock with both MAC ports owned by the section.
    void gsi_tick() {
#ifdef STREAM_COUNTERS_TB
        counter_watch();
#endif
        gsi_drive_rx();
        dut->m_axis_mac_tx_tready = 1;
        lo();
        const bool rx_acc = dut->s_axis_mac_rx_tvalid && dut->s_axis_mac_rx_tready;
        if (dut->m_axis_mac_tx_tvalid) {
            for (int l = 0; l < 8; l++)
                if ((dut->m_axis_mac_tx_tkeep >> l) & 1)
                    gsi_tx_cur.push_back(static_cast<uint8_t>(dut->m_axis_mac_tx_tdata >> (8 * l)));
            if (dut->m_axis_mac_tx_tlast) {
                gsi_tx_frame();
                gsi_tx_cur.clear();
            }
        }
        hi();
        unb_watch();
        uns_log_cycle++;
        if (rx_acc) {
            if (++gsi_rx_beat * 8 >= gsi_rx_q.front().size()) {
                gsi_rx_last_sub = gsi_rx_q.front()[14];
                gsi_rx_q.pop_front();
                gsi_rx_beat = 0;
                gsi_rx_gap = 16;
                gsi_rx_last = uns_log_cycle;
            }
        } else if (gsi_rx_gap > 0) {
            gsi_rx_gap--;
        }
    }
    void gsi_ms(long ms) {
        for (long n = 0; n < ms * kMsCycTb; n++) gsi_tick();
    }

    //! Every frame the entity sends, filed where the section reads it.
    void gsi_tx_frame() {
        const std::vector<uint8_t>& f = gsi_tx_cur;
#ifdef STREAM_COUNTERS_TB
        counter_departed(f);
#endif
        if (f.size() >= 18 && gsi_be(f, 12, 2) == 0x22EA) {
            gsi_on_mrpdu(f);
            return;
        }
        if (f.size() < 38 || gsi_be(f, 12, 2) != 0x22F0) return;
        if (f[14] == 0xFC && f.size() >= 70) {
            const unsigned msg = f[15] & 0x0Fu;
            const unsigned luid = static_cast<unsigned>(gsi_be(f, 52, 2));
            if (luid >= static_cast<unsigned>(kGsiSinks)) return;
            if (msg == 0x0) {                        // CONNECT_TX_COMMAND = PROBE_TX
                gsi_probe[luid] = f;
                gsi_probes[luid]++;
            } else {
                gsi_acmp_rsp[(msg << 8) | luid] = f;
                gsi_acmp_when[(msg << 8) | luid] = uns_log_cycle;
            }
        } else if (f[14] == 0xFB) {
            if (aecp_is_unsolicited(f) || aecp_is_originated(f)) {
                uns_log.push_back(f);
                uns_log_when.push_back(uns_log_cycle);
            } else {
                gsi_resp[static_cast<uint16_t>(gsi_be(f, 34, 2))] = f;
            }
        } else if (f[14] == 0xFA && f.size() >= 54) {
            aidx_on_adpdu(f);
        }
    }

    //! [AIDX] #858: every ADPDU the entity sends, filed here so the section's
    //! oracle is the wire and never the processor. message_type (byte 15
    //! [3:0], IEEE 1722.1-2021 6.2.1.5) 0 is ENTITY_AVAILABLE and 1 ENTITY_
    //! DEPARTING; available_index is ADPDU octets 50..53 (6.2.1, 6.2.2.15).
    long aidx_avail_n = 0;
    long aidx_depart_n = 0;
    uint32_t aidx_last_avail = 0;
    uint32_t aidx_last_depart = 0;
    void aidx_on_adpdu(const std::vector<uint8_t>& f) {
        const unsigned msg = f[15] & 0x0Fu;
        const uint32_t idx = static_cast<uint32_t>(gsi_be(f, 50, 4));
        if (msg == 0) {
            aidx_avail_n++;
            aidx_last_avail = idx;
        } else if (msg == 1) {
            aidx_depart_n++;
            aidx_last_depart = idx;
        }
    }

    //! A DUT LeaveAll (802.1Q 10.7.5.20) ages the bridge's registrations in
    //! the DUT; the bridge port re-declares what it declares, as any bridge
    //! does, so a G-phase never meets an expiry it did not stage.
    void gsi_on_mrpdu(const std::vector<uint8_t>& f) {
        bool leave_all = false;
        size_t off = 15;                             // after ProtocolVersion
        while (off + 6 <= f.size() && !(f[off] == 0 && f[off + 1] == 0)) {
            if ((gsi_be(f, off + 4, 2) >> 13) != 0) leave_all = true;
            off += 4 + gsi_be(f, off + 2, 2);
        }
        if (!leave_all) return;
        gsi_leave_alls++;
        for (int s = 0; s < kGsiSinks; s++)
            if (gsi_tf_on[static_cast<size_t>(s)])
                gsi_rx_q.push_back(gsi_talker_failed(s, 1));
    }

    //! One AEM command from controller `c`, answered through the section's
    //! ports; empty when no answer came.
    std::vector<uint8_t> gsi_xact(const Ctlr& c, uint16_t cmd,
                                  const std::vector<uint8_t>& pl) {
        const uint16_t sq = gsi_sq++;
        gsi_resp.erase(sq);
        gsi_rx_q.push_back(aecp_request(cmd, sq, pl, c));
        for (long n = 0; n < 200000 && gsi_resp.count(sq) == 0; n++) gsi_tick();
        const auto it = gsi_resp.find(sq);
        if (it == gsi_resp.end()) return std::vector<uint8_t>();
        std::vector<uint8_t> r = std::move(it->second);
        gsi_resp.erase(it);
        return r;
    }
    std::vector<uint8_t> gsi_get(const Ctlr& c, int ix) {
        const std::vector<uint8_t> key = {0x00, 0x05, 0x00, static_cast<uint8_t>(ix)};
        return gsi_xact(c, 0x000F, key);
    }

    //! One ACMPDU (IEEE 1722.1 8.2.1) from controller A: `msg` for this
    //! entity's sink `luid`, naming the talker's source `tuid`.
    std::vector<uint8_t> gsi_acmp(uint8_t msg, int luid, uint16_t tuid) {
        std::vector<uint8_t> f(70, 0);
        gsi_put(f, 0, 0x91E0F0010000ull, 6);
        memcpy(f.data() + 6, CTL_A.mac, 6);
        f[12] = 0x22; f[13] = 0xF0; f[14] = 0xFC; f[15] = msg;
        f[17] = 44;                                  // control_data_length
        memcpy(f.data() + 26, CTL_A.eid, 8);         // @12 controller_entity_id
        memcpy(f.data() + 34, kGsiTalkerEid, 8);     // @20 talker_entity_id
        memcpy(f.data() + 42, NOTIFY_OWN_EID, 8);    // @28 listener = this entity
        gsi_put(f, 50, tuid, 2);                     // @36 talker_unique_id
        gsi_put(f, 52, static_cast<uint64_t>(luid), 2);  // @38 listener_unique_id
        gsi_put(f, 62, gsi_acmp_sq++, 2);            // @48 sequence_id
        return f;
    }
    void gsi_bind(int luid, uint16_t tuid) { gsi_rx_q.push_back(gsi_acmp(0x06, luid, tuid)); }
    void gsi_unbind(int luid, uint16_t tuid) { gsi_rx_q.push_back(gsi_acmp(0x08, luid, tuid)); }

    //! The talker's CONNECT_TX_RESPONSE to sink `luid`'s last PROBE_TX: the
    //! probe echoed, since the listener matches its controller, talker,
    //! unique ids and sequence_id (Milan 5.5.3.5.18), with `status` and, on
    //! SUCCESS, the stream the sink settles on at VLAN 2.
    void gsi_answer_probe(int luid, unsigned status) {
        std::vector<uint8_t> f = gsi_probe[static_cast<size_t>(luid)];
        if (f.size() < 70) return;                   // no probe: its check fails
        f.resize(70);
        gsi_put(f, 0, 0x91E0F0010000ull, 6);
        gsi_put(f, 6, 0x021122334455ull, 6);
        f[15] = 0x01;                                // CONNECT_TX_RESPONSE
        f[16] = static_cast<uint8_t>(status << 3);
        f[17] = 44;
        if (status == 0) {
            gsi_put(f, 18, kGsiSink[luid].sid, 8);   // @4  stream_id
            gsi_put(f, 54, kGsiSink[luid].dmac, 6);  // @40 stream_dest_mac
            gsi_put(f, 66, 2, 2);                    // @52 stream_vlan_id
        }
        gsi_rx_q.push_back(f);
    }

    //! A Talker Failed MRPDU from the bridge port (802.1Q 35.2.2.8): one
    //! value for sink `s`'s stream at {its DA, VID 2}, class A TSpec, with
    //! the FailureInformation the section holds for that sink, and event
    //! `ev` (0 New, 1 JoinIn, 5 Lv).
    std::vector<uint8_t> gsi_talker_failed(int s, int ev) {
        const size_t z = static_cast<size_t>(s);
        std::vector<uint8_t> f(15 + 43 + 2, 0);
        gsi_put(f, 0, 0x0180C200000Eull, 6);
        gsi_put(f, 6, 0x020B2100000Eull, 6);
        gsi_put(f, 12, 0x22EA, 2);                   // [14] ProtocolVersion 0
        f[15] = 2;                                   // AttributeType Talker Failed
        f[16] = 34;                                  // AttributeLength
        gsi_put(f, 17, 2 + 34 + 1 + 2, 2);           // AttributeListLength
        gsi_put(f, 19, 1, 2);                        // one value, no LeaveAll
        gsi_put(f, 21, kGsiSink[s].sid, 8);
        gsi_put(f, 29, kGsiSink[s].dmac, 6);
        gsi_put(f, 35, 2, 2);                        // VLAN identifier
        gsi_put(f, 37, 224, 2);                      // MaxFrameSize
        gsi_put(f, 39, 1, 2);                        // MaxIntervalFrames
        f[41] = 0x70;                                // priority 3, rank 1
        gsi_put(f, 42, 500000, 4);                   // AccumulatedLatency
        gsi_put(f, 46, gsi_tf_bridge[z], 8);         // FailureInformation BridgeID
        f[54] = static_cast<uint8_t>(gsi_tf_code[z]);    // ...FailureCode
        f[55] = static_cast<uint8_t>(ev * 36);       // ThreePackedEvents
        return f;                                    // [56..59] the two EndMarks
    }
    void gsi_declare(int s, uint64_t bridge, unsigned code, int ev) {
        const size_t z = static_cast<size_t>(s);
        gsi_tf_on[z] = true;
        gsi_tf_bridge[z] = bridge;
        gsi_tf_code[z] = code;
        gsi_rx_q.push_back(gsi_talker_failed(s, ev));
    }
    void gsi_withdraw(int s) {
        gsi_rx_q.push_back(gsi_talker_failed(s, 5));
        gsi_tf_on[static_cast<size_t>(s)] = false;
    }

    // ---- the readers: the GET_STREAM_INFO offsets the microcode lays ------
    //! probing_status/acmp_status at @76 (frame 90); an absent answer reads
    //! a value no state has, so a check on it fails rather than passes.
    static unsigned gsi_pb(const std::vector<uint8_t>& g) {
        return g.size() > 90 ? static_cast<unsigned>(g[90] >> 5) : 0xFFu;
    }
    static unsigned gsi_as(const std::vector<uint8_t>& g) {
        return g.size() > 90 ? static_cast<unsigned>(g[90] & 0x1F) : 0xFFu;
    }
    static unsigned gsi_code(const std::vector<uint8_t>& g) {   // @58, frame 72
        return g.size() > 72 ? g[72] : 0xFFFFu;
    }
    static uint64_t gsi_bridge(const std::vector<uint8_t>& g) { // @60, frame 74
        return g.size() > 81 ? gsi_be(g, 74, 8) : ~0ull;
    }
    //! a Milan Table 5.9 flag: `byte` of the big-endian dword at frame 42
    static unsigned gsi_flag(const std::vector<uint8_t>& g, size_t byte, unsigned mask) {
        return (g.size() > byte && (g[byte] & mask) != 0) ? 1u : 0u;
    }

    //! One sink's answer against the state it must be in.
    void gsi_ck_state(const char* tag, const std::vector<uint8_t>& g,
                      unsigned pb, unsigned as) {
        char w[200];
        snprintf(w, sizeof w, "%s: GET_STREAM_INFO SUCCESS at cdl 68", tag);
        ck(w, static_cast<long>(aecp_status(g) == 0 && g.size() >= 94
                                && notify_cdl(g) == 68), 1);
        snprintf(w, sizeof w, "%s: probing_status", tag);
        ck(w, gsi_pb(g), pb);
        snprintf(w, sizeof w, "%s: acmp_status", tag);
        ck(w, gsi_as(g), as);
    }
    //! ...and against the failure it must (or must not) carry.
    void gsi_ck_failure(const char* tag, const std::vector<uint8_t>& g,
                        bool failed, uint64_t bridge, unsigned code) {
        char w[200];
        snprintf(w, sizeof w, "%s: MSRP_FAILURE_VALID", tag);
        ck(w, gsi_flag(g, 42, 0x08), failed ? 1 : 0);
        snprintf(w, sizeof w, "%s: REGISTERING_FAILED", tag);
        ck(w, gsi_flag(g, 45, 0x40), failed ? 1 : 0);
        snprintf(w, sizeof w, "%s: msrp_failure_code", tag);
        ck(w, gsi_code(g), code);
        snprintf(w, sizeof w, "%s: msrp_failure_bridge_id", tag);
        ck(w, gsi_bridge(g), bridge);
    }
    //! The pushes a transition owes sink `ix`: exactly `n` unsolicited
    //! GET_STREAM_INFO to EACH registered controller since the last clear,
    //! and, when there is one, B's last byte-identical from the body on to
    //! the solicited answer B reads now. Returns that answer.
    std::vector<uint8_t> gsi_ck_pushes(const char* tag, int ix, long n) {
        char w[200];
        snprintf(w, sizeof w, "%s: unsolicited GET_STREAM_INFO(sink %d) to A", tag, ix);
        ck(w, notify_count(0x000F, &CTL_A, 0x0005, ix), n);
        snprintf(w, sizeof w, "%s: unsolicited GET_STREAM_INFO(sink %d) to B", tag, ix);
        ck(w, notify_count(0x000F, &CTL_B, 0x0005, ix), n);
        const std::vector<uint8_t> last = notify_last(0x000F, CTL_B, 0x0005, ix);
        const std::vector<uint8_t> g = gsi_get(CTL_B, ix);
        if (n > 0) {
            snprintf(w, sizeof w, "%s: the push equals the solicited answer from the body on", tag);
            ck(w, static_cast<long>(notify_same_from(last, g, 38)), 1);
        }
        return g;
    }
    //! The ACMP answer the listener sent for `msg` on sink `luid` was SUCCESS.
    void gsi_ck_acmp_ok(const char* tag, unsigned msg, int luid) {
        const auto it = gsi_acmp_rsp.find((msg << 8) | static_cast<unsigned>(luid));
        char w[200];
        snprintf(w, sizeof w, "%s: the ACMP response is SUCCESS", tag);
        ck(w, (it != gsi_acmp_rsp.end()) ? static_cast<long>(it->second[16] >> 3) : -1L, 0);
    }

    // ---- G0: nothing bound, and a descriptor that does not exist ----------
    void gsi_g0_before_any_bind() {
        for (int s = 0; s < kGsiSinks; s++) {
            char tag[64];
            snprintf(tag, sizeof tag, "[GSI] G0 sink %d unbound", s);
            const std::vector<uint8_t> g = gsi_get(CTL_A, s);
            gsi_ck_state(tag, g, kPbDisabled, 0);
            gsi_ck_failure(tag, g, false, 0, 0);
        }
        const std::vector<uint8_t> m = gsi_get(CTL_A, kGsiSinks);
        ck("[GSI] G0 a missing STREAM_INPUT answers NO_SUCH_DESCRIPTOR", aecp_status(m),
           kAemNoSuchDescriptor);
        ck("[GSI] G0 ...with the full cdl-68 body", m.size() >= 94 ? notify_cdl(m) : 0, 68);
        ck("[GSI] G0 ...every field zero, the processor's included",
           static_cast<long>(m.size() >= 94
                             && std::all_of(m.begin() + 42, m.begin() + 94,
                                            [](uint8_t b) { return b == 0; })), 1);
    }

    // ---- G1/G2: sink 0 bound to a talker that never answers ---------------
    void gsi_g1_g2_sink0_probes_unanswered() {
        notify_clear();
        const long t_bind = uns_log_cycle;
        gsi_bind(0, 0);
        gsi_ms(kGsiWinMs);
        gsi_ck_acmp_ok("[GSI] G1 sink 0 BIND_RX", 0x07, 0);
        ck("[GSI] G1 sink 0 the bind sent its PROBE_TX", gsi_probes[0], 1);
        const std::vector<uint8_t> g1 = gsi_ck_pushes("[GSI] G1 sink 0 bound", 0, 1);
        gsi_ck_state("[GSI] G1 sink 0 bound", g1, kPbActive, 0);
        ck("[GSI] G1 sink 0 bound: BOUND", gsi_flag(g1, 42, 0x04), 1);
        gsi_ck_failure("[GSI] G1 sink 0 bound", g1, false, 0, 0);
        const std::vector<uint8_t> o1 = gsi_get(CTL_A, 1);
        gsi_ck_state("[GSI] G1 sink 1 untouched by sink 0's bind", o1, kPbDisabled, 0);

        notify_clear();
        while (uns_log_cycle - t_bind < 300L * kMsCycTb) gsi_tick();
        ck("[GSI] G1 sink 0 the probe timeout sent the duplicate PROBE_TX", gsi_probes[0], 2);
        gsi_ck_pushes("[GSI] G1 sink 0 duplicate probe (no status change)", 0, 0);

        notify_clear();
        while (uns_log_cycle - t_bind < 550L * kMsCycTb) gsi_tick();
        const std::vector<uint8_t> g2 =
            gsi_ck_pushes("[GSI] G2 sink 0 two probes unanswered", 0, 1);
        gsi_ck_state("[GSI] G2 sink 0 two probes unanswered", g2, kPbActive, kAcmpTimeout);
        gsi_ck_failure("[GSI] G2 sink 0 two probes unanswered", g2, false, 0, 0);
    }

    // ---- G2: sink 1's probe answered with an error, beside sink 0 ---------
    //! Returns the cycle of sink 1's error answer (its retry timer's origin).
    long gsi_g2_sink1_probe_refused() {
        notify_clear();
        gsi_bind(1, 1);
        gsi_ms(kGsiWinMs);
        gsi_ck_acmp_ok("[GSI] G2 sink 1 BIND_RX", 0x07, 1);
        ck("[GSI] G2 sink 1 the bind sent its PROBE_TX", gsi_probes[1], 1);
        gsi_ck_pushes("[GSI] G2 sink 1 bound", 1, 1);
        gsi_ck_pushes("[GSI] G2 sink 0 untouched by sink 1's bind", 0, 0);

        notify_clear();
        const long t_err = uns_log_cycle;
        gsi_answer_probe(1, kAcmpDestMacFail);
        gsi_ms(kGsiWinMs);
        const std::vector<uint8_t> g1 = gsi_ck_pushes("[GSI] G2 sink 1 probe refused", 1, 1);
        gsi_ck_state("[GSI] G2 sink 1 probe refused", g1, kPbActive, kAcmpDestMacFail);
        //! the two sinks now hold DIFFERENT acmp_status values: a response
        //! built from the wrong sink's record fails one of these two
        const std::vector<uint8_t> g0 = gsi_get(CTL_A, 0);
        gsi_ck_state("[GSI] G2 sink 0 beside sink 1's refusal", g0, kPbActive, kAcmpTimeout);
        return t_err;
    }

    // ---- G3: the retry with no discovered talker is PASSIVE ---------------
    void gsi_g3_retries_fall_to_passive(long t_bind0, long t_err1) {
        notify_clear();
        //! sink 0's retry timer started at its second timeout (400 ms),
        //! sink 1's at its refusal: each falls on its own T-ACMP-RETRY
        while (uns_log_cycle - t_bind0 < 4550L * kMsCycTb) gsi_tick();
        const std::vector<uint8_t> g0 = gsi_ck_pushes("[GSI] G3 sink 0 retry, talker never seen", 0, 1);
        gsi_ck_state("[GSI] G3 sink 0 retry, talker never seen", g0, kPbPassive, 0);
        ck("[GSI] G3 sink 0 no talker was discovered, so no new PROBE_TX", gsi_probes[0], 2);
        notify_clear();
        while (uns_log_cycle - t_err1 < 4150L * kMsCycTb) gsi_tick();
        const std::vector<uint8_t> g1 = gsi_ck_pushes("[GSI] G3 sink 1 retry, talker never seen", 1, 1);
        gsi_ck_state("[GSI] G3 sink 1 retry, talker never seen", g1, kPbPassive, 0);
        gsi_ck_pushes("[GSI] G3 sink 0 quiet while sink 1 retries", 0, 0);
    }

    // ---- G4: unbind, then the probes that succeed -------------------------
    void gsi_g4_unbind_then_settle() {
        notify_clear();
        gsi_unbind(0, 0);
        gsi_ms(kGsiWinMs);
        gsi_ck_acmp_ok("[GSI] G4 sink 0 UNBIND_RX", 0x09, 0);
        const std::vector<uint8_t> u = gsi_ck_pushes("[GSI] G4 sink 0 unbound", 0, 1);
        gsi_ck_state("[GSI] G4 sink 0 unbound", u, kPbDisabled, 0);
        ck("[GSI] G4 sink 0 unbound: BOUND", gsi_flag(u, 42, 0x04), 0);

        for (int s = 0; s < kGsiSinks; s++) {
            char tag[80];
            //! sink 0 binds afresh; sink 1 re-binds to ANOTHER source from
            //! PASSIVE, which probes (an identical re-bind would not)
            notify_clear();
            gsi_bind(s, static_cast<uint16_t>(s == 0 ? 0 : 5));
            gsi_ms(kGsiWinMs);
            snprintf(tag, sizeof tag, "[GSI] G4 sink %d bound again", s);
            const std::vector<uint8_t> b = gsi_ck_pushes(tag, s, 1);
            gsi_ck_state(tag, b, kPbActive, 0);
            notify_clear();
            gsi_answer_probe(s, 0);
            gsi_ms(kGsiWinMs);
            snprintf(tag, sizeof tag, "[GSI] G4 sink %d probe answered SUCCESS", s);
            const std::vector<uint8_t> c = gsi_ck_pushes(tag, s, 1);
            gsi_ck_state(tag, c, kPbCompleted, 0);
            snprintf(tag, sizeof tag, "[GSI] G4 sink %d settled: stream_id is the talker's", s);
            ck(tag, c.size() > 61 ? gsi_be(c, 54, 8) : 0, kGsiSink[s].sid);
        }
    }

    // ---- G5/G6: a registered Talker Failed, per sink ----------------------
    void gsi_g5_g6_talker_failed_registered() {
        for (int s = 0; s < kGsiSinks; s++) {
            char tag[80];
            notify_clear();
            gsi_declare(s, kGsiSink[s].bridge, kGsiSink[s].code, 0);
            gsi_ms(kGsiWinMs);
            snprintf(tag, sizeof tag, "[GSI] G5 sink %d Talker Failed", s);
            const std::vector<uint8_t> g = gsi_ck_pushes(tag, s, 1);
            gsi_ck_state(tag, g, kPbCompleted, 0);
            gsi_ck_failure(tag, g, true, kGsiSink[s].bridge, kGsiSink[s].code);
            ck("[GSI] G5 ...REGISTERING (flags_ex)", gsi_flag(g, 89, 0x01), 1);
        }
        //! after both registrations: each sink still reads its own values
        for (int s = 0; s < kGsiSinks; s++) {
            char tag[80];
            snprintf(tag, sizeof tag, "[GSI] G5 sink %d beside the other sink's failure", s);
            gsi_ck_failure(tag, gsi_get(CTL_A, s), true, kGsiSink[s].bridge, kGsiSink[s].code);
        }
        notify_clear();
        for (int s = 0; s < kGsiSinks; s++)
            gsi_declare(s, kGsiSink[s].bridge, kGsiSink[s].code, 1);
        gsi_ms(kGsiWinMs);
        for (int s = 0; s < kGsiSinks; s++) {
            char tag[80];
            snprintf(tag, sizeof tag, "[GSI] G6 sink %d unchanged refresh", s);
            gsi_ck_pushes(tag, s, 0);
        }
    }

    // ---- G7/G8: replacement on sink 1, withdrawal on sink 0 ---------------
    void gsi_g7_g8_replace_and_withdraw() {
        notify_clear();
        gsi_declare(1, kGsiBridgeB, kGsiCodeB, 1);
        gsi_ms(kGsiWinMs);
        const std::vector<uint8_t> r = gsi_ck_pushes("[GSI] G7 sink 1 FailureInformation changed", 1, 1);
        gsi_ck_failure("[GSI] G7 sink 1 FailureInformation changed", r, true, kGsiBridgeB, kGsiCodeB);
        const std::vector<uint8_t> k = gsi_ck_pushes("[GSI] G7 sink 0 untouched by sink 1's change", 0, 0);
        gsi_ck_failure("[GSI] G7 sink 0 untouched by sink 1's change", k, true,
                       kGsiSink[0].bridge, kGsiSink[0].code);

        notify_clear();
        gsi_withdraw(0);
        gsi_ms(kGsiWinMs);
        const std::vector<uint8_t> w = gsi_ck_pushes("[GSI] G8 sink 0 withdrawn", 0, 2);
        //! protocol_processor_top.stri_events first sees srp_evt_tk_unreg_w,
        //! then lstn_gsi_changed_r when the lost reservation tears down the
        //! settlement (05_acmp_engine F05.5: talker gone -> PRB_W_AVAIL).
        //! Both pushes read the owners live (06_aecp_engine F06.13), so even
        //! the registrar's push already carries PASSIVE, not COMPLETED.
        //! Grade BOTH ordered pushes to EACH controller against that state.
        const Ctlr* controllers[] = {&CTL_A, &CTL_B};
        const char* changes[] = {"registrar withdrawal", "settlement teardown"};
        for (unsigned c = 0; c < 2; c++) {
            unsigned seen = 0;
            for (const std::vector<uint8_t>& f : uns_log) {
                if (f.size() < 42 || !aecp_is_unsolicited(f)
                    || notify_cmd(f) != 0x000F || !notify_to(f, *controllers[c])
                    || gsi_be(f, 38, 2) != 0x0005 || gsi_be(f, 40, 2) != 0) continue;
                char tag[128];
                snprintf(tag, sizeof tag, "[GSI] G8 sink 0 %s to %c",
                         seen < 2 ? changes[seen] : "unexpected extra push", 'A' + c);
                gsi_ck_state(tag, f, kPbPassive, 0);
                gsi_ck_failure(tag, f, false, 0, 0);
                char check[200];
                snprintf(check, sizeof check, "%s: body equals the solicited answer", tag);
                ck(check, static_cast<long>(notify_same_from(f, w, 38)), 1);
                seen++;
            }
        }
        gsi_ck_pushes("[GSI] G8 sink 1 quiet on sink 0 withdrawal", 1, 0);
        gsi_ck_failure("[GSI] G8 sink 0 withdrawn", w, false, 0, 0);
        //! the registration was the settled sink's reservation: its loss
        //! tears the settlement down, and no talker was ever discovered
        gsi_ck_state("[GSI] G8 sink 0 withdrawn", w, kPbPassive, 0);
        gsi_ck_failure("[GSI] G8 sink 1 keeps its own failure", gsi_get(CTL_A, 1), true,
                       kGsiBridgeB, kGsiCodeB);
    }

    // ---- G9: STOP_STREAMING's own push, and its started/stopped change ----
    void gsi_g9_stop_streaming_excludes_the_requester() {
        notify_clear();
        const std::vector<uint8_t> key = {0x00, 0x05, 0x00, 0x01};
        const std::vector<uint8_t> r = gsi_xact(CTL_A, 0x0023, key);
        ck("[GSI] G9 STOP_STREAMING(sink 1) from A is SUCCESS", aecp_status(r), 0);
        gsi_ms(kGsiWinMs);
        ck("[GSI] G9 ...pushes STOP_STREAMING to B", notify_count(0x0023, &CTL_B, 0x0005, 1), 1);
        ck("[GSI] G9 ...and not to A, the requester", notify_count(0x0023, &CTL_A, 0x0005, 1), 0);
        //! the GET_STREAM_INFO answers no command, so A, the requester,
        //! receives it too (Milan 5.4.5.1, processor issue #192)
        const std::vector<uint8_t> g = gsi_ck_pushes("[GSI] G9 sink 1 stopped", 1, 1);
        ck("[GSI] G9 sink 1 stopped: STREAMING_WAIT", gsi_flag(g, 45, 0x08), 1);
        gsi_ck_state("[GSI] G9 sink 1 stopped", g, kPbCompleted, 0);
    }

    // ---- G10: a reset carries nothing -------------------------------------
    void gsi_g10_reset() {
        bring_the_datapath_out_of_reset();
        gsi_rx_q.clear();
        gsi_rx_beat = 0;
        gsi_tx_cur.clear();
        gsi_tf_on.fill(false);
        axi_write(A_ADP_EIDHI, 0x020000FF);
        axi_write(A_ADP_EIDLO, 0xFE000001);
        start_the_boot_restore_walk();
        std::vector<uint8_t> g;
        for (int tries = 0; tries < 40 && aecp_status(g) != 0; tries++) {
            gsi_ms(1);
            g = gsi_get(CTL_A, 0);
        }
        for (int s = 0; s < kGsiSinks; s++) {
            char tag[64];
            snprintf(tag, sizeof tag, "[GSI] G10 sink %d after a reset", s);
            const std::vector<uint8_t> a = gsi_get(CTL_A, s);
            gsi_ck_state(tag, a, kPbDisabled, 0);
            gsi_ck_failure(tag, a, false, 0, 0);
        }
    }

    // ---- G11: the stream fields only while settled (#790) -----------------
    //! Milan v1.2 5.4.2.10.1, Table 5.9: an input's stream_id,
    //! stream_dest_mac and stream_vlan_id, and STREAM_ID_VALID,
    //! STREAM_DEST_MAC_VALID and STREAM_VLAN_ID_VALID, are valid if, and only
    //! if, the input is settled: probing_status PROBING_COMPLETED (5.3.8.5,
    //! Table 5.5). The binding view keeps a stream's identity from settle to
    //! unbind, so the processor gates the fabric's words on its committed
    //! status (processor #206).
    //! the three flags, byte 42 of the big-endian flags dword (0x52000000)
    static constexpr unsigned kGsiStreamFlags = 0x52u;
    //! TMR_NO_TK, started at settle (Milan v1.2 5.5.3.5.18 step 4)
    static constexpr long kGsiNoTkMs = 10000;
    static uint64_t gsi_sid(const std::vector<uint8_t>& g) {     // @40, frame 54
        return g.size() > 61 ? gsi_be(g, 54, 8) : ~0ull;
    }
    static uint64_t gsi_dmac(const std::vector<uint8_t>& g) {    // @52, frame 66
        return g.size() > 71 ? gsi_be(g, 66, 6) : ~0ull;
    }
    static uint64_t gsi_vlan(const std::vector<uint8_t>& g) {    // @68, frame 82
        return g.size() > 83 ? gsi_be(g, 82, 2) : ~0ull;
    }
    //! the low 64 bits of a public: QData on this leg's one-sink table, a
    //! VlWide on the wider shapes that compile this file too
    static uint64_t gsi_low64(uint64_t v) { return v; }
    template <std::size_t W>
    static uint64_t gsi_low64(const VlWide<W>& v) {
        return (static_cast<uint64_t>(v[1]) << 32) | v[0];
    }
    //! the binding view's sink 0 stream_id, as the stream table reads it
    uint64_t gsi_view_sid0() const {
        return gsi_low64(dut->rootp->milan_datapath__DOT__strtbl_sid_w);
    }

    //! The three Table 5.9 flags and their fields: the talker's values while
    //! settled, clear and zero otherwise.
    void gsi_ck_stream(const char* tag, const std::vector<uint8_t>& g, bool settled, int s) {
        char w[200];
        snprintf(w, sizeof w, "%s: STREAM_ID_VALID, STREAM_DEST_MAC_VALID and STREAM_VLAN_ID_VALID %s",
                 tag, settled ? "set" : "clear");
        ck(w, g.size() > 42 ? (g[42] & kGsiStreamFlags) : ~0ul, settled ? kGsiStreamFlags : 0u);
        snprintf(w, sizeof w, "%s: stream_id %s", tag, settled ? "is the talker's" : "is zero");
        ck(w, gsi_sid(g), settled ? kGsiSink[s].sid : 0u);
        snprintf(w, sizeof w, "%s: stream_dest_mac %s", tag, settled ? "is the talker's" : "is zero");
        ck(w, gsi_dmac(g), settled ? kGsiSink[s].dmac : 0u);
        snprintf(w, sizeof w, "%s: stream_vlan_id %s", tag, settled ? "is the talker's" : "is zero");
        ck(w, gsi_vlan(g), settled ? 2u : 0u);
    }

    //! Four cases on sink 0, from the reset G10 leaves: bound and probing
    //! before the first answer; settled; back in PROBING_PASSIVE after
    //! TMR_NO_TK with the settled stream still in the binding view (no
    //! Talker attribute is registered and the talker was never discovered,
    //! 5.5.3.5.36); unbound. gsi_mutants.py plants the pass-through in the
    //! processor copy, and the stale case must fail.
    void gsi_g11_stream_fields_only_while_settled() {
        constexpr const char* kProbing = "[GSI] G11 sink 0 bound and probing, before the first answer";
        constexpr const char* kSettled = "[GSI] G11 sink 0 settled";
        constexpr const char* kStale =
            "[GSI] G11 sink 0 back in PROBING_PASSIVE after TMR_NO_TK, the stale ID";
        constexpr const char* kUnbound = "[GSI] G11 sink 0 unbound after it settled";
        const long probes0 = gsi_probes[0];
        gsi_bind(0, 0);
        gsi_ms(kGsiWinMs);
        gsi_ck_acmp_ok(kProbing, 0x07, 0);
        ck("[GSI] G11 sink 0 the bind sent its PROBE_TX", gsi_probes[0] - probes0, 1);
        const std::vector<uint8_t> p = gsi_get(CTL_A, 0);
        gsi_ck_state(kProbing, p, kPbActive, 0);
        ck("[GSI] G11 sink 0 bound and probing: BOUND", gsi_flag(p, 42, 0x04), 1);
        gsi_ck_stream(kProbing, p, false, 0);

        gsi_answer_probe(0, 0);
        const long t_settle = uns_log_cycle;
        gsi_ms(kGsiWinMs);
        const std::vector<uint8_t> c = gsi_get(CTL_A, 0);
        gsi_ck_state(kSettled, c, kPbCompleted, 0);
        ck("[GSI] G11 sink 0 settled: the binding view names the talker's stream",
           gsi_view_sid0(), kGsiSink[0].sid);
        gsi_ck_stream(kSettled, c, true, 0);

        while (uns_log_cycle - t_settle < (kGsiNoTkMs + kGsiWinMs) * kMsCycTb) gsi_tick();
        const std::vector<uint8_t> v = gsi_get(CTL_A, 0);
        gsi_ck_state(kStale, v, kPbPassive, 0);
        ck("[GSI] G11 sink 0 passive: BOUND", gsi_flag(v, 42, 0x04), 1);
        ck("[GSI] G11 sink 0 passive: the binding view still names the settled stream",
           gsi_view_sid0(), kGsiSink[0].sid);
        ck("[GSI] G11 sink 0 passive: no talker discovered, so no new PROBE_TX",
           gsi_probes[0] - probes0, 1);
        gsi_ck_stream(kStale, v, false, 0);

        gsi_unbind(0, 0);
        gsi_ms(kGsiWinMs);
        gsi_ck_acmp_ok(kUnbound, 0x09, 0);
        const std::vector<uint8_t> u = gsi_get(CTL_A, 0);
        gsi_ck_state(kUnbound, u, kPbDisabled, 0);
        ck("[GSI] G11 sink 0 unbound: BOUND", gsi_flag(u, 42, 0x04), 0);
        ck("[GSI] G11 sink 0 unbound: the binding view is cleared", gsi_view_sid0(), 0);
        gsi_ck_stream(kUnbound, u, false, 0);
    }

    void gsi_seam_section() {
        printf("-- [GSI] #508: probing/ACMP status and failure info from the "
               "processor's own state (one processor ms = %d cycles) --\n", kMsCycTb);
        ck("[GSI] the shape has the AAF and the CRF sink the section drives",
           kNstreamsTb + 1, kGsiSinks);
        if (kNstreamsTb + 1 != kGsiSinks) return;
        axi_write(A_ADP_CTRL, 0x1);                  // the entity is enabled
        const std::vector<uint8_t> fl0(4, 0);
        const std::vector<uint8_t> rA = aecp_xact_from(CTL_A, 0x0024, notify_sq++, fl0);
        const std::vector<uint8_t> rB = aecp_xact_from(CTL_B, 0x0024, notify_sq++, fl0);
        ck("[GSI] REGISTER_UNSOLICITED_NOTIFICATION from A", aecp_status(rA), 0);
        ck("[GSI] REGISTER_UNSOLICITED_NOTIFICATION from B", aecp_status(rB), 0);
        gsi_g0_before_any_bind();
        const long t_bind0 = uns_log_cycle;
        gsi_g1_g2_sink0_probes_unanswered();
        const long t_err1 = gsi_g2_sink1_probe_refused();
        gsi_g3_retries_fall_to_passive(t_bind0, t_err1);
        gsi_g4_unbind_then_settle();
        gsi_g5_g6_talker_failed_registered();
        gsi_g7_g8_replace_and_withdraw();
        gsi_g9_stop_streaming_excludes_the_requester();
        printf("  [i]    %ld DUT LeaveAll MRPDU(s) re-declared against in this section\n",
               gsi_leave_alls);
        gsi_g10_reset();
        gsi_g11_stream_fields_only_while_settled();
        notify_clear();
    }

    // ======================================================================
    //  [UNB] #653: the UNBIND_RX response leaves before its unlock's push
    // ======================================================================
    //  Milan v1.2 5.3.8.10 counts a Controller Unbind of a locked Stream
    //  Input as one MEDIA_UNLOCKED and never as a STREAM_INTERRUPTED, and
    //  Table 5.6 then reads LOCKED = UNLOCKED: not synchronized. Milan 5.4.5
    //  (Table 5.22) pushes that change as an unsolicited GET_COUNTERS. The
    //  controller learns of the unbind from the UNBIND_RX response, so a push
    //  that overtakes the response shows it a connected input losing lock,
    //  and it flags a counter error. Per sink of the shipping AX 1x1 shape,
    //  the AAF input 0 and the CRF input 1, this section binds, settles the
    //  probe, locks off real PDUs, lets the row's one-second limiter reopen,
    //  then unbinds, on the [GSI] ports, and grades off the MAC TX trunk:
    //    U1 the UNBIND_RX response is SUCCESS;
    //    U2 each registered controller gets a GET_COUNTERS push that reports
    //       the unlock, and every such push leaves AFTER the response;
    //    U3 the source pair reads LOCKED = UNLOCKED = 1 as the response's
    //       last byte leaves, GET_COUNTERS right after the response reads it
    //       with STREAM_INTERRUPTED = 0, and so does every push after it;
    //    U4 past both receivers' 100 ms silence timeout, with the talker
    //       still streaming, the pair still reads 1 = 1: the timeout did not
    //       count the unbind's unlock a second time.
    //  unb_mutants.py plants the response held behind the push, a CRF unbind
    //  that does not count its unlock, one that counts it twice and one that
    //  counts a STREAM_INTERRUPTED, and requires these checks to fail.
    //  Each sink prints its event trace in cycles after the UNBIND_RX
    //  command's last byte was taken.
    // ======================================================================
    //! one sink's events, in uns_log_cycle; -1 = not seen
    struct UnbTrace {
        long cmd = -1;      //! the UNBIND_RX command's last beat was taken
        long txreq = -1;    //! the listener queued a frame: its response
        long fall = -1;     //! the processor's debounced bind level fell
        long mu = -1;       //! MEDIA_UNLOCKED moved at its source
        long dirty = -1;    //! the source's Table 5.22 pulse
        long evt = -1;      //! the descriptor arbiter delivered {5, sink}
        long rsp = -1;      //! the response's last byte left
        uint32_t rsp_ml = 0;    //! the source's MEDIA_LOCKED then
        uint32_t rsp_mu = 0;    //! ...and its MEDIA_UNLOCKED
    };
    //! Both receivers drop lock after 100 ms without an accepted PDU: the
    //! CRF engine at CLK_FREQ_HZ_P / 10 cycles, the AAF monitor at 100 of
    //! its 1 ms ticks. This leg's fabric runs at milan_datapath's default
    //! 100 MHz, so that is 10,000,000 cycles; U4 reads the pair 5 % later.
    static constexpr long kUnbSilenceCyc = 10500000;
    UnbTrace unb_tr;
    int unb_sink = -1;      //! the sink being traced; -1 = off
    uint32_t unb_mu_q = 0;
    //! the talker: the sink whose stream is live (-1 = none) and the cycle
    //! its next PDU is due. Class A AAF is one PDU per 125 us (12,500 cycles
    //! at this leg's 100 MHz) and CRF one per 2 ms; it keeps streaming
    //! across the unbind, as a talker the listener just left does
    int unb_live = -1;
    long unb_next = 0;
    //! the talker's PDU sequence cursor
    uint8_t unb_seq = 0;
    //! STREAM_INPUT 0's current channel count, read once per AAF bind (#765)
    uint8_t unb_chans0 = 0;
    //! the talker unique_id sink `s` binds: the sink index
    static uint16_t unb_tuid(int s) { return static_cast<uint16_t>(s); }

    //! The source's MEDIA_UNLOCKED and MEDIA_LOCKED: stream 0's write-through
    //! shadow of the monitor RAM, or KL_crf_rx's tallies.
    uint32_t unb_mu(int s) {
        return s == 0 ? dut->rootp->milan_datapath__DOT__avtprx_unlocked_c
                      : dut->rootp->milan_datapath__DOT__crf_unlockcnt_w;
    }
    uint32_t unb_ml(int s) {
        return s == 0 ? dut->rootp->milan_datapath__DOT__avtprx_locked_c
                      : dut->rootp->milan_datapath__DOT__crf_lockcnt_w;
    }
    bool unb_dirty(int s) {
        return s == 0 ? (dut->rootp->milan_datapath__DOT__avtprx_dirty_p_w & 1u) != 0
                      : dut->rootp->milan_datapath__DOT__crf_dirty_p_w != 0;
    }
    //! Called by gsi_tick after every edge: the first of each event.
    void unb_watch() {
        if (unb_live >= 0 && uns_log_cycle >= unb_next) {
            gsi_rx_q.push_back(unb_pdu(unb_live, 2000000));
            unb_next = uns_log_cycle + (unb_live == 0 ? 12500 : 200000);
        }
        if (unb_sink < 0) return;
        const int s = unb_sink;
        const long t = uns_log_cycle;
        auto& r = *dut->rootp;
        if (unb_tr.txreq < 0
            && r.milan_datapath__DOT__g_af_pp__DOT__pp_shadow__DOT__u_pp__DOT__lstn_txreq_valid_w)
            unb_tr.txreq = t;
        if (unb_tr.fall < 0
            && !((r.milan_datapath__DOT__g_af_pp__DOT__pp_shadow__DOT__u_pp__DOT__bound_hold_r >> s) & 1u))
            unb_tr.fall = t;
        if (unb_tr.mu < 0 && unb_mu(s) != unb_mu_q) unb_tr.mu = t;
        if (unb_tr.dirty < 0 && unb_dirty(s)) unb_tr.dirty = t;
        if (unb_tr.evt < 0 && r.milan_datapath__DOT__pp_ctr_evt_valid_w
            && r.milan_datapath__DOT__pp_ctr_evt_type_w == 0x0005
            && r.milan_datapath__DOT__pp_ctr_evt_index_w == static_cast<unsigned>(s))
            unb_tr.evt = t;
        //! the source pair on the edge the response's last byte left on
        const auto rsp = gsi_acmp_when.find((0x09u << 8) | static_cast<unsigned>(s));
        if (unb_tr.rsp < 0 && rsp != gsi_acmp_when.end()) {
            unb_tr.rsp = rsp->second;
            unb_tr.rsp_ml = unb_ml(s);
            unb_tr.rsp_mu = unb_mu(s);
        }
    }

    //! One clean PDU of sink `s`'s settled stream to its settled address,
    //! timestamped `ahead_ns` past the PHC: an AAF PDU in the input's current
    //! format (INT32, 48 kHz, 32 bit, unb_chans0 channels, #765) or a
    //! CRF_AUDIO_SAMPLE PDU (48 kHz, interval 96, one timestamp). In order,
    //! in time, neither late nor early, so no Table 5.6 anomaly arms a push
    //! of its own.
    std::vector<uint8_t> unb_pdu(int s, uint64_t ahead_ns) {
        const uint64_t ts = phc_now_ns() + ahead_ns;
        std::vector<uint8_t> f(s == 0 ? 38 + 24 * unb_chans0 : 64, 0);
        gsi_put(f, 0, kGsiSink[s].dmac, 6);
        gsi_put(f, 6, 0x021122334455ull, 6);
        gsi_put(f, 12, 0x22F0, 2);
        f[16] = unb_seq++;
        gsi_put(f, 18, kGsiSink[s].sid, 8);
        if (s == 0) {
            f[14] = 0x02; f[15] = 0x81;              // AAF, sv, tv
            gsi_put(f, 26, ts & 0xFFFFFFFFull, 4);   // avtp_timestamp
            f[30] = 0x02; f[31] = 0x50;              // INT32, nsr 48 kHz
            f[32] = unb_chans0; f[33] = 32;          // channels, bit depth
            gsi_put(f, 34, 24u * unb_chans0, 2);     // stream_data_length
        } else {
            f[14] = 0x04; f[15] = 0x80; f[17] = 0x01;    // CRF, sv, AUDIO_SAMPLE
            gsi_put(f, 26, 48000, 4);                // pull 0, base_frequency
            gsi_put(f, 30, 8, 2);                    // crf_data_length
            gsi_put(f, 32, 96, 2);                   // timestamp_interval
            gsi_put(f, 34, ts, 8);
        }
        return f;
    }

    //! GET_COUNTERS(STREAM_INPUT, s) from `c`, answered through the ports.
    std::vector<uint8_t> unb_ctrs(const Ctlr& c, int s) {
        const std::vector<uint8_t> key = {0x00, 0x05, 0x00, static_cast<uint8_t>(s)};
        return gsi_xact(c, 0x0029, key);
    }
    //! Is `f` an unsolicited GET_COUNTERS for STREAM_INPUT `s`?
    bool unb_is_push(const std::vector<uint8_t>& f, int s) {
        return aecp_is_unsolicited(f) && notify_cmd(f) == 0x0029 && f.size() >= 58
            && gsi_be(f, 38, 2) == 0x0005 && gsi_be(f, 40, 2) == static_cast<uint64_t>(s);
    }
    //! the uns_log_cycle of the first push of row `s` to `c` reporting at
    //! least `unlocked` MEDIA_UNLOCKED (-1 when none)
    long unb_push_when(const Ctlr& c, int s, uint32_t unlocked) {
        for (size_t i = 0; i < uns_log.size(); i++)
            if (unb_is_push(uns_log[i], s) && notify_to(uns_log[i], c)
                && ctr_word(uns_log[i], 1) >= unlocked)
                return uns_log_when[i];
        return -1;
    }
    //! ...and of the first GET_STREAM_INFO push for STREAM_INPUT `s` to `c`
    long unb_gsi_when(const Ctlr& c, int s) {
        for (size_t i = 0; i < uns_log.size(); i++) {
            const std::vector<uint8_t>& f = uns_log[i];
            if (aecp_is_unsolicited(f) && notify_cmd(f) == 0x000F && f.size() >= 42
                && notify_to(f, c) && gsi_be(f, 38, 2) == 0x0005
                && gsi_be(f, 40, 2) == static_cast<uint64_t>(s))
                return uns_log_when[i];
        }
        return -1;
    }

    //! Bind and lock on real PDUs, then briefly pause their source and drain
    //! pending counter updates. Healthy traffic now marks the row dirty
    //! (#726), so continuous traffic cannot establish the old quiet premise.
    //! The pause is bounded below the receiver's real 100 ms silence timeout.
    void unb_bind_and_lock(int s, const char* kind) {
        char w[160];
        if (s == 0) unb_chans0 = rx_chans(0);
        gsi_acmp_rsp.erase((0x07u << 8) | static_cast<unsigned>(s));
        const long probes0 = gsi_probes[static_cast<size_t>(s)];
        notify_clear();
        gsi_bind(s, unb_tuid(s));
        gsi_ms(kGsiWinMs);
        snprintf(w, sizeof w, "[UNB] %s sink %d BIND_RX", kind, s);
        gsi_ck_acmp_ok(w, 0x07, s);
        snprintf(w, sizeof w, "[UNB] %s sink %d the bind sent its PROBE_TX", kind, s);
        ck(w, gsi_probes[static_cast<size_t>(s)] - probes0, 1);
        gsi_answer_probe(s, 0);
        gsi_ms(kGsiWinMs);
        for (int n = 0; n < 12; n++) gsi_rx_q.push_back(unb_pdu(s, 2000000));
        gsi_ms(kGsiWinMs);
        unb_live = s;
        unb_next = uns_log_cycle;
        const std::vector<uint8_t> c = unb_ctrs(CTL_A, s);
        snprintf(w, sizeof w, "[UNB] %s sink %d locked: MEDIA_LOCKED", kind, s);
        ck(w, ctr_word(c, 0), 1);
        snprintf(w, sizeof w, "[UNB] %s sink %d locked: MEDIA_UNLOCKED", kind, s);
        ck(w, ctr_word(c, 1), 0);
        //! The lock's own push (held behind the bind's wipe push) goes first.
        long last = -1;
        for (long n = 0; n < 1500L * kMsCycTb; n += kMsCycTb) {
            gsi_ms(1);
            if (notify_count(0x0029, &CTL_B, 0x0005, s) > 0
                && ctr_word(notify_last(0x0029, CTL_B, 0x0005, s), 0) == 1) break;
        }
        for (size_t i = 0; i < uns_log.size(); i++)
            if (unb_is_push(uns_log[i], s)) last = uns_log_when[i];
        snprintf(w, sizeof w, "[UNB] %s sink %d the lock was pushed", kind, s);
        ck(w, static_cast<long>(last >= 0
                                && ctr_word(notify_last(0x0029, CTL_B, 0x0005, s), 0) == 1), 1);
        unb_live = -1;
        size_t seen = uns_log.size();
        const long quiet_start = uns_log_cycle;
        const long quiet_end = quiet_start + 4000L * kMsCycTb;
        while (uns_log_cycle - last < 1100L * kMsCycTb && uns_log_cycle < quiet_end) {
            gsi_tick();
            for (; seen < uns_log.size(); ++seen)
                if (unb_is_push(uns_log[seen], s)) last = uns_log_when[seen];
        }
        snprintf(w, sizeof w, "[UNB] %s sink %d source pause remains below silence timeout", kind, s);
        ck(w, uns_log_cycle - quiet_start < 10000000L, 1);
    }

    //! U2 waits for the push reporting the unlock and U4 for both
    //! receivers' silence timeout, with the talker still streaming. That is
    //! 105 processor seconds here, past the 30 to 60 s Milan 5.4.5.3 monitor,
    //! so both controllers send a command every 10 processor seconds to stay
    //! registered. Ends one keepalive past the window whatever arrives.
    void unb_wait_past_the_silence(int s) {
        const long keep_cyc = 10000L * kMsCycTb;
        const long t_end = (unb_tr.cmd >= 0 ? unb_tr.cmd : uns_log_cycle) + kUnbSilenceCyc;
        long keep = uns_log_cycle + keep_cyc;
        while (uns_log_cycle < t_end + keep_cyc
               && (uns_log_cycle < t_end || unb_push_when(CTL_A, s, 1) < 0
                   || unb_push_when(CTL_B, s, 1) < 0)) {
            for (int k = 0; k < 1000; k++) gsi_tick();
            if (uns_log_cycle >= keep) {
                unb_ctrs(CTL_A, s);
                unb_ctrs(CTL_B, s);
                keep = uns_log_cycle + keep_cyc;
            }
        }
    }

    //! Sink `s`'s event trace, in cycles after the UNBIND_RX command's last
    //! byte; `when` holds the first push reporting the unlock to A and to B.
    void unb_print_trace(int s, const char* kind, const long (&when)[2]) {
        const long t0 = unb_tr.cmd;
        auto rel = [t0](long t) { return (t < 0 || t0 < 0) ? -1L : t - t0; };
        printf("  [i]    [UNB] %s sink %d trace, cycles after the UNBIND_RX's last "
               "byte: response queued +%ld, bind level fell +%ld, MEDIA_UNLOCKED "
               "+%ld, Table 5.22 pulse +%ld, delivered +%ld, response left +%ld "
               "(source LOCKED/UNLOCKED %u/%u), push to A left +%ld, push to B "
               "left +%ld; GET_STREAM_INFO push to A +%ld, to B +%ld\n", kind, s,
               rel(unb_tr.txreq), rel(unb_tr.fall), rel(unb_tr.mu), rel(unb_tr.dirty),
               rel(unb_tr.evt), rel(unb_tr.rsp), unb_tr.rsp_ml, unb_tr.rsp_mu,
               rel(when[0]), rel(when[1]),
               rel(unb_gsi_when(CTL_A, s)), rel(unb_gsi_when(CTL_B, s)));
    }

    //! Unbind sink `s` and grade U1..U4; prints the trace.
    void unb_unbind_and_grade(int s, const char* kind) {
        char w[200];
        const unsigned key = (0x09u << 8) | static_cast<unsigned>(s);
        gsi_acmp_rsp.erase(key);
        gsi_acmp_when.erase(key);
        //! The brief source pause drained healthy updates. The row's limiter
        //! is open when the unbind lands, so only ordering holds its push back.
        long last = -1;
        for (size_t i = 0; i < uns_log.size(); i++)
            if (unb_is_push(uns_log[i], s)) last = uns_log_when[i];
        snprintf(w, sizeof w, "[UNB] %s sink %d the row pushed nothing in the "
                 "second before the unbind", kind, s);
        ck(w, static_cast<long>(last >= 0 && uns_log_cycle - last >= 1000L * kMsCycTb), 1);
        notify_clear();
        unb_tr = UnbTrace();
        unb_mu_q = unb_mu(s);
        unb_sink = s;
        gsi_rx_last_sub = 0;
        gsi_unbind(s, unb_tuid(s));
        for (long n = 0; n < 200000 && gsi_rx_last_sub != 0xFC; n++) gsi_tick();
        unb_tr.cmd = gsi_rx_last;
        for (long n = 0; n < 200000 && gsi_acmp_rsp.count(key) == 0; n++) gsi_tick();
        snprintf(w, sizeof w, "[UNB] %s sink %d U1 UNBIND_RX", kind, s);
        gsi_ck_acmp_ok(w, 0x09, s);
        const long rsp = gsi_acmp_when.count(key) ? gsi_acmp_when[key] : -1;
        unb_live = s;
        unb_next = uns_log_cycle;
        //! U3 at the source, on the edge the response left: the controller
        //! learns of the unbind there, so the pair already says "not
        //! synchronized"
        snprintf(w, sizeof w, "[UNB] %s sink %d U3 as the response left: the "
                 "source's MEDIA_LOCKED, MEDIA_UNLOCKED", kind, s);
        ck(w, (static_cast<unsigned long>(unb_tr.rsp_ml) << 8) | unb_tr.rsp_mu, 0x0101);
        //! ...and as the controller that unbound would ask it, at once
        const std::vector<uint8_t> c = unb_ctrs(CTL_A, s);
        snprintf(w, sizeof w, "[UNB] %s sink %d U3 right after the response: "
                 "MEDIA_LOCKED", kind, s);
        ck(w, ctr_word(c, 0), 1);
        snprintf(w, sizeof w, "[UNB] %s sink %d U3 right after the response: "
                 "MEDIA_UNLOCKED = MEDIA_LOCKED", kind, s);
        ck(w, ctr_word(c, 1), 1);
        snprintf(w, sizeof w, "[UNB] %s sink %d U3 right after the response: "
                 "STREAM_INTERRUPTED", kind, s);
        ck(w, ctr_word(c, 2), 0);
        unb_wait_past_the_silence(s);
        gsi_ms(kGsiWinMs);
        unb_sink = -1;
        unb_live = -1;
        const Ctlr* const to[2] = {&CTL_A, &CTL_B};
        const char* const nm[2] = {"A", "B"};
        long when[2] = {};
        for (int k = 0; k < 2; k++) {
            when[k] = unb_push_when(*to[k], s, 1);
            snprintf(w, sizeof w, "[UNB] %s sink %d U2 a push reporting the "
                     "unlock reached %s", kind, s, nm[k]);
            ck(w, static_cast<long>(when[k] >= 0), 1);
            snprintf(w, sizeof w, "[UNB] %s sink %d U2 every push reporting the "
                     "unlock to %s left after the UNBIND_RX response", kind, s, nm[k]);
            ck(w, static_cast<long>(rsp >= 0 && (when[k] < 0 || when[k] > rsp)), 1);
        }
        long unequal = 0;
        for (size_t i = 0; i < uns_log.size(); i++)
            if (unb_is_push(uns_log[i], s) && uns_log_when[i] > rsp
                && ctr_word(uns_log[i], 0) != ctr_word(uns_log[i], 1)) unequal++;
        snprintf(w, sizeof w, "[UNB] %s sink %d U3 every push after the response "
                 "reads MEDIA_LOCKED = MEDIA_UNLOCKED", kind, s);
        ck(w, unequal, 0);
        snprintf(w, sizeof w, "[UNB] %s sink %d U4 the wait outlasted both 100 ms "
                 "silence timeouts", kind, s);
        ck(w, static_cast<long>(unb_tr.cmd >= 0
                                && uns_log_cycle - unb_tr.cmd >= kUnbSilenceCyc), 1);
        const std::vector<uint8_t> e = unb_ctrs(CTL_B, s);
        snprintf(w, sizeof w, "[UNB] %s sink %d U4 past the silence timeouts: "
                 "MEDIA_LOCKED, MEDIA_UNLOCKED, STREAM_INTERRUPTED", kind, s);
        ck(w, (static_cast<unsigned long>(ctr_word(e, 0)) << 16)
              | (static_cast<unsigned long>(ctr_word(e, 1)) << 8) | ctr_word(e, 2), 0x010100);
        unb_print_trace(s, kind, when);
    }

    void unbind_order_section() {
        printf("-- [UNB] #653: the UNBIND_RX response leaves before the push "
               "reporting its unlock (one processor ms = %d cycles) --\n", kMsCycTb);
        if (kNstreamsTb + 1 != kGsiSinks) return;
        axi_write(A_ADP_CTRL, 0x1);
        const std::vector<uint8_t> fl0(4, 0);
        ck("[UNB] REGISTER_UNSOLICITED_NOTIFICATION from A",
           aecp_status(gsi_xact(CTL_A, 0x0024, fl0)), 0);
        ck("[UNB] REGISTER_UNSOLICITED_NOTIFICATION from B",
           aecp_status(gsi_xact(CTL_B, 0x0024, fl0)), 0);
        const char* const kind[kGsiSinks] = {"AAF", "CRF"};
        for (int s = 0; s < kGsiSinks; s++) {
            unb_bind_and_lock(s, kind[s]);
            unb_unbind_and_grade(s, kind[s]);
        }
        notify_clear();
    }

    // ======================================================================
    //  [AIDX] #858, processor #217: the ENTITY descriptor's available_index
    // ======================================================================
    //  READ_DESCRIPTOR(ENTITY)'s available_index is "the same as the
    //  available_index field in ATDECC Discovery Protocol" (IEEE 1722.1-2021
    //  Table 7-2), which ADP increments after each ENTITY_AVAILABLE it sends and
    //  resets to zero when it sends ENTITY_DEPARTING (6.2.2.15). So the
    //  descriptor carries the index the last ENTITY_AVAILABLE on the wire
    //  carried, and 0 once an ENTITY_DEPARTING has left; before processor #217
    //  it was the AEM image's constant 0. The oracle is the wire (gsi_tx_frame
    //  files every ADPDU); every other descriptor octet is held to the image's.
    static constexpr size_t kAidxOff = 36;           // ENTITY octets 36..39
    struct AidxRead {
        bool answered = false;
        uint32_t index = 0;
        unsigned long other_bad = ~0ul;
    };
    AidxRead aidx_read_entity() {
        AidxRead out;
        const std::vector<uint8_t>* img = desc_of(0x0000, 0);
        const std::vector<uint8_t> pl(8, 0);         // configuration 0, ENTITY 0
        const std::vector<uint8_t> r = gsi_xact(CTL_A, 0x0004, pl);
        if (!img || img->size() < kAidxOff + 4 || r.size() < 42 + img->size()
            || aecp_status(r) != 0) return out;
        out.answered = true;
        out.index = static_cast<uint32_t>(gsi_be(r, 42 + kAidxOff, 4));
        out.other_bad = 0;
        for (size_t i = 0; i < img->size(); i++)
            if ((i < kAidxOff || i >= kAidxOff + 4) && r[42 + i] != (*img)[i]) out.other_bad++;
        return out;
    }
    //! One graded read against the index `want` the wire last carried. No
    //! ADPDU may leave while the command is answered, or the oracle would not
    //! name one value.
    void aidx_grade(const char* tag, uint32_t want) {
        const long a0 = aidx_avail_n;
        const long d0 = aidx_depart_n;
        const AidxRead got = aidx_read_entity();
        char w[192];
        snprintf(w, sizeof w, "[AIDX] %s: READ_DESCRIPTOR(ENTITY) answered SUCCESS", tag);
        ck(w, got.answered, 1);
        snprintf(w, sizeof w, "[AIDX] %s: no ADPDU left while it was answered", tag);
        ck(w, aidx_avail_n == a0 && aidx_depart_n == d0, 1);
        snprintf(w, sizeof w, "[AIDX] %s: available_index (octets 36..39) is the wire's", tag);
        ck(w, got.index, want);
        snprintf(w, sizeof w, "[AIDX] %s: every other octet is the image's", tag);
        ck(w, got.other_bad, 0);
    }
    //! Clock the section's ports until `count` moves past `from` or `limit_ms`
    //! processor milliseconds pass; true when it moved.
    bool aidx_wait(const long& count, long from, long limit_ms) {
        for (long c = 0; c < limit_ms * kMsCycTb && count == from; c++) gsi_tick();
        return count != from;
    }
    void entity_available_index_section() {
        printf("-- [AIDX] #858: READ_DESCRIPTOR(ENTITY) available_index is the last "
               "ENTITY_AVAILABLE's (IEEE 1722.1-2021 Table 7-2, 6.2.2.15; one processor "
               "ms = %d cycles) --\n", kMsCycTb);
        constexpr uint16_t A_PP_CTRL = 0x920;
        //! ENTITY_AVAILABLEs come TMR_ADVERTISE (5 s) plus a TMR_DELAY draw of
        //! 0 to 4 s apart, and the first after an enable 0 to 2 s after it
        //! (Milan v1.2 5.6.3.5.2, 5.6.3.5.5, 5.6.3.5.9)
        constexpr long kAdvWaitMs = 10000;
        ck("[AIDX] the image has an ENTITY descriptor holding available_index",
           desc_of(0x0000, 0) != nullptr && desc_of(0x0000, 0)->size() >= kAidxOff + 4, 1);
        ck("[AIDX] PP_CTRL[0] is clear, so ADP_CTRL[0] alone requests the entity enable",
           axi_read(A_PP_CTRL) & 1u, 0);
        axi_write(A_ADP_CTRL, 0x1);
        uint32_t first = 0;
        for (int k = 1; k <= 3; k++) {
            char tag[64];
            snprintf(tag, sizeof tag, "A%d after an ENTITY_AVAILABLE", k);
            const bool sent = aidx_wait(aidx_avail_n, aidx_avail_n, kAdvWaitMs);
            char w[128];
            snprintf(w, sizeof w, "[AIDX] A%d: an ENTITY_AVAILABLE left within 10 s", k);
            ck(w, sent, 1);
            if (k == 1) first = aidx_last_avail;
            printf("  [i]    A%d: the ENTITY_AVAILABLE carried available_index %u\n", k, aidx_last_avail);
            aidx_grade(tag, aidx_last_avail);
        }
        ck("[AIDX] the three ENTITY_AVAILABLEs carried consecutive indices (6.2.2.15)",
           aidx_last_avail, first + 2);
        ck("[AIDX] ...past the image's constant 0, so the reads above can tell them apart",
           first > 0, 1);
        const long d0 = aidx_depart_n;
        axi_write(A_ADP_CTRL, 0x0);
        const bool departed = aidx_wait(aidx_depart_n, d0, 1000);
        ck("[AIDX] D: clearing the entity enable sends ENTITY_DEPARTING within 1 s", departed, 1);
        printf("  [i]    D: the ENTITY_DEPARTING carried available_index %u\n", aidx_last_depart);
        aidx_grade("D after ENTITY_DEPARTING", 0);
        axi_write(A_ADP_CTRL, 0x1);
        for (uint32_t k = 0; k < 2; k++) {
            char tag[64];
            snprintf(tag, sizeof tag, "R%u after re-enabled ENTITY_AVAILABLE %u", k + 1, k + 1);
            const bool sent = aidx_wait(aidx_avail_n, aidx_avail_n, kAdvWaitMs);
            char w[128];
            snprintf(w, sizeof w, "[AIDX] R%u: an ENTITY_AVAILABLE left within 10 s", k + 1);
            ck(w, sent, 1);
            snprintf(w, sizeof w, "[AIDX] R%u: it carried available_index %u, counted from 0 again", k + 1, k);
            ck(w, aidx_last_avail, k);
            aidx_grade(tag, aidx_last_avail);
        }
    }

    // stream_id wire bytes {03:00:00:00:00:03, uid 0x0001} / {04:.., uid 2}
    static constexpr uint8_t sidB[8] = {
        0x03,0x00,0x00,0x00,0x00,0x03,0x00,0x01};
    static constexpr uint8_t sidC[8] = {
        0x04,0x00,0x00,0x00,0x00,0x04,0x00,0x02};
    static constexpr uint8_t sidX[8] = {
        0x05,0x00,0x00,0x00,0x00,0x05,0x00,0x09};
    // AAF format u64 for {AAF, 48k, INT32, depth 32, 2 ch, six samples per
    // frame}: Milan v1.2 Table 6.1's 0x0205022000806000, the 48 octets mkaaf
    // sends at two channels (the frame size is part of the format, #948)
    static constexpr uint32_t FMT_HI = 0x02050220;
    static constexpr uint32_t FMT_LO = (2u << 22) | (6u << 12);

    void bring_the_datapath_out_of_reset() {
            dut->axis_resetn = 0; dut->gtx_resetn = 0;
            dut->s_axi_awvalid = dut->s_axi_wvalid = dut->s_axi_arvalid = 0;
            dut->s_axi_bready = dut->s_axi_rready = 0;
        dut->s_axis_mac_rx_tvalid = 0;
        dut->m_axis_mac_tx_tready = 1;
            dut->i_mac_speed = 2; dut->i_link_up = 1; dut->i_full_duplex = 1;
            dut->i_mac_events = 0;
            for (int i = 0; i < 8; i++) step();
            #if defined(DYNMAP_DEFAULT_TB) || defined(MAPREC_MP_TB) || defined(MAPREC_DRAIN_TB)
            //! the walk of this boot starts at the release itself: the clocks
            //! below and the station writes are this boot's, so a face the
            //! walk holds on any of them must count
            maprec_walk_owned = false;
            #endif
            dut->axis_resetn = 1; dut->gtx_resetn = 1;
            for (int i = 0; i < 8; i++) step();
        //! #839: the fabric holds every CSR-addressed transmitter until both
        //! halves of the station MAC are written, as configure_fabric() does
        //! first thing. This harness keeps the reset address (all zero), the
        //! station its DA=0 frames are addressed to, so it writes that.
        axi_write(0x108, 0x0); axi_write(0x10C, 0x0);
    }

    //! The boot restore walk, as the firmware's nvm_boot() starts it. Since
    //! processor pin a8f8ce81 (its issue 92) the ACMP listener serves
    //! nothing from reset until the binding walk ends, and PP_CTRL[1] is what
    //! starts that walk. Since processor pin d352bbaa AECP is held from reset
    //! until the D3 walk's terminal as well, and that walk must prove the AEM
    //! image first (parent D3 section 8.1), so this runs once the descriptor
    //! memory answers, as the firmware loads the image before nvm_boot(). No
    //! NVM image is configured, so the backend answers blank media: the walk
    //! ends COMPLETE (done 1, CLOSED 0) in a few thousand cycles. Since #637
    //! PP_STAT's done also waits for the parent's map restore, which follows
    //! the D3 terminal, so an AECP answer the release sends while this polls
    //! waits on the TX trunk (tready low) for the caller's await, whole,
    //! rather than being clocked off and lost.
    void start_the_boot_restore_walk() {
        constexpr uint16_t A_PP_CTRL = 0x920;
        constexpr uint32_t kDone = 1u << 2;
        constexpr uint32_t kClosed = 1u << 16;
        axi_write(A_PP_CTRL, axi_read(A_PP_CTRL) | 0x2u);
        uint32_t st = 0;
        dut->m_axis_mac_tx_tready = 0;
        for (int r = 0; r < 400 && !(st & (kDone | kClosed)); r++) {
            for (int c = 0; c < 64; c++) step();
            st = axi_read(A_PP_STAT);
        }
        dut->m_axis_mac_tx_tready = 1;
        ck("[BOOT] PP_STAT the restore walk sequenced (done 1, CLOSED 0)",
           st & (kDone | kClosed), kDone);
    }

    //! gen_nvm_window.py's window for `cfg` with `records` framed and every
    //! other record erased: the record area, the channel-map table words,
    //! the area's length and each framed record's {offset, plen}. False,
    //! with the reason, when it cannot be generated or read.
    bool frame_a_window(const char* cfg, const std::vector<std::string>& records,
                        std::vector<uint8_t>* area,
                        std::vector<std::pair<uint32_t, uint32_t> >* tables,
                        uint32_t* img_len_out,
                        std::map<uint32_t, std::pair<uint32_t, uint32_t> >* recs,
                        std::string* why) {
        const char* scratch = getenv("TMPDIR");
        if (!scratch || !*scratch) scratch = "/tmp";
        std::string temp_template = std::string(scratch) + "/milan_nvm_XXXXXX";
        std::vector<char> temp_buf(temp_template.begin(), temp_template.end());
        temp_buf.push_back('\0');
        char* made = mkdtemp(temp_buf.data());
        if (!made) {
            *why = std::string("cannot create window scratch under ") + scratch;
            return false;
        }
        const std::string temp_dir(made);
        const std::string out = temp_dir + "/window.txt";
        std::string cmd = "python3 gen_nvm_window.py "
            + shell_quote(std::string("../../../configs/") + cfg + ".yaml")
            + " " + shell_quote(out);
        for (const std::string& r : records) cmd += " --record " + shell_quote(r);
        cmd += " > " + shell_quote(temp_dir + "/gen.log") + " 2>&1";
        if (system(cmd.c_str()) != 0) {
            *why = "gen_nvm_window.py failed; its output is in " + temp_dir + "/gen.log";
            return false;
        }
        std::string doc;
        FILE* fh = fopen(out.c_str(), "rb");
        if (!fh) { *why = "gen_nvm_window.py wrote no window"; return false; }
        char buf[4096];
        size_t n;
        while ((n = fread(buf, 1, sizeof buf, fh)) > 0) doc.append(buf, n);
        fclose(fh);
        uint32_t img_len = 0;
        tables->clear();                                     // {PP_NVM word, value}
        area->clear();
        recs->clear();
        size_t at = 0;
        while (at < doc.size()) {
            size_t end = doc.find('\n', at);
            if (end == std::string::npos) end = doc.size();
            const std::string line = doc.substr(at, end - at);
            at = end + 1;
            const char* s = line.c_str();
            if (line.rfind("img_len ", 0) == 0) {
                img_len = static_cast<uint32_t>(strtoul(s + 8, nullptr, 0));
            } else if (line.rfind("map_in ", 0) == 0 || line.rfind("map_out ", 0) == 0) {
                const bool is_out = line[4] == 'o';
                char* rest = nullptr;
                const unsigned long port = strtoul(s + (is_out ? 8 : 7), &rest, 0);
                tables->emplace_back((is_out ? 0x30u : 0x20u) | static_cast<uint32_t>(port),
                                     static_cast<uint32_t>(strtoul(rest, nullptr, 0)));
            } else if (line.rfind("record ", 0) == 0) {
                char* rest = nullptr;
                const unsigned long rid = strtoul(s + 7, &rest, 0);
                char* rest2 = nullptr;
                const unsigned long off = strtoul(rest, &rest2, 0);
                const unsigned long plen = strtoul(rest2, nullptr, 0);
                (*recs)[static_cast<uint32_t>(rid)] = {static_cast<uint32_t>(off),
                                                       static_cast<uint32_t>(plen)};
            } else if (line.rfind("area ", 0) == 0) {
                for (size_t i = 5; i + 1 < line.size(); i += 2)
                    area->push_back(static_cast<uint8_t>(
                        strtoul(line.substr(i, 2).c_str(), nullptr, 16)));
            }
        }
        std::error_code cleanup_error;
        std::filesystem::remove_all(temp_dir, cleanup_error);
        if (img_len == 0 || area->size() != img_len || tables->empty()) {
            *why = "the window description has no record area, length or table";
            return false;
        }
        *img_len_out = img_len;
        return true;
    }

    //! THE FIRMWARE'S WINDOW LOAD, for a saved state worth restoring: what
    //! nvm_boot() does through nvm_load_window() and nvm_publish()
    //! (sw/firmware/milan_baremetal/milan_baremetal.c). Re-base the backend
    //! (the record area's base and length, then each port's channel-map table
    //! word), fill the window, RELOAD it, and publish the sequence and the
    //! VD_OK verdict with the valid bit. The window is the one
    //! gen_nvm_window.py frames for `cfg` with `records` ("ID=HEXPAYLOAD")
    //! written and every other record erased, so its layout is the
    //! repository's codec's and not this file's. Run it after a reset and
    //! before start_the_boot_restore_walk(), the firmware's order. False, with
    //! the reason, when the window cannot be generated or read.
    bool load_the_saved_state_window(const char* cfg,
                                     const std::vector<std::string>& records,
                                     std::string* why) {
        std::vector<uint8_t> area;
        std::map<uint32_t, std::pair<uint32_t, uint32_t> > recs;
        if (!frame_a_window(cfg, records, &area, &nm_tables, &nm_img_len, &recs, why))
            return false;
        nmem = area;
        load_the_window_in_memory();
        return true;
    }

    //! the firmware's re-base, RELOAD and publish over whatever the window
    //! memory holds now: after load_the_saved_state_window, or after a
    //! planted power cycle over the bytes the writers left there
    void load_the_window_in_memory() {
        constexpr uint16_t A_PP_NVM_SEL = 0x934;
        constexpr uint16_t A_PP_NVM_DATA = 0x938;
        constexpr uint16_t A_PP_NVM_STAT = 0x93C;
        //! the re-base: base and length, then the channel-map tables
        axi_write(A_PP_NVM_SEL, 0);
        axi_write(A_PP_NVM_DATA, NVM_AREA_BASE);
        axi_write(A_PP_NVM_SEL, 1);
        axi_write(A_PP_NVM_DATA, nm_img_len);
        for (const std::pair<uint32_t, uint32_t>& t : nm_tables) {
            axi_write(A_PP_NVM_SEL, t.first);
            axi_write(A_PP_NVM_DATA, t.second);
        }
        //! the window is filled (nmem above) and starts answering, then the
        //! RELOAD strobe (word 4 bit 6) claims it
        nm_answering = true;
        axi_write(A_PP_NVM_STAT, 0x40u);
        const uint32_t loaded = axi_read(A_PP_NVM_STAT);
        ck("[NVM] the backend accepted the window load (PP_NVM_STAT[2] 1, "
           "[11] 0)", (loaded >> 2) & 0x201u, 1);
        //! the publish: the sequence, then VD_OK with the valid bit
        axi_write(A_PP_NVM_SEL, 2);
        axi_write(A_PP_NVM_DATA, 1);
        axi_write(A_PP_NVM_SEL, 3);
        axi_write(A_PP_NVM_DATA, 0x10u);
        ck("[NVM] ...and holds it valid (PP_NVM_STAT[7])",
           (axi_read(A_PP_NVM_STAT) >> 7) & 1u, 1);
    }

    void prove_the_identity_and_provision_the_entity_id() {
        ck("ID == 'MILN'", axi_read(A_ID), 0x4D494C4E);
        ck("VERSION 0x0060 originally widened pending to unflushed bindings and AECP marks; #502 now reports accepted live name/map writes, and carries 0x005F's saved-state snapshot ownership contract, 0x005E's applied gPTP timestamp latency corrections at 0x7F0, 0x005C's SRP status words read by code, 0x005B's SET_SAMPLING_RATE list-check pin, 0x005A's GET_TX_STATE Listener-code pin, 0x0059's PPS words, 0x0058's slip pair, ownerless option OFF and the 0x0055 notification work",
           axi_read(A_VERSION), 0x00020060);

        //! ENTITY IDENTITY, PROVISIONED ONCE AND EARLY (moved here 2026-08-13).
        //! These two writes used to sit inside the N-sink ACMP ctx2 section,
        //! which is deleted with the 0x800 ACMP table it graded - and every
        //! later section that talks ACMP depends on them: the processor's
        //! talker discriminates a PROBE_TX on target_eid == own entity_id, and
        //! its listener discriminates a CONNECT_RX_COMMAND on listener_entity_id.
        //! Against the CSR's zero reset value both of those match nothing, so a
        //! bench that leaves them unset gets silence and cannot tell it from a
        //! broken responder.
        axi_write(A_ADP_EIDHI, 0x020000FF);
        axi_write(A_ADP_EIDLO, 0xFE000001);      // 02:00:00:FF:FE:00:00:01
        for (int c = 0; c < 16; c++) step();
    }

    //! [AECP] THIS LEG STARTS WITH NO DESCRIPTOR MEMORY, ON PURPOSE AND ON
    //! RECORD: i_desc_mem_req_ready is held LOW until [AECP-IMG] below serves
    //! the image. Until processor pin d352bbaa this section graded the store's
    //! degrade path, a READ_DESCRIPTOR answered BAD_ARGUMENTS with no memory.
    //! That arm is RETIRED: since that pin AECP is held from reset until the
    //! D3 restore's terminal (parent D3 section 8.1), and the restore needs the
    //! image in place before PP_CTRL[1], so with no memory the command it
    //! graded is never answered at all. What this section grades instead is
    //! the hold and its admission (processor #131, 5873580810): the first AECP
    //! command is HELD in the shared ingress, unanswered, and every further
    //! one is DROPPED at its slot gate and counted in snapshot word 37, so
    //! ACMP, ADP and MAAP keep their slots. The held one is answered at the
    //! release, in [AECP-IMG] below.
    static constexpr uint16_t kHeldSeq = 0x4000;
    void prove_aecp_is_held_until_the_restore() {
        dm_answering = false;
        const std::vector<uint8_t> pl = {0x00,0x00, 0x00,0x00, 0x00,0x00, 0x00,0x00};
        bool spok = false;
        const uint32_t w37_0 = sp_read(SP_SNAPSHOT + 37, &spok);
        const auto r = aecp_xact(0x0004, kHeldSeq, pl);   // READ_DESCRIPTOR(ENTITY,0)
        ck("[AECP] before the restore READ_DESCRIPTOR is HELD, not answered",
           static_cast<long>(r.empty()), 1);
        const std::vector<uint8_t> f = aecp_request(0x0004, static_cast<uint16_t>(kHeldSeq + 3), pl);
        inject(f.data(), f.size(), 1200);
        const uint32_t w37_1 = sp_read(SP_SNAPSHOT + 37, &spok);
        ck("[AECP] ...a second one is DROPPED at the slot gate (word 37 +1)",
           static_cast<long>((w37_1 & 0xFFFFu) - (w37_0 & 0xFFFFu)), 1);
        ck("[AECP] ...read over a posted access that did not error",
           static_cast<long>(spok), 1);
    }

    //! [AECP-WTMO] THE RESPONSE MEMORY STOPS ANSWERING - AND THE STATION
    //! MUST REPORT, NOT WEDGE. The 2026-08-13 board defect was exactly this
    //! shape and nothing in this tree could have caught it: the bridge that
    //! stands where `rm_answering` stands here left its bus states only on
    //! `ack`, so ONE unanswered access parked it forever, silently. What made
    //! it lethal rather than local is the arbiter: the memory attachment re-arbitrates
    //! only when nothing is outstanding, so a master holding cyc/stb freezes
    //! every other master on that bus. The visible half of the fix is graded
    //! here - a memory that never acks must produce a well-formed
    //! ENTITY_MISBEHAVING and then HEAL, with no reset anywhere - and the
    //! bridge FSM that has to survive it is graded in
    //! sw/litex/test_pp_mem_bridge.py, which is where that FSM lives.
    //!
    //! This is the SAME degradation pp_shadow's section [N] grades on the bare
    //! processor, driven here through the whole datapath instead: real RX
    //! classify, the shared control TX lane, the real frame builder.
    void prove_a_wedged_response_memory_reports_and_heals() {
        {
            rm_answering = false;
            std::vector<uint8_t> pl = {0x00,0x00, 0x00,0x00, 0x00,0x00, 0x00,0x00};
            bool spok = false;
            auto r = aecp_xact(0x0004, 0x4001, pl);
            ck("[AECP-WTMO] a memory that NEVER ACKS still gets an ANSWER",
               static_cast<long>(r.size() >= 38), 1);
            if (r.size() >= 38) {
                ck("[AECP-WTMO] ...still an AEM_RESPONSE (message_type 1)",
                   r[15] & 0x0F, 1);
                //! the buffer's write watchdog voided the response, so the engine
                //! answers the ONE status that says "I could not build it"
                ck("[AECP-WTMO] ...with ENTITY_MISBEHAVING(10), the documented "
                   "degradation", aecp_status(r), 10);
                ck("[AECP-WTMO] ...carrying no payload it could not build "
                   "(cdl = 12)",
                   static_cast<long>(((static_cast<unsigned>(r[16]) & 7) << 8) | r[17]), 12);
                ck("[AECP-WTMO] ...still padded to the 60-octet minimum",
                   static_cast<long>(r.size()), 60);
            }
            //! ...and the fault is PER-COMMAND, not sticky: the buffer clears on
            //! the next open, so the very next command answers as it did before
            //! the memory went away. A wedge would fail HERE even if the check
            //! above passed on a lucky first frame.
            ck("[AECP-WTMO] ...and the response buffer reports its fault (word 36)",
               static_cast<long>((sp_read(SP_SNAPSHOT + 36, &spok) & 0x7u) != 0), 1);
            rm_answering = true;
            auto r2 = aecp_xact(0x0004, 0x4002, pl);
            //! this arm runs after the restore proved the image (processor pin
            //! d352bbaa holds AECP until then), so the healed READ_DESCRIPTOR
            //! of ENTITY 0 answers SUCCESS
            ck("[AECP-WTMO] the station HEALS when the memory returns (no reset)",
               static_cast<long>(r2.size() >= 38 && aecp_status(r2) == 0), 1);
            //! ...and the fault the wedge left clears with the heal. This is
            //! the one reading [AECP-IMG]'s word-36 check gave while this arm
            //! ran before it.
            ck("[AECP-WTMO] ...and the response buffer's fault clears (word 36)",
               sp_read(SP_SNAPSHOT + 36, &spok) & 0x7u, 0);
        }
    }

    //! [AECP-IMG] THE DESCRIPTOR MEMORY ANSWERS - AND THE ENTITY ENUMERATES.
    //!
    //! THE ARM THAT WAS MISSING, AND THE REASON THIS SECTION EXISTS. The
    //! degrade arms prove a station that fails well: a wedged memory gives a
    //! well-formed ENTITY_MISBEHAVING that heals (and, until processor pin
    //! d352bbaa, no memory gave a well-formed BAD_ARGUMENTS). NEITHER can go
    //! red against a control plane that never transacts on the descriptor
    //! ports at all, because that is the stimulus both of them apply. The 2026-08-13 board shipped
    //! with exactly that: img_valid 0, descriptor-store fault 8, and the
    //! response memory's dbg_lane_wr parked at 2 where a plane that reports
    //! reaches 17 on the same traffic. Every gate was green.
    //!
    //! So this grades the SUCCESS path, which is the whole supply chain:
    //!   1. the image the BUILD SHIPS - regenerated here by the same
    //!      avdecc/gen_aemi_image.py that sw/litex loads at PP_DESC_BASE_P -
    //!      served out of a memory with real miss latency and real bubbles;
    //!   2. the store VALIDATES it: snapshot word 34 bit 0 (img_valid) with
    //!      the fault nibble [4:1] at 0, read through the 0x920 side port;
    //!   3. READ_DESCRIPTOR answers SUCCESS with the right control_data_
    //!      length, and the descriptor bytes on the wire are the image's byte
    //!      for byte - including at a NON-ZERO index, which is the only way
    //!      the locate arithmetic is exercised at all;
    //!   4. the response-memory master COMMITTED the lanes those bytes need.
    //!      A write path that silently drops still produces a plausible frame
    //!      the moment the response fits in what it did manage to write.
    //! Returns true when the TIMED leg has printed its own tally and the
    //! run must stop here.
    bool prove_the_shipped_descriptor_image_enumerates() {
        std::string why;
        const bool built = aemi_load(AEMI_CFG_C, &why);
        ck("[AECP-IMG] the shipped generator emitted an image",
           static_cast<long>(built), 1);
        if (!built) printf("  [i]    %s\n", why.c_str());
        if (!built) return false;

        grade_the_image_header_and_the_side_port();
        grade_the_first_descriptors_on_the_wire();
        //! the wedged-response-memory arm needs AECP released, so it runs
        //! here, after the restore proved the image, in every leg and before
        //! the timed leg's return
        prove_a_wedged_response_memory_reports_and_heals();
        #ifdef DYNMAP_DEFAULT_TB
        //! THE #658 LEG ENDS HERE: the image is served and AECP is
        //! released, and nothing before this point has touched a map, so
        //! the first GET_AUDIO_MAP below reads the power-on maps.
        dynmap_power_on_and_adaptation_section();
        //! #762 on the shipping geometry, on its own fresh boot right after
        //! [DYNMAP]; the [MAPREC] below boots over an erased window, so
        //! neither case reads the other's state
        stopped_input_law_on_the_shipping_geometry();
        //! #637: the map records across a planted power cycle
        dynmap_map_records_section();
        //! #70: the volatile set across one, on a fresh boot of its own
        volatile_set_across_a_power_cycle_section();
        printf("--------------------------------------------------------------\n");
        printf("checks: %ld   failures: %ld\n", checks, fails);
        printf("RESULT: %s\n", fails ? "FAIL" : "PASS");
        return true;
        #endif
        #ifdef MAPREC_DRAIN_TB
        //! THE DRAIN LEG ENDS HERE: the map writer's abandoned write on a
        //! clock where every millisecond is one length ([DRAIN])
        maprec_drain_section();
        printf("--------------------------------------------------------------\n");
        printf("checks: %ld   failures: %ld\n", checks, fails);
        printf("RESULT: %s\n", fails ? "FAIL" : "PASS");
        return true;
        #endif
        #ifdef MAPREC_MP_TB
        //! THE #637 MULTI-PORT LEGS END HERE: the map records across every
        //! dynamic port of one direction (the [MAPREC] section's second half)
        maprec_multiport_section();
        printf("--------------------------------------------------------------\n");
        printf("checks: %ld   failures: %ld\n", checks, fails);
        printf("RESULT: %s\n", fails ? "FAIL" : "PASS");
        return true;
        #endif
        #ifdef NOTIFY_TIMED_TB
        //! THE TIMED LEG ENDS HERE: the image is served, so the
        //! notification section has names to set, and nothing after it
        //! is clocked for a compressed processor timebase. The clock-source
        //! walk runs first so this leg's AX 1x1 image is graded like the
        //! other legs' (which walk it inside the whole-model walk below):
        //! GET_CLOCK_SOURCE against the CLOCK_DOMAIN row, then the set
        //! against what the fabric follows (#389).
        grade_get_clock_source_against_the_clock_domain();
        grade_the_clock_source_set_against_the_fabric();
        notify_section(true);
        gsi_seam_section();
        unbind_order_section();
        entity_available_index_section();
        printf("--------------------------------------------------------------\n");
        printf("checks: %ld   failures: %ld\n", checks, fails);
        printf("RESULT: %s\n", fails ? "FAIL" : "PASS");
        return true;
        #endif
        grade_the_whole_model_through_every_read_command();
        return false;
    }

    //! The image's own header, and the side port that has to answer before
    //! a zero out of word 34 can mean anything at all.
    void grade_the_image_header_and_the_side_port() {
        printf("  [i]    image: %ld bytes, %ld descriptors\n",
               static_cast<long>(desc_img.size()), static_cast<long>(desc_want.size()));
        //! the magic is the first thing the store looks for at
        //! PP_DESC_BASE_P, so a generator that quietly emitted something
        //! else would fail every check below for the wrong reason
        uint32_t magic = 0;
        for (int i = 0; i < 4 && i < static_cast<int>(desc_img.size()); i++)
            magic = (magic << 8) | desc_img[i];
        ck("[AECP-IMG] ...beginning with the AEMI magic", magic,
           0x41454D49);

        //! THE MEMORY ARRIVES, and it never leaves again: a board does
        //! not lose its DRAM halfway through a session, and every later
        //! section reads the datapath with the plane in its shipping
        //! condition.
        dm_answering = true;
        //! the image is in place, so PP_CTRL[1] starts the restore walk (the
        //! firmware's order: the AEM image before nvm_boot()); the D3 writer's
        //! LOCATE proves the image and the walk releases AECP
        start_the_boot_restore_walk();
        //! the one AECP command held from before the restore is served at the
        //! release (the hold admission); take its answer off the wire here
        {
            const std::vector<uint8_t> held = await_aecp();
            ck("[AECP] ...and the held READ_DESCRIPTOR is answered at the release",
               static_cast<long>(held.size() >= 38
                                 && ((held[34] << 8) | held[35]) == kHeldSeq
                                 && aecp_status(held) == 0), 1);
        }

        //! THE SIDE PORT FIRST, so that a zero out of word 34 later can
        //! only mean "the store rejected the image" and never "this
        //! window reads zero".
        bool spok = false;
        ck("[AECP-IMG] the snapshot window answers ('KLPP')",
           sp_read(SP_SNAPSHOT + 0, &spok), 0x4B4C5050);
        ck("[AECP-IMG] ...over a posted access that did not error",
           static_cast<long>(spok), 1);
    }

    //! ---- the descriptors on the wire -----------------------------
    //! NO RESET ANYWHERE. With no memory the store was never asked for
    //! the image: the one AECP command sent before it was held, never
    //! dispatched. The memory then arrived and the restore walk's image
    //! proof (the D3 writer's LOCATE of ENTITY 0) made the store walk
    //! it, so the image is validated before the first command here is
    //! served, and the held command was already answered from it.
    //!
    //! dbg_lane_wr and the error counter beside it are CUMULATIVE, and
    //! the held command's answer already moved the lane count, so both
    //! are graded as DELTAS across the two reads below. Word 35 is
    //! {rerr[15:0], lane_wr[15:0]}.
    void grade_the_first_descriptors_on_the_wire() {
        bool spok = false;
        const uint32_t w35_0 = sp_read(SP_SNAPSHOT + 35, &spok);
        const size_t ent_len =
            grade_read_desc("[AECP-IMG] ENTITY,0", 0x0000, 0, 0x4011);
        const uint32_t w35_1 = sp_read(SP_SNAPSHOT + 35, &spok);

        //! ...and WHY it was served, read back rather than assumed. A
        //! served descriptor with img_valid still 0 would be the store
        //! answering out of stale line-buffer contents.
        const uint32_t w34 = sp_read(SP_SNAPSHOT + 34, &spok);
        printf("  [i]    desc-store word 34 = 0x%08X after %ld burst(s), "
               "%ld beat(s)\n", w34, dm_bursts, dm_beats);
        ck("[AECP-IMG] the store FETCHED from descriptor memory",
           static_cast<long>(dm_bursts > 0), 1);
        ck("[AECP-IMG] the image VALIDATED (word 34 bit 0)", w34 & 1u, 1);
        ck("[AECP-IMG] ...with no store fault (word 34 [4:1])",
           (w34 >> 1) & 0xFu, 0);
        //! INDEX 1, and a STREAM_INPUT on purpose. This end-station puts
        //! its media sink and its CRF sink both under STREAM_INPUT at
        //! different lengths, so the image emits them as two index runs
        //! and index 1 can only be served by subtracting the run base
        //! (KL_aecp_desc_store.sv scan_base_r). An index-0-only test
        //! never touches that arithmetic.
        const size_t si_len =
            grade_read_desc("[AECP-IMG] STREAM_INPUT,1", 0x0005, 1, 0x4012);
        const uint32_t w35_2 = sp_read(SP_SNAPSHOT + 35, &spok);

        const long lane_ent = static_cast<long>((w35_1 & 0xFFFFu) - (w35_0 & 0xFFFFu));
        const long lane_si  = static_cast<long>((w35_2 & 0xFFFFu) - (w35_1 & 0xFFFFu));
        printf("  [i]    response-memory lane writes: +%ld for ENTITY "
               "(%ld B), +%ld for STREAM_INPUT 1 (%ld B)\n",
               lane_ent, static_cast<long>(ent_len), lane_si, static_cast<long>(si_len));
        //! THE FLOOR IS THE PAYLOAD, not the DUT's accounting: 4 + the
        //! descriptor has to reach memory eight bytes at a time, so
        //! anything below (4 + len) / 8 commits means bytes never got
        //! there. The board's stuck 2 fails this by a factor of twenty.
        ck("[AECP-IMG] the response memory COMMITTED the ENTITY lanes",
           static_cast<long>(lane_ent >= static_cast<long>((4 + ent_len) / 8)), 1);
        ck("[AECP-IMG] ...and committed STREAM_INPUT 1's as well",
           static_cast<long>(lane_si >= static_cast<long>((4 + si_len) / 8)), 1);
        //! rerr counts responses the memory VOIDED. [AECP-WTMO], which
        //! runs after this, adds one deliberately, so only the delta across
        //! a working memory is honest here.
        ck("[AECP-IMG] no response was voided by the memory",
           static_cast<long>((w35_2 >> 16) - (w35_0 >> 16)), 0);
        ck("[AECP-IMG] the response buffer reports no fault (word 36)",
           sp_read(SP_SNAPSHOT + 36, &spok) & 0x7u, 0);
    }

    // ---- [AECP-MODEL] every command, against the whole model ----
    // The two spot-checks above proved the store serves A descriptor.
    // This proves it serves THE MODEL: every row the generator
    // emitted, then each read-side command against the field of the
    // descriptor its clause names. See the banner on grade_ti_head.
    void grade_the_whole_model_through_every_read_command() {
        read_every_descriptor_the_generator_emitted();
        get_every_semantic_name_in_the_model();
        prove_set_name_reaches_the_descriptor_and_back();
        grade_get_configuration_against_the_entity_row();
        grade_get_clock_source_against_the_clock_domain();
        grade_the_clock_source_set_against_the_fabric();
        prove_the_settings_face_reaches_the_datapath();
        grade_get_sampling_rate_against_the_audio_unit();
        grade_get_stream_format_shape_only();
        grade_entity_available_liveness();
        prove_the_negative_oracle_one_past_the_model();
    }

    //! the AECP sequence_id cursor the whole model walk shares
    uint16_t model_sq = 0x4100;
    //! what the generated CLOCK_DOMAIN lists, read by the set walk below
    //! and consumed by [CRF-SEL], [CLKSRC-WALK] and [CLKSRC-RANGE]: the
    //! count, the index of the CRF sink's INPUT_STREAM source (-1 until the
    //! walk has found it), and per listed index the class the fabric
    //! follows it as and, for an AAF source, its listener
    unsigned model_clksrc_count = 0;
    long model_crf_ix = -1;
    enum class ClkSrcClass { Internal, Crf, Aaf, Other };
    std::vector<ClkSrcClass> model_clksrc_class;
    std::vector<unsigned> model_clksrc_li;

    //! Every row the generator emitted, served by READ_DESCRIPTOR.
    void read_every_descriptor_the_generator_emitted() {
        long rows = 0;
        long worst_short = 0;
        for (std::map<uint32_t, std::vector<uint8_t> >::const_iterator
                 it = desc_want.begin(); it != desc_want.end(); ++it) {
            const unsigned ty = static_cast<unsigned>(it->first >> 16);
            const unsigned ix = static_cast<unsigned>(it->first & 0xFFFFu);
            char tag[96];
            snprintf(tag, sizeof tag,
                     "[AECP-MODEL] READ_DESCRIPTOR type %#06x index %u",
                     ty, ix);
            if (grade_read_desc(tag, ty, ix, model_sq++) == 0) worst_short++;
            rows++;
        }
        printf("  [i]    model-driven READ_DESCRIPTOR: %ld of the "
               "generator's %ld descriptors served\n",
               rows - worst_short, rows);
        //! a model with nothing in it would sail through the loop
        //! above having proved nothing at all - the vacuity check
        ck("[AECP-MODEL] the generated model is not empty",
           static_cast<long>(rows >= 8), 1);

    }

    // ---- GET_NAME for every semantic name in the model -------
    // The expected 64 bytes come from each descriptor's inline
    // field. The packed index rows supplied only the mapping, so
    // a table and descriptor that disagree cannot agree with the
    // same expectation by construction.
    void get_every_semantic_name_in_the_model() {
        long names_ok = 0;
        for (std::vector<NameWant>::const_iterator it = name_want.begin();
             it != name_want.end(); ++it) {
            std::vector<uint8_t> pl(8, 0);
            pl[0] = static_cast<uint8_t>(it->type >> 8); pl[1] = static_cast<uint8_t>(it->type);
            pl[2] = static_cast<uint8_t>(it->index >> 8); pl[3] = static_cast<uint8_t>(it->index);
            pl[4] = static_cast<uint8_t>(it->name_index >> 8);
            pl[5] = static_cast<uint8_t>(it->name_index);
            const std::vector<uint8_t> r = aecp_xact(0x0011, model_sq, pl);
            char t[128];
            snprintf(t, sizeof t,
                     "[AECP-MODEL] GET_NAME %#06x/%u name %u",
                     it->type, it->index, it->name_index);
            char w[176];
            snprintf(w, sizeof w, "%s: ANSWERED at the fixed length", t);
            ck(w, static_cast<long>(r.size()), 110);
            if (r.size() >= 110) {
                snprintf(w, sizeof w, "%s: status SUCCESS(0)", t);
                ck(w, aecp_status(r), 0);
                snprintf(w, sizeof w, "%s: cdl 84", t);
                ck(w, ((static_cast<unsigned>(r[16]) & 7) << 8) | r[17], 84);
                snprintf(w, sizeof w, "%s: selector echoed", t);
                ck(w, static_cast<long>(std::equal(pl.begin(), pl.end(),
                                       r.begin() + 38)), 1);
                snprintf(w, sizeof w,
                         "%s: bytes equal READ_DESCRIPTOR", t);
                ck(w, static_cast<long>(std::equal(it->bytes.begin(), it->bytes.end(),
                                       r.begin() + 46)), 1);
                names_ok++;
            }
            model_sq++;
        }
        ck("[AECP-MODEL] GET_NAME walked every generated name",
           names_ok, static_cast<long>(name_want.size()));
        printf("  [i]    model-driven GET_NAME: %ld of the "
               "generator's %ld names served\n", names_ok,
               static_cast<long>(name_want.size()));
    }

    // ---- SET_NAME, then GET_NAME and READ_DESCRIPTOR ----------
    // Use AUDIO_CLUSTER[0], a non-ENTITY name at the unaligned
    // descriptor offset 4 that originally exposed this defect.
    void prove_set_name_reaches_the_descriptor_and_back() {
        std::vector<NameWant>::const_iterator set_it = name_want.end();
        for (std::vector<NameWant>::const_iterator it = name_want.begin();
             it != name_want.end(); ++it) {
            if (it->type == 0x0014 && it->index == 0
                && it->name_index == 0) { set_it = it; break; }
        }
        ck("[AECP-MODEL] model has AUDIO_CLUSTER[0] name 0 to set",
           static_cast<long>(set_it != name_want.end()), 1);
        if (set_it != name_want.end()) {
            std::vector<uint8_t> changed(64);
            for (unsigned i = 0; i < changed.size(); ++i)
                changed[i] = static_cast<uint8_t>('A' + (i % 26));
            std::vector<uint8_t> pl(72, 0);
            pl[0] = 0x00; pl[1] = 0x14;
            pl[2] = 0x00; pl[3] = 0x00;
            std::copy(changed.begin(), changed.end(), pl.begin() + 8);
            const uint16_t set_sq = model_sq++;
            const std::vector<uint8_t> sr =
                aecp_xact(0x0010, set_sq, pl);
            ck("[AECP-MODEL] SET_NAME is SUCCESS(0)",
               sr.size() >= 110 ? aecp_status(sr) : -1, 0);
            ck("[AECP-MODEL] SET_NAME response cdl is 84",
               sr.size() >= 110
                   ? (((static_cast<unsigned>(sr[16]) & 7) << 8) | sr[17]) : -1,
               84);
            ck("[AECP-MODEL] SET_NAME returns the current new name",
               static_cast<long>(sr.size() >= 110
                      && std::equal(changed.begin(), changed.end(),
                                    sr.begin() + 46)), 1);

            std::vector<uint8_t> gp(pl.begin(), pl.begin() + 8);
            const std::vector<uint8_t> gr = aecp_xact(0x0011, model_sq++, gp);
            ck("[AECP-MODEL] GET_NAME after SET_NAME is SUCCESS(0)",
               gr.size() >= 110 ? aecp_status(gr) : -1, 0);
            ck("[AECP-MODEL] GET_NAME returns the written 64 bytes",
               static_cast<long>(gr.size() >= 110
                      && std::equal(changed.begin(), changed.end(),
                                    gr.begin() + 46)), 1);

            std::vector<uint8_t>& changed_desc =
                desc_want[(0x0014u << 16) | 0u];
            std::copy(changed.begin(), changed.end(),
                      changed_desc.begin() + 4);
            ck("[AECP-MODEL] READ_DESCRIPTOR after SET_NAME stays "
               "coherent", static_cast<long>(grade_read_desc(
                   "[AECP-MODEL] changed AUDIO_CLUSTER,0",
                   0x0014, 0, model_sq++) > 0), 1);
        }
    }

    // ---- GET_CONFIGURATION vs ENTITY.current_configuration ----
    void grade_get_configuration_against_the_entity_row() {
        const std::vector<uint8_t>* ent = desc_of(0x0000, 0);
        ck("[AECP-MODEL] the model HAS an ENTITY descriptor",
           static_cast<long>(ent != nullptr), 1);
        if (ent && ent->size() >= 312) {
            const unsigned want_cfg = model_be16(*ent, 310);
            const std::vector<uint8_t> r =
                aecp_xact(0x0007, model_sq, std::vector<uint8_t>());
            char t[96];
            snprintf(t, sizeof t, "[AECP-MODEL] GET_CONFIGURATION");
            if (r.size() >= 42) {
                char w[144];
                snprintf(w, sizeof w, "%s: ANSWERED", t);
                ck(w, static_cast<long>(r.size() >= 42), 1);
                snprintf(w, sizeof w, "%s: status SUCCESS(0)", t);
                ck(w, aecp_status(r), 0);
                snprintf(w, sizeof w, "%s: cdl 16 (IEEE 7.4.8.2)", t);
                ck(w, ((static_cast<unsigned>(r[16]) & 7) << 8) | r[17], 16);
                snprintf(w, sizeof w, "%s: reserved @24 is zero", t);
                ck(w, (static_cast<unsigned>(r[38]) << 8) | r[39], 0);
                snprintf(w, sizeof w,
                         "%s: configuration_index IS the model's "
                         "ENTITY.current_configuration", t);
                ck(w, (static_cast<unsigned>(r[40]) << 8) | r[41], static_cast<long>(want_cfg));
            } else {
                ck("[AECP-MODEL] GET_CONFIGURATION: ANSWERED",
                   static_cast<long>(r.size()), 42);
            }
            model_sq++;
        }
    }

    // ---- GET_CLOCK_SOURCE vs CLOCK_DOMAIN.clock_source_index --
    void grade_get_clock_source_against_the_clock_domain() {
        for (unsigned ix = 0; ix < 4; ix++) {
            const std::vector<uint8_t>* cd = desc_of(0x0024, ix);
            if (!cd) continue;
            char t[96];
            snprintf(t, sizeof t,
                     "[AECP-MODEL] GET_CLOCK_SOURCE CLOCK_DOMAIN %u",
                     ix);
            std::vector<uint8_t> pl(4, 0);
            pl[0] = 0x00; pl[1] = 0x24;
            pl[2] = static_cast<uint8_t>(ix >> 8); pl[3] = static_cast<uint8_t>(ix);
            const std::vector<uint8_t> r = aecp_xact(0x0017, model_sq, pl);
            if (grade_ti_head(t, r, 0x0017, model_sq, 0x0024, ix, 20)
                && r.size() >= 48) {
                char w[144];
                snprintf(w, sizeof w,
                         "%s: clock_source_index IS the model's", t);
                ck(w, (static_cast<unsigned>(r[42]) << 8) | r[43],
                   static_cast<long>(model_be16(*cd, 70)));
                snprintf(w, sizeof w, "%s: reserved @30 is zero", t);
                ck(w, (static_cast<unsigned>(r[44]) << 8) | r[45], 0);
            }
            model_sq++;
        }
    }

    // ---- the CLOCK_SOURCE set, against what the fabric follows -
    //! #389, as amended by #629: every CLOCK_SOURCE the model advertises
    //! must be one a controller can select AND the media plane follows.
    //! The fabric follows INTERNAL (the aligned grid), the CRF sink's
    //! INPUT_STREAM source, and since #629 one INPUT_STREAM source per
    //! AAF listener, measured by the AAF clock meter. They are listed in
    //! the class order of #629 D1: INTERNAL at 0, CRF at 1, AAF listener
    //! k at 2 + k. The walk reads the GENERATED descriptors rather than
    //! assuming a rule: 1722.1-2021 7.2.9.2 (clock_source_type @72,
    //! location_type @82, location_index @84) and 7.2.32
    //! (clock_sources_offset @72, clock_sources_count @74, the list @76).
    //! The classes it derives are what [CRF-SEL] and [CLKSRC-WALK] select,
    //! and the count is the edge [CLKSRC-RANGE] grades from both sides.
    void grade_the_clock_source_set_against_the_fabric() {
        const std::vector<uint8_t>* cd = desc_of(0x0024, 0);
        ck("[AECP-MODEL] the model has CLOCK_DOMAIN 0",
           static_cast<long>(cd != nullptr), 1);
        if (!cd) return;
        const unsigned count = model_be16(*cd, 74);
        model_clksrc_count = count;
        ck("[AECP-MODEL] CLOCK_DOMAIN 0 clock_sources_offset is 76 (7.2.32)",
           model_be16(*cd, 72), 76);
        //! the list is the identity permutation (avdecc/aem_descriptors.py
        //! d_clock_domain), which is what makes the processor's
        //! clock_source_index < clock_sources_count the membership test
        //! 7.4.23.1 asks for
        long identity = 1;
        for (unsigned k = 0; k < count; k++)
            if (model_be16(*cd, 76 + 2 * k) != k) identity = 0;
        ck("[AECP-MODEL] CLOCK_DOMAIN 0 lists CLOCK_SOURCE 0..count-1 in "
           "order", identity, 1);
        classify_the_listed_clock_sources(count);
        long internal = 0;
        long on_crf = 0;
        long other = 0;
        long in_order = 1;
        std::vector<long> per_listener(kNstreamsTb, 0);
        for (unsigned k = 0; k < count; k++) {
            switch (model_clksrc_class[k]) {
            case ClkSrcClass::Internal:
                internal++;
                if (k != 0) in_order = 0;
                break;
            case ClkSrcClass::Crf:
                on_crf++;
                if (k != 1) in_order = 0;
                break;
            case ClkSrcClass::Aaf:
                per_listener[model_clksrc_li[k]]++;
                if (k != 2 + model_clksrc_li[k]) in_order = 0;
                break;
            default:
                other++;
                break;
            }
        }
        long on_aaf = 0;
        long each_once = 1;
        for (long n : per_listener) {
            on_aaf += n;
            if (n != 1) each_once = 0;
        }
        ck("[AECP-MODEL] one INTERNAL CLOCK_SOURCE (the aligned grid)",
           internal, 1);
        ck("[AECP-MODEL] exactly one INPUT_STREAM CLOCK_SOURCE, at the CRF "
           "sink", on_crf, 1);
        ck("[AECP-MODEL] one INPUT_STREAM CLOCK_SOURCE on every AAF listener, "
           "and only one (#629)", each_once, 1);
        ck("[AECP-MODEL] the class order of #629 D1: INTERNAL 0, CRF 1, AAF "
           "listener k at 2 + k", in_order, 1);
        ck("[AECP-MODEL] no CLOCK_SOURCE of a kind the fabric cannot follow",
           other, 0);
        ck("[AECP-MODEL] every listed CLOCK_SOURCE is one the fabric follows",
           internal + on_crf + on_aaf, count);
    }

    //! one class per listed index, read off its CLOCK_SOURCE descriptor
    void classify_the_listed_clock_sources(unsigned count) {
        model_clksrc_class.assign(count, ClkSrcClass::Other);
        model_clksrc_li.assign(count, 0);
        for (unsigned k = 0; k < count; k++) {
            const std::vector<uint8_t>* cs = desc_of(0x000A, k);
            if (!cs) continue;
            const unsigned ty = model_be16(*cs, 72);   // clock_source_type
            const unsigned lt = model_be16(*cs, 82);   // location_type
            const unsigned li = model_be16(*cs, 84);   // location_index
            if (ty == 0x0000) {
                model_clksrc_class[k] = ClkSrcClass::Internal;
            } else if (ty == 0x0002 && lt == 0x0005 && li == kNstreamsTb) {
                model_clksrc_class[k] = ClkSrcClass::Crf;   // the CRF sink's
                model_crf_ix = static_cast<long>(k);
            } else if (ty == 0x0002 && lt == 0x0005 && li < kNstreamsTb) {
                model_clksrc_class[k] = ClkSrcClass::Aaf;   // AAF listener li
                model_clksrc_li[k] = li;
            }
        }
    }

    // ---- the SETTINGS FACE reaches the datapath ---------------
    // KL_pp_shadow republishes the dynamic store into
    // milan_datapath, where media_clk_resolve consumes the
    // clock-source face since #74 ([CRF-SEL] below grades that
    // chain). The anti-swap half stays load-bearing either way:
    // `cur_config` and `clk_src_index` are BOTH 16
    // bits, so swapping them at the port map is width-legal and
    // was invisible to every suite. Writing a distinguishing
    // value through one and asserting the OTHER did not move is
    // what makes the connection graded rather than merely
    // present.
    //
    // ORDER MATTERS. This block must stay below every
    // [AECP-MODEL] check that reads a field it writes. Today that
    // is GET_CLOCK_SOURCE alone. Setting the clock
    // source arms the dynamic store's valid bit for THAT field,
    // after which GET_CLOCK_SOURCE answers the overlay instead of
    // the image, and a model check above would compare the
    // overlay against the image and pass only because both happen
    // to read 0. A review caught exactly that.
    //
    // The valid bits are per field AND per index
    // (KL_aecp_dyn_state.sv), so the GET_SAMPLING_RATE,
    // GET_STREAM_FORMAT and ENTITY_AVAILABLE groups below are
    // unaffected — writing SEL_CLKSRC cannot arm SEL_RATE. Widen
    // this block and that stops being true: anything it writes
    // must have its model check ABOVE it.
    void prove_the_settings_face_reaches_the_datapath() {
        std::vector<uint8_t> cs(8, 0);
        std::vector<uint8_t> id(8, 0);
        prove_set_clock_source_moves_only_its_own_face(cs);
        prove_set_control_identify_reaches_the_datapath(id);
        restore_the_clock_source_and_identify_faces(cs, id);
        prove_the_crf_selection_reaches_the_one_resolve();
        prove_every_listed_clock_source_is_followed();
        prove_a_removed_clock_source_index_is_refused();
        //! HONEST LIMIT, stated rather than papered over. The
        //! configuration face cannot be MOVED on this model:
        //! avdecc/gen_aem_store.py emits configurations_count = 1,
        //! so E_SCFG's range check admits only index 0, which is
        //! also the reset value and the image's value. Tying
        //! pp_aecp_cur_config_w to zero is therefore
        //! indistinguishable from a working connection HERE, and
        //! the two checks above are honest about what they cover:
        //! the port map is not crossed, and the OTHER two faces do
        //! carry values. The tie-off itself is caught one level
        //! down, at the module output, by protocol-processor's
        //! tb/dyn_state ("current_configuration face is 0").
        printf("  [GAP]  [AECP-FACE] the configuration face is "
               "graded for CROSSING, not for carrying: this model "
               "declares 1 configuration so the only legal value "
               "is the reset value. A multi-configuration model "
               "would close it; tb/dyn_state covers the tie-off "
               "at the module boundary.\n");
    }

    //! SET_CLOCK_SOURCE moves the clock-source face and, being the same
    //! width, must be shown NOT to move the configuration face beside it.
    void prove_set_clock_source_moves_only_its_own_face(std::vector<uint8_t>& cs) {
        const uint16_t cfg0 = static_cast<uint16_t>(dut->rootp->milan_datapath__DOT__pp_aecp_cur_config_w);
        cs[0] = 0x00; cs[1] = 0x24;      // CLOCK_DOMAIN @24
        cs[2] = 0x00; cs[3] = 0x00;      // index 0     @26
        cs[4] = 0x00; cs[5] = 0x01;      // clock_source_index 1
        const std::vector<uint8_t> r = aecp_xact(0x0016, model_sq++, cs);
        ck("[AECP-FACE] SET_CLOCK_SOURCE(1) was ANSWERED",
           static_cast<long>(r.size() >= 42), 1);
        if (r.size() >= 42 && aecp_status(r) == 0) {
            ck("[AECP-FACE] the datapath sees clock source 1",
               static_cast<long>(dut->rootp
                   ->milan_datapath__DOT__pp_aecp_clk_src_index_w),
               1);
            //! THE ANTI-SWAP ASSERTION: same width, must NOT move.
            //! This is what the check proves — that the two 16-bit
            //! ports are not crossed at the port map. It does NOT
            //! prove the configuration face carries anything; see
            //! the GAP printed below.
            ck("[AECP-FACE] ...and the configuration face did NOT "
               "move with it (the two are both 16 bits)",
               static_cast<long>(dut->rootp
                   ->milan_datapath__DOT__pp_aecp_cur_config_w),
               static_cast<long>(cfg0));
        } else {
            ck("[AECP-FACE] SET_CLOCK_SOURCE(1) status SUCCESS(0)",
               r.size() >= 42 ? aecp_status(r) : -1, 0);
        }
    }

    //! IDENTIFY is 8 bits and volatile (Milan 5.3.12), so it
    //! is the one field whose face can be moved and moved back
    void prove_set_control_identify_reaches_the_datapath(std::vector<uint8_t>& id) {
        id[0] = 0x00; id[1] = 0x1A;      // CONTROL @24
        id[2] = 0x00; id[3] = 0x00;      // index 0 @26
        id[4] = 0xFF;                    // value 255 @28
        const std::vector<uint8_t> ri = aecp_xact(0x0018, model_sq++, id);
        ck("[AECP-FACE] SET_CONTROL(IDENTIFY, 255) was ANSWERED",
           static_cast<long>(ri.size() >= 42), 1);
        //! grade the STATUS, not just the arrival. Gating the face
        //! check on an ungraded precondition made it vanish rather
        //! than fail when the SET was refused — a check that can
        //! silently not run is not a check.
        ck("[AECP-FACE] SET_CONTROL(IDENTIFY, 255) is SUCCESS(0)",
           ri.size() >= 42 ? aecp_status(ri) : -1, 0);
        if (ri.size() >= 42 && aecp_status(ri) == 0)
            ck("[AECP-FACE] the datapath sees IDENTIFY asserted",
               static_cast<long>(dut->rootp
                   ->milan_datapath__DOT__pp_aecp_identify_w),
               255);
    }

    //! PUT IT BACK. The model-driven GET_* checks below read
    //! the same store and compare against the IMAGE, so a
    //! test that writes and walks away turns into a failure
    //! two hundred lines later — which is exactly what the
    //! first cut of this block did. Restoring is also the
    //! only way to grade that the face follows DOWN as well
    //! as up; a latch that only ever sets looks identical.
    void restore_the_clock_source_and_identify_faces(std::vector<uint8_t>& cs,
                                                     std::vector<uint8_t>& id) {
        cs[5] = 0x00;                     // clock source back to 0
        aecp_xact(0x0016, model_sq++, cs);
        ck("[AECP-FACE] the face follows back DOWN to 0",
           static_cast<long>(dut->rootp
               ->milan_datapath__DOT__pp_aecp_clk_src_index_w), 0);
        id[4] = 0x00;                     // IDENTIFY back off
        aecp_xact(0x0018, model_sq++, id);
        ck("[AECP-FACE] ...and IDENTIFY deasserts",
           static_cast<long>(dut->rootp
               ->milan_datapath__DOT__pp_aecp_identify_w), 0);
    }

    //! #74 [CRF-SEL]: the command chain, from SET_CLOCK_SOURCE to the media
    //! plane's one registered resolve and the follow select it drives.
    void prove_the_crf_selection_reaches_the_one_resolve() {
        #ifndef DIVERGENT_TB
        //! #74 [CRF-SEL]: the COMMAND CHAIN reaches the media
        //! plane's one resolve. The CRF index is READ out of the
        //! generated CLOCK_SOURCE descriptors by the [AECP-MODEL]
        //! set walk above (the one INPUT_STREAM source, located at
        //! the CRF sink) - never a rule restated here: hardcoding
        //! "2" was the 8-listener bug the generator banner records,
        //! and #389 moved the index again by dropping the per-
        //! listener sources. Selected: the registered verdict and
        //! the follow select rise; restored: they fall. The NCO
        //! gate is engaged at both ends (#629 A2-a: the aligner runs
        //! at INTERNAL too), so it is graded steady. The selected-mode
        //! PHYSICS (grid alignment, the live status slice, mr)
        //! runs where the clock ratio exists - obj_aclk's [CRF]
        //! phase; this arm owns only the chain.
        ck("[CRF-SEL] the model names a CRF CLOCK_SOURCE to select",
           static_cast<long>(model_crf_ix >= 0), 1);
        const uint16_t crf_ix =
            static_cast<uint16_t>(model_crf_ix < 0 ? 0 : model_crf_ix);
        std::vector<uint8_t> c5(8, 0);
        c5[0] = 0x00; c5[1] = 0x24;      // CLOCK_DOMAIN @24
        c5[4] = static_cast<uint8_t>(crf_ix >> 8);
        c5[5] = static_cast<uint8_t>(crf_ix);
        const std::vector<uint8_t> r5 =
            aecp_xact(0x0016, model_sq++, c5);
        ck("[CRF-SEL] SET_CLOCK_SOURCE(CRF) answers SUCCESS",
           r5.size() >= 42 ? aecp_status(r5) : -1, 0);
        for (int c = 0; c < 8; c++) step();
        ck("[CRF-SEL] the one registered resolve reads CRF",
           static_cast<long>(dut->rootp
               ->milan_datapath__DOT__crf_clk_selected_r), 1);
        ck("[CRF-SEL] the follow select rose with it",
           static_cast<long>(dut->rootp
               ->milan_datapath__DOT__follow_sel_r), 1);
        ck("[CRF-SEL] the NCO gate is engaged under CRF",
           static_cast<long>(dut->rootp
               ->milan_datapath__DOT__mnco_servo_en_w), 1);
        c5[4] = 0; c5[5] = 0;
        aecp_xact(0x0016, model_sq++, c5);
        for (int c = 0; c < 8; c++) step();
        ck("[CRF-SEL] restore: the verdict falls to INTERNAL",
           static_cast<long>(dut->rootp
               ->milan_datapath__DOT__crf_clk_selected_r), 0);
        ck("[CRF-SEL] ...and the follow select falls with it",
           static_cast<long>(dut->rootp
               ->milan_datapath__DOT__follow_sel_r), 0);
        ck("[CRF-SEL] ...while the NCO gate stays engaged at INTERNAL "
           "(#629 A2-a)",
           static_cast<long>(dut->rootp
               ->milan_datapath__DOT__mnco_servo_en_w), 1);
        #endif
    }

    //! #629 [CLKSRC-WALK]: every index the CLOCK_DOMAIN lists is accepted
    //! by SET_CLOCK_SOURCE, reads back through GET_CLOCK_SOURCE, and the
    //! one registered decode follows it as the class its descriptor names
    //! (classify_the_listed_clock_sources). For an AAF source the AAF
    //! clock meter's own status word must name the listener and read
    //! enabled, so the generated per-index tables are graded through to
    //! the meter. The servo leaves IDLE only on a locked reference
    //! (KL_mmcm_drp_servo IDLE_S), and no talker streams here, so its
    //! select, follow_sel_r, is the servo-side observation. The
    //! selection is restored at the end.
    void prove_every_listed_clock_source_is_followed() {
        const unsigned count = model_clksrc_count;
        const uint16_t cur = static_cast<uint16_t>(
            dut->rootp->milan_datapath__DOT__pp_aecp_clk_src_index_w);
        std::vector<uint8_t> c(8, 0);
        c[0] = 0x00; c[1] = 0x24;             // CLOCK_DOMAIN 0 @24..@27
        for (unsigned k = 0; k < count && k < model_clksrc_class.size(); k++) {
            char t[96];
            snprintf(t, sizeof t, "[CLKSRC-WALK] SET_CLOCK_SOURCE(%u)", k);
            c[4] = static_cast<uint8_t>(k >> 8);
            c[5] = static_cast<uint8_t>(k);
            const std::vector<uint8_t> r = aecp_xact(0x0016, model_sq++, c);
            char w[160];
            snprintf(w, sizeof w, "%s answers SUCCESS", t);
            ck(w, r.size() >= 42 ? aecp_status(r) : -1, 0);
            for (int n = 0; n < 8; n++) step();
            std::vector<uint8_t> g(4, 0);
            g[0] = 0x00; g[1] = 0x24;
            const std::vector<uint8_t> rg = aecp_xact(0x0017, model_sq++, g);
            snprintf(w, sizeof w, "%s reads back", t);
            ck(w, rg.size() >= 46
                   ? ((static_cast<unsigned>(rg[42]) << 8) | rg[43]) : 0xFFFFFFFFul,
               k);
            grade_the_decode_of_one_index(t, k);
        }
        c[4] = static_cast<uint8_t>(cur >> 8);
        c[5] = static_cast<uint8_t>(cur);
        aecp_xact(0x0016, model_sq++, c);
        for (int n = 0; n < 8; n++) step();
        ck("[CLKSRC-WALK] restore: the face is back at the current index",
           static_cast<long>(dut->rootp
               ->milan_datapath__DOT__pp_aecp_clk_src_index_w), cur);
    }

    //! the registered decode against the class the model names for index k
    void grade_the_decode_of_one_index(const char* t, unsigned k) {
        const ClkSrcClass cls = model_clksrc_class[k];
        const auto* rp = dut->rootp;
        const long want_int = (cls == ClkSrcClass::Internal) ? 1 : 0;
        const long want_crf = (cls == ClkSrcClass::Crf) ? 1 : 0;
        const long want_aaf = (cls == ClkSrcClass::Aaf) ? 1 : 0;
        char w[192];
        snprintf(w, sizeof w, "%s decodes as INTERNAL: %ld", t, want_int);
        ck(w, static_cast<long>(rp->milan_datapath__DOT__int_clk_selected_r),
           want_int);
        snprintf(w, sizeof w, "%s decodes as CRF: %ld", t, want_crf);
        ck(w, static_cast<long>(rp->milan_datapath__DOT__crf_clk_selected_r),
           want_crf);
        snprintf(w, sizeof w, "%s decodes as AAF: %ld", t, want_aaf);
        ck(w, static_cast<long>(rp->milan_datapath__DOT__aaf_clk_selected_r),
           want_aaf);
        snprintf(w, sizeof w, "%s: the servo select follows a stream source", t);
        ck(w, static_cast<long>(rp->milan_datapath__DOT__follow_sel_r),
           want_crf | want_aaf);
        if (cls != ClkSrcClass::Aaf) return;
        const unsigned li = model_clksrc_li[k];
        constexpr uint16_t A_AAFM_STAT = 0x8E0;
        const uint32_t st = axi_read(A_AAFM_STAT);
        snprintf(w, sizeof w, "%s: the meter follows listener %u (AAFM_STAT[7:4])",
                 t, li);
        ck(w, static_cast<long>((st >> 4) & 0xF), static_cast<long>(li));
        snprintf(w, sizeof w, "%s: the meter is enabled (AAFM_STAT[2])", t);
        ck(w, static_cast<long>((st >> 2) & 1), 1);
    }

    //! #389 [CLKSRC-RANGE]: a SET_CLOCK_SOURCE naming an index the
    //! CLOCK_DOMAIN does not list answers BAD_ARGUMENTS (1722.1-2021
    //! 7.4.23.1, Milan v1.2 5.4.2.15) carrying the CURRENT index, and
    //! moves neither the stored selection nor the face the media plane
    //! resolves - the processor's E_SCLKS range check against
    //! clock_sources_count. Two indexes are refused: the count itself
    //! (one past the list) and 0xFFFF. #389's third, NSTREAMS + 1, is
    //! listed again since #629 (AAF listener NSTREAMS - 1's source), so
    //! [CLKSRC-WALK] above accepts it, with every other listed index. The
    //! edge is then graded from the inside: count - 1 (the last AAF
    //! source) is accepted, and the selection is restored.
    void prove_a_removed_clock_source_index_is_refused() {
        const unsigned count = model_clksrc_count;
        const uint16_t cur = static_cast<uint16_t>(
            dut->rootp->milan_datapath__DOT__pp_aecp_clk_src_index_w);
        ck("[CLKSRC-RANGE] the model lists at least the INTERNAL source",
           static_cast<long>(count >= 1), 1);
        const uint16_t refused[2] = {
            static_cast<uint16_t>(count),
            0xFFFF };
        const char* why[2] = {
            "clock_sources_count, one past the list",
            "0xFFFF" };
        std::vector<uint8_t> c(8, 0);
        c[0] = 0x00; c[1] = 0x24;             // CLOCK_DOMAIN 0 @24..@27
        for (int i = 0; i < 2; i++) {
            char t[128];
            snprintf(t, sizeof t, "[CLKSRC-RANGE] SET_CLOCK_SOURCE(%u: %s)",
                     refused[i], why[i]);
            c[4] = static_cast<uint8_t>(refused[i] >> 8);
            c[5] = static_cast<uint8_t>(refused[i]);
            const std::vector<uint8_t> r = aecp_xact(0x0016, model_sq++, c);
            char w[224];
            snprintf(w, sizeof w, "%s answers BAD_ARGUMENTS(7)", t);
            ck(w, r.size() >= 42 ? aecp_status(r) : -1, 7);
            snprintf(w, sizeof w, "%s carries the CURRENT index", t);
            ck(w, r.size() >= 46
                   ? ((static_cast<unsigned>(r[42]) << 8) | r[43]) : 0xFFFFFFFFul,
               cur);
            snprintf(w, sizeof w, "%s: reserved @30 is zero", t);
            ck(w, r.size() >= 46
                   ? ((static_cast<unsigned>(r[44]) << 8) | r[45]) : 0xFFFFFFFFul,
               0);
            for (int k = 0; k < 8; k++) step();
            snprintf(w, sizeof w, "%s: the resolved face did not move", t);
            ck(w, static_cast<long>(dut->rootp
                   ->milan_datapath__DOT__pp_aecp_clk_src_index_w), cur);
        }
        std::vector<uint8_t> g(4, 0);
        g[0] = 0x00; g[1] = 0x24;
        const std::vector<uint8_t> rg = aecp_xact(0x0017, model_sq++, g);
        ck("[CLKSRC-RANGE] GET_CLOCK_SOURCE still reads the current index",
           rg.size() >= 46
               ? ((static_cast<unsigned>(rg[42]) << 8) | rg[43]) : 0xFFFFFFFFul,
           cur);
        //! the edge from the inside: the last listed index is accepted
        const uint16_t last = static_cast<uint16_t>(count - 1);
        c[4] = static_cast<uint8_t>(last >> 8);
        c[5] = static_cast<uint8_t>(last);
        const std::vector<uint8_t> ra = aecp_xact(0x0016, model_sq++, c);
        ck("[CLKSRC-RANGE] SET_CLOCK_SOURCE(count - 1) answers SUCCESS",
           ra.size() >= 42 ? aecp_status(ra) : -1, 0);
        for (int k = 0; k < 8; k++) step();
        ck("[CLKSRC-RANGE] ...and the resolved face follows to count - 1",
           static_cast<long>(dut->rootp
               ->milan_datapath__DOT__pp_aecp_clk_src_index_w), last);
        c[4] = static_cast<uint8_t>(cur >> 8);
        c[5] = static_cast<uint8_t>(cur);
        aecp_xact(0x0016, model_sq++, c);
        for (int k = 0; k < 8; k++) step();
        ck("[CLKSRC-RANGE] restore: the face is back at the current index",
           static_cast<long>(dut->rootp
               ->milan_datapath__DOT__pp_aecp_clk_src_index_w), cur);
    }

    // ---- GET_SAMPLING_RATE vs AUDIO_UNIT.current_sampling_rate
    void grade_get_sampling_rate_against_the_audio_unit() {
        for (unsigned ix = 0; ix < 4; ix++) {
            const std::vector<uint8_t>* au = desc_of(0x0002, ix);
            if (!au) continue;
            char t[96];
            snprintf(t, sizeof t,
                     "[AECP-MODEL] GET_SAMPLING_RATE AUDIO_UNIT %u",
                     ix);
            std::vector<uint8_t> pl(4, 0);
            pl[0] = 0x00; pl[1] = 0x02;
            pl[2] = static_cast<uint8_t>(ix >> 8); pl[3] = static_cast<uint8_t>(ix);
            const std::vector<uint8_t> r = aecp_xact(0x0015, model_sq, pl);
            if (grade_ti_head(t, r, 0x0015, model_sq, 0x0002, ix, 20)
                && r.size() >= 46) {
                char w[144];
                const unsigned long want_sr = model_be32(*au, 136);
                snprintf(w, sizeof w,
                         "%s: sampling_rate IS the model's "
                         "current_sampling_rate (%lu)", t, want_sr);
                ck(w, static_cast<long>(model_be32(
                          std::vector<uint8_t>(r.begin() + 42,
                                               r.end()), 0)),
                   static_cast<long>(want_sr));
                //! ...and it is a rate the model actually declares.
                //! A device answering a plausible-but-undeclared rate
                //! passes the compare above only if the model says so.
                ck("[AECP-MODEL] ...and the model's rate is non-zero",
                   static_cast<long>(want_sr > 0), 1);
            }
            model_sq++;
        }
    }

    // ---- GET_STREAM_FORMAT: shape only, and why --------------
    void grade_get_stream_format_shape_only() {
        for (unsigned ty = 0x0005; ty <= 0x0006; ty++) {
            for (unsigned ix = 0; ix < 4; ix++) {
                if (!desc_of(ty, ix)) continue;
                char t[96];
                snprintf(t, sizeof t,
                         "[AECP-MODEL] GET_STREAM_FORMAT %#06x/%u",
                         ty, ix);
                std::vector<uint8_t> pl(4, 0);
                pl[0] = static_cast<uint8_t>(ty >> 8); pl[1] = static_cast<uint8_t>(ty);
                pl[2] = static_cast<uint8_t>(ix >> 8); pl[3] = static_cast<uint8_t>(ix);
                const std::vector<uint8_t> r =
                    aecp_xact(0x0009, model_sq, pl);
                grade_ti_head(t, r, 0x0009, model_sq, ty, ix, 24);
                model_sq++;
            }
        }
    }

    // ---- ENTITY_AVAILABLE: the liveness probe (Milan Section 5.4.2.3) --------
    void grade_entity_available_liveness() {
        const std::vector<uint8_t> r =
            aecp_xact(0x0002, model_sq, std::vector<uint8_t>());
        ck("[AECP-MODEL] ENTITY_AVAILABLE: ANSWERED",
           static_cast<long>(r.size() >= 58), 1);
        if (r.size() >= 58) {
            ck("[AECP-MODEL] ENTITY_AVAILABLE: status SUCCESS(0)",
               aecp_status(r), 0);
            ck("[AECP-MODEL] ENTITY_AVAILABLE: cdl 32 (7.4.3.2)",
               ((static_cast<unsigned>(r[16]) & 7) << 8) | r[17], 32);
            //! Milan D7 forbids ever granting ACQUIRE, so
            //! ENTITY_ACQUIRED and acquired_controller_id are
            //! structurally zero on a compliant Milan device -
            //! not merely zero because nothing acquired it yet
            ck("[AECP-MODEL] ...ENTITY_ACQUIRED is clear (Milan D7)",
               static_cast<long>(model_be32(std::vector<uint8_t>(
                          r.begin() + 38, r.end()), 0) & 1ul), 0);
            long acq = 0;
            for (int i = 0; i < 8; i++) if (r[42 + i]) acq++;
            ck("[AECP-MODEL] ...acquired_controller_id is zero",
               acq, 0);
        }
        model_sq++;
    }

    // ---- THE NEGATIVE ORACLE: one past the end of the model ---
    // desc_of() returning nullptr IS the model saying "absent",
    // so the whole type space gets a miss oracle for free. A
    // device that answers SUCCESS for a descriptor its own model
    // does not declare is the failure this catches.
    void prove_the_negative_oracle_one_past_the_model() {
        const unsigned tys[] = {0x0000, 0x0002, 0x0005, 0x0006,
                                0x0009, 0x0024};
        long probed = 0;
        for (unsigned k = 0; k < sizeof tys / sizeof tys[0]; k++) {
            unsigned ix = 0;
            while (ix < 64 && desc_of(tys[k], ix)) ix++;
            if (ix == 0 || ix >= 64) continue;   // absent type
            std::vector<uint8_t> pl(8, 0);
            pl[4] = static_cast<uint8_t>(tys[k] >> 8); pl[5] = static_cast<uint8_t>(tys[k]);
            pl[6] = static_cast<uint8_t>(ix >> 8);      pl[7] = static_cast<uint8_t>(ix);
            const std::vector<uint8_t> r =
                aecp_xact(0x0004, model_sq++, pl);
            char w[144];
            snprintf(w, sizeof w,
                     "[AECP-MODEL] type %#06x index %u is NOT in "
                     "the model and refuses NO_SUCH_DESCRIPTOR",
                     tys[k], ix);
            ck(w, static_cast<long>(r.size() >= 18 ? aecp_status(r) : -1), 2);
            probed++;
        }
        ck("[AECP-MODEL] the negative oracle actually probed",
           static_cast<long>(probed >= 3), 1);
    }

    void prove_the_dynamic_map_store_starts_empty() {
        #ifdef AX8X8_TB
        // ---- #658: RESET STARTS FROM THE POWER-ON MAP, AND IT IS IN THE RAM ----
        //      Until #658 this proved the opposite: no seeder wrote the capture
        //      map RAM, so key 0 read EMPTY, and its comment said this block
        //      must change the day a seeder returned. It has: the parent's boot
        //      writer projects the power-on map (stream channel c on cluster c)
        //      into the RAM, so key 0 - output port 0's stream channel 0 - holds
        //      cluster 0's capture word, the Pilot {en, src 4 TONE}. On this
        //      shape the dynamic output map puts the crossbar in circuit from
        //      reset, so no CHMAP_CTRL arm is involved.
        //
        //      The READ mux is still live (bit 26 valid), and the RAM holds the
        //      power-on map rather than whatever a CSR write left there.
        {
            axi_write(0x904, 0x100);             // capture side, key 0
            axi_write(0x910, 1);
            uint32_t sv = 0;
            for (int g = 0; g < 64; g++) {
                sv = axi_read(0x910);
                if ((sv & 1) == 0) break;
            }
            uint32_t seed0 = axi_read(0x914);
            ck("0x002C: the capture-map READ mux is still live (bit 26)",
               (seed0 >> 26) & 1, 1);
            ck("0x002C: key 0 holds the power-on map's Pilot word (#658)",
               seed0 & 0x1FFF, 0x1400);
            ck("0x002C: ...with CHMAP_CTRL[0] still 0: no CSR arm wrote it",
               axi_read(0x900) & 1, 0);
        }
        {
            //! ...and every port's: GET_AUDIO_MAP reads stream channel c on
            //! cluster c, and capture key p*8 + c holds that cluster's word -
            //! the Pilot at cluster 0, then port p's loopback channels, whose
            //! words carry the port in their idxh field
            long off = 0;
            long ram_off = 0;
            for (int p = 0; p < kNstreamsTb; p++) {
                off += power_on_page_off(0x000F, static_cast<uint16_t>(p),
                                         static_cast<uint16_t>(p), 8);
                for (int c = 0; c < 8; c++) {
                    const uint32_t want = (c == 0) ? 0x1400u
                        : ((((c - 1) & 1) ? 0x0800u : 0u) | 0x0500u
                           | (static_cast<uint32_t>(p) << 4)
                           | (static_cast<uint32_t>(c - 1) >> 1));
                    axi_write(0x904, 0x100u | static_cast<uint32_t>(p * 8 + c));
                    axi_write(0x910, 1);
                    for (int g = 0; g < 64; g++)
                        if ((axi_read(0x910) & 1) == 0) break;
                    if ((axi_read(0x914) & 0x1FFF) != want) ram_off++;
                }
            }
            ck("#658: every output port powers up with the identity map", off, 0);
            ck("#658: ...and the capture RAM holds every port's", ram_off, 0);
        }
        #endif
    }

    // ==================================================================
    //  [DYNMAP] issue #658: THE POWER-ON AUDIO MAPS, A FORMAT CHANGE UNDER
    //  MILAN 5.4.2.7, AND THE MAPS A RESTORED FORMAT LEAVES, on the
    //  shipping AX7101 1x1 TDM8 geometry (#658 rulings 5988293154 and
    //  5988843004).
    //
    //  THE POWER-ON MAP. On both stream ports, stream channel c maps to
    //  cluster c for every c below the smaller of the stream's channel count
    //  and the port's cluster count. It is read where a controller reads it,
    //  GET_AUDIO_MAP, and where the media path reads it, the two crossbar
    //  RAMs through the CSR readback.
    //
    //  A FORMAT CHANGE. Milan v1.2 5.4.2.7 governs: a SET_STREAM_FORMAT that
    //  drops a channel an existing mapping references is refused with
    //  BAD_ARGUMENTS, the format and the maps unchanged. A controller that
    //  narrows a stream REMOVEs the higher mappings first, and nothing adds
    //  a mapping back when the stream widens again.
    //
    //  A RESTORE. A saved 4-channel input format (record 0x30, framed by
    //  gen_nvm_window.py with every other record erased) is restored at the
    //  next boot beside the power-on map clipped to it before AECP is
    //  released: GET reads 4 channels and 4 identity mappings, and a SET of
    //  8 channels succeeds because no mapping is orphaned.
    //
    //  Every count the expectation uses is READ, not restated: the channel
    //  counts come from GET_STREAM_FORMAT, the cluster counts from the
    //  shipped image's STREAM_PORT descriptors (number_of_clusters,
    //  1722.1-2021 7.2.13, offset 12). Only the scenario's 8 -> 4 -> 8 and
    //  the saved 4 are literals, because they are the scenario.
    // ==================================================================

    //! ONE GET_AUDIO_MAP page as a controller reads it (1722.1-2021
    //! 7.4.44.2): number_of_maps @44, number_of_mappings @46, the records
    //! from @50 as {stream_index, stream_channel, cluster_offset,
    //! cluster_channel}
    struct AmapPage {
        long status = -1;
        long cdl = -1;
        long nmaps = -1;
        long nmappings = -1;
        std::vector<std::array<uint16_t, 4> > rec;
    };
    uint16_t dynmap_sq = 0x6580;

    AmapPage get_audio_map_page0(uint16_t ty, uint16_t ix) {
        //! the full 7.4.44.1 command: the key, map_index 0, reserved 0
        std::vector<uint8_t> pl = desc_key(ty, ix);
        pl.resize(8, 0);
        const std::vector<uint8_t> r = aecp_xact(0x002B, dynmap_sq++, pl);
        AmapPage p;
        p.status = aecp_status(r);
        p.cdl = cdl_of(r);
        if (r.size() < 50) return p;
        p.nmaps = (r[44] << 8) | r[45];
        p.nmappings = (r[46] << 8) | r[47];
        for (size_t at = 50; at + 8 <= r.size()
                 && p.rec.size() < static_cast<size_t>(p.nmappings); at += 8) {
            std::array<uint16_t, 4> m{};
            for (size_t f = 0; f < 4; f++)
                m[f] = static_cast<uint16_t>((r[at + 2*f] << 8) | r[at + 2*f + 1]);
            p.rec.push_back(m);
        }
        return p;
    }

    //! a stream's CURRENT channel count (GET_STREAM_FORMAT @42, the AAF
    //! channels_per_frame field at [31:22]), and the format itself
    long current_channels(uint16_t ty, uint16_t ix, uint64_t* fmt) {
        const std::vector<uint8_t> r =
            aecp_xact(0x0009, dynmap_sq++, desc_key(ty, ix));
        if (aecp_status(r) != 0 || r.size() < 50) return -1;
        *fmt = be64_at(r, 42);
        return static_cast<long>((*fmt >> 22) & 0x3FF);
    }

    //! a Stream Port's number_of_clusters, out of the image this leg serves
    long port_clusters(uint16_t ty, uint16_t ix) {
        const std::vector<uint8_t>* d = desc_of(ty, ix);
        if (d == nullptr || d->size() < 14) return -1;
        return ((*d)[12] << 8) | (*d)[13];
    }

    //! One page against the identity {stream, c, c, 0} for c < n.
    long identity_pages = 0;
    void grade_identity_page(const char* tag, uint16_t ty, uint16_t stream,
                             long n) {
        const AmapPage p = get_audio_map_page0(ty, 0);
        printf("  [i]    %s: status %ld, number_of_maps %ld, %ld mapping(s)",
               tag, p.status, p.nmaps, p.nmappings);
        for (const std::array<uint16_t, 4>& m : p.rec)
            printf(" s%u.c%u->o%u.c%u", static_cast<unsigned>(m[0]),
                   static_cast<unsigned>(m[1]), static_cast<unsigned>(m[2]),
                   static_cast<unsigned>(m[3]));
        printf("\n");
        char w[160];
        snprintf(w, sizeof w, "[DYNMAP] %s: GET_AUDIO_MAP SUCCESS", tag);
        ck(w, static_cast<unsigned long>(p.status), 0);
        snprintf(w, sizeof w, "[DYNMAP] %s: number_of_maps 1", tag);
        ck(w, static_cast<unsigned long>(p.nmaps), 1);
        snprintf(w, sizeof w, "[DYNMAP] %s: cdl carries every counted record",
                 tag);
        ck(w, static_cast<unsigned long>(p.cdl),
           static_cast<unsigned long>(24 + 8 * p.nmappings));
        snprintf(w, sizeof w, "[DYNMAP] %s: number_of_mappings", tag);
        ck(w, static_cast<unsigned long>(p.nmappings),
           static_cast<unsigned long>(n));
        long off = std::labs(static_cast<long>(p.rec.size()) - n);
        for (size_t i = 0; i < p.rec.size() && static_cast<long>(i) < n; i++) {
            const uint16_t c = static_cast<uint16_t>(i);
            const std::array<uint16_t, 4> want = {stream, c, c, 0};
            if (p.rec[i] != want) off++;
        }
        snprintf(w, sizeof w, "[DYNMAP] %s: records off the identity", tag);
        ck(w, static_cast<unsigned long>(off), 0);
        identity_pages++;
    }

    //! THE MEDIA PATH'S COPY: the two crossbar RAMs through the CSR readback
    //! (0x904 selects, 0x910 snaps, 0x914 reads). On this shape the input
    //! port's cluster c projects onto physical render key 2 + c (the TDM8
    //! lane; keys 0 and 1 are the I2S pair), holding {en, AVB source, stream
    //! 0, channel c}. Output stream channel c is capture key c, holding TDM
    //! capture slot c: {en, half c&1, source 2 TDM, pair c>>1}, the TDM8
    //! front end's pair convention (pair k carries slots 2k and 2k+1).
    uint32_t dynmap_ram_rd(uint32_t sel) {
        axi_write(0x904, sel);
        axi_write(0x910, 1);
        for (int g = 0; g < 256; g++)
            if ((axi_read(0x910) & 1) == 0) break;
        return axi_read(0x914);
    }

    static uint32_t dynmap_slot_word(uint32_t c) {
        return 0x1000u | ((c & 1u) << 11) | 0x200u | (c >> 1);
    }

    void grade_the_crossbar_rams(const char* tag, long in_n, long out_n) {
        long render_off = 0;
        long capture_off = 0;
        for (uint32_t c = 0; c < 8; c++) {
            const uint32_t r = dynmap_ram_rd(2 + c) & 0xFFu;
            const uint32_t want_r = (static_cast<long>(c) < in_n) ? (0x80u | c) : 0u;
            if (r != want_r) render_off++;
            const uint32_t k = dynmap_ram_rd(0x100u | c) & 0x1FFFu;
            const uint32_t want_k = (static_cast<long>(c) < out_n)
                ? dynmap_slot_word(c) : 0u;
            if (k != want_k) capture_off++;
        }
        char w[160];
        snprintf(w, sizeof w, "[DYNMAP] %s: render RAM keys 2..9 hold the input "
                 "map", tag);
        ck(w, static_cast<unsigned long>(render_off), 0);
        snprintf(w, sizeof w, "[DYNMAP] %s: capture RAM keys 0..7 hold the "
                 "output map", tag);
        ck(w, static_cast<unsigned long>(capture_off), 0);
    }

    //! One SET_STREAM_FORMAT on STREAM_INPUT 0 to `ch` channels of `base`,
    //! with the status Milan 5.4.2.7 owes and the format it must leave
    void dynmap_set_input_channels(uint64_t base, long ch, long status,
                                   const char* tag) {
        uint64_t before = 0;
        current_channels(0x0005, 0, &before);
        const uint64_t want = (base & ~(0x3FFull << 22))
                            | (static_cast<uint64_t>(ch) << 22);
        const std::vector<uint8_t> r =
            aecp_xact(0x0008, dynmap_sq++, sf_pl(0x0005, 0, want));
        char w[160];
        snprintf(w, sizeof w, "[DYNMAP] %s: SET_STREAM_FORMAT %s", tag,
                 status == 0 ? "SUCCESS" : "BAD_ARGUMENTS (Milan 5.4.2.7)");
        ck(w, static_cast<unsigned long>(aecp_status(r)),
           static_cast<unsigned long>(status));
        uint64_t now = 0;
        current_channels(0x0005, 0, &now);
        snprintf(w, sizeof w, "[DYNMAP] %s: GET_STREAM_FORMAT reads the %s format",
                 tag, status == 0 ? "new" : "unchanged");
        ck(w, static_cast<unsigned long>(now == (status == 0 ? want : before)), 1);
        printf("  [i]    %s: STREAM_INPUT 0 format %016llx\n", tag,
               static_cast<unsigned long long>(now));
    }

    //! ADD (0x002C, 1722.1-2021 7.4.45) or REMOVE (0x002D, 7.4.46) of the
    //! #658 power-on map's own records {stream, c, c, 0}, c in [first, last],
    //! on Stream Port `ty` index `port`; the answer's status
    long identity_edit(uint16_t cmd, uint16_t ty, uint16_t port,
                       uint16_t stream, unsigned first, unsigned last) {
        std::vector<uint8_t> pl = {
            static_cast<uint8_t>(ty >> 8), static_cast<uint8_t>(ty),
            static_cast<uint8_t>(port >> 8), static_cast<uint8_t>(port),
            0x00, static_cast<uint8_t>(last - first + 1), 0x00, 0x00};
        for (unsigned c = first; c <= last; c++) {
            const uint8_t row[8] = {
                static_cast<uint8_t>(stream >> 8), static_cast<uint8_t>(stream),
                0, static_cast<uint8_t>(c), 0, static_cast<uint8_t>(c), 0, 0};
            pl.insert(pl.end(), row, row + 8);
        }
        return aecp_status(aecp_xact(cmd, dynmap_sq++, pl));
    }

    //! one port's page against the power-on map {stream, c, c, 0}, c < n:
    //! the number of records that are not it (0 when the page IS the map)
    long power_on_page_off(uint16_t ty, uint16_t port, uint16_t stream, long n) {
        const AmapPage p = get_audio_map_page0(ty, port);
        if (p.status != 0) return -1;
        long off = std::labs(static_cast<long>(p.rec.size()) - n)
                 + std::labs(p.nmappings - n);
        for (size_t i = 0; i < p.rec.size() && static_cast<long>(i) < n; i++) {
            const uint16_t c = static_cast<uint16_t>(i);
            const std::array<uint16_t, 4> want = {stream, c, c, 0};
            if (p.rec[i] != want) off++;
        }
        return off;
    }

    void dynmap_power_on_and_adaptation_section() {
        printf("-- [DYNMAP] #658: the power-on maps, a format change under "
               "Milan 5.4.2.7, and a restored format --\n");
        uint64_t fin = 0;
        uint64_t fout = 0;
        const long in_ch = current_channels(0x0005, 0, &fin);
        const long out_ch = current_channels(0x0006, 0, &fout);
        const long in_cl = port_clusters(0x000E, 0);
        const long out_cl = port_clusters(0x000F, 0);
        printf("  [i]    STREAM_INPUT 0 %016llx (%ld ch), STREAM_OUTPUT 0 "
               "%016llx (%ld ch); clusters SPI 0 %ld, SPO 0 %ld\n",
               static_cast<unsigned long long>(fin), in_ch,
               static_cast<unsigned long long>(fout), out_ch, in_cl, out_cl);
        //! the scenario's precondition and the image's own geometry, so a
        //! missing descriptor or format cannot make an expectation of zero
        ck("[DYNMAP] the reset input format is 8 channels",
           static_cast<unsigned long>(in_ch), 8);
        ck("[DYNMAP] the image declares both ports' clusters",
           static_cast<unsigned long>(in_cl > 0 && out_cl > 0 && out_ch > 0), 1);
        const long in_n = std::min(in_ch, in_cl);
        const long out_n = std::min(out_ch, out_cl);
        grade_identity_page("power-on SPI 0", 0x000E, 0, in_n);
        grade_identity_page("power-on SPO 0", 0x000F, 0, out_n);
        grade_the_crossbar_rams("power-on", in_n, out_n);

        //! Milan 5.4.2.7: channels 4..7 are mapped, so 8 -> 4 is refused and
        //! nothing moves
        dynmap_set_input_channels(fin, 4, 7, "8->4 while 4..7 are mapped");
        grade_identity_page("refused 8->4 SPI 0", 0x000E, 0, in_n);
        grade_identity_page("refused 8->4 SPO 0", 0x000F, 0, out_n);
        //! ...so the controller removes them first
        ck("[DYNMAP] REMOVE_AUDIO_MAPPINGS of channels 4..7 SUCCESS",
           static_cast<unsigned long>(identity_edit(0x002D, 0x000E, 0, 0, 4, 7)), 0);
        grade_identity_page("after REMOVE 4..7 SPI 0", 0x000E, 0, 4);
        grade_the_crossbar_rams("after REMOVE 4..7", 4, out_n);
        dynmap_set_input_channels(fin, 4, 0, "8->4");
        grade_identity_page("8->4 SPI 0", 0x000E, 0, 4);
        grade_identity_page("8->4 SPO 0", 0x000F, 0, out_n);
        //! ...and widening adds nothing back
        dynmap_set_input_channels(fin, 8, 0, "4->8");
        grade_identity_page("4->8 SPI 0", 0x000E, 0, 4);
        grade_identity_page("4->8 SPO 0", 0x000F, 0, out_n);
        grade_the_crossbar_rams("4->8", 4, out_n);

        dynmap_restored_format_section(fin, fout, in_n, out_n);
        #ifdef DYNMAP_DEFAULT_TB
        //! the boot writer's sweep walks the larger key space: the input
        //! store keys one word per cluster of the dynamic input port, the
        //! output store one per stream channel, 8 per STREAM_OUTPUT
        dynmap_boot_window_guards_section(fin, fout, in_n, out_n,
                                          std::max(in_cl, 8L));
        #endif
        //! every page above and below ran: a GET that never answered would
        //! otherwise leave its identity checks unrun rather than failed
        ck("[DYNMAP] every identity page ran (vacuity guard)",
           static_cast<unsigned long>(identity_pages), 12);
    }

    //! THE OUTPUT CLIP AND THE ROLL-BACK TARGET, in the boot window of a
    //! fresh boot (AECP still held, the restore not started). No command
    //! reaches the output clip: the format verdict admits only the declared
    //! channel count on a Stream Output, so a narrower output format can be
    //! neither set nor restored. So the processor's published row is staged
    //! directly (dynmap_probes.vlt). At 4 channels the capture RAM must drop
    //! output channels 4..7. Once the row is invalid again, which is what a
    //! D3 roll-back leaves, the whole image must come back: the window holds
    //! the clipped default, not whatever it once clipped.
    void dynmap_stage_an_output_row_in_the_window(uint64_t fout, long in_n,
                                                  long out_n) {
        auto& row = dut->rootp->milan_datapath__DOT__g_af_pp__DOT__pp_shadow__DOT__u_pp__DOT__u_aecp__DOT__u_dyn__DOT__fmtout_r;
        auto& valid = dut->rootp->milan_datapath__DOT__g_af_pp__DOT__pp_shadow__DOT__u_pp__DOT__u_aecp__DOT__u_dyn__DOT__fmtout_v_r;
        row[0] = (fout & ~(0x3FFull << 22)) | (4ull << 22);
        valid = static_cast<uint8_t>(valid | 1u);
        for (int c = 0; c < 64; c++) step();
        grade_the_crossbar_rams("window, output row staged at 4 ch", in_n, 4);
        valid = static_cast<uint8_t>(valid & ~1u);
        for (int c = 0; c < 64; c++) step();
        grade_the_crossbar_rams("window, output row invalid again", in_n, out_n);
    }

    //! THE RESTORE (ruling item 3): a saved 4-channel input format and a
    //! fresh boot. The restore applies the format before AECP is released
    //! and the power-on map is clipped to it by then, so the first commands
    //! a controller can send read 4 channels and 4 identity mappings, the
    //! output map untouched. Widening to 8 is then allowed, because no
    //! mapping is orphaned; it adds nothing.
    void dynmap_restored_format_section(uint64_t fin, uint64_t fout, long in_n,
                                        long out_n) {
        constexpr uint32_t kFail = 1u << 3;
        constexpr uint32_t kBlank = 1u << 7;
        const uint64_t saved = (fin & ~(0x3FFull << 22)) | (4ull << 22);
        char rec[40];
        snprintf(rec, sizeof rec, "0x30=%016llx",
                 static_cast<unsigned long long>(saved));
        bring_the_datapath_out_of_reset();
        axi_write(A_ADP_EIDHI, 0x020000FF);
        axi_write(A_ADP_EIDLO, 0xFE000001);
        dynmap_stage_an_output_row_in_the_window(fout, in_n, out_n);
        std::string why;
        const bool loaded = load_the_saved_state_window(AEMI_CFG_C, {rec}, &why);
        ck("[DYNMAP] restore: the saved-state window holds a 4 ch input format",
           static_cast<unsigned long>(loaded), 1);
        if (!loaded) {
            printf("  [i]    %s\n", why.c_str());
            return;
        }
        start_the_boot_restore_walk();
        const uint32_t st = axi_read(A_PP_STAT);
        ck("[DYNMAP] restore: the walk applied a record (fail 0, blank 0)",
           st & (kFail | kBlank), 0);
        uint64_t now = 0;
        const long ch = current_channels(0x0005, 0, &now);
        printf("  [i]    restored STREAM_INPUT 0 format %016llx (%ld ch)\n",
               static_cast<unsigned long long>(now), ch);
        ck("[DYNMAP] restore: GET_STREAM_FORMAT reads the saved 4 ch format",
           static_cast<unsigned long>(now == saved), 1);
        grade_identity_page("restored SPI 0", 0x000E, 0, 4);
        grade_identity_page("restored SPO 0", 0x000F, 0, out_n);
        grade_the_crossbar_rams("restored", 4, out_n);
        dynmap_set_input_channels(fin, 8, 0, "restored 4->8");
        grade_identity_page("restored 4->8 SPI 0", 0x000E, 0, 4);
    }

    //! the guard arms reach state only dynmap_probes.vlt opens, and they
    //! read the stores at the shipping shape's widths: the dynmap leg, and
    //! the drain leg, which takes the same probes on the same shape
    #if defined(DYNMAP_DEFAULT_TB) || defined(MAPREC_DRAIN_TB)
    // ==================================================================
    //  THE BOOT WINDOW'S GUARD ARMS (#658 review R490-1 F1). Four arms keep
    //  the stores and the crossbar RAMs one map across the window's end:
    //  the CSR writer's hold, the CLOSED terminal, the sweep after the
    //  terminal with its drain clock, and the edit face's wait. None of them
    //  moves a GET or a RAM word in the scenario above. Its terminal is
    //  COMPLETE, no CSR write comes near it, and AECP's first edit arrives
    //  long after the sweep. So each arm is staged on the clock it guards:
    //
    //   - THE CSR HOLD AND CLOSED. A CSR map write commits on each clock
    //     from inside the window to past the sweep, against a restore ended
    //     CLOSED on a chosen clock (dynmap_probes.vlt). Each write lands in
    //     the store and the RAM or in neither. Every write refused until one
    //     sweep after the terminal (REGISTER_MAP.md, CHMAP), and every later
    //     one lands.
    //   - THE SWEEP. A D3 roll-back invalidates both format rows on the
    //     clock CLOSED ends the window, so only the sweep after the terminal
    //     can carry the store's last value into the RAMs.
    //   - THE EDIT FACE'S WAIT. An output ADD meets a post-terminal sweep
    //     held open, as a longer key space or a restore that edits would
    //     make it. It is answered only once the sweep has ended, and the
    //     capture RAM keeps the word it committed.
    // ==================================================================
    static constexpr uint16_t kChmapCtrl = 0x900;
    static constexpr uint16_t kChmapSel = 0x904;
    static constexpr uint16_t kChmapWord = 0x908;

    //! the D3 writer's CLOSED flag: from the next clock on the restore has
    //! ended CLOSED, as an unprovable image or a failed roll-back ends it
    void dynmap_close_the_restore() {
        dut->rootp->milan_datapath__DOT__g_af_pp__DOT__pp_shadow__DOT__u_pp__DOT__u_aecp__DOT__u_d3__DOT__closed_r = 1;
    }

    //! One CSR map write of `word` at CHMAP_SEL `sel` in a fresh boot, whose
    //! window has run a few laps. CLOSED is set ahead of clock `close_at` of
    //! a fixed run in which the AXI write starts at clock 32. Returns the
    //! clock that takes the write's one-cycle commit, counted on the same
    //! run, or -1 when none came.
    long dynmap_csr_write_in_a_run(uint32_t sel, uint32_t word, int close_at) {
        constexpr int kAxiAt = 32;
        constexpr int kRun = 96;
        bring_the_datapath_out_of_reset();
        for (int c = 0; c < 64; c++) step();
        axi_write(kChmapCtrl, 1);
        axi_write(kChmapSel, sel);
        long commit = -1;
        for (int n = 0; n < kRun; n++) {
            if (n == close_at) dynmap_close_the_restore();
            if (n == kAxiAt) {
                dut->s_axi_awaddr = kChmapWord; dut->s_axi_awvalid = 1;
                dut->s_axi_wdata = word;  dut->s_axi_wvalid = 1;
                dut->s_axi_wstrb = 0xF;   dut->s_axi_bready = 1;
            }
            dut->eval();
            const bool acc = dut->s_axi_awvalid && dut->s_axi_awready
                          && dut->s_axi_wready;
            step();
            if (acc) { dut->s_axi_awvalid = 0; dut->s_axi_wvalid = 0; }
            //! a commit seen after clock n is taken by clock n + 1
            if (dut->rootp->milan_datapath__DOT__cfg_chmap_wr_en) commit = n + 1;
        }
        dut->s_axi_bready = 0;
        return commit;
    }

    //! The store's word at input key `k` ({en, AVB, stream, channel}), and
    //! at output key `k` its owner flag over its cluster
    uint32_t dynmap_in_store(uint32_t k) {
        return static_cast<uint32_t>(
            (dut->rootp->milan_datapath__DOT__amap_in_store_r >> (8 * k)) & 0xFFu);
    }
    uint32_t dynmap_out_store(uint32_t k) {
        const uint32_t v = (dut->rootp->milan_datapath__DOT__amap_out_owner_v_r >> k) & 1u;
        const uint32_t w = dut->rootp->milan_datapath__DOT__amap_out_cluster_r[(16 * k) / 32];
        return (v << 16) | ((w >> ((16 * k) % 32)) & 0xFFFFu);
    }

    //! One side's CSR hold across a CLOSED terminal. Key `key` holds its
    //! power-on word in the store (`boot_store`) and the RAM (`boot_ram`);
    //! the CSR write of `word` would make them `csr_store` and `csr_ram`.
    //! Every commit is placed at offset d from the first clock that sees
    //! CLOSED, d from inside the window to past the sweep.
    void dynmap_csr_hold_across_closed(const char* side, bool capture,
                                       uint32_t key, uint32_t word,
                                       uint32_t boot_store, uint32_t boot_ram,
                                       uint32_t csr_store, uint32_t csr_ram,
                                       long sweep) {
        const uint32_t sel = (capture ? 0x100u : 0u) | key;
        const uint32_t ram_sel = capture ? (0x100u | key) : (2u + key);
        const uint32_t ram_mask = capture ? 0x1FFFu : 0xFFu;
        //! the commit's clock in a run with no CLOSED in it
        const long at = dynmap_csr_write_in_a_run(sel, word, 1 << 20);
        long split = 0;
        long early = 0;
        long late = 0;
        long first = 1L << 20;
        long last = -(1L << 20);
        long seen = 0;
        for (long d = -2; d <= sweep + 4; d++) {
            const int close_at = static_cast<int>(at - d);
            if (close_at < 0) continue;     //! a run cannot close before it starts
            const long commit = dynmap_csr_write_in_a_run(sel, word, close_at);
            if (commit < 0) continue;
            const long off = commit - close_at;
            seen++;
            first = std::min(first, off);
            last = std::max(last, off);
            const uint32_t st = capture ? dynmap_out_store(key) : dynmap_in_store(key);
            const uint32_t ram = dynmap_ram_rd(ram_sel) & ram_mask;
            const bool refused = (st == boot_store) && (ram == boot_ram);
            const bool landed = (st == csr_store) && (ram == csr_ram);
            printf("  [i]    %s: CSR commit at CLOSED%+ld: store 0x%05x, RAM 0x%04x (%s)\n",
                   side, off, st, ram,
                   refused ? "refused" : landed ? "landed" : "SPLIT");
            if (!refused && !landed) split++;
            if (off <= sweep + 1 && !refused) early++;
            if (off >= sweep + 2 && !landed) late++;
        }
        char w[160];
        snprintf(w, sizeof w, "[DYNMAP] %s: the CSR commits ran from the window to past "
                 "the sweep (vacuity guard)", side);
        ck(w, static_cast<unsigned long>(seen == sweep + 7 && first == -2
                                         && last == sweep + 4), 1);
        snprintf(w, sizeof w, "[DYNMAP] %s: no CSR write splits the store from the RAM",
                 side);
        ck(w, static_cast<unsigned long>(split), 0);
        snprintf(w, sizeof w, "[DYNMAP] %s: CSR refused in the window and for one sweep "
                 "after CLOSED", side);
        ck(w, static_cast<unsigned long>(early), 0);
        snprintf(w, sizeof w, "[DYNMAP] %s: CSR lands in both once the sweep after "
                 "CLOSED has ended", side);
        ck(w, static_cast<unsigned long>(late), 0);
    }

    //! A D3 roll-back resets the dynamic-state store, which invalidates every
    //! format row, and a failed re-LOCATE ends the restore CLOSED. Both rows
    //! hold 4 channels in the window first, so keys 4..7 are empty in both
    //! RAMs. Then both rows are invalidated on the clock CLOSED ends the
    //! window: the stores take the whole image on the window's last clock,
    //! and only the sweep after the terminal can write it into the RAMs.
    void dynmap_roll_back_to_closed(uint64_t fin, uint64_t fout, long in_n,
                                    long out_n) {
        auto& in_row = dut->rootp->milan_datapath__DOT__g_af_pp__DOT__pp_shadow__DOT__u_pp__DOT__u_aecp__DOT__u_dyn__DOT__fmtin_r;
        auto& in_valid = dut->rootp->milan_datapath__DOT__g_af_pp__DOT__pp_shadow__DOT__u_pp__DOT__u_aecp__DOT__u_dyn__DOT__fmtin_v_r;
        auto& out_row = dut->rootp->milan_datapath__DOT__g_af_pp__DOT__pp_shadow__DOT__u_pp__DOT__u_aecp__DOT__u_dyn__DOT__fmtout_r;
        auto& out_valid = dut->rootp->milan_datapath__DOT__g_af_pp__DOT__pp_shadow__DOT__u_pp__DOT__u_aecp__DOT__u_dyn__DOT__fmtout_v_r;
        bring_the_datapath_out_of_reset();
        in_row[0] = (fin & ~(0x3FFull << 22)) | (4ull << 22);
        out_row[0] = (fout & ~(0x3FFull << 22)) | (4ull << 22);
        in_valid = static_cast<uint8_t>(in_valid | 1u);
        out_valid = static_cast<uint8_t>(out_valid | 1u);
        for (int c = 0; c < 64; c++) step();
        grade_the_crossbar_rams("window, both rows staged at 4 ch", 4, 4);
        in_valid = static_cast<uint8_t>(in_valid & ~1u);
        out_valid = static_cast<uint8_t>(out_valid & ~1u);
        dynmap_close_the_restore();
        for (int c = 0; c < 64; c++) step();
        long store_off = 0;
        for (uint32_t c = 0; c < 8; c++) {
            if (dynmap_in_store(c) != ((static_cast<long>(c) < in_n) ? (0x80u | c) : 0u))
                store_off++;
            if (dynmap_out_store(c) != ((static_cast<long>(c) < out_n) ? (0x10000u | c) : 0u))
                store_off++;
        }
        ck("[DYNMAP] CLOSED on the roll-back's clock: both stores hold the whole image",
           static_cast<unsigned long>(store_off), 0);
        grade_the_crossbar_rams("CLOSED on the roll-back's clock", in_n, out_n);
    }

    //! An output ADD meeting the sweep after the terminal. After a COMPLETE
    //! restore, stream channels n-2 and n-1 are removed, and stream channel
    //! n-1 is ADDed back on cluster n-2. The sweep is held open from the
    //! frame's arrival for kHeld clocks, well inside the processor's 4096
    //! clock bound on a held edit phase. The edit must wait for the sweep,
    //! and the sweep must not overwrite the word the edit commits: the boot
    //! writer writes the power-on word of every owned key.
    void dynmap_edit_meets_the_sweep(long out_n) {
        constexpr int kHeld = 1000;
        auto& last = dut->rootp->milan_datapath__DOT__amap_boot_last_r;
        bring_the_datapath_out_of_reset();
        axi_write(A_ADP_EIDHI, 0x020000FF);
        axi_write(A_ADP_EIDLO, 0xFE000001);
        start_the_boot_restore_walk();
        const uint16_t moved = static_cast<uint16_t>(out_n - 1);
        const uint16_t onto = static_cast<uint16_t>(out_n - 2);
        ck("[DYNMAP] edit meets the sweep: REMOVE of the top two output channels SUCCESS",
           static_cast<unsigned long>(identity_edit(0x002D, 0x000F, 0, 0, onto, moved)), 0);
        const std::vector<uint8_t> pl = {
            0x00, 0x0F, 0x00, 0x00, 0x00, 0x01, 0x00, 0x00,
            0x00, 0x00, 0x00, static_cast<uint8_t>(moved),
            0x00, static_cast<uint8_t>(onto), 0x00, 0x00};
        const std::vector<uint8_t> f = aecp_request(0x002C, dynmap_sq++, pl);
        last = 1;
        inject(f.data(), f.size(), 40);
        long answered = -1;
        const std::vector<uint8_t> r = await_aecp(200000, [&](int c) {
            if (c < kHeld) last = 1;
            answered = c;
        });
        printf("  [i]    edit meets the sweep: ADD answered %ld clocks into the wait, "
               "the sweep held for %d\n", answered, kHeld);
        ck("[DYNMAP] edit meets the sweep: ADD of the moved channel SUCCESS",
           static_cast<unsigned long>(aecp_status(r)), 0);
        ck("[DYNMAP] edit meets the sweep: the ADD is answered only after the sweep ends",
           static_cast<unsigned long>(answered >= kHeld), 1);
        for (int c = 0; c < 64; c++) step();
        const AmapPage p = get_audio_map_page0(0x000F, 0);
        std::vector<std::array<uint16_t, 4> > want;
        for (uint16_t c = 0; c < onto; c++) want.push_back({0, c, c, 0});
        want.push_back({0, moved, onto, 0});
        ck("[DYNMAP] edit meets the sweep: GET reads the moved channel on its new cluster",
           static_cast<unsigned long>(p.status == 0 && p.rec == want), 1);
        ck("[DYNMAP] edit meets the sweep: the capture RAM keeps the ADD's word",
           dynmap_ram_rd(0x100u | moved) & 0x1FFFu, dynmap_slot_word(onto));
        ck("[DYNMAP] edit meets the sweep: the removed channel's capture key stays empty",
           dynmap_ram_rd(0x100u | onto) & 0x1FFFu, 0);
    }

    void dynmap_boot_window_guards_section(uint64_t fin, uint64_t fout,
                                           long in_n, long out_n, long sweep) {
        //! input key n-1 moved to stream channel 3, {en, AVB, stream 0, ch 3}
        const uint32_t ik = static_cast<uint32_t>(in_n - 1);
        dynmap_csr_hold_across_closed("CSR hold, input", false, ik, 0x8003,
                                      0x80u | ik, 0x80u | ik, 0x83, 0x83, sweep);
        //! output key n-1 moved to TDM capture slot n-2: the CSR word carries
        //! {en, source, half, pair} as {[15], [14:12], [8], [7:0]}
        const uint32_t ok = static_cast<uint32_t>(out_n - 1);
        const uint32_t slot = dynmap_slot_word(ok - 1);
        const uint32_t word = (((slot >> 12) & 1u) << 15) | (((slot >> 8) & 7u) << 12)
                            | (((slot >> 11) & 1u) << 8) | (slot & 0xFFu);
        dynmap_csr_hold_across_closed("CSR hold, output", true, ok, word,
                                      0x10000u | ok, dynmap_slot_word(ok),
                                      0x10000u | (ok - 1), slot, sweep);
        dynmap_roll_back_to_closed(fin, fout, in_n, out_n);
        dynmap_edit_meets_the_sweep(out_n);
    }

    //! #762 ON THE SHIPPING GEOMETRY. [762-DP] runs in every broad leg, and
    //! none of them elaborates the AX7101 1x1 TDM8 shape this leg builds.
    //! There N_STREAMS is 1, so the CRF Media Clock Input is ACMP sink 1 and
    //! a stopped_i fed acmpl_stopped_v_w[N_STREAMS:1] reads the CRF sink's
    //! level, where the broad legs read another AAF input's. So the case runs
    //! here too, on a fresh boot after the [DYNMAP] arms: the elaborated
    //! parameters first (dynmap_probes.vlt opens them), then the TRAP-1 bind,
    //! the 5.3.8.7 discard and [762-DP], unchanged.
    void stopped_input_law_on_the_shipping_geometry() {
        using R = Vmilan_datapath___024root;
        printf("-- [762-DP] the AX7101 1x1 TDM8 geometry: a stopped AAF "
               "Stream Input counts no STREAM_INTERRUPTED --\n");
        printf("  [i]    elaborated: N_STREAMS %u ADP_TALKER_SRC_C %u "
               "ADP_LISTENER_SINK_C %u CRF_SNK_IDX_C %u MILAN_CLK_FREQ_HZ %u "
               "GPTP_PLANE_EN_P %u\n",
               R::milan_datapath__DOT__N_STREAMS, R::milan_datapath__DOT__ADP_TALKER_SRC_C,
               R::milan_datapath__DOT__ADP_LISTENER_SINK_C,
               R::milan_datapath__DOT__CRF_SNK_IDX_C,
               R::milan_datapath__DOT__MILAN_CLK_FREQ_HZ,
               static_cast<unsigned>(R::milan_datapath__DOT__GPTP_PLANE_EN_P));
        printf("  [i]    elaborated: TALKER_WIRE_CHANS_P %u AUDIO_IF_SLOTS_P %u "
               "AUDIO_IF_MASTER_P %u AUDIO_IF_RENDER_SLOTS_P %u "
               "AUDIO_IF_I2S_PAIR_P %u AUDIO_IF_WORD_BITS_P %u AUDIO_IF_FS_HZ_P %u "
               "AUDIO_IF_CLK_HZ_P %u LOOPBACK_P %u\n",
               R::milan_datapath__DOT__TALKER_WIRE_CHANS_P,
               R::milan_datapath__DOT__AUDIO_IF_SLOTS_P,
               R::milan_datapath__DOT__AUDIO_IF_MASTER_P,
               R::milan_datapath__DOT__AUDIO_IF_RENDER_SLOTS_P,
               R::milan_datapath__DOT__AUDIO_IF_I2S_PAIR_P,
               R::milan_datapath__DOT__AUDIO_IF_WORD_BITS_P,
               R::milan_datapath__DOT__AUDIO_IF_FS_HZ_P,
               R::milan_datapath__DOT__AUDIO_IF_CLK_HZ_P,
               R::milan_datapath__DOT__LOOPBACK_P);
        printf("  [i]    elaborated prunes: MCSERVO_P %u LTAP_P %u MAAP_P %u "
               "I2SPB_P %u RXFILT_P %u LPF_P %u DPROBES_P %u\n",
               R::milan_datapath__DOT__MCSERVO_P, R::milan_datapath__DOT__LTAP_P,
               R::milan_datapath__DOT__MAAP_P, R::milan_datapath__DOT__I2SPB_P,
               R::milan_datapath__DOT__RXFILT_P, R::milan_datapath__DOT__LPF_P,
               R::milan_datapath__DOT__DPROBES_P);
        ck("[762-DP] AX 1x1: one AAF Stream Input (N_STREAMS 1)",
           R::milan_datapath__DOT__N_STREAMS, 1);
        ck("[762-DP] AX 1x1: the CRF Media Clock Input is sink N_STREAMS, "
           "the entity's last",
           static_cast<unsigned long>(
               R::milan_datapath__DOT__CRF_SNK_IDX_C == R::milan_datapath__DOT__N_STREAMS
               && R::milan_datapath__DOT__ADP_LISTENER_SINK_C
                      == R::milan_datapath__DOT__N_STREAMS + 1), 1);
        bring_the_datapath_out_of_reset();
        axi_write(A_ADP_EIDHI, 0x020000FF);
        axi_write(A_ADP_EIDLO, 0xFE000001);
        start_the_boot_restore_walk();
        for (int c = 0; c < 400; c++) step();
        const unsigned long armed_pre = aprb_armed();
        bind_listener_zero_over_acmp_with_an_explicit_sid();
        grade_the_bound_alias_verdict(armed_pre);
        prove_a_stopped_stream_input_discards();
        prove_a_stopped_stream_input_counts_no_interruption();
    }

    #endif

    #if defined(DYNMAP_DEFAULT_TB) || defined(MAPREC_MP_TB) || defined(MAPREC_DRAIN_TB)
    // ==================================================================
    //  [MAPREC] #637: THE CHANNEL-MAP RECORDS ACROSS A PLANTED POWER CYCLE
    //  (Milan v1.2 5.3.9.1 and 5.3.10.1; D3 8.3, 8.6, 8.7 and 18.4). The
    //  parent writes records 0x60 + p and 0x70 + p from its own accepted
    //  edits and restores them after the D3 walk's terminal. The power cycle
    //  here resets the whole datapath with the window memory KEPT, then runs
    //  the firmware's load of that memory (re-base, RELOAD, publish) and the
    //  restore walk: the window stands in for the slot the firmware commits
    //  and copies back, whose commit and copy are nvm_cosim's subject. The
    //  oracle for every record the writer leaves is the repository's codec:
    //  gen_nvm_window.py frames the expected records, and the window must
    //  hold exactly those bytes, every other record erased. The dynmap leg
    //  runs the single-port half on the shipping 1x1 shape; the maprec8 and
    //  maprec4 legs (MAPREC_MP_TB) run the multi-port half on the 8x8
    //  shape's eight dynamic output ports and the 4x4 shape's four dynamic
    //  input ports.
    // ==================================================================
    using MapSet = std::vector<std::array<uint16_t, 4> >;
    using RecAt = std::map<uint32_t, std::pair<uint32_t, uint32_t> >;
    static constexpr uint32_t kPpPend = 1u << 11;
    static constexpr uint32_t kPpAlarm = 1u << 4;
    //! PP_STAT's restore verdicts (REGISTER_MAP 0x924), both restores composed
    static constexpr uint32_t kPpBusy = 1u << 1;
    static constexpr uint32_t kPpDone = 1u << 2;
    static constexpr uint32_t kPpFail = 1u << 3;
    static constexpr uint32_t kPpBlank = 1u << 7;
    static constexpr uint16_t kPpCtrl = 0x920;
    //! this leg's millisecond of the map writer (-GAMR_MS_CYC_P)
    static constexpr long kMapMs = AMR_MS_CYC_TB;
    //! this leg's map restore aggregate (-GAMR_RS_AGG_MS_P), a test value
    static constexpr long kMapAggMs = AMR_AGG_MS_TB;

    static MapSet identity_set(uint16_t n, uint16_t stream = 0) {
        MapSet s;
        for (uint16_t c = 0; c < n; c++) s.push_back({stream, c, c, 0});
        return s;
    }

    //! the payload of an ADD or REMOVE of `set` on Stream Port `ty` `port`
    static std::vector<uint8_t> maprec_edit_payload(uint16_t ty, const MapSet& set,
                                                    uint16_t port) {
        std::vector<uint8_t> pl = {
            static_cast<uint8_t>(ty >> 8), static_cast<uint8_t>(ty),
            static_cast<uint8_t>(port >> 8), static_cast<uint8_t>(port),
            0x00, static_cast<uint8_t>(set.size()), 0x00, 0x00};
        for (const std::array<uint16_t, 4>& m : set)
            for (uint16_t f : m) {
                pl.push_back(static_cast<uint8_t>(f >> 8));
                pl.push_back(static_cast<uint8_t>(f));
            }
        return pl;
    }

    //! ADD (0x002C) or REMOVE (0x002D) of `set` on Stream Port `ty` `port`
    long maprec_edit(uint16_t cmd, uint16_t ty, const MapSet& set, uint16_t port = 0) {
        return aecp_status(aecp_xact(cmd, dynmap_sq++, maprec_edit_payload(ty, set, port)));
    }

    //! "ID=HEX" for gen_nvm_window.py: the set's mappings in GET_AUDIO_MAP
    //! order, then UNUSED entries of eight 0xFF bytes up to `entries`
    static std::string map_record(uint32_t rid, const MapSet& set, size_t entries) {
        char b[16];
        snprintf(b, sizeof b, "0x%02x=", rid);
        std::string h = b;
        for (size_t e = 0; e < entries; e++)
            for (int f = 0; f < 4; f++) {
                if (e < set.size()) {
                    snprintf(b, sizeof b, "%04x", static_cast<unsigned>(set[e][f]));
                    h += b;
                } else {
                    h += "ffff";
                }
            }
        return h;
    }

    //! the record capacities, FASTCONNECT 4.2's rule read off the image this
    //! leg serves: an input port's clusters; a dynamic output port's
    //! max(clusters, STREAM_OUTPUT * 8)
    size_t maprec_in_entries(uint16_t port = 0) {
        return static_cast<size_t>(port_clusters(0x000E, port));
    }
    size_t maprec_out_entries(uint16_t port = 0) {
        long outputs = 0;
        while (desc_of(0x0006, static_cast<unsigned>(outputs)) != nullptr) outputs++;
        return static_cast<size_t>(std::max(port_clusters(0x000F, port), outputs * 8));
    }

    //! the window the codec frames for `records`, every other record erased
    bool maprec_codec_window(const std::vector<std::string>& records,
                             std::vector<uint8_t>* area, RecAt* at) {
        std::vector<std::pair<uint32_t, uint32_t> > tables;
        uint32_t len = 0;
        std::string why;
        const bool ok = frame_a_window(AEMI_CFG_C, records, area, &tables, &len, at, &why);
        if (!ok) printf("  [i]    %s\n", why.c_str());
        return ok && (len == nm_img_len) && (tables == nm_tables);
    }

    //! re-seal the record at area offset `off` after an edit of its header:
    //! its crc16 (CCITT-FALSE, FASTCONNECT 6.1) over the header without the
    //! crc field and the payload
    static void maprec_reseal(std::vector<uint8_t>* area, uint32_t off) {
        std::vector<uint8_t>& a = *area;
        const uint32_t plen = (static_cast<uint32_t>(a[off + 4]) << 8) | a[off + 5];
        uint16_t crc = 0xFFFF;
        for (uint32_t i = 0; i < 8 + plen; i++) {
            if (i == 6 || i == 7) continue;
            crc ^= static_cast<uint16_t>(a[off + i] << 8);
            for (int b = 0; b < 8; b++)
                crc = (crc & 0x8000) ? static_cast<uint16_t>((crc << 1) ^ 0x1021)
                                     : static_cast<uint16_t>(crc << 1);
        }
        a[off + 6] = static_cast<uint8_t>(crc >> 8);
        a[off + 7] = static_cast<uint8_t>(crc);
    }

    //! a field of a public vector, held in one machine word or in several
    static uint32_t vfield(uint64_t v, unsigned lsb, unsigned n) {
        return static_cast<uint32_t>((v >> lsb) & ((1ull << n) - 1));
    }
    template <std::size_t W>
    static uint32_t vfield(const VlWide<W>& v, unsigned lsb, unsigned n) {
        return (v[lsb / 32] >> (lsb % 32)) & static_cast<uint32_t>((1ull << n) - 1);
    }

    //! clock until the window holds `want` and PP_STAT's pend has fallen;
    //! the cycles that took, or -1 at `budget`
    long maprec_wait_for_the_window(const std::vector<uint8_t>& want, long budget) {
        for (long c = 0; c < budget; c += 1000) {
            for (int i = 0; i < 1000; i++) step();
            if (nmem == want && !(axi_read(A_PP_STAT) & kPpPend)) return c + 1000;
        }
        for (size_t i = 0; i < nmem.size() && i < want.size(); i++)
            if (nmem[i] != want[i]) {
                printf("  [i]    the window differs from the codec's first at area "
                       "byte %zu: %02x, want %02x\n", i, nmem[i], want[i]);
                break;
            }
        return -1;
    }

    //! the reset half of a power cycle: the datapath reset, the window
    //! memory's bytes KEPT and its bus state dropped (nmem_edge: a burst or a
    //! write the last boot left owed is gone with the power), then the
    //! firmware's load
    void maprec_cut_the_power() {
        bring_the_datapath_out_of_reset();
        axi_write(A_ADP_EIDHI, 0x020000FF);
        axi_write(A_ADP_EIDLO, 0xFE000001);
        load_the_window_in_memory();
    }

    //! THE PLANTED POWER CYCLE: a reset of the whole datapath with the window
    //! memory kept, the firmware's load of that memory, and the walk. The D3
    //! walk's roll-back terminal is planted (dynmap_probes.vlt) when
    //! `d3_rolled_back`; nothing else is touched. Returns the clocks from the
    //! combined restore_done to the end of the map restore, or -1. On the
    //! first clock the map restore holds, PP_STAT is read once into
    //! maprec_mid_stat (left 0 when the hold ended during that read).
    long maprec_go_to_end = -1;   //! the last power cycle's PP_CTRL[1] to map-restore end
    uint32_t maprec_mid_stat = 0;
    //! the edit face was the walk's (amr_own_r) on some clock since the last
    //! reset released, sampled by step() and cleared at that release
    bool maprec_walk_owned = false;
    long maprec_power_cycle(const char* tag, bool d3_rolled_back) {
        maprec_cut_the_power();
        if (d3_rolled_back)
            dut->rootp->milan_datapath__DOT__g_af_pp__DOT__pp_shadow__DOT__u_pp__DOT__u_aecp__DOT__u_d3__DOT__rb_r = 1;
        axi_write(kPpCtrl, axi_read(kPpCtrl) | 0x2u);
        const long t_go = nm_cycle;
        long t_done = -1;
        long t_end = -1;
        bool mid_read = false;
        maprec_mid_stat = 0;
        while (nm_cycle - t_go < 6000000 && t_end < 0) {
            step();
            if (t_done < 0 && dut->rootp->milan_datapath__DOT__pp_restore_done_w) t_done = nm_cycle;
            if (t_done >= 0 && !mid_read && dut->rootp->milan_datapath__DOT__amr_rs_hold_r) {
                mid_read = true;
                const uint32_t s = axi_read(A_PP_STAT);
                if (dut->rootp->milan_datapath__DOT__amr_rs_hold_r) maprec_mid_stat = s;
            }
            if (t_done >= 0 && !dut->rootp->milan_datapath__DOT__amr_rs_hold_r) t_end = nm_cycle;
        }
        char w[200];
        snprintf(w, sizeof w, "[MAPREC] %s: the restore reached its terminal and "
                 "the map restore ended", tag);
        ck(w, static_cast<unsigned long>(t_end >= 0), 1);
        for (int c = 0; c < 64; c++) step();
        maprec_go_to_end = (t_end >= 0) ? t_end - t_go : -1;
        printf("  [i]    %s: the map restore held the faces %ld clocks after "
               "restore_done, %ld after PP_CTRL[1]\n", tag,
               (t_end >= 0) ? t_end - t_done : -1, maprec_go_to_end);
        return (t_end >= 0) ? t_end - t_done : -1;
    }

    long maprec_pages = 0;
    void maprec_grade_page(const char* tag, uint16_t ty, const MapSet& want,
                           uint16_t port = 0) {
        const AmapPage p = get_audio_map_page0(ty, port);
        printf("  [i]    %s: status %ld, %ld mapping(s)", tag, p.status, p.nmappings);
        for (const std::array<uint16_t, 4>& m : p.rec)
            printf(" s%u.c%u->o%u.c%u", static_cast<unsigned>(m[0]),
                   static_cast<unsigned>(m[1]), static_cast<unsigned>(m[2]),
                   static_cast<unsigned>(m[3]));
        printf("\n");
        char w[200];
        snprintf(w, sizeof w, "[MAPREC] %s: GET_AUDIO_MAP SUCCESS", tag);
        ck(w, static_cast<unsigned long>(p.status), 0);
        snprintf(w, sizeof w, "[MAPREC] %s: number_of_mappings", tag);
        ck(w, static_cast<unsigned long>(p.nmappings),
           static_cast<unsigned long>(want.size()));
        snprintf(w, sizeof w, "[MAPREC] %s: the mappings are the expected list", tag);
        ck(w, static_cast<unsigned long>(p.rec == want), 1);
        maprec_pages++;
    }

    //! PP_STAT after a completed restore: done and not busy, and the
    //! composed fail and blank (D3 3 rule 7, 8.7)
    void maprec_grade_stat(const char* tag, bool fail, bool blank) {
        const uint32_t s = axi_read(A_PP_STAT);
        printf("  [i]    %s: PP_STAT %08x\n", tag, s);
        char w[200];
        snprintf(w, sizeof w, "[MAPREC] %s: PP_STAT done 1, busy 0", tag);
        ck(w, static_cast<unsigned long>((s & (kPpDone | kPpBusy)) == kPpDone), 1);
        snprintf(w, sizeof w, "[MAPREC] %s: PP_STAT fail %u", tag, fail ? 1u : 0u);
        ck(w, static_cast<unsigned long>((s & kPpFail) ? 1 : 0), fail ? 1u : 0u);
        snprintf(w, sizeof w, "[MAPREC] %s: PP_STAT blank %u", tag, blank ? 1u : 0u);
        ck(w, static_cast<unsigned long>((s & kPpBlank) ? 1 : 0), blank ? 1u : 0u);
    }

    //! a first boot over a window whose every record is erased; false when
    //! the window could not be loaded
    bool maprec_first_boot() {
        bring_the_datapath_out_of_reset();
        axi_write(A_ADP_EIDHI, 0x020000FF);
        axi_write(A_ADP_EIDLO, 0xFE000001);
        std::string why;
        const bool loaded = load_the_saved_state_window(AEMI_CFG_C, {}, &why);
        ck("[MAPREC] a first boot over an erased window", static_cast<unsigned long>(loaded), 1);
        if (!loaded) {
            printf("  [i]    %s\n", why.c_str());
            return false;
        }
        start_the_boot_restore_walk();
        for (int c = 0; c < 2000; c++) step();
        return true;
    }
    #endif

    #if defined(DYNMAP_DEFAULT_TB) || defined(MAPREC_DRAIN_TB)
    //! both crossbar RAMs against two lists: input cluster c's render key
    //! 2 + c holds {en, AVB, stream, channel}; output stream channel k's
    //! capture key k holds the TDM capture slot of its cluster
    void maprec_grade_rams(const char* tag, const MapSet& in, const MapSet& out) {
        uint32_t want_r[8] = {};
        uint32_t want_k[8] = {};
        for (const std::array<uint16_t, 4>& m : in)
            if (m[2] < 8) want_r[m[2]] = 0x80u | (m[0] << 3) | m[1];
        for (const std::array<uint16_t, 4>& m : out)
            if (m[0] == 0 && m[1] < 8) want_k[m[1]] = dynmap_slot_word(m[2]);
        long render_off = 0;
        long capture_off = 0;
        for (uint32_t c = 0; c < 8; c++) {
            if ((dynmap_ram_rd(2 + c) & 0xFFu) != want_r[c]) render_off++;
            if ((dynmap_ram_rd(0x100u | c) & 0x1FFFu) != want_k[c]) capture_off++;
        }
        char w[200];
        snprintf(w, sizeof w, "[MAPREC] %s: render RAM keys 2..9 hold the input list", tag);
        ck(w, static_cast<unsigned long>(render_off), 0);
        snprintf(w, sizeof w, "[MAPREC] %s: capture RAM keys 0..7 hold the output list", tag);
        ck(w, static_cast<unsigned long>(capture_off), 0);
    }

    void maprec_grade_both(const char* tag, const MapSet& in, const MapSet& out) {
        char t[160];
        snprintf(t, sizeof t, "%s: SPI 0", tag);
        maprec_grade_page(t, 0x000E, in);
        snprintf(t, sizeof t, "%s: SPO 0", tag);
        maprec_grade_page(t, 0x000F, out);
        maprec_grade_rams(tag, in, out);
    }

    //! one edit's record write, against the codec's framing of both lists
    void maprec_await_records(const char* tag, const MapSet& in, const MapSet& out,
                              std::vector<uint8_t>* area, RecAt* at) {
        const bool framed = maprec_codec_window(
            {map_record(0x60, in, maprec_in_entries()),
             map_record(0x70, out, maprec_out_entries())}, area, at);
        char w[200];
        snprintf(w, sizeof w, "[MAPREC] %s: the codec frames both records", tag);
        ck(w, static_cast<unsigned long>(framed), 1);
        const long took = maprec_wait_for_the_window(*area, 2000 * kMapMs);
        printf("  [i]    %s: the window held the codec's records %ld clocks after "
               "the change\n", tag, took);
        snprintf(w, sizeof w, "[MAPREC] %s: the window holds the codec's records "
                 "and the pend has fallen", tag);
        ck(w, static_cast<unsigned long>(took >= 0), 1);
        //! DR2a: the first-dirty window holds the write for 500 ms
        snprintf(w, sizeof w, "[MAPREC] %s: the write waited out the 500 ms "
                 "first-dirty window", tag);
        ck(w, static_cast<unsigned long>(took >= 500 * kMapMs), 1);
    }

    //! what the 1x1 cases share: the lists, the window the "saved" case's
    //! writer left and where the codec placed each record in it
    struct MaprecCtx {
        MapSet in_id = identity_set(8);
        MapSet out_id = identity_set(8);
        //! a non-empty list that is not the power-on map, in each direction,
        //! in GET_AUDIO_MAP order: inputs by cluster, outputs by stream channel
        MapSet in_saved = {{0, 6, 0, 0}, {0, 0, 3, 0}, {0, 1, 5, 0}};
        MapSet out_saved = {{0, 0, 7, 0}, {0, 4, 2, 0}};
        std::vector<uint8_t> area_saved;
        RecAt at;
        uint64_t fin = 0;
        uint32_t off60 = 0;
        uint32_t off70 = 0;
        uint32_t len60 = 0;
        uint32_t len70 = 0;
    };

    //! 1. THE EMPTY LIST, both directions (#763): every mapping removed
    void maprec_empty_section(const MaprecCtx& x) {
        const MapSet none;
        ck("[MAPREC] empty: REMOVE every SPI 0 mapping SUCCESS",
           static_cast<unsigned long>(maprec_edit(0x002D, 0x000E, x.in_id)), 0);
        ck("[MAPREC] empty: PP_STAT pend rises with the accepted change",
           (axi_read(A_PP_STAT) & kPpPend) ? 1u : 0u, 1);
        ck("[MAPREC] empty: REMOVE every SPO 0 mapping SUCCESS",
           static_cast<unsigned long>(maprec_edit(0x002D, 0x000F, x.out_id)), 0);
        std::vector<uint8_t> area_empty;
        RecAt at;
        maprec_await_records("empty", none, none, &area_empty, &at);
        maprec_power_cycle("empty", false);
        maprec_grade_both("empty, after the power cycle", none, none);
        //! two framed, crc-clean records came back: not a blank restore
        maprec_grade_stat("empty, after the power cycle", false, false);
    }

    //! 2. A NON-EMPTY, NON-DEFAULT LIST, both directions; false when the
    //! codec did not place both records
    bool maprec_saved_section(MaprecCtx& x) {
        ck("[MAPREC] saved: ADD the SPI 0 list SUCCESS",
           static_cast<unsigned long>(maprec_edit(0x002C, 0x000E, x.in_saved)), 0);
        ck("[MAPREC] saved: ADD the SPO 0 list SUCCESS",
           static_cast<unsigned long>(maprec_edit(0x002C, 0x000F, x.out_saved)), 0);
        maprec_await_records("saved", x.in_saved, x.out_saved, &x.area_saved, &x.at);
        if (x.at.count(0x60) == 0 || x.at.count(0x70) == 0) {
            ck("[MAPREC] the codec placed both map records", 0, 1);
            return false;
        }
        x.off60 = x.at[0x60].first;
        x.off70 = x.at[0x70].first;
        x.len60 = 8 + x.at[0x60].second;
        x.len70 = 8 + x.at[0x70].second;
        //! DR2b: the same ADD again changes no mapping, so it marks no record
        //! and writes nothing, however long the writer is given
        nm_watch_addr = NVM_AREA_BASE + x.off60;
        nm_watch_hits.clear();
        ck("[MAPREC] unchanged: the same SPI 0 ADD again SUCCESS",
           static_cast<unsigned long>(maprec_edit(0x002C, 0x000E, x.in_saved)), 0);
        for (long c = 0; c < 1500 * kMapMs; c += 1000)
            for (int i = 0; i < 1000; i++) step();
        ck("[MAPREC] unchanged: no record write follows an unchanged edit",
           static_cast<unsigned long>(nm_watch_hits.size()), 0);
        ck("[MAPREC] unchanged: pend stays clear",
           (axi_read(A_PP_STAT) & kPpPend) ? 1u : 0u, 0);
        nm_watch_hits.clear();
        const long held = maprec_power_cycle("saved", false);
        maprec_grade_both("saved, after the power cycle", x.in_saved, x.out_saved);
        //! the map restore's verdict is PP_STAT's (D3 8.7): until it ends the
        //! register reads busy and neither done nor blank, then a restore of
        //! two records that did not fail
        ck("[MAPREC] saved: PP_STAT reads busy, not done, not blank, while the map "
           "restore holds", static_cast<unsigned long>(
               maprec_mid_stat & (kPpBusy | kPpDone | kPpBlank)), kPpBusy);
        maprec_grade_stat("saved, after the power cycle", false, false);
        //! a restore write is never a change (D3 3.1): nothing the restore
        //! applied is written back, however long the writer is given
        for (long c = 0; c < 1500 * kMapMs; c += 1000)
            for (int i = 0; i < 1000; i++) step();
        ck("[MAPREC] saved: the restore itself writes no record",
           static_cast<unsigned long>(nm_watch_hits.size()), 0);
        ck("[MAPREC] saved: pend is clear after the restore",
           (axi_read(A_PP_STAT) & kPpPend) ? 1u : 0u, 0);
        nm_watch_addr = 0xFFFFFFFFu;
        //! the processor's gather watchdog (DESC_MEM_TMO_CYC_P, 4096 clocks)
        //! bounds a command held on the faces meanwhile
        ck("[MAPREC] saved: the map restore holds the faces under the AECP "
           "gather watchdog", static_cast<unsigned long>(held >= 0 && held < 4096), 1);
        return true;
    }

    //! 3. THE TORN-RECORD CONTROL and 4. THE ROLL-BACKS
    void maprec_torn_and_roll_back_section(const MaprecCtx& x) {
        //! one payload byte of the input record changed under its crc16. The
        //! cluster of its first mapping moves from 0 to 4, a list the ADD
        //! rule would take: only the crc can refuse it. The input keeps its
        //! reset set; the output record is whole and comes back
        nmem = x.area_saved;
        nmem[x.off60 + 8 + 5] = 0x04;
        maprec_power_cycle("torn input record", false);
        maprec_grade_both("torn input record", x.in_id, x.out_saved);
        maprec_grade_stat("torn input record", false, false);
        //! the output record's payload lanes answer a read error, after the
        //! input record was applied. Every map goes back to its reset set (D3
        //! 8.6: no partial restore survives), and PP_STAT says the restore
        //! failed. Only lanes wholly inside the record past its header's first
        //! lane are touched, so the D3 walk's own records read clean and its
        //! terminal stays COMPLETE
        nmem = x.area_saved;
        nm_err_lo = ((NVM_AREA_BASE + x.off70) & ~7u) + 8u;
        nm_err_hi = (NVM_AREA_BASE + x.off70 + x.len70) & ~7u;
        maprec_power_cycle("roll-back", false);
        nm_err_lo = nm_err_hi = 0;
        maprec_grade_both("roll-back", x.in_id, x.out_id);
        maprec_grade_stat("roll-back", true, false);
        //! the same on the input record, the walk's first: the error lands
        //! before any record was validated, and the lost maps still never
        //! read as a clean first boot (D3 5.2, H8)
        nmem = x.area_saved;
        nm_err_lo = ((NVM_AREA_BASE + x.off60) & ~7u) + 8u;
        nm_err_hi = (NVM_AREA_BASE + x.off60 + x.len60) & ~7u;
        maprec_power_cycle("first-record device error", false);
        nm_err_lo = nm_err_hi = 0;
        maprec_grade_both("first-record device error", x.in_id, x.out_id);
        maprec_grade_stat("first-record device error", true, false);
        //! 5. THE D3 WALK ROLLED BACK (restore_rb_o): the saved lists stay in
        //! the window and no map is restored
        nmem = x.area_saved;
        maprec_power_cycle("D3 roll-back", true);
        maprec_grade_both("D3 roll-back", x.in_id, x.out_id);
    }

    //! 6. A GET HELD AT THE TERMINAL: sent before the walk, dispatched at
    //! restore_done, and answered with the restored list, never a reset or
    //! half-restored one
    void maprec_held_get_section(const MaprecCtx& x) {
        nmem = x.area_saved;
        maprec_cut_the_power();
        //! the enable is requested with the walk, as a firmware that does not
        //! wait would: it reaches the processor only once the map restore has
        //! ended
        axi_write(kPpCtrl, axi_read(kPpCtrl) | 0x3u);
        std::vector<uint8_t> pl = desc_key(0x000E, 0);
        pl.resize(8, 0);
        const std::vector<uint8_t> f = aecp_request(0x002B, dynmap_sq++, pl);
        inject(f.data(), f.size(), 40);
        //! the premise: the GET reached the read face while the map restore
        //! still held it, so the answer below is the hold's
        bool met_the_hold = false;
        bool enabled_early = false;
        const std::vector<uint8_t> r = await_aecp(2000000, [&](int) {
            if (dut->rootp->milan_datapath__DOT__pp_amap_req_w
                && dut->rootp->milan_datapath__DOT__amr_rs_hold_r)
                met_the_hold = true;
            if (dut->rootp->milan_datapath__DOT__g_af_pp__DOT__pp_shadow__DOT__enable_i
                && dut->rootp->milan_datapath__DOT__amr_rs_hold_r)
                enabled_early = true;
        });
        for (int c = 0; c < 64; c++) step();
        ck("[MAPREC] held GET: the entity enable waits for the map restore",
           static_cast<unsigned long>(!enabled_early
               && dut->rootp->milan_datapath__DOT__g_af_pp__DOT__pp_shadow__DOT__enable_i), 1);
        ck("[MAPREC] held GET: it reached the read face inside the map restore",
           static_cast<unsigned long>(met_the_hold), 1);
        MapSet got;
        const long n = (r.size() >= 50) ? ((r[46] << 8) | r[47]) : -1;
        for (size_t a = 50; n > 0 && a + 8 <= r.size()
                 && got.size() < static_cast<size_t>(n); a += 8) {
            std::array<uint16_t, 4> m{};
            for (size_t i = 0; i < 4; i++)
                m[i] = static_cast<uint16_t>((r[a + 2*i] << 8) | r[a + 2*i + 1]);
            got.push_back(m);
        }
        ck("[MAPREC] held GET: answered SUCCESS",
           static_cast<unsigned long>(aecp_status(r)), 0);
        ck("[MAPREC] held GET: answered with the restored list",
           static_cast<unsigned long>(got == x.in_saved), 1);
    }

    //! 6a. A SET_STREAM_FORMAT HELD AT THE TERMINAL (D3 8.4): the saved
    //! input list maps stream channel 6, so a 4-channel format would orphan
    //! it and is refused against the restored list (Milan 5.4.2.7). The
    //! restore empties the port in its stage 0, so a judge asked while it
    //! runs would see no mapping to orphan and accept: the judge waits for
    //! the map restore and refuses
    void maprec_held_set_section(const MaprecCtx& x) {
        nmem = x.area_saved;
        //! the input record's lanes answer 250 clocks late, so the judge is
        //! asked while the port is empty, and the whole hold stays inside the
        //! 4,096-clock gather watchdog
        nm_rslow_lo = (NVM_AREA_BASE + x.off60) & ~7u;
        nm_rslow_hi = NVM_AREA_BASE + x.off60 + x.len60;
        nm_rslow_cyc = 250;
        maprec_cut_the_power();
        axi_write(kPpCtrl, axi_read(kPpCtrl) | 0x2u);
        const uint64_t want = (x.fin & ~(0x3FFull << 22)) | (4ull << 22);
        const std::vector<uint8_t> f = aecp_request(0x0008, dynmap_sq++,
                                                    sf_pl(0x0005, 0, want));
        inject(f.data(), f.size(), 40);
        bool judged_inside = false;
        bool nothing_to_orphan = false;
        const std::vector<uint8_t> r = await_aecp(2000000, [&](int) {
            if (dut->rootp->milan_datapath__DOT__pp_gsi_req_w
                && (dut->rootp->milan_datapath__DOT__pp_gsi_kind_w == 0)
                && (dut->rootp->milan_datapath__DOT__pp_gsi_sel_w == 15)
                && dut->rootp->milan_datapath__DOT__amr_rs_hold_r && !judged_inside) {
                judged_inside = true;
                nothing_to_orphan = true;
                for (uint32_t c = 0; c < 8; c++)
                    if ((dynmap_in_store(c) & 0x80u) && (dynmap_in_store(c) & 7u) >= 4)
                        nothing_to_orphan = false;
            }
        });
        nm_rslow_lo = nm_rslow_hi = 0;
        ck("[MAPREC] held SET_STREAM_FORMAT: its judge was asked inside the map restore",
           static_cast<unsigned long>(judged_inside), 1);
        ck("[MAPREC] held SET_STREAM_FORMAT: ...while the input port held no mapping "
           "the format orphans", static_cast<unsigned long>(nothing_to_orphan), 1);
        ck("[MAPREC] held SET_STREAM_FORMAT: BAD_ARGUMENTS against the restored list",
           static_cast<unsigned long>(aecp_status(r)), 7);
        uint64_t now = 0;
        ck("[MAPREC] held SET_STREAM_FORMAT: STREAM_INPUT 0 still reads 8 channels",
           static_cast<unsigned long>(current_channels(0x0005, 0, &now)), 8);
        maprec_grade_page("held SET_STREAM_FORMAT: SPI 0", 0x000E, x.in_saved);
    }

    //! 6b. A CHANGE DURING THE RECORD WRITE (D3 7.1): the record's lane
    //! writes are slowed, and a second edit lands after the latch. The write
    //! it taints clears nothing, so the record is written again and the
    //! window ends on the final list
    void maprec_taint_section(const MaprecCtx& x) {
        nmem = x.area_saved;
        maprec_power_cycle("taint", false);
        nm_wslow_lo = (NVM_AREA_BASE + x.off60) & ~7u;
        nm_wslow_hi = (NVM_AREA_BASE + x.off60 + x.len60) & ~7u;
        nm_wslow_cyc = 2000;
        nm_watch_addr = NVM_AREA_BASE + x.off60;
        nm_watch_hits.clear();
        ck("[MAPREC] taint: REMOVE the first SPI 0 mapping SUCCESS",
           static_cast<unsigned long>(maprec_edit(0x002D, 0x000E, {{0, 6, 0, 0}})), 0);
        for (long c = 0; c < 2000 * kMapMs && nm_watch_hits.empty(); c++) step();
        ck("[MAPREC] taint: REMOVE the second while the record is written SUCCESS",
           static_cast<unsigned long>(maprec_edit(0x002D, 0x000E, {{0, 0, 3, 0}})), 0);
        ck("[MAPREC] taint: the second change landed after the latch",
           static_cast<unsigned long>(
               dut->rootp->milan_datapath__DOT__g_af_amr__DOT__u_map_records__DOT__amr_taint_r), 1);
        nm_wslow_lo = nm_wslow_hi = 0;
        nm_watch_addr = 0xFFFFFFFFu;
        const MapSet in_final = {{0, 1, 5, 0}};
        std::vector<uint8_t> area_taint;
        RecAt at2;
        const bool framed = maprec_codec_window(
            {map_record(0x60, in_final, maprec_in_entries()),
             map_record(0x70, x.out_saved, maprec_out_entries())}, &area_taint, &at2);
        ck("[MAPREC] taint: the codec frames both records",
           static_cast<unsigned long>(framed), 1);
        ck("[MAPREC] taint: the window ends on the final list",
           static_cast<unsigned long>(
               maprec_wait_for_the_window(area_taint, 4000 * kMapMs) >= 0), 1);
        maprec_power_cycle("taint", false);
        maprec_grade_both("taint, after the power cycle", in_final, x.out_saved);
    }

    //! 6c. ONE DEVICE FACE, TWO INITIATORS: the processor's D3 writer
    //! commits a user name (ERASE, then WRITE, its lane writes slowed) while
    //! the map writer asks for the same backend. Both records reach the
    //! window, each the codec's framing
    void maprec_shared_face_section(const MaprecCtx& x) {
        nmem = x.area_saved;
        maprec_power_cycle("shared face", false);
        const MapSet in_less = {{0, 0, 3, 0}, {0, 1, 5, 0}};
        static const char kName[] = "Map-share";
        std::string name_hex = "0x80=";
        for (size_t i = 0; i < 64; i++) {
            char b[4];
            snprintf(b, sizeof b, "%02x",
                     i < sizeof kName - 1 ? static_cast<unsigned char>(kName[i]) : 0u);
            name_hex += b;
        }
        std::vector<uint8_t> area_share;
        RecAt at3;
        const bool framed = maprec_codec_window(
            {map_record(0x60, in_less, maprec_in_entries()),
             map_record(0x70, x.out_saved, maprec_out_entries()), name_hex},
            &area_share, &at3);
        ck("[MAPREC] shared face: the codec frames the three records",
           static_cast<unsigned long>(framed && at3.count(0x80) != 0), 1);
        if (!framed || at3.count(0x80) == 0) return;
        const uint32_t off80 = at3[0x80].first;
        nm_wslow_lo = (NVM_AREA_BASE + off80) & ~7u;
        nm_wslow_hi = (NVM_AREA_BASE + off80 + 8 + at3[0x80].second) & ~7u;
        //! 6 ms per lane write: the ERASE and the WRITE (144 lane writes)
        //! then span the map writer's 500 ms window and end well inside its
        //! 1,000 ms wait for the device
        nm_wslow_cyc = 6 * kMapMs;
        nm_watch_addr = NVM_AREA_BASE + off80;
        nm_watch_hits.clear();
        std::vector<uint8_t> pl(72, 0);
        memcpy(pl.data() + 8, kName, sizeof kName - 1);
        ck("[MAPREC] shared face: SET_NAME of the entity SUCCESS",
           static_cast<unsigned long>(aecp_status(aecp_xact(0x0010, dynmap_sq++, pl))), 0);
        //! the processor's 500 ms debounce runs on its own, uncompressed
        //! millisecond; its first slowed lane write opens the window
        for (long c = 0; c < 80000000L && nm_watch_hits.empty(); c++) step();
        ck("[MAPREC] shared face: the processor's commit of the name began",
           static_cast<unsigned long>(!nm_watch_hits.empty()), 1);
        ck("[MAPREC] shared face: REMOVE one SPI 0 mapping SUCCESS",
           static_cast<unsigned long>(maprec_edit(0x002D, 0x000E, {{0, 6, 0, 0}})), 0);
        bool contended = false;
        long took = -1;
        for (long c = 0; c < 3000000L && took < 0; c++) {
            step();
            if (dut->rootp->milan_datapath__DOT__amr_req_r
                && !dut->rootp->milan_datapath__DOT__g_af_pp__DOT__pp_shadow__DOT__da_map_r
                && dut->rootp->milan_datapath__DOT__g_af_pp__DOT__pp_shadow__DOT__nvm_busy_w)
                contended = true;
            //! PP_STAT's pend stays up here by design: a name's accepted write
            //! keeps its sticky source until reset, as the parent has not
            //! adopted the name stage
            if ((c % 1000) == 999 && nmem == area_share
                && !dut->rootp->milan_datapath__DOT__amr_dirty_r)
                took = c;
        }
        ck("[MAPREC] shared face: the map writer asked while the processor's "
           "command held the device", static_cast<unsigned long>(contended), 1);
        ck("[MAPREC] shared face: both writers' records are in the window",
           static_cast<unsigned long>(took >= 0), 1);
        if (took < 0)
            printf("  [i]    shared face: 0x60 at %u, 0x70 at %u, 0x80 at %u, "
                   "PP_STAT %08x\n", at3[0x60].first, at3[0x70].first,
                   at3[0x80].first, axi_read(A_PP_STAT));
        nm_wslow_lo = nm_wslow_hi = 0;
        nm_watch_addr = 0xFFFFFFFFu;
    }

    //! 7. DR2c: a record whose every write fails. Three attempts, at least
    //! 500 ms apart, then the reset-sticky alarm, and the change's pend
    //! falls with it
    void maprec_failing_writes_section(const MaprecCtx& x) {
        nmem = x.area_saved;
        maprec_power_cycle("failing writes", false);
        nm_werr_lo = (NVM_AREA_BASE + x.off60) & ~7u;
        nm_werr_hi = (NVM_AREA_BASE + x.off60 + x.len60) & ~7u;
        nm_watch_addr = NVM_AREA_BASE + x.off60;
        nm_watch_hits.clear();
        ck("[MAPREC] failing writes: REMOVE one SPI 0 mapping SUCCESS",
           static_cast<unsigned long>(maprec_edit(0x002D, 0x000E, {{0, 6, 0, 0}})), 0);
        uint32_t st = 0;
        for (long c = 0; c < 4000 * kMapMs && !(st & kPpAlarm); c += 1000) {
            for (int i = 0; i < 1000; i++) step();
            st = axi_read(A_PP_STAT);
        }
        for (long c = 0; c < 1000 * kMapMs; c += 1000)
            for (int i = 0; i < 1000; i++) step();
        st = axi_read(A_PP_STAT);
        printf("  [i]    failing writes: %zu attempt(s) at clocks", nm_watch_hits.size());
        for (long h : nm_watch_hits) printf(" %ld", h);
        printf(", PP_STAT %08x\n", st);
        ck("[MAPREC] failing writes: three attempts, then no more",
           static_cast<unsigned long>(nm_watch_hits.size()), 3);
        long gap = 1L << 40;
        for (size_t i = 1; i < nm_watch_hits.size(); i++)
            gap = std::min(gap, nm_watch_hits[i] - nm_watch_hits[i - 1]);
        ck("[MAPREC] failing writes: the attempts are at least 500 ms apart",
           static_cast<unsigned long>(nm_watch_hits.size() >= 2 && gap >= 500 * kMapMs), 1);
        ck("[MAPREC] failing writes: PP_STAT[4], the alarm, is raised",
           (st & kPpAlarm) ? 1u : 0u, 1);
        //! the writer gives the change up (its dirty bit, its share of pend),
        //! and the alarm revokes nvm_backed (PP_STAT[6]). The backend's own
        //! pend stays: the failed WRITE left its record open, and an open
        //! record is never retired (FASTCONNECT 9.2)
        ck("[MAPREC] failing writes: the writer gives the record up",
           static_cast<unsigned long>(dut->rootp->milan_datapath__DOT__amr_dirty_r), 0);
        ck("[MAPREC] failing writes: nvm_backed is revoked (PP_STAT[6])",
           (st >> 6) & 1u, 0);
        nm_werr_lo = nm_werr_hi = 0;
        nm_watch_addr = 0xFFFFFFFFu;
    }

    //! 7b. A SLOW MEMORY UNDER THE MAP RESTORE (DR3a): every lane of both map
    //! records answers 15 ms late, inside each wait's 20 ms, so only the
    //! aggregate from PP_CTRL[1] can end the walk. This leg compiles that
    //! aggregate to DYNMAP_AGG_MS (a test value; the product's is 1,000 ms),
    //! short of the walk's own length, and the walk rolls every map back
    //! there. 8. A SILENT MEMORY: the output record's payload lanes never
    //! answer; the walk ends at its per-wait deadline, rolls every map back
    //! and releases the faces
    void maprec_deadline_section(const MaprecCtx& x) {
        nmem = x.area_saved;
        nm_rslow_lo = (NVM_AREA_BASE + x.off60) & ~7u;
        nm_rslow_hi = NVM_AREA_BASE + x.off70 + x.len70;
        nm_rslow_cyc = 15 * kMapMs;
        maprec_power_cycle("slow memory", false);
        nm_rslow_lo = nm_rslow_hi = 0;
        ck("[MAPREC] slow memory: the walk ends at its aggregate bound",
           static_cast<unsigned long>(maprec_go_to_end >= kMapAggMs * kMapMs
               && maprec_go_to_end < (kMapAggMs + 25) * kMapMs), 1);
        maprec_grade_both("slow memory", x.in_id, x.out_id);
        maprec_grade_stat("slow memory", true, false);
        nmem = x.area_saved;
        nm_silent_lo = ((NVM_AREA_BASE + x.off70) & ~7u) + 8u;
        nm_silent_hi = (NVM_AREA_BASE + x.off70 + x.len70) & ~7u;
        const long silent_hold = maprec_power_cycle("silent memory", false);
        //! one 20 ms per-wait deadline, long before the aggregate
        ck("[MAPREC] silent memory: the walk ends at its per-wait deadline",
           static_cast<unsigned long>(silent_hold >= 20 * kMapMs
                                      && silent_hold < 25 * kMapMs), 1);
        maprec_grade_both("silent memory", x.in_id, x.out_id);
        maprec_grade_stat("silent memory", true, false);
        //! the memory answers at last: the abandoned READ's late bytes are
        //! drained, the backend ends it, and a later change still reaches the
        //! window
        nm_silent_lo = nm_silent_hi = 0;
        ck("[MAPREC] silent memory, late answer: REMOVE one SPI 0 mapping SUCCESS",
           static_cast<unsigned long>(maprec_edit(0x002D, 0x000E, {{0, 7, 7, 0}})), 0);
        std::vector<uint8_t> area_late;
        RecAt at4;
        const bool framed = maprec_codec_window(
            {map_record(0x60, identity_set(7), maprec_in_entries()),
             map_record(0x70, x.out_saved, maprec_out_entries())}, &area_late, &at4);
        ck("[MAPREC] silent memory, late answer: a later change reaches the window",
           static_cast<unsigned long>(
               framed && maprec_wait_for_the_window(area_late, 2000 * kMapMs) >= 0), 1);
    }

    //! one restore of the window the codec frames from `records`, its record
    //! `edit_rid` changed at header byte `edit_at` to `edit_to` and
    //! re-sealed when `edit_at` >= 0, graded against both lists: every case
    //! below reads a framed, crc-clean map record, so none is blank
    void maprec_restore_case(const char* tag, const std::vector<std::string>& records,
                             const MapSet& want_in, const MapSet& want_out,
                             uint32_t edit_rid = 0, int edit_at = -1, uint8_t edit_to = 0) {
        std::vector<uint8_t> area;
        RecAt at;
        const bool framed = maprec_codec_window(records, &area, &at);
        char w[200];
        snprintf(w, sizeof w, "[MAPREC] %s: the codec frames the records", tag);
        ck(w, static_cast<unsigned long>(framed), 1);
        if (!framed) return;
        if (edit_at >= 0 && at.count(edit_rid) != 0) {
            area[at[edit_rid].first + static_cast<uint32_t>(edit_at)] = edit_to;
            maprec_reseal(&area, at[edit_rid].first);
        }
        nmem = area;
        maprec_power_cycle(tag, false);
        maprec_grade_both(tag, want_in, want_out);
        maprec_grade_stat(tag, false, false);
    }

    //! 9. THE VALUE ARMS, each a framed, crc-clean record the restore must
    //! refuse whole, in each direction, beside a whole record of the other
    //! direction that must still come back (D3 8.3, 18.4): a hole (a mapping
    //! after an UNUSED entry), a field outside every range an ADD accepts,
    //! two mappings for one key, and a layout or an id that is not the
    //! record's. Then the legal maximum, every key of both ports mapped off
    //! the power-on map, which comes back whole, and the put-back: a saved
    //! input list a restored narrower format refuses, whose port gets its
    //! reset set back
    void maprec_value_arms_section(const MaprecCtx& x) {
        const std::array<uint16_t, 4> kUnused = {0xFFFF, 0xFFFF, 0xFFFF, 0xFFFF};
        const std::string in_rec = map_record(0x60, x.in_saved, maprec_in_entries());
        const std::string out_rec = map_record(0x70, x.out_saved, maprec_out_entries());
        auto in_r = [&](const MapSet& s) { return map_record(0x60, s, maprec_in_entries()); };
        auto out_r = [&](const MapSet& s) { return map_record(0x70, s, maprec_out_entries()); };
        maprec_restore_case("hole, input", {in_r({{0, 6, 0, 0}, kUnused, {0, 0, 3, 0}}),
                            out_rec}, x.in_id, x.out_saved);
        maprec_restore_case("hole, output", {in_rec, out_r({{0, 0, 7, 0}, kUnused,
                            {0, 4, 2, 0}})}, x.in_saved, x.out_id);
        maprec_restore_case("range, input stream channel",
                            {in_r({{0, 6, 0, 0}, {0, 8, 3, 0}}), out_rec}, x.in_id, x.out_saved);
        maprec_restore_case("range, input cluster",
                            {in_r({{0, 6, 0, 0}, {0, 1, 8, 0}}), out_rec}, x.in_id, x.out_saved);
        maprec_restore_case("range, output stream",
                            {in_rec, out_r({{0, 0, 7, 0}, {1, 0, 2, 0}})}, x.in_saved, x.out_id);
        maprec_restore_case("range, output cluster",
                            {in_rec, out_r({{0, 0, 7, 0}, {0, 4, 17, 0}})}, x.in_saved, x.out_id);
        maprec_restore_case("conflicting keys, input",
                            {in_r({{0, 6, 0, 0}, {0, 1, 0, 0}}), out_rec}, x.in_id, x.out_saved);
        maprec_restore_case("conflicting keys, output",
                            {in_rec, out_r({{0, 0, 7, 0}, {0, 0, 2, 0}})}, x.in_saved, x.out_id);
        maprec_restore_case("wrong layout, input", {in_rec, out_rec}, x.in_id, x.out_saved,
                            0x60, 2, 0x03);
        maprec_restore_case("wrong layout, output", {in_rec, out_rec}, x.in_saved, x.out_id,
                            0x70, 2, 0x03);
        maprec_restore_case("wrong id, input", {in_rec, out_rec}, x.in_id, x.out_saved,
                            0x60, 3, 0x61);
        maprec_restore_case("wrong id, output", {in_rec, out_rec}, x.in_saved, x.out_id,
                            0x70, 3, 0x71);
        MapSet in_full;
        MapSet out_full;
        for (uint16_t c = 0; c < 8; c++) {
            in_full.push_back({0, static_cast<uint16_t>(7 - c), c, 0});
            out_full.push_back({0, c, static_cast<uint16_t>(7 - c), 0});
        }
        maprec_restore_case("legal maximum", {in_r(in_full), out_r(out_full)}, in_full, out_full);
        char fmt30[40];
        snprintf(fmt30, sizeof fmt30, "0x30=%016llx", static_cast<unsigned long long>(
                     (x.fin & ~(0x3FFull << 22)) | (4ull << 22)));
        maprec_restore_case("put-back", {fmt30, in_rec, out_rec}, identity_set(4),
                            x.out_saved);
    }

    //! 10. A D3 ABORT IN PASS 0 (D3 6.2): a device error on the input
    //! format record's lanes ends the D3 walk done and failed with nothing
    //! applied and no roll-back. The map restore runs after COMPLETE only,
    //! so the saved maps stay in the window and every port keeps its reset
    //! set
    void maprec_pass0_abort_section(const MaprecCtx& x) {
        char fmt30[40];
        snprintf(fmt30, sizeof fmt30, "0x30=%016llx", static_cast<unsigned long long>(
                     (x.fin & ~(0x3FFull << 22)) | (4ull << 22)));
        std::vector<uint8_t> area;
        RecAt at;
        const bool framed = maprec_codec_window(
            {fmt30, map_record(0x60, x.in_saved, maprec_in_entries()),
             map_record(0x70, x.out_saved, maprec_out_entries())}, &area, &at);
        ck("[MAPREC] D3 pass-0 abort: the codec frames the records",
           static_cast<unsigned long>(framed && at.count(0x30) != 0), 1);
        if (!framed || at.count(0x30) == 0) return;
        nmem = area;
        nm_err_lo = (NVM_AREA_BASE + at[0x30].first) & ~7u;
        nm_err_hi = (NVM_AREA_BASE + at[0x30].first + 8 + at[0x30].second + 7) & ~7u;
        ck("[MAPREC] D3 pass-0 abort: no map record shares a faulted lane",
           static_cast<unsigned long>(nm_err_hi <= ((NVM_AREA_BASE + at[0x60].first) & ~7u)
                                      && nm_err_hi <= ((NVM_AREA_BASE + at[0x70].first) & ~7u)), 1);
        maprec_power_cycle("D3 pass-0 abort", false);
        nm_err_lo = nm_err_hi = 0;
        const uint32_t s = axi_read(A_PP_STAT);
        ck("[MAPREC] D3 pass-0 abort: the D3 walk aborted (cause 2) and did not roll back",
           static_cast<unsigned long>(((s >> 18) & 7u) == 2 && !((s >> 17) & 1u)), 1);
        maprec_grade_both("D3 pass-0 abort", x.in_id, x.out_id);
        maprec_grade_stat("D3 pass-0 abort", true, false);
    }

    //! 11. A LONE MAP RECORD THAT IS NOT VALIDATED (D3 3 rule 7, 8.7): the
    //! window's only record is a framed map record that fails the validated
    //! test (magic and length, layout and id, crc16), so neither walk
    //! validated a record and PP_STAT reads a blank restore that did not
    //! fail, every port on its reset set. Record `rid`'s byte `edit_at` is
    //! changed to `edit_to`: a header edit is re-sealed, so only its own
    //! term fails; a payload edit is not, so only the crc16 fails
    void maprec_lone_record_case(const char* tag, const MaprecCtx& x, uint32_t rid,
                                 uint32_t edit_at, uint8_t edit_to) {
        const std::string rec = (rid == 0x60)
            ? map_record(0x60, x.in_saved, maprec_in_entries())
            : map_record(0x70, x.out_saved, maprec_out_entries());
        std::vector<uint8_t> area;
        RecAt at;
        const bool framed = maprec_codec_window({rec}, &area, &at);
        char w[200];
        snprintf(w, sizeof w, "[MAPREC] %s: the codec frames the record", tag);
        ck(w, static_cast<unsigned long>(framed && at.count(rid) != 0), 1);
        if (!framed || at.count(rid) == 0) return;
        area[at[rid].first + edit_at] = edit_to;
        if (edit_at < 8) maprec_reseal(&area, at[rid].first);
        nmem = area;
        maprec_power_cycle(tag, false);
        maprec_grade_both(tag, x.in_id, x.out_id);
        maprec_grade_stat(tag, false, true);
    }

    void maprec_lone_record_section(const MaprecCtx& x) {
        //! the first mapping's cluster, 0 to 4, under the old crc16
        maprec_lone_record_case("lone crc-bad input record", x, 0x60, 8 + 5, 0x04);
        maprec_lone_record_case("lone wrong-layout input record", x, 0x60, 2, 0x03);
        maprec_lone_record_case("lone wrong-id output record", x, 0x70, 3, 0x71);
        maprec_lone_record_case("lone wrong-magic output record", x, 0x70, 0, 0x18);
    }

    // ------------------------------------------------------------------
    //  [MAPREC] THE SEAM CHECKS. Eight cases put one stimulus on one clock
    //  of the record engine, so that the change which moves the engine out
    //  of milan_datapath must show the same outcome on the same clock: a
    //  reset that lands inside the map restore (12); a change that lands on
    //  the clock the input record's write completes, naming that record and
    //  naming the other (13); the input record's last beat answered on the
    //  clock its wait expires, then one clock later (14); the three failing
    //  writes of case 7 graded clock by clock at what the reboot controller
    //  and the backend see of the engine (15); an output change on the
    //  clock the third failure gives the input record up (16); the input
    //  record's done answered on the clock its write's wait expires, then
    //  one clock later (17); three writes each ended by that expiry (18);
    //  and the record's last byte accepted on that clock, then one clock
    //  later (19). Cases 13 and 16 also aim at the output record's own
    //  done and give-up. dynmap_mutants.py plants a defect under each.
    //  The engine's state, counts and record face are read through
    //  dynmap_probes.vlt, so each stimulus is aimed at a clock the bench
    //  computes, and each case checks that it landed there.
    // ------------------------------------------------------------------
    //! the engine's states, in the order of amr_st_e (KL_map_records)
    enum class AmrSt : uint8_t {
        kBoot, kRnext, kRreq, kRrd, kRjdg, kEcnt, kEp0, kEp0w, kEscan, kEbw,
        kEp1, kEp1w, kEp2, kEp3, kEend, kRb, kRb2, kSvc, kWlat, kWcrc, kWreq,
        kWstr, kWwait, kWback, kWbwait
    };
    //! how many times a case may aim its stimulus before it gives up
    static constexpr int kAimTries = 4;
    //! D3 8.6: the restore waits at most 20 ms for each answer. The bench
    //! pins the specified bound itself, so a bound moved in the RTL fails
    //! case 14 instead of moving its aim with it
    static constexpr uint32_t kRsWaitMs = 20;
    //! the writer's bound on each wait of a record write (D3 18.4, the
    //! port's T-NVM-PORT-DEADLINE), pinned the same way: 1,000 ms
    static constexpr uint32_t kMemWaitMs = 1000;

    AmrSt amr_state() {
        return static_cast<AmrSt>(dut->rootp->milan_datapath__DOT__g_af_amr__DOT__u_map_records__DOT__amr_st_r);
    }
    uint32_t amr_wait_ms() { return dut->rootp->milan_datapath__DOT__g_af_amr__DOT__u_map_records__DOT__amr_wd_r; }
    //! the walk presents its edit request (EP0 raises it, EEND drops it),
    //! and the edit server has not yet opened a transaction for it
    bool amr_edit_requested() {
        return dut->rootp->milan_datapath__DOT__amr_ed_req_r
               && !dut->rootp->milan_datapath__DOT__amap_edit_txn_active_r;
    }
    //! the change of this clock names record `bit` (amr_set_w)
    bool amr_change_names(unsigned bit) {
        return (dut->rootp->milan_datapath__DOT__g_af_amr__DOT__u_map_records__DOT__amr_set_w >> bit) & 1u;
    }
    //! the output record's bit in amr_set_w: the records of the inputs come first
    unsigned amr_out_bit() { return dut->rootp->milan_datapath__DOT__AMR_NI_C; }
    //! the records the writer holds dirty, a bit each as in amr_set_w
    uint32_t amr_dirty() { return dut->rootp->milan_datapath__DOT__amr_dirty_r; }
    //! the alarm as the backend receives it
    bool amr_alarm_out() {
        return dut->rootp->milan_datapath__DOT__g_af_pp__DOT__pp_shadow__DOT__amap_alarm_i;
    }
    //! the done of record `bit`'s write reaches the engine on this clock
    //! (amr_r_r numbers the records as amr_set_w's bits do)
    bool amr_write_done(unsigned bit) {
        return amr_state() == AmrSt::kWwait && dut->rootp->milan_datapath__DOT__mrec_done_w
               && dut->rootp->milan_datapath__DOT__g_af_amr__DOT__u_map_records__DOT__amr_r_r == bit;
    }
    //! the engine gives record `bit` up on this clock: its third failure
    bool amr_given_up(unsigned bit) {
        return amr_state() == AmrSt::kWback
               && dut->rootp->milan_datapath__DOT__g_af_amr__DOT__u_map_records__DOT__amr_fails_r == 2
               && dut->rootp->milan_datapath__DOT__g_af_amr__DOT__u_map_records__DOT__amr_r_r == bit;
    }
    //! a clock as a distance from `ref`, or "not observed" for an event that did not come
    static std::string maprec_after(long at, long ref) {
        return (at < 0) ? std::string("not observed") : std::to_string(at - ref);
    }
    //! the mapping every aimed case removes from the input list first
    static MapSet maprec_aim_mapping() { return {{0, 6, 0, 0}}; }
    //! the change cases 13 and 16 aim at another record: one output mapping removed
    static MapSet maprec_out_mapping() { return {{0, 4, 2, 0}}; }
    //! `set` without the mappings of `gone`
    static MapSet maprec_without(const MapSet& set, const MapSet& gone) {
        MapSet left;
        for (const std::array<uint16_t, 4>& m : set)
            if (std::find(gone.begin(), gone.end(), m) == gone.end()) left.push_back(m);
        return left;
    }

    //! clock until `at` holds, at most `budget` clocks; whether it did
    bool maprec_clock_until(const std::function<bool()>& at, long budget) {
        for (long c = 0; c < budget; c++) {
            if (at()) return true;
            step();
        }
        return at();
    }

    //! clock until the window's bytes [off, off + len) are those of `want`
    //! and the writer holds no record dirty; whether they were within
    //! `budget`. The writer's dirty bits, not PP_STAT's pend: after a failed
    //! write the backend's own pend stays (case 7)
    bool maprec_wait_for_the_record(const std::vector<uint8_t>& want, uint32_t off,
                                    uint32_t len, long budget) {
        if (want.size() < off + len || nmem.size() < off + len) return false;
        for (long c = 0; c < budget; c += 1000) {
            for (int i = 0; i < 1000; i++) step();
            if (std::equal(want.begin() + off, want.begin() + off + len, nmem.begin() + off)
                && !dut->rootp->milan_datapath__DOT__amr_dirty_r)
                return true;
        }
        return false;
    }

    //! the window both lists leave once written, framed by the codec
    bool maprec_window_of(const MapSet& in, const MapSet& out, std::vector<uint8_t>* area) {
        RecAt at;
        return maprec_codec_window({map_record(0x60, in, maprec_in_entries()),
                                    map_record(0x70, out, maprec_out_entries())}, area, &at);
    }

    //! start a restore of the saved window and clock until the walk is at
    //! `at`, so the power can fail there; the premise check says it got there
    void maprec_run_the_walk_to(const std::string& tag, const MaprecCtx& x,
                                const std::function<bool()>& at) {
        nmem = x.area_saved;
        maprec_cut_the_power();
        axi_write(kPpCtrl, axi_read(kPpCtrl) | 0x2u);
        ck(("[MAPREC] " + tag + ": the walk reached that point (premise)").c_str(),
           static_cast<unsigned long>(maprec_clock_until(at, 6000000)), 1);
    }

    //! case 12's watch, which step() keeps while it is armed: whether any
    //! clock had a record dirty, or the backend's pend up (PP_STAT's pend:
    //! the backend's own unflushed work, D3's, the AECP live writes' and
    //! the writer's, KL_pp_shadow's nvm_pend_w)
    bool maprec_quiet_armed = false;
    bool maprec_quiet_broken = false;
    void maprec_quiet_step() {
        if (amr_dirty() || dut->rootp->milan_datapath__DOT__g_af_pp__DOT__pp_shadow__DOT__nvm_pend_w)
            maprec_quiet_broken = true;
    }

    //! count the lane writes the memory accepts into the two map records
    //! and whatever lies between them, from 0
    void maprec_count_record_writes(const MaprecCtx& x) {
        nm_wcount_lo = (NVM_AREA_BASE + std::min(x.off60, x.off70)) & ~7u;
        nm_wcount_hi = NVM_AREA_BASE + std::max(x.off60 + x.len60, x.off70 + x.len70);
        nm_wcount = 0;
    }

    //! 12. A RESET INSIDE THE MAP RESTORE: the power fails while the walk
    //! is at `at`, and comes back. Nothing of the cut walk may survive: the
    //! next restore brings both saved lists back and does not fail. From
    //! the power's return to 1,500 ms after the restore, which is past a
    //! dirty record's 500 ms window and its write, no record is dirty, the
    //! backend's pend stays down, the memory accepts no write to either
    //! record (a rewrite of the same bytes included) and no byte moves
    void maprec_reset_inside_case(const char* tag, const MaprecCtx& x,
                                  const std::function<bool()>& at) {
        const std::string t = std::string("reset inside the restore, ") + tag;
        maprec_run_the_walk_to(t, x, at);
        maprec_count_record_writes(x);
        maprec_quiet_broken = false;
        maprec_quiet_armed = true;
        maprec_power_cycle(t.c_str(), false);
        maprec_grade_both(t.c_str(), x.in_saved, x.out_saved);
        maprec_grade_stat(t.c_str(), false, false);
        for (long c = 0; c < 1500 * kMapMs; c++) step();
        maprec_quiet_armed = false;
        nm_wcount_lo = nm_wcount_hi = 0;
        printf("  [i]    %s: %ld record write(s), dirty or pend seen %d\n", t.c_str(), nm_wcount,
               maprec_quiet_broken ? 1 : 0);
        ck(("[MAPREC] " + t + ": no record is dirty, pending or written, and the window "
            "keeps its bytes").c_str(),
           static_cast<unsigned long>(nm_wcount + (maprec_quiet_broken ? 1 : 0)
                                      + ((nmem == x.area_saved) ? 0 : 1)), 0);
    }

    //! the same reset on a take-down's beat, with the server's transaction
    //! open, then a boot whose D3 walk rolls back, so no map restore runs to
    //! retake the edit face or to open and close a transaction. The walk
    //! never takes the face on that boot, the face is the processor's and
    //! no transaction is open: the CSR writer reaches the input store, and
    //! a controller's REMOVE is served
    void maprec_reset_then_no_restore_case(const MaprecCtx& x, const std::function<bool()>& at) {
        const std::string t = "reset inside the restore, then a boot with no map restore";
        const std::string p = "[MAPREC] " + t + ": ";
        maprec_run_the_walk_to(t, x, at);
        maprec_power_cycle(t.c_str(), true);
        ck((p + "the D3 walk rolled back (premise)").c_str(),
           static_cast<unsigned long>((axi_read(A_PP_STAT) >> 17) & 1u), 1);   //! PP_STAT[17]
        ck((p + "the walk never took the edit face").c_str(),
           static_cast<unsigned long>(maprec_walk_owned), 0);
        //! the sweep after the terminal ends before the CSR writer may write
        for (int i = 0; i < 4096; i++) step();
        axi_write(kChmapCtrl, 1);
        axi_write(kChmapSel, 0);
        axi_write(kChmapWord, 0x8003);   //! input key 0 from stream channel 3
        for (int i = 0; i < 64; i++) step();
        ck((p + "the CSR writer reaches the input store").c_str(), dynmap_in_store(0), 0x83);
        const uint32_t status = maprec_edit(0x002D, 0x000E, {{0, 7, 7, 0}});
        ck((p + "a controller's REMOVE is SUCCESS and empties its input key").c_str(),
           static_cast<unsigned long>(status == 0 && !(dynmap_in_store(7) & 0x80u)), 1);
    }

    //! the reset lands with the walk's edit request presented for a reset
    //! set's take-down, with a burst of the input record's read in flight,
    //! with its edit request presented for the input record's ADD, and with
    //! the output record's request not yet granted; then on a take-down's
    //! beat, before a boot that skips the map restore. Each point is read
    //! off the signals it names, not off a state number alone
    void maprec_reset_inside_section(const MaprecCtx& x) {
        auto stage = [this] { return dut->rootp->milan_datapath__DOT__g_af_amr__DOT__u_map_records__DOT__amr_stage_r; };
        auto rec = [this] { return dut->rootp->milan_datapath__DOT__g_af_amr__DOT__u_map_records__DOT__amr_r_r; };
        maprec_reset_inside_case("a reset set's take-down requested", x,
                                 [&] { return stage() == 0 && amr_edit_requested(); });
        maprec_reset_inside_case("the input record's read, a burst in flight", x, [&] {
            return stage() == 1 && rec() == 0 && amr_state() == AmrSt::kRrd && nm_busy; });
        maprec_reset_inside_case("the input record's ADD requested", x,
                                 [&] { return stage() == 1 && rec() == 0 && amr_edit_requested(); });
        maprec_reset_inside_case("the output record's request, not yet granted", x, [&] {
            return stage() == 1 && rec() == 1 && amr_state() == AmrSt::kRreq
                   && dut->rootp->milan_datapath__DOT__amr_req_r
                   && !dut->rootp->milan_datapath__DOT__mrec_gnt_w; });
        maprec_reset_then_no_restore_case(x, [&] {
            return stage() == 0 && amr_state() == AmrSt::kEbw
                   && dut->rootp->milan_datapath__DOT__amap_edit_txn_active_r; });
    }

    //! one aimed change, in clocks of nm_cycle: when its command was sent,
    //! the clock the change named its record, when the bench let the held
    //! write go, and the clock that write's outcome reached the engine; the
    //! dirty records and the alarm as that clock's edge left them; and the
    //! writes of the held record begun from the try's first edit until no
    //! record was dirty
    struct MaprecAim {
        long sent_at = -1;
        long set_at = -1;
        long release_at = -1;
        long done_at = -1;
        bool held = false;
        bool final_window = false;
        uint32_t dirty_after = 0;
        bool alarm_after = false;
        long writes = -1;
    };

    //! send an AECP edit of `set` and clock on without waiting for its answer;
    //! the clock it was sent on
    long maprec_send_edit(uint16_t cmd, uint16_t ty, const MapSet& set) {
        const std::vector<uint8_t> f = aecp_request(cmd, dynmap_sq++, maprec_edit_payload(ty, set, 0));
        const long at = nm_cycle;
        inject(f.data(), f.size(), 12);
        return at;
    }

    //! clock a change in flight while a write waits on its held lane. The
    //! lane commits on clock sent_at + `plan`, or once the change has named
    //! its record when `plan` < 0. `bit` is the change's record in
    //! amr_set_w; `outcome` says the held write's done or error reached the
    //! engine. A few clocks past the outcome, so a later change is seen
    void maprec_aim_clock(MaprecAim* a, long plan, unsigned bit,
                          const std::function<bool()>& outcome) {
        long after = 0;
        for (long c = 0; c < 4000 * kMapMs && after < 4; c++) {
            const long now = nm_cycle;
            if (a->set_at < 0 && amr_change_names(bit)) a->set_at = now;
            if (a->release_at < 0 && (plan >= 0 ? now >= a->sent_at + plan : a->set_at >= 0)) {
                nm_wwait = 0;
                a->release_at = now;
            }
            if (a->done_at < 0 && a->release_at >= 0 && outcome()) a->done_at = now;
            if (a->done_at >= 0) after++;
            step();
            if (after == 1) {   //! the outcome's own edge
                a->dirty_after = amr_dirty();
                a->alarm_after = amr_alarm_out();
            }
        }
    }

    //! the record an aim holds: its bit in amr_set_w, its bytes in the
    //! window, and the REMOVE that first marks it dirty
    struct MaprecRec {
        const char* name;   //! "input" or "output", as the checks name it
        unsigned bit;
        uint32_t off;
        uint32_t len;
        uint16_t ty;        //! the descriptor type of its REMOVE
        MapSet first;       //! the mapping its REMOVE takes out
    };
    MaprecRec maprec_input_rec(const MaprecCtx& x) {
        return {"input", 0, x.off60, x.len60, 0x000E, maprec_aim_mapping()};
    }
    MaprecRec maprec_output_rec(const MaprecCtx& x) {
        return {"output", amr_out_bit(), x.off70, x.len70, 0x000F, maprec_out_mapping()};
    }

    //! count the writes of record `r` from here: the memory sees each one
    //! begin at the record's first byte
    void maprec_count_writes(const MaprecRec& r) {
        nm_watch_addr = NVM_AREA_BASE + r.off;
        nm_watch_hits.clear();
    }
    //! clock until no record is dirty, at most `budget_ms`, then stop
    //! counting; the writes counted
    long maprec_writes_to_quiet(long budget_ms = 2000) {
        maprec_clock_until([this] { return amr_dirty() == 0; }, budget_ms * kMapMs);
        nm_watch_addr = 0xFFFFFFFFu;
        return static_cast<long>(nm_watch_hits.size());
    }

    //! a change case 13 aims at the done of a record's write: its AECP
    //! command, descriptor type, list and record bit, and the window it
    //! must end on
    struct MaprecChange {
        uint16_t cmd;
        uint16_t ty;
        MapSet set;
        unsigned bit;
        std::vector<uint8_t> window;
    };

    //! REMOVE record `r`'s first mapping, with the record's write held on
    //! its last byte (the backend writes a byte per lane write), then send
    //! `ch`, aimed by `plan`, and let the window settle
    MaprecAim maprec_aim_at_done(const MaprecRec& r, long plan, const MaprecChange& ch) {
        MaprecAim a;
        maprec_count_writes(r);
        nm_whold_addr = NVM_AREA_BASE + r.off + r.len - 1;
        a.held = maprec_edit(0x002D, r.ty, r.first) == 0 && maprec_clock_until([&] {
            return amr_state() == AmrSt::kWwait && nm_wpend && nm_wwait > 0; }, 2000 * kMapMs);
        nm_whold_addr = 0xFFFFFFFFu;
        if (a.held) {
            a.sent_at = maprec_send_edit(ch.cmd, ch.ty, ch.set);
            maprec_aim_clock(&a, plan, ch.bit, [&] { return amr_write_done(r.bit); });
        }
        nm_wwait = 0;   //! let whatever was held go
        a.final_window = maprec_wait_for_the_window(ch.window, 4000 * kMapMs) >= 0;
        a.writes = maprec_writes_to_quiet();
        return a;
    }

    //! what a run of aimed tries saw: how many it made, how many held their
    //! write and ended on the window, whether one hit its clock and what
    //! that try's edge left dirty, and how many tries wrote the held record
    //! other than `writes` times
    struct MaprecTally {
        int tries = 0;
        int held = 0;
        int ended = 0;
        bool hit = false;
        uint32_t dirty_on_hit = 0;
        bool alarm_on_hit = false;
        int miscounted = 0;
        long writes_on_hit = -1;
        bool ended_on_hit = false;
    };

    //! what an aimed try must leave: the one record dirty after its edge,
    //! and the writes of the held record (`writes`, and in words `said`)
    struct MaprecWant {
        uint32_t dirty;
        long writes;
        const char* said;
    };

    //! aim `ch` at record `r`'s done, at most kAimTries times. The
    //! first try measures when the change arrives and how long the memory's
    //! commit takes to reach the engine; each next try aims with what the
    //! last one measured. `fresh`: each try boots the saved window again
    MaprecTally maprec_aim_tries(const char* tag, const MaprecCtx& x, const MaprecRec& r,
                                 const MaprecChange& ch, bool fresh, long writes) {
        MaprecTally t;
        long plan = -1;
        for (; t.tries < kAimTries && !t.hit; t.tries++) {
            if (fresh || t.tries == 0) {
                nmem = x.area_saved;
                maprec_power_cycle(tag, false);
            }
            const MaprecAim a = maprec_aim_at_done(r, plan, ch);
            t.held += a.held ? 1 : 0;
            t.ended += a.final_window ? 1 : 0;
            t.miscounted += (a.writes == writes) ? 0 : 1;
            printf("  [i]    %s, try %d: the change %s, the release %s, the done %s clocks after "
                   "the command was sent; dirty 0x%x after it, %ld %s write(s)\n", tag, t.tries + 1,
                   maprec_after(a.set_at, a.sent_at).c_str(), maprec_after(a.release_at, a.sent_at).c_str(),
                   maprec_after(a.done_at, a.sent_at).c_str(), a.dirty_after, a.writes, r.name);
            t.hit = a.held && a.set_at >= 0 && a.set_at == a.done_at;
            t.dirty_on_hit = a.dirty_after;
            if (a.set_at >= 0 && a.release_at >= 0 && a.done_at >= a.release_at)
                plan = (a.set_at - a.sent_at) - (a.done_at - a.release_at);
        }
        return t;
    }

    //! 13. AN EDIT MEETING WRITE COMPLETION (D3 7.1): a change lands on the
    //! clock the input record's write completes, read off the change
    //! (amr_set_w) and the done (mrec_done_w) themselves. That clock's done
    //! clears the input record's dirty bit unless a change names the record
    //! on it, and must keep every other record's change. So an ADD naming
    //! the input record must win, and the record be written again; and an
    //! output change must keep its record dirty, and the output record be
    //! written. Every try must end on the window of its lists
    void maprec_edit_at_done_section(const MaprecCtx& x) {
        const MaprecChange put_back{0x002C, 0x000E, maprec_aim_mapping(), 0, x.area_saved};
        const MaprecRec rec = maprec_input_rec(x);
        const MaprecTally in = maprec_aim_tries("edit at write completion", x, rec, put_back, false, 2);
        ck("[MAPREC] edit at write completion: every REMOVE's write held on its last byte (premise)",
           static_cast<unsigned long>(in.held == in.tries), 1);
        ck("[MAPREC] edit at write completion: an ADD's change landed on the clock "
           "its record's write completed (premise)", static_cast<unsigned long>(in.hit), 1);
        ck("[MAPREC] edit at write completion: the window ends on the saved list "
           "after every try", static_cast<unsigned long>(in.ended == in.tries), 1);
        ck("[MAPREC] edit at write completion: that clock's edge leaves the input record dirty, "
           "and no other", static_cast<unsigned long>(in.hit && in.dirty_on_hit == 1u), 1);
        ck("[MAPREC] edit at write completion: every try writes the input record twice, for the "
           "REMOVE and the ADD", static_cast<unsigned long>(in.miscounted), 0);
        MaprecChange other{0x002D, 0x000F, maprec_out_mapping(), amr_out_bit(), {}};
        const bool framed = maprec_window_of(maprec_without(x.in_saved, maprec_aim_mapping()),
                                             maprec_without(x.out_saved, other.set), &other.window);
        const MaprecTally out = maprec_aim_tries("edit at write completion, an output change", x,
                                                 rec, other, true, 1);
        const char* p = "[MAPREC] edit at write completion, an output change: ";
        ck((std::string(p) + "every input write held on its last byte (premise)").c_str(),
           static_cast<unsigned long>(out.held == out.tries), 1);
        ck((std::string(p) + "it landed on the clock the input record's write completed "
            "(premise)").c_str(), static_cast<unsigned long>(out.hit), 1);
        ck((std::string(p) + "the window ends on both new lists, the pend fallen, after "
            "every try").c_str(), static_cast<unsigned long>(framed && out.ended == out.tries), 1);
        ck((std::string(p) + "that clock's edge leaves the output record dirty, and no other").c_str(),
           static_cast<unsigned long>(out.hit && out.dirty_on_hit == (1u << amr_out_bit())), 1);
        ck((std::string(p) + "every try writes the input record once, until no record is "
            "dirty").c_str(), static_cast<unsigned long>(out.miscounted), 0);
    }

    //! the checks of one aim at the done of record `r`'s write, under `p`:
    //! its premises, that every try ends on its window (`framed`: the
    //! window was framed), that the hit's edge leaves `w.dirty` alone dirty,
    //! and that every try writes `r` `w.writes` times
    void maprec_grade_done_aim(const std::string& p, const MaprecRec& r, const MaprecTally& t,
                               const MaprecWant& w, bool framed) {
        const std::string rec = r.name;
        ck((p + "every " + rec + " write held on its last byte (premise)").c_str(),
           static_cast<unsigned long>(t.held == t.tries), 1);
        ck((p + "the change landed on the clock the " + rec + " record's write completed "
            "(premise)").c_str(), static_cast<unsigned long>(t.hit), 1);
        ck((p + "the window ends on its lists after every try").c_str(),
           static_cast<unsigned long>(framed && t.ended == t.tries), 1);
        ck((p + "that clock's edge leaves " + (w.dirty == 1u ? "the input" : "the output")
            + " record dirty, and no other").c_str(),
           static_cast<unsigned long>(t.hit && t.dirty_on_hit == w.dirty), 1);
        ck((p + "every try writes the " + rec + " record " + w.said).c_str(),
           static_cast<unsigned long>(t.miscounted), 0);
    }

    //! 13, ON THE OUTPUT RECORD: case 13 again with the output record's
    //! write held on its last byte, so the change lands on that record's
    //! own done. The done tests the change against the record in hand: an
    //! ADD naming the output record must win, and the record be written
    //! again; an input change must keep its own bit and leave the done to
    //! clear the output record's
    void maprec_edit_at_output_done_section(const MaprecCtx& x) {
        const MaprecRec r = maprec_output_rec(x);
        const MaprecChange put_back{0x002C, r.ty, r.first, r.bit, x.area_saved};
        const char* tag = "edit at the output record's write completion";
        const MaprecTally own = maprec_aim_tries(tag, x, r, put_back, false, 2);
        maprec_grade_done_aim(std::string("[MAPREC] ") + tag + ": ", r, own,
                              {1u << r.bit, 2, "twice, for the REMOVE and the ADD"}, true);
        MaprecChange in{0x002D, 0x000E, maprec_aim_mapping(), 0, {}};
        const bool framed = maprec_window_of(maprec_without(x.in_saved, in.set),
                                             maprec_without(x.out_saved, r.first), &in.window);
        const std::string tag_in = std::string(tag) + ", an input change";
        const MaprecTally other = maprec_aim_tries(tag_in.c_str(), x, r, in, true, 1);
        maprec_grade_done_aim("[MAPREC] " + tag_in + ": ", r, other,
                              {1u, 1, "once, until no record is dirty"}, framed);
    }

    //! one restore whose input record's last beat is held and then answered,
    //! in clocks of nm_cycle: the deadline clock D on which its wait expires,
    //! when the bench answered, and the first clock the beat's byte reached
    //! the engine (mrec_rvalid_w); on D, the byte count and the wait count;
    //! and whether D's edge took the engine to its roll-back, with the abort
    struct MaprecLane {
        long expire_at = -1;
        long release_at = -1;
        long rvalid_at = -1;
        uint32_t bytes_on_d = 0;
        uint32_t wait_on_d = 0;
        bool rolled_back_on_d = false;
    };

    //! with the wait count at its bound: the clock D on which it passes the
    //! bound, the clock after the next tick, which comes when the
    //! millisecond counter wraps
    long maprec_deadline_clock() {
        const long ms = dut->rootp->milan_datapath__DOT__amr_ms_r;
        return nm_cycle + (kMapMs - ms) % kMapMs + 1;
    }

    //! clock the held beat's answer: answer on clock expire_at - `lead`, and
    //! record what reaches the engine on D and on the clock after
    void maprec_answer_the_lane(MaprecLane* r, long lead) {
        for (long c = 0; c < 4 * kMapMs && (r->rvalid_at < 0 || nm_cycle <= r->expire_at + 1); c++) {
            const long now = nm_cycle;
            if (r->release_at < 0 && now >= r->expire_at - lead) {
                nm_rwait = 0;
                r->release_at = now;
            }
            if (now == r->expire_at) {
                r->bytes_on_d = dut->rootp->milan_datapath__DOT__g_af_amr__DOT__u_map_records__DOT__amr_bi_r;
                r->wait_on_d = amr_wait_ms();
            }
            if (r->rvalid_at < 0 && dut->rootp->milan_datapath__DOT__mrec_rvalid_w) r->rvalid_at = now;
            step();
            if (now == r->expire_at)
                r->rolled_back_on_d = amr_state() == AmrSt::kRb
                                      && dut->rootp->milan_datapath__DOT__amr_abort_r;
        }
    }

    //! hold the beat that carries the input record's last byte until the
    //! wait reaches the specified bound, then answer it `lead` clocks
    //! before D; the restore is clocked to its end
    MaprecLane maprec_hold_the_last_lane(const MaprecCtx& x, long lead) {
        MaprecLane r;
        const uint32_t lane = (NVM_AREA_BASE + x.off60 + x.len60 - 1u) & ~7u;
        nmem = x.area_saved;
        nm_rslow_lo = lane;
        nm_rslow_hi = lane + 8;
        nm_rslow_cyc = kHoldForever;
        maprec_cut_the_power();
        axi_write(kPpCtrl, axi_read(kPpCtrl) | 0x2u);
        const bool held = maprec_clock_until([&] {
            return nm_busy && nm_cur == lane && nm_rwait > 0 && amr_state() == AmrSt::kRrd; },
            6000000) && maprec_clock_until([&] { return amr_wait_ms() == kRsWaitMs; },
                                           (kRsWaitMs + 2) * kMapMs);
        nm_rslow_lo = nm_rslow_hi = 0;
        if (held) {
            r.expire_at = maprec_deadline_clock();
            maprec_answer_the_lane(&r, lead);
        }
        maprec_clock_until([this] { return !dut->rootp->milan_datapath__DOT__amr_rs_hold_r; },
                           6000000);
        for (int c = 0; c < 64; c++) step();
        return r;
    }

    //! 14. EXPIRY AT THE LAST BEAT (D3 8.6): the beat holding the input
    //! record's last two bytes answers on the very clock D its 20 ms wait
    //! expires. A byte reaching the engine on D is progress, so the walk
    //! goes on and both lists come back. One clock later D's edge has taken
    //! the engine to its roll-back, with the abort, and the byte reaches it
    //! on D + 1: every map rolls back and the restore fails. The first try
    //! measures how long the memory's answer takes to reach the engine;
    //! each next try aims with it
    void maprec_last_lane_section(const MaprecCtx& x) {
        const uint32_t last_beat_byte = ((NVM_AREA_BASE + x.off60 + x.len60 - 1u) & ~7u)
                                        - (NVM_AREA_BASE + x.off60);
        long lead = kMapMs / 2;
        bool hit = false;
        for (int k = 0; k < kAimTries && !hit; k++) {
            const MaprecLane r = maprec_hold_the_last_lane(x, lead);
            printf("  [i]    expiry at the last beat, try %d: answered %s, at the engine %s clocks "
                   "after the deadline clock, byte count %u, wait count %u\n", k + 1,
                   maprec_after(r.release_at, r.expire_at).c_str(),
                   maprec_after(r.rvalid_at, r.expire_at).c_str(), r.bytes_on_d, r.wait_on_d);
            hit = r.expire_at >= 0 && r.rvalid_at == r.expire_at && r.bytes_on_d == last_beat_byte
                  && r.wait_on_d == kRsWaitMs + 1;
            if (r.rvalid_at >= 0 && r.release_at >= 0) lead = r.rvalid_at - r.release_at;
        }
        ck("[MAPREC] expiry at the last beat: its first byte reached the engine on the "
           "clock its 20 ms wait expired (premise)", static_cast<unsigned long>(hit), 1);
        maprec_grade_both("expiry at the last beat, on the deadline clock", x.in_saved, x.out_saved);
        maprec_grade_stat("expiry at the last beat, on the deadline clock", false, false);
        const MaprecLane late = maprec_hold_the_last_lane(x, lead - 1);
        printf("  [i]    expiry at the last beat, one clock late: at the engine %s clocks after "
               "the deadline clock, rolled back on it %d\n",
               maprec_after(late.rvalid_at, late.expire_at).c_str(), late.rolled_back_on_d ? 1 : 0);
        ck("[MAPREC] expiry at the last beat, one clock late: the deadline clock's edge rolled "
           "the walk back, and the byte reached the engine on the next clock",
           static_cast<unsigned long>(late.expire_at >= 0 && late.rolled_back_on_d
                                      && late.rvalid_at == late.expire_at + 1), 1);
        maprec_grade_both("expiry at the last beat, one clock late", x.in_id, x.out_id);
        maprec_grade_stat("expiry at the last beat, one clock late", true, false);
    }

    //! the deadline of one record write's wait, as the bench derives it
    //! without the engine's own count: the clock A on which the engine last
    //! had a byte of the record accepted, the writer's millisecond phase on
    //! A, and from them the deadline clock D. The accept is progress, so
    //! A's edge starts the wait at 0; each tick after A adds one, and the
    //! wait expires on the clock it holds 1,001, one tick past its bound so
    //! that it never ends early (the comment on AMR_MEM_TMO_MS_P in
    //! milan_datapath.sv): the clock after the 1,001st tick
    struct MaprecDeadline {
        long last_byte_at = -1;
        long phase = 0;
        long d = -1;
    };

    //! the engine has a byte of the record accepted on this clock
    bool amr_byte_accepted() {
        return amr_state() == AmrSt::kWstr && dut->rootp->milan_datapath__DOT__mrec_wready_w;
    }

    //! the deadline clock of a wait whose count restarts on the edge of
    //! clock `at`, the writer's millisecond phase `phase` on that clock: the
    //! tick register is high on the clock after the counter's last phase,
    //! and the wait expires on the clock after its 1,001st tick
    static long maprec_deadline_of(long at, long phase) {
        const long first_tick = at + 1 + (kMapMs - 1 - phase) % kMapMs;
        return first_tick + static_cast<long>(kMemWaitMs) * kMapMs + 1;
    }

    //! note a byte accepted on this clock: its edge restarts the wait, so
    //! the deadline moves with it
    void maprec_note_accept(MaprecDeadline* dl) {
        if (!amr_byte_accepted()) return;
        dl->last_byte_at = nm_cycle;
        dl->phase = dut->rootp->milan_datapath__DOT__amr_ms_r;
        dl->d = maprec_deadline_of(nm_cycle, dl->phase);
    }

    //! the writer's attempts, which step() keeps on every clock while the
    //! watch is armed. Each failure (an edge into the back-off) with whether
    //! it aborted, each relatch (an edge into WLAT), each request raised
    //! with the deadline clock of its wait for the grant, which restarts on
    //! the request's edge as on a byte's accept, each request's fall (the
    //! face's contract holds a request up to its grant), and the first edges that
    //! raised the alarm and cleared the record's dirty bit: each at the
    //! clock whose edge made it, the watch reading one clock on. Each grant
    //! at the clock it is offered on
    struct MaprecAttempts {
        bool armed = false;
        uint32_t dirty_bit = 0;
        AmrSt was = AmrSt::kBoot;
        long phase = 0;           //! the millisecond phase on the clock of the next edge
        bool req = false;
        std::vector<long> fails;
        std::vector<bool> aborted;
        std::vector<long> relatches;
        std::vector<long> requests;
        std::vector<long> request_d;
        std::vector<long> request_ends;
        std::vector<long> grants;
        long alarm_rose = -1;
        long dirty_fell = -1;
    };
    MaprecAttempts maprec_attempts;

    //! arm the watch on this clock, the record of `dirty_bit` dirty
    void maprec_attempts_arm(uint32_t dirty_bit) {
        maprec_attempts = MaprecAttempts();
        maprec_attempts.dirty_bit = dirty_bit;
        maprec_attempts.was = amr_state();
        maprec_attempts.phase = dut->rootp->milan_datapath__DOT__amr_ms_r;
        maprec_attempts.req = dut->rootp->milan_datapath__DOT__amr_req_r;
        maprec_attempts.armed = true;
    }

    void maprec_attempts_step() {
        MaprecAttempts& a = maprec_attempts;
        const long edge = nm_cycle - 1;
        const AmrSt now = amr_state();
        const bool req = dut->rootp->milan_datapath__DOT__amr_req_r;
        if (now == AmrSt::kWback && a.was != AmrSt::kWback) {
            a.fails.push_back(edge);
            a.aborted.push_back(dut->rootp->milan_datapath__DOT__amr_abort_r);
        }
        if (now == AmrSt::kWlat && a.was != AmrSt::kWlat) a.relatches.push_back(edge);
        if (!req && a.req) a.request_ends.push_back(edge);
        if (req && !a.req) {
            a.requests.push_back(edge);
            a.request_d.push_back(maprec_deadline_of(edge, a.phase));
        }
        if (dut->rootp->milan_datapath__DOT__mrec_gnt_w) a.grants.push_back(nm_cycle);
        if (a.alarm_rose < 0 && amr_alarm_out()) a.alarm_rose = edge;
        if (a.dirty_fell < 0 && !(amr_dirty() & a.dirty_bit)) a.dirty_fell = edge;
        a.was = now;
        a.req = req;
        a.phase = dut->rootp->milan_datapath__DOT__amr_ms_r;
    }

    //! the first of the clocks in `lists` after clock `f`, or -1
    static long maprec_first_after(long f, std::initializer_list<const std::vector<long>*> lists) {
        long first = -1;
        for (const std::vector<long>* l : lists) {
            const auto it = std::upper_bound(l->begin(), l->end(), f);
            if (it != l->end() && (first < 0 || *it < first)) first = *it;
        }
        return first;
    }

    //! of the first `owed` failures, those whose next attempt came early: a
    //! relatch, a request or a grant less than 500 ms after the failure's
    //! edge (DR2c, D3 6.1), or none at all
    static long maprec_early_retries(const MaprecAttempts& a, size_t owed) {
        long early = 0;
        for (size_t i = 0; i < owed; i++) {
            const long f = i < a.fails.size() ? a.fails[i] : -1;
            const long next = f < 0 ? -1 : maprec_first_after(f, {&a.relatches, &a.requests, &a.grants});
            if (next < 0 || next - f < 500 * kMapMs) early++;
        }
        return early;
    }

    //! clock until the writer waits in state `in` on a held lane, noting
    //! each byte accepted; whether it got there within `budget` clocks with
    //! a deadline
    bool maprec_wait_on_the_held_lane(MaprecDeadline* dl, AmrSt in, long budget) {
        return maprec_clock_until([&] {
            maprec_note_accept(dl);
            return amr_state() == in && nm_wpend && nm_wwait > 0; }, budget) && dl->d >= 0;
    }

    //! the writer's wait expired on this clock: the engine is in its
    //! back-off with the abort, as the expiry's edge leaves it
    bool amr_write_expired() {
        return amr_state() == AmrSt::kWback && dut->rootp->milan_datapath__DOT__amr_abort_r;
    }

    //! what the memory holds of the input record's write in cases 17 and
    //! 19, and so what the engine waits on: the commit of the last byte's
    //! lane, so it waits in WWAIT on the done; or the commit of the
    //! second-last byte's (the backend writes one byte a lane), so it waits
    //! in WSTR on its last byte's accept. On a hit, D's edge takes the
    //! writer where that answer leads
    struct MaprecHeld {
        const char* tag;            //! the case's name in its checks
        const char* answer;         //! what reaches the engine
        uint32_t back;              //! the held byte, counted back from the record's last
        AmrSt waits_in;
        AmrSt progress_to;
        const char* progress_text;  //! where the hit's edge takes the writer, in words
        bool dirty_after;           //! whether the record is still dirty after it
        bool done() const { return waits_in == AmrSt::kWwait; }
    };
    static MaprecHeld maprec_held_done() {
        return {"expiry at the record's last byte", "the done", 0, AmrSt::kWwait, AmrSt::kSvc,
                "to service with no abort, the record clean", false};
    }
    static MaprecHeld maprec_held_accept() {
        return {"expiry at the last byte's accept", "the last byte's accept", 1, AmrSt::kWstr,
                AmrSt::kWwait, "to the wait on its done with no abort, the record still dirty", true};
    }
    //! the held answer reaches the engine on this clock
    bool maprec_answer_reached(const MaprecHeld& h) {
        return h.done() ? static_cast<bool>(dut->rootp->milan_datapath__DOT__mrec_done_w)
                        : amr_byte_accepted();
    }

    //! one write of the input record whose lane the memory holds and then
    //! gives, in clocks of nm_cycle: its deadline, when the bench let the
    //! lane go, the first clock the answer reached the engine, and the
    //! clock whose edge took the writer to its back-off with the abort.
    //! After D's edge, the writer's state, abort, dirty bits and alarm, each
    //! on its own, and on D the engine's own wait count, printed only. Then
    //! the record's writes, each at its first byte's clock, whether the
    //! writer went quiet, and then whether the window held its lists and
    //! the alarm
    struct MaprecWriteWait {
        MaprecDeadline dl;
        uint32_t dirty_bit = 0;
        long release_at = -1;
        long answer_at = -1;
        long expired_at = -1;
        AmrSt state_after_d = AmrSt::kBoot;
        bool abort_after_d = false;
        uint32_t dirty_after_d = 0;
        bool alarm_after_d = false;
        uint32_t wait_on_d = 0;
        std::vector<long> writes;
        MaprecAttempts attempts;
        bool quiet = false;
        bool ended = false;
        bool alarm = false;
    };

    //! what D's edge left of the writer, read on the clock after D
    void maprec_note_after_d(MaprecWriteWait* w) {
        w->state_after_d = amr_state();
        w->abort_after_d = dut->rootp->milan_datapath__DOT__amr_abort_r;
        w->dirty_after_d = amr_dirty();
        w->alarm_after_d = amr_alarm_out();
    }

    //! let the held lane go on clock D - `lead`, the deadline following
    //! each byte accepted until then, and record what reaches the engine to
    //! the clock after D, and on to the answer when it is later
    void maprec_answer_the_write(MaprecWriteWait* w, const MaprecHeld& h, long lead) {
        while (nm_cycle <= w->dl.d + 1 || (w->answer_at < 0 && nm_cycle <= w->dl.d + 4 * kMapMs)) {
            const long now = nm_cycle;
            if (w->release_at < 0) maprec_note_accept(&w->dl);
            const long d = w->dl.d;
            if (w->release_at < 0 && now >= d - lead) {
                nm_wwait = 0;
                w->release_at = now;
            }
            if (now == d) w->wait_on_d = amr_wait_ms();
            if (w->answer_at < 0 && w->release_at >= 0 && maprec_answer_reached(h)) w->answer_at = now;
            step();
            if (w->expired_at < 0 && amr_write_expired()) w->expired_at = now;
            if (now == d) maprec_note_after_d(w);
        }
    }

    //! boot the saved window and REMOVE one input mapping, with the input
    //! record's write held as `h` holds it; let it go `lead` clocks before
    //! the deadline clock, then clock until no record is dirty, and compare
    //! the window with `want`
    MaprecWriteWait maprec_hold_the_write(const MaprecCtx& x, const MaprecHeld& h, long lead,
                                          const std::vector<uint8_t>& want) {
        MaprecWriteWait w;
        const MaprecRec r = maprec_input_rec(x);
        w.dirty_bit = 1u << r.bit;
        nmem = x.area_saved;
        maprec_power_cycle(h.tag, false);
        maprec_count_writes(r);
        nm_whold_addr = NVM_AREA_BASE + r.off + r.len - 1 - h.back;
        const bool held = maprec_edit(0x002D, r.ty, r.first) == 0
                          && maprec_wait_on_the_held_lane(&w.dl, h.waits_in, 2000 * kMapMs);
        nm_whold_addr = 0xFFFFFFFFu;
        //! armed on the held lane, so on the record dirty
        if (held) maprec_attempts_arm(w.dirty_bit);
        if (held) maprec_answer_the_write(&w, h, lead);
        nm_wwait = 0;
        //! long enough for a give-up after two more attempts, each ended by
        //! its 1,000 ms wait for a grant
        maprec_writes_to_quiet(4000);
        maprec_attempts.armed = false;
        w.attempts = maprec_attempts;
        w.quiet = amr_dirty() == 0;
        w.writes = nm_watch_hits;
        w.ended = nmem == want;
        w.alarm = amr_alarm_out();
        return w;
    }

    void maprec_print_write_wait(const MaprecHeld& h, const char* tag, const MaprecWriteWait& w) {
        printf("  [i]    %s, %s: the deadline clock %s clocks after the last byte accepted; let go "
               "%s, at the engine %s, expired %s clocks after the deadline clock; wait count %u on "
               "it; %zu write(s), quiet %d, the new list %d, alarm %d\n", h.tag, tag,
               maprec_after(w.dl.d, w.dl.last_byte_at).c_str(),
               maprec_after(w.release_at, w.dl.d).c_str(), maprec_after(w.answer_at, w.dl.d).c_str(),
               maprec_after(w.expired_at, w.dl.d).c_str(), w.wait_on_d, w.writes.size(),
               w.quiet ? 1 : 0, w.ended ? 1 : 0, w.alarm ? 1 : 0);
        for (long at : w.writes) printf("  [i]      a write at %s clocks after the deadline clock\n",
                                        maprec_after(at, w.dl.d).c_str());
        maprec_print_attempts(h.tag, w.attempts);
    }

    //! the attempts the watch saw after a failure, each clock after the
    //! failure before it
    void maprec_print_attempts(const char* tag, const MaprecAttempts& a) {
        if (a.fails.empty()) return;
        for (size_t i = 0; i < a.fails.size(); i++) {
            const long f = a.fails[i];
            const long rl = maprec_first_after(f, {&a.relatches});
            const long rq = maprec_first_after(f, {&a.requests});
            const long rf = maprec_first_after(f, {&a.request_ends});
            const long gn = maprec_first_after(f, {&a.grants});
            const auto it = std::upper_bound(a.requests.begin(), a.requests.end(), f);
            const long d = it == a.requests.end() ? -1 : a.request_d[it - a.requests.begin()];
            printf("  [i]      %s: failure %zu (abort %d); then relatch %s, request %s, its fall %s, grant %s "
                   "clocks after it, the request's deadline clock %s\n", tag, i + 1, a.aborted[i] ? 1 : 0,
                   maprec_after(rl, f).c_str(), maprec_after(rq, f).c_str(), maprec_after(rf, f).c_str(),
                   maprec_after(gn, f).c_str(), maprec_after(d, f).c_str());
        }
        printf("  [i]      %s: the alarm rose and the record's dirty bit fell on the edges %s and %s "
               "clocks after the last failure\n", tag, maprec_after(a.alarm_rose, a.fails.back()).c_str(),
               maprec_after(a.dirty_fell, a.fails.back()).c_str());
    }

    //! the checks of cases 17 and 19 on the try whose answer reached the
    //! engine on D
    void maprec_grade_answer_on_d(const MaprecHeld& h, const MaprecWriteWait& w, bool hit,
                                  bool framed) {
        const std::string p = std::string("[MAPREC] ") + h.tag + ", on the deadline clock: ";
        ck((p + "the wait never expired").c_str(), static_cast<unsigned long>(hit && w.expired_at < 0), 1);
        ck((p + "its edge took " + h.answer + " as progress, " + h.progress_text + " and no "
            "alarm").c_str(),
           static_cast<unsigned long>(hit && w.state_after_d == h.progress_to && !w.abort_after_d
                                      && w.dirty_after_d == (h.dirty_after ? w.dirty_bit : 0u)
                                      && !w.alarm_after_d), 1);
        ck((p + h.answer + " is progress, so no abort, one write of the new list and no "
            "alarm").c_str(),
           static_cast<unsigned long>(hit && w.writes.size() == 1 && framed && w.quiet && w.ended
                                      && !w.alarm), 1);
    }

    //! case 19's two attempts after D: each a request with no grant, up
    //! until its expiry and ended by it, both on the deadline clock of its
    //! own request; a request withdrawn early could not take a face freed
    //! meanwhile, though the writer waits on
    static bool maprec_ungranted_retries(const MaprecAttempts& a) {
        if (a.fails.size() != 3 || a.requests.size() != 2 || a.request_ends.size() != 2
            || !a.grants.empty()) return false;
        for (size_t i = 0; i < 2; i++) {
            if (a.requests[i] <= a.fails[i] || a.request_ends[i] != a.request_d[i]
                || a.fails[i + 1] != a.request_d[i] || !a.aborted[i + 1])
                return false;
        }
        return true;
    }

    //! the checks of cases 17 and 19 on the try answered one clock after
    //! D: the done then reaches the writer in its back-off, and a last byte
    //! is never taken. A done ends the abandoned write, so the record is
    //! written again, its relatch 500 ms or more after the failure. A write
    //! abandoned before its last byte stays open in the backend, and the
    //! arbiter drains it until the backend ends it (KL_pp_shadow, D3 6.4):
    //! each of the two later attempts relatches 500 ms or more after the
    //! last failure, requests, is never granted and ends by its own wait
    //! for the grant, and the third failure gives the record up
    void maprec_grade_answer_after_d(const MaprecHeld& h, const MaprecWriteWait& w, bool framed) {
        const std::string p = std::string("[MAPREC] ") + h.tag + ", one clock late: ";
        const long waited = w.expired_at - w.dl.last_byte_at;
        const long bound = static_cast<long>(kMemWaitMs) * kMapMs;
        const bool answer_late = h.done() ? w.answer_at == w.dl.d + 1 : w.answer_at < 0;
        ck((p + "the deadline clock's edge took the writer to its back-off with the abort, and "
            + (h.done() ? "the done reached it on the next clock" : "its last byte was never taken")).c_str(),
           static_cast<unsigned long>(w.dl.d >= 0 && w.expired_at == w.dl.d && answer_late
                                      && w.state_after_d == AmrSt::kWback && w.abort_after_d), 1);
        ck((p + "the wait expired more than 1,000 ms after the last byte accepted, and within the "
            "millisecond after").c_str(),
           static_cast<unsigned long>(w.expired_at >= 0 && waited > bound
                                      && waited <= bound + kMapMs + 1), 1);
        const MaprecAttempts& a = w.attempts;
        if (!h.done()) {
            const long give_up = a.fails.size() == 3 ? a.fails[2] + 1 : -1;
            ck((p + "the abandoned write holds the device face: two more attempts, each a request "
                "never granted and ended by its expiry on the deadline clock of its own request").c_str(),
               static_cast<unsigned long>(maprec_ungranted_retries(a)), 1);
            ck((p + "each next attempt relatched 500 ms or more after the last failure, with no "
                "request or grant before it").c_str(),
               static_cast<unsigned long>(maprec_early_retries(a, 2)), 0);
            ck((p + "the third failure gives the record up: the record dirty and no alarm to its edge, "
                "then the alarm, nothing dirty, no fourth attempt and one write in all").c_str(),
               static_cast<unsigned long>(give_up >= 0 && a.alarm_rose == give_up && a.dirty_fell == give_up
                                          && a.relatches.size() == 2 && w.writes.size() == 1 && w.quiet
                                          && w.alarm), 1);
            return;
        }
        ck((p + "the writer relatched 500 ms or more after the failure, with no request or grant "
            "before it").c_str(),
           static_cast<unsigned long>(a.fails.size() == 1 && maprec_early_retries(a, 1) == 0), 1);
        ck((p + "the record is written again with the new list and no alarm").c_str(),
           static_cast<unsigned long>(w.writes.size() == 2 && framed && w.quiet && w.ended && !w.alarm), 1);
    }

    //! 17. EXPIRY AT THE RECORD'S LAST BYTE, and 19. EXPIRY AT THE LAST
    //! BYTE'S ACCEPT (D3 18.4; the writer's bound, the port's
    //! T-NVM-PORT-DEADLINE, for which every event of the device restarts
    //! the wait): the input record's write is held as `h` holds it, and the
    //! answer, its done (17) or its last byte's accept (19), reaches the
    //! engine on the very clock D its 1,000 ms wait expires, D derived by
    //! the bench from the last byte accepted and the millisecond phase. An
    //! answer on D is progress: the wait never expires, and D's edge takes
    //! the writer on with no abort and no alarm, after that one write. One
    //! clock later, D's edge and none before has taken the writer to its
    //! back-off with the abort, more than 1,000 ms after the last byte
    //! accepted: a failure. After the done (17) the record is written again
    //! no sooner than 500 ms after D, still with no alarm; a write whose
    //! last byte was never taken (19) holds the device face, and the record
    //! is given up with the alarm. The first try measures how long
    //! the memory's answer takes to reach the engine; each next try aims
    //! with it
    void maprec_write_expiry_section(const MaprecCtx& x, const MaprecHeld& h) {
        const MapSet in_left = maprec_without(x.in_saved, maprec_aim_mapping());
        std::vector<uint8_t> want;
        const bool framed = maprec_window_of(in_left, x.out_saved, &want);
        long lead = kMapMs / 2;
        bool hit = false;
        MaprecWriteWait w;
        for (int k = 0; k < kAimTries && !hit; k++) {
            w = maprec_hold_the_write(x, h, lead, want);
            maprec_print_write_wait(h, ("try " + std::to_string(k + 1)).c_str(), w);
            hit = w.dl.d >= 0 && w.answer_at == w.dl.d;
            if (w.answer_at >= 0 && w.release_at >= 0) lead = w.answer_at - w.release_at;
        }
        ck((std::string("[MAPREC] ") + h.tag + ": " + h.answer + " reached the engine on the clock "
            "its 1,000 ms wait expired (premise)").c_str(), static_cast<unsigned long>(hit), 1);
        maprec_grade_answer_on_d(h, w, hit, framed);
        maprec_grade_both((std::string(h.tag) + ", on the deadline clock").c_str(), in_left, x.out_saved);
        const MaprecWriteWait late = maprec_hold_the_write(x, h, lead - 1, want);
        maprec_print_write_wait(h, "one clock late", late);
        maprec_grade_answer_after_d(h, late, framed);
        maprec_grade_both((std::string(h.tag) + ", one clock late").c_str(), in_left, x.out_saved);
    }

    //! case 18's watch, which step() keeps on every clock while it is
    //! armed: the alarm and the dirty bits against the levels the bench
    //! expects (the record dirty and no alarm to the give-up's edge, then
    //! the alarm and nothing dirty), the maps against the REMOVE's, and the
    //! dones that reach the engine. Read after each edge, so on each clock
    struct MaprecExpiryWatch {
        bool armed = false;
        uint32_t dirty_bit = 0;
        uint64_t maps = 0;
        long give_up_edge = -1;   //! the clock whose edge gives the record up, once known
        long clocks = 0;
        long level_misses = 0;
        long map_moves = 0;
        long dones = 0;
    };
    MaprecExpiryWatch maprec_expiry_watch;
    void maprec_expiry_watch_step() {
        MaprecExpiryWatch& w = maprec_expiry_watch;
        const bool given = w.give_up_edge >= 0 && nm_cycle > w.give_up_edge;
        if (amr_alarm_out() != given || amr_dirty() != (given ? 0u : w.dirty_bit)) w.level_misses++;
        if (maprec_maps_word() != w.maps) w.map_moves++;
        if (dut->rootp->milan_datapath__DOT__mrec_done_w) w.dones++;
        w.clocks++;
    }

    //! one attempt of case 18: its deadline, the clock whose edge took the
    //! writer to its back-off with the abort, and the clock the memory had
    //! committed the held lane
    struct MaprecExpiry {
        MaprecDeadline dl;
        long expired_at = -1;
        long drained_at = -1;
    };

    //! clock until the writer waits on the held done, then to the deadline
    //! clock D the bench derives, noting the expiry. The bench answers on
    //! D + 1 whatever the engine did, and clocks until the memory has
    //! committed the held lane, so the next attempt finds the lane free.
    //! The third attempt's back-off clock, D + 1, is the give-up's
    MaprecExpiry maprec_expire_one_write(bool third) {
        MaprecExpiry e;
        if (!maprec_wait_on_the_held_lane(&e.dl, AmrSt::kWwait, 2000 * kMapMs)) return e;
        if (third) maprec_expiry_watch.give_up_edge = e.dl.d + 1;
        while (nm_cycle <= e.dl.d) {
            const long now = nm_cycle;
            step();
            if (e.expired_at < 0 && amr_write_expired()) e.expired_at = now;
        }
        nm_wwait = 0;
        if (maprec_clock_until([this] { return !nm_wpend; }, 4 * kMapMs)) e.drained_at = nm_cycle;
        return e;
    }

    //! case 18's attempts that miss: an expiry not on its own deadline
    //! clock, a held lane not drained before the next write began, and of
    //! the first two failures, one whose next attempt relatched, requested
    //! or was granted within 500 ms of it
    struct MaprecExpiryMisses {
        long off_deadline = 0;
        long undrained = 0;
        long early = 0;
    };
    static MaprecExpiryMisses maprec_expiry_misses(const std::vector<MaprecExpiry>& tries,
                                                   const std::vector<long>& writes,
                                                   const MaprecAttempts& a) {
        MaprecExpiryMisses m;
        for (size_t i = 0; i < tries.size(); i++) {
            const MaprecExpiry& e = tries[i];
            const bool next = i + 1 < writes.size();
            if (e.dl.d < 0 || e.expired_at != e.dl.d) m.off_deadline++;
            if (e.drained_at < 0 || (next && writes[i + 1] <= e.drained_at)) m.undrained++;
        }
        m.early = maprec_early_retries(a, 2);
        return m;
    }

    //! 18. THREE WRITES ENDED BY EXPIRY (DR2c, D3 18.4): every write of the
    //! input record is held on its last byte. Each attempt's wait expires
    //! on its own deadline clock, which the bench derives from that write's
    //! last byte, and the bench answers the held lane on the clock after,
    //! in the back-off, then lets it drain before the next attempt. Each
    //! expiry abandons its write, so the backend drains the done and none
    //! reaches the engine; each next attempt starts 500 ms or more after
    //! the last expiry; the third gives the record up with the alarm, and
    //! to 1,000 ms past it, where a fourth attempt would have begun after
    //! its back-off, there is none. On every clock the record is dirty with
    //! no alarm until the give-up's edge, then the alarm and nothing dirty,
    //! and the maps hold the REMOVE
    void maprec_expiring_writes_section(const MaprecCtx& x) {
        const std::string p = "[MAPREC] three writes ended by expiry: ";
        const MaprecRec r = maprec_input_rec(x);
        nmem = x.area_saved;
        maprec_power_cycle("three writes ended by expiry", false);
        maprec_count_writes(r);
        nm_whold_addr = NVM_AREA_BASE + r.off + r.len - 1;
        ck((p + "REMOVE one SPI 0 mapping SUCCESS (premise)").c_str(),
           static_cast<unsigned long>(maprec_edit(0x002D, r.ty, r.first)), 0);
        maprec_expiry_watch = MaprecExpiryWatch();
        maprec_expiry_watch.dirty_bit = 1u << r.bit;
        maprec_expiry_watch.maps = maprec_maps_word();
        maprec_expiry_watch.armed = true;
        maprec_attempts_arm(1u << r.bit);
        std::vector<MaprecExpiry> tries;
        for (int i = 0; i < 3; i++) tries.push_back(maprec_expire_one_write(i == 2));
        const long end = tries[2].dl.d + 1000 * kMapMs;
        while (tries[2].dl.d >= 0 && nm_cycle < end) step();
        const bool watched = tries[2].dl.d >= 0 && nm_cycle >= end;
        const MaprecExpiryWatch w = maprec_expiry_watch;
        maprec_expiry_watch.armed = false;
        maprec_attempts.armed = false;
        nm_whold_addr = 0xFFFFFFFFu;
        nm_watch_addr = 0xFFFFFFFFu;
        const MaprecExpiryMisses m = maprec_expiry_misses(tries, nm_watch_hits, maprec_attempts);
        printf("  [i]    three writes ended by expiry: %zu write(s), expiries %s, %s and %s clocks after "
               "their deadline clocks, %ld done(s) at the engine, alarm %d, %ld clock(s) watched\n",
               nm_watch_hits.size(), maprec_after(tries[0].expired_at, tries[0].dl.d).c_str(),
               maprec_after(tries[1].expired_at, tries[1].dl.d).c_str(),
               maprec_after(tries[2].expired_at, tries[2].dl.d).c_str(), w.dones,
               amr_alarm_out() ? 1 : 0, w.clocks);
        maprec_print_attempts("three writes ended by expiry", maprec_attempts);
        ck((p + "three attempts, each ended by its expiry, then the alarm and no fourth").c_str(),
           static_cast<unsigned long>(watched && nm_watch_hits.size() == 3 && m.off_deadline == 0
                                      && amr_alarm_out() && amr_dirty() == 0), 1);
        ck((p + "each expiry on the deadline clock of its own write's last byte").c_str(),
           static_cast<unsigned long>(m.off_deadline), 0);
        ck((p + "no abandoned write's done reached the engine").c_str(),
           static_cast<unsigned long>(w.dones), 0);
        ck((p + "each held lane answered after its expiry and drained before the next attempt").c_str(),
           static_cast<unsigned long>(m.undrained), 0);
        ck((p + "each next attempt relatched 500 ms or more after the last expiry, with no request "
            "or grant before it").c_str(), static_cast<unsigned long>(m.early), 0);
        ck((p + "the record dirty without the alarm to the give-up's edge, then the alarm with "
            "nothing dirty, on every clock").c_str(), static_cast<unsigned long>(w.level_misses), 0);
        ck((p + "the maps hold the REMOVE on every clock").c_str(),
           static_cast<unsigned long>(w.map_moves), 0);
        maprec_grade_both("three writes ended by expiry, after the third",
                          maprec_without(x.in_saved, r.first), x.out_saved);
    }

    //! what the reboot controller and the backend see of the engine, and
    //! the maps and the input record's bytes, on every clock
    struct MaprecFold {
        uint64_t h = 0xcbf29ce484222325ull;   //! FNV-1a 64
        long clocks = 0;
        long tick_apart = 0;      //! clocks where the two ticks differ
        long tick_off = 0;        //! ticks not kMapMs clocks after the last, or none
        long last_tick = -1;
        long alarm_at = -1;       //! the clock the alarm rose
        long pend_off_at = -1;    //! the clock the pend fell
        long map_moves = 0;
        long record_writes = 0;
        bool err_last = false;
        std::vector<long> err_at;         //! the clocks a write error reached the engine
        std::vector<uint8_t> levels;      //! alarm << 1 | pend, per clock
        std::vector<uint32_t> dirty;      //! the writer's dirty bits, per clock, not folded
        void add(uint64_t v) {
            for (int i = 0; i < 8; i++) {
                h ^= (v >> (8 * i)) & 0xFFu;
                h *= 0x100000001b3ull;
            }
        }
    };

    //! the maps of both ports as one number, for the fold
    uint64_t maprec_maps_word() {
        uint64_t v = 0;
        for (uint32_t k = 0; k < 8; k++)
            v = v * 0x9E3779B97F4A7C15ull + (static_cast<uint64_t>(dynmap_in_store(k)) << 20)
                + dynmap_out_store(k);
        return v;
    }

    //! one clock of case 15's fold, read before the clock's edge
    void maprec_fold_clock(MaprecFold* f, uint64_t* maps, std::vector<uint8_t>* record,
                           const MaprecCtx& x) {
        const bool tick = dut->rootp->milan_datapath__DOT__reboot_ctrl__DOT__ms_tick_i;
        const bool alarm = dut->rootp->milan_datapath__DOT__g_af_pp__DOT__pp_shadow__DOT__amap_alarm_i;
        const bool pend = dut->rootp->milan_datapath__DOT__g_af_pp__DOT__pp_shadow__DOT__amap_unflushed_i;
        const bool err = dut->rootp->milan_datapath__DOT__mrec_err_w;
        const uint64_t now_maps = maprec_maps_word();
        const std::vector<uint8_t> now_rec(nmem.begin() + x.off60, nmem.begin() + x.off60 + x.len60);
        if (tick != static_cast<bool>(dut->rootp->milan_datapath__DOT__amr_tick_r)) f->tick_apart++;
        if (tick && f->last_tick >= 0 && f->clocks - f->last_tick != kMapMs) f->tick_off++;
        if (tick && f->last_tick < 0 && f->clocks >= kMapMs) f->tick_off++;
        if (tick) f->last_tick = f->clocks;
        if (alarm && f->alarm_at < 0) f->alarm_at = f->clocks;
        if (!pend && f->pend_off_at < 0) f->pend_off_at = f->clocks;
        if (err && !f->err_last) f->err_at.push_back(f->clocks);
        f->err_last = err;
        f->levels.push_back(static_cast<uint8_t>((alarm ? 2u : 0u) | (pend ? 1u : 0u)));
        f->dirty.push_back(amr_dirty());
        if (now_maps != *maps) f->map_moves++;
        if (now_rec != *record) f->record_writes++;
        *maps = now_maps;
        *record = now_rec;
        f->add((static_cast<uint64_t>(tick) << 2) | (static_cast<uint64_t>(alarm) << 1) | pend);
        f->add(now_maps);
        for (uint8_t b : now_rec) f->add(b);
        f->clocks++;
    }

    //! the clocks whose alarm and pend are not the levels the third write
    //! error sets. The error takes the engine to its give-up state, and that
    //! clock's edge raises the alarm and clears the record: so the pend and
    //! no alarm until the second clock after the error, then the alarm and
    //! no pend to the end. Every clock misses when there were not three errors
    static long maprec_level_misses(const MaprecFold& f) {
        if (f.err_at.size() != 3) return static_cast<long>(f.levels.size());
        const long flip = f.err_at[2] + 2;
        long misses = 0;
        for (size_t c = 0; c < f.levels.size(); c++)
            if (f.levels[c] != ((static_cast<long>(c) < flip) ? 1u : 2u)) misses++;
        return misses;
    }

    //! the clocks whose dirty bits are not `bit` alone to the second clock
    //! after the third write error, then none: the give-up clears the
    //! record on the clock it raises the alarm, and no failure before it
    //! moves the record's bit. Every clock misses when there were not three
    //! errors
    static long maprec_dirty_misses(const MaprecFold& f, uint32_t bit) {
        if (f.err_at.size() != 3) return static_cast<long>(f.dirty.size());
        const long flip = f.err_at[2] + 2;
        long misses = 0;
        for (size_t c = 0; c < f.dirty.size(); c++)
            if (f.dirty[c] != ((static_cast<long>(c) < flip) ? bit : 0u)) misses++;
        return misses;
    }

    //! 15. THE THREE FAILING WRITES, CLOCK BY CLOCK (DR2c): case 7 again,
    //! from the REMOVE's answer to 1,000 ms past the third failure, with the
    //! reboot controller's millisecond, the alarm and pend the backend
    //! reads, the maps and the input record's bytes folded on every clock.
    //! The reboot controller's tick is the writer's millisecond on every
    //! clock, one every kMapMs to the end; the alarm and pend hold the
    //! levels the third error sets, on every clock; the input record alone
    //! is dirty until the give-up clears it, read on every clock but not
    //! folded; the maps hold the REMOVE. The digest is printed for the
    //! change that moves the engine to reproduce (README)
    void maprec_failing_writes_by_clock_section(const MaprecCtx& x) {
        nmem = x.area_saved;
        maprec_power_cycle("failing writes, clock by clock", false);
        nm_werr_lo = (NVM_AREA_BASE + x.off60) & ~7u;
        nm_werr_hi = (NVM_AREA_BASE + x.off60 + x.len60) & ~7u;
        nm_watch_addr = NVM_AREA_BASE + x.off60;
        nm_watch_hits.clear();
        ck("[MAPREC] failing writes, clock by clock: REMOVE one SPI 0 mapping SUCCESS (premise)",
           static_cast<unsigned long>(maprec_edit(0x002D, 0x000E, maprec_aim_mapping())), 0);
        MaprecFold f;
        uint64_t maps = maprec_maps_word();
        std::vector<uint8_t> record(nmem.begin() + x.off60, nmem.begin() + x.off60 + x.len60);
        for (long c = 0; c < 4500 * kMapMs; c++) {
            maprec_fold_clock(&f, &maps, &record, x);
            step();
        }
        if (f.last_tick < 0 || f.clocks - f.last_tick > kMapMs) f.tick_off++;
        nm_werr_lo = nm_werr_hi = 0;
        nm_watch_addr = 0xFFFFFFFFu;
        printf("  [i]    failing writes, clock by clock: last error at %s, alarm at %ld, pend off at %ld, "
               "%ld record write(s), %ld map move(s)\n",
               f.err_at.empty() ? "none" : std::to_string(f.err_at.back()).c_str(), f.alarm_at,
               f.pend_off_at, f.record_writes, f.map_moves);
        printf("-- [MAPREC] failing writes, clock by clock: digest 0x%016llx over %ld clocks\n",
               static_cast<unsigned long long>(f.h), f.clocks);
        const char* p = "[MAPREC] failing writes, clock by clock: ";
        ck((std::string(p) + "three attempts, then the alarm").c_str(),
           static_cast<unsigned long>(nm_watch_hits.size() == 3 && f.alarm_at >= 0), 1);
        ck((std::string(p) + "the reboot controller's tick is the writer's millisecond on every "
            "clock").c_str(), static_cast<unsigned long>(f.tick_apart), 0);
        ck((std::string(p) + "one tick every millisecond to the end, never moved by a "
            "failure").c_str(), static_cast<unsigned long>(f.tick_off), 0);
        ck((std::string(p) + "the alarm reaches the backend on the clock the pend "
            "falls").c_str(), static_cast<unsigned long>(f.alarm_at == f.pend_off_at), 1);
        ck((std::string(p) + "pend without the alarm to the second clock after the third error, "
            "then the alarm without the pend on every clock").c_str(),
           static_cast<unsigned long>(maprec_level_misses(f)), 0);
        ck((std::string(p) + "the input record alone is dirty to the second clock after the third "
            "error, then none, on every clock").c_str(),
           static_cast<unsigned long>(maprec_dirty_misses(f, 1u << maprec_input_rec(x).bit)), 0);
        ck((std::string(p) + "the maps hold the REMOVE through the three failures").c_str(),
           static_cast<unsigned long>(f.map_moves), 0);
        maprec_grade_both("failing writes, clock by clock, after the third failure",
                          maprec_without(x.in_saved, maprec_aim_mapping()), x.out_saved);
    }

    //! boot the saved window, REMOVE record `r`'s first mapping over a
    //! memory that fails every write of that record, and hold the third
    //! attempt's first lane until the bench lets its error go; then send
    //! `ch`, aimed by `plan` at the clock the engine gives the record up. With
    //! `keep_failing` the writes keep failing, and are counted, until the
    //! changed record holds its list and no record is dirty, so an attempt
    //! after the give-up is seen; without it they succeed from the aim on,
    //! so the record a change names is written again
    MaprecAim maprec_aim_at_give_up(const MaprecCtx& x, const MaprecRec& r, long plan,
                                    const MaprecChange& ch, bool keep_failing) {
        MaprecAim a;
        nmem = x.area_saved;
        maprec_power_cycle("a change on the give-up clock", false);
        nm_werr_lo = (NVM_AREA_BASE + r.off) & ~7u;
        nm_werr_hi = (NVM_AREA_BASE + r.off + r.len) & ~7u;
        maprec_count_writes(r);
        a.held = maprec_edit(0x002D, r.ty, r.first) == 0 && maprec_clock_until([&] {
            return nm_watch_hits.size() == 2 && amr_state() == AmrSt::kWbwait; }, 4000 * kMapMs);
        if (a.held) {
            nm_whold_addr = NVM_AREA_BASE + r.off;
            a.held = maprec_clock_until([&] {
                return nm_watch_hits.size() == 3 && nm_wpend && nm_wwait > 0; }, 2000 * kMapMs);
        }
        nm_whold_addr = 0xFFFFFFFFu;
        if (a.held) {
            a.sent_at = maprec_send_edit(ch.cmd, ch.ty, ch.set);
            maprec_aim_clock(&a, plan, ch.bit, [&] { return amr_given_up(r.bit); });
        }
        nm_wwait = 0;
        if (!keep_failing) nm_werr_lo = nm_werr_hi = 0;
        const bool input = ch.bit < amr_out_bit();
        a.final_window = maprec_wait_for_the_record(ch.window, input ? x.off60 : x.off70,
                                                    input ? x.len60 : x.len70, 2000 * kMapMs);
        a.writes = maprec_writes_to_quiet();
        nm_werr_lo = nm_werr_hi = 0;
        return a;
    }

    //! aim `ch` at the give-up clock, at most kAimTries times, each try on a
    //! fresh boot, as case 13 aims; what the tries saw, the last try's
    //! outcome as the hit's. A try that misses is only a measurement: a
    //! change that lands while the third attempt is in flight is dropped by
    //! the give-up, which, unlike the done, does not read the taint
    MaprecTally maprec_give_up_tries(const char* tag, const MaprecCtx& x, const MaprecRec& r,
                                     const MaprecChange& ch, bool keep_failing) {
        MaprecTally t;
        long plan = -1;
        for (; t.tries < kAimTries && !t.hit; t.tries++) {
            const MaprecAim a = maprec_aim_at_give_up(x, r, plan, ch, keep_failing);
            t.held += a.held ? 1 : 0;
            t.ended += a.final_window ? 1 : 0;
            printf("  [i]    %s, try %d: the change %s, the release %s, the give-up %s clocks after the "
                   "command was sent; dirty 0x%x and alarm %d after it, %ld %s write(s)\n", tag,
                   t.tries + 1, maprec_after(a.set_at, a.sent_at).c_str(),
                   maprec_after(a.release_at, a.sent_at).c_str(), maprec_after(a.done_at, a.sent_at).c_str(),
                   a.dirty_after, a.alarm_after ? 1 : 0, a.writes, r.name);
            t.hit = a.held && a.set_at >= 0 && a.set_at == a.done_at;
            t.dirty_on_hit = a.dirty_after;
            t.alarm_on_hit = a.alarm_after;
            t.writes_on_hit = a.writes;
            t.ended_on_hit = a.final_window;
            if (a.set_at >= 0 && a.release_at >= 0 && a.done_at >= a.release_at)
                plan = (a.set_at - a.sent_at) - (a.done_at - a.release_at);
        }
        return t;
    }

    //! the checks of one give-up aim at record `r`, under `p`: its premises,
    //! then the aimed try's outcome: the state its edge leaves (`w.dirty`
    //! alone, and the alarm), its writes of `r` and the changed record's
    //! final list
    void maprec_grade_give_up(const std::string& p, const MaprecRec& r, const MaprecTally& t,
                              const MaprecWant& w, bool framed) {
        const std::string rec = r.name;
        ck((p + "the third attempt's write held (premise)").c_str(),
           static_cast<unsigned long>(t.held == t.tries), 1);
        ck((p + "the change landed on the clock the " + rec + " record was given up (premise)").c_str(),
           static_cast<unsigned long>(t.hit), 1);
        ck((p + "that clock's edge leaves " + (w.dirty == 1u ? "the input" : "the output")
            + " record dirty, and no other, and raises the alarm").c_str(),
           static_cast<unsigned long>(t.hit && t.dirty_on_hit == w.dirty && t.alarm_on_hit), 1);
        ck((p + "the aimed try writes the " + rec + " record " + w.said).c_str(),
           static_cast<unsigned long>(t.hit && t.writes_on_hit == w.writes), 1);
        ck((p + "the changed record holds its new list and no record is dirty").c_str(),
           static_cast<unsigned long>(t.hit && framed && t.ended_on_hit), 1);
    }

    //! 16. A CHANGE ON THE GIVE-UP CLOCK (DR2c, D3 7.1): the input record's
    //! writes fail three times, and a change lands on the clock the engine
    //! gives the input record up. That clock's edge raises the alarm and
    //! clears the input record's dirty bit unless the change names it. An
    //! output change must keep its own bit, so the output record is still
    //! written and the input record is not tried a fourth time; an input
    //! change (a second input mapping removed) must win, so the input
    //! record is written a fourth time, with both mappings gone
    void maprec_give_up_section(const MaprecCtx& x) {
        const MapSet in_left = maprec_without(x.in_saved, maprec_aim_mapping());
        MaprecChange other{0x002D, 0x000F, maprec_out_mapping(), amr_out_bit(), {}};
        const bool out_framed = maprec_window_of(in_left, maprec_without(x.out_saved, other.set),
                                                 &other.window);
        const MaprecRec rec = maprec_input_rec(x);
        const MaprecTally out = maprec_give_up_tries("a change on the give-up clock", x, rec, other, true);
        maprec_grade_give_up("[MAPREC] a change on the give-up clock: ", rec, out,
                             {1u << amr_out_bit(), 3, "three times, none after the give-up"}, out_framed);
        MaprecChange second{0x002D, 0x000E, {in_left.front()}, 0, {}};
        const bool in_framed = maprec_window_of(maprec_without(in_left, second.set), x.out_saved,
                                                &second.window);
        const MaprecTally in = maprec_give_up_tries("a change on the give-up clock, an input change", x,
                                                    rec, second, false);
        maprec_grade_give_up("[MAPREC] a change on the give-up clock, an input change: ", rec, in,
                             {1u, 4, "four times, the last after the give-up"}, in_framed);
    }

    //! 16, ON THE OUTPUT RECORD: case 16 again with the output record's
    //! writes failing, so the change lands on that record's own give-up. An
    //! output change (its second mapping removed) must win, so the output
    //! record is written a fourth time, with both mappings gone; an input
    //! change must keep its own bit, so the input record is written and the
    //! output record is not tried a fourth time
    void maprec_give_up_output_section(const MaprecCtx& x) {
        const MaprecRec r = maprec_output_rec(x);
        const MapSet out_left = maprec_without(x.out_saved, r.first);
        MaprecChange second{0x002D, r.ty, {out_left.front()}, r.bit, {}};
        const bool out_framed = maprec_window_of(x.in_saved, maprec_without(out_left, second.set),
                                                 &second.window);
        const char* tag = "a change on the output record's give-up clock";
        const MaprecTally own = maprec_give_up_tries(tag, x, r, second, false);
        maprec_grade_give_up(std::string("[MAPREC] ") + tag + ": ", r, own,
                             {1u << r.bit, 4, "four times, the last after the give-up"}, out_framed);
        MaprecChange in{0x002D, 0x000E, maprec_aim_mapping(), 0, {}};
        const bool in_framed = maprec_window_of(maprec_without(x.in_saved, in.set), out_left,
                                                &in.window);
        const std::string tag_in = std::string(tag) + ", an input change";
        const MaprecTally other = maprec_give_up_tries(tag_in.c_str(), x, r, in, true);
        maprec_grade_give_up("[MAPREC] " + tag_in + ": ", r, other,
                             {1u, 3, "three times, none after the give-up"}, in_framed);
    }

    //! A POWER CUT ON A WINDOW READ (#1164): the datapath's reset lands on
    //! the clock the backend first asks for a read of the window. The memory
    //! drops that read with the power, so the next boot's restore ends in the
    //! time an uncut one takes and both lists come back
    void maprec_cut_on_a_read_section(const MaprecCtx& x) {
        const std::string tag = "power cut on a window read";
        nmem = x.area_saved;
        maprec_power_cycle(tag.c_str(), false);
        const long uncut = maprec_go_to_end;
        maprec_cut_the_power();
        axi_write(kPpCtrl, axi_read(kPpCtrl) | 0x2u);
        const bool asked = maprec_clock_until([this] {
            return dut->o_nvm_mem_req_valid && dut->i_nvm_mem_req_ready; }, 100000);
        ck(("[MAPREC] " + tag + ": the cut lands on a clock the backend asks for a read (premise)").c_str(),
           static_cast<unsigned long>(asked), 1);
        maprec_power_cycle((tag + ", the next boot").c_str(), false);
        ck(("[MAPREC] " + tag + ": the next boot's restore ends in an uncut one's time").c_str(),
           static_cast<unsigned long>(maprec_go_to_end), static_cast<unsigned long>(uncut));
        maprec_grade_both((tag + ", the next boot").c_str(), x.in_saved, x.out_saved);
    }

    void maprec_seam_section(const MaprecCtx& x) {
        printf("-- [MAPREC] the seam checks: one stimulus on one clock of the record "
               "engine --\n");
        maprec_reset_inside_section(x);
        maprec_edit_at_done_section(x);
        maprec_last_lane_section(x);
        maprec_failing_writes_by_clock_section(x);
        maprec_give_up_section(x);
        maprec_edit_at_output_done_section(x);
        maprec_give_up_output_section(x);
        maprec_write_expiry_section(x, maprec_held_done());
        maprec_expiring_writes_section(x);
        maprec_write_expiry_section(x, maprec_held_accept());
    }

    void dynmap_map_records_section() {
        printf("-- [MAPREC] #637: the channel-map records across a planted "
               "power cycle --\n");
        MaprecCtx x;
        if (!maprec_first_boot()) return;
        maprec_grade_both("first boot", x.in_id, x.out_id);
        //! nothing saved: blank, and the map restore's reads of erased
        //! records change nothing
        maprec_grade_stat("first boot", false, true);
        ck("[MAPREC] first boot: STREAM_INPUT 0 reads 8 channels",
           static_cast<unsigned long>(current_channels(0x0005, 0, &x.fin)), 8);
        maprec_empty_section(x);
        if (!maprec_saved_section(x)) return;
        maprec_torn_and_roll_back_section(x);
        maprec_held_get_section(x);
        maprec_held_set_section(x);
        maprec_taint_section(x);
        maprec_shared_face_section(x);
        maprec_failing_writes_section(x);
        maprec_deadline_section(x);
        maprec_value_arms_section(x);
        maprec_pass0_abort_section(x);
        maprec_lone_record_section(x);
        //! every page above ran: a GET that never answered would otherwise
        //! leave its checks unrun rather than failed
        ck("[MAPREC] every page ran (vacuity guard)",
           static_cast<unsigned long>(maprec_pages), 59);
        maprec_seam_section(x);
        maprec_cut_on_a_read_section(x);
        bring_the_datapath_out_of_reset();
    }

    // ==================================================================
    //  [VOLATILE] #70: WHAT MUST NOT SURVIVE A POWER CYCLE (D3 section 9;
    //  FASTCONNECT section 16). Milan v1.2 5.3.4.1: "The locked state is
    //  cleared by a power cycle"; 5.3.4.2: "The list of registered
    //  controllers is cleared by a power cycle"; 5.3.12: IDENTIFY 0 is the
    //  default after reset. Controller A registers for unsolicited
    //  notifications (IEEE 1722.1-2021 7.4.37), sets IDENTIFY to 255
    //  (SET_CONTROL, 7.4.25) and locks the entity (LOCK_ENTITY, 7.4.2), and
    //  each is proved to have taken before the cycle, so no reading after it
    //  can pass on a premise that never held. The window holds a saved
    //  entity name, so the restore before the cycle and the one after it
    //  each apply a record, and the cut lands inside the processor's
    //  debounce: the window still holds the saved set, and B's unsaved name
    //  is lost (D3 section 7.1). The planted power cycle then resets the
    //  whole datapath with the saved-state window KEPT, loads it as the
    //  firmware does and walks the restore to its terminal. After it the
    //  saved name is back, GET_CONTROL reads IDENTIFY 0, and controller B's
    //  SET_NAME is accepted (no lock) and notifies nobody (no registry
    //  entry). Nothing the parent
    //  owns can carry the three across the cycle (D3 section 9: none is on
    //  the state bus or has a record id), so dynmap_mutants.py's three
    //  volatile arms delete each one's reset term in a copy of the processor
    //  and each must fail its own check below.
    // ==================================================================
    static constexpr uint16_t kAemLockEntity = 0x0001;
    static constexpr uint16_t kAemSetName = 0x0010;
    static constexpr uint16_t kAemSetControl = 0x0018;
    static constexpr uint16_t kAemGetControl = 0x0019;
    static constexpr uint16_t kAemRegisterUnsol = 0x0024;
    static constexpr long kAecpEntityLocked = 3;     //! IEEE 1722.1-2021 Table 7-126
    static constexpr uint16_t kAecpStat0 = 0x648;    //! [16]: the live lock level
    uint16_t volatile_sq = 0x7A00;

    //! the IDENTIFY CONTROL's one LINEAR_UINT8 value, as GET_CONTROL answers
    //! it to `c` (-1 when the answer is missing or not SUCCESS)
    long volatile_identify(const Ctlr& c) {
        const std::vector<uint8_t> key = {0x00, 0x1A, 0x00, 0x00};  // CONTROL 0
        const std::vector<uint8_t> r = aecp_xact_from(c, kAemGetControl, volatile_sq++, key);
        return (r.size() >= 43 && aecp_status(r) == 0) ? static_cast<long>(r[42]) : -1L;
    }
    //! the entity_name GET_NAME answers `c` ("" when it is not SUCCESS)
    std::string volatile_entity_name(const Ctlr& c) {
        const std::vector<uint8_t> key(8, 0);           // ENTITY 0, name 0, cfg 0
        const std::vector<uint8_t> r = aecp_xact_from(c, 0x0011, volatile_sq++, key);
        if (r.size() < 110 || aecp_status(r) != 0) return std::string();
        const char* name = reinterpret_cast<const char*>(r.data() + 46);
        return std::string(name, strnlen(name, 64));
    }

    void volatile_set_across_a_power_cycle_section() {
        printf("-- [VOLATILE] #70: the lock, the registry and IDENTIFY across a "
               "planted power cycle --\n");
        static const char kSaved[] = "Volatile-saved";
        std::string name_hex = "0x80=";
        for (size_t i = 0; i < 64; i++) {
            char b[4];
            snprintf(b, sizeof b, "%02x",
                     i < sizeof kSaved - 1 ? static_cast<unsigned char>(kSaved[i]) : 0u);
            name_hex += b;
        }
        bring_the_datapath_out_of_reset();
        axi_write(A_ADP_EIDHI, 0x020000FF);
        axi_write(A_ADP_EIDLO, 0xFE000001);
        std::string why;
        const bool loaded = load_the_saved_state_window(AEMI_CFG_C, {name_hex}, &why);
        ck("[VOLATILE] a first boot over a window holding a saved entity name",
           static_cast<unsigned long>(loaded), 1);
        if (!loaded) {
            printf("  [i]    %s\n", why.c_str());
            return;
        }
        const std::vector<uint8_t> saved = nmem;
        start_the_boot_restore_walk();
        for (int c = 0; c < 2000; c++) step();
        ck("[VOLATILE] premise: the restore applied the saved entity name",
           static_cast<unsigned long>(volatile_entity_name(CTL_A) == kSaved), 1);
        notify_clear();
        const std::vector<uint8_t> flags(4, 0);
        ck("[VOLATILE] premise: REGISTER_UNSOLICITED_NOTIFICATION from A is SUCCESS",
           aecp_status(aecp_xact_from(CTL_A, kAemRegisterUnsol, volatile_sq++, flags)), 0);
        const std::vector<uint8_t> b1 = notify_set_name(CTL_B, "Volatile-B1", volatile_sq++);
        ck("[VOLATILE] premise: SET_NAME from B is SUCCESS",
           b1.size() >= 110 ? aecp_status(b1) : -1, 0);
        drain_tx(NOTIFY_WIN);
        ck("[VOLATILE] premise: B's change notifies A, the registered controller",
           notify_count(kAemSetName, &CTL_A), 1);
        std::vector<uint8_t> id(8, 0);
        id[1] = 0x1A;                                    // CONTROL 0, IDENTIFY
        id[4] = 0xFF;
        ck("[VOLATILE] premise: SET_CONTROL(IDENTIFY, 255) from A is SUCCESS",
           aecp_status(aecp_xact_from(CTL_A, kAemSetControl, volatile_sq++, id)), 0);
        ck("[VOLATILE] premise: GET_CONTROL reads IDENTIFY 255",
           volatile_identify(CTL_A), 255);
        const std::vector<uint8_t> lk = aecp_xact_from(CTL_A, kAemLockEntity, volatile_sq++,
                                                       std::vector<uint8_t>(16, 0));
        ck("[VOLATILE] premise: LOCK_ENTITY from A is SUCCESS, locked_id A",
           static_cast<long>(aecp_status(lk) == 0 && lk.size() >= 50
                             && memcmp(lk.data() + 42, CTL_A.eid, 8) == 0), 1);
        ck("[VOLATILE] premise: AECP_STAT0 reads the lock held",
           (axi_read(kAecpStat0) >> 16) & 1u, 1);
        const std::vector<uint8_t> b2 = notify_set_name(CTL_B, "Volatile-B2", volatile_sq++);
        ck("[VOLATILE] premise: SET_NAME from B is refused ENTITY_LOCKED",
           aecp_status(b2), kAecpEntityLocked);
        //! B's accepted name is pending in the processor's debounce (D3
        //! DR2a): a window that moved would make the next check's restore
        //! a different one, so say so rather than grade it
        ck("[VOLATILE] premise: the cut lands inside the processor's debounce: the "
           "window still holds the saved set", static_cast<unsigned long>(nmem == saved), 1);

        maprec_power_cycle("[VOLATILE] the power cycle", false);
        const uint32_t st = axi_read(A_PP_STAT);
        printf("  [i]    [VOLATILE] after the power cycle: PP_STAT %08x\n", st);
        ck("[VOLATILE] the restore reached its terminal: PP_STAT done 1, busy 0, fail 0, blank 0",
           static_cast<unsigned long>((st & (kPpDone | kPpBusy | kPpFail | kPpBlank)) == kPpDone), 1);
        ck("[VOLATILE] the restore applied the saved entity name again, B's unsaved one lost",
           static_cast<unsigned long>(volatile_entity_name(CTL_B) == kSaved), 1);
        notify_clear();
        ck("[VOLATILE] IDENTIFY reads 0 after the restore (Milan v1.2 5.3.12)",
           volatile_identify(CTL_B), 0);
        ck("[VOLATILE] the lock is clear after the restore: AECP_STAT0 reads no lock "
           "(Milan v1.2 5.3.4.1)", (axi_read(kAecpStat0) >> 16) & 1u, 0);
        const std::vector<uint8_t> b3 = notify_set_name(CTL_B, "Volatile-B3", volatile_sq++);
        const long b3_status = b3.size() >= 110 ? aecp_status(b3) : -1;
        ck("[VOLATILE] the lock is clear after the restore: SET_NAME from B is SUCCESS "
           "(Milan v1.2 5.3.4.1)", b3_status, 0);
        drain_tx(NOTIFY_WIN);
        //! graded only over an ACCEPTED change: a refused SET notifies
        //! nobody whatever the registry holds, so it fails here, not passes
        ck("[VOLATILE] the registry is empty after the restore: B's accepted change "
           "notifies no controller (Milan v1.2 5.3.4.2)",
           static_cast<long>(b3_status == 0 && notify_count(kAemSetName, nullptr) == 0), 1);
        //! leave the next section a fresh boot, as [MAPREC] does
        bring_the_datapath_out_of_reset();
    }

    #ifdef MAPREC_DRAIN_TB
    // ==================================================================
    //  [DRAIN] THE WRITE THE MAP WRITER ABANDONS BEFORE ITS LAST BYTE
    //  (#1154; KL_nvm_backend's T_WSTARVE_MS_P, KL_pp_shadow's drain, D3
    //  6.4). This leg's fabric clock is 2 MHz and no millisecond is
    //  overridden, so the map writer's, the processor's and the backend's
    //  are one length (2,000 clocks): the backend's starved-write bound
    //  meets the writer's 1,000 ms wait and 500 ms back-off at their
    //  shipped ratio. The dynmap leg compresses the writer's millisecond
    //  alone, where the bound would end the drain long after the give-up.
    // ==================================================================
    //! the backend's bound, read from its source by the Makefile
    static constexpr long kStarveMs = T_WSTARVE_MS_TB;
    //! clocks between two events the bench and the watch see on the same
    //! edge: the watch reads after the edge, the cases before it
    static constexpr long kEdgeSlack = 3;
    //! KL_reboot_ctrl's S_DRAIN: it waits for the saved state to settle
    static constexpr unsigned kRebootDrain = 1;

    //! what the watch sees on every clock while it is armed: the drain's
    //! level, the backend's terminals, record 0x60's open bit from the
    //! drain's rise to the map writer's done and after it, the processor's
    //! asks in the drain and whether its request stood from its first ask
    //! there to its grant, its grants and what reaches it, its port's own op errs
    //! (its DEADLINE among them) and dones, and the map writer's grants and
    //! dones, each at its clock, the clocks the alarm rose and fell, the
    //! reboot controller's wait for the saved state, and the firmware's
    //! capture of the window
    struct MaprecDrainWatch {
        bool armed = false;
        long drain_rose_at = -1;
        long drain_fell_at = -1;
        std::vector<long> be_errs;
        long be_dones = 0;
        long open_lost_at = -1;     //! the first clock from the drain's rise to the done it read closed
        long closed_at = -1;        //! the first clock after the done it read closed
        long engine_errs = 0;
        long pp_asks_in_drain = 0;  //! clocks the processor asked for the face in the drain
        long pp_asked_at = -1;      //! the first clock it asked in the drain
        long pp_unasked_at = -1;    //! the first clock after that it did not ask, before a grant
        std::vector<long> pp_grants;
        long pp_errs = 0;
        std::vector<long> pp_dones;
        long port_errs = 0;
        std::vector<long> port_dones;
        std::vector<long> grants;
        long dones = 0;
        long done_at = -1;
        long alarm_at = -1;
        long alarm_fell_at = -1;
        long reboot_at = -1;        //! the first clock the reboot controller waited for the saved state
        long reboot_left_at = -1;   //! the first clock after it that it waited no more
        long captured_at = -1;      //! the first clock a capture was open
        long capture_closed_at = -1; //! the first clock after it that it was not
    };
    MaprecDrainWatch maprec_drain_watch;

    //! the backend's open bit of record `id`
    bool maprec_record_open(unsigned id) {
        const auto& open = dut->rootp->milan_datapath__DOT__g_af_pp__DOT__pp_shadow__DOT__u_nvm__DOT__open_r;
        return (open[id >> 5] >> (id & 31u)) & 1u;
    }

    void maprec_drain_watch_step() {
        MaprecDrainWatch& w = maprec_drain_watch;
        const auto* t = dut->rootp;
        const bool drain = t->milan_datapath__DOT__g_af_pp__DOT__pp_shadow__DOT__da_drain_r;
        if (drain && w.drain_rose_at < 0) w.drain_rose_at = nm_cycle;
        if (!drain && w.drain_rose_at >= 0 && w.drain_fell_at < 0) w.drain_fell_at = nm_cycle;
        if (t->milan_datapath__DOT__g_af_pp__DOT__pp_shadow__DOT__nvm_err_w) w.be_errs.push_back(nm_cycle);
        if (t->milan_datapath__DOT__g_af_pp__DOT__pp_shadow__DOT__nvm_done_w) w.be_dones++;
        if (t->milan_datapath__DOT__mrec_err_w) w.engine_errs++;
        if (t->milan_datapath__DOT__mrec_gnt_w) w.grants.push_back(nm_cycle);
        if (t->milan_datapath__DOT__mrec_done_w && w.dones++ == 0) w.done_at = nm_cycle;
        maprec_drain_watch_pp(&w, drain);
        maprec_drain_watch_open(&w);
        const bool alarm = amr_alarm_out();
        if (alarm && w.alarm_at < 0) w.alarm_at = nm_cycle;
        if (!alarm && w.alarm_at >= 0 && w.alarm_fell_at < 0) w.alarm_fell_at = nm_cycle;
        const bool captured = t->milan_datapath__DOT__g_af_pp__DOT__pp_shadow__DOT__u_nvm__DOT__cap_open_r;
        if (captured && w.captured_at < 0) w.captured_at = nm_cycle;
        if (!captured && w.captured_at >= 0 && w.capture_closed_at < 0) w.capture_closed_at = nm_cycle;
        maprec_drain_watch_reboot(&w);
    }

    //! the reboot controller's wait for the saved state, one clock long when
    //! nothing holds it
    void maprec_drain_watch_reboot(MaprecDrainWatch* w) {
        const bool waits = dut->rootp->milan_datapath__DOT__reboot_ctrl__DOT__state_r == kRebootDrain;
        if (waits && w->reboot_at < 0) w->reboot_at = nm_cycle;
        if (!waits && w->reboot_at >= 0 && w->reboot_left_at < 0) w->reboot_left_at = nm_cycle;
    }

    //! the processor's side of the face: its asks in the drain, the first
    //! clock after its first ask there that it did not ask before a grant
    //! (the face's contract holds a request up to its grant), its grants,
    //! the dones and errs that reach it, and its port's own op terminals
    void maprec_drain_watch_pp(MaprecDrainWatch* w, bool drain) {
        const auto* t = dut->rootp;
        const bool req = t->milan_datapath__DOT__g_af_pp__DOT__pp_shadow__DOT__pp_dev_req_w;
        if (drain && req) w->pp_asks_in_drain++;
        if (drain && req && w->pp_asked_at < 0) w->pp_asked_at = nm_cycle;
        if (w->pp_asked_at >= 0 && !req && w->pp_grants.empty() && w->pp_unasked_at < 0)
            w->pp_unasked_at = nm_cycle;
        if (t->milan_datapath__DOT__g_af_pp__DOT__pp_shadow__DOT__pp_dev_gnt_w) w->pp_grants.push_back(nm_cycle);
        if (t->milan_datapath__DOT__g_af_pp__DOT__pp_shadow__DOT__pp_dev_err_w) w->pp_errs++;
        if (t->milan_datapath__DOT__g_af_pp__DOT__pp_shadow__DOT__pp_dev_done_w) w->pp_dones.push_back(nm_cycle);
        if (t->milan_datapath__DOT__g_af_pp__DOT__pp_shadow__DOT__u_pp__DOT__u_nvm_port__DOT__nvm_err_o) w->port_errs++;
        if (t->milan_datapath__DOT__g_af_pp__DOT__pp_shadow__DOT__u_pp__DOT__u_nvm_port__DOT__nvm_done_o)
            w->port_dones.push_back(nm_cycle);
    }

    //! record 0x60's open bit from the drain's rise, so a terminal other
    //! than the err is seen too, or from the first err if the drain never
    //! rose. The bit is a register, so a terminal's
    //! close shows on the clock after it: through the map writer's done's
    //! own clock the bit must read open, and the first clock after it that
    //! reads closed is the close
    void maprec_drain_watch_open(MaprecDrainWatch* w) {
        if (w->drain_rose_at < 0 && w->be_errs.empty()) return;
        const bool open = maprec_record_open(0x60);
        if (w->done_at < 0 || w->done_at == nm_cycle) {
            if (!open && w->open_lost_at < 0) w->open_lost_at = nm_cycle;
        } else if (!open && w->closed_at < 0) {
            w->closed_at = nm_cycle;
        }
    }

    //! the processor's dones against its grants: the grants that got no
    //! done before the next grant or the run's end, and the dones beyond
    //! one per grant, those before the first grant among them
    struct MaprecPairing {
        long missing = 0;
        long extra = 0;
    };
    static MaprecPairing maprec_pair_answers(const std::vector<long>& grants,
                                             const std::vector<long>& dones) {
        MaprecPairing pair;
        size_t d = 0;
        for (; d < dones.size() && (grants.empty() || dones[d] < grants[0]); d++) pair.extra++;
        for (size_t g = 0; g < grants.size(); g++) {
            long answers = 0;
            for (; d < dones.size() && (g + 1 == grants.size() || dones[d] < grants[g + 1]); d++) answers++;
            if (answers == 0) pair.missing++;
            else pair.extra += answers - 1;
        }
        return pair;
    }

    //! of the first `owed` failures, those whose back-off ran past its
    //! 500 ms: the relatch more than 501 ms after the failure's edge (the
    //! count starts on the first millisecond tick after it), or none
    static long maprec_late_backoffs(const MaprecAttempts& a, size_t owed) {
        long late = 0;
        for (size_t i = 0; i < owed; i++) {
            const long f = i < a.fails.size() ? a.fails[i] : -1;
            const long next = f < 0 ? -1 : maprec_first_after(f, {&a.relatches});
            if (next < 0 || next - f > 501 * kMapMs) late++;
        }
        return late;
    }

    //! one arm's hold: the deadline of the held write, the clock of its
    //! expiry, and the clock the memory committed the held lane, or -1
    struct MaprecDrainRun {
        MaprecDeadline dl;
        long expired_at = -1;
        long answered_at = -1;
    };

    //! boot the saved window, hold the input record's write at its
    //! second-last byte's lane (the backend writes one byte a lane) and
    //! REMOVE one input mapping, the watch armed; clock until the writer
    //! waits on that lane, arm the attempts watch there, call `at_lead`
    //! `lead_ms` before the deadline clock, and clock to the expiry. With
    //! `release_ms` of 0 or more, the memory answers that long after the
    //! expiry
    MaprecDrainRun maprec_drain_hold(const MaprecCtx& x, const char* tag, long release_ms,
                                     const std::function<void()>& at_lead = {}, long lead_ms = 0) {
        const std::string p = std::string("[DRAIN] ") + tag + ": ";
        MaprecDrainRun d;
        const MaprecRec r = maprec_input_rec(x);
        nmem = x.area_saved;
        maprec_power_cycle(tag, false);
        maprec_count_writes(r);
        nm_whold_addr = NVM_AREA_BASE + r.off + r.len - 2;
        maprec_drain_watch = MaprecDrainWatch();
        maprec_drain_watch.armed = true;
        maprec_attempts = MaprecAttempts();
        ck((p + "REMOVE one SPI 0 mapping SUCCESS (premise)").c_str(),
           static_cast<unsigned long>(maprec_edit(0x002D, r.ty, r.first)), 0);
        const bool held = maprec_wait_on_the_held_lane(&d.dl, AmrSt::kWstr, 2000 * kMapMs);
        nm_whold_addr = 0xFFFFFFFFu;
        if (!held) return d;
        //! armed on the held lane, so on the record dirty
        maprec_attempts_arm(1u << r.bit);
        if (at_lead) {
            while (nm_cycle < d.dl.d - lead_ms * kMapMs) step();
            at_lead();
        }
        while (d.expired_at < 0 && nm_cycle <= d.dl.d + 1) {
            const long now = nm_cycle;
            step();
            if (amr_write_expired()) d.expired_at = now;
        }
        if (release_ms < 0 || d.expired_at < 0) return d;
        while (nm_cycle < d.expired_at + release_ms * kMapMs) step();
        nm_wwait = 0;
        if (maprec_clock_until([this] { return !nm_wpend; }, 4 * kMapMs)) d.answered_at = nm_cycle;
        return d;
    }

    //! the window's bytes of record `r` are those of `want`
    bool maprec_window_holds(const std::vector<uint8_t>& want, const MaprecRec& r) {
        return want.size() >= r.off + r.len && nmem.size() >= r.off + r.len
               && std::equal(want.begin() + r.off, want.begin() + r.off + r.len, nmem.begin() + r.off);
    }

    //! the clocks of `at` inside [from, to)
    static long maprec_count_in(const std::vector<long>& at, long from, long to) {
        return std::count_if(at.begin(), at.end(), [&](long c) { return c >= from && c < to; });
    }

    //! a SET_NAME of the entity, its payload a 64-byte name
    long maprec_set_entity_name(const char* name) {
        std::vector<uint8_t> pl(72, 0);
        memcpy(pl.data() + 8, name, strlen(name));
        return aecp_status(aecp_xact(0x0010, dynmap_sq++, pl));
    }

    //! [DRAIN] 1. THE STARVED WRITE ENDS. The input record's write is held
    //! at its second-last byte's lane past the writer's expiry, as case 19
    //! one clock late holds it, and the memory answers 100 ms after the
    //! expiry. The memory then owes the backend nothing, and the backend
    //! waits for a byte the arbiter's drain never gives: more than
    //! T_WSTARVE_MS_P after that answer, and within the millisecond after,
    //! it ends the write with one err. That err ends the drain and reaches
    //! neither initiator, and the record stays open on every clock until
    //! the second attempt, granted after its back-off, writes it whole; that
    //! done closes it, the record clean, no alarm. A SET_NAME 480 ms before
    //! the expiry has the processor ask the device for its name about 20 ms
    //! into the drain (its 500 ms debounce); its request waits there, and
    //! once the drain falls the name's two commands are each granted and
    //! answered once
    void maprec_drain_released_section(const MaprecCtx& x) {
        const std::string p = "[DRAIN] the starved write ends: ";
        const MapSet in_left = maprec_without(x.in_saved, maprec_aim_mapping());
        std::vector<uint8_t> want;
        const bool framed = maprec_window_of(in_left, x.out_saved, &want);
        long name_status = -1;
        const MaprecDrainRun d = maprec_drain_hold(x, "the starved write ends", 100,
            [&] { name_status = maprec_set_entity_name("Drain-name"); }, 480);
        maprec_writes_to_quiet(4000);
        const MaprecDrainWatch w = maprec_drain_watch;
        maprec_drain_watch.armed = false;
        maprec_attempts.armed = false;
        const MaprecRec r = maprec_input_rec(x);
        const long err_at = w.be_errs.empty() ? -1 : w.be_errs[0];
        const long waited = (err_at < 0 || d.answered_at < 0) ? -1 : err_at - d.answered_at;
        maprec_print_released(p, d, w, waited);
        ck((p + "SET_NAME of the entity SUCCESS (premise)").c_str(), static_cast<unsigned long>(name_status), 0);
        ck((p + "the writer's wait expired on its deadline clock and the memory answered the held "
            "lane after it (premise)").c_str(),
           static_cast<unsigned long>(d.dl.d >= 0 && d.expired_at == d.dl.d && d.answered_at > d.expired_at), 1);
        ck((p + "the backend ended the write with one err, more than T_WSTARVE_MS_P after the "
            "memory's answer and within the millisecond after").c_str(),
           static_cast<unsigned long>(w.be_errs.size() == 1 && waited > kStarveMs * kMapMs
                                      && waited <= (kStarveMs + 1) * kMapMs + kEdgeSlack), 1);
        ck((p + "the drain rose at the expiry and fell at the err").c_str(),
           static_cast<unsigned long>(w.drain_rose_at > d.expired_at && w.drain_rose_at <= d.expired_at + kEdgeSlack
                                      && err_at >= 0 && w.drain_fell_at >= err_at
                                      && w.drain_fell_at <= err_at + kEdgeSlack), 1);
        ck((p + "the err reached neither the map writer nor the processor").c_str(),
           static_cast<unsigned long>(w.engine_errs + w.pp_errs), 0);
        ck((p + "the record stayed open on every clock from the drain's rise to the second attempt's done").c_str(),
           static_cast<unsigned long>(err_at >= 0 && w.done_at > err_at && w.open_lost_at < 0), 1);
        ck((p + "the second attempt's done closed the record").c_str(),
           static_cast<unsigned long>(w.done_at >= 0 && w.closed_at > w.done_at
                                      && w.closed_at <= w.done_at + kEdgeSlack), 1);
        ck((p + "the second attempt was granted after the err and done, two writes in all").c_str(),
           static_cast<unsigned long>(w.grants.size() == 2 && err_at >= 0 && w.grants[1] > err_at
                                      && w.dones == 1 && nm_watch_hits.size() == 2), 1);
        ck((p + "the record holds its new list, clean and closed, and no alarm").c_str(),
           static_cast<unsigned long>(framed && amr_dirty() == 0 && maprec_window_holds(want, r)
                                      && !maprec_record_open(0x60) && w.alarm_at < 0), 1);
        maprec_grade_name_commit(p, w);
        maprec_grade_both("the starved write ends", in_left, x.out_saved);
    }

    void maprec_print_released(const std::string& p, const MaprecDrainRun& d, const MaprecDrainWatch& w,
                               long waited) {
        const long fell = w.drain_fell_at;
        const MaprecPairing pair = maprec_pair_answers(w.pp_grants, w.pp_dones);
        printf("  [i]    %sexpired %s clocks after the deadline clock, answered %s after it; "
               "backend err(s) %zu, the first %ld clocks after the answer; drain from %s to %s "
               "after the expiry; record open to the done %d, closed %s clocks after it; grants %zu, "
               "dones %ld; the processor asked %ld clocks in the drain, grants %zu, dones in the drain "
               "%ld, after it %ld, unanswered grants %ld, extra dones %ld, errs %ld; its request stood to "
               "its grant %d; port op dones %zu, errs %ld; alarm %s\n", p.c_str(), maprec_after(d.expired_at, d.dl.d).c_str(),
               maprec_after(d.answered_at, d.expired_at).c_str(), w.be_errs.size(), waited,
               maprec_after(w.drain_rose_at, d.expired_at).c_str(), maprec_after(fell, d.expired_at).c_str(),
               w.open_lost_at < 0 ? 1 : 0, maprec_after(w.closed_at, w.done_at).c_str(), w.grants.size(),
               w.dones, w.pp_asks_in_drain, w.pp_grants.size(), maprec_count_in(w.pp_dones, w.drain_rose_at, fell),
               maprec_count_in(w.pp_dones, fell, nm_cycle + 1), pair.missing, pair.extra, w.pp_errs,
               w.pp_unasked_at < 0 ? 1 : 0, w.port_dones.size(), w.port_errs, maprec_after(w.alarm_at, d.expired_at).c_str());
    }

    //! the processor's name commit beside the drain: its request waits at
    //! the face while the drain is up, standing from its first ask there to
    //! its grant, then the name's ERASE and WRITE are
    //! each granted and answered by one done, and its port finishes the
    //! commit once. A missing done and a doubled one are refused apart
    void maprec_grade_name_commit(const std::string& p, const MaprecDrainWatch& w) {
        const long fell = w.drain_fell_at;
        const MaprecPairing pair = maprec_pair_answers(w.pp_grants, w.pp_dones);
        ck((p + "the processor's name request waited at the device face in the drain, and no grant "
            "or done reached it there").c_str(),
           static_cast<unsigned long>(fell >= 0 && w.pp_asks_in_drain > 0
                                      && maprec_count_in(w.pp_grants, w.drain_rose_at, fell) == 0
                                      && maprec_count_in(w.pp_dones, w.drain_rose_at, fell) == 0), 1);
        ck((p + "the processor's name request stood on every clock from its first ask in the drain to its "
            "grant").c_str(),
           static_cast<unsigned long>(w.pp_asked_at >= 0 && !w.pp_grants.empty()
                                      && w.pp_grants[0] > w.pp_asked_at && w.pp_unasked_at < 0), 1);
        ck((p + "after the drain the processor was granted the name's ERASE and WRITE, and its port "
            "finished the commit once, with no err at its device face or its port").c_str(),
           static_cast<unsigned long>(fell >= 0 && w.pp_grants.size() == 2 && w.pp_grants[0] >= fell
                                      && w.port_dones.size() == 1 && w.port_dones[0] > w.pp_grants[1]
                                      && w.pp_errs == 0 && w.port_errs == 0), 1);
        ck((p + "no grant of the processor's went without its done").c_str(),
           static_cast<unsigned long>(pair.missing), 0);
        ck((p + "no done reached the processor beyond one per grant").c_str(),
           static_cast<unsigned long>(pair.extra), 0);
    }

    //! [DRAIN] 2. THE PORT ABANDONS ITS OWN WRITE. A SET_NAME has the
    //! processor port write the name record, ERASE then WRITE, and the
    //! memory withholds its answer to the WRITE's second-last byte past the
    //! port's 1,000 ms DEADLINE, which abandons the write, then answers
    //! `release_ms` after it. A REMOVE on the DEADLINE has the map writer
    //! ask for the face meanwhile, the attempts watch armed from it. The
    //! memory then owes the backend nothing, and the backend ends the
    //! abandoned write with one err, more than T_WSTARVE_MS_P after the
    //! answer and within the millisecond after. The port's retry and the
    //! map writer's write are each served once, the writer's one request up
    //! on every clock from its rise to its grant with no failure, both
    //! records whole and closed, and no alarm
    struct MaprecPortRun {
        bool framed = false;
        long name_status = -1;
        long held_at = -1;      //! the clock the memory began to withhold the lane
        long deadline_at = -1;  //! the clock the watch saw the port's DEADLINE
        long remove_status = -1;
        long answered_at = -1;
        std::vector<uint8_t> want;
    };

    //! the window after the name commit and the REMOVE: the input record
    //! without the aimed mapping, the saved output record and the name
    //! record of `name`, and the name record's offset in it
    bool maprec_port_window(const MaprecCtx& x, const char* name, std::vector<uint8_t>* want, uint32_t* off) {
        std::string hex = "0x80=";
        for (size_t i = 0; i < 64; i++) {
            char b[4];
            snprintf(b, sizeof b, "%02x", i < strlen(name) ? static_cast<unsigned char>(name[i]) : 0u);
            hex += b;
        }
        const MapSet in_left = maprec_without(x.in_saved, maprec_aim_mapping());
        RecAt at;
        const bool framed = maprec_codec_window({map_record(0x60, in_left, maprec_in_entries()),
            map_record(0x70, x.out_saved, maprec_out_entries()), hex}, want, &at);
        if (!framed || !at.count(0x80)) return false;
        *off = at[0x80].first;
        return true;
    }

    MaprecPortRun maprec_port_hold(const MaprecCtx& x, long release_ms) {
        static const char kName[] = "Drain-port";
        MaprecPortRun run;
        uint32_t off = 0;
        //! a hold or a DEADLINE never seen returns before the watch is armed:
        //! the arm must not grade the attempts of the one before it
        maprec_attempts = MaprecAttempts();
        run.framed = maprec_port_window(x, kName, &run.want, &off);
        nmem = x.area_saved;
        maprec_power_cycle("the port abandons its write", false);
        nm_watch_addr = NVM_AREA_BASE + off;
        nm_watch_hits.clear();
        maprec_drain_watch = MaprecDrainWatch();
        maprec_drain_watch.armed = true;
        const MaprecDrainWatch& w = maprec_drain_watch;
        run.name_status = maprec_set_entity_name(kName);
        //! the ERASE's lane and then the WRITE's begin at the record's first byte
        maprec_clock_until([&] { return nm_watch_hits.size() == 2; }, 2000 * kMapMs);
        nm_whold_addr = NVM_AREA_BASE + off + 8 + 64 - 2;
        if (maprec_clock_until([this] { return nm_wpend && nm_wwait > 0; }, 100 * kMapMs)) run.held_at = nm_cycle;
        nm_whold_addr = 0xFFFFFFFFu;
        if (run.held_at < 0 || !maprec_clock_until([&] { return w.port_errs == 1; }, 1200 * kMapMs)) return run;
        run.deadline_at = nm_cycle;
        maprec_attempts_arm(1u << maprec_input_rec(x).bit);
        run.remove_status = maprec_edit(0x002D, 0x000E, maprec_aim_mapping());
        while (nm_cycle < run.deadline_at + release_ms * kMapMs) step();
        nm_wwait = 0;
        if (maprec_clock_until([this] { return !nm_wpend; }, 4 * kMapMs)) run.answered_at = nm_cycle;
        maprec_clock_until([&] { return !w.port_dones.empty() && amr_dirty() == 0; }, 5000 * kMapMs);
        return run;
    }

    //! one request, up from its rise to its first grant, and no failure
    static bool maprec_request_stood(const MaprecAttempts& a) {
        return a.fails.empty() && a.requests.size() == 1 && !a.grants.empty() && a.grants[0] > a.requests[0]
               && (a.request_ends.empty() || a.request_ends[0] >= a.grants[0]);
    }

    //! the map writer's request, its fall and its grant, counted from `from`
    void maprec_print_writer_wait(const std::string& p, const MaprecAttempts& a, long from) {
        const long rq = a.requests.empty() ? -1 : a.requests[0];
        const long rf = a.request_ends.empty() ? -1 : a.request_ends[0];
        const long gn = a.grants.empty() ? -1 : a.grants[0];
        printf("  [i]    %sthe map writer's request %s, its fall %s, its grant %s clocks after the DEADLINE; "
               "requests %zu, failures %zu\n", p.c_str(), maprec_after(rq, from).c_str(),
               maprec_after(rf, from).c_str(), maprec_after(gn, from).c_str(), a.requests.size(), a.fails.size());
    }

    void maprec_drain_port_section(const MaprecCtx& x, long release_ms) {
        const std::string p = "[DRAIN] the port abandons its write, answered " + std::to_string(release_ms)
                              + " ms after its DEADLINE: ";
        const MaprecPortRun run = maprec_port_hold(x, release_ms);
        maprec_drain_watch.armed = false;
        maprec_attempts.armed = false;
        const MaprecDrainWatch& w = maprec_drain_watch;
        const MaprecAttempts& a = maprec_attempts;
        const long err_at = w.be_errs.empty() ? -1 : w.be_errs[0];
        const long waited = (err_at < 0 || run.answered_at < 0) ? -1 : err_at - run.answered_at;
        printf("  [i]    %sheld %s clocks before the DEADLINE; backend errs %zu, the first %ld clocks after "
               "the answer; port op errs %ld, dones %zu, the first %s clocks after the answer; map grants %zu, "
               "dones %ld, errs %ld; alarm %s\n", p.c_str(), maprec_after(run.deadline_at, run.held_at).c_str(),
               w.be_errs.size(), waited, w.port_errs, w.port_dones.size(),
               maprec_after(w.port_dones.empty() ? -1 : w.port_dones[0], run.answered_at).c_str(),
               w.grants.size(), w.dones, w.engine_errs, maprec_after(w.alarm_at, run.answered_at).c_str());
        maprec_print_writer_wait(p, a, run.deadline_at);
        ck((p + "SET_NAME and the REMOVE SUCCESS, the window framed (premise)").c_str(),
           static_cast<unsigned long>(run.name_status == 0 && run.remove_status == 0 && run.framed), 1);
        ck((p + "the memory withheld the name's second-last byte and the port abandoned the write on "
            "its DEADLINE (premise)").c_str(),
           static_cast<unsigned long>(run.deadline_at >= 0 && run.answered_at > run.deadline_at), 1);
        ck((p + "the backend ended the abandoned write with one err, more than T_WSTARVE_MS_P after "
            "the memory's answer and within the millisecond after").c_str(),
           static_cast<unsigned long>(w.be_errs.size() == 1 && waited > kStarveMs * kMapMs
                                      && waited <= (kStarveMs + 1) * kMapMs + kEdgeSlack), 1);
        ck((p + "the port's retry finished the commit once, with no err but its DEADLINE, and the map "
            "writer's write was granted once and done, no alarm").c_str(),
           static_cast<unsigned long>(w.port_errs == 1 && w.port_dones.size() == 1 && w.engine_errs == 0
                                      && w.grants.size() == 1 && w.dones == 1 && w.alarm_at < 0), 1);
        ck((p + "the map writer's one request stood on every clock from its rise to its grant, with no "
            "failure").c_str(), static_cast<unsigned long>(maprec_request_stood(a)), 1);
        ck((p + "both records whole and closed").c_str(),
           static_cast<unsigned long>(nmem == run.want && !maprec_record_open(0x80)
                                      && !maprec_record_open(0x60)), 1);
    }

    //! [DRAIN] 3. THE MEMORY NEVER ANSWERS. The hold of arm 1, never
    //! released: the memory owes the backend its answer for the whole run,
    //! so the starve bound never runs (the ruled quarantine). The drain
    //! rises at the expiry and stays up, and the backend gives no terminal.
    //! As in case 19 one clock late, each of the two later attempts
    //! relatches 500 ms after the last failure, within the millisecond
    //! after, requests, is never granted and ends on the deadline clock of
    //! its own request; the third failure gives the record up, the record
    //! dirty and no alarm to its edge, and the alarm then holds on every
    //! clock of the 1,000 ms the case runs on, with no fourth attempt
    void maprec_drain_held_section(const MaprecCtx& x) {
        const std::string p = "[DRAIN] the memory never answers: ";
        const MaprecDrainRun d = maprec_drain_hold(x, "the memory never answers", -1);
        const MaprecAttempts& live = maprec_attempts;
        if (d.expired_at >= 0) maprec_clock_until([&] { return live.fails.size() >= 3; }, 4000 * kMapMs);
        const long end = live.fails.size() >= 3 ? live.fails[2] + 1000 * kMapMs : -1;
        while (nm_cycle < end) step();
        maprec_attempts.armed = false;
        maprec_drain_watch.armed = false;
        const MaprecAttempts a = maprec_attempts;
        const MaprecDrainWatch w = maprec_drain_watch;
        const bool alarm = amr_alarm_out();
        const uint32_t dirty = amr_dirty();
        nm_wwait = 0;
        maprec_clock_until([this] { return !nm_wpend; }, 4 * kMapMs);
        nm_watch_addr = 0xFFFFFFFFu;
        printf("  [i]    %sdrain fell %s after the expiry; backend errs %zu, dones %ld; grants %zu; the alarm "
               "fell %s clocks after it rose\n", p.c_str(), maprec_after(w.drain_fell_at, d.expired_at).c_str(),
               w.be_errs.size(), w.be_dones, w.grants.size(), maprec_after(w.alarm_fell_at, w.alarm_at).c_str());
        maprec_print_attempts("[DRAIN] the memory never answers", a);
        const long give_up = a.fails.size() == 3 ? a.fails[2] + 1 : -1;
        ck((p + "the writer's wait expired on its deadline clock (premise)").c_str(),
           static_cast<unsigned long>(d.dl.d >= 0 && d.expired_at == d.dl.d && !a.fails.empty()
                                      && a.fails[0] == d.expired_at), 1);
        ck((p + "the drain rose at the expiry and never fell").c_str(),
           static_cast<unsigned long>(w.drain_rose_at > d.expired_at && w.drain_rose_at <= d.expired_at + kEdgeSlack
                                      && w.drain_fell_at < 0), 1);
        ck((p + "the backend gave no terminal").c_str(),
           static_cast<unsigned long>(w.be_errs.size() + w.be_dones), 0);
        ck((p + "the abandoned write holds the device face: two more attempts, each a request never "
            "granted and ended by its expiry on the deadline clock of its own request").c_str(),
           static_cast<unsigned long>(maprec_ungranted_retries(a)), 1);
        ck((p + "each next attempt relatched 500 ms or more after the last failure, with no request or "
            "grant before it").c_str(), static_cast<unsigned long>(maprec_early_retries(a, 2)), 0);
        ck((p + "each back-off ended within the millisecond after its 500 ms").c_str(),
           static_cast<unsigned long>(maprec_late_backoffs(a, 2)), 0);
        ck((p + "the third failure gives the record up: the record dirty and no alarm to its edge, then "
            "the alarm on every clock to the end, nothing dirty and no fourth attempt").c_str(),
           static_cast<unsigned long>(give_up >= 0 && a.alarm_rose == give_up && a.dirty_fell == give_up
                                      && w.alarm_fell_at < 0 && alarm && dirty == 0
                                      && a.relatches.size() == 2 && w.grants.size() == 1), 1);
    }

    //! the firmware's words to the backend (PP_NVM_STAT's strobes) and what
    //! it reads there
    static constexpr uint16_t kNvmStat = 0x93C;
    static constexpr uint32_t kNvmHeartbeat = 1u << 0;
    static constexpr uint32_t kNvmAck = 1u << 1;
    static constexpr uint32_t kNvmStart = 1u << 2;
    static constexpr uint32_t kNvmArm = 1u << 3;
    static constexpr uint32_t kNvmAttest = 1u << 4;
    static constexpr uint32_t kNvmBacked = 1u << 6;
    static constexpr uint32_t kNvmDirty = 1u << 8;
    static constexpr uint32_t kNvmCommitting = 1u << 10;
    static constexpr uint32_t kNvmCaptured = 1u << 16;
    static constexpr uint32_t kNvmCaptureValid = 1u << 18;
    static constexpr uint32_t kNvmAttested = 1u << 19;
    static constexpr uint32_t kNvmAckRefused = 1u << 20;
    static constexpr uint32_t kNvmArmRefused = 1u << 21;
    static constexpr uint32_t kNvmPend = 1u << 22;

    //! a REBOOT of the entity (IEEE 1722.1-2021 7.4.43), its payload the
    //! ENTITY descriptor's type and index. The processor raises its request
    //! while the answer is still in the datapath's frame store, and
    //! await_aecp clocks the design without step(), so the watch reads the
    //! reboot controller on each of its clocks
    long maprec_reboot_entity() {
        const std::vector<uint8_t> f = aecp_request(0x002A, dynmap_sq++, std::vector<uint8_t>(4, 0));
        inject(f.data(), f.size(), 40);
        const auto watch = [this](int) { maprec_drain_watch_reboot(&maprec_drain_watch); };
        const long status = aecp_status(await_aecp(200000, watch));
        watch(0);
        return status;
    }

    //! one commit of the window by the firmware: the copy taken under the
    //! capture's hold, the status between the attestation and the start, the
    //! status before the acknowledgement, the clock its write began, and the
    //! status after it
    struct MaprecCommit {
        std::vector<uint8_t> copy;
        uint32_t attested = 0;
        uint32_t committing = 0;
        long ack_at = -1;
        uint32_t acked = 0;
    };

    //! clocks the flash takes in the model of a commit: the start and the
    //! acknowledgement are apart, so a reload that leaves between them shows
    static constexpr long kFlashClocks = 64;

    //! arm, copy, attest, start, and the acknowledgement that quotes the
    //! capture
    MaprecCommit maprec_commit_the_window() {
        constexpr uint16_t kNvmSel = 0x934;
        constexpr uint16_t kNvmData = 0x938;
        MaprecCommit c;
        axi_write(kNvmStat, kNvmArm);
        c.copy = nmem;
        axi_write(kNvmStat, kNvmAttest);
        c.attested = axi_read(kNvmStat);
        axi_write(kNvmStat, kNvmStart);
        for (long k = 0; k < kFlashClocks; k++) step();
        axi_write(kNvmSel, 5);
        const uint32_t capture = axi_read(kNvmData);
        c.committing = axi_read(kNvmStat);
        c.ack_at = nm_cycle;
        axi_write(kNvmStat, kNvmAck | (capture << 16));
        for (long k = 0; k < kEdgeSlack; k++) step();
        c.acked = axi_read(kNvmStat);
        return c;
    }

    //! an open, valid and attested capture of dirty work under a live writer,
    //! nothing pending or refused, and `committing` kNvmCommitting or 0
    static bool maprec_capture_stands(uint32_t stat, uint32_t committing) {
        constexpr uint32_t kStands = kNvmBacked | kNvmDirty | kNvmCaptured | kNvmCaptureValid | kNvmAttested;
        constexpr uint32_t kRead = kStands | kNvmCommitting | kNvmAckRefused | kNvmArmRefused | kNvmPend;
        return (stat & kRead) == (kStands | committing);
    }

    //! the acknowledgement retired the capture with no refusal, and the
    //! reload waited on every clock to it
    static bool maprec_commit_ended_the_wait(const MaprecCommit& c, const MaprecDrainWatch& w) {
        const uint32_t left = c.acked & (kNvmBacked | kNvmDirty | kNvmCaptured | kNvmAckRefused | kNvmPend);
        return left == kNvmBacked && w.capture_closed_at > c.ack_at && w.reboot_left_at > w.capture_closed_at
               && w.reboot_left_at <= w.capture_closed_at + kEdgeSlack;
    }

    //! [DRAIN] 4. A REBOOT DURING THE STARVED WRITE. The first arm again,
    //! with a live writer and no SET_NAME: a heartbeat and a REBOOT come 100 ms
    //! before the expiry, while the record's write is held. The reload waits
    //! through the abandoned write, its err and the back-off to the second
    //! attempt's done, then for the firmware's commit of the window, to the
    //! accepted acknowledgement and no longer. A reload that left before it,
    //! or a flash write of a copy not yet attested, leaves the next boot the
    //! old slot, without the edit
    void maprec_drain_reboot_section(const MaprecCtx& x) {
        const std::string p = "[DRAIN] a REBOOT during the starved write: ";
        const MapSet in_left = maprec_without(x.in_saved, maprec_aim_mapping());
        long status = -1;
        const MaprecDrainRun d = maprec_drain_hold(x, "a REBOOT during the starved write", 100, [&] {
            axi_write(kNvmStat, kNvmHeartbeat);
            status = maprec_reboot_entity();
        }, 100);
        maprec_writes_to_quiet(4000);
        for (long c = 0; c < 2 * kMapMs; c++) step();
        const MaprecDrainWatch at_done = maprec_drain_watch;
        const uint32_t stat = axi_read(kNvmStat);
        const MaprecCommit commit = maprec_commit_the_window();
        const MaprecDrainWatch w = maprec_drain_watch;
        maprec_drain_watch.armed = false;
        maprec_attempts.armed = false;
        printf("  [i]    %sthe reload began to wait %s after the expiry; the second attempt's done came %s after "
               "it, the acknowledgement %s; the wait ended %s after the capture closed, %s after the done\n", p.c_str(),
               maprec_after(w.reboot_at, d.expired_at).c_str(), maprec_after(w.done_at, d.expired_at).c_str(),
               maprec_after(commit.ack_at, d.expired_at).c_str(),
               maprec_after(w.reboot_left_at, w.capture_closed_at).c_str(),
               maprec_after(w.reboot_left_at, w.done_at).c_str());
        ck((p + "the REBOOT SUCCESS, and the reload waiting before the writer's wait expired on its deadline "
            "clock (premise)").c_str(),
           static_cast<unsigned long>(status == 0 && d.expired_at >= 0 && d.expired_at == d.dl.d
                                      && w.reboot_at >= 0 && w.reboot_at < d.expired_at), 1);
        ck((p + "the backend ended the write and the second attempt wrote the record (premise)").c_str(),
           static_cast<unsigned long>(w.be_errs.size() == 1 && w.dones == 1 && w.done_at > w.be_errs[0]
                                      && w.alarm_at < 0), 1);
        ck((p + "the reload waited on every clock to the second attempt's done, and after it with the record "
            "written but not committed").c_str(),
           static_cast<unsigned long>(at_done.done_at >= 0 && at_done.reboot_at >= 0 && at_done.reboot_left_at < 0
                                      && (stat & (kNvmBacked | kNvmDirty | kNvmPend)) == (kNvmBacked | kNvmDirty)), 1);
        const bool attested = maprec_capture_stands(commit.attested, 0);
        const bool committing = maprec_capture_stands(commit.committing, kNvmCommitting);
        const bool acknowledged = maprec_commit_ended_the_wait(commit, w);
        ck((p + "the capture attested and the record dirty before the firmware starts the flash write").c_str(),
           static_cast<unsigned long>(attested), 1);
        ck((p + "the capture attested and the record dirty while the firmware writes the flash").c_str(),
           static_cast<unsigned long>(committing), 1);
        ck((p + "the reload waited on every clock to the acknowledgement that quotes the capture, which the "
            "backend accepted").c_str(), static_cast<unsigned long>(acknowledged), 1);
        const bool durable = attested && committing && acknowledged;
        nmem = durable ? commit.copy : x.area_saved;
        maprec_power_cycle("a REBOOT during the starved write, the next boot", false);
        maprec_grade_both("a REBOOT during the starved write, the next boot", in_left, x.out_saved);
    }

    //! [DRAIN] 5. A REBOOT AFTER THE GIVE-UP. The memory never answers, as in
    //! arm 3, under a writer whose heartbeats go on. The record is
    //! open for good, so nvm_pend stays 1 and nothing can clear it before a
    //! reset. The alarm of the give-up revokes nvm_backed by itself, before
    //! any heartbeat, and for as long as it stands, whatever heartbeat
    //! follows. The reload then waits for nothing: the edit is lost, and a
    //! wait could not have saved it
    void maprec_drain_reboot_given_up_section(const MaprecCtx& x) {
        const std::string p = "[DRAIN] a REBOOT after the give-up: ";
        const auto beat = [this] { axi_write(kNvmStat, kNvmHeartbeat); };
        const MaprecDrainRun d = maprec_drain_hold(x, "a REBOOT after the give-up", -1, beat, 100);
        const MaprecDrainWatch& live = maprec_drain_watch;
        uint32_t before = 0;
        for (int beats = 0; beats < 10 && live.alarm_at < 0; beats++) {
            beat();
            before = axi_read(kNvmStat);
            maprec_clock_until([&] { return live.alarm_at >= 0; }, 500 * kMapMs);
        }
        for (long c = 0; c < kEdgeSlack; c++) step();
        const uint32_t alarmed = axi_read(kNvmStat);
        beat();
        const uint32_t after = axi_read(kNvmStat);
        const long status = maprec_reboot_entity();
        maprec_clock_until([&] { return live.reboot_left_at >= 0; }, 100 * kMapMs);
        maprec_drain_watch.armed = false;
        maprec_attempts.armed = false;
        const MaprecDrainWatch w = maprec_drain_watch;
        nm_wwait = 0;
        maprec_clock_until([this] { return !nm_wpend; }, 4 * kMapMs);
        nm_watch_addr = 0xFFFFFFFFu;
        printf("  [i]    %sREBOOT status %ld; the alarm rose %s after the expiry; the reload began to wait %s after "
               "the alarm and ended its wait %s after that\n", p.c_str(), status,
               maprec_after(w.alarm_at, d.expired_at).c_str(),
               maprec_after(w.reboot_at, w.alarm_at).c_str(), maprec_after(w.reboot_left_at, w.reboot_at).c_str());
        ck((p + "the writer live and the record pending at the last heartbeat before the give-up (premise)").c_str(),
           static_cast<unsigned long>(d.expired_at >= 0
                                      && (before & (kNvmBacked | kNvmPend)) == (kNvmBacked | kNvmPend)), 1);
        ck((p + "the REBOOT SUCCESS, asked once the alarm stood (premise)").c_str(),
           static_cast<unsigned long>(status == 0 && w.alarm_at >= 0 && w.reboot_at > w.alarm_at), 1);
        ck((p + "the alarm alone makes the writer not live, before the next heartbeat, and the record stays "
            "pending").c_str(), static_cast<unsigned long>(alarmed & (kNvmBacked | kNvmPend)), kNvmPend);
        ck((p + "the record stays pending, and a heartbeat after the alarm does not make the writer live "
            "again").c_str(), static_cast<unsigned long>(after & (kNvmBacked | kNvmPend)), kNvmPend);
        ck((p + "the reload waited for nothing: its wait lasted one clock").c_str(),
           static_cast<unsigned long>(w.reboot_left_at < 0 ? 0 : w.reboot_left_at - w.reboot_at), 1);
    }

    //! the saved lists are ADDed onto an empty map, as the dynmap leg's
    //! empty section leaves it: an ADD onto the power-on identity map
    //! answers BAD_ARGUMENTS. Its records are written before the saved
    //! section's change, so that change opens its own first-dirty window
    void maprec_drain_clear(const MaprecCtx& x) {
        const MapSet none;
        ck("[DRAIN] REMOVE every SPI 0 mapping SUCCESS (premise)",
           static_cast<unsigned long>(maprec_edit(0x002D, 0x000E, x.in_id)), 0);
        ck("[DRAIN] REMOVE every SPO 0 mapping SUCCESS (premise)",
           static_cast<unsigned long>(maprec_edit(0x002D, 0x000F, x.out_id)), 0);
        std::vector<uint8_t> area_empty;
        RecAt at;
        maprec_await_records("drain, emptied", none, none, &area_empty, &at);
    }

    void maprec_drain_section() {
        printf("-- [DRAIN] the write the map writer abandons before its last byte --\n");
        MaprecCtx x;
        if (!maprec_first_boot()) return;
        maprec_drain_clear(x);
        if (!maprec_saved_section(x)) return;
        maprec_drain_released_section(x);
        maprec_drain_port_section(x, 100);
        maprec_drain_port_section(x, 700);
        maprec_drain_held_section(x);
        maprec_drain_reboot_section(x);
        maprec_drain_reboot_given_up_section(x);
    }
    #endif
    #endif

    #ifdef MAPREC_MP_TB
    // ==================================================================
    //  [MAPREC] #637 ACROSS PORTS (D3 18.4; Milan v1.2 5.3.10.1; the #637
    //  ruling, PR #768 comment 6269988820). The final state of a saved
    //  configuration comes back whatever the port order. On the 8x8 shape a
    //  stream channel belongs to one of eight dynamic OUTPUT ports, and a
    //  controller may move it from one port to another: the restore first
    //  takes every reset set down, so a saved set never meets another port's
    //  reset set. Graded on GET_AUDIO_MAP, on every key's owner and cluster
    //  in the stores, and on the crossbar RAM against its own reading before
    //  the power cycle. On the 4x4 shape the four dynamic INPUT ports hold
    //  disjoint clusters, so nothing moves between them; the leg grades the
    //  first and last ports' records, an emptied port between them, and the
    //  last port's put-back under a restored narrower format.
    // ==================================================================
    #if NSTREAMS_TB == 8
    static constexpr uint16_t kMpTy = 0x000F;   //! STREAM_PORT_OUTPUT
    static constexpr uint32_t kMpRid = 0x70;
    static constexpr int kMpPorts = 8;
    static constexpr uint16_t kMpCh = 8;
    #else
    static constexpr uint16_t kMpTy = 0x000E;   //! STREAM_PORT_INPUT
    static constexpr uint32_t kMpRid = 0x60;
    static constexpr int kMpPorts = 4;
    static constexpr uint16_t kMpCh = 4;
    #endif
    using MpSets = std::array<MapSet, kMpPorts>;

    //! a set in GET_AUDIO_MAP order: an output's by stream channel key, an
    //! input's by cluster
    static void mp_order(MapSet* s) {
        std::sort(s->begin(), s->end(), [](const std::array<uint16_t, 4>& a,
                                           const std::array<uint16_t, 4>& b) {
            return (kMpTy == 0x000F) ? (a[0] * 8 + a[1] < b[0] * 8 + b[1]) : (a[2] < b[2]);
        });
    }
    static MpSets mp_identity() {
        MpSets s;
        for (int p = 0; p < kMpPorts; p++) s[p] = identity_set(kMpCh, static_cast<uint16_t>(p));
        return s;
    }
    std::string mp_record(int p, const MapSet& s) {
        const uint16_t port = static_cast<uint16_t>(p);
        return map_record(kMpRid + static_cast<uint32_t>(p), s,
                          (kMpTy == 0x000F) ? maprec_out_entries(port) : maprec_in_entries(port));
    }

    //! the stores against the sets: an output key's owner flag, owner port
    //! and cluster; an input cluster key's {en, AVB, stream, channel}
    long mp_store_off(const MpSets& want) {
        long off = 0;
        for (uint32_t k = 0; k < static_cast<uint32_t>(kMpPorts) * kMpCh; k++) {
            uint32_t v = 0;
            uint32_t own = 0;
            uint32_t word = 0;
            for (int p = 0; p < kMpPorts; p++)
                for (const std::array<uint16_t, 4>& m : want[p]) {
                    if (kMpTy == 0x000F && static_cast<uint32_t>(m[0] * 8 + m[1]) == k) {
                        v = 1;
                        own = static_cast<uint32_t>(p);
                        word = m[2];
                    }
                    if (kMpTy == 0x000E && static_cast<uint32_t>(p * kMpCh + m[2]) == k)
                        word = 0x80u | (static_cast<uint32_t>(m[0]) << 3) | m[1];
                }
            #if NSTREAMS_TB == 8
            const uint32_t gv = vfield(dut->rootp->milan_datapath__DOT__amap_out_owner_v_r, k, 1);
            const uint32_t go = vfield(dut->rootp->milan_datapath__DOT__amap_out_owner_r, 16 * k, 16);
            const uint32_t gc = vfield(dut->rootp->milan_datapath__DOT__amap_out_cluster_r, 16 * k, 16);
            if (gv != v || (v && (go != own || gc != word))) off++;
            #else
            (void)v;
            (void)own;
            if (vfield(dut->rootp->milan_datapath__DOT__amap_in_store_r, 8 * k, 8) != word) off++;
            #endif
        }
        return off;
    }

    //! the crossbar RAM this direction routes through: the capture RAM's
    //! stream channel keys, or the render RAM's physical keys
    std::vector<uint32_t> mp_ram() {
        std::vector<uint32_t> r;
        for (uint32_t k = 0; k < 64; k++)
            r.push_back((kMpTy == 0x000F) ? (dynmap_ram_rd(0x100u | k) & 0x1FFFu)
                                          : (dynmap_ram_rd(k) & 0xFFu));
        return r;
    }

    //! every port's page, every key's owner, and the RAM against `ram`
    //! unless it is null
    void mp_grade(const char* tag, const MpSets& want, const std::vector<uint32_t>* ram) {
        char t[200];
        for (int p = 0; p < kMpPorts; p++) {
            snprintf(t, sizeof t, "%s: port %d", tag, p);
            maprec_grade_page(t, kMpTy, want[p], static_cast<uint16_t>(p));
        }
        snprintf(t, sizeof t, "[MAPREC] %s: every key's owner and cluster in the stores", tag);
        ck(t, static_cast<unsigned long>(mp_store_off(want)), 0);
        if (ram == nullptr) return;
        const std::vector<uint32_t> now = mp_ram();
        long off = 0;
        for (size_t k = 0; k < now.size() && k < ram->size(); k++)
            if (now[k] != (*ram)[k]) off++;
        snprintf(t, sizeof t, "[MAPREC] %s: the crossbar RAM routes as the reference", tag);
        ck(t, static_cast<unsigned long>(off), 0);
    }

    //! the writer's records for `ports`, then the power cycle and the grade
    //! against the live state the edits left
    void mp_save_and_restore(const char* tag, const MpSets& want, const std::vector<int>& ports) {
        char t[200];
        snprintf(t, sizeof t, "%s, live", tag);
        const std::vector<uint32_t> ram = mp_ram();
        mp_grade(t, want, nullptr);
        std::vector<std::string> recs;
        for (int p : ports) recs.push_back(mp_record(p, want[p]));
        std::vector<uint8_t> area;
        RecAt at;
        const bool framed = maprec_codec_window(recs, &area, &at);
        snprintf(t, sizeof t, "[MAPREC] %s: the window holds the codec's records and the "
                 "pend has fallen", tag);
        ck(t, static_cast<unsigned long>(
               framed && maprec_wait_for_the_window(area, 4000 * kMapMs) >= 0), 1);
        maprec_power_cycle(tag, false);
        snprintf(t, sizeof t, "%s, after the power cycle", tag);
        mp_grade(t, want, &ram);
        maprec_grade_stat(t, false, false);
    }

    //! one restore of a window the codec frames from `recs`, graded on the
    //! sets and the RAM `ram`
    void mp_restore_case(const char* tag, const std::vector<std::string>& recs,
                         const MpSets& want, const std::vector<uint32_t>& ram, bool fail) {
        std::vector<uint8_t> area;
        RecAt at;
        char t[200];
        snprintf(t, sizeof t, "[MAPREC] %s: the codec frames the records", tag);
        const bool framed = maprec_codec_window(recs, &area, &at);
        ck(t, static_cast<unsigned long>(framed), 1);
        if (!framed) return;
        nmem = area;
        maprec_power_cycle(tag, false);
        mp_grade(tag, want, &ram);
        maprec_grade_stat(tag, fail, false);
    }

    long mp_edit(const char* what, uint16_t cmd, int port, const MapSet& set) {
        char t[200];
        snprintf(t, sizeof t, "[MAPREC] %s SUCCESS", what);
        const long st = maprec_edit(cmd, kMpTy, set, static_cast<uint16_t>(port));
        ck(t, static_cast<unsigned long>(st), 0);
        return st;
    }
    static void mp_move(MpSets* s, int p, const std::array<uint16_t, 4>& m, bool add) {
        MapSet& set = (*s)[p];
        if (add) set.push_back(m);
        else set.erase(std::remove(set.begin(), set.end(), m), set.end());
        mp_order(&set);
    }

    #if NSTREAMS_TB == 8
    //! TRANSFERS IN BOTH PORT ORDERS AND A CYCLIC SWAP, saved by the writer
    void mp_out_section(const MpSets& id, const std::vector<uint32_t>& ram_id) {
        MpSets s = id;
        //! port 1 gives stream 1 channel 0 up and port 0, before it in the
        //! walk, takes it to its cluster 8
        mp_edit("transfers: port 1 REMOVE s1.c0", 0x002D, 1, {{1, 0, 0, 0}});
        mp_move(&s, 1, {1, 0, 0, 0}, false);
        mp_edit("transfers: port 0 ADD s1.c0 to cluster 8", 0x002C, 0, {{1, 0, 8, 0}});
        mp_move(&s, 0, {1, 0, 8, 0}, true);
        //! port 0 gives stream 0 channel 1 up and port 7, the last, takes it
        mp_edit("transfers: port 0 REMOVE s0.c1", 0x002D, 0, {{0, 1, 1, 0}});
        mp_move(&s, 0, {0, 1, 1, 0}, false);
        mp_edit("transfers: port 7 ADD s0.c1 to cluster 8", 0x002C, 7, {{0, 1, 8, 0}});
        mp_move(&s, 7, {0, 1, 8, 0}, true);
        //! a cycle: port 2 takes stream 3's channel 0, port 3 stream 4's,
        //! port 4 stream 2's
        for (int p = 2; p <= 4; p++) {
            const std::array<uint16_t, 4> m = {static_cast<uint16_t>(p), 0, 0, 0};
            mp_edit("transfers: the cycle's REMOVE", 0x002D, p, {m});
            mp_move(&s, p, m, false);
        }
        for (int p = 2; p <= 4; p++) {
            const std::array<uint16_t, 4> m = {static_cast<uint16_t>(p == 4 ? 2 : p + 1), 0, 0, 0};
            mp_edit("transfers: the cycle's ADD", 0x002C, p, {m});
            mp_move(&s, p, m, true);
        }
        mp_save_and_restore("transfers", s, {0, 1, 2, 3, 4, 7});
        //! CONFLICTING KEYS ACROSS PORTS: port 0's record (its power-on set)
        //! and port 7's ({s0.c0 to cluster 0}) both claim stream 0 channel 0.
        //! Port 0's set is ADDed first; port 7's is refused and its reset set
        //! comes back (D3 8.3)
        mp_restore_case("conflicting keys across ports",
                        {mp_record(0, id[0]), mp_record(7, {{0, 0, 0, 0}})}, id, ram_id, false);
        //! A REFUSED PUT-BACK: port 0's saved set claims stream 7 channel 0
        //! and port 7's record is erased, so port 7's reset set cannot come
        //! back. The walk rolls every map back and PP_STAT says it failed
        MapSet p0 = id[0];
        p0.push_back({7, 0, 8, 0});
        mp_order(&p0);
        mp_restore_case("refused put-back", {mp_record(0, p0)}, id, ram_id, true);
    }
    #else
    //! THE FIRST AND LAST INPUT PORTS AND AN EMPTIED ONE, saved by the
    //! writer, then the last port's put-back under a narrower format
    void mp_in_section(const MpSets& id) {
        MpSets s = id;
        //! port 0, the first: cluster 0 takes stream 3 channel 1, cluster 1
        //! is emptied
        mp_edit("inputs: port 0 REMOVE clusters 0 and 1", 0x002D, 0,
                {{0, 0, 0, 0}, {0, 1, 1, 0}});
        mp_move(&s, 0, {0, 0, 0, 0}, false);
        mp_move(&s, 0, {0, 1, 1, 0}, false);
        mp_edit("inputs: port 0 ADD s3.c1 to cluster 0", 0x002C, 0, {{3, 1, 0, 0}});
        mp_move(&s, 0, {3, 1, 0, 0}, true);
        //! port 2 empties
        mp_edit("inputs: port 2 REMOVE every mapping", 0x002D, 2, id[2]);
        s[2].clear();
        //! port 3, the last: cluster 3 takes stream 0 channel 0
        mp_edit("inputs: port 3 REMOVE cluster 3", 0x002D, 3, {{3, 3, 3, 0}});
        mp_move(&s, 3, {3, 3, 3, 0}, false);
        mp_edit("inputs: port 3 ADD s0.c0 to cluster 3", 0x002C, 3, {{0, 0, 3, 0}});
        mp_move(&s, 3, {0, 0, 3, 0}, true);
        mp_save_and_restore("inputs", s, {0, 2, 3});
        //! THE LAST PORT'S PUT-BACK: STREAM_INPUT 3's format record narrows
        //! it to 2 channels, so port 3's saved set (channel 2 of stream 3) is
        //! refused and its reset set, clipped to 2 channels, comes back. The
        //! reference is a boot over the format record alone
        uint64_t f3 = 0;
        current_channels(0x0005, 3, &f3);
        char fmt33[40];
        snprintf(fmt33, sizeof fmt33, "0x33=%016llx", static_cast<unsigned long long>(
                     (f3 & ~(0x3FFull << 22)) | (2ull << 22)));
        MpSets clip = id;
        clip[3] = identity_set(2, 3);
        std::vector<uint8_t> area;
        RecAt at;
        ck("[MAPREC] put-back, last port: the codec frames the format alone",
           static_cast<unsigned long>(maprec_codec_window({fmt33}, &area, &at)), 1);
        nmem = area;
        maprec_power_cycle("put-back reference", false);
        const std::vector<uint32_t> ram_ref = mp_ram();
        mp_restore_case("put-back, last port", {fmt33, mp_record(3, s[3])}, clip, ram_ref, false);
    }
    #endif

    void maprec_multiport_section() {
        printf("-- [MAPREC] #637: the channel-map records across %d dynamic %s ports --\n",
               kMpPorts, (kMpTy == 0x000F) ? "output" : "input");
        if (!maprec_first_boot()) return;
        const MpSets id = mp_identity();
        const std::vector<uint32_t> ram_id = mp_ram();
        mp_grade("first boot", id, nullptr);
        maprec_grade_stat("first boot", false, true);
        #if NSTREAMS_TB == 8
        mp_out_section(id, ram_id);
        ck("[MAPREC] every page ran (vacuity guard)", static_cast<unsigned long>(maprec_pages),
           5 * kMpPorts);
        #else
        mp_in_section(id);
        ck("[MAPREC] every page ran (vacuity guard)", static_cast<unsigned long>(maprec_pages),
           4 * kMpPorts);
        #endif
        bring_the_datapath_out_of_reset();
    }
    #endif

    // ==================================================================
    //  DELETED 2026-08-13: the 5.5.2.7 SRP-only licence at t>0 straight from reset.
    //  SUBJECT GONE. hdl/ieee8021q/srp/ is deleted in full - applicant,
    //  registrar, TA registrar, walker, ingress, context table, MRPDU
    //  serializer, timers and KL_lwsrp_bw_gate. SRP is the protocol
    //  processor's KL_srp_top now and it publishes a class-D face, not an
    //  attribute-row table: milan_datapath ties srp_ctx_gnt_w,
    //  srp_ctx_rd_sid_w, srp_ctx_rd_stat_w, lwsrp_tx_count and
    //  lwsrp_rx_pdus to zero, so the 0x800 window's SRP master and the
    //  0x85C readback are STRUCTURAL ZEROS with nothing behind them.
    //
    //  AND THE LICENCE ITSELF IS OUT OF REACH ON THIS LEG, which is the
    //  part worth stating plainly rather than burying. The processor only
    //  declares a Talker Advertise for a source that is DECLARING, and
    //  acmp_declaring_o is reachable only through a MAAP ALLOC_DA success.
    //  milan_dp elaborates KL_maap at the silicon rate (MAAP_CLK_HZ_P
    //  defaults to MILAN_CLK_FREQ_HZ = 100 MHz), so its Annex B claim walk
    //  - 3 probes x ~500 ms plus announce - is ~1.5e8 cycles away.
    //  MEASURED: still PROBING after 40,000,000 cycles, and the first MSRP
    //  and MVRP frames appear only somewhere inside that window. A leg that
    //  waited for them would add ~25 minutes per elaboration to a nine-leg
    //  suite.
    //
    //  WHERE THE COVERAGE IS NOW: tb/verilator/pp_shadow compresses BOTH
    //  the processor's millisecond and KL_maap's onto one grid, and grades
    //  the DA gate, the SUCCESS PROBE_TX answer with its stream_id and
    //  stream_dest_mac, and the MSRP/MVRP frames on the shared control
    //  lane. The processor's own repository grades the SRP state machines.
    // ==================================================================
    // ==================================================================
    //  DELETED 2026-08-13: the Milan 4.3.3.1 declaration gate (cold boot silent, probe opens, lapse withdraws).
    //  SUBJECT GONE. hdl/ieee8021q/srp/ is deleted in full - applicant,
    //  registrar, TA registrar, walker, ingress, context table, MRPDU
    //  serializer, timers and KL_lwsrp_bw_gate. SRP is the protocol
    //  processor's KL_srp_top now and it publishes a class-D face, not an
    //  attribute-row table: milan_datapath ties srp_ctx_gnt_w,
    //  srp_ctx_rd_sid_w, srp_ctx_rd_stat_w, lwsrp_tx_count and
    //  lwsrp_rx_pdus to zero, so the 0x800 window's SRP master and the
    //  0x85C readback are STRUCTURAL ZEROS with nothing behind them.
    //
    //  AND THE LICENCE ITSELF IS OUT OF REACH ON THIS LEG, which is the
    //  part worth stating plainly rather than burying. The processor only
    //  declares a Talker Advertise for a source that is DECLARING, and
    //  acmp_declaring_o is reachable only through a MAAP ALLOC_DA success.
    //  milan_dp elaborates KL_maap at the silicon rate (MAAP_CLK_HZ_P
    //  defaults to MILAN_CLK_FREQ_HZ = 100 MHz), so its Annex B claim walk
    //  - 3 probes x ~500 ms plus announce - is ~1.5e8 cycles away.
    //  MEASURED: still PROBING after 40,000,000 cycles, and the first MSRP
    //  and MVRP frames appear only somewhere inside that window. A leg that
    //  waited for them would add ~25 minutes per elaboration to a nine-leg
    //  suite.
    //
    //  WHERE THE COVERAGE IS NOW: tb/verilator/pp_shadow compresses BOTH
    //  the processor's millisecond and KL_maap's onto one grid, and grades
    //  the DA gate, the SUCCESS PROBE_TX answer with its stream_id and
    //  stream_dest_mac, and the MSRP/MVRP frames on the shared control
    //  lane. The processor's own repository grades the SRP state machines.
    // ==================================================================
    // ---- THE ADVERTISED SHAPE AT N > 1 (2026-07-27) --------------------
    // The CRF Media Clock Output lives at talker_unique_id = N_STREAMS and
    // the CRF sink at listener_unique_id = N_STREAMS, so the entity has
    // N+1 sources and N+1 sinks. Nothing is written here: 0x618/0x61C are
    // read-only words hardwired from milan_datapath's ACMP_SRC_C /
    // ACMP_SINKS_C. On silicon these came from a boot script frozen at the
    // 1x1 shape, so the 8x8 board advertised 1 source / 2 sinks and the CRF
    // source was OUTSIDE the advertised range - the probe test further down
    // proves uid N answers SUCCESS, and this proves a controller is ever
    // told to ask.
    void provision_listeners_one_and_two_through_the_window() {
        printf("-- provision listener 1 (retired route bit) + 2 (route=NULL) via 0x800 --\n");
        axi_write(A_STRM_SEL, 0x001);                    // dir=0 idx=1
        axi_write(A_SW_SID_LO, 0x00030001);              // sidB[63:0] LSW
        axi_write(A_SW_SID_HI, 0x03000000);
        axi_write(A_SW_FMT_LO, FMT_LO);
        axi_write(A_SW_FMT_HI, FMT_HI);
        axi_write(A_SW_CTRL, (RT_RETIRED << 1) | 1u);    // en + retired route bit
        // CFG readback through the ENGINE-ARBITRATED LCTX port B (real RAM)
        ck("LCTX w4 masks retired route bit (port B)", axi_read(A_SW_CTRL), 0x1);
        ck("LCTX w2 FMT_LO readback (port B)", axi_read(A_SW_FMT_LO), FMT_LO);
        ck("LCTX w3 FMT_HI readback (port B)", axi_read(A_SW_FMT_HI), FMT_HI);

        axi_write(A_STRM_SEL, 0x002);                    // dir=0 idx=2
        axi_write(A_SW_SID_LO, 0x00040002);
        axi_write(A_SW_SID_HI, 0x04000000);
        axi_write(A_SW_FMT_LO, FMT_LO);
        axi_write(A_SW_FMT_HI, FMT_HI);
        axi_write(A_SW_CTRL, 0x1);                       // en, route=NULL
        ck("stream 2 CTRL readback (port B)", axi_read(A_SW_CTRL), 0x1);
    }

    void prove_the_index_zero_alias_protection() {
        printf("-- idx-0 alias protection: route-only CTRL commit (2026-07-23) --\n");
        {
            // a CTRL commit at idx 0 with NO staged sid must not arm the
            // stream-table override: before the fix it wrote {sid=0, en=1},
            // hijacking the live ACMP alias AND matching sid-0 frames
            axi_write(A_STRM_SEL, 0x000);                // dir=0 idx=0
            axi_write(A_SW_CTRL, (RT_RETIRED << 1) | 1u); // retired bit, sid NOT staged
            uint32_t before = axi_read(A_PCMRX_CNT);
            long render_before = render_beats;
            const uint8_t sid0[8] = {
                0,0,0,0,0,0,0,0};
            inject(mkaaf(sid0, 5, 2, 0x10), 120);        // sid 0 must NOT match
            ck("route-only idx0 commit: sid-0 frame ignored",
               axi_read(A_PCMRX_CNT), before);
            ck("route-only idx0 commit: no fabric-render beat",
               render_beats, render_before);
            // ...and it is now BLOCKED, not merely mis-aimed. The pre-2026-07-26
            // guard was `(|{wing_sid_hi_r, wing_sid_lo_r})` over a staging pair
            // that is GLOBAL, not per index: it still held listener 2's sid from
            // three writes earlier, so this route-only commit wrote the stream
            // table and armed entry 0 with SOMEBODY ELSE'S stream_id (armed count
            // 3). win_commit_glue now qualifies the staging with the index it was
            // staged for (`wing_stg_hit_w`), so a commit at idx 0 with nothing
            // staged FOR IDX 0 leaves the ACMP alias alone: 2 armed, not 3.
            ck("route-only idx0 commit leaves entry 0 on the ACMP alias",
               (axi_read(0x8C4) >> 16) & 0xFF, 2);
        }
    }

    void count_the_tagged_aaf_frames_per_stream() {
        printf("-- tagged AAF frames: 3x stream1, 2x stream2, 1x unknown --\n");
        inject(mkaaf(sidB, 10, 2, 0x30), 120);
        inject(mkaaf(sidB, 11, 2, 0x40), 120);
        inject(mkaaf(sidB, 12, 2, 0x50), 120);
        inject(mkaaf(sidC, 77, 2, 0x60), 120);
        inject(mkaaf(sidC, 78, 2, 0x70), 120);
        inject(mkaaf(sidX, 99, 2, 0x00), 120);           // no table entry: ignored

        ck("shared PCMRX counts the five matched PDUs", axi_read(A_PCMRX_CNT), 5);
        ck("retired/null routes produce no fabric-render beats", render_beats, 0);
    }

    // ---- RX parser probe at width N (APRB 0x8B4) ------------------------
    // The last frame injected above carries sidX, which no table entry
    // holds: the probe must report it as PARSED-but-not-MATCHED and hand
    // back the stream_id it read off the wire. That pairing is what makes
    // the group usable on a listener that accepts nothing.
    void probe_the_rx_parser_at_width_n() {
        {
            constexpr uint16_t A_APRB_PARSED = 0x8B4;
            constexpr uint16_t A_APRB_MATCHED = 0x8B8;
            constexpr uint16_t A_APRB_SIDLO = 0x8BC;
            constexpr uint16_t A_APRB_SIDHI = 0x8C0;
            constexpr uint16_t A_APRB_INFO = 0x8C4;
            long parsed = axi_read(A_APRB_PARSED);
            long matched = axi_read(A_APRB_MATCHED);
            long info = axi_read(A_APRB_INFO);
            ck("APRB parsed > matched (unknown sid seen)", parsed > matched ? 1 : 0, 1);
            ck("APRB last frame did NOT match", (info >> 8) & 1, 0);
            ck("APRB last subtype = AAF", info & 0xFF, 0x02);
            uint64_t wire = (static_cast<uint64_t>(axi_read(A_APRB_SIDHI)) << 32)
                            | static_cast<uint32_t>(axi_read(A_APRB_SIDLO));
            uint64_t want = 0;
            for (int i = 0; i < 8; i++) want = (want << 8) | sidX[i];
            ck("APRB last SID == the unmatched wire sid", wire == want ? 1 : 0, 1);
            // 2 = streams 1 and 2 provisioned above. Entry 0 is NOT counted: the
            // route-only commit no longer arms it, so it stays the ACMP alias.
            // The probe counts what is ARMED, which is exactly the distinction
            // that makes "armed but matching nothing" visible on silicon.
            ck("APRB armed entries = 2 (idx0 still the ACMP alias)",
               (info >> 16) & 0xFF, 2);
        }
    }

    void prove_the_per_stream_counter_isolation() {
        printf("-- SNAP isolation: per-stream Table 7-157 blocks --\n");
        axi_write(A_STRM_SEL, 0x001);
        snap_and_wait();
        ck("s1 CNT9 FRAMES_RX = 3", axi_read(A_SW_CNT0 + 9*4), 3);
        ck("s1 CNT0 MEDIA_LOCKED = 1", axi_read(A_SW_CNT0 + 0*4), 1);
        ck("s1 CNT3 SEQ_NUM_MISMATCH = 0", axi_read(A_SW_CNT0 + 3*4), 0);
        ck("s1 CNT6 UNSUPPORTED_FORMAT = 0", axi_read(A_SW_CNT0 + 6*4), 0);
        ck("s1 PDUS = {drops 0, pdus 3}", axi_read(A_SW_PDUS), 3);
        uint32_t st1 = axi_read(A_SW_STATE);
        ck("s1 STATE media_locked", (st1 >> 10) & 1, 1);
        ck("s1 STATE wire_chans = 2", (st1 >> 11) & 0xFF, 2);

        axi_write(A_STRM_SEL, 0x002);
        snap_and_wait();
        ck("s2 CNT9 FRAMES_RX = 2", axi_read(A_SW_CNT0 + 9*4), 2);
        ck("s2 PDUS = 2 (NULL still counted)", axi_read(A_SW_PDUS), 2);
        axi_write(A_STRM_SEL, 0x003);
        snap_and_wait();
        ck("s3 (unprovisioned) CNT9 = 0", axi_read(A_SW_CNT0 + 9*4), 0);
        // stream-0 legacy flat FRAMES_RX untouched by streams 1/2 traffic;
        // 0x6C4 is the SHARED depacketizer's global {drops,pdus} (all streams:
        // 3 + 2 = 5) - per-stream pdus live in the window PDUS word
        ck("legacy 0x6BC (s0 FRAMES_RX) = 0", axi_read(A_AVTPRX_FRX), 0);
        ck("legacy 0x6C4 = shared-depkt total 5", axi_read(A_PCMRX_CNT), 5);
    }

    void prove_a_seq_gap_moves_only_its_own_stream() {
        printf("-- seq gap on stream 1 moves ONLY stream 1 --\n");
        // drain the 8-PDU settle window first (mismatches are suppressed while
        // settle > 0, the flat-monitor rule): 6 more in-order PDUs = 9 total
        for (uint8_t s = 13; s <= 18; s++) inject(mkaaf(sidB, s, 2, 0x30), 120);
        inject(mkaaf(sidB, 21, 2, 0x30), 120);           // expected 19: lost 2
        axi_write(A_STRM_SEL, 0x001);
        snap_and_wait();
        ck("s1 CNT9 FRAMES_RX = 10", axi_read(A_SW_CNT0 + 9*4), 10);
        ck("s1 CNT3 SEQ_NUM_MISMATCH = 1", axi_read(A_SW_CNT0 + 3*4), 1);
        ck("s1 CNT2 STREAM_INTERRUPTED = 1", axi_read(A_SW_CNT0 + 2*4), 1);
        axi_write(A_STRM_SEL, 0x002);
        snap_and_wait();
        ck("s2 CNT3 still 0", axi_read(A_SW_CNT0 + 3*4), 0);
        ck("s2 CNT9 still 2", axi_read(A_SW_CNT0 + 9*4), 2);
    }

    // ======================================================================
    //  GET_COUNTERS over the wire, against the CSR window that reads the
    //  same flops (1722.1-2021 7.4.42.2, Tables 7-156 and 7-157)
    // ======================================================================
    //! WHY HERE AND NOT IN A QUIETER SECTION. Stream 1 has just been driven
    //! to a state where its counters are DISTINCT: FRAMES_RX 10,
    //! SEQ_NUM_MISMATCH 1, STREAM_INTERRUPTED 1, MEDIA_LOCKED 1, and the rest
    //! zero. Against all-zero counters a block mux that permuted its inputs
    //! would look perfect, so a section that asked for the block before any
    //! traffic could not grade the mapping at all - only its shape.
    //!
    //! TWO INDEPENDENT READERS, TWO DIFFERENT ORDERS. The CSR window at
    //! A_SW_CNT0 publishes KL_avtp_rx_monitor_ctx's OWN order (CNT9 is
    //! FRAMES_RX, CNT6 is UNSUPPORTED_FORMAT - the tv pair was appended at 10
    //! and 11 after the rest). The wire must carry Table 7-157's order, which
    //! interleaves TIMESTAMP_VALID and TIMESTAMP_NOT_VALID at offsets 24 and
    //! 28, ahead of UNSUPPORTED_FORMAT at 32. milan_datapath's mux is the
    //! only thing between them, and this table states the correspondence a
    //! second time, from the standard, so the mux cannot be graded against
    //! itself.
    void grade_get_counters_against_the_csr_window() {
        printf("-- GET_COUNTERS: Table 7-157 block vs the CSR window --\n");
        grade_the_stream_input_counter_block();
        grade_the_crf_media_clock_input_counter_block();
        grade_the_stream_output_counter_block();
        grade_the_interface_and_clock_domain_counters();
        prove_a_wrong_object_answers_no_such_descriptor();
    }

    //! Table 7-157's block for a Stream Input, quadlet by quadlet, against
    //! the ten-word CSR snapshot window that mirrors it.
    void grade_the_stream_input_counter_block() {
        static const struct { int q; int csr; const char* sym; } CTRMAP[] = {
            { 0,  0, "MEDIA_LOCKED"        },   // @0
            { 1,  1, "MEDIA_UNLOCKED"      },   // @4
            { 2,  2, "STREAM_INTERRUPTED"  },   // @8
            { 3,  3, "SEQ_NUM_MISMATCH"    },   // @12
            { 4,  4, "MEDIA_RESET"         },   // @16
            { 5,  5, "TIMESTAMP_UNCERTAIN" },   // @20
            // @24 TIMESTAMP_VALID and @28 TIMESTAMP_NOT_VALID have no CSR
            // twin: that window is ten words wide (A_SW_PDUS follows at
            // A_SW_CNT0 + 40) and the tv pair is not in it. They are graded
            // by their own invariant below instead of by comparison.
            { 8,  6, "UNSUPPORTED_FORMAT"  },   // @32
            { 9,  7, "LATE_TIMESTAMP"      },   // @36
            {10,  8, "EARLY_TIMESTAMP"     },   // @40
            {11,  9, "FRAMES_RX"           },   // @44
        };
        axi_write(A_STRM_SEL, 0x001);
        snap_and_wait();
        uint32_t csr[10];
        for (int k = 0; k < 10; k++) csr[k] = axi_read(A_SW_CNT0 + static_cast<uint16_t>(k*4));

        std::vector<uint8_t> pl(4, 0);
        pl[0] = 0x00; pl[1] = 0x05;                   // STREAM_INPUT, Table 7-4
        pl[2] = 0x00; pl[3] = 0x01;                   // index 1
        const std::vector<uint8_t> r = aecp_xact(0x0029, 0x4020, pl);
        ck("[CTRS] GET_COUNTERS(STREAM_INPUT,1) was ANSWERED",
           static_cast<long>(r.size() >= 174), 1);
        ck("[CTRS] real input counter changes reached the descriptor arbiter",
           pp_ctr_evt_sin_seen & 0x6ul, 0x6ul);
        if (r.size() >= 174) {
            ck("[CTRS] status SUCCESS(0), not NOT_IMPLEMENTED", aecp_status(r), 0);
            ck("[CTRS] cdl = 12 + 136", ((static_cast<unsigned>(r[16]) & 7) << 8) | r[17], 148);
            ck("[CTRS] the frame is as long as it claims", static_cast<long>(r.size()), 174);
            ck("[CTRS] descriptor_type echoed", (static_cast<unsigned>(r[38]) << 8) | r[39], 5);
            ck("[CTRS] descriptor_index echoed", (static_cast<unsigned>(r[40]) << 8) | r[41], 1);
            const uint32_t mask = (static_cast<uint32_t>(r[42]) << 24) | (static_cast<uint32_t>(r[43]) << 16)
                                | (static_cast<uint32_t>(r[44]) << 8)  |  static_cast<uint32_t>(r[45]);
            ck("[CTRS] counters_valid = 0xFFF (quadlets 0..11)",
               static_cast<long>(mask), 0x0FFF);

            auto blk = [&](int q) -> uint32_t {
                const size_t o = 46 + 4 * static_cast<size_t>(q);
                return (static_cast<uint32_t>(r[o]) << 24) | (static_cast<uint32_t>(r[o+1]) << 16)
                     | (static_cast<uint32_t>(r[o+2]) << 8) | static_cast<uint32_t>(r[o+3]);
            };
            char w[128];
            for (size_t i = 0; i < sizeof CTRMAP / sizeof CTRMAP[0]; i++) {
                snprintf(w, sizeof w, "[CTRS] @%d %s == CSR CNT%d",
                         CTRMAP[i].q * 4, CTRMAP[i].sym, CTRMAP[i].csr);
                ck(w, static_cast<long>(blk(CTRMAP[i].q)), static_cast<long>(csr[CTRMAP[i].csr]));
            }
            //! ...and the values are not all the same number, or the ten
            //! checks above would pass under ANY permutation. This is the
            //! term that makes them load-bearing.
            ck("[CTRS] the graded counters are DISTINCT, not a flat block",
               static_cast<long>(blk(11) != blk(3) && blk(11) != blk(8) && blk(11) != 0), 1);

            //! THE tv PAIR, by its own invariant. 7.4.42.2: TIMESTAMP_VALID
            //! increments on a Stream data AVTPDU with tv set and
            //! TIMESTAMP_NOT_VALID on one with it cleared, so across a run of
            //! frames the two must sum to FRAMES_RX. mkaaf sets tv, so the
            //! split is all-valid, and a mux that swapped @24 with @28 would
            //! put the whole tally on the wrong side of it.
            ck("[CTRS] @24 TIMESTAMP_VALID + @28 TIMESTAMP_NOT_VALID = FRAMES_RX",
               static_cast<long>(blk(6) + blk(7)), static_cast<long>(blk(11)));
            ck("[CTRS] @24 TIMESTAMP_VALID carries the tally (tv was set)",
               static_cast<long>(blk(6)), static_cast<long>(blk(11)));
            ck("[CTRS] @28 TIMESTAMP_NOT_VALID is zero", static_cast<long>(blk(7)), 0);

            //! Table 7-157 reserves @48..@92 and gives @96.. to
            //! ENTITY_SPECIFIC_1..8. Unclaimed in the mask above AND zero
            //! here: a claimed zero is the failure this face exists to stop.
            long dirty = 0;
            for (int q = 12; q < 32; q++) if (blk(q) != 0) dirty++;
            ck("[CTRS] the unclaimed quadlets 12..31 are zero", dirty, 0);
        }
    }

    //! ------------------------------------------------------------------
    //! [CTRS-OUT] Milan Table 5.17 is not the IEEE Stream Output layout.
    //! It compacts the five mandatory counters into quadlets 0..4 and a
    //! mask of 0x1F. Drive the real admission gate through start and stop
    //! edges, then read the bank through the full processor and response
    //! path. The standalone tkdiag suite proves interval and wrap laws;
    //! this section proves the integration and wire positions.
    void grade_the_stream_output_counter_block() {
        prove_the_output_descriptor_image_matches_the_shape();
        grade_the_compact_table_5_17_mask_over_every_output();
        prove_simultaneous_start_stop_edges_reach_every_index();
        const auto rbase = sout(0x4070, 0);
        const uint32_t start0 = ctr_word(rbase, 0);
        const uint32_t stop0 = ctr_word(rbase, 1);
        grade_the_start_edge_and_the_real_pdu_counters(start0, stop0);
        grade_the_stop_edge_and_the_per_row_signatures(start0, stop0);
    }

    //! one GET_COUNTERS on a Stream Output index, through the whole
    //! processor and response path
    std::vector<uint8_t> sout(uint16_t seq, uint16_t index) {
        std::vector<uint8_t> p = {0x00, 0x06,
                                  static_cast<uint8_t>(index >> 8),
                                  static_cast<uint8_t>(index)};
        return aecp_xact(0x0029, seq, p);
    }

    //! quadlet `q` of a counters response - 32 names the mask word itself
    static uint32_t ctr_word(const std::vector<uint8_t>& f, int q) {
        const size_t o = (q == 32) ? 42u : 46u + 4u * static_cast<size_t>(q);
        if (f.size() < o + 4) return 0xDEADBEEFu;
        return (static_cast<uint32_t>(f[o]) << 24) | (static_cast<uint32_t>(f[o+1]) << 16)
             | (static_cast<uint32_t>(f[o+2]) << 8) | static_cast<uint32_t>(f[o+3]);
    }

    //! every declared Stream Output's dirty bit, as one mask
    static constexpr unsigned long all_dirty = (1ul << (kNstreamsTb + 1)) - 1ul;

    //! ...and the image had better declare exactly those outputs, or every
    //! per-index claim below is being made about the wrong entity.
    void prove_the_output_descriptor_image_matches_the_shape() {
        bool shape_loaded = true;
        for (int out = 0; out <= kNstreamsTb; out++)
            shape_loaded &= desc_want.count((0x0006u << 16) |
                                            static_cast<uint32_t>(out)) == 1;
        shape_loaded &= desc_want.count((0x0006u << 16) |
                                        static_cast<uint32_t>(kNstreamsTb + 1)) == 0;
        ck("[CTRS-OUT] descriptor image matches this entity shape",
           shape_loaded, 1);
    }

    //! Milan Table 5.17's compact five-counter mask, on every declared AAF
    //! and CRF output - and the refusal one index past the last of them.
    void grade_the_compact_table_5_17_mask_over_every_output() {
        auto r0 = sout(0x4022, 0);
        if (const char* frame_out = getenv("MILAN_COUNTER_FRAME_OUT")) {
            FILE* dump = fopen(frame_out, "wb");
            const size_t written = dump ? fwrite(r0.data(), 1, r0.size(), dump) : 0;
            if (dump) fclose(dump);
            ck("[CTRS-OUT] optional reference frame dump is complete",
               written, r0.size());
        }
        ck("[CTRS-OUT] Stream Output 0 answers SUCCESS",
           static_cast<long>(!r0.empty() ? aecp_status(r0) : -1), 0);
        ck("[CTRS-OUT] Table 5.17 mask is compact 0x1F",
           static_cast<long>(ctr_word(r0, 32)), 0x1F);
        long all_outputs_ok = 1;
        for (int out = 0; out <= kNstreamsTb; out++) {
            const auto rr = sout(static_cast<uint16_t>(0x4025 + out), static_cast<uint16_t>(out));
            if (rr.empty() || aecp_status(rr) != 0 || ctr_word(rr, 32) != 0x1F)
                all_outputs_ok = 0;
        }
        ck("[CTRS-OUT] every AAF and CRF output returns mask 0x1F",
           all_outputs_ok, 1);
        const auto no_such = sout(0x4030, static_cast<uint16_t>(kNstreamsTb + 1));
        ck("[CTRS-OUT] first undeclared output returns NO_SUCH_DESCRIPTOR",
           static_cast<long>(!no_such.empty() ? aecp_status(no_such) : -1), 2);
        ck("[CTRS-OUT] refusal keeps the full empty body",
           static_cast<long>(ctr_word(no_such, 32) == 0 && no_such.size() == 174), 1);
    }

    //! Exercise both real enable surfaces. AAF has one global enable,
    //! so one transition moves every declared AAF output; CRF has its
    //! own enable and must move only the final Stream Output.
    void prove_simultaneous_start_stop_edges_reach_every_index() {
        axi_write(A_AAF_CTRL, 0x00020002);       // bypass, t0 disabled
        for (int out = 1; out < kNstreamsTb; out++) {
            axi_write(A_STRM_SEL, 0x100u | static_cast<uint32_t>(out));
            axi_write(A_SW_CTRL, 0);
        }
        axi_write(A_CRFT_CTRL, 0);
        for (int i = 0; i < 32; i++) step();

        std::vector<uint32_t> start_base(kNstreamsTb + 1);
        std::vector<uint32_t> stop_base(kNstreamsTb + 1);
        for (int out = 0; out <= kNstreamsTb; out++) {
            const auto rr = sout(static_cast<uint16_t>(0x4040 + out),
                                 static_cast<uint16_t>(out));
            start_base[out] = ctr_word(rr, 0);
            stop_base[out] = ctr_word(rr, 1);
        }

        tkd_dirty_seen = 0;
        pp_ctr_evt_sout_seen = 0;
        axi_write(A_AAF_CTRL, 0x00020003);
        axi_write(A_AAF_CTRL, 0x00020002);
        axi_write(A_CRFT_CTRL, 1);
        axi_write(A_CRFT_CTRL, 0);
        //! the processor's face is scalar: give the lossless round-robin
        //! one bounded sweep to serialise the simultaneous pulses
        for (int i = 0; i < 2 * kNstreamsTb + 4; i++) step();
        const unsigned long all_dirty = (1ul << (kNstreamsTb + 1)) - 1ul;
        ck("[CTRS-OUT] every output asserted its raw dirty bit",
           tkd_dirty_seen & all_dirty, all_dirty);
        ck("[CTRS-OUT] simultaneous output changes ALL reached the arbiter",
           pp_ctr_evt_sout_seen & all_dirty, all_dirty);
        long isolated = 1;
        for (int out = 0; out <= kNstreamsTb; out++) {
            const auto rr = sout(static_cast<uint16_t>(0x4060 + out),
                                 static_cast<uint16_t>(out));
            if (ctr_word(rr, 0) - start_base[out] != 1 ||
                ctr_word(rr, 1) - stop_base[out] != 1)
                isolated = 0;
        }
        ck("[CTRS-OUT] real start/stop edges reach every index",
           isolated, 1);
    }

    //! The start edge on the composed gate, then the real PDU cadence that
    //! must move q2/q3/q4 at every AAF and CRF index.
    void grade_the_start_edge_and_the_real_pdu_counters(uint32_t start0,
                                                        uint32_t stop0) {
        tkd_dirty_seen = 0;
        axi_write(A_AAF_CTRL, 0x00020003);       // enable + bypass
        axi_write(A_CRFT_CTRL, 1);               // real CRF output enable
        for (int i = 0; i < 32; i++) step();
        ck("[CTRS-OUT] composed Stream Output gate rose",
           tap_stream_en() & 1, 1);
        ck("[CTRS-OUT] start edge raised its descriptor dirty pulse",
           tkd_dirty_seen & 1, 1);
        auto r1 = sout(0x4023, 0);
        ck("[CTRS-OUT] STREAM_START incremented through the wire bank",
           static_cast<long>(ctr_word(r1, 0)), static_cast<long>(start0 + 1));
        ck("[CTRS-OUT] STREAM_STOP stayed unchanged while streaming",
           static_cast<long>(ctr_word(r1, 1)), static_cast<long>(stop0));

        //! Drive every AAF context through the real packetizer and the
        //! CRF context through the real transmitter. The clock starts
        //! uncertain, so each declared output must advance q3 and q4.
        //! This checks the event sources at every high index, not only
        //! that the processor accepts a GET_COUNTERS request for it.
        ck("[CTRS-OUT] precondition: PHC verdict is uncertain",
           dut->rootp->milan_datapath__DOT__clkv_tu_w, 1);
        std::vector<uint32_t> real_mr0(kNstreamsTb + 1);
        std::vector<uint32_t> real_tu0(kNstreamsTb + 1);
        std::vector<uint32_t> real_ftx0(kNstreamsTb + 1);
        for (int out = 0; out <= kNstreamsTb; out++) {
            const auto rr = sout(static_cast<uint16_t>(0x4071 + out),
                                 static_cast<uint16_t>(out));
            real_mr0[out]  = ctr_word(rr, 2);
            real_tu0[out]  = ctr_word(rr, 3);
            real_ftx0[out] = ctr_word(rr, 4);
        }
        //! The CRF talker stamps every 96th domain event (#632): an audio
        //! frame, clk_audio/512 on the I2S legs (49,152 harness clocks a
        //! PDU), or, where no frame runs (nxn4c's TDM master is unclocked
        //! here), the 48 kHz media tick (96 x 2083.3 = 200,000 clocks at
        //! 100 MHz). Wait past the slower cadence instead of using an
        //! AAF-only delay that could never observe a CRF completion.
        constexpr int RealPduWait = CRF_PDU_MAX_CLK + 5000;
        tkd_dirty_seen = 0;
        for (int i = 0; i < RealPduWait; i++) step();
        long all_real_tu_ftx = 1;
        for (int out = 0; out <= kNstreamsTb; out++) {
            const auto rr = sout(static_cast<uint16_t>(0x4080 + out),
                                 static_cast<uint16_t>(out));
            if (ctr_word(rr, 3) <= real_tu0[out] ||
                ctr_word(rr, 4) <= real_ftx0[out])
                all_real_tu_ftx = 0;
        }
        ck("[CTRS-OUT] real q3/q4 stimuli reach every AAF and CRF index",
           all_real_tu_ftx, 1);
        ck("[CTRS-OUT] every real FRAMES_TX source raises dirty",
           tkd_dirty_seen & all_dirty, all_dirty);

        //! Inject the media-clock target change at the actual restart
        //! engine, on every AAF and CRF context (the target is per stream
        //! since #387). The next packetizer and CRF PDUs carry the new mr
        //! bit, then each diagnostic context and processor row must expose it.
        dut->rootp->milan_datapath__DOT__media_clock_restart__DOT__tgt_r ^=
            (1u << (kNstreamsTb + 1)) - 1u;
        step();
        for (int i = 0; i < RealPduWait; i++) step();
        long all_real_mr = 1;
        for (int out = 0; out <= kNstreamsTb; out++) {
            const auto rr = sout(static_cast<uint16_t>(0x4090 + out),
                                 static_cast<uint16_t>(out));
            if (ctr_word(rr, 2) <= real_mr0[out]) all_real_mr = 0;
        }
        ck("[CTRS-OUT] real q2 stimulus reaches every AAF and CRF index",
           all_real_mr, 1);
    }

    //! The stop edge, and then the per-row signatures that prove no index
    //! is clamped or aliased on the way back out.
    void grade_the_stop_edge_and_the_per_row_signatures(uint32_t start0,
                                                        uint32_t stop0) {
        tkd_dirty_seen = 0;
        axi_write(A_AAF_CTRL, 0x00020002);       // bypass, disabled
        axi_write(A_CRFT_CTRL, 0);
        for (int i = 0; i < 512; i++) step();
        ck("[CTRS-OUT] composed Stream Output gate fell",
           tap_stream_en() & 1, 0);
        ck("[CTRS-OUT] stop edge raised its descriptor dirty pulse",
           tkd_dirty_seen & 1, 1);
        auto r2 = sout(0x4024, 0);
        ck("[CTRS-OUT] STREAM_START survives a stop",
           static_cast<long>(ctr_word(r2, 0)), static_cast<long>(start0 + 1));
        ck("[CTRS-OUT] STREAM_STOP incremented through the wire bank",
           static_cast<long>(ctr_word(r2, 1)), static_cast<long>(stop0 + 1));
        ck("[CTRS-OUT] stopped invariant START equals STOP",
           static_cast<long>(ctr_word(r2, 0)), static_cast<long>(ctr_word(r2, 1)));

        //! A real shared enable legitimately gives the AAF contexts the
        //! same START/STOP history. Seed distinct verification signatures
        //! only after all outputs stop, then traverse the real diagnostic
        //! read mux, processor request port, response builder, and wire
        //! decoder for every index. Any clamped or aliased row now fails.
        for (int out = 0; out <= kNstreamsTb; out++) {
            const uint32_t tag = 0x10000u * static_cast<uint32_t>(out + 1);
            dut->rootp->milan_datapath__DOT__talker_diag__DOT__start_r[out]
                = tag + 0x0101u;
            dut->rootp->milan_datapath__DOT__talker_diag__DOT__stop_r[out]
                = tag + 0x0202u;
            dut->rootp->milan_datapath__DOT__talker_diag__DOT__mreset_r[out]
                = tag + 0x0303u;
            dut->rootp->milan_datapath__DOT__talker_diag__DOT__tuiv_r[out]
                = tag + 0x0404u;
            dut->rootp->milan_datapath__DOT__talker_diag__DOT__ftx_r[out]
                = tag + 0x0505u;
        }
        long every_row_isolated = 1;
        std::vector<uint8_t> last_sig;
        for (int out = 0; out <= kNstreamsTb; out++) {
            const auto rr = sout(static_cast<uint16_t>(0x40A0 + out),
                                 static_cast<uint16_t>(out));
            const uint32_t tag = 0x10000u * static_cast<uint32_t>(out + 1);
            for (int q = 0; q < 5; q++)
                if (ctr_word(rr, q) != tag + 0x0101u * static_cast<uint32_t>(q + 1))
                    every_row_isolated = 0;
            last_sig = rr;
        }
        ck("[CTRS-OUT] every NxN row preserves its unique five-word signature",
           every_row_isolated, 1);

        long reserved_dirty = 0;
        for (int q = 5; q < 32; q++)
            if (ctr_word(last_sig, q) != 0) reserved_dirty++;
        ck("[CTRS-OUT] unclaimed quadlets 5..31 are zero",
           reserved_dirty, 0);
    }

    //! ------------------------------------------------------------------
    //! [CTRS2] AVB_INTERFACE and CLOCK_DOMAIN: the other two families
    //! la_avdecc's Milan gate demands (5.3.6.3 Table 5.1, 5.3.11.2
    //! Table 5.7). Graded as DELTAS around events THIS section fires, so
    //! nothing depends on how many times earlier sections moved the
    //! levels; the link pair is graded by its INVARIANT instead, because
    //! bouncing the link mid-suite would drag the eth domains through a
    //! reset every later section would pay for.
    void grade_the_interface_and_clock_domain_counters() {
        grade_the_avb_interface_link_counters();
        prove_ownerless_gm_writes_move_nothing();
        prove_retired_clock_controls_move_nothing();
        prove_the_unclaimed_counter_quadlets_stay_zero();
    }

    //! one quadlet of one descriptor's counters block, fetched fresh
    uint32_t ctr_of(unsigned ty, unsigned ix, int q) {
        std::vector<uint8_t> p(4, 0);
        p[0] = static_cast<uint8_t>(ty >> 8); p[1] = static_cast<uint8_t>(ty);
        p[2] = static_cast<uint8_t>(ix >> 8); p[3] = static_cast<uint8_t>(ix);
        const std::vector<uint8_t> rr = aecp_xact(0x0029, 0x4030, p);
        if (rr.size() < 174) return 0xDEADBEEFu;
        const size_t o = (q == 32) ? 42u : 46u + 4u * static_cast<size_t>(q);
        return (static_cast<uint32_t>(rr[o]) << 24) | (static_cast<uint32_t>(rr[o+1]) << 16)
             | (static_cast<uint32_t>(rr[o+2]) << 8) | static_cast<uint32_t>(rr[o+3]);
    }

    // -- the interface family ---------------------------------------
    void grade_the_avb_interface_link_counters() {
        ck("[CTRS2] AVB_INTERFACE mask = 0x23 (LINK_UP, LINK_DOWN, "
           "GPTP_GM_CHANGED)", static_cast<long>(ctr_of(0x0009, 0, 32)), 0x23);
        const uint32_t lu = ctr_of(0x0009, 0, 0);
        const uint32_t ld = ctr_of(0x0009, 0, 1);
        //! 5.3.6.3's own invariant, held by construction (edges of one
        //! level): the link is UP while streams flow, so up = down + 1
        ck("[CTRS2] LINK_UP = LINK_DOWN + 1 (the link is up)",
           static_cast<long>(lu), static_cast<long>(ld + 1));
        ck("[CTRS2] the link has risen at least once", static_cast<long>(lu >= 1), 1);
    }

    // -- ownerless GPTP_GM_CHANGED, by delta -------------------------
    //! The option-off ABI retains the GM pair as inert compatibility
    //! state with zero runtime publishers. Neither a first write nor
    //! a later write may create a GM identity, counter edge, or
    //! notification event.
    void prove_ownerless_gm_writes_move_nothing() {
        const uint32_t gm0 = ctr_of(0x0009, 0, 5);
        //! the GM pair is COMMIT-ON-HI (milan_csr: "LO stages, HI
        //! commits both halves in one cycle") - a LO write alone changes
        //! NOTHING, which is the atomicity a torn 64-bit id would
        //! otherwise leak through. So every change here ends with an HI
        //! write. The first commit is a DISCOVERY (0 -> A) and must NOT
        //! count; the second (A -> B) is the change.
        axi_write(0x624, 0x00C0FFEEu);           // stage LO of gm A
        axi_write(0x628, 0x001BC500u);           // COMMIT gm A (discovery)
        snap_and_wait();
        pp_ctr_evt_avb_seen = false;
        axi_write(0x624, 0x00C0FFEFu);           // stage LO of gm B
        axi_write(0x628, 0x001BC500u);           // COMMIT gm B (the change)
        snap_and_wait();
        printf("  [i]    GMLO rb 0x%08X GMHI rb 0x%08X CLKV_STAT 0x%08X\n",
               axi_read(0x624), axi_read(0x628), axi_read(0x77C));
        printf("  [i]    gmchg flop %u strobe %u\n",
               static_cast<unsigned>(dut->rootp->milan_datapath__DOT__ctr_gmchg_r),
               static_cast<unsigned>(dut->rootp->milan_datapath__DOT__pp_gm_change_p_w));
        const uint32_t gm1 = ctr_of(0x0009, 0, 5);
        ck("[CTRS2] ownerless GM writes read zero",
           static_cast<long>(axi_read(0x624) | axi_read(0x628)), 0);
        ck("[CTRS2] ownerless GM writes do not move GPTP_GM_CHANGED",
           static_cast<long>(gm1 - gm0), 0);
        ck("[CTRS2] ownerless GM writes do not reach the arbiter",
           static_cast<long>(pp_ctr_evt_avb_seen), 0);
    }

    // -- the ownerless clock-domain family, by delta ----------------
    //! The counter face remains present, but inert CLKV control writes
    //! cannot manufacture lock/unlock transitions.
    void prove_retired_clock_controls_move_nothing() {
        for (int i = 0; i < 15000; i++) step();
        const uint32_t lk0 = ctr_of(0x0024, 0, 0);
        const uint32_t ul0 = ctr_of(0x0024, 0, 1);
        pp_ctr_evt_ckd_seen = false;
        ck("[CTRS2] CLOCK_DOMAIN mask = 0x3 (LOCKED, UNLOCKED)",
           static_cast<long>(ctr_of(0x0024, 0, 32)), 0x3);
        //! Exercise the old sync/lease bits.  The control register reads
        //! zero and the live verdict remains {tu,sync_ok} = {1,0}.
        axi_write(0x778, (0xFFFu << 4) | 1u);
        snap_and_wait();
        printf("  [i]    after lease: CLKV_STAT 0x%08X\n", axi_read(0x77C));
        const uint32_t lk1 = ctr_of(0x0024, 0, 0);
        ck("[CTRS2] retired lease control reads zero", axi_read(0x778), 0);
        ck("[CTRS2] retired lease cannot LOCK the domain",
           static_cast<long>(lk1 - lk0), 0);
        ck("[CTRS2] ownerless verdict remains tu=1, sync_ok=0",
           static_cast<long>(axi_read(0x77C) & 3u), 1);
        //! The compatibility discontinuity bit is equally inert.
        axi_write(0x778, (0xFFFu << 4) | 2u | 1u);
        for (int i = 0; i < 32; i++) step();
        const uint32_t ul1 = ctr_of(0x0024, 0, 1);
        ck("[CTRS2] retired discontinuity cannot UNLOCK the domain",
           static_cast<long>(ul1 - ul0), 0);
        //! 5.3.11.2's invariant across whatever the two writes left
        const uint32_t lkf = ctr_of(0x0024, 0, 0);
        const uint32_t ulf = ctr_of(0x0024, 0, 1);
        ck("[CTRS2] LOCKED - UNLOCKED is 0 or 1 (the shall-invariant)",
           static_cast<long>(lkf - ulf <= 1), 1);
        ck("[CTRS2] retired clock controls do not reach the arbiter",
           static_cast<long>(pp_ctr_evt_ckd_seen), 0);
    }

    // -- the unclaimed stay unclaimed -------------------------------
    //! FRAMES_TX/RX + RX_CRC_ERROR live in mac_rmon's domain: the
    //! mask must not claim them and the quadlets must read zero -
    //! a claimed-zero is the lie this face exists to prevent
    void prove_the_unclaimed_counter_quadlets_stay_zero() {
        ck("[CTRS2] AVB_INTERFACE @8 FRAMES_TX unclaimed and zero",
           static_cast<long>(ctr_of(0x0009, 0, 2)), 0);
        //! index 1 of either family does not exist in this image, and
        //! the counters strictness round made the store the existence
        //! authority: NO_SUCH_DESCRIPTOR with the zero-flagged fixed
        //! body, never SUCCESS over an empty mask
        {
            std::vector<uint8_t> p1 = {0x00, 0x09, 0x00, 0x01};
            auto ra = aecp_xact(0x0029, 0x402E, p1);
            ck("[CTRS2] AVB_INTERFACE index 1 refuses NO_SUCH_DESCRIPTOR",
               static_cast<long>(!ra.empty() ? ((ra[16] >> 3) & 0x1F) : -1), 2);
            ck("[CTRS2] ...with the zero mask in the fixed body",
               static_cast<long>(ra.size() >= 174
                      ? static_cast<long>((static_cast<unsigned>(ra[42]) << 8) | ra[43]) : -1), 0);
            std::vector<uint8_t> p2 = {0x00, 0x24, 0x00, 0x01};
            auto rc = aecp_xact(0x0029, 0x402F, p2);
            ck("[CTRS2] CLOCK_DOMAIN index 1 refuses NO_SUCH_DESCRIPTOR",
               static_cast<long>(!rc.empty() ? ((rc[16] >> 3) & 0x1F) : -1), 2);
        }
    }

    //! THE WRONG-OBJECT ANSWER, upgraded by the counters strictness
    //! round: ask one past this leg's matching NxN image. The monitor
    //! could physically clamp that index, but the store must refuse it
    //! as NO_SUCH_DESCRIPTOR with the fixed body zeroed. Sink 1 answering
    //! its own numbers above still proves no index leak.
    void prove_a_wrong_object_answers_no_such_descriptor() {
        const unsigned miss = kNstreamsTb + 1;
        std::vector<uint8_t> p2(4, 0);
        p2[1] = 0x05;
        p2[2] = static_cast<uint8_t>(miss >> 8); p2[3] = static_cast<uint8_t>(miss);
        const std::vector<uint8_t> r2 = aecp_xact(0x0029, 0x4021, p2);
        ck("[CTRS] GET_COUNTERS(first undeclared Stream Input) answered",
           static_cast<long>(r2.size() >= 174), 1);
        if (r2.size() >= 174) {
            ck("[CTRS] first undeclared input returns NO_SUCH_DESCRIPTOR",
               static_cast<long>((r2[16] >> 3) & 0x1F), 2);
            long dirty = 0;
            for (int q = 0; q < 32; q++) {
                const size_t o = 46 + 4 * static_cast<size_t>(q);
                if (r2[o] | r2[o+1] | r2[o+2] | r2[o+3]) dirty++;
            }
            ck("[CTRS] ...and the block is all zeros, not a neighbour's",
               dirty, 0);
        }
    }

    //! ------------------------------------------------------------------
    //! [CTRS-CRF] The CRF Media Clock Input is the Stream Input the shape
    //! appends at index N_STREAMS (#529). Milan 5.3.8.10 owes it the Table
    //! 5.6 counters with no CRF exemption, and 5.4.2.25 Table 5.16 makes the
    //! ten mandatory at the IEEE Table 7-157 offsets: mask 0xF3F, with the
    //! two tv tallies unclaimed because KL_crf_rx keeps none. The crf_rx
    //! suite proves the engine's own laws; this section proves the ROOT
    //! serves them through the processor and the response path: from reset,
    //! per quadlet at full width, across the era reset, through a real wrap
    //! of each update law, onto the Table 5.22 arbiter, and without any
    //! neighbouring row answering for the bank or the bank for a neighbour.
    //! The last arm moves each of the ten through its own engine event, so
    //! the KL_crf_rx port map is graded as well as the gather mux.
    //! Runs before the CRF bind of the 5.3.8.7 section, so every edge here
    //! is driven through the bench lever (0x738), and it leaves the lever
    //! down so that later ACMP bind is still a not-bound -> bound edge.
    void grade_the_crf_media_clock_input_counter_block() {
        prove_the_crf_input_descriptor_image_matches_the_shape();
        grade_the_crf_input_counters_from_reset();
        grade_the_crf_input_quadlet_positions();
        prove_no_neighbour_row_answers_for_the_crf_bank();
        prove_the_bind_edge_wipes_the_crf_row_and_raises_its_dirty_bit();
        grade_the_crf_input_counter_wrap_through_real_pdus();
        grade_each_crf_input_counter_through_its_own_engine_event();
        crf_lever(false);
    }

    //! Milan Table 5.16's ten, at their Table 7-157 quadlets and in the
    //! standard's order: the second statement of the correspondence the
    //! gather mux makes, so the mux is not graded against itself.
    struct CrfCtr { int q; const char* sym; };
    static constexpr CrfCtr CRF_CTRS[10] = {
        { 0, "MEDIA_LOCKED"        },   // @0
        { 1, "MEDIA_UNLOCKED"      },   // @4
        { 2, "STREAM_INTERRUPTED"  },   // @8
        { 3, "SEQ_NUM_MISMATCH"    },   // @12
        { 4, "MEDIA_RESET"         },   // @16
        { 5, "TIMESTAMP_UNCERTAIN" },   // @20
        // @24 TIMESTAMP_VALID and @28 TIMESTAMP_NOT_VALID: unclaimed
        { 8, "UNSUPPORTED_FORMAT"  },   // @32
        { 9, "LATE_TIMESTAMP"      },   // @36
        {10, "EARLY_TIMESTAMP"     },   // @40
        {11, "FRAMES_RX"           },   // @44
    };
    static constexpr uint32_t CRF_CTR_MASK = 0x0F3F;

    //! the root wire holding quadlet q's KL_crf_rx tally - the flop the
    //! signature arm seeds, named by the datapath rather than by the mux
    IData& crf_tally(int q) {
        auto* rp = dut->rootp;
        switch (q) {
            case 0:  return rp->milan_datapath__DOT__crf_lockcnt_w;
            case 1:  return rp->milan_datapath__DOT__crf_unlockcnt_w;
            case 2:  return rp->milan_datapath__DOT__crf_intrcnt_w;
            case 3:  return rp->milan_datapath__DOT__crf_seqerr_w;
            case 4:  return rp->milan_datapath__DOT__crf_mrcnt_w;
            case 5:  return rp->milan_datapath__DOT__crf_tucnt_w;
            case 8:  return rp->milan_datapath__DOT__crf_fmterr_w;
            case 9:  return rp->milan_datapath__DOT__crf_latecnt_w;
            case 10: return rp->milan_datapath__DOT__crf_earlycnt_w;
            default: return rp->milan_datapath__DOT__crf_pducnt_w;
        }
    }

    //! a distinct full-width signature per quadlet: bit 31 set, so a row
    //! served through a 16-bit slice cannot match, and no two alike
    static uint32_t crf_sig(int q) {
        return 0xA5000000u | (static_cast<uint32_t>(q + 1) << 16)
             | static_cast<uint32_t>(0x0101 * (q + 1));
    }

    //! one GET_COUNTERS on the CRF Media Clock Input, through the whole
    //! processor and response path
    std::vector<uint8_t> crf_ctrs(uint16_t seq) {
        return sin_ctrs(seq, static_cast<uint16_t>(CRF_LUID));
    }
    std::vector<uint8_t> sin_ctrs(uint16_t seq, uint16_t index) {
        const std::vector<uint8_t> p = {0x00, 0x05,
                                        static_cast<uint8_t>(index >> 8),
                                        static_cast<uint8_t>(index)};
        return aecp_xact(0x0029, seq, p);
    }

    //! the bench lever (0x738..0x740) on the CRF sink, following the same
    //! sid the 5.3.8.7 section binds. Raising [0] is KL_crf_rx's
    //! not-bound -> bound edge; lowering it is not an edge the clause resets
    //! on, and nothing here relies on it being one.
    void crf_lever(bool on) {
        uint64_t sid = 0;
        for (int i = 0; i < 8; i++) sid = (sid << 8) | csid[i];
        if (!on) axi_write(A_CRF_CTRL_L, 0);
        axi_write(A_CRF_SIDLO_L, on ? static_cast<uint32_t>(sid) : 0u);
        axi_write(A_CRF_SIDHI_L, on ? static_cast<uint32_t>(sid >> 32) : 0u);
        if (on) axi_write(A_CRF_CTRL_L, 1);
        for (int i = 0; i < 64; i++) step();
    }

    //! every claimed quadlet of `r` against `want(q)`, and the unclaimed
    //! quadlets against zero; the name carries the phase being graded
    void grade_the_crf_row(const std::vector<uint8_t>& r, const char* phase,
                           uint32_t (*want)(int)) {
        char w[160];
        for (const CrfCtr& c : CRF_CTRS) {
            snprintf(w, sizeof w, "[CTRS-CRF] %s: @%d %s", phase, c.q * 4, c.sym);
            ck(w, ctr_word(r, c.q), want(c.q));
        }
        long unclaimed = 0;
        for (int q = 0; q < 32; q++)
            if (!((CRF_CTR_MASK >> q) & 1u) && ctr_word(r, q) != 0) unclaimed++;
        snprintf(w, sizeof w, "[CTRS-CRF] %s: unclaimed @24/@28/@48.. zero", phase);
        ck(w, unclaimed, 0);
    }
    static uint32_t crf_zero(int) { return 0; }

    //! the image must declare the CRF input at N and nothing at N + 1, or
    //! every per-index claim below is about the wrong entity
    void prove_the_crf_input_descriptor_image_matches_the_shape() {
        const uint32_t in = 0x0005u << 16;
        ck("[CTRS-CRF] descriptor image declares STREAM_INPUT N, not N + 1",
           desc_want.count(in | static_cast<uint32_t>(CRF_LUID)) == 1 &&
           desc_want.count(in | static_cast<uint32_t>(CRF_LUID + 1)) == 0, 1);
    }

    //! Nothing has bound or enabled the CRF sink since reset, so the full
    //! controller-visible response must carry the claimed ten as zeros.
    void grade_the_crf_input_counters_from_reset() {
        const std::vector<uint8_t> r = crf_ctrs(0x4400);
        ck("[CTRS-CRF] GET_COUNTERS(STREAM_INPUT, N) status SUCCESS",
           static_cast<unsigned long>(aecp_status(r)), 0);
        ck("[CTRS-CRF] cdl = 12 + 136", r.size() > 17
               ? ((static_cast<unsigned>(r[16]) & 7) << 8) | r[17] : 0, 148);
        ck("[CTRS-CRF] the frame is as long as it claims", r.size(), 174);
        ck("[CTRS-CRF] descriptor_type echoed",
           r.size() > 39 ? (static_cast<unsigned>(r[38]) << 8) | r[39] : 0, 5);
        ck("[CTRS-CRF] descriptor_index echoed",
           r.size() > 41 ? (static_cast<unsigned>(r[40]) << 8) | r[41] : 0,
           static_cast<unsigned long>(CRF_LUID));
        ck("[CTRS-CRF] counters_valid = 0xF3F (the Table 5.16 ten)",
           ctr_word(r, 32), CRF_CTR_MASK);
        grade_the_crf_row(r, "from reset", crf_zero);
    }

    //! Seed a distinct full-width signature into each root tally wire while
    //! the sink is idle, then read the row: a gather mux that permutes,
    //! truncates, drops or constant-fills a quadlet fails here. The seed goes
    //! in by the root wire's name, so this arm grades wire -> quadlet only.
    //! Which KL_crf_rx output drives each wire is graded by the real-event
    //! arm at the end of the section. CRF_STATUS (0x74C) is the second
    //! reader of three of those flops, through its documented slices.
    void grade_the_crf_input_quadlet_positions() {
        for (const CrfCtr& c : CRF_CTRS) crf_tally(c.q) = crf_sig(c.q);
        const std::vector<uint8_t> r = crf_ctrs(0x4401);
        ck("[CTRS-CRF] signatures: counters_valid still 0xF3F",
           ctr_word(r, 32), CRF_CTR_MASK);
        grade_the_crf_row(r, "signatures", crf_sig);
        ck("[CTRS-CRF] CRF_STATUS reads the same pdu/fmt/seq flops",
           axi_read(A_CRF_STATUS_L),
           (crf_sig(11) << 16) | ((crf_sig(8) & 0xFFu) << 8) | (crf_sig(3) & 0xFFu));
    }

    //! Descriptor isolation, both ways, with the signatures still held. No
    //! AAF input may carry a CRF quadlet or lose its own 0xFFF mask, and the
    //! first undeclared index stays the refusal with the empty body.
    void prove_no_neighbour_row_answers_for_the_crf_bank() {
        long aaf_clean = 1;
        for (int k = 0; k < kNstreamsTb; k++) {
            const std::vector<uint8_t> r = sin_ctrs(static_cast<uint16_t>(0x4410 + k),
                                                    static_cast<uint16_t>(k));
            if (aecp_status(r) != 0 || ctr_word(r, 32) != 0x0FFF) aaf_clean = 0;
            for (int q = 0; q < 32; q++)
                for (const CrfCtr& c : CRF_CTRS)
                    if (ctr_word(r, q) == crf_sig(c.q)) aaf_clean = 0;
        }
        ck("[CTRS-CRF] every AAF input keeps 0xFFF and none carries a CRF quadlet",
           aaf_clean, 1);
        const std::vector<uint8_t> miss = sin_ctrs(0x4420, static_cast<uint16_t>(CRF_LUID + 1));
        long empty = (miss.size() == 174 && ctr_word(miss, 32) == 0) ? 1 : 0;
        for (int q = 0; q < 32; q++) if (ctr_word(miss, q) != 0) empty = 0;
        ck("[CTRS-CRF] index N + 1 refuses NO_SUCH_DESCRIPTOR",
           static_cast<unsigned long>(aecp_status(miss)), 2);
        ck("[CTRS-CRF] ...with the empty mask and a zero block, not the CRF bank",
           empty, 1);
    }

    //! Milan 5.3.8.10: "reset all of these counters to zero each time the
    //! Stream Input changes its state from not bound to bound". The edge
    //! wipes the seeded row, which is a wire-visible change, so it must also
    //! reach the Table 5.22 arbiter as {STREAM_INPUT, N} and as nothing else.
    //! All five of step()'s delivery records are cleared first, and between
    //! them they hold every {type, index} the arbiter can hand over. So the
    //! CRF output's STREAM_OUTPUT row at the same N, AVB_INTERFACE 0,
    //! CLOCK_DOMAIN 0, another STREAM_INPUT, or any other tuple fails here.
    void prove_the_bind_edge_wipes_the_crf_row_and_raises_its_dirty_bit() {
        pp_ctr_evt_sin_seen = 0;
        pp_ctr_evt_sout_seen = 0;
        pp_ctr_evt_avb_seen = false;
        pp_ctr_evt_ckd_seen = false;
        pp_ctr_evt_other_n = 0;
        crf_lever(true);
        ck("[CTRS-CRF] the bind edge reached the arbiter as STREAM_INPUT N only",
           pp_ctr_evt_sin_seen, 1ul << CRF_LUID);
        ck("[CTRS-CRF] ...and as no STREAM_OUTPUT row", pp_ctr_evt_sout_seen, 0);
        ck("[CTRS-CRF] ...nor AVB_INTERFACE 0 or CLOCK_DOMAIN 0",
           static_cast<unsigned long>(pp_ctr_evt_avb_seen) + pp_ctr_evt_ckd_seen, 0);
        ck("[CTRS-CRF] ...nor any tuple of another type or index",
           pp_ctr_evt_other_n, 0);
        const std::vector<uint8_t> r = crf_ctrs(0x4402);
        ck("[CTRS-CRF] after the bind edge: counters_valid still 0xF3F",
           ctr_word(r, 32), CRF_CTR_MASK);
        grade_the_crf_row(r, "after the bind edge", crf_zero);
    }

    //! The wrap law (Milan 5.3.8.10, gh #61) of each update law, through
    //! real PDUs of the followed stream at the root. FRAMES_RX counts each
    //! received AVTPDU and STREAM_INTERRUPTED counts each interruption;
    //! both sit one short of 2^32, both are read back whole first (the CSR
    //! slice would read 0xFFFF), and one real event each must land on zero.
    void grade_the_crf_input_counter_wrap_through_real_pdus() {
        crf_tally(11) = 0xFFFFFFFFu;
        crf_tally(2) = 0xFFFFFFFFu;
        const std::vector<uint8_t> r0 = crf_ctrs(0x4403);
        ck("[CTRS-CRF] wrap: FRAMES_RX served whole at 0xFFFFFFFF",
           ctr_word(r0, 11), 0xFFFFFFFFu);
        ck("[CTRS-CRF] wrap: STREAM_INTERRUPTED served whole at 0xFFFFFFFF",
           ctr_word(r0, 2), 0xFFFFFFFFu);
        send_crf();                       // first PDU of the era: no seq check
        const std::vector<uint8_t> r1 = crf_ctrs(0x4404);
        ck("[CTRS-CRF] wrap: one accepted PDU takes FRAMES_RX to 0",
           ctr_word(r1, 11), 0);
        ck("[CTRS-CRF] wrap: ...and STREAM_INTERRUPTED did not move",
           ctr_word(r1, 2), 0xFFFFFFFFu);
        cseq = static_cast<uint8_t>(cseq + 2);   // two PDUs lost on the wire
        send_crf();
        const std::vector<uint8_t> r2 = crf_ctrs(0x4405);
        ck("[CTRS-CRF] wrap: a two-PDU gap takes STREAM_INTERRUPTED to 0",
           ctr_word(r2, 2), 0);
        ck("[CTRS-CRF] wrap: ...SEQ_NUM_MISMATCH counts its interval once",
           ctr_word(r2, 3), 1);
        ck("[CTRS-CRF] wrap: ...and FRAMES_RX counts on from zero",
           ctr_word(r2, 11), 1);
    }

    //! The count each of the ten reaches in the event arm below, in
    //! CRF_CTRS order. No two are equal, so no exchange of two tallies can
    //! read back as the plan.
    static constexpr uint32_t CRF_EVT_N[10] = {
         2,   // MEDIA_LOCKED         two locks
         1,   // MEDIA_UNLOCKED       one unlock
         3,   // STREAM_INTERRUPTED   two gaps of >= 2 lost and the silence (#762)
         4,   // SEQ_NUM_MISMATCH     ...and one gap of 1
         5,   // MEDIA_RESET          five mr toggles
         6,   // TIMESTAMP_UNCERTAIN  six tu PDUs
         7,   // UNSUPPORTED_FORMAT   seven rejects
         8,   // LATE_TIMESTAMP       eight past
         9,   // EARLY_TIMESTAMP      nine too far ahead
        21,   // FRAMES_RX            21 accepted
    };
    static constexpr bool crf_evt_counts_distinct() {
        for (int i = 0; i < 10; i++)
            for (int j = i + 1; j < 10; j++)
                if (CRF_EVT_N[i] == CRF_EVT_N[j]) return false;
        return true;
    }
    static uint32_t crf_by_event(int q) {
        for (int i = 0; i < 10; i++)
            if (CRF_CTRS[i].q == q) return CRF_EVT_N[i];
        return 0;
    }

    //! the PHC's integer-ns time: the ptp_now_i KL_crf_rx holds each
    //! reference timestamp against (timestamp_counter acc[87:24])
    uint64_t phc_now_ns() {
        const auto& a = dut->rootp->milan_datapath__DOT__ts_counter__DOT__acc;
        return (static_cast<uint64_t>(a[2]) << 40) | (static_cast<uint64_t>(a[1]) << 8)
             | (static_cast<uint64_t>(a[0]) >> 24);
    }

    //! accepted PDU n of the event arm, in sequence: its reference timestamp
    //! 1 ms in the past for P1..P8 (LATE), 100 ms ahead for P9..P17 (EARLY:
    //! past MaxTT 2 ms + the 10 ms margin), 1 ms ahead after that (neither)
    void send_crf_event_pdu(int n, bool mr, bool tu) {
        const int64_t ofs = n <= 8 ? -1000000 : n <= 17 ? 100000000 : 1000000;
        const uint8_t hdr = static_cast<uint8_t>(0x80 | (mr ? 0x08 : 0) | (tu ? 0x01 : 0));
        send_crf_pdu(phc_now_ns() + static_cast<uint64_t>(ofs), cseq, hdr, 0x01);
        cseq++;
    }

    //! Each of the ten through its OWN engine event, to a count no other
    //! tally shares. No tally is seeded. The signature arm writes the root
    //! wires by name, so a KL_crf_rx port map that bound two outputs to each
    //! other's wires would read back exactly what was seeded there. Here real
    //! PDUs of the followed stream, and the engine's own 100 ms silence
    //! timeout, move each tally through the engine's own law. A quadlet
    //! reads its count only when the engine output behind it is the counter
    //! Table 7-157 puts at that offset, so exchanging any two bindings turns
    //! two checks red.
    //!
    //! One PDU per observation interval (inject() holds each for 400 cycles
    //! against the leg's 256-cycle LDIAG_IVAL_CYC_P), in a fresh era:
    //!   P1         accepted: seeds the sequence cursor and the mr level
    //!   7 rejects  type 2 at the followed sid     UNSUPPORTED_FORMAT   7
    //!              (each advances the cursor, #775)
    //!   P2, P3     2 and 3 PDUs lost              STREAM_INTERRUPTED   2
    //!   P4, P5     1 PDU lost, below the >= 2     SEQ_NUM_MISMATCH     4
    //!   P6..P13    eight clean in order: a lock   MEDIA_LOCKED         1
    //!   P6..P10    each toggles the received mr   MEDIA_RESET          5
    //!   silence    the 100 ms timeout: an unlock  MEDIA_UNLOCKED       1
    //!              ...and an interruption (#762)  STREAM_INTERRUPTED   3
    //!   P14..P21   eight clean in order: a lock   MEDIA_LOCKED         2
    //!   P14..P19   carry tu                       TIMESTAMP_UNCERTAIN  6
    //!   P1..P8     timestamp already past         LATE_TIMESTAMP       8
    //!   P9..P17    beyond MaxTT and the margin    EARLY_TIMESTAMP      9
    //!   P1..P21    one accepted PDU per interval  FRAMES_RX           21
    void grade_each_crf_input_counter_through_its_own_engine_event() {
        static_assert(crf_evt_counts_distinct(),
                      "two equal counts would hide an exchange of their bindings");
        crf_lever(false);
        crf_lever(true);                        // a fresh era: the ten wiped
        send_crf_event_pdu(1, false, false);
        //! rejected, yet received: each one advances the cursor (#775)
        for (int k = 0; k < 7; k++)
            send_crf_pdu(phc_now_ns() + 1000000u, cseq++, 0x80, 0x02);
        cseq = static_cast<uint8_t>(cseq + 2); send_crf_event_pdu(2, false, false);
        cseq = static_cast<uint8_t>(cseq + 3); send_crf_event_pdu(3, false, false);
        cseq = static_cast<uint8_t>(cseq + 1); send_crf_event_pdu(4, false, false);
        cseq = static_cast<uint8_t>(cseq + 1); send_crf_event_pdu(5, false, false);
        for (int n = 6; n <= 13; n++)           // mr 1,0,1,0,1 then held at 1
            send_crf_event_pdu(n, n > 10 || n % 2 == 0, false);
        const std::vector<uint8_t> r1 = crf_ctrs(0x4406);
        ck("[CTRS-CRF] events: the first lock reads MEDIA_LOCKED 1 @0",
           ctr_word(r1, 0), 1);
        ck("[CTRS-CRF] events: ...and MEDIA_UNLOCKED 0 @4 (Table 5.6 locked form)",
           ctr_word(r1, 1), 0);
        ck("[CTRS-CRF] events: ...and CRF_CTRL[31] reads the sink locked",
           axi_read(A_CRF_CTRL_L) >> 31, 1);

        //! The 100 ms silence is KL_crf_rx's own counter reaching
        //! CLK_FREQ_HZ_P / 10 cycles of this leg's 100 MHz fabric clock. Run
        //! whole it costs about 30 s on each broad leg of a suite that runs
        //! against a hosted deadline, so that counter is advanced, through
        //! the engine's own hierarchy, to 1 ms short of its limit, and the
        //! last millisecond runs for real. Only idle time is skipped: the
        //! unlock, its tally and every wire after it are the engine's.
        static constexpr uint32_t kCrfSilenceCyc = 10000000;  // CLK_FREQ_HZ_P / 10
        static constexpr uint32_t kFabricMsCyc = 100000;      // MILAN_CLK_FREQ_HZ / 1000
        dut->rootp->milan_datapath__DOT__crf_rx__DOT__tout_r = kCrfSilenceCyc - kFabricMsCyc;
        for (uint32_t c = 0; c < kFabricMsCyc + kFabricMsCyc / 10; c++) step();
        ck("[CTRS-CRF] events: the silence's last millisecond unlocks the sink",
           axi_read(A_CRF_CTRL_L) >> 31, 0);
        const std::vector<uint8_t> r2 = crf_ctrs(0x4407);
        ck("[CTRS-CRF] events: the 100 ms silence reads MEDIA_UNLOCKED 1 @4",
           ctr_word(r2, 1), 1);
        ck("[CTRS-CRF] events: ...with MEDIA_LOCKED still 1 @0 (not synchronized)",
           ctr_word(r2, 0), 1);
        ck("[CTRS-CRF] events: ...and the silence counts STREAM_INTERRUPTED @8 (#762)",
           ctr_word(r2, 2), 3);

        for (int n = 14; n <= 21; n++) send_crf_event_pdu(n, true, n <= 19);
        const std::vector<uint8_t> r3 = crf_ctrs(0x4408);
        ck("[CTRS-CRF] events: counters_valid still 0xF3F",
           ctr_word(r3, 32), CRF_CTR_MASK);
        grade_the_crf_row(r3, "events, all ten", crf_by_event);
    }

    // ======================================================================
    //  GET_AUDIO_MAP over the wire, against the CHMAP_LOOP readback that
    //  reads the same map RAM (1722.1-2021 7.4.44, Milan v1.2 5.4.2.26,
    //  the 0x001C global-cluster index law)
    // ======================================================================
    //! The protocol store covers the entity model's full input cluster space;
    //! RMAP is only its generated physical projection. The 0x900 window
    //! updates both. GET_AUDIO_MAP therefore returns protocol-store mappings,
    //! while CHMAP_LOOP proves those keys do not alias a physical output.
    //!
    //! GEOMETRY ACROSS LEGS: this file elaborates under the 4x4 header
    //! (4 channels -> 4 clusters/port) and the 8x8 header, while the
    //! descriptor image is always the 1x1 config's (ONE
    //! STREAM_PORT_INPUT). On the arty legs both provisioned clusters sit
    //! below 4 so the served path is proven there. On the 8x8 header each
    //! port owns one cluster (#584), so key 0 is SPI 0's one record and keys
    //! 1..3 are SPI 1..3's, and only key 0 projects onto a render key.
    void grade_get_audio_map_against_the_chmap_readback() {
        printf("-- GET_AUDIO_MAP: the wire vs the CHMAP_LOOP readback --\n");
        constexpr uint16_t A_CHMAP_CTRL = 0x900;
        constexpr uint16_t A_CHMAP_SEL = 0x904;
        constexpr uint16_t A_CHMAP_WORD = 0x908;
        // #658: SPI 0 powers up with the identity map. The records below are
        // graded exactly, so the section clears keys 0..3 first and puts the
        // power-on map back when it is done. #584: on the 8x8 each input port
        // owns ONE cluster, so keys 0..3 are SPI 0..3's, one each.
        ck("[AMAP] SPI 0 powers up with the identity map (#658)",
           power_on_page_off(0x000E, 0, 0, kAx8x8 ? 1 : 4), 0);
        axi_write(A_CHMAP_CTRL, 0x1);
        for (uint32_t k = 0; k < 4; k++) {
            axi_write(A_CHMAP_SEL, k);
            axi_write(A_CHMAP_WORD, 0x0000);
        }
        axi_write(A_CHMAP_CTRL, 0x0);
        // provision: cluster 0 <- AVB {stream 1, ch 1}, cluster 2 <- AVB
        // {stream 0, ch 3}, cluster 1 <- a retired/reserved source encoding
        // that must NOT appear as a 7.4.44.2.1 record, cluster 3 unmapped
        axi_write(A_CHMAP_CTRL, 0x1);
        axi_write(A_CHMAP_SEL, 0);  axi_write(A_CHMAP_WORD, 0x8011);
        axi_write(A_CHMAP_SEL, 2);  axi_write(A_CHMAP_WORD, 0x8003);
        axi_write(A_CHMAP_SEL, 1);  axi_write(A_CHMAP_WORD, 0x9005);
        axi_write(A_CHMAP_CTRL, 0x0);
        grade_the_chmap_loop_readback();
        std::vector<uint8_t> pl(8, 0);
        pl[1] = 0x0E;                                 // STREAM_PORT_INPUT 0
        grade_the_get_audio_map_page_zero(pl);
        grade_the_get_audio_map_page_rule(pl);
        prove_an_undeclared_stream_port_input_has_no_map(pl);
        grade_the_output_side_of_the_same_face(pl);
        // leave the map as this section found it
        axi_write(A_CHMAP_CTRL, 0x1);
        for (uint32_t k = 0; k < 4; k++) {
            // {en, AVB, stream 0, ch k}; on the 8x8 key k is SPI k's one
            // cluster, so its power-on word is {en, AVB, stream k, ch 0}
            axi_write(A_CHMAP_SEL, k);
            axi_write(A_CHMAP_WORD, kAx8x8 ? (0x8000u | (k << 4)) : (0x8000u | k));
        }
        axi_write(A_CHMAP_CTRL, 0x0);
        ck("[AMAP] ...and the power-on map is back on SPI 0",
           power_on_page_off(0x000E, 0, 0, kAx8x8 ? 1 : 4), 0);
        if (kAx8x8) {
            for (uint16_t k = 1; k < 4; k++) {
                char w[96];
                snprintf(w, sizeof w, "[AMAP] ...and on SPI %u, its one cluster (#584)", k);
                ck(w, power_on_page_off(0x000E, k, k, 1), 0);
            }
        }
    }

    //! one RMAP-side entry, read back through the 0x904/0x910/0x914 window
    uint32_t loop_rd(uint32_t k) {
        constexpr uint16_t A_CHMAP_SEL = 0x904;
        constexpr uint16_t A_CHMAP_SNAP = 0x910;
        constexpr uint16_t A_CHMAP_LOOP = 0x914;
        axi_write(A_CHMAP_SEL, k);            // side 0 = RMAP
        axi_write(A_CHMAP_SNAP, 1);           // W1S arm
        for (int g = 0; g < 256; g++)
            if ((axi_read(A_CHMAP_SNAP) & 1) == 0) break;
        return axi_read(A_CHMAP_LOOP) & 0xFFu;
    }

    //! ...and what the four provisioned keys read back as: only a physical
    //! AVB entry aliases RMAP, and the retired encodings alias nothing.
    void grade_the_chmap_loop_readback() {
        const uint32_t e0 = loop_rd(0), e1 = loop_rd(1), e2 = loop_rd(2),
                       e3 = loop_rd(3);
        #ifdef AX8X8_TB
        // #584: SPI 0's one cluster is the first TDM render channel, so key
        // 0 projects onto render key 2 (the TDM lane's first key); render
        // keys 0/1 are the pruned DAC lane, and keys 1..3 (SPI 1..3's
        // unrouted clusters) project onto nothing
        ck("[AMAP] the DAC lane's key 0 is driven by no input cluster (#584)",
           static_cast<long>(e0), 0x00);
        ck("[AMAP] the DAC lane's key 1 is driven by no input cluster (#584)",
           static_cast<long>(e1), 0x00);
        ck("[AMAP] render key 2 = SPI 0's cluster = {en, avb 1.1} (#584)",
           static_cast<long>(e2), 0x89);
        ck("[AMAP] render key 3 = unmapped: unrouted clusters alias nothing (#584)",
           static_cast<long>(e3), 0x00);
        #else
        ck("[AMAP] LOOP reads cluster 0 = {en, avb 1.1}", static_cast<long>(e0), 0x89);
        ck("[AMAP] LOOP reads cluster 1 = {en, reserved 5}", static_cast<long>(e1), 0xC5);
        ck("[AMAP] non-physical cluster 2 does not alias RMAP",
           static_cast<long>(e2), 0x00);
        ck("[AMAP] LOOP reads cluster 3 = unmapped",      static_cast<long>(e3), 0x00);
        #endif
    }

    //! the model's own record, DERIVED from the LOOP word: an AVB entry
    //! ({en, src 0}) at global cluster g means {stream idx[5:3],
    //! channel idx[2:0], cluster_offset g (base 0 on port 0),
    //! cluster_channel 0 (mono clusters)}
    void grade_the_get_audio_map_page_zero(const std::vector<uint8_t>& pl) {
        {
        auto rec_of = [](uint32_t ent, uint32_t g, uint8_t* out) {
            out[0] = 0; out[1] = static_cast<uint8_t>((ent >> 3) & 7);
            out[2] = 0; out[3] = static_cast<uint8_t>(ent & 7);
            out[4] = 0; out[5] = static_cast<uint8_t>(g);
            out[6] = 0; out[7] = 0;
        };
        const std::vector<uint8_t> r = aecp_xact(0x002B, 0x4030, pl);
        ck("[AMAP] GET_AUDIO_MAP(SPI 0, page 0) was ANSWERED",
           static_cast<long>(r.size() >= 60), 1);
        if (r.size() >= 60) {
        #ifdef AX8X8_TB
            // #584: SPI 0 owns one cluster, so the provisioned cluster 0
            // entry is its one record and the other keys are other ports'
            ck("[AMAP] status SUCCESS(0): SPI 0 owns a cluster (#584)",
               aecp_status(r), 0);
            ck("[AMAP] cdl = 24 + 8 (one record)",
               static_cast<long>(((static_cast<unsigned>(r[16]) & 7) << 8) | r[17]), 32);
            ck("[AMAP] the frame is as long as it claims", static_cast<long>(r.size()),
               60);
        #else
            ck("[AMAP] status SUCCESS(0), not NOT_IMPLEMENTED",
               aecp_status(r), 0);
            ck("[AMAP] cdl = 24 + 8*2 (two records)",
               static_cast<long>(((static_cast<unsigned>(r[16]) & 7) << 8) | r[17]), 40);
            ck("[AMAP] the frame is as long as it claims", static_cast<long>(r.size()),
               66);
        #endif
            ck("[AMAP] descriptor_type echoed",
               static_cast<long>((static_cast<unsigned>(r[38]) << 8) | r[39]), 0x000E);
            ck("[AMAP] descriptor_index echoed",
               static_cast<long>((static_cast<unsigned>(r[40]) << 8) | r[41]), 0);
            ck("[AMAP] map_index echoed",
               static_cast<long>((static_cast<unsigned>(r[42]) << 8) | r[43]), 0);
        #ifdef AX8X8_TB
            ck("[AMAP] number_of_maps = the ONE fixed partition (#584)",
               static_cast<long>((static_cast<unsigned>(r[44]) << 8) | r[45]), 1);
            ck("[AMAP] number_of_mappings = 1 (its one cluster)",
               static_cast<long>((static_cast<unsigned>(r[46]) << 8) | r[47]), 1);
        #else
            ck("[AMAP] number_of_maps = the ONE fixed partition",
               static_cast<long>((static_cast<unsigned>(r[44]) << 8) | r[45]), 1);
            ck("[AMAP] number_of_mappings = 2 (reserved entry excluded)",
               static_cast<long>((static_cast<unsigned>(r[46]) << 8) | r[47]), 2);
        #endif
            ck("[AMAP] reserved zero",
               static_cast<long>((static_cast<unsigned>(r[48]) << 8) | r[49]), 0);
            uint8_t want0[8];
            uint8_t want1[8];
            rec_of(0x89, 0, want0);
            rec_of(0x83, 2, want1);
            long bad = 0;
            for (int i = 0; i < 8; i++) {
                if (r[50 + i] != want0[i]) bad++;
                if (!kAx8x8 && r[58 + i] != want1[i]) bad++;
            }
            ck(kAx8x8 ? "[AMAP] the record equals the LOOP-derived expectation"
                      : "[AMAP] both records equal the LOOP-derived expectation",
               bad, 0);
        }
        }
    }

    //! the 7.4.44.1 page rule: map_index 1 of a 1-page port
    void grade_the_get_audio_map_page_rule(std::vector<uint8_t>& pl) {
        pl[5] = 0x01;
        const std::vector<uint8_t> rb = aecp_xact(0x002B, 0x4031, pl);
        {
        ck("[AMAP] page 1 answers BAD_ARGUMENTS(7)", aecp_status(rb), 7);
        ck("[AMAP] ...with the real number_of_maps and an EMPTY page",
           static_cast<long>(rb.size() >= 50
                  ? static_cast<long>(((static_cast<unsigned>(rb[44]) << 8) | rb[45]) << 16
                           | ((static_cast<unsigned>(rb[46]) << 8) | rb[47]))
                  : -1), 0x00010000);
        }
    }

    //! the image is the existence authority: probe the first SPI index
    //! absent from this leg's matching entity model
    void prove_an_undeclared_stream_port_input_has_no_map(
            std::vector<uint8_t>& pl) {
        unsigned spi_miss = 0;
        while (spi_miss < 64 && desc_of(0x000E, spi_miss)) spi_miss++;
        pl[5] = 0x00;
        pl[2] = static_cast<uint8_t>(spi_miss >> 8); pl[3] = static_cast<uint8_t>(spi_miss);
        const std::vector<uint8_t> rn = aecp_xact(0x002B, 0x4032, pl);
        ck("[AMAP] first undeclared SPI returns NO_SUCH_DESCRIPTOR(2)",
           aecp_status(rn), 2);
    }

    //! The capture-side map RAM answers through the same face, routed by
    //! descriptor_type. Milan 5.4.2.26 requires NOT_SUPPORTED when the
    //! output has static AUDIO_MAP descriptors. Only the AX7101 8x8 leg
    //! declares dynamic output mappings and therefore returns one runtime
    //! page here: the #658 power-on map, stream channel c on cluster c.
    void grade_the_output_side_of_the_same_face(std::vector<uint8_t>& pl) {
        pl[1] = 0x0F; pl[3] = 0x00;
        const std::vector<uint8_t> ro = aecp_xact(0x002B, 0x4033, pl);
        #ifdef AX8X8_TB
        ck("[AMAP] STREAM_PORT_OUTPUT is served now: SUCCESS(0)",
           aecp_status(ro), 0);
        ck("[AMAP] ...number_of_maps 1, eight records, cdl 24 + 8*8",
           static_cast<long>(ro.size() >= 50
                  ? static_cast<long>((((static_cast<unsigned>(ro[16]) & 7) << 8) | ro[17]) << 16
                           | ((static_cast<unsigned>(ro[44]) << 8) | ro[45]) << 8
                           | ((static_cast<unsigned>(ro[46]) << 8) | ro[47]))
                  : -1), (88 << 16) | (1 << 8) | 8);
        ck("[AMAP] ...and the eight are the power-on map (#658)",
           power_on_page_off(0x000F, 0, 0, 8), 0);
        #else
        ck("[AMAP] static STREAM_PORT_OUTPUT returns NOT_SUPPORTED(11)",
           aecp_status(ro), 11);
        ck("[AMAP] static output reports no dynamic maps, cdl 24",
           static_cast<long>(ro.size() >= 50
                  ? static_cast<long>((((static_cast<unsigned>(ro[16]) & 7) << 8) | ro[17]) << 16
                           | ((static_cast<unsigned>(ro[44]) << 8) | ro[45]) << 8
                           | ((static_cast<unsigned>(ro[46]) << 8) | ro[47]))
                  : -1), (24 << 16));
        #endif
    }

    void provision_the_talker_context_words() {
        printf("-- TCTX: talker CFG words through the live packetizer port --\n");
        axi_write(A_STRM_SEL, 0x101);                    // dir=1 idx=1
        axi_write(A_SW_DMAC_LO, 0xF000AB01);
        axi_write(A_SW_DMAC_HI, 0x000591E0);             // uid 5 in [31:16]
        axi_write(A_SW_CTRL, (2u << 5) | 1u);            // TCTX w0: vid=2, en
        ck("TCTX w0 CTRL readback (port B)", axi_read(A_SW_CTRL), (2u << 5) | 1u);
        ck("TCTX w1 DMAC_LO readback", axi_read(A_SW_DMAC_LO), 0xF000AB01);
        ck("TCTX w2 DMAC_HI readback", axi_read(A_SW_DMAC_HI), 0x000591E0);
        axi_write(A_STRM_SEL, 0x102);                    // untouched talker ctx
        ck("talker 2 CTRL reads 0", axi_read(A_SW_CTRL), 0);
    }

    void prove_the_route_abi_retired_render_and_null() {
        printf("-- route ABI: retired bit / RENDER / NULL (stream 1) --\n");
        // So far every injected frame belonged to s1 (retired bit only) or s2
        // (NULL) while s0 held the reset RENDER claim: the render tap must have
        // stayed silent (RENDER-lowest-wins picks s0, which got no frames)
        ck("render tap silent while s0 owns RENDER", render_beats, 0);
        // demote s0 (window idx 0 commit: en=0 evicts the table override,
        // route=NULL drops its RENDER claim) so s1 wins the render pick
        axi_write(A_STRM_SEL, 0x000);
        axi_write(A_SW_CTRL, (RT_NULL << 1) | 0u);
        // RENDER plus the retired bit: storage masks the retired bit and render
        // still reaches the fabric clone.
        // A CTRL commit re-writes the stream-table entry from the STAGED sid
        // registers (the window ABI: SEL, stage SID, commit CTRL) - re-stage
        // sidB before every s1 CTRL rewrite.
        axi_write(A_STRM_SEL, 0x001);
        axi_write(A_SW_SID_LO, 0x00030001);
        axi_write(A_SW_SID_HI, 0x03000000);
        axi_write(A_SW_CTRL, (RT_RENDER_RETIRED << 1) | 1u);
        ck("s1 CTRL masks retired bit but keeps RENDER", axi_read(A_SW_CTRL), 0x5);
        long xb0 = render_beats;
        uint32_t pc0 = axi_read(A_PCMRX_CNT);
        inject(mkaaf(sidB, 22, 2, 0x30), 120);
        inject(mkaaf(sidB, 23, 2, 0x40), 120);
        ck("RENDER+retired: PCMRX +2", axi_read(A_PCMRX_CNT) - pc0, 2);
        ck("RENDER+retired: 12 fabric-render beats", render_beats - xb0, 12);
        // RENDER alone has the identical observable behavior.
        axi_write(A_SW_SID_LO, 0x00030001);
        axi_write(A_SW_SID_HI, 0x03000000);
        axi_write(A_SW_CTRL, (RT_RENDER << 1) | 1u);
        xb0 = render_beats; pc0 = axi_read(A_PCMRX_CNT);
        inject(mkaaf(sidB, 24, 2, 0x50), 120);
        inject(mkaaf(sidB, 25, 2, 0x60), 120);
        ck("RENDER: PCMRX +2", axi_read(A_PCMRX_CNT) - pc0, 2);
        ck("RENDER: 12 fabric-render beats", render_beats - xb0, 12);
        // NULL: no render; the monitor/depacketizer still count ([M-5.3.8.10]).
        axi_write(A_SW_SID_LO, 0x00030001);
        axi_write(A_SW_SID_HI, 0x03000000);
        axi_write(A_SW_CTRL, (RT_NULL << 1) | 1u);
        xb0 = render_beats; pc0 = axi_read(A_PCMRX_CNT);
        inject(mkaaf(sidB, 26, 2, 0x70), 120);
        inject(mkaaf(sidB, 27, 2, 0x80), 120);
        ck("NULL: PCMRX still counts two PDUs", axi_read(A_PCMRX_CNT) - pc0, 2);
        ck("NULL: no render beats", render_beats - xb0, 0);
        axi_write(A_STRM_SEL, 0x001);
        snap_and_wait();
        ck("NULL still counted: s1 FRAMES_RX = 16", axi_read(A_SW_CNT0 + 9*4), 16);
    }

    void prove_the_talker_arming_terms_above_index_zero() {
        printf("-- talker t>0 arming: window CTRL + per-stream gate terms --\n");
        // the [TCTX] section already committed t1 CTRL en=1 through the window;
        // MAAP + lwSRP are still at their disabled defaults.
        //
        // ASK FOR THE BYPASS EXPLICITLY. This case tests the TCTX ARMING PATH -
        // that a window CTRL commit reaches the per-stream enable - not the
        // admission POLICY. Until VERSION 0x0018 it passed without asking,
        // because AAF_CTRL reset to 0x0002_0002 and bit 1 (cfg_aaf_bypass) ORs
        // past both qualifying terms, so every talker streamed from power-on
        // whether or not a Listener Ready was ever registered. That reset value
        // was the defect (Milan v1.2 5.3.7.3 makes the licence to stream
        // conditional on RECEIVING a Listener Ready/Ready Failed), so the reset
        // is now 0x0002_0000 and this check was passing BECAUSE of it.
        // 2026-07-30: the per-context TCTX CTRL[0] arming lever is GONE - it
        // reset to 0 with no board-software writer, so it held every talker
        // above 0 dark forever, and Milan v1.2 5.3.7.3 / 5.4.2.19 / 5.4.2.20 /
        // 5.5.4.1 leave no room for a per-stream software enable on a Stream
        // Output at all. So AAF_CTRL[0] is now the ONE enable for every talker,
        // exactly as it always was for t0: with it clear, bypass alone must NOT
        // light t1 (this check used to assert the opposite).
        axi_write(A_AAF_CTRL, 0x00020002);   // bypass on, flat enable still 0
        ck("AAF_CTRL.en=0 holds t1 too (one flat enable, no per-context lever)",
           (tap_stream_en() >> 1) & 1, 0);
        ck("t0 still down (AAF_CTRL.en = 0)", tap_stream_en() & 1, 0);
        // t0 up via the legacy flat path (VID 2 + bypass + en - the VID-2 rule)
        axi_write(A_AAF_CTRL, 0x00020003);
        ck("t0 up via AAF_CTRL", tap_stream_en() & 1, 1);
        // t0 EMITS on the wire while t1 is armed (capture slot 0 pairs flow
        // continuously; t>0 has no sample source at datapath level - see the
        // header note, aaf nx [I2T] proves t>0 frame identity)
        uint32_t fr0 = axi_read(A_AAF_FRAMES);
        for (int g = 0; g < 200 && axi_read(A_AAF_FRAMES) == fr0; g++)
            for (int c = 0; c < 512; c++) step();
        ck("t0 emission alive while t1 armed", axi_read(A_AAF_FRAMES) > fr0, 1);
        // lwSRP on without reservations (2026-07-26 mirrored contract): the
        // composition is term-by-term IDENTICAL for every stream now, so
        // cfg_aaf_bypass is the escape hatch for t>0 exactly as for t0 - the
        // old "only t1 drops" asymmetry WAS the honest gap this closes.
        axi_write(A_LWSRP_CTRL, 0x15);          // enable, class-A queue 5
        for (int c = 0; c < 64; c++) step();
        ck("lwSRP on + bypass: t1 rides bypass like t0", (tap_stream_en() >> 1) & 1, 1);
        ck("lwSRP on + bypass: t0 unaffected", tap_stream_en() & 1, 1);
        // bypass CLEAR: no reservation -> EVERY stream gates (FR-SRP-03 for all)
        axi_write(A_AAF_CTRL, 0x00020001);
        for (int c = 0; c < 64; c++) step();
        ck("bypass clear: t1 gates (no reservation)", (tap_stream_en() >> 1) & 1, 0);
        ck("bypass clear: t0 gates too (mirrored)", tap_stream_en() & 1, 0);
        axi_write(A_AAF_CTRL, 0x00020003);       // the VID-2 rule value restored
        for (int c = 0; c < 64; c++) step();
        fr0 = axi_read(A_AAF_FRAMES);
        for (int g = 0; g < 200 && axi_read(A_AAF_FRAMES) == fr0; g++)
            for (int c = 0; c < 512; c++) step();
        ck("t0 emission alive on bypass restore", axi_read(A_AAF_FRAMES) > fr0, 1);
    }

    void prove_the_silence_fill_of_an_armed_sourceless_talker() {
        printf("-- 5.3.7.3 silence fill: an ARMED talker with no source FRAMES --\n");
        // Until 2026-07-28 t1 was armed exactly here and emitted NOTHING: no
        // pair slot had a source behind it (the W3 finding), so a listener that
        // bound it got ACMP SUCCESS and then no packets - the state Milan v1.2
        // 5.3.7.3's first sentence forbids ("...it shall be streaming AVTP
        // packets"). KL_pair_zero_fill now strobes every consumed pair slot at
        // clk_audio/512, silence where nothing feeds it, so an armed talker
        // frames at the media rate. Talkers are told apart by the sid uid16
        // (bytes 24-25): t0 = 0, t1 = 1, from the processor. The explicit
        // TCTX uid 5 cannot override that published identity (processor #202,
        // IEEE 1722-2016 4.4.4.8); sibling contexts keep their own IDs.
        {
            std::vector<uint8_t> cur;
            int t1f = 0, t1sil = 0, t1chans = -1, t1dlen = -1, foreign = 0,
                sibling = 0;
            dut->m_axis_mac_tx_tready = 1;
            for (int c = 0; c < 60000 && t1f < 3; c++) {
                lo();
                if (dut->m_axis_mac_tx_tvalid && dut->m_axis_mac_tx_tready) {
                    for (int l = 0; l < 8; l++)
                        if ((dut->m_axis_mac_tx_tkeep >> l) & 1)
                            cur.push_back((dut->m_axis_mac_tx_tdata >> (8*l)) & 0xFF);
                    if (dut->m_axis_mac_tx_tlast) {
                        // TX AAF rides the VID-2 C-TAG (the AAF_CTRL[27:16]
                        // rule), so allow for the 4-byte 802.1Q shim
                        size_t off = (cur.size() > 17 && cur[12] == 0x81
                                      && cur[13] == 0x00) ? 4 : 0;
                        if (cur.size() >= 86 + off && cur[12+off] == 0x22
                            && cur[13+off] == 0xF0 && cur[14+off] == 0x02) {
                            int uid = (cur[24+off] << 8) | cur[25+off];
                            if (uid == 1) {
                                t1f++;
                                t1chans = cur[32+off];
                                t1dlen  = (cur[34+off] << 8) | cur[35+off];
                                bool z = true;
                                for (size_t i = 38+off;
                                     i < 38 + off + 48 && i < cur.size(); i++)
                                    if (cur[i]) z = false;
                                if (z) t1sil++;
                            } else if (uid >= 2 && uid < kNstreamsTb) {
                                // 2026-07-30: t2/t3 are ELABORATED contexts and
                                // this posture has bypass on, so they are
                                // licensed and MUST also be framing silence
                                // (Milan 5.3.7.3). They are counted, not
                                // condemned - and the count is only reachable
                                // at all because their identity is now derived
                                // (they used to emit uid 0, i.e. they were
                                // silently booked as t0 and this classifier was
                                // blind to them). The bound is the ELABORATED
                                // shape, not a hard 4: at N=8 talkers 4..7 are
                                // just as real, and hardcoding 4x4 here made the
                                // 8x8 leg call them foreign.
                                sibling++;
                            } else if (uid != 0) {
                                foreign++;      // an uid we never elaborated
                            }
                        }
                        cur.clear();
                    }
                }
                hi();
            }
            ck("silence fill: armed t1 EMITS AAF PDUs", t1f >= 3, 1);
            ck("silence fill: t1 channels_per_frame = wire width", t1chans, 2);
            ck("silence fill: t1 stream_data_length = 48", t1dlen, 48);
            ck("silence fill: t1 payload is DIGITAL SILENCE, every PDU",
               t1sil, t1f);
            // no PDU may carry an unique_id this shape never elaborated
            ck("silence fill: no PDU from an unelaborated uid", foreign, 0);
            // ...and the sibling contexts ARE streaming under the same licence,
            // each under its OWN derived stream_id (they emitted uid 0 before
            // the identity fix, which is exactly what made this test blind)
            ck("silence fill: sibling talkers t2/t3 frame too (5.3.7.3)",
               sibling > 0, 1);
        }
    }

    // ==================================================================
    //  DELETED 2026-08-13: the 5.5.2.7 SRP-ONLY licence (a Listener Ready opens the gate with zero ACMP).
    //  SUBJECT GONE. hdl/ieee8021q/srp/ is deleted in full - applicant,
    //  registrar, TA registrar, walker, ingress, context table, MRPDU
    //  serializer, timers and KL_lwsrp_bw_gate. SRP is the protocol
    //  processor's KL_srp_top now and it publishes a class-D face, not an
    //  attribute-row table: milan_datapath ties srp_ctx_gnt_w,
    //  srp_ctx_rd_sid_w, srp_ctx_rd_stat_w, lwsrp_tx_count and
    //  lwsrp_rx_pdus to zero, so the 0x800 window's SRP master and the
    //  0x85C readback are STRUCTURAL ZEROS with nothing behind them.
    //
    //  AND THE LICENCE ITSELF IS OUT OF REACH ON THIS LEG, which is the
    //  part worth stating plainly rather than burying. The processor only
    //  declares a Talker Advertise for a source that is DECLARING, and
    //  acmp_declaring_o is reachable only through a MAAP ALLOC_DA success.
    //  milan_dp elaborates KL_maap at the silicon rate (MAAP_CLK_HZ_P
    //  defaults to MILAN_CLK_FREQ_HZ = 100 MHz), so its Annex B claim walk
    //  - 3 probes x ~500 ms plus announce - is ~1.5e8 cycles away.
    //  MEASURED: still PROBING after 40,000,000 cycles, and the first MSRP
    //  and MVRP frames appear only somewhere inside that window. A leg that
    //  waited for them would add ~25 minutes per elaboration to a nine-leg
    //  suite.
    //
    //  WHERE THE COVERAGE IS NOW: tb/verilator/pp_shadow compresses BOTH
    //  the processor's millisecond and KL_maap's onto one grid, and grades
    //  the DA gate, the SUCCESS PROBE_TX answer with its stream_id and
    //  stream_dest_mac, and the MSRP/MVRP frames on the shared control
    //  lane. The processor's own repository grades the SRP state machines.
    // ==================================================================
    // ==================================================================
    //  MILAN 4.2.7.2.1 DOMAIN ADOPT AT THE DATAPATH (gh #63 I4): a class-A
    //  Domain declaration with a different VID moves LWSRP_DOM (0x788),
    //  the AAF C-TAG on the wire and the CRF talker's 0x750 tag word all
    //  at once - the reservation and the frames are one pair - and the
    //  adoption REVERTS on the engine-enable fall.
    // ==================================================================
    void prove_the_domain_adopt_tag_words() {
        printf("-- 4.2.7.2.1 Domain adopt: 0x788 + the AAF/CRF tag words --\n");
        constexpr uint16_t A_CRFT_CTRL_L = 0x750;
        const uint32_t link_was =
            park_the_link_guard_and_grade_the_domain_defaults();
        prove_a_class_a_domain_declaration_is_adopted();
        prove_the_aaf_ctag_follows_the_adopted_pair();
        //! ---- DELETED 2026-08-13: the CRF tag word half, and the revert.
        //! Two subjects, both gone with hdl/ieee8021q/srp/:
        //!
        //!  (a) "the CRF talker's tag word follows the adopted pair"
        //!      (0x750[19:8] VID, [22:20] PCP). Those fields are gated by
        //!      crft_class_a_w, the CRF output's SR class A LICENCE, which
        //!      needs an admitted reservation. The processor only admits a
        //!      source that is DECLARING, and declaring needs a MAAP
        //!      ALLOC_DA success - ~1.5e8 cycles away at this leg's silicon
        //!      MAAP rate (see the deleted lwSRP sections for the
        //!      measurement). The fields read a structural 0 here and
        //!      asserting 0 would say nothing about the adopted pair.
        //!
        //!  (b) "enable-fall REVERTS to the defaults". LWSRP_CTRL's enable
        //!      used to command the fabric's own applicant, and the 4.2.7.2.1
        //!      reset list was implemented against it. The adoption is the
        //!      processor's KL_srp_domain now (lwsrp_adopt_valid is
        //!      pp_cd_srp_domain_adopted_w) and it takes NO enable from this
        //!      register, so clearing 0x680 does not command a revert and
        //!      the check was asserting that a write reaches a wire it no
        //!      longer reaches.
        //!
        //! WHAT SURVIVED IS THE PART THAT MATTERS AND IT IS ABOVE: a
        //! received class-A Domain declaration with a different VID really
        //! is adopted (0x788 = {adopted, prio 3, VID 5}), a re-declaration
        //! of the adopted pair really does heal domain_ok, and the AAF
        //! C-TAG on the wire really does move with it - the reservation and
        //! the frames are one pair, which is the clause's whole point.
        axi_write(A_LINK_CTRL_L, link_was);  // the guard's posture restored
        for (int c = 0; c < 64; c++) step();
        prove_the_engine_off_and_maap_hold_both_talkers();
        prove_a_w0_commit_is_not_an_egress_lever();
    }

    //! The two domain faces the section moves: the adopted {prio, VID} word
    //! and the link-guard control the adoption's revert rides on.
    static constexpr uint16_t A_LWSRP_DOM_L = 0x788;
    static constexpr uint16_t A_LINK_CTRL_L = 0x71C;

    // entry state: LWSRP_CTRL 0x15 (engine on), AAF_CTRL 0x00020003
    // (en + bypass) - t0 is emitting tagged AAF zero-fill PDUs.
    // Adoption reverts on link-down, and eff_link rides the LINK GUARD's
    // establishment window - park the guard disabled (LINK_CTRL[2]) so
    // eff_link = i_link_up = 1 deterministically for this case.
    uint32_t park_the_link_guard_and_grade_the_domain_defaults() {
        const uint32_t link_was = axi_read(A_LINK_CTRL_L);
        axi_write(A_LINK_CTRL_L, link_was | 0x4);
        for (int c = 0; c < 64; c++) step();
        ck("adopt-dp: defaults in force (0x788 = {prio 3, vid 2})",
           axi_read(A_LWSRP_DOM_L), 0x00030002);
        return link_was;
    }

    // ---- inject the bridge Domain {class A, prio 3, VID 5} ---------
    void prove_a_class_a_domain_declaration_is_adopted() {
        uint8_t dm[60]; memset(dm, 0, sizeof dm);
        const uint8_t msrp_da2[6] = {
            0x01,0x80,0xC2,0x00,0x00,0x0E};
        memcpy(dm, msrp_da2, 6);
        dm[6]=0x02; dm[7]=0xAA; dm[8]=0xBB; dm[9]=0xCC; dm[10]=0xDD;
        dm[11]=0x02;
        dm[12]=0x22; dm[13]=0xEA;
        dm[14]=0;                       // ProtocolVersion
        dm[15]=4; dm[16]=4;             // Domain (type 4), AttributeLength 4
        dm[17]=0; dm[18]=9;             // AttributeListLength
        dm[19]=0; dm[20]=1;             // VectorHeader: NOV 1
        dm[21]=6;                       // SRclassID = A
        dm[22]=3;                       // SRclassPriority = 3
        dm[23]=0; dm[24]=5;             // SRclassVID = 5
        dm[25]=36;                      // ThreePacked JoinIn
        inject(dm, 60, 2000);
        uint32_t domw = 0;
        for (int g = 0; g < 64 && domw != 0x01030005u; g++) {
            for (int c = 0; c < 64; c++) step();
            domw = axi_read(A_LWSRP_DOM_L);
        }
        ck("adopt-dp: 0x788 reads {adopted, prio 3, VID 5}",
           domw, 0x01030005u);
        // the adopt event latches the boundary until the (now-operational)
        // pair is re-declared - the same PDU again heals it
        inject(dm, 60, 2000);
        ck("adopt-dp: re-declaration of the adopted pair heals domain_ok",
           (axi_read(0x694) >> 5) & 1, 1);
    }

    // ---- the AAF C-TAG follows: TCI = {PCP 3, DEI 0, VID 5} --------
    void prove_the_aaf_ctag_follows_the_adopted_pair() {
        auto tag_of_next_aaf = [&]() -> int {
            std::vector<uint8_t> fr;
            dut->m_axis_mac_tx_tready = 1;
            for (int c = 0; c < 60000; c++) {
                lo();
                if (dut->m_axis_mac_tx_tvalid && dut->m_axis_mac_tx_tready) {
                    for (int l = 0; l < 8; l++)
                        if ((dut->m_axis_mac_tx_tkeep >> l) & 1)
                            fr.push_back((dut->m_axis_mac_tx_tdata >> (8*l)) & 0xFF);
                    if (dut->m_axis_mac_tx_tlast) {
                        if (fr.size() >= 20 && fr[12] == 0x81 && fr[13] == 0x00
                            && fr[16] == 0x22 && fr[17] == 0xF0
                            && fr[18] == 0x02) {
                            int tci = (fr[14] << 8) | fr[15];
                            hi();
                            return tci;
                        }
                        fr.clear();
                    }
                }
                hi();
            }
            return -1;
        };
        ck("adopt-dp: AAF C-TAG TCI = {PCP 3, VID 5} (0x6005)",
           static_cast<uint32_t>(tag_of_next_aaf()), 0x6005);
    }

    //! With the engine disabled t1 re-arms, and the one MAAP claim engine
    //! holds every talker alike while the address is unclaimed.
    void prove_the_engine_off_and_maap_hold_both_talkers() {
        axi_write(A_LWSRP_CTRL, 0x14);          // disable, class-A queue 5 kept
        for (int c = 0; c < 64; c++) step();
        ck("lwSRP off: t1 re-arms", (tap_stream_en() >> 1) & 1, 1);
        // MAAP enabled + unclaimed holds t0 AND t1 alike (the engine-wide
        // term - ONE claim engine; mirrors t0's composition, see the RTL note)
        axi_write(A_MAAP_CTRL, 0x0801);
        for (int c = 0; c < 16; c++) step();
        ck("MAAP unclaimed: t1 held", (tap_stream_en() >> 1) & 1, 0);
        ck("MAAP unclaimed: t0 held too", tap_stream_en() & 1, 0);
        axi_write(A_MAAP_CTRL, 0x0800);
        for (int c = 0; c < 16; c++) step();
        ck("MAAP off: both restored", tap_stream_en() & 3, 3);
    }

    // TCTX w0 CTRL[0] IS NO LONGER AN EGRESS LEVER (2026-07-30). The word
    // still carries chans/VID and still lands in the packetizer's context
    // RAM, but nothing consults bit 0: a Stream Output the shape elaborated
    // streams when SRP licenses it (Milan 5.3.7.3's licence has no software
    // term, and 5.4.2.20 forbids STOP_STREAMING on a Stream Output). So a
    // w0 commit with bit 0 clear must leave egress exactly as it was - the
    // check that used to assert it "disarms t1", inverted into the property
    // that replaced it.
    void prove_a_w0_commit_is_not_an_egress_lever() {
        axi_write(A_STRM_SEL, 0x101);
        axi_write(A_SW_CTRL, (2u << 5) | 0u);            // TCTX w0: vid=2, bit0=0
        for (int c = 0; c < 16; c++) step();
        ck("w0 CTRL[0]=0 does NOT stop t1 (no per-stream software enable)",
           (tap_stream_en() >> 1) & 1, 1);
        ck("t0 unaffected by the t1 w0 commit", tap_stream_en() & 1, 1);
        // ...and with bypass on (this posture) every ELABORATED talker is
        // licensed, so t2/t3 stream too - the 5.3.7.3 zero-fill truth the old
        // "never armed" expectation could only hold because the missing enable
        // kept them dark. Their identity is asserted on the wire in the
        // reset-licence case at the top of this file.
        ck("t2/t3 armed too (shape-static, reset-armed)",
           (tap_stream_en() >> 2) & 3, 3);
    }

    // ==================================================================
    //  DELETED 2026-08-13: the N-sink ACMP ctx2 window bind, the gh #58 D1 SET_STREAM_FORMAT refusal, and the E3 journal-ingest replay.
    //  SUBJECT GONE. KL_acmp_tlkr_ctx, KL_acmp_responder, KL_acmp_listener,
    //  KL_acmp_lstn_ctx and acmp_pkg.sv are deleted. The processor runs the
    //  BIND_RX ladder internally and publishes a bind RECORD, so
    //  milan_datapath ties acmp_tbl_gnt_w and acmp_tbl_ctx_w to zero and
    //  the 0x800 window's ACMP table master reads a STRUCTURAL ZERO: the
    //  per-context SID/DMAC/STATE words this section read are not a stale
    //  view, they have no source at all. ACMPL_STATE 0x6A4's ladder fields
    //  went with them ([2:0] SM state, [14:13] probing, [12:8] acmp_status).
    //
    //  The bind itself is ALIVE and it is graded - see the TRAP-1 section,
    //  which drives a real CONNECT_RX_COMMAND, answers the listener's own
    //  PROBE_TX and checks the resulting entry-0 stream-table alias against
    //  the RX parser. That is the property that survived; the table window
    //  is not.
    //
    //  LEGACY SUBJECT GONE. KL_aecp_top and the repository-local validator,
    //  parser, AEM store, response builder, patcher and persistence journal
    //  are deleted. The protocol processor's AECP uCPU is now live and serves
    //  its declared inventory, including GET_STREAM_FORMAT and GET_COUNTERS.
    //  Those command paths are graded in the processor, pp_shadow and wire
    //  sections of this harness. SET_STREAM_FORMAT is served since 0x0053
    //  (the #67 block below grades it end to end), and
    //  the retired 0x7B8 journal group remains structural zero. The deleted
    //  checks in this location therefore still have no equivalent old-local
    //  state to inspect; the current behaviors are tested at their new owner.
    // ==================================================================
    // ======================================================================
    // [FAN] #948: ONE TALKER STREAM BOUND TO SEVERAL STREAM INPUTS, the 8x8
    // shape. IEEE 1722.1-2021 8.2 lets each sink bind on its own, so one
    // stream_id can be the source of several of the entity's inputs, and
    // each receives every PDU: its own Table 5.6 counters (Milan v1.2
    // 5.3.8.10) and its own share of the depacketizer's output, the render
    // path's input (its DEPKT tally, LCTX w11). The bench found the first
    // input of two starved: the parser gave each PDU to the highest matching
    // context only. A controller binds inputs 4 and 6 to one talker over
    // ACMP, then 7 as well, then unbinds 4; each probe is answered with the
    // talker's stream_id. The inputs' formats are written through the CSR
    // window while they are unbound, as the split firmware writes them
    // (#946). Between those, a controller STOPs input 4, then 6, and STARTs
    // each again (Milan v1.2 5.3.8.7): the stopped input discards its share of
    // each PDU while the other input sharing the stream receives every one,
    // and the stopped input's FRAMES_RX still counts each, a PDU received on
    // this Stream Input (Table 5.6). Last, inputs 6 and 7 take the shortest
    // Base format, one channel at 48 kHz (Milan v1.2 Table 6.1: 24 octets, a
    // 62-octet frame, 66 behind a C-VLAN tag), whose frames end before the
    // monitor's enqueue pulse, and each receives every PDU. It runs last, so
    // no later section reads the state it leaves.
    // ======================================================================
    const uint8_t fan_sid_[8] = {0x5B, 0, 0, 0, 0, 0x5B, 0, 0x0A};
    const uint8_t fan_talker_[8] = {0x02, 0, 0, 0, 0, 0x5B, 0, 0};
    const uint8_t fan_dmac_[6] = {0x91, 0xE0, 0xF0, 0x00, 0x5B, 0x0A};
    //! CONNECT_RX_COMMAND (bind, 1) or DISCONNECT_RX_COMMAND (unbind, 0) of listener_unique_id s to the talker's
    //! unique_id 0; a bind's probe is answered with the talker's stream_id
    void fan_acmp(int s, bool bind) {
        uint8_t f[72]; memset(f, 0, sizeof f);
        const uint8_t mc[6] = {0x91, 0xE0, 0xF0, 0x01, 0x00, 0x00};
        memcpy(f, mc, 6);
        const uint8_t csrc[6] = {0x68, 0x05, 0xCA, 0x95, 0xB2, 0xD1};
        memcpy(f + 6, csrc, 6);
        f[12] = 0x22; f[13] = 0xF0; f[14] = 0xFC; f[15] = bind ? 0x06 : 0x08;
        f[16] = 0x00; f[17] = 44;
        for (int i = 26; i < 34; i++) f[i] = static_cast<uint8_t>(i);   // the controller
        memcpy(f + 34, fan_talker_, 8);
        const uint8_t us[8] = {0x02, 0x00, 0x00, 0xFF, 0xFE, 0x00, 0x00, 0x01};
        memcpy(f + 42, us, 8);
        f[52] = 0x00; f[53] = static_cast<uint8_t>(s);                  // listener_unique_id
        f[62] = 0x94; f[63] = static_cast<uint8_t>(0x80 + s + (bind ? 0 : 0x10));
        probe_seen_luid[s] = false;
        inject(f, 70, 3000);
        if (!bind) return;
        char nm[96];
        snprintf(nm, sizeof nm, "[FAN] binding input %d: the listener launched its PROBE_TX", s);
        ck(nm, probe_seen_luid[s] ? 1 : 0, 1);
        answer_probe(s, fan_sid_, fan_dmac_, fan_talker_, 0);
    }
    //! an input's FRAMES_RX in the CSR window, its DEPKT tally, and its FRAMES_RX as a controller reads it,
    //! GET_COUNTERS of the STREAM_INPUT through the processor (Table 7-157 @44)
    struct FanSnap { uint32_t frx, pdus, gc; };
    uint16_t fan_gc_seq_ = 0x4940;
    FanSnap fan_read(int s) {
        axi_write(A_STRM_SEL, static_cast<uint32_t>(s) & 0xF);
        snap_and_wait();
        FanSnap n{axi_read(A_SW_CNT0 + 9*4), axi_read(A_SW_PDUS) & 0xFFFFu, 0};
        const std::vector<uint8_t> r = aecp_xact(0x0029, fan_gc_seq_++, {0x00, 0x05, 0x00, static_cast<uint8_t>(s)});
        n.gc = (r.size() >= 174 && aecp_status(r) == 0) ? ctr_word(r, 11) : 0xDEADBEEFu;
        return n;
    }
    //! `n` PDUs of the talker, then every input in `on` counted each and received each, every input in `off`
    //! neither, and every input in `stopped` counted each but received none (5.3.8.7); the shared PCMRX total
    //! counts one PDU per receiving input
    void fan_round(const char* tag, int n, std::initializer_list<int> on, std::initializer_list<int> off,
                   std::initializer_list<int> stopped = {}) {
        std::array<FanSnap, 8> b{};
        for (int s : on) b[s] = fan_read(s);
        for (int s : off) b[s] = fan_read(s);
        for (int s : stopped) b[s] = fan_read(s);
        const uint32_t pc0 = axi_read(A_PCMRX_CNT);
        for (int k = 0; k < n; k++) inject(mkaaf(fan_sid_, fan_seq_++, 2, static_cast<uint8_t>(0x20 + k)), 120);
        for (int i = 0; i < 2600; i++) step();                    // past one Table 5.6 interval commit
        char nm[120];
        for (int s : on) {
            const FanSnap a = fan_read(s);
            snprintf(nm, sizeof nm, "[FAN] %s: input %d's FRAMES_RX counts every PDU", tag, s);
            ck(nm, a.frx - b[s].frx, static_cast<uint32_t>(n));
            snprintf(nm, sizeof nm, "[FAN] %s: input %d receives every PDU (its DEPKT tally)", tag, s);
            ck(nm, a.pdus - b[s].pdus, static_cast<uint32_t>(n));
            snprintf(nm, sizeof nm, "[FAN] %s: GET_COUNTERS of input %d answers its FRAMES_RX", tag, s);
            ck(nm, a.gc, a.frx);
        }
        for (int s : off) {
            const FanSnap a = fan_read(s);
            snprintf(nm, sizeof nm, "[FAN] %s: input %d counts and receives nothing", tag, s);
            ck(nm, (a.frx - b[s].frx) + (a.pdus - b[s].pdus), 0);
        }
        for (int s : stopped) {
            const FanSnap a = fan_read(s);
            snprintf(nm, sizeof nm, "[FAN] %s: the stopped input %d's FRAMES_RX still counts every PDU", tag, s);
            ck(nm, a.frx - b[s].frx, static_cast<uint32_t>(n));
            snprintf(nm, sizeof nm, "[FAN] %s: the stopped input %d receives nothing (its DEPKT tally)", tag, s);
            ck(nm, a.pdus - b[s].pdus, 0);
        }
        snprintf(nm, sizeof nm, "[FAN] %s: the depacketizer emits one PDU per receiving input", tag);
        ck(nm, axi_read(A_PCMRX_CNT) - pc0, static_cast<uint32_t>(n) * static_cast<uint32_t>(on.size()));
    }
    uint8_t fan_seq_ = 0x10;
    //! `n` PDUs of the talker at one channel, 62-octet frames, or 66 behind a C-VLAN tag, then every input in `on`
    //! counted each and received each, and the shared PCMRX total counts one PDU per receiving input (#948)
    void fan_round_one_channel(const char* tag, int n, bool vlan, std::initializer_list<int> on) {
        std::array<FanSnap, 8> b{};
        for (int s : on) b[s] = fan_read(s);
        const uint32_t pc0 = axi_read(A_PCMRX_CNT);
        for (int k = 0; k < n; k++) {
            const uint8_t* u = mkaaf(fan_sid_, fan_seq_++, 1, static_cast<uint8_t>(0x40 + k));
            if (vlan) {
                uint8_t f[66];
                memcpy(f, u, 12);
                f[12] = 0x81; f[13] = 0x00; f[14] = 0x60; f[15] = 0x02;   // C-VLAN, PCP 3, VID 2
                memcpy(f + 16, u + 12, 50);
                inject(f, 66);
            } else {
                inject(u, 62);
            }
        }
        for (int i = 0; i < 2600; i++) step();                    // past one Table 5.6 interval commit
        char nm[120];
        for (int s : on) {
            const FanSnap a = fan_read(s);
            snprintf(nm, sizeof nm, "[FAN] %s: input %d's FRAMES_RX counts every PDU", tag, s);
            ck(nm, a.frx - b[s].frx, static_cast<uint32_t>(n));
            snprintf(nm, sizeof nm, "[FAN] %s: input %d receives every PDU (its DEPKT tally)", tag, s);
            ck(nm, a.pdus - b[s].pdus, static_cast<uint32_t>(n));
        }
        snprintf(nm, sizeof nm, "[FAN] %s: the depacketizer emits one PDU per receiving input", tag);
        ck(nm, axi_read(A_PCMRX_CNT) - pc0, static_cast<uint32_t>(n) * static_cast<uint32_t>(on.size()));
    }
    //! STOP_STREAMING (0x0023) or START_STREAMING (0x0022) of STREAM_INPUT s over AECP
    uint16_t fan_ss_seq_ = 0x4980;
    void fan_stream(int s, bool start) {
        const std::vector<uint8_t> r = aecp_xact(start ? 0x0022 : 0x0023, fan_ss_seq_++,
                                                 {0x00, 0x05, 0x00, static_cast<uint8_t>(s)});
        char nm[96];
        snprintf(nm, sizeof nm, "[FAN] %s_STREAMING of input %d answered SUCCESS", start ? "START" : "STOP", s);
        ck(nm, aecp_status(r), 0);
    }
    void prove_one_stream_bound_to_several_inputs() {
        if (kNstreamsTb < 8) return;
        printf("-- [FAN] #948: one talker stream bound over ACMP to inputs 4 and 6, then 7 as well, then 4 unbound --\n");
        // the earlier sections' window overrides of 4, 6 and 7 released to their ACMP aliases (an eviction with
        // nothing staged), and each input's format written while it is unbound
        for (int s : {4, 6, 7}) {
            axi_write(A_STRM_SEL, static_cast<uint32_t>(s));
            axi_write(A_SW_CTRL, 0);
            axi_write(A_SW_FMT_LO, FMT_LO);
            axi_write(A_SW_FMT_HI, FMT_HI);
        }
        fan_acmp(4, true);
        fan_acmp(6, true);
        fan_round("two inputs on one stream", 4, {4, 6}, {7});
        // Milan v1.2 5.3.8.7, input by input: the lower and then the higher of the two stopped
        fan_stream(4, false);
        fan_round("input 4 stopped", 4, {6}, {7}, {4});
        fan_stream(4, true);
        fan_round("input 4 started again", 4, {4, 6}, {7});
        fan_stream(6, false);
        fan_round("input 6 stopped", 4, {4}, {7}, {6});
        fan_stream(6, true);
        fan_round("input 6 started again", 4, {4, 6}, {7});
        fan_acmp(7, true);
        fan_round("three inputs on one stream", 4, {4, 6, 7}, {});
        fan_acmp(4, false);
        fan_round("input 4 unbound", 4, {6, 7}, {4});
        // inputs 6 and 7 unbound, their format written at one channel of 48 kHz, and bound again
        fan_acmp(6, false);
        fan_acmp(7, false);
        for (int s : {6, 7}) {
            axi_write(A_STRM_SEL, static_cast<uint32_t>(s));
            axi_write(A_SW_CTRL, 0);
            axi_write(A_SW_FMT_LO, (1u << 22) | (6u << 12));
            axi_write(A_SW_FMT_HI, FMT_HI);
        }
        fan_acmp(6, true);
        fan_acmp(7, true);
        fan_round_one_channel("one channel at 48 kHz, 62-octet frames", 4, false, {6, 7});
        fan_round_one_channel("one channel at 48 kHz, 66-octet tagged frames", 4, true, {6, 7});
    }

    // ======================================================================
    // item-5 (N x N, the AX 8x8 target): full-index routing sweep. The checks
    // above prove idx 1/2/3 at N=4; this proves EVERY fresh index 3..N-1 is
    // provisioned, live, and routed independently AT THE SAME TIME. Default
    // build (N=4) walks idx 3; the obj_nxn8 build (-GN_STREAMS=8) walks idx
    // 3..7 - the top half of the stream-index space that exists only at N=8,
    // so a PASS here IS the 8-stream routing proof the AX shape needs.
    void prove_n_wide_routing_by_index() {
        printf("-- N-wide routing: fresh streams 3..%d live at once, by index --\n",
               kNstreamsTb - 1);
        // Provision every fresh stream simultaneously with the retired route bit
        // set. PCMRX attribution must remain live while the bit is masked and no
        // reserved media surface reappears. sid(s) = {0x30+s,0,0,0,0,0x30+s,0,s}.
        for (int s = 3; s < kNstreamsTb; s++) {
            uint32_t sid_hi = (static_cast<uint32_t>(0x30 + s) << 24);
            uint32_t sid_lo = (static_cast<uint32_t>(0x30 + s) << 16) | static_cast<uint32_t>(s);
            axi_write(A_STRM_SEL, s & 0xF);                  // dir=0 idx=s
            axi_write(A_SW_SID_LO, sid_lo);
            axi_write(A_SW_SID_HI, sid_hi);
            axi_write(A_SW_FMT_LO, FMT_LO);
            axi_write(A_SW_FMT_HI, FMT_HI);
            axi_write(A_SW_CTRL, (RT_RETIRED << 1) | 1u);    // en, retired bit
        }
        // CFG readback per stream through the ENGINE-ARBITRATED LCTX port B
        for (int s = 3; s < kNstreamsTb; s++) {
            axi_write(A_STRM_SEL, s & 0xF);
            char nm[56]; snprintf(nm, sizeof nm, "ctx%d CTRL readback (port B)", s);
            ck(nm, axi_read(A_SW_CTRL), 0x1);
        }
        // inject one uniquely-payloaded frame per stream, interleaved, ALL table
        // entries live: the classifier must tag each frame with the right index.
        uint32_t pcwide0 = axi_read(A_PCMRX_CNT);
        long rwide0 = render_beats;
        for (int s = 3; s < kNstreamsTb; s++) {
            uint8_t sid[8] = {static_cast<uint8_t>(0x30 + s), 0, 0, 0, 0,
                              static_cast<uint8_t>(0x30 + s), 0, static_cast<uint8_t>(s)};
            inject(mkaaf(sid, static_cast<uint8_t>(0x40 + s), 2, static_cast<uint8_t>(0xA0 + s)), 120);
        }
        ck("sweep: shared PCMRX counts one PDU per fresh stream",
           axi_read(A_PCMRX_CNT) - pcwide0, static_cast<unsigned>(kNstreamsTb - 3));
        ck("sweep: retired route bit never reaches fabric render",
           render_beats - rwide0, 0);
        // isolation: each fresh stream counted EXACTLY its own single frame (no
        // cross-count across the N simultaneously-live contexts) - Table 7-157.
        for (int s = 3; s < kNstreamsTb; s++) {
            axi_write(A_STRM_SEL, s & 0xF);
            snap_and_wait();
            char nm[64];
            snprintf(nm, sizeof nm, "ctx%d FRAMES_RX == 1 (isolated)", s);
            ck(nm, axi_read(A_SW_CNT0 + 9*4), 1);
            snprintf(nm, sizeof nm, "ctx%d PDUS == 1", s);
            ck(nm, axi_read(A_SW_PDUS), 1);
        }
        // an unknown sid (no table entry at any index) is still ignored at width N
        {
            const uint8_t sidU[8] = {
                0x5A, 0, 0, 0, 0, 0x5A, 0, 0x0F};
            uint32_t before = axi_read(A_PCMRX_CNT);
            long render_before = render_beats;
            inject(mkaaf(sidU, 50, 2, 0x11), 120);
            ck("sweep: unknown sid ignored by PCMRX",
               axi_read(A_PCMRX_CNT), before);
            ck("sweep: unknown sid ignored by fabric render",
               render_beats, render_before);
        }
    }

    // ======================================================================
    // TRAP-1 END-TO-END — REGRESSION GUARD for the fabric-listener blocker
    // (found 2026-07-26, fixed the same day; this section asserts the FIX).
    //
    // The defect: any window CTRL write at index 0 detached the entry-0 ACMP
    // alias FOR GOOD, so a later ACMP bind of listener 0 was cosmetic - the
    // listener SM reported bound, the stream table never saw that stream_id,
    // the parser never matched. PARSED climbed, MATCHED did not: the 8x8
    // blocker's exact symptom, reached from a CSR write sequence a
    // provisioning client would make. Two RTL terms combined to allow it:
    //   * `(|{wing_sid_hi_r, wing_sid_lo_r})` was meant to mean "a sid was
    //     staged for this commit", but the staging pair is GLOBAL, not per
    //     index - any earlier stage for any OTHER listener satisfied it, so a
    //     route-flags-only CTRL write at idx 0 armed entry 0 with that other
    //     listener's stream_id;
    //   * `| ~csr_lctx_wr_data_w[0]` let an en=0 CTRL write through
    //     unconditionally, so even "clear this sink" reached the table -
    //     and KL_stream_table's ovr_armed_r[0] was set by ANY write and
    //     cleared only by RESET, so there was no way back to alias mode.
    //
    // The fix, asserted below:
    //   * win_commit_glue tags the staging set with the index it was staged
    //     for (`wing_stg_hit_w`), so a commit only overrides the table when a
    //     sid was staged FOR THAT INDEX, and an eviction with nothing staged
    //     commits the ZERO sid;
    //   * KL_stream_table treats {valid=0, sid=0} as RELEASE-TO-ALIAS and
    //     disarms ovr_armed_r[idx], so entry 0 returns to the ACMP alias at
    //     runtime.
    //
    // tb/verilator/avtp_parser/sim_tbl.cpp T6 covers the table-level
    // mechanism from a clean reset; this section proves the behaviour through
    // the real CSR window in the real datapath. Asserted through the 0x8B4
    // APRB probe group only - upstream of format, route and depacketizer
    // policy - so the verdict under test is the stream-table match itself and
    // nothing else. Runs last: it leaves listener 0 provisioned.
    void prove_the_entry_zero_alias_survives_window_writes() {
        printf("-- TRAP-1: entry-0 ACMP alias survives window writes (regression) --\n");
        // Let any retained protocol response finish before measuring the
        // pre-filter parser tap.
        for (int c = 0; c < 400; c++) step();
        const unsigned long armed_pre = aprb_armed();
        bind_listener_zero_over_acmp_with_an_explicit_sid();
        const unsigned long armed_bound =
            grade_the_bound_alias_verdict(armed_pre);
        prove_a_stopped_stream_input_discards();
        prove_a_stopped_stream_input_counts_no_interruption();
        prove_a_stopped_crf_media_clock_input_never_locks();
        grade_the_stream_setters_end_to_end();
        prove_the_window_writes_leave_entry_zero_alone(armed_bound);
        prove_an_acmp_rebind_lands_on_a_live_alias();
        prove_a_foreign_sid_is_parsed_but_not_matched();
    }

    //! The 0x8B4 APRB probe group: the pre-filter parser tap this section
    //! reads every verdict off, upstream of format, route and depacketizer
    //! policy - so what is under test is the stream-table match itself.
    static constexpr uint16_t A_APRB_PARSED = 0x8B4;
    static constexpr uint16_t A_APRB_MATCHED = 0x8B8;
    static constexpr uint16_t A_APRB_INFO = 0x8C4;
    uint32_t aprb_armed()   { return (axi_read(A_APRB_INFO) >> 16) & 0xFF; }
    uint32_t aprb_matched() { return axi_read(A_APRB_MATCHED); }
    uint32_t aprb_parsed()  { return axi_read(A_APRB_PARSED); }

    //! the entry-0 alias's stream_id, in every frame the section injects
    static constexpr uint8_t sid0[8] = {
        0x02,0x00,0x00,0x00,0x00,0x02,0x00,0x00};

    // ---- PLAY THE TALKER (2026-08-13) -------------------------------
    //! The bind ladder is the protocol processor's now, and it is a REAL
    //! ladder: KL_pp_acmp_listener answers the CONNECT_RX_COMMAND, then
    //! launches a CONNECT_TX_COMMAND (Milan PROBE_TX) at the named talker
    //! and takes the BOUND stream_id from the ANSWER - Milan v1.2
    //! 5.5.3.5.18 step 4. The deleted listener recorded the command's own
    //! sid at bind time, so this bench never had to answer; against the
    //! processor a bench that answers nothing leaves acmp_bound_sid_o at
    //! ZERO and entry 0's alias matches nothing. The probe names its sink
    //! in listener_unique_id and its sequence_id is what the listener
    //! matches the response on (5.5.3.5.18 step 1), so both are harvested
    //! off the egress by acmp_sniff() rather than guessed.
    void answer_probe(int luid, const uint8_t* sid,
                      const uint8_t* dmac, const uint8_t* teid,
                      uint16_t tuid) {
        uint8_t f[72]; memset(f, 0, sizeof f);
        const uint8_t mc[6] = {
            0x91,0xE0,0xF0,0x01,0x00,0x00};
        memcpy(f, mc, 6);
        memcpy(f+6, teid+0, 6);                     // any unicast SA
        f[12]=0x22; f[13]=0xF0; f[14]=0xFC; f[15]=0x01;  // CONNECT_TX_RESPONSE
        f[16]=0x00; f[17]=44;                        // status SUCCESS, cdl
        memcpy(f+18, sid, 8);                        // @4  stream_id
        for (int i = 26; i < 34; i++) f[i] = static_cast<uint8_t>(i);  // @12 controller
        memcpy(f+34, teid, 8);                       // @20 talker
        const uint8_t us[8] = {
            0x02,0x00,0x00,0xFF,0xFE,0x00,0x00,0x01};
        memcpy(f+42, us, 8);                         // @28 listener = us
        f[50]=static_cast<uint8_t>(tuid >> 8); f[51]=static_cast<uint8_t>(tuid);   // @36
        f[52]=static_cast<uint8_t>(luid >> 8); f[53]=static_cast<uint8_t>(luid);   // @38
        memcpy(f+54, dmac, 6);                       // @40 stream_dest_mac
        f[62]=static_cast<uint8_t>(probe_seq_by_luid[luid] >> 8);     // @48 echo
        f[63]=static_cast<uint8_t>(probe_seq_by_luid[luid] & 0xFF);
        inject(f, 70, 400);
    }

    // bind listener_unique_id 0 over ACMP with an explicit stream_id -
    // the entry-0 alias, exactly how the bench listener comes up
    void bind_listener_zero_over_acmp_with_an_explicit_sid() {
        uint8_t f[72]; memset(f, 0, sizeof f);
        const uint8_t mc[6] = {
            0x91,0xE0,0xF0,0x01,0x00,0x00};
        memcpy(f, mc, 6);
        const uint8_t csrc[6] = {
            0x68,0x05,0xCA,0x95,0xB2,0xD1};
        memcpy(f+6, csrc, 6);
        f[12]=0x22; f[13]=0xF0; f[14]=0xFC; f[15]=0x06;   // CONNECT_RX_COMMAND
        f[16]=0x00; f[17]=44;
        memcpy(f+18, sid0, 8);                            // explicit sid
        for (int i = 26; i < 34; i++) f[i] = static_cast<uint8_t>(i);
        const uint8_t tk[8] = {
            0x02,0x00,0x00,0x00,0x00,0x02,0x00,0x00};
        memcpy(f+34, tk, 8);
        const uint8_t us[8] = {
            0x02,0x00,0x00,0xFF,0xFE,0x00,0x00,0x01};
        memcpy(f+42, us, 8);
        f[50]=0x00; f[51]=0x00;                           // talker_unique_id
        f[52]=0x00; f[53]=0x00;                           // listener_unique_id 0
        const uint8_t dm[6] = {
            0x91,0xE0,0xF0,0x00,0x2A,0x02};
        memcpy(f+54, dm, 6);
        f[62]=0x77; f[63]=0x22;
        //! drain LONG here: the listener answers the CONNECT_RX first and
        //! only then launches its PROBE_TX, so a 400-cycle window closes
        //! before the probe reaches the sniffer and answer_probe() would
        //! echo a stale sequence_id.
        inject(f, 70, 3000);
        const uint8_t tk0[8] = {
            0x02,0x00,0x00,0x00,0x00,0x02,0x00,0x00};
        const uint8_t dm0[6] = {
            0x91,0xE0,0xF0,0x00,0x2A,0x02};
        ck("TRAP-1 bind: the listener launched its PROBE_TX",
           probe_seen_luid[0] ? 1 : 0, 1);
        answer_probe(0, sid0, dm0, tk0, 0);
    }

    //! ...and the verdict that bind owes: the frame reaches the parser and
    //! the alias claims it. Returns the armed count the live alias leaves.
    unsigned long grade_the_bound_alias_verdict(unsigned long armed_pre) {
        unsigned long m0 = aprb_matched(), p0 = aprb_parsed();
        inject(mkaaf(sid0, 0x11, 2, 0xC0), 120);
        // THE REGRESSION GUARD: the listener is bound, both ends agree on the
        // sid, the frame reaches the parser - and the verdict is now OURS.
        // Before the fix this read MATCHED-static because entry 0 had stopped
        // being the ACMP alias hundreds of cycles earlier, when a route-flags
        // CTRL write landed on it.
        ck("TRAP-1 bound: PARSED climbs",  aprb_parsed()  - p0, 1);
        ck("TRAP-1 bound: MATCHED climbs (alias intact)", aprb_matched() - m0, 1);
        ck("TRAP-1 bound: INFO match flag set",
           (axi_read(A_APRB_INFO) >> 8) & 1, 1);
        ck("TRAP-1 bound: INFO index 0",
           (axi_read(A_APRB_INFO) >> 12) & 0xF, 0);
        // binding listener 0 ENABLES the alias entry, so the armed count rises
        // by exactly one - the alias is a live table entry again, not a ghost
        ck("TRAP-1 bound: the ACMP alias counts as one armed entry",
           aprb_armed() - armed_pre, 1);
        return aprb_armed();
    }

    // ---- Milan 5.3.8.7: a STOPPED Stream Input DISCARDS ------------
    // "A PAAD-AE having a started Stream Input shall process the
    // incoming stream data ... A PAAD-AE having a stopped Stream Input
    // shall DISCARD the Stream AVTPDUs it receives." Both halves are
    // shalls. This is the END-TO-END grade of issue #78: the command
    // arrives over the wire as AECP, and the verdict is read off the
    // stream classifier, not off a register the same command wrote.
    //
    // PARSED vs MATCHED is the whole point. A stopped sink must still
    // SEE the frame (it is still bound, its reservation stands) and must
    // not CLASSIFY it - which is exactly "discard", and is why the check
    // is a pair rather than "nothing happened".
    void prove_a_stopped_stream_input_discards() {
        //! the stimulus carries STREAM_INPUT 0's current format (#765)
        const uint8_t ch0 = rx_chans(0);
        std::vector<uint8_t> ti4(4, 0);
        ti4[1] = 0x05;                       // STREAM_INPUT
        ti4[2] = 0x00; ti4[3] = 0x00;        // index 0
        // Milan Table 5.9 bit 28 STREAMING_WAIT = 0x00000008: "0 if the
        // Stream Input is bound and started, 1 if the Stream Input is
        // bound and stopped". The flags are the big-endian dword at
        // r[42..45], so the bit lands in r[45]. This is the REPORTING
        // half of 5.3.8.7 and it used to be a hardcoded 0.
        axi_write(A_STRM_SEL, 0x000);
        snap_and_wait();
        const long frx_before = axi_read(A_SW_CNT0 + 9*4);

        std::vector<uint8_t> gsi = {0x00, 0x05, 0x00, 0x00};
        std::vector<uint8_t> g = aecp_xact(0x000F, 0x9100, gsi);
        ck("5.3.8.7 GET_STREAM_INFO answers before the stop",
           aecp_status(g), 0);
        ck("5.3.8.7 started: STREAMING_WAIT reads 0",
           static_cast<long>(g.size() > 45 && (g[45] & 0x08) == 0), 1);

        const std::vector<uint8_t> rs =
            aecp_xact(0x0023, 0x9101, ti4);  // STOP_STREAMING
        ck("5.3.8.7 STOP_STREAMING answered SUCCESS", aecp_status(rs), 0);

        g = aecp_xact(0x000F, 0x9103, gsi);
        ck("5.3.8.7 stopped: STREAMING_WAIT reads 1",
           static_cast<long>(g.size() > 45 && (g[45] & 0x08) != 0), 1);
        ck("5.3.8.7 stopped: ...and BOUND still reads 1 - the clause "
           "stops the data, it does not unbind the sink",
           static_cast<long>(g.size() > 42 && (g[42] & 0x04) != 0), 1);

        unsigned long ms = aprb_matched(), ps = aprb_parsed();
        long pc = axi_read(A_PCMRX_CNT);
        inject(mkaaf(sid0, 0x21, ch0, 0xC0), aaf_bytes(ch0));
        ck("5.3.8.7 stopped: the frame still REACHES the parser",
           aprb_parsed() - ps, 1);
        // ...and it must still be CLASSIFIED. The clause says a stopped
        // input "shall discard the Stream AVTPDUs it RECEIVES", and
        // Table 5.6 defines FRAMES_RX and friends on frames received on
        // this Stream Input - so the sink goes on matching and counting.
        // Discarding by evicting the classification entry instead would
        // also forge a not-bound->bound edge on the next START, and
        // Table 5.6 makes that edge the counter-RESET event.
        ck("5.3.8.7 stopped: ...and is STILL matched (it is still bound)",
           aprb_matched() - ms, 1);
        // the discard itself: nothing reaches the depacketizer
        ck("5.3.8.7 stopped: ...but the media path got NOTHING",
           axi_read(A_PCMRX_CNT) - pc, 0);

        // ...and START_STREAMING puts it back, so the check above is a
        // property of the state and not of a sink that simply died
        const std::vector<uint8_t> rt =
            aecp_xact(0x0022, 0x9102, ti4);  // START_STREAMING
        ck("5.3.8.7 START_STREAMING answered SUCCESS", aecp_status(rt), 0);
        ms = aprb_matched(); ps = aprb_parsed(); pc = axi_read(A_PCMRX_CNT);
        inject(mkaaf(sid0, 0x22, ch0, 0xC0), aaf_bytes(ch0));
        ck("5.3.8.7 restarted: PARSED climbs", aprb_parsed() - ps, 1);
        ck("5.3.8.7 restarted: MATCHED climbs again", aprb_matched() - ms, 1);
        ck("5.3.8.7 restarted: ...and the media path receives again",
           axi_read(A_PCMRX_CNT) - pc, 1);
        g = aecp_xact(0x000F, 0x9104, gsi);
        ck("5.3.8.7 restarted: STREAMING_WAIT reads 0 again",
           static_cast<long>(g.size() > 45 && (g[45] & 0x08) == 0), 1);

        // Milan Table 5.6: the counters reset "each time the Stream
        // Input changes its state from NOT BOUND to BOUND". A stop/start
        // pair is not that, and the sink above never unbound - so its
        // history has to survive the round trip. The first cut of this
        // change gated the CLASSIFICATION table instead, which made
        // KL_stream_table emit a bind_fall/bind_rise pair and wiped all
        // ten counters (plus a spurious MEDIA_UNLOCKED) on a binding
        // that never moved. This row is what would have caught it.
        axi_write(A_STRM_SEL, 0x000);
        snap_and_wait();
        const long frx_after = axi_read(A_SW_CNT0 + 9*4);
        ck("5.3.8.7 Table 5.6: FRAMES_RX SURVIVED the stop/start pair",
           static_cast<long>(frx_after >= frx_before), 1);
        ck("5.3.8.7 Table 5.6: ...and counted the frame arriving while "
           "STOPPED (the clause says a stopped input RECEIVES)",
           static_cast<long>(frx_after > frx_before), 1);
    }

    // ---- [762-DP] a stopped AAF Stream Input counts no STREAM_INTERRUPTED ----
    //! Milan v1.2 5.3.8.7 and 5.4.2.20: a stopped Stream Input discards its
    //! AVTPDUs, so it has no playback to interrupt, and Table 5.6 (5.3.8.10)
    //! counts STREAM_INTERRUPTED for neither its sequence gap nor its silence
    //! (#762). tb/verilator/avtp_rxmon grades that law in the engine; this is
    //! the grade of its one datapath input, the bound-and-stopped vector this
    //! module hands KL_avtp_rx_monitor_ctx's stopped_i, read at the entity's
    //! GET_COUNTERS face with STOP and START arriving over the wire:
    //!   1 started, locked and settled: the baseline
    //!   2 STOP, then a gap of two lost PDUs: SEQ_NUM_MISMATCH moves (the case
    //!     is live) and STREAM_INTERRUPTED does not
    //!   3 still stopped, the 100 ms silence expires: MEDIA_UNLOCKED moves and
    //!     STREAM_INTERRUPTED does not
    //!   4 START, relock past the 8-PDU settle window, then the same gap:
    //!     STREAM_INTERRUPTED counts it once
    //! A stopped_i tied to '0 or fed another sink's level fails 2 and 3; one
    //! fed the bound level fails 4.
    std::vector<uint8_t> sin0_ctrs(uint16_t sq) {
        const std::vector<uint8_t> key = {0x00, 0x05, 0x00, 0x00};
        return aecp_xact(0x0029, sq, key);
    }

    void prove_a_stopped_stream_input_counts_no_interruption() {
        printf("-- [762-DP] a stopped AAF Stream Input counts no STREAM_INTERRUPTED --\n");
        const std::vector<uint8_t> ti4 = {0x00, 0x05, 0x00, 0x00};
        //! the stimulus carries STREAM_INPUT 0's current format (#765)
        const uint8_t ch0 = rx_chans(0);
        printf("   STREAM_INPUT 0's current format: %u channels\n",
               static_cast<unsigned>(ch0));
        // one PDU per 256-cycle counter interval, so each interval flag
        // (SEQ_NUM_MISMATCH) commits before the next PDU
        auto pdu = [this, ch0](uint8_t seq) {
            inject(mkaaf(sid0, seq, ch0, 0xC0), std::max(400, aaf_bytes(ch0)));
        };
        // the discard section's last PDU was 0x22: carry on in order
        for (uint8_t s = 0x23; s <= 0x2B; s++) pdu(s);
        const std::vector<uint8_t> r1 = sin0_ctrs(0x9130);
        ck("[762-DP] 1 started: GET_COUNTERS(STREAM_INPUT,0) answers SUCCESS",
           aecp_status(r1), 0);
        ck("[762-DP] 1 started: ...and the input reads locked",
           dut->rootp->milan_datapath__DOT__avtp_rx_monitor__DOT__locked_sh_r & 1u, 1);

        ck("[762-DP] 2 STOP_STREAMING answered SUCCESS",
           aecp_status(aecp_xact(0x0023, 0x9131, ti4)), 0);
        pdu(0x2E);                               // 0x2C expected: two lost
        const std::vector<uint8_t> r2 = sin0_ctrs(0x9132);
        ck("[762-DP] 2 stopped gap: SEQ_NUM_MISMATCH +1 (the gap was seen)",
           ctr_word(r2, 3) - ctr_word(r1, 3), 1);
        ck("[762-DP] 2 stopped gap: STREAM_INTERRUPTED +0",
           ctr_word(r2, 2) - ctr_word(r1, 2), 0);

        //! The silence is the monitor's own 1 ms-tick watchdog reaching 100.
        //! Run whole it is 10,000,000 cycles of this 100 MHz fabric on every
        //! leg, so the watchdog is advanced through the engine's hierarchy
        //! to 3 ms short of its limit and the last ticks run for real, as the
        //! [CTRS-CRF] silence does: only idle time is skipped.
        static constexpr uint8_t kAafUnlockMs = 100;          // UNLOCK_MS_C
        static constexpr uint32_t kFabricMsCyc = 100000;      // MILAN_CLK_FREQ_HZ / 1000
        auto& sil_ms = dut->rootp->milan_datapath__DOT__avtp_rx_monitor__DOT__sil_ms_r[0];
        ck("[762-DP] 3 the skip only shortens the silence (the watchdog was below it)",
           static_cast<long>(sil_ms < kAafUnlockMs - 3), 1);
        sil_ms = kAafUnlockMs - 3;
        for (uint32_t c = 0; c < 4 * kFabricMsCyc; c++) step();
        ck("[762-DP] 3 the stopped input's silence unlocked it",
           dut->rootp->milan_datapath__DOT__avtp_rx_monitor__DOT__locked_sh_r & 1u, 0);
        const std::vector<uint8_t> r3 = sin0_ctrs(0x9133);
        ck("[762-DP] 3 stopped silence: MEDIA_UNLOCKED +1 (the silence was seen)",
           ctr_word(r3, 1) - ctr_word(r2, 1), 1);
        ck("[762-DP] 3 stopped silence: STREAM_INTERRUPTED +0",
           ctr_word(r3, 2) - ctr_word(r2, 2), 0);

        ck("[762-DP] 4 START_STREAMING answered SUCCESS",
           aecp_status(aecp_xact(0x0022, 0x9134, ti4)), 0);
        for (uint8_t s = 0x30; s <= 0x38; s++) pdu(s);   // lock + 8 settle
        pdu(0x3B);                               // 0x39 expected: two lost
        const std::vector<uint8_t> r4 = sin0_ctrs(0x9135);
        ck("[762-DP] 4 started again: MEDIA_LOCKED +1 (relocked)",
           ctr_word(r4, 0) - ctr_word(r3, 0), 1);
        ck("[762-DP] 4 started gap: SEQ_NUM_MISMATCH +1",
           ctr_word(r4, 3) - ctr_word(r3, 3), 1);
        ck("[762-DP] 4 started gap: STREAM_INTERRUPTED +1",
           ctr_word(r4, 2) - ctr_word(r3, 2), 1);
    }

    // ---- Milan 5.3.8.7 on the CRF Media Clock Input (issue #97) ----
    // The CRF sink has no classification-table entry (KL_crf_rx keys on
    // subtype off the parser), so the stopped predicate rides its own
    // port into the engine. The split under test: a stopped sink
    // OBSERVES - Table 5.16 claims all ten counters for this Stream
    // Input - and CONSUMES nothing, so it can never LOCK however many
    // valid CRF PDUs arrive. Lock is the media-facing qualifier: while
    // it is low, stopped timing data cannot reach clock recovery.
    //
    // The bind uses a DELIBERATELY DISTINCT talker_unique_id (0x00F0 vs
    // listener uid N): this is the shape that exposed the validator's
    // response-uid defect (ACMP responses keyed on talker_unique_id @36
    // instead of listener_unique_id @38 - silently consumed here, and a
    // small distinct tuid would have walked the WRONG sink's record).
    // tb/rx_validator F27 pins the law at the unit level; this block is
    // its end-to-end witness, so keep the uids distinct.
    void prove_a_stopped_crf_media_clock_input_never_locks() {
        bind_the_crf_sink_bound_and_stopped();
        settle_the_crf_bind_and_grade_the_wait_state();
        prove_a_stopped_crf_sink_observes_but_never_locks();
        prove_start_streaming_lets_the_same_cadence_lock();
        prove_the_stop_start_pair_is_not_a_bind_edge();
    }

    //! The CRF sink's own faces and wire identity: it has no
    //! classification-table entry, so every step below keys on these.
    static constexpr uint16_t A_CRF_CTRL_L = 0x738;
    static constexpr uint16_t A_CRF_SIDLO_L = 0x73C;
    static constexpr uint16_t A_CRF_SIDHI_L = 0x740;
    static constexpr uint16_t A_CRF_STATUS_L = 0x74C;
    static constexpr int CRF_LUID = kNstreamsTb;    // ACMP sink N = CRF input
    static constexpr uint8_t csid[8] = {
        0x06,0x00,0x00,0x00,0x00,0x06,0x00,0xF0};
    static constexpr uint8_t ctk[8]  = {
        0x06,0x00,0x00,0x00,0x00,0x06,0x00,0xF0};
    static constexpr uint8_t cdm[6]  = {
        0x91,0xE0,0xF0,0x00,0x2A,0x33};
    //! the descriptor key {STREAM_INPUT, CRF_LUID} every getter below names
    std::vector<uint8_t> crf_sink_key = {0x00, 0x05,
        static_cast<uint8_t>(CRF_LUID >> 8), static_cast<uint8_t>(CRF_LUID & 0xFF)};
    //! the walking timestamp/sequence cursor of the CRF PDUs it is fed
    uint64_t cts = 5000000000ULL;
    uint8_t cseq = 0;

    //! one valid CRF PDU at the bound sid, with the cursor advanced
    void send_crf() {
        send_crf_pdu(cts, cseq, 0x80, 0x01);
        cseq++; cts += 2001000ULL;
    }

    //! one CRF PDU at the bound sid: `hdr` is frame byte o+1 (sv, mr at bit
    //! 3, tu at bit 0) and `type` byte o+3 (1 is CRF_AUDIO_SAMPLE)
    void send_crf_pdu(uint64_t ts, uint8_t seq, uint8_t hdr, uint8_t type) {
        uint8_t cf[64];
        memset(cf, 0, sizeof cf);
        memcpy(cf, cdm, 6);
        const uint8_t src[6] = {
            0x02,0x00,0x00,0x00,0x00,0x02};
        memcpy(cf+6, src, 6);
        cf[12]=0x22; cf[13]=0xF0;
        cf[14]=0x04; cf[15]=hdr; cf[16]=seq; cf[17]=type;
        memcpy(cf+18, csid, 8);
        cf[28]=0xBB; cf[29]=0x80;               // pull0 | 48000
        cf[31]=0x08;                            // crf_data_length 8
        cf[32]=0x00; cf[33]=0x60;               // interval 96
        for (int i = 0; i < 8; i++)
            cf[34+i] = static_cast<uint8_t>(ts >> (8*(7-i)));
        inject(cf, 64, 400);
    }

    // BIND_RX carrying STREAMING_WAIT (0x0008): the bind itself
    // lands the sink BOUND and STOPPED (IEEE 7.4.35's premise,
    // reported per Milan Table 5.9 bit 28)
    void bind_the_crf_sink_bound_and_stopped() {
        uint8_t f[72]; memset(f, 0, sizeof f);
        const uint8_t mc[6] = {
            0x91,0xE0,0xF0,0x01,0x00,0x00};
        memcpy(f, mc, 6);
        const uint8_t csrc[6] = {
            0x68,0x05,0xCA,0x95,0xB2,0xD1};
        memcpy(f+6, csrc, 6);
        f[12]=0x22; f[13]=0xF0; f[14]=0xFC; f[15]=0x06; // CONNECT_RX
        f[16]=0x00; f[17]=44;
        memcpy(f+18, csid, 8);
        for (int i = 26; i < 34; i++) f[i] = static_cast<uint8_t>(i);
        memcpy(f+34, ctk, 8);
        const uint8_t us[8] = {
            0x02,0x00,0x00,0xFF,0xFE,0x00,0x00,0x01};
        memcpy(f+42, us, 8);
        f[50]=0x00; f[51]=0xF0;                 // talker_unique_id
        f[52]=0x00; f[53]=static_cast<uint8_t>(CRF_LUID);    // the CRF sink
        memcpy(f+54, cdm, 6);
        f[62]=0x77; f[63]=0x33;
        f[64]=0x00; f[65]=0x08;                 // STREAMING_WAIT
        inject(f, 70, 3000);
    }

    // the record is BOUND at the CONNECT_RX; its wire identity
    // (sid/dmac) latches at the A15 SETTLE that follows the probe
    // ladder - answer every probe until GET_STREAM_INFO serves a
    // nonzero stream_id, exactly as a real talker would keep
    // answering the two-probe cadence
    void settle_the_crf_bind_and_grade_the_wait_state() {
        std::vector<uint8_t> crf_sink_key = {0x00, 0x05,
            static_cast<uint8_t>(CRF_LUID >> 8), static_cast<uint8_t>(CRF_LUID & 0xFF)};
        std::vector<uint8_t> g;
        bool crf_settled = false;
        for (int tries = 0; tries < 10 && !crf_settled; tries++) {
            if (probe_seen_luid[CRF_LUID]) {
                answer_probe(CRF_LUID, csid, cdm, ctk, 0x00F0);
                probe_seen_luid[CRF_LUID] = false;
            } else {
                for (int c = 0; c < 2500; c++) step();
            }
            g = aecp_xact(0x000F, static_cast<uint16_t>(0x9120 + tries), crf_sink_key);
            crf_settled = g.size() > 61 &&
                (g[54]|g[55]|g[56]|g[57]|g[58]|g[59]|g[60]|g[61]) != 0;
        }
        ck("CRF 5.3.8.7 the tuid!=luid bind SETTLES (the validator's "
           "response-uid law end to end)", crf_settled ? 1 : 0, 1);

        g = aecp_xact(0x000F, 0x9110, crf_sink_key);
        ck("CRF 5.3.8.7 wait-bind: GET_STREAM_INFO SUCCESS",
           aecp_status(g), 0);
        ck("CRF 5.3.8.7 wait-bind: BOUND reads 1",
           static_cast<long>(g.size() > 42 && (g[42] & 0x04) != 0), 1);
        ck("CRF 5.3.8.7 wait-bind: STREAMING_WAIT reads 1",
           static_cast<long>(g.size() > 45 && (g[45] & 0x08) != 0), 1);
    }

    // valid CRF PDUs at the bound sid: OBSERVED and counted while
    // stopped - and NEVER consumed, so the sink must not lock
    void prove_a_stopped_crf_sink_observes_but_never_locks() {
        const long pdu0 = static_cast<long>(axi_read(A_CRF_STATUS_L) >> 16);
        for (int k = 0; k < 10; k++) send_crf();
        ck("CRF 5.3.8.7 stopped: FRAMES_RX advanced by 10",
           static_cast<long>(axi_read(A_CRF_STATUS_L) >> 16) - pdu0, 10);
        ck("CRF 5.3.8.7 stopped: fmt/seq stayed clean",
           static_cast<long>(axi_read(A_CRF_STATUS_L) & 0xFFFF), 0);
        ck("CRF 5.3.8.7 stopped: ten valid PDUs did NOT lock the sink",
           static_cast<long>(axi_read(A_CRF_CTRL_L) >> 31), 0);
    }

    // START_STREAMING: consumption resumes; the SAME cadence locks
    void prove_start_streaming_lets_the_same_cadence_lock() {
        std::vector<uint8_t> g;
        std::vector<uint8_t> ti = crf_sink_key;
        const std::vector<uint8_t> rs = aecp_xact(0x0022, 0x9111, ti);
        ck("CRF 5.3.8.7 START_STREAMING answered SUCCESS",
           aecp_status(rs), 0);
        g = aecp_xact(0x000F, 0x9112, crf_sink_key);
        ck("CRF 5.3.8.7 started: STREAMING_WAIT reads 0 immediately",
           static_cast<long>(g.size() > 45 && (g[45] & 0x08) == 0), 1);
        for (int k = 0; k < 9; k++) send_crf();
        ck("CRF 5.3.8.7 started: the same cadence now LOCKS",
           static_cast<long>(axi_read(A_CRF_CTRL_L) >> 31), 1);
    }

    // STOP again: counters continue - stop/start is not a bind
    // edge and resets nothing (Table 5.6's reset is bound-only)
    void prove_the_stop_start_pair_is_not_a_bind_edge() {
        std::vector<uint8_t> g;
        std::vector<uint8_t> ti = crf_sink_key;
        const long pdu1 = static_cast<long>(axi_read(A_CRF_STATUS_L) >> 16);
        const std::vector<uint8_t> rp = aecp_xact(0x0023, 0x9113, ti);
        ck("CRF 5.3.8.7 STOP_STREAMING answered SUCCESS",
           aecp_status(rp), 0);
        for (int k = 0; k < 3; k++) send_crf();
        ck("CRF 5.3.8.7 re-stopped: counters CONTINUED across the pair",
           static_cast<long>(axi_read(A_CRF_STATUS_L) >> 16) - pdu1, 3);
        g = aecp_xact(0x000F, 0x9114, crf_sink_key);
        ck("CRF 5.3.8.7 re-stopped: still BOUND (stop is not unbind)",
           static_cast<long>(g.size() > 42 && (g[42] & 0x04) != 0), 1);
        // leave the sink started for whatever follows
        const std::vector<uint8_t> rr = aecp_xact(0x0022, 0x9115, ti);
        ck("CRF 5.3.8.7 cleanup: START answered SUCCESS",
           aecp_status(rr), 0);
    }

    //! the big-endian 64-bit field at wire offset `o`
    static uint64_t be64_at(const std::vector<uint8_t>& f, size_t o) {
        uint64_t v = 0;
        for (int i = 0; i < 8; i++) v = (v << 8) | f[o + i];
        return v;
    }

    //! the control_data_length a response carries, or -1 if it is short
    static long cdl_of(const std::vector<uint8_t>& f) {
        return f.size() > 17 ? static_cast<long>(((f[16] & 7) << 8) | f[17])
                             : -1L;
    }

    //! the presentation-time offset a GET_STREAM_INFO response reports
    static unsigned long lat_of(const std::vector<uint8_t>& f) {
        return (f.size() > 65)
               ? (static_cast<unsigned long>(f[62]) << 24) | (static_cast<unsigned long>(f[63]) << 16)
                 | (static_cast<unsigned long>(f[64]) << 8) | f[65]
               : 0xFFFFFFFFul;
    }

    //! a SET_STREAM_FORMAT payload naming {descriptor, index, format}
    static std::vector<uint8_t> sf_pl(uint16_t ty, uint16_t ix, uint64_t fmt) {
        std::vector<uint8_t> p(12, 0);
        p[0] = static_cast<uint8_t>(ty >> 8); p[1] = static_cast<uint8_t>(ty);
        p[2] = static_cast<uint8_t>(ix >> 8); p[3] = static_cast<uint8_t>(ix);
        for (int i = 0; i < 8; i++)
            p[4 + i] = static_cast<uint8_t>(fmt >> (8 * (7 - i)));
        return p;
    }

    static std::vector<uint8_t> si_pl(uint16_t ty, uint16_t ix, uint32_t fl,
                                      uint32_t lat) {
        // 1722.1-2021 Figure 7-40: the complete 84-byte payload
        // (cdl 96) - Milan v1.2 refuses the 2013 60-byte shape
        std::vector<uint8_t> p(84, 0);
        p[0] = static_cast<uint8_t>(ty >> 8); p[1] = static_cast<uint8_t>(ty);
        p[2] = static_cast<uint8_t>(ix >> 8); p[3] = static_cast<uint8_t>(ix);
        for (int i = 0; i < 4; i++)
            p[4 + i] = static_cast<uint8_t>(fl >> (8 * (3 - i)));
        for (int i = 0; i < 4; i++)
            p[24 + i] = static_cast<uint8_t>(lat >> (8 * (3 - i)));
        return p;
    }

    //! the four-byte {descriptor_type, descriptor_index} key a getter takes
    static std::vector<uint8_t> desc_key(uint16_t ty, uint16_t ix) {
        std::vector<uint8_t> p(4, 0);
        p[0] = static_cast<uint8_t>(ty >> 8); p[1] = static_cast<uint8_t>(ty);
        p[2] = static_cast<uint8_t>(ix >> 8); p[3] = static_cast<uint8_t>(ix);
        return p;
    }

    //! the AECP sequence_id cursor the stream-setter steps below walk
    uint16_t setter_sq = 0x9200;

    // ==== issue #67: the stream setters, END TO END through the REAL
    // integrator - the verdict face (supported family + the mapping
    // sweep over the live AEM dynamic-map store), the settings fold
    // GET_STREAM_FORMAT / GET_STREAM_INFO read, and the CRF rows'
    // own family. Every refusal is graded against the value it must
    // not have moved.
    void grade_the_stream_setters_end_to_end() {
        const uint16_t hi_in = kNstreamsTb - 1;
        // the idle input the success arm needs, ASSERTED not assumed
        std::vector<uint8_t> g2 =
            aecp_xact(0x000F, setter_sq++, desc_key(0x0005, hi_in));
        ck("#67 pre: the high Stream Input is NOT bound",
           static_cast<long>(g2.size() > 42 && (g2[42] & 0x04) == 0), 1);
        std::vector<uint8_t> r2 = aecp_xact(0x0009, setter_sq++,
                                            desc_key(0x0005, hi_in));
        ck("#67 GET_STREAM_FORMAT SUCCESS at cdl 24",
           static_cast<long>(aecp_status(r2) == 0 && cdl_of(r2) == 24), 1);
        const uint64_t fmt_base = be64_at(r2, 42);
        const uint64_t fmt_2ch =
            (fmt_base & ~(0x3FFull << 22)) | (2ull << 22);
        // #658: the high input powers up mapped (stream channel c on its own
        // port's cluster c), and a 2ch or 1ch format would orphan its
        // channels 2..3 (Milan 5.4.2.7). The setters below grade the format
        // faces on an unmapped stream, and the probe below maps SPI 0's
        // cluster 0, so both power-on mappings are removed first and put back
        // at the end. #584: on the 8x8 each port owns one cluster, so each
        // power-on map is one mapping.
        const unsigned hi_n = static_cast<unsigned>(
            std::min(static_cast<long>((fmt_base >> 22) & 0x3FF),
                     port_clusters(0x000E, hi_in)));
        ck("#67 pre: the high input's power-on mappings are removed (#658)",
           identity_edit(0x002D, 0x000E, hi_in, hi_in, 0, hi_n - 1), 0);
        ck("#67 pre: SPI 0's cluster 0 is freed for the probe mapping",
           identity_edit(0x002D, 0x000E, 0, 0, 0, 0), 0);
        // the leg's DECLARED channel count: the 4x4 legs declare a 4ch
        // base, the 8x8 leg 8ch - reading the format octet at [47:38]
        // instead of channels at [31:22] returns 8 on EVERY leg, so
        // this compare is what makes the decode coordinate falsifiable
        ck("#67 the generated base declares the leg's channel count",
           static_cast<unsigned long>((fmt_base >> 22) & 0x3FF),
           (kNstreamsTb == 8) ? 8ul : 4ul);
        r2 = aecp_xact(0x0008, setter_sq++, sf_pl(0x0005, hi_in, fmt_2ch));
        ck("#67 SET_STREAM_FORMAT to the 2ch family member SUCCEEDS",
           aecp_status(r2), 0);
        ck("#67 ...echoing the format now in force",
           static_cast<long>(r2.size() >= 50 && be64_at(r2, 42) == fmt_2ch), 1);
        r2 = aecp_xact(0x0009, setter_sq++, desc_key(0x0005, hi_in));
        ck("#67 GET_STREAM_FORMAT serves the SETTING through the fold",
           static_cast<long>(be64_at(r2, 42) == fmt_2ch), 1);

        r2 = aecp_xact(0x0008, setter_sq++,
                       sf_pl(0x0005, hi_in, 0x0305022000806000ull));
        ck("#67 an off-family base is BAD_ARGUMENTS", aecp_status(r2), 7);
        ck("#67 ...carrying the CURRENT format, not the refused one",
           static_cast<long>(be64_at(r2, 42) == fmt_2ch), 1);
        prove_a_mapping_survives_only_a_format_that_carries_it(
            hi_in, fmt_base, fmt_2ch);
        prove_a_bound_input_refuses_stream_is_running(fmt_2ch);
        prove_the_crf_output_row_admits_only_the_crf_family(fmt_base);
        prove_the_divergent_rows_serve_their_own_base();
        grade_all_output_offset_rows();
        grade_set_stream_info_presentation_offset();
        ck("#67 cleanup: SPI 0's power-on cluster 0 mapping is back",
           identity_edit(0x002C, 0x000E, 0, 0, 0, 0), 0);
        ck("#67 cleanup: the high input's power-on mappings are back",
           identity_edit(0x002C, 0x000E, hi_in, hi_in, 0, hi_n - 1), 0);
    }

    // the Milan 5.4.2.7 mapping-survival SHALL, against a REAL
    // dynamic mapping through ADD_AUDIO_MAPPINGS and the rolling
    // sweep that feeds the verdict. stream_channel 2 is used
    // because the record-validation bound is the GENERATED wire
    // shape (ADP_DMAP_IN_SCH_C - 4 on the arty legs), not the
    // declared 8ch base; channel 2 is addable on every nxn leg and
    // a ONE-channel family member orphans it on every leg.
    void prove_a_mapping_survives_only_a_format_that_carries_it(
            uint16_t hi_in, uint64_t fmt_base, uint64_t fmt_2ch) {
        std::vector<uint8_t> r2;
        const uint64_t fmt_1ch =
            (fmt_base & ~(0x3FFull << 22)) | (1ull << 22);
        std::vector<uint8_t> ap(16, 0);
        ap[0] = 0x00; ap[1] = 0x0E;          // STREAM_PORT_INPUT 0
        ap[5] = 0x01;                        // one mapping
        ap[8] = static_cast<uint8_t>(hi_in >> 8); ap[9] = static_cast<uint8_t>(hi_in);
        ap[10] = 0x00; ap[11] = 0x02;        // stream_channel 2
        r2 = aecp_xact(0x0008, setter_sq++, sf_pl(0x0005, hi_in, fmt_base));
        ck("#67 baseline: the base format is in force",
           aecp_status(r2), 0);
        std::vector<uint8_t> ra = aecp_xact(0x002C, setter_sq++, ap);
        // #584: SPI 0 owns a cluster on every leg now, the 8x8's included
        ck("#67 ADD_AUDIO_MAPPINGS(channel 2 of the high input) "
           "SUCCEEDS", aecp_status(ra), 0);
        for (int i = 0; i < 200; i++) step();   // a sweep refresh
        r2 = aecp_xact(0x0008, setter_sq++, sf_pl(0x0005, hi_in, fmt_1ch));
        ck("#67 a 1ch format that orphans channel 2 is "
           "BAD_ARGUMENTS", aecp_status(r2), 7);
        r2 = aecp_xact(0x0008, setter_sq++, sf_pl(0x0005, hi_in, fmt_2ch));
        ck("#67 2ch still orphans channel 2 (needs 3)",
           aecp_status(r2), 7);
        r2 = aecp_xact(0x0008, setter_sq++, sf_pl(0x0005, hi_in, fmt_base));
        ck("#67 the 8ch base still satisfies the mapping",
           aecp_status(r2), 0);
        ra = aecp_xact(0x002D, setter_sq++, ap);
        ck("#67 REMOVE_AUDIO_MAPPINGS SUCCEEDS", aecp_status(ra), 0);
        for (int i = 0; i < 200; i++) step();
        r2 = aecp_xact(0x0008, setter_sq++, sf_pl(0x0005, hi_in, fmt_1ch));
        ck("#67 ...and the 1ch format is accepted once the mapping "
           "is gone", aecp_status(r2), 0);
        // the OTHER order of the same invariant: with the current
        // format at 1ch, an ADD referencing channel 2 must refuse
        // even though the wire shape could carry it - IEEE 7.4.45.2
        // bounds the record by the format currently set
        ra = aecp_xact(0x002C, setter_sq++, ap);
        ck("#67 ADD of channel 2 refuses under the 1ch setting",
           aecp_status(ra), 7);
        r2 = aecp_xact(0x0008, setter_sq++, sf_pl(0x0005, hi_in, fmt_base));
        ck("#67 restore: the base format is back", aecp_status(r2), 0);
        ra = aecp_xact(0x002C, setter_sq++, ap);
        ck("#67 ...and the same ADD succeeds under the base again",
           aecp_status(ra), 0);
        ra = aecp_xact(0x002D, setter_sq++, ap);
        ck("#67 cleanup: the probe mapping is removed",
           aecp_status(ra), 0);
    }

    // a BOUND input refuses STREAM_IS_RUNNING (sink 0 is bound here)
    void prove_a_bound_input_refuses_stream_is_running(uint64_t fmt_2ch) {
        std::vector<uint8_t> g2;
        std::vector<uint8_t> r2;
        g2 = aecp_xact(0x000F, setter_sq++, desc_key(0x0005, 0));
        ck("#67 pre: Stream Input 0 IS bound",
           static_cast<long>(g2.size() > 42 && (g2[42] & 0x04) != 0), 1);
        r2 = aecp_xact(0x0008, setter_sq++, sf_pl(0x0005, 0, fmt_2ch));
        ck("#67 a bound Stream Input refuses STREAM_IS_RUNNING",
           aecp_status(r2), 12);
    }

    // the CRF OUTPUT row admits exactly the advertised CRF format
    void prove_the_crf_output_row_admits_only_the_crf_family(uint64_t fmt_base) {
        std::vector<uint8_t> r2;
        r2 = aecp_xact(0x0009, setter_sq++, desc_key(0x0006, kNstreamsTb));
        const uint64_t crf_fmt = be64_at(r2, 42);
        ck("#67 the CRF output's current format is the CRF family",
           static_cast<unsigned long>(crf_fmt >> 56), 0x04);
        r2 = aecp_xact(0x0008, setter_sq++,
                       sf_pl(0x0006, kNstreamsTb, fmt_base));
        ck("#67 an AAF base on the CRF output is BAD_ARGUMENTS",
           aecp_status(r2), 7);
        ck("#67 ...carrying the CRF format as current",
           static_cast<long>(be64_at(r2, 42) == crf_fmt), 1);
        r2 = aecp_xact(0x0008, setter_sq++,
                       sf_pl(0x0006, kNstreamsTb, crf_fmt));
        ck("#67 the advertised CRF format itself is accepted",
           aecp_status(r2), 0);
    }

    //! On the divergent shape only: a per-row verdict base and reset GET,
    //! which a row-0 lookup would answer identically on every other shape.
    void prove_the_divergent_rows_serve_their_own_base() {
        #ifdef DIVERGENT_TB
        // ==== the DIVERGENT shape only: input row 1 declares the
        // 96 kHz base while row 0 keeps 48 kHz, SAME channel count -
        // the one elaboration that can tell a per-row verdict base and
        // reset GET from a row-0 lookup. The generated expectations
        // come from the header the leg elaborates, not from this file.
        std::vector<uint8_t> g2;
        std::vector<uint8_t> r2;
        g2 = aecp_xact(0x000F, setter_sq++, desc_key(0x0005, 1));
        ck("#67dv pre: input row 1 is NOT bound",
           static_cast<long>(g2.size() > 42 && (g2[42] & 0x04) == 0), 1);
        r2 = aecp_xact(0x0009, setter_sq++, desc_key(0x0005, 1));
        ck("#67dv row 1's reset GET serves ITS OWN declared base",
           static_cast<long>(be64_at(r2, 42) == static_cast<uint64_t>(DV_ROW1_FMT)), 1);
        ck("#67dv ...which differs from row 0's (the discriminator)",
           static_cast<long>(static_cast<uint64_t>(DV_ROW1_FMT) != static_cast<uint64_t>(DV_ROW0_FMT)), 1);
        r2 = aecp_xact(0x0009, setter_sq++, desc_key(0x0005, 0));
        ck("#67dv row 0's reset GET serves row 0's base",
           static_cast<long>(be64_at(r2, 42) == static_cast<uint64_t>(DV_ROW0_FMT)), 1);
        // #658: row 1 powers up mapped on its own port's clusters, and a
        // 2ch member would orphan its channels 2..3 (Milan 5.4.2.7). The
        // family arm is graded on an unmapped stream, so its power-on
        // mappings are removed first and put back after the restore below.
        const unsigned dv_n = static_cast<unsigned>(
            std::min(static_cast<long>((static_cast<uint64_t>(DV_ROW1_FMT) >> 22) & 0x3FF),
                     port_clusters(0x000E, 1)));
        ck("#67dv pre: row 1's power-on mappings are removed (#658)",
           identity_edit(0x002D, 0x000E, 1, 1, 0, dv_n - 1), 0);
        // row 1 accepts its OWN family's 2ch member...
        const uint64_t dv_2ch =
            (static_cast<uint64_t>(DV_ROW1_FMT) & ~(0x3FFull << 22)) | (2ull << 22);
        r2 = aecp_xact(0x0008, setter_sq++, sf_pl(0x0005, 1, dv_2ch));
        ck("#67dv row 1 accepts its own 96 kHz family member",
           aecp_status(r2), 0);
        // ...and REFUSES row 0's base: a verdict reading row 0
        // would accept this and nothing else would notice
        r2 = aecp_xact(0x0008, setter_sq++,
                       sf_pl(0x0005, 1, static_cast<uint64_t>(DV_ROW0_FMT)));
        ck("#67dv row 1 REFUSES the row-0-only base",
           aecp_status(r2), 7);
        ck("#67dv ...and the refusal carries row 1's CURRENT format",
           static_cast<long>(be64_at(r2, 42) == dv_2ch), 1);
        r2 = aecp_xact(0x0008, setter_sq++,
                       sf_pl(0x0005, 1, static_cast<uint64_t>(DV_ROW1_FMT)));
        ck("#67dv restore: row 1's declared base is accepted back",
           aecp_status(r2), 0);
        ck("#67dv cleanup: row 1's power-on mappings are back",
           identity_edit(0x002C, 0x000E, 1, 1, 0, dv_n - 1), 0);
        #endif
    }

    //! #773: n media clock periods at 48 kHz, ns, rounded up, as each output
    //! adds them
    static uint64_t periods_ns(long n) { return static_cast<uint64_t>((n * 1000000000L + 47999) / 48000); }

    //! #773: the whole media clock periods an output added beside its offset
    //! to put `base` (its stamp less the offset) on a domain event seen, an AAF
    //! talker's 6 to 12, the CRF output's 0 to 6; -1 when none does
    static long periods_on_grid(uint64_t base, bool crf, const std::set<uint32_t>& dom_lo,
                                const std::set<uint64_t>& dom_64) {
        for (long n = crf ? 0 : 6; n <= 12; ++n) {
            const uint64_t at = base - periods_ns(n);
            if (crf ? dom_64.count(at) != 0 : dom_lo.count(static_cast<uint32_t>(at)) != 0) return n;
        }
        return -1;
    }

    //! #773: the periods each output was found to add, one count per output
    void report_output_periods(const std::vector<std::set<long>>& periods) {
        for (size_t index = 0; index < periods.size(); ++index) {
            const bool crf = index + 1 == periods.size();
            std::string found;
            for (const long n : periods[index]) found += (found.empty() ? "" : ",") + std::to_string(n);
            printf("  #773 output %zu %s adds %s media clock periods beside its offset\n", index,
                   crf ? "CRF" : "AAF", found.c_str());
            char label[120];
            snprintf(label, sizeof label, "#773 output %zu adds one whole number of periods to every stamp", index);
            ck(label, static_cast<long>(periods[index].size()), 1);
        }
    }

    // Compare transmitted fields with the PHC at egress, the cycle the PDU's
    // last beat leaves the MAC port: IEEE 1722-2016 4.3.3 Equation (1) puts the
    // hand-over at or before the timestamp less the offset, and after that less
    // TUmax, the 125 us Milan v1.2 5.3.7.6 supposes (#773; for the CRF output,
    // 10.7 Equation (14) with its TC). #632, exactly: every output stamps a
    // domain media event's instant (an AAF talker the frame it captured, the
    // CRF output every 96th) plus its offset as GET_STREAM_INFO reads it: an
    // AAF output's as set, the CRF output's as applied. #773 adds, beside the
    // offset, whole media clock periods each output derives from its own
    // capture-to-wire path: an AAF talker its PDU's six-sample span plus
    // Milan's fixed delay (0 to 125 us: 6 periods at most), the CRF output
    // Equation (14)'s TC. The leg finds the periods each output adds, which
    // this shape's clocks set, and requires one count per output. It records
    // every event's instant (dom_ns_w, a timestamp source, never an expected
    // value), the low 32 bits for an AAF stamp, all 64 for a CRF stamp.
    void grade_output_timestamps(const std::vector<uint32_t>& offsets) {
        axi_write(A_LWSRP_CTRL, 0);
        axi_write(A_MAAP_CTRL, 0);
        axi_write(A_AAF_CTRL, 0x00020003);
        axi_write(0x750, 1);  // diagnostic CRF free-run, also exercises its row
        std::set<uint32_t> dom_lo;
        std::set<uint64_t> dom_64;
        uint64_t dom_prev = 0;
        long dom_dead = 0;
        const auto note_dom = [&](bool graded) {
            const uint64_t d = dut->rootp->milan_datapath__DOT__dom_ns_w;
            if (graded && !dut->rootp->milan_datapath__DOT__dom_live_w) ++dom_dead;
            if (d == dom_prev) return;
            dom_lo.insert(static_cast<uint32_t>(d));
            dom_64.insert(d);
            dom_prev = d;
        };
        for (int c = 0; c < 400000; ++c) { step(); note_dom(false); } // drain old packet epochs
        std::vector<unsigned> seen(offsets.size(), 0);
        long exact_aaf = 0;
        long exact_crf = 0;
        long off_aaf = 0;
        long off_crf = 0;
        std::vector<std::set<long>> periods(offsets.size());
        std::vector<uint8_t> frame;
        dut->m_axis_mac_tx_tready = 1;
        for (int cycle = 0; cycle < 600000; ++cycle) {
            lo();
            if (dut->m_axis_mac_tx_tvalid && dut->m_axis_mac_tx_tready) {
                for (int lane = 0; lane < 8; ++lane)
                    if ((dut->m_axis_mac_tx_tkeep >> lane) & 1)
                        frame.push_back(static_cast<uint8_t>(dut->m_axis_mac_tx_tdata >> (8 * lane)));
                if (dut->m_axis_mac_tx_tlast) {
                    const size_t tag = frame.size() > 18 && frame[12] == 0x81 ? 4 : 0;
                    if (frame.size() >= 42 + tag && frame[12 + tag] == 0x22 && frame[13 + tag] == 0xf0) {
                        const unsigned subtype = frame[14 + tag];
                        const unsigned index = (frame[24 + tag] << 8) | frame[25 + tag];
                        if ((subtype == 2 || subtype == 4) && index < offsets.size() && seen[index] < 2) {
                            const uint32_t stamp = subtype == 2
                                ? static_cast<uint32_t>(be(frame, 26 + tag, 4))
                                : static_cast<uint32_t>(be(frame, 34 + tag, 8));
                            const uint32_t now = static_cast<uint32_t>(dut->rootp->milan_datapath__DOT__ptp_now_w);
                            const int32_t error = static_cast<int32_t>(stamp - now - offsets[index]);
                            char label[160];
                            snprintf(label, sizeof label,
                                     "#773 output %u %s at %u ns: its hand-over is at or before its timestamp less "
                                     "the offset, and after it less 125 us (IEEE 1722-2016 4.3.3 Eq. (1))", index,
                                     subtype == 2 ? "AAF" : "CRF", offsets[index]);
                            printf("  timestamp output=%u stamp=%u phc=%u offset=%u residual=%d ns\n",
                                   index, stamp, now, offsets[index], error);
                            ck(label, error >= 0 && error < 125000, 1);
                            const uint64_t base = subtype == 2
                                ? static_cast<uint32_t>(stamp - offsets[index])
                                : be(frame, 34 + tag, 8) - offsets[index];
                            const long n = periods_on_grid(base, subtype == 4, dom_lo, dom_64);
                            if (n >= 0) periods[index].insert(n);
                            if (subtype == 2) {
                                (n >= 0 ? exact_aaf : off_aaf)++;
                            } else {
                                (n >= 0 ? exact_crf : off_crf)++;
                            }
                            ++seen[index];
                        }
                    }
                    frame.clear();
                }
            }
            hi();
            note_dom(true);
            bool complete = true;
            for (unsigned count : seen) complete &= count >= 2;
            if (complete) break;
        }
        printf("  #632 exact stamps: AAF %ld on, %ld off; CRF %ld on, %ld off; %zu domain events, "
               "%ld graded cycles not live\n", exact_aaf, off_aaf, exact_crf, off_crf, dom_64.size(), dom_dead);
        ck("#632 the domain's frame grid is live while the stamps are graded", dom_dead, 0);
        ck("#632 every AAF timestamp is a domain media event's instant plus whole periods (#773) plus its offset "
           "as set, to the ns",
           static_cast<long>(off_aaf == 0 && exact_aaf >= 2 * kNstreamsTb), 1);
        ck("#632 every CRF timestamp, all 64 bits, is a domain media event's instant plus whole periods (#773) "
           "plus its offset applied",
           static_cast<long>(off_crf == 0 && exact_crf >= 2), 1);
        report_output_periods(periods);
        for (size_t index = 0; index < seen.size(); ++index) {
            char label[80];
            snprintf(label, sizeof label, "#403 output %zu produced two timestamp observations", index);
            ck(label, seen[index], 2);
        }
        axi_write(A_AAF_CTRL, 0x00020000);
        axi_write(0x750, 0);
        for (int c = 0; c < 20000; ++c) step();
    }

    void grade_all_output_offset_rows() {
        const uint32_t aaf = axi_read(A_AAF_CTRL), crf = axi_read(0x750);
        const uint32_t srp = axi_read(A_LWSRP_CTRL), maap = axi_read(A_MAAP_CTRL);
        // Earlier TCTX coverage deliberately gives source 1 unique_id 5.
        // Name its actual index for this census, then restore that fixture.
        const uint32_t selection = axi_read(A_STRM_SEL);
        axi_write(A_STRM_SEL, 0x101);
        const uint32_t source1 = axi_read(A_SW_DMAC_HI);
        axi_write(A_SW_DMAC_HI, (source1 & 0xffffu) | (1u << 16));
        axi_write(A_AAF_CTRL, 0x00020000); axi_write(0x750, 0);
        std::vector<uint32_t> expected(kNstreamsTb + 1, 2000000);
        for (unsigned index = 0; index < expected.size(); ++index) {
            auto response = aecp_xact(0x000F, setter_sq++, desc_key(0x0006, index));
            ck("#403 every factory output GET succeeds", aecp_status(response), 0);
            ck("#403 every factory output is 2 ms", lat_of(response), expected[index]);
        }
        grade_output_timestamps(expected);
        for (unsigned target = 0; target < expected.size(); ++target) {
            auto response = aecp_xact(0x000E, setter_sq++,
                                     si_pl(0x0006, target, 0x20000000u, 1000000));
            ck("#403 addressed output accepts runtime 1 ms", aecp_status(response), 0);
            expected[target] = 1000000;
            for (unsigned index = 0; index < expected.size(); ++index) {
                response = aecp_xact(0x000F, setter_sq++, desc_key(0x0006, index));
                ck("#403 runtime GET changes only its own output", lat_of(response), expected[index]);
            }
            grade_output_timestamps(expected);
            response = aecp_xact(0x000E, setter_sq++,
                                 si_pl(0x0006, target, 0x20000000u, 2000000));
            ck("#403 runtime factory value can be selected again", aecp_status(response), 0);
            expected[target] = 2000000;
        }
        // #632: an offset that is no whole number of media clock periods
        // (2,010,000 ns is 96.48 periods at 48 kHz) is stamped AS SET by an
        // AAF output (Milan v1.2 5.4.2.9) and read back so (5.4.2.10.2); the
        // CRF output alone applies it rounded up to whole periods (IEEE
        // 1722-2016 10.7 Eq. 14), 97 periods or 2,020,834 ns, and reads back
        // that value. grade_output_timestamps then requires every stamp to
        // be a domain media event's instant plus exactly these offsets.
        struct NonPeriod { unsigned target; unsigned long reads; const char* what; };
        const std::array<NonPeriod, 2> non_period = {{
            {1u, 2010000ul, "#632 GET_STREAM_INFO reads an AAF output's offset as set"},
            {static_cast<unsigned>(kNstreamsTb), 2020834ul,
             "#632 GET_STREAM_INFO reads the CRF output's offset applied, whole periods"},
        }};
        for (const NonPeriod& row : non_period) {
            auto response = aecp_xact(0x000E, setter_sq++,
                                      si_pl(0x0006, row.target, 0x20000000u, 2010000));
            ck("#632 a non-period offset is accepted", aecp_status(response), 0);
            for (int c = 0; c < 2000; ++c) step();   // the CRF row's conversion
            response = aecp_xact(0x000F, setter_sq++, desc_key(0x0006, row.target));
            ck(row.what, lat_of(response), row.reads);
            expected[row.target] = static_cast<uint32_t>(row.reads);
        }
        grade_output_timestamps(expected);
        for (unsigned target : {1u, static_cast<unsigned>(kNstreamsTb)}) {
            auto response = aecp_xact(0x000E, setter_sq++,
                                      si_pl(0x0006, target, 0x20000000u, 2000000));
            ck("#632 the factory offset is selected again", aecp_status(response), 0);
            expected[target] = 2000000;
        }
        // #773: every output at 125 us, the offset at which #773 measured the
        // AAF talker late on the bench: each output's hand-over stays inside
        // Equation (1)'s window and on its whole periods (6 for the CRF row,
        // exact, so GET_STREAM_INFO reads 125,000 on every output)
        for (unsigned target = 0; target < expected.size(); ++target) {
            auto response = aecp_xact(0x000E, setter_sq++,
                                      si_pl(0x0006, target, 0x20000000u, 125000));
            ck("#773 every output accepts a 125 us offset", aecp_status(response), 0);
            expected[target] = 125000;
        }
        for (int c = 0; c < 2000; ++c) step();   // the CRF row's conversion
        for (unsigned index = 0; index < expected.size(); ++index) {
            auto response = aecp_xact(0x000F, setter_sq++, desc_key(0x0006, index));
            ck("#773 GET_STREAM_INFO reads 125 us on every output", lat_of(response), 125000ul);
        }
        grade_output_timestamps(expected);
        for (unsigned target = 0; target < expected.size(); ++target) {
            auto response = aecp_xact(0x000E, setter_sq++,
                                      si_pl(0x0006, target, 0x20000000u, 2000000));
            ck("#773 the factory offset is selected again", aecp_status(response), 0);
            expected[target] = 2000000;
        }
        axi_write(A_STRM_SEL, 0x101); axi_write(A_SW_DMAC_HI, source1);
        axi_write(A_STRM_SEL, selection);
        axi_write(A_LWSRP_CTRL, srp); axi_write(A_MAAP_CTRL, maap);
        axi_write(A_AAF_CTRL, aaf); axi_write(0x750, crf);
    }

    // SET_STREAM_INFO(ACC_LAT): the offset the framers stamp
    void grade_set_stream_info_presentation_offset() {
        std::vector<uint8_t> g2;
        std::vector<uint8_t> r2;
        r2 = aecp_xact(0x000E, setter_sq++,
                       si_pl(0x0006, 0, 0x20000000u, 750000));
        ck("#67 SET_STREAM_INFO(ACC_LAT) SUCCESS at cdl 96",
           static_cast<long>(aecp_status(r2) == 0 && cdl_of(r2) == 96), 1);
        g2 = aecp_xact(0x000F, setter_sq++, desc_key(0x0006, 0));
        ck("#67 GET_STREAM_INFO reads the folded transit entry",
           lat_of(g2), 750000ul);
        r2 = aecp_xact(0x000E, setter_sq++,
                       si_pl(0x0005, 0, 0x20000000u, 640000));
        ck("#67 SET_STREAM_INFO on a Stream Input is NOT_SUPPORTED",
           aecp_status(r2), 11);
        r2 = aecp_xact(0x000E, setter_sq++,
                       si_pl(0x0006, 0, 0x20000008u, 640000));
        ck("#67 an extra sub-flag refuses the WHOLE command",
           aecp_status(r2), 11);
        r2 = aecp_xact(0x000E, setter_sq++,
                       si_pl(0x0006, 0, 0x20000000u, 0x80000001u));
        ck("#67 a bit-31 offset is BAD_ARGUMENTS", aecp_status(r2), 7);
        {
            // the IEEE 1722.1-2013 48-byte body (cdl 60) is accepted beside
            // the 2021 one and answered in the 2021 form (processor issue
            // #176); it carries the offset already stored, so the row below
            // still reads 750000
            std::vector<uint8_t> shortp(48, 0);
            shortp[1] = 0x06; shortp[4] = 0x20;
            for (int i = 0; i < 4; i++)
                shortp[24 + i] = static_cast<uint8_t>(750000u >> (8 * (3 - i)));
            r2 = aecp_xact(0x000E, setter_sq++, shortp);
            ck("#67 the 2013-length SET_STREAM_INFO is SUCCESS at cdl 96",
               static_cast<long>(aecp_status(r2) == 0 && cdl_of(r2) == 96), 1);
        }
        g2 = aecp_xact(0x000F, setter_sq++, desc_key(0x0006, 0));
        ck("#67 no refusal moved the stored offset", lat_of(g2),
           750000ul);
        // the CRF output's transit entry takes the same command; writing
        // the default value proves the row without moving any timing
        r2 = aecp_xact(0x000E, setter_sq++,
                       si_pl(0x0006, kNstreamsTb, 0x20000000u, 2000000));
        ck("#67 the CRF output's offset row takes SET_STREAM_INFO",
           aecp_status(r2), 0);
        g2 = aecp_xact(0x000F, setter_sq++, desc_key(0x0006, kNstreamsTb));
        ck("#67 ...and its GET reads the value the CRF talker stamps",
           lat_of(g2), 2000000ul);
    }

    //! The three window writes that used to detach the alias, each graded
    //! against the entry it must have left alone.
    void prove_the_window_writes_leave_entry_zero_alone(unsigned long armed_bound) {
        unsigned long m0 = 0;
        unsigned long p0 = 0;
        // A retired-route-bit-only CTRL write at idx 0 - the exact write that
        // used to detach the alias - must now leave it completely alone.
        axi_write(A_STRM_SEL, 0x000);                 // dir=0 idx=0
        axi_write(A_SW_CTRL, (RT_RETIRED << 1) | 1u); // retired bit, no staged sid
        ck("TRAP-1 route-only CTRL at idx0 does not arm an override",
           aprb_armed(), armed_bound);
        m0 = aprb_matched(); p0 = aprb_parsed();
        inject(mkaaf(sid0, 0x12, 2, 0xC0), 120);
        ck("TRAP-1 route-only CTRL at idx0: STILL MATCHES", aprb_matched() - m0, 1);

        // the explicit-override path still works: stage the sid FOR idx 0,
        // then commit. This is the deliberate bench override.
        axi_write(A_STRM_SEL, 0x000);
        axi_write(A_SW_SID_LO, 0x00020000);
        axi_write(A_SW_SID_HI, 0x02000000);
        axi_write(A_SW_CTRL, (RT_RETIRED << 1) | 1u);
        m0 = aprb_matched(); p0 = aprb_parsed();
        inject(mkaaf(sid0, 0x13, 2, 0xC0), 120);
        ck("TRAP-1 explicit override at idx0: MATCH", aprb_matched() - m0, 1);
        ck("TRAP-1 explicit override: INFO index 0",
           (axi_read(A_APRB_INFO) >> 12) & 0xF, 0);

        // RELEASE-TO-ALIAS: "clear this sink" - en=0 with nothing staged for
        // idx 0 - commits the zero sid, which disarms the override and hands
        // entry 0 back to the ACMP alias. Before the fix this latched
        // ovr_armed_r[0] and the alias was gone until reset.
        axi_write(A_STRM_SEL, 0x000);                 // dir=0 idx=0
        axi_write(A_SW_CTRL, 0x0);                    // en=0, route=NULL
        m0 = aprb_matched(); p0 = aprb_parsed();
        inject(mkaaf(sid0, 0x14, 2, 0xC0), 120);
        ck("TRAP-1 release-to-alias: PARSED climbs", aprb_parsed() - p0, 1);
        ck("TRAP-1 release-to-alias: alias is back, MATCHED climbs",
           aprb_matched() - m0, 1);
        ck("TRAP-1 release-to-alias: INFO match flag set",
           (axi_read(A_APRB_INFO) >> 8) & 1, 1);
    }

    // and an ACMP re-bind now lands on a live alias rather than a ghost
    void prove_an_acmp_rebind_lands_on_a_live_alias() {
        unsigned long m0 = 0;
        unsigned long p0 = 0;
        uint8_t f[72]; memset(f, 0, sizeof f);
        const uint8_t mc[6] = {
            0x91,0xE0,0xF0,0x01,0x00,0x00};
        memcpy(f, mc, 6);
        const uint8_t csrc[6] = {
            0x68,0x05,0xCA,0x95,0xB2,0xD1};
        memcpy(f+6, csrc, 6);
        f[12]=0x22; f[13]=0xF0; f[14]=0xFC; f[15]=0x06;
        f[16]=0x00; f[17]=44;
        memcpy(f+18, sid0, 8);
        for (int i = 26; i < 34; i++) f[i] = static_cast<uint8_t>(i);
        const uint8_t tk[8] = {
            0x02,0x00,0x00,0x00,0x00,0x02,0x00,0x00};
        memcpy(f+34, tk, 8);
        const uint8_t us[8] = {
            0x02,0x00,0x00,0xFF,0xFE,0x00,0x00,0x01};
        memcpy(f+42, us, 8);
        f[52]=0x00; f[53]=0x00;
        const uint8_t dm[6] = {
            0x91,0xE0,0xF0,0x00,0x2A,0x02};
        memcpy(f+54, dm, 6);
        f[62]=0x77; f[63]=0x23;
        inject(f, 70, 3000);
        const uint8_t tk0[8] = {
            0x02,0x00,0x00,0x00,0x00,0x02,0x00,0x00};
        const uint8_t dm0[6] = {
            0x91,0xE0,0xF0,0x00,0x2A,0x02};
        answer_probe(0, sid0, dm0, tk0, 0);
        m0 = aprb_matched(); p0 = aprb_parsed();
        inject(mkaaf(sid0, 0x15, 2, 0xC0), 120);
        ck("TRAP-1 ACMP re-bind still matches: PARSED climbs", aprb_parsed() - p0, 1);
        ck("TRAP-1 ACMP re-bind still matches: MATCHED climbs",
           aprb_matched() - m0, 1);
    }

    // a NEGATIVE leg, so this is not a "matches everything" tautology: an
    // unrelated stream_id must still be parsed-but-not-matched with the
    // alias live
    void prove_a_foreign_sid_is_parsed_but_not_matched() {
        unsigned long m0 = 0;
        unsigned long p0 = 0;
        const uint8_t sidZ[8] = {
            0x0A,0x0B,0x0C,0x0D,0x0E,0x0F,0x11,0x22};
        m0 = aprb_matched(); p0 = aprb_parsed();
        inject(mkaaf(sidZ, 0x16, 2, 0xC0), 120);
        ck("TRAP-1 negative: foreign sid PARSED", aprb_parsed() - p0, 1);
        ck("TRAP-1 negative: foreign sid NOT matched", aprb_matched() - m0, 0);
        ck("TRAP-1 negative: INFO match flag clear",
           (axi_read(A_APRB_INFO) >> 8) & 1, 0);
    }

    // ==================================================================
    //  DELETED 2026-08-13: lwSRP attribute rows through the 0x800 window.
    //  SUBJECT GONE. hdl/ieee8021q/srp/ is deleted in full - applicant,
    //  registrar, TA registrar, walker, ingress, context table, MRPDU
    //  serializer, timers and KL_lwsrp_bw_gate. SRP is the protocol
    //  processor's KL_srp_top now and it publishes a class-D face, not an
    //  attribute-row table: milan_datapath ties srp_ctx_gnt_w,
    //  srp_ctx_rd_sid_w, srp_ctx_rd_stat_w, lwsrp_tx_count and
    //  lwsrp_rx_pdus to zero, so the 0x800 window's SRP master and the
    //  0x85C readback are STRUCTURAL ZEROS with nothing behind them.
    //
    //  AND THE LICENCE ITSELF IS OUT OF REACH ON THIS LEG, which is the
    //  part worth stating plainly rather than burying. The processor only
    //  declares a Talker Advertise for a source that is DECLARING, and
    //  acmp_declaring_o is reachable only through a MAAP ALLOC_DA success.
    //  milan_dp elaborates KL_maap at the silicon rate (MAAP_CLK_HZ_P
    //  defaults to MILAN_CLK_FREQ_HZ = 100 MHz), so its Annex B claim walk
    //  - 3 probes x ~500 ms plus announce - is ~1.5e8 cycles away.
    //  MEASURED: still PROBING after 40,000,000 cycles, and the first MSRP
    //  and MVRP frames appear only somewhere inside that window. A leg that
    //  waited for them would add ~25 minutes per elaboration to a nine-leg
    //  suite.
    //
    //  WHERE THE COVERAGE IS NOW: tb/verilator/pp_shadow compresses BOTH
    //  the processor's millisecond and KL_maap's onto one grid, and grades
    //  the DA gate, the SUCCESS PROBE_TX answer with its stream_id and
    //  stream_dest_mac, and the MSRP/MVRP frames on the shared control
    //  lane. The processor's own repository grades the SRP state machines.
    // ==================================================================
    // ==================================================================
    //  DELETED 2026-08-13: EVERY AAF talker row declares on its own enable.
    //  SUBJECT GONE. hdl/ieee8021q/srp/ is deleted in full - applicant,
    //  registrar, TA registrar, walker, ingress, context table, MRPDU
    //  serializer, timers and KL_lwsrp_bw_gate. SRP is the protocol
    //  processor's KL_srp_top now and it publishes a class-D face, not an
    //  attribute-row table: milan_datapath ties srp_ctx_gnt_w,
    //  srp_ctx_rd_sid_w, srp_ctx_rd_stat_w, lwsrp_tx_count and
    //  lwsrp_rx_pdus to zero, so the 0x800 window's SRP master and the
    //  0x85C readback are STRUCTURAL ZEROS with nothing behind them.
    //
    //  AND THE LICENCE ITSELF IS OUT OF REACH ON THIS LEG, which is the
    //  part worth stating plainly rather than burying. The processor only
    //  declares a Talker Advertise for a source that is DECLARING, and
    //  acmp_declaring_o is reachable only through a MAAP ALLOC_DA success.
    //  milan_dp elaborates KL_maap at the silicon rate (MAAP_CLK_HZ_P
    //  defaults to MILAN_CLK_FREQ_HZ = 100 MHz), so its Annex B claim walk
    //  - 3 probes x ~500 ms plus announce - is ~1.5e8 cycles away.
    //  MEASURED: still PROBING after 40,000,000 cycles, and the first MSRP
    //  and MVRP frames appear only somewhere inside that window. A leg that
    //  waited for them would add ~25 minutes per elaboration to a nine-leg
    //  suite.
    //
    //  WHERE THE COVERAGE IS NOW: tb/verilator/pp_shadow compresses BOTH
    //  the processor's millisecond and KL_maap's onto one grid, and grades
    //  the DA gate, the SUCCESS PROBE_TX answer with its stream_id and
    //  stream_dest_mac, and the MSRP/MVRP frames on the shared control
    //  lane. The processor's own repository grades the SRP state machines.
    // ==================================================================
    // ==================================================================
    //  DELETED 2026-08-13: t21 / t21-l0 / t27 - the CONNECT_RX -> lwSRP LISTENER row chain.
    //  SUBJECT GONE. hdl/ieee8021q/srp/ is deleted in full - applicant,
    //  registrar, TA registrar, walker, ingress, context table, MRPDU
    //  serializer, timers and KL_lwsrp_bw_gate. SRP is the protocol
    //  processor's KL_srp_top now and it publishes a class-D face, not an
    //  attribute-row table: milan_datapath ties srp_ctx_gnt_w,
    //  srp_ctx_rd_sid_w, srp_ctx_rd_stat_w, lwsrp_tx_count and
    //  lwsrp_rx_pdus to zero, so the 0x800 window's SRP master and the
    //  0x85C readback are STRUCTURAL ZEROS with nothing behind them.
    //
    //  AND THE LICENCE ITSELF IS OUT OF REACH ON THIS LEG, which is the
    //  part worth stating plainly rather than burying. The processor only
    //  declares a Talker Advertise for a source that is DECLARING, and
    //  acmp_declaring_o is reachable only through a MAAP ALLOC_DA success.
    //  milan_dp elaborates KL_maap at the silicon rate (MAAP_CLK_HZ_P
    //  defaults to MILAN_CLK_FREQ_HZ = 100 MHz), so its Annex B claim walk
    //  - 3 probes x ~500 ms plus announce - is ~1.5e8 cycles away.
    //  MEASURED: still PROBING after 40,000,000 cycles, and the first MSRP
    //  and MVRP frames appear only somewhere inside that window. A leg that
    //  waited for them would add ~25 minutes per elaboration to a nine-leg
    //  suite.
    //
    //  WHERE THE COVERAGE IS NOW: tb/verilator/pp_shadow compresses BOTH
    //  the processor's millisecond and KL_maap's onto one grid, and grades
    //  the DA gate, the SUCCESS PROBE_TX answer with its stream_id and
    //  stream_dest_mac, and the MSRP/MVRP frames on the shared control
    //  lane. The processor's own repository grades the SRP state machines.
    // ==================================================================
    // ==================================================================
    //  DELETED 2026-08-13: b1d-guard, the |sid want guard on an lwSRP listener row.
    //  SUBJECT GONE. hdl/ieee8021q/srp/ is deleted in full - applicant,
    //  registrar, TA registrar, walker, ingress, context table, MRPDU
    //  serializer, timers and KL_lwsrp_bw_gate. SRP is the protocol
    //  processor's KL_srp_top now and it publishes a class-D face, not an
    //  attribute-row table: milan_datapath ties srp_ctx_gnt_w,
    //  srp_ctx_rd_sid_w, srp_ctx_rd_stat_w, lwsrp_tx_count and
    //  lwsrp_rx_pdus to zero, so the 0x800 window's SRP master and the
    //  0x85C readback are STRUCTURAL ZEROS with nothing behind them.
    //
    //  AND THE LICENCE ITSELF IS OUT OF REACH ON THIS LEG, which is the
    //  part worth stating plainly rather than burying. The processor only
    //  declares a Talker Advertise for a source that is DECLARING, and
    //  acmp_declaring_o is reachable only through a MAAP ALLOC_DA success.
    //  milan_dp elaborates KL_maap at the silicon rate (MAAP_CLK_HZ_P
    //  defaults to MILAN_CLK_FREQ_HZ = 100 MHz), so its Annex B claim walk
    //  - 3 probes x ~500 ms plus announce - is ~1.5e8 cycles away.
    //  MEASURED: still PROBING after 40,000,000 cycles, and the first MSRP
    //  and MVRP frames appear only somewhere inside that window. A leg that
    //  waited for them would add ~25 minutes per elaboration to a nine-leg
    //  suite.
    //
    //  WHERE THE COVERAGE IS NOW: tb/verilator/pp_shadow compresses BOTH
    //  the processor's millisecond and KL_maap's onto one grid, and grades
    //  the DA gate, the SUCCESS PROBE_TX answer with its stream_id and
    //  stream_dest_mac, and the MSRP/MVRP frames on the shared control
    //  lane. The processor's own repository grades the SRP state machines.
    // ==================================================================
    // ==================================================================
    //  CRF Media Clock Output as an ACMP talker source  (item 5, Section 3.5)
    //
    //  With N >= 2 AAF sinks the CRF output is mandatory, and a controller
    //  must be able to bind it with the SAME CONNECT_TX/PROBE_TX it uses
    //  for audio. milan_datapath gives KL_acmp_tlkr_ctx one more source
    //  context at talker_unique_id = N_STREAMS whose DMAC is the MAAP block
    //  slot base+N_STREAMS; KL_crf_tx then takes that same {sid, dmac} pair
    //  whenever CRFT_SID/CRFT_DMAC are left at 0, so the answer and the
    //  frames cannot disagree.
    // ==================================================================
    void prove_the_crf_media_clock_output_talker_context() {
        printf("-- CRF media-clock output: ACMP talker context at uid N --\n");
        // the ACMP responder is gated by ADP enable
        axi_write(A_ADP_CTRL, 0x1);
        for (int c = 0; c < 64; c++) step();
        prove_the_crf_source_is_an_addressable_talker_uid();
        prove_the_crf_talker_takes_the_acmp_pair_when_the_csr_is_zero();
    }

    //! the big-endian field of `n` octets at wire offset `o`
    static uint64_t be(const std::vector<uint8_t>& v, size_t o, int n) {
        uint64_t r = 0; for (int i = 0; i < n; i++) r = (r<<8) | v[o+i];
        return r;
    }

    // a PROBE_TX (CONNECT_TX_COMMAND) for talker_unique_id = uid
    void probe_talker_uid(uint16_t uid, std::vector<uint8_t>& resp) {
        uint8_t f[70]; memset(f, 0, sizeof f);
        const uint8_t mc[6] = {
            0x91,0xE0,0xF0,0x01,0x00,0x00};
        memcpy(f, mc, 6);
        const uint8_t csrc[6] = {
            0x68,0x05,0xCA,0x95,0xB2,0xD1};
        memcpy(f+6, csrc, 6);
        f[12]=0x22; f[13]=0xF0;
        f[14]=0xFC; f[15]=0x00;              // CONNECT_TX_COMMAND
        f[16]=0x00; f[17]=44;
        // talker_entity_id (bytes 34..41) = ours (ADP_EIDHI/LO above)
        f[34]=0x02; f[35]=0x00; f[36]=0x00; f[37]=0xFF;
        f[38]=0xFE; f[39]=0x00; f[40]=0x00; f[41]=0x01;
        f[50]=static_cast<uint8_t>(uid >> 8); f[51]=static_cast<uint8_t>(uid);   // talker_unique_id
        resp.clear();
        std::vector<uint64_t> beats;
        for (int bt = 0; bt < 9; bt++) {
            uint64_t v = 0;
            for (int j = 0; j < 8; j++)
                if (bt*8+j < 70) v |= static_cast<uint64_t>(f[bt*8+j]) << (8*j);
            beats.push_back(v);
        }
        size_t idx = 0;
        dut->m_axis_mac_tx_tready = 1;
        for (int c = 0; c < 3000; c++) {
            if (idx < beats.size()) {
                dut->s_axis_mac_rx_tdata  = beats[idx];
                dut->s_axis_mac_rx_tkeep  = 0xFF;
                dut->s_axis_mac_rx_tvalid = 1;
                dut->s_axis_mac_rx_tlast  = (idx == beats.size()-1);
            } else {
                dut->s_axis_mac_rx_tvalid = 0; dut->s_axis_mac_rx_tlast = 0;
            }
            lo();
            bool acc = dut->s_axis_mac_rx_tvalid && dut->s_axis_mac_rx_tready;
            if (dut->m_axis_mac_tx_tvalid && dut->m_axis_mac_tx_tready) {
                for (int l = 0; l < 8; l++)
                    if ((dut->m_axis_mac_tx_tkeep >> l) & 1)
                        resp.push_back((dut->m_axis_mac_tx_tdata >> (8*l)) & 0xFF);
                if (dut->m_axis_mac_tx_tlast) {
                    hi(); if (acc) idx++;
                    if (resp.size() >= 16 && resp[12] == 0x22 &&
                        resp[13] == 0xF0 && resp[14] == 0xFC) break;
                    resp.clear(); continue;
                }
            }
            hi();
            if (acc) idx++;
        }
        dut->s_axis_mac_rx_tvalid = 0;
    }

    //! WHAT THIS CASE CAN AND CANNOT ANSWER NOW (2026-08-13). The ACMP
    //! talker is the processor's, and it resolves a source's destination
    //! address through KL_pp_maap_shim -> KL_maap. This leg elaborates
    //! KL_maap at the silicon rate, so ANNOUNCE is ~1.5e8 cycles away and
    //! no source ever holds a DA: every in-range PROBE_TX is answered
    //! TALKER_DEST_MAC_FAILED(3), with a zero stream_id and a zero
    //! stream_dest_mac, which is the CORRECT answer - a talker must not
    //! hand out an address it does not own. So the ADDRESSING half of
    //! this case (the SUCCESS status, the {station MAC, uid} sid and the
    //! base+uid dest_mac) is graded in tb/verilator/pp_shadow, where both
    //! millisecond scales are compressed onto one grid.
    //!
    //! WHAT IS STILL GRADED HERE, and it is the item-5 claim itself: the
    //! CRF Media Clock Output EXISTS as an addressable ACMP talker source
    //! at talker_unique_id = N_STREAMS - the probe is answered, the uid
    //! is echoed - while uid N+1 is NOT, so the extra context is exactly
    //! one wide. That is the defect shape this case was written for (a
    //! CRF source outside the advertised range, invisible to every
    //! controller while its PDUs were on the wire every 2 ms).
    void prove_the_crf_source_is_an_addressable_talker_uid() {
        std::vector<uint8_t> r;
        probe_talker_uid(static_cast<uint16_t>(kNstreamsTb), r);
        ck("CRF probe: a 70-byte ACMP response came back", r.size(), 70);
        if (r.size() == 70) {
            ck("CRF probe: CONNECT_TX_RESPONSE(1)", r[15] & 0x0F, 1);
            //! REPOINTED from SUCCESS: no DA is held on this leg, and
            //! 1722.1-2021 7.4.20 says TALKER_DEST_MAC_FAILED(3).
            ck("CRF probe: status TALKER_DEST_MAC_FAILED(3), no DA held",
               r[16] >> 3, 3);
            ck("CRF probe: talker_unique_id echoed = N",
               be(r, 50, 2), static_cast<unsigned>(kNstreamsTb));
        }
        // NEGATIVE LEG: one uid past the CRF context is still unknown -
        // this is not a "everything succeeds" responder, and the two
        // statuses DIFFER, so the in-range answer is not a blanket refusal
        probe_talker_uid(static_cast<uint16_t>(kNstreamsTb + 1), r);
        ck("CRF probe negative: uid N+1 -> TALKER_UNKNOWN_ID",
           r.size() == 70 ? (r[16] >> 3) : 0xFF, 2);
        // and a plain audio uid is answered by the same responder
        probe_talker_uid(1, r);
        ck("audio uid 1 answered in range (DEST_MAC_FAILED, not UNKNOWN_ID)",
           r.size() == 70 ? (r[16] >> 3) : 0xFF, 3);
    }

    // ---- KL_crf_tx takes the SAME pair when the CSR is left at 0 ----
    void prove_the_crf_talker_takes_the_acmp_pair_when_the_csr_is_zero() {
        constexpr uint16_t A_CRFT_SIDLO = 0x754;
        constexpr uint16_t A_CRFT_SIDHI = 0x758;
        constexpr uint16_t A_CRFT_DMLO = 0x75C;
        constexpr uint16_t A_CRFT_DMHI = 0x760;
        ck("CRFT_SID unset (auto)", axi_read(A_CRFT_SIDLO) |
                                    axi_read(A_CRFT_SIDHI), 0);
        ck("CRFT_DMAC unset (auto)", axi_read(A_CRFT_DMLO) |
                                     axi_read(A_CRFT_DMHI), 0);
        axi_write(A_CRFT_CTRL, 0x1);                  // enable the CRF talker
        std::vector<uint8_t> crf; std::vector<uint8_t> cur2;
        for (int c = 0; c < 400000 && crf.empty(); c++) {
            lo();
            if (dut->m_axis_mac_tx_tvalid && dut->m_axis_mac_tx_tready) {
                for (int l = 0; l < 8; l++)
                    if ((dut->m_axis_mac_tx_tkeep >> l) & 1)
                        cur2.push_back((dut->m_axis_mac_tx_tdata >> (8*l)) & 0xFF);
                if (dut->m_axis_mac_tx_tlast) {
                    // AVTP subtype 0x04 = CRF
                    if (cur2.size() >= 26 && cur2[12] == 0x22 &&
                        cur2[13] == 0xF0 && cur2[14] == 0x04) crf = cur2;
                    cur2.clear();
                }
            }
            hi();
        }
        ck("CRF PDU on the wire", crf.empty() ? 0 : 1, 1);
        if (!crf.empty()) {
            ck("CRF PDU dmac = the ACMP answer (base + N)", be(crf, 0, 6),
               0x91E0F000FE01ULL + kNstreamsTb);
            ck("CRF PDU stream_id tail = N", be(crf, 24, 2),
               static_cast<unsigned>(kNstreamsTb));
        }
        // NEGATIVE LEG: an explicit CRFT_DMAC still wins outright
        axi_write(A_CRFT_DMLO, 0xF000FEAA);
        axi_write(A_CRFT_DMHI, 0x000091E0);
        crf.clear(); cur2.clear();
        for (int c = 0; c < 400000 && crf.empty(); c++) {
            lo();
            if (dut->m_axis_mac_tx_tvalid && dut->m_axis_mac_tx_tready) {
                for (int l = 0; l < 8; l++)
                    if ((dut->m_axis_mac_tx_tkeep >> l) & 1)
                        cur2.push_back((dut->m_axis_mac_tx_tdata >> (8*l)) & 0xFF);
                if (dut->m_axis_mac_tx_tlast) {
                    if (cur2.size() >= 26 && cur2[12] == 0x22 &&
                        cur2[13] == 0xF0 && cur2[14] == 0x04) crf = cur2;
                    cur2.clear();
                }
            }
            hi();
        }
        ck("explicit CRFT_DMAC overrides the auto pair",
           crf.empty() ? 0 : be(crf, 0, 6), 0x91E0F000FEAAULL);
        axi_write(A_CRFT_CTRL, 0x0);
    }

    // ==================================================================
    //  CRF MEDIA CLOCK OUTPUT AS AN SR CLASS A STREAM
    //  (Milan v1.2 7.3.3 "media clock stream carried under an SRP
    //   reservation of the specified class"; 802.1Q 9.5/9.6 C-TAG;
    //   802.1Q 34.5 / Table 34-1 SR class A = PCP 3; Milan 4.2.7.2.1
    //   {class A, priority 3, VID 2})
    //
    //  Three things had to land together and this block proves all three
    //  plus the interlock that keeps them together:
    //    (1) the 802.1Q C-TAG on the CRF frames,
    //    (2) the CRF PDUs on the DATA lane (they no longer pass the
    //        control min-IFG gasket - covered by the frame still arriving
    //        at the MAC in every leg below),
    //    (3) the MSRP Talker Advertise attribute row for the stream.
    //
    //  THE TRAP: a tagged stream with no declaration is not a class A
    //  stream, it is unshaped traffic squatting in the reserved SR VLAN.
    //  The tag is therefore DERIVED from the declaration in RTL, and the
    //  two negative legs below are the proof that it cannot be set alone.
    // ==================================================================
    void prove_the_crf_media_clock_output_is_sr_class_a() {
        printf("-- CRF media clock output: SR class A (Milan 7.3.3) --\n");
        constexpr uint16_t A_CRFT_DMLO = 0x75C;
        constexpr uint16_t A_CRFT_DMHI = 0x760;
        const int      SR_VID   = 2;      // LWSRP_VID reset (Milan 4.2.7.2.1)
        const int      SR_PCP   = 3;      // 802.1Q 34.5 / Table 34-1

        // back to the AUTO {sid, dmac} pair - the shipping path, where the
        // declaration and the frames are derived from ONE source
        axi_write(A_CRFT_DMLO, 0x0);
        axi_write(A_CRFT_DMHI, 0x0);
        prove_the_default_build_emits_an_untagged_crf_pdu();
        prove_class_a_without_a_declaration_cannot_tag();
        //! ---- DELETED 2026-08-13: LEGS 3, 4 and 5 (the POSITIVE side).
        //!
        //! LEG 3 asserted that with a declaration in force the CRF frames
        //! come out 802.1Q-tagged {PCP 3, VID 2} and the 0x750 tag word says
        //! so; LEG 4 decoded the MSRP TalkerAdvertise (802.1Q 35.2.2.4
        //! FirstValue - StreamID, DataFrameParameters, TSpec, PriorityAndRank)
        //! that authorises them; LEG 5 withdrew class A and required the
        //! untagged shape back.
        //!
        //! ALL THREE NEED A DECLARATION, AND THIS LEG CANNOT PRODUCE ONE.
        //! hdl/ieee8021q/srp/ is deleted; the declaration is the processor's
        //! KL_srp_top, which declares for a source that is DECLARING, and
        //! declaring needs a MAAP ALLOC_DA success. milan_dp elaborates
        //! KL_maap at the silicon rate (MAAP_CLK_HZ_P defaults to
        //! MILAN_CLK_FREQ_HZ), so ANNOUNCE is ~1.5e8 cycles away - measured
        //! still PROBING after 40,000,000. crft_class_a_w therefore never
        //! asserts, the frames stay untagged, and LEG 5's "back to untagged"
        //! would pass without ever having been tagged: a vacuous pass, which
        //! is worse than no check.
        //!
        //! LEGS 1 AND 2 ABOVE ARE UNTOUCHED AND THEY ARE THE INTERLOCK - the
        //! property this section was really written for. LEG 1: the default
        //! build emits an untagged 60-octet CRF PDU. LEG 2, the trap: asking
        //! for class A with no declaration behind it must NOT tag the frames,
        //! because a tagged stream with no reservation is unshaped traffic
        //! squatting in the reserved SR VLAN. Both still bite.
        //!
        //! The positive side - a real TalkerAdvertise on the wire with its
        //! Table 4.4 TSpec - is graded in tb/verilator/pp_shadow, which
        //! compresses the processor's millisecond and KL_maap's onto one
        //! grid and sees the MSRP/MVRP frames egress.

        axi_write(A_CRFT_CTRL, 0x0);
        axi_write(A_LWSRP_CTRL, 0x0);
    }

    // grab the next CRF PDU in EITHER shape. The discriminator is the
    // ethertype position: untagged 0x22F0 at 12, tagged 0x8100 at 12
    // with 0x22F0 pushed to 16. subtype 0x04 = CRF either way.
    bool grab_crf(std::vector<uint8_t>& out, int budget) {
        std::vector<uint8_t> cur3; out.clear();
        dut->m_axis_mac_tx_tready = 1;
        for (int c = 0; c < budget; c++) {
            lo();
            if (dut->m_axis_mac_tx_tvalid && dut->m_axis_mac_tx_tready) {
                for (int l = 0; l < 8; l++)
                    if ((dut->m_axis_mac_tx_tkeep >> l) & 1)
                        cur3.push_back((dut->m_axis_mac_tx_tdata >> (8*l)) & 0xFF);
                if (dut->m_axis_mac_tx_tlast) {
                    bool untag = cur3.size() >= 26 && cur3[12] == 0x22 &&
                                 cur3[13] == 0xF0 && cur3[14] == 0x04;
                    bool tag   = cur3.size() >= 30 && cur3[12] == 0x81 &&
                                 cur3[13] == 0x00 && cur3[16] == 0x22 &&
                                 cur3[17] == 0xF0 && cur3[18] == 0x04;
                    if (untag || tag) { out = cur3; hi(); return true; }
                    cur3.clear();
                }
            }
            hi();
        }
        return false;
    }
    //! the slower CRF cadence of these legs: 96 media ticks, where no audio
    //! frame runs (see RealPduWait)
    static constexpr int CRF_PDU_MAX_CLK = 200000;
    static constexpr int CRF_BUDGET = 2 * CRF_PDU_MAX_CLK + 10000;   // > 2 PDU periods

    // ---- LEG 1 (the DEFAULT BUILD): class A bit clear -------------
    // lwSRP fully running, CRF talker running, CRFT_CTRL[1] = 0.
    // This is what every existing bitstream does and it must not move.
    void prove_the_default_build_emits_an_untagged_crf_pdu() {
        const uint64_t CRF_DMAC = 0x91E0F000FE01ULL + kNstreamsTb;
        axi_write(A_LWSRP_CTRL, 0x37);          // enable + talker + declare bypass
        for (int c = 0; c < 256; c++) step();
        axi_write(A_CRFT_CTRL, 0x1);            // en=1, class_a=0
        std::vector<uint8_t> f1;
        ck("class A off: a CRF PDU still reaches the MAC",
           grab_crf(f1, CRF_BUDGET) ? 1 : 0, 1);
        if (!f1.empty()) {
            ck("class A off: UNTAGGED (ethertype 22F0 at 12)",
               (f1[12] << 8) | f1[13], 0x22F0);
            ck("class A off: 60-octet legacy frame", static_cast<long>(f1.size()), 60);
            ck("class A off: dmac = the ACMP answer", be(f1, 0, 6), CRF_DMAC);
        }
        uint32_t st = axi_read(A_CRFT_CTRL);
        ck("class A off: 0x750[4] TA not declared", (st >> 4) & 1, 0);
        ck("class A off: 0x750[5] not tagged",      (st >> 5) & 1, 0);
        ck("class A off: 0x750[19:8] VID reads 0",  (st >> 8) & 0xFFF, 0);
    }

    // ---- LEG 2 (NEGATIVE - THE TRAP): class A bit SET, lwSRP OFF --
    // Asking for the tag without an engine that can declare must NOT
    // produce a tagged frame. If this leg ever tags, the interlock is
    // gone and the board is emitting an unreserved stream on the SR
    // VLAN.
    void prove_class_a_without_a_declaration_cannot_tag() {
        axi_write(A_LWSRP_CTRL, 0x0);           // no engine -> no declaration
        axi_write(A_CRFT_CTRL, 0x3);            // en=1, class_a=1
        for (int c = 0; c < 2048; c++) step();
        std::vector<uint8_t> f2;
        ck("lwSRP off: a CRF PDU still reaches the MAC (Milan 5.3.7.3 - a"
           " Stream Output is never stopped)",
           grab_crf(f2, CRF_BUDGET) ? 1 : 0, 1);
        if (!f2.empty())
            ck("lwSRP off + class A asked: STILL UNTAGGED (the interlock)",
               (f2[12] << 8) | f2[13], 0x22F0);
        const uint32_t st = axi_read(A_CRFT_CTRL);
        ck("lwSRP off: 0x750[1] readback keeps what was written",
           (st >> 1) & 1, 1);
        ck("lwSRP off: 0x750[5] tag refused", (st >> 5) & 1, 0);
    }

    // ==================================================================
    //  TASK #65 - rx -> talker LOOPBACK: the AEM's DECLARED source, made
    //  real in the fabric.
    //
    //  The entity advertises 8 "Loopback S<s> ch <c>" AUDIO_CLUSTERs on
    //  every talker STREAM_PORT_OUTPUT, and the POWER-ON dynamic map wakes
    //  pointing every talker stream channel AT them: generated
    //  AEM_ODMAP_INIT_C = {valid, cluster offset 9..16}, whose
    //  AEM_ODMAP_CSRC_C templates are src = 5 = SRC_LOOP, which the AECP
    //  seeder writes into this very map RAM as {en, src=5, idx} = 0xD0|k.
    //
    //  KL_chan_map_capture has carried that bucket since 2026-07-28, but
    //  its five lb_* inputs were never connected in milan_datapath, so they
    //  took their `= 0` port defaults: the hold bank could never be written
    //  and EVERY loopback cluster selected SILENCE. A booted, bound talker
    //  therefore streamed conformant digital silence on every channel while
    //  GET_AUDIO_MAP showed a fully-populated, entirely honest-looking map -
    //  the trap that cost a USER a listening session.
    //
    //  BITE: drop any one of the five lb_* connections in milan_datapath
    //  and the talker payload collapses to all-zero, which "carries the
    //  RECEIVED audio" below refuses. The zero-payload check alone is not
    //  enough - digital silence is a LEGAL payload (5.3.7.3 fill) - so the
    //  emitted samples are matched against the exact bytes that were
    //  received, and L/R against the wire pair they were de-interleaved
    //  from. Nothing but a working loopback lane can produce those.
    // ==================================================================
    void prove_the_rx_to_talker_loopback_lane() {
        printf("-- task #65: rx -> talker LOOPBACK (chmap src 5) --\n");
        constexpr uint16_t A_CHMAP_CTRL = 0x900;
        constexpr uint16_t A_CHMAP_SEL = 0x904;
        constexpr uint16_t A_CHMAP_WORD = 0x908;
        const int     LB_SID  = 1;        // sidB is provisioned to stream 1

        // Streaming posture: VID-2 rule + the bypass licence, lwSRP off.
        axi_write(A_AAF_CTRL, 0x00020003);
        axi_write(A_LWSRP_CTRL, 0x0);

        // capture map, PER-CHANNEL (0x0027): channels <- LOOP {stream 1,
        // pair 0}, halves L,R,L,R. CSR word = {en[15], src[14:12]=5 LOOP,
        // half[8], idxh[7:4]=stream, idx[3:0]=pair}. Four keys because the
        // harness runs three shapes: at TALKER_WIRE_CHANS_P=2 keys 2/3 are
        // talker 1 (harmless extra coverage), while the 4-wire-channel
        // shape needs talker 0's four channels armed before the packetizer
        // can assemble a 4-channel frame at all.
        axi_write(A_CHMAP_CTRL, 0x1);
        for (int k = 0; k < 4; k++) {
            axi_write(A_CHMAP_SEL, 0x100 | k);
            axi_write(A_CHMAP_WORD, static_cast<uint32_t>(0x8000 | (5 << 12)
                                               | ((k & 1) << 8)
                                               | (LB_SID << 4) | 0));
        }

        // feed the listener: three AAF PDUs of stream 1, 2 wire channels.
        // The bucket's holds free-run, so after the burst they retain the
        // last received pair and the talker keeps re-emitting it.
        for (uint8_t s = 0; s < 3; s++)
            inject(mkaaf(sidB, static_cast<uint8_t>(120 + s), 2, LB_PAY0), 2000);

        // A talker frame may already be in the packetizer when the final
        // listener beat updates the loop holds.  Drain more than two class-A
        // intervals before grading so the sample window cannot mix that
        // pre-update prefix with the retained received pair (the N=8 shape
        // has the longest arbitration tail).
        for (int c = 0; c < 40000; c++) step();

        std::vector<std::vector<uint32_t>> lbp;
        collect_talker_zero_pdus(lbp);
        ck("lb: talker 0 frames while the LOOP slot is mapped",
           lbp.size() >= 3, 1);
        grade_the_loopback_payload(lbp);
        prove_an_unmapped_loop_slot_frames_silence();

        axi_write(A_CHMAP_CTRL, 0x0);            // restore the legacy path
    }

    // the 12 S32BE samples mkaaf lays down, as the 24 audio bits the
    // depacketizer forwards and the packetizer re-emits: wire byte j in
    // lane j, lanes 3/7 the S32 pad (KL_chan_map_capture lb_tdata_i
    // contract, and tb/verilator/chmap_capture's lb_beat()).
    static constexpr uint8_t LB_PAY0 = 0xA0;   // mkaaf payload seed (no 8-bit wrap)
    static uint32_t lb_smp(int j) {
        return (static_cast<uint32_t>(static_cast<uint8_t>(LB_PAY0 + 4*j))     << 16)
             | (static_cast<uint32_t>(static_cast<uint8_t>(LB_PAY0 + 4*j + 1)) <<  8)
             |  static_cast<uint32_t>(static_cast<uint8_t>(LB_PAY0 + 4*j + 2));
    }

    // collect talker 0's PDUs (uid 0), decoding the 6 events x 2 ch
    void collect_talker_zero_pdus(std::vector<std::vector<uint32_t>>& lbp) {
        std::vector<uint8_t> cur;
        dut->m_axis_mac_tx_tready = 1;
        for (int c = 0; c < 200000 && static_cast<int>(lbp.size()) < 3; c++) {
            lo();
            if (dut->m_axis_mac_tx_tvalid && dut->m_axis_mac_tx_tready) {
                for (int l = 0; l < 8; l++)
                    if ((dut->m_axis_mac_tx_tkeep >> l) & 1)
                        cur.push_back((dut->m_axis_mac_tx_tdata >> (8*l))
                                      & 0xFF);
                if (dut->m_axis_mac_tx_tlast) {
                    size_t off = (cur.size() > 17 && cur[12] == 0x81
                                  && cur[13] == 0x00) ? 4 : 0;
                    if (cur.size() >= 86 + off && cur[12+off] == 0x22
                        && cur[13+off] == 0xF0 && cur[14+off] == 0x02
                        && ((cur[24+off] << 8) | cur[25+off]) == 0) {
                        std::vector<uint32_t> smp;
                        for (int s = 0; s < 12; s++) {
                            size_t o = 38 + off + 4*s;
                            smp.push_back((static_cast<uint32_t>(cur[o])   << 16) |
                                          (static_cast<uint32_t>(cur[o+1]) <<  8) |
                                           static_cast<uint32_t>(cur[o+2]));
                        }
                        lbp.push_back(smp);
                    }
                    cur.clear();
                }
            }
            hi();
        }
    }

    // LOOPBACK_P is a paired flag: the Makefile passes -GLOOPBACK_P=1
    // together with -DLOOPBACK_TB, so this side always knows which
    // gateware it is talking to. BOTH states are pinned - ON must carry
    // the received audio, OFF must be silent BY CONSTRUCTION, and that
    // OFF row is the whole reason the builder's power-on map may not
    // point a talker channel at a loopback cluster in a build that did
    // not elaborate the lane.
    void grade_the_loopback_payload(
            const std::vector<std::vector<uint32_t>>& lbp) {
        #ifdef LOOPBACK_TB
        const int LB_LANE = 1;
        #else
        const int LB_LANE = 0;
        #endif
        bool any_audio = false;
        bool all_from_rx = true;
        bool pairs_ok = true;
        for (auto& p : lbp) {
            for (size_t s = 0; s + 1 < p.size(); s += 2) {
                uint32_t L = p[s];
                uint32_t R = p[s+1];
                if (L || R) any_audio = true;
                // L must be an EVEN-indexed received sample (wire ch 0) and
                // R the one that followed it (wire ch 1): the de-interleave
                int li = -1;
                for (int j = 0; j < 12; j += 2) if (lb_smp(j) == L) li = j;
                if (li < 0) all_from_rx = false;
                else if (R != lb_smp(li + 1)) pairs_ok = false;
            }
        }
        if (LB_LANE) {
            ck("lb: talker payload is NOT digital silence", any_audio, 1);
            ck("lb: every sample is one the LISTENER received",
               all_from_rx, 1);
            ck("lb: L/R stay the wire pair they arrived as", pairs_ok, 1);
        } else {
            // LOOPBACK_P=0: the bucket is elaborated at its minimum with the
            // feed tied off, so a mapped loopback slot can only ever be
            // silence. An entity that ADVERTISED this cluster here would be
            // describing a source the gateware does not contain.
            ck("lb (lane OFF): a loopback slot is silent by construction",
               any_audio, 0);
        }
    }

    // An UNMAPPED loop slot stops carrying the received audio - the
    // bucket is selected BY THE MAP and never leaks into a slot that
    // did not ask for it. But it must stop carrying audio the way the
    // clause allows: by SENDING SILENCE, not by going off the wire.
    //
    // Milan v1.2 5.3.9.1 makes "not mapped" a legal state for a
    // channel of a Stream Output; 5.3.7.3 says the PAAD "shall be
    // streaming AVTP packets" while it declares Talker Advertise and
    // sees a Listener Ready, and forbids STREAMING_WAIT outright. So
    // unmapping a channel owes the wire silence INSIDE a frame that
    // still goes out.
    //
    // This is the integration-level half of the proof, and it needs
    // to live HERE rather than in tb/verilator/chmap_capture: the
    // reason the gap was reachable at all is the milan_datapath
    // pkt_pv_w bypass, which mutes KL_pair_zero_fill - the guard that
    // covers exactly this for the front-end path - for as long as
    // CHMAP is armed. Only a datapath leg has both halves in it.
    // Before the fix this loop collected ZERO talker-0 PDUs.
    void prove_an_unmapped_loop_slot_frames_silence() {
        constexpr uint16_t A_CHMAP_SEL = 0x904;
        constexpr uint16_t A_CHMAP_WORD = 0x908;
        for (int k = 0; k < 4; k++) {
            axi_write(A_CHMAP_SEL, 0x100 | k);
            axi_write(A_CHMAP_WORD, 0x0000);     // en = 0
        }
        for (int c = 0; c < 20000; c++) step();
        std::vector<uint8_t> cur; int leaked = 0; int seen = 0;
        int nonzero = 0;
        for (int c = 0; c < 200000 && seen < 2; c++) {
            lo();
            if (dut->m_axis_mac_tx_tvalid && dut->m_axis_mac_tx_tready) {
                for (int l = 0; l < 8; l++)
                    if ((dut->m_axis_mac_tx_tkeep >> l) & 1)
                        cur.push_back((dut->m_axis_mac_tx_tdata >> (8*l))
                                      & 0xFF);
                if (dut->m_axis_mac_tx_tlast) {
                    size_t off = (cur.size() > 17 && cur[12] == 0x81
                                  && cur[13] == 0x00) ? 4 : 0;
                    if (cur.size() >= 86 + off && cur[12+off] == 0x22
                        && cur[13+off] == 0xF0 && cur[14+off] == 0x02
                        && ((cur[24+off] << 8) | cur[25+off]) == 0) {
                        seen++;
                        for (int s = 0; s < 12; s++) {
                            size_t o = 38 + off + 4*s;
                            uint32_t v = (static_cast<uint32_t>(cur[o])   << 16) |
                                         (static_cast<uint32_t>(cur[o+1]) <<  8) |
                                          static_cast<uint32_t>(cur[o+2]);
                            if (v) nonzero++;
                            for (int j = 0; j < 12; j++)
                                if (v && lb_smp(j) == v) leaked++;
                        }
                    }
                    cur.clear();
                }
            }
            hi();
        }
        printf("         (unmapped slot: %d talker-0 PDU(s) seen)\n", seen);
        ck("lb: an UNMAPPED loop slot carries no rx audio", leaked, 0);
        ck("lb: unmapping a slot never stops talker 0 framing", seen, 2);
        ck("lb: and what it frames instead is silence", nonzero, 0);
    }

    void prove_the_dynamic_map_add_and_remove_through_crossbar_ram() {
        #ifdef AX8X8_TB
        // ==================================================================
        //  [T66] DYNAMIC AUDIO MAP COMMANDS THROUGH THE REAL CROSSBAR RAM
        //
        //  The output is stopped before each accepted edit because this build
        //  does not advertise TALKER_DYNAMIC_MAPPINGS_WHILE_RUNNING. Every
        //  response is checked on the wire, and every state change is checked at
        //  the RAM read port. A late invalid row proves the validation pass is
        //  complete before the first write. The final ADD maps the live talker
        //  pair to TONE and proves the new route in emitted AAF payload bytes.
        // ==================================================================
        printf("-- [T66] dynamic-map ADD/REMOVE through crossbar RAM --\n");
        // Stop every talker, then prove four independent writes.
        axi_write(A_AAF_CTRL, 0x00020002);
        for (int c = 0; c < 32; c++) step();
        clear_the_output_maps();
        prove_a_state_only_edit_commits_its_ownership_sideband();
        prove_every_generated_output_cluster_round_trips();
        prove_the_output_edit_reservation_masks_a_local_start();
        prove_four_independent_add_rows_reach_the_ram();
        prove_the_idempotent_add_preserves_the_word();
        prove_a_late_invalid_row_blocks_the_whole_add();
        prove_the_unbacked_loopback_cluster_owns_its_row();
        prove_remove_clears_exactly_the_named_key();
        prove_two_ports_cannot_own_one_stream_channel();
        prove_a_running_output_refuses_both_edits();
        grade_get_audio_map_on_the_output_side();
        prove_every_input_port_owns_one_mono_cluster();
        grade_the_milan_mandatory_command_set();
        prove_the_csr_mapped_tone_reaches_the_wire();
        #endif
    }

    #ifdef AX8X8_TB
    //! [T66]'s command vocabulary, the CSR crossbar window it writes
    //! through, and the two descriptor types the edits name.
    static constexpr uint16_t CMD_GET_AUDIO_MAP = 43;
    static constexpr uint16_t CMD_ADD_AUDIO_MAPPINGS = 44;
    static constexpr uint16_t CMD_REMOVE_AUDIO_MAPPINGS = 45;
    static constexpr uint16_t A_CHMAP_CTRL2 = 0x900;
    static constexpr uint16_t A_CHMAP_SEL2 = 0x904;
    static constexpr uint16_t A_CHMAP_WORD2 = 0x908;
    static constexpr uint16_t DT_SPI = 0x000E;      // STREAM_PORT_INPUT
    static constexpr uint16_t DT_SPO = 0x000F;      // STREAM_PORT_OUTPUT
    //! ...and the AECP sequence_id cursor the whole section walks: every
    //! command it sends takes the next value, so it belongs to the section
    //! rather than to any one step.
    uint16_t t66_sq = 0x4100;

    // capture-side crossbar RAM readback (CSR 0x904/0x910/0x914 window,
    // the 0x002C boot-seed recipe): returns the 13-bit map entry
    uint32_t cap_ram(int key) {
        axi_write(0x904, 0x100 | key);
        axi_write(0x910, 1);
        uint32_t sv = 0;
        for (int g = 0; g < 64; g++) {
            sv = axi_read(0x910);
            if ((sv & 1) == 0) break;
        }
        uint32_t v = axi_read(0x914);
        if (((v >> 26) & 1) == 0) return 0xFFFFFFFFu;   // readback dead
        return v & 0x1FFF;
    }

    //! ...and the render-side one, whose entry is an 8-bit physical slot.
    uint32_t ren_ram(int key) {
        axi_write(0x904, key);
        axi_write(0x910, 1);
        uint32_t sv = 0;
        for (int g = 0; g < 64; g++) {
            sv = axi_read(0x910);
            if ((sv & 1) == 0) break;
        }
        uint32_t v = axi_read(0x914);
        if (((v >> 26) & 1) == 0) return 0xFFFFFFFFu;
        return v & 0xFF;
    }

    // One ADD/REMOVE of n {si, sc, co} rows on the selected port.
    long dmap_cmd(const char* tag, int cmd, int n,
                  const int* sc, const int* co,
                  long want_status = 0, int port = 0,
                  int stream = 0, int dtype = 0x000F) {
        std::vector<uint8_t> pl = {
            static_cast<uint8_t>(dtype >> 8), static_cast<uint8_t>(dtype),
            static_cast<uint8_t>(port >> 8), static_cast<uint8_t>(port),
            0x00, static_cast<uint8_t>(n), 0x00, 0x00 };
        for (int i = 0; i < n; i++) {
            uint8_t row[8] = {static_cast<uint8_t>(stream >> 8), static_cast<uint8_t>(stream),
                              0,static_cast<uint8_t>(sc[i]), 0,static_cast<uint8_t>(co[i]), 0,0};
            pl.insert(pl.end(), row, row + 8);
        }
        const uint16_t seq = t66_sq++;
        auto r = aecp_xact(static_cast<uint16_t>(cmd), seq, pl);
        char w[112];
        snprintf(w, sizeof w, "T66 %s: ANSWERED (not silence)", tag);
        ck(w, static_cast<long>(r.size() >= 38), 1);
        if (r.size() < 38) return -1;
        const size_t want = (38 + pl.size() < 60) ? 60 : 38 + pl.size();
        snprintf(w, sizeof w, "T66 %s: response status", tag);
        ck(w, aecp_status(r), want_status);
        snprintf(w, sizeof w, "T66 %s: message_type = command + 1", tag);
        ck(w, r[15] & 0x0F, 1);
        snprintf(w, sizeof w, "T66 %s: cdl = 12 + the command's payload", tag);
        ck(w, static_cast<long>(((static_cast<unsigned>(r[16]) & 7) << 8) | r[17]),
           static_cast<long>(12 + pl.size()));
        snprintf(w, sizeof w, "T66 %s: frame length matches its cdl", tag);
        ck(w, static_cast<long>(r.size()), static_cast<long>(want));
        snprintf(w, sizeof w, "T66 %s: sequence_id echoed", tag);
        ck(w, static_cast<long>((r[34] << 8) | r[35]), static_cast<long>(seq));
        snprintf(w, sizeof w, "T66 %s: command_type echoed, u = 0", tag);
        ck(w, static_cast<long>((r[36] << 8) | r[37]), static_cast<long>(cmd));
        long bad = 0;
        for (size_t i = 0; i < pl.size(); i++) {
            if (38 + i >= r.size() || r[38 + i] != pl[i]) {
                if (bad < 8)
                    printf("  [i]    T66 %s echo mismatch @%zu: got %02X want %02X\n",
                           tag, i, 38 + i < r.size() ? r[38 + i] : 0xFF,
                           pl[i]);
                bad++;
            }
        }
        snprintf(w, sizeof w, "T66 %s: the command payload is ECHOED", tag);
        ck(w, bad, 0);
        return aecp_status(r);
    }

    //! #658: the output ports power up mapped (the 0x002C block after boot
    //! grades all eight), and the loopback-lane section before this one edits
    //! capture keys through the CSR window. The edits below grade a port from
    //! EMPTY, so every capture key is cleared through that window first: an
    //! EN = 0 word also drops the key's protocol ownership. The precondition
    //! is read back on both observations.
    void clear_the_output_maps() {
        const uint32_t ctrl_before = axi_read(A_CHMAP_CTRL2);
        axi_write(A_CHMAP_CTRL2, ctrl_before | 1u);
        for (int k = 0; k < kNstreamsTb * 8; k++) {
            axi_write(A_CHMAP_SEL2, 0x100u | static_cast<uint32_t>(k));
            axi_write(A_CHMAP_WORD2, 0);
        }
        axi_write(A_CHMAP_CTRL2, ctrl_before);
        long left = 0;
        for (int k = 0; k < kNstreamsTb * 8; k++)
            if (cap_ram(k) != 0) left++;
        ck("T66 pre: every capture key is empty", left, 0);
        long owned = 0;
        for (int p = 0; p < kNstreamsTb; p++)
            owned += get_audio_map_page0(DT_SPO, static_cast<uint16_t>(p)).nmappings;
        ck("T66 pre: ...and no output port owns a mapping", owned, 0);
    }

    // Port 0's generated CMAP templates, {valid, half, src[2:0],
    // idxh[3:0], idx[3:0]}. The obsolete 8-cluster media pool is absent
    // (src 3), so the port block is 9 clusters: the pilot TONE at
    // offset 0 (src 4, valid) then 8 declared-but-unbacked loopback
    // clusters (src 5, valid clear).
    static uint32_t out_word(int co) {
        if (co == 0) return 0x1400u;
        if (co < 9)
            return (((co - 1) & 1) ? 0x0800u : 0)
                 | 0x0500u | (uint32_t(co - 1) >> 1);
        return 0u;
    }

    // Read the authoritative protocol map and find one exact row. This
    // complements RAM readback for mappings with no physical projection.
    long map_has(int dtype, int port, int stream, int sc, int co) {
        std::vector<uint8_t> pl = {
            static_cast<uint8_t>(dtype >> 8), static_cast<uint8_t>(dtype),
            static_cast<uint8_t>(port >> 8), static_cast<uint8_t>(port),
            0x00, 0x00, 0x00, 0x00 };
        auto r = aecp_xact(CMD_GET_AUDIO_MAP, t66_sq++, pl);
        if (aecp_status(r) != 0 || r.size() < 50) return 0;
        const unsigned n = (static_cast<unsigned>(r[46]) << 8) | r[47];
        if (r.size() < 50 + 8 * n) return 0;
        for (unsigned i = 0; i < n; i++) {
            const size_t o = 50 + 8 * i;
            if (((static_cast<unsigned>(r[o]) << 8) | r[o + 1]) == static_cast<unsigned>(stream)
                && ((static_cast<unsigned>(r[o + 2]) << 8) | r[o + 3]) == static_cast<unsigned>(sc)
                && ((static_cast<unsigned>(r[o + 4]) << 8) | r[o + 5]) == static_cast<unsigned>(co))
                return 1;
        }
        return 0;
    }

    // Preload the disabled loopback template through the local CSR path.
    // That path cannot infer protocol ownership from EN=0, so the later
    // ADD has no CMAP word to change and must still commit its ownership
    // sideband. This makes the state-only commit arm observable.
    void prove_a_state_only_edit_commits_its_ownership_sideband() {
        // the first loopback cluster (#259 moved the pool base from 9 to 1)
        const int sc = 2;
        const int co = 1;
        const uint32_t ctrl_before = axi_read(A_CHMAP_CTRL2);
        axi_write(A_CHMAP_CTRL2, ctrl_before | 1u);
        axi_write(A_CHMAP_SEL2, 0x100 | sc);
        axi_write(A_CHMAP_WORD2, 0x5000);
        axi_write(A_CHMAP_CTRL2, ctrl_before);
        ck("T66: local disabled template reaches CMAP without ownership",
           cap_ram(sc), out_word(co));
        ck("T66: state-only ADD succeeds",
           dmap_cmd("ADD-state-only", CMD_ADD_AUDIO_MAPPINGS,
                    1, &sc, &co), 0);
        ck("T66: state-only ADD becomes protocol-visible",
           map_has(DT_SPO, 0, 0, sc, co), 1);
        ck("T66: state-only REMOVE succeeds",
           dmap_cmd("REMOVE-state-only", CMD_REMOVE_AUDIO_MAPPINGS,
                    1, &sc, &co), 0);
        ck("T66: state-only REMOVE clears CMAP", cap_ram(sc), 0);
    }

    // Derive the legal output cluster range from the generated AEM model,
    // then prove that every published cluster is accepted, stored, read
    // back, and removable. The first offset outside that range is refused
    // later by the all-or-nothing check.
    void prove_every_generated_output_cluster_round_trips() {
        const std::vector<uint8_t>* spo = desc_of(DT_SPO, 0);
        const unsigned declared_clusters =
            (spo && spo->size() >= 14) ? model_be16(*spo, 12) : 0;
        ck("T66: generated output port declares clusters",
           static_cast<long>(declared_clusters), 9);   // pilot + 8 loopback; the
                                          // obsolete 8-cluster pool is absent
        long accepted = 0;
        long stored = 0;
        long roundtripped = 0;
        long removed = 0;
        for (unsigned co = 0; co < declared_clusters; ++co) {
            const int sc = 2;
            const int ico = static_cast<int>(co);
            if (dmap_cmd("ADD-model-cluster", CMD_ADD_AUDIO_MAPPINGS,
                         1, &sc, &ico) == 0)
                accepted++;
            if (cap_ram(sc) == out_word(ico))
                stored++;
            if (map_has(DT_SPO, 0, 0, sc, ico))
                roundtripped++;
            if (dmap_cmd("REMOVE-model-cluster",
                         CMD_REMOVE_AUDIO_MAPPINGS,
                         1, &sc, &ico) == 0 && cap_ram(sc) == 0)
                removed++;
        }
        ck("T66: every generated output cluster ADD succeeds",
           accepted, declared_clusters);
        ck("T66: every generated output cluster has its CMAP template",
           stored, declared_clusters);
        ck("T66: every generated output cluster reads back",
           roundtripped, declared_clusters);
        ck("T66: every generated output cluster REMOVE succeeds",
           removed, declared_clusters);
    }

    // Hold stream 0 stopped through the phase-1 recheck, then request a
    // local bypass start while 63 legal duplicate records keep phase 5
    // busy. The reservation must mask the raw 0-to-1 request until the
    // atomic mapping transaction finishes. This is the non-protocol
    // admission path that the processor scoreboard cannot serialize.
    void prove_the_output_edit_reservation_masks_a_local_start() {
        const int rsc = 7;
        const int rco = 7;
        std::vector<uint8_t> pl = {
            static_cast<uint8_t>(DT_SPO >> 8), static_cast<uint8_t>(DT_SPO), 0x00, 0x00,
            0x00, 0x3F, 0x00, 0x00 };
        for (int i = 0; i < 63; ++i) {
            const uint8_t row[8] = {0x00, 0x00, 0x00, static_cast<uint8_t>(rsc),
                                    0x00, static_cast<uint8_t>(rco), 0x00, 0x00};
            pl.insert(pl.end(), row, row + 8);
        }
        const uint16_t seq = t66_sq++;
        const auto req = aecp_request(CMD_ADD_AUDIO_MAPPINGS, seq, pl);
        // The maximum-size command occupies 69 AXI-stream beats. Give the
        // ingress enough cycles to accept it, but stop before the edit can
        // finish so the reservation can be observed below.
        inject(req.data(), req.size(), 80);
        dut->m_axis_mac_tx_tready = 0;
        bool reserved = false;
        for (int c = 0; c < 200000; ++c) {
            if (tap_amap_out_resv() & 1u) {
                reserved = true;
                break;
            }
            step();
        }
        ck("T66: output edit reserves stream 0 after phase-1 recheck",
           reserved, 1);
        // Sample immediately after the AXI write is accepted. Waiting for
        // the B response can outlive a short phase-5 commit and would make
        // this concurrency assertion vacuous.
        dut->s_axi_awaddr = A_AAF_CTRL;
        dut->s_axi_awvalid = 1;
        dut->s_axi_wdata = 0x00020003;
        dut->s_axi_wvalid = 1;
        dut->s_axi_wstrb = 0xF;
        dut->s_axi_bready = 0;
        bool write_accepted = false;
        for (int c = 0; c < 4096; ++c) {
            dut->eval();
            const bool accepted = dut->s_axi_awready
                               && dut->s_axi_wready;
            step();
            if (accepted) {
                write_accepted = true;
                break;
            }
        }
        dut->s_axi_awvalid = 0;
        dut->s_axi_wvalid = 0;
        ck("T66: local bypass start write is accepted during reservation",
           write_accepted, 1);
        ck("T66: local bypass start reaches the raw stream request",
           tap_stream_en_raw() & 1u, 1);
        ck("T66: reservation remains live during the local start",
           tap_amap_out_resv() & 1u, 1);
        ck("T66: local start is masked until mapping write-back ends",
           tap_stream_en() & 1u, 0);
        dut->s_axi_bready = 1;
        for (int c = 0; c < 4096; ++c) {
            dut->eval();
            if (dut->s_axi_bvalid) {
                step();
                break;
            }
            step();
        }
        dut->s_axi_bready = 0;
        for (int c = 0; c < 200000 && (tap_amap_out_resv() & 1u); ++c)
            step();
        ck("T66: output reservation clears after mapping completion",
           tap_amap_out_resv() & 1u, 0);
        ck("T66: deferred local start becomes effective after mapping",
           tap_stream_en() & 1u, 1);
        const auto r = await_aecp();
        ck("T66: reserved 63-record ADD answers SUCCESS",
           static_cast<long>(aecp_status(r) == 0 && r.size() >= 550
                  && ((r[34] << 8) | r[35]) == seq), 1);
        axi_write(A_AAF_CTRL, 0x00020002);
        ck("T66: reservation-race cleanup REMOVE succeeds",
           dmap_cmd("REMOVE-reservation-race", CMD_REMOVE_AUDIO_MAPPINGS,
                    1, &rsc, &rco), 0);
    }

    //! Four independent ADD rows, each answered and each landing its own
    //! CMAP template in the crossbar RAM.
    void prove_four_independent_add_rows_reach_the_ram() {
        const int scs[4] = {
            4, 5, 6, 7};
        const int cos[4] = {
            6, 7, 4, 8};
        long all_ok = 1;
        long all_written = 1;
        for (int i = 0; i < 4; i++) {
            if (dmap_cmd("ADD", CMD_ADD_AUDIO_MAPPINGS, 1,
                         &scs[i], &cos[i]) != 0) all_ok = 0;
            if (cap_ram(scs[i]) != out_word(cos[i])) all_written = 0;
        }
        ck("T66: four ADD_AUDIO_MAPPINGS commands all succeeded", all_ok, 1);
        ck("T66: all four ADD rows reached crossbar RAM", all_written, 1);
    }

    // Re-adding the same row is idempotent and preserves the RAM word.
    void prove_the_idempotent_add_preserves_the_word() {
        const int isc = 5;
        const int ico = 7;
        ck("T66: idempotent ADD answers SUCCESS",
           dmap_cmd("ADD-idempotent", CMD_ADD_AUDIO_MAPPINGS,
                    1, &isc, &ico), 0);
        ck("T66: idempotent ADD preserves the mapped word",
           cap_ram(isc), out_word(ico));
    }

    // The first row is valid and the second is not encodable. Neither
    // may be written when the command returns BAD_ARGUMENTS.
    void prove_a_late_invalid_row_blocks_the_whole_add() {
        const int bsc[2] = {
            3, 2};
        const int bco[2] = {
            3, 17};
        ck("T66: late invalid ADD returns BAD_ARGUMENTS",
           dmap_cmd("ADD-late-invalid", CMD_ADD_AUDIO_MAPPINGS,
                    2, bsc, bco, 7), 7);
        ck("T66: late invalid ADD made no partial write", cap_ram(3), 0);
    }

    // The model declares loopback clusters 1..8 (#259) even when this
    // shipping shape does not elaborate that source pool. The source-valid
    // marker stays clear in CMAP but must not shrink the protocol mapping
    // domain.
    void prove_the_unbacked_loopback_cluster_owns_its_row() {
        const int lsc = 2;
        const int lco = 1;
        ck("T66: published loopback cluster ADD succeeds",
           dmap_cmd("ADD-unbacked", CMD_ADD_AUDIO_MAPPINGS,
                    1, &lsc, &lco), 0);
        ck("T66: unbacked cluster keeps its disabled CMAP template",
           cap_ram(2), out_word(lco));
        ck("T66: published loopback cluster reads back",
           map_has(DT_SPO, 0, 0, lsc, lco), 1);
        ck("T66: idempotent unbacked cluster ADD succeeds",
           dmap_cmd("ADD-unbacked-idempotent", CMD_ADD_AUDIO_MAPPINGS,
                    1, &lsc, &lco), 0);
        const int other_co = 2;
        ck("T66: another cluster cannot replace an unbacked owner",
           dmap_cmd("ADD-unbacked-conflict", CMD_ADD_AUDIO_MAPPINGS,
                    1, &lsc, &other_co, 7), 7);
        ck("T66: another port cannot claim an unbacked owner",
           dmap_cmd("ADD-unbacked-cross-port", CMD_ADD_AUDIO_MAPPINGS,
                    1, &lsc, &lco, 7, 1), 7);
        ck("T66: rejected unbacked claims preserve the exact mapping",
           map_has(DT_SPO, 0, 0, lsc, lco), 1);
        ck("T66: published loopback cluster REMOVE succeeds",
           dmap_cmd("REMOVE-unbacked", CMD_REMOVE_AUDIO_MAPPINGS,
                    1, &lsc, &lco), 0);
        ck("T66: published loopback cluster REMOVE clears CMAP",
           cap_ram(2), 0);
    }

    // REMOVE reaches the same RAM and clears exactly the named key.
    void prove_remove_clears_exactly_the_named_key() {
        const int rsc = 4;
        const int rco = 6;
        ck("T66: REMOVE_AUDIO_MAPPINGS answers SUCCESS",
           dmap_cmd("REMOVE", CMD_REMOVE_AUDIO_MAPPINGS,
                    1, &rsc, &rco), 0);
        ck("T66: REMOVE cleared the named crossbar key", cap_ram(4), 0);
    }

    // Two Stream Port Outputs cannot both own one Stream Output channel.
    // The second refusal must leave the first port's route unchanged.
    void prove_two_ports_cannot_own_one_stream_channel() {
        const int csc = 0;
        const int cco = 0;
        ck("T66: cross-port first ADD succeeds",
           dmap_cmd("ADD-cross-first", CMD_ADD_AUDIO_MAPPINGS,
                    1, &csc, &cco, 0, 0, 1), 0);
        ck("T66: cross-port second ADD returns BAD_ARGUMENTS",
           dmap_cmd("ADD-cross-second", CMD_ADD_AUDIO_MAPPINGS,
                    1, &csc, &cco, 7, 1, 1), 7);
        ck("T66: cross-port refusal preserves first route",
           cap_ram(8), out_word(cco));
        ck("T66: cross-port cleanup REMOVE succeeds",
           dmap_cmd("REMOVE-cross", CMD_REMOVE_AUDIO_MAPPINGS,
                    1, &csc, &cco, 0, 0, 1), 0);
    }

    // Re-enable the output. ADD and REMOVE are both rejected while the
    // referenced Stream Output is running.
    void prove_a_running_output_refuses_both_edits() {
        const int rsc = 4;
        const int rco = 6;
        ck("T66: running-REMOVE setup ADD succeeds",
           dmap_cmd("ADD-remove-running-setup", CMD_ADD_AUDIO_MAPPINGS,
                    1, &rsc, &rco), 0);
        axi_write(A_AAF_CTRL, 0x00020003);
        for (int c = 0; c < 32; c++) step();
        ck("T66: running output REMOVE returns BAD_ARGUMENTS",
           dmap_cmd("REMOVE-running", CMD_REMOVE_AUDIO_MAPPINGS,
                    1, &rsc, &rco, 7), 7);
        ck("T66: running output REMOVE preserves the route",
           cap_ram(4), out_word(rco));
        const int asc = 3;
        const int aco = 3;
        ck("T66: running output edit returns BAD_ARGUMENTS",
           dmap_cmd("ADD-running", CMD_ADD_AUDIO_MAPPINGS,
                    1, &asc, &aco, 7), 7);
        ck("T66: running output ADD made no write", cap_ram(3), 0);
        axi_write(A_AAF_CTRL, 0x00020002);
        for (int c = 0; c < 32; c++) step();
        ck("T66: idle cleanup REMOVE succeeds",
           dmap_cmd("REMOVE-running-cleanup", CMD_REMOVE_AUDIO_MAPPINGS,
                    1, &rsc, &rco), 0);
    }

    //! The output side's own GET_AUDIO_MAP: SUCCESS, a well-formed 7.4.44.2
    //! response, and the single fixed subset it declares.
    void grade_get_audio_map_on_the_output_side() {
        std::vector<uint8_t> pl = {
            static_cast<uint8_t>(DT_SPO >> 8), static_cast<uint8_t>(DT_SPO), 0x00, 0x00,
            0x00, 0x00, 0x00, 0x00 };
        const uint16_t seq = t66_sq++;
        auto r = aecp_xact(CMD_GET_AUDIO_MAP, seq, pl);
        ck("T66: GET_AUDIO_MAP on the OUTPUT side answers SUCCESS",
           aecp_status(r), 0);
        ck("T66: ...as a well-formed 7.4.44.2 response",
           static_cast<long>(r.size() >= 50 && (r[15] & 0x0F) == 1
                  && (((static_cast<unsigned>(r[16]) & 7) << 8) | r[17])
                     == static_cast<unsigned>(24 + 8 * ((static_cast<unsigned>(r[46]) << 8) | r[47]))
                  && ((r[34] << 8) | r[35]) == seq), 1);
        ck("T66: OUTPUT mapping has one fixed subset",
           static_cast<long>((static_cast<unsigned>(r[44]) << 8) | r[45]), 1);
    }

    //! #584 (Milan v1.2 5.3.3.8): each STREAM_PORT_INPUT of this shape owns
    //! ONE mono AUDIO_CLUSTER. SPI 0's is the first TDM render channel and
    //! projects onto render key 2, the TDM lane's first key; SPI 1..7's are
    //! unrouted and project onto no key. Every edit is checked on the wire
    //! (dmap_cmd) and at the render RAM read port (ren_ram).
    void prove_every_input_port_owns_one_mono_cluster() {
        auto render_keys_but = [this](int key) {
            long driven = 0;
            for (int k = 0; k < 10; k++)
                if (k != key && ren_ram(k) != 0) driven++;
            return driven;
        };
        for (int p = 0; p < 8; p++) {
            char w[112];
            snprintf(w, sizeof w, "T66: SPI %d holds its power-on mapping, stream %d channel 0 on its one "
                     "cluster (#584)", p, p);
            ck(w, power_on_page_off(DT_SPI, static_cast<uint16_t>(p), static_cast<uint16_t>(p), 1), 0);
        }
        ck("T66: SPI 0's power-on mapping drives render key 2 = {en, avb 0.0}", ren_ram(2), 0x80);
        ck("T66: ...and no input port drives another render key", render_keys_but(2), 0);

        const int full_sc[8] = {0, 1, 2, 3, 4, 5, 6, 7};
        const int full_co[8] = {0, 1, 2, 3, 4, 5, 6, 7};
        ck("T66: a full eight-row input page past the port's one cluster refuses",
           dmap_cmd("ADD-input-full-page", CMD_ADD_AUDIO_MAPPINGS,
                    8, full_sc, full_co, 7, 0, 0, DT_SPI), 7);
        ck("T66: ...and leaves SPI 0's mapping", map_has(DT_SPI, 0, 0, 0, 0), 1);

        const int sc0 = 0;
        const int sc1 = 1;
        const int sc2 = 2;
        const int co0 = 0;
        const int co1 = 1;
        ck("T66: REMOVE of SPI 0's non-empty list SUCCEEDS",
           dmap_cmd("REMOVE-input-zero", CMD_REMOVE_AUDIO_MAPPINGS,
                    1, &sc0, &co0, 0, 0, 0, DT_SPI), 0);
        ck("T66: ...the page is empty", map_has(DT_SPI, 0, 0, 0, 0), 0);
        ck("T66: ...and render key 2 is cleared", ren_ram(2), 0);
        ck("T66: ADD of stream 0 channel 1 on SPI 0's cluster SUCCEEDS",
           dmap_cmd("ADD-input-zero", CMD_ADD_AUDIO_MAPPINGS,
                    1, &sc1, &co0, 0, 0, 0, DT_SPI), 0);
        ck("T66: ...render key 2 = {en, avb 0.1}", ren_ram(2), 0x81);
        ck("T66: ...and no other render key moves", render_keys_but(2), 0);
        ck("T66: cluster offset 1, past SPI 0's one cluster, refuses",
           dmap_cmd("ADD-input-past", CMD_ADD_AUDIO_MAPPINGS,
                    1, &sc1, &co1, 7, 0, 0, DT_SPI), 7);

        ck("T66: REMOVE of SPI 7's power-on mapping SUCCEEDS",
           dmap_cmd("REMOVE-input-high", CMD_REMOVE_AUDIO_MAPPINGS,
                    1, &sc0, &co0, 0, 7, 7, DT_SPI), 0);
        ck("T66: ADD of stream 7 channel 2 on SPI 7's unrouted cluster SUCCEEDS",
           dmap_cmd("ADD-input-high", CMD_ADD_AUDIO_MAPPINGS,
                    1, &sc2, &co0, 0, 7, 7, DT_SPI), 0);
        ck("T66: ...GET_AUDIO_MAP returns it", map_has(DT_SPI, 7, 7, 2, 0), 1);
        ck("T66: ...and the unrouted cluster drives no render key", render_keys_but(2), 0);
        ck("T66: ...render key 2 keeps SPI 0's mapping", ren_ram(2), 0x81);
        ck("T66: cluster offset 1, past SPI 7's one cluster, refuses",
           dmap_cmd("ADD-input-past7", CMD_ADD_AUDIO_MAPPINGS,
                    1, &sc2, &co1, 7, 7, 7, DT_SPI), 7);
        ck("T66: REMOVE of SPI 7's non-empty list SUCCEEDS",
           dmap_cmd("REMOVE-input-high2", CMD_REMOVE_AUDIO_MAPPINGS,
                    1, &sc2, &co0, 0, 7, 7, DT_SPI), 0);
        ck("T66: ...its page is empty", map_has(DT_SPI, 7, 7, 2, 0), 0);

        // the power-on maps back, as the sections after this one find them
        ck("T66: restore: SPI 0's channel 1 mapping removed",
           dmap_cmd("REMOVE-input-restore", CMD_REMOVE_AUDIO_MAPPINGS,
                    1, &sc1, &co0, 0, 0, 0, DT_SPI), 0);
        ck("T66: restore: SPI 0's power-on mapping back",
           dmap_cmd("ADD-input-restore", CMD_ADD_AUDIO_MAPPINGS,
                    1, &sc0, &co0, 0, 0, 0, DT_SPI), 0);
        ck("T66: restore: SPI 7's power-on mapping back",
           dmap_cmd("ADD-input-restore7", CMD_ADD_AUDIO_MAPPINGS,
                    1, &sc0, &co0, 0, 7, 7, DT_SPI), 0);
        ck("T66: ...SPI 0 and SPI 7 hold their power-on maps",
           power_on_page_off(DT_SPI, 0, 0, 1) + power_on_page_off(DT_SPI, 7, 7, 1), 0);
        ck("T66: ...and render key 2 = {en, avb 0.0} again", ren_ram(2), 0x80);
    }

    // ---- (B2) the Milan-mandatory set the demotion round landed ------
    // (Milan 5.4.2.21/2/1/2/10/23/24: REGISTER_UNSOLICITED_NOTIFICATION,
    //  LOCK_ENTITY, GET_STREAM_INFO, GET_AVB_INFO, GET_AS_PATH - wire
    //  truth through the REAL datapath servers: binding view, SRP nets,
    //  and the ownerless gPTP/clock-validity publication face.)
    void grade_the_milan_mandatory_command_set() {
        grade_the_unsolicited_notification_registration();
        prove_the_lock_entity_law_over_the_csr_map_writer();
        grade_the_milan_stream_and_gptp_getters();
    }

    // REGISTER (2021 format, flags 0) -> SUCCESS with flags echoed
    void grade_the_unsolicited_notification_registration() {
        std::vector<uint8_t> fl0(4, 0);
        uint16_t seq = t66_sq++;
        auto r = aecp_xact(0x0024, seq, fl0);
        ck("B2: REGISTER_UNSOLICITED_NOTIFICATION answers SUCCESS",
           aecp_status(r), 0);
        ck("B2: ...2021 format, flags echoed (cdl 16)",
           static_cast<long>(r.size() >= 42
                  && (((static_cast<unsigned>(r[16]) & 7) << 8) | r[17]) == 16
                  && r[38] == 0 && r[41] == 0), 1);
    }

    // Seed one physical output mapping. The CSR debug writer is a
    // non-ATDECC path, so Milan 5.4.2.27 and 5.4.2.28 require it to
    // remain immutable while LOCK_ENTITY is held, including its
    // protocol ownership row.
    void prove_the_lock_entity_law_over_the_csr_map_writer() {
        std::vector<uint8_t> r;
        uint16_t seq = 0;
        const int lock_sc = 0;
        const int lock_co = 0;
        ck("B2: lock test output mapping setup succeeds",
           dmap_cmd("ADD-lock-output", CMD_ADD_AUDIO_MAPPINGS,
                    1, &lock_sc, &lock_co, 0, 0, 1, DT_SPO), 0);
        // #584: SPI 0 owns one cluster, holding its power-on mapping (stream
        // 0 channel 0), so the 5.4.2.27/28 lock law is proven on that input
        // row too: the ADD is that mapping, idempotent.
        ck("B2: input mapping setup succeeds (#584)",
           dmap_cmd("ADD-lock-input", CMD_ADD_AUDIO_MAPPINGS,
                    1, &lock_sc, &lock_co, 0, 0, 0, DT_SPI), 0);

        // LOCK -> SUCCESS naming the taker; foreign LOCK -> ENTITY_LOCKED
        std::vector<uint8_t> lk(16, 0);
        seq = t66_sq++;
        r = aecp_xact(0x0001, seq, lk);
        ck("B2: LOCK_ENTITY takes (SUCCESS)", aecp_status(r), 0);
        ck("B2: ...locked_id = the taker",
           static_cast<long>(r.size() >= 50 && r[42] == r[26] && r[49] == r[33]), 1);
        ck("B2: legacy AECP_STAT0 exposes the live lock level",
           (axi_read(0x648) >> 16) & 1, 1);

        axi_write(A_CHMAP_CTRL2, 1);
        const uint32_t refused_before = (axi_read(0x90C) >> 16) & 0xFF;
        axi_write(A_CHMAP_SEL2, 0x100 | 8);
        axi_write(A_CHMAP_WORD2, 0);
        axi_write(A_CHMAP_SEL2, 0);
        axi_write(A_CHMAP_WORD2, 0);
        const uint32_t refused_after = (axi_read(0x90C) >> 16) & 0xFF;
        ck("B2: locked CSR map writes are both refused",
           refused_after - refused_before, 2);
        ck("B2: locked CSR write preserves physical output RAM",
           cap_ram(8), out_word(lock_co));
        ck("B2: locked CSR write preserves output protocol ownership",
           map_has(DT_SPO, 0, 1, lock_sc, lock_co), 1);
        ck("B2: locked CSR write preserves the input mapping (#584)",
           map_has(DT_SPI, 0, 0, lock_sc, lock_co), 1);
        ck("B2: ...and its render key", ren_ram(2), 0x80);

        // UNLOCK and prove the same local writes become effective.
        std::vector<uint8_t> ul(16, 0); ul[3] = 0x01;
        seq = t66_sq++;
        r = aecp_xact(0x0001, seq, ul);
        ck("B2: UNLOCK releases (SUCCESS, locked_id 0)",
           static_cast<long>(aecp_status(r) == 0 && r.size() >= 50
                  && r[42] == 0 && r[49] == 0), 1);
        ck("B2: legacy AECP_STAT0 clears after unlock",
           (axi_read(0x648) >> 16) & 1, 0);
        axi_write(A_CHMAP_SEL2, 0x100 | 8);
        axi_write(A_CHMAP_WORD2, 0);
        axi_write(A_CHMAP_SEL2, 0);
        axi_write(A_CHMAP_WORD2, 0);
        ck("B2: unlocked CSR write clears physical output RAM",
           cap_ram(8), 0);
        ck("B2: unlocked CSR write clears output protocol ownership",
           map_has(DT_SPO, 0, 1, lock_sc, lock_co), 0);
        ck("B2: unlocked CSR write clears the input mapping (#584)",
           map_has(DT_SPI, 0, 0, lock_sc, lock_co), 0);
        ck("B2: ...and its render key", ren_ram(2), 0);
        axi_write(A_CHMAP_CTRL2, 0);
        ck("B2: SPI 0's power-on mapping is put back",
           dmap_cmd("ADD-lock-input-back", CMD_ADD_AUDIO_MAPPINGS,
                    1, &lock_sc, &lock_co, 0, 0, 0, DT_SPI), 0);
        // ACQUIRE: the Milan 5.4.2.1 refusal, command echoed
        std::vector<uint8_t> aq(16, 0);
        seq = t66_sq++;
        r = aecp_xact(0x0000, seq, aq);
        ck("B2: ACQUIRE_ENTITY refuses NOT_SUPPORTED(11)",
           aecp_status(r), 11);
    }

    //! The Milan getters served straight out of the datapath: the stream's
    //! own info, the ownerless gPTP publication face, and the empty path.
    void grade_the_milan_stream_and_gptp_getters() {
        std::vector<uint8_t> r;
        uint16_t seq = 0;
        // GET_STREAM_INFO on STREAM_INPUT[0]: the Milan 80-byte body
        std::vector<uint8_t> gs = {0x00, 0x05, 0x00, 0x00};
        seq = t66_sq++;
        r = aecp_xact(0x000F, seq, gs);
        ck("B2: GET_STREAM_INFO answers the Milan response (cdl 68)",
           static_cast<long>(aecp_status(r) == 0
                  && (((static_cast<unsigned>(r[16]) & 7) << 8) | r[17]) == 68), 1);
        ck("B2: ...STREAM_FORMAT_VALID with the generated AAF format",
           static_cast<long>(r.size() >= 62 && (r[42] & 0x80) != 0
                  && r[46] == 0x02 && r[47] == 0x05), 1);

        // GET_AVB_INFO: ownerless gPTP fields + one class-A mapping
        std::vector<uint8_t> ga = {0x00, 0x09, 0x00, 0x00};
        seq = t66_sq++;
        r = aecp_xact(0x0027, seq, ga);
        ck("B2: GET_AVB_INFO answers SUCCESS with one msrp mapping",
           static_cast<long>(aecp_status(r) == 0
                  && (((static_cast<unsigned>(r[16]) & 7) << 8) | r[17]) == 36
                  && ((static_cast<unsigned>(r[56]) << 8) | r[57]) == 1
                  && r[58] == 0x06), 1);
        ck("B2: ...ownerless GM, pdelay, domain, and asCapable are zero",
           static_cast<long>(r.size() >= 58
                  && std::all_of(r.begin() + 42, r.begin() + 55,
                                 [](uint8_t b) { return b == 0; })
                  && (r[55] & 1u) == 0), 1);

        // GET_AS_PATH: ownerless means an empty path sequence.
        std::vector<uint8_t> gp = {0x00, 0x00, 0x00, 0x00};
        seq = t66_sq++;
        r = aecp_xact(0x0028, seq, gp);
        ck("B2: GET_AS_PATH answers the empty ownerless path",
           static_cast<long>(aecp_status(r) == 0
                  && (((static_cast<unsigned>(r[16]) & 7) << 8) | r[17]) == 16
                  && ((static_cast<unsigned>(r[40]) << 8) | r[41]) == 0), 1);

        // DEREGISTER: leave the registry clean for the rest of the leg
        seq = t66_sq++;
        r = aecp_xact(0x0025, seq, {});
        ck("B2: DEREGISTER answers SUCCESS", aecp_status(r), 0);
    }

    // ---- (C) live-audio proof, through the writer that is LEFT ------
    // keys 0/1 are talker 0's two wire channels at WIRE_CHANS = 2; the
    // TONE cluster is src 4, so the CSR window word is {en[15],
    // src[14:12] = 4} = 0xC000 and the RAM word it commits is 0x1400.
    // The RAM-side readback is still the oracle - the window is a
    // request, the RAM is the truth.
    void prove_the_csr_mapped_tone_reaches_the_wire() {
        axi_write(A_AAF_CTRL, 0x00020003);
        axi_write(A_CHMAP_CTRL2, 0x1);   // arm the fabric + the CSR port
        for (int k = 0; k < 2; k++) {
            axi_write(A_CHMAP_SEL2, 0x100 | k);
            axi_write(A_CHMAP_WORD2, 0xC000);
        }
        for (int c = 0; c < 3000; c++) step();
        ck("T66: tone landed at key 0 (RAM-side)", cap_ram(0), 0x1400);
        ck("T66: tone landed at key 1 (RAM-side)", cap_ram(1), 0x1400);
        axi_write(0x6DC, 0x1);           // TONE_CTRL[0] = pilot on
        for (int c = 0; c < 30000; c++) step();   // let the walk emit it
        // capture one talker-0 PDU: payload nonzero, L==R per event
        std::vector<uint8_t> cur; std::vector<uint32_t> smp;
        dut->m_axis_mac_tx_tready = 1;
        for (int c = 0; c < 200000 && smp.empty(); c++) {
            lo();
            if (dut->m_axis_mac_tx_tvalid && dut->m_axis_mac_tx_tready) {
                for (int l = 0; l < 8; l++)
                    if ((dut->m_axis_mac_tx_tkeep >> l) & 1)
                        cur.push_back((dut->m_axis_mac_tx_tdata >> (8*l))
                                      & 0xFF);
                if (dut->m_axis_mac_tx_tlast) {
                    size_t off = (cur.size() > 17 && cur[12] == 0x81
                                  && cur[13] == 0x00) ? 4 : 0;
                    if (cur.size() >= 86 + off && cur[12+off] == 0x22
                        && cur[13+off] == 0xF0 && cur[14+off] == 0x02
                        && ((cur[24+off] << 8) | cur[25+off]) == 0)
                        for (int s = 0; s < 12; s++) {
                            size_t o = 38 + off + 4*s;
                            smp.push_back((static_cast<uint32_t>(cur[o])   << 16) |
                                          (static_cast<uint32_t>(cur[o+1]) <<  8) |
                                           static_cast<uint32_t>(cur[o+2]));
                        }
                    cur.clear();
                }
            }
            hi();
        }
        int nz = 0; long lr_eq = 1;
        for (size_t s = 0; s + 1 < smp.size(); s += 2) {
            if (smp[s]) nz++;
            if (smp[s] != smp[s+1]) lr_eq = 0;
        }
        // 6 sample events; the 48-entry 1 kHz table crosses zero at
        // most once in any 6-consecutive-sample window
        ck("T66: CSR-mapped tone REACHES the wire (payload live)",
           static_cast<long>(smp.size() == 12 && nz >= 4), 1);
        ck("T66: tone pair carries L == R (the TONE contract)", lr_eq, 1);
        //! LEFT ARMED ON PURPOSE for [T67] - see its banner. With
        //! aecp_odmap_dyn_w tied off, CHMAP_CTRL[0] is the ONLY thing
        //! that can put the media_tick-paced crossbar in front of the
        //! packetizer, and [T67] measures that grid.
        ck("T66: the crossbar is left ARMED for T67", axi_read(0x900) & 1, 1);
    }
    #endif

    #ifdef AX8X8_TB
    //! one 6-sample PDU epoch on the media grid, in fabric cycles
    static constexpr long EPOCH_CYC = 12500;        // MILAN_CLK 100e6 x 6/48000

    // collect K consecutive talker-0 PDUs: end-cycle stamps + ts
    std::vector<std::pair<long, uint32_t>> collect_t0(int want) {
        std::vector<std::pair<long, uint32_t>> got;   // {cycle, ts}
        std::vector<uint8_t> cur;
        long c = 0;
        dut->m_axis_mac_tx_tready = 1;
        for (c = 0; c < 400000 && static_cast<int>(got.size()) < want; c++) {
            lo();
            if (dut->m_axis_mac_tx_tvalid && dut->m_axis_mac_tx_tready) {
                for (int l = 0; l < 8; l++)
                    if ((dut->m_axis_mac_tx_tkeep >> l) & 1)
                        cur.push_back((dut->m_axis_mac_tx_tdata >> (8*l))
                                      & 0xFF);
                if (dut->m_axis_mac_tx_tlast) {
                    size_t off = (cur.size() > 17 && cur[12] == 0x81
                                  && cur[13] == 0x00) ? 4 : 0;
                    if (cur.size() >= 86 + off && cur[12+off] == 0x22
                        && cur[13+off] == 0xF0 && cur[14+off] == 0x02
                        && ((cur[24+off] << 8) | cur[25+off]) == 0) {
                        // avtp_timestamp = AVTP hdr +12: frame 26+off
                        uint32_t ts =
                            (static_cast<uint32_t>(cur[26+off]) << 24) |
                            (static_cast<uint32_t>(cur[27+off]) << 16) |
                            (static_cast<uint32_t>(cur[28+off]) <<  8) |
                             static_cast<uint32_t>(cur[29+off]);
                        got.push_back({c, ts});
                    }
                    cur.clear();
                }
            }
            hi();
        }
        return got;
    }

    //! Nine consecutive PDUs: the 8-epoch span against the 50 ppm class
    //! bound, and the avtp_timestamp deltas against the live PHC rate.
    void grade_the_pdu_cadence_and_ts_deltas(long ns_cyc0) {
        auto p = collect_t0(9);
        ck("T67: talker 0 delivered 9 consecutive PDUs", static_cast<long>(p.size()), 9);
        if (p.size() == 9) {
            long span = p[8].first - p[0].first;
            long lim  = (8 * EPOCH_CYC) / 20000 + 1;     // the 50 ppm class
            long err  = span - 8 * EPOCH_CYC;
            if (err < 0) err = -err;
            printf("         span 8 epochs = %ld cycles (nominal %ld, err %ld)\n",
                   span, 8 * EPOCH_CYC, err);
            ck("T67: PDU cadence = 48 kHz on MILAN_CLK within 50 ppm",
               err <= lim, 1);
            long d_ok = 1;
            for (int i = 1; i < 9; i++) {
                long d = static_cast<long>(static_cast<uint32_t>(p[i].second - p[i-1].second));
                if (d != EPOCH_CYC * ns_cyc0) d_ok = 0;
                if (d != EPOCH_CYC * ns_cyc0)
                    printf("         ts delta %d = %ld ns (owed %ld)\n",
                           i, d, EPOCH_CYC * ns_cyc0);
            }
            ck("T67: ts deltas = PHC elapsed per epoch (12500 x INCR ns)",
               d_ok, 1);
            ck("T67: and NOT the t532 wire constant 123750",
               static_cast<long>(static_cast<uint32_t>(p[1].second - p[0].second)) == 123750, 0);
        } else { for (int k = 0; k < 3; k++) ck("T67 (skipped)", 0, 1); }
    }

    // PHC warp via the ARCHITECTED CSR: PTP_INCR 0x504 moved ->
    // the deltas move with it (latched from the live PHC, never
    // synthesized; a ts += CONST adder reddens exactly this check)
    void prove_the_phc_rewrite_moves_the_ts_deltas(uint32_t incr0) {
        axi_write(0x504, 0x10000000);        // 16.0 ns per PHC tick
        collect_t0(3);                       // flush epochs straddling it
        auto w = collect_t0(5);
        long w_ok = (w.size() == 5) ? 1 : 0;
        for (size_t i = 1; i < w.size(); i++) {
            long d = static_cast<long>(static_cast<uint32_t>(w[i].second - w[i-1].second));
            if (d != EPOCH_CYC * 16) w_ok = 0;
            if (d != EPOCH_CYC * 16)
                printf("         warp ts delta %zu = %ld ns (owed %ld)\n",
                       i, d, EPOCH_CYC * 16);
        }
        ck("T67: PTP_INCR rewrite moves the ts deltas (latch tracks PHC)",
           w_ok, 1);
        axi_write(0x504, incr0);             // restore the leg-entry PHC rate
    }

    // [T66]/[T67] cleanup: tone off, tone mappings cleared, crossbar
    // disarmed - keys 0/1 dark and the packetizer back on the declared
    // front-end path, which is the state [T68] below expects to find.
    //
    // REPOINTED with [T66]: this used to be a REMOVE_AUDIO_MAPPINGS, and
    // that opcode is NOT_IMPLEMENTED now, so an AECP cleanup would leave
    // the tone mapped while reporting nothing wrong. The CSR 0x900 window
    // is the writer that is left, and the RAM read-back is the proof the
    // cleanup actually happened rather than the proof a command was
    // accepted.
    void clean_up_the_t66_t67_tone_and_crossbar() {
        axi_write(0x6DC, 0x0);
        constexpr uint16_t A_CHMAP_CTRL3 = 0x900;
        constexpr uint16_t A_CHMAP_SEL3 = 0x904;
        constexpr uint16_t A_CHMAP_WORD3 = 0x908;
        for (int k = 0; k < 2; k++) {
            axi_write(A_CHMAP_SEL3, 0x100 | k);
            axi_write(A_CHMAP_WORD3, 0x0000);      // en = 0
        }
        for (int c = 0; c < 3000; c++) step();
        auto cap_ram3 = [&](int key) -> uint32_t {
            axi_write(0x904, 0x100 | key);
            axi_write(0x910, 1);
            for (int g = 0; g < 64; g++) if ((axi_read(0x910) & 1) == 0) break;
            uint32_t v = axi_read(0x914);
            if (((v >> 26) & 1) == 0) return 0xFFFFFFFFu;
            return v & 0x1FFF;
        };
        ck("T67: cleanup cleared tone key 0 (RAM-side)", cap_ram3(0), 0);
        ck("T67: cleanup cleared tone key 1 (RAM-side)", cap_ram3(1), 0);
        axi_write(A_CHMAP_CTRL3, 0x0);             // back to the front end
        ck("T67: crossbar disarmed again", axi_read(0x900) & 1, 0);
    }
    #endif

    void prove_the_media_grid_cadence_and_timestamp_tracking() {
        #ifdef AX8X8_TB
        // ==================================================================
        //  [T67] MEDIA-GRID CADENCE + TIMESTAMP TRACKING at the datapath
        //  level (t532 silicon 2026-08-09). The wire showed 123750 ns between
        //  6-sample PDUs - 48000 x 100/99 - where Milan 7.4 owes 125000 ns
        //  within +-50 ppm; 123750 = 6 x 2062.5 cycles x 10 ns and 2062.5 =
        //  99e6/48000, a media divider parameterized 99 MHz on a 100 MHz
        //  fabric. NOTHING at desk asserted the absolute rate (that is how it
        //  shipped), so this leg measures the SHIPPING grid end to end:
        //    * PDU-to-PDU spacing in fabric cycles over 8 epochs must equal
        //      8 x MILAN_CLK_FREQ_HZ x 6/48000 within the 50 ppm class bound
        //      (this build: 8 x 12500 exactly);
        //    * avtp_timestamp deltas must TRACK the PHC: equal to the PHC ns
        //      elapsed over those cycles at the LIVE PTP_INCR rate (read from
        //      0x504, Q8.24 - an earlier leg set 20 ns/tick), and after
        //      PTP_INCR is CSR-rewritten the deltas move with it - the
        //      integration half of the aaf [TSL] latch-not-adder pin.
        //  Runs on the [T66] tone stream: talker 0 framing continuously.
        //
        //  WHICH GRID IS UNDER TEST, AND WHY IT HAS TO BE SAID OUT LOUD NOW
        //  (2026-08-13). The packetizer drains ONE of two paths, chosen by
        //  `cap_xbar_live_w = aecp_odmap_dyn_w | cfg_chmap_enable`:
        //    * the CROSSBAR (KL_chan_map_capture), walked once per media_tick_p,
        //      i.e. MILAN_CLK_FREQ_HZ / 48000 = 2083.333 axis cycles per sample
        //      event and 12500 per 6-sample PDU - the grid this section measures;
        //    * the STATIC zero-fill path, paced by clk_audio_i / 512.
        //  Until the substitution `aecp_odmap_dyn_w` was a constant 1 on any
        //  shape that compiled the map machinery, so the crossbar was in circuit
        //  no matter what CHMAP_CTRL said and this section could not pick the
        //  wrong path. It is tied to 0 now, so CHMAP_CTRL[0] is the whole
        //  selector - and [T66] leaves it ARMED for exactly that reason.
        //  Running this section bypassed measures clk_audio/512, which every leg
        //  but obj_aclk clocks 1:1 with axis_clk: it reads 3072 cycles per PDU
        //  and looks like a 6x cadence defect that is really a harness artifact.
        //  (At the true 391/1591 divider the static path is 47,999.489 Hz,
        //  -10.6 ppm from media_tick - inside this section's 50 ppm bound - and
        //  obj_aclk is where that offset is measured directly.)
        //
        //  THE NCO'S OWN RATE IS UNDER TEST, SO THE ALIGNER IS HELD OUT
        //  (#629, D4 = A2-a). Since A2-a KL_media_grid_align steers the packet
        //  grid at INTERNAL too, onto the front end's frame marker. On this leg
        //  that marker is the 1:1 clk_audio artifact above (the I2S frame at
        //  axis/512, about 195 kHz), so the engaged loop pegs the grid at its
        //  +200 ppm authority, a harness clock rather than a defect. The audio
        //  clock is therefore held for this section: the aligner's feed
        //  watchdog (4 silent frame periods) disengages it, the NCO free-runs
        //  at MILAN_CLK_FREQ_HZ / 48000 exactly as before A2-a, and every
        //  assertion below stands unchanged. obj_aclk grades the engaged grid
        //  at the true ratio.
        // ==================================================================
        printf("-- [T67] media-grid cadence + avtp_timestamp PHC tracking --\n");
        audio_held = true;
        for (int c = 0; c < 4 * EPOCH_CYC; c++) { lo(); hi(); }
        ck("T67: the held audio clock disengaged the grid aligner (dead feed)",
           static_cast<long>(dut->rootp->milan_datapath__DOT__mga_engaged_w), 0);
        // the LIVE PHC rate (Q8.24 integer-ns; the ptp leg set 20 ns/tick)
        uint32_t incr0 = axi_read(0x504);
        long ns_cyc0 = static_cast<long>(incr0 >> 24);
        ck("T67: PTP_INCR is a whole-ns rate (Q8.24 frac 0)",
           incr0 & 0xFFFFFF, 0);
        grade_the_pdu_cadence_and_ts_deltas(ns_cyc0);
        prove_the_phc_rewrite_moves_the_ts_deltas(incr0);
        audio_held = false;
        clean_up_the_t66_t67_tone_and_crossbar();
        #endif
    }

    #ifdef LOOPBACK_TB
    // paced RX: one 6-sample 2ch PDU per 12500 cycles (the media rate),
    // ch0 samples globally DISTINCT: PDU k sample s = tuple(48k + 4s)
    std::vector<uint64_t> rx_pdu_beats(uint8_t seq, uint8_t seed) {
        static std::vector<uint64_t> beats;
        const uint8_t* f = mkaaf(sidB, seq, 2, seed);
        beats.clear();
        for (size_t bt = 0; bt < (86 + 7) / 8; bt++) {
            uint64_t v = 0;
            for (int j = 0; j < 8; j++)
                if (bt*8 + j < 86) v |= static_cast<uint64_t>(f[bt*8+j]) << (8*j);
            beats.push_back(v);
        }
        return beats;
    }

    //! the 24-bit sample a consecutive byte triple encodes on the wire
    uint32_t tuple24(int b0) {
        return (static_cast<uint32_t>(static_cast<uint8_t>(b0))     << 16)
             | (static_cast<uint32_t>(static_cast<uint8_t>(b0 + 1)) <<  8)
             |  static_cast<uint32_t>(static_cast<uint8_t>(b0 + 2));
    }

    // ACCEPTANCE WARM-UP, not graded: stream 1 has been dark since
    // task #65 (T66/T67 ran the tone), so the RX monitor's re-lock /
    // re-accept eats the first PDUs UPSTREAM of the crossbar - the
    // depacketizer forwards nothing and the queue honestly starves.
    // That behaviour belongs to the monitor's own legs and counters;
    // THIS leg grades the LOOP SOURCE's pacing, so it measures on a
    // stream the depacketizer is already forwarding. The warm-up
    // payload family is seed 0xE2 + 4j: every sample's top byte is
    // 2 mod 4, while every graded ramp value's is 0 mod 4 - residue
    // and ramp are distinguishable BY CONSTRUCTION for the stripper.
    void warm_up_the_loop_stream_acceptance() {
        std::vector<uint64_t> beats; size_t bi = 0; int fed = 0;
        for (long c = 0; c < 6 * 12500L; c++) {
            if (c % 12500 == 0 && fed < 6) {
                beats = rx_pdu_beats(static_cast<uint8_t>(140 + fed),
                                     static_cast<uint8_t>(0xE2 + 4 * fed));
                bi = 0; fed++;
            }
            //! WIRE-PACED beats (one 8-byte beat per 8 cycles, the GbE
            //! byte rate): the accept verdict is a multi-cycle serial
            //! walk and the depacketizer drops a frame whose verdict
            //! misses its tlast - real frames last >= 88 byte-times, a
            //! 1-beat-per-cycle firehose is 8x faster than any wire
            //! and starves the verdict window instead of the DUT
            if (bi < beats.size() && (c & 7) == 0) {
                dut->s_axis_mac_rx_tdata  = beats[bi];
                dut->s_axis_mac_rx_tkeep  = 0xFF;
                dut->s_axis_mac_rx_tvalid = 1;
                dut->s_axis_mac_rx_tlast  = (bi == beats.size()-1);
            } else {
                dut->s_axis_mac_rx_tvalid = 0;
                dut->s_axis_mac_rx_tlast  = 0;
            }
            lo();
            bool wacc = dut->s_axis_mac_rx_tvalid
                        && dut->s_axis_mac_rx_tready;
            hi();
            if (wacc) bi++;
        }
        dut->s_axis_mac_rx_tvalid = 0;
    }

    // drive M paced PDUs while capturing talker-0 ch0 output
    void drive_the_paced_ramp_and_capture(int M,
                                          std::vector<uint32_t>& emitted) {
        std::vector<uint8_t> cur;
        std::vector<uint64_t> beats; size_t bi = 0; int fed = 0;
        dut->m_axis_mac_tx_tready = 1;
        for (long c = 0; c < static_cast<long>(M) * 12500 + 40000; c++) {
            if (c % 12500 == 0 && fed < M) {
                // seq continues the warm-up run (146 onward): the graded
                // window must not open on a seq-mismatch of its own
                beats = rx_pdu_beats(static_cast<uint8_t>(146 + fed),
                                     static_cast<uint8_t>(48 * fed));
                fed++; bi = 0;
            }
            //! wire-paced beats - same rule as the warm-up loop above
            if (bi < beats.size() && (c & 7) == 0) {
                dut->s_axis_mac_rx_tdata  = beats[bi];
                dut->s_axis_mac_rx_tkeep  = 0xFF;
                dut->s_axis_mac_rx_tvalid = 1;
                dut->s_axis_mac_rx_tlast  = (bi == beats.size()-1);
            } else {
                dut->s_axis_mac_rx_tvalid = 0;
                dut->s_axis_mac_rx_tlast  = 0;
            }
            lo();
            bool in_acc = dut->s_axis_mac_rx_tvalid
                          && dut->s_axis_mac_rx_tready;
            if (dut->m_axis_mac_tx_tvalid && dut->m_axis_mac_tx_tready) {
                for (int l = 0; l < 8; l++)
                    if ((dut->m_axis_mac_tx_tkeep >> l) & 1)
                        cur.push_back((dut->m_axis_mac_tx_tdata >> (8*l))
                                      & 0xFF);
                if (dut->m_axis_mac_tx_tlast) {
                    size_t off = (cur.size() > 17 && cur[12] == 0x81
                                  && cur[13] == 0x00) ? 4 : 0;
                    if (cur.size() >= 86 + off && cur[12+off] == 0x22
                        && cur[13+off] == 0xF0 && cur[14+off] == 0x02
                        && ((cur[24+off] << 8) | cur[25+off]) == 0)
                        for (int s = 0; s < 12; s += 2) {
                            size_t o = 38 + off + 4*s;
                            emitted.push_back(
                                (static_cast<uint32_t>(cur[o])   << 16) |
                                (static_cast<uint32_t>(cur[o+1]) <<  8) |
                                 static_cast<uint32_t>(cur[o+2]));
                        }
                    cur.clear();
                }
            }
            hi();
            if (in_acc) bi++;
        }
        dut->s_axis_mac_rx_tvalid = 0;
    }

    //! Membership, order, duplicates and skips of the loop output against
    //! the ramp the listener received, and the starved tail after it.
    void grade_the_loop_sequence_fidelity(std::vector<uint32_t>& emitted,
                                          const std::vector<uint32_t>& expect,
                                          long lbq_skip0) {
        // strip the pre-ramp residue: silence fill (legal 5.3.7.3) and the
        // warm-up family (top byte 2 mod 4, disjoint from the ramp's
        // 0 mod 4). FIFO order guarantees no warm-up sample can appear
        // after the first ramp sample, so a leading strip is exact.
        while (!emitted.empty() && (emitted.front() == 0
                || ((emitted.front() >> 16) & 3) == 2))
            emitted.erase(emitted.begin());
        ck("T68: loop output collected against the paced ramp",
           emitted.size() >= 24, 1);

        // walk the expected sequence: membership, order, dups, skips. The
        // graded window ends the moment the whole ramp has been matched:
        // the feed stopped there, so everything after it is the queue law's
        // honest starved tail - it must be a pure repeat of the LAST sample
        // (the bounded-slip rule), graded separately below.
        long dups = 0;
        long skips = 0;
        long alien = 0;
        long order_ok = 1;
        long tail_bad = 0; size_t matched = 0;
        {
            size_t p = 0; long last = -1;
            for (uint32_t v : emitted) {
                if (p == expect.size()) {
                    if (v != expect.back()) tail_bad++;
                    continue;
                }
                size_t q = p;
                while (q < expect.size() && expect[q] != v) q++;
                if (q == expect.size()) {
                    if (last >= 0 && v == expect[last]) { dups++; continue; }
                    // not ahead of the cursor: behind it = reordering
                    bool behind = false; size_t b = 0;
                    for (; b < p; b++) if (expect[b] == v) { behind = true; break; }
                    if (behind) order_ok = 0; else alien++;
                    continue;
                }
                skips += static_cast<long>(q - p);
                last = static_cast<long>(q); p = q + 1;
            }
            matched = p;
        }
        printf("         emitted %zu ch0 samples vs %zu sent: "
               "%ld dup, %ld skipped, %ld alien, %ld bad tail\n",
               emitted.size(), expect.size(), dups, skips, alien, tail_bad);
        ck("T68: every loop sample is one the listener received", alien, 0);
        ck("T68: received order is preserved (no reordering)", order_ok, 1);
        #ifdef LB_SEQ_FIXED
        // the paced-replay law (0x0036 queue rework): every received sample
        // exactly once, in order, and the post-feed tail repeats the final
        // sample only. The pre-rework latest-sample hold measured 76 dup /
        // 56 skip on this very ramp (the audible defect C stair).
        ck("T68: ZERO duplicated samples through the loop", dups, 0);
        ck("T68: ZERO skipped samples through the loop", skips, 0);
        ck("T68: the WHOLE ramp came through", static_cast<long>(matched),
           static_cast<long>(expect.size()));
        ck("T68: post-feed tail = the final sample repeated (bounded slip)",
           tail_bad, 0);
        //! the module's own drop evidence agrees: rate-matched pacing never
        //! filled a queue, so drop-oldest never fired anywhere
        ck("T68: queue skip counter delta 0 over the paced window",
           static_cast<long>(dut->rootp->milan_datapath__DOT__lb_skip_cnt_w) - lbq_skip0,
           0);
        #endif
    }
    #endif

    void prove_the_loop_source_sequence_fidelity() {
        #ifdef LOOPBACK_TB
        // ==================================================================
        //  [T68] LOOP SOURCE SEQUENCE FIDELITY - the stair-step measurement
        //  (user audio capture 2026-08-09: direct reception clean at ppm-
        //  class, loop reception 9895 glitches/s on the 6-sample PDU lattice
        //  with 8000 +/- 1000 Hz sidebands). Mechanism, in this RTL: the LOOP
        //  bucket is a LATEST-SAMPLE hold (loop_pair_r) - each received PDU
        //  bursts 6 samples per channel into it at wire speed, the media-tick
        //  walk then reads it 6 times before the next PDU, so the wire gets
        //  ~6 copies of each block's LAST sample and skips the other 5: a
        //  duplicate+skip stair on exactly the measured lattice. That WAS the
        //  documented slip policy doing what it says - correct for the
        //  once-per-sample front-end sources, WRONG for the bursty PDU
        //  source. VERSION 0x0036 landed the fix: a per-pair elastic queue
        //  (depth 8 = one PDU + margin) popped once per media tick - paced,
        //  in-order sequence replay with honest bounded slip (empty tick =
        //  repeat last + dup counted, full push = drop OLDEST + skip
        //  counted; both ZERO at lock). LB_SEQ_FIXED (the Makefile defines
        //  it for this leg) asserts that law; the pre-fix stair measured
        //  76 dup / 56 skip on this ramp.
        // ==================================================================
        printf("-- [T68] loop sequence fidelity vs a paced RAMP --\n");
        constexpr uint16_t A_CHMAP_CTRL = 0x900;
        constexpr uint16_t A_CHMAP_SEL = 0x904;
        constexpr uint16_t A_CHMAP_WORD = 0x908;
        const int LB_SID = 1;                // sidB is stream 1
        const int M = 10;                    // paced PDUs (60 ch0 samples)

        // talker 0's pair <- LOOP {stream 1, pair 0} via the debug window
        // (the AECP path is [T66]'s; this shape's generated LOOP templates
        // are en=0 = not-fabric-backed, so the canonical programmer rightly
        // refuses them and the bring-up window is the honest way in)
        axi_write(A_CHMAP_CTRL, 0x1);
        for (int k = 0; k < 2; k++) {
            axi_write(A_CHMAP_SEL, 0x100 | k);
            axi_write(A_CHMAP_WORD, static_cast<uint32_t>(0x8000 | (5 << 12)
                                               | ((k & 1) << 8)
                                               | (LB_SID << 4) | 0));
        }
        warm_up_the_loop_stream_acceptance();
        // the queue's own drop-oldest evidence, graded by DELTA over the
        // paced window below (dup stays un-graded here: OTHER fed pairs
        // starve legitimately while only stream 1 is fed)
        long lbq_skip0 =
            static_cast<long>(dut->rootp->milan_datapath__DOT__lb_skip_cnt_w);
        // expected ch0 sequence: 6 per PDU (payload samples 0,2,..,10)
        std::vector<uint32_t> expect;
        for (int k = 0; k < M; k++)
            for (int s = 0; s < 12; s += 2)
                expect.push_back(tuple24(48*k + 4*s));
        std::vector<uint32_t> emitted;
        drive_the_paced_ramp_and_capture(M, emitted);
        grade_the_loop_sequence_fidelity(emitted, expect, lbq_skip0);

        // parting state = the loop leg's: keys dark, window disarmed
        for (int k = 0; k < 2; k++) {
            axi_write(A_CHMAP_SEL, 0x100 | k);
            axi_write(A_CHMAP_WORD, 0x0000);
        }
        axi_write(A_CHMAP_CTRL, 0x0);
        #endif
    }

    // ==================================================================
    //  DELETED 2026-08-13: THE SRP FABRIC LAUNCH STAGE CYCLE CONTRACT.
    //
    //  Its whole subject is gone. The block graded the launch pipeline of
    //  hdl/ieee8021q/srp/ - the fabric provisioner's requester vectors
    //  (aafsrp_req_r / lsnsrp_req_r / crf_srp_req_r), the pick/capture
    //  stages (srp_fab_pv_r / srp_fab_qv_r / srp_fab_own_r) and the
    //  KL_lwsrp_ctx attribute-row RAM (valid_r / row_fresh_w / sid_r) -
    //  plus the `qkill' fault-injection round that made a 0x800 window
    //  commit race an in-flight fabric capture for the same row.
    //
    //  hdl/ieee8021q/srp/ is DELETED in full. SRP is the protocol
    //  processor's now: it declares Talker Advertise and Listener Ready
    //  itself and publishes the result on the class-D face, and
    //  milan_datapath ties srp_ctx_gnt_w / srp_ctx_rd_* to zero. There is
    //  no attribute-row table, no provisioner, no arbiter and no
    //  fabric-vs-software row ownership to arbitrate, so there is no new
    //  witness to repoint any of these 25 checks at: the +1 landing rule,
    //  the row_fresh coherence rule, the one-write-per-retire ledger, the
    //  no-adjacent-writes serialisation rule and the qkill precedence rule
    //  are statements about logic that no longer exists.
    // ==================================================================
    void prove_the_steerable_media_grid_wiring() {
        // ------------------------------------------------------------------ //
        //  MEDIA GRID (VERSION 0x0041): one steerable fabric grid.
        //
        //  These are WIRING claims, deliberately. tb/verilator/media_nco already
        //  grades KL_media_nco's arithmetic to 0.01 ppm against a closed form and
        //  nothing here re-proves that. What only the whole datapath can show is
        //  that media_tick_p really comes OUT of the NCO and that clock_source =
        //  INTERNAL really pins the trim to zero - wiring a parameter typo could
        //  break silently while every ppm check in the tree stayed green.
        // ------------------------------------------------------------------ //
        //  0x0042: the slot-indexed physical bucket must actually be fed.
        //  Until this round milan_datapath tied .tdm_pair_valid_i to 1'b0, so
        //  every capture pair landed in the SINGLE-pair I2S hold and a
        //  physical cluster past channel 1 could never be backed on any shape.
        //  The crossbar's TDM pair strobe (tdm_pair_valid_i) pulsing is the
        //  sharpest available proof that the feed exists: restore the tie-off
        //  and it never pulses. It is the port, not the frame bank behind it
        //  (tdm_frame_r since #617): a bank written with zeros looks the same
        //  whether or not a feed is wired.
        long tdm_written = 0;

        long ticks = 0;
        long gate_bad = 0;
        long cmd_bad = 0;
        walk_the_media_grid_for_one_window(ticks, tdm_written,
                                           gate_bad, cmd_bad);
        printf("  [i]    media grid: %ld ticks in %ld clocks (want %ld +/-1)\n",
               ticks, GRID_CLK, GRID_WANT);
        //  WHAT THIS LEG CANNOT CHECK: alignment between the media grid and
        //  the TDM word clock - and the reason is blunter than the earlier
        //  version of this comment claimed.
        //
        //  CORRECTED 2026-08-10. This used to say the cause was clk_audio_i being
        //  toggled 1:1 with axis_clk, so fsync came out near 195 kHz instead
        //  of 48. That was wrong: on obj_nxn and obj_nxn8 AUDIO_IF_SLOTS_P is
        //  0, so the g_aif_i2s branch is taken and milan_datapath.sv:694 ties
        //  `tdm_fsync_o = 1'b0`. There is no fsync HERE AT ALL, at any clock
        //  rate. What runs at clk_audio/512 on these legs is i2s_lrck_o.
        //  Pointing the gap at the ratio sent the work at the wrong signal.
        //
        //  The alignment question belongs to obj_ax1x1, the leg that
        //  elaborates the shipping solo TDM8 master - and since 2026-08-10 that
        //  leg drives clk_tdm_i and checks the master is live (see
        //  sim_main.cpp). What is STILL absent there is the RATIO: both
        //  clk_audio_i and clk_tdm_i are toggled at the axis rate, so the
        //  exact 391/1591 divider plan that puts fsync at 47,999.4893 Hz
        //  against a 48,000.0000 Hz grid - -10.6393 ppm, one whole sample of
        //  slip every 1.9582 s = 195,815,385 axis cycles - is not modelled.
        //
        //  That is why the grid is brought out on AX7101 J11.9
        //  (media_lrclk_o, a 50% square at fs/2) beside tdm_fsync_o on J11.8:
        //  the requirement is that the two stay ALIGNED, and a two-channel
        //  probe is today the only instrument that can say whether they do.
        printf("  [i]    0x0041 grid: fsync-vs-grid ALIGNMENT is modelled and "
               "graded where the ratio exists: obj_aclk drives the true "
               "391/1591 plan and proves the accepted INTERNAL drift AND the "
               "#74 aligned-under-CRF close (KL_media_grid_align). The "
               "silicon counterpart stays J11.8 against J11.9.\n");
        grade_the_media_grid_wiring(ticks, tdm_written, gate_bad, cmd_bad);
    }

    //  6250 clocks == 3 samples EXACTLY at 100 MHz / 48 kHz (the Bresenham
    //  walks 2083, 2083, 2084), so a whole multiple of it makes the
    //  expected count exact arithmetic rather than a rounding. The window
    //  still starts at an arbitrary phase, hence the +/-1.
    static constexpr long GRID_CLK  = 625000;   // 300 samples exactly
    static constexpr long GRID_WANT = 300;

    //! One GRID_CLK window walked cycle by cycle, counting the media ticks,
    //! the slot-indexed capture feed's pulses, and the cycles on which the
    //! servo gate disagreed with the selection or a disengaged aligner left a
    //! command on the NCO's trim port.
    void walk_the_media_grid_for_one_window(long& ticks, long& tdm_written,
                                            long& gate_bad, long& cmd_bad) {
        auto* rp = dut->rootp;

        //  the servo command the datapath hands the NCO, and the gate that
        //  decides whether the grid may follow it. The CONVERSION (sign and
        //  rescale) now lives inside KL_media_nco where tb/verilator/media_nco
        //  sweeps it; what belongs here is the WIRING - is the servo's
        //  published field really what reaches the NCO, and is the gate really
        //  the clock-source selection.
        auto servo16 = [&]() -> long {
            const unsigned long raw = rp->milan_datapath__DOT__mnco_servo_trim_w & 0xFFFFul;
            return (raw & 0x8000ul) ? static_cast<long>(raw) - 0x10000L : static_cast<long>(raw);
        };
        auto stat16 = [&]() -> long {
            const unsigned long raw = (rp->milan_datapath__DOT__mcsrv_stat_w >> 16) & 0xFFFFul;
            return (raw & 0x8000ul) ? static_cast<long>(raw) - 0x10000L : static_cast<long>(raw);
        };
        for (long c = 0; c < GRID_CLK; c++) {
            step();
            if (rp->milan_datapath__DOT__chan_map_capture__DOT__tdm_pair_valid_i)
                tdm_written++;
            const bool mt = rp->milan_datapath__DOT__media_tick_p != 0;
            if (mt) ticks++;

            //  The gate must BE the clock-source selection, every cycle -
            //  and that selection is LIVE since #74 (media_clk_resolve).
            //  #629 A2-a: the gate is "a source is decoded", INTERNAL or a
            //  followed one, so it is the OR of the two registered verdicts;
            //  an index outside the table still holds it low.
            if (rp->milan_datapath__DOT__mnco_servo_en_w !=
                (rp->milan_datapath__DOT__int_clk_selected_r |
                 rp->milan_datapath__DOT__follow_sel_r)) gate_bad++;
            //  and a disengaged align loop must leave NO residual command on
            //  the NCO's trim port: the loop (#74 - the NCO's command source
            //  now; the MMCM slice is the MMCM's alone) drives 0 until a
            //  frame engages it (no feed on most legs here)
            if (!rp->milan_datapath__DOT__mga_engaged_w && servo16() != 0)
                cmd_bad++;
        }
    }

    //! ...and what that window proves about the wiring.
    void grade_the_media_grid_wiring(long ticks, long tdm_written,
                                     long gate_bad, long cmd_bad) {
        auto* rp = dut->rootp;
        //  vacuity guard first: a grid stuck low would make every "== 0"
        //  check below pass for the wrong reason
        ck("0x0041 grid: media_tick_p actually ticks (vacuity guard)",
           ticks > 0, 1);
        ck("0x0041 grid: rate is 48 kHz on the milan clock",
           (ticks >= GRID_WANT - 1 && ticks <= GRID_WANT + 1), 1);
        //  The steering WIRING. Both of these are falsifiable regardless of
        //  whether the servo ever moves, which the earlier "trim == 0 while
        //  INTERNAL" formulation was not: with clock_source = INTERNAL the
        //  servo sits at u = 0, so gated and ungated were both zero and
        //  deleting the gate left the suite green. Grading the GATE itself
        //  rather than its arithmetic consequence removes that blind spot -
        //  and the sign/rescale it used to stand in for is now swept directly
        //  by tb/verilator/media_nco (13 servo commands x 2 clock shapes).
        printf("  [i]    physical bucket: the slot-indexed feed pulsed %ld times "
               "in %ld cycles\n", tdm_written, GRID_CLK);
        ck("0x0042 phys: the slot-indexed capture bucket IS fed (was tied off)",
           tdm_written > 0, 1);

        ck("0x0041 grid: the NCO's servo gate IS the live selection verdict",
           gate_bad, 0);
        ck("0x0041 grid: INTERNAL engages the grid aligner (#629 A2-a)",
           rp->milan_datapath__DOT__mnco_servo_en_w, 1);

        //  the old "WHICH slice feeds the NCO" question is CLOSED BY
        //  REDESIGN (#74): the slice feeds nothing but the CSR - it is the
        //  MMCM's own command, graded NON-ZERO under real CRF stimulus at
        //  clock_source=CRF by obj_aclk's [CRF] phase - and the NCO follows
        //  the physical grid through KL_media_grid_align instead. What this
        //  leg still owns is the disengaged half:
        ck("0x0041 grid: a disengaged aligner leaves no residual trim on the "
           "NCO port", cmd_bad, 0);
    }

    int report() const {
        printf("--------------------------------------------------------------\n");
        printf("checks: %ld   failures: %ld\n", checks, fails);
        printf("RESULT: %s\n", fails ? "FAIL" : "PASS");
        return fails ? 1 : 0;
    }
};

int NxnDatapathHarness::run() {
    const milan::tb::Model<Vmilan_datapath> model;
    dut = model.get();

    printf("=== milan_datapath NxN integration (N_STREAMS=%d, P12) ===\n",
           kNstreamsTb);
    bring_the_datapath_out_of_reset();
    prove_the_identity_and_provision_the_entity_id();
    prove_aecp_is_held_until_the_restore();
    if (prove_the_shipped_descriptor_image_enumerates()) return fails ? 1 : 0;
    prove_the_dynamic_map_store_starts_empty();
    provision_listeners_one_and_two_through_the_window();
    prove_the_index_zero_alias_protection();
    count_the_tagged_aaf_frames_per_stream();
    probe_the_rx_parser_at_width_n();
    prove_the_per_stream_counter_isolation();
    prove_a_seq_gap_moves_only_its_own_stream();
    grade_get_counters_against_the_csr_window();
    grade_get_audio_map_against_the_chmap_readback();
    provision_the_talker_context_words();
    prove_the_route_abi_retired_render_and_null();
    prove_the_talker_arming_terms_above_index_zero();
    prove_the_silence_fill_of_an_armed_sourceless_talker();
    prove_the_domain_adopt_tag_words();
    prove_n_wide_routing_by_index();
    prove_the_entry_zero_alias_survives_window_writes();
    prove_the_crf_media_clock_output_talker_context();
    prove_the_crf_media_clock_output_is_sr_class_a();
    prove_the_rx_to_talker_loopback_lane();
    prove_the_dynamic_map_add_and_remove_through_crossbar_ram();
    prove_the_media_grid_cadence_and_timestamp_tracking();
    // Milan 5.4.5 on the wire (issue #69): every shape, after the image is
    // served and the registry has been left clean by the sections above.
    notify_section(false);
    prove_the_loop_source_sequence_fidelity();
    prove_the_steerable_media_grid_wiring();
    prove_one_stream_bound_to_several_inputs();

    return report();
}

}  // namespace

int main(int argc, char** argv) {
    Verilated::commandArgs(argc, argv);
    NxnDatapathHarness harness;
#ifdef STREAM_COUNTERS_TB
    return harness.stream_counter_probe();
#else
    return harness.run();
#endif
}
