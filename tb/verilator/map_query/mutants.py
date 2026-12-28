#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The planted defects the KL_map_query harness must catch.

A harness that cannot go red proves nothing. Each control below plants one
defect in a private copy of hdl/milan/query/KL_map_query.sv, builds the
harness against that copy through this directory's Makefile (MAPQ_SRC, MDIR),
at the default leg's shape unless the control names another, and requires the
run to fail on the control's OWN named check. The first four are the seam
bench's own audio-map arms (tb/verilator/milan_dp/query_seam_plants.py),
planted here at the module's ports.

The committed module is built first as the golden run and must pass. A
mutated copy that fails to build is not caught by a check, so it fails this
driver. Lint warnings do not stop a mutant's build (LINT_FLAGS): a planted
defect often leaves a signal unread. Mutant logs stay in the private
directory: their failing lines would otherwise read as failures of this suite.
The controls build and run --jobs at a time (4 by default), each in its own
directory; their lines print in the table's order, whatever order they end in.

Usage:
    python3 mutants.py              # the golden run, then every control
    python3 mutants.py --jobs 8     # eight controls at a time
    python3 mutants.py --list       # name the controls and build nothing

Exit 0 = the golden run passed and every control was caught by its check;
1 = otherwise.
"""

import argparse
import concurrent.futures as cf
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "scripts"))
import mutant_stage  # noqa: E402
SOURCE = HERE.parents[2] / "hdl" / "milan" / "query" / "KL_map_query.sv"

MAPS = "A1 selector 0 answers each dynamic port's number_of_maps"
COUNTS = "A2 selector 1 answers number_of_maps and each page's number_of_mappings"
IN_RECORDS = "A2 selector 2 answers each mapping of each input page, in cluster order"
OUT_RECORDS = "A2 selector 2 answers each mapping an output port owns, in stream channel order"
PAST_LAST = "A2 a record past the page's last mapping answers zero"
IN_ENTRY = "A3 an input entry is a mapping only when enabled and of source 0"
OUT_ENTRY = "A3 a capture entry is a port's mapping only when owned by it at a cluster it has"
NO_PORT = "A4 a port past the shape, a static port and another type answer zero"
PAST_PAGE = "A4 a page past number_of_maps answers number_of_maps and no mapping"
IN_LATENCY = "A5 a new request of an input port is taken four clocks after its page's length"
OUT_LATENCY = "A5 a new request of an output port is taken four clocks after the capture keys"
RAISES = "A6 a request change on the accepting edge raises wait on the clock it appears"
SLOT_CLOCK = "A7 the walk reads each slot once, on that slot's own clock"
HOLD = "A8 no beat is taken while the map restore holds the maps"
CLEARS = "A9 a reset during a beat clears the answer"

#: the shape with pages, unequal ports and a static port in the middle: a
#: defect in a page's place, a port's own geometry or the static ports is
#: invisible where a page is a port and every port is dynamic and alike
PAGES = {"STREAMS_N": "2", "PAGE_N": "4", "KEYS_N": "24", "IN_PORTS_N": "3", "IN_CL_N": "11", "IN_STEP_N": "3",
         "IN_MASK_N": "5", "OUT_PORTS_N": "3", "OUT_CL_N": "5", "OUT_STEP_N": "3", "OUT_MASK_N": "5"}

#: the wait term, as the module states it
WAIT_TERM = "                          && (amr_rs_hold_r || !(amap_srv_r && amap_sel_match_w));"

#: (name, old text, new text, the named check this must break, the leg's
#: Makefile variables; none is the default leg)
MUTATIONS = [
    ("takes-a-beat-without-the-live-match", WAIT_TERM,
     "                          && (amr_rs_hold_r || !amap_srv_r);", RAISES, {}),
    ("serves-on-the-walks-last-clock", WAIT_TERM,
     "                          && (amr_rs_hold_r || !(amap_done_r && amap_sel_match_w));", IN_LATENCY, {}),
    ("every-answer-reads-zero",
     "  assign pp_amap_data_w = amap_data_r;", "  assign pp_amap_data_w = 64'd0;", MAPS, {}),
    ("output-walk-ends-after-one-input-page",
     "                    && (32'(amap_walk_jq_r) == AMAP_OUT_KEYS_C - 1))))",
     "                    && (32'(amap_walk_jq_r) == AMAP_PAGE_C - 1))))", OUT_LATENCY, {}),
    ("input-walk-ends-one-slot-early",
     "                 && (32'(amap_walk_jq_r) == AMAP_PAGE_C - 1))",
     "                 && (32'(amap_walk_jq_r) == AMAP_PAGE_C - 2))", IN_LATENCY, PAGES),
    ("answer-not-held-by-the-restore", WAIT_TERM,
     "                          && !(amap_srv_r && amap_sel_match_w);", HOLD, {}),
    ("live-match-ignores-the-type",
     "  wire amap_sel_match_w = (amapq_type_r  == pp_amap_desc_type_w)\n"
     "                       && (amapq_index_r == pp_amap_desc_index_w)",
     "  wire amap_sel_match_w = (amapq_index_r == pp_amap_desc_index_w)", RAISES, {}),
    ("live-match-ignores-the-page",
     "                       && (amapq_map_r   == pp_amap_map_index_w)\n", "", RAISES, {}),
    ("live-match-ignores-the-record",
     "                       && (amapq_sel_r   == pp_amap_sel_w)\n"
     "                       && (amapq_rec_r   == pp_amap_rec_w);",
     "                       && (amapq_sel_r   == pp_amap_sel_w);", RAISES, {}),
    ("reset-leaves-an-answer",
     "      amap_data_r <= 64'd0;\n    end else begin", "      amap_data_r <= '1;\n    end else begin", CLEARS, {}),
    ("restart-keeps-the-count",
     "        amap_cnt_r    <= 16'd0;\n", "", COUNTS, {}),
    ("restart-keeps-the-ordinal",
     "        amap_seen_r   <= 8'd0;\n", "", OUT_RECORDS, {}),
    ("restart-keeps-the-record",
     "        amap_rec_r2   <= 64'd0;\n", "", PAST_LAST, {}),
    ("reserved-source-read-as-a-mapping",
     "    if (amap_in_ent_q_r[7] && !amap_in_ent_q_r[6]) begin", "    if (amap_in_ent_q_r[7]) begin", IN_ENTRY, {}),
    ("disabled-entry-read-as-a-mapping",
     "    if (amap_in_ent_q_r[7] && !amap_in_ent_q_r[6]) begin", "    if (!amap_in_ent_q_r[6]) begin", IN_ENTRY, {}),
    ("cluster-offset-from-the-reading-cursor",
     "             * AMAP_PAGE_C + 32'(amap_walk_jq_r);", "             * AMAP_PAGE_C + 32'(amap_walk_j_r);",
     IN_RECORDS, PAGES),
    ("every-page-reads-the-first",
     "            * AMAP_PAGE_C + 32'(amap_walk_j_r);", "            * 0 + 32'(amap_walk_j_r);", IN_RECORDS, PAGES),
    ("every-port-reads-from-key-0",
     "    g_c   = 32'(amap_in_pbase_w) + off_c;", "    g_c   = off_c;", IN_RECORDS, {}),
    ("page-runs-into-the-next-port",
     "                     && (off_c < 32'(amap_in_pcls_w))\n", "", COUNTS, PAGES),
    ("every-port-counts-port-0s-maps",
     "        amap_in_nmaps_w = ADP_DMAP_IN_PNMAPS_C[p];", "        amap_in_nmaps_w = ADP_DMAP_IN_PNMAPS_C[0];",
     MAPS, PAGES),
    ("static-input-port-answers",
     "                 && ADP_DMAP_IN_MASK_C[amapq_index_r[5:0]];", "                 && 1'b1;", NO_PORT, PAGES),
    ("static-output-port-answers",
     "                   && ADP_DMAP_OUT_MASK_C[amapq_index_r[5:0]];", "                   && 1'b1;", NO_PORT, PAGES),
    ("output-answers-every-page",
     "                      && (amapq_map_r == 16'd0);", "                      && 1'b1;", PAST_PAGE, {}),
    ("another-ports-entry-read-as-its-own",
     "    if (amap_out_owner_v_q_r && (amap_out_owner_q_r == amapq_index_r)", "    if (amap_out_owner_v_q_r",
     OUT_ENTRY, {}),
    ("unowned-entry-read-as-a-mapping",
     "    if (amap_out_owner_v_q_r && (amap_out_owner_q_r", "    if ((amap_out_owner_q_r", OUT_ENTRY, {}),
    ("every-output-port-has-port-0s-clusters",
     "              < 32'(ADP_DMAP_OUT_PCLS_C[p])))", "              < 32'(ADP_DMAP_OUT_PCLS_C[0])))", OUT_ENTRY,
     PAGES),
    ("stream-and-channel-exchanged",
     "      amap_out_rec_w = {16'(32'(amap_walk_jq_r) / 8), // stream_index\n"
     "                        16'(32'(amap_walk_jq_r) % 8), // stream_channel",
     "      amap_out_rec_w = {16'(32'(amap_walk_jq_r) % 8), // stream_index\n"
     "                        16'(32'(amap_walk_jq_r) / 8), // stream_channel", OUT_RECORDS, {}),
    ("cluster-read-without-its-stage",
     "                        amap_out_cluster_q_r,    // cluster_offset",
     "                        amap_out_cluster_w,      // cluster_offset", OUT_RECORDS, {}),
    ("ownership-read-without-its-stage",
     "    if (amap_out_owner_v_q_r && (amap_out_owner_q_r", "    if (amap_out_owner_v_w && (amap_out_owner_q_r",
     SLOT_CLOCK, {}),
]


def run_harness(source: Path, work: Path, leg: dict[str, str]) -> tuple[int, str]:
    """Build and run the harness against `source` at the leg's shape; return
    (status, log)."""
    command = ["make", "--no-print-directory", "run",
               f"MAPQ_SRC={source}", f"MDIR={work / 'obj'}", "LINT_FLAGS=-Wno-fatal"]
    command += [f"{var}={value}" for var, value in leg.items()]
    log_path = work / "run.log"
    with log_path.open("w") as log:
        result = subprocess.run(command, cwd=HERE, stdout=log,
                                stderr=subprocess.STDOUT, check=False)
    return result.returncode, log_path.read_text()


def failed_checks(text: str) -> list[str]:
    """The labels of the checks a run reports as failed."""
    labels = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("[FAIL] "):
            labels.append(stripped[len("[FAIL] "):])
    return labels


def caught_by(labels: list[str], check: str) -> bool:
    """A failed check matches its label exactly or carries it before its values."""
    return any(label == check or label.startswith(check + " ") for label in labels)


def judge(root: Path, original: str, mutation: tuple) -> tuple[bool, list[str]]:
    """Plant one control in its own directory under root, build and run it;
    return (caught, the lines that report it)."""
    name, old, new, check, leg = mutation
    if original.count(old) != 1:
        return False, [f"{name}: REFUSED, its planted text occurs {original.count(old)} times"]
    work = root / name
    work.mkdir()
    mutant = work / SOURCE.name
    mutant.write_text(original.replace(old, new))
    status, text = run_harness(mutant, work, leg)
    labels = failed_checks(text)
    if status != 0 and caught_by(labels, check):
        return True, [f"{name}: KILLED by its named check, {len(labels)} failing checks",
                      f"  named check: {check}"]
    reason = "it built nothing to grade" if status != 0 and not labels else "its named check passed"
    return False, [f"{name}: SURVIVED, {reason} (exit {status})", *(f"  failing: {label}" for label in labels[:5])]


def main() -> int:
    """Run the golden build, then every control; 0 when all were caught."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--list", action="store_true", help="name the controls and stop")
    parser.add_argument("--jobs", type=int, default=4, help="controls built and run at once")
    args = parser.parse_args()
    if args.jobs < 1:
        parser.error("--jobs needs a count of at least 1")
    if args.list:
        for name, _old, _new, check, leg in MUTATIONS:
            shape = " ".join(f"{var}={value}" for var, value in leg.items())
            print(f"{name}: {check}" + (f" ({shape})" if shape else ""))
        return 0

    original = SOURCE.read_text()
    missed = []
    with mutant_stage.directory("map_query_mut_") as scratch:
        root = Path(scratch)
        golden = root / "golden"
        golden.mkdir()
        status, text = run_harness(SOURCE, golden, {})
        golden_ok = status == 0 and "RESULT: PASS" in text
        print(f"golden: {'PASS' if golden_ok else 'NOT PASS'} (exit {status})")
        if not golden_ok:
            print("\n".join(text.splitlines()[-20:]))
            missed.append("golden")
        with cf.ThreadPoolExecutor(max_workers=args.jobs) as pool:
            verdicts = pool.map(lambda mutation: judge(root, original, mutation), MUTATIONS)
            for mutation, (caught, lines) in zip(MUTATIONS, verdicts):
                print("\n".join(lines), flush=True)
                if not caught:
                    missed.append(mutation[0])
    controls = len(MUTATIONS) + 1
    print(f"== map_query mutants: checks: {controls}   failures: {len(missed)} ==")
    if missed:
        print("RESULT: FAIL (" + ", ".join(missed) + ")")
        return 1
    print(f"RESULT: PASS (golden PASS, {len(MUTATIONS)} of {len(MUTATIONS)} controls killed)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
