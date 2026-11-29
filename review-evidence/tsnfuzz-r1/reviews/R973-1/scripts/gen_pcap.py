#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Reviewer probe: write small synthetic captures for import_pcap.py.

Usage: gen_pcap.py OUT_DIR
Writes, with locally administered addresses only:
  le-usec.pcap  little-endian microsecond pcap: a VLAN-tagged ADP frame,
                an untagged MAAP frame and a non-AVTP frame;
  be-nsec.pcap  big-endian nanosecond pcap with the same three frames;
  short.pcap    a 10-octet file (shorter than a pcap global header);
  ng.pcap       a file starting with the pcapng block magic.
"""
import struct
import sys
from pathlib import Path

SRC = bytes.fromhex("0200000000aa")
ADP_DST = bytes.fromhex("91e0f0010000")
MAAP_DST = bytes.fromhex("91e0f000ff00")


def adp_frame():
    pdu = bytes([0xFA, 0x00 | 0x00]) + struct.pack(">H", (10 << 11) | 56) + bytes(64)
    return ADP_DST + SRC + struct.pack(">HH", 0x8100, 2) + struct.pack(">H", 0x22F0) + pdu


def maap_frame():
    body = bytes([0xFE, 0x01]) + struct.pack(">H", (1 << 11) | 16) + bytes(16)
    frame = MAAP_DST + SRC + struct.pack(">H", 0x22F0) + body
    return frame + bytes(60 - len(frame))


def other_frame():
    return ADP_DST + SRC + struct.pack(">H", 0x0800) + bytes(46)


def pcap(order, magic):
    frames = [adp_frame(), maap_frame(), other_frame()]
    out = struct.pack(order + "IHHiIII", magic, 2, 4, 0, 0, 65535, 1)
    for frame in frames:
        out += struct.pack(order + "IIII", 0, 0, len(frame), len(frame)) + frame
    return out


def main():
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    (out / "le-usec.pcap").write_bytes(pcap("<", 0xA1B2C3D4))
    (out / "be-nsec.pcap").write_bytes(pcap(">", 0xA1B23C4D))
    (out / "short.pcap").write_bytes(bytes.fromhex("d4c3b2a1") + bytes(6))
    (out / "ng.pcap").write_bytes(bytes.fromhex("0a0d0d0a") + bytes(28))
    return 0


if __name__ == "__main__":
    sys.exit(main())
