# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
# plants: a gate-level cell, which clk2fflogic leaves and sv-elab does not make
# fires: select -assert-none t:$*dff* t:$*latch* t:$sr t:$_*
module \p
  wire input 1 \a
  wire input 2 \b
  wire output 3 \y
  cell $_AND_ \gate
    connect \A \a
    connect \B \b
    connect \Y \y
  end
end
