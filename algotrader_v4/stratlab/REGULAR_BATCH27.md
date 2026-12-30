# Regular batch 27: a loss limit for the option structures held to expiry (30 Dec 2026)

Owner's question on a day the three NIFTY option sellers that are held to expiry stood Rs 3 lakh under water: why do they have no
stop? Study `regular_batch27.py`, rules and judging frozen in commit 3745bfe before any result; run once.

12 trials (4 strategies x 3 limits), **N = 351,123 + 12 = 351,135**. NIFTY 1-minute option prices, 1,254 sessions 24 May 2021 -
2 Jul 2026, FINAL from 11 Dec 2024. Same entries, strikes and sizes as now (the studies' size: Rs 1 lakh of maximum loss with wings,
Rs 5 lakh of margin without; the app trades more lots). **STOP_x**: once a completed 1-minute bar puts the structure's loss at x
times the credit received, every leg is closed at the next bar's open. Fills 1 % worse, costs taken.

## Result

Rs thousand after costs. "Stopped / too early" = trades the limit closed / of those, how many the present exit would have ended
better. "Worst stop" = the largest loss of a stopped trade in credits (what an overnight gap did to the limit).

| Strategy | Version | Net | PF | Wins | Worst trade | Drawdown | Stopped / too early | Worst stop | t | Verdict |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| vrp_naked | now | +270 | 1.48 | 80 % | -43 | 75 | | | | |
| | STOP_1 | +259 | 1.59 | 65 % | -31 | 47 | 84 / 51 | 7.0 | 0.4 | guard on DISCOVERY, **fails FINAL** (-49, worst trade larger) |
| | STOP_2 | +182 | 1.31 | 73 % | -31 | 62 | 57 / 32 | 7.0 | 0.0 | fails |
| | STOP_3 | +153 | 1.24 | 76 % | -31 | 73 | 44 / 29 | 7.0 | -0.7 | fails |
| vrp_winged | now | +155 | 1.09 | 79 % | -94 | 303 | | | | |
| | STOP_1 | +536 | 1.49 | 62 % | -30 | 90 | 93 / 54 | 3.1 | 1.1 | **guard** (FINAL +110) |
| | STOP_2 | +490 | 1.36 | 72 % | -49 | 124 | 62 / 30 | 3.3 | 1.4 | **guard, taken** (FINAL +58; the larger discovery net) |
| | STOP_3 | +313 | 1.20 | 76 % | -69 | 132 | 47 / 22 | 7.4 | 0.9 | fails the guard screen |
| opt_ic2510 | now | -49 | 0.99 | 70 % | -107 | 670 | | | | |
| | STOP_1 | +820 | 1.23 | 57 % | -75 | 219 | 106 / 43 | 2.0 | 1.3 | fails the guard screen (worst trade 29 % smaller, 30 needed) |
| | STOP_2 | +398 | 1.09 | 67 % | -104 | 323 | 68 / 21 | 3.3 | 1.1 | fails |
| | STOP_3 | +205 | 1.04 | 70 % | -107 | 459 | 33 / 6 | 4.3 | 1.6 | fails |
| opt_wcfri | now | +61 | 1.04 | 82 % | -98 | 234 | | | | |
| | STOP_1 | +396 | 1.47 | 67 % | -58 | 84 | 78 / 46 | 3.8 | 0.7 | **guard** (FINAL +174) |
| | STOP_2 | +411 | 1.41 | 75 % | -76 | 105 | 53 / 30 | 4.8 | 1.1 | **guard** (FINAL +135) |
| | STOP_3 | +392 | 1.36 | 79 % | -98 | 146 | 37 / 19 | 5.6 | 1.7 | **guard, taken** (FINAL +71; the larger discovery net) |

No version passes the "earns more" rule (t >= 2.5 on the discovery entries): **nothing here is proven to raise the profit**, and
nothing is PROVEN at N = 351,135.

## What the numbers say

- **With wings a loss limit helped in this data, without wings it did not.** `vrp_winged` and `opt_wcfri` tripled or more their
  net and halved their drawdown; the naked strangle lost a little to a lot with every limit.
- Why: the winged structures are sized by their maximum loss, so they hold many more units, and their big losses build up over
  hours and days, where a limit can act. The naked strangle's worst losses came overnight (worst stop 7 credits): the limit
  closed at the gap's price and then also sold the days that came back.
- **A limit sells many trades that would have recovered**: more than half of the stopped trades of `vrp_winged` and `opt_wcfri`
  (54 of 93, 46 of 78 at STOP_1) would have ended better without it. It still pays because the few it saves are large.
- **It is not steady**: the gain is negative in the first third of the data for most versions (2021: `vrp_winged` -102 to -136),
  positive later; the t values are 0.7 to 1.7. A result of this size can be luck.
- **It cannot cap a gap.** The largest loss of a stopped trade was 3 to 7 credits, not 1 to 3.
- `opt_ic2510` goes from a loss to +820 with STOP_1 but misses the frozen guard rule by one point. Not taken; not re-tested with a
  moved line.
- `opt_wcfri` without a limit earned +2 in its 70 FINAL trades (Dec 2024 - Jul 2026) and -0.5 over the whole sample at the worse
  fills: as it trades now, its edge is about zero.

## What follows

- A candidate guard for `vrp_winged` (2 credits) and `opt_wcfri` (3 credits): to build switched off, the owner's decision.
- No loss limit for `vrp_naked`: its risk is its size and its missing wings, which a stop does not mend.
- Do not re-test: other multiples of the credit for these four strategies, or the same limits with another judging line.

Before the assumed slippage (costs taken), now -> taken version: `vrp_winged` +231 -> +568, `opt_wcfri` +122 -> +454;
`vrp_naked` +290 (STOP_1 +280), `opt_ic2510` +275 (STOP_1 +1,140). At twice the slippage: `vrp_winged` +79 -> +411, `opt_wcfri`
-0.5 -> +330.
