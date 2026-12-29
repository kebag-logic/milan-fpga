# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The source-only check must notice a change to what the model imports: the MII stages and the MAC's PHY port."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import gen_mac_tx_model as model

#: The files beside milan_soc.py that the check reads
IMPORTED = ("milan_gmii_mii.py", "milan_phy_port.py")


def test_imported_phy_source() -> None:
    """Reverse nibble order while leaving the stored model untouched."""
    with TemporaryDirectory() as directory:
        soc = Path(directory) / "milan_soc.py"
        soc.write_bytes(model.SOC.read_bytes())
        phy = soc.with_name("milan_gmii_mii.py")
        soc.with_name("milan_phy_port.py").write_bytes(model.SOC.with_name("milan_phy_port.py").read_bytes())
        original = model.SOC.with_name(phy.name).read_text()
        low_first = "Mux(high, sink.data[4:8], sink.data[0:4])"
        assert original.count(low_first) == 1
        with patch.object(model, "SOC", soc), patch.object(model, "HAVE_LITEX", False):
            phy.write_text(original)
            assert model.check("gmii_mii") == 0
            phy.write_text(original.replace(low_first, "Mux(high, sink.data[0:4], sink.data[4:8])"))
            assert model.check("gmii_mii") == 1, "stale model accepted reversed nibble order"
            phy.write_text(original)
            product = soc.read_text()
            for old, new in (("_MAC_MODE_RST_CYC = 4096", "_MAC_MODE_RST_CYC = 65536"),
                             ("depth=_AXIS_CDC_DEPTH", "depth=2 * _AXIS_CDC_DEPTH")):
                assert old in product
                soc.write_text(product.replace(old, new))
                assert model.check("gmii_mii") == 1, f"stale model accepted {new}"
            soc.write_text(product)


def test_product_transmit_depths() -> None:
    """Change one of the product's transmit-chain depths while leaving every stored model untouched."""
    with TemporaryDirectory() as directory:
        soc = Path(directory) / "milan_soc.py"
        product = model.SOC.read_text()
        for name in IMPORTED:
            soc.with_name(name).write_bytes(model.SOC.with_name(name).read_bytes())
        with patch.object(model, "SOC", soc), patch.object(model, "HAVE_LITEX", False):
            soc.write_text(product)
            assert all(model.check(shape) == 0 for shape in model.SHAPES)
            # a 64-beat store cannot hold a 1,518-byte frame; a deeper crossing buffers more than the model
            for old, new in (("_MAC_TX_SF_PAYLOAD_DEPTH = 512", "_MAC_TX_SF_PAYLOAD_DEPTH = 64"),
                             ("_MAC_TX_SF_PARAM_DEPTH = 8", "_MAC_TX_SF_PARAM_DEPTH = 4"),
                             ("_MAC_CORE_TX_CDC_DEPTH = 32", "_MAC_CORE_TX_CDC_DEPTH = 64"),
                             ("_FIFO_FRAMING_BITS = 2", "_FIFO_FRAMING_BITS = 3")):
                assert product.count(old + "\n") == 1, old
                soc.write_text(product.replace(old + "\n", new + "\n"))
                for shape in model.SHAPES:
                    assert model.check(shape) == 1, f"stale {shape} model accepted {new}"


def test_imported_phy_port() -> None:
    """Take out the line that makes the FCS checker compare, while leaving every stored model untouched."""
    with TemporaryDirectory() as directory:
        soc = Path(directory) / "milan_soc.py"
        for name in (soc.name, *IMPORTED):
            soc.with_name(name).write_bytes(model.SOC.with_name(name).read_bytes())
        port = soc.with_name("milan_phy_port.py")
        original = port.read_text()
        marker = "source.last_be.eq(source.last),"
        assert original.count(marker) == 1
        with patch.object(model, "SOC", soc), patch.object(model, "HAVE_LITEX", False):
            port.write_text(original.replace(marker, ""))
            for shape in model.SHAPES:
                assert model.check(shape) == 1, f"stale {shape} model accepted a PHY port without its last octet"


if __name__ == "__main__":
    test_imported_phy_source()
    test_imported_phy_port()
    test_product_transmit_depths()
