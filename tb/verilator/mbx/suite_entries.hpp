// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// suite_entries.hpp - the entries that the contract has and the image has not
// (#1431), a part of suite.hpp. The bench is told how many sources and sinks
// the image has; nothing here asks the mailbox. The entries that it has are
// what every other group of the suite writes and reads, the last one too.

#ifndef MBX_SUITE_ENTRIES_HPP
#define MBX_SUITE_ENTRIES_HPP

namespace mbx_tb {

template <class Bench, class Check>
std::vector<std::uint32_t> Suite<Bench, Check>::missing_registers() const {
    std::vector<std::uint32_t> out;
    for (std::uint32_t i = 0; i < MBX_N_IF; ++i) {
        for (std::uint32_t s = sources_; s < MBX_N_PUB_SOURCES; ++s) {
            for (std::uint32_t r : {MBX_PUB_SRC_REG_SRC_SID_LO, MBX_PUB_SRC_REG_SRC_SID_HI}) {
                out.push_back(pub_src_reg(i, s, r));
            }
            for (std::uint32_t r : {MBX_FACE_SRC_REG_F_PT_OFFSET, MBX_FACE_SRC_REG_F_FMT_OUT_LO,
                                    MBX_FACE_SRC_REG_F_FMT_OUT_HI, MBX_FACE_SRC_REG_F_SRC_VALID}) {
                out.push_back(face_src_reg(i, s, r));
            }
        }
        for (std::uint32_t k = sinks_; k < MBX_N_PUB_SINKS; ++k) {
            for (std::uint32_t r : {MBX_PUB_SINK_REG_SID_LO, MBX_PUB_SINK_REG_SID_HI, MBX_PUB_SINK_REG_BINDING}) {
                out.push_back(pub_sink_reg(i, k, r));
            }
            for (std::uint32_t r : {MBX_FACE_SNK_REG_F_FMT_IN_LO, MBX_FACE_SNK_REG_F_FMT_IN_HI,
                                    MBX_FACE_SNK_REG_F_SNK_VALID}) {
                out.push_back(face_snk_reg(i, k, r));
            }
        }
        for (std::uint32_t e = bound_; e < MBX_N_BOUND; ++e) {
            for (std::uint32_t r : {MBX_BND_REG_BOUND_EID_LO, MBX_BND_REG_BOUND_EID_HI, MBX_BND_REG_BOUND_EN}) {
                out.push_back(bnd_reg(i, e, r));
            }
        }
    }
    return out;
}

template <class Bench, class Check>
std::vector<std::uint32_t> Suite<Bench, Check>::bound_words() {
    std::vector<std::uint32_t> out;
    for (std::uint32_t i = 0; i < MBX_N_IF; ++i) {
        for (std::uint32_t e = 0; e < bound_; ++e) {
            for (std::uint32_t r : {MBX_BND_REG_BOUND_EID_LO, MBX_BND_REG_BOUND_EID_HI, MBX_BND_REG_BOUND_EN}) {
                out.push_back(rd(bnd_reg(i, e, r)));
            }
        }
    }
    return out;
}

// N1 to N5: every entry the image has holds a value of its own; then each
// register of each missing one is written with ones and read right behind ID,
// which is never 0.
template <class Bench, class Check>
void Suite<Bench, Check>::check_missing_entries() {
    fill_pub(0x47u);
    fill_face(0x47u);
    for (std::uint32_t i = 0; i < MBX_N_IF; ++i) {
        for (std::uint32_t e = 0; e < bound_; ++e) {
            set_bound(i, e, 0x0A0B0C0D0E0F2000ull + 0x100u * i + e, true);
        }
    }
    const std::vector<std::uint32_t> pub = pub_words();
    const std::vector<std::uint32_t> face = face_regs_now();
    const std::vector<std::uint32_t> bound = bound_words();
    const std::vector<PubView> pub_ports = pub_views();
    const std::vector<FaceView> face_ports = face_views();
    const std::uint32_t refused = rd(MBX_REG_BUS_ERR);

    const std::vector<std::uint32_t> missing = missing_registers();
    ck_.dec("N1 each register of each entry the image has not is tried: 6 for a source, 6 for a sink, 3 for a talker",
            missing.size(),
            MBX_N_IF * (6u * (MBX_N_PUB_SOURCES - sources_) + 6u * (MBX_N_PUB_SINKS - sinks_) +
                        3u * (MBX_N_BOUND - bound_)));
    std::uint32_t zero = 0;
    for (const std::uint32_t off : missing) {
        wr(off, 0xFFFFFFFFu);
        const bool id_first = rd(MBX_REG_ID) != 0u;
        zero += id_first && rd(off) == 0u ? 1u : 0u;
    }
    ck_.dec("N2 each reads 0 after a write of ones", zero, missing.size());

    bool kept = pub_words() == pub && face_regs_now() == face && bound_words() == bound;
    const std::vector<PubView> pub_after = pub_views();
    const std::vector<FaceView> face_after = face_views();
    for (std::uint32_t i = 0; i < MBX_N_IF; ++i) {
        kept = kept && same_pub(pub_after[i], pub_ports[i]) && same_face(face_after[i], face_ports[i]);
    }
    ck_.that("N3 and none of these writes moved a register or a port of an entry the image has", kept);

    // a commit holds the settings: a write to one is refused, a write to no register is not
    for (std::uint32_t i = 0; i < MBX_N_IF; ++i) {
        wr(face_reg(i, MBX_FACE_REG_F_COMMIT), 1u << MBX_F_COMMIT_GO_LSB);
    }
    for (const std::uint32_t off : missing) {
        wr(off, 0xFFFFFFFFu);
    }
    const std::uint32_t after_missing = rd(MBX_REG_BUS_ERR);
    for (std::uint32_t i = 0; i < MBX_N_IF; ++i) {
        wr(face_src_reg(i, sources_ - 1u, MBX_FACE_SRC_REG_F_PT_OFFSET), 0u);
        wr(face_snk_reg(i, sinks_ - 1u, MBX_FACE_SNK_REG_F_FMT_IN_LO), 0u);
    }
    ck_.that("N4 while a commit waits a write to a missing entry is not refused, and one to the last source or the "
             "last sink the image has is",
             after_missing == refused && rd(MBX_REG_BUS_ERR) == after_missing + 2u * MBX_N_IF);

    // the bus carries whole words: a partial strobe is refused at every address
    const std::uint32_t before_partial = rd(MBX_REG_BUS_ERR);
    for (const std::uint32_t off : missing) {
        b_.write(off, 0xFFFFFFFFu, 0x7);
    }
    ck_.dec("N5 a write with a partial strobe to a missing entry is refused and counted, as at any address",
            rd(MBX_REG_BUS_ERR) - before_partial, missing.size());
}

}  // namespace mbx_tb

#endif  // MBX_SUITE_ENTRIES_HPP
