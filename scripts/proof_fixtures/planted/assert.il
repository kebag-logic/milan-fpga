# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
# plants: a formal assertion cell, which sv-elab at its pin does not make
# fires: select -assert-none t:$print t:$check t:$assert t:$assume t:$cover t:$live t:$fair
module \p
  wire width 4 input 1 \a
  wire width 4 output 2 \y
  connect \y \a
  cell $assert \claim
    connect \A 1'1
    connect \EN 1'1
  end
end
