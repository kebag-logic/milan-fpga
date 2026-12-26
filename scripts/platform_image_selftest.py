#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""platform_image_selftest.py - a split launch without its own platform image is refused in sight (#1178).

Runs sw/litex/build.sh and sw/litex/sweep.sh in a scratch copy of the tree, up to the point where they start
milan_soc.py in the background. The scratch HOME holds stand-ins that note the start and end it, and no work
directory: no LiteX, no Vivado, and nothing in the checkout is read as an image or written. The launchers read
the one relative path the builder and the sweep fragment give them. There, no image, or one whose record is not
this config's and commit's, must stop them with status 2, the reason and a command that works from where they
were called, and nothing started. The right image, or a placement that needs none, must start. Each launcher
with its check taken out must start without the image, or the arm proves nothing. The record's own cases and
the rule on the register map are held on platform_image.py itself.
check_deploy_shape.py --self-test runs this; `python3 scripts/platform_image_selftest.py` runs it alone.
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import shlex
import shutil
import site
import subprocess
import sys
import tempfile
import time
import types
from pathlib import Path
from typing import Any, NamedTuple

ROOT = Path(__file__).resolve().parent.parent
#: What the launchers read of the tree and may write to, so it is copied; the rest is linked.
COPIED = ("configs", "hdl", "scripts", "sw")
CONFIG = "configs/endstation_ax7101_1x1_tdm8.yaml"
CHECK_CALLS = {"build.sh": "    check_platform_images\n",
               "sweep.sh": '  python3 "$R/sw/litex/platform_image.py" check $BASE || exit 2'
                           "  # shellcheck disable=SC2086\n"}
#: The start of an RV32 ELF file: class, byte order and machine are what the check reads of an image named by hand.
RV32_ELF = b"\x7fELF\x01\x01\x01" + bytes(9) + b"\x02\x00\xf3\x00"
START_WAIT_S = 20.0
SETTINGS = "2026.1/Vivado/settings64.sh"
PYTHON3 = "litex-milan/venv/bin/python3"
LOG = "litex-milan/work/build_ax7101_selftest.launch.log"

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


def scratch_tree(tree: Path) -> None:
    """A copy of the tree the launchers can run in: the tracked files of COPIED, and links to all else."""
    named = subprocess.run(["git", "ls-files", "-z", *COPIED], cwd=ROOT, capture_output=True, text=True, check=True)
    for name in filter(None, named.stdout.split("\0")):
        (tree / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name, tree / name, follow_symlinks=False)
    for entry in ROOT.iterdir():
        if entry.name not in COPIED:
            (tree / entry.name).symlink_to(entry)


def image_tool(tree: Path) -> Any:
    """platform_image.py of the scratch tree, as a module."""
    spec = importlib.util.spec_from_file_location("scratch_platform_image", tree / "sw/litex/platform_image.py")
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    return tool


def scratch_home(home: Path, work: bool) -> None:
    """The stand-ins both launchers reach through HOME; sweep.sh alone needs the work directory."""
    tools = home / "litex-milan/venv/bin"
    tools.mkdir(parents=True)
    if work:
        (home / "litex-milan/work/build_ax7101_asl_selftest").mkdir(parents=True)
    for vivado in ("Xilinx", "Xilinx2"):
        (home / vivado / SETTINGS).parent.mkdir(parents=True)
        (home / vivado / SETTINGS).write_text("")
    for name, text in (("python3", PYTHON.format(home=home, python=sys.executable)), ("sleep", "#!/bin/bash\n")):
        (tools / name).write_text(text)
        (tools / name).chmod(0o755)


