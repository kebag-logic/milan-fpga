// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// test_nvm_next_page.cpp - the step that asks whether a page is programmed
// (#1418), on GoogleMock's flash port, which records what each service step
// asks of the flash:
//
//   next_page_issue      the step whose question is answered with "done"
//                        issues the next page, a page still busy issues
//                        nothing, and the verify follows the last page;
//   page_question_fails  a question the device cannot answer, a page that
//                        takes too long and an issue the port refuses each
//                        end the attempt in their own step, and nothing is
//                        issued before the retry's erase.

#include <gmock/gmock.h>
#include <gtest/gtest.h>

#include <algorithm>
#include <cstdint>
#include <functional>
#include <string>
#include <vector>

#include "mock_nvm_flash.hpp"
#include "nvm_c.hpp"
#include "nvm_suite.hpp"

namespace nvm_test {
namespace {

using ::testing::_;
using ::testing::AnyNumber;

using Trace = std::vector<std::string>;

// The part's page, and the store's read-back of half of one.
constexpr std::size_t kPage = 256;
constexpr std::size_t kReadBack = 128;
// More steps than any save of a shape takes here.
constexpr std::size_t kStepCap = 4096;
constexpr int kDone = 0;
constexpr int kBusy = 1;
constexpr int kFault = -1;

std::string call(const char* what, std::size_t offset, std::size_t len) {
    return std::string(what) + " " + std::to_string(offset) + "+" + std::to_string(len);
}

// The page that starts at `index` pages into a container of `image` bytes.
std::string page_issue(std::size_t index, std::size_t image) {
    return call("program", index * kPage, std::min(kPage, image - index * kPage));
}

// A journal whose slot A holds the golden container and whose slot B is the
// save's target, with the answers a test scripts.
class PagedFlash {
 public:
    //! The answer to the n-th question (from 0) after page `page`'s issue.
    std::function<int(std::size_t page, unsigned question)> answer = [](std::size_t, unsigned) { return kDone; };
    //! Whether the port refuses to start page `page`.
    std::function<bool(std::size_t page)> refuses = [](std::size_t) { return false; };
    //! The time from one service step to the next.
    std::uint64_t pass_us = 1000;

    PagedFlash() : journal_(2u * NVM_SLOT_BYTES, 0xFFu) {
        const Bytes& golden = fx().blob("golden@5");
        std::copy(golden.begin(), golden.end(), journal_.begin());
        EXPECT_CALL(mock_, now_us()).Times(AnyNumber()).WillRepeatedly([this] { return now_us_; });
        EXPECT_CALL(mock_, busy()).Times(AnyNumber()).WillRepeatedly([this] { return asked(); });
        EXPECT_CALL(mock_, erase(_)).Times(AnyNumber()).WillRepeatedly([this](std::uint32_t addr) {
            return erased(addr);
        });
        EXPECT_CALL(mock_, read(_, _, _))
            .Times(AnyNumber())
            .WillRepeatedly([this](std::uint32_t addr, std::uint8_t* dst, std::uint32_t len) {
                std::copy_n(journal_.begin() + (addr - NVM_SLOT_A), len, dst);
                note(call("read", addr - NVM_SLOT_B, len));
                return 0;
            });
        EXPECT_CALL(mock_, program(_, _, _))
            .Times(AnyNumber())
            .WillRepeatedly([this](std::uint32_t addr, const std::uint8_t* src, std::uint32_t len) {
                return programmed(addr, src, len);
            });
    }

    //! Boot, change one record as the image one25@6 has it, and run to the save's first page issue.
    void save_to_first_page() {
        nvm_smodel_reset();
        nvm_store_boot(mock_.port(), &nvm_smodel_port);
        const unsigned rid = rids().back();
        const nvm_rec rec = nvm_rec_by_id(rid);
        nvm_smodel_set(rid, value(rid, 25).data(), plen(rid));
        nvm_store_changed(rec.group, rec.index);
        std::string step;
        for (std::size_t n = 0; n < kStepCap && step.rfind("program", 0) != 0; ++n) {
            step = service();
        }
        first_page = step;
    }

    //! One service step; the flash calls it made, in order.
    std::string service() {
        step_.clear();
        now_us_ += pass_us;
        nvm_store_service();
        return step_;
    }

    //! The calls of each step from here to the store's next idle phase.
    Trace until_idle() {
        Trace steps;
        while (steps.size() < kStepCap && nvm_store_status()->phase != NVM_P_IDLE) {
            steps.push_back(service());
        }
        return steps;
    }

    Bytes slot(std::uint32_t base) const {
        const auto at = journal_.begin() + (base - NVM_SLOT_A);
        return Bytes(at, at + NVM_SLOT_BYTES);
    }

    std::string first_page;

 private:
    void note(const std::string& what) { step_ += (step_.empty() ? "" : ", ") + what; }

    int asked() {
        const int said = erasing_ ? kDone : answer(page_, questions_++);
        note(said == kDone ? "done" : said == kBusy ? "busy" : "fault");
        return said;
    }

    int erased(std::uint32_t addr) {
        std::fill_n(journal_.begin() + (addr - NVM_SLOT_A), NVM_ERASE_BLOCK, 0xFFu);
        erasing_ = true;
        note("erase");
        return 0;
    }

