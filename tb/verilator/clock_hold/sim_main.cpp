// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// The table of the rule on uncertain PTP time (#1335; docs/design/MEDIA_CLOCK_FOLLOWING.md): what a listener does
// while its PTP time and the talker's differ. Each row runs for a CRF and an AAF reference, at `--phases` places in
// a window of the servo.
//
//   Vclock_hold [--source crf|aaf] [--row NAME[,NAME...]] [--phases N] [--jobs N]
//
// The rows of one start share it: the bench runs to the lock once, and each row goes on from there in a child
// process. A child writes what it saw into shared memory; the parent grades.
#include "../../common/verilator_harness.hpp"
#include "bench.hpp"

#include <algorithm>
#include <charconv>
#include <cstdio>
#include <initializer_list>
#include <memory>
#include <optional>
#include <semaphore.h>
#include <sstream>
#include <stdexcept>
#include <string>
#include <sys/mman.h>
#include <sys/wait.h>
#include <unistd.h>
#include <vector>

double sc_time_stamp() { return 0; }

namespace {

constexpr double kSec = 1e9;
constexpr double kNever = INFINITY;
constexpr double kLockLimit = 40.0;   //! s; no start needs so long
constexpr int kNoLimit = 1 << 20;
constexpr int kMaxPhases = 4;

//! How the bench comes to the moment at which a row begins.
struct Start {
    const char* name;
    double talker_ppm;       //! the talker's media clock against true time
    double our_ppm;          //! our audio crystal against true time
    bool locked;             //! the row begins locked; if not, it begins with the bind
    bool tu_from_start;      //! the talker sends tu = 1 from its first PDU
    bool no_grandmaster;     //! our gPTP plane never synchronises
};
constexpr Start kFollowing{"locked", 20.0, -20.0, true, false, false};
constexpr Start kTuFirst{"tu from the first PDU", 20.0, -20.0, true, true, false};
constexpr Start kAlone{"no grandmaster", 20.0, -20.0, true, false, true};
constexpr Start kBind{"bind", 30.0, -30.0, false, false, false};

//! What a row must show. Seconds count from its begin.
struct Limits {
    double off_ppm = 3.0;
    int slips = 1;
    int unlocks = 0;
    double hold_from = -1.0;      //! -1: no hold at all
    double hold_until = -1.0;
    double unlock_at = -1.0;      //! with an unlock: when
    double lock_from = -1.0;      //! with a lock: not before
    double lock_until = -1.0;     //! and not after
    bool unlock_at_window_end = false;   //! the servo gives up by itself, at the end of the window that t0 lies in
    int holds = 1;                //! with a hold: how many. The first begins at hold_from, the last ends at hold_until
    bool locked_at_end = true;
    bool by_time = true;          //! in the end the timestamps place the sound: they are certain, and the times agree
};
//! What the queue must show exactly, where the row gives it a definite number of frames to skip or to wait
struct Moves {
    int slips;
    long slip_frames;             //! of all slips together
    long silent;                  //! frames
    unsigned early;               //! PDUs dropped because they lay beyond the queue
};
//! The rule counts in quarters of a second, and they run freely. So the hold can end one quarter later, and where our
//! own verdict ends first, that one too
constexpr double kQuarter = 0.25;
//! A bound stream plays after its first PDU and the 2 ms of its presentation time
constexpr double kFirstSample = 0.005;
//! A jump of sequence_num, or a fall of tu, is heard when its place is read: 57 dropped PDUs, 7.1 ms, and the 2 ms that waited, at most
constexpr double kJumpHeard = 0.010;
//! The end of a servo window is known to one tick of its clock, 1 ms; the servo then computes for less than another
constexpr double kWindowSlack = 0.002;

constexpr Limits with_holds(Limits l, int holds) {
    l.holds = holds;
    return l;
}
//! the talker's tu is still 1 at the end
constexpr Limits counted_to_the_end(Limits l) {
    l.by_time = false;
    return l;
}
//! the row ends before a new lock
constexpr Limits still_lost(Limits l) {
    l.locked_at_end = false;
    return l;
}

struct Row {
    const char* name;
    const Start* start;
    double run_s;
    void (*tell)(Bench&, double t0);
    Limits limits;
    unsigned dropped = 0;         //! repeated and late PDUs, which must not move the stream
    std::optional<Moves> moves = std::nullopt;
    double held_slip_at = -1.0;   //! one slip may come here, in the hold; the others come at its end
    unsigned missed = 0;          //! of the dropped PDUs, those that brought samples which nothing else brings
};

//! From t0 the two PTP times run 40 ppm apart; `until_s` later we take the talker's
void apart(Bench& b, double t0, double until_s) {
    b.story.talker.run(t0, 0.0, 20.0);
    b.story.ours.run(t0, 0.0, -20.0);
    if (until_s < 1e6) b.story.ours.join(t0 + until_s * kSec, b.story.talker, 0.0, kSec);
}
void our_breaks(Bench& b, double t0, std::initializer_list<double> at_s) {
    for (const double s : at_s) b.story.breaks_ns.push_back(t0 + s * kSec);
}
void talker_tu(Bench& b, double t0, double for_s) { b.story.talker_tu.add(t0, t0 + for_s * kSec); }

void change(Bench& b, double t0, double verdict_late_s) {
    apart(b, t0, 3.0);
    our_breaks(b, t0, {verdict_late_s, 3.0 + verdict_late_s});
    talker_tu(b, t0, 2.0);
}
//! a better grandmaster 1.5 s ahead: the talker takes its time at once, we 80 ms later and 8.7 us off at first
void better(Bench& b, double t0) {
    b.story.talker.run(t0, 1.5 * kSec, 0.0);
    b.story.ours.join(t0 + 0.08 * kSec, b.story.talker, 8.7e3, 0.5 * kSec);
    our_breaks(b, t0, {0.08});
    talker_tu(b, t0, 2.0);
}
//! when something happens to a PDU while the two times are apart
constexpr double kFaultS = 1.5;
//! our time is 3 s, and `more_frames`, away from the talker's for 3 s
void far(Bench& b, double t0, double more_frames = 0.0) {
    b.story.ours.run(t0, (3.0 + more_frames / kFramesPerS) * kSec, 0.0);
    b.story.ours.join(t0 + 3.0 * kSec, b.story.talker, 0.0, kSec);
    our_breaks(b, t0, {0.0, 3.0});
    talker_tu(b, t0, 2.0);
}
void far_with(Bench& b, double t0, story::Fault fault) {
    far(b, t0);
    b.story.faults[b.pdu_at(t0 + kFaultS * kSec)] = fault;
}

//! the same, and at kFaultS the talker's sequence_num jumps, though no PDU is missing
void far_with_jump(Bench& b, double t0, int by, double more_frames = 0.0) {
    far(b, t0, more_frames);
    b.story.jumps[b.pdu_at(t0 + kFaultS * kSec)] = by;
}
//! the same, and from kFaultS on `count` PDUs are lost in one piece
void far_with_loss(Bench& b, double t0, uint64_t count) {
    far(b, t0);
    const uint64_t first = b.pdu_at(t0 + kFaultS * kSec);
    for (uint64_t n = first; n < first + count; ++n) b.story.faults[n] = story::Fault::LOSE;
}

const Row kRows[] = {
    {"nothing", &kFollowing, 9.0, [](Bench&, double) {}, {3.0, 0}},
    {"change", &kFollowing, 15.5, [](Bench& b, double t0) { change(b, t0, 0.0); },
     {3.0, 1, 0, 0.0, 10.0}},
    {"change-40ms-late", &kFollowing, 15.5, [](Bench& b, double t0) { change(b, t0, 0.04); },
     {3.0, 1, 0, 0.0, 10.04}},
    {"change-100ms-late", &kFollowing, 15.5, [](Bench& b, double t0) { change(b, t0, 0.1); },
     {3.0, 1, 0, 0.0, 10.1}},
    //! the talker keeps its time and says nothing
    {"own-verdict", &kFollowing, 13.5, [](Bench& b, double t0) {
         b.story.ours.run(t0, 0.0, -40.0);
         b.story.ours.join(t0 + kSec, b.story.talker, 0.0, kSec);
         our_breaks(b, t0, {0.0, 1.0});
     }, {3.0, 1, 0, 0.0, 8.0}},
    {"better-grandmaster", &kFollowing, 12.5, better, {3.0, 1, 0, 0.0, 7.08}},
    {"one-lost", &kFollowing, 11.0, [](Bench& b, double t0) { far_with(b, t0, story::Fault::LOSE); },
     {3.0, 1, 0, 0.0, 10.0}},
    //! PDUs lost in one piece leave their frames silent, and nothing moves
    {"two-lost", &kFollowing, 11.0, [](Bench& b, double t0) { far_with_loss(b, t0, 2); },
     {3.0, 0, 0, 0.0, 10.0}, 0, Moves{0, 0, 2 * kFramesPerPdu, 0}},
    {"twenty-lost", &kFollowing, 11.0, [](Bench& b, double t0) { far_with_loss(b, t0, 20); },
     {3.0, 0, 0, 0.0, 10.0}, 0, Moves{0, 0, 20 * kFramesPerPdu, 0}},
    //! Ten PDUs further is beyond the queue: that PDU is dropped, and the next goes after the last frame. So the
    //! sound is one PDU ahead, until the timestamps put it back
    {"jump-of-10", &kFollowing, 11.0, [](Bench& b, double t0) { far_with_jump(b, t0, 10); },
     {3.0, 2, 0, 0.0, 10.0}, 0, Moves{2, 2 * kFramesPerPdu, kFramesPerPdu, 1}, kFaultS},
    //! the lost PDU's frames are silent; before the change of the rule, old samples played there
    {"jump-of-10-then-lost", &kFollowing, 11.0, [](Bench& b, double t0) {
         far_with_jump(b, t0, 10);
         b.story.faults[b.pdu_at(t0 + kFaultS * kSec) + 4] = story::Fault::LOSE;
     }, {3.0, 2, 0, 0.0, 10.0}, 0, Moves{2, 2 * kFramesPerPdu, 2 * kFramesPerPdu, 1}, kFaultS},
    //! A talker that starts again with a far number. Its first PDU would go 85 frames ahead of the reader, so the last
    //! frame is 84 ahead and stays known until it is 256 behind: 340 frames, in which 57 PDUs come. The new start is
    //! 48 frames ahead: 36 nearer, and 36 back at the return
    {"jump-of-100", &kFollowing, 11.0, [](Bench& b, double t0) { far_with_jump(b, t0, 100); },
     {3.0, 2, 0, 0.0, 10.0}, 57, Moves{2, 2 * 36, 57 * kFramesPerPdu, 0}, kFaultS, 57},
    //! The same where the queue's frame counter, which wraps, would put the PDU's timestamp inside the queue. The
    //! timestamp is seconds away, so the new start is the same. It is 3.02 s in the past, which reads as the future
    {"jump-of-100-near-by-wrap", &kFollowing, 11.0, [](Bench& b, double t0) { far_with_jump(b, t0, 100, 1000.0); },
     {3.0, 2, 0, 0.0, 10.0}, 57, Moves{2, 2 * 36, 57 * kFramesPerPdu, 0}, kFaultS, 57},
    //! the same place in the frame counter, one turn of 65536 frames nearer: 1.66 s in the past, which reads as late
    {"jump-of-100-late-by-wrap", &kFollowing, 11.0, [](Bench& b, double t0) {
         far_with_jump(b, t0, 100, 1000.0 - 65536.0);
     }, {3.0, 2, 0, 0.0, 10.0}, 57, Moves{2, 2 * 36, 57 * kFramesPerPdu, 0}, kFaultS, 57},
    //! six numbers come twice: their PDUs are dropped, and the sound is six PDUs nearer until the timestamps are used
    {"back-by-6", &kFollowing, 11.0, [](Bench& b, double t0) { far_with_jump(b, t0, -6); },
     {3.0, 2, 0, 0.0, 10.0}, 6, Moves{2, 2 * 6 * kFramesPerPdu, 6 * kFramesPerPdu, 0}, kFaultS},
    {"repeated", &kFollowing, 11.0, [](Bench& b, double t0) { far_with(b, t0, story::Fault::REPEAT); },
     {3.0, 1, 0, 0.0, 10.0}, 1},
    {"swapped", &kFollowing, 11.0, [](Bench& b, double t0) { far_with(b, t0, story::Fault::SWAP); },
     {3.0, 1, 0, 0.0, 10.0}, 1},
    {"one-in-1000-lost", &kFollowing, 11.0, [](Bench& b, double t0) {
         far(b, t0);
         b.story.rare_loss.add(t0, kNever);
     }, {3.0, 1, 0, 0.0, 10.0}},
    {"noisy-syncs", &kFollowing, 12.5, [](Bench& b, double t0) {
         our_breaks(b, t0, {0.0});
         b.story.ours.noise(t0, t0 + 5.0 * kSec, 3e3);
     }, {3.0, 1, 0, 0.0, 7.0}},
    {"changes-for-5s", &kFollowing, 17.5, [](Bench& b, double t0) {
         apart(b, t0, 5.0);
         our_breaks(b, t0, {0.0, 2.0, 4.0, 5.0});
         talker_tu(b, t0, 7.0);
     }, {3.0, 1, 0, 0.0, 12.0}},
    //! Our time ends 10 frames ahead of the talker's. After the hold the timestamps name a place 10 frames nearer
    {"ten-frames-ahead", &kFollowing, 9.0, [](Bench& b, double t0) {
         b.story.ours.run(t0, 10.0 / kFramesPerS * kSec, 0.0);
         our_breaks(b, t0, {0.0});
     }, {3.0, 1, 0, 0.0, 7.0}, 0, Moves{1, 10, 0, 0}},
    //! two holds of 8 s are not one of 16 s
    {"two-holds", &kFollowing, 18.0, [](Bench& b, double t0) {
         talker_tu(b, t0, 3.0);
         b.story.talker_tu.add(t0 + 9.0 * kSec, t0 + 12.0 * kSec);
     }, with_holds({3.0, 0, 0, 0.0, 17.0}, 2)},
    {"tu-for-20s", &kFollowing, 38.0, [](Bench& b, double t0) {
         apart(b, t0, 18.0);
         talker_tu(b, t0, 20.0);
     }, {3.0, 1, 1, 0.0, 25.0, 15.0, 25.0, 37.5}},
    //! The hold ends 21 quarters after tu, at the 60th, the 61st and the 62nd quarter: from the 61st on it is lost
    {"tu-to-the-60th", &kFollowing, 16.0, [](Bench& b, double t0) { talker_tu(b, t0, 9.75); },
     {3.0, 1, 0, 0.0, 14.75}},
    {"tu-to-the-61st", &kFollowing, 28.0, [](Bench& b, double t0) { talker_tu(b, t0, 10.0); },
     {3.0, 1, 1, 0.0, 15.0, 15.0, 15.0, 27.5}},
    {"tu-to-the-62nd", &kFollowing, 28.0, [](Bench& b, double t0) { talker_tu(b, t0, 10.25); },
     {3.0, 1, 1, 0.0, 15.25, 15.0, 15.25, 27.5}},
    //! tu stays 1, so the stream is counted to the end
    {"tu-first-our-change", &kTuFirst, 12.5, [](Bench& b, double t0) { our_breaks(b, t0, {0.0}); },
     counted_to_the_end({3.0, 1, 0, 0.0, 7.0})},
    //! The stream goes back to its timestamps when the hold ends. If a CRF stream is followed, tu can fall in the AAF
    //! stream up to 2 ms earlier than there: then some PDUs come between tu and the hold, and the slip comes with them
    {"tu-first-falls", &kTuFirst, 10.5, [](Bench& b, double t0) { b.story.talker_tu.end(t0); },
     {3.0, 1, 0, 0.0, 5.0}, 0, std::nullopt, 0.0},
    //! the same, and tu comes again. Now it counts, and after 15 s of it the lock is lost
    {"tu-first-returns", &kTuFirst, 21.5, [](Bench& b, double t0) {
         b.story.talker_tu.end(t0);
         b.story.talker_tu.add(t0 + 6.0 * kSec, kNever);
     }, counted_to_the_end(still_lost(with_holds({3.0, 1, 1, 0.0, 21.5, 21.0}, 2))), 0, std::nullopt, 0.0},
    //! the two times drift apart and nobody says so: the servo locks to the new rate, and the sound goes on, with slips
    //! Our own time alone moves by 20 ppm. The rest of the window is a quarter of it or more, so its mean moves by 5 ppm
    //! or more: over the servo's 2 ppm, and the lock falls at its end. In 60 s, 40 ppm are 115 frames that the queue has
    //! no room for: at most 20 PDUs of 6 frames are dropped.
    {"tu-first-apart", &kTuFirst, 60.0, [](Bench& b, double t0) { apart(b, t0, kNever); },
     {kNever, 20, 1, -1.0, -1.0, -1.0, 0.0, 8.0, true, 1, true, false}},
    {"alone-talker-tu", &kAlone, 10.5, [](Bench& b, double t0) { talker_tu(b, t0, 0.25); },
     {3.0, 1, 0, 0.0, 5.25}},
    //! our own verdict was 1 at the lock, and a grandmaster comes
    {"alone-then-grandmaster", &kAlone, 10.5, [](Bench& b, double t0) { b.story.no_sync.end(t0); },
     {3.0, 0, 0, 0.0, 5.0}},
    {"bind", &kBind, 15.0, [](Bench&, double) {}, {kNever, kNoLimit, 0, -1.0, -1.0, -1.0, 0.0, 11.0}},
    {"bind-tu-falls", &kBind, 15.0, [](Bench& b, double t0) { talker_tu(b, t0, 0.7); },
     {kNever, kNoLimit, 0, -1.0, -1.0, -1.0, 0.0, 11.0}},
};
constexpr int kRowCount = sizeof kRows / sizeof kRows[0];

struct Options {
    int source = -1;     //! 0 AAF, 1 CRF, -1 both
    std::vector<std::string> rows;   //! none: all
    int phases = 1;
    int jobs = 4;
};

//! what the children share with the parent
struct Shared {
    sem_t slots;
    Seen seen[2][kMaxPhases][kRowCount];
};

bool wanted(const Options& o, const Row& r) {
    return o.rows.empty() || std::find(o.rows.begin(), o.rows.end(), r.name) != o.rows.end();
}

void wait_children() {
    while (wait(nullptr) > 0) {}
}

//! one row, in a child process
void run_row(Bench& bench, const Row& row, bool crf, Seen& out) {
    const double t0 = bench.now_ns();
    row.tell(bench, t0);
    bench.start_grading();
    if (!row.start->locked) {
        bench.start_talker();
        bench.follow(crf);
    }
    bench.run_for(row.run_s);
    out = bench.result();
}

//! all rows of one start, for one reference, in a child process
void run_start(const Options& o, const Start& start, bool crf, Shared& shared) {
    sem_wait(&shared.slots);
    const milan::tb::Model<Vclock_hold_wrap> model;
    Bench bench(model.get(), start.talker_ppm, start.our_ppm);
    if (start.tu_from_start) bench.story.talker_tu.add(0.0, kNever);
    if (start.no_grandmaster) bench.story.no_sync.add(0.0, kNever);
    bench.reset();
    if (start.locked) {
        bench.start_talker();
        bench.follow(crf);
        if (!bench.run_to_lock(kLockLimit)) {
            sem_post(&shared.slots);
            return;
        }
        bench.run_for(3.0);
        bench.run_to_window(0.0);
    } else {
        bench.run_for(0.05);
    }
    for (int phase = 0; phase < o.phases; ++phase) {
        if (phase > 0) bench.run_for(kServoWindow / o.phases);
        for (int i = 0; i < kRowCount; ++i) {
            if (kRows[i].start != &start || !wanted(o, kRows[i])) continue;
            if (fork() == 0) {
                sem_wait(&shared.slots);
                run_row(bench, kRows[i], crf, shared.seen[crf][phase][i]);
                sem_post(&shared.slots);
                _exit(0);
            }
        }
    }
    sem_post(&shared.slots);
    wait_children();
}

bool near(double got, double want, double slack) { return got >= want - 0.05 && got <= want + slack; }

//! the samples that the queue never got or did not take
long missing_frames(const Row& row, const Seen& s) {
    return kFramesPerPdu * (s.gone_pdus + static_cast<long>(row.missed));
}

//! What was heard. A frame counts as heard only with a sample that the talker sent just before, so silence fails, and
//! so does old sound.
void grade_sound(milan::tb::Checker& check, const std::string& name, const Row& row, const Seen& s) {
    const auto that = [&](const char* what, bool ok) { check.that((name + ": " + what).c_str(), ok); };
    const Limits& l = row.limits;
    if (row.start->locked) {
        const long lost = missing_frames(row, s) + s.slip_frames;
        that("the sound runs when the row begins", s.sounding);
        that("real samples are heard but for lost PDUs and the slip", s.heard >= s.frames - lost - 1);
    } else {
        that("the first sample is heard in time", s.first_sample_s >= 0.0 && s.first_sample_s <= kFirstSample);
        that("real samples are heard from then on", s.heard >= (row.run_s - kFirstSample) * kFramesPerS - s.slip_frames);
    }
    that("no sample is older than the one before it", s.back == 0);
    if (l.by_time) that("the sound is at the timestamps' place in the end", placed_by_time(s.ahead_frames));
    that("the sound is at the timestamps' place between two holds", s.bad_place == 0);
    //! the frames are our own clock's, which is up to 100 ppm slow
    that("the row lasts its time", s.frames >= (row.run_s * (1.0 - 100e-6) - 0.001) * kFramesPerS);
}

//! How far the sound moved, how long it was silent, and what was dropped
void grade_moves(milan::tb::Checker& check, const std::string& name, const Row& row, const Seen& s) {
    const auto that = [&](const char* what, bool ok) { check.that((name + ": " + what).c_str(), ok); };
    const Limits& l = row.limits;
    that("the sound slips at most as often as allowed", s.slips <= l.slips);
    if (l.slips != kNoLimit)
        that("no silence but for lost PDUs and the slip", s.silent <= missing_frames(row, s) + s.slip_frames);
    that("a repeated or late PDU is dropped, and no other", s.untimed == row.dropped);
    if (!row.moves) return;
    that("the slips, and their frames", s.slips == row.moves->slips && s.slip_frames == row.moves->slip_frames);
    that("the silent frames", s.silent == row.moves->silent);
    that("the PDUs beyond the queue", s.early == row.moves->early);
}

//! When the sound slips: as the hold ends, or where the row makes one in it
void grade_slip_times(milan::tb::Checker& check, const std::string& name, const Row& row, const Seen& s) {
    const int held = s.slips - s.return_slips;
    const bool in_time = row.held_slip_at >= 0.0 && s.held_slip_s >= row.held_slip_at &&
                         s.held_slip_s <= row.held_slip_at + kJumpHeard;
    check.that((name + ": the sound slips only when the hold ends, or where the row makes it").c_str(),
               held == 0 || (held == 1 && in_time));
}

//! When the hold begins and ends, and when it gives up the lock, in quarters of a second
void grade_hold(milan::tb::Checker& check, const std::string& name, const Limits& l, const Seen& s) {
    const auto that = [&](const char* what, bool ok) { check.that((name + ": " + what).c_str(), ok); };
    if (l.hold_from < 0.0) {
        that("no hold", s.holds == 0);
        return;
    }
    const double slack = s.own_tu_until_s < 0.0 ? kQuarter : 2 * kQuarter;
    that("the number of holds", s.holds == l.holds);
    that("the hold begins", near(s.hold_from_s, l.hold_from, slack));
    that("each hold begins at its first uncertain moment", s.bad_start == 0);
    that("each hold that ends does so with the 21st quarter of certain time", s.bad_end == 0);
    if (l.locked_at_end) that("the hold ends", s.last_hold.ended() && near(s.hold_until_s, l.hold_until, slack));
    if (l.unlock_at < 0.0) return;
    that("the unlock comes at its time", near(s.unlock_s, l.unlock_at, kQuarter));
    that("the unlock comes with the 61st quarter of the hold", at_quarter(s.unlock_quarters, kLostQuarters, s.unlock_lag_us));
}

void print_hold(const char* which, int number, const Hold& h) {
    std::printf("    hold %d (%s): from %.2f s, %.1f us after the first uncertain moment; its end at quarter %d after %.1f us\n",
                number, which, h.from_s, h.lag_us, h.end_quarters, h.end_lag_us);
}

//! `window_left`: seconds from the row's begin to the end of the servo's window
void grade(milan::tb::Checker& check, const std::string& name, const Row& row, const Seen& s, double window_left) {
    const Limits& l = row.limits;
    const auto that = [&](const char* what, bool ok) { check.that((name + ": " + what).c_str(), ok); };
    that("the row ran", s.done);
    if (!s.done) return;
    std::printf("%-34s heard %7.3f of %7.3f s  off %7.2f ppm  slips %3d (%ld)  silent %5ld  unlocks %d @%6.2f"
                "  held slip @%6.3f, at the return %d  lock @%6.2f  hold %6.2f..%6.2f  own tu ..%5.2f  gone %d late %u early %u untimed %u"
                "  ahead %.2f back %d  lost at quarter %d after %.1f us\n",
                name.c_str(), static_cast<double>(s.heard) / kFramesPerS, static_cast<double>(s.frames) / kFramesPerS,
                s.off_ppm, s.slips, s.slip_frames, s.silent, s.unlocks, s.unlock_s, s.held_slip_s, s.return_slips, s.lock_s, s.hold_from_s,
                s.hold_until_s, s.own_tu_until_s, s.gone_pdus, s.late, s.early, s.untimed, s.ahead_frames, s.back,
                s.unlock_quarters, s.unlock_lag_us);
    if (s.holds) print_hold("last", s.holds, s.last_hold);
    if (s.bad_start) print_hold("first with a wrong begin", s.bad_start, s.bad_start_hold);
    if (s.bad_end) print_hold("first with a wrong end", s.bad_end, s.bad_end_hold);
    if (s.bad_place) std::printf("    before hold %d the sound was %.2f frames ahead\n", s.bad_place, s.bad_place_frames);
    if (s.bad_verdict_s >= 0.0) std::printf("    our own verdict is wrong at %.3f s\n", s.bad_verdict_s);
    grade_sound(check, name, row, s);
    that("our own verdict lasts 2 s after each break", s.bad_verdict_s < 0.0);
    that("the audio clock stays with the talker's", std::fabs(s.off_ppm) <= l.off_ppm);
    grade_moves(check, name, row, s);
    that("unlocks of the clock domain", s.unlocks == l.unlocks);
    that("the lock at the end", s.locked == l.locked_at_end);
    if (l.hold_from >= 0.0) grade_slip_times(check, name, row, s);
    grade_hold(check, name, l, s);
    if (l.unlock_at_window_end)
        that("the unlock comes at the end of the servo's window", std::fabs(s.unlock_s - window_left) <= kWindowSlack);
    if (l.lock_until >= 0.0) that("a lock comes in time", s.lock_s >= l.lock_from && s.lock_s <= l.lock_until);
}

//! the names in a list; one that no row has would grade nothing, so it is refused
std::vector<std::string> read_rows(const std::string& list) {
    std::vector<std::string> rows;
    std::istringstream in(list);
    for (std::string name; std::getline(in, name, ',');) {
        if (std::none_of(std::begin(kRows), std::end(kRows), [&](const Row& r) { return name == r.name; }))
            throw std::invalid_argument("no row " + name);
        rows.push_back(name);
    }
    return rows;
}

int read_source(const std::string& name) {
    if (name != "crf" && name != "aaf") throw std::invalid_argument("no source " + name);
    return name == "crf";
}

int read_count(const std::string& value) {
    int count = 0;
    const char* const last = value.data() + value.size();
    const auto [end, error] = std::from_chars(value.data(), last, count);
    if (error != std::errc() || end != last || count < 1) throw std::invalid_argument("not a count: " + value);
    return count;
}

Options read_options(int argc, char** argv) {
    Options o;
    for (int i = 1; i < argc; i += 2) {
        const std::string key = argv[i];
        if (i + 1 == argc) throw std::invalid_argument("no value for " + key);
        const std::string value = argv[i + 1];
        if (key == "--source") o.source = read_source(value);
        else if (key == "--row") o.rows = read_rows(value);
        else if (key == "--phases") o.phases = std::min(kMaxPhases, read_count(value));
        else if (key == "--jobs") o.jobs = read_count(value);
        else throw std::invalid_argument("unknown option " + key);
    }
    return o;
}

}  // namespace

