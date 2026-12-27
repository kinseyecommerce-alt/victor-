# Regular batch 22: batch 16's small-company gap rules with the price floor they were registered with (27 Dec 2026)

Owner's request: "Yes build both agents and merge and deploy" - one of the two agents was to be batch 16's small-company gap fade
(SG_3_8). The agent's parity test did not reproduce the study: the agent compared the share's real opening price with Rs 50, the
study had compared another number. `stratlab/regular_batch22.py` was committed and pushed (c7042c4) before any result of the
registered rules was computed. Research only; nothing trades.

## What was wrong in batch 16

`regular_batch16.main` wanted unadjusted opening prices for the registered "price >= Rs 50" floor and asked
`regular_momrot_pit.panel` for them with `BAND = 1e9`. That value does not switch the split adjustment off. It makes EVERY
overnight gap count as a split (`g > 1 / (1 - BAND)` holds for every price), so the number compared with Rs 50 was the company's
first opening price in the data times its cumulative open-to-close return: a median 48 % of the real price in 2013, 9 % in 2016,
0.4 % in 2026. The floor as run was an accidental filter, not a price floor.

Counted before `regular_batch22.py` was committed, without any trade result (gaps of 3-8 % on the list of ranks 201-400):

| | all | kept by the registered floor | kept by the floor as run | kept by both |
|---|---:|---:|---:|---:|
| 2013 | 2,214 | 1,258 | 936 | 822 |
| 2014 | 985 | 703 | 438 | 380 |
| 2015 | 1,240 | 956 | 396 | 394 |
| 2016 | 1,307 | 1,022 | 250 | 240 |
| 2017 | 726 | 540 | 79 | 75 |
| 2018 | 1,542 | 1,089 | 274 | 257 |
| 2019 | 1,156 | 758 | 157 | 154 |
| 2020 | 3,726 | 2,861 | 734 | 716 |
| 2021 | 984 | 798 | 99 | 99 |
| 2022 | 1,201 | 1,048 | 133 | 133 |
| 2023 | 479 | 404 | 57 | 57 |
| 2024 | 979 | 913 | 157 | 157 |
| 2025 | 848 | 801 | 205 | 205 |
| 2026 | 1,231 | 1,195 | 295 | 295 |
| **2013-2026** | **18,618** | **14,346** | **4,210** | **3,984** |

`REGULAR_BATCH16.md`'s three SG rows describe the rule in the fourth column. Nothing was known about the registered rule.
The other rows of batch 16 (CR, SU, IPO, WEIN_PIT) never use that number and stand.

## The registered rules, run once

Batch 16's section A word for word, computed by `regular_batch16.run` itself with the opening prices as the exchange printed
them (checked at run time against `regular_momrot_pit.panel` with the adjustment really off). 17 Jan 2013 - 14 Dec 2026, 3,429
sessions, FINAL from 12 Oct 2022. Rs 1 lakh a trade, open -> close, MIS, 0.15 % slippage a side, at most 10 a day, raw net.
N = 351,013 + 3 = 351,016.

| Rule | Trades | Net | PF | DISC trades | DISC h1 / h2 / PF | FINAL trades / net / PF | FINAL, slippage x2 | FINAL without 3 best | Years + | Frozen add rule |
|---|---:|---:|---:|---:|---|---|---:|---:|---|---|
| SG_3_8 fade a 3-8 % gap | 9,936 | +87.57 L | 1.82 | 7,795 | +50.92 L / +31.13 L / 2.07 | 2,141 / +5.52 L / 1.19 | **-0.83 L** | +4.81 L | 13 of 14 | **fails** |
| SG_3_8_DN only gap-downs (long) | 3,466 | +27.90 L | 1.72 | 2,596 | +15.50 L / +9.27 L / 1.91 | 870 / +3.13 L / 1.27 | +0.54 L | +2.51 L | 13 of 14 | met |
| SG_8_15_DN gap-downs of 8-15 % (long) | 448 | +13.04 L | 3.50 | 350 | +4.61 L / +5.90 L / 3.62 | 98 / +2.53 L / 3.10 | +2.23 L | +2.15 L | 14 of 14 | met |

- All three pass the DISCOVERY screen. DSR 0.00 at N = 351,016 for each: **NOT PROVEN**, as every regular rule.
- Daily-net correlation with the mid-size gap fade (MID_3_8): 0.49 / 0.48 / 0.39.
- **SG_3_8 fails**: its FINAL profit (+5.52 L, Rs 258 a trade) is a loss of Rs 0.83 L when slippage is doubled. By year (L):
  2013 +24.00, 2014 +5.75, 2015 +9.82, 2016 +7.89, 2017 +3.79, 2018 +6.43, 2019 +4.70, 2020 +12.57, 2021 +3.70, 2022 +3.67,
  2023 +0.91, 2024 +3.65, 2025 +0.81, **2026 -0.12**. The gain has shrunk to almost nothing.
