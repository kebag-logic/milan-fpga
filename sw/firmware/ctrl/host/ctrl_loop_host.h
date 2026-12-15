// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// ctrl_loop_host.h - THE HOST PLATFORM's shape (#983): the figures ctrl_loop.h
// states per shape (THE SHAPES), for a build that runs this firmware as a host
// program on the mailbox model (mbx_model.c) at the descriptor-only host
// profile's shape (endstation_builder.py HOST_TARGET, configs/host). Such a
// build defines CTRL_HOST_PLATFORM, which no image of this repository does.
// ctrl_loop.h includes this header in place of THE SHAPES, and only for that
// build at that shape, so the FPGA table and its readers (shape_costs.py) never
// see these rows.
//
// The shape is one interface, one talker source (an AAF STREAM_OUTPUT) and two
// listener sinks (an AAF and a CRF STREAM_INPUT).
// Its figures are a STATED HOST SCHEDULING PROFILE, not a measurement of the
// host. Each but the budgets below is 1x1/1if's (CTRL_LOOP_QUEUED_MS its
// 135 ms, as that row restates it for #977), measured on the RV32 at 100
// cycles a microsecond with one talker source more (the CRF output) over the
// same two sinks: this
// shape has one SRP Talker declaration fewer to build and one STREAM_OUTPUT
// fewer to notify for. The host platform states that it serves the loop from
// one thread, at a real-time priority below only its time owner's, on a CPU
// that runs this code at least as fast as that RV32, and it holds these
// figures as the loop's budgets on its microsecond clock. Two things are not
// measured by any harness here and are not claimed: the costs that follow the
// descriptor set rather than the streams, and the preemption of that thread,
// on which the millisecond bounds (CTRL_LOOP_QUEUED_MS, CTRL_LOOP_TX_MS) rest.
//
// The figures THE SHAPES gained after this shape was first stated (#977: the
// pass of a record THE DRAIN takes alone, a Talker registration's charge, and
// the registration's two follow-ups each in a slice of their own) are
// BUDGETS, not measurements of the host or of any image at this shape: each
// is the 8x8/1if row's (one interface, nine sources, nine sinks), a superset
// of 1x1/1if's, which the host holds its loop to as it holds the figures
// above.
//   CTRL_LOOP_ALONE_US       1,840 us (BUDGET; 1x1/1if states 925)
//   CTRL_LOOP_SRP_REG_US       125 us (BUDGET; 1x1/1if states 110)
//   CTRL_LOOP_SETTLE_ALONE       1    (BUDGET; 1x1/1if states 1)
//   CTRL_LOOP_DECLARE_ALONE      1    (BUDGET; 1x1/1if states 0)
// Gate 41 (sw/builder/test_builder.py) holds every other figure to the
// 1x1/1if row and each budget to the 8x8/1if row, and to no less than
// 1x1/1if's.
#ifndef CTRL_LOOP_HOST_H
#define CTRL_LOOP_HOST_H

#if !defined(CTRL_HOST_PLATFORM) || !defined(CTRL_LOOP_SHAPE)
#error "ctrl_loop_host.h: the host platform's shape is for a CTRL_HOST_PLATFORM build, through ctrl_loop.h"
#elif !CTRL_LOOP_SHAPE(1u, 1u, 2u)
#error "ctrl_loop_host.h: the host platform's shape is (1, 1, 2) alone"
#endif

#define CTRL_LOOP_SLICE_US 950u
#define CTRL_LOOP_BUILD_PASS_US 1010u
#define CTRL_LOOP_BUILD_ONE_PASS_US 735u
#define CTRL_LOOP_SRP_UNIT_US 285u
#define CTRL_LOOP_RETRY_COLD_US 85u
#define CTRL_LOOP_RETRY_ATTEMPT_US 34u
#define CTRL_LOOP_QUEUED_MS 135u
#define CTRL_LOOP_TX_MS 35u
// The budgets (8x8/1if's figures; above).
#define CTRL_LOOP_ALONE_US 1840u
#define CTRL_LOOP_SRP_REG_US 125u
#define CTRL_LOOP_SETTLE_ALONE 1u
#define CTRL_LOOP_DECLARE_ALONE 1u

#endif // CTRL_LOOP_HOST_H
