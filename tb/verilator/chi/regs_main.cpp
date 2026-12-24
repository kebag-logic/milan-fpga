// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// KL_chi_regs on its own (#1096): the CHI block of the control host interface
// window, read and written on its host port the way KL_chi_core drives it.
// Every offset, field, key and table comes from the generated C header
// (chi_contract.h), so this bench reads the contract the way a host does. The
// Makefile builds it three times: the soft core's form (no PHY pins, no reload,
// no mover, one interface) and the full form at two interfaces and at every PHY
// slot; the CHI_TB_* defines say which.
//
// Checks: the identity, features and shape, and a contract 1.0 host's refusal of
// this ID (chi_v1_reader.hpp); the directory walk and the empty
// entries after it; read-only words ignore writes; a partial strobe is
// refused and counted; holes and the write-only RELOAD read 0; the reload key
// pulses reload_p_o once only when RELOAD_P, a wrong key is counted; a
// refusal from the decode is counted; BUS_ERR saturates; the interrupt
// summary per source; HOST_AGE after reset, after HOST_ALIVE, per tick and
// saturated; the PHY slots (outputs per slot, synchronised inputs, the PHY
// interrupt, slots past INTERFACES_P), or, without PHY_PINS_P, slots that read
// 0 and drive nothing.

#include <cstdint>
#include <cstdio>

#include "../../common/verilator_harness.hpp"
#include "VKL_chi_regs.h"
#include "chi_contract.h"
#include "chi_v1_reader.hpp"
#include "verilated.h"

#ifndef CHI_TB_PHY_PINS
#error "CHI_TB_PHY_PINS must be defined"
#endif
#ifndef CHI_TB_INTERFACES
#error "CHI_TB_INTERFACES must be defined"
#endif
#ifndef CHI_TB_RELOAD
#error "CHI_TB_RELOAD must be defined"
#endif
#ifndef CHI_TB_MOVER
#error "CHI_TB_MOVER must be defined"
#endif

#if (CHI_TB_PHY_PINS != 0) && (CHI_TB_PHY_PINS != 1)
#error "CHI_TB_PHY_PINS must be 0 or 1"
#endif
#if (CHI_TB_RELOAD != 0) && (CHI_TB_RELOAD != 1)
#error "CHI_TB_RELOAD must be 0 or 1"
#endif
#if (CHI_TB_MOVER != 0) && (CHI_TB_MOVER != 1)
#error "CHI_TB_MOVER must be 0 or 1"
#endif
#if (CHI_TB_INTERFACES < 1) || (CHI_TB_INTERFACES > CHI_PHY_SLOTS)
#error "CHI_TB_INTERFACES must be in the contract range"
#endif

