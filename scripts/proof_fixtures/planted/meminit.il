# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
# plants: a first-generation memory-contents cell, which sv-elab at its pin does not make
# fires: select -assert-none t:$meminit t:$meminit_v2
module \p
  wire width 4 input 1 \a
  wire width 4 output 2 \y
  memory width 4 size 4 \m
  connect \y \a
  cell $meminit \contents
    parameter \WORDS 1
    parameter \MEMID "\\m"
    parameter \ABITS 32
    parameter \WIDTH 4
    parameter \PRIORITY 3
    connect \ADDR 0
    connect \DATA 4'0101
  end
end
