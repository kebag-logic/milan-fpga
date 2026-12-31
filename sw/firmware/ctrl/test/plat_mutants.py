# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""plat_mutants.py - the split platform's planted defects (#665), in the control campaign's table.

ctrl_mutants.py plants each into a copy of sw/firmware/ctrl and requires the
named GoogleTest test of the named arm to fail on the check's own words
(ctrl_mutants.campaign). The arms are plat_arms.py's: `plat` (the CSR window,
the console, the MMIO platform), `platboot1` and `platboot2` (the boot at one
and two interfaces). The CSR initialisation's trace against milan_baremetal.c
carries its own three plants (plat_trace.py).

The table holds the platform's named controls: a CSR write skipped, reordered
or wrong, caught by the write list; a console that blocks past #397's tick
rule (input or output past its per-pass slice, a write into a full FIFO, a
command run without room), caught by the pass bound; a console that reads past
a command's terminator, caught by AddressSanitizer in the test that sent the
line; the boot's order of Milan v1.2 5.6.1, caught by the step order, the
saved state's place among the steps by the flash's accesses in that order;
and the saved state's write-back, caught by a bind after ready reaching the
flash.
"""
from __future__ import annotations

import saved_state_mutants

#: The test files whose every test a defect here must name.
SOURCES = ("test_plat.cpp", "test_plat_mmio.cpp", "test_plat_boot.cpp", "test_plat_phy.cpp")
CSR = "plat/ctrl_plat_csr.c"
CONSOLE = "plat/ctrl_plat_console.c"
UART_PORT = "plat/litex_vexii/ctrl_plat_uart_port.h"
PLAT = "plat/ctrl_plat.c"
FACE = "aecp/aecp_face.c"
#: GET_AS_PATH's count read, as aecp_face.c holds it (#897).
AS_PATH_COUNT = "if (!gsi(f, interface, 2u, AVB_INTERFACE, index, 0u, 0u, 0u, &n) || n > capacity) {"
PHY = "plat/ctrl_plat_phy.c"
#: THE STEP's client, a call owing no centisecond step (#665's ruling of 2026-11-17): its test and its frame.
YIELD = "\tif (!nvm_store_owed() && owes(ctx)) {\n"
FRAME = "\t\treturn ctrl_plat_phy_step(ctx, (int32_t)(deadline - nvm_store_clock(NULL)));\n"
C2 = "Plat.C2PolicyIsConfigureFabricsFifteenWritesInOrder"
K4 = "Plat.K4EachPassIsBounded"


#: The reorder plant's two writes, as ctrl_plat_csr.c holds them and swapped.
EID = ("\twr(csr, CTRL_PLAT_CSR_ADP_EID_LO, p->entity_id_lo);\n",
       "\twr(csr, CTRL_PLAT_CSR_ADP_EID_HI, p->entity_id_hi);\n")
#: Steps 6-7 and the open, as ctrl_plat.c holds them: the saved state's boot, its service's binding, the mailbox.
SAVED = "\tnvm_store_boot(env->flash, &p->binding.port);\n"
TICK = "\t(void)ctrl_loop_add_tick(&p->app.loop, nvm_store_tick);\n"
STEP = "\t(void)ctrl_loop_set_step(&p->app.loop, ctrl_plat_phy_store_step, &p->phy, nvm_store_clock, NULL);\n"
SERVICE = TICK + STEP
OPEN = ("\tif (!ctrl_app_open_held(&p->app, &p->config)) {\n"
        "\t\treturn reach(p, CTRL_PLAT_MAILBOX, \"Milan split: mailbox contract mismatch; entity disabled\\r\\n\");\n"
        "\t}\n")


def mutants(mutant: type) -> tuple:
    """The table, built with the campaign's Mutant (ctrl_mutant.py)."""
    return (csr_mutants(mutant) + console_mutants(mutant) + boot_mutants(mutant) + phy_mutants(mutant)
            + window_mutants(mutant))


def csr_mutants(mutant: type) -> tuple:
    """The CSR window's: a CSR write skipped, reordered or wrong, the identity and the time of day."""
    m = mutant
    return (
        # the CSR initialisation: skipped, reordered, wrong
        m("plat-policy-write-skipped", CSR, "\twr(csr, CTRL_PLAT_CSR_LWSRP_VID, p->sr_vid);\n", "",
          "plat", C2, "C2 configure_fabric's writes, in its order, from the policy"),
        m("plat-policy-writes-reordered", CSR, EID[0] + EID[1], EID[1] + EID[0],
          "plat", C2, "C2 configure_fabric's writes, in its order, from the policy"),
        m("plat-policy-word-wrong", CSR, "p->lwsrp_ctrl_reset | CTRL_PLAT_LWSRP_LIVE", "p->lwsrp_ctrl_reset | 0x2u",
          "plat", C2, "C2 configure_fabric's writes, in its order, from the policy"),
        m("plat-policy-advertiser-left-on", CSR, "rd(csr, CTRL_PLAT_CSR_ADP_CTRL) & ~1u",
          "rd(csr, CTRL_PLAT_CSR_ADP_CTRL) | 1u", "plat", C2, "C2 no fabric advertiser beside the core"),
        m("plat-identity-unchecked", CSR, "return id == CTRL_PLAT_MILAN_ID;", "return id != 0u;",
          "plat", "Plat.C1IdentityIsMilnAndReadsVersion", "C1 any other ID is refused",
          also=(("platboot1", "Boot.B2ForeignWindowStopsAtIdentity", "B2 a foreign window stops the boot"),)),
        m("plat-status-pair-high-first", CSR,
          "\ts->gm_lo = rd(csr, CTRL_PLAT_CSR_GM_LO);\n\ts->gm_hi = rd(csr, CTRL_PLAT_CSR_GM_HI);\n",
          "\ts->gm_hi = rd(csr, CTRL_PLAT_CSR_GM_HI);\n\ts->gm_lo = rd(csr, CTRL_PLAT_CSR_GM_LO);\n",
          "plat", "Plat.C3StatusIsReadInMilanStatusOrder", "C3 each pair low then high"),
        m("plat-tod-no-snapshot", CSR, "\twr(csr, CTRL_PLAT_CSR_PTP_CMD, CTRL_PLAT_PTP_SNAPSHOT);\n", "",
          "plat", "Plat.C4TimeOfDayIsSnapshotThenAgreeingHighWords", "C4 the snapshot strobe comes first"),
        m("plat-tod-torn-accepted", CSR, "if (rd(csr, CTRL_PLAT_CSR_TOD_RD_HI) == hi) {",
          "if (rd(csr, CTRL_PLAT_CSR_TOD_RD_HI) == hi || true) {",
          "plat", "Plat.C4TimeOfDayIsSnapshotThenAgreeingHighWords", "C4 the agreeing high word"),
    )


def console_mutants(mutant: type) -> tuple:
    """The console's: its lines, its numbers, and a duty that holds the pass past #397's tick rule."""
    m = mutant
    return (
        # the console's lines
        m("plat-status-aem-inverted", CONSOLE, "c->aem_loaded ? \" AEM=loaded\\r\\n\" : \" AEM=disabled\\r\\n\"",
          "c->aem_loaded ? \" AEM=disabled\\r\\n\" : \" AEM=loaded\\r\\n\"",
          "plat", "Plat.K1MilanStatusAnswersTheGradersLines", "K1 milan_status's lines, field for field"),
        m("plat-tx-refusals-unreported", CONSOLE, "\tif (refused != 0u) {\n", "\tif (false) {\n",
          "plat", "Plat.K1MilanStatusAnswersTheGradersLines",
          "K1 the frames the mailbox driver refused are its last line"),
        m("plat-tod-torn-printed", CONSOLE, "\t\tctrl_plat_console_puts(c, \"TAI_NS=none\\r\\n\");\n",
          "\t\tctrl_plat_console_puts(c, \"TAI_NS=0x0000000000000000\\r\\n\");\n",
          "plat", "Plat.K2MilanGettimeAnswersTaiNs", "K2 a torn read prints no number"),
        m("plat-prefix-is-a-command", CONSOLE, "return n == c->len && command[n] == '\\0';", "return n == c->len;",
          "plat", "Plat.K3LinesEndOnceAndOthersAreRefused", "K3 a prefix is no command"),
        m("plat-overflow-kept", CONSOLE, "\t\tc->discarding = true;\n\t\tc->len = 0;\n", "\t\tc->len = 0;\n",
          "plat", "Plat.K3LinesEndOnceAndOthersAreRefused", "K3 an overflowed line is dropped whole"),
        # a NUL where a command's name ends, compared past the command's terminator: AddressSanitizer's report
        # aborts the run, and the harness names the test the line was sent in
        m("plat-command-read-past-its-end", CONSOLE,
          "while (n < c->len && command[n] != '\\0' && command[n] == c->line[n]) {",
          "while (n < c->len && command[n] == c->line[n]) {",
          "plat", "Plat.K3LinesEndOnceAndOthersAreRefused", "crashed on signal 6"),
        m("plat-dec-leading-zeros", CONSOLE, "if (digit != '0' || !leading || tens[k] == 1u) {",
          "if (digit != '0' || leading || tens[k] == 1u) {",
          "plat", "Plat.K6NumbersAtTheirEdges", "K6 no leading zeros"),
        m("plat-hex-seven-digits", CONSOLE, "for (int shift = 28; shift >= 0; shift -= 4) {",
          "for (int shift = 24; shift >= 0; shift -= 4) {",
          "plat", "Plat.K6NumbersAtTheirEdges", "K6 eight lower-case digits"),
        m("plat-ring-drop-uncounted", CONSOLE, "\t\t++c->dropped;\n", "",
          "plat", "Plat.K5TextPastTheRingIsDroppedAndCounted", "K5 the ring holds TX_BYTES and drops the rest"),
        # the console's bound: a duty that holds the pass past #397's tick rule
        m("plat-tx-unbounded", CONSOLE, "for (unsigned n = 0; n < CTRL_PLAT_TX_PER_PASS && c->head != c->tail; ++n) {",
          "for (unsigned n = 0; n < CTRL_PLAT_TX_BYTES && c->head != c->tail; ++n) {", "plat", K4,
          "K4 at most TX_PER_PASS bytes out"),
        m("plat-rx-unbounded", CONSOLE, "while (taken < CTRL_PLAT_RX_PER_PASS && !c->waiting) {",
          "while (!c->waiting) {", "plat", K4, "K4 at most RX_PER_PASS bytes in"),
        # the soft-core back end's sink port (hal/ctrl_plat_uart.h), which the console's pass gives each byte to
        m("plat-tx-into-full-fifo", UART_PORT, "\treturn ctrl_plat_io_read32(uart->txfull) != 0u;\n",
          "\t(void)ctrl_plat_io_read32(uart->txfull);\n\treturn false;\n", "plat", K4, "K4 never into a full FIFO"),
        m("plat-command-without-room", CONSOLE, "if (c->waiting && room(c) >= CTRL_PLAT_RESPONSE_MAX) {",
          "if (c->waiting) {", "plat", K4, "K4 a command runs only with room for the longest response"),
        m("plat-input-while-waiting", CONSOLE, "while (taken < CTRL_PLAT_RX_PER_PASS && !c->waiting) {",
          "while (taken < CTRL_PLAT_RX_PER_PASS) {", "plat", K4, "K4 no input is taken while a line waits"),
        m("plat-slice-not-owed", CONSOLE,
          "return c->waiting || taken == CTRL_PLAT_RX_PER_PASS || c->head != c->tail;",
          "return c->waiting || c->head != c->tail;", "plat", K4, "K4 a full slice of input is owed another pass"),
        # the MMIO platform
        m("plat-mmio-read-neighbour", "plat/litex_vexii/ctrl_plat_mmio.c", "return *(volatile uint32_t *)address;",
          "return *((volatile uint32_t *)address + 1);",
          "plat", "PlatMmio.I1ReadIsTheWordAtTheAddress", "I1 a read returns the word at the address"),
        m("plat-mmio-write-neighbour", "plat/litex_vexii/ctrl_plat_mmio.c", "*(volatile uint32_t *)address = value;",
          "*((volatile uint32_t *)address + 1) = value;",
          "plat", "PlatMmio.I2WriteIsTheWordAtTheAddressAlone", "I2 a write lands in the word at the address"),
    )


