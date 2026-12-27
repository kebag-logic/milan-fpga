#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Plant ONE defect into a copy of hdl/milan/KL_nvm_backend.sv for a negative control.

The Makefile builds each mutated copy with the same harness and requires the
run to FAIL. A mutation is planted by matching the shipping text exactly, so a
refactor that moves the line the control depends on stops the build loudly
("pattern hit 0 times") instead of letting the control pass against code it
no longer touches.

  alias       the output channel-map group reads the INPUT table (round 3's
              one-table-for-both-directions defect)
  stride      the output map group's base advances by a NOMINAL per-port
              stride instead of the sum of the actual input record lengths
  stale_mask  round 3's keep-the-latch stale machine: cleared only by reset,
              the published bit masked by (backed and not dirty)
  blind_read  a READ serves image bytes before the firmware validated the
              image, instead of answering blank flash
  wstarve_off   a WRITE whose initiator stopped feeding it is never ended,
                so it holds the device face until reset (the starve bound's
                expiry removed)
  wstarve_owed  the starve bound also runs while the memory owes the backend
                a beat, and ends that wait with err
  wstarve_fin   a starved WRITE ends with done, closing its half record
  wstarve_discard    the bound never runs in S_WDISCARD, so a discarded
                     WRITE its initiator stopped feeding holds the face
  wstarve_noreload   the count reloads only when the pump leaves its two
                     waiting states, so a byte that keeps it in S_WDISCARD
                     does not restart the bound
  wstarve_late_byte  on the expiry's clock the expiry wins over a byte
                     offered with it (a byte still reloads the count): the
                     handshake transfers the byte and the write errs
                     without it
  owed_deadline   a REBOOT's hold stops waiting for a commit once the writer's
                  deadline is over
  owed_attest     it waits for the copy only, not for the flash writes that
                  follow the ATTEST

