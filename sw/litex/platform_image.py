#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""platform_image.py - the split placement's platform image, for a launch (#1178).

A split config's launch reads its control firmware from the path the config's
own argv names (--ctrl-firmware, sw/builder/out/<config>/ctrl_app.elf). This
file has the two halves of that:

    python3 sw/litex/platform_image.py build configs/<config>.yaml
        links the image and puts it at that path;
    python3 sw/litex/platform_image.py check <milan_soc.py arguments>
        exits 2, naming the path and the command above, when the image those
        arguments name is not a file. The launchers call it before they start
        anything in the background, where the error would be out of sight.

`build` needs what the build itself needs (the LiteX environment with the
product patches, the submodules) and the pinned RV32 compiler; it runs no
Vivado. The image is linked against addresses only a split SoC export gives,
and an export needs an image, so the first export takes the service-budget
harness's fixture image. That is sound only if the addresses do not depend on
the image: a last export, with the platform image itself, must give the same
csr.csv rows, or nothing is put in place.
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BUDGET = ROOT / "tb/verilator/ctrl_service_budget"
LINK = ROOT / "sw/firmware/ctrl/test/ctrl_plat_image.py"
FLAG = "--ctrl-firmware"
#: The AVB interfaces of a shipping image.
INTERFACES = 1


def named_image(argv: list[str]) -> str | None:
    """The image milan_soc.py would read from argv, the last one given as argparse takes it; None for no image."""
    image = None
    for at, arg in enumerate(argv):
        if arg == FLAG:
            image = argv[at + 1] if at + 1 < len(argv) else ""
        elif arg.startswith(FLAG + "="):
            image = arg.partition("=")[2]
    return image


def refusal(argv: list[str]) -> str | None:
    """Why a launch with argv would stop for want of its platform image, or None."""
    image = named_image(argv)
    if image is None or (image and (ROOT / image).is_file()):
        return None
    config = f"configs/{Path(image).parent.name}.yaml"
    if not (ROOT / config).is_file():
        config = "configs/<config>.yaml"
    return (f"the split placement's platform image {image or '(no path given)'} is not there. "
            f"Build it first: python3 sw/litex/platform_image.py build {config}")


def csr_rows(soc: Path) -> list[str]:
    """An export's csr.csv without its banner, which carries the time."""
    return [row for row in (soc / "csr.csv").read_text().splitlines() if not row.startswith("#")]


def link(work: Path, config: Path) -> Path:
    """The platform image of config, linked in work against the split SoC's own map and checked against it."""
    sys.path.insert(0, str(BUDGET))
    import build as budget  # noqa: PLC0415 - the harness needs the LiteX environment, `check` does not

    shape = config.stem
    flash_map = budget.flash_map(work / "map/flash-map", shape)
    soc, runtime = work / "map/mapped/soc", work / "map/mapped/runtime"
    budget.run([sys.executable, "-B", str(LINK), "--config", str(config), "--interfaces", str(INTERFACES),
                "--csr-csv", str(soc / "csr.csv"), "--flash-map", str(flash_map), "--output", str(work / "image"),
                "--libc", str(runtime / "libc.a"), "--compiler-runtime", str(runtime / "libcompiler_rt.a")],
               work / "image.log", cwd=ROOT)
    elf = work / "image/ctrl_app.elf"
    if csr_rows(budget.soc_export(work, shape, elf)) != csr_rows(soc):
        raise RuntimeError("the split SoC's csr.csv depends on the image, so no image can be linked against it")
    return elf


def install(elf: Path, target: Path) -> None:
    """Put elf at target in one step: a launch reads the old image or the new one, never a part of one."""
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".part")
    shutil.copyfile(elf, part)
    os.replace(part, target)


def build(config: Path) -> int:
    """Link config's platform image and put it where the config's launch reads it. The work directory of a
    failed build is kept, for its logs."""
    sys.path.insert(0, str(ROOT / "sw/builder"))
    import endstation_builder as eb  # noqa: PLC0415 - needs PyYAML, `check` does not

    image = named_image(eb.emit_soc_argv(eb.load_config(str(config))))
    if image is None:
        print(f"{config} is not a split config: its build reads no platform image")
        return 0
    # the launchers' own seed (#362): without it two exports can spell the CPU's ISA string in another order
    os.environ["PYTHONHASHSEED"] = "0"
    work = Path(tempfile.mkdtemp(prefix="platform-image-"))
    try:
        elf = link(work, config)
    except RuntimeError as why:
        print(f"platform image NOT built: {why}\nlogs: {work}", file=sys.stderr)
        return 1
    install(elf, ROOT / image)
    shutil.rmtree(work)
    print(f"platform image of {config.stem}: {image}")
    return 0


def main(argv: list[str]) -> int:
    """`build CONFIG` or `check ARGUMENTS`."""
    if len(argv) == 2 and argv[0] == "build" and Path(argv[1]).is_file():
        return build(Path(argv[1]).resolve())
    if argv[:1] == ["check"]:
        why = refusal(argv[1:])
        if why:
            print(why, file=sys.stderr)
        return 2 if why else 0
    print("usage: platform_image.py build CONFIG.yaml | check [milan_soc.py arguments]", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