def boot_mutants(mutant: type) -> tuple:
    """The boot's: its order (Milan v1.2 5.6.1), each stage's refusal, and the platform's ports."""
    m = mutant
    return (
        # the boot's order (Milan v1.2 5.6.1, ARCHITECTURE_HW_SW_SPLIT.md section 2)
        m("plat-adp-before-aecp", PLAT,
          "\tif (!ctrl_app_open_aecp(&p->bridge)) {",
          "\tctrl_app_release_adp(&p->app);\n\tif (!ctrl_app_open_aecp(&p->bridge)) {",
          "platboot1", "Boot.B1ReachesReadyInStepOrder", "B1 ADP's first timer after the face commit",
          also=(("platboot1", "Boot.B6UnacknowledgedFaceStopsAtAecp", "B6 ADP never starts"),)),
        m("plat-adp-not-held", PLAT, "\tif (!ctrl_app_open_held(&p->app, &p->config)) {",
          "\tif (!ctrl_app_open(&p->app, &p->config)) {",
          "platboot1", "Boot.B1ReachesReadyInStepOrder", "B1 ADP's first timer after the face commit"),
        m("app-adp-hold-ignored", "app/ctrl_app.c", "\tadp_mbx_set_enable(&app->adp, !app->adp_held);\n",
          "\tadp_mbx_set_enable(&app->adp, true);\n",
          "platboot1", "Boot.B1ReachesReadyInStepOrder", "B1 ADP's first timer after the face commit",
          also=(("platboot1", "Boot.B6UnacknowledgedFaceStopsAtAecp", "B6 ADP never starts"),)),
        m("plat-no-one-maap-owner", PLAT, "\t\tallocation(p, i, 0, 0, false);\n", "",
          "platboot1", "Boot.B1ReachesReadyInStepOrder", "B1 the mailbox only after the policy and the one MAAP owner",
          also=(("platboot1", "Boot.B3RefusedImageStopsAtImage", "B3 after the policy and the one MAAP owner"),)),
        m("plat-maap-port-unrefused", PLAT, "maap_csr_init(&p->maap_csr, port, env->aaf_outputs,",
          "maap_csr_init(&p->maap_csr, port, env->aaf_outputs > 8u ? 8u : env->aaf_outputs,",
          "platboot1", "Boot.B4RefusedStreamCountStopsAfterThePolicy", "B4 MAAP's port refuses nine AAF outputs"),
        m("plat-image-unchecked", PLAT, "\tif (!p->console.aem_loaded) {", "\tif (!p->console.aem_loaded && false) {",
          "platboot1", "Boot.B3RefusedImageStopsAtImage", "B3 a refused image stops the boot"),
        m("plat-mailbox-unchecked", PLAT, "\tif (!ctrl_app_open_held(&p->app, &p->config)) {",
          "\tif (!ctrl_app_open_held(&p->app, &p->config) && false) {",
          "platboot1", "Boot.B5OtherContractStopsAtMailbox", "B5 another contract stops the boot"),
        m("plat-aecp-unchecked", PLAT, "\tif (!ctrl_app_open_aecp(&p->bridge)) {",
          "\tif (!ctrl_app_open_aecp(&p->bridge) && false) {",
          "platboot1", "Boot.B6UnacknowledgedFaceStopsAtAecp", "B6 no acknowledgement, no AECP"),
        # steps 6-7: the saved state before the mailbox opens, and its write-back bound to the loop
        m("plat-saved-state-after-mailbox-open", PLAT, SAVED + SERVICE + OPEN, SERVICE + OPEN + SAVED,
          "platboot1", "Boot.B1ReachesReadyInStepOrder",
          "B1 the saved state is read before the mailbox's first access"),
        m("plat-store-tick-unbound", PLAT, TICK, "",
          "platboot1", "Boot.B10ABindAfterReadyIsWrittenBackThroughTheLoop",
          "B10 the bind is written back by the store's service on the loop's tick"),
        m("plat-store-step-unbound", PLAT, STEP, "",
          "platboot1", "Boot.B10ABindAfterReadyIsWrittenBackThroughTheLoop",
          "B10 the bind is written back by the store's service on the loop's tick"),
        m("plat-loop-before-ready", PLAT, "\tif (ctrl_plat.stage != CTRL_PLAT_READY) {",
          "\tif (ctrl_plat.stage < CTRL_PLAT_MAILBOX) {",
          "platboot1", "Boot.B7OnlyAReadyBootServicesTheLoop", "B7 and never services the loop"),
        # the platform's ports
        m("plat-source-past-count", PLAT, "out->dest_mac_valid = a->valid && n < a->count;",
          "out->dest_mac_valid = a->valid;",
          "platboot1", "Boot.B8PlatformPortsAnswerAsDocumented", "B8 a source past the reported count"),
        m("plat-source-address", PLAT, "stream_id(p, n), a->base + n,", "stream_id(p, n), a->base,",
          "platboot1", "Boot.B8PlatformPortsAnswerAsDocumented", "B8 source n holds base + n"),
        m("plat-window-interface-ignored", PLAT, "\tif (interface == 0u) {\n\t\tctrl_plat_io_write32(",
          "\tif (interface < 2u) {\n\t\tctrl_plat_io_write32(",
          "platboot2", "Boot.B8PlatformPortsAnswerAsDocumented", "B8 and nothing reaches interface 0's"),
        m("plat-licence-sticky", PLAT, ": p->licences[interface] & ~(1u << n);", ": p->licences[interface];",
          "platboot1", "Boot.B8PlatformPortsAnswerAsDocumented", "B8 a revocation clears it"),
        m("plat-source-vid", PLAT, "\t\t\tv->vlan_id = (uint16_t)p->env->policy->sr_vid;\n", "",
          "platboot1", "Boot.B9SrpSourcesCarryTheGeneratedStreams", "B9 on the SR class VID"),
        # GET_AS_PATH is the datapath's sequence through the face (#897): the old stub's unavailable answer restored
        m("plat-as-path-unavailable", FACE, AS_PATH_COUNT, AS_PATH_COUNT.replace("if (!gsi(", "if (f != NULL || !gsi("),
          "platboot1", "Boot.B24GetAsPathAnswersTheDatapathsSequence", "B24 GET_AS_PATH answers SUCCESS",
          also=(("platboot2", "Boot.B24GetAsPathAnswersTheDatapathsSequence", "B24 GET_AS_PATH answers SUCCESS"),)),
    ) + saved_state_mutants.MUTANTS + reboot_mutants(mutant)


#: The REBOOT's sequence in ctrl_plat.c (#871): its receive gate, the loop's stop, ADP's SHUTDOWN once every
#: other ring has drained, the drained ADP ring and the port's write.
TAKEN = "\town->fn(own->ctx, f);\n"
GATE = "\treturn !aecp_reboot_accepted(&ctrl_plat.aecp.core) && (own->ready == NULL || own->ready(own->ctx));\n"
DUE = "\t} else if (aecp_reboot_due(&ctrl_plat.aecp.core)) {\n"
DEPART = "\t} else if (ctrl_plat.reboot != 0u) {\n\t\tdepart(&ctrl_plat);\n"
OTHERS = "\t\t\tif (ch != MBX_CH_ADP && !drained(ch)) {\n"
SHUTDOWN = "\t\tadp_mbx_set_enable(&p->app.adp, false);\n"
OWED = "\t\t\towed = owed || p->app.adp.ifs[i].adp.departing_owed != 0u;\n"
DRAINED = "\t\tif (owed || !drained(MBX_CH_ADP)) {\n"
FIRE = "\t\tctrl_plat_io_write32(p->env->reboot, 1u);\n"


