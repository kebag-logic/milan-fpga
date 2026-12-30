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
    double own_tu_until = -1.0;
    bool unlock_at_window_end = false;   //! the servo gives up by itself, at the end of the window that t0 lies in
};
//! The rule counts in quarters of a second: our own verdict and the hold can each end one quarter later
constexpr double kSlack = 0.5;
//! The end of a servo window is known to one tick of its clock, 1 ms; the servo then computes for less than another
constexpr double kWindowSlack = 0.002;

struct Row {
    const char* name;
    const Start* start;
    double run_s;
    void (*tell)(Bench&, double t0);
    Limits limits;
    unsigned dropped = 0;         //! repeated and late PDUs, which must not move the stream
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
//! our time is 3 s away from the talker's for 3 s
void far(Bench& b, double t0) {
    b.story.ours.run(t0, 3.0 * kSec, 0.0);
    b.story.ours.join(t0 + 3.0 * kSec, b.story.talker, 0.0, kSec);
    our_breaks(b, t0, {0.0, 3.0});
    talker_tu(b, t0, 2.0);
}
void far_with(Bench& b, double t0, story::Fault fault) {
    far(b, t0);
    b.story.faults[b.pdu_at(t0 + 1.5 * kSec)] = fault;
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
     }, {3.0, 1, 0, 0.0, 7.0, -1.0, -1.0, -1.0, 2.0}},
    {"changes-for-5s", &kFollowing, 17.5, [](Bench& b, double t0) {
         apart(b, t0, 5.0);
         our_breaks(b, t0, {0.0, 2.0, 4.0, 5.0});
         talker_tu(b, t0, 7.0);
     }, {3.0, 1, 0, 0.0, 12.0}},
    {"tu-for-20s", &kFollowing, 38.0, [](Bench& b, double t0) {
         apart(b, t0, 18.0);
         talker_tu(b, t0, 20.0);
     }, {3.0, 1, 1, 0.0, 25.0, 15.0, 25.0, 37.5}},
    {"tu-first-our-change", &kTuFirst, 12.5, [](Bench& b, double t0) { our_breaks(b, t0, {0.0}); },
     {3.0, 1, 0, 0.0, 7.0}},
    {"tu-first-falls", &kTuFirst, 10.5, [](Bench& b, double t0) { b.story.talker_tu.end(t0); },
     {3.0, 1, 0, 0.0, 5.0}},
    //! the two times drift apart and nobody says so: the servo locks to the new rate, and the sound goes on, with slips
    //! Our own time alone moves by 20 ppm. The rest of the window is a quarter of it or more, so its mean moves by 5 ppm
    //! or more: over the servo's 2 ppm, and the lock falls at its end.
    {"tu-first-apart", &kTuFirst, 60.0, [](Bench& b, double t0) { apart(b, t0, kNever); },
     {kNever, 4, 1, -1.0, -1.0, -1.0, 0.0, 8.0, -1.0, true}},
    {"alone-talker-tu", &kAlone, 10.5, [](Bench& b, double t0) { talker_tu(b, t0, 0.25); },
     {3.0, 1, 0, 0.0, 5.25}},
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

bool near(double got, double want) { return got >= want - 0.05 && got <= want + kSlack; }

//! `window_left`: seconds from the row's begin to the end of the servo's window
void grade(milan::tb::Checker& check, const std::string& name, const Row& row, const Seen& s, double window_left) {
    const Limits& l = row.limits;
    const auto that = [&](const char* what, bool ok) { check.that((name + ": " + what).c_str(), ok); };
    that("the row ran", s.done);
    if (!s.done) return;
    std::printf("%-34s off %7.2f ppm  slips %3d (%ld)  silent %5ld  unlocks %d @%6.2f  lock @%6.2f  hold %6.2f..%6.2f"
                "  own tu ..%5.2f  gone %d late %u early %u untimed %u\n",
                name.c_str(), s.off_ppm, s.slips, s.slip_frames, s.silent, s.unlocks, s.unlock_s, s.lock_s,
                s.hold_from_s, s.hold_until_s, s.own_tu_until_s, s.gone_pdus, s.late, s.early, s.untimed);
    that("the audio clock stays with the talker's", std::fabs(s.off_ppm) <= l.off_ppm);
    that("the sound slips at most as often as allowed", s.slips <= l.slips);
    if (l.slips != kNoLimit)
        that("no silence but for lost PDUs and the slip", s.silent <= kFramesPerPdu * s.gone_pdus + s.slip_frames);
    that("a repeated or late PDU is dropped, and no other", s.untimed == row.dropped);
    that("unlocks of the clock domain", s.unlocks == l.unlocks);
    that("locked at the end", s.locked);
    if (l.hold_from < 0.0) {
        that("no hold", s.hold_from_s < 0.0);
    } else {
        that("the hold begins", near(s.hold_from_s, l.hold_from));
        that("the hold ends", near(s.hold_until_s, l.hold_until));
    }
    if (l.unlock_at >= 0.0) that("the unlock comes at its time", near(s.unlock_s, l.unlock_at));
    if (l.unlock_at_window_end)
        that("the unlock comes at the end of the servo's window", std::fabs(s.unlock_s - window_left) <= kWindowSlack);
    if (l.lock_until >= 0.0) that("a lock comes in time", s.lock_s >= l.lock_from && s.lock_s <= l.lock_until);
    if (l.own_tu_until >= 0.0) that("our own verdict falls 2 s after the break", near(s.own_tu_until_s, l.own_tu_until));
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
