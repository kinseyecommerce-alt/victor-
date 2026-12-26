"""
stratlab/regular_batch19.py - regular batch 19 (owner's request 26 Dec 2026: "Find more regular strategies whole git hub"):
NIFTY intraday option rules that read the OPTION'S OWN TAPE - the volume-weighted average price (VWAP) of the premium, and
the open interest (OI) of the strikes. Research only: nothing here trades, and no agent reads it.

WHY: every earlier option study (regular_options .. regular_batch9, the SENSEX and stock-option batches) decided from the
INDEX (time of day, gaps, ranges, Supertrend, VIX) and used the option bars only for prices. The bars also carry each
minute's traded quantity and open interest, which no study has read. The best-known public rules on them:
  - the "straddle chart below its VWAP" short straddle (AlgoTest's blog "How to backtest rolling straddles with indicators"
    and its "VWAP straddle" signal; TradingView's open-source "Straddle / Strangle Premium Chart": the combined premium of
    the ATM call and put, with a VWAP weighted by both legs' volume, restarted each day);
  - AlgoTest's "option buying strategy using VWAP" template (buy a call 1 % under its VWAP, sell it 1 % over);
  - the option-chain readings that public GitHub projects and Pine scripts automate (found by web search; the repositories
    were not opened): the highest-OI strikes as resistance / support, the side on which writers add OI, and max pain.

DATA    regular_opt_engine's NIFTY index and front-expiry option 1-minute bars (Hugging Face, CC-BY-NC, not committed), read
        with two more columns: volume and open_interest. Counted before any result (no price of any rule was looked at):
          volume  the day's sum per contract equals NSE's own end-of-day file exactly on 8 of 8 sampled days (2021 - 2026);
          OI      follows NSE's end-of-day figure (median ratio 1.00 - 1.01 on the 5 sampled days to Nov 2024) and moves on
                  one bar in three; on the 3 sampled days of 2025-26 the column is not an exchange series (two thirds
                  zeros, not whole lots).
        So the VWAP rules run on every session (24 May 2021 .. 2 Jul 2026) and the OI rules only on sessions whose OI passes
        oi_ok() below: whole lots and under 5 % zeros (the sessions it keeps: COUNTS).
        The chain of a session = the strikes within 16 steps of its 09:15 index open (the engine's window); the OI rules
        see only those strikes.
COUNTS  (--data-check and a loader check, 27 Dec 2026; counts only, no trade was priced): 1,250 sessions with a front
        chain, 259 of them expiry sessions; OI-valid 892 = every session 24 May 2021 .. 31 Dec 2024 and none after. Days
        with at least one entry signal: VWS_FIX 1,243, VWS_ROLL 1,247, VWB_FIX 1,151, LEGMOM 1,248, VWMR_CE 1,204, VWMR_PE
        1,227 (3 to 5 fresh signals a day); OIWALL 891, OICHG 891 (427 bullish, 464 bearish), MAXPAIN 325 (index above
        187, below 138). The 8 parts of a parallel run give the engine's own 1,250 days once each, and the attached
        volume / OI equal a direct read of the vendor file on 7 sampled days.
PRE-REGISTERED (fixed in this file and committed before any result was computed; do not tune to results).
  Clock: decisions on the 5-minute closes 09:29, 09:34 .. 15:09; a fill is the OPEN of the next minute's bar; flat at 15:15.
  K0 = the ATM strike at 09:30 (from the 09:29 index close), fixed for the day. Typical price = (high + low + close) / 3 of a
  minute's bar; a leg's VWAP = sum(typical x volume) / sum(volume) since 09:15; a minute without a bar has volume 0 and
  keeps the last close. The straddle chart = close(CE) + close(PE); its VWAP weights typical(CE) + typical(PE) by the two
  legs' summed volume.
  A. the straddle chart against its VWAP (sell = Rs 5 L margin, buy = Rs 1 L premium; re-enters all day, no cap)
     VWS_FIX      K0 straddle. Flat and the chart closes below its VWAP: sell both legs; closes above: buy them back.  (all, exp)
     VWS_ROLL     the chart of the ROLLING ATM strike (the strike nearest each minute's index close; one VWAP across the
                  strikes). Entry as VWS_FIX but on the ATM strike of the entry minute, each leg with a 50 % stop; exit
                  when the rolling chart closes above its VWAP (AlgoTest's version).                                 (all, exp)
     VWB_FIX      the mirror: buy the K0 straddle when its chart closes above its VWAP, sell when it closes below.       (all)
  B. one leg against its own VWAP, K0 legs
     LEGMOM_BUY   CE above its VWAP and PE below its own: buy the CE; the reverse: buy the PE; sell when the bought leg
                  closes below its VWAP (a reverse signal on that close is taken at once).                                (all)
     LEGMOM_SELL  the same signal, sold: sell the leg that is UNDER its VWAP (PE when the CE leads), buy it back when it
                  closes above its VWAP. One naked leg, Rs 5 L margin.                                                    (all)
     VWMR_CE      AlgoTest's template: buy the CE when it closes under 0.99 x its VWAP, sell when over 1.01 x.            (all)
     VWMR_PE      the same on the PE.                                                                                     (all)
  C. open interest, known = the last value printed at or before the decision minute's close (OI-valid sessions only)
     OIWALL       09:30: sell the CE strike above the index with the largest call OI and the PE strike below it with the
                  largest put OI (ties: nearer the index); each leg bought back when its price doubles; out 15:15.       (all)
     OICHG        10:00: over the ATM strike +- 5 strikes, the change in OI since the 09:19 close. Puts added more than
                  calls = support: bull put credit spread; calls more = bear call credit spread (regular_batch2's
                  spread: short ATM, long 4 strikes away, Rs 1 L of maximum loss, out at a loss of 100 % of the credit
                  or 15:15). Needs 6 of the 11 strikes with all four values.                                             (all)
     MAXPAIN      10:00: max pain = the strike at which option holders would be paid least at expiry (>= 21 strikes with
                  both OIs; ties nearer the index). Index >= 1 strike above it: bear call spread; >= 1 strike below: bull
                  put spread (the same spread); else no trade.                                                           (all)
  => N_STUDY = 12 (VWS_FIX and VWS_ROLL on all sessions and on expiry sessions; the other eight on all sessions).
  Not tested, and why: PCR thresholds (the public sources read them in opposite directions); the long OTM strangle late on
  expiry day ("hero-zero") = regular_options' EXP_LATE_LONG, already rejected; expiry-only OI rules (about 187 expiry days of
  valid OI: under the 150 DISCOVERY trade-days); BANKNIFTY (monthly expiries only; run as a second-market check of passers).
FILLS   regular_opt_engine.simulate: the bar open -+ max(Rs 0.05, 1 %), leg stops on the bar high, full NSE option costs, the
        engine's sizes (at most 1,800 units a leg). A missing entry bar = no entry; the rule asks again at the next close.
JUDGE   regular_options.judge on trade-DAYS (a day's round trips are one row): DISCOVERY = the first 70 % of the rule's
        sessions, net > 0 in both halves, PF >= 1.15, >= 150 trade-days; one FINAL look only for screen passers. DSR at
        N = 350,961 (batch 18's N) + 12.
ADD     screen; FINAL net > 0 and PF >= 1.10; half the calendar years positive; and in FINAL also net > 0 with the haircut
        doubled, net > 0 without its 3 best days, and net > 0 when every signal fill is one minute late (the same
        decision filled at the next minute's open; a spread's ATM is the one of its fill minute; 15:15 stays); and daily-net
        correlation < 0.70 with EACH intraday option agent's study rule (regular_batch4.refs() and batch 4's three adds; an
        unavailable correlation fails). Of passers correlated >= 0.70 with each other (on the sessions both could trade)
        only the highest FINAL PF is an add.
        Reported for a passer, not deciding: the same rule on BANKNIFTY.
KNOWN LIMITS: one data vendor, non-commercial licence (research only); minute volumes before 2025 are not whole lots (the
day's sum is exact); the OI rules have 3.6 years and see 33 strikes, not the whole chain; a 5-minute close seen live is a
quote, not this bar; the multi-day strangle agents have no daily series here and are not compared; margin is the lab's
12 % estimate and the engine's lot table is approximate (it only rounds the quantity); at N = 350,973 a DSR >= 0.95 is
out of reach for an edge of ordinary size, so an add is a paper candidate, not proof.

    cd algotrader_v4
    python -m stratlab.regular_batch19 <hf data dir> [--sym NIFTY] [--jobs 4] [--out report.json] [--data-check]
"""
from __future__ import annotations