def reboot_mutants(mutant: type) -> tuple:
    """The REBOOT's (IEEE 1722.1-2021 7.4.43): the reset before the response or the DEPARTING, frames taken after
    the SUCCESS or sent after the DEPARTING (REQ-FWX-001), the request ignored, a REBOOT with no port, and a loop
    stopped at the reset, which tears the journal write in progress."""
    m = mutant
    return (
        m("plat-reboot-before-the-response", PLAT, TAKEN,
          TAKEN + "\tif (aecp_reboot_accepted(&ctrl_plat.aecp.core)) {\n"
                  "\t\tctrl_plat_io_write32(ctrl_plat.env->reboot, 1u);\n\t}\n",
          "platboot1", "Boot.B12TheResetWaitsForTheResponseToLeave",
          "B12 no reset while the mailbox holds the response"),
        m("plat-reboot-ignored", PLAT, FIRE, "",
          "platboot1", "Boot.B11ARebootIsAnsweredNotifiedDepartsAndThenResets", "B11 the reset port is written once",
          also=(("platboot1", "Boot.B15TheResetRestoresTheSavedStateAndAdvertisesAgain",
                 "B15 the REBOOT fires the reset port"),
                ("platboot1", "Boot.B16ARebootDuringTheJournalWriteKeepsTheChange",
                 "B16 the REBOOT fires the reset port"))),
        m("plat-reboot-without-departing", PLAT, SHUTDOWN, "",
          "platboot1", "Boot.B11ARebootIsAnsweredNotifiedDepartsAndThenResets",
          "B11 every interface sends ENTITY_DEPARTING"),
        m("plat-reboot-departing-owed-ignored", PLAT, OWED, "\t\t\towed = owed || false;\n",
          "platboot1", "Boot.B18ADepartingTheRingRefusedHoldsTheReset",
          "B18 ENTITY_DEPARTING leaves before the reset"),
        m("plat-reboot-before-departing-left", PLAT, DRAINED, "\t\tif (owed) {\n",
          "platboot1", "Boot.B12TheResetWaitsForTheResponseToLeave",
          "B12 no reset while the mailbox holds ENTITY_DEPARTING"),
        m("plat-reboot-without-a-port", PLAT, "p->aecp_config.reboot = p->env->reboot != 0u;",
          "p->aecp_config.reboot = true;",
          "platboot1", "Boot.B14WithoutAResetPortRebootIsNotImplemented",
          "B14 without a reset port REBOOT is NOT_IMPLEMENTED"),
        m("plat-reboot-under-another-lock", "aecp/aecp_commands.c",
          "\tif (aecp_foreign_lock(a)) {\n\t\treturn AECP_ENTITY_LOCKED;\n\t}\n\ta->notify = true;\n",
          "\ta->notify = true;\n",
          "platboot1", "Boot.B13RefusalsLeaveTheEntityInService",
          "B13 ENTITY_LOCKED under another controller's lock"),
        m("plat-reboot-stops-the-store", PLAT,
          "\t(void)nvm_store_step(NULL, nvm_store_clock(NULL) + 2u * NVM_STEP_US);\n", "",
          "platboot1", "Boot.B16ARebootDuringTheJournalWriteKeepsTheChange",
          "B16 the change made before the REBOOT is kept"),
        m("plat-reboot-hides-the-drain", PLAT, "\taecp_face_status(&p->face, restore, nvm, dirty);\n", "",
          "platboot1", "Boot.B16ARebootDuringTheJournalWriteKeepsTheChange",
          "B16 the drain ends because the write completed, not at its deadline"),
        m("plat-reboot-serves-the-loop-after-the-port", PLAT, DEPART,
          DEPART + "\t\tif (ctrl_plat.reboot == 3u) {\n\t\t\tctrl_loop_step(&ctrl_plat.app.loop);\n\t\t}\n",
          "platboot1", "Boot.B17NothingIsTakenOrSentOnceTheResetPortFired",
          "B17 nothing is sent once the reset port fired"),
        # REQ-FWX-001, the processor's parity in the window from the SUCCESS to the port
        m("plat-reboot-takes-frames-after-the-success", PLAT, GATE,
          "\treturn own->ready == NULL || own->ready(own->ctx);\n",
          "platboot1", B19, "B19 no ADP frame is taken after the REBOOT's SUCCESS",
          also=tuple(("platboot1", B19, f"B19 no {n} frame is taken after the REBOOT's SUCCESS")
                     for n in ("ACMP", "MAAP", "SRP")) +
          (("platboot1", B19, "B19 a BIND_RX after the REBOOT's SUCCESS is not applied"),)),
        # The loop serviced after the DEPARTING, caught on NoOtherChannelTransmitsAfterTheDeparting's ACMP, MAAP and
        # SRP words. NoOtherChannelTransmitsAfterTheDeparting's AECP check has no defect of its own, because AECP starts
        # no frame after its SUCCESS; each of its three layers carries one: this one (the loop's stop),
        # plat-reboot-takes-aecp-frames-after-the-success (the receive gate, on
        # NoFrameOfAnyChannelIsTakenFromTheSuccess's and TheGateHoldsWhileTheResponseCannotBeHandedOver's AECP words)
        # and reboot-serves-after-its-success, reboot-probes-after-its-success and reboot-retries-after-its-success in
        # aecp_reboot_mutants.py (AECP's own silence)
        m("plat-reboot-transmits-after-the-departing", PLAT, DEPART,
          DEPART + "\t\tif (ctrl_plat.reboot != 3u) {\n\t\t\tctrl_loop_step(&ctrl_plat.app.loop);\n\t\t}\n",
          "platboot1", B20, "B20 no other channel starts a transmission after ENTITY_DEPARTING",
          also=tuple(("platboot1", B20, f"B20 no {n} transmission starts after ENTITY_DEPARTING")
                     for n in ("ACMP", "MAAP", "SRP"))),
        m("plat-reboot-departs-before-the-rings-drain", PLAT, OTHERS,
          "\t\t\tif (ch != MBX_CH_ADP && !drained(ch) && false) {\n",
          "platboot1", B21, "B21 no ENTITY_DEPARTING while the ACMP ring holds a frame",
          also=tuple(("platboot1", B21, f"B21 no ENTITY_DEPARTING while the {n} ring holds a frame")
                     for n in ("MAAP", "SRP"))),
        # the gate from the SUCCESS itself, not from the handover of its frames
        m("plat-reboot-accepted-at-the-handover", "aecp/aecp.c", ACCEPTED, "\treturn a->reboot >= 2u;\n",
          "platboot1", B22, "B22 no MAAP frame queued with the REBOOT is taken",
          also=(("platboot1", B22, "B22 no SRP frame queued with the REBOOT is taken"),) +
          tuple(("platboot1", B23, f"B23 no {n} frame is taken while the REBOOT's SUCCESS waits to be handed over")
                for n in ("ADP", "ACMP", "MAAP", "SRP"))),
    ) + channel_gate_mutants(mutant) + channel_wait_mutants(mutant)


#: The REBOOT's tests that name a channel in their words
B19 = "Boot.B19NoFrameOfAnyChannelIsTakenFromTheSuccess"
B20 = "Boot.B20NoOtherChannelTransmitsAfterTheDeparting"
B21 = "Boot.B21TheDepartingWaitsForEveryOtherRing"
B22 = "Boot.B22TheGateHoldsInThePassThatTakesTheReboot"
B23 = "Boot.B23TheGateHoldsWhileTheResponseCannotBeHandedOver"
#: AECP's acceptance of a REBOOT, which the gate reads (aecp/aecp.c)
ACCEPTED = "\treturn a->reboot != 0u;\n"
#: Each channel by its contract constant and the name its tests' words carry
CHANNELS = (("MBX_CH_ADP", "ADP"), ("MBX_CH_ACMP", "ACMP"), ("MBX_CH_AECP", "AECP"), ("MBX_CH_MAAP", "MAAP"),
            ("MBX_CH_SRP", "SRP"))


def channel_gate_mutants(mutant: type) -> tuple:
    """The receive gate open on one channel only. AECP's own ready refuses a command from the SUCCESS too
    (aecp.c), so AECP's defect opens both: its channel is taken whatever either says."""
    out = []
    for const, name in CHANNELS:
        if name == "AECP":
            new = ("\treturn own == &ctrl_plat.rx[MBX_CH_AECP] || (!aecp_reboot_accepted(&ctrl_plat.aecp.core) && "
                   "(own->ready == NULL || own->ready(own->ctx)));\n")
        else:
            new = (f"\treturn (own == &ctrl_plat.rx[{const}] || !aecp_reboot_accepted(&ctrl_plat.aecp.core)) && "
                   "(own->ready == NULL || own->ready(own->ctx));\n")
        out.append(mutant(f"plat-reboot-takes-{name.lower()}-frames-after-the-success", PLAT, GATE, new,
                          "platboot1", B19, f"B19 no {name} frame is taken after the REBOOT's SUCCESS",
                          also=(("platboot1", B23,
                                 f"B23 no {name} frame is taken while the REBOOT's SUCCESS waits to be handed over"),)))
    return tuple(out)


def channel_wait_mutants(mutant: type) -> tuple:
    """The DEPARTING's wait skipping one ring. AECP's ring holds only the REBOOT's own frames once the loop has
    stopped, which aecp_reboot_due waits for, so skipping it alone changes nothing and it has no defect here."""
    return tuple(mutant(f"plat-reboot-departs-past-the-{name.lower()}-ring", PLAT, OTHERS,
                        f"\t\t\tif (ch != MBX_CH_ADP && ch != {const} && !drained(ch)) {{\n",
                        "platboot1", B21, f"B21 no ENTITY_DEPARTING while the {name} ring holds a frame")
                 for const, name in CHANNELS if name not in ("ADP", "AECP"))


#: The latched loss's publication and the second BMSR read, as ctrl_plat_phy.c's take() holds them (#919).
LATCHED = "\t\t\t\tpublish(phy, 0u);\n"
CURRENT = "\t\t\tif ((phy->published & CTRL_PLAT_PHY_LINK_UP) == 0u) {\n\t\t\t\tbreak;\n\t\t\t}\n"
#: The sample before MDC's rise, as ctrl_plat_phy.c's bit() holds it, and the release's late-sample defect.
SAMPLE = ("\tconst uint32_t in = ctrl_plat_io_read32(phy->bus.mdio_r) & 1u;\n"
          "\tctrl_plat_io_write32(phy->bus.mdio_w, pins | CTRL_PLAT_PHY_MDC);\n\tspin(phy->spin);\n")
LATE = ("\tctrl_plat_io_write32(phy->bus.mdio_w, pins | CTRL_PLAT_PHY_MDC);\n\tspin(phy->spin);\n"
        "\tconst uint32_t in = ctrl_plat_io_read32(phy->bus.mdio_r) & 1u;\n")
ARM = "\tctrl_plat_phy_arm(&p->phy, &env->phy, env->flash->now_us, env->flash->ctx);\n"
IDENTITY = "\tif (!ctrl_plat_csr_identity(env->csr, &p->version)) {\n"
L2 = "L2 a loss that recovered between two polls moves LINK_DOWN and LINK_UP by one each"
P3 = "P3 a loss that recovered between two polls publishes link down, then link up"


#: The map generator's PHY rows (#919), as ctrl_plat_gen.py holds them.
GEN = "plat/ctrl_plat_gen.py"
PARTIAL = "    if any(phy) and not all(phy):\n"


