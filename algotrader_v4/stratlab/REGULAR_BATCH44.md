# Regular batch 44: the end of the lock-in after an IPO (1 Jan 2027)

Owner: yes to testing the lock-in idea. `stratlab/regular_batch44.py` was committed and pushed (5fef9df) before any result and run once.
Research only. 527 listings 2012 - Dec 2026, Rs 1 lakh a trade. N = 351,332.

**One of six rules passes the frozen tests: A90_S. It is not proven (DSR 0.06) and depends on the opening price.**
S = short open to close on sessions R-1, R, R+1; B = buy three sessions later, hold 20 (B: excess over the list).

| Rule | Trades | Net Rs L (PF) | DISCOVERY halves | FINAL | doubled slippage | 0.3 / 0.5 % worse | Verdict |
|---|---:|---:|---:|---:|---:|---:|---|
| A30_S anchors, 30 days | 1,371 | +1.0 (1.07) | +0.7 / +0.1 | +0.2 (1.02) | -3.1 | -3.1 / -5.8 | fails |
| **A90_S anchors, 90 days** | 744 | **+3.0 (1.44)** | +0.5 / +1.4 | **+1.1 (1.35)** | +0.8 | +0.8 / -0.7 | **passes** |
| PRE_S early holders, 6 / 12 months | 843 | +0.1 (1.01) | +0.3 / -0.1 | not looked at | -2.5 | -2.5 / -4.1 | fails |
| A30_B | 448 | +8.9 (1.54) | +1.8 / -0.3 | not looked at | +7.5 | | fails: second half |
| A90_B | 233 | -2.1 (0.82) | -1.7 / +0.2 | not looked at | -2.8 | | fails |
| PRE_B | 286 | -0.8 (0.94) | -0.7 / +0.9 | not looked at | -1.7 | | fails |

## Checks of A90_S after the run (descriptive, no new rule)

- **The date matters.** Gross fall from open to close, average per share: 0.25 % on the other days from R-20 to R+20, 0.40 / 1.34 / 0.62 % on
  R-1 / R / R+1. Window against the same share's other days: 0.55 points, t 4.9 over 259 events. The 30-day end peaks on R as well (0.82 %),
  so the estimated allotment dates are good.
- **Broad.** 259 shares, the best five give Rs 0.7 L; every calendar year 2022-2026 is positive, 2 of 9 half-years are negative.
- **The opening price decides.** Opens that were the day's high give Rs 2.5 L of the 3.0 L. On the 667 trades with 1-minute prices the gross
  result is 0.78 % from the official open, 0.56 % one minute later, 0.44 % after five and 0.24 % after thirty; costs and slippage take
  0.38 %. Since September 2025: 0.64 % at the open and 0.36 % one minute later, which is nothing after costs.
- **The broker does not allow it (checked on 1 Jan 2027, after the report).** Of the 89 listings of this study younger than 200 days,
  none is on Zerodha's public intraday list; of the 28 listed 200 to 400 days ago, 25 are. At 90 days these shares have no future
  either, so a real account there cannot make this trade. No free history of the list exists.

Consequence: a reason for a paper trial that records the real first prices and the broker's permission, not for money. Trading only on R
looks better in these numbers, was not registered and is not claimed. Not to be repeated with other windows, holds, hours or sizes.
