# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""census_selftest.py - the census's --selftest: each planted defect refused by its own words, then each rule removed.

THE ARMS. Two controls, every plant of census_plants.PLANTS and two plants of
the census table:

  positive control   the tracked sources: no finding
  negative control   a copy with only comments changed: one names a class-D
                     wire, and no heading of the wrapper's port list says what
                     is below it: no finding
  each plant         a planted copy, elaborated in the shapes the plant names
                     (the recipe's unless it needs a branch only another
                     shape builds, or every shape in both placements as
                     --check is), refused by a finding carrying its words
  held controls      census_plants.HELD_CONTROLS: a moved module only another
                     shape or the split placement builds, run at the recipe
                     alone and as the full census: no finding
  the table plants   a row naming a field the block does not define, and a
                     row no read matches
  the port arms      census_plants.port_arms(): the port table, the
                     exclusion, or one consumer added to the netlist, each
                     judged on the netlist of an arm that elaborated the
                     tracked sources, so none elaborates again (#665)
  the split arms     census_plants.SPLIT_PLANTS, each elaborated in both
                     placements, a positive control of the tracked sources in
                     both, and census_plants.split_arms(): the split table,
                     each judged on that control's netlists (census_split.py)
  the paired arms    one wrong carrier in the port table and in the split
                     table alike, so neither table contradicts the other

THE MUTATION CHECK (#665, comment 6100024293). Each arm names the rule of
census_rules.RULES whose removal must let it through (the positive control
names ``keep-names``; a plant refused by sv2v or Yosys themselves, and the
negative control, name none). After judging an arm with every rule, the arm
is judged again with its rule removed, from the same netlists unless the rule
shapes the elaboration itself, and it must then be accepted: its words are
gone, and for a plant marked ``alone`` every finding is. A rule fails
when no arm names it or when one that does is still refused without it, and
so does a name census_rules.py holds that no ``live()`` in census_elab.py or
publication_census.py tests, or the reverse. A rule added without a plant
therefore fails CI.
"""

from __future__ import annotations

import multiprocessing
import os
import re
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import census_ports
import census_rules
import census_split
import publication_census as pc
from census_elab import RECIPE, WORK, CensusError, Shape, shapes, toolchain
from census_plants import HELD_CONTROLS, PLANTS, TiedOut, apply, port_arms, split_arms
from census_rules import RULES

HERE = Path(__file__).resolve().parent
#: The rules whose removal changes the elaboration: an arm judged without one is elaborated again.
ELABORATION = frozenset({"shapes", "shape-params", "shape-header", "opener-guard", "keep-names",
                         "moved-modules"})
#: The rules that judge finished surveys (publication_census.verdict()): an arm judged without one of them
#: is judged on the surveys it has, and nothing is elaborated or followed again.
SURVEYS_ALONE = frozenset({"held-modules"})
#: The modules whose live() tests are the census's rules.
ENFORCERS = ("census_elab.py", "publication_census.py", "census_ports.py", "census_split.py")
LIVE = re.compile(r'\blive\("([^"]+)"\)')


@dataclass(frozen=True)
class Arm:
    """One self-test arm."""

    what: str
    src: Any                                # the planted Sources, or why they cannot be planted
    table: dict
    word: str | tuple[str, ...] | None      # None: a control, which must give no finding
    rule: str | None                        # the rule whose removal must let it through
    at: tuple[Any, ...] = ("recipe",)       # census_plants.Plant.at
    tool: tuple[str, ...] = ()              # a toolchain plant's tool, and the version line it prints
    ports: Any = None                       # a port arm's port table, exclusion and netlist plant
    excluded: Any = None
    plant: Any = None
    rides: bool = False                     # judged on the netlist of a tracked-source arm, never elaborated
    split: Any = None                       # publication_census.SplitPlan: also censused in the split placement
    alone: bool = False                     # census_plants.Plant.alone
    absent: str | None = None               # words no finding may carry, for the verdict to hold


def arms(src: pc.Sources) -> list[Arm]:
    """The controls, every plant, and the two table plants."""
    note = replace(src, datapath=src.datapath.replace(
        "  wire crft_class_a_w =", "  // pp_cd_srp_over_limit_w is not read here\n  wire crft_class_a_w =", 1),
                   wrapper=re.sub(r"(?m)^( *//! ----).*$", r"\1 ports ----", src.wrapper))
    out = [Arm("positive control, the tracked sources", src, pc.CENSUS, None, "keep-names"),
           Arm("negative control, only comments changed", note, pc.CENSUS, None, None)]
    out += [Arm(p.what, apply(src, p), pc.CENSUS, p.word, p.rule, p.at,
                p.edits[0] if p.where == "toolchain" else (), split=pc.SplitPlan() if p.split else None,
                alone=p.alone)
            for p in (*PLANTS, *HELD_CONTROLS)]
    out.append(Arm("positive control, the tracked sources in both placements", src, pc.CENSUS, None, None,
                   split=pc.SplitPlan()))
    out += [Arm(f"split census: {a.what}", src, pc.CENSUS, a.word, a.rule, rides=True, split=pc.SplitPlan(a.ports))
            for a in split_arms(census_split.SPLIT_PORTS, census_split.Face)]
    out.append(unraised_arm(src))
    key = ("pp_cd_srp_tk_decl_state_w", "crft_class_a_w")
    out.append(Arm("a field the contract lacks", src, {**pc.CENSUS, key: pc.Row("field", "TALKER_DECL.DECLARE", "")},
                   "which the publication block does not define", "unknown-field"))
    out.append(Arm("a stale row", src, {**pc.CENSUS, ("pp_cd_srp_granted_slope_bps_w", "lwsrp_idle_slope"):
                                        pc.Row("status", "", "planted")},
                   "stale row: the datapath no longer reads pp_cd_srp_granted_slope_bps_w", "stale-row"))
    out += [Arm(f"port census: {a.what}", src, pc.CENSUS, a.word, a.rule, ports=a.ports, excluded=a.excluded,
                plant=a.plant, rides=True)
            for a in port_arms(census_ports.PORTS, census_ports.REMOVED_WITH_WRAPPER, census_ports.Port)]
    return out + paired_arms(src)


def unraised_arm(src: pc.Sources) -> Arm:
    """An event of the split's own: its row stands for no port of the wrapper, and the datapath never drives it."""
    port, rows = "o_ctl_evt.avb_chg_p", census_split.SPLIT_PORTS
    table = {**rows, "E": {**rows["E"], port: census_split.Face(("AVB_INFO_CHANGED",))}}
    return Arm("split census: an event without a counterpart in the wrapper, never raised", src, pc.CENSUS,
               f"split port {port} stands for no port of the wrapper, and nothing in the split datapath drives it",
               "split-drives", rides=True, split=pc.SplitPlan(table, TiedOut(port)))


def paired_arms(src: pc.Sources) -> list[Arm]:
    """One wrong carrier written into the port table and the split table alike: the two agree with each other, which
    the absent words hold, so each table's own rule must refuse it."""
    wrong = ("evt_i.gm_id",)
    ports, split = census_ports.PORTS, census_split.SPLIT_PORTS
    port_table = {**ports, "M": {**ports["M"], "link_up_i": census_ports.Port(wrong, "", "planted")}}
    split_table = {**split, "M": {**split["M"], "o_ctl_evt.link_up": census_split.Face(wrong, "", ("link_up_i",))}}
    both = {"ports": port_table, "split": pc.SplitPlan(split_table, wrapper=port_table),
            "absent": "stands for link_up_i, whose carrier"}
    return [Arm(f"both censuses: one wrong M carrier in both tables, as the {name} reads it", src, pc.CENSUS, word,
                rule, rides=True, **both)
            for name, word, rule in (
                ("port census", ("M port link_up_i is 1 bits", "its carrier evt_i.gm_id holds 64"), "port-width"),
                ("split census", "split M port o_ctl_evt.link_up is 1 bits; its carrier evt_i.gm_id holds 64",
                 "split-width"))]


def pick(at: tuple[Any, ...]) -> tuple[Shape, ...]:
    """The shapes an arm is elaborated in: the recipe's, every shape the builder builds,
    or the first one it builds that binds a parameter to at least a value."""
    every, out = shapes(), []
    for want in at:
        if want == "every":
            out += every
            continue
        hit = RECIPE if want == "recipe" else next((s for s in every if s.binds(*want)), None)
        if hit is None:
            raise CensusError(f"no shape the builder builds binds {want[0]} to {want[1]} or more")
        out.append(hit)
    return tuple(out)


def pinned(name: str, line: str) -> list[str]:
    """toolchain()'s refusal of a stand-in for tool name that prints line as its version, or no finding."""
    stub = WORK.path() / f"stub-{name}-{os.getpid()}"
    stub.write_text(f"#!/bin/sh\necho '{line}'\n", encoding="utf-8")
    stub.chmod(0o755)
    saved = os.environ.get(name.upper())
    os.environ[name.upper()] = str(stub)
    try:
        toolchain()
        return []
    except CensusError as exc:
        return [str(exc)]
    finally:
        if saved is None:
            os.environ.pop(name.upper(), None)
        else:
            os.environ[name.upper()] = saved


def outcome(arm: Arm, known: set[str], nets: dict | None, svs: list | None = None) -> list[str]:
    """Every finding the census makes on one arm; a refusal, or a failure, as one finding."""
    try:
        if arm.tool:
            return pinned(*arm.tool)
        plan = pc.Plan(pick(arm.at), 1, nets, arm.ports, arm.excluded, arm.plant, arm.split, svs)
        got, _ = pc.census(arm.src, arm.table, known, plan)
        return got
    except CensusError as exc:
        return [f"the census cannot read it: {exc}"]
    except Exception as exc:                # a rule removed can break the census, which refuses nothing
        return [f"the census failed: {type(exc).__name__}: {exc}"]


def refused(arm: Arm, got: list[str]) -> tuple[bool, str]:
    """(the arm's verdict, why): a control holds no finding, a plant one carrying all its words."""
    if arm.word is None:
        return not got, f"{len(got)} finding(s)" + "".join(f"\n    {f}" for f in got[:3])
    words = (arm.word,) if isinstance(arm.word, str) else arm.word
    hit = [f for f in got if all(w in f for w in words)]
    stray = [f for f in got if arm.absent and arm.absent in f]
    if stray:
        return False, f"refused for another reason too ({stray[0]})"
    return bool(hit), f"refused ({hit[0]})" if hit else f"accepted ({got[:1] or 'no finding'})"


def run_arm(job: tuple[Arm, set[str], tuple[Arm, ...]]) -> list[tuple[Arm, bool, str, bool | None]]:
    """One arm, then each arm riding on its netlist: (the arm, its verdict, its line,
    whether removing its rule let it through; None when it names no rule). The worker
    keeps no netlist between two jobs."""
    arm, known, riders = job
    nets: dict = {}
    try:
        return [judge_arm(a, known, nets) for a in (arm, *riders)]
    finally:
        pc.forget()


def judge_arm(arm: Arm, known: set[str], nets: dict) -> tuple[Arm, bool, str, bool | None]:
    """One arm with every rule, then without its own, on the netlists nets holds. A
    netlist arm plants each netlist once, so both judgements read one planted copy."""
    if isinstance(arm.src, str):
        return arm, False, f"[BAD] planted {arm.what}: {arm.src}", None
    given = arm
    if arm.plant is not None:
        planted: dict[int, Any] = {}

        def once(net: Any, plant: Any = arm.plant) -> Any:
            """The arm's plant, made once per netlist, so both judgements read one planted copy."""
            if id(net) not in planted:
                planted[id(net)] = (net, plant(net))
            return planted[id(net)][1]
        arm = replace(arm, plant=once)
    # an arm over every shape keeps none of its netlists: they are two for each shape, several GB
    every = "every" in arm.at
    svs: list = []
    ok, why = refused(arm, outcome(arm, known, None if every else nets, svs))
    line = f"[{'ok' if ok else 'BAD'}] {'' if arm.word is None else 'planted '}{arm.what}: {why}"
    if arm.rule is None:
        return given, ok, line, None
    census_rules.OFF.add(arm.rule)
    try:
        # an elaboration made without the rule is read once, so nothing keeps it either
        got = outcome(arm, known, None if every or arm.rule in ELABORATION else nets,
                      svs if arm.rule in SURVEYS_ALONE else None)
        held = bool(got) if arm.alone else refused(arm, got)[0]
    finally:
        census_rules.OFF.discard(arm.rule)
    return given, ok, line, not held


def enforced() -> set[str]:
    """Every rule name a live() in the census's code tests."""
    return {n for f in ENFORCERS for n in LIVE.findall((HERE / f).read_text(encoding="utf-8"))}


def mutations(every: list[Arm], through: list[bool | None]) -> int:
    """Print each rule's removal and the arms planted against it; the number of rules no arm proves."""
    lines = [f"rule {n}: census_rules.RULES names it and no live() tests it" for n in sorted(set(RULES) - enforced())]
    lines += [f"rule {n}: a live() tests it and census_rules.RULES does not name it"
              for n in sorted(enforced() - set(RULES))]
    for line in lines:
        print(f"[BAD] {line}")
    failed = len(lines)
    for name in RULES:
        mine = [(a.what, t) for a, t in zip(every, through) if a.rule == name]
        held = [what for what, t in mine if not t]
        ok = bool(mine) and not held
        print(f"[{'ok' if ok else 'BAD'}] rule {name}: " + (
            "no arm is planted against it" if not mine else
            f"removed, it lets through every one of its {len(mine)} arm(s), e.g. {mine[0][0]}" if ok else
            f"removed, {len(held)} of its {len(mine)} arm(s) are still refused, e.g. {held[0]}"))
        failed += not ok
    print(f"mutations: {failed} of {len(RULES)} rule(s) no arm proves")
    return failed


def jobs_for(src: pc.Sources, known: set[str]) -> list[tuple[Arm, set[str], tuple[Arm, ...]]]:
    """The complete execution inventory, with every rider bound to its original host (#1008)."""
    every, n = arms(src), len(shapes())
    every.sort(key=lambda a: -reach(a.at, n))       # stable: the larger shapes first
    load: dict[int, tuple[Arm, ...]] = {}
    for both in (False, True):
        # a split arm rides on an arm that elaborated the tracked sources in both placements
        riders = [a for a in every if a.rides and (a.split is not None) == both]
        hosts = [a for a in every if not a.rides and a.src is src and a.at == ("recipe",) and not a.tool
                 and (a.split is not None) == both]
        if riders and not hosts:
            raise CensusError("no arm elaborates the tracked sources for the port arms to ride on")
        load |= {id(h): tuple(riders[k::len(hosts)]) for k, h in enumerate(hosts)}
    jobs_list = [(a, known, load.get(id(a), ())) for a in every if not a.rides]
    # stable: the larger shapes first, then the hosts carrying port arms
    jobs_list.sort(key=lambda j: (-reach(j[0].at, n), -len(j[2])))
    return jobs_list


def reach(at: tuple[Any, ...], n: int) -> int:
    """How many shapes beyond the recipe's an arm elaborates, of the n the builder builds: the
    larger take longest, so they start first."""
    return sum(n if w == "every" else w != "recipe" for w in at)


def selftest(src: pc.Sources, known: set[str], jobs: int) -> int:
    """Every arm and rule removal, in the same order as the complete execution inventory."""
    began = time.monotonic()
    jobs_list = jobs_for(src, known)
    WORK.roms()                        # once, here: the workers share this process's scratch directory
    failed, judged, through = 0, [], []
    with ProcessPoolExecutor(max_workers=jobs, mp_context=multiprocessing.get_context("fork")) as pool:
        for results in pool.map(run_arm, jobs_list):
            for arm, ok, line, held in results:
                print(line, flush=True)
                failed += not ok
                judged.append(arm)
                through.append(held)
    print(f"selftest: {failed} of {len(judged)} arm(s) failed; {len(judged)} arm(s) and their rules' removals "
          f"in {time.monotonic() - began:.0f} s at --jobs {jobs}")
    return failed + mutations(judged, through)
