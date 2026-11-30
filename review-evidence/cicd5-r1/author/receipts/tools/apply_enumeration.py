"""Apply the reviewed decisions from the scratch enumeration to the lane's command table and census (#838).

Usage (from the lane root): python3 apply_enumeration.py <forms.jsonl> <enumerate.uniq>
- forms.jsonl: each command form the walker could not classify, normalized as the walker normalizes it.
  A form of a known command is appended to its patterns; a built test binary without a row gets one under the
  table's standing reason; a known row lacking the executable's path gets the path.
- the 20 executing scripts (below) are declared with their reviewed reasons and a placeholder digest; the caller
  re-pins them through scripts/ci_command_table_pins.py, so no digest is written here.
- the two inline programs, the xargs child form and the two exact uses, each reviewed one by one.
Every write goes through ci_tool_inventory.serialized, the files' own serializer.
"""
import hashlib
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, "scripts")
from ci_tool_inventory import serialized  # noqa: E402

TABLE, CENSUS = Path("ci/image/command-table.json"), Path("ci/image/syntax-census.json")
BUILT = "Execute a locally built test binary; no tool installation."
MUTANTS = ("Mutation driver: plants each defect in a private copy and builds and runs the suite's harness on it with "
           "the existing tools; installs nothing.")
SCRIPTS = {
    "tb/verilator/avtp_rxmon/depkt_mutants.py": MUTANTS,
    "tb/verilator/mbx/dma_mutants.py": MUTANTS,
    "tb/verilator/media_phase/phase_mutants.py": MUTANTS,
    "tb/verilator/milan_dp/bootsa_mutants.py": MUTANTS,
    "tb/verilator/milan_dp/linkreset_plants.py": MUTANTS,
    "tb/verilator/milan_dp/split_mutants.py": MUTANTS,
    "tb/verilator/milan_dp/srptx_mutants.py": MUTANTS,
    "tb/verilator/milan_dp_render/ship8_mutants.py": MUTANTS,
    "tb/verilator/pp_shadow/drops_mutant.py": MUTANTS,
    "tb/verilator/pp_shadow/reboot_mutant.py": MUTANTS,
    "tb/verilator/reboot_ctrl/mutants.py": MUTANTS,
    "tb/verilator/render_queue/mutants.py": MUTANTS,
    "tb/verilator/tdm_render/master_mutants.py": MUTANTS,
    "tb/verilator/input_loopback/bounds.py": "Checks retention refusal and the capture-stamp error budget with the "
                                             "suite's own build; installs nothing.",
    "tb/verilator/input_loopback_dp/run.py": "Generates an enabled product shape with the checkout's builder and runs "
                                             "its parent integration test; installs nothing.",
    "tb/verilator/milan_dp/gen_boot_fw.py": "Stages the firmware's boot for the bootsa leg with the checkout's "
                                            "generators and the pinned compiler; installs nothing.",
    "tb/verilator/milan_dp/gen_gptp_leg_ucode.py": "Generates a gPTP leg's engine image through the checkout's "
                                                   "builder; installs nothing.",
    "tb/verilator/milan_dp/srptx_grade.py": "Grades the split build's recorded SRP transmit capture; installs nothing.",
    "tb/verilator/milan_dp/twin_compare.py": "Compares the two placements' recorded captures; installs nothing.",
    "tb/verilator/milan_dp/twin_fw.py": "Builds the split half's firmware with the pinned compiler; installs nothing.",
}
INLINE = ("python3:6cdd97b93804814c8719a4a77075f700752472dd67d34d0f519f84343ba52419",
          "Reads one constant from the checkout's microcode generator by path (runpy); installs nothing.")
XARGS = ["-P", "3", "-I{}", "sh", "-c",
         "obj_dir/Vmedia_phase +case=$1 > obj_logs/$1.log 2>&1; echo $? > obj_logs/$1.rc", "sh", "{}"]
EXACT = {"60aaa418bc400fa5044e42f5212cbbd8fd924ee48ed31d0551f59f5940a72d8d": ("tb/verilator/media_phase/Makefile", "xargs"),
         "667b9bd06e3dfcedd19bfe254527dcecd4c06b45368aa7aa0e277d60978f16ab": ("tb/verilator/milan_dp_render/Makefile",
                                                                              "assignment")}


def pattern(row: dict) -> list:
    """The table's spelling of a form: a runtime word is the <runtime> slot."""
    return ["<runtime>" if runtime else word for word, runtime in zip(row["form"], row["runtime"])]


def main() -> int:
    forms_path, uniq_path = Path(sys.argv[1]), Path(sys.argv[2])
    table = json.loads(TABLE.read_text())
    census = json.loads(CENSUS.read_text())
    commands = table["commands"]
    added = {"forms": 0, "rows": 0, "paths": 0}
    for line in forms_path.read_text().splitlines():
        item = json.loads(line)
        key, form = item["key"], pattern(item)
        row = commands.get(key)
        if row is None:
            if not re.fullmatch(r"V\w+", key):
                raise SystemExit(f"no row for {key!r}, and it is no built test binary: review by hand")
            row = commands[key] = {"class": "non-installing", "executables": [key], "patterns": [], "reason": BUILT}
            added["rows"] += 1
        if item["name"] not in row["executables"]:
            row["executables"] = sorted({*row["executables"], item["name"]})
            added["paths"] += 1
        if not row.get("handler") and form not in row["patterns"]:
            row["patterns"].append(form)
            added["forms"] += 1
    table["commands"] = dict(sorted(commands.items()))
    for name, reason in SCRIPTS.items():
        assert name not in table["scripts"] and Path(name).is_file(), name
        table["scripts"][name] = {"class": "reviewed non-installing", "reason": reason, "sha256": "0" * 64}
    table["inline"][INLINE[0]] = {"class": "non-installing", "reason": INLINE[1]}
    if XARGS not in commands["xargs"]["patterns"]:
        commands["xargs"]["patterns"].append(XARGS)
    # The xargs child is an inline sh program, pinned by its text.
    program = XARGS[5]
    table["inline"]["sh:" + hashlib.sha256(program.encode()).hexdigest()] = {
        "class": "non-installing",
        "reason": "Runs the suite's built media_phase model for one case and records its log and status; installs nothing."}
    for digest, (source, kind) in EXACT.items():
        entry = census["shell_exact_uses"].setdefault(digest, {"sources": [], "kinds": []})
        entry["sources"] = sorted({*entry["sources"], source})
        entry["kinds"] = sorted({*entry["kinds"], kind})
    TABLE.write_text(serialized(table))
    CENSUS.write_text(serialized(census))
    print(added, len(SCRIPTS), "scripts declared")
    unhandled = [l for l in uniq_path.read_text().splitlines()
                 if not l.startswith(("unclassified command", "undeclared executing", "unclassified runtime command name",
                                      "changed declared script", "unclassified inline", "uncensused xargs",
                                      "uncensused shell xargs", "uncensused shell assignment"))]
    print("enumerated kinds not applied here:", unhandled)
    return 0


if __name__ == "__main__":
    sys.exit(main())