import json
import multiprocessing as mp
import os
import shutil
import sys
import tempfile
from contextlib import contextmanager

import numpy as np

from . import protocol as P
from . import regular_batch2 as B2
from . import regular_batch4 as B4
from . import regular_opt_engine as E
from . import regular_options as RO
from . import regular_options2 as R2

N_LAB = 350961
M = E.mins
T0 = M("09:30")                               # first fill of the VWAP rules; OIWALL's fill
T1 = M("10:00")                               # OICHG and MAXPAIN
TX = M("15:15")                               # everything flat
MC = tuple(range(T0 - 1, M("15:10"), 5))      # the decision minutes: 5-minute closes 09:29 .. 15:09
OI_REF = M("09:20") - 1                       # OICHG measures the change since the OI known at the 09:19 close
BAND = 0.01                                   # VWMR
ROLL_STOP = 0.50                              # VWS_ROLL, per leg
WALL_STOP = 1.00                              # OIWALL, per leg
NEAR = 5                                      # OICHG: strikes each side of the ATM
MP_MIN = 21                                   # MAXPAIN: strikes with both open interests
WIDTH = 16                                    # strikes loaded each side of the open (the engine's default)
OI_GCD, OI_ZERO = {"NIFTY": 25, "BANKNIFTY": 15}, 0.05     # oi_ok(): the smallest lot the index has traded in the data
FINAL_PF, CORR_MAX = 1.10, 0.70
_ERR = (KeyError, IndexError, ValueError, TypeError)