def phy_mutants(mutant: type) -> tuple:
    """The PHY poll's (#919): the four the issue names (no poll, the loss not latched, an edge not counted, the
    cease not ended on link-up), each reproducing the bench's symptom, then the poll's own rules."""
    m = mutant
    return (
        # no poll: the PHY never armed, so milan_mac_link_status keeps its reset value
        m("plat-phy-never-armed", PLAT, ARM, "", "platboot1", "Phy.L1ReadyLoopPublishesTheLink",
          "L1 the ready loop publishes the PHY's link"),
        # the loss BMSR latched between two polls never published
        m("plat-phy-loss-not-latched", PHY, LATCHED, "\t\t\t\tphy->published = 0u;\n", "platboot1",
          "PlatPhy.P3LatchedLossPublishesBothEdges", P3, also=(("platboot1", "Phy.L2EveryEdgeIsCounted", L2),)),
        # an edge not counted: the whole poll in one call, so the loss's word and the current state's land in
        # the same turn and the datapath's synchronised level never sees the loss
        m("plat-phy-edge-not-counted", PHY, "\t\t\ttake(phy);\n\t\t}\n\t}\n",
          "\t\t\tdo {\n\t\t\t\ttake(phy);\n\t\t\t} while (phy->stage != CTRL_PLAT_PHY_IDLE);\n\t\t}\n\t}\n",
          "platboot1", "Phy.L2EveryEdgeIsCounted", L2,
          also=(("platboot1", "PlatPhy.P7OneFrameACallWithItsRoom", "P7 one frame a call"),)),
        # the cease not ended on link-up: the second BMSR read dropped, so the poll after the link's return
        # resolves the latched loss and publishes it down, a period late for the gPTP plane's toggle
        m("plat-phy-cease-not-ended", PHY, CURRENT, "", "platboot1", "Phy.L4ReturnEndsTheCeaseWithinAPoll",
          "L4 the first poll after the link's return publishes it up",
          also=(("platboot1", "PlatPhy.P3LatchedLossPublishesBothEdges", P3),)),
        # the counter change of a link edge dropped before AECP: no notification
        m("plat-link-counter-change-dropped", "app/ctrl_app_aecp.c",
          "\t\tctrl_app_aecp_changed(c, e->desc_type, e->desc_index, 8u);\n", "\t\t(void)c;\n", "platboot1",
          "Phy.L3EachEdgeNotifiesTheCounters", "L3 each link edge sends one unsolicited GET_COUNTERS"),
        # the bus map: the rows' addresses dropped, some rows accepted, none refused
        m("plat-map-phy-rows-ignored", GEN, "if all(phy) else 0:08X}u", "if False else 0:08X}u", "platmap",
          "PlatMap.M1AllThreeRowsGiveTheirAddresses", "M1 the PHY's three rows give their addresses"),
        m("plat-map-partial-accepted", GEN, PARTIAL, "    if False:\n", "platmap", "PlatMap.M3SomeRowsAreRefused",
          "M3 some but not all of the PHY's rows are refused"),
        m("plat-map-absent-refused", GEN, PARTIAL, "    if not all(phy):\n", "platmap", "PlatMap.M2NoRowsGiveZero",
          "M2 a SoC with no MDIO gives 0 for each"),
        # THE SPEEDS' chain (#1032): the generator's spelling of the SoC's constant drifted, and the image's bus
        # never handed the map's flag, each leaving 100BASE-TX unadvertised on the AX7101
        m("plat-map-mac100-misnamed", GEN, 'MAC_100 = "milan_mac_100m"', 'MAC_100 = "milan_mac_100x"', "platmap",
          "PlatMap.M4TheSocsSpeedConstantTurnsOn100", "M4 the SoC's speed constant turns CTRL_PLAT_MAC_100 on"),
        m("plat-main-mac100-dropped", "plat/litex_vexii/ctrl_plat_main.c", "CTRL_PLAT_LINK_STATUS, CTRL_PLAT_MAC_100}",
          "CTRL_PLAT_LINK_STATUS, 0u}", "platmap", "PlatMap.M6TheImageHandsTheBootTheMapsPhyBus",
          "M6 the image hands the boot the map's PHY bus"),
        # the guard and the paths
        # the poll armed before the identity check: a foreign window's pins bit-banged
        m("plat-phy-unguarded", PLAT, IDENTITY, ARM + IDENTITY, "platboot1", "Phy.B11ArmedPastTheIdentityCheck",
          "B11 a foreign window's MDIO pins are never touched"),
        m("plat-phy-refused-stage-unpolled", PLAT,
          "\t\t(void)ctrl_plat_phy_step(&ctrl_plat.phy, CTRL_LOOP_SHARE_US);\n", "",
          "platboot1", "Phy.B11ArmedPastTheIdentityCheck",
          "B11 a stage refused past the identity check keeps publishing the link"),
        m("plat-phy-beside-a-save-step", PHY, "saving && s->steps != steps ? 0 :",
          "saving && s->steps != steps && false ? 0 :",
          "platboot1", "Phy.B12StepCarriesTheStoresSaveOrAPhyFrame",
          "B12 a call whose store takes a step of its save carries no PHY frame"),
        m("plat-phy-store-owed-dropped", PHY, "(int32_t)(deadline - nvm_store_clock(NULL))) ||\n\t       store;",
          "(int32_t)(deadline - nvm_store_clock(NULL))) ||\n\t       (false && store);", "platboot1",
          "Phy.B12StepCarriesTheStoresSaveOrAPhyFrame", "B12 the client owes a step while the store owes one"),
        m("plat-phy-after-an-idle-step-refused", PHY, "saving && s->steps != steps ? 0 :",
          "(saving || true) && s->steps != steps ? 0 :", "platboot1", "Phy.B12StepCarriesTheStoresSaveOrAPhyFrame",
          "B12 a call whose store step is an idle one carries one PHY frame"),
        *step_yield_mutants(mutant),
        # the poll's rules
        m("plat-phy-probe-scans", PHY, "\t\tphy->polled = false;\n\t\tnext = CTRL_PLAT_PHY_IDLE;\n",
          "\t\tphy->polled = false;\n\t\tif (phy->address != 0u) {\n\t\t\tphy->stage = CTRL_PLAT_PHY_PROBE;\n"
          "\t\t\ttake(phy);\n\t\t\treturn;\n\t\t}\n\t\tnext = CTRL_PLAT_PHY_IDLE;\n",
          "platboot1", "PlatPhy.P1OneAddressIsProbedACall", "P1 one address an opportunity, no scan in one call"),
        m("plat-phy-late-sample", PHY, SAMPLE, LATE, "platboot1", "PlatPhy.P1OneAddressIsProbedACall",
          "P1 the PHY found at its address publishes its link"),
        m("plat-phy-unpaced", PHY, "now - phy->started >= CTRL_PLAT_PHY_POLL_US", "now - phy->started >= 1u",
          "platboot1",
          "PlatPhy.P2PollsArePaced", "P2 no poll before CTRL_PLAT_PHY_POLL_US",
          also=(("platboot1", "Phy.L1ReadyLoopPublishesTheLink", "L1 a poll a period"),)),
        m("plat-phy-wrap-unsafe", PHY, "now - phy->started >= CTRL_PLAT_PHY_POLL_US",
          "now >= phy->started + CTRL_PLAT_PHY_POLL_US", "platboot1", "PlatPhy.P10TheClockWraps",
          "P10 a clock that went back makes a poll due at once"),
        m("plat-phy-resolution-misread", PHY,
          "\t\t\t       (kept & CTRL_PLAT_PHY_FULL_DUPLEX) | CTRL_PLAT_PHY_LINK_UP :",
          "\t\t\t       (kept & 0u) | CTRL_PLAT_PHY_LINK_UP :", "platboot1",
          "PlatPhy.P4ResolvedModesAreTheReleases", "P4 the highest common mode of 4 and 5"),
        m("plat-phy-ack-ignored", PHY,
          "return (value & 1u << CTRL_PLAT_PHY_DATA_BITS) != 0u ? -1 : (int32_t)(value & 0xffffu);",
          "return (int32_t)(value & 0xffffu);",
          "platboot1", "PlatPhy.P5ErrorsAreLinkDown", "P5 an unacknowledged register 15 is link down"),
        m("plat-phy-turnaround-driven", PHY, READ_DRIVEN, READ_DRIVEN.replace(";", " + 1u;"), "platboot1",
          "PlatPhy.P6FramesAreClause22Reads", P6),
        m("plat-phy-no-deadline", PHY, "room >= (int32_t)CTRL_PLAT_PHY_STEP_US", "room >= -1000000",
          "platboot1", "PlatPhy.P7OneFrameACallWithItsRoom",
          "P7 a frame is taken only with CTRL_PLAT_PHY_STEP_US left"),
        m("plat-phy-not-owed", PHY, "\treturn phy->stage != CTRL_PLAT_PHY_IDLE || phy->dump != 0u || due(phy, now);",
          "\treturn false;", "platboot1", "PlatPhy.P8OwedWhileAFrameIsDue",
          "P8 a probe that missed owes the next"),
        m("plat-phy-half-period-short", PHY,
          "(CTRL_PLAT_CPU_HZ + CTRL_PLAT_PHY_HALF_HZ - 1u) / CTRL_PLAT_PHY_HALF_HZ)",
          "(CTRL_PLAT_CPU_HZ + CTRL_PLAT_PHY_HALF_HZ - 1u) / CTRL_PLAT_PHY_HALF_HZ / 2u)", "platboot1",
          "PlatPhy.P9NoMdioArmsNothing",
          "P9 the half period at 100 MHz: 200 ns, 20 turns"),
        m("plat-phy-timed-run-ignored", PHY, "\t\tphy->spin = 1u;\n", "", "platboot1", "PlatPhy.P9NoMdioArmsNothing",
          "P9 a run of 277 us: one turn holds 200 ns"),
        m("plat-phy-timed-resolution-ignored", PHY, "- before > TIMED_ONE) {", "- before >= TIMED_ONE) {", "platboot1",
          "PlatPhy.P9NoMdioArmsNothing", "P9 a run of 205 us bounds a turn under 200 ns"),
    ) + advertisement_mutants(mutant)


#: THE ADVERTISEMENT's writes and decisions (#840 on the split, #919), as ctrl_plat_phy.c's take() holds them.
ANAR_MASK = "(uint32_t)phy->local & ~(CTRL_PLAT_PHY_ANAR_BELOW_GIGABIT | CTRL_PLAT_PHY_ANAR_RESERVED)"
GCTRL_SET = ("((uint32_t)phy->gig & CTRL_PLAT_PHY_GCTRL_MANUAL) | port_type(phy, (uint32_t)phy->gig) |\n"
             "\t\t\t\t\tCTRL_PLAT_PHY_GCTRL_1000_FULL :")
RESTART_BITS = "| CTRL_PLAT_PHY_BMCR_AN_ENABLE | CTRL_PLAT_PHY_BMCR_AN_RESTART) &"
HELD = ("(phy->adv & CTRL_PLAT_PHY_ADV_RENEGOTIATE) == 0u && negotiating((uint32_t)phy->control) &&\n"
        "\t\t    advertised(phy, (uint32_t)phy->local, (uint32_t)phy->gig)")
#: BMCR negotiating as the restart leaves it (#840): autonegotiation enabled, reset and isolate clear.
NEGOTIATING = "(bmcr & (CTRL_PLAT_PHY_BMCR_AN_ENABLE | CTRL_PLAT_PHY_BMCR_RESET | CTRL_PLAT_PHY_BMCR_ISOLATE))"
#: CONTROL's rule (#840): BMCR not negotiating is link down, renegotiated, a 10/100 PHY's too (THE RATE FLOOR).
FORCED = "if (v >= 0 && !negotiating(u)) {"
P22 = "PlatPhy.P22TheBootRestartsAPhyNotNegotiating"
P23 = "PlatPhy.P23AForcedModeIsNeverPublishedUp"
#: The repair's restart, as ctrl_plat_phy.c's take() decides it and takes it, and the defect of a restart marked
#: taken before the read-back verifies, so the repair of a dropped write restarts nothing (#919).
REPAIR = ("\t\tif (" + HELD + ") {\n\t\t\tnext = CTRL_PLAT_PHY_ADV_CHECK_LOCAL;\n\t\t}\n\t\tbreak;\n"
          "\tcase CTRL_PLAT_PHY_ADV_RESTART:\n\t\tphy->adv &= (uint8_t)~CTRL_PLAT_PHY_ADV_RENEGOTIATE;\n")
RESTARTED_EARLY = ("\t\tif ((phy->adv & 0x8u) != 0u || (" + HELD + ")) {\n\t\t\tnext = CTRL_PLAT_PHY_ADV_CHECK_LOCAL;\n"
                   "\t\t}\n\t\tbreak;\n\tcase CTRL_PLAT_PHY_ADV_RESTART:\n\t\tphy->adv |= 0x8u;\n")
#: THE OUTCOME's judgement (#919): a completed negotiation sharing no 1000BASE-T mode, the advertisement verified.
OUTCOME = "\t\t\towed = phy->adv == 0u && status != up(CTRL_PLAT_PHY_SPEED_1000, 0u);\n"
#: THE FULL DUPLEX RULE's judgement of the link PHYSR resolved (THE RESOLUTION, #1135), THE OUTCOME in it.
JUDGE = "\t\tstatus = resolved(phy);\n\t\tif (!named(phy, status, able)) {\n" + OUTCOME
RULE_OWED = ("\t\t\tif (status != 0u) {\n\t\t\t\tphy->adv = CTRL_PLAT_PHY_ADV_OWED | CTRL_PLAT_PHY_ADV_RENEGOTIATE;\n"
             "\t\t\t}\n")
OUTCOME_OWED = ("\tphy->adv = CTRL_PLAT_PHY_ADV_OWED | CTRL_PLAT_PHY_ADV_RENEGOTIATE;\n"
                "\tif (phy->renegotiations")
P18 = "PlatPhy.P18TheRestartIsVerifiedByItsOutcome"
READ_DRIVEN = "uint32_t driven = CTRL_PLAT_PHY_PREAMBLE_BITS + CTRL_PLAT_PHY_COMMAND_BITS;"
P6 = "P6 every frame a Clause-22 read or write, driven as 22.2.4.5 drives it"
P11 = "PlatPhy.P11TheBootAdvertisesGigabitOnly"
#: The arm's link-down publication and its advertisement owed with no restart of its own (#972).
ARM_OWED = "\tctrl_plat_io_write32(bus->link_status, 0u);\n\tphy->adv = CTRL_PLAT_PHY_ADV_OWED;\n"


