// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// sim_main.cpp - the packet-mailbox fabric skeleton (KL_mbx and its leaves),
// graded through one bus adapter per build (#665 lane F0).
//
// Built twice from this file: HOST_P=0 reaches the window through KL_mbx_wb,
// HOST_P=1 through KL_mbx_axil, and every check of suite.hpp runs on both.
// The AXI4-Lite build then runs the adapter's own handshake checks
// (axil_checks.hpp), which a Wishbone host has no counterpart for.
// The same checks run on the firmware's host model (the host test's model
// arm), so the RTL and the model answer to one set of expectations.
// `make run-if2` builds this file again against the two-interface variant of
// the contract (lane FC), for the per-interface own-MAC checks. The
// bound-talker table's timing checks (lane F3 round 3) run on every build
// here and never on the model, whose frames arrive whole, and so do the
// held record's (#917), with a refill placed at each clock around its header
// writes, and the receive side's and the register read's (#870), last, over
// every clock the checks before them ran. `make run-wrap` builds it with the
// mailbox inside the control host interface wrapper (#1096), and
// MBX_TB_WRAPPED=1 says so in the tally's label. `make run-entries` builds it
// with fewer source and sink entries (#1431): MBX_TB_SOURCES and MBX_TB_SINKS
// are the numbers the top got, from the recipe and never from the mailbox.

#include <cstdio>

#include "../../common/verilator_harness.hpp"
#include "Vtb_mbx_top.h"
#include "axil_checks.hpp"
#include "bench.hpp"
#include "suite.hpp"
#include "verilated.h"

#ifndef MBX_TB_WRAPPED
#define MBX_TB_WRAPPED 0
#endif
#ifndef MBX_TB_SOURCES
#define MBX_TB_SOURCES MBX_N_PUB_SOURCES
#endif
#ifndef MBX_TB_SINKS
#define MBX_TB_SINKS MBX_N_PUB_SINKS
#endif

int main(int argc, char** argv) {
    Verilated::commandArgs(argc, argv);
    const milan::tb::Model<Vtb_mbx_top> model;
    const unsigned host = argc > 1 && argv[1][0] == '1' ? 1u : 0u;
    // a variant of more interfaces (make run-if2) says so in its tally's label
    const char* const bus = host == 0 ? (MBX_TB_WRAPPED ? "KL_chi_top, Wishbone" : "Wishbone")
                                      : (MBX_TB_WRAPPED ? "KL_chi_top, AXI4-Lite" : "AXI4-Lite");
    char label[64];
    if (MBX_TB_SOURCES != MBX_N_PUB_SOURCES || MBX_TB_SINKS != MBX_N_PUB_SINKS) {
        std::snprintf(label, sizeof label, "mbx (%s host, %u sources, %u sinks)", bus,
                      static_cast<unsigned>(MBX_TB_SOURCES), static_cast<unsigned>(MBX_TB_SINKS));
    } else if (MBX_N_IF == 1) {
        std::snprintf(label, sizeof label, "mbx (%s host)", bus);
    } else {
        std::snprintf(label, sizeof label, "mbx (%s host, %u interfaces)", bus, static_cast<unsigned>(MBX_N_IF));
    }
    milan::tb::Checker check{label};
    mbx_tb::Bench bench(model.get(), host, MBX_TB_SOURCES, MBX_TB_SINKS);
    mbx_tb::Suite<mbx_tb::Bench> suite(bench, check);
    suite.run();
    const auto entries_before = check.checks();
    suite.run_missing_entries();
    if (check.checks() > entries_before) {
        std::printf("[CASE] MissingEntries\n");
    }
    const auto bound_before = check.checks();
    suite.run_bound_timing();
    if (check.checks() > bound_before) {
        std::printf("[CASE] BoundTiming\n");
    }
    const auto tx_before = check.checks();
    suite.run_tx_timing();
    if (check.checks() > tx_before) {
        std::printf("[CASE] TxTiming\n");
    }
    const auto event_before = check.checks();
    suite.run_event_timing();
    if (check.checks() > event_before) {
        std::printf("[CASE] EventTiming\n");
    }
    const auto room_before = check.checks();
    suite.run_room_timing();
    if (check.checks() > room_before) {
        std::printf("[CASE] RoomTiming\n");
    }
    const auto face_before = check.checks();
    suite.run_face_timing();
    if (check.checks() > face_before) {
        std::printf("[CASE] FaceTiming\n");
    }
    const auto hold_before = check.checks();
    suite.run_hold_timing();
    if (check.checks() > hold_before) {
        std::printf("[CASE] HoldTiming\n");
    }
    const auto read_before = check.checks();
    suite.run_read_timing();
    if (check.checks() > read_before) {
        std::printf("[CASE] ReadTiming\n");
    }
    if (host == 1) {
        mbx_tb::AxilChecks axil(bench, check);
        const auto axil_before = check.checks();
        axil.run();
        if (check.checks() > axil_before) {
            std::printf("[CASE] AxilHandshake\n");
        }
    }
    return check.report();
}