    int programmed(std::uint32_t addr, const std::uint8_t* src, std::uint32_t len) {
        const std::size_t offset = addr - NVM_SLOT_B;
        note(call("program", offset, len));
        erasing_ = false;
        page_ = offset / kPage;
        questions_ = 0;
        if (refuses(page_)) {
            return 1;
        }
        std::copy_n(src, len, journal_.begin() + (addr - NVM_SLOT_A));
        return 0;
    }

    MockNvmFlash mock_;
    Bytes journal_;
    std::uint64_t now_us_ = 0;
    std::string step_;
    bool erasing_ = false;
    std::size_t page_ = 0;
    unsigned questions_ = 0;
};

TEST(NvmNextPage, next_page_issue) {
    const Bytes& saved = fx().blob("one25@6");
    const std::size_t image = saved.size();
    const std::size_t pages = (image + kPage - 1) / kPage;
    ASSERT_GE(pages, 3u);
    // page p is still busy at its first p % 3 questions
    PagedFlash flash;
    flash.answer = [](std::size_t page, unsigned question) { return question < page % 3 ? kBusy : kDone; };
    Trace want;
    for (std::size_t page = 0; page < pages; ++page) {
        want.insert(want.end(), page % 3, "busy");
        want.push_back(page + 1 < pages ? "done, " + page_issue(page + 1, image) : "done");
    }
    for (std::size_t at = 0; at < image; at += kReadBack) {
        want.push_back(call("read", at, std::min(kReadBack, image - at)));
    }

    flash.save_to_first_page();
    EXPECT_EQ(flash.first_page, page_issue(0, image));
    EXPECT_EQ(flash.until_idle(), want);
    EXPECT_EQ(nvm_store_status()->commits_ok, 1u);
    EXPECT_TRUE(slot_holds(flash.slot(NVM_SLOT_B), saved)) << "the slot does not hold the changed container";
}

// The attempt ended in the last step of its trace: nothing is issued for the
// rest of the 1,000 ms backoff, the authority is whole, and the retry, from
// its erase, commits on a flash that answers.
void expect_attempt_over(PagedFlash& flash) {
    const nvm_status* s = nvm_store_status();
    EXPECT_TRUE(s->commits_failed == 1u && s->first_failed == NVM_VD_PROGRAM && s->commits_ok == 0u && s->auth == 0)
        << "failed " << s->commits_failed << ", verdict " << s->first_failed << ", ok " << s->commits_ok << ", auth "
        << s->auth;
    flash.pass_us = 100 * kMs;
    for (int pass = 1; pass < 10; ++pass) {
        EXPECT_EQ(flash.service(), "") << pass * 100 << " ms into the backoff";
    }
    EXPECT_TRUE(slot_holds(flash.slot(NVM_SLOT_A), fx().blob("golden@5"))) << "the authoritative slot changed";
    flash.pass_us = 1000;
    flash.answer = [](std::size_t, unsigned) { return kDone; };
    flash.refuses = [](std::size_t) { return false; };
    std::string step;
    for (std::size_t n = 0; n < kStepCap && step.empty(); ++n) {
        step = flash.service();
    }
    EXPECT_EQ(step, "erase") << "the retry's first call";
    flash.until_idle();
    EXPECT_EQ(nvm_store_status()->commits_ok, 1u);
    EXPECT_TRUE(slot_holds(flash.slot(NVM_SLOT_B), fx().blob("one25@6"))) << "the retry's container";
}

TEST(NvmNextPage, page_question_fails) {
    const std::size_t image = fx().blob("one25@6").size();
    const std::size_t pages = (image + kPage - 1) / kPage;
    ASSERT_GE(pages, 3u);
    for (const std::size_t failing : {std::size_t{0}, pages / 2, pages - 1}) {
        SCOPED_TRACE("page " + std::to_string(failing) + " of " + std::to_string(pages));
        {
            SCOPED_TRACE("the device cannot be asked");
            PagedFlash flash;
            flash.answer = [failing](std::size_t page, unsigned) { return page == failing ? kFault : kDone; };
            flash.save_to_first_page();
            Trace want;
            for (std::size_t page = 1; page <= failing; ++page) {
                want.push_back("done, " + page_issue(page, image));
            }
            want.push_back("fault");
            EXPECT_EQ(flash.until_idle(), want);
            expect_attempt_over(flash);
        }
        {
            // 10 ms a pass: each page before it ends 40 ms after its own
            // issue, and it is given up at the first question past 50 ms
            SCOPED_TRACE("the page never ends");
            PagedFlash flash;
            flash.answer = [failing](std::size_t page, unsigned question) {
                return page == failing || question < 3 ? kBusy : kDone;
            };
            flash.save_to_first_page();
            flash.pass_us = 10 * kMs;
            Trace want;
            for (std::size_t page = 1; page <= failing; ++page) {
                want.insert(want.end(), 3, "busy");
                want.push_back("done, " + page_issue(page, image));
            }
            want.insert(want.end(), 6, "busy");
            EXPECT_EQ(flash.until_idle(), want);
            expect_attempt_over(flash);
        }
    }
    SCOPED_TRACE("the port refuses the next page");
    PagedFlash flash;
    flash.refuses = [](std::size_t page) { return page == 1; };
    flash.save_to_first_page();
    EXPECT_EQ(flash.until_idle(), Trace{"done, " + page_issue(1, image)});
    expect_attempt_over(flash);
}

}  // namespace
}  // namespace nvm_test