def window_mutants(mutant: type) -> tuple:
    """The bus map's window bases (CHI-S03): a block's contract offset dropped, the SoC's mailbox region taken
    wherever it is or at any size, and a window base off its alignment accepted."""
    m = mutant
    return (
        m("plat-map-window-offset-dropped", GEN, "        address = base + offsets[block]\n",
          "        address = base\n", "platmap", "PlatMap.M7TheWindowBasesAreTheContracts",
          "M7 the window's bases are the contract's offsets from milan_csr's base"),
        m("plat-map-window-region-unchecked", GEN, "if mapped is None or int(mapped, 16) != address:",
          "if mapped is None:", "platmap", "PlatMap.M8AMailboxOffTheContractIsRefused",
          "M8 a ctrl_mbx region off the contract's MBX block is refused"),
        m("plat-map-window-unaligned-accepted", GEN, "    if base % size:\n", "    if False:\n", "platmap",
          "PlatMap.M9AnUnalignedWindowIsRefused", "M9 a window base off the window's alignment is refused"),
        m("plat-map-window-size-unchecked", GEN, "        if region_bytes.get(region) != sizes[block]:\n",
          "        if False:\n", "platmap", "PlatMap.M10AMailboxOfAnotherSizeIsRefused",
          "M10 a ctrl_mbx region of another size than the contract's MBX block is refused"),
    )


def step_yield_mutants(mutant: type) -> tuple:
    """THE STEP's client in a call owing no centisecond step: the PHY's owed frame, never the save's extra step
    beside it or before it, and that step where no frame is owed (#919, #920; #665's ruling of 2026-11-17)."""
    m = mutant
    return (
        m("plat-phy-frame-yields-to-the-extra-step", PHY, YIELD,
          "\tif (false && !nvm_store_owed() && owes(ctx)) {\n", "platboot1", "Phy.L5ASaveKeepsThePollItsPeriod",
          "L5 a loss during a save is published within one poll period"),
        m("plat-phy-frame-beside-the-extra-step", PHY, FRAME,
          FRAME.replace("NULL)));", "NULL))) | nvm_store_step(NULL, deadline);"), "platboot1",
          "Phy.B12StepCarriesTheStoresSaveOrAPhyFrame",
          "B12 the yielding call leaves the store's step count unchanged"),
        m("plat-phy-frame-before-the-centisecond-step", PHY, YIELD, "\tif (owes(ctx)) {\n", "platboot1",
          "Phy.L6AProbeThatAlwaysMissesLeavesTheSaveItsWorstCase", "L6 the save is durable while every probe misses"),
        m("plat-phy-extra-step-never-taken", PHY, YIELD, "\tif (!nvm_store_owed() && (owes(ctx) || true)) {\n",
          "platboot1",
          "Phy.B12StepCarriesTheStoresSaveOrAPhyFrame", "B12 a call with no frame owed takes the extra step"),
    )

def advertisement_mutants(mutant: type) -> tuple:
    """THE ADVERTISEMENT's: the release's PHY init's writes, each property its own defect, and the split's rules,
    written and verified at boot and after every link loss, restarted after every repair, and its restart verified by
    the negotiation's outcome."""
    m = mutant
    return (
        # #840's named defect: 100BASE-TX left advertised
        m("plat-phy-100base-tx-advertised", PHY, ANAR_MASK, ANAR_MASK.replace("CTRL_PLAT_PHY_ANAR_BELOW_GIGABIT",
                                                                              "0x0260u"),
          "platboot1", P11, "P11 no 100BASE-TX advertised"),
        m("plat-phy-10base-t-advertised", PHY, ANAR_MASK, ANAR_MASK.replace("CTRL_PLAT_PHY_ANAR_BELOW_GIGABIT",
                                                                            "0x0380u"),
          "platboot1", P11, "P11 no 10BASE-T advertised"),
        m("plat-phy-reserved-kept", PHY, ANAR_MASK, ANAR_MASK.replace(" | CTRL_PLAT_PHY_ANAR_RESERVED", ""),
          "platboot1", P11, "P11 reserved bit 14 cleared"),
        m("plat-phy-half-duplex-advertised", PHY, GCTRL_SET,
          GCTRL_SET.replace(" :", " | CTRL_PLAT_PHY_GCTRL_1000_HALF :"), "platboot1", P11,
          "P11 no 1000BASE-T half duplex advertised"),
        m("plat-phy-master-slave-dropped", PHY, GCTRL_SET, GCTRL_SET.replace("(uint32_t)phy->gig &", "0u &"),
          "platboot1", P11, "P11 MASTER-SLAVE kept"),
        m("plat-phy-test-mode-kept", PHY, GCTRL_SET,
          GCTRL_SET.replace("CTRL_PLAT_PHY_GCTRL_MANUAL)", "(CTRL_PLAT_PHY_GCTRL_MANUAL | 0xe000u))"),
          "platboot1", P11, "P11 the test mode cleared"),
        m("plat-phy-not-restarted", PHY, RESTART_BITS, RESTART_BITS.replace(" | CTRL_PLAT_PHY_BMCR_AN_RESTART", ""),
          "platboot1", P11, "P11 autonegotiation restarted"),
        m("plat-phy-reset-kept", PHY, "~(CTRL_PLAT_PHY_BMCR_RESET | CTRL_PLAT_PHY_BMCR_ISOLATE)",
          "~CTRL_PLAT_PHY_BMCR_ISOLATE", "platboot1", P11, "P11 reset cleared"),
        # #972: the boot forms the link once, and the datapath sees no link before a poll publishes the PHY's
        m("plat-phy-boot-restarts-whatever-held", PHY, ARM_OWED,
          ARM_OWED.replace("CTRL_PLAT_PHY_ADV_OWED;", "CTRL_PLAT_PHY_ADV_OWED | CTRL_PLAT_PHY_ADV_RENEGOTIATE;"),
          "platboot1", "PlatPhy.P19TheBootFormsTheLinkOnce",
          "P19 the boot restarts no negotiation the PHY already holds",
          also=(("platboot1", P11, "P11 a PHY that holds the advertisement at boot is not restarted"),)),
        m("plat-phy-arm-publishes-nothing", PHY, ARM_OWED, "\tphy->adv = CTRL_PLAT_PHY_ADV_OWED;\n", "platboot1",
          "PlatPhy.P20TheArmPublishesLinkDownFirst", "P20 arming publishes link down"),
        m("plat-phy-write-released", PHY, "\t\tdriven = CTRL_PLAT_PHY_FRAME_BITS;\n",
          "\t\tdriven = CTRL_PLAT_PHY_PREAMBLE_BITS + CTRL_PLAT_PHY_COMMAND_BITS;\n", "platboot1",
          "PlatPhy.P6FramesAreClause22Reads", P6),
        # the split's rules: after every loss, verified, its restart once a time it is owed
        m("plat-phy-advertised-once", PHY,
          "\t\tphy->adv = CTRL_PLAT_PHY_ADV_OWED;\n\t}\n\tphy->published = word;",
          "\t\t(void)0;\n\t}\n\tphy->published = word;", "platboot1",
          "PlatPhy.P13ALossWritesAndVerifiesItAgain", "P13 after a link loss the advertisement is written again"),
        m("plat-phy-restart-every-loss", PHY, HELD, "false", "platboot1", "PlatPhy.P13ALossWritesAndVerifiesItAgain",
          "P13 a loss with the advertisement held restarts nothing"),
        m("plat-phy-reset-phy-not-restarted", PHY, HELD, "(phy->adv & CTRL_PLAT_PHY_ADV_RENEGOTIATE) == 0u",
          "platboot1",
          "PlatPhy.P14AResetPhyIsAdvertisedAgain", "P14 a PHY that lost the advertisement is written and restarted"),
        # a PHY that lost one register alone behind a loss, its decision reading that register as held
        m("plat-phy-lost-local-not-restarted", PHY, HELD, HELD.replace("(uint32_t)phy->local,", "0u,"), "platboot1",
          "PlatPhy.P14AResetPhyIsAdvertisedAgain",
          "P14 a PHY that lost the advertisement is written and restarted once, register 4 alone"),
        m("plat-phy-lost-gig-not-restarted", PHY, HELD,
          HELD.replace("(uint32_t)phy->gig)", "CTRL_PLAT_PHY_GCTRL_1000_FULL)"), "platboot1",
          "PlatPhy.P14AResetPhyIsAdvertisedAgain",
          "P14 a PHY that lost the advertisement is written and restarted once, register 9 alone"),
        # the restart marked taken before verification, so a repair is never negotiated: P15's PHY, whose link stands
        # in a mode the advertisement names; on P17's, THE FULL DUPLEX RULE owes the restart again and repairs it
        m("plat-phy-restarted-before-verified", PHY, REPAIR, RESTARTED_EARLY, "platboot1",
          "PlatPhy.P15AnUnverifiedAdvertisementStaysOwed", "P15 and negotiation restarts after every repaired write"),
        m("plat-phy-advertisement-unverified", PHY,
          "if (phy->local >= 0 && v >= 0 && advertised(phy, (uint32_t)phy->local, u)) {", "if (true) {", "platboot1",
          "PlatPhy.P15AnUnverifiedAdvertisementStaysOwed",
          "P15 an advertisement that does not read back is written again each poll"),
        m("plat-phy-written-before-read", PHY, "if (phy->local < 0 || (phy->gigabit && phy->gig < 0) || v < 0) {",
          "if (false) {",
          "platboot1", "PlatPhy.P16AnUnacknowledgedReadWritesNothing", "P16 no write before its read"),
        # THE OUTCOME: a restart the PHY lost, seen by what it negotiates
        m("plat-phy-outcome-unchecked", PHY, OUTCOME, OUTCOME.replace("phy->adv == 0u", "false"), "platboot1", P18,
          "P18 a negotiation completed below 1000BASE-T owes a restart",
          also=(("platboot1", "PlatPhy.P18OneRestartAPollUntilOneTakes", "P18 the outcome's restart is counted"),
                ("platboot1", "PlatPhy.P21TheOutcomeStandsBehindTheBoot",
                 "P21 THE OUTCOME owes the restart the boot did not take"))),
        m("plat-phy-outcome-not-renegotiated", PHY, OUTCOME_OWED,
          OUTCOME_OWED.replace(" | CTRL_PLAT_PHY_ADV_RENEGOTIATE", ""), "platboot1", P18,
          "P18 a negotiation completed below 1000BASE-T owes a restart",
          also=(("platboot1", "PlatPhy.P26TheOutcomeWith100BaseTxAdvertised", "P26 the next poll restarts negotiation"),
                ("platboot1", L10,
                 "L10 10BASE-T negotiated, its first restart lost: publishes 100BASE-TX full duplex"))),
        m("plat-phy-outcome-uncounted", PHY, "\t\t++phy->renegotiations;\n", "", "platboot1", P18,
          "P18 the outcome's restart is counted",
          also=(("platboot1", P23, "P23 its renegotiation is counted"),)),
        m("plat-phy-outcome-count-wraps", PHY, "\tif (phy->renegotiations != 0xffffu) {\n",
          "\tif (true) {\n", "platboot1", "PlatPhy.P18OneRestartAPollUntilOneTakes",
          "P18 the count saturates at 0xffff"),
        # THE OUTCOME judging a link in a mode the advertisement names, 1000BASE-T or 100BASE-TX full duplex
        m("plat-phy-outcome-at-gigabit", PHY, JUDGE,
          "\t\tstatus = resolved(phy);\n" + OUTCOME.replace("\t\t\t", "\t\t") +
          "\t\tif (!named(phy, status, able)) {\n",
          "platboot1", "PlatPhy.P18OnlyAMissingGigabitLinkOwesARestart",
          "P18 a negotiation at 1000BASE-T owes no restart",
          also=(("platboot1", "PlatPhy.P25TheSpeedsResolveTheHighestCommonMode",
                 "P25 100BASE-TX full duplex where the partner has no 1000BASE-T"),)),
        # the poll resolving from the BMSR read before the restart: seen where the advertisement is written again over
        # a published link (P36), the only poll that starts it with the link up
        m("plat-phy-resolved-before-restart", PHY, "\t\tphy->resume = CTRL_PLAT_PHY_CURRENT;\n", "", "platboot1",
          "PlatPhy.P36TheLinkAfterARestartIsReadAfterIt", "P36 the poll resolves from the BMSR after the restart"),
    ) + bmcr_mutants(mutant) + speeds_mutants(mutant) + readout_mutants(mutant) + unread_mutants(mutant) + \
        full_duplex_mutants(mutant) + rate_floor_mutants(mutant)


