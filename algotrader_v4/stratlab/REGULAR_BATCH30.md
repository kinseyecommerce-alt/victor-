# Regular batch 30: attn_on carried in the share's future instead of the share

31 Dec 2026. Asked for by the owner on 29 Dec 2026 ("Yes build attn_on with futures"). Research only: nothing here trades.
Study `stratlab/regular_batch30.py`, frozen and pushed (commit d4bd364) before any result; run once; nothing tuned.

## Answer

No. The future is cheaper to trade, but it gives a smaller night, and the two cancel out.

- 1,296 of attn_on's trades (Feb 2022 .. Nov 2026) at Rs 20 lakh in whole lots: **-Rs 1.51 lakh** as futures.
- Neither verdict was reached: not CHEAPER than the share (t -0.11 in the discovery part), not EARNING by itself, DSR 0.
- Batch 28's hint (+Rs 2.30 lakh at Rs 1 lakh a trade, futures costs) was futures COSTS on SHARE prices. No such trade exists.
- The futures switch for attn_on is not built. N after this batch: 351,150 + 1 = **351,151**.

## Why

| Average night | Share | Future |
|---|---|---|
| before costs | +0.285 % | +0.152 % |
| after costs and 0.05 % slippage a side | -0.041 % | -0.007 % |

In the evening the future stands about 0.31 % (median) above the share, at the next opening only 0.13 %. The share's opening auction
price is high against the market around it, and the future does not follow it. It fits batch 28, where selling the share one minute
later (09:16) already turned the profit into a loss: a good part of attn_on's profit is the share's opening auction price itself.

## The verdicts (net rupees, Rs 20 lakh a trade)

| | Discovery 1 | Discovery 2 | FINAL (from 9 Jun 2025) | With 0.10 % slippage on the future |
|---|---|---|---|---|
| Future minus share | -131,784 | +100,780 | +749,106 | -1,404,960 |
| Future by itself | -531,008 | +746,600 | -367,068 | -2,274,538 |

Slippage on the future decides everything: 0.02 % a side +0.053 % a trade, 0.05 % -0.007 %, 0.10 % -0.107 %, 0.15 % -0.207 %.

| Year | Trades | As futures | The same quantity as shares |
|---|---|---|---|
| 2022 | 206 | -337,841 | -288,991 |
| 2023 | 329 | -8,682 | +107,561 |
| 2024 | 256 | +404,708 | +289,483 |
| 2025 | 260 | -62,319 | -235,767 |
| 2026 | 245 | -147,343 | -741,864 |

## What it says about attn_on itself (reported, not judged)

- The same trades as SHARES, as the app books them, made -Rs 11.16 lakh from June 2025 on (402 trades, -0.167 % each).
- 175 signals were in shares that had no future at the time. As shares they made +Rs 19.33 lakh: over the whole period, all of the
  profit. This was seen after the run; it is a remark, not a rule, and must not be turned into one on this history.

## Skipped signals

no_contract 175, ban 8, adjusted 4, ex_date 4. Every ban list and every futures file needed was on hand.

## Checks

- The 1-minute share prices are adjusted for later splits, bonuses and dividends (322 trades, up to 20 times); found before the
  freeze and handled by the factor under SCALE in the study.
- A second calculation, written separately on an older list of the same signals (1,292 trades), gives the same averages:
  +0.160 % as futures, +0.292 % as shares.

## Known limits

The 15:21 price of the future is estimated from the day's closing basis (the daily files have no 15:21 price). The first futures
trade of a day can be a single small lot. Since 3 Aug 2026 the shares close by auction, so the two closes cover different minutes
(78 trades, reported apart: -0.049 % a trade).

## Do not re-test

attn_on in futures with another contract, exit minute, basis limit or slippage; attn_on only in shares without futures.

## Reproduce

    cd algotrader_v4
    python -m stratlab.regular_batch30 run <dir with min/> <bhavcopy zips> <futures files> <ban files> <dir with ca/> --out report.json

Tests: `test_pipeline.py`, "regular batch 30: ..." (two, on made-up prices).
