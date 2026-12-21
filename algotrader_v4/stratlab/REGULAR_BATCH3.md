# Regular strategies, batch 3 (`stratlab/regular_batch3.py`, 21 Dec 2026)

Owner's request (21 Dec 2026): "Yes test batch 3 regular strategies", then "1 min 5 min and 15 min". This is the fifth
study of named, commonly published strategies, each rebuilt the way this app can trade it:
- option credit spreads steered by the gap, the opening range or the previous day's high / low, a quiet-open straddle,
  the wide condor on every day and with a profit target, and a 13:30 strangle;
- opening-range, volatility-breakout, gap-fill, failed-breakout and oscillator rules on the index (one futures lot);
- named swing rules on the NIFTY 100 stocks.

The bar-based rules run on **1-, 5- and 15-minute bars**:
- index: turtle soup, Parabolic SAR, Stochastic, Donchian;
- options: the ORB and previous-day high / low credit spreads.

**Pre-registered.** The list, parameters, add rule and N_LAB were committed in `28ad278` (pushed 13:41 IST) before any
result was computed, together with the look-ahead tests (`tests_regular_batch3.py`, 8 / 8). Nothing was changed after
the results.

**Result in one line.** None of the 92 variants passes the screen, so **nothing is added**. 0 are proven (every DSR is 0
at N = 210,092).

## 1. Set-up (as batches 1 and 2)

- **Data and costs.**
  - Options and index: real 1-minute NIFTY / BANKNIFTY index and front-expiry option bars, 2021-05 .. 2026-07. NIFTY has
    1,250 option sessions, 259 of them expiry days. BANKNIFTY has 1,130 option sessions, with monthly expiries only.
  - Swing: daily bars of the 97 NIFTY 100 symbols + NIFTY 50, 2013 .. 2026. The rules are judged on EXCESS P&L over
    holding all 97 equally.
  - The data is not committed (licence).
- **Fills and sizing.**
  - Option fills: bar open +- max(Rs 0.05, 1 %), with full NSE costs.
  - Sizing: Rs 5 L margin for selling, Rs 1 L of maximum loss for defined risk.
  - Index futures: one real lot, filled +- 0.01 %.
- **Judge.** The lab protocol:
  - **Screen** (the first 70 % of sessions): positive in both halves, PF >= 1.15, >= 150 trade days.
  - **FINAL:** one look at the last 30 %.
  - **Add rule** (as batch 2): half the years positive and daily-net correlation < 0.70 with every option agent trading
    or enabled, now including JADE-exp and IC_WIDE-exp.

## 2. Options (44 trials; no passers)

### 2.1 NIFTY

| variant | trades | net | PF | disc h1 / h2 | why it fails |
|---|---:|---:|---:|---|---|
| GAPF_CS-exp (fade the gap with a credit spread, expiry day) | 112 | +Rs 5.58 L | 1.43 | +3.98 L / +1.92 L | only 112 trade days (< 150) |
| ORB_CS_1-exp (1-min ORB spread, expiry) | 241 | +Rs 5.29 L | 1.19 | +4.86 L / -1.20 L | second half loses |
| PDHL_CS_5-exp (5-min prev-day H / L spread, expiry) | 189 | +Rs 5.40 L | 1.23 | +4.46 L / -0.68 L | second half loses |
| ORB_CS_5-exp / ORB_CS_15-exp | 230 / 220 | +4.54 L / +3.51 L | 1.17 / 1.14 | second half -1.27 L / -2.36 L | second half loses |
| PDHL_CS_1-exp / PDHL_CS_15-exp | 198 / 182 | +3.94 L / +3.75 L | 1.14 / 1.17 | second half -1.90 L / -2.05 L | second half loses |
| GAP_CS-exp | 112 | +Rs 1.69 L | 1.11 | -0.28 L / +0.75 L | first half loses, too few days |
| STRG1330-exp (13:30 strangle, 50 % stops) | 259 | +Rs 19.5 k | 1.71 | +15.4 k / -2.2 k | second half loses; tiny |
| ORR_STR-all / -exp (quiet-open straddle) | 51 / 14 | +21.8 k / +15.0 k | 1.49 / 2.42 | | too few days (the gate is rare) |
| IC_WIDE_T50-exp (wide condor, 50 % target) | 258 | -Rs 29.6 k | 0.94 | | the target cuts the winners: worse than IC_WIDE-exp |
| every "-all" variant (same rules every day) | 538 .. 1,240 | -Rs 7.9 L .. -Rs 22.1 L | 0.64 .. 0.88 | | lose |
| IC_WIDE-all (wide condor every day) | 1,240 | -Rs 19.3 L | 0.64 | | loses: the condor works only on the expiry day |