#: THE SPEEDS (#1032), as ctrl_plat_phy.c holds them: register 4's write, the modes below 1000 Mb/s it names, the
#: resolution's 100BASE-TX full duplex word, THE OUTCOME at PEER; THE READOUT's place between polls and its
#: registers; THE REASON's first words; and SRP's rate, as ctrl_plat.c sets it.
SET_LOCAL_100 = "~(CTRL_PLAT_PHY_ANAR_BELOW_GIGABIT | CTRL_PLAT_PHY_ANAR_RESERVED)) | below(phy) :"
BELOW = "return phy->bus.mac_100 != 0u || !phy->gigabit ? CTRL_PLAT_PHY_ANAR_100_FULL : 0u;"
#: THE RESOLUTION's speed code, PHYSR's 15:14 to the published word's 2:1 (#1135).
SPEED_CODE = "(kept >> CTRL_PLAT_PHY_RTL_SPEED_SHIFT & CTRL_PLAT_PHY_SPEED_MASK << CTRL_PLAT_PHY_SPEED_LSB)"
DUMP_BETWEEN = "\t\tif (phy->stage == CTRL_PLAT_PHY_IDLE && !due(phy, now)) {\n\t\t\tdump_frame(phy, now);"
RATE = ("\t\tconst uint32_t speed = word >> CTRL_PLAT_PHY_SPEED_LSB & CTRL_PLAT_PHY_SPEED_MASK;\n"
        "\t\tp->srp.config.link_rate_bps = speed == CTRL_PLAT_PHY_SPEED_100 ? 100000000u : p->env->link_rate_bps;\n")
P24 = "PlatPhy.P24TheSpeedsAdvertise100BaseTxBesideGigabit"
P25 = "PlatPhy.P25TheSpeedsResolveTheHighestCommonMode"
P26 = "PlatPhy.P26TheOutcomeWith100BaseTxAdvertised"
P27 = "PlatPhy.P27TheReasonNamesTheLink"
P28 = "PlatPhy.P28TheReadoutReadsItsRegistersBetweenPolls"
P29 = "PlatPhy.P29AMasterSlaveFaultFlipsThePortType"
P37 = "PlatPhy.P37AFaultADumpTakesIsThePolls"
P38 = "PlatPhy.P38TheReasonNamesTheFaultThePollRead"
P39 = "PlatPhy.P39TheReasonNamesTheFaultTheDumpRead"
P40 = "PlatPhy.P40ADumpThatCannotReadRegister10HandsNoFault"
P41 = "PlatPhy.P41AHandedFaultOutlivesAnUnreadFaultRead"
FAULT_READ = ("\t\tif (next == CTRL_PLAT_PHY_IDLE && u < 0xffffu && phy->gigabit) {\n"
              "\t\t\tnext = CTRL_PLAT_PHY_FAULT;\n\t\t}\n")


def speeds_mutants(mutant: type) -> tuple:
    """THE SPEEDS, THE READOUT and THE REASON (#1032): each advertisement bit dropped or added, the speed switch
    skipped in the published word and in SRP's rate, THE OUTCOME at 100 Mb/s unchecked, a dump inside a poll or
    reading BMSR, and THE REASON's words misread."""
    m = mutant
    return (
        m("plat-phy-100fd-not-advertised", PHY, SET_LOCAL_100, SET_LOCAL_100.replace(" | below(phy) :", " :"),
          "platboot1", P24, "P24 100BASE-TX full duplex alone below 1000 Mb/s"),
        m("plat-phy-1000fd-not-advertised", PHY, GCTRL_SET,
          GCTRL_SET.replace(" |\n\t\t\t\t\tCTRL_PLAT_PHY_GCTRL_1000_FULL :", " :"),
          "platboot1", P24, "P24 1000BASE-T full duplex and not half",
          also=(("platboot1", P11, "P11 1000BASE-T full duplex advertised"),)),
        m("plat-phy-100hd-advertised", PHY, BELOW,
          BELOW.replace("CTRL_PLAT_PHY_ANAR_100_FULL :", "(CTRL_PLAT_PHY_ANAR_100_FULL | CTRL_PLAT_PHY_AN_100_HALF) :"),
          "platboot1", P24, "P24 100BASE-TX full duplex alone below 1000 Mb/s"),
        m("plat-phy-speeds-ignored", PHY, BELOW, BELOW.replace("phy->bus.mac_100 != 0u", "phy->bus.mac_100 == 2u"),
          "platboot1", P24, "P24 100BASE-TX full duplex alone below 1000 Mb/s",
          also=(("platboot1", P25, "P25 100BASE-TX full duplex where the partner has no 1000BASE-T"),)),
        m("plat-phy-speeds-always", PHY, BELOW, BELOW.replace("phy->bus.mac_100 != 0u", "phy->bus.mac_100 != 2u"),
          "platboot1", P24, "P24 a 1000 Mb/s MAC advertises no 100BASE-TX"),
        m("plat-phy-100-published-as-1000", PHY, SPEED_CODE, "(kept >> (CTRL_PLAT_PHY_RTL_SPEED_SHIFT - 1u) & 4u)",
          "platboot1", P25, "P25 100BASE-TX full duplex where the partner has no 1000BASE-T"),
        # THE OUTCOME on a gigabit-only advertisement alone, not where 100BASE-TX full duplex is advertised beside it
        m("plat-phy-outcome-100-unchecked", PHY, OUTCOME,
          OUTCOME.replace("phy->adv == 0u", "phy->adv == 0u && below(phy) == 0u"),
          "platboot1", P26, "P26 and its restart is owed, counted"),
        m("plat-phy-dump-inside-a-poll", PHY, DUMP_BETWEEN,
          DUMP_BETWEEN.replace("phy->stage == CTRL_PLAT_PHY_IDLE && !due(phy, now)", "phy->dump != 0u"), "platboot1",
          P28, "P28 a poll due takes its frame before a dump's"),
        m("plat-phy-dump-reads-bmsr", PHY, "\tCTRL_PLAT_PHY_BMCR,     CTRL_PLAT_PHY_PHYID1,",
          "\tCTRL_PLAT_PHY_BMSR,     CTRL_PLAT_PHY_PHYID1,", "platboot1", P28,
          "P28 the fifteen registers in order, never BMSR"),
        m("plat-phy-reason-pages-silent", PHY, "? \"SILENT\" : \"PAGES\"", "? \"PAGES\" : \"SILENT\"", "platboot1",
          P27, "P27 SILENT"),
        m("plat-phy-reason-fault-unread", PHY, "\t\treturn \"MSFAULT\";\n", "\t\t(void)0;\n", "platboot1", P27,
          "P27 MSFAULT"),
        m("plat-srp-rate-fixed", PLAT, RATE, "\t\t(void)word;\n", "platboot1", "Phy.L7SrpAdmitsAtThePublishedRate",
          "L7 100BASE-TX: 100 Mb/s"),
        # register 10's latched fault, whichever reader takes it (#1032): the dump's handed to the poll, taken
        # once, kept across a FAULT read that is not acknowledged, and THE REASON naming the fault the poll acted
        # on until a FAULT read finds none
        m("plat-phy-dump-fault-not-handed", PHY, "\t\tphy->fault_taken = true;\n", "", "platboot1", P37,
          "P37 the next poll counts the fault the dump took"),
        m("plat-phy-fault-taken-ignored", PHY, " || phy->fault_taken) &&", ") &&", "platboot1", P37,
          "P37 the next poll counts the fault the dump took"),
        m("plat-phy-fault-taken-kept", PHY, "\t\t\tphy->fault_taken = false;\n", "", "platboot1", P37,
          "P37 once: a later FAULT read finds none"),
        m("plat-phy-reason-ignores-the-polls-fault", PHY, " || phy->fault_last) {", ") {", "platboot1", P38,
          "P38 THE REASON names the fault the poll counted"),
        m("plat-phy-reason-fault-sticky", PHY, "\t\t\tphy->fault_last = ((u",
          "\t\t\tif (!phy->fault_last)\n\t\t\t\tphy->fault_last = ((u", "platboot1", P38,
          "P38 and no longer once a later FAULT read finds none"),
        m("plat-phy-reason-ignores-the-dumps-fault", PHY,
          "if (((uint32_t)d[DUMP_GSTAT] & CTRL_PLAT_PHY_GSTAT_FAULT) != 0u || phy->fault_last) {",
          "if (phy->fault_last) {", "platboot1", P39,
          "P39 THE REASON names the fault the dump's own read found"),
        m("plat-phy-dump-fault-unread-taken", PHY, "if (k == CTRL_PLAT_PHY_DUMP_GSTAT && phy->dumped[k] >= 0 &&",
          "if (k == CTRL_PLAT_PHY_DUMP_GSTAT &&", "platboot1", P40,
          "P40 a register 10 the dump could not read hands the poll no fault"),
        m("plat-phy-fault-taken-cleared-on-a-failed-read", PHY,
          "\t\t\tphy->fault_taken = false;\n\t\t}\n", "\t\t}\n\t\tphy->fault_taken = false;\n", "platboot1", P41,
          "P41 the next acknowledged FAULT read counts the fault the dump handed"),
        # THE PREFERENCE (#1032): the fault never read, never flipped, never restarted; the port type not written
        m("plat-phy-fault-unread", PHY, FAULT_READ, "", "platboot1", P29,
          "P29 a configuration fault on a link down flips the port type to multiport"),
        m("plat-phy-fault-not-flipped", PHY, "\t\t\tphy->multiport ^= 1u;\n", "", "platboot1", P29,
          "P29 a configuration fault on a link down flips the port type to multiport"),
        m("plat-phy-fault-not-restarted", PHY, "\t\t\t\t++phy->ms_faults;\n\t\t\t}\n\t\t\towed = true;\n",
          "\t\t\t\t++phy->ms_faults;\n\t\t\t}\n", "platboot1", P29, "P29 and negotiation restarts with it"),
        m("plat-phy-port-type-unwritten", PHY, " | port_type(phy, (uint32_t)phy->gig) |", " |", "platboot1", P29,
          "P29 a configuration fault on a link down flips the port type to multiport",
          also=(("platboot1", P11, "P11 MASTER-SLAVE kept"),)),
        m("plat-phy-port-type-unverified", PHY,
          " &&\n\t\t (gctrl & CTRL_PLAT_PHY_GCTRL_PORT_TYPE) == port_type(phy, gctrl)));", "));", "platboot1", P29,
          "P29 the flipped port type is verified and held"),
    )


