#!/usr/bin/env python3
# SPDX-License-Identifier: (GPL-2.0 OR MIT)
"""Drive the firmware's bit-bang transactions and kill a missing publisher.

The boot-path arms boot the whole firmware in the host harness's PHY build
and grade what reaches the link-status CSR on each path (#70): the shipping
boot and the persistence-disabled one must publish the peer's link at least
every 250 ms while the console idles, and a boot that failed the CSR identity
check must not touch the MDIO pins at all.
"""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import os
from pathlib import Path
import re
import subprocess
import tempfile

import test_nvm_firmware as nvm

#: the planted startup states, as test_disabled_writer.py plants them
SHAPE_OFF = ("return count == NVM_N_REC && bytes == NVM_AREA_RAW &&",
             "return 0 && count == NVM_N_REC && bytes == NVM_AREA_RAW &&")
IDENTITY_OFF = ("if (id != MILAN_ID_MAGIC) {", "if (1) {")
#: (label, plant, the firmware's line that proves the path was reached,
#: whether the link must be published)
BOOT_PATHS = (
    ("shipping", None, "walk done=1", True),
    ("persistence disabled", SHAPE_OFF, "persistence disabled", True),
    ("identity mismatch", IDENTITY_OFF, "CSR identity mismatch", False),
)
#: the console idle after the boot, and the publication period it must keep
IDLE_MS = 1000
PUBLICATION_MS = 250
#: the peer's 1000BASE-T full duplex, as phy_resolved_status() encodes it
GIGABIT_FULL = 13
#: builds and runs at once: the CPUs this process may use
JOBS = len(os.sched_getaffinity(0))
PHY_RE = re.compile(r"HOST phy at=(\w+) transfers=(\d+) publishes=(\d+) status=(\d+)")

#: the defects the boot-path arms must catch, each planted into a copy, and
#: the words of the finding that must name it
BOOT_MUTANTS = {
    # the heartbeat as at dev 1e80128f: the poll behind the writer's gate
    "phy_behind_the_writer": (
        "\tif (!nvm_started) {\n\t\tif (phy_live)\n\t\t\tphy_link_tick(gettime_ns());\n"
        "\t\treturn;\n\t}\n",
        "\tif (!nvm_started)\n\t\treturn;\n",
        "PHY boot path persistence disabled: the link-status CSR holds 0"),
    # the persistence-disabled path returning without the console idle hook
    "disabled_path_no_idle_hook": (
        "\t\t/* The console still services the PHY link on this path; the\n"
        "\t\t * writer behind the hook is never admitted (nvm_started 0). */\n"
        "\t\tset_idle_hook(nvm_service);\n", "",
        "PHY boot path persistence disabled: 0 publication(s) in 1000 ms of console idle"),
    # the poll never armed: only an admitted writer's path polls the PHY
    "phy_never_armed": ("\tphy_live = 1;\n", "",
                        "PHY boot path persistence disabled: the link-status CSR holds 0"),
    # the poll taken off the admitted writer's path, the shipping one
    "phy_off_the_writer_path": ("\tnow = gettime_ns();\n\n\tphy_link_tick(now);\n",
                                "\tnow = gettime_ns();\n\n",
                                "PHY boot path shipping: the link-status CSR holds 0"),
    # the poll without its identity guard: the dispatch hook bit-bangs the
    # pins of a fabric that failed its CSR identity check
    "phy_unguarded": (
        "\t\tif (phy_live)\n\t\t\tphy_link_tick(gettime_ns());\n",
        "\t\tphy_link_tick(gettime_ns());\n",
        "PHY boot path identity mismatch: "),
}

#: the PHY init's advertisement and restart writes, as milan_baremetal.c spells them
ADVERTISEMENT_WRITES = ("\tphy_mdio_write(9, ((unsigned int)gigabit & PHY_GBCR_MASTER_SLAVE) |\n"
                        "\t\t       PHY_GBCR_1000_FULL);\n"
                        "\tphy_mdio_write(4, (unsigned int)advertisement &\n"
                        "\t\t       ~(PHY_ANAR_BELOW_GIGABIT | PHY_ANAR_RESERVED));\n")
