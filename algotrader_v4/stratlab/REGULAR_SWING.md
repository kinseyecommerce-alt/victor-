# Named swing / positional strategies, fixed and market-adaptive (14 Dec 2026)

Research only; nothing here trades. `stratlab/regular_swing.py` (pre-registered in 8759edd). Daily bars of the forward
lab's 97 NIFTY-100 symbols + NIFTY 50, 2012-01 .. 2026-12-14 (Yahoo, split-adjusted, not committed); 3,410 judged
sessions from 2013-01-28. Rs 1 lakh CNC per position, delivery costs, +/- 0.05 % fills. Judged on EXCESS P&L = net minus
the same money in the equal-weight 97 stocks over the same holding (removes the survivorship of today's members and
plain market drift). `_MKT` = new entries only when NIFTY's previous close > its SMA200. N = 110,871.

| rule | trades | raw net | excess net | PF (excess) | screen |
|---|---|---|---|---|---|
| DARVAS / _MKT | 3,264 / 2,824 | +33.6 L / +33.1 L | -27.6 L / -18.6 L | 0.77 / 0.81 | no |
| SMA44 / _MKT | 7,446 / 6,173 | -14.5 L / -11.9 L | -42.7 L / -34.9 L | 0.64 / 0.65 | no |
| NIFTYSHOP / _MKT | 1,121 / 1,042 | +34.2 L / +30.4 L | -14.9 L / -14.1 L | 0.72 / 0.71 | no |
| V20 / _MKT | 47 / 35 | +12.9 L / +9.0 L | +8.9 L / +6.5 L | 18.5 / 29.9 | no (too few trades) |
| TURTLE20 / _MKT | 4,974 / 4,304 | +79.3 L / +62.5 L | -25.0 L / -17.4 L | 0.85 / 0.88 | no |
| TURTLE55 / _MKT | 2,595 / 2,353 | +90.4 L / +83.0 L | -4.0 L / +1.0 L | 0.96 / 1.01 | no |
| GUPPY / _MKT | 6,419 / 5,136 | +116.2 L / +93.4 L | -6.2 L / +3.0 L | 0.97 / 1.02 | no |
| UTBOT / _MKT | 17,309 / 12,831 | +46.4 L / +27.5 L | -83.1 L / -54.5 L | 0.76 / 0.79 | no |
| BTST / _MKT | 2,997 / 2,230 | -1.4 L / +0.2 L | -6.6 L / -4.3 L | 0.49 / 0.52 | no |
| HIGH52 / _MKT | 1,922 / 1,764 | +29.5 L / +31.0 L | -5.5 L / -1.6 L | 0.92 / 0.97 | no |
| RSI2 / _MKT | 4,754 / 3,935 | +14.4 L / +14.4 L | -4.2 L / -3.5 L | 0.93 / 0.92 | no |
| MOMROT / _MKT | 1,660 / 1,220 | +26.0 L / +21.7 L | -0.6 L / +3.3 L | 0.99 / 1.08 | _MKT yes, FINAL -1.28 L (PF 0.89) |
| NIFTYABS (1 NIFTY future lot) | 112 | +2.2 L | (raw) | 1.22 | no (too few trades) |

> Correction 31 Dec 2026: the V20 row is wrong. The code never booked a position that missed its target, so every loser is left out. With them the
> rule fails (`REGULAR_BATCH37.md`).

- Most rules make money in raw terms only because 2013-2026 was a bull market in stocks that are still in the
  NIFTY 100: holding all 97 equally over the same days made as much or more. After that, every rule except V20 is at
  or below zero. Nothing is proven (DSR 0).
- The market filter (_MKT) improves 11 of 12 stock rules (it avoids buying in falls), but only lifts TURTLE55,
  GUPPY and MOMROT to about break-even; MOMROT_MKT passed the screen and failed its one FINAL look.
- V20 (buy back at the start of a 20 % green run, sell at its top) is the only clearly positive excess result:
  47 trades in 14 years, too few to judge, and the most exposed to survivorship (a stock that never recovered and
  left the index is missing; its trade would sit open for 250 sessions). Not added.
- BTST loses before and after costs.

Conclusion: none of the 13 named swing strategies, fixed or market-adaptive, beats simply holding the same stocks.
Nothing is added to the swing / futures agents.
