# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The product's control host interface glue in the test-only split SoC (#1097).

The soft-core SoC reaches its mailbox through milan_soc.add_ctrl_mailbox: CtrlMailbox instantiates
KL_chi_top (the Wishbone adapter, KL_mbx, the record mover and the CHI block), CtrlChiCsr carries the
window's CSR master, CtrlMailboxDma holds the mover's operands, and map_ctrl_chi maps one slave over the
whole window. The CPU harnesses' own hookup (split_soc.StimulusMailbox) is the discrete one: KL_mbx_wb, the
record mover and KL_mbx, each instantiated on its own. `glue='product'` (split_soc.add_devices) builds the
product's instead, so the boot and the budget scenarios run through the same glue the image ships with:

  - CtrlMailbox itself (ProductMailbox), whose only override is its datapath side (CtrlMailbox._split,
    which binds the split datapath's ctl ports): KL_mbx's frames, link levels and grandmaster on the
    testbench's pads, and its face block answered as StimulusMailbox answers it (slowest_ack,
    slowest_edit, DATAPATH_PADS);
  - its millisecond pulse on the ms_tick pad, CtrlMailbox's own (`ms_tick`);
  - the window mapped by milan_soc.map_ctrl_chi at the product's addresses (ctrl_chi_window), and the
    mailbox's event bank pinned where add_ctrl_mailbox pins it (n_locs - 2).

KL_mbx's host port is inside KL_chi_top, so the host-port pads stay 0 and a testbench that reads that
port reads KL_mbx's own (observers.host_lines).
"""
from __future__ import annotations

import split_soc
from migen import Constant, Signal

milan_soc = split_soc.milan_soc


class PadDatapath:
    """What CtrlMailbox reads of a datapath when its _split is overridden: no streams, the bus clock as the
    datapath's, and the CSR block's interrupt (`irq_csr`), driven by the testbench's SoC."""

    def __init__(self, irq_csr: Signal | Constant) -> None:
        self.num_streams = 0
        self.milan_cd = 'sys'
        self.irq_csr = irq_csr


class ProductMailbox(milan_soc.CtrlMailbox):
    """milan_soc.CtrlMailbox with its datapath side on the testbench's pads (split_soc.platform_for's mbx)."""

    def __init__(self, soc: object, pads: object, contract: object, dma: object, irq_csr: Signal | Constant) -> None:
        """`contract` is the mailbox's at the build's interface count (mailbox_model.with_interfaces)."""
        self.pads = pads
        super().__init__(soc, soc.sys_clk_freq, contract, dma, dp=PadDatapath(irq_csr))
        self.comb += pads.ms_tick.eq(self.ms_tick)

    def _split(self, contract: object, dp: object, pub: dict, face: dict, side: dict) -> None:
        """KL_mbx's datapath side on the pads, in place in face and side, as StimulusMailbox binds it."""
        pads, n_if = self.pads, contract.interfaces
        face['i_fw_ack_p_i'] = split_soc.StimulusMailbox.slowest_ack(self, face['o_fw_send_o'], n_if, contract)
        face.update(split_soc.StimulusMailbox.slowest_edit(self, face, n_if, contract))
        face.update({name: getattr(pads, pad) for name, pad in split_soc.DATAPATH_PADS.items()})
        side.update(i_link_up_i=pads.link_up, i_gm_change_p_i=pads.gm_change, i_gm_id_i=pads.gm_id,
                    i_gptp_domain_i=pads.domain,
                    i_rx_valid_i=pads.rx_valid, o_rx_ready_o=pads.rx_ready, i_rx_data_i=pads.rx_data,
                    i_rx_last_i=pads.rx_last, i_rx_if_i=pads.rx_if,
                    o_tx_valid_o=pads.tx_valid, i_tx_ready_i=pads.tx_ready, o_tx_data_o=pads.tx_data,
                    o_tx_last_o=pads.tx_last, o_tx_if_o=pads.tx_if, o_tx_ch_o=pads.tx_ch)


def add_mailbox(soc: object, platform: object, addresses: dict[str, int], contract: object, n_if: int,
                irq_csr: Signal | Constant) -> None:
    """The product's window where add_ctrl_mailbox puts it: its event bank (n_locs - 2), its record mover's
    bank (n_locs - 3), CtrlMailbox on the mbx pads, and map_ctrl_chi's slave and named regions. The image must
    address the mailbox where the product's window has it."""
    from mailbox_model import with_interfaces
    if addresses['mailbox'] != milan_soc.CTRL_MBX_BASE:
        raise RuntimeError(f"the product's window puts the mailbox at 0x{milan_soc.CTRL_MBX_BASE:08X}; the image "
                           f"addresses it at 0x{addresses['mailbox']:08X}")
    for path in milan_soc._CTRL_CHI_SOURCES:
        platform.add_source(str(split_soc.ROOT / path))
    soc.csr.add('ctrl_mbx', n=soc.csr.n_locs - 2)
    dma = milan_soc.add_ctrl_mailbox_dma(soc, split_soc.widths(contract, n_if)['addr'], soc.csr.n_locs - 3)
    soc.ctrl_mbx = ProductMailbox(soc, platform.request('mbx'), with_interfaces(contract, n_if), dma, irq_csr)
    milan_soc.map_ctrl_chi(soc, soc.ctrl_mbx.bus, contract)
