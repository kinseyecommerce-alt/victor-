# Regular strategies, batch 2 (`stratlab/regular_batch2.py`, 20 Dec 2026)

Owner's request (20 Dec 2026): "create more regular strategies like this". This is the fourth study of named,
commonly published strategies, each rebuilt the way this app can trade it. It covers option structures the earlier
studies did not test, the classic pivot and indicator intraday rules on the index (as one lot of the index future), and
named swing rules.

**Pre-registered.** The list, the parameters, the add rule and N_LAB were committed (`regular_batch2.py`, its
look-ahead tests and the test_pipeline hook) before any result was computed. Nothing was changed after the results.

**Result in one line.** Of the 85 variants, none is proven (every DSR is about 0). Four pass every add rule; two of
them become PAPER candidate agents (`opt_jade_exp`, `opt_icwide_exp`, both off by default). The other two are not
added, for the reasons in section 5. All 18 index intraday rules lose money after costs on both indices.

## 1. Set-up (same as the earlier regular studies)

| | |
|---|---|
| Option / index data | Hugging Face 1-minute NIFTY / BANKNIFTY index and option bars, 2021-05 .. 2026-07, front expiry (NIFTY: 1,250 option sessions, 259 expiry days; BANKNIFTY: 1,130 option sessions, ~60 expiry days, because the data holds monthly BANKNIFTY expiries only). Kept in the scratchpad, not committed. |
| VIX | India VIX daily closes (Yahoo `^INDIAVIX`), used only by the VIX-brake variants, closes strictly before the day |
| Swing data | Yahoo daily OHLCV of the forward lab's 97 NIFTY-100 symbols + NIFTY 50, 2013-01-28 .. 2026-12-14 (3,410 sessions) |
| Option fills | bar open +- max(Rs 0.05, 1 %) (sell lower, buy higher); combined checks on 1-minute closes, filled at the next open |
| Futures fills | bar open +- 0.01 %, one lot (Kite lot by date), `costs.round_trip_cost(.., "future")` (~Rs 750 a round trip) |
| Swing fills | next open +- 0.05 %, CNC Rs 1 L a position, delivery costs; judged on EXCESS P&L against the equal-weight 97 stocks over the same holding |
| Option sizing | `regular_opt_engine.units`: selling Rs 5 L margin at 12 % of spot per short unit; defined risk Rs 1 L of maximum loss; buying Rs 1 L premium; <= 1,800 NIFTY / 600 BANKNIFTY units per leg |
| Costs | full NSE costs (`costs.py`) on every leg |
| Judge | `regular_options.judge`: DISCOVERY = the first 70 % of sessions, screen = net > 0 in both halves, PF >= 1.15, >= 150 trade-days; FINAL (last 30 %) only for screen passers: net > 0, PF >= 1.05; PROVEN only with DSR >= 0.95 at N = N_LAB + N_STUDY = 200,000 + 85 = **200,085** |
| Add rule | screen AND FINAL AND net > 0 in at least half of the calendar years with trades AND, for options, daily-net correlation < 0.70 with each option agent already trading (STRCOST_SL50-exp, STRRE1230-exp, SELL_ST_30) |

**App adaptation.** Every rule is written as the app would trade it:
- entries at the scheduler's minutes; a decision on a completed bar is acted on at the next minute's open;
- stops checked every minute on completed bars;
- the 15:15 intraday exit;
- Kite lots and PAPER costs.

The textbook versions (limit orders, end-of-day fills, discretionary pivots) were not tested separately, because the
app cannot trade them.

**Global N.** N_LAB 200,000 is a generous round-up. The lab's count after `regular_intraday_tf` was 176,148, and the
builder has run batches since then whose exact server count the lab cannot read. **The global N after this study is
200,085.**

## 2. Options (56 trials)

The table also shows how each rule was adapted for the app. Unless noted:
- entry 09:20, exit 15:15;
- s = the index close of the bar before entry;
- "1 % OTM" = the first strike >= s x 1.01 (CE) / the last strike <= s x 0.99 (PE);
- "-all" = every session, "-exp" = expiry day only;
- `_VB` = the app's VIX brake (skip when VIX's last close is > 25 % above its close 5 sessions earlier);
- `_TR` = only when the direction agrees with the previous close vs its SMA 50.

