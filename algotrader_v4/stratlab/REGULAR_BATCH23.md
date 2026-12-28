# Regular batch 23: F&O crowding before a ban (28 Dec 2026)

Daily search (owner, 25 Dec: "Continually find new like this"; 27 Dec: "Find few more ways of trading this is very low margin
current system"). `stratlab/regular_batch23.py` was committed and pushed (04f5946) before any result was computed. Research
only; nothing trades.

The information is new: no earlier study and no builder block read the exchange's daily combined open-interest file. For every
F&O share it gives the market-wide position limit (MWPL) and the "limit for next day" = 95 % of the MWPL minus the open interest
the exchange counts against it. From the two, u = the share of the limit in use. At 95 % the share goes on the ban list (batch
21's trigger); this batch asks what happens BEFORE that: when u crosses 80 % or 90 %, and when it jumps or falls by 5 points in
one session. The file of a session is made after its close, so every rule knows it before the next open.

Data: NSE's daily price files (batch 21's panel) and 3,454 combined open-interest files, 10 Dec 2012 - 14 Dec 2026. 17 Jan 2013 -
14 Dec 2026, 3,429 sessions, FINAL from 12 Oct 2022. Events: 3,240 crossings of 80 %, 1,208 of 90 %, 12,714 surges (6,905 after
an up day, 5,772 after a down day), 8,604 drops. Rs 1 lakh a trade, entry at the open, at most 10 positions a rule, slippage
0.10 % a side, N = 351,016 + 11 = 351,027. Net of the held buy = excess over the equal-weight list of ranks 1-200; day rules and
the futures shorts: raw. Gross a trade is after slippage, before costs.

| Rule | Trades | Net | Raw net | PF | Gross a trade | DISC trades | DISC h1 / h2 / PF | Screen | FINAL trades / net / PF |
|---|---:|---:|---:|---:|---:|---:|---|---|---|
| CROSS80_L crossed 80 %: buy, out at the close | 3,240 | -23.77 L | -23.77 L | 0.52 | -0.65 % | 2,110 | -7.74 L / -8.56 L / 0.53 | fails | not looked at |
| CROSS80_S crossed 80 %: short, out at the close | 3,240 | +5.55 L | +5.55 L | 1.17 | +0.25 % | 2,110 | +2.09 L / +2.32 L / 1.19 | passes | 1,130 / +1.13 L / 1.12 |
| CROSS90_L crossed 90 %: buy | 1,208 | -11.00 L | -11.00 L | 0.43 | -0.83 % | 810 | -3.77 L / -4.50 L / 0.42 | fails | not looked at |
| CROSS90_S crossed 90 %: short | 1,208 | +4.21 L | +4.21 L | 1.38 | +0.43 % | 810 | +1.61 L / +2.10 L / 1.48 | passes | 398 / +0.49 L / 1.15 |
| SURGE_WITH u up 5 points: with yesterday's move | 11,383 | -45.84 L | -45.84 L | 0.68 | -0.32 % | 6,938 | -16.98 L / -15.84 L / 0.67 | fails | not looked at |
| SURGE_FADE u up 5 points: against the move | 11,383 | -17.80 L | -17.80 L | 0.86 | -0.07 % | 6,938 | +0.04 L / -6.19 L / 0.93 | fails | not looked at |
| DROP_WITH u down 5 points: with the move | 3,241 | -9.20 L | -9.20 L | 0.76 | -0.20 % | 2,182 | -3.98 L / -1.87 L / 0.80 | fails | not looked at |
| DROP_FADE u down 5 points: against the move | 3,241 | -8.98 L | -8.98 L | 0.76 | -0.19 % | 2,182 | -1.70 L / -4.74 L / 0.77 | fails | not looked at |
| CROSS90_5_S crossed 90 %: short the future, hold 5 | 1,137 | +2.52 L | +2.52 L | 1.09 | +0.32 % | 768 | +0.57 L / +2.10 L / 1.13 | fails | not looked at |
| SURGE_UP_5 surge after an up day: buy, hold 5 | 4,059 | -34.93 L | -21.16 L | 0.67 | -0.29 % | 2,743 | -11.89 L / -14.58 L / 0.66 | fails | not looked at |
| SURGE_DN_5 surge after a down day: short the future, hold 5 | 3,770 | -6.46 L | -6.46 L | 0.93 | -0.07 % | 2,374 | -1.08 L / -1.44 L / 0.96 | fails | not looked at |

**No rule meets the frozen add rule.**

## What the numbers say

- **A crowded share falls the next day, and the more crowded the more it falls.** From the open to the close, before slippage
  and costs: -0.45 % on the session after u crossed 80 %, -0.63 % after 90 %, -0.80 % on the first ban day (batch 21). The buy
  rules are the mirror and lose heavily.
- **The two shorts pass the DISCOVERY screen and fail in FINAL.** After costs CROSS80_S keeps Rs 171 a trade (0.17 %),
  CROSS90_S Rs 348 (0.35 %):

| | FINAL net / PF | FINAL, slippage x2 | FINAL without 3 best | Whole period, slippage x2 | Years + | Add rule |
|---|---|---:|---:|---:|---|---|
| CROSS80_S | +1.13 L / 1.12 | **-1.11 L** | +0.65 L | -0.89 L | 10 of 14 | **fails** |
| CROSS90_S | +0.49 L / 1.15 | **-0.30 L** | +0.17 L | +1.81 L | 9 of 14 | **fails** |

  DSR 0.00 at N = 351,027 for both: NOT PROVEN, as every regular rule.
- By year (L), CROSS90_S: 2013 +0.56, 2014 +0.24, 2015 -0.03, 2016 +0.66, 2017 +0.06, 2018 +0.69, 2019 +0.42, 2020 -0.22,
  2021 +1.03, 2022 +0.42, 2023 -0.08, 2024 +0.75, **2025 -0.12, 2026 -0.18**. CROSS80_S: 2013 +1.57, 2018 +2.01, 2020 -1.02,
  2024 +0.68, 2025 +0.01, 2026 -0.01. As for the ban-day short, the two newest years earn nothing: since SEBI counts open
  interest by delta (2025) fewer shares get crowded (crossings of 90 %: 173 in 2024, 54 in 2025, 41 in 2026).
- **A jump or a fall of the open interest says nothing.** SURGE and DROP lose in both directions: after a surge the move of
  the day before is reversed by about 0.1 % the next day, after a drop by nothing - far less than one trade costs.
- **Nothing is left after the first day.** The 5-session short earns less gross a trade (0.32 %) than the one-day short (0.43 %),
  and the two "build-up" rules of the trading books (rising price with rising open interest: buy; falling price with rising
  open interest: short) both lose: the buy -34.93 L against the list, -21.16 L raw.

## Does the profit need the opening price? (the standing check, part of the frozen study)

"Best price" = the open was the day's high for these shorts (within 0.1 %): any later entry that day is a worse one.

| Rule | Trades that opened at the day's high | Their net | All other trades | Their net |
|---|---:|---:|---:|---:|
| CROSS80_S | 245 (7.6 %) | +7.91 L | 2,995 | **-2.36 L** |
| CROSS90_S | 91 (7.5 %) | +2.82 L | 1,117 | +1.39 L (Rs 124 a trade) |

| Every entry worse than the open by | CROSS80_S net / PF | its FINAL | Years + | CROSS90_S net / PF | its FINAL | Years + |
|---|---|---:|---|---|---:|---|
| 0 (as tested) | +5.55 L / 1.17 | +1.13 L | 10 of 14 | +4.21 L / 1.38 | +0.49 L | 9 of 14 |
| 0.1 % | +2.32 L / 1.07 | +0.01 L | 9 of 14 | +3.00 L / 1.26 | +0.10 L | 8 of 14 |
| 0.2 % | -0.91 L / 0.97 | -1.11 L | 3 of 14 | +1.80 L / 1.15 | **-0.30 L** | 8 of 14 |
| 0.3 % | -4.14 L / 0.89 | -2.24 L | 2 of 14 | +0.59 L / 1.05 | -0.70 L | 8 of 14 |
| 0.5 % | -10.59 L / 0.74 | -4.48 L | 2 of 14 | -1.82 L / 0.87 | -1.49 L | 6 of 14 |

- **CROSS80_S's whole profit, and more, sits in the 8 % of trades that opened at the day's high**; every other trade, taken
  together, loses. An entry 0.2 % below the open turns the 14 years negative.
- CROSS90_S keeps a thin profit outside those days, but its FINAL years are negative as soon as the entry is 0.2 % worse than
  the open. The profit depends on getting the exact opening price.

## Checks made after the result (not gates; no new rule, the tested rules' own trades)

- **The largest trades are real.** Read back from the exchange's own files: SUZLON 28 Feb 2013 (u 0.79 -> 0.88, open 24.50,
  close 16.00: the best trade), RPOWER 7 Feb 2019 (u 0.84 -> 0.93, 13.10 -> 10.00), JISLJALEQS 20 Jun 2019 (u 0.74 -> 0.89,
  18.35 -> 23.95: the worst trade, -Rs 30,830 = 31 % of the trade) and ZEEL 10 Aug 2023 (u 0.89 -> 0.92, 245.05 -> 282.35). No
  stop: one trade can lose a third of its size. Without the 20 best trades: CROSS80_S +2.44 L, CROSS90_S +2.08 L.
