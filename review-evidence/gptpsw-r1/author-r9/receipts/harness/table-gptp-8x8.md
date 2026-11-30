### 8x8

Clock: CPU 100 MHz on sys, the product's split CPU clock, bus 100 MHz.

4 of 20 paths and 7 of 59 probe instances miss their budget.

| Path | Interface | Worst instance | ms (bound) | Verdict | Records ahead | Instances | Misses |
|---|---:|---|---:|---|---:|---:|---:|
| an ACMP command behind a full acmp ring | 0 | `backlog.acmp_command.if0` (backlog) | 7.479 (7.919) | fits | 11 acmp | 1 | 0 |
| an ENTITY_AVAILABLE behind a full adp ring | 0 | `backlog.adp_available.if0` (backlog-adp) | 6.619 (7.990) | fits | 7 adp | 1 | 0 |
| an ENTITY_AVAILABLE behind the adp ring, its bucket refilling (observed) | 0 | `backlog.adp_available_refill.if0` (backlog-adp-refill) | 0.199 (0.661) | fits | 0 adp | 1 | 0 |
| an event behind 15 others | 0 | `backlog.event.if0` (backlog) | 1.849 (2.516) | fits | 15 events | 1 | 0 |
| a response with 7 frames owed ahead of it | 0 | `backlog.owed.if0` (backlog-owed) | 64.715 (65.007) | MISS ceiling | 7 acmp | 1 | 1 |
| an ACMP command behind the owed input | 0 | `backlog.owed_behind3.if0` (backlog-owed) | 65.907 (66.202) | MISS ceiling | 11 acmp | 4 | 4 |
| Pdelay_Req -> Pdelay_Resp (responder turnaround) | 0 | `gptp.pdelay_resp.if0` (gptp-master) | 0.313 (0.664) | fits | 0 gptp | 2 | 0 |
| ACMP record released under the composed load, first | 0 | `backlog.service.acmp.first.if0` (backlog) | 4.846 | fits | 0 acmp | 4 | 0 |
| ACMP record released under the composed load, last | 0 | `backlog-owed.service.acmp.last.if0` (backlog-owed) | 63.309 | MISS ceiling | 11 acmp | 4 | 1 |
| ADP record released under the composed load, first | 0 | `backlog.service.adp.first.if0` (backlog) | 4.901 | fits | 0 adp | 4 | 0 |
| ADP record released under the composed load, last | 0 | `backlog-adp.service.adp.last.if0` (backlog-adp) | 7.925 | fits | 7 adp | 2 | 0 |
| ADP record released under the composed load, last | 1 | `backlog.service.adp.last.if1` (backlog) | 7.911 | fits | 7 adp | 2 | 0 |
| AECP record released under the composed load, first | 0 | `backlog-owed.service.aecp.first.if0` (backlog-owed) | 3.531 | fits | 0 aecp | 4 | 0 |
| AECP record released under the composed load, last | 1 | `backlog-owed.service.aecp.last.if1` (backlog-owed) | 63.355 | MISS ceiling | 15 aecp | 4 | 1 |
| GPTP record released under the composed load, first | 0 | `backlog.service.gptp.first.if0` (backlog) | 4.858 | fits | 0 gptp | 4 | 0 |
| GPTP record released under the composed load, last | 1 | `backlog-adp-refill.service.gptp.last.if1` (backlog-adp-refill) | 9.207 | fits | 13 gptp | 4 | 0 |
| MAAP record released under the composed load, first | 0 | `backlog.service.maap.first.if0` (backlog) | 4.884 | fits | 0 maap | 4 | 0 |
| MAAP record released under the composed load, last | 0 | `backlog-adp.service.maap.last.if0` (backlog-adp) | 7.974 | fits | 6 maap | 4 | 0 |
| SRP record released under the composed load, first | 0 | `backlog-adp-refill.service.srp.first.if0` (backlog-adp-refill) | 9.248 | fits | 0 srp | 4 | 0 |
| SRP record released under the composed load, last | 1 | `backlog-adp.service.srp.last.if1` (backlog-adp) | 14.938 | fits | 31 srp | 4 | 0 |

Composed windows: a window that left its load unreleased ran its passes without that work, so its longest pass is a lower bound.

| Group | Event records held at its opening | Window ms | Passes in it | Longest pass, CPU cycles (ms) | Load released | Unreleased |
|---|---:|---:|---:|---:|---|---|
| backlog | 0 | 12.080 | 10 | 173,950 (1.740) | yes | - |
| backlog-adp | 0 | 15.808 | 15 | 163,986 (1.640) | yes | - |
| backlog-adp-refill | 0 | 41.116 | 32 | 161,786 (1.618) | yes | - |
| backlog-owed | 0 | 66.842 | 25 | 199,118 (1.991) | yes | - |

