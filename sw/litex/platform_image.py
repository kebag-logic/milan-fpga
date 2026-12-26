#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""platform_image.py - the split placement's platform image, for a launch (#1178).

A split config's launch reads its control firmware from the path its own argv
names (sw/builder/out/<config>/ctrl_app.elf). This file has the two halves of
that:

    platform_image.py build configs/<config>.yaml
        links the image and puts it there, with a record of what it was made of;
    platform_image.py check <the launch's milan_soc.py arguments>
        exits 2, with the reason and the command above, unless the image is
        there and its record is that of this config and this commit. The
        launchers ask before they start anything in the background, where an
        error would be out of sight.

`build` needs what the build itself needs, the packages of platform_image_pins.txt
and the pinned RV32 compiler; it runs no Vivado. The image is linked against
addresses only a split SoC export gives, and an export needs an image, so the
first export takes the service-budget harness's fixture image. That is sound
only if the addresses do not depend on the image: a last export, with the
platform image itself, must give the same csr.csv rows, or nothing is put in
place.
"""
from __future__ import annotations

import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BUDGET = ROOT / "tb/verilator/ctrl_service_budget"
LINK = ROOT / "sw/firmware/ctrl/test/ctrl_plat_image.py"
FLAG = "--ctrl-firmware"
#: The AVB interfaces of a shipping image.
INTERFACES = 1


class Refusal(RuntimeError):
    """Why an image cannot be built, or why a launch would stop on its image."""


def digest(path: Path) -> str:
    """The file's sha256."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def value(argv: list[str], flag: str) -> str | None:
    """The flag's value as argparse takes it, the last one given; "" for none after it, None without the flag."""
    found = None
    for at, arg in enumerate(argv):
        if arg == flag:
            found = argv[at + 1] if at + 1 < len(argv) else ""
        elif arg.startswith(flag + "="):
            found = arg.partition("=")[2]
    return found


def image_of(config: Path) -> Path:
    """Where the launch of a split config reads its image; the record is beside it, as .json."""
    return ROOT / "sw/builder/out" / config.stem / "ctrl_app.elf"


def split_config(config: Path) -> None:
    """Refuse a config that is not a file directly under configs/, or that does not state the split placement:
    the image's identity comes from the config as it stands, and its path from the config's name."""
    if config.parent != ROOT / "configs" or not config.is_file():
        raise Refusal(f"{config} is not a config directly under {ROOT / 'configs'}")
    sys.path.insert(0, str(ROOT / "sw/builder"))
    import endstation_builder as eb  # noqa: PLC0415 - needs PyYAML

    if value(eb.emit_soc_argv(eb.load_config(str(config))), FLAG) is None:
        raise Refusal(f"{config.name} does not state `placement: split`, so there is no platform image for it. "
                      "State it in the config, or launch without BUILD_PLACEMENT=split")


def record(config: Path) -> dict[str, str]:
    """What an image of config is made of, apart from its own bytes."""
    head = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True, check=False)
    return {"config": f"configs/{config.name}", "config sha256": digest(config), "placement": "split",
            "commit": head.stdout.strip() or "no git checkout"}


def differs(image: Path, config: Path) -> str:
    """How the image and its record differ from what config and this commit need, or nothing."""
    if not image.is_file():
        return "is not there"
    try:
        noted = dict(json.loads(image.with_suffix(".json").read_text()))
    except (OSError, ValueError, TypeError):
        return "has no record of what it was made of"
    wrong = [key for key, want in {**record(config), "image sha256": digest(image)}.items() if noted.get(key) != want]
    return f"does not fit this launch: another {', '.join(wrong)}" if wrong else ""


def check(argv: list[str]) -> None:
    """Refuse a launch with argv whose platform image is absent, or not the one of its config and commit."""
    for name in (arg.partition("=")[0] for arg in argv):
        if len("--ctrl-") < len(name) < len(FLAG) and FLAG.startswith(name):
            raise Refusal(f"write {FLAG} in full: {name} is a short form of it")
    named = value(argv, FLAG)
    if named is None:
        return
    config = ROOT / "configs" / (Path(value(argv, "--entity-gen-dir") or "").name + ".yaml")
    image = ROOT / named
    if image != image_of(config):
        # named by hand, so there is no record: only what milan_soc.py could not read at all is refused
        head = image.read_bytes()[:20] if image.is_file() else b""
        if head[:6] != b"\x7fELF\x01\x01" or head[18:] != b"\xf3\x00":
            raise Refusal(f"{image}, given with {FLAG}, is not an RV32 ELF file")
        return
    split_config(config)
    why = differs(image, config)
    if why:
        command = shlex.join([sys.executable, str(Path(__file__).resolve()), "build", str(config)])
        raise Refusal(f"the platform image {image} {why}. Build it first: {command}")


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
        raise Refusal("the split SoC's csr.csv depends on the image, so no image can be linked against it")
    return elf


def install(elf: Path, config: Path, made_of: dict[str, str]) -> None:
    """Put elf and then its record in place, each in one step from a temporary file of this run's own. Between
    the two steps `check` refuses the image, and two runs cannot write into one file."""
    target = image_of(config)
    target.parent.mkdir(parents=True, exist_ok=True)
    noted = json.dumps({**made_of, "image sha256": digest(elf)}, indent=2) + "\n"
    for path, content in ((target, elf.read_bytes()), (target.with_suffix(".json"), noted.encode())):
        with tempfile.NamedTemporaryFile(dir=target.parent, prefix=path.name, delete=False) as part:
            part.write(content)
        os.replace(part.name, path)


def last_words(work: Path) -> str:
    """The last line of the newest log in work, or nothing."""
    logs = sorted(work.rglob("*.log"), key=lambda log: log.stat().st_mtime_ns)
    lines = logs[-1].read_text(errors="replace").split("\n") if logs else []
    return next((line.strip() for line in reversed(lines) if line.strip()), "")


def build(config: Path) -> None:
    """Link config's platform image and put it where the config's launch reads it. The work directory of a
    failed build is kept, for its logs."""
    split_config(config)
    made_of = record(config)
    # the launchers' own seed (#362): without it two exports can spell the CPU's ISA string in another order
    os.environ["PYTHONHASHSEED"] = "0"
    work = Path(tempfile.mkdtemp(prefix="platform-image-"))
    try:
        install(link(work, config), config, made_of)
    except (RuntimeError, ModuleNotFoundError) as why:
        raise Refusal(f"{why}\n{last_words(work)}\nlogs: {work}") from why
    shutil.rmtree(work)
    print(f"platform image of {config.name}: {image_of(config)}")


def main(argv: list[str]) -> int:
    """`build CONFIG` or `check ARGUMENTS`: 0, 1 for an image that was not built, 2 for a refused launch."""
    try:
        if len(argv) == 2 and argv[0] == "build":
            build(Path(argv[1]).resolve())
        elif argv[:1] == ["check"]:
            check(argv[1:])
        else:
            print("usage: platform_image.py build CONFIG.yaml | check [milan_soc.py arguments]", file=sys.stderr)
            return 2
    except Refusal as why:
        print(why if argv[0] == "check" else f"platform image NOT built: {why}", file=sys.stderr)
        return 2 if argv[0] == "check" else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
