#!/usr/bin/env python3
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Summarise the #116 sweep receipts written by sweep_probe.py.

For each RTL (base, head) and each mode, list the cut lengths whose cut copy
left the Announce context reserved (busy_after=1) or after which the better
master was not adopted by the first whole Announce (adopt1=0), and the
lengths whose zero-gap whole Announce needed a second one (adopt2 != -1).
A line that is not a SWEEP record, or an ERROR record, is reported.

Usage: sweep_summary.py BASE_TXT HEAD_TXT
"""
import sys


def summarise(label: str, path: str) -> None:
    held, unadopted, second, bad, evd = {}, {}, {}, [], {}
    for line in open(path, encoding="ascii"):
        f = line.split()
        if len(f) < 3 or f[0] != "SWEEP" or "ERROR" in f:
            bad.append(line.strip())
            continue
        mode, n = f[1], int(f[2])
        kv = dict(x.split("=") for x in f[3:])
        if kv["busy_after"] == "1":
            held.setdefault(mode, []).append(n)
        if kv["adopt1"] == "0" and mode != "zg":
            unadopted.setdefault(mode, []).append(n)
        if mode == "zg" and kv["adopt1"] == "0":
            second.setdefault(mode, []).append((n, kv["adopt2"]))
        if kv["evdrop"] != "0":
            evd.setdefault(mode, []).append((n, kv["evdrop"]))
    print(f"== {label} ({path})")
    for mode in ("gap", "zg", "after"):
        print(f"  {mode}: context held after the cut at {held.get(mode, [])}")
        if mode != "zg":
            print(f"  {mode}: better master not adopted at "
                  f"{unadopted.get(mode, [])}")
        else:
            print(f"  zg: zero-gap whole refused at (len, then adopted?) "
                  f"{second.get('zg', [])}")
        print(f"  {mode}: engine drops (len, count) {evd.get(mode, [])}")
    print(f"  malformed or error records: {bad}")


if __name__ == "__main__":
    summarise("base RTL a96d11ea, head harness", sys.argv[1])
    summarise("head RTL e5684935", sys.argv[2])
