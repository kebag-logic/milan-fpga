#!/usr/bin/env python3
"""R976-2 probe: forms of an RV32 compile that differ from ctrl_build's flags, judged by the flag gate (#723).

Reads the gate from the checkout named by argv[1] and writes nothing there. Each plant is an in-memory
module `plant.py` (or one replaced text) handed to the gate's own findings(); the probe prints, per plant,
whether the gate reports a finding that names it. A plant the gate passes is a compile whose flags differ
from RV32_FLAGS with no stated reason (#723 acceptance 2).

Usage: python3 -I probe_723_flag_gate.py /path/to/checkout
Exit 0 always; the lines are the result.
"""
import importlib.util
import sys
from pathlib import Path

gate_path = Path(sys.argv[1]) / "sw/firmware/ctrl/test/check_rv32_flags.py"
spec = importlib.util.spec_from_file_location("check_rv32_flags", gate_path)
gate = importlib.util.module_from_spec(spec)
sys.modules["check_rv32_flags"] = gate
spec.loader.exec_module(gate)

tree = gate.checkout()
assert not gate.findings(tree, gate.COMPILES, gate.STATED), "checkout not clean"
HEAD = "import subprocess\nfrom ctrl_build import RV32_FLAGS\n\n"
PLANTS = {
    # --- controls the gate is expected to catch
    "control: -O3 literal beside RV32_FLAGS":
        HEAD + 'def build(cc, src):\n    subprocess.run([cc, *RV32_FLAGS, "-O3", "-c", src])\n',
    # --- candidate escapes
    "flags in one split string": HEAD + 'EXTRA = "-O3 -mcmodel=medany -mno-relax -fstack-protector-strong".split()\n\n\n'
        'def build(cc, src):\n    subprocess.run([cc, *RV32_FLAGS, *EXTRA, "-c", src])\n',
    "-fPIC literal": HEAD + 'def build(cc, src):\n    subprocess.run([cc, *RV32_FLAGS, "-fPIC", "-c", src])\n',
    "-fPIE literal": HEAD + 'def build(cc, src):\n    subprocess.run([cc, *RV32_FLAGS, "-fPIE", "-c", src])\n',
    "-Ofast literal": HEAD + 'def build(cc, src):\n    subprocess.run([cc, *RV32_FLAGS, "-Ofast", "-c", src])\n',
    "-O2 with trailing blank stripped later":
        HEAD + 'def build(cc, src):\n    subprocess.run([cc, *RV32_FLAGS, "-O3 ".strip(), "-c", src])\n',
    "second import rebinding RV32_FLAGS":
        HEAD + 'from nvm_rv32 import RV32_FLAGS\n\n\ndef build(cc, src):\n    subprocess.run([cc, *RV32_FLAGS, "-c", src])\n',
    "import-as rebinding RV32_FLAGS":
        HEAD + 'import plant_flags as RV32_FLAGS\n\n\ndef build(cc, src):\n    subprocess.run([cc, *RV32_FLAGS, "-c", src])\n',
    "def rebinding RV32_FLAGS":
        HEAD + 'def RV32_FLAGS():\n    return ()\n\n\ndef build(cc, src):\n    subprocess.run([cc, *RV32_FLAGS, "-c", src])\n',
    "-c appended, no display holds it":
        'import subprocess\n\n\ndef build(cc, src):\n    cmd = [cc, src]\n    cmd.append("-c")\n    subprocess.run(cmd)\n',
    "-c held in a named constant":
        'import subprocess\nCOMPILE_ONLY = "-c"\n\n\ndef build(cc, src):\n    subprocess.run([cc, COMPILE_ONLY, src])\n',
    "shell string compile": 'import subprocess\n\n\ndef build(cc, src):\n    subprocess.run(f"{cc} -c {src}", shell=True)\n',
    "-S compile, no -c": 'import subprocess\n\n\ndef build(cc, src):\n    subprocess.run([cc, "-S", src])\n',
    "-specs= literal": HEAD + 'def build(cc, src):\n    subprocess.run([cc, *RV32_FLAGS, "-specs=picolibc.specs", "-c", src])\n',
    "--param literal": HEAD + 'def build(cc, src):\n    subprocess.run([cc, *RV32_FLAGS, "--param=ssp-buffer-size=4", "-c", src])\n',
    "-U macro undoing NDEBUG": HEAD + 'def build(cc, src):\n    subprocess.run([cc, *RV32_FLAGS, "-UNDEBUG", "-c", src])\n',
    "starred RV32_FLAGS sliced in the display":
        HEAD + 'def build(cc, src):\n    subprocess.run([cc, *RV32_FLAGS, *RV32_FLAGS[:0], "-c", src])\n',
    "RV32_FLAGS starred, then a filtered copy in a second display":
        HEAD + 'def build(cc, src):\n    keep = [f for f in RV32_FLAGS if "stack" not in f]\n'
               '    subprocess.run([cc, *keep] + ["-c", src] + [*RV32_FLAGS][:0])\n',
    "module attribute monkeypatch of ctrl_build":
        'import ctrl_build\nctrl_build.RV32_FLAGS = ("-O3",)\n',
}
for what, text in PLANTS.items():
    got = [line for line in gate.findings({**tree, "plant.py": text}, gate.COMPILES, gate.STATED) if "plant.py" in line]
    print(("CAUGHT " if got else "PASSED ") + what + (": " + " | ".join(g.split(" (")[0] for g in got) if got else ""))
for flag in ("-fPIC", "-fPIE", "-Ofast", "-O", "-Og", "-fno-pic", "-mcmodel=medany", "-specs=x", "-pie", "-static", "-g"):
    print(f"FLAG regex {'matches' if gate.FLAG.fullmatch(flag) else 'does NOT match'} {flag}")
