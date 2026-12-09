# 09:20 NIFTY short straddle on real 1-minute option prices (9 Dec 2026)

**Question.** Does the popular "sell the ATM straddle at 09:20, per-leg stop-loss, exit 15:15" make money after costs
on REAL intraday option prices, and is it proven (not luck)?

**Data.** Hugging Face `thetrademarkk/india-index-options-1m` (licence **CC-BY-NC-4.0, non-commercial**; "educational
use only"; not stored in this repository). NIFTY spot 1-minute bars 2021-05-24 .. 2026-07-02 (1,262 sessions) and
266 NIFTY expiry files. Strike coverage is thin far from expiry and good in the last ~8 sessions before each expiry,
which is where the front-expiry ATM straddle lives: 18 of 1,262 sessions had no 09:20 bar for one of the two ATM legs
(skipped).

**Data check.** 24 random sessions compared with NSE's F&O bhavcopy, ATM ± 4 strikes: on expiry days the dataset's
last price matches NSE's close within Rs 0.1-2. On other days the gap can be Rs 15-25 per leg, with calls and puts off
in opposite directions; put-call parity inside the dataset holds at every minute (C - P tracks spot - strike), so the
gap is the definition of NSE's F&O close (a last-half-hour average), not bad data. Duplicate rows exist and are
dropped. Usable for this test; not an exchange-grade source.

**Method** (`python -m stratlab.straddle920 <data dir>`, pre-registered in the module docstring before any run):
ATM from the 09:19 spot bar, sell CE + PE at the 09:20 bar open, per-leg stop on the bar high (gap -> fill at the
open), exit 15:15, haircut max(Rs 0.05, 1 %) per leg per fill, the app's option costs, Rs 5 L margin sizing (= 1 lot
here). Grid: stop 25 / 40 / 50 % / none x all days / days-to-expiry <= 2 / expiry day only = 12 variants. Lab
protocol (DISCOVERY 70 %, both halves > 0, PF >= 1.15, >= 150 trades; FINAL net > 0 and PF >= 1.05), then DSR >= 0.95
at N = 60,012 (every trial the lab and builder ever ran + 12).

**Result.**

| variant | trades | net | PF | screen | FINAL | DSR |
|---|---|---|---|---|---|---|
| every day, any stop | 1,244 | -1.3 .. -2.9 L | 0.85-0.91 | fail | - | 0 |
| dte <= 2, stop 25 / 50 % | 714 | +0.65 / +0.55 L | 1.07 / 1.06 | fail (PF) | - | 0 |
| **expiry day, stop 25 %** | 259 | **+1.40 L** | **1.49** | pass | +54 k, PF 1.59 | 0.01 |
| **expiry day, stop 40 %** | 259 | **+1.32 L** | **1.44** | pass | +45 k, PF 1.46 | 0.01 |
| **expiry day, stop 50 %** | 259 | **+1.55 L** | **1.51** | pass | +42 k, PF 1.41 | 0.01 |
| expiry day, no stop | 259 | +0.21 L | 1.03 | fail | - | 0 |

(1 lot; ~Rs 600 per trade on average; costs ~Rs 113 per trade.) Per-trade Sharpe 0.15-0.17, t = 2.4-2.7. Even if
only this study's 12 variants were counted (N = 12) the DSR would be 0.70-0.82, under 0.95.

**Verdict.** NOT PROVEN. Selling the straddle every day loses after costs; the expiry-day version with a stop is
positive in every year but one, passes the lab screen and its FINAL look, and the three stop levels agree, but
259 trades in five years cannot separate it from luck at the lab's N (nor at N = 12). The stop does the work: without
it the expiry straddle is flat with Rs 31 k single-day losses. A candidate for paper measurement only, at the owner's
request; it is not added to any live or paper agent by this study.
