#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""platform_image_selftest.py - a split launch without its platform image is refused in sight (#1178).

Runs sw/litex/build.sh and sw/litex/sweep.sh for real, up to the point where they start milan_soc.py in the
background, with a scratch HOME whose stand-ins note that start and end it: no LiteX, no Vivado, and no image
is read or written in the checkout. An image that is absent must stop the launcher with status 2, the path and
the command that builds the image, and nothing started. An image that is present, or a placement that needs
none, must start. Each launcher with its check taken out must start without the image, or the arm proves
nothing. platform_image.py's own rule is held on a stand-in harness: an image is put in place only when the
register map is the same with it. check_deploy_shape.py --self-test runs this;
`python3 scripts/platform_image_selftest.py` runs it alone.
"""
from __future__ import annotations

import os
import site
import subprocess
import sys
import tempfile
import time
import types
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "sw/litex"))
import platform_image  # noqa: E402  (path set above)

BUILD = ROOT / "sw/litex/build.sh"
SWEEP = ROOT / "sw/litex/sweep.sh"
CHECK_CALLS = {BUILD: "    check_platform_images\n",
               SWEEP: '  python3 "$R/sw/litex/platform_image.py" check $BASE || exit 2  # shellcheck disable=SC2086\n'}
#: The end of sweep.sh's launch line, where an arm names its own image; build.sh takes one after `--`.
SWEEP_TAIL = '--vivado-max-threads 32 --build"'
COMMAND = "python3 sw/litex/platform_image.py build configs/"
START_WAIT_S = 20.0

#: The scratch python3: a milan_soc.py start is noted and ended, anything else is the real interpreter's.
PYTHON = """#!/bin/bash
case "$1" in *milan_soc.py) echo start >> "{home}/started"; exit 0;; esac
exec "{python}" "$@"
"""


class Outcome(NamedTuple):
    """One launcher run: its status, what it said, and how many milan_soc.py starts followed."""

    status: int
    said: str
    starts: int


def scratch_home(home: Path) -> None:
    """The stand-ins both launchers reach through HOME."""
    tools = home / "litex-milan/venv/bin"
    tools.mkdir(parents=True)
    (home / "litex-milan/work").mkdir()
    for vivado in ("Xilinx", "Xilinx2"):
        settings = home / vivado / "2026.1/Vivado/settings64.sh"
        settings.parent.mkdir(parents=True)
        settings.write_text("")
    for name, text in (("python3", PYTHON.format(home=home, python=sys.executable)), ("sleep", "#!/bin/bash\n")):
        (tools / name).write_text(text)
        (tools / name).chmod(0o755)


def launch(script: Path, text: str, args: list[str], expected: int, placement: str = "") -> Outcome:
    """`script`'s `text` run with `args` in a scratch HOME; waits for `expected` background starts."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as scratch:
        home = Path(scratch)
        scratch_home(home)
        env = {k: v for k, v in os.environ.items() if k not in ("BUILD_CFG", "BUILD_PLACEMENT")}
        env.update(HOME=str(home), PYTHONUSERBASE=site.getuserbase(), TAG="selftest",
                   PATH=f"{home}/litex-milan/venv/bin:{env['PATH']}")
        if placement:
            env["BUILD_PLACEMENT"] = placement
        ran = subprocess.run(["bash", "-c", text, str(script), *args], cwd=script.parent, env=env,
                             capture_output=True, text=True, check=False)
        note, until = home / "started", time.monotonic() + START_WAIT_S
        while expected and time.monotonic() < until:
            if note.exists() and len(note.read_text().split()) >= expected:
                break
            time.sleep(0.05)
        starts = len(note.read_text().split()) if note.exists() else 0
    return Outcome(ran.returncode, ran.stdout + ran.stderr, starts)


def run_build(text: str, image: Path, starts: int, *flags: str) -> Outcome:
    """build.sh ax7101 with the launch's image named after `--`, which argparse takes last."""
    return launch(BUILD, text, ["ax7101", *flags, "--", "--ctrl-firmware", str(image)], starts)


