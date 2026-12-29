# Regular batch 16: new listings, one-day shocks, small-company gaps (25 Dec 2026)

Owner's request: "Find more regular strategies". `stratlab/regular_batch16.py` was committed (58714a0) before any result was
computed. Research only; nothing trades, nothing is proven (DSR far below 0.95 at N = 350,936). Fair monthly lists from NSE's own
files, 17 Jan 2013 - 14 Dec 2026, FINAL from 12 Oct 2022.

> **ERRATUM (27 Dec 2026).** The three SG rows below are NOT results of the rules this study registered. Their "price >= Rs 50"
> floor was computed on a wrong number (the price after an adjustment that was meant to be switched off and was switched on for
> every overnight gap; `REGULAR_BATCH22.md`): of 18,618 gaps of 3-8 % the floor as run kept 4,210, the registered floor keeps
> 14,346. The registered rules were run once in regular batch 22: **SG_3_8 fails the add rule** (9,936 trades; FINAL +5.52 L,
> -0.83 L at doubled slippage; 2026 negative), SG_3_8_DN and SG_8_15_DN meet it, and all of SG_3_8's profit sits in trades whose
> entry was the best price of the day. The two SG bullets under "Reading" are withdrawn. The other rows (CR, SU, IPO, WEIN_PIT)
> never use that number and stand. `regular_batch16.py` is frozen and unchanged.

> **ERRATUM 2 (29 Dec 2026).** The held rules use the exit of `REGULAR_BATCH15.md`'s erratum: a share moved to the trade-for-trade
> series in the meantime was booked at half price. With the real price there CR_5 is 1.7 L and SU_5 9.3 L better (raw, on batch 25's
> files); both still lose and fail the screen. IPO_* and WEIN_PIT do not change. No verdict changes.

| Rule | Trades | Net | PF | DISC h1 / h2 | FINAL trades | FINAL net / PF | FINAL, slippage x2 | Frozen verdict |
|---|---:|---:|---:|---|---:|---|---:|---|
| SG_3_8 | 3,727 | +48.95 L | 2.60 | +31.66 L / +13.76 L | 596 | +3.53 L / 1.53 | +1.76 L | ADD |
| SG_3_8_DN | 1,499 | +18.62 L | 2.48 | +10.81 L / +5.81 L | 247 | +2.00 L / 1.70 | +1.27 L | ADD |
| SG_8_15_DN | 193 | +7.42 L | 5.89 | +3.64 L / +2.81 L | 27 | +0.96 L / 5.52 | +0.88 L | ADD |
| CR_DAY | 3,492 | -8.60 L | 0.88 | -3.43 L / -4.31 L | - | - | - | fails the screen |
| CR_5 | 3,490 | -16.21 L | 0.88 | -4.87 L / -11.95 L | - | - | - | fails the screen |
| SU_DAY | 6,345 | -3.44 L | 0.96 | -0.74 L / -3.79 L | - | - | - | fails the screen |
| SU_5 | 6,340 | -30.10 L | 0.86 | +0.65 L / -23.65 L | - | - | - | fails the screen |
| IPO_GO | 247 | +0.93 L | 1.09 | +0.35 L / -1.22 L | - | - | - | fails the screen |
| IPO_DIP | 253 | -3.37 L | 0.80 | -1.06 L / -1.90 L | - | - | - | fails the screen |
| IPO_BRK | 267 | +5.41 L | 1.50 | +0.93 L / -0.79 L | - | - | - | fails the screen |
| WEIN_PIT | 2,557 | +180.41 L | 2.03 | +57.30 L / +67.17 L | 757 | +55.94 L / 2.28 | +54.37 L | ADD |

SG and the one-day rules: raw net. The others: excess over NIFTY 50. 513 listings were found.

## Reading

- (WITHDRAWN 27 Dec 2026, see the erratum: these figures belong to an accidental filter, not to the registered rule.)
  **Small-company gap fade (SG_3_8) is a real extension of the gap family**: correlation 0.50 with the mid-size fade, positive in
  every year, 2026 included (+0.74 L); without its 5 best FINAL days +2.12 L; about 145 trades a year. SG_3_8_DN is its long half.
  SG_8_15_DN has 27 FINAL trades and loses without its 5 best days: too thin.
- (WITHDRAWN, as above.) The gain has shrunk: 35 % of the whole net is 2013. Orders at the 09:15 auction print are assumed;
  there are no 1-minute bars of these names here, so an entry a few seconds late is untested. An agent also needs every name
  to be allowed for intraday (MIS).
- Buying one-day crashes, shorting or following one-day surges and the listing rules do not work after costs. IPO_BRK is
  positive (+5.41 L, PF 1.50) but has 88 DISCOVERY trades of the 150 required and lost in the second half of DISCOVERY.

## WEIN_PIT: passes the frozen gates, NOT recommended (checks made after the result)

The frozen benchmark, NIFTY 50, was too easy, and the rule had no limit on capital.
- It held 76 positions on average and up to 187 at once. Its ten best trades are 44 % of the net.
- Against the equal-weight list it picks from: FINAL +11.9 L (PF 1.20), and -3.2 L without its 5 best trades; 2024, 2025 and 2026
  all negative.
- As a real portfolio (10 / 20 / 40 equal slots, a random pick when signals exceed free slots, median of 15 draws):

| | whole period, a year | since 12 Oct 2022, a year | worst fall |
|---|---:|---:|---:|
| 10 slots | 10.8 % | 6.1 % | -38 % |
| 20 slots | 10.5 % | 7.4 % | -32 % |
| 40 slots | 11.8 % | 9.2 % | -32 % |
| NIFTY 50 | 11.1 % | 10.5 % | -38 % |
| the 200 names, equal weight | 11.9 % | 17.9 % | -55 % |

It earns what an index fund earns, with -13 % in 2025 and -20 % in 2026 (20 slots).
