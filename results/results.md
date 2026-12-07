| scenario | protocol | priority | pdr | pdr_SOS | pdr_MEDICAL | pdr_INFO | avg_delay | delay_SOS | avg_hops | overhead | tx_ctrl | route_breaks | avg_recovery |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| S1 Normal network | flood | on | 99.0 | 99.34 | 99.46 | 98.82 | 3.18 | 3.11 | 3.18 | 28.4 | 0.0 | 0.0 | 0.0 |
| S1 Normal network | aodv | on | 99.0 | 99.34 | 99.46 | 98.82 | 3.38 | 3.28 | 3.18 | 3.93 | 217.2 | 0.0 | 0.0 |
| S2 Node failure + recovery | flood | on | 94.26 | 96.1 | 95.96 | 93.48 | 3.02 | 3.02 | 3.01 | 25.02 | 0.0 | 0.0 | 0.0 |
| S2 Node failure + recovery | aodv | on | 90.2 | 92.26 | 92.18 | 89.28 | 3.2 | 3.15 | 2.96 | 5.95 | 234.4 | 1.4 | 4.0 |
| S3 Congestion | aodv | off | 36.06 | 37.24 | 34.98 | 36.24 | 18.64 | 18.73 | 2.82 | 4.03 | 237.0 | 0.0 | 0.0 |
| S3 Congestion | aodv | on | 36.64 | 98.92 | 78.1 | 15.86 | 13.68 | 3.84 | 2.95 | 3.93 | 244.0 | 0.0 | 0.0 |
| S4 Mobile nodes | flood | on | 92.94 | 94.88 | 92.66 | 92.74 | 3.03 | 3.01 | 3.03 | 28.17 | 0.0 | 0.0 | 0.0 |
| S4 Mobile nodes | aodv | on | 70.4 | 71.94 | 73.3 | 69.48 | 8.22 | 7.01 | 3.88 | 25.02 | 2408.0 | 157.6 | 12.79 |