int main(int argc, char** argv) {
    Options o;
    try {
        o = read_options(argc, argv);
    } catch (const std::invalid_argument& e) {
        std::fprintf(stderr, "Vclock_hold: %s\n", e.what());
        return 2;
    }
    void* memory = mmap(nullptr, sizeof(Shared), PROT_READ | PROT_WRITE, MAP_SHARED | MAP_ANONYMOUS, -1, 0);
    if (memory == MAP_FAILED) {
        std::perror("mmap");
        return 2;
    }
    auto* shared = static_cast<Shared*>(memory);
    std::uninitialized_value_construct_n(shared, 1);
    sem_init(&shared->slots, 1, static_cast<unsigned>(o.jobs));
    for (const Start* start : {&kFollowing, &kTuFirst, &kAlone, &kBind}) {
        for (int crf = 0; crf < 2; ++crf) {
            if (o.source >= 0 && o.source != crf) continue;
            bool any = false;
            for (const Row& r : kRows) any |= r.start == start && wanted(o, r);
            if (any && fork() == 0) {
                run_start(o, *start, crf != 0, *shared);
                _exit(0);
            }
        }
    }
    wait_children();

    milan::tb::Checker check{"clock_hold"};
    for (int crf = 0; crf < 2; ++crf) {
        if (o.source >= 0 && o.source != crf) continue;
        for (int i = 0; i < kRowCount; ++i) {
            if (!wanted(o, kRows[i])) continue;
            for (int phase = 0; phase < o.phases; ++phase) {
                const std::string name = std::string(crf ? "crf " : "aaf ") + kRows[i].name + " @" + std::to_string(phase);
                grade(check, name, kRows[i], shared->seen[crf][phase][i], kServoWindow * (1.0 - double(phase) / o.phases));
            }
        }
    }
    return check.report();
}
