# Regular batch 24: a trailing stop against each strategy's present exit (29 Dec 2026)

Owner, 29 Dec: "Automate trailing Stop working all strategies?", then "what's the issue to to implement trailing Stop automated to
grab profit". Only the builder trails its stops today; this study asks whether the other strategies would earn more if they did.
`stratlab/regular_batch24.py` was committed and pushed (d422ebc) before any result was computed. Research only; nothing trades.

Same entries, sizes and time limits; only the exit changes, and every version is compared with the present exit on the same days.
72 versions on 23 strategies, N = 351,027 + 72 = 351,099. The stop looks at completed 1-minute bars, as the app does, and a trade
that hits it leaves at the next bar's open.

- **TRAIL_x**: a stop x % behind the best price since the entry, from the start.
- **LOCK_x**: no stop until the trade is x % in profit, then the same stop, never worse than the entry price.
- **RUN_x** (`auc_fade`, `gap_half`): a trade in profit at its normal exit (09:20 / 09:30) is not closed there but kept until 15:15
  at the latest, with LOCK's stop x % behind the best price. Losing trades leave at the normal time, as now.
- Options: **LOCK_30 / LOCK_50** closes after a profit of 30 / 50 % of the premium once 15 / 20 % of the premium is given back;
  **LEG** lets every sold leg's own stop fall with the leg's price.

Shares: 1,200 sessions, 3 Jan 2022 - 13 Nov 2026, FINAL from 2 Jun 2025. NIFTY options: 1,250 sessions, 24 May 2021 - 2 Jul 2026,
FINAL from 6 Dec 2024 (held to expiry: 11 Dec 2024). SENSEX options: 682 sessions, 7 Aug 2023 - 2 Jul 2026, FINAL from 16 Jul 2025.

## Result: one strategy takes a version, `auc_fade` with RUN_2

Rs lakh, after costs. "Worse fills" = every trailing exit another 0.10 % worse. The t is on the discovery days.

