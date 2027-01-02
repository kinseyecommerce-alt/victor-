# Regular batch 49: one NIFTY option position per expiry instead of three

Promised to the owner on 31 Dec 2026 after a fall put three option sellers under water at once. Rules fixed in `regular_batch49.py` and
committed (7e84367) before any result; run once. 257 expiries with two or three positions, 24 May 2021 - 2 Jul 2026, real 1-minute option
prices, the app's loss limits, Rs 1 lakh of maximum loss a position. N = 351,362 + 5 = 351,367.

**No version passes, with the same money or with less. The three positions stay as they are.** (Rs lakh after costs, per expiry)

| Version | net, one unit | worst expiry | deepest fall | net, three units (same money as now) | worst | deepest fall |
|---|---|---|---|---|---|---|
| **now: all three** | | | | **+16.9** | -1.30 | 3.32 |
| ONLY_W vrp_winged | +4.9 | -0.49 | 1.24 | +14.7 | -1.48 | 3.71 |
| ONLY_I opt_ic2510 | +8.2 | -0.75 | 2.19 | +24.6 | -2.24 | 6.57 |
| ONLY_F opt_wcfri | +3.8 | -0.98 | 1.46 | +11.4 | -2.95 | 4.38 |
| TURN_W vrp_winged, then opt_wcfri | +5.7 | -0.49 | 1.03 | +17.1 | -1.48 | 3.10 |
| TURN_I opt_ic2510, then opt_wcfri | +8.6 | -0.75 | 2.09 | +25.7 | -2.24 | 6.25 |

- **Same money:** more profit (ONLY_I, TURN_I) comes with about twice the deepest fall; TURN_W is a tie with a larger worst expiry. Every version is
  behind `now` in one of the two halves of DISCOVERY.
- **Less money:** the falls get smaller because the position is a third, and the profit falls by 49 - 77 %, far beyond the allowed 20 %.
- The three do fall together (43 of 235 expiries with all three; correlation 0.53 - 0.73), but not fully: spread over three, the falls are
  smaller than in any single one of them at the same money, TURN_W aside.
- The real lever is the SIZE: a third of the money in all three is a third of every loss and of every gain.
- Limits: no unseen year; results counted at the end of an expiry, not inside it; old settlement and exit at 15:15.
- Do not retest: no other choice, order or split of these three strategies.
