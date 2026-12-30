#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Defects that the bench must catch: each is planted in a copy of the sources, and the limit it names must break. A few
changes that the protocol allows are planted too: with them every limit must hold. Then records that the table must
refuse.

    mutants.py [--jobs N] [--only NAME ...]    exit 0 when all of that is so
    mutants.py --list

`make mutants` runs `figures.py check` first, so the limits are known to hold on the clean sources.
"""

import argparse
import fcntl
import functools
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import figures

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent.parent
sys.path.insert(0, str(REPO / "scripts"))
import mutant_stage  # noqa: E402

PLANE = "hdl/ieee8021as/gptp_plane/"
SHADOW = PLANE + "KL_gptp_shadow.sv"
TXRET = PLANE + "KL_gptp_txret.sv"
ENGINE = "gptp-processor/hdl/top/KL_gptp_engine.sv"
UCODE = "gptp-processor/hdl/ucode/gen_gptp_ucode.py"
SUITE = "tb/verilator/gptp_ab/"
TIMER = "gptp-processor/hdl/common/KL_gptp_timer.sv"
VALIDITY = "hdl/ieee8021as/ptp_timestamp/KL_ptp_clock_validity.sv"


@dataclass(frozen=True)
class Plant:
    """A change: its edits, each a file and the text that another replaces there, and the limit that must break."""
    name: str
    run: tuple[str, ...]
    figure: str | None  # None: the protocol allows it, and no limit may break
    edits: tuple[tuple[str, str, str], ...]


#: a frame's fields in the microcode: domain and flags with half of the correction, then its other half and 4 octets
FIELDS = '    else:\n        p.emit("BFLD", ra=0, fmt=FMT_Q)\n        p.emit("BFLD", ra=0, fmt=FMT_Q)\n'
FOLLOW_UP_RATE = '(802.1AS-2011 10.2.8.2.1 i), 11.4.4.3.6)\n    p.emit("BFLD", ra=0, fmt=FMT_D)'
ANSWER_FOLLOW_UP = "    e_hdr(p, 0xA, RA, 0x7F, 54)\n"
ANSWER_TO = '    e_ts_fields(p, RTS0)\n    p.emit("RDST", rd=RB, imm=RG_SCR | S_RQCID, fmt=FMT_Q)\n'
DROP = "if (pev_valid_w && (evq_full_w || ann_reject_w))\n        ev_drop_r <= ev_drop_r + 16'd1;"
DEPARTURE = "assign res_ns_w = res_ok_w ? (cap_phc_r - net_ns_w) : 64'd0;"
STAMPED = "assign res_ok_w = resolve_w &"
SYNC_NUMBER = '"--sync-seq-seed", type=lambda s: int(s, 0), default=0,'
REQUEST_NUMBER = '"--seq-seed", type=lambda s: int(s, 0), default=0,'
INTERVAL = 'p.emit("MOVE", rd=RT, ra=0, imm=125)'
TIMEOUT = "SYNC_RTO_MS_C = 375 "
LAUNCHED = "		on_launch(std::move(frame), leaves);"
DROPPED = "if (pev_valid_w && (evq_full_w || ann_reject_w))"
TAKEN = "      push_w      = !evq_full_w && !ann_reject_w;"
THIRD_REQUEST = "(pev_code_w == EV_RX_PDREQ_C && pev_seq_w == 16'd3)"
ARMED = "armed_r[arm_slot_i] <= (arm_delta_ms_i != 32'd0);"
UNCERTAIN = "assign ts_uncertain_o = (~sync_ok_w) | hold_w | disc_p_w;"
ANNOUNCED = '    e_credit_gate(p, "skip")\n    p.emit("RDST", rd=RA, imm=RG_SCR | S_ASEQ, fmt=FMT_Q)'
ANNOUNCED_CLOCK = ('    p.emit("RDST", rd=RC, imm=RG_SCR | S_CID, fmt=FMT_Q)\n'
                   '    p.emit("BFLD", ra=RC, fmt=FMT_Q)                 # grandmasterIdentity')
RATIO = '    p.emit("CMP", ra=RV, rb=0, fmt=FMT_Q, imm=0)\n    p.emit("BRS", cnd=BRS_Z, label="uncorr")'
RATE = "double(bench.rate_ppm()), bench.dut()"
FOLLOW_UP = "    p.emit(\"RDST\", rd=RA, imm=RG_SCR | S_SSEQFLY, fmt=FMT_Q)\n    e_hdr(p, 0x8, RA, 0xFD, 76)"
SYNC_IS_BACK = ('    p.emit("WRST", ra=0, imm=RG_TMR | 5, fmt=FMT_Q)          # FU watch off\n'
                '    p.emit("WRST", ra=0, imm=RG_SCR | S_SRTO, fmt=FMT_Q)     # not aged\n')
ROLE = '    e_flag_gate(p, FL_AMGM_C, FL_AMGM_C, "gm", "skip")\n'
REST = '    e_flag_gate(p, FL_ASCAP_C, FL_ASCAP_C, "ac", "skip")\n    e_credit_gate(p, "skip")\n    p.emit("RDST", rd='
SYNC_OFF = ('    p.emit("WRST", ra=0, imm=RG_TMR | 1, fmt=FMT_Q)        # sync TX off\n'
            '    p.emit("WRST", ra=0, imm=RG_TMR | 3, fmt=FMT_Q)        # ann TX off\n')
SYNC_ON = ('    p.emit("MOVE", rd=RT, ra=0, imm=125)\n    p.emit("WRST", ra=RT, imm=RG_TMR | 1, fmt=FMT_Q)\n'
           '    p.emit("WRST", ra=RT, imm=RG_TMR | 3, fmt=FMT_Q)\n')
STALE = "((txts_type_i == MT_PDRESP_C) && resp_stale_r)"
GRANDMASTER = "bool(d.flags_o >> 1 & 1)"
ARRIVES = "		bench.at(in, [this, in, frame = std::move(frame)] {\n"
LEAVES = "		bench.at(leaves, [this, frame, leaves] { judge.left(frame, leaves, bench.phc(leaves)); });\n"
STALE_SINCE = "rxts_stage_stale_r <= rx_ts_stale_i || phc_step_eff_i;"
#: The program is nearly full: a latency record that no figure reads makes room for a longer one.
ROOM = (UCODE, '        p.emit("ALU", rd=1, ra=RTS0, rb=REV, cnd=cnd)\n'
        '        p.emit("WRST", ra=1, imm=RG_SCR | n, fmt=FMT_Q)\n', "        pass\n")


def on_the_wire(change: str) -> tuple[tuple[str, str, str], ...]:
    """A line of C++ on each frame of the plane, behind the plane's own stamps: the peer and the judge see it so."""
    return ((SUITE + "bench.h", LAUNCHED, f"		{change}\n{LAUNCHED}"),)


