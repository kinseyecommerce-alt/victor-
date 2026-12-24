# Regular batch 8: gap-fade follow-up (24 Dec 2026)

Owner's request: "Yes" to "more variants of what is already working". `stratlab/regular_batch8.py` pre-registered 12
follow-up rules of regular batch 5's opening-auction gap family and was committed (ef6efd0) before any result was
computed. Research only; nothing trades.

Data, fills and costs are batch 5's: 97 NIFTY-100 stocks + NIFTY 50, Yahoo daily bars (not committed), 3,410 sessions
28 Jan 2013 - 14 Dec 2026, entry at the official open (the 09:15 auction print), Rs 1 lakh a trade, 5 bps a side,
full costs, at most 10 trades a day. Judge: DISCOVERY 70 % (both halves > 0, PF >= 1.15, >= 150 trades), FINAL
net > 0 and PF >= 1.10, half the calendar years positive. DSR 0 for every rule at N = 350,793 (nothing is proven).
Reference: GF3_8 (the `gap_close` agent's rule), 3,303 trades, +Rs 20.0 L, PF 1.55, FINAL +Rs 3.99 L / 1.43.

## Results (whole period, after costs)

| Rule | Trades | Net | PF | DISC h1 / h2 | FINAL net / PF | Years + | Corr. with GF3_8 | Frozen verdict |
|---|---|---|---|---|---|---|---|---|
| GF2_3 fade 2-3 % to the close | 5,399 | +16.27 L | 1.31 | 8.10 / 7.13 L | +1.03 L / 1.08 | 13/14 | 0.48 | fails FINAL (PF < 1.10) |
| GF8_15 fade 8-15 % | 246 | +1.89 L | 1.31 | 0.14 / 1.09 L | +0.66 L / 1.57 | 8/14 | 0.37 | ADD |
| GF3_8_DN gap-downs only (long) | 1,478 | +11.85 L | 1.74 | 3.12 / 5.82 L | +2.91 L / 1.78 | 14/14 | 0.78 | passes, same bet |
| GF3_8_UP gap-ups only (short) | 1,847 | +8.48 L | 1.41 | 2.86 / 4.42 L | +1.21 L / 1.22 | 12/14 | 0.61 | ADD |
| GF3_8_SL2 with a 2 % stop | 3,303 | +17.66 L | 1.58 | 5.77 / 8.82 L | +3.07 L / 1.36 | 14/14 | 0.80 | passes, same bet |
| GF3_8_SL3 with a 3 % stop | 3,303 | +17.63 L | 1.52 | 6.31 / 8.47 L | +2.84 L / 1.31 | 12/14 | 0.88 | passes, same bet |
| GF3_8_HALF half-gap target | 3,303 | +9.80 L | 1.33 | 2.78 / 5.02 L | +2.00 L / 1.25 | 13/14 | 0.84 | passes, same bet |
| GF3_8_TOP3 3 largest a day | 2,524 | +16.38 L | 1.61 | 5.91 / 8.09 L | +2.38 L / 1.31 | 13/14 | 0.87 | passes, same bet |
| GF3_8_QUIET quiet NIFTY open | 1,080 | +5.27 L | 1.45 | 2.94 / 1.67 L | +0.66 L / 1.16 | 10/14 | 0.37 | ADD |
| GF3_8_WITH market-wide gap | 1,651 | +11.60 L | 1.61 | 1.93 / 7.02 L | +2.66 L / 1.86 | 14/14 | 0.89 | passes, same bet |
| GFI3_8 idiosyncratic 3-8 % | 2,461 | +18.47 L | 1.70 | 6.79 / 8.59 L | +3.08 L / 1.40 | 14/14 | 0.78 | passes, same bet |
| GFD3_8_ON gap-downs held to the next open | 1,477 | +10.21 L | 1.49 | 2.95 / 4.22 L | +3.05 L / 1.56 | 13/14 | 0.68 | ADD |

No variant is "a better gap_close" (none has both a higher FINAL PF and a higher FINAL net than GF3_8).

## Reading (made AFTER the result; not part of the judge)

The frozen rule calls four variants ADD. Three of them are not new trades, and the fourth is small:

- **GF3_8_UP and GF3_8_QUIET are subsets of GF3_8.** `gap_close` already takes every one of their trades. Their
  correlation is under 0.70 only because they leave trades out. The frozen same-bet rule should have excluded strict
  subsets from ADD; an agent for them would only double the size on trades already held. Not built.
- **GFD3_8_ON is GF3_8_DN plus one night.** Same entries as the gap-down half of `gap_close`; holding to the next
  open adds Rs 0.66 L before costs (13.73 L vs 13.07 L gross) and costs more in delivery charges, so it earns LESS
  after costs (+10.21 L vs +11.85 L, PF 1.49 vs 1.74). Closing the same day is better. Not built.
- **GF8_15 is the only band `gap_close` does not trade.** It passes, but on 246 trades in 14 years (57 in FINAL), with
  a first discovery half of +Rs 0.14 L and 8 of 14 years positive. Too thin for its own agent; widening `gap_close`'s
  upper limit from 8 % to 15 % would add about 18 trades a year.
- The 2-3 % band held to the close fails FINAL (PF 1.08): the edge needs a gap of at least 3 %.
- Gap-downs (buying) are the stronger half: PF 1.74 / FINAL 1.78 against 1.41 / 1.22 for gap-ups.
- A 2 % stop gives up about 12 % of the profit (17.66 L vs 20.01 L) and cuts the worst single trade from -Rs 38 k to
  -Rs 2.2 k. The stop is assumed hit whenever the day's range reaches it, which is the worst case for the rule.
- A half-gap target halves the profit: the fade usually runs further than half.

## Decision

Nothing is built. Open for the owner: (a) widen `gap_close` to 3-15 % gaps; (b) add a 2 % stop to `gap_close`
(less profit, far smaller worst loss). Both are changes to an existing agent, not new strategies.

Known limits: the FINAL window was already looked at for this family (batch 5, the opening-minutes study, the
builder); survivorship; the official close is not the 15:15 exit; exit times inside the day were not tested here (the
1-minute stock bars are on the production server only). Global N is now 350,793.

    cd algotrader_v4
    python -m stratlab.regular_batch8 <yahoo json dir> --out b8.json
