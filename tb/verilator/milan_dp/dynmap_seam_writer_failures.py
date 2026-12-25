#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The failure lists of the seam rows that guard the map writer's clocks.

These seam rows plant defects in the writer's outcome on its own clocks:
the done and the give-up of either record, the three failing writes graded
clock by clock, and the writer's 1,000 ms expiry. The rows that guard the
restore (a reset inside it, the expiry at its last beat) and the older rows
held to the same rule keep their lists in dynmap_seam_failures.py, which
explains the rule; dynmap_mutants.py joins the two tables. They are apart so
that neither module outgrows the module-size rule.

This is data, not machinery. When a seam case's checks change, rerun the
rows that break them; the refusal prints the missing and the extra checks.
"""

#: each writer row's name in MUTATIONS, and every check its leg must fail
SEAM_WRITER_FAILURES: dict[str, tuple[str, ...]] = {
    # row 71, 6 failure(s)
    "the done clears a record that a change names on its clock": (
        "[MAPREC] edit at the output record's write completion: every try writes the output record twice, for the "
        "REMOVE and the ADD",
        "[MAPREC] edit at the output record's write completion: that clock's edge leaves the output record dirty, "
        "and no other",
        "[MAPREC] edit at the output record's write completion: the window ends on its lists after every try",
        "[MAPREC] edit at write completion: every try writes the input record twice, for the REMOVE and the ADD",
        "[MAPREC] edit at write completion: that clock's edge leaves the input record dirty, and no other",
        "[MAPREC] edit at write completion: the window ends on the saved list after every try",
    ),
    # row 75, 1 failure(s)
    "the reboot controller's tick is one clock late": (
        "[MAPREC] failing writes, clock by clock: the reboot controller's tick is the writer's millisecond on "
        "every clock",
    ),
    # row 76, 8 failure(s)
    "the alarm reaches the backend one clock late": (
        "[MAPREC] a change on the give-up clock, an input change: that clock's edge leaves the input record "
        "dirty, and no other, and raises the alarm",
        "[MAPREC] a change on the give-up clock: that clock's edge leaves the output record dirty, and no other, "
        "and raises the alarm",
        "[MAPREC] a change on the output record's give-up clock, an input change: that clock's edge leaves the "
        "input record dirty, and no other, and raises the alarm",
        "[MAPREC] a change on the output record's give-up clock: that clock's edge leaves the output record "
        "dirty, and no other, and raises the alarm",
        "[MAPREC] expiry at the last byte's accept, one clock late: the third failure gives the record up: the "
        "record dirty and no alarm to its edge, then the alarm, nothing dirty, no fourth attempt and one write in "
        "all",
        "[MAPREC] failing writes, clock by clock: pend without the alarm to the second clock after the third "
        "error, then the alarm without the pend on every clock",
        "[MAPREC] failing writes, clock by clock: the alarm reaches the backend on the clock the pend falls",
        "[MAPREC] three writes ended by expiry: the record dirty without the alarm to the give-up's edge, then "
        "the alarm with nothing dirty, on every clock",
    ),
    # row 77, 2 failure(s)
    "the pend reaches the backend one clock late": (
        "[MAPREC] failing writes, clock by clock: pend without the alarm to the second clock after the third "
        "error, then the alarm without the pend on every clock",
        "[MAPREC] failing writes, clock by clock: the alarm reaches the backend on the clock the pend falls",
    ),
    # row 78, 1 failure(s)
    "a write error restarts the millisecond": (
        "[MAPREC] failing writes, clock by clock: one tick every millisecond to the end, never moved by a failure",
    ),
    # row 79, 24 failure(s)
    "a failed write rolls the maps back": (
        "[MAPREC] a change on the give-up clock, an input change: the changed record holds its new list and no "
        "record is dirty",
        "[MAPREC] a change on the give-up clock: the changed record holds its new list and no record is dirty",
        "[MAPREC] a change on the output record's give-up clock, an input change: the changed record holds its "
        "new list and no record is dirty",
        "[MAPREC] a change on the output record's give-up clock: the changed record holds its new list and no "
        "record is dirty",
        "[MAPREC] expiry at the last byte's accept, one clock late: SPI 0: number_of_mappings",
        "[MAPREC] expiry at the last byte's accept, one clock late: SPI 0: the mappings are the expected list",
        "[MAPREC] expiry at the last byte's accept, one clock late: SPO 0: number_of_mappings",
        "[MAPREC] expiry at the last byte's accept, one clock late: SPO 0: the mappings are the expected list",
        "[MAPREC] expiry at the last byte's accept, one clock late: capture RAM keys 0..7 hold the output list",
        "[MAPREC] expiry at the last byte's accept, one clock late: render RAM keys 2..9 hold the input list",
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
        "[MAPREC] failing writes, clock by clock: the maps hold the REMOVE through the three failures",
        "[MAPREC] three writes ended by expiry, after the third: SPI 0: number_of_mappings",
        "[MAPREC] three writes ended by expiry, after the third: SPI 0: the mappings are the expected list",
        "[MAPREC] three writes ended by expiry, after the third: SPO 0: number_of_mappings",
        "[MAPREC] three writes ended by expiry, after the third: SPO 0: the mappings are the expected list",
        "[MAPREC] three writes ended by expiry, after the third: capture RAM keys 0..7 hold the output list",
        "[MAPREC] three writes ended by expiry, after the third: render RAM keys 2..9 hold the input list",
        "[MAPREC] three writes ended by expiry: the maps hold the REMOVE on every clock",
    ),
    # row 80, 4 failure(s)
    "the done drops another record's change on its clock": (
        "[MAPREC] edit at the output record's write completion, an input change: that clock's edge leaves the "
        "input record dirty, and no other",
        "[MAPREC] edit at the output record's write completion, an input change: the window ends on its lists "
        "after every try",
        "[MAPREC] edit at write completion, an output change: that clock's edge leaves the output record dirty, "
        "and no other",
        "[MAPREC] edit at write completion, an output change: the window ends on both new lists, the pend fallen, "
        "after every try",
    ),
    # row 81, 4 failure(s)
    "the give-up drops another record's change on its clock": (
        "[MAPREC] a change on the give-up clock: that clock's edge leaves the output record dirty, and no other, "
        "and raises the alarm",
        "[MAPREC] a change on the give-up clock: the changed record holds its new list and no record is dirty",
        "[MAPREC] a change on the output record's give-up clock, an input change: that clock's edge leaves the "
        "input record dirty, and no other, and raises the alarm",
        "[MAPREC] a change on the output record's give-up clock, an input change: the changed record holds its "
        "new list and no record is dirty",
    ),
    # row 83, 7 failure(s)
    "the alarm and the pend reach the backend one clock late together": (
        "[MAPREC] a change on the give-up clock, an input change: that clock's edge leaves the input record "
        "dirty, and no other, and raises the alarm",
        "[MAPREC] a change on the give-up clock: that clock's edge leaves the output record dirty, and no other, "
        "and raises the alarm",
        "[MAPREC] a change on the output record's give-up clock, an input change: that clock's edge leaves the "
        "input record dirty, and no other, and raises the alarm",
        "[MAPREC] a change on the output record's give-up clock: that clock's edge leaves the output record "
        "dirty, and no other, and raises the alarm",
        "[MAPREC] expiry at the last byte's accept, one clock late: the third failure gives the record up: the "
        "record dirty and no alarm to its edge, then the alarm, nothing dirty, no fourth attempt and one write in "
        "all",
        "[MAPREC] failing writes, clock by clock: pend without the alarm to the second clock after the third "
        "error, then the alarm without the pend on every clock",
        "[MAPREC] three writes ended by expiry: the record dirty without the alarm to the give-up's edge, then "
        "the alarm with nothing dirty, on every clock",
    ),
    # row 84, 2 failure(s)
    "the alarm drops at every tick": (
        "[MAPREC] failing writes, clock by clock: pend without the alarm to the second clock after the third "
        "error, then the alarm without the pend on every clock",
        "[MAPREC] three writes ended by expiry: the record dirty without the alarm to the give-up's edge, then "
        "the alarm with nothing dirty, on every clock",
    ),
    # row 85, 2 failure(s)
    "the ticks stop once the alarm is up": (
        "[MAPREC] a change on the output record's give-up clock, an input change: the changed record holds its "
        "new list and no record is dirty",
        "[MAPREC] failing writes, clock by clock: one tick every millisecond to the end, never moved by a failure",
    ),
    # row 86, 4 failure(s)
    "the done keeps its record dirty on another record's change": (
        "[MAPREC] edit at the output record's write completion, an input change: every try writes the output "
        "record once, until no record is dirty",
        "[MAPREC] edit at the output record's write completion, an input change: that clock's edge leaves the "
        "input record dirty, and no other",
        "[MAPREC] edit at write completion, an output change: every try writes the input record once, until no "
        "record is dirty",
        "[MAPREC] edit at write completion, an output change: that clock's edge leaves the output record dirty, "
        "and no other",
    ),
    # row 87, 5 failure(s)
    "the give-up keeps its record dirty on another record's change": (
        "[MAPREC] a change on the give-up clock: that clock's edge leaves the output record dirty, and no other, "
        "and raises the alarm",
        "[MAPREC] a change on the give-up clock: the aimed try writes the input record three times, none after "
        "the give-up",
        "[MAPREC] a change on the output record's give-up clock, an input change: that clock's edge leaves the "
        "input record dirty, and no other, and raises the alarm",
        "[MAPREC] a change on the output record's give-up clock, an input change: the aimed try writes the output "
        "record three times, none after the give-up",
        "[MAPREC] a change on the output record's give-up clock, an input change: the changed record holds its "
        "new list and no record is dirty",
    ),
    # row 89, 6 failure(s)
    "the give-up drops a change that names its own record": (
        "[MAPREC] a change on the give-up clock, an input change: that clock's edge leaves the input record "
        "dirty, and no other, and raises the alarm",
        "[MAPREC] a change on the give-up clock, an input change: the aimed try writes the input record four "
        "times, the last after the give-up",
        "[MAPREC] a change on the give-up clock, an input change: the changed record holds its new list and no "
        "record is dirty",
        "[MAPREC] a change on the output record's give-up clock: that clock's edge leaves the output record "
        "dirty, and no other, and raises the alarm",
        "[MAPREC] a change on the output record's give-up clock: the aimed try writes the output record four "
        "times, the last after the give-up",
        "[MAPREC] a change on the output record's give-up clock: the changed record holds its new list and no "
        "record is dirty",
    ),
    # row 91, 5 failure(s)
    "the done tests an input change, not the record in hand": (
        "[MAPREC] edit at the output record's write completion, an input change: every try writes the output "
        "record once, until no record is dirty",
        "[MAPREC] edit at the output record's write completion, an input change: that clock's edge leaves the "
        "input record dirty, and no other",
        "[MAPREC] edit at the output record's write completion: every try writes the output record twice, for the "
        "REMOVE and the ADD",
        "[MAPREC] edit at the output record's write completion: that clock's edge leaves the output record dirty, "
        "and no other",
        "[MAPREC] edit at the output record's write completion: the window ends on its lists after every try",
    ),
    # row 92, 6 failure(s)
    "the give-up tests an input change, not the record in hand": (
        "[MAPREC] a change on the output record's give-up clock, an input change: that clock's edge leaves the "
        "input record dirty, and no other, and raises the alarm",
        "[MAPREC] a change on the output record's give-up clock, an input change: the aimed try writes the output "
        "record three times, none after the give-up",
        "[MAPREC] a change on the output record's give-up clock, an input change: the changed record holds its "
        "new list and no record is dirty",
        "[MAPREC] a change on the output record's give-up clock: that clock's edge leaves the output record "
        "dirty, and no other, and raises the alarm",
        "[MAPREC] a change on the output record's give-up clock: the aimed try writes the output record four "
        "times, the last after the give-up",
        "[MAPREC] a change on the output record's give-up clock: the changed record holds its new list and no "
        "record is dirty",
    ),
    # row 93, 3 failure(s)
    "the writer's expiry wins over a done on the deadline clock": (
        "[MAPREC] expiry at the record's last byte, on the deadline clock: its edge took the done as progress, to "
        "service with no abort, the record clean and no alarm",
        "[MAPREC] expiry at the record's last byte, on the deadline clock: the done is progress, so no abort, one "
        "write of the new list and no alarm",
        "[MAPREC] expiry at the record's last byte, on the deadline clock: the wait never expired",
    ),
    # row 94, 16 failure(s)
    "the writer's wait expires a millisecond early": (
        "[MAPREC] expiry at the last byte's accept, on the deadline clock: its edge took the last byte's accept "
        "as progress, to the wait on its done with no abort, the record still dirty and no alarm",
        "[MAPREC] expiry at the last byte's accept, on the deadline clock: the last byte's accept is progress, so "
        "no abort, one write of the new list and no alarm",
        "[MAPREC] expiry at the last byte's accept, on the deadline clock: the wait never expired",
        "[MAPREC] expiry at the last byte's accept, one clock late: the abandoned write holds the device face: "
        "two more attempts, each a request never granted and ended by its expiry on the deadline clock of its own "
        "request",
        "[MAPREC] expiry at the last byte's accept, one clock late: the deadline clock's edge took the writer to "
        "its back-off with the abort, and its last byte was never taken",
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
        "[MAPREC] expiry at the record's last byte, one clock late: the wait expired more than 1,000 ms after the "
        "last byte accepted, and within the millisecond after",
        "[MAPREC] expiry at the record's last byte: the done reached the engine on the clock its 1,000 ms wait "
        "expired (premise)",
        "[MAPREC] three writes ended by expiry: each expiry on the deadline clock of its own write's last byte",
        "[MAPREC] three writes ended by expiry: the record dirty without the alarm to the give-up's edge, then "
        "the alarm with nothing dirty, on every clock",
        "[MAPREC] three writes ended by expiry: three attempts, each ended by its expiry, then the alarm and no "
        "fourth",
    ),
    # row 95, 5 failure(s)
    "the writer's expiry does not abandon the write": (
        "[MAPREC] expiry at the record's last byte, one clock late: the deadline clock's edge took the writer to "
        "its back-off with the abort, and the done reached it on the next clock",
        "[MAPREC] expiry at the record's last byte, one clock late: the wait expired more than 1,000 ms after the "
        "last byte accepted, and within the millisecond after",
        "[MAPREC] three writes ended by expiry: each expiry on the deadline clock of its own write's last byte",
        "[MAPREC] three writes ended by expiry: no abandoned write's done reached the engine",
        "[MAPREC] three writes ended by expiry: three attempts, each ended by its expiry, then the alarm and no "
        "fourth",
    ),
    # row 96, 15 failure(s)
    "the writer's wait counts from one after a byte": (
        "[MAPREC] expiry at the last byte's accept, on the deadline clock: its edge took the last byte's accept "
        "as progress, to the wait on its done with no abort, the record still dirty and no alarm",
        "[MAPREC] expiry at the last byte's accept, on the deadline clock: the last byte's accept is progress, so "
        "no abort, one write of the new list and no alarm",
        "[MAPREC] expiry at the last byte's accept, on the deadline clock: the wait never expired",
        "[MAPREC] expiry at the last byte's accept, one clock late: the deadline clock's edge took the writer to "
        "its back-off with the abort, and its last byte was never taken",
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
        "[MAPREC] expiry at the record's last byte, one clock late: the wait expired more than 1,000 ms after the "
        "last byte accepted, and within the millisecond after",
        "[MAPREC] expiry at the record's last byte: the done reached the engine on the clock its 1,000 ms wait "
        "expired (premise)",
        "[MAPREC] three writes ended by expiry: each expiry on the deadline clock of its own write's last byte",
        "[MAPREC] three writes ended by expiry: the record dirty without the alarm to the give-up's edge, then "
        "the alarm with nothing dirty, on every clock",
        "[MAPREC] three writes ended by expiry: three attempts, each ended by its expiry, then the alarm and no "
        "fourth",
    ),
    # row 97, 1 failure(s)
    "a done on the deadline clock still raises the abort": (
        "[MAPREC] expiry at the record's last byte, on the deadline clock: its edge took the done as progress, to "
        "service with no abort, the record clean and no alarm",
    ),
    # row 98, 2 failure(s)
    "the second expiry raises the alarm": (
        "[MAPREC] expiry at the last byte's accept, one clock late: the third failure gives the record up: the "
        "record dirty and no alarm to its edge, then the alarm, nothing dirty, no fourth attempt and one write in "
        "all",
        "[MAPREC] three writes ended by expiry: the record dirty without the alarm to the give-up's edge, then "
        "the alarm with nothing dirty, on every clock",
    ),
    # row 99, 7 failure(s)
    "the writer's bound grows by 300 ms after a failure": (
        "[MAPREC] expiry at the last byte's accept, one clock late: the abandoned write holds the device face: "
        "two more attempts, each a request never granted and ended by its expiry on the deadline clock of its own "
        "request",
        "[MAPREC] three writes ended by expiry: each expiry on the deadline clock of its own write's last byte",
        "[MAPREC] three writes ended by expiry: each held lane answered after its expiry and drained before the "
        "next attempt",
        "[MAPREC] three writes ended by expiry: each next attempt relatched 500 ms or more after the last expiry, "
        "with no request or grant before it",
        "[MAPREC] three writes ended by expiry: no abandoned write's done reached the engine",
        "[MAPREC] three writes ended by expiry: the record dirty without the alarm to the give-up's edge, then "
        "the alarm with nothing dirty, on every clock",
        "[MAPREC] three writes ended by expiry: three attempts, each ended by its expiry, then the alarm and no "
        "fourth",
    ),
    # row 100, 3 failure(s)
    "a failure rotates the dirty bits onto another record": (
        "[MAPREC] expiry at the last byte's accept, one clock late: the third failure gives the record up: the "
        "record dirty and no alarm to its edge, then the alarm, nothing dirty, no fourth attempt and one write in "
        "all",
        "[MAPREC] failing writes, clock by clock: the input record alone is dirty to the second clock after the "
        "third error, then none, on every clock",
        "[MAPREC] three writes ended by expiry: the record dirty without the alarm to the give-up's edge, then "
        "the alarm with nothing dirty, on every clock",
    ),
    # row 101, 15 failure(s)
    "a write byte's accept is not progress": (
        "[MAPREC] expiry at the last byte's accept, on the deadline clock: its edge took the last byte's accept "
        "as progress, to the wait on its done with no abort, the record still dirty and no alarm",
        "[MAPREC] expiry at the last byte's accept, on the deadline clock: the last byte's accept is progress, so "
        "no abort, one write of the new list and no alarm",
        "[MAPREC] expiry at the last byte's accept, on the deadline clock: the wait never expired",
        "[MAPREC] expiry at the last byte's accept, one clock late: the deadline clock's edge took the writer to "
        "its back-off with the abort, and its last byte was never taken",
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
        "[MAPREC] expiry at the record's last byte, one clock late: the wait expired more than 1,000 ms after the "
        "last byte accepted, and within the millisecond after",
        "[MAPREC] expiry at the record's last byte: the done reached the engine on the clock its 1,000 ms wait "
        "expired (premise)",
        "[MAPREC] three writes ended by expiry: each expiry on the deadline clock of its own write's last byte",
        "[MAPREC] three writes ended by expiry: the record dirty without the alarm to the give-up's edge, then "
        "the alarm with nothing dirty, on every clock",
        "[MAPREC] three writes ended by expiry: three attempts, each ended by its expiry, then the alarm and no "
        "fourth",
    ),
    # row 102, 3 failure(s)
    "an expiry before the last byte gives the record up at once": (
        "[MAPREC] expiry at the last byte's accept, one clock late: each next attempt relatched 500 ms or more "
        "after the last failure, with no request or grant before it",
        "[MAPREC] expiry at the last byte's accept, one clock late: the abandoned write holds the device face: "
        "two more attempts, each a request never granted and ended by its expiry on the deadline clock of its own "
        "request",
        "[MAPREC] expiry at the last byte's accept, one clock late: the third failure gives the record up: the "
        "record dirty and no alarm to its edge, then the alarm, nothing dirty, no fourth attempt and one write in "
        "all",
    ),
    # row 103, 3 failure(s)
    "the first expiry of a wait for a grant gives the record up": (
        "[MAPREC] expiry at the last byte's accept, one clock late: each next attempt relatched 500 ms or more "
        "after the last failure, with no request or grant before it",
        "[MAPREC] expiry at the last byte's accept, one clock late: the abandoned write holds the device face: "
        "two more attempts, each a request never granted and ended by its expiry on the deadline clock of its own "
        "request",
        "[MAPREC] expiry at the last byte's accept, one clock late: the third failure gives the record up: the "
        "record dirty and no alarm to its edge, then the alarm, nothing dirty, no fourth attempt and one write in "
        "all",
    ),
    # row 104, 1 failure(s)
    "an expiry before the last byte raises the alarm at once": (
        "[MAPREC] expiry at the last byte's accept, one clock late: the third failure gives the record up: the "
        "record dirty and no alarm to its edge, then the alarm, nothing dirty, no fourth attempt and one write in "
        "all",
    ),
    # row 105, 1 failure(s)
    "the wait for a grant expires after 100 ms": (
        "[MAPREC] expiry at the last byte's accept, one clock late: the abandoned write holds the device face: "
        "two more attempts, each a request never granted and ended by its expiry on the deadline clock of its own "
        "request",
    ),
    # row 106, 1 failure(s)
    "the wait for a grant takes the restore's bound": (
        "[MAPREC] expiry at the last byte's accept, one clock late: the abandoned write holds the device face: "
        "two more attempts, each a request never granted and ended by its expiry on the deadline clock of its own "
        "request",
    ),
    # row 107, 2 failure(s)
    "the back-off after a whole record relatches before its last millisecond": (
        "[MAPREC] expiry at the record's last byte, one clock late: the writer relatched 500 ms or more after the "
        "failure, with no request or grant before it",
        "[MAPREC] three writes ended by expiry: each next attempt relatched 500 ms or more after the last expiry, "
        "with no request or grant before it",
    ),
    # row 108, 3 failure(s)
    "a byte accepted on the deadline clock is not progress": (
        "[MAPREC] expiry at the last byte's accept, on the deadline clock: its edge took the last byte's accept "
        "as progress, to the wait on its done with no abort, the record still dirty and no alarm",
        "[MAPREC] expiry at the last byte's accept, on the deadline clock: the last byte's accept is progress, so "
        "no abort, one write of the new list and no alarm",
        "[MAPREC] expiry at the last byte's accept, on the deadline clock: the wait never expired",
    ),
}
