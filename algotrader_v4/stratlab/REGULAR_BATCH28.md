# Regular batch 28: does attn_on earn its money only in the nights after company news?

30 Dec 2026. Daily search (owner, 25 Dec 2026: "Continually find new like this"). Research only: nothing here trades.
Study `stratlab/regular_batch28.py`, frozen and pushed (commit 6dd4cbe) before any result; run once; nothing tuned.

## Answer

No. It is the other way round, and no version passed.

- The nights after **results** are the worst ones: +0.27 % before costs, a loss after delivery costs.
- The nights with **no news at all** carry the profit: +0.39 % before costs, 753 of the 1,483 trades.
- Leaving trades out by news made the result worse in every version (t about -2.1 in the discovery part). Nothing is taken.
- N after this batch: 351,135 + 3 = **351,138**.

## What was tested

attn_on's own rule (`stratlab/attention.py`, unchanged) on the 1-minute bars of its 97 shares, 3 Jan 2022 .. 13 Nov 2026:
1,489 signals, 1,487 after the 10-a-day limit, 4 sold on an ex-date left out = **1,483 trades** at Rs 1 lakh, 0.05 % slippage a
side, delivery costs (how the app books it). Each signal got a class from the exchange's announcement feed: what the company
had published between the previous close and 15:20 of the day.

| Class | Trades | Night before costs | Error | Net (delivery costs) | Net (futures costs) | Net without slippage |
|---|---|---|---|---|---|---|
| results | 369 | +0.268 % | 0.065 | -Rs 25,510 | +Rs 23,260 | +Rs 11,070 |
| news | 156 | +0.403 % | 0.112 | +Rs 10,194 | +Rs 30,906 | +Rs 25,642 |
| unclear | 205 | +0.399 % | 0.085 | +Rs 13,071 | +Rs 40,189 | +Rs 33,380 |
| none | 753 | +0.387 % | 0.051 | +Rs 36,604 | +Rs 136,039 | +Rs 111,083 |
| all | 1,483 | +0.361 % | 0.042 | +Rs 34,359 | +Rs 230,395 | +Rs 181,175 |

The differences between the classes are inside their errors, except that "results" is lower than the rest.

## The three versions (judged by regular_batch26.judge)

| Version | Left out | Gain from leaving out | Discovery halves | t | Own net | Passes |
|---|---|---|---|---|---|---|
| NO_SILENT (leaves out "none") | 753 | -Rs 36,604 | -22,372 / -51,659 | -2.09 | -Rs 2,245 | no |
| NEWS_ONLY (results + news) | 958 | -Rs 49,675 | -19,472 / -74,263 | -2.11 | -Rs 15,316 | no |
| RESULTS_ONLY | 1,114 | -Rs 59,869 | -14,351 / -93,182 | -2.17 | -Rs 25,510 | no |

None reached the screen, so the FINAL part was not looked at for any version.

## What the numbers say about attn_on itself (reported, not judged)

These are attn_on's own totals on years it was partly found on, so they prove nothing new; they are written down because the
app trades this rule.

- **At delivery costs the edge is thin:** +Rs 34,359 on 1,483 trades of Rs 1 lakh = 0.023 % a trade, profit factor 1.065.
  At futures costs the same trades make +Rs 230,395 (0.155 % a trade). The cost of the carrier decides the result.
- **The last 30 % of the sessions (9 Jun 2025 .. 12 Nov 2026) lost money:** 423 trades, night +0.173 % before costs,
  -Rs 69,304 at delivery costs and -Rs 13,752 at futures costs. In every class the night was smaller than before.
- **The result needs the opening price:** sold at the 09:16 open instead of the 09:15 opening price the same trades make
  -Rs 139,742. A real sell order gets the opening price only when it is sent before the opening session ends.

## What follows

- No change to attn_on from this batch, and no new agent.
- Do not re-test: other time windows for the news, other kinds of news, or the opposite versions (leaving out "results"
  only was not registered; testing it now would be choosing a rule after seeing the result).
- The futures carrier for attn_on (asked for by the owner on 29 Dec, parked) is where the money is: the table's futures
  column against its delivery column. It needs the real futures prices (basis, lot size), which this study does not have,
  and the weak last 18 months stay a warning either way.

## Reproduce

    cd algotrader_v4
    python -m stratlab.regular_batch28 check <bhavcopy zips> <dir with ann/ bm/ ca/> <dir with min/>
    python -m stratlab.regular_batch28 run   <the same three> --out report.json

Tests: `test_pipeline.py`, "regular batch 28: ..." (two, on made-up prices and filings).
