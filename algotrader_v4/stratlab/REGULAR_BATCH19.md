# Regular batch 19: the option's own tape - premium VWAP and open interest (27 Dec 2026)

Owner's request: "Find more regular strategies whole git hub". `stratlab/regular_batch19.py` was committed and pushed (77e5428)
before any result was computed; its docstring is the pre-registration. Research only; nothing trades. NIFTY front-expiry options,
1-minute bars, 24 May 2021 - 2 Jul 2026 (1,250 sessions, 259 expiry sessions); fills at the next minute's open -+ max(Rs 0.05, 1 %),
full NSE option costs, the engine's sizes (selling Rs 5 L of margin, buying Rs 1 L of premium, spreads Rs 1 L of maximum loss).
N = 350,961 + 12 = 350,973. **None of the twelve passes the screen; eleven lose money after costs.**

## What was searched and why these rules

Every earlier option study decided from the index and used the option bars only for prices. The same bars carry each minute's
traded quantity and open interest, which no study had read. A web search of GitHub projects, AlgoTest's published templates and
TradingView's open-source scripts gave the best-known rules on them (rules only; no published result was used; repositories
outside this project were not opened):

- the straddle premium against its own volume-weighted average price (AlgoTest "VWAP straddle" / rolling straddle with
  indicators; TradingView "Straddle / Strangle Premium Chart");
- one option against its own VWAP (AlgoTest "option buying strategy using VWAP");
- option-chain readings: the largest open-interest strikes as walls, the side where writers add open interest, max pain.

Counted before freezing (no trade priced): each contract's daily volume equals NSE's own end-of-day file on 8 of 8 sampled days;
open interest follows NSE's figure to 31 Dec 2024 and is not usable from 2025 (two thirds zeros, not whole lots). So the three
open-interest rules are judged on 892 sessions (24 May 2021 - 31 Dec 2024), the VWAP rules on all 1,250.

## Results

Decisions on 5-minute closes 09:29 .. 15:09, fill at the next minute's open, flat at 15:15. A row of the judge is one trade-day.
DISCOVERY = the first 70 % of the rule's sessions; FINAL was not looked at for any rule (no screen passed).

| Rule | Days | Round trips | Net | PF | Years up | DISC days | DISC h1 / h2 / PF | Screen |
|---|---:|---:|---:|---:|---:|---:|---|---|
| VWS_FIX-all | 1,243 | 4,207 | -15.52 L | 0.36 | 0 of 6 | 873 | -6.26 L / -4.56 L / 0.34 | fails |
| VWS_FIX-exp | 259 | 890 | -0.17 L | 0.96 | 2 of 6 | 184 | +0.12 L / -0.16 L / 0.99 | fails |
| VWS_ROLL-all | 1,247 | 3,654 | -12.98 L | 0.41 | 0 of 6 | 875 | -5.03 L / -4.35 L / 0.38 | fails |
| VWS_ROLL-exp | 259 | 590 | +0.86 L | 1.27 | 4 of 6 | 184 | +1.01 L / -0.34 L / 1.30 | fails |
| VWB_FIX-all | 1,149 | 3,645 | -71.75 L | 0.52 | 0 of 6 | 821 | -25.26 L / -19.90 L / 0.56 | fails |
| LEGMOM_BUY-all | 1,248 | 7,603 | -115.37 L | 0.73 | 0 of 6 | 875 | -18.61 L / -44.47 L / 0.79 | fails |
| LEGMOM_SELL-all | 1,248 | 4,590 | -8.83 L | 0.82 | 1 of 6 | 875 | -0.52 L / -4.75 L / 0.85 | fails |
| VWMR_CE-all | 1,204 | 3,372 | -125.37 L | 0.51 | 0 of 6 | 844 | -58.26 L / -35.20 L / 0.48 | fails |
| VWMR_PE-all | 1,227 | 3,541 | -116.05 L | 0.54 | 0 of 6 | 861 | -53.46 L / -31.49 L / 0.54 | fails |
| OIWALL-all | 892 | 892 | -0.83 L | 0.90 | 0 of 4 | 624 | -0.31 L / +0.03 L / 0.95 | fails |
| OICHG-all | 891 | 891 | -9.25 L | 0.90 | 0 of 4 | 623 | -1.44 L / -7.31 L / 0.86 | fails |
| MAXPAIN-all | 324 | 324 | -9.58 L | 0.74 | 0 of 4 | 211 | -4.43 L / -0.72 L / 0.77 | fails |

- VWS_FIX / VWS_ROLL: sell the ATM straddle while its combined premium is below its VWAP (fixed 09:30 strike / rolling ATM strike
  with 50 % leg stops), on all sessions and on expiry sessions only. VWB_FIX: the mirror, buy it above the VWAP.
- LEGMOM_BUY / _SELL: the call above its VWAP while the put is below its own (or the reverse): buy the strong leg / sell the
  weak one.
- VWMR_CE / _PE: buy the option 1 % under its VWAP, sell it 1 % over.
- OIWALL: 09:30, sell the call strike and the put strike with the largest open interest, 100 % leg stops.
- OICHG: 10:00, credit spread on the side where writers added more open interest since 09:19. MAXPAIN: 10:00, credit spread towards
  the max-pain strike when the index is a strike or more away from it.

The one rule in profit, VWS_ROLL-exp (+0.86 L in five years, 2021 +0.47 L, 2022 +0.38 L, 2023 +0.09 L, 2024 -0.23 L, 2025 +0.26 L,
2026 -0.10 L), lost in the second half of DISCOVERY, so it fails the screen: nearly all of its profit is 2021-22. DSR 0 for
every rule.

