# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""census_plants.py - the defects publication_census.py --selftest elaborates, each refused by its own words.

Each plant edits a copy of one source the census elaborates: the datapath,
the processor wrapper, the first copy of a file the datapath includes, or
the file of a moved module (census_elab.MOVED), which the census reads with
the datapath.
Every edit's old text must occur exactly once, so a plant whose fixture moved
fails the self-test instead of passing it unplanted. The reviewers' probes of
#665 are reproduced form for form: R582-2's census_probes.py and R583-2's
census_escape_probe.py (comment 6094461419), R582-3's and R583-3's
census_cone_probe.py (comment 6095903333), R582-4's census_block_probe.py and
R583-4's r583_4_census_probes.py (comment 6097292237), each escaping form
beside its plain-assign control.

A plant that instantiates a probe module defines it after the datapath's
``endmodule``, so the elaborator knows its ports: an input of any module is
the wire. A plant's words are one string, or several one finding must carry:
a cone plant is refused by its read's row and the port it reaches, a form the
front end or the elaborator refuses by that tool's words.

Each plant names the census rule (census_rules.RULES) whose removal must let
it through, and the self-test removes that rule and requires it to be: a plant
refused by sv2v or Yosys themselves names none. A plant elaborates at the
recipe's shape unless it names others: ``("N_STREAMS", 2)`` is the first
shape the builder builds that binds N_STREAMS to 2 or more, so a branch only
such shapes build is in the netlist it is judged on (#665, comment
6100024293: R583-5's S1 to S3, R582-5's arms B and E).
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

from census_rules import RULES

#: The class-D wire every first-hop probe reads, and the sites the plants anchor on.
WIRE = "pp_cd_srp_over_limit_w"
WIRE_DECL = "  wire                       pp_cd_srp_over_limit_w;"
CRF_STAT = "    crft_stat_c[4]     = 1'b0;"
CRF_DECL = "  wire crft_class_a_w = (ACMP_SRC_C > N_STREAMS) &"
VLAN_EN = "    .vlan_en_i  (crft_class_a_w),"
OVER_LIMIT = "      .srp_over_limit_o        (pp_cd_srp_over_limit_w),\n"
CLASS_A_PRIO = "      .srp_class_a_prio_o      (pp_cd_srp_class_a_prio_w),"
DOMAIN_CHANGE = ".srp_domain_change_o     (pp_cd_srp_domain_change_w),"
TLK_GATE = "    .i_tlk_gate_v         (8'(aaf_stream_en_w)),"
MAAP_INTERNAL = "      .cfg_maap_internal_i     (1'b0),"
STARTED_ACCEPT = ("  wire [ACMP_SINKS_C-1:0] acmpl_stopped_v_w = acmpl_bound_v_w\n"
                  "                                              & ~{};")
#: The datapath's last line: probe modules are defined after it.
TAIL = "\n`default_nettype wire\n"
#: Round 7's fixtures: a datapath output, the answer face's change strobe, the
#: wrapper and CSR instances, a CSR read-back input, the started port, and the
#: AAF stream gate of streams 1 and up, which no one-stream shape builds.
OUTPUT = "  output wire        o_desc_mem_req_valid,\n"
AVB_CHG = "  wire gsi_avb_chg_w = gsi_gm_chg_w"
SHADOW_CELL = "    ) pp_shadow ("
CSR_INST = "  ) csr ("
AVAIL_INDEX = "    .i_adp_available_index(adp_available_index),"
STARTED_DECL = "    output logic [N_STREAM_IN_P-1:0]   aecp_strm_started_o,"
STARTED_INNER = "      .aecp_strm_started_o (aecp_strm_started_o),"
STARTED_CONN = "      .aecp_strm_started_o (pp_aecp_strm_started_w),"
#: The datapath output a plant drives from an answer face's data, and the
#: last lines of each moved answer face, before which a plant inside it goes.
IDENTIFY = "  assign o_identify = 1'b0;"
STQ = "KL_stream_query"
MAPQ = "KL_map_query"
MAPR = "KL_map_records"
FACE_END = "endmodule\n`default_nettype wire\n"
STREAM_GATE = "           (acmp_talker_active_aaf_w[gs] & lwsrp_stream_gate[gs]));"
#: The shapes a branch needs: more than one stream, the loopback lane.
STREAMS = ("N_STREAMS", 2)
LOOPBACK = ("LOOPBACK_P", 1)
#: A class-D output in the wrapper: its declaration and the processor port that drives it.
SHADOW_OVER_LIMIT = "    output logic                         srp_over_limit_o,"
SHADOW_OVER_LIMIT_INNER = "      .srp_over_limit_o        (srp_over_limit_o),"
SHADOW_BOUND_EID = "    output logic [N_STREAM_IN_P*64-1:0]  acmp_bound_eid_o,"
SHADOW_BOUND_EID_INNER = "      .acmp_bound_eid_o        (acmp_bound_eid_o),"
#: The instances of the moved modules (census_elab.MOVED): an input of each that a
#: plant feeds a status read into, and the first and last lines of each instance.
CTRQ_LINKUP = "      .ctr_linkup_r        (ctr_linkup_r),"
CTRQ_HEAD = "  KL_counter_query #("
ARB_DIRTY = "      .tkd_dirty_p_w      (tkd_dirty_p_w),"
ARB_HEAD = "  KL_ctr_change_arb #("
ARB_TAIL = "      .pp_ctr_evt_index_w (pp_ctr_evt_index_w)\n    );"
MAPQ_OWNED = "      .amap_out_owner_v_r   (amap_out_owner_v_r),"
#: The processor wrapper's last line, and an arbiter instance with every input tied off: inside a blackbox it
#: reaches sv2v's output but holds nothing in the elaborated hierarchy.
WRAPPER_END = "\nendmodule\n\n`default_nettype wire\n"
HIDDEN_ARB = ("\n  KL_ctr_change_arb #(\n    .PP_CTR_SIN_N_C(1), .ACMP_SRC_C(1), .DESC_STREAM_INPUT_C(16'h0005),\n"
              "    .DESC_STREAM_OUTPUT_C(16'h0006), .DESC_AVB_INTERFACE_C(16'h0009), .DESC_CLOCK_DOMAIN_C(16'h0024)\n"
              "  ) u_probe_arb (\n    .axis_clk(1'b0), .axis_resetn(1'b0),\n"
              "    .pp_ctr_sin_dirty_w(1'b0), .tkd_dirty_p_w(1'b0),\n"
              "    .ctr_avb_dirty_w(1'b0), .ctr_ckd_dirty_w(1'b0),\n"
              "    .pp_ctr_evt_valid_w(), .pp_ctr_evt_type_w(), .pp_ctr_evt_index_w()\n  );\n")
#: The words refusing a moved module no elaboration of the full census holds.
UNHELD = "census_elab.MOVED lists KL_ctr_change_arb, which no shape or placement the census elaborated holds"
#: Generate conditions the recipe's all-fabric shape does not build but another elaboration
#: of the full census does: the arbiter's only instance under one is legal.
HELD_ELSEWHERE = (("N_STREAMS > 1", "the multi-stream shapes"), ("CTRL_SPLIT_P != 0", "the split placement"))
#: The included files the include plants write into: one the module body
#: includes, one included before the module.
SHAPE_INCLUDE = "gen/adp_shape_defaults.svh"
#: The datapath's include of it; milan_csr includes the same file, so a plant guards its text to the datapath.
SHAPE_LINE = '  `include "gen/adp_shape_defaults.svh"'
EVENTS_INCLUDE = "ethernet_events.svh"

#: The status and answer-face consumers the cone plants route, and the row each read is keyed by.
TALKER_DECLARED = "lwsrp_talker_declared"
#: The answer face's data, which every GET_STREAM_INFO read reaches through
#: u_stream_query: a plant routing it is refused by the registrar's declare
#: state's read into that cell.
GSI_DATA = "pp_gsi_data_w"
RES_ACTIVE = "lwsrp_res_active"
ROW = {TALKER_DECLARED: ("pp_cd_srp_tk_decl_state_w -> lwsrp_talker_declared:", "status"),
       GSI_DATA: ("pp_cd_srp_tk_decl_state_w -> u_stream_query.pp_cd_srp_tk_decl_state_w:", "processor"),
       RES_ACTIVE: ("pp_cd_srp_active_w -> lwsrp_res_active:", "status")}
#: R583-3's sink: another module's input port, which is the wire.
SINK = "  KL_probe_sink u_probe_sink (.a_i(probe_q));\n"
#: The probe modules, defined after the datapath.
SINK_MOD = "module KL_probe_sink (input logic [1:0] a_i, input logic [1:0] a_o);\nendmodule\n"
BUF_MOD = "module KL_probe_buf (input logic [1:0] a, output logic y_o);\n  assign y_o = |a;\nendmodule\n"
#: The edit feeding a status read into the moved map face, through the owner bits of its capture entries.
MAPQ_FED = (MAPQ_OWNED, MAPQ_OWNED.replace("(amap_out_owner_v_r)",
                                           f"(amap_out_owner_v_r ^ {{AMAP_OUT_KEYS_C{{{TALKER_DECLARED}}}}})"))
#: The edit feeding a status read into the moved map writer, through its roll-back input.
MAPR_ROLL_BACK = "      .pp_restore_rb_w        (pp_restore_rb_w),"
MAPR_FED = (MAPR_ROLL_BACK, MAPR_ROLL_BACK.replace("(pp_restore_rb_w)", f"(pp_restore_rb_w ^ {TALKER_DECLARED})"))
#: The words of a form the front end refuses, and of one the elaborator refuses.
SV2V = "the front end (sv2v) refused the datapath"
YOSYS = "the elaborator (Yosys) refused the datapath"
OPENER = "an escaped name holds a comment opener"


