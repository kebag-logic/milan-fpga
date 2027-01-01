# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The end-station builder's output for a test that exports an image for the Zynq-7020 test board."""

import contextlib
import shutil
import sys
from collections.abc import Iterator
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "sw/builder"))
import endstation_builder as eb  # noqa: E402  pylint: disable=wrong-import-position

#: Any configuration with one stream each way will do. It names another board, whose pins, processor and memory these
#: images do not take (milan_zynq_config.py).
CONFIG = ROOT / "configs/endstation_ax7101_1x1_tdm8.yaml"


@contextlib.contextmanager
def entity_files(work: Path) -> Iterator[Path]:
    """The builder's output directory for CONFIG in the split placement, removed at the end.

    An image finds the builder's files only in the checkout, by the configuration's name. So each run has a copy of
    the configuration with a name of its own, from the name of its scratch folder `work`.
    """
    config = work / f"{CONFIG.stem}_{work.name}.yaml"
    entity = ROOT / "sw/builder/out" / config.stem
    shutil.copy(CONFIG, config)
    try:
        with contextlib.redirect_stdout(None):
            eb.build(str(config), placement="split")
        yield entity
    finally:
        shutil.rmtree(entity, ignore_errors=True)
