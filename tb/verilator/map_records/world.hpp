// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// The datapath around KL_map_records, clock by clock: the live maps, the
// reset maps, the boot writer's sweep, the processor's own restore, a
// controller that changes maps, the record memory and the edit server. Every
// clock also holds the module to the rules that need no case of their own
// (Rules below).

#ifndef MAP_RECORDS_WORLD_HPP
#define MAP_RECORDS_WORLD_HPP

#include <cstdint>
#include <optional>
#include <random>
#include <type_traits>
#include <vector>

#include "Vtb_map_records.h"
#include "../../common/verilator_harness.hpp"
#include "models.hpp"

namespace map_records {

constexpr long kTick = 16;   //! clocks between two millisecond ticks: far fewer than on hardware
constexpr long kWindow = 500;        //! ticks from the first change to its write, and between two attempts
constexpr long kRestoreWait = 20;    //! ticks a restore waits for the memory, milan_datapath's default
constexpr long kRestoreAll = 1000;   //! ticks a whole restore may take
constexpr long kWriteWait = 1000;    //! ticks a write waits for the memory

//! Writes `width` bits of `value` at `lsb` of a port, scalar or wide.
template <typename T>
void put(T& port, unsigned lsb, unsigned width, uint64_t value) {
    for (unsigned b = 0; b < width; ++b) {
        const unsigned bit = lsb + b;
        const bool one = (value >> b) & 1u;
        if constexpr (std::is_integral_v<T>) {
            const T m = static_cast<T>(static_cast<T>(1) << bit);
            port = static_cast<T>(one ? (port | m) : (port & static_cast<T>(~m)));
        } else {
            const uint32_t m = 1u << (bit % 32);
            if (one) port[bit / 32] |= m;
            else port[bit / 32] &= ~m;
        }
    }
}

//! How the processor's own restore ends.
enum class ProcessorEnd { complete, closed, defaults, rolled_back };

//! A controller's change of one port's map, taken on one clock.
struct Change {
    Port port{};
    Set set{};
};

//! What the module broke on some clock, whatever the case was about.
struct Rules {
    long reset = 0;     //! an output that is not at its reset level in reset
    long owner = 0;     //! the edit face or the run flag outside the walk
    long sweep = 0;     //! an edit beat while the boot writer sweeps
    long command = 0;   //! a command with another record's id or length, or in the wrong direction
    long raised = 0;    //! a dirty bit that did not follow the changes
    long cleared = 0;   //! a dirty bit cleared with its record not in the memory and not given up
};

class World {
 public:
    //! The model starts out of reset, so that the first one has its falling edge.
    World() {
        dut_->axis_clk = 0;
        dut_->axis_resetn = 1;
        dut_->eval();
    }

    RecordMemory memory{};
    EditServer server{};
    Rules rules{};
    std::vector<Step> steps{};
    bool transaction_open = false;   //! a controller's edit is under way
    bool edit_requested = false;     //! the processor's request is on the edit face
    unsigned sweep_clocks = 70;

    const Maps& maps() const { return maps_; }
    const Maps& reset_maps() const { return reset_; }
    long now() const { return now_; }
    long restore_began() const { return began_; }
    long roll_backs() const { return roll_backs_; }
    long aborts() const { return aborts_; }
    bool holding() { return dut_->amr_rs_hold_r != 0; }
    bool failed() { return dut_->amr_rs_fail_r != 0; }
    bool validated() { return dut_->amr_rs_valid_r != 0; }
    bool alarmed() { return dut_->amr_alarm_r != 0; }
    uint32_t dirty() { return static_cast<uint32_t>(dut_->amr_dirty_r); }
    bool dirty(const Port& p) { return ((dirty() >> p.record()) & 1u) != 0; }

    //! A reset, then the processor's own restore, up to its end.
    void power_up(const Maps& reset_maps, ProcessorEnd end = ProcessorEnd::complete) {
        memory.power_cut();
        server.reset();
        steps.clear();
        server.steps.clear();
        memory.commands.clear();
        maps_ = reset_ = reset_maps;
        change_.reset();
        transaction_open = edit_requested = false;
        end_.reset();
        sweep_left_ = 1;
        roll_backs_ = aborts_ = 0;
        dut_->axis_resetn = 0;
        check_reset();
        for (int i = 0; i < 2; ++i) clock();
        dut_->axis_resetn = 1;
        running_ = false;
        last_dirty_ = 0;
        last_change_.reset();
        run(20);
        start_ = true;
        clock();
        start_ = false;
        began_ = now_;
        run(100);
        end_ = end;
    }

