# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Read and write an AXI4-Lite register window over the FPGA's own JTAG port, with no processor in the image.

A bring-up tool: a host with a JTAG cable is the only master of `bus`.

The host shifts 40 bits through the USER1 register, least significant bit
first: `{write, index[6:0], data[31:0]}`. The answer to a scan belongs to the
scan before it, in the same layout. So a read is two scans, and the echoed
index says whether the first one arrived.

  index  write                                 read
  0      -                                     ID
  1      window address, and start a read      the address
  2      data, and start a write there         the last word read
  3      -                                     [0] busy, [2:1] last BRESP or RRESP, [31:16] accesses done
  4..    `controls`, one register each         the same register

An access takes less than a microsecond, a scan at least two (40 bits at
20 MHz), so the host need not wait. `busy` shows a window that never answers.
"""

from migen import Case, Cat, ClockDomain, If, Instance, Signal
from migen.genlib.cdc import MultiReg

from litex.gen import LiteXModule
from litex.soc.interconnect import axi

IDENTIFIER = 0x4D4A5442      # "MJTB"
SCAN_BITS = 40
FIRST_CONTROL = 4


class JTAGRegisterBridge(LiteXModule):
    """`bus` is the AXI4-Lite master, in `sys`. The host can also set each of `controls`."""

    def __init__(self, controls: list[Signal]) -> None:
        self.bus = axi.AXILiteInterface(data_width=32, address_width=32)

        # The scan register, on the JTAG clock.
        self.cd_jtag = ClockDomain(reset_less=True)
        self.cd_jtag_update = ClockDomain(reset_less=True)
        capture, shift, selected, tdi = Signal(), Signal(), Signal(), Signal()
        scan = Signal(SCAN_BITS)
        command = Signal(SCAN_BITS)
        toggle = Signal()
        answer = Signal(32)
        self.specials += Instance("BSCANE2", p_JTAG_CHAIN=1, o_TCK=self.cd_jtag.clk, o_UPDATE=self.cd_jtag_update.clk,
                                  o_CAPTURE=capture, o_SHIFT=shift, o_SEL=selected, o_TDI=tdi, i_TDO=scan[0])
        self.sync.jtag += If(selected,
            If(capture, scan.eq(Cat(answer, command[32:]))
            ).Elif(shift, scan.eq(Cat(scan[1:], tdi))))
        self.sync.jtag_update += If(selected, command.eq(scan), toggle.eq(~toggle))

        # `command` stands still from its toggle to the next scan's end, so only the toggle is synchronised.
        toggle_sys, toggle_before, arrived = Signal(), Signal(), Signal()
        self.specials += MultiReg(toggle, toggle_sys)
        self.sync += toggle_before.eq(toggle_sys)
        self.comb += arrived.eq(toggle_sys != toggle_before)
        index = command[32:39]
        write = Signal()
        self.comb += write.eq(arrived & command[39])

        bus = self.bus
        address = Signal(32)
        word = Signal(32)
        response = Signal(2)
        done = Signal(16)
        waiting_read, waiting_write = Signal(), Signal()
        busy = Signal()
        self.comb += [
            busy.eq(waiting_read | waiting_write),
            bus.aw.addr.eq(address), bus.ar.addr.eq(address), bus.w.strb.eq(0xF),
            bus.r.ready.eq(1), bus.b.ready.eq(1),
        ]
        self.sync += [
            If(bus.ar.ready, bus.ar.valid.eq(0)),
            If(bus.aw.ready, bus.aw.valid.eq(0)),
            If(bus.w.ready, bus.w.valid.eq(0)),
            If(bus.r.valid & waiting_read,
                waiting_read.eq(0), word.eq(bus.r.data), response.eq(bus.r.resp), done.eq(done + 1)),
            If(bus.b.valid & waiting_write,
                waiting_write.eq(0), response.eq(bus.b.resp), done.eq(done + 1)),
            If(write & ~busy,
                If(index == 1, address.eq(command[:32]), bus.ar.valid.eq(1), waiting_read.eq(1)),
                If(index == 2, bus.w.data.eq(command[:32]), bus.aw.valid.eq(1), bus.w.valid.eq(1),
                   waiting_write.eq(1))),
        ]
        values = {
            0: answer.eq(IDENTIFIER),
            1: answer.eq(address),
            2: answer.eq(word),
            3: answer.eq(Cat(busy, response, Signal(13), done)),
            "default": answer.eq(0xDEADBEEF),
        }
        for number, control in enumerate(controls, FIRST_CONTROL):
            self.sync += If(write & (index == number), control.eq(command[:len(control)]))
            values[number] = answer.eq(control)
        self.sync += Case(index, values)
