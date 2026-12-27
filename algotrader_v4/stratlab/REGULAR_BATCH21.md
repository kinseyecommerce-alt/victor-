# Regular batch 21: trades around the F&O ban list (27 Dec 2026)

Owner's request: "Find few more ways of trading this is very low margin current system". `stratlab/regular_batch21.py` was
committed and pushed (ac8d9ea) before any result was computed. Research only; nothing trades.

The trigger is new: no earlier study and no builder block traded the exchange's "securities in ban period" list (builder/v21
listed it as not testable). A share goes on the list when its F&O open interest passes 95 % of the market-wide limit and comes off
at 80 % or less; while it is on the list nobody may add F&O positions in it. The list for a session is published the evening
before, so every rule knows it before the open.

Data: NSE's daily price files and NSE's ban file of every session (3,687 files). 17 Jan 2013 - 14 Dec 2026, 3,429 sessions, FINAL
from 12 Oct 2022. 1,919 entries to the list, 1,922 exits, 10,097 share-days on it. Rs 1 lakh a trade, entry at the open, at most 10
positions a rule, slippage 0.10 % a side, N = 350,996 + 13 = 351,009. Net of the held buys = excess over the equal-weight list of
ranks 1-200; day rules and the futures short: raw. Gross a trade is after slippage, before costs.

| Rule | Trades | Net | Raw net | PF | Gross a trade | DISC trades | DISC h1 / h2 / PF | Screen | FINAL trades / net / PF |
|---|---:|---:|---:|---:|---:|---:|---|---|---|
| BANIN_L first ban day, buy, out at the close | 1,919 | -20.72 L | -20.72 L | 0.42 | -1.00 % | 1,271 | -7.56 L / -6.87 L / 0.45 | fails | not looked at |
| **BANIN_S** first ban day, short, out at the close | 1,919 | +9.94 L | +9.94 L | 1.52 | +0.60 % | 1,271 | +4.21 L / +3.07 L / 1.51 | passes | 648 / +2.66 L / 1.56 |
| BANIN_FADE first ban day, against the 5-session move | 1,912 | -0.73 L | -0.73 L | 0.97 | +0.04 % | 1,264 | -2.26 L / +2.04 L / 0.99 | fails | not looked at |
| BANIN_MOM first ban day, with the 5-session move | 1,912 | -10.01 L | -10.01 L | 0.67 | -0.44 % | 1,264 | -1.06 L / -5.82 L / 0.69 | fails | not looked at |
| BANON_L every ban day, buy | 9,754 | -54.12 L | -54.12 L | 0.61 | -0.47 % | 6,239 | -21.09 L / -17.87 L / 0.60 | fails | not looked at |
| BANON_S every ban day, short | 9,754 | -0.83 L | -0.83 L | 0.99 | +0.07 % | 6,239 | +4.11 L / -0.32 L / 1.05 | fails | not looked at |
| BANOUT_L first day off the list, buy | 1,916 | +0.22 L | +0.22 L | 1.01 | +0.09 % | 1,269 | +2.43 L / -0.31 L / 1.11 | fails | not looked at |
| BANOUT_S first day off the list, short | 1,916 | -11.03 L | -11.03 L | 0.67 | -0.49 % | 1,269 | -5.77 L / -3.52 L / 0.64 | fails | not looked at |
| BANIN_5 first ban day, buy, hold 5 | 1,784 | -11.33 L | -8.09 L | 0.77 | -0.22 % | 1,185 | -5.00 L / -3.47 L / 0.78 | fails | not looked at |
| BANIN_OUT first ban day, buy, hold to the end of the ban | 1,809 | -11.13 L | -11.33 L | 0.77 | -0.39 % | 1,217 | -6.25 L / -4.38 L / 0.71 | fails | not looked at |
| BANOUT_5 off the list, buy, hold 5 | 1,608 | -8.70 L | -0.04 L | 0.81 | +0.23 % | 1,075 | -0.67 L / -5.45 L / 0.82 | fails | not looked at |
| BANOUT_20 off the list, buy, hold 20 | 956 | -8.11 L | +6.58 L | 0.83 | +0.93 % | 646 | -1.51 L / -8.26 L / 0.75 | fails | not looked at |
| BANOUT_5_S off the list, short the future, hold 5 | 1,608 | -13.13 L | -13.13 L | 0.76 | -0.71 % | 1,075 | -5.83 L / -2.52 L / 0.79 | fails | not looked at |

