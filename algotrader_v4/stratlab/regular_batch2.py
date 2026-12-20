"""
stratlab/regular_batch2.py - a FOURTH set of "regular" (named, publicly common) strategies, rebuilt for this app
(owner's request 20 Dec 2026: "create more regular strategies like this"): option structures the earlier option
studies did not test, the classic pivot / indicator intraday rules on the INDEX (as a one-lot futures trade), and named
swing rules (Minervini, VCP, Weinstein, Connors RSI, dual momentum, turn of the month). Research only: nothing here
trades, and no agent reads it.

PRE-REGISTERED (fixed in this file and committed before any result was computed; do not tune to results).
Data, engine, fills, costs and the judge are those of the earlier regular studies:
  options  real 1-minute NIFTY / BANKNIFTY index and option bars (stratlab/regular_opt_engine.py: front expiry, fills at
           the bar open +- max(Rs 0.05, 1 %), full NSE option costs, Rs 5 L margin selling / Rs 1 L max loss defined
           risk sizing, Kite lot sizes by date), India VIX daily closes (Yahoo ^INDIAVIX chart JSON).
  index    the same 1-minute index files, every session of the index file (regular_adaptive2's 60-missing-minute rule),
           traded as ONE LOT of the index future (no basis; the app's carrier: an NRML index position, one lot), fills at
           the bar open +- 0.01 % (regular_adaptive2's noise band), costs.round_trip_cost(.., "future").
  swing    daily OHLCV of the forward lab's 97 NIFTY-100 symbols + NIFTY 50 (stratlab/regular_swing.load: Yahoo,
           split-adjusted); signal on the close of day t, entry at the open of t+1, CNC Rs 1 L per position, fills
           +- 0.05 %, delivery costs; judged on EXCESS P&L against the equal-weight 97 stocks over the same holding
           (regular_swing.excess). NIFTY-only rules: index future, one lot, raw net.

App adaptation (what "regular" means here): every rule below is already written the way this app can trade it - Kite
lot sizes, entries / exits at the scheduler's minutes (a decision on a COMPLETED bar is acted on at the next minute's
open), stops checked every minute on completed bars, the 15:15 intraday exit, PAPER costs. The textbook versions (limit
orders, end-of-day fills, discretionary pivots) are not tested separately: they cannot be traded by the app.

A. OPTIONS (sym NIFTY / BANKNIFTY; "all" = every session with front-expiry data, "exp" = expiry day only; t = 09:20
   unless stated, exit 15:15; s = the index close of the bar before t; ATM = s rounded to the step; st = strike step;
   strikes "1 % OTM" = the first strike >= s x 1.01 (CE) / the last strike <= s x 0.99 (PE))
  CS_ST      Supertrend-directed CREDIT SPREAD: 5-minute Supertrend(10, 3) on yesterday's + today's 5-minute bars up to
             09:19 (as regular_options.ST_SELL): up -> bull put spread (sell the ATM PE, buy the PE 4 strikes lower),
             down -> bear call spread (sell the ATM CE, buy the CE 4 strikes higher); defined-risk sizing; close both
             when the spread's loss reaches 100 % of the credit (on closes, next open)                         (all, exp)
  CS_EMA     EMA-directed credit spread: sign(EMA 9 - EMA 21) of 15-minute index closes (yesterday's 25 bars + today's
             two completed bars) decides at 09:45; same spread, sizing and stop as CS_ST, entry 09:45            (all, exp)
  BWB        put BROKEN-WING BUTTERFLY: buy 1 ATM PE, sell 2 PE at ATM - 2 st, buy 1 PE at ATM - 6 st; defined-risk
             sizing (the engine's max-loss formula, wider than the true one: smaller than necessary); no stop  (all, exp)
  JADE       JADE LIZARD: sell the 1 % OTM PE, sell the CE at the first strike >= s x 1.005, buy the CE 2 strikes above
             that; selling margin; close all at a combined loss of 100 % of the credit                         (all, exp)
  STRADJ     short STRANGLE WITH ADJUSTMENT: sell the 1 % OTM CE and PE, no leg stops; when an index close is 0.6 %
             from the entry spot, close both (next open) and sell a fresh 1 % strangle around the index at the next
             minute; at most 3 adjustments, none after 14:30                                                   (all, exp)
  HEDGED     HEDGED STRADDLE: ATM straddle with 30 % per-leg stops + long CE at the first strike >= s x 1.02 and long PE
             at the last strike <= s x 0.98 (no stops on the wings); selling margin                            (all, exp)
  PRS12      PUT RATIO SPREAD 1 x 2: buy 1 ATM PE, sell 2 x the 1 % OTM PE; close all when an index close is 1.5 % from
             the entry spot; selling margin (2 short units)                                                    (all, exp)
  CRS12      CALL RATIO SPREAD 1 x 2: the mirror with CEs                                                      (all, exp)
  IC_PREM    0DTE IRON CONDOR, premium wings: sell the OTM CE / PE whose 09:19 close is nearest Rs 25 (NIFTY) / Rs 50
             (BANKNIFTY) (regular_options.PREM_TARGET), buy wings 2 strikes further out; defined risk; close all at a
             loss of 100 % of the credit                                                                         (exp)
  IC_WIDE    0DTE iron condor, wide: short the 1 % OTM CE / PE, long the 2 % OTM CE / PE (first strike >= s x 1.02 /
             last <= s x 0.98); defined risk; no stop; exit 15:20                                                (exp)
  market-adaptive (decided only from data before the entry):
  CS_ST_TR / CS_EMA_TR  the credit spread only when its direction agrees with the daily trend: the previous session's
             close above (bull) / below (bear) the SMA 50 of the previous 50 daily closes                         (all)
  <X>_VB     the app's VIX brake (agents/validated_strangle.vix_chg5): skip when India VIX's last close before the day
             is > 25 % above the close 5 VIX sessions earlier; X in BWB JADE STRADJ HEDGED PRS12 CRS12 IC_PREM IC_WIDE (exp)
  => 8 x 2 + 2 + 2 + 8 = 28 variants per index, 56 trials.
  Not re-tested (covered): expiry-day directional ORB option buying with VIX filters (regular_options ORB_BUY-exp under
  regular_adaptive2's VIX gates VHF / VLO), straddle stops / targets / re-entries, the 1:3 long-straddle ratio, IC_EXP.

B. INDEX INTRADAY (one lot of the index future; levels from the previous session's daily H / L / C of the index file;
   5- / 15-minute bars aligned at 09:15, a bar is acted on at the open of the next minute; stops / targets are checked
   on 1-minute CLOSES and filled at the next open; exit 15:15; P = (H+L+C)/3, BC = (H+L)/2, TC = 2P - BC, top / bot =
   max / min(TC, BC), R1 = 2P - L, S1 = 2P - H, R2 = P + (H - L), S2 = P - (H - L); Camarilla with R = H - L:
   H3 = C + 1.1 R / 4, H4 = C + 1.1 R / 2, L3 = C - 1.1 R / 4, L4 = C - 1.1 R / 2)
  CPR_BRK    the first 15-minute close (bars ending 09:30 .. 11:00) above top -> long / below bot -> short; stop: a close
             back beyond P; target: a close at / beyond R1 (long) / S1 (short); no trade when the signal close is
             already beyond the target
  CPR_BRK_N  (market-adaptive) CPR_BRK only when the previous session's CPR width |TC - BC| / P ranks in the lowest
             third of the earlier 252 widths (>= 100 needed; regular_adaptive2.pct_rank)
  CPR_REV    open above top: the first 5-minute bar (ending 09:20 .. 13:00) with low <= top and close > top -> long, stop
             a close < bot, target R1; open below bot: the mirror (high >= bot, close < bot -> short, stop > top,
             target S1); open inside the CPR: no trade
  CAM_BRK    a 5-minute close (ending 09:20 .. 14:00) crossing above H4 (previous 5-minute close, or the open, <= H4)
             -> long, stop a close < H3; crossing below L4 -> short, stop a close > L3; no target
  CAM_REV    open strictly between L3 and H3: a 5-minute bar (ending 09:20 .. 14:00) with high >= H3 and close < H3
             -> short, stop a close > H4, target a close <= C; low <= L3 and close > L3 -> long, stop < L4, target >= C
  PIV_R1S1   a 15-minute close (ending 09:30 .. 13:00) crossing above R1 -> long, stop a close < P, target >= R2;
             crossing below S1 -> short, stop > P, target <= S2
  EMA_ADX    15-minute EMA 9 / EMA 21 cross (three previous sessions prepended for warm-up): every cross closes an open
             position (next open); a cross with Wilder ADX(14) > 25 at that bar opens the new direction at the same
             minute; no entry after 14:45
  MACDH      15-minute MACD(12, 26, 9) histogram turn: below zero and rising after falling -> long; above zero and
             falling after rising -> short; stop-and-reverse on the opposite turn; no entry after 14:45
  RSI_DIV    15-minute Wilder RSI(14) divergence: bar i's low below the lowest low j of bars i-20 .. i-3 while
             RSI(i) > RSI(j), RSI(j) < 30 and a green bar i -> long; stop a 1-minute close < low(i), target a close >=
             entry + 2 x (entry - low(i)); the bearish mirror (highs, RSI(j) > 70, red bar); one position at a time;
             no entry after 14:45
  => 9 variants per index, 18 trials. Not re-tested (in the catalogues): first-hour break (r3_tf15m fh_break_nifty /
  _bnf), inside bar, VWAP + EMA, Bollinger squeeze, Keltner, Heikin-Ashi, opening drive, gap and go.

C. SWING (stocks; X_MKT = new entries only when NIFTY 50's previous close > its SMA 200, as regular_swing)
  MINERVINI  trend template (close > SMA150 > SMA200, SMA50 > SMA150, SMA200 above its value 21 sessions ago,
             close > SMA50, close >= 1.3 x the 252-session low and >= 0.75 x the 252-session high) and close > the
             previous 20-session high on volume >= 1.5 x the previous 50-session mean; stop 8 % below the entry
             (intraday, min(open, stop)); exit at the next open after a close < SMA50
  VCP        trend template + contraction: the high/low ranges of the three 10-session windows ending at t-21, t-11
             and t-1 strictly decreasing, the last < 10 %; 10-session mean volume < 50-session mean (both to t-1);
             close > the high of the window ending t-1; stop = that window's low; exit close < SMA50
  WEINSTEIN  stage-2 breakout (30-week MA as SMA150): close > SMA150, SMA150 above its value 20 sessions ago, close >
             the previous 50 sessions' highest close, volume >= 2 x the previous 50-session mean; exit close < SMA150
  CRSI       Connors RSI = (RSI(3) of closes + RSI(2) of the up/down streak + percent rank of today's return among the
             previous 100) / 3 < 10 and close > SMA200; exit close with CRSI > 70, or 10 sessions
  DUALMOM    first session of each month: the 10 best 12-1 month returns among stocks whose 12-month return
             (close t-1 / close t-253) exceeds 6.5 % (a T-bill rate); sell all at the next month's first open
  each also as _MKT                                                                                     (10 variants)
  NIFTY_TOM  turn of the month on NIFTY (index future, one lot, raw net): buy the open of the month's last session,
             sell the open of the 4th session of the next month; at most ~165 trades in 14 years: it CANNOT reach the
             screen's 150 DISCOVERY trades (reported for completeness)                                           (1)
  => 11 trials. Not re-tested (in the catalogues): pocket pivot, NR7 / inside day, Bollinger lower band, golden cross,
  low volatility, Donchian / Turtle with ATR stop, pre-holiday, 52-week high, RSI2.

N_STUDY = 56 + 18 + 11 = 85.

  judge   regular_options.judge (lab protocol: DISCOVERY = the first 70 % of the sessions, net > 0 in both halves,
          PF >= 1.15, >= 150 trade-days; FINAL (last 30 %) only for screen passers: net > 0, PF >= 1.05; PROVEN only with
          DSR >= 0.95 at N = N_LAB + 85, N_LAB = 200,000 >= every trial run so far: 176,148 after regular_intraday_tf,
          plus the builder's batches since 18 Dec 2026 (up to 12 x 480 a night, hourly on the 19-20 Dec holidays; the
          server's exact count is not readable from the lab, so rounded up generously). Swing on excess P&L.
  add     a PAPER candidate agent only for: screen AND FINAL AND net > 0 in at least half of the calendar years with
          trades AND, for the option variants, daily-net correlation < 0.70 with EACH option agent already trading
          (STRCOST_SL50-exp, STRRE1230-exp, SELL_ST_30, recomputed here; an unavailable correlation fails the gate).

    cd algotrader_v4
    python -m stratlab.regular_batch2 opt <option data dir> <vix yahoo json> [--sym NIFTY|BANKNIFTY] [--out f.json]
    python -m stratlab.regular_batch2 idx <option data dir> [--sym NIFTY|BANKNIFTY] [--out f.json]
    python -m stratlab.regular_batch2 swing <yahoo json dir> [--out f.json]
"""
from __future__ import annotations