### 2.1 NIFTY (1,250 sessions; DSR 0.0 for every row)

Columns `h1` and `h2` are the two DISCOVERY halves. Correlations are against STRCOST / STRRE / SELL_ST_30.

| variant | app adaptation | trades | net Rs | PF | h1 | h2 | screen | FINAL (tr, net, PF) | corr | add |
|---|---|---:|---:|---:|---:|---:|:-:|---|---|:-:|
| CS_ST-all | 5-min Supertrend(10,3) at 09:19 -> ATM bull put / bear call spread 4 strikes wide, defined risk, stop at 100 % of credit | 1,240 | -30,56,355 | 0.80 | -14.0 L | -6.3 L | no | - | .13/.09/.23 | no |
| CS_ST-exp | same, expiry days | 259 | +3,05,281 | 1.09 | +68 k | +2.85 L | yes | 75, -47,881, 0.96 | .22/.15/.09 | no (FINAL) |
| CS_EMA-all | 15-min EMA 9/21 sign at 09:45 -> same spread, entry 09:45 | 1,241 | -29,84,053 | 0.79 | -10.5 L | -14.1 L | no | - | .12/.10/.22 | no |
| CS_EMA-exp | same, expiry days | 259 | +3,41,242 | 1.11 | +2.89 L | -4.89 L | no | - | .21/.18/.08 | no |
| CS_ST_TR-all | CS_ST only with the daily SMA 50 trend | 625 | -15,03,018 | 0.81 | -4.6 L | -2.2 L | no | - | | no |
| CS_EMA_TR-all | CS_EMA only with the daily SMA 50 trend | 669 | -19,79,523 | 0.74 | -6.1 L | -9.0 L | no | - | | no |
| BWB-all | put broken-wing butterfly +1 ATM / -2 at ATM-2st / +1 at ATM-6st, defined risk, no stop | 1,243 | -30,66,483 | 0.44 | -9.9 L | -12.3 L | no | - | | no |
| BWB-exp | same, expiry days | 259 | +4,01,215 | 1.25 | +54 k | -56 k | no | - | | no |
| BWB_VB-exp | + VIX brake | 254 | +4,62,829 | 1.30 | +54 k | +7.5 k | no | - | | no |
| JADE-all | jade lizard: short 1 % OTM PE, short CE >= s x 1.005, long CE 2 strikes above; selling margin; stop at 100 % of credit | 1,242 | -2,13,304 | 0.77 | -77 k | -89 k | no | - | | no |
| **JADE-exp** | same, expiry days | 259 | **+57,848** | 1.40 | +15.5 k | +3.5 k | yes | **75, +38,839, 2.25** | .12/.01/.01 | **ADD -> `opt_jade_exp`** |
| JADE_VB-exp | + VIX brake | 254 | +49,190 | 1.35 | +15.5 k | +2.6 k | yes | 73, +31,052, 2.00 | .05/-.04/.01 | passes; not added (twin of JADE-exp) |
| STRADJ-all | short 1 % strangle, rolled (close + re-sell) when the index moves 0.6 %, <= 3 rolls, none after 14:30 | 1,243 | -1,45,391 | 0.83 | -49 k | -62 k | no | - | | no |
| STRADJ-exp | same, expiry days | 259 | +51,092 | 1.71 | +21 k | -3.8 k | no | - | .48/.32/-.04 | no |
| STRADJ_VB-exp | + VIX brake | 254 | +44,016 | 1.63 | +21 k | -2.3 k | no | - | | no |
| HEDGED-all | ATM straddle, 30 % leg stops, + long 2 % OTM wings | 1,242 | -6,47,381 | 0.70 | -2.6 L | -1.5 L | no | - | | no |
| HEDGED-exp | same, expiry days | 258 | +63,867 | 1.18 | +52 k | -0.9 k | no | - | .69/.83/.04 | no |
| HEDGED_VB-exp | + VIX brake | 253 | +53,202 | 1.15 | +52 k | +0.3 k | yes | 72, +1,009, 1.01 | .62/.76/.04 | no (FINAL PF, same bet) |
| PRS12-all | put ratio 1x2: +1 ATM PE, -2 x 1 % OTM PE; close all on a 1.5 % index move | 1,244 | -2,00,598 | 0.85 | -30 k | -97 k | no | - | | no |
| PRS12-exp | same, expiry days | 259 | +1,37,956 | 1.30 | +77 k | +51 k | yes | 75, +10,039, 1.08 | -.01/.10/.15 | passes; **not added** (section 5) |
| PRS12_VB-exp | + VIX brake | 254 | +1,45,455 | 1.33 | +77 k | +52 k | yes | 73, +16,239, 1.13 | .00/.10/.15 | passes; not added (twin) |
| CRS12-all | call ratio 1x2, mirror | 1,244 | -4,34,538 | 0.71 | -1.9 L | -80 k | no | - | | no |
| CRS12-exp | same, expiry days | 259 | -79,578 | 0.86 | -54 k | -2 k | no | - | | no |
| CRS12_VB-exp | + VIX brake | 254 | -72,126 | 0.87 | -54 k | +4 k | no | - | | no |
| IC_PREM-exp | 0DTE condor, shorts nearest Rs 25 premium, wings +2 strikes, defined, stop 100 % credit | 258 | -1,24,741 | 0.98 | +4.8 L | -4.7 L | no | - | | no |
| IC_PREM_VB-exp | + VIX brake | 253 | -2,34,062 | 0.96 | +4.8 L | -5.2 L | no | - | | no |
| **IC_WIDE-exp** | 0DTE condor: short 1 % OTM CE/PE, long 2 % OTM CE/PE, defined risk, no stop, out 15:20 | 258 | **+2,39,339** | 1.34 | +81 k | +1.21 L | yes | **74, +37,158, 1.14** | .01/-.11/-.05 | **ADD -> `opt_icwide_exp`** |
| IC_WIDE_VB-exp | + VIX brake | 253 | +2,29,113 | 1.34 | +81 k | +1.50 L | yes | 72, -2,176, 0.99 | | no (FINAL) |