namespace {

// The window's registers are 32-bit words.
constexpr std::uint32_t kWordBytes = sizeof(std::uint32_t);
constexpr std::uint32_t kDirWords = CHI_DIR_STRIDE / kWordBytes;
constexpr std::uint32_t kFullStrobe = 0xFu;
constexpr std::uint32_t kPartialStrobe = 0x1u;
constexpr std::uint32_t kAllOnes = 0xFFFFFFFFu;
constexpr std::uint32_t kResetEdges = 4;
constexpr std::uint32_t kSyncEdges = 3;
constexpr std::uint32_t kAgeTicks = 3;
constexpr std::uint32_t kAliveValue = 5;

#define CHI_TB_STR2(x) #x
#define CHI_TB_STR(x) CHI_TB_STR2(x)
// The tally's label names the form, so a sweep log tells the two builds apart.
constexpr const char* kLabel = "chi_regs (PHY_PINS " CHI_TB_STR(CHI_TB_PHY_PINS) ", INTERFACES "
    CHI_TB_STR(CHI_TB_INTERFACES) ", RELOAD " CHI_TB_STR(CHI_TB_RELOAD) ", MOVER " CHI_TB_STR(CHI_TB_MOVER) ")";

// Two holes of the CHI block's register map: the word after DIR_COUNT, and the
// word after BUS_ERR, below the first PHY slot.
constexpr std::uint32_t kDirCountHole = CHI_REG_DIR_COUNT + kWordBytes;
constexpr std::uint32_t kBusErrHole = CHI_REG_BUS_ERR + kWordBytes;

constexpr std::uint32_t kBlkIdent[CHI_N_BLOCKS] = CHI_BLK_IDENT_TBL;
constexpr std::uint32_t kBlkFeature[CHI_N_BLOCKS] = CHI_BLK_FEATURE_TBL;
constexpr std::uint32_t kBlkOffset[CHI_N_BLOCKS] = CHI_BLK_OFFSET_TBL;
constexpr std::uint32_t kBlkBytes[CHI_N_BLOCKS] = CHI_BLK_BYTES_TBL;

constexpr std::uint32_t field_mask(std::uint32_t width) {
    return width == 32u ? kAllOnes : ((std::uint32_t{1} << width) - 1u);
}

std::uint32_t get_field(std::uint32_t value, std::uint32_t lsb,
                        std::uint32_t width) {
    return (value >> lsb) & field_mask(width);
}

std::uint32_t put_field(std::uint32_t value, std::uint32_t lsb,
                        std::uint32_t width) {
    return (value & field_mask(width)) << lsb;
}

std::uint32_t bit_at(std::uint32_t lsb) {
    return std::uint32_t{1} << lsb;
}

struct BusResponse {
    bool ack;
    std::uint32_t data;
    bool reload;
    bool ack_cleared;
    bool reload_low_after_clear;
};

class ChiRegsHarness {
 public:
    ChiRegsHarness() : dut_(model_.get()), check_(kLabel) {}

    int run();

 private:
    void step();
    BusResponse access(bool write, std::uint32_t byte_offset,
                       std::uint32_t value, std::uint8_t be);
    std::uint32_t read32(std::uint32_t byte_offset);
    BusResponse write32(std::uint32_t byte_offset, std::uint32_t value,
                        std::uint8_t be = 0xF);
    std::uint32_t bus_err_count();
    void check_field(const char* what, std::uint32_t value,
                     std::uint32_t lsb, std::uint32_t width,
                     std::uint32_t expected);
    void check_read_only(std::uint32_t byte_offset, const char* name);
    void pulse_ms();
    void check_phy_outputs(std::uint32_t expected, std::uint32_t slot,
                           const char* phase);
    void reset_dut();
    void check_identity();
    void check_directory();
    void check_writes();
    void check_reload();
    void check_irq();
    void check_counters();
    void run_phy_enabled();
    void run_phy_disabled();