import bisect
import json
import math
import os
import sys
from datetime import date

import numpy as np

import costs
from . import regular_adaptive as A
from . import regular_adaptive2 as A2
from . import regular_intraday_tf as RIT
from . import regular_opt_engine as E
from . import regular_options as RO
from . import regular_options2 as R2
from . import regular_swing as RS

N_LAB = 200000
CORR_MAX = 0.70
M = E.mins
T0 = M("09:20")
TX = M("15:15")
CS_T = M("09:45")
CS_WIDTH = 4                  # credit spread width in strikes
CS_STOP = 1.00                # x credit
TR_SMA = 50
VB_CHG5, VB_WIN = 0.25, 5
FUT_SLIP = A2.NB_SLIP
ENTRY_LAST = M("14:45")
WARM_SESS = 3
RF_12M = 0.065

OPT_FIXED = ("CS_ST", "CS_EMA", "BWB", "JADE", "STRADJ", "HEDGED", "PRS12", "CRS12")
OPT_EXP_ONLY = ("IC_PREM", "IC_WIDE")
OPT_TR = ("CS_ST", "CS_EMA")
OPT_VB = ("BWB", "JADE", "STRADJ", "HEDGED", "PRS12", "CRS12", "IC_PREM", "IC_WIDE")
IDX_RULES = ("CPR_BRK", "CPR_BRK_N", "CPR_REV", "CAM_BRK", "CAM_REV", "PIV_R1S1", "EMA_ADX", "MACDH", "RSI_DIV")
SWING_RULES = ("MINERVINI", "VCP", "WEINSTEIN", "CRSI", "DUALMOM")


