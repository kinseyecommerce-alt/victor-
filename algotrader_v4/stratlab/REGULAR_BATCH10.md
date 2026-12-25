# Regular batch 10: the whole-day stock study - results

`stratlab/regular_batch10.py` (`regular_batch10/v1`, rules frozen and committed before the run). Run ONCE on the production
server on 25 Dec 2026, on the stored 1-minute bars: 225 symbols, 2,707 sessions, 1 Jan 2016 - 24 Dec 2026, FINAL from
6 Sep 2023. Rs 5 lakh a trade, 5 bps a side, equity MIS costs. N = 350,832. The numbers are copied from the "[batch10]" log lines.

**Verdict: ADD none, gap_close changes none.** DSR is 0.0 for every rule: nothing here is proven.

References: R_GAP (gap_close: 3-8 %, out 15:15) 6,411 trades, net +213.9 L, PF 1.605, FINAL +41.4 L, PF 1.429, worst trade
-Rs 1.92 L; R_AUC FINAL +31.0 L, PF 1.523; R_HALF FINAL +18.5 L, PF 1.157.

## A. Gap fade

| rule | trades | net (Rs L) | PF | worst trade (Rs) | FINAL net (Rs L) | FINAL PF | FINAL entered late (Rs L) | result |
|---|---|---|---|---|---|---|---|---|
| G38_1000 | 6,411 | 160.4 | 1.662 | -80,182 | 34.9 | 1.489 | 23.0 | passes, own trades |
| G38_1100 | 6,411 | 230.9 | 1.855 | -167,536 | 35.6 | 1.439 | 23.8 | passes, own trades |
| G38_1230 | 6,411 | 186.4 | 1.613 | -201,626 | 35.0 | 1.393 | 23.1 | passes, own trades |
| G38_1400 | 6,411 | 203.4 | 1.636 | -143,734 | 35.9 | 1.391 | 24.0 | passes, own trades |
| G38_SL2 | 6,411 | 203.8 | 1.731 | -59,887 | 33.0 | 1.393 | 21.0 | passes, own trades |
| G38_SL3 | 6,411 | 202.9 | 1.646 | -59,887 | 36.7 | 1.399 | 24.7 | passes, own trades |
| G38_DN | 2,836 | 105.2 | 1.666 | -144,123 | 23.4 | 1.559 | 17.0 | passes, own trades |
| G815 | 526 | 18.6 | 1.270 | -258,304 | - | - | - | fails the screen |
| G815_SL3 | 526 | 21.3 | 1.528 | -42,397 | 8.1 | 1.986 | 3.8 | fails: -0.5 L without its 5 best days |

- "Passes, own trades" = the same entries as gap_close, so never a new agent. None has both a higher FINAL net and a higher
  FINAL PF than gap_close, so none is "better". The two stops keep 80 % (SL2) and 89 % (SL3) of its FINAL net with a FINAL PF
  just below its 1.429, so by the frozen rule neither is "safer". What they do cut is the worst trade: about -1.9 L to -0.6 L.
- **Late entry holds.** Entered at the midpoint of the first minute, each 3-8 % rule keeps 60-73 % of its FINAL net. The study
  did not compute a late figure for gap_close's own exit; G38_1400 and G38_SL3, the closest rules, keep 67 %.
- The 8-15 % band (125 FINAL trades) lives on a few days: not a reason to widen gap_close.

## B / C. Midday and last hour (every rule fails)

| rule | trades | net (Rs L) | PF | before costs, per trade (Rs) |
|---|---|---|---|---|
| MIDF_1400 | 20,903 | -170.8 | 0.713 | -593 |
| MIDF_1515 | 20,903 | -251.6 | 0.705 | -979 |
| MIDG_1515 (momentum from 12:00) | 20,903 | -51.0 | 0.932 | -20 |
| MIDI_1515 | 20,283 | -219.5 | 0.733 | -858 |
| MIDV_1515 | 14,262 | -421.2 | 0.511 | -2,729 |
| LHF | 24,342 | -259.7 | 0.610 | -843 |
| LHG (momentum from 14:15) | 24,342 | -92.7 | 0.839 | -157 |
| LHI | 23,938 | -229.1 | 0.644 | -733 |
| LHV | 19,997 | -450.8 | 0.458 | -2,030 |

Both directions lose even before brokerage and taxes (the gross still includes the 5 bps a side): a large move by noon or
14:15 is neither faded nor followed at a profit.

## Limits

- The worst single trades of MIDV_1515 (-Rs 51 L) and LHV (-Rs 131 L) are many times the Rs 5 L traded, which no real
  session gives: most likely wrong bars in the store (not checked). Both rules lose heavily without that trade too (-370 L and
  -320 L), so the verdict does not depend on it.
- Today's NIFTY 200 members (survivorship); earlier studies had already looked at 09:15 gap fades over the same years.
