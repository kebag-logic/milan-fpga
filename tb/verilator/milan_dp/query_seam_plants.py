#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""query_seam_plants.py - the seam bench's planted defects, each refused by the checks it names.

Each arm plants one defect into a copy of milan_datapath.sv, builds the 1x1
seam leg with `make build-qseam` and DP_SRC pointing at the copy, with
QSEAM_MDIR at a directory of its own, and runs it. An arm is caught when the
run exits non-zero, prints a line starting with "FAIL <label>" for EVERY label
the arm names, and prints a window digest different from the clean build's
(so the digest is shown to move with a defect too). The clean build must pass
first. --jobs N builds and runs N arms at once (default 4).

    python3 query_seam_plants.py
    python3 query_seam_plants.py --list
    python3 query_seam_plants.py --only NAME
    python3 query_seam_plants.py --jobs N
"""

from __future__ import annotations

import argparse
import concurrent.futures
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "scripts"))
import mutant_stage  # noqa: E402
DP = HERE.parents[2] / "hdl/milan/milan_datapath.sv"
BINARY = "Vmilan_dp_qseam"
DIGEST = re.compile(r"^\[QSEAM\] window digest (0x[0-9a-f]+)", re.MULTILINE)
Arm = tuple[str, str, str, tuple[str, ...]]

#: (name, its line(s) as tracked, the planted text, the labels of the checks that must all fail)
ARMS: tuple[Arm, ...] = (
    ("the counters window takes a beat without its live match",
     "  assign pp_ctr_wait_w = pp_ctr_req_w && !(ctr_srv2_r && ctr_sel_match_w);",
     "  assign pp_ctr_wait_w = pp_ctr_req_w && !ctr_srv2_r;",
     ("[CTR] a held gather's beat carries its own selector's answer",)),
    ("the counters window serves one stage early",
     "      ctr_srv2_r   <= pp_ctr_req_w && ctr_sel_match_w && ctr_srv1_r;",
     "      ctr_srv2_r   <= pp_ctr_req_w && ctr_sel_match_w;",
     ("[CTR] a selector asked once is answered on its fixed clock",
      "[CTR] a held gather's beat waits for its own selector")),
    ("every counters answer reads zero",
     "  assign pp_ctr_data_w = ctr_data_r;",
     "  assign pp_ctr_data_w = 32'd0;",
     ("[CTR] at least three selectors answer differently (vacuity guard)",)),
    ("the audio-map window takes a beat without its live match",
     "                          && (amr_rs_hold_r || !(amap_srv_r && amap_sel_match_w));",
     "                          && (amr_rs_hold_r || !amap_srv_r);",
     ("[AMAP] a held gather's beat carries its own selector's answer",)),
    ("the audio-map window serves on the walk's last clock",
     "                          && (amr_rs_hold_r || !(amap_srv_r && amap_sel_match_w));",
     "                          && (amr_rs_hold_r || !(amap_done_r && amap_sel_match_w));",
     ("[AMAP] a selector asked once is answered on its fixed clock",)),
    ("every audio-map answer reads zero",
     "  assign pp_amap_data_w = amap_data_r;",
     "  assign pp_amap_data_w = 64'd0;",
     ("[AMAP] at least three selectors answer differently (vacuity guard)",)),
    ("the stream-info window takes a beat without its live match",
     "                         && (!(gsi_srv2_r && gsi_sel_match_w)",
     "                         && (!gsi_srv2_r",
     ("[GSI] a held gather's beat carries its own selector's answer",)),
    ("the stream-info window serves one stage early",
     "      gsi_srv2_r   <= pp_gsi_req_w && gsi_sel_match_w && gsi_srv1_r;",
     "      gsi_srv2_r   <= pp_gsi_req_w && gsi_sel_match_w;",
     ("[GSI] a selector asked once is answered on its fixed clock",
      "[GSI] a held gather's beat waits for its own selector")),
    ("every stream-info answer reads zero",
     "  assign pp_gsi_data_w = gsi_data_r;",
     "  assign pp_gsi_data_w = 64'd0;",
     ("[GSI] at least three selectors answer differently (vacuity guard)",)),
    ("the AVB_INTERFACE pending bit is never cleared",
     "      pp_ctr_avb_pend_n = 1'b0;",
     "      pp_ctr_avb_pend_n = pp_ctr_avb_pend_r | ctr_avb_dirty_w;",
     ("[EVT] link down: one counter-change event names AVB_INTERFACE 0",)),
    ("the AVB_INTERFACE event names the clock domain",
     "          pp_ctr_evt_type_w  = DESC_AVB_INTERFACE_C;",
     "          pp_ctr_evt_type_w  = DESC_CLOCK_DOMAIN_C;",
     ("[EVT] link down: no other descriptor's counters change",
      "[EVT] link down: the event is on its fixed clock after the edge")),
    ("LINK_UP counts two per up edge",
     "ctr_linkup_r <= ctr_linkup_r + 32'd1;",
     "ctr_linkup_r <= ctr_linkup_r + 32'd2;",
     ("[EVT] at rest LINK_UP is LINK_DOWN + 1 (Milan v1.2 5.3.6.3)",
      "[EVT] link up: LINK_UP moves by one on an up edge only")),
    ("LINK_DOWN counts two per down edge",
     "ctr_linkdn_r <= ctr_linkdn_r + 32'd1;",
     "ctr_linkdn_r <= ctr_linkdn_r + 32'd2;",
     ("[EVT] link down: LINK_DOWN moves by one on a down edge only",)),
    ("the edit window never leaves the boot wait",
     "  assign pp_amap_edit_wait_w = amap_boot_busy_w;",
     "  assign pp_amap_edit_wait_w = 1'b1;",
     ("[EDIT] the boot map writer releases the edit window",)),
    ("phase 0 never opens a command",
     "      3'd0: pp_amap_edit_data_w[0] = amap_edit_dynamic_w;",
     "      3'd0: pp_amap_edit_data_w[0] = 1'b0;",
     ("[EDIT] claims: phase 0 opens an ADD on the dynamic port",
      "[EDIT] remove: phase 0 opens a REMOVE")),
    ("an ADD on a claimed channel ignores the claim",
     "          amap_edit_accept_w = !ostreaming_c\n"
     "                               && (oclaim_c\n"
     "                               ? ((obase_c == amap_edit_out_word_w)",
     "          amap_edit_accept_w = !ostreaming_c\n"
     "                               && (1'b0\n"
     "                               ? ((obase_c == amap_edit_out_word_w)",
     ("[EDIT] claims: the claimed channel to another cluster is refused",)),
    ("the same mapping twice in one ADD is refused",
     "                               ? ((obase_c == amap_edit_out_word_w)",
     "                               ? ((obase_c != obase_c)",
     ("[EDIT] claims: the same mapping again is accepted",)),
    ("an ADD on a free channel is refused",
     "                               : (!amap_edit_out_owner_v_w",
     "                               : (amap_edit_out_owner_v_w",
     ("[EDIT] claims: a free channel's first mapping is accepted",
      "[EDIT] put back: the mapping is accepted")),
    ("a REMOVE refuses the live mapping",
     "                               : (amap_edit_out_owner_v_w",
     "                               : (!amap_edit_out_owner_v_w",
     ("[EDIT] remove: the live mapping is accepted",)),
    ("a duplicate REMOVE record is refused",
     "                               ? ((obase_c == 13'd0)",
     "                               ? ((obase_c != obase_c)",
     ("[EDIT] remove: the duplicate record is accepted",)),
    ("phase 1 never commits",
     "      3'd1: pp_amap_edit_data_w[0] = amap_edit_commit_ok_w;",
     "      3'd1: pp_amap_edit_data_w[0] = 1'b0;",
     ("[EDIT] remove: phase 1 can commit", "[EDIT] put back: phase 1 can commit")),
    ("phase 3 refuses to drop the command",
     "      3'd3: pp_amap_edit_data_w[0] = 1'b1;",
     "      3'd3: pp_amap_edit_data_w[0] = 1'b0;",
     ("[EDIT] claims: phase 3 drops the command",)),
    ("phase 2 reports no change",
     "      3'd2: pp_amap_edit_data_w[0] = amap_edit_context_w",
     "      3'd2: pp_amap_edit_data_w[0] = !amap_edit_context_w",
     ("[EDIT] remove: phase 2 reports the change",
      "[EDIT] put back: phase 2 reports the change")),
    ("a commit beat raises no live-write pulse",
     "  assign amap_edit_live_wr_p = axis_resetn && amap_edit_beat_w && !amr_own_r",
     "  assign amap_edit_live_wr_p = 1'b0 && amap_edit_beat_w && !amr_own_r",
     ("[EDIT] remove: the first commit beat writes the live map once",)),
    ("a commit beat that changes nothing still pulses",
     "      && (amap_edit_in_change_w || amap_edit_out_change_w);",
     "      && 1'b1;",
     ("[EDIT] remove: the duplicate's commit beat writes nothing",)),
    ("every held clock is a new beat",
     "        amap_edit_seen_r <= 1'b1;",
     "        amap_edit_seen_r <= 1'b0;",
     ("[EDIT] put back: a commit beat held for 16 clocks writes once",)),
)


def build_and_run(mdir: Path, source: Path | None) -> tuple[int, str]:
    """make build-qseam into mdir with source, then run the seam leg: (rc, output)."""
    args = ["make", "-s", "--no-print-directory", "-C", str(HERE), "build-qseam", f"QSEAM_MDIR={mdir}"]
    if source is not None:
        args.append(f"DP_SRC={source}")
    env = dict(os.environ)
    env["VERILATOR_JOBS"] = "4"
    built = subprocess.run(args, capture_output=True, text=True, env=env)
    if built.returncode:
        return -1, (built.stdout + built.stderr)[-3000:]
    ran = subprocess.run([str(mdir / BINARY)], capture_output=True, text=True, cwd=HERE)
    return ran.returncode, ran.stdout + ran.stderr


def digest(out: str) -> str | None:
    """Return the first seam window digest in out, if there is one."""
    match = DIGEST.search(out)
    return match.group(1) if match else None


def run_arm(work: Path, arm: Arm, clean_digest: str) -> tuple[bool, str]:
    """Plant one arm, run its seam leg, and report whether every check it names refused it."""
    name, anchor, plant, labels = arm
    text = DP.read_text()
    if text.count(anchor) != 1:
        return False, f"FAIL {name}: its anchor is not in milan_datapath.sv once"
    slug = name.replace(" ", "_").replace("'", "")
    copy = work / slug / "milan_datapath.sv"
    copy.parent.mkdir(parents=True, exist_ok=True)
    copy.write_text(text.replace(anchor, plant))
    rc, out = build_and_run(copy.parent / "obj", copy)
    missing = [label for label in labels
               if not any(line.startswith(f"FAIL {label}") for line in out.splitlines())]
    moved = digest(out) not in (None, clean_digest)
    caught = rc > 0 and not missing and moved
    verdict = (f"ok   {name}: caught by {len(labels)} check(s), digest moved" if caught else
               f"FAIL {name}: rc {rc}, not failed: {missing}, digest moved: {moved}")
    if not caught:
        details = "\n".join(line for line in out.splitlines()
                            if line.startswith("FAIL") or "error" in line)
        if details:
            verdict += "\n" + details[:2000]
    return caught, verdict


def main() -> int:
    """Every arm, or --only one, or --list them; the exit status is the verdict."""
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--only")
    ap.add_argument("--jobs", type=int, default=4)
    args = ap.parse_args()
    if args.list:
        print("\n".join(name for name, *_ in ARMS))
        return 0
    arms = [a for a in ARMS if args.only in (None, a[0])]
    if not arms:
        print(f"no arm named {args.only!r}")
        return 2
    work = Path(mutant_stage.mkdtemp("qseam-plants-", parent=HERE))
    try:
        rc, out = build_and_run(work / "clean", None)
        if rc != 0 or "failures: 0" not in out or digest(out) is None:
            print(f"FAIL control: the tracked datapath must pass the seam leg (rc {rc})\n{out[-2000:]}")
            return 1
        print("ok   control: the tracked datapath passes the seam leg")
        clean = digest(out)
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
            results = list(pool.map(lambda arm: run_arm(work, arm, clean), arms))
        print("\n".join(verdict for _, verdict in results))
        bad = sum(not caught for caught, _ in results)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    print(f"seam plants: {len(arms) - bad} of {len(arms)} caught by the checks each names")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
