
// ---- reviewer probes (R978-1), appended to a DISPOSABLE copy of test_plat_phy.cpp only -----------------------
// IEEE 802.3 Table 40-3: bit 10.15 (MASTER-SLAVE configuration fault) latches high and clears when register 10
// is read. The poll's FAULT stage and THE READOUT's dump both read register 10 at the PHY's address.

// Probe A: a fault latched after a poll, then a dump before the next poll. Does the poll still see the fault?
TEST_F(PlatPhy, R978ProbeADumpBetweenPollsTakesTheLatchedFault) {
    peer.fault_latches = true;
    found();
    peer.link(false);
    peer.latched_down = true;
    next();
    next();
    ASSERT_EQ(phy.ms_faults, 0u);
    const std::uint16_t port = peer.regs[9] & 0x0400u;
    peer.regs[10] = 0x8000u;
    dump(*this);
    EXPECT_EQ(peer.regs[10] & 0x8000u, 0x8000u) << "R978-A the dump left the latched fault for the poll";
    next();
    next();
    EXPECT_EQ(phy.ms_faults, 1u) << "R978-A the poll counted the fault that latched before the dump";
    EXPECT_NE(peer.regs[9] & 0x0400u, port) << "R978-A and flipped the port type";
}

// Probe B: the poll reads the fault first (the usual order, 125 ms apart). Does THE REASON still say MSFAULT?
TEST_F(PlatPhy, R978ProbeBTheReasonAfterThePollReadTheFault) {
    peer.fault_latches = true;
    found();
    peer.link(false);
    peer.latched_down = true;
    next();
    next();
    peer.regs[1] = 0x0129u;   // negotiation complete, the link down (P27's MSFAULT case)
    peer.regs[10] = 0x8000u;
    next();
    ASSERT_EQ(phy.ms_faults, 1u) << "the poll read and counted the fault";
    dump(*this);
    EXPECT_STREQ(ctrl_plat_phy_reason(&phy), "MSFAULT") << "R978-B THE REASON names the fault the poll counted";
}

}  // namespace
