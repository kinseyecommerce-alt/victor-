# Regular batch 9: NIFTY option selling held overnight or for several days (24 Dec 2026)

Owner's request: "Find more regular strategies". `stratlab/regular_batch9.py` pre-registered 21 rules and was committed
(73699ab) before any result was computed. Research only; nothing trades.

Data: real 1-minute NIFTY index and option prices, 1,254 sessions 24 May 2021 - 2 Jul 2026, 260 expiry cycles; India VIX
from Yahoo (a file reaching back to January 2021 was fetched before the run; identical to the earlier one on all 1,212
shared days). Fills, costs, sizes, judge and the add rule are in the module's docstring. FINAL starts 11 Dec 2024.

## Result: 3 of 21 meet the add rule; none is proven (DSR ~0 at N = 350,814)

Rs lakh after costs.

| Rule | Trades | Net | PF | DISC h1 / h2 | FINAL net / PF | FINAL, haircut x2 | FINAL without 3 best | Max corr. with references | Verdict |
|---|---|---|---|---|---|---|---|---|---|
| ON_STR_T1 | 259 | +0.36 | 1.14 | +0.01 / +0.00 | - | - | - | 0.33 | fails the screen |
| ON_STG_T1 | 259 | +0.76 | 1.65 | +0.30 / +0.10 | +0.35 / 1.67 | +0.30 | +0.17 | 0.38 | **ADD** |
| ON_STR_ALL | 966 | -1.87 | 0.78 | -0.74 / -0.83 | - | - | - | 0.31 | fails the screen |
| ON_STG_ALL | 966 | +0.50 | 1.12 | +0.22 / +0.04 | - | - | - | 0.31 | fails the screen |
| ON_STR_WKD | 241 | -1.92 | 0.43 | -0.67 / -0.34 | - | - | - | 0.15 | fails the screen |
| IC_K1 | 259 | -8.93 | 0.82 | -4.73 / -2.52 | - | - | - | 0.29 | fails the screen |
| IC_K2 | 259 | -4.23 | 0.91 | -1.62 / -1.86 | - | - | - | 0.49 | fails the screen |
| IC_K3 | 254 | -0.96 | 0.98 | -0.08 / -1.17 | - | - | - | 0.63 | fails the screen |
| IC_K4 | 189 | +1.75 | 1.08 | +0.87 / -2.56 | - | - | - | 0.71 | fails the screen |
| ICT_K1 | 259 | -6.29 | 0.80 | -2.24 / -3.88 | - | - | - | 0.11 | fails the screen |
| ICT_K2 | 259 | -8.94 | 0.73 | -2.68 / -1.84 | - | - | - | 0.37 | fails the screen |
| ICT_K3 | 254 | -1.40 | 0.94 | +2.33 / -1.45 | - | - | - | 0.52 | fails the screen |
| ICT_K4 | 189 | -0.52 | 0.96 | +1.26 / -4.53 | - | - | - | 0.58 | fails the screen |
| NK_K1 | 259 | +1.34 | 1.33 | +0.82 / +0.31 | +0.21 / 1.15 | +0.15 | -0.08 | 0.40 | fails without its best 3 |
| NK_K2 | 259 | +2.23 | 1.49 | +0.87 / +0.49 | +0.87 / 1.69 | +0.81 | +0.54 | 0.25 | **ADD** |
| NK_K3 | 254 | +2.68 | 1.57 | +1.38 / +0.91 | +0.39 / 1.22 | +0.32 | +0.09 | 0.42 | **ADD** |
| NK_K4 | 189 | +1.99 | 1.63 | +0.91 / +0.30 | - | - | - | 0.49 | fails the screen |
| CSTR_K2 | 255 | -4.05 | 0.92 | -0.63 / +3.07 | - | - | - | 0.18 | fails the screen |
| CSTR_K4 | 185 | +0.39 | 1.01 | -0.02 / +1.34 | - | - | - | 0.28 | fails the screen |
| IFLY_K1 | 259 | -10.36 | 0.86 | -1.31 / -3.06 | - | - | - | 0.23 | fails the screen |
| IFLY_K2 | 259 | -2.84 | 0.96 | -3.99 / +1.02 | - | - | - | 0.45 | fails the screen |

References (the same strike rule, not trials): R_NAKED +2.70 L PF 1.48, R_FRI +0.61 L PF 1.04, R_EXP +1.55 L PF 1.48.

## The three passers (at most about Rs 5 lakh of margin each)

- **NK_K2 / NK_K3**: sell the 1 sd NIFTY strangle at 10:20 two / three sessions before expiry, close it when the loss
  reaches the credit received, else at 15:15 on expiry day. +Rs 863 / +Rs 1,053 a trade, maximum drawdown Rs 50 k / 56 k.
- **ON_STG_T1**: sell the 1 sd strangle at 15:15 the day before expiry, buy it back at 09:20. +Rs 292 a trade, maximum
  drawdown Rs 30 k. The thinnest edge of the three.

## Checks made AFTER the result (not part of the judge)

- 24 random trades of the passers were repriced from the raw files by separate code: all 24 entry credits match, and the
  8 overnight ones match in full.
- **The stop does not protect overnight.** Worst trades: NK_K3 4-7 Apr 2025 -Rs 30.8 k = 7 x the credit received;
  ON_STG_T1 2-3 Feb 2026 -Rs 30.2 k = 8 x the credit; NK_K2 4 Jun 2024 -Rs 26.2 k. The three together lost Rs 55 k in
  the worst cycle.
- Against the unstopped strangle of the cycle's first session (R_NAKED, the `vrp_naked` bet) the worst trade is -Rs 26 k /
  -31 k instead of -Rs 43 k and the drawdown Rs 50 k / 56 k instead of Rs 75 k.
- Mutual correlation per cycle: K2-K3 0.43, K2-overnight 0.28, K3-overnight 0.17. Low on average, but one large overnight
  gap hits every short strangle at once, the existing agents' included.
- NK_K2 lost in 3 of 6 calendar years (2021, 2024, 2026; at most Rs 30 k); NK_K3 lost only in 2026 (-Rs 8 k).

## Reading

- Bought wings destroy the edge: all 12 rules with wings failed, 10 of them losing money. This agrees with
  STRANGLE_REALPRICE.md (far options are expensive).
- Selling the at-the-money straddle every night loses, most of all over weekends (PF 0.43).
- NK_K4 looks like K3 (+1.99 L, PF 1.63) but has 137 discovery trades of the required 150, so it fails.

## Known limits

One era (2021-2026); last-traded prices; margin is an estimate of 12 % of the notional a leg; unlimited risk on both
sides; the references use this file's strike rule, not the agents' exact deltas. Global N is now 350,814.

    cd algotrader_v4
    python -m stratlab.tests_regular_batch9
    python -m stratlab.regular_batch9 <hf data dir> <vix yahoo.json> --out b9.json
