# What the search for share strategies missed, and regular batch 36 (held shorts paired with NIFTY)

31 Dec 2026. Owner: "Some thing we missed to find strategies find the issue first". Research only. Study `stratlab/regular_batch36.py`,
frozen and pushed (commit f8b7906) before its result. N: batch 35 has 351,174 + 7, batch 36 + 7 = **351,188**.

## Two faults in the judging since batch 17

1. **The yardstick of the buys was too high.** A held buy is judged by its excess over the 500 most traded shares. That index was rebuilt every
   day at opening prices without costs, which nobody can earn. Against really holding the same shares it is 0.02 % too high over 5 sessions,
   0.10 % over 20 and 0.25 % over 55. Batches 17, 18, 23, 25, 31, 32 and 34 were judged again with the right one, also with 60 instead of 150
   trades asked for: 37 held buy rules, **no verdict changes**. (Batch 21's held buys and older studies were not judged again.)
2. **The shorts had no yardstick at all.** They were judged by their plain result, so a rising market counted against them. Batch 36 gives the
   seven held short rules of batches 25-34 the missing leg: NIFTY bought for the same money.

| Rule | Trades | Short alone | With NIFTY | PF | Average | t by weeks |
|---|---|---|---|---|---|---|
| NEWS_DN_5_S | 144 | +23,158 | +44,815 | 1.08 | +0.31 % | -0.2 |
| NONE_UP_5_S | 1,599 | -984,580 | -625,532 | 0.88 | -0.40 % | 0.1 |
| EXIT_5_S | 228 | -89,828 | -83,481 | 0.84 | -0.37 % | -1.4 |
| ROLL_DN_5_S | 1,625 | -2,234,918 | -1,384,476 | 0.64 | -0.86 % | -3.3 |
| ROLL_DN_20_S | 1,625 | -2,670,655 | -630,014 | 0.90 | -0.39 % | -1.6 |
| INFLOW_UP_20_S | 1,029 | -863,853 | -3,898 | 1.00 | -0.00 % | -0.3 |
| LEVEL_HIGH_20_S | 758 | -546,315 | -78,324 | 0.97 | -0.10 % | -0.4 |

**None passes.** The two borrowing rules do pick shares that fall behind the list of 500 (+0.91 % and +0.84 % a trade before costs), but the list
itself did better than NIFTY over these trades, and NIFTY is what can be bought against them.

## Why so few rules pass

49 rules of these batches with 100 trades or more, before costs and slippage, against the market of the same days: 16 have any advantage, the
middle one loses 0.40 % a trade, and costs with slippage take about 0.3 % (day trades, futures) to 0.54 % (shares held). 7 of 49 had an
advantage larger than their cost over the whole period; one of the held buys, by 0.05 %. The filter is not what stops them: most of these public ideas have no
advantage on NSE any more, and the costs of short holding times take the rest.

## Changed

- Batch 35 (company accounts) was corrected on both points before its first run.
- New studies: held buys against really holding the list (`regular_batch35.fair`), held shorts as a pair with NIFTY (`regular_batch36.pair`).
- Do not re-test: these seven pairs with another hedge, ratio or holding time.
