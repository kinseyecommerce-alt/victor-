# Regular batch 18: price-band locks, SME moves, long halts, trade-to-trade entry (25 Dec 2026)

Owner's request: "Continually find new like this". `stratlab/regular_batch18.py` was committed (e6807cb) before any result was
computed. Research only; nothing trades. NSE's own files, 17 Jan 2013 - 14 Dec 2026, FINAL from 12 Oct 2022 (not looked at: no rule
passed the screen), at most 10 positions a rule, slippage 0.20 % a side, N = 350,961. Net = excess over the equal-weight list of
ranks 201-500 (day rules: raw). Gross a trade is after slippage, before costs. **None of the eleven passes; all lose.**

| Rule | Trades | Net | Raw net | PF | Gross a trade | DISC trades | DISC h1 / h2 / PF | Screen |
|---|---:|---:|---:|---:|---:|---:|---|---|
| LU_DAY | 8,158 | -97.39 L | -97.39 L | 0.55 | -1.11 % | 4,723 | -15.88 L / -50.67 L / 0.50 | fails |
| LU_DAY_S | 8,788 | -83.14 L | -83.14 L | 0.68 | -0.86 % | 5,162 | -17.16 L / -32.61 L / 0.69 | fails |
| LU_5 | 4,569 | -49.10 L | -28.66 L | 0.77 | -0.39 % | 2,795 | -7.08 L / -22.66 L / 0.78 | fails |
| LU20_5 | 1,893 | -50.00 L | -42.51 L | 0.54 | -2.01 % | 1,190 | -7.26 L / -23.17 L / 0.55 | fails |
| LU2_5 | 2,245 | -43.09 L | -33.34 L | 0.67 | -1.25 % | 1,228 | -4.29 L / -23.39 L / 0.64 | fails |
| LD_DAY | 2,624 | -40.04 L | -40.04 L | 0.51 | -1.44 % | 1,399 | -3.92 L / -17.66 L / 0.52 | fails |
| LD_5 | 2,435 | -22.29 L | -15.75 L | 0.80 | -0.41 % | 1,285 | -0.16 L / -7.33 L / 0.87 | fails |
| MIG_20 | 39 | -1.15 L | -0.63 L | 0.65 | -1.37 % | 13 | +0.00 L / -0.17 L / 0.85 | fails |
| MIG_60 | 36 | -1.37 L | +0.81 L | 0.71 | +2.49 % | 13 | +0.00 L / +0.57 L / 1.33 | fails |
| RESUME_20 | 8 | -0.06 L | -0.20 L | 0.90 | -2.22 % | 3 | -0.09 L / +0.02 L / 0.60 | fails |
| BEIN_20 | 237 | -9.10 L | -8.52 L | 0.57 | -3.36 % | 79 | -1.35 L / -2.53 L / 0.52 | fails |

## Checks made after the result

- Buying and shorting after an upper lock both lose. This is not an error. A share locked again cannot be left: 2,122 of the 8,788
  shorts (24 %) were trapped in a new upper lock and lost 164.5 L; the other 6,666 made +81.3 L. Which ones will lock again is not
  known at the open, so the +81.3 L is not a rule.
- The day after an upper lock (11,981 cases, no trading rule applied) the share falls 0.7 - 1.1 % on average from the open to the
  close when it opens 1 % or more higher. That is the price of buying what everybody wants at the open.
- 169 companies moved from the SME platform after 60 or more sessions there; only 47 traded Rs 1 crore on the first main-board day,
  so the MIG rules (39 and 36 trades) and RESUME_20 (8) could never reach the 150 DISCOVERY trades. They lose anyway, but say little.
- Four LU_5 trades drawn at random were printed: each follows a 5, 10 or 20 % close at the day's high.

## Decision

No agent. Do not chase or short locked shares, and do not retest with other bands, holding times or limits.