- SG_3_8_DN: 2026 -0.56 L; FINAL with doubled slippage only +0.54 L.
- SG_8_15_DN: every year positive (2013 +2.05 L, 2020 +4.12 L, 2023 +0.44, 2024 +0.71, 2025 +0.85, 2026 +0.49), but 448 trades
  in 14 years and 98 in FINAL: 13 to 30 trades a year since 2021 (27 in 2026).

## Does the profit need the opening price? (checked after the result; no rule changed)

The study books the entry at the day's official opening price. For each trade the day's printed bar was read again (trades of
shares renamed since were not matched: 9,045 of 9,936, 3,179 of 3,466 and 405 of 448 trades were). "Best price" = the open was
the day's low for a long or the day's high for a short (within 0.1 %): the price never went further in the trade's favour, so
any later entry that day is a worse one.

| Rule | Trades that opened at the day's best price | Their net | All other trades | Their net |
|---|---:|---:|---:|---:|
| SG_3_8 | 2,951 (33 %) | +87.84 L | 6,094 | **-10.29 L** |
| SG_3_8 in FINAL | 419 | +13.41 L | 1,659 | **-7.97 L** |
| SG_3_8_DN | 1,124 (35 %) | +31.98 L | 2,055 | **-7.13 L** |
| SG_3_8_DN in FINAL | 185 | +6.20 L | 663 | **-3.31 L** |
| SG_8_15_DN | 168 (41 %) | +9.28 L | 237 | +2.99 L |
| SG_8_15_DN in FINAL | 29 | +1.84 L | 67 | +0.48 L |

- **All of SG_3_8's and SG_3_8_DN's profit sits in trades whose entry was the best price of the day.** Every other trade,
  taken together, loses. A paper agent that enters a few seconds after the open at the bid or the ask (as `split_short` does)
  would buy the losing two thirds at about the tested price and the winning third at a worse one.
- SG_8_15_DN keeps Rs 1,263 a trade outside those days (FINAL: 67 trades, Rs 715 a trade): thin, but not zero.
- Other figures of the registered rules: SG_3_8 worst days 24 Aug 2015 -Rs 91,449, 23 Mar 2020 -72,226, 12 Mar 2020 -63,465,
  largest fall of the running total Rs 1.54 L; 1,020 of its matched trades were in shares trading under Rs 1 crore that day
  (+18.91 L of the profit, 2 of them in FINAL). SG_8_15_DN worst day 12 Mar 2020 -Rs 53,534, largest fall Rs 0.54 L.
  (The result file's `worst_day` field is the worst single TRADE, -Rs 17,209 / -17,209 / -14,560: the shared row builder was
  written for one trade a day. The days above are sums over a day's trades.)

The same question was then put to the two rules behind agents that already enter at the open (their trades' own sizes; no
rule changed, nothing re-tested):

| Rule (agent) | Opened at the day's best price | Their net | All other trades | Entry 0.3 % worse: all / FINAL | Entry 0.5 % worse: all / FINAL |
|---|---:|---:|---:|---|---|
| BANIN_S (`ban_short`) | 218 of 1,919 | +7.53 L | +2.41 L | +4.20 L / +0.73 L | +0.38 L / **-0.56 L** |
| SP_D1_5 (`split_short`) | 317 of 2,153 matched | +9.71 L | +3.82 L | +7.11 L / +4.96 L | +2.63 L / +2.84 L |

Both paper agents sell at the bid after 09:15 and record how far that was from the open (`fill_vs_open_bps`), so their paper
results measure exactly this.

## Decision

- **No agent from SG_3_8** (it fails the frozen add rule) and none from SG_3_8_DN (met, but all of its profit needs the opening
  print, 2026 is negative and FINAL at doubled slippage is +0.54 L).
- SG_8_15_DN meets the add rule and can be built as a PAPER agent on the owner's request. Not recommended now: under 30 trades a
  year, three quarters of its profit in trades that opened at the day's low, circuits not modelled (a share that opens 8-15 %
  down is often near its lower limit).
- `REGULAR_BATCH16.md` carries an erratum; its reading "the small-company gap fade is a real extension of the gap family" is
  withdrawn. `regular_batch16.py` is frozen and unchanged.
- From now on every rule that enters at the day's opening price on daily bars is reported with (1) the share of trades and of
  profit where the open was the day's best price and (2) its result with the entry 0.3 % and 0.5 % worse than the open.
- Do not retest the SG rules with other floors, bands or filters on this history.

Trial count for the next regular batch: **N = 351,016**.

## Reproduce

    cd algotrader_v4
    python -m pytest test_regular_batch22.py                                               # 4 tests on made-up prices
    python -m stratlab.regular_batch22 <dir of bhavcopy zips> <regular_gap_pit report.json> --out report.json
