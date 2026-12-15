# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The source-only check must notice a change to the imported MII stages."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import gen_mac_tx_model as model


def test_imported_phy_source() -> None:
    """Reverse nibble order while leaving the stored model untouched."""
    with TemporaryDirectory() as directory:
        soc = Path(directory) / "milan_soc.py"
        soc.write_bytes(model.SOC.read_bytes())
        phy = soc.with_name("milan_gmii_mii.py")
        original = model.SOC.with_name(phy.name).read_text()
        low_first = "Mux(high, sink.data[4:8], sink.data[0:4])"
        assert original.count(low_first) == 1
        with patch.object(model, "SOC", soc), patch.object(model, "HAVE_LITEX", False):
            phy.write_text(original)
            assert model.check("gmii_mii") == 0
            phy.write_text(original.replace(low_first, "Mux(high, sink.data[0:4], sink.data[4:8])"))
            assert model.check("gmii_mii") == 1, "stale model accepted reversed nibble order"


if __name__ == "__main__":
    test_imported_phy_source()
