# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
# plants: two cells driving one output
# fires: check -assert
module \p
  wire width 4 input 1 \a
  wire width 4 input 2 \b
  wire width 4 output 3 \y
  cell $not \first
    parameter \A_SIGNED 0
    parameter \A_WIDTH 4
    parameter \Y_WIDTH 4
    connect \A \a
    connect \Y \y
  end
  cell $not \second
    parameter \A_SIGNED 0
    parameter \A_WIDTH 4
    parameter \Y_WIDTH 4
    connect \A \b
    connect \Y \y
  end
end
