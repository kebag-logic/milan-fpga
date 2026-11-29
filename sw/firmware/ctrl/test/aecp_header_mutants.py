# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""aecp_header_mutants.py - the AECP campaign's planted defects for the AECPDU header's decode (#891; IEEE
1722.1-2021 9.2.1.1.5 and 9.2.1.1.6): the AEM command_type kept as 14 bits, at the command's dispatch and at an
availability probe's reply. aecp_mutants.py plants each row; each named check must fail on its own words."""

AECP = 'aecp.c'
DISPATCH = '\tuint16_t cmd = (uint16_t)(wire_be16(p + 22) & 0x7fffu);\n'
PROBE = '\tif (wire_be16(p + 22) != 3u || wire_be64(p + 12) != a->cfg.entity_id) {\n'

ROWS = (
    # the decode before #891: 0x4000 dispatched as ACQUIRE_ENTITY and answered as 0x0000
    ('command-type-decoded-as-14-bits', AECP, DISPATCH, DISPATCH.replace('0x7fffu', '0x3fffu'),
     ('Core.ACommandTypeWithBit14SetIsAnsweredAsItself', 'a 15-bit command_type is echoed as received')),
    # the probe reply before #891: a 0x4003 response taken as CONTROLLER_AVAILABLE's
    ('probe-reply-command-type-as-14-bits', AECP, PROBE,
     PROBE.replace('wire_be16(p + 22) != 3u', '(wire_be16(p + 22) & 0xbfffu) != 3u'),
     ('Core.AProbeReplyIsCommandType3InFifteenBits', 'a response of command_type bits other than 3 answers no probe')),
)