    void run(long clocks) {
        for (long i = 0; i < clocks; ++i) clock();
    }

    //! Runs until `done` holds; false when `limit` clocks were not enough.
    template <typename Condition>
    bool until(Condition done, long limit) {
        for (long i = 0; i < limit; ++i) {
            if (done()) return true;
            clock();
        }
        return done();
    }

    //! Runs a restore to its end, and one clock more: the rules see what the walk leaves behind.
    bool restore() {
        const bool ended = until([this] { return !holding(); }, 2 * kRestoreAll * kTick);
        clock();
        return ended;
    }

    //! Feeds one input cluster from another source, as only the CSR writer can.
    void feed_from_another_source(const Port& p, unsigned cluster) { maps_.input[in_base(p.index) + cluster] |= 0x40; }

    void change(const Port& p, const Set& set) {
        change_ = Change{p, set};
        clock();
    }

    //! One clock: inputs, the edit verdict, the rules, then the rising edge.
    void clock() {
        drive();
        dut_->eval();
        const EditOut edit = edit_out();
        const RecordOut record = record_out();
        const bool verdict = server.verdict(edit, maps_);
        dut_->pp_amap_edit_data_w = verdict;
        dut_->eval();
        if (dut_->axis_resetn) watch(edit, record);
        const bool rolling = dut_->amr_rb_r != 0;
        dut_->axis_clk = 1;
        dut_->eval();
        dut_->axis_clk = 0;
        dut_->eval();
        if (dut_->axis_resetn) advance(edit, record, rolling);
        ++now_;
    }

 private:
    void drive() {
        auto& d = *dut_;
        d.amr_tick_r = now_ % kTick == 0;
        d.pp_restore_go_w = start_;
        d.pp_restore_done_w = end_ && *end_ != ProcessorEnd::closed;
        d.pp_restore_closed_w = end_ == ProcessorEnd::closed;
        d.pp_restore_rb_w = end_ == ProcessorEnd::rolled_back;
        d.pp_rs_cause_w = end_ == ProcessorEnd::defaults ? 3 : 0;
        d.amap_sweep_busy_w = sweep_left_ != 0;
        d.amap_edit_live_wr_p = change_.has_value();
        d.amap_edit_type_r = change_ ? change_->port.type() : 0;
        d.amap_edit_index_r = change_ ? change_->port.index : 0;
        d.amap_edit_txn_active_r = transaction_open || change_;
        d.pp_amap_edit_req_w = edit_requested || (running_ && d.amr_ed_req_r);
        drive_record_face(memory.answer());
        if (!(driven_ == maps_)) drive_maps();
        if (!(driven_reset_ == reset_)) drive_reset_maps();
    }

    void drive_record_face(const RecordIn& in) {
        auto& d = *dut_;
        d.mrec_gnt_w = in.gnt;
        d.mrec_wready_w = in.wready;
        d.mrec_rvalid_w = in.rvalid;
        d.mrec_rdata_w = in.rdata;
        d.mrec_done_w = in.done;
        d.mrec_err_w = in.err;
    }

    void drive_maps() {
        auto& d = *dut_;
        driven_ = maps_;
        for (unsigned k = 0; k < kInKeys; ++k) put(d.amap_in_store_r, 8 * k, 8, maps_.input[k]);
        for (unsigned k = 0; k < kOutKeys; ++k) {
            const OutKey& key = maps_.output[k];
            put(d.amap_out_owner_v_r, k, 1, key.owned);
            put(d.amap_out_owner_r, 16 * k, 16, key.port);
            put(d.amap_out_cluster_r, 16 * k, 16, key.cluster);
        }
    }

    void drive_reset_maps() {
        auto& d = *dut_;
        driven_reset_ = reset_;
        for (unsigned k = 0; k < kInKeys; ++k) put(d.amap_in_boot_w, 8 * k, 8, reset_.input[k]);
        for (unsigned k = 0; k < kOutKeys; ++k) put(d.amap_out_boot_w, k, 1, reset_.output[k].owned);
    }

    EditOut edit_out() const {
        const auto& d = *dut_;
        return {d.amr_ed_req_r != 0, d.amr_ed_phase_r,      d.amr_ed_remove_r != 0,
                d.amr_ed_type_r,     d.amr_ed_index_r,      d.amr_ed_count_r,
                d.amr_ed_rec_r,      d.amr_ed_record_r};
    }

    RecordOut record_out() const {
        const auto& d = *dut_;
        return {d.amr_req_r != 0,
                d.amr_we_r != 0,
                d.amr_abort_r != 0,
                d.amr_rid_w,
                static_cast<uint16_t>(d.amr_plen_w + 8),
                d.amr_wvalid_w != 0,
                d.amr_fbyte_w,
                d.amr_rready_w != 0};
    }