RESTART_WRITE = ("\tphy_mdio_write(0, ((unsigned int)control | PHY_BMCR_AN_ENABLE |\n"
                 "\t\t\t   PHY_BMCR_AN_RESTART) &\n"
                 "\t\t       ~(PHY_BMCR_RESET | PHY_BMCR_ISOLATE));\n")
#: the PHY init's check that its three reads were acknowledged
READ_GUARD = "\tif (advertisement < 0 || gigabit < 0 || control < 0)\n\t\treturn 0;\n"
#: the register 4 and register 9 values the PHY init writes, as it spells them
REGISTER_4_VALUE = ("(unsigned int)advertisement &\n"
                    "\t\t       ~(PHY_ANAR_BELOW_GIGABIT | PHY_ANAR_RESERVED)")
REGISTER_9_KEEP = "((unsigned int)gigabit & PHY_GBCR_MASTER_SLAVE) |"
#: the register 0 value the PHY init writes, as it spells it
REGISTER_0_VALUE = ("((unsigned int)control | PHY_BMCR_AN_ENABLE |\n"
                    "\t\t\t   PHY_BMCR_AN_RESTART) &\n"
                    "\t\t       ~(PHY_BMCR_RESET | PHY_BMCR_ISOLATE)")
#: #840: each kept field the peer grades: its register, its bits and the
#: assertion that grades it. The init's other pass-through bits in registers
#: 4 and 0 are unmodified by construction and not graded.
KEPT_FIELDS = ((4, range(0, 5), "selector_kept"),
               (4, range(10, 12), "pause_bits_kept"),
               (9, range(10, 13), "master_slave_kept"),
               (0, range(11, 12), "power_down_kept"),
               (0, range(14, 15), "loopback_kept"))


def kept_bit_mutants() -> dict[str, tuple[str, str, str]]:
    """Each bit of a graded field forced on and dropped, one mutant each: a keep is an identity."""
    mutants = {}
    for register, bits, assertion in KEPT_FIELDS:
        for bit in bits:
            mask = f"0x{1 << bit:04x}u"
            if register == 9:
                forced = (REGISTER_9_KEEP, f"{REGISTER_9_KEEP} {mask} |")
                dropped = (REGISTER_9_KEEP, REGISTER_9_KEEP.replace("MASTER_SLAVE)", f"MASTER_SLAVE & ~{mask})"))
            else:
                value = REGISTER_4_VALUE if register == 4 else REGISTER_0_VALUE
                forced = (value, f"{mask} | ({value})")
                dropped = (value, value.replace("~(", f"~({mask} | "))
            mutants[f"force-bit-{register}.{bit}"] = (*forced, assertion)
            mutants[f"drop-bit-{register}.{bit}"] = (*dropped, assertion)
    return mutants


