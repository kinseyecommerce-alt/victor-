# Regular batch 50: six rules that trade every day

Owner, 1 Jan 2027: real daily strategies. Rules fixed in `regular_batch50.py` and committed (89cdcc8) before any result; run once. NIFTY index
and real 1-minute option prices, 24 May 2021 - 2 Jul 2026. N = 351,367 + 6 = 351,373. **Next batch number: 51.**

**None passes; all six fail the first screen and lose after costs.** (Rs lakh; "raw" = real costs taken, no assumed slippage)

| Rule | trades | net | profit factor | won | raw | years up |
|---|---|---|---|---|---|---|
| ON_STR sell the straddle 15:20, buy back 09:20 | 966 | -1.8 | 0.79 | 57 % | +1.4 (t 1.3) | 0 of 6 |
| ON_STG the same, 1 % strangle | 966 | -0.3 | 0.94 | 67 % | +0.9 (t 1.0) | 2 of 6 |
| ON_FLY the same, iron fly | 966 | -40.8 | 0.33 | 39 % | +3.2 (t 0.9) | 0 of 6 |
| ON_IDX NIFTY held only overnight | 1,231 | -6.4 | 0.76 | 48 % | -1.5 | 1 of 6 |
| LH_F last half hour with the first half hour | 1,228 | -12.1 | 0.26 | 27 % | -7.2 | 0 of 6 |
| LH_D last half hour with the day | 1,231 | -11.0 | 0.30 | 29 % | -6.1 | 0 of 6 |

- **Overnight option selling** is positive before slippage in all three forms, as the papers say, but small: Rs 91 - 330 a night on Rs 5 lakh of
  margin or Rs 1 lakh of risk, t 0.9 - 1.3. The verdict depends on the assumed 1 % a fill. It is not re-tested with a lower one; it belongs on
  the list for the one re-test on recorded real quotes (after 30 sessions, only when the owner asks).
- **NIFTY overnight** earns about 0.049 % a night before every cost; a round trip costs 0.061 % in charges alone, and 0.04 % was assumed as slippage.
- **The last half hour** hardly goes on: +0.003 % (LH_F) and +0.012 % (LH_D) a trade before every cost.
- General: a rule that trades every day pays costs about 250 times a year. At 0.10 % a future round trip that is about 25 % of the traded money.
- Limits: the index stands in for its future (no roll premium, which would make ON_IDX worse); no night from an expiry day to the next expiry.
- Do not retest: no other hours, strikes, wings, filters or directions of these six.
