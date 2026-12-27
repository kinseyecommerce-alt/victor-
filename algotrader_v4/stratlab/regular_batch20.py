"""
stratlab/regular_batch20.py - regular batch 20 (owner's request 27 Dec 2026: "Find option selling strategies"): NIFTY
option selling that uses TWO expiries - calendar, double-calendar and diagonal spreads, selling next week's options
instead of the expiring ones, and the price of this week's straddle against next week's as a signal - on REAL 1-minute
option prices. Research only: nothing here trades.

WHY     Every earlier option study (regular_options .. regular_batch19) read ONE expiry, the front one. The vendor's files
        also hold the NEXT expiry during its last sessions, so on most sessions two expiries have real prices. That is new
        information (the term structure) and a set of well-known selling structures no study has tested: the calendar
        ("sell this week, buy next week": AlgoTest's and Zerodha Varsity's calendar-spread pages, Tradetron's public
        "weekly calendar"), the double calendar and the double diagonal (brokers' strategy guides), and "trade next
        week's contract on expiry day". Rules only; no published result was used.
DATA    regular_opt_engine's NIFTY files (Hugging Face thetrademarkk/india-index-options-1m, CC-BY-NC-4.0, not committed)
        and India VIX daily closes from Yahoo (only for PDIAG_K2's strikes; the file regular_batch9 used). Sessions and
        cycles are regular_batch9's: a session has >= 300 index bars; a cycle = the sessions after the previous expiry up
        to its own. F = the FRONT expiry (the first on or after the session, the engine's rule); N = the NEXT expiry, the
        one after F. Strikes within 40 steps of the 09:15 open are loaded (the engine's default 16 would lose a held leg
        after a large move); the reference rules run on the engine's own view (front legs, 16 steps).
COUNTS  (--data-check, run before freezing; no trade was priced) 1,254 sessions 2021-05-24 .. 2026-07-02, DISCOVERY the
        first 877, FINAL from 2024-12-11; 263 cycles, 260 with their expiry session; 8 sessions have no front-expiry row.
        N has bars on 937 sessions (701 DISCOVERY / 236 FINAL): the vendor's later files start nearer their own expiry, so
        in FINAL N is mostly there on the last one or two sessions of a cycle only. Sessions / cycles on which every leg
        of a rule has its entry bar, all (DISCOVERY / FINAL): XCAL, XCAL_SL50, NW_STR 257 (183 / 74); XDCAL, XDIAG 256
        (183 / 73); CAL 920 (698 / 222); PCAL_K1, ON_CAL_T1 253 (183 / 70); PCAL_K2, PCAL_K2_T1 223 (183 / 40); PDIAG_K2
        212 (175 / 37). R exists on 926 sessions; decided on 828: rich 417 (320 / 97), cheap 411 (297 / 114); sessions
        with R by calendar days to F's expiry: 0: 257, 1: 240, 2: 211, 3: 200, others 18.
PRE-REGISTERED (fixed in this file and committed before any result was computed; do not tune to results).
  k0 = the ATM strike: the index close of the bar before the entry minute, to the nearest 50; s = that close.
  "calendar" = SHORT the F call and put at k0, LONG the N call and put at k0. Every rule is all legs or nothing.
  A. on F's expiry session, in 09:20, out 15:15:
     XCAL-exp          calendar, no stop
     XCAL_SL50-exp     calendar; each short leg is bought back at +50 % of its entry price (the lab's 09:20 straddle
                       stop), the long legs stay to 15:15
     XDCAL-exp         double calendar: short the F call at the first strike >= s x 1.005 and the F put <= s x 0.995
                       (regular_batch4's STRG05 strikes), long the N call and put at the SAME strikes; no stop
     XDIAG-exp         double diagonal: the same short F legs, long the N call >= s x 1.010 and the N put <= s x 0.990
                       (at least one strike beyond the short one); no stop
     NW_STR_SL50-exp   the N straddle at k0 sold instead of the expiring one, 50 % leg stops
  B. on every session with both expiries, in 09:20, out 15:15:
     CAL-all           calendar, no stop
     TSR_STR-all       the F straddle at k0 with 50 % leg stops (= STR_0920_SL50) only when the front is RICH:
                       R = (F call + put) / (N call + put) at k0, each leg's last close of 09:15 .. 09:19, is above the
                       median R of the previous 20 sessions that had the same number of calendar days to F's expiry
     TSC_STR-all       the same straddle on the other sessions with a decision (R <= that median: the front is CHEAP)
     (no decision until 20 earlier values exist; a session without R decides nothing and is not remembered)
  C. held across sessions; Kn = the session n sessions before F's expiry session; entry 10:20 as regular_batch9:
     PCAL_K2           calendar from K2 10:20 to 15:15 on the expiry session, no stop
     PCAL_K1           calendar from K1 10:20 to 15:15 on the expiry session
     PCAL_K2_T1        calendar from K2 10:20 to K1 15:15 (out the day before expiry)
     PDIAG_K2          regular_batch9's NK_K2 short strikes (F call / put at the first strike 1 sd out, sd = s x VIX / 100
                       x sqrt(calendar days to F's expiry / 365), VIX = the last close before the entry day) with LONG N
                       wings 1.5 sd out (at least one strike beyond), K2 10:20 to 15:15 on the expiry session, no stop
     ON_CAL_T1         calendar from K1 15:15 to 09:20 on the expiry session (one night)
  => N_STUDY = 13.
FILLS   A / B: regular_opt_engine.simulate, untouched (the N legs sit in the day's chain as types "CE2" / "PE2"): entry at
        the open of the entry minute -+ max(Rs 0.05, 1 %), leg stops inside the bar, exit at the open of the exit minute.
        C: regular_batch9.walk on the cycle's minute axis, the same fills (a leg without a bar at the exit minute leaves
        at its last close). Costs per leg "option". SIZE, every rule: the engine's "sell" - Rs 5 lakh of margin at 12 %
        of the index per SHORT leg; long legs add no quantity and earn no margin relief, so a hedged rule trades exactly
        the quantity of its naked twin. "Late" = the same legs filled one minute later at entry and at exit.
JUDGE   regular_options.judge, the lab's: DISCOVERY = the first 70 % of the sessions; screen = net > 0 in both of its
        halves, PF >= 1.15 and >= 150 trades; one FINAL look only for screen passers; DSR at N = 350,973 + 13.
ADD     screen; FINAL net > 0 and PF >= 1.10 on AT LEAST 60 FINAL TRADES (so PCAL_K2, PCAL_K2_T1 and PDIAG_K2, with about
        40, can pass the screen but cannot be confirmed here: they are listed as "thin FINAL"); at least half the calendar
        years positive; in FINAL also net > 0 with the haircut doubled, without its 3 best trades, and with late fills;
        and NOT THE SAME BET as a trading agent: correlation < 0.70 with every reference - per expiry cycle (nets summed
        by the front expiry of the entry session) against the eleven intraday study rules of the option agents
        (regular_batch19.references) and regular_batch9's NK_K2, NK_K3 (opt_strangle_k2 / _k3), R_NAKED and R_FRI;
        rules A and B also per session against the eleven. A correlation that cannot be computed counts as the same bet.
        Of passers correlated >= 0.70 with EACH OTHER (per cycle) only the one with the highest FINAL PF is an add.
        A passer that is the same bet as an agent is NOT an add: it is listed as a hedged twin, with its worst trade
        beside the agent rule's, for the owner to consider as a replacement - never an automatic one.
ALSO REPORTED, NEVER JUDGED: each hedged rule's front legs alone (the same trade without its N legs, same quantity), to
        show what the next-week legs cost or save; and two self-checks of the code path (this file's walker against
        regular_batch9's NK_K2; this file's 09:20 straddle against the reference STR0920_SL50-exp).
KNOWN LIMITS: N has real prices only in its last sessions (see COUNTS), so B and C trade the last sessions of each cycle
and the held rules have few FINAL trades; a last-traded price can be stale (deep in-the-money front legs at 15:15 on
expiry, far N wings); the margin relief of a hedge is not credited; the 1 % haircut is charged on the larger N premiums
as well; about 260 cycles; one vendor (non-commercial licence), one era (2021-05 to 2026-07); live, a signal seen at a
bar's close is a quote, not a print.

    cd algotrader_v4
    python -m stratlab.regular_batch20 <hf data dir> <vix yahoo.json> [--jobs 4] [--out report.json] [--data-check]
"""
from __future__ import annotations

