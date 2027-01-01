// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// What both benches print: one verdict for each check, then END.

int wrong_count = 0;

// Name what a check saw wrong; the first lines are enough to find it.
task automatic wrong(input string what);
  wrong_count++;
  if (wrong_count <= 20) $display("  wrong at %0t: %s", $time, what);
endtask

task automatic verdict(input string check, input bit passed);
  $display("%s %s", check, passed ? "PASS" : "FAIL");
endtask
