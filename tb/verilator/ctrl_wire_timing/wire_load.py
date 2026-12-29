# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The wire-timing grader's load (#665, #868): the bursts a run was asked for against the ones its log holds.

The run's stimulus is the plan (Plan): the loads its steps offer, one
burst right before each draw's bind and AEM command, the loads its timer
slots' arms offer, and every record of each load. A run without load must show
none. What an offer must hold is made from the plan, never from the model's
own count: each interface's frames in their order, byte for byte, an echo's
from that interface's newest ANNOUNCE, and one skipped for each echo of an
interface that has sent none (Offer.due). Each load, by name, three counts
kept apart: what was queued (each LOAD line: an offer queued by a script step
or by a timer slot's arm, the armed trigger, with its frames and the echoes
skipped), what was delivered (the offers and frames, by their tag
load-<name>-<n>, that reached the MAC or the bench's KL_mbx boundary inside
the run), and, for a triggered load, the expiries met: its arm expired, and
its whole burst was in, on every interface, inside its window: from the plan's
lead before the expiry to the expiry. Findings: an offer that queued or skipped
another number than its definition gives, or whose frames are others or began
before the offer did; a burst not whole DRAIN_MS after it began; a step's
burst that was not offered, not in before its draw's command had ended, or
that came more than STEP_LEAD_MS before it; offers of a triggered load that
are not one at each arm of its slot, or that begin at another cycle than the
plan's lead before their own arm's deadline (at the arm when it is nearer);
an arm made at least that lead before its deadline that expired without its
burst in; and a triggered load that met no expiry at all. A burst whose arm
was cancelled, or whose deadline the log does not reach, is counted apart.
Every frame received is a draw's (four a draw) or a delivered load frame:
their sum must be the model's own count (SUMMARY rx_frames and bench_rx). An
echo is skipped only while its interface has sent no ANNOUNCE; one skipped
after is a finding.
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from wire_log import (  # noqa: E402  the log, read
    AECP_TAG, BIND_TAG, DRAIN_MS, STAMP_SLACK, Clock, Log, Offer, Plan, Wire, arms, expiries, summary_count)

#: How long before its draw's command a step's burst may have begun, in ms.
STEP_LEAD_MS = 1
#: The frames each draw sends at the MAC: its bind, its unbind, its AEM command and the talker's answer.
FRAMES_PER_DRAW = 4


def step_burst(log: Log, offer: Offer, k: int, last: int, per_ms: int) -> str | None:
    """What is wrong with the time of a step's k-th burst, its last beat in at `last`: it must be in before its draw's
    command has ended, and have begun right before it."""
    tag = {'acmp': BIND_TAG, 'aecp': AECP_TAG}[offer.name]
    command = next((w for w in log.rx if w.tag.startswith(tag) and w.tag.endswith(f'-{k}')), None)
    if command is None or last > command.last:
        return "it was not in before its draw's command ended"
    if offer.begin < command.first - STEP_LEAD_MS * per_ms:
        return f"it began more than {STEP_LEAD_MS} ms before its draw's command"
    return None


def burst(log: Log, findings: list[str], offer: Offer, k: int, plan: Plan, drained: int) -> list[Wire] | None:
    """The frames received of the k-th offer of a load when they are its whole burst (None when they are not), each
    held to what its definition gives (see the module's docstring); a burst that began before `drained` must be
    whole."""
    name = f'LOAD: offer {k} of load {offer.name}'
    want, skipped = offer.due(plan.records[offer.name])
    count = sum(map(len, want))
    if (offer.frames, offer.skipped, offer.skipped_on) != (count, sum(skipped), skipped):
        findings.append(f'{name}: it queued {offer.frames} frames and skipped {offer.skipped_on} echoes, its stimulus '
                        f'gives {count} and {skipped}')
    got = log.received.get(f'load-{offer.name}-{k}', [])
    if len(got) > count:
        findings.append(f'LOAD: {len(got)} frames of offer {k} of load {offer.name} were received, {count} were queued')
    elif len(got) < count and offer.begin < drained:
        findings.append(f'{name}: {len(got)} of its {count} frames were received')
    for interface, frames in enumerate(want):
        own = [w.data for w in got if w.interface == interface]
        if own != frames[:len(own)]:
            findings.append(f"{name}: a frame received on interface {interface} is not the one its stimulus gives")
    if any(w.first < offer.begin for w in got):
        findings.append(f'{name}: a frame was received before cycle {offer.begin}, where it begins')
    return got if len(got) == count else None


