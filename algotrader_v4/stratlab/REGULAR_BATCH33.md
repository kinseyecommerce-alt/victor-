# Regular batch 33: the week after the monthly expiry, on unseen years

31 Dec 2026. Follow-up of batch 32, which showed all its shares rising in that week. Research only: nothing here trades.
Study `stratlab/regular_batch33.py`, frozen and pushed (commit 8c0e8d1) before any price of 2005-2011 was read; run once; nothing tuned.

## Answer

Not passed, but close, and in the right direction. N after this batch: 351,166 + 1 = **351,167**.

Buy at the opening of the monthly expiry day, sell at the opening a week later; the 50 most traded shares stand in for NIFTY.

| 2005-2011 (unseen) | |
|---|---|
| Trades | 83, of which 64 up |
| Average move | +1.13 % |
| After costs (0.16 %) | +0.97 % |
| After costs and NIFTY's average week (0.22 %) | **+0.75 %**, t **1.62** (needed: 2.0) |
| 2005 to mid 2008 / mid 2008 to 2011 | +0.66 % / +0.84 % |
| Worst trade | -12.2 % |

Both halves are positive as asked; the t value misses the bar, so the verdict is "does not pass".

## Described only: 2013-2026, the years that gave the idea

| | Trades | Up | Average move | After costs and an ordinary week | t | Worst |
|---|---|---|---|---|---|---|
| all | 167 | 115 | +1.03 % | +0.70 % | 3.40 | -5.9 % |
| to Oct 2022 | 117 | 77 | +0.94 % | +0.61 % | 2.34 | -5.9 % |
| since Oct 2022 | 50 | 38 | +1.25 % | +0.92 % | 2.80 | -5.8 % |
| since Sep 2025 (Tuesday expiries) | 15 | 11 | +1.06 % | +0.73 % | 1.13 | -3.3 % |

12 of the 14 years are positive after costs and an ordinary week (not 2018 and 2019).

## How to read it

- The sizes agree: +0.75 % on unseen years, +0.70 % on the years that gave the idea. That speaks for a real effect.
- It is one trade a month with a full market risk and no stop: a fall of 6 to 12 % in the week is in the record.
- It is the turn of the month under another name. An earlier turn-of-the-month long on stock futures failed its final years (README).
- Twelve trades a year cannot prove or disprove it soon. Whether to watch it on paper is the owner's decision.

## Known limits

Opening prices of shares, not of the NIFTY future; the basket is a stand-in; no opening auction before October 2010.

## Checked later on the real NIFTY future (1 Jan 2027)

Same rule, no new trial: the next month's NIFTY future from the exchange's daily F&O files, opening to opening, futures costs and 5 bps
slippage a side. Done while building the paper agent `fut_expiry_week`; these are the years that gave the idea.

| | Trades | Up (after costs) | Average after costs | t | Worst |
|---|---|---|---|---|---|
| 2012-2026 | 176 | 100 | +0.36 % | 2.35 | -6.05 % |
| 2012-2016 | 57 | 31 | +0.24 % | 0.88 | -3.84 % |
| 2017-2021 | 60 | 33 | +0.44 % | 1.54 | -6.05 % |
| 2022-2026 | 59 | 36 | +0.40 % | 1.65 | -5.39 % |
| since Sep 2025 | 15 | 8 | -0.06 % | -0.10 | -5.39 % |

**The future earned less than half of what the basket showed (+0.87 %)**, and an ordinary week's rise (about 0.2 %) is not yet taken off.
At Rs 17 lakh a lot: about Rs 74,000 a year, deepest fall Rs 3.0 lakh. The basket of 50 heavily traded shares flattered the rule.

## Do not re-test

Other entry days, holding times, baskets, filters or stops for this trade on 2005-2026.

## Reproduce

    cd algotrader_v4
    python -m stratlab.regular_batch33 run <files 2005-2011> <pairs.txt> <bhavcopy zips> <dir with ann/ bm/ ca/ oi/> <eves.txt>

Tests: `test_pipeline.py`, "regular batch 33: ..." (one, on made-up prices).
