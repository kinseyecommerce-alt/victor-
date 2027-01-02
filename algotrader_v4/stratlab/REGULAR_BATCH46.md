# Regular batch 46: buying a cheap index option in the morning

Owner's request 1 Jan 2027, after a video of a NIFTY call bought at Rs 39 and sold at Rs 60 the same morning. Rules, fills and judging
were fixed in `regular_batch46.py` and committed (6084285) before any result; run once. 1,246 NIFTY sessions (May 2021 - Jul 2026),
682 SENSEX sessions (Aug 2023 - Jul 2026). Rs 1 lakh of premium a trade, N = 351,346 + 8 = 351,354.

**All 8 rules lose, on both indices. No agent.**

| Rule | trades | won | net | PF | without slippage |
|---|---|---|---|---|---|
| NIFTY R_T range break, +50 % / -30 % | 1,144 | 34 % | -25.4 L | 0.82 | -11.8 L |
| NIFTY R_H range break, held to 15:15 | 1,144 | 31 % | -43.0 L | 0.83 | -29.5 L |
| NIFTY C_T first 15 minutes' direction, +50 % / -30 % | 817 | 33 % | -22.9 L | 0.78 | -13.1 L |
| NIFTY C_H held to 15:15 | 817 | 32 % | -49.1 L | 0.74 | -39.5 L |
| SENSEX R_T | 632 | 30 % | -39.5 L | 0.70 | -27.3 L |
| SENSEX R_H | 632 | 31 % | -34.7 L | 0.85 | -22.5 L |
| SENSEX C_T | 455 | 31 % | -22.0 L | 0.77 | -13.2 L |
| SENSEX C_H | 455 | 29 % | -32.6 L | 0.81 | -23.9 L |

All fail the screen, so the FINAL period was not judged. NIFTY R_T was positive in 2021 and 2022 (+2.4 L, +2.8 L) and lost in
each year since.

## After the run (description, not a rule)
- NIFTY R_T: an average win of Rs 29,600 against an average loss of Rs 18,700 needs about 39 % winners; it has 34 %. 719 of 1,144
  trades hit the stop, 362 the target.
- Calls and puts both lose, and so do expiry day, 1 - 3 days and 4 or more days before it, on both indices.
- The rule on the day of the video (1 Jan 2027, minute prices): R_T buys the same call at 09:48 and sells it at +50 %: a win. The
  video shows one of the one in three.
- Do not retest: no other opening windows, premiums, targets, stops, sides or days to expiry for a morning purchase.
