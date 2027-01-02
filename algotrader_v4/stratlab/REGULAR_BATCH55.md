# Regular batch 55: six quick trades of 10 to 30 minutes (2 Jan 2027)

Owner: "Find more scalping strategies". `stratlab/regular_batch55.py` was committed and pushed (8f3d076) before any result and run once. Research
only. **N = 351,401.** Next batch: 56. 200 shares, Jan 2022 - Nov 2026 (1,200 sessions); NIFTY / BANKNIFTY May 2021 - Jul 2026.

**None of the six rules passes; all fail the DISCOVERY screen, so no FINAL window was opened.** DISCOVERY = the first 70 % of the sessions:

| Rule | Trades | Won | Before all costs, a trade | Costs, a trade | Net | PF |
|---|---:|---:|---:|---:|---:|---:|
| LAG shares that have not followed the market yet, 10 minutes | 2,734 | 37 % | +Rs 272 | Rs 724 | -12.4 L | 0.61 |
| RUN against the shares that ran furthest with it, 10 minutes | 2,735 | 45 % | +Rs 503 | Rs 724 | -6.0 L | 0.86 |
| THIN against a 1 % move without volume, 15 minutes | 5,912 | 46 % | +Rs 234 | Rs 725 | -29.0 L | 0.75 |
| SQUARE against the day's move while brokers square off, 15:10 - 15:23 | 8,399 | 29 % | -Rs 326 | Rs 725 | -88.2 L | 0.35 |
| HALF the last half hour's pattern of 20 sessions, 14:45 - 15:15 | 8,192 | 41 % | +Rs 491 | Rs 725 | -19.2 L | 0.85 |
| INDEX NIFTY against BANKNIFTY after they drift apart, 15 minutes | 274 | 8 % | +Rs 84 | Rs 3,956 | -10.6 L | 0.03 |

Rs 5 lakh a share trade (0.145 % = Rs 725: about Rs 225 of charges and Rs 500 of slippage), Rs 20 lakh an index leg.

Reading:
- Four of the five share effects are real before costs, but 0.05 to 0.10 % wide. Charges and slippage take 0.145 %.
- SQUARE: the day's gainers and losers go on moving the same way while brokers square off. The reverse earns Rs 326 before costs and would lose too.
- Without any slippage RUN and HALF would have been positive. That needs fills at the price on the screen or limit orders, which 1-minute bars cannot
  test: a limit order is filled most often when the price is about to run through it.

Not to be repeated with other thresholds, holds, hours or numbers of shares, nor reversed.