@dataclass(frozen=True)
class Plant:
    """One planted defect: the source it edits, its (old, new) edits, the words its finding must carry,
    the rule whose removal lets it through, and the shapes it is elaborated in."""

    what: str
    where: str                              # "datapath", "wrapper", "toolchain", an included file's name
                                            # or a moved module's name
    edits: tuple[tuple[str, str], ...]
    word: str | tuple[str, ...] | None      # None: a control, which must give no finding
    rule: str | None = None                 # None: refused by sv2v, Yosys or several rules, or a control
    at: tuple[Any, ...] = ("recipe",)       # "recipe", "every" shape, or (parameter, least) for the first binding it
    also: tuple[tuple[str, str], ...] = ()  # a wrapper plant's edits to the datapath
    split: bool = False                     # also censused in the split elaboration (census_split.py)
    alone: bool = False                     # without its rule the plant must give no finding at all

    def __post_init__(self) -> None:
        if self.rule is not None and self.rule not in RULES:
            raise KeyError(f"plant {self.what!r} names no census rule {self.rule}")


def unmapped(consumer: str, wire: str = WIRE) -> str:
    """The words refusing a read of wire into consumer that no row names."""
    return f"unmapped read: {wire} -> {consumer} reaches"


def reaches(sig: str, end: str) -> tuple[str, str, str]:
    """The words refusing a cone plant: sig's read row, counted in its class, reaching the wire at end."""
    row, kind = ROW[sig]
    return row, f"counted as {kind}, but it reaches the wire at", end


def modules(*text: str) -> tuple[str, str]:
    """The edit defining probe modules after the datapath."""
    return TAIL, TAIL + "".join(text)


def arb_under(opener: str, closer: str) -> tuple[tuple[str, str], ...]:
    """The edits placing the arbiter's only instance between opener and closer: a generate branch or an ifdef."""
    return (ARB_HEAD, f"{opener}\n{ARB_HEAD}"), (ARB_TAIL, f"{ARB_TAIL}\n{closer}")


def routed(decl: str, *mods: str) -> tuple[tuple[str, str], ...]:
    """R583-2's probe shape: decl placed before the CRF talker's C-TAG enable,
    and probe_w ANDed into that talker's vlan_en_i, which is on the wire."""
    return ((CRF_DECL, decl + CRF_DECL), (VLAN_EN, "    .vlan_en_i  (crft_class_a_w & ~probe_w),"),
            *((modules(*mods),) if mods else ()))


def anchored(decl: str, *mods: str) -> tuple[tuple[str, str], ...]:
    """R583-3's probe shape: decl placed before the CRF talker's C-TAG enable, a probe module's input its sink."""
    return ((CRF_DECL, decl + CRF_DECL), modules(SINK_MOD, *mods))


def on_crf(decl: str, term: str) -> tuple[tuple[str, str], ...]:
    """R582-2's probe shape: decl placed before the CRF talker's C-TAG enable, and term ANDed into it."""
    return ((CRF_DECL, decl + CRF_DECL.replace("=", f"= {term} &", 1)),)


#: The width of each routed net that is not two bits: an implicit .name connection takes the net's own.
WIDTH = {GSI_DATA: 64}


def dot_mod(port: str) -> str:
    """A probe module with an input named port, as wide as that net, for an implicit .name connection."""
    return f"module KL_probe_dot (input logic [{WIDTH.get(port, 2) - 1}:0] {port}, output logic y_o);\nendmodule\n"


def cone_plants(sig: str) -> list[Plant]:
    """R582-3's part 1 forms, each routing sig onto the CRF talker's vlan_en_i,
    and R583-3's event control and _o-named input port, for one status or
    answer-face consumer."""
    return [
        Plant(f"R582-3: {sig} routed to the wire by a plain assign (its control)", "datapath",
              routed(f"  wire probe_w;\n  assign probe_w = |{sig};\n"), reaches(sig, "crf_tx.vlan_en_i"),
              rule="off-wire"),
        Plant(f"R582-3: {sig} routed to the wire by a positional port", "datapath",
              routed(f"  wire probe_w;\n  KL_probe_buf u_probe_pos ({sig}, probe_w);\n", BUF_MOD),
              reaches(sig, "u_probe_pos.a"), rule="off-wire"),
        Plant(f"R582-3: {sig} routed to the wire by an implicit .name port", "datapath",
              routed(f"  wire probe_w;\n  KL_probe_dot u_probe_dot (.{sig}, .y_o(probe_w));\n", dot_mod(sig)),
              reaches(sig, f"u_probe_dot.{sig}"), rule="off-wire"),
        Plant(f"R582-3: {sig} routed to the wire by a case item label", "datapath",
              routed("  logic probe_w;\n  always_comb begin\n    probe_w = 1'b0;\n    unique case (1'b1)\n"
                     f"      {sig}[0]: probe_w = 1'b1;\n      default: probe_w = 1'b0;\n    endcase\n  end\n"),
              reaches(sig, "crf_tx.vlan_en_i"), rule="off-wire"),
        Plant(f"R582-3: {sig} routed to the wire by a function body's return", "datapath",
              routed(f"  function automatic logic probe_f();\n    return |{sig};\n  endfunction\n"
                     "  wire probe_w;\n  assign probe_w = probe_f();\n"),
              reaches(sig, "crf_tx.vlan_en_i"), rule="off-wire"),
        Plant(f"R583-3: {sig} as a register's event control", "datapath",
              anchored(f"  logic probe_q;\n  always_ff @(posedge {sig}[0]) probe_q <= 1'b1;\n" + SINK),
              reaches(sig, "u_probe_sink.a_i"), rule="off-wire"),
        Plant(f"R583-3: {sig} on an input port whose name ends in _o", "datapath",
              anchored(f"  KL_probe_sink u_probe_sink (.a_o({sig}));\n"), reaches(sig, "u_probe_sink.a_o"),
              rule="off-wire"),
    ]


def block_plants(sig: str) -> list[Plant]:
    """R582-4's procedural-block forms (E1 to E6) and their controls, each driving
    probe_q from sig into a probe module's input."""
    d = "  logic [1:0] probe_a, probe_q;\n"
    sink = reaches(sig, "u_probe_sink.a_i")
    return [
        Plant(f"R582-4: {sig}, always_ff begin, an if-begin block (its control)", "datapath", anchored(
            d + f"  always_ff @(posedge axis_clk) begin if ({sig} != '0) begin probe_a <= '1; probe_q <= '1; end "
            "end\n" + SINK), sink, rule="off-wire"),
        Plant(f"R582-4 E1: {sig}, always_ff with no begin after the event control", "datapath", anchored(
            d + f"  always_ff @(posedge axis_clk) if ({sig} != '0) begin probe_a <= '1; probe_q <= '1; end\n"
            + SINK), sink, rule="off-wire"),
        Plant(f"R582-4 E2: {sig}, always_ff with no begin, if/else", "datapath", anchored(
            d + f"  always_ff @(posedge axis_clk) if ({sig} != '0) probe_a <= '1; else probe_q <= '1;\n" + SINK),
            sink, rule="off-wire"),
        Plant(f"R582-4 E3: {sig}, always_comb with no begin, case", "datapath", anchored(
            d + f"  always_comb case ({sig}) '0: probe_a = '1; default: probe_q = '1; endcase\n" + SINK), sink,
            rule="off-wire"),
        Plant(f"R582-4 E4: {sig}, an event control qualified by iff", "datapath", anchored(
            d + f"  always_ff @(posedge axis_clk iff (axis_resetn)) begin if ({sig} != '0) begin probe_a <= '1; "
            "probe_q <= '1; end end\n" + SINK), (SV2V, "iff")),
        Plant(f"R582-4: {sig}, a plain blocking assignment (its control)", "datapath", anchored(
            d + f"  always_ff @(posedge axis_clk) begin probe_a <= '0; probe_q = {sig}; end\n" + SINK), sink,
            rule="off-wire"),
        Plant(f"R582-4 E5: {sig}, a compound assignment |=", "datapath", anchored(
            d + f"  always_ff @(posedge axis_clk) begin probe_a <= '0; probe_q |= {sig}; end\n" + SINK), sink,
            rule="off-wire"),
        Plant(f"R582-4: {sig}, alias with the consumer on the right (its control)", "datapath", anchored(
            f"  wire [1:0] probe_q;\n  alias probe_q = {sig};\n" + SINK), (SV2V, "Parse error")),
        Plant(f"R582-4 E6: {sig}, alias with the consumer on the left", "datapath", anchored(
            f"  wire [1:0] probe_q;\n  alias {sig} = probe_q;\n" + SINK), (SV2V, "Parse error")),
    ]