class Launchers:
    """The two launchers of one scratch tree."""

    def __init__(self, scratch: Path) -> None:
        self.tree, self.homes = scratch / "tree", scratch / "homes"
        scratch_tree(self.tree)
        self.kept = True

    def run(self, script: str, args: list[str], expected: int, **how: str) -> Outcome:
        """`script` with `args`; waits for `expected` background starts. `how` may name the `text` to run in
        place of the script's, the `placement`, a file of HOME to take `away` and one to block with a directory."""
        path = self.tree / "sw/litex" / script
        home = self.homes / str(time.monotonic_ns())
        scratch_home(home, work=script == "sweep.sh")
        if "away" in how:
            (home / how["away"]).unlink()
        if "blocked" in how:
            (home / how["blocked"]).mkdir(parents=True)
        env = {k: v for k, v in os.environ.items() if k not in ("BUILD_CFG", "BUILD_PLACEMENT", "SWEEP_CFG")}
        env.update(HOME=str(home), PYTHONUSERBASE=site.getuserbase(), TAG="selftest",
                   PATH=f"{home}/litex-milan/venv/bin:{env['PATH']}")
        if "placement" in how:
            env["BUILD_PLACEMENT"] = how["placement"]
        ran = subprocess.run(["bash", "-c", how.get("text", path.read_text()), str(path), *args], cwd=path.parent,
                             env=env, capture_output=True, text=True, check=False)
        note, until = home / "started", time.monotonic() + START_WAIT_S
        while expected and time.monotonic() < until:
            if note.exists() and len(note.read_text().split()) >= expected:
                break
            time.sleep(0.05)
        starts = len(note.read_text().split()) if note.exists() else 0
        if script == "sweep.sh":
            self.kept = (home / "litex-milan/work/build_ax7101_asl_selftest").is_dir()
        return Outcome(ran.returncode, ran.stdout + ran.stderr, starts)

    def build(self, expected: int, *args: str, **how: str) -> Outcome:
        """build.sh ax7101."""
        return self.run("build.sh", ["ax7101", *args], expected, **how)

    def sweep(self, expected: int, **how: str) -> Outcome:
        """sweep.sh ax7101."""
        return self.run("sweep.sh", ["ax7101", "selftest"], expected, **how)

    def with_board_file(self) -> bool:
        """Whether build.sh runs with the board file's example, only the AX7101's line filled in, as the guide says."""
        text = (self.tree / "sw/litex/boards.local.sh.example").read_text()
        filled = text.replace("# AX_FTDI=<ax-ftdi-serial>", "AX_FTDI=DEMO")
        board_file = self.tree / "sw/litex/boards.local.sh"
        board_file.write_text(filled)
        got = self.build(0, "--dry-run")
        board_file.unlink()
        return filled != text and got.status == 0 and "DRY [ax7101]" in got.said

    def without_check(self, script: str) -> str:
        """The launcher's text with its platform image check taken out."""
        text = (self.tree / "sw/litex" / script).read_text()
        if text.count(CHECK_CALLS[script]) != 1:
            raise RuntimeError(f"{script} does not call the platform image check exactly once")
        return text.replace(CHECK_CALLS[script], "")

    def advice_works(self, said: str) -> bool:
        """Whether the command in a refusal, read where the launcher was called, names this tree's tool and config."""
        words = shlex.split(said.partition("Build it first: ")[2].partition("\n")[0])
        here = self.tree / "sw/litex"
        return (len(words) == 4 and Path(words[0]).is_absolute() and words[2] == "build"
                and (here / words[1]).resolve() == (here / "platform_image.py").resolve()
                and (here / words[3]).resolve() == (self.tree / CONFIG).resolve())


def refused(got: Outcome, words: str) -> bool:
    """A launch that ended with status 2 and these words, and started nothing."""
    return got.status == 2 and got.starts == 0 and words in got.said and "LAUNCHED" not in got.said


def absent_arms(run: Launchers) -> dict[str, bool]:
    """Both launchers with no image at the path their own arguments name."""
    build, sweep = run.build(0), run.sweep(0)
    kept, dry = run.kept, run.build(0, "--dry-run")
    return {"build.sh, no image": refused(build, "is not there") and run.advice_works(build.said),
            "sweep.sh, no image": refused(sweep, "is not there") and run.advice_works(sweep.said) and kept,
            "build.sh --dry-run, no image": (dry.status, dry.starts) == (0, 0) and run.advice_works(dry.said)
            and "a launch would be REFUSED" in dry.said,
            "build.sh, all-fabric": run.build(1, placement="all-fabric")[::2] == (0, 1),
            "build.sh without its check": run.build(1, text=run.without_check("build.sh"))[::2] == (0, 1),
            "sweep.sh without its check": run.sweep(3, text=run.without_check("sweep.sh"))[::2] == (0, 3)}


