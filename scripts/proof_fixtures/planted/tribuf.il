# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
# plants: a tri-state buffer on an output
# fires: select -assert-none t:$tribuf t:$_TBUF_
module \p
  wire width 4 input 1 \a
  wire input 2 \en
  wire width 4 output 3 \y
  cell $tribuf \buffer
    parameter \WIDTH 4
    connect \A \a
    connect \EN \en
    connect \Y \y
  end
end
