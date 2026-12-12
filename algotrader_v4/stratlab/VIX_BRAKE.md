# VIX brake for the option-selling agents (10 Dec 2026)

**Question.** Short-premium structures are thought to lose most of their money right after volatility jumps. Would
skipping or halving a NEW entry after India VIX jumped (5-session change above 15 / 20 / 25 %, or VIX in the top
decile of its last 250 sessions) cut the drawdowns of vrp_winged, vrp_naked, opt_ic2510, opt_wcfri and
opt_straddle_exp without giving up much net?

**Verdict: NO BRAKE, because it could not be tested here. Untested ≠ shown not to work.** The repository does not
contain the India VIX history any brake needs, nor the per-trade lab data of four of the five strategies. Nothing was
implemented: no overlay, no setting, no agent change. The study is pre-registered and ready to run
(`stratlab/vix_brake.py`, variants frozen before any result); whoever holds the lab scratch can run it with one
command and get the full table plus the pre-registered decision.

## What is missing (exactly)

| needed | where the lab has it | in the repository? |
|---|---|---|
| India VIX day closes 2022-11 .. 2026-11 | `<bars3y>/_VIX_day.json` (Kite day candles) | **no** |
| NIFTY 50 minute bars 2023-11 .. 2026-11 (re-generates the vrp / r3 trades with the lab engines) | `<bars3y>/_NIFTY50_min.json` | **no** |
| lab trade lists | `dd/vrp/final_run/trades/*.csv`, options_r3 run output | **no** |
| straddle trades (real 1-minute option prices) | Hugging Face `thetrademarkk/india-index-options-1m`, CC-BY-NC | **no** (must never be: licence) |
| WINGED strangle lab P&L per cycle | `forward_lab_baseline.json` → `refs["VRP-STRANGLE-016-WINGED"].daily` | **yes** (no dates, no VIX) |

`validated_parity.PARITY_BARS` / `PARITY_LAB` point at an earlier session's scratchpad that does not exist in this
container. Fetching VIX history from outside was not done (a request for it was refused in this session, and the
task forbids inventing data). Nothing was downloaded into the repository.

## Pre-registered study (in `stratlab/vix_brake.py`, fixed before any result)

- p = the last VIX session strictly before the entry day (what the live agents see as VIX `prev_close`);
  chg5 = VIX[p] / VIX[p − 5 sessions] − 1; pct = share of the 250 earlier closes below VIX[p]. Too little history
  → no brake.
- Variants (5 + baseline, no others): **B0** none · **B1** skip if chg5 > 15 % · **B2** skip if chg5 > 20 % ·
  **B3** skip if chg5 > 25 % · **B4** half size if chg5 > 15 %, skip if > 25 % · **B5** skip if pct ≥ 0.90.
  Half size is re-priced by the lab engine (the flat ₹20 per order does not halve). The 1-lot strategies (naked,
  ic_25_10, wc_fri, straddle) cannot halve: there half size = skip.
- Trades come from the lab's own engines (`options_vrp._run_replay`, `options_r3._run_replay`,
  `straddle920.run_variant`) with the lab's cost model and haircut; the overlay only removes or shrinks entries,
  exits are never touched.
- Per strategy and variant: cycles, net, PF, max drawdown of the net booked on the exit session (the
  `trials.daily_pnl` convention), worst cycle, `dd_cut` = 1 − maxDD(B)/maxDD(B0), `net_given` = 1 − net(B)/net(B0).
- Acceptance: a variant "clearly helps" a strategy only if dd_cut ≥ 20 %, net_given ≤ 10 %, the worst cycle is not
  worse and ≤ 25 % of cycles are touched. It is implemented only if it clearly helps BOTH VRP strangles and costs no
  other strategy more than 10 % of net. With ≤ 50 touched cycles in three years this would be a drawdown
  observation, not a proof (no DSR claimed).

Run it with the lab scratch:

    cd algotrader_v4
    python -m stratlab.vix_brake --bars <bars3y dir> [--straddle <straddle920 data dir>] --out report.json

## What the repository's own data can say (WINGED strangle, lab MODEL prices, 2 lots)

`python -m stratlab.vix_brake --baseline-only` reads the lab's per-cycle P&L from `forward_lab_baseline.json`.
Descriptive only; no brake variant was chosen or tuned from it.

| | value |
|---|---|
| cycles / losing cycles | 152 / 30 |
| net, PF | +₹1,96,703, 1.25 |
| max drawdown | ₹1,29,760 (cycles 23-27: four losses of −45.3 k, −32.5 k, −43.2 k, −15.2 k around one +6.4 k) |
| worst cycle | −₹51,922 |
| 15 worst cycles together | −₹6,06,026 (3 × the whole net) |
| lag-1 autocorrelation of cycle P&L | +0.11 |
| next cycle after a loss: mean / share losing | −₹323 / 24.1 % (n = 29) |
| next cycle after a win: mean / share losing | +₹1,778 / 18.0 % (n = 122) |

Reading: losses cluster only weakly (autocorrelation 0.11; a loss is followed by a loss 24 % of the time against 18 %
after a win). The max drawdown is one cluster of four big losses in five weeks, about 22-26 weekly cycles after the
start (2023-11-10), i.e. roughly April-May 2024; without the session calendar the dates cannot be fixed, and whether
VIX had jumped before those entries is exactly what this repository cannot show. A brake can only help if it catches
that cluster's entries; if it does, the drawdown could fall a lot (that one cluster IS the max drawdown), if it misses
them nothing changes. The data to decide it is the VIX file listed above.

## Limits even once the data is present

- Lab model prices (flat VIX, no skew) for the four vrp / r3 rules; at real prices the WINGED strangle and ic_25_10
  are negative anyway (`STRANGLE_REALPRICE.md`), so a brake cannot make them worth trading.
- The overlay removes lab trades; for wc_fri a skipped week could free a plan the lab never made (one structure at a
  time). Ignored.
- The straddle data (2021-05 .. 2026-07) only overlaps `_VIX_day.json` (from 2022-11); earlier trades have no VIX
  and are taken unbraked (missing history = no brake).
- The adapters were checked against the engines' interfaces (specs, `dataclasses.replace` for half size, the
  straddle variant id) but have not run end to end on real data in this repository.

## Tests

`python -m stratlab.tests_vix_brake` (no market data): frozen variant list, past-only VIX features, percentile,
brake scales (missing history = no change), entries-only overlay and 1-lot halving, exit-session drawdown,
acceptance / verdict rule, and the repo diagnostic reproducing `forward_lab_baseline.json`'s own max drawdown.