#: #840: the PHY init defects the pin-level peer must catch, each planted into
#: a copy of the firmware, and the assertion that must name it
ADVERTISEMENT_MUTANTS = {
    # register 4 keeps 100BASE-TX and 100BASE-TX full duplex (bits 7 and 8)
    "advertise-100base-tx": ("#define PHY_ANAR_BELOW_GIGABIT 0x03e0u",
                             "#define PHY_ANAR_BELOW_GIGABIT 0x0260u",
                             "no_100base_tx_advertised"),
    # register 4 keeps 10BASE-T and 10BASE-T full duplex (bits 5 and 6)
    "advertise-10base-t": ("#define PHY_ANAR_BELOW_GIGABIT 0x03e0u",
                           "#define PHY_ANAR_BELOW_GIGABIT 0x0380u",
                           "no_10base_t_advertised"),
    # register 4 keeps 100BASE-T4 (bit 9)
    "advertise-100base-t4": ("#define PHY_ANAR_BELOW_GIGABIT 0x03e0u",
                             "#define PHY_ANAR_BELOW_GIGABIT 0x01e0u",
                             "no_100base_t4_advertised"),
    # register 9 keeps 1000BASE-T half duplex (bit 8)
    "advertise-1000base-t-half": ("#define PHY_GBCR_1000_FULL 0x0200u",
                                  "#define PHY_GBCR_1000_FULL 0x0300u",
                                  "no_gigabit_half_duplex_advertised"),
    # register 9 loses 1000BASE-T full duplex (bit 9)
    "no-1000base-t-full": ("PHY_GBCR_MASTER_SLAVE) |\n\t\t       PHY_GBCR_1000_FULL);",
                           "PHY_GBCR_MASTER_SLAVE));",
                           "gigabit_full_duplex_advertised"),
    # the advertisement written without the auto-negotiation restart
    "no-restart": (RESTART_WRITE, "\t(void)control;\n", "auto_negotiation_restarted"),
    # the restart moved ahead of the advertisement it must apply
    "restart-first": (ADVERTISEMENT_WRITES + RESTART_WRITE, RESTART_WRITE + ADVERTISEMENT_WRITES,
                      "restart_after_advertisement"),
    # a register written from a read that was not acknowledged
    "write-unread": (READ_GUARD, "", "no_write_before_its_read"),
    # register 4 written from a read that was not acknowledged
    "nak-reg4-not-checked": (READ_GUARD, READ_GUARD.replace("advertisement < 0 || ", ""),
                             "no_write_before_its_register_4_read"),
    # register 0 written from a read that was not acknowledged
    "nak-reg0-not-checked": (READ_GUARD, READ_GUARD.replace(" || control < 0", ""),
                             "no_write_before_its_register_0_read"),
    # the advertisement written though the ability read was not acknowledged
    "write-unread-ability": ("\tif (extended < 0)\n\t\treturn 0;\n", "",
                             "no_write_before_its_ability_read"),
    # the advertisement and its restart repeated on every poll
    "advertise-every-poll": ("\tif (!phy_advertised && bmsr >= 0)\n"
                             "\t\tphy_advertised = phy_advertise_gigabit_only((unsigned int)bmsr);\n",
                             "\tif (bmsr >= 0)\n"
                             "\t\tphy_advertised = phy_advertise_gigabit_only((unsigned int)bmsr);\n",
                             "advertised_once"),
    # THE RATE FLOOR (#1135): a PHY without the extended-status register
    # (IEEE 802.3-2022 22.2.4.2.16), the 10/100 PHY of an MII build, left
    # with its own advertisement, 10BASE-T in it, as before the floor
    "10-100-unwritten-without-extended-status": (
        "\tif (!(bmsr & PHY_BMSR_EXTENDED))\n\t\treturn phy_advertise_100_full_only();\n",
        "\tif (!(bmsr & PHY_BMSR_EXTENDED))\n\t\treturn 1;\n",
        "register_4_100_full_alone_without_extended_status"),
    # a PHY whose register 15 lacks 1000BASE-T full duplex (22.2.4.4.3),
    # left with its own advertisement
    "10-100-unwritten-without-1000base-t-full": (
        "\tif (!(extended & PHY_ESTATUS_1000_FULL))\n\t\treturn phy_advertise_100_full_only();\n",
        "\tif (!(extended & PHY_ESTATUS_1000_FULL))\n\t\treturn 1;\n",
        "register_4_100_full_alone_without_1000base_t_full_ability"),
    # the ability gate on 1000BASE-T half duplex (bit 15.12), not full
    # (15.13): that PHY's register 9 written as a gigabit PHY's
    "gate-on-1000base-t-half": ("#define PHY_ESTATUS_1000_FULL 0x2000u",
                                "#define PHY_ESTATUS_1000_FULL 0x1000u",
                                "register_4_100_full_alone_without_1000base_t_full_ability"),
    # a 10/100 PHY's register 15 read again by the PHY init on every poll
    "ability-reread-every-poll": (
        "\tif (!(extended & PHY_ESTATUS_1000_FULL))\n\t\treturn phy_advertise_100_full_only();\n",
        "\tif (!(extended & PHY_ESTATUS_1000_FULL))\n\t\treturn phy_advertise_100_full_only() && 0;\n",
        "ability_read_once"),
    # the 10/100 init keeps 10BASE-T, 100BASE-TX half duplex and 100BASE-T4
    "10-100-advertises-10base-t": (
        "~(PHY_ANAR_BELOW_GIGABIT | PHY_ANAR_RESERVED)) |\n\t\t       PHY_ANAR_100_FULL);",
        "~(PHY_ANAR_RESERVED)) |\n\t\t       PHY_ANAR_100_FULL);",
        "register_4_100_full_alone_without_extended_status"),
    # the 10/100 init without its auto-negotiation restart
    "10-100-no-restart": (
        "\tphy_mdio_write(0, ((unsigned int)control & ~(PHY_BMCR_RESET | PHY_BMCR_ISOLATE)) | PHY_BMCR_AN_ENABLE |\n"
        "\t\t       PHY_BMCR_AN_RESTART);\n",
        "\t(void)control;\n", "restarted_without_extended_status"),
    # the 10/100 init writing from a read that was not acknowledged
    "10-100-write-unread": ("\tif (advertisement < 0 || control < 0)\n\t\treturn 0;\n", "",
                            "no_10_100_write_before_its_read"),
    # a forced mode resolved from its pages, as before the rescope (#1135)
    "forced-published": ("\tif (control < 0 || !(control & PHY_BMCR_AN_ENABLE) || !(bmsr & PHY_BMSR_AN_DONE))\n",
                         "\tif (control < 0 || !(bmsr & PHY_BMSR_AN_DONE))\n",
                         "forced_100_is_link_down"),
    # THE RESOLUTION (#1135): the capability's word published without the
    # vendor status register's agreement
    "resolution-ignored": ("\treturn phy_vendor_resolved() == able ? able : 0u;\n",
                           "\treturn (void)phy_vendor_resolved(), able;\n", "no_link_without_1000base_t"),
    # THE CAPABILITY ignored: any full-duplex resolution taken, whatever the
    # PHY's ability as this poll read it
    "capability-ignored": ("\treturn phy_vendor_resolved() == able ? able : 0u;\n",
                           "\treturn (void)able, phy_vendor_resolved();\n", "gigabit_100_is_link_down"),
    # an unacknowledged capability read taken as a 10/100 PHY's
    "capability-unread-assumed": ("\t\tif (extended < 0)\n\t\t\treturn 0;\n",
                                  "\t\tif (extended < 0)\n\t\t\textended = 0;\n",
                                  "unreadable_capability_is_link_down"),
    # the RTL8211E's PHYSR taken without its full duplex bit
    "resolution-any-duplex": ("#define PHY_RTL_RESOLVED_FULL 0x2c00u", "#define PHY_RTL_RESOLVED_FULL 0x0c00u",
                              "negotiated_half_is_link_down"),
    # the RTL8211E's PHYSR taken as 100 Mb/s at any speed below 1000
    "resolution-speed-ignored": ("((unsigned int)status >> 14) == 1u ? 11u : 0u;", "11u;",
                                 "negotiated_10_is_link_down"),
    # the DP83848's PHYSTS not read
    "resolution-ti-unread": ("\t\treturn status >= 0 && ((unsigned int)status & 7u) == PHY_TI_100_FULL ? 11u : 0u;\n",
                             "\t\t(void)status;\n\t\treturn 11u;\n", "lost_restart_10_is_link_down"),
    # a negotiated half-duplex link published up, as before the rescope
    "negotiated-half-published": ("\treturn phy_vendor_resolved() == able ? able : 0u;\n",
                                  "\treturn phy_vendor_resolved() == able ? able :\n"
                                  "\t       (((unsigned int)phy_mdio_read(4) & (unsigned int)phy_mdio_read(5)"
                                  " & 0x80u) ? 3u : 0u);\n",
                                  "negotiated_half_is_link_down"),
    # THE ADVERTISEMENT's read-back skipped
    "verify-10-100-skipped": ("\tphy_verify(4, PHY_ANAR_BELOW_GIGABIT, PHY_ANAR_100_FULL);\n", "",
                              "lost_write_logged_not_verified"),
    "verify-gigabit-skipped": ("\tphy_verify(9, PHY_GBCR_1000_FULL | 0x0100u, PHY_GBCR_1000_FULL);\n", "",
                               "lost_gigabit_write_logged_not_verified"),
    # register 4 never written
    "no-register-4-write": ("\tphy_mdio_write(4, (unsigned int)advertisement &\n"
                            "\t\t       ~(PHY_ANAR_BELOW_GIGABIT | PHY_ANAR_RESERVED));\n",
                            "\t(void)advertisement;\n", "no_10base_t_advertised"),
    # register 4 loses its pause bits 10 and 11 (Table 28B-2), which it keeps
    "clear-pause-bits": ("#define PHY_ANAR_BELOW_GIGABIT 0x03e0u",
                         "#define PHY_ANAR_BELOW_GIGABIT 0x0fe0u", "pause_bits_kept"),
    # register 4 keeps reserved bit 14 (Table 28-2) as read
    "keep-reserved-bit-14": ("#define PHY_ANAR_RESERVED 0x4000u",
                             "#define PHY_ANAR_RESERVED 0x0000u", "reserved_bit_14_cleared"),
    # register 9 drops its MASTER-SLAVE bits 12 to 10 (Table 40-3), which it keeps
    "drop-master-slave": ("((unsigned int)gigabit & PHY_GBCR_MASTER_SLAVE) |",
                          "(0u * (unsigned int)gigabit) |", "master_slave_kept"),
    # register 9 keeps its test-mode bits 15 to 13 as read
    "keep-test-mode": ("#define PHY_GBCR_MASTER_SLAVE 0x1c00u",
                       "#define PHY_GBCR_MASTER_SLAVE 0xfc00u", "test_mode_cleared"),
    # the restart keeps reset (bit 0.15) as read
    "restart-keeps-reset": ("~(PHY_BMCR_RESET | PHY_BMCR_ISOLATE));", "~(PHY_BMCR_ISOLATE));",
                            "reset_cleared"),
    # the restart keeps isolate (bit 0.10) as read
    "restart-keeps-isolate": ("~(PHY_BMCR_RESET | PHY_BMCR_ISOLATE));", "~(PHY_BMCR_RESET));",
                              "isolate_cleared"),
    # the restart leaves auto-negotiation disabled (bit 0.12) as read
    "no-auto-negotiation-enable": ("((unsigned int)control | PHY_BMCR_AN_ENABLE |\n",
                                   "((unsigned int)control |\n", "auto_negotiation_enabled"),
    # register 4 always written with both pause bits set
    "force-pause-on": (REGISTER_4_VALUE, f"0x0c00u | ({REGISTER_4_VALUE})", "pause_bits_kept"),
    # register 9 always written with manual MASTER-SLAVE, overriding automatic resolution
    "force-manual-master": (REGISTER_9_KEEP, f"{REGISTER_9_KEEP} 0x1c00u |", "master_slave_kept"),
    # register 9 always written with bit 12, manual configuration, set
    "force-manual-config-only": (REGISTER_9_KEEP, f"{REGISTER_9_KEEP} 0x1000u |", "master_slave_kept"),
    **kept_bit_mutants(),
}