import bisect
import json
import math
import multiprocessing as mp
import os
import shutil
import sys
import tempfile
from collections import deque
from dataclasses import replace
from datetime import date

import numpy as np

import costs
from . import protocol as P
from . import regular_adaptive as A
from . import regular_batch2 as B2
from . import regular_batch9 as B9
from . import regular_batch19 as B19
from . import regular_opt_engine as E
from . import regular_options as RO
from . import regular_options2 as R2

N_LAB = 350973
M = E.mins
NM, STEP = E.NMIN, 50
T_IN, T_OUT = M("09:20"), M("15:15")          # the intraday rules (A, B)
P_IN = M("10:20")                             # entries of the held rules (regular_batch9's clock)
N_IN, N_OUT = M("15:15"), M("09:20")          # the one-night rule
STOP = 0.50                                   # leg stop of every stopped rule
OTM_S, OTM_L = 0.005, 0.010                   # XDIAG: short / long distance from the index
Z_S, Z_L = 1.0, 1.5                           # PDIAG: short / long distance in sd (regular_batch9's naked / wing rule)
TS_HIST = 20                                  # TSR / TSC: earlier sessions in the median
WIDTH, REF_WIDTH = 40, 16                     # strikes loaded each side of the open / the engine's default
MIN_BARS = 300                                # index bars of a session (regular_batch9's rule)
FINAL_PF, CORR_MAX = 1.10, 0.70
MIN_FINAL = 60                                # FINAL trades an add needs
B9_REFS = ("NK_K2", "NK_K3", "R_NAKED", "R_FRI")
_ERR = (KeyError, IndexError, ValueError, TypeError)
_NANS = np.full(NM, np.nan)