def not_after_a_silence(place: str, otherwise: str) -> tuple[tuple[str, str, str], ...]:
    """A program that ends before `place` once a grandmaster has fallen silent."""
    aged = ('    p.emit("RDST", rd=RB, imm=RG_SCR | S_SRTO, fmt=FMT_Q)\n'
            '    p.emit("CMP", ra=RB, rb=0, fmt=FMT_D, imm=0)\n'
            f'    p.emit("BRS", cnd=BRS_Z, label="fresh")\n    p.emit({otherwise})\n    p.label("fresh")\n')
    return (ROOM, (UCODE, place, aged + place))


def corrected(message: int) -> str:
    """FIELDS with 255 ns in the correction of one type of message."""
    return (f'    elif mtype == {message}:\n        p.emit("BFLD", ra=0, fmt=FMT_Q)\n'
            '        p.emit("MOVE", rd=RT, ra=0, imm=255 << 16)\n        p.emit("BFLD", ra=RT, fmt=FMT_D)\n'
            '        p.emit("BFLD", ra=0, fmt=FMT_D)\n' + FIELDS)


def late_answer(milliseconds: int) -> tuple[tuple[str, str, str], ...]:
    """The plane's Pdelay_Resp so late on the wire."""
    wait = f"type_of(frame) == kPdelayResp ? {milliseconds} * kMs / kEthPeriod : 0"
    return ((SUITE + "bench.h", "gmii_.insert(gmii_.end(), wire_.launch_shift, kIdle);",
             f"gmii_.insert(gmii_.end(), {wait}, kIdle);"),)


def no_more(slot: int, milliseconds: int) -> tuple[tuple[str, str, str], ...]:
    """A timer of the plane that nobody starts again from that time on: 0 is of Pdelay_Req, 1 of Sync."""
    again = f"!(arm_slot_i == {slot} && ms_now_r >= 32'd{milliseconds}) && (arm"
    return ((TIMER, ARMED, ARMED.replace("(arm", again)),)


def uncertain_until(milliseconds: int) -> tuple[tuple[str, str, str], ...]:
    """tu that is 1 for so long after the reset, whatever the clock does; the bench has 50 MHz."""
    clocks = f"32'd{milliseconds * 50_000}"
    return ((VALIDITY, UNCERTAIN, "logic [31:0] late_r;\n  always_ff @(posedge clk_i)\n    if (!rst_n) late_r <= '0;\n"
             f"    else if (late_r < {clocks}) late_r <= late_r + 32'd1;\n  "
             + UNCERTAIN.replace("disc_p_w", f"disc_p_w | (late_r < {clocks})")),)


def unchecked(label: str, width: str) -> tuple[str, str, str]:
    """No look at the sequence number in one of the three programs that pair a message with its partner."""
    check = f'    p.emit("CMP", ra=RT, rb=RU, fmt=FMT_{width})\n    p.emit("BRS", cnd=BRS_Z, label="{label}")'
    return (UCODE, check, check.replace("rb=RU", "rb=RT"))


def asked_behind(microseconds: int) -> tuple[str, str, str]:
    """One more Pdelay_Req of the peer so long after each Follow_Up of its Sync. The servo steps 8 us after one of them:
    a request right behind it waits in the plane while it does, one 10 us later comes 2 us after the step."""
    follow_up = "		send(left + 100 * kUs, former_follow_up_);\n"
    return (SUITE + "station.h", follow_up, f"{follow_up}		ask_delay(left + {100 + microseconds} * kUs);\n")


