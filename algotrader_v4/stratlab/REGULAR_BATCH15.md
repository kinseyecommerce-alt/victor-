# Regular batch 15: known stock rules on mid-size companies, and the fair-list check (24 Dec 2026)

Owner's request: "Find more regular strategies". Research only; nothing trades. Every rule was committed before its results:
`regular_batch15.py` (6f709e9), `regular_momrot_pit.py` (5f10b01), `regular_gap_pit.py` (ebd0c83). **Nothing is added.** DSR is far
below 0.95 everywhere: nothing is proven. Global N = 350,925.

## 1. 19 rules on 105 of today's mid-size names (2013 - 14 Dec 2026)

Swing, week and month rules: excess over holding the same names equally. OVR2, PDR, TOW: raw net. Rs 1 lakh a trade, 0.10 % a side.

| Rule | Trades | Net | PF | DISC h1 / h2 | FINAL net / PF | Verdict |
|---|---:|---:|---:|---|---|---|
| TURTLE55 | 2,035 | +10.00 L | 1.08 | +2.07 L / +3.14 L | - | fails the screen |
| GUPPY | 5,291 | +6.40 L | 1.03 | -0.04 L / +4.22 L | - | fails the screen |
| HIGH52 | 1,727 | +3.32 L | 1.05 | -1.25 L / +1.47 L | - | fails the screen |
| NIFTYSHOP | 1,239 | -26.70 L | 0.62 | -9.30 L / -8.92 L | - | fails the screen |
| RSI2 | 3,911 | +3.85 L | 1.07 | +3.74 L / +3.07 L | -2.95 L / 0.86 | fails FINAL |
| MOMROT | 1,658 | +15.49 L | 1.24 | +4.13 L / +6.25 L | +5.11 L / 1.25 | passes, then fails the fair list (section 2) |
| BTST | 2,726 | -0.66 L | 0.95 | -0.59 L / +2.77 L | - | fails the screen |
| MINERVINI | 1,452 | +4.64 L | 1.06 | +0.64 L / +4.81 L | - | fails the screen |
| VCP | 659 | +4.91 L | 1.18 | -0.61 L / +4.47 L | - | fails the screen |
| WEINSTEIN | 898 | +51.89 L | 1.58 | +17.61 L / +20.88 L | +13.40 L / 1.44 | fails: FINAL lives on 5 trades |
| CRSI | 2,204 | +6.17 L | 1.20 | +2.80 L / +3.81 L | -0.45 L / 0.97 | fails FINAL |
| STR_W | 6,895 | -52.61 L | 0.71 | -19.02 L / -14.84 L | - | fails the screen |
| SEAS12 | 1,428 | -22.63 L | 0.72 | -6.41 L / -6.22 L | - | fails the screen |
| LOWBETA | 1,610 | -30.97 L | 0.69 | -14.67 L / -3.00 L | - | fails the screen |
| MOMREVV | 1,645 | -27.45 L | 0.72 | -9.21 L / -1.10 L | - | fails the screen |
| OVR2 | 7,773 | +20.85 L | 1.23 | +2.85 L / +15.32 L | +2.68 L / 1.11 | fails: loses with doubled slippage |
| PDR | 32,505 | -75.05 L | 0.81 | -27.84 L / -23.54 L | - | fails the screen |
| TOW_DAY | 33,513 | -31.98 L | 0.90 | -13.60 L / -4.15 L | - | fails the screen |
| TOW_NIGHT | 16,672 | +1.67 L | 1.02 | -0.66 L / +7.59 L | - | fails the screen |

## 2. MOMROT on the companies that were mid-size at the time

Lists rebuilt monthly from 3,689 official NSE daily files (3,211 companies, vanished ones included).

| List | Trades | Excess net | PF | Excess 2023 / 2024 / 2025 / 2026 | Verdict |
|---|---:|---:|---:|---|---|
| today's mid-size names (batch 15) | 1,658 | +15.49 L | 1.24 | +2.40 / +2.44 / +0.80 / +0.15 L | passes |
| PIT_MID: ranks 101-200 by traded value then | 1,660 | +0.84 L | 1.01 | -0.43 / -1.90 / -1.76 / -0.31 L | fails the screen |
| PIT_ALL: ranks 1-200 then | 1,660 | +1.29 L | 1.02 | +1.17 / -0.93 / -0.62 / -0.12 L | fails the screen |

About 95 % of the gain came from knowing today's list. Only 17 of the 100 mid-size names of January 2014 are on it. Any
trend or momentum result on a list of today's members should be re-run this way before it is believed.

> **ERRATUM (29 Dec 2026).** The two PIT rows are too low, the verdict stands. `regular_momrot_pit.exit_price` looks for an opening
> price in the ordinary series (EQ) only. A share moved to the trade-for-trade series (BE) in the meantime was therefore booked at
> HALF its last close although it still traded: 12 of the 14 exits without a price of PIT_MID and 18 of the 19 of PIT_ALL.
> Recomputed on the files of batch 25 (3,706 sessions to 14 Dec 2026; the older set lacked most weekend sessions, which alone moves
> these two rules by up to 3 L):
>
> | List | as published, these files | sold at the BE price | DISC h1 / h2 / PF | FINAL net / PF |
> |---|---|---|---|---|
> | PIT_MID | +4.11 L, PF 1.05 | +8.67 L, PF 1.12 | +2.90 L / +7.14 L / 1.19 | -1.37 L / 0.94: fails |
> | PIT_ALL | +2.71 L, PF 1.03 | +10.22 L, PF 1.14 | 0.00 L / +6.96 L / 1.13: fails the screen | - |
>
> Excess of PIT_MID in 2023 / 2024 / 2025 / 2026: +0.61 / -1.13 / -1.39 / +0.39 L. So about half of the gain, not 95 %, came from
> knowing today's list, and MOMROT still fails on the companies of the time. A diagnostic, no new trial. The study file is frozen and
> unchanged. Sections 1 and 3 and every live agent do not use this function.

## 3. The gap fades on the fair lists

| Rule | Trades | Net | PF | FINAL net / PF | FINAL, slippage x2 | 2024 / 2025 / 2026 | Verdict |
|---|---:|---:|---:|---|---:|---|---|
| LARGE_GF3_8 | 4,510 | +23.68 L | 1.40 | +3.42 L / 1.23 | +2.15 L | +1.44 L / +1.33 L / -0.00 L | confirmed |
| MID_3_8 | 5,038 | +33.68 L | 1.57 | +5.28 L / 1.38 | +3.03 L | +3.07 L / +2.16 L / -0.32 L | confirmed |
| MID_3_8_SL3 | 5,038 | +29.15 L | 1.53 | +4.69 L / 1.35 | +2.44 L | +2.77 L / +1.35 L / -0.07 L | confirmed |
| MID_8_15 | 424 | +7.01 L | 1.84 | +0.75 L / 1.33 | +0.54 L | +0.60 L / +0.78 L / -0.05 L | confirmed |

LARGE_GF3_8 is the rule of the live `gap_close` agent. The fades do not depend on today's list: a one-day trade against the gap
does not need the company to have grown. All four were about flat or slightly negative in 2026, and MID_8_15 is thin (108
FINAL trades). Open: whether the gain is still there a few seconds after the auction (regular batch 10, 1-minute bars).

## Checks

- Adjusted prices of the NSE panel against Yahoo's for the 105 names: 12,298 eleven-month returns compared, 291 (2.4 %) differ by
  more than 5 points (small bonuses, demergers and dividends are not adjusted in the panel).
- 14 and 19 of the 1,660 exits had no bar on the exit day.