usage: mutate.py <name> <source.sv> <destination.sv>
"""
from __future__ import annotations

import sys
from pathlib import Path

#: the starve bound's running condition, which two controls edit
STARVING = "  assign starving_w       = ((state_r == S_WTAKE) || (state_r == S_WDISCARD)) && !dev_wvalid_i;\n"

MUTATIONS: dict[str, list[tuple[str, str]]] = {
    "alias": [
        ("      rec_base_w      = map_out_base_w + 18'(map_out_prefix_r[map_out_port_w]);\n"
         "      rec_len_w       = 12'(map_out_len_r[map_out_port_w]);\n",
         "      rec_base_w      = map_out_base_w + 18'(map_in_prefix_r[MAP_IN_IDX_W_C'(map_out_port_w)]);\n"
         "      rec_len_w       = 12'(map_in_len_r[MAP_IN_IDX_W_C'(map_out_port_w)]);\n"),
    ],
    "stride": [
        ("  assign map_out_base_w = 18'(BASE_MAP_IN_C)\n"
         "                        + 18'(map_in_prefix_r[MAP_IN_IDX_W_C'(N_SPORT_IN_P  - 1)])\n"
         "                        + 18'(map_in_len_r   [MAP_IN_IDX_W_C'(N_SPORT_IN_P  - 1)]);\n",
         "  assign map_out_base_w = 18'(BASE_MAP_IN_C) + 18'(N_SPORT_IN_P * (REC_HDR_C + 256));\n"),
    ],
    "stale_mask": [
        ("  assign stale_next_w = loss_w                              ? 1'b1\n"
         "                      : (backed_next_w & ~dirty_img_next_w) ? 1'b0\n"
         "                                                            : stale_r;\n",
         "  assign stale_next_w = loss_w ? 1'b1 : stale_r;\n"),
        # the recovery arm was the only reader of the composite next dirty,
        # so the mutant retires it too: this suite builds with -Wall and NO
        # -Wno-fatal, and a dangling signal would stop the build instead of
        # producing the red run the control exists to produce
        ("  logic backed_next_w, stale_next_w, dirty_img_next_w;\n",
         "  logic backed_next_w, stale_next_w;\n"),
        ("  assign dirty_img_next_w = dirty_live_next_w | dirty_cap_next_w;\n", ""),
        ("  assign nvm_stale_o   = stale_r;\n",
         "  assign nvm_stale_o   = stale_r & ~(backed_r & ~dirty_img_w);\n"),
    ],
    "blind_read": [
        ("                OP_READ_C:  state_r <= img_readable_w ? S_RDFETCH : S_RDBLANK;\n",
         "                OP_READ_C:  state_r <= (img_readable_w | ~img_readable_w) ? S_RDFETCH : S_RDBLANK;\n"),
    ],
    "wstarve_off": [
        ("          end else if (starve_expired_w) begin\n"
         "            state_r <= S_ERR;\n"
         "          end\n"
         "        end\n"
         "        S_WREQ: begin\n",
         "          end\n"
         "        end\n"
         "        S_WREQ: begin\n"),
    ],
    "wstarve_owed": [
        (STARVING,
         "  assign starving_w       = ((state_r == S_WTAKE) || (state_r == S_WDISCARD)\n"
         "                           || (state_r == S_WREQ) || (state_r == S_WDONE)) && !dev_wvalid_i;\n"),
        # the wait for the memory's answer ends on the expiry too
        ("          end\n"
         "        end\n"
         "        S_WDISCARD: begin\n",
         "          end else if (starve_expired_w) begin\n"
         "            state_r <= S_ERR;\n"
         "          end\n"
         "        end\n"
         "        S_WDISCARD: begin\n"),
    ],
    "wstarve_fin": [
        ("          end else if (starve_expired_w) begin\n"
         "            state_r <= S_ERR;\n"
         "          end\n"
         "        end\n"
         "        S_WREQ: begin\n",
         "          end else if (starve_expired_w) begin\n"
         "            state_r <= S_FIN;\n"
         "          end\n"
         "        end\n"
         "        S_WREQ: begin\n"),
    ],
    "wstarve_discard": [
        (STARVING, "  assign starving_w       = (state_r == S_WTAKE) && !dev_wvalid_i;\n"),
    ],
    "wstarve_noreload": [
        ("    if (!rst_n || !starving_w)                    starve_left_ms_r <= STARVE_W_C'(T_WSTARVE_MS_P);\n",
         "    if (!rst_n || ((state_r != S_WTAKE) && (state_r != S_WDISCARD)))\n"
         "      starve_left_ms_r <= STARVE_W_C'(T_WSTARVE_MS_P);\n"),
    ],
    "wstarve_late_byte": [
        ("  assign starve_expired_w = starving_w && ms_tick_w && (starve_left_ms_r == '0);\n",
         "  assign starve_expired_w = ((state_r == S_WTAKE) || (state_r == S_WDISCARD)) && ms_tick_w\n"
         "                          && (starve_left_ms_r == '0);\n"),
        ("          if (dev_wvalid_i) begin\n"
         "            data_byte_r <= dev_wdata_i;\n",
         "          if (dev_wvalid_i && !starve_expired_w) begin\n"
         "            data_byte_r <= dev_wdata_i;\n"),
        ("          if (dev_wvalid_i) begin\n"
         "            if (bytes_left_r <= 16'd1) state_r <= S_FIN;\n",
         "          if (dev_wvalid_i && !starve_expired_w) begin\n"
         "            if (bytes_left_r <= 16'd1) state_r <= S_FIN;\n"),
    ],
    "owed_deadline": [
        ("  assign nvm_owed_o    = cap_open_r;\n",
         "  assign nvm_owed_o    = cap_open_r & backed_r;\n"),
    ],
    "owed_attest": [
        ("  assign nvm_owed_o    = cap_open_r;\n",
         "  assign nvm_owed_o    = cap_open_r & ~cap_attested_r;\n"),
    ],
}


def main(argv: list[str]) -> int:
    """Write the mutated copy; a pattern that does not hit exactly once is a hard failure."""
    if len(argv) != 4 or argv[1] not in MUTATIONS:
        print(__doc__, file=sys.stderr)
        return 2
    name, source, destination = argv[1], Path(argv[2]), Path(argv[3])
    text = source.read_text(encoding="utf-8")
    for old, new in MUTATIONS[name]:
        hits = text.count(old)
        if hits != 1:
            print(f"mutate.py {name}: pattern hit {hits} times, expected exactly 1; "
                  f"the shipping text moved and this control must be re-anchored",
                  file=sys.stderr)
            return 1
        text = text.replace(old, new)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
