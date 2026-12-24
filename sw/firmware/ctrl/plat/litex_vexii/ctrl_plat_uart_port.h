// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// ctrl_plat_uart_port.h - the console and log sink (hal/ctrl_plat_uart.h) on
// the soft-core SoC's UART (#1098).
//
// The UART is LiteX's (litex/soc/cores/uart.py), polled, its four registers'
// addresses from the SoC's csr.csv (ctrl_plat_gen.py): a byte is read from
// RXTX while RXEMPTY is clear and released by writing the RX event bit to
// EV_PENDING, the FIFO's pop when the UART is built without rx_fifo_rx_we
// (the generator refuses a csr.csv that says otherwise); a byte is written to
// RXTX while TXFULL is clear. Each register is a word on the CSR port
// (hal/ctrl_plat_io.h).

#ifndef CTRL_PLAT_UART_PORT_H
#define CTRL_PLAT_UART_PORT_H

#include <stdbool.h>
#include <stdint.h>

#include "../../hal/ctrl_plat_io.h"

#ifdef __cplusplus
extern "C" {
#endif

#define CTRL_PLAT_UART_EV_RX 0x2u     // EV_PENDING's RX event bit

// The UART's registers, by bus address.
struct ctrl_plat_uart {
	uintptr_t rxtx;
	uintptr_t txfull;
	uintptr_t rxempty;
	uintptr_t ev_pending;
};

static inline bool ctrl_plat_uart_empty(const struct ctrl_plat_uart *uart)
{
	return ctrl_plat_io_read32(uart->rxempty) != 0u;
}

static inline uint8_t ctrl_plat_uart_take(const struct ctrl_plat_uart *uart)
{
	const uint8_t byte = (uint8_t)ctrl_plat_io_read32(uart->rxtx);
	ctrl_plat_io_write32(uart->ev_pending, CTRL_PLAT_UART_EV_RX);
	return byte;
}

static inline bool ctrl_plat_uart_full(const struct ctrl_plat_uart *uart)
{
	return ctrl_plat_io_read32(uart->txfull) != 0u;
}

static inline void ctrl_plat_uart_put(const struct ctrl_plat_uart *uart, uint8_t byte)
{
	ctrl_plat_io_write32(uart->rxtx, byte);
}

#ifdef __cplusplus
}
#endif

#endif // CTRL_PLAT_UART_PORT_H