    milan::tb::Model<VKL_chi_regs> model_;
    VKL_chi_regs* dut_;
    milan::tb::Checker check_;
};

void ChiRegsHarness::step() {
    dut_->clk_i = 0;
    dut_->eval();
    dut_->clk_i = 1;
    dut_->eval();
}

BusResponse ChiRegsHarness::access(bool write, std::uint32_t byte_offset,
                                   std::uint32_t value, std::uint8_t be) {
    // The response register is updated at the request edge. Sample it before
    // the next edge, then retire the response with req_i low.
    dut_->addr_i = byte_offset / kWordBytes;
    dut_->we_i = write ? 1 : 0;
    dut_->wdata_i = value;
    dut_->be_i = be;
    dut_->req_i = 1;
    step();

    BusResponse response{};
    response.ack = dut_->ack_o != 0;
    response.data = static_cast<std::uint32_t>(dut_->rdata_o);
    response.reload = dut_->reload_p_o != 0;

    dut_->req_i = 0;
    dut_->we_i = 0;
    dut_->wdata_i = 0;
    dut_->be_i = 0;
    step();
    response.ack_cleared = dut_->ack_o == 0;
    response.reload_low_after_clear = dut_->reload_p_o == 0;
    return response;
}

std::uint32_t ChiRegsHarness::read32(std::uint32_t byte_offset) {
    const BusResponse response = access(false, byte_offset, 0, kFullStrobe);
    char what[128];
    std::snprintf(what, sizeof(what), "read ack at byte 0x%x",
                  static_cast<unsigned>(byte_offset));
    check_.that(what, response.ack);
    std::snprintf(what, sizeof(what), "read ack clears at byte 0x%x",
                  static_cast<unsigned>(byte_offset));
    check_.that(what, response.ack_cleared);
    return response.data;
}

BusResponse ChiRegsHarness::write32(std::uint32_t byte_offset,
                                    std::uint32_t value, std::uint8_t be) {
    const BusResponse response = access(true, byte_offset, value, be);
    char what[128];
    std::snprintf(what, sizeof(what), "write ack at byte 0x%x",
                  static_cast<unsigned>(byte_offset));
    check_.that(what, response.ack);
    std::snprintf(what, sizeof(what), "write rdata zero at byte 0x%x",
                  static_cast<unsigned>(byte_offset));
    check_.hex(what, response.data, 0);
    std::snprintf(what, sizeof(what), "write ack clears at byte 0x%x",
                  static_cast<unsigned>(byte_offset));
    check_.that(what, response.ack_cleared);
    return response;
}

std::uint32_t ChiRegsHarness::bus_err_count() {
    return get_field(read32(CHI_REG_BUS_ERR), CHI_BUS_ERR_COUNT_LSB,
                     CHI_BUS_ERR_COUNT_WIDTH);
}

void ChiRegsHarness::check_field(const char* what, std::uint32_t value,
                                 std::uint32_t lsb, std::uint32_t width,
                                 std::uint32_t expected) {
    check_.hex(what, get_field(value, lsb, width), expected);
}

void ChiRegsHarness::check_read_only(std::uint32_t byte_offset,
                                     const char* name) {
    const std::uint32_t before = read32(byte_offset);
    (void)write32(byte_offset, kAllOnes);
    const std::uint32_t after = read32(byte_offset);
    char what[128];
    std::snprintf(what, sizeof(what), "%s unchanged after write", name);
    check_.hex(what, after, before);
}

void ChiRegsHarness::pulse_ms() {
    dut_->ms_tick_p_i = 1;
    step();
    dut_->ms_tick_p_i = 0;
    step();
}

void ChiRegsHarness::check_phy_outputs(std::uint32_t expected,
                                       std::uint32_t slot,
                                       const char* phase) {
    char what[128];
    std::snprintf(what, sizeof(what), "%s slot %u MDC output", phase,
                  static_cast<unsigned>(slot));
    check_.hex(what, static_cast<std::uint32_t>(dut_->phy_mdc_o), expected);
    std::snprintf(what, sizeof(what), "%s slot %u MDIO_O output", phase,
                  static_cast<unsigned>(slot));
    check_.hex(what, static_cast<std::uint32_t>(dut_->phy_mdio_o), expected);
    std::snprintf(what, sizeof(what), "%s slot %u MDIO_OE output", phase,
                  static_cast<unsigned>(slot));
    check_.hex(what, static_cast<std::uint32_t>(dut_->phy_mdio_oe_o), expected);
    std::snprintf(what, sizeof(what), "%s slot %u PHY_RST output", phase,
                  static_cast<unsigned>(slot));
    check_.hex(what, static_cast<std::uint32_t>(dut_->phy_rst_o), expected);
}

void ChiRegsHarness::reset_dut() {
    dut_->clk_i = 0;
    dut_->rst_n = 0;
    dut_->req_i = 0;
    dut_->we_i = 0;
    dut_->addr_i = 0;
    dut_->wdata_i = 0;
    dut_->be_i = 0;
    dut_->refused_p_i = 0;
    dut_->ms_tick_p_i = 0;
    dut_->irq_mbx_i = 0;
    dut_->irq_csr_i = 0;
    dut_->phy_mdio_i = 0;
    dut_->phy_int_i = 0;
    for (std::uint32_t edge = 0; edge < kResetEdges; ++edge) {
        step();
    }
    dut_->rst_n = 1;
    step();
}

void ChiRegsHarness::check_identity() {
    // Identity and the parameter-dependent feature and shape fields.
    const std::uint32_t id = read32(CHI_REG_ID);
    check_field("ID.MAGIC", id, CHI_ID_MAGIC_LSB, CHI_ID_MAGIC_WIDTH,
                CHI_MAGIC);
    check_field("ID.MAJOR", id, CHI_ID_MAJOR_LSB, CHI_ID_MAJOR_WIDTH,
                CHI_MAJOR);
    check_field("ID.MINOR", id, CHI_ID_MINOR_LSB, CHI_ID_MINOR_WIDTH,
                CHI_MINOR);

    const std::uint32_t features = read32(CHI_REG_FEATURES);
    check_field("FEATURES.MOVER", features, CHI_FEATURES_MOVER_LSB,
                CHI_FEATURES_MOVER_WIDTH, CHI_TB_MOVER);
    check_field("FEATURES.PHY_PINS", features, CHI_FEATURES_PHY_PINS_LSB,
                CHI_FEATURES_PHY_PINS_WIDTH, CHI_TB_PHY_PINS);
    check_field("FEATURES.RELOAD", features, CHI_FEATURES_RELOAD_LSB,
                CHI_FEATURES_RELOAD_WIDTH, CHI_TB_RELOAD);
    const std::uint32_t shape = read32(CHI_REG_SHAPE);
    check_field("SHAPE.INTERFACES", shape, CHI_SHAPE_INTERFACES_LSB,
                CHI_SHAPE_INTERFACES_WIDTH, CHI_TB_INTERFACES);

    // A host of contract 1.0 (chi_v1_reader.hpp) refuses this ID by its major and accepts a 1.0 ID, its
    // positive control. Its 3-bit SHAPE.INTERFACES is why: at every slot it reads 8 as 0.
    check_.that("a contract 1.0 host refuses this ID", !chi_v1::accepts(id));
    check_.that("a contract 1.0 host accepts a 1.0 ID", chi_v1::accepts(chi_v1::own_id()));
    if (CHI_TB_INTERFACES == CHI_PHY_SLOTS) {
        check_.dec("SHAPE.INTERFACES as a contract 1.0 host decodes it", chi_v1::interfaces(shape), 0);
    }

    const std::uint32_t dir_count = read32(CHI_REG_DIR_COUNT);
    check_.hex("DIR_COUNT", dir_count, CHI_N_BLOCKS);
    check_field("DIR_COUNT.COUNT", dir_count, CHI_DIR_COUNT_COUNT_LSB,
                CHI_DIR_COUNT_COUNT_WIDTH, CHI_N_BLOCKS);
    check_field("HOST_AGE reset maximum", read32(CHI_REG_HOST_AGE),
                CHI_HOST_AGE_MS_LSB, CHI_HOST_AGE_MS_WIDTH,
                field_mask(CHI_HOST_AGE_MS_WIDTH));
}

void ChiRegsHarness::check_directory() {
    // Walk the used directory entries and check every field; PRESENT follows the FEATURES word.
    const std::uint32_t features = read32(CHI_REG_FEATURES);
    for (std::uint32_t n = 0; n < CHI_N_BLOCKS; ++n) {
        const std::uint32_t entry = CHI_DIR_BASE + n * CHI_DIR_STRIDE;
        const std::uint32_t block = read32(entry + CHI_DIR_REG_BLOCK);
        char what[128];
        std::snprintf(what, sizeof(what), "DIR[%u].BLOCK.IDENT",
                      static_cast<unsigned>(n));
        check_field(what, block, CHI_DIR_BLOCK_IDENT_LSB,
                    CHI_DIR_BLOCK_IDENT_WIDTH, kBlkIdent[n]);
        std::snprintf(what, sizeof(what), "DIR[%u].BLOCK.FEATURE",
                      static_cast<unsigned>(n));
        check_field(what, block, CHI_DIR_BLOCK_FEATURE_LSB,
                    CHI_DIR_BLOCK_FEATURE_WIDTH, kBlkFeature[n]);
        const std::uint32_t feature = kBlkFeature[n];
        const std::uint32_t present =
            feature == CHI_FEATURE_ALWAYS
                ? 1u
                : (features >> feature) & 1u;
        std::snprintf(what, sizeof(what), "DIR[%u].BLOCK.PRESENT",
                      static_cast<unsigned>(n));
        check_field(what, block, CHI_DIR_BLOCK_PRESENT_LSB,
                    CHI_DIR_BLOCK_PRESENT_WIDTH, present);
        std::snprintf(what, sizeof(what), "DIR[%u].OFFSET",
                      static_cast<unsigned>(n));
        check_field(what, read32(entry + CHI_DIR_REG_OFFSET),
                    CHI_DIR_OFFSET_VALUE_LSB, CHI_DIR_OFFSET_VALUE_WIDTH,
                    kBlkOffset[n]);
        std::snprintf(what, sizeof(what), "DIR[%u].BYTES",
                      static_cast<unsigned>(n));
        check_field(what, read32(entry + CHI_DIR_REG_BYTES),
                    CHI_DIR_BYTES_VALUE_LSB, CHI_DIR_BYTES_VALUE_WIDTH,
                    kBlkBytes[n]);
    }

    // All four words of every unused directory entry read as zero.
    for (std::uint32_t n = CHI_N_BLOCKS; n < CHI_DIR_ENTRIES; ++n) {
        const std::uint32_t entry = CHI_DIR_BASE + n * CHI_DIR_STRIDE;
        for (std::uint32_t word = 0; word < kDirWords; ++word) {
            char what[128];
            std::snprintf(what, sizeof(what), "DIR[%u] word %u is zero",
                          static_cast<unsigned>(n), static_cast<unsigned>(word));
            check_.hex(what,
                       read32(entry + word * kWordBytes),
                       0);
        }
    }
}

void ChiRegsHarness::check_writes() {
    // Read-only registers must not change when written with all ones.
    check_read_only(CHI_REG_ID, "ID");
    check_read_only(CHI_REG_FEATURES, "FEATURES");
    check_read_only(CHI_REG_DIR_COUNT, "DIR_COUNT");
    check_read_only(CHI_REG_BUS_ERR, "BUS_ERR");

    // A partial strobe is refused and cannot enable any interrupt source.
    const std::uint32_t before_partial = bus_err_count();
    (void)write32(CHI_REG_IRQ_ENABLE, 0x7u, kPartialStrobe);
    check_.hex("IRQ_ENABLE after partial write",
               read32(CHI_REG_IRQ_ENABLE), 0);
    check_.hex("BUS_ERR.COUNT after partial write", bus_err_count(),
               before_partial + 1u);

    // Unused holes and the write-only reload register read as zero.
    check_.hex("hole after DIR_COUNT", read32(kDirCountHole), 0);
    check_.hex("hole after BUS_ERR", read32(kBusErrHole), 0);
    check_.hex("RELOAD is write-only", read32(CHI_REG_RELOAD), 0);
}

void ChiRegsHarness::check_reload() {
    // A good reload key pulses only when reload support is present.
    const std::uint32_t before_key = bus_err_count();
    const BusResponse key_response =
        write32(CHI_REG_RELOAD, CHI_RELOAD_KEY);
#if CHI_TB_RELOAD
    check_.that("RELOAD key pulses for one cycle",
                key_response.reload && key_response.reload_low_after_clear);
#else
    check_.that("RELOAD key never pulses",
                !key_response.reload && key_response.reload_low_after_clear);
#endif
    check_.hex("BUS_ERR.COUNT after reload key", bus_err_count(), before_key);

    const std::uint32_t before_bad_key = bus_err_count();
    const BusResponse bad_response =
        write32(CHI_REG_RELOAD, CHI_RELOAD_KEY + 1u);
    check_.that("bad reload key never pulses",
                !bad_response.reload && bad_response.reload_low_after_clear);
    check_.hex("BUS_ERR.COUNT after bad reload key", bus_err_count(),
               before_bad_key + 1u);
    check_.hex("RELOAD still reads zero", read32(CHI_REG_RELOAD), 0);

    // A refusal from the window is counted once.
    const std::uint32_t before_refused = bus_err_count();
    dut_->refused_p_i = 1;
    step();
    dut_->refused_p_i = 0;
    step();
    check_.hex("BUS_ERR.COUNT after refused_p_i", bus_err_count(),
               before_refused + 1u);
}

void ChiRegsHarness::check_irq() {
    // Mailbox interrupt: status is independent of the enable bit.
    dut_->irq_mbx_i = 1;
    dut_->irq_csr_i = 0;
    dut_->phy_int_i = 0;
    dut_->eval();
    check_field("IRQ_STATUS.MBX with MBX high",
                read32(CHI_REG_IRQ_STATUS), CHI_IRQ_STATUS_MBX_LSB,
                CHI_IRQ_STATUS_MBX_WIDTH, 1);
    check_.that("MBX disabled keeps irq_o low", dut_->irq_o == 0);
    (void)write32(CHI_REG_IRQ_ENABLE, bit_at(CHI_IRQ_ENABLE_MBX_LSB));
    check_.that("MBX alone raises irq_o", dut_->irq_o != 0);
    dut_->irq_mbx_i = 0;
    dut_->eval();
    check_.that("MBX low drops irq_o", dut_->irq_o == 0);
    (void)write32(CHI_REG_IRQ_ENABLE, 0);

    // CSR interrupt is tested with no other source active.
    dut_->irq_csr_i = 1;
    dut_->eval();
    check_field("IRQ_STATUS.CSR with CSR high",
                read32(CHI_REG_IRQ_STATUS), CHI_IRQ_STATUS_CSR_LSB,
                CHI_IRQ_STATUS_CSR_WIDTH, 1);
    check_.that("CSR disabled keeps irq_o low", dut_->irq_o == 0);
    (void)write32(CHI_REG_IRQ_ENABLE, bit_at(CHI_IRQ_ENABLE_CSR_LSB));
    check_.that("CSR alone raises irq_o", dut_->irq_o != 0);
    dut_->irq_csr_i = 0;
    dut_->eval();
    check_.that("CSR low drops irq_o", dut_->irq_o == 0);
    (void)write32(CHI_REG_IRQ_ENABLE, 0);
}

void ChiRegsHarness::check_counters() {
    // HOST_ALIVE starts the age counter; three pulses advance it to three.
    const std::uint32_t alive =
        put_field(kAliveValue, CHI_HOST_ALIVE_COUNT_LSB,
                  CHI_HOST_ALIVE_COUNT_WIDTH);
    (void)write32(CHI_REG_HOST_ALIVE, alive);
    check_.hex("HOST_ALIVE reads 5", read32(CHI_REG_HOST_ALIVE), alive);
    check_field("HOST_AGE after HOST_ALIVE write", read32(CHI_REG_HOST_AGE),
                CHI_HOST_AGE_MS_LSB, CHI_HOST_AGE_MS_WIDTH, 0);
    for (std::uint32_t tick = 0; tick < kAgeTicks; ++tick) {
        pulse_ms();
    }
    check_field("HOST_AGE after three ticks", read32(CHI_REG_HOST_AGE),
                CHI_HOST_AGE_MS_LSB, CHI_HOST_AGE_MS_WIDTH, kAgeTicks);

    // Both counters stop at their field's maximum instead of wrapping.
    const std::uint32_t age_max = field_mask(CHI_HOST_AGE_MS_WIDTH);
    for (std::uint32_t tick = kAgeTicks; tick <= age_max; ++tick) {
        pulse_ms();
    }
    check_field("HOST_AGE saturates", read32(CHI_REG_HOST_AGE),
                CHI_HOST_AGE_MS_LSB, CHI_HOST_AGE_MS_WIDTH, age_max);
    const std::uint32_t err_max = field_mask(CHI_BUS_ERR_COUNT_WIDTH);
    for (std::uint32_t n = bus_err_count(); n <= err_max; ++n) {
        dut_->refused_p_i = 1;
        step();
    }
    dut_->refused_p_i = 0;
    step();
    check_.hex("BUS_ERR.COUNT saturates", bus_err_count(), err_max);
}

int ChiRegsHarness::run() {
    reset_dut();
    check_identity();
    check_directory();
    check_writes();
    check_reload();
    check_irq();
    check_counters();
#if CHI_TB_PHY_PINS
    run_phy_enabled();
#else
    run_phy_disabled();
#endif

    return check_.report();
}

#if CHI_TB_PHY_PINS
void ChiRegsHarness::run_phy_enabled() {
    const std::uint32_t driven = bit_at(CHI_PHY_MDC_LSB) |
                                 bit_at(CHI_PHY_MDIO_O_LSB) |
                                 bit_at(CHI_PHY_MDIO_OE_LSB) |
                                 bit_at(CHI_PHY_PHY_RST_LSB);

    for (std::uint32_t i = 0; i < CHI_TB_INTERFACES; ++i) {
        const std::uint32_t slot_offset = CHI_PHY_BASE + i * CHI_PHY_STRIDE;
        const std::uint32_t one_hot = bit_at(i);
        (void)write32(slot_offset, driven);
        check_phy_outputs(one_hot, i, "driven PHY");

        // Drive only this slot and allow the two-flop synchroniser to settle.
        dut_->phy_mdio_i = one_hot;
        dut_->phy_int_i = one_hot;
        for (std::uint32_t edge = 0; edge < kSyncEdges; ++edge) {
            step();
        }
        for (std::uint32_t slot = 0; slot < CHI_TB_INTERFACES; ++slot) {
            const std::uint32_t value =
                read32(CHI_PHY_BASE + slot * CHI_PHY_STRIDE);
            const std::uint32_t expected = slot == i ? 1u : 0u;
            char what[128];
            std::snprintf(what, sizeof(what), "PHY slot %u MDIO_I",
                          static_cast<unsigned>(slot));
            check_field(what, value, CHI_PHY_MDIO_I_LSB,
                        CHI_PHY_MDIO_I_WIDTH, expected);
            std::snprintf(what, sizeof(what), "PHY slot %u PHY_INT",
                          static_cast<unsigned>(slot));
            check_field(what, value, CHI_PHY_PHY_INT_LSB,
                        CHI_PHY_PHY_INT_WIDTH, expected);
        }

        check_field("IRQ_STATUS.PHY with PHY input high",
                    read32(CHI_REG_IRQ_STATUS), CHI_IRQ_STATUS_PHY_LSB,
                    CHI_IRQ_STATUS_PHY_WIDTH, 1);
        check_.that("PHY disabled keeps irq_o low", dut_->irq_o == 0);
        (void)write32(CHI_REG_IRQ_ENABLE, bit_at(CHI_IRQ_ENABLE_PHY_LSB));
        check_.that("PHY interrupt raises irq_o", dut_->irq_o != 0);

        dut_->phy_mdio_i = 0;
        dut_->phy_int_i = 0;
        for (std::uint32_t edge = 0; edge < kSyncEdges; ++edge) {
            step();
        }
        check_.that("PHY low drops irq_o", dut_->irq_o == 0);
        (void)write32(CHI_REG_IRQ_ENABLE, 0);
        (void)write32(slot_offset, 0);
    }

    // Slots beyond the implemented interface count are completely ignored.
    for (std::uint32_t i = CHI_TB_INTERFACES; i < CHI_PHY_SLOTS; ++i) {
        const std::uint32_t slot_offset = CHI_PHY_BASE + i * CHI_PHY_STRIDE;
        check_.hex("unused PHY slot reads zero", read32(slot_offset), 0);
        (void)write32(slot_offset, kAllOnes);
        check_.hex("unused PHY slot ignores write", read32(slot_offset), 0);
        check_phy_outputs(0, i, "unused PHY");
    }
}

#else
void ChiRegsHarness::run_phy_disabled() {
    // Even high input pins cannot appear in a slot without PHY support.
    constexpr std::uint32_t all_pins = field_mask(CHI_TB_INTERFACES);
    dut_->phy_mdio_i = all_pins;
    dut_->phy_int_i = all_pins;
    dut_->eval();
    for (std::uint32_t i = 0; i < CHI_PHY_SLOTS; ++i) {
        const std::uint32_t slot_offset = CHI_PHY_BASE + i * CHI_PHY_STRIDE;
        check_.hex("disabled PHY slot reads zero", read32(slot_offset), 0);
        (void)write32(slot_offset, kAllOnes);
        check_.hex("disabled PHY slot ignores write", read32(slot_offset), 0);
        check_phy_outputs(0, i, "disabled PHY");
    }
    dut_->phy_mdio_i = 0;
    dut_->phy_int_i = 0;
    dut_->eval();
}
#endif

}  // namespace

int main(int argc, char** argv) {
    Verilated::commandArgs(argc, argv);
    ChiRegsHarness harness;
    return harness.run();
}
