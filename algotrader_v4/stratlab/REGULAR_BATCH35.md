# Regular batch 35: shares picked by the companies' yearly accounts

31 Dec 2026. Owner: "Find more in whole internet". Research only. Study `stratlab/regular_batch35.py`, frozen (719de55), its yardstick corrected
before the first run (`REGULAR_BATCH36.md`), run once. N of the study 351,181; the global count with batches 36 and 37 is **351,257**.

**None of the seven rules passes.** Data: 5,964 of 6,021 documents loaded (the exchange did not give the rest); of 6,133 filings asked for by the
study 5,685 were used, 386 failed the check of profit against earnings a share, 62 had no document. 312 to 417 companies a quarter.

| Rule | Trades | Plain net | Judged net | Average | PF | DISCOVERY halves / PF | FINAL (since 12 Jun 2024) / PF |
|---|---:|---:|---:|---:|---:|---|---|
| VALUE_HI | 674 | +27.1 L | +1.4 L | +0.21 % | 1.03 | +1.7 L / +3.9 L / 1.16 | -4.2 L / 0.68 |
| VALUE_LO_S | 680 | -28.1 L | +0.4 L | +0.07 % | 1.01 | +7.5 L / -5.5 L / 1.06 | screen failed |
| ROE_HI | 679 | +18.1 L | -8.2 L | -1.24 % | 0.82 | -0.5 L / -2.9 L / 0.90 | screen failed |
| MAGIC | 675 | +18.2 L | -7.8 L | -1.17 % | 0.84 | +0.5 L / -4.3 L / 0.90 | screen failed |
| GROWTH_HI | 594 | +34.4 L | +8.7 L | +1.47 % | 1.21 | +7.3 L / +3.7 L / 1.39 | -2.3 L / 0.83 |
| GROWTH_LO_S | 600 | -23.3 L | +2.6 L | +0.44 % | 1.08 | +3.6 L / -5.4 L / 0.93 | screen failed |
| CASH_HI | 439 | +20.7 L | +6.6 L | +1.50 % | 1.26 | +0.0 L / +8.5 L / 1.62 | screen failed |

Judged net: buys over really holding the 500 shares, shorts together with NIFTY bought for the same money.

## Reading

- **GROWTH_HI (the biggest rise of profit for the price) and VALUE_HI (cheap for the profit) beat the holding until 2023 and lost to it in 2024, 2025
  and 2026.** In FINAL they also lost plain money (-0.4 L and -2.4 L). They passed the first part and failed the one look at the unseen part.
- CASH_HI could not pass: its first signals are of July 2021, so it has no first half. It beat the holding from 2022 to 2024 and was level or
  slightly behind in 2025 and 2026: no better on the recent years than the other two.
- High return on capital (ROE_HI) and the "magic formula" (MAGIC) trailed the holding by about 1.2 % a trade.
- The buys made 18 to 34 L of plain money on about Rs 20 lakh at work: again mostly the market's rise.

Limits: eight years and one new set of accounts a year, so few independent decisions; the 20 shares of a quarter move together. Do not re-test:
these measures with another number of shares, holding time or quarter month.
