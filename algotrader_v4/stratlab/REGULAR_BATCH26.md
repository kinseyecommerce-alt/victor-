# Regular batch 26: opening gaps with and without company news in the night (29 Dec 2026)

Daily search (owner, 25 Dec: "Continually find new like this"). `stratlab/regular_batch26.py` was committed and pushed (c09a651)
before any result was computed. Research only; nothing trades.

`auc_fade`, `gap_half` and `gap_close` trade against every opening gap of a large share. Should they leave out the shares whose
company published its results or other news in the night? These gaps were never split by what the company had published; batch
5's GF_NOEXT used the previous day's price move as a stand-in.

Each gap is sorted by what was public at 09:00 (batch 25's feed of the exchange's announcements and board-meeting notices):
**results** (a results filing, or a board meeting called for results, since the previous session's midnight), **news** (another
filing of a news kind after the previous close), **none** (nothing but paperwork since the previous session's midnight),
**unclear** (all others). About 20 % of the gaps follow results (28-30 % in the results months, 1-3 % in March, June, September and
December), 8 % news, 55 % nothing.

Same trades, sizes and exits as in the app; a version only leaves trades out. `auc_fade` (Rs 50 lakh a share, 2 % trailing stop) and
`gap_half` (Rs 5 lakh): 1-minute bars, 3 Jan 2022 - 13 Nov 2026, 1,200 sessions, FINAL from 2 Jun 2025. `gap_close` (Rs 1 lakh): the 100
largest shares of the time, the exchange's daily files 14 Jan 2013 - 28 Dec 2026, 3,455 sessions, FINAL from 21 Oct 2022. Trades on an
ex-date are left out everywhere (99, 143 and 97). N = 351,113 + 10 = 351,123.

| Strategy | Version | Left out | Trades | Net | PF | Gain | DISC h1 / h2 of the gain | t |
|---|---|---:|---:|---:|---:|---:|---|---:|
| `auc_fade` | present rule | - | 2,527 | +322.6 L | 1.41 | | | |
| | NO_RESULTS | 500 | 2,027 | +353.0 L | 1.62 | +30.4 L | +11.8 / +2.7 L | +0.71 |
| | NO_NEWS | 713 | 1,814 | +297.8 L | 1.57 | -24.8 L | -8.0 / -23.2 L | -1.21 |
| | SILENT | 1,131 | 1,396 | +265.6 L | 1.71 | -57.0 L | -17.4 / -29.8 L | -1.34 |
| `gap_half` | present rule | - | 5,044 | +24.93 L | 1.15 | | | |
| | NO_RESULTS | 1,075 | 3,969 | +34.34 L | 1.30 | +9.42 L | +3.72 / -1.31 L | +0.82 |
| | NO_NEWS | 1,459 | 3,585 | +30.38 L | 1.29 | +5.46 L | +3.29 / -4.84 L | -0.48 |
| | SILENT | 2,276 | 2,768 | +29.95 L | 1.39 | +5.02 L | +4.56 / -7.14 L | -0.63 |
| `gap_close` | present rule | - | 4,359 | +24.66 L | 1.43 | | | |
| | NO_RESULTS | 881 | 3,478 | +24.50 L | 1.56 | -0.15 L | -0.65 / +0.29 L | -0.32 |
| | NO_NEWS | 1,217 | 3,142 | +22.85 L | 1.58 | -1.81 L | -0.87 / -1.07 L | -1.38 |
| | SILENT | 1,901 | 2,458 | +19.83 L | 1.68 | -4.83 L | -1.67 / -2.83 L | -2.16 |

NO_RESULTS leaves out the gaps after results, NO_NEWS those after results or news, SILENT trades only the gaps without any filing. To
pass, the gain had to be positive in both halves of DISCOVERY with t >= 2.5. The tenth trial, GO_NEWS (the 14-year "news" gaps traded
WITH the gap, open to close): 336 trades, -2.88 L, PF 0.57, a loss in 10 of 14 years.

**No version passes the first screen, so none was judged on FINAL.** DSR is 0 everywhere.

## What the numbers say

Average move in the strategy's favour from the open to its exit, in % of the price, before slippage and costs, with its error (all
trades of a day count as one group) and the number of trades. Part of the frozen study, no rule.

| Strategy | results | news | unclear | none |
|---|---:|---:|---:|---:|
| `auc_fade` (2 % trailing stop), 2022-26 | +0.01 ± 0.10 (500) | +0.65 ± 0.15 (213) | +0.29 ± 0.13 (418) | +0.52 ± 0.08 (1,396) |
| `auc_fade` with its old 09:20 exit, 2022-26 | +0.01 ± 0.08 (500) | +0.42 ± 0.12 (213) | +0.14 ± 0.10 (418) | +0.41 ± 0.07 (1,396) |
| `gap_half`, 2022-26 | -0.03 ± 0.07 (1,075) | +0.35 ± 0.09 (384) | +0.16 ± 0.07 (817) | +0.36 ± 0.05 (2,768) |
| `gap_close` on the app's shares, 2022-26 | -0.32 ± 0.20 (252) | +1.01 ± 0.38 (103) | +0.39 ± 0.35 (177) | +1.11 ± 0.19 (557) |
| `gap_close` on the 100 largest of the time, 2013-26 | +0.20 ± 0.15 (881) | +0.68 ± 0.27 (336) | +0.63 ± 0.23 (684) | +0.99 ± 0.15 (2,458) |
| the same rule on the next 100, 2013-26 | +0.29 ± 0.14 (1,013) | +0.78 ± 0.29 (254) | +0.79 ± 0.19 (482) | +1.20 ± 0.11 (3,147) |