## The one rule that meets the frozen add rule: BANIN_S

On the first session a share is on the ban list: short it at the open, buy it back at the close (MIS, no stop).

- 1,919 trades, +Rs 9.94 L at Rs 1 lakh a trade = **Rs 518 a trade (0.52 %)**, PF 1.52, 61 % winners, about 138 trades a year.
- DISCOVERY +7.28 L, both halves positive. FINAL (one look): 648 trades, +2.66 L, PF 1.56; with doubled slippage +1.38 L;
  without its 3 best trades +2.30 L. Whole period with doubled slippage +6.13 L.
- 9 of 14 calendar years positive: 2013 +0.80 L, 2014 +1.26, 2015 -0.06, 2016 +0.93, 2017 +1.65, 2018 -0.35, 2019 -0.22,
  2020 +0.80, 2021 +2.10, 2022 +0.40, 2023 +1.09, 2024 +1.73, **2025 -0.05, 2026 -0.14**.
- DSR 0.00 at N = 351,009 (0.04 at this study's 13 rules alone): **NOT PROVEN**, as every regular rule.
- The share falls on its first ban day: 0.80 % on average from the open to the close before any cost (BANIN_L is the mirror).
  Over the whole ban and after it nothing is left: every held rule and every "all ban days" rule fails.

## Checks made after the result (not gates)

- **The largest trades are real.** RCOM 17 May 2018 (open 10.40, close 16.40: the worst trade, -Rs 58,034 = 58 % of the trade),
  RELINFRA 20 Jun 2019, CHAMBLFERT 20 Jun 2024 and JETAIRWAYS 18 Jun 2019 (the best, +Rs 34,000) were read from NSE's own file.
  No stop: one trade can lose more than half its size. With every trade capped at +-10 % the net is +10.61 L; without the 20 best
  trades +6.63 L.
- **It is not the gap bet.** Correlation of the daily net with GF3_8 (`gap_close`) -0.01, the mid-size gap fade +0.03, the
  small-company gap fade -0.01; 11 of the 1,919 trades are a `gap_close` trade of the same share and day. 1,375 trades open within
  1 % of the previous close and earn Rs 502 a trade. After an opening gap DOWN of 1 % or more (223 trades) the short loses
  (-1.61 L); after a gap up of 1 % or more (321 trades) it earns +4.64 L.
- **Liquid shares.** Positive in every traded-value band; the shares trading Rs 500 crore a day or more: 579 trades, +3.14 L,
  FINAL 273 trades +1.19 L. A larger trade than Rs 1 lakh is realistic.
- **Fresh and repeated entries** both earn (not on the list in the 10 sessions before: 1,020 trades, Rs 597 a trade).
- **Risk.** Largest fall of the running total Rs 1.87 L (May 2018 - March 2020) at Rs 1 lakh a trade, about 2.6 average years of
  profit; worst month -Rs 80,828; 106 of 163 months positive.
- **A stop was looked at, not tested** (four more result series, counted below): leaving at 3 / 5 / 8 / 10 % above the open
  (filled at the stop) gives +12.67 / +12.02 / +11.26 / +11.09 L against +9.94 L, with a worst trade of -3 to -10 %. It was chosen
  after seeing the losers, so it is only an idea for paper trading, not a result.
- **The ban itself changed.** SEBI's circular of 29 May 2025 measures open interest by delta ("future equivalent") and was
  reported in force for the ban from December 2025; its aim is fewer bans. Entries to the list: 289 in 2024, 91 in 2025, 41 in
  2026, and the two newest years are flat to slightly negative. The 14-year result may not describe the new regime.
- **Data.** Two sessions have no usable list inside the study window besides 6 May 2025 (no file): the archive's files for
  19 Feb and 25 Aug 2014 are copies of another day's list and are skipped (fixed in the reader before any result). Every list
  symbol was matched to a price row.

## Does the profit need the opening price? (checked later on 27 Dec; no rule changed)

Asked after regular batch 22 showed that a gap rule's whole profit sat in trades entered at the best price of the day
(`REGULAR_BATCH22.md`). All 1,919 trades, on the study's own price panel:

| | Trades | Net | A trade | FINAL trades / net |
|---|---:|---:|---:|---|
| the open was the day's high (within 0.1 %) | 218 | +7.53 L | Rs 3,455 | 78 / +2.08 L |
| the day traded more than 0.1 % above the open | 1,701 | +2.41 L | Rs 142 | 570 / +0.58 L |
| ... more than 0.5 % above the open | 1,383 | -4.64 L | -Rs 336 | 432 / -1.82 L |
| ... more than 1 % above the open | 1,021 | -10.94 L | -Rs 1,072 | 287 / -3.48 L |

| Every entry worse than the open by | Net | PF | FINAL net | Years positive |
|---|---:|---:|---:|---|
| 0 (as tested) | +9.94 L | 1.52 | +2.66 L | 9 of 14 |
| 0.1 % | +8.03 L | 1.41 | +2.02 L | 9 of 14 |
| 0.2 % | +6.12 L | 1.30 | +1.37 L | 9 of 14 |
| 0.3 % | +4.20 L | 1.20 | +0.73 L | 9 of 14 |
| 0.5 % | +0.38 L | 1.02 | **-0.56 L** | 7 of 14 |
| 1.0 % | -9.18 L | 0.68 | -3.78 L | 3 of 14 |

- **Three quarters of the profit (76 %) comes from the 11 % of trades that opened at the day's high**: a short entered seconds
  later gets a lower price there. The other 1,701 trades earn Rs 142 a trade.
- The whole edge is about 0.5 % of the trade. It is gone when the real entry is half a per cent below the opening price, and the
  FINAL years are negative from there. On the median day the share traded 1.1 % above its open at some point (a quarter of the
  days: less than 0.44 %), so a short is not always hurried; the paper agent still sells at the bid seconds after 09:15.
- It does not sit in thin shares: 1,342 trades were in shares trading Rs 100 crore or more that day (+6.71 L, FINAL 526 trades
  +2.23 L); 2 trades under Rs 10 crore.
- The correlation line above used batch 16's "small-company gap fade" series as it was run then; that series belongs to an
  accidental filter (`REGULAR_BATCH16.md`, erratum). The other two correlations stand.

**The agent picks what the study picked.** `agents/candidate_banshort.py` (built 27 Dec) was run over the same files, all 3,429
sessions, matching list names to price rows by name and using printed prices as it does live: 1,919 picks, the study's 1,919
trades share for share and day for day (none only in the agent, none only in the study; at most 9 on one day). 429 of them have
an adjusted opening price more than 1 % away from the printed one; no price in either series is above the trade size, so the
adjustment changes the share count, never a pick.

## Decision

- BANIN_S is a candidate for a PAPER agent (owner's decision, not built): the data layer already downloads these files
  (`raw_part/ban`), an agent needs the day's list before 09:15 (the exchange publishes it the evening before); the entry is
  `split_short`'s (09:15, at the bid, only shares allowed for intraday shorting), the exit 15:15.
- Nothing else: do not buy shares in ban, do not hold them, do not trade the day a share leaves the list.
- Do not retest BANIN_S with gap filters or other stops on this history; paper trading is the next evidence.
- 27 Dec 2026, later: the owner asked for the agent ("Yes build both agents and merge and deploy"). Built as `ban_short`
  (`agents/candidate_banshort.py`), PAPER only, switched off by default (`VALIDATED_BAN_SHORT_ENABLED`); it sells at the bid
  and records how far that was from the open (`fill_vs_open_bps`), which is the measurement the table above asks for.

Trial count for the next regular batch: **N = 351,013** = 351,009 + 4 (the four stop levels above were looked at, not judged).

## Reproduce

    cd algotrader_v4
    python -m pytest test_regular_batch21.py                                               # 13 tests on made-up prices
    python -m stratlab.regular_batch21 <dir of bhavcopy zips> <dir of ban files yyyy-mm-dd.csv> --out report.json
