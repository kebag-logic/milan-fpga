# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
# plants: a power-up value on a register's output wire
# fires: select -assert-none w:* a:init %i
module \p
  wire input 1 \clk
  wire width 4 input 2 \a
  attribute \init 4'0001
  wire width 4 output 3 \y
  cell $dff \r
    parameter \CLK_POLARITY 1
    parameter \WIDTH 4
    connect \CLK \clk
    connect \D \a
    connect \Q \y
  end
end
