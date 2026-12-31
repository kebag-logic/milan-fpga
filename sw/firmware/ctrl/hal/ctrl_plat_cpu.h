// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// ctrl_plat_cpu.h - the control CPU's clock, part of the system port (#1098,
// CHI-P01).
//
// CTRL_PLAT_CPU_HZ is the frequency, in hertz, of the clock the control CPU
// runs on: one turn of an empty counted loop takes at least one of its
// cycles. The PHY poll sizes its MDC half period from it before it times
// the turn (ctrl_plat_phy.c, THE BIT). It is a compile-time constant, so the
// back end supplies it in ctrl_plat_cpu_port.h on the include path.

#ifndef CTRL_PLAT_CPU_H
#define CTRL_PLAT_CPU_H

#include "ctrl_plat_cpu_port.h"

#ifndef CTRL_PLAT_CPU_HZ
#error "CTRL_PLAT_CPU_HZ: the back end's ctrl_plat_cpu_port.h defines the control CPU's clock in hertz"
#endif

#endif // CTRL_PLAT_CPU_H