def beginless_plants(sig: str) -> list[Plant]:
    """R583-4's F1 forms: a procedural block with no outer begin, or an event
    control nesting parentheses, its else branch's register on a probe input."""
    d = "  logic probe_a, probe_q;\n"
    sink = reaches(sig, "u_probe_sink.a_i")
    return [
        Plant(f"R583-4: {sig}, begin-less always_ff, if/else", "datapath", anchored(
            d + f"  always_ff @(posedge axis_clk) if ({sig}[0]) probe_a <= 1'b0; else probe_q <= 1'b1;\n" + SINK),
            sink, rule="off-wire"),
        Plant(f"R583-4: {sig}, begin-less always_ff, if/else with begin/end branches", "datapath", anchored(
            d + f"  always_ff @(posedge axis_clk) if ({sig}[0]) begin probe_a <= 1'b0; end\n"
            "  else begin probe_q <= 1'b1; end\n" + SINK), sink, rule="off-wire"),
        Plant(f"R583-4: {sig}, begin-less always_ff, a case's default item", "datapath", anchored(
            d + f"  always_ff @(posedge axis_clk) case ({sig}[0]) 1'b1: probe_a <= 1'b0; "
            "default: probe_q <= 1'b1; endcase\n" + SINK), sink, rule="off-wire"),
        Plant(f"R583-4: {sig}, an event control nesting parentheses", "datapath", anchored(
            d + "  always_ff @(posedge axis_clk or negedge (axis_resetn)) begin\n"
            f"    if (!axis_resetn) probe_q <= 1'b0;\n    else if ({sig}[0]) probe_a <= 1'b0;\n"
            "    else probe_q <= 1'b1;\n  end\n" + SINK), sink, rule="off-wire"),
        Plant(f"R583-4: {sig}, the same if/else inside begin/end (its control)", "datapath", anchored(
            d + f"  always_ff @(posedge axis_clk) begin\n    if ({sig}[0]) probe_a <= 1'b0;\n"
            "    else probe_q <= 1'b1;\n  end\n" + SINK), sink, rule="off-wire"),
    ]


