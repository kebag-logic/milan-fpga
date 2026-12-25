#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The seam failures of the dynmap campaign's other rows.

A row that guards another check can break seam checks on the way to its
own, because a seam case boots, edits and writes records like every other
case. dynmap_mutants.py holds such a row to exactly the seam checks listed
here, each as often as listed; its other failures stay under its own rule.
dynmap_seam_failures.py explains the seam rows' stricter rule.

This is data, not machinery. When a seam case's checks change, rerun the
rows that break them; the refusal prints the missing and the extra checks.
"""

#: each other row whose plant also breaks seam checks, and exactly those
#: seam checks: its other failures are its own rule's business
SEAM_COLLATERAL: dict[str, tuple[str, ...]] = {
    # row 1, 9 of its 175 failure(s)
    "an empty reset: the power-on image holds no mapping": (
        "[MAPREC] expiry at the last beat, one clock late: SPI 0: number_of_mappings",
        "[MAPREC] expiry at the last beat, one clock late: SPI 0: the mappings are the expected list",
        "[MAPREC] expiry at the last beat, one clock late: SPO 0: number_of_mappings",
        "[MAPREC] expiry at the last beat, one clock late: SPO 0: the mappings are the expected list",
        "[MAPREC] expiry at the last beat, one clock late: capture RAM keys 0..7 hold the output list",
        "[MAPREC] expiry at the last beat, one clock late: render RAM keys 2..9 hold the input list",
        "[MAPREC] reset inside the restore, a reset set's take-down requested: the walk reached that point "
        "(premise)",
        "[MAPREC] reset inside the restore, then a boot with no map restore: a controller's REMOVE is SUCCESS and "
        "empties its input key",
        "[MAPREC] reset inside the restore, then a boot with no map restore: the walk reached that point "
        "(premise)",
    ),
    # row 4, 144 of its 323 failure(s)
    "the boot writer never fills the crossbar RAMs": (
        "[MAPREC] a change on the give-up clock, an input change: that clock's edge leaves the input record "
        "dirty, and no other, and raises the alarm",
        "[MAPREC] a change on the give-up clock, an input change: the aimed try writes the input record four "
        "times, the last after the give-up",
        "[MAPREC] a change on the give-up clock, an input change: the change landed on the clock the input record "
        "was given up (premise)",
        "[MAPREC] a change on the give-up clock, an input change: the changed record holds its new list and no "
        "record is dirty",
        "[MAPREC] a change on the give-up clock, an input change: the third attempt's write held (premise)",
        "[MAPREC] a change on the give-up clock: that clock's edge leaves the output record dirty, and no other, "
        "and raises the alarm",
        "[MAPREC] a change on the give-up clock: the aimed try writes the input record three times, none after "
        "the give-up",
        "[MAPREC] a change on the give-up clock: the change landed on the clock the input record was given up "
        "(premise)",
        "[MAPREC] a change on the give-up clock: the changed record holds its new list and no record is dirty",
        "[MAPREC] a change on the give-up clock: the third attempt's write held (premise)",
        "[MAPREC] a change on the output record's give-up clock, an input change: that clock's edge leaves the "
        "input record dirty, and no other, and raises the alarm",
        "[MAPREC] a change on the output record's give-up clock, an input change: the aimed try writes the output "
        "record three times, none after the give-up",
        "[MAPREC] a change on the output record's give-up clock, an input change: the change landed on the clock "
        "the output record was given up (premise)",
        "[MAPREC] a change on the output record's give-up clock, an input change: the changed record holds its "
        "new list and no record is dirty",
        "[MAPREC] a change on the output record's give-up clock, an input change: the third attempt's write held "
        "(premise)",
        "[MAPREC] a change on the output record's give-up clock: that clock's edge leaves the output record "
        "dirty, and no other, and raises the alarm",
        "[MAPREC] a change on the output record's give-up clock: the aimed try writes the output record four "
        "times, the last after the give-up",
        "[MAPREC] a change on the output record's give-up clock: the change landed on the clock the output record "
        "was given up (premise)",
        "[MAPREC] a change on the output record's give-up clock: the changed record holds its new list and no "
        "record is dirty",
        "[MAPREC] a change on the output record's give-up clock: the third attempt's write held (premise)",
        "[MAPREC] edit at the output record's write completion, an input change: every output write held on its "
        "last byte (premise)",
        "[MAPREC] edit at the output record's write completion, an input change: every try writes the output "
        "record once, until no record is dirty",
        "[MAPREC] edit at the output record's write completion, an input change: that clock's edge leaves the "
        "input record dirty, and no other",
        "[MAPREC] edit at the output record's write completion, an input change: the change landed on the clock "
        "the output record's write completed (premise)",
        "[MAPREC] edit at the output record's write completion, an input change: the window ends on its lists "
        "after every try",
        "[MAPREC] edit at the output record's write completion: every output write held on its last byte "
        "(premise)",
        "[MAPREC] edit at the output record's write completion: every try writes the output record twice, for the "
        "REMOVE and the ADD",
        "[MAPREC] edit at the output record's write completion: that clock's edge leaves the output record dirty, "
        "and no other",
        "[MAPREC] edit at the output record's write completion: the change landed on the clock the output "
        "record's write completed (premise)",
        "[MAPREC] edit at write completion, an output change: every input write held on its last byte (premise)",
        "[MAPREC] edit at write completion, an output change: every try writes the input record once, until no "
        "record is dirty",
        "[MAPREC] edit at write completion, an output change: it landed on the clock the input record's write "
        "completed (premise)",
        "[MAPREC] edit at write completion, an output change: that clock's edge leaves the output record dirty, "
        "and no other",
        "[MAPREC] edit at write completion, an output change: the window ends on both new lists, the pend fallen, "
        "after every try",
        "[MAPREC] edit at write completion: an ADD's change landed on the clock its record's write completed "
        "(premise)",
        "[MAPREC] edit at write completion: every REMOVE's write held on its last byte (premise)",
        "[MAPREC] edit at write completion: every try writes the input record twice, for the REMOVE and the ADD",
        "[MAPREC] edit at write completion: that clock's edge leaves the input record dirty, and no other",
        "[MAPREC] expiry at the last beat, on the deadline clock: PP_STAT fail 0",
        "[MAPREC] expiry at the last beat, on the deadline clock: SPI 0: number_of_mappings",
        "[MAPREC] expiry at the last beat, on the deadline clock: SPI 0: the mappings are the expected list",
        "[MAPREC] expiry at the last beat, on the deadline clock: SPO 0: number_of_mappings",
        "[MAPREC] expiry at the last beat, on the deadline clock: SPO 0: the mappings are the expected list",
        "[MAPREC] expiry at the last beat, on the deadline clock: capture RAM keys 0..7 hold the output list",
        "[MAPREC] expiry at the last beat, on the deadline clock: render RAM keys 2..9 hold the input list",
        "[MAPREC] expiry at the last beat, one clock late: capture RAM keys 0..7 hold the output list",
        "[MAPREC] expiry at the last beat, one clock late: render RAM keys 2..9 hold the input list",
        "[MAPREC] expiry at the last beat, one clock late: the deadline clock's edge rolled the walk back, and "
        "the byte reached the engine on the next clock",
        "[MAPREC] expiry at the last beat: its first byte reached the engine on the clock its 20 ms wait expired "
        "(premise)",
        "[MAPREC] expiry at the last byte's accept, on the deadline clock: SPI 0: number_of_mappings",
        "[MAPREC] expiry at the last byte's accept, on the deadline clock: SPI 0: the mappings are the expected "
        "list",
        "[MAPREC] expiry at the last byte's accept, on the deadline clock: SPO 0: number_of_mappings",
        "[MAPREC] expiry at the last byte's accept, on the deadline clock: SPO 0: the mappings are the expected "
        "list",
        "[MAPREC] expiry at the last byte's accept, on the deadline clock: capture RAM keys 0..7 hold the output "
        "list",
        "[MAPREC] expiry at the last byte's accept, on the deadline clock: its edge took the last byte's accept "
        "as progress, to the wait on its done with no abort, the record still dirty and no alarm",
        "[MAPREC] expiry at the last byte's accept, on the deadline clock: render RAM keys 2..9 hold the input "
        "list",
        "[MAPREC] expiry at the last byte's accept, on the deadline clock: the last byte's accept is progress, so "
        "no abort, one write of the new list and no alarm",
        "[MAPREC] expiry at the last byte's accept, on the deadline clock: the wait never expired",
        "[MAPREC] expiry at the last byte's accept, one clock late: SPI 0: number_of_mappings",
        "[MAPREC] expiry at the last byte's accept, one clock late: SPI 0: the mappings are the expected list",
        "[MAPREC] expiry at the last byte's accept, one clock late: SPO 0: number_of_mappings",
        "[MAPREC] expiry at the last byte's accept, one clock late: SPO 0: the mappings are the expected list",
        "[MAPREC] expiry at the last byte's accept, one clock late: capture RAM keys 0..7 hold the output list",
        "[MAPREC] expiry at the last byte's accept, one clock late: each next attempt relatched 500 ms or more "
        "after the last failure, with no request or grant before it",
        "[MAPREC] expiry at the last byte's accept, one clock late: render RAM keys 2..9 hold the input list",
        "[MAPREC] expiry at the last byte's accept, one clock late: the abandoned write holds the device face: "
        "two more attempts, each a request never granted and ended by its expiry on the deadline clock of its own "
        "request",
        "[MAPREC] expiry at the last byte's accept, one clock late: the deadline clock's edge took the writer to "
        "its back-off with the abort, and its last byte was never taken",
        "[MAPREC] expiry at the last byte's accept, one clock late: the third failure gives the record up: the "
        "record dirty and no alarm to its edge, then the alarm, nothing dirty, no fourth attempt and one write in "
        "all",
        "[MAPREC] expiry at the last byte's accept, one clock late: the wait expired more than 1,000 ms after the "
        "last byte accepted, and within the millisecond after",
        "[MAPREC] expiry at the last byte's accept: the last byte's accept reached the engine on the clock its "
        "1,000 ms wait expired (premise)",
        "[MAPREC] expiry at the record's last byte, on the deadline clock: SPI 0: number_of_mappings",
        "[MAPREC] expiry at the record's last byte, on the deadline clock: SPI 0: the mappings are the expected "
        "list",
        "[MAPREC] expiry at the record's last byte, on the deadline clock: SPO 0: number_of_mappings",
        "[MAPREC] expiry at the record's last byte, on the deadline clock: SPO 0: the mappings are the expected "
        "list",
        "[MAPREC] expiry at the record's last byte, on the deadline clock: capture RAM keys 0..7 hold the output "
        "list",
        "[MAPREC] expiry at the record's last byte, on the deadline clock: its edge took the done as progress, to "
        "service with no abort, the record clean and no alarm",
        "[MAPREC] expiry at the record's last byte, on the deadline clock: render RAM keys 2..9 hold the input "
        "list",
        "[MAPREC] expiry at the record's last byte, on the deadline clock: the done is progress, so no abort, one "
        "write of the new list and no alarm",
        "[MAPREC] expiry at the record's last byte, on the deadline clock: the wait never expired",
        "[MAPREC] expiry at the record's last byte, one clock late: SPI 0: number_of_mappings",
        "[MAPREC] expiry at the record's last byte, one clock late: SPI 0: the mappings are the expected list",
        "[MAPREC] expiry at the record's last byte, one clock late: SPO 0: number_of_mappings",
        "[MAPREC] expiry at the record's last byte, one clock late: SPO 0: the mappings are the expected list",
        "[MAPREC] expiry at the record's last byte, one clock late: capture RAM keys 0..7 hold the output list",
        "[MAPREC] expiry at the record's last byte, one clock late: render RAM keys 2..9 hold the input list",
        "[MAPREC] expiry at the record's last byte, one clock late: the deadline clock's edge took the writer to "
        "its back-off with the abort, and the done reached it on the next clock",
        "[MAPREC] expiry at the record's last byte, one clock late: the record is written again with the new list "
        "and no alarm",
        "[MAPREC] expiry at the record's last byte, one clock late: the wait expired more than 1,000 ms after the "
        "last byte accepted, and within the millisecond after",
        "[MAPREC] expiry at the record's last byte, one clock late: the writer relatched 500 ms or more after the "
        "failure, with no request or grant before it",
        "[MAPREC] expiry at the record's last byte: the done reached the engine on the clock its 1,000 ms wait "
        "expired (premise)",
        "[MAPREC] failing writes, clock by clock, after the third failure: SPI 0: number_of_mappings",
        "[MAPREC] failing writes, clock by clock, after the third failure: SPI 0: the mappings are the expected "
        "list",
        "[MAPREC] failing writes, clock by clock, after the third failure: SPO 0: number_of_mappings",
        "[MAPREC] failing writes, clock by clock, after the third failure: SPO 0: the mappings are the expected "
        "list",
        "[MAPREC] failing writes, clock by clock, after the third failure: capture RAM keys 0..7 hold the output "
        "list",
        "[MAPREC] failing writes, clock by clock, after the third failure: render RAM keys 2..9 hold the input "
        "list",
        "[MAPREC] failing writes, clock by clock: REMOVE one SPI 0 mapping SUCCESS (premise)",
        "[MAPREC] failing writes, clock by clock: pend without the alarm to the second clock after the third "
        "error, then the alarm without the pend on every clock",
        "[MAPREC] failing writes, clock by clock: the alarm reaches the backend on the clock the pend falls",
        "[MAPREC] failing writes, clock by clock: the input record alone is dirty to the second clock after the "
        "third error, then none, on every clock",
        "[MAPREC] failing writes, clock by clock: three attempts, then the alarm",
        "[MAPREC] reset inside the restore, a reset set's take-down requested: PP_STAT fail 0",
        "[MAPREC] reset inside the restore, a reset set's take-down requested: SPI 0: number_of_mappings",
        "[MAPREC] reset inside the restore, a reset set's take-down requested: SPI 0: the mappings are the "
        "expected list",
        "[MAPREC] reset inside the restore, a reset set's take-down requested: SPO 0: number_of_mappings",
        "[MAPREC] reset inside the restore, a reset set's take-down requested: SPO 0: the mappings are the "
        "expected list",
        "[MAPREC] reset inside the restore, a reset set's take-down requested: capture RAM keys 0..7 hold the "
        "output list",
        "[MAPREC] reset inside the restore, a reset set's take-down requested: render RAM keys 2..9 hold the "
        "input list",
        "[MAPREC] reset inside the restore, the input record's ADD requested: PP_STAT fail 0",
        "[MAPREC] reset inside the restore, the input record's ADD requested: SPI 0: number_of_mappings",
        "[MAPREC] reset inside the restore, the input record's ADD requested: SPI 0: the mappings are the "
        "expected list",
        "[MAPREC] reset inside the restore, the input record's ADD requested: SPO 0: number_of_mappings",
        "[MAPREC] reset inside the restore, the input record's ADD requested: SPO 0: the mappings are the "
        "expected list",
        "[MAPREC] reset inside the restore, the input record's ADD requested: capture RAM keys 0..7 hold the "
        "output list",
        "[MAPREC] reset inside the restore, the input record's ADD requested: render RAM keys 2..9 hold the input "
        "list",
        "[MAPREC] reset inside the restore, the input record's ADD requested: the walk reached that point "
        "(premise)",
        "[MAPREC] reset inside the restore, the input record's read, a burst in flight: PP_STAT fail 0",
        "[MAPREC] reset inside the restore, the input record's read, a burst in flight: SPI 0: number_of_mappings",
        "[MAPREC] reset inside the restore, the input record's read, a burst in flight: SPI 0: the mappings are "
        "the expected list",
        "[MAPREC] reset inside the restore, the input record's read, a burst in flight: SPO 0: number_of_mappings",
        "[MAPREC] reset inside the restore, the input record's read, a burst in flight: SPO 0: the mappings are "
        "the expected list",
        "[MAPREC] reset inside the restore, the input record's read, a burst in flight: capture RAM keys 0..7 "
        "hold the output list",
        "[MAPREC] reset inside the restore, the input record's read, a burst in flight: render RAM keys 2..9 hold "
        "the input list",
        "[MAPREC] reset inside the restore, the input record's read, a burst in flight: the walk reached that "
        "point (premise)",
        "[MAPREC] reset inside the restore, the output record's request, not yet granted: PP_STAT fail 0",
        "[MAPREC] reset inside the restore, the output record's request, not yet granted: SPI 0: "
        "number_of_mappings",
        "[MAPREC] reset inside the restore, the output record's request, not yet granted: SPI 0: the mappings are "
        "the expected list",
        "[MAPREC] reset inside the restore, the output record's request, not yet granted: SPO 0: "
        "number_of_mappings",
        "[MAPREC] reset inside the restore, the output record's request, not yet granted: SPO 0: the mappings are "
        "the expected list",
        "[MAPREC] reset inside the restore, the output record's request, not yet granted: capture RAM keys 0..7 "
        "hold the output list",
        "[MAPREC] reset inside the restore, the output record's request, not yet granted: render RAM keys 2..9 "
        "hold the input list",
        "[MAPREC] reset inside the restore, the output record's request, not yet granted: the walk reached that "
        "point (premise)",
        "[MAPREC] three writes ended by expiry, after the third: SPI 0: number_of_mappings",
        "[MAPREC] three writes ended by expiry, after the third: SPI 0: the mappings are the expected list",
        "[MAPREC] three writes ended by expiry, after the third: SPO 0: number_of_mappings",
        "[MAPREC] three writes ended by expiry, after the third: SPO 0: the mappings are the expected list",
        "[MAPREC] three writes ended by expiry, after the third: capture RAM keys 0..7 hold the output list",
        "[MAPREC] three writes ended by expiry, after the third: render RAM keys 2..9 hold the input list",
        "[MAPREC] three writes ended by expiry: REMOVE one SPI 0 mapping SUCCESS (premise)",
        "[MAPREC] three writes ended by expiry: each expiry on the deadline clock of its own write's last byte",
        "[MAPREC] three writes ended by expiry: each held lane answered after its expiry and drained before the "
        "next attempt",
        "[MAPREC] three writes ended by expiry: each next attempt relatched 500 ms or more after the last expiry, "
        "with no request or grant before it",
        "[MAPREC] three writes ended by expiry: the record dirty without the alarm to the give-up's edge, then "
        "the alarm with nothing dirty, on every clock",
        "[MAPREC] three writes ended by expiry: three attempts, each ended by its expiry, then the alarm and no "
        "fourth",
    ),
    # row 12, 64 of its 96 failure(s)
    "the map writer never marks a record dirty": (
        "[MAPREC] a change on the give-up clock, an input change: that clock's edge leaves the input record "
        "dirty, and no other, and raises the alarm",
        "[MAPREC] a change on the give-up clock, an input change: the aimed try writes the input record four "
        "times, the last after the give-up",
        "[MAPREC] a change on the give-up clock, an input change: the change landed on the clock the input record "
        "was given up (premise)",
        "[MAPREC] a change on the give-up clock, an input change: the changed record holds its new list and no "
        "record is dirty",
        "[MAPREC] a change on the give-up clock, an input change: the third attempt's write held (premise)",
        "[MAPREC] a change on the give-up clock: that clock's edge leaves the output record dirty, and no other, "
        "and raises the alarm",
        "[MAPREC] a change on the give-up clock: the aimed try writes the input record three times, none after "
        "the give-up",
        "[MAPREC] a change on the give-up clock: the change landed on the clock the input record was given up "
        "(premise)",
        "[MAPREC] a change on the give-up clock: the changed record holds its new list and no record is dirty",
        "[MAPREC] a change on the give-up clock: the third attempt's write held (premise)",
        "[MAPREC] a change on the output record's give-up clock, an input change: that clock's edge leaves the "
        "input record dirty, and no other, and raises the alarm",
        "[MAPREC] a change on the output record's give-up clock, an input change: the aimed try writes the output "
        "record three times, none after the give-up",
        "[MAPREC] a change on the output record's give-up clock, an input change: the change landed on the clock "
        "the output record was given up (premise)",
        "[MAPREC] a change on the output record's give-up clock, an input change: the changed record holds its "
        "new list and no record is dirty",
        "[MAPREC] a change on the output record's give-up clock, an input change: the third attempt's write held "
        "(premise)",
        "[MAPREC] a change on the output record's give-up clock: that clock's edge leaves the output record "
        "dirty, and no other, and raises the alarm",
        "[MAPREC] a change on the output record's give-up clock: the aimed try writes the output record four "
        "times, the last after the give-up",
        "[MAPREC] a change on the output record's give-up clock: the change landed on the clock the output record "
        "was given up (premise)",
        "[MAPREC] a change on the output record's give-up clock: the changed record holds its new list and no "
        "record is dirty",
        "[MAPREC] a change on the output record's give-up clock: the third attempt's write held (premise)",
        "[MAPREC] edit at the output record's write completion, an input change: every output write held on its "
        "last byte (premise)",
        "[MAPREC] edit at the output record's write completion, an input change: every try writes the output "
        "record once, until no record is dirty",
        "[MAPREC] edit at the output record's write completion, an input change: that clock's edge leaves the "
        "input record dirty, and no other",
        "[MAPREC] edit at the output record's write completion, an input change: the change landed on the clock "
        "the output record's write completed (premise)",
        "[MAPREC] edit at the output record's write completion, an input change: the window ends on its lists "
        "after every try",
        "[MAPREC] edit at the output record's write completion: every output write held on its last byte "
        "(premise)",
        "[MAPREC] edit at the output record's write completion: every try writes the output record twice, for the "
        "REMOVE and the ADD",
        "[MAPREC] edit at the output record's write completion: that clock's edge leaves the output record dirty, "
        "and no other",
        "[MAPREC] edit at the output record's write completion: the change landed on the clock the output "
        "record's write completed (premise)",
        "[MAPREC] edit at write completion, an output change: every input write held on its last byte (premise)",
        "[MAPREC] edit at write completion, an output change: every try writes the input record once, until no "
        "record is dirty",
        "[MAPREC] edit at write completion, an output change: it landed on the clock the input record's write "
        "completed (premise)",
        "[MAPREC] edit at write completion, an output change: that clock's edge leaves the output record dirty, "
        "and no other",
        "[MAPREC] edit at write completion, an output change: the window ends on both new lists, the pend fallen, "
        "after every try",
        "[MAPREC] edit at write completion: an ADD's change landed on the clock its record's write completed "
        "(premise)",
        "[MAPREC] edit at write completion: every REMOVE's write held on its last byte (premise)",
        "[MAPREC] edit at write completion: every try writes the input record twice, for the REMOVE and the ADD",
        "[MAPREC] edit at write completion: that clock's edge leaves the input record dirty, and no other",
        "[MAPREC] expiry at the last byte's accept, on the deadline clock: its edge took the last byte's accept "
        "as progress, to the wait on its done with no abort, the record still dirty and no alarm",
        "[MAPREC] expiry at the last byte's accept, on the deadline clock: the last byte's accept is progress, so "
        "no abort, one write of the new list and no alarm",
        "[MAPREC] expiry at the last byte's accept, on the deadline clock: the wait never expired",
        "[MAPREC] expiry at the last byte's accept, one clock late: each next attempt relatched 500 ms or more "
        "after the last failure, with no request or grant before it",
        "[MAPREC] expiry at the last byte's accept, one clock late: the abandoned write holds the device face: "
        "two more attempts, each a request never granted and ended by its expiry on the deadline clock of its own "
        "request",
        "[MAPREC] expiry at the last byte's accept, one clock late: the deadline clock's edge took the writer to "
        "its back-off with the abort, and its last byte was never taken",
        "[MAPREC] expiry at the last byte's accept, one clock late: the third failure gives the record up: the "
        "record dirty and no alarm to its edge, then the alarm, nothing dirty, no fourth attempt and one write in "
        "all",
        "[MAPREC] expiry at the last byte's accept, one clock late: the wait expired more than 1,000 ms after the "
        "last byte accepted, and within the millisecond after",
        "[MAPREC] expiry at the last byte's accept: the last byte's accept reached the engine on the clock its "
        "1,000 ms wait expired (premise)",
        "[MAPREC] expiry at the record's last byte, on the deadline clock: its edge took the done as progress, to "
        "service with no abort, the record clean and no alarm",
        "[MAPREC] expiry at the record's last byte, on the deadline clock: the done is progress, so no abort, one "
        "write of the new list and no alarm",
        "[MAPREC] expiry at the record's last byte, on the deadline clock: the wait never expired",
        "[MAPREC] expiry at the record's last byte, one clock late: the deadline clock's edge took the writer to "
        "its back-off with the abort, and the done reached it on the next clock",
        "[MAPREC] expiry at the record's last byte, one clock late: the record is written again with the new list "
        "and no alarm",
        "[MAPREC] expiry at the record's last byte, one clock late: the wait expired more than 1,000 ms after the "
        "last byte accepted, and within the millisecond after",
        "[MAPREC] expiry at the record's last byte, one clock late: the writer relatched 500 ms or more after the "
        "failure, with no request or grant before it",
        "[MAPREC] expiry at the record's last byte: the done reached the engine on the clock its 1,000 ms wait "
        "expired (premise)",
        "[MAPREC] failing writes, clock by clock: pend without the alarm to the second clock after the third "
        "error, then the alarm without the pend on every clock",
        "[MAPREC] failing writes, clock by clock: the alarm reaches the backend on the clock the pend falls",
        "[MAPREC] failing writes, clock by clock: the input record alone is dirty to the second clock after the "
        "third error, then none, on every clock",
        "[MAPREC] failing writes, clock by clock: three attempts, then the alarm",
        "[MAPREC] three writes ended by expiry: each expiry on the deadline clock of its own write's last byte",
        "[MAPREC] three writes ended by expiry: each held lane answered after its expiry and drained before the "
        "next attempt",
        "[MAPREC] three writes ended by expiry: each next attempt relatched 500 ms or more after the last expiry, "
        "with no request or grant before it",
        "[MAPREC] three writes ended by expiry: the record dirty without the alarm to the give-up's edge, then "
        "the alarm with nothing dirty, on every clock",
        "[MAPREC] three writes ended by expiry: three attempts, each ended by its expiry, then the alarm and no "
        "fourth",
    ),
    # row 14, 2 of its 4 failure(s)
    "no first-dirty window: the change is written at the next tick": (
        "[MAPREC] failing writes, clock by clock: pend without the alarm to the second clock after the third "
        "error, then the alarm without the pend on every clock",
        "[MAPREC] failing writes, clock by clock: the input record alone is dirty to the second clock after the "
        "third error, then none, on every clock",
    ),
    # row 17, 6 of its 32 failure(s)
    "a failed walk rolls nothing back": (
        "[MAPREC] expiry at the last beat, one clock late: SPI 0: number_of_mappings",
        "[MAPREC] expiry at the last beat, one clock late: SPI 0: the mappings are the expected list",
        "[MAPREC] expiry at the last beat, one clock late: SPO 0: number_of_mappings",
        "[MAPREC] expiry at the last beat, one clock late: SPO 0: the mappings are the expected list",
        "[MAPREC] expiry at the last beat, one clock late: capture RAM keys 0..7 hold the output list",
        "[MAPREC] expiry at the last beat, one clock late: render RAM keys 2..9 hold the input list",
    ),
    # row 18, 6 of its 32 failure(s)
    "the roll-back sweeps the RAMs and leaves the stores": (
        "[MAPREC] expiry at the last beat, one clock late: SPI 0: number_of_mappings",
        "[MAPREC] expiry at the last beat, one clock late: SPI 0: the mappings are the expected list",
        "[MAPREC] expiry at the last beat, one clock late: SPO 0: number_of_mappings",
        "[MAPREC] expiry at the last beat, one clock late: SPO 0: the mappings are the expected list",
        "[MAPREC] expiry at the last beat, one clock late: capture RAM keys 0..7 hold the output list",
        "[MAPREC] expiry at the last beat, one clock late: render RAM keys 2..9 hold the input list",
    ),
    # row 19, 2 of its 10 failure(s)
    "the roll-back puts the stores back and never sweeps the RAMs": (
        "[MAPREC] expiry at the last beat, one clock late: capture RAM keys 0..7 hold the output list",
        "[MAPREC] expiry at the last beat, one clock late: render RAM keys 2..9 hold the input list",
    ),
    # row 20, 2 of its 8 failure(s)
    "the map restore runs over the D3 walk's roll-back": (
        "[MAPREC] reset inside the restore, then a boot with no map restore: a controller's REMOVE is SUCCESS and "
        "empties its input key",
        "[MAPREC] reset inside the restore, then a boot with no map restore: the walk never took the edit face",
    ),
    # row 21, 144 of its 255 failure(s)
    "GET_AUDIO_MAP does not wait for the map restore": (
        "[MAPREC] a change on the give-up clock, an input change: that clock's edge leaves the input record "
        "dirty, and no other, and raises the alarm",
        "[MAPREC] a change on the give-up clock, an input change: the aimed try writes the input record four "
        "times, the last after the give-up",
        "[MAPREC] a change on the give-up clock, an input change: the change landed on the clock the input record "
        "was given up (premise)",
        "[MAPREC] a change on the give-up clock, an input change: the changed record holds its new list and no "
        "record is dirty",
        "[MAPREC] a change on the give-up clock, an input change: the third attempt's write held (premise)",
        "[MAPREC] a change on the give-up clock: that clock's edge leaves the output record dirty, and no other, "
        "and raises the alarm",
        "[MAPREC] a change on the give-up clock: the aimed try writes the input record three times, none after "
        "the give-up",
        "[MAPREC] a change on the give-up clock: the change landed on the clock the input record was given up "
        "(premise)",
        "[MAPREC] a change on the give-up clock: the changed record holds its new list and no record is dirty",
        "[MAPREC] a change on the give-up clock: the third attempt's write held (premise)",
        "[MAPREC] a change on the output record's give-up clock, an input change: that clock's edge leaves the "
        "input record dirty, and no other, and raises the alarm",
        "[MAPREC] a change on the output record's give-up clock, an input change: the aimed try writes the output "
        "record three times, none after the give-up",
        "[MAPREC] a change on the output record's give-up clock, an input change: the change landed on the clock "
        "the output record was given up (premise)",
        "[MAPREC] a change on the output record's give-up clock, an input change: the changed record holds its "
        "new list and no record is dirty",
        "[MAPREC] a change on the output record's give-up clock, an input change: the third attempt's write held "
        "(premise)",
        "[MAPREC] a change on the output record's give-up clock: that clock's edge leaves the output record "
        "dirty, and no other, and raises the alarm",
        "[MAPREC] a change on the output record's give-up clock: the aimed try writes the output record four "
        "times, the last after the give-up",
        "[MAPREC] a change on the output record's give-up clock: the change landed on the clock the output record "
        "was given up (premise)",
        "[MAPREC] a change on the output record's give-up clock: the changed record holds its new list and no "
        "record is dirty",
        "[MAPREC] a change on the output record's give-up clock: the third attempt's write held (premise)",
        "[MAPREC] edit at the output record's write completion, an input change: every output write held on its "
        "last byte (premise)",
        "[MAPREC] edit at the output record's write completion, an input change: every try writes the output "
        "record once, until no record is dirty",
        "[MAPREC] edit at the output record's write completion, an input change: that clock's edge leaves the "
        "input record dirty, and no other",
        "[MAPREC] edit at the output record's write completion, an input change: the change landed on the clock "
        "the output record's write completed (premise)",
        "[MAPREC] edit at the output record's write completion, an input change: the window ends on its lists "
        "after every try",
        "[MAPREC] edit at the output record's write completion: every output write held on its last byte "
        "(premise)",
        "[MAPREC] edit at the output record's write completion: every try writes the output record twice, for the "
        "REMOVE and the ADD",
        "[MAPREC] edit at the output record's write completion: that clock's edge leaves the output record dirty, "
        "and no other",
        "[MAPREC] edit at the output record's write completion: the change landed on the clock the output "
        "record's write completed (premise)",
        "[MAPREC] edit at write completion, an output change: every input write held on its last byte (premise)",
        "[MAPREC] edit at write completion, an output change: every try writes the input record once, until no "
        "record is dirty",
        "[MAPREC] edit at write completion, an output change: it landed on the clock the input record's write "
        "completed (premise)",
        "[MAPREC] edit at write completion, an output change: that clock's edge leaves the output record dirty, "
        "and no other",
        "[MAPREC] edit at write completion, an output change: the window ends on both new lists, the pend fallen, "
        "after every try",
        "[MAPREC] edit at write completion: an ADD's change landed on the clock its record's write completed "
        "(premise)",
        "[MAPREC] edit at write completion: every REMOVE's write held on its last byte (premise)",
        "[MAPREC] edit at write completion: every try writes the input record twice, for the REMOVE and the ADD",
        "[MAPREC] edit at write completion: that clock's edge leaves the input record dirty, and no other",
        "[MAPREC] expiry at the last beat, on the deadline clock: PP_STAT fail 0",
        "[MAPREC] expiry at the last beat, on the deadline clock: SPI 0: number_of_mappings",
        "[MAPREC] expiry at the last beat, on the deadline clock: SPI 0: the mappings are the expected list",
        "[MAPREC] expiry at the last beat, on the deadline clock: SPO 0: number_of_mappings",
        "[MAPREC] expiry at the last beat, on the deadline clock: SPO 0: the mappings are the expected list",
        "[MAPREC] expiry at the last beat, on the deadline clock: capture RAM keys 0..7 hold the output list",
        "[MAPREC] expiry at the last beat, on the deadline clock: render RAM keys 2..9 hold the input list",
        "[MAPREC] expiry at the last beat, one clock late: the deadline clock's edge rolled the walk back, and "
        "the byte reached the engine on the next clock",
        "[MAPREC] expiry at the last beat: its first byte reached the engine on the clock its 20 ms wait expired "
        "(premise)",
        "[MAPREC] expiry at the last byte's accept, on the deadline clock: SPI 0: number_of_mappings",
        "[MAPREC] expiry at the last byte's accept, on the deadline clock: SPI 0: the mappings are the expected "
        "list",
        "[MAPREC] expiry at the last byte's accept, on the deadline clock: SPO 0: number_of_mappings",
        "[MAPREC] expiry at the last byte's accept, on the deadline clock: SPO 0: the mappings are the expected "
        "list",
        "[MAPREC] expiry at the last byte's accept, on the deadline clock: capture RAM keys 0..7 hold the output "
        "list",
        "[MAPREC] expiry at the last byte's accept, on the deadline clock: its edge took the last byte's accept "
        "as progress, to the wait on its done with no abort, the record still dirty and no alarm",
        "[MAPREC] expiry at the last byte's accept, on the deadline clock: render RAM keys 2..9 hold the input "
        "list",
        "[MAPREC] expiry at the last byte's accept, on the deadline clock: the last byte's accept is progress, so "
        "no abort, one write of the new list and no alarm",
        "[MAPREC] expiry at the last byte's accept, on the deadline clock: the wait never expired",
        "[MAPREC] expiry at the last byte's accept, one clock late: SPI 0: number_of_mappings",
        "[MAPREC] expiry at the last byte's accept, one clock late: SPI 0: the mappings are the expected list",
        "[MAPREC] expiry at the last byte's accept, one clock late: SPO 0: number_of_mappings",
        "[MAPREC] expiry at the last byte's accept, one clock late: SPO 0: the mappings are the expected list",
        "[MAPREC] expiry at the last byte's accept, one clock late: capture RAM keys 0..7 hold the output list",
        "[MAPREC] expiry at the last byte's accept, one clock late: each next attempt relatched 500 ms or more "
        "after the last failure, with no request or grant before it",
        "[MAPREC] expiry at the last byte's accept, one clock late: render RAM keys 2..9 hold the input list",
        "[MAPREC] expiry at the last byte's accept, one clock late: the abandoned write holds the device face: "
        "two more attempts, each a request never granted and ended by its expiry on the deadline clock of its own "
        "request",
        "[MAPREC] expiry at the last byte's accept, one clock late: the deadline clock's edge took the writer to "
        "its back-off with the abort, and its last byte was never taken",
        "[MAPREC] expiry at the last byte's accept, one clock late: the third failure gives the record up: the "
        "record dirty and no alarm to its edge, then the alarm, nothing dirty, no fourth attempt and one write in "
        "all",
        "[MAPREC] expiry at the last byte's accept, one clock late: the wait expired more than 1,000 ms after the "
        "last byte accepted, and within the millisecond after",
        "[MAPREC] expiry at the last byte's accept: the last byte's accept reached the engine on the clock its "
        "1,000 ms wait expired (premise)",
        "[MAPREC] expiry at the record's last byte, on the deadline clock: SPI 0: number_of_mappings",
        "[MAPREC] expiry at the record's last byte, on the deadline clock: SPI 0: the mappings are the expected "
        "list",
        "[MAPREC] expiry at the record's last byte, on the deadline clock: SPO 0: number_of_mappings",
        "[MAPREC] expiry at the record's last byte, on the deadline clock: SPO 0: the mappings are the expected "
        "list",
        "[MAPREC] expiry at the record's last byte, on the deadline clock: capture RAM keys 0..7 hold the output "
        "list",
        "[MAPREC] expiry at the record's last byte, on the deadline clock: its edge took the done as progress, to "
        "service with no abort, the record clean and no alarm",
        "[MAPREC] expiry at the record's last byte, on the deadline clock: render RAM keys 2..9 hold the input "
        "list",
        "[MAPREC] expiry at the record's last byte, on the deadline clock: the done is progress, so no abort, one "
        "write of the new list and no alarm",
        "[MAPREC] expiry at the record's last byte, on the deadline clock: the wait never expired",
        "[MAPREC] expiry at the record's last byte, one clock late: SPI 0: number_of_mappings",
        "[MAPREC] expiry at the record's last byte, one clock late: SPI 0: the mappings are the expected list",
        "[MAPREC] expiry at the record's last byte, one clock late: SPO 0: number_of_mappings",
        "[MAPREC] expiry at the record's last byte, one clock late: SPO 0: the mappings are the expected list",
        "[MAPREC] expiry at the record's last byte, one clock late: capture RAM keys 0..7 hold the output list",
        "[MAPREC] expiry at the record's last byte, one clock late: render RAM keys 2..9 hold the input list",
        "[MAPREC] expiry at the record's last byte, one clock late: the deadline clock's edge took the writer to "
        "its back-off with the abort, and the done reached it on the next clock",
        "[MAPREC] expiry at the record's last byte, one clock late: the record is written again with the new list "
        "and no alarm",
        "[MAPREC] expiry at the record's last byte, one clock late: the wait expired more than 1,000 ms after the "
        "last byte accepted, and within the millisecond after",
        "[MAPREC] expiry at the record's last byte, one clock late: the writer relatched 500 ms or more after the "
        "failure, with no request or grant before it",
        "[MAPREC] expiry at the record's last byte: the done reached the engine on the clock its 1,000 ms wait "
        "expired (premise)",
        "[MAPREC] failing writes, clock by clock, after the third failure: SPI 0: number_of_mappings",
        "[MAPREC] failing writes, clock by clock, after the third failure: SPI 0: the mappings are the expected "
        "list",
        "[MAPREC] failing writes, clock by clock, after the third failure: SPO 0: number_of_mappings",
        "[MAPREC] failing writes, clock by clock, after the third failure: SPO 0: the mappings are the expected "
        "list",
        "[MAPREC] failing writes, clock by clock, after the third failure: capture RAM keys 0..7 hold the output "
        "list",
        "[MAPREC] failing writes, clock by clock, after the third failure: render RAM keys 2..9 hold the input "
        "list",
        "[MAPREC] failing writes, clock by clock: REMOVE one SPI 0 mapping SUCCESS (premise)",
        "[MAPREC] failing writes, clock by clock: pend without the alarm to the second clock after the third "
        "error, then the alarm without the pend on every clock",
        "[MAPREC] failing writes, clock by clock: the alarm reaches the backend on the clock the pend falls",
        "[MAPREC] failing writes, clock by clock: the input record alone is dirty to the second clock after the "
        "third error, then none, on every clock",
        "[MAPREC] failing writes, clock by clock: three attempts, then the alarm",
        "[MAPREC] reset inside the restore, a reset set's take-down requested: PP_STAT fail 0",
        "[MAPREC] reset inside the restore, a reset set's take-down requested: SPI 0: number_of_mappings",
        "[MAPREC] reset inside the restore, a reset set's take-down requested: SPI 0: the mappings are the "
        "expected list",
        "[MAPREC] reset inside the restore, a reset set's take-down requested: SPO 0: number_of_mappings",
        "[MAPREC] reset inside the restore, a reset set's take-down requested: SPO 0: the mappings are the "
        "expected list",
        "[MAPREC] reset inside the restore, a reset set's take-down requested: capture RAM keys 0..7 hold the "
        "output list",
        "[MAPREC] reset inside the restore, a reset set's take-down requested: render RAM keys 2..9 hold the "
        "input list",
        "[MAPREC] reset inside the restore, a reset set's take-down requested: the walk reached that point "
        "(premise)",
        "[MAPREC] reset inside the restore, the input record's ADD requested: PP_STAT fail 0",
        "[MAPREC] reset inside the restore, the input record's ADD requested: SPI 0: number_of_mappings",
        "[MAPREC] reset inside the restore, the input record's ADD requested: SPI 0: the mappings are the "
        "expected list",
        "[MAPREC] reset inside the restore, the input record's ADD requested: SPO 0: number_of_mappings",
        "[MAPREC] reset inside the restore, the input record's ADD requested: SPO 0: the mappings are the "
        "expected list",
        "[MAPREC] reset inside the restore, the input record's ADD requested: capture RAM keys 0..7 hold the "
        "output list",
        "[MAPREC] reset inside the restore, the input record's ADD requested: render RAM keys 2..9 hold the input "
        "list",
        "[MAPREC] reset inside the restore, the input record's ADD requested: the walk reached that point "
        "(premise)",
        "[MAPREC] reset inside the restore, the input record's read, a burst in flight: PP_STAT fail 0",
        "[MAPREC] reset inside the restore, the input record's read, a burst in flight: SPI 0: number_of_mappings",
        "[MAPREC] reset inside the restore, the input record's read, a burst in flight: SPI 0: the mappings are "
        "the expected list",
        "[MAPREC] reset inside the restore, the input record's read, a burst in flight: SPO 0: number_of_mappings",
        "[MAPREC] reset inside the restore, the input record's read, a burst in flight: SPO 0: the mappings are "
        "the expected list",
        "[MAPREC] reset inside the restore, the input record's read, a burst in flight: capture RAM keys 0..7 "
        "hold the output list",
        "[MAPREC] reset inside the restore, the input record's read, a burst in flight: render RAM keys 2..9 hold "
        "the input list",
        "[MAPREC] reset inside the restore, the input record's read, a burst in flight: the walk reached that "
        "point (premise)",
        "[MAPREC] reset inside the restore, the output record's request, not yet granted: PP_STAT fail 0",
        "[MAPREC] reset inside the restore, the output record's request, not yet granted: SPI 0: "
        "number_of_mappings",
        "[MAPREC] reset inside the restore, the output record's request, not yet granted: SPI 0: the mappings are "
        "the expected list",
        "[MAPREC] reset inside the restore, the output record's request, not yet granted: SPO 0: "
        "number_of_mappings",
        "[MAPREC] reset inside the restore, the output record's request, not yet granted: SPO 0: the mappings are "
        "the expected list",
        "[MAPREC] reset inside the restore, the output record's request, not yet granted: capture RAM keys 0..7 "
        "hold the output list",
        "[MAPREC] reset inside the restore, the output record's request, not yet granted: render RAM keys 2..9 "
        "hold the input list",
        "[MAPREC] reset inside the restore, the output record's request, not yet granted: the walk reached that "
        "point (premise)",
        "[MAPREC] reset inside the restore, then a boot with no map restore: the walk reached that point "
        "(premise)",
        "[MAPREC] three writes ended by expiry, after the third: SPI 0: number_of_mappings",
        "[MAPREC] three writes ended by expiry, after the third: SPI 0: the mappings are the expected list",
        "[MAPREC] three writes ended by expiry, after the third: SPO 0: number_of_mappings",
        "[MAPREC] three writes ended by expiry, after the third: SPO 0: the mappings are the expected list",
        "[MAPREC] three writes ended by expiry, after the third: capture RAM keys 0..7 hold the output list",
        "[MAPREC] three writes ended by expiry, after the third: render RAM keys 2..9 hold the input list",
        "[MAPREC] three writes ended by expiry: REMOVE one SPI 0 mapping SUCCESS (premise)",
        "[MAPREC] three writes ended by expiry: each expiry on the deadline clock of its own write's last byte",
        "[MAPREC] three writes ended by expiry: each held lane answered after its expiry and drained before the "
        "next attempt",
        "[MAPREC] three writes ended by expiry: each next attempt relatched 500 ms or more after the last expiry, "
        "with no request or grant before it",
        "[MAPREC] three writes ended by expiry: the record dirty without the alarm to the give-up's edge, then "
        "the alarm with nothing dirty, on every clock",
        "[MAPREC] three writes ended by expiry: three attempts, each ended by its expiry, then the alarm and no "
        "fourth",
    ),
    # row 24, 4 of its 9 failure(s)
    "every phase-5 beat marks its record, changed or not (DR2b)": (
        "[MAPREC] reset inside the restore, a reset set's take-down requested: no record is dirty, pending or "
        "written, and the window keeps its bytes",
        "[MAPREC] reset inside the restore, the input record's ADD requested: no record is dirty, pending or "
        "written, and the window keeps its bytes",
        "[MAPREC] reset inside the restore, the input record's read, a burst in flight: no record is dirty, "
        "pending or written, and the window keeps its bytes",
        "[MAPREC] reset inside the restore, the output record's request, not yet granted: no record is dirty, "
        "pending or written, and the window keeps its bytes",
    ),
    # row 30, 8 of its 9 failure(s)
    "the map restore has no per-wait deadline": (
        "[MAPREC] expiry at the last beat, one clock late: PP_STAT fail 1",
        "[MAPREC] expiry at the last beat, one clock late: SPI 0: number_of_mappings",
        "[MAPREC] expiry at the last beat, one clock late: SPI 0: the mappings are the expected list",
        "[MAPREC] expiry at the last beat, one clock late: SPO 0: number_of_mappings",
        "[MAPREC] expiry at the last beat, one clock late: SPO 0: the mappings are the expected list",
        "[MAPREC] expiry at the last beat, one clock late: capture RAM keys 0..7 hold the output list",
        "[MAPREC] expiry at the last beat, one clock late: render RAM keys 2..9 hold the input list",
        "[MAPREC] expiry at the last beat, one clock late: the deadline clock's edge rolled the walk back, and "
        "the byte reached the engine on the next clock",
    ),
    # row 32, 1 of its 2 failure(s)
    "the arbiter does not drain a read the map writer abandoned": (
        "[MAPREC] three writes ended by expiry: no abandoned write's done reached the engine",
    ),
    # row 38, 1 of its 5 failure(s)
    "the map restore's roll-back is not composed into PP_STAT fail": (
        "[MAPREC] expiry at the last beat, one clock late: PP_STAT fail 1",
    ),
    # row 39, 5 of its 21 failure(s)
    "PP_STAT blank ignores a validated map record": (
        "[MAPREC] expiry at the last beat, on the deadline clock: PP_STAT blank 0",
        "[MAPREC] reset inside the restore, a reset set's take-down requested: PP_STAT blank 0",
        "[MAPREC] reset inside the restore, the input record's ADD requested: PP_STAT blank 0",
        "[MAPREC] reset inside the restore, the input record's read, a burst in flight: PP_STAT blank 0",
        "[MAPREC] reset inside the restore, the output record's request, not yet granted: PP_STAT blank 0",
    ),
    # row 40, 1 of its 2 failure(s)
    "PP_STAT blank ignores the map restore's failure": (
        "[MAPREC] expiry at the last beat, one clock late: PP_STAT blank 0",
    ),
}
