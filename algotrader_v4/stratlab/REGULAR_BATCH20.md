# Regular batch 20: option selling with two expiries - calendars, diagonals, next week's straddle (27 Dec 2026)

Owner's request: "Find option selling strategies". `stratlab/regular_batch20.py` was committed and pushed (373d218) before any
result was computed; its docstring is the pre-registration. Research only; nothing trades. NIFTY options, 1-minute bars,
24 May 2021 - 2 Jul 2026 (1,254 sessions, 263 expiry cycles, 260 with their expiry session); fills at the minute's open
-+ max(Rs 0.05, 1 %), full NSE option costs, every rule at the engine's selling size (Rs 5 L of margin at 12 % of the index per
SHORT leg = 50 to 100 units; bought legs add no quantity). N = 350,973 + 13 = 350,986.
**No rule can be added. Twelve of the thirteen fail the screen, eleven lose money; the one that passes the screen fails its
FINAL check.**

## What was searched and why these rules

Every earlier option study read ONE expiry, the nearest. The vendor's files also hold the NEXT expiry during its last sessions,
so two expiries have real prices on 937 of the 1,254 sessions. That is information no study had used (how this week's options
are priced against next week's) and it makes the best-known hedged selling structures testable for the first time. A web
search (AlgoTest's and Zerodha Varsity's calendar-spread pages, Tradetron's public weekly calendar, brokers' strategy guides;
rules only, no published result was used; repositories outside this project were not opened) gave:

- the calendar: sell this week's at-the-money call and put, buy next week's at the same strike;
- the double calendar and the double diagonal: the same with out-of-the-money strikes;
- "trade next week's contract on expiry day": sell next week's straddle instead of the expiring one;
- the price of this week's straddle against next week's as a filter for the plain 09:20 straddle.

Counted before freezing (no trade priced): the next expiry has bars on 701 of the 877 DISCOVERY sessions but only 236 of the 377
FINAL ones (the vendor's later files start nearer their own expiry). So the rules held from two sessions before expiry have about
40 FINAL trades; the add rule was given a minimum of 60 FINAL trades before the run, and those three rules could at best have
been listed as "thin FINAL". None came that far.

## Results

F = the front expiry, N = the next one. Kn = the session n sessions before F's expiry session. DISCOVERY = the first 70 % of the
sessions (to 10 Dec 2024). The screen needs both DISCOVERY halves in profit, PF >= 1.15 and 150 trades; FINAL is looked at only
for a rule that passes it.

| Rule | Trades | Net | PF | Years up | DISC trades | DISC h1 / h2 / PF | Screen |
|---|---:|---:|---:|---:|---:|---|---|
| XCAL-exp | 257 | -2.94 L | 0.53 | 0 of 6 | 183 | -1.16 L / -1.32 L / 0.47 | fails |
| XCAL_SL50-exp | 257 | -1.76 L | 0.69 | 1 of 6 | 183 | -0.75 L / -0.43 L / 0.69 | fails |
| XDCAL-exp | 256 | -1.52 L | 0.52 | 1 of 6 | 183 | -0.67 L / -0.67 L / 0.40 | fails |
| XDIAG-exp | 256 | -1.17 L | 0.59 | 1 of 6 | 183 | -0.50 L / -0.59 L / 0.47 | fails |
| NW_STR_SL50-exp | 257 | +0.42 L | 1.17 | 4 of 6 | 183 | +0.35 L / +0.03 L / 1.23 | passes |
| CAL-all | 920 | -11.21 L | 0.27 | 0 of 6 | 698 | -5.01 L / -4.03 L / 0.23 | fails |
| TSR_STR-all | 417 | +0.96 L | 1.18 | 4 of 6 | 320 | -0.02 L / +0.32 L / 1.08 | fails |
| TSC_STR-all | 411 | -0.74 L | 0.85 | 2 of 6 | 297 | +0.42 L / -0.57 L / 0.95 | fails |
| PCAL_K2 | 223 | -2.87 L | 0.62 | 2 of 6 | 183 | -1.94 L / -1.17 L / 0.52 | fails |
| PCAL_K1 | 253 | -3.66 L | 0.55 | 0 of 6 | 183 | -1.37 L / -1.23 L / 0.56 | fails |
| PCAL_K2_T1 | 223 | -2.15 L | 0.40 | 0 of 6 | 183 | -0.88 L / -1.07 L / 0.36 | fails |
| PDIAG_K2 | 212 | -1.21 L | 0.58 | 1 of 6 | 175 | -0.32 L / -0.70 L / 0.57 | fails |
| ON_CAL_T1 | 253 | -2.51 L | 0.17 | 0 of 6 | 183 | -1.28 L / -0.77 L / 0.12 | fails |

On F's expiry session, 09:20 to 15:15:
- XCAL: the calendar (short the F call and put at the money, long the N call and put at the same strike), no stop.
  XCAL_SL50: the same, each short leg bought back at +50 % of its price, the bought legs kept to 15:15.
- XDCAL: double calendar, short F legs 0.5 % out of the money, long N legs at the same strikes. XDIAG: double diagonal, the
  same short legs, long N legs 1 % out.
- NW_STR_SL50: sell the N straddle instead of the expiring one, 50 % leg stops.

On every session with both expiries, 09:20 to 15:15:
- CAL-all: the calendar. TSR_STR / TSC_STR: the F straddle with 50 % leg stops only on the sessions where the front straddle is
  RICH / CHEAP: R = F straddle price / N straddle price at 09:19, against the median R of the previous 20 sessions with the same
  number of days to expiry.

Held across sessions, entry 10:20:
- PCAL_K2 / PCAL_K1: the calendar from K2 / K1 to 15:15 on the expiry session. PCAL_K2_T1: from K2 to 15:15 the day before
  expiry. ON_CAL_T1: from K1 15:15 to 09:20 on the expiry session (one night).
- PDIAG_K2: regular batch 9's NK_K2 short strangle (1 sd, the `opt_strangle_k2` agent's strikes) with bought N wings 1.5 sd out.

DSR 0 for every rule.

### The one screen passer: NW_STR_SL50-exp

Selling next week's straddle on expiry day earned Rs 37,635 in DISCOVERY (PF 1.23; halves +35,004 / +2,631) and so passed the
screen. Its one FINAL look (74 trades, 11 Dec 2024 - 2 Jul 2026): +Rs 4,615, PF 1.055. The add rule needs PF >= 1.10, a profit
at the doubled haircut (it has -Rs 36,667) and a profit without its three best trades (-Rs 17,356); with fills one minute late
it has +Rs 5,076. **It fails three of the add conditions.** By year: 2021 +0.17 L, 2022 +0.11 L, 2023 +0.09 L, 2024 -0.03 L,
2025 -0.18 L, 2026 +0.27 L. Over five years that is Rs 164 a trade on Rs 5 L of margin; the expiring straddle sold the same
minute with the same stops (the reference STR0920_SL50-exp) earned +1.55 L. It is not the same bet as any agent (highest
correlation 0.39), it is simply thin: the decay of the option that expires today is the edge, next week's has little.

### The front straddle's price against next week's (TSR / TSC)

Both fail the screen. Over the whole period the 09:20 straddle earned +0.96 L on rich days and lost 0.74 L on cheap days, but the
difference comes only from 2024 on (rich +1.05 L, cheap -1.07 L); in 2021-23 the cheap days did better (+0.32 L against -0.08 L),
and in the first half of DISCOVERY cheap +0.42 L stands against rich -0.02 L. The ratio does not separate good days from bad
ones in a stable way. On expiry sessions the straddle earned on both kinds of day (rich +0.84 L, cheap +0.61 L).

## Where the money goes

The same trades at the doubled haircut give the cost of the fill penalty, so each result splits into the move of the prices
themselves (bar opens, no cost), the 1 % fill penalty and the charges (brokerage, taxes, exchange fees). "Late fills" = the same
legs filled one minute later at entry and at exit.

| Rule | Price move | Fill penalty | Charges | Net | Late fills | Break-even penalty a fill |
|---|---:|---:|---:|---:|---:|---|
| XCAL-exp | -0.45 L | -1.80 L | -0.70 L | -2.94 L | -2.76 L | none: loses with free fills |
| XCAL_SL50-exp | +0.72 L | -1.78 L | -0.69 L | -1.76 L | -1.32 L | 0.01 % |
| XDCAL-exp | +0.10 L | -1.02 L | -0.60 L | -1.52 L | -1.33 L | none: loses with free fills |
| XDIAG-exp | +0.16 L | -0.76 L | -0.57 L | -1.17 L | -0.99 L | none: loses with free fills |
| NW_STR_SL50-exp | +2.16 L | -1.34 L | -0.40 L | +0.42 L | +0.21 L | 1.32 % |
| CAL-all | -0.36 L | -8.16 L | -2.70 L | -11.21 L | -11.06 L | none: loses with free fills |
| TSR_STR-all | +2.85 L | -1.34 L | -0.55 L | +0.96 L | +0.77 L | 1.72 % |
| TSC_STR-all | +0.89 L | -1.11 L | -0.52 L | -0.74 L | -0.09 L | 0.33 % |
| PCAL_K2 | -0.09 L | -2.11 L | -0.67 L | -2.87 L | -2.72 L | none: loses with free fills |
| PCAL_K1 | -0.86 L | -2.07 L | -0.72 L | -3.66 L | -3.46 L | none: loses with free fills |
| PCAL_K2_T1 | +0.63 L | -2.11 L | -0.67 L | -2.15 L | -2.13 L | none: loses with free fills |
| PDIAG_K2 | -0.19 L | -0.55 L | -0.46 L | -1.21 L | -0.92 L | none: loses with free fills |
| ON_CAL_T1 | +0.12 L | -1.93 L | -0.70 L | -2.51 L | -2.57 L | none: loses with free fills |

- **The calendars and diagonals do not lose because of the fill assumption.** Nine of the ten hedged rules lose even if every
  fill were free (the prices give at most +0.63 L in five years, the charges alone take 0.46 - 2.70 L); the tenth, XCAL_SL50,
  would keep about Rs 2,500 in five years with free fills. Four legs, two of them on next week's larger premium, cost more
  than the structure earns.
- The verdicts are at the lab's standard fill penalty, the one every option study and agent was judged with. The break-even
  column is a description, not a second test: no rule is re-judged at another penalty.

### What the bought next-week legs do

Not rules and not judged: each hedged rule's short front legs alone, same days, same quantity, against the whole structure.

| Rule | Net | Worst trade | Front legs alone: net / PF / worst trade | What the next-week legs added |
|---|---:|---:|---|---:|
| XCAL-exp | -2.94 L | -17,874 | +0.33 L / 1.05 / -37,691 | -3.27 L |
| XCAL_SL50-exp | -1.76 L | -19,476 | +1.51 L / 1.47 / -8,770 | -3.27 L |
| XDCAL-exp | -1.52 L | -15,666 | +0.97 L / 1.29 / -35,043 | -2.50 L |
| XDIAG-exp | -1.17 L | -16,575 | +0.97 L / 1.29 / -35,043 | -2.15 L |
| CAL-all | -11.21 L | -17,874 | -1.27 L / 0.92 / -37,691 | -9.94 L |
| PCAL_K2 | -2.87 L | -18,423 | +2.32 L / 1.22 / -48,435 | -5.19 L |
| PCAL_K1 | -3.66 L | -25,104 | +1.05 L / 1.11 / -69,567 | -4.71 L |
| PCAL_K2_T1 | -2.15 L | -11,294 | +2.13 L / 1.45 / -25,150 | -4.29 L |
| PDIAG_K2 | -1.21 L | -14,533 | +2.20 L / 1.48 / -36,552 | -3.41 L |
| ON_CAL_T1 | -2.51 L | -12,319 | +0.50 L / 1.21 / -34,504 | -3.01 L |

- The hedge works as a hedge: where the short legs have no stop, the worst trade is cut to between a third and a half
  (PCAL_K2 -18 k instead of -48 k, PCAL_K1 -25 k instead of -70 k). And it costs Rs 2.2 - 5.2 L in five years on the
  expiry-day and held rules (Rs 9.9 L on the every-session calendar), more than the short legs earn in every case. This repeats
  regular batch 9 ("bought wings destroy the edge") with wings from another expiry.
- Where the short legs have their own 50 % stops (XCAL_SL50) the bought legs make the worst trade larger (-19 k against
  -9 k): after a stop the remaining next-week options are an open bought position.
- These front-leg rows are descriptions. Several are earlier rules on fewer days (XCAL_SL50's is STR0920_SL50-exp, PDIAG_K2's
  is NK_K2's strangle without its stop). None is a candidate, and none may be picked from this table as one.

## Checks made after the result

- This file's multi-day walker replays regular batch 9's NK_K2 exactly: 259 of 259 cycles equal to the paisa, total
  +2,23,499.24. This file's 09:20 straddle equals the reference STR0920_SL50-exp on 237 of 237 common expiry sessions.
- The fifteen reference rules run through the new loader give the earlier studies' figures: STR0920_SL50-exp 259 trades
  +1,55,326.96, STR1030_SL30-exp +1,72,187.75, STR1200_SL40-exp +1,01,707.49, PREM10_SL100-exp +56,997.93, JADE-exp +57,847.58,
  IC_WIDE-exp 258 trades +2,39,338.58 (regular batch 19's figures to the paisa); STRCOST_SL50-exp +1.85 L, STRRE1230-exp
  +1.87 L, STR1430_SL40-exp +55.5 k, STRCOMBSL30-exp +1.06 L, SELL_ST_30 351 trade-days +2.23 L; regular batch 9's own run:
  NK_K2 259 / +2.23 L / PF 1.49, NK_K3 254 / +2.68 L / PF 1.57, R_NAKED +2.70 L, R_FRI +0.61 L.
- 78 trades (four at random plus the best and the worst trade of each of the 13 rules) were priced again with pandas straight
  from the vendor files, by other code than the module's: strikes, quantity, gross and net all equal. The rich / cheap split was
  rebuilt from the stored ratios with pandas (417 / 411 sessions, the same days), and R itself on 10 random sessions.
- Before freezing, 264 price series (6 legs on 44 random sessions, front and next expiry) read through the new loader were
  compared with direct reads of the files: all equal; a second way of splitting the run gave identical cycles.
- Of the 14,610 legs traded, 22 had no bar at their scheduled exit minute (they left at their last close). Stale exit prices do
  not explain anything here.
- Filling every trade one minute late changes no verdict (table above).
- No rule is the same bet as a trading agent's rule (correlation >= 0.70) except XCAL_SL50-exp (0.71 per cycle with
  STR0920_SL50-exp), which loses.
- The run was made once, at the frozen commit, in 54 seconds. A first launch ended before Python started (a shell timing tool
  that is not installed); nothing was computed by it.

## Decision

No agent. Do not retest calendars, double calendars, diagonals, next week's straddle or the front / next ratio with other
strikes, stops, entry times, wing distances or look-back lengths.

What this batch says about option selling on this data: the money is in selling the options of the week that is ending, on its
last sessions and with a stop (the rules that already trade as agents). Next week's options are not cheap protection: buying
them costs more than the protection is worth, and selling them earns too little to cover a real fill.

Trial count for the next regular batch: **N = 350,996** = 350,986 + 10. The ten "front legs alone" rows above were not judged,
but they are ten more result series that were looked at, so they are counted.

## Reproduce

    cd algotrader_v4
    python -m stratlab.tests_regular_batch20                                        # 15 tests on made-up prices
    python -m stratlab.regular_batch20 <hf data dir> <vix yahoo.json> --data-check  # counts only
    python -m stratlab.regular_batch20 <hf data dir> <vix yahoo.json> --jobs 4 --out report.json
