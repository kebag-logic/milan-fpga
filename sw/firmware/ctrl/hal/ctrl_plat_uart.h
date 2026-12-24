// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// ctrl_plat_uart.h - the console and log sink port (#1098, CHI-P01).
//
// The console (ctrl_plat_console.h) is a loop poll and never waits, so the
// sink is four calls on a handle the back end defines, each of which returns
// at once:
//   empty  true while no received byte is waiting;
//   take   the received byte that waits, which the sink then drops; called
//          only after empty answered false;
//   full   true while the sink has no room for another byte;
//   put    hand one byte to the sink; called only after full answered false.
// The handle is struct ctrl_plat_uart, which the boot keeps by value in its
// environment (ctrl_plat.h). No call reaches above this layer (hal/README.md,
// the rules).
//
// The back end supplies ctrl_plat_uart_port.h on the include path. It
// defines struct ctrl_plat_uart and the four calls as static inline
// functions with the signatures declared here, so the compiler checks that a
// back end keeps them.

#ifndef CTRL_PLAT_UART_H
#define CTRL_PLAT_UART_H

#include <stdbool.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

struct ctrl_plat_uart;

static inline bool ctrl_plat_uart_empty(const struct ctrl_plat_uart *uart);
static inline uint8_t ctrl_plat_uart_take(const struct ctrl_plat_uart *uart);
static inline bool ctrl_plat_uart_full(const struct ctrl_plat_uart *uart);
static inline void ctrl_plat_uart_put(const struct ctrl_plat_uart *uart, uint8_t byte);

#ifdef __cplusplus
}
#endif

#include "ctrl_plat_uart_port.h"

#endif // CTRL_PLAT_UART_H