## Where the money goes

The same trades at the doubled haircut give the cost of the fill penalty, so each result splits into the move of the prices
themselves (bar opens, no cost), the 1 % fill penalty and the charges (brokerage, taxes, exchange fees). "Late fills" = the net
with every signal filled one minute later.

| Rule | Price move | Fill penalty | Charges | Net | Late fills | Break-even penalty a fill |
|---|---:|---:|---:|---:|---:|---|
| VWS_FIX-all | +4.09 L | -13.99 L | -5.62 L | -15.52 L | -16.35 L | none: loses with free fills |
| VWS_FIX-exp | +2.32 L | -1.48 L | -1.01 L | -0.17 L | -0.53 L | 0.88 % |
| VWS_ROLL-all | +4.46 L | -12.51 L | -4.93 L | -12.98 L | -12.52 L | none: loses with free fills |
| VWS_ROLL-exp | +2.39 L | -0.87 L | -0.66 L | +0.86 L | +1.04 L | 1.99 % |
| VWB_FIX-all | +8.50 L | -68.71 L | -11.53 L | -71.75 L | -77.85 L | none: loses with free fills |
| LEGMOM_BUY-all | +47.91 L | -142.82 L | -20.46 L | -115.37 L | -141.94 L | 0.19 % |
| LEGMOM_SELL-all | +11.51 L | -16.25 L | -4.09 L | -8.83 L | -10.63 L | 0.46 % |
| VWMR_CE-all | -54.79 L | -61.76 L | -8.82 L | -125.37 L | -112.19 L | none: loses with free fills |
| VWMR_PE-all | -42.15 L | -64.65 L | -9.25 L | -116.05 L | -104.53 L | none: loses with free fills |
| OIWALL-all | +1.21 L | -1.08 L | -0.97 L | -0.83 L | -0.53 L | 0.23 % |
| OICHG-all | +10.51 L | -16.93 L | -2.83 L | -9.25 L | -9.92 L | 0.45 % |
| MAXPAIN-all | -0.37 L | -7.97 L | -1.24 L | -9.58 L | -8.12 L | none: loses with free fills |

- Six rules lose even if every fill were free: the all-session VWAP straddles (brokerage and taxes alone are larger than what the
  prices give), buying the straddle, both VWAP band rules and max pain. Buying an option under its VWAP is the worst idea here: the
  premium keeps going the same way, so the band rules lose Rs 42 - 55 L on prices alone.
- Option premium does trend within the day (LEGMOM_BUY +47.9 L on prices, 7,603 round trips), but a round trip of about
  Rs 1 L of premium earns Rs 630 on prices and pays Rs 2,150 in fills and charges. It breaks even only if every fill is within
  0.19 % of the bar's open.
- These are verdicts at the lab's standard fill penalty, the one every option study and agent was judged with. The break-even
  column is a description, not a second test: no rule is re-judged at another penalty.

## Checks made after the result

- The eleven reference rules run through the new loader give the earlier studies' figures: six equal the stored results to the
  paisa or rupee (STR1030_SL30-exp +1,72,187.75, STR1200_SL40-exp, PREM10_SL100-exp, JADE-exp, IC_WIDE-exp +2,39,338.58,
  STR0920_SL50-exp), the other five their published figures (STRCOST_SL50-exp +1.85 L, STRRE1230-exp +1.87 L, STR1430_SL40-exp
  +55.5 k, STRCOMBSL30-exp +1.06 L, SELL_ST_30 351 trade-days +2.23 L). The data path is the earlier studies' own.
- Four sessions drawn at random (26 Jul 2021, 11 Mar 2024, 22 Aug 2024, 2 Feb 2026): the VWAP-straddle round trips, and on the
  three sessions before 2025 the OI side, the two walls and max pain, were worked out again with pandas straight from the vendor
  files, by other code than the module's. All equal.
- Filling every signal one minute late changes no verdict (table above). It costs LEGMOM_BUY a further Rs 26.6 L (its whole
  price move is Rs 47.9 L) and VWB_FIX Rs 6.1 L (of 8.5 L), and it helps the two band rules by Rs 13.2 L and 11.5 L: the premium
  keeps moving the same way for one more minute. That momentum is real, and most of it is over within a minute of the signal.
- No rule is close to any trading agent's study rule (highest daily-net correlation 0.62, VWS_FIX-exp with STRCOMBSL30-exp).
- After the run two lines of `evaluate` were changed so that the report file holds true / false instead of the text "False" for
  the screen and the year check. No number and no verdict changed; the run was not repeated.

## Decision

No agent. Do not retest these rules with other candle sizes, bands, stops, strikes or entry times. Trial count for the next
regular batch: N = 350,973.

One open point, not a rule: the 1 % fill penalty is probably well above the quoted spread of an at-the-money NIFTY option (not
measured here), and five rules break even somewhere between 0.19 % and 0.88 %. What a fill really costs can only be measured on
live quotes (as the stock-option quote recorder does for stock options), and a rule whose move is over within a minute needs
that fill at once. If the cost is ever measured, it belongs in a new study with its own frozen rules and its own trials, for all
option rules alike, never as a second look at these twelve.

## Reproduce

    cd algotrader_v4
    python -m stratlab.tests_regular_batch19                      # 20 tests on made-up prices
    python -m stratlab.regular_batch19 <hf data dir> --data-check # counts only
    python -m stratlab.regular_batch19 <hf data dir> --jobs 4 --out report.json