def present_arms(run: Launchers, scratch: Path) -> dict[str, bool]:
    """Both launchers with the right image there, then what else build.sh must see before it detaches."""
    by_hand, other = scratch / "by-hand.elf", scratch / "other.elf"
    by_hand.write_bytes(RV32_ELF)
    other.write_bytes(b"\x7fELF")
    flag, entity, board2 = "--ctrl-firmware", "--entity-gen-dir", run.tree / "configs/generated/board2"
    settings = f"Xilinx2/{SETTINGS}"
    return {"build.sh, right image": run.build(1)[::2] == (0, 1),
            "sweep.sh, right image": run.sweep(3)[::2] == (0, 3),
            "build.sh, no Vivado settings": refused(run.build(0, away=settings), settings),
            "build.sh, settings are a directory": refused(run.build(0, away=settings, blocked=settings), settings),
            "build.sh, no LiteX environment": refused(run.build(0, away=PYTHON3), "no LiteX environment"),
            "build.sh, a log it cannot open": refused(run.build(0, blocked=LOG), "cannot write"),
            "build.sh, an image by hand": run.build(1, "--", flag, str(by_hand))[::2] == (0, 1),
            "build.sh, no RV32 ELF by hand": refused(run.build(0, "--", flag, str(other)), "not an RV32 ELF"),
            "build.sh, no file by hand": refused(run.build(0, "--", f"{flag}=missing.elf"), "not an RV32 ELF"),
            "build.sh, a short flag": refused(run.build(0, "--", "--ctrl-firm", str(by_hand)), "in full"),
            "build.sh, a short flag=": refused(run.build(0, "--", f"--ctrl-f={by_hand}"), "in full"),
            "build.sh, a second entity": refused(run.build(0, "--", entity, str(board2)), "BUILD_CFG="),
            "build.sh, a short entity flag": refused(run.build(0, "--", f"--en={board2}"), "BUILD_CFG="),
            "build.sh, the example of the board file": run.with_board_file()}


def stale_arms(tool: Any, config: Path) -> dict[str, bool]:
    """The check itself on an installed image, with one thing changed at a time."""
    image = tool.image_of(config)
    noted = image.with_suffix(".json")
    argv = ["--entity-gen-dir", f"x/{config.stem}", tool.FLAG, str(image.relative_to(tool.ROOT))]
    good = {path: path.read_bytes() for path in (image, noted, config)}

    def says(path: Path, content: bytes | None) -> str:
        """What the check says with `path` holding `content`, or gone."""
        path.unlink()
        if content is not None:
            path.write_bytes(content)
        try:
            tool.check(argv)
            return ""
        except tool.Refusal as why:
            return str(why)
        finally:
            path.write_bytes(good[path])

    def changed(key: str) -> bytes:
        """The record with another value at `key`."""
        return json.dumps({**json.loads(good[noted]), key: "another"}).encode()

    return {"check, nothing changed": says(noted, good[noted]) == "",
            "check, an empty image": "another image sha256" in says(image, b""),
            "check, no record": "has no record" in says(noted, None),
            "check, a broken record": "has no record" in says(noted, b"{"),
            "check, a changed config": "another config sha256" in says(config, good[config] + b"\n# changed\n"),
            "check, another config's image": "another config." in says(noted, changed("config")),
            "check, another placement": "another placement" in says(noted, changed("placement")),
            "check, another commit": "another commit" in says(noted, changed("commit"))}


def refuses_config(tool: Any, config: Path, words: str) -> bool:
    """Whether `build` refuses this config, with these words, before it links anything."""
    try:
        tool.build(config)
    except tool.Refusal as why:
        return words in str(why)
    return False


