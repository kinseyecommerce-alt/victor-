"""
stratlab/regular_batch3.py - a FIFTH set of "regular" (named, publicly common) strategies, rebuilt for this app
(owner's request 21 Dec 2026: "Yes test batch 3 regular strategies"): direction-filtered option credit spreads and
quiet-open straddles, the classic opening-range / volatility-breakout / gap / failed-breakout / oscillator intraday
rules on the INDEX (as a one-lot futures trade), and named swing rules (IBS, Double 7s, Ichimoku, Supertrend, Bollinger
squeeze, Holy Grail, MACD). Research only: nothing here trades, and no agent reads it.

PRE-REGISTERED (fixed in this file and committed before any result was computed; do not tune to results).
Data, engine, fills, costs, sizing and the judge are those of regular_batch2 (see its docstring): real 1-minute
NIFTY / BANKNIFTY index and option bars (front expiry), India VIX daily closes, daily OHLCV of the forward lab's 97
NIFTY-100 symbols + NIFTY 50. Every rule is already written the way the app can trade it (a decision on a COMPLETED bar
acts at the next minute's open; stops on completed closes; 15:15 intraday exit; PAPER costs).

A. OPTIONS (sym NIFTY / BANKNIFTY; "all" = every session with front-expiry data, "exp" = expiry day only; exit 15:15;
   "spread(dir, t)" = regular_batch2's credit spread at minute t: dir +1 -> bull put spread (sell the ATM PE, buy the PE
   4 strikes lower), -1 -> bear call spread (sell the ATM CE, buy the CE 4 strikes higher); defined-risk sizing (Rs 1 L
   maximum loss); both legs closed when the spread's loss reaches 100 % of the credit (closes, next open))
  GAP_CS     gap-WITH credit spread: g = today's 09:15 index open / the previous session's close - 1; g >= +0.3 % ->
             spread(+1, 09:20), g <= -0.3 % -> spread(-1, 09:20); else no trade                              (all, exp)
  GAPF_CS    gap-FADE credit spread: the same gap, the opposite direction                                    (all, exp)
  ORB_CS_<tf>  opening-range credit spread, tf = 1 / 5 / 15 minutes (owner, 21 Dec 2026: "1 min 5 min and 15 min"):
             range = the high / low of the 09:15-09:44 1-minute bars; the first tf-minute close of a bar starting at
             or after 09:45 and ending by 12:00 above the range high -> spread(+1), below the low -> spread(-1), entry
             at the minute that bar completes                                                                (all, exp)
  PDHL_CS_<tf> previous-day-high / low credit spread, tf = 1 / 5 / 15: the first tf-minute close (bars ending by
             12:00) above the previous session's index high -> spread(+1), below its low -> spread(-1)       (all, exp)
  ORR_STR    quiet-open straddle (market-adaptive): at 09:45 sell the ATM straddle with 30 % per-leg stops only when
             the 09:15-09:44 range / the 09:44 close <= 0.25 x the median daily (H - L) / C of the previous 20
             sessions (>= 20 needed); selling margin                                                         (all, exp)
  IC_WIDE    regular_batch2's wide 0DTE iron condor (short 1 % OTM, long 2 % OTM, defined risk, no stop, exit 15:20)
             on EVERY session (only "exp" was tested before)                                                     (all)
  IC_WIDE_T50  IC_WIDE with a 50 % profit target (combined, closes, next open)                                   (exp)
  STRG1330   late strangle: at 13:30 sell the CE at the first strike >= s x 1.005 and the PE at the last strike
             <= s x 0.995 (s = the 13:29 index close), 50 % per-leg stops; selling margin                         (exp)
  ORB_CS_TR  (market-adaptive) ORB_CS_5 only when its direction agrees with the daily trend (regular_batch2.daily_trend:
             the previous close vs the SMA 50 of the previous 50 closes)                                          (all)
  => (3 + 2 x 3) x 2 + 4 = 22 variants per index, 44 trials.

B. INDEX INTRADAY (one lot of the index future, fills at the bar open +- 0.01 %, costs "future"; previous session's
   daily H / L / C from the index file; 5- / 15-minute bars aligned at 09:15; exit 15:15; stops / targets on 1-minute
   CLOSES filled at the next open (regular_batch2.walk_exit))
  ORB15      15-minute opening range (09:15-09:29): the first 1-minute close (09:30 .. 11:59) above its high -> long,
             below its low -> short; stop a close back beyond the range midpoint; no target
  ORB15_NR7  (market-adaptive) ORB15 only when the previous session's range was the narrowest of its last 7 sessions
  LWVB       Larry Williams volatility breakout: R = previous H - L; the first 1-minute close (09:15 .. 13:59) above
             open + 0.5 R -> long, below open - 0.5 R -> short; stop a close back beyond the open
  GAPFILL    gap fade: g = open / previous close - 1 with 0.3 % <= |g| <= 1.5 % -> at 09:20 trade toward the previous
             close (short a gap up, long a gap down); target a close at / through the previous close; stop a close
             beyond open + (open - previous close) (the gap doubled)
  TSOUP_<tf> "turtle soup" failed breakout of the previous day's high / low, tf = 1 / 5 / 15: the first tf-minute bar
             (ending by 13:00) with high > PDH and close < PDH -> short (stop a close above that bar's high, target entry - 2 x
             risk); low < PDL and close > PDL -> long (mirror)
  PSAR_<tf>  Parabolic SAR (0.02 / 0.02 / 0.20) on tf-minute bars, tf = 1 / 5 / 15 (three previous sessions prepended):
             stop-and-reverse on every flip (acted on at the minute the bar completes); no entry after 14:45
  STOCH_<tf> Stochastic(14, 3) on tf-minute bars, tf = 1 / 5 / 15: %K crosses above %D with %K < 20 -> long, below with %K > 80 ->
             short; stop-and-reverse on the opposite signal; no entry after 14:45
  DON_<tf>   tf-minute Donchian(20), tf = 1 / 5 / 15: a close above the previous 20 bars' highest high -> long, below the lowest low ->
             short; stop-and-reverse; no entry after 14:45
  TWAPB      intraday mean reversion to the session TWAP (the index has no volume): at a 1-minute close m (10:15 ..
             14:00) with c < mean - 2 sd of the closes 09:15 .. m -> long, > mean + 2 sd -> short; target a close at /
             through that mean (fixed at entry), stop a close beyond mean -+ 3 sd (fixed); one position at a time
  => 5 + 4 x 3 = 17 variants per index, 34 trials. Not re-tested: CPR / Camarilla / floor pivots, EMA-ADX, MACD-H, RSI divergence
  (regular_batch2), first-hour break, inside bar, VWAP + EMA, Bollinger, Keltner, Heikin-Ashi, Supertrend / EMA / RSI /
  MACD signals (regular_intraday_tf), noise-band breakout (regular_adaptive2).

C. SWING (stocks, CNC Rs 1 L per position, signal on the close of day t, entry at the open of t+1, judged on EXCESS P&L
   against the equal-weight 97 stocks; X_MKT = new entries only when NIFTY 50's previous close > its SMA 200)
  IBS        internal bar strength (C - L) / (H - L) < 0.2 and close > SMA200; exit at the next open after a close with
             IBS > 0.8, or after 5 sessions
  DBL7       Connors "Double 7s": close = the lowest close of the last 7 sessions and close > SMA200; exit after a close
             = the highest close of the last 7, or 20 sessions
  ICHI       Ichimoku: Tenkan(9) crosses above Kijun(26) while the close is above both cloud spans (Senkou A / B,
             displaced 26 sessions, so built from data 26 sessions old); exit after a close < Kijun
  STD        daily Supertrend(10, 3) flips up; exit after it flips down
  BBSQ       Bollinger squeeze: the previous session's band width (4 sd20 / SMA20) is the lowest of its last 120 and the
             close > the upper band; exit after a close < SMA20
  HOLYG      Raschke "Holy Grail": ADX(14) > 30, EMA20 above its value 5 sessions earlier, low <= EMA20 < close; stop at
             that day's low; exit after a close at a new 20-session high close, or 10 sessions
  MACD_D     daily MACD(12, 26) crosses above its signal(9) while below zero and close > SMA200; exit after it crosses
             back below
  each also as _MKT                                                                                     (14 variants)
  Not re-tested (REGULAR_SWING / regular_batch2 / catalogues): Darvas, 44 SMA, Nifty Shop, V20, Turtle, Guppy, UT Bot,
  BTST, 52-week high, RSI2, momentum rotation, Minervini, VCP, Weinstein, Connors RSI, dual momentum, pocket pivot,
  NR7, Bollinger lower band, golden cross, low volatility, pre-holiday.

N_STUDY = 2 x 22 + 2 x 17 + 14 = 92.

  judge   regular_options.judge (lab protocol, as regular_batch2): DISCOVERY = the first 70 % of the sessions, net > 0
          in both halves, PF >= 1.15, >= 150 trade-days; FINAL (last 30 %) only for screen passers: net > 0, PF >= 1.05;
          PROVEN only with DSR >= 0.95 at N = N_LAB + 92, N_LAB = 210,000 (regular_batch2's 200,000 + 85, plus the
          builder's batches since 20 Dec 2026, rounded up generously). Swing on excess P&L.
  add     a PAPER candidate agent only for: screen AND FINAL AND net > 0 in at least half of the calendar years with
          trades AND, for the option variants, daily-net correlation < 0.70 with EACH option agent already trading or
          enabled (STRCOST_SL50-exp, STRRE1230-exp, SELL_ST_30, JADE-exp, IC_WIDE-exp; an unavailable correlation fails).

    cd algotrader_v4
    python -m stratlab.regular_batch3 opt <option data dir> <vix yahoo json> [--sym NIFTY|BANKNIFTY] [--out f.json]
    python -m stratlab.regular_batch3 idx <option data dir> [--sym NIFTY|BANKNIFTY] [--out f.json]
    python -m stratlab.regular_batch3 swing <yahoo json dir> [--out f.json]
"""
from __future__ import annotations

