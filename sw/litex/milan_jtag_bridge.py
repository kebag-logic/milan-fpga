# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Read and write an AXI4-Lite register window over the FPGA's own JTAG port, with no processor in the image.

A bring-up tool: a host with a JTAG cable is the only master of `bus`.

The host shifts 40 bits through the USER1 register, least significant bit
first: `{write, index[6:0], data[31:0]}`. The answer to a scan belongs to the
scan before it, in the same layout: the state of the bridge just after that
scan. So a read is two scans. The write bit and the index travel with the
answer: when they are not those of the scan before, that scan was not taken,
or the clock of `sys` stands still and this is an old answer.

  index  write                                 read
  0      -                                     ID
  1      window address, and start a read      the address
  2      data, and start a write there         the last word read
  3      -                                     [0] busy, [2:1] last BRESP or RRESP, [31:16] accesses done
  4..    `controls`, one register each         the same register

The JTAG clock may run at up to 20 MHz; the timing constraints count on that
(`kl_jtag_bridge_constraints`). An access takes less than a microsecond and a
scan at least two, so the host need not wait. `busy` shows a window that never
answers.

The echo says that a scan arrived, not that its access was accepted: while
`busy` is 1 a further access is dropped. Before a host trusts the word read,
or writes, it checks register 1 for its address and register 3 for no `busy`,
no error, and one access more than before.

After a system reset no scan is accepted for four clocks of `sys`. The scan
register is not reset, and its last command would run again otherwise. Until a
scan is accepted the answer is index 0 with the word 0.
"""

from migen import Case, Cat, ClockDomain, If, Instance, Signal

from litex.gen import LiteXModule
from litex.soc.interconnect import axi

IDENTIFIER = 0x4D4A5442      # "MJTB"
SCAN_BITS = 40
FIRST_CONTROL = 4
#: Clocks of `sys` after a reset before a scan counts: the toggle passes three registers.
SETTLE = 4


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
        answered = Signal(8)               # the write bit and the index of the scan that `answer` belongs to
        self.specials += Instance("BSCANE2", p_JTAG_CHAIN=1, o_TCK=self.cd_jtag.clk, o_UPDATE=self.cd_jtag_update.clk,
                                  o_CAPTURE=capture, o_SHIFT=shift, o_SEL=selected, o_TDI=tdi, i_TDO=scan[0])
        self.sync.jtag += If(selected,
            If(capture, scan.eq(Cat(answer, answered))
            ).Elif(shift, scan.eq(Cat(scan[1:], tdi))))
        self.sync.jtag_update += If(selected, command.eq(scan), toggle.eq(~toggle))

        # `command` stands still from its toggle to the next scan's end, so only the toggle is synchronised. The
        # constraints bound both to one clock of `sys`, so `command` is there before `arrived` is.
        toggle_meta, toggle_sys = (Signal(reset_less=True, attr={"async_reg", "no_shreg_extract"}) for _ in range(2))
        toggle_before, arrived = Signal(), Signal()
        answer_due = Signal()
        settled = Signal(max=SETTLE + 1)
        self.sync += [
            toggle_meta.eq(toggle), toggle_sys.eq(toggle_meta), toggle_before.eq(toggle_sys),
            If(settled != SETTLE, settled.eq(settled + 1)),
            answer_due.eq(arrived),
        ]
        self.comb += arrived.eq((toggle_sys != toggle_before) & (settled == SETTLE))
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
        # Taken once, the clock after the scan arrived: it stands still while the next scan captures it.
        self.sync += If(answer_due, Case(index, values), answered.eq(command[32:]))
