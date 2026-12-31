# Regular batch 29: NIFTY futures sold as a cover when the index falls (31 Dec 2026)

Owner's question the morning after a fall put the three NIFTY option sellers Rs 3 lakh under water: is there no strategy for a
falling market? Study `regular_batch29.py`, rules and judging frozen in commit 0ab895f before any result; run once.

12 trials (3 strategies x 4 versions), **N = 351,138 + 12 = 351,150**. NIFTY 1-minute option prices, 1,254 sessions 24 May 2021 -
2 Jul 2026, DISCOVERY to 10 Dec 2024. Entries, strikes and sizes as batch 27. **Cover**: a completed 1-minute index close at or
below the sold put's strike -> futures sold at the next minute's open; a close 0.25 % above it -> bought back. **ADD_50 / _100**: on
half / all units, beside the app's loss limit (2 / 1 / 3 credits). **SWAP_50 / _100**: instead of it.

## Result: no version passes, the cover costs money in all 12

Rs thousand after costs. "Used / worse" = trades in which the cover was used / of those, how many the present rule ended better.
"Cover" = the futures' own money. "Raw" = before the assumed slippage.

| Strategy | Version | Net | PF | Wins | Worst trade | Drawdown | Used / worse | Cover | t | Raw |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| vrp_winged | now (loss limit) | +490 | 1.36 | 72 % | -49 | 124 | | | | +568 |
|  | no limit, no cover | +155 | 1.09 | 79 % | -94 | 303 | | | | +231 |
| | ADD_50 | +343 | 1.26 | 69 % | -59 | 128 | 45 / 24 | -147 | -1.82 | +482 |
| | ADD_100 | +116 | 1.07 | 69 % | -81 | 184 | 45 / 23 | -374 | -1.78 | +338 |
| | SWAP_50 | -60 | 0.97 | 74 % | -80 | 296 | 52 / 38 | -215 | -2.16 | +97 |
| | SWAP_100 | -375 | 0.83 | 74 % | -151 | 508 | 52 / 31 | -530 | -1.81 | -106 |
| opt_ic2510 | now (loss limit) | +820 | 1.23 | 57 % | -75 | 219 | | | | +1140 |
|  | no limit, no cover | -49 | 0.99 | 70 % | -107 | 670 | | | | +275 |
| | ADD_50 | -99 | 0.97 | 52 % | -115 | 570 | 82 / 44 | -919 | -2.37 | +487 |
| | ADD_100 | -1043 | 0.79 | 53 % | -199 | 1461 | 82 / 44 | -1862 | -2.31 | -162 |
| | SWAP_50 | -927 | 0.81 | 62 % | -220 | 1234 | 86 / 57 | -877 | -2.43 | -309 |
| | SWAP_100 | -1916 | 0.71 | 60 % | -369 | 2224 | 86 / 50 | -1867 | -2.09 | -969 |
| opt_wcfri | now (loss limit) | +392 | 1.36 | 79 % | -98 | 146 | | | | +454 |
|  | no limit, no cover | +61 | 1.04 | 82 % | -98 | 234 | | | | +122 |
| | ADD_50 | +142 | 1.12 | 75 % | -98 | 173 | 37 / 21 | -250 | -1.62 | +251 |
| | ADD_100 | -198 | 0.87 | 75 % | -121 | 346 | 37 / 21 | -590 | -1.57 | -19 |
| | SWAP_50 | -180 | 0.88 | 77 % | -98 | 327 | 42 / 31 | -241 | -2.59 | -58 |
| | SWAP_100 | -554 | 0.71 | 77 % | -170 | 656 | 42 / 28 | -615 | -2.08 | -342 |

No version passes either screen, so FINAL was not judged (the whole-sample figures above include those sessions). The two baselines
are batch 27's to the rupee.

## What the numbers say

- **The cover loses by itself**: from Rs -1.5 lakh to Rs -18.7 lakh, and it is negative before the assumed slippage too.
- **Falls to the sold strike turn back often.** The futures are sold low and bought back higher, again and again; the falls that go
  on do not pay for that.
- **It does not make the bad trades smaller.** In 10 of 12 versions the worst trade is larger than now, in the other two the same.
- **More cover = more loss**: `_100` is worse than `_50` in every pair.
- **Dropping the loss limit for the cover is worst**: every SWAP version ends below zero.
- The gain is negative in both halves of DISCOVERY for every version, and in every calendar year for every ADD version.

## Limits of the test

The futures are traded at the index level (no minute prices of the future at hand). A short earns the melting premium, roughly 0.1 %
a week; it is left out and was not measured. The cover lost Rs 2,200 to Rs 14,200 a use, so the premium would make the losses
smaller, most of all in `vrp_winged` ADD_50; it is no reason to expect a pass. The option sizes are the studies' (Rs 1 lakh of
maximum loss), not the app's lots.

## What follows

- Nothing to build. The loss limits that run since 30 Dec 2026 stay the better guard in this data.
- Do not re-test: another trigger level, share or buy-back distance of a futures cover on these three strategies.
- Still open for falling days: one option position per expiry instead of several of the same bet.
