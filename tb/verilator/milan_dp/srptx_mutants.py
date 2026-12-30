#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""srptx_mutants.py - the split build's SRP transmit checks, each against a defect planted in the code (#867).

Each arm plants one line in a copy of lwSRP, the SRP adapter, the MAAP adapter or the datapath, builds the
split half through its own recipe (twin_fw.py --replace for a firmware unit, DP_SRC for the datapath, make
build-twin-sp into an arm's own directories), runs the scenario the arm names, and srptx_grade.py must report
a finding with the arm's words. A clean control first builds the tracked sources the same way and must grade every
scenario an arm runs with no finding. Only a whole grade counts, for a control and for an arm: the simulation ended
well, and the grader wrote a report of this run and gave the exit status that goes with it (verdict). A build that
fails, a simulation that stops or a grader that breaks is no catch and no clean control.

  python3 tb/verilator/milan_dp/srptx_mutants.py [--only NAME] [--list]
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import srptx_grade as g
from srptx_evidence import SCENARIOS

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "scripts"))
import mutant_stage  # noqa: E402
ROOT = HERE.parents[2]
MRP = ROOT / "third_party/lwSRP/src/core/mrp_mad.c"
ADAPTER = ROOT / "sw/firmware/ctrl/srp/srp_mbx.c"
DP = ROOT / "hdl/milan/milan_datapath.sv"
MAAP = ROOT / "sw/firmware/ctrl/maap/maap_mbx.c"
JOIN_ARM = "    shlan_timer_arm(&ps->join_timer, ps->join_cs);"
#: the adapter configures lwSRP with it and counts it itself, so a shorter timer in lwSRP alone never reaches the wire
JOIN_CS = "#define SRP_JOIN_CS CTRL_LOOP_JOIN_CS"
#: the grade's words for a Join timer's transmit opportunity outside JoinTime's range widened by T_svc
JOIN_SPACING = f"ms after the one before, outside JoinTime's range widened by T_svc ({g.JOIN_BOUNDS_MS[0]} to " \
               f"{g.JOIN_BOUNDS_MS[1]} ms"

