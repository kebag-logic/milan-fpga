# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The builder's files in the tree are never seen half written (#1265).

Other gates read configs/generated while a gate that calls the builder runs beside them. A file that is opened for
writing is empty until its text arrives. So the builder writes a new file and gives it the old one's name.
"""
from collections.abc import Callable
from pathlib import Path
import re
import tempfile
from unittest.mock import patch

import endstation_builder as eb

OLD, NEW = "the old text\n", "the new text, and longer\n"


def seen_by_a_reader(write: Callable[[Path, str], None]) -> list[str]:
    """What a reader that opened the file before a write reads after it, then the file's text and the folder's names."""
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "gen" / "shape.svh"
        path.parent.mkdir()
        path.write_text(OLD)
        with path.open() as reader:
            write(path, NEW)
            return [reader.read(), path.read_text(), *(p.name for p in path.parent.iterdir())]


def failed_write(path: Path, text: str) -> None:
    """write_whole on a disk that is full before the new file has its name."""
    with patch.object(eb.os, "replace", side_effect=OSError("no space")):
        try:
            eb.write_whole(path, text)
        except OSError:
            return
    raise AssertionError("a failed write was not reported")


def written_in_place(source: str) -> list[str]:
    """The builder's calls that write a file of the tree without write_whole: every write_text but its own."""
    return [call for call in re.findall(r"(\w+)\.write_text\(", source) if call != "new"]


def test_tree_files_are_written_whole() -> None:
    """A reader keeps the whole old text, a failed write leaves the old file alone, and no other write is left."""
    assert seen_by_a_reader(eb.write_whole) == [OLD, NEW, "shape.svh"]
    assert seen_by_a_reader(failed_write) == [OLD, OLD, "shape.svh"]
    in_place = seen_by_a_reader(lambda path, text: path.write_text(text))
    assert in_place[0] != OLD, "the control: a write in place must change what the reader sees"
    source = Path(eb.__file__).read_text()
    assert written_in_place(source) == [], written_in_place(source)
    planted = source.replace("write_whole(p_cfg_adp, art.adp_svh)", "p_cfg_adp.write_text(art.adp_svh)")
    assert written_in_place(planted) == ["p_cfg_adp"], "the control: a write in place must be found"
    print("  whole writes: a reader keeps the old text, a failed write leaves it, 2 controls refused")


if __name__ == "__main__":
    test_tree_files_are_written_whole()