### 2.2 BANKNIFTY

There are only 61 monthly expiry days, so no "-exp" variant can reach 150 trade days. Every "-all" variant loses
(PF 0.28 .. 0.64). The best expiry-only rows are GAP_CS-exp (+Rs 3.15 L, PF 2.01) and ORB_CS_15-exp (+Rs 1.77 L,
PF 1.29). Each has 27 / 44 trades, too few to tell from luck.

**Lesson (again).** The same rules lose on ordinary days and earn only on the expiry day, from time decay. The
direction filters (gap, ORB, previous-day H / L) add nothing stable: the expiry-day spreads earned in 2021-23 and lost
in the second half of the screen period.

## 3. Index intraday (34 trials; every variant loses)

| rule | NIFTY net (PF) | BANKNIFTY net (PF) |
|---|---|---|
| ORB15 | -Rs 12.2 L (0.61) | -Rs 11.3 L (0.66) |
| ORB15_NR7 | -Rs 85 k (0.80) | +Rs 14 k (1.04; 182 days, second half loses) |
| LWVB (Larry Williams) | -Rs 5.4 L (0.76) | -Rs 6.6 L (0.74) |
| GAPFILL | -Rs 3.9 L (0.69) | -Rs 4.4 L (0.69) |
| TWAPB (TWAP bands) | -Rs 48 L (0.09) | -Rs 48 L (0.15) |
| TSOUP 1 / 5 / 15 min | -7.1 / -6.4 / -5.7 L | -7.0 / -7.5 / -6.2 L |
| PSAR 1 / 5 / 15 min | **-3.83 Cr** / -70.8 L / -19.6 L | **-3.65 Cr** / -66.0 L / -18.0 L |
| STOCH 1 / 5 / 15 min | -1.00 Cr / -28.4 L / -13.2 L | -84.4 L / -24.0 L / -10.3 L |
| DON 1 / 5 / 15 min | -1.12 Cr / -22.1 L / -12.2 L | -1.09 Cr / -22.6 L / -13.5 L |

**The timeframe answer.** On every indicator, **1-minute is by far the worst, then 5, then 15**. PSAR_1 makes about
30 round trips a day, and each one pays the spread and the costs. The slower the bars, the smaller the loss, but no
timeframe makes money. This repeats `regular_intraday_tf`'s finding (the fast timeframes lose the most).

## 4. Swing (14 trials; excess P&L; no passers)

| rule | trades | raw net | excess net | PF (excess) |
|---|---:|---:|---:|---:|
| IBS / _MKT | 21,662 / 18,500 | +8.1 L / +5.5 L | -53.3 L / -46.4 L | 0.81 / 0.81 |
| DBL7 / _MKT | 10,636 / 9,089 | +50.5 L / +46.5 L | -14.0 L / -10.1 L | 0.92 / 0.93 |
| ICHI / _MKT | 3,347 / 2,835 | +36.1 L / +27.7 L | -6.6 L / -5.0 L | 0.92 / 0.93 |
| STD (Supertrend) / _MKT | 3,894 / 2,912 | +1.36 Cr / +86.0 L | -13.7 L / -8.6 L | 0.93 / 0.93 |
| BBSQ / _MKT | 619 / 539 | +2.3 L / +1.8 L | -2.7 L / -2.5 L | 0.82 / 0.81 |
| HOLYG / _MKT | 3,145 / 2,665 | +0.9 L / +2.3 L | -16.2 L / -12.9 L | 0.66 / 0.68 |
| MACD_D / _MKT | 2,960 / 2,406 | +32.0 L / +19.3 L | -2.9 L / -1.9 L | 0.96 / 0.97 |

Every rule makes money in raw terms (the 2013-26 bull market in today's index members). After subtracting what simply
holding the same 97 stocks earned, every rule is negative. This is the same finding as REGULAR_SWING.md.

## 5. Conclusion

- 92 more regular rules are tested, so about 440 named strategies have been tested across five studies.
- Nothing new qualifies. The agents stay as they are: the five expiry-day straddles, opt_st30_sell, and the two batch-2
  structures deployed today.
- The one consistent edge is still selling NIFTY options on the expiry day. Faster bars, direction filters, regime
  gates and the named stock rules do not beat it after costs.

Reproduce (the data stays in the scratchpad and is never committed):

    cd algotrader_v4
    python -m stratlab.regular_batch3 opt <option data dir> <vix yahoo json> --sym NIFTY --out rb3_opt_NIFTY.json
    python -m stratlab.regular_batch3 idx <option data dir> --sym NIFTY --out rb3_idx_NIFTY.json
    python -m stratlab.regular_batch3 swing <yahoo json dir> --out rb3_swing.json
