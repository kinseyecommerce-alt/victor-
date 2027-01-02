# Regular batch 53: futures ideas no earlier study had

Owner, 1 Jan 2027: "Find more in futures also". Rules fixed in `regular_batch53.py` and committed (ef6632f) before any result. NSE daily files
2013 to December 2026, FINAL from 21 Oct 2022. N = 351,384 + 8 = 351,392. **Next batch number: 54.**

**None of the eight passes; all fail the DISCOVERY screen.** Net = after charges, slippage and the future's premium (7 % a year); excess =
against NIFTY's ordinary move of the same length. DISCOVERY numbers:

| Rule | trades | net a trade | excess | t | profit factor |
|---|---|---|---|---|---|
| HOL_PRE NIFTY on the last session before a holiday | 131 | +0.07 % | +0.05 % | 0.5 | 1.23 |
| HOL_OVER NIFTY over a holiday | 131 | -0.18 % | -0.17 % | -1.5 | 0.68 |
| FOMC_PRE NIFTY on the day of a US Fed decision | 72 | -0.03 % | -0.06 % | -0.7 | 0.89 |
| FOMC_POST NIFTY on the day after it | 72 | -0.09 % | -0.12 % | -1.0 | 0.80 |
| TURN_TUE NIFTY on the day after a falling Monday | 210 | -0.09 % | -0.12 % | -1.8 | 0.78 |
| PANIC_NF NIFTY for 10 sessions after a -3 % day of 500 shares | 28 | -0.04 % | -0.27 % | -0.3 | 0.98 |
| INDREV_W stock futures against their industry, weekly | 510 | -0.26 % | | -2.0 | 0.77 |
| INDREV_M the same, monthly | 117 | -0.17 % | | -0.3 | 0.93 |

- PANIC_NF had 28 trades where 60 are needed, so it could not have passed; it was run to know. All 44 trades to 2026: +0.55 % a trade, 25 up,
  worst -15.4 %. So after a panic the 500 shares recover (batch 52: about +2.4 % in ten sessions) and NIFTY hardly does.
- INDREV: the shares' own prices stand for the stock futures; industry labels as in batch 52.
- Do not retest: no other holidays, hours around the Fed, weekdays, holds, look-backs or numbers of shares; not the reverse.

## A fault in the price data, found by this batch

The first run showed -21 % in ten sessions of 2016 for PANIC_NF. That never happened: the exchange's printed **opening** price of the NIFTY 50 fund
was 670 on a day it traded near 832. Against the real opening move of the 50 most traded shares it is more than 1 % wrong on 8 to 28 days a year
in most years, 68 in 2023, and 106 / 172 / 119 in 2020 / 2021 / 2022. Closing prices are fine.

- Repair: `nifty_open.py` (the fund's previous close and the median opening gap of the 50 most traded shares). In this batch only PANIC_NF uses
  openings (first run -1.33 % a trade in DISCOVERY, repaired -0.04 %); the other rules' net results did not move.
- Earlier studies: held BUYS are judged against the list's shares, not the fund, so they are not touched (batch 52 included). The held SHORTS of
  batches 35 and 36 were paired with it. Judged again (no new trials): **no verdict changes.**

| Rule | before | repaired |
|---|---|---|
| NEWS_DN_5_S | +0.45 L, PF 1.08 | +0.60 L, 1.11 |
| NONE_UP_5_S | -6.26 L, 0.88 | -8.13 L, 0.84 |
| EXIT_5_S | -0.83 L, 0.84 | -1.17 L, 0.76 |
| ROLL_DN_5_S | -13.84 L, 0.64 | -12.97 L, 0.63 |
| ROLL_DN_20_S | -6.30 L, 0.90 | -10.23 L, 0.84 |
| INFLOW_UP_20_S | -0.04 L, 1.00 | -0.36 L, 0.99 |
| LEVEL_HIGH_20_S | -0.78 L, 0.97 | -0.03 L, 1.00 |
| VALUE_LO_S (batch 35) | +0.45 L, 1.01 | -10.29 L, 0.80 |
| GROWTH_LO_S (batch 35) | +2.62 L, 1.08 | -7.94 L, 0.79 |

- The 20-slot comparison (batch 37) uses the fund only on its first and last day; not judged again. New studies take `nifty_open.levels`.
