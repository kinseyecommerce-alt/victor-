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

## 3. Survey regime gates and the noise-band breakout (`stratlab/regular_adaptive2.py`, pre-registered in d8df981)

Gates from a GitHub survey of adaptive methods (14 Dec 2026) on all 52 fixed variants per index, plus the
Zarattini-Aziz-Barbon intraday noise-band breakout on the index as a futures trade. N = 110,846.

| gate (52 variants each) | NIFTY: beats the fixed variant | BANKNIFTY |
|---|---|---|
| VHF VIX high (top third) and falling | 29 / 52 | 31 / 52 |
| VLO VIX low (bottom third) | 23 / 52 | 32 / 52 |
| CPRN narrow previous CPR | 27 / 52 | 32 / 52 |
| CPRW wide previous CPR | 26 / 52 | 23 / 52 |
| VT12 walk-forward VIX regime skip | 28 / 52 | 32 / 52 |

A gate beats its fixed variant about half the time: no better than chance. Screen + FINAL passers: NIFTY
CPRW_STRANGLE_PREM-all (+Rs 48 k, PF 1.31, FINAL +Rs 6.9 k PF 1.12; the fixed variant made +Rs 1.10 L) and BANKNIFTY
VLO_STR_1100_SL25-all (+Rs 46 k, PF 1.24, FINAL +Rs 10 k PF 1.33), both DSR 0: with 528 gated variants, two passers
is what chance alone gives.

Noise-band breakout (NIFTY / BANKNIFTY index as futures, futures costs): every variant loses in every way:

| | NIFTY | BANKNIFTY |
|---|---|---|
| NB30_1L (30-minute checks, 1 lot) | -Rs 5.9 L, PF 0.70 | -Rs 7.0 L, PF 0.68 |
| NB60_1L (hourly checks, 1 lot) | -Rs 4.4 L, PF 0.75 | -Rs 5.9 L, PF 0.71 |
| NB30_VT / NB60_VT (volatility-target size) | -Rs 26 L / -Rs 20 L | -Rs 31 L / -Rs 26 L |

The breakout that works on the S&P 500 ETF does not work on the Indian indices 2021-26 (most breakouts reverse).

Conclusion (sections 2 and 3): none of the 12 adaptive mechanisms tested improves the regular option strategies
out of sample; nothing is proven; nothing is added to the agents.

## 4. Second regular set: expiry day and the session before (`stratlab/regular_options2.py`, pre-registered in afa4e9f)

14 variants per index (28 trials, N = 176,028), real 1-minute option prices, same engine, fills and costs as section 1.
Add rule (fixed before the run): screen + FINAL, and daily-net correlation < 0.70 with BOTH straddle agents already
trading (STRCOST_SL50-exp, STRRE1230-exp). NIFTY 1,250 sessions (259 expiry days), BANKNIFTY 1,130 (61 expiry days).

| NIFTY variant | trades | net | PF | disc h1 / h2 | FINAL net, PF | corr with the two agents | result |
|---|---|---|---|---|---|---|---|
| STR1430_SL40-exp (14:30 straddle, 40 % stops) | 259 | +Rs 55.5 k | 1.48 | +13.5 k / +15.8 k | +26.2 k, 1.95 | -0.02 / 0.02 | ADD |
| STRCOMBSL30-exp (09:20, combined 30 % stop) | 259 | +Rs 1.06 L | 1.23 | +55.2 k / +10.5 k | +40.7 k, 1.31 | 0.31 / 0.14 | ADD |
| STR0916_SL30-exp (09:16, 30 % stops) | 259 | +Rs 1.19 L | 1.34 | +73.7 k / +1.4 k | +43.6 k, 1.41 | 0.69 / 0.66 | ADD (borderline: h2 ~0, corr just under 0.70) |
| STRANGLE1PCT-t1 (day before expiry, 1 % strangle) | 259 | +Rs 44.1 k | 1.56 | +31.8 k / +8.1 k | +4.2 k, 1.14 | -0.01 / -0.01 | ADD (weak FINAL) |
| STRTGT50-exp (50 % profit target) | 259 | +Rs 1.30 L | 1.43 | +83.8 k / +6.4 k | +40.1 k, 1.44 | 0.67 / 0.89 | same bet |
| STRPLOCK-exp (profit-lock trail) | 259 | +Rs 1.20 L | 1.40 | +70.4 k / +10.6 k | +38.5 k, 1.44 | 0.71 / 0.84 | same bet |
| STR1330_SL30-exp | 259 | +Rs 31.6 k | 1.17 | +30.7 k / +0.1 k | +0.8 k, 1.02 | 0.06 / 0.12 | FINAL fail |
| STRANGLE1PCT-exp | 259 | +Rs 35.1 k | 1.85 | +15.9 k / -1.8 k | - | | screen fail |
| IC_EXP-exp (iron condor) | 258 | +Rs 1.47 L | 1.14 | +85.2 k / -80.1 k | - | | screen fail (worst day -Rs 58 k) |
| STRSPOT06-exp | 259 | +Rs 24.7 k | 1.05 | +49.4 k / -42.9 k | - | | screen fail |
| GAMMA_BLAST-exp (afternoon range-break buy) | 247 | -Rs 15.8 L | 0.74 | | - | | loses |
| STR0920_SL30-t1 / STRCOST_SL50-t1 / STRTGT50-t1 | 259 | +8 k / -40 k / +9 k | ~1 | | - | | screen fail |

