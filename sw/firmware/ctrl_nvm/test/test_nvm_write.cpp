// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// test_nvm_write.cpp - the write path of the saved-state store (#665 lanes F1
// and FT; GoogleTest): the commit and its atomicity rules
// (docs/design/SAVED_STATE_FASTCONNECT.md section 7;
// SAVED_STATE_MATERIALIZATION.md section 15.1 DR2a, DR2b, DR2c and DR5), the
// writer held while a slot's authority is unknown, the time base, the
// command-master waits, the power cut at every write step and the service
// bound. The round trip against the recorded vectors is test_nvm_vector.cpp.
//
// One test per check of the hand-rolled suite this replaces
// (nvm_checks_write.py until #665 FT), under the check's own name. Where that
// suite decoded a slot to find one changed value, the test compares the whole
// slot with the container nvm_klj3.py assembles for the same records.

#include <gtest/gtest.h>

#include <array>
#include <cstdlib>
#include <string>
#include <tuple>
#include <utility>
#include <vector>

#include "fw_gtest.hpp"
#include "nvm_c.hpp"
#include "nvm_suite.hpp"

namespace nvm_test {
namespace {

//! The port's no-progress bound on one wait (LS_POLL_MAX); a drain reads once more.
constexpr long long kPollMax = 4096;

std::string num(long long v) { return std::to_string(v); }

//! The last record of the shape with a new payload.
std::pair<unsigned, Bytes> one_change(unsigned seed) {
    const unsigned rid = rids().back();
    return {rid, value(rid, seed)};
}

std::vector<std::string> concat(std::vector<std::string> a, const std::vector<std::string>& b) {
    a.insert(a.end(), b.begin(), b.end());
    return a;
}

std::vector<long long> gaps(const std::vector<std::uint64_t>& at) {
    std::vector<long long> out;
    for (std::size_t k = 1; k < at.size(); ++k) {
        out.push_back(static_cast<long long>(at[k]) - static_cast<long long>(at[k - 1]));
    }
    return out;
}

bool all_at_least(const std::vector<long long>& v, long long floor) {
    for (const long long x : v) {
        if (x < floor) {
            return false;
        }
    }
    return true;
}

// A console commit on a blank board writes slot A with the all-erased
// container at sequence 1, byte for byte as nvm_klj3.py writes it, in one
// erase and one program per page.
TEST_P(NvmBoth, first_commit_bytes) {
    Files f;
    const Result r = go(port(), f, {"--blank", "--boot", "--commit", "--dump-slot-a", "a.bin"});
    EXPECT_TRUE(r.at("ok") == 1 && r.at("seq") == 1 && r.at("auth") == 0 && r.at("erases") == 1 &&
                r.at("programs") == pages())
        << "first commit: " << r.text();
    EXPECT_TRUE(slot_holds(f.blobs["a.bin"], fx().blob("erased@1"))) << "the first container differs from nvm_klj3.py's";
    if (port() == Port::Litespi) {
        EXPECT_TRUE(r.at("ls_se") == 1 && r.at("ls_pp") == pages() && r.at("ls_wren") == r.at("ls_se") + r.at("ls_pp"))
            << "LiteSPI command sequence: " << r.text();
    }
}

// A change to the first record of every group commits into the slot that is
// not authoritative, at the next sequence, byte for byte as nvm_klj3.py writes
// the same records; the authoritative slot is untouched; and a boot from the
// result applies exactly the changed values (the round trip).
TEST_P(NvmBoth, change_commit_bytes) {
    Files f = fx().files({{"g.bin", "golden@5"}});
    std::vector<std::string> words = {"--slot-b", "g.bin", "--boot", "--protect-auth"};
    for (const auto& [rid, payload] : fx().payloads("changed5c_firsts")) {
        words.insert(words.end(), {"--set", set_word(rid, payload)});
    }
    words.insert(words.end(), {"--until-idle", "--dump-slot-a", "a.bin", "--dump-slot-b", "b.bin"});
    Result r = go(port(), f, words);
    EXPECT_TRUE(r.at("ok") == 1 && r.at("seq") == 6 && r.at("auth") == 0 && r.at("stale") == 0 && r.at("dirty") == 0 &&
                r.at("pending") == 0)
        << "change commit: " << r.text();
    EXPECT_TRUE(slot_holds(f.blobs["a.bin"], fx().blob("changed5c@6")))
        << "the committed container differs from nvm_klj3.py's for the same records";
    EXPECT_TRUE(slot_holds(f.blobs["b.bin"], fx().blob("golden@5"))) << "the authoritative slot changed";
    if (port() == Port::Litespi) {
        EXPECT_TRUE(r.at("ls_se") == 1 && r.at("ls_pp") == pages()) << "LiteSPI command sequence: " << r.text();
    }
    r = go(port(), f, {"--slot-a", "a.bin", "--slot-b", "b.bin", "--boot", "--dump-state", "st"});
    EXPECT_TRUE(r.at("auth") == 0 && r.at("seq") == 6) << "boot after the commit: " << r.text();
    expect_state(f, "st", fx().payloads("changed5c"));
}

// DR2a: a change commits after the 1,000 ms first-dirty window and not before,
// and a second change inside the window does not extend it.
void debounce_window(Port port) {
    Files f = fx().files({{"g.bin", "golden@5"}});
    const auto [rid, new1] = one_change(1);
    const Bytes new2 = one_change(2).second;
    const std::vector<std::string> one = {"--slot-b", "g.bin", "--boot", "--set", set_word(rid, new1)};
    Result r = go(port, f, concat(one, {"--run-ms", "990"}));
    EXPECT_EQ(r.at("erases"), 0) << "an erase inside the debounce window: " << r.at("erases");
    r = go(port, f, concat(one, {"--run-ms", "990", "--run-ms", "60"}));
    EXPECT_EQ(r.at("erases"), 1) << "no erase 1,050 ms after the change: " << r.at("erases");
    r = go(port, f, concat(one, {"--run-ms", "500", "--set", set_word(rid, new2), "--run-ms", "560"}));
    EXPECT_EQ(r.at("erases"), 1) << "a second change extended the first-dirty window";
}

// A change the running capture takes leaves no window behind it, so the next
// change gets its own full window: a change to the last record, and one to the
// very record the capture examines next; a change the capture has passed opens
// one of its own.
TEST_P(NvmBoth, debounce) {
    debounce_window(port());
    Files f = fx().files({{"g.bin", "golden@5"}});
    const unsigned rid = rids().back();
    const unsigned first = rids().front();
    // the capture has latched nothing yet: it takes a change to the last
    // record, and one to the first, the record it examines next
    for (const unsigned taken : {rid, first}) {
        const Result r = go(port(), f,
                         {"--slot-b", "g.bin", "--boot", "--set-pattern", "1", "--until-phase", num(NVM_P_CAPTURE),
                          "--set", set_word(taken, value(taken, 1)), "--until-idle", "--run-ms", "5000", "--mark",
                          "--set", set_word(taken, value(taken, 2)), "--until-idle"});
        EXPECT_TRUE(r.at("ok") == 2 && in(after_mark(r, 1), 1000 * kMs, 1050 * kMs))
            << "a change after a commit that took one mid-capture (record 0x" << std::hex << taken << std::dec
            << "): erase " << after_mark(r, 1) << " us after it, want 1,000 to 1,050 ms: " << r.text();
    }
    // the capture is over: a change now is the next save's, which starts at the
    // first idle step after the save in flight, not after a window (#920)
    const Result r = go(port(), f,
                     {"--slot-b", "g.bin", "--boot", "--set", set_word(rid, one_change(1).second), "--until-phase",
                      num(NVM_P_SEAL), "--mark", "--set", set_word(first, value(first, 9)), "--until-idle"});
    EXPECT_TRUE(r.at("ok") == 2 && r.ok_at.size() == 2u && r.erases.size() == 2u && r.erases[1] > r.ok_at[0] &&
                r.erases[1] - r.ok_at[0] < 100 * kMs && after_mark(r, 1) < 1000 * kMs)
        << "a change after the capture: erase " << after_mark(r, 1) << " us after it and "
        << (r.erases.size() == 2u && !r.ok_at.empty() ? static_cast<long long>(r.erases[1] - r.ok_at[0]) : -1)
        << " us after the first commit, want under 100 ms, no window: " << r.text();
}

// #920 (#665's ruling of 2026-11-15, item 1): a change marked
// during a running capture joins it. One to a record no capture holds, marked
// once the capture has passed it, has the capture walk again for it, so one
// save holds every change; the walk again also takes a new record ahead of it.
// A change to a record the capture has taken is the next save's, on the first
// walk once the cursor has passed it or reached the end and on any later walk,
// and so is one after a failed attempt's capture took it; the next save starts
// at the first idle step after the save in flight. On a failed attempt's
// retry, a record in flight the capture has yet to reach joins.
TEST_P(NvmBoth, capture_joins) {
    const std::vector<unsigned> ids = rids();
    const unsigned behind = ids[0], a = ids[1], ahead = ids[2], b = ids.back();
    const std::vector<std::string> start = {"--slot-b", "g.bin", "--boot", "--set", set_word(a, value(a, 1)), "--set",
                                            set_word(b, value(b, 1)), "--until-phase", num(NVM_P_CAPTURE)};
    const std::vector<std::string> keep = {"--until-idle", "--dump-slot-a", "a.bin", "--dump-slot-b", "b.bin"};
    const auto restored = [this](Files& f, const Payloads& want, const std::string& what) {
        const Result boot = go(port(), f, {"--slot-a", "a.bin", "--slot-b", "b.bin", "--boot", "--dump-state", "st"});
        EXPECT_TRUE(boot.at("auth") >= 0) << what << ": " << boot.text();
        expect_state(f, "st", with(fx().payloads("golden"), want), what);
    };
    struct Case {
        const char* what;
        std::vector<std::string> words;
        long long ok;
        Payloads want;
    };
    const Case cases[] = {
        {"a record before the cursor no capture holds joins: the capture walks again for it",
         concat(start, {"--service", "1", "--set", set_word(behind, value(behind, 1))}), 1,
         {{a, value(a, 1)}, {b, value(b, 1)}, {behind, value(behind, 1)}}},
        {"a record the capture took, behind the cursor, is the next save's",
         concat(start, {"--service", "1", "--set", set_word(a, value(a, 2))}), 2,
         {{a, value(a, 2)}, {b, value(b, 1)}}},
        {"a record the capture took, the cursor at the end, is the next save's",
         concat(start, {"--service", "2", "--set", set_word(b, value(b, 2))}), 2,
         {{a, value(a, 1)}, {b, value(b, 2)}}},
        {"the walk again takes a new record ahead of the cursor, one the capture took is the next save's",
         concat(start, {"--service", "1", "--set", set_word(behind, value(behind, 1)), "--service", "3", "--set",
                        set_word(ahead, value(ahead, 1)), "--set", set_word(a, value(a, 3)), "--set",
                        set_word(b, value(b, 3))}),
         2, {{a, value(a, 3)}, {b, value(b, 3)}, {behind, value(behind, 1)}, {ahead, value(ahead, 1)}}},
    };
    for (const Case& c : cases) {
        Files f = fx().files({{"g.bin", "golden@5"}});
        const Result r = go(port(), f, concat(c.words, keep));
        EXPECT_TRUE(r.at("ok") == c.ok && r.erases.size() == static_cast<std::size_t>(c.ok) && r.at("dirty") == 0 &&
                    r.at("pending") == 0 && r.at("failed") == 0)
            << c.what << ": " << r.text();
        if (c.ok == 2) {
            EXPECT_TRUE(r.ok_at.size() == 2u && r.erases.size() == 2u && r.erases[1] > r.ok_at[0] &&
                        r.erases[1] - r.ok_at[0] < 100 * kMs)
                << c.what << ": the next save waited for a window: " << r.text();
        }
        restored(f, c.want, c.what);
    }
    // a failed attempt: its retry's capture walks from the first record, and a
    // record in flight it has yet to reach joins it, a new work set: one ahead
    // of the cursor, and the very one it examines next, once it took `behind`
    Files f = fx().files({{"g.bin", "golden@5"}});
    const Result r = go(port(), f,
                        {"--slot-b", "g.bin", "--boot", "--fault", "program-drop:1", "--set",
                         set_word(a, value(a, 1)), "--set", set_word(b, value(b, 1)), "--until-phase",
                         num(NVM_P_ERASE_WAIT), "--until-phase", num(NVM_P_IDLE), "--until-phase", num(NVM_P_CAPTURE),
                         "--set", set_word(behind, value(behind, 4)), "--service", "1", "--set",
                         set_word(a, value(a, 4)), "--set", set_word(b, value(b, 4)), "--until-idle", "--dump-slot-a",
                         "a.bin", "--dump-slot-b", "b.bin", "--run-ms", "5000", "--mark", "--set",
                         set_word(ahead, value(ahead, 4)), "--until-idle"});
    EXPECT_TRUE(r.at("ok") == 2 && r.at("failed") == 1 && r.at("attempts") == 0 && r.at("dirty") == 0 &&
                r.at("pending") == 0)
        << "records in flight a retry's cursor has yet to reach, the next one included: " << r.text();
    // the changes the retry took leave nothing behind it: the next change is a first change, with its window
    EXPECT_TRUE(r.erases.size() == 3u && in(after_mark(r, 2), 1000 * kMs, 1050 * kMs))
        << "a first change after the retry: erase " << after_mark(r, 2) << " us after it, want 1,000 to 1,050 ms: "
        << r.text();
    restored(f, {{a, value(a, 4)}, {b, value(b, 4)}, {behind, value(behind, 4)}},
             "records in flight a retry's cursor has yet to reach");
}

// #920, DR2a: after the immediate save of a change left in flight, a later
// first change must get its full first-dirty window again.
TEST_P(NvmBoth, first_change_after_flight) {
    Files f = fx().files({{"g.bin", "golden@5"}});
    const auto [last, payload] = one_change(1);
    const unsigned first = rids().front();
    const Result r = go(port(), f,
                       {"--slot-b", "g.bin", "--boot", "--set", set_word(last, payload), "--until-phase",
                        num(NVM_P_SEAL), "--set", set_word(first, value(first, 9)), "--until-idle", "--run-ms",
                        "5000", "--mark", "--set", set_word(first, value(first, 10)), "--until-idle"});
    EXPECT_TRUE(r.at("ok") == 3 && r.erases.size() == 3u &&
                in(after_mark(r, 2), 1000 * kMs, 1050 * kMs))
        << "first change after an immediate save must wait its full first-dirty window: erase "
        << after_mark(r, 2) << " us after it, want 1,000 to 1,050 ms: " << r.text();
}

// #920, DR2c: a capture that walked again must not leave a later retry
// treating its first walk as a rewind. A record already in flight, changed
// in the failed attempt's backoff, must be captured and survive a power cut.
TEST_P(NvmBoth, retry_after_rewind) {
    const std::vector<unsigned> ids = rids();
    const unsigned behind = ids[0], a = ids[1], b = ids.back();
    Files f = fx().files({{"g.bin", "golden@5"}});
    const Result r = go(port(), f,
                       {"--slot-b", "g.bin", "--boot", "--set", set_word(a, value(a, 1)), "--set",
                        set_word(b, value(b, 1)), "--until-phase", num(NVM_P_CAPTURE), "--service", "1", "--set",
                        set_word(behind, value(behind, 1)), "--until-idle", "--run-ms", "5000", "--fault",
                        "program-drop:1", "--set", set_word(a, value(a, 5)), "--until-phase", num(NVM_P_ERASE_WAIT),
                        "--until-phase", num(NVM_P_IDLE), "--set", set_word(a, value(a, 6)), "--until-idle",
                        "--run-ms", "5000", "--dump-slot-a", "a.bin", "--dump-slot-b", "b.bin"});
    EXPECT_TRUE(r.at("ok") == 2 && r.at("failed") == 1 && r.at("attempts") == 0 &&
                r.at("dirty") == 0 && r.at("pending") == 0)
        << "retry after a rewind must capture the backoff change: " << r.text();
    const Result boot = go(port(), f, {"--slot-a", "a.bin", "--slot-b", "b.bin", "--boot", "--dump-state", "st"});
    EXPECT_TRUE(boot.at("auth") >= 0) << "retry after a rewind must boot a verified slot: " << boot.text();
    expect_state(f, "st", with(fx().payloads("golden"),
                              {{a, value(a, 6)}, {b, value(b, 1)}, {behind, value(behind, 1)}}),
                 "retry after a rewind must restore the backoff change");
}

// #920: while a save is in flight, every pass THE STEP is called in takes a
// step, not only the one a centisecond owes, so a save runs with no
// centisecond at all; and so does the next save a change in flight left. A
// pass of a save with less than NVM_STEP_US left takes none and owes none. A
// pass with no centisecond takes nothing in the first-dirty window, nor in a
// failed attempt's backoff, whose retry the centisecond brings.
TEST_P(NvmBoth, busy_steps) {
    Files f = fx().files({{"g.bin", "golden@5"}});
    const std::string room = num(NVM_STEP_US + 100);
    const std::string short_left = num(NVM_STEP_US - 1);
    const auto [rid, new1] = one_change(1);
    const std::vector<std::string> change = {"--slot-b", "g.bin", "--boot", "--step-left", room, "--set",
                                             set_word(rid, new1)};
    Result r = go(port(), f, concat(change, {"--pass", "500"}));
    EXPECT_TRUE(r.at("steps") == 0 && r.at("step_owing") == 0 && r.at("phase") == NVM_P_IDLE)
        << "in the first-dirty window a pass with no centisecond takes nothing: " << r.text();
    // a writer held while a slot's authority is unknown (#665 decision 2) is busy with nothing; the read faults
    // that hold it reach the store through the model's port only
    if (port() == Port::Model) {
        r = go(port(), f, {"--slot-b", "g.bin", "--boot-fault", "read-fail:" + num(kReadTries) + ":0", "--boot",
                           "--step-left", room, "--set", set_word(rid, new1), "--pass", "500"});
        EXPECT_TRUE(r.at("steps") == 0 && r.at("step_owing") == 0 && r.at("phase") == NVM_P_HELD &&
                    r.at("dirty") == 1)
            << "a held writer's passes with no centisecond take nothing: " << r.text();
    }
    r = go(port(), f, concat(change, {"--until-phase", num(NVM_P_CAPTURE), "--step-left", short_left, "--pass", "50"}));
    const long long started = r.at("steps");
    EXPECT_TRUE(r.at("phase") == NVM_P_CAPTURE && r.at("deferred") == 0 && r.at("step_owing") == 0)
        << "a pass of a save with less than NVM_STEP_US left takes no step and owes none: " << r.text();
    r = go(port(), f, concat(change, {"--until-phase", num(NVM_P_CAPTURE), "--pass", "400000"}));
    EXPECT_TRUE(r.at("ok") == 1 && r.at("steps") > started && r.at("step_owing") == 0 && r.at("phase") == NVM_P_IDLE &&
                r.at("dirty") == 0 && r.at("pending") == 0)
        << "the save ran a step a pass with no centisecond: " << r.text();
    r = go(port(), f, concat(change, {"--until-phase", num(NVM_P_SEAL), "--set", set_word(rids().front(), value(rids().front(), 2)),
                                      "--pass", "400000"}));
    EXPECT_TRUE(r.at("ok") == 2 && r.at("dirty") == 0 && r.at("pending") == 0)
        << "the next save a change in flight left ran with no centisecond: " << r.text();
    const std::vector<std::string> failed = concat(
        change, {"--fault", "program-drop:1", "--until-phase", num(NVM_P_ERASE_WAIT), "--set",
                 set_word(rids().front(), value(rids().front(), 3)), "--until-phase", num(NVM_P_IDLE)});
    r = go(port(), f, failed);
    const long long at_failure = r.at("steps");
    EXPECT_TRUE(r.at("ok") == 0 && r.at("failed") == 1 && r.at("dirty") == 1) << "the failed attempt: " << r.text();
    r = go(port(), f, concat(failed, {"--pass", "400000"}));
    EXPECT_TRUE(r.at("ok") == 0 && r.at("failed") == 1 && r.at("phase") == NVM_P_IDLE && r.at("dirty") == 1 &&
                r.at("steps") == at_failure && r.at("step_owing") == 0)
        << "a failed attempt's backoff waits for the centisecond, its passes take no step: " << r.text();
    r = go(port(), f, concat(failed, {"--pass", "400000", "--until-idle"}));
    EXPECT_TRUE(r.at("ok") == 1 && r.at("failed") == 1 && r.at("dirty") == 0 && r.at("pending") == 0 &&
                r.erases.size() == 2u && r.erases[1] - r.erases[0] >= 1000 * kMs)
        << "the retry after the backoff takes the change: " << r.text();
}

// #823 decision 6: the open bits carry their count. Two changes to one record
// and one to another open two records; the capture moves both into flight,
// and the verified commit closes them, each count following its bits.
TEST_P(NvmBoth, open_count) {
    Files f = fx().files({{"g.bin", "golden@5"}});
    const unsigned a = rids().front();
    const unsigned b = rids().back();
    const std::vector<std::string> marks = {"--slot-b", "g.bin", "--boot", "--set", set_word(a, value(a, 1)),
                                            "--set", set_word(a, value(a, 2)), "--set", set_word(b, value(b, 3))};
    Result r = go(port(), f, marks);
    EXPECT_TRUE(r.at("n_dirty") == 2 && r.at("n_inflight") == 0 && r.at("dirty") == 1 && r.at("pending") == 0)
        << "two records changed, one twice: " << r.text();
    std::vector<std::string> words = marks;
    words.insert(words.end(), {"--until-phase", num(NVM_P_SEAL)});
    r = go(port(), f, words);
    EXPECT_TRUE(r.at("n_dirty") == 0 && r.at("n_inflight") == 2 && r.at("dirty") == 0 && r.at("pending") == 1)
        << "both captured: " << r.text();
    words = marks;
    words.insert(words.end(), {"--until-idle"});
    r = go(port(), f, words);
    EXPECT_TRUE(r.at("ok") == 1 && r.at("n_dirty") == 0 && r.at("n_inflight") == 0 && r.at("dirty") == 0 &&
                r.at("pending") == 0)
        << "committed: " << r.text();
}

// DR2b: a change that leaves every persisted value as the verified slot holds
// it erases nothing.
TEST_P(NvmBoth, unchanged_no_erase) {
    const unsigned rid = rids().back();
    Files f = fx().files({{"g.bin", "golden@5"}});
    const Result r = go(port(), f,
                     {"--slot-b", "g.bin", "--boot", "--set", set_word(rid, fx().payloads("golden").at(rid)),
                      "--until-idle"});
    EXPECT_TRUE(r.at("erases") == 0 && r.at("skipped") == 1 && r.at("ok") == 0 && r.at("dirty") == 0 &&
                r.at("pending") == 0)
        << "unchanged value: " << r.text();
}

// DR2b only suppresses what a VERIFIED slot holds: after a failed attempt,
// the retry writes the value again although the stage already carries it.
TEST_P(NvmBoth, failed_commit_not_skipped) {
    const auto [rid, new3] = one_change(3);
    Files f = fx().files({{"g.bin", "golden@5"}});
    const Result r = go(port(), f,
                     {"--slot-b", "g.bin", "--boot", "--fault", "program-drop:1", "--set", set_word(rid, new3),
                      "--until-idle", "--dump-slot-a", "a.bin"});
    EXPECT_TRUE(r.at("failed") == 1 && r.at("ok") == 1 && r.at("last") == NVM_VD_OK && r.at("skipped") == 0)
        << "retry after a failed attempt: " << r.text();
    EXPECT_TRUE(slot_holds(f.blobs["a.bin"], fx().blob("one3@6"))) << "the retried change is not in the slot";
}

// DR2c: an erase, program or read-back that fails names its verdict, keeps
// the change in flight, marks the claim stale, retries at most three times
// 1,000 ms apart and then stops, recording the abandoned set; the
// authoritative slot is untouched.
TEST_P(NvmBoth, media_failures) {
    struct Failure {
        const char* mode;
        long long verdict;
        bool hang;
    };
    static constexpr Failure kFailures[] = {{"erase-hang", NVM_VD_ERASE, true},
                                            {"erase-stuck", NVM_VD_ERASE, false},
                                            {"program-hang", NVM_VD_PROGRAM, true},
                                            {"program-drop", NVM_VD_VERIFY, false},
                                            {"program-flip", NVM_VD_VERIFY, false}};
    const auto [rid, new4] = one_change(4);
    for (const Failure& fail : kFailures) {
        // a hung device stays busy: the attempts after the first are refused
        // at their erase, which the device and the command master both count
        Files f = fx().files({{"g.bin", "golden@5"}});
        const std::vector<std::string> allow =
            fail.hang ? std::vector<std::string>{"while_busy", "ls_refused"} : std::vector<std::string>{};
        const Result r = go(port(), f,
                         {"--slot-b", "g.bin", "--boot", "--protect-auth", "--fault", std::string(fail.mode) + ":99999",
                          "--set", set_word(rid, new4), "--run-ms", "20000", "--dump-slot-b", "b.bin"},
                         allow);
        EXPECT_TRUE(r.at("failed") == 3 && r.at("exhausted") == 1 && r.at("first") == fail.verdict &&
                    r.at("last") == (fail.hang ? static_cast<long long>(NVM_VD_ERASE) : fail.verdict) && r.at("stale") == 1 &&
                    r.at("dirty") == 0 && r.at("pending") == 1 && r.at("ok") == 0 && r.at("abandoned") == 1 &&
                    r.at("abandoned_vd") == fail.verdict)
            << fail.mode << ": " << r.text();
        EXPECT_TRUE(slot_holds(f.blobs["b.bin"], fx().blob("golden@5")))
            << fail.mode << ": the authoritative slot changed";
        if (!fail.hang) {
            EXPECT_TRUE(r.erases.size() == 3u && all_at_least(gaps(r.erases), 1000000))
                << fail.mode << ": attempts at " << r.erases.size() << " erases, want three at least 1,000 ms apart";
        }
    }
}

// A third attempt that succeeds clears the stale claim; after exhaustion, a
// changed value is a new work set and commits once the media answers. The
// stale claim heals (FASTCONNECT section 9.2), also when the change left
// after the recovering commit set the value it already had and DR2b writes
// nothing; the record of the abandoned set does not heal.
TEST_P(NvmBoth, recovers_after_failure) {
    Files f = fx().files({{"g.bin", "golden@5"}});
    const auto [rid, new5] = one_change(5);
    Result r = go(port(), f, {"--slot-b", "g.bin", "--boot", "--fault", "erase-stuck:2", "--set", set_word(rid, new5),
                           "--until-idle"});
    EXPECT_TRUE(r.at("ok") == 1 && r.at("failed") == 2 && r.at("stale") == 0 && r.at("last") == NVM_VD_OK &&
                r.at("first") == NVM_VD_OK && r.at("attempts") == 0 && r.erases.size() == 3u &&
                all_at_least(gaps(r.erases), 1000000))
        << "third attempt: " << r.text();
    // the first attempt fails; the same value is set again while the retry
    // writes, so the retry's commit leaves it dirty and DR2b suppresses it
    r = go(port(), f,
           {"--slot-b", "g.bin", "--boot", "--fault", "program-drop:1", "--set", set_word(rid, new5), "--until-phase",
            num(NVM_P_ERASE_WAIT), "--until-phase", num(NVM_P_IDLE), "--until-phase", num(NVM_P_ERASE_WAIT), "--set",
            set_word(rid, new5), "--until-idle"});
    EXPECT_TRUE(r.at("ok") == 1 && r.at("failed") == 1 && r.at("skipped") == 1 && r.at("stale") == 0 &&
                r.at("dirty") == 0 && r.at("pending") == 0)
        << "a repeated value after recovery: " << r.text();
    r = go(port(), f,
           {"--slot-b", "g.bin", "--boot", "--fault", "program-drop:99999", "--set", set_word(rid, new5), "--run-ms",
            "15000", "--fault", "none:0", "--set", set_word(rid, one_change(6).second), "--until-idle",
            "--dump-slot-a", "a.bin"});
    EXPECT_TRUE(r.at("ok") == 1 && r.at("failed") == 3 && r.at("exhausted") == 0 && r.at("stale") == 0 &&
                r.at("abandoned") == 1 && r.at("abandoned_vd") == NVM_VD_VERIFY)
        << "new work set after exhaustion: " << r.text();
    EXPECT_TRUE(slot_holds(f.blobs["a.bin"], fx().blob("one6@6"))) << "the new work set is not in the slot";
}

// DR2c: an unchanged captured work set gets three attempts in all. A change
// call that leaves the value as it was, made every 5 s for 60 s, buys no
// fourth, and neither does the medium healing; a value that really changes is
// a new set, commits, and leaves the abandoned set's record.
TEST_P(NvmBoth, dr2c_unchanged_set) {
    Files f = fx().files({{"g.bin", "golden@5"}});
    const auto [rid, new21] = one_change(21);
    std::vector<std::string> words = {"--slot-b",           "g.bin", "--boot", "--protect-auth", "--fault",
                                      "program-drop:99999", "--set", set_word(rid, new21), "--run-ms", "5000"};
    for (int k = 0; k < 12; ++k) {
        words.insert(words.end(), {"--touch", num(rid), "--run-ms", "5000"});
    }
    words.insert(words.end(), {"--fault", "none:0", "--touch", num(rid), "--run-ms", "3000"});
    Result r = go(port(), f, words);
    EXPECT_TRUE(r.at("failed") == 3 && r.at("erases") == 3 && r.at("ok") == 0 && r.at("exhausted") == 1 &&
                r.at("withheld") == 13 && r.at("abandoned") == 1)
        << "unchanged set held: " << r.text();
    r = go(port(), f,
           {"--slot-b", "g.bin", "--boot", "--fault", "program-drop:99999", "--set", set_word(rid, new21), "--run-ms",
            "5000", "--fault", "none:0", "--set", set_word(rid, value(rid, 22)), "--until-idle", "--dump-slot-a",
            "a.bin"});
    EXPECT_TRUE(r.at("ok") == 1 && r.at("failed") == 3 && r.at("erases") == 4 && r.at("stale") == 0 &&
                r.at("abandoned") == 1 && r.at("abandoned_vd") == NVM_VD_VERIFY)
        << "a changed set after exhaustion: " << r.text();
    EXPECT_TRUE(slot_holds(f.blobs["a.bin"], fx().blob("one22@6"))) << "the changed set is not in the slot";
}

// DR2c binds the console too: a commit asked for inside a failed attempt's
// backoff is refused and the retry still waits 1,000 ms; asked for after the
// set is exhausted, it writes nothing while the set is unchanged, and a
// changed set commits.
TEST_P(NvmBoth, dr2c_console) {
    Files f = fx().files({{"g.bin", "golden@5"}});
    const auto [rid, new23] = one_change(23);
    Result r = go(port(), f,
               {"--slot-b", "g.bin", "--boot", "--fault", "program-drop:1", "--set", set_word(rid, new23),
                "--until-phase", num(NVM_P_PROGRAM_WAIT), "--run-ms", "200", "--commit-try", "--run-ms", "300",
                "--commit-try", "--until-idle"});
    const long long gap = r.erases.size() > 1u && !r.fail_at.empty()
                              ? static_cast<long long>(r.erases[1]) - static_cast<long long>(r.fail_at[0])
                              : -1;
    EXPECT_TRUE(r.at("commit_tries") == 2 && r.at("commit_refused") == 2 && r.at("failed") == 1 && r.at("ok") == 1 &&
                in(gap, 1000 * kMs, 1050 * kMs))
        << "console inside the backoff: retry " << gap << " us after the failure: " << r.text();
    std::vector<std::string> words = {"--slot-b",           "g.bin", "--boot", "--protect-auth", "--fault",
                                      "program-drop:99999", "--set", set_word(rid, new23), "--run-ms", "5000"};
    for (int k = 0; k < 5; ++k) {
        words.insert(words.end(), {"--commit-try", "--run-ms", "1500"});
    }
    words.insert(words.end(), {"--fault", "none:0", "--commit-try", "--run-ms", "1500", "--set",
                               set_word(rid, value(rid, 24)), "--commit-try", "--until-idle"});
    r = go(port(), f, words);
    EXPECT_TRUE(r.at("commit_tries") == 7 && r.at("commit_refused") == 0 && r.at("withheld") == 6 &&
                r.at("failed") == 3 && r.at("ok") == 1 && r.at("erases") == 4 && r.at("abandoned") == 1)
        << "console after exhaustion: " << r.text();
}

// With `fault` armed after boot, the first attempt fails with `verdict` and
// nothing commits before the backoff ends; run on, the retry commits the
// change into the other slot and the authority was never touched.
void fails_then_recovers(Port port, const std::string& fault, long long verdict, unsigned seed) {
    Files f = fx().files({{"g.bin", "golden@5"}});
    const auto [rid, change] = one_change(seed);
    const std::vector<std::string> head = {"--slot-b", "g.bin", "--boot", "--protect-auth",
                                           "--fault",  fault,   "--set",  set_word(rid, change)};
    Result r = go(port, f, concat(head, {"--run-ms", "1500"}));
    EXPECT_TRUE(r.at("failed") == 1 && r.at("first") == verdict && r.at("ok") == 0)
        << fault << ": want the first failure " << verdict << ": " << r.text();
    r = go(port, f, concat(head, {"--until-idle", "--dump-slot-a", "a.bin"}));
    EXPECT_TRUE(r.at("failed") == 1 && r.at("ok") == 1 && r.at("auth") == 0 && r.at("seq") == 6)
        << fault << ": no recovery: " << r.text();
    EXPECT_TRUE(slot_holds(f.blobs["a.bin"], fx().blob("one" + num(seed) + "@6")))
        << fault << ": the retried change is not in the slot";
}

// The read-back covers the whole container to the trailer: a dropped LAST
// page fails the attempt VD_VERIFY, the authority stays, and the retry
// commits.
TEST_P(NvmBoth, verify_tail) {
    fails_then_recovers(port(), "program-drop:1:" + num(pages() - 1), NVM_VD_VERIFY, 25);
}

// The blank check covers the whole container span to its last byte: an erase
// that leaves the last byte programmed fails VD_ERASE before any page is
// programmed, and the retry commits.
TEST_P(NvmBoth, blankcheck_tail) {
    fails_then_recovers(port(), "erase-stuck:1:0:" + num(fx().num("img_len") - 1), NVM_VD_ERASE, 26);
}

// Each failure is named by the step that met it, not a later one: a read that
// fails in the blank check is VD_ERASE and in the read-back VD_VERIFY, never
// passed over; a program or erase the port refuses is VD_PROGRAM or VD_ERASE.
// Each attempt is retried and the retry commits.
TEST_F(NvmModel, media_verdicts) {
    // the reads of one read-back: the blank check's, then the verify's, as many
    const long long n = (fx().num("img_len") + NVM_READ_BYTES - 1) / NVM_READ_BYTES;
    const std::pair<std::string, long long> faults[] = {{"read-fail:1:" + num(n / 2), NVM_VD_ERASE},
                                                         {"read-fail:1:" + num(n + n / 2), NVM_VD_VERIFY},
                                                         {"program-refuse:1:2", NVM_VD_PROGRAM},
                                                         {"erase-refuse:1", NVM_VD_ERASE}};
    for (const auto& [fault, verdict] : faults) {
        fails_then_recovers(port(), fault, verdict, 27);
    }
}

// One PHC step of `step` ms inside the debounce window, the backoff, an erase
// and a program: no elapsed time moves.
void time_base_step(const std::string& step) {
    const std::vector<std::string> hang = {"while_busy", "ls_refused"};
    const auto [rid, new28] = one_change(28);
    Files f = fx().files({{"g.bin", "golden@5"}});
    const std::vector<std::string> change = {"--slot-b", "g.bin", "--boot", "--set", set_word(rid, new28)};
    Result r = go(Port::Litespi, f,
               {"--slot-b", "g.bin", "--boot", "--mark", "--set", set_word(rid, new28), "--run-ms", "500",
                "--phc-step", step, "--run-ms", "1000"});
    EXPECT_TRUE(in(after_mark(r, 0), 1000 * kMs, 1050 * kMs))
        << "PHC " << step << " ms in the window: erase " << after_mark(r, 0) << " us after the change";
    r = go(Port::Litespi, f,
           concat(change, {"--fault", "program-drop:1", "--run-ms", "1200", "--phc-step", step, "--run-ms", "2000"}));
    const long long gap = r.erases.size() > 1u && !r.fail_at.empty()
                              ? static_cast<long long>(r.erases[1]) - static_cast<long long>(r.fail_at[0])
                              : -1;
    EXPECT_TRUE(in(gap, 1000 * kMs, 1050 * kMs))
        << "PHC " << step << " ms in the backoff: retry " << gap << " us after the failure";
    r = go(Port::Litespi, f,
           concat(change, {"--fault", "erase-hang:1", "--run-ms", "1500", "--phc-step", step, "--run-ms", "5000"}),
           hang);
    const long long erase_took = !r.fail_at.empty() && !r.erases.empty()
                                     ? static_cast<long long>(r.fail_at[0]) - static_cast<long long>(r.erases[0])
                                     : -1;
    EXPECT_TRUE(in(erase_took, 3500 * kMs, 3510 * kMs))
        << "PHC " << step << " ms in an erase: timed out " << erase_took << " us after it, want 3,500 ms";
    r = go(Port::Litespi, f,
           concat(change, {"--fault", "program-hang:1", "--until-phase", num(NVM_P_PROGRAM_WAIT), "--mark", "--run-ms",
                           "20", "--phc-step", step, "--run-ms", "200"}),
           hang);
    const long long program_took = !r.fail_at.empty() && !r.marks.empty()
                                       ? static_cast<long long>(r.fail_at[0]) - static_cast<long long>(r.marks[0])
                                       : -1;
    EXPECT_TRUE(in(program_took, 49 * kMs, 51 * kMs))
        << "PHC " << step << " ms in a program: timed out " << program_took << " us after it, want 50 ms";
}

// The windows and deadlines run on the port's local counter, never the PHC:
// a gPTP step of 60 s either way in the debounce window, the backoff, an
// erase and a program changes no elapsed time, and the counter's wrap at the
// shape's own clock (2^32 clocks: 42.9 s at 100 MHz, 51.5 s at 83.333 MHz)
// inside the window does not either. Every time is graded on the model's own
// clock, which no step moves.
TEST_F(NvmLitespi, time_base) {
    time_base_step("-60000");
    time_base_step("60000");
    // model time starts at the boot's power on, and so does the counter
    const long long wrap_us = static_cast<long long>((1ull << 32) * 1000000ull / CONFIG_CLOCK_FREQUENCY);
    Files f = fx().files({{"g.bin", "golden@5"}});
    const Result r = go(port(), f,
                     {"--slot-b", "g.bin", "--boot", "--run-ms", num(wrap_us / kMs - 500), "--mark", "--set",
                      set_word(rids().back(), one_change(28).second), "--run-ms", "1500"});
    EXPECT_TRUE(!r.marks.empty() && static_cast<long long>(r.marks[0]) < wrap_us &&
                wrap_us < static_cast<long long>(r.marks[0]) + 1000 * kMs)
        << "the window does not hold the counter's wrap at " << wrap_us << " us";
    EXPECT_TRUE(in(after_mark(r, 0), 1000 * kMs, 1050 * kMs))
        << "a window across the counter's wrap: erase " << after_mark(r, 0) << " us after the change";
}

// The port keeps time at the shape's own system clock, a whole number of MHz
// or not. The suite is built at the config's sys_clk_hz (83,333,000 Hz at the
// three Arty shapes). The per-call deadline is LS_CALL_US of that clock in
// timer0 clocks, exactly: 166,666 at 83.333 MHz, 200,000 at 100 MHz. Over
// 120 s of service, two counter wraps or more, the port's elapsed time equals
// the model's to 2 us.
TEST_F(NvmLitespi, port_clock) {
    Files f = fx().files({{"g.bin", "golden@5"}});
    const Result r = go(port(), f, {"--slot-b", "g.bin", "--boot", "--clock", "--run-ms", "120000", "--clock"});
    const long long clock_hz = fx().num("clock_hz");
    const long long ticks = kLsCallUs * clock_hz / 1000000;
    EXPECT_TRUE(r.at("clock_hz") == clock_hz && r.at("ls_call_ticks") == ticks)
        << "built at " << r.at("clock_hz") << " Hz with a deadline of " << r.at("ls_call_ticks")
        << " clocks; the config's " << clock_hz << " Hz makes it " << ticks;
    ASSERT_EQ(r.clocks.size(), 2u) << "clock readings: " << r.clocks.size();
    const long long port_us = static_cast<long long>(r.clocks[1].first - r.clocks[0].first);
    const long long model_us = static_cast<long long>(r.clocks[1].second - r.clocks[0].second);
    EXPECT_LE(std::llabs(port_us - model_us), 2)
        << "over " << model_us << " us of model time the port counted " << port_us << " us";
}

// Every wait on the command master is bounded: two waits of one page program
// slowed by 4,000 status reads each (TX, RX or a drain) still complete; a
// master that stops answering in one wait (TX, RX, or a receive side that
// never drains) fails the call within LS_POLL_MAX reads, chip select
// released, so the step returns, the attempt fails under the step's verdict,
// the authority is untouched and the retry commits; a master that never
// answers exhausts the set while the loop keeps running. The case that slows
// every wait is port_deadline's.
TEST_F(NvmLitespi, port_stall) {
    const std::vector<std::string> cut = {"ls_short", "while_busy", "ls_refused"};
    Files f = fx().files({{"g.bin", "golden@5"}});
    const std::vector<std::string> head = {"--slot-b", "g.bin", "--boot", "--protect-auth", "--set",
                                           set_word(rids().back(), one_change(29).second)};
    for (const char* stall : {"tx:2:0:4000", "rx:2:0:4000", "drain:2:0:4000"}) {
        const Result r = go(port(), f, concat(head, {"--until-phase", num(NVM_P_PROGRAM), "--ls-stall", stall,
                                                  "--until-idle"}));
        EXPECT_TRUE(r.at("failed") == 0 && r.at("ok") == 1 && r.at("ls_stalled") == 2 && r.at("ls_max_withheld") == 4000)
            << "slow master " << stall << ": " << r.text();
    }
    const std::tuple<int, std::string, long long> stopped[] = {{NVM_P_PROGRAM, "tx:1:10:0", NVM_VD_PROGRAM},
                                                                {NVM_P_PROGRAM, "rx:1:200:0", NVM_VD_PROGRAM},
                                                                {NVM_P_PROGRAM, "drain:1:0:0", NVM_VD_PROGRAM},
                                                                {NVM_P_ERASE, "tx:1:3:0", NVM_VD_ERASE},
                                                                {NVM_P_ERASE_WAIT, "rx:1:0:0", NVM_VD_ERASE}};
    for (const auto& [phase, stall, verdict] : stopped) {
        Result r = go(port(), f,
                   concat(head, {"--until-phase", num(phase), "--ls-stall", stall, "--run-ms", "100", "--dump-slot-b",
                                 "b.bin"}),
                   cut);
        // the port gives up after LS_POLL_MAX reads; a drain reads once more
        const long long withheld = kPollMax + (stall.rfind("drain", 0) == 0 ? 1 : 0);
        EXPECT_TRUE(r.at("failed") == 1 && r.at("first") == verdict && r.at("ls_stalled") == 1 &&
                    r.at("ls_max_withheld") == withheld)
            << "stalled master " << stall << ": " << r.text();
        EXPECT_TRUE(slot_holds(f.blobs["b.bin"], fx().blob("golden@5"))) << stall << ": the authoritative slot changed";
        r = go(port(), f, concat(head, {"--until-phase", num(phase), "--ls-stall", stall, "--until-idle"}), cut);
        EXPECT_TRUE(r.at("failed") == 1 && r.at("ok") == 1) << stall << ": no recovery: " << r.text();
    }
    const Result r = go(port(), f,
                     concat(head, {"--until-phase", num(NVM_P_ERASE), "--ls-stall", "tx:99999:0:0", "--run-ms", "10000",
                                   "--dump-slot-b", "b.bin"}),
                     cut);
    EXPECT_TRUE(r.at("failed") == 3 && r.at("exhausted") == 1 && r.at("first") == NVM_VD_ERASE &&
                r.at("calls") >= 90000 && r.at("max_call_us") <= kCallBoundUs)
        << "dead master: " << r.text();
    EXPECT_TRUE(slot_holds(f.blobs["b.bin"], fx().blob("golden@5"))) << "dead master: the authoritative slot changed";
}

// No call is still waiting on the master past the port's deadline, LS_CALL_US
// of timer0 time, even when the master keeps progressing inside every wait.
// Ten waits slowed by 4,000 status reads each (1.6 ms in one page program)
// and the call completes. Twelve, the slow part ending just before the
// deadline, and the call completes past it at the ready pace, within
// CALL_BOUND_US. Every wait slowed by 4,000 reads, none of them reaching
// LS_POLL_MAX, and each page program fails at the deadline: the attempt fails
// VD_PROGRAM, the authority is untouched, three attempts are spent and the
// loop keeps running; once the master is well, a changed value commits. Every
// call stays within CALL_BOUND_US of model time. A step whose poll finds a page
// ended makes two calls (#1418): with the poll's four waits slowed as well as
// the next page's twelve it takes longer than one call may, and stays within
// both calls' bounds.
TEST_F(NvmLitespi, port_deadline) {
    Files f = fx().files({{"g.bin", "golden@5"}});
    const unsigned rid = rids().back();
    const std::vector<std::string> head = {"--slot-b", "g.bin", "--boot",        "--protect-auth",
                                           "--set",    set_word(rid, one_change(30).second), "--until-phase",
                                           num(NVM_P_PROGRAM)};
    Result r = go(port(), f, concat(head, {"--ls-stall", "tx:10:0:4000", "--until-idle"}));
    EXPECT_TRUE(r.at("ok") == 1 && r.at("failed") == 0 && r.at("ls_stalled") == 10 && 1600 <= r.at("max_call_us") &&
                r.at("max_call_us") < kLsCallUs)
        << "ten slowed waits: " << r.text();
    r = go(port(), f, concat(head, {"--ls-stall", "tx:12:0:4000", "--until-idle"}));
    EXPECT_TRUE(r.at("ok") == 1 && r.at("failed") == 0 && r.at("ls_stalled") == 12 && kLsCallUs < r.at("max_call_us") &&
                r.at("max_call_us") <= kCallBoundUs)
        << "twelve slowed waits: " << r.text();
    r = go(port(), f,
           {"--slot-b", "g.bin", "--boot", "--times", "150:0", "--set", set_word(rid, one_change(30).second),
            "--until-phase", num(NVM_P_PROGRAM_WAIT), "--ls-stall", "tx:16:0:4000", "--until-idle"});
    EXPECT_TRUE(r.at("ok") == 1 && r.at("failed") == 0 && r.at("ls_stalled") == 16 &&
                kCallBoundUs < r.at("max_call_us") && r.at("max_call_us") <= kStepBoundUs)
        << "a slowed poll and the next page's slowed waits in one step: " << r.text();
    r = go(port(), f,
           concat(head, {"--ls-stall", "tx:999999:0:4000", "--run-ms", "10000", "--dump-slot-b", "b.bin", "--ls-stall",
                         "none:0", "--set", set_word(rid, value(rid, 31)), "--until-idle"}),
           {"ls_short"});
    EXPECT_TRUE(r.at("failed") == 3 && r.at("abandoned_vd") == NVM_VD_PROGRAM && r.at("abandoned") == 1 &&
                r.at("ok") == 1 && r.at("ls_max_withheld") == 4000 && kLsCallUs <= r.at("max_call_us") &&
                r.at("max_call_us") <= kCallBoundUs && r.at("calls") >= 50000)
        << "every wait slowed: " << r.text();
    EXPECT_TRUE(slot_holds(f.blobs["b.bin"], fx().blob("golden@5"))) << "every wait slowed: the authority changed";
}

//! Sequences the generation restart meets differently: a tie with 1, an
//! ordinary one, the half-range point and the wrap.
constexpr std::array<unsigned long long, 4> kAuthSeqs{1, 5, 0x80000000, 0xFFFFFFFF};

std::string hex(unsigned long long v) {
    char buf[24];
    std::snprintf(buf, sizeof buf, "%llx", v);
    return buf;
}

// Slot x valid at seq, the other blank, the case's fault armed at boot (held:
// whether it must hold the writer); a change; then a clean reboot, a change,
// its commit and a clean reboot. The faulted boot's run.
Result authority_case(int x, unsigned long long seq, const std::string& fault, bool held) {
    const std::string set = "changed6" + num(x);
    const Payloads& saved = fx().payloads(set);
    const auto [rid, new32] = one_change(32);
    const Bytes new33 = one_change(33).second;
    const std::string what = std::string("slot ") + "AB"[x] + " at 0x" + hex(seq) + ", " + fault;
    Files f = fx().files({{"x.bin", set + "@" + hex(seq)}});
    std::vector<std::string> words = {x == 0 ? "--slot-a" : "--slot-b", "x.bin", "--boot-fault", fault, "--boot",
                                      "--dump-state", "st0", "--set", set_word(rid, new32), "--until-idle"};
    if (held) {
        words.insert(words.end(), {"--run-ms", "3000", "--commit-try"});
    }
    words.insert(words.end(), {"--dump-slot-a", "a1.bin", "--dump-slot-b", "b1.bin"});
    const Result s = go(Port::Model, f, words);
    if (held) {
        EXPECT_TRUE(s.at("unread") == (1 << x) && s.at("phase") == NVM_P_HELD && s.at("terminal") == NVM_T_BLANK &&
                    s.at(x == 0 ? "vd_a" : "vd_b") == NVM_VD_LEN && s.at("ok") == 0 && s.at("erases") == 0 &&
                    s.at("programs") == 0 && s.at("dirty") == 1 && s.at("commit_refused") == 1)
            << what << ": the writer is not held: " << s.text();
    } else {
        EXPECT_TRUE(s.at("unread") == 0 && s.at("terminal") == NVM_T_COMPLETE && s.at("ok") == 1 &&
                    s.at("auth") == 1 - x && static_cast<unsigned long long>(s.at("seq")) == ((seq + 1u) & 0xFFFFFFFFu))
            << what << ": the slot was not read again and applied: " << s.text();
    }
    expect_state(f, "st0", held ? Payloads{} : saved, what + ": at boot: ");
    // whatever the store reported committed, a clean reboot restores
    const Payloads durable = s.at("ok") != 0 ? with(saved, {{rid, new32}}) : saved;
    const unsigned long long want_seq = (seq + (s.at("ok") != 0 ? 1u : 0u)) & 0xFFFFFFFFu;
    Result r = go(Port::Model, f,
               {"--slot-a", "a1.bin", "--slot-b", "b1.bin", "--boot", "--dump-state", "st1", "--set",
                set_word(rid, new33), "--until-idle", "--dump-slot-a", "a2.bin", "--dump-slot-b", "b2.bin"});
    EXPECT_TRUE(static_cast<unsigned long long>(r.at("seq")) == ((want_seq + 1u) & 0xFFFFFFFFu) && r.at("ok") == 1 &&
                r.at("unread") == 0)
        << what << ": the change after a clean reboot: " << r.text();
    expect_state(f, "st1", durable, what + ": clean reboot: ");
    r = go(Port::Model, f, {"--slot-a", "a2.bin", "--slot-b", "b2.bin", "--boot", "--dump-state", "st2"});
    EXPECT_TRUE(static_cast<unsigned long long>(r.at("seq")) == ((want_seq + 1u) & 0xFFFFFFFFu) &&
                r.at("terminal") == NVM_T_COMPLETE)
        << what << ": the reboot after that commit: " << r.text();
    expect_state(f, "st2", with(durable, {{rid, new33}}), what + ": last reboot: ");
    return s;
}

// #665 decision 2: a slot refused by a media read fault leaves the authority
// unknown, so nothing is committed until reset. One slot valid and the other
// blank, both ways round, at sequence 1, 5, 0x80000000 and 0xFFFFFFFF. The
// valid slot's reads failing NVM_READ_TRIES times: the boot is BLANK, the
// writer HELD, a change is reported dirty, nothing is erased or written and
// the console is refused; a clean reboot restores the slot. Two failed reads,
// one read flipping a bit unreported, or one read answering from the blank
// slot (so the valid one reads blank): the slot is read again and applied,
// and the change commits at the next sequence. Either way a later change
// commits and a clean reboot restores it with every other value, and nothing
// reported committed is lost on a clean reboot.
TEST_F(NvmModel, authority_unknown) {
    for (const int x : {0, 1}) {
        // a blank slot stands on two header reads, a valid one on its header
        // and its container; slot A is judged first
        const std::string first = x == 0 ? "0" : "2";
        const std::string body = "0x" + hex((x == 0 ? NVM_SLOT_A : NVM_SLOT_B) + 0x100u);
        for (const unsigned long long seq : kAuthSeqs) {
            const std::pair<std::string, bool> cases[] = {{"read-fail:" + num(kReadTries) + ":" + first, true},
                                                           {"read-fail:" + num(kReadTries - 1) + ":" + first, false},
                                                           {"read-flip-at:1:0:" + body, false},
                                                           {"read-alias:1:" + first, false}};
            for (const auto& [fault, held] : cases) {
                static_cast<void>(authority_case(x, seq, fault, held));
            }
        }
    }
}

// Two reads stand a refusal only when they return the same bytes, never on
// equal verdicts alone (#665 issue comment 5999350068; R501-3's probe, kept as
// a check). One slot valid and the other blank, both ways round, at sequence
// 1, 5, 0x80000000 and 0xFFFFFFFF. The valid slot's first header byte, or its
// byte at offset 0x100 in the body, reads XOR 8 and then XOR 16, so two reads
// refuse it alike on different bytes. It then reads clean, and that read is
// applied, with one media fault counted. Read wrong a third way too (XOR 32),
// no two reads agree: the slot is UNREAD and the writer HELD. Every case goes
// on through a clean reboot, a change, its commit and a clean reboot, and
// nothing reported committed is lost.
TEST_F(NvmModel, read_disagreement) {
    for (const int x : {0, 1}) {
        for (const unsigned long long seq : kAuthSeqs) {
            for (const unsigned where : {0u, 0x100u}) {
                const std::string at = "0x" + hex((x == 0 ? NVM_SLOT_A : NVM_SLOT_B) + where);
                for (const auto& [count, held] : {std::pair<int, bool>{2, false}, std::pair<int, bool>{3, true}}) {
                    const Result s = authority_case(x, seq, "read-vary-at:" + num(count) + ":0:" + at, held);
                    EXPECT_EQ(s.at("read_faults"), count - 1)
                        << "slot " << "AB"[x] << " at 0x" << hex(seq) << ", " << count << " reads wrong at " << at
                        << ": " << s.at("read_faults") << " media faults counted, want " << count - 1;
                }
            }
        }
    }
}

// DR5: with no slot accepted, a blank slot takes the first commit before a
// refused one, so a refused image is not erased merely for being refused.
TEST_P(NvmBoth, refused_slot_kept) {
    const auto [rid, new7] = one_change(7);
    Files f = fx().files({{"f.bin", "golden@5/foreign"}});
    const Result r = go(port(), f,
                     {"--slot-a", "f.bin", "--boot", "--set", set_word(rid, new7), "--until-idle", "--dump-slot-a",
                      "a.bin", "--dump-slot-b", "b.bin"});
    EXPECT_TRUE(r.at("terminal") == NVM_T_BLANK && r.at("vd_a") == NVM_VD_SHAPE && r.at("auth") == 1 && r.at("ok") == 1)
        << "refused slot A: " << r.text();
    EXPECT_TRUE(slot_holds(f.blobs["a.bin"], fx().blob("golden@5/foreign"))) << "the refused image was erased";
    EXPECT_TRUE(slot_holds(f.blobs["b.bin"], fx().blob("erased_one7@1")))
        << "slot B is not the container nvm_klj3.py assembles for the change";
}

// Every service step is bounded and returns: no step touches more than one
// latched record or one 256-byte stretch, no call holds the loop past
// NOMINAL_CALL_US of model time, and the loop keeps running through a 3 s
// erase (one status poll per call).
TEST_P(NvmBoth, service_bound) {
    Files f = fx().files({{"g.bin", "golden@5"}});
    const Result r = go(port(), f, {"--slot-b", "g.bin", "--boot", "--times", "3000:1000", "--set-pattern", "1",
                                 "--until-idle"});
    // one latched record: its copy, and its crc16 over the reference's header
    // less the crc16's own two bytes, then the payload
    const long long want = std::max<long long>(NVM_STEP_BYTES, 2 * fx().num("max_plen") + fx().num("rec_hdr") - 2);
    EXPECT_TRUE(r.at("ok") == 1 && r.at("step_max") == want && want == r.at("step_bound"))
        << "step bytes " << r.at("step_max") << ", want " << want << " (bound " << r.at("step_bound") << ")";
    if (port() == Port::Model) {
        EXPECT_EQ(r.at("max_read"), 128) << "a read-back step reads half a page, 0.7 ms of a pass's 2.0 ms share (#665)";
    }
    // a call comes at most 110 us after the one before it, its own time on the command master included: the binding
    // records of the pattern end the first-dirty window 100 ms after it, so the 3 s erase is all but the whole run
    EXPECT_TRUE(r.at("max_call_us") <= kNominalCallUs && r.at("calls") >= 3000000 / 110 && r.at("max_polls_call") <= 3)
        << "the loop did not keep running: " << r.text();
}

// THE STEP (#665, ctrl_loop.h): the loop owes the store a step every
// centisecond and takes it only in a pass with NVM_STEP_US of its share left.
// A pass with less takes none and the step stays owed; the passes it waits
// through owe it once, not once each; and with the room the commit runs a
// step a pass, as the direct service runs it.
TEST_P(NvmBoth, step_room) {
    Files f = fx().files({{"g.bin", "golden@5"}});
    const std::vector<std::string> change = {"--slot-b", "g.bin", "--boot", "--set-pattern", "1"};
    const std::string short_left = num(NVM_STEP_US - 1);
    const std::string room = num(NVM_STEP_US + 100);
    Result r = go(port(), f, concat(change, {"--step-left", short_left, "--run-ms", "3000"}));
    EXPECT_TRUE(r.at("steps") == 0 && r.at("erases") == 0 && r.at("deferred") == r.at("calls") &&
                r.at("step_owing") == r.at("calls") && r.at("calls") > 0)
        << "a pass with less than NVM_STEP_US left takes no step, and the step stays owed: " << r.text();
    r = go(port(), f, concat(change, {"--step-left", short_left, "--service", "5", "--step-left", room, "--pass", "3"}));
    EXPECT_TRUE(r.at("steps") == 1 && r.at("deferred") == 5 && r.at("step_owing") == 5)
        << "the passes a step waited through owe it once: " << r.text();
    r = go(port(), f, concat(change, {"--step-left", room, "--until-idle"}));
    EXPECT_TRUE(r.at("ok") == 1 && r.at("deferred") == 0 && r.at("steps") == r.at("calls"))
        << "a pass with NVM_STEP_US left takes the owed step: " << r.text();
    // The model's clock holds between the rig's read and the store's; the LiteSPI port's timer moves with each
    // read, so a deadline exactly NVM_STEP_US away is a few clocks short of it there.
    if (port() == Port::Model) {
        r = go(port(), f, concat(change, {"--step-left", num(NVM_STEP_US), "--until-idle"}));
        EXPECT_TRUE(r.at("ok") == 1 && r.at("deferred") == 0 && r.at("steps") == r.at("calls"))
            << "a pass with exactly NVM_STEP_US left takes the owed step: " << r.text();
    }
}

// A power cut inside every media effect of a commit (the erase and every page
// program, at 0, 1/256, 1/2 and 255/256 of it) and during the read-back: the
// board boots the old values or the new ones exactly, never a mix, never
// touching the authoritative slot, and the next change commits. Three
// starting points: blank media, one slot, two slots.
TEST_P(NvmBoth, powercut) {
    const long long effects = 1 + pages();
    const std::pair<const char*, std::vector<std::string>> starts[] = {
        {"blank media", {"--blank"}},
        {"one slot", {"--slot-a", "o.bin"}},
        {"two slots", {"--slot-a", "o.bin", "--slot-b", "n.bin"}}};
    for (const auto& [label, loads] : starts) {
        Files f = fx().files({{"o.bin", "golden@5"}, {"n.bin", "changed21@6"}});
        const Result r = go(port(), f, concat(loads, {"--powercut"}));
        const auto pc = [&r](const char* key) { return r.powercut.count(key) != 0u ? r.powercut.at(key) : -1; };
        const long long cases = 4 * effects + 1;
        EXPECT_TRUE(pc("effects") == effects && pc("cases") == cases && pc("bad") == 0 && 1 <= pc("new") &&
                    pc("new") <= 2 && pc("old") + pc("new") == cases)
            << "power cut from " << label << ": effects " << pc("effects") << ", cases " << pc("cases") << ", old "
            << pc("old") << ", new " << pc("new") << ", bad " << pc("bad");
    }
}

// The LiteSPI port refuses to program or erase outside the journal, today's
// KLJ2 journal above it included.
TEST_F(NvmLitespi, port_guard) {
    Files f;
    const Result r = go(port(), f, {"--port-guard"});
    EXPECT_EQ(r.guard, 0) << "the port took " << r.guard << " of 6 writes outside the journal";
}

}  // namespace
}  // namespace nvm_test
