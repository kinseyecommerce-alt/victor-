# Regular batch 39: shares in the minutes after news published during the session (1 Jan 2027)

Owner's request: "Find more ideas like this for shares", after batch 38's share bursts lost. `stratlab/regular_batch39.py` was
committed and pushed (7ea1685) before any result was computed and run once. Research only; nothing trades.

The information is new: no earlier study used the time of day of a company filing. The clock starts in the minute the exchange
publishes it, the trade is done 2 or 6 minutes later and closed at 15:15.

Data: the exchange's announcements (60 months, 8,312 to 22,140 a month), its board-meeting notices and daily files, 1-minute bars of
every share; 1,200 sessions, Jan 2022 - Nov 2026. First filing of its class a day, 09:30 - 14:30: 22,618 events, 11,482 of them on
EQ shares that trade Rs 10 crore a day (2,920 results, 1,044 order wins, 7,518 other news). 206 of 2,603 symbols have no prices.

**None of the 8 rules passes the first screen; all 8 lose money.** Rs 1 lakh a trade, 0.10 % slippage a side, N = 351,290.

| Rule | Trades | Wins | Net Rs | PF | Without slippage | DISCOVERY halves |
|---|---:|---:|---:|---:|---:|---|
| RES_GO_H results, with the move | 1,410 | 42 % | -4.08 L | 0.80 | -1.28 L | -0.57 / -2.27 L |
| RES_GO_S the same, stop 1 % / target 3 % | 1,410 | 30 % | -3.02 L | 0.75 | -0.22 L | -0.42 / -1.52 L |
| RES_FADE_H results, against the move | 1,417 | 49 % | -3.81 L | 0.81 | -1.00 L | -1.20 / -0.73 L |
| ORD_GO_H order win, with the move | 182 | 29 % | -1.27 L | 0.48 | -0.90 L | -0.17 / -0.60 L |
| ORD_NOW_H order win, bought at once | 1,038 | 31 % | -4.59 L | 0.50 | -2.53 L | -0.69 / -1.61 L |
| NEWS_GO_H other news, with the move | 576 | 35 % | -2.61 L | 0.62 | -1.46 L | -0.58 / -0.99 L |
| NEWS_FADE_H other news, against the move | 579 | 54 % | -0.64 L | 0.89 | +0.51 L | -0.05 / -0.61 L |
| BIG_GO_H any news, move of 3 % | 504 | 42 % | -1.91 L | 0.78 | -0.91 L | +0.37 / -1.61 L |

Reading:
- After results the move five minutes later is fair: with it and against it both lose about the charges.
- Order wins are sold into: bought at once they win 31 % of the time and lose 0.24 % a trade even without slippage.
- Selling after good news (ORD reversed) was not registered and is not tested afterwards; before slippage it would have had about
  0.16 % a trade at once, less than the 0.28 % that a day trade costs.
- FINAL was not looked at. Do not retest with another wait, threshold, stop, hour, class or the reverse.
- Limits: 56 exits (rule by rule) stood at the price band at 15:15 and could not have been done at the price used.