PLANTS = (
    # ---- the census's own defects ------------------------------------------
    Plant("an unmapped read on the wire", "datapath",
          (("(|pp_cd_srp_tk_decl_state_w[2*CRF_DECL_SLOT_C +: 2]);",
            f"(|pp_cd_srp_tk_decl_state_w[2*CRF_DECL_SLOT_C +: 2]) & ~{WIRE};"),),
          unmapped("crft_class_a_w"), rule="unmapped"),
    Plant("an unmapped read in a declaration's initialiser", "datapath",
          ((CRF_DECL, "  wire planted_w = |pp_cd_srp_granted_slope_bps_w;\n"
                      + CRF_DECL.replace("=", "= planted_w &", 1)),),
          unmapped("planted_w", "pp_cd_srp_granted_slope_bps_w"), rule="unmapped"),
    Plant("an unmapped read in an always block's condition", "datapath",
          ((CRF_STAT, CRF_STAT + "\n    if (pp_cd_srp_lstn_decl_state_w[0]) crft_stat_c[4] = 1'b1;"),),
          unmapped("crft_stat_c", "pp_cd_srp_lstn_decl_state_w"), rule="every-input"),
    Plant("a status read on the wire", "datapath",
          ((VLAN_EN, "    .vlan_en_i  (lwsrp_talker_declared),"),),
          reaches(TALKER_DECLARED, "crf_tx.vlan_en_i"), rule="off-wire"),
    Plant("the started level dropped from the accept", "datapath",
          ((STARTED_ACCEPT.format("pp_aecp_strm_started_w"), STARTED_ACCEPT.format("pp_cd_acmp_bound_w")),),
          unmapped("acmpl_stopped_v_w", "pp_cd_acmp_bound_w"), rule="unmapped"),
    # ---- R582-2's probes ----------------------------------------------------
    Plant("R582-2: a class-D output wired off the pp_cd_ prefix and read on the wire", "datapath",
          ((DOMAIN_CHANGE, ".srp_domain_change_o     (probe_dom_chg_w),"),
           *on_crf("  wire probe_dom_chg_w;\n", "~probe_dom_chg_w")),
          unmapped("crft_class_a_w", "probe_dom_chg_w"), rule="unmapped"),
    Plant("R582-2: an alias wire read on the wire", "datapath",
          on_crf(f"  wire probe_alias_w = {WIRE};\n", "~probe_alias_w"), unmapped("probe_alias_w"), rule="unmapped"),
    Plant("R582-2: a case selector in an always block", "datapath",
          ((CRF_STAT, CRF_STAT + f"\n    case ({WIRE}) 1'b1: crft_stat_c[4] = 1'b1; "
                                 "default: crft_stat_c[4] = 1'b0; endcase"),),
          unmapped("crft_stat_c"), rule="every-input"),
    Plant("R582-2: a case item label in an always block", "datapath",
          ((CRF_STAT, CRF_STAT + f"\n    case (1'b1) {WIRE}: crft_stat_c[4] = 1'b1; "
                                 "default: crft_stat_c[4] = 1'b0; endcase"),),
          unmapped("crft_stat_c"), rule="every-input"),
    Plant("R582-2: a function body called on the wire", "datapath",
          on_crf(f"  function automatic logic probe_f();\n    probe_f = {WIRE};\n  endfunction\n", "~probe_f()"),
          unmapped("crft_class_a_w"), rule="unmapped"),
    # ---- R583-2's probes ----------------------------------------------------
    Plant("R583-2: a plain assign on the wire (its control)", "datapath",
          routed(f"  wire probe_w;\n  assign probe_w = {WIRE};\n"), unmapped("probe_w"), rule="unmapped"),
    Plant("R583-2: a case item label in an always_comb", "datapath",
          routed("  logic probe_w;\n  always_comb begin\n    probe_w = 1'b0;\n    unique case (1'b1)\n"
                 f"      {WIRE}: probe_w = 1'b1;\n      default: probe_w = 1'b0;\n    endcase\n  end\n"),
          unmapped("probe_w"), rule="every-input"),
    Plant("R583-2: a positional port connection", "datapath",
          routed(f"  wire probe_w;\n  KL_probe_buf u_probe_pos ({WIRE}, probe_w);\n", BUF_MOD),
          unmapped("u_probe_pos.a"), rule="unmapped"),
    Plant("R583-2: an implicit .name port connection", "datapath",
          routed(f"  wire probe_w;\n  KL_probe_dot u_probe_dot (.{WIRE}, .y_o(probe_w));\n", dot_mod(WIRE)),
          unmapped(f"u_probe_dot.{WIRE}"), rule="unmapped"),
    Plant("R583-2: a function body's return", "datapath",
          routed(f"  function automatic logic probe_f();\n    return {WIRE};\n  endfunction\n"
                 "  wire probe_w;\n  assign probe_w = probe_f();\n"),
          unmapped("probe_w"), rule="unmapped"),
    # ---- the cone: R582-3's and R583-3's probes ----------------------------
    *cone_plants(TALKER_DECLARED),
    *cone_plants(GSI_DATA),
    Plant("R582-3 part 2: a positional port naming a status consumer, its output unused", "datapath",
          anchored(f"  wire probe_w;\n  KL_probe_buf u_probe_pos ({TALKER_DECLARED}, probe_w);\n", BUF_MOD),
          reaches(TALKER_DECLARED, "u_probe_pos.a"), rule="off-wire"),
    Plant("R583-3: a plain assign from the status consumer (its control)", "datapath",
          anchored(f"  wire probe_q;\n  assign probe_q = {RES_ACTIVE};\n" + SINK),
          reaches(RES_ACTIVE, "u_probe_sink.a_i"), rule="off-wire"),
    Plant("R583-3: a case item label naming the status consumer", "datapath",
          anchored("  logic probe_q;\n  always_comb begin\n    case (1'b1)\n"
                   f"      {RES_ACTIVE}: probe_q = 1'b1;\n      default: probe_q = 1'b0;\n    endcase\n  end\n" + SINK),
          reaches(RES_ACTIVE, "u_probe_sink.a_i"), rule="off-wire"),
    Plant("R583-3: a function body returning the status consumer", "datapath",
          anchored(f"  function automatic logic probe_f(input logic x);\n    return {RES_ACTIVE};\n  endfunction\n"
                   "  wire probe_q = probe_f(1'b0);\n" + SINK),
          reaches(RES_ACTIVE, "u_probe_sink.a_i"), rule="off-wire"),
    Plant("R583-3: the status consumer as a register's event control", "datapath",
          anchored(f"  logic probe_q;\n  always_ff @(posedge {RES_ACTIVE}) probe_q <= 1'b1;\n" + SINK),
          reaches(RES_ACTIVE, "u_probe_sink.a_i"), rule="off-wire"),
    Plant("R583-3: the status consumer on an input port whose name ends in _o", "datapath",
          anchored(f"  KL_probe_sink u_probe_sink (.a_o({RES_ACTIVE}));\n"), reaches(RES_ACTIVE, "u_probe_sink.a_o"),
          rule="off-wire"),
    # ---- the cone: further forms (round 5) ---------------------------------
    Plant("a relational <= in a case item label", "datapath",
          routed("  logic probe_w;\n  always_comb begin\n    probe_w = 1'b0;\n    case (1'b1)\n"
                 f"      {TALKER_DECLARED} <= 1'b0: probe_w = 1'b1;\n      default: probe_w = 1'b0;\n    endcase\n"
                 "  end\n"),
          reaches(TALKER_DECLARED, "crf_tx.vlan_en_i"), rule="off-wire"),
    Plant("a function's output argument", "datapath",
          routed("  function automatic logic probe_f(input logic a, output logic b);\n    b = a;\n    return 1'b0;\n"
                 "  endfunction\n  logic probe_w, probe_d;\n"
                 f"  always_comb probe_d = probe_f({TALKER_DECLARED}, probe_w);\n"),
          reaches(TALKER_DECLARED, "crf_tx.vlan_en_i"), rule="off-wire"),
    Plant("a task's output argument", "datapath",
          routed("  task automatic probe_t(input logic a, output logic b);\n    b = a;\n  endtask\n"
                 f"  logic probe_w;\n  always_comb probe_t({TALKER_DECLARED}, probe_w);\n"),
          reaches(TALKER_DECLARED, "crf_tx.vlan_en_i"), rule="off-wire"),
    Plant("a macro call's argument, the macro defined in an included file", SHAPE_INCLUDE,
          (("", "\n`define PROBE_M(x) (x)\n"),
           *anchored(f"  wire probe_q;\n  assign probe_q = `PROBE_M({TALKER_DECLARED});\n" + SINK)),
          reaches(TALKER_DECLARED, "u_probe_sink.a_i"), rule="off-wire"),
    Plant("the second assignment of a continuous assign list", "datapath",
          routed(f"  logic probe_a, probe_w;\n  assign probe_a = 1'b0, probe_w = {TALKER_DECLARED};\n"),
          reaches(TALKER_DECLARED, "crf_tx.vlan_en_i"), rule="off-wire"),
    Plant("a read carried to another target of its block", "datapath",
          routed(f"  logic probe_a, probe_w;\n  always_comb begin\n    probe_a = {TALKER_DECLARED};\n"
                 "    probe_w = probe_a;\n  end\n"),
          reaches(TALKER_DECLARED, "crf_tx.vlan_en_i"), rule="off-wire"),
    Plant("a struct member carrying the status consumer", "datapath",
          routed(f"  typedef struct packed {{ logic {TALKER_DECLARED}; }} probe_t;\n  probe_t probe_s;\n"
                 f"  assign probe_s.{TALKER_DECLARED} = {TALKER_DECLARED};\n"
                 f"  wire probe_w;\n  assign probe_w = probe_s.{TALKER_DECLARED};\n"),
          reaches(TALKER_DECLARED, "crf_tx.vlan_en_i"), rule="off-wire"),
    Plant("a status consumer written into a memory and read out of it", "datapath",
          anchored("  logic [1:0] probe_m [0:3];\n  logic [1:0] probe_i;\n  always_ff @(posedge axis_clk) begin\n"
                   f"    probe_i <= probe_i + 2'd1;\n    probe_m[probe_i] <= {{1'b0, {TALKER_DECLARED}}};\n  end\n"
                   "  wire [1:0] probe_q = probe_m[probe_i];\n" + SINK),
          reaches(TALKER_DECLARED, "u_probe_sink.a_i"), rule="memory"),
    Plant("a status consumer printed", "datapath",
          anchored(f"  always_ff @(posedge axis_clk) $display(\"%b\", {TALKER_DECLARED});\n"),
          reaches(TALKER_DECLARED, "which has no output"), rule="no-output-end"),
    Plant("a CSR block input outside the read-back face", "datapath",
          ((TLK_GATE, f"    .i_tlk_gate_v         (8'(aaf_stream_en_w) | 8'({TALKER_DECLARED})),"),),
          reaches(TALKER_DECLARED, "csr.i_tlk_gate_v"), rule="csr-readback"),
    Plant("a read-back port of another milan_csr cell", "datapath",
          anchored(f"  milan_csr u_probe_csr (.i_lwsrp_status({TALKER_DECLARED}));\n"),
          reaches(TALKER_DECLARED, "u_probe_csr.i_lwsrp_status"), rule="terminal-cell"),
    Plant("a wrapper input outside its answer face", "datapath",
          ((MAAP_INTERNAL, f"      .cfg_maap_internal_i     ({TALKER_DECLARED}),"),),
          reaches(TALKER_DECLARED, "pp_shadow.cfg_maap_internal_i"), rule="processor-face"),
    # ---- the procedural block: R582-4's and R583-4's probes ---------------
    *block_plants(TALKER_DECLARED),
    *block_plants(GSI_DATA),
    *beginless_plants(TALKER_DECLARED),
    *beginless_plants(GSI_DATA),
    # ---- the first hop: R583-4's probes -----------------------------------
    Plant("R583-4: a token-paste macro defined in an included file", EVENTS_INCLUDE,
          (("", "\n`define PROBE_CD(n) pp_cd_``n``_w\n"),
           *routed("  wire probe_w;\n  assign probe_w = `PROBE_CD(srp_over_limit);\n")),
          unmapped("probe_w"), rule="unmapped"),
    Plant("R583-4: the token-paste macro defined in the datapath (its control)", "datapath",
          routed("  `define PROBE_CD(n) pp_cd_``n``_w\n  wire probe_w;\n"
                 "  assign probe_w = `PROBE_CD(srp_over_limit);\n"),
          unmapped("probe_w"), rule="unmapped"),
    Plant("R583-4: a macro in an included file holding a hierarchical reference into the wrapper", EVENTS_INCLUDE,
          (("", "\n`define PROBE_H pp_shadow.srp_over_limit_o\n"),
           *routed("  wire probe_w;\n  assign probe_w = `PROBE_H;\n")),
          (YOSYS, "pp_shadow.srp_over_limit_o")),
    Plant("R583-4: a hierarchical reference into the wrapper (its control)", "datapath",
          routed("  wire probe_w;\n  assign probe_w = pp_shadow.srp_over_limit_o;\n"),
          (YOSYS, "pp_shadow.srp_over_limit_o")),
    Plant("R583-4: an escaped name holding // hides a read", "datapath",
          ((CRF_DECL, "  wire \\probe//w ;\n  assign \\probe//w = " + WIRE + ";\n" + CRF_DECL),
           (VLAN_EN, "    .vlan_en_i  (crft_class_a_w & ~\\probe//w\n               ),")),
          (OPENER, "\\probe//"), rule="opener-guard"),
    Plant("an escaped name holding // drops a declaration's initialiser without an error", "datapath",
          ((CRF_DECL, "  wire \\probe//w = " + WIRE + "\n  ;\n" + CRF_DECL),),
          (OPENER, "\\probe//"), rule="opener-guard"),
    Plant("an escaped name holding /*", "datapath",
          ((CRF_DECL, "  wire \\probe/*w ;\n" + CRF_DECL),), (OPENER, "\\probe/*"), rule="opener-guard"),
    Plant("R583-4: escaped names holding a double quote around a read", "datapath",
          ((CRF_DECL, "  wire \\probe\"a ;\n  wire probe_w;\n  assign probe_w = " + WIRE + ";\n"
            "  wire \\probe\"b ;\n" + CRF_DECL),
           (VLAN_EN, "    .vlan_en_i  (crft_class_a_w & ~probe_w),")),
          unmapped("probe_w"), rule="unmapped"),
    Plant("R583-4: a second driver as the population net's declaration initialiser", "datapath",
          ((WIRE_DECL, f"  wire                       {WIRE} = 1'b0;"),),
          f"{WIRE} is driven by", rule="sole-driver"),
    Plant("R583-4: a second driver as a continuous assign (its control)", "datapath",
          ((CRF_DECL, f"  assign {WIRE} = 1'b0;\n" + CRF_DECL),),
          f"{WIRE} is driven by", rule="sole-driver"),
    # ---- the wrapper's class-D face -----------------------------------------
    Plant("a class-D port left unconnected", "datapath",
          ((OVER_LIMIT, "      .srp_over_limit_o        (),\n"),),
          "class-D port srp_over_limit_o is not connected", rule="port-connected"),
    Plant("a class-D port the instance omits", "datapath",
          ((OVER_LIMIT, ""),),
          "class-D port srp_over_limit_o is not connected", rule="port-connected"),
    Plant("a class-D port driving more than one net", "datapath",
          ((CLASS_A_PRIO, "      .srp_class_a_prio_o      ({probe_p_w, pp_cd_srp_class_a_prio_w[1:0]}),"),
           (CRF_DECL, "  wire probe_p_w;\n" + CRF_DECL)),
          "class-D port srp_class_a_prio_o drives pp_cd_srp_class_a_prio_w, probe_p_w, not one whole named net",
          rule="port-one-net"),
    Plant("a class-D port connected by an implicit .name, no net of its name", "datapath",
          ((OVER_LIMIT, "      .srp_over_limit_o,\n"),),
          (SV2V, 'implicit declaration of "srp_over_limit_o"')),
    Plant("an output added to the wrapper", "wrapper",
          ((SHADOW_OVER_LIMIT, "    output logic                         srp_probe_level_o,\n" + SHADOW_OVER_LIMIT),),
          "unmapped port: srp_probe_level_o (output) of pp_shadow is in no class", rule="port-unmapped"),
    Plant("an output added to the wrapper beside another, on one line", "wrapper",
          ((SHADOW_OVER_LIMIT, SHADOW_OVER_LIMIT + " srp_probe_level_o,"),),
          "unmapped port: srp_probe_level_o (output) of pp_shadow is in no class", rule="port-unmapped"),
    Plant("a class-D output renamed", "wrapper",
          ((SHADOW_OVER_LIMIT, SHADOW_OVER_LIMIT.replace("srp_over_limit_o", "srp_over_ceiling_o")),
           (SHADOW_OVER_LIMIT_INNER, "      .srp_over_limit_o        (srp_over_ceiling_o),")),
          "CLASS_D_PORTS lists srp_over_limit_o, which is no output of the wrapper",
          also=((OVER_LIMIT, "      .srp_over_ceiling_o      (pp_cd_srp_over_limit_w),\n"),)),
    Plant("a class-D output nobody reads made an input", "wrapper",
          ((SHADOW_BOUND_EID, SHADOW_BOUND_EID.replace("output logic", "input  wire ")),
           (SHADOW_BOUND_EID_INNER, "      .acmp_bound_eid_o        (),")),
          "CLASS_D_PORTS lists acmp_bound_eid_o, which is no output of the wrapper", rule="face-declared", alone=True),
    # ---- forms the text census refused outright, now elaborated ------------
    Plant("a wildcard port connection", "datapath",
          routed("  wire probe_w;\n  KL_probe_all u_probe_all (.*);\n",
                 f"module KL_probe_all (input logic {WIRE}, output logic probe_w);\nendmodule\n"),
          unmapped(f"u_probe_all.{WIRE}"), rule="unmapped"),
    Plant("a hierarchical reference into the CSR block", "datapath",
          routed("  wire probe_w;\n  assign probe_w = csr.i_lwsrp_status[0];\n"), (YOSYS, "csr.i_lwsrp_status")),
    Plant("a hierarchical reference through a generate scope", "datapath",
          routed("  wire probe_w;\n  assign probe_w = g_probe[0].csr.i_lwsrp_status[0];\n"), YOSYS),
    Plant("a read written in an included file", SHAPE_INCLUDE,
          (("", f"\n`ifdef PROBE_IN_DATAPATH\n  wire probe_inc_w = {WIRE};\n`endif\n"),
           (SHAPE_LINE, f"`define PROBE_IN_DATAPATH\n{SHAPE_LINE}\n`undef PROBE_IN_DATAPATH"),
           *routed("  wire probe_w = probe_inc_w;\n")),
          unmapped("probe_inc_w"), rule="unmapped"),
    Plant("an include the front end cannot find", "datapath",
          ((CRF_DECL, '  `include "probe_missing.svh"\n' + CRF_DECL),),
          (SV2V, "probe_missing.svh")),
    # ---- the moved modules: elaborated and flattened with the datapath -----
    # With the rule removed, each moved module is a blackbox again: the first two
    # plants' reads then end at the module's input, not at the wrapper the
    # expected line names, and the last two pass.
    Plant("a status read fed into KL_counter_query, followed through it to the wrapper", "datapath",
          ((CTRQ_LINKUP, CTRQ_LINKUP.replace("(ctr_linkup_r)", f"(ctr_linkup_r ^ 32'({TALKER_DECLARED}))")),),
          reaches(TALKER_DECLARED, "pp_shadow.ctr_data_i"), rule="moved-modules"),
    Plant("a status read fed into KL_ctr_change_arb, followed through it to the wrapper", "datapath",
          ((ARB_DIRTY, ARB_DIRTY.replace("(tkd_dirty_p_w)",
                                        "(tkd_dirty_p_w ^ {ACMP_SRC_C{" + TALKER_DECLARED + "}})")),),
          reaches(TALKER_DECLARED, "pp_shadow.ctr_change_i"), rule="moved-modules"),
    Plant("a moved module that nothing instantiates", "datapath", arb_under("`ifdef CENSUS_PLANT_NEVER", "`endif"),
          "census_elab.MOVED lists KL_ctr_change_arb, which nothing the datapath elaborates instantiates",
          rule="moved-modules"),
    Plant("a moved module kept out of the flatten", "datapath",
          ((CTRQ_HEAD, "  (* keep_hierarchy *) KL_counter_query #("),),
          "KL_counter_query beside milan_datapath, neither flattened nor a blackbox", rule="moved-modules"),
    # The moved answer face reads the GET_STREAM_INFO inputs: a class-D bit
    # that reaches the wire inside it, or through one of its outputs, is refused.
    Plant("inside the moved answer face, a class-D input bit printed", STQ,
          ((FACE_END, "  always @(posedge axis_clk) if (pp_cd_srp_tk_decl_state_w[0]) $display(\"probe\");\n"
                     + FACE_END),),
          reaches(GSI_DATA, "$print"), rule="no-output-end"),
    Plant("inside the moved answer face, class-D input bits into another module's input", STQ,
          ((FACE_END, "  KL_probe_sink u_probe_sink (.a_i(pp_cd_srp_tk_decl_state_w[1:0]), .a_o(2'b00));\n"
                     + FACE_END + SINK_MOD),),
          reaches(GSI_DATA, "u_stream_query.u_probe_sink.a_i"), rule="off-wire"),
    Plant("the answer face's data driven to a datapath output", "datapath",
          ((IDENTIFY, "  assign o_identify = pp_gsi_data_w[0];"),),
          reaches(GSI_DATA, "the datapath output o_identify"), rule="output-is-wire"),
    Plant("the answer face's data into another module's input", "datapath",
          ((VLAN_EN, "    .vlan_en_i  (pp_gsi_data_w[0]),"),),
          reaches(GSI_DATA, "crf_tx.vlan_en_i"), rule="off-wire"),
    # The moved GET_AUDIO_MAP face reads no class-D net, so each plant first
    # feeds it a status read: refused inside the face, and through its answer.
    Plant("a status read fed into KL_map_query, followed through it to the wrapper", "datapath", (MAPQ_FED,),
          reaches(TALKER_DECLARED, "pp_shadow.amap_data_i"), rule="moved-modules"),
    Plant("inside the moved map face, a status read printed", MAPQ,
          ((FACE_END, "  always @(posedge axis_clk) if (amap_out_owner_v_r[0]) $display(\"probe\");\n" + FACE_END),),
          reaches(TALKER_DECLARED, "$print"), rule="no-output-end", also=(MAPQ_FED,)),
    Plant("inside the moved map face, a status read into another module's input", MAPQ,
          ((FACE_END, "  KL_probe_sink u_probe_sink (.a_i(amap_out_owner_v_r[1:0]), .a_o(2'b00));\n"
                      + FACE_END + SINK_MOD),),
          reaches(TALKER_DECLARED, "u_map_query.u_probe_sink.a_i"), rule="off-wire", also=(MAPQ_FED,)),
    Plant("the map face's data, a status read in it, driven to a datapath output", "datapath",
          (MAPQ_FED, (IDENTIFY, "  assign o_identify = pp_amap_data_w[0];")),
          reaches(TALKER_DECLARED, "the datapath output o_identify"), rule="output-is-wire"),
    Plant("the map face's data, a status read in it, into another module's input", "datapath",
          (MAPQ_FED, (VLAN_EN, "    .vlan_en_i  (pp_amap_data_w[0]),")),
          reaches(TALKER_DECLARED, "crf_tx.vlan_en_i"), rule="off-wire"),
    # The moved map writer reads no class-D net either, so each plant feeds it the same status read.
    Plant("a status read fed into KL_map_records, followed through it to the wrapper", "datapath", (MAPR_FED,),
          reaches(TALKER_DECLARED, "pp_shadow."), rule="moved-modules"),
    Plant("inside the moved map writer, a status read printed", MAPR,
          ((FACE_END, "  always @(posedge axis_clk) if (pp_restore_rb_w) $display(\"probe\");\n" + FACE_END),),
          reaches(TALKER_DECLARED, "$print"), rule="no-output-end", also=(MAPR_FED,)),
    Plant("inside the moved map writer, a status read into another module's input", MAPR,
          ((FACE_END, "  KL_probe_sink u_probe_sink (.a_i({2{pp_restore_rb_w}}), .a_o(2'b00));\n"
                      + FACE_END + SINK_MOD),),
          reaches(TALKER_DECLARED, "u_map_records.u_probe_sink.a_i"), rule="off-wire", also=(MAPR_FED,)),
    Plant("the map writer's output, a status read in it, driven to a datapath output", "datapath",
          (MAPR_FED, (IDENTIFY, "  assign o_identify = amr_rb_r;")),
          reaches(TALKER_DECLARED, "the datapath output o_identify"), rule="output-is-wire"),
    Plant("the map writer's output, a status read in it, into another module's input", "datapath",
          (MAPR_FED, (VLAN_EN, "    .vlan_en_i  (amr_rb_r),")),
          reaches(TALKER_DECLARED, "crf_tx.vlan_en_i"), rule="off-wire"),
    # Only a full census concludes that no elaboration holds a module, so these
    # two are elaborated in every shape and both placements, as --check is.
    Plant("a moved module whose only instance is in a generate branch no shape builds", "datapath",
          arb_under("  if (N_STREAMS > 64) begin : g_probe_arb", "  end"), UNHELD, rule="held-modules",
          at=("every",), split=True),
    Plant("a moved module whose only instance is inside a blackbox", "wrapper",
          ((WRAPPER_END, HIDDEN_ARB + WRAPPER_END),), UNHELD, rule="held-modules",
          at=("every",), split=True, also=arb_under("`ifdef CENSUS_PLANT_NEVER", "`endif")),
    # ---- the shapes: a branch the recipe's shape does not build ------------
    Plant("R583-5 S1: a read inside a generate branch only N_STREAMS > 1 builds", "datapath",
          routed(f"  wire probe_w;\n  if (N_STREAMS > 1) begin : g_probe_ns\n    assign probe_w = {WIRE};\n"
                 "  end else begin : g_probe_one\n    assign probe_w = 1'b0;\n  end\n"),
          unmapped("probe_w"), rule="shapes", at=(STREAMS,)),
    Plant("R583-5 S2: a read inside a generate loop with no iteration at one stream", "datapath",
          routed("  wire [7:0] probe_v;\n  assign probe_v[0] = 1'b0;\n"
                 "  for (genvar g = 1; g < 8; g++) begin : g_probe_l\n"
                 f"    if (g < N_STREAMS) begin : g_on\n      assign probe_v[g] = {WIRE};\n    end else begin : g_off\n"
                 "      assign probe_v[g] = 1'b0;\n    end\n  end\n  wire probe_w = |probe_v;\n"),
          unmapped("probe_v"), rule="shape-params", at=(STREAMS,)),
    Plant("R583-5 S3: a read inside a generate branch only LOOPBACK_P != 0 builds", "datapath",
          routed(f"  wire probe_w;\n  if (LOOPBACK_P != 0) begin : g_probe_lb\n    assign probe_w = {WIRE};\n"
                 "  end else begin : g_probe_nolb\n    assign probe_w = 1'b0;\n  end\n"),
          unmapped("probe_w"), rule="shape-params", at=(LOOPBACK,)),
    Plant("R582-5 arm B: a read inside if (N_STREAMS > 1) begin ... end", "datapath",
          routed(f"  wire probe_w;\n  if (N_STREAMS > 1) begin : g_probe_shape\n    assign probe_w = |{WIRE};\n"
                 "  end else begin : g_probe_shape_off\n    assign probe_w = 1'b0;\n  end\n"),
          unmapped("probe_w"), rule="shapes", at=(STREAMS,)),
    Plant("R582-5 arm E: a status consumer added to the g_aaf_stream_en loop's gate", "datapath",
          ((STREAM_GATE, STREAM_GATE.replace("lwsrp_stream_gate[gs]));",
                                             f"lwsrp_stream_gate[gs] & ~{TALKER_DECLARED}));")),),
          reaches(TALKER_DECLARED, "stream_en_i"), rule="shape-params", at=(STREAMS,)),
    Plant("a read inside a generate branch only a multi-stream shape's header builds", "datapath",
          routed(f"  wire probe_w;\n  if (ADP_TALKER_SRC_C > 1) begin : g_probe_hdr\n    assign probe_w = {WIRE};\n"
                 "  end else begin : g_probe_hdr_off\n    assign probe_w = 1'b0;\n  end\n"),
          unmapped("probe_w"), rule="shape-header", at=(STREAMS,)),
    Plant("a field read that reaches CSR read-back only in the multi-stream shapes", "datapath",
          ((CRF_DECL, "  wire probe_r;\n  if (N_STREAMS > 1) begin : g_probe_rb\n"
                      "    assign probe_r = |acmpl_stopped_v_w;\n  end else begin : g_probe_rb_off\n"
                      "    assign probe_r = 1'b0;\n  end\n" + CRF_DECL),
           (AVAIL_INDEX, "    .i_adp_available_index(adp_available_index ^ probe_r),")),
          ("the reads differ between the shapes",
           "pp_aecp_strm_started_w -> acmpl_stopped_v_w reaching csr, wire only in"),
          rule="same-across-shapes", at=("recipe", STREAMS)),
    # ---- one plant for each rule the probes above leave unplanted ----------
    Plant("R583-5 R1: a status consumer driven to a new datapath output", "datapath",
          ((OUTPUT, "  output wire        probe_o,\n" + OUTPUT),
           (CRF_DECL, f"  assign probe_o = |{TALKER_DECLARED};\n" + CRF_DECL)),
          reaches(TALKER_DECLARED, "the datapath output probe_o"), rule="output-is-wire"),
    Plant("R583-5 R2: a status consumer ORed into the answer face's change strobe", "datapath",
          ((AVB_CHG, f"  wire gsi_avb_chg_w = (|{TALKER_DECLARED}) | gsi_gm_chg_w"),),
          (ROW[TALKER_DECLARED][0], "counted as status, but it reaches the processor wrapper"),
          rule="status-not-processor"),
    Plant("a field read whose only wire is cut", "datapath",
          ((VLAN_EN, "    .vlan_en_i  (1'b0),"),),
          ("pp_cd_srp_tk_decl_state_w -> crft_class_a_w:", "as read on the wire, but it reaches no wire"),
          rule="field-on-wire"),
    Plant("a second driver of a net outside the population", "datapath",
          ((CRF_DECL, "  assign crft_class_a_w = 1'b0;\n" + CRF_DECL),),
          "crft_class_a_w has two drivers", rule="two-drivers"),
    Plant("two class-D ports driving one net", "datapath",
          ((DOMAIN_CHANGE, ".srp_domain_change_o     (pp_cd_srp_over_limit_w),"),),
          "class-D ports srp_domain_change_o and srp_over_limit_o drive one net, pp_cd_srp_over_limit_w",
          rule="ports-distinct"),
    Plant("the wrapper's cell renamed", "datapath",
          ((SHADOW_CELL, "    ) probe_shadow ("),),
          "the datapath holds KL_pp_shadow cell(s) ['probe_shadow']", rule="one-wrapper"),
    Plant("the CSR block's cell renamed", "datapath",
          ((CSR_INST, "  ) probe_csr ("),),
          "the datapath holds no milan_csr cell named csr", rule="csr-cell"),
    Plant("the started level's port renamed", "wrapper",
          ((STARTED_DECL, STARTED_DECL.replace("aecp_strm_started_o", "aecp_strm_live_o")),
           (STARTED_INNER, "      .aecp_strm_started_o (aecp_strm_live_o),")),
          "the wrapper declares no output aecp_strm_started_o", rule="started-port",
          also=((STARTED_CONN, "      .aecp_strm_live_o (pp_aecp_strm_started_w),"),)),
    # ---- the tools ----------------------------------------------------------
    Plant("an sv2v other than the pinned release", "toolchain", (("sv2v", "sv2v v0.0.13"),),
          ("the census elaborates with the pinned sv2v", "`sv2v v0.0.13`"), rule="pins"),
    Plant("a Yosys other than the pinned version", "toolchain", (("yosys", "Yosys 0.67 (git sha1 0000000)"),),
          ("the census elaborates with the pinned sv2v", "`Yosys 0.67`"), rule="pins"),
)

