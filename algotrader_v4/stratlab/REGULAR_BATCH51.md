# Regular batch 51: when NOT to sell options

Owner's request of Dec 2026 (skip selling after a sharp rise in volatility). Rules fixed in `regular_batch51.py` and committed (e29e33e) before any
result; run once. N = 351,373 + 5 = 351,378. **Next batch number: 52.**

**None of the five filters passes, and every one lowers the profit: the days they skip earned money.** (Rs lakh, the studies' sizes)

| Group | Filter | entry days | skipped | net without / with the filter | deepest fall without / with |
|---|---|---|---|---|---|
| HELD (vrp_winged, opt_ic2510, opt_wcfri) | JUMP1: VIX +10 % in a day | 286 | 7 | 17.5 / 16.4 | 3.1 / 4.2 |
| HELD | CHEAP: NIFTY's 10-day volatility above VIX | 286 | 48 | 17.5 / 11.3 | 3.1 / 3.7 |
| EXPIRY (12 expiry-day sellers) | JUMP1 | 399 | 12 | 14.9 / 14.5 | 1.7 / 1.7 |
| EXPIRY | JUMP5: the app's brake, +25 % in 5 days | 399 | 12 | 14.9 / 13.5 | 1.7 / 1.7 |
| EXPIRY | CHEAP | 399 | 74 | 14.9 / 10.4 | 1.7 / 1.2 |

- JUMP1 and JUMP5 have only 3 to 6 skipped days in DISCOVERY (15 were asked): a sharp jump on an entry day is rare, so these three say little.
- CHEAP skips enough days: 32 of 48 and 58 of 74 of them made money. It loses in both halves for both groups.
- EXPIRY/CHEAP does make the deepest fall 29 % smaller, for 30 % less profit: the same as trading a smaller size.
- The opposite (selling MORE on those days) was not asked before the result and is not read out of it.
- The frozen text says eleven expiry-day sellers; the code and the result hold twelve (ten NIFTY, two SENSEX). No rule depends on that word.
- Limits: one in five years of each kind of crash at best; VIX daily closes only; real costs taken, 1 % a fill assumed.
- Do not retest: no other VIX jump, window or volatility comparison as a skip rule for these sellers. The VIX brake on HELD stays as it is.
