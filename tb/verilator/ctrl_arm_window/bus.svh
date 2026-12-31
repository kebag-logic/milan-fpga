// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//! The bus's own rule for the beats of a burst: their addresses, and the bits that carry them. The ARM's port places
//! the byte enables by it, and the checks what they expect.
//!
//! Included inside a module.

//! The bus's three kinds of burst, and the address of beat `n` in one of `beats` beats from `addr` on. A beat has
//! 1, 2 or 4 bytes for a `size` of 0, 1 or 2. Only the first beat of a burst may begin between two such places.
localparam logic [1:0] FIXED_C = 2'b00, RISING_C = 2'b01, WRAPPING_C = 2'b10;
function automatic logic [31:0] beat_addr(input logic [31:0] addr, input int beats, input logic [1:0] kind,
                                          input int n, input logic [1:0] size = 2'd2);
  automatic logic [31:0] bytes = 32'd1 << size;       // unsigned like the address, for the divisions
  automatic logic [31:0] whole = bytes * beats;
  case (kind)
    FIXED_C:    return addr;
    WRAPPING_C: return addr / whole * whole + (addr + bytes * n) % whole;
    default:    return n == 0 ? addr : addr / bytes * bytes + bytes * n;
  endcase
endfunction

//! The bits of the bus that carry a beat of this size at this address.
function automatic logic [31:0] lanes(input logic [31:0] addr, input logic [1:0] size);
  automatic logic [31:0] bytes = 32'd1 << size;
  lanes = '0;
  for (int b = addr % 4; b < addr % 4 / bytes * bytes + bytes; b++) lanes[8 * b +: 8] = 8'hFF;
endfunction