#: (name, the source, its line as tracked, the planted line, scenario, run ms or 0, the words that must refuse it)
ARMS = (
    ("an AttributeList EndMark of 0x0001", MRP,
     "    end[0] = 0; end[1] = 0;", "    end[0] = 0; end[1] = 1;",
     "wire", 3000, "MSRP AttributeList EndMark missing where its AttributeListLength ends"),
    ("each declaration encoded twice", MRP,
     "            tx_swap(at - size, at, size);\n        }\n        v += size;",
     "            tx_swap(at - size, at, size);\n        }\n        memcpy(v + size, v, size); v += 2u * size;",
     "wire", 3000, "declared 2 times in one MRPDU"),
    ("a LeaveAll on the last AttributeType alone", MRP,
     "            for (unsigned type = 1; type <= last; ++type) {",
     "            for (unsigned type = last; type <= last; ++type) {",
     "wire", 16000, "a LeaveAll on AttributeTypes [4], not on every MSRP AttributeType [1, 2, 3, 4]"),
    ("a refused MRPDU reported sent", ADAPTER,
     "        return -SHLAN_ERROR_NO_BUFFER;", "        m->owed_len = 0; return 0;",
     "hold", 0, "never left the MAC"),
    ("a source address stamped 0", DP,
     "          ctlg2_tdata[8*ln +: 8] = cfg_mac_addr[8*(b * int'(TX_SA_BPB_C) + ln - 6) +: 8];",
     "          ctlg2_tdata[8*ln +: 8] = 8'd0;",
     "wire", 3000, "[SA] MSRP frame at ms 1 from 000000000000, not the port's MAC"),
    ("a Join timer of 23 centiseconds", MRP,
     JOIN_ARM, "    shlan_timer_arm(&ps->join_timer, 23u);",
     "wire", 3000, "MSRP: the periodic timer's expiry at ms 1000.001 was never followed"),
    ("a JoinTime of 10 centiseconds", ADAPTER,
     JOIN_CS, "#define SRP_JOIN_CS 10u",
     "wire", 3000, JOIN_SPACING),
    ("a JoinTime of 15 centiseconds", ADAPTER,
     JOIN_CS, "#define SRP_JOIN_CS 15u",
     "wire", 3000, JOIN_SPACING),
    ("a LeaveAll drawn past 1.5 x LeaveAllTime", MRP,
     "    return ps->leaveall_cs + 1u + ps->random % (ps->leaveall_cs / 2u - 1u);",
     "    return ps->leaveall_cs * 3u / 2u + 30u;",
     "wire", 40000, f"outside {g.LEAVE_ALL_BOUNDS_MS[0]} to {g.LEAVE_ALL_BOUNDS_MS[1]} ms"),
    ("a withdrawal in LV that restarts LeaveTime (#608)", MRP,
     "        _RX,                                /* LV: -x-                  */",
     "        _RE(REG_IND_NONE, REG_TIMER_START, MRP_REG_STATE_LV),",
     "licence", 0, "[608] the talker stopped at ms"),
    ("a LeaveAll that waits for the next periodic transmission (#990)", ADAPTER,
     "--m->join_left[slot] == 0u : la == MRP_LA_STATE_ACTIVE) {",
     "--m->join_left[slot] == 0u : false) {",
     "wire", 29000, "MSRP: the LeaveAll timer's expiry at ms 27510.001 was followed at ms 28000"),
    ("a transmit opportunity passed over after the hold (#990)", ADAPTER,
     "    int result = mrp_transmit(send.app,0,m->owed_frame + 14u,",
     "    if (!slot && mbx_now_ms() >= 29180u && mbx_now_ms() <= 29220u) return 0;\n"
     "    int result = mrp_transmit(send.app,0,m->owed_frame + 14u,",
     "hold", 0, "MSRP: the peer's LeaveAll at ms 29000.000 was followed at ms 29360"),
    ("no MSRP transmit opportunity for 1,200 ms once an MRPDU waits in the ring (#990)", ADAPTER,
     "    int result = mrp_transmit(send.app,0,m->owed_frame + 14u,",
     "    extern uint32_t mbx_hal_read32(uint32_t);\n    static uint32_t since;\n"
     "    const uint32_t ring = MBX_CH_BASE + MBX_CH_STRIDE * MBX_CH_SRP;\n"
     "    if (((mbx_hal_read32(ring + MBX_CH_REG_TX_HEAD) ^ mbx_hal_read32(ring + MBX_CH_REG_TX_TAIL)) & 0xFFFFu)"
     " == 0u) {\n        since = 0u;\n    } else if (since == 0u) {\n        since = mbx_now_ms();\n    }\n"
     "    if (!slot && since != 0u && mbx_now_ms() - since < 1200u) return 0;\n"
     "    int result = mrp_transmit(send.app,0,m->owed_frame + 14u,",
     "hold", 0, "MSRP: the peer's LeaveAll at ms 25000.000 was answered by an MRPDU lwSRP built at ms"),
    ("a peer's LeaveAll that does not reach the Talker Advertises (#990)", MRP,
     "        if (a->attr_type == attr_type) {\n"
     "            deliver_event(rc->app, rc->ps, a, MRP_EVENT_RLA, rc->port_id);",
     "        if (a->attr_type == attr_type && !(attr_type == 1u && rc->app->ops->ethertype == 0x22EAu)) {\n"
     "            deliver_event(rc->app, rc->ps, a, MRP_EVENT_RLA, rc->port_id);",
     "hold", 0, "was answered by an MRPDU that does not declare MSRP Talker Advertise stream_id"),
    ("an acknowledgement in a declaration's place after a peer's LeaveAll (#990)", MRP,
     "static void rx_on_leaveall(void *raw_ctx, uint8_t attr_type)\n{\n"
     "    struct rx_ctx *rc = (struct rx_ctx *)raw_ctx;\n",
     "static bool acknowledge;\n"
     "#define mrp_three_pack(event, second, third) mrp_three_pack(acknowledge && type == 1 && len == 25 ? \\\n"
     "    (acknowledge = false, MRP_ATTR_EVENT_IN) : (event), second, third)\n"
     "static void rx_on_leaveall(void *raw_ctx, uint8_t attr_type)\n{\n"
     "    struct rx_ctx *rc = (struct rx_ctx *)raw_ctx;\n"
     "    acknowledge |= rc->app->ops->ethertype == 0x22EAu;\n",
     "licence", 0, "MSRP: the peer's LeaveAll at ms 16000.000 was answered by an MRPDU that does not declare MSRP "
     "Talker Advertise stream_id 024b4c4b4c010000"),
    ("a LeaveAll timer that a peer's MSRP LeaveAll does not restart (#990)", MRP,
     "    la_event(rc->ps, MRP_EVENT_RLA);",
     "    if (rc->app->ops->ethertype != 0x22EAu) la_event(rc->ps, MRP_EVENT_RLA);",
     "licence", 0, "[TMR] MSRP: 1 of the peer's 1 LeaveAlls did not restart the LeaveAll timer"),
    ("a LeaveAll timer that every second MVRP LeaveAll of the peer restarts (#990)", MRP,
     "    la_event(rc->ps, MRP_EVENT_RLA);",
     "    static unsigned seen;\n"
     "    if (rc->app->ops->ethertype != 0x88F5u || (++seen & 1u) == 0u) la_event(rc->ps, MRP_EVENT_RLA);",
     "hold", 0, "[TMR] MVRP: 25 of the peer's 50 LeaveAlls did not restart the LeaveAll timer"),
    ("a received MRPDU dropped before lwSRP (#990)", ADAPTER,
     "    int result = app ? mrp_rx(", "    int result = mbx_now_ms() == 29001u ? 0 : app ? mrp_rx(",
     "hold", 0, "[RX] MSRP: the peer sent 50 MRPDUs and lwSRP took 49"),
    ("every second MSRP MRPDU of the peer dropped before lwSRP (#990)", ADAPTER,
     "    int result = app ? mrp_rx(",
     "    static unsigned dropped;\n"
     "    int result = type == MRP_ETHERTYPE_MSRP && (++dropped & 1u) == 0u ? 0 : app ? mrp_rx(",
     "hold", 0, "[RX] MSRP: the peer sent 50 MRPDUs and lwSRP took 25"),
    ("a Registrar's acknowledgement on a Join timer of 28 centiseconds (#990)", ADAPTER,
     "        m->join_left[slot] = SRP_JOIN_CS;",
     "        m->join_left[slot] = !slot && mbx_now_ms() == 14180u ? 28u : SRP_JOIN_CS;",
     "licence", 0, f"MSRP: a Join timer's transmit opportunity at ms 14460, 279.997 {JOIN_SPACING}"),
    ("a periodic timer that runs once (#990)", MRP,
     "            shlan_timer_arm(&ps->pt_timer, 100u); /* restart */", "",
     "wire", 3000, "[TMR] MSRP: the periodic timer was not armed after its expiry at ms 1000"),
    ("a periodic timer of 300 centiseconds (#990)", MRP,
     "            shlan_timer_arm(&ps->pt_timer, 100u); /* restart */",
     "            shlan_timer_arm(&ps->pt_timer, 300u);",
     "wire", 3000, "[TMR] MSRP: the periodic timer had not expired by ms 2500, armed at ms 1000"),
    ("a periodic timer of 151 centiseconds, armed with 150 (#990)", MRP,
     "            shlan_timer_arm(&ps->pt_timer, 100u); /* restart */",
     "            shlan_timer_arm(&ps->pt_timer, 150u); ++ps->pt_timer.cs;",
     "wire", 3000, "[TMR] MSRP: the periodic timer was due at ms 2500 and never expired"),
    ("a periodic timer of 300 centiseconds at the run's end alone (#990)", MRP,
     "            shlan_timer_arm(&ps->pt_timer, 100u); /* restart */",
     "            static unsigned restarts;\n"
     "            shlan_timer_arm(&ps->pt_timer, ++restarts > 50u ? 300u : 100u);",
     "licence", 0, "[TMR] MSRP: the periodic timer was armed at ms 26000 for 300 cs"),
    ("a first LeaveAll drawn at 1,700 centiseconds (#990)", MRP,
     "    ps->point_to_point = point_to_point;\n    shlan_timer_arm(&ps->la_timer, leaveall_draw(ps));",
     "    ps->point_to_point = point_to_point;\n    shlan_timer_arm(&ps->la_timer, 1700u);",
     "licence", 0, "[TIME] MSRP: the peer's LeaveAll at ms 16001.043 16001.043 ms after the last LeaveAll (reset)"),
    ("a Listener's message that restarts the LeaveAll timer (#990)", MRP,
     "    struct rx_ctx        *rc = (struct rx_ctx *)raw_ctx;\n    struct mrp_priv *priv = priv_of(rc->app);",
     "    struct rx_ctx        *rc = (struct rx_ctx *)raw_ctx;\n"
     "    if (attr_type == 3) shlan_timer_arm(&rc->ps->la_timer, 1450u);\n"
     "    struct mrp_priv *priv = priv_of(rc->app);",
     "licence", 0, "[TIME] MSRP: the peer's LeaveAll at ms 16001.043 16001.043 ms after the last LeaveAll (reset)"),
    ("a JoinTime off the firmware's constant (#990)", ADAPTER,
     JOIN_CS, "#define SRP_JOIN_CS 20u",
     "wire", 3000, "[BENCH] the adapter configures a JoinTime of 20 cs, and the firmware's constant is"),
    ("a field before lwSRP's Join timer", MRP,
     "    struct shlan_timer          join_timer;",
     "    uint32_t                    join_pad;\n    struct shlan_timer          join_timer;",
     "wire", 3000, "[BENCH] a Join timer arm outside its participant's state"),
    ("the split's ACTIVE term held open", DP,
     "    assign pp_cd_srp_active_w         = i_ctl_pub.licence[ACMP_SRC_C-1:0];",
     "    assign pp_cd_srp_active_w         = '1;",
     "licence", 0, "[LIC] at ms 1 the policer reads active 0x3, admitted 0x0"),
    ("no source's SRC_SID written (#905)", MAAP,
     "\t\t\t(void)mbx_pub_src_sid(k, s, false, (uint32_t)id);\n"
     "\t\t\t(void)mbx_pub_src_sid(k, s, true, (uint32_t)(id >> 32));",
     "\t\t\t(void)id;\n\t\t\t(void)k;",
     "licence", 0, "which no Talker Advertise the split declared carries"),
)