| Strategy, exit | Net | PF | Win | Worst day | Drawdown | Gain | t | Gain, worse fills | Discovery |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| **auc_fade**, now (2,626 trades, Rs 50 L each) | +188.2 | 1.25 | 54 % | -11.7 | 37.5 | | | | |
| TRAIL_0.5 | +99.4 | 1.14 | 50 % | -8.5 | 44.9 | -88.8 | -2.6 | -207.4 | fails |
| TRAIL_1 | +109.5 | 1.15 | 50 % | -8.6 | 48.9 | -78.8 | -2.8 | -165.8 | fails |
| LOCK_0.5 | +139.1 | 1.19 | 55 % | -11.9 | 39.3 | -49.1 | -2.3 | -133.4 | fails |
| LOCK_1 | +160.0 | 1.22 | 55 % | -11.7 | 35.3 | -28.2 | -1.7 | -66.5 | fails |
| RUN_1 | +251.8 | 1.32 | 48 % | -11.7 | 35.7 | +63.6 | 3.2 | +3.8 | passes |
| **RUN_2** | **+326.1** | **1.41** | 40 % | -11.7 | 33.6 | **+137.9** | 3.5 | +88.1 | passes |
| **gap_half**, now (5,187 trades, Rs 5 L each) | +24.61 | 1.15 | 60 % | -2.44 | 11.05 | | | | |
| TRAIL_0.5 | +0.18 | 1.00 | 51 % | -1.31 | 10.83 | -24.43 | -5.1 | -42.44 | fails |
| TRAIL_1 | +5.31 | 1.04 | 51 % | -1.31 | 10.59 | -19.30 | -4.4 | -33.77 | fails |
| LOCK_0.5 | +12.87 | 1.09 | 59 % | -2.44 | 11.10 | -11.74 | -4.0 | -22.64 | fails |
| LOCK_1 | +18.82 | 1.12 | 60 % | -2.39 | 11.04 | -5.78 | -3.2 | -9.95 | fails |
| RUN_1 | +43.78 | 1.25 | 53 % | -2.44 | 8.12 | +19.17 | 4.2 | +4.39 | passes |
| RUN_2 | +67.14 | 1.37 | 44 % | -2.44 | 5.92 | +42.53 | 6.3 | +30.95 | passes |
| **gap_close**, now (1,129 trades, Rs 1 L each) | +5.17 | 1.45 | 53 % | -0.26 | 0.58 | | | | |
| TRAIL_1 | +2.19 | 1.34 | 50 % | -0.13 | 0.67 | -2.98 | -1.8 | -4.04 | fails |
| TRAIL_2 | +3.40 | 1.42 | 46 % | -0.12 | 0.54 | -1.78 | -1.4 | -2.57 | fails |
| TRAIL_3 | +3.81 | 1.38 | 48 % | -0.14 | 0.58 | -1.37 | -1.4 | -1.90 | fails |
| LOCK_1 | +2.34 | 1.29 | 62 % | -0.18 | 0.59 | -2.83 | -2.2 | -3.64 | fails |
| LOCK_2 | +3.49 | 1.34 | 57 % | -0.26 | 0.61 | -1.69 | -1.8 | -2.06 | fails |
| LOCK_3 | +4.78 | 1.44 | 55 % | -0.26 | 0.61 | -0.40 | -0.6 | -0.54 | fails |
| **split_short**, now (1,109 trades, Rs 1 L each) | +6.04 | 1.59 | 61 % | -0.19 | 0.34 | | | | |
| TRAIL_1 | +0.97 | 1.16 | 46 % | -0.07 | 0.33 | -5.07 | -4.7 | -6.12 | fails |
| TRAIL_2 | +4.04 | 1.56 | 52 % | -0.07 | 0.19 | -2.01 | -2.3 | -2.73 | fails |
| TRAIL_3 | +5.86 | 1.73 | 57 % | -0.07 | 0.24 | -0.18 | -1.1 | -0.65 | fails |
| LOCK_1 | +3.05 | 1.48 | 64 % | -0.19 | 0.32 | -3.00 | -3.4 | -3.78 | fails |
| LOCK_2 | +5.02 | 1.62 | 64 % | -0.19 | 0.30 | -1.02 | -1.5 | -1.41 | fails |
| LOCK_3 | +5.92 | 1.65 | 63 % | -0.19 | 0.35 | -0.12 | -0.4 | -0.29 | fails |

FINAL, looked at for the four versions that passed DISCOVERY:

| | Gain in FINAL | The version's own FINAL net | Registered rule |
|---|---:|---:|---|
| auc_fade RUN_1 | +9.20 L | +11.83 L | passes |
| auc_fade RUN_2 | +36.29 L | +38.92 L | **passes, taken** (the larger discovery gain) |
| gap_half RUN_1 | +4.10 L | **-4.97 L** | fails |
| gap_half RUN_2 | +8.33 L | **-0.73 L** | fails |