- **A gap after company results hardly turns back.** After slippage and costs such a trade earns nothing in any of the six sets
  (-0.50 to +0.02 %), while the gaps without any filing turn back as the strategies expect. The difference between the two is 3.7 to
  5.2 times its error (the sets overlap: the four of 2022-26 hold largely the same days and shares).
- **Other company news makes no difference.** Those gaps turn back like the ones without news; the two never differ by more than 1.4
  times the error. Batch 25 found the same after big one-day moves: the split known from other markets is not there in India.
- **Leaving out the results gaps is still not proven to earn more**, because those trades do not lose, they earn nothing. What is saved
  is slippage and costs: +30.4 L for `auc_fade` in five years, 25.0 L of it the assumed slippage. 27.6 L of it come from two of the
  five years (2023 and 2026), t is +0.71, and in the 14 years of `gap_close` the 881 trades earned +0.15 L.
- Leaving out more than that (NO_NEWS, SILENT) costs money in `auc_fade` and `gap_close` and gains less in `gap_half`: it drops trades
  that work.
- Trading with the gap instead is no idea either: after news it loses (GO_NEWS), after results it was tested before
  (`ev_egap_intraday`, PF 0.81 and 0.84).

## Does the profit need the opening price?

Yes, as in batch 24, with or without the results gaps. Net in lakh, all years / FINAL years alone (described, not judged):

| Rule | At the open | One minute later | 0.3 % worse | 0.5 % worse | Open = the day's best price (within 0.1 %): share, net |
|---|---:|---:|---:|---:|---:|
| `auc_fade` present rule | +322.6 / +46.2 | +33.2 / -10.9 | -56.8 / -52.6 | -316.3 / -125.0 | 20 %, +599.9 |
| `auc_fade` NO_RESULTS | +353.0 / +62.0 | +80.5 / +2.7 | +46.0 / -17.0 | -169.6 / -78.1 | 22 %, +518.0 |
| `auc_fade` NO_NEWS | +297.8 / +52.6 | +41.5 / -1.2 | +21.6 / -20.8 | -167.1 / -71.1 | 22 %, +461.1 |
| `auc_fade` SILENT | +265.6 / +36.4 | +31.2 / +0.0 | +60.1 / -17.0 | -84.1 / -53.4 | 22 %, +356.6 |
| `gap_half` present rule | +24.93 / -7.82 | -8.62 / -9.07 | -50.67 / -26.37 | -101.11 / -38.76 | 21 %, +65.57 |
| `gap_half` NO_RESULTS | +34.34 / -0.81 | +1.59 / -4.59 | -25.14 / -14.59 | -64.83 / -23.80 | 22 %, +54.58 |
| `gap_half` NO_NEWS | +30.38 / -0.81 | +0.04 / -3.99 | -23.36 / -13.25 | -59.20 / -21.55 | 22 %, +50.47 |
| `gap_half` SILENT | +29.95 / -0.21 | +0.09 / -3.28 | -11.55 / -9.76 | -39.22 / -16.13 | 24 %, +41.08 |
| `gap_close` present rule | +24.66 / +3.77 | - | +11.64 / +0.11 | +2.97 / -2.34 | 20 %, +27.08 |
| `gap_close` NO_RESULTS | +24.50 / +3.97 | - | +14.12 / +1.17 | +7.19 / -0.69 | 21 %, +21.89 |
| `gap_close` NO_NEWS | +22.85 / +3.90 | - | +13.46 / +1.41 | +7.21 / -0.25 | 22 %, +20.03 |
| `gap_close` SILENT | +19.83 / +3.44 | - | +12.48 / +1.62 | +7.59 / +0.42 | 22 %, +15.53 |

With worse entries the versions lose less: they trade less and leave out weaker trades. None of them makes `auc_fade` or `gap_half`
earn money in the FINAL years at a price 0.3 % worse than the open. What a real order would get, the pre-opening recorder measures from
30 Dec on.

## Checks made after the result

- All 20,442 trades were sorted and added up a second time by separate code from the raw feed files: the same class for every trade, the
  same sums, t values and errors.
- The present rules give the published totals: `auc_fade` 2,626 trades +326.1 L (09:20 exit +188.2 L), `gap_half` 5,187 trades +24.6 L.
  `gap_close` on the daily files: 4,456 trades +24.41 L; `regular_gap_pit.py` published 4,510 and +23.68 L on days to 14 Dec 2026 with
  few of the 19 weekend sessions. Without any of these the rule gives 4,503 trades and +23.24 L to that day.
- 32 gaps were read next to their announcements before the run (no profit shown): the classes are right. The two largest wins and losses
  of each class in the daily part agree with the exchange's printed prices.
- 75 deliberate faults were put into the study file before the run; its 21 tests noticed all of them.

Limits: the shares of the 1-minute part are today's index members, and its FINAL years were seen by batch 24 (only the split by news is
new). "Unclear" also holds harmless filings, such as the link to a call's transcript. Before 2020-21 the feed has no separate time of
publication, so the exchange's own stamp counts.

## Decision

- **Nothing to add; the three agents stay as they are.** Do not retest this split with other time windows or kinds of news on this
  history.
- What is left is a question for the live trades: do the paper trades after company results earn nothing too? By the count of the past
  years, January and February 2027 bring about 25 of them in `auc_fade` and 50 in `gap_half`, and `gap_class` sorts them. That is a
  description of few trades; it decides and switches nothing.

Trial count for the next regular batch: **N = 351,123**.

## Reproduce

    cd algotrader_v4
    python -m pytest test_regular_batch26.py                                       # 21 tests on made-up prices and announcements
    python -m stratlab.regular_batch26 run <dir of bhavcopy zips> <dir with ann/ bm/ ca/> <batch 24's work dir> --out report.json
