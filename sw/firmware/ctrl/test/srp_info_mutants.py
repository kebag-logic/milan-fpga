# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Planted defects of what SRP holds for GET_STREAM_INFO (#1006; Milan v1.2 5.4.2.10.1 and 5.4.2.10.2): a sink's
registered Talker attributes, each kind's AccumulatedLatency and a Talker Failed's FailureInformation (IEEE
802.1Q-2018 35.2.2.8), and the FailureInformation of the Talker Failed a source declares.

srp_mutants.py plants them with the rest of its table: each must fail its named observable, never only a build.
"""
from __future__ import annotations

from typing import Callable, TypeVar

T = TypeVar("T")

SINK = "SrpEarlyTalker.ASinkHoldsItsRegistrationsLatencyAndFailure"
SOURCE = "Talker.ATalkerFailedDeclaredIsItsSourcesFailureInformation"
#: keep_registration's Talker Advertise branch, which the registrar walk a binding owes runs too (#969)
ADVERTISE = "        s->advertise_latency = v->accumulated_latency;\n"
#: keep_registration's Talker Failed branch
FAILED = "        s->failed_latency = v->accumulated_latency;\n"
#: declare_sources: a withdrawal's cleared failure, and a successful join's recorded one
CLEARED = "                memset(i->sources[n].failure_info,0,SRP_FAILURE_BYTES);\n"
RECORDED = "                memcpy(i->sources[n].failure_info,value.failure_info,SRP_FAILURE_BYTES);\n"


def defects(kind: Callable[..., T]) -> tuple[T, ...]:
    """Every defect of the GET_STREAM_INFO values SRP holds, built with srp_mutants.Defect."""
    return (
        # a Talker Advertise's latency kept nowhere: a registration kept before the binding leaves it unset
        kind("info-advertise-latency-never-kept", SINK, ADVERTISE, "        (void)v;\n",
             "a binding takes the accumulated latency of a Talker kept before it"),
        # one latency for both kinds: a Talker Failed overwrites the Advertise's
        kind("info-failed-overwrites-the-advertise-latency", SINK, FAILED,
             FAILED + "        s->advertise_latency = v->accumulated_latency;\n",
             "a Talker Failed leaves the Advertise's latency as it was"),
        # a withdrawn Talker Failed keeps its failure, so its STREAM_OUTPUT still shows MSRP_FAILURE_VALID
        kind("info-source-failure-kept-at-withdrawal", SOURCE, CLEARED, "",
             "a withdrawn Talker Failed leaves no failure", suite="srp_talker.cpp"),
        # the declaration's failure is never recorded
        kind("info-source-failure-never-recorded", SOURCE, RECORDED, "",
             "a source declaring Talker Failed holds its bridge ID and code", suite="srp_talker.cpp"),
    )