# ------------------------------------------------------------------------------------------------------------ data
def _part(exps, part):
    """(sentinel, own expiries) of part (i, n) = the i-th of n contiguous groups. The sentinel is the expiry just before the
    group: with it in the view the engine's front-expiry rule is right for the group's first sessions; its days are dropped."""
    if part is None:
        return None, list(exps)
    i, n = part
    lo, hi = len(exps) * i // n, len(exps) * (i + 1) // n
    return (exps[lo - 1] if lo else None), list(exps[lo:hi])


def iter_days(data_dir, sym="NIFTY", width=WIDTH, part=None):
    """regular_opt_engine.iter_days (the same Day objects, untouched) with two more arrays per option: "v" the minute's
    traded quantity (0 without a bar) and "oi" its open interest (NaN without a bar). part = (i, n) yields only the i-th of
    n contiguous groups of expiries, through a temporary directory of links; all parts together are the full run."""
    import pandas as pd
    root = os.path.abspath(data_dir)
    odir = os.path.join(root, "options", sym)
    exps = sorted(f[:-8] for f in os.listdir(odir) if f.endswith(".parquet"))
    skip, mine = _part(exps, part)
    src = root
    if part is not None:
        src = tempfile.mkdtemp(prefix="rb19_")
        os.symlink(os.path.join(root, "index"), os.path.join(src, "index"))
        os.makedirs(os.path.join(src, "options", sym))
        for e in ([skip] if skip else []) + mine:
            os.symlink(os.path.join(odir, e + ".parquet"), os.path.join(src, "options", sym, e + ".parquet"))
    try:
        cur, rows = None, {}
        for d in E.iter_days(src, sym, width):
            if d.expiry == skip:
                continue
            if d.expiry != cur:
                cur = d.expiry
                f = pd.read_parquet(os.path.join(odir, cur + ".parquet"),
                                    columns=["timestamp", "trading_day", "strike", "option_type", "volume",
                                             "open_interest"])
                f = f.drop_duplicates(subset=["timestamp", "strike", "option_type"])
                f["m"] = E.minute_of(f.timestamp)
                f = f[(f.m >= 0) & (f.m < E.NMIN)]
                rows = {k: g for k, g in f.groupby("trading_day")}
            g = rows.get(d.day)
            gi = {}
            if g is not None:
                gi = {(int(k), t): ix for (k, t), ix in g.groupby(["strike", "option_type"]).indices.items()}
                mm = g["m"].to_numpy()
                vv = np.clip(np.nan_to_num(g["volume"].to_numpy(float), nan=0.0, posinf=0.0, neginf=0.0), 0.0, None)
                oo = g["open_interest"].to_numpy(float)
            for key, a in d.chain.items():
                v, oi = np.zeros(E.NMIN), np.full(E.NMIN, np.nan)
                ix = gi.get(key)
                if ix is not None:
                    v[mm[ix]], oi[mm[ix]] = vv[ix], oo[ix]
                a["v"], a["oi"] = v, oi
            yield d
    finally:
        if src != root:
            shutil.rmtree(src, ignore_errors=True)


def oi_ok(day) -> bool:
    """The session's open interest is an exchange series: whole lots (the gcd of its non-zero values is >= the smallest
    lot, 25 for NIFTY) and fewer than 5 % zeros."""
    xs = [a["oi"][np.isfinite(a["oi"])] for a in day.chain.values() if "oi" in a]
    x = np.concatenate(xs) if xs else np.array([])
    nz = x[x > 0]
    if not len(nz) or float((x == 0).mean()) >= OI_ZERO:
        return False
    return int(np.gcd.reduce(np.round(nz).astype(np.int64))) >= OI_GCD[day.sym]


# ---------------------------------------------------------------------------------------------------------- series
def ffill(a):
    """The last finite value at or before each index (NaN before the first)."""
    ix = np.maximum.accumulate(np.where(np.isfinite(a), np.arange(len(a)), -1))
    return np.where(ix >= 0, a[np.maximum(ix, 0)], np.nan)


