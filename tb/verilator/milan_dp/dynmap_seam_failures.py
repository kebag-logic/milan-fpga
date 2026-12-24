#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The complete failure lists of the dynmap campaign's seam rows.

dynmap_mutants.py holds a row that names a [MAPREC] seam check to a stricter
rule than its other rows: the leg must fail EXACTLY the checks listed here
for the row, each as many times as listed, and its tally must count as many
failures. A plant that also breaks an unrelated check, or no longer breaks
a listed one, refuses the row. That is how each seam check is shown to fail
for its own reason, not for collateral damage.

Most lists hold the row's named check alone, or its named check and the
case's other outcome checks. A plant whose defect outlives the power cycle
it is planted for (a reset term deleted, so every later reset leaves the
same state behind) breaks every later case it reaches, and its list says
so check by check. README.md's seam section explains each list.

This is data, not machinery: nothing here runs a leg or reads a log. When a
seam case's checks change, rerun its rows; the refusal prints the missing
and the extra checks, which are the edit this table needs.
"""

#: the seam sections' tags: a row naming a check under one of them is a seam row
SEAM_TAGS = (
    "[MAPREC] reset inside the restore",
    "[MAPREC] edit at write completion",
    "[MAPREC] expiry at the last beat",
    "[MAPREC] failing writes, clock by clock",
    "[MAPREC] a change on the give-up clock",
)

#: each seam row's name in MUTATIONS, and every check its leg must fail
SEAM_FAILURES: dict[str, tuple[str, ...]] = {
    # row 27, 3 failure(s)
    "a fourth attempt follows the third failure": (
        "[MAPREC] failing writes, clock by clock: pend without the alarm to the second clock "
        "after the third error, then the alarm without the pend on every clock",
        "[MAPREC] failing writes, clock by clock: three attempts, then the alarm",
        "[MAPREC] failing writes: three attempts, then no more",
    ),
    # row 29, 4 failure(s)
    "the last failed attempt raises no alarm": (
        "[MAPREC] failing writes, clock by clock: pend without the alarm to the second clock "
        "after the third error, then the alarm without the pend on every clock",
        "[MAPREC] failing writes, clock by clock: the alarm reaches the backend on the clock "
        "the pend falls",
        "[MAPREC] failing writes, clock by clock: three attempts, then the alarm",
        "[MAPREC] failing writes: PP_STAT[4], the alarm, is raised",
    ),
    # row 67, 16 failure(s)
    "the walk's edit request survives a reset": (
        "[MAPREC] edit at write completion: an ADD's change landed on the clock its record's "
        "write completed (premise)",
        "[MAPREC] edit at write completion: every REMOVE's write held on its last byte "
        "(premise)",
        "[MAPREC] reset inside the restore, a reset set's take-down requested: PP_STAT fail 0",
        "[MAPREC] reset inside the restore, a reset set's take-down requested: SPI 0: "
        "number_of_mappings",
        "[MAPREC] reset inside the restore, a reset set's take-down requested: SPI 0: the "
        "mappings are the expected list",
        "[MAPREC] reset inside the restore, a reset set's take-down requested: SPO 0: "
        "number_of_mappings",
        "[MAPREC] reset inside the restore, a reset set's take-down requested: SPO 0: the "
        "mappings are the expected list",
        "[MAPREC] reset inside the restore, a reset set's take-down requested: capture RAM "
        "keys 0..7 hold the output list",
        "[MAPREC] reset inside the restore, a reset set's take-down requested: render RAM keys "
        "2..9 hold the input list",
        "[MAPREC] reset inside the restore, the input record's ADD requested: PP_STAT fail 0",
        "[MAPREC] reset inside the restore, the input record's ADD requested: SPI 0: "
        "number_of_mappings",
        "[MAPREC] reset inside the restore, the input record's ADD requested: SPI 0: the "
        "mappings are the expected list",
        "[MAPREC] reset inside the restore, the input record's ADD requested: SPO 0: "
        "number_of_mappings",
        "[MAPREC] reset inside the restore, the input record's ADD requested: SPO 0: the "
        "mappings are the expected list",
        "[MAPREC] reset inside the restore, the input record's ADD requested: capture RAM keys "
        "0..7 hold the output list",
        "[MAPREC] reset inside the restore, the input record's ADD requested: render RAM keys "
        "2..9 hold the input list",
    ),
    # row 68, 47 failure(s)
    "the walk's record request survives a reset": (
        "[BOOT] PP_STAT the restore walk sequenced (done 1, CLOSED 0)",
        "[MAPREC] a change on the give-up clock: the output change landed on the clock the "
        "input record was given up (premise)",
        "[MAPREC] a change on the give-up clock: the output record holds the new list and no "
        "record is dirty",
        "[MAPREC] a change on the give-up clock: the third attempt's write held (premise)",
        "[MAPREC] edit at write completion, an output change: every input write held on its "
        "last byte (premise)",
        "[MAPREC] edit at write completion, an output change: it landed on the clock the input "
        "record's write completed (premise)",
        "[MAPREC] edit at write completion, an output change: the window ends on both new "
        "lists, the pend fallen, after every try",
        "[MAPREC] edit at write completion: an ADD's change landed on the clock its record's "
        "write completed (premise)",
        "[MAPREC] edit at write completion: every REMOVE's write held on its last byte "
        "(premise)",
        "[MAPREC] expiry at the last beat, on the deadline clock: PP_STAT fail 0",
        "[MAPREC] expiry at the last beat, on the deadline clock: SPI 0: number_of_mappings",
        "[MAPREC] expiry at the last beat, on the deadline clock: SPI 0: the mappings are the "
        "expected list",
        "[MAPREC] expiry at the last beat, on the deadline clock: SPO 0: number_of_mappings",
        "[MAPREC] expiry at the last beat, on the deadline clock: SPO 0: the mappings are the "
        "expected list",
        "[MAPREC] expiry at the last beat, on the deadline clock: capture RAM keys 0..7 hold "
        "the output list",
        "[MAPREC] expiry at the last beat, on the deadline clock: render RAM keys 2..9 hold "
        "the input list",
        "[MAPREC] expiry at the last beat, one clock late: the deadline clock's edge rolled "
        "the walk back, and the byte reached the engine on the next clock",
        "[MAPREC] expiry at the last beat: its first byte reached the engine on the clock its "
        "20 ms wait expired (premise)",
        "[MAPREC] failing writes, clock by clock, after the third failure: SPI 0: "
        "number_of_mappings",
        "[MAPREC] failing writes, clock by clock, after the third failure: SPI 0: the mappings "
        "are the expected list",
        "[MAPREC] failing writes, clock by clock, after the third failure: SPO 0: "
        "number_of_mappings",
        "[MAPREC] failing writes, clock by clock, after the third failure: SPO 0: the mappings "
        "are the expected list",
        "[MAPREC] failing writes, clock by clock, after the third failure: capture RAM keys "
        "0..7 hold the output list",
        "[MAPREC] failing writes, clock by clock, after the third failure: render RAM keys "
        "2..9 hold the input list",
        "[MAPREC] failing writes, clock by clock: REMOVE one SPI 0 mapping SUCCESS (premise)",
        "[MAPREC] failing writes, clock by clock: pend without the alarm to the second clock "
        "after the third error, then the alarm without the pend on every clock",
        "[MAPREC] failing writes, clock by clock: the alarm reaches the backend on the clock "
        "the pend falls",
        "[MAPREC] failing writes, clock by clock: three attempts, then the alarm",
        "[MAPREC] reset inside the restore, the output record's request, not yet granted: "
        "PP_STAT fail 0",
        "[MAPREC] reset inside the restore, the output record's request, not yet granted: SPI "
        "0: number_of_mappings",
        "[MAPREC] reset inside the restore, the output record's request, not yet granted: SPI "
        "0: the mappings are the expected list",
        "[MAPREC] reset inside the restore, the output record's request, not yet granted: SPO "
        "0: number_of_mappings",
        "[MAPREC] reset inside the restore, the output record's request, not yet granted: SPO "
        "0: the mappings are the expected list",
        "[MAPREC] reset inside the restore, the output record's request, not yet granted: "
        "capture RAM keys 0..7 hold the output list",
        "[MAPREC] reset inside the restore, the output record's request, not yet granted: "
        "render RAM keys 2..9 hold the input list",
        "[MAPREC] reset inside the restore, then a boot with no map restore: the walk reached "
        "that point (premise)",
        "[VOLATILE] premise: AECP_STAT0 reads the lock held",
        "[VOLATILE] premise: B's change notifies A, the registered controller",
        "[VOLATILE] premise: GET_CONTROL reads IDENTIFY 255",
        "[VOLATILE] premise: LOCK_ENTITY from A is SUCCESS, locked_id A",
        "[VOLATILE] premise: REGISTER_UNSOLICITED_NOTIFICATION from A is SUCCESS",
        "[VOLATILE] premise: SET_CONTROL(IDENTIFY, 255) from A is SUCCESS",
        "[VOLATILE] premise: SET_NAME from B is SUCCESS",
        "[VOLATILE] premise: SET_NAME from B is refused ENTITY_LOCKED",
        "[VOLATILE] premise: the restore applied the saved entity name",
        "[VOLATILE] the restore applied the saved entity name again, B's unsaved one lost",
        "[VOLATILE] the restore reached its terminal: PP_STAT done 1, busy 0, fail 0, blank 0",
    ),
    # row 69, 2 failure(s)
    "the walk keeps the edit face across a reset": (
        "[MAPREC] reset inside the restore, then a boot with no map restore: a controller's "
        "REMOVE is SUCCESS and empties its input key",
        "[MAPREC] reset inside the restore, then a boot with no map restore: the walk never "
        "took the edit face",
    ),
    # row 70, 1 failure(s)
    "the edit server's open transaction survives a reset": (
        "[MAPREC] reset inside the restore, then a boot with no map restore: the CSR writer "
        "reaches the input store",
    ),
    # row 71, 1 failure(s)
    "the done clears a record that a change names on its clock": (
        "[MAPREC] edit at write completion: the window ends on the saved list after every try",
    ),
    # row 72, 7 failure(s)
    "a byte on the deadline's clock does not hold the deadline off": (
        "[MAPREC] expiry at the last beat, on the deadline clock: PP_STAT fail 0",
        "[MAPREC] expiry at the last beat, on the deadline clock: SPI 0: number_of_mappings",
        "[MAPREC] expiry at the last beat, on the deadline clock: SPI 0: the mappings are the "
        "expected list",
        "[MAPREC] expiry at the last beat, on the deadline clock: SPO 0: number_of_mappings",
        "[MAPREC] expiry at the last beat, on the deadline clock: SPO 0: the mappings are the "
        "expected list",
        "[MAPREC] expiry at the last beat, on the deadline clock: capture RAM keys 0..7 hold "
        "the output list",
        "[MAPREC] expiry at the last beat, on the deadline clock: render RAM keys 2..9 hold "
        "the input list",
    ),
    # row 73, 9 failure(s)
    "the restore's wait expires a millisecond early": (
        "[MAPREC] expiry at the last beat, on the deadline clock: PP_STAT fail 0",
        "[MAPREC] expiry at the last beat, on the deadline clock: SPI 0: number_of_mappings",
        "[MAPREC] expiry at the last beat, on the deadline clock: SPI 0: the mappings are the "
        "expected list",
        "[MAPREC] expiry at the last beat, on the deadline clock: SPO 0: number_of_mappings",
        "[MAPREC] expiry at the last beat, on the deadline clock: SPO 0: the mappings are the "
        "expected list",
        "[MAPREC] expiry at the last beat, on the deadline clock: capture RAM keys 0..7 hold "
        "the output list",
        "[MAPREC] expiry at the last beat, on the deadline clock: render RAM keys 2..9 hold "
        "the input list",
        "[MAPREC] expiry at the last beat, one clock late: the deadline clock's edge rolled "
        "the walk back, and the byte reached the engine on the next clock",
        "[MAPREC] expiry at the last beat: its first byte reached the engine on the clock its "
        "20 ms wait expired (premise)",
    ),
    # row 74, 8 failure(s)
    "the restore's wait expires a millisecond late": (
        "[MAPREC] expiry at the last beat, one clock late: PP_STAT fail 1",
        "[MAPREC] expiry at the last beat, one clock late: SPI 0: number_of_mappings",
        "[MAPREC] expiry at the last beat, one clock late: SPI 0: the mappings are the "
        "expected list",
        "[MAPREC] expiry at the last beat, one clock late: SPO 0: number_of_mappings",
        "[MAPREC] expiry at the last beat, one clock late: SPO 0: the mappings are the "
        "expected list",
        "[MAPREC] expiry at the last beat, one clock late: capture RAM keys 0..7 hold the "
        "output list",
        "[MAPREC] expiry at the last beat, one clock late: render RAM keys 2..9 hold the input "
        "list",
        "[MAPREC] expiry at the last beat, one clock late: the deadline clock's edge rolled "
        "the walk back, and the byte reached the engine on the next clock",
    ),
    # row 75, 1 failure(s)
    "the reboot controller's tick is one clock late": (
        "[MAPREC] failing writes, clock by clock: the reboot controller's tick is the writer's "
        "millisecond on every clock",
    ),
    # row 76, 2 failure(s)
    "the alarm reaches the backend one clock late": (
        "[MAPREC] failing writes, clock by clock: pend without the alarm to the second clock "
        "after the third error, then the alarm without the pend on every clock",
        "[MAPREC] failing writes, clock by clock: the alarm reaches the backend on the clock "
        "the pend falls",
    ),
    # row 77, 2 failure(s)
    "the pend reaches the backend one clock late": (
        "[MAPREC] failing writes, clock by clock: pend without the alarm to the second clock "
        "after the third error, then the alarm without the pend on every clock",
        "[MAPREC] failing writes, clock by clock: the alarm reaches the backend on the clock "
        "the pend falls",
    ),
    # row 78, 1 failure(s)
    "a write error restarts the millisecond": (
        "[MAPREC] failing writes, clock by clock: one tick every millisecond to the end, never "
        "moved by a failure",
    ),
    # row 79, 8 failure(s)
    "a failed write rolls the maps back": (
        "[MAPREC] a change on the give-up clock: the output record holds the new list and no "
        "record is dirty",
        "[MAPREC] failing writes, clock by clock, after the third failure: SPI 0: "
        "number_of_mappings",
        "[MAPREC] failing writes, clock by clock, after the third failure: SPI 0: the mappings "
        "are the expected list",
        "[MAPREC] failing writes, clock by clock, after the third failure: SPO 0: "
        "number_of_mappings",
        "[MAPREC] failing writes, clock by clock, after the third failure: SPO 0: the mappings "
        "are the expected list",
        "[MAPREC] failing writes, clock by clock, after the third failure: capture RAM keys "
        "0..7 hold the output list",
        "[MAPREC] failing writes, clock by clock, after the third failure: render RAM keys "
        "2..9 hold the input list",
        "[MAPREC] failing writes, clock by clock: the maps hold the REMOVE through the three "
        "failures",
    ),
    # row 80, 1 failure(s)
    "the done drops another record's change on its clock": (
        "[MAPREC] edit at write completion, an output change: the window ends on both new "
        "lists, the pend fallen, after every try",
    ),
    # row 81, 1 failure(s)
    "the give-up drops another record's change on its clock": (
        "[MAPREC] a change on the give-up clock: the output record holds the new list and no "
        "record is dirty",
    ),
    # row 82, 9 failure(s)
    "a completed restore marks the output record dirty": (
        "[MAPREC] empty: the write waited out the 500 ms first-dirty window",
        "[MAPREC] failing writes, clock by clock: pend without the alarm to the second clock "
        "after the third error, then the alarm without the pend on every clock",
        "[MAPREC] failing writes, clock by clock: the alarm reaches the backend on the clock "
        "the pend falls",
        "[MAPREC] reset inside the restore, a reset set's take-down requested: no record is "
        "dirty, pending or written, and the window keeps its bytes",
        "[MAPREC] reset inside the restore, the input record's ADD requested: no record is "
        "dirty, pending or written, and the window keeps its bytes",
        "[MAPREC] reset inside the restore, the input record's read, a burst in flight: no "
        "record is dirty, pending or written, and the window keeps its bytes",
        "[MAPREC] reset inside the restore, the output record's request, not yet granted: no "
        "record is dirty, pending or written, and the window keeps its bytes",
        "[MAPREC] saved: the write waited out the 500 ms first-dirty window",
        "[VOLATILE] premise: the cut lands inside the processor's debounce: the window still "
        "holds the saved set",
    ),
    # row 83, 1 failure(s)
    "the alarm and the pend reach the backend one clock late together": (
        "[MAPREC] failing writes, clock by clock: pend without the alarm to the second clock "
        "after the third error, then the alarm without the pend on every clock",
    ),
    # row 84, 1 failure(s)
    "the alarm drops at every tick": (
        "[MAPREC] failing writes, clock by clock: pend without the alarm to the second clock "
        "after the third error, then the alarm without the pend on every clock",
    ),
    # row 85, 1 failure(s)
    "the ticks stop once the alarm is up": (
        "[MAPREC] failing writes, clock by clock: one tick every millisecond to the end, never "
        "moved by a failure",
    ),
}
