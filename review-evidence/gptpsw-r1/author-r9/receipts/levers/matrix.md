# Each configuration measured on the gPTP legs (the backlog family, gptp-slave, gptp-master) at 8x8/1if and 8x8/2if, d2df1a3f plus the patch named
# none = hr-out3 (d2df1a3f); 1 = l1 (admission in the rotation, cost 400 us); 3 = l3o (the divide); 1+3 = l3; 1' = l1b (the stated channel tier 1's last); 1'+3 = l13b (= e9e34621's firmware)
# held rows: egress_ledger.py at 8x8/1if, each row's gPTP measurement less the plain image's at d2df1a3f (hr-out3/plain-8x8-1if); gPTP record service: the gptp *.last probes
| Configuration | 8x8/1if passes over 2 ms | worst pass, ms (1if / 2if) | held rows above plain, ms (max) | gPTP record service, ms (max, 1if / 2if) | turnaround, ms (max) |
|---|---:|---|---:|---|---:|
| none (d2df1a3f) | 1 (2if: 0) | 2.067 / 1.991 | +0.342 | 7.807 / 9.207 | 0.313 |
| 1: admission, cost 400 us, in the rotation | 0 (2if: 0) | 1.947 / 1.900 | +0.683 | 6.698 / 9.295 | 0.385 |
| 3: divide without variable shifts | 1 (2if: 0) | 2.112 / 1.944 | +0.461 | 6.470 / 7.894 | 0.202 |
| 1+3 | 1 (2if: 0) | 2.061 / 1.920 | +0.347 | 7.860 / 8.081 | 0.324 |
| 1': admission, the stated channel tier 1's last | 0 (2if: 0) | 1.850 / 1.910 | +0.413 | 7.987 / 10.926 | 0.304 |
| 1'+3 | 0 (2if: 0) | 1.838 / 1.903 | +0.489 | 7.732 / 10.569 | 0.243 |