def vwap(tp, v):
    """Running sum(tp x v) / sum(v); a minute with a non-finite price counts for nothing; NaN until some volume."""
    w = np.where(np.isfinite(tp), v, 0.0)
    num, den = np.cumsum(np.where(np.isfinite(tp), tp, 0.0) * w), np.cumsum(w)
    return np.where(den > 0, num / np.where(den > 0, den, 1.0), np.nan)


class Tape:
    """One session's derived series. Element m of every array is known at the CLOSE of minute m, never earlier."""

    def __init__(self, day):
        self.day, self.step, self._legs = day, E.STEP[day.sym], {}

    def leg(self, k, typ):
        """(close, typical, volume, VWAP) of one option, close and typical forward-filled; None when it is not loaded."""
        key = (int(k), typ)
        if key not in self._legs:
            a = self.day.leg(*key)
            if a is None or "v" not in a:
                self._legs[key] = None
            else:
                c = ffill(a["c"])
                tp = (a["h"] + a["l"] + a["c"]) / 3.0
                tp = np.where(np.isfinite(tp), tp, c)
                self._legs[key] = (c, tp, a["v"], vwap(tp, a["v"]))
        return self._legs[key]

    def straddle(self, k):
        """(chart, VWAP) of the fixed strike k: close(CE) + close(PE), weighted by both legs' volume."""
        ce, pe = self.leg(k, "CE"), self.leg(k, "PE")
        if ce is None or pe is None:
            return None
        return ce[0] + pe[0], vwap(ce[1] + pe[1], ce[2] + pe[2])

    def rolling(self):
        """(chart, VWAP) of the rolling ATM strike: at each minute the strike nearest that minute's index close."""
        sc = ffill(self.day.spot["c"])
        ch, tp, v = np.full(E.NMIN, np.nan), np.full(E.NMIN, np.nan), np.zeros(E.NMIN)
        for m in range(E.NMIN):
            if sc[m] == sc[m]:
                k = int(round(sc[m] / self.step) * self.step)
                ce, pe = self.leg(k, "CE"), self.leg(k, "PE")
                if ce is not None and pe is not None:
                    ch[m], tp[m], v[m] = ce[0][m] + pe[0][m], ce[1][m] + pe[1][m], ce[2][m] + pe[2][m]
        return ch, vwap(tp, v)

    def oi_at(self, k, typ, m):
        """The last open interest printed at or before minute m; NaN when none yet today."""
        a = self.day.leg(int(k), typ)
        if a is None or "oi" not in a or m < 0:
            return float("nan")
        x = a["oi"][:m + 1]
        i = np.flatnonzero(np.isfinite(x))
        return float(x[i[-1]]) if len(i) else float("nan")


def _lt(a, b):
    return bool(a == a and b == b and a < b)


def _gt(a, b):
    return bool(a == a and b == b and a > b)


# ----------------------------------------------------------------------------------------------------------- walker
def walk(day, enter, leave, lag=0):
    """The round trips of a rule that re-enters all day. enter(mc, m_in) -> (legs, sizing, tag) or None is asked at a
    decision close mc when flat (m_in = the fill minute); leave(mc, tag) -> bool at each later close. Fills: the open of
    minute mc + 1 + lag; flat at TX. A missing entry bar skips that entry. A position its leg stops closed early frees the
    rule from the first decision close at or after that minute."""
    parts, i = [], 0
    while i < len(MC):
        m_in = MC[i] + 1 + lag
        try:
            spec = enter(MC[i], m_in)
        except _ERR:
            spec = None
        if spec is None:
            i += 1
            continue
        legs, sizing, tag = spec
        j = i + 1
        while j < len(MC) and not leave(MC[j], tag):
            j += 1
        m_out = min(MC[j] + 1 + lag, TX) if j < len(MC) else TX
        r = None
        if m_in < m_out:
            try:
                r = E.simulate(day, E.Plan(m_in, m_out, legs, sizing=sizing))
            except _ERR:
                r = None
        if r is None:
            i += 1
            continue
        r["entry_m"] = m_in
        parts.append(r)
        if r["exit_m"] < m_out:
            i = next((k for k in range(i + 1, len(MC)) if MC[k] >= r["exit_m"]), len(MC))
        else:
            i = j
    return parts


def _one(day, plan):
    if plan is None:
        return []
    r = E.simulate(day, plan)
    if r is None:
        return []
    r["entry_m"] = plan.entry
    return [r]


