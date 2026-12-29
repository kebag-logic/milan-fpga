# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The one way a PHY that gives one octet a clock is joined to LiteEth's MAC core.

LiteEth's FCS checker compares only on an octet whose `last_be` is set. Its
byte-wide receivers set `last` alone, and the core derives `last_be` from it
only behind the checker. Joined directly, a frame with a wrong FCS has no error
mark, and `crc_errors` never counts. `BytePHYPort` sets `last_be` in front of
the checker, for every receiver: GMII, MII, the switched GMII/MII and RGMII.
What else the core asks a PHY for goes through unchanged (OPTIONS).

The MII receivers can end a frame on an octet that they made up from one
nibble (#1298). The checker then judges that octet too.

Tested by test_milan_phy_port.py, from the receive pins to the core's output.
"""

from typing import Any

from litex.gen import LiteXModule
from litex.soc.interconnect import stream

from liteeth.common import eth_phy_description

#: What the core takes from a PHY only if the PHY has it. The core does not tell when one is missing
OPTIONS = ("integrated_ifg_inserter", "tx_gap_cycles", "with_padding", "with_preamble_crc")


class BytePHYPort(LiteXModule):
    """The byte-wide `phy` as LiteEth's MAC core takes it, with the last octet of a received frame in `last_be`."""

    dw = 8

    def __init__(self, phy: Any) -> None:
        if phy.dw != self.dw:
            raise ValueError(f"the PHY gives {phy.dw} bits a clock, not {self.dw}")
        self.sink = phy.sink
        # An endpoint of its own: the receiver drives its whole `source`, so nothing can be added to that one
        self.source = source = stream.Endpoint(eth_phy_description(self.dw))
        self.comb += [
            phy.source.connect(source, omit={"last_be"}),
            source.last_be.eq(source.last),
        ]
        for option in OPTIONS:
            if hasattr(phy, option):
                setattr(self, option, getattr(phy, option))
