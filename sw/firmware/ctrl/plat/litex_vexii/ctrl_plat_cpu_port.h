// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// ctrl_plat_cpu_port.h - the control CPU's clock (hal/ctrl_plat_cpu.h) on the
// soft-core SoC (#1098): the split CPU runs on the bus clock
// (milan_soc.CTRL_CPU_CD), the SoC's CONFIG_CLOCK_FREQUENCY.

#ifndef CTRL_PLAT_CPU_PORT_H
#define CTRL_PLAT_CPU_PORT_H

#include <generated/soc.h>

#define CTRL_PLAT_CPU_HZ CONFIG_CLOCK_FREQUENCY

#endif // CTRL_PLAT_CPU_PORT_H