# ------------------------------------------------------------------------------------------------------------ data
def day_k0(d) -> int:
    """The strike the engine centres the session's chain on: the 09:15 open to the nearest step."""
    o = d.spot["o"]
    s0 = o[0] if not np.isnan(o[0]) else np.nanmean(o)
    return round(s0 / E.STEP[d.sym]) * E.STEP[d.sym]


def next_of(exps) -> dict:
    """expiry -> the expiry after it (None for the last one)."""
    return {e: (exps[i + 1] if i + 1 < len(exps) else None) for i, e in enumerate(exps)}


def front_view(d, width=REF_WIDTH):
    """The Day exactly as regular_opt_engine.iter_days yields it at its default width: front-expiry legs only, strikes
    within `width` steps of the open. The reference rules run on it, so their numbers are the earlier studies' own."""
    k0, w = day_k0(d), width * E.STEP[d.sym]
    return replace(d, chain={(k, t): a for (k, t), a in d.chain.items() if t in ("CE", "PE") and abs(k - k0) <= w})


def index_sessions(data_dir, sym="NIFTY"):
    """({day: the index's minute arrays}, the sessions with >= MIN_BARS index bars) - regular_batch9's session rule."""
    import pandas as pd
    ix = pd.read_parquet(os.path.join(data_dir, "index", f"{sym}.parquet")).drop_duplicates(subset=["timestamp"])
    ix["m"] = E.minute_of(ix.timestamp)
    spot = {d: E._arrays(g) for d, g in ix.groupby("trading_day")}
    return spot, sorted(d for d, a in spot.items() if np.isfinite(a["c"]).sum() >= MIN_BARS)


def iter_cycles(data_dir, sym="NIFTY", width=WIDTH, part=None):
    """(front expiry, next expiry or None, [Day, ...], {days the engine has}) per expiry cycle, oldest first. A cycle is
    regular_batch9's: the sessions (>= MIN_BARS index bars) after the previous expiry up to its own. Each session is the
    engine's own Day or, when the front file has no row for it, a Day with an empty chain; the NEXT expiry's bars are
    added to every chain under the types "CE2" / "PE2" (same strike window). part = (i, n): the i-th of n contiguous
    groups of expiries (regular_batch19._part) through a temporary directory of links; all parts together are the run."""
    import pandas as pd
    root = os.path.abspath(data_dir)
    odir = os.path.join(root, "options", sym)
    exps = sorted(f[:-8] for f in os.listdir(odir) if f.endswith(".parquet"))
    skip, mine = B19._part(exps, part)
    nxt = next_of(exps)
    before = {e: (exps[i - 1] if i else "") for i, e in enumerate(exps)}
    spot, sess = index_sessions(root, sym)
    src = root
    if part is not None:
        src = tempfile.mkdtemp(prefix="rb20_")
        os.symlink(os.path.join(root, "index"), os.path.join(src, "index"))
        os.makedirs(os.path.join(src, "options", sym))
        for e in ([skip] if skip else []) + mine:
            os.symlink(os.path.join(odir, e + ".parquet"), os.path.join(src, "options", sym, e + ".parquet"))
    step = E.STEP[sym]
    try:
        stream = E.iter_days(src, sym, width)
        d = next(stream, None)
        for e in mine:
            got = {}
            while d is not None and d.expiry <= e:
                if d.expiry == e:
                    got[d.day] = d
                d = next(stream, None)
            names = [x for x in sess if before[e] < x <= e]
            if not names:
                continue
            rows = {}
            if nxt[e] is not None:
                f = pd.read_parquet(os.path.join(odir, nxt[e] + ".parquet"),
                                    columns=["timestamp", "open", "high", "low", "close", "trading_day", "strike",
                                             "option_type"])
                f = f[f.trading_day.isin(names)].drop_duplicates(subset=["timestamp", "strike", "option_type"])
                f["m"] = E.minute_of(f.timestamp)
                rows = {k: g for k, g in f.groupby("trading_day")}
            days = []
            for x in names:
                day = got.get(x)
                if day is None:
                    day = E.Day(sym, x, e, (date.fromisoformat(e) - date.fromisoformat(x)).days, spot[x], {})
                g = rows.get(x)
                if g is not None:
                    k0 = day_k0(day)
                    g = g[(g.strike >= k0 - width * step) & (g.strike <= k0 + width * step)]
                    for (k, t), gg in g.groupby(["strike", "option_type"]):
                        day.chain[(int(k), t + "2")] = E._arrays(gg)
                days.append(day)
            yield e, nxt[e], days, {x for x in names if x in got}
    finally:
        if src != root:
            shutil.rmtree(src, ignore_errors=True)


def vix_reader(vix: dict):
    """day -> the last India VIX close before it (None without one)."""
    vd = sorted(vix)

    def before(day):
        j = bisect.bisect_left(vd, day)
        return vix[vd[j - 1]] if j else None
    return before


