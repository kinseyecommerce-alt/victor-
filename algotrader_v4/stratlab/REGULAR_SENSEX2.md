# Regular batch 12: ten more NIFTY option rules on SENSEX (`stratlab/regular_sensex2.py`)

Owner's request 24 Dec 2026: find more like the two SENSEX straddles. Rules committed (94effb7) before any result; run once,
not tuned. Research only. N = 350,877. Same data as `REGULAR_SENSEX.md` (682 sessions, 144 expiry days, 7 Aug 2023 .. 2 Jul
2026) plus India VIX. Before the run the code reproduced the NIFTY studies' trade counts and nets exactly.

**Result: none of the ten is added.** Six passed the first 70 % of the days and then lost, went flat or hung on three trades in
the last 30 %. The 10:30 and 12:00 straddles of batch 11 stay the only SENSEX rules that held up.

Net in Rs after costs. NIFTY correlation: net per week against the same rule on NIFTY.

| rule | trades | net | PF | DISCOVERY half 1 / half 2 | FINAL (PF) | corr. NIFTY | verdict |
|---|---:|---:|---:|---:|---:|---:|---|
| PREM30 | 144 | +10,127 | 1.08 | +8,511 / -819 | - | -0.074 | screen fails (second half loses) |
| PREM30_SL100 | 144 | +17,079 | 1.48 | +8,273 / +10,063 | -1,257 (0.89) | -0.023 | FINAL loses |
| STRG05_SL50 | 144 | +53,019 | 1.78 | +14,308 / +41,245 | -2,534 (0.85) | -0.244 | FINAL loses |
| STRG05_SL50-t1 | 144 | +8,885 | 1.09 | +30,761 / -4,228 | - | 0.145 | screen fails |
| SELL_ST_30 | 189 | +228,957 | 1.50 | +159,745 / +68,688 | +525 (1.00) | 0.829 | FINAL flat; same bet as on NIFTY |
| ON_STG_T1 | 144 | +17,137 | 1.27 | +5,181 / +766 | +11,190 (1.47) | -0.082 | loses without its 3 best trades |
| NK_K1 | 144 | +52,543 | 1.19 | +48,932 / +24,999 | -21,388 (0.77) | 0.034 | FINAL loses |
| NK_K2 | 140 | +29,983 | 1.10 | -339 / +330 | - | 0.223 | screen fails |
| NK_K3 | 138 | +16,991 | 1.04 | +55,977 / -26,532 | - | 0.324 | screen fails |
| NK_K4 | 96 | +124,910 | 1.61 | +67,022 / +48,544 | +9,344 (1.14) | 0.036 | loses without its 3 best trades |
