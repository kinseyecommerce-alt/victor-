# Regular batch 52: share ideas no earlier study had

Owner, 1 Jan 2027: more strategies in shares. Rules fixed in `regular_batch52.py` and committed (0818bbe) before any result; run once. NSE daily
files, signals from January 2013 (3-year losers from April 2015) to December 2026, FINAL from 21 Oct 2022. N = 351,378 + 6 = 351,384.
**Next batch number: 53.**

**None of the six passes; all fail the DISCOVERY screen.** "Excess" = against really holding the list from the same opening to the same opening;
"plain" = the trades' own money after costs. Rs 1 lakh a trade.

| Rule | trades | excess | a trade | profit factor | plain a trade | DISCOVERY halves |
|---|---|---|---|---|---|---|
| LOSER3Y 20 worst shares of 3 years, a quarter | 928 | -24.8 L | -2.68 % | 0.74 | +0.83 % | -14.3 / -5.1 L |
| ILLIQ 20 least liquid of the 500, a quarter | 1,083 | -11.8 L | -1.09 % | 0.90 | +2.93 % | -5.7 / -3.2 L |
| IND_MOM 3 strongest industries, 20 sessions | 2,697 | +2.4 L | +0.09 % | 1.03 | +1.05 % | +3.0 / +4.3 L (PF 1.105, 1.15 needed) |
| IND_LAG shares behind their industry's leaders, a week | 11,414 | -56.6 L | -0.50 % | 0.80 | -0.23 % | -25.3 / -17.9 L |
| PANIC_WEAK 20 largest fallers after a -3 % day, 10 sessions | 878 | +7.8 L | +0.89 % | 1.27 | +3.30 % | -1.5 / +2.2 L (PF 1.03) |
| PANIC_STRONG 20 smallest fallers, the same | 876 | -22.2 L | -2.57 % | 0.47 | -0.20 % | -4.8 / -5.6 L |

- **PANIC_WEAK is the only one worth a second look, and it is not a pass.** The first half of DISCOVERY loses. The printed years show that the
  excess comes from 2017 on (positive in every year with trades but 2025), so FINAL is no longer unseen for it.
  Counted as separate panics (41, entry days within 15 calendar days of the one before are one): excess +1.1 % a panic, t 1.8, 25 of 41 up; plain
  +4.0 %, t 2.8, 29 of 41 up, worst -24 % (the fall went on), best +22 %. Entries 0.5 % worse: excess +3.4 L; 1 % worse: -1.0 L.
  Most of the plain profit is the rebound of the 500 shares as a whole. (Corrected after batch 53: the NIFTY future hardly shares it, +0.55 %.)
- PANIC_WEAK runs as the PAPER agent `panic_buy` (owner's yes, 1 Jan 2027; switched off until they say so). On 95 past days (all 59 panics with
  enough history and 36 quiet days) the agent's own code picks the same shares as the study.
- IND_MOM was ahead to 2021 and behind in each year from 2022 to 2026.
- PANIC_STRONG: what held up on the panic day lagged the rebound. Its reverse (a short) was not registered and is not read out of it.
- Industry labels: 437 of 500 list shares in 2013, 262 in 2026 (newer companies have none); IND rules compared with labelled shares only.
- Do not retest: no other panic size, hold, number of shares or market filter; no other look-back, industry count or leader share.