# ------------------------------------------------------------------------------------- A, B: intraday plans (the engine)
def _cal(k, stop=None):
    return [E.Leg(k, "CE", -1, stop=stop), E.Leg(k, "PE", -1, stop=stop), E.Leg(k, "CE2", 1), E.Leg(k, "PE2", 1)]


def p_cal(day):
    return E.Plan(T_IN, T_OUT, _cal(E.atm(day, T_IN)))


def p_cal_sl(day):
    return E.Plan(T_IN, T_OUT, _cal(E.atm(day, T_IN), STOP))


def p_xdcal(day):
    c, p = B2._pct_strikes(day, T_IN, OTM_S)                       # = regular_batch4's STRG05 strikes
    return E.Plan(T_IN, T_OUT, [E.Leg(c, "CE", -1), E.Leg(p, "PE", -1), E.Leg(c, "CE2", 1), E.Leg(p, "PE2", 1)])


def p_xdiag(day):
    c, p = B2._pct_strikes(day, T_IN, OTM_S)
    wc, wp = B2._pct_strikes(day, T_IN, OTM_L)
    return E.Plan(T_IN, T_OUT, [E.Leg(c, "CE", -1), E.Leg(p, "PE", -1), E.Leg(max(wc, c + STEP), "CE2", 1),
                                E.Leg(min(wp, p - STEP), "PE2", 1)])


def p_nw_str(day):
    k = E.atm(day, T_IN)
    return E.Plan(T_IN, T_OUT, [E.Leg(k, "CE2", -1, stop=STOP), E.Leg(k, "PE2", -1, stop=STOP)])


def p_str(day):
    """The F straddle at 09:20 with 50 % leg stops (regular_options' STR_0920_SL50): the trade TSR / TSC choose days for."""
    k = E.atm(day, T_IN)
    return E.Plan(T_IN, T_OUT, [E.Leg(k, "CE", -1, stop=STOP), E.Leg(k, "PE", -1, stop=STOP)])


INTRA = {"XCAL-exp": (p_cal, "exp"), "XCAL_SL50-exp": (p_cal_sl, "exp"), "XDCAL-exp": (p_xdcal, "exp"),
         "XDIAG-exp": (p_xdiag, "exp"), "NW_STR_SL50-exp": (p_nw_str, "exp"), "CAL-all": (p_cal, "all")}
TS = ("TSR_STR-all", "TSC_STR-all")
CAND = "STR-cand"                              # the straddle of every session with R; split into TS by ts_split


def plan_of(fn, day):
    try:
        return fn(day)
    except _ERR:
        return None


def run_plan(day, plan, lag=0, mult=1.0, only_front=False):
    """regular_opt_engine.simulate of the plan, filled `lag` minutes later (the same legs), at `mult` x the haircut;
    only_front = without its next-expiry legs. None: no plan, no leg left, or a leg without an entry bar."""
    if plan is None:
        return None
    legs = [lg for lg in plan.legs if not (only_front and lg.typ.endswith("2"))]
    if not legs:
        return None
    p = replace(plan, entry=plan.entry + lag, exit=plan.exit + lag, legs=legs)
    if mult == 1.0:
        return E.simulate(day, p)
    with B19.haircut_x(mult):
        return E.simulate(day, p)


def _last(a, m):
    """The last close among the leg's bars before minute m (None without one)."""
    c = a["c"][:m]
    c = c[np.isfinite(c)]
    return float(c[-1]) if len(c) else None


def ts_ratio(day, m=T_IN):
    """R = (F call + put) / (N call + put) at the ATM strike, from each leg's last close before minute m; None when a leg
    has none (or the index has no bar)."""
    try:
        k = E.atm(day, m)
    except _ERR:
        return None
    px = []
    for t in ("CE", "PE", "CE2", "PE2"):
        a = day.chain.get((k, t))
        p = None if a is None else _last(a, m)
        if p is None or not p > 0:
            return None
        px.append(p)
    return (px[0] + px[1]) / (px[2] + px[3])


def ts_split(rows):
    """rows = [(day, calendar days to F's expiry, R or None)] in session order -> {day: "TSR_STR-all" | "TSC_STR-all"} for
    the sessions with a decision: R against the median of the previous TS_HIST sessions' R at the same days to expiry."""
    hist, out = {}, {}
    for day, dte, r in rows:
        if r is None:
            continue
        h = hist.setdefault(dte, deque(maxlen=TS_HIST))
        if len(h) == TS_HIST:
            out[day] = TS[0] if r > float(np.median(h)) else TS[1]
        h.append(r)
    return out


# ----------------------------------------------------------------------------------- C: held rules (the cycle's axis)
#        rule: (entry K, entry minute, exit K, exit minute, legs)
POS = {"PCAL_K2": (2, P_IN, 0, T_OUT, "cal"), "PCAL_K1": (1, P_IN, 0, T_OUT, "cal"),
       "PCAL_K2_T1": (2, P_IN, 1, T_OUT, "cal"), "PDIAG_K2": (2, P_IN, 0, T_OUT, "diag"),
       "ON_CAL_T1": (1, N_IN, 0, N_OUT, "cal")}