def link_says(tool: Any, work: Path, with_image: str) -> str:
    """What link() says when the export with the platform image has the csr.csv rows `with_image` and the
    export before it had `register,a`: the image's name, or the refusal."""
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
    before = sys.modules.get("build")
    sys.modules["build"] = harness
    try:
        return tool.link(work, tool.ROOT / CONFIG).name
    except tool.Refusal as why:
        return str(why)
    finally:
        del sys.modules["build"]
        if before is not None:
            sys.modules["build"] = before


def failure_says(tool: Any) -> str:
    """What the `build` command prints when the link fails after it wrote a log; its work directory goes."""
    def fails(work: Path, _config: Path) -> Path:
        """The link: a log, then the harness's own kind of error."""
        (work / "image.log").write_text("the reason\n")
        raise RuntimeError("the link failed")

    linked, tool.link, said = tool.link, fails, io.StringIO()
    try:
        with contextlib.redirect_stderr(said):
            status = tool.main(["build", str(tool.ROOT / CONFIG)])
    finally:
        tool.link = linked
    shutil.rmtree(said.getvalue().rpartition("logs: ")[2].strip(), ignore_errors=True)
    return said.getvalue() if status == 1 else ""


def installs_beside(tool: Any, elf: Path, config: Path) -> bool:
    """Whether an install over an image puts a new file in its place, and leaves nothing else there."""
    image = tool.image_of(config)
    with image.open("rb") as reader:
        tool.install(elf, config, tool.record(config))
        replaced = os.fstat(reader.fileno()).st_ino != image.stat().st_ino
    return replaced and {path.name for path in image.parent.glob(f"{image.stem}*")} == {"ctrl_app.elf", "ctrl_app.json"}


def tool_arms(tool: Any, scratch: Path) -> dict[str, bool]:
    """What `build` refuses, the register map's rule, and the log line a failure ends in."""
    copy = scratch / Path(CONFIG).name
    shutil.copy2(tool.ROOT / CONFIG, copy)
    (scratch / "logs").mkdir()
    (scratch / "logs/image.log").write_text("first\nthe reason\n\n")
    (scratch / "logs/a.log").write_text("an older log\n")
    (scratch / "logs/z.log").write_text("another older log\n")
    for older in ("a", "z"):
        os.utime(scratch / f"logs/{older}.log", (0, 0))
    arty = tool.ROOT / "configs/endstation_arty_current.yaml"
    return {"build, a config elsewhere": refuses_config(tool, copy, "not a config directly under"),
            "build, an all-fabric config": refuses_config(tool, arty, "does not state `placement: split`"),
            "link, the same map": link_says(tool, scratch / "same", "register,a") == "ctrl_app.elf",
            "link, another map": "depends on the image" in link_says(tool, scratch / "other", "register,b"),
            "a failure ends in its last log line": failure_says(tool).split("\n")[1:2] == ["the reason"],
            "the newest log's last line": tool.last_words(scratch / "logs") == "the reason"}


def main() -> int:
    """0 when every arm ended as it must, else 2, a self-test's own status."""
    path = list(sys.path)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as name:
        scratch = Path(name).resolve()
        run = Launchers(scratch)
        tool, config = image_tool(run.tree), run.tree / CONFIG
        arms = absent_arms(run)
        elf = scratch / "ctrl_app.elf"
        elf.write_bytes(RV32_ELF)
        tool.install(elf, config, tool.record(config))
        arms["install, over an image"] = installs_beside(tool, elf, config)
        arms |= present_arms(run, scratch) | stale_arms(tool, config) | tool_arms(tool, scratch)
    sys.path[:] = path
    bad = [arm for arm, ended_well in arms.items() if not ended_well]
    for arm in bad:
        print(f"self-test FAILED: {arm}", file=sys.stderr)
    if not bad:
        print(f"  [self-test] OK: a split launch without its own platform image is refused ({len(arms)} arms)")
    return 2 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