# ---- the split datapath's control face (census_split.py) ----------------------
# Each plant edits the split branch of a copy of the datapath, which is then
# elaborated in both placements: the all-fabric netlist is the reference the
# split one is judged against (#665).
SPLIT_DA_GATE = "    assign pp_cd_acmp_declaring_w     = i_ctl_pub.da_gate[ACMP_SRC_C-1:0];"
SPLIT_SID = "          i_ctl_pub.sid_valid[k] ? i_ctl_pub.sid[k] : 64'd0;"
SPLIT_VID = "    assign pp_cd_srp_class_a_vid_w    = i_ctl_pub.dom_vid;"
SPLIT_CLK_SRC = "    assign pp_aecp_clk_src_index_w = i_ctl_face.clk_src_index;"
SPLIT_RESTORE = "    assign pp_restore_busy_w       = i_ctl_face.restore.busy;"
SPLIT_CTR_DATA = "    assign o_ctl_ctr_ans.data         = pp_ctr_data_w;"
SPLIT_AVB_CHG = "    assign o_ctl_evt.avb_chg_p     = gsi_avb_chg_w;"
SPLIT_REBOOT = "    assign pp_reboot_req_w      = i_reboot_req;"
SPLIT_OVER_LIMIT = "    assign pp_cd_srp_over_limit_w      = 1'b0;"
SPLIT_RX_TLAST = "      .rx_tlast_i       (rx_axis_fabric.tlast),"
SPLIT_GSI_ANS = "  output wire mbx_gsi_dp_ans_t   o_ctl_gsi_ans,"
SPLIT_AF_PP = "  generate if (CTRL_SPLIT_P == 0) begin : g_af_pp"
SPLIT_MAAP = "  generate if ((MAAP_P != 0) && (CTRL_SPLIT_P == 0)) begin : g_maap"
SPLIT_AMR = "  generate if (CTRL_SPLIT_P == 0) begin : g_af_amr"
SPLIT_TALKER_ACTIVE = "  assign acmp_talker_active_v = pp_cd_acmp_declaring_w;"