# ===================================================================================================== A. OPTIONS
def _pct_strikes(d, t, pct):
    st = E.STEP[d.sym]
    s = E.spot_at(d, t)
    return int(math.ceil(s * (1 + pct) / st) * st), int(math.floor(s * (1 - pct) / st) * st)


def dir_st(d) -> int:
    """5-minute Supertrend(10, 3) direction at 09:20 from yesterday's + today's 5-minute bars up to 09:19."""
    if d.prev_spot is None:
        return 0
    a = RO.five_min(d.prev_spot)
    b = RO.five_min(d.spot, T0)
    h, l, c = (np.concatenate([x, y]) for x, y in zip(a, b))
    dirn, line = RO.supertrend(h, l, c)
    if dirn is None or not line[-1] == line[-1]:
        return 0
    return int(dirn[-1])


def dir_ema(d) -> int:
    """sign(EMA 9 - EMA 21) of 15-minute closes: yesterday's bars + today's bars complete at 09:45."""
    if d.prev_spot is None:
        return 0
    p = RIT.tf_bars(d.prev_spot, 15)[3]
    t = RIT.tf_bars(d.spot, 15)[3][:CS_T // 15]
    c = np.concatenate([p, t])
    if np.isnan(c[-1]):
        return 0
    v = RIT.ema(c, 9)[-1] - RIT.ema(c, 21)[-1]
    return 0 if not v == v or v == 0 else (1 if v > 0 else -1)


def daily_trend(d) -> int:
    """+1 / -1: the previous session's close above / below the SMA of the previous TR_SMA daily closes; 0 unknown."""
    if len(d.hist) < TR_SMA:
        return 0
    cl = [r[4] for r in d.hist[-TR_SMA:]]
    return 1 if cl[-1] > sum(cl) / TR_SMA else -1


def _spread(d, t, dirn):
    if not dirn:
        return None
    st = E.STEP[d.sym]
    k0 = E.atm(d, t)
    w = CS_WIDTH * st
    legs = ([E.Leg(k0, "PE", -1), E.Leg(k0 - w, "PE", 1)] if dirn > 0 else
            [E.Leg(k0, "CE", -1), E.Leg(k0 + w, "CE", 1)])
    return E.Plan(t, TX, legs, sizing="defined", comb_stop=CS_STOP)


def p_cs_st(d):
    return _spread(d, T0, dir_st(d))


def p_cs_ema(d):
    return _spread(d, CS_T, dir_ema(d))


def p_cs_st_tr(d):
    dr = dir_st(d)
    return _spread(d, T0, dr) if dr and dr == daily_trend(d) else None


def p_cs_ema_tr(d):
    dr = dir_ema(d)
    return _spread(d, CS_T, dr) if dr and dr == daily_trend(d) else None


def p_bwb(d):
    st = E.STEP[d.sym]
    k0 = E.atm(d, T0)
    legs = [E.Leg(k0, "PE", 1), E.Leg(k0 - 2 * st, "PE", -1, ratio=2), E.Leg(k0 - 6 * st, "PE", 1)]
    return E.Plan(T0, TX, legs, sizing="defined")


def p_jade(d):
    st = E.STEP[d.sym]
    _kc, kp = _pct_strikes(d, T0, 0.01)
    kc, _ = _pct_strikes(d, T0, 0.005)
    legs = [E.Leg(kp, "PE", -1), E.Leg(kc, "CE", -1), E.Leg(kc + 2 * st, "CE", 1)]
    return E.Plan(T0, TX, legs, comb_stop=1.0)


def p_stradj(d, t=T0):
    kc, kp = _pct_strikes(d, t, 0.01)
    return E.Plan(t, TX, [E.Leg(kc, "CE", -1), E.Leg(kp, "PE", -1)], spot_band=(E.spot_at(d, t), 0.006))


def p_hedged(d):
    kc, kp = _pct_strikes(d, T0, 0.02)
    return E.Plan(T0, TX, RO.straddle(d, T0, 0.30) + [E.Leg(kc, "CE", 1), E.Leg(kp, "PE", 1)])


def p_prs12(d):
    k0 = E.atm(d, T0)
    _kc, kp = _pct_strikes(d, T0, 0.01)
    return E.Plan(T0, TX, [E.Leg(k0, "PE", 1), E.Leg(kp, "PE", -1, ratio=2)], spot_band=(E.spot_at(d, T0), 0.015))


def p_crs12(d):
    k0 = E.atm(d, T0)
    kc, _kp = _pct_strikes(d, T0, 0.01)
    return E.Plan(T0, TX, [E.Leg(k0, "CE", 1), E.Leg(kc, "CE", -1, ratio=2)], spot_band=(E.spot_at(d, T0), 0.015))


def p_ic_prem(d):
    st = E.STEP[d.sym]
    k0 = E.atm(d, T0)
    ce = E.by_premium(d, "CE", T0, RO.PREM_TARGET[d.sym], side_k=k0 + st)
    pe = E.by_premium(d, "PE", T0, RO.PREM_TARGET[d.sym], side_k=k0 - st)
    if ce is None or pe is None:
        return None
    legs = [E.Leg(ce, "CE", -1), E.Leg(pe, "PE", -1), E.Leg(ce + 2 * st, "CE", 1), E.Leg(pe - 2 * st, "PE", 1)]
    return E.Plan(T0, TX, legs, sizing="defined", comb_stop=1.0)


def p_ic_wide(d):
    kc, kp = _pct_strikes(d, T0, 0.01)
    lc, lp = _pct_strikes(d, T0, 0.02)
    legs = [E.Leg(kc, "CE", -1), E.Leg(kp, "PE", -1), E.Leg(lc, "CE", 1), E.Leg(lp, "PE", 1)]
    return E.Plan(T0, M("15:20"), legs, sizing="defined")


PLANS = {"CS_ST": p_cs_st, "CS_EMA": p_cs_ema, "BWB": p_bwb, "JADE": p_jade, "STRADJ": p_stradj, "HEDGED": p_hedged,
         "PRS12": p_prs12, "CRS12": p_crs12, "IC_PREM": p_ic_prem, "IC_WIDE": p_ic_wide,
         "CS_ST_TR": p_cs_st_tr, "CS_EMA_TR": p_cs_ema_tr}


def s_stradj(d):
    """The strangle with up to 3 adjustments (each a fresh 1 % strangle after a 0.6 % index move)."""
    t, parts = T0, []
    for _ in range(4):
        plan = p_stradj(d, t)
        r = E.simulate(d, plan)
        if r is None:
            break
        parts.append(r)
        if r["reason"] != "roll":
            break
        t = r["exit_m"] + 1
        if t > M("14:30"):
            break
    return RO._merge(parts)


def strat(name):
    if name == "STRADJ":
        return s_stradj
    fn = PLANS[name]

    def run_one(d):
        plan = fn(d)
        return None if plan is None else E.simulate(d, plan)
    return run_one


def opt_variants():
    out = {}
    for x in OPT_FIXED:
        out[f"{x}-all"] = (x, "all", False)
        out[f"{x}-exp"] = (x, "exp", False)
    for x in OPT_EXP_ONLY:
        out[f"{x}-exp"] = (x, "exp", False)
    for x in OPT_TR:
        out[f"{x}_TR-all"] = (f"{x}_TR", "all", False)
    for x in OPT_VB:
        out[f"{x}_VB-exp"] = (x, "exp", True)
    return out


OPT_VARIANTS = opt_variants()


def vix_brake(vix_days: list, vix: dict, day: str) -> bool:
    """True = skip: India VIX's last close strictly before `day` > 25 % above the close VB_WIN VIX sessions earlier
    (agents/validated_strangle.vix_chg5); too little history -> no brake."""
    i = bisect.bisect_left(vix_days, day)
    if i <= VB_WIN:
        return False
    a, b = vix[vix_days[i - 1]], vix[vix_days[i - 1 - VB_WIN]]
    return bool(b > 0 and a / b - 1.0 > VB_CHG5)


def opt_refs():
    """The option agents already trading (their study functions): straddles on expiry days, SELL_ST_30 every day."""
    return {"STRCOST_SL50-exp": ("exp", R2.REF["STRCOST_SL50-exp"]), "STRRE1230-exp": ("exp", R2.REF["STRRE1230-exp"]),
            "SELL_ST_30": ("all", lambda d: RIT.trade_day(d, "ST", 30, "sell"))}


def run_opt(data_dir: str, sym: str, vix: dict):
    vix_days = sorted(vix)
    fns = {name: strat(name) for name in PLANS}
    refs = opt_refs()
    sessions, trades, ref = [], {v: [] for v in OPT_VARIANTS}, {k: [] for k in refs}
    for d in E.iter_days(data_dir, sym):
        sessions.append(d.day)
        braked = vix_brake(vix_days, vix, d.day)
        for vid, (name, days, vb) in OPT_VARIANTS.items():
            if days == "exp" and d.dte != 0:
                continue
            if vb and braked:
                continue
            try:
                r = fns[name](d)
            except (KeyError, IndexError, ValueError, TypeError):
                r = None
            if r is not None:
                r["variant"] = vid
                trades[vid].append(r)
        for k, (days, fn) in refs.items():
            if days == "exp" and d.dte != 0:
                continue
            try:
                r = fn(d)
            except (KeyError, IndexError, ValueError, TypeError):
                r = None
            if r is not None:
                ref[k].append(r)
    return sessions, trades, ref


# =============================================================================================== B. INDEX INTRADAY
def load_index_bars(data_dir: str, sym: str):
    """-> (days, {day: {"o","h","l","c": ndarray(375)}}) for every session of the index file, dropping sessions
    without a 09:15 open or with > 60 missing closes (regular_adaptive2.load_index's rule)."""
    import pandas as pd
    ix = pd.read_parquet(os.path.join(data_dir, "index", f"{sym}.parquet")).drop_duplicates(subset=["timestamp"])
    ix = ix.sort_values("timestamp")
    ts = pd.to_datetime(ix.timestamp)
    ix = ix.assign(m=((ts.dt.hour * 60 + ts.dt.minute) - (9 * 60 + 15)).to_numpy())
    ix = ix[(ix.m >= 0) & (ix.m < E.NMIN)]
    out = {}
    for d, g in ix.groupby("trading_day"):
        a = E._arrays(g)
        if np.isnan(a["o"][0]) or np.isnan(a["c"]).sum() > 60:
            continue
        out[str(d)[:10]] = a
    return sorted(out), out


def daily_hlc(a: dict):
    c = a["c"][~np.isnan(a["c"])]
    return float(np.nanmax(a["h"])), float(np.nanmin(a["l"])), float(c[-1])


def levels(h, l, c):
    p = (h + l + c) / 3
    bc = (h + l) / 2
    tc = 2 * p - bc
    r = h - l
    return {"P": p, "TC": tc, "BC": bc, "top": max(tc, bc), "bot": min(tc, bc), "R1": 2 * p - l, "S1": 2 * p - h,
            "R2": p + r, "S2": p - r, "H3": c + 1.1 * r / 4, "H4": c + 1.1 * r / 2, "L3": c - 1.1 * r / 4,
            "L4": c - 1.1 * r / 2, "C": c, "width": abs(tc - bc) / p}


def walk_exit(a: dict, em: int, side: int, stop=None, target=None, last=TX):
    """From the entry minute em: the first 1-minute CLOSE (bar em onwards) beyond the stop / target level -> exit at the
    next minute; else `last`. stop / target are index levels (None = none). -> (exit minute, reason)."""
    for m in range(em, last):
        c = a["c"][m]
        if not c == c:
            continue
        if stop is not None and side * (c - stop) < 0:
            return m + 1, "stop"
        if target is not None and side * (c - target) >= 0:
            return m + 1, "target"
    return last, "time"


def _first_signal(c, k_lo, k_hi, test):
    for k in range(k_lo, k_hi + 1):
        if k < len(c) and c[k] == c[k]:
            s = test(k)
            if s:
                return k, s
    return None, 0


def r_cpr_brk(a, lv, ctx=None):
    _o, _h, _l, c = RIT.tf_bars(a, 15)
    k, side = _first_signal(c, 0, 6, lambda k: 1 if c[k] > lv["top"] else (-1 if c[k] < lv["bot"] else 0))
    if not side:
        return []
    tg = lv["R1"] if side > 0 else lv["S1"]
    if side * (c[k] - tg) >= 0:
        return []
    em = (k + 1) * 15
    xm, why = walk_exit(a, em, side, stop=lv["P"], target=tg)
    return [(em, side, xm, why)]


def r_cpr_brk_n(a, lv, ctx):
    if ctx.get("wpct") is None or ctx["wpct"] > 1 / 3:
        return []
    return r_cpr_brk(a, lv)


def r_cpr_rev(a, lv, ctx=None):
    o0 = a["o"][0]
    _o, h, l, c = RIT.tf_bars(a, 5)
    if o0 > lv["top"]:
        k, side = _first_signal(c, 0, 44, lambda k: 1 if (l[k] <= lv["top"] and c[k] > lv["top"]) else 0)
        stop, tg = lv["bot"], lv["R1"]
    elif o0 < lv["bot"]:
        k, side = _first_signal(c, 0, 44, lambda k: -1 if (h[k] >= lv["bot"] and c[k] < lv["bot"]) else 0)
        stop, tg = lv["top"], lv["S1"]
    else:
        return []
    if not side or side * (c[k] - tg) >= 0:
        return []
    em = (k + 1) * 5
    xm, why = walk_exit(a, em, side, stop=stop, target=tg)
    return [(em, side, xm, why)]


def r_cam_brk(a, lv, ctx=None):
    o0 = a["o"][0]
    _o, _h, _l, c = RIT.tf_bars(a, 5)

    def test(k):
        pc = o0 if k == 0 else c[k - 1]
        if c[k] > lv["H4"] and pc <= lv["H4"]:
            return 1
        if c[k] < lv["L4"] and pc >= lv["L4"]:
            return -1
        return 0
    k, side = _first_signal(c, 0, 56, test)
    if not side:
        return []
    em = (k + 1) * 5
    xm, why = walk_exit(a, em, side, stop=lv["H3"] if side > 0 else lv["L3"])
    return [(em, side, xm, why)]


def r_cam_rev(a, lv, ctx=None):
    o0 = a["o"][0]
    if not lv["L3"] < o0 < lv["H3"]:
        return []
    _o, h, l, c = RIT.tf_bars(a, 5)
    k, side = _first_signal(c, 0, 56, lambda k: -1 if (h[k] >= lv["H3"] and c[k] < lv["H3"]) else
                            (1 if (l[k] <= lv["L3"] and c[k] > lv["L3"]) else 0))
    if not side or side * (c[k] - lv["C"]) >= 0:
        return []
    em = (k + 1) * 5
    xm, why = walk_exit(a, em, side, stop=lv["L4"] if side > 0 else lv["H4"], target=lv["C"])
    return [(em, side, xm, why)]


def r_piv(a, lv, ctx=None):
    o0 = a["o"][0]
    _o, _h, _l, c = RIT.tf_bars(a, 15)

    def test(k):
        pc = o0 if k == 0 else c[k - 1]
        if c[k] > lv["R1"] and pc <= lv["R1"]:
            return 1
        if c[k] < lv["S1"] and pc >= lv["S1"]:
            return -1
        return 0
    k, side = _first_signal(c, 0, 14, test)
    if not side:
        return []
    tg = lv["R2"] if side > 0 else lv["S2"]
    if side * (c[k] - tg) >= 0:
        return []
    em = (k + 1) * 15
    xm, why = walk_exit(a, em, side, stop=lv["P"], target=tg)
    return [(em, side, xm, why)]


def bars15(a, prevs):
    """15-minute (o, h, l, c) of the previous sessions (oldest first) + today, and today's first index."""
    ps = [RIT.tf_bars(p, 15) for p in prevs]
    t = RIT.tf_bars(a, 15)
    o, h, l, c = (np.concatenate([x[i] for x in ps] + [t[i]]) for i in range(4))
    return o, h, l, c, sum(len(x[0]) for x in ps)


def adx(h, l, c, n=14):
    """Wilder ADX(n); NaN until 2n bars."""
    N = len(c)
    out = np.full(N, np.nan)
    if N <= 2 * n:
        return out
    pc = np.concatenate([[c[0]], c[:-1]])
    tr = np.maximum(h - l, np.maximum(np.abs(h - pc), np.abs(l - pc)))
    up = np.concatenate([[0.0], h[1:] - h[:-1]])
    dn = np.concatenate([[0.0], l[:-1] - l[1:]])
    pdm = np.where((up > dn) & (up > 0), up, 0.0)
    mdm = np.where((dn > up) & (dn > 0), dn, 0.0)
    atr_, p_, m_ = tr[1:n + 1].sum(), pdm[1:n + 1].sum(), mdm[1:n + 1].sum()
    dx = np.full(N, np.nan)
    for i in range(n, N):
        if i > n:
            atr_ = atr_ - atr_ / n + tr[i]
            p_ = p_ - p_ / n + pdm[i]
            m_ = m_ - m_ / n + mdm[i]
        pdi, mdi = (100 * p_ / atr_, 100 * m_ / atr_) if atr_ > 0 else (0.0, 0.0)
        dx[i] = 100 * abs(pdi - mdi) / (pdi + mdi) if pdi + mdi > 0 else 0.0
    v = np.nanmean(dx[n:2 * n])
    out[2 * n - 1] = v
    for i in range(2 * n, N):
        v = (v * (n - 1) + dx[i]) / n
        out[i] = v
    return out


def _sar_events(a, raw, off, adx_ok=None):
    """Stop-and-reverse book from per-bar raw signals (+1 / -1 / 0) of the concatenated 15-minute bars: a signal at a
    completed bar i of today acts at minute (i - off + 1) x 15. Without adx_ok: a signal opposite to the position
    reverses it; with adx_ok: every signal closes the position and opens one only where adx_ok[i]."""
    out, pos, em = [], 0, None
    for i in range(off, len(raw)):
        s = int(raw[i])
        if not s:
            continue
        m = (i - off + 1) * 15
        if m >= TX:
            break
        if adx_ok is None:
            if s == pos:
                continue
            if pos:
                out.append((em, pos, m, "reverse"))
                pos, em = 0, None
            if m <= ENTRY_LAST:
                pos, em = s, m
        else:
            if pos and s != pos:
                out.append((em, pos, m, "cross"))
                pos, em = 0, None
            if not pos and adx_ok[i] and m <= ENTRY_LAST:
                pos, em = s, m
    if pos:
        out.append((em, pos, TX, "time"))
    return out


def r_ema_adx(a, lv, ctx):
    o, h, l, c, off = bars15(a, ctx["prevs"])
    e = np.sign(RIT.ema(c, 9) - RIT.ema(c, 21))
    ep = np.concatenate([[0.0], e[:-1]])
    raw = np.where((e != ep) & (ep != 0) & (e != 0), e, 0.0)
    ad = adx(h, l, c)
    return _sar_events(a, raw, off, adx_ok=np.nan_to_num(ad, nan=0.0) > 25)


def r_macdh(a, lv, ctx):
    o, h, l, c, off = bars15(a, ctx["prevs"])
    mc = RIT.ema(c, 12) - RIT.ema(c, 26)
    hs = mc - RIT.ema(mc, 9)
    raw = np.zeros(len(c))
    for i in range(max(2, 35), len(c)):
        if hs[i] < 0 and hs[i] > hs[i - 1] and hs[i - 1] <= hs[i - 2]:
            raw[i] = 1
        elif hs[i] > 0 and hs[i] < hs[i - 1] and hs[i - 1] >= hs[i - 2]:
            raw[i] = -1
    return _sar_events(a, raw, off)


def r_rsi_div(a, lv, ctx):
    o, h, l, c, off = bars15(a, ctx["prevs"])
    r = RIT.rsi(c, 14)
    out, flat = [], 0
    for i in range(max(off, 21), len(c)):
        em = (i - off + 1) * 15
        if em > ENTRY_LAST or em < flat or not c[i] == c[i] or not r[i] == r[i]:
            continue
        lo, hi = i - 20, i - 2
        side = 0
        j = lo + int(np.nanargmin(l[lo:hi]))
        if l[i] < l[j] and r[j] == r[j] and r[i] > r[j] and r[j] < 30 and c[i] > o[i]:
            side, ext = 1, l[i]
        else:
            j = lo + int(np.nanargmax(h[lo:hi]))
            if h[i] > h[j] and r[j] == r[j] and r[i] < r[j] and r[j] > 70 and c[i] < o[i]:
                side, ext = -1, h[i]
        if not side:
            continue
        px = a["o"][em]
        if not px == px or side * (px - ext) <= 0:
            continue
        xm, why = walk_exit(a, em, side, stop=ext, target=px + 2 * (px - ext))
        out.append((em, side, xm, why))
        flat = xm
    return out


IDX_FNS = {"CPR_BRK": r_cpr_brk, "CPR_BRK_N": r_cpr_brk_n, "CPR_REV": r_cpr_rev, "CAM_BRK": r_cam_brk,
           "CAM_REV": r_cam_rev, "PIV_R1S1": r_piv, "EMA_ADX": r_ema_adx, "MACDH": r_macdh, "RSI_DIV": r_rsi_div}


def fut_fill(a, m, side, entering):
    """Index future fill at minute m's open (+- FUT_SLIP); a missing open at an exit -> the next open, else the last
    close; a missing open at an entry -> None (no trade)."""
    px = a["o"][m] if m < E.NMIN else float("nan")
    if not px == px:
        if entering:
            return None
        nx = a["o"][m:]
        ok = nx[~np.isnan(nx)]
        if len(ok):
            px = float(ok[0])
        else:
            cc = a["c"][~np.isnan(a["c"])]
            px = float(cc[-1])
    sgn = side if entering else -side
    return float(px) * (1 + sgn * FUT_SLIP)


def idx_day_trades(sym, day, a, evs):
    """[(em, side, xm, why)] -> one merged trade row for the day (or None)."""
    lot = E.lot_size(sym, date.fromisoformat(day))
    net = gross = cost = 0.0
    n = 0
    for em, side, xm, why in evs:
        ef = fut_fill(a, em, side, True)
        if ef is None:
            continue
        xf = fut_fill(a, xm, side, False)
        g = side * (xf - ef) * lot
        buy, sell = (ef, xf) if side > 0 else (xf, ef)
        c_ = costs.round_trip_cost(buy * lot, sell * lot, "future")
        gross += g
        cost += c_
        n += 1
    if not n:
        return None
    return {"symbol": sym, "entry_date": day, "exit_date": day, "net": round(gross - cost, 2),
            "gross": round(gross, 2), "cost": round(cost, 2), "qty": lot, "n_sub": n}


def run_idx(data_dir: str, sym: str):
    days, bars = load_index_bars(data_dir, sym)
    widths, sessions = {}, []
    trades = {v: [] for v in IDX_RULES}
    for i, d in enumerate(days):
        if i < WARM_SESS:
            continue
        a = bars[d]
        lv = levels(*daily_hlc(bars[days[i - 1]]))
        widths[days[i - 1]] = lv["width"]
        wl = [widths[x] for x in days[:i - 1] if x in widths]
        ctx = {"prevs": [bars[x] for x in days[i - WARM_SESS:i]], "wpct": A2.pct_rank(wl, lv["width"])}
        sessions.append(d)
        for v in IDX_RULES:
            try:
                evs = IDX_FNS[v](a, lv, ctx)
            except (IndexError, ValueError):
                evs = []
            r = idx_day_trades(sym, d, a, evs)
            if r is not None:
                r["variant"] = v
                trades[v].append(r)
    return sessions, trades


# ======================================================================================================= C. SWING
def wilder_rsi(x, n):
    """Wilder RSI(n) along the last axis (rows independent); NaN until n diffs."""
    d = np.diff(x, axis=-1, prepend=np.nan)
    up, dn = np.clip(np.nan_to_num(d), 0, None), np.clip(-np.nan_to_num(d), 0, None)
    au, ad = np.full_like(x, np.nan), np.full_like(x, np.nan)
    T = x.shape[-1]
    if T <= n:
        return au
    au[..., n] = up[..., 1:n + 1].mean(-1)
    ad[..., n] = dn[..., 1:n + 1].mean(-1)
    for j in range(n + 1, T):
        au[..., j] = (au[..., j - 1] * (n - 1) + up[..., j]) / n
        ad[..., j] = (ad[..., j - 1] * (n - 1) + dn[..., j]) / n
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(ad == 0, 100.0, 100 - 100 / (1 + au / ad))


def connors_rsi(c):
    T = c.shape[-1]
    streak = np.zeros_like(c)
    for j in range(1, T):
        up, dn = c[:, j] > c[:, j - 1], c[:, j] < c[:, j - 1]
        streak[:, j] = np.where(up, np.maximum(streak[:, j - 1], 0) + 1,
                                np.where(dn, np.minimum(streak[:, j - 1], 0) - 1, 0))
    roc = c / RS.shift(c) - 1
    pr = np.full_like(c, np.nan)
    for j in range(101, T):
        w = roc[:, j - 100:j]
        with np.errstate(invalid="ignore"):
            pr[:, j] = 100 * np.nanmean(w < roc[:, j:j + 1], axis=1)
    return (wilder_rsi(c, 3) + wilder_rsi(streak, 2) + pr) / 3


def _walk(bk, sig, ok_mkt, A_, exit_fn, max_hold, stop=None):
    """regular_swing.run_rule's walk: signal on close j -> entry at open j+1; stop (intraday from the entry day, fill
    min(open, stop) after the entry day); exit_fn(i, j0, k) True on close k -> exit at the open of k+1."""
    o, l = A_["o"], A_["l"]
    S, T = o.shape
    for i in range(S):
        j = RS.WARM
        while j < T - 1:
            if not sig[i, j] or not ok_mkt[j + 1] or np.isnan(o[i, j + 1]):
                j += 1
                continue
            j0 = j + 1
            p0 = o[i, j0]
            st = stop(i, j, p0) if stop else None
            if st is not None and not st == st:
                st = None
            done = False
            k = j0
            for k in range(j0, min(T, j0 + max_hold + 1)):
                if np.isnan(o[i, k]):
                    continue
                if st is not None and l[i, k] <= st:
                    bk.close(i, j0, p0, k, min(o[i, k], st) if k > j0 else min(p0, st))
                    done = True
                    break
                if k - j0 >= max_hold or (exit_fn and exit_fn(i, j0, k)):
                    if k + 1 < T and not np.isnan(o[i, k + 1]):
                        bk.close(i, j0, p0, k + 1, o[i, k + 1])
                        k += 1
                    done = True
                    break
            j = (k if done else T)
    return bk.trades


def market_ok(N, T, mkt):
    ok = np.ones(T, bool)
    if mkt:
        ns = RS.sma(N["c"], 200)
        ok[1:] = (N["c"] > ns)[:-1]
    return ok


def swing_signals(rule, A_):
    """-> (signal matrix on closes, exit_fn, max_hold, stop) for the stock rules (DUALMOM: None)."""
    o, h, l, c, v = (A_[k] for k in "ohlcv")
    with np.errstate(invalid="ignore", divide="ignore"):
        s50, s150, s200 = RS.sma(c, 50), RS.sma(c, 150), RS.sma(c, 200)
        v50 = RS.shift(RS.sma(v, 50))
        if rule in ("MINERVINI", "VCP"):
            lo252, hi252 = RS.rolling(l, 252, np.nanmin), RS.rolling(h, 252, np.nanmax)
            tt = ((c > s150) & (s150 > s200) & (s200 > RS.shift(s200, 21)) & (s50 > s150) & (c > s50)
                  & (c >= 1.3 * lo252) & (c >= 0.75 * hi252))
            if rule == "MINERVINI":
                hh20 = RS.shift(RS.rolling(h, 20, np.nanmax))
                sig = tt & (c > hh20) & (v >= 1.5 * v50)
                return sig, (lambda i, j0, k: c[i, k] < s50[i, k]), 10 ** 6, (lambda i, j, p0: p0 * 0.92)
            hi10, lo10 = RS.rolling(h, 10, np.nanmax), RS.rolling(l, 10, np.nanmin)
            w = hi10 / lo10 - 1
            w1, w2, w3 = RS.shift(w, 21), RS.shift(w, 11), RS.shift(w, 1)
            dry = RS.shift(RS.sma(v, 10)) < v50
            piv, plo = RS.shift(hi10), RS.shift(lo10)
            sig = tt & (w1 > w2) & (w2 > w3) & (w3 < 0.10) & dry & (c > piv)
            return sig, (lambda i, j0, k: c[i, k] < s50[i, k]), 10 ** 6, (lambda i, j, p0: plo[i, j])
        if rule == "WEINSTEIN":
            hc50 = RS.shift(RS.rolling(c, 50, np.nanmax))
            sig = (c > s150) & (s150 > RS.shift(s150, 20)) & (c > hc50) & (v >= 2 * v50)
            return sig, (lambda i, j0, k: c[i, k] < s150[i, k]), 10 ** 6, None
        if rule == "CRSI":
            cr = connors_rsi(c)
            sig = (cr < 10) & (c > s200)
            return sig, (lambda i, j0, k: cr[i, k] > 70), 10, None
    raise ValueError(rule)


def run_swing_rule(rule, days, syms, A_, N, mkt):
    T = len(days)
    ok = market_ok(N, T, mkt)
    bk = RS.Book(days, syms, A_)
    if rule == "DUALMOM":
        c, o = A_["c"], A_["o"]
        firsts = [j for j in range(RS.WARM, T) if days[j][:7] != days[j - 1][:7]]
        for a, b in zip(firsts, firsts[1:]):
            if not ok[a]:
                continue
            with np.errstate(invalid="ignore", divide="ignore"):
                mom = c[:, a - 22] / c[:, a - 253] - 1
                ab = c[:, a - 1] / c[:, a - 253] - 1
            bad = np.isnan(mom) | np.isnan(ab) | (ab <= RF_12M) | np.isnan(o[:, a]) | np.isnan(o[:, b])
            mom = np.where(bad, -np.inf, mom)
            for i in np.argsort(-mom)[:10]:
                if mom[i] > -np.inf:
                    bk.close(int(i), a, o[i, a], b, o[i, b])
        return bk.trades
    sig, ex, mh, stop = swing_signals(rule, A_)
    return _walk(bk, sig, ok, A_, ex, mh, stop)


def nifty_tom(days, syms, A_, N):
    nb = RS.Book(days, syms, A_, kind="future")
    no = N["o"]
    T = len(days)
    for j in range(RS.WARM, T - 4):
        if days[j][:7] != days[j + 1][:7]:
            nb.close(None, j, no[j], j + 4, no[j + 4], qty=E.lot_size("NIFTY", date.fromisoformat(days[j])))
    return nb.trades


SWING_VARIANTS = tuple(r + s for r in SWING_RULES for s in ("", "_MKT")) + ("NIFTY_TOM",)
N_STUDY = 2 * len(OPT_VARIANTS) + 2 * len(IDX_RULES) + len(SWING_VARIANTS)


# =================================================================================================== judge / main
def year_ok(trades) -> bool:
    by = {}
    for t in trades:
        by[t["entry_date"][:4]] = by.get(t["entry_date"][:4], 0.0) + t["net"]
    return bool(by) and sum(v > 0 for v in by.values()) >= len(by) / 2


def _var_sr(trades, sessions):
    srs = []
    for ts in trades.values():
        _xs, mu, sd = RO._daily_sr(ts, sessions)
        srs.append(mu / sd if sd else 0.0)
    m = sum(srs) / len(srs)
    return max(sum((x - m) ** 2 for x in srs) / (len(srs) - 1), 1e-6)


def judge_all(trades, sessions, refs=None):
    RO.N_LAB, RO.N_STUDY = N_LAB, N_STUDY           # the shared judge reads these
    vs = _var_sr(trades, sessions)
    res = []
    for v, ts in trades.items():
        r = RO.judge(v, ts, sessions, vs)
        r["years_ok"] = year_ok(ts)
        r["subtrades"] = sum(t.get("n_sub", 1) for t in ts)
        add = bool(r["screen"] and r["final_ok"] and r["years_ok"])
        if refs is not None:
            r["corr"] = {k: R2.corr(ts, rt, sessions) for k, rt in refs.items()}
            cs = list(r["corr"].values())
            r["same_bet"] = any(c is None for c in cs) or max(cs) >= CORR_MAX
            add = add and not r["same_bet"]
        r["add"] = add
        res.append(r)
    return vs, res


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    out, syms = None, ["NIFTY", "BANKNIFTY"]
    if "--out" in argv:
        i = argv.index("--out")
        out = argv[i + 1]
        del argv[i:i + 2]
    if "--sym" in argv:
        i = argv.index("--sym")
        syms = [argv[i + 1]]
        del argv[i:i + 2]
    part = argv[0]
    rep = {"n_trials": N_LAB + N_STUDY, "part": part, "symbols": {}}
    keep = {}
    if part in ("opt", "idx"):
        vix = A.load_vix(argv[2]) if part == "opt" else None
        for sym in syms:
            if part == "opt":
                sessions, trades, ref = run_opt(argv[1], sym, vix)
                vs, res = judge_all(trades, sessions, ref)
                extra = {"ref": {k: {"trades": len(t), "net": round(sum(x["net"] for x in t), 2)}
                                 for k, t in ref.items()}}
            else:
                sessions, trades = run_idx(argv[1], sym)
                vs, res = judge_all(trades, sessions)
                extra = {}
            rep["symbols"][sym] = {"sessions": len(sessions), "first": sessions[0], "last": sessions[-1],
                                   "var_sr": vs, "results": res, **extra,
                                   "add": [r["id"] for r in res if r["add"]],
                                   "proven": [r["id"] for r in res if r["proven"]],
                                   "losers": [r["id"] for r in res if r["net"] <= 0]}
            keep[sym] = {r["id"]: trades[r["id"]] for r in res if r["screen"]}
    elif part == "swing":
        days, syms_, A_, N = RS.load(argv[1])
        sessions = days[RS.WARM:]
        ad = {}
        for rule in SWING_RULES:
            for mkt in (False, True):
                vid = rule + ("_MKT" if mkt else "")
                ad[vid] = RS.excess(run_swing_rule(rule, days, syms_, A_, N, mkt), A_, rule)
                print(vid, len(ad[vid]), file=sys.stderr, flush=True)
        ad["NIFTY_TOM"] = nifty_tom(days, syms_, A_, N)
        vs, res = judge_all(ad, sessions)
        for r in res:
            r["net_raw"] = round(sum(t.get("net_raw", t["net"]) for t in ad[r["id"]]), 2)
        rep.update({"sessions": len(sessions), "first": sessions[0], "last": sessions[-1], "symbols": len(syms_),
                    "var_sr": vs, "results": res, "add": [r["id"] for r in res if r["add"]],
                    "proven": [r["id"] for r in res if r["proven"]]})
        keep = {r["id"]: ad[r["id"]] for r in res if r["screen"]}
    else:
        raise SystemExit("part must be opt | idx | swing")
    print(json.dumps(rep, indent=1, default=str))
    if out:
        with open(out, "w") as f:
            json.dump({"report": rep, "trades": keep}, f, default=str)
    return 0


if __name__ == "__main__":
    sys.exit(main())
