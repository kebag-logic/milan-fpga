#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Check the KSZ9031RNX clock starter (milan_ksz9031_starter.py) against a model of the PHY, in Verilator.

The model is a clause 22 management slave with the MMD access of registers 13
and 14. Its 125 MHz output runs only while bit 1 of MMD register 2.0 is set,
and a reset puts every register back, as on the Zynq-7020 test board.

  K1  a PHY held in reset gets no register write, and `running` stays 0
  K2  once it is out of reset the clock comes on, `running` rises, and the PHY
      holds every setting, the last negotiation started after the advertisement
  K3  when a PHY reset stops the clock, `running` falls within half a
      microsecond; the starter then sets the PHY up again
      (K1 to K4 with the oscillator at 32.5, 65.8 and 97.5 MHz, its whole range)
  K4  both sides never drive the management line at once, and each bit of the
      starter stands for 10 ns before and after the rising edge of MDC
  K5  whatever the undocumented bits of MMD register 2.8 hold, only the transmit
      clock's skew changes; a PHY that already has it, from an earlier image,
      is started as well
  K6  a PHY with another transmit clock skew is refused: `running` stays 0 and
      the PHY keeps every register as it was
  K7  so is a PHY that does not answer that read, or does not take the write
  K8  so is a PHY with another skew on any other pin of the port, as an earlier
      image may have left it; the undocumented bits beside them do not matter
  K9  a PHY that holds every setting gets no write of one and does not negotiate:
      after a new load, and after a stop of its clock, a short one, one that
      outlasts the look and one that outlasts several (the first two at the
      oscillator's three rates); `running` falls at each stop and never before
  K10 a PHY that has lost any one setting is set up again, all of it; one that
      lost them while the clock ran is looked at twice before the first write,
      with the pause between
  K11 one answer that is wrong or has no turnaround bit changes nothing, whichever
      of the twenty reads of a look it is and whether it shows a lost setting or
      hides one: a PHY that holds every setting gets no write, one that has lost
      a setting is set up
  K12 `link` rises only for a link at 1000 Mb/s full duplex, within three polls;
      at 100 Mb/s or half duplex it stays 0, and the mode is right all the same
  K13 a lost link is reported within a poll, also when it is back before the next
      look; that one is missed only if the first answer after it does not count
      (K12 and K13 at the oscillator's three rates)
  K14 one answer that the PHY cannot give changes nothing, in register 1 or 31;
      two in a row, or a PHY that no longer answers, take the link down. Without
      a cable no answer with a wrong fixed bit keeps the link up
  K15 `link` is 0 whenever `running` is, falls with it at a stop of the clock,
      also during a poll, and a PHY after a reset has none until it says so
  K16 `speed` and `full_duplex` change only while `link` has been 0 for a poll,
      and `link` rises a poll after them; each time `told` flips in the same step,
      and never twice within a poll
  K17 two answers in a row decide: equal ones that show a lost setting have the
      PHY set up, different ones do not, and a PHY that never drives the
      turnaround bit gets no write and no `running`
  K18 a PHY reset before any frame of a look and a set-up, or inside it, ends with
      every setting held at the moment `running` rises
  K19 `link` falls within two pauses and five frames of a loss or of the PHY's
      last answer, whatever the moment, also if the first answer does not count
  K20 docs/integration/BOARD_ZYNQ7020.md gives that time for the product's own pause
      and frame, which no simulation here runs, at the oscillator's slowest

The PHY's own bits change right at the rising edge of MDC: the datasheet's
delay tMD3 starts at 0 ns, so the starter must have taken the bit before it.

--self-test plants at least one defect for each check and expects exactly the named checks to fail.
Exit 0 when every check holds, 1 when one fails.
"""

from __future__ import annotations

import math
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import NamedTuple
from unittest.mock import patch

from migen import Module, Signal

import milan_ksz9031_starter
from bench_verdicts import bench_main, caught, replaced, simulate
from milan_ksz9031_starter import KSZ9031Starter
from platforms.zynq7020_test_board import Platform

PHY_ADDRESS = 2
#: The page that tells the user how soon a lost link shows.
BOARD_PAGE = Path(__file__).resolve().parents[2] / "docs/integration/BOARD_ZYNQ7020.md"
#: The slowest clock of the starter, in MHz.
SLOWEST = 32.5
#: The processes that share the cases of one check.
SIDE_BY_SIDE = 8

CELLS = """
module IOBUF (input I, output O, inout IO, input T); assign IO = T ? 1'bz : I; assign O = IO; endmodule
"""

#: The board's side of the pins: the pull-up and the PHY's driver.
WRAPPER = """
module bench (input boot_clk, input clk125, input phy_drives, input phy_bit, output mdc, output line, output oe,
  output running, output link, output [1:0] speed, output full_duplex, output told);
  wire mdio;
  assign mdio = phy_drives ? phy_bit : oe ? 1'bz : 1'b1;
  assign line = oe ? own : phy_drives ? phy_bit : 1'b1;
  wire own;
  dut u (.boot_clk, .clk125, .oe, .own, .running, .link, .speed, .full_duplex, .told,
         .eth_mdio1_mdc(mdc), .eth_mdio1_mdio(mdio));
endmodule
"""

HARNESS = r"""
#include "Vbench.h"
#include "verilated.h"
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <functional>
#include <map>
#include <sys/wait.h>
#include <unistd.h>
#include <vector>
static bool verdict(const char *name, bool ok) { printf("%s %s\n", name, ok ? "PASS" : "FAIL"); return ok; }

static const int PERIODS[] = {30770, 15200, 10256};      // of the oscillator in ps: slowest, nominal, fastest

// Whether every one of `cases` holds, in processes side by side. A process that ends in another way judged nothing.
static bool each(int cases, const std::function<bool(int)> &holds) {
  for (int first = 0; first < SIDE_BY_SIDE; first++)
    if (fork() == 0) {
      bool ok = true;
      for (int n = first; n < cases; n += SIDE_BY_SIDE) ok &= holds(n);
      _exit(!ok);
    }
  bool ok = cases > 0;
  for (int n = 0, status; n < SIDE_BY_SIDE; n++) {
    if (wait(&status) < 0 || !WIFEXITED(status) || WEXITSTATUS(status) > 1) exit(2);
    ok &= WEXITSTATUS(status) == 0;
  }
  return ok;
}

// One answer of the PHY that is not right: every bit wrong, the word a PHY has after a reset or when it is set up, or
// the right word without the turnaround bit driven.
enum Wrong { FLIPPED, LOST, KEPT, UNDRIVEN };

struct Phy {                                 // management slave, sampled at the rising edge of MDC
  std::map<int, int> reg, mmd;
  bool reset = true, reading = false, for_me = false, advert_new = false, negotiated = false;
  int ones = 0, bit = -1, writes = 0, asked = 0, negotiations = 0;
  int settings = 0;                          // writes to any other register than the MMD access pair
  int reads = 0, first_setting = 0;          // answered reads, and how many came before the first setting
  std::map<int, Wrong> wrong;                // the reads, by number, whose answer is not right
  int reset_frame = -1, reset_bit = 0, frames = 0;      // a reset of 10 us at this bit of this frame, 0 before it
  int released = 0;                          // resets that are over
  bool undriven = false;                     // this answer leaves the turnaround bit alone
  bool stopped = false;                      // the 125 MHz output stands still, whatever its register says
  int skew_at_reset = 0x3def;                // MMD register 2.8 as the board's PHYs have it
  std::map<int, int> left;                   // pad skews that differ from the reset values
  bool never_turns = false;                  // it never drives the turnaround bit
  bool mmd_silent = false, skew_stuck = false, for_nobody = false;       // the last: it answers no read any more
  uint32_t in = 0; uint16_t out = 0;
  bool drives = false, level = true;
  bool link_up = false, link_lost = false;   // the link now, and a loss that register 1 has not told yet
  enum { RIGHT = -1 };
  std::vector<int> garbled;                  // the next answers of register `garbled_at`, whatever it holds
  int garbled_at = -1, polls = 0;            // `polls`: answers of register 1
  void link(int mode) {                      // register 31's bits 6 to 3 for a link in this mode, or 0 for none
    link_lost |= link_up && !mode; link_up = mode; if (mode) reg[31] = mode;
  }
  void power_up() {
    reg = {{0, 0x1140}, {1, 0x7949}, {2, 0x0022}, {3, 0x1622}, {4, 0x01e1}, {9, 0x0300}, {31, 0x0040}};
    link_up = link_lost = false;
    mmd = {{0x20000, 0x0009}, {0x20004, 0x0077}, {0x20005, 0x7777}, {0x20006, 0x7777}, {0x20008, skew_at_reset},
           {0x7003c, 0x0006}};
    for (const auto &m : left) mmd[m.first] = m.second;
    ones = 0; bit = -1; drives = false; advert_new = negotiated = false;
  }
  void set_up() {                            // as an earlier start has left it
    power_up(); reset = false; negotiated = true;
    mmd[0x20000] = 0x000b; mmd[0x7003c] = 0; mmd[0x20008] = 0x3d8f; reg[4] = 1; reg[9] = 0x200;
  }
  bool is_set_up() {
    return mmd[0x20000] == 0x000b && mmd[0x20008] == 0x3d8f && mmd[0x7003c] == 0 && reg[4] == 1 && reg[9] == 0x200
           && (reg[0] & 0x5c00) == 0x1000 && negotiated && !advert_new;
  }
  bool clock_on() { return !reset && !stopped && (mmd[0x20000] & 2); }
  int mmd_at() { return (reg[13] & 31) << 16 | reg[15 + 32]; }
  int told(Wrong how, int r) {               // the word that is not right, for register `r`
    if (how == FLIPPED) return ~out & 0xffff;
    Phy other;
    if (how == LOST) other.power_up(); else if (how == KEPT) other.set_up(); else return out;
    other.reg[13] = reg[13]; other.reg[15 + 32] = reg[15 + 32];
    return other.read(r);
  }
  int read(int r) { return r == 14 && reg[13] >> 14 == 1 ? mmd[mmd_at()] : reg[r]; }
  void write(int r, int v) {
    writes++;
    if (reset) return;
    if (r != 13 && (r != 14 || reg[13] >> 14 == 1) && !settings++) first_setting = reads;
    if (r == 14 && reg[13] >> 14 == 1) { if (mmd_at() != 0x20008 || !skew_stuck) mmd[mmd_at()] = v; return; }
    if (r == 14) { reg[15 + 32] = v; return; }
    if (r == 4 || r == 9) advert_new = true;
    if (r == 0 && (v & 0x1200) == 0x1200) { negotiated = true; advert_new = false; negotiations++; }
    reg[r] = r == 0 ? v & ~0x200 : v;        // the request to negotiate clears itself
  }
  void rise(bool line) {
    if (bit < 0) { if (line) ones++; else if (ones >= 32) { bit = 1; in = 0; frames++; } else ones = 0; return; }
    in = in << 1 | line; bit++;
    if (bit == 14) {
      reading = (in >> 10 & 3) == 2; for_me = (in >> 5 & 31) == ADDRESS;
      asked = in & 31; out = read(asked);
      if (!reset && reading && for_me && asked == 1) {
        polls++;
        out |= link_up ? 0x20 : 0;           // the negotiation is complete
        out = (out & ~4) | (link_up && !link_lost ? 4 : 0);
        link_lost = false;
      }
      if (reading && for_me && asked == garbled_at && !garbled.empty()) {
        if (garbled.front() != RIGHT) out = garbled.front();
        garbled.erase(garbled.begin());
      }
      undriven = false;
      if (!reset && reading && for_me && wrong.count(reads++)) {
        out = told(wrong[reads - 1], asked); undriven = wrong[reads - 1] == UNDRIVEN;
      }
    }
    if (bit == 32) {
      if (!reading && for_me && (in >> 28 & 1) == 1) write(in >> 18 & 31, in & 0xffff);
      bit = -1; ones = 0;
    }
  }
  void answer() {                            // right after the rising edge, tMD3 = 0
    drives = !reset && bit >= (undriven || never_turns ? 16 : 15) && reading && for_me
             && !(mmd_silent && asked == 14) && !for_nobody;
    level = drives && bit >= 16 ? out >> (31 - bit) & 1 : false;
  }
};

struct Board {                               // the starter and its PHY, 1 ns per step
  Vbench t; Phy phy; int period = 15200;     // of the oscillator, in ps
  bool line_kept = true;                     // K4
  int64_t line_change = -1000, mdc_rise = -1000;
  int mdc = 0, line = 1, inputs_before = -1;
  int64_t reset_ends = -1;
  void step(int64_t ns) {
    if (phy.reset_frame >= 0 && phy.frames == phy.reset_frame + (phy.reset_bit > 0)
        && (phy.reset_bit ? phy.bit == phy.reset_bit : phy.bit < 0)) {
      phy.reset_frame = -1; phy.power_up(); phy.reset = true; reset_ends = ns + 10000;
    }
    if (ns == reset_ends) { phy.reset = false; phy.released++; }
    const int inputs = (ns * 1000 % period < period / 2) | (phy.clock_on() && ns % 8 < 4) << 1 | phy.drives << 2
                       | phy.level << 3;
    if (inputs == inputs_before) return;     // nothing can change
    inputs_before = inputs;
    t.boot_clk = inputs & 1; t.clk125 = inputs >> 1 & 1; t.phy_drives = phy.drives; t.phy_bit = phy.level;
    t.eval();
    line_kept &= !(t.oe && phy.drives);
    if (t.line != line) { if (t.oe) { line_kept &= ns - mdc_rise >= 10; line_change = ns; } line = t.line; }
    if (t.mdc != mdc) {
      mdc = t.mdc;
      if (mdc) { line_kept &= ns - line_change >= 10; mdc_rise = ns; phy.rise(line); phy.answer(); }
    }
  }
};

// Start a PHY whose MMD register 2.8 is `skew`. True when `running` rose and 2.8 is then `want`; with `want` -1, when
// `running` stayed 0 for 6 ms, a few attempts, and no register but the MMD access pair changed.
static bool start(int skew, int want, bool silent = false, bool stuck = false, std::map<int, int> left = {}) {
  Board b; Phy &phy = b.phy; phy.left = left;
  phy.skew_at_reset = skew; phy.mmd_silent = silent; phy.skew_stuck = stuck; phy.power_up(); phy.reset = false;
  const auto reg = phy.reg, mmd = phy.mmd;
  int64_t ns = 0;
  while (ns < (want < 0 ? 6000000 : 12000000) && !b.t.running) b.step(ns++);
  if (want >= 0) return b.t.running && phy.mmd[0x20008] == want;
  bool kept = !b.t.running && phy.writes > 3 && phy.mmd == mmd;
  for (const auto &r : reg) kept &= phy.reg[r.first] == r.second;
  return kept;
}

static int64_t until(Board &b, int64_t ns, bool running, int64_t limit) {      // the time at which it is so, or -1
  for (const int64_t end = ns + limit; ns < end; ns++) { b.step(ns); if (b.t.running == running) return ns; }
  return -1;
}
static bool stays(Board &b, int64_t &ns, bool running, int64_t span) {
  bool ok = true;
  for (const int64_t end = ns + span; ns < end; ns++) { b.step(ns); ok &= b.t.running == running; }
  return ok;
}

// K9: a PHY that holds every setting, found by a new load, and again after its clock stood still for each of `stops`.
static bool kept(int period, std::vector<int64_t> stops) {
  Board b; b.period = period; b.phy.set_up();
  int64_t ns = until(b, 0, true, 700 * period);
  bool ok = ns > 0;
  for (int64_t stop : stops) {
    if (!ok) return false;
    ok &= stays(b, ns, true, 20000);
    b.phy.stopped = true;
    ns = until(b, ns, false, 1000);
    if (ns < 0) return false;
    ok &= stays(b, ns, false, stop - 1000);
    b.phy.stopped = false;
    ns = until(b, ns, true, 700 * period);
    ok &= ns > 0;
  }
  return ok && b.phy.settings == 0 && b.phy.negotiations == 0 && b.phy.is_set_up();
}

// K10: a PHY set up but for one register, found by a new load, is set up again with one negotiation.
static bool lost(int mmd, int reg, int value) {
  Board b; b.phy.set_up();
  if (mmd) b.phy.mmd[mmd] = value; else b.phy.reg[reg] = value;
  return until(b, 0, true, 12000000) > 0 && b.phy.negotiations == 1 && b.phy.is_set_up();
}

enum { PLACES = 10, READS = 2 * PLACES };    // what a look reads, each place twice

// K10: a PHY that a short reset takes every setting from while the clock runs.
static bool lost_while_running() {
  Board b; b.phy.set_up();
  int64_t ns = until(b, 0, true, 12000000);
  if (ns < 0) return false;
  b.phy.power_up(); b.phy.reads = 0;
  ns = until(b, ns, false, 1000);
  return ns > 0 && until(b, ns, true, 24000000) > 0 && b.phy.first_setting >= 2 * READS && b.phy.is_set_up();
}

// The ten places of a look, each read twice: those of a setting that can be lost, with its value after a reset.
struct Place { int first_read, mmd, reg, value; };
static const Place SETTINGS[] = {
  {8, 0x20008, 0, 0x3def}, {10, 0x20000, 0, 0x0009}, {12, 0x7003c, 0, 0x0006}, {14, 0, 4, 0x01e1}, {16, 0, 9, 0x0300}};

// K11, K17: a PHY set up but for `gone`, with these wrong answers, is running. Whether it was left alone.
static bool reached(Phy &phy) { return phy.is_set_up() && phy.wrong.rbegin()->first < phy.reads; }
static bool left_alone(std::map<int, Wrong> wrong) {
  Board b; b.phy.set_up(); b.phy.wrong = wrong;
  return until(b, 0, true, 12000000) > 0 && reached(b.phy) && b.phy.settings == 0 && b.phy.negotiations == 0;
}
static bool set_up_once(std::map<int, Wrong> wrong, const Place *gone) {
  Board b; b.phy.set_up(); b.phy.wrong = wrong;
  if (gone) (gone->mmd ? b.phy.mmd[gone->mmd] : b.phy.reg[gone->reg]) = gone->value;
  return until(b, 0, true, 24000000) > 0 && reached(b.phy) && b.phy.negotiations == 1;
}

static bool one_wrong_answer() {             // K11
  bool ok = each(3 * READS, [](int n) { return left_alone({{n / 3, (Wrong[]){FLIPPED, LOST, UNDRIVEN}[n % 3]}}); });
  return ok & each(6 * 5, [](int n) {
    const Place &gone = SETTINGS[n / 6];
    return set_up_once({{gone.first_read + n % 2, (Wrong[]){FLIPPED, KEPT, UNDRIVEN}[n / 2 % 3]}}, &gone);
  });
}

static bool two_answers() {                  // K17
  bool ok = each(5, [](int n) {
    const int first = SETTINGS[n].first_read;
    return set_up_once({{first, LOST}, {first + 1, LOST}}, nullptr);
  });
  ok &= each(2 * PLACES, [](int n) {
    const int first = n & ~1;
    return left_alone({{first + n % 2, LOST}, {first + 1 - n % 2, FLIPPED}});
  });
  return ok & each(2, [](int fresh) {
    Board b; b.phy.set_up(); b.phy.never_turns = true;
    if (fresh) b.phy.power_up();
    return until(b, 0, true, 6000000) < 0 && b.phy.settings == 0 && b.phy.reads > 2;
  });
}

// K18: a PHY that needs its settings is reset at one moment of the look, the set-up and the look after it, 93 frames in
// all, before a frame for an even `n` and inside one for an odd `n`, at another bit each time.
enum { FRAMES = 93 };
static bool reset_on_the_way(int n) {
  Board b; b.phy.power_up(); b.phy.reset = false;
  b.phy.reset_frame = n / 2; b.phy.reset_bit = n % 2 ? 1 + n / 2 * 7 % 31 : 0;
  const int64_t ns = until(b, 0, true, 48000000);
  return ns > 0 && b.phy.released == 1 && b.phy.is_set_up() && b.phy.clock_on();
}
static bool undisturbed() {
  Board b; b.phy.power_up(); b.phy.reset = false;
  return until(b, 0, true, 12000000) > 0 && b.phy.frames == FRAMES;
}

// The link as the starter reports it, watched at every step.
enum { GIGABIT = 0x48, GIGABIT_HALF = 0x40, HUNDRED = 0x28, HUNDRED_HALF = 0x20 };
struct Watch {
  Board b; int64_t ns = 0, poll;             // `poll`: the longest time from one look at the link to the next
  int falls = 0; bool ordered = true, held = true;      // K16, K15
  int link = 0, mode = 5, told = 0; int64_t link_fell = 0, mode_changed = 0, flipped = -1000000;
  explicit Watch(int period) {
    b.period = period; b.phy.set_up();
    poll = (PAUSE + 5 * FRAME) * int64_t(period) / 1000;
  }
  void run(int64_t span, bool until_running = false) {
    for (const int64_t end = ns + span; ns < end && !(until_running && b.t.running); ns++) {
      b.step(ns);
      const int mode_now = b.t.speed << 1 | b.t.full_duplex;
      held &= b.t.running || !b.t.link;
      const bool flips = b.t.told != told;
      if (flips) { ordered &= ns - flipped >= poll / 4; flipped = ns; told = b.t.told; }
      if (mode_now != mode) {
        ordered &= flips && !link && !b.t.link && ns - link_fell >= poll / 4;
        mode = mode_now; mode_changed = ns;
      }
      if (b.t.link != link) {
        link = b.t.link;
        if (link) ordered &= ns - mode_changed >= poll / 4; else { link_fell = ns; falls++; }
      }
    }
  }
  bool start() { run(700 * b.period, true); return b.t.running && !link; }
  // The time from now until the link is down, or -1 when it stays up.
  int64_t down_after(int64_t limit) {
    for (const int64_t start = ns; ns - start < limit;) { run(1); if (!link) return ns - start; }
    return -1;
  }
  bool up() { b.phy.link(GIGABIT); run(3 * poll); return link && mode == 5; }
};

static bool link_modes(int period) {         // K12
  Watch w(period);
  bool ok = w.start() && w.up();
  for (int mode : {HUNDRED, GIGABIT_HALF, HUNDRED_HALF}) {
    w.b.phy.link(0); w.run(2 * w.poll);
    w.b.phy.link(mode);
    const int falls = w.falls;
    w.run(4 * w.poll);
    ok &= !w.link && w.falls == falls && w.mode == (mode >= 0x40 ? 4 : 2) + (mode >> 3 & 1);
    w.b.phy.link(0); w.run(2 * w.poll);
    ok &= w.up();
  }
  return ok;
}

static bool link_losses(int period) {        // K13
  Watch w(period);
  bool ok = w.start() && w.up();
  w.b.phy.link(0); w.run(w.poll);
  ok &= !w.link && w.falls == 1 && w.up();
  for (int first : {0, 1}) {                 // lost and back before the next look; then a wrong second answer
    w.b.phy.link(0); w.b.phy.link(GIGABIT);
    if (first) { w.b.phy.garbled_at = 1; w.b.phy.garbled = {Phy::RIGHT, 0xffff}; }
    w.run(w.poll);
    ok &= w.falls == 2 + first;
    w.run(2 * w.poll);
    ok &= w.link && w.falls == 2 + first;
  }
  // The one loss that nobody sees: the PHY told it in an answer that does not count.
  w.b.phy.link(0); w.b.phy.link(GIGABIT); w.b.phy.garbled = {0xffff};
  w.run(3 * w.poll);
  return ok && w.link && w.falls == 3 && !w.b.phy.link_lost;
}

static bool link_misreads() {                // K14
  bool ok = true;
  for (int at : {1, 31})
    for (int answer : {0xffff, 0x0000, at == 1 ? 0xf96c : 0x0078}) {
      Watch once(15200), twice(15200);
      ok &= once.start() && once.up() && twice.start() && twice.up();
      once.b.phy.garbled_at = twice.b.phy.garbled_at = at;
      once.b.phy.garbled = {answer}; twice.b.phy.garbled = {answer, answer};
      once.run(3 * once.poll); twice.run(3 * twice.poll);
      ok &= once.link && once.falls == 0 && once.b.phy.garbled.empty();
      ok &= twice.link && twice.falls == 1 && twice.b.phy.garbled.empty();
    }
  for (int mode : {HUNDRED, HUNDRED_HALF}) {  // one wrong answer that the PHY could give
    Watch w(15200);
    ok &= w.start() && w.up();
    w.b.phy.garbled_at = 31; w.b.phy.garbled = {mode};
    w.run(3 * w.poll);
    ok &= w.link && w.falls == 0 && w.b.phy.garbled.empty();
  }
  ok &= each(16, [](int bit) {               // no cable, and every answer says "up" with one fixed bit wrong
    if (0x0036 >> bit & 1) return true;
    Watch w(15200);
    bool held = w.start() && w.up();
    w.b.phy.link(0); w.b.phy.garbled_at = 1; w.b.phy.garbled = std::vector<int>(40, 0x796d ^ 1 << bit);
    w.run(3 * w.poll);
    return held && !w.link && w.falls == 1 && w.b.phy.garbled.size() < 40 && !w.b.phy.garbled.empty();
  });
  Watch silent(15200);
  ok &= silent.start() && silent.up();
  silent.b.phy.for_nobody = true; silent.run(silent.poll);
  return ok && !silent.link && silent.falls == 1;
}

static bool link_with_running() {            // K15
  bool ok = true;
  for (int part = 0; part < 16; part++) {    // the clock stops at sixteen moments of a poll
    Watch w(15200);
    ok &= w.start() && w.up();
    w.run(part * w.poll / 16);
    w.b.phy.stopped = true; w.run(600);
    ok &= !w.b.t.running && !w.link;
    w.b.phy.stopped = false; w.run(700 * w.b.period, true); w.run(3 * w.poll);
    ok &= w.b.t.running && w.link && w.held && w.b.phy.settings == 0;
  }
  Watch w(15200);
  ok &= w.start() && w.up();
  w.b.phy.reset = true; w.b.phy.drives = false; w.run(50000);
  w.b.phy.power_up(); w.b.phy.reset = false;
  w.run(1400 * w.b.period, true); w.run(3 * w.poll);
  ok &= w.b.t.running && !w.link && w.falls == 1 && w.b.phy.polls > 0;
  return ok && w.up() && w.held;
}

static bool link_order() {                   // K16: from one mode to the next, at eleven moments of a poll
  bool ok = true;
  for (int part = 0; part < 11; part++) {
    Watch w(15200);
    ok &= w.start() && w.up();
    for (int mode : {HUNDRED, GIGABIT, GIGABIT_HALF, GIGABIT}) {
      w.run(4 * w.poll + part * w.poll / 11);
      w.b.phy.reg[31] = mode;                // register 1 tells no loss: the change shows in register 31 alone
    }
    w.run(4 * w.poll);
    ok &= w.link && w.mode == 5 && w.falls == 2 && w.ordered;
  }
  return ok;
}

// K19: at each of 16 moments of a poll the cable is pulled, without and with a wrong first answer, or the PHY falls
// silent.
static bool link_in_time(int n) {
  Watch w(30770);                            // the slowest oscillator
  // The loss comes right after the second "up": the rest of that frame, two of register 31, the pause, the wrong
  // answer, the pause, the answer that counts.
  const int64_t bound = (2 * PAUSE + 5 * FRAME) * int64_t(w.b.period) / 1000;
  bool ok = w.start() && w.up();
  w.run(n / 3 * w.poll / 16);
  if (n % 3 == 2) w.b.phy.for_nobody = true; else w.b.phy.link(0);
  if (n % 3 == 1) { w.b.phy.garbled_at = 1; w.b.phy.garbled = {0xffff}; }
  const int64_t after = w.down_after(2 * bound);
  return ok && after > 0 && after <= bound;
}

// K1 to K4 with one rate of the oscillator, added to `held`.
static void bring_up(int period, bool (&held)[4]) {
  Board b; b.period = period; Vbench &t = b.t; Phy &phy = b.phy; phy.power_up();
  bool k1 = true, k2 = false, k3 = false;
  int64_t stopped = -1, fell = -1;
  int resets_left = 1;
  phy.reset = true;
  // The first 300 us in reset, a reset again once running.
  int64_t running_since = -1;
  const int64_t limit = 1400 * period;       // two whole sequences and the waits, in ns
  for (int64_t ns = 0; ns < limit; ns++) {
    if (ns == 300000) { phy.power_up(); phy.reset = false; }
    if (resets_left && running_since > 0 && ns == running_since + 20000) {
      k2 = phy.is_set_up() && phy.negotiations == 1;
      phy.reset = true; phy.drives = false; stopped = ns; resets_left--;
    }
    if (stopped > 0 && ns == stopped + 50000) { phy.power_up(); phy.reset = false; }
    b.step(ns);
    if (ns < 300000) k1 &= !t.running && phy.writes == 0;
    if (t.running && running_since < 0) running_since = ns;
    if (stopped > 0 && fell < 0 && !t.running) { fell = ns; k3 = fell - stopped <= 500; }
    if (fell > 0 && t.running) {
      k3 &= phy.clock_on() && phy.negotiations == 2 && phy.negotiated && phy.reg[4] == 1;
      break;
    }
    if (ns == limit - 1) k3 = false;
  }
  held[0] &= k1; held[1] &= k2; held[2] &= k3; held[3] &= b.line_kept;
}

static bool other_skews() {                  // K8
  bool ok = start(0x3de0, -1) && start(0x3d80, -1) && start(0x3def, 0x3d8f, false, false, {{0x20004, 0xab77}});
  for (int field = 0; field < 4; field++)    // one step of 0.06 ns on one pin
    for (int reg : {0x20004, 0x20005, 0x20006}) {
      if (reg == 0x20004 && field > 1) continue;
      ok &= start(0x3def, -1, false, false, {{reg, (reg == 0x20004 ? 0x0077 : 0x7777) ^ 1 << 4 * field}});
    }
  return ok;
}

static bool clock_stops() {                  // K9
  bool ok = kept(15200, {4500000});
  for (int period : PERIODS) ok &= kept(period, {2000, 118 * period});
  return ok;
}

static bool one_lost(int n) {                // K10
  const int registers[15][3] = {{0x20000, 0, 0x0009}, {0x20008, 0, 0x3def}, {0x7003c, 0, 0x0002}, {0x7003c, 0, 0x0004},
    {0, 4, 0x0021}, {0, 4, 0x0041}, {0, 4, 0x0081}, {0, 4, 0x0101}, {0, 4, 0x0000}, {0, 9, 0x0300}, {0, 9, 0x0000},
    {0, 0, 0x0140}, {0, 0, 0x1940}, {0, 0, 0x1540}, {0, 0, 0x5140}};
  return lost(registers[n][0], registers[n][1], registers[n][2]);
}

int main() {
  using Checks = std::vector<std::pair<const char *, std::function<bool()>>>;
  const Checks start_up = {
    {"K5", [] { return start(0x01ef, 0x018f) && start(0xfdef, 0xfd8f) && start(0x3d8f, 0x3d8f); }},
    {"K6", [] { return start(0x3cef, -1) && start(0x3dcf, -1); }},
    {"K7", [] { return start(0x3def, -1, true) && start(0x3def, -1, false, true); }},
    {"K8", other_skews},
    {"K9", clock_stops},
    {"K10", [] { return lost_while_running() && each(15, one_lost); }},
  };
  const Checks reads_and_link = {
    {"K11", one_wrong_answer},
    {"K12", [] { return each(3, [](int n) { return link_modes(PERIODS[n]); }); }},
    {"K13", [] { return each(3, [](int n) { return link_losses(PERIODS[n]); }); }},
    {"K14", link_misreads},
    {"K15", link_with_running},
    {"K16", link_order},
    {"K17", two_answers},
    {"K18", [] { return undisturbed() && each(2 * FRAMES, reset_on_the_way); }},
    {"K19", [] { return each(3 * 16, link_in_time); }},
  };
  const Checks &checks = START_UP ? start_up : reads_and_link;
  bool ok = true;
  if (START_UP) {
    bool held[4] = {true, true, true, true};
    for (int period : PERIODS) bring_up(period, held);
    const char *names[4] = {"K1", "K2", "K3", "K4"};
    for (int n = 0; n < 4; n++) ok &= verdict(names[n], held[n]);
  }
  std::vector<pid_t> judges;                 // one process for each check
  for (const auto &check : checks) { judges.push_back(fork()); if (!judges.back()) _exit(!check.second()); }
  for (size_t n = 0; n < checks.size(); n++) {
    int status;
    if (waitpid(judges[n], &status, 0) < 0 || !WIFEXITED(status) || WEXITSTATUS(status) > 1) exit(2);
    ok &= verdict(checks[n].first, WEXITSTATUS(status) == 0);
  }
  return !ok;
}
"""


class QuickStarter(KSZ9031Starter):
    """The starter with short waits."""

    WAIT_BITS = 11
    SEEN_BITS = 8
    POLL_BITS = 13


class FastStarter(QuickStarter):
    """The same with four times the management clock, 6 MHz at most, and a fourth of the pause between two polls."""

    MDC_HALF = 8
    SAMPLE = 7
    POLL_BITS = 11


def frame_cycles(starter: type[KSZ9031Starter]) -> int:
    """The clock cycles of one management frame: 64 bits, and one cycle at each end."""
    return 2 * starter.MDC_HALF * 64 + 2


def page_tells_the_time(page: str) -> bool:
    """Whether the board's page has K19's bound with the product's pause and frame, and the time that they make."""
    bits, frame = KSZ9031Starter.POLL_BITS, frame_cycles(KSZ9031Starter)
    time = (2 * 2**bits + 5 * frame) / SLOWEST / 1000
    return all(page.count(text) == 1 for text in (
        f"shows within {math.ceil(time * 10) / 10} ms while",
        f"two pauses of 2^{bits} cycles and five frames of {frame}, at {SLOWEST} MHz",
        f"(2 * {2**bits} + 5 * {frame}) / {SLOWEST} MHz = {time:.3f} ms."))


class Part(NamedTuple):
    """A part of the checks, and the starter that it runs."""

    starter: type[QuickStarter]
    checks: tuple[str, ...]


#: K11 to K19 have hundreds of cases, so they take the fast starter; its frames and pauses keep their proportions.
PARTS = {"start_up": Part(QuickStarter, tuple(f"K{number}" for number in range(1, 11))),
         "reads_and_link": Part(FastStarter, tuple(f"K{number}" for number in range(11, 20)))}
CHECKS = tuple(name for part in PARTS.values() for name in part.checks)


class Bench(Module):
    """A starter on the board's LINK2 management pins."""

    def __init__(self, platform: Platform, kind: type[QuickStarter]) -> None:
        self.boot_clk = Signal()
        self.clk125 = Signal()
        self.oe = Signal()
        self.own = Signal()
        self.running = Signal()
        self.link = Signal()
        self.speed = Signal(2)
        self.full_duplex = Signal()
        self.told = Signal()
        self.submodules.starter = starter = kind(
            platform.request("eth_mdio", 1), self.clk125, self.boot_clk, PHY_ADDRESS)
        self.comb += [self.running.eq(starter.running), self.oe.eq(starter.frames.mdio_oe),
                      self.own.eq(starter.frames.mdio_o), self.link.eq(starter.link),
                      self.speed.eq(starter.speed), self.full_duplex.eq(starter.full_duplex),
                      self.told.eq(starter.told)]

    def ios(self) -> set[Signal]:
        """The plain signals, for the generated module's port list."""
        return {self.boot_clk, self.clk125, self.oe, self.own, self.running, self.link, self.speed, self.full_duplex,
                self.told}


def generate() -> dict[str, str]:
    """The starter's Verilog for the board's platform, for each part of the checks."""
    return {name: generate_one(part.starter) for name, part in PARTS.items()}


def generate_one(kind: type[QuickStarter]) -> str:
    """The Verilog of one starter."""
    platform = Platform()
    bench = Bench(platform, kind)
    pads = platform.constraint_manager.get_io_signals()
    return str(platform.get_verilog(bench, ios=bench.ios() | pads, name="dut"))


def check(verilog: dict[str, str], harness: str, work: Path) -> dict[str, bool]:
    """Run the harness on the starter's Verilog, its parts side by side: the verdict of each check."""
    with ThreadPoolExecutor(len(PARTS)) as pool:
        found = pool.map(lambda name: check_part(name, verilog[name], harness, work / name), PARTS)
        return {name: held for verdicts in found for name, held in verdicts.items()}


def check_part(name: str, verilog: str, harness: str, work: Path) -> dict[str, bool]:
    """Run one part of the harness."""
    starter, checks = PARTS[name]
    numbers = {"ADDRESS": PHY_ADDRESS, "SIDE_BY_SIDE": SIDE_BY_SIDE, "START_UP": int(name == "start_up"),
               "PAUSE": 2**starter.POLL_BITS, "FRAME": frame_cycles(starter)}
    defines = "".join(f"#define {key} {value}\n" for key, value in numbers.items())
    sources = {"bench.v": WRAPPER, "dut.v": verilog, "cells.v": CELLS, "main.cpp": defines + harness}
    return simulate(work, sources, checks)[0]


def self_test(work: Path) -> bool:
    """Plant at least one defect per check; each must fail exactly the checks named with it.

    All but K1, K4, K6 and K7 need a start that ends well, and K6 to K8 an attempt that got as far as the skews. K18
    also counts the frames of a start, and K11 and K17 need every setting to be looked at. A defect that spoils
    those has more than one name.
    """
    good = generate()
    settings = milan_ksz9031_starter.SETTINGS
    skews = milan_ksz9031_starter.PAD_SKEWS
    kept = milan_ksz9031_starter.KEPT
    fixed = milan_ksz9031_starter.FIXED
    every = set(CHECKS)
    start_up = set(PARTS["start_up"].checks)
    ends_well = every - {"K1", "K4", "K6", "K7"}
    constants = (                          # (the checks that must fail, the defect, constants of the starter)
        (start_up - {"K1", "K4"}, "the PHY's bit taken after the rising edge of MDC",
         {"SAMPLE": KSZ9031Starter.MDC_HALF + 2}),
        ({"K2", "K3", "K5", "K8", "K10", "K11", "K15", "K18"}, "10 and 100 Mb/s still advertised",
         {"SETTINGS": [pair for pair in settings if pair[0] != 4]}),
        (every - {"K1", "K3", "K4", "K6"}, "the transmit clock pad left without its shift", {"TX_SKEW": 15}),
        ({"K5", "K18"}, "one fixed word for every PHY",
         {"SETTINGS": [(13, 2), (14, 8), (13, 0x4002), (14, 0x3D8F), *settings]}),
        ({"K2", "K3", "K5", "K6", "K8", "K10", "K11", "K15", "K17", "K18"}, "another skew taken for the one at reset",
         {"TX_SKEW_AT_RESET": 7}),
        ({"K3"}, "a stopped clock seen late", {"STILL": 48, "STILL_EDGES": 8}),
        *(({"K8"}, f"the pad skews in register 2.{register} not looked at",
           {"PAD_SKEWS": tuple((r, 0, 0) if r == register else (r, bits, value) for r, bits, value in skews)})
          for register, _, _ in skews),
        ({"K13"}, "a loss that is over when it is read not reported", {"STATUS_UP": 0x0020}),
        ({"K14"}, "an answer of register 1 that the PHY cannot give believed", {"FIXED": {**fixed, 1: (0, 0)}}),
        ({"K14"}, "bit 14 of register 1 not looked at", {"FIXED": {**fixed, 1: (0xBFC9, 0x3949)}}),
        *(({"K10"} if kept[n][1] == 0 else {"K10", "K11", "K17"}, f"setting {n} of KEPT not looked at",
           {"KEPT": tuple((*k[:2], 0, 0) if k is kept[n] else k for k in kept)}) for n in range(len(kept))),
    )
    texts = (                              # the same with a text of the Verilog and what replaces it
        ({"K7"}, "the word read back not compared", "expected = (answer == skew);", "expected = 1'd1;"),
        (ends_well, "a PHY set up at every look",
         "if (((step == 5'd27) & (~(lost | lost_here)))) begin", "if (1'd0) begin"),
        ({"K10", "K11", "K17", "K18"}, "a transmit clock pad without its shift not set up",
         "(expected & (answer[9:5] != 4'd12))", "1'd0"),
        ({"K10"}, "the PHY set up without a pause", "paused_next_value1 = 1'd0;", "paused_next_value1 = 1'd1;"),
        ({"K12", "K16"}, "a link at 100 Mb/s reported as up", "(speed2 == 2'd2)", "1'd1"),
        ({"K12", "K16"}, "a link at half duplex reported as up",
         "(speed2 == 2'd2)) & answer[3]);", "(speed2 == 2'd2)));"),
        ({"K12", "K13", "K14", "K16", "K19"}, "no look at the link once it is up",
         "if ((timer == 11'h7ff)) begin\n                    next_state = 3'd5;",
         "if ((timer == 11'h7ff) && ~link1) begin\n                    next_state = 3'd5;"),
        ({"K13", "K14"}, "the link down at the first answer that the PHY cannot give",
         "(refused ? missed :", "(refused ? 1'd1 :"),
        ({"K14", "K19"}, "the last link kept when the PHY answers no more", "(refused ? missed :", "(refused ? 1'd0 :"),
        ({"K15"}, "the link kept while the clock stands still", "if (((~watching) | stands)) begin", "if (1'd0) begin"),
        ({"K16"}, "another speed published with the link still up", "if ((~link1)) begin", "if (1'd1) begin"),
        ({"K11", "K17"}, "an answer not compared with the one before", "(answer != before_1)", "1'd0"),
        ({"K17"}, "an answer without the turnaround bit taken", "((~driven) | ", "(1'd0 | "),
        ({"K13"}, "a short loss taken for an answer that does not count", "(again & (step != 6'd44))", "again"),
        ({"K18"}, "no look after the set-up", "if (((step == 5'd27) & (~(lost | lost_here)))) begin",
         "if ((((step == 5'd27) & (~(lost | lost_here))) | (step == 6'd43))) begin"),
        ({"K16"}, "another speed set without a flip", "told1 <= (~told1);", "told1 <= told1;"),
    )
    harness = (                            # the same with a text of the PHY's model
        ({"K4"}, "a PHY that answers one bit early", "? 16 : 15)", "? 16 : 14)"),
    )
    runs = [(checks, what, generate_with(change), HARNESS) for checks, what, change in constants]
    runs += [(checks, what, planted(good, old, new), HARNESS) for checks, what, old, new in texts]
    silent = planted(generate_with({"PHY_ID1": 0xFFFF}), "((~driven) | ", "(1'd0 | ")
    runs.append((every - {"K4"}, "settings written without an answer from the PHY", silent, HARNESS))
    runs += [(checks, what, good, replaced(HARNESS, old, new)) for checks, what, old, new in harness]
    with ThreadPoolExecutor(max(1, len(os.sched_getaffinity(0)) // 4)) as pool:
        verdicts = pool.map(lambda index: check(*runs[index][2:], work / str(index)), range(len(runs)))
        simulated = [caught(what, found, checks) for (checks, what, *_), found in zip(runs, verdicts)]
    return all(simulated + page_self_test())


def page_self_test() -> list[bool]:
    """Another pause, another frame or another figure on the page: K20 must fail."""
    page = BOARD_PAGE.read_text(encoding="utf-8")
    results = [caught("another figure on the page", {"K20": page_tells_the_time(replaced(page, "2.647", "2.467"))},
                      {"K20"})]
    for name in ("POLL_BITS", "MDC_HALF"):
        with patch.object(KSZ9031Starter, name, getattr(KSZ9031Starter, name) + 1):
            results.append(caught(f"{name} one more in the product", {"K20": page_tells_the_time(page)}, {"K20"}))
    return results


def planted(verilog: dict[str, str], old: str, new: str) -> dict[str, str]:
    """The Verilog of the parts that have `old`, with `new` there; the waits are not the same in both."""
    if not any(old in text for text in verilog.values()):
        raise RuntimeError(f"nothing to plant: {old!r}")
    return {name: text.replace(old, new) for name, text in verilog.items()}


def generate_with(change: dict[str, object]) -> dict[str, str]:
    """The starter's Verilog with other constants, which are put back afterwards."""
    owners = {name: KSZ9031Starter if hasattr(KSZ9031Starter, name) else milan_ksz9031_starter for name in change}
    before = {name: getattr(owners[name], name) for name in change}
    try:
        for name, value in change.items():
            setattr(owners[name], name, value)
        return generate()
    finally:
        for name, value in before.items():
            setattr(owners[name], name, value)


if __name__ == "__main__":
    sys.exit(bench_main(lambda work: check(generate(), HARNESS, work)
                        | {"K20": page_tells_the_time(BOARD_PAGE.read_text(encoding="utf-8"))}, self_test))
