"""
stratlab/builder_engine.py — evaluates builder candidates (stratlab/builder_grammar.py) on a data source
(stratlab/builder_source.py) under the frozen rule builder_rule.json. Research only: no order, no agent.

Reused, not copied: the signal blocks are datagen_features' rule functions (plus four small blocks below), the fill /
cost model is datagen_run._trade (2 bps per side stocks / 1 bps index, 5 / 2.5 bps stress, costs.round_trip_cost:
equity_mis, equity_cnc for delivery longs, future for stock / index futures), the gates are datagen's DISCOVERY gates
and protocol.screen / protocol.final_verdict, DSR is trials.dsr, options run through nsedata's real-option simulator
(stratlab/builder_options.py).

EXECUTION
  minute grid  entry at the open of the first bar at / after the entry minute (the summary field, datagen's rule);
               exits: a summary field of the same session (time), the next 09:15 auction (overnight), 15:21 h sessions
               later (hold_m), or a WALK over that session's 1-minute bars: time_min (the first bar at / after entry + m),
               bracket (stop / target at a distance from the entry price; the stop wins when one bar touches both; a
               bar opening through the stop fills at its open; a target needs one tick through, sim.target_fill),
               signal (a 1-minute close on the wrong side of the session VWAP -> the next bar's open); every walk ends
               at 15:15 (intraday) or entry + 30 minutes (scalping) at that bar's open. Slippage on every fill.
  daily grid   decided in the evening of t, entered at the open of t+1; hold h = the close of t+h; bracket on the
               daily high / low (stop first; a gap through the stop fills at the open; target at its price, or the open
               when it opens beyond); signal = a close through its 10-session mean against the trade -> the next open;
               a hold passing the window end exits at the window's last close (datagen's rule).
  index        NIFTY official daily bars (2012 ->) / BANKNIFTY daily bars from its 1-minute bars (2016 ->) on the daily
               grid; the index minute rows on the minute grid; 1 lot (sim.LOT_SIZES), 1 bps.
  eligibility  datagen's: point-in-time universe member on the decision day, a listed stock future for futures /
               shorts, events_daily's corporate-action exclusions, the dirty-link rule and special sessions on the
               minute grid, <= 10 entries a day (strongest first), one open position per symbol.
MARKET TYPE    market_types(): per daily session from closes up to that session; a daily-grid decision on t uses t's,
               a minute-grid decision on t uses the previous daily session's.
UNIVERSE       (grammar bg2; a bg1 candidate uses its implicit one) the stock rows a candidate may trade, applied to
               its trigger cells and to the eligible cells of its controls (src.universe_lists(): "base" = the 97
               NIFTY-100 names, "extra" = the data layer's added NIFTY 200 names):
                 minute grid  NIFTY100 = the base rows; NIFTY200 = the base rows + every extra row with COMPLETE minute
                              data over the split (complete_rows: bars on >= 98 % of the minute sessions from the
                              calendar's first session to T, incl. one of the first 5 and one of the last 5)
                 daily grid   TOP500 = every point-in-time top-500 member (no filter); NIFTY100 / NIFTY200 = members
                              whose symbol is in the base / base + extra lists (+ the base's old symbols)
               a forward run uses the names frozen at the proof (Job.names), never a recomputed list.
SIZE           the rupee size of a stock trade comes from the candidate's size regime (grammar bg3: Candidate.size) and
               the cost kind the trade is booked at (cost_kind): SIZE_TABLES. "" (every bg1 / bg2 candidate, bg3's
               unchanged twins): Rs 1 lakh everywhere (builder/v1). "c10" (builder/v3, Rs 10 lakh capital per agent):
               Rs 5 lakh per MIS trade (<= 10 entries a day x Rs 5 L x 20 % intraday margin = Rs 10 L) and per stock
               trade at futures costs (about one real lot, ~20 % margin), Rs 1 lakh per CNC delivery long (delivery
               fees are proportional). Index futures stay 1 real lot. Option lots under "c10" follow the capital
               (builder_options.option_lots / OPTION_SIZES: Rs 1 lakh of premium or of maximum loss, Rs 5 lakh of
               naked margin, decided from the entry fills); a bg1 / bg2 option candidate trades 1 lot. A candidate
               carries its regime in its key and JSON, so a pending v1 / v2 batch and a promoted v1 / v2 strategy keep
               their size; apply_rule() checks the batch rule's costs.size_rs against the tables (a mismatch is
               refused).
"""
from __future__ import annotations

import dataclasses
import math
import os
import time

import numpy as np

from . import builder_grammar as G
from . import datagen_features as F
from . import datagen_run as R
from . import protocol as P
from . import sim
from . import trials as TR

MT_CODE = {m: i for i, m in enumerate(G.MARKET_TYPES)}
SMA_N, SLOPE_N, VIX_N, VIX_MIN, VIX_Q = 50, 10, 252, 200, 0.75
MAX_PER_DAY = R.MAX_PER_DAY
NOTIONAL = R.NOTIONAL
# Rs per stock trade by size regime (Candidate.size) and cost kind; the c10 row is builder_rule_v3.json costs.size_rs
SIZE_TABLES = {
    G.SIZE_LEGACY: {"equity_mis": NOTIONAL, "equity_cnc": NOTIONAL, "future": NOTIONAL},
    G.SIZE_C10: {"equity_mis": 5.0 * NOTIONAL, "equity_cnc": NOTIONAL, "future": 5.0 * NOTIONAL},
}


class SizeMismatch(RuntimeError):
    pass


def trade_notional(c: G.Candidate, kind: str, sizes: dict | None = None) -> float:
    """Rs of one stock trade of candidate c booked at cost kind `kind`."""
    return float((sizes or SIZE_TABLES)[c.size][kind])
ENTRY_MIN = G.ENTRY_ALL               # ENTRY_MIN + the bg15 11:00 entry (lookups only)
SQUARE_MIN = 915
SCALP_MAX_MIN = 30


# ══════════════════════════════════════════════════════════════════════════
# market types (point-in-time)
# ══════════════════════════════════════════════════════════════════════════
def market_types(close: np.ndarray, vix: np.ndarray) -> np.ndarray:
    """int8 per session: 0 RISING, 1 FALLING, 2 SIDEWAYS, 3 HIGH_VOL, -1 unknown. Session t uses closes <= t only."""
    c = np.asarray(close, float)
    v = np.asarray(vix, float)
    T = len(c)
    out = np.full(T, -1, np.int8)
    sma = np.full(T, np.nan)
    for t in range(SMA_N - 1, T):
        w = c[t - SMA_N + 1:t + 1]
        if np.isfinite(w).all():
            sma[t] = w.mean()
    for t in range(T):
        if not np.isfinite(c[t]):
            continue
        hv = False
        if np.isfinite(v[t]):
            w = v[max(0, t - VIX_N):t]
            w = w[np.isfinite(w)]
            if len(w) >= VIX_MIN and float((w < v[t]).mean()) >= VIX_Q:
                hv = True
        if hv:
            out[t] = 3
            continue
        if t < SLOPE_N or not (np.isfinite(sma[t]) and np.isfinite(sma[t - SLOPE_N])):
            continue
        if c[t] > sma[t] and sma[t] > sma[t - SLOPE_N]:
            out[t] = 0
        elif c[t] < sma[t] and sma[t] < sma[t - SLOPE_N]:
            out[t] = 1
        else:
            out[t] = 2
    return out


# ══════════════════════════════════════════════════════════════════════════
# extra blocks (same conventions as datagen_features: value at t uses columns <= t)
# ══════════════════════════════════════════════════════════════════════════
def r_vol_shock(ctx, k: float, day: str):
    """Volume >= k x its 20-session mean on a >= 2 % up / down day: trade with the move (attention continuation)."""
    vr, r1 = ctx.d("vr"), ctx.d("ret1")
    if day == "up":
        return F._out((vr >= k) & (r1 >= 0.02), 1, vr)
    return F._out((vr >= k) & (r1 <= -0.02), -1, vr)


def r_vix_spike_index(ctx, x: float):
    vc = ctx.d("vix_chg")
    return F._out((vc >= x - 1e-12)[None, :], 1, 1.0)


def r_nifty_move(ctx, x: float, mode: str):
    """NIFTY 50 falls >= x close to close: long the index (rebound)."""
    r = ctx.d("nifty_ret1")
    return F._out((r <= -x + 1e-12)[None, :], 1, np.abs(r)[None, :])


def r_index_gap(ctx, g: float, mode: str):
    """Index rows of the minute grid: |opening gap| >= g (<= 5 %): fade (against) or go (with)."""
    M = ctx.minute
    gap = ctx.m("gap")
    m = np.zeros(M.shape, bool)
    for nm in F.INDEX_MIN:
        m[M.six[nm]] = True
    trig = m & (np.abs(gap) >= g - 1e-12) & (np.abs(gap) <= 0.05) & ctx.m("prev_ok")
    side = -F._sgn(gap) if mode == "fade" else F._sgn(gap)
    return F._out(trig, side, np.abs(gap))


# ── builder/v6 (bg6): price-history blocks on the daily grid (stocks) ──────────────────────────────────────────────
def _roll(x, n: int, how: str, min_count: int, include_current: bool = True) -> np.ndarray:
    """Rolling max / min / mean over the last n sessions per symbol (rows), NaN-aware; NaN with < min_count values."""
    import pandas as pd
    df = pd.DataFrame(np.asarray(x, float).T)
    if not include_current:
        df = df.shift(1)
    return getattr(df.rolling(n, min_periods=min_count), how)().to_numpy().T


def ca_clean(P, n: int) -> np.ndarray:
    """[symbols x sessions] True where no corporate-action exclusion day of the symbol falls in the last n sessions
    (today included): a price-history signal never compares across a split / bonus / large dividend."""
    T = len(P.cal)
    E = np.zeros(P.shape, float)
    for s, ds in (P.excl or {}).items():
        ds = np.asarray(ds, np.int64)
        if not len(ds):
            continue
        idx = np.searchsorted(P.cal, ds)
        ok = idx < T
        idx = idx[ok]
        E[int(s), idx] = 1.0          # an exclusion between sessions counts on the next session
    cs = np.cumsum(E, axis=1)
    w = cs.copy()
    w[:, n:] -= cs[:, :-n]
    return w == 0


def _fin(x) -> np.ndarray:
    return np.where(np.isfinite(x), x, np.nan)


def r_st_reversal(ctx, x: float, mode: str):
    """Short-term reversal: the 5-session return <= -x (losers: long) / >= x (winners: short)."""
    P = ctx.daily
    r5 = ctx.d("ret5")
    ok = ca_clean(P, 6)
    if mode == "losers":
        return F._out(ok & (r5 <= -x + 1e-12), 1, np.abs(r5))
    return F._out(ok & (r5 >= x - 1e-12), -1, np.abs(r5))


def r_high52(ctx, x: float):
    """52-week high: the close is within x of its highest close of the last 252 sessions (today included): long."""
    P = ctx.daily
    hi = _roll(P.c, 252, "max", 200)
    ok = ca_clean(P, 253)
    near = P.c / hi
    return F._out(ok & np.isfinite(near) & (near >= 1.0 - x - 1e-12), 1, _fin(ctx.d("ret20")))


def r_mom12_1(ctx, m: float):
    """12-1 momentum: the return from 252 to 21 sessions ago >= m: long."""
    P = ctx.daily
    mom = F.lag(P.c, 21) / F.lag(P.c, 252) - 1.0
    ok = ca_clean(P, 253)
    return F._out(ok & np.isfinite(mom) & (mom >= m - 1e-12), 1, _fin(mom))


def r_ma200(ctx, k: float, mode: str):
    """The close crosses its 200-session mean today (up: from below; down: from above) on volume >= k x its 20-session
    mean: with the cross."""
    P = ctx.daily
    sma = _roll(P.c, 200, "mean", 180)
    ok = ca_clean(P, 201)
    vr = ctx.d("vr")
    c1, s1 = F.lag(P.c, 1), F.lag(sma, 1)
    if mode == "up":
        return F._out(ok & (P.c > sma) & (c1 <= s1) & (vr >= k), 1, _fin(vr))
    return F._out(ok & (P.c < sma) & (c1 >= s1) & (vr >= k), -1, _fin(vr))


def r_breakout20(ctx, k: float, mode: str):
    """20-session breakout: the close above the highest high (up: long) / below the lowest low (down: short) of the
    previous 20 sessions on volume >= k x its 20-session mean."""
    P = ctx.daily
    ok = ca_clean(P, 21)
    vr = ctx.d("vr")
    if mode == "up":
        hi = _roll(P.h, 20, "max", 18, include_current=False)
        return F._out(ok & (P.c > hi) & (vr >= k), 1, _fin(vr))
    lo = _roll(P.l, 20, "min", 18, include_current=False)
    return F._out(ok & (P.c < lo) & (vr >= k), -1, _fin(vr))


# ── builder/v7 (bg7): long-only daily mean-reversion / continuation blocks (stocks) ──────────────────────────────
def _sma200(P):
    return _roll(P.c, 200, "mean", 180)


def rsi2(c) -> np.ndarray:
    """Wilder RSI(2) of each row's closes (NaN until defined)."""
    import pandas as pd
    df = pd.DataFrame(np.asarray(c, float).T)
    d = df.diff()
    up = d.clip(lower=0).ewm(alpha=0.5, adjust=False, min_periods=2).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=0.5, adjust=False, min_periods=2).mean()
    with np.errstate(invalid="ignore", divide="ignore"):
        r = 100.0 - 100.0 / (1.0 + up / dn)
    r = r.where(~((dn == 0) & (up > 0)), 100.0).where(~((dn == 0) & (up == 0)), 50.0)
    return r.to_numpy().T


def r_rsi2_dip(ctx, thr: float):
    """RSI(2) <= thr while the close is above its 200-session mean (a dip inside an uptrend): long."""
    P = ctx.daily
    r = rsi2(P.c)
    ok = ca_clean(P, 201)
    return F._out(ok & np.isfinite(r) & (r <= thr + 1e-12) & (P.c > _sma200(P)), 1, _fin(100.0 - r))


def r_ibs_low(ctx, x: float):
    """Internal bar strength (close - low) / (high - low) <= x above the 200-session mean: long."""
    P = ctx.daily
    rng = P.h - P.l
    with np.errstate(invalid="ignore", divide="ignore"):
        ibs = (P.c - P.l) / rng
    ok = ca_clean(P, 201) & (rng > 0)
    return F._out(ok & np.isfinite(ibs) & (ibs <= x + 1e-12) & (P.c > _sma200(P)), 1, _fin(1.0 - ibs))


def r_down_streak(ctx, n: int):
    """n consecutive lower closes above the 200-session mean: long."""
    P = ctx.daily
    dn = np.ones(P.shape, bool)
    for k in range(int(n)):
        cur = P.c if k == 0 else F.lag(P.c, k)
        dn &= cur < F.lag(P.c, k + 1)
    ok = ca_clean(P, 201)
    move = np.abs(P.c / F.lag(P.c, n) - 1.0)
    return F._out(ok & dn & (P.c > _sma200(P)), 1, _fin(move))


def r_nr7_up(ctx, p: float):
    """NR7: today's high-low range is the narrowest of the last 7 sessions and the close sits in the top (1 - p) of
    it: long (volatility contraction resolving up)."""
    P = ctx.daily
    rng = P.h - P.l
    mn = _roll(rng, 7, "min", 7)
    with np.errstate(invalid="ignore", divide="ignore"):
        pos = (P.c - P.l) / rng
    ok = ca_clean(P, 8) & (rng > 0)
    return F._out(ok & np.isfinite(pos) & (rng <= mn + 1e-12) & (pos >= p - 1e-12), 1, _fin(P.c / rng))


def r_gap_up_hold(ctx, g: float):
    """The stock opens >= g above yesterday's close and closes at / above its open (the gap holds): long."""
    P = ctx.daily
    gap = P.o / F.lag(P.c, 1) - 1.0
    ok = ca_clean(P, 2)
    return F._out(ok & np.isfinite(gap) & (gap >= g - 1e-12) & (gap <= 0.20) & (P.c >= P.o), 1, _fin(gap))


# the SELL side of bg7: the mirror images (a spike inside a downtrend, a gap down that holds ...): short
def r_rsi2_spike(ctx, thr: float):
    """RSI(2) >= 100 - thr while the close is below its 200-session mean (a rally inside a downtrend): short."""
    P = ctx.daily
    r = rsi2(P.c)
    ok = ca_clean(P, 201)
    return F._out(ok & np.isfinite(r) & (r >= 100.0 - thr - 1e-12) & (P.c < _sma200(P)), -1, _fin(r))


def r_ibs_high(ctx, x: float):
    """Internal bar strength >= 1 - x below the 200-session mean: short."""
    P = ctx.daily
    rng = P.h - P.l
    with np.errstate(invalid="ignore", divide="ignore"):
        ibs = (P.c - P.l) / rng
    ok = ca_clean(P, 201) & (rng > 0)
    return F._out(ok & np.isfinite(ibs) & (ibs >= 1.0 - x - 1e-12) & (P.c < _sma200(P)), -1, _fin(ibs))


def r_up_streak(ctx, n: int):
    """n consecutive higher closes below the 200-session mean: short."""
    P = ctx.daily
    upm = np.ones(P.shape, bool)
    for k in range(int(n)):
        cur = P.c if k == 0 else F.lag(P.c, k)
        upm &= cur > F.lag(P.c, k + 1)
    ok = ca_clean(P, 201)
    move = np.abs(P.c / F.lag(P.c, n) - 1.0)
    return F._out(ok & upm & (P.c < _sma200(P)), -1, _fin(move))


def r_nr7_down(ctx, p: float):
    """NR7 with the close in the bottom (1 - p) of the range: short."""
    P = ctx.daily
    rng = P.h - P.l
    mn = _roll(rng, 7, "min", 7)
    with np.errstate(invalid="ignore", divide="ignore"):
        pos = (P.c - P.l) / rng
    ok = ca_clean(P, 8) & (rng > 0)
    return F._out(ok & np.isfinite(pos) & (rng <= mn + 1e-12) & (pos <= 1.0 - p + 1e-12), -1, _fin(P.c / rng))


def r_gap_down_hold(ctx, g: float):
    """The stock opens >= g below yesterday's close and closes at / below its open (the gap holds): short."""
    P = ctx.daily
    gap = P.o / F.lag(P.c, 1) - 1.0
    ok = ca_clean(P, 2)
    return F._out(ok & np.isfinite(gap) & (gap <= -g + 1e-12) & (gap >= -0.20) & (P.c <= P.o), -1, _fin(-gap))


# ── bg7: index blocks (options / index futures) on NIFTY 50's daily open / close and India VIX ──────────────────────
def _nifty(ctx):
    P = ctx.daily
    return np.asarray(P.nifty["o"], float), np.asarray(P.nifty["c"], float)


def _row(x):
    return np.asarray(x, float)[None, :]


def r_idx_rsi2(ctx, thr: float, mode: str):
    """NIFTY 50 RSI(2) <= thr above its 200-session mean (dip: long) / >= 100 - thr below it (spike: short)."""
    _o, c = _nifty(ctx)
    r = rsi2(c[None, :])[0]
    sma = _roll(c[None, :], 200, "mean", 180)[0]
    if mode == "dip":
        return F._out(_row(np.isfinite(r) & (r <= thr + 1e-12) & (c > sma)) > 0, 1, _row(100.0 - r))
    return F._out(_row(np.isfinite(r) & (r >= 100.0 - thr - 1e-12) & (c < sma)) > 0, -1, _row(r))


def r_idx_streak(ctx, n: int, mode: str):
    """n lower closes in a row of NIFTY 50 above its 200-session mean (down: long) / n higher closes below it (up:
    short)."""
    _o, c = _nifty(ctx)
    c2 = c[None, :]
    sma = _roll(c2, 200, "mean", 180)[0]
    m = np.ones(len(c), bool)
    for k in range(int(n)):
        cur = c2 if k == 0 else F.lag(c2, k)
        m &= ((cur < F.lag(c2, k + 1)) if mode == "down" else (cur > F.lag(c2, k + 1)))[0]
    move = np.abs(c / F.lag(c2, int(n))[0] - 1.0)
    if mode == "down":
        return F._out(_row(m & (c > sma)) > 0, 1, _row(move))
    return F._out(_row(m & (c < sma)) > 0, -1, _row(move))