def deadline_burst(offer: Offer, whole: list[Wire] | None, window: tuple[int, int | None], lead: int,
                   findings: list[str]) -> dict[str, int]:
    """A triggered burst's counts: its arm expired with the whole burst in inside its window, from its begin to its
    expiry (expiries_met), expired sooner than the lead after the arm (short_arms), or never expired inside the log
    (unfired_arms); one that begins elsewhere, or that had its lead and missed its expiry, is a finding."""
    begin, due = window
    placed = abs(offer.begin - begin) <= STAMP_SLACK
    if not placed:
        findings.append(f'LOAD: the burst of load {offer.name} queued at cycle {offer.at} begins at cycle '
                        f"{offer.begin}, its own arm's deadline puts it at {begin}")
    if due is None:
        return dict(unfired_arms=1)
    met = whole is not None and max(w.last for w in whole) <= due
    short = due - offer.at < lead
    if not met and not short:
        findings.append(f'LOAD: the burst of load {offer.name} for the expiry at cycle {due} was not in before it')
    return dict(expiries_met=int(met and placed), short_arms=int(short))


def loads(log: Log, findings: list[str], draws: int, plan: Plan, per_ms: int) -> dict[str, dict]:
    """Each load's queued, delivered and met counts against the plan (see the module's docstring)."""
    ms = Clock(log)
    lead_of = {name: (slot, lead) for slot, lead, name in plan.triggers}
    fired = {slot: {at: due for at, _, due in expiries(log, slot, ms)} for slot, _, _ in plan.triggers}
    armed = {slot: dict(arms(log, slot)) for slot, _, _ in plan.triggers}
    zero = dict(queued_offers=0, queued_frames=0, skipped=0, armed=0, delivered_offers=0, partial_offers=0,
                delivered_frames=0, expiries_met=0, short_arms=0, unfired_arms=0)
    out: dict[str, dict] = {name: dict(zero) for name in (*plan.steps, *lead_of)}
    queued: dict[str, list[int]] = {name: [] for name in out}
    for offer in log.offers:
        slot, lead = lead_of.get(offer.name, (None, 0))
        if offer.name not in plan.records or offer.trigger != slot:
            findings.append(f'LOAD: an offer of load {offer.name} by {offer.trigger} is not in the run\'s stimulus')
            continue
        k = len(queued[offer.name])
        queued[offer.name].append(offer.at)
        whole = burst(log, findings, offer, k, plan, log.ms[-1][0] - DRAIN_MS * per_ms)
        got = len(log.received.get(f'load-{offer.name}-{k}', []))
        t = out[offer.name]
        for name, n in (('queued_offers', 1), ('queued_frames', offer.frames), ('skipped', offer.skipped),
                        ('delivered_frames', got), ('delivered_offers', whole is not None),
                        ('partial_offers', whole is None and got > 0), ('armed', slot is not None)):
            t[name] += n
        if slot is None:
            wrong = step_burst(log, offer, k, max((w.last for w in whole or ()), default=0), per_ms)
            if wrong:
                findings.append(f'LOAD: offer {k} of load {offer.name}: {wrong}')
        elif offer.at in armed[slot]:
            begin = max(ms.due(armed[slot][offer.at]) - lead, offer.at)
            for name, n in deadline_burst(offer, whole, (begin, fired[slot].get(offer.at)), lead, findings).items():
                t[name] += n
        for interface, skipped in enumerate(offer.skipped_on):
            if skipped and interface in offer.announced:
                findings.append(f'LOAD: {skipped} echoes of load {offer.name} skipped on interface {interface} at '
                                f'cycle {offer.at}, after its first ANNOUNCE left')
    for name, bursts in plan.steps.items():
        if out[name]['queued_offers'] != bursts or bursts != draws:
            findings.append(f"LOAD: {out[name]['queued_offers']} offers of load {name}, its stimulus has {bursts} for "
                            f'{draws} draws')
    for name, (slot, _) in lead_of.items():
        if queued[name] != list(armed[slot]):
            findings.append(f'LOAD: {len(queued[name])} offers of load {name} for {len(armed[slot])} arms of timer '
                            f'slot {slot}, not one at each')
        # an arm nearer than the lead cannot have its burst in: ADP's first draw at 0 ms (Milan v1.2 5.6.3.5.3), one
        # in 4,001, whose next expiry is the advertise timer's, 5 s on. A run of such arms alone shows no load there
        # and says so (short_arms).
        if not out[name]['expiries_met'] and not 0 < len(fired[slot]) == out[name]['short_arms']:
            findings.append(f'LOAD: no expiry of timer slot {slot} met a burst of load {name}')
    delivered = sum(len(last) for tag, last in log.received.items() if tag.startswith('load-'))
    received = summary_count(log, 'rx_frames') + summary_count(log, 'bench_rx')
    if delivered + FRAMES_PER_DRAW * draws != received or len(log.rx) + log.bench_rx != received:
        findings.append(f'LOAD: {delivered} delivered load frames and {FRAMES_PER_DRAW} a draw ({draws} draws) are '
                        f'not the {received} frames the model received (SUMMARY rx_frames + bench_rx), or the log '
                        f'does not carry them all ({len(log.rx) + log.bench_rx})')
    return out
