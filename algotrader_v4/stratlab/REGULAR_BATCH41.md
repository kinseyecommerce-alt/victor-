# Regular batch 41: buy the pullback after an option's first big jump on expiry day (1 Jan 2027)

Owner's request: "Also try this", with two charts of the SENSEX 81500 call of 31 Dec 2026 (92 -> 660, back to about 262, then 595).
`stratlab/regular_batch41.py` was committed and pushed (bfef50b) before any result and run once. Research only. N = 351,308. The
afternoon of the charts is not in the data (SENSEX 144 expiry sessions Aug 2023 - May 2026, NIFTY 259, May 2021 - May 2026).

**None of the 12 rules passes.** D = bought at the half-way pullback, T = at the first 15-minute candle that closes up after it, R = at
the first that closes back above the middle; _H held to 15:15, _S sold at half the price or back at the old high. Rs 1 lakh a trade.

| Rule | Trades | Wins | Net Rs L (PF) | without / 3 x slippage | DISCOVERY halves | without 3 best | Verdict |
|---|---:|---:|---:|---:|---:|---:|---|
| SENSEX D_H | 120 | 13 % | -0.1 (1.00) | +0.9 / -2.1 | -9.6 / -2.7 | -19.6 | screen fails |
| SENSEX D_S | 120 | 34 % | -1.0 (0.94) | -0.1 / -2.9 | -0.1 / -1.7 | -4.1 | screen fails |
| SENSEX T_H | 93 | 25 % | +3.7 (1.10) | +5.0 / +1.3 | -4.7 / -1.5 | -14.4 | screen fails |
| SENSEX T_S | 89 | 43 % | +4.0 (1.28) | +5.2 / +1.7 | +2.9 / +2.1 | -0.2 | FINAL -1.03 L (PF 0.82): fails |
| SENSEX R_H | 88 | 28 % | +3.7 (1.11) | +5.0 / +1.1 | -7.9 / -1.5 | -14.4 | screen fails |
| SENSEX R_S | 83 | 47 % | -1.0 (0.93) | +0.2 / -3.3 | -0.3 / -0.3 | -3.2 | screen fails |
| NIFTY D_H | 199 | 21 % | -10.0 (0.72) | -9.0 / -12.0 | -5.8 / -3.4 | -15.8 | screen fails |
| NIFTY D_S | 199 | 37 % | -2.2 (0.86) | -1.3 / -4.2 | -1.1 / -0.6 | -4.1 | screen fails |
| NIFTY T_H | 165 | 29 % | -5.8 (0.87) | -4.3 / -8.8 | -4.4 / -5.1 | -12.4 | screen fails |
| NIFTY T_S | 152 | 41 % | -3.7 (0.80) | -2.5 / -6.3 | -3.1 / -0.7 | -6.3 | screen fails |
| NIFTY R_H | 145 | 34 % | -4.6 (0.88) | -3.0 / -7.8 | -3.7 / -3.6 | -11.1 | screen fails |
| NIFTY R_S | 130 | 48 % | -3.5 (0.80) | -2.1 / -6.2 | -3.1 / -1.5 | -5.7 | screen fails |

Reading: waiting for the pullback and the turn is better than buying at the half-way mark, yet only SENSEX T_S passes the first 70 %, and it
loses in the last 30 % and on NIFTY. The SENSEX rules held to 15:15 that end positive live on three trades. All six NIFTY rules lose even
with no slippage. Not to be repeated with other depths, candles, stops, targets, strikes or hours.