def bmcr_mutants(mutant: type) -> tuple:
    """#840 on BMCR: the boot's (and a loss's) no-restart path only where BMCR negotiates, autonegotiation enabled
    with isolate and reset clear, and a forced mode never published up on a PHY the advertisement is for."""
    m = mutant
    return (
        m("plat-phy-held-ignores-bmcr", PHY, HELD, HELD.replace(" negotiating((uint32_t)phy->control) &&", ""),
          "platboot1", P22, "P22 the boot's first poll restarts a forced PHY",
          also=(("platboot1", P22, "P22 the boot's first poll restarts a PHY not negotiating, case 3"),)),
        m("plat-phy-isolate-negotiates", PHY, NEGOTIATING, NEGOTIATING.replace(" | CTRL_PLAT_PHY_BMCR_ISOLATE", ""),
          "platboot1", P22, "P22 the boot's first poll restarts a PHY not negotiating, case 3",
          also=(("platboot1", P23, "P23 an isolated PHY is published down"),)),
        m("plat-phy-reset-negotiates", PHY, NEGOTIATING, NEGOTIATING.replace(" | CTRL_PLAT_PHY_BMCR_RESET", ""),
          "platboot1", P22, "P22 the boot's first poll restarts a PHY not negotiating, case 4"),
        # THE FULL DUPLEX RULE also publishes P23's forced 100 Mb/s link down on its 1000 Mb/s MAC, so the forced
        # decision's own mark is the renegotiation it counts
        m("plat-phy-forced-published", PHY, FORCED, "if (false) {", "platboot1", P23,
          "P23 an isolated PHY is published down", also=(("platboot1", P23, "P23 the next poll restarts it"),)),
    )


#: THE PHY READOUT's sources (#1032): the platform's milan_phy (ctrl_plat.c, phy_readout) and the console's hook
#: (ctrl_plat_console.c, run and starts), and the console's fixed-width hex printer they share.
UNARMED = "\tif (phy->clock == NULL) {\n\t\tctrl_plat_console_puts(c, \"PHY=none\\r\\n\");\n\t\treturn true;\n\t}\n"
STALE = "\tif (phy->dumps == p->phy_mark) {\n\t\treturn false;\n\t}\n"
NO_PHY = "\tif (!phy->found) {\n\t\tphy_state(c, phy, (uint32_t)phy->clock(phy->ctx));\n\t\treturn true;\n\t}\n"
BMSR_AFTER_BMCR = "\t\tif (k == 0u) {\n\t\t\treg(c, CTRL_PLAT_PHY_BMSR, phy->bmsr, \" \");\n\t\t}\n"
HOOKED = "if (c->phy != NULL && is(c, CTRL_PLAT_PHY_COMMAND)) {"
L8 = "Phy.L8TheReadoutPrintsThePollsStateAndTheRegistersInOrder"
L8_LINES = "L8 the poll's state, then the registers as the PHY holds them"
K8 = "Plat.K8MilanPhyGoesToTheHookAndWaitsWhileOwed"


def readout_mutants(mutant: type) -> tuple:
    """THE PHY READOUT (#1032), one defect a decision: an unarmed poll, no PHY found answered by a dump that never
    completes, a dump not waited for, a register the PHY did not acknowledge, BMSR's place and the line break; the
    console handing milan_phy to no hook, a longer line to the hook, a shorter one to it, an owed line dropped; and
    hex digits off by one."""
    m = mutant
    return (
        # an unarmed poll's readout calls its clock, which is NULL: caught by the crash in the test that asked
        m("plat-readout-unarmed-unchecked", PLAT, UNARMED, "", "platboot1", "Boot.B28WithoutAPhyTheReadoutIsNone",
          "crashed on signal"),
        m("plat-readout-before-the-dump", PLAT, STALE, "", "platboot1", L8, L8_LINES),
        m("plat-readout-no-phy-waits", PLAT, NO_PHY, "", "platboot1",
          "Phy.L9TheReadoutAnswersAtOnceWithNoPhyFound", "L9 with no PHY found the readout answers at once"),
        m("plat-readout-nak-as-a-value", PLAT, "\tif (v < 0) {", "\tif (v < -1) {", "platboot1", L8, L8_LINES),
        m("plat-readout-without-bmsr", PLAT, BMSR_AFTER_BMCR, "", "platboot1", L8, L8_LINES),
        m("plat-readout-one-register-line", PLAT, "k == CTRL_PLAT_PHY_DUMP_GSTAT || k + 1u == CTRL_PLAT_PHY_DUMP_REGS",
          "k + 1u == CTRL_PLAT_PHY_DUMP_REGS", "platboot1", L8, L8_LINES),
        # the hook called with none installed: a call through NULL, caught by the crash in the test that sent it
        m("plat-console-phy-unhooked-called", CONSOLE, HOOKED, "if (is(c, CTRL_PLAT_PHY_COMMAND)) {", "plat",
          "Plat.K7MilanPhyWithoutTheHookIsRefused", "crashed on signal"),
        # milan_phy matched by its prefix, as before the exact match (#1032): a longer line handed to the hook
        m("plat-console-phy-by-prefix", CONSOLE, HOOKED,
          HOOKED.replace("is(c, CTRL_PLAT_PHY_COMMAND)",
                         "(is(c, CTRL_PLAT_PHY_COMMAND) || (c->len > 9u && c->line[9] == ' '))"),
          "plat", K8, "K8 a longer line is no milan_phy"),
        # a line that is the command's first bytes taken as the command: milan_ph a milan_phy
        m("plat-console-is-a-prefix", CONSOLE, "\treturn n == c->len && command[n] == '\\0';",
          "\treturn n == c->len;", "plat", K8, "K8 a shorter line is no milan_phy"),
        m("plat-console-owed-line-dropped", CONSOLE, "\t\t\treturn;   // still owed: the line waits\n", "", "plat", K8,
          "K8 the line waits while the readout is owed"),
        m("plat-console-hex-high-digits", CONSOLE, "(value >> (4u * (k - 1u)))", "(value >> (4u * k))", "plat",
          "Plat.K9HexPrintsExactlyItsLowDigits", "K9 exactly `digits` low digits"),
    )


#: THE PREFERENCE's fault test, the fault count and the dump's start (ctrl_plat_phy.c), each a decision on what the
#: poll read.
FAULT_TAKEN = ("\t\tif (v >= 0) {\n"
               "\t\t\tphy->fault_last = ((u & CTRL_PLAT_PHY_GSTAT_FAULT) != 0u || phy->fault_taken) &&\n"
               "\t\t\t\t\t  phy->multiport != CTRL_PLAT_PHY_PORT_UNREAD;\n"
               "\t\t\tphy->fault_taken = false;\n\t\t}\n"
               "\t\tif (v >= 0 && phy->fault_last) {")
DUMP_START = "if (phy->clock != NULL && phy->dump == 0u) {"
P30 = "PlatPhy.P30ThePreferenceNeedsWhatItReads"
P31 = "PlatPhy.P31TheReasonIsDownWhenARegisterIsUnreadable"
P33 = "PlatPhy.P33TheOutcomeJudgesOnlyWhatItRead"
P34 = "PlatPhy.P34TheReasonIsDownWhereNegotiationAgreed"


def unread_mutants(mutant: type) -> tuple:
    """What the PHY poll could not read (#1032), one defect a decision: a fault taken from an unacknowledged read or
    before register 9 was read, the fault count wrapping, THE REASON judging an unread register or BMSR, a dump
    restarted when asked again, THE OUTCOME at 100 Mb/s judging an unverified advertisement or an unread page, and
    THE REASON misreading a negotiation that agreed."""
    m = mutant
    return (
        m("plat-phy-fault-from-an-unread-status", PHY, FAULT_TAKEN,
          FAULT_TAKEN.replace("\t\tif (v >= 0) {", "\t\tif (true) {")
          .replace("v >= 0 && phy->fault_last", "phy->fault_last"),
          "platboot1", P30, "P30 a fault whose status read is not acknowledged is not counted"),
        m("plat-phy-fault-before-the-port-type", PHY, FAULT_TAKEN,
          FAULT_TAKEN.replace(" &&\n\t\t\t\t\t  phy->multiport != CTRL_PLAT_PHY_PORT_UNREAD;", ";"),
          "platboot1", P30, "P30 a fault before register 9 is read flips nothing"),
        m("plat-phy-fault-count-wraps", PHY, "if (phy->ms_faults != 0xffu) {", "if (true) {", "platboot1", P30,
          "P30 the fault count saturates at 255"),
        m("plat-phy-reason-reads-an-unread-dump", PHY, "\t\tif (d[k] < 0) {", "\t\tif (false) {", "platboot1", P31,
          "P31 a register the dump could not read names no cause"),
        m("plat-phy-reason-reads-an-unread-bmsr", PHY, "\tif (phy->bmsr < 0) {", "\tif (false) {", "platboot1", P31,
          "P31 an unread BMSR names no cause"),
        m("plat-phy-dump-restarted", PHY, DUMP_START, "if (phy->clock != NULL) {", "platboot1",
          "PlatPhy.P32AReadoutAskedAgainMidDumpCompletesOnce", "P32 a dump asked for again goes on where it was"),
        m("plat-phy-outcome-100-unverified", PHY, OUTCOME, OUTCOME.replace("phy->adv == 0u && ", ""),
          "platboot1", P33, "P33 THE OUTCOME counts no restart on an unverified advertisement"),
        # an unacknowledged PHYSR read judged as a resolution (THE RESOLUTION, #1135)
        m("plat-phy-outcome-100-unread-page", PHY,
          "\t\tif (v < 0) {\n\t\t\tnext = CTRL_PLAT_PHY_IDLE;\n\t\t}\n\t\tbreak;\n\tcase CTRL_PLAT_PHY_CONTROL: {",
          "\t\tbreak;\n\tcase CTRL_PLAT_PHY_CONTROL: {", "platboot1", P33, "P33 and owes no restart"),
        # THE REASON where negotiation agreed: 100BASE-TX full duplex in both pages read as none in common, and both
        # 1000BASE-T receivers OK read as still training
        m("plat-phy-reason-misses-the-100-mode", PHY, "if (!gig && (pages & below(phy)) == 0u) {",
          "if (!gig && (pages & 0u) == 0u) {", "platboot1", P34,
          "P34 100BASE-TX full duplex in both pages, the link not up"),
        m("plat-phy-reason-ignores-the-receivers", PHY,
          "return gig && ((uint32_t)d[DUMP_GSTAT] & CTRL_PLAT_PHY_GSTAT_RECEIVERS_OK) != "
          "CTRL_PLAT_PHY_GSTAT_RECEIVERS_OK ?\n"
          "\t\t       \"TRAINING\" :\n\t\t       \"DOWN\";", "return gig ? \"TRAINING\" : \"DOWN\";", "platboot1", P34,
          "P34 1000BASE-T with both receivers OK, the link not up"),
    )


#: THE FULL DUPLEX RULE (ctrl_plat_phy.c, #1032): the rule, and the MAC's speeds it names.
#: THE RESOLUTION's read: the stage after the second BMSR read, PHYSR.
TO_RESOLVED = "CTRL_PLAT_PHY_IDLE : CTRL_PLAT_PHY_RESOLVED;"
NAMED_100 = "(below(phy) != 0u && status == up(CTRL_PLAT_PHY_SPEED_100, 1u))"
HALF_1000 = " ||\n\t\t\t\t  ((uint32_t)d[DUMP_GCTRL] << 2 & (uint32_t)d[DUMP_GSTAT] & CTRL_PLAT_PHY_G_1000_HALF) != 0u;"
P35 = "PlatPhy.P35AHalfDuplexLinkIsAFault"
P42 = "PlatPhy.P42OnlyTheNamedModesArePublishedUp"