Options (Rs thousand; the present exit's net and profit factor, then what each version adds or costs, t in brackets). **No version
passes DISCOVERY**, so no FINAL look was taken:

| Strategy | Now: net / PF | LOCK_30 gain (t) | LOCK_50 gain (t) | LEG gain (t) |
|---|---:|---:|---:|---:|
| opt_straddle_exp | +155 / 1.48 | -52 (-2.8) | -6 (-0.7) | -10 (-0.5) |
| opt_straddle_cost | +185 / 1.77 | -56 (-2.9) | -6 (-0.7) | -42 (-1.5) |
| opt_straddle_re | +187 / 1.65 | -31 (-1.3) | -4 (1.1) | -72 (-1.8) |
| opt_straddle_late | +56 / 1.48 | -12 (-0.8) | -1 (0.0) | -10 (-0.5) |
| opt_straddle_comb | +106 / 1.23 | -63 (-1.4) | -29 (-0.8) | - |
| opt_straddle_1030 | +172 / 1.76 | -55 (-3.5) | -1 (-1.3) | -69 (-1.2) |
| opt_straddle_1200 | +102 / 1.51 | -1 (0.2) | +7 (1.3) | -68 (-1.4) |
| opt_prem10 | +57 / 1.87 | -45 (-3.7) | -23 (-2.8) | -12 (-0.2) |
| opt_jade_exp | +58 / 1.40 | -50 (-1.1) | -46 (-1.5) | - |
| opt_icwide_exp | +239 / 1.34 | -101 (-0.8) | -207 (-1.0) | - |
| opt_st30_sell | +223 / 1.22 | -144 (-2.2) | -19 (-0.8) | -137 (-1.2) |
| opt_sensex_1030 | +79 / 1.67 | -4 (0.2) | -1 (-0.7) | -46 (-0.3) |
| opt_sensex_1200 | +93 / 2.21 | +1 (0.5) | +0 (0.1) | -34 (-1.2) |
| opt_strangle_k2 | +224 / 1.49 | -69 (-0.3) | -41 (0.2) | - |
| opt_strangle_k3 | +266 / 1.57 | -159 (-2.0) | -79 (-1.0) | - |
| vrp_naked | +270 / 1.48 | -162 (-0.9) | -37 (-0.4) | - |
| vrp_winged | +155 / 1.09 | -213 (-0.4) | -99 (-0.9) | - |
| opt_ic2510 | -49 / 0.99 | -103 (0.2) | -349 (-0.7) | - |
| opt_wcfri | +61 / 1.04 | +147 (0.2) | +56 (-0.1) | - |

## What the numbers say

- **A trailing stop that starts at the entry costs money everywhere.** These trades bet on a move that comes back; the way there is
  noisy, and a close stop sells the good trades in the noise. The tighter the stop, the more it costs.
- **For sold options it is worse still.** The seller earns by waiting: the premium melts away slowly and the last part of it is
  most of the profit. A stop that "locks" a profit gives that part away and keeps the bad days.
- **What helps is the opposite: do not close the winners at 09:20.** `auc_fade` closes everything after five minutes, although the
  trades that are right often go on. RUN_2 keeps 1,463 of the 2,626 trades (56 %) past 09:20; 465 of them run to 15:15, the median
  one leaves at 10:37.
- **It pays through few large winners.** Only 40 % of the kept trades end better than they stood at 09:20, and on 40 % of the days
  RUN_2 does worse than the present exit (better on 34 %). Without its ten best days the gain is +75.6 L instead of +137.9 L,
  without its 20 best trades +76.7 L, without the 50 best +17.9 L. Expect many small disappointments between the large wins.
- `gap_half` improves by more in t (6.3), and still fails the registered rule: its own FINAL years stay negative.

## `auc_fade` by year (Rs lakh)

| | Trades | Now | RUN_1 | RUN_2 | Entry at the 09:16 open: now | the same, RUN_2 |
|---|---:|---:|---:|---:|---:|---:|
| 2022 | 679 | +82.3 | +93.4 | +124.2 | -30.6 | +24.2 |
| 2023 | 436 | -10.2 | -0.1 | +1.3 | -18.1 | -21.0 |
| 2024 | 572 | +56.7 | +84.7 | +100.1 | -2.4 | +35.4 |
| 2025 | 426 | +66.2 | +73.7 | +76.3 | -0.4 | +2.5 |
| 2026 to 13 Nov | 513 | -6.7 | +0.1 | +24.2 | -27.2 | -9.3 |
| all | 2,626 | +188.2 | +251.8 | +326.1 | -78.7 | +31.8 |
| of which FINAL (from 2 Jun 2025) | 672 | **+2.6** | +11.8 | +38.9 | | |

- RUN_2 is better in every one of the five years, for shorts (+130.6 -> +226.2) and longs (+57.6 -> +99.9), and in every gap band
  (2-3 %: +13.9 -> +87.9; 3-5 %: +74.5 -> +122.9; 5-8 %: +65.0 -> +78.4; 8-20 %: +34.8 -> +36.8).
- Per session on average Rs 15,685 -> Rs 27,174 at Rs 50 L a share; in the last 360 sessions Rs 730 -> Rs 10,811.
- **`auc_fade` as it trades today earned almost nothing in the last 18 months of this test** (+2.6 L on 672 trades of Rs 50 L).
- **`gap_half` as it trades today lost 9.1 L in the same 18 months** (Rs 5 L a trade; 2026: -9.8 L).

## Does the profit need the opening price? (the standing check)

| Net (Rs L) | auc_fade now | auc_fade RUN_2 | gap_half now | gap_close now | split_short now |
|---|---:|---:|---:|---:|---:|
| as tested (entry at the opening price) | +188.2 | +326.1 | +24.61 | +5.17 | +6.04 |
| entry at the 09:16 open | -78.7 | +31.8 | -9.53 | +1.16 | +3.85 |
| every entry 0.3 % worse | -205.5 | -68.2 | -53.12 | +1.82 | +2.74 |
| every entry 0.5 % worse | -468.0 | -340.8 | -104.98 | -0.43 | +0.53 |
| trades whose open was the day's best price (within 0.1 %) | 20 % | | 20 % | 24 % | 13 % |
| their net | +444.7 | | +67.34 | +7.58 | +4.14 |

- **Yes, also with the trailing stop.** RUN_2 improves `auc_fade` for every kind of entry (+110.6 L with the 09:16 entry, +137.2 L
  with entries 0.3 % worse), but with entries 0.3 % worse than the open the strategy still loses. The exit makes a good entry pay
  more; it does not replace the good entry.
- The paper book records the opening price AND, since 29 Dec, what a real order of that moment would have paid (`touch_cost_rs`).
  That measurement decides about real money, not this study.

## Checks made after the result (not gates; no new rule, the tested rules' own trades)

- **A second calculation agrees.** RUN_1 and RUN_2 written again from the text above, without a line of the study's code: 0 of 15,626
  exits differ.
- **The present exits give the earlier studies' results** on the same data (the straddles, prem10, jade, wide condor, Supertrend
  sell, SENSEX, the multi-day strangles, `vrp_naked`, `opt_wcfri`).
