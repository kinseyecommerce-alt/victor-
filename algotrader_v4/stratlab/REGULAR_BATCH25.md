# Regular batch 25: big one-day moves with and without company news, order wins (29 Dec 2026)

Daily search (owner, 25 Dec: "Continually find new like this"). `stratlab/regular_batch25.py` was committed and pushed (76d79c4;
one sentence of its description corrected in 58c774b, code unchanged) before any result was computed. Research only; nothing
trades.

The information is new: no earlier study and no builder block read the exchange's announcement feed. Studies on other markets
say that a big one-day move drifts on when the company published news and turns back when it did not (Chan 2003, Savor 2012), and
that jumps the exchange asks a company about turn back when the company has nothing to say (Drienko and Sault 2011, 2013). Batch
16 tested big one-day moves here without knowing which had news: about zero before costs.

Data: NSE's daily price files (batch 21's panel), the exchange's 1,520,225 company announcements of 2012-2026, its 169,107
board-meeting notices, 32,162 corporate actions and 350 F&O lists (every second Wednesday). 14 Jan 2013 - 28 Dec 2026, 3,455
sessions, FINAL from 21 Oct 2022. An announcement is sorted by its kind, at the time it was published: 193,522 results, 152,803
news, 780,037 paperwork, 377,171 unclear, 16,692 letters of the exchange; 9,558 are order wins (read from the kind or the text;
about 90 read by hand, practically all right). On 99 % of the results days of 2024-26 the feed has a results filing.

Shares: the 500 with the largest traded value at that time. A big move = 7 % or more above or below the list's middle share that
day: 27,867 of them - without news 15,370 up and 3,300 down, with news 1,111 up and 355 down, on results 2,322 up and 1,681
down, unclear 3,728. Also 413 letters of the exchange after a fall and 3,432 order wins. Rs 1 lakh a trade, entry at the next
open, at most 10 positions a day rule and 20 a held rule, slippage 0.15 % a side for buys and 0.10 % for shorts (F&O shares only),
N = 351,099 + 14 = 351,113. Net of a held buy = excess over the equal-weight list; day rules and shorts: raw. Gross a trade is
after slippage, before costs.

| Rule | Trades | Net | Raw net | PF | Gross a trade | DISC trades | DISC h1 / h2 / PF | Screen |
|---|---:|---:|---:|---:|---:|---:|---|---|
| NEWS_UP_DAY up on news: buy, out at the close | 1,105 | -10.10 L | -10.10 L | 0.58 | -0.84 % | 812 | -4.28 L / -4.47 L / 0.54 | fails |
| NEWS_UP_5 up on news: buy, hold 5 | 1,062 | -16.77 L | -13.43 L | 0.61 | -1.03 % | 779 | -5.57 L / -10.75 L / 0.54 | fails |
| NEWS_UP_20 up on news: buy, hold 20 | 1,012 | -28.05 L | -12.67 L | 0.59 | -1.02 % | 746 | -8.37 L / -17.53 L / 0.53 | fails |
| NEWS_DN_DAY_S down on news: short, out at the close | 152 | -0.81 L | -0.81 L | 0.80 | -0.45 % | 120 | -0.32 L / -0.33 L / 0.82 | fails |
| NEWS_DN_5_S down on news: short the future, hold 5 | 144 | +0.23 L | +0.23 L | 1.04 | +0.27 % | 112 | -0.61 L / +1.21 L / 1.12 | fails |
| NONE_DN_DAY down without news: buy, out at the close | 2,819 | -18.86 L | -18.86 L | 0.76 | -0.59 % | 2,297 | -11.69 L / -8.14 L / 0.71 | fails |
| NONE_DN_5 down without news: buy, hold 5 | 2,445 | -26.41 L | -17.91 L | 0.76 | -0.50 % | 1,951 | -12.20 L / -11.57 L / 0.75 | fails |
| NONE_DN_20 down without news: buy, hold 20 | 1,834 | -36.02 L | -11.55 L | 0.73 | -0.39 % | 1,393 | -16.52 L / -11.28 L / 0.74 | fails |
| NONE_UP_DAY up without news: short, out at the close | 1,788 | +1.44 L | +1.44 L | 1.05 | +0.16 % | 1,581 | +1.08 L / +0.85 L / 1.08 | fails |
| NONE_UP_5_S up without news: short the future, hold 5 | 1,599 | -9.85 L | -9.85 L | 0.83 | -0.52 % | 1,398 | -6.40 L / -1.81 L / 0.84 | fails |
| QUERY_DN_5 the exchange asked after a fall: buy, hold 5 | 283 | -3.90 L | -4.60 L | 0.66 | -1.40 % | 196 | -0.60 L / -2.39 L / 0.67 | fails |
| ORDER_DAY order win: buy, out at the close | 3,413 | -27.81 L | -27.81 L | 0.42 | -0.74 % | 1,478 | -6.31 L / -7.27 L / 0.36 | fails |
| ORDER_5 order win: buy, hold 5 | 2,803 | -28.67 L | -20.98 L | 0.59 | -0.52 % | 1,278 | -8.15 L / -9.69 L / 0.48 | fails |
| ORDER_20 order win: buy, hold 20 | 1,826 | -18.83 L | +2.36 L | 0.77 | +0.37 % | 994 | -7.88 L / -9.67 L / 0.64 | fails |