# ------------------------------------------------------------------------------------------------------------ rules
def r_vws(day, tp, lag=0, roll=False, long=False):
    k0 = E.atm(day, T0)
    ch = tp.rolling() if roll else tp.straddle(k0)
    if ch is None:
        return []
    c, vw = ch
    side, sizing, stop = (1, "buy", None) if long else (-1, "sell", ROLL_STOP if roll else None)
    go = _gt if long else _lt

    def enter(mc, m_in):
        if not go(c[mc], vw[mc]):
            return None
        k = E.atm(day, m_in) if roll else k0
        return [E.Leg(k, "CE", side, stop=stop), E.Leg(k, "PE", side, stop=stop)], sizing, None

    return walk(day, enter, lambda mc, _t: (_lt if long else _gt)(c[mc], vw[mc]), lag)


def leg_state(ce, pe, mc):
    """+1: the CE is above its VWAP and the PE below its own; -1: the reverse; else 0."""
    if _gt(ce[0][mc], ce[3][mc]) and _lt(pe[0][mc], pe[3][mc]):
        return 1
    if _gt(pe[0][mc], pe[3][mc]) and _lt(ce[0][mc], ce[3][mc]):
        return -1
    return 0


def r_legmom(day, tp, lag=0, sell=False):
    k0 = E.atm(day, T0)
    ce, pe = tp.leg(k0, "CE"), tp.leg(k0, "PE")
    if ce is None or pe is None:
        return []

    def enter(mc, m_in):
        s = leg_state(ce, pe, mc)
        if not s:
            return None
        if sell:
            typ = "PE" if s > 0 else "CE"                 # the leg under its VWAP
            return [E.Leg(k0, typ, -1)], "sell", typ
        typ = "CE" if s > 0 else "PE"                     # the leg over its VWAP
        return [E.Leg(k0, typ, 1)], "buy", typ

    def leave(mc, typ):
        a = ce if typ == "CE" else pe
        return (_gt if sell else _lt)(a[0][mc], a[3][mc])

    return walk(day, enter, leave, lag)


def r_vwmr(day, tp, lag=0, typ="CE"):
    k0 = E.atm(day, T0)
    a = tp.leg(k0, typ)
    if a is None:
        return []
    return walk(day, lambda mc, m_in: ([E.Leg(k0, typ, 1)], "buy", None) if _lt(a[0][mc], (1 - BAND) * a[3][mc])
                else None, lambda mc, _t: _gt(a[0][mc], (1 + BAND) * a[3][mc]), lag)


def walls(day, tp, m):
    """(call wall, put wall) from the OI known at the close of minute m - 1: the strike above the index with the largest
    call OI and the strike below it with the largest put OI (ties: nearer the index); None when a side has none."""
    s = E.spot_at(day, m)
    if not s == s:
        return None
    best = {"CE": None, "PE": None}
    for k, t in day.chain:
        if (t == "CE" and k <= s) or (t == "PE" and k >= s):
            continue
        x = tp.oi_at(k, t, m - 1)
        if x == x and (best[t] is None or (x, -abs(k - s)) > best[t][0]):
            best[t] = ((x, -abs(k - s)), k)
    return (best["CE"][1], best["PE"][1]) if best["CE"] and best["PE"] else None


def p_oiwall(day, tp, lag=0):
    w = walls(day, tp, T0)
    if w is None:
        return None
    return E.Plan(T0 + lag, TX, [E.Leg(w[0], "CE", -1, stop=WALL_STOP), E.Leg(w[1], "PE", -1, stop=WALL_STOP)])


def oi_side(day, tp, m):
    """+1 when the puts of the ATM +- NEAR strikes added more OI than the calls since the 09:19 close (writers building
    support), -1 the other way, 0 when equal or when fewer than NEAR + 1 strikes have all four values."""
    k0 = E.atm(day, m)
    dc = dp = 0.0
    n = 0
    for j in range(-NEAR, NEAR + 1):
        k = k0 + j * tp.step
        v = (tp.oi_at(k, "CE", OI_REF), tp.oi_at(k, "CE", m - 1), tp.oi_at(k, "PE", OI_REF), tp.oi_at(k, "PE", m - 1))
        if all(x == x for x in v):
            dc, dp, n = dc + v[1] - v[0], dp + v[3] - v[2], n + 1
    if n < NEAR + 1 or dp == dc:
        return 0
    return 1 if dp > dc else -1


def max_pain(day, tp, m):
    """The strike where option holders would be paid least at expiry, from the OI known at the close of minute m - 1 (ties:
    nearer the index); None with fewer than MP_MIN strikes having both sides."""
    s = E.spot_at(day, m)
    rows = [(k, tp.oi_at(k, "CE", m - 1), tp.oi_at(k, "PE", m - 1)) for k in sorted({k for k, _t in day.chain})]
    rows = [r for r in rows if r[1] == r[1] and r[2] == r[2]]
    if len(rows) < MP_MIN or not s == s:
        return None
    k, oc, op = (np.array([r[i] for r in rows], float) for i in range(3))
    pain = [(float((oc * np.maximum(x - k, 0)).sum() + (op * np.maximum(k - x, 0)).sum()), abs(x - s), x) for x in k]
    return int(min(pain)[2])


