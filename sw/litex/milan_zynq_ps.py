# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The processing system of a Zynq-7000, the ARM's side of the chip, as the fabric sees it.

A chip has one, so a design has one `PS7` cell for everything it takes from it:
FCLK0, the master port to the control host interface window, and the window's
interrupt (docs/design/ZYNQ_ARM_HOST.md). What a design does not ask for stays
unconnected.
"""

from migen import Cat, ClockSignal, Constant, Instance, Signal

from litex.gen import LiteXModule
from litex.soc.interconnect import axi

#: Each channel of the general purpose port: its fields as LiteX names them, and whether the ARM drives them.
_CHANNELS = {
    "aw": (("addr", "burst", "cache", "id", "len", "lock", "prot", "qos"), True),
    "ar": (("addr", "burst", "cache", "id", "len", "lock", "prot", "qos"), True),
    "w": (("data", "id", "last", "strb"), True),
    "b": (("id", "resp"), False),
    "r": (("data", "id", "last", "resp"), False),
}
#: The fabric's interrupt inputs of the interrupt controller. The first is interrupt 61.
_FABRIC_INTERRUPTS = 20


class ProcessingSystem(LiteXModule):
    """The one `PS7` of a design. `fclk0_pin`, its clock FCLK0, runs once the ARM's software has set it up."""

    def __init__(self) -> None:
        self.fclk0_pin = Signal()
        fclk = Signal(4)
        self.comb += self.fclk0_pin.eq(fclk[0])
        # The chip's manual (UG585, 2.7.1) wants the clocks' trigger inputs, which it does not support, at ground.
        self._pins = dict(o_FCLKCLK=fclk, i_FCLKCLKTRIGN=Constant(0, len(fclk)))

    def add_window(self, bus: axi.AXIInterface, irq: Signal) -> None:
        """Connect the window: `bus`, an AXI3 slave in `sys`, to general purpose port 1, and `irq` to IRQF2P[0].

        The port's addresses 0x8000_0000 to 0xBFFF_FFFF all reach `bus`.
        """
        self._pins.update(i_MAXIGP1ACLK=ClockSignal("sys"),
                          i_IRQF2P=Cat(irq, Constant(0, _FABRIC_INTERRUPTS - 1)))
        for channel, (fields, from_arm) in _CHANNELS.items():
            ch = getattr(bus, channel)
            out, back = ("o", "i") if from_arm else ("i", "o")
            port = f"MAXIGP1{channel.upper()}"
            self._pins.update({f"{out}_{port}VALID": ch.valid, f"{back}_{port}READY": ch.ready})
            self._pins.update({f"{out}_{port}{name.upper()}": getattr(ch, name) for name in fields})
            if channel in ("aw", "ar"):   # two bits on the port, 1, 2 or 4 bytes
                size = Signal(2)
                self.comb += ch.size.eq(size)
                self._pins[f"o_{port}SIZE"] = size

    def do_finalize(self) -> None:
        """Place the cell with every pin that was asked for."""
        self.specials += Instance("PS7", **self._pins)