    //! The reset is asynchronous: its levels need no clock.
    void check_reset() {
        dut_->eval();
        const auto& d = *dut_;
        const bool idle = !d.amr_own_r && !d.amr_ed_req_r && !d.amr_rs_run_w && !d.amr_rb_r && !d.amr_rs_fail_r
                          && !d.amr_rs_valid_r && !d.amr_req_r && !d.amr_abort_r && !d.amr_wvalid_w
                          && !d.amr_rready_w && !d.amr_alarm_r && dirty() == 0;
        if (!idle || !d.amr_rs_hold_r) ++rules.reset;
    }

    void watch(const EditOut& edit, const RecordOut& record) {
        const auto& d = *dut_;
        const bool walking = running_ && d.amr_rs_hold_r;
        if ((d.amr_own_r != 0) != walking || (d.amr_rs_run_w != 0) != walking || (edit.req && !walking)) ++rules.owner;
        if (sweep_left_ != 0 && edit.req) ++rules.sweep;
        if (record.req && !own_record(record)) ++rules.command;
        watch_dirty();
        roll_backs_ += d.amr_rb_r != 0;
        aborts_ += d.amr_abort_r != 0;
    }

    //! A command names a dynamic port's record at its own length: a read in the walk, a write after it.
    bool own_record(const RecordOut& record) {
        if (record.write == holding()) return false;
        for (const Port& p : dynamic_ports())
            if (p.record_id() == record.id) return p.record_bytes() == record.length;
        return false;
    }

    void watch_dirty() {
        const uint32_t was = last_dirty_;
        const uint32_t is = dirty();
        const uint32_t changed = last_change_ ? 1u << last_change_->record() : 0;
        if ((is & changed) != changed || (is & ~was & ~changed) != 0) ++rules.raised;
        for (const Port& p : dynamic_ports())
            if (((was & ~is) >> p.record()) & 1u)
                if (!saved(p) && !given_up(p)) ++rules.cleared;
        last_dirty_ = is;
    }
    bool saved(const Port& p) const {
        const auto record = memory.records.find(p.record_id());
        return record != memory.records.end() && record->second == encode(p, set_of(p, maps_));
    }
    //! the last three attempts at a record failed, and the alarm says so
    bool given_up(const Port& p) {
        unsigned failed = 0;
        for (auto c = memory.commands.rbegin(); c != memory.commands.rend() && c->id == p.record_id(); ++c) {
            if (c->end != Command::End::error && c->end != Command::End::aborted) break;
            ++failed;
        }
        return failed >= 3 && alarmed();
    }

    //! The rising edge, in the models.
    void advance(const EditOut& edit, const RecordOut& record, bool rolling) {
        if (end_ == ProcessorEnd::complete) running_ = true;
        if (end_ && sweep_left_ == 1 && !swept_) sweep_left_ = 1 + sweep_clocks;
        swept_ = end_.has_value();
        if (end_ && sweep_left_ != 0) --sweep_left_;
        const std::size_t reads = memory.commands.size();
        memory.clock(record, now_);
        if (memory.commands.size() != reads && !record.write) log_read(record.id);
        const std::size_t edits = server.steps.size();
        server.clock(edit, maps_);
        if (server.steps.size() != edits) steps.push_back(server.steps.back());
        last_change_.reset();
        if (change_) {
            replace_set(maps_, change_->port, change_->set);
            last_change_ = change_->port;
            change_.reset();
        }
        if (rolling) {
            maps_ = reset_;
            sweep_left_ = sweep_clocks;
        }
    }

    void log_read(uint8_t id) {
        for (const Port& p : dynamic_ports())
            if (p.record_id() == id) steps.push_back({Step::Kind::read, p, false, {}});
    }

    milan::tb::Model<Vtb_map_records> dut_;
    Maps maps_{};
    Maps reset_{};
    Maps driven_{};
    Maps driven_reset_{};
    std::optional<Change> change_{};
    std::optional<ProcessorEnd> end_{};
    std::optional<Port> last_change_{};
    uint32_t last_dirty_ = 0;
    bool start_ = false;
    bool running_ = false;
    bool swept_ = false;
    unsigned sweep_left_ = 0;
    long now_ = 0;
    long began_ = 0;
    long roll_backs_ = 0;
    long aborts_ = 0;
};

}  // namespace map_records

#endif  // MAP_RECORDS_WORLD_HPP