def phy_csr(work: Path) -> None:
    """The stub CSR header with the MDIO path compiled in, ahead of the stubs'."""
    (work / "generated").mkdir(parents=True, exist_ok=True)
    (work / "generated/csr.h").write_text(
        f'#include "{nvm.STUBS / "generated/csr.h"}"\n'
        '#define CSR_MILAN_MAC_PHY_MDIO_W_ADDR 1\n')


def boot(shape: nvm.Bench, work: Path, text: str) -> str:
    """Compile `text` with the PHY peer for `shape`'s constants, boot it, idle the console; its transcript."""
    phy_csr(work)
    header = (shape.work / "generated/soc.h").read_text()
    binary = nvm.compile_bench(work, text, header, ("-DNVM_HOST_PHY",))
    return nvm.run(replace(shape, binary=binary, work=work), "--boot", "--uart", "milan_status",
                   "--idle-ms", str(IDLE_MS))[0]


def boot_path_findings(shape: nvm.Bench, work: Path, source: str) -> list[str]:
    """Boot each path, idle the console, and grade the link-status CSR."""
    findings = []
    texts = []
    for label, plant, _, _ in BOOT_PATHS:
        if plant and source.count(plant[0]) != 1:
            raise RuntimeError("PHY boot-path anchor changed: " + label)
        texts.append(source.replace(*plant) if plant else source)
    with ThreadPoolExecutor(JOBS) as pool:
        raws = list(pool.map(lambda path, text: boot(shape, work / path[0].replace(" ", "-"), text),
                             BOOT_PATHS, texts))
    for (label, _, reached, published), raw in zip(BOOT_PATHS, raws, strict=True):
        if reached not in raw:
            raise RuntimeError("PHY boot-path precondition was not reached: " + label)
        phy = {at: tuple(int(v) for v in rest) for at, *rest in PHY_RE.findall(raw)}
        transfers, publishes, status = phy["end"]
        idle = publishes - phy["boot"][1]
        if published and status != GIGABIT_FULL:
            findings.append(f"PHY boot path {label}: the link-status CSR holds {status}, "
                            f"not the peer's 1000BASE-T full duplex ({GIGABIT_FULL})")
        if published and idle < IDLE_MS // PUBLICATION_MS:
            findings.append(f"PHY boot path {label}: {idle} publication(s) in {IDLE_MS} ms "
                            f"of console idle, fewer than one per {PUBLICATION_MS} ms")
        if not published and (transfers or publishes):
            findings.append(f"PHY boot path {label}: {transfers} MDIO transfer(s) and "
                            f"{publishes} publication(s) on a fabric that failed its identity check")
        print(f"PHY_BOOT {label}: transfers={transfers} publishes={publishes} "
              f"idle_publishes={idle} status={status}")
    return findings