def stepped(place: str, message: str, after: bool, by_load: bool = False) -> tuple[tuple[str, str, str], ...]:
    """The PHC steps at the edge next to an instant of one exchange, before or after it. `place` is the line of
    station.h that knows the instant, `message` its test. The command comes a clock before that edge, as the plane's
    does, and the step is 1 ns, so no stamp leaves its limits. `by_load` sets the PHC to a time instead of adding one.
    The plane tells no answer number 2, whatever the PHC does."""
    edge = f"({{t}} / kDpPeriod{' + 1' if after else ''}) * kDpPeriod"
    time = "leaves" if "leaves" in place else "in"
    return ((ENGINE, STALE, STALE.replace("resp_stale_r", "(resp_stale_r || txts_seq_i == 16'd2)")),
            (SUITE + "tb_gptp_ab.sv", "    input  wire link_i, ", "    input  wire poke_i,\n    input  wire link_i, "),
            (SUITE + "tb_gptp_ab.sv", ".t_offset(offset_ts_w), .t_cmd_adjust(adjust_ts_w)",
             ".t_offset(offset_q), .t_cmd_adjust(adjust_q)"),
            (SUITE + "tb_gptp_ab.sv", ".t_tod_wr(tod_ts_w), .t_cmd_load(load_ts_w)",
             ".t_tod_wr(tod_q), .t_cmd_load(load_q)"),
            (SUITE + "tb_gptp_ab.sv", "  timestamp_counter u_phc (", "  wire adjust_q;\n  wire [63:0] offset_q;\n"
             "  logic poke_r;\n  always_ff @(posedge clk_i) poke_r <= poke_i;\n"
             f"  assign adjust_ts_w = adjust_q{'' if by_load else ' | poke_r'};\n"
             "  assign offset_ts_w = poke_r ? 64'd1 : offset_q;\n  wire load_q;\n  wire [63:0] tod_q;\n"
             f"  assign load_ts_w = load_q{' | poke_r' if by_load else ''};\n"
             "  assign tod_ts_w = poke_r ? phc_ns_o + 64'd21 : tod_q;\n"
             "  timestamp_counter u_phc ("),
            (SUITE + "bench.h", "		drive_received();\n		const bool beat",
             "		drive_received();\n		dut_.poke_i = poke == now_ + kDpPeriod;\n		const bool beat"),
            (SUITE + "bench.h", "	Ps now() const { return now_; }", "	Ps poke = -1;\n	Ps now() const { return now_; }"),
            (SUITE + "station.h", place, f"		if ({message} && sequence_of(frame) == 2)\n"
             f"			bench.poke = {edge.format(t=time)};\n{place}"))


def leads_from(milliseconds: int, until: int = 1_000_000) -> tuple[tuple[str, str, str], ...]:
    """A plane that says it is the grandmaster in this time, whatever its clock does."""
    when = f"(bench_.now() > {milliseconds} * kMs && bench_.now() < {until} * kMs)"
    return ((SUITE + "plane.h", GRANDMASTER, f"(d.flags_o >> 1 & 1) || {when}"),)


def names_from(milliseconds: int, clock: str) -> tuple[tuple[str, str, str], ...]:
    """A plane that names this grandmaster from that time on."""
    return ((SUITE + "plane.h", "d.gm_id_o,", f"bench_.now() > {milliseconds} * kMs ? {clock} : d.gm_id_o,"),)


def asked_before_the_link_goes() -> tuple[str, str, str]:
    """One more Pdelay_Req arrives 12.7 us before the link is lost. The plane's answer leaves after 9.3 us and its
    Follow_Up after 16.7 us, so the link goes between the two."""
    start = "		sample(kMs);\n	}\n"
    return (SUITE + "station.h", start, "		if (peer.master)\n			bench.at(6100 * kMs - 14 * kUs, [this] "
            "{ ask_delay(bench.now()); });\n" + start)


def late_arrival(message: int) -> tuple[tuple[str, str, str], ...]:
    """The arrival stamp of one type of message 16 ns late."""
    return ((SHADOW, "        FW_HEAD1: fw_S <= ", f"        FW_HEAD1: begin if (rx_tdata_i[51:48] == 4'd{message}) "
             "ts_arr_r <= ts_arr_r + 64'd16; fw_S <= "),
            (SHADOW, ": ((shed_r | ~accept_w) ? FW_SKIP : FW_BODY);",
             ": ((shed_r | ~accept_w) ? FW_SKIP : FW_BODY); end"))


