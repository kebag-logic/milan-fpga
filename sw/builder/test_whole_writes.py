# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The builder's files in the tree are never seen half written (#1265).

Other gates read configs/generated while a gate that calls the builder runs beside them. A file that is opened for
writing is empty until its text arrives. So the builder writes a new file and gives it the old one's name. No case
here is a race: a reader opens each file before the write, and the two writers wait for one another.
"""
from collections.abc import Callable
import os
from pathlib import Path
import tempfile
from threading import Event, Thread
from unittest.mock import patch

import endstation_builder as eb

OLD, NEW, OTHER = "the old text\n", "the new text, and longer\n", "the other writer's text\n"
#: The one configuration that owns the control register defaults, so that its build writes all four files of the tree.
CONFIG = "configs/endstation_arty_current.yaml"
TREE_FILES = {eb.ADP_SHAPE_REL, eb.CSR_DEFAULTS_REL, f"{eb.GEN_CONFIG_DIR}/sweep_opts_arty.sh",
              f"{eb.GEN_CONFIG_DIR}/endstation_arty_current/{eb.ADP_SHAPE_INCLUDE}"}
#: The two system calls as they are, which the cases below hold up.
REPLACE, FDOPEN = os.replace, os.fdopen


def in_place(path: Path, text: str) -> None:
    """The earlier way of writing, the control of the cases below."""
    path.write_text(text)


def one_name(prefix: str, **where: Path) -> tuple[int, str]:
    """mkstemp with one name for all calls, the control of the two writers."""
    name = f"{where['dir']}/{prefix}new"
    return os.open(name, os.O_RDWR | os.O_CREAT | os.O_TRUNC, 0o600), name


def names(folder: Path) -> list[str]:
    """The names in a folder."""
    return sorted(p.name for p in folder.iterdir())


def seen_beside_a_build(write: Callable[[Path, str], None]) -> set[str]:
    """The files of the tree whose old text a reader lost while the builder ran on CONFIG with this way of writing. The
    build reads the real tree and writes into a scratch one, which must end up with TREE_FILES and no other."""
    art = eb._derive_artifacts(str(eb.ROOT / CONFIG))
    with tempfile.TemporaryDirectory() as folder, tempfile.TemporaryDirectory() as out:
        tree = Path(folder)
        for file in TREE_FILES:
            (tree / file).parent.mkdir(parents=True, exist_ok=True)
            (tree / file).write_text(OLD)
        readers = {file: (tree / file).open() for file in TREE_FILES}
        with patch.multiple(eb, ROOT=tree, write_whole=write, _derive_artifacts=lambda *_: art):
            eb.build(CONFIG, outdir=out, write_rtl=True)
        lost = {file for file, reader in readers.items() if reader.read() != OLD}
        for reader in readers.values():
            reader.close()
        assert {str(p.relative_to(tree)) for p in tree.rglob("*") if p.is_file()} == TREE_FILES
        assert all((tree / file).read_text() != OLD for file in TREE_FILES), "a file of the tree was not written"
    return lost


def seen_between_two_writers(path: Path) -> list[str]:
    """The file's text at three moments: the first writer is about to rename when the second opens its new file; the
    first has renamed, and the second has written nothing yet; the second has renamed."""
    opened, go_on, seen = Event(), Event(), []
    second = Thread(target=eb.write_whole, args=(path, OTHER))

    def rename(new: Path, target: Path) -> None:
        """The first writer waits here until the second has opened its file. The folder shows no new name meanwhile."""
        if not second.ident:
            second.start()
            assert opened.wait(10)
            assert [n for n in names(path.parent) if n[0] != "."] == [path.name]
            seen.append(path.read_text())
        REPLACE(new, target)

    def hold(handle: int, mode: str) -> object:
        """The second writer waits here until the first is done."""
        if second.ident:
            opened.set()
            assert go_on.wait(10)
        return FDOPEN(handle, mode)
    with patch.object(eb.os, "replace", rename), patch.object(eb.os, "fdopen", hold):
        eb.write_whole(path, NEW)
        seen.append(path.read_text())
        go_on.set()
        second.join(10)
    return [*seen, path.read_text()]


def check_one_file(path: Path) -> None:
    """A write gives the mode of a tracked file. A failed one leaves the old file alone. A link is refused."""
    eb.write_whole(path, OLD)
    assert path.stat().st_mode & 0o777 == 0o644
    with patch.object(eb.os, "replace", side_effect=OSError("no space")):
        try:
            eb.write_whole(path, NEW)
            raise AssertionError("a failed write was not reported")
        except OSError:
            assert path.read_text() == OLD and names(path.parent) == [path.name]
    link = path.with_name("link.svh")
    link.symlink_to(path)
    try:
        eb.write_whole(link, NEW)
        raise AssertionError("a link was written")
    except eb.ConfigError:
        assert link.is_symlink() and path.read_text() == OLD
    link.unlink()


def test_tree_files_are_written_whole() -> None:
    """The builder's four files of the tree, one file by itself, and two writers of one file, each with its control."""
    assert seen_beside_a_build(eb.write_whole) == set()
    assert seen_beside_a_build(in_place) == TREE_FILES, "the control: a reader must lose a file written in place"
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "shape.svh"
        check_one_file(path)
        assert seen_between_two_writers(path) == [OLD, NEW, OTHER] and names(path.parent) == [path.name]
    with tempfile.TemporaryDirectory() as folder, patch.object(eb.tempfile, "mkstemp", one_name), \
            patch("threading.excepthook", lambda _: None):   # the second writer's rename fails
        (path := Path(folder) / "shape.svh").write_text(OLD)
        assert seen_between_two_writers(path)[1] == "", "the control: one name for both must show an empty file"
    print(f"  whole writes: {len(TREE_FILES)} files of the tree, a failed write, a link and two writers hold; "
          "2 controls refused")


if __name__ == "__main__":
    test_tree_files_are_written_whole()
