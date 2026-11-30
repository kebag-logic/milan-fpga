### 8x8-1if

Clock: CPU 100 MHz on sys, the product's split CPU clock, bus 100 MHz.

4 of 19 paths and 7 of 59 probe instances miss their budget.

| Path | Interface | Worst instance | ms (bound) | Verdict | Records ahead | Instances | Misses |
|---|---:|---|---:|---|---:|---:|---:|
| an ACMP command behind a full acmp ring | 0 | `backlog.acmp_command.if0` (backlog) | 6.495 (7.076) | fits | 11 acmp | 1 | 0 |
| an ENTITY_AVAILABLE behind a full adp ring | 0 | `backlog.adp_available.if0` (backlog-adp) | 6.991 (7.859) | fits | 7 adp | 1 | 0 |
| an ENTITY_AVAILABLE behind the adp ring, its bucket refilling (observed) | 0 | `backlog.adp_available_refill.if0` (backlog-adp-refill) | 0.141 (0.510) | fits | 0 adp | 1 | 0 |
| an event behind 15 others | 0 | `backlog.event.if0` (backlog) | 1.744 (2.406) | fits | 15 events | 1 | 0 |
| a response with 7 frames owed ahead of it | 0 | `backlog.owed.if0` (backlog-owed) | 64.399 (64.655) | MISS ceiling | 7 acmp | 1 | 1 |
| an ACMP command behind the owed input | 0 | `backlog.owed_behind3.if0` (backlog-owed) | 65.333 (65.590) | MISS ceiling | 11 acmp | 4 | 4 |
| Pdelay_Req -> Pdelay_Resp (responder turnaround) | 0 | `gptp.pdelay_resp.if0` (gptp-slave) | 0.231 (0.627) | fits | 0 gptp | 2 | 0 |
| ACMP record released under the composed load, first | 0 | `backlog-adp.service.acmp.first.if0` (backlog-adp) | 4.719 | fits | 0 acmp | 4 | 0 |
| ACMP record released under the composed load, last | 0 | `backlog-owed.service.acmp.last.if0` (backlog-owed) | 63.227 | MISS ceiling | 11 acmp | 4 | 1 |
| ADP record released under the composed load, first | 0 | `backlog.service.adp.first.if0` (backlog) | 4.735 | fits | 0 adp | 4 | 0 |
| ADP record released under the composed load, last | 0 | `backlog-adp.service.adp.last.if0` (backlog-adp) | 7.800 | fits | 7 adp | 4 | 0 |
| AECP record released under the composed load, first | 0 | `backlog-owed.service.aecp.first.if0` (backlog-owed) | 3.560 | fits | 0 aecp | 4 | 0 |
| AECP record released under the composed load, last | 0 | `backlog-owed.service.aecp.last.if0` (backlog-owed) | 63.268 | MISS ceiling | 15 aecp | 4 | 1 |
| GPTP record released under the composed load, first | 0 | `backlog-adp.service.gptp.first.if0` (backlog-adp) | 4.710 | fits | 0 gptp | 4 | 0 |
| GPTP record released under the composed load, last | 0 | `backlog-adp.service.gptp.last.if0` (backlog-adp) | 7.807 | fits | 6 gptp | 4 | 0 |
| MAAP record released under the composed load, first | 0 | `backlog-adp.service.maap.first.if0` (backlog-adp) | 4.745 | fits | 0 maap | 4 | 0 |
| MAAP record released under the composed load, last | 0 | `backlog-adp.service.maap.last.if0` (backlog-adp) | 7.843 | fits | 6 maap | 4 | 0 |
| SRP record released under the composed load, first | 0 | `backlog-adp.service.srp.first.if0` (backlog-adp) | 7.842 | fits | 0 srp | 4 | 0 |
| SRP record released under the composed load, last | 0 | `backlog-adp.service.srp.last.if0` (backlog-adp) | 12.837 | fits | 31 srp | 4 | 0 |

Composed windows: a window that left its load unreleased ran its passes without that work, so its longest pass is a lower bound.

| Group | Event records held at its opening | Window ms | Passes in it | Longest pass, CPU cycles (ms) | Load released | Unreleased |
|---|---:|---:|---:|---:|---|---|
| backlog | 0 | 8.500 | 9 | 163,752 (1.638) | yes | - |
| backlog-adp | 0 | 13.499 | 12 | 157,546 (1.575) | yes | - |
| backlog-adp-refill | 0 | 40.921 | 31 | 157,546 (1.575) | yes | - |
| backlog-owed | 0 | 66.127 | 24 | 206,711 (2.067) | yes | - |