VARIANTS = (*INTRA, *TS, *POS)
N_STUDY = len(VARIANTS)
HEDGED = ("XCAL-exp", "XCAL_SL50-exp", "XDCAL-exp", "XDIAG-exp", "CAL-all", *POS)      # rules with next-expiry LONG legs


def qty(n_short, s, d) -> int:
    """The engine's "sell" size: Rs 5 lakh of margin at 12 % of the index per short leg; long legs add nothing."""
    lot = E.lot_size("NIFTY", d)
    lots = int(E.SELL_MARGIN_RS // (max(1, n_short) * E.NAKED_MARGIN_PCT * s * lot))
    return min(max(1, lots) * lot, (E.MAX_UNITS["NIFTY"] // lot) * lot)


def cal_legs(k):
    return [(k, "CE", -1), (k, "PE", -1), (k, "CE2", 1), (k, "PE2", 1)]


def diag_legs(s, sd):
    c, p = B9.up(s + Z_S * sd), B9.down(s - Z_S * sd)                 # = regular_batch9.legs_of("naked", s, sd)
    return [(c, "CE", -1), (p, "PE", -1), (max(B9.up(s + Z_L * sd), c + STEP), "CE2", 1),
            (min(B9.down(s - Z_L * sd), p - STEP), "PE2", 1)]


def _axis(days, k, typ, key):
    return np.concatenate([d.chain[(k, typ)][key] if (k, typ) in d.chain else _NANS for d in days])


def hold(days, expiry, a, m0, b, m1, legs, s, lag=0, mult=1.0, only_front=False, stop=None):
    """One trade held from minute m0 of session a to minute m1 of session b of the cycle (regular_batch9.walk and its
    bookkeeping): entry at the bar's open, every leg needs that bar; exit at the open of the exit bar or, without one, the
    leg's last close; haircut `mult` x max(Rs 0.05, 1 %) per fill; costs per leg. stop: regular_batch9's combined stop
    (a loss of stop x the credit on 1-minute closes, out at the next open; credit structures only)."""
    legs = [x for x in legs if not (only_front and x[1].endswith("2"))]
    if not legs:
        return None
    o, c = (np.stack([_axis(days, k, t, key) for k, t, _sd in legs]) for key in "oc")
    side = np.array([sd for _k, _t, sd in legs], float)
    w = B9.walk(o, c, side, a * NM + m0 + lag, b * NM + m1 + lag, stop)
    if w is None or (stop is not None and -float(np.dot(side, w[0])) <= 0):
        return None
    ent, out, x = w
    q = qty(int((side < 0).sum()), s, date.fromisoformat(days[a].day))
    gross = cost = 0.0
    for sg, p0, p1 in zip(side, ent, out):
        e, z = max(p0 + sg * mult * E.haircut(p0), 0.0), max(p1 - sg * mult * E.haircut(p1), 0.0)
        buy, sell = (e, z) if sg > 0 else (z, e)
        gross += (sell - buy) * q
        cost += costs.round_trip_cost(buy * q, sell * q, "option")
    return {"symbol": "NIFTY", "entry_date": days[a].day, "exit_date": days[x // NM].day, "expiry": expiry,
            "net": round(gross - cost, 2), "gross": round(gross, 2), "cost": round(cost, 2), "qty": q,
            "legs": [list(x) for x in legs], "reason": "time" if x == b * NM + m1 + lag else "comb_stop"}


def pos_spec(name, days, expiry, vix_of):
    """(a, m0, b, m1, legs, s) of the cycle's one trade of a held rule; None for a cycle without its expiry session, too
    short for the rule, without an index bar before the entry minute or (PDIAG) without a VIX close."""
    ka, m0, kb, m1, kind = POS[name]
    last = len(days) - 1
    if not days or days[-1].day != expiry or last - ka < 0:
        return None
    a, b = last - ka, last - kb
    s = float(days[a].spot["c"][m0 - 1])
    if not s == s:
        return None
    if kind == "cal":
        return a, m0, b, m1, cal_legs(int(round(s / STEP) * STEP)), s
    v = vix_of(days[a].day)
    if v is None:
        return None
    dte = max((date.fromisoformat(expiry) - date.fromisoformat(days[a].day)).days, 0)
    return a, m0, b, m1, diag_legs(s, s * v / 100 * math.sqrt(dte / 365)), s


def pos_trade(name, days, expiry, vix_of, lag=0, mult=1.0, only_front=False):
    sp = pos_spec(name, days, expiry, vix_of)
    if sp is None:
        return None
    a, m0, b, m1, legs, s = sp
    return hold(days, expiry, a, m0, b, m1, legs, s, lag, mult, only_front)


def chk_nk_k2(days, expiry, vix_of):
    """regular_batch9's NK_K2 through THIS file's loader, walker and bookkeeping (a self-check, not a trial)."""
    last = len(days) - 1
    if not days or days[-1].day != expiry or last < 2:
        return None
    a = last - 2
    s, v = float(days[a].spot["c"][P_IN - 1]), vix_of(days[a].day)
    if not s == s or v is None:
        return None
    dte = max((date.fromisoformat(expiry) - date.fromisoformat(days[a].day)).days, 0)
    return hold(days, expiry, a, P_IN, last, T_OUT, B9.legs_of("naked", s, s * v / 100 * math.sqrt(dte / 365)), s,
                stop=1.0)


# -------------------------------------------------------------------------------------------------------------- run
def _four(run, hedged):
    """(base row, {net at the doubled haircut}, late row or None, front-legs-only row or None) of one trade."""
    r, late = run(0, 1.0, False), run(1, 1.0, False)
    if r is None:
        return None, None, late, None
    x = run(0, 2.0, False)
    return (r, {"entry_date": r["entry_date"], "net": x["net"] if x else 0.0}, late,
            run(0, 1.0, True) if hedged else None)


def work(args):
    """Every trade of one part: base rows, the same trades at a doubled haircut, the late rows, the front legs alone, the
    intraday references, the term-structure ratio of every session and the self-check rows."""
    data_dir, vix_path, part = args
    vix_of = vix_reader(A.load_vix(vix_path))
    rf = B19.references()
    names = (*INTRA, CAND, *POS)
    out = {"sessions": [], "cycles": [], "ts": [], "chk": [], "ref": {k: [] for k in rf},
           **{key: {v: [] for v in names} for key in ("tr", "tr2", "trl", "trf")}}

    def put(v, expiry, run):
        r, r2, rl, rfr = _four(run, v in HEDGED)
        if r is not None:
            r["variant"], r["expiry"] = v, expiry
            out["tr"][v].append(r)
            out["tr2"][v].append(r2)
            if rfr is not None:
                out["trf"][v].append({"entry_date": rfr["entry_date"], "net": rfr["net"]})
        if rl is not None:
            out["trl"][v].append({"entry_date": rl["entry_date"], "net": rl["net"]})

    for expiry, _nxt, days, real in iter_cycles(data_dir, "NIFTY", WIDTH, part):
        out["cycles"].append(expiry)
        for d in days:
            out["sessions"].append(d.day)
            for v, (fn, kind) in INTRA.items():
                if kind == "exp" and d.dte != 0:
                    continue
                plan = plan_of(fn, d)
                put(v, expiry, lambda lag, mult, front, d=d, plan=plan: run_plan(d, plan, lag, mult, front))
            r = ts_ratio(d)
            out["ts"].append((d.day, d.dte, r))
            if r is not None:
                plan = plan_of(p_str, d)
                put(CAND, expiry, lambda lag, mult, front, d=d, plan=plan: run_plan(d, plan, lag, mult, front))
            fv = front_view(d)
            for k, (kind, fn) in rf.items():
                if (kind == "exp" and d.dte != 0) or d.day not in real:     # the earlier studies saw the engine's days
                    continue
                try:
                    x = fn(fv)
                except _ERR:
                    x = None
                if x is not None:
                    out["ref"][k].append({"entry_date": x["entry_date"], "net": x["net"], "expiry": expiry})
        for v in POS:
            put(v, expiry, lambda lag, mult, front, v=v: pos_trade(v, days, expiry, vix_of, lag, mult, front))
        x = chk_nk_k2(days, expiry, vix_of)
        if x is not None:
            out["chk"].append(x)
    return out


def data_check(args):
    """Counts only (no trade is priced): sessions, cycles, and for every rule the sessions / cycles on which each of its
    legs has an entry bar; the term-structure ratio of every session."""
    data_dir, vix_path, part = args
    vix_of = vix_reader(A.load_vix(vix_path))
    c = {"sessions": [], "exp": [], "cycles": [], "complete": 0, "two": [], "ts": [], "no_front": [],
         "ready": {v: [] for v in (*INTRA, *POS)}}
    for expiry, nxt, days, real in iter_cycles(data_dir, "NIFTY", WIDTH, part):
        c["cycles"].append(expiry)
        c["complete"] += bool(days) and days[-1].day == expiry
        for d in days:
            c["sessions"].append(d.day)
            if d.day not in real:
                c["no_front"].append(d.day)
            if d.dte == 0:
                c["exp"].append(d.day)
            if any(t == "CE2" for _k, t in d.chain):
                c["two"].append(d.day)
            c["ts"].append((d.day, d.dte, ts_ratio(d)))
            for v, (fn, kind) in INTRA.items():
                plan = plan_of(fn, d)
                if plan is None or (kind == "exp" and d.dte != 0):
                    continue
                legs = [d.chain.get((lg.strike, lg.typ)) for lg in plan.legs]
                if all(a is not None and np.isfinite(a["o"][plan.entry]) for a in legs):
                    c["ready"][v].append(d.day)
        for v in POS:
            sp = pos_spec(v, days, expiry, vix_of)
            if sp is None:
                continue
            a, m0, _b, _m1, legs, _s = sp
            if all((k, t) in days[a].chain and np.isfinite(days[a].chain[(k, t)]["o"][m0]) for k, t, _sd in legs):
                c["ready"][v].append(days[a].day)
    return c


def _pool(fn, data_dir, vix_path, jobs, n_parts=8):
    args = [(data_dir, vix_path, (i, n_parts)) for i in range(n_parts)]
    if jobs <= 1:
        return [fn(a) for a in args]
    with mp.Pool(jobs) as pool:
        return pool.map(fn, args, chunksize=1)


def b9_refs(data_dir, vix_path, jobs):
    """regular_batch9's own run, for its rules that are agents' bets (B9_REFS) - reference rows, not trials."""
    _sess, cyc = B9.jobs_of(data_dir, vix_path)
    tr = {k: [] for k in B9_REFS}
    if jobs <= 1:
        res = [B9.cycle(a) for a in cyc]
    else:
        with mp.Pool(jobs) as pool:
            res = pool.map(B9.cycle, cyc, chunksize=4)
    for r in res:
        for k in B9_REFS:
            tr[k].extend(r[k])
    return tr


def collect(ps):
    """The parts of a run put together in session order, with the straddle candidates split into TSR / TSC."""
    sessions = sorted(d for p in ps for d in p["sessions"])
    cycles = sorted(e for p in ps for e in p["cycles"])
    merge = lambda key, names: {v: sorted((t for p in ps for t in p[key][v]), key=lambda t: t["entry_date"])
                                for v in names}
    names = (*INTRA, CAND, *POS)
    tabs = {key: merge(key, names) for key in ("tr", "tr2", "trl", "trf")}
    ts = sorted((tuple(x) for p in ps for x in p["ts"]), key=lambda x: x[0])
    side = ts_split(ts)
    for key, tab in tabs.items():
        cand = tab.pop(CAND)
        for v in TS:
            tab[v] = [dict(t, variant=v) if key == "tr" else t for t in cand if side.get(t["entry_date"]) == v]
    chk = sorted((t for p in ps for t in p["chk"]), key=lambda t: t["entry_date"])
    return {"sessions": sessions, "cycles": cycles, **tabs, "ref": merge("ref", ps[0]["ref"]), "ts": ts, "chk": chk}


def _tot(ts):
    return {"trades": len(ts), "net": round(sum(t["net"] for t in ts), 2), "pf": round(E.pf(ts), 3) if ts else None,
            "worst": round(min((t["net"] for t in ts), default=0.0), 2)}


def evaluate(run, ref9):
    """run = collect()'s tables; ref9 = {name: regular_batch9 reference trades}."""
    RO.N_LAB, RO.N_STUDY = N_LAB, N_STUDY
    sessions, cycles, tr, tr2, trl = (run[k] for k in ("sessions", "cycles", "tr", "tr2", "trl"))
    refs = {**run["ref"], **ref9}
    srs = []
    for v in VARIANTS:
        _xs, mu, sd = RO._daily_sr(tr[v], sessions)
        srs.append(mu / sd if sd else 0.0)
    m = sum(srs) / len(srs)
    vs = max(sum((x - m) ** 2 for x in srs) / (len(srs) - 1), 1e-6)
    cut = sessions[int(len(sessions) * P.DISCOVERY_FRAC)]
    res = []
    for v in VARIANTS:
        ts = tr[v]
        r = RO.judge(v, ts, sessions, vs)
        r["screen"] = bool(r["screen"])               # plain values only: the report is written as JSON
        r["final_ok"] = None if r["final_ok"] is None else bool(r["final_ok"])
        r["years_ok"] = bool(B2.year_ok(ts))
        r["gross"], r["cost"] = round(sum(t["gross"] for t in ts), 2), round(sum(t["cost"] for t in ts), 2)
        r["corr_cycle"] = {k: B9.corr(ts, rt, cycles) for k, rt in refs.items()}
        r["corr_day"] = {k: R2.corr(ts, rt, sessions) for k, rt in run["ref"].items()} if v not in POS else {}
        cs = [*r["corr_cycle"].values(), *r["corr_day"].values()]
        r["same_bet"] = bool(any(x is None for x in cs) or max(cs) >= CORR_MAX)
        r["twin_of"] = max((k for k in r["corr_cycle"] if r["corr_cycle"][k] is not None),
                           key=lambda k: r["corr_cycle"][k], default=None)
        r["passes"] = r["thin_final"] = False
        if r["screen"]:
            fin = lambda rows: [t["net"] for t in rows if t["entry_date"] >= cut]
            r["final_2x"] = round(sum(fin(tr2[v])), 2)
            r["final_late"] = round(sum(fin(trl[v])), 2)
            r["final_no_best3"] = round(sum(sorted(fin(ts))[:-3]), 2)
            r["thin_final"] = bool(r["final"]["trades"] < MIN_FINAL)
            r["passes"] = bool(r["final"]["net"] > 0 and r["final"]["pf"] >= FINAL_PF and not r["thin_final"]
                               and r["years_ok"] and r["final_2x"] > 0 and r["final_no_best3"] > 0
                               and r["final_late"] > 0)
        res.append(r)
    add = []
    for r in sorted((r for r in res if r["passes"] and not r["same_bet"]), key=lambda r: -r["final"]["pf"]):
        if all((B9.corr(tr[r["id"]], tr[k], cycles) or 0) < CORR_MAX for k in add):
            add.append(r["id"])
    side = ts_split(run["ts"])
    exp_ref = {t["entry_date"]: t["net"] for t in run["ref"].get("STR0920_SL50-exp", [])}
    mine = [t for v in TS for t in tr[v] if t["entry_date"] in exp_ref]
    nk = {t["expiry"]: t["net"] for t in ref9.get("NK_K2", [])}
    chk = {t["expiry"]: t["net"] for t in run["chk"]}
    return {"n_trials": N_LAB + N_STUDY, "sessions": len(sessions), "first": sessions[0], "last": sessions[-1],
            "cycles": len(cycles), "final_from": cut, "var_sr": vs, "results": res, "add": add,
            "hedged_twins": [{"id": r["id"], "of": r["twin_of"], "corr": r["corr_cycle"][r["twin_of"]],
                              "worst": r["worst_day"], "worst_of_twin": _tot(refs[r["twin_of"]])["worst"]}
                             for r in res if r["passes"] and r["same_bet"] and r["twin_of"]],
            "thin_final": [r["id"] for r in res if r["thin_final"]],
            "proven": [r["id"] for r in res if r["proven"]],
            "refs": {k: _tot(t) for k, t in refs.items()},
            "front_only": {v: _tot(run["trf"][v]) for v in HEDGED},
            "late": {v: _tot(trl[v]) for v in VARIANTS}, "doubled_haircut": {v: _tot(tr2[v]) for v in VARIANTS},
            "term_structure": {"sessions_with_R": sum(x[2] is not None for x in run["ts"]),
                               "rich": sum(x == TS[0] for x in side.values()),
                               "cheap": sum(x == TS[1] for x in side.values())},
            "selfcheck": {"walker_NK_K2": _tot(run["chk"]), "batch9_NK_K2": _tot(ref9.get("NK_K2", [])),
                          "cycles_equal": int(sum(abs(chk[e] - nk[e]) < 0.005 for e in chk if e in nk)),
                          "cycles_compared": sum(e in nk for e in chk), "cycles_only_one_has": len(set(chk) ^ set(nk)),
                          "straddle_days_equal": int(sum(abs(t["net"] - exp_ref[t["entry_date"]]) < 0.005
                                                         for t in mine)),
                          "straddle_days_compared": len(mine)}}


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    opt = {}
    for k in ("--out", "--jobs"):
        if k in argv:
            i = argv.index(k)
            opt[k] = argv[i + 1]
            del argv[i:i + 2]
    check = "--data-check" in argv
    if check:
        argv.remove("--data-check")
    data_dir, vix_path, jobs = argv[0], argv[1], int(opt.get("--jobs", 4))
    if check:
        cs = _pool(data_check, data_dir, vix_path, jobs)
        sess = sorted(d for c in cs for d in c["sessions"])
        cut = sess[int(len(sess) * P.DISCOVERY_FRAC)]
        ts = sorted((tuple(x) for c in cs for x in c["ts"]), key=lambda x: x[0])
        side = ts_split(ts)
        n = lambda days: {"all": len(days), "discovery": sum(d < cut for d in days)}
        rep = {"sessions": len(sess), "first": sess[0], "last": sess[-1], "final_from": cut,
               "discovery_sessions": sum(d < cut for d in sess),
               "expiry_sessions": n(sorted(d for c in cs for d in c["exp"])),
               "cycles": sum(len(c["cycles"]) for c in cs),
               "cycles_with_their_expiry_session": sum(c["complete"] for c in cs),
               "sessions_without_front_rows": sorted(d for c in cs for d in c["no_front"]),
               "sessions_with_next_expiry_bars": n(sorted(d for c in cs for d in c["two"])),
               "legs_have_an_entry_bar": {v: n(sorted(d for c in cs for d in c["ready"][v])) for v in (*INTRA, *POS)},
               "term_structure": {"sessions_with_R": n([x[0] for x in ts if x[2] is not None]),
                                  **{v: n([d for d, x in side.items() if x == v]) for v in TS},
                                  "by_days_to_expiry": {str(k): sum(1 for x in ts if x[1] == k and x[2] is not None)
                                                        for k in sorted({x[1] for x in ts})}}}
        print(json.dumps(rep, indent=1))
        return 0
    run = collect(_pool(work, data_dir, vix_path, jobs))
    rep = evaluate(run, b9_refs(data_dir, vix_path, jobs))
    print(json.dumps(rep, indent=1, default=str))
    if "--out" in opt:
        with open(opt["--out"], "w") as f:
            json.dump({"report": rep, **{k: run[k] for k in ("tr", "tr2", "trl", "trf", "ref", "ts", "chk")}}, f,
                      default=str)
    return 0


if __name__ == "__main__":
    sys.exit(main())