Composed maximum over the 4 backlog windows: 199,118 CPU cycles (1.991 ms), backlog-owed.
Over the windows that released their whole load only: 199,118 (1.991 ms), backlog-owed.

Per-pass share (share.py): 20 ms over 10 passes, 2.000 ms, 200,000 CPU cycles. A work pass over it is a finding whatever the rows say.

| Group | Work passes | Over the share | Longest pass, CPU cycles (ms) | Verdict |
|---|---:|---:|---:|---|
| backlog | 961 | 0 | 173,950 (1.740) | fits |
| backlog-adp | 1003 | 0 | 163,986 (1.640) | fits |
| backlog-adp-refill | 1020 | 0 | 161,786 (1.618) | fits |
| backlog-owed | 997 | 0 | 199,118 (1.991) | fits |
| gptp-slave | 609 | 0 | 113,868 (1.139) | fits |
| gptp-master | 600 | 0 | 105,006 (1.050) | fits |

Passes that carry the store's step (THE STEP), and the longest step's own CPU time, the store's and its flash port's:

| Group | Passes | Longest, CPU cycles (ms) | Longest step, CPU cycles (ms) |
|---|---:|---:|---:|
| backlog | 266 | 29,173 (0.292) | 3,278 (0.033) |
| backlog-adp | 271 | 29,173 (0.292) | 3,329 (0.033) |
| backlog-adp-refill | 273 | 29,173 (0.292) | 3,329 (0.033) |
| backlog-owed | 277 | 31,744 (0.317) | 3,278 (0.033) |
| gptp-slave | 165 | 29,173 (0.292) | 3,278 (0.033) |
| gptp-master | 165 | 29,173 (0.292) | 3,278 (0.033) |

Longest pass that carries a step: 31,744 CPU cycles (0.317 ms), backlog-owed; longest step: 3,329 (0.033 ms), backlog-adp.