SPLIT_PLANTS = (
    Plant("the processor left in the split", "datapath",
          ((SPLIT_AF_PP, "  generate if (CTRL_SPLIT_P >= 0) begin : g_af_pp"),),
          "the split datapath holds KL_pp_shadow cell pp_shadow", rule="split-placement", split=True),
    Plant("the fabric MAAP engine left in the split", "datapath",
          ((SPLIT_MAAP, "  generate if (MAAP_P != 0) begin : g_maap"),),
          "the split datapath holds KL_maap cell", rule="split-placement", split=True),
    Plant("the map writer left in the split", "datapath",
          ((SPLIT_AMR, "  generate if (CTRL_SPLIT_P >= 0) begin : g_af_amr"),),
          ("the map writer's net u_map_records.amr_abort_r, which the all-fabric exclusion names, comes from",
           "not a constant"),
          rule="split-placement", split=True),
    Plant("a class-D consumer on a G tie-off", "datapath",
          ((SPLIT_DA_GATE, "    assign pp_cd_acmp_declaring_w     = '0;"),),
          "pp_cd_acmp_declaring_w, the net of the wrapper's acmp_declaring_o, is driven by a constant in the split, "
          "not by i_ctl_pub.da_gate", rule="split-drives", split=True),
    Plant("a class-D consumer that reads the port around its net in the split", "datapath",
          ((SPLIT_TALKER_ACTIVE, "  assign acmp_talker_active_v = (CTRL_SPLIT_P != 0)"
                                 " ? i_ctl_pub.da_gate[ACMP_SRC_C-1:0]\n"
                                 "                              : pp_cd_acmp_declaring_w;"),),
          "the field read pp_cd_acmp_declaring_w -> acmp_talker_active_v does not hold in the split datapath",
          rule="split-field-reads", split=True),
    Plant("a stream_id taken without SID_VALID", "datapath", ((SPLIT_SID, "          i_ctl_pub.sid[k];"),),
          "pp_cd_acmp_bound_sid_w, the net of the wrapper's acmp_bound_sid_o, is driven by i_ctl_pub.sid in the "
          "split, not by i_ctl_pub.sid, i_ctl_pub.sid_valid", rule="split-drives", split=True),
    Plant("a stream_id taken without SID_VALID, SID_VALID unread", "datapath",
          ((SPLIT_SID, "          i_ctl_pub.sid[k];"),),
          "split port i_ctl_pub.sid_valid bit 0 reaches no cone end", rule="split-consumed", split=True),
    Plant("half a publication field dropped", "datapath",
          ((SPLIT_VID, "    assign pp_cd_srp_class_a_vid_w    = {4'd0, i_ctl_pub.dom_vid[7:0]};"),),
          "split port i_ctl_pub.dom_vid bit 8 reaches no cone end", rule="split-consumed", split=True),
    Plant("a setting from another setting's port", "datapath",
          ((SPLIT_CLK_SRC, "    assign pp_aecp_clk_src_index_w = i_ctl_face.cur_config;"),),
          "pp_aecp_clk_src_index_w, the net of the wrapper's aecp_clk_src_index_o, is driven by i_ctl_face.cur_config "
          "in the split, not by i_ctl_face.clk_src_index", rule="split-drives", split=True),
    Plant("a flag of the restore's state from the flag beside it", "datapath",
          ((SPLIT_RESTORE, "    assign pp_restore_busy_w       = i_ctl_face.restore.done;"),),
          "pp_restore_busy_w, the net of the wrapper's restore_busy_o, is driven by i_ctl_face.restore.done in the "
          "split, not by i_ctl_face.restore.busy", rule="split-drives", split=True),
    Plant("the bytes of a setting swapped", "datapath",
          ((SPLIT_CLK_SRC, "    assign pp_aecp_clk_src_index_w = {i_ctl_face.clk_src_index[7:0],"
                           " i_ctl_face.clk_src_index[15:8]};"),),
          "pp_aecp_clk_src_index_w[0], the net of the wrapper's aecp_clk_src_index_o, is driven by "
          "i_ctl_face.clk_src_index[8], not i_ctl_face.clk_src_index[0]", rule="split-drives", split=True),
    Plant("an answer from another window", "datapath",
          ((SPLIT_CTR_DATA, "    assign o_ctl_ctr_ans.data         = pp_amap_data_w[31:0];"),),
          "o_ctl_ctr_ans.data is driven by pp_amap_data_w in the split, not by pp_ctr_data_w", rule="split-drives",
          split=True),
    Plant("a face notification never raised", "datapath", ((SPLIT_AVB_CHG, "    assign o_ctl_evt.avb_chg_p = 1'b0;"),),
          "o_ctl_evt.avb_chg_p is driven by a constant in the split, not by gsi_avb_chg_w", rule="split-drives",
          split=True),
    Plant("the REBOOT request from another port in the split", "datapath",
          ((SPLIT_REBOOT, "    assign pp_reboot_req_w      = i_ctl_face.lock_held;"),),
          "pp_reboot_req_w, the net of the wrapper's G output reboot_req_o, is driven by i_ctl_face.lock_held in the "
          "split, not by i_reboot_req", rule="split-tied", split=True),
    Plant("the REBOOT request tied off in the split", "datapath",
          ((SPLIT_REBOOT, "    assign pp_reboot_req_w      = 1'b0;"),),
          "pp_reboot_req_w, the net of the wrapper's G output reboot_req_o, is driven by a constant in the split, "
          "not by i_reboot_req", rule="split-tied", split=True),
    Plant("a class-D value the block does not carry, driven in the split", "datapath",
          ((SPLIT_OVER_LIMIT, "    assign pp_cd_srp_over_limit_w      = i_ctl_face.dyn_dirty;"),),
          "pp_cd_srp_over_limit_w, the net of the wrapper's class-D value the block does not carry "
          "srp_over_limit_o, is driven by i_ctl_face.dyn_dirty", rule="split-tied", split=True),
    Plant("the frame block on another net", "datapath",
          ((SPLIT_RX_TLAST, "      .rx_tlast_i       (rx_axis_fabric.tvalid),"),),
          "g_sp_ctrl.ctrl_split.rx_tlast_i carries rx_axis_fabric.tvalid, not rx_axis_fabric.tlast",
          rule="split-frame-block", split=True),
    Plant("an entry past the shape's own read", "datapath",
          ((SPLIT_DA_GATE, "    assign pp_cd_acmp_declaring_w     = i_ctl_pub.da_gate[ACMP_SRC_C:1];"),),
          "split port i_ctl_pub.da_gate bit 1 is read, past the shape's 1 source(s)", rule="split-beyond", split=True),
    Plant("a ctl port no row names", "datapath",
          ((SPLIT_GSI_ANS, "  input  wire        i_ctl_probe,\n" + SPLIT_GSI_ANS),),
          "unmapped split port: i_ctl_probe (input) is in no class", rule="split-unmapped", split=True),
)
PLANTS = (*PLANTS, *SPLIT_PLANTS)

