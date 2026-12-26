# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
# plants: a free formal value, which sv-elab at its pin does not make
# fires: select -assert-none t:$initstate t:$anyconst t:$anyseq t:$allconst t:$allseq t:$anyinit
module \p
  wire width 4 output 1 \y
  cell $anyseq \free
    parameter \WIDTH 4
    connect \Y \y
  end
end
