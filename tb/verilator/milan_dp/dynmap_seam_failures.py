#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The failure lists of the dynmap campaign's rows that break seam checks.

dynmap_mutants.py holds a seam row (one that guards a [MAPREC] seam case)
to a stricter rule than its other rows: the leg must fail EXACTLY the
checks SEAM_FAILURES lists for the row, each as many times as listed, and
its tally must count as many failures. A plant that also breaks an
unrelated check, or no longer breaks a listed one, refuses the row. That is
how each seam check is shown to fail for its own reason, not for
collateral damage.

Any other row whose plant also breaks seam checks lists exactly those in
SEAM_COLLATERAL (dynmap_seam_collateral.py, kept apart so neither table
outgrows a module); its other failures stay its own rule's business. A row
whose run fails a seam check that neither table lists for it is refused,
so no seam failure goes unlisted, and none can vanish unseen.

Most seam lists hold the row's named check alone, or its named check and
the case's other outcome checks. A plant whose defect outlives the power
cycle it is planted for (a reset term deleted, so every later reset leaves
the same state behind) breaks every later case it reaches, and its list
says so check by check. README.md's seam section explains each list.

This is data, not machinery: nothing here runs a leg or reads a log. When a
seam case's checks change, rerun the rows that break them; the refusal
prints the missing and the extra checks, which are the edit this table
needs.
"""

#: the seam sections' tags: a row naming a check under one of them is a seam row
SEAM_TAGS = (
    "[MAPREC] reset inside the restore",
    "[MAPREC] edit at write completion",
    "[MAPREC] expiry at the last beat",
    "[MAPREC] failing writes, clock by clock",
    "[MAPREC] a change on the give-up clock",
    "[MAPREC] edit at the output record's write completion",
    "[MAPREC] a change on the output record's give-up clock",
    "[MAPREC] expiry at the record's last byte",
    "[MAPREC] three writes ended by expiry",
    "[MAPREC] expiry at the last byte's accept",
)

#: each seam row's name in MUTATIONS, and every check its leg must fail
SEAM_FAILURES: dict[str, tuple[str, ...]] = {
    # row 15, 212 failure(s)
    "the restore refuses every framed record": (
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
        "[MAPREC] conflicting keys, input: SPO 0: number_of_mappings",
        "[MAPREC] conflicting keys, input: SPO 0: the mappings are the expected list",
        "[MAPREC] conflicting keys, input: capture RAM keys 0..7 hold the output list",
        "[MAPREC] conflicting keys, output: SPI 0: number_of_mappings",
        "[MAPREC] conflicting keys, output: SPI 0: the mappings are the expected list",
        "[MAPREC] conflicting keys, output: render RAM keys 2..9 hold the input list",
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
        "[MAPREC] empty, after the power cycle: SPI 0: number_of_mappings",
        "[MAPREC] empty, after the power cycle: SPI 0: the mappings are the expected list",
        "[MAPREC] empty, after the power cycle: SPO 0: number_of_mappings",
        "[MAPREC] empty, after the power cycle: SPO 0: the mappings are the expected list",
        "[MAPREC] empty, after the power cycle: capture RAM keys 0..7 hold the output list",
        "[MAPREC] empty, after the power cycle: render RAM keys 2..9 hold the input list",
        "[MAPREC] expiry at the last beat, on the deadline clock: SPI 0: number_of_mappings",
        "[MAPREC] expiry at the last beat, on the deadline clock: SPI 0: the mappings are the expected list",
        "[MAPREC] expiry at the last beat, on the deadline clock: SPO 0: number_of_mappings",
        "[MAPREC] expiry at the last beat, on the deadline clock: SPO 0: the mappings are the expected list",
        "[MAPREC] expiry at the last beat, on the deadline clock: capture RAM keys 0..7 hold the output list",
        "[MAPREC] expiry at the last beat, on the deadline clock: render RAM keys 2..9 hold the input list",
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
        "[MAPREC] expiry at the last byte's accept, one clock late: render RAM keys 2..9 hold the input list",
        "[MAPREC] expiry at the last byte's accept, one clock late: the abandoned write holds the device face, so "
        "no later attempt is granted, and the third gives the record up with the alarm",
        "[MAPREC] expiry at the last byte's accept, one clock late: the deadline clock's edge took the writer to "
        "its back-off with the abort, and its last byte was never taken",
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
        "[MAPREC] expiry at the record's last byte, one clock late: the record is written again 500 ms or more "
        "after the deadline clock, with the new list and no alarm",
        "[MAPREC] expiry at the record's last byte, one clock late: the wait expired more than 1,000 ms after the "
        "last byte accepted, and within the millisecond after",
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
        "[MAPREC] failing writes: PP_STAT[4], the alarm, is raised",
        "[MAPREC] failing writes: REMOVE one SPI 0 mapping SUCCESS",
        "[MAPREC] failing writes: the attempts are at least 500 ms apart",
        "[MAPREC] failing writes: three attempts, then no more",
        "[MAPREC] held GET: answered with the restored list",
        "[MAPREC] held SET_STREAM_FORMAT: SPI 0: number_of_mappings",
        "[MAPREC] held SET_STREAM_FORMAT: SPI 0: the mappings are the expected list",
        "[MAPREC] hole, input: SPO 0: number_of_mappings",
        "[MAPREC] hole, input: SPO 0: the mappings are the expected list",
        "[MAPREC] hole, input: capture RAM keys 0..7 hold the output list",
        "[MAPREC] hole, output: SPI 0: number_of_mappings",
        "[MAPREC] hole, output: SPI 0: the mappings are the expected list",
        "[MAPREC] hole, output: render RAM keys 2..9 hold the input list",
        "[MAPREC] legal maximum: SPI 0: the mappings are the expected list",
        "[MAPREC] legal maximum: SPO 0: the mappings are the expected list",
        "[MAPREC] legal maximum: capture RAM keys 0..7 hold the output list",
        "[MAPREC] legal maximum: render RAM keys 2..9 hold the input list",
        "[MAPREC] put-back: SPO 0: number_of_mappings",
        "[MAPREC] put-back: SPO 0: the mappings are the expected list",
        "[MAPREC] put-back: capture RAM keys 0..7 hold the output list",
        "[MAPREC] range, input cluster: SPO 0: number_of_mappings",
        "[MAPREC] range, input cluster: SPO 0: the mappings are the expected list",
        "[MAPREC] range, input cluster: capture RAM keys 0..7 hold the output list",
        "[MAPREC] range, input stream channel: SPO 0: number_of_mappings",
        "[MAPREC] range, input stream channel: SPO 0: the mappings are the expected list",
        "[MAPREC] range, input stream channel: capture RAM keys 0..7 hold the output list",
        "[MAPREC] range, output cluster: SPI 0: number_of_mappings",
        "[MAPREC] range, output cluster: SPI 0: the mappings are the expected list",
        "[MAPREC] range, output cluster: render RAM keys 2..9 hold the input list",
        "[MAPREC] range, output stream: SPI 0: number_of_mappings",
        "[MAPREC] range, output stream: SPI 0: the mappings are the expected list",
        "[MAPREC] range, output stream: render RAM keys 2..9 hold the input list",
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
        "[MAPREC] saved, after the power cycle: SPI 0: number_of_mappings",
        "[MAPREC] saved, after the power cycle: SPI 0: the mappings are the expected list",
        "[MAPREC] saved, after the power cycle: SPO 0: number_of_mappings",
        "[MAPREC] saved, after the power cycle: SPO 0: the mappings are the expected list",
        "[MAPREC] saved, after the power cycle: capture RAM keys 0..7 hold the output list",
        "[MAPREC] saved, after the power cycle: render RAM keys 2..9 hold the input list",
        "[MAPREC] saved: ADD the SPI 0 list SUCCESS",
        "[MAPREC] saved: ADD the SPO 0 list SUCCESS",
        "[MAPREC] saved: the window holds the codec's records and the pend has fallen",
        "[MAPREC] saved: the write waited out the 500 ms first-dirty window",
        "[MAPREC] shared face: REMOVE one SPI 0 mapping SUCCESS",
        "[MAPREC] shared face: both writers' records are in the window",
        "[MAPREC] shared face: the map writer asked while the processor's command held the device",
        "[MAPREC] taint, after the power cycle: SPI 0: number_of_mappings",
        "[MAPREC] taint, after the power cycle: SPI 0: the mappings are the expected list",
        "[MAPREC] taint, after the power cycle: SPO 0: number_of_mappings",
        "[MAPREC] taint, after the power cycle: SPO 0: the mappings are the expected list",
        "[MAPREC] taint, after the power cycle: capture RAM keys 0..7 hold the output list",
        "[MAPREC] taint, after the power cycle: render RAM keys 2..9 hold the input list",
        "[MAPREC] taint: REMOVE the first SPI 0 mapping SUCCESS",
        "[MAPREC] taint: REMOVE the second while the record is written SUCCESS",
        "[MAPREC] taint: the second change landed after the latch",
        "[MAPREC] taint: the window ends on the final list",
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
        "[MAPREC] three writes ended by expiry: the record dirty without the alarm to the give-up's edge, then "
        "the alarm with nothing dirty, on every clock",
        "[MAPREC] three writes ended by expiry: three attempts, each ended by its expiry, then the alarm and no "
        "fourth",
        "[MAPREC] torn input record: SPO 0: number_of_mappings",
        "[MAPREC] torn input record: SPO 0: the mappings are the expected list",
        "[MAPREC] torn input record: capture RAM keys 0..7 hold the output list",
        "[MAPREC] unchanged: the same SPI 0 ADD again SUCCESS",
        "[MAPREC] wrong id, input: SPO 0: number_of_mappings",
        "[MAPREC] wrong id, input: SPO 0: the mappings are the expected list",
        "[MAPREC] wrong id, input: capture RAM keys 0..7 hold the output list",
        "[MAPREC] wrong id, output: SPI 0: number_of_mappings",
        "[MAPREC] wrong id, output: SPI 0: the mappings are the expected list",
        "[MAPREC] wrong id, output: render RAM keys 2..9 hold the input list",
        "[MAPREC] wrong layout, input: SPO 0: number_of_mappings",
        "[MAPREC] wrong layout, input: SPO 0: the mappings are the expected list",
        "[MAPREC] wrong layout, input: capture RAM keys 0..7 hold the output list",
        "[MAPREC] wrong layout, output: SPI 0: number_of_mappings",
        "[MAPREC] wrong layout, output: SPI 0: the mappings are the expected list",
        "[MAPREC] wrong layout, output: render RAM keys 2..9 hold the input list",
    ),
    # row 25, 18 failure(s)
    "a restore write counts as a change": (
        "[MAPREC] a change on the give-up clock, an input change: that clock's edge leaves the input record "
        "dirty, and no other, and raises the alarm",
        "[MAPREC] empty: the write waited out the 500 ms first-dirty window",
        "[MAPREC] expiry at the last byte's accept, on the deadline clock: its edge took the last byte's accept "
        "as progress, to the wait on its done with no abort, the record still dirty and no alarm",
        "[MAPREC] expiry at the last byte's accept, one clock late: the abandoned write holds the device face, so "
        "no later attempt is granted, and the third gives the record up with the alarm",
        "[MAPREC] expiry at the record's last byte, on the deadline clock: its edge took the done as progress, to "
        "service with no abort, the record clean and no alarm",
        "[MAPREC] failing writes, clock by clock: pend without the alarm to the second clock after the third "
        "error, then the alarm without the pend on every clock",
        "[MAPREC] failing writes, clock by clock: the alarm reaches the backend on the clock the pend falls",
        "[MAPREC] failing writes, clock by clock: the input record alone is dirty to the second clock after the "
        "third error, then none, on every clock",
        "[MAPREC] reset inside the restore, a reset set's take-down requested: no record is dirty, pending or "
        "written, and the window keeps its bytes",
        "[MAPREC] reset inside the restore, the input record's ADD requested: no record is dirty, pending or "
        "written, and the window keeps its bytes",
        "[MAPREC] reset inside the restore, the input record's read, a burst in flight: no record is dirty, "
        "pending or written, and the window keeps its bytes",
        "[MAPREC] reset inside the restore, the output record's request, not yet granted: no record is dirty, "
        "pending or written, and the window keeps its bytes",
        "[MAPREC] saved: the restore itself writes no record",
        "[MAPREC] saved: the write waited out the 500 ms first-dirty window",
        "[MAPREC] silent memory, late answer: a later change reaches the window",
        "[MAPREC] three writes ended by expiry: no abandoned write's done reached the engine",
        "[MAPREC] three writes ended by expiry: the record dirty without the alarm to the give-up's edge, then "
        "the alarm with nothing dirty, on every clock",
        "[VOLATILE] premise: the cut lands inside the processor's debounce: the window still holds the saved set",
    ),
    # row 26, 9 failure(s)
    "a change after the latch does not taint the write": (
        "[MAPREC] edit at the output record's write completion: every try writes the output record twice, for the "
        "REMOVE and the ADD",
        "[MAPREC] edit at the output record's write completion: the window ends on its lists after every try",
        "[MAPREC] edit at write completion: every try writes the input record twice, for the REMOVE and the ADD",
        "[MAPREC] edit at write completion: the window ends on the saved list after every try",
        "[MAPREC] taint, after the power cycle: SPI 0: number_of_mappings",
        "[MAPREC] taint, after the power cycle: SPI 0: the mappings are the expected list",
        "[MAPREC] taint, after the power cycle: render RAM keys 2..9 hold the input list",
        "[MAPREC] taint: the second change landed after the latch",
        "[MAPREC] taint: the window ends on the final list",
    ),
    # row 27, 14 failure(s)
    "a fourth attempt follows the third failure": (
        "[MAPREC] a change on the give-up clock, an input change: that clock's edge leaves the input record "
        "dirty, and no other, and raises the alarm",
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
        "[MAPREC] a change on the output record's give-up clock: that clock's edge leaves the output record "
        "dirty, and no other, and raises the alarm",
        "[MAPREC] expiry at the last byte's accept, one clock late: the abandoned write holds the device face, so "
        "no later attempt is granted, and the third gives the record up with the alarm",
        "[MAPREC] failing writes, clock by clock: pend without the alarm to the second clock after the third "
        "error, then the alarm without the pend on every clock",
        "[MAPREC] failing writes, clock by clock: the input record alone is dirty to the second clock after the "
        "third error, then none, on every clock",
        "[MAPREC] failing writes, clock by clock: three attempts, then the alarm",
        "[MAPREC] failing writes: three attempts, then no more",
        "[MAPREC] three writes ended by expiry: the record dirty without the alarm to the give-up's edge, then "
        "the alarm with nothing dirty, on every clock",
        "[MAPREC] three writes ended by expiry: three attempts, each ended by its expiry, then the alarm and no "
        "fourth",
    ),
    # row 28, 23 failure(s)
    "no backoff between attempts": (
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
        "[MAPREC] expiry at the record's last byte, one clock late: the record is written again 500 ms or more "
        "after the deadline clock, with the new list and no alarm",
        "[MAPREC] failing writes: the attempts are at least 500 ms apart",
        "[MAPREC] three writes ended by expiry: each next attempt 500 ms or more after the last expiry",
    ),
    # row 29, 11 failure(s)
    "the last failed attempt raises no alarm": (
        "[MAPREC] a change on the give-up clock, an input change: that clock's edge leaves the input record "
        "dirty, and no other, and raises the alarm",
        "[MAPREC] a change on the give-up clock: that clock's edge leaves the output record dirty, and no other, "
        "and raises the alarm",
        "[MAPREC] a change on the output record's give-up clock, an input change: that clock's edge leaves the "
        "input record dirty, and no other, and raises the alarm",
        "[MAPREC] a change on the output record's give-up clock: that clock's edge leaves the output record "
        "dirty, and no other, and raises the alarm",
        "[MAPREC] expiry at the last byte's accept, one clock late: the abandoned write holds the device face, so "
        "no later attempt is granted, and the third gives the record up with the alarm",
        "[MAPREC] failing writes, clock by clock: pend without the alarm to the second clock after the third "
        "error, then the alarm without the pend on every clock",
        "[MAPREC] failing writes, clock by clock: the alarm reaches the backend on the clock the pend falls",
        "[MAPREC] failing writes, clock by clock: three attempts, then the alarm",
        "[MAPREC] failing writes: PP_STAT[4], the alarm, is raised",
        "[MAPREC] three writes ended by expiry: the record dirty without the alarm to the give-up's edge, then "
        "the alarm with nothing dirty, on every clock",
        "[MAPREC] three writes ended by expiry: three attempts, each ended by its expiry, then the alarm and no "
        "fourth",
    ),
    # row 67, 18 failure(s)
    "the walk's edit request survives a reset": (
        "[MAPREC] edit at write completion: an ADD's change landed on the clock its record's write completed "
        "(premise)",
        "[MAPREC] edit at write completion: every REMOVE's write held on its last byte (premise)",
        "[MAPREC] edit at write completion: every try writes the input record twice, for the REMOVE and the ADD",
        "[MAPREC] edit at write completion: that clock's edge leaves the input record dirty, and no other",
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
    ),
    # row 68, 127 failure(s)
    "the walk's record request survives a reset": (
        "[BOOT] PP_STAT the restore walk sequenced (done 1, CLOSED 0)",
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
        "[MAPREC] expiry at the last byte's accept, one clock late: render RAM keys 2..9 hold the input list",
        "[MAPREC] expiry at the last byte's accept, one clock late: the abandoned write holds the device face, so "
        "no later attempt is granted, and the third gives the record up with the alarm",
        "[MAPREC] expiry at the last byte's accept, one clock late: the deadline clock's edge took the writer to "
        "its back-off with the abort, and its last byte was never taken",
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
        "[MAPREC] expiry at the record's last byte, one clock late: the record is written again 500 ms or more "
        "after the deadline clock, with the new list and no alarm",
        "[MAPREC] expiry at the record's last byte, one clock late: the wait expired more than 1,000 ms after the "
        "last byte accepted, and within the millisecond after",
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
        "[MAPREC] three writes ended by expiry: the record dirty without the alarm to the give-up's edge, then "
        "the alarm with nothing dirty, on every clock",
        "[MAPREC] three writes ended by expiry: three attempts, each ended by its expiry, then the alarm and no "
        "fourth",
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
        "[MAPREC] reset inside the restore, then a boot with no map restore: a controller's REMOVE is SUCCESS and "
        "empties its input key",
        "[MAPREC] reset inside the restore, then a boot with no map restore: the walk never took the edit face",
    ),
    # row 70, 1 failure(s)
    "the edit server's open transaction survives a reset": (
        "[MAPREC] reset inside the restore, then a boot with no map restore: the CSR writer reaches the input "
        "store",
    ),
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
    # row 72, 10 failure(s)
    "a byte on the deadline's clock does not hold the deadline off": (
        "[MAPREC] expiry at the last beat, on the deadline clock: PP_STAT fail 0",
        "[MAPREC] expiry at the last beat, on the deadline clock: SPI 0: number_of_mappings",
        "[MAPREC] expiry at the last beat, on the deadline clock: SPI 0: the mappings are the expected list",
        "[MAPREC] expiry at the last beat, on the deadline clock: SPO 0: number_of_mappings",
        "[MAPREC] expiry at the last beat, on the deadline clock: SPO 0: the mappings are the expected list",
        "[MAPREC] expiry at the last beat, on the deadline clock: capture RAM keys 0..7 hold the output list",
        "[MAPREC] expiry at the last beat, on the deadline clock: render RAM keys 2..9 hold the input list",
        "[MAPREC] expiry at the last byte's accept, on the deadline clock: its edge took the last byte's accept "
        "as progress, to the wait on its done with no abort, the record still dirty and no alarm",
        "[MAPREC] expiry at the last byte's accept, on the deadline clock: the last byte's accept is progress, so "
        "no abort, one write of the new list and no alarm",
        "[MAPREC] expiry at the last byte's accept, on the deadline clock: the wait never expired",
    ),
    # row 73, 24 failure(s)
    "the restore's wait expires a millisecond early": (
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
    # row 74, 8 failure(s)
    "the restore's wait expires a millisecond late": (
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
        "[MAPREC] expiry at the last byte's accept, one clock late: the abandoned write holds the device face, so "
        "no later attempt is granted, and the third gives the record up with the alarm",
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
    # row 82, 16 failure(s)
    "a completed restore marks the output record dirty": (
        "[MAPREC] a change on the give-up clock, an input change: that clock's edge leaves the input record "
        "dirty, and no other, and raises the alarm",
        "[MAPREC] empty: the write waited out the 500 ms first-dirty window",
        "[MAPREC] expiry at the last byte's accept, on the deadline clock: its edge took the last byte's accept "
        "as progress, to the wait on its done with no abort, the record still dirty and no alarm",
        "[MAPREC] expiry at the last byte's accept, one clock late: the abandoned write holds the device face, so "
        "no later attempt is granted, and the third gives the record up with the alarm",
        "[MAPREC] expiry at the record's last byte, on the deadline clock: its edge took the done as progress, to "
        "service with no abort, the record clean and no alarm",
        "[MAPREC] failing writes, clock by clock: pend without the alarm to the second clock after the third "
        "error, then the alarm without the pend on every clock",
        "[MAPREC] failing writes, clock by clock: the alarm reaches the backend on the clock the pend falls",
        "[MAPREC] failing writes, clock by clock: the input record alone is dirty to the second clock after the "
        "third error, then none, on every clock",
        "[MAPREC] reset inside the restore, a reset set's take-down requested: no record is dirty, pending or "
        "written, and the window keeps its bytes",
        "[MAPREC] reset inside the restore, the input record's ADD requested: no record is dirty, pending or "
        "written, and the window keeps its bytes",
        "[MAPREC] reset inside the restore, the input record's read, a burst in flight: no record is dirty, "
        "pending or written, and the window keeps its bytes",
        "[MAPREC] reset inside the restore, the output record's request, not yet granted: no record is dirty, "
        "pending or written, and the window keeps its bytes",
        "[MAPREC] saved: the write waited out the 500 ms first-dirty window",
        "[MAPREC] three writes ended by expiry: no abandoned write's done reached the engine",
        "[MAPREC] three writes ended by expiry: the record dirty without the alarm to the give-up's edge, then "
        "the alarm with nothing dirty, on every clock",
        "[VOLATILE] premise: the cut lands inside the processor's debounce: the window still holds the saved set",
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
        "[MAPREC] expiry at the last byte's accept, one clock late: the abandoned write holds the device face, so "
        "no later attempt is granted, and the third gives the record up with the alarm",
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
    # row 88, 1 failure(s)
    "a boot with nothing to restore takes the edit face for a clock": (
        "[MAPREC] reset inside the restore, then a boot with no map restore: the walk never took the edit face",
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
    # row 90, 1 failure(s)
    "a reset gives the walk the edit face for its first clock": (
        "[MAPREC] reset inside the restore, then a boot with no map restore: the walk never took the edit face",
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
    # row 94, 15 failure(s)
    "the writer's wait expires a millisecond early": (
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
    # row 95, 6 failure(s)
    "the writer's expiry does not abandon the write": (
        "[MAPREC] expiry at the record's last byte, one clock late: the deadline clock's edge took the writer to "
        "its back-off with the abort, and the done reached it on the next clock",
        "[MAPREC] expiry at the record's last byte, one clock late: the wait expired more than 1,000 ms after the "
        "last byte accepted, and within the millisecond after",
        "[MAPREC] three writes ended by expiry: each expiry on the deadline clock of its own write's last byte",
        "[MAPREC] three writes ended by expiry: each next attempt 500 ms or more after the last expiry",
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
    # row 98, 1 failure(s)
    "the second expiry raises the alarm": (
        "[MAPREC] three writes ended by expiry: the record dirty without the alarm to the give-up's edge, then "
        "the alarm with nothing dirty, on every clock",
    ),
    # row 99, 5 failure(s)
    "the writer's bound grows by 300 ms after a failure": (
        "[MAPREC] three writes ended by expiry: each expiry on the deadline clock of its own write's last byte",
        "[MAPREC] three writes ended by expiry: each held lane answered after its expiry and drained before the "
        "next attempt",
        "[MAPREC] three writes ended by expiry: no abandoned write's done reached the engine",
        "[MAPREC] three writes ended by expiry: the record dirty without the alarm to the give-up's edge, then "
        "the alarm with nothing dirty, on every clock",
        "[MAPREC] three writes ended by expiry: three attempts, each ended by its expiry, then the alarm and no "
        "fourth",
    ),
    # row 100, 2 failure(s)
    "a failure rotates the dirty bits onto another record": (
        "[MAPREC] failing writes, clock by clock: the input record alone is dirty to the second clock after the "
        "third error, then none, on every clock",
        "[MAPREC] three writes ended by expiry: the record dirty without the alarm to the give-up's edge, then "
        "the alarm with nothing dirty, on every clock",
    ),
    # row 101, 16 failure(s)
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
        "[MAPREC] expiry at the record's last byte, one clock late: the record is written again 500 ms or more "
        "after the deadline clock, with the new list and no alarm",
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
}