def r_idx_tom(ctx):
    """Turn of the month: the last session of a calendar month (entered at the next open = the first session of the
    new month): long."""
    cal = np.asarray(ctx.daily.cal, np.int64)
    last = np.zeros(len(cal), bool)
    last[:-1] = (cal[:-1] // 100) != (cal[1:] // 100)
    return F._out(_row(last) > 0, 1, _row(np.ones(len(cal))))


def r_idx_ma200(ctx, mode: str):
    """NIFTY 50 closes across its 200-session mean today (up: long / down: short)."""
    _o, c = _nifty(ctx)
    c2 = c[None, :]
    sma = _roll(c2, 200, "mean", 180)[0]
    c1, s1 = F.lag(c2, 1)[0], np.r_[np.nan, sma[:-1]]
    if mode == "up":
        return F._out(_row((c > sma) & (c1 <= s1)) > 0, 1, _row(np.abs(c / sma - 1.0)))
    return F._out(_row((c < sma) & (c1 >= s1)) > 0, -1, _row(np.abs(c / sma - 1.0)))


def r_idx_breakout(ctx, mode: str):
    """NIFTY 50 closes above the highest (up: long) / below the lowest (down: short) close of the previous 20
    sessions."""
    _o, c = _nifty(ctx)
    c2 = c[None, :]
    if mode == "up":
        hi = _roll(c2, 20, "max", 18, include_current=False)[0]
        return F._out(_row(c > hi) > 0, 1, _row(np.abs(c / hi - 1.0)))
    lo = _roll(c2, 20, "min", 18, include_current=False)[0]
    return F._out(_row(c < lo) > 0, -1, _row(np.abs(c / lo - 1.0)))


def r_idx_gap_hold(ctx, g: float, mode: str):
    """NIFTY 50 opens >= g above (up: long) / below (down: short) yesterday's close and closes beyond its open."""
    o, c = _nifty(ctx)
    gap = o / F.lag(c[None, :], 1)[0] - 1.0
    if mode == "up":
        return F._out(_row(np.isfinite(gap) & (gap >= g - 1e-12) & (c >= o)) > 0, 1, _row(np.abs(gap)))
    return F._out(_row(np.isfinite(gap) & (gap <= -g + 1e-12) & (c <= o)) > 0, -1, _row(np.abs(gap)))


def r_vix_drop(ctx, x: float):
    """India VIX falls >= x today (fear unwinding): long the index."""
    vc = ctx.d("vix_chg")
    return F._out((np.isfinite(vc) & (vc <= -x + 1e-12))[None, :], 1, np.abs(vc)[None, :])


# ── bg7: intraday momentum (minute grid, stocks): the day's move so far predicts the last hour ──────────────────
def r_halfhour_mom(ctx, x: float, src: str):
    """The stock's return from yesterday's close to 09:44 (open30) / to 14:29 (day) is >= x in size: trade WITH it
    from 14:30 (intraday momentum, Gao-Han-Li-Zhou 2018)."""
    M = ctx.minute
    Fm = M.f
    r = (Fm["c0944"] if src == "open30" else Fm["c1429"]) / Fm["pc"] - 1.0
    trig = F._stock_rows(M, np.isfinite(r) & (np.abs(r) >= x - 1e-12) & (np.abs(r) <= F.MAX_GAP) & ctx.m("prev_ok"))
    return F._out(trig, F._sgn(r), np.abs(r))


# ── bg8: scheduled-event blocks (swing longs). Weekday counts to the event, so a backtest and the live forward run
# (whose data ends before the event) decide identically; an exchange holiday in between shifts the exit one session.
def _cal_dates(cal) -> np.ndarray:
    c = np.asarray(cal, np.int64)
    return np.array([f"{d // 10000:04d}-{d // 100 % 100:02d}-{d % 100:02d}" for d in c], dtype="datetime64[D]")


def _d64(d: int):
    return np.datetime64(f"{d // 10000:04d}-{d // 100 % 100:02d}-{d % 100:02d}", "D")


def bm_next(ctx) -> np.ndarray:
    """[symbols x sessions] int16: weekdays from session t to the next RESULTS board meeting whose notice was public
    by t's close (15:30), 0 = none known. From <events>/boardmeet.csv.gz (notice_ts, meeting_date, is_results); frozen
    in the batch bundle as f_bm_next."""
    key = "d:bm_next"
    if key in ctx._c:
        return ctx._c[key]
    import csv
    import gzip
    P = ctx.daily
    cal = np.asarray(P.cal, np.int64)
    T = len(cal)
    out = np.zeros(P.shape, np.int16)
    path = os.path.join(F.EVENTS, "boardmeet.csv.gz")
    if os.path.exists(path) and T:
        dates = _cal_dates(cal)
        closes = cal * 10000 + 1530
        with gzip.open(path, "rt", newline="") as fh:
            for r in csv.DictReader(fh):
                if r.get("is_results") != "1":
                    continue
                s_ = P.six.get((r.get("symbol") or "").strip().upper())
                nt, md = r.get("notice_ts") or "", r.get("meeting_date") or ""
                if s_ is None or len(nt) < 16 or len(md) < 10:
                    continue
                ts = int(nt[0:4] + nt[5:7] + nt[8:10] + nt[11:13] + nt[14:16])
                m = int(md.replace("-", ""))
                j = int(np.searchsorted(closes, ts, side="right"))       # first session whose close is after it
                k = int(np.searchsorted(cal, m))                          # sessions strictly before the meeting
                if j >= min(k, T):
                    continue
                nb = np.busday_count(dates[j:min(k, T)], _d64(m)).astype(np.int16)
                cur = out[s_, j:min(k, T)]
                out[s_, j:min(k, T)] = np.where((cur == 0) | ((nb > 0) & (nb < cur)), nb, cur)
    ctx._c[key] = out
    return out


def r_pre_results(ctx, lead: int):
    """Results run-up (the earnings-announcement premium, Frazzini-Lamont 2007): a results board meeting is 2 .. lead
    weekdays away (its notice public by today's close): buy at the next open, sell at the close before the meeting
    (hold = weekdays to the meeting - 1, the "event" exit)."""
    nb = bm_next(ctx).astype(np.int64)
    trig = (nb >= 2) & (nb <= int(lead))
    hold = np.where(trig, nb - 1, 0).astype(np.int32)
    return F._out(trig, 1, np.where(trig, 1.0 / np.maximum(nb, 1), np.nan), hold)


def r_div_runup(ctx, y: float):
    """Dividend run-up: a dividend >= y of the close, known by today, with the ex-date 6 weekdays away: buy at the next
    open, sell at the close of the last cum-dividend session (hold 5)."""
    P = ctx.daily
    cal = np.asarray(P.cal, np.int64)
    trig = np.zeros(P.shape, bool)
    rank = np.full(P.shape, np.nan)
    if len(cal):
        dates = _cal_dates(cal)
        for i, kn, ex, dv in ctx.d("ca")["dividend"]:
            nb = np.busday_count(dates, _d64(int(ex)))
            for t in np.nonzero(nb == 6)[0]:
                c = P.c[i, t]
                if kn <= int(cal[t]) and np.isfinite(c) and c > 0 and dv / c >= y - 1e-12:
                    trig[i, t], rank[i, t] = True, dv / c
    hold = np.where(trig, 5, 0).astype(np.int32)
    return F._out(trig, 1, rank, hold)


# ── bg9: statistical arbitrage (pairs) on the daily grid and the index volatility risk premium ──────────────────
PAIR_LOOK = 250        # sessions of daily log returns the peer is chosen on (all strictly before the month's first session)
PAIR_MIN_CORR = 0.6    # a stock without a peer this correlated has no pair that month
PAIR_Z = 60            # sessions of the log-price spread the z-score is measured over (today included)


def pair_z(ctx) -> np.ndarray:
    """[symbols x sessions] z-score of log(close / peer close) over the last PAIR_Z sessions (today included), NaN when
    the stock has no peer. The peer = the most correlated OTHER stock over the PAIR_LOOK daily log returns before the
    first session of the calendar month (point in time: chosen only among members of that session with a complete
    return window, |corr| >= PAIR_MIN_CORR), kept for every session of that month; both legs free of a
    corporate-action exclusion in the window (ca_clean)."""
    key = "d:pair_z"
    if key in ctx._c:
        return ctx._c[key]
    P = ctx.daily
    cal = np.asarray(P.cal, np.int64)
    S, T = P.shape
    out = np.full((S, T), np.nan)
    c = np.asarray(P.c, float)
    with np.errstate(divide="ignore", invalid="ignore"):
        lc = np.where(np.isfinite(c) & (c > 0), np.log(c), np.nan)
    lr = np.full((S, T), np.nan)
    lr[:, 1:] = lc[:, 1:] - lc[:, :-1]
    clean = ca_clean(P, PAIR_Z + 1)
    member = np.asarray(P.member, bool)
    starts = [t for t in range(1, T) if cal[t] // 100 != cal[t - 1] // 100] if T else []
    bounds = list(zip(starts, starts[1:] + [T]))
    for t0, t1 in bounds:
        if t0 < PAIR_LOOK + 1:
            continue
        win = lr[:, t0 - PAIR_LOOK:t0]
        pool = np.where(member[:, t0] & np.all(np.isfinite(win), axis=1))[0]
        if len(pool) < 3:
            continue
        x = win[pool]
        x = x - x.mean(axis=1, keepdims=True)
        sd = np.sqrt((x * x).sum(axis=1))
        ok = sd > 0
        pool, x, sd = pool[ok], x[ok], sd[ok]
        if len(pool) < 3:
            continue
        cor = (x @ x.T) / np.outer(sd, sd)
        np.fill_diagonal(cor, -np.inf)
        best = np.argmax(cor, axis=1)
        good = cor[np.arange(len(pool)), best] >= PAIR_MIN_CORR
        lo = max(t0 - PAIR_Z + 1, 0)
        for k in np.where(good)[0]:
            i, j = int(pool[k]), int(pool[best[k]])
            sp = lc[i, lo:t1] - lc[j, lo:t1]
            if len(sp) < PAIR_Z:
                continue
            W = np.lib.stride_tricks.sliding_window_view(sp, PAIR_Z)     # row r ends at session lo + r + PAIR_Z - 1
            r0 = t0 - lo - PAIR_Z + 1
            W = W[r0:]
            with np.errstate(invalid="ignore", divide="ignore"):
                m, v = W.mean(axis=1), W.std(axis=1, ddof=1)
                zz = (W[:, -1] - m) / v
            okz = np.all(np.isfinite(W), axis=1) & (v > 0) & clean[i, t0:t1] & clean[j, t0:t1]
            out[i, t0:t1] = np.where(okz, zz, np.nan)
    ctx._c[key] = out
    return out


def r_pair_rev(ctx, z: float, mode: str):
    """Pairs reversion: the stock's spread to its peer is <= -z (laggard: long, it catches up) / >= z (leader: short,
    it gives back)."""
    zz = pair_z(ctx)
    fin = np.isfinite(zz)
    if mode == "laggard":
        return F._out(fin & (zz <= -z + 1e-12), 1, np.abs(np.where(fin, zz, np.nan)))
    return F._out(fin & (zz >= z - 1e-12), -1, np.abs(np.where(fin, zz, np.nan)))


def nifty_rv20(ctx) -> np.ndarray:
    """[sessions] NIFTY 50's realised volatility, annualised in VIX points: stdev of the last 20 close-to-close log
    returns (today's included) x sqrt(252) x 100."""
    _o, c = _nifty(ctx)
    with np.errstate(divide="ignore", invalid="ignore"):
        lr = np.r_[np.nan, np.log(c[1:] / c[:-1])]
    sd = _roll(lr[None, :], 20, "std", 20)[0]
    return sd * np.sqrt(252.0) * 100.0


def r_vrp_rich(ctx, s: float, lvl: str):
    """Volatility risk premium: India VIX (implied) is >= s points above NIFTY's 20-session realised volatility
    (lvl 'high': and VIX is in the top half of its previous 252 sessions): sell premium (neutral structures)."""
    vix = np.asarray(ctx.daily.vix["c"], float)
    spread = vix - nifty_rv20(ctx)
    ok = np.isfinite(spread) & (spread >= s - 1e-12)
    if lvl == "high":
        vp = ctx.d("vix_pct")
        ok &= np.isfinite(vp) & (vp >= 0.5)
    return F._out(_row(ok) > 0, 1, _row(spread))


# ── bg10: relative opening strength (minute), overnight "tug of war" momentum and the MAX (lottery) effect ─────────
def r_rel_open30(ctx, x: float, mode: str):
    """The stock's 09:15 open -> 09:44 close return minus NIFTY 50's is >= x in size: with it (cont) / against it
    (fade) from 09:45."""
    M = ctx.minute
    Fm = M.f
    with np.errstate(divide="ignore", invalid="ignore"):
        r = Fm["c0944"] / Fm["o0915"] - 1.0
    nr = r[M.six["_NIFTY50_min"]][None, :]
    rel = r - nr
    trig = F._stock_rows(M, np.isfinite(rel) & (np.abs(rel) >= x - 1e-12) & (np.abs(r) <= F.MAX_GAP)
                         & ctx.m("prev_ok"))
    return F._out(trig, F._sgn(rel) if mode == "cont" else -F._sgn(rel), np.abs(rel))


def r_overnight_mom(ctx, x: float, mode: str):
    """Overnight momentum: the sum of the last 20 sessions' close -> next open log returns >= x (tug: while the sum of
    their open -> close returns is <= 0, Lou-Polk-Skouras 2019): long."""
    P = ctx.daily
    with np.errstate(divide="ignore", invalid="ignore"):
        on = np.log(P.o / F.lag(P.c, 1))
        intra = np.log(P.c / P.o)
    son = _roll(on, 20, "sum", 20)
    sin = _roll(intra, 20, "sum", 20)
    ok = ca_clean(P, 21) & np.isfinite(son) & (son >= x - 1e-12)
    if mode == "tug":
        ok &= np.isfinite(sin) & (sin <= 0.0)
    return F._out(ok, 1, _fin(son))


def r_max_lottery(ctx, x: float):
    """The MAX effect (Bali-Cakici-Whitelaw 2011): the stock's largest one-session return of the last 21 sessions
    (today included) is >= x: lottery-like stocks are over-bought and under-perform: short."""
    P = ctx.daily
    r1 = P.c / F.lag(P.c, 1) - 1.0
    mx = _roll(r1, 21, "max", 21)
    ok = ca_clean(P, 22) & np.isfinite(mx) & (mx >= x - 1e-12)
    return F._out(ok, -1, _fin(mx))


# ── bg12: classic chart indicators (EMA cross, MACD, Supertrend, Bollinger), daily stock grid, both sides ─────────
def _ema(x, span: int) -> np.ndarray:
    """EMA per symbol (rows) over sessions, adjust=False, NaN until `span` values (pandas ewm)."""
    import pandas as pd
    return pd.DataFrame(np.asarray(x, float).T).ewm(span=span, adjust=False, min_periods=span,
                                                     ignore_na=True).mean().to_numpy().T


def r_ema_cross(ctx, pair: str, mode: str):
    """EMA(fast) crosses EMA(slow) today (up: from below -> long; down: from above -> short); pair "10_30" / "20_50"."""
    P = ctx.daily
    f, sl = (int(v) for v in pair.split("_"))
    ef, es = _ema(P.c, f), _ema(P.c, sl)
    d = ef - es
    d1 = F.lag(d, 1)
    ok = ca_clean(P, sl + 1) & np.isfinite(d) & np.isfinite(d1)
    rank = _fin(np.abs(d) / P.c)
    if mode == "up":
        return F._out(ok & (d > 0) & (d1 <= 0), 1, rank)
    return F._out(ok & (d < 0) & (d1 >= 0), -1, rank)


def r_macd_cross(ctx, zero: str, mode: str):
    """MACD(12, 26) crosses its 9-session signal line today (up -> long / down -> short); zero "trend" = only while
    MACD is on the trade's side of zero, "any" = anywhere."""
    P = ctx.daily
    m = _ema(P.c, 12) - _ema(P.c, 26)
    sig = _ema(m, 9)
    h, h1 = m - sig, F.lag(m - sig, 1)
    ok = ca_clean(P, 40) & np.isfinite(h) & np.isfinite(h1)
    rank = _fin(np.abs(h) / P.c)
    if mode == "up":
        ok &= (h > 0) & (h1 <= 0)
        if zero == "trend":
            ok &= m > 0
        return F._out(ok, 1, rank)
    ok &= (h < 0) & (h1 >= 0)
    if zero == "trend":
        ok &= m < 0
    return F._out(ok, -1, rank)


def supertrend_dir(ctx, m: float, n: int = 10) -> np.ndarray:
    """[symbols x sessions] Supertrend(n, m) direction: +1 up, -1 down, 0 not yet defined (Wilder ATR(n) of the daily
    bars; the classic final-band recursion, sessions in order; a NaN bar keeps the previous state)."""
    key = f"d:st:{m}:{n}"
    if key in ctx._c:
        return ctx._c[key]
    import pandas as pd
    P = ctx.daily
    h, l, c = (np.asarray(x, float) for x in (P.h, P.l, P.c))
    pc = F.lag(c, 1)
    tr = np.nanmax(np.stack([h - l, np.abs(h - pc), np.abs(l - pc)]), axis=0)
    tr = np.where(np.isfinite(h) & np.isfinite(l), tr, np.nan)
    atr = pd.DataFrame(tr.T).ewm(alpha=1.0 / n, adjust=False, min_periods=n, ignore_na=True).mean().to_numpy().T
    hl2 = (h + l) / 2.0
    ub, lb = hl2 + m * atr, hl2 - m * atr
    S, T = c.shape
    fub = np.full(S, np.nan)
    flb = np.full(S, np.nan)
    dr = np.zeros(S, np.int8)
    out = np.zeros((S, T), np.int8)
    prev_c = np.full(S, np.nan)
    for t in range(T):
        u, lo, ct = ub[:, t], lb[:, t], c[:, t]
        good = np.isfinite(u) & np.isfinite(lo) & np.isfinite(ct)
        fu_prev, fl_prev = fub.copy(), flb.copy()
        new_u = np.where(np.isnan(fu_prev) | (u < fu_prev) | (prev_c > fu_prev), u, fu_prev)
        new_l = np.where(np.isnan(fl_prev) | (lo > fl_prev) | (prev_c < fl_prev), lo, fl_prev)
        up = good & np.isfinite(fu_prev) & (ct > fu_prev)
        dn = good & np.isfinite(fl_prev) & (ct < fl_prev)
        dr = np.where(up, 1, np.where(dn, -1, dr)).astype(np.int8)
        fub = np.where(good, new_u, fub)
        flb = np.where(good, new_l, flb)
        prev_c = np.where(good, ct, prev_c)
        out[:, t] = np.where(good, dr, 0)
    ctx._c[key] = out
    return out


def r_supertrend(ctx, m: float, mode: str):
    """Supertrend(10, m) flips today (up: from down -> long; down: from up -> short)."""
    P = ctx.daily
    d = supertrend_dir(ctx, m).astype(np.int16)
    d1 = F.lag(d.astype(float), 1)
    ok = ca_clean(P, 30)
    rank = np.ones(P.shape)
    if mode == "up":
        return F._out(ok & (d == 1) & (d1 == -1), 1, rank)
    return F._out(ok & (d == -1) & (d1 == 1), -1, rank)


def r_bollinger(ctx, k: float, mode: str):
    """Bollinger(20, k) reversion inside the long-term trend: close below the lower band while above the 200-session
    mean (lower: long) / above the upper band while below it (upper: short)."""
    P = ctx.daily
    mid = _roll(P.c, 20, "mean", 20)
    sd = _roll(P.c, 20, "std", 20)
    sma = _roll(P.c, 200, "mean", 180)
    ok = ca_clean(P, 201) & np.isfinite(mid) & np.isfinite(sd) & np.isfinite(sma) & (sd > 0)
    z = (P.c - mid) / np.where(sd > 0, sd, np.nan)
    if mode == "lower":
        return F._out(ok & (P.c < mid - k * sd) & (P.c > sma), 1, _fin(-z))
    return F._out(ok & (P.c > mid + k * sd) & (P.c < sma), -1, _fin(z))


# ── bg14: index-futures trend rules on NIFTY 50's daily close (EMA cross, MACD, time-series momentum) ───────────
def r_idx_ema_cross(ctx, pair: str, mode: str):
    """NIFTY 50: EMA(fast) crosses EMA(slow) today (up -> long index futures / down -> short)."""
    _o, c = _nifty(ctx)
    f, sl = (int(v) for v in pair.split("_"))
    c2 = c[None, :]
    d = _ema(c2, f) - _ema(c2, sl)
    d1 = F.lag(d, 1)
    ok = np.isfinite(d) & np.isfinite(d1)
    rank = _fin(np.abs(d) / c2)
    if mode == "up":
        return F._out(ok & (d > 0) & (d1 <= 0), 1, rank)
    return F._out(ok & (d < 0) & (d1 >= 0), -1, rank)


def r_idx_macd(ctx, zero: str, mode: str):
    """NIFTY 50: MACD(12, 26) crosses its 9-session signal today (up -> long / down -> short); zero "trend" = only
    while MACD is on the trade's side of zero."""
    _o, c = _nifty(ctx)
    c2 = c[None, :]
    m = _ema(c2, 12) - _ema(c2, 26)
    h = m - _ema(m, 9)
    h1 = F.lag(h, 1)
    ok = np.isfinite(h) & np.isfinite(h1)
    rank = _fin(np.abs(h) / c2)
    if mode == "up":
        ok &= (h > 0) & (h1 <= 0)
        if zero == "trend":
            ok &= m > 0
        return F._out(ok, 1, rank)
    ok &= (h < 0) & (h1 >= 0)
    if zero == "trend":
        ok &= m < 0
    return F._out(ok, -1, rank)


def r_idx_tsmom(ctx, L: int, mode: str, vol: str):
    """Time-series momentum (Moskowitz-Ooi-Pedersen 2012) on NIFTY 50: the L-session return turns positive today
    (up -> long) / negative (down -> short); vol "calm" = only while India VIX is below the 80th percentile of its
    previous 252 sessions."""
    _o, c = _nifty(ctx)
    c2 = c[None, :]
    r = c2 / F.lag(c2, int(L)) - 1.0
    r1 = F.lag(r, 1)
    ok = np.isfinite(r) & np.isfinite(r1)
    if vol == "calm":
        vp = np.asarray(ctx.d("vix_pct"), float)[None, :]
        ok &= np.isfinite(vp) & (vp < 0.8)
    if mode == "up":
        return F._out(ok & (r > 0) & (r1 <= 0), 1, _fin(np.abs(r)))
    return F._out(ok & (r < 0) & (r1 >= 0), -1, _fin(np.abs(r)))


# ── bg15: opening-range breakout / VWAP deviation (minute grid, stocks; optional fields EXTRA_MIN_FIELDS) ────────
def _mfield(M, name):
    v = M.f.get(name)
    return None if v is None else np.asarray(v, float)


def r_orb(ctx, rng: str, buf: float, mode: str):
    """Opening-range breakout: the 09:44 close (rng "15") / 10:59 close (rng "30") is beyond the 09:15-09:29 /
    09:15-09:44 high or low by >= buf: with the break (cont) / against it (fade) from 09:45 / 11:00. No signal on a
    session without the range fields (a bundle frozen before bg15)."""
    M = ctx.minute
    hk, lk, ck = ("h0929", "l0929", "c0944") if rng == "15" else ("h0944", "l0944", "c1059")
    hi, lo, cc, pc = _mfield(M, hk), _mfield(M, lk), _mfield(M, ck), _mfield(M, "pc")
    if hi is None or lo is None or cc is None:
        z = np.zeros(M.shape, bool)
        return F._out(z, 0, np.zeros(M.shape))
    with np.errstate(invalid="ignore", divide="ignore"):
        up = cc / hi - 1.0
        dn = lo / cc - 1.0
        mv = np.abs(cc / pc - 1.0)
    ok = np.isfinite(up) & np.isfinite(dn) & (mv <= F.MAX_GAP) & ctx.m("prev_ok")
    brk_up = ok & (up >= buf - 1e-12) & (up > 0)
    brk_dn = ok & (dn >= buf - 1e-12) & (dn > 0)
    trig = F._stock_rows(M, brk_up | brk_dn)
    dirn = np.where(brk_up, 1, np.where(brk_dn, -1, 0))
    side = dirn if mode == "cont" else -dirn
    return F._out(trig, side, np.where(brk_up, up, np.where(brk_dn, dn, np.nan)))


def r_vwap_dev(ctx, x: float, mode: str):
    """VWAP deviation: the 09:44 close is >= x above / below the 09:15-09:44 VWAP: with it (cont) / back to it (fade)
    from 09:45."""
    M = ctx.minute
    vw, cc, pc = _mfield(M, "vw0944"), _mfield(M, "c0944"), _mfield(M, "pc")
    if vw is None or cc is None:
        z = np.zeros(M.shape, bool)
        return F._out(z, 0, np.zeros(M.shape))
    with np.errstate(invalid="ignore", divide="ignore"):
        dev = cc / vw - 1.0
        mv = np.abs(cc / pc - 1.0)
    trig = F._stock_rows(M, np.isfinite(dev) & (np.abs(dev) >= x - 1e-12) & (mv <= F.MAX_GAP) & ctx.m("prev_ok"))
    return F._out(trig, F._sgn(dev) if mode == "cont" else -F._sgn(dev), np.abs(dev))


# ── bg16: more classic indicators (Donchian, Stochastic, CCI, ADX / DI, Keltner, inside bar, narrow CPR), daily ───
def _wilder(x, n: int) -> np.ndarray:
    import pandas as pd
    return pd.DataFrame(np.asarray(x, float).T).ewm(alpha=1.0 / n, adjust=False, min_periods=n,
                                                     ignore_na=True).mean().to_numpy().T


def _true_range(P) -> np.ndarray:
    h, l, c = (np.asarray(x, float) for x in (P.h, P.l, P.c))
    pc = F.lag(c, 1)
    with np.errstate(invalid="ignore"):
        tr = np.nanmax(np.stack([h - l, np.abs(h - pc), np.abs(l - pc)]), axis=0)
    return np.where(np.isfinite(h) & np.isfinite(l), tr, np.nan)


def r_donchian(ctx, n: int, mode: str):
    """Donchian / Turtle breakout: today's close above the highest high of the previous n sessions (up: long) / below
    the lowest low (down: short); no volume condition (bg6's breakout20 has one)."""
    P = ctx.daily
    n = int(n)
    hi = _roll(P.h, n, "max", n, include_current=False)
    lo = _roll(P.l, n, "min", n, include_current=False)
    ok = ca_clean(P, n + 1) & np.isfinite(hi) & np.isfinite(lo) & np.isfinite(P.c)
    if mode == "up":
        return F._out(ok & (P.c > hi), 1, _fin(P.c / hi - 1.0))
    return F._out(ok & (P.c < lo), -1, _fin(1.0 - P.c / lo))


def r_stoch(ctx, lvl: float, mode: str):
    """Stochastic(14, 3, 3): slow %K crosses above slow %D while %K <= lvl (up: long) / crosses below while
    %K >= 100 - lvl (down: short)."""
    P = ctx.daily
    hh = _roll(P.h, 14, "max", 14)
    ll = _roll(P.l, 14, "min", 14)
    rng = hh - ll
    with np.errstate(divide="ignore", invalid="ignore"):
        fk = 100.0 * (P.c - ll) / np.where(rng > 0, rng, np.nan)
    k = _roll(fk, 3, "mean", 3)
    d = _roll(k, 3, "mean", 3)
    x, x1 = k - d, F.lag(k - d, 1)
    ok = ca_clean(P, 21) & np.isfinite(x) & np.isfinite(x1)
    if mode == "up":
        return F._out(ok & (x > 0) & (x1 <= 0) & (k <= lvl + 1e-9), 1, _fin(lvl - k))
    return F._out(ok & (x < 0) & (x1 >= 0) & (k >= 100.0 - lvl - 1e-9), -1, _fin(k - (100.0 - lvl)))


def r_cci(ctx, thr: float, mode: str):
    """CCI(20) on the typical price (h+l+c)/3 / (0.015 x mean absolute deviation): crosses back above -thr today
    (up: long) / back below +thr (down: short)."""
    import pandas as pd
    P = ctx.daily
    tp = (np.asarray(P.h, float) + np.asarray(P.l, float) + np.asarray(P.c, float)) / 3.0
    df = pd.DataFrame(tp.T)
    sma = df.rolling(20, min_periods=20).mean()
    mad = df.rolling(20, min_periods=20).apply(lambda a: np.mean(np.abs(a - a.mean())), raw=True)
    with np.errstate(divide="ignore", invalid="ignore"):
        cci = ((df - sma) / (0.015 * mad.where(mad > 0))).to_numpy().T
    c1 = F.lag(cci, 1)
    ok = ca_clean(P, 21) & np.isfinite(cci) & np.isfinite(c1)
    if mode == "up":
        return F._out(ok & (cci > -thr) & (c1 <= -thr), 1, _fin(-c1))
    return F._out(ok & (cci < thr) & (c1 >= thr), -1, _fin(c1))


def r_adx_di(ctx, adx: float, mode: str):
    """ADX(14) / DI (Wilder): +DI crosses above -DI today while ADX >= adx (up: long) / -DI above +DI (down: short)."""
    P = ctx.daily
    h, l = np.asarray(P.h, float), np.asarray(P.l, float)
    up, dn = h - F.lag(h, 1), F.lag(l, 1) - l
    pdm = np.where(np.isfinite(up) & np.isfinite(dn) & (up > dn) & (up > 0), up, 0.0)
    mdm = np.where(np.isfinite(up) & np.isfinite(dn) & (dn > up) & (dn > 0), dn, 0.0)
    bad = ~(np.isfinite(h) & np.isfinite(l))
    pdm[bad], mdm[bad] = np.nan, np.nan
    atr = _wilder(_true_range(P), 14)
    with np.errstate(divide="ignore", invalid="ignore"):
        pdi = 100.0 * _wilder(pdm, 14) / atr
        mdi = 100.0 * _wilder(mdm, 14) / atr
        dx = 100.0 * np.abs(pdi - mdi) / (pdi + mdi)
    ax = _wilder(dx, 14)
    s, s1 = pdi - mdi, F.lag(pdi - mdi, 1)
    ok = ca_clean(P, 40) & np.isfinite(s) & np.isfinite(s1) & np.isfinite(ax) & (ax >= adx - 1e-9)
    if mode == "up":
        return F._out(ok & (s > 0) & (s1 <= 0), 1, _fin(ax))
    return F._out(ok & (s < 0) & (s1 >= 0), -1, _fin(ax))


def r_keltner(ctx, m: float, mode: str):
    """Keltner breakout: today's close above EMA(20) + m x ATR(10) (up: long) / below EMA(20) - m x ATR(10) (down:
    short), and yesterday's close was inside that band (a fresh break)."""
    P = ctx.daily
    mid = _ema(P.c, 20)
    atr = _wilder(_true_range(P), 10)
    ub, lb = mid + m * atr, mid - m * atr
    c1, ub1, lb1 = F.lag(P.c, 1), F.lag(ub, 1), F.lag(lb, 1)
    ok = ca_clean(P, 21) & np.isfinite(ub) & np.isfinite(lb) & np.isfinite(ub1) & np.isfinite(c1)
    with np.errstate(divide="ignore", invalid="ignore"):
        rk = np.abs(P.c - mid) / atr
    if mode == "up":
        return F._out(ok & (P.c > ub) & (c1 <= ub1), 1, _fin(rk))
    return F._out(ok & (P.c < lb) & (c1 >= lb1), -1, _fin(rk))


def r_inside_bar(ctx, trend: str, mode: str):
    """Inside-bar breakout: yesterday's range was inside the day before's (the mother bar); today's close breaks the
    mother bar's high (up: long) / low (down: short); trend "ma50" = only on the side of the 50-session mean."""
    P = ctx.daily
    h1, l1, h2, l2 = F.lag(P.h, 1), F.lag(P.l, 1), F.lag(P.h, 2), F.lag(P.l, 2)
    ok = ca_clean(P, 3) & np.isfinite(h1) & np.isfinite(h2) & np.isfinite(P.c) & (h1 < h2) & (l1 > l2)
    sma = _roll(P.c, 50, "mean", 45)
    if mode == "up":
        ok = ok & (P.c > h2)
        if trend == "ma50":
            ok &= np.isfinite(sma) & (P.c > sma)
        return F._out(ok, 1, _fin(P.c / h2 - 1.0))
    ok = ok & (P.c < l2)
    if trend == "ma50":
        ok &= np.isfinite(sma) & (P.c < sma)
    return F._out(ok, -1, _fin(1.0 - P.c / l2))


def r_cpr_narrow(ctx, x: float, mode: str):
    """Narrow central pivot range for the next session (pivot = (h+l+c)/3, BC = (h+l)/2, TC = 2 x pivot - BC, from
    today's bar): width |TC - BC| / close <= x, and today closed above TC (up: long) / below BC (down: short)."""
    P = ctx.daily
    h, l, c = (np.asarray(v, float) for v in (P.h, P.l, P.c))
    pv = (h + l + c) / 3.0
    bc = (h + l) / 2.0
    tc = 2.0 * pv - bc
    top, bot = np.maximum(tc, bc), np.minimum(tc, bc)
    with np.errstate(divide="ignore", invalid="ignore"):
        w = (top - bot) / c
    ok = ca_clean(P, 1) & np.isfinite(w) & (w <= x + 1e-12)
    if mode == "up":
        return F._out(ok & (c > top), 1, _fin(-w))
    return F._out(ok & (c < bot), -1, _fin(-w))


# ── bg17: opening relative strength 5 / 15 min, the 15-minute shock, Williams %R, index RSI(14) / Bollinger / Donchian ──
_REL_WIN = {"5": "c0919", "15": "c0929"}


def r_rel_open(ctx, win: str, x: float, mode: str):
    """The stock's 09:15 open -> close of the first `win` minutes (09:19 / 09:29) minus NIFTY 50's is >= x in size:
    with it (cont) / against it (fade) from 09:20 / 09:30 (bg10's rel_open30 on a shorter window)."""
    M = ctx.minute
    Fm = M.f
    with np.errstate(divide="ignore", invalid="ignore"):
        r = Fm[_REL_WIN[str(win)]] / Fm["o0915"] - 1.0
    rel = r - r[M.six["_NIFTY50_min"]][None, :]
    trig = F._stock_rows(M, np.isfinite(rel) & (np.abs(rel) >= x - 1e-12) & (np.abs(r) <= F.MAX_GAP)
                         & ctx.m("prev_ok"))
    return F._out(trig, F._sgn(rel) if mode == "cont" else -F._sgn(rel), np.abs(rel))


def r_open15(ctx, r: float, mode: str):
    """No real gap (|gap| < 0.5 %) but the first 15 minutes (09:15 open -> 09:29 close) move >= r: continue / fade
    from 09:30 (datagen's open5 shock on 15 minutes)."""
    M = ctx.minute
    gap = ctx.m("gap")
    with np.errstate(divide="ignore", invalid="ignore"):
        r15 = M.f["c0929"] / M.f["o0915"] - 1.0
    trig = F._stock_rows(M, np.isfinite(r15) & (np.abs(gap) < 0.005) & (np.abs(r15) >= r - 1e-12)
                         & (np.abs(r15) <= F.MAX_GAP) & ctx.m("prev_ok"))
    return F._out(trig, F._sgn(r15) if mode == "cont" else -F._sgn(r15), np.abs(r15))


def r_willr(ctx, thr: float, mode: str):
    """Williams %R(14) <= -100 + thr while the close is above its 200-session mean (low: long) / >= -thr while below
    it (high: short)."""
    P = ctx.daily
    hh = _roll(P.h, 14, "max", 14)
    ll = _roll(P.l, 14, "min", 14)
    rng = hh - ll
    with np.errstate(divide="ignore", invalid="ignore"):
        wr = -100.0 * (hh - P.c) / np.where(rng > 0, rng, np.nan)
    sma = _roll(P.c, 200, "mean", 180)
    ok = ca_clean(P, 201) & np.isfinite(wr) & np.isfinite(sma)
    if mode == "low":
        return F._out(ok & (wr <= -100.0 + thr + 1e-9) & (P.c > sma), 1, _fin(-wr))
    return F._out(ok & (wr >= -thr - 1e-9) & (P.c < sma), -1, _fin(wr + 100.0))


def rsi_n(c, n: int) -> np.ndarray:
    """Wilder RSI(n) of each row's closes (NaN until defined)."""
    import pandas as pd
    df = pd.DataFrame(np.asarray(c, float).T)
    d = df.diff()
    up = d.clip(lower=0).ewm(alpha=1.0 / n, adjust=False, min_periods=n).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1.0 / n, adjust=False, min_periods=n).mean()
    with np.errstate(invalid="ignore", divide="ignore"):
        r = 100.0 - 100.0 / (1.0 + up / dn)
    r = r.where(~((dn == 0) & (up > 0)), 100.0).where(~((dn == 0) & (up == 0)), 50.0)
    return r.to_numpy().T


def r_idx_rsi14(ctx, lvl: float, mode: str):
    """NIFTY 50's RSI(14) crosses back above lvl today (up: long) / back below 100 - lvl (down: short)."""
    _o, c = _nifty(ctx)
    r = rsi_n(c[None, :], 14)[0]
    r1 = np.r_[np.nan, r[:-1]]
    ok = np.isfinite(r) & np.isfinite(r1)
    if mode == "up":
        return F._out(_row(ok & (r > lvl) & (r1 <= lvl)) > 0, 1, _row(r))
    hi = 100.0 - lvl
    return F._out(_row(ok & (r < hi) & (r1 >= hi)) > 0, -1, _row(r))


def r_idx_boll(ctx, k: float, mode: str):
    """NIFTY 50 closes below its lower Bollinger band (20, k) while above its 200-session mean (low: long) / above the
    upper band while below it (high: short)."""
    _o, c = _nifty(ctx)
    c2 = c[None, :]
    mid = _roll(c2, 20, "mean", 20)[0]
    sd = _roll(c2, 20, "std", 20)[0]
    sma = _roll(c2, 200, "mean", 180)[0]
    ok = np.isfinite(mid) & np.isfinite(sd) & np.isfinite(sma) & (sd > 0)
    with np.errstate(divide="ignore", invalid="ignore"):
        z = (c - mid) / sd
    if mode == "low":
        return F._out(_row(ok & (c < mid - k * sd) & (c > sma)) > 0, 1, _row(_fin(-z)))
    return F._out(_row(ok & (c > mid + k * sd) & (c < sma)) > 0, -1, _row(_fin(z)))


def r_idx_donchian(ctx, n: int, mode: str):
    """NIFTY 50 closes above the highest (up: long) / below the lowest (down: short) close of the previous n sessions."""
    _o, c = _nifty(ctx)
    c2 = c[None, :]
    n = int(n)
    if mode == "up":
        hi = _roll(c2, n, "max", n, include_current=False)[0]
        return F._out(_row(np.isfinite(hi) & (c > hi)) > 0, 1, _row(_fin(c / hi - 1.0)))
    lo = _roll(c2, n, "min", n, include_current=False)[0]
    return F._out(_row(np.isfinite(lo) & (c < lo)) > 0, -1, _row(_fin(1.0 - c / lo)))


# ── bg18: rules from public Indian algo repositories (survey 10 Dec 2026): consolidation breakouts (VCP / Darvas),
#    the trend template, momentum-gainer candles, RSI vs its own average, MA bounces, Ichimoku, Parabolic SAR,
#    Heikin-Ashi turns (daily stock); open = high / low and the morning surge (minute); NIFTY RSI-average and
#    consolidation breakouts (index) ──────────────────────────────────────────────────────────────────────────────
def r_consol(ctx, x: float, mode: str):
    """Consolidation (VCP / Darvas box) breakout: the previous 20 sessions' range (highest high / lowest low - 1) is
    <= x and today's close breaks above that high (up: long) / below that low (down: short)."""
    P = ctx.daily
    hi = _roll(P.h, 20, "max", 20, include_current=False)
    lo = _roll(P.l, 20, "min", 20, include_current=False)
    with np.errstate(divide="ignore", invalid="ignore"):
        rng = hi / lo - 1.0
    ok = ca_clean(P, 21) & np.isfinite(rng) & (rng <= x + 1e-12) & np.isfinite(P.c)
    if mode == "up":
        return F._out(ok & (P.c > hi), 1, _fin(-rng))
    return F._out(ok & (P.c < lo), -1, _fin(-rng))


def r_trend_template(ctx, near: float, mode: str = "up"):
    """Minervini's trend template turns true today (false yesterday): close > SMA50 > SMA150 > SMA200, SMA200 above
    its value 20 sessions ago, close >= 1.3 x the 250-session low and within `near` of the 250-session high: long."""
    P = ctx.daily
    s50, s150, s200 = _roll(P.c, 50, "mean", 45), _roll(P.c, 150, "mean", 135), _roll(P.c, 200, "mean", 180)
    hi = _roll(P.h, 250, "max", 200)
    lo = _roll(P.l, 250, "min", 200)
    with np.errstate(invalid="ignore"):
        t = (np.isfinite(s200) & np.isfinite(F.lag(s200, 20)) & (P.c > s50) & (s50 > s150) & (s150 > s200)
             & (s200 > F.lag(s200, 20)) & (P.c >= 1.3 * lo) & (P.c >= (1.0 - near) * hi))
    t1 = F.lag(t.astype(float), 1)
    ok = ca_clean(P, 251) & t & (t1 == 0)
    return F._out(ok, 1, _fin(P.c / hi))


def r_mom3(ctx, vol: str, mode: str):
    """Momentum gainer: 3 sessions in a row green (close > open) with rising closes, each open >= the previous close
    (up: long; down: 3 red, falling closes, each open <= the previous close: short); vol "rising": volumes rise too."""
    P = ctx.daily
    ok = ca_clean(P, 4)
    for k in range(3):
        o, c, pc = (P.o, P.c, F.lag(P.c, 1)) if k == 0 else (F.lag(P.o, k), F.lag(P.c, k), F.lag(P.c, k + 1))
        with np.errstate(invalid="ignore"):
            ok = ok & ((c > o) & (c > pc) & (o >= pc) if mode == "up" else (c < o) & (c < pc) & (o <= pc))
        if vol == "rising":
            with np.errstate(invalid="ignore"):
                ok = ok & ((P.v if k == 0 else F.lag(P.v, k)) > F.lag(P.v, k + 1))
    with np.errstate(divide="ignore", invalid="ignore"):
        r3 = P.c / F.lag(P.c, 3) - 1.0
    return F._out(ok, 1 if mode == "up" else -1, _fin(np.abs(r3)))


def r_rsi_sma(ctx, lvl: float, mode: str):
    """RSI(14) crosses above its own 9-session average while RSI <= lvl (up: long) / below it while RSI >= 100 - lvl
    (down: short)."""
    P = ctx.daily
    r = rsi_n(P.c, 14)
    sm = _roll(r, 9, "mean", 9)
    x, x1 = r - sm, F.lag(r - sm, 1)
    ok = ca_clean(P, 30) & np.isfinite(x) & np.isfinite(x1)
    if mode == "up":
        return F._out(ok & (x > 0) & (x1 <= 0) & (r <= lvl + 1e-9), 1, _fin(lvl - r))
    return F._out(ok & (x < 0) & (x1 >= 0) & (r >= 100.0 - lvl - 1e-9), -1, _fin(r - (100.0 - lvl)))


def r_ma_bounce(ctx, n: int, mode: str):
    """Reversal at a moving average: the last 3 closes are within 1.5 % of SMA(n) and today's close is above it and
    up on the day (up: long) / below it and down on the day (down: short)."""
    P = ctx.daily
    n = int(n)
    sma = _roll(P.c, n, "mean", int(n * 0.9))
    ok = ca_clean(P, n + 1) & np.isfinite(sma)
    for k in range(3):
        ck, sk = (P.c, sma) if k == 0 else (F.lag(P.c, k), F.lag(sma, k))
        with np.errstate(divide="ignore", invalid="ignore"):
            ok = ok & (np.abs(ck / sk - 1.0) <= 0.015)
    c1 = F.lag(P.c, 1)
    with np.errstate(divide="ignore", invalid="ignore"):
        d = np.abs(P.c / sma - 1.0)
    if mode == "up":
        return F._out(ok & (P.c > sma) & (P.c > c1), 1, _fin(-d))
    return F._out(ok & (P.c < sma) & (P.c < c1), -1, _fin(-d))


def r_ichimoku(ctx, tk: str, mode: str):
    """Ichimoku (9, 26, 52): today's close breaks above the cloud (up: long) / below it (down: short) after closing
    inside or beyond it on the other side yesterday; tk "cross" also needs Tenkan above (below) Kijun."""
    P = ctx.daily
    def mid(n):
        return (_roll(P.h, n, "max", n) + _roll(P.l, n, "min", n)) / 2.0
    ten, kij = mid(9), mid(26)
    sa = F.lag((ten + kij) / 2.0, 26)
    sb = F.lag(mid(52), 26)
    top, bot = np.fmax(sa, sb), np.fmin(sa, sb)
    top = np.where(np.isfinite(sa) & np.isfinite(sb), top, np.nan)
    bot = np.where(np.isfinite(sa) & np.isfinite(sb), bot, np.nan)
    c1 = F.lag(P.c, 1)
    ok = ca_clean(P, 80) & np.isfinite(top) & np.isfinite(F.lag(top, 1)) & np.isfinite(c1)
    with np.errstate(divide="ignore", invalid="ignore"):
        if mode == "up":
            ok = ok & (P.c > top) & (c1 <= F.lag(top, 1))
            if tk == "cross":
                ok = ok & (ten > kij)
            return F._out(ok, 1, _fin(P.c / top - 1.0))
        ok = ok & (P.c < bot) & (c1 >= F.lag(bot, 1))
        if tk == "cross":
            ok = ok & (ten < kij)
        return F._out(ok, -1, _fin(1.0 - P.c / bot))


def _adx14(P) -> np.ndarray:
    h, l = np.asarray(P.h, float), np.asarray(P.l, float)
    up, dn = h - F.lag(h, 1), F.lag(l, 1) - l
    pdm = np.where(np.isfinite(up) & np.isfinite(dn) & (up > dn) & (up > 0), up, 0.0)
    mdm = np.where(np.isfinite(up) & np.isfinite(dn) & (dn > up) & (dn > 0), dn, 0.0)
    bad = ~(np.isfinite(h) & np.isfinite(l))
    pdm[bad], mdm[bad] = np.nan, np.nan
    atr = _wilder(_true_range(P), 14)
    with np.errstate(divide="ignore", invalid="ignore"):
        pdi = 100.0 * _wilder(pdm, 14) / atr
        mdi = 100.0 * _wilder(mdm, 14) / atr
        dx = 100.0 * np.abs(pdi - mdi) / (pdi + mdi)
    return _wilder(dx, 14)


def psar_dir(ctx, step: float = 0.02, cap: float = 0.2) -> np.ndarray:
    """[symbols x sessions] Parabolic SAR (Wilder, step 0.02, max 0.2) trend: +1 up, -1 down, 0 undefined; sessions
    in order, a NaN bar keeps the state."""
    key = f"d:psar:{step}:{cap}"
    if key in ctx._c:
        return ctx._c[key]
    P = ctx.daily
    h, l = np.asarray(P.h, float), np.asarray(P.l, float)
    S, T = h.shape
    out = np.zeros((S, T), np.int8)
    dr = np.zeros(S, np.int8)
    sar = np.full(S, np.nan)
    ep = np.full(S, np.nan)
    af = np.full(S, step)
    ph, pl = np.full(S, np.nan), np.full(S, np.nan)
    for t in range(T):
        hh, ll = h[:, t], l[:, t]
        good = np.isfinite(hh) & np.isfinite(ll)
        start = good & (dr == 0) & np.isfinite(ph)
        # start: up if today's high is above yesterday's high
        su = start & (hh >= ph)
        sd = start & ~su
        dr = np.where(su, 1, np.where(sd, -1, dr)).astype(np.int8)
        sar = np.where(su, pl, np.where(sd, ph, sar))
        ep = np.where(su, hh, np.where(sd, ll, ep))
        af = np.where(start, step, af)
        run = good & ~start & (dr != 0)
        nsar = sar + af * (ep - sar)
        upr, dnr = run & (dr == 1), run & (dr == -1)
        nsar = np.where(upr, np.fmin(nsar, np.fmin(pl, np.where(np.isfinite(pl), pl, nsar))), nsar)
        nsar = np.where(dnr, np.fmax(nsar, np.fmax(ph, np.where(np.isfinite(ph), ph, nsar))), nsar)
        flip_dn = upr & (ll < nsar)
        flip_up = dnr & (hh > nsar)
        new_ep_up = upr & ~flip_dn & (hh > ep)
        new_ep_dn = dnr & ~flip_up & (ll < ep)
        af = np.where(new_ep_up | new_ep_dn, np.minimum(af + step, cap), af)
        ep = np.where(new_ep_up, hh, np.where(new_ep_dn, ll, ep))
        sar = np.where(run, nsar, sar)
        sar = np.where(flip_dn, ep, np.where(flip_up, ep, sar))
        ep = np.where(flip_dn, ll, np.where(flip_up, hh, ep))
        af = np.where(flip_dn | flip_up, step, af)
        dr = np.where(flip_dn, -1, np.where(flip_up, 1, dr)).astype(np.int8)
        out[:, t] = np.where(good, dr, 0)
        ph, pl = np.where(good, hh, ph), np.where(good, ll, pl)
    ctx._c[key] = out
    return out


def r_psar(ctx, adx: float, mode: str):
    """Parabolic SAR flips today (up: long / down: short) while ADX(14) >= adx."""
    P = ctx.daily
    d = psar_dir(ctx).astype(float)
    d1 = F.lag(d, 1)
    ax = _adx14(P)
    ok = ca_clean(P, 40) & np.isfinite(ax) & (ax >= adx - 1e-9) & np.isfinite(d1)
    if mode == "up":
        return F._out(ok & (d == 1) & (d1 == -1), 1, _fin(ax))
    return F._out(ok & (d == -1) & (d1 == 1), -1, _fin(ax))


def heikin_ashi(P) -> tuple:
    """(ha_open, ha_close, ha_high, ha_low) of the daily bars (ha_open seeded with (o + c) / 2; a NaN bar re-seeds)."""
    o, h, l, c = (np.asarray(x, float) for x in (P.o, P.h, P.l, P.c))
    hc = (o + h + l + c) / 4.0
    ho = np.full(o.shape, np.nan)
    for t in range(o.shape[1]):
        prev = ho[:, t - 1] if t else np.full(o.shape[0], np.nan)
        pc = hc[:, t - 1] if t else np.full(o.shape[0], np.nan)
        seed = (o[:, t] + c[:, t]) / 2.0
        ho[:, t] = np.where(np.isfinite(prev) & np.isfinite(pc), (prev + pc) / 2.0, seed)
    hh = np.fmax(h, np.fmax(ho, hc))
    hl = np.fmin(l, np.fmin(ho, hc))
    return ho, hc, hh, hl


def r_heikin(ctx, k: int, mode: str):
    """Heikin-Ashi turn: today's HA candle is green with no lower wick after k red ones (up: long) / red with no upper
    wick after k green ones (down: short)."""
    P = ctx.daily
    key = "d:ha"
    if key not in ctx._c:
        ctx._c[key] = heikin_ashi(P)
    ho, hc, hh, hl = ctx._c[key]
    tol = 1e-9 * np.abs(hc)
    ok = ca_clean(P, int(k) + 2) & np.isfinite(ho) & np.isfinite(hc)
    with np.errstate(invalid="ignore"):
        if mode == "up":
            ok = ok & (hc > ho) & (ho - hl <= tol)
            for j in range(1, int(k) + 1):
                ok = ok & (F.lag(hc, j) < F.lag(ho, j))
        else:
            ok = ok & (hc < ho) & (hh - ho <= tol)
            for j in range(1, int(k) + 1):
                ok = ok & (F.lag(hc, j) > F.lag(ho, j))
    with np.errstate(divide="ignore", invalid="ignore"):
        body = np.abs(hc / ho - 1.0)
    return F._out(ok, 1 if mode == "up" else -1, _fin(body))


def r_ohl(ctx, tol: float, mode: str):
    """Open = Low / Open = High: the 09:15 open is within tol of the 09:15-09:29 low and the 09:29 close is above the
    open (long side) / within tol of the high and the close below (short side); cont = that side, fade = against,
    from 09:30. No signal without the range fields (bundles before bg15)."""
    M = ctx.minute
    o, hi, lo, cc, pc = (_mfield(M, k) for k in ("o0915", "h0929", "l0929", "c0929", "pc"))
    if hi is None or lo is None:
        z = np.zeros(M.shape, bool)
        return F._out(z, 0, np.zeros(M.shape))
    with np.errstate(invalid="ignore", divide="ignore"):
        at_lo = (o - lo) / o <= tol + 1e-12
        at_hi = (hi - o) / o <= tol + 1e-12
        mv = np.abs(cc / pc - 1.0)
        r = cc / o - 1.0
    ok = np.isfinite(r) & (mv <= F.MAX_GAP) & ctx.m("prev_ok")
    lng = ok & at_lo & ~at_hi & (cc > o)
    sht = ok & at_hi & ~at_lo & (cc < o)
    trig = F._stock_rows(M, lng | sht)
    dirn = np.where(lng, 1, np.where(sht, -1, 0))
    return F._out(trig, dirn if mode == "cont" else -dirn, np.abs(r))


def r_surge(ctx, x: float, mode: str):
    """Morning surge: by 10:59 the stock is >= x from the previous close (either side): with it (cont) / against it
    (fade, the repositories' 'morning surge short' and its mirror) from 11:00."""
    M = ctx.minute
    cc, pc = _mfield(M, "c1059"), _mfield(M, "pc")
    if cc is None:
        z = np.zeros(M.shape, bool)
        return F._out(z, 0, np.zeros(M.shape))
    with np.errstate(invalid="ignore", divide="ignore"):
        r = cc / pc - 1.0
    trig = F._stock_rows(M, np.isfinite(r) & (np.abs(r) >= x - 1e-12) & (np.abs(r) <= F.MAX_GAP) & ctx.m("prev_ok"))
    return F._out(trig, F._sgn(r) if mode == "cont" else -F._sgn(r), np.abs(r))


def r_idx_rsi_sma(ctx, lvl: float, mode: str):
    """NIFTY 50's RSI(14) crosses above its 9-session average while <= lvl (up: long) / below it while >= 100 - lvl
    (down: short)."""
    _o, c = _nifty(ctx)
    r = rsi_n(c[None, :], 14)
    sm = _roll(r, 9, "mean", 9)
    x = (r - sm)[0]
    x1 = np.r_[np.nan, x[:-1]]
    r = r[0]
    ok = np.isfinite(x) & np.isfinite(x1)
    if mode == "up":
        return F._out(_row(ok & (x > 0) & (x1 <= 0) & (r <= lvl + 1e-9)) > 0, 1, _row(r))
    return F._out(_row(ok & (x < 0) & (x1 >= 0) & (r >= 100.0 - lvl - 1e-9)) > 0, -1, _row(r))


def r_idx_consol(ctx, x: float, mode: str):
    """NIFTY 50's previous 20 closes span <= x (highest / lowest - 1) and today's close breaks above the highest (up:
    long) / below the lowest (down: short)."""
    _o, c = _nifty(ctx)
    c2 = c[None, :]
    hi = _roll(c2, 20, "max", 20, include_current=False)[0]
    lo = _roll(c2, 20, "min", 20, include_current=False)[0]
    with np.errstate(divide="ignore", invalid="ignore"):
        rng = hi / lo - 1.0
    ok = np.isfinite(rng) & (rng <= x + 1e-12)
    if mode == "up":
        return F._out(_row(ok & (c > hi)) > 0, 1, _row(_fin(-rng)))
    return F._out(_row(ok & (c < lo)) > 0, -1, _row(_fin(-rng)))



# ── bg19: the rest of the GitHub survey's testable rules: VCP (contracting ranges), volume dry-up breakouts,
#    Camarilla pivots, the CPR position, the 'golden ratio' range move, previous-day high / low breaks (daily stock);
#    the second 15-minute candle's failed break (minute); NIFTY momentum-gainer candles and MA bounces (index) ────────
def _prev_hlc(P):
    return F.lag(P.h, 1), F.lag(P.l, 1), F.lag(P.c, 1)


def r_vcp(ctx, x: float, mode: str = "up"):
    """Volatility contraction (VCP): the ranges (highest high / lowest low - 1) of the three 10-session windows before
    today contract (oldest > middle > newest), the newest <= x, and today's close breaks above the 30 sessions' high:
    long."""
    P = ctx.daily
    rngs = []
    for k in (20, 10, 0):
        hi = F.lag(_roll(P.h, 10, "max", 10, include_current=False), k) if k else _roll(P.h, 10, "max", 10,
                                                                                         include_current=False)
        lo = F.lag(_roll(P.l, 10, "min", 10, include_current=False), k) if k else _roll(P.l, 10, "min", 10,
                                                                                         include_current=False)
        with np.errstate(divide="ignore", invalid="ignore"):
            rngs.append(hi / lo - 1.0)
    r1, r2, r3 = rngs
    hi30 = _roll(P.h, 30, "max", 30, include_current=False)
    with np.errstate(invalid="ignore"):
        ok = (ca_clean(P, 31) & np.isfinite(r1) & np.isfinite(r2) & np.isfinite(r3) & (r1 > r2) & (r2 > r3)
              & (r3 <= x + 1e-12) & (P.c > hi30))
    return F._out(ok, 1, _fin(-r3))


def r_vol_dry(ctx, n: int, mode: str):
    """Volume dry-up breakout: yesterday's volume was the lowest of its last n sessions (yesterday included) and today
    closes above yesterday's high (up: long) / below yesterday's low (down: short) on more volume than yesterday."""
    P = ctx.daily
    n = int(n)
    v1 = F.lag(P.v, 1)
    vmin = F.lag(_roll(P.v, n, "min", n), 1)
    h1, l1, _c1 = _prev_hlc(P)
    with np.errstate(invalid="ignore", divide="ignore"):
        ok = ca_clean(P, n + 1) & np.isfinite(vmin) & (v1 > 0) & (v1 <= vmin) & (P.v > v1)
        rk = P.v / v1
    if mode == "up":
        return F._out(ok & (P.c > h1), 1, _fin(rk))
    return F._out(ok & (P.c < l1), -1, _fin(rk))


def r_camarilla(ctx, kind: str, mode: str):
    """Camarilla pivots from yesterday's bar (R = high - low; H4 / L4 = close +- 1.1 R / 2, H3 / L3 = close +- 1.1 R /
    4). brk: today's close crosses above H4 (up: long) / below L4 (down: short); rev: today's low reaches L3 and the
    close is back above it, green (up: long) / the high reaches H3 and the close is back below it, red (down: short)."""
    P = ctx.daily
    h1, l1, c1 = _prev_hlc(P)
    r = h1 - l1
    h4, h3, l3, l4 = c1 + 1.1 * r / 2.0, c1 + 1.1 * r / 4.0, c1 - 1.1 * r / 4.0, c1 - 1.1 * r / 2.0
    ok = ca_clean(P, 2) & np.isfinite(r) & (r > 0)
    with np.errstate(invalid="ignore", divide="ignore"):
        if mode == "up":
            t = (P.c > h4) & (F.lag(P.c, 1) <= h4) if kind == "brk" else (P.l <= l3) & (P.c > l3) & (P.c > P.o)
            return F._out(ok & t, 1, _fin(r / c1))
        t = (P.c < l4) & (F.lag(P.c, 1) >= l4) if kind == "brk" else (P.h >= h3) & (P.c < h3) & (P.c < P.o)
        return F._out(ok & t, -1, _fin(r / c1))


def r_cpr_pos(ctx, w: float, mode: str):
    """CPR position: today's central pivot range from YESTERDAY's bar (pivot = (h+l+c)/3, BC = (h+l)/2, TC = 2 pivot -
    BC), width <= w of yesterday's close; today opened inside / below the top and closed above it (up: long) / opened
    inside / above the bottom and closed below it (down: short)."""
    P = ctx.daily
    h1, l1, c1 = _prev_hlc(P)
    pv = (h1 + l1 + c1) / 3.0
    bc = (h1 + l1) / 2.0
    tc = 2.0 * pv - bc
    top, bot = np.maximum(tc, bc), np.minimum(tc, bc)
    with np.errstate(divide="ignore", invalid="ignore"):
        wd = (top - bot) / c1
        ok = ca_clean(P, 2) & np.isfinite(wd) & (wd <= w + 1e-12)
        if mode == "up":
            return F._out(ok & (P.o <= top) & (P.c > top), 1, _fin(P.c / top - 1.0))
        return F._out(ok & (P.o >= bot) & (P.c < bot), -1, _fin(bot / P.c - 1.0))


def r_golden(ctx, k: float, mode: str):
    """'Golden ratio' range move: today's close is >= k x yesterday's range (high - low) above yesterday's close (up:
    long) / below it (down: short)."""
    P = ctx.daily
    h1, l1, c1 = _prev_hlc(P)
    r = h1 - l1
    with np.errstate(divide="ignore", invalid="ignore"):
        m = (P.c - c1) / r
        ok = ca_clean(P, 2) & np.isfinite(m) & (r > 0) & (np.abs(P.c / c1 - 1.0) <= 0.20)
    if mode == "up":
        return F._out(ok & (m >= k - 1e-12), 1, _fin(m))
    return F._out(ok & (m <= -k + 1e-12), -1, _fin(-m))


def r_pdhl(ctx, trend: str, mode: str):
    """Previous-day high / low break: today opened at or below yesterday's high and closed above it (up: long) /
    opened at or above yesterday's low and closed below it (down: short); trend "sma50": the close is on the same
    side of its 50-session mean."""
    P = ctx.daily
    h1, l1, _c1 = _prev_hlc(P)
    ok = ca_clean(P, 51 if trend == "sma50" else 2)
    sma = _roll(P.c, 50, "mean", 45)
    with np.errstate(invalid="ignore", divide="ignore"):
        if mode == "up":
            t = ok & (P.o <= h1) & (P.c > h1)
            if trend == "sma50":
                t = t & (P.c > sma)
            return F._out(t, 1, _fin(P.c / h1 - 1.0))
        t = ok & (P.o >= l1) & (P.c < l1)
        if trend == "sma50":
            t = t & (P.c < sma)
        return F._out(t, -1, _fin(l1 / P.c - 1.0))


def r_candle2(ctx, buf: float, mode: str):
    """Second 15-minute candle: 09:30-09:44 takes out the first candle's (09:15-09:29) high by >= buf but closes (09:44)
    below the first candle's close -> the repositories' short (dirn -1); takes out its low but closes above its close
    -> long (dirn +1). cont = that direction, fade = against, from 09:45. No signal without the range fields."""
    M = ctx.minute
    h1, l1, c1 = _mfield(M, "h0929"), _mfield(M, "l0929"), _mfield(M, "c0929")
    h2, l2, c2, pc = _mfield(M, "h0944"), _mfield(M, "l0944"), _mfield(M, "c0944"), _mfield(M, "pc")
    if h1 is None or h2 is None or l1 is None or l2 is None:
        z = np.zeros(M.shape, bool)
        return F._out(z, 0, np.zeros(M.shape))
    with np.errstate(invalid="ignore", divide="ignore"):
        up = h2 / h1 - 1.0                      # h0944 = max(candle 1, candle 2): > h0929 only if candle 2 went higher
        dn = l1 / l2 - 1.0
        mv = np.abs(c2 / pc - 1.0)
    ok = np.isfinite(up) & np.isfinite(dn) & np.isfinite(c1) & (mv <= F.MAX_GAP) & ctx.m("prev_ok")
    fail_up = ok & (up > 0) & (up >= buf - 1e-12) & (c2 < c1)
    fail_dn = ok & (dn > 0) & (dn >= buf - 1e-12) & (c2 > c1)
    both = fail_up & fail_dn
    fail_up, fail_dn = fail_up & ~both, fail_dn & ~both
    trig = F._stock_rows(M, fail_up | fail_dn)
    dirn = np.where(fail_up, -1, np.where(fail_dn, 1, 0))
    return F._out(trig, dirn if mode == "cont" else -dirn, np.where(fail_up, up, np.where(fail_dn, dn, np.nan)))


def r_idx_mom3(ctx, trend: str, mode: str):
    """NIFTY 50 momentum-gainer candles: 3 green sessions in a row with rising closes, each open >= the previous close
    (up: long) / 3 red, falling, each open <= the previous close (down: short); trend "sma50": the close on the same
    side of its 50-session mean."""
    o, c = _nifty(ctx)
    o2, c2 = o[None, :], c[None, :]
    ok = np.ones(len(c), bool)
    for k in range(3):
        ok_, ck, pk = (o2, c2, F.lag(c2, 1)) if k == 0 else (F.lag(o2, k), F.lag(c2, k), F.lag(c2, k + 1))
        with np.errstate(invalid="ignore"):
            ok &= (((ck > ok_) & (ck > pk) & (ok_ >= pk)) if mode == "up" else ((ck < ok_) & (ck < pk) & (ok_ <= pk)))[0]
    if trend == "sma50":
        sma = _roll(c2, 50, "mean", 45)[0]
        with np.errstate(invalid="ignore"):
            ok &= (c > sma) if mode == "up" else (c < sma)
    with np.errstate(divide="ignore", invalid="ignore"):
        r3 = np.abs(c / F.lag(c2, 3)[0] - 1.0)
    return F._out(_row(ok) > 0, 1 if mode == "up" else -1, _row(_fin(r3)))


def r_idx_ma_bounce(ctx, n: int, mode: str):
    """NIFTY 50 reversal at a moving average: the last 3 closes within 1 % of SMA(n), today's close above it and up on
    the day (up: long) / below it and down (down: short)."""
    _o, c = _nifty(ctx)
    c2 = c[None, :]
    n = int(n)
    sma = _roll(c2, n, "mean", int(n * 0.9))
    ok = np.isfinite(sma)
    for k in range(3):
        ck, sk = (c2, sma) if k == 0 else (F.lag(c2, k), F.lag(sma, k))
        with np.errstate(divide="ignore", invalid="ignore"):
            ok = ok & (np.abs(ck / sk - 1.0) <= 0.01)
    c1 = F.lag(c2, 1)
    with np.errstate(divide="ignore", invalid="ignore"):
        d = np.abs(c2 / sma - 1.0)
        t = ok & ((c2 > sma) & (c2 > c1) if mode == "up" else (c2 < sma) & (c2 < c1))
    return F._out(t, 1 if mode == "up" else -1, _fin(-d))


# ── bg20: regular calendar / anomaly rules for every agent: the stock turn of the month (weekday count, so the
#    backtest and the live forward run decide identically), the Monday reversal of a large Friday move (stocks and
#    NIFTY), the low-volatility anomaly (a stock entering the calm end of the cross-section above its 200-day mean),
#    the afternoon trend (09:44 -> 14:29, from 14:30) and a calm-VIX NIFTY trend entry ──────────────────────────────
def _weekday(cal) -> np.ndarray:
    return (_cal_dates(cal).astype("datetime64[D]").view("int64") - 4) % 7      # 1970-01-01 was a Thursday: Mon = 0


def _weekdays_left_in_month(cal) -> np.ndarray:
    """Weekdays AFTER each session's date up to the end of its calendar month (weekends only, no holiday calendar)."""
    d = _cal_dates(cal).astype("datetime64[D]")
    nxt = (d.astype("datetime64[M]") + 1).astype("datetime64[D]")
    return np.busday_count(d + 1, nxt)


def r_tom_stock(ctx, off: int, trend: str):
    """Turn of the month (stocks): the evening when `off` weekdays of the calendar month are left after today (enter at
    the next open, ride into the new month); trend "sma200": the close above its 200-session mean. Long."""
    P = ctx.daily
    left = _weekdays_left_in_month(P.cal)
    day = (left == int(off))[None, :]
    ok = np.broadcast_to(day, P.shape) & np.isfinite(P.c)
    if trend == "sma200":
        sma = _roll(P.c, 200, "mean", 180)
        with np.errstate(invalid="ignore"):
            ok = ok & ca_clean(P, 201) & (P.c > sma)
    with np.errstate(divide="ignore", invalid="ignore"):
        r20 = P.c / F.lag(P.c, 20) - 1.0
    return F._out(ok, 1, _fin(-np.abs(np.nan_to_num(r20, nan=0.0)) + 1.0))


def r_weekend_rev(ctx, x: float, mode: str):
    """Monday reversal: on a Friday the stock moved >= x (down: fell -> long at Monday's open; up: rose -> short)."""
    P = ctx.daily
    fri = np.broadcast_to((_weekday(P.cal) == 4)[None, :], P.shape)
    with np.errstate(divide="ignore", invalid="ignore"):
        r = P.c / F.lag(P.c, 1) - 1.0
    ok = fri & ca_clean(P, 2) & np.isfinite(r) & (np.abs(r) <= 0.20)
    if mode == "down":
        return F._out(ok & (r <= -x + 1e-12), 1, _fin(-r))
    return F._out(ok & (r >= x - 1e-12), -1, _fin(r))


def r_low_vol(ctx, q: float, mode: str = "up"):
    """Low-volatility anomaly: the stock's 60-session volatility of daily log returns enters the lowest q of all stocks
    with one that day (it was above yesterday) while the close is above its 200-session mean: long."""
    P = ctx.daily
    with np.errstate(divide="ignore", invalid="ignore"):
        lr = np.log(P.c / F.lag(P.c, 1))
    vol = _roll(lr, 60, "std", 55)
    ok_clean = ca_clean(P, 201)
    vol = np.where(ok_clean, vol, np.nan)
    import pandas as pd
    pct = pd.DataFrame(vol).rank(axis=0, pct=True).to_numpy()
    sma = _roll(P.c, 200, "mean", 180)
    with np.errstate(invalid="ignore"):
        inn = np.isfinite(pct) & (pct <= q + 1e-12)
        was = F.lag(inn.astype(float), 1)
        ok = inn & (was == 0) & (P.c > sma)
    return F._out(ok, 1, _fin(-vol))


def r_aft_trend(ctx, x: float, mode: str):
    """Afternoon trend: from the 09:44 close to the 14:29 close the stock moved >= x (either side) and is still on
    the same side of yesterday's close: with it (cont) / against it (fade) from 14:30."""
    M = ctx.minute
    c1, c2, pc = _mfield(M, "c0944"), _mfield(M, "c1429"), _mfield(M, "pc")
    with np.errstate(invalid="ignore", divide="ignore"):
        r = c2 / c1 - 1.0
        d = c2 / pc - 1.0
    ok = (np.isfinite(r) & np.isfinite(d) & (np.abs(r) >= x - 1e-12) & (np.sign(r) == np.sign(d))
          & (np.abs(d) <= F.MAX_GAP) & ctx.m("prev_ok"))
    trig = F._stock_rows(M, ok)
    return F._out(trig, F._sgn(r) if mode == "cont" else -F._sgn(r), np.abs(r))


def r_idx_weekend_rev(ctx, x: float, mode: str):
    """NIFTY 50 Monday reversal: on a Friday NIFTY moved >= x (down: fell -> long at the next open; up: short)."""
    _o, c = _nifty(ctx)
    fri = _weekday(ctx.daily.cal) == 4
    with np.errstate(divide="ignore", invalid="ignore"):
        r = c / np.r_[np.nan, c[:-1]] - 1.0
    ok = fri & np.isfinite(r)
    if mode == "down":
        return F._out(_row(ok & (r <= -x + 1e-12)) > 0, 1, _row(_fin(-r)))
    return F._out(_row(ok & (r >= x - 1e-12)) > 0, -1, _row(_fin(r)))


def r_idx_calm(ctx, p: float, mode: str = "up"):
    """Calm-market trend: India VIX's 252-session percentile falls to <= p today (it was above yesterday) while NIFTY 50
    closes above its 50-session mean: long."""
    vp = np.asarray(ctx.d("vix_pct"), float)
    _o, c = _nifty(ctx)
    sma = _roll(c[None, :], 50, "mean", 45)[0]
    vp1 = np.r_[np.nan, vp[:-1]]
    with np.errstate(invalid="ignore"):
        ok = np.isfinite(vp) & np.isfinite(vp1) & (vp <= p + 1e-12) & (vp1 > p + 1e-12) & (c > sma)
    return F._out(_row(ok) > 0, 1, _row(_fin(1.0 - vp)))


# ── builder/v21 (bg21): rules from the wider internet survey (10 Dec 2026; rules only, no published result used) ──
BM_KINDS = {"buyback": ("buyback", "buy back", "buy-back"), "bonus": ("bonus",)}


def bm_next_kind(ctx, kind: str) -> np.ndarray:
    """bm_next for board meetings whose PURPOSE names `kind` (BM_KINDS: buyback / bonus; results or not): [symbols x
    sessions] int16 weekdays from session t to the next such meeting whose notice was public by t's close, 0 = none.
    Frozen in the batch bundle as f_bm_<kind>."""
    key = "d:bm_" + kind
    if key in ctx._c:
        return ctx._c[key]
    import csv
    import gzip
    words = BM_KINDS[kind]
    P = ctx.daily
    cal = np.asarray(P.cal, np.int64)
    T = len(cal)
    out = np.zeros(P.shape, np.int16)
    path = os.path.join(F.EVENTS, "boardmeet.csv.gz")
    if os.path.exists(path) and T:
        dates = _cal_dates(cal)
        closes = cal * 10000 + 1530
        with gzip.open(path, "rt", newline="") as fh:
            for r in csv.DictReader(fh):
                pur = (r.get("purpose") or "").lower()
                if not any(w in pur for w in words):
                    continue
                s_ = P.six.get((r.get("symbol") or "").strip().upper())
                nt, md = r.get("notice_ts") or "", r.get("meeting_date") or ""
                if s_ is None or len(nt) < 16 or len(md) < 10:
                    continue
                ts = int(nt[0:4] + nt[5:7] + nt[8:10] + nt[11:13] + nt[14:16])
                m = int(md.replace("-", ""))
                j = int(np.searchsorted(closes, ts, side="right"))
                k = int(np.searchsorted(cal, m))
                if j >= min(k, T):
                    continue
                nb = np.busday_count(dates[j:min(k, T)], _d64(m)).astype(np.int16)
                cur = out[s_, j:min(k, T)]
                out[s_, j:min(k, T)] = np.where((cur == 0) | ((nb > 0) & (nb < cur)), nb, cur)
    ctx._c[key] = out
    return out


def r_pre_meeting(ctx, kind: str, lead: int, mode: str):
    """Board-meeting run-up for a buyback / bonus proposal (Indian practitioner rule): such a meeting is 2 .. lead
    weekdays away (notice public by today's close): buy at the next open; pre = sell at the close before the meeting
    (hold weekdays - 1), post = at the close of the session after it (hold weekdays + 1); the "event" exit."""
    nb = bm_next_kind(ctx, kind).astype(np.int64)
    trig = (nb >= 2) & (nb <= int(lead))
    hold = np.where(trig, nb - 1 if mode == "pre" else nb + 1, 0).astype(np.int32)
    return F._out(trig, 1, np.where(trig, 1.0 / np.maximum(nb, 1), np.nan), hold)


def r_fip_mom(ctx, q: float, idt: float):
    """Frog-in-the-pan momentum (Da, Gurun and Warachka 2014): the 12-1 return (close 21 sessions ago over the close
    252 sessions ago) enters the top q of the cross-section while its information discreteness ID = sign(ret) x
    (share of down days - share of up days) over those sessions is <= idt (a continuous, quiet climb). Long."""
    P = ctx.daily
    c21, c252 = F.lag(P.c, 21), F.lag(P.c, 252)
    with np.errstate(divide="ignore", invalid="ignore"):
        ret = c21 / c252 - 1.0
        r1 = P.c / F.lag(P.c, 1) - 1.0
    up = _roll(np.where(np.isfinite(r1), (r1 > 0).astype(float), np.nan), 231, "mean", 200)
    dn = _roll(np.where(np.isfinite(r1), (r1 < 0).astype(float), np.nan), 231, "mean", 200)
    up, dn = F.lag(up, 21), F.lag(dn, 21)
    idv = np.sign(ret) * (dn - up)
    ret = np.where(ca_clean(P, 253), ret, np.nan)
    import pandas as pd
    pct = pd.DataFrame(ret).rank(axis=0, pct=True).to_numpy()
    with np.errstate(invalid="ignore"):
        inn = np.isfinite(pct) & (pct >= 1.0 - q - 1e-12) & np.isfinite(idv) & (idv <= idt + 1e-12) & (ret > 0)
        was = F.lag(inn.astype(float), 1)
        ok = inn & (was == 0)
    return F._out(ok, 1, _fin(-idv))


def r_illiq(ctx, q: float, mv: float):
    """Amihud illiquidity premium (Amihud 2002): on the first session of each month, buy the stocks in the most
    illiquid q of the cross-section by the 250-session mean of |daily return| / traded value, among those trading at
    least mv rupees a day on average (so the trade can be filled). Long."""
    P = ctx.daily
    cal = np.asarray(P.cal, np.int64)
    with np.errstate(divide="ignore", invalid="ignore"):
        val = P.c * P.v
        r1 = P.c / F.lag(P.c, 1) - 1.0
        a = np.where((val > 0) & np.isfinite(r1), np.abs(r1) / val, np.nan)
    ill = _roll(a, 250, "mean", 220)
    mval = _roll(np.where(val > 0, val, np.nan), 250, "mean", 220)
    ok_clean = ca_clean(P, 251)
    ill = np.where(ok_clean & (mval >= mv - 1e-6), ill, np.nan)
    import pandas as pd
    pct = pd.DataFrame(ill).rank(axis=0, pct=True).to_numpy()
    first = np.r_[False, (cal[1:] // 100) != (cal[:-1] // 100)] if len(cal) else np.zeros(0, bool)
    with np.errstate(invalid="ignore"):
        ok = first[None, :] & np.isfinite(pct) & (pct >= 1.0 - q - 1e-12)
    return F._out(ok, 1, _fin(pct))


EXPIRY_TUESDAY_FROM = 20250901     # NSE index expiries moved from Thursday to Tuesday (SEBI, 1 Sep 2025)


def monthly_expiry(yyyymm: int) -> int:
    """The nominal NIFTY / BANKNIFTY monthly expiry of a month (no holiday shift): its last Thursday, from Sep 2025
    its last Tuesday. yyyymmdd."""
    y, m = divmod(int(yyyymm), 100)
    end = (np.datetime64(f"{y:04d}-{m:02d}", "M") + 1).astype("datetime64[D]") - 1
    wd = 3 if y * 100 + m < EXPIRY_TUESDAY_FROM // 100 else 1           # Mon = 0
    back = (int((end.astype("datetime64[D]").view("int64") - 4) % 7) - wd) % 7   # 1970-01-01 was a Thursday (3)
    d = end - back
    return int(str(d).replace("-", ""))


def r_idx_expiry_week(ctx, off: int):
    """Monthly expiry week (Indian practitioner rule): the evening when `off` weekdays lie from today (included) to the
    nominal monthly expiry (excluded; last Thursday, last Tuesday from Sep 2025; a weekday count, no holiday shift, so
    the backtest and the live forward run decide identically): long NIFTY from the next open."""
    cal = np.asarray(ctx.daily.cal, np.int64)
    _o, c = _nifty(ctx)
    ok = np.zeros(len(cal), bool)
    if len(cal):
        dates = _cal_dates(cal)
        exp = np.array([monthly_expiry(int(d) // 100) for d in cal], np.int64)
        exp = np.where(exp < cal, [monthly_expiry(int(d) // 100 + (89 if int(d) // 100 % 100 == 12 else 1))
                                   for d in cal], exp)
        left = np.array([np.busday_count(dates[t], _d64(int(exp[t]))) for t in range(len(cal))])
        ok = (left == int(off)) & np.isfinite(c)
    return F._out(_row(ok) > 0, 1, _row(np.ones(len(cal))))


def r_idx_overnight(ctx, f: str):
    """Overnight index premium (the night effect: index returns accrue mostly between the close and the next open):
    buy NIFTY / BANKNIFTY futures at 15:21, sell at the next 09:15 auction; f "up" = only when the index is up on the
    day at 15:20."""
    M = ctx.minute
    c, pc = _mfield(M, "c1520"), _mfield(M, "pc")
    trig = np.zeros(M.shape, bool)
    for nm in F.INDEX_MIN:
        i = M.six[nm]
        with np.errstate(invalid="ignore"):
            ok = np.isfinite(c[i]) & np.isfinite(pc[i]) & (pc[i] > 0)
            if f == "up":
                ok = ok & (c[i] > pc[i])
        trig[i] = ok
    trig &= ctx.m("prev_ok")
    return F._out(trig, 1, 1.0)



# ── builder/v22 (bg22): common screener / chart rules still missing (candles, volume, relative strength, squeeze) ──
def _ret_to(c, k: int):
    with np.errstate(divide="ignore", invalid="ignore"):
        return c / F.lag(c, k) - 1.0


def r_engulf(ctx, x: float, mode: str):
    """Engulfing candle after a move: up = yesterday red, today green with its body covering yesterday's body
    (open <= yesterday's close, close >= yesterday's open) after a 5-session fall to yesterday of >= x: long; down =
    the mirror image after a rise: short."""
    P = ctx.daily
    o, c = np.asarray(P.o, float), np.asarray(P.c, float)
    o1, c1 = F.lag(o, 1), F.lag(c, 1)
    r5 = F.lag(_ret_to(c, 5), 1)
    ok = ca_clean(P, 7)
    with np.errstate(invalid="ignore", divide="ignore"):
        if mode == "up":
            t = ok & (c1 < o1) & (c > o) & (o <= c1) & (c >= o1) & (r5 <= -x + 1e-12)
            return F._out(t, 1, _fin((c - o) / (o1 - c1)))
        t = ok & (c1 > o1) & (c < o) & (o >= c1) & (c <= o1) & (r5 >= x - 1e-12)
        return F._out(t, -1, _fin((o - c) / (c1 - o1)))


def r_hammer(ctx, x: float, mode: str):
    """Hammer / shooting star after a move: up = the lower shadow >= 2 x the body, the upper shadow <= the body, the
    close in the top 40 % of the range, after a 5-session fall to today of >= x: long; down = the mirror image (upper
    shadow, close in the bottom 40 %) after a rise: short."""
    P = ctx.daily
    o, h, l, c = (np.asarray(a, float) for a in (P.o, P.h, P.l, P.c))
    rng = h - l
    body = np.abs(c - o)
    lo_sh, up_sh = np.minimum(o, c) - l, h - np.maximum(o, c)
    r5 = _ret_to(c, 5)
    ok = ca_clean(P, 6) & (rng > 0)
    with np.errstate(invalid="ignore", divide="ignore"):
        pos = (c - l) / np.where(rng > 0, rng, np.nan)
        if mode == "up":
            t = ok & (lo_sh >= 2 * body) & (up_sh <= body) & (pos >= 0.6) & (r5 <= -x + 1e-12)
            return F._out(t, 1, _fin(lo_sh / rng))
        t = ok & (up_sh >= 2 * body) & (lo_sh <= body) & (pos <= 0.4) & (r5 >= x - 1e-12)
        return F._out(t, -1, _fin(up_sh / rng))


def r_pocket_pivot(ctx, n: int):
    """Pocket pivot (Morales-Kacher): an up close on volume above the largest down-day volume of the previous 10
    sessions, the close above its n-session mean. Long."""
    P = ctx.daily
    c, v = np.asarray(P.c, float), np.asarray(P.v, float)
    c1 = F.lag(c, 1)
    with np.errstate(invalid="ignore"):
        dv = np.where(c < c1, v, 0.0)
    dv = np.where(np.isfinite(c) & np.isfinite(c1), dv, np.nan)
    mx = F.lag(_roll(dv, 10, "max", 8), 1)
    sma = _roll(c, int(n), "mean", int(n))
    ok = ca_clean(P, max(int(n), 12))
    with np.errstate(invalid="ignore", divide="ignore"):
        t = ok & (c > c1) & (mx > 0) & (v > mx) & (c > sma)
        return F._out(t, 1, _fin(v / mx))


def r_rs_line(ctx, n: int, mode: str, lead: str = "any"):
    """Relative strength line (close / NIFTY 50 close): up = a fresh n-session high of the line today (not
    yesterday), close above its 50-session mean, lead "lead" = while the price itself is still below its n-session
    high (the line leads): long; down = a fresh n-session low below the 50-session mean: short."""
    P = ctx.daily
    c = np.asarray(P.c, float)
    _o, nc = _nifty(ctx)
    with np.errstate(divide="ignore", invalid="ignore"):
        rs = c / nc[None, :]
    n = int(n)
    hi, lo = _roll(rs, n, "max", n), _roll(rs, n, "min", n)
    hi1, lo1 = F.lag(hi, 1), F.lag(lo, 1)
    sma = _roll(c, 50, "mean", 45)
    ok = ca_clean(P, n + 1) & np.isfinite(rs)
    with np.errstate(invalid="ignore"):
        if mode == "up":
            t = ok & (rs >= hi - 1e-15) & (rs > hi1) & (c > sma)
            if lead == "lead":
                t = t & (c < _roll(c, n, "max", n) - 1e-12)
            return F._out(t, 1, _fin(rs / hi1))
        t = ok & (rs <= lo + 1e-15) & (rs < lo1) & (c < sma)
        return F._out(t, -1, _fin(lo1 / rs))


def _squeeze(c, look: int):
    """(bandwidth squeezed in the last 5 sessions, upper band, lower band) of Bollinger(20, 2) on closes [rows x T]."""
    sma = _roll(c, 20, "mean", 20)
    sd = _roll(c, 20, "std", 20)
    with np.errstate(divide="ignore", invalid="ignore"):
        bw = 4.0 * sd / sma
    mn = F.lag(_roll(bw, int(look), "min", int(look)), 1)
    rec = F.lag(_roll(bw, 5, "min", 5), 1)
    with np.errstate(invalid="ignore"):
        sq = np.isfinite(mn) & (rec <= mn * (1.0 + 1e-9))
    return sq, sma + 2.0 * sd, sma - 2.0 * sd


def r_squeeze(ctx, look: int, mode: str):
    """Bollinger squeeze breakout: the band width (20, 2) hit its lowest of `look` sessions within the last 5
    sessions, then the close breaks out of the band (up: above the upper band, long; down: below the lower, short),
    yesterday's close inside it."""
    P = ctx.daily
    c = np.asarray(P.c, float)
    sq, ub, lb = _squeeze(c, look)
    c1, ub1, lb1 = F.lag(c, 1), F.lag(ub, 1), F.lag(lb, 1)
    ok = ca_clean(P, int(look) + 21) & sq
    with np.errstate(invalid="ignore", divide="ignore"):
        if mode == "up":
            return F._out(ok & (c > ub) & (c1 <= ub1), 1, _fin(c / ub))
        return F._out(ok & (c < lb) & (c1 >= lb1), -1, _fin(lb / c))


def r_mfi(ctx, lvl: float, mode: str):
    """Money Flow Index(14) on the typical price: crosses back above lvl (up: long) / back below 100 - lvl (down:
    short)."""
    P = ctx.daily
    tp = (np.asarray(P.h, float) + np.asarray(P.l, float) + np.asarray(P.c, float)) / 3.0
    mf = tp * np.asarray(P.v, float)
    tp1 = F.lag(tp, 1)
    ok_v = np.isfinite(tp) & np.isfinite(tp1) & np.isfinite(mf)
    with np.errstate(invalid="ignore"):
        pos = np.where(ok_v, np.where(tp > tp1, mf, 0.0), np.nan)
        neg = np.where(ok_v, np.where(tp < tp1, mf, 0.0), np.nan)
    sp, sn = _roll(pos, 14, "sum", 14), _roll(neg, 14, "sum", 14)
    with np.errstate(invalid="ignore", divide="ignore"):
        mfi = 100.0 * sp / (sp + sn)
    m1 = F.lag(mfi, 1)
    ok = ca_clean(P, 16) & np.isfinite(mfi) & np.isfinite(m1)
    with np.errstate(invalid="ignore"):
        if mode == "up":
            return F._out(ok & (m1 <= lvl) & (mfi > lvl), 1, _fin(mfi - m1))
        return F._out(ok & (m1 >= 100.0 - lvl) & (mfi < 100.0 - lvl), -1, _fin(m1 - mfi))


def r_obv(ctx, n: int, mode: str):
    """On-balance volume leads price: up = OBV (over the last n + 1 sessions) makes a fresh n-session high while the
    close is below its own n-session high (accumulation): long; down = a fresh low while the close is above its
    n-session low (distribution): short."""
    P = ctx.daily
    c, v = np.asarray(P.c, float), np.asarray(P.v, float)
    n = int(n)
    with np.errstate(invalid="ignore"):
        step = np.nan_to_num(np.sign(c - F.lag(c, 1)) * v, nan=0.0)
    obv = np.cumsum(step, axis=1)
    hi, lo = _roll(obv, n, "max", n), _roll(obv, n, "min", n)
    hi1, lo1 = F.lag(hi, 1), F.lag(lo, 1)
    ok = ca_clean(P, n + 1) & np.isfinite(c)
    vm = _roll(v, n, "mean", n)
    with np.errstate(invalid="ignore", divide="ignore"):
        if mode == "up":
            t = ok & (obv >= hi) & (obv > hi1) & (c < _roll(c, n, "max", n) - 1e-12)
            return F._out(t, 1, _fin((obv - hi1) / vm))
        t = ok & (obv <= lo) & (obv < lo1) & (c > _roll(c, n, "min", n) + 1e-12)
        return F._out(t, -1, _fin((lo1 - obv) / vm))


def r_idx_engulf(ctx, x: float, mode: str):
    """NIFTY 50 engulfing day (open / close bodies) after a 5-session move of >= x against it: up long, down short."""
    o, c = _nifty(ctx)
    o1, c1 = np.r_[np.nan, o[:-1]], np.r_[np.nan, c[:-1]]
    with np.errstate(divide="ignore", invalid="ignore"):
        r5 = c1 / np.r_[np.full(6, np.nan), c[:-6]][:len(c)] - 1.0
        if mode == "up":
            t = (c1 < o1) & (c > o) & (o <= c1) & (c >= o1) & (r5 <= -x + 1e-12)
            return F._out(_row(t) > 0, 1, _row(_fin((c - o) / (o1 - c1))))
        t = (c1 > o1) & (c < o) & (o >= c1) & (c <= o1) & (r5 >= x - 1e-12)
        return F._out(_row(t) > 0, -1, _row(_fin((o - c) / (c1 - o1))))


def r_idx_squeeze(ctx, look: int, mode: str):
    """NIFTY 50 Bollinger squeeze breakout (r_squeeze on NIFTY 50's closes): up long, down short."""
    _o, c = _nifty(ctx)
    c = c[None, :]
    sq, ub, lb = _squeeze(c, look)
    c1, ub1, lb1 = F.lag(c, 1), F.lag(ub, 1), F.lag(lb, 1)
    with np.errstate(invalid="ignore", divide="ignore"):
        if mode == "up":
            return F._out(sq & (c > ub) & (c1 <= ub1), 1, _fin(c / ub))
        return F._out(sq & (c < lb) & (c1 >= lb1), -1, _fin(lb / c))



# ── builder/v23 (bg23): option-chain sentiment from the stored F&O bhavcopy parts (PCR, open-interest walls) ──
OPT_SENT_KEYS = ("idx_pcr", "idx_cw", "idx_pw", "stk_pcr", "stk_cw", "stk_pw")


def _opt_dirs() -> list:
    out = []
    for d in (F.OLD_VIEW, F.NSE_NEW):
        if d and os.path.abspath(d) not in [os.path.abspath(x) for x in out]:
            out.append(d)
    return out


def opt_sent(ctx) -> dict:
    """Option-chain sentiment per session from the F&O bhavcopy parts (<nse>/fo_parts/optidx and optstk, both eras):
      idx_pcr [T]       NIFTY options: put OI / call OI over every expiry at the session's close
      idx_cw / idx_pw   NIFTY nearest expiry: the strike with the largest call / put OI, as a distance from the
                        underlying (strike / underlying - 1: unit-free, so a stock's corporate-action adjustment of the
                        daily panel never mixes with unadjusted strikes)
      stk_pcr, stk_cw, stk_pw [S x T]  the same per F&O stock (optstk aggregates)
    NaN where a session has no part. Frozen in the batch bundle as f_os_<key>; any read error -> all NaN (no signal),
    so a missing or malformed part can never break a batch's freeze."""
    key = "d:opt_sent"
    if key in ctx._c:
        return ctx._c[key]
    P = ctx.daily
    T = len(P.cal)
    out = {k: np.full(T, np.nan) for k in OPT_SENT_KEYS[:3]}
    out.update({k: np.full(P.shape, np.nan) for k in OPT_SENT_KEYS[3:]})
    try:
        import glob
        import hashlib
        import json
        h = hashlib.sha1(json.dumps([list(map(str, P.syms)), [int(x) for x in P.cal], "os1"]).encode())
        for d in _opt_dirs():
            for sub in ("optidx", "optstk"):
                for f in sorted(glob.glob(os.path.join(d, "fo_parts", sub, "*.csv.gz"))):
                    st = os.stat(f)
                    h.update(f"{sub}/{os.path.basename(f)}:{st.st_size}:{int(st.st_mtime)}".encode())
        cpath = F._cache(f"opt_sent_{h.hexdigest()[:16]}.npz")
        if os.path.exists(cpath):                  # the parts are many small files: read them once per data state
            z = np.load(cpath)
            out = {k: z[k] for k in OPT_SENT_KEYS}
        else:
            _opt_sent_fill(P, out)
            try:
                np.savez_compressed(cpath, **{k: np.asarray(v, np.float32 if k.startswith("stk") else float)
                                              for k, v in out.items()})
            except OSError:
                pass                               # no cache: the next freeze reads the parts again
    except Exception:  # noqa: BLE001 - research input: no signal rather than a failed freeze
        out = {k: np.full(T, np.nan) for k in OPT_SENT_KEYS[:3]}
        out.update({k: np.full(P.shape, np.nan) for k in OPT_SENT_KEYS[3:]})
    for k in OPT_SENT_KEYS[3:]:
        out[k] = out[k].astype(np.float32)          # [S x T], mostly NaN: half the memory, compresses to little
    ctx._c[key] = out
    return out


def _opt_sent_fill(P, out: dict) -> None:
    import glob
    import pandas as pd
    tix = {int(d): i for i, d in enumerate(np.asarray(P.cal, np.int64))}
    six = P.six if hasattr(P, "six") else {s: i for i, s in enumerate(P.syms)}
    seen = set()
    for d in _opt_dirs():
        for f in sorted(glob.glob(os.path.join(d, "fo_parts", "optidx", "*.csv.gz"))):
            day = int(os.path.basename(f)[:8])
            t = tix.get(day)
            if t is None or ("i", day) in seen:
                continue
            seen.add(("i", day))
            try:
                df = pd.read_csv(f, usecols=["symbol", "expiry", "strike", "type", "oi", "underlying"],
                                 dtype={"symbol": str, "type": str, "expiry": str})
            except Exception:  # noqa: BLE001 - one unreadable part: that session has no index sentiment
                continue
            df = df[df["symbol"] == "NIFTY"]
            if not len(df):
                continue
            oi = pd.to_numeric(df["oi"], errors="coerce").fillna(0.0)
            ce = df["type"].str.upper() == "CE"
            co, po = float(oi[ce].sum()), float(oi[~ce].sum())
            if co > 0:
                out["idx_pcr"][t] = po / co
            ex = df["expiry"].str.replace("-", "").astype(int)
            fut = ex >= day
            if not fut.any():
                continue
            m = fut & (ex == ex[fut].min())
            und = pd.to_numeric(df["underlying"], errors="coerce")[m].median()
            if not (np.isfinite(und) and und > 0):
                continue
            k = pd.to_numeric(df["strike"], errors="coerce")
            for typ, col in ((ce, "idx_cw"), (~ce, "idx_pw")):
                mm = m & typ
                if mm.any() and oi[mm].max() > 0:
                    out[col][t] = float(k[mm][oi[mm].idxmax()]) / und - 1.0
        for f in sorted(glob.glob(os.path.join(d, "fo_parts", "optstk", "*.csv.gz"))):
            day = int(os.path.basename(f)[:8])
            t = tix.get(day)
            if t is None or ("s", day) in seen:
                continue
            seen.add(("s", day))
            try:
                df = pd.read_csv(f, dtype={"symbol": str, "expiry": str})
            except Exception:  # noqa: BLE001 - one unreadable part: that session has no stock sentiment
                continue
            if not len(df) or not {"symbol", "expiry", "call_oi", "put_oi"} <= set(df.columns):
                continue
            for c in ("max_call_oi_strike", "max_put_oi_strike", "underlying"):
                if c not in df.columns:        # older aggregates may lack a column: no wall that day
                    df[c] = np.nan
            df["ex"] = df["expiry"].str.replace("-", "").astype(int)
            for c in ("call_oi", "put_oi", "max_call_oi_strike", "max_put_oi_strike", "underlying"):
                df[c] = pd.to_numeric(df[c], errors="coerce")
            tot = df.groupby("symbol")[["call_oi", "put_oi"]].sum()
            near = df[df["ex"] >= day].sort_values("ex").drop_duplicates("symbol", keep="first").set_index("symbol")
            for sym, r in tot.iterrows():
                i = six.get(str(sym).strip().upper())
                if i is None:
                    continue
                if r["call_oi"] > 0:
                    out["stk_pcr"][i, t] = r["put_oi"] / r["call_oi"]
                if sym in near.index:
                    n = near.loc[sym]
                    u = n["underlying"]
                    if np.isfinite(u) and u > 0:
                        out["stk_cw"][i, t] = n["max_call_oi_strike"] / u - 1.0
                        out["stk_pw"][i, t] = n["max_put_oi_strike"] / u - 1.0


def _fresh(x):
    x = np.asarray(x, bool)
    return x & ~(F.lag(x.astype(float), 1) > 0)


def r_idx_pcr(ctx, p: float, mode: str):
    """NIFTY put-call ratio (open interest, every expiry) at an extreme of its previous 252 sessions, contrarian:
    high = PCR percentile rising to >= p (crowded puts) -> long; low = falling to <= 1 - p (crowded calls) -> short."""
    pcr = opt_sent(ctx)["idx_pcr"]
    pct = F.trailing_rank_pct(pcr, 252, 200)
    with np.errstate(invalid="ignore"):
        if mode == "high":
            return F._out(_row(_fresh(pct >= p - 1e-12)) > 0, 1, _row(_fin(pct)))
        return F._out(_row(_fresh(pct <= 1.0 - p + 1e-12)) > 0, -1, _row(_fin(1.0 - pct)))


def r_idx_oi_wall(ctx, x: float, mode: str):
    """NIFTY nearest-expiry open-interest walls (the strikes with the largest call / put OI): support = the index
    closes within x above the put wall (first day) -> long; resist = within x below the call wall -> short; break_up =
    the close goes above the call wall (yesterday at or below it) -> long; break_down = below the put wall -> short."""
    o = opt_sent(ctx)
    cw, pw = o["idx_cw"], o["idx_pw"]
    cw1, pw1 = np.r_[np.nan, cw[:-1]], np.r_[np.nan, pw[:-1]]
    with np.errstate(invalid="ignore"):
        if mode == "support":
            return F._out(_row(_fresh((pw <= 0) & (pw >= -x - 1e-12))) > 0, 1, _row(_fin(x + pw)))
        if mode == "resist":
            return F._out(_row(_fresh((cw >= 0) & (cw <= x + 1e-12))) > 0, -1, _row(_fin(x - cw)))
        if mode == "break_up":
            return F._out(_row((cw < 0) & (cw1 >= 0)) > 0, 1, _row(_fin(-cw)))
        return F._out(_row((pw > 0) & (pw1 <= 0)) > 0, -1, _row(_fin(pw)))


def r_stk_pcr(ctx, p: float, mode: str):
    """A stock's put-call ratio (open interest, every expiry) at an extreme of its last 120 sessions (today
    included), contrarian: high (percentile rising to >= p) -> long; low (falling to <= 1 - p) -> short."""
    import pandas as pd
    pcr = opt_sent(ctx)["stk_pcr"]
    pct = pd.DataFrame(pcr.T).rolling(120, min_periods=100).rank(pct=True).to_numpy().T
    pct = np.where(np.isfinite(pcr), pct, np.nan)
    with np.errstate(invalid="ignore"):
        if mode == "high":
            return F._out(_fresh(pct >= p - 1e-12), 1, _fin(pct))
        return F._out(_fresh(pct <= 1.0 - p + 1e-12), -1, _fin(1.0 - pct))


def r_stk_oi_wall(ctx, mode: str, x: float = 0.0):
    """A stock's nearest-expiry OI walls: break_up = the close moves above the largest-call-OI strike (yesterday at or
    below it) -> long (call writers cover); break_down = below the largest-put-OI strike -> short."""
    o = opt_sent(ctx)
    cw, pw = o["stk_cw"], o["stk_pw"]
    cw1, pw1 = F.lag(cw, 1), F.lag(pw, 1)
    with np.errstate(invalid="ignore"):
        if mode == "break_up":
            return F._out((cw < -x) & (cw1 >= 0), 1, _fin(-cw))
        return F._out((pw > x) & (pw1 <= 0), -1, _fin(pw))


# ── builder/v26 (bg26): the minute blocks on the INDEX rows (NIFTY / BANKNIFTY futures, futures agent) ──────────────
# The stock functions are reused unchanged on a read-only view of the minute panel whose `stocks` are the two index rows
# (datagen_features.INDEX_MIN), so an index block decides exactly like its stock twin on the index's own 1-minute bars
# (no volume field is read by any of them).
class _IndexRowsPanel:
    def __init__(self, M):
        self._M = M
        self.stocks = np.array([M.six[n] for n in F.INDEX_MIN if n in M.six], np.int64)

    def __getattr__(self, k):
        return getattr(self._M, k)


class _IndexRowsCtx:
    def __init__(self, ctx):
        self._ctx = ctx
        self.minute = _IndexRowsPanel(ctx.minute)

    def __getattr__(self, k):
        return getattr(self._ctx, k)


def _on_index(fn):
    def r(ctx, **kw):
        return fn(_IndexRowsCtx(ctx), **kw)
    r.__name__ = "r_idx_min_" + fn.__name__[2:]
    r.__doc__ = f"bg26: {fn.__name__} on the index rows of the minute grid."
    return r


r_idx_min_halfhour = _on_index(r_halfhour_mom)
r_idx_min_orb = _on_index(r_orb)
r_idx_min_open15 = _on_index(r_open15)
r_idx_min_ohl = _on_index(r_ohl)
r_idx_min_candle2 = _on_index(r_candle2)
r_idx_min_aft_trend = _on_index(r_aft_trend)


# ── builder/v27 (bg27): the BANKNIFTY agent ─────────────────────────────────────────────────────────────────────────
#   daily  every NIFTY-50-close index block recomputed on BANK NIFTY's own daily bars (Engine.idx["BANKNIFTY"], built
#          from the _NIFTYBANK_min 1-minute bars; attached to the context as ctx.bank_daily): the block function is the
#          unchanged NIFTY one, run on a copy of the context whose daily panel's `nifty` series IS BANK NIFTY's (its own
#          feature cache, so a NIFTY value can never be served for BANK NIFTY or back); VIX / stock fields unchanged
#   rel    BANK NIFTY vs NIFTY 50 relative strength: daily (r_bn_rel) and the first minutes of the session
#          (r_idx_min_rel_open / r_idx_min_rel_open30 = the stock relative-open blocks on the index rows; NIFTY's own
#          row is 0 by construction, so only BANK NIFTY can trigger)
class _BankDailyPanel:
    def __init__(self, P, bank: dict):
        self._P = P
        self.nifty = {"o": np.asarray(bank["o"], float), "c": np.asarray(bank["c"], float)}

    def __getattr__(self, k):
        return getattr(self._P, k)


def _bank_series(ctx) -> dict:
    b = getattr(ctx, "bank_daily", None)
    if b is None:
        T = len(ctx.daily.cal)
        return {"o": np.full(T, np.nan), "c": np.full(T, np.nan)}
    return b


def bank_ctx(ctx):
    """A copy of the context whose daily `nifty` series is BANK NIFTY's (cached on the context; own feature cache)."""
    bc = getattr(ctx, "_bank_ctx", None)
    if bc is None:
        import copy
        bc = copy.copy(ctx)
        bc.daily = _BankDailyPanel(ctx.daily, _bank_series(ctx))
        bc._c = {}
        try:
            ctx._bank_ctx = bc
        except AttributeError:
            pass
    return bc


def _on_bank(fn):
    def r(ctx, **kw):
        return fn(bank_ctx(ctx), **kw)
    r.__name__ = "r_bn_" + fn.__name__[2:]
    r.__doc__ = f"bg27: {fn.__name__} on BANK NIFTY's own daily bars."
    return r


BANK_DAILY_FNS = ("r_idx_rsi2", "r_idx_streak", "r_idx_ma200", "r_idx_breakout", "r_idx_gap_hold", "r_idx_ema_cross",
                  "r_idx_macd", "r_idx_tsmom", "r_idx_rsi14", "r_idx_boll", "r_idx_donchian", "r_idx_rsi_sma",
                  "r_idx_consol", "r_idx_mom3", "r_idx_ma_bounce", "r_idx_weekend_rev", "r_idx_calm", "r_idx_engulf",
                  "r_idx_squeeze")
BANK_EXTRA = {"r_bn_" + n[2:]: _on_bank(globals()[n]) for n in BANK_DAILY_FNS}


def r_bn_rel(ctx, n: int, x: float, mode: str):
    """BANK NIFTY's n-session return minus NIFTY 50's is >= x in size: with it (cont: the leader keeps leading) /
    against it (fade: the spread mean-reverts); trades BANK NIFTY from the next open."""
    b = _bank_series(ctx)
    bc, nc = np.asarray(b["c"], float), np.asarray(ctx.daily.nifty["c"], float)
    with np.errstate(divide="ignore", invalid="ignore"):
        rel = (bc / F.lag(bc[None, :], int(n))[0] - 1.0) - (nc / F.lag(nc[None, :], int(n))[0] - 1.0)
    ok = np.isfinite(rel) & (np.abs(rel) >= x - 1e-12)
    sd = np.sign(rel) if mode == "cont" else -np.sign(rel)
    return F._out(_row(ok) > 0, _row(np.where(ok, sd, 0)).astype(np.int8), _row(np.abs(rel)))


r_idx_min_rel_open = _on_index(r_rel_open)
r_idx_min_rel_open30 = _on_index(r_rel_open30)



# ── builder/v31 (bg28): participant-wise OI beyond FII / Client index futures; deliveries with OI; deal streaks ──
def part_extra(ctx) -> dict:
    """{key: [T]} the stratlab/part_extra.PART_X_KEYS (FII / Pro index futures, stock futures and index options long /
    short, contracts) per session from the participant-wise OI files (datagen_features.build_participant's files and
    eras; build_participant itself is pinned and reads only FII / Client index futures). Read once per data state
    (cached on disk by the files' size / mtime and the calendar), frozen in the batch bundle as f_px_<key>; a missing
    file / column = NaN = no signal; any read error -> all NaN, never a failed freeze."""
    from . import part_extra as PX
    key = "d:part_x"
    if key in ctx._c:
        return ctx._c[key]
    P = ctx.daily
    T = len(P.cal)
    try:
        import hashlib
        import json
        h = hashlib.sha1(json.dumps([[int(x) for x in P.cal], "px1"]).encode())
        for path, lo, hi in PX.files():
            st = os.stat(path) if os.path.exists(path) else None
            h.update(f"{path}:{lo}:{hi}:{st.st_size if st else -1}:{int(st.st_mtime) if st else -1}".encode())
        cpath = F._cache(f"part_x_{h.hexdigest()[:16]}.npz")
        if os.path.exists(cpath):
            z = np.load(cpath)
            out = {k: np.asarray(z[k], float) for k in PX.PART_X_KEYS}
        else:
            out = PX.build_participant_extra(P)
            try:
                np.savez_compressed(cpath, **out)
            except OSError:
                pass                               # no cache: the next freeze reads the files again
    except Exception:  # noqa: BLE001 - research input: no signal rather than a failed freeze
        out = PX.empty(T)
    ctx._c[key] = out
    return out


def _part_z(net, z: float):
    """|1-day change of net| >= z standard deviations of the previous 250 changes (>= 200): (trigger, sign, |z|)."""
    net = np.asarray(net, float)
    dn = net - F.lag(net[None, :], 1)[0]
    with np.errstate(invalid="ignore", divide="ignore"):
        zz = dn / F.trailing_std(dn[None, :], 250, 200)[0]
        ok = np.isfinite(zz) & (np.abs(zz) >= z - 1e-12)
    return ok, np.sign(np.nan_to_num(zz)), np.abs(zz)


def r_fii_long_share(ctx, q: float, mode: str):
    """FII index-futures long share L / (L + S) ENTERING the top / bottom q of its previous 250 sessions (>= 200):
    with = long at the top, short at the bottom (follow the FIIs); against = the reverse. Trades the index."""
    px = part_extra(ctx)
    L, S = px["fii_fut_idx_long"], px["fii_fut_idx_short"]
    with np.errstate(invalid="ignore", divide="ignore"):
        pct = F.trailing_rank_pct(L / (L + S), 250, 200)
        top, bot = _fresh(pct >= 1.0 - q - 1e-12), _fresh(pct <= q + 1e-12)
    sd = np.where(top, 1, np.where(bot, -1, 0)) * (1 if mode == "with" else -1)
    rk = np.where(top, pct, 1.0 - pct)
    return F._out(_row(top | bot) > 0, _row(sd).astype(np.int8), _row(_fin(rk)))


def r_fii_opt_bias(ctx, z: float):
    """FII index-options net bullish position (call long - call short) - (put long - put short) changes by >= z
    standard deviations (previous 250 daily changes) in a day: trade the index with the FIIs."""
    px = part_extra(ctx)
    net = (px["fii_opt_idx_call_long"] - px["fii_opt_idx_call_short"]) - \
        (px["fii_opt_idx_put_long"] - px["fii_opt_idx_put_short"])
    ok, sg, az = _part_z(net, z)
    return F._out(_row(ok) > 0, _row(np.where(ok, sg, 0)).astype(np.int8), _row(az))


def r_fii_stk_fut(ctx, z: float):
    """FII stock-futures net position (long - short) changes by >= z standard deviations in a day (market risk
    appetite): trade the index with it."""
    px = part_extra(ctx)
    ok, sg, az = _part_z(px["fii_fut_stk_long"] - px["fii_fut_stk_short"], z)
    return F._out(_row(ok) > 0, _row(np.where(ok, sg, 0)).astype(np.int8), _row(az))


def r_pro_flow(ctx, z: float, mode: str):
    """Pro (proprietary traders') index-futures net position changes by >= z standard deviations in a day: with = the
    direction of the change, against = the reverse."""
    px = part_extra(ctx)
    ok, sg, az = _part_z(px["pro_fut_idx_long"] - px["pro_fut_idx_short"], z)
    sd = np.where(ok, sg, 0) * (1 if mode == "with" else -1)
    return F._out(_row(ok) > 0, _row(sd).astype(np.int8), _row(az))


def r_deliv_oi(ctx, pp: float, day: str):
    """Delivery % >= its 20-session mean + pp points AND stock-futures OI up >= 10 % on the day AND a >= 2 % up (long)
    / down (short) day: informed buying / selling with new futures positions (F&O names: no OI change otherwise);
    ca_clean over the day's return."""
    P = ctx.daily
    ds, doi, r1 = ctx.d("dp_shock"), ctx.d("doi"), ctx.d("ret1")
    with np.errstate(invalid="ignore"):
        base = ca_clean(P, 2) & (ds >= pp - 1e-12) & (doi >= 0.10 - 1e-12)
        if day == "up":
            return F._out(base & (r1 >= 0.02), 1, ds)
        return F._out(base & (r1 <= -0.02), -1, ds)


def r_inst_streak(ctx, k: int, mode: str):
    """Institutions net-bought (accum, long) / net-sold (distrib, short) the stock in bulk / block deals on >= k of
    the last 5 sessions (today included) with a 5-session net >= Rs 20 crore (accum) / <= -Rs 20 crore (distrib)."""
    x = np.nan_to_num(np.asarray(ctx.d("deals")["inst"], float), nan=0.0)

    def roll5(a):
        cs = np.cumsum(a, axis=1)
        w = cs.copy()
        w[:, 5:] -= cs[:, :-5]
        return w
    net5 = roll5(x)
    if mode == "accum":
        return F._out((roll5((x > 0).astype(float)) >= k - 1e-9) & (net5 >= 20.0 - 1e-9), 1, np.abs(net5))
    return F._out((roll5((x < 0).astype(float)) >= k - 1e-9) & (net5 <= -20.0 + 1e-9), -1, np.abs(net5))


# ── builder/v32 (bg29): multi-day price patterns, volatility-regime and relative-strength filters, the monthly expiry,
# and intraday variations around the opening (gap with the trend, relative strength vs NIFTY 50, a narrow opening range).
# Daily blocks use closes / highs / lows / volumes / India VIX dated <= t (decided in the evening of t); minute blocks
# read only the minute fields of EARLIER sessions and fields of today known before their entry minute, so the live
# panel (builder_live.minute_signal: the last HIST sessions + today's column cut at the entry minute) decides the same.
TREND_MAX = 0.5          # |a 5 / 10-session move| above 50 % on the minute grid = a corporate action / bad link: no signal


def r_pullback3(ctx, x: float, mode: str):
    """Three-session pullback inside an established trend: close > SMA(50) > SMA(200) and the 3-session return <= -x
    (up: long, buy the dip) / close < SMA(50) < SMA(200) and the 3-session return >= x (down: short, sell the rally)."""
    P = ctx.daily
    c = np.asarray(P.c, float)
    s50, s200 = _roll(c, 50, "mean", 45), _roll(c, 200, "mean", 180)
    with np.errstate(invalid="ignore", divide="ignore"):
        r3 = c / F.lag(c, 3) - 1.0
        ok = ca_clean(P, 201) & np.isfinite(r3) & np.isfinite(s50) & np.isfinite(s200)
        if mode == "up":
            return F._out(ok & (c > s50) & (s50 > s200) & (r3 <= -x + 1e-12), 1, _fin(-r3))
        return F._out(ok & (c < s50) & (s50 < s200) & (r3 >= x - 1e-12), -1, _fin(r3))


def r_nr_break(ctx, n: int, mode: str):
    """Narrow-range breakout (Crabel): yesterday's high - low range was the narrowest of the last n sessions (NR4 /
    NR7) and today closes above yesterday's high (up: long) / below yesterday's low (down: short)."""
    P = ctx.daily
    n = int(n)
    rng = np.asarray(P.h - P.l, float)
    mn = _roll(rng, n, "min", n)
    with np.errstate(invalid="ignore", divide="ignore"):
        nr = ((rng <= mn + 1e-12) & (rng > 0)).astype(float)
        nr1 = F.lag(nr, 1) > 0
        h1, l1, c = F.lag(P.h, 1), F.lag(P.l, 1), np.asarray(P.c, float)
        ok = ca_clean(P, n + 2) & nr1 & np.isfinite(h1) & np.isfinite(l1) & np.isfinite(c)
        if mode == "up":
            return F._out(ok & (c > h1), 1, _fin(c / h1 - 1.0))
        return F._out(ok & (c < l1), -1, _fin(1.0 - c / l1))


def r_gap_unfilled(ctx, g: float, mode: str):
    """Breakaway gap: yesterday opened >= g above (up) / below (down) the close before it, neither yesterday's nor
    today's low (high) reached that close (the gap is still open after two sessions) and today closes at / beyond
    yesterday's close: with the gap (up: long, down: short)."""
    P = ctx.daily
    c, h, l = (np.asarray(a, float) for a in (P.c, P.h, P.l))
    c2, o1, h1, l1, c1 = F.lag(c, 2), F.lag(P.o, 1), F.lag(h, 1), F.lag(l, 1), F.lag(c, 1)
    with np.errstate(invalid="ignore", divide="ignore"):
        gap = o1 / c2 - 1.0
        ok = ca_clean(P, 3) & np.isfinite(gap) & np.isfinite(c) & (np.abs(gap) <= 0.20)
        if mode == "up":
            return F._out(ok & (gap >= g - 1e-12) & (l1 > c2) & (l > c2) & (c >= c1), 1, _fin(gap))
        return F._out(ok & (gap <= -g + 1e-12) & (h1 < c2) & (h < c2) & (c <= c1), -1, _fin(-gap))


XS_MIN = 20             # a cross-sectional rank needs >= 20 ranked names that session


def _xs_pct(x, ok) -> np.ndarray:
    """Cross-sectional percentile (0..1) of each cell among the ok cells of its session (ok cells strictly below it /
    (ok cells - 1): the lowest 0, the highest 1); NaN outside ok or on a session with < XS_MIN ok cells."""
    x = np.asarray(x, float)
    out = np.full(x.shape, np.nan)
    for t in range(x.shape[1]):
        k = ok[:, t] & np.isfinite(x[:, t])
        m = int(k.sum())
        if m < XS_MIN:
            continue
        v = x[k, t]
        out[k, t] = np.searchsorted(np.sort(v), v, side="left") / float(m - 1)
    return out


def r_rs_rank(ctx, n: int, q: float, mode: str):
    """Cross-sectional relative strength: the stock's n-session return minus NIFTY 50's ENTERS the top q of all
    point-in-time members today (up: long, while its own n-session return is > 0) / the bottom q (down: short, own
    return < 0). Fresh entries only (not in that tail yesterday)."""
    P = ctx.daily
    n = int(n)
    c = np.asarray(P.c, float)
    _o, nc = _nifty(ctx)
    with np.errstate(invalid="ignore", divide="ignore"):
        own = c / F.lag(c, n) - 1.0
        rel = own - (nc / F.lag(nc[None, :], n)[0] - 1.0)[None, :]
    ok = ca_clean(P, n + 1) & np.asarray(P.member, bool) & np.isfinite(rel)
    pct = _xs_pct(rel, ok)
    with np.errstate(invalid="ignore"):
        if mode == "up":
            tail = np.isfinite(pct) & (pct >= 1.0 - q - 1e-12)
            return F._out(_fresh(tail) & (own > 0), 1, _fin(pct))
        tail = np.isfinite(pct) & (pct <= q + 1e-12)
        return F._out(_fresh(tail) & (own < 0), -1, _fin(1.0 - pct))


def _vix_calm_fall(ctx):
    """(calm & falling, fearful & rising) per session: India VIX at / below (at / above) the median of its previous
    252 sessions and below (above) its close 5 sessions earlier."""
    P = ctx.daily
    vp = np.asarray(ctx.d("vix_pct"), float)
    vc = np.asarray(P.vix["c"], float)
    v5 = F.lag(vc[None, :], 5)[0]
    with np.errstate(invalid="ignore"):
        calm = np.isfinite(vp) & np.isfinite(v5) & (vp <= 0.5 + 1e-12) & (vc < v5)
        fear = np.isfinite(vp) & np.isfinite(v5) & (vp >= 0.5 - 1e-12) & (vc > v5)
    return calm, fear


def r_brk_vix(ctx, n: int, mode: str):
    """A breakout in the volatility regime that favours it: the close above the highest close of the previous n
    sessions while India VIX is calm and falling (up: long) / below the lowest close of the previous n while VIX is
    elevated and rising (down: short)."""
    P = ctx.daily
    n = int(n)
    c = np.asarray(P.c, float)
    calm, fear = _vix_calm_fall(ctx)
    ok = ca_clean(P, n + 1) & np.isfinite(c)
    with np.errstate(invalid="ignore", divide="ignore"):
        if mode == "up":
            hi = _roll(c, n, "max", int(0.9 * n), include_current=False)
            return F._out(ok & (c > hi) & calm[None, :], 1, _fin(c / hi - 1.0))
        lo = _roll(c, n, "min", int(0.9 * n), include_current=False)
        return F._out(ok & (c < lo) & fear[None, :], -1, _fin(1.0 - c / lo))


def r_idx_pullback3(ctx, x: float, mode: str):
    """r_pullback3 on the index close (NIFTY 50; BANK NIFTY through _on_bank): up = close > SMA(50) > SMA(200) and a
    3-session fall >= x (long); down = close < SMA(50) < SMA(200) and a 3-session rise >= x (short)."""
    _o, c = _nifty(ctx)
    c2 = c[None, :]
    s50, s200 = _roll(c2, 50, "mean", 45)[0], _roll(c2, 200, "mean", 180)[0]
    with np.errstate(invalid="ignore", divide="ignore"):
        r3 = c / F.lag(c2, 3)[0] - 1.0
        ok = np.isfinite(r3) & np.isfinite(s50) & np.isfinite(s200)
        if mode == "up":
            return F._out(_row(ok & (c > s50) & (s50 > s200) & (r3 <= -x + 1e-12)) > 0, 1, _row(_fin(-r3)))
        return F._out(_row(ok & (c < s50) & (s50 < s200) & (r3 >= x - 1e-12)) > 0, -1, _row(_fin(r3)))


def r_idx_brk_vix(ctx, n: int, mode: str):
    """r_brk_vix on the index close: above the highest close of the previous n with VIX calm and falling (up: long) /
    below the lowest close with VIX elevated and rising (down: short)."""
    _o, c = _nifty(ctx)
    c2 = c[None, :]
    n = int(n)
    calm, fear = _vix_calm_fall(ctx)
    with np.errstate(invalid="ignore", divide="ignore"):
        if mode == "up":
            hi = _roll(c2, n, "max", int(0.9 * n), include_current=False)[0]
            return F._out(_row(np.isfinite(c) & (c > hi) & calm) > 0, 1, _row(_fin(c / hi - 1.0)))
        lo = _roll(c2, n, "min", int(0.9 * n), include_current=False)[0]
        return F._out(_row(np.isfinite(c) & (c < lo) & fear) > 0, -1, _row(_fin(1.0 - c / lo)))


def r_idx_post_expiry(ctx, x: float, mode: str):
    """Monthly expiry settlement: today IS the nominal monthly expiry (monthly_expiry: last Thursday, last Tuesday from
    Sep 2025; a month whose expiry was moved for a holiday has no signal, so nothing reads the calendar ahead) and the
    index moved >= x over its last 5 sessions (the expiry week): with that move (cont: hedges released, the roll carries
    it on) / against it (fade: the pinning / unwinding pressure is gone) from the next open."""
    cal = np.asarray(ctx.daily.cal, np.int64)
    _o, c = _nifty(ctx)
    is_exp = np.array([monthly_expiry(int(d) // 100) == int(d) for d in cal], bool)
    with np.errstate(invalid="ignore", divide="ignore"):
        r5 = c / F.lag(c[None, :], 5)[0] - 1.0
        ok = is_exp & np.isfinite(r5) & (np.abs(r5) >= x - 1e-12)
    sd = np.sign(np.nan_to_num(r5)) * (1 if mode == "cont" else -1)
    return F._out(_row(ok) > 0, _row(np.where(ok, sd, 0)).astype(np.int8), _row(np.abs(r5)))


def r_vix_peak(ctx, q: float, x: float):
    """Fear peaking: India VIX was in the top q of its previous 252 sessions yesterday and falls >= x today: long the
    index from the next open (the de-risking is over; the fear premium is paid back)."""
    vp = np.asarray(ctx.d("vix_pct"), float)
    vc = np.asarray(ctx.d("vix_chg"), float)
    vp1 = np.r_[np.nan, vp[:-1]]
    with np.errstate(invalid="ignore"):
        ok = np.isfinite(vp1) & np.isfinite(vc) & (vp1 >= 1.0 - q - 1e-12) & (vc <= -x + 1e-12)
    return F._out(_row(ok) > 0, 1, _row(np.abs(vc)))


r_bn_idx_pullback3 = _on_bank(r_idx_pullback3)
r_bn_idx_brk_vix = _on_bank(r_idx_brk_vix)
r_bn_idx_post_expiry = _on_bank(r_idx_post_expiry)


def _no_signal(M):
    z = np.zeros(M.shape, bool)
    return F._out(z, 0, np.zeros(M.shape))


def r_gap_trend(ctx, g: float, n: int, mode: str):
    """Gap and the multi-day trend: the previous close is >= 2g away from the close n sessions before it (the trend)
    and today's opening gap is >= g in size, WITH the trend (mode with) or AGAINST it (mode against), and the first
    five minutes (09:15 open -> 09:19 close) move in the trend's direction: trade with the trend from 09:20 (a gap
    with the trend that holds is information; a gap against it that is already being reclaimed is noise)."""
    M = ctx.minute
    pc, o, c5 = _mfield(M, "pc"), _mfield(M, "o0915"), _mfield(M, "c0919")
    n = int(n)
    with np.errstate(invalid="ignore", divide="ignore"):
        gap = o / pc - 1.0
        tr = pc / F.lag(pc, n) - 1.0
        r5 = c5 / o - 1.0
        ok = (np.isfinite(gap) & np.isfinite(tr) & np.isfinite(r5) & (np.abs(gap) >= g - 1e-12)
              & (np.abs(gap) <= F.MAX_GAP) & (np.abs(tr) >= 2.0 * g - 1e-12) & (np.abs(tr) <= TREND_MAX)
              & ctx.m("prev_ok"))
    st = F._sgn(tr)
    if mode == "with":
        ok = ok & (F._sgn(gap) == st) & (F._sgn(r5) == st)
    else:
        ok = ok & (F._sgn(gap) == -st) & (F._sgn(r5) == st)
    return F._out(F._stock_rows(M, ok), st, np.abs(tr))


def r_orb_rs(ctx, x: float, mode: str):
    """Opening-range breakout confirmed by relative strength: the 09:44 close is above the 09:15-09:29 high and the
    stock's 09:15 -> 09:44 return beats NIFTY 50's by >= x (up) / below the low and lags by >= x (down): with the break
    (cont) / against it (fade) from 09:45."""
    M = ctx.minute
    o, hi, lo, c3, pc = (_mfield(M, k) for k in ("o0915", "h0929", "l0929", "c0944", "pc"))
    if hi is None or lo is None or c3 is None:
        return _no_signal(M)
    with np.errstate(invalid="ignore", divide="ignore"):
        r = c3 / o - 1.0
        rel = r - r[M.six["_NIFTY50_min"]][None, :]
        mv = np.abs(c3 / pc - 1.0)
        ok = np.isfinite(rel) & np.isfinite(hi) & np.isfinite(lo) & (mv <= F.MAX_GAP) & ctx.m("prev_ok")
        up = ok & (c3 > hi) & (rel >= x - 1e-12)
        dn = ok & (c3 < lo) & (rel <= -x + 1e-12)
    dirn = np.where(up, 1, np.where(dn, -1, 0))
    return F._out(F._stock_rows(M, up | dn), dirn if mode == "cont" else -dirn, np.abs(rel))


def r_open_idx(ctx, x: float, idx: str, mode: str):
    """The opening drive and the market: the stock's 09:15 -> 09:44 move is >= x in size while NIFTY 50's own move
    over the same minutes is >= 0.2 % in the SAME direction (idx aligned: the market carries it) or the OPPOSITE one
    (idx divergent: the stock moves against the market, stock-specific flow): with the stock's move (cont) / against it
    (fade) from 09:45."""
    M = ctx.minute
    o, c3 = _mfield(M, "o0915"), _mfield(M, "c0944")
    with np.errstate(invalid="ignore", divide="ignore"):
        r = c3 / o - 1.0
        nr = r[M.six["_NIFTY50_min"]][None, :]
        ok = (np.isfinite(r) & np.isfinite(nr) & (np.abs(r) >= x - 1e-12) & (np.abs(r) <= F.MAX_GAP)
              & (np.abs(nr) >= 0.002 - 1e-12) & ctx.m("prev_ok"))
    s, sn = F._sgn(r), F._sgn(nr)
    ok = ok & ((s == sn) if idx == "aligned" else (s == -sn))
    return F._out(F._stock_rows(M, ok), s if mode == "cont" else -s, np.abs(r))


def r_orb_narrow(ctx, k: float, mode: str):
    """Narrow opening range breakout: today's 09:15-09:44 range (high - low) / open is <= k x its mean over the previous
    20 sessions (>= 15; a coiled open) and the 10:59 close is beyond that range: with the break (cont) / against it
    (fade) from 11:00."""
    M = ctx.minute
    hi, lo, o, c, pc = (_mfield(M, f) for f in ("h0944", "l0944", "o0915", "c1059", "pc"))
    if hi is None or lo is None or c is None:
        return _no_signal(M)
    with np.errstate(invalid="ignore", divide="ignore"):
        rng = (hi - lo) / o
        avg = F.trailing_mean(rng, 20, 15)
        mv = np.abs(c / pc - 1.0)
        ok = (np.isfinite(rng) & np.isfinite(avg) & (rng > 0) & (rng <= k * avg + 1e-12) & np.isfinite(c)
              & (mv <= F.MAX_GAP) & ctx.m("prev_ok"))
        up = ok & (c > hi)
        dn = ok & (c < lo)
        dist = np.where(up, c / hi - 1.0, np.where(dn, 1.0 - c / lo, np.nan))
    dirn = np.where(up, 1, np.where(dn, -1, 0))
    return F._out(F._stock_rows(M, up | dn), dirn if mode == "cont" else -dirn, dist)


def r_rs_open_lead(ctx, x: float, mode: str):
    """Leaders keep leading: the stock's last-5-session return (previous closes) beats NIFTY 50's by >= x and its
    09:15 -> 09:29 return beats NIFTY 50's as well (long) / lags by >= x and lags again this morning (short): with it
    (cont) / against it (fade) from 09:30."""
    M = ctx.minute
    pc, o, c2 = _mfield(M, "pc"), _mfield(M, "o0915"), _mfield(M, "c0929")
    ni = M.six["_NIFTY50_min"]
    with np.errstate(invalid="ignore", divide="ignore"):
        own5 = pc / F.lag(pc, 5) - 1.0
        rs5 = own5 - own5[ni][None, :]
        r15 = c2 / o - 1.0
        rel15 = r15 - r15[ni][None, :]
        ok = (np.isfinite(rs5) & np.isfinite(rel15) & (np.abs(own5) <= TREND_MAX) & (np.abs(r15) <= F.MAX_GAP)
              & ctx.m("prev_ok"))
        lead = ok & (rs5 >= x - 1e-12) & (rel15 > 0)
        lagg = ok & (rs5 <= -x + 1e-12) & (rel15 < 0)
    dirn = np.where(lead, 1, np.where(lagg, -1, 0))
    return F._out(F._stock_rows(M, lead | lagg), dirn if mode == "cont" else -dirn, np.abs(rs5))


def r_lasthour_gap(ctx, x: float, mode: str):
    """Closing-hour flow carried overnight: yesterday's last hour (14:30 open -> 15:20 close) moved >= x, today opens
    >= 0.25 % away from the previous close in the same direction and the first five minutes keep that direction: with
    it (cont) / against it (fade) from 09:20."""
    M = ctx.minute
    o14, c15, pc, o, c5 = (_mfield(M, f) for f in ("o1430", "c1520", "pc", "o0915", "c0919"))
    with np.errstate(invalid="ignore", divide="ignore"):
        rl = F.lag(c15 / o14 - 1.0, 1)
        gap = o / pc - 1.0
        r5 = c5 / o - 1.0
        ok = (np.isfinite(rl) & np.isfinite(gap) & np.isfinite(r5) & (np.abs(rl) >= x - 1e-12)
              & (np.abs(rl) <= F.MAX_GAP) & (np.abs(gap) >= 0.0025 - 1e-12) & (np.abs(gap) <= F.MAX_GAP)
              & ctx.m("prev_ok"))
    s = F._sgn(rl)
    ok = ok & (F._sgn(gap) == s) & (F._sgn(r5) == s)
    return F._out(F._stock_rows(M, ok), s if mode == "cont" else -s, np.abs(rl))


def r_open_dip_trend(ctx, x: float, mode: str):
    """The opening dip in a trend: the previous close is >= x above the close 10 sessions before it, today opens below
    the previous close and by 09:44 trades back above it (long; the mirror in a 10-session down-trend: short): with
    the trend (cont) / against it (fade) from 09:45."""
    M = ctx.minute
    pc, o, c3 = _mfield(M, "pc"), _mfield(M, "o0915"), _mfield(M, "c0944")
    with np.errstate(invalid="ignore", divide="ignore"):
        tr = pc / F.lag(pc, 10) - 1.0
        gap = o / pc - 1.0
        ok = (np.isfinite(tr) & np.isfinite(gap) & np.isfinite(c3) & (np.abs(tr) <= TREND_MAX)
              & (np.abs(gap) <= F.MAX_GAP) & ctx.m("prev_ok"))
        up = ok & (tr >= x - 1e-12) & (gap < 0) & (c3 > pc)
        dn = ok & (tr <= -x + 1e-12) & (gap > 0) & (c3 < pc)
    dirn = np.where(up, 1, np.where(dn, -1, 0))
    return F._out(F._stock_rows(M, up | dn), dirn if mode == "cont" else -dirn, np.abs(tr))


r_idx_min_gap_trend = _on_index(r_gap_trend)
r_idx_min_orb_narrow = _on_index(r_orb_narrow)
r_idx_min_lasthour_gap = _on_index(r_lasthour_gap)
r_idx_min_open_dip_trend = _on_index(r_open_dip_trend)

BG29_EXTRA = {f.__name__: f for f in (
    r_pullback3, r_nr_break, r_gap_unfilled, r_rs_rank, r_brk_vix, r_idx_pullback3, r_idx_brk_vix, r_idx_post_expiry,
    r_vix_peak, r_bn_idx_pullback3, r_bn_idx_brk_vix, r_bn_idx_post_expiry, r_gap_trend, r_orb_rs, r_open_idx,
    r_orb_narrow, r_rs_open_lead, r_lasthour_gap, r_open_dip_trend, r_idx_min_gap_trend, r_idx_min_orb_narrow,
    r_idx_min_lasthour_gap, r_idx_min_open_dip_trend)}



# ── builder/v33 (bg30): Aroon, TRIX, Vortex, Hull, Chaikin Money Flow, Elder's force index (daily stocks) and TRIX /
# Hull / rate-of-change turns on the index closes. Every value at session t uses sessions <= t only.
def _lagged(x, k: int) -> np.ndarray:
    x = np.asarray(x, float)
    if k == 0:
        return x
    out = np.full(x.shape, np.nan)
    out[:, k:] = x[:, :-k]
    return out


def _wma(x, n: int) -> np.ndarray:
    """Linear-weighted moving average over the last n sessions (weights n .. 1, newest heaviest); NaN unless all n
    values are finite."""
    x = np.asarray(x, float)
    n = int(n)
    acc = np.zeros(x.shape)
    for k in range(n):
        acc = acc + (n - k) * _lagged(x, k)
    return acc / (n * (n + 1) / 2.0)


def _hma(x, n: int) -> np.ndarray:
    """Hull moving average: WMA(2 x WMA(n / 2) - WMA(n), round(sqrt(n)))."""
    n = int(n)
    return _wma(2.0 * _wma(x, max(n // 2, 1)) - _wma(x, n), max(int(round(np.sqrt(n))), 1))


def _trix(x, n: int) -> np.ndarray:
    """TRIX(n): the one-session % change of the triple EMA(n) of x."""
    e3 = _ema(_ema(_ema(x, n), n), n)
    with np.errstate(invalid="ignore", divide="ignore"):
        return 100.0 * (e3 / _lagged(e3, 1) - 1.0)


def _aroon(h, l, n: int):
    """Aroon(n) up / down = 100 x (n - sessions since the highest high / lowest low of the last n + 1 sessions) / n (a
    tie counts the most recent session); NaN unless every value of the window is finite."""
    h, l = np.asarray(h, float), np.asarray(l, float)
    n = int(n)
    bh, bl = h.copy(), l.copy()
    ih, il = np.zeros(h.shape), np.zeros(h.shape)
    bad = ~(np.isfinite(h) & np.isfinite(l))
    for k in range(1, n + 1):
        hk, lk = _lagged(h, k), _lagged(l, k)
        bad |= ~(np.isfinite(hk) & np.isfinite(lk))
        with np.errstate(invalid="ignore"):
            uh, ul = hk > bh, lk < bl
        bh, ih = np.where(uh, hk, bh), np.where(uh, k, ih)
        bl, il = np.where(ul, lk, bl), np.where(ul, k, il)
    up, dn = 100.0 * (n - ih) / n, 100.0 * (n - il) / n
    return np.where(bad, np.nan, up), np.where(bad, np.nan, dn)


def _trend_ok(c, trend: str, side: int) -> np.ndarray:
    """trend "any": True; "sma50" / "sma200": the close above (side 1) / below (side -1) its 50 / 200-session mean."""
    c = np.asarray(c, float)
    if trend == "any":
        return np.ones(c.shape, bool)
    n = int(trend[3:])
    m = _roll(c, n, "mean", int(0.9 * n))
    with np.errstate(invalid="ignore"):
        return np.isfinite(m) & ((c > m) if side > 0 else (c < m))


def _trend_clean_n(trend: str, n: int) -> int:
    """ca_clean look-back that also covers the trend filter's window (sma50 / sma200 read 50 / 200 sessions)."""
    return max(int(n), 0 if trend == "any" else int(trend[3:]) + 1)


def r_aroon(ctx, n: int, lvl: float, mode: str):
    """Aroon(n): Aroon up crosses above Aroon down today with Aroon up >= lvl (up: long) / the mirror (down: short)."""
    P = ctx.daily
    up, dn = _aroon(P.h, P.l, int(n))
    d, d1 = up - dn, _lagged(up - dn, 1)
    ok = ca_clean(P, int(n) + 2) & np.isfinite(d) & np.isfinite(d1)
    with np.errstate(invalid="ignore"):
        if mode == "up":
            return F._out(ok & (d > 0) & (d1 <= 0) & (up >= lvl - 1e-9), 1, _fin(d))
        return F._out(ok & (d < 0) & (d1 >= 0) & (dn >= lvl - 1e-9), -1, _fin(-d))


def r_trix(ctx, n: int, zero: str, mode: str):
    """TRIX(n) crosses its 9-session EMA signal today (up: above -> long / down: below -> short); zero "trend" = only
    while TRIX is on the trade's side of zero."""
    P = ctx.daily
    t = _trix(P.c, int(n))
    h = t - _ema(t, 9)
    h1 = _lagged(h, 1)
    ok = ca_clean(P, 3 * int(n) + 12) & np.isfinite(h) & np.isfinite(h1)
    with np.errstate(invalid="ignore"):
        if mode == "up":
            return F._out(ok & (h > 0) & (h1 <= 0) & ((zero == "any") | (t > 0)), 1, _fin(np.abs(h)))
        return F._out(ok & (h < 0) & (h1 >= 0) & ((zero == "any") | (t < 0)), -1, _fin(np.abs(h)))


def r_vortex(ctx, n: int, trend: str, mode: str):
    """Vortex(n): VI+ = sum |high - previous low| / sum true range, VI- = sum |low - previous high| / sum true range
    over n sessions; VI+ crosses above VI- today (up: long) / VI- above VI+ (down: short), with the trend filter."""
    P = ctx.daily
    n = int(n)
    h, l = np.asarray(P.h, float), np.asarray(P.l, float)
    vp, vm = np.abs(h - _lagged(l, 1)), np.abs(l - _lagged(h, 1))
    tr = _true_range(P)
    st = _roll(tr, n, "sum", n)
    with np.errstate(invalid="ignore", divide="ignore"):
        vip = _roll(vp, n, "sum", n) / np.where(st > 0, st, np.nan)
        vim = _roll(vm, n, "sum", n) / np.where(st > 0, st, np.nan)
    d, d1 = vip - vim, _lagged(vip - vim, 1)
    ok = ca_clean(P, _trend_clean_n(trend, n + 2)) & np.isfinite(d) & np.isfinite(d1)
    with np.errstate(invalid="ignore"):
        if mode == "up":
            return F._out(ok & (d > 0) & (d1 <= 0) & _trend_ok(P.c, trend, 1), 1, _fin(d))
        return F._out(ok & (d < 0) & (d1 >= 0) & _trend_ok(P.c, trend, -1), -1, _fin(-d))


def r_hull(ctx, n: int, trend: str, mode: str):
    """Hull moving average HMA(n) turns today: rising after a fall with the close above it (up: long) / falling after
    a rise with the close below it (down: short), with the trend filter."""
    P = ctx.daily
    c = np.asarray(P.c, float)
    hm = _hma(c, int(n))
    s, s1 = hm - _lagged(hm, 1), _lagged(hm - _lagged(hm, 1), 1)
    ok = ca_clean(P, _trend_clean_n(trend, int(n) + 10)) & np.isfinite(s) & np.isfinite(s1)
    with np.errstate(invalid="ignore", divide="ignore"):
        rk = _fin(np.abs(s) / hm)
        if mode == "up":
            return F._out(ok & (s > 0) & (s1 <= 0) & (c > hm) & _trend_ok(c, trend, 1), 1, rk)
        return F._out(ok & (s < 0) & (s1 >= 0) & (c < hm) & _trend_ok(c, trend, -1), -1, rk)


def r_cmf(ctx, thr: float, trend: str, mode: str):
    """Chaikin Money Flow(20) = sum(((close - low) - (high - close)) / (high - low) x volume) / sum(volume) crosses
    above +thr today (up: long) / below -thr (down: short), with the trend filter."""
    P = ctx.daily
    h, l, c, v = (np.asarray(a, float) for a in (P.h, P.l, P.c, P.v))
    rng = h - l
    with np.errstate(invalid="ignore", divide="ignore"):
        mfm = np.where(rng > 0, ((c - l) - (h - c)) / np.where(rng > 0, rng, np.nan), 0.0)
        mfm = np.where(np.isfinite(h) & np.isfinite(l) & np.isfinite(c), mfm, np.nan)
        sv = _roll(v, 20, "sum", 20)
        cmf = _roll(mfm * v, 20, "sum", 20) / np.where(sv > 0, sv, np.nan)
    c1 = _lagged(cmf, 1)
    ok = ca_clean(P, _trend_clean_n(trend, 21)) & np.isfinite(cmf) & np.isfinite(c1)
    with np.errstate(invalid="ignore"):
        if mode == "up":
            return F._out(ok & (cmf > thr) & (c1 <= thr) & _trend_ok(c, trend, 1), 1, _fin(cmf))
        return F._out(ok & (cmf < -thr) & (c1 >= -thr) & _trend_ok(c, trend, -1), -1, _fin(-cmf))


def r_force(ctx, n: int, k: int, mode: str):
    """Elder's force index: EMA(n) of the close rising (up) / falling (down) today and the k-session EMA of
    (close - previous close) x volume crossing back above (up: long) / below (down: short) zero today."""
    P = ctx.daily
    c, v = np.asarray(P.c, float), np.asarray(P.v, float)
    fi = _ema((c - _lagged(c, 1)) * v, int(k))
    f1 = _lagged(fi, 1)
    e = _ema(c, int(n))
    e1 = _lagged(e, 1)
    ok = ca_clean(P, int(n) + 2) & np.isfinite(fi) & np.isfinite(f1) & np.isfinite(e) & np.isfinite(e1)
    vm = _roll(v, 20, "mean", 20)
    with np.errstate(invalid="ignore", divide="ignore"):
        rk = _fin(np.abs(fi) / (vm * c))
        if mode == "up":
            return F._out(ok & (e > e1) & (fi > 0) & (f1 <= 0), 1, rk)
        return F._out(ok & (e < e1) & (fi < 0) & (f1 >= 0), -1, rk)


def r_idx_trix(ctx, n: int, zero: str, mode: str):
    """r_trix on the index close (NIFTY 50; BANK NIFTY through _on_bank)."""
    _o, c = _nifty(ctx)
    t = _trix(c[None, :], int(n))
    h = t - _ema(t, 9)
    h1 = _lagged(h, 1)
    with np.errstate(invalid="ignore"):
        ok = np.isfinite(h) & np.isfinite(h1)
        if mode == "up":
            return F._out(ok & (h > 0) & (h1 <= 0) & ((zero == "any") | (t > 0)), 1, _fin(np.abs(h)))
        return F._out(ok & (h < 0) & (h1 >= 0) & ((zero == "any") | (t < 0)), -1, _fin(np.abs(h)))


def r_idx_hull(ctx, n: int, trend: str, mode: str):
    """r_hull on the index close."""
    _o, c = _nifty(ctx)
    c2 = c[None, :]
    hm = _hma(c2, int(n))
    s, s1 = hm - _lagged(hm, 1), _lagged(hm - _lagged(hm, 1), 1)
    with np.errstate(invalid="ignore", divide="ignore"):
        ok = np.isfinite(s) & np.isfinite(s1)
        rk = _fin(np.abs(s) / hm)
        if mode == "up":
            return F._out(ok & (s > 0) & (s1 <= 0) & (c2 > hm) & _trend_ok(c2, trend, 1), 1, rk)
        return F._out(ok & (s < 0) & (s1 >= 0) & (c2 < hm) & _trend_ok(c2, trend, -1), -1, rk)


def r_idx_roc(ctx, n: int, trend: str, mode: str):
    """The index's n-session rate of change crosses above (up: long) / below (down: short) zero today, with the trend
    filter."""
    _o, c = _nifty(ctx)
    c2 = c[None, :]
    with np.errstate(invalid="ignore", divide="ignore"):
        roc = c2 / _lagged(c2, int(n)) - 1.0
        r1 = _lagged(roc, 1)
        ok = np.isfinite(roc) & np.isfinite(r1)
        if mode == "up":
            return F._out(ok & (roc > 0) & (r1 <= 0) & _trend_ok(c2, trend, 1), 1, _fin(roc))
        return F._out(ok & (roc < 0) & (r1 >= 0) & _trend_ok(c2, trend, -1), -1, _fin(-roc))


r_bn_idx_trix = _on_bank(r_idx_trix)
r_bn_idx_hull = _on_bank(r_idx_hull)
r_bn_idx_roc = _on_bank(r_idx_roc)

BG30_EXTRA = {f.__name__: f for f in (
    r_aroon, r_trix, r_vortex, r_hull, r_cmf, r_force, r_idx_trix, r_idx_hull, r_idx_roc, r_bn_idx_trix,
    r_bn_idx_hull, r_bn_idx_roc)}


# ── builder/v34 (bg31): Stochastic RSI, Awesome Oscillator, True Strength Index, Ultimate Oscillator, Kaufman's
# adaptive moving average, key-reversal days, volume climaxes and wide-range bars (daily stocks) and Stochastic RSI /
# TSI / KAMA turns on the index closes. Every value at session t uses sessions <= t only.
def _stochrsi_k(c) -> np.ndarray:
    """Stochastic RSI %K: the 3-session mean of 100 x (RSI(14) - its 14-session low) / (its 14-session high - low);
    NaN while the RSI range is zero or a value is missing."""
    r = rsi_n(c, 14)
    lo, hi = _roll(r, 14, "min", 14), _roll(r, 14, "max", 14)
    with np.errstate(invalid="ignore", divide="ignore"):
        st = 100.0 * (r - lo) / np.where(hi - lo > 0, hi - lo, np.nan)
    return _roll(st, 3, "mean", 3)


def _tsi(c) -> np.ndarray:
    """True Strength Index(25, 13) = 100 x EMA13(EMA25(close change)) / EMA13(EMA25(|close change|))."""
    c = np.asarray(c, float)
    m = c - _lagged(c, 1)
    num, den = _ema(_ema(m, 25), 13), _ema(_ema(np.abs(m), 25), 13)
    with np.errstate(invalid="ignore", divide="ignore"):
        return 100.0 * num / np.where(den > 0, den, np.nan)


def _kama(c, n: int) -> np.ndarray:
    """Kaufman's adaptive moving average KAMA(n, 2, 30): efficiency ratio = |close - close n sessions ago| / the sum
    of the last n absolute one-session changes; smoothing = (ER x (2/3 - 2/31) + 2/31)^2; seeded with the previous
    close on the first session the ratio exists. A session without a ratio keeps the last value and is NaN."""
    c = np.asarray(c, float)
    n = int(n)
    vol = _roll(np.abs(c - _lagged(c, 1)), n, "sum", n)
    with np.errstate(invalid="ignore", divide="ignore"):
        er = np.abs(c - _lagged(c, n)) / np.where(vol > 0, vol, np.nan)
    er = np.where(np.isfinite(er), er, np.where(np.isfinite(vol) & (vol == 0), 0.0, np.nan))
    sc = (er * (2.0 / 3.0 - 2.0 / 31.0) + 2.0 / 31.0) ** 2
    out = np.full(c.shape, np.nan)
    prev = np.full(c.shape[0], np.nan)
    for t in range(1, c.shape[1]):
        ok = np.isfinite(sc[:, t]) & np.isfinite(c[:, t])
        seed = ok & ~np.isfinite(prev)
        prev = np.where(seed, c[:, t - 1], prev)
        ok &= np.isfinite(prev)
        prev = np.where(ok, prev + sc[:, t] * (c[:, t] - prev), prev)
        out[:, t] = np.where(ok, prev, np.nan)
    return out


def _stochrsi_sig(c, lvl: float, trend: str, mode: str, ok):
    k = _stochrsi_k(c)
    k1 = _lagged(k, 1)
    ok = ok & np.isfinite(k) & np.isfinite(k1)
    with np.errstate(invalid="ignore"):
        if mode == "up":
            return F._out(ok & (k > lvl) & (k1 <= lvl) & _trend_ok(c, trend, 1), 1, _fin(k - k1))
        hi = 100.0 - lvl
        return F._out(ok & (k < hi) & (k1 >= hi) & _trend_ok(c, trend, -1), -1, _fin(k1 - k))


def _tsi_sig(c, sig: int, zero: str, mode: str, ok):
    t = _tsi(c)
    h = t - _ema(t, int(sig))
    h1 = _lagged(h, 1)
    ok = ok & np.isfinite(h) & np.isfinite(h1)
    with np.errstate(invalid="ignore"):
        if mode == "up":
            return F._out(ok & (h > 0) & (h1 <= 0) & ((zero == "any") | (t > 0)), 1, _fin(np.abs(h)))
        return F._out(ok & (h < 0) & (h1 >= 0) & ((zero == "any") | (t < 0)), -1, _fin(np.abs(h)))


def _kama_sig(c, n: int, trend: str, mode: str, ok):
    c = np.asarray(c, float)
    d = c - _kama(c, int(n))
    d1 = _lagged(d, 1)
    ok = ok & np.isfinite(d) & np.isfinite(d1)
    with np.errstate(invalid="ignore", divide="ignore"):
        rk = _fin(np.abs(d) / c)
        if mode == "up":
            return F._out(ok & (d > 0) & (d1 <= 0) & _trend_ok(c, trend, 1), 1, rk)
        return F._out(ok & (d < 0) & (d1 >= 0) & _trend_ok(c, trend, -1), -1, rk)


def r_stochrsi(ctx, lvl: float, trend: str, mode: str):
    """Stochastic RSI(14, 14, 3): %K crosses back above lvl today (up: long) / back below 100 - lvl (down: short),
    with the trend filter."""
    P = ctx.daily
    return _stochrsi_sig(np.asarray(P.c, float), lvl, trend, mode, ca_clean(P, _trend_clean_n(trend, 32)))


def r_tsi(ctx, sig: int, zero: str, mode: str):
    """True Strength Index(25, 13) crosses its sig-session EMA signal today (up: above -> long / down: below -> short);
    zero "trend" = only while the TSI is on the trade's side of zero."""
    P = ctx.daily
    return _tsi_sig(P.c, sig, zero, mode, ca_clean(P, 25 + 13 + int(sig) + 2))


def r_kama(ctx, n: int, trend: str, mode: str):
    """The close crosses above KAMA(n, 2, 30) today (up: long) / below it (down: short), with the trend filter."""
    P = ctx.daily
    return _kama_sig(P.c, n, trend, mode, ca_clean(P, _trend_clean_n(trend, int(n) + 2)))


def r_awesome(ctx, kind: str, trend: str, mode: str):
    """Awesome Oscillator = SMA5 - SMA34 of the bar's midpoint (high + low) / 2. kind "zero": crosses above zero today
    (up: long) / below (down: short); kind "saucer": above zero, two falling sessions, then up today (up) / the mirror
    below zero (down); with the trend filter."""
    P = ctx.daily
    h, l, c = (np.asarray(a, float) for a in (P.h, P.l, P.c))
    mp = (h + l) / 2.0
    ao = _roll(mp, 5, "mean", 5) - _roll(mp, 34, "mean", 34)
    a1, a2, a3 = _lagged(ao, 1), _lagged(ao, 2), _lagged(ao, 3)
    ok = ca_clean(P, _trend_clean_n(trend, 38)) & np.isfinite(ao) & np.isfinite(a3)
    s = 1 if mode == "up" else -1
    with np.errstate(invalid="ignore", divide="ignore"):
        rk = _fin(np.abs(ao - a1) / c)
        if kind == "zero":
            hit = (s * ao > 0) & (s * a1 <= 0)
        else:
            hit = (s * ao > 0) & (s * (ao - a1) > 0) & (s * (a1 - a2) < 0) & (s * (a2 - a3) < 0)
        return F._out(ok & hit & _trend_ok(c, trend, s), s, rk)


def r_uo(ctx, lvl: float, trend: str, mode: str):
    """Ultimate Oscillator(7, 14, 28) = 100 x (4 x A7 + 2 x A14 + A28) / 7, A_n = sum(close - true low) / sum(true
    range) over n sessions (true low = min(low, previous close)): crosses back above lvl today (up: long) / back below
    100 - lvl (down: short), with the trend filter."""
    P = ctx.daily
    h, l, c = (np.asarray(a, float) for a in (P.h, P.l, P.c))
    pc = _lagged(c, 1)
    with np.errstate(invalid="ignore", divide="ignore"):
        tl = np.where(np.isfinite(pc) & np.isfinite(l), np.minimum(l, pc), np.nan)
        th = np.where(np.isfinite(pc) & np.isfinite(h), np.maximum(h, pc), np.nan)
        bp, tr = c - tl, th - tl
        av = []
        for n in (7, 14, 28):
            st = _roll(tr, n, "sum", n)
            av.append(_roll(bp, n, "sum", n) / np.where(st > 0, st, np.nan))
        uo = 100.0 * (4.0 * av[0] + 2.0 * av[1] + av[2]) / 7.0
    u1 = _lagged(uo, 1)
    ok = ca_clean(P, _trend_clean_n(trend, 30)) & np.isfinite(uo) & np.isfinite(u1)
    with np.errstate(invalid="ignore"):
        if mode == "up":
            return F._out(ok & (uo > lvl) & (u1 <= lvl) & _trend_ok(c, trend, 1), 1, _fin(uo - u1))
        hi = 100.0 - lvl
        return F._out(ok & (uo < hi) & (u1 >= hi) & _trend_ok(c, trend, -1), -1, _fin(u1 - uo))


def r_keyrev(ctx, n: int, conf: str, mode: str):
    """Key-reversal day: today's low is below the lowest low of the previous n sessions and the close is above
    yesterday's close (conf "close") / yesterday's high (conf "high") (up: long); the mirror at an n-session high
    (down: short)."""
    P = ctx.daily
    n = int(n)
    h, l, c = (np.asarray(a, float) for a in (P.h, P.l, P.c))
    lo = _roll(l, n, "min", n, include_current=False)
    hi = _roll(h, n, "max", n, include_current=False)
    pc, ph, pl = _lagged(c, 1), _lagged(h, 1), _lagged(l, 1)
    ok = ca_clean(P, n + 1) & np.isfinite(lo) & np.isfinite(hi) & np.isfinite(c) & np.isfinite(pc)
    with np.errstate(invalid="ignore", divide="ignore"):
        if mode == "up":
            ref = pc if conf == "close" else ph
            return F._out(ok & (l < lo) & (c > ref), 1, _fin((c - l) / c))
        ref = pc if conf == "close" else pl
        return F._out(ok & (h > hi) & (c < ref), -1, _fin((h - c) / c))


def r_climax(ctx, n: int, pos: float, mode: str):
    """Volume climax: today's volume is higher than each of the previous n sessions'; a DOWN day (close below
    yesterday's) with (close - low) / (high - low) >= pos (up: selling climax, long) / an UP day with
    (high - close) / (high - low) >= pos (down: buying climax, short)."""
    P = ctx.daily
    n = int(n)
    h, l, c, v = (np.asarray(a, float) for a in (P.h, P.l, P.c, P.v))
    vmax = _roll(v, n, "max", n, include_current=False)
    vm = _roll(v, 20, "mean", 20, include_current=False)
    pc = _lagged(c, 1)
    rng = h - l
    ok = ca_clean(P, n + 1) & np.isfinite(vmax) & np.isfinite(vm) & np.isfinite(pc) & np.isfinite(rng) & (rng > 0)
    with np.errstate(invalid="ignore", divide="ignore"):
        rk = _fin(v / np.where(vm > 0, vm, np.nan))
        if mode == "up":
            return F._out(ok & (v > vmax) & (c < pc) & ((c - l) / rng >= pos - 1e-12), 1, rk)
        return F._out(ok & (v > vmax) & (c > pc) & ((h - c) / rng >= pos - 1e-12), -1, rk)


def r_wide_range(ctx, n: int, trend: str, mode: str):
    """Wide-range bar: today's range (high - low) is wider than each of the previous n sessions', the close is in the
    top quarter of it and above yesterday's high (up: long) / in the bottom quarter and below yesterday's low (down:
    short), with the trend filter."""
    P = ctx.daily
    n = int(n)
    h, l, c = (np.asarray(a, float) for a in (P.h, P.l, P.c))
    rng = h - l
    rmax = _roll(rng, n, "max", n, include_current=False)
    ph, pl = _lagged(h, 1), _lagged(l, 1)
    ok = ca_clean(P, _trend_clean_n(trend, n + 1)) & np.isfinite(rmax) & np.isfinite(rng) & (rng > 0) & np.isfinite(c)
    with np.errstate(invalid="ignore", divide="ignore"):
        rk = _fin(rng / rmax)
        if mode == "up":
            return F._out(ok & (rng > rmax) & ((c - l) / rng >= 0.75 - 1e-12) & (c > ph) & _trend_ok(c, trend, 1), 1, rk)
        return F._out(ok & (rng > rmax) & ((h - c) / rng >= 0.75 - 1e-12) & (c < pl) & _trend_ok(c, trend, -1), -1, rk)


def r_idx_stochrsi(ctx, lvl: float, trend: str, mode: str):
    """r_stochrsi on the index close (NIFTY 50; BANK NIFTY through _on_bank)."""
    _o, c = _nifty(ctx)
    return _stochrsi_sig(c[None, :], lvl, trend, mode, True)


def r_idx_tsi(ctx, sig: int, zero: str, mode: str):
    """r_tsi on the index close."""
    _o, c = _nifty(ctx)
    return _tsi_sig(c[None, :], sig, zero, mode, True)


def r_idx_kama(ctx, n: int, trend: str, mode: str):
    """r_kama on the index close."""
    _o, c = _nifty(ctx)
    return _kama_sig(c[None, :], n, trend, mode, True)


r_bn_idx_stochrsi = _on_bank(r_idx_stochrsi)
r_bn_idx_tsi = _on_bank(r_idx_tsi)
r_bn_idx_kama = _on_bank(r_idx_kama)

BG31_EXTRA = {f.__name__: f for f in (
    r_stochrsi, r_tsi, r_kama, r_awesome, r_uo, r_keyrev, r_climax, r_wide_range, r_idx_stochrsi, r_idx_tsi,
    r_idx_kama, r_bn_idx_stochrsi, r_bn_idx_tsi, r_bn_idx_kama)}

EXTRA = {**BANK_EXTRA, "r_bn_rel": r_bn_rel, "r_idx_min_rel_open": r_idx_min_rel_open,
         "r_idx_min_rel_open30": r_idx_min_rel_open30, "r_vol_shock": r_vol_shock, "r_vix_spike_index": r_vix_spike_index, "r_nifty_move": r_nifty_move,
         "r_index_gap": r_index_gap, "r_st_reversal": r_st_reversal, "r_high52": r_high52, "r_mom12_1": r_mom12_1,
         "r_ma200": r_ma200, "r_breakout20": r_breakout20, "r_rsi2_dip": r_rsi2_dip, "r_ibs_low": r_ibs_low,
         "r_down_streak": r_down_streak, "r_nr7_up": r_nr7_up, "r_gap_up_hold": r_gap_up_hold,
         "r_rsi2_spike": r_rsi2_spike, "r_ibs_high": r_ibs_high, "r_up_streak": r_up_streak, "r_nr7_down": r_nr7_down,
         "r_gap_down_hold": r_gap_down_hold, "r_idx_rsi2": r_idx_rsi2, "r_idx_streak": r_idx_streak,
         "r_idx_tom": r_idx_tom, "r_idx_ma200": r_idx_ma200, "r_idx_breakout": r_idx_breakout,
         "r_idx_gap_hold": r_idx_gap_hold, "r_vix_drop": r_vix_drop, "r_halfhour_mom": r_halfhour_mom,
         "r_pre_results": r_pre_results, "r_div_runup": r_div_runup,
         "r_pair_rev": r_pair_rev, "r_vrp_rich": r_vrp_rich,
         "r_rel_open30": r_rel_open30, "r_overnight_mom": r_overnight_mom, "r_max_lottery": r_max_lottery,
         "r_ema_cross": r_ema_cross, "r_macd_cross": r_macd_cross, "r_supertrend": r_supertrend,
         "r_bollinger": r_bollinger, "r_idx_ema_cross": r_idx_ema_cross, "r_idx_macd": r_idx_macd,
         "r_idx_tsmom": r_idx_tsmom, "r_orb": r_orb, "r_vwap_dev": r_vwap_dev,
         "r_donchian": r_donchian, "r_stoch": r_stoch, "r_cci": r_cci, "r_adx_di": r_adx_di,
         "r_keltner": r_keltner, "r_inside_bar": r_inside_bar, "r_cpr_narrow": r_cpr_narrow,
         "r_rel_open": r_rel_open, "r_open15": r_open15, "r_willr": r_willr, "r_idx_rsi14": r_idx_rsi14,
         "r_idx_boll": r_idx_boll, "r_idx_donchian": r_idx_donchian,
         "r_consol": r_consol, "r_trend_template": r_trend_template, "r_mom3": r_mom3, "r_rsi_sma": r_rsi_sma,
         "r_ma_bounce": r_ma_bounce, "r_ichimoku": r_ichimoku, "r_psar": r_psar, "r_heikin": r_heikin,
         "r_ohl": r_ohl, "r_surge": r_surge, "r_idx_rsi_sma": r_idx_rsi_sma, "r_idx_consol": r_idx_consol,
         "r_vcp": r_vcp, "r_vol_dry": r_vol_dry, "r_camarilla": r_camarilla, "r_cpr_pos": r_cpr_pos,
         "r_golden": r_golden, "r_pdhl": r_pdhl, "r_candle2": r_candle2, "r_idx_mom3": r_idx_mom3,
         "r_idx_ma_bounce": r_idx_ma_bounce,
         "r_tom_stock": r_tom_stock, "r_weekend_rev": r_weekend_rev, "r_low_vol": r_low_vol,
         "r_aft_trend": r_aft_trend, "r_idx_weekend_rev": r_idx_weekend_rev, "r_idx_calm": r_idx_calm,
         "r_pre_meeting": r_pre_meeting, "r_fip_mom": r_fip_mom, "r_illiq": r_illiq,
         "r_idx_expiry_week": r_idx_expiry_week, "r_idx_overnight": r_idx_overnight,
         "r_engulf": r_engulf, "r_hammer": r_hammer, "r_pocket_pivot": r_pocket_pivot, "r_rs_line": r_rs_line,
         "r_squeeze": r_squeeze, "r_mfi": r_mfi, "r_obv": r_obv, "r_idx_engulf": r_idx_engulf,
         "r_idx_squeeze": r_idx_squeeze, "r_idx_pcr": r_idx_pcr, "r_idx_oi_wall": r_idx_oi_wall,
         "r_stk_pcr": r_stk_pcr, "r_stk_oi_wall": r_stk_oi_wall,
         "r_idx_min_halfhour": r_idx_min_halfhour, "r_idx_min_orb": r_idx_min_orb,
         "r_idx_min_open15": r_idx_min_open15, "r_idx_min_ohl": r_idx_min_ohl,
         "r_idx_min_candle2": r_idx_min_candle2, "r_idx_min_aft_trend": r_idx_min_aft_trend,
         "r_fii_long_share": r_fii_long_share, "r_fii_opt_bias": r_fii_opt_bias, "r_fii_stk_fut": r_fii_stk_fut,
         "r_pro_flow": r_pro_flow, "r_deliv_oi": r_deliv_oi, "r_inst_streak": r_inst_streak, **BG29_EXTRA, **BG30_EXTRA, **BG31_EXTRA}


def block_fn(name: str):
    return EXTRA[name[3:]] if name.startswith("be:") else getattr(F, name)


# ══════════════════════════════════════════════════════════════════════════
# the engine context
# ══════════════════════════════════════════════════════════════════════════
class Engine:
    def __init__(self, src):
        self.src = src
        self.ctx = src.ctx()
        P_ = self.ctx.daily
        M = self.ctx.minute
        self.dcal = P_.cal
        self.mcal = M.cal
        self.regime_d = market_types(P_.nifty["c"], P_.vix["c"])
        self.prev_d = np.searchsorted(self.dcal, self.mcal, side="left") - 1          # last daily session < day
        self.regime_m = np.where(self.prev_d >= 0, self.regime_d[np.maximum(self.prev_d, 0)], -1).astype(np.int8)
        self.idx = self._index_daily()
        try:
            self.ctx.bank_daily = self.idx["BANKNIFTY"]          # bg27: the BANKNIFTY agent's own daily series
        except AttributeError:
            pass
        self._sig: dict = {}
        self._walk_cache: dict = {}
        self.stats = {"walk_requests": 0, "walk_symbols": 0}
        self.ulists = universe_lists_of(src, M)
        self._umask: dict = {}
        self.sizes = {k: dict(v) for k, v in SIZE_TABLES.items()}

    def apply_rule(self, rule: dict) -> None:
        """The batch rule's stock trade sizes. builder/v1 / v2 carry no costs.size_rs (Rs 1 lakh, the legacy row);
        builder/v3's must equal the engine's frozen table for its regime (SizeMismatch otherwise: an edited table or
        rule is refused, never silently applied)."""
        rs = ((rule or {}).get("costs") or {}).get("size_rs")
        if not rs:
            return
        from . import builder_options as BO
        regime = rs.get("regime")
        want = {k: float(rs[k]) for k in ("equity_mis", "equity_cnc", "future") if k in rs}
        if regime not in SIZE_TABLES or want != {k: float(v) for k, v in SIZE_TABLES[regime].items()}:
            raise SizeMismatch(f"rule {rule.get('version')} costs.size_rs {rs} != engine table "
                               f"{SIZE_TABLES.get(regime)}")
        if rs.get("options") != BO.OPTION_SIZES.get(regime):
            raise SizeMismatch(f"rule {rule.get('version')} costs.size_rs.options {rs.get('options')} != "
                               f"{BO.OPTION_SIZES.get(regime)}")
        self.sizes[regime] = want
        self.option_sizes = {**getattr(self, "option_sizes", {}), regime: dict(rs["options"])}

    # ── index daily bars aligned to the daily calendar ──
    def _index_daily(self) -> dict:
        T = len(self.dcal)
        out = {}
        nd = self.src.nifty_daily()
        a = {k: np.full(T, np.nan) for k in "ohlc"}
        if nd is not None:
            j = np.searchsorted(self.dcal, nd["date"].astype(np.int64))
            ok = (j < T) & (self.dcal[np.minimum(j, T - 1)] == nd["date"])
            for k in "ohlc":
                a[k][j[ok]] = nd[k][ok]
        else:
            a["o"], a["c"] = self.ctx.daily.nifty["o"].copy(), self.ctx.daily.nifty["c"].copy()
            a["h"] = np.fmax(a["o"], a["c"])
            a["l"] = np.fmin(a["o"], a["c"])
        out["NIFTY"] = a
        b = {k: np.full(T, np.nan) for k in "ohlc"}
        for sd in self.src.minute_parts("_NIFTYBANK_min"):
            dd = sd.daily()
            j = np.searchsorted(self.dcal, dd["date"].astype(np.int64))
            ok = (j < T) & (self.dcal[np.minimum(j, T - 1)] == dd["date"])
            for k in "ohlc":
                b[k][j[ok]] = dd[k][ok]
        out["BANKNIFTY"] = b
        return out

    def calendar(self, c: G.Candidate) -> np.ndarray:
        return self.mcal if c.grid in ("minute", "idx_minute", "prev_eod") else self.dcal

    def names(self, c: G.Candidate) -> list:
        if c.grid in ("minute", "idx_minute", "prev_eod"):
            return [{"_NIFTY50_min": "NIFTY", "_NIFTYBANK_min": "BANKNIFTY"}.get(x, x) for x in self.ctx.minute.syms]
        if c.grid == "idx_daily":
            return [c.instrument]
        return self.ctx.daily.syms

    # ── universes ──
    def minute_base_rows(self) -> list:
        M = self.ctx.minute
        base = set(self.ulists["base"])
        rows = [i for i in M.stocks if M.syms[i] in base]
        return rows if rows else list(M.stocks)

    def complete_rows(self, rows: list, lo: int | None = None, hi: int | None = None) -> tuple:
        """(complete, incomplete) minute rows over [lo, hi] (default: the calendar's first session .. T)."""
        M = self.ctx.minute
        lo = int(self.mcal[0]) if lo is None else int(lo)
        hi = int(self.src.end) if hi is None else int(hi)
        idx = np.nonzero((self.mcal >= lo) & (self.mcal <= hi))[0]
        ok, bad = [], []
        if not len(idx):
            return ok, list(rows)
        for r in rows:
            h = np.isfinite(M.f["nb"][r, idx])
            n = len(h)
            if h[:min(5, n)].any() and h[max(0, n - 5):].any() and float(h.mean()) >= COMPLETE_SHARE:
                ok.append(r)
            else:
                bad.append(r)
        return ok, bad

    def _extra_rows(self) -> list:
        M = self.ctx.minute
        base = set(self.minute_base_rows())
        extra = set(self.ulists["extra"]) - set(self.ulists["base"])
        return [i for i in M.stocks if M.syms[i] in extra and i not in base]

    def universe_rows(self, universe: str) -> list:
        """Minute rows of a stock universe (NIFTY100 / NIFTY200; anything else: the base rows)."""
        key = ("m", universe)
        if key not in self._umask:
            base = self.minute_base_rows()
            if universe == "NIFTY200":
                ok, _bad = self.complete_rows(self._extra_rows())
                rows = sorted(set(base) | set(ok))
            else:
                rows = base
            self._umask[key] = rows
        return self._umask[key]

    def daily_universe_names(self, universe: str) -> set:
        base = set(self.ulists["base"]) | set(self.ulists.get("aliases") or [])
        if universe == "NIFTY100":
            return base
        return base | set(self.ulists["extra"])

    def row_mask(self, c: G.Candidate, names=None):
        """Bool mask over the rows of the candidate's EXECUTION grid (None = no filter)."""
        g = c.grid
        if c.single or g in ("idx_minute", "idx_daily"):
            return None
        u = c.stock_universe
        if g in ("minute", "prev_eod"):
            M = self.ctx.minute
            key = ("mm", u) if names is None else ("mn", tuple(names))
            if key not in self._umask:
                m = np.zeros(len(M.syms), bool)
                if names is None:
                    m[self.universe_rows(u)] = True
                else:
                    want = set(names)
                    m[[i for i in M.stocks if M.syms[i] in want]] = True
                self._umask[key] = m
            return self._umask[key]
        if names is None and u == "TOP500":
            return None
        key = ("dm", u) if names is None else ("dn", tuple(names))
        if key not in self._umask:
            want = set(names) if names is not None else self.daily_universe_names(u)
            self._umask[key] = np.array([s in want for s in self.ctx.daily.syms], bool)
        return self._umask[key]

    def universe_report(self) -> dict:
        """What NIFTY100 / NIFTY200 / TOP500 resolve to on this data (recorded in the batch summary; the names are
        the list a promoted strategy is frozen with)."""
        M = self.ctx.minute
        base = self.minute_base_rows()
        extra = set(self.ulists["extra"]) - set(self.ulists["base"])
        ok, bad = self.complete_rows(self._extra_rows())
        stored = {M.syms[i] for i in M.stocks}
        both = sorted(set(base) | set(ok))
        return {"split": [int(self.mcal[0]), int(self.src.end)], "complete_share": COMPLETE_SHARE,
                "NIFTY100": {"names": sorted(M.syms[i] for i in base), "n": len(base)},
                "NIFTY200": {"names": sorted(M.syms[i] for i in both), "n": len(both),
                             "added_complete": sorted(M.syms[i] for i in ok),
                             "added_incomplete": sorted(M.syms[i] for i in bad),
                             "added_not_stored": sorted(extra - stored),
                             "daily_names": len(self.daily_universe_names("NIFTY200"))},
                "TOP500": {"daily_symbols": len(self.ctx.daily.syms)},
                "meta": self.ulists.get("meta", {})}

    def frozen_names(self, c: G.Candidate) -> list | None:
        """The name list a promoted candidate is frozen with (None: no stock universe or TOP500 = no filter)."""
        if c.single or c.grid in ("idx_minute", "idx_daily"):
            return None
        u = c.stock_universe
        if c.grid in ("minute", "prev_eod"):
            M = self.ctx.minute
            return sorted(M.syms[i] for i in self.universe_rows(u))
        if u == "TOP500":
            return None
        return sorted(self.daily_universe_names(u))

    # ── signals ──
    def raw_signal(self, c: G.Candidate):
        """Sparse trigger cells (S, T, side, rank, hold) of the candidate's block on its own grid, before the
        market-type filter (cached per block + parameters, sparse: the dense arrays are dropped at once)."""
        b = G.BLOCK[c.block]
        key = (b.fn, c.params)
        if key not in self._sig:
            kw = dict(c.params)
            if b.name == "expiry" and kw.get("side") == 0:
                kw["side"] = 1
            trig, side, rank, hold = block_fn(b.fn)(self.ctx, **kw)
            S, T_ = np.nonzero(trig)
            HD = np.asarray(hold)[S, T_].astype(np.int64) if hold is not None else np.zeros(len(S), np.int64)
            self._sig[key] = (S.astype(np.int64), T_.astype(np.int64), np.asarray(side)[S, T_].astype(np.int64),
                              np.asarray(rank, float)[S, T_], HD)
            del trig, side, rank, hold
        return self._sig[key]

    def signals(self, c: G.Candidate, mtype: str | None = "own", names=None) -> dict:
        """Sparse trigger cells {s, t, side, rank, hold} sorted by (t, -rank, symbol) on the candidate's EXECUTION
        grid (prev_eod -> minute grid), filtered to the candidate's market type (mtype=None: no filter) and to its
        universe (names: an explicit frozen name list instead)."""
        S0, T0, SD0, RK0, HD0 = self.raw_signal(c)
        code = MT_CODE[c.mtype] if mtype == "own" else (None if mtype is None else MT_CODE[mtype])
        g = c.grid
        if g == "prev_eod":
            s_d, t_d = S0, T0
            M = self.ctx.minute
            msix = M.six
            dnames = self.ctx.daily.syms
            tm = np.searchsorted(self.mcal, self.dcal[t_d], side="right")
            ok = tm < len(self.mcal)
            nxt = np.where(t_d + 1 < len(self.dcal), self.dcal[np.minimum(t_d + 1, len(self.dcal) - 1)], -1)
            ok &= self.mcal[np.minimum(tm, len(self.mcal) - 1)] == nxt
            sm = np.array([msix.get(dnames[i], -1) for i in s_d], np.int64) if len(s_d) else np.zeros(0, np.int64)
            ok &= sm >= 0
            S, T_, SD, RK = sm[ok], tm[ok], SD0[ok], RK0[ok]
            HD = np.zeros(len(S), np.int64)
            if code is not None:
                k = self.regime_m[T_] == code
                S, T_, SD, RK, HD = S[k], T_[k], SD[k], RK[k], HD[k]
        else:
            S, T_, SD, RK, HD = S0, T0, SD0, RK0, HD0
            if g == "idx_minute":
                M = self.ctx.minute
                row = M.six["_NIFTY50_min" if c.instrument == "NIFTY" else "_NIFTYBANK_min"]
                k = S == row
                S, T_, SD, RK, HD = S[k], T_[k], SD[k], RK[k], HD[k]
            if code is not None:
                reg = self.regime_m if g in ("minute", "idx_minute") else self.regime_d
                k = reg[T_] == code
                S, T_, SD, RK, HD = S[k], T_[k], SD[k], RK[k], HD[k]
        um = self.row_mask(c, names)
        if um is not None and len(S):
            k = um[S]
            S, T_, SD, RK, HD = S[k], T_[k], SD[k], RK[k], HD[k]
        return self.sort_sig(c, S, T_, SD, RK, HD)

    def sort_sig(self, c, S, T_, SD, RK, HD) -> dict:
        S, T_ = np.asarray(S, np.int64), np.asarray(T_, np.int64)
        RK = np.asarray(RK, float)
        names = self.names(c)
        nr = np.empty(len(names), np.int64)
        nr[np.argsort(np.array(names, dtype=object), kind="stable")] = np.arange(len(names))
        order = np.lexsort((nr[S] if len(S) else S, -RK, T_)) if len(S) else np.arange(0)
        return {"s": S[order], "t": T_[order], "side": np.asarray(SD, np.int64)[order], "rank": RK[order],
                "hold": np.asarray(HD, np.int64)[order]}

    # ── eligible cells (the pool of the shuffle / placebo / planted controls) ──
    def eligible(self, c: G.Candidate, lo: int, hi: int, mtype: str | None = "own") -> tuple:
        code = MT_CODE[c.mtype] if mtype == "own" else (None if mtype is None else MT_CODE[mtype])
        g = c.grid
        if g == "daily":
            Pn = self.ctx.daily
            cal = self.dcal
            e_ok = np.zeros(len(cal), bool)
            e_ok[:-1] = (cal[1:] >= lo) & (cal[1:] <= hi)
            if code is not None:
                e_ok &= self.regime_d == code
            o1 = np.full(Pn.shape, np.nan)
            o1[:, :-1] = Pn.o[:, 1:]
            m = Pn.member & np.isfinite(o1) & e_ok[None, :]
            if c.product == "fut" or c.agent == "futures":
                m &= Pn.fo
            um = self.row_mask(c)
            if um is not None:
                m &= um[:, None]
            return np.nonzero(m)
        if g == "idx_daily":
            cal = self.dcal
            nxt = np.r_[cal[1:], 0]
            ok = (nxt >= lo) & (nxt <= hi) & np.isfinite(np.r_[self.idx[c.instrument]["o"][1:], np.nan])
            if code is not None:
                ok &= self.regime_d == code
            t = np.nonzero(ok)[0]
            return np.zeros(len(t), np.int64), t
        M = self.ctx.minute
        if g == "idx_minute":
            rows = [M.six["_NIFTY50_min" if c.instrument == "NIFTY" else "_NIFTYBANK_min"]]
        else:
            rows = self.universe_rows(c.stock_universe)
        inwin = (self.mcal >= lo) & (self.mcal <= hi)
        if code is not None:
            inwin &= self.regime_m == code
        m = np.zeros(M.shape, bool)
        m[rows] = np.isfinite(M.f["nb"][rows]) & inwin[None, :]
        return np.nonzero(m)

    # ══════════════════════════════════════════════════════════════════════
    # planning (entries + exits known without a walk)
    # ══════════════════════════════════════════════════════════════════════
    def plan(self, c: G.Candidate, sig: dict, lo: int, hi: int) -> list:
        """[(s, t_dec, side, t_entry, t_exit, px_in, px_out | None, entry_label, exit_label, walk | None)]."""
        if c.grid in ("daily", "idx_daily"):
            return self._plan_daily(c, sig, lo, hi)
        return self._plan_minute(c, sig, lo, hi)

    def _plan_daily(self, c, sig, lo, hi) -> list:
        Pn = self.ctx.daily
        cal = self.dcal
        T = len(cal)
        hi_i = int(np.searchsorted(cal, hi, side="right")) - 1
        out, busy, per_day = [], {}, {}
        ex = c.exit
        stock = c.grid == "daily"
        for s, t, side, h in zip(sig["s"].tolist(), sig["t"].tolist(), sig["side"].tolist(), sig["hold"].tolist()):
            e = t + 1
            if e >= T or e > hi_i or cal[e] < lo:
                continue
            if per_day.get(e, 0) >= (1 if not stock else MAX_PER_DAY):
                continue
            if busy.get(s, -1) >= e:
                continue
            if stock:
                if not Pn.member[s, t]:
                    continue
                needs_fo = c.agent == "futures" or (c.agent == "swing" and side < 0)
                if needs_fo and not Pn.fo[s, t]:
                    continue
                O, H, L, C = Pn.o[s], Pn.h[s], Pn.l[s], Pn.c[s]
            else:
                a = self.idx[c.instrument]
                O, H, L, C = a["o"], a["h"], a["l"], a["c"]
            pin = O[e]
            if not (np.isfinite(pin) and pin > 0):
                continue
            kind = ex[0]
            if kind == "hold":
                mh = int(ex[1])
            elif kind == "event":
                mh = int(h)
                if mh < 1:
                    continue
            elif kind in ("bracket_d", "signal_d"):
                mh = int(ex[-1])
            else:
                raise ValueError(f"daily exit {ex}")
            xmax = min(t + mh, hi_i)
            xs, pout, xlab = None, None, "c"
            if kind in ("hold", "event"):
                x = xmax
                while x >= e and not np.isfinite(C[x]):
                    x -= 1
                if x >= e:
                    xs, pout = x, float(C[x])
            elif kind == "bracket_d":
                sp, rr = float(ex[1]), float(ex[2])
                stop = pin * (1 - side * sp)
                tgt = pin * (1 + side * sp * rr)
                for k in range(e, xmax + 1):
                    o_, h_, l_, c_ = O[k], H[k], L[k], C[k]
                    if not np.isfinite(c_):
                        continue
                    if k > e and np.isfinite(o_) and side * (o_ - stop) <= 0:
                        xs, pout, xlab = k, float(o_), "o"
                        break
                    if (side > 0 and l_ <= stop) or (side < 0 and h_ >= stop):
                        xs, pout, xlab = k, float(stop), "stop"
                        break
                    if (side > 0 and h_ >= tgt) or (side < 0 and l_ <= tgt):
                        px = float(o_) if (k > e and np.isfinite(o_) and side * (o_ - tgt) >= 0) else float(tgt)
                        xs, pout, xlab = k, px, "target"
                        break
                    xs, pout, xlab = k, float(c_), "c"
            elif kind == "signal_d":
                cc = C
                for k in range(e, xmax + 1):
                    if not np.isfinite(cc[k]):
                        continue
                    xs, pout, xlab = k, float(cc[k]), "c"
                    w = cc[max(0, k - 9):k + 1]
                    if k < xmax and len(w) == 10 and np.isfinite(w).all() and side * (cc[k] - w.mean()) < 0:
                        k2 = k + 1
                        if np.isfinite(O[k2]):
                            xs, pout, xlab = k2, float(O[k2]), "o"
                        break
            if xs is None or pout is None or not (pout > 0):
                continue
            if xlab == "c" and xs == xmax and t + mh > hi_i:
                xlab = "end"                    # cut at the window end (still open in a forward run)
            if stock and Pn.excluded(s, int(cal[t]), int(cal[xs])):
                continue
            out.append((s, t, side, e, xs, float(pin), pout, "o", xlab, None))
            busy[s] = xs
            per_day[e] = per_day.get(e, 0) + 1
        return out

    def pending_daily(self, c, sig, busy_syms=()) -> list:
        """Live support (daily stock grid): the entries _plan_daily takes at the NEXT session's open for the signals
        of the LAST session of the data - which it cannot plan itself (e = T). Same filters in the same order: the
        signal order (t, -rank, name), point-in-time membership, F&O for futures / swing shorts, a hold >= 1 for
        event exits, one position per symbol (busy_syms: symbols with an open trade) and MAX_PER_DAY.
        [(symbol, side, rank)]. Unknown here (decided at the open): the open price itself and a corporate action
        inside the holding period (the live agent's own guards)."""
        if c.grid != "daily":
            raise ValueError(f"pending_daily: {c.grid}")
        Pn = self.ctx.daily
        t_last = len(self.dcal) - 1
        names = self.names(c)
        busy = set(busy_syms)
        out = []
        for s, t, side, h, rk in zip(sig["s"].tolist(), sig["t"].tolist(), sig["side"].tolist(), sig["hold"].tolist(),
                                     sig["rank"].tolist()):
            if t != t_last or len(out) >= MAX_PER_DAY:
                continue
            sym = names[s]
            if sym in busy or not Pn.member[s, t]:
                continue
            needs_fo = c.agent == "futures" or (c.agent == "swing" and side < 0)
            if needs_fo and not Pn.fo[s, t]:
                continue
            if c.exit[0] == "event" and int(h) < 1:
                continue
            out.append((sym, int(side), float(rk)))
            busy.add(sym)
        return out

    def _plan_minute(self, c, sig, lo, hi) -> list:
        M = self.ctx.minute
        cal = self.mcal
        T = len(cal)
        has = np.isfinite(M.f["nb"])
        out, busy, per_day = [], {}, {}
        ex = c.exit
        single = c.single
        fi = c.entry
        for s, t, side, _h in zip(sig["s"].tolist(), sig["t"].tolist(), sig["side"].tolist(), sig["hold"].tolist()):
            d = int(cal[t])
            if d < lo or d > hi:
                continue
            if per_day.get(t, 0) >= (1 if single else MAX_PER_DAY):
                continue
            if busy.get(s, -1) >= t:
                continue
            if d in M.special:
                continue
            pin = M.f[fi][s, t]
            if not (np.isfinite(pin) and pin > 0):
                continue
            kind = ex[0]
            walk, pout, x, xl = None, None, t, None
            if kind == "time":
                if ENTRY_MIN[ex[1]] <= ENTRY_MIN[fi]:
                    continue
                pout, xl = M.f[ex[1]][s, t], ex[1]
            elif kind == "overnight":
                x = t + 1
                if x >= T or not has[s, x] or int(cal[x]) > hi or int(cal[x]) in M.special:
                    continue
                pout, xl = M.f["o0915"][s, x], "o0915"
            elif kind == "hold_m":
                x = t + int(ex[1])
                if x >= T or not has[s, x] or int(cal[x]) > hi or int(cal[x]) in M.special:
                    continue
                pout, xl = M.f["o1521"][s, x], "o1521"
            elif kind in ("time_min", "bracket", "bracket_min", "signal", "signal_min") + G.TRAIL_KINDS + G.ATR_KINDS:
                walk = (ENTRY_MIN[fi], kind) + tuple(ex[1:])
            else:
                raise ValueError(f"minute exit {ex}")
            if walk is None and not (np.isfinite(pout) and pout > 0):
                continue
            if R._dirty(self.ctx, s, t, x):
                continue
            out.append((s, t, side, t, x, float(pin), None if walk else float(pout), fi, xl, walk))
            busy[s] = x
            per_day[t] = per_day.get(t, 0) + 1
        return out

    # ══════════════════════════════════════════════════════════════════════
    # minute walks (grouped by symbol: each symbol's bars are loaded once per resolve)
    # ══════════════════════════════════════════════════════════════════════
    def resolve_walks(self, requests: list) -> dict:
        """requests: [(key, sym_row, t, side, walk)] -> {key: (px_in, px_out, exit_hhmm, reason) | None}."""
        by: dict = {}
        for r in requests:
            by.setdefault(r[1], []).append(r)
        res = {}
        M = self.ctx.minute
        self.stats["walk_requests"] += len(requests)
        for srow, reqs in by.items():
            sym = M.syms[srow]
            parts = self.src.minute_parts(sym)
            self.stats["walk_symbols"] += 1
            index = {}
            for pi, sd in enumerate(parts):
                for k, d in enumerate(sd.days.tolist()):
                    index[int(d)] = (pi, k)
            days = sorted(index)
            ohlc: dict = {}
            for key, _s, t, side, walk in reqs:
                loc = index.get(int(self.mcal[t]))
                if loc is None:
                    res[key] = None
                    continue
                if walk[1] in G.ATR_KINDS:
                    d0 = int(self.mcal[t])
                    prev = [d for d in days[:int(np.searchsorted(days, d0))] if d not in M.special][-(ATR_N + 1):]
                    for d in prev:
                        if d not in ohlc:
                            pp = parts[index[d][0]]
                            a_, b_ = int(pp.starts[index[d][1]]), int(pp.ends[index[d][1]])
                            ohlc[d] = session_hlc(pp.h[a_:b_], pp.l[a_:b_], pp.c[a_:b_])
                    walk = atr_walk(walk, [ohlc[d] for d in prev])
                    if walk is None:
                        res[key] = None
                        continue
                sd = parts[loc[0]]
                a, b = int(sd.starts[loc[1]]), int(sd.ends[loc[1]])
                res[key] = walk_session(sd.t[a:b], sd.o[a:b], sd.h[a:b], sd.l[a:b], sd.c[a:b], sd.v[a:b], side, walk,
                                        int(self.mcal[t]), index_tick=sym.startswith("_"))
            del parts
        return res


COMPLETE_SHARE = 0.98


def universe_lists_of(src, M) -> dict:
    """The source's universe lists ({"base", "extra", "aliases", "meta"}); a source without them (the lab's): every
    minute stock is base, nothing extra."""
    fn = getattr(src, "universe_lists", None)
    if fn is not None:
        d = fn()
        if d and d.get("base"):
            return {"base": list(d["base"]), "extra": list(d.get("extra") or []),
                    "aliases": list(d.get("aliases") or []), "meta": dict(d.get("meta") or {})}
    return {"base": [M.syms[i] for i in M.stocks], "extra": [], "aliases": [], "meta": {"source": "all minute stocks"}}


def _hm(m: int) -> str:
    return f"{m // 60:02d}:{m % 60:02d}"


ATR_N = 14                                   # builder/v5: ATR(14) from the 14 sessions before the entry day


def session_hlc(h, l, c) -> tuple:
    """One session's (high, low, close) from its 1-minute bars."""
    return float(np.max(h)), float(np.min(l)), float(c[-1])


def atr_fraction(prev: list, k: float):
    """k x ATR(14) / previous close from the sessions before the entry day [(high, low, close)], oldest first (the
    last 15 are used: 14 true ranges); None without 15 sessions or a non-positive ATR / close."""
    if len(prev) < ATR_N + 1:
        return None
    s = prev[-(ATR_N + 1):]
    tr = [max(hh - ll, abs(hh - pc), abs(ll - pc)) for (hh, ll, _c), (_h, _l, pc) in zip(s[1:], s[:-1])]
    atr, pc = sum(tr) / ATR_N, s[-1][2]
    if not (atr > 0 and pc > 0):
        return None
    return float(k) * atr / pc


def atr_walk(walk: tuple, prev: list):
    """A bg5 ATR walk (entry_min, kind, k[, minutes]) as the bg4 walk it fills like, at x = atr_fraction(prev, k);
    None when the ATR is unknown (the trade is not taken)."""
    x = atr_fraction(prev, walk[2])
    if x is None:
        return None
    return (walk[0], G.ATR_BASE[walk[1]], x) + tuple(walk[3:])


def walk_session(tt, o, h, l, c, v, side: int, walk: tuple, day: int, index_tick: bool = False):
    """One trade over one session's 1-minute bars. walk = (entry_min, kind, params...). Returns (px_in, px_out,
    exit_hhmm, reason) at raw prices (slippage is applied by the caller on both fills) or None."""
    tt = np.asarray(tt, np.int64)
    n = len(tt)
    m0, kind = int(walk[0]), walk[1]
    j = int(np.searchsorted(tt, m0))
    if j >= n or tt[j] >= m0 + 10:
        return None
    raw = float(o[j])
    if not raw > 0:
        return None
    if kind in ("time_min",):
        deadline = m0 + int(walk[2])
    elif kind in ("bracket_min",):
        deadline = m0 + int(walk[4])
    elif kind in ("signal_min",):
        deadline = m0 + int(walk[3])
    elif kind in ("trail_min", "trail_be_min"):
        deadline = m0 + int(walk[3])
    else:
        deadline = SQUARE_MIN
    deadline = min(deadline, SQUARE_MIN)
    lim = int(np.searchsorted(tt, deadline))
    if lim <= j:
        return None

    def at_lim(reason):
        if lim < n:
            return raw, float(o[lim]), _hm(int(tt[lim])), reason
        return raw, float(c[n - 1]), _hm(int(tt[n - 1])), reason

    if kind == "time_min":
        return at_lim("time")
    if kind in ("bracket", "bracket_min"):
        sp, rr = float(walk[2]), float(walk[3])
        stop = raw * (1 - side * sp)
        tgt = raw * (1 + side * sp * rr)
        tick = sim.INDEX_TICK if index_tick else sim.equity_tick(tgt, day)
        for k in range(j, lim):
            if k > j and side * (float(o[k]) - stop) <= 0:
                return raw, float(o[k]), _hm(int(tt[k])), "stop"
            if (side > 0 and l[k] <= stop) or (side < 0 and h[k] >= stop):
                return raw, float(stop), _hm(int(tt[k])), "stop"
            tp = sim.target_fill(side, tgt, float(o[k]), float(h[k] if side > 0 else l[k]), tick)
            if tp is not None:
                return raw, float(tp), _hm(int(tt[k])), "target"
        return at_lim("time")
    if kind in G.TRAIL_KINDS:
        # builder/v4: the stop is checked against each bar (gap through it at the open: filled at the open; touched
        # inside the bar: filled at the stop), and only then moved with that bar's best price - never inside a bar
        x = float(walk[2])
        be = kind in ("trail_be", "trail_be_min")
        best = raw
        stop = raw * (1 - side * x)
        armed = not be                               # trail: trails from the first bar; trail_be: after +x
        for k in range(j, lim):
            if k > j and side * (float(o[k]) - stop) <= 0:
                return raw, float(o[k]), _hm(int(tt[k])), "stop"
            if (side > 0 and l[k] <= stop) or (side < 0 and h[k] >= stop):
                return raw, float(stop), _hm(int(tt[k])), "stop"
            fav = float(h[k]) if side > 0 else float(l[k])
            if side * (fav - best) > 0:
                best = fav
            if be and not armed and side * (best / raw - 1.0) >= x:
                armed = True
            if armed:
                trail = best * (1 - side * x)
                if be:
                    trail = max(trail, raw) if side > 0 else min(trail, raw)
                if side * (trail - stop) > 0:
                    stop = trail
        return at_lim("time")
    if kind in ("signal", "signal_min"):
        a0 = 0
        typ = (np.asarray(h, float) + np.asarray(l, float) + np.asarray(c, float)) / 3.0
        vv = np.asarray(v, float)
        cv = np.cumsum(typ[a0:] * vv[a0:])
        cn = np.cumsum(vv[a0:])
        with np.errstate(invalid="ignore", divide="ignore"):
            vwap = np.where(cn > 0, cv / cn, np.nan)
        for k in range(j, lim - 1):
            if np.isfinite(vwap[k]) and side * (float(c[k]) - vwap[k]) < 0:
                return raw, float(o[k + 1]), _hm(int(tt[k + 1])), "signal"
        return at_lim("time")
    raise ValueError(kind)


# ══════════════════════════════════════════════════════════════════════════
# trades
# ══════════════════════════════════════════════════════════════════════════
def cost_kind(c: G.Candidate, side: int) -> str:
    if c.agent in ("intraday", "scalping"):
        return "equity_mis"
    if c.agent == "swing":
        return "equity_cnc" if side > 0 else "future"
    return "future"


def slip_bps(c: G.Candidate, stress: bool = False) -> float:
    if c.single:
        return R.IDX_SENS_BPS if stress else R.IDX_SLIP_BPS
    return R.SENS_BPS if stress else R.SLIP_BPS


def build_trades(E: Engine, cid: str, c: G.Candidate, rows: list, walks: dict, stress: bool = False,
                 side_override: dict | None = None) -> list:
    """Trade tuples (sim.TRADE_FIELDS) from planned rows (+ resolved walks). side_override {row index: side}."""
    names = E.names(c)
    cal = E.calendar(c)
    slip = slip_bps(c, stress) / 1e4
    out = []
    for k, (s, t, side, e, x, pin, pout, fi, fo_, walk) in enumerate(rows):
        if side_override is not None:
            side = side_override.get(k, side)
            if side == 0:
                continue
        et = G.HHMM.get(fi, "09:15") if fi != "o" else "09:15"
        if walk is not None:
            w = walks.get((cid, k))
            if w is None:
                continue
            pin, pout, xt, _reason = w
        elif fo_ in ("c", "stop", "target", "end"):
            xt = "15:29"
        elif fo_ == "o":
            xt = "09:15"
        else:
            xt = G.HHMM.get(fo_, "15:15")
        sym = names[s]
        kind = cost_kind(c, side)
        qty = sim.LOT_SIZES[sym] if c.single else max(1, int(trade_notional(c, kind, E.sizes) // pin))
        tr = R._trade(cid, sym, cal[e], side, et, pin, cal[x], xt, pout, qty, kind, slip)
        reason = w[3] if walk is not None else {"end": "window_end", "stop": "stop", "target": "target"}.get(fo_,
                                                                                                         "time")
        out.append(tr[:13] + (reason,))
    out.sort(key=lambda t: (t[2], t[1]))
    return out


# ══════════════════════════════════════════════════════════════════════════
# running many jobs (one walk pass)
# ══════════════════════════════════════════════════════════════════════════
@dataclasses.dataclass
class Job:
    key: str
    cand: G.Candidate
    sig: dict | None           # None = the candidate's own signals (options: entry-day set)
    lo: int
    hi: int
    stress: bool = True        # also compute the 5 bps (2.5 bps) version
    planted_p: float | None = None    # planted control: side = sign of the realised move with probability p
    seed: int = 0
    names: tuple | None = None        # a frozen universe name list (promoted strategies in forward runs)


def run_jobs(E: Engine, jobs: list) -> dict:
    """{job key: {"trades": [...], "trades5": [...]}}; minute walks of every job resolved in one pass."""
    from . import builder_options as BO
    plans, reqs, out = {}, [], {}
    for j in jobs:
        if G.is_opt(j.cand):
            out[j.key] = BO.run_option_job(E, j)
            continue
        sig = j.sig if j.sig is not None else E.signals(j.cand, names=j.names)
        rows = E.plan(j.cand, sig, j.lo, j.hi)
        plans[j.key] = rows
        for k, r in enumerate(rows):
            if r[9] is not None:
                reqs.append(((j.key, k), r[0], r[1], r[2] if j.planted_p is None else 1, r[9]))
    walks = E.resolve_walks(reqs) if reqs else {}
    for j in jobs:
        if j.key not in plans:
            continue
        rows = plans[j.key]
        ov = None
        if j.planted_p is not None:
            rng = np.random.default_rng(j.seed)
            ov = {}
            for k, r in enumerate(rows):
                pin, pout = r[5], r[6]
                if r[9] is not None:
                    w = walks.get((j.key, k))
                    if w is None:
                        continue
                    pin, pout = w[0], w[1]
                mv = 1 if pout > pin else -1
                sd = mv if rng.random() < j.planted_p else -mv
                if j.cand.agent == "swing" and sd < 0 and not E.ctx.daily.fo[r[0], r[1]]:
                    sd = 0
                ov[k] = sd
        tr = build_trades(E, j.key, j.cand, rows, walks, False, ov)
        tr5 = build_trades(E, j.key, j.cand, rows, walks, True, ov) if j.stress else []
        out[j.key] = {"trades": tr, "trades5": tr5}
    return out


# ══════════════════════════════════════════════════════════════════════════
# windows, gates
# ══════════════════════════════════════════════════════════════════════════
def months_back(day: int, m: int) -> int:
    y, mo, d = day // 10000, day // 100 % 100, day % 100
    k = y * 12 + (mo - 1) - m
    y2, mo2 = k // 12, k % 12 + 1
    import calendar
    d2 = min(d, calendar.monthrange(y2, mo2)[1])
    return y2 * 10000 + mo2 * 100 + d2


def windows(T: int, rule: dict) -> dict:
    """The rule's rolling splits: DISCOVERY = data start .. T - 24 months, VALIDATION = (T-24m, T-12m], FINAL =
    (T-12m, T]."""
    sp = rule["splits"]
    v0 = months_back(T, int(sp["validation_months_before_end"]))
    f0 = months_back(T, int(sp["final_months_before_end"]))
    return {"discovery": (0, v0), "validation": (v0 + 1, f0), "final": (f0 + 1, T), "T": T}


def halves_of(cal, lo: int, hi: int):
    days = [int(d) for d in cal if lo <= int(d) <= hi]
    if len(days) < 2:
        return (lo, hi), (hi, hi)
    n = len(days) // 2
    return (days[0], days[n - 1]), (days[n], days[-1])


def judge_discovery(c: G.Candidate, tr2: list, tr5: list, h1, h2, rule: dict) -> dict:
    """datagen's DISCOVERY gates (rule["discovery_gates"])."""
    g = rule["discovery_gates"]
    b1 = [t for t in tr2 if h1[0] <= t[2] <= h1[1]]
    b2 = [t for t in tr2 if h2[0] <= t[2] <= h2[1]]
    s1, s2, sa = R.block_stats(b1), R.block_stats(b2), R.block_stats(b1 + b2)
    f1 = sum(t[12] for t in tr5 if h1[0] <= t[2] <= h1[1])
    f2 = sum(t[12] for t in tr5 if h2[0] <= t[2] <= h2[1])
    by: dict = {}
    for t in b1 + b2:
        by[t[1]] = by.get(t[1], 0.0) + t[12]
    top, top_net = max(by.items(), key=lambda kv: kv[1]) if by else ("", 0.0)
    share = top_net / sa["net"] if sa["net"] > 0 else float("nan")
    need = int(g["min_trades_per_half"][c.horizon])
    why = []
    if s1["net"] <= 0:
        why.append("H1 net <= 0")
    if s2["net"] <= 0:
        why.append("H2 net <= 0")
    if sa["pf"] < float(g["min_pf"]):
        why.append(f"PF {sa['pf']:.3f} < {g['min_pf']}")
    if s1["trades"] < need:
        why.append(f"H1 {s1['trades']} trades < {need}")
    if s2["trades"] < need:
        why.append(f"H2 {s2['trades']} trades < {need}")
    if sa["net"] > 0 and share > float(g["max_symbol_share"]) and not c.single:
        why.append(f"{top} is {share:.0%} of net")
    if f1 <= 0 or f2 <= 0:
        why.append(f"stress: H1 {f1:,.0f} / H2 {f2:,.0f}")
    return {"passed": not why, "why": why, "h1": s1, "h2": s2, "disc": sa, "top_symbol": top,
            "top_share": None if share != share else round(share, 3), "stress_h1": round(f1, 2),
            "stress_h2": round(f2, 2)}


def screen_window(c: G.Candidate, trades: list, cal, lo: int, hi: int) -> dict:
    """protocol.screen on a window (its own halves by sessions)."""
    h1, h2 = halves_of(cal, lo, hi)
    n = sum(1 for d in cal if lo <= int(d) <= hi)
    split = P.Split(h1, h2, (hi, hi), n, n, 0)
    r = P.screen(trades, split, c.horizon, single_underlying=c.single)
    return {"passed": r["passed"], "reasons": r["reasons"], "h1": r["h1"], "h2": r["h2"], "disc": r["disc"],
            "top_symbol": r["top_symbol"],
            "top_share": None if r["top_share"] != r["top_share"] else round(float(r["top_share"]), 3)}


def series(cal, trades: list, lo: int, hi: int) -> dict:
    st = TR.series_stats(R._tdicts(trades), [int(x) for x in cal], lo, hi)
    return {k: st[k] for k in ("trades", "net", "pf", "mean_net", "std_net", "sr_trade", "mean_gross", "mean_cost",
                               "n_days", "sr_daily", "skew_daily", "kurt_daily")}


def dsr_of(st: dict, n: int, v: float) -> dict:
    return R.dsr_of(st, n, v)


def robust_var(values) -> float:
    return R.robust_var(values)


def clean(o):
    """JSON-safe (NaN / inf -> None, numpy -> python)."""
    if isinstance(o, dict):
        return {str(k): clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [clean(v) for v in o]
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating, float)):
        f = float(o)
        return None if (math.isnan(f) or math.isinf(f)) else f
    if isinstance(o, np.bool_):
        return bool(o)
    return o


def now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


__all__ = ["Engine", "Job", "run_jobs", "market_types", "windows", "judge_discovery", "screen_window", "series",
           "walk_session", "months_back", "halves_of", "os"]