def p_oichg(day, tp, lag=0):
    return B2._spread(day, T1 + lag, oi_side(day, tp, T1))


def p_maxpain(day, tp, lag=0):
    mp_, s = max_pain(day, tp, T1), E.spot_at(day, T1)
    if mp_ is None:
        return None
    return B2._spread(day, T1 + lag, -1 if s - mp_ >= tp.step else (1 if mp_ - s >= tp.step else 0))


RULES = {
    "VWS_FIX": lambda d, tp, lag=0: r_vws(d, tp, lag),
    "VWS_ROLL": lambda d, tp, lag=0: r_vws(d, tp, lag, roll=True),
    "VWB_FIX": lambda d, tp, lag=0: r_vws(d, tp, lag, long=True),
    "LEGMOM_BUY": lambda d, tp, lag=0: r_legmom(d, tp, lag),
    "LEGMOM_SELL": lambda d, tp, lag=0: r_legmom(d, tp, lag, sell=True),
    "VWMR_CE": lambda d, tp, lag=0: r_vwmr(d, tp, lag, "CE"),
    "VWMR_PE": lambda d, tp, lag=0: r_vwmr(d, tp, lag, "PE"),
    "OIWALL": lambda d, tp, lag=0: _one(d, p_oiwall(d, tp, lag)),
    "OICHG": lambda d, tp, lag=0: _one(d, p_oichg(d, tp, lag)),
    "MAXPAIN": lambda d, tp, lag=0: _one(d, p_maxpain(d, tp, lag)),
}
# variant -> (rule, day type, era): "px" = every session, "oi" = sessions whose open interest passes oi_ok()
VARIANTS = {"VWS_FIX-all": ("VWS_FIX", "all", "px"), "VWS_FIX-exp": ("VWS_FIX", "exp", "px"),
            "VWS_ROLL-all": ("VWS_ROLL", "all", "px"), "VWS_ROLL-exp": ("VWS_ROLL", "exp", "px"),
            "VWB_FIX-all": ("VWB_FIX", "all", "px"), "LEGMOM_BUY-all": ("LEGMOM_BUY", "all", "px"),
            "LEGMOM_SELL-all": ("LEGMOM_SELL", "all", "px"), "VWMR_CE-all": ("VWMR_CE", "all", "px"),
            "VWMR_PE-all": ("VWMR_PE", "all", "px"), "OIWALL-all": ("OIWALL", "all", "oi"),
            "OICHG-all": ("OICHG", "all", "oi"), "MAXPAIN-all": ("MAXPAIN", "all", "oi")}
N_STUDY = len(VARIANTS)


def parts_of(name, day, tp, lag=0):
    try:
        return RULES[name](day, tp, lag)
    except _ERR:
        return []


def day_row(name, day, tp, lag=0):
    """One trade-day row (regular_options._merge of the day's round trips) or None."""
    return RO._merge(parts_of(name, day, tp, lag))


@contextmanager
def haircut_x(mult):
    """The engine's haircut multiplied (the slippage stress); stop levels and exit minutes do not depend on it."""
    old = E.haircut
    E.haircut = lambda px: mult * old(px)
    try:
        yield
    finally:
        E.haircut = old


def references():
    """The study rule of every intraday option agent trading or enabled, with the day type it trades."""
    out = dict(B4.refs())
    for k in ("STR1030_SL30", "STR1200_SL40", "PREM10_SL100"):
        out[f"{k}-exp"] = ("exp", lambda d, k=k: B4.run_one(k, d, {}))
    return out


# -------------------------------------------------------------------------------------------------------------- run
def work(args):
    """Every trade of one part: base rows, the same days at a doubled haircut, the one-minute-late rows, the references."""
    data_dir, sym, part = args
    rf = references()
    out = {"sessions": [], "oi": [], "tr": {v: [] for v in VARIANTS}, "tr2": {v: [] for v in VARIANTS},
           "trl": {v: [] for v in VARIANTS}, "ref": {k: [] for k in rf}}
    for d in iter_days(data_dir, sym, WIDTH, part):
        tp, ok = Tape(d), oi_ok(d)
        out["sessions"].append(d.day)
        if ok:
            out["oi"].append(d.day)
        for vid, (name, kind, era) in VARIANTS.items():
            if (kind == "exp" and d.dte != 0) or (era == "oi" and not ok):
                continue
            r = day_row(name, d, tp)
            if r is not None:
                r["variant"] = vid
                out["tr"][vid].append(r)
                with haircut_x(2.0):
                    x = day_row(name, d, tp)
                out["tr2"][vid].append({"entry_date": d.day, "net": x["net"] if x else 0.0})
            x = day_row(name, d, tp, 1)
            if x is not None:
                out["trl"][vid].append({"entry_date": d.day, "net": x["net"]})
        for k, (kind, fn) in rf.items():
            if kind == "exp" and d.dte != 0:
                continue
            try:
                r = fn(d)
            except _ERR:
                r = None
            if r is not None:
                out["ref"][k].append({"entry_date": r["entry_date"], "net": r["net"]})
    return out


