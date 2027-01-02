// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// Sends FRAMES into the MAC's side of milan_datapath and prints every frame that stands behind the receive filter's
// place, then the registers of the measuring tools. run.py compares what the builds print.
//
// Arguments: the boot values of MAC_ADDR_LO, MAC_ADDR_HI, TCAM_CTRL, and the bits that the boot sets in MAC_CTRL.

#include "Vmilan_datapath.h"
#include "Vmilan_datapath___024root.h"
#include "Vmilan_datapath_axi_stream_if.h"
#include "verilated.h"

#include <array>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <memory>
#include <string>
#include <vector>

namespace {

constexpr uint16_t kMacCtrl = 0x100;
constexpr uint16_t kMacAddrLo = 0x108;
constexpr uint16_t kMacAddrHi = 0x10C;
constexpr uint16_t kTcamCtrl = 0x700;
constexpr uint16_t kFirstTool = 0x874;  //! the latency taps' words, then the datapath probes'
constexpr uint16_t kLastTool = 0x8C4;
constexpr int kGuard = 1000;    //! cycles after which a bus that does not answer ends the run
constexpr int kSettle = 64;     //! cycles between the last beat of a frame and the next frame

struct Frame {
    std::array<uint8_t, 6> to;
    uint16_t ethertype;
    size_t octets;      //! without the FCS
    bool bad;           //! the MAC's error mark on the last beat
    std::vector<uint8_t> header = {};   //! the first octets after the ethertype; a pattern follows
};

using Station = std::array<uint8_t, 6>;

std::vector<Frame> frames(const Station& own) {
    return {
        {own, 0x0800, 60, false},
        {own, 0x22F0, 82, false},
        {own, 0x0800, 61, true},                                            // a wrong FCS
        {{0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF}, 0x0806, 60, false},          // broadcast
        {{0x02, 0x11, 0x22, 0x33, 0x44, 0x55}, 0x0800, 1514, false},        // flooded: another station's
        {{0x02, 0x11, 0x22, 0x33, 0x44, 0x56}, 0x0800, 65, true},
        {{0x01, 0x80, 0xC2, 0x00, 0x00, 0x0E}, 0x88F7, 68, false},          // gPTP
        {{0x01, 0x80, 0xC2, 0x00, 0x00, 0x21}, 0x88F5, 60, false},          // MVRP
        {{0x91, 0xE0, 0xF0, 0x01, 0x00, 0x00}, 0x22F0, 82, false},          // ADP and ACMP
        {{0x91, 0xE0, 0xF0, 0x00, 0xFE, 0x01}, 0x22F0, 230, false, {0x02, 0x80}},   // a stream: AAF with a stream_id
        {{0x01, 0x00, 0x5E, 0x00, 0x00, 0xFB}, 0x0800, 342, false},         // another multicast
        {{0x33, 0x33, 0x00, 0x00, 0x00, 0x01}, 0x86DD, 86, true},
    };
}

class Bench {
 public:
    void boot(const std::array<uint32_t, 4>& value) {
        dut_->axis_resetn = dut_->gtx_resetn = 0;
        dut_->i_link_up = dut_->i_full_duplex = 1;
        dut_->i_mac_speed = 2;
        dut_->i_mmcm_locked = 1;
        dut_->m_axis_mac_tx_tready = 1;
        run(8);
        dut_->axis_resetn = dut_->gtx_resetn = 1;
        run(1024);      // the registers take their start values
        write(kMacAddrLo, value[0]);
        write(kMacAddrHi, value[1]);
        write(kTcamCtrl, value[2]);
        write(kMacCtrl, read(kMacCtrl) | value[3]);
    }

    void send(const Frame& frame, uint8_t number) {
        std::vector<uint8_t> octets(frame.to.begin(), frame.to.end());
        for (int i = 0; i < 6; i++) octets.push_back(static_cast<uint8_t>(0x20 + i));
        octets.push_back(static_cast<uint8_t>(frame.ethertype >> 8));
        octets.push_back(static_cast<uint8_t>(frame.ethertype));
        octets.insert(octets.end(), frame.header.begin(), frame.header.end());
        while (octets.size() < frame.octets) octets.push_back(static_cast<uint8_t>(octets.size() * 7 + number));
        for (size_t at = 0; at < octets.size(); at += 8) beat(octets, at, frame.bad);
        dut_->s_axis_mac_rx_tvalid = dut_->s_axis_mac_rx_tlast = dut_->s_axis_mac_rx_tuser = 0;
    }

    void run(int cycles) {
        for (int i = 0; i < cycles; i++) step();
    }