- **Not the ban-day trades, but the same effect.** By construction no event falls on a ban day (1 of the 3,240 CROSS80_S
  trades and none of the 1,208 CROSS90_S trades is a BANIN_S trade). Daily-net correlation with BANIN_S: 0.23 / 0.18.
  CROSS80_S and CROSS90_S share 225 trades (correlation 0.33).
- **Risk.** Largest fall of the running total at Rs 1 lakh a trade: CROSS80_S Rs 1.70 L (June 2019 - May 2021), CROSS90_S
  Rs 0.79 L (June - September 2020). The 10-a-day limit never bound the crossings (at most 8 / 5 on one day).
- **Data.** 3,454 of the 3,456 files exist; none for 22 Mar 2014 and 1 Oct 2015. Two more are unusable and were skipped by the
  frozen reader as written: 30 Jun 2025 (the archive's zip is damaged) and 2 Jul 2025 (its zip lists the previous day's file
  first). So eight sessions have no event (24-25 Mar 2014, 5-6 Oct 2015, 1-4 Jul 2025). Of 612,039 file rows 1,846 found no
  price row: TATAMTRDVR (1,755; its share class is not in the price panel) and 91 rows the file itself marks "not available in
  NSE F&O". 10,214 rows carry the ban mark, in line with batch 21's 10,097 share-days on the ban list.
- The reader's u was checked on every file before the run, without prices: always between -0.06 and 0.951.

## Decision

- **Nothing to add.** The one tradeable part of this information is the ban day itself, which `ban_short` already paper-trades;
  the earlier stages (80 %, 90 %) are the same bet, weaker, and gone after realistic costs or a slightly worse entry.
- Do not retest the crossings with other levels, stops or filters on this history, and do not test more open-interest
  "build-up" rules on daily data. If `ban_short`'s paper record shows that a short a few seconds after 09:15 keeps the tested
  edge, the 90 % crossing is the first thing to look at again - as a new, pre-registered study, not a re-run of this one.
- Data found on 27 Dec and still unused: the margin-trading report (it is revised two sessions later, so a rule could trade it
  only from the third session) and the short-selling report (a handful of rows a day).

Trial count for the next regular batch: **N = 351,027**.

## Reproduce

    cd algotrader_v4
    python -m pytest test_regular_batch23.py                                                    # 14 tests on made-up prices and files
    python -m stratlab.regular_batch23 <dir of bhavcopy zips> <dir of combineoi zips yyyy-mm-dd.zip> --out report.json