- **It is not the dividend days.** Without the days on which the share itself went ex-dividend (99 of the 2,626 trades):
  +188.0 L -> +322.6 L, FINAL +11.1 L -> +46.2 L.
- **More money is tied up for longer.** With RUN_2 on average 1.7 shares (at most 10) stay open after 09:20 on a day with a trade:
  about Rs 85 lakh of shares, Rs 17 lakh of margin; at most Rs 5 crore, Rs 1 crore of margin.
- **Limits.** Today's index members (survivorship); 5 % of the opening prices sit under an old dividend adjustment of the source;
  a real stop order can slip more than the next minute's open. The strategies were found on these same years: only the comparison of
  the exits is new. **NOT PROVEN** in this repository's sense (DSR >= 0.95 at N = 351,099), as every regular rule.
- Not tested: `attn_on` (sold at the next open; the market is shut in between), `ban_short` (batch 21 already looked at stops on this
  history), `pead_h60` (its events are not in this data), the builder (its rules are tested with trailing exits).

## Decision

- **`auc_fade`: RUN_2 meets the registered rule.** It may be built as a setting that is off by default; switching it on is the
  owner's decision.
- **Every other strategy keeps its exit.** No trailing stop for `gap_close`, `split_short` and the 19 option strategies; not for
  `gap_half` either, whose own last 18 months are negative with every exit.
- No further trailing distances, start levels or time limits on this history: the next one would be chosen by its result.

Trial count for the next regular batch: **N = 351,099**.

## Reproduce

    cd algotrader_v4
    python -m pytest test_regular_batch24.py                               # 17 tests on made-up prices
    python -m stratlab.regular_batch24 prepare <source dir> <work dir>     # picks the share trades, computes no result
    python -m stratlab.regular_batch24 run <source dir> <work dir> --out report.json