PLANTS = (
    # ---- the plane's stamps and servo ----
    Plant("ingress-late", figures.SLAVE, "stamp.ingress.most", ((SHADOW,
          "assign ts_arr_corr_w = phc_ns_i - (", "assign ts_arr_corr_w = phc_ns_i + 64'd200 - ("),)),
    Plant("sync-arrival-late", figures.SLAVE, "stamp.arrival.most", late_arrival(0)),
    Plant("answer-arrival-late", figures.SLAVE, "stamp.arrival.most", late_arrival(3)),
    Plant("request-departure-early", figures.SLAVE, "stamp.request.least", ((TXRET, DEPARTURE,
          "assign res_ns_w = res_ok_w ? (cap_phc_r - net_ns_w - (cap_type_r == 4'd2 ? 64'd32 : 64'd0)) : 64'd0;"),)),
    Plant("first-requests-late", figures.SLAVE, "stamp.request.most", ((TXRET, DEPARTURE, DEPARTURE.replace(
          "- net_ns_w", "- net_ns_w + ((cap_type_r == 4'd2 && cap_seq_r < 16'd2) ? 64'd40 : 64'd0)")),)),
    Plant("request-unstamped", figures.SLAVE, "messages.unstamped", ((TXRET, STAMPED,
          STAMPED + " ~(cap_type_r == 4'd2 && cap_seq_r == 16'd3) &"),)),
    Plant("egress-raw", figures.SLAVE, "stamp.egress.most", ((TXRET, DEPARTURE,
          "assign res_ns_w = res_ok_w ? cap_phc_r : 64'd0;"),)),
    Plant("sync-departure-late", figures.MASTER, "stamp.egress.most", ((TXRET, DEPARTURE,
          "assign res_ns_w = res_ok_w ? (cap_phc_r - net_ns_w + (cap_type_r == 4'd0 ? 64'd16 : 64'd0)) : 64'd0;"),)),
    Plant("rate-lost", figures.SLAVE, "lock", ((SHADOW,
          "else if (adj_we_w) phc_adj_o <= $signed(adj_val_w);", "else phc_adj_o <= phc_adj_o;"),)),
    Plant("step-turned", figures.SLAVE, "lock", ((ENGINE,
          "                phc_step_o    <= st_wdata_w;", "                phc_step_o    <= -st_wdata_w;"),)),
    Plant("gain-doubled", figures.SLAVE, "rate.width", ((UCODE,
          'RUNTIME["gain_m"] = round((1 << 24) * 64 * 8 / clk_hz)',
          'RUNTIME["gain_m"] = 2 * round((1 << 24) * 64 * 8 / clk_hz)'),)),
    Plant("rate-one-change", figures.SLAVE, "rate.width", ((SUITE + "station.h",
          RATE, "bench.now() < 6500 * kMs ? 40 : 41, bench.dut()"),)),
    Plant("step-in-lock", figures.SLAVE, "clock.steps", ((SUITE + "station.h",
          "bench.dut().phc_step_o)", "bench.dut().phc_step_o || bench.now() == 4500 * kMs)"),)),
    # ---- the plane's messages ----
    Plant("answer-late", figures.SLAVE, "turnaround.most", late_answer(17)),
    Plant("sync-slow", figures.MASTER, "sync.gap", ((UCODE, INTERVAL, INTERVAL.replace("125", "200")),)),
    Plant("sync-correction", figures.MASTER, "lock", ((UCODE, FIELDS, corrected(0x8)),)),
    Plant("answer-correction", figures.MASTER, "lock", ((UCODE, FIELDS, corrected(0xA)),)),
    Plant("sync-rate", figures.MASTER, "sync.rate_error", ((UCODE, FOLLOW_UP_RATE, FOLLOW_UP_RATE.replace(
          'p.emit("BFLD", ra=0', 'p.emit("MOVE", rd=RT, ra=0, imm=0x7F0000)\n    p.emit("BFLD", ra=RT')),)),
    Plant("correction-ignored", figures.BETTER, "new.lock", ((UCODE,
          'p.emit("ALU", rd=RB, ra=RB, rb=0, cnd=ALU_SAR, imm=16)', 'p.emit("MOVE", rd=RB, ra=0, imm=0)'),)),
    Plant("answer-sequence-zero", figures.SLAVE, "messages.foreign", ((UCODE,
          ANSWER_FOLLOW_UP, ANSWER_FOLLOW_UP.replace("RA", "0")),)),
    Plant("answer-sequence-odd", figures.SLAVE, "messages.missing", ((UCODE,
          ANSWER_FOLLOW_UP, '    p.emit("ALU", rd=RA, ra=RA, rb=0, cnd=ALU_OR, imm=1)\n' + ANSWER_FOLLOW_UP),)),
    Plant("answer-untold", figures.SLAVE, "messages.missing", ((ENGINE,
          STALE, STALE.replace("resp_stale_r", "(resp_stale_r || txts_seq_i == 16'd5)")),)),
    # ... and one that is missing because of a step up to 20 us before the request came
    Plant("answer-untold-after-a-step", figures.SLAVE, "messages.missing", (asked_behind(10), (ENGINE,
          "  logic        rxts_stage_stale_r;\n", "  logic        rxts_stage_stale_r;\n  logic [9:0]  after_r;\n"
          "  always_ff @(posedge clk_i)\n"
          "    after_r <= !rst_n ? '0 : phc_step_eff_i ? 10'd1000 : after_r - 10'(|after_r);\n"),
          (ENGINE, STALE_SINCE, STALE_SINCE.replace("_eff_i;", "_eff_i || (|after_r);")))),
    Plant("answer-to-another", figures.SLAVE, "messages.foreign", ((UCODE,
          "    e_hdr(p, 0x3, RA, 0x7F, 54)\n" + ANSWER_TO,
          "    e_hdr(p, 0x3, RA, 0x7F, 54)\n" + ANSWER_TO.replace("S_RQCID", "S_CID")),)),
    Plant("answer-twice", figures.SLAVE, "messages.double", ((SUITE + "bench.h",
          "		if (last)\n",
          "		if (last && type_of(leaving_) == kPdelayRespFollowUp)\n			launch(leaving_);\n		if (last)\n"),)),
    Plant("answer-short", figures.SLAVE, "messages.malformed", ((UCODE,
          ANSWER_FOLLOW_UP, ANSWER_FOLLOW_UP.replace("54", "34")),)),
    Plant("answer-cut", figures.SLAVE, "messages.malformed", ((SUITE + "bench.h",
          LAUNCHED, "		if (type_of(frame) == kPdelayRespFollowUp)\n			frame.resize(50);\n" + LAUNCHED),)),
    Plant("follow-up-other-tlv", figures.MASTER, "messages.malformed", ((UCODE,
          "e_const(p, RC, 0xC2000001)", "e_const(p, RC, 0xC2000002)"),)),
    Plant("drop-uncounted", figures.FLOOD, "messages.missing", ((ENGINE, DROP, DROP.replace("evq_full_w || ", "")),)),
    # as many drops as lost requests, but every other request is lost without a count and the next one counts twice
    Plant("drop-masked", figures.FLOOD, "messages.missing", ((ENGINE, DROP,
          DROP.replace("16'd1", "(pev_seq_w[0] ? 16'd2 : 16'd0)")),)),
    Plant("requests-dropped", figures.SLAVE, "frames.dropped", (
          (ENGINE, TAKEN, TAKEN.replace(";", f" && !{THIRD_REQUEST};")),
          (ENGINE, DROPPED, DROPPED.replace("|| ann", f"|| {THIRD_REQUEST} || ann")))),
    Plant("domain-seven", figures.MASTER, "messages.malformed", on_the_wire(
          "if (type_of(frame) == kSync || type_of(frame) == kFollowUp) frame[kDomain] = 7;")),
    Plant("nanoseconds-above-a-second", figures.MASTER, "messages.malformed", on_the_wire(
          "if (const uint64_t s = get_be(frame, kBody, 6); type_of(frame) == kPdelayResp && s) { "
          "put_be(frame, kBody, s - 1, 6); put_be(frame, kBody + 6, get_be(frame, kBody + 6, 4) + 1000000000u, 4); }")),
    Plant("other-address", figures.MASTER, "messages.malformed", on_the_wire("put_be(frame, 0, 0x011B19000000, 6);")),
    Plant("one-step-flag", figures.MASTER, "messages.malformed", on_the_wire("frame[kFlags] = 0;")),
    Plant("sync-every-second-number", figures.MASTER, "messages.missing", on_the_wire(
          "if (type_of(frame) == kSync || type_of(frame) == kFollowUp) "
          "put_be(frame, kSequence, uint16_t(2 * sequence_of(frame) + 1), 2);")),
    Plant("master-answers-late", figures.MASTER, "turnaround.most", late_answer(16)),
    Plant("master-request-late", figures.MASTER, "stamp.request.most", ((TXRET, DEPARTURE, DEPARTURE.replace(
          "- net_ns_w", "- net_ns_w + (cap_type_r == 4'd2 ? 64'd80 : 64'd0)")),)),
    Plant("slave-leads-too", figures.SLAVE, "messages.foreign", (
          (UCODE, ROLE + REST + "RB", REST + "RB"), (UCODE, ROLE + REST + "RA, imm=RG_SCR | S_ASEQ",
           REST + "RA, imm=RG_SCR | S_ASEQ"), (UCODE, SYNC_OFF, SYNC_ON))),
    # ---- the messages that the plane owes by time ----
    Plant("announce-never", figures.MASTER, "announce.gap", ((UCODE,
          ANNOUNCED, '    p.emit("BR", label="skip")\n' + ANNOUNCED),)),
    Plant("announce-of-another", figures.MASTER, "messages.foreign", ((UCODE,
          ANNOUNCED_CLOCK, ANNOUNCED_CLOCK.replace("S_CID", "S_ASEQ")),)),
    Plant("sync-stops", figures.MASTER, "sync.gap", no_more(1, 6400)),
    Plant("requests-stop", figures.SLAVE, "request.gap", no_more(0, 3600)),
    Plant("sync-never-after-silence", figures.SILENT, "sync.gap", no_more(1, 5000)),
    Plant("follow-up-never-after-silence", figures.SILENT, "messages.missing",
          not_after_a_silence(FOLLOW_UP, '"END"')),
    Plant("announce-never-after-silence", figures.SILENT, "announce.gap",
          not_after_a_silence(ANNOUNCED, '"BR", label="skip"')),
    Plant("never-follows-again", figures.SILENT, "again.lock", (
          (UCODE, SYNC_IS_BACK, SYNC_IS_BACK.splitlines(True)[0]),)),
    Plant("never-follows-again-nosync", figures.NOSYNC, "again.lock", (
          (UCODE, SYNC_IS_BACK, SYNC_IS_BACK.splitlines(True)[0]),)),
    # ---- a wrong role or a wrong grandmaster beside a clock that is right ----
    Plant("leads-again", figures.SLAVE, "role", leads_from(7000)),
    Plant("names-nobody", figures.MASTER, "identity", names_from(5000, "0")),
    Plant("leads-beside-the-better-one", figures.BETTER, "new.role", leads_from(8000)),
    Plant("leads-on-after-the-silence", figures.SILENT, "again.role", leads_from(8000)),
    Plant("leads-for-a-moment-at-the-end", figures.NOSYNC, "again.role", leads_from(12_500, 12_800)),
    Plant("names-itself-after-the-silence", figures.SILENT, "again.identity", names_from(8000, "0x02A1B2FFFEC3D4E5")),
    Plant("names-itself-after-the-silence-nosync", figures.NOSYNC, "again.identity",
          names_from(8000, "0x02A1B2FFFEC3D4E5")),
    Plant("leads-on-after-the-link", figures.LINK, "again.role", leads_from(7000)),
    # ---- what only a less easy partner shows ----
    Plant("rate-ratio-unused", figures.SLOW, "lock", ((UCODE, RATIO, RATIO.replace("ra=RV", "ra=0")),)),
    Plant("sequence-unchecked", figures.REPEATS, "lock", (
          unchecked("rs_ok", "W"), unchecked("fu_seq", "Q"), unchecked("srcck", "W"))),
    Plant("answer-follow-up-unchecked", figures.REPEATS, "lock", (unchecked("fu_seq", "Q"),)),
    Plant("sync-follow-up-unchecked", figures.REPEATS, "lock", (unchecked("srcck", "W"),)),
    # ---- what the plane publishes ----
    Plant("tu-without-end", figures.SLAVE, "tu.settled", uncertain_until(7000)),
    Plant("tu-ends-late", figures.SLAVE, "tu.settled", uncertain_until(5500)),
    Plant("tu-before-the-event", figures.BETTER, "tu.on", uncertain_until(6500)),
    Plant("capable-once", figures.LINK, "capable.on", (
          (SUITE + "tb_gptp_ab.sv", "  wire disc_w;\n", "  wire disc_w;\n  logic up_r = 0, lost_r = 0;\n"
           "  always_ff @(posedge clk_i) begin up_r <= link_i; if (up_r & ~link_i) lost_r <= 1'b1; end\n"),
          (SUITE + "tb_gptp_ab.sv", ".port_enabled_i(link_i & link_est_w)",
           ".port_enabled_i(link_i & link_est_w & ~lost_r)"))),
    Plant("tu-short", figures.BETTER, "tu.length", (
          (SUITE + "sim_main.cpp", "s.bench.at(event, [&s] { s.change", "s.bench.at(event + 99 * kMs, [&s] { s.change"),
          (SUITE + "plane.h", "bool(d.tu_o)}", "d.tu_o && bench_.now() < 6350 * kMs}"))),
    Plant("certain-without-a-link", figures.LINK, "tu.on", ((SUITE + "plane.h", "bool(d.tu_o)}",
          "d.tu_o && bench_.now() < 6000 * kMs}"),)),
    Plant("link-ignored", figures.LINK, "capable.off", ((SUITE + "tb_gptp_ab.sv",
          ".port_enabled_i(link_i & link_est_w)", ".port_enabled_i(1'b1)"),)),
    Plant("capable-in-between", figures.LINK, "capable.off", ((SUITE + "plane.h", "bool(d.flags_o >> 2 & 1)",
          "(d.flags_o >> 2 & 1) || (bench_.now() > 6200 * kMs && bench_.now() < 7000 * kMs)"),)),
    Plant("sync-loss-late", figures.SILENT, "tu.timeout", ((UCODE, TIMEOUT, TIMEOUT.replace("375", "5000")),)),
    Plant("sync-loss-600", figures.SILENT, "grandmaster.timeout", ((UCODE, TIMEOUT, TIMEOUT.replace("375", "600")),)),
    Plant("sync-loss-600-nosync", figures.NOSYNC, "tu.timeout", ((UCODE, TIMEOUT, TIMEOUT.replace("375", "600")),)),
    # ---- the control on the peer: its Sync carries a time 300 ppm fast, past the 200 ppm that the plane follows ----
    Plant("peer-off-rate", figures.SLAVE, "lock", ((SUITE + "station.h",
          "gm.clock.at(left), oscillator_.rate()", "gm.clock.at(left) + left / kNs * 300e-6L, oscillator_.rate()"),)),
    # ---- a run that does not make the case it is named after ----
    Plant("flood-missing", figures.FLOOD, "requests.bursts", ((SUITE + "sim_main.cpp",
          "	if (o.flood)\n", "	if (false)\n"),)),
    Plant("silence-with-announce", figures.SILENT, "quiet.announces", ((SUITE + "sim_main.cpp",
          "s.announces = !announces_stop;", "s.announces = true;"),)),
    Plant("nosync-without-announce", figures.NOSYNC, "quiet.announces", ((SUITE + "sim_main.cpp",
          "s.announces = !announces_stop;", "s.announces = false;"),)),
    # ---- a recovery of a clock that had no lock before: its peer sends no Sync until then ----
    Plant("recovery-without-a-lock", figures.BETTER, "new.lock", ((SUITE + "station.h",
          "if (!syncs || !bench.link())", "if (!syncs || !bench.link() || t < 6100 * kMs)"),)),
    # ---- the controls on the judge. The plane does leave out the Follow_Up of the answer across that step ----
    Plant("step-not-excused", figures.SLAVE, "messages.missing", (asked_behind(0), (SUITE + "judge.h",
          "std::vector<Ps> steps = record.steps;", "std::vector<Ps> steps;"))),
    Plant("cancelled-is-answered", figures.LINK, "requests.answered+requests.excused", (asked_before_the_link_goes(),
          (SUITE + "judge.h", "				d.cancelled = true;", "				d.told = now;"))),
    # ---- a Follow_Up that is missing beside a step one clock and less outside the two times of its answer ----
    Plant("step-just-before-the-request", figures.SLAVE, "messages.missing",
          stepped(ARRIVES, "type_of(frame) == kPdelayReq", False)),
    Plant("step-just-after-the-answer", figures.SLAVE, "messages.missing",
          stepped(LEAVES, "type_of(frame) == kPdelayResp", True)),
    # ---- what the protocol allows ----
    Plant("step-just-after-the-request", figures.SLAVE, None, stepped(ARRIVES, "type_of(frame) == kPdelayReq", True)),
    Plant("step-just-before-the-answer", figures.SLAVE, None, stepped(LEAVES, "type_of(frame) == kPdelayResp", False)),
    Plant("set-just-before-the-answer", figures.SLAVE, None,
          stepped(LEAVES, "type_of(frame) == kPdelayResp", False, by_load=True)),
    Plant("step-just-before-the-answer-as-grandmaster", figures.MASTER, None,
          stepped(LEAVES, "type_of(frame) == kPdelayResp", False)),
    Plant("step-inside-an-answer-with-the-link", figures.LINK, None,
          stepped(ARRIVES, "type_of(frame) == kPdelayReq", True)),
    Plant("link-lost-before-a-follow-up", figures.LINK, None, (asked_before_the_link_goes(),)),
    Plant("answer-across-a-step", figures.SLAVE, None, (asked_behind(0),)),
    Plant("requests-wrap", figures.SLAVE, None, ((UCODE, REQUEST_NUMBER, REQUEST_NUMBER.replace("0,", "65533,")),)),
    Plant("sync-wraps", figures.MASTER, None, ((UCODE, SYNC_NUMBER, SYNC_NUMBER.replace("0,", "65500,")),)),
    Plant("sync-every-180-ms", figures.MASTER, None, ((UCODE, INTERVAL, INTERVAL.replace("125", "180")),)),
    Plant("answer-after-12-ms", figures.SLAVE, None, late_answer(12)),
    Plant("rate-steady", figures.SLAVE, None, ((SUITE + "station.h", RATE, "40, bench.dut()"),)),
    Plant("sync-begins-late", figures.SLAVE, None, ((SUITE + "station.h",
          "if (!syncs || !bench.link())", "if (!syncs || !bench.link() || t < 2900 * kMs)"),)),
)