#: The held-module controls (#1146): the arbiter's only instance under a branch the recipe's
#: shape does not build. A run of the recipe alone, as the self-test's own controls are, must
#: not conclude it is absent, and the full census holds it in the shapes that build it.
HELD_CONTROLS = tuple(
    Plant(f"held-module control: the arbiter built only in {where}, {run}", "datapath",
          arb_under(f"  if ({cond}) begin : g_probe_arb", "  end"), None, at=at, split=split)
    for cond, where in HELD_ELSEWHERE
    for run, at, split in (("the recipe alone", ("recipe",), False), ("the full census", ("every",), True)))


def apply(src: Any, plant: Plant) -> Any:
    """A copy of the census's Sources with the plant's edits made, or a string
    saying why they cannot be. An edit whose old text is empty appends to an
    included file; the plant's other edits go to the datapath, a wrapper
    plant's to the wrapper and its ``also`` to the datapath. A toolchain
    plant edits no source."""
    if plant.where == "toolchain":
        return src
    if plant.where in ("datapath", "wrapper"):
        out, edits = src, plant.edits
    elif plant.where in src.moved:
        out, edits = edit_moved(src, plant), ()
        if isinstance(out, str):
            return out
    else:
        copies = src.included.get(plant.where, ())
        if not copies:
            return f"the datapath includes no {plant.where} to plant into"
        (path, text), *rest = copies
        out = replace(src, included={**src.included, plant.where: ((path, text + plant.edits[0][1]), *rest)})
        edits = plant.edits[1:]
    for where, pairs in (("wrapper" if plant.where == "wrapper" else "datapath", edits), ("datapath", plant.also)):
        text = getattr(out, where)
        for old, new in pairs:
            if text.count(old) != 1:
                return f"its fixture occurs {text.count(old)} times in the {where}"
            text = text.replace(old, new, 1)
        out = replace(out, **{where: text})
    return out


def edit_moved(src: Any, plant: Plant) -> Any:
    """src with the plant's edits made to the moved module it names, or why they cannot be."""
    path, text = src.moved[plant.where]
    for old, new in plant.edits:
        if text.count(old) != 1:
            return f"its fixture occurs {text.count(old)} times in {plant.where}"
        text = text.replace(old, new, 1)
    return replace(src, moved={**src.moved, plant.where: (path, text)})


# ---- every port of the wrapper (census_ports.py) -----------------------------
# These arms change no source, so none elaborates: each is judged on the
# netlist a tracked-source arm already elaborated at the recipe's shape
# (#665). A table arm replaces the port table or the
# exclusion; a netlist arm adds one consumer to a copy of the netlist, the
# cells and ports an edit of the source would have elaborated to. Each terminal
# of a G cone has an arm that moves a consumer past it (the ruling, item 2).

@dataclass(frozen=True)
class PortArm:
    """One port-census arm: its table, exclusion or netlist plant, its words and its rule."""

    what: str
    word: str | tuple[str, ...]
    rule: str
    ports: Any = None               # a replacement port table, or None for census_ports.PORTS
    excluded: Any = None            # a replacement exclusion, or None for census_ports.REMOVED_WITH_WRAPPER
    plant: Any = None               # a function of a netlist returning a planted copy, or None

    def __post_init__(self) -> None:
        if self.rule not in RULES:
            raise KeyError(f"port arm {self.what!r} names no census rule {self.rule}")


#: The probe module a netlist arm's consumer is an input of: another module's input is the wire.
PROBE_CELL = "u_probe_g"
PROBE_MODULE = "KL_probe_g"


def _bits(net: Any, name: str) -> tuple[int, ...]:
    """The bits of a named net, refused by name when the netlist has no such net."""
    if name not in net.names:
        raise KeyError(f"the netlist names no net {name}: the arm's fixture moved")
    return tuple(b for b in net.names[name] if isinstance(b, int))


@dataclass(frozen=True)
class ReadByProbe:
    """A netlist plant: the input of a new probe module's cell reads net name."""

    name: str

    def __call__(self, net: Any) -> Any:
        from census_elab import Cell
        cells = {**net.cells, PROBE_CELL: Cell(PROBE_MODULE, {"a_i": "input"}, {"a_i": _bits(net, self.name)}, "")}
        return replace(net, cells=cells, modules={**net.modules, PROBE_MODULE: {"a_i": "input"}})


@dataclass(frozen=True)
class ReadByCsr:
    """A netlist plant: the CSR cell gains an input port reading net name."""

    name: str
    port: str

    def __call__(self, net: Any) -> Any:
        c = net.cells["csr"]
        cell = replace(c, dirs={**c.dirs, self.port: "input"}, conns={**c.conns, self.port: _bits(net, self.name)})
        return replace(net, cells={**net.cells, "csr": cell})


@dataclass(frozen=True)
class DrivenOut:
    """A netlist plant: a new datapath output port carries net name."""

    name: str
    port: str

    def __call__(self, net: Any) -> Any:
        return replace(net, ports={**net.ports, self.port: ("output", _bits(net, self.name))})


@dataclass(frozen=True)
class TiedOut:
    """A netlist plant: a datapath output port is the constant 0."""

    port: str

    def __call__(self, net: Any) -> Any:
        way, bits = net.ports[self.port]
        return replace(net, ports={**net.ports, self.port: (way, ["0"] * len(bits))})