def data_check(args):
    """Counts only (no price of any rule is read into a result): sessions, OI-valid sessions, days with a signal."""
    data_dir, sym, part = args
    c = {"sessions": [], "oi": [], "exp": 0, "sig": {r: 0 for r in RULES}, "flips": {r: 0 for r in RULES}, "dir": {}}
    for d in iter_days(data_dir, sym, WIDTH, part):
        tp, ok = Tape(d), oi_ok(d)
        c["sessions"].append(d.day)
        c["exp"] += d.dte == 0
        if ok:
            c["oi"].append(d.day)
        try:
            k0 = E.atm(d, T0)
        except _ERR:
            continue
        ce, pe = tp.leg(k0, "CE"), tp.leg(k0, "PE")
        series = {}
        st = tp.straddle(k0)
        if st is not None:
            series["VWS_FIX"] = [_lt(st[0][m], st[1][m]) for m in MC]
            series["VWB_FIX"] = [_gt(st[0][m], st[1][m]) for m in MC]
        ro = tp.rolling()
        series["VWS_ROLL"] = [_lt(ro[0][m], ro[1][m]) for m in MC]
        if ce is not None and pe is not None:
            series["LEGMOM_BUY"] = series["LEGMOM_SELL"] = [leg_state(ce, pe, m) != 0 for m in MC]
            series["VWMR_CE"] = [_lt(ce[0][m], (1 - BAND) * ce[3][m]) for m in MC]
            series["VWMR_PE"] = [_lt(pe[0][m], (1 - BAND) * pe[3][m]) for m in MC]
        for r, s in series.items():
            c["sig"][r] += any(s)
            c["flips"][r] += sum(1 for a, b in zip([False] + s[:-1], s) if b and not a)
        if ok:
            try:
                w, sd, mp_ = walls(d, tp, T0), oi_side(d, tp, T1), max_pain(d, tp, T1)
                s = E.spot_at(d, T1)
            except _ERR:
                continue
            c["sig"]["OIWALL"] += w is not None
            c["sig"]["OICHG"] += sd != 0
            c["sig"]["MAXPAIN"] += mp_ is not None and abs(s - mp_) >= tp.step
            for key, val in (("oichg_up", sd > 0), ("oichg_dn", sd < 0),
                             ("mp_above", mp_ is not None and s - mp_ >= tp.step),
                             ("mp_below", mp_ is not None and mp_ - s >= tp.step)):
                c["dir"][key] = c["dir"].get(key, 0) + bool(val)
    return c


def collect(ps):
    """The parts of a run put together in session order: sessions, OI-valid sessions, the three trade tables, references."""
    sessions = sorted(d for p in ps for d in p["sessions"])
    oi_sessions = sorted(d for p in ps for d in p["oi"])
    merge = lambda key, names: {v: sorted((t for p in ps for t in p[key][v]), key=lambda t: t["entry_date"])
                                for v in names}
    tr, tr2, trl = (merge(k, VARIANTS) for k in ("tr", "tr2", "trl"))
    return sessions, oi_sessions, tr, tr2, trl, merge("ref", ps[0]["ref"])


def _pool(fn, data_dir, sym, jobs, n_parts=8):
    args = [(data_dir, sym, (i, n_parts)) for i in range(n_parts)]
    if jobs <= 1:
        return [fn(a) for a in args]
    with mp.Pool(jobs) as pool:
        return pool.map(fn, args, chunksize=1)