| Path | Probe | CPU cycles | ms | Budget (+W) ms | Ceiling ms | Verdict | Taking pass cycles | Mailbox accesses (model) | Fetch share |
|---|---|---:|---:|---:|---:|---|---:|---:|---:|
| an event behind 15 others | `backlog.event.if0` | 184,850 | 1.849 | 20 | 200 | fits | 77,680 | 81 | 0.595 |
| an ACMP command behind a full acmp ring | `backlog.acmp_command.if0` | 747,922 | 7.479 | 20 | 20 | fits | 133,645 | 123 | 0.458 |
| ADP record released under the composed load, first | `backlog.service.adp.first.if0` | 490,115 | 4.901 | 20 | 200 | fits | 158,269 | 117 | 0.511 |
| ADP record released under the composed load, last | `backlog.service.adp.last.if1` | 791,090 | 7.911 | 20 | 200 | fits | 133,645 | 123 | 0.458 |
| ACMP record released under the composed load, first | `backlog.service.acmp.first.if0` | 484,645 | 4.846 | 20 | 20 | fits | 158,269 | 117 | 0.511 |
| ACMP record released under the composed load, last | `backlog.service.acmp.last.if0` | 785,400 | 7.854 | 20 | 20 | fits | 133,645 | 123 | 0.458 |
| AECP record released under the composed load, first | `backlog.service.aecp.first.if0` | 173,059 | 1.731 | 20 | 24 | fits | 173,950 | 136 | 0.290 |
| AECP record released under the composed load, last | `backlog.service.aecp.last.if1` | 488,443 | 4.884 | 20 | 24 | fits | 158,269 | 117 | 0.511 |
| MAAP record released under the composed load, first | `backlog.service.maap.first.if0` | 488,377 | 4.884 | 20 | 50 | fits | 158,269 | 117 | 0.511 |
| MAAP record released under the composed load, last | `backlog.service.maap.last.if0` | 655,927 | 6.559 | 20 | 50 | fits | 157,048 | 156 | 0.463 |
| SRP record released under the composed load, first | `backlog.service.srp.first.if0` | 918,714 | 9.187 | 20 | 20 | fits | 125,459 | 161 | 0.653 |
| SRP record released under the composed load, last | `backlog.service.srp.last.if1` | 1,134,225 | 11.342 | 20 | 20 | fits | 100,087 | 140 | 0.600 |
| GPTP record released under the composed load, first | `backlog.service.gptp.first.if0` | 485,787 | 4.858 | 10 | 10 | fits | 158,269 | 117 | 0.511 |
| GPTP record released under the composed load, last | `backlog.service.gptp.last.if1` | 786,312 | 7.863 | 10 | 10 | fits | 133,645 | 123 | 0.458 |
| an ENTITY_AVAILABLE behind a full adp ring | `backlog.adp_available.if0` | 661,915 | 6.619 | 20 | 20 | fits | 163,986 | 161 | 0.531 |
| ADP record released under the composed load, first | `backlog-adp.service.adp.first.if0` | 461,255 | 4.613 | 20 | 200 | fits | 156,201 | 134 | 0.537 |
| ADP record released under the composed load, last | `backlog-adp.service.adp.last.if0` | 792,514 | 7.925 | 20 | 200 | fits | 163,986 | 161 | 0.531 |
| ACMP record released under the composed load, first | `backlog-adp.service.acmp.first.if0` | 463,327 | 4.633 | 20 | 20 | fits | 156,201 | 134 | 0.537 |
| ACMP record released under the composed load, last | `backlog-adp.service.acmp.last.if0` | 794,366 | 7.944 | 20 | 20 | fits | 163,986 | 161 | 0.531 |
| AECP record released under the composed load, first | `backlog-adp.service.aecp.first.if0` | 149,464 | 1.495 | 20 | 24 | fits | 149,650 | 125 | 0.283 |
| AECP record released under the composed load, last | `backlog-adp.service.aecp.last.if1` | 465,977 | 4.660 | 20 | 24 | fits | 156,201 | 134 | 0.537 |
| MAAP record released under the composed load, first | `backlog-adp.service.maap.first.if0` | 465,911 | 4.659 | 20 | 50 | fits | 156,201 | 134 | 0.537 |
| MAAP record released under the composed load, last | `backlog-adp.service.maap.last.if0` | 797,390 | 7.974 | 20 | 50 | fits | 163,986 | 161 | 0.531 |
| SRP record released under the composed load, first | `backlog-adp.service.srp.first.if0` | 924,622 | 9.246 | 20 | 20 | fits | 127,298 | 93 | 0.692 |
| SRP record released under the composed load, last | `backlog-adp.service.srp.last.if1` | 1,493,784 | 14.938 | 20 | 20 | fits | 80,857 | 69 | 0.741 |
| GPTP record released under the composed load, first | `backlog-adp.service.gptp.first.if0` | 462,409 | 4.624 | 10 | 10 | fits | 156,201 | 134 | 0.537 |
| GPTP record released under the composed load, last | `backlog-adp.service.gptp.last.if1` | 920,516 | 9.205 | 10 | 10 | fits | 127,298 | 93 | 0.692 |
| an ENTITY_AVAILABLE behind the adp ring, its bucket refilling (observed) | `backlog.adp_available_refill.if0` | 19,872 | 0.199 | 20 | 20 | fits | 34,395 | 21 | 0.775 |
| ADP record released under the composed load, first | `backlog-adp-refill.service.adp.first.if0` | 461,255 | 4.613 | 20 | 200 | fits | 156,201 | 134 | 0.537 |
| ADP record released under the composed load, last | `backlog-adp-refill.service.adp.last.if0` | 43,468 | 0.435 | 20 | 200 | fits | 34,395 | 21 | 0.775 |
| ACMP record released under the composed load, first | `backlog-adp-refill.service.acmp.first.if0` | 463,327 | 4.633 | 20 | 20 | fits | 156,201 | 134 | 0.537 |
| ACMP record released under the composed load, last | `backlog-adp-refill.service.acmp.last.if0` | 792,166 | 7.922 | 20 | 20 | fits | 161,786 | 158 | 0.490 |
| AECP record released under the composed load, first | `backlog-adp-refill.service.aecp.first.if0` | 149,464 | 1.495 | 20 | 24 | fits | 149,650 | 125 | 0.283 |
| AECP record released under the composed load, last | `backlog-adp-refill.service.aecp.last.if1` | 465,977 | 4.660 | 20 | 24 | fits | 156,201 | 134 | 0.537 |
| MAAP record released under the composed load, first | `backlog-adp-refill.service.maap.first.if0` | 465,911 | 4.659 | 20 | 50 | fits | 156,201 | 134 | 0.537 |
| MAAP record released under the composed load, last | `backlog-adp-refill.service.maap.last.if0` | 795,190 | 7.952 | 20 | 50 | fits | 161,786 | 158 | 0.490 |
| SRP record released under the composed load, first | `backlog-adp-refill.service.srp.first.if0` | 924,835 | 9.248 | 20 | 20 | fits | 129,711 | 102 | 0.718 |
| SRP record released under the composed load, last | `backlog-adp-refill.service.srp.last.if1` | 1,482,022 | 14.820 | 20 | 20 | fits | 68,246 | 56 | 0.756 |
| GPTP record released under the composed load, first | `backlog-adp-refill.service.gptp.first.if0` | 462,409 | 4.624 | 10 | 10 | fits | 156,201 | 134 | 0.537 |
| GPTP record released under the composed load, last | `backlog-adp-refill.service.gptp.last.if1` | 920,729 | 9.207 | 10 | 10 | fits | 129,711 | 102 | 0.718 |
| a response with 7 frames owed ahead of it | `backlog.owed.if0` | 6,471,470 | 64.715 | 20 | 20 | MISS ceiling | 28,464 | 15 | 0.675 |
| an ACMP command behind the owed input | `backlog.owed_behind0.if0` | 6,506,996 | 65.070 | 20 | 20 | MISS ceiling | 34,164 | 29 | 0.719 |
| an ACMP command behind the owed input | `backlog.owed_behind1.if0` | 6,533,957 | 65.340 | 20 | 20 | MISS ceiling | 28,453 | 15 | 0.659 |
| an ACMP command behind the owed input | `backlog.owed_behind2.if0` | 6,562,184 | 65.622 | 20 | 20 | MISS ceiling | 28,405 | 15 | 0.674 |
| an ACMP command behind the owed input | `backlog.owed_behind3.if0` | 6,590,669 | 65.907 | 20 | 20 | MISS ceiling | 28,469 | 15 | 0.659 |
| ADP record released under the composed load, first | `backlog-owed.service.adp.first.if0` | 154,635 | 1.546 | 20 | 200 | fits | 155,774 | 181 | 0.485 |
| ADP record released under the composed load, last | `backlog-owed.service.adp.last.if1` | 505,977 | 5.060 | 20 | 200 | fits | 152,840 | 139 | 0.456 |
| ACMP record released under the composed load, first | `backlog-owed.service.acmp.first.if0` | 149,165 | 1.492 | 20 | 20 | fits | 155,774 | 181 | 0.485 |
| ACMP record released under the composed load, last | `backlog-owed.service.acmp.last.if0` | 6,330,877 | 63.309 | 20 | 20 | MISS ceiling | 75,252 | 37 | 0.608 |
| AECP record released under the composed load, first | `backlog-owed.service.aecp.first.if0` | 353,071 | 3.531 | 20 | 24 | fits | 199,118 | 186 | 0.430 |
| AECP record released under the composed load, last | `backlog-owed.service.aecp.last.if1` | 6,335,511 | 63.355 | 20 | 24 | MISS ceiling | 75,252 | 37 | 0.608 |
| MAAP record released under the composed load, first | `backlog-owed.service.maap.first.if0` | 152,897 | 1.529 | 20 | 50 | fits | 155,774 | 181 | 0.485 |
| MAAP record released under the composed load, last | `backlog-owed.service.maap.last.if0` | 351,619 | 3.516 | 20 | 50 | fits | 199,118 | 186 | 0.430 |
| SRP record released under the composed load, first | `backlog-owed.service.srp.first.if0` | 624,595 | 6.246 | 20 | 20 | fits | 120,202 | 80 | 0.788 |
| SRP record released under the composed load, last | `backlog-owed.service.srp.last.if1` | 1,077,268 | 10.773 | 20 | 20 | fits | 103,129 | 88 | 0.735 |
| GPTP record released under the composed load, first | `backlog-owed.service.gptp.first.if0` | 150,307 | 1.503 | 10 | 10 | fits | 155,774 | 181 | 0.485 |
| GPTP record released under the composed load, last | `backlog-owed.service.gptp.last.if1` | 621,401 | 6.214 | 10 | 10 | fits | 120,202 | 80 | 0.788 |
| Pdelay_Req -> Pdelay_Resp (responder turnaround) | `gptp.pdelay_resp.if0` | 26,903 | 0.269 | 10 | 10 | fits | 39,176 | 23 | 0.789 |
| Pdelay_Req -> Pdelay_Resp (responder turnaround) | `gptp.pdelay_resp.if0` | 31,258 | 0.313 | 10 | 10 | fits | 39,263 | 23 | 0.791 |

Bounded waits that timed out (the probe is graded on what the log holds):

- none
