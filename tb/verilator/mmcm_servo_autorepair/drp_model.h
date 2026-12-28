// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// Behavioral MMCME2_ADV DRP-slave model for the auto_repair REPAIR-path
// harness. Mirrors tb/verilator/mmcm_servo/mmcm_model.h (same DEN/DWE/DRDY
// handshake, same 12-PSCLK PSDONE, same reset/relock physics) and adds a
// per-write TRANSACTION LOG so the harness can assert the EXACT DRP
// read-modify-write sequence the servo emits during a repair.
//
//  DRP side (DCLK = the servo clk): DEN latches {DADDR, DWE, DI}; DRDY
//  pulses drp_lat DCLK cycles later with DO = reg[DADDR] (reads) and the
//  register updated (writes). Each write is appended to wlog[] together
//  with the mmcm_rst level seen AT THE COMMIT edge (XAPP888 requires every
//  divider write to land while the MMCM is held in reset).
//
//  PS side (PSCLK): PSEN for one cycle starts a shift; PSDONE pulses 12
//  PSCLK cycles later. ps_during_drp_rst counts any PSEN asserted while
//  mmcm_rst is high (XAPP888: "Fine-phase shifting is not allowed ...
//  during reconfiguration") - must stay 0. A step moves the clock only
//  while MX, ClkReg2[9:8], is 01, the fine phase shift; with any other MX
//  PSDONE still answers, and ps_lost counts the step (#1192, a Zynq-7020).

#pragma once
#include <cstdint>

struct DrpMmcmModel {
    // DRP address space: 7-bit DADDR, so 128 registers and a 0x7F mask.
    static constexpr int     REG_COUNT = 128;
    static constexpr uint8_t ADDR_MASK = 0x7F;
    // DRDY a few DCLK after DEN (DS181-ish).
    static constexpr int     DRP_LAT_CYC = 4;
    // ClkReg2 of CLKOUT0, its MX field and the value that is the fine phase shift.
    static constexpr uint8_t  CLKREG2_ADDR = 0x09;
    static constexpr uint16_t MX_MASK = 0x0300;
    static constexpr uint16_t MX_FINE_PHASE = 0x0100;
    // UG472: a fine-phase shift takes 12 PSCLK cycles.
    static constexpr int     PS_SHIFT_CYC = 12;

    // programmable register file
    uint16_t regs[REG_COUNT] = {0};
    bool     locked = true;

    // DRP handshake
    int      drp_lat = 0;
    bool     drp_pend = false;
    bool     drp_we_l = false;
    uint8_t  drp_addr_l = 0;
    uint16_t drp_di_l = 0;
    bool     drdy = false;          // output this cycle
    uint16_t dout = 0;
    long     drp_reads = 0;
    long     drp_writes = 0;
    long     writes_wo_rst = 0;     // safe-sequencing violation counter
    long     den_while_open = 0;    // DEN before the DRDY of the access before it
    long     answers_left = -1;     // accesses answered in time; at 0 the next is not, at -1 all are (#1227)
    int      late_lat = 0;          // clocks to the answer of that one; at 0 it never comes
    bool     unanswered = false;    // that one is open

    // per-write transaction log (the repair sequence is <= a handful)
    static constexpr int WLOG_MAX = 32;
    uint8_t  wlog_addr[WLOG_MAX] = {0};
    uint16_t wlog_data[WLOG_MAX] = {0};
    bool     wlog_rst [WLOG_MAX] = {false};
    int      wlog_n = 0;

    // reset / lock
    int      relock_cnt = 0;
    int      relock_lat = 500;

    // PS
    int      ps_busy = 0;
    bool     ps_dir = false;
    bool     psdone = false;        // output this cycle
    long     ps_ops = 0;
    long     ps_viol = 0;           // PSEN while a shift is in flight
    long     ps_during_drp_rst = 0; // PSEN while RST high (XAPP888 rule)
    long     ps_lost = 0;           // steps answered while the fine phase shift was off
    int64_t  net_steps = 0;
    bool     invert = false;

    // audio-phase accumulator (femtoseconds)
    double   step_fs = 16898.0;     // 1/(56 * 1056.7568 MHz)
    double   audio_adj_fs = 0.0;

    void answer_every_access() { answers_left = -1; unanswered = false; }

    // one DCLK posedge; inputs are the servo DRP outputs sampled after eval
    void dclk_edge(uint8_t daddr, bool den, bool dwe, uint16_t di, bool rst) {
        drdy = false;
        if (rst) {
            locked = false;
            relock_cnt = relock_lat;
        } else if (!locked && relock_cnt > 0 && !drp_pend) {
            if (--relock_cnt == 0) locked = true;
        }
        if (den && unanswered) {
            den_while_open++;
            den = false;
        }
        if (den && answers_left == 0) {
            unanswered = true;
            if (late_lat == 0) den = false;
        }
        if (den && answers_left > 0) answers_left--;
        if (drp_pend) {
            if (den) den_while_open++;
            if (--drp_lat == 0) {
                if (drp_we_l) {
                    regs[drp_addr_l & ADDR_MASK] = drp_di_l;
                    drp_writes++;
                    if (!rst) writes_wo_rst++;
                    if (wlog_n < WLOG_MAX) {
                        wlog_addr[wlog_n] = drp_addr_l & ADDR_MASK;
                        wlog_data[wlog_n] = drp_di_l;
                        wlog_rst [wlog_n] = rst;
                        wlog_n++;
                    }
                } else {
                    drp_reads++;
                }
                dout = regs[drp_addr_l & ADDR_MASK];
                drdy = true;
                drp_pend = false;
                if (unanswered) answer_every_access();
            }
        } else if (den) {
            drp_addr_l = daddr; drp_we_l = dwe; drp_di_l = di;
            drp_pend = true;
            drp_lat = unanswered ? late_lat : DRP_LAT_CYC;     // DRDY a few DCLK later (DS181-ish)
        }
    }

    // one PSCLK posedge; inputs sampled after eval
    void psclk_edge(bool psen, bool psincdec, bool mmcm_rst) {
        psdone = false;
        if (ps_busy > 0) {
            if (psen) ps_viol++;
            if (--ps_busy == 0) {
                psdone = true;         // UG472: 12 PSCLK cycles, 1-cycle pulse
                ps_ops++;
                if ((regs[CLKREG2_ADDR] & MX_MASK) != MX_FINE_PHASE) {
                    ps_lost++;
                } else {
                    net_steps    += (ps_dir ^ invert) ? +1 : -1;
                    audio_adj_fs += (ps_dir ^ invert) ? +step_fs : -step_fs;
                }
            }
        } else if (psen) {
            ps_dir = psincdec;
            ps_busy = PS_SHIFT_CYC;
            if (mmcm_rst) ps_during_drp_rst++;
        }
    }
};