def full_duplex_mutants(mutant: type) -> tuple:
    """THE FULL DUPLEX RULE (#1032, decision 2 of 2026-11-30), one defect a decision: a half-duplex link published
    up, refused but never negotiated again, its restart counted as THE OUTCOME's, named NOCOMMON (at 100 and at 1000
    Mb/s), a 100 Mb/s link taken on a MAC that runs at 1000 Mb/s alone, a 10 Mb/s link (resolved()'s word for a
    PHYSR resolving 10BASE-T) taken as a named mode, the word published up at speed code 0 that the gPTP plane's
    shape and the MAC's mode would read apart (P42), and THE RESOLUTION's (#1135)."""
    m = mutant
    return (
        # each plant keeps named() and its parameter in use: a function or parameter left unused fails the build
        # (-Werror), which the campaign counts an escape
        m("plat-phy-half-duplex-published", PHY, JUDGE, JUDGE.replace("if (!named(", "if (false && !named("),
          "platboot1", "PlatPhy.P44AnUnresolvedPhysrIsLinkDown",
          "P44 a PHYSR resolving 1000BASE-T half duplex publishes it down"),
        m("plat-phy-half-duplex-not-negotiated-again", PHY, RULE_OWED, "",
          "platboot1", P35, "P35 and the advertisement is owed again with its restart"),
        # P17's PHY drops register-4 writes behind a 1000 Mb/s MAC: the rule owes the repair's restart, uncounted
        m("plat-phy-full-duplex-counted", PHY, RULE_OWED,
          RULE_OWED.replace("\t\t\t\tphy->adv = CTRL_PLAT_PHY_ADV_OWED | CTRL_PLAT_PHY_ADV_RENEGOTIATE;\n",
                            "\t\t\t\trenegotiate(phy);\n"),
          "platboot1", "PlatPhy.P17TheRepairedAdvertisementIsTheOneInForce",
          "P17 the repair restarts negotiation itself",
          also=(("platboot1", P35, "P35 which THE OUTCOME's count does not take"),)),
        m("plat-phy-reason-half-duplex-as-nocommon", PHY, 'return half ? "HALFDUPLEX" : "NOCOMMON";',
          'return half ? "NOCOMMON" : "NOCOMMON";', "platboot1", P35, "P35 THE REASON names it HALFDUPLEX"),
        m("plat-phy-reason-misses-1000-half-duplex", PHY, HALF_1000, ";", "platboot1", P35,
          "P35 a 1000BASE-T half-duplex negotiation is HALFDUPLEX"),
        m("plat-phy-full-duplex-ignores-the-mac", PHY, NAMED_100, NAMED_100.replace("below(phy) != 0u", "phy != NULL"),
          "platboot1", P35, "P35 a 100BASE-TX link on a 1000 Mb/s MAC is published down"),
        m("plat-phy-10-full-duplex-named", PHY, NAMED_100,
          NAMED_100.replace("status == up(CTRL_PLAT_PHY_SPEED_100, 1u)",
                            "(status == up(CTRL_PLAT_PHY_SPEED_100, 1u) || status == up(CTRL_PLAT_PHY_SPEED_10, 1u))"),
          "platboot1", P42, "P42 every word published is link down (0), 1000BASE-T or 100BASE-TX full duplex"),
        # THE RESOLUTION (#1135): PHYSR's speed not read, every link resolved at 100 Mb/s; its resolved and link
        # bits not required; or PHYSR not read at all (the poll's stages as before it)
        m("plat-phy-resolution-speed-unread", PHY, SPEED_CODE, "(CTRL_PLAT_PHY_SPEED_100 << CTRL_PLAT_PHY_SPEED_LSB)",
          "platboot1", "Phy.L10NoLinkBelow100MbsCarriesAReservation",
          "L10 10BASE-T negotiated, every restart lost: a 10 Mb/s link is never published up",
          also=(("platboot1", P43, "P43 100BASE-TX full duplex is published only on a link negotiated at it"),)),
        m("plat-phy-resolution-unresolved", PHY,
          "(kept & CTRL_PLAT_PHY_RTL_RESOLVED) == CTRL_PLAT_PHY_RTL_RESOLVED ?", "(kept & 0u) == 0u ?", "platboot1",
          "PlatPhy.P44AnUnresolvedPhysrIsLinkDown", "P44 a PHYSR that has not resolved the link publishes it down"),
        m("plat-phy-resolution-unread", PHY, TO_RESOLVED, "CTRL_PLAT_PHY_IDLE : CTRL_PLAT_PHY_CONTROL;", "platboot1",
          "PlatPhy.P4ResolvedModesAreTheReleases", "P4 the release's registers in order, PHYSR after BMSR"),
        # THE CAPABILITY: 1000BASE-T full duplex taken whatever the extended status read, or on a PHY without one
        m("plat-phy-capability-ignored", PHY, "able = (u & CTRL_PLAT_PHY_ESTAT_1000T_FULL) != 0u;", "able = true;",
          "platboot1", P45, "P45 1000BASE-T full duplex is never published on a PHY with an extended status offering"),
        m("plat-phy-capability-unread", PHY, "if (!named(phy, status, able)) {",
          "if (!named(phy, status, able || stage == CTRL_PLAT_PHY_CONTROL)) {", "platboot1", P45,
          "P45 1000BASE-T full duplex is never published on a PHY without the extended capability"),
        m("plat-phy-board-capability-ignored", PHY, "if (phy->bus.mac_100 != 0u &&\n",
          "if (false &&\n", "platboot1", "PlatPhy.MissingBoardCapabilityKeepsLinkDown",
          "inconsistent capability on established gigabit link"),
        m("plat-phy-rate-from-one-read", PHY, "status != 0u && status != phy->published",
          "status != 0u && false", "platboot1", "PlatPhy.ChangedPagesRequireASecondResolution",
          "one changed resolution cannot select the MAC speed"),
    )


#: THE RATE FLOOR (ctrl_plat_phy.c, #1135): a 10/100 PHY's advertisement, register 4 alone, and its links.
TO_ABILITY = "\t\tnext = phy->gigabit ? CTRL_PLAT_PHY_ADV_ABILITY : CTRL_PLAT_PHY_ADV_LOCAL;\n"
GIGABIT = "\t\t\tphy->gigabit = (u & CTRL_PLAT_PHY_ESTAT_1000T_FULL) != 0u;\n"
LOCAL_ALONE = "stage == CTRL_PLAT_PHY_ADV_LOCAL) {\n\t\t\tnext = CTRL_PLAT_PHY_ADV_CONTROL;\n"
VERIFIED_ALONE = "\t\t\tif (v >= 0 && advertised(phy, u, 0u)) {\n"
SET_ALONE = "\t\t} else if (!phy->gigabit) {\n\t\t\tnext = CTRL_PLAT_PHY_ADV_SET_LOCAL;\n"
P12 = "PlatPhy.P12A10100PhyAdvertises100FullAlone"
P43 = "PlatPhy.P43NoLinkBelow100MbsIsPublished"
P45 = "PlatPhy.P45TheCapabilityReadNowBoundsTheResolvedSpeed"
L10 = "Phy.L10NoLinkBelow100MbsCarriesAReservation"


def rate_floor_mutants(mutant: type) -> tuple:
    """THE RATE FLOOR (#1135), one defect a decision: a 10/100 PHY never written, with or without the extended
    capability (the round before the floor), taken as gigabit on 1000BASE-T half duplex alone, advertising nothing
    below 1000 Mb/s, never verified, verified by an unread read-back, its agreed mode missed by THE REASON, reading or
    writing register 9, read for THE PREFERENCE's fault, its forced mode published, and THE FULL DUPLEX RULE left to
    the gigabit PHY, so a 10 Mb/s link a dropped write leaves is published up and carries a reservation."""
    m = mutant
    return (
        m("plat-phy-mii-unwritten", PHY, TO_ABILITY, TO_ABILITY.replace(": CTRL_PLAT_PHY_ADV_LOCAL;", ": next;"),
          "platboot1", P12, "P12 a PHY without BMSR's extended capability writes register 4"),
        m("plat-phy-10-100-unwritten", PHY, GIGABIT, GIGABIT + "\t\t\tnext = phy->gigabit ? next : phy->resume;\n",
          "platboot1", P12, "P12 a PHY without 1000BASE-T full duplex ability writes register 4"),
        m("plat-phy-half-gigabit-taken", PHY, GIGABIT, GIGABIT.replace("1000T_FULL", "1000T"), "platboot1", P12,
          "P12 a PHY without 1000BASE-T full duplex ability: no 9 written",
          also=(("platboot1", P43, "P43 register 9 is never written"),)),
        m("plat-phy-10-100-advertises-nothing", PHY, BELOW, BELOW.replace(" || !phy->gigabit", ""), "platboot1", P12,
          "P12 a PHY without BMSR's extended capability writes register 4 with 100BASE-TX full duplex alone",
          also=(("platboot1", P43, "P43 the sweep publishes 100BASE-TX full duplex up"),)),
        m("plat-phy-10-100-unverified", PHY, VERIFIED_ALONE, "\t\t\tif (v >= 0 && false) {\n", "platboot1", P12,
          "P12 the advertisement verified"),
        m("plat-phy-10-100-unread-check-verified", PHY, VERIFIED_ALONE,
          "\t\t\tif (v < 0 || advertised(phy, u, 0u)) {\n", "platboot1",
          "PlatPhy.P16AnUnacknowledgedReadWritesNothing",
          "P16 a 10/100 PHY's read-back unacknowledged verifies nothing"),
        m("plat-phy-reason-misses-the-10-100-mode", PHY, "if (!gig && (pages & below(phy)) == 0u) {",
          "if (!gig && (phy->bus.mac_100 == 0u || (pages & below(phy)) == 0u)) {", "platboot1", P34,
          "P34 a 10/100 PHY, 100BASE-TX full duplex in both pages"),
        m("plat-phy-10-100-reads-register-9", PHY, LOCAL_ALONE, LOCAL_ALONE.replace("ADV_CONTROL", "ADV_GIG"),
          "platboot1", P12,
          "P12 register 4 read, written and read back, register 0 restarted, PHYSR, and no ability read",
          also=(("platboot1", P43, "P43 register 9 is never written, and without the extended capability"),)),
        m("plat-phy-10-100-writes-register-9", PHY, SET_ALONE, "\t\t} else if (false) {\n\t\t\tnext = 0u;\n",
          "platboot1", P43, "P43 register 9 is never written"),
        m("plat-phy-fault-read-on-10-100", PHY, FAULT_READ, FAULT_READ.replace("phy->gigabit", "true"), "platboot1",
          P43, "P43 register 9 is never written, and without the extended capability neither 9, 10 nor 15 is read"),
        m("plat-phy-forced-on-10-100", PHY, FORCED, FORCED.replace("v >= 0 && ", "v >= 0 && phy->gigabit && "),
          "platboot1", P23, "P23 a 10/100 PHY's forced mode is published down",
          also=(("platboot1", "PlatPhy.P43NoLinkBelow100MbsIsPublished",
                 "P43 100BASE-TX full duplex is published only on a link negotiated at it"),)),
        m("plat-phy-full-duplex-on-gigabit-alone", PHY, JUDGE,
          JUDGE.replace("if (!named(", "if (phy->gigabit && !named("),
          "platboot1", L10,
          "L10 10BASE-T negotiated: a 10 Mb/s link is never published up",
          also=(("platboot1", L10, "L10 10BASE-T negotiated: SRP sends no MRPDU, no reservation"),
                ("platboot1", P43, "P43 every word published is link down (0) or 100BASE-TX full duplex"))),
    )