import json
import sys

import numpy as np

from . import regular_adaptive as A
from . import regular_batch2 as B
from . import regular_intraday_tf as RIT
from . import regular_opt_engine as E
from . import regular_options as RO
from . import regular_options2 as R2
from . import regular_swing as RS

N_LAB = 210000
CORR_MAX = 0.70
M = E.mins
T0 = M("09:20")
TX = M("15:15")
GAP_MIN, GAP_MAX = 0.003, 0.015
OR_END = M("09:45")                 # opening range = minutes [0, 30)
SIG_LAST = M("12:00")
ORR_MULT, ORR_N = 0.25, 20
LATE_T = M("13:30")
ENTRY_LAST = M("14:45")

TFS = (1, 5, 15)
OPT_BOTH = ("GAP_CS", "GAPF_CS", "ORR_STR") + tuple(f"{x}_{tf}" for x in ("ORB_CS", "PDHL_CS") for tf in TFS)
OPT_ONE = (("IC_WIDE", "all"), ("IC_WIDE_T50", "exp"), ("STRG1330", "exp"), ("ORB_CS_TR", "all"))
IDX_RULES = ("ORB15", "ORB15_NR7", "LWVB", "GAPFILL", "TWAPB") + tuple(f"{x}_{tf}" for x in ("TSOUP", "PSAR", "STOCH",
                                                                                        "DON") for tf in TFS)
