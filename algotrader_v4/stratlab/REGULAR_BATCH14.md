# Regular batch 14: mid-size gaps, income options, ETFs, pairs (24 Dec 2026)

Owner's request: "Find more strategies in same nse Market all types of trading". `stratlab/regular_batch14.py` fixed 15 rules
of kinds not tested before and was committed (589ffa1) before any result was computed. Research only; nothing trades. Rules,
data, fills and judge: that file's docstring. DSR is far below 0.95 for every rule at N = 350,904: nothing is proven.

Daily data 28 Jan 2013 - 14 Dec 2026 (3,410 sessions, FINAL from 20 Oct 2022); options 24 May 2021 - 2 Jul 2026 (260 cycles).

| Rule | Trades | Net | PF | DISC h1 / h2 | FINAL net / PF | FINAL, slippage x2 | Frozen verdict |
|---|---:|---:|---:|---|---|---:|---|
| MG2_3 mid-size gap fade 2-3 % | 7,581 | +32.29 L | 1.42 | 18.71 / 13.50 L | +0.07 L / 1.00 | -3.68 L | fails FINAL |
| MG3_8 3-8 % | 5,478 | +47.90 L | 1.85 | 23.34 / 19.72 L | +4.84 L / 1.29 | +2.13 L | passes; MG3_8_SL3 is the better twin |
| MG3_8_SL3 the same, 3 % stop | 5,478 | +44.82 L | 1.87 | 20.64 / 18.54 L | +5.63 L / 1.38 | +2.92 L | **ADD** |
| MG8_15 8-15 % | 458 | +8.55 L | 1.89 | 3.43 / 2.71 L | +2.41 L / 2.41 | +2.17 L | **ADD** |
| CC_SD1 covered call, 1 sd | 257 | +2.18 L | 1.32 | 1.15 / -0.22 L | - | - | fails the screen |
| CC_SD05 covered call, 0.5 sd | 257 | +1.81 L | 1.10 | 1.13 / -2.48 L | - | - | fails the screen |
| CSP_SD1 cash-secured put, 1 sd | 256 | +3.92 L | 1.48 | 2.12 / 0.16 L | +1.64 L / 1.96 | +1.57 L | same bet as the naked strangle (0.74) |
| CSP_SD05 cash-secured put, 0.5 sd | 257 | +5.11 L | 1.29 | 3.24 / 1.03 L | +0.83 L / 1.17 | +0.68 L | **ADD** |
| CSP_TR the same, uptrend only | 145 | +0.50 L | 1.05 | 0.24 / 0.41 L | - | - | fails the screen |
| ETF_SHOP | 367 | -2.44 L | 0.83 | -1.65 / -1.73 L | - | - | fails (vs holding NIFTYBEES) |
| ETF_MOM | 324 | -0.02 L | 1.00 | -0.27 / -1.15 L | - | - | fails |
| ETF_RSI2 | 1,059 | -5.18 L | 0.66 | -1.75 / -1.82 L | - | - | fails |
| PAIR_60 | 1,365 | +47.53 L | 1.33 | 34.84 / 17.92 L | -5.23 L / 0.89 | -9.40 L | fails FINAL |
| PAIR_20 | 2,649 | +38.97 L | 1.19 | 31.07 / 14.51 L | -6.60 L / 0.88 | -14.17 L | fails FINAL |
| PAIR_DAY | 10,898 | -150.43 L | 0.70 | -65.93 / -55.00 L | - | - | fails |

Correlation of the daily net with GF3_8 (gap_close): MG3_8 0.54, MG3_8_SL3 0.38, MG8_15 0.45. CSP_SD05 with the naked
strangle: 0.68, just under the 0.70 limit.

## Checks made after the results (they do not change the frozen verdicts)

- **Prices.** 200 random MG3_8 / MG8_15 trades against NSE's official bhavcopy: 153 found (renamed symbols are missing), all
  153 with the same open -> close return within 0.3 %; 149 were real gaps on NSE's own previous close.
- **The mid-size edge is shrinking.** MG3_8: 2024 +3.99 L, 2025 +0.31 L, 2026 -0.68 L. MG3_8_SL3: +3.61 / +0.74 / -0.41 L.
- **Cheap shares.** Below Rs 100 the price step (0.05) is a large part of a fill. Without them the FINAL net of MG3_8_SL3 is
  +3.73 L (x2 slippage +1.31 L) and of MG8_15 +2.29 L (+2.08 L). A live version would need that floor.
- **MG8_15 is thin**: 119 FINAL trades; without its 5 best days +0.62 L.
- **CSP_SD05 is mostly a bet on a rising NIFTY**: correlation with the index over the cycle 0.72; +16.2 L in rising cycles,
  -11.1 L in falling ones; about Rs 820 a cycle beyond that. 2026 is -1.41 L, the worst cycle -1.55 L, and FINAL without its 3
  best trades is only +0.07 L. Holding NIFTY in the same size made +10.7 L.

## Recommendation

- CSP_SD05: do not add.
- MG3_8_SL3 and MG8_15: decide after regular batch 10. It runs the 3-8 % and 8-15 % fades with and without the 3 % stop on
  1-minute bars of NIFTY 100 and the added NIFTY 200 names, with the real 15:15 exit, the stop in bar order and a LATE entry, which
  daily bars cannot show: whether the gain is still there a few seconds after the auction.
- ETFs, pairs and covered calls: nothing to add. The pairs worked until 2021 and have lost since.