def build(work: Path, source: Path | None, copy: Path | None) -> tuple[bool, str]:
    """The split half into work, with copy compiled in source's place."""
    args = ["make", "-s", "--no-print-directory", "-C", str(HERE), "build-twin-sp",
            f"TWIN_FW={work / 'fw'}", f"TWIN_SP_MDIR={work / 'sp'}"]
    if source == DP:
        args.append(f"DP_SRC={copy}")
    elif source is not None:
        args.append(f"TWIN_FW_ARGS=--replace {source}={copy}")
    built = subprocess.run(args, capture_output=True, text=True, env=dict(os.environ))
    return built.returncode == 0, built.stdout[-3000:] + built.stderr[-3000:]


def verdict(report: Path, status: int, scenario: str, run_ms: int) -> tuple[str, list[str]]:
    """What is wrong with one grade, or "", and its findings: the report must be there, be of this scenario and run
    length, and agree with the grader's exit status."""
    try:
        doc = json.loads(report.read_text())
        found, of = doc["findings"], (doc["measured"]["scenario"], doc["measured"]["run_ms"])
    except (OSError, ValueError, KeyError) as error:
        return f"the grader wrote no whole report ({error!r}), exit {status}", []
    if not isinstance(found, list) or not all(isinstance(f, str) for f in found):
        return "the report's findings are no list of texts", []
    if of != (scenario, run_ms):
        return f"the report is of {of[0]} to {of[1]} ms, not of {scenario} to {run_ms} ms", []
    if status != (1 if found else 0):
        return f"the grader reported {len(found)} finding(s) and gave exit {status}", []
    return "", found