Composed maximum over the 4 backlog windows: 206,711 CPU cycles (2.067 ms), backlog-owed.
Over the windows that released their whole load only: 206,711 (2.067 ms), backlog-owed.

Per-pass share (share.py): 20 ms over 10 passes, 2.000 ms, 200,000 CPU cycles. A work pass over it is a finding whatever the rows say.

| Group | Work passes | Over the share | Longest pass, CPU cycles (ms) | Verdict |
|---|---:|---:|---:|---|
| backlog | 952 | 0 | 163,752 (1.638) | fits |
| backlog-adp | 992 | 0 | 157,546 (1.575) | fits |
| backlog-adp-refill | 1011 | 0 | 157,546 (1.575) | fits |
| backlog-owed | 988 | 1 | 206,711 (2.067) | OVER the share |
| gptp-slave | 603 | 0 | 105,343 (1.053) | fits |
| gptp-master | 594 | 0 | 93,189 (0.932) | fits |

Passes that carry the store's step (THE STEP), and the longest step's own CPU time, the store's and its flash port's:

| Group | Passes | Longest, CPU cycles (ms) | Longest step, CPU cycles (ms) |
|---|---:|---:|---:|
| backlog | 266 | 27,284 (0.273) | 3,480 (0.035) |
| backlog-adp | 271 | 27,284 (0.273) | 3,480 (0.035) |
| backlog-adp-refill | 274 | 27,284 (0.273) | 3,480 (0.035) |
| backlog-owed | 277 | 27,284 (0.273) | 3,480 (0.035) |
| gptp-slave | 165 | 27,267 (0.273) | 3,480 (0.035) |
| gptp-master | 165 | 27,178 (0.272) | 3,480 (0.035) |

Longest pass that carries a step: 27,284 CPU cycles (0.273 ms), backlog; longest step: 3,480 (0.035 ms), backlog.