def run_sweep(text: str, image: Path, starts: int) -> Outcome:
    """sweep.sh ax7101 with the image named at the end of its launch line."""
    if text.count(SWEEP_TAIL) != 1:
        raise RuntimeError("sweep.sh's launch line no longer ends as this self-test expects")
    return launch(SWEEP, text.replace(SWEEP_TAIL, f'{SWEEP_TAIL[:-1]} --ctrl-firmware {image}"'),
                  ["ax7101", "selftest"], starts)


def without_check(script: Path) -> str:
    """The launcher with its platform image check taken out."""
    text = script.read_text()
    if text.count(CHECK_CALLS[script]) != 1:
        raise RuntimeError(f"{script.name} does not call the platform image check exactly once")
    return text.replace(CHECK_CALLS[script], "")


def findings(present: Path, absent: Path) -> list[str]:
    """Every arm that did not end as it must, by name."""
    build, sweep = BUILD.read_text(), SWEEP.read_text()
    dry = run_build(build, absent, 0, "--dry-run")
    refused = {"build.sh, image absent": run_build(build, absent, 0),
               "sweep.sh, image absent": run_sweep(sweep, absent, 0)}
    started = {"build.sh, image present": (run_build(build, present, 1), 1),
               "sweep.sh, image present": (run_sweep(sweep, present, 3), 3),
               "build.sh, all-fabric": (launch(BUILD, build, ["ax7101"], 1, "all-fabric"), 1),
               "build.sh without its check": (run_build(without_check(BUILD), absent, 1), 1),
               "sweep.sh without its check": (run_sweep(without_check(SWEEP), absent, 3), 3)}
    bad = [f"{arm}: {got}" for arm, got in refused.items()
           if got.status != 2 or got.starts or str(absent) not in got.said or COMMAND not in got.said]
    bad += [f"{arm}: {got}" for arm, (got, want) in started.items() if got.status or got.starts != want]
    if dry.status or dry.starts or "a launch would be REFUSED" not in dry.said or COMMAND not in dry.said:
        bad.append(f"build.sh --dry-run, image absent: {dry}")
    return bad


def map_verdict(work: Path, with_image: str) -> str:
    """What platform_image.link says when the export with the platform image has the csr.csv rows `with_image`
    and the export before it had `register,a`: the image's name, or the refusal."""
    def export(out: Path, _shape: str = "", _elf: Path | None = None, rows: str = with_image) -> Path:
        """The harness's soc_export: a csr.csv with these rows under a banner of its own."""
        (out / "soc").mkdir(parents=True)
        (out / "soc/csr.csv").write_text(f"# made at {time.monotonic()}\n{rows}\n")
        return out / "soc"

    def flash_map(generated: Path, _shape: str) -> Path:
        """The harness's flash_map: it leaves the export made before the platform image."""
        export(generated.parent / "mapped", rows="register,a")
        return generated

    harness = types.ModuleType("build")
    harness.flash_map, harness.soc_export, harness.run = flash_map, export, lambda *_args, **_kwargs: None
    before, path = sys.modules.get("build"), list(sys.path)
    sys.modules["build"] = harness
    try:
        return platform_image.link(work, ROOT / "configs/endstation_ax7101_1x1_tdm8.yaml").name
    except RuntimeError as why:
        return str(why)
    finally:
        sys.path[:] = path
        del sys.modules["build"]
        if before is not None:
            sys.modules["build"] = before


def main() -> int:
    """0 when every arm ended as it must, else 2, a self-test's own status."""
    with tempfile.TemporaryDirectory() as scratch:
        present = Path(scratch) / "present.elf"
        present.write_bytes(b"\x7fELF")
        bad = findings(present, Path(scratch) / "absent.elf")
        for rows, want in (("register,a", "ctrl_app.elf"), ("register,b", "depends on the image")):
            got = map_verdict(Path(scratch) / rows, rows)
            if want not in got:
                bad.append(f"platform_image.link with {rows}: {got}")
    for line in bad:
        print(f"self-test FAILED: {line}", file=sys.stderr)
    if not bad:
        print("  [self-test] OK: a split launch without its platform image is refused before it starts")
    return 2 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