#: Outputs of a run that is not the one it is taken for, or not whole, each behind a right seal: `own` is that run's
#: output, `other` the one of another seed.
FORGED: tuple[tuple[str, Callable[[str, str], str]], ...] = (
    ("empty", lambda own, other: ""),
    ("no-figures", lambda own, other: "".join(own.splitlines(True)[::len(own.splitlines()) - 1])),
    ("one-figure", lambda own, other: "FIGURE lock 3 s\n"),
    ("other-run", lambda own, other: other),
    ("two-runs", lambda own, other: own + other),
    ("two-runs-in-one", lambda own, other: own[:own.index("END ")] + other[other.index("FIGURE "):]),
    ("figure-twice", lambda own, other: own.replace("FIGURE lock", "FIGURE lock none s\nFIGURE lock", 1)),
    ("figure-lost", lambda own, other: own.replace("FIGURE offset.rms none ns\n", "")),
    ("figure-unknown", lambda own, other: own.replace("offset.rms", "offset.rmz")),
    ("other-unit", lambda own, other: own.replace("offset.rms none ns", "offset.rms none us")),
    ("offset-without-lock", lambda own, other: own.replace("offset.peak none", "offset.peak 3")),
    ("fault-unnamed", lambda own, other: own.replace("messages.missing 0", "messages.missing 1")),
    ("number-nan", lambda own, other: re.sub(r"(requests.asked) \S+", r"\1 nan", own)),
    ("number-infinite", lambda own, other: re.sub(r"(requests.asked) \S+", r"\1 inf", own)),
    ("count-blank", lambda own, other: re.sub(r"(requests.asked) \S+", r"\1 none", own)),
    ("no-end", lambda own, other: own[:own.index("END ")]),
    ("ended-early", lambda own, other: own.replace("END 0.6", "END 0.5")),
)
#: Made up from the names alone, by run: what is `none` in it. With no blank at all each is a record that is taken.
BLANKED: tuple[tuple[str, str, Callable[[str], bool]], ...] = (
    *((f"all-blank-{run}", run, lambda name: not name.startswith("messages.")) for run in figures.FIGURES),
    ("rms-alone-blank", "slave", lambda name: name == "offset.rms"),
    ("pdelay-alone-blank", "slave", lambda name: name == "pdelay.error.mean"),
    ("turnaround-blank", "master", lambda name: name.startswith("turnaround.")),
    ("request-stamps-blank", "better", lambda name: name.startswith("stamp.request.")),
    ("arrival-stamps-blank", "linkdown", lambda name: name.startswith("stamp.arrival.")),
    ("intervals-blank", "master", lambda name: name.startswith("sync.interval.")),
    ("new-lock-from-none", "better", lambda name: name == "before.lock"),
    ("again-lock-from-none", "silent", lambda name: name == "before.lock"),
    ("role-alone-blank", "silent", lambda name: name == "grandmaster"),
    ("gaps-without-the-role", "nosync", lambda name: name in ("grandmaster", "grandmaster.timeout")),
    ("doubt-alone-blank", "silent", lambda name: name == "tu.on"),
    ("timeout-alone-blank", "nosync", lambda name: name == "tu.timeout"),
    ("length-without-the-change", "better", lambda name: name == "new.identity"),
)
#: What is a finding and no gap: an event with no pair of Sync and Follow_Up before it has no timeout, and is taken.
FOUND = ("before.lock", "again.lock", "tu.timeout", "grandmaster.timeout")
#: What may happen to a good record afterwards.
DAMAGED: tuple[tuple[str, Callable[[str], str]], ...] = (
    ("file-empty", lambda record: ""),
    ("file-cut", lambda record: record[:len(record) // 2]),
    ("figure-changed", lambda record: record.replace("frames.dropped 0", "frames.dropped 1")),
    ("other-program", lambda record: record.replace(record.split()[1], "0" * 64)),
    ("other-microcode", lambda record: record.replace(record.split()[2], "0" * 64)),
)


class PlantRefused(Exception):
    """The defect cannot be planted: its place is not there once, or no limit judges it."""


def copy_sources(tree: Path) -> None:
    """The files that a build reads, into `tree`, at the places they have in the repository."""
    named = subprocess.run(["make", "-s", "print-inputs"], cwd=HERE, capture_output=True, text=True, check=True)
    gptp = Path(os.environ.get("GPTP_DIR", REPO / "gptp-processor")).resolve()
    axis = Path(os.environ.get("AXIS_DIR", REPO / "third_party/verilog-axis/rtl")).resolve()
    homes = ((gptp, Path("gptp-processor")), (axis, Path("third_party/verilog-axis/rtl")), (REPO, Path()))
    for name in named.stdout.split():
        source = (HERE / name).resolve()
        home, place = next((h, p) for h, p in homes if source.is_relative_to(h))
        target = tree / place / source.relative_to(home)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)


def plant(tree: Path, defect: Plant) -> None:
    """Put the defect into the copy."""
    for file, old, new in defect.edits:
        path = tree / file
        text = path.read_text(encoding="utf-8")
        if text.count(old) != 1:
            raise PlantRefused(f"{defect.name}: its place is {text.count(old)} times in {file}")
        path.write_text(text.replace(old, new), encoding="utf-8")


def judged_by(defect: Plant) -> tuple[figures.Limit, ...]:
    """The limit that must break, or all those of the run, of which none may."""
    limits = tuple(limit for limit in figures.LIMITS
                   if limit.run == defect.run and defect.figure in (limit.figure, None))
    if not limits:
        raise PlantRefused(f"{defect.name}: no limit on {defect.figure} of {' '.join(defect.run)}")
    return limits


def attempt(tree: Path, defect: Plant, limits: tuple[figures.Limit, ...]) -> tuple[bool, str]:
    """Build a copy with the change in `tree` and take the figures: right or not, and what was seen."""
    copy_sources(tree)
    plant(tree, defect)
    suite = tree / SUITE
    clean = {key: value for key, value in os.environ.items() if key not in ("GPTP_DIR", "AXIS_DIR", "MAKEFLAGS")}
    built = subprocess.run(["make", "obj_dir/Vtb_gptp_ab_sim"], cwd=suite, env=clean, capture_output=True,
                           text=True, check=False)
    if built.returncode:
        return False, "does not build: " + built.stderr.strip()[-400:]
    run = list(defect.run)
    got = figures.read(figures.simulate(run, suite), run, suite).figures
    broken = [limit for limit in limits if not limit.holds(got)]
    words = "; ".join(f"{limit.figure} {limit.judged(got).value:g} {limit.judged(got).unit}, "
                      f"limits {limit.low:g} to {limit.high:g}" for limit in broken)
    if defect.figure is None:
        return not broken, words or f"allowed, {len(limits)} limits hold"
    return bool(broken), words or f"{defect.figure} {limits[0].judged(got).value:g} holds"


def campaign(defects: tuple[Plant, ...], jobs: int, report: Callable[[str], None]) -> int:
    """Every change in turn; the number that is judged wrongly."""
    judges = [judged_by(defect) for defect in defects]
    missed = 0
    with mutant_stage.directory("gptp_ab-") as stage, ThreadPoolExecutor(jobs) as pool:
        trees = [Path(stage) / defect.name for defect in defects]
        for defect, (caught, words) in zip(defects, pool.map(attempt, trees, defects, judges)):
            missed += not caught
            report(f"  [{' ok ' if caught else 'FAIL'}] {defect.name}: {words}")
    report(f"gptp_ab: {len(defects) - missed} of {len(defects)} planted changes judged rightly")
    return missed


def refusal(what: Callable[[], object]) -> str | None:
    """Why the table stops at this; None if it does not."""
    try:
        what()
    except SystemExit as why:
        return str(why)
    return None


def made_up(run: str, is_blank: Callable[[str], bool]) -> str:
    """A record with a right seal, all names and units, and values that nobody measured."""
    end = figures.end_of(run)
    lines = (f"FIGURE {name} {'none' if is_blank(name) else int(not name.startswith('messages.'))} {unit}\n"
             for name, unit in figures.FIGURES[run].items())
    return figures.seal(f"RUN {run}\n{''.join(lines)}END {end:.6f} {round(end * 1000)}\n")


def forgeries(report: Callable[[str], None]) -> int:
    """Each forged record in the place of a good one, and a folder that is not the table's; the number that it takes."""
    run, twin = ["slave", "seconds=-5.5"], ["slave", "seed=2", "seconds=-5.5"]
    good = figures.simulate(run)
    own, other = (record.partition("\n")[2] for record in (good, figures.simulate(twin)))
    records = [(name, figures.seal(forge(own, other))) for name, forge in FORGED]
    records += [(name, damage(good)) for name, damage in DAMAGED]
    with mutant_stage.directory("gptp_ab-") as stage:
        out = Path(stage)
        path = figures.receipt(out, run)
        path.write_text(good)
        figures.kept(out, run)
        found = []
        for name, record in records:
            path.write_text(record)
            found.append((name, None if record == good else refusal(lambda: figures.kept(out, run))))
        found.append(("strange-file", refusal(lambda: figures.table(out, 1))))
        path.unlink()
        for name, kind, is_blank in BLANKED:
            path = figures.receipt(out, [kind])
            path.write_text(made_up(kind, lambda name: False))
            figures.kept(out, [kind])
            path.write_text(made_up(kind, is_blank))
            found.append((name, refusal(functools.partial(figures.kept, out, [kind]))))
            path.unlink()
        path = figures.receipt(out, ["silent"])
        path.write_text(made_up("silent", FOUND.__contains__))
        figures.kept(out, ["silent"])
        path.unlink()
        with (out / figures.WRITER).open("w") as writer:
            fcntl.flock(writer, fcntl.LOCK_EX)
            found.append(("second-table", refusal(lambda: figures.table(out, 1))))
    for name, why in found:
        report(f"  [{' ok ' if why else 'FAIL'}] {name}: {why.rsplit('/', 1)[-1] if why else 'taken'}")
    taken = sum(why is None for _, why in found)
    report(f"gptp_ab: {len(found) - taken} of {len(found)} forged records and folders refused")
    return taken


def main() -> int:
    """The command line."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--only", nargs="+", metavar="NAME")
    parser.add_argument("--list", action="store_true")
    arguments = parser.parse_args()
    names = [defect.name for defect in PLANTS]
    if unknown := set(arguments.only or ()) - set(names):
        parser.error(f"no such defect: {', '.join(sorted(unknown))}")
    if arguments.list:
        print("\n".join(names))
        return 0
    chosen = tuple(defect for defect in PLANTS if arguments.only is None or defect.name in arguments.only)
    missed = campaign(chosen, arguments.jobs, print)
    if arguments.only is None:
        missed += forgeries(print)
    return 1 if missed else 0


if __name__ == "__main__":
    sys.exit(main())
