# Regular batch 32: two stock-futures ideas

31 Dec 2026. Asked for by the owner ("And find future strategies also"). Research only: nothing here trades.
Study `stratlab/regular_batch32.py`, frozen and pushed (commit 908c4f5) before any result; run once; nothing tuned.

## Answer

Neither idea passes. N after this batch: 351,161 + 5 = **351,166**.

| Rule (Rs 1 lakh a trade, 2013-2026) | Trades | Net | Profit factor | Discovery half 1 | half 2 |
|---|---|---|---|---|---|
| ROLL_UP_5 high rollover after a rise: buy, 5 sessions | 1,630 | -333,240 | 0.89 | -322,768 | +112,905 |
| ROLL_UP_20 | 1,630 | -718,698 | 0.88 | -433,126 | -46,766 |
| ROLL_DN_5_S high rollover after a fall: sell, 5 sessions | 1,625 | -2,234,918 | 0.49 | -908,838 | -595,383 |
| ROLL_DN_20_S | 1,625 | -2,670,655 | 0.67 | -1,001,942 | -620,947 |

Buys are judged by their excess over holding the equal-weight list, shorts by their own money.

**Buy the share, sell its future (CASH_CARRY):** 42 trades in the last three years earned Rs 4.41 lakh on Rs 1 crore, **1.47 % a year**; a
bank deposit pays about 7 %. On a usual day the best pair of all shares was worth 4.7 % a year after costs. The large differences are one
or two days before the expiry and only on paper: two closing prices are not two orders.

## What was seen, and is no rule

High rollover says nothing about the direction: after the monthly expiry the shares rose about as much after a fall as after a rise. All
of them rose: +1.19 % from the opening of the expiry day to the opening five sessions later before October 2022 (115 expiries, 77 up),
+1.39 % since (48 expiries, 36 up). It is the known rise around the turn of the month. A turn-of-the-month rule on stock futures
was tested before and failed its final years (README). Seen after the run, so it can only be judged on years not used here: batch 33.

## Known limits

The share's price stands in for the future's in the ROLL rules. CASH_CARRY saw about 85 % of the days and 97 larger companies; dividends
are left out.

## Do not re-test

The rollover share with another ranking, month count, size or holding time; its reverse on this history; share against own future with
another yield limit.

## Reproduce

    cd algotrader_v4
    python -m stratlab.regular_batch32 run <bhavcopy zips> <dir with ann/ bm/ ca/ oi/> <eves.txt> <eve files> <daily futures files> --out report.json

Tests: `test_pipeline.py`, "regular batch 32: ..." (two, on made-up prices).