def boot_path_self_test(shape: nvm.Bench, work: Path, source: str) -> list[str]:
    """Each planted boot-path defect must be caught by its named finding."""
    findings = []
    for name, (old, new, words) in BOOT_MUTANTS.items():
        if source.count(old) != 1:
            findings.append(f"PHY boot-path mutant {name}: the plant no longer matches the firmware")
            continue
        got = boot_path_findings(shape, work / name, source.replace(old, new))
        named = [item for item in got if item.startswith(words)]
        if named:
            print(f"PHY_BOOT_MUTANT {name}: caught by {named[0]}")
        else:
            findings.append(f"PHY boot-path mutant {name} escaped {words!r}; findings: {got}")
    return findings


def drive(work: Path, text: str) -> subprocess.CompletedProcess:
    """Compile the PHY driver with the firmware `text` in `work`, a folder of its own, and run it."""
    phy_csr(work)
    (work / "milan_baremetal.c").write_text(text)
    subprocess.run(["gcc", "-std=gnu11", "-O1", "-Wall", "-Wextra", "-Werror", "-Wno-format",
                    "-ffunction-sections", "-fdata-sections", "-Wl,--gc-sections",
                    f"-I{work}", f"-I{work.parent}", f"-I{nvm.STUBS}",
                    str(Path(__file__).with_name("phy_host.c")), "-o", str(work / "phy")],
                   check=True, timeout=120)
    return subprocess.run([str(work / "phy")], capture_output=True, text=True, timeout=120)