def verdict_errors(work: Path) -> list[str]:
    """verdict's own control: what it must refuse and did not, and the whole grades it refused."""
    grade = {"findings": [], "measured": {"scenario": "wire", "run_ms": 3000}}
    refused = dict(grade, findings=["[TIME] one"])
    cases = (("a clean grade", grade, 0, True), ("a grade with a finding", refused, 1, True),
             ("a grader that stopped before its report", None, 1, False),
             ("a report of findings with exit 0", refused, 0, False), ("a clean report with exit 1", grade, 1, False),
             ("a report of another run", dict(grade, measured={"scenario": "wire", "run_ms": 600000}), 0, False),
             ("a report without its findings", {"measured": grade["measured"]}, 0, False),
             ("a report whose findings are null", dict(grade, findings=None), 0, False))
    errors = []
    for name, doc, status, whole in cases:
        report = work / "verdict.json"
        report.unlink(missing_ok=True)
        if doc is not None:
            report.write_text(json.dumps(doc))
        if (verdict(report, status, "wire", 3000)[0] == "") != whole:
            errors.append(f"{name} was {'refused' if whole else 'taken as whole'}")
    return errors


def run(work: Path, scenario: str, ms: int) -> tuple[str, list[str], str]:
    """One scenario on the build in work, graded: (what is wrong with the run or its grade, or ""; the findings; the
    output)."""
    capture, report = work / f"{scenario}-{ms}.json", work / f"{scenario}-{ms}-report.json"
    for old in (capture, report):
        old.unlink(missing_ok=True)
    cmd = [str(work / "sp" / "Vmilan_dp_twin_sp"), "--srptx", scenario, str(capture)]
    if ms:
        cmd += ["--ms", str(ms)]
    ran = subprocess.run(cmd, capture_output=True, text=True, cwd=HERE)
    if ran.returncode != 0 or not capture.exists():
        return f"the simulation gave exit {ran.returncode}", [], ran.stdout + ran.stderr
    grade = [sys.executable, "-B", str(HERE / "srptx_grade.py"), str(capture), "--report", str(report)]
    graded = subprocess.run(grade + (["--ms", str(ms)] if ms else []), capture_output=True, text=True, cwd=HERE)
    wrong, found = verdict(report, graded.returncode, scenario, ms or SCENARIOS[scenario].run_ms)
    return wrong, found, ran.stdout + ran.stderr + graded.stdout + graded.stderr