Correlations between the passers' daily nets:

| pair | correlation |
|---|---:|
| JADE-exp vs IC_WIDE-exp | 0.55 (below 0.70, so they are counted as different bets, though related) |
| JADE-exp vs PRS12-exp | -0.09 |
| PRS12-exp vs IC_WIDE-exp | -0.10 |

Calendar years (net Rs):

| variant | 2021 | 2022 | 2023 | 2024 | 2025 | 2026 (to Jul) | win rate | worst day |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| JADE-exp | +7,734 | +1,400 | +9,626 | +5,063 | +20,368 | +13,658 | 67 % | -10,389 |
| IC_WIDE-exp | +26,293 | +25,256 | +65,873 | +99,555 | **-24,883** | +47,244 | 92 % | **-1,03,573** |
| PRS12-exp | -18,024 | +86,894 | +60,970 | +4,309 | -2,764 | +6,572 | 40 % | -5,275 |

### 2.2 BANKNIFTY (1,130 sessions, ~60 expiry days; no passers)

Every "-exp" variant has 60-61 trades, so none can reach the screen's 150 DISCOVERY trade-days. The data holds only
monthly BANKNIFTY expiries.

| variant | trades | net Rs | PF | screen |
|---|---:|---:|---:|:-:|
| CS_ST-all / -exp | 525 / 60 | -31,91,406 / +34,851 | 0.57 / 1.03 | no |
| CS_EMA-all / -exp | 529 / 60 | -33,42,721 / +96,999 | 0.53 / 1.10 | no |
| CS_ST_TR / CS_EMA_TR (all) | 267 / 279 | -15,27,172 / -14,14,028 | 0.59 / 0.60 | no |
| BWB-all / -exp | 525 / 61 | -34,96,523 / -1,50,808 | 0.12 / 0.68 | no |
| JADE-all / -exp | 522 / 61 | -2,83,870 / +21,973 | 0.61 / 1.37 | no |
| STRADJ-all / -exp | 522 / 61 | -3,74,008 / +45,878 | 0.48 / 3.81 | no |
| HEDGED-all / -exp | 515 / 61 | -3,92,918 / -5,853 | 0.66 / 0.96 | no |
| PRS12-all / -exp | 529 / 61 | -3,25,507 / +4,323 | 0.55 / 1.04 | no |
| CRS12-all / -exp | 526 / 61 | -4,83,753 / -24,991 | 0.43 / 0.82 | no |
| IC_PREM-exp | 61 | +3,94,271 | 1.56 | no (61 trades) |
| IC_WIDE-exp | 61 | -87,987 | 0.81 | no |

