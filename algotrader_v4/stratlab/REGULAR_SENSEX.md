# Regular batch 11: SENSEX weekly options (`stratlab/regular_sensex.py`)

Owner's request 24 Dec 2026, after SENSEX fell about 850 points from its open on an expiry day and no agent traded it.
Rules committed before any result; run once, not tuned. Research only: nothing here trades. N = 350,867.

**Data.** 1-minute SENSEX index and option bars (the NIFTY studies' source, not committed), 7 Aug 2023 .. 2 Jul 2026: 682
sessions, 144 expiry days. ATM bars are complete on expiry days; closes agree within 1 % with a second public source on
more than 98 % of the matched bars. 24 Dec 2026 itself is not in the data.

## Result

- **Two rules pass** (paper candidates, short history, NOT proven: DSR 0.00): the expiry-day ATM straddle sold at 10:30 (30 %
  leg stops) and at 12:00 (40 % leg stops). They are the rules `opt_straddle_1030` / `opt_straddle_1200` trade on NIFTY.
- **Following an early move does not pass.** The 10:15 debit spread and the 10:15 option purchase look very good on SENSEX
  (+Rs 13.5 L and +Rs 14.5 L), but on 39 trades only (31 in DISCOVERY, 40 needed); three trades make 80 % / 90 % of the
  profit; the same rules at 09:45 and 11:15 are weak or lose; and on NIFTY the same rules lose Rs 8.1 L / Rs 10.1 L.
- Fading the move (R_CS_1015) loses heavily on SENSEX.
- On every session (family C) the spread seller loses; the two buyers make a little on SENSEX (PF 1.25 / 1.10) with 121 of the
  150 trades needed; all three lose on NIFTY.
- A move of 0.4 % by the decision time came on only 21 .. 45 of the 144 expiry days, so families B and D could not reach the
  minimum count: "too few trades" means not shown to work, not shown to fail.

| passer | trades | net (1 lot of 20) | average a day | win rate | worst day | worst drawdown |
|---|---:|---:|---:|---:|---:|---:|
| A_1030 | 144 | +Rs 79,179 | +Rs 550 | 65 % | -Rs 5,639 | -Rs 24,402 |
| A_1200 | 144 | +Rs 93,088 | +Rs 646 | 72 % | -Rs 5,489 | -Rs 10,497 |

The two are nearly independent (daily correlation 0.02); together the worst day was -Rs 9,216. Both also made money on the 39
expiry days with a move of 0.4 % or more by 10:15 (+Rs 17,848 and +Rs 41,211).

## All 22 rules

Net in Rs with (PF); NIFTY = the same rule on NIFTY, with (PF, trades).

| rule | trades | net (PF) | DISCOVERY half 1 / half 2 | FINAL (PF) | NIFTY | verdict |
|---|---:|---:|---:|---:|---:|---|
| A_STR50 | 144 | +77,993 (1.41) | +31,667 / +54,562 | -8,237 (0.85) | - | FINAL fails |
| A_COST50 | 144 | +53,884 (1.31) | +13,370 / +44,352 | -3,838 (0.91) | - | FINAL fails |
| A_RE1230 | 144 | +33,372 (1.18) | +9,938 / +36,932 | -13,498 (0.78) | - | FINAL fails |
| A_1030 | 144 | +79,179 (1.67) | +33,622 / +10,938 | +34,619 (2.29) | - | ADD (short history) |
| A_1200 | 144 | +93,088 (2.21) | +32,973 / +36,954 | +23,162 (2.02) | - | ADD (short history) |
| A_1430 | 144 | +29,461 (1.58) | +13,442 / +12,776 | +3,243 (1.17) | - | fails: loses without its 3 best trades |
| A_COMB30 | 144 | +30,658 (1.11) | -84 / +59,709 | - | - | screen fails |
| A_ICWIDE | 143 | +53,956 (1.09) | -33,065 / +136,465 | - | - | screen fails |
| A_JADE | 144 | -4,185 (0.96) | -2,921 / +10,375 | - | - | screen fails |
| F_CS_0945 | 21 | -71,679 (0.83) | +7,395 / -74,240 | - | -35,039 (0.96, 46) | too few trades |
| F_CS_1015 | 39 | +283,122 (1.60) | +244,845 / +60,358 | - | +9,469 (1.01, 63) | too few trades |
| F_CS_1115 | 45 | -230,121 (0.71) | +82,409 / -163,949 | - | +80,192 (1.07, 80) | too few trades |
| F_DS_0945 | 21 | +80,806 (1.09) | -71,283 / -78,492 | - | -641,260 (0.69, 46) | too few trades |
| F_DS_1015 | 39 | +1,353,469 (2.03) | +291,001 / +955,560 | - | -813,380 (0.70, 63) | too few trades |
| F_DS_1115 | 45 | +215,800 (1.11) | +130,760 / +140,399 | - | +318,390 (1.11, 80) | too few trades |
| F_BUY_0945 | 21 | +220,656 (1.19) | -8,644 / -163,290 | - | -1,401,489 (0.49, 46) | too few trades |
| F_BUY_1015 | 39 | +1,454,980 (1.87) | +258,537 / +1,010,303 | - | -1,013,910 (0.70, 63) | too few trades |
| F_BUY_1115 | 45 | -283,951 (0.88) | -13,138 / -152,003 | - | +63,825 (1.02, 80) | too few trades |
| F_CS_1015-all | 159 | -642,246 (0.70) | -1,077 / -536,697 | - | -1,077,083 (0.74, 302) | too few trades |
| F_DS_1015-all | 161 | +675,621 (1.25) | +194,058 / +417,659 | - | -1,916,626 (0.65, 302) | too few trades |
| F_BUY_1015-all | 161 | +432,702 (1.10) | +165,372 / +62,750 | - | -1,644,248 (0.81, 302) | too few trades |
| R_CS_1015 | 39 | -765,891 (0.33) | -362,204 / -382,472 | - | +168,493 (1.17, 63) | too few trades |

## Limits and next step

- 144 expiry days over three expiry weekdays; the minimum trade count had to be lowered from 150 to 40, so a pass is weaker
  evidence than on NIFTY.
- The app has no BSE option support yet (instrument list, quotes, expiry calendar, paper settlement). Trading A_1030 / A_1200
  on SENSEX in PAPER needs that first; the owner decides.