**No rule passes the first screen, so FINAL was not looked at for any of them.** DSR is 0 everywhere.

## What the numbers say

Average move over the list after a big day, before any cost (part of the frozen study, no rule). Night = close to the next open;
the other columns start at that open.

| The big move | Events | Night | Next day | 5 sessions | 20 sessions | FINAL only: 5 / 20 sessions |
|---|---:|---:|---:|---:|---:|---|
| up, with news | 1,097 | +1.02 % | -0.36 % | -1.06 % | -2.15 % | +0.39 % / -0.19 % |
| up, without news | 15,314 | +0.52 % | -0.27 % | -0.73 % | -1.52 % | -0.59 % / -0.79 % |
| down, with news | 351 | -0.82 % | +0.24 % | -0.45 % | -3.61 % | +1.64 % / +0.31 % |
| down, without news | 3,286 | -0.64 % | +0.42 % | -0.06 % | -0.27 % | +0.24 % / -0.70 % |
| up, on results | 2,318 | +0.47 % | +0.04 % | -0.04 % | +1.07 % | +0.44 % / +1.58 % |
| down, on results | 1,681 | -0.41 % | -0.59 % | -1.45 % | -2.06 % | -1.13 % / -1.42 % |

- **The split known from other markets is not there in India.** A rise with news falls back like a rise without news (after five
  sessions even more), and after a fall the two groups do not differ in a way that lasts into FINAL.
- **What still follows the big move comes in the first night** (0.4 to 1.0 %), and the next opening price already holds it. A rule
  that acts on the evening's news can only buy or sell at that open.
- **Falls without news cannot be bought safely.** 2,762 of the 2,819 same-day trades made +0.28 % on average before slippage and
  nothing after it. The other 57 were locked at their lower limit and could not be sold that day: -15.9 L of the -18.9 L.
- **A letter of the exchange after a fall is a warning, not a chance:** another -1.1 % in five sessions before slippage. On the
  Australian exchange such shares came back.
- **Order wins are paid at the open.** From the open to the close the share gives back 0.44 % on average before slippage, and it
  did so in every one of the 14 years. The opposite trade is no idea either: 0.30 % slippage and 0.08 % costs leave nothing of it.
- **Only results drift on, in both directions and in both periods.** The rises are what `pead_h60` already trades. The falls were
  tested as a 20-session short in futures (event study, `README.md`: PF 0.94 and, on other years, 1.02: failed); before costs
  and in all 500 shares they look better, but most of those shares have no future to sell.
- The best of the 14, NONE_UP_DAY, wins in 7 of 14 years.

## Checks made after the result

- The files are those of the earlier batches: batch 16's CR_DAY and SU_DAY, run on them up to 14 Dec 2026, give 3,493 and 6,348
  trades (published 3,492 and 6,345), -8.4 L and -3.7 L (-8.6 L and -3.4 L), and the same 513 new listings. The rest of the
  difference is the set of days: this one has all 19 weekend sessions since 2012, the earlier one had few of them.
- The largest losses were compared with the exchange's printed prices, and they are real. RUSHIL closed at 171.80 on 26 Feb 2013,
  was bought at 137.45 the next morning, then had one price a day at its lower limit and could be sold at 41.00 on 1 Apr. FRETAIL
  closed at 212.60 on 12 Mar 2020, was bought at 170.10 and could be sold at 60.70 on 9 Apr.
- Trades that could not be closed any more (suspended, or locked at the lower limit for 21 sessions or up to the end of the data;
  booked at half the last price): 10, 8 and 5 in the three NONE_DN rules (raw -5.0, -4.8 and -3.0 L), 2 in NEWS_UP_20, 1 each in
  NONE_UP_5_S and QUERY_DN_5. Without them every one of these rules still loses.
- 51 deliberate faults were put into the study file before the run; its 28 tests noticed all of them.
- **A fault in older studies was found on the way:** a held share that was moved to the trade-for-trade series was sold at half
  its price. Errata in `REGULAR_BATCH15.md`, `REGULAR_BATCH16.md` and `REGULAR_BATCH17.md`; no verdict changes. This study
  sells such a share at its real price there.

## Decision

- **Nothing to add.** Do not retest these rules with other sizes of the move, holding times or kinds of news on this history, nor
  their opposites.
- The feed stays useful: for every listed company it says, by the minute, what was known before the opening. It was never used for
  the strategies that earn the money here. `auc_fade`, `gap_close` and `gap_half` trade against the opening gap; do gaps with
  company news in the night run on, and do only the others turn back? That is the next batch.

Trial count for the next regular batch: **N = 351,113**.

## Reproduce

    cd algotrader_v4
    python -m pytest test_regular_batch25.py                                       # 28 tests on made-up prices and announcements
    python -m stratlab.regular_batch25 <dir of bhavcopy zips> <dir with ann/ bm/ ca/ oi/> --out report.json
