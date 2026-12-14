# Regular option strategies and their market-adaptive versions (14 Dec 2026)

Research only; nothing here trades. Data: real 1-minute NIFTY / BANKNIFTY index and option bars (NIFTY 1,248
sessions 2021-05 .. 2026-07, BANKNIFTY 1,130 sessions, monthly expiries only), India VIX daily closes. Data are not
committed (licence). Fills at the bar open +/- max(Rs 0.05, 1 %), full NSE costs, sizes as builder c10.

## 1. Fixed strategies (`stratlab/regular_options.py`, pre-registered in e89a825)

52 variants per index (straddles at 09:20 / 10:00 / 11:00 / 12:20 with 25 / 30 / 50 % leg stops, cost stops,
day-of-week stops, trailing, re-entries, premium strangles, rolling straddle, iron fly, ORB option buying, PDH/PDL,
Supertrend selling, expiry-day long and 1:3 ratio), every day and expiry-day only.

- NIFTY: 16 expiry-day straddle variants pass the screen and FINAL, e.g. STRCOST_SL50-exp +Rs 1.85 L (259 trades,
  PF 1.77), STRRE1230-exp +Rs 1.87 L (PF 1.65), STRCOST_SL25-exp +Rs 1.65 L (PF 1.80). Every-day straddles lose
  (STR_0920_SL25-all -Rs 2.26 L). Iron fly and ORB option buying lose heavily.
- BANKNIFTY: no passer (61 expiry sessions < 150 trades).
- DSR about 0 for every variant (N = 110,104), so NOTHING IS PROVEN.

## 2. Market-adaptive versions (`stratlab/regular_adaptive.py`, pre-registered in 1213f51)

Every decision uses only information before the session: WF6 / WF12 (monthly pick of the best variant over the
previous 6 / 12 months), WFREG (best variant in the same VIX tercile over 12 months), EQF_ (trade a variant only while
its last 10 trades are net positive), VIXB_ (previous VIX 11-22 and |opening gap| < 1.5 %). 213 adaptive variants,
N = 110,318.

| | trades | net | PF |
|---|---|---|---|
| NIFTY WF6 | 453 | -Rs 15.8 L | 0.72 |
| NIFTY WF12 | 403 | -Rs 9.1 L | 0.60 |
| NIFTY WFREG | 417 | -Rs 23.6 L | 0.58 |
| BANKNIFTY WF12 | 84 | +Rs 1.4 L | 1.21 (screen failed) |
| STRCOST_SL50-exp fixed / VIXB / EQF | 259 / 223 / 186 | +1.85 / +1.64 / +1.20 L | 1.77 / 1.80 / 1.68 |
| STRRE1230-exp fixed / VIXB / EQF | 259 / 223 / 164 | +1.87 / +1.40 / +1.75 L | 1.65 / 1.53 / 2.08 |

- Walk-forward re-selection LOSES: last period's winner is mostly the noisiest variant (Supertrend selling, ORB
  buying, the large iron fly) and its luck does not continue.
- The VIX / gap filter and the equity-curve filter keep the same expiry-day straddles positive but remove profitable
  days as well as losing ones: net falls, PF barely moves. The 16 NIFTY screen passers are the same filtered
  expiry-day straddles (12 also pass FINAL); none proven (DSR 0).

Conclusion: on this data, adapting the option rules to the market adds nothing over the fixed expiry-day straddle.
The only consistent effect is the expiry day itself (theta on the last session), already traded in PAPER by the
candidate agent `opt_straddle_exp` (STRADDLE920-sl50-expiry).
