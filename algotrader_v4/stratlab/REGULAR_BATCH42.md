# Regular batch 42: the expiry-day pullback in four other constructions (1 Jan 2027)

Owner, after batch 41 failed: "It's my idea you can optimize to your idea". `stratlab/regular_batch42.py` was committed and pushed
(9a20fe4) before any result and run once on batch 41's sessions, whose results were known: weaker evidence than usual. Research only.
N = 351,320.

**None of the 12 rules passes.** SPR = the turn bought as a spread; TRD = the turn only with the day's direction; IDX = jump and pullback
read on the index, in-the-money option; FAD = the jump sold as a spread. _H held to 15:15, _S with a stop and a target.

| Rule | Trades | Wins | Net Rs L (PF) | without / 3 x slippage | DISCOVERY halves | without 3 best | Verdict |
|---|---:|---:|---:|---:|---:|---:|---|
| SENSEX SPR_H | 93 | 28 % | +3.9 (1.14) | +5.4 / +0.9 | -2.1 / +1.4 | -5.6 | screen fails |
| SENSEX TRD_H | 87 | 29 % | +7.2 (1.23) | +8.5 / +4.8 | -3.5 / +1.1 | -7.3 | screen fails |
| SENSEX TRD_S | 81 | 44 % | +6.1 (1.47) | +7.2 / +3.8 | +2.6 / +6.1 | +1.9 | FINAL -2.6 L (PF 0.57): fails |
| SENSEX IDX_H | 33 | 46 % | +1.0 (1.08) | +1.7 / -0.3 | -3.3 / +1.6 | -7.4 | screen fails |
| SENSEX IDX_S | 33 | 39 % | -3.1 (0.71) | -2.5 / -4.4 | -4.8 / +3.4 | -6.6 | screen fails |
| SENSEX FAD_H | 120 | 85 % | -1.0 (0.88) | -0.6 / -1.8 | +1.0 / +0.0 | -2.2 | FINAL -2.1 L (PF 0.51): fails |
| NIFTY SPR_H | 165 | 32 % | +1.4 (1.04) | +3.3 / -2.4 | -3.9 / -1.5 | -3.3 | screen fails |
| NIFTY TRD_H | 138 | 30 % | -5.4 (0.85) | -4.2 / -7.9 | -1.2 / -5.3 | -12.0 | screen fails |
| NIFTY TRD_S | 125 | 42 % | -3.1 (0.79) | -2.0 / -5.2 | -2.3 / +0.3 | -5.4 | screen fails |
| NIFTY IDX_H | 66 | 35 % | -8.4 (0.66) | -7.3 / -10.8 | -2.2 / -2.8 | -15.5 | screen fails |
| NIFTY IDX_S | 66 | 35 % | -6.9 (0.66) | -5.7 / -9.3 | -1.2 / -2.9 | -11.0 | screen fails |
| NIFTY FAD_H | 199 | 77 % | -0.1 (1.00) | +0.7 / -1.7 | +2.0 / -0.1 | -1.2 | screen fails |

Reading: the trend filter helps on SENSEX (TRD_S: +6.1 L against batch 41's +4.0 L, still positive without its three best trades), but all of
it was earned by mid-2025; the last 31 trades lose, and the same rule loses on NIFTY. The spread costs less and is the only construction
positive on both indices, by a margin that triple slippage removes on NIFTY. Selling the jump wins 77 to 85 % of the days and still earns nothing:
the market prices these moves about right, in both directions. The pullback after an expiry-day jump is closed: no further
constructions, filters, strikes or hours on these sessions.