| Path | Probe | CPU cycles | ms | Budget (+W) ms | Ceiling ms | Verdict | Taking pass cycles | Mailbox accesses (model) | Fetch share |
|---|---|---:|---:|---:|---:|---|---:|---:|---:|
| an event behind 15 others | `backlog.event.if0` | 174,428 | 1.744 | 20 | 200 | fits | 76,871 | 78 | 0.584 |
| an ACMP command behind a full acmp ring | `backlog.acmp_command.if0` | 649,483 | 6.495 | 20 | 20 | fits | 68,790 | 182 | 0.240 |
| ADP record released under the composed load, first | `backlog.service.adp.first.if0` | 473,518 | 4.735 | 20 | 200 | fits | 154,990 | 90 | 0.455 |
| ADP record released under the composed load, last | `backlog.service.adp.last.if0` | 637,960 | 6.380 | 20 | 200 | fits | 154,608 | 138 | 0.366 |
| ACMP record released under the composed load, first | `backlog.service.acmp.first.if0` | 468,622 | 4.686 | 20 | 20 | fits | 154,990 | 90 | 0.455 |
| ACMP record released under the composed load, last | `backlog.service.acmp.last.if0` | 701,634 | 7.016 | 20 | 20 | fits | 68,790 | 182 | 0.240 |
| AECP record released under the composed load, first | `backlog.service.aecp.first.if0` | 162,861 | 1.629 | 20 | 24 | fits | 163,752 | 121 | 0.368 |
| AECP record released under the composed load, last | `backlog.service.aecp.last.if0` | 471,846 | 4.718 | 20 | 24 | fits | 154,990 | 90 | 0.455 |
| MAAP record released under the composed load, first | `backlog.service.maap.first.if0` | 471,780 | 4.718 | 20 | 50 | fits | 154,990 | 90 | 0.455 |
| MAAP record released under the composed load, last | `backlog.service.maap.last.if0` | 636,442 | 6.364 | 20 | 50 | fits | 154,608 | 138 | 0.366 |
| SRP record released under the composed load, first | `backlog.service.srp.first.if0` | 705,166 | 7.052 | 20 | 20 | fits | 68,790 | 182 | 0.240 |
| SRP record released under the composed load, last | `backlog.service.srp.last.if0` | 800,126 | 8.001 | 20 | 20 | fits | 38,898 | 114 | 0.186 |
| GPTP record released under the composed load, first | `backlog.service.gptp.first.if0` | 469,190 | 4.692 | 10 | 10 | fits | 154,990 | 90 | 0.455 |
| GPTP record released under the composed load, last | `backlog.service.gptp.last.if0` | 633,756 | 6.338 | 10 | 10 | fits | 154,608 | 138 | 0.366 |
| an ENTITY_AVAILABLE behind a full adp ring | `backlog.adp_available.if0` | 699,088 | 6.991 | 20 | 20 | fits | 152,895 | 154 | 0.610 |
| ADP record released under the composed load, first | `backlog-adp.service.adp.first.if0` | 470,391 | 4.704 | 20 | 200 | fits | 153,448 | 129 | 0.527 |
| ADP record released under the composed load, last | `backlog-adp.service.adp.last.if0` | 779,966 | 7.800 | 20 | 200 | fits | 152,895 | 154 | 0.610 |
| ACMP record released under the composed load, first | `backlog-adp.service.acmp.first.if0` | 471,889 | 4.719 | 20 | 20 | fits | 153,448 | 129 | 0.527 |
| ACMP record released under the composed load, last | `backlog-adp.service.acmp.last.if0` | 781,244 | 7.812 | 20 | 20 | fits | 152,895 | 154 | 0.610 |
| AECP record released under the composed load, first | `backlog-adp.service.aecp.first.if0` | 157,360 | 1.574 | 20 | 24 | fits | 157,546 | 118 | 0.352 |
| AECP record released under the composed load, last | `backlog-adp.service.aecp.last.if0` | 474,539 | 4.745 | 20 | 24 | fits | 153,448 | 129 | 0.527 |
| MAAP record released under the composed load, first | `backlog-adp.service.maap.first.if0` | 474,473 | 4.745 | 20 | 50 | fits | 153,448 | 129 | 0.527 |
| MAAP record released under the composed load, last | `backlog-adp.service.maap.last.if0` | 784,268 | 7.843 | 20 | 50 | fits | 152,895 | 154 | 0.610 |
| SRP record released under the composed load, first | `backlog-adp.service.srp.first.if0` | 784,202 | 7.842 | 20 | 20 | fits | 152,895 | 154 | 0.610 |
| SRP record released under the composed load, last | `backlog-adp.service.srp.last.if0` | 1,283,681 | 12.837 | 20 | 20 | fits | 88,702 | 81 | 0.729 |
| GPTP record released under the composed load, first | `backlog-adp.service.gptp.first.if0` | 470,971 | 4.710 | 10 | 10 | fits | 153,448 | 129 | 0.527 |
| GPTP record released under the composed load, last | `backlog-adp.service.gptp.last.if0` | 780,670 | 7.807 | 10 | 10 | fits | 152,895 | 154 | 0.610 |
| an ENTITY_AVAILABLE behind the adp ring, its bucket refilling (observed) | `backlog.adp_available_refill.if0` | 14,095 | 0.141 | 20 | 20 | fits | 30,345 | 20 | 0.739 |
| ADP record released under the composed load, first | `backlog-adp-refill.service.adp.first.if0` | 470,391 | 4.704 | 20 | 200 | fits | 153,448 | 129 | 0.527 |
| ADP record released under the composed load, last | `backlog-adp-refill.service.adp.last.if0` | 34,615 | 0.346 | 20 | 200 | fits | 30,345 | 20 | 0.739 |
| ACMP record released under the composed load, first | `backlog-adp-refill.service.acmp.first.if0` | 471,889 | 4.719 | 20 | 20 | fits | 153,448 | 129 | 0.527 |
| ACMP record released under the composed load, last | `backlog-adp-refill.service.acmp.last.if0` | 769,276 | 7.693 | 20 | 20 | fits | 140,927 | 143 | 0.592 |
| AECP record released under the composed load, first | `backlog-adp-refill.service.aecp.first.if0` | 157,360 | 1.574 | 20 | 24 | fits | 157,546 | 118 | 0.352 |
| AECP record released under the composed load, last | `backlog-adp-refill.service.aecp.last.if0` | 474,539 | 4.745 | 20 | 24 | fits | 153,448 | 129 | 0.527 |
| MAAP record released under the composed load, first | `backlog-adp-refill.service.maap.first.if0` | 474,473 | 4.745 | 20 | 50 | fits | 153,448 | 129 | 0.527 |
| MAAP record released under the composed load, last | `backlog-adp-refill.service.maap.last.if0` | 772,300 | 7.723 | 20 | 50 | fits | 140,927 | 143 | 0.592 |
| SRP record released under the composed load, first | `backlog-adp-refill.service.srp.first.if0` | 772,234 | 7.722 | 20 | 20 | fits | 140,927 | 143 | 0.592 |
| SRP record released under the composed load, last | `backlog-adp-refill.service.srp.last.if0` | 1,272,895 | 12.729 | 20 | 20 | fits | 88,772 | 81 | 0.729 |
| GPTP record released under the composed load, first | `backlog-adp-refill.service.gptp.first.if0` | 470,971 | 4.710 | 10 | 10 | fits | 153,448 | 129 | 0.527 |
| GPTP record released under the composed load, last | `backlog-adp-refill.service.gptp.last.if0` | 768,702 | 7.687 | 10 | 10 | fits | 140,927 | 143 | 0.592 |
| a response with 7 frames owed ahead of it | `backlog.owed.if0` | 6,439,860 | 64.399 | 20 | 20 | MISS ceiling | 24,208 | 14 | 0.592 |
| an ACMP command behind the owed input | `backlog.owed_behind0.if0` | 6,463,743 | 64.637 | 20 | 20 | MISS ceiling | 23,625 | 14 | 0.535 |
| an ACMP command behind the owed input | `backlog.owed_behind1.if0` | 6,486,936 | 64.869 | 20 | 20 | MISS ceiling | 23,298 | 14 | 0.545 |
| an ACMP command behind the owed input | `backlog.owed_behind2.if0` | 6,510,120 | 65.101 | 20 | 20 | MISS ceiling | 23,203 | 14 | 0.547 |
| an ACMP command behind the owed input | `backlog.owed_behind3.if0` | 6,533,335 | 65.333 | 20 | 20 | MISS ceiling | 23,358 | 14 | 0.547 |
| ADP record released under the composed load, first | `backlog-owed.service.adp.first.if0` | 149,994 | 1.500 | 20 | 200 | fits | 151,925 | 141 | 0.528 |
| ADP record released under the composed load, last | `backlog-owed.service.adp.last.if0` | 493,401 | 4.934 | 20 | 200 | fits | 137,312 | 161 | 0.638 |
| ACMP record released under the composed load, first | `backlog-owed.service.acmp.first.if0` | 145,098 | 1.451 | 20 | 20 | fits | 151,925 | 141 | 0.528 |
| ACMP record released under the composed load, last | `backlog-owed.service.acmp.last.if0` | 6,322,726 | 63.227 | 20 | 20 | MISS ceiling | 90,406 | 43 | 0.507 |
| AECP record released under the composed load, first | `backlog-owed.service.aecp.first.if0` | 356,023 | 3.560 | 20 | 24 | fits | 206,711 | 179 | 0.459 |
| AECP record released under the composed load, last | `backlog-owed.service.aecp.last.if0` | 6,326,786 | 63.268 | 20 | 24 | MISS ceiling | 90,406 | 43 | 0.507 |
| MAAP record released under the composed load, first | `backlog-owed.service.maap.first.if0` | 148,256 | 1.483 | 20 | 50 | fits | 151,925 | 141 | 0.528 |
| MAAP record released under the composed load, last | `backlog-owed.service.maap.last.if0` | 491,883 | 4.919 | 20 | 50 | fits | 137,312 | 161 | 0.638 |
| SRP record released under the composed load, first | `backlog-owed.service.srp.first.if0` | 491,817 | 4.918 | 20 | 20 | fits | 137,312 | 161 | 0.638 |
| SRP record released under the composed load, last | `backlog-owed.service.srp.last.if0` | 936,638 | 9.366 | 20 | 20 | fits | 48,661 | 35 | 0.787 |
| GPTP record released under the composed load, first | `backlog-owed.service.gptp.first.if0` | 145,666 | 1.457 | 10 | 10 | fits | 151,925 | 141 | 0.528 |
| GPTP record released under the composed load, last | `backlog-owed.service.gptp.last.if0` | 489,197 | 4.892 | 10 | 10 | fits | 137,312 | 161 | 0.638 |
| Pdelay_Req -> Pdelay_Resp (responder turnaround) | `gptp.pdelay_resp.if0` | 23,085 | 0.231 | 10 | 10 | fits | 34,666 | 16 | 0.760 |
| Pdelay_Req -> Pdelay_Resp (responder turnaround) | `gptp.pdelay_resp.if0` | 22,962 | 0.230 | 10 | 10 | fits | 34,737 | 16 | 0.763 |

Bounded waits that timed out (the probe is graded on what the log holds):

- none