def main() -> None:
    """Compile the product translation with a pin-level peer and unchanged policy."""
    source = nvm.FIRMWARE.read_text()
    with tempfile.TemporaryDirectory(prefix="milan-phy-") as temporary:
        work = Path(temporary)
        shape = nvm.make_bench(nvm.ROOT / "configs/endstation_ax7101_1x1_tdm8.yaml", work, source)
        texts = {}
        for mutant in ("none", "no-publish", "defer-recovery", "late-sample", "ack-ignored",
                       *ADVERTISEMENT_MUTANTS):
            text = nvm.FENCE_RE.sub("(void)0;", source)
            if mutant in ADVERTISEMENT_MUTANTS:
                anchor, plant, _ = ADVERTISEMENT_MUTANTS[mutant]
                if text.count(anchor) != 1:
                    raise RuntimeError(mutant + " mutation anchor is not unique")
                text = text.replace(anchor, plant)
            elif mutant == "no-publish":
                anchor = "\tmilan_mac_link_status_write(status);"
                if text.count(anchor) != 1:
                    raise RuntimeError("publisher mutation anchor is not unique")
                text = text.replace(anchor, "\t(void)status;")
                text = text.replace("milan_mac_link_status_write(0);", "(void)0;")
            elif mutant == "ack-ignored":
                anchor = "return ack ? -1 : (int)value;"
                if text.count(anchor) != 1:
                    raise RuntimeError("acknowledgement mutation anchor is not unique")
                text = text.replace(anchor, "(void)ack; return (int)value;")
            elif mutant == "late-sample":
                anchor = ("\tvalue = milan_mac_phy_mdio_r_read() & 1u;\n"
                          "\tmilan_mac_phy_mdio_w_write(pins | PHY_MDC);\n\tcdelay(32);")
                if text.count(anchor) != 1:
                    raise RuntimeError("phase mutation anchor is not unique")
                text = text.replace(anchor,
                                    "\tmilan_mac_phy_mdio_w_write(pins | PHY_MDC);\n"
                                    "\tcdelay(32);\n\tvalue = milan_mac_phy_mdio_r_read() & 1u;")
            elif mutant == "defer-recovery":
                anchor = ("\tif (bmsr >= 0 && !(bmsr & PHY_BMSR_LINK) && (phy_published & 1u)) {\n"
                          "\t\tmilan_mac_link_status_write(0);\n"
                          "\t\tphy_published = 0;\n\t}\n")
                if text.count(anchor) != 1:
                    raise RuntimeError("recovery mutation anchor is not unique")
                text = text.replace(anchor, "")
            texts[mutant] = text
        with ThreadPoolExecutor(JOBS) as pool:
            results = list(pool.map(lambda mutant: drive(work / mutant, texts[mutant]), texts))
        for mutant, result in zip(texts, results, strict=True):
            if mutant == "none":
                if result.returncode or "PHY_OK" not in result.stdout:
                    raise RuntimeError(result.stdout + result.stderr)
                print(result.stdout, end="")
            else:
                # A late sample first corrupts the poll's register 1 read, so
                # the PHY init sees no extended status and writes nothing:
                # the first advertisement property graded names it (#840).
                expected = ("publishes > before" if mutant == "no-publish" else
                            "no_10base_t_advertised" if mutant == "late-sample" else
                            ADVERTISEMENT_MUTANTS[mutant][2] if mutant in ADVERTISEMENT_MUTANTS else
                            "status_word == expected")
                if result.returncode == 0 or f"Assertion `{expected}' failed" not in result.stderr:
                    raise RuntimeError(mutant + " escaped its named assertion " + expected)
                print("PHY_MUTANT " + mutant + ": caught by " + expected)
        findings = boot_path_findings(shape, work / "boot", source)
        if findings:
            raise RuntimeError("; ".join(findings))
        findings = boot_path_self_test(shape, work / "boot-mutants", source)
        if findings:
            raise RuntimeError("; ".join(findings))
        print("PHY_BOOT_OK: every boot path past the identity check publishes the link")


if __name__ == "__main__":
    main()