    uint32_t read(uint16_t address) {
        dut_->s_axi_araddr = address;
        dut_->s_axi_arvalid = dut_->s_axi_rready = 1;
        wait(dut_->s_axi_arready);
        dut_->s_axi_arvalid = 0;
        uint32_t word = 0;
        for (int i = 0; i < kGuard; i++) {
            dut_->eval();
            word = dut_->s_axi_rdata;
            if (dut_->s_axi_rvalid) break;
            step();
        }
        if (!dut_->s_axi_rvalid) stop("no answer to a read");
        step();
        return word;
    }

 private:
    std::unique_ptr<Vmilan_datapath> dut_ = std::make_unique<Vmilan_datapath>();
    std::string arrived_;       //! the frame that now arrives, in hexadecimal

    [[noreturn]] static void stop(const char* why) {
        std::printf("STOPPED %s\n", why);
        std::exit(2);
    }

    void clocks(int level) {
        dut_->axis_clk = dut_->gtx_clk = dut_->i_ps_clk = dut_->clk_audio_i = dut_->clk_tdm_i =
            static_cast<uint8_t>(level);
        dut_->eval();
    }

    void step() {
        clocks(0);
        look();
        clocks(1);
    }

    //! Takes the beat that stands behind the filter's place, and prints a frame at its end.
    void look() {
        const auto& net = *dut_->rootp;
        if (!dut_->axis_resetn || !net.milan_datapath__DOT__rx_fabric_valid_w) return;
        for (int i = 0; i < 8; i++) {
            if (!(net.milan_datapath__DOT__rx_fabric_keep_w >> i & 1)) continue;
            char octet[3];
            std::snprintf(octet, sizeof octet, "%02x",
                          static_cast<unsigned>(net.milan_datapath__DOT__rx_fabric_data_w >> (8 * i) & 0xFF));
            arrived_ += octet;
        }
        if (!net.milan_datapath__DOT__rx_fabric_last_w) return;
        std::printf("FRAME %s %s\n", net.__PVT__milan_datapath__DOT__rx_axis_fabric->tuser ? "bad" : "good",
                    arrived_.c_str());
        arrived_.clear();
    }

    void beat(const std::vector<uint8_t>& octets, size_t at, bool bad) {
        uint64_t data = 0;
        uint8_t keep = 0;
        for (size_t i = 0; i < 8 && at + i < octets.size(); i++) {
            data |= static_cast<uint64_t>(octets[at + i]) << (8 * i);
            keep = static_cast<uint8_t>(keep | 1u << i);
        }
        const bool last = at + 8 >= octets.size();
        dut_->s_axis_mac_rx_tdata = data;
        dut_->s_axis_mac_rx_tkeep = keep;
        dut_->s_axis_mac_rx_tvalid = 1;
        dut_->s_axis_mac_rx_tlast = last;
        dut_->s_axis_mac_rx_tuser = last && bad;
        wait(dut_->s_axis_mac_rx_tready);
    }

    //! Runs until a clock edge has taken what stands on the bus.
    void wait(const uint8_t& ready) {
        for (int i = 0; i < kGuard; i++) {
            dut_->eval();
            const bool taken = ready != 0;
            step();
            if (taken) return;
        }
        stop("a bus did not take its beat");
    }

    void write(uint16_t address, uint32_t word) {
        dut_->s_axi_awaddr = address;
        dut_->s_axi_wdata = word;
        dut_->s_axi_wstrb = 0xF;
        dut_->s_axi_awvalid = dut_->s_axi_wvalid = dut_->s_axi_bready = 1;
        for (int i = 0; i < kGuard && (dut_->s_axi_awvalid || dut_->s_axi_wvalid); i++) {
            dut_->eval();
            const bool address_taken = dut_->s_axi_awready;
            const bool word_taken = dut_->s_axi_wready;
            step();
            if (address_taken) dut_->s_axi_awvalid = 0;
            if (word_taken) dut_->s_axi_wvalid = 0;
        }
        wait(dut_->s_axi_bvalid);
    }
};

}  // namespace

int main(int argc, char** argv) {
    std::array<uint32_t, 4> value{};
    if (argc != 5) return 2;
    for (size_t i = 0; i < 4; i++) value[i] = static_cast<uint32_t>(std::strtoul(argv[i + 1], nullptr, 0));
    Station own{};
    for (size_t i = 0; i < 6; i++) own[i] = static_cast<uint8_t>(value[i / 4] >> (8 * (i % 4)));

    Bench bench;
    bench.boot(value);
    uint8_t number = 0;
    for (const int gap : {kSettle, 0}) {
        for (const Frame& frame : frames(own)) {
            bench.send(frame, number++);
            bench.run(gap);
        }
    }
    bench.run(kSettle);
    std::printf("SENT %d\n", number);
    for (uint16_t address = kFirstTool; address <= kLastTool; address += 4)
        std::printf("TOOL 0x%03X 0x%08X\n", address, bench.read(address));
    std::printf("END\n");
    return 0;
}
