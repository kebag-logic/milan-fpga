### 1x1

Clock: CPU 100 MHz on sys, the product's split CPU clock, bus 100 MHz.

4 of 16 paths and 7 of 49 probe instances miss their budget.

| Path | Interface | Worst instance | ms (bound) | Verdict | Records ahead | Instances | Misses |
|---|---:|---|---:|---|---:|---:|---:|
| an ACMP command behind a full acmp ring | 0 | `backlog.acmp_command.if0` (backlog) | 3.540 (3.742) | fits | 11 acmp | 1 | 0 |
| an ENTITY_AVAILABLE behind a full adp ring | 0 | `backlog.adp_available.if0` (backlog-adp) | 3.097 (3.701) | fits | 7 adp | 1 | 0 |
| an ENTITY_AVAILABLE behind the adp ring, its bucket refilling (observed) | 0 | `backlog.adp_available_refill.if0` (backlog-adp-refill) | 0.158 (0.443) | fits | 0 adp | 1 | 0 |
| an event behind 15 others | 0 | `backlog.event.if0` (backlog) | 1.498 (1.858) | fits | 15 events | 1 | 0 |
| a response with 7 frames owed ahead of it | 0 | `backlog.owed.if0` (backlog-owed) | 62.714 (62.877) | MISS ceiling | 7 acmp | 1 | 1 |
| an ACMP command behind the owed input | 0 | `backlog.owed_behind3.if0` (backlog-owed) | 63.373 (63.538) | MISS ceiling | 11 acmp | 4 | 4 |
| ACMP record released under the composed load, first | 0 | `backlog.service.acmp.first.if0` (backlog) | 3.697 | fits | 0 acmp | 4 | 0 |
| ACMP record released under the composed load, last | 0 | `backlog-owed.service.acmp.last.if0` (backlog-owed) | 61.891 | MISS ceiling | 11 acmp | 4 | 1 |
| ADP record released under the composed load, first | 0 | `backlog.service.adp.first.if0` (backlog) | 3.740 | fits | 0 adp | 4 | 0 |
| ADP record released under the composed load, last | 0 | `backlog.service.adp.last.if0` (backlog) | 3.734 | fits | 7 adp | 4 | 0 |
| AECP record released under the composed load, first | 0 | `backlog-owed.service.aecp.first.if0` (backlog-owed) | 1.439 | fits | 0 aecp | 4 | 0 |
| AECP record released under the composed load, last | 0 | `backlog-owed.service.aecp.last.if0` (backlog-owed) | 61.641 | MISS ceiling | 15 aecp | 4 | 1 |
| MAAP record released under the composed load, first | 0 | `backlog.service.maap.first.if0` (backlog) | 3.723 | fits | 0 maap | 4 | 0 |
| MAAP record released under the composed load, last | 0 | `backlog-adp-refill.service.maap.last.if0` (backlog-adp-refill) | 3.827 | fits | 6 maap | 4 | 0 |
| SRP record released under the composed load, first | 0 | `backlog-adp.service.srp.first.if0` (backlog-adp) | 4.668 | fits | 0 srp | 4 | 0 |
| SRP record released under the composed load, last | 0 | `backlog-adp.service.srp.last.if0` (backlog-adp) | 8.748 | fits | 31 srp | 4 | 0 |

Composed windows: a window that left its load unreleased ran its passes without that work, so its longest pass is a lower bound.

| Group | Event records held at its opening | Window ms | Passes in it | Longest pass, CPU cycles (ms) | Load released | Unreleased |
|---|---:|---:|---:|---:|---|---|
| backlog | 0 | 5.418 | 7 | 139,694 (1.397) | yes | - |
| backlog-adp | 0 | 9.200 | 10 | 146,355 (1.464) | yes | - |
| backlog-adp-refill | 0 | 40.689 | 25 | 146,355 (1.464) | yes | - |
| backlog-owed | 0 | 63.900 | 25 | 122,146 (1.221) | yes | - |

Composed maximum over the 4 backlog windows: 146,355 CPU cycles (1.464 ms), backlog-adp.
Over the windows that released their whole load only: 146,355 (1.464 ms), backlog-adp.

Per-pass share (share.py): 20 ms over 10 passes, 2.000 ms, 200,000 CPU cycles. A work pass over it is a finding whatever the rows say.

| Group | Work passes | Over the share | Longest pass, CPU cycles (ms) | Verdict |
|---|---:|---:|---:|---|
| backlog | 285 | 0 | 139,694 (1.397) | fits |
| backlog-adp | 313 | 0 | 146,355 (1.464) | fits |
| backlog-adp-refill | 328 | 0 | 146,355 (1.464) | fits |
| backlog-owed | 310 | 0 | 144,921 (1.449) | fits |

Passes that carry the store's step (THE STEP), and the longest step's own CPU time, the store's and its flash port's:

| Group | Passes | Longest, CPU cycles (ms) | Longest step, CPU cycles (ms) |
|---|---:|---:|---:|
| backlog | 265 | 20,438 (0.204) | 2,702 (0.027) |
| backlog-adp | 271 | 20,438 (0.204) | 2,702 (0.027) |
| backlog-adp-refill | 274 | 20,438 (0.204) | 2,702 (0.027) |
| backlog-owed | 276 | 20,438 (0.204) | 2,702 (0.027) |

Longest pass that carries a step: 20,438 CPU cycles (0.204 ms), backlog; longest step: 2,702 (0.027 ms), backlog.

| Path | Probe | CPU cycles | ms | Budget (+W) ms | Ceiling ms | Verdict | Taking pass cycles | Mailbox accesses (model) | Fetch share |
|---|---|---:|---:|---:|---:|---|---:|---:|---:|
| an event behind 15 others | `backlog.event.if0` | 149,848 | 1.498 | 20 | 200 | fits | 46,077 | 78 | 0.533 |
| an ACMP command behind a full acmp ring | `backlog.acmp_command.if0` | 353,959 | 3.540 | 20 | 20 | fits | 138,250 | 161 | 0.339 |
| ADP record released under the composed load, first | `backlog.service.adp.first.if0` | 374,003 | 3.740 | 20 | 200 | fits | 138,250 | 161 | 0.339 |
| ADP record released under the composed load, last | `backlog.service.adp.last.if0` | 373,387 | 3.734 | 20 | 200 | fits | 138,250 | 161 | 0.339 |
| ACMP record released under the composed load, first | `backlog.service.acmp.first.if0` | 369,681 | 3.697 | 20 | 20 | fits | 138,250 | 161 | 0.339 |
| ACMP record released under the composed load, last | `backlog.service.acmp.last.if0` | 368,845 | 3.688 | 20 | 20 | fits | 138,250 | 161 | 0.339 |
| AECP record released under the composed load, first | `backlog.service.aecp.first.if0` | 138,803 | 1.388 | 20 | 24 | fits | 139,694 | 164 | 0.252 |
| AECP record released under the composed load, last | `backlog.service.aecp.last.if0` | 234,081 | 2.341 | 20 | 24 | fits | 50,191 | 26 | 0.698 |
| MAAP record released under the composed load, first | `backlog.service.maap.first.if0` | 372,265 | 3.723 | 20 | 50 | fits | 138,250 | 161 | 0.339 |
| MAAP record released under the composed load, last | `backlog.service.maap.last.if0` | 371,869 | 3.719 | 20 | 50 | fits | 138,250 | 161 | 0.339 |
| SRP record released under the composed load, first | `backlog.service.srp.first.if0` | 420,637 | 4.206 | 20 | 20 | fits | 45,886 | 165 | 0.123 |
| SRP record released under the composed load, last | `backlog.service.srp.last.if0` | 499,009 | 4.990 | 20 | 20 | fits | 34,198 | 112 | 0.033 |
| an ENTITY_AVAILABLE behind a full adp ring | `backlog.adp_available.if0` | 309,724 | 3.097 | 20 | 20 | fits | 86,770 | 110 | 0.436 |
| ADP record released under the composed load, first | `backlog-adp.service.adp.first.if0` | 278,547 | 2.785 | 20 | 200 | fits | 146,355 | 272 | 0.378 |
| ADP record released under the composed load, last | `backlog-adp.service.adp.last.if0` | 364,701 | 3.647 | 20 | 200 | fits | 86,770 | 110 | 0.436 |
| ACMP record released under the composed load, first | `backlog-adp.service.acmp.first.if0` | 279,471 | 2.795 | 20 | 20 | fits | 146,355 | 272 | 0.378 |
| ACMP record released under the composed load, last | `backlog-adp.service.acmp.last.if0` | 365,405 | 3.654 | 20 | 20 | fits | 86,770 | 110 | 0.436 |
| AECP record released under the composed load, first | `backlog-adp.service.aecp.first.if0` | 136,756 | 1.368 | 20 | 24 | fits | 136,942 | 161 | 0.222 |
| AECP record released under the composed load, last | `backlog-adp.service.aecp.last.if0` | 282,121 | 2.821 | 20 | 24 | fits | 146,355 | 272 | 0.378 |
| MAAP record released under the composed load, first | `backlog-adp.service.maap.first.if0` | 282,055 | 2.821 | 20 | 50 | fits | 146,355 | 272 | 0.378 |
| MAAP record released under the composed load, last | `backlog-adp.service.maap.last.if0` | 368,429 | 3.684 | 20 | 50 | fits | 86,770 | 110 | 0.436 |
| SRP record released under the composed load, first | `backlog-adp.service.srp.first.if0` | 466,805 | 4.668 | 20 | 20 | fits | 88,350 | 80 | 0.739 |
| SRP record released under the composed load, last | `backlog-adp.service.srp.last.if0` | 874,766 | 8.748 | 20 | 20 | fits | 64,627 | 60 | 0.689 |
| an ENTITY_AVAILABLE behind the adp ring, its bucket refilling (observed) | `backlog.adp_available_refill.if0` | 15,757 | 0.158 | 20 | 20 | fits | 21,922 | 19 | 0.773 |
| ADP record released under the composed load, first | `backlog-adp-refill.service.adp.first.if0` | 278,547 | 2.785 | 20 | 200 | fits | 146,355 | 272 | 0.378 |
| ADP record released under the composed load, last | `backlog-adp-refill.service.adp.last.if0` | 30,419 | 0.304 | 20 | 200 | fits | 21,922 | 19 | 0.773 |
| ACMP record released under the composed load, first | `backlog-adp-refill.service.acmp.first.if0` | 279,471 | 2.795 | 20 | 20 | fits | 146,355 | 272 | 0.378 |
| ACMP record released under the composed load, last | `backlog-adp-refill.service.acmp.last.if0` | 379,648 | 3.796 | 20 | 20 | fits | 101,013 | 113 | 0.520 |
| AECP record released under the composed load, first | `backlog-adp-refill.service.aecp.first.if0` | 136,756 | 1.368 | 20 | 24 | fits | 136,942 | 161 | 0.222 |
| AECP record released under the composed load, last | `backlog-adp-refill.service.aecp.last.if0` | 282,121 | 2.821 | 20 | 24 | fits | 146,355 | 272 | 0.378 |
| MAAP record released under the composed load, first | `backlog-adp-refill.service.maap.first.if0` | 282,055 | 2.821 | 20 | 50 | fits | 146,355 | 272 | 0.378 |
| MAAP record released under the composed load, last | `backlog-adp-refill.service.maap.last.if0` | 382,672 | 3.827 | 20 | 50 | fits | 101,013 | 113 | 0.520 |
| SRP record released under the composed load, first | `backlog-adp-refill.service.srp.first.if0` | 382,606 | 3.826 | 20 | 20 | fits | 101,013 | 113 | 0.520 |
| SRP record released under the composed load, last | `backlog-adp-refill.service.srp.last.if0` | 871,769 | 8.718 | 20 | 20 | fits | 52,959 | 47 | 0.714 |
| a response with 7 frames owed ahead of it | `backlog.owed.if0` | 6,271,414 | 62.714 | 20 | 20 | MISS ceiling | 16,619 | 13 | 0.640 |
| an ACMP command behind the owed input | `backlog.owed_behind0.if0` | 6,288,026 | 62.880 | 20 | 20 | MISS ceiling | 16,590 | 13 | 0.608 |
| an ACMP command behind the owed input | `backlog.owed_behind1.if0` | 6,304,470 | 63.045 | 20 | 20 | MISS ceiling | 16,520 | 13 | 0.623 |
| an ACMP command behind the owed input | `backlog.owed_behind2.if0` | 6,320,905 | 63.209 | 20 | 20 | MISS ceiling | 16,511 | 13 | 0.632 |
| an ACMP command behind the owed input | `backlog.owed_behind3.if0` | 6,337,342 | 63.373 | 20 | 20 | MISS ceiling | 16,480 | 13 | 0.632 |
| ADP record released under the composed load, first | `backlog-owed.service.adp.first.if0` | 144,534 | 1.445 | 20 | 200 | fits | 144,921 | 231 | 0.381 |
| ADP record released under the composed load, last | `backlog-owed.service.adp.last.if0` | 225,485 | 2.255 | 20 | 200 | fits | 81,567 | 152 | 0.460 |
| ACMP record released under the composed load, first | `backlog-owed.service.acmp.first.if0` | 140,212 | 1.402 | 20 | 20 | fits | 144,921 | 231 | 0.381 |
| ACMP record released under the composed load, last | `backlog-owed.service.acmp.last.if0` | 6,189,107 | 61.891 | 20 | 20 | MISS ceiling | 28,503 | 15 | 0.759 |
| AECP record released under the composed load, first | `backlog-owed.service.aecp.first.if0` | 143,852 | 1.439 | 20 | 24 | fits | 144,921 | 231 | 0.381 |
| AECP record released under the composed load, last | `backlog-owed.service.aecp.last.if0` | 6,164,090 | 61.641 | 20 | 24 | MISS ceiling | 122,146 | 106 | 0.334 |
| MAAP record released under the composed load, first | `backlog-owed.service.maap.first.if0` | 142,796 | 1.428 | 20 | 50 | fits | 144,921 | 231 | 0.381 |
| MAAP record released under the composed load, last | `backlog-owed.service.maap.last.if0` | 223,967 | 2.240 | 20 | 50 | fits | 81,567 | 152 | 0.460 |
| SRP record released under the composed load, first | `backlog-owed.service.srp.first.if0` | 307,822 | 3.078 | 20 | 20 | fits | 83,921 | 73 | 0.729 |
| SRP record released under the composed load, last | `backlog-owed.service.srp.last.if0` | 740,971 | 7.410 | 20 | 20 | fits | 42,027 | 34 | 0.768 |

Bounded waits that timed out (the probe is graded on what the log holds):

- none