The `_VB` variants equal their parents here: no BANKNIFTY monthly expiry day fell after a VIX jump.

**Reading the option results.**
- Every directional or structure trade run on every session ("-all") loses heavily after costs. Examples: the
  credit spreads lose Rs 30 L on NIFTY and the broken-wing butterfly has PF 0.44 / 0.12.
- The only positive structures are expiry-day premium sales. That is the same effect the existing straddle agents
  trade; these two have different shapes and low correlation with them.

## 3. Index intraday (one lot of the index future; 18 trials; DSR 0.0 for every row)

All 18 lose, on both indices, in both DISCOVERY halves (except CAM_REV's first half). The classic pivot and indicator
rules do not survive about Rs 750 of futures costs per round trip.

| rule | app adaptation | NIFTY trades | NIFTY net Rs | PF | BANKNIFTY trades | BANKNIFTY net Rs | PF |
|---|---|---:|---:|---:|---:|---:|---:|
| CPR_BRK | first 15-min close beyond the CPR (09:30-11:00), stop back through P, target R1/S1 | 802 | -9,47,591 | 0.41 | 849 | -9,82,148 | 0.48 |
| CPR_BRK_N | CPR_BRK only on a narrow-CPR day (width in the lowest third of 252) | 227 | -2,43,084 | 0.33 | 248 | -1,85,451 | 0.52 |
| CPR_REV | open outside the CPR, a 5-min retest that holds, stop the far side, target R1/S1 | 534 | -5,42,934 | 0.52 | 578 | -5,19,700 | 0.62 |
| CAM_BRK | 5-min close crossing Camarilla H4 / L4, stop back through H3 / L3 | 724 | -4,02,636 | 0.78 | 676 | -4,79,738 | 0.75 |
| CAM_REV | open inside L3-H3, rejection of H3 / L3, stop H4 / L4, target C | 500 | -3,13,038 | 0.65 | 540 | -2,56,725 | 0.76 |
| PIV_R1S1 | 15-min close crossing R1 / S1, stop P, target R2 / S2 | 610 | -6,48,897 | 0.55 | 596 | -5,25,506 | 0.65 |
| EMA_ADX | 15-min EMA 9/21 cross with ADX(14) > 25, exit on the next cross | 234 | -1,02,167 | 0.83 | 241 | -92,921 | 0.86 |
| MACDH | 15-min MACD histogram turn, stop-and-reverse | 1,251 | -28,16,103 | 0.38 | 1,253 | -25,34,485 | 0.48 |
| RSI_DIV | 15-min RSI(14) divergence, stop under the signal low, 2R target | 525 | -8,26,879 | 0.41 | 494 | -6,85,932 | 0.51 |

## 4. Swing (11 trials; EXCESS P&L vs the equal-weight 97 stocks unless noted)

`_MKT` = new entries only when NIFTY 50's previous close is above its SMA 200.

| rule | app adaptation | trades | excess net Rs | PF | h1 | h2 | screen | FINAL (tr, net, PF) | years ok | add |
|---|---|---:|---:|---:|---:|---:|:-:|---|:-:|:-:|
| MINERVINI | trend template + 20-day high on 1.5x volume, 8 % stop, exit close < SMA50; CNC next open | 1,628 | -4,61,246 | 0.93 | -2.7 L | +34 k | no | - | yes | no |
| MINERVINI_MKT | + market filter | 1,503 | -1,97,344 | 0.97 | -1.9 L | +1.7 L | no | - | yes | no |
| VCP | trend template + three contracting 10-day ranges, breakout, stop at the last window's low | 958 | -3,87,829 | 0.89 | +21 k | -3.6 L | no | - | no | no |
| VCP_MKT | + market filter | 861 | -2,97,061 | 0.90 | +65 k | -3.5 L | no | - | no | no |
| WEINSTEIN | stage-2 breakout: close > rising SMA150, 50-day closing high on 2x volume; exit close < SMA150 | 1,021 | +28,06,077 | 1.36 | +18.4 L | +4.7 L | yes | 297, +5,01,016, 1.24 | yes (7/14) | passes; **not added** (section 5) |
| WEINSTEIN_MKT | + market filter | 956 | +27,74,867 | 1.38 | +16.7 L | +3.9 L | yes | 263, +7,14,402, 1.39 | **no** | no (years) |
| CRSI | Connors RSI < 10 above SMA200, exit CRSI > 70 or 10 sessions | 2,578 | +6,434 | 1.00 | +1.6 L | -97 k | no | - | yes | no |
| CRSI_MKT | + market filter | 2,115 | -10,897 | 1.00 | +1.1 L | -1.2 L | no | - | yes | no |
| DUALMOM | monthly top 10 by 12-1 return with 12-month return > 6.5 % | 1,660 | -29,785 | 0.99 | +3.6 L | +24 k | no | - | yes | no |
| DUALMOM_MKT | + market filter | 1,220 | +3,36,667 | 1.08 | +3.2 L | +1.4 L | yes | 340, **-1,16,886**, 0.90 | yes | no (FINAL) |
| NIFTY_TOM | NIFTY future, buy the month's last open, sell the 4th session's open (raw net) | 167 | +2,80,008 | 1.32 | +19 k | +94 k | no | - | yes | no (cannot reach 150 trades) |

**Erratum (20 Dec 2026, code review of PR #80; result not re-run):** `run_swing_rule` DUALMOM drops a stock from the
month's ranking when its open on the NEXT rebalance day is missing (`np.isnan(o[:, b])`), so the selection used
data unknown at entry (a delisted / suspended name was replaced by the 11th-ranked one). The bias can only favour
the rule (it removes names that disappear); both DUALMOM variants were rejected anyway (DUALMOM PF 0.99, DUALMOM_MKT
failed its FINAL), so no conclusion changes. The pre-registered code is left as run; a re-test must rank on
information at `a` only and handle a missing exit separately.

DSR: WEINSTEIN 0.0001; every other row 0.0.

## 5. Passers that were NOT made into agents

The pre-registered add rule makes four variants eligible (JADE-exp, IC_WIDE-exp, PRS12-exp, WEINSTEIN). It also makes
the VIX-brake twins JADE_VB-exp and PRS12_VB-exp eligible. "Acceptable robustness" was the second condition of the
task. On that basis:

- **PRS12-exp (put ratio 1x2) is not added.**
  - Its FINAL is the weakest of the passers (PF 1.08, +Rs 10 k on 75 trades).
  - 2022 and 2023 together make more than 100 % of the net (+Rs 1.48 L of +1.38 L). 2021 and 2025 lose.
  - The five best trades are 55 % of the net.
  - It also carries a naked second short put: on a crash day the loss is limited only by the 1.5 % index stop.
- **JADE_VB-exp and PRS12_VB-exp are not added.** They are their parents minus 4-5 days: the same bet, with a
  correlation of about 1.
- **WEINSTEIN is not added.**
  - Its +Rs 28 L excess rests on very few trades: the ten best trades are 109 % of the net, and 2013 alone is +Rs 21.3 L
    (76 %).
  - Only 39 of 97 symbols are positive.
  - Up to 80 positions are open at once (Rs 80 L of CNC capital, far above the agent sizes the app uses).
  - The winners are today's index survivors (AUROPHARMA, BAJFINANCE, TVSMOTOR, VBL, TRENT, ADANIGREEN), and the
    universe is the current NIFTY 100 back-cast to 2013. This is the same reason the V20 swing rule was not added
    ("most exposed to survivorship").
  - The market-filtered twin fails the year rule.

## 6. The two agents added (PAPER only, off by default)

Both are in `agents/candidate_structures.py`. Their parity test is `t_structures_equal_the_engine` in test_pipeline:
200 random synthetic sessions each, checked minute by minute. Strikes, size and the combined-stop minute equal the
engine's, and so does the gross. Their live-path test is `t_structures_live_path`.

| key | rule | flag | drawdown kill | jobs |
|---|---|---|---:|---|
| `opt_jade_exp` (JADE-exp/v1, tag VAL-JDL, SEBI ALGO-JDL-021) | NIFTY expiry day 09:20: buy the CE 100 points above the short CE, then sell the 1 % OTM PE and the CE >= s x 1.005; Rs 5 L margin at 2 short legs x 12 % of spot (1 lot at NIFTY 25,000); every leg out once the loss on completed closes or live LTPs reaches 100 % of the credit; out 15:15 | `VALIDATED_JADE_EXP_ENABLED` (false) | `VALIDATED_JADE_EXP_DD_KILL` 50,000 | entry `validated_stc_str_entry` 09:20:02; stops `validated_stc_str_stops` every minute; exit `validated_stc_str_exit` 15:15 |
| `opt_icwide_exp` (IC_WIDE-exp/v1, tag VAL-ICW, SEBI ALGO-ICW-022) | NIFTY expiry day 09:20: buy the 2 % OTM CE / PE, then sell the 1 % OTM CE / PE; Rs 1 L of maximum loss (widest wing - credit); no stop; out 15:20 | `VALIDATED_ICWIDE_EXP_ENABLED` (false) | `VALIDATED_ICWIDE_EXP_DD_KILL` 3,00,000 | entry 09:20:02; exit 15:20 slot of `validated_stc_str_exit` |

Live-only parts (listed in each `LAB_EXPECTATION["live_only_guards"]`):
- s = the NIFTY 50 quote at 09:20 (lab: the 09:19 bar close).
- Entry refs and sizing come from the legs' LTPs (lab: the 09:20 bar opens).
- Fills are at the touch.
- Jade's stop is checked once a minute (lab: on the close, filled at the next open).
- A leg left open past 15:30 settles at intrinsic against the 15:00-15:29 NIFTY mean (`missed_exit`).

**Risks to know.**
- IC_WIDE wins 92 % of days but its worst day lost Rs 1.04 L, the whole defined risk, and 2025 lost Rs 25 k.
- JADE's PE leg is naked below the market; its 100 % credit stop is the only limit.
- The two agents are correlated at 0.55 and trade the same expiry morning as the three existing straddle agents.
- Both are NOT PROVEN: DSR 0 at N = 200,085.

## 7. Not re-tested (already covered elsewhere)

| area | rules | covered by |
|---|---|---|
| options | expiry-day ORB option buying with VIX filters; straddle stops, targets and re-entries; long-straddle 1:3; IC_EXP | `regular_options*.py`, `regular_adaptive2.py` |
| index | first-hour break, inside bar, VWAP + EMA, Bollinger squeeze, Keltner, Heikin-Ashi, opening drive, gap and go | catalogues / `regular_intraday_tf.py` |
| swing | pocket pivot, NR7 / inside day, Bollinger lower band, golden cross, low volatility, Donchian / Turtle, pre-holiday, 52-week high, RSI2 | catalogues / `REGULAR_SWING.md` |

Reproduce (data stays in the scratchpad, never committed):

    cd algotrader_v4
    python -m stratlab.regular_batch2 opt <option data dir> <vix yahoo json> --sym NIFTY --out rb2_opt_NIFTY.json
    python -m stratlab.regular_batch2 idx <option data dir> --sym NIFTY --out rb2_idx_NIFTY.json
    python -m stratlab.regular_batch2 swing <yahoo json dir> --out rb2_swing.json
