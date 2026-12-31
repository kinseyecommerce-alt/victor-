# Regular batch 34: shares by borrowed retail buying (margin-trading report)

31 Dec 2026. Asked for by the owner ("Find more regular strategies for shares in Git hub"). Research only: nothing here trades.
Study `stratlab/regular_batch34.py`, frozen and pushed (commit dd2bbd8) before any result; no rule was changed afterwards.

## Answer

None of the seven rules passes. N after this batch: 351,167 + 7 = **351,174**.

| Rule (Rs 1 lakh a trade, Nov 2021 - Dec 2026) | Trades | Net | Profit factor | Discovery half 1 | half 2 | First run (see below) |
|---|---|---|---|---|---|---|
| INFLOW_UP_5 buy where borrowing grew most | 2,248 | -1,243,942 | 0.73 | -433,418 | -453,929 | -1,402,611 |
| INFLOW_UP_20_S sell the same (F&O) | 1,029 | -863,853 | 0.78 | -274,921 | -534,979 | -974,353 |
| INFLOW_DN_20 buy where borrowing shrank most | 1,057 | -561,856 | 0.86 | -162,658 | -248,508 | -497,283 |
| LEVEL_LOW_20 buy the least borrowed | 879 | -1,351,753 | 0.64 | -676,298 | -295,708 | -1,358,570 |
| LEVEL_HIGH_20_S sell the most borrowed (F&O) | 758 | -546,315 | 0.81 | -157,235 | -502,767 | -508,554 |
| FORCED_5 buy after a fall with forced selling | 58 | +15,784 | 1.09 | +49,074 | -54,214 | -24,702 |
| FORCED_20 | 55 | +155,935 | 1.64 | +37,106 | +70,517 | +109,326 |

Buys are judged by their excess over holding the equal-weight list of the 500 most traded shares.

FORCED_20 is the only one with a gain in both discovery halves, but it has 49 discovery trades in three and a half years where 150 are
needed: about one trade a month, too few to tell skill from luck. Its FINAL part was not judged.

## Two runs

In the first run 15 of the 260 archives were read as empty, because they begin with a folder. That broke the comparison with the month before
and made some falls in borrowing look too large. Only the reading was repaired (commit 74c914b), then the same rules ran again. No rule passes
in either run. Two reports (1 and 8 October 2025, with extra
empty columns) are still read as empty; they lie after the discovery part, so they cannot change the verdict.

## What the search of public repositories gave

Share strategies found there: momentum, quality, value and low-risk lists, delivery percentage, bulk and block deals, opening ranges, moving
averages, pairs. Nearly all were tested in this lab before. Quality and value need company accounts with their dates of publication, which are
not on hand. The short-selling report has only a handful of rows a day.

## Do not re-test

The level or change of financed amounts with another ranking, window, holding time or list; the reverse of these rules on this history.

## Reproduce

    cd algotrader_v4
    python -m stratlab.regular_batch34 run <bhavcopy zips> <dir with ann/ bm/ ca/ oi/> <report zips> --out report.json

Tests: `test_pipeline.py`, "regular batch 34: ..." (one, on made-up prices).
