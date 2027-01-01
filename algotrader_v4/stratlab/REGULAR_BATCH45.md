# Regular batch 45: two quick option trades (1 Jan 2027)

Owner: "Find more scalping strategies". `stratlab/regular_batch45.py` was committed and pushed (d9de608) before any result and run once.
Research only. Real 1-minute option prices, one short leg's / the straddle's Rs 5 L margin. N = 351,346.

**Selling an at-the-money straddle for 15 to 60 minutes loses in every form. Trading the settlement average at 15:20 on expiry day
passes the frozen tests on both indices, bought and sold. DSR is 0, so by the lab's rule nothing is proven.**

| Rule | Trades | Wins | Net Rs (PF) | DISCOVERY halves | FINAL (PF) | no slippage / 3 x | Verdict |
|---|---:|---:|---:|---:|---:|---:|---|
| NIFTY SELL_1510 | 151 | 63 % | +59,335 (1.61) | +21,471 / +20,813 | +17,051 (1.86) | +68,251 / +41,503 | passes (SENSEX twin fails) |
| NIFTY BUY_1510 | 111 | 58 % | +53,669 (1.81) | +35,162 / +8,965 | +9,542 (1.53) | +62,643 / +35,720 | fails: SENSEX negative |
| **NIFTY SELL_1520** | 81 | 85 % | **+53,979 (10.5)** | +19,544 / +18,488 | +15,947 (8.9) | +57,990 / +45,956 | **passes** |
| **NIFTY BUY_1520** | 56 | 77 % | **+33,388 (6.5)** | +12,216 / +9,692 | +11,480 (7.8) | +37,573 / +25,017 | **passes** |
| SENSEX SELL_1510 | 95 | 42 % | +14,278 (1.24) | +5,314 / +17,891 | -8,927 (0.56) | +22,285 / -1,736 | fails |
| SENSEX BUY_1510 | 109 | 34 % | -3,848 (0.94) | -6,919 / +10,557 | not looked at | +2,724 / -16,991 | fails |
| **SENSEX SELL_1520** | 74 | 80 % | **+57,224 (10.6)** | +26,484 / +23,505 | +7,235 (3.7) | +60,852 / +49,966 | **passes** |
| **SENSEX BUY_1520** | 73 | 81 % | **+51,990 (10.2)** | +23,745 / +21,832 | +6,413 (4.0) | +56,031 / +43,910 | **passes** |
| NIFTY OPEN15 / OPEN30 / NOON60 | 984 / 984 / 974 | 29 / 35 / 23 % | -4.1 / -3.8 / -5.3 L | all negative | not looked at | -0.3 / +0.0 / -1.7 L without | fail |
| SENSEX OPEN15 / OPEN30 / NOON60 | 525 / 525 / 500 | 38 / 40 / 23 % | -1.4 / -1.6 / -2.3 L | all negative | not looked at | +0.5 / +0.3 / -0.6 L without | fail |

## A profit factor of 10 means: look for the fault first (checks after the run, descriptive)

- **Prices:** the options picked are 0.1 to 0.2 % in the money and heavily traded (median tens of thousands of lots in the entry minute);
  one of 284 entries at 15:20 had a minute without trades.
- **Speed is not needed:** entered one, two or three minutes later the four 15:20 rules keep 54 to 93 % of their net.
- **The worst price of the entry minute** instead of its open still leaves +20.7 / +8.5 / +39.8 / +36.9 thousand at 15:20 (order of the
  table). The 15:10 rules turn negative there: they live on the fill.
- **The settlement:** on 61 monthly NIFTY expiries the exchange's own final settlement price less the average used here is -0.7 points
  (deviation 3.3). Against the last index price the deviation is 25 points: that gap is the whole idea. SENSEX was not checked.
- The pricing formula equals a simulation of 200,000 index paths.

## Limits

- **Small and rare:** about Rs 600 to 800 a trade at this size; a signal on roughly a third of the NIFTY and half of the SENSEX expiries.
- **NIFTY has faded:** 2026 (to May) +235 and -320 on 5 trades each; SENSEX 2026 +4,946 and +3,957 on 11 and 10.
- Data end in May 2026. From 3 Aug to 4 Dec 2026 the settlement came from the closing auction, where this idea does not hold. Since
  7 Dec 2026 it is the 15:00 - 15:30 average again (press and broker summaries; `validated_strangle.settle_index`). No data of the new
  regime is tested. The trading hours of the expiring options under the new timetable must be checked before any trial.
- The position is held to settlement with no stop. The worst trade was Rs 1,500; a sold option has no upper limit in a sudden move.

Not to be repeated with other minutes, gaps, strikes or holding times; only real bid / ask prices can add something.
