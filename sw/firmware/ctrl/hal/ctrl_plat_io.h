// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// ctrl_plat_io.h - the CSR and discovery port: the bus accesses to the devices
// beside the mailbox (#665, #1098). The boot, the PHY poll and the reload go
// through it; a back end's console may use it too, as the soft core's does.
//
// Two calls, as mbx_hal.h is for the mailbox: one 32-bit load or store at a
// bus address. Each back end implements them; the host tests answer them with
// a register file. Every access the shared program makes to those devices goes
// through here, so a test sees each one, in order.

#ifndef CTRL_PLAT_IO_H
#define CTRL_PLAT_IO_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

uint32_t ctrl_plat_io_read32(uintptr_t address);
void ctrl_plat_io_write32(uintptr_t address, uint32_t value);

#ifdef __cplusplus
}
#endif

#endif // CTRL_PLAT_IO_H
