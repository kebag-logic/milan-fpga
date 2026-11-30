#!/usr/bin/env python3
"""Compile the gPTP port and adapter of a commit with the split hart's flags and list their compiler-runtime calls.

Usage: runtime_shift_probe.py REPO COMMIT OUTDIR
Exports COMMIT's sw/ tree with `git archive` into OUTDIR/<commit>, compiles gptp/gptp.c and gptp/gptp_mbx.c with
ctrl_build.SPLIT_RV32_FLAGS plus the split layout's section flags and -DCTRL_IMAGE_GPTP (as an image built
--with-gptp compiles them), using the pinned RV32 compiler (fw_rv32's first candidate, ~/br-milan-rv32),
and prints each object's undefined symbols that start with "__" and the function that calls each. It checks PR #966's claim that after the divide by
one-bit shifts no gPTP object calls __lshrdi3 or __ashldi3.
"""
import ast
import shutil
import subprocess
import sys
from pathlib import Path


def constant(path: Path, name: str):
    """A module-level tuple or string constant of a Python file, read without importing it."""
    env = {}
    for node in ast.parse(path.read_text()).body:
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            try:
                env[node.targets[0].id] = eval(compile(ast.Expression(node.value), str(path), "eval"), env)
            except Exception:
                pass
    return env[name]


def main() -> int:
    repo, commit, out = Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3])
    tree = out / commit
    tree.mkdir(parents=True, exist_ok=True)
    archive = subprocess.run(["git", "-C", str(repo), "archive", commit, "sw"], check=True, capture_output=True).stdout
    subprocess.run(["tar", "-x", "-C", str(tree)], input=archive, check=True)
    flags = [*constant(tree / "sw/firmware/ctrl/test/ctrl_build.py", "SPLIT_RV32_FLAGS"),
             "-fno-pie", "-ffunction-sections", "-fdata-sections", "-DCTRL_IMAGE_GPTP"]
    cands = [str(Path.home() / "br-milan-rv32/host/bin/riscv32-linux-gcc")]
    cc = next(c for c in cands if shutil.which(c))
    gcc_inc = subprocess.run([cc, "-print-file-name=include"], capture_output=True, text=True, check=True).stdout.strip()
    src = tree / "sw/firmware/ctrl"
    gen = sorted({p.parent for p in tree.glob("sw/**/mbx_contract.h")})
    inc = [f"-I{src / d}" for d in ("gptp", "loop", "mbx", "plat", "")] + [f"-I{g}" for g in gen]
    inc += [f"-I{repo / 'third_party/tsn-c-stack/include'}"]
    inc += ["-nostdinc", "-isystem", gcc_inc, "-I", str(tree / "sw/firmware/gtest/rv32_include")]
    nm = cc.removesuffix("gcc") + "nm"
    print(f"# {commit}: {cc} {subprocess.run([cc, '--version'], capture_output=True, text=True).stdout.splitlines()[0]}")
    for name in ("gptp/gptp.c", "gptp/gptp_mbx.c"):
        obj = out / f"{commit}-{Path(name).stem}.o"
        r = subprocess.run([cc, *flags, *inc, "-c", str(src / name), "-o", str(obj)], capture_output=True, text=True)
        if r.returncode:
            print(f"{commit} {name}: COMPILE FAILED\n{r.stderr[-1500:]}")
            continue
        und = subprocess.run([nm, "-u", str(obj)], capture_output=True, text=True, check=True).stdout.split()
        print(f"{commit} {name}: runtime calls {sorted(s for s in und if s.startswith('__'))}")
        dis = subprocess.run([cc.removesuffix("gcc") + "objdump", "-dr", str(obj)], capture_output=True, text=True,
                             check=True).stdout
        fn = ""
        for line in dis.splitlines():
            if line.endswith(">:") and "<." not in line:
                fn = line.split("<", 1)[1].rstrip(">:")
            if "R_RISCV_CALL_PLT" in line and line.split()[-1].startswith("__"):
                print(f"    {fn} calls {line.split()[-1]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
