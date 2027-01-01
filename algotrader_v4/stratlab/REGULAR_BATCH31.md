# Regular batch 31: shares bought or sold after company filings

31 Dec 2026. Asked for by the owner ("Find more shares strategies it's very low only 7"). Research only: nothing here trades.
Study `stratlab/regular_batch31.py`, frozen and pushed (commit 2a3c292) before any result; run once; nothing tuned.

## Answer

None of the ten rules passes. All ten lose after costs over 2013-2026, and none passes the discovery screen, so the final part of
the rules was not judged. N after this batch: 351,151 + 10 = **351,161**.

| Rule (Rs 1 lakh a trade) | Trades | Net | Profit factor | Discovery half 1 | half 2 |
|---|---|---|---|---|---|
| BUYBACK_5 buy after a buyback filing | 129 | -269,988 | 0.23 | -128,697 | -114,339 |
| BUYBACK_20 | 128 | -404,010 | 0.41 | -147,627 | -205,469 |
| QIP_5 buy after a share sale to institutions | 170 | -299,589 | 0.45 | -138,957 | -172,320 |
| QIP_20 | 168 | -576,761 | 0.42 | -272,690 | -278,988 |
| PREF_5 buy after an issue to chosen investors | 93 | -133,720 | 0.48 | -81,962 | -37,661 |
| PREF_20 | 93 | -321,955 | 0.41 | -212,194 | -135,589 |
| EXIT_5_S sell after a CEO, MD, CFO or auditor leaves (F&O) | 228 | -89,828 | 0.82 | -43,786 | +4,793 |
| MEET_5 buy before an investor meeting | 1,298 | -364,177 | 0.86 | -137,668 | -158,263 |
| MEET_20 | 1,231 | -50,361 | 0.99 | +8,436 | +101,640 |
| RATEUP_20 buy after a rating upgrade | 227 | -62,757 | 0.93 | +48,579 | -42,789 |

Buys are judged by their excess over simply holding the equal-weight list of the 500 most traded shares.

## Why

The market has the news before the next opening. Average move against the list, before costs, all events:

| Filing | Events | Night before the entry | Next 5 sessions | Next 20 sessions |
|---|---|---|---|---|
| Buyback | 129 | +0.59 % | -1.51 % | -2.75 % |
| Share sale to institutions | 169 | +0.29 % | -1.21 % | -2.90 % |
| Issue to chosen investors | 95 | +0.46 % | -0.58 % | -2.41 % |
| CEO / MD / CFO / auditor leaves | 665 | -0.21 % | -0.63 % | -1.36 % |
| Investor meeting ahead | 1,297 | +0.03 % | +0.26 % | +0.51 % |
| Rating upgrade | 227 | +0.35 % | -0.06 % | +0.26 % |

The shares rise in the night and fall behind afterwards. This was seen after the run. It is a remark, not a rule: turning the buys into
shorts on the same history is not allowed, and since October 2022 the fall is gone (share sales +0.90 %, buybacks +0.05 % over 5 sessions).
The bad news of an exit goes on in small steps, but the F&O shares, the only ones that can be sold short overnight, do not show enough
of it to pay the costs.

## Known limits

Most rating filings do not say the direction, so upgrades are few; filings of the last years are often one line. Only the first filing of
a class in 60 days counts. With 93 to 170 trades the three deal rules are small samples; their losses are large and alike in both halves.

## Do not re-test

Buys after buyback, QIP, preferential or rating-upgrade filings, buys before investor meetings, shorts after an exit of a manager or auditor,
with another holding time, list or window; the reverse of these rules on this history.

## Reproduce

    cd algotrader_v4
    python -m stratlab.regular_batch31 run <bhavcopy zips> <dir with ann/ bm/ ca/ oi/> --out report.json

Tests: `test_pipeline.py`, "regular batch 31: ..." (two, on made-up prices).