def main() -> int:
    """Every arm, or --only one, or --list them; the exit status is the verdict."""
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--only")
    args = ap.parse_args()
    if args.list:
        print("\n".join(name for name, *_ in ARMS))
        return 0
    arms = [a for a in ARMS if args.only in (None, a[0])]
    if not arms:
        print(f"no arm named {args.only!r}")
        return 2
    work = Path(mutant_stage.mkdtemp("srptx-mutants-", parent=HERE))
    bad = 0
    try:
        errors = verdict_errors(work)
        if errors:
            print("FAIL control: the driver's verdict: " + "; ".join(errors))
            return 1
        ok, out = build(work / "clean", None, None)
        if not ok:
            print(f"FAIL control: the tracked sources did not build\n{out}")
            return 1
        for scenario, ms in sorted({(a[4], a[5]) for a in arms}):
            wrong, found, out = run(work / "clean", scenario, ms)
            if wrong or found:
                print(f"FAIL control: the tracked sources must grade {scenario} clean{': ' + wrong if wrong else ''}\n"
                      + "\n".join(found[:5] or [out[-1500:]]))
                return 1
            print(f"ok   control: the tracked sources grade {scenario}{f' to {ms} ms' if ms else ''} clean")
        for name, src, old, new, scenario, ms, words in arms:
            text = src.read_text()
            if text.count(old) != 1:
                print(f"FAIL {name}: its anchor is not in {src.name} once")
                bad += 1
                continue
            arm = work / name.translate(str.maketrans(" '#()", "_____"))
            arm.mkdir()
            copy = arm / src.name
            copy.write_text(text.replace(old, new))
            ok, out = build(arm, src, copy)
            if not ok:
                print(f"FAIL {name}: the planted build failed, which is no catch\n{out}")
                bad += 1
                continue
            wrong, found, out = run(arm, scenario, ms)
            shutil.rmtree(arm, ignore_errors=True)
            caught = [f for f in found if words in f]
            if caught:
                print(f"ok   {name}: refused by {caught[0]}")
            else:
                print(f"FAIL {name}: {wrong or 'escaped'}; wanted {words!r}\n" + "\n".join(found[:5]) + out[-1500:])
                bad += 1
    finally:
        shutil.rmtree(work, ignore_errors=True)
    print(f"srptx mutants: {len(arms) - bad} of {len(arms)} refused")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