BANKNIFTY: no variant reaches 150 trades (61 monthly expiries), so none can pass the screen. The best on its few
days were STR0920_SL30-t1 (+Rs 63.5 k, PF 1.87, 60 trades) and STR1330_SL30-exp (+Rs 39.7 k, PF 1.77); too few
trades to tell from luck. GAMMA_BLAST loses on both indices.

DSR is ~0 for every variant at N = 176,028: nothing here is PROVEN. The four ADD variants qualify as PAPER
candidates under the pre-registered rule only; STR1430_SL40-exp (steady both halves, best FINAL, uncorrelated) is the
strongest, STR0916_SL30-exp is nearly the same bet as the agents already trading.

Review fixes (after the run, not tuning): "t1" is now the session before the expiry by the index calendar (not
adjacency in the option files), and a missing correlation fails the add gate. Re-run: identical trades and results.

## 5. Indicator signals on every timeframe, full day (`stratlab/regular_intraday_tf.py`, pre-registered in 8062d89)

Owner's request 18 Dec 2026 ("intraday strategies, all time frames, full day trading"). 7 public indicator signals
(EMA 9/21, Supertrend 10/3, VWAP (session TWAP of the index) + EMA 9, RSI 14 30/70, MACD 12/26/9, Bollinger 20/2,
Heikin-Ashi) on 3 / 5 / 15 / 30 / 60-minute index bars, every session 09:15-15:15: BUY the ATM option with the signal
(stop-and-reverse, 1 x ATR index stop, Rs 1 L premium; 30 variants) and a SELL twin on 15 / 30 / 60 minutes (sell the
ATM option against the signal, 30 % stop, Rs 5 L margin; 16 variants). 46 per index, 92 trials, N = 176,148. A crash
fix (a missing index minute at an event = no trade, b620c7f) went in before any full result. NIFTY 1,250 sessions,
BANKNIFTY 1,130 (2021-05 .. 2026-07).

| | NIFTY | BANKNIFTY |
|---|---|---|
| variants losing money overall | 37 / 46 | 41 / 46 |
| screen passers | 2 | 0 |
| screen + FINAL + not the same bet (ADD) | SELL_ST_30 | none |
| proven (DSR >= 0.95) | none | none |

| NIFTY screen passer | trade days | net | PF | disc h1 / h2 | FINAL net, PF | corr with the straddle agents | result |
|---|---|---|---|---|---|---|---|
| SELL_ST_30 (sell the ATM option against a 30-min Supertrend flip, 30 % stop) | 351 | +Rs 2.23 L | 1.22 | +7 k / +1.32 L | +Rs 84 k, 1.26 | 0.01 / 0.02 | ADD (weak: h1 ~0, 2022 -Rs 1.0 L, 2025 -Rs 17 k) |
| SELL_VWAP_60 | 332 | +Rs 1.08 L | 1.18 | +79 k / +54 k | -Rs 25.5 k, 0.83 | 0.0 / 0.0 | FINAL fail |

Every option BUYING variant loses on NIFTY and all but three on BANKNIFTY; the fast timeframes lose the most
(NIFTY HA_3 -Rs 7.6 Cr, HA_5 -Rs 4.3 Cr, MACD_3 -Rs 2.0 Cr over 5 years: hundreds of round trips a month in
Rs 1 L of premium pay the spread and costs each time). BANKNIFTY ST_30 (+Rs 9.5 L, PF 1.41) and EMA_30 had too few
trade days (145 / 30) for the screen. ST_60 / SELL_ST_60 hardly trade (one session plus the previous one barely warm a
10-bar Supertrend on hourly bars). DSR is 0 for every variant: nothing here is PROVEN; SELL_ST_30 qualifies as a PAPER
candidate under the pre-registered add rule only, with a weak first half.