SWING_RULES = ("IBS", "DBL7", "ICHI", "STD", "BBSQ", "HOLYG", "MACD_D")


# ===================================================================================================== A. OPTIONS
def gap(d) -> float:
    o0 = d.spot["o"][0]
    if not (o0 == o0 and d.prev_close == d.prev_close and d.prev_close > 0):
        return 0.0
    return float(o0 / d.prev_close - 1)


def p_gap_cs(d, fade=False):
    g = gap(d)
    dirn = 1 if g >= GAP_MIN else (-1 if g <= -GAP_MIN else 0)
    return B._spread(d, T0, -dirn if fade else dirn)


def _first_break(d, tf, lo_k, hi_level, lo_level):
    """First tf-minute close (bar k >= lo_k, ending by SIG_LAST) above hi_level / below lo_level -> (minute, dir)."""
    _o, _h, _l, c = RIT.tf_bars(d.spot, tf)
    for k in range(lo_k, len(c)):
        t = (k + 1) * tf
        if t > SIG_LAST:
            break
        if not c[k] == c[k]:
            continue
        if c[k] > hi_level:
            return t, 1
        if c[k] < lo_level:
            return t, -1
    return None, 0


def orb_signal(d, tf=5):
    h, l = d.spot["h"][:OR_END], d.spot["l"][:OR_END]
    if np.isnan(h).all():
        return None, 0
    return _first_break(d, tf, -(-OR_END // tf), float(np.nanmax(h)), float(np.nanmin(l)))


def p_orb_cs(d, tf=5):
    t, dirn = orb_signal(d, tf)
    return B._spread(d, t, dirn) if dirn else None


def p_orb_cs_tr(d):
    t, dirn = orb_signal(d, 5)
    return B._spread(d, t, dirn) if dirn and dirn == B.daily_trend(d) else None


def p_pdhl_cs(d, tf=5):
    if not d.hist:
        return None
    _day, _o, ph, pl, _c = d.hist[-1]
    t, dirn = _first_break(d, tf, 0, ph, pl)
    return B._spread(d, t, dirn) if dirn else None


def quiet_open(d) -> bool:
    if len(d.hist) < ORR_N:
        return False
    h, l = d.spot["h"][:OR_END], d.spot["l"][:OR_END]
    s = E.spot_at(d, OR_END)
    if np.isnan(h).all() or not s == s:
        return False
    med = float(np.median([(r[2] - r[3]) / r[4] for r in d.hist[-ORR_N:]]))
    return (float(np.nanmax(h)) - float(np.nanmin(l))) / s <= ORR_MULT * med


def p_orr_str(d):
    return E.Plan(OR_END, TX, RO.straddle(d, OR_END, 0.30)) if quiet_open(d) else None


def p_ic_wide_t50(d):
    p = B.p_ic_wide(d)
    p.comb_target = 0.5
    return p


def p_strg1330(d):
    kc, kp = B._pct_strikes(d, LATE_T, 0.005)
    return E.Plan(LATE_T, TX, [E.Leg(kc, "CE", -1, stop=0.5), E.Leg(kp, "PE", -1, stop=0.5)])


PLANS = {"GAP_CS": p_gap_cs, "GAPF_CS": lambda d: p_gap_cs(d, fade=True), "ORR_STR": p_orr_str,
         "IC_WIDE": B.p_ic_wide, "IC_WIDE_T50": p_ic_wide_t50, "STRG1330": p_strg1330, "ORB_CS_TR": p_orb_cs_tr}
for _tf in TFS:
    PLANS[f"ORB_CS_{_tf}"] = (lambda tf: lambda d: p_orb_cs(d, tf))(_tf)
    PLANS[f"PDHL_CS_{_tf}"] = (lambda tf: lambda d: p_pdhl_cs(d, tf))(_tf)


def strat(name):
    fn = PLANS[name]

    def run_one(d):
        plan = fn(d)
        return None if plan is None else E.simulate(d, plan)
    return run_one


def opt_variants():
    out = {}
    for x in OPT_BOTH:
        out[f"{x}-all"] = (x, "all")
        out[f"{x}-exp"] = (x, "exp")
    for x, days in OPT_ONE:
        out[f"{x}-{days}"] = (x, days)
    return out


OPT_VARIANTS = opt_variants()


def opt_refs():
    """The option agents trading or enabled: regular_batch2's three + its two new agents (JADE-exp, IC_WIDE-exp)."""
    r = B.opt_refs()
    r["JADE-exp"] = ("exp", B.strat("JADE"))
    r["IC_WIDE-exp"] = ("exp", B.strat("IC_WIDE"))
    return r


def run_opt(data_dir: str, sym: str):
    fns = {name: strat(name) for name in PLANS}
    refs = opt_refs()
    sessions, trades, ref = [], {v: [] for v in OPT_VARIANTS}, {k: [] for k in refs}
    for d in E.iter_days(data_dir, sym):
        sessions.append(d.day)
        for vid, (name, days) in OPT_VARIANTS.items():
            if days == "exp" and d.dte != 0:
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
def r_orb15(a, lv, ctx):
    h, l = a["h"][:15], a["l"][:15]
    if np.isnan(h).all():
        return []
    hi, lo = float(np.nanmax(h)), float(np.nanmin(l))
    mid = (hi + lo) / 2
    for m in range(15, SIG_LAST):
        c = a["c"][m]
        if not c == c:
            continue
        side = 1 if c > hi else (-1 if c < lo else 0)
        if side:
            xm, why = B.walk_exit(a, m + 1, side, stop=mid)
            return [(m + 1, side, xm, why)]
    return []


def r_orb15_nr7(a, lv, ctx):
    return r_orb15(a, lv, ctx) if ctx.get("nr7") else []


def r_lwvb(a, lv, ctx):
    o0 = a["o"][0]
    rng = ctx["prev_h"] - ctx["prev_l"]
    if not (o0 == o0 and rng > 0):
        return []
    up, dn = o0 + 0.5 * rng, o0 - 0.5 * rng
    for m in range(0, M("14:00")):
        c = a["c"][m]
        if not c == c:
            continue
        side = 1 if c > up else (-1 if c < dn else 0)
        if side:
            xm, why = B.walk_exit(a, m + 1, side, stop=o0)
            return [(m + 1, side, xm, why)]
    return []


def r_gapfill(a, lv, ctx):
    o0, pc = a["o"][0], lv["C"]
    if not (o0 == o0 and pc > 0):
        return []
    g = o0 / pc - 1
    if not GAP_MIN <= abs(g) <= GAP_MAX:
        return []
    side = -1 if g > 0 else 1
    em = T0
    px = a["o"][em]
    if not px == px or side * (px - pc) >= 0:          # already filled before the entry
        return []
    xm, why = B.walk_exit(a, em, side, stop=o0 + (o0 - pc), target=pc)
    return [(em, side, xm, why)]


def r_tsoup(a, lv, ctx, tf=5):
    ph, pl = ctx["prev_h"], ctx["prev_l"]
    _o, h, l, c = RIT.tf_bars(a, tf)
    for k in range(0, len(c)):
        if (k + 1) * tf > M("13:00"):
            break
        if not c[k] == c[k]:
            continue
        side, ext = 0, None
        if h[k] > ph and c[k] < ph:
            side, ext = -1, h[k]
        elif l[k] < pl and c[k] > pl:
            side, ext = 1, l[k]
        if not side:
            continue
        em = (k + 1) * tf
        px = a["o"][em]
        if not px == px or side * (px - ext) <= 0:
            return []
        xm, why = B.walk_exit(a, em, side, stop=ext, target=px + 2 * (px - ext))
        return [(em, side, xm, why)]
    return []


def psar(h, l, af0=0.02, step=0.02, afmax=0.20):
    """Parabolic SAR trend (+1 / -1) per bar (Wilder); NaN bars keep the previous state."""
    n = len(h)
    tr = np.zeros(n)
    i0 = next((i for i in range(n) if h[i] == h[i] and l[i] == l[i]), None)
    if i0 is None or i0 + 1 >= n:
        return tr
    up, sar, ep, af = True, l[i0], h[i0], af0
    tr[i0] = 1
    for i in range(i0 + 1, n):
        if not (h[i] == h[i] and l[i] == l[i]):
            tr[i] = 1 if up else -1
            continue
        sar = sar + af * (ep - sar)
        if up:
            if l[i] < sar:
                up, sar, ep, af = False, ep, l[i], af0
            elif h[i] > ep:
                ep, af = h[i], min(afmax, af + step)
        else:
            if h[i] > sar:
                up, sar, ep, af = True, ep, h[i], af0
            elif l[i] < ep:
                ep, af = l[i], min(afmax, af + step)
        tr[i] = 1 if up else -1
    return tr


def bars_tf(a, prevs, tf):
    """tf-minute (o, h, l, c) of the previous sessions (oldest first) + today, and today's first index."""
    ps = [RIT.tf_bars(p, tf) for p in prevs]
    t = RIT.tf_bars(a, tf)
    o, h, l, c = (np.concatenate([x[i] for x in ps] + [t[i]]) for i in range(4))
    return o, h, l, c, sum(len(x[0]) for x in ps)


def sar_events(raw, off, tf):
    """Stop-and-reverse book (regular_batch2._sar_events for any tf): a signal at today's completed bar i acts at minute
    (i - off + 1) x tf; an opposite signal closes and reverses; no entry after ENTRY_LAST; flat at 15:15."""
    out, pos, em = [], 0, None
    for i in range(off, len(raw)):
        s = int(raw[i])
        if not s or s == pos:
            continue
        m = (i - off + 1) * tf
        if m >= TX:
            break
        if pos:
            out.append((em, pos, m, "reverse"))
            pos, em = 0, None
        if m <= ENTRY_LAST:
            pos, em = s, m
    if pos:
        out.append((em, pos, TX, "time"))
    return out


def r_psar(a, lv, ctx, tf=15):
    o, h, l, c, off = bars_tf(a, ctx["prevs"], tf)
    t = psar(h, l)
    tp = np.concatenate([[0.0], t[:-1]])
    raw = np.where((t != tp) & (tp != 0), t, 0.0)
    return sar_events(raw, off, tf)


def stoch(h, l, c, n=14, d=3):
    k = np.full(len(c), np.nan)
    for i in range(n - 1, len(c)):
        hh, ll = np.nanmax(h[i - n + 1:i + 1]), np.nanmin(l[i - n + 1:i + 1])
        if hh > ll and c[i] == c[i]:
            k[i] = 100 * (c[i] - ll) / (hh - ll)
    dd = np.full(len(c), np.nan)
    for i in range(n + d - 2, len(c)):
        w = k[i - d + 1:i + 1]
        if not np.isnan(w).any():
            dd[i] = w.mean()
    return k, dd


def r_stoch(a, lv, ctx, tf=15):
    o, h, l, c, off = bars_tf(a, ctx["prevs"], tf)
    k, dd = stoch(h, l, c)
    raw = np.zeros(len(c))
    for i in range(1, len(c)):
        if np.isnan([k[i], dd[i], k[i - 1], dd[i - 1]]).any():
            continue
        if k[i] > dd[i] and k[i - 1] <= dd[i - 1] and k[i] < 20:
            raw[i] = 1
        elif k[i] < dd[i] and k[i - 1] >= dd[i - 1] and k[i] > 80:
            raw[i] = -1
    return sar_events(raw, off, tf)


def r_don(a, lv, ctx, tf=15):
    o, h, l, c, off = bars_tf(a, ctx["prevs"], tf)
    raw = np.zeros(len(c))
    for i in range(20, len(c)):
        if not c[i] == c[i]:
            continue
        hh, ll = np.nanmax(h[i - 20:i]), np.nanmin(l[i - 20:i])
        raw[i] = 1 if c[i] > hh else (-1 if c[i] < ll else 0)
    return sar_events(raw, off, tf)


def r_twapb(a, lv, ctx):
    c = a["c"]
    out, flat = [], 0
    for m in range(M("10:15"), M("14:00") + 1):
        if m < flat or not c[m] == c[m]:
            continue
        w = c[:m + 1]
        w = w[~np.isnan(w)]
        if len(w) < 30:
            continue
        mu, sd = float(w.mean()), float(w.std())
        if sd <= 0:
            continue
        side = 1 if c[m] < mu - 2 * sd else (-1 if c[m] > mu + 2 * sd else 0)
        if not side:
            continue
        xm, why = B.walk_exit(a, m + 1, side, stop=mu - side * 3 * sd, target=mu)
        out.append((m + 1, side, xm, why))
        flat = xm
    return out


IDX_FNS = {"ORB15": r_orb15, "ORB15_NR7": r_orb15_nr7, "LWVB": r_lwvb, "GAPFILL": r_gapfill, "TWAPB": r_twapb}
for _tf in TFS:
    for _x, _fn in (("TSOUP", r_tsoup), ("PSAR", r_psar), ("STOCH", r_stoch), ("DON", r_don)):
        IDX_FNS[f"{_x}_{_tf}"] = (lambda fn, tf: lambda a, lv, ctx: fn(a, lv, ctx, tf))(_fn, _tf)


def run_idx(data_dir: str, sym: str):
    days, bars = B.load_index_bars(data_dir, sym)
    hl = {d: B.daily_hlc(bars[d]) for d in days}
    sessions = []
    trades = {v: [] for v in IDX_RULES}
    for i, d in enumerate(days):
        if i < max(B.WARM_SESS, 7):
            continue
        a = bars[d]
        ph, pl, pc = hl[days[i - 1]]
        lv = B.levels(ph, pl, pc)
        rngs = [hl[x][0] - hl[x][1] for x in days[i - 7:i]]
        ctx = {"prevs": [bars[x] for x in days[i - B.WARM_SESS:i]], "prev_h": ph, "prev_l": pl,
               "nr7": rngs[-1] <= min(rngs)}
        sessions.append(d)
        for v in IDX_RULES:
            try:
                evs = IDX_FNS[v](a, lv, ctx)
            except (IndexError, ValueError):
                evs = []
            r = B.idx_day_trades(sym, d, a, evs)
            if r is not None:
                r["variant"] = v
                trades[v].append(r)
    return sessions, trades


# ======================================================================================================= C. SWING
def _rowwise(fn, *arrs):
    """Apply a 1-D causal indicator to each row over its non-NaN sessions; NaN elsewhere."""
    out = np.full_like(arrs[0], np.nan)
    for i in range(arrs[0].shape[0]):
        ok = ~np.isnan(arrs[-1][i])
        for x in arrs[:-1]:
            ok &= ~np.isnan(x[i])
        idx = np.nonzero(ok)[0]
        if len(idx) < 40:
            continue
        r = fn(*(x[i, idx] for x in arrs))
        if r is not None:
            out[i, idx] = r
    return out


def _st_dir(h, l, c):
    d, _line = RO.supertrend(h, l, c)
    if d is None:
        return None
    d = d.astype(float)
    d[:10] = np.nan                       # the first n bars default to +1: not a signal
    return d


def swing_signals(rule, A_):
    """-> (signal matrix on closes, exit_fn(i, j0, k), max_hold, stop(i, j, p0) or None)."""
    o, h, l, c, v = (A_[k] for k in "ohlcv")
    big = 10 ** 6
    with np.errstate(invalid="ignore", divide="ignore"):
        s200 = RS.sma(c, 200)
        if rule == "IBS":
            ibs = (c - l) / (h - l)
            return (ibs < 0.2) & (c > s200), (lambda i, j0, k: ibs[i, k] > 0.8), 5, None
        if rule == "DBL7":
            lo7, hi7 = RS.rolling(c, 7, np.nanmin), RS.rolling(c, 7, np.nanmax)
            return (c <= lo7) & (c > s200), (lambda i, j0, k: c[i, k] >= hi7[i, k]), 20, None
        if rule == "ICHI":
            ten = (RS.rolling(h, 9, np.nanmax) + RS.rolling(l, 9, np.nanmin)) / 2
            kij = (RS.rolling(h, 26, np.nanmax) + RS.rolling(l, 26, np.nanmin)) / 2
            sa = RS.shift((ten + kij) / 2, 26)
            sb = RS.shift((RS.rolling(h, 52, np.nanmax) + RS.rolling(l, 52, np.nanmin)) / 2, 26)
            sig = (ten > kij) & (RS.shift(ten) <= RS.shift(kij)) & (c > np.fmax(sa, sb))
            return sig, (lambda i, j0, k: c[i, k] < kij[i, k]), big, None
        if rule == "STD":
            dr = _rowwise(_st_dir, h, l, c)
            return (dr == 1) & (RS.shift(dr) == -1), (lambda i, j0, k: dr[i, k] == -1), big, None
        if rule == "BBSQ":
            m20 = RS.sma(c, 20)
            sd = RS.rolling(c, 20, np.nanstd)
            w = 4 * sd / m20
            minw = RS.rolling(w, 120, np.nanmin)
            sig = (RS.shift(w) <= RS.shift(minw)) & (c > m20 + 2 * sd)
            return sig, (lambda i, j0, k: c[i, k] < m20[i, k]), big, None
        if rule == "HOLYG":
            ad = _rowwise(B.adx, h, l, c)
            e20 = RS.ema(c, 20)
            hc20 = RS.shift(RS.rolling(c, 20, np.nanmax))
            sig = (ad > 30) & (e20 > RS.shift(e20, 5)) & (l <= e20) & (c > e20)
            return sig, (lambda i, j0, k: c[i, k] >= hc20[i, k]), 10, (lambda i, j, p0: l[i, j])
        if rule == "MACD_D":
            mc = RS.ema(c, 12) - RS.ema(c, 26)
            sg = RS.ema(mc, 9)
            sig = (mc > sg) & (RS.shift(mc) <= RS.shift(sg)) & (mc < 0) & (c > s200)
            return sig, (lambda i, j0, k: mc[i, k] < sg[i, k]), big, None
    raise ValueError(rule)


def run_swing_rule(rule, days, syms, A_, N, mkt):
    T = len(days)
    ok = B.market_ok(N, T, mkt)
    bk = RS.Book(days, syms, A_)
    sig, ex, mh, stop = swing_signals(rule, A_)
    return B._walk(bk, np.nan_to_num(sig, nan=0).astype(bool), ok, A_, ex, mh, stop)


SWING_VARIANTS = tuple(r + s for r in SWING_RULES for s in ("", "_MKT"))
N_STUDY = 2 * len(OPT_VARIANTS) + 2 * len(IDX_RULES) + len(SWING_VARIANTS)


# =================================================================================================== judge / main
def judge_all(trades, sessions, refs=None):
    RO.N_LAB, RO.N_STUDY = N_LAB, N_STUDY           # the shared judge reads these
    vs = B._var_sr(trades, sessions)
    res = []
    for v, ts in trades.items():
        r = RO.judge(v, ts, sessions, vs)
        r["years_ok"] = B.year_ok(ts)
        r["subtrades"] = sum(t.get("n_sub", 1) for t in ts)
        add = bool(r["screen"] and r["final_ok"] and r["years_ok"])
        if refs is not None:
            r["corr"] = {k: R2.corr(ts, rt, sessions) for k, rt in refs.items()}
            cs = list(r["corr"].values())
            r["same_bet"] = any(x is None for x in cs) or max(cs) >= CORR_MAX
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
        _vix = A.load_vix(argv[2]) if part == "opt" and len(argv) > 2 else None
        for sym in syms:
            if part == "opt":
                sessions, trades, ref = run_opt(argv[1], sym)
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