def split_arms(table: dict, row: Any) -> list[PortArm]:
    """The split census's table arms over census_split.SPLIT_PORTS (table); row builds a row (census_split.Face).
    Each is judged on the split netlist of the arm that elaborated the tracked sources in both placements."""
    def edited(**classes: dict) -> dict:
        """The split table with each class named replaced."""
        return {**table, **classes}
    f_rows, e_rows, m_rows = table["F"], table["E"], table["M"]
    ident = f_rows["i_ctl_face.identify"]
    return [
        PortArm("a ctl port two classes name", "split port o_ctl_evt.gm_id is named in classes E and M",
                "split-one-class", ports=edited(E={**e_rows, "o_ctl_evt.gm_id": m_rows["o_ctl_evt.gm_id"]})),
        PortArm("a split row naming a port the datapath does not declare",
                "stale split row: class F names i_ctl_face.probe_gone", "split-stale",
                ports=edited(F={**f_rows, "i_ctl_face.probe_gone": row(("F_ENTITY.IDENTIFY",), "", ())})),
        PortArm("a split carrier the contract does not define",
                "split F port i_ctl_face.identify: its carrier F_ENTITY.IDENT is not a field of contract 2.3",
                "split-contract", ports=edited(F={**f_rows, "i_ctl_face.identify": row(("F_ENTITY.IDENT",), "",
                                                                                   ident.stands)})),
        PortArm("a split carrier narrower than its port",
                "split F port i_ctl_face.cur_config is 16 bits; its carrier F_ENTITY.IDENTIFY holds 8", "split-width",
                ports=edited(F={**f_rows, "i_ctl_face.cur_config": row(("F_ENTITY.IDENTIFY",), "", ident.stands)})),
        PortArm("a split M carrier of another width, a field of the same struct port",
                "split M port o_ctl_evt.link_up is 1 bits; its carrier evt_i.gm_id holds 64", "split-width",
                ports=edited(M={**m_rows, "o_ctl_evt.link_up": row(("evt_i.gm_id",), "", ("link_up_i",))})),
        PortArm("a split M carrier of another width beside a frame port", "split M port o_ctl_evt.link_up: its carrier "
                "rx_data_i is not a field of a struct port of KL_mbx", "split-contract",
                ports=edited(M={**m_rows, "o_ctl_evt.link_up": row(("evt_i.gm_id", "rx_data_i"), "", ("link_up_i",))})),
        PortArm("a face event no row carries",
                "the face event AMAP_LIVE_WRITE is carried by no port of the split datapath", "split-every-field",
                ports=edited(E={k: v for k, v in e_rows.items() if k != "o_ctl_evt.amap_wr_p"})),
        PortArm("a split row standing for another setting",
                "split port i_ctl_face.identify stands for aecp_cur_config_o, whose carrier F_ENTITY.CUR_CONFIG is not "
                "its own", "split-face",
                ports=edited(F={**f_rows, "i_ctl_face.identify": row(ident.carrier, "", ("aecp_cur_config_o",))})),
    ]


def port_arms(ports: dict, excluded: tuple[str, ...], row: Any) -> list[PortArm]:
    """The port census's arms over the port table ports and the exclusion excluded;
    row builds a row of the table (census_ports.Port)."""
    def edited(**classes: dict) -> dict:
        """The port table with each class named replaced."""
        return {**ports, **classes}
    f_rows, g_rows, m_rows = ports["F"], ports["G"], ports["M"]
    reach = "reaches the wire at"
    return [
        # ---- the table ------------------------------------------------------
        PortArm("a port no class names", "unmapped port: aecp_identify_o", "port-unmapped",
                ports=edited(F={k: v for k, v in f_rows.items() if k != "aecp_identify_o"})),
        PortArm("a port two classes name", "port gm_id_i is named in classes G and M", "port-one-class",
                ports=edited(G={**g_rows, "gm_id_i": row((), "", "planted")})),
        PortArm("a row naming a port the wrapper does not declare", "stale port row: class G names probe_gone_o",
                "port-stale", ports=edited(G={**g_rows, "probe_gone_o": row((), "", "planted")})),
        PortArm("a class C row the class-D census does not hold", "class C names aecp_identify_o", "port-class-d",
                ports=edited(F={k: v for k, v in f_rows.items() if k != "aecp_identify_o"},
                             C={**ports["C"], "aecp_identify_o": row((), "", "planted")})),
        PortArm("an F carrier contract 2.3 does not define",
                "F port aecp_identify_o: its carrier F_ENTITY.IDENT is not defined by contract 2.3", "port-contract",
                ports=edited(F={**f_rows, "aecp_identify_o": row(("F_ENTITY.IDENT",), "", "planted")})),
        PortArm("an M carrier KL_mbx does not declare", "M port link_up_i: its carrier link_i is not a field of a "
                "struct port of KL_mbx", "port-contract",
                ports=edited(M={**m_rows, "link_up_i": row(("link_i",), "", "planted")})),
        PortArm("an M carrier that is a struct port whole", "M port link_up_i: its carrier evt_i is not a field "
                "of a struct port of KL_mbx", "port-contract",
                ports=edited(M={**m_rows, "link_up_i": row(("evt_i",), "", "planted")})),
        PortArm("an M carrier no field of its struct port", "M port link_up_i: its carrier evt_i.link is not a "
                "field of a struct port of KL_mbx", "port-contract",
                ports=edited(M={**m_rows, "link_up_i": row(("evt_i.link",), "", "planted")})),
        PortArm("an M carrier of another width beside a frame port", "M port link_up_i: its carrier rx_data_i is not a "
                "field of a struct port of KL_mbx", "port-contract",
                ports=edited(M={**m_rows, "link_up_i": row(("evt_i.gm_id", "rx_data_i"), "", "planted")})),
        PortArm("a plain port of the host side as an M carrier", "M port link_up_i: its carrier host_wdata_i is not a "
                "field of a struct port of KL_mbx", "port-contract",
                ports=edited(M={**m_rows, "link_up_i": row(("host_wdata_i",), "", "planted")})),
        PortArm("a field of a struct port on a row of the frame path", "M port rx_tvalid_i: its carrier evt_i.link_up "
                "is not a frame port of KL_mbx", "port-contract",
                ports=edited(M={**m_rows, "rx_tvalid_i": row(("evt_i.link_up",), "", "planted")})),
        PortArm("an F carrier narrower than its port",
                ("F port aecp_cur_config_o is 16 bits", "its carrier F_ENTITY.IDENTIFY holds 8"), "port-width",
                ports=edited(F={**f_rows, "aecp_cur_config_o": row(("F_ENTITY.IDENTIFY",), "", "planted")})),
        PortArm("an M carrier of another width, a field of the same struct port",
                ("M port link_up_i is 1 bits", "its carrier evt_i.gm_id holds 64"), "port-width",
                ports=edited(M={**m_rows, "link_up_i": row(("evt_i.gm_id",), "", "planted")})),
        PortArm("a per-sink carrier counted once", ("F port aecp_fmt_in_o is 128 bits", "holds 64 for 1 value(s)"),
                "port-width", ports=edited(F={**f_rows, "aecp_fmt_in_o": row(("F_FMT_IN_LO.FMT", "F_FMT_IN_HI.FMT"),
                                                                             "", "planted")})),
        # ---- the exclusion --------------------------------------------------
        PortArm("the exclusion emptied: the map writer's cones reach the wire",
                "G port mrec_gnt_o reaches the wire at chan_map_capture", "g-on-wire", excluded=()),
        PortArm("the exclusion naming a net no G cone reaches",
                "the exclusion names u_map_records.amr_probe_r, which no G cone of this shape reaches",
                "g-exclusion-stale",
                excluded=(*excluded, "u_map_records.amr_probe_r")),
        PortArm("the exclusion naming a net outside the map writer",
                "the exclusion names pp_amap_edit_req_w, which is not a net of the map writer", "g-exclusion-amr",
                excluded=(*excluded, "pp_amap_edit_req_w")),
        # ---- the netlist: a consumer moved past each terminal ---------------
        PortArm("a G output read by another module's input", f"G port maap_state_o {reach} {PROBE_CELL}.a_i",
                "g-on-wire", plant=ReadByProbe("pp_maap_int_state_nc_w")),
        PortArm("a CSR terminal's net also read past it", f"G port host_rdata_o {reach} {PROBE_CELL}.a_i",
                "g-on-wire", plant=ReadByProbe("pp_rdata_w")),
        PortArm("a memory-master terminal's net also read past it",
                f"G port desc_mem_req_valid_o {reach} {PROBE_CELL}.a_i", "g-on-wire",
                plant=ReadByProbe("o_desc_mem_req_valid")),
        PortArm("a map-record output read past the exclusion", f"G port mrec_gnt_o {reach} {PROBE_CELL}.a_i",
                "g-on-wire", plant=ReadByProbe("mrec_gnt_w")),
        PortArm("the REBOOT request read past its terminal", f"G port reboot_req_o {reach} {PROBE_CELL}.a_i",
                "g-on-wire", plant=ReadByProbe("pp_reboot_req_w")),
        PortArm("a MAAP shim output read past pp_shadow", f"G port maap_req_valid_o {reach} pp_maap_shim.req_valid_i",
                "g-shim-terminal", plant=ReadByProbe("pp_maap_rsp_ok_w")),
        PortArm("a G output on a CSR input outside the processor-status face",
                f"G port rx_frames_o {reach} csr.i_probe_g", "g-csr-terminal",
                plant=ReadByCsr("pp_rx_frames_w", "i_probe_g")),
        PortArm("a G output on a datapath output outside the memory masters",
                f"G port maap_state_o {reach} the datapath output probe_o", "g-memory-terminal",
                plant=DrivenOut("pp_maap_int_state_nc_w", "probe_o")),
    ]
