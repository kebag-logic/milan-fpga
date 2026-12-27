#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Run #726 packet, reset and notification checks through the parent MAC.

Build inputs come from this suite's source and flag exports. All generated
files, planted RTL copies and logs stay below --work. A mutant must fail its
named check group and then pass with exactly that group omitted. `fixed-grid`
alone may fail a second group, CADENCE, where its fixed seconds explain it
(grid_misses). Neither a build failure nor a crash counts as detection. No
submodule file is edited.
"""

import argparse
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
TX = "hdl/ieee1722/avtp/KL_talker_diag_ctx.sv"
RX = "hdl/ieee1722/crf/KL_crf_rx.sv"
AAF = "hdl/ieee1722/avtp/KL_avtp_rx_monitor_ctx.sv"
DP = "hdl/milan/milan_datapath.sv"
#: the control lane's merge, whose data input stall_egress holds
CTL_TX_MUX = ("  adp_tx_arbiter #(.DATA_WIDTH(TDATA_WIDTH), .HI_SRC_P(1'b0), .DRAIN_ABORT_P(GPTP_MII_SWITCH_P), "
              ".TO_LOG2_P(18)) ctl_tx_mux (")
GROUPS = {"tx-interval": "TX", "rx-interval": "RX", "tx-reset": "TX_RESET",
          "aaf-reset": "RX_RESET", "crf-reset": "RX_RESET",
          "rx-saturation": "RX", "late": "CADENCE", "rate": "RATE",
          "tx-nodirty": "OUTPUT_CADENCE", "fixed-grid": "PHASE",
          "egress-stall": "CADENCE"}
#: the longest gap or final wait a notification row may show, in ms
GAP_LIMIT_MS = 1025
#: the seconds the superseded grader of `fixed-grid` wants a notification in
GRID_SECONDS = (2, 3, 4)


def replace_once(text: str, old: str, new: str) -> str:
    """Apply one plant only when its source anchor is unique."""
    if text.count(old) != 1:
        raise ValueError(f"plant anchor occurred {text.count(old)} times: {old!r}")
    return text.replace(old, new)


def stall_egress(text: str) -> str:
    """Hold parent control frames for 900 ms after a 100 ms quiet period."""
    text = replace_once(text, CTL_TX_MUX, """
  logic [31:0] r726_hold_r, r726_quiet_r; logic r726_busy_r; wire r726_ready_w;
  always_ff @(posedge axis_clk) begin
    if (!axis_resetn) begin r726_hold_r <= '0; r726_quiet_r <= '0; r726_busy_r <= 1'b0; end
    else begin
      if (pp_tx_tvalid_w && pp_tx_tready_w && pp_tx_tlast_w) r726_quiet_r <= '0;
      else if (r726_quiet_r != 32'hFFFFFFFF) r726_quiet_r <= r726_quiet_r + 1;
      if (pp_tx_tvalid_w && !r726_busy_r) begin
        if (!cfg_crft_en || r726_quiet_r < 32'd100000 || r726_hold_r >= 32'd900000) begin
          r726_busy_r <= 1'b1; r726_hold_r <= '0; end
        else r726_hold_r <= r726_hold_r + 1;
      end
      if (r726_busy_r && pp_tx_tvalid_w && pp_tx_tready_w && pp_tx_tlast_w) r726_busy_r <= 1'b0;
    end
  end
  assign pp_tx_tready_w = r726_ready_w & r726_busy_r;
""" + CTL_TX_MUX)
    text = replace_once(text, """    .s_data_tvalid(pp_tx_tvalid_w), .s_data_tlast (pp_tx_tlast_w),
    .s_data_tready(pp_tx_tready_w),""", """
    .s_data_tvalid(pp_tx_tvalid_w & r726_busy_r), .s_data_tlast (pp_tx_tlast_w),
    .s_data_tready(r726_ready_w),""")
    return text


def plant(variant: str, work: Path, output_condition: str) -> dict[str, str]:
    """Stage isolated source variants; expectations remain in the MAC fixture."""
    files = {rel: (ROOT / rel).read_text() for rel in (TX, RX, AAF, DP)}
    if variant == "before":
        for rel in files:
            files[rel] = subprocess.check_output(
                ["git", "show", f"c6bd08c6:{rel}"], cwd=ROOT, text=True)
    elif variant == "tx-interval":
        files[TX] = replace_once(files[TX], "  always_ff @(posedge clk_i) begin : diag_track", """
  logic [N_CTX_P-1:0] counted_r;
  always_ff @(posedge clk_i) begin
    if (!rst_n) counted_r <= '0;
    else for (int c=0; c<N_CTX_P; c++) begin
      if (tick_p_r || (streaming_i[c] && !strm_q_r[c])) counted_r[c] <= ev_f_w[c];
      else if (ev_f_w[c]) counted_r[c] <= 1'b1;
    end
  end
  always_ff @(posedge clk_i) begin : diag_track""")
        files[TX] = replace_once(files[TX], "ftx_r[c] <= ftx_r[c] + 32'd1;",
                                "ftx_r[c] <= ftx_r[c] + 32'(!counted_r[c] || tick_p_r);")
    elif variant == "rx-interval":
        files[RX] = replace_once(files[RX], "  always_ff @(posedge clk_i) begin : engine", """
  logic counted_r;
  always_ff @(posedge clk_i) begin
    if (!rst_n || w_bind_rise_w) counted_r <= 1'b0;
    else if (iv_tick_r) counted_r <= w_acc;
    else if (w_acc) counted_r <= 1'b1;
  end
  always_ff @(posedge clk_i) begin : engine""")
        files[RX] = replace_once(files[RX], "pdu_count_o <= pdu_count_o + 32'd1;",
                                "pdu_count_o <= pdu_count_o + 32'(!counted_r || iv_tick_r);")
    elif variant == "tx-nodirty":
        files[TX] = replace_once(files[TX],
                                "ftx_r[c] <= ftx_r[c] + 32'd1;\n          dirty_p_o[c] <= 1'b1;",
                                "ftx_r[c] <= ftx_r[c] + 32'd1;")
    elif variant == "tx-reset":
        files[TX] = replace_once(files[TX], "ftx_r[c]    <= {31'd0, ev_f_w[c]};",
                                "ftx_r[c]    <= ftx_r[c];")
    elif variant == "aaf-reset":
        files[AAF] = replace_once(files[AAF], "else if (bind_zero_r) begin\n          eng_we_w    = 1'b1;",
                                 "else if (bind_zero_r) begin\n          eng_we_w    = (zero_idx_r != C_FRX_C);")
    elif variant == "crf-reset":
        files[RX] = replace_once(files[RX], "        pdu_count_o    <= '0;",
                                "        pdu_count_o    <= pdu_count_o;")
    elif variant == "rx-saturation":
        files[AAF] = replace_once(files[AAF], "if (iv_set_w[s][C_FRX_C])",
                                 "if (iv_set_w[s][C_FRX_C] && frx_acc_r[s] < 32'd65535)")
    elif variant == "late":
        files[DP] = replace_once(files[DP],
                                "assign pp_ctr_sin_dirty_w = {crf_dirty_p_w, avtprx_dirty_p_w};",
                                "assign pp_ctr_sin_dirty_w = {crf_dirty_p_w, avtprx_dirty_p_w}"
                                " & {PP_CTR_SIN_N_C{s_axi_awvalid && s_axi_awaddr == 12'hFFC}};")
    elif variant == "egress-stall":
        files[DP] = stall_egress(files[DP])
    elif variant == "rate":
        files[DP] = replace_once(files[DP], ".TIM_DIV_MS_P   (PP_TIM_DIV_MS_P),",
                                ".TIM_DIV_MS_P   (PP_TIM_DIV_MS_P / 2),")
    if output_condition == "frames-only":
        # Model the locked-PHC condition at both talker inputs. The real
        # packetizers stamp tu=0 and their completed-frame bits feed diagnostics.
        anchor = ".ts_uncertain_i (clkv_tu_w)"
        if files[DP].count(anchor) != 2:
            raise ValueError("expected AAF and CRF timestamp-uncertainty inputs")
        files[DP] = files[DP].replace(anchor, ".ts_uncertain_i (1'b0)")
    paths = {}
    for rel, text in files.items():
        dest = work / Path(rel).name
        if not dest.exists() or dest.read_text() != text:
            dest.write_text(text)
        paths[str(ROOT / rel)] = str(dest)
    return paths


def fixture_source(variant: str, work: Path) -> Path:
    """Restore the superseded grid grader in an isolated fixture for the phase control."""
    if variant != "fixed-grid":
        return HERE / "sim_nxn.cpp"
    header = replace_once((HERE / "stream_counters.hpp").read_text(),
                          "result.refresh=result.count>=2 && result.max_cyc<=refresh_limit_cyc\n"
                          "            && result.tail_cyc<=refresh_limit_cyc;", """
        (void)refresh_limit_cyc;
        std::array<int,5> bins{};
        for(const long at:times) {
            const long relative=at-start_cyc;
            if(relative>=0 && relative<5*second_cyc) ++bins[relative/second_cyc];
        }
        result.refresh=bins[2]>=1 && bins[3]>=1 && bins[4]>=1;""")
    (work / "stream_counters.hpp").write_text(header)
    source = (HERE / "sim_nxn.cpp").read_text().replace(
        '#include "../../common/verilator_harness.hpp"',
        '#include "' + str(ROOT / "tb/common/verilator_harness.hpp") + '"')
    staged = work / "sim_nxn.cpp"
    staged.write_text(source)
    return staged


def grid_misses(text: str) -> int:
    """How many CADENCE failures of a `fixed-grid` run are the old grader's own: a second without a notification in a
    row whose every gap and final wait are within the limit. After a longer silence the failure is not explained."""
    failed, in_limit, misses = False, False, 0
    for line in text.splitlines():
        cells = line.split(",")
        if "[FAIL] [726 CADENCE]" in line:
            failed = True
        elif cells[0] == "GAPS":
            in_limit = max(float(cells[8]), float(cells[9])) <= GAP_LIMIT_MS
        elif failed and len(cells) == 8 and cells[4].isdigit():
            second, notifications = int(cells[4]), int(cells[5])
            if in_limit and second in GRID_SECONDS and notifications == 0:
                misses, failed = misses + 1, False
            elif second == GRID_SECONDS[-1]:
                failed = False
    return misses


def detection_problem(variant: str, omitted: bool, returncode: int, text: str) -> str:
    """Why a plant's run is no evidence, or nothing: it must fail its own group alone, and no check without it."""
    failures = [line for line in text.splitlines() if "[FAIL]" in line]
    named = [line for line in failures if "[726 " + GROUPS[variant] + "]" in line]
    explained = grid_misses(text) if variant == "fixed-grid" else 0
    if len(failures) != len(named) + explained:
        return f"no attributable named detection: {failures}"
    if omitted:
        return f"not omitted: {named}" if named else exit_problem(returncode, bool(failures), text)
    return exit_problem(returncode, True, text) if named else "not detected"


def exit_problem(returncode: int, failing: bool, text: str) -> str:
    """Why the exit status and the harness's own result do not fit a run that fails, or does not."""
    wanted = (1, "RESULT: FAIL") if failing else (0, "RESULT: PASS")
    return "" if returncode == wanted[0] and wanted[1] in text else f"rc={returncode}, not {wanted}"


def made_up_log(cadence: bool, phase: bool, bins: tuple[int, ...], longest: float, result: str) -> str:
    """One notification row as the fixture prints it."""
    fail = "  [FAIL] [726 {}] made up got=0x0 exp=0x1"
    return "\n".join([fail.format("CADENCE")] * cadence + [fail.format("PHASE")] * phase +
                     [f"GAPS,1,5,0,0,0,4,1000.0,{longest},990.0,1.7"] +
                     [f"1,5,0,0,{second},{n},1000.0,{longest}" for second, n in enumerate(bins)] +
                     [f"RESULT: {result}"])


def self_test() -> int:
    """The verdict on made-up runs of `fixed-grid`: which are evidence, and which must stop the campaign."""
    drifted, full = (1, 1, 0, 1, 1), (1, 1, 1, 1, 1)
    ok = made_up_log(False, True, full, 1001.0, "FAIL")
    owed = made_up_log(True, True, drifted, 1001.0, "FAIL")
    cases = (("PHASE alone", False, 1, ok, True),
             ("CADENCE in the row with the empty second", False, 1, owed, True),
             ("the same with PHASE omitted", True, 1, made_up_log(True, False, drifted, 1001.0, "FAIL"), True),
             ("nothing left with PHASE omitted", True, 0, made_up_log(False, False, full, 1001.0, "PASS"), True),
             ("CADENCE with every second full", False, 1, made_up_log(True, True, full, 1001.0, "FAIL"), False),
             ("the empty second is in another row", False, 1,
              "\n".join((made_up_log(True, True, full, 1001.0, ""), made_up_log(False, True, drifted, 1001.0, "FAIL"))),
              False),
             ("the empty second is one the old grader skips", False, 1,
              made_up_log(True, True, (1, 0, 1, 1, 1), 1001.0, "FAIL"), False),
             ("a real silence empties the second", False, 1, made_up_log(True, True, drifted, 2002.0, "FAIL"), False),
             ("CADENCE without PHASE", False, 1, made_up_log(True, False, drifted, 1001.0, "FAIL"), False),
             ("another group fails too", False, 1, ok.replace("\nGAPS", "\n[FAIL] [726 RATE] made up\nGAPS"), False),
             ("PHASE fails though omitted", True, 1, ok, False),
             ("a crash after the failure", False, -11, ok, False),
             ("no failure", False, 0, made_up_log(False, False, full, 1001.0, "PASS"), False))
    wrong = [what for what, omitted, returncode, text, evidence in cases
             if (detection_problem("fixed-grid", omitted, returncode, text) == "") != evidence]
    print(f"stream counter plants, self-test: {len(cases)} made-up runs, {len(wrong)} judged wrong {wrong or ''}")
    return bool(wrong)


def run(shape: int, variant: str, work: Path, verilator: str, output_condition: str) -> None:
    """Build the requested shape and require clean or attributable detection/escape results."""
    work.mkdir(parents=True, exist_ok=True)
    # Preserve the fixture's repository-relative descriptor paths without
    # writing ROM images or object files into the checkout.
    for name in ("configs", "sw", "hdl", "scripts", "avdecc", "protocol-processor"):
        path = work / name
        if not path.exists():
            path.symlink_to(ROOT / name, target_is_directory=True)
    runtime = work / "tb/verilator/milan_dp"
    runtime.mkdir(parents=True, exist_ok=True)
    flags = shlex.split(subprocess.check_output(
        ["make", "--no-print-directory", "-s", "print-dp-vflags"], cwd=HERE, text=True))
    flags = [f.replace("../../../", str(ROOT) + "/") for f in flags
             if not f.startswith(("-GDIAG_TICK", "-GLDIAG_IVAL"))]
    flags[flags.index("-j") + 1] = "2"
    config = "endstation_ax7101_1x1_tdm8" if shape == 1 else "endstation_ax7101_8x8"
    slots = 8 if shape == 1 else 32
    flags.insert(0, "+incdir+" + str(ROOT / "configs/generated" / config))
    flags += ["-GDIAG_TICK_CYC_P=1000000", "-GLDIAG_IVAL_CYC_P=1000000",
              "-GMILAN_CLK_FREQ_HZ=50000000", "-GPP_TIM_DIV_US_P=1",
              "-GPP_TIM_DIV_MS_P=1000", f"-GN_STREAMS={shape}",
              "-GTALKER_WIRE_CHANS_P=8", "-GAUDIO_IF_MASTER_P=1",
              f"-GAUDIO_IF_SLOTS_P={slots}",
              f"-GAUDIO_IF_CLK_HZ_P={24576000 if shape == 1 else 98304000}",
              f"-GAUDIO_MMCM_DIV_P={43 if shape == 1 else 44}",
              "-GI2SPB_P=0", "-GLPF_P=0", "-CFLAGS",
              f"-DNSTREAMS_TB={shape} -DTDM_SLOTS_TB={slots} -DMS_CYC_TB=1000 -DSTREAM_COUNTERS_TB=1 "
              f"-DCOUNTERS_FRAMES_ONLY_TB={int(output_condition == 'frames-only')}",
              "--Mdir", str(work / "obj")]
    sources = shlex.split(subprocess.check_output(
        ["make", "--no-print-directory", "-s", "print-srcs"], cwd=HERE, text=True))
    sources = [str((HERE / s).resolve()) for s in sources]
    replacements = plant(variant, work, output_condition)
    sources = [replacements.get(s, s) for s in sources]
    with (work / "build.log").open("w") as log:
        subprocess.run([verilator, *flags, *sources, str(fixture_source(variant, work)),
                        "-o", "stream_counters"], cwd=work, stdout=log,
                       stderr=subprocess.STDOUT, check=True)
    for script, output in (("protocol-processor/hdl/acmp/rom/gen_ltn_rom.py", "ltn_rom.hex"),
                           ("protocol-processor/hdl/aecp/ucode/gen_ucode.py", "ucode.hex")):
        subprocess.run([sys.executable, str(ROOT / script), "-o", output],
                       cwd=runtime, check=True)
    env = dict(os.environ)
    env.pop("COUNTERS_OMIT_CHECK", None)
    exe = work / "obj/stream_counters"
    for omitted in (None, GROUPS[variant]) if variant in GROUPS else (None,):
        name = "escape.log" if omitted else "run.log"
        if omitted:
            env["COUNTERS_OMIT_CHECK"] = omitted
        with (work / name).open("w") as log:
            result = subprocess.run([str(exe)], cwd=runtime, env=env,
                                    stdout=log, stderr=subprocess.STDOUT, check=False)
        text = (work / name).read_text()
        failures = [line for line in text.splitlines() if "[FAIL]" in line]
        if variant in GROUPS:
            problem = detection_problem(variant, omitted is not None, result.returncode, text)
            if problem:
                raise RuntimeError(f"{variant}/{name}: {problem}")
        elif variant == "before":
            expected = {"TX", "RX", "CADENCE"}
            found = {group for group in expected
                     if any("[726 " + group + "]" in f for f in failures)}
            if (result.returncode != 1 or found != expected or
                    any(not any("[726 " + group + "]" in f for group in expected)
                        for f in failures)):
                raise RuntimeError(f"baseline lacks named TX/RX/CADENCE defects: {failures}")
        elif result.returncode != 0 or failures or "RESULT: PASS" not in text:
            raise RuntimeError(f"{variant}/{name}: rc={result.returncode}, {failures}")
        print(f"{shape}x{shape} {variant} {output_condition} {name}: rc={result.returncode}, failures={len(failures)}")
        if variant == "clean":
            print(next(line for line in text.splitlines() if "RESULT: PASS" in line))


def main() -> None:
    """Select the shape, plant and output condition for a scratch-only run."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path)
    parser.add_argument("--selftest", action="store_true", help="judge made-up runs, build nothing")
    parser.add_argument("--shape", type=int, choices=(1, 8), default=1)
    parser.add_argument("--variant", choices=("clean", "before", *GROUPS), default="clean")
    parser.add_argument("--output-condition", choices=("uncertain", "frames-only"),
                        help="default: frames-only for tx-nodirty, uncertain otherwise")
    args = parser.parse_args()
    if args.selftest:
        sys.exit(self_test())
    condition = args.output_condition or ("frames-only" if args.variant == "tx-nodirty" else "uncertain")
    if args.variant == "tx-nodirty" and condition != "frames-only":
        parser.error("tx-nodirty requires the frames-only output condition")
    verilator = os.environ.get("VERILATOR", "verilator")
    if args.work:
        run(args.shape, args.variant, args.work.resolve(), verilator, condition)
    else:
        with tempfile.TemporaryDirectory(prefix="stream-counters-") as work:
            run(args.shape, args.variant, Path(work), verilator, condition)


if __name__ == "__main__":
    main()
