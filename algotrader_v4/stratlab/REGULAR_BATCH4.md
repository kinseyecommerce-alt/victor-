# Regular strategies, batch 4: expiry-day option selling (`stratlab/regular_batch4.py`, 21 Dec 2026)

Owner's request (21 Dec 2026): "Find More strategies and test". The five earlier studies found one consistent effect:
selling NIFTY options on the expiry day. Batch 4 fills that effect's untested corners:
- 0.5 % strangles;
- far-OTM Rs 10 / 20 premium strangles;
- fixed 1 % iron flies;
- straddles at 10:30 / 11:30 / 12:00 / 14:00;
- a 14:30 re-entry;
- VIX-level and quiet-gap filters;
- two variants on the session before expiry.

**Pre-registered** in `a07d1c1` (pushed 13:54 IST) before any result was computed. Look-ahead tests:
`tests_regular_batch4.py` (5 / 5). Nothing was changed after the results.

**Result in one line.** 3 of the 32 variants meet every add rule, all on NIFTY:
- STR1030_SL30-exp;
- STR1200_SL40-exp;
- PREM10_SL100-exp.

None is proven: DSR <= 0.02 at N = 210,124.

## 1. Set-up

The set-up is that of `regular_options2` (`REGULAR_OPTIONS.md` section 4):
- **Data:** real 1-minute index and front-expiry option bars. NIFTY has 1,250 sessions with 259 expiry days; BANKNIFTY
  has 1,130 sessions with 61 monthly expiries.
- **Fills and sizing:** bar open +- max(Rs 0.05, 1 %), full NSE costs, Rs 5 L margin for selling, Rs 1 L of maximum
  loss for defined risk.
- **Judge:** the lab protocol (screen + one FINAL look).
- **Add rule:**
  - half the years positive;
  - daily-net correlation < 0.70 with EACH of the 8 option agents: opt_straddle_exp / _cost / _re / _late / _comb,
    opt_jade_exp, opt_icwide_exp and opt_st30_sell (recomputed here).

## 2. NIFTY (259 expiry days)

| variant | net | PF | disc h1 / h2 | FINAL (75 days) | max corr with an agent | result |
|---|---:|---:|---|---|---:|---|
| **STR1030_SL30-exp** (10:30 ATM straddle, 30 % leg stops, out 15:15) | **+Rs 1.72 L** | 1.76 | +1.02 L / +0.34 L | +Rs 36.4 k, PF 1.55 | 0.23 | **ADD** |
| **STR1200_SL40-exp** (12:00 ATM straddle, 40 % stops, out 15:20) | **+Rs 1.02 L** | 1.51 | +54.3 k / +12.1 k | +Rs 35.3 k, PF 1.64 | 0.25 | **ADD** |
| **PREM10_SL100-exp** (09:20 sell the ~Rs 10 OTM CE + PE, 100 % leg stops) | **+Rs 57.0 k** | 1.87 | +29.6 k / +4.2 k | +Rs 23.2 k, PF 2.52 | 0.50 | **ADD** (small money) |
| STR_RE1430-exp (09:20 straddle, 14:30 re-entry) | +Rs 1.69 L | 1.55 | +82.2 k / +32.2 k | +55.1 k, 1.61 | **0.99** | same bet as opt_straddle_exp |
| STRG05_SL50-exp (0.5 % strangle, 50 % stops) | +Rs 67.1 k | 1.69 | +34.3 k / +4.0 k | +28.8 k, 1.84 | **0.715** | same bet (just over 0.70) |
| STRG05_COMB30-exp (0.5 % strangle, combined 30 % stop) | +Rs 81.4 k | 1.47 | +21.4 k / +13.1 k | +46.9 k, 1.89 | **0.711** | same bet as opt_straddle_comb |
| STR1130_SL30-exp | +Rs 65.9 k | 1.27 | +49.6 k / +20.2 k | -3.9 k, 0.95 | 0.10 | FINAL fails |
| STR1400_SL40-exp | +Rs 16.9 k | 1.10 | +25.9 k / +3.9 k | -12.8 k, 0.79 | 0.25 | FINAL fails |
| STRG05_SL50-t1 (day before expiry) | +Rs 31.2 k | 1.21 | +41.4 k / +2.3 k | -12.6 k, 0.81 | ~0 | FINAL fails |
| STR_VIXHI-exp / STR_VIXLO-exp | +1.31 L / +24 k | 1.90 / 1.14 | | | 0.81 / 0.58 | 115 / 144 days (< 150) |
| STR_QGAP-exp | +Rs 62.2 k | 1.36 | | | 0.65 | 147 days (< 150) |
| PREM10-exp (no stop) / PREM10-t1 | +18.7 k / +13.8 k | 1.07 / 1.14 | second half < 0 | | | screen fails |
| IFLY1-exp / IFLY1_SL50-exp (1 % iron fly) | -4.31 L / +1.42 L | 0.92 / 1.03 | | | | lose / screen fails |

**Robustness of the three adds** (net by calendar year, Rs thousand):

| variant | 2021 | 2022 | 2023 | 2024 | 2025 | 2026 | 5 best trades / net | worst day | win rate |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| STR1030_SL30-exp | +45.3 | +41.9 | +56.8 | -10.1 | +30.0 | +8.3 | 18 % | -Rs 6.9 k | 63 % |
| STR1200_SL40-exp | +20.5 | +28.7 | +2.4 | +21.0 | +21.0 | +8.2 | 31 % | -Rs 4.4 k | 63 % |
| PREM10_SL100-exp | +7.4 | +21.1 | +3.1 | +1.8 | +15.5 | +8.2 | 20 % | -Rs 2.9 k | 46 % |

- Each is positive in 5 or 6 of the 6 years, not concentrated in a few days, and has small worst days.
- The three are almost uncorrelated with each other: daily-net correlation 0.11 / 0.06 / -0.01.
- PREM10_SL100 earns little: about Rs 220 an expiry day on Rs 5 L margin.

## 3. BANKNIFTY (61 monthly expiry days: nothing can reach the screen's 150 days)

The best rows were STR1030_SL30-exp (+Rs 75.9 k, PF 2.28, both halves +Rs 36.7 k / +36.8 k) and STR1200_SL40-exp
(+Rs 53.5 k, PF 1.74). These are the same two rules that pass on NIFTY: consistent, but far too few days to judge.
STR_RE1430, the VIX / gap filters and PREM10-t1 lose.

## 4. Conclusion

- The mid-morning ATM straddle sold at 10:30 or 12:00 on the NIFTY expiry day adds a new, nearly uncorrelated
  expiry-day bet. The agents already trade the 09:20, 12:30 and 14:30 entries.
- NOT PROVEN (DSR about 0 at N = 210,124). All three qualify as PAPER candidates under the pre-registered rule only.
- Building any of them into an agent is the owner's decision:
  - STR1030 / STR1200 = the existing straddle agent with another entry minute and stop;
  - PREM10 needs a premium-based strike pick.
- The every-day effect is still absent: the 1 % iron fly without a stop loses, and the filters only shrink the
  sample.

Reproduce (the data stays in the scratchpad and is never committed):

    cd algotrader_v4
    python -m stratlab.regular_batch4 <option data dir> <vix yahoo json> --sym NIFTY --out rb4_NIFTY.json