def evaluate(sessions, oi_sessions, tr, tr2, trl, ref):
    RO.N_LAB, RO.N_STUDY = N_LAB, N_STUDY
    sess_of = {v: (oi_sessions if era == "oi" else sessions) for v, (_n, _k, era) in VARIANTS.items()}
    srs = []
    for v in VARIANTS:
        _xs, mu, sd = RO._daily_sr(tr[v], sess_of[v])
        srs.append(mu / sd if sd else 0.0)
    m = sum(srs) / len(srs)
    vs = max(sum((x - m) ** 2 for x in srs) / (len(srs) - 1), 1e-6)
    res = []
    for v in VARIANTS:
        ts, ss = tr[v], sess_of[v]
        r = RO.judge(v, ts, ss, vs)
        r["screen"] = bool(r["screen"])               # a numpy bool would be written to the report as the text "False"
        r["final_ok"] = None if r["final_ok"] is None else bool(r["final_ok"])
        cut = ss[int(len(ss) * P.DISCOVERY_FRAC)]
        r["sessions"], r["final_from"] = len(ss), cut
        r["years_ok"] = bool(B2.year_ok(ts))
        r["round_trips"] = sum(t.get("n_sub", 1) for t in ts)
        r["gross"], r["cost"] = round(sum(t["gross"] for t in ts), 2), round(sum(t["cost"] for t in ts), 2)
        r["corr"] = {k: R2.corr(ts, rt, ss) for k, rt in ref.items()}
        cs = list(r["corr"].values())
        r["same_bet"] = any(x is None for x in cs) or max(cs) >= CORR_MAX
        r["passes"] = False
        if r["screen"]:
            fin = lambda rows: [t["net"] for t in rows if t["entry_date"] >= cut]
            r["final_2x"] = round(sum(fin(tr2[v])), 2)
            r["final_late"] = round(sum(fin(trl[v])), 2)
            r["final_no_best3"] = round(sum(sorted(fin(ts))[:-3]), 2)
            r["passes"] = bool(r["final"]["net"] > 0 and r["final"]["pf"] >= FINAL_PF and r["years_ok"]
                               and r["final_2x"] > 0 and r["final_no_best3"] > 0 and r["final_late"] > 0)
        res.append(r)
    def both(a, b):                                   # the sessions on which both rules could trade
        sb = set(sess_of[b])
        return [x for x in sess_of[a] if x in sb]

    add = []
    for r in sorted((r for r in res if r["passes"] and not r["same_bet"]), key=lambda r: -r["final"]["pf"]):
        if all((R2.corr(tr[r["id"]], tr[k], both(r["id"], k)) or 0) < CORR_MAX for k in add):
            add.append(r["id"])
    return {"n_trials": N_LAB + N_STUDY, "sessions": len(sessions), "first": sessions[0], "last": sessions[-1],
            "oi_sessions": len(oi_sessions), "oi_first": oi_sessions[0] if oi_sessions else None,
            "oi_last": oi_sessions[-1] if oi_sessions else None, "var_sr": vs, "results": res, "add": add,
            "same_bet_passers": [r["id"] for r in res if r["passes"] and r["same_bet"]],
            "proven": [r["id"] for r in res if r["proven"]],
            "refs": {k: {"trades": len(t), "net": round(sum(x["net"] for x in t), 2)} for k, t in ref.items()}}


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    opt = {}
    for k in ("--out", "--jobs", "--sym"):
        if k in argv:
            i = argv.index(k)
            opt[k] = argv[i + 1]
            del argv[i:i + 2]
    check = "--data-check" in argv
    if check:
        argv.remove("--data-check")
    sym, jobs = opt.get("--sym", "NIFTY"), int(opt.get("--jobs", 4))
    if check:
        cs = _pool(data_check, argv[0], sym, jobs)
        sess = sorted(d for c in cs for d in c["sessions"])
        oi = sorted(d for c in cs for d in c["oi"])
        rep = {"symbol": sym, "sessions": len(sess), "first": sess[0], "last": sess[-1],
               "expiry_sessions": sum(c["exp"] for c in cs), "oi_sessions": len(oi),
               "oi_first": oi[0] if oi else None, "oi_last": oi[-1] if oi else None,
               "oi_is_a_prefix": oi == sess[:len(oi)],
               "days_with_a_signal": {r: sum(c["sig"][r] for c in cs) for r in RULES},
               "entry_signals": {r: sum(c["flips"][r] for c in cs) for r in RULES},
               "directions": {k: sum(c["dir"].get(k, 0) for c in cs) for k in
                              ("oichg_up", "oichg_dn", "mp_above", "mp_below")}}
        print(json.dumps(rep, indent=1))
        return 0
    sessions, oi_sessions, tr, tr2, trl, ref = collect(_pool(work, argv[0], sym, jobs))
    rep = evaluate(sessions, oi_sessions, tr, tr2, trl, ref)
    rep["symbol"] = sym
    print(json.dumps(rep, indent=1, default=str))
    if "--out" in opt:
        with open(opt["--out"], "w") as f:
            json.dump({"report": rep, "trades": tr, "trades_2x": tr2, "trades_late": trl, "ref": ref}, f, default=str)
    return 0


if __name__ == "__main__":
    sys.exit(main())
