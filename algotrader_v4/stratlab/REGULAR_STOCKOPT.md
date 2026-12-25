# Regular batch 13: options on individual stocks (`stratlab/regular_stockopt.py`)

Owner's request 24 Dec 2026: find more like the two SENSEX straddles. Rules committed before any result; run once, not tuned.
Research only. N = 350,889. Data: 1-minute prices of the monthly options of 53 stocks (2,067 files, 837 sessions, Jul 2021 ..
Mar 2024 and Sep 2025 .. Jul 2026; not committed). Up to 10 stocks a day, Rs 5 L of margin each.

**Result: all 12 rules lose; none passes the first screen.** Selling straddles, the edge seen on index expiry days, does not
survive on stocks. The assumed 1.5 % slippage on every fill is most of the loss: the column "without slippage" (estimated from
the run with doubled slippage; brokerage and taxes still paid) shows what is left.

Rs lakh.

| rule | days | positions | net | PF | DISCOVERY half 1 / half 2 | without slippage (estimate) |
|---|---:|---:|---:|---:|---:|---:|
| S_0920 | 836 | 8330 | -105.25 | 0.25 | -42.29 / -33.40 | +34.17 |
| S_1030 | 835 | 8138 | -95.26 | 0.18 | -35.81 / -32.85 | +35.87 |
| S_1200 | 834 | 7894 | -106.66 | 0.09 | -39.15 / -35.43 | +17.67 |
| S_1430 | 836 | 7933 | -132.56 | 0.02 | -48.48 / -46.02 | -9.25 |
| W_0920 | 220 | 2128 | -9.12 | 0.62 | -3.01 / -4.47 | +10.77 |
| W_1030 | 219 | 2081 | -10.02 | 0.53 | -5.51 / -1.99 | +8.37 |
| W_1200 | 220 | 2036 | -10.70 | 0.42 | -3.08 / -3.47 | +6.82 |
| X_1030 | 42 | 388 | -5.48 | 0.14 | -1.85 / -2.61 | -3.37 |
| X_1200 | 42 | 368 | -2.19 | 0.38 | -0.83 / -0.89 | -0.31 |
| ON_STR | 792 | 7785 | -123.68 | 0.12 | -51.21 / -36.38 | +2.85 |
| GAP_STR | 467 | 1110 | -26.23 | 0.37 | -11.98 / -5.91 | -3.01 |
| GAP_FADE | 252 | 416 | -8.56 | 0.88 | -3.36 / -1.83 | +5.41 |

## Limits

- The source has trades, not bid / ask quotes, so the 1.5 % is an assumption; no quote check was made.
- Lots are fractional, the stocks are today's larger F&O names, and April 2024 .. August 2025 is missing.
- Seen after the result, so an idea and not evidence: by the estimate above, W_0920 (the last five sessions before expiry) breaks
  even at about 0.8 % of slippage a fill and S_1030 at about 0.4 %. Whether real fills are that cheap needs recorded bid / ask
  quotes; a new pre-registered test would have to follow.
