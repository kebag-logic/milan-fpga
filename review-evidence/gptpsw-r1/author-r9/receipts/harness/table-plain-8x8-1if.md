### 8x8-1if

Clock: CPU 100 MHz on sys, the product's split CPU clock, bus 100 MHz.

4 of 16 paths and 7 of 49 probe instances miss their budget.

| Path | Interface | Worst instance | ms (bound) | Verdict | Records ahead | Instances | Misses |
|---|---:|---|---:|---|---:|---:|---:|
| an ACMP command behind a full acmp ring | 0 | `backlog.acmp_command.if0` (backlog) | 5.795 (6.059) | fits | 11 acmp | 1 | 0 |
| an ENTITY_AVAILABLE behind a full adp ring | 0 | `backlog.adp_available.if0` (backlog-adp) | 5.368 (6.243) | fits | 7 adp | 1 | 0 |
| an ENTITY_AVAILABLE behind the adp ring, its bucket refilling (observed) | 0 | `backlog.adp_available_refill.if0` (backlog-adp-refill) | 0.108 (0.539) | fits | 0 adp | 1 | 0 |
| an event behind 15 others | 0 | `backlog.event.if0` (backlog) | 1.723 (2.328) | fits | 15 events | 1 | 0 |
| a response with 7 frames owed ahead of it | 0 | `backlog.owed.if0` (backlog-owed) | 64.073 (64.287) | MISS ceiling | 7 acmp | 1 | 1 |
| an ACMP command behind the owed input | 0 | `backlog.owed_behind3.if0` (backlog-owed) | 65.010 (65.238) | MISS ceiling | 11 acmp | 4 | 4 |
| ACMP record released under the composed load, first | 0 | `backlog-adp.service.acmp.first.if0` (backlog-adp) | 4.722 | fits | 0 acmp | 4 | 0 |
| ACMP record released under the composed load, last | 0 | `backlog-owed.service.acmp.last.if0` (backlog-owed) | 62.928 | MISS ceiling | 11 acmp | 4 | 1 |
| ADP record released under the composed load, first | 0 | `backlog-adp.service.adp.first.if0` (backlog-adp) | 4.713 | fits | 0 adp | 4 | 0 |
| ADP record released under the composed load, last | 0 | `backlog-adp.service.adp.last.if0` (backlog-adp) | 6.189 | fits | 7 adp | 4 | 0 |
| AECP record released under the composed load, first | 0 | `backlog-owed.service.aecp.first.if0` (backlog-owed) | 1.782 | fits | 0 aecp | 4 | 0 |
| AECP record released under the composed load, last | 0 | `backlog-owed.service.aecp.last.if0` (backlog-owed) | 62.963 | MISS ceiling | 15 aecp | 4 | 1 |
| MAAP record released under the composed load, first | 0 | `backlog-adp.service.maap.first.if0` (backlog-adp) | 4.748 | fits | 0 maap | 4 | 0 |
| MAAP record released under the composed load, last | 0 | `backlog-adp.service.maap.last.if0` (backlog-adp) | 6.227 | fits | 6 maap | 4 | 0 |
| SRP record released under the composed load, first | 0 | `backlog.service.srp.first.if0` (backlog) | 6.532 | fits | 0 srp | 4 | 0 |
| SRP record released under the composed load, last | 0 | `backlog-adp.service.srp.last.if0` (backlog-adp) | 10.789 | fits | 31 srp | 4 | 0 |

Composed windows: a window that left its load unreleased ran its passes without that work, so its longest pass is a lower bound.

| Group | Event records held at its opening | Window ms | Passes in it | Longest pass, CPU cycles (ms) | Load released | Unreleased |
|---|---:|---:|---:|---:|---|---|
| backlog | 0 | 8.013 | 8 | 162,059 (1.621) | yes | - |
| backlog-adp | 0 | 11.887 | 11 | 159,300 (1.593) | yes | - |
| backlog-adp-refill | 0 | 40.870 | 23 | 159,300 (1.593) | yes | - |
| backlog-owed | 0 | 65.760 | 22 | 178,147 (1.781) | yes | - |

Composed maximum over the 4 backlog windows: 178,147 CPU cycles (1.781 ms), backlog-owed.
Over the windows that released their whole load only: 178,147 (1.781 ms), backlog-owed.

Per-pass share (share.py): 20 ms over 10 passes, 2.000 ms, 200,000 CPU cycles. A work pass over it is a finding whatever the rows say.

| Group | Work passes | Over the share | Longest pass, CPU cycles (ms) | Verdict |
|---|---:|---:|---:|---|
| backlog | 286 | 0 | 162,059 (1.621) | fits |
| backlog-adp | 312 | 0 | 159,300 (1.593) | fits |
| backlog-adp-refill | 324 | 0 | 159,300 (1.593) | fits |
| backlog-owed | 307 | 0 | 179,079 (1.791) | fits |

Passes that carry the store's step (THE STEP), and the longest step's own CPU time, the store's and its flash port's:

