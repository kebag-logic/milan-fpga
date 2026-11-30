// R884-7 reviewer probe (disposable, appended to a scratch copy of test_port_loop.cpp; never part of the tree).
// Question: in a pass where the channel with a stated cost takes its due, is THE DRAIN's channel served in that pass?
// Setup: ADP is the stated channel (or not, as the control), ACMP is THE DRAIN's channel, the loop has a clock that
// does not advance, so no limit of time ends any take. `n_adp` ADP records and one ACMP record wait. The probe prints
// the order the first pass took records in and what a second pass added; it asserts nothing about the answer.
#ifdef CTRL_LOOP_ADMISSION
TEST_F(Loop, ProbeDrainAfterTheStatedChannelsDue) {
    drain(&loop_);
    ASSERT_TRUE(ctrl_loop_set_step(&loop_, probe_step, nullptr, probe_clock, nullptr));
    ASSERT_TRUE(ctrl_loop_bind_rx(&loop_, MBX_CH_ACMP, probe_rx_acmp, nullptr));
    model.filter_en |= 1u << MBX_CH_ACMP;
    drain(&loop_);
    std::uint8_t f[82];
    build_frame(f, sizeof f, 0x22F0, 0xFA, 2);
    std::uint8_t a[82];
    build_frame(a, sizeof a, 0x22F0, 0xFC, 2);
    std::memset(a + 16, 0, sizeof a - 16u);
    loop_.drain_ch = MBX_CH_ACMP + 1u;
    probe.now_step = 0u;
    for (std::uint32_t cost : {0u, 400u}) {
        for (unsigned n_adp : {1u, 2u, 3u}) {
            ctrl_loop_set_rx_cost(&loop_, MBX_CH_ADP, cost);
            mbx_model_advance_ms(&model, MBX_CH_ADP_RATE_REFILL_MS * MBX_CH_ADP_RATE_BURST);
            drain(&loop_);
            for (unsigned k = 0; k < n_adp; ++k) {
                ASSERT_TRUE(mbx_model_rx(&model, f, sizeof f, 0));
            }
            unsigned message = 0;
            while (message < 16u && !mbx_model_rx(&model, a, sizeof a, 0)) {
                a[15] = static_cast<std::uint8_t>(++message);
            }
            ASSERT_LT(message, 16u);
            probe.took.clear();
            const std::uint32_t ticks = loop_.stats.ticks;
            static_cast<void>(ctrl_loop_service(&loop_));
            const std::string first = probe.took;
            const bool ticked = loop_.stats.ticks != ticks;
            static_cast<void>(ctrl_loop_service(&loop_));
            std::printf("PROBE cost=%u adp_records=%u tick_pass=%d first_pass_took=\"%s\" after_second_pass=\"%s\" "
                        "tier1_done_after_first=%s\n", cost, n_adp, ticked, first.c_str(), probe.took.c_str(),
                        first.find('C') != std::string::npos ? "yes" : "no");
            drain(&loop_);
        }
    }
    loop_.drain_ch = 0u;
    ctrl_loop_set_rx_cost(&loop_, MBX_CH_ADP, 0u);
    drain(&loop_);
}
#endif