| Group | Passes | Longest, CPU cycles (ms) | Longest step, CPU cycles (ms) |
|---|---:|---:|---:|
| backlog | 266 | 26,702 (0.267) | 3,440 (0.034) |
| backlog-adp | 271 | 30,333 (0.303) | 3,437 (0.034) |
| backlog-adp-refill | 274 | 29,977 (0.300) | 3,437 (0.034) |
| backlog-owed | 277 | 26,702 (0.267) | 3,425 (0.034) |

Longest pass that carries a step: 30,333 CPU cycles (0.303 ms), backlog-adp; longest step: 3,440 (0.034 ms), backlog.

| Path | Probe | CPU cycles | ms | Budget (+W) ms | Ceiling ms | Verdict | Taking pass cycles | Mailbox accesses (model) | Fetch share |
|---|---|---:|---:|---:|---:|---|---:|---:|---:|
| an event behind 15 others | `backlog.event.if0` | 172,260 | 1.723 | 20 | 200 | fits | 70,710 | 78 | 0.537 |
| an ACMP command behind a full acmp ring | `backlog.acmp_command.if0` | 579,515 | 5.795 | 20 | 20 | fits | 140,450 | 128 | 0.318 |
| ADP record released under the composed load, first | `backlog.service.adp.first.if0` | 465,274 | 4.653 | 20 | 200 | fits | 153,631 | 85 | 0.457 |
| ADP record released under the composed load, last | `backlog.service.adp.last.if0` | 605,108 | 6.051 | 20 | 200 | fits | 140,450 | 128 | 0.318 |
| ACMP record released under the composed load, first | `backlog.service.acmp.first.if0` | 460,952 | 4.610 | 20 | 20 | fits | 153,631 | 85 | 0.457 |
| ACMP record released under the composed load, last | `backlog.service.acmp.last.if0` | 600,566 | 6.006 | 20 | 20 | fits | 140,450 | 128 | 0.318 |
| AECP record released under the composed load, first | `backlog.service.aecp.first.if0` | 161,168 | 1.612 | 20 | 24 | fits | 162,059 | 121 | 0.366 |
| AECP record released under the composed load, last | `backlog.service.aecp.last.if0` | 463,602 | 4.636 | 20 | 24 | fits | 153,631 | 85 | 0.457 |
| MAAP record released under the composed load, first | `backlog.service.maap.first.if0` | 463,536 | 4.635 | 20 | 50 | fits | 153,631 | 85 | 0.457 |
| MAAP record released under the composed load, last | `backlog.service.maap.last.if0` | 603,590 | 6.036 | 20 | 50 | fits | 140,450 | 128 | 0.318 |
| SRP record released under the composed load, first | `backlog.service.srp.first.if0` | 653,243 | 6.532 | 20 | 20 | fits | 46,494 | 165 | 0.105 |
| SRP record released under the composed load, last | `backlog.service.srp.last.if0` | 741,158 | 7.412 | 20 | 20 | fits | 42,179 | 118 | 0.193 |
| an ENTITY_AVAILABLE behind a full adp ring | `backlog.adp_available.if0` | 536,795 | 5.368 | 20 | 20 | fits | 148,292 | 152 | 0.551 |
| ADP record released under the composed load, first | `backlog-adp.service.adp.first.if0` | 471,258 | 4.713 | 20 | 200 | fits | 159,300 | 193 | 0.463 |
| ADP record released under the composed load, last | `backlog-adp.service.adp.last.if0` | 618,934 | 6.189 | 20 | 200 | fits | 148,292 | 152 | 0.551 |
| ACMP record released under the composed load, first | `backlog-adp.service.acmp.first.if0` | 472,182 | 4.722 | 20 | 20 | fits | 159,300 | 193 | 0.463 |
| ACMP record released under the composed load, last | `backlog-adp.service.acmp.last.if0` | 619,638 | 6.196 | 20 | 20 | fits | 148,292 | 152 | 0.551 |
| AECP record released under the composed load, first | `backlog-adp.service.aecp.first.if0` | 154,706 | 1.547 | 20 | 24 | fits | 154,892 | 118 | 0.333 |
| AECP record released under the composed load, last | `backlog-adp.service.aecp.last.if0` | 474,832 | 4.748 | 20 | 24 | fits | 159,300 | 193 | 0.463 |
| MAAP record released under the composed load, first | `backlog-adp.service.maap.first.if0` | 474,766 | 4.748 | 20 | 50 | fits | 159,300 | 193 | 0.463 |
| MAAP record released under the composed load, last | `backlog-adp.service.maap.last.if0` | 622,662 | 6.227 | 20 | 50 | fits | 148,292 | 152 | 0.551 |
| SRP record released under the composed load, first | `backlog-adp.service.srp.first.if0` | 622,596 | 6.226 | 20 | 20 | fits | 148,292 | 152 | 0.551 |
| SRP record released under the composed load, last | `backlog-adp.service.srp.last.if0` | 1,078,854 | 10.789 | 20 | 20 | fits | 70,266 | 60 | 0.704 |
| an ENTITY_AVAILABLE behind the adp ring, its bucket refilling (observed) | `backlog.adp_available_refill.if0` | 10,777 | 0.108 | 20 | 20 | fits | 29,982 | 19 | 0.774 |
| ADP record released under the composed load, first | `backlog-adp-refill.service.adp.first.if0` | 471,258 | 4.713 | 20 | 200 | fits | 159,300 | 193 | 0.463 |
| ADP record released under the composed load, last | `backlog-adp-refill.service.adp.last.if0` | 32,235 | 0.322 | 20 | 200 | fits | 29,982 | 19 | 0.774 |
| ACMP record released under the composed load, first | `backlog-adp-refill.service.acmp.first.if0` | 472,182 | 4.722 | 20 | 20 | fits | 159,300 | 193 | 0.463 |
| ACMP record released under the composed load, last | `backlog-adp-refill.service.acmp.last.if0` | 609,155 | 6.092 | 20 | 20 | fits | 137,809 | 142 | 0.539 |
| AECP record released under the composed load, first | `backlog-adp-refill.service.aecp.first.if0` | 154,706 | 1.547 | 20 | 24 | fits | 154,892 | 118 | 0.333 |
| AECP record released under the composed load, last | `backlog-adp-refill.service.aecp.last.if0` | 474,832 | 4.748 | 20 | 24 | fits | 159,300 | 193 | 0.463 |
| MAAP record released under the composed load, first | `backlog-adp-refill.service.maap.first.if0` | 474,766 | 4.748 | 20 | 50 | fits | 159,300 | 193 | 0.463 |
| MAAP record released under the composed load, last | `backlog-adp-refill.service.maap.last.if0` | 612,179 | 6.122 | 20 | 50 | fits | 137,809 | 142 | 0.539 |
| SRP record released under the composed load, first | `backlog-adp-refill.service.srp.first.if0` | 612,113 | 6.121 | 20 | 20 | fits | 137,809 | 142 | 0.539 |
| SRP record released under the composed load, last | `backlog-adp-refill.service.srp.last.if0` | 1,070,317 | 10.703 | 20 | 20 | fits | 72,507 | 64 | 0.688 |
| a response with 7 frames owed ahead of it | `backlog.owed.if0` | 6,407,340 | 64.073 | 20 | 20 | MISS ceiling | 26,449 | 18 | 0.739 |
| an ACMP command behind the owed input | `backlog.owed_behind0.if0` | 6,429,531 | 64.295 | 20 | 20 | MISS ceiling | 25,701 | 13 | 0.629 |
| an ACMP command behind the owed input | `backlog.owed_behind1.if0` | 6,455,101 | 64.551 | 20 | 20 | MISS ceiling | 23,411 | 13 | 0.642 |
| an ACMP command behind the owed input | `backlog.owed_behind2.if0` | 6,478,121 | 64.781 | 20 | 20 | MISS ceiling | 22,991 | 13 | 0.633 |
| an ACMP command behind the owed input | `backlog.owed_behind3.if0` | 6,500,950 | 65.010 | 20 | 20 | MISS ceiling | 22,905 | 13 | 0.641 |
| ADP record released under the composed load, first | `backlog-owed.service.adp.first.if0` | 178,836 | 1.788 | 20 | 200 | fits | 179,079 | 169 | 0.434 |
| ADP record released under the composed load, last | `backlog-owed.service.adp.last.if0` | 321,234 | 3.212 | 20 | 200 | fits | 143,014 | 216 | 0.428 |
| ACMP record released under the composed load, first | `backlog-owed.service.acmp.first.if0` | 174,514 | 1.745 | 20 | 20 | fits | 179,079 | 169 | 0.434 |
| ACMP record released under the composed load, last | `backlog-owed.service.acmp.last.if0` | 6,292,797 | 62.928 | 20 | 20 | MISS ceiling | 73,030 | 33 | 0.621 |
| AECP record released under the composed load, first | `backlog-owed.service.aecp.first.if0` | 178,154 | 1.782 | 20 | 24 | fits | 179,079 | 169 | 0.434 |
| AECP record released under the composed load, last | `backlog-owed.service.aecp.last.if0` | 6,296,283 | 62.963 | 20 | 24 | MISS ceiling | 73,030 | 33 | 0.621 |
| MAAP record released under the composed load, first | `backlog-owed.service.maap.first.if0` | 177,098 | 1.771 | 20 | 50 | fits | 179,079 | 169 | 0.434 |
| MAAP record released under the composed load, last | `backlog-owed.service.maap.last.if0` | 319,716 | 3.197 | 20 | 50 | fits | 143,014 | 216 | 0.428 |
| SRP record released under the composed load, first | `backlog-owed.service.srp.first.if0` | 456,746 | 4.567 | 20 | 20 | fits | 137,096 | 125 | 0.692 |
| SRP record released under the composed load, last | `backlog-owed.service.srp.last.if0` | 806,112 | 8.061 | 20 | 20 | fits | 83,376 | 73 | 0.702 |

Bounded waits that timed out (the probe is graded on what the log holds):

- none
